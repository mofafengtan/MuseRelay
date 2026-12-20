# Agent 歌声工具 0.3

Agent 负责输入整理、选库、读音、作词、安排音符、比较候选和交付。只需用户给灵感或素材。既有歌词要保留，别把修改原文当成解决发音问题的方法。没有歌词时先按曲风和句长写词。先核对素材覆盖，不能凭空补全缺失的发音。

## 三个本地调用

用技能目录的解释器执行。输入路径用绝对路径，命令在用户项目工作目录外也能运行。将以下 studio.py 替换为实际路径。

    python studio.py bank-info 音源.zip --out 发音索引.json
    python studio.py transcribe 独唱.wav --out 主旋律.mid
    python studio.py sing 请求.json --out 新版本目录

第一条只读 ZIP 的 oto.ini 和文件索引，不安装插件，不执行压缩包内程序。第二条使用 Praat 基频跟踪、70 ms 平滑及分段。保留秒数，速度标记为参考 120。短音、同音重复、颤音与八度需 Agent 结合听觉、谱面、起音复核。混音应先取得独立旋律。第三条输出干声、伴奏、混音、带原词的 MIDI、score.json 和 qc.json。标准输出为 JSON 摘要。原生工具由可执行本地命令的 Agent 调用，未注册 MCP 服务。

## 将整篇歌词变成请求

下面是 Agent 内部填写的请求示例。路径只作示意。

    {
      "bank":"D:/voices/example.zip",
      "lyrics":"哈基米，哈基米！",
      "readings":["は","き","み","は","き","み"],
      "lead":[[0.3,60,0.38,1],[0.72,62,0.38,1],[1.14,64,0.38,1],[1.56,67,0.38,1],[1.98,72,0.38,1],[2.4,67,0.38,1]],
      "style":"soft",
      "expression":{"2":{"cents":[[0,-15],[85,0],[350,-9]]}}
    }

- 日语假名仅是近似发音。先查索引，Agent 提供 readings，每项对应一个歌词单元。歌词字符串会忽略标点与空白，日语小假名合并。复杂分词、外语和重复段落可传字符串数组。没有覆盖时换音源或明确标注近似读音。
- lead 为秒、MIDI 音高、秒、力度。也可换成 midi 文件路径或 melody 单声部音频路径。三者只选一项。无旋律时 Agent 根据曲风写谱，程序无谱兜底仅是一段循环练习音型。伴奏 backing 必须已对齐。长歌按短句检查，休止和歌词换行要主动安排到谱中。
- style 从外部 pitch.json 读取归一化时长与音分曲线。straight 保持直音，soft 轻起收尾，bright 短暂上扬。这三条是试用规则，未经用户审美验收。优先为关键字写 expression，键从 0 开始，cents、gain_db、turns 分别是毫秒配音分、增益 dB、目标 MIDI 音高。不要把同一条曲线套全曲后直接交付。
- 样品建库时用 samples 替代 bank，例如 {"啦":"D:/clips/la.wav"}。Agent 把清晰单字切片放在同一目录，保留原录音。后续请求可用 library 指向上次 score.json，原始切片需仍可访问。这是可复用的采样和标注，不会训练新声库。样品后端无需 OpenUtau。
- 修改词、音区或音符分配时重建请求并另存，避免沿用旧的 VCV 别名。只改混音可用 revise。先查 qc 再听连读、辅音、换区和句尾。

## 兼容边界

本次 Worldline 适配 Windows x64，按哈希校验本机引擎。查找 OPENUTAU_HOME、D 盘 OpenUtau 和本地应用目录。只接受已核验版本，未知 DLL 停止调用。适配依据为 [OpenUtau Worldline 接口](https://github.com/openutau/OpenUtau/blob/a60ca5830b9064556157245d4bf8f5920d93e5f8/OpenUtau.Core/Render/Worldline.cs)。不随包分发引擎与音源。无需打开 GUI。当前覆盖经典 ZIP、UTF-8 或 CP932 oto、单声道 16 位 PCM、常见日语 CV/VCV、音名后缀最近音区。未实现完整 character.yaml 自定义映射、第三方音素器、DiffSinger、任意语言发音训练或完整编辑器功能。音源须为可信本地文件。
