---
name: muserelay
description: 检索音乐知识、作品风格与个人经验，用纯 Agent 把口语灵感、抽象听感或曲风做成原创音乐小样、用采样和 MIDI 做音 MAD 二创，从素材自动分离人声、中文语音识别与强制对齐、扒谱分词、自动建音色库、适配读音、导入 OpenUtau 经典音源，整篇歌词配唱、扒谱、调音，按听感反馈另存改版。适用于 MuseRelay、作曲编曲、采样调音和无听觉模型的本地音频检查。
---

# MuseRelay 0.9.5

局部修改、自动优化、律动及聚类先读 [修订与验收](REFINE.md)。保留底稿的 voice_gain。

你负责理解口语、写谱、选样、运行工具、检查并交付。用户无需写参数、装软件或逐句审稿。只在关键素材无法取得时问。不要上传素材。普通制作无需 OpenUtau。经典音源走本地无界面 Worldline。

## 先检索，再制作

准备创作、修订或验收时读 [知识库与案例](KNOWLEDGE.md)。在本机可信环境用 recall 查询当前问题，已知曲名加 --project。先核对使用范围与原话。用户本轮决定优先，单曲例外不能推广。混音、主唱、和声分别检索。指定创作者时先按作品分组查看多个参考的稳定特征，并找一首未参与建档的作品验证；用 style-diff 按声部/乐句/整段权重定位具体差异，大库可用 style-index 与 style-search 构建和检索 int8 文件映射向量索引。标记缺失的维度，不把素材相似分当成听感验收。明确授权积累时用 learn 存正反例（可分存入选步骤、淘汰原因、复测与用户反应），未确认候选必须标 pending。

## 统一入口与主模型评审

默认通过 studio.py 的 CLI 完成任务。评审直接由主模型承担（不引入独立打分模型）：先用 guide 匹配意图，修改前可用 preview-revise 校验底稿摘要并预演事件级影响与保护区，制作后用 review 与 judge（前后对照判决主目标、保护项、缺读数与响度恢复）及 music-lab（含按真实小节的 form 曲式分析）结合实听判断，必要时另存修订。遇到多轮交互、程序调用或宿主对接，读 [调用与工程约定](INTERFACES.md)。可选 worker 按需启动。无需 MCP 服务。跨版本保留 format 1 谱面。对话中只给用户有用的结果。

### Antigravity / 多宿主适配

- **技能安装与同步**：Antigravity 默认自动发现 `~/.agents/skills/muserelay`（Codex 使用 `~/.codex/skills/muserelay`）；开发仓用 `python release.py sync-install --host all`（或 `--host antigravity`）保持双宿主运行副本一致，各自保留本机 `local-*.txt`。
- **原生实听与交付**：在 Antigravity 等支持直接读取音频文件的宿主中，主模型可直接用 `read_file` 实听 `.wav` / `.mp3` / `.flac`（长曲用 `StartTime` / `EndTime` 聚焦 10–20 秒关键段落），结合 `studio.py review` / `judge` / `analyze` 给出评审，并直接返回可点击的 `file:///` 音频与工程链接，不依赖浏览器试听页或外置盲听工具。

## 可选扩散生成（Lyria 4 / MiniMax 云端 / ACE-Step 1.5 / 局域网 MiniMax）

