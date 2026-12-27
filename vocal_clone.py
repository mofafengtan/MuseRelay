"""Optional local subprocess adapter for zero-shot singing voice conversion (Seed-VC)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import numpy as np
from scipy.io import wavfile


def _default_root():
    return Path(os.getenv('LOCALAPPDATA', Path.home())) / 'MuseRelay' / 'backends' / 'seed-vc'


def _default_python():
    env_py = os.getenv('MUSERELAY_TORCH_PYTHON')
    if env_py:
        return Path(env_py)
    ptr = Path(os.getenv('LOCALAPPDATA', Path.home())) / 'MuseRelay' / 'models' / 'ensemble' / 'python.txt'
    if ptr.is_file():
        text = ptr.read_text(encoding='utf-8-sig').strip()
        if text:
            return Path(text)
    return Path(sys.executable)


def locate(req=None):
    req = req or {}
    root = Path(req.get('backend') or os.getenv('MUSERELAY_SEED_VC') or _default_root())
    python = Path(req.get('python') or _default_python())
    return root, python


def status(req=None):
    root, python = locate(req)
    script = root / 'inference.py'
    pydeps = root / 'pydeps'
    ckpt = root / 'checkpoints'
    return {
        'backend': str(root),
        'python': str(python),
        'ready': script.is_file() and python.is_file(),
        'has_pydeps': pydeps.is_dir(),
        'has_checkpoints': ckpt.is_dir() and any(ckpt.iterdir()),
    }


def _validate_req(req):
    if not isinstance(req, dict):
        raise ValueError('request must be an object')
    action = req.get('action', 'convert')
    if action not in ('status', 'convert'):
        raise ValueError('unknown voice-clone action')
    if action == 'status':
        return action
    for key in ('source', 'target'):
        val = req.get(key)
        if not isinstance(val, str) or not val or not Path(val).is_file():
            raise ValueError(f'missing or invalid {key} audio file')
    steps = req.get('diffusion_steps', 25)
    if type(steps) is not int or not 1 <= steps <= 200:
        raise ValueError('diffusion_steps must be an integer in 1..200')
    shift = req.get('semi_tone_shift', 0)
    if type(shift) is not int or not -24 <= shift <= 24:
        raise ValueError('semi_tone_shift must be an integer in -24..24')
    cfg = req.get('inference_cfg_rate', 0.7)
    if isinstance(cfg, bool) or not isinstance(cfg, (int, float)) or not 0.0 <= float(cfg) <= 2.0:
        raise ValueError('inference_cfg_rate must be in 0..2')
    length = req.get('length_adjust', 1.0)
    if isinstance(length, bool) or not isinstance(length, (int, float)) or not 0.5 <= float(length) <= 2.0:
        raise ValueError('length_adjust must be in 0.5..2.0')
    for flag in ('f0_condition', 'auto_f0_adjust', 'fp16', 'offline'):
        if flag in req and not isinstance(req[flag], bool):
            raise ValueError(f'{flag} must be a boolean')
    return action


def _wav_stats(path):
    sr, data = wavfile.read(path)
    arr = np.asarray(data, dtype=np.float64)
    if np.issubdtype(data.dtype, np.integer):
        arr = arr / float(np.iinfo(data.dtype).max)
    if not arr.size or not np.isfinite(arr).all():
        raise ValueError('converted audio is empty or non-finite')
    rms = float(20.0 * np.log10(np.sqrt(np.mean(arr ** 2)) + 1e-12))
    peak = float(20.0 * np.log10(np.max(np.abs(arr)) + 1e-12))
    return {'sample_rate': int(sr), 'seconds': round(len(arr) / float(sr), 4), 'rms_dbfs': round(rms, 2), 'peak_dbfs': round(peak, 2)}


def execute(req, out=None):
    action = _validate_req(req)
    if action == 'status':
        info = status(req)
        if out:
            folder = Path(out)
            folder.mkdir(parents=True)
            (folder / 'status.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf8')
        return info
    if not out:
        raise ValueError('voice-clone convert requires --out')
    root, python = locate(req)
    script = root / 'inference.py'
    if not script.is_file():
        raise FileNotFoundError(f'Seed-VC inference.py not found at {script}')
    if not python.is_file():
        raise FileNotFoundError(f'Torch Python not found at {python}')

    out_dir = Path(out)
    out_dir.mkdir(parents=True)
    source = str(Path(req['source']).resolve())
    target = str(Path(req['target']).resolve())
    steps = req.get('diffusion_steps', 25)
    shift = req.get('semi_tone_shift', 0)
    cfg = float(req.get('inference_cfg_rate', 0.7))
    length = float(req.get('length_adjust', 1.0))
    f0 = req.get('f0_condition', True)
    auto_f0 = req.get('auto_f0_adjust', True)
    fp16 = req.get('fp16', False)
    offline = req.get('offline', True)

    env = dict(os.environ)
    pydeps = root / 'pydeps'
    parts = [str(pydeps), str(root)] if pydeps.is_dir() else [str(root)]
    if env.get('PYTHONPATH'):
        parts.append(env['PYTHONPATH'])
    env['PYTHONPATH'] = os.pathsep.join(parts)
    env.setdefault('HF_HUB_DISABLE_XET', '1')
    env.setdefault('HF_HUB_DISABLE_SYMLINKS_WARNING', '1')
    if offline:
        env['HF_HUB_OFFLINE'] = '1'

    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        cmd = [
            str(python), str(script),
            '--source', source,
            '--target', target,
            '--output', tmp,
            '--f0-condition', str(f0),
            '--auto-f0-adjust', str(auto_f0),
            '--diffusion-steps', str(steps),
            '--semi-tone-shift', str(shift),
            '--inference-cfg-rate', str(cfg),
            '--length-adjust', str(length),
            '--fp16', str(fp16),
        ]
        subprocess.run(cmd, cwd=str(root), env=env, check=True)
        wavs = sorted(Path(tmp).glob('*.wav'))
        if not wavs:
            raise RuntimeError('Seed-VC produced no WAV output')
        dest = out_dir / 'cloned.wav'
        shutil.copyfile(wavs[0], dest)

    stats = _wav_stats(dest)
    report = {
        'backend': 'seed-vc',
        'source': source,
        'target': target,
        'output': str(dest),
        'params': {
            'f0_condition': f0,
            'auto_f0_adjust': auto_f0,
            'diffusion_steps': steps,
            'semi_tone_shift': shift,
            'inference_cfg_rate': cfg,
            'length_adjust': length,
            'fp16': fp16,
            'offline': offline,
        },
        'audio': stats,
        'status': 'needs_listening',
    }
    (out_dir / 'clone.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    return report
