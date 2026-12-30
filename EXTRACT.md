# MuseRelay 0.7.1 本地音频导入

Agent 先找用户已有的干声、分轨、歌词和谱面。已有可靠人声就用 solo，普通语音切字用 speech，只有混音才用 mix。分析完成后按可用证据比较候选。保留原词和原始文件。严禁把识别猜测覆盖用户歌词。核心制作与旧版 transcribe 无需下载新模型。

## 环境

Windows 混音分离默认按设备自动选择，细节与安装见 [原生核心](NATIVE.md)。使用 device 为 cpu 可复现原 CPU 后端。请求可选 `separator`：`kim`（默认，DirectML 核显/独显快速跑 `Kim_Vocal_2.onnx`）、`roformer`（CUDA 独显跑 `model_bs_roformer_ep_317_sdr_12.9755.ckpt`）、`roformer-inst`（CUDA 独显双专精：`melband_roformer_inst_v2.ckpt` 伴奏 + `BS-Roformer ep_317` 人声，实测效果最佳）或 `auto`（有 CUDA 独显且双权重已缓存时优先走 `roformer-inst`，否则回退 `roformer` 或 DirectML `kim`）。Roformer 运行库需锁 `rotary-embedding-torch==0.6.5` 并用 FP32（`use_autocast=False`）。实测经验：复杂合唱/铜管曲目下，6 轨单模型与端到端自动扒谱重奏均不如双专精分轨或“现成准确 MIDI + `sf2-render`（`MuseScore_General.sf2`）”。

仅按需要在隔离环境安装 requirements-analysis.txt。模型在 MUSERELAY_MODELS 指定的目录，默认 Windows 为本地应用数据下的 MuseRelay/models/v07。调用 python setup_models.py separation speech 可分别下载或校验两个后端，使用 SHA-256 校验，不上传素材。首次下载需要网络和临时磁盘空间。模型权重不随版本库分发，使用者应核对各自许可。

