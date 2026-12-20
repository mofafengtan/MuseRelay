# MuseRelay 0.2 社区方法与复测

本版独立编写规则和测试。未分发上游代码、原文、教材、模型或训练数据。下表的编号对应 knowledge.py 检索结果。阈值是本项目的起点，不能作为普遍审美标准。

|编号|审阅材料与许可范围|本地实现与边界|
|---|---|---|
|C|[music-composition-skills](https://github.com/jtydhr88/music-composition-skills/tree/e283141babb8806f2798d5fd2d9e833e75c1bd26/plugins/music-composition/skills) 的 mc-development、mc-arrangement-arch、mc-rhythm-groove。仓库原作 MIT，另见 NOTICE。|八小节种子中，第五小节复用首句前三音，改变节奏与尾部。推进时先收鼓，第四小节减层。摇摆只调伴奏后半拍。导入 MIDI 绕过这些变换。|
|P|[music-evaluate](https://github.com/sb-dev/music-production-skills/blob/aa3933bc87f54a48ec018bb868bf6385b340db22/skills/music-evaluate/SKILL.md)，MIT。|把已确认决定转成逐字段保护，区分测量、风险定位与未听事项。字段相同不能证明依赖文件未变。|
|K|[ai-music-theory](https://github.com/music-comp/ai-music-theory/tree/355893cfe84a764e2994696218471e5008922804) 的 README 与许可说明。原生概念卡 CC0，服务和外部教材另有条款。|采用概念和关联检索思路。八个本地概念只展开一跳，相关项供参考，只有直接命中才驱动种子。未接入外部图谱或向量模型。|
|D|[daredemo_otomad](https://github.com/sr2mg/daredemo_otomad/tree/bc2625e5890cad3c311b8eae3fb7cb37cd90ebac/otomad) 的 fuwari.py 与 align.py。未见仓库根许可，仅参考问题定义。|明确字序优先。字多时对半切最长音，每段至少 80 ms。字少时保留转音，超过 45 ms 的间隔强制分句。未引入日语对齐模型。元音拉伸检查沿用 0.1。|

## 运行

在本目录用 Python 3.11–3.13 和 uv 运行以下命令。已有依赖时可用对应 Python 替换 uv run --frozen python。测试使用临时目录、程序合成元音和 MIDI。首次安装依赖可能联网。测试本身不访问网络。

    uv run --frozen python -m unittest discover -v
    uv run --frozen python studio.py guide "主题散，高潮需要推进"
    uv run --frozen python studio.py create "夜里 先静后燃 主题回归 120 bpm" --out demo01

## 听感回归题

每次更新固定一份底稿，另存候选。先开放试听，再核对下表。以相同响度随机交换 A/B，记录文件、秒数、哪版更好或无差异、理由和无法判断项。不要求用户逐题复核。没有音频输入就留空，不能把自动化通过折算为听感分。

|口语任务|应保留|重点听什么|
|---|---|---|
|像夜里骑车，前面收着，后面冲起来|120 BPM、八小节|约 6–10 秒进入后半段的推进和留白|
|主题再回来一次，别照抄|开头动机|比较第 1 和第 5 小节，能认出但有变化|
|伴奏有点摇摆，人唱的别动|主旋律每个起点|踩镲与分解和弦是否一起松动，正拍是否稳定|
|这句唱顺一点，不要吞字|给定字序及句末|短字连发、转音是否重复字头，停顿处有无跨句拖音|
|只把主唱退后一点|干声、伴奏和旋律|等响听整体平衡，再按原增益检查主唱电平|

自动化覆盖见 test_flow.py 和 test_regression.py。当前不涵盖长曲听感、真实多角色演唱或任意自然语言的正确理解。新增案例时使用可再分发素材，保留失败条件和基准版本。
