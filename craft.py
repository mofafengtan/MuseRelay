"""Score operations. Compatibility exports for 0.4 callers."""
from knowledge import RULES, lookup
from evaluation import assess

def arrange(cfg):
    intent={r['id'] for r in lookup(cfg['idea']) if r['direct']}
    if not intent & {'arc','space','motif','shuffle'}:
        return
    def bar(t):
        return int(round((t-.12)*cfg['bpm']/60,4)//4)
    if intent & {'arc','motif'}:
        lead=cfg['lead']
        theme=[e for e in lead if bar(e[0])==0]
        reply=[e for e in lead if bar(e[0])==4]
        for src,dst in zip(theme[:3],reply):
            dst[1]=src[1]
        # Reprise on a different rhythm, with the original closing contour.
        reply[-1][3]*=1.1
    kept=[]
    for row in cfg['arrangement']:
        inst,t,*_=row
        b=bar(t)
        sparse=('space' in intent and ('arc' not in intent or b<4))
        if sparse and (inst in ('hat','snare','kick') or
                       (inst=='keys' and round((t-.12)*cfg['bpm']/30)%4)):
            continue
        if 'arc' in intent and b<4:
            if (b<2 and inst in ('hat','snare','kick')) or (b==3 and inst in ('hat','keys')):
                continue
            row[4]*=.72
        if 'shuffle' in intent and inst in ('hat','keys'):
            phase=((t-.12)*cfg['bpm']/60)%1
            if abs(phase-.5)<.001:
                row[1]=round(t+10/cfg['bpm'],6)
                row[3]=round(row[3]*.8,6)
        kept.append(row)
    cfg['arrangement']=kept

def fit_words(cfg,words):
    """Explicit sequence only. Split long notes, sustain a syllable across extra notes."""
    if not isinstance(words,list) or not words or any(w not in cfg.get('units',{}) for w in words):
        raise ValueError('字序须为已标注采样键的非空 JSON 数组')
    if cfg.get('expression'):
        raise ValueError('已有逐字表情，禁止自动重排')
    notes=[list(e) for e in cfg['lead']]
    while len(notes)<len(words):
        i=max(range(len(notes)),key=lambda j:notes[j][2])
        t,n,d,v=notes[i]
        if d<.16:
            raise ValueError('发音过密，不能在保留句长时容纳全部字')
        notes[i:i+1]=[[t,n,d/2,v],[t+d/2,n,d/2,v]]
    # Do not join across a rest. Larger gaps are mandatory boundaries.
    cuts={i for i in range(1,len(notes))
          if notes[i][0]-notes[i-1][0]-notes[i-1][2]>.045}
    if len(cuts)>=len(words):
        raise ValueError('字数少于独立短句数，请分句指定字序')
    while len(cuts)<len(words)-1:
        edges=[0,*sorted(cuts),len(notes)]
        left,right=max(zip(edges,edges[1:]),key=lambda pair:pair[1]-pair[0])
        cuts.add((left+right)//2)
    bounds=[0,*sorted(cuts),len(notes)]
    lead=[]; expr={}
    for j,(a,b) in enumerate(zip(bounds,bounds[1:])):
        t,n,_,v=notes[a]
        end=notes[b-1][0]+notes[b-1][2]
        lead.append([t,n,end-t,v])
        if b>a+1:
            expr[str(j)]={'turns':[[round((e[0]-t)*1000),e[1]] for e in notes[a+1:b]]}
    cfg.update(lead=lead,lyrics=words,expression=expr)
