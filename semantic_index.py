"""Build the public BGE index only. Never loads the user's SQLite database."""
import json
from pathlib import Path
import sys

def documents():
    import theory,knowledge
    data={}
    for key,(title,summary,_) in theory.cards().items():
        tags=" ".join(a for a,b in theory.TERMS.items() if b==key)
        data["t:"+key]=(tags+" "+title+" "+summary).strip()
    for key,(tags,_,action,_) in knowledge.RULES.items():
        data["g:"+key]=" ".join(tags+[action])
    return data

def install():
    import numpy as np
    from semantic import root
    data=documents()
    if list(data.values())!=json.loads(Path("texts.json").read_text(encoding="utf8")):
        raise ValueError("Public corpus mismatch")
    v=np.load("vectors.npy",allow_pickle=False)
    if v.shape!=(len(data),512) or not np.allclose(np.linalg.norm(v,axis=1),1,atol=1e-5):
        raise ValueError("Invalid BGE vectors")
    tmp=root()/"index.tmp.npz"
    np.savez(tmp,names=list(data),vectors=v)
    tmp.replace(root()/"index.npz")

if __name__=="__main__":
    if sys.argv[1:]==["export"]:
        Path("texts.json").write_text(json.dumps(list(documents().values())),encoding="utf8")
    elif sys.argv[1:]==["install"]:
        install()
    else:
        raise SystemExit("Use export or install in a dedicated workspace")
