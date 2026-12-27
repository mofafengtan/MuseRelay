import json
import sys
import tempfile
import unittest
from pathlib import Path
import numpy as np
from scipy.io import wavfile
import api
import vocal_clone


def _write_sine(path, seconds=0.5, sr=44100, freq=440.0):
    t = np.arange(int(seconds * sr)) / sr
    y = (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    wavfile.write(path, sr, y)


class VocalCloneTests(unittest.TestCase):
    def test_status_and_validation(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            req = p / 'status.json'
            req.write_text(json.dumps({'action': 'status', 'backend': str(p / 'missing')}), encoding='utf8')
            res = api.call('voice-clone', {'request': str(req), 'out': str(p / 'out')})
            self.assertFalse(res['ready'])
            self.assertTrue((p / 'out' / 'status.json').is_file())

            with self.assertRaises(ValueError):
                vocal_clone.execute({'action': 'convert', 'source': str(p / 'none.wav'), 'target': str(p / 'none.wav')}, p / 'bad')
            src = p / 'src.wav'
            tgt = p / 'tgt.wav'
            _write_sine(src)
            _write_sine(tgt)
            for bad in [
                {'source': str(src), 'target': str(tgt), 'diffusion_steps': 0},
                {'source': str(src), 'target': str(tgt), 'semi_tone_shift': 30},
                {'source': str(src), 'target': str(tgt), 'inference_cfg_rate': 5.0},
                {'source': str(src), 'target': str(tgt), 'length_adjust': 0.1},
                {'source': str(src), 'target': str(tgt), 'f0_condition': 'yes'},
            ]:
                with self.assertRaises(ValueError):
                    vocal_clone.execute(bad, p / 'bad2')

    def test_convert_subprocess_adapter(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            backend = p / 'seed-vc'
            backend.mkdir()
            (backend / 'inference.py').write_text(
                "import argparse, os, shutil\n"
                "ap = argparse.ArgumentParser()\n"
                "ap.add_argument('--source'); ap.add_argument('--target'); ap.add_argument('--output')\n"
                "args, _ = ap.parse_known_args()\n"
                "shutil.copyfile(args.source, os.path.join(args.output, 'vc_out.wav'))\n",
                encoding='utf8',
            )
            src = p / 'src.wav'
            tgt = p / 'tgt.wav'
            _write_sine(src, 0.4)
            _write_sine(tgt, 0.4, freq=520.0)
            req = p / 'clone_req.json'
            req.write_text(json.dumps({
                'source': str(src),
                'target': str(tgt),
                'backend': str(backend),
                'python': sys.executable,
                'diffusion_steps': 15,
                'f0_condition': True,
                'auto_f0_adjust': True,
            }), encoding='utf8')
            out = p / 'result'
            report = api.call('voice-clone', {'request': str(req), 'out': str(out)})
            self.assertEqual(report['backend'], 'seed-vc')
            self.assertEqual(report['status'], 'needs_listening')
            self.assertTrue((out / 'cloned.wav').is_file())
            self.assertTrue((out / 'clone.json').is_file())
            self.assertAlmostEqual(report['audio']['seconds'], 0.4, places=2)
