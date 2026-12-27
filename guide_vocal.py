"""Local Qixuan 2.7 ONNX singing guide. Times in seconds, one syllable per note."""
import json
import os
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.ndimage import gaussian_filter1d

SR, HOP = 44100, 512
CREDIT = 'AI 合成导唱：绮萱 / DiffSinger；声码器：OpenVPI PC-NSF-HiFiGAN 2025.02'


def mandarin(text):
    from pypinyin import lazy_pinyin
    import re
    result = []
    for syl in lazy_pinyin(text,strict=False):
        m = re.fullmatch('(zh|ch|sh|[bpmfdtnlgkhjqxrzcsyw]?)([a-zv]+)',syl)
        if not m:
            raise ValueError('need explicit phones for '+syl)
        c,v = m.groups()
        if v=='i' and c in ('z','c','s'):
            v='i0'
        if v=='i' and c in ('zh','ch','sh','r'):
            v='ir'
        if c in ('j','q','x','y') and v.startswith('u'):
            v='v'+v[1:]
        result.append(['zh/'+s for s in (c,v) if s])
    return result


def timeline(req):
    if not isinstance(req.get('lyrics'),str) or not req['lyrics'].strip():
        raise ValueError('lyrics required')
    notes = req['notes']
    if not notes or len(notes)>400:
        raise ValueError('expected 1-400 notes')
    phones = req.get('phones')
    if phones is None:
        phones = mandarin(req['lyrics'])
    if len(phones)!=len(notes):
        raise ValueError('syllable count must equal note count')
    rows=[]
    pos=0
    for (t,n,d),ph in zip(notes,phones):
        if not isinstance(ph,list) or not ph or not all(isinstance(p,str) for p in ph):
            raise ValueError('invalid phoneme list')
        if not (0<=t<t+d<=60 and d>=.09 and type(n)==int and 30<=n<=90):
            raise ValueError('invalid note')
        i,j = round(t*SR/HOP),round((t+d)*SR/HOP)
        if i<pos or j-i<len(ph)+2:
            raise ValueError('overlap or too short')
        if i>pos:
            rows.append((['SP'],i-pos,n))
        rows.append((ph,j-i,n))
        pos=j
    rows.append((['SP'],28,notes[-1][1]))
    return rows


def synth(rows,root,steps):
    import onnxruntime as ort
    bank=root/'bank'/'Qixuan_v2.7.0_DiffSinger_OpenUtau'
    dur,var=bank/'dsdur',bank/'dsvariance'
    opt=ort.SessionOptions()
    opt.intra_op_num_threads=4
    opt.log_severity_level=3
    def run(folder,pattern,**data):
        path,=folder.glob(pattern)
        session=ort.InferenceSession(str(path),opt,providers=['CPUExecutionProvider'])
        return session.run(None,data)
    def ints(v):
        return np.array([v],dtype=np.int64)
    def tokens(folder):
        def load(glob):
            f,=folder.glob(glob)
            return json.loads(f.read_text(encoding='utf-8-sig'))
        table,langs=load('*.phonemes.json'),load('*.languages.json')
        ph=[k for ps,_,_ in rows for k in ps]
        unknown=set(ph)-table.keys()
        if unknown:
            raise ValueError('missing phones '+str(unknown))
        return dict(tokens=ints([table[k] for k in ph]),
                    languages=ints([langs[k.split('/')[0]] if '/' in k else 0 for k in ph]))
    enc,mask=run(dur,'*.linguistic.onnx',**tokens(dur),
                 word_div=ints([len(p) for p,_,_ in rows]),word_dur=ints([d for _,d,_ in rows]))
    pred,=run(dur,'*.dur.onnx',encoder_out=enc,x_masks=mask,
              ph_midi=ints([n for p,_,n in rows for _ in p]))
    lengths=[]
    curve=[]
    for ph,d,n in rows:
        seq=pred.ravel()[len(lengths):len(lengths)+len(ph)].clip(.01)
        bounds=np.rint(np.cumsum(seq)/seq.sum()*(d-len(ph))).astype(int)
        times = np.diff(np.r_[0,bounds])+1
        if len(ph)==2:
            limit=min(12,round(d*.36))
            times[0]=min(times[0],limit)
            times[1]=d-times[0]
        lengths.extend(times)
        t=np.arange(d)*HOP/SR
        pitch=n+.13*np.sin(2*np.pi*5.4*t)*np.clip((t-.19)*5,0,1)
        if ph!=['SP']:
            pitch-=.28*np.exp(-t/.045)
        curve.extend(pitch)
    pitch=gaussian_filter1d(np.array([curve],'f'),2.2,axis=1)
    f0=(440*2**((pitch-69)/12)).astype('f')
    lens=ints(lengths)
    enc,_=run(var,'*.linguistic.onnx',**tokens(var),ph_dur=lens)
    zero=np.zeros_like(f0)
    breath,voice=run(var,'*.variance.onnx',encoder_out=enc,ph_dur=lens,pitch=pitch,
                     breathiness=zero,voicing=zero,retake=np.ones((*pitch.shape,2),bool),
                     steps=np.array(10,np.int64))
    mel,=run(bank,'*.onnx',**tokens(bank),durations=lens,f0=f0,breathiness=breath,
             voicing=voice,gender=zero,velocity=zero+1,depth=np.array(.6,'f'),steps=np.array(steps,np.int64))
    wave,=run(root/'vocoder','*.onnx',f0=f0,mel=mel)
    return wave.ravel(),list(map(int,lengths))


