---
name: muserelay
description: 检索音乐知识、作品风格与个人经验，用纯 Agent 把口语灵感、抽象听感或曲风做成原创音乐小样、用采样和 MIDI 做音 MAD 二创，从素材自动分离人声、中文语音识别与强制对齐、扒谱分词、自动建音色库、适配读音、导入 OpenUtau 经典音源，整篇歌词配唱、扒谱、调音，按听感反馈另存改版。适用于 MuseRelay、作曲编曲、采样调音和无听觉模型的本地音频检查。
---

# MuseRelay 0.9.7

局部修改、自动优化、律动及聚类先读 [修订与验收](REFINE.md)。保留底稿的 voice_gain。

你负责理解口语、写谱、选样、运行工具、检查并交付。用户无需写参数、装软件或逐句审稿。只在关键素材无法取得时问。不要上传素材。普通制作无需 OpenUtau。经典音源走本地无界面 Worldline。

## 先检索，再制作

准备创作、修订或验收时读 [知识库与案例](KNOWLEDGE.md)。在本机可信环境用 recall 查询当前问题，已知曲名加 --project。先核对使用范围与原话。用户本轮决定优先，单曲例外不能推广。混音、主唱、和声分别检索。指定创作者时先按作品分组查看多个参考的稳定特征，并找一首未参与建档的作品验证；用 style-diff 按声部/乐句/整段权重定位具体差异，大库可用 style-index 与 style-search 构建和检索 int8 文件映射向量索引。标记缺失的维度，不把素材相似分当成听感验收。明确授权积累时用 learn 存正反例（可分存入选步骤、淘汰原因、复测与用户反应），未确认候选必须标 pending。

## 生成模型的选路与验收

先写明本次音乐目标、不可改的时间段与声部、允许变化的内容。按实际传给后端的条件选路。每次生成后保留独立底稿与来源关系，不让被淘汰的候选成为下一轮默认参考。

- 从零找表演时，用文字生成完整乐段，实听挑选后冻结录音与对应状态。时间码、音名和时长都作为待核对目标。必须精确的音符、落字和入拍在可编辑轨上制作。
- 已有 Lyria 4 底稿需要延长时，优先从同一份已选状态分支。对照原版最后两个乐句，测实际开始变化的位置。返回音频可能包含整首并重写尾部，不能整段追加或只按旧文件长度截取。若保护区不能变，在副本中找合适的后段接入点，保护区从原轨回填，接不住就淘汰。
- 外部纯器乐需要沿谱编配时，经明确上传授权后才用 reference_audio 直接编配或扩展，写明沿用现有时间线。风格参考仅用于另起作品。带人声的混音不可直接用作 Lyria 4 上传输入。没有授权或同源状态时先用本地分轨。引导轨也需要核对音符，不能承诺逐音复现。
- 局部换乐器或修过门时，从冻结底稿指定时间窗，每次一个主要目标。对齐后比对窗前、窗内、窗后，听两个边界。只取需要的区域，回填未改区。加声部时至少听首、中、尾，验证新层是否持续，不能把返回的整段混音当作独立分轨。
- 验收顺序为可解码、有效音乐时长与静音、对齐和保护区、音乐目标、跨边界实听。估计时延后分窗比较，低能量段另查停顿。波形相关高只能提示原信号保留。分别记录请求时长与实长、实际入拍、旋律复现、目标声部覆盖、采用区间和拒绝原因。严格总长由本地时间线控制。未通过时先更换控制方式，避免在相同条件下反复生成。

## 用已有音频续写

先确定要延续的内容。用户说“续写”时，默认保持同一作品的听感并写出新的乐句。区分新写乐句、原素材重编、独立风格小样。只换序、循环或回放的版本标为重编。测试工具与作品验收分开记录。

1. 先听末句及前面对应的一句，分辨谁在唱或奏、唱到哪个字、呼吸和尾响在哪里，记录最后几个实际起音、低音走向、和声悬念与待回答的动机。检查渐慢、弱起、延音和半句截断。全曲 BPM、调性估计和自动小节线只作线索。保留原件，默认完整保留用户片段。若需提前剪入，先在副本试接，记录受影响的词与时间。
2. 由主模型决定下一句如何回应上一句，写出可检查的节奏、音高、和声、歌词落字及配器进退，标清哪些来自原件、哪些新写。用可信分轨、已给音源、采样、谱面或时间线落实需要精确控制的部分。先做接点加一问一答的短样。缺同声源时，优先试原件内可用的器乐应答，说明续唱缺口。合成占位音只供审谱。
3. 扩散只承担允许变化的部分。按实际后端核实它收到了哪些音频或上下文，遵守上传授权。文字风格、BPM、调名、种子、会话 ID 均不能保证同声线、同动机或准确入拍。纯文本整曲输出只作独立素材。即使支持音频条件，也先检查实际输出，选取局部、分轨、对齐后再试接。必须严格一致的内容交回确定性编辑。不靠加长提示词或连续抽整曲解决结构问题。
4. 导出含前文的试听，从接点前一整句连续听到后面第二句，再检查后段单独成立与否。记录文件、时间、原句怎样收住、何处听到承接、何处有新发展。重点找截字、抢拍、换人、换琴、重新起前奏和机械复读。对比时匹配响度，检查受保护区。若像换曲，回到声源与写句步骤。没有听觉时列为待听。编码成功、谱面导入、单段曲式或 judge 技术通过都不能替代跨段听审。短样通过后才扩展全段。

