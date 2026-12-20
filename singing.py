"""Local agent request -> editable vocal score. No model credentials."""
import json,unicodedata
from pathlib import Path
import numpy as np
import parselmouth as pm
from scipy.ndimage import median_filter
from voice import SR,decode
from craft import fit_words
from composer import from_midi

def tokens(text):
    if isinstance(text,list):return list(text)
    out=[]
    for ch in text:
        if ch.isspace() or unicodedata.category(ch).startswith('P'):continue
        if ch in 'ゃゅょぁぃぅぇぉ' and out:out[-1]+=ch
        else:out.append(ch)
    return out

def transcribe(path):
    x=decode(path)
    if not .1<=len(x)/SR<=600:raise ValueError('请提供 0.1 到 600 秒独唱或单音旋律')
    p=pm.Sound(x,SR).to_pitch(.01,70,pitch_ceiling=1100)
    f=p.selected_array['frequency']
    mid=np.where(f>0,69+12*np.log2(np.maximum(1,f)/440),0)
    notes=np.rint(median_filter(mid,7)).astype(int)
    borders=np.r_[0,1+np.flatnonzero(np.diff(notes)),len(notes)]
    lead=[]
    for a,b in zip(borders,borders[1:]):
        if notes[a] and b-a>=7:
            lead.append([round(float(p.xs()[a]-.005),5),int(notes[a]),round((b-a)*.01,4),1])
    if not lead:raise ValueError('没有稳定单音，需独立人声或旋律参考')
    return lead

def draft(count,bpm):
    beat=60/bpm
    pitches=[60,62,64,67,69,67,64,62,64,67,69,72,71,67,62,60]
    result=[];t=.30
    for i in range(count):
        last=i==count-1
        dur=(1.5 if last else 1 if i%4==3 else .5)*beat
        result.append([round(t,6),60 if last else pitches[i%16],round(dur*.93,6),1])
        t+=dur
    return result

def build(r):
    from engine import unit
    from project import read_json
    text=tokens(r['lyrics'])
    words=r.get('readings',text)
    if not text or not isinstance(words,list) or len(words)!=len(text) or not all(isinstance(k,str) and k for k in words):
        raise ValueError('每个歌词单元需要一项读音，分词可用数组')
    bpm=float(r.get('bpm',120))
    if not 30<=bpm<=300:raise ValueError('参考速度需为 30–300 BPM')
    if sum(k in r for k in ('midi','melody','lead'))>1:raise ValueError('只能选一种旋律来源')
    if 'midi' in r:bpm,lead=from_midi(Path(r['midi']))
    elif 'melody' in r:lead=transcribe(r['melody'])
    elif 'lead' in r:lead=r['lead']
    elif 'backing' in r:raise ValueError('伴奏需配套谱面或独唱参考')
    else:lead=draft(len(words),bpm)
    cfg=dict(format=1,idea=r.get('idea',''),lead=lead,bpm=bpm,arrangement=[],units=dict.fromkeys(words),
             room=0,lead_db=0,backing_db=-5,text_tokens=text,source_text=r['lyrics'],readings=words)
    fit_words(cfg,words)
    if 'backing' in r:cfg['backing']=str(Path(r['backing']).resolve(strict=True))
    if 'bank' in r:
        from classic import index,select
        cfg['classic_zip']=str(Path(r['bank']).resolve(strict=True))
        cfg['units'],cfg['lyrics']=select(index(cfg['classic_zip']),words,cfg['lead'])
        cfg['engine']='worldline'
    else:
        if 'library' in r:
            lib=read_json(Path(r['library']))
            if lib.get('classic_zip'):raise ValueError('请直接指定 ZIP')
            cfg.update(root=lib['root'],units={k:lib['units'][k] for k in set(words)})
        else:
            files={k:Path(v).resolve(strict=True) for k,v in r['samples'].items()}
            if len({p.parent for p in files.values()})!=1:raise ValueError('发音切片需在同一文件夹')
            cfg['root']=str(next(iter(files.values())).parent)
            cfg['units']={k:unit(p) for k,p in files.items()}
            missing=set(words)-cfg['units'].keys()
            if missing:raise ValueError('样品未覆盖 '+str(sorted(missing)))
        cfg['engine']='sample'
    rules=read_json(Path(__file__).with_name('pitch.json'))
    style=r.get('style','straight')
    cfg['style']=style
    for i,(_,_,duration,_) in enumerate(cfg['lead']):
        curve=rules[style]
        if duration>=.16 and curve:
            cfg['expression'].setdefault(str(i),{})['cents']=[[round(duration*1000*x),y] for x,y in curve]
    for i,opts in r.get('expression',{}).items():
        if not 0<=int(i)<len(words) or set(opts)-{'cents','gain_db','turns'}:
            raise ValueError('检查音符编号和曲线类型')
        cfg['expression'].setdefault(i,{}).update(opts)
    return cfg
