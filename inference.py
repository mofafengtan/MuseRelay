"""Optional CPU inference. No imports from this module on normal renders."""
import os,json
from pathlib import Path
import numpy as np
from scipy import signal
from voice import SR

def root():
    default=Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local/share')/'MuseRelay/models/v07'
    return Path(os.getenv('MUSERELAY_MODELS') or default)

def session(path):
    if not path.is_file():raise FileNotFoundError('缺少本地模型 '+str(path))
    import onnxruntime as ort
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=min(os.cpu_count() or 1,4)
    opt.log_severity_level=3
    opt.enable_cpu_mem_arena=False
    return ort.InferenceSession(str(path),opt,providers=['CPUExecutionProvider'])

def separate(x,model=None):
    if model is None:model=session(root()/'Kim_Vocal_2.onnx')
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
    for start in range(-stride,len(x),stride):
        left=max(0,start-edge);right=min(len(x),start-edge+length)
        chunk=np.zeros((2,length),dtype='f')
        offset=left-start+edge
        chunk[:,offset:offset+right-left]=x[left:right].T
        spec=signal.stft(chunk,fs=SR,window=window,nperseg=size,noverlap=size-hop,
                         boundary='even',padded=False)[2]*window.sum()
        ins=np.stack([spec.real,spec.imag],axis=1).reshape(1,4,-1,256)[:,:,:3072].copy()
        ins[:,:,:3]=0
        pred=model.run(None,{'input':ins})[0].reshape(2,2,3072,256)
        spec.fill(0)
        spec[:,:3072]=(pred[:,0]+1j*pred[:,1])/window.sum()
        y=signal.istft(spec,fs=SR,window=window,nperseg=size,noverlap=size-hop)[1].T
        a=max(0,start);b=min(len(x),start+width)
        i=a-start;j=b-start
        voice[a:b]+=y[edge+i:edge+j]*weight[i:j,None]
        norm[a:b]+=weight[i:j]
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
