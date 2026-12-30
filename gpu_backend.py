"""GPU runs out of process. Its ORT build cannot replace the CPU module."""
from pathlib import Path
import json,sys,subprocess,tempfile,os
import numpy as np
from scipy.io import wavfile
from devices import preferred,provider_dir

ROFORMER_VOCAL='model_bs_roformer_ep_317_sdr_12.9755.ckpt'
ROFORMER_INST='melband_roformer_inst_v2.ckpt'

def _torch_python():
    env=os.getenv('MUSERELAY_TORCH_PYTHON')
    if env:return Path(env)
    base=Path(os.getenv('MUSERELAY_ENSEMBLE') or Path(os.getenv('LOCALAPPDATA',Path.home()))/'MuseRelay/models/ensemble')
    txt=base/'python.txt'
    if txt.exists():return Path(txt.read_text(encoding='utf-8-sig').strip())
    return None

def _roformer_paths():
    base=Path(os.getenv('LOCALAPPDATA',Path.home()))/'MuseRelay'
    deps=Path(os.getenv('MUSERELAY_ROFORMER_DEPS') or base/'roformer-deps')
    models=Path(os.getenv('MUSERELAY_ROFORMER_MODELS') or base/'models/audio-separator')
    return deps,models

def _ensure_ffmpeg_on_path():
    candidates=[]
    env_dir=os.getenv('MUSERELAY_FFMPEG_DIR')
    if env_dir:candidates.append(Path(env_dir))
    try:
        import imageio_ffmpeg
        exe=Path(imageio_ffmpeg.get_ffmpeg_exe())
        if exe.is_file():candidates.append(exe.parent)
    except Exception:
        pass
    for d in candidates:
        if d.is_dir() and str(d) not in os.environ.get('PATH',''):
            os.environ['PATH']=str(d)+os.pathsep+os.environ.get('PATH','')

def _split_roformer(x,mode):
    py=_torch_python()
    deps,models=_roformer_paths()
    if not py or not py.exists():raise RuntimeError('未找到 CUDA Torch Python (MUSERELAY_TORCH_PYTHON / ensemble/python.txt)')
    if not (deps/'audio_separator').is_dir():raise RuntimeError('未找到 roformer-deps 运行库')
    if not (models/ROFORMER_VOCAL).exists():raise RuntimeError('未缓存 '+ROFORMER_VOCAL)
    if mode=='roformer-inst' and not (models/ROFORMER_INST).exists():raise RuntimeError('未缓存 '+ROFORMER_INST)
    with tempfile.TemporaryDirectory(prefix='mr-roformer-') as tmp:
        folder=Path(tmp)
        wavfile.write(folder/'input.wav',44100,np.clip(x,-1.,1.).astype(np.float32))
        child=subprocess.run([str(py),str(Path(__file__).resolve()),'--roformer',tmp,mode],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            timeout=max(180,len(x)/44100*8))
        if child.returncode:raise RuntimeError('Roformer CUDA 进程失败 '+child.stderr.decode('utf8','replace')[-400:])
        v=np.load(folder/'voice.npy',allow_pickle=False)
        b=np.load(folder/'backing.npy',allow_pickle=False)
        if v.shape!=x.shape or b.shape!=x.shape or not np.isfinite(v).all() or not np.isfinite(b).all():
            raise ValueError('Roformer 输出形状或数值无效')
        if float(np.sqrt(np.mean(v**2)))<1e-5 and float(np.sqrt(np.mean(x**2)))>1e-3:
            raise ValueError('Roformer 人声输出近似归零（请确认 rotary-embedding-torch==0.6.5）')
        stats=json.loads((folder/'stats.json').read_text(encoding='utf8'))
        return v,b,stats

def split(x,backend='auto',separator='kim'):
    from inference import separate
    if backend not in ('auto','cpu','gpu'):raise ValueError('device 应为 auto、cpu 或 gpu')
    if separator not in ('kim','roformer','roformer-inst','auto'):
        raise ValueError('separator 应为 kim、roformer、roformer-inst 或 auto')
    reason=None
    if backend!='cpu' and separator in ('roformer','roformer-inst','auto'):
        if separator=='auto':
            _,models=_roformer_paths()
            rmode='roformer-inst' if (models/ROFORMER_INST).exists() else 'roformer'
        else:
            rmode=separator
        try:
            return _split_roformer(x,rmode)
        except (OSError,RuntimeError,subprocess.TimeoutExpired,ValueError) as e:
            if backend=='gpu' and separator!='auto':raise
            reason='roformer: '+str(e)
    if backend!='cpu':
        try:
            device=preferred()
            if not device or not (provider_dir()/'onnxruntime').is_dir():
                raise RuntimeError('没有可用的 DirectML 适配器或隔离运行库')
            with tempfile.TemporaryDirectory(prefix='mr-dml-') as tmp:
                folder=Path(tmp)
                np.save(folder/'input.npy',x,allow_pickle=False)
                child=subprocess.run([sys.executable,str(Path(__file__).resolve()),tmp,str(device['index'])],
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=max(90,len(x)/44100*15))
                if child.returncode:raise RuntimeError('DirectML 进程失败 '+child.stderr.decode('utf8','replace')[-300:])
                v=np.load(folder/'voice.npy',allow_pickle=False)
                if v.shape!=x.shape or not np.isfinite(v).all():raise ValueError('GPU 输出无效')
                stats=json.loads((folder/'stats.json').read_text())
                if reason:stats['roformer_fallback']=reason
                return v,x-v,dict(device=device,**stats)
        except (OSError,RuntimeError,subprocess.TimeoutExpired,ValueError) as e:
            if backend=='gpu':raise
            reason=(reason+'; ' if reason else '')+str(e)
    v,b=separate(x)
    return v,b,dict(provider='CPUExecutionProvider',fallback=reason)

