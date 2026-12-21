"""Private evidence store. Only explicit writes, no remote model."""
from pathlib import Path
import json,os,sqlite3,hashlib,re
from contextlib import contextmanager
from project import read_json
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
        if new and text:db.execute('INSERT INTO search VALUES(?,?)',(uid,' '.join(terms(text))))
    return dict(id=uid,created=bool(new),kind=kind)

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
    return changes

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
    body={k:r[k] for k in ('source','topic','action','project','feedback','range','condition','versions','evidence') if k in r}
    body.update(scope=scope,verdict=verdict)
    if 'before' in r or 'after' in r:
        body['changes']=delta(read_json(r['before']),read_json(r['after']))
    return store('case',body,' '.join(str(body.get(k,'')) for k in ('topic','action','condition','feedback')))

def recall(query,project=None,private=True):
    result=dict(general=lookup(query),personal=[],technical=[],project=[],pending=[])
    keys=terms(query)[:80]
    if not private or not keys or not location().exists():return result
    with connect() as db:
        rows=db.execute('SELECT records.id,body FROM search JOIN records ON records.id=search.id WHERE search MATCH ? ORDER BY bm25(search),records.id',
                        (' OR '.join('"'+k+'"' for k in keys),))
        for uid,raw in rows:
            case=json.loads(raw)
            if case['scope']=='project' and case['project']!=project:continue
            key='pending' if case['verdict']=='pending' else case['scope']
            if len(result[key])<4:result[key].append(dict(id=uid,**case))
    return result

def forget(uid):
    if not re.fullmatch('[a-f0-9]{24}',uid):raise ValueError('无效 ID')
    with connect() as db:
        db.execute('PRAGMA secure_delete=ON')
        db.execute('DELETE FROM search WHERE id=?',(uid,))
        return dict(removed=bool(db.execute('DELETE FROM records WHERE id=?',(uid,)).rowcount))
