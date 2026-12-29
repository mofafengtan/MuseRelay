"""Local sample distillation. Store measurements and source references only."""
from pathlib import Path
from collections import defaultdict
import math,re,subprocess
import numpy as np
import parselmouth as pm
from project import read_json
from voice import SR,decode,Bank
from cache04 import fingerprint

AUDIO={'.wav','.flac','.mp3','.ogg','.aac','.m4a','.opus','.aiff','.mp4','.mkv','.webm'}
NAMES={'ha60':'哈','ha72':'哈','ji60':'基','mi60':'米','man':'曼','bo':'波','chick':'鸡'}

def _default_hachimi_bank():
    rel=Path('hachimi-otomad/references/hachimi-bank.json')
    candidates=[
        Path(__file__).resolve().parent.parent/rel,
        Path.home()/'.codex/skills'/rel,
        Path.home()/'.agents/skills'/rel,
        Path.home()/'.qoder/skills'/rel,
        Path.home()/'.dsh/skills'/rel,
        Path.home()/'.dsh/profiles/desktop/.dsh/skills'/rel,
    ]
    for p in candidates:
        if p.is_file():return p
    return candidates[1]

def catalog(path=None):
    explicit=path is not None
    path=Path(path) if explicit else _default_hachimi_bank()
    result=defaultdict(list)
    if explicit and not path.is_file():raise FileNotFoundError(path)
    if path.is_file():
        ref=read_json(path)
        known={}
        for k,u in ref['units'].items():
            sha=ref.get('sha256',{}).get(u['file'])
            if not sha and ref.get('root'):
                root=Path(ref['root']).resolve()
                item=(root/u['file']).resolve()
                if not item.is_relative_to(root):raise ValueError('标注路径超出音源目录')
                if item not in known:known[item]=fingerprint(item)
                sha=known[item]
            if sha:result[sha].append((k,u))
    return result

def regions(x):
    if not .085<=len(x)/SR<=600:raise ValueError('录音需在 85 ms 至 10 分钟之间')
    pitch=pm.Sound(x,SR).to_pitch(.005,80,pitch_ceiling=1100)
    f=pitch.selected_array['frequency']
    t=pitch.xs()
    ix=np.flatnonzero(f>0)
    if len(ix)<8:return []
    cuts=np.flatnonzero((np.diff(ix)>4)|(abs(np.diff(np.log2(f[ix])))>.16))+1
    out=[]
    for run in np.split(ix,cuts):
        a,b=t[run[0]],t[run[-1]]
        hz=float(np.median(f[run]))
        if b-a<.035 or (b-a)*hz<6:continue
        start=max(0,round((a-.095)*SR))
        end=min(len(x),round((b+.04)*SR))
        va,vb=round(1000*(a-start/SR)),round(1000*(b-start/SR))
        out.append(dict(cut_s=[start/SR,end/SR],vowel_ms=[va,vb],hz=round(hz,3),head_ms=min(35,va-4)))
    return out

def describe(x,u):
    offset=round(u.get('cut_s',[0])[0]*SR)
    a,b=[offset+round(ms*SR/1000) for ms in u['vowel_ms']]
    y=x[a:b].astype(float)
    if len(y)<16 or not np.isfinite(y).all() or np.std(y)<1e-5:raise ValueError('静音或损坏')
    # Limit the analysis window only, never truncate the rendered sample.
    y=y[:SR]
    amp=np.abs(np.fft.rfft((y-y.mean())*np.hanning(len(y))))
    freq=np.fft.rfftfreq(len(y),1/SR)
    return dict(rms_db=round(float(10*np.log10(np.mean(y*y))),2),
                centroid_hz=round(float(np.dot(amp,freq)/max(1e-10,amp.sum())),2),
                duration_ms=u['vowel_ms'][1]-u['vowel_ms'][0])

