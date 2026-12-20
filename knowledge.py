"""Small local concept index, with no audio dependencies."""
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