def measure(path, notes):
    import parselmouth
    rate, data = wavfile.read(path)
    x = data.astype(float)
    if data.dtype.kind=='i':
        x /= 2**(data.dtype.itemsize*8-1)
    if x.ndim==2:
        x=x.mean(1)
    pitch = parselmouth.Sound(x,rate).to_pitch(.01,85,pitch_ceiling=950)
    freq = pitch.selected_array['frequency']
    deviations=[]
    for t,n,d in notes:
        voiced=freq[(pitch.xs()>=t+d*.39)&(pitch.xs()<t+d*.9)&(freq>0)]
        deviations.append(round(float(1200*np.log2(np.median(voiced)/440)+100*(69-n)),1)
                          if len(voiced)>=2 else None)
    abs_err=[abs(i) for i in deviations if i is not None]
    return dict(seconds=len(x)/rate,sample_rate=rate,peak=float(np.max(abs(x))),
                rms_dbfs=float(10*np.log10(np.mean(x*x)+1e-14)),
                note_cents=deviations,tracked=len(abs_err),within_50=sum(i<=50 for i in abs_err),
                median_abs_cents=float(np.median(abs_err)) if abs_err else None)


def clean_preroll(path, first):
    # Keep a 90 ms breathing margin before the first scored phone.
    rate,data=wavfile.read(path)
    x=data.astype(float)
    if data.dtype.kind=='i':
        x/=2**(data.dtype.itemsize*8-1)
    end=min(len(x),max(0,round((first-.09)*rate)))
    start=max(0,end-round(.12*rate))
    x[:start]=0
    if end>start:
        x[start:end]*=np.linspace(0,1,end-start).reshape((-1,)+(1,)*(x.ndim-1))
    dest=path.parent.parent/'voice.wav'
    wavfile.write(dest,rate,x.astype('f'))
    return dest


def bind(score, guide, path, start, gain):
    import copy
    result=copy.deepcopy(score)
    notes=guide['notes']
    result['tracks']['vocals']=[[round(t+start,6),n,d,80] for t,n,d in notes]
    result['phrases']=[dict(clip=str(path),time=start,text=guide['lyrics'],gain=gain,
                            credit=guide['credit'])]
    return result


def execute(req,out):
    rows=timeline(req)
    steps=req.get('steps',24)
    if type(steps)!=int or not 1<=steps<=100:
        raise ValueError('invalid steps')
    if req.get('score') and 'start' not in req:
        raise ValueError('score requires clip start')
    root=Path(os.getenv('MUSERELAY_DIFFSINGER') or Path(os.getenv('LOCALAPPDATA',Path.home()))/'MuseRelay/backends/diffsinger')
    folder=Path(out).resolve()
    folder.mkdir(parents=True)
    wave,durs=synth(rows,root,steps)
    if not np.isfinite(wave).all() or np.mean(wave**2)<1e-9:
        raise ValueError('invalid guide')
    wave*=.85/max(abs(wave))
    src=folder/'guide.wav'
    wavfile.write(src,SR,(wave*32767).astype('int16'))
    report=dict(credit=CREDIT,seconds=len(wave)/SR,notes=req['notes'],lyrics=req['lyrics'],
                phones=[k for p,_,_ in rows for k in p],durations=durs,steps=steps)
    (folder/'guide.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    if req.get('target'):
        import vocal_clone
        vocal_clone.execute(dict(source=str(src),target=req['target'],auto_f0_adjust=False,
                                 offline=True,diffusion_steps=req.get('vc_steps',25)),folder/'converted')
    qc={'guide':measure(src,req['notes'])}
    final=src
    if req.get('target'):
        final=folder/'converted/cloned.wav'
        final=clean_preroll(final,req['notes'][0][0])
        qc['converted']=measure(final,req['notes'])
    (folder/'pitch.json').write_text(json.dumps(qc,indent=2),encoding='utf8')
    if req.get('score'):
        score=json.loads(Path(req['score']).read_text(encoding='utf-8-sig'))
        updated=bind(score,report,final,req['start'],req.get('gain',1.))
        (folder/'candidate.json').write_text(json.dumps(updated,ensure_ascii=False,indent=2),encoding='utf8')
    return dict(credit=CREDIT,seconds=report['seconds'],status='needs_listening')