def run(folder,index):
    sys.path.insert(0,str(provider_dir().resolve()))
    import onnxruntime as ort
    from inference import root,_separate
    if 'DmlExecutionProvider' not in ort.get_available_providers():raise RuntimeError('DML unavailable')
    opt=ort.SessionOptions()
    opt.enable_mem_pattern=False
    opt.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
    opt.intra_op_num_threads=3
    # Every Kim window is padded to a fixed single-item input. DirectML can
    # compile a fused graph and the executor still serializes all Run calls.
    opt.add_free_dimension_override_by_name('batch_size',1)
    opt.enable_profiling=True
    opt.profile_file_prefix=str(folder/'profile')
    opt.log_severity_level=3
    model=ort.InferenceSession(str(root()/'Kim_Vocal_2.onnx'),opt,
          providers=[('DmlExecutionProvider',{'device_id':int(index)}),'CPUExecutionProvider'])
    model.disable_fallback()
    if model.get_providers()[0]!='DmlExecutionProvider':raise RuntimeError('DML initialization failed')
    x=np.load(folder/'input.npy',allow_pickle=False)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=1) as pool:
        voice,_=_separate(x,model,pool)
    profile=Path(model.end_profiling())
    from collections import Counter
    counts=Counter(e['args']['provider'] for e in json.loads(profile.read_text('utf8'))
                   if e.get('cat')=='Node' and e.get('args',{}).get('provider'))
    if not counts['DmlExecutionProvider']:raise RuntimeError('no DML nodes')
    np.save(folder/'voice.npy',voice,allow_pickle=False)
    (folder/'stats.json').write_text(json.dumps(dict(provider='DmlExecutionProvider',runtime=ort.__version__,nodes=counts)))

def run_roformer(folder,mode):
    deps,models=_roformer_paths()
    sys.path.append(str(deps.resolve()))
    import torch
    if not torch.cuda.is_available():raise RuntimeError('CUDA unavailable in torch')
    from audio_separator.separator import Separator
    _ensure_ffmpeg_on_path()
    out=folder/'out'
    out.mkdir(exist_ok=True)
    def _load_wav(path,n):
        _,d=wavfile.read(path)
        if d.dtype==np.int16:a=d.astype(np.float32)/32768.0
        elif d.dtype==np.int32:a=d.astype(np.float32)/2147483648.0
        else:a=d.astype(np.float32)
        if a.ndim==1:a=np.stack([a,a],axis=1)
        if len(a)<n:a=np.pad(a,((0,n-len(a)),(0,0)))
        return a[:n]
    _,raw=wavfile.read(folder/'input.wav')
    n=len(raw)
    sep=Separator(model_file_dir=str(models),output_dir=str(out),output_format='WAV',
        use_autocast=False,
        mdxc_params={'segment_size':256,'override_model_segment_size':False,'batch_size':4,'overlap':4,'pitch_shift':0})
    sep.load_model(model_filename=ROFORMER_VOCAL)
    files=sep.separate(str(folder/'input.wav'))
    v_path=b_path=None
    for f in files:
        p=out/f if not Path(f).is_absolute() else Path(f)
        if '(Vocals)' in p.name:v_path=p
        elif '(Instrumental)' in p.name:b_path=p
    if not v_path or not b_path:raise RuntimeError('Roformer 未产出完整人声/伴奏')
    used=[ROFORMER_VOCAL]
    if mode=='roformer-inst':
        sep2=Separator(model_file_dir=str(models),output_dir=str(out),output_format='WAV',
            output_single_stem='Instrumental',use_autocast=False,
            mdxc_params={'segment_size':256,'override_model_segment_size':False,'batch_size':4,'overlap':4,'pitch_shift':0})
        sep2.load_model(model_filename=ROFORMER_INST)
        f2=sep2.separate(str(folder/'input.wav'))
        b_path=out/f2[0] if not Path(f2[0]).is_absolute() else Path(f2[0])
        used.append(ROFORMER_INST)
    np.save(folder/'voice.npy',_load_wav(v_path,n),allow_pickle=False)
    np.save(folder/'backing.npy',_load_wav(b_path,n),allow_pickle=False)
    (folder/'stats.json').write_text(json.dumps(dict(
        provider='CUDA',device=dict(name=torch.cuda.get_device_name(0)),
        runtime=torch.__version__,models=used,mode=mode)),encoding='utf8')

if __name__=='__main__':
    if len(sys.argv)>=4 and sys.argv[1]=='--roformer':run_roformer(Path(sys.argv[2]),sys.argv[3])
    else:run(Path(sys.argv[1]),sys.argv[2])
