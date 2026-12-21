"""Optional native resynthesizer and portable score exporter."""
import ctypes as ct
import hashlib,sys
import os
from functools import lru_cache
from pathlib import Path
import numpy as np

@lru_cache(maxsize=2)
def _load(path):
    dll=ct.CDLL(str(path))
    if dll.mr_version()!=1:raise RuntimeError('Unsupported native DSP ABI')
    p=ct.POINTER(ct.c_double)
    dll.mr_grains.argtypes=[p,ct.c_int,p,ct.c_int,p,ct.c_int,p,p,ct.POINTER(ct.c_int)]
    dll.mr_grains.restype=ct.c_int
    return dll,hashlib.sha256(path.read_bytes()).hexdigest()

def backend():
    mode=os.getenv('MUSERELAY_ENGINE','auto')
    if mode=='python':return None,'python'
    if mode not in ('auto','native'):raise ValueError('MUSERELAY_ENGINE: auto/python/native')
    path=Path(__file__).resolve().with_name('mr_core.dll' if os.name=='nt' else ('libmr_core.dylib' if sys.platform=='darwin' else 'libmr_core.so'))
    try:return _load(path)
    except (OSError,RuntimeError,AttributeError):
        if mode=='native':raise RuntimeError('原生模块缺失或不兼容')
        return None,'python'

def pulses(marks,periods,scale,centers,width,left,frac):
    rates=scale*(periods/np.median(periods))**.77
    return np.column_stack((centers,width,marks[left],marks[left+1],rates[left],rates[left+1],frac))

def grains(dll,q,rows,length):
    ptr=ct.POINTER(ct.c_double)
    y=np.empty(length,'d')
    weights=np.empty_like(y)
    x,r=[np.ascontiguousarray(a,dtype='d') for a in (q,rows)]
    if x.ndim!=1 or r.ndim!=2 or r.shape[1]!=7:raise ValueError('invalid native input')
    # Keep the same cosine implementation as the reference. One differing
    # float before FFT reverb can change the low bit of many mixed samples.
    if not np.isfinite(r).all() or np.any((r[:,1]<=0)|(r[:,1]>100000)):
        raise ValueError("invalid pulse widths")
    a=np.maximum(0,np.ceil(r[:,0]-r[:,1])).astype(np.int64)
    b=np.minimum(length-1,np.floor(r[:,0]+r[:,1])).astype(np.int64)
    sizes=np.maximum(0,b-a+1)
    if sizes.sum()>32*length+100000:raise ValueError("excessive pulse expansion")
    offsets=np.cumsum(sizes,dtype=np.int32)-sizes.astype(np.int32)
    idx=np.arange(sizes.sum())+np.repeat(a-offsets,sizes)
    off=idx-np.repeat(r[:,0],sizes)
    win=.5+.5*np.cos(np.pi*np.clip(off/np.repeat(r[:,1],sizes),-1,1))
    code=dll.mr_grains(x.ctypes.data_as(ptr),len(x),r.ctypes.data_as(ptr),len(r),
                       y.ctypes.data_as(ptr),length,weights.ctypes.data_as(ptr),win.ctypes.data_as(ptr),
                        offsets.ctypes.data_as(ct.POINTER(ct.c_int)))
    if code:raise ValueError(f'Native kernel rejected input ({code})')
    return y
