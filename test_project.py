"""Tests for score digest guard, event-level locks, allow_indices and dry-run preview."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import api
from project import digest, dump, event_id, preview_revise, revise


class ProjectGuardsTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(
            format=1,
            bpm=120,
            room=0.1,
            lead=[[0.0, 60, 0.3, 1.0], [0.4, 62, 0.3, 1.0], [0.8, 64, 0.3, 1.0]],
            lyrics=['哦', '马', '吉'],
            expression={'0': {'gain_db': [[0, 0]]}, '1': {'gain_db': [[0, -1]]}},
        )

    def test_digest_ignores_history_and_detects_stale_parent(self):
        d1 = digest(self.base)
        with_hist = dict(self.base, history=[dict(parent='v0', feedback='x', fields=['room'], verified_locks=[])])
        self.assertEqual(d1, digest(with_hist))
        patch = dict(room=0.2)
        amended = revise(self.base, patch, '加一点混响', ['lead'], 'v1', expected_digest=d1[:16])
        self.assertEqual(amended['history'][-1]['parent_digest'], d1)
        with self.assertRaises(ValueError):
            revise(self.base, patch, '过期摘要', ['lead'], 'v1', expected_digest='0' * 16)

    def test_event_level_lock_allows_neighbor_edit_and_blocks_locked_note(self):
        new_lead = [list(x) for x in self.base['lead']]
        new_lead[1][1] = 65  # edit note 1 while locking note 0 and 2
        amended = revise(self.base, dict(lead=new_lead), '只改第2音', ['lead.0', 'lead.2'], 'v1')
        self.assertEqual(amended['lead'][1][1], 65)
        bad_lead = [list(x) for x in self.base['lead']]
        bad_lead[0][1] = 61
        with self.assertRaises(ValueError):
            revise(self.base, dict(lead=bad_lead), '误改锁区', ['lead.0-1'], 'v1')

    def test_allow_indices_restricts_edits_to_selected_events(self):
        new_lead = [list(x) for x in self.base['lead']]
        new_lead[1][0] = 0.38
        amended = revise(self.base, dict(lead=new_lead), '微调第2音起音', [], 'v1', allow_indices='1')
        self.assertEqual(amended['lead'][1][0], 0.38)
        self.assertEqual(amended['history'][-1]['allow_indices'], [1])
        new_lead[2][0] = 0.78
        with self.assertRaises(ValueError):
            revise(self.base, dict(lead=new_lead), '越界修改', [], 'v1', allow_indices='1')

    def test_preview_revise_reports_events_windows_and_does_not_mutate(self):
        new_lead = [list(x) for x in self.base['lead']]
        new_lead[1][0] = 0.36
        d0 = digest(self.base)
        plan = preview_revise(self.base, dict(lead=new_lead), locks=['lead.0', 'lead.2'],
                              allow_indices='1', expected_digest=d0, pre_ms=40)
        self.assertTrue(plan['dry_run'])
        self.assertEqual(plan['parent_digest'], d0)
        self.assertNotEqual(plan['after_digest'], d0)
        self.assertEqual(len(plan['changed_events']), 1)
        self.assertEqual(plan['changed_events'][0]['index'], 1)
        self.assertEqual(plan['changed_events'][0]['event_id'], event_id(self.base, 1))
        self.assertEqual(plan['protected_indices'], [0, 2])
        self.assertEqual(plan['edit_window_s'], [0.36, 0.7])
        self.assertEqual(plan['transition_window_s'], [0.32, 0.7])
        self.assertTrue(plan['dry_only_local_invariant'])
        self.assertEqual(self.base['lead'][1][0], 0.4)

    def test_preview_revise_cli_and_api_without_audio_stack(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            score = root / 'score.json'
            patch = root / 'patch.json'
            dump(score, self.base)
            new_lead = [list(x) for x in self.base['lead']]
            new_lead[2][3] = 0.9
            dump(patch, dict(lead=new_lead))
            res = api.call('preview-revise', dict(score=str(score), patch=str(patch),
                                                  lock=['lead.0-1'], allow='2',
                                                  expected_digest=digest(self.base)[:16]))
            self.assertTrue(res['dry_run'])
            self.assertEqual([e['index'] for e in res['changed_events']], [2])
            code = f"import api,sys;r=api.call('preview-revise',{{'score':{str(score)!r},'patch':{str(patch)!r},'allow':'2'}});assert r['dry_run'];assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)


if __name__ == '__main__':
    unittest.main()