def build(source,reference=None):
    from singing import tokens
    src=Path(source).resolve(strict=True)
    if src.suffix.lower()=='.zip' and src.is_file():
        from classic import index
        from phonemes import classic_aliases
        rows=index(src)
        return dict(voice_format=1,kind='classic',bank=str(src),sha256=fingerprint(src),
                    aliases=sorted(classic_aliases(rows)),entries=sum(map(len,rows.values())),
                    phonemizer='VCV' if any(re.match('^[aiueon] ',k) for k in rows) else 'CV')
    root=src if src.is_dir() else src.parent
    paths=sorted(p for p in (src.rglob('*') if src.is_dir() else [src])
                 if p.suffix.lower() in AUDIO|{'.sf2'} and p.is_file() and p.resolve().is_relative_to(root))
    if not paths and src.is_dir():
        zips=list(src.glob('*.zip'))
        if len(zips)==1:return build(zips[0],reference)
        if len(zips)>1:raise ValueError('含多套音源，需分别导入 ZIP')
    if not paths:raise ValueError('没有可用素材，经典音源请直接指定 ZIP')
    refs=catalog()
    if reference:
        for sha,entries in catalog(reference).items():
            merged=dict(refs[sha])
            merged.update(entries)
            refs[sha]=list(merged.items())
    units={};aliases=defaultdict(list);profiles={};issues=[];hashes={}
    bank=Bank({'units':units},root)
    for p in paths:
        name=p.relative_to(root).as_posix()
        try:
            sha=fingerprint(p)
            hashes[name]=sha
            items=[]
            if sha in refs:
                for k,u in refs[sha]:
                    label=NAMES.get(k,re.sub(r'\d+$','',k))
                    items.append((k,label,dict(u,file=name),'catalog'))
            elif p.suffix.lower()=='.sf2':
                raise ValueError('未知 SF2 需要采样区域标注')
            else:
                x=bank.audio(name,None)
                spans=regions(x)
                if not spans:raise ValueError('无稳定元音')
                side=p.with_suffix('.txt')
                stem=re.sub(r'[_-]?\d+$','',p.stem)
                labels=side.read_text('utf-8-sig').split() if side.is_file() else (
                    [stem] if stem and re.fullmatch('[a-zA-Z]+',stem) else tokens(stem))
                method='sidecar' if side.is_file() else 'filename'
                if len(labels)!=len(spans):
                    if len(labels)==1 and len(spans)>1 and not side.is_file():
                        spans=[max(spans,key=lambda u:u['vowel_ms'][1]-u['vowel_ms'][0])]
                        issues.append([name,'多个候选，单字取最长元音'])
                    else:
                        method='unlabeled'
                        labels=[f'unit_{len(units)+i+1}' for i in range(len(spans))]
                        issues.append([name,'读音与分段数不符，使用临时键'])
                for k,u in zip(labels,spans):items.append((k,k,dict(u,file=name),method))
            for k,label,u,method in items:
                key=k
                while key in units:key+='#'
                units[key]=u
                try:
                    x=bank.audio(name,u.get('sample'))
                    profile=describe(x,u)
                    if method!='catalog':bank.marks(key)
                except (ValueError,IndexError,RuntimeError) as exc:
                    del units[key]
                    issues.append([name,str(exc)])
                    continue
                aliases[label].append(key)
                profiles[key]=dict(profile,method=method)
        except (ValueError,RuntimeError,OSError,subprocess.CalledProcessError) as exc:
            issues.append([name,str(exc)])
    for u in units.values():
        if 'breath' in u and u['breath'][0] not in units:
            u.pop('breath')
    bank.audio.cache_clear()
    bank.clip.cache_clear()
    bank.marks.cache_clear()
    if not units:raise ValueError('无可用发音 '+str(issues[:3]))
    return dict(voice_format=1,kind='samples',phonemizer='sample',root=str(root),sha256=hashes,
                units=units,aliases=dict(aliases),profiles=profiles,issues=issues)

def choose(lib,words,lead):
    keys=[]
    # Stay in one source family across a take. Ties favor the original recording.
    coverage=[sum(any(bool(lib['units'][k].get('sample'))==sf
                      for k in lib['aliases'].get(w,[w]) if k in lib['units']) for w in words)
              for sf in (False,True)]
    prefer_sf=coverage[1]>coverage[0]
    for word,(_,pitch,dur,_) in zip(words,lead,strict=True):
        def cost(key):
            unit=lib['units'][key]
            a,b=unit['vowel_ms']
            ratio=1000*dur/(b-a)
            shift=abs(pitch-(69+12*math.log2(unit['hz']/440)))
            return (bool(unit.get('sample'))!=prefer_sf,
                    shift+6*max(0,math.log2(ratio/2)),key)
        choices=lib['aliases'].get(word,[word])
        if not choices or any(k not in lib['units'] for k in choices):raise ValueError('未找到发音 '+word)
        keys.append(min(choices,key=cost))
    return keys

def export(source,out,reference=None):
    path=Path(out)
    if path.exists():raise FileExistsError(path)
    lib=build(source,reference)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf8') as f:
        import json
        json.dump(lib,f,indent=2,ensure_ascii=False,allow_nan=False)
    return dict(kind=lib['kind'],phonemizer=lib['phonemizer'],aliases=len(lib['aliases']),
                entries=lib.get('entries',len(lib.get('units',{}))),issues=len(lib.get('issues',[])),file=str(path))
