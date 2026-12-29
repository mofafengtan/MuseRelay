"""Bounded native searches. All final decisions use rendered dry PCM."""
import ctypes as C, sys, tempfile, math
from pathlib import Path
from copy import deepcopy
import numpy as np
from scipy.io import wavfile
from project import load,dump

D=C.c_double
P=C.POINTER(D)
Eval=C.CFUNCTYPE(D,P)
def ptr(a):return a.ctypes.data_as(P)
def core():
    ext='.dll' if sys.platform=='win32' else '.dylib' if sys.platform=='darwin' else '.so'
    lib=C.CDLL(str(Path(__file__).with_name('mr_refine'+ext)))
    lib.predict.restype=D
    lib.home.restype=D
    lib.search.restype=D
    return lib

def matrix(rows):
    a=np.array(rows,dtype='d',order='C',copy=True)
    if a.ndim!=2 or not a.size or not np.isfinite(a).all() or abs(a).max()>1e12:raise ValueError('无效特征')
    return a

def deoverlap(r):
    cfg=load(r['score'])
    lead=deepcopy(cfg.get('lead',[]))
    units=cfg.get('units') or {}
    lyrics=cfg.get('lyrics') or []
    if not lead or not units or len(lyrics)!=len(lead):
        raise ValueError('deoverlap 需要包含 lead、units 与等长 lyrics 的采样谱面')
    margin_ms=float(r.get('margin_ms',2.0))
    tail_fade_ms=int(r.get('tail_fade_ms',24))
    tail_fade_db=float(r.get('tail_fade_db',-4.5))
    min_dur_ms=float(r.get('min_dur_ms',50.0))
    if not 0<=margin_ms<=50 or not 0<=tail_fade_ms<=120 or not -24<=tail_fade_db<=0 or not 32<=min_dur_ms<=200:
        raise ValueError('deoverlap 参数越界')
    def ahead_s(key,dur_s):
        u=units.get(key)
        if not u:raise ValueError(f'未知采样键: {key}')
        head=min(int(u.get('head_ms',15)),round(.25*dur_s*1000))
        return max(0,head-5)/1000.0
    collisions=[];max_ov=0.0;adjusted=0
    expr=deepcopy(cfg.get('expression') or {})
    for i in range(len(lead)-1):
        t0,p0,d0,v0=lead[i];t1,_,d1,_=lead[i+1]
        a1=ahead_s(lyrics[i+1],d1)
        ov_ms=(t0+d0-(t1-a1))*1000.0
        if ov_ms>margin_ms:
            max_ov=max(max_ov,ov_ms)
            if len(collisions)<30:
                collisions.append(dict(index=i,s=round(t0,3),key=lyrics[i],next_key=lyrics[i+1],overlap_ms=round(ov_ms,2)))
            new_d=max(min_dur_ms/1000.0,(t1-a1-margin_ms/1000.0)-t0)
            new_d=round(min(d0,new_d),3)
            if new_d<d0:
                lead[i][2]=new_d;adjusted+=1
                dur_ms=int(round(new_d*1000))
                k=str(i);opt=dict(expr.get(k) or {})
                for fld in ('cents','gain_db'):
                    if fld in opt and opt[fld]:
                        pts=[]
                        for ms,val in opt[fld]:
                            nms=min(dur_ms,int(ms))
                            if not pts or nms>pts[-1][0]:pts.append([nms,val])
                        if len(pts)>=2:opt[fld]=pts
                        else:opt.pop(fld,None)
                if tail_fade_ms>0 and dur_ms>=tail_fade_ms+30 and 'gain_db' not in opt:
                    opt['gain_db']=[[0,0.0],[dur_ms-tail_fade_ms,0.0],[dur_ms,round(tail_fade_db,2)]]
                if opt:expr[k]=opt
    rem=0
    for i in range(len(lead)-1):
        t0,_,d0,_=lead[i];t1,_,d1,_=lead[i+1]
        if (t0+d0-(t1-ahead_s(lyrics[i+1],d1)))*1000.0>margin_ms+0.5:rem+=1
    return dict(status='proposal',collision_count=len(collisions) if adjusted<=30 else adjusted,
                adjusted=adjusted,remaining_collisions=rem,max_collision_ms=round(max_ov,2),
                collisions=collisions,lead=lead,expression=expr)

