"""Small local concept index, with no audio dependencies."""
# concept -> intent cues, related concepts, actionable check, source key
RULES = {
    "link": (["断句","衔接","生硬","僵硬","连不上"], ["words","stretch"], "先试连续原短语，只在元音内部变速，核对前后句落点。", "D"),
    "attack": (["电流","抢字","辅音","咬字","拖拍"], ["stretch","verify"], "先测辅音和元音起点，再局部换样或调整周期，保留未改字。", "P"),
    "identity": (["音色","像谁","作者","风格","曲风"], ["motif","arc"], "同角色分轨与同段落对照。先区分编曲与人声，再用未参与建档的作品复核。", "K"),
    "chorus": (["副歌","记忆点","钩子"], ["arc","motif"], "先辨认钩子的节奏和轮廓。副歌前让一件乐器退场，回归时保留动机并扩展音区。", "C"),
    "vocal": (["唱法","滑音","音高线","颤音"], ["attack","verify"], "比对进入音、稳定元音、收尾三个阶段，短字保留清晰字头，滑音只在目标位置试。", "C"),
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
