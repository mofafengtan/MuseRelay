"""Windows x64 adapter for one verified OpenUtau Worldline ABI."""
import ctypes as c
import hashlib, os, re, zipfile, io, math
from pathlib import Path
from functools import lru_cache
import numpy as np
from scipy.io import wavfile
from scipy.signal import resample_poly
from voice import SR,frames

HASH='1a478b290e3ee4409a38ba37435c8b2dd8bfcab555ce511a406f753d6bd8a05f'

def engine():
    candidates=[Path(p)/'worldline.dll' for p in (os.getenv('OPENUTAU_HOME'),r'D:\OpenUtau',str(Path.home()/'AppData/Local/OpenUtau')) if p]
    for p in candidates:
        if p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()==HASH:
            return c.CDLL(str(p.resolve()))
    raise RuntimeError('未找到通过 ABI 校验的 Worldline，保留原工程。可指定 OPENUTAU_HOME。')

class Request(c.Structure):
    _fields_=[('fs',c.c_int),('length',c.c_int),('samples',c.c_void_p),('flen',c.c_int),
              ('frq',c.c_void_p),('tone',c.c_int)]+[(k,c.c_double) for k in
              'velocity offset duration consonant cutoff volume modulation tempo'.split()]+[
              ('plen',c.c_int),('pitch',c.c_void_p)]+[(k,c.c_int) for k in 'g O P Mt Mb Mv'.split()]

def vowel(k):
    for v,group in zip('aiueon',['あかがさざただなはばぱまやらわゃぁ','いきぎしじちぢにひびぴみりぃ','うくぐすずつづぬふぶぷむゆるゅぅ','えけげせぜてでねへべぺめれぇ','おこごそぞとどのほぼぽもよろをょぉ','ん']):
        if k[-1] in group:return v
    return '-'

def index(path):
    from cache04 import Store,fingerprint,signature,revision
    import json
    cache=Store()
    try:
        key=signature(['index',revision(),fingerprint(path)])
        raw=cache.get(key)
        if raw:return json.loads(raw)
        rows=read_index(path)
        cache.put(key,json.dumps(rows,ensure_ascii=False).encode())
        return rows
    finally:cache.close()

def read_index(path):
    rows={}
    with zipfile.ZipFile(path) as z:
        names={i.filename.replace(chr(92),'/'):i for i in z.infolist()}
        for n,entry in names.items():
            if n.split('/')[-1].lower()!='oto.ini' or entry.file_size>8_000_000:continue
            raw=z.read(entry)
            try: text=raw.decode('utf-8-sig')
            except UnicodeError:text=raw.decode('cp932')
            prefix=n[:-7]
            for line in text.splitlines():
                if '=' not in line:continue
                file,values=line.split('=',1)
                parts=values.split(',')
                if len(parts)!=6:continue
                alias=parts[0] or Path(file).stem
                match=re.search(r'([A-G])(#?)([0-8])$',alias)
                pitch=60
                if match:
                    pitch=(int(match[3])+1)*12+'C D EF G A B'.index(match[1])+bool(match[2])
                    alias=alias[:match.start()].strip()
                item=names.get(prefix+file)
                if not item or not file.lower().endswith('.wav') or item.file_size>40_000_000:continue
                try: params=list(map(float,parts[1:]))
                except ValueError:continue
                if not all(math.isfinite(v) for v in params):continue
                rows.setdefault(alias,[]).append(dict(file=item.filename,oto=params,pitch=pitch,alias=parts[0]))
    if not rows:raise ValueError('ZIP 中没有匹配 WAV 的 classic oto.ini')
    return rows

