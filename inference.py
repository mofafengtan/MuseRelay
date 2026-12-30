"""Optional CPU inference. No imports from this module on normal renders."""
import os,json
from pathlib import Path
import numpy as np
from scipy import signal
from voice import SR

def root():
    default=Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local/share')/'MuseRelay/models/v07'
    return Path(os.getenv('MUSERELAY_MODELS') or default)

def _fast_cores(data, allowed):
    """One available logical CPU per performance core on hybrid group 0."""
    import struct
    pos=0
    cores={}
    levels=set()
    while pos<len(data):
        if len(data)-pos<8:return ()
        size,kind=struct.unpack_from('<II',data,pos)
        if size<8 or pos+size>len(data):return ()
        if kind==0 and size>=20:
            group,idx,core,_,_,level,flags=struct.unpack_from('<H6B',data,pos+12)
            if group:return ()
            levels.add(level)
            # Parked is transient. Prefer an awake sibling, but do not
            # permanently drop a whole performance core on an idle launch.
            if allowed & (1<<idx) and not flags & 2:
                key=(level,core)
                candidate=(flags & 1,idx)
                if key not in cores or candidate<cores[key]:
                    cores[key]=candidate
        pos+=size
    if len(levels)<2:return ()
    top=max(levels)
    return tuple(idx for parked,idx in sorted(
        choice for (level,_),choice in cores.items() if level==top))

def _performance_cpus():
    if os.name!='nt':return ()
    import ctypes as ct
    try:
        kernel=ct.WinDLL('kernel32')
        query=kernel.GetSystemCpuSetInformation
        n=ct.c_uint()
        query(None,0,ct.byref(n),None,0)
        if not 0<n.value<=1048576:return ()
        buf=ct.create_string_buffer(n.value)
        if not query(buf,n,ct.byref(n),None,0):return ()
        mask,system=ct.c_size_t(),ct.c_size_t()
        if not kernel.GetProcessAffinityMask(ct.c_void_p(-1),ct.byref(mask),ct.byref(system)):return ()
        return _fast_cores(buf.raw[:n.value],mask.value)
    except (AttributeError,OSError):
        return ()

def _legacy():
    return os.getenv('MUSERELAY_CPU_PROFILE')=='legacy'

def _compact_kim():
    # The compact layout cuts peak memory but isn't consistently faster.
    return os.getenv('MUSERELAY_CPU_PROFILE')=='compact'

def parallel_analysis(frames):
    available=getattr(os,'process_cpu_count',os.cpu_count)() or 1
    return not _legacy() and frames>=20*SR and available>=8

def session(path,*,cpus=()):
    if not path.is_file():raise FileNotFoundError('缺少本地模型 '+str(path))
    import onnxruntime as ort
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=min(os.cpu_count() or 1,4)
    opt.log_severity_level=3
    opt.enable_cpu_mem_arena=not _legacy()
    if opt.enable_cpu_mem_arena:
        # Avoid a second large allocation plan after Kim's first window.
        opt.enable_mem_pattern=False
        if _compact_kim() and path.name in ('Kim_Vocal_2.onnx','Kim_Vocal_2.cpu-v1.onnx'):
            # Let the CPU arena recycle freed buffers by size rather than
            # binding later nodes to large activation slots at graph setup.
            opt.enable_mem_reuse=False
            opt.add_free_dimension_override_by_name('batch_size',1)
        if cpus:
            opt.intra_op_num_threads=len(cpus)
            # ORT worker IDs are one-based. The caller runs on cpus[0].
            opt.add_session_config_entry('session.intra_op_thread_affinities',
                                         ';'.join(str(i+1) for i in cpus[1:]))
    return ort.InferenceSession(str(path),opt,providers=['CPUExecutionProvider'])

def separate(x,model=None):
    if model is None:
        cpus=() if _legacy() else _performance_cpus()[:6]
        if len(cpus)<4:cpus=()
        path=root()/'Kim_Vocal_2.onnx'
        if _compact_kim():
            from setup_models import kim_cpu_model
            path=kim_cpu_model(path)
        model=session(path,cpus=cpus)
        if cpus:
            # Only this temporary thread is pinned. Never change host affinity.
            import ctypes as ct
            from concurrent.futures import ThreadPoolExecutor
            def pin_caller():
                pin=ct.WinDLL('kernel32').SetThreadAffinityMask
                pin.argtypes=[ct.c_void_p,ct.c_size_t]
                pin.restype=ct.c_size_t
                pin(ct.c_void_p(-2),1<<cpus[0])
            with ThreadPoolExecutor(max_workers=1,initializer=pin_caller) as pool:
                return _separate(x,model,pool)
    return _separate(x,model)