- [UVR 模型发布](https://github.com/TRvlvr/model_repo/releases/tag/all_public_uvr_models) 的 Kim_Vocal_2.onnx，采用 [MDX 配置](https://github.com/TRvlvr/application_data/blob/main/mdx_model_data/model_data_new.json) 的 7680 点窗、3072 频带与 1.009 补偿，立体声分块重叠。输出浮点 WAV 保留余量，分离伴奏为原混音减去估计人声。
- [sherpa-onnx Zipformer 中文 CTC](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/offline-ctc/icefall/zipformer.html) 的 2025-07-03 int8 模型。用 kaldi-native-fbank 提取 80 维特征，按 [icefall 字节编码](https://github.com/k2-fsa/icefall/blob/master/icefall/byte_utils.py) 和 SentencePiece 处理词表。ONNX Runtime CPU 推理。中文普通话为主，日语歌声、拟声词和多人合唱可靠性较低。
- [OpenVPI GAME](https://github.com/openvpi/GAME) 可选。将本机已安装的 GAME-1.0.3-small-onnx 文件夹作为模型根目录下的 game，或在根目录 paths.json 指定 {"game":"D:/models/GAME-1.0.3-small-onnx"}。读取 config.json、encoder、segmenter、bd2dur 和 estimator 的 ONNX 文件。仅用可信本地模型。默认单旋律分析会在缺少 GAME 时退回 Praat。不会启动桌面程序。
- 新模块按需加载。遇到低内存或长音频，按自然乐句分段后恢复原始偏移，不要同时启动多个模型分析进程。最长单次 600 秒。为控制工作集，连续大任务优先用一次性 CLI。

## 使用

    python studio.py extract 请求.json --out 新目录

最小混音请求为 {"audio":"D:/song.wav","mode":"mix"}。Agent 可提供 lyrics 字符串或按字分好的数组。mode 为 mix、solo 或 speech。recognize 默认 true，设为 false 可跳过中文模型。melody 为 auto、praat、game 或 off。GAME 的 language 为 zh、ja、en 或 yue，只影响音符分段。只需分离时使用 {"audio":"D:/song.wav","mode":"mix","recognize":false,"melody":"off"}。只有语音时使用 {"audio":"D:/voice.wav","mode":"speech","lyrics":"楼上的下来搞核酸"}。轻量单旋律路径用 solo、recognize false 和 melody praat。

- mix 导出 vocals.wav 和 backing.wav。分离有漏字、残留和误分可能。sum_error 只验证相加还原。检查交叠与尾音，必要时保留原唱参考。
- alignment.json 存储自由识别文本、对齐目标和单字 CTC 路径锚点。约 40 ms 时间粒度，不是完整音素切点。min_token_p 是该字各子词路径峰值的最小值，低于 0.1 标为弱证据，未经置信度标定。weak_ctc、asr_empty、asr_partial 等必须复核。优先按原词和干声修正，不能把弱锚点直接写成声库切点。
- candidates.json 记录可用的单声部候选，auto 用 Praat 基频帧一致性选择，存在偏向 Praat 的可能。检查音符密度、漏掉的重复音、八度和休止，必要时比较 GAME 结果。120 BPM 仅是 MIDI 秒数时间轴的标尺。
- 按字序单调分配。强锚点参与代价计算，弱锚点过半时改按旋律和间隔分配。空歌词音符表示延续，split_notes 表示曾拆音，sparse_lyrics 提醒歌词可能太少。无法放下所有字时保留无词谱面及风险信息。检查 analysis.json 中 assigned 与原词数，不要把回退当作准确对齐。
- 输出 lead.mid 和可编辑的 format 1 score.json，默认使用钟声音色。Agent 需要唱声时，把核准的旋律交给 sing 并指定音源和原词。已有分离结果的再次分析用 solo 指向 vocals.wav。analysis.json 记录选择、证据和风险，原谱修改另存版本。

## 纯 CPU 性能与复现

Lite 和 Full 共用同一条推理路径。请求设置 `"device": "cpu"` 即可只用 CPU 分离。Kim 使用原有 FP32 模型、窗长、重叠和补偿，默认复用 ONNX Runtime CPU 内存池，并关闭额外的内存模式分配。在能识别混合架构、且至少有四个可用性能核的 Windows 主机上，从不同物理性能核各选一个逻辑处理器，最多六个。优先选择已唤醒的逻辑处理器。核心临时停放时，仍保留进程掩码允许且未被分配的性能核，避免在整个任务中少用核心。推理期间，主线程并行准备下一窗并还原上一窗。每次只运行一次模型推理，仍按时间顺序加权合并。仅设置分离工作线程的亲和性，宿主进程和其他任务不变。无法识别时沿用最多四个推理线程。外部传入的 GPU 会话不经过上述设置。

可用逻辑处理器至少八个、音频长度至少二十秒且同时需要识别和 GAME 时，两者并行执行。若需使用原来的线程和内存设置、顺序分析，可在启动前设置环境变量 `MUSERELAY_CPU_PROFILE=legacy`。此选项独立于渲染线程设置。GAME 的分段器可能包含随机采样。复核候选差异时，在独立测试进程中先调用相同的 `onnxruntime.set_seed`，再加载模型。程序本身不修改宿主随机种子。

### Kim 图布局与内存

GPU 使用原始 Kim 模型。DirectML 将动态批量固定为 1，可将每窗编译为融合图。单工作线程串行调用推理，频谱准备及还原与推理并行。日志的 nodes 统计执行事件，融合后事件数量可能接近窗口数。自动设备模式仍可在 GPU 失败时回退 CPU。

CPU 默认保留原先的六核调度和内存选项。设置环境变量 `MUSERELAY_CPU_PROFILE=compact` 可改用低内存配置。它保留 CPU 内存池，关闭固定的张量复用计划，并在校验通过时选用较窄的转置布局。运行速度受硬件与负载影响。删除变量或设为 `auto` 可恢复默认。原有 `legacy` 保留。此设置不会改变 GAME、ASR 的模型或 GPU 的权重。

离线生成布局时，先确认标准 Kim 模型已安装，再用带有 onnx 1.24.0 的项目 Python 执行 `python setup_models.py kim-cpu`。该命令仅处理已知 SHA-256 的标准模型。它在同目录创建 `Kim_Vocal_2.cpu-v1.onnx`，不改原文件或覆盖其他同名文件。推理时无需安装 onnx。派生文件缺失、损坏或不匹配时，compact 仍使用原始模型。修改运行环境后建议先在本地核对同设备分轨一致性。
