"""Audio measurements, loaded on demand."""
import numpy as np
from scipy import signal
from voice import SR

def inspect_audio(x):
    if not np.isfinite(x).all() or not len(x):
        raise ValueError('无有效音频')
    if x.ndim==2 and x.shape[1]==2 and x.dtype in (np.float32,np.float64):
        mono=(x[:,0]+x[:,1])*.5
    else:
        mono=x.mean(axis=1) if x.ndim==2 else x
    def level(y):
        return round(float(20*np.log10(max(1e-10,float(y)))),2)
    hop=SR//10
    r=np.sqrt(np.add.reduceat(mono.astype(float)**2,np.arange(0,len(x),hop))/np.minimum(hop,len(x)-np.arange(0,len(x),hop)))
    # Each 4096-sample Hann window belongs to one group. Adjacent groups
    # share the 2048 samples required by Welch's default 50% overlap.
    if len(mono)<4096:
        f,p=signal.welch(mono,fs=SR,nperseg=len(mono))
    else:
        windows=len(mono)//2048-1
        total=np.zeros(2049,dtype=np.float64)
        for first in range(0,windows,96):
            n=min(96,windows-first)
            f,p=signal.welch(mono[first*2048:(first+n+1)*2048],fs=SR,nperseg=4096)
            total+=p.astype(float)*n
        p=total/windows
    top=np.flatnonzero(r>max(.00001,r.max()*.04))
    tempo=None
    if len(x)>=SR*5 and len(top):
        # Estimate inter-onset periodicity, not meter or the downbeat.
        power=mono[:SR*60].astype(float)**2
        e=np.sqrt(np.add.reduceat(power,np.arange(0,len(power),441))/441)
        v=np.maximum(0,np.diff(e))
        ac=signal.correlate(v-v.mean(),v-v.mean(),mode='full')[len(v)-1:]
        if ac[0]>0:
            lag=int(np.argmax(ac[31:101]))+31
            tempo=round(6000/lag,1) if ac[lag]>.1*ac[0] else None
    return dict(seconds=round(len(x)/SR,5),peak_dbfs=level(abs(x).max()),
                rms_dbfs=level(np.sqrt(np.mean(x.astype(float)**2))),
                full_scale_samples=int(np.count_nonzero(abs(x)>=1)),
                first_active_block_s=float(top[0]/10) if len(top) else None,
                centroid_hz=round(float(np.dot(f,p)/max(1e-18,p.sum())),2),
                pulse_bpm_estimate=tempo,peak_window_s=round(float(np.argmax(r)/10),1))
