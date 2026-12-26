import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import backend_health as health
import diffusion


class LocalBackendTests(unittest.TestCase):
    def test_graph_check(self):
        graph = diffusion.build_ace_workflow({'prompt': 'test'})
        stats = dict(system={}, devices=[])
        loader = dict(CheckpointLoaderSimple={'input': {'required': {'ckpt_name': [[]]}}})
        with patch.object(health, '_get', side_effect=[stats, loader]):
            self.assertEqual(health.probe('local', graph)['reason'], 'missing_checkpoint')
        loader['CheckpointLoaderSimple']['input']['required']['ckpt_name'][0].append(diffusion.DEFAULT_ACE_CHECKPOINT)
        with patch.object(health, '_get', side_effect=[stats, loader, {}]):
            self.assertEqual(health.probe('local', graph)['reason'], 'missing_node')

    def test_autostart_boundaries(self):
        off = dict(online=False, ready=False, reason='refused')
        with patch.object(health, 'probe', return_value=off), patch.object(health.subprocess, 'Popen') as spawn:
            for url in ('http://remote:8188', 'http://localhost:8188/test', 'http://127.0.0.1:80'):
                self.assertFalse(health.ensure_ace(url, {}, None, ('root', 'py'))['ready'])
            self.assertIs(health.ensure_ace(diffusion.DEFAULT_COMFYUI_URL, {}, None, (), start=False), off)
            spawn.assert_not_called()

    def test_cold_start_and_reuse(self):
        off = dict(online=False, ready=False, reason='refused')
        on = dict(online=True, ready=True, reason='ready')
        with tempfile.TemporaryDirectory() as d, patch.object(health, 'probe', side_effect=[off, off, on, on]), \
                patch.object(health.subprocess, 'Popen') as spawn:
            spawn.return_value.poll.return_value = None
            args = ('http://127.0.0.1:8188', {}, Path(d), ('root', 'python'))
            self.assertTrue(health.ensure_ace(*args)['started'])
            self.assertEqual(health.ensure_ace(*args), on)
            spawn.assert_called_once()
            self.assertIn('127.0.0.1', spawn.call_args.args[0])

    def test_config_endpoint_used_for_real_request(self):
        with patch.dict('os.environ', {}, clear=True), patch.object(diffusion, 'load_user_config',
                return_value={'minimax_url': 'http://example.invalid:8002/'}):
            _, meta = diffusion.build_payload({'backend': 'minimax-music3', 'prompt': 'test'})
            self.assertEqual(meta['endpoint'], 'http://example.invalid:8002')
