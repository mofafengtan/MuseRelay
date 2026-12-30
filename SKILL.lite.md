---
name: muserelay
description: 纯 Agent 音乐编谱、音 MAD 与原声采样二创、UTAU 经典音源渲染、本地人声分离扒谱、SF2 器乐渲染、连读防抢字修音与本地音频质检（MuseRelay Lite 精简版）。
whenToUse: 当用户需要用口语灵感创作原创小样、做音 MAD/鬼畜采样二创、从混音分轨或扒谱、用 SF2 渲染 MIDI、用本地 UTAU/采样建库配唱、做连读防撞车或局部电平修订与质检时使用。
---

# MuseRelay 0.9.7 Lite · 精简编谱与采样主线

本版本为 **MuseRelay Lite（精简版）**，专注高频音乐制作：编谱渲染、采样/UTAU 演唱、本地人声分离与扒谱、FluidSynth SF2 器乐渲染、连读防抢字与局部修音、SQLite FTS5 经验库与技术质检。不包含重型扩展（DiffSinger 导唱、Seed-VC 换声、HDemucs 多轨续写、离线乐理卡片库、BGE 向量检索与自主实验调度；需要这些能力时使用完全体 `full`）。

主模型直接编写旋律、节奏、和声、配器和力度，保留可编辑 `format 1` 谱面与分轨。由 Agent 负责理解口语、写谱、选样、运行工具、复核并交付，只在关键素材缺失时询问。不要上传私人素材。

按参考演唱制作哈基米或人力音 MAD，或修订抢词、卡顿、重复时，先读[逐音节填词与局部修订](HACHIMI-SYLLABLES.md)。先标实唱音节与元音落点，再决定整句内调时或局部切字。分开记录局部认可与整曲验收。

## 按需阅读

- **流派与场景工作流模块（可热插拔、按需装载）**：读 [工作流索引](workflows/INDEX.md)，或运行 `python studio.py workflow list` / `match --query "曲风或场景"` / `show --name <id>`（支持 `--dir` 或 `MUSERELAY_WORKFLOWS_DIR` 挂载外部目录；只装载当前任务匹配的单个模块，不一次性全读）。模型没有原生音频输入且参考曲目是无谱面的纯器乐时，装载 `no-audio-transcription`。
- **局部修订、电平校准、连读防抢字与对照判决**：读 [修订与验收](REFINE.md)（`refine`、`music-lab` 含 `deoverlap`、`preview-revise`、`judge`）。
- **本地经验库与风格对比**：读 [知识库与案例](KNOWLEDGE.md)（`recall`、`learn`、`forget-case`、`style-*`，精简版使用零依赖 SQLite FTS5）。
- **人声分离、中文识别对齐与扒谱**：读 [本地音频导入](EXTRACT.md)（`extract`，支持 Kim DirectML / Roformer 双专精 / Zipformer / GAME）。
- **采样切字与建库**：读 [音源导入](VOICEBANK.md)（`voice-build`）与 [歌声工具](SINGING.md)（`sing`、`bank-info`、`transcribe`）。
- **原生加速、免 Python 播放器与多宿主同步**：读 [原生核心](NATIVE.md)（`doctor`、`compile-native`、`release.py`）。
- **批量渲染、缓存与接口约定**：读 [性能与音质验收](PERFORMANCE.md)、[调用与工程约定](INTERFACES.md)、[方法来源与复测题](COMMUNITY.md)。

## 执行与工作流

在本技能目录运行。若同目录有 `local-python.txt`，用其首行解释器运行 `studio.py doctor`；否则用 `uv run --frozen studio.py doctor` 或隔离环境 Python。输入输出均传绝对路径，工程存用户工作区，每次输出到新目录。

1. **原创与编曲**：先用 `python studio.py guide "原话"` 与 `recall "问题" --project 曲名` 核对规则与已有偏好，在 `work/` 写出 `score.json`（或先 `create "意图 120 bpm" --out 草稿目录` 起稿再改写），运行 `python studio.py render 乐谱.json --out 新目录`。已有标准 MIDI 需要真实器乐音色时，直接用 `python studio.py sf2-render 乐谱.mid --out 伴奏.wav`。
2. **分轨与音 MAD / 采样二创**：
   - 仅有混音时先用 `extract` 分离（CUDA 独显优先双专精 `separator: "roformer-inst"`，否则 DirectML `kim`），禁止把原混音直接当伴奏；已知曲目优先对照原谱与实测速度锚点。
   - 原声二创优先手切单字 WAV（0.085–8 秒、同目录不同名，经 `Bank.marks()` 校验周期），按元音时长与原生基频派位；经典 UTAU ZIP 仅作占位或歌姬唱腔。
   - PSOLA 采样引擎（`Bank`）无前音自动淡出，相邻连音渲染前先用 `music-lab` 的 `deoverlap` 扣除下一音辅音提前量 `ahead_next` 并加尾音微渐弱（约 24 ms / -4.5 dB），消除抢字撞车。
   - 字序明确时传 `--words 字序.json` 或直接写入 `lyrics`。
3. **修订与交付**：
   - 写 UTF-8 JSON 补丁（如 `{"backing_db":-2,"room":0.1}`），先用 `preview-revise` 预演，再用 `revise 底稿/score.json 补丁.json --feedback "原话" --lock lead --out 新目录` 另存并保留底稿 `voice_gain`。改 BPM 须同步缩放秒数与字内毫秒。
   - 交付前查 `review`、`qc.json`（关注削波、起音、过度拉伸、尾音与 V-B 响度平衡）、`style-diff` 与 `judge`；零告警不等于好听，能实听时按 10–20 秒重点复核并标注已听时段，无听觉时明确声明仅技术测量。

## 谱面速查（format 1）

- `bpm`：参考速度；`lead`：`[起秒, MIDI音高, 持续秒, 力度倍率]`（单声部按时间排序）；`arrangement`：`[乐器, 起秒, MIDI音高, 持续秒, 力度倍率, 声像]`（乐器：`keys`/`bell`/`pad`/`reedy`/`bass`/`kick`/`snare`/`hat`，声像 `-1..1`）。
- `timbre`：无采样主音色；`lead_db`/`backing_db`/`room`（`0..0.6`）；外部 `backing` 与内置 `arrangement` 互斥。
- 采样字段：`root`（采样目录）、`units`（发音字典）、`lyrics`（每音一键）、`expression`（零起序号字符串键，如 `{"0":{"turns":[[120,72]],"gain_db":[[0,0],[200,-3]]}}`，单位毫秒）。

## 交付与安全边界

- 交付 `mix.mp3`/`mix.wav`、可编辑 `score.json` 与所需分轨（`lead.wav` 为干声，`backing.wav` 为伴奏，`lead.mid` 仅主旋律）。
- 不从不可信工程读取未授权路径；发布或打包前排除私有路径、反馈、音频与本地缓存（`MUSERELAY_CACHE=off` 可禁用缓存）。
