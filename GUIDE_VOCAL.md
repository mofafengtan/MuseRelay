# 从新词与音符制作本机导唱

输入为新写的音符和歌词，换声另需可用于该目的的参考录音。仅限本地可信请求，音频不发往外部服务。使用前阅读声库使用说明。输出标注 AI 合成导唱：绮萱 / DiffSinger，声码器：OpenVPI PC-NSF-HiFiGAN 2025.02；若用了换声，再标注 Seed-VC。不要把合成演唱说成真人录音。

## 环境

本机模型根目录默认为 LOCALAPPDATA/MuseRelay/backends/diffsinger，可用 MUSERELAY_DIFFSINGER 覆盖。bank/ 下放完整 [绮萱 v2.7.0](https://github.com/yqzhishen/qixuan-diffsinger/releases/tag/v2.7.0) 目录 Qixuan_v2.7.0_DiffSinger_OpenUtau，vocoder/ 下放 [PC-NSF-HiFiGAN 2025.02](https://github.com/openvpi/vocoders/releases/tag/pc-nsf-hifigan-44.1k-hop512-128bin-2025.02) 解包内容。依赖 onnxruntime、numpy、scipy、praat-parselmouth 和 pypinyin。权重与音源独立部署，不随主仓分发。[绮萱使用须知](https://github.com/yqzhishen/qixuan-diffsinger/blob/main/terms_of_use/Terms_of_Use.zh-CN.md)。

## 入口

运行 python studio.py guide-vocal 请求.json --out 新目录。例如

    {"lyrics":"晚风","notes":[[0.3,67,0.45],[0.75,69,0.75]],"steps":24}

每行是起始秒、整数 MIDI 音高和持续秒。单声部，一音一字，句间留空。默认普通话，主模型检查多音字。可传 phones 覆盖，例如 [["zh/w","zh/an"],["zh/f","zh/eng"]]。不要猜测不支持的音素。单次最多 60 秒、400 个音。使用声库时长模型和气声、发声强度预测，音高由谱面、过渡和轻颤音确定。声学模型与声码器均为 CPU ONNX。

- 输出 guide.wav、guide.json、pitch.json。音准统计只看每音 39%–90% 的有声区中位数，无法判断音节是否完整或音色是否一致。需实听导唱并标注问题。
- 若传 target 为本机音色参考路径，自动通过 voice-clone 的本机后端离线转换。关闭自动移调，vc_steps 默认 25。保留原始 converted/cloned.wav，另生成淡入处理后的 voice.wav。复听 voice.wav，检查首尾杂音、咬字和削波。
- 若传 score 指向 parts-render 格式的已有底稿，再用 start 指定整段音频在工程里的起秒，gain 指定增益，生成 candidate.json。该副本替换全部主唱事件和短语，底稿保持不动。首音落点等于 start 加 notes 第一音的起秒。用 parts-render 的 score 指向候选复听全混。给定时间窗必须容纳完整波形与尾部。