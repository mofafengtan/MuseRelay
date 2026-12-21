"""Versioned score and revision contract shared by CLI and Python."""
import json
from pathlib import Path
from copy import deepcopy

FORMAT=1

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def normalize(data):
    if not isinstance(data,dict) or type(data.get('format',FORMAT)) is not int or data.get('format',FORMAT)!=FORMAT:
        raise ValueError('不支持的工程格式')
    if not isinstance(data.get('lead'),list) or not data['lead'] or 'bpm' not in data:
        raise ValueError('工程需要非空主旋律和速度')
    return {'format':FORMAT, **data}

def load(path):
    return normalize(read_json(path))

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), "utf8")



def revise(data,patch,feedback,locks,parent):
    cfg=deepcopy(normalize(data))
    if not isinstance(patch,dict):
        raise ValueError('修改内容须为 JSON 对象')
    for key in locks:
        if key not in cfg or key=='history' or patch.get(key,cfg[key])!=cfg[key]:
            raise ValueError('锁定字段不存在或被修改 '+key)
    if patch.get('bpm',cfg['bpm'])!=cfg['bpm'] and 'lead' not in patch:
        raise ValueError('改速需同步提供重新计时的 lead')
    allowed=set(cfg.keys()) | {'expression','lyrics','units','root','backing'}
    if not isinstance(patch,dict) or not patch or set(patch)-allowed or {'history','format','voice_gain'} & set(patch):
        raise ValueError('修改文件需要使用有效的乐谱字段')
    cfg.setdefault('history',[]).append(dict(parent=parent,
        feedback=feedback,fields=sorted(patch),verified_locks=locks))
    cfg.update(patch)

    return normalize(cfg)