## 统一入口与主模型评审

默认通过 studio.py 的 CLI 完成任务。评审直接由主模型承担（不引入独立打分模型）：先用 guide 匹配意图，修改前可用 preview-revise 校验底稿摘要并预演事件级影响与保护区，制作后用 review 与 judge（前后对照判决主目标、保护项、缺读数与响度恢复）及 music-lab（含按真实小节的 form 曲式分析）结合实听判断，必要时另存修订。遇到多轮交互、程序调用或宿主对接，读 [调用与工程约定](INTERFACES.md)。可选 worker 按需启动。无需 MCP 服务。跨版本保留 format 1 谱面。对话中只给用户有用的结果。

### Antigravity / 多宿主适配

- **技能安装与同步**：Antigravity 默认自动发现 `~/.agents/skills/muserelay`（Codex 使用 `~/.codex/skills/muserelay`）；开发仓用 `python release.py sync-install --host all`（或 `--host antigravity`）保持双宿主运行副本一致，各自保留本机 `local-*.txt`。
- **原生实听与交付**：在 Antigravity 等支持直接读取音频文件的宿主中，主模型可直接用 `read_file` 实听 `.wav` / `.mp3` / `.flac`（长曲用 `StartTime` / `EndTime` 聚焦 10–20 秒关键段落），结合 `studio.py review` / `judge` / `analyze` 给出评审，并直接返回可点击的 `file:///` 音频与工程链接，不依赖浏览器试听页或外置盲听工具。

## Codex Sound 音频生成

在 Codex 制作原创器乐、配乐、环境声或音效时优先使用宿主 Sound，用户点名其他模型时遵循指定。先加载 audiogen:generate-audio。用 studio.py diffuse 请求.json --out 新目录，传 {"backend":"codex-sound","prompt":"描述音色、速度与段落","seconds":20}。返回 requires_host 后检查实际工具列表，把 request_preview 交给 Sound 的 generate_audio 一次。缺少工具或生成中断时如实报告，遵循 Sound 的恢复规则，不自动换模型。

按照 Sound 技能将 WAV 和配对续作文件保存在工作区私有目录，不公开任务标识或续作文件。把同一请求补上 audio 为 WAV 绝对路径，再次调用 diffuse 完成入库。可加 title、bpm 和 to_score（mode 为 backing 或 extract）。用 analyze 和实听复核。CLI 只能预备请求和校验音频，不能独自调用宿主。audio_verified 只证明本地音频有效。语音和续作按 Sound 专项流程操作。

## 可选扩散生成（Lyria 4 / MiniMax 云端 / ACE-Step 1.5 / 局域网 MiniMax）

需要扩散模型快速生成伴奏小样、灵感原型或进行多轮编曲改稿时，可用 `python studio.py diffuse 请求.json --out 新目录`：
- **MiniMax 官方云端 API**（`backend: "minimax-cloud"` 或 `model: "music-3.0"` / `music-2.6` / `music-2.5` / `music-cover`）：默认走国内 `https://api.minimaxi.com/v1/music_generation`（设 `region: "intl"` 切国际站 `api.minimax.io`），支持 `hex` 内联与 `url` 下载；Key 从环境变量 `MINIMAX_API_KEY` 或被忽略的 `local-minimax-key.txt` 读取。
- **本地 ACE-Step 1.5** 走 ComfyUI REST。实际请求可按需启动已配置的本机服务，使用 MUSERELAY_COMFYUI_DIR 或用户配置 comfyui_dir。auto_start 设为 false 可禁用。
- **局域网 MiniMax-Music3**（`backend: "minimax-music3"`）：直连本机或局域网 HTTP 推理服务（默认 `http://127.0.0.1:8002`，可用 `MUSERELAY_MINIMAX_URL` 或 `~/.config/muserelay/config.json` 的 `minimax_url` 覆盖）。
- **Gemini 网页版** 使用 Firefox WebDriver BiDi 和独立配置目录。先读 [Firefox 工作流](WEB_WORKFLOW.md)。仅限 Firefox，禁止调用 Edge、默认浏览器和 CDP。遇登录、授权或验证码由本人完成。仅在用户授权后生成或上传。
- **云端 Lyria 4**（默认 `lyria-4`）：走 Gemini Interactions API `v1beta`，支持长曲生成、`previous_interaction_id` 多轮修订与 `dry_run` 预检。API Key 从环境变量 `GEMINI_API_KEY` / `GOOGLE_API_KEY`、共享配置 `~/.config/muserelay/config.json` 或被忽略的 `local-gemini-key.txt` 读取，严禁入库或进发布包；上传本地参考音频（仅限纯器乐）须显式设置 `confirm_upload=true`。
- **共享配置** 使用 studio.py auth 管理用户目录下的密钥、代理、服务端点、comfyui_dir、firefox_bin 和 web_downloads_dir。不得记录或打包密钥。
- **验收** 运行 python studio.py backends 检查本地与局域网服务。doctor 和 dry_run 只检查配置。使用 --request 指定 evidence 目录数组复验实际产物，详见 [接口说明](INTERFACES.md)。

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



