"""Compile a sample score to portable synthesis instructions, not rendered PCM."""
from pathlib import Path
import struct,tempfile
import numpy as np
from scipy import signal
from voice import Bank,SR,hz,frames
from project import load

def filters(low,high):
    sos=signal.butter(2,[low,high],btype='bandpass',fs=SR,output='sos')
    return np.column_stack((sos,signal.sosfilt_zi(sos)))

class Compiler:
    def __init__(self,f):
        self.f=f
        self.keys={}
        self.next_source=0

    def data(self,v):
        x=np.asarray(v,dtype='<f8')
        if not np.isfinite(x).all():raise ValueError('non-finite synthesis data')
        self.f.write(x.tobytes())

    def write(self,bank,e,q,rows,attack,ahead,length,held,d,marks):
        idx=self.keys.setdefault(e['key'],len(self.keys))
        fresh=idx==self.next_source
        if fresh:self.next_source+=1
        offset=max(0,marks[0]-attack-(frames(7) if d.get('sibilant') else 0))
        consonant=q[offset:offset+attack]
        mode=int(bool(d.get('sibilant')))
        if held and 'breath' in d and attack:
            key,a,b=d['breath']
            v=bank.clip(key)[frames(a):frames(b)]
            if len(v)>=attack:consonant=v[-attack:];mode=2
        flags=mode+4*int(held)+8*int(bool(d.get('front_boost')))+16*int('band_db' in e)
        points=e.get('gain_db',[])
        if 'gain_db' in e and not points:raise ValueError('empty gain curve')
        self.f.write(struct.pack('<8id',idx,len(q) if fresh else 0,len(rows),length,
                                 attack,ahead,round(e['s']*SR)-ahead,flags,e['gain']))
        if fresh:self.data(q)
        self.data(rows)
        self.data(consonant)
        if mode==2:self.data(np.std(v))
        self.data(filters(min(100,hz(e['note'])*.7),14600))
        if 'band_db' in e:
            a,b,g=e['band_db']
            self.data(filters(a,b))
            self.data(10**(g/20)-1)
        self.f.write(struct.pack('<i',len(points)))
        if points:
            arr=np.asarray(points)
            if arr.shape!=(len(points),2) or np.any(np.diff(arr[:,0])<0):raise ValueError('invalid gain curve')
            self.data(arr)

def compile_song(score,out):
    cfg=load(score)
    if cfg.get('classic_zip') or not cfg.get('units'):raise ValueError('独立渲染目前支持采样干声工程')
    out=Path(out).resolve()
    if out.exists():raise FileExistsError(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    lead=cfg['lead']
    end=max(t+d for t,n,d,v in lead)
    if end>600 or len(lead)>50000:raise ValueError('工程过长')
    size=round((end+.65)*SR)
    bank=Bank(cfg,cfg.get('root','.'))
    try:
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            dst=Path(tmp)/'plan'
            with dst.open('wb') as f:
                f.write(struct.pack('<4siii',b'MRP1',SR,size,len(lead)))
                writer=Compiler(f)
                bank.exporter=writer
                for i,((s,n,d,g),k) in enumerate(zip(lead,cfg['lyrics'],strict=True)):
                    if not (0<=s<600 and .032<=d<=60 and type(n) is int and 0<=n<=127 and 0<g<=3):
                        raise ValueError('invalid note')
                    e=dict(s=s,key=k,note=n,ms=round(d*1000),gain=.115*g)
                    options=cfg.get('expression',{}).get(str(i),{})
                    e.update({a:b for a,b in options.items() if a in ('turns','cents','gain_db','scale','band_db')})
                    bank.sing(e)
            if out.exists():raise FileExistsError(out)
            dst.rename(out)
    finally:
        for method in (bank.marks,bank.clip,bank.audio):method.cache_clear()
    return dict(file=str(out),notes=len(lead),sources=len(writer.keys),frames=size)
