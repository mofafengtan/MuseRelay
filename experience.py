"""Private evidence store. Only explicit writes, no remote model."""
from pathlib import Path
import json,os,sqlite3,hashlib,re
from contextlib import contextmanager
from project import read_json,event_id
from knowledge import lookup

def location():
    return Path(os.getenv('MUSERELAY_KB') or Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local/share')/'MuseRelay/library/v1.sqlite')

@contextmanager
def connect():
    path=location()
    path.parent.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(path)
    try:
        with db:
            db.execute('CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,kind TEXT,body TEXT)')
            db.execute('CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(id UNINDEXED,terms)')
            yield db
    finally:db.close()

def terms(text):
    parts=re.findall('[a-z0-9_]+|[一-鿿ぁ-ヿ]+',text.lower())
    return sorted(set(t for p in parts for t in ([p] if p.isascii() or len(p)<2 else [p[i:i+2] for i in range(len(p)-1)])))

def store(kind,body,text=''):
    raw=json.dumps(body,ensure_ascii=False,sort_keys=True,allow_nan=False)
    uid=hashlib.sha256((kind+raw).encode()).hexdigest()[:24]
    with connect() as db:
        new=db.execute('INSERT OR IGNORE INTO records VALUES(?,?,?)',(uid,kind,raw)).rowcount
        if new and kind=='case' and text and enabled():
            try:
                import semantic
                semantic.save(db,uid,text)
            except Exception as exc:
                warn_embedding(exc)
        if new and text:db.execute('INSERT INTO search VALUES(?,?)',(uid,' '.join(terms(text))))
    return dict(id=uid,created=bool(new),kind=kind)

def _event_span(ev):
    if isinstance(ev,(list,tuple)) and len(ev)>=3 and all(isinstance(x,(int,float)) and not isinstance(x,bool) for x in ev[:3]):
        return (float(ev[0]),float(ev[0])+float(ev[2]))
    return None

def delta(a,b):
    changes={}
    for k in sorted(a.keys()|b.keys()):
        if a.get(k)==b.get(k):continue
        if k in ('lead','lyrics','text_tokens'):
            left,right=a.get(k,[]),b.get(k,[])
            changes[k]=dict(before=len(left),after=len(right),changed=sum(x!=y for x,y in zip(left,right))+abs(len(left)-len(right)))
        elif k=='expression':
            left,right=a.get(k,{}),b.get(k,{})
            changes[k]=dict(changed=sum(left.get(i)!=right.get(i) for i in left.keys()|right.keys()))
        elif k in ('bpm','room','lead_db','backing_db'):changes[k]=[a.get(k),b.get(k)]
        else:changes[k]='modified'
    a_lead,b_lead=a.get('lead',[]),b.get('lead',[])
    a_lyr,b_lyr=a.get('lyrics',[]),b.get('lyrics',[])
    a_exp,b_exp=a.get('expression',{}),b.get('expression',{})
    if any(k in changes for k in ('lead','lyrics','expression')):
        n_max=max(len(a_lead),len(b_lead),len(a_lyr) if isinstance(a_lyr,list) else 0,len(b_lyr) if isinstance(b_lyr,list) else 0)
        exp_idx={int(k) for k in (set(a_exp)|set(b_exp)) if isinstance(k,str) and k.isdigit()} if isinstance(a_exp,dict) and isinstance(b_exp,dict) else set()
        if exp_idx:n_max=max(n_max,max(exp_idx)+1)
        events=[];starts=[];ends=[]
        for i in range(n_max):
            bl=a_lead[i] if i<len(a_lead) else None
            al=b_lead[i] if i<len(b_lead) else None
            by=a_lyr[i] if isinstance(a_lyr,list) and i<len(a_lyr) else None
            ay=b_lyr[i] if isinstance(b_lyr,list) and i<len(b_lyr) else None
            be=a_exp.get(str(i)) if isinstance(a_exp,dict) else None
            ae=b_exp.get(str(i)) if isinstance(b_exp,dict) else None
            if (bl,by,be)==(al,ay,ae):continue
            spans=[s for s in (_event_span(bl),_event_span(al)) if s is not None]
            t_range=[round(min(s[0] for s in spans),4),round(max(s[1] for s in spans),4)] if spans else None
            if t_range:starts.append(t_range[0]);ends.append(t_range[1])
            events.append(dict(index=i,event_id=event_id(a if bl is not None else b,i),time_range=t_range,
                               before=dict(lead=bl,lyric=by,expression=be),
                               after=dict(lead=al,lyric=ay,expression=ae)))
        if events:
            changes['events']=events
            if starts:changes['time_span']=[round(min(starts),4),round(max(ends),4)]
    return changes

def _flatten_text(value):
    if isinstance(value,str):return value
    if isinstance(value,list):return ' '.join(_flatten_text(x) for x in value)
    if isinstance(value,dict):return ' '.join(_flatten_text(v) for v in value.values())
    return ''

def learn(r):
    scope=r.get('scope','project')
    verdict=r.get('verdict','pending')
    if scope not in ('personal','project','technical'):raise ValueError('不能把用户反馈写入公共知识')
    if verdict not in ('prefer','avoid','pending','measured'):raise ValueError('未知证据类型')
    if scope=='technical' and (verdict!='measured' or not r.get('evidence')):raise ValueError('技术经验需要测量证据')
    if scope=='project' and not r.get('project'):raise ValueError('单曲经验需要项目名')
    if verdict in ('prefer','avoid') and not r.get('feedback'):raise ValueError('偏好需要用户反馈')
    for k in ('source','action','topic'):
        if not isinstance(r.get(k),str) or not r[k].strip():raise ValueError('缺少 '+k)
    for k in ('selected_steps','rejected_reasons'):
        if k in r and not isinstance(r[k],list):raise ValueError(k+' 须为数组')
    if 'retest' in r and not isinstance(r['retest'],(dict,list)):raise ValueError('retest 须为对象或数组')
    fields=('source','topic','action','project','feedback','range','condition','versions','evidence',
            'selected_steps','rejected_reasons','retest','user_reaction')
    body={k:r[k] for k in fields if k in r}
    body.update(scope=scope,verdict=verdict)
    if 'before' in r or 'after' in r:
        body['changes']=delta(read_json(r['before']),read_json(r['after']))
    return store('case',body,case_text(body))

def case_text(body):
    return ' '.join(_flatten_text(body.get(k,'')) for k in ('topic','action','condition','feedback','rejected_reasons','user_reaction'))


def enabled():
    if os.getenv('MUSERELAY_SEMANTIC')=='0':return False
    try:
        from semantic import root
        return (root()/'index.npz').is_file()
    except ImportError:
        return False

def warn_embedding(exc):
    import logging
    logging.getLogger(__name__).warning("BGE unavailable (%s), using lexical retrieval",type(exc).__name__)

def semantic_hits(query,db,result):
    if not enabled():return {}
    try:
        from semantic import scores
        from knowledge import RULES
        try:
            from theory import card,cards
            theory_cards=cards()
        except ImportError:
            card=None;theory_cards={}
        hits=scores(query,db)
        public=sorted(((v,k) for k,v in hits.items() if not k.startswith('p:')),reverse=True)
        for i,(score,key) in enumerate(public[:2]):
            if score<0.62 and (i or score<0.57 or len(public)<2 or score-public[1][0]<0.07):break
            uid=key[2:]
            if key.startswith('t:') and card is not None and uid in theory_cards:
                items=result['theory']
                entry=card(uid)
            elif key.startswith('g:') and uid in RULES:
                items=result['general']
                entry=dict(id=uid,direct=False,action=RULES[uid][2],source=RULES[uid][3])
            else:continue
            if len(items)<12 and not any(x['id']==uid for x in items):
                items.append(dict(entry,semantic_score=round(score,4)))
        return {k[2:]:v for k,v in hits.items() if k.startswith('p:')}
    except Exception as exc:
        warn_embedding(exc)
        return {}

def recall(query,project=None,private=True):
    result=dict(general=lookup(query),personal=[],technical=[],project=[],pending=[])
    try:
        from theory import search
        result['theory']=search(query)
    except ImportError:
        result['theory']=[]
    keys=terms(query)[:80]
    if not keys:return result
    if not private or not location().exists():
        semantic_hits(query,None,result)
        return result
    with connect() as db:
        hits=semantic_hits(query,db,result)
        rows=db.execute('SELECT records.id,body FROM search JOIN records ON records.id=search.id WHERE search MATCH ? ORDER BY bm25(search),records.id',
                        (' OR '.join('"'+k+'"' for k in keys),))
        candidates=dict(rows)
        lexical=set(candidates)
        for uid,score in sorted(hits.items(),key=lambda x:-x[1]):
            if score<0.63 or uid in candidates:continue
            row=db.execute("SELECT body FROM records WHERE kind='case' AND id=?",(uid,)).fetchone()
            if row:candidates[uid]=row[0]
        groups={k:[] for k in ('personal','technical','project','pending')}
        ranks=dict.fromkeys(groups,0)
        for uid,raw in candidates.items():
            case=json.loads(raw)
            if case['scope']=='project' and case['project']!=project:continue
            key='pending' if case['verdict']=='pending' else case['scope']
            group=groups[key]
            rank=ranks[key]
            if uid in lexical:ranks[key]+=1
            score=(1/(1+rank) if uid in lexical else 0)+max(0,hits.get(uid,0)-0.5)*2
            item=dict(id=uid,**case)
            if uid in hits:item['semantic_score']=round(hits[uid],4)
            group.append((score,item))
        for key,group in groups.items():
            result[key]=[item for _,item in sorted(group,key=lambda x:-x[0])[:4]]
    return result

def forget(uid):
    if not re.fullmatch('[a-f0-9]{24}',uid):raise ValueError('无效 ID')
    with connect() as db:
        db.execute('PRAGMA secure_delete=ON')
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='case_embeddings'").fetchone():
            db.execute('DELETE FROM case_embeddings WHERE id=?',(uid,))
        db.execute('DELETE FROM search WHERE id=?',(uid,))
        return dict(removed=bool(db.execute('DELETE FROM records WHERE id=?',(uid,)).rowcount))
