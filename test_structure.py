"""Tests for bar-based form/motif structure analysis (score-first, audio-supplemented)."""
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import api
from project import dump
from structure import analyze_form


def _bar_notes(bar_idx, pattern, bar_s=2.0, vel=1.0):
    base = bar_idx * bar_s
    return [[round(base + off, 4), pitch, dur, vel] for off, pitch, dur in pattern]


class StructureFormTests(unittest.TestCase):
    def test_score_form_detects_repeated_motifs_and_neutral_sections(self):
        # 8 bars at 120 BPM (2.0s/bar): A (bars 1-2), B (bars 3-4), A (bars 5-6), B' (bars 7-8)
        pat_a = [(0.0, 60, 0.4), (0.5, 62, 0.4), (1.0, 64, 0.4), (1.5, 67, 0.4)]
        pat_b = [(0.0, 72, 0.2), (0.25, 71, 0.2), (0.5, 69, 0.2), (0.75, 67, 0.2),
                 (1.0, 69, 0.4), (1.5, 72, 0.4)]
        lead = (
            _bar_notes(0, pat_a, vel=0.8) + _bar_notes(1, pat_a, vel=0.8) +
            _bar_notes(2, pat_b, vel=1.2) + _bar_notes(3, pat_b, vel=1.2) +
            _bar_notes(4, pat_a, vel=0.85) + _bar_notes(5, pat_a, vel=0.85) +
            _bar_notes(6, pat_b, vel=1.3) + _bar_notes(7, pat_b, vel=1.3)
        )
        cfg = dict(format=1, bpm=120, lead=lead)
        res = analyze_form(dict(score_data=cfg, beats=4, phrase_bars=2))
        self.assertEqual(res['source'], 'score')
        self.assertEqual(res['total_bars'], 8)
        self.assertEqual(len(res['motifs']), 2)
        self.assertEqual(res['motifs'][0]['bars'], [1, 2, 5, 6])
        self.assertEqual(res['motifs'][1]['bars'], [3, 4, 7, 8])
        labels = [s['label'] for s in res['sections']]
        self.assertEqual(labels[0], 'A')
        self.assertEqual(labels[1], 'B')
        self.assertTrue(labels[2].startswith('A'))
        self.assertTrue(labels[3].startswith('B'))
        self.assertNotIn('chorus', ' '.join(labels).lower())
        self.assertIn('不以响度峰值直接认定副歌', res['note'])

    def test_music_lab_form_score_only_imports_no_audio_stack(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            score = root / 's.json'
            req = root / 'req.json'
            dump(score, dict(format=1, bpm=120, lead=[[0.0, 60, 0.4, 1.0], [2.0, 60, 0.4, 1.0]]))
            dump(req, dict(op='form', score=str(score), beats=4, phrase_bars=1))
            res = api.call('music-lab', dict(request=str(req)))
            self.assertEqual(res['total_bars'], 2)
            code = f"import api,sys;r=api.call('music-lab',{{'request':{str(req)!r}}});assert r['total_bars']==2;assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)

    def test_audio_supplement_adds_rms_and_brightness(self):
        import numpy as np
        from scipy.io import wavfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sr = 44100
            t = np.arange(sr * 4, dtype=np.float64) / sr
            # Bar 1 (0-2s): 220 Hz low tone; Bar 2 (2-4s): 1760 Hz bright tone
            wave = np.where(t < 2.0, 0.25 * np.sin(2 * math.pi * 220 * t), 0.25 * np.sin(2 * math.pi * 1760 * t))
            wav_path = root / 'tone.wav'
            wavfile.write(wav_path, sr, (wave * 32767).astype(np.int16))
            score = root / 's.json'
            dump(score, dict(format=1, bpm=120, lead=[[0.0, 57, 1.5, 0.8], [2.0, 81, 1.5, 0.8]]))
            res = analyze_form(dict(score=str(score), audio=str(wav_path), beats=4, phrase_bars=1))
            self.assertEqual(res['source'], 'score+audio')
            self.assertIsNotNone(res['bars'][0]['audio_rms_dbfs'])
            self.assertGreater(res['bars'][1]['audio_brightness_hz'], res['bars'][0]['audio_brightness_hz'] * 4)


if __name__ == '__main__':
    unittest.main()
