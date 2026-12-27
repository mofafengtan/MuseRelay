# 编谱前检索与谱后检查

主解释器运行 python studio.py theory brief.json --out plan 。brief.json 例如
{"intent":"钢琴 模进 动机发展 属七和弦 终止式","theory":{"melody":"lead","voices":["bass","lead"],"strict":true,"tonic_pc":0,"mode":"major","bass":"bass","pac":true,"v7":[["lead",6]],"editable":["lead"],"locks":["lead.0"]}}。
先打开 plan/plan.json 核对概念定义、来源和适用性。编谱前选择目标并记录想保留的例外。以相同 intent 和 theory 写谱，使用 tracks 对象（各轨 [起秒,MIDI音高,持续秒,力度]）或 format 1 的 lead。按起音排序。把同时发声的复调拆成独立声部再检查。不要将尾部音符自动认定为终止。

- python studio.py theory check.json --out reviewed 。check.json 示例 {"action":"repair","score":"draft.json","plan":"plan/plan.json"}。audit 仅报告，repair 将候选 score.json 和 review.json 另存。计划不符即中止，未指定 editable 不改音。locks 用轨名.零基索引；本命令不继承其他命令的锁。涉及歌词、采样、装饰音、受保护区应保持只读，使用原有 revise 再编辑。不会改 vocals、drums。调整最多两个半音；不新引入规则位置且问题集合严格缩小才留用。按顺序尝试，不能代替全局优化。
- voices 是两个单声部，比较同毫秒起音。strict 启用 music21 的平行五八度判定，按 requirements-score.txt 安装。v7 是标出的 [声部,属七音符序号]，检查紧随的下一个音，严格解决仅用于已确认的连接。pac 仅检查低音末两音与旋律落点，不验证完整和弦与转位。tonic_pc 用 C=0 至 B=11。
- sequence 为 [原型起始索引,回答起始索引,音符数,调内级数偏移]，scale 为七个音级。motif_notes 默认为4，检测开头两组音高和相对起音是否原样重复。fragment 指定 [前窗起秒,后窗起秒]，比较等长窗口密度，仅提出建议。重复、交叉、平行和节奏密度不自动修改。
- parts-prepare 产生 theory-plan.json，parts-render 在评审报告中附 theory；create 在生成前生成检索计划，普通渲染在 theory-review.json 留档。自动种子仍按原算法生成。完整流程由 Agent 阅读卡片、决策、写谱、执行 repair、复听。新建候选不要覆盖底稿，不将诊断数当作音乐品质。

## 来源与索引

Duncan McGreggor 的 [ai-music-theory](https://github.com/music-comp/ai-music-theory/tree/355893cfe84a764e2994696218471e5008922804) 原创概念卡按 CC0 使用。仅提取卡名、首段摘要（最多700字符）、别名与关联词，不包含教材或上游服务代码。用 python build_theory.py 固定提交的源码.zip 可重建。中文采用人工同义词映射；英文用标题与标签词项匹配。所有卡可检索，只有少量目标由人工转成可执行检查。参考 [music21](https://music21.org/music21docs/moduleReference/moduleVoiceLeading.html) 的声部分析与 [Open Music Theory](https://viva.pressbooks.pub/openmusictheory/) 的乐句构造方法。