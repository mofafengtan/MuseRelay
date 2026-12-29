"""Render standard MIDI files with local FluidSynth and SF2 SoundFonts."""
from pathlib import Path
import os, shutil, subprocess
import numpy as np
from scipy.io import wavfile

ALIASES = {
    'musescore': 'MuseScore_General.sf2',
    'generaluser': 'GeneralUser-GS.sf2',
    'fluidr3': 'FluidR3_GM.sf2',
}

def soundfont_dir():
    return Path(os.getenv('MUSERELAY_SOUNDFONTS') or Path(os.getenv('LOCALAPPDATA', Path.home())) / 'MuseRelay/soundfonts')

def find_fluidsynth():
    env = os.getenv('MUSERELAY_FLUIDSYNTH')
    if env and Path(env).is_file():
        return Path(env)
    root = soundfont_dir()
    if root.is_dir():
        for p in root.rglob('fluidsynth.exe' if os.name == 'nt' else 'fluidsynth'):
            if p.is_file():
                return p
    found = shutil.which('fluidsynth')
    if found:
        return Path(found)
    raise FileNotFoundError('未找到 FluidSynth 可执行文件，请将其放到 ' + str(root))

def resolve_soundfont(name=None):
    root = soundfont_dir()
    if not name or name == 'auto':
        for key in ('musescore', 'generaluser', 'fluidr3'):
            p = root / ALIASES[key]
            if p.is_file():
                return p
        for p in sorted(root.glob('*.sf2')):
            return p
        raise FileNotFoundError('未找到可用 .sf2 音色库，请放到 ' + str(root))
    low = str(name).lower()
    if low in ALIASES:
        p = root / ALIASES[low]
        if p.is_file():
            return p
        raise FileNotFoundError('未找到音色库 ' + str(p))
    p = Path(name).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError('未找到音色库 ' + str(p))
    return p

def render_sf2(midi_path, out_path, soundfont='auto', gain='0.75'):
    midi = Path(midi_path).resolve(strict=True)
    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    sf2 = resolve_soundfont(soundfont)
    fs = find_fluidsynth()
    g = float(gain)
    if not 0.05 <= g <= 5.0:
        raise ValueError('gain 应在 0.05 到 5.0 之间')
    cmd = [str(fs), '-ni', '-g', str(g), '-r', '44100', '-F', str(out), str(sf2), str(midi)]
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    if res.returncode:
        raise RuntimeError('FluidSynth 渲染失败: ' + res.stderr.decode('utf8', 'replace')[-300:])
    sr, d = wavfile.read(out)
    a = d.astype(np.float32) / 32768.0 if d.dtype == np.int16 else d.astype(np.float32)
    rms = float(np.sqrt(np.mean(a ** 2)))
    peak = float(np.max(np.abs(a)))
    return dict(
        wav=str(out),
        midi=str(midi),
        soundfont=sf2.name,
        seconds=round(len(a) / sr, 3),
        rms_db=round(20 * np.log10(max(rms, 1e-12)), 2),
        peak_db=round(20 * np.log10(max(peak, 1e-12)), 2),
    )