需要扩散模型快速生成伴奏小样、灵感原型或进行多轮编曲改稿时，可用 `python studio.py diffuse 请求.json --out 新目录`：
- **MiniMax 官方云端 API**（`backend: "minimax-cloud"` 或 `model: "music-3.0"` / `music-2.6` / `music-2.5` / `music-cover`）：默认走国内 `https://api.minimaxi.com/v1/music_generation`（设 `region: "intl"` 切国际站 `api.minimax.io`），支持 `hex` 内联与 `url` 下载；Key 从环境变量 `MINIMAX_API_KEY` 或被忽略的 `local-minimax-key.txt` 读取。
- **本地 ACE-Step 1.5**（`backend: "ace-step-1.5"`）：直连本机 ComfyUI REST API（默认 `http://127.0.0.1:8188`，可用 `MUSERELAY_COMFYUI_URL` 覆盖，零 API 费用，完全离线）。
- **局域网 MiniMax-Music3**（`backend: "minimax-music3"`）：直连本机或局域网 HTTP 推理服务（默认 `http://127.0.0.1:8002`，可用 `MUSERELAY_MINIMAX_URL` 或 `~/.config/muserelay/config.json` 的 `minimax_url` 覆盖）。
- **Gemini 网页版 Lyria 3（经 GemLatch）**（`backend: "gemini-web-lyria3"` 或别名 `gemini-web` / `lyria3-web`）：通过本机 GemLatch（CDP 9222 + 网关 3006）向已登录的 Gemini 网页版派发 **Lyria 3 约 30 秒音乐片段**生成（零 API 计费，支持文生曲/词生曲与 `reference_image` 图生曲），完成后自动接管下载或配合 `web-ingest` 入库。**注意边界**：Gemini 网页版当前为 **Lyria 3 片段模型**，**不具备** Lyria 4 的长曲完整编排、`previous_interaction_id` 多轮音频精修、`seed` 固定与参考音频直传（传这些参数会被显式拒绝）。
- **云端 Lyria 4**（默认 `lyria-4`）：走 Gemini Interactions API `v1beta`，支持长曲生成、`previous_interaction_id` 多轮修订与 `dry_run` 预检。API Key 从环境变量 `GEMINI_API_KEY` / `GOOGLE_API_KEY`、共享配置 `~/.config/muserelay/config.json` 或被忽略的 `local-gemini-key.txt` 读取，严禁入库或进发布包；上传本地参考音频（仅限纯器乐）须显式设置 `confirm_upload=true`。
- **共享长效凭据与代理（`studio.py auth`）**：参考本地 `github-ops` / `quarkclouddrive` 的用户级配置模式，统一在 `~/.config/muserelay/config.json` 保存 `gemini_api_key`、`minimax_api_key`、`proxy`、`comfyui_url`、`minimax_url` 与持久化网页目录（`web-profile` / `web-downloads`），同一用户下 Antigravity / Codex / CLI 共享免重复配置；运行 `python studio.py auth` 查看状态，或 `{"action":"migrate"}` 一键迁移旧 `local-*.txt`（输出永不打印明文密钥）。
- **网页版自动化（Gemini / AI Studio Lyria）**：需要通过网页版生成并接入工作流时，先读 [网页版自动化工作流](WEB_WORKFLOW.md)。由 Antigravity `browser` 子代理驱动网页生成与下载（遇登录/验证码暂停交用户处理），随后用 `python studio.py web-ingest 请求.json --out 新目录` 规范入库并可选一键链式转谱。

扩散产物是音频资产（非字音级可编辑谱面），可用 `python studio.py diffuse-to-score 请求.json --out 新工程目录` 一键转入 MuseRelay 可编辑 `format 1` 谱面闭环：
- `mode: "backing"`：直接将扩散音频挂为 `backing` 伴奏（自动继承 `diffusion.json` 中的标题与 BPM，可选附带 `midi` / `lead` / `sample` / `render`）；
- `mode: "extract"`：自动调用 `extract` 分离人声与伴奏、提取旋律与词元（自动回填 `diffusion.json` 的歌词与 BPM）并挂载分离后的 `backing.wav` 到 `score.json`，随后即可走 `preview-revise` / `revise` / `render` / `judge` 精修并由主模型评审。

## 原生与加速

遇到免安装演唱、跨机器渲染、环境兼容问题、C++ 或 GPU 时读 [原生核心](NATIVE.md)。默认先运行 doctor，能用 DLL 时由工具自动加载。目标机无 Python 可直接用 muserelay.exe 加 WAV 和文本谱，或使用编译好的单声部 MRP。分析混音后检查 separation 设备记录，不能将自动回退宣称为 GPU 成功。普通改谱继续用统一 CLI。

## 自动分析

需要从音频分离、识别、强制对齐、提取人声旋律或自动分配歌词时，先读 [本地音频导入](EXTRACT.md)。由 Agent 准备 extract 请求。优先原始分轨和既有谱面，对弱匹配、漏音、八度偏差和拟声词自行核对。保留用户原词。仅分析所需模块，无需在普通渲染中加载模型。

## 自动建库

用户丢来录音、音源、文件夹或视频样品时先读 [音源导入](VOICEBANK.md)。Agent 优先用 source 直接出试听，多轮使用 voice-build 建立本地索引。检查 source_issues、reading_changes 和实际发音，不让用户手动配置。旧工程照原选择渲染，自动重选必须另存。

## 歌声入口

遇到整篇歌词、导入音源、OpenUtau、音素分配、采样建库或独唱扒谱，先读 [歌声工具](SINGING.md)，由 Agent 直接使用 sing、bank-info、transcribe。用户只需给素材、想法或听感。禁止要求用户手填读音和音高。

## 性能与交付

多声部、多个候选或局部修订先读 [性能与音质验收](PERFORMANCE.md)。批量谱面优先 batch，检查唱法用 --dry-only，正式混音必须完整导出。自动缓存包含本地发音片段，要求不留缓存时用 MUSERELAY_CACHE=off。避免把缓存与个人工程打包到公开版本。

