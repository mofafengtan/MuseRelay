"""On-demand import from a mix, solo performance or speech recording."""
from pathlib import Path
import tempfile
import numpy as np
from scipy.io import wavfile
from voice import SR,decode
from singing import tokens,transcribe
from project import dump
from audio_io import make_midi

def distribute(lead,words,anchors):
    """Monotone minimum-cost assignment with protected phrase breaks."""
    notes=[list(x) for x in lead]
    if not words:return notes,['']*len(notes)
    while len(notes)<len(words):
        i=max(range(len(notes)),key=lambda j:notes[j][2])
        t,n,d,v=notes[i]
        if d<.14:raise ValueError('字数超过可用音符，无法保留全部歌词')
        notes[i:i+1]=[[t,n,d/2,v],[t+d/2,n,d/2,v]]
    m,n=len(words),len(notes)
    if m*n>12000000:raise ValueError('请按段分配歌词')
    onset=np.array([r[0] for r in notes])
    # Require a new syllable after a substantial rest when feasible.
    starts=np.r_[False,np.diff(onset)-np.array([r[2] for r in notes[:-1]])>.12]
    protect=starts.sum()<m
    prev=np.full(n,np.inf)
    prev[0]=0
    trace=np.zeros((m,n),np.int32)
    for i in range(1,m):
        cost=np.abs(np.arange(n)-i*n/m)*.10
        if anchors and not anchors[i]['weak']:
            cost=cost*.2+np.minimum(2.,np.abs(onset-anchors[i]['start']))
        cost[starts]-=.2
        limits=np.maximum.accumulate(np.where(starts,np.arange(n),0))
        cur=np.full(n,np.inf)
        best=np.inf
        for j in range(i,n-m+i+1):
            if protect and j>i and limits[j-1]!=limits[j-2]:best=np.inf
            if prev[j-1]<best or j==i:
                best=prev[j-1];idx=j-1
            cur[j]=best+cost[j]
            trace[i,j]=idx
        prev=cur
    if protect and starts.any():prev[:np.flatnonzero(starts)[-1]]=np.inf
    if not np.isfinite(prev).any():raise ValueError('无法在停顿处合理分句')
    j=int(prev.argmin())
    result=['']*n
    for i in reversed(range(m)):
        result[j]=words[i];j=int(trace[i,j])
    return notes,result

def evidence(x,notes):
    import parselmouth as pm
    pitch=pm.Sound(x,SR).to_pitch(.01,75,pitch_ceiling=1100)
    f=pitch.selected_array['frequency']
    t=pitch.xs()
    ref=np.where(f>0,69+12*np.log2(np.maximum(1,f)/440),-100)
    pred=np.full(len(t),-200.)
    for s,n,d,_ in notes:
        i,j=np.searchsorted(t,[s,s+d])
        pred[i:j]=n
    return round(float(2*np.count_nonzero(abs(pred-ref)<.75)/max(1,(f>0).sum()+(pred>0).sum())),4)

def extract(req,out):
    out=Path(out).resolve()
    if out.exists():raise FileExistsError(out)
    out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder=Path(tmp)/'result'
        folder.mkdir()
        result=process(req,folder)
        folder.rename(out)
    return result

def process(r,folder):
    from inference import game,parallel_analysis
    mode=r.get('mode','mix')
    if mode not in ('mix','solo','speech'):raise ValueError('mode: mix / solo / speech')
    audio=Path(r['audio']).resolve(strict=True)
    x=decode(audio,2)
    if not .1<=len(x)/SR<=600 or not np.isfinite(x).all():raise ValueError('输入需要 0.1–600 秒有效音频')
    flags=[]
    report=dict(mode=mode,seconds=len(x)/SR,flags=flags)
    if mode=='mix':
        from gpu_backend import split
        vocal,bg,report['separation']=split(x,r.get('device','auto'),r.get('separator','kim'))
        report['sum_error']=float(abs(vocal+bg-x).max())
        wavfile.write(folder/'backing.wav',SR,bg)
        wavfile.write(folder/'vocals.wav',SR,vocal)
        audio=folder/'vocals.wav'
        del x,bg
    else:vocal=x
    mono=vocal.mean(axis=1)
    words=tokens(r.get('lyrics',''))
    anchors=[]
    melody_job=None
    if r.get('recognize',True):
        from alignment import emissions,decode_ctc,align
        if (mode!='speech' and r.get('melody','auto') in ('auto','game')
                and parallel_analysis(len(mono))):
            # Independent sessions read the same immutable mono track.
            # Retrieve the result below so auto still tolerates a missing GAME.
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as pool:
                melody_job=pool.submit(game,mono,r.get('language','zh'))
                logp=emissions(mono)
        else:
            logp=emissions(mono)
        text=decode_ctc(logp)
        report['recognized']=text
        if not words and text and '�' not in text:words=tokens(text)
        if not text:flags.append('asr_empty')
        if '�' in text:flags.append('asr_partial')
        if words:
            try:anchors=align(logp,words)
            except ValueError as e:flags.append(str(e))
        elif not text or '�' in text:flags.append('needs_lyrics')
        dump(folder/'alignment.json',dict(recognized=text,target=words,anchors=anchors))
        if anchors and any(a['weak'] for a in anchors):flags.append('weak_ctc')
    weak=sum(a['weak'] for a in anchors)
    if mode!='speech' and r.get('melody','auto')!='off':
        method=r.get('melody','auto')
        if method not in ('auto','game','praat'):raise ValueError('melody: auto / game / praat')
        candidates={}
        if method!='game':
            try:candidates['praat']=transcribe(audio)
            except ValueError:
                if method=='praat':raise
        if method!='praat':
            try:
                notes=melody_job.result() if melody_job else game(mono,r.get('language','zh'))
                if notes:candidates['game']=notes
            except (ImportError,FileNotFoundError):
                if method=='game':raise
                flags.append('game_unavailable')
        if not candidates:raise ValueError('没有可靠旋律')
        scores={k:evidence(mono,v) for k,v in candidates.items()}
        chosen=max(scores,key=scores.get)
        lead=candidates[chosen]
        dump(folder/'candidates.json',candidates)
        if anchors and sum(a['weak'] for a in anchors)>len(anchors)/2:
            anchors=[]
            flags.append('rhythm_fallback')
        if len(words)>len(lead):flags.append('split_notes')
        if words and len(words)<1+sum(b[0]-a[0]-a[2]>.12 for a,b in zip(lead,lead[1:])):
            flags.append('sparse_lyrics')
        try:
            notes,labels=distribute(lead,words,anchors)
        except ValueError as exc:
            flags.append(str(exc))
            notes,labels=lead,['']*len(lead)
        report['assigned']=sum(bool(w) for w in labels)
        if words and not anchors and 'rhythm_fallback' not in flags:flags.append('rhythm_fallback')
        ev=[dict(s=t,note=n,ms=round(d*1000),lyric=w,key=w,role='lead')
            for (t,n,d,v),w in zip(notes,labels)]
        count=make_midi(ev,['lead'],500000,folder/'lead.mid')
        dump(folder/'score.json',dict(format=1,lead=notes,bpm=120,timbre='bell',
             lead_db=0,backing_db=-5,room=0,arrangement=[],text_tokens=labels))
        report.update(melody=chosen,pitch_agreement=scores,notes=count,tempo='reference_only')
    report.update(lyrics=words,weak=weak)
    dump(folder/'analysis.json',report)
    return {k:v for k,v in report.items() if k not in ('lyrics','recognized')}
