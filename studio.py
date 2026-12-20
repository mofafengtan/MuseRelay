"""MuseRelay: host-agent controlled music sketches, revision and local checks."""
from pathlib import Path
import argparse
import json
import subprocess
import sys
import tempfile
import shutil
from craft import arrange, fit_words, lookup, assess

if __name__=='__main__' and len(sys.argv)==3 and sys.argv[1]=='guide' and not sys.argv[2].startswith('-'):
    print(json.dumps(lookup(sys.argv[2]),ensure_ascii=False))
    sys.exit(0)

from cache04 import NoteCache
import mido
import numpy as np
import parselmouth as pm
from scipy import signal
from scipy.io import wavfile

from voice import Bank, decode, SR, frames, imageio_ffmpeg
from composer import sketch, tone, from_midi
from audio_io import write_wave, make_midi, onset_error, read_json


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), "utf8")


def unit(path):
    """Locate the longest stable voiced run in a short, isolated recording."""
    x=decode(path)
    if not .085 <= len(x)/SR <= 8:
        raise ValueError(f"{path.name} 需要 0.085 到 8 秒的单个发音")
    p=pm.Sound(x,SR).to_pitch(.005,80,pitch_ceiling=1100)
    f=p.selected_array["frequency"]
    t=p.xs()
    ix=np.flatnonzero(f>0)
    if not len(ix):
        raise ValueError(f"{path.name} 没找到稳定的元音，请换一条清晰单音")
    runs=np.split(ix, np.where((np.diff(ix)>1)|(abs(np.diff(np.log2(f[ix])))>.14))[0]+1)
    best=max(runs,key=len)
    a,b=t[best[0]],t[best[-1]]
    hz=float(np.median(f[best]))
    if (b-a)*hz<6 or b-a<.035:
        raise ValueError(f"{path.name} 元音太短或音高不稳定")
    return {"file":path.name,"vowel_ms":[round(a*1000),round(b*1000)],
            "head_ms":min(35,round(a*1000)-4),"hz":round(hz,2)}


def plan(idea, midi=None, samples=(), backing=None):
    if midi:
        bpm,notes=from_midi(midi)
        cfg=dict(bpm=bpm,lead=notes,arrangement=[],timbre='bell')
    else:
        cfg=sketch(idea)
    cfg.update(format=1,idea=idea,lead_db=0,backing_db=-5 if backing else 0,room=.12)
    if not midi:
        arrange(cfg)
    if backing:
        if not midi:
            raise ValueError("外部伴奏需要配套旋律 MIDI，避免自动伴奏和源曲错拍")
        cfg['backing']=str(Path(backing).resolve(strict=True))
    if samples:
        paths=[Path(x).resolve(strict=True) for x in samples]
        if len({p.parent for p in paths})!=1 or len(set(p.stem for p in paths))!=len(paths):
            raise ValueError("请从同一文件夹中选择不同名称的单字")
        cfg['root']=str(paths[0].parent)
        cfg['units']={p.stem:unit(p) for p in paths}
        keys=list(cfg['units'])
        cfg['lyrics']=[]
        cursor=0
        for _,_,duration,_ in cfg['lead']:
            def cost(j):
                a,b=cfg['units'][keys[j]]['vowel_ms']
                return (max(3,duration*1000/(b-a)),(j-cursor)%len(keys))
            chosen=min(range(len(keys)),key=cost)
            cfg['lyrics'].append(keys[chosen])
            cursor=(chosen+1)%len(keys)
        # Keep requested voices represented when the phrase has enough notes.
        from collections import Counter
        counts=Counter(cfg['lyrics'])
        for key in keys:
            if not counts[key]:
                choices=[i for i,k in enumerate(cfg['lyrics']) if counts[k]>1]
                if not choices: break
                i=min(choices,key=lambda i:cfg['lead'][i][2])
                counts[cfg['lyrics'][i]]-=1
                cfg['lyrics'][i]=key
                counts[key]+=1
    return cfg


def inspect_audio(x):
    if not np.isfinite(x).all() or not len(x):
        raise ValueError('无有效音频')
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


def sec(t):
    return round(SR*t)


def render(cfg,folder,*,dry=False):
    from contextlib import ExitStack
    with ExitStack() as stack:
        return _render(cfg,folder,stack,dry)

