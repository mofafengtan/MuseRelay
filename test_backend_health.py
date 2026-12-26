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

    def test_minimax_online_does_not_imply_ready(self):
        with patch.object(health, '_get', return_value=dict(ok=True, model_ready=False, loaded=False)):
            result = health.probe('local')
            self.assertTrue(result['online'])
            self.assertFalse(result['ready'])

    def test_offline_report_and_dry_run_are_not_proof(self):
        with patch.object(health, 'probe', side_effect=AssertionError('unexpected network')):
            report = diffusion.status()['backends']
            for row in report.values():
                self.assertIsNone(row['online'])
                self.assertIsNone(row['generation_verified'])
            dry = diffusion.generate(dict(backend='acestep', prompt='probe',dry_run=True),'unused')
            self.assertIsNone(dry['ready'])
            self.assertIsNone(dry['generation_verified'])

    def test_evidence_tamper_and_endpoint_mismatch(self):
        import json
        import hashlib
        with tempfile.TemporaryDirectory() as d, patch.object(health, 'valid_audio', return_value=True):
            root = Path(d)
            data = b'fixture'
            record = dict(model='ace-step-1.5', endpoint='local', status='completed', generation_verified=True,
                          audio_file='generated.wav', sha256=hashlib.sha256(data).hexdigest())
            (root/'diffusion.json').write_text(json.dumps(record))
            (root/'generated.wav').write_bytes(data)
            endpoints = {'ace-step-1.5':'local'}
            self.assertEqual(health.evidence(d,endpoints)[0],'ace-step-1.5')
            with self.assertRaises(ValueError):
                health.evidence(d,{'ace-step-1.5':'different'})
            (root/'generated.wav').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                health.evidence(d,endpoints)

    def test_start_requires_boolean(self):
        with self.assertRaises(ValueError):
            diffusion.backends(dict(start_ace='yes'))
        with self.assertRaises(ValueError):
            diffusion.backends(dict(firefox='edge'))

    def test_cloud_probe_never_posts_or_forwards_api_credentials(self):
        from urllib.error import HTTPError
        url = 'https://example.invalid/v1/generate'
        with patch('urllib.request.build_opener') as factory:
            send = factory.return_value.open
            send.side_effect = HTTPError(url, 405, 'method', {}, None)
            self.assertTrue(health.cloud_probe(url)['online'])
            request = send.call_args.args[0]
            self.assertEqual(request.get_method(), 'HEAD')
            self.assertFalse(request.headers)
            self.assertIsNone(request.data)
            self.assertIsNone(health.cloud_probe(url + '?private=1')['online'])
            send.assert_called_once()
