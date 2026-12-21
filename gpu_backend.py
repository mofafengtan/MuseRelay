"""GPU runs out of process. Its ORT build cannot replace the CPU module."""
from pathlib import Path
import json,sys,subprocess,tempfile,os
import numpy as np
from devices import preferred,provider_dir

def split(x,backend='auto'):
    from inference import separate
    if backend not in ('auto','cpu','gpu'):raise ValueError('device 应为 auto、cpu 或 gpu')
    reason=None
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
                return v,x-v,dict(device=device,**stats)
        except (OSError,RuntimeError,subprocess.TimeoutExpired,ValueError) as e:
            if backend=='gpu':raise
            reason=str(e)
    v,b=separate(x)
    return v,b,dict(provider='CPUExecutionProvider',fallback=reason)

def run(folder,index):
    sys.path.insert(0,str(provider_dir().resolve()))
    import onnxruntime as ort
    from inference import root,separate
    if 'DmlExecutionProvider' not in ort.get_available_providers():raise RuntimeError('DML unavailable')
    opt=ort.SessionOptions()
    opt.enable_mem_pattern=False
    opt.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
    opt.intra_op_num_threads=3
    opt.enable_profiling=True
    opt.profile_file_prefix=str(folder/'profile')
    opt.log_severity_level=3
    model=ort.InferenceSession(str(root()/'Kim_Vocal_2.onnx'),opt,
          providers=[('DmlExecutionProvider',{'device_id':int(index)}),'CPUExecutionProvider'])
    model.disable_fallback()
    if model.get_providers()[0]!='DmlExecutionProvider':raise RuntimeError('DML initialization failed')
    x=np.load(folder/'input.npy',allow_pickle=False)
    voice,_=separate(x,model)
    profile=Path(model.end_profiling())
    from collections import Counter
    counts=Counter(e['args']['provider'] for e in json.loads(profile.read_text('utf8'))
                   if e.get('cat')=='Node' and e.get('args',{}).get('provider'))
    if not counts['DmlExecutionProvider']:raise RuntimeError('no DML nodes')
    np.save(folder/'voice.npy',voice,allow_pickle=False)
    (folder/'stats.json').write_text(json.dumps(dict(provider='DmlExecutionProvider',runtime=ort.__version__,nodes=counts)))

if __name__=='__main__':run(Path(sys.argv[1]),sys.argv[2])
