"""Unit tests for release.py (no network, real compiler or real install dir needed)."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import release


def fake_git_run(files, dirty=b''):
    def _run(cmd, **kwargs):
        joined = ' '.join(str(x) for x in cmd)
        if 'ls-files' in joined:
            sep = b'\0' if b'-z' in [str(x).encode() for x in cmd] or '-z' in cmd else b'\n'
            return subprocess.CompletedProcess(cmd, 0, stdout=sep.join(f.encode() for f in files) + sep)
        if 'status' in joined:
            return subprocess.CompletedProcess(cmd, 0, stdout=dirty)
        raise AssertionError(f'Unexpected command: {cmd}')
    return _run


class FindZigTests(unittest.TestCase):
    def test_priority_and_pointer_file(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = {}
            for key in ('explicit', 'env', 'file', 'path'):
                p = root / f'{key}-zig.exe'
                p.write_bytes(b'MZ')
                paths[key] = p
            (root / 'local-zig.txt').write_text(f'# local compiler\n{paths["file"]}\n', encoding='utf-8')
            env = {'ZIG': str(paths['env']), 'PATH': str(paths['path'])}
            self.assertEqual(release.find_zig(root, paths['explicit'], env), paths['explicit'].resolve())
            self.assertEqual(release.find_zig(root, None, env), paths['env'].resolve())
            self.assertEqual(release.find_zig(root, None, {'PATH': ''}), paths['file'].resolve())
            (root / 'local-zig.txt').unlink()
            with patch('shutil.which', return_value=str(paths['path'])) as which:
                self.assertEqual(release.find_zig(root, None, {'PATH': ''}), paths['path'].resolve())
                which.assert_called_once_with('zig', path='')

    def test_missing_explicit_pointer_raises(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(FileNotFoundError):
                release.find_zig(td, explicit=str(Path(td) / 'nope.exe'))


class BuildNativeTests(unittest.TestCase):
    def test_flags_notices_and_lf_sha256(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'repo'
            zigroot = root / 'ziglang'
            stage = root / 'stage'
            (repo / 'native').mkdir(parents=True)
            (zigroot / 'lib' / 'libc' / 'mingw').mkdir(parents=True)
            (zigroot / 'lib' / 'libcxx').mkdir(parents=True)
            (zigroot / 'lib' / 'libcxxabi').mkdir(parents=True)
            (zigroot / 'lib' / 'libunwind').mkdir(parents=True)
            for rel in release.TOOLCHAIN_NOTICES:
                (zigroot / rel).write_text(f'notice for {rel}', encoding='utf-8')
            zig = zigroot / 'zig.exe'
            zig.write_bytes(b'MZ')
            for src in ('native/core.cpp', 'native/style.cpp', 'native/refine.cpp'):
                (repo / src).write_text('// src', encoding='utf-8')

            commands = []
            def _fake_run(cmd, **kwargs):
                if cmd[1:] == ['version']:
                    return subprocess.CompletedProcess(cmd, 0, stdout='0.14.1\n', stderr='')
                commands.append(cmd)
                out = Path(cmd[cmd.index('-o') + 1])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(f'binary:{out.name}'.encode())
                return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')

            with patch.object(release, '_run', side_effect=_fake_run):
                info = release.build_native(repo, stage, zig=zig)

            self.assertEqual(info['zig_version'], '0.14.1')
            self.assertEqual(len(commands), 4)
            by_out = {Path(c[c.index('-o') + 1]).name: c for c in commands}
            self.assertIn('-flto', by_out['muserelay.exe'])
            self.assertIn('-municode', by_out['muserelay.exe'])
            self.assertNotIn('-fno-exceptions', by_out['muserelay.exe'])
            self.assertNotIn('-fno-exceptions', by_out['mr_core.dll'])
            for name in ('mr_style.exe', 'mr_refine.dll'):
                self.assertIn('-fno-exceptions', by_out[name])
                self.assertNotIn('-flto', by_out[name])
            for c in commands:
                src = [a for a in c if a.endswith('.cpp')][0]
                self.assertTrue(src.startswith('C:/') or ':' in src.split('/')[0])
                self.assertNotRegex(src, r'^/[a-z]/')
            raw_manifest = (stage / 'SHA256.txt').read_bytes()
            self.assertNotIn(b'\r', raw_manifest)
            self.assertEqual(len(release.verify_sha256(stage)), 4)
            for dst_name in release.TOOLCHAIN_NOTICES.values():
                self.assertTrue((stage / 'notices' / dst_name).is_file())
            # Tampering is caught.
            (stage / 'mr_core.dll').write_bytes(b'tampered')
            with self.assertRaises(ValueError):
                release.verify_sha256(stage)


class PackageTests(unittest.TestCase):
    def test_manifests_and_forbidden_guard(self):
        tracked = ['.gitignore', 'AGENTS.md', 'SKILL.md', 'pyproject.toml', 'studio.py', 'notices/Kumi.md', 'native/core.cpp']
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'repo'
            stage = root / 'stage'
            out = root / 'out'
            for rel in tracked:
                p = repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f'content of {rel}', encoding='utf-8')
            (repo / 'pyproject.toml').write_text('version = "9.9.9"\n', encoding='utf-8')
            stage.mkdir()
            for name in release.BINARIES:
                (stage / name).write_bytes(f'bin:{name}'.encode())
            release.write_sha256(stage)
            for dst_name in release.TOOLCHAIN_NOTICES.values():
                (stage / 'notices' / dst_name).parent.mkdir(exist_ok=True)
                (stage / 'notices' / dst_name).write_text('notice')

            with patch.object(release, '_run', side_effect=fake_git_run(tracked)):
                res = release.package(repo, stage, out)
            self.assertEqual(res['version'], '9.9.9')
            with zipfile.ZipFile(res['source']['path']) as z:
                self.assertEqual({n for n in z.namelist()}, {f'MuseRelay/{r}' for r in tracked if r != 'AGENTS.md'})
                self.assertIsNone(z.testzip())
            with zipfile.ZipFile(res['win_x64']['path']) as z:
                names = set(z.namelist())
                self.assertNotIn('MuseRelay/AGENTS.md', names)
                self.assertNotIn('MuseRelay/.gitignore', names)
                self.assertIn('MuseRelay/muserelay.exe', names)
                self.assertIn('MuseRelay/SHA256.txt', names)
                self.assertIn('MuseRelay/notices/Zig.txt', names)
                self.assertFalse(any('local-' in n for n in names))
                self.assertIsNone(z.testzip())

            bad = tracked + ['samples/private.wav']
            with patch.object(release, '_run', side_effect=fake_git_run(bad)):
                with self.assertRaises(ValueError):
                    release.package(repo, stage, out, allow_dirty=True)
            # Dirty tree refused unless explicitly allowed.
            with patch.object(release, '_run', side_effect=fake_git_run(tracked, dirty=b'M  studio.py\n')):
                with self.assertRaises(ValueError):
                    release.package(repo, stage, out)

    def test_lite_and_both_editions_packaging(self):
        tracked = [
            '.gitignore', 'AGENTS.md', 'SKILL.md', 'SKILL.lite.md', 'pyproject.toml', 'studio.py',
            'api.py', 'sf2_render.py', 'study.py', 'study_provider.py', 'STUDY.md',
            'theory.py', 'theory.json.gz', 'ensemble.py', 'guide_vocal.py', 'vocal_clone.py',
            'semantic.py', 'notices/Kumi.md',
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'repo'
            stage = root / 'stage'
            out = root / 'out'
            for rel in tracked:
                p = repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f'---\nname: muserelay\ndescription: {rel}\n---\nbody {rel}\n', encoding='utf-8')
            (repo / 'pyproject.toml').write_text('version = "9.9.9"\n', encoding='utf-8')
            stage.mkdir()
            for name in release.BINARIES:
                (stage / name).write_bytes(f'bin:{name}'.encode())
            release.write_sha256(stage)
            for dst_name in release.TOOLCHAIN_NOTICES.values():
                (stage / 'notices' / dst_name).parent.mkdir(exist_ok=True)
                (stage / 'notices' / dst_name).write_text('notice')

            with patch.object(release, '_run', side_effect=fake_git_run(tracked)):
                res = release.package(repo, stage, out, edition='both')

            self.assertEqual(res['full']['edition'], 'full')
            self.assertEqual(res['lite']['edition'], 'lite')
            with zipfile.ZipFile(res['full']['win_x64']['path']) as zf:
                full_names = set(zf.namelist())
                self.assertIn('MuseRelay/study.py', full_names)
                self.assertIn('MuseRelay/theory.json.gz', full_names)
                self.assertNotIn('MuseRelay/SKILL.lite.md', full_names)
                self.assertIn('body SKILL.md', zf.read('MuseRelay/SKILL.md').decode('utf-8'))
            with zipfile.ZipFile(res['lite']['win_x64']['path']) as zl:
                lite_names = set(zl.namelist())
                for excluded in ('study.py', 'study_provider.py', 'STUDY.md', 'theory.py', 'theory.json.gz', 'ensemble.py', 'guide_vocal.py', 'vocal_clone.py', 'semantic.py', 'SKILL.lite.md'):
                    self.assertNotIn(f'MuseRelay/{excluded}', lite_names)
                self.assertIn('MuseRelay/sf2_render.py', lite_names)
                self.assertIn('body SKILL.lite.md', zl.read('MuseRelay/SKILL.md').decode('utf-8'))
            with zipfile.ZipFile(res['lite']['source']['path']) as zls:
                self.assertNotIn('MuseRelay/study.py', set(zls.namelist()))
                self.assertIn('body SKILL.lite.md', zls.read('MuseRelay/SKILL.md').decode('utf-8'))


class SyncInstallTests(unittest.TestCase):
    def test_preserves_local_configs_and_backs_up(self):
        tracked = ['.gitignore', 'AGENTS.md', 'SKILL.md', 'pyproject.toml', 'studio.py']
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'repo'
            target = root / 'installed'
            backup = root / 'backup'
            for rel in tracked:
                p = repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f'new {rel}', encoding='utf-8')
            for name in release.BINARIES:
                (repo / name).write_bytes(f'new bin {name}'.encode())
            target.mkdir()
            (target / 'studio.py').write_text('old studio', encoding='utf-8')
            (target / 'local-python.txt').write_text('C:/custom/python.exe\n', encoding='utf-8')
            (target / 'local-zig.txt').write_text('C:/custom/zig.exe\n', encoding='utf-8')
            (target / 'my-private-note.txt').write_text('keep me', encoding='utf-8')
            for dst_name in release.TOOLCHAIN_NOTICES.values():
                (target / 'notices' / dst_name).parent.mkdir(exist_ok=True)
                (target / 'notices' / dst_name).write_text('existing notice')

            with patch.object(release, '_run', side_effect=fake_git_run(tracked)):
                dry = release.sync_install(target, repo, backup=backup, dry_run=True)
                self.assertIn('studio.py', dry['update'])
                self.assertEqual((target / 'studio.py').read_text(), 'old studio')

                res = release.sync_install(target, repo, backup=backup)

            self.assertIn('studio.py', res['update'])
            self.assertEqual((target / 'studio.py').read_text(), 'new studio.py')
            self.assertEqual((backup / 'studio.py').read_text(), 'old studio')
            self.assertEqual((target / 'local-python.txt').read_text(), 'C:/custom/python.exe\n')
            self.assertEqual((target / 'local-zig.txt').read_text(), 'C:/custom/zig.exe\n')
            self.assertEqual((target / 'my-private-note.txt').read_text(), 'keep me')
            self.assertFalse((target / 'AGENTS.md').exists())
            self.assertIn('my-private-note.txt', res['extra_preserved'])
            release.verify_sha256(target)
            with self.assertRaises(ValueError):
                release.sync_install(repo, repo)

    def test_host_target_resolution_for_all_hosts_and_custom_skill_name(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            ag = release.resolve_install_targets(host='antigravity', home=home)
            cx = release.resolve_install_targets(host='codex', home=home)
            qd = release.resolve_install_targets(host='qoder', home=home)
            ds = release.resolve_install_targets(host='dsh', home=home)
            ds_alias1 = release.resolve_install_targets(host='deepseek', home=home)
            ds_alias2 = release.resolve_install_targets(host='deepseek-harness', home=home)
            ds_desk = release.resolve_install_targets(host='dsh-desktop', home=home)
            ds_desk_alias = release.resolve_install_targets(host='deepseek-desktop', home=home)
            every = release.resolve_install_targets(host='all', home=home)
            self.assertEqual(ag, [(home / '.agents' / 'skills' / 'muserelay').resolve()])
            self.assertEqual(cx, [(home / '.codex' / 'skills' / 'muserelay').resolve()])
            self.assertEqual(qd, [(home / '.qoder' / 'skills' / 'muserelay').resolve()])
            self.assertEqual(ds, [(home / '.dsh' / 'skills' / 'muserelay').resolve()])
            self.assertEqual(ds_alias1, ds)
            self.assertEqual(ds_alias2, ds)
            self.assertEqual(ds_desk, [(home / '.dsh' / 'profiles' / 'desktop' / '.dsh' / 'skills' / 'muserelay').resolve()])
            self.assertEqual(ds_desk_alias, ds_desk)
            self.assertEqual(every, ag + cx + qd + ds)
            full_qd = release.resolve_install_targets(host='qoder', home=home, skill_name='muserelay-full')
            self.assertEqual(full_qd, [(home / '.qoder' / 'skills' / 'muserelay-full').resolve()])
            with self.assertRaises(ValueError):
                release.resolve_install_targets(home=home)
            with self.assertRaises(ValueError):
                release.resolve_install_targets(host='qoder', home=home, skill_name='../escape')

    def test_sync_lite_prunes_full_only_rewrites_frontmatter_and_seeds_python(self):
        tracked = ['.gitignore', 'SKILL.md', 'SKILL.lite.md', 'pyproject.toml', 'studio.py', 'study.py', 'theory.py']
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / 'repo'
            target = root / 'qoder-skill'
            backup = root / 'backup'
            py_ptr = root / 'seed-python.txt'
            py_ptr.write_text('C:/seeded/python.exe\n', encoding='utf-8')
            for rel in tracked:
                p = repo / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(f'---\nname: muserelay\ndescription: {rel}\nwhenToUse: test\n---\nbody {rel}\n', encoding='utf-8')
            for name in release.BINARIES:
                (repo / name).write_bytes(f'bin:{name}'.encode())
            target.mkdir()
            (target / 'study.py').write_text('old study', encoding='utf-8')
            (target / 'theory.py').write_text('old theory', encoding='utf-8')
            (target / 'user-notes.txt').write_text('keep', encoding='utf-8')
            for dst_name in release.TOOLCHAIN_NOTICES.values():
                (target / 'notices' / dst_name).parent.mkdir(exist_ok=True)
                (target / 'notices' / dst_name).write_text('notice')

            with patch.object(release, '_run', side_effect=fake_git_run(tracked)):
                res = release.sync_install(
                    target, repo, backup=backup, edition='lite', skill_name='muserelay-lite', python_pointer=py_ptr
                )

            self.assertEqual(res['edition'], 'lite')
            self.assertEqual(sorted(res['removed']), ['study.py', 'theory.py'])
            self.assertFalse((target / 'study.py').exists())
            self.assertFalse((target / 'theory.py').exists())
            self.assertEqual((backup / 'study.py').read_text(encoding='utf-8'), 'old study')
            self.assertEqual((target / 'user-notes.txt').read_text(encoding='utf-8'), 'keep')
            self.assertEqual((target / 'local-python.txt').read_text(encoding='utf-8'), 'C:/seeded/python.exe\n')
            skill_text = (target / 'SKILL.md').read_text(encoding='utf-8')
            self.assertIn('name: muserelay-lite', skill_text)
            self.assertIn('body SKILL.lite.md', skill_text)
            self.assertEqual(release.verify_dir(target)['edition'], 'lite')

            # Existing local-python.txt must never be overwritten on subsequent sync.
            (target / 'local-python.txt').write_text('C:/custom/python.exe\n', encoding='utf-8')
            with patch.object(release, '_run', side_effect=fake_git_run(tracked)):
                release.sync_install(target, repo, edition='lite', skill_name='muserelay-lite', python_pointer=py_ptr)
            self.assertEqual((target / 'local-python.txt').read_text(encoding='utf-8'), 'C:/custom/python.exe\n')

    def test_lite_runtime_smoke_isolation(self):
        """A real Lite copy of MuseRelay runs core commands with zero full-only modules."""
        import json
        import sys
        repo = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            lite_dir = root / 'muserelay-lite'
            work_dir = root / 'work'
            for dst_name in release.TOOLCHAIN_NOTICES.values():
                p = lite_dir / 'notices' / dst_name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('notice', encoding='utf-8')
            # Gather current workspace files (including untracked files before commit)
            all_files = []
            for p in sorted(repo.rglob('*')):
                if not p.is_file():
                    continue
                if any(part in ('.git', '__pycache__', 'dist') for part in p.parts):
                    continue
                rel = p.relative_to(repo).as_posix()
                if rel in release.BINARIES or rel.endswith(('.lib', '.pdb')) or rel.startswith('local-'):
                    continue
                all_files.append(rel)
            with patch.object(release, '_run', side_effect=fake_git_run(all_files)):
                release.sync_install(lite_dir, repo, edition='lite', skill_name='muserelay')

            self.assertEqual(release.verify_dir(lite_dir)['edition'], 'lite')
            for full_mod in ('study.py', 'theory.py', 'theory.json.gz', 'ensemble.py', 'guide_vocal.py', 'vocal_clone.py', 'semantic.py'):
                self.assertFalse((lite_dir / full_mod).exists(), full_mod)

            cli = str(lite_dir / 'studio.py')
            doc = json.loads(subprocess.check_output([sys.executable, cli, 'doctor'], cwd=str(lite_dir), text=True, encoding='utf-8'))
            self.assertEqual(doc['edition'], 'lite')

            tools = {t['name'] for t in json.loads(subprocess.check_output([sys.executable, cli, 'tools'], cwd=str(lite_dir), text=True, encoding='utf-8'))}
            for absent in ('theory', 'guide-vocal', 'voice-clone', 'parts-prepare', 'parts-render'):
                self.assertNotIn(absent, tools)
            for present in ('create', 'render', 'revise', 'sf2-render', 'extract', 'refine', 'music-lab', 'recall', 'review', 'judge'):
                self.assertIn(present, tools)

            rec = json.loads(subprocess.check_output([sys.executable, cli, 'recall', '摇摆'], cwd=str(lite_dir), text=True, encoding='utf-8'))
            self.assertEqual(rec['theory'], [])

            out_dir = work_dir / 'take1'
            created = json.loads(subprocess.check_output([sys.executable, cli, 'create', '轻快 120 bpm', '--out', str(out_dir), '--dry-only'], cwd=str(lite_dir), text=True, encoding='utf-8'))
            self.assertTrue((out_dir / 'score.json').is_file())
            self.assertFalse((out_dir / 'theory-review.json').exists())
            self.assertIn('lead', created)

            bad = subprocess.run([sys.executable, cli, 'study'], cwd=str(lite_dir), capture_output=True, text=True, encoding='utf-8')
            self.assertNotEqual(bad.returncode, 0)


if __name__ == '__main__':
    unittest.main()