def lab(r):
    if r.get('op')=='form':
        from structure import analyze_form
        return analyze_form(r)
    if r.get('op')=='deoverlap':
        return deoverlap(r)
    lib=core()
    if r['op']=='peak':
        from voice import decode
        y=np.ascontiguousarray(decode(r['audio'],2),dtype=np.float32)
        if y.ndim!=2 or y.shape[1]!=2 or not 0<len(y)<100000000 or not np.isfinite(y).all():raise ValueError('无效音频')
        lib.interpeak.restype=D
        peak=lib.interpeak(y.ctypes.data_as(C.POINTER(C.c_float)),len(y),2)
        return dict(peak_4x_db=20*math.log10(max(peak,1e-10)),overs=peak>1)
    if r['op']=='eq':
        a=matrix(r['gap'])
        if a.shape[1]!=2 or len(a)>256 or not ((a[:,0]>=20)&(a[:,0]<=20000)).all():raise ValueError('频带无效')
        out=np.zeros(3)
        lib.bell(ptr(a),len(a),D(44100),ptr(out))
        return dict(hz=out[0],db=out[1],q=out[2],applied=False)
    if r['op']=='clusters':
        x=matrix(r['vectors']);n,d=x.shape
        k=int(r.get('k',min(8,max(1,n//50))))
        if not 1<=k<=min(n,32) or d>1024 or n>50000 or (np.linalg.norm(x,axis=1)<1e-12).any():raise ValueError('聚类参数越界')
        out=np.empty(n,'i');c=np.empty((k,d))
        lib.groups(ptr(x),n,d,k,out.ctypes.data_as(C.POINTER(C.c_int)),ptr(c))
        return dict(labels=out.tolist(),centers=c.tolist())
    if r['op']=='screen':
        a=matrix([r['levels']]);w=int(r['width'])
        if not 1<=w<=a.size<=100000 or w*a.size>50000000:raise ValueError('窗口越界')
        return dict(index=lib.screen(ptr(a),a.size,w))
    if r['op']!='groove':raise ValueError('未知操作')
    a,b=load(r['score']),load(r['reference'])
    x,y=matrix(a['lead']),matrix(b['lead'])
    amount=float(r.get('amount',.35));beats=int(r.get('beats',4))
    if not 0<=amount<=1 or not 1<=beats<=12:raise ValueError('迁移参数越界')
    for z,t in [(x,a),(y,b)]:
        if z.shape[1]!=4 or len(z)>100000 or not 10<=t['bpm']<=600 or z[:,0].min()<0:raise ValueError('无效谱面')
    y[:,0]*=b['bpm']/a['bpm']
    lib.groove(ptr(x),len(x),ptr(y),len(y),D(15/a['bpm']),beats*4,D(amount))
    for i,row in enumerate(x):
        lo=x[i-1,0]+x[i-1,2] if i else 0
        hi=a['lead'][i+1][0]-row[2] if i+1<len(x) else 600
        if lo>hi:raise ValueError('音符重叠')
        row[0]=np.clip(row[0],lo,hi)
    return dict(status='proposal',lead=[[s,int(n),d,v] for s,n,d,v in x.tolist()])

def optimize(r,out):
    from engine import SR,run
    out=Path(out).resolve()
    if out.exists():raise FileExistsError(out)
    cfg=load(r['score']);ids=r['indices'];n=len(ids)
    if not 1<=n<=16 or any(type(i)!=int or not 0<=i<len(cfg['lead']) for i in ids) or len(set(ids))!=n:raise ValueError('音符索引无效')
    target=np.array(r['target_dbfs'],float)
    limit=float(r.get('limit_db',4));rounds=int(r.get('rounds',3))
    mode=r.get('method','direct')
    if target.shape!=(n,) or not ((target>=-90)&(target<=0)).all() or not 0<limit<=12 or not 1<=rounds<=12 or mode not in ('direct','home','cma','evolve') or (mode=='home' and n!=1):raise ValueError('校准参数无效')
    lib=core()
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        base=Path(tmp)/'base'
        report=run(cfg,base,dry=True)
        cfg=load(base/'score.json')
        def pcm(folder):
            sr,y=wavfile.read(folder/'lead.wav')
            if sr!=SR or y.dtype!=np.int32:raise ValueError('需要 24 位干声')
            return y
        original=pcm(base)
        locked=np.ones(len(original),bool);windows=[]
        pre=float(r.get('pre_ms',0))/1000
        if not 0<=pre<=.12:raise ValueError('前置窗口应在 0 至 120 毫秒内')
        spans=[]
        for i in ids:
            s,_,d,_=cfg['lead'][i]
            prev=cfg['lead'][i-1] if i else None
            left=max(s-pre,min(s,prev[0]+prev[2]) if prev else 0)
            spans.append([left,s+d])
            locked[round(left*SR):round((s+d)*SR)]=False
            windows.append(slice(round((s+.2*d)*SR),round((s+.8*d)*SR)))
        def measure(y):
            values=np.array([np.mean((y[w,0].astype(float)/2147483648)**2) for w in windows])
            if not (values>1e-12).all():raise ValueError('测量缺失或静音')
            return 10*np.log10(values)
        initial=measure(original)
        def error(levels):return float(np.sqrt(np.mean((levels-target)**2)))
        best=error(initial);win=None;trace=[]
        def candidate(delta):
            nonlocal best,win
            entry=dict(delta_db=delta.tolist());trace.append(entry)
            c=deepcopy(cfg)
            for i,g in zip(ids,delta):c['lead'][i][3]*=10**(float(g)/20)
            with tempfile.TemporaryDirectory(dir=tmp) as td:
                f=Path(td)/'take'
                try:
                    q=run(c,f,dry=True);y=pcm(f)
                    if q['review']!=report['review'] or q['lead']['full_scale_samples']:raise ValueError('检测项变化')
                    if not np.array_equal(original[locked],y[locked]):raise ValueError('保护区变化')
                    levels=measure(y)
                except ValueError as ex:
                    entry['veto']=str(ex);return 1e12
                loss=error(levels);entry.update(loss=loss,measured=levels.tolist())
                if loss<best-1e-6:best,win=loss,c
                return loss
        if mode=='direct':candidate(np.clip(target-initial,-limit,limit))
        if mode=='home':
            x=np.zeros(9);y=np.zeros(9);y[0]=initial[0];lo=-limit;hi=limit
            for j in range(1,9):
                if abs(y[j-1]-target[0])<.01:break
                z=lib.home(ptr(x),ptr(y),j,D(target[0]),D(1),D(lo),D(hi))
                if j==1 and 'response' in r:
                    a=matrix(r['response'])
                    if a.shape[1]!=2 or not 2<=len(a)<=1024 or not (np.diff(a[:,0])>0).all():raise ValueError('响应曲线无效')
                    z=np.clip(lib.predict(ptr(a),len(a),D(0),D(y[0]),D(target[0])),lo,hi)
                if min(abs(x[:j]-z))<1e-5:break
                x[j]=z
                if candidate(x[j:j+1])>=1e12:break
                y[j]=trace[-1]['measured'][0]
        if mode in ('cma','evolve'):
            failures=[]
            @Eval
            def callback(p):
                if failures:return 1e12
                try:return candidate((np.ctypeslib.as_array(p,(n,))-.5)*2*limit)
                except BaseException as ex:failures.append(ex);return 1e12
            point=np.full(n,.5)
            seed=C.c_uint(int(r.get('seed',17)))
            if mode=='cma':lib.search(n,rounds,seed,ptr(point),callback)
            else:
                seeds=matrix(r.get('starts_db',[[0]*n,np.clip(target-initial,-limit,limit).tolist()]))
                if seeds.shape[1]!=n or len(seeds)>8 or abs(seeds).max()>limit:raise ValueError('候选参数越界')
                seeds=.5+seeds/(2*limit)
                lib.evolve(n,rounds,seed,ptr(seeds),len(seeds),callback)
            if failures:raise failures[0]
        result=dict(edit_seconds=spans,status='pending' if win else 'baseline',method=mode,indices=ids,target=target.tolist(),before=error(initial),after=best,trials=trace)
        final=win or cfg
        if win:final.setdefault('history',[]).append(dict(operation='refine',indices=ids,method=mode,verdict='pending'))
        dest=Path(tmp)/'final'
        run(final,dest,dry=True)
        y=pcm(dest)
        if not np.array_equal(original[locked],y[locked]) or abs(error(measure(y))-best)>1e-6:raise ValueError('最终干声复验失败')
        result['protected_samples']=int(locked.sum())
        dump(dest/'refine.json',result)
        dest.rename(out)
        return dict(folder=str(out),**result)
