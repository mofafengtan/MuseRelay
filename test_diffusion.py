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

            # Real v1beta/interactions REST shape: audio and text inside steps[].content[]
            steps_resp = dict(
                id='ix_steps_789',
                status='completed',
                steps=[
                    dict(type='user_input', content=[dict(type='text', text='prompt')]),
                    dict(type='model_output', content=[
                        dict(type='text', text='[Verse] Generated lyrics'),
                        dict(type='audio', mime_type='audio/mp3', data=fake_b64, sample_rate=48000, channels=2),
                    ]),
                ],
            )
            out3 = Path(td) / 'take3'
            with patch.object(diffusion, 'find_api_key', return_value=('fake-key', 'env:GEMINI_API_KEY')), \
                 patch.object(diffusion, '_call_rest', return_value=steps_resp):
                res3 = diffusion.generate(dict(prompt='steps test', format='mp3'), out3, transport='urllib-rest')
            self.assertEqual(res3['interaction_id'], 'ix_steps_789')
            self.assertEqual(res3['output_text'], '[Verse] Generated lyrics')
            self.assertEqual(res3['audio_file'], 'generated.mp3')
            self.assertEqual((out3 / 'generated.mp3').read_bytes(), fake_wav)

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

    def test_local_ace_step_and_minimax_backends_dry_run_and_mocked(self):
        fake_flac = b'fLaCmockaudio'
        fake_wav = b'RIFF\x24\x00\x00\x00WAVEfmt mock'
        with tempfile.TemporaryDirectory() as td:
            out_ace = Path(td) / 'ace_take'
            dry = diffusion.generate(
                dict(backend='ace-step-1.5', prompt='city pop 118 bpm', lyrics='[Verse]\n夜风', duration=20, dry_run=True),
                out_ace,
            )
            self.assertTrue(dry['dry_run'])
            self.assertTrue(dry['configured'])
            self.assertIsNone(dry['ready'])
            self.assertIsNone(dry['generation_verified'])
            self.assertEqual(dry['request_preview']['prompt']['3']['class_type'], 'TextEncodeAceStepAudio1.5')
            self.assertFalse(out_ace.exists())

            with patch.object(diffusion.health, 'ensure_ace', return_value={'ready': True}), patch.object(diffusion, '_call_comfyui', return_value=dict(
                interaction_id='comfy_01', status='completed', output_text=None,
                mime_type='audio/flac', sample_rate=48000, channels=2, audio_bytes=fake_flac,
            )):
                res_ace = diffusion.generate(
                    dict(backend='acestep', prompt='city pop 118 bpm', duration=20),
                    out_ace,
                )
            self.assertEqual(res_ace['provenance'], 'local_diffusion_asset')
            self.assertEqual(res_ace['audio_file'], 'generated.flac')
            self.assertEqual((out_ace / 'generated.flac').read_bytes(), fake_flac)

            out_mm = Path(td) / 'mm_take'
            with patch.object(diffusion, '_call_minimax_http', return_value=dict(
                interaction_id='mm_01', status='completed', output_text=None,
                mime_type='audio/wav', sample_rate=44100, channels=2, audio_bytes=fake_wav,
            )):
                res_mm = diffusion.generate(
                    dict(backend='minimax', prompt='indie rock 132 bpm', lyrics='[Chorus]\nRun', duration=25),
                    out_mm,
                )
            self.assertEqual(res_mm['model'], 'minimax-music3')
            self.assertEqual(res_mm['audio_file'], 'generated.wav')
            self.assertEqual((out_mm / 'generated.wav').read_bytes(), fake_wav)

    def test_minimax_cloud_api_dry_run_key_guard_and_hex_decode(self):
        fake_mp3 = b'ID3\x04\x00minimaxcloudmp3'
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / diffusion.MINIMAX_KEY_FILE).write_text('# key\nmm-file-key\n', encoding='utf-8')
            k1, s1 = diffusion.find_minimax_api_key(env={}, search_dirs=[root])
            self.assertEqual((k1, s1), ('mm-file-key', f'file:{diffusion.MINIMAX_KEY_FILE}'))
            k2, s2 = diffusion.find_minimax_api_key(env={'MINIMAX_API_KEY': 'mm-env-key'}, search_dirs=[root])
            self.assertEqual((k2, s2), ('mm-env-key', 'env:MINIMAX_API_KEY'))
            with self.assertRaises(ValueError):
                release.check_archive_name(diffusion.MINIMAX_KEY_FILE)

            out_dry = root / 'mm_cloud_dry'
            dry_cn = diffusion.generate(dict(backend='minimax-cloud', prompt='温暖城市夜景流行', dry_run=True), out_dry)
            self.assertTrue(dry_cn['dry_run'])
            self.assertEqual(dry_cn['endpoint'], diffusion.DEFAULT_MINIMAX_CLOUD_CN)
            self.assertEqual(dry_cn['request_preview']['model'], 'music-3.0')
            self.assertTrue(dry_cn['request_preview']['is_instrumental'])

            dry_intl = diffusion.generate(dict(
                backend='music-3.0', region='intl', prompt='synthwave', lyrics='[Verse]\nNight drive', format='wav', dry_run=True
            ), out_dry)
            self.assertEqual(dry_intl['endpoint'], diffusion.DEFAULT_MINIMAX_CLOUD_INTL)
            self.assertEqual(dry_intl['request_preview']['audio_setting']['format'], 'wav')

            # Mock urlopen for hex response decoding
            class _FakeResp:
                def __init__(self, payload):
                    self._b = payload
                def read(self):
                    return self._b
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    return False

            api_json = (
                '{"base_resp":{"status_code":0,"status_msg":"success"},'
                '"trace_id":"tr_mm_001",'
                '"extra_info":{"music_sample_rate":44100,"music_channel":2},'
                f'"data":{{"audio":"{fake_mp3.hex()}"}}}}'
            ).encode('utf-8')
            out_live = root / 'mm_cloud_out'
            with patch.object(diffusion, 'find_minimax_api_key', return_value=('mm-test-key', 'env:MINIMAX_API_KEY')), \
                 patch('urllib.request.urlopen', return_value=_FakeResp(api_json)):
                res = diffusion.generate(dict(backend='minimax-cloud', prompt='city pop', lyrics='[Verse]\n霓虹'), out_live)
            self.assertEqual(res['model'], 'music-3.0')
            self.assertEqual(res['transport'], 'minimax-cloud-rest')
            self.assertEqual(res['interaction_id'], 'tr_mm_001')
            self.assertEqual((out_live / 'generated.mp3').read_bytes(), fake_mp3)

    def test_diffuse_to_score_backing_extract_and_preview_revise_loop(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            diff_dir = root / 'lyria_take'
            diff_dir.mkdir()
            audio = diff_dir / 'generated.mp3'
            audio.write_bytes(b'ID3\x04\x00mockmp3')
            dump(diff_dir / 'diffusion.json', dict(
                model='lyria-4',
                interaction_id='ix_bridge_01',
                audio_file='generated.mp3',
                sha256='abc123',
                output_text=(
                    '# Midnight Ride\n'
                    '> Warm indie pop\n'
                    '> bpm: 116\n\n'
                    '## Verse\n'
                    '晚风吹过霓虹的街角\n'
                    '耳机里循环着旧歌谣\n'
                ),
            ))

            # 1) dry_run via api without audio stack
            dry_req = root / 'bridge_dry.json'
            out_never = root / 'never_created'
            dump(dry_req, dict(source=str(diff_dir), mode='extract', dry_run=True))
            dry = api.call('diffuse-to-score', dict(request=str(dry_req), out=str(out_never)))
            self.assertTrue(dry['dry_run'])
            self.assertEqual(dry['bpm'], 116)
            self.assertEqual(dry['idea'], 'Midnight Ride')
            self.assertTrue(dry['lyrics_detected'])
            self.assertIn('晚风吹过霓虹的街角', dry['lyrics_preview'])
            self.assertFalse(out_never.exists())
            code = f"import api,sys;r=api.call('diffuse-to-score',{{'request':{str(dry_req)!r},'out':{str(out_never)!r}}});assert r['dry_run'];assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)

            # 2) backing mode -> editable score.json -> preview-revise with expected_digest
            back_req = root / 'bridge_back.json'
            out_back = root / 'proj_back'
            dump(back_req, dict(
                source=str(diff_dir),
                mode='backing',
                lead=[[0.5, 64, 0.5, 1.0], [1.0, 67, 0.5, 0.9]],
            ))
            res_back = api.call('diffuse-to-score', dict(request=str(back_req), out=str(out_back)))
            self.assertTrue(res_back['editable_score'])
            self.assertEqual(res_back['bpm'], 116)
            self.assertEqual(res_back['notes'], 2)
            self.assertEqual(Path(res_back['backing']), audio.resolve())
            score_back = read_json(out_back / 'score.json')
            self.assertEqual(score_back['arrangement'], [])
            self.assertEqual(score_back['source_diffusion']['interaction_id'], 'ix_bridge_01')

            patch_file = root / 'patch.json'
            dump(patch_file, dict(backing_db=-7))
            prev = api.call('preview-revise', dict(
                score=res_back['score_path'],
                patch=str(patch_file),
                expected_digest=res_back['digest'],
            ))
            self.assertEqual(prev['parent_digest'], res_back['digest'])
            self.assertIn('backing_db', prev['changed_fields'])
            with self.assertRaises(FileExistsError):
                api.call('diffuse-to-score', dict(request=str(back_req), out=str(out_back)))

            # 3) extract mode (mocked extraction.extract) wires backing.wav, bpm, idea, provenance
            def _fake_extract(req, out_folder):
                out_folder = Path(out_folder)
                out_folder.mkdir(parents=True, exist_ok=False)
                (out_folder / 'backing.wav').write_bytes(b'RIFF0000WAVE')
                dump(out_folder / 'score.json', dict(
                    format=1,
                    bpm=120,
                    lead=[[0.2, 62, 0.4, 1.0], [0.7, 65, 0.4, 0.95]],
                    timbre='bell',
                    lead_db=0,
                    backing_db=-5,
                    room=0,
                    arrangement=[],
                    text_tokens=['晚', '风'],
                ))
                return dict(mode=req['mode'], notes=2, assigned=2, flags=[])

            ext_req = root / 'bridge_ext.json'
            out_ext = root / 'proj_ext'
            dump(ext_req, dict(source=str(diff_dir), mode='extract'))
            fake_mod = types.ModuleType('extraction')
            fake_mod.extract = _fake_extract
            with patch.dict(sys.modules, {'extraction': fake_mod}):
                res_ext = api.call('diffuse-to-score', dict(request=str(ext_req), out=str(out_ext)))
            self.assertEqual(res_ext['mode'], 'extract')
            self.assertEqual(res_ext['bpm'], 116)
            self.assertEqual(Path(res_ext['backing']), (out_ext / 'backing.wav').resolve())
            score_ext = read_json(out_ext / 'score.json')
            self.assertEqual(score_ext['idea'], 'Midnight Ride')
            self.assertEqual(score_ext['text_tokens'], ['晚', '风'])
            self.assertEqual(score_ext['source_diffusion']['bridge_mode'], 'extract')

    def test_web_ingest_direct_watch_dir_dry_run_and_chain_to_score(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dl_dir = root / 'downloads'
            dl_dir.mkdir()
            old_audio = dl_dir / 'older_track.mp3'
            old_audio.write_bytes(b'ID3\x04\x00oldtrack')
            os.utime(old_audio, (1000, 1000))
            partial = dl_dir / 'in_progress.mp3.crdownload'
            partial.write_bytes(b'partial')
            new_audio = dl_dir / 'lyria_night_ride.mp3'
            new_audio.write_bytes(b'ID3\x04\x00newwebtrack')
            os.utime(new_audio, (2000, 2000))

            # 1) watch_dir + since_epoch dry_run without heavy audio stack
            dry_req = root / 'web_dry.json'
            out_never = root / 'never_created'
            dump(dry_req, dict(
                watch_dir=str(dl_dir),
                since_epoch=1500,
                platform='gemini-web',
                model='lyria-web',
                title='Night Ride',
                bpm=118,
                lyrics='晚风吹过街角',
                dry_run=True,
                to_score=dict(mode='backing'),
            ))
            dry = api.call('web-ingest', dict(request=str(dry_req), out=str(out_never)))
            self.assertTrue(dry['dry_run'])
            self.assertEqual(Path(dry['source_audio']), new_audio.resolve())
            self.assertTrue(dry['will_chain_to_score'])
            self.assertFalse(out_never.exists())
            code = f"import api,sys;r=api.call('web-ingest',{{'request':{str(dry_req)!r},'out':{str(out_never)!r}}});assert r['dry_run'];assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)

            # 2) Full ingest + chain to editable backing score.json
            live_req = root / 'web_live.json'
            out_web = root / 'web_take'
            dump(live_req, dict(
                watch_dir=str(dl_dir),
                since_epoch=1500,
                platform='gemini-web',
                model='lyria-web',
                title='Night Ride',
                bpm=118,
                prompt='warm mandarin indie pop',
                lyrics='晚风吹过街角\n明天更闪耀',
                source_url='https://gemini.google.com/app',
                to_score=dict(mode='backing'),
            ))
            res = api.call('web-ingest', dict(request=str(live_req), out=str(out_web)))
            self.assertEqual(res['provenance'], 'web_diffusion_asset')
            self.assertEqual(res['platform'], 'gemini-web')
            self.assertEqual(res['audio_file'], 'generated.mp3')
            self.assertEqual(res['original_file'], 'lyria_night_ride.mp3')
            self.assertEqual((out_web / 'generated.mp3').read_bytes(), b'ID3\x04\x00newwebtrack')
            self.assertIsNotNone(res['score_bridge'])
            self.assertTrue(res['score_bridge']['editable_score'])
            self.assertEqual(res['score_bridge']['bpm'], 118)
            score = read_json(out_web / 'project' / 'score.json')
            self.assertEqual(score['idea'], 'Night Ride')
            self.assertEqual(Path(score['backing']), (out_web / 'generated.mp3').resolve())
            self.assertEqual(score['source_diffusion']['model'], 'lyria-web')

            with self.assertRaises(FileExistsError):
                api.call('web-ingest', dict(request=str(live_req), out=str(out_web)))

    def test_shared_user_config_auth_migrate_proxy_and_never_leaks_secret(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cfg_dir = root / 'user_cfg'
            legacy_dir = root / 'legacy_skill'
            legacy_dir.mkdir()
            (legacy_dir / diffusion.KEY_FILE).write_text('secret-gemini-paid-xyz\n', encoding='utf-8')
            (legacy_dir / diffusion.MINIMAX_KEY_FILE).write_text('secret-minimax-abc\n', encoding='utf-8')
            env = {'MUSERELAY_CONFIG_DIR': str(cfg_dir)}

            # Migrate from legacy skill directory into shared ~/.config/muserelay/config.json
            mig = diffusion.auth(dict(
                action='migrate',
                search_dirs=[str(legacy_dir)],
                proxy='http://127.0.0.1:7890',
            ), env=env)
            self.assertTrue(mig['config_exists'])
            self.assertTrue(mig['gemini_api_key']['configured'])
            self.assertEqual(mig['gemini_api_key']['source'], 'config:user-config')
            self.assertEqual(mig['proxy'], 'http://127.0.0.1:7890')
            # Never expose raw secrets in auth output
            self.assertNotIn('secret-gemini-paid-xyz', str(mig))
            self.assertNotIn('secret-minimax-abc', str(mig))

            # Another agent/skill dir with NO local-gemini-key.txt still finds the shared key & proxy
            key, src = diffusion.find_api_key(env=env)
            self.assertEqual((key, src), ('secret-gemini-paid-xyz', 'config:user-config'))
            self.assertEqual(diffusion.find_proxy(env=env), 'http://127.0.0.1:7890')

            # Reset clears selected fields cleanly
            # Isolate the legacy fallback from real local settings in installed copies.
            with patch.object(diffusion, '__file__', str(root / 'empty_skill' / 'diffusion.py')):
                rst = diffusion.auth(dict(action='reset', keys=['proxy', 'minimax_api_key']), env=env)
            self.assertIsNone(rst['proxy'])
            self.assertFalse(rst['minimax_api_key']['configured'])
            self.assertTrue(rst['gemini_api_key']['configured'])

    def test_sound_host_boundary(self):
        req = dict(backend='sound', prompt='soft piano', seconds=19.2)
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)/'take'
            result = diffusion.generate(req, dest)
            self.assertEqual(result['status'], 'requires_host')
            self.assertEqual(result['request_preview']['caption']['description'], req['prompt'])
            for bad in [dict(seconds=181),dict(seconds=0.11),dict(lyrics='text')]:
                with self.assertRaises(ValueError):
                    diffusion.generate(dict(req, **bad), dest)
            badfile = Path(td)/'invalid.wav'
            badfile.write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                diffusion.generate(dict(req,audio=str(badfile)),dest)
            self.assertFalse(dest.exists())

    def test_gemini_web_lyria3_constraints_dry_run_and_mocked_firefox(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dl_dir = root / 'downloads'
            dl_dir.mkdir()
            img = root / 'cover.png'
            img.write_bytes(b'\x89PNG\r\n\x1a\nmock')

            # Rejects Lyria 4-only features clearly
            for bad_req in (
                dict(backend='gemini-web', prompt='pop', previous_interaction_id='ix_1'),
                dict(backend='lyria3-web', prompt='pop', seed=42),
                dict(backend='gemini-web-lyria3', prompt='pop', reference_audio=str(img)),
                dict(backend='gemini-web-lyria3', prompt='pop', duration=120),
                dict(backend='gemini-web-lyria3', prompt='pop', format='wav'),
                dict(backend='gemini-web-lyria3', prompt='pop', reference_image=str(img)),
            ):
                with self.assertRaises(ValueError):
                    diffusion.build_payload(bad_req)

            # Dry run via api without importing audio stack, with reference_image confirmed
            req_dry = root / 'gl_dry.json'
            out_never = root / 'never_created'
            dump(req_dry, dict(
                backend='gemini-web',
                prompt='warm acoustic indie pop',
                lyrics='晚风吹过霓虹的街角',
                bpm=116,
                reference_image=str(img),
                confirm_upload=True,
                watch_dir=str(dl_dir),
                dry_run=True,
            ))
            dry = api.call('diffuse', dict(request=str(req_dry), out=str(out_never)))
            self.assertTrue(dry['dry_run'])
            self.assertEqual(dry['capabilities']['underlying_model'], 'lyria-3')
            self.assertTrue(dry['capabilities']['clip_only'])
            self.assertFalse(dry['capabilities']['supports_multiturn_edit'])
            self.assertFalse(dry['capabilities']['supports_seed'])
            self.assertFalse(dry['capabilities']['supports_reference_audio'])
            self.assertEqual(dry['request_preview']['browser'], 'firefox')
            self.assertNotIn('delegate_args', dry['request_preview'])
            self.assertFalse(out_never.exists())
            code = f"import api,sys;r=api.call('diffuse',{{'request':{str(req_dry)!r},'out':{str(out_never)!r}}});assert r['dry_run'];assert r['capabilities']['underlying_model']=='lyria-3';assert not {{'numpy','scipy','onnxruntime'}} & set(sys.modules)"
            subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parent, check=True)

            for invalid in ({'browser':'edge'}, {'cdp_port':9222}, {'tab_url':'https://example.com'},
                            {'reference_image':str(img),'confirm_upload':'false'}):
                with self.assertRaises(ValueError):
                    diffusion.build_payload(dict(backend='gemini-web', prompt='test', **invalid))
            with patch.object(diffusion.firefox, 'generate', side_effect=RuntimeError('needs_human')):
                with self.assertRaisesRegex(RuntimeError, 'needs_human'):
                    diffusion.generate(dict(backend='gemini-web', prompt='test'), root/'fail')
            self.assertFalse((root/'fail').exists())
            fake_mp3 = b'ID3mocked'
            out_ok = root / 'firefox_ok'
            with patch.object(diffusion.firefox, 'generate', return_value=dict(
                    audio_bytes=fake_mp3, mime_type='audio/mpeg', status='completed',
                    interaction_id=None, output_text='# Neon Breeze\n> bpm: 116', sample_rate=None, channels=None)):
                res = diffusion.generate(dict(backend='gemini-web', prompt='indie pop'), out_ok)
            self.assertEqual(res['model'], 'gemini-web-lyria3')
            self.assertEqual(res['transport'], 'firefox-bidi')
            self.assertEqual(res['provenance'], 'web_diffusion_asset')
            self.assertEqual(res['capabilities']['underlying_model'], 'lyria-3')
            self.assertEqual((out_ok / 'generated.mp3').read_bytes(), fake_mp3)

            # Chains directly into diffuse-to-score
            proj = diffusion.to_score(dict(source=str(out_ok), mode='backing'), root / 'gl_proj')
            self.assertEqual(proj['bpm'], 116)
            self.assertTrue(proj['editable_score'])


if __name__ == '__main__':
    unittest.main()
