"""Versioned score and revision contract shared by CLI and Python."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

FORMAT = 1
EVENT_FIELDS = {'lead', 'lyrics', 'expression'}


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def normalize(data):
    if not isinstance(data, dict) or type(data.get('format', FORMAT)) is not int or data.get('format', FORMAT) != FORMAT:
        raise ValueError('不支持的工程格式')
    if not isinstance(data.get('lead'), list) or not data['lead'] or 'bpm' not in data:
        raise ValueError('工程需要非空主旋律和速度')
    return {'format': FORMAT, **data}


def load(path):
    return normalize(read_json(path))


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), "utf8")


def digest(data):
    """Canonical SHA-256 of normalized musical score content (excluding history)."""
    cfg = normalize(data)
    body = {k: v for k, v in cfg.items() if k != 'history'}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def event_id(cfg, index):
    """Stable human-readable identifier for a lead note event."""
    lead = cfg.get('lead', []) if isinstance(cfg, dict) else []
    lyrics = cfg.get('lyrics', []) if isinstance(cfg, dict) else []
    item = lead[index] if 0 <= index < len(lead) else None
    lyric = lyrics[index] if isinstance(lyrics, list) and 0 <= index < len(lyrics) and lyrics[index] else None
    if isinstance(item, (list, tuple)) and len(item) >= 3:
        tag = str(lyric) if lyric is not None else f'm{item[1]}'
        return f'lead[{index}]:{tag}@{float(item[0]):.3f}'
    return f'lead[{index}]'


def parse_index_spec(spec, limit=None):
    """Parse index selector such as '2,4-6' or [2, 4, 5, 6] into sorted unique ints."""
    if spec is None:
        return None
    indices = set()
    if isinstance(spec, str):
        parts = [p.strip() for p in spec.split(',') if p.strip()]
        if not parts:
            raise ValueError('索引范围不能为空')
        for part in parts:
            if '-' in part:
                m = re.fullmatch(r'(\d+)-(\d+)', part)
                if not m:
                    raise ValueError(f'无效索引区间: {part}')
                a, b = int(m.group(1)), int(m.group(2))
                if a > b:
                    raise ValueError(f'索引区间起点大于终点: {part}')
                indices.update(range(a, b + 1))
            elif part.isdigit():
                indices.add(int(part))
            else:
                raise ValueError(f'无效索引: {part}')
    elif isinstance(spec, (list, tuple, set)):
        for x in spec:
            if type(x) is not int or x < 0:
                raise ValueError(f'索引须为非负整数: {x!r}')
            indices.add(x)
        if not indices:
            raise ValueError('索引范围不能为空')
    else:
        raise ValueError('allow_indices 须为索引字符串或整数列表')
    ordered = sorted(indices)
    if limit is not None and ordered[-1] >= limit:
        raise ValueError(f'索引越界: {ordered[-1]} >= {limit}')
    return ordered


def _check_digest(data, expected_digest):
    if not expected_digest:
        return
    if not isinstance(expected_digest, str) or len(expected_digest.strip()) < 12:
        raise ValueError('expected_digest 须为至少 12 位十六进制摘要')
    actual = digest(data)
    want = expected_digest.strip().lower()
    if not (actual == want or actual.startswith(want)):
        raise ValueError(f'底稿摘要不匹配（期望 {want}，实际 {actual[:16]}），工程已被修改，拒绝写入')


def _check_event_lock(cfg, patch, field, spec):
    if field not in cfg:
        raise ValueError(f'锁定字段不存在 {field}.{spec}')
    n_notes = len(cfg['lead'])
    indices = parse_index_spec(spec, limit=n_notes)
    if field not in patch:
        return
    if field in ('lead', 'lyrics'):
        old_arr, new_arr = cfg[field], patch[field]
        if not isinstance(new_arr, list):
            raise ValueError(f'锁定字段类型不匹配 {field}.{spec}')
        for i in indices:
            if i >= len(old_arr) or i >= len(new_arr) or old_arr[i] != new_arr[i]:
                raise ValueError(f'锁定事件被修改 {field}.{i}')
    elif field == 'expression':
        old_exp, new_exp = cfg.get('expression', {}), patch['expression']
        if not isinstance(new_exp, dict):
            raise ValueError(f'锁定字段类型不匹配 expression.{spec}')
        for i in indices:
            key = str(i)
            if old_exp.get(key) != new_exp.get(key):
                raise ValueError(f'锁定事件被修改 expression.{i}')


def _check_allow_indices(cfg, patch, allow_indices):
    if allow_indices is None:
        return None
    n_notes = len(cfg['lead'])
    allowed = parse_index_spec(allow_indices, limit=n_notes)
    allowed_set = set(allowed)
    for field in ('lead', 'lyrics'):
        if field in patch:
            old_arr = cfg.get(field)
            new_arr = patch[field]
            if not isinstance(old_arr, list) or not isinstance(new_arr, list) or len(new_arr) != len(old_arr):
                raise ValueError(f'指定 allow_indices 时不能增删 {field} 长度')
            for i in range(len(old_arr)):
                if i not in allowed_set and old_arr[i] != new_arr[i]:
                    raise ValueError(f'允许范围外的事件被修改 {field}.{i}')
    if 'expression' in patch:
        old_exp = cfg.get('expression', {})
        new_exp = patch['expression']
        if not isinstance(new_exp, dict):
            raise ValueError('expression 须为 JSON 对象')
        for key in set(old_exp) | set(new_exp):
            idx = int(key) if key.isdigit() else None
            if (idx is None or idx not in allowed_set) and old_exp.get(key) != new_exp.get(key):
                raise ValueError(f'允许范围外的表情被修改 expression.{key}')
    return allowed


def _validate_and_apply(data, patch, locks=(), allow_indices=None, expected_digest=None):
    _check_digest(data, expected_digest)
    cfg = deepcopy(normalize(data))
    if not isinstance(patch, dict):
        raise ValueError('修改内容须为 JSON 对象')
    for key in locks:
        if '.' in key:
            field, spec = key.split('.', 1)
            if field not in EVENT_FIELDS:
                raise ValueError('锁定字段不存在或不支持事件级锁 ' + key)
            _check_event_lock(cfg, patch, field, spec)
        else:
            if key not in cfg or key == 'history' or patch.get(key, cfg[key]) != cfg[key]:
                raise ValueError('锁定字段不存在或被修改 ' + key)
    allowed_list = _check_allow_indices(cfg, patch, allow_indices)
    if patch.get('bpm', cfg['bpm']) != cfg['bpm'] and 'lead' not in patch:
        raise ValueError('改速需同步提供重新计时的 lead')
    allowed = set(cfg.keys()) | {'expression', 'lyrics', 'units', 'root', 'backing'}
    if not patch or set(patch) - allowed or {'history', 'format', 'voice_gain'} & set(patch):
        raise ValueError('修改文件需要使用有效的乐谱字段')
    return cfg, allowed_list


def revise(data, patch, feedback, locks, parent, allow_indices=None, expected_digest=None):
    parent_digest = digest(data)
    cfg, allowed_list = _validate_and_apply(data, patch, locks, allow_indices, expected_digest)
    entry = dict(parent=parent, parent_digest=parent_digest, feedback=feedback,
                 fields=sorted(patch), verified_locks=list(locks))
    if allowed_list is not None:
        entry['allow_indices'] = allowed_list
    cfg.setdefault('history', []).append(entry)
    cfg.update(patch)
    return normalize(cfg)


def preview_revise(data, patch, locks=(), allow_indices=None, expected_digest=None, pre_ms=0.0):
    """Dry-run a revision: validate guards and report changed events, windows and protected zones."""
    pre_ms = float(pre_ms)
    if not (0.0 <= pre_ms <= 200.0):
        raise ValueError('pre_ms 范围须在 0 到 200 毫秒')
    base = normalize(data)
    parent_digest = digest(base)
    cfg, allowed_list = _validate_and_apply(base, patch, locks, allow_indices, expected_digest)
    cfg.update(patch)
    amended = normalize(cfg)
    after_digest = digest(amended)

    changed_fields = sorted(k for k in (base.keys() | amended.keys()) - {'history'} if base.get(k) != amended.get(k))
    b_lead, a_lead = base.get('lead', []), amended.get('lead', [])
    b_lyr, a_lyr = base.get('lyrics', []), amended.get('lyrics', [])
    b_exp, a_exp = base.get('expression', {}), amended.get('expression', {})
    n_max = max(len(b_lead), len(a_lead))

    changed_events = []
    protected_indices = []
    starts, ends = [], []
    for i in range(n_max):
        bl = b_lead[i] if i < len(b_lead) else None
        al = a_lead[i] if i < len(a_lead) else None
        by = b_lyr[i] if isinstance(b_lyr, list) and i < len(b_lyr) else None
        ay = a_lyr[i] if isinstance(a_lyr, list) and i < len(a_lyr) else None
        be = b_exp.get(str(i)) if isinstance(b_exp, dict) else None
        ae = a_exp.get(str(i)) if isinstance(a_exp, dict) else None
        if (bl, by, be) == (al, ay, ae):
            if i < len(b_lead):
                protected_indices.append(i)
            continue
        t_candidates = []
        for ev in (bl, al):
            if isinstance(ev, (list, tuple)) and len(ev) >= 3:
                t_candidates.append((float(ev[0]), float(ev[0]) + float(ev[2])))
        t_range = [round(min(x[0] for x in t_candidates), 4), round(max(x[1] for x in t_candidates), 4)] if t_candidates else None
        if t_range:
            starts.append(t_range[0])
            ends.append(t_range[1])
        changed_events.append(dict(
            index=i,
            event_id=event_id(base if bl is not None else amended, i),
            time_range=t_range,
            before=dict(lead=bl, lyric=by, expression=be),
            after=dict(lead=al, lyric=ay, expression=ae),
        ))

    edit_window = [round(min(starts), 4), round(max(ends), 4)] if starts else None
    transition_window = [round(max(0.0, edit_window[0] - pre_ms / 1000.0), 4), edit_window[1]] if edit_window else None
    global_fields = sorted(set(changed_fields) - EVENT_FIELDS)
    has_mix_fx = bool(amended.get('room', 0) or amended.get('backing') or amended.get('arrangement'))
    deps = ['dry_voice'] + (['mix_and_reverb', 'mp3_export'] if has_mix_fx else ['mp3_export'])
    return dict(
        dry_run=True,
        parent_digest=parent_digest,
        after_digest=after_digest,
        changed_fields=changed_fields,
        global_fields_changed=global_fields,
        changed_events=changed_events,
        protected_indices=protected_indices,
        allow_indices=allowed_list,
        verified_locks=list(locks),
        edit_window_s=edit_window,
        transition_window_s=transition_window,
        dependencies=deps,
        dry_only_local_invariant=bool(changed_events) and not global_fields and len(b_lead) == len(a_lead),
    )
