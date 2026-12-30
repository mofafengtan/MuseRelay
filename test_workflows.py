"""Tests for decoupled workflow module discovery, matching, override and CLI."""
import tempfile
import unittest
from pathlib import Path

from api import call
import workflows


class WorkflowTests(unittest.TestCase):
    def test_builtin_list_and_show(self):
        res = call('workflow', {'action': 'list'})
        ids = {w['id'] for w in res['workflows']}
        self.assertIn('phonk-ultrafunk', ids)
        self.assertIn('orchestral-touhou', ids)
        detail = call('workflow', {'action': 'show', 'name': 'phonk-ultrafunk'})
        self.assertEqual(detail['id'], 'phonk-ultrafunk')
        self.assertEqual(detail['status'], 'verified')
        self.assertIn('Drop', detail['content'])

    def test_match_routes_by_genre(self):
        res = call('workflow', {'action': 'match', 'query': '做一个东方纯器乐管弦哈基米'})
        self.assertTrue(res['matches'])
        self.assertEqual(res['matches'][0]['id'], 'orchestral-touhou')

        res2 = call('workflow', {'action': 'match', 'query': 'ultrafunk phonk 多 drop 护鼓'})
        self.assertTrue(res2['matches'])
        self.assertEqual(res2['matches'][0]['id'], 'phonk-ultrafunk')

    def test_no_audio_transcription_routes_when_model_cannot_listen(self):
        listed = call('workflow', {'action': 'list'})
        by_id = {w['id']: w for w in listed['workflows']}
        self.assertEqual(by_id['no-audio-transcription']['status'], 'experimental')
        res = call('workflow', {'action': 'match', 'query': '我不能听音频 钢琴曲 扒谱 做哈基米'})
        self.assertEqual(res['matches'][0]['id'], 'no-audio-transcription')
        detail = call('workflow', {'action': 'show', 'name': 'no-audio-transcription'})
        self.assertIn('导音叠轨', detail['content'])
        self.assertIn('未做原生听觉验收', detail['content'])

    def test_external_dir_adds_and_overrides(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / 'custom-rock.md').write_text(
                '---\nid: custom-rock\ntitle: 摇滚测试工作流\nstatus: experimental\n'
                'tags: [rock, guitar]\ntriggers: [摇滚, rock]\nsummary: 测试外挂工作流\n---\n\n# 摇滚\n正文\n',
                encoding='utf-8',
            )
            (p / 'phonk-ultrafunk.md').write_text(
                '---\nid: phonk-ultrafunk\ntitle: 覆盖版 Phonk\nstatus: custom\n'
                'tags: [phonk]\ntriggers: [phonk]\nsummary: 外部覆盖\n---\n\n# 覆盖\n新规则\n',
                encoding='utf-8',
            )
            listed = workflows.list_workflows(extra_dir=p)
            by_id = {w['id']: w for w in listed['workflows']}
            self.assertIn('custom-rock', by_id)
            self.assertEqual(by_id['custom-rock']['source'], 'external')
            self.assertEqual(by_id['phonk-ultrafunk']['title'], '覆盖版 Phonk')
            self.assertEqual(by_id['phonk-ultrafunk']['source'], 'external')
            shown = workflows.show_workflow('phonk-ultrafunk', extra_dir=p)
            self.assertIn('新规则', shown['content'])

    def test_invalid_action_or_missing_name(self):
        with self.assertRaises(ValueError):
            call('workflow', {'action': 'unknown'})
        with self.assertRaises(ValueError):
            call('workflow', {'action': 'show'})
        with self.assertRaises(KeyError):
            call('workflow', {'action': 'show', 'name': 'non-existent'})


if __name__ == '__main__':
    unittest.main()
