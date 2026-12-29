# MuseRelay 0.9.7　局部修订和原生分析

默认仅操作可信本地工程。通过 studio.py、worker、MCP 的统一接口调用。完整 Windows 版带 mr_refine.dll，无需 Rust 或 DAW。其他平台用 native/CMakeLists.txt 构建 mr_refine，复制到 refine.py 旁。独立 muserelay.exe 继续使用原来的便携谱面，不提供这些新命令。

## 保护干声

原谱面首次渲染继续以 0.92 为峰值上限。导出的 score.json 固化 voice_gain。后续必须沿用这份谱面。revise 遇到旧谱会先干声渲染一次找回增益。峰值越界时拒绝写入，不会对全轨再次缩放。不要删除或修改该值绕过保护。手动改动未渲染过的旧 JSON 无法获知原增益。整曲重制另开工程。

普通 revise 保护增益和指定的顶层字段，也支持事件级锁（如 `--lock lead.0`、`--lock lead.0-2`、`--lock lyrics.1`、`--lock expression.0`）、允许改动范围（`--allow 2-5`）与底稿防覆盖摘要校验（`--expected-digest`）。写入前可用 `python studio.py preview-revise 底稿/score.json 修改文件 --allow 2-5` 预演变动事件、时间窗、保护区与需重算依赖，不写入任何文件。严格局部电平修改使用 refine，额外逐样本核对所有选中音符时间窗以外的干声。该保证不延伸到伴奏、总线、混响尾音或 MP3。需要混音时从合格谱面另存完整 render 并复听。

## 实测修改

    python studio.py refine request.json --out 新目录

    {"score":"底稿/score.json","indices":[1,3],"target_dbfs":[-22,-24],"limit_db":4,"method":"direct"}

参数路径相对当前工作目录。索引从 0 开始，1 至 16 个，不重复。每音取中间 60% 左声道 RMS。目标范围 −90 到 0 dBFS，由 Agent 根据听感意图与参考确定，限制调整量 0 到 12 dB，不含 0。先做直接补偿。锁定选区之外内容，包括未指定的中间音符。选中音符的辅音、交叉淡化若越界，保守拒绝。确认辅音提前时可显式设置 pre_ms（默认 0，上限 120），只扩到前一音结束处，实际允许区间记录在 edit_seconds。音频过弱或没有可靠参考时不要盲目补偿。

| method | 用法 |
|---|---|
| direct | 一次计算分贝差，首选 |
| home | 单音，最多八次。可传 response 如 [[-2,-25],[2,-21]]，按局部调整 dB 递增，第二列为测量值。只复用同一声库和相似上下文。 |
| cma | 轻量全协方差搜索，Cholesky 采样，最小化各音电平误差。 |
| evolve | 各组保留最佳值并交叉、扰动。可传 starts_db 二维数组，每行对应一种初始调整，最多八组。 |

后两项 rounds 默认 3，范围 1–12，seed 默认 17。均只调音符力度，不自动改音高、采样、时间或音色。按次回调真实渲染，长谱成本较高。输出 lead.wav、lead.mid、score.json、qc.json 和 refine.json，记录每次分贝调整、误差或拒绝原因。没有更好结果时返回 baseline。pending 仅表示技术候选，不写个人库。核对词义、发音、前后衔接并实际试听，禁止把误差降低当作认可。

## 前后对照判决

    python studio.py judge request.json

    {"baseline":"底稿目录","candidate":"候选目录","goal":{"metric":"flags","direction":"lower"},"loudness":{"section":"lead","peak_limit_dbfs":-0.5}}

比较底稿与候选的 score.json / qc.json（以及可选的 baseline_metrics / candidate_metrics 自定义读数）。只有主目标改善、保护项无退化（默认保护 flags、unused_samples 及各区段 full_scale_samples）、必要读数齐全且响度恢复后不超峰值/目标仍成立，才返回 verdict=technical_candidate；缺读数返回 incomplete，其余返回 revert 并保留 rollback_to 指向底稿。技术候选仍需人工复听，unchecked 始终包含主观听感与个人偏好。

## 无写入分析

    python studio.py music-lab request.json

每次任选一个 JSON。返回建议，由 Agent 决定是否另存应用。

    {"op":"groove","score":"A.json","reference":"B.json","amount":0.35,"beats":4}
    {"op":"clusters","vectors":[[1,0],[0,1],[1,0]],"k":2}
    {"op":"screen","levels":[-38,-29,-18,-22,-25],"width":3}
    {"op":"eq","gap":[[120,0],[1000,2],[8000,0]]}
    {"op":"peak","audio":"lead.wav"}
    {"op":"form","score":"A.json","beats":4,"phrase_bars":4}
    {"op":"deoverlap","score":"A.json","margin_ms":2,"tail_fade_ms":24,"tail_fade_db":-4.5}

groove 将参考的起点偏移和力度按十六分音符拍位迁移，要求已对齐小节起点和相同拍号，beats 为每小节四分音符数。限制重叠，输出 lead 提案。deoverlap 针对 PSOLA 采样引擎（Bank）无前音自动淡出的特性，按 `voice.py` 的辅音提前量公式逐对检测相邻字头叠加撞车（抢字），并输出精确退让至 `t_next - ahead_next - margin_ms` 且带柔和尾音衰减（`tail_fade_ms` / `tail_fade_db`）的 `lead` 与 `expression` 提案（不修改原文件）。clusters 对同维非零特征做球面小批量聚类，采用最远点初始化，不应把聚类标签视为作者或好恶。screen 在等间隔电平序列上按均值与变化量选初筛窗口，返回起始索引。eq 按 44.1 kHz 拟合单个峰值均衡器，输入频率和期望增减分贝，最高 ±6 dB，只诊断不施加。peak 在解码至 44.1 kHz 后进行四倍过采样峰值估计，不是认证计量结果。form 优先按已有谱面的真实小节计算密度、能量、亮度与重复动机（可另附 audio 补充每小节 RMS 与频谱质心），输出中性结构标签 A/B/…，不以响度峰值直接认定副歌。

## 来源

按 Kumi 2b5c35c4ba2d5ee27e957ec6c23a7732f9c90ddd 中 kumi-listening 的 home、cmaes、notes、probes、fit、goal、music/clusters，kumi-agent 的 evolve 和 kumi-media 的 audio/dsp 进行轻量 C++ 重写。保留选用的核心算法，省略 DAW、设备、训练模型及持久化部分，行为不保证与上游数值一致。参考 https://github.com/user1303836/kumi/tree/2b5c35c4ba2d5ee27e957ec6c23a7732f9c90ddd/crates 与 notices/Kumi.md。
