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
HOST_TARGETS = {
    'antigravity': ('.agents', 'skills', 'muserelay'),
    'codex': ('.codex', 'skills', 'muserelay'),
}


def resolve_install_targets(target=None, host=None, home=None):
    base = Path(home).expanduser().resolve() if home else Path.home().resolve()
    targets = []
    if target is not None:
        targets.append(Path(target).expanduser().resolve())
    if host:
        hosts = ('antigravity', 'codex') if host == 'all' else (host,)
        for h in hosts:
            if h not in HOST_TARGETS:
                raise ValueError(f'Unknown host preset: {h!r}')
            p = base.joinpath(*HOST_TARGETS[h]).resolve()
            if p not in targets:
                targets.append(p)
    if not targets:
        raise ValueError('Specify --target or --host (antigravity / codex / all)')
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


def package(repo=ROOT, stage=None, out=None, version=None, allow_dirty=False):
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
    source_entries = {f'MuseRelay/{rel}': (repo / rel).read_bytes() for rel in tracked if Path(rel).name != "AGENTS.md"}

    verify_sha256(stage)
    runtime_rel = [rel for rel in tracked if rel not in RUNTIME_EXCLUDE]
    win_sources = {f'MuseRelay/{rel}': (repo / rel).read_bytes() for rel in runtime_rel}
    for name in BINARIES:
        win_sources[f'MuseRelay/{name}'] = (stage / name).read_bytes()
    for dst_name in TOOLCHAIN_NOTICES.values():
        win_sources[f'MuseRelay/notices/{dst_name}'] = (stage / 'notices' / dst_name).read_bytes()
    win_sources['MuseRelay/SHA256.txt'] = (stage / 'SHA256.txt').read_bytes()
    for arc in win_sources:
        check_archive_name(arc[len('MuseRelay/'):])

    src_zip = write_zip(out / f'MuseRelay-{version}-source.zip', source_entries)
    win_zip = write_zip(out / f'MuseRelay-{version}-win-x64.zip', win_sources)
    return {'version': version, 'source': src_zip, 'win_x64': win_zip}


def runtime_map_from_source(repo, stage=None):
    repo = Path(repo).resolve()
    files = [rel for rel in git_files(repo) if rel not in RUNTIME_EXCLUDE]
    result = {rel: (repo / rel).read_bytes() for rel in files}
    for name in BINARIES:
        src = (Path(stage) / name) if stage else (repo / name)
        if not src.is_file():
            raise FileNotFoundError(f'Missing native binary {src}; run build-native first or pass --stage')
        result[name] = src.read_bytes()
    return result


def sync_install(target, repo=ROOT, stage=None, backup=None, dry_run=False, run_tests=False):
    repo = Path(repo).resolve()
    target = Path(target).resolve()
    stage = Path(stage).resolve() if stage else None
    if target == repo:
        raise ValueError('Target install directory must differ from development repo')
    mapping = runtime_map_from_source(repo, stage)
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

    plan = {'create': [], 'update': [], 'unchanged': [], 'extra_preserved': [], 'preserved_local': sorted(local_cfg)}
    for rel, data in sorted(mapping.items()):
        dst = target / rel
        if not dst.exists():
            plan['create'].append(rel)
        elif dst.read_bytes() != data:
            plan['update'].append(rel)
        else:
            plan['unchanged'].append(rel)
    if target.exists():
        for p in sorted(target.rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts and '.git' not in p.parts:
                rel = p.relative_to(target).as_posix()
                if rel not in mapping and rel not in local_cfg:
                    plan['extra_preserved'].append(rel)

    if not dry_run:
        target.mkdir(parents=True, exist_ok=True)
        backup_root = Path(backup).resolve() if backup else None
        for rel in plan['create'] + plan['update']:
            dst = target / rel
            if backup_root and dst.exists():
                bdst = backup_root / rel
                bdst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dst, bdst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(mapping[rel])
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
    if not ((directory / 'SKILL.md').is_file() or (directory / 'skill.md').is_file()):
        raise FileNotFoundError(f'Missing SKILL.md in {directory}')
    forbidden = [p.name for p in directory.iterdir() if p.name in ('score.json', 'qc.json', 'batch.json')]
    if forbidden:
        raise ValueError(f'Private project files found in skill directory: {forbidden}')
    return {'native_checked': len(checked), 'forbidden_present': []}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest='cmd', required=True)

    b = sub.add_parser('build-native', help='Compile the four native targets and write SHA256.txt + toolchain notices')
    b.add_argument('--repo', type=Path, default=ROOT)
    b.add_argument('--stage', type=Path)
    b.add_argument('--zig')
    b.add_argument('--cache-dir', type=Path)

    p = sub.add_parser('package', help='Write source.zip (git tracked) and win-x64.zip (tracked runtime + native)')
    p.add_argument('--repo', type=Path, default=ROOT)
    p.add_argument('--stage', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--version')
    p.add_argument('--allow-dirty', action='store_true')

    s = sub.add_parser('sync-install', help='Sync runtime files to installed skill directory(ies), keeping local-*.txt')
    s.add_argument('--target', type=Path)
    s.add_argument('--host', choices=('antigravity', 'codex', 'all'))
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
        result = package(args.repo, args.stage, args.out, args.version, args.allow_dirty)
    elif args.cmd == 'sync-install':
        targets = resolve_install_targets(args.target, args.host)
        if len(targets) == 1:
            result = sync_install(targets[0], args.repo, args.stage, args.backup, args.dry_run, args.run_tests)
        else:
            result = {
                'targets': {
                    str(t): sync_install(
                        t,
                        args.repo,
                        args.stage,
                        (args.backup / t.parent.parent.name) if args.backup else None,
                        args.dry_run,
                        args.run_tests,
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