def _separate(x,model,pool=None):
    size=7680
    hop=1024
    length=255*hop
    edge=8192
    width=length-2*edge
    stride=width//2
    window=signal.windows.hann(size,sym=False).astype('f')
    weight=np.maximum(.0001,signal.windows.hann(width)).astype('f')
    voice=np.zeros_like(x)
    norm=np.zeros(len(x),dtype='f')
    def prepare(start):
        left=max(0,start-edge);right=min(len(x),start-edge+length)
        chunk=np.zeros((2,length),dtype='f')
        offset=left-start+edge
        chunk[:,offset:offset+right-left]=x[left:right].T
        spec=signal.stft(chunk,fs=SR,window=window,nperseg=size,noverlap=size-hop,
                         boundary='even',padded=False)[2]*window.sum()
        ins=np.empty((1,4,3072,256),dtype='f')
        ins[:,0::2]=spec[:,:3072].real
        ins[:,1::2]=spec[:,:3072].imag
        ins[:,:,:3]=0
        return spec,ins

    def finish(start,spec,output):
        pred=output[0].reshape(2,2,3072,256)
        spec.fill(0)
        spec[:,:3072]=(pred[:,0]+1j*pred[:,1])/window.sum()
        y=signal.istft(spec,fs=SR,window=window,nperseg=size,noverlap=size-hop)[1].T
        a=max(0,start);b=min(len(x),start+width)
        i=a-start;j=b-start
        voice[a:b]+=y[edge+i:edge+j]*weight[i:j,None]
        norm[a:b]+=weight[i:j]
    starts=range(-stride,len(x),stride)
    if pool is None:
        for start in starts:
            spec,ins=prepare(start)
            finish(start,spec,model.run(None,{'input':ins}))
    else:
        # One inference at a time. Overlap it with the previous inverse FFT
        # and the next forward FFT, keeping overlap-add in exact time order.
        it=iter(starts)
        pos=next(it)
        buf,ins=prepare(pos)
        pending=pool.submit(model.run,None,{'input':ins})
        for start in it:
            spec,ins=prepare(start)
            result=pending.result()
            pending=pool.submit(model.run,None,{'input':ins})
            finish(pos,buf,result)
            del result
            pos,buf=start,spec
        finish(pos,buf,pending.result())
    voice*=1.009/norm[:,None]
    if not np.isfinite(voice).all():raise ValueError('分离结果无效')
    return voice,x-voice

def game(x,language='zh'):
    config=root()/'paths.json'
    path=Path(json.loads(config.read_text('utf-8-sig'))['game']) if config.exists() else root()/'game'
    cfg=json.loads((path/'config.json').read_text('utf-8-sig'))
    if cfg['samplerate']!=SR or cfg['timestep']!=.01:raise ValueError('GAME 格式不兼容')
    enc,seg,dur,est=[session(path/(k+'.onnx')) for k in ('encoder','segmenter','bd2dur','estimator')]
    notes=[]
    for start in range(0,len(x),20*SR):
        left=max(start-SR,0)
        wav=x[left:start+21*SR]
        if not np.any(wav):continue
        xs,xe,mask=enc.run(None,dict(waveform=wav[None].astype('f'),duration=np.array([len(wav)/SR],'f')))
        known=np.zeros_like(mask)
        boundaries=known
        for t in np.arange(4)/4:
            boundaries=seg.run(None,dict(x_seg=xs,language=np.array([cfg['languages'][language]],'int64'),
                known_boundaries=known,prev_boundaries=boundaries,t=np.array([t],'f'),maskT=mask,
                threshold=np.array(.5,'f'),radius=np.array(2,'int64')))[0]
        durations,nmask=dur.run(None,dict(boundaries=boundaries,maskT=mask))
        present,pitch=est.run(None,dict(x_est=xe,boundaries=boundaries,maskT=mask,maskN=nmask,
                                        threshold=np.array(.5,'f')))
        pos=left/SR
        for length,active,midi in zip(durations[0],present[0],pitch[0]):
            end=min(len(x)/SR,pos+float(length))
            if active and start/SR<=pos<start/SR+20 and end-pos>=.035 and 1<=midi<=127:
                if notes and notes[-1][0]+notes[-1][2]>pos:
                    if pos-notes[-1][0]<.035:
                        pos=end
                        continue
                    notes[-1][2]=round(pos-notes[-1][0],6)
                notes.append([round(pos,6),round(float(midi)),round(end-pos,6),1])
            pos=end
    return notes
