"""Tests for before/after evaluation judging and rollback gating."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import api
from evaluation import judge, judge_folders
from project import dump


def _qc(flags=None, lead_rms=-18.0, lead_peak=-3.0, lead_fs=0, mix=None, encoded=None):
    report = dict(
        mode='measured_only' if encoded is not None else 'dry_measured_only',
        notes=2,
        review=list(flags or []),
        lead=dict(rms_dbfs=lead_rms, peak_dbfs=lead_peak, full_scale_samples=lead_fs, centroid_hz=500.0, seconds=2.0),
    )
    if mix is not None:
        report['mix'] = dict(mix)
    if encoded is not None:
        report['encoded'] = dict(encoded)
    return report


class JudgeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = dict(format=1, bpm=120, lead=[[0, 60, 0.4, 1.0], [0.5, 62, 0.4, 1.0]])

    def test_accepts_technical_candidate_when_goal_improves_and_protected_hold(self):
        base = _qc(flags=[[0.1, 'stretch'], [0.5, 'onset_ms']], lead_rms=-18.0, lead_peak=-3.5)
        cand = _qc(flags=[[0.5, 'onset_ms']], lead_rms=-18.0, lead_peak=-3.4)
        res = judge(self.cfg, base, self.cfg, cand,
                    goal=dict(metric='flags', direction='lower'),
                    loudness=dict(section='lead', peak_limit_dbfs=-0.5))
        self.assertEqual(res['verdict'], 'technical_candidate')
        self.assertEqual(res['keep'], 'candidate')
        self.assertFalse(res['reasons'])
        self.assertTrue(res['loudness_check']['ok'])
        self.assertIn('听感与意图匹配', res['unchecked'])

    def test_reverts_when_protected_item_regresses(self):
        base = _qc(flags=[[0.1, 'stretch'], [0.5, 'stretch']], lead_fs=0)
        cand = _qc(flags=[[0.1, 'stretch']], lead_fs=2)
        res = judge(self.cfg, base, self.cfg, cand, goal=dict(metric='flags', direction='lower'))
        self.assertEqual(res['verdict'], 'revert')
        self.assertEqual(res['keep'], 'baseline')
        self.assertTrue(any('lead.full_scale_samples' in r for r in res['reasons']))

    def test_incomplete_when_required_reading_disappears(self):
        base = _qc(flags=[[0.1, 'stretch']],
                   mix=dict(rms_dbfs=-14.0, peak_dbfs=-1.2, full_scale_samples=0),
                   encoded=dict(rms_dbfs=-14.0, peak_dbfs=-1.1, full_scale_samples=0))
        cand = _qc(flags=[])  # dropped mix & encoded
        res = judge(self.cfg, base, self.cfg, cand)
        self.assertEqual(res['verdict'], 'incomplete')
        self.assertEqual(res['keep'], 'baseline')
        self.assertIn('candidate.encoded', res['missing_readings'])
        self.assertIn('candidate.mix', res['missing_readings'])

    def test_reverts_when_loudness_restore_causes_peak_overload(self):
        base = _qc(flags=[[0.1, 'stretch']], lead_rms=-14.0, lead_peak=-1.5)
        cand = _qc(flags=[], lead_rms=-18.0, lead_peak=-1.0)
        res = judge(self.cfg, base, self.cfg, cand,
                    goal=dict(metric='flags', direction='lower'),
                    loudness=dict(section='lead', peak_limit_dbfs=-0.5))
        self.assertEqual(res['verdict'], 'revert')
        self.assertEqual(res['keep'], 'baseline')
        self.assertFalse(res['loudness_check']['peak_ok'])
        self.assertEqual(res['loudness_check']['restore_db'], 4.0)
        self.assertEqual(res['loudness_check']['restored_peak_dbfs'], 3.0)
        self.assertTrue(any('loudness_restore_overload' in r for r in res['reasons']))

    def test_reverts_when_loudness_coupled_goal_is_lost_after_restore(self):
        # Candidate appears closer to target peak only because overall level dropped by 3 dB.
        base = _qc(lead_rms=-16.0, lead_peak=-2.0)
        cand = _qc(lead_rms=-19.0, lead_peak=-5.0)
        res = judge(self.cfg, base, self.cfg, cand,
                    goal=dict(metric='lead.peak_dbfs', direction='lower', min_improve=0.5),
                    loudness=dict(section='lead', peak_limit_dbfs=-0.1))
        self.assertEqual(res['verdict'], 'revert')
        self.assertEqual(res['keep'], 'baseline')
        self.assertTrue(res['loudness_check']['peak_ok'])
        self.assertFalse(res['loudness_check']['goals_still_ok'])
        self.assertIn('goal_lost_after_loudness_restore', res['reasons'])

    def test_target_goal_and_custom_metrics_with_band_protection(self):
        base = _qc(flags=[])
        cand = _qc(flags=[])
        res = judge(self.cfg, base, self.cfg, cand,
                    goal=dict(metric='note_rms_db', direction='target', target=-20.0, min_improve=1.0),
                    protect=[dict(metric='boundary_step', direction='band', max_delta=0.05)],
                    baseline_metrics=dict(note_rms_db=-24.0, boundary_step=0.04),
                    candidate_metrics=dict(note_rms_db=-20.5, boundary_step=0.06))
        self.assertEqual(res['verdict'], 'technical_candidate')
        self.assertEqual(res['goals'][0]['improvement'], 3.5)

    def test_judge_folders_via_api_without_audio_stack(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bdir, cdir = root / 'base', root / 'cand'
            bdir.mkdir()
            cdir.mkdir()
            dump(bdir / 'score.json', self.cfg)
            dump(cdir / 'score.json', self.cfg)
            dump(bdir / 'qc.json', _qc(flags=[[0.1, 'stretch']]))
            dump(cdir / 'qc.json', _qc(flags=[]))
            req = root / 'judge_req.json'
            dump(req, dict(baseline=str(bdir), candidate=str(cdir),
                           loudness=dict(section='lead', peak_limit_dbfs=-0.5)))
            res = api.call('judge', dict(request=str(req)))
            self.assertEqual(res['verdict'], 'technical_candidate')
            self.assertEqual(res['rollback_to'], str(bdir.resolve()))
            code = f"import api,sys;r=api.call('judge',{{'request':{str(req)!r}}});assert r['verdict']=='technical_candidate';assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)


if __name__ == '__main__':
    unittest.main()
