"""Decoupled workflow module discovery, matching and on-demand loading."""
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
BUILTIN_DIR = ROOT / 'workflows'
SKIP_NAMES = {'index.md', 'readme.md'}


def _parse_list(raw):
    text = raw.strip()
    if text.startswith('[') and text.endswith(']'):
        text = text[1:-1]
    return [item.strip().strip('"\'') for item in text.split(',') if item.strip().strip('"\'')]


def parse_workflow_file(path):
    path = Path(path)
    text = path.read_text(encoding='utf-8-sig')
    meta = {}
    body = text
    m = re.match(r'^---\r?\n(.*?)\r?\n---\r?\n?', text, re.S)
    if m:
        body = text[m.end():].lstrip('\r\n')
        for line in m.group(1).splitlines():
            line = line.strip()
            if not line or line.startswith('#') or ':' not in line:
                continue
            k, v = line.split(':', 1)
            k = k.strip().lower()
            v = v.strip()
            if k in ('tags', 'triggers'):
                meta[k] = _parse_list(v)
            else:
                meta[k] = v.strip('"\'')
    wf_id = meta.get('id') or path.stem
    title = meta.get('title')
    if not title:
        hm = re.search(r'^#\s+(.+)$', body, re.M)
        title = hm.group(1).strip() if hm else wf_id
    return {
        'id': wf_id,
        'title': title,
        'status': meta.get('status', 'custom'),
        'tags': meta.get('tags', []),
        'triggers': meta.get('triggers', []),
        'summary': meta.get('summary', ''),
        'path': str(path.resolve()),
        'body': body,
    }


def workflow_dirs(extra_dir=None, env=None):
    env = os.environ if env is None else env
    dirs = []
    if BUILTIN_DIR.is_dir():
        dirs.append(BUILTIN_DIR)
    env_dirs = env.get('MUSERELAY_WORKFLOWS_DIR', '')
    for part in env_dirs.split(os.pathsep):
        part = part.strip()
        if part:
            p = Path(part).expanduser().resolve()
            if p.is_dir() and p not in dirs:
                dirs.append(p)
    if extra_dir:
        p = Path(extra_dir).expanduser().resolve()
        if not p.is_dir():
            raise FileNotFoundError(f'工作流目录不存在: {p}')
        if p not in dirs:
            dirs.append(p)
    return dirs


def load_all(extra_dir=None, env=None):
    # Later directories (env / --dir) override built-in workflows with the same id.
    by_id = {}
    dirs = workflow_dirs(extra_dir=extra_dir, env=env)
    for d in dirs:
        for p in sorted(d.glob('*.md')):
            if p.name.lower() in SKIP_NAMES:
                continue
            item = parse_workflow_file(p)
            item['source'] = 'builtin' if d == BUILTIN_DIR else 'external'
            by_id[item['id']] = item
    return by_id, dirs


def _public_meta(item):
    return {k: v for k, v in item.items() if k != 'body'}


def list_workflows(extra_dir=None, env=None):
    by_id, dirs = load_all(extra_dir=extra_dir, env=env)
    return {
        'dirs': [str(d) for d in dirs],
        'workflows': [_public_meta(by_id[k]) for k in sorted(by_id)],
    }


def show_workflow(name, extra_dir=None, env=None):
    if not name:
        raise ValueError('show 需要提供 --name <工作流ID>')
    by_id, _ = load_all(extra_dir=extra_dir, env=env)
    if name not in by_id:
        available = ', '.join(sorted(by_id)) or '(空)'
        raise KeyError(f'未找到工作流 {name!r}，可用模块: {available}')
    item = dict(by_id[name])
    item['content'] = item.pop('body')
    return item


def match_workflows(query, extra_dir=None, env=None):
    if not query or not query.strip():
        raise ValueError('match 需要提供 --query <任务描述或曲风关键词>')
    q = query.strip().lower()
    tokens = [t for t in re.split(r'[\s,/，、;；|]+', q) if t]
    by_id, dirs = load_all(extra_dir=extra_dir, env=env)
    scored = []
    for item in by_id.values():
        score = 0
        matched = []
        for trig in item['triggers']:
            tl = trig.lower()
            if tl and (tl in q or any(tl == tok for tok in tokens)):
                score += 4
                matched.append(trig)
        for tag in item['tags']:
            tl = tag.lower()
            if tl and (tl in q or any(tl == tok for tok in tokens)):
                score += 2
                if tag not in matched:
                    matched.append(tag)
        hay = f"{item['id']} {item['title']} {item['summary']}".lower()
        for tok in tokens:
            if len(tok) >= 2 and tok in hay:
                score += 1
        if score > 0:
            entry = _public_meta(item)
            entry['score'] = score
            entry['matched'] = matched
            scored.append(entry)
    scored.sort(key=lambda x: (-x['score'], x['id']))
    return {
        'query': query,
        'dirs': [str(d) for d in dirs],
        'matches': scored,
    }


def dispatch(action, name=None, query=None, extra_dir=None, env=None):
    act = (action or '').strip().lower()
    if act == 'list':
        return list_workflows(extra_dir=extra_dir, env=env)
    if act == 'show':
        return show_workflow(name, extra_dir=extra_dir, env=env)
    if act == 'match':
        return match_workflows(query, extra_dir=extra_dir, env=env)
    raise ValueError(f'未知 workflow 子操作 {action!r}，支持: list / match / show')