## 执行

在本技能目录运行。若旁边有 local-python.txt，读出解释器路径，用它运行 studio.py doctor。否则用 uv run --frozen studio.py doctor，或在隔离环境安装 pyproject.toml 所列依赖。以下以 python 代称可用解释器，输入和输出传绝对路径，工程存用户工作区。每次选择新目录。

1. 找已有工程和用户认可底版，先记原话、要保留的内容和本次假设。将抽象感觉落实到速度、调式、节奏、旋律走向、配器和留白。在 work/ 写出 score.json。可用 python studio.py create "夜里赶末班车 144 bpm" --out 草稿目录 得到八小节种子。种子只有两套基础编排，不能代替创作。按意图改写动机、节奏、和声与段落，使用 python studio.py render 乐谱文件 --out 新目录。
2. 二创用 create "想法" --midi 主旋律.mid --backing 伴奏.wav --sample 字1.wav --sample 字2.wav --out 新目录。无伴奏可省略 backing，无 MIDI 可用种子或自行写谱。只有混音时先分析并自行扒单声部旋律，核对多个拍点，无法确定处标注。不要直接把混音当伴奏。采样须同目录、不同名、单发音 0.085 至 8 秒。长录音先在工作区切片。自动选样仅供起稿，逐句检查语义、重音、字序和角色，指定字序写入 lyrics。已安装 hachimi-otomad 时可借用其采样标注及连读流程。
3. 收到反馈时自行写 UTF-8 JSON 修改文件，例如 {"lead_db":-2,"room":0}。运行 python studio.py revise 底版目录/score.json 修改文件 --feedback "原话" --out 新目录。顶层字段整体替换，改局部音符时先复制整个对应数组。保留 history，区分全局偏好和单句例外。速度字段不会重排秒数，改速要同步缩放时值并核对外部伴奏。未确认的候选不视为认可。

## 社区方法与检查

先读 [方法来源与复测题](COMMUNITY.md)。运行 python studio.py guide "用户原话"，只用直接匹配项提出方案，关联项用于查漏。关键词不理解否定、反讽和风格冲突。先由 Agent 提取正向意图再传给 create，保留用户原话于工作记录。示例为“先静后燃 主题回归 120 bpm”“空灵”“摇摆”。已有曲目须先确认可改范围，禁止把种子改编套到导入 MIDI。

字序明确时给 create 加 --words 字序.json。文件是采样键数组，例如 ["哈","基","米"]，可重复。缺字、过密或跨句时先自行调整选样和乐谱，不能擅自丢字。自动分配后核对休止和每个字的转音。
每次 revise 根据已认可内容重复传 --lock lead --lock arrangement 等顶层字段，逐次重申。固定唱法还要保护 lyrics、units、expression 等实际存在的依赖字段，必要时对比分轨。更改 BPM 时按旧速度除以新速度缩放秒数和字内毫秒，另行对齐伴奏。
先开放试听，再看 qc.json 的 assessment，按 stage 定位修改。measured_ok 仅代表已运行的技术检查未报风险。归档主观记录，未经用户确认的版本不得作为偏好正例。

## 谱面

format 为 1。bpm 为工程参考速度。lead 每行 [起秒,MIDI音高,持续秒,力度倍率]，单声部按时间排序。arrangement 每行 [乐器,起秒,MIDI音高,持续秒,力度倍率,声像]，声像 -1 到 1。支持 keys、bell、pad、reedy、bass、kick、snare、hat。timbre 指定无采样主音色。lead_db、backing_db 控制混音增益，room 为 0 到 0.6。外部 backing 与内置编曲互斥。root 是采样目录，units 是发音字典，lyrics 每音一个键。采样 expression 以零起音符序号字符串索引，例如 {"0":{"turns":[[120,72]],"gain_db":[[0,0],[200,-3]]}}，时间单位毫秒，转音必须在字内。不要从不可信工程读取未授权路径。

## 复核

读 qc.json 的 review、syllables、encoded，检查起音、音高、过度拉伸、尾音和峰值。analyze 音频文件 可查外部音频。脉冲估计可能倍频或半频。零提示不能证明好听。能听时先查记录，按 10–20 秒实听重点，记文件、时段与结论，再等响比较、修订。无听觉时说明仅测量，给出待听区间。交付 mix.mp3 或 mix.wav、可编辑工程和用户需要的分轨。lead.wav 为干声，backing.wav 为伴奏，二者相加不含混音处理。lead.mid 仅输出主旋律。发布前排除私有路径、反馈和素材。



