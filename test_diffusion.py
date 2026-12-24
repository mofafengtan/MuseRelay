"""Tests for optional Lyria 4 diffusion backend (offline unit tests + safety guards)."""
import base64
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import api
import diffusion
from project import dump, read_json
import release


class DiffusionLyria4Tests(unittest.TestCase):
    def test_build_payload_text_lyrics_multiturn_and_upload_guard(self):
        body, meta = diffusion.build_payload(dict(
            prompt='warm acoustic guitar night drive',
            lyrics='[Verse 1]\nCity lights',
            previous_interaction_id='inter_001',
            format='wav',
            seed=7,
        ))
        self.assertEqual(body['model'], 'lyria-4')
        self.assertEqual(body['previous_interaction_id'], 'inter_001')
        self.assertEqual(body['response_format']['mime_type'], 'audio/wav')
        self.assertEqual(body['generation_config'], {'seed': 7})
        self.assertIn('Lyrics:', body['input'])
        self.assertEqual(meta['output_mime'], 'audio/wav')

        with tempfile.TemporaryDirectory() as td:
            ref = Path(td) / 'groove.wav'
            ref.write_bytes(b'RIFF0000WAVE')
            # Must reject reference_audio upload unless explicitly confirmed
            with self.assertRaises(ValueError):
                diffusion.build_payload(dict(prompt='keep groove', reference_audio=str(ref)))
            body2, meta2 = diffusion.build_payload(dict(
                prompt='keep groove',
                reference_audio=str(ref),
                confirm_upload=True,
            ))
            self.assertIsInstance(body2['input'], list)
            self.assertEqual(body2['input'][1]['type'], 'audio')
            self.assertEqual(body2['input'][1]['mime_type'], 'audio/wav')
            self.assertEqual(base64.b64decode(body2['input'][1]['data']), b'RIFF0000WAVE')
            self.assertEqual(meta2['reference']['bytes'], 12)

    def test_find_api_key_priority_and_release_forbidden_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / diffusion.KEY_FILE).write_text('# comment\nfile-secret-key\n', encoding='utf-8')
            key, src = diffusion.find_api_key(env={}, search_dirs=[root])
            self.assertEqual(key, 'file-secret-key')
            self.assertEqual(src, f'file:{diffusion.KEY_FILE}')
            key2, src2 = diffusion.find_api_key(env={'GEMINI_API_KEY': 'env-secret'}, search_dirs=[root])
            self.assertEqual(key2, 'env-secret')
            self.assertEqual(src2, 'env:GEMINI_API_KEY')
        with self.assertRaises(ValueError):
            release.check_archive_name(diffusion.KEY_FILE)

    def test_generate_sdk_and_rest_mocked_and_refuses_overwrite(self):
        fake_wav = b'RIFF\x24\x00\x00\x00WAVEfmt mockdata'
        fake_b64 = base64.b64encode(fake_wav).decode('ascii')
        sdk_resp = types.SimpleNamespace(
            id='ix_sdk_123',
            status='completed',
            output_text='[Verse 1] Plan',
            errors=None,
            output_audio=types.SimpleNamespace(
                data=fake_b64,
                mime_type='audio/wav',
                sample_rate=48000,
                channels=2,
                uri=None,
            ),
        )
        rest_resp = dict(
            id='ix_rest_456',
            status='COMPLETED',
            output_text='[Chorus] Edited',
            output_audio=dict(mimeType='audio/mp3', data=fake_b64),
        )
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / 'take1'
            with patch.object(diffusion, 'find_api_key', return_value=('fake-key', 'env:GEMINI_API_KEY')), \
                 patch.object(diffusion, '_call_sdk', return_value=sdk_resp):
                res1 = diffusion.generate(dict(prompt='test track', format='wav'), out1, transport='google-genai')
            self.assertEqual(res1['interaction_id'], 'ix_sdk_123')
            self.assertEqual(res1['audio_file'], 'generated.wav')
            self.assertEqual(res1['sha256'], hashlib.sha256(fake_wav).hexdigest())
            self.assertEqual((out1 / 'generated.wav').read_bytes(), fake_wav)
            self.assertFalse(read_json(out1 / 'diffusion.json')['editable_score'])
            with self.assertRaises(FileExistsError):
                diffusion.generate(dict(prompt='test track'), out1, transport='google-genai')

            out2 = Path(td) / 'take2'
            with patch.object(diffusion, 'find_api_key', return_value=('fake-key', 'env:GEMINI_API_KEY')), \
                 patch.object(diffusion, '_call_rest', return_value=rest_resp):
                res2 = diffusion.generate(
                    dict(prompt='edit bridge', previous_interaction_id='ix_sdk_123', format='mp3'),
                    out2,
                    transport='urllib-rest',
                )
            self.assertEqual(res2['interaction_id'], 'ix_rest_456')
            self.assertEqual(res2['previous_interaction_id'], 'ix_sdk_123')
            self.assertEqual(res2['audio_file'], 'generated.mp3')

    def test_dry_run_via_api_without_audio_stack(self):
        with tempfile.TemporaryDirectory() as td:
            req = Path(td) / 'req.json'
            out = Path(td) / 'never_created'
            dump(req, dict(prompt='indie synth pop 120 bpm', format='wav', dry_run=True))
            res = api.call('diffuse', dict(request=str(req), out=str(out)))
            self.assertTrue(res['dry_run'])
            self.assertEqual(res['request_preview']['model'], 'lyria-4')
            self.assertFalse(out.exists())
            code = f"import api,sys;r=api.call('diffuse',{{'request':{str(req)!r},'out':{str(out)!r}}});assert r['dry_run'];assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)


if __name__ == '__main__':
    unittest.main()
