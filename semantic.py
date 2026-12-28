"""Optional BGE-small-zh-v1.5 retrieval. No network or model downloads."""
import os
from pathlib import Path
from functools import lru_cache

MODEL = 'bge-zh-75c43b0'
def root():
    return Path(os.environ.get('MUSERELAY_BGE') or
                Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local/share')/'MuseRelay/models'/MODEL)

@lru_cache(maxsize=1)
def engine(path):
    from tokenizers import Tokenizer
    import onnxruntime as ort
    tok=Tokenizer.from_file(str(path/'tokenizer.json'))
    tok.enable_truncation(max_length=512)
    opts=ort.SessionOptions()
    opts.intra_op_num_threads=3
    return tok,ort.InferenceSession(str(path/'model.onnx'),opts,providers=['CPUExecutionProvider'])

def encode(text):
    import numpy as np
    tok,session=engine(root())
    ids=np.asarray([tok.encode(text).ids],dtype=np.int64)
    h=session.run(None,dict(input_ids=ids,attention_mask=np.ones_like(ids),
                            token_type_ids=np.zeros_like(ids)))[0][0,0]
    return h/max(float(np.linalg.norm(h)),1e-9)

def public_scores(query):
    import numpy as np
    q=encode(query)
    with np.load(root()/'index.npz',allow_pickle=False) as data:
        sims=data['vectors']@q
        names=data['names'].tolist()
    hits={names[i]:float(sims[i]) for i in np.argsort(-sims)[:12]}
    return hits,q.tolist()

def scores(query,db):
    import sys,subprocess,json,struct
    if 'onnxruntime' in sys.modules:
        hits,q=public_scores(query)
    else:
        proc=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--query'],
            input=query.encode('utf8'),capture_output=True,check=True,timeout=15)
        hits,q=json.loads(proc.stdout)
    if db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE name='case_embeddings'").fetchone():
        for uid,blob in db.execute('SELECT id,vector FROM case_embeddings WHERE model=?',(MODEL,)):
            hits['p:'+uid]=sum(x*y for x,y in zip(struct.unpack('<512f',blob),q))
    return hits

def save(db,uid,text):
    blob=encode(text).astype('<f4').tobytes()
    db.execute('CREATE TABLE IF NOT EXISTS case_embeddings(id TEXT PRIMARY KEY,model TEXT,vector BLOB)')
    db.execute('INSERT OR REPLACE INTO case_embeddings VALUES(?,?,?)',(uid,MODEL,blob))

def reindex():
    import json
    from experience import connect,case_text
    with connect() as db:
        rows=db.execute("SELECT id,body FROM records WHERE kind='case'").fetchall()
        for uid,body in rows:
            save(db,uid,case_text(json.loads(body)))
        return len(rows)

if __name__=='__main__':
    import sys,json
    if sys.argv[1:]==['--query']:
        print(json.dumps(public_scores(sys.stdin.buffer.read().decode('utf8'))))
    elif sys.argv[1:]==['--reindex']:
        print(reindex())
    else:
        raise SystemExit('Use --reindex to encode local cases')
