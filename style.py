"""Native descriptors, artist dossiers and non-destructive performance candidates."""
import hashlib,json,os,subprocess,math
from pathlib import Path
from statistics import median
from experience import connect,location,store
from project import load

def features(r):
    exe=Path(__file__).with_name('mr_style.exe' if os.name=='nt' else 'mr_style')
    if not exe.is_file():raise FileNotFoundError('需先构建 native/style.cpp 或安装原生包')
    start=float(r.get('start',0));end=float(r.get('end',3600))
    if not 0<=start<end<=3600:raise ValueError('时间范围无效')
    cfg=load(r['score']) if 'score' in r else {}
    ensemble=[]
    if 'musicxml' in r:
        if cfg or 'midi' in r:raise ValueError('请指定唯一谱面')
        from music21 import converter
        piece=converter.parse(str(Path(r['musicxml']).resolve(strict=True)),forceSource=True,storePickle=False)
        if r.get('ensemble'):
            for ix,part in enumerate(piece.parts):
                for note in part.flatten().notes:
                    t=float(note.offset)/2
                    if not start<=t<end or note.quarterLength<=0 or not note.pitches:continue
                    a=round(16*(t-start))
                    b=round(16*(min(end,t+float(note.quarterLength)/2)-start))
                    ensemble.append((ix,max(p.midi for p in note.pitches),a,max(b,a+1)))
        voice=piece.parts[int(r.get('part',0))].flatten()
        onset={}
        for note in voice.notes:
            if note.quarterLength<=0 or not note.pitches:continue
            t=float(note.offset)
            value=(max(int(p.midi) for p in note.pitches),float(note.quarterLength))
            onset[t]=max(onset.get(t,(-1,0)),value)
        times=sorted(onset)
        lead=[]
        for i,t in enumerate(times):
            n,d=onset[t]
            if i+1<len(times):d=min(d,times[i+1]-t)
            lead.append([t/2,n,d/2,1])
        cfg=dict(lead=lead,bpm=120)
    if 'midi' in r:
        if cfg:raise ValueError('不能同时指定 MIDI 和工程')
        from composer import from_midi
        bpm,lead=from_midi(Path(r['midi']))
        cfg=dict(bpm=bpm,lead=lead)
    events=[]
    for i,(t,n,d,g) in enumerate(cfg.get('lead',[])):
        if start<=t<end:
            opt=cfg.get('expression',{}).get(str(i),{})
            bends=[abs(v) for _,v in opt.get('cents',[])]
            events.append([t-start,n,min(d,end-t),g,len(opt.get('turns',[])),max(bends,default=0)])
    if cfg and not events:raise ValueError('区间内没有音符')
    data=(' '.join(str(v) for v in [cfg.get('bpm',120),len(events),*(x for e in events for x in e)])+'\n').encode()
    if 'audio' in r:
        import imageio_ffmpeg
        p=Path(r['audio']).resolve(strict=True)
        data+=subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),'-nostdin','-v','error','-protocol_whitelist','file,pipe','-ss',str(start),'-i',str(p),'-t',str(end-start),'-ac','1','-ar','24000','-f','f32le','-'])
    proc=subprocess.run([exe],input=data,stdout=subprocess.PIPE)
    if proc.returncode:raise ValueError('原生风格分析失败，请检查素材与时间范围')
    desc=json.loads(proc.stdout)
    if ensemble:
        lines=[f'{len(ensemble)} {len(piece.parts)}']+[' '.join(map(str,e)) for e in ensemble]
        payload='\n'.join(lines).encode()
        desc.update(json.loads(subprocess.check_output([exe,'--ensemble'],input=payload)))
        data+=payload
    if 'audio' in r and 'timbre' not in desc:raise ValueError('音频无有效信号')
    if 'musicxml' in r:desc.pop('phrasing',None)
    return dict(features=desc,fingerprint=hashlib.sha256(data).hexdigest(),notes=len(events))

def save(r):
    desc=features(r)
    if not r.get('work'):raise ValueError('请提供曲目名')
    body={k:r[k] for k in ('work','artist','role','start','end','source','tags') if k in r}
    body.setdefault('role','lead')
    body.update(desc)
    return dict(store('style',body),notes=desc['notes'],dimensions=list(desc['features']))

def compare(x,y):
    stats={}
    for k in sorted(x.keys()&y.keys()):
        scale={'rhythm':4,'structure':4,'phrasing':5,'melody':6,'timbre':6,'contour':5,'movement':6,'harmony':10,'texture':6,'motif':6,'motion':6}[k]
        stats[k]=round(100*math.exp(-scale*sum(abs(a-b) for a,b in zip(x[k],y[k]))/len(x[k])),3)
    return stats

def dossier(r):
    if not location().exists():return []
    with connect() as db:
        records=[dict(json.loads(body),id=uid) for uid,body in db.execute("SELECT id,body FROM records WHERE kind='style'")]
    return [x for x in records if (not r.get('tag') or r['tag'] in x.get('tags',[])) and x['role']==r.get('role','lead') and
            (not r.get('artist') or x.get('artist')==r['artist']) and
            (not r.get('work') or x['work']==r['work']) and
            (not r.get('exclude_work') or x['work']!=r['exclude_work'])]

