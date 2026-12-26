"""Opt-in browser test uses only a local simulated editor, never a Gemini account."""
import base64
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

import diffusion
import firefox_music as ff


class FirefoxTests(unittest.TestCase):
    def test_existing_profile(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            profile = root/'Profiles'/'sample'
            profile.mkdir(parents=True)
            (profile/'prefs.js').touch()
            ini = root/'profiles.ini'
            ini.write_text('[Profile0]\nName=work\nPath=Profiles/sample\nIsRelative=1\n')
            self.assertEqual(ff.registered_profile('work',ini), profile.resolve())
            with self.assertRaises(RuntimeError):
                ff.registered_profile(str(profile),ini)
            with patch.object(Path,'open',side_effect=PermissionError):
                with self.assertRaisesRegex(RuntimeError,'profile_busy'):
                    ff.check_idle(profile)

    def test_firefox_only(self):
        with tempfile.TemporaryDirectory() as d:
            other = Path(d, 'msedge.exe')
            other.touch()
            self.assertIsNone(ff.binary({}, {'firefox_bin':str(other)}))
            body, _ = diffusion.build_payload(dict(backend='gemlatch-lyria3', prompt='test'))
            self.assertEqual(body['protocol'], 'webdriver-bidi')
            self.assertEqual(body['browser'], 'firefox')

    @unittest.skipUnless(os.environ.get('MUSERELAY_TEST_FIREFOX') == '1', 'opt-in local Firefox test')
    def test_firefox_local_download_and_guard(self):
        import imageio_ffmpeg
        silence = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error',
            '-f','lavfi','-i','anullsrc','-t','0.2','-f','mp3','pipe:1'])
        html = """<meta charset="utf-8"><textarea aria-label="Prompt"></textarea>
        <button onclick="if(document.querySelector('textarea').value.includes('测试')) {
          this.hidden=true; this.nextElementSibling.hidden=false; }">Send</button>
        <button hidden onclick="this.hidden=true;document.querySelector('a').hidden=false">Download track</button>
        <a hidden download="fixture.mp3" href="data:audio/mpeg;base64,%s">Audio only MP3 track</a>
        """ % base64.b64encode(silence).decode()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            folder = root / 'job'
            folder.mkdir()
            (root / 'unrelated.mp3').write_bytes(b'ignored')
            with patch.dict(os.environ, {'MUSERELAY_FIREFOX_PROFILE':''}), ff.session(root, {}, headless=True) as c:
                c.navigate('data:text/html;charset=utf-8,' + urllib.parse.quote(html))
                with self.assertRaisesRegex(RuntimeError, 'needs_human'):
                    c.page('return true')
                with patch.object(ff, 'ORIGIN', 'null'):
                    data = ff.collect(c, dict(web_prompt='测试\nsecond line'), None, folder, 15)
                    self.assertEqual(data, silence)
                    c.navigate('data:text/html,<button>Sign in</button>')
                    with self.assertRaisesRegex(RuntimeError, 'needs_human'):
                        c.page('return true')
