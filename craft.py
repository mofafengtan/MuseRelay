"""Project-local arranging, ordered articulation and evidence checks."""
from collections import Counter

# concept -> intent cues, related concepts, actionable check, source key
RULES = {
    "shuffle": (["摇摆","三连感","shuffle","swing"], ["space"], "将分解和弦和踩镲后半拍移向三连音末位，保持正拍。", "C"),
    "motif": (["散","记不住","主题","动机","回归"], ["arc"], "保留主题前三音，再改变尾部落点。", "C"),
    "arc": (["推进","渐强","高潮","层次","爆发","先静后燃"], ["motif","space"], "比较前后段配器，在进入高潮前留空。", "C"),
    "space": (["空灵","克制","留白","安静","稀疏","极简"], ["arc"], "先减打击乐和分解和弦，保留低音落点。", "C"),
    "words": (["字序","歌词","抢字","漏字","填词","连读"], ["stretch"], "先锁字序，再为长音分配发音，核对句末。", "D"),
    "stretch": (["电流","发麻","拉伸","拖音"], ["words"], "对照元音可用时长，优先换同字长元音。", "D"),
    "preserve": (["保留","只改","别动","原版"], ["verify"], "锁定已认可字段，复核修改前后差异。", "P"),
    "verify": (["验收","比较","导出"], ["preserve"], "分开记录测量、主观判断和未验证事项。", "P"),
}

def lookup(text):
    direct=[k for k,(tags,*_) in RULES.items() if k in text.lower().split() or any(t in text for t in tags)]
    related=[r for k in direct for r in RULES[k][1]]
    return [dict(id=k,direct=k in direct,action=RULES[k][2],source=RULES[k][3])
            for k in dict.fromkeys(direct+related)]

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

def assess(cfg,report):
    counts=Counter(r[1] for r in report['review'])
    findings=[dict(kind=k,count=v,stage='export' if k.startswith('mp3') else 'voice')
              for k,v in counts.items()]
    if report['encoded']['full_scale_samples'] and not counts['mp3_peak_overload']:
        findings.append(dict(kind='full_scale',stage='export'))
    if cfg.get('units'):
        unused=sorted(set(cfg['units'])-set(cfg['lyrics']))
        if unused:
            findings.append(dict(kind='unused_samples',keys=unused,stage='lyrics'))
    return dict(status='review' if findings else 'measured_ok',findings=findings,
                evidence=['score','rendered PCM','decoded MP3'],
                unchecked=['听感与意图匹配','可懂度','个人偏好'])