def _render(cfg,folder,stack,dry):
    lead=cfg["lead"]
    bpm=float(cfg["bpm"])
    if not lead or not 10<=bpm<=600:
        raise ValueError("检查旋律或速度")
    parts=cfg.get("arrangement",[])
    if cfg.get('backing') and parts:
        raise ValueError('外部伴奏和内置伴奏不能叠加')
    if not all(0<=t<=600 and 0<d<=60 and t+d<=600 and isinstance(n,int) and 0<=n<=127 and 0<v<=3
               for t,n,d,v in lead+[r[1:5] for r in parts]):
        raise ValueError("音符数据不合法，单曲最长 10 分钟")
    if any(a[0]+a[2]>b[0]+.004 for a,b in zip(lead,lead[1:])):
        raise ValueError("主旋律需要按时间排列，音符不能重叠")
    if not all(abs(row[-1])<=1 for row in parts):
        raise ValueError("声像应在 -1 到 1")
    backing=decode(cfg['backing'],2) if cfg.get("backing") and not dry else None
    end=max([t+d for t,n,d,v in lead]+[t+d for _,t,n,d,v,p in parts])
    length=max(sec(end+.65),len(backing) if backing is not None else 0)
    if length>sec(601):
        raise ValueError("请先截取十分钟以内的片段")
    bg=None if dry else np.zeros((length,2),np.float32)
    if backing is not None:
        bg[:len(backing)]=backing
        del backing
    for j,(inst,t,n,d,v,pan) in enumerate([] if dry else parts):
        q=tone(inst,n,d,j)
        bg[sec(t):sec(t)+len(q)]+=q[:,None]*v*np.sqrt([1-pan,1+pan])
    if cfg.get('classic_zip'):
        from classic import WorldBank
        bank=WorldBank(cfg)
    else:
        bank=Bank(cfg,cfg.get('root','.')) if cfg.get('units') else None
    if bank and len(cfg.get('lyrics',[]))!=len(lead):
        raise ValueError("每个主音符都需要对应一个采样键")
    if bank:
        for method in ('audio','marks','clip'):
            fn=getattr(bank,method,None)
            if hasattr(fn,'cache_clear'):stack.callback(fn.cache_clear)
        cache=NoteCache(bank,cfg)
        stack.callback(cache.close)
    scores=[]; risks=[]; measurement=[]
    voice=np.zeros((length,2),np.float32)
    for i,(s,n,d,v) in enumerate(lead):
        key=cfg['lyrics'][i] if bank else cfg['timbre']
        opt=cfg.get("expression",{}).get(str(i),{})
        ms=round(d*1000)
        event=dict(s=s,ms=ms,key=key,note=n,role='lead',lyric=key if bank else '',gain=.115*v)
        if cfg.get('text_tokens'):
            event['lyric']=cfg['text_tokens'][i]
        if bank:
            if ms<32:
                raise ValueError(f'第 {i+1} 个音短于 32 ms，请合并装饰音')
            for field in ('cents','gain_db','band_db','turns','scale'):
                if field in opt: event[field]=opt[field]
            times=[0]+[p[0] for p in event.get('turns',[])]+[ms]
            if any(a>=b for a,b in zip(times,times[1:])):raise ValueError("转音时间顺序有误")
            if cfg.get('classic_zip') and i and s-lead[i-1][0]-lead[i-1][2]<=.09:
                previous=scores[-1]
                event['previous_note']=(previous.get('turns') or [[0,previous['note']]])[-1][1]
            q,h=cache.sing(event)
            if cfg.get('classic_zip') and i:
                prev=lead[i-1]
                gap=s-prev[0]-prev[2]
                # Limit preutterance on fast notes and crossfade the preceding vowel.
                limit=sec(min(gap,.12) if gap>.09 else min(.38*prev[2],max(0,gap)+.055))
                trim=max(0,h-limit)
                if trim:
                    q=q[trim:].copy()
                    h-=trim
                    q[:min(200,len(q))]*=np.linspace(0,1,min(200,len(q)))
                left=max(0,sec(s)-h)
                right=min(sec(s),sec(prev[0]+prev[2]))
                if right>left:
                    fade=np.linspace(0,np.pi/2,right-left)
                    voice[left:right]*=np.cos(fade)[:,None]
                    q[:right-left]*=np.sin(fade)
            start=sec(s)-h
            a,b=cfg['units'][key]['vowel_ms']
            if ms>3*(b-a):risks.append([round(s,3),'stretch',key,round(ms/(b-a),2)])
            if start<0:
                risks.append([s,'initial_attack_trimmed',key])
                q=q[-start:];h+=start;start=0
                q[:60]*=np.linspace(0,1,60)
            err=round(float(onset_error(q,h)),2)
            if abs(err)>35 and not cfg.get('classic_zip'):risks.append([round(s,3),'onset_ms',key,err])
            if cfg.get('classic_zip') and err>35:risks.append([round(s,3),'late_attack_ms',key,err])
            center=None
            if ms>=110 and not event.get("turns"):
                target=440*2**((n-69)/12)
                floor=max(48,target*.56)
                if len(q)/SR>3.2/floor:
                    p=pm.Sound(q,SR).to_pitch(.005,floor,pitch_ceiling=target*1.75)
                    f=p.selected_array["frequency"]
                    u=(p.xs()-h/SR)/d
                    ok=f[(f>0)&(u>.18)&(u<.8)]
                    if len(ok)>=4:
                        center=round(1200*float(np.log2(np.median(ok)/target)),2)
                        if abs(center)>40:risks.append([round(s,3),'pitch_cents',key,center])
            measurement.append(dict(index=i,s=s,key=key,attack_ms=err,center_cents=center))
        else:
            start=sec(s)
            q=tone(key,n,d,i)*1.42
        voice[start:start+len(q)]+=q[:,None]*event['gain']
        scores.append(event)
    voice*=min(1.,.92/max(1e-9,abs(voice).max()))
    if not dry:bg*=min(1.,.95/max(1e-9,abs(bg).max()))
    room=float(cfg.get('room',.12))
    if not 0<=room<=.6:raise ValueError('room 应在 0 到 0.6')
    write_wave(folder/'lead.wav',voice)
    count=make_midi(scores,['lead'],mido.bpm2tempo(bpm),folder/'lead.mid')
    stats=dict(hits=cache.hits,misses=cache.misses,enabled=cache.db is not None) if bank else {}
    def measure(x):
        if bank:return cache.measure(x,inspect_audio)
        return inspect_audio(x)
    if dry:
        report=dict(mode='dry_measured_only',bpm=bpm,notes=count,lead=measure(voice),
                    review=risks,syllables=measurement,cache=stats)
        dump(folder/'qc.json',report)
        dump(folder/'score.json',cfg)
        return report
    write_wave(folder/'backing.wav',bg)
    wet=voice.copy() if room else voice
    for ch in ((0,1) if room else ()):
        rng=np.random.default_rng(1024+ch)
        ir=rng.normal(size=sec(.55))*np.exp(-np.arange(sec(.55))/sec(.108))
        ir[:sec(.021)]=0
        ir/=np.linalg.norm(ir)
        wet[:,ch]+=room*signal.oaconvolve(voice[:,ch],ir.astype('f'))[:length]
        lag=sec(60/bpm*.75)
        wet[lag:,ch]+=room*.55*voice[:-lag,ch]
    mix=np.empty_like(wet)
    for pos in range(0,length,131072):
        sl=slice(pos,pos+131072)
        block=wet[sl]*10**(cfg['lead_db']/20)+bg[sl]*10**(cfg['backing_db']/20)
        mix[sl]=np.tanh(block*1.42)
    del wet,bg
    peak=max(abs(mix.min()),abs(mix.max()))
    if peak<1e-6:raise ValueError('输出为静音')
    mix*=min(1.,.865/peak)
    write_wave(folder/'mix.wav',mix)
    lead_info=measure(voice)
    del voice
    mix_info=measure(mix)
    del mix
    mp3=folder/'mix.mp3'
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-v','error','-n','-i',str(folder/'mix.wav'),
                    '-c:a','libmp3lame','-b:a','256k',str(mp3)],check=True)
    decoded=decode(mp3,2)
    if abs(len(decoded)-length)>1:raise ValueError('编码后时长不符')
    if np.max(abs(decoded))>=1:risks.append([0,'mp3_peak_overload'])
    report=dict(mode='measured_only',bpm=bpm,notes=count,lead=lead_info,
                mix=mix_info,cache=stats,encoded=measure(decoded),review=risks,syllables=measurement)
    report['assessment']=assess(cfg,report)
    dump(folder/'qc.json',report)
    dump(folder/'score.json',cfg)
    return report


