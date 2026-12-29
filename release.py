"""Native build, release packaging and local skill install sync for MuseRelay."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
TARGET = 'x86_64-windows-gnu'
BINARIES = ('muserelay.exe', 'mr_core.dll', 'mr_style.exe', 'mr_refine.dll')
TOOLCHAIN_NOTICES = {
    'LICENSE': 'Zig.txt',
    'lib/libc/mingw/COPYING': 'MinGW.txt',
    'lib/libcxx/LICENSE.TXT': 'libcxx.txt',
    'lib/libcxxabi/LICENSE.TXT': 'libcxxabi.txt',
    'lib/libunwind/LICENSE.TXT': 'libunwind.txt',
}
RUNTIME_EXCLUDE = {'.gitignore', 'AGENTS.md', 'local-python.txt', 'local-zig.txt', 'local-gemini-key.txt', 'local-minimax-key.txt'}
FORBIDDEN_NAMES = {'local-python.txt', 'local-zig.txt', 'local-gemini-key.txt', 'local-minimax-key.txt', 'score.json', 'qc.json', 'batch.json'}
FORBIDDEN_SUFFIXES = {'.wav', '.mp3', '.flac', '.ogg', '.m4a', '.mrp', '.sqlite', '.db', '.mrv1', '.pdb', '.lib'}

EDITION_FULL = 'full'
EDITION_LITE = 'lite'
EDITIONS = (EDITION_FULL, EDITION_LITE)
LITE_SKILL_TEMPLATE = 'SKILL.lite.md'
FULL_ONLY_FILES = frozenset({
    # Manual study / experiment orchestrator
    'study.py', 'study_provider.py', 'study_resources.py', 'STUDY.md', 'test_study.py',
    # Multi-stem ensemble continuation
    'ensemble.py', 'stem_worker.py', 'setup_ensemble.py', 'ensemble_samples.json', 'ENSEMBLE.md', 'test_ensemble.py',
    # Local DiffSinger guide vocal & Seed-VC voice conversion
    'guide_vocal.py', 'vocal_clone.py', 'GUIDE_VOCAL.md', 'test_guide_vocal.py', 'test_vocal_clone.py',
    # Offline CC0 music theory card index & checker
    'theory.py', 'build_theory.py', 'theory.json.gz', 'THEORY.md', 'test_theory.py',
    # Optional BGE semantic vector index
    'semantic.py', 'semantic_index.py', 'semantic_cuda.py', 'test_semantic.py',
})

HOST_TARGETS = {
    'antigravity': ('.agents', 'skills'),
    'codex': ('.codex', 'skills'),
    'qoder': ('.qoder', 'skills'),
    'dsh': ('.dsh', 'skills'),
}
EXTRA_HOST_TARGETS = {
    'dsh-desktop': ('.dsh', 'profiles', 'desktop', '.dsh', 'skills'),
}
HOST_ALIASES = {
    'deepseek': 'dsh',
    'deepseek-harness': 'dsh',
    'deepseek-desktop': 'dsh-desktop',
}
DEFAULT_SKILL_NAME = 'muserelay'


def validate_edition(edition, allow_both=False):
    valid = (*EDITIONS, 'both') if allow_both else EDITIONS
    if edition not in valid:
        raise ValueError(f'Unknown edition {edition!r}; expected one of {", ".join(valid)}')
    return edition


def validate_skill_name(skill_name):
    if not isinstance(skill_name, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', skill_name):
        raise ValueError(f'Invalid skill name: {skill_name!r}')
    return skill_name


def rewrite_skill_frontmatter(data, skill_name):
    """Rewrite YAML frontmatter `name:` to match the installed skill directory name."""
    if not skill_name:
        return data
    validate_skill_name(skill_name)
    text = data.decode('utf-8')
    if not text.startswith('---\n') and not text.startswith('---\r\n'):
        return data
    m = re.match(r'^---\r?\n(.*?)\r?\n---(?=\r?\n|$)', text, re.S)
    if not m:
        return data
    header = m.group(1)
    updated, count = re.subn(r'(?m)^name:\s*.*$', f'name: {skill_name}', header, count=1)
    if not count:
        return data
    nl = '\r\n' if '\r\n' in text[:m.end()] else '\n'
    return (f'---{nl}{updated}{nl}---' + text[m.end():]).encode('utf-8')


def resolve_install_targets(target=None, host=None, home=None, skill_name=DEFAULT_SKILL_NAME):
    validate_skill_name(skill_name)
    base = Path(home).expanduser().resolve() if home else Path.home().resolve()
    targets = []
    if target is not None:
        targets.append(Path(target).expanduser().resolve())
    if host:
        all_hosts = {**HOST_TARGETS, **EXTRA_HOST_TARGETS}
        hosts = tuple(HOST_TARGETS) if host == 'all' else (HOST_ALIASES.get(host, host),)
        for h in hosts:
            if h not in all_hosts:
                raise ValueError(f'Unknown host preset: {h!r}')
            p = base.joinpath(*all_hosts[h], skill_name).resolve()
            if p not in targets:
                targets.append(p)
    if not targets:
        raise ValueError('Specify --target or --host (antigravity / codex / qoder / dsh / dsh-desktop / all)')
    return targets


def compile_commands(zig, repo, stage):
    repo = Path(repo).resolve()
    stage = Path(stage).resolve()
    specs = [
        ('muserelay.exe', ['c++', '-O3', '-s', '-flto', '-std=c++17', '-ffp-contract=off', '-target', TARGET, '-mcpu=baseline', '-municode', 'native/core.cpp']),
        ('mr_core.dll', ['c++', '-O3', '-s', '-std=c++17', '-ffp-contract=off', '-DMR_DLL', '-shared', '-target', TARGET, '-mcpu=baseline', 'native/core.cpp']),
        ('mr_style.exe', ['c++', '-O3', '-s', '-std=c++17', '-fno-exceptions', '-fno-rtti', '-ffp-contract=off', '-target', TARGET, '-mcpu=baseline', 'native/style.cpp']),
        ('mr_refine.dll', ['c++', '-Os', '-s', '-ffp-contract=off', '-fno-exceptions', '-fno-rtti', '-nostdlib++', '-shared', 'native/refine.cpp']),
    ]
    commands = []
    for out_name, args in specs:
        cmd = [str(zig), *args]
        cmd[-1] = (repo / cmd[-1]).as_posix()
        cmd += ['-o', (stage / out_name).as_posix()]
        commands.append((out_name, cmd))
    return commands


def _run(cmd, **kwargs):
    return subprocess.run(cmd, **kwargs)


def _pointer_file(path):
    if not path.is_file():
        return None
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        s = line.strip()
        if s and not s.startswith('#'):
            return Path(os.path.expandvars(s)).expanduser()
    return None


def find_zig(repo=ROOT, explicit=None, env=None):
    env = os.environ if env is None else env
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if env.get('ZIG'):
        candidates.append(Path(env['ZIG']))
    pointed = _pointer_file(Path(repo) / 'local-zig.txt')
    if pointed is not None:
        candidates.append(pointed)
    for c in candidates:
        p = c.expanduser()
        if not p.is_absolute():
            p = Path(repo) / p
        p = p.resolve()
        if p.is_file():
            return p
        raise FileNotFoundError(f'Zig executable not found: {p}')
    on_path = shutil.which('zig', path=env.get('PATH'))
    if on_path:
        return Path(on_path).resolve()
    raise FileNotFoundError('Set --zig, ZIG environment variable, local-zig.txt, or put zig on PATH')


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(hashes):
    return ''.join(f'{hashes[name]}  {name}\n' for name in sorted(hashes))


def write_sha256(directory, names=BINARIES):
    hashes = {}
    for name in names:
        p = Path(directory) / name
        if not p.is_file():
            raise FileNotFoundError(f'Missing native artifact: {p}')
        hashes[name] = sha256_file(p)
    # LF endings keep GNU sha256sum -c working on Git Bash.
    (Path(directory) / 'SHA256.txt').write_text(sha256_text(hashes), encoding='ascii', newline='\n')
    return hashes


def verify_sha256(directory):
    directory = Path(directory)
    manifest = directory / 'SHA256.txt'
    if not manifest.is_file():
        raise FileNotFoundError(f'Missing {manifest}')
    checked = {}
    for line in manifest.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 2:
            raise ValueError(f'Malformed SHA256.txt line: {line!r}')
        digest, name = parts
        name = name.lstrip('*')
        p = directory / name
        if not p.is_file() or sha256_file(p) != digest:
            raise ValueError(f'SHA256 mismatch or missing file: {name}')
        checked[name] = digest
    return checked


def build_native(repo=ROOT, stage=None, zig=None, cache_dir=None):
    repo = Path(repo).resolve()
    stage = Path(stage or repo / 'dist' / 'native-stage').resolve()
    stage.mkdir(parents=True, exist_ok=True)
    zig_exe = find_zig(repo, explicit=zig)
    version = _run([str(zig_exe), 'version'], check=True, capture_output=True, text=True).stdout.strip()
    cache_base = Path(cache_dir).resolve() if cache_dir else stage.parent / 'zig-cache'
    local_cache = (cache_base / 'local').resolve()
    global_cache = (cache_base / 'global').resolve()
    local_cache.mkdir(parents=True, exist_ok=True)
    global_cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(local_cache), ZIG_GLOBAL_CACHE_DIR=str(global_cache))
    for out_name, cmd in compile_commands(zig_exe, repo, stage):
        _run(cmd, cwd=str(repo), env=env, check=True)
    hashes = write_sha256(stage)
    notices_dir = stage / 'notices'
    notices_dir.mkdir(exist_ok=True)
    for rel_src, dst_name in TOOLCHAIN_NOTICES.items():
        src = zig_exe.parent / rel_src
        if not src.is_file():
            raise FileNotFoundError(f'Missing Zig toolchain notice: {src}')
        shutil.copyfile(src, notices_dir / dst_name)
    verify_sha256(stage)
    return {'zig': str(zig_exe), 'zig_version': version, 'stage': str(stage), 'sha256': hashes}


def pyproject_version(repo=ROOT):
    text = (Path(repo) / 'pyproject.toml').read_text(encoding='utf-8')
    m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', text, re.M)
    if not m:
        raise ValueError('version not found in pyproject.toml')
    return m.group(1)


def git_files(repo):
    out = _run(['git', '-C', str(repo), 'ls-files', '-z'], check=True, capture_output=True)
    raw = out.stdout
    items = raw.split(b'\0') if isinstance(raw, bytes) else raw.split('\0')
    return [x.decode('utf-8') if isinstance(x, bytes) else x for x in items if x]


def check_archive_name(rel):
    if not rel or rel.startswith('/') or '\\' in rel or '..' in rel.split('/'):
        raise ValueError(f'Unsafe archive path: {rel!r}')
    base = rel.rsplit('/', 1)[-1]
    if base in FORBIDDEN_NAMES or Path(base).suffix.lower() in FORBIDDEN_SUFFIXES or '.git' in rel.split('/') or '__pycache__' in rel.split('/'):
        raise ValueError(f'Forbidden file in release: {rel}')


def write_zip(path, entries):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arcname, data in sorted(entries.items()):
            z.writestr(arcname, data)
    with zipfile.ZipFile(path) as z:
        if z.testzip() is not None:
            raise ValueError(f'Corrupt zip member in {path}')
    return {'path': str(path), 'size': path.stat().st_size, 'sha256': sha256_file(path), 'files': len(entries)}


def _edition_file_map(repo, tracked, edition=EDITION_FULL, runtime=False, skill_name=None):
    validate_edition(edition)
    repo = Path(repo).resolve()
    tracked_set = set(tracked)
    use_lite_skill = edition == EDITION_LITE and LITE_SKILL_TEMPLATE in tracked_set
    mapping = {}
    for rel in tracked:
        if runtime and rel in RUNTIME_EXCLUDE:
            continue
        if not runtime and Path(rel).name == 'AGENTS.md':
            continue
        if edition == EDITION_LITE:
            if rel in FULL_ONLY_FILES:
                continue
            if rel == LITE_SKILL_TEMPLATE:
                dst = 'SKILL.md'
            elif rel == 'SKILL.md' and use_lite_skill:
                continue
            else:
                dst = rel
        else:
            if runtime and rel == LITE_SKILL_TEMPLATE:
                continue
            dst = rel
        data = (repo / rel).read_bytes()
        if dst == 'SKILL.md' and skill_name:
            data = rewrite_skill_frontmatter(data, skill_name)
        mapping[dst] = data
    return mapping


def _package_single(repo, stage, out, version, tracked, edition):
    validate_edition(edition)
    source_map = _edition_file_map(repo, tracked, edition=edition, runtime=False)
    source_entries = {f'MuseRelay/{rel}': data for rel, data in source_map.items()}

    runtime_map = _edition_file_map(repo, tracked, edition=edition, runtime=True)
    win_sources = {f'MuseRelay/{rel}': data for rel, data in runtime_map.items()}
    for name in BINARIES:
        win_sources[f'MuseRelay/{name}'] = (stage / name).read_bytes()
    for dst_name in TOOLCHAIN_NOTICES.values():
        win_sources[f'MuseRelay/notices/{dst_name}'] = (stage / 'notices' / dst_name).read_bytes()
    win_sources['MuseRelay/SHA256.txt'] = (stage / 'SHA256.txt').read_bytes()
    for arc in win_sources:
        check_archive_name(arc[len('MuseRelay/'):])

    tag = f'{version}-lite' if edition == EDITION_LITE else version
    src_zip = write_zip(out / f'MuseRelay-{tag}-source.zip', source_entries)
    win_zip = write_zip(out / f'MuseRelay-{tag}-win-x64.zip', win_sources)
    return {'version': version, 'edition': edition, 'source': src_zip, 'win_x64': win_zip}


def package(repo=ROOT, stage=None, out=None, version=None, allow_dirty=False, edition=EDITION_FULL):
    validate_edition(edition, allow_both=True)
    repo = Path(repo).resolve()
    stage = Path(stage or repo / 'dist' / 'native-stage').resolve()
    out = Path(out or repo / 'dist').resolve()
    version = version or pyproject_version(repo)
    dirty = _run(['git', '-C', str(repo), 'status', '--porcelain'], check=True, capture_output=True).stdout.strip()
    if dirty and not allow_dirty:
        raise ValueError('Working tree has uncommitted changes; commit first or pass --allow-dirty')
    tracked = git_files(repo)
    for rel in tracked:
        check_archive_name(rel)
    verify_sha256(stage)

    if edition == 'both':
        return {
            'version': version,
            'full': _package_single(repo, stage, out, version, tracked, EDITION_FULL),
            'lite': _package_single(repo, stage, out, version, tracked, EDITION_LITE),
        }
    return _package_single(repo, stage, out, version, tracked, edition)


def runtime_map_from_source(repo, stage=None, edition=EDITION_FULL, skill_name=None):
    validate_edition(edition)
    repo = Path(repo).resolve()
    tracked = git_files(repo)
    result = _edition_file_map(repo, tracked, edition=edition, runtime=True, skill_name=skill_name)
    for name in BINARIES:
        src = (Path(stage) / name) if stage else (repo / name)
        if not src.is_file():
            raise FileNotFoundError(f'Missing native binary {src}; run build-native first or pass --stage')
        result[name] = src.read_bytes()
    return result


def _resolve_python_pointer_bytes(python_pointer):
    p = Path(python_pointer).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f'Python pointer or executable not found: {p}')
    if p.suffix.lower() == '.txt':
        return p.read_bytes()
    return (str(p) + '\n').encode('utf-8')


def sync_install(
    target,
    repo=ROOT,
    stage=None,
    backup=None,
    dry_run=False,
    run_tests=False,
    edition=EDITION_FULL,
    skill_name=None,
    python_pointer=None,
):
    validate_edition(edition)
    if skill_name is not None:
        validate_skill_name(skill_name)
    repo = Path(repo).resolve()
    target = Path(target).resolve()
    stage = Path(stage).resolve() if stage else None
    if target == repo:
        raise ValueError('Target install directory must differ from development repo')
    mapping = runtime_map_from_source(repo, stage, edition=edition, skill_name=skill_name)
    hashes = {name: hashlib.sha256(mapping[name]).hexdigest() for name in BINARIES}
    for rel_src, dst_name in TOOLCHAIN_NOTICES.items():
        rel = f'notices/{dst_name}'
        src = (stage / rel) if stage else (repo / rel)
        if src.is_file():
            mapping[rel] = src.read_bytes()
        elif not (target / rel).is_file():
            raise FileNotFoundError(f'Missing toolchain notice {rel}; pass a --stage from build-native')
    mapping['SHA256.txt'] = sha256_text(hashes).encode('ascii')
    for rel in mapping:
        check_archive_name(rel)

    local_cfg = {}
    for name in ('local-python.txt', 'local-zig.txt', 'local-gemini-key.txt', 'local-minimax-key.txt'):
        p = target / name
        if p.is_file():
            local_cfg[name] = p.read_bytes()

    seed_python = None
    if python_pointer is not None and 'local-python.txt' not in local_cfg:
        seed_python = _resolve_python_pointer_bytes(python_pointer)

    plan = {
        'edition': edition,
        'create': [],
        'update': [],
        'unchanged': [],
        'removed': [],
        'extra_preserved': [],
        'preserved_local': sorted(local_cfg),
    }
    if seed_python is not None:
        plan['seeded_local'] = ['local-python.txt']
    for rel, data in sorted(mapping.items()):
        dst = target / rel
        if not dst.exists():
            plan['create'].append(rel)
        elif dst.read_bytes() != data:
            plan['update'].append(rel)
        else:
            plan['unchanged'].append(rel)
    if target.exists():
        prune_set = FULL_ONLY_FILES if edition == EDITION_LITE else frozenset()
        for p in sorted(target.rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts and '.git' not in p.parts:
                rel = p.relative_to(target).as_posix()
                if rel in mapping or rel in local_cfg:
                    continue
                if rel in prune_set or rel == LITE_SKILL_TEMPLATE:
                    plan['removed'].append(rel)
                else:
                    plan['extra_preserved'].append(rel)

    if not dry_run:
        target.mkdir(parents=True, exist_ok=True)
        backup_root = Path(backup).resolve() if backup else None
        for rel in plan['removed']:
            dst = target / rel
            if backup_root and dst.exists():
                bdst = backup_root / rel
                bdst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dst, bdst)
            dst.unlink(missing_ok=True)
        for rel in plan['create'] + plan['update']:
            dst = target / rel
            if backup_root and dst.exists():
                bdst = backup_root / rel
                bdst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dst, bdst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(mapping[rel])
        if seed_python is not None:
            (target / 'local-python.txt').write_bytes(seed_python)
        for name, data in local_cfg.items():
            if (target / name).read_bytes() != data:
                raise RuntimeError(f'Local config was modified: {name}')
        verify_sha256(target)
        if run_tests:
            pointed = _pointer_file(target / 'local-python.txt')
            interpreter = str(pointed) if pointed else sys.executable
            _run([interpreter, '-m', 'unittest', 'discover'], cwd=str(target), check=True)
    plan['dry_run'] = dry_run
    return plan


def verify_dir(directory):
    directory = Path(directory)
    checked = verify_sha256(directory)
    for name in ('pyproject.toml', 'studio.py'):
        if not (directory / name).is_file():
            raise FileNotFoundError(f'Missing runtime file: {directory / name}')
    skill_path = directory / 'SKILL.md' if (directory / 'SKILL.md').is_file() else directory / 'skill.md'
    if not skill_path.is_file():
        raise FileNotFoundError(f'Missing SKILL.md in {directory}')
    forbidden = [p.name for p in directory.iterdir() if p.name in ('score.json', 'qc.json', 'batch.json')]
    if forbidden:
        raise ValueError(f'Private project files found in skill directory: {forbidden}')
    has_full = any((directory / rel).exists() for rel in FULL_ONLY_FILES)
    return {'edition': EDITION_FULL if has_full else EDITION_LITE, 'native_checked': len(checked), 'forbidden_present': []}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)

    b = sub.add_parser('build-native', help='Compile the four native targets and write SHA256.txt + toolchain notices')
    b.add_argument('--repo', type=Path, default=ROOT)
    b.add_argument('--stage', type=Path)
    b.add_argument('--zig')
    b.add_argument('--cache-dir', type=Path)

    p = sub.add_parser('package', help='Write source.zip and win-x64.zip for full, lite, or both editions')
    p.add_argument('--repo', type=Path, default=ROOT)
    p.add_argument('--stage', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--version')
    p.add_argument('--edition', choices=(*EDITIONS, 'both'), default=EDITION_FULL)
    p.add_argument('--allow-dirty', action='store_true')

    host_choices = (*HOST_TARGETS, *EXTRA_HOST_TARGETS, *HOST_ALIASES, 'all')
    s = sub.add_parser('sync-install', help='Sync runtime files to installed skill directory(ies), keeping local-*.txt')
    s.add_argument('--target', type=Path)
    s.add_argument('--host', choices=host_choices)
    s.add_argument('--skill-name', default=DEFAULT_SKILL_NAME)
    s.add_argument('--edition', choices=EDITIONS, default=EDITION_FULL)
    s.add_argument('--python-pointer', type=Path, help='Seed local-python.txt when missing (existing file is preserved)')
    s.add_argument('--repo', type=Path, default=ROOT)
    s.add_argument('--stage', type=Path)
    s.add_argument('--backup', type=Path)
    s.add_argument('--dry-run', action='store_true')
    s.add_argument('--run-tests', action='store_true')

    v = sub.add_parser('verify', help='Verify SHA256.txt in a staged or installed directory')
    v.add_argument('--dir', type=Path, required=True)

    args = ap.parse_args(argv)
    if args.cmd == 'build-native':
        result = build_native(args.repo, args.stage, args.zig, args.cache_dir)
    elif args.cmd == 'package':
        result = package(args.repo, args.stage, args.out, args.version, args.allow_dirty, edition=args.edition)
    elif args.cmd == 'sync-install':
        targets = resolve_install_targets(args.target, args.host, skill_name=args.skill_name)
        explicit_name = args.skill_name if args.skill_name != DEFAULT_SKILL_NAME else None
        if len(targets) == 1:
            result = sync_install(
                targets[0],
                args.repo,
                args.stage,
                args.backup,
                args.dry_run,
                args.run_tests,
                edition=args.edition,
                skill_name=explicit_name,
                python_pointer=args.python_pointer,
            )
        else:
            result = {
                'targets': {
                    str(t): sync_install(
                        t,
                        args.repo,
                        args.stage,
                        (args.backup / t.parent.parent.name / t.name) if args.backup else None,
                        args.dry_run,
                        args.run_tests,
                        edition=args.edition,
                        skill_name=explicit_name,
                        python_pointer=args.python_pointer,
                    )
                    for t in targets
                }
            }
    else:
        result = verify_dir(args.dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
