"""Bounded local content cache. Never deserialize executable objects."""
import hashlib,json,os,sqlite3,time,sys,struct
from pathlib import Path
from functools import lru_cache
import numpy as np
import scipy
from voice import SR,imageio_ffmpeg

def digest(b):
    return hashlib.sha256(b).digest()

def signature(x):
    return digest(json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())

def fingerprint(p):
    with open(p,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

@lru_cache(maxsize=1)
def revision():
    here=Path(__file__).parent
    return [SR,np.__version__,scipy.__version__,sys.version,sys.platform,
            *[fingerprint(here/n) for n in ('voice.py','classic.py','cache04.py','engine.py','analysis_audio.py')]]

class Store:
    def __init__(self):
        self.db=None
        self.hits=self.misses=0
        name=os.environ.get('MUSERELAY_CACHE')
        if name=='off':return
        try:
            root=Path(name) if name else Path(os.getenv('LOCALAPPDATA') or Path.home()/'.cache')/'MuseRelay'/'v04'
            root.mkdir(exist_ok=True,parents=True)
            self.db=sqlite3.connect(root/'audio.sqlite',timeout=.2)
            self.db.execute('CREATE TABLE IF NOT EXISTS items (k BLOB PRIMARY KEY, data BLOB, checksum BLOB, stamp INTEGER)')
            self.db.execute('PRAGMA cache_size=-4096')
        except (OSError,sqlite3.Error):self.db=None

    def get(self,key):
        if self.db is not None:
            try:
                row=self.db.execute('SELECT data,checksum FROM items WHERE k=?',(key,)).fetchone()
                if row and digest(key+row[0])==row[1]:
                    self.hits+=1
                    return row[0]
            except sqlite3.Error:pass
        self.misses+=1

    def put(self,key,data):
        if self.db is None or len(data)>32*1024**2:return
        try:
            self.db.execute('INSERT OR REPLACE INTO items VALUES(?,?,?,?)',(key,data,digest(key+data),time.time_ns()))
            if self.misses%32==0:self.db.commit()
        except sqlite3.Error:self.db.rollback()

    def close(self):
        if self.db is None:return
        try:
            if self.misses:
                db=self.db
                db.commit()
                size=db.execute('PRAGMA page_size').fetchone()[0]
                used=db.execute('PRAGMA page_count').fetchone()[0]-db.execute('PRAGMA freelist_count').fetchone()[0]
                if used*size>512*1024**2:
                    total=0
                    for stamp,n in db.execute('SELECT stamp,length(data) FROM items ORDER BY stamp DESC'):
                        total+=n
                        if total>400*1024**2:
                            db.execute('DELETE FROM items WHERE stamp<=?',(stamp,))
                            db.commit()
                            break
        except sqlite3.Error:pass
        finally:self.db.close()

@lru_cache(maxsize=2)
def decoder_digest(path,size,mtime,ctime):
    return fingerprint(path)

class NoteCache(Store):
    def __init__(self,bank,cfg):
        super().__init__()
        self.bank=bank
        self.files={}
        self.zip=cfg.get('classic_zip')
        self.source=fingerprint(self.zip) if self.zip else None
        self.decoder=None

    def measure(self,x,analyze):
        if self.db is None:return analyze(x)
        key=signature(['metrics',revision(),x.shape,str(x.dtype),digest(memoryview(x).cast("B")).hex()])
        data=self.get(key)
        if data is not None:return json.loads(data)
        info=analyze(x)
        self.put(key,json.dumps(info).encode())
        return info

    def check_audio(self,q,h,ms,n,d,event,analyze):
        if self.db is None:return analyze(q,h,ms,n,d,event)
        import parselmouth
        key=signature(['post-join',revision(),parselmouth.__version__,str(q.dtype),
                       int(h),ms,n,d,bool(event.get('turns')),digest(q.tobytes()).hex()])
        hits,misses=self.hits,self.misses
        data=self.get(key)
        if data is None:
            result=analyze(q,h,ms,n,d,event)
            self.put(key,json.dumps(result).encode())
        else:result=json.loads(data)
        self.hits,self.misses=hits,misses
        return result

    def sing(self,e):
        if self.db is None:return self.bank.sing(e)
        u=self.bank.units[e['key']]
        if self.zip:
            source=self.source
        else:
            name=u['file']
            if name not in self.files:
                root=self.bank.sfroot if u.get('sample') else self.bank.root
                p=(root/name).resolve()
                if not p.is_relative_to(root):raise ValueError('采样超出素材目录')
                self.files[name]=fingerprint(p)
            source=self.files[name]
            if self.bank.hashes.get(name,source)!=source:raise ValueError('采样摘要不匹配')
            if not self.decoder:
                exe=Path(imageio_ffmpeg.get_ffmpeg_exe()).resolve()
                stat=exe.stat()
                self.decoder=decoder_digest(exe,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        args={k:v for k,v in e.items() if k not in ('s','gain','role','lyric')}
        key=signature([revision(),getattr(self.bank,'engine_id','external'),source,self.decoder,u,args])
        data=self.get(key)
        if data is not None:
            head,kind=struct.unpack_from('<iB',data)
            return np.frombuffer(data,dtype='<f4' if kind==4 else '<f8',offset=5).copy(),head
        q,h=self.bank.sing(e)
        if q.dtype in (np.dtype('<f4'),np.dtype('<f8')):
            self.put(key,struct.pack('<iB',h,q.itemsize)+q.tobytes())
        return q,h