def run(cfg,out,*,dry=False):
    out=Path(out).resolve()
    if out.exists():raise FileExistsError('请为新版本指定一个尚不存在的目录')
    out.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        folder=Path(tmp)/'bounce';folder.mkdir()
        report=render(cfg,folder,dry=dry)
        folder.rename(out)
    return report


def main():
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='cmd',required=True)
    create=commands.add_parser('create')
    create.add_argument('idea')
    create.add_argument('--midi',type=Path)
    create.add_argument('--sample',action='append',default=[],type=Path)
    create.add_argument('--backing',type=Path)
    create.add_argument('--words',type=Path)
    commands.add_parser('guide').add_argument('request')
    batch=commands.add_parser('batch')
    batch.add_argument('scores',type=Path,nargs='+')
    batch.add_argument('--out',type=Path,required=True)
    batch.add_argument('--dry-only',action='store_true')
    agent=commands.add_parser('sing')
    agent.add_argument('request',type=Path)
    agent.add_argument('--out',type=Path,required=True)
    scan=commands.add_parser('bank-info')
    scan.add_argument('bank',type=Path)
    scan.add_argument('--out',type=Path,required=True)
    extract=commands.add_parser('transcribe')
    extract.add_argument('audio',type=Path)
    extract.add_argument('--out',type=Path,required=True)
    rendercmd=commands.add_parser('render')
    rendercmd.add_argument('score',type=Path)
    revise=commands.add_parser('revise')
    revise.add_argument('score',type=Path)
    revise.add_argument('patch',type=Path)
    revise.add_argument('--feedback',required=True)
    revise.add_argument('--lock',action='append',default=[])
    for cmd in (create,rendercmd,revise):
        cmd.add_argument('--out',required=True,type=Path)
    check=commands.add_parser('analyze')
    check.add_argument('audio',type=Path)
    commands.add_parser('doctor')
    for cmd in (agent,create,rendercmd,revise):
        cmd.add_argument('--dry-only',action='store_true')
    args=parser.parse_args()
    if args.cmd=='guide':
        print(json.dumps(lookup(args.request),ensure_ascii=False))
    elif args.cmd=='doctor':
        print(json.dumps(dict(python=sys.version.split()[0],ffmpeg=imageio_ffmpeg.get_ffmpeg_version(),
                              numpy=np.__version__,engine='ready')))
    elif args.cmd=='analyze':
        print(json.dumps(inspect_audio(decode(args.audio,2))))
    elif args.cmd=='bank-info':
        from classic import index
        rows=index(args.bank)
        if args.out.exists():raise FileExistsError(args.out)
        dump(args.out,{k:sorted({v['pitch'] for v in vals}) for k,vals in rows.items()})
        print(json.dumps(dict(aliases=len(rows),entries=sum(map(len,rows.values())))))
    elif args.cmd=='transcribe':
        from singing import transcribe
        lead=transcribe(args.audio)
        if args.out.exists():raise FileExistsError(args.out)
        events=[dict(s=t,note=n,ms=round(d*1000),key='',role='lead') for t,n,d,v in lead]
        print(json.dumps(dict(notes=make_midi(events,['lead'],500000,args.out),tempo='reference_only')))
    elif args.cmd=='batch':
        out=args.out.resolve()
        if out.exists():raise FileExistsError('批次目录已存在')
        out.parent.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            root=Path(tmp)/'batch'
            root.mkdir()
            reports=[]
            for i,score in enumerate(args.scores):
                label=f'{i+1:03d}'
                report=run(read_json(score),root/label,dry=args.dry_only)
                reports.append(dict(folder=label,score=score.name,notes=report['notes'],
                                    cache=report['cache'],flags=len(report['review'])))
            dump(root/'batch.json',reports)
            root.rename(out)
        print(json.dumps(reports,ensure_ascii=False))
    elif args.cmd=='sing':
        from singing import build
        cfg=build(read_json(args.request))
        res=run(cfg,args.out,dry=args.dry_only)
        print(json.dumps(dict(folder=str(args.out),notes=res['notes'],flags=res['review'],engine=cfg['engine']),ensure_ascii=False))
    else:
        cfg=plan(args.idea,args.midi,args.sample,args.backing) if args.cmd=='create' else read_json(args.score)
        if args.cmd=='create' and args.words:
            fit_words(cfg,read_json(args.words))
        if args.cmd=='revise':
            patch=read_json(args.patch)
            if not isinstance(patch,dict):
                raise ValueError('修改内容须为 JSON 对象')
            for key in args.lock:
                if key not in cfg or key=='history' or patch.get(key,cfg[key])!=cfg[key]:
                    raise ValueError('锁定字段不存在或被修改 '+key)
            if patch.get('bpm',cfg['bpm'])!=cfg['bpm'] and 'lead' not in patch:
                raise ValueError('改速需同步提供重新计时的 lead')
            allowed=set(cfg.keys()) | {'expression','lyrics','units','root','backing'}
            if not isinstance(patch,dict) or not patch or set(patch)-allowed or {'history','format'} & set(patch):
                raise ValueError('修改文件需要使用有效的乐谱字段')
            cfg.setdefault('history',[]).append(dict(parent=args.score.resolve().parent.name,
                feedback=args.feedback,fields=sorted(patch),verified_locks=args.lock))
            cfg.update(patch)
        res=run(cfg,args.out,dry=args.dry_only)
        print(json.dumps(dict(folder=str(args.out),flags=len(res['review']),**({'lead':res['lead']} if args.dry_only else {'mix':res['mix']})),ensure_ascii=False))


if __name__=='__main__':
    try:main()
    except (OSError,ValueError,KeyError,RuntimeError,subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
