"""Windows DXGI adapter inventory, independent of display ordering."""
import ctypes as c
import os,uuid
from pathlib import Path

def adapters():
    if os.name!='nt':return []
    factory=c.c_void_p()
    def method(obj,index,*types):
        table=c.cast(obj,c.POINTER(c.POINTER(c.c_void_p))).contents
        return c.WINFUNCTYPE(c.c_long,c.c_void_p,*types)(table[index])
    iid=uuid.UUID('770aae78-f26f-4dba-a829-253c83d1b387').bytes_le
    class Description(c.Structure):
        _fields_=[('name',c.c_wchar*128),('vendor',c.c_uint),('device',c.c_uint),
                  ('subsys',c.c_uint),('revision',c.c_uint),('dedicated',c.c_size_t),
                  ('system',c.c_size_t),('shared',c.c_size_t),('luid',c.c_uint64),('flags',c.c_uint)]
    if c.WinDLL('dxgi',winmode=0x800).CreateDXGIFactory1(iid,c.byref(factory))<0:return []
    items=[]
    try:
        for i in range(32):
            obj=c.c_void_p()
            if method(factory,12,c.c_uint,c.POINTER(c.c_void_p))(factory,i,c.byref(obj))<0:break
            try:
                desc=Description()
                if method(obj,10,c.POINTER(Description))(obj,c.byref(desc))>=0 and not desc.flags&2:
                    items.append(dict(index=i,name=desc.name,vram_mib=desc.dedicated//1048576))
            finally:method(obj,2)(obj)
    finally:method(factory,2)(factory)
    return items

def provider_dir():
    return Path(os.getenv('MUSERELAY_DML') or Path(os.getenv('LOCALAPPDATA') or Path.home())/'MuseRelay/runtime/dml')

def preferred():
    available=adapters()
    index=os.getenv('MUSERELAY_DEVICE_ID')
    if index is not None:
        available=[d for d in available if str(d['index'])==index]
    return max(available,key=lambda d:d['vram_mib'],default=None)