def select(rows,words,lead):
    units={}; keys=[]; prev='-'; end=-1
    for i,(word,(t,n,d,v)) in enumerate(zip(words,lead,strict=True)):
        if t-end>.09:prev='-'
        options=[prev+' '+word,'- '+word,word]
        alias=next((a for a in options if a in rows),None)
        if not alias:raise ValueError(f'第 {i+1} 字 {word} 无发音，Agent 需核对读音或换音源')
        unit=min(rows[alias],key=lambda r:abs(n-r['pitch']))
        key=unit['alias'] or word
        units[key]=dict(unit,vowel_ms=[0,max(1,round(abs(unit['oto'][2])-unit['oto'][3]))])
        keys.append(key)
        prev=vowel(word);end=t+d
    return units,keys

class WorldBank:
    def __init__(self,cfg):
        self.path=cfg['classic_zip']
        self.units=cfg['units']
        self.lib=engine()
        self.lib.Resample.argtypes=[c.POINTER(Request),c.POINTER(c.c_void_p)]
        self.lib.Resample.restype=c.c_int
        self.free=c.windll.ole32.CoTaskMemFree
        self.free.argtypes=[c.c_void_p]
        self.free.restype=None

    @lru_cache(maxsize=12)
    def audio(self,name):
        with zipfile.ZipFile(self.path) as z:
            if z.getinfo(name).file_size>40_000_000:raise ValueError('WAV 过大')
            rate,x=wavfile.read(io.BytesIO(z.read(name)))
        if x.dtype!=np.int16 or x.ndim!=1 or not 16000<=rate<=96000:
            raise ValueError('当前适配单声道 16 位 PCM')
        x=x.astype('d')/32768
        if rate!=SR:x=resample_poly(x,SR,rate)
        return np.ascontiguousarray(x,dtype='d')

    def sing(self,ev):
        unit=self.units[ev['key']]
        x=self.audio(unit['file'])
        offset,cons,cut,pre,overlap=unit['oto']
        length=1000*len(x)/SR
        active=-cut if cut<0 else length-offset-cut
        if not (0<=offset and 0<=pre<active and 0<=cons<active and
                offset+active<=length+1 and 40<=active<=15000 and 24<=ev['note']<=108):
            raise ValueError('无效 oto 或超出支持音域 '+ev['key'])
        dur=ev['ms']+pre
        ts=np.arange(0,dur+120,500/96)-pre
        bend=np.zeros_like(ts)
        if 'previous_note' in ev:
            bend+=(ev['previous_note']-ev['note'])*100*np.clip((-ts-8)/45,0,1)
        last=ev['note']
        for at,n in ev.get('turns',[]):
            bend+=(n-last)*100*np.clip((ts-at+18)/36,0,1)
            last=n
        if ev.get('cents'):bend+=np.interp(ts,*zip(*ev['cents']))
        pitch=np.ascontiguousarray(np.rint(bend).clip(-4800,4800),dtype=np.int32)
        req=Request(SR,len(x),x.ctypes.data,0,None,ev['note'],100,offset,dur,cons,cut,100,0,120,
                    len(pitch),pitch.ctypes.data,0,0,86,0,0,100)
        ptr=c.c_void_p()
        size=self.lib.Resample(c.byref(req),c.byref(ptr))
        try:
            if not ptr.value or not 0<size<SR*80:raise ValueError('Worldline 无有效输出')
            y=np.ctypeslib.as_array(c.cast(ptr,c.POINTER(c.c_float)),shape=(size,)).copy()
        finally:
            if ptr.value:self.free(ptr)
        h=frames(pre)
        y=y[:h+frames(ev['ms'])]
        if len(y)<=h or not np.isfinite(y).all() or abs(y).max()<1e-6:raise ValueError('无有效发声')
        attack=min(len(y),frames(max(6,min(overlap,pre))))
        y[:attack]*=np.linspace(0,1,attack)
        y[-220:]*=np.linspace(1,0,min(220,len(y)))
        if ev.get('gain_db'):y*=10**(np.interp((np.arange(len(y))-h)*1000/SR,*zip(*ev['gain_db']))/20)
        return y*(.24/max(.02,np.sqrt(np.mean(y*y)))),h