def match(r):
    query=features(r)
    hits=[]
    for record in dossier(r):
        if record['fingerprint']==query['fingerprint']:continue
        scores=compare(query['features'],record['features'])
        if not scores:continue
        hits.append(dict(id=record['id'],work=record['work'],artist=record.get('artist'),
                         role=record['role'],start=record.get('start',0),end=record.get('end'),
                         dimensions=scores,similarity=round(sum(scores.values())/len(scores),2)))
    return sorted(hits,key=lambda h:(-len(h['dimensions']),-h['similarity'],h['id']))[:5]

def aggregate(records):
    return {k:[median(row) for row in zip(*(a['features'][k] for a in records if k in a['features']))]
            for k in sorted(set().union(*(a['features'] for a in records)))}

def describe(v):
    out={}
    if 'melody' in v:
        out['repeated_pitch']=v['melody'][0]
        out['stepwise']=round(sum(v['melody'][1:3]),4)
        out['leaps_7plus']=v['melody'][7]
        out['quarter_grid']=v['rhythm'][:4]
        out['onset_share_by_eighth']=v['structure'][:8]
    if 'phrasing' in v:
        out['turn_rate']=v['phrasing'][0]
        out['legato_ratio']=v['phrasing'][4]
    if 'harmony' in v:
        out['interval_class_peaks']=sorted(range(12),key=lambda i:-v['harmony'][i])[:3]
        out['contrary_motion']=v['motion'][4]
        out['full_ensemble_share']=v['texture'][11]
        out['motif_recurrence_1_2_4_8_16_32_beats']=v['motif'][6:]
    return out

def profile(r):
    if not r.get('artist') and not r.get('work'):raise ValueError('请指定作者或作品')
    records=dossier(r)
    if not records:raise ValueError('没有匹配的参考档案')
    # One vote per work, regardless of how many phrases were indexed.
    works=sorted(set(x['work'] for x in records))
    groups=[dict(features=aggregate([a for a in records if a['work']==w])) for w in works]
    summary=aggregate(groups)
    return dict(works=works,references=len(records),features=summary,
                indicators=describe(summary),
                consistency={key:round(median(compare(g['features'],summary)[key] for g in groups if key in g['features']),2)
                             for key in summary} if len(works)>1 else {},
                status='single_work' if len(works)==1 else 'multi_work_candidate')

def adapt(r,out):
    dest=Path(out)
    if dest.exists():raise FileExistsError(dest)
    ref=profile(r)
    if 'contour' not in ref['features']:raise ValueError('力度调整需要带谱面参考')
    cfg=load(r['score'])
    source=features(dict(score=r['score']))['features']
    target=ref['features']
    strength=float(r.get('strength',.5))
    if not 0<strength<=1:raise ValueError('强度范围 (0,1]')
    def factor(x,y):
        return 1+strength*(max(.8,min(1.2,y/max(x,.0001)))-1)
    volume=bend=1.
    if 'phrasing' in target:
        volume=factor(source['phrasing'][2],target['phrasing'][2])
        bend=factor(source['phrasing'][1],target['phrasing'][1])
    changes=0
    end=max(t+d for t,_,d,_ in cfg['lead'])
    for i,e in enumerate(cfg['lead']):
        opt=cfg.get('expression',{}).get(str(i),{})
        slot=min(7,int(e[0]/end*8))
        shape=factor(source['contour'][slot],target['contour'][slot]) if 'contour' in target else 1
        if 'phrasing' not in target:
            shape=factor(source['structure'][slot+8]+.1,target['structure'][slot+8]+.1)
        new=min(3.,e[3]*max(.8,min(1.2,volume*shape)))
        changes+=int(new!=e[3])
        e[3]=new
        if opt.get('cents') and bend!=1:
            opt['cents']=[[t,c*bend] for t,c in opt['cents']]
            changes+=1
    with dest.open('x',encoding='utf8') as f:json.dump(cfg,f,ensure_ascii=False,indent=2,allow_nan=False)
    after=features(dict(score=str(dest)))['features']
    return dict(status='unconfirmed',changes=changes,volume_factor=volume,bend_factor=bend,
                before=compare(source,target),after=compare(after,target),references=ref['works'])

def benchmark(r):
    """Group by work before leave-one-work-out scoring. Never tune on test clips."""
    records=[x for x in dossier(r) if x.get('artist')]
    works={}
    for x in records:works.setdefault((x['artist'],x['work']),[]).append(x)
    refs={k:aggregate(group) for k,group in works.items()}
    names=sorted(set(a for a,w in refs))
    if len(names)<2 or any(sum(a==n for a,w in refs)<2 for n in names):
        raise ValueError('至少两位作者，每位至少两首不同作品')
    splits=[]
    for (artist,work),query in refs.items():
        scores={}
        fingerprints={x['fingerprint'] for x in works[artist,work]}
        for name in names:
            group=[dict(features=desc) for (a,w),desc in refs.items() if a==name and w!=work
                   and not any(x['fingerprint'] in fingerprints for x in works[a,w])]
            if not group:raise ValueError('去除重复素材后没有独立参考')
            scores[name]=compare(aggregate(group),query)
        common=set.intersection(*(set(d) for d in scores.values()))
        if not common:raise ValueError('没有可比较的共同特征')
        ranking={n:round(sum(d[k] for k in sorted(common))/len(common),3) for n,d in scores.items()}
        winners=[n for n in names if ranking[n]==max(ranking.values())]
        splits.append(dict(work=work,artist=artist,scores=ranking,top=winners,hit=winners==[artist]))
    return dict(hits=sum(s['hit'] for s in splits),total=len(splits),artists=names,folds=splits)
