# 原生核心与 GPU

Windows x64 发行包可以单独使用 muserelay.exe。它不需要 Python、FFmpeg、OpenUtau、GPU、联网或额外安装编译器。完整版仍由 Agent 从 studio.py 调用，保留编辑、知识、检测、声库和分析功能。独立 EXE 不读取任意 score.json。

## 独立采样合成

    muserelay.exe --sing notes.tsv take.wav 哈.wav 基.wav 米.wav

可直接复制以下数字到文本。用空格或 Tab 分隔，每行依次为起点毫秒、时长毫秒、MIDI 音高、命令行样本序号（从 1 开始）、目标 RMS。单声部时序不得重叠。建议把样品和输出都放在项目目录，输出使用不存在的文件名。谱面只需数字，注释行以 # 开头。

    0 240 64 1 0.13
    250 240 67 2 0.13
    500 460 69 3 0.13

支持清晰单发音 WAV，约 85 ms 到 8 秒，单或双声道，8–192 kHz，整数 PCM 16/24/32 或 32 位浮点。优先 44.1 kHz。程序用自相关找周期，自动估计一段稳定元音。若自动读错，可在行尾补三列，即原音 Hz、元音起始毫秒、结束毫秒，例如 510 51 101。该快速路径适合试听，复杂辅音、换气与混音仍优先使用完整工程。

## 高保真采样干声

    python studio.py compile-native score.json --out song.mrp
    muserelay.exe song.mrp lead.wav

编译器运行在装有 MuseRelay 的机器上，负责解码、音高标记、计算音符与控制曲线。MRP1 保存来源采样、周期位置、插值与滤波参数，不保存渲染成品。目标机器只需 EXE 和 MRP 文件即可重新合成。C++ 执行重叠相加、字头过渡、双向滤波、增益包络与 24 位双声道输出。每份工程对应一个采样声部，长度按该声部末音加 650 ms，不补到外部伴奏尾部。改谱后需重新编译。不支持 Worldline、器乐谱、外部混响、MIDI、伴奏和母带导出。MRP 含私人素材，仅使用可信项目，不提交到 Git。

## Python 兼容路径

CLI 和 worker 使用原有命令。自动检测同目录 mr_core.dll，找不到或 ABI 不符时退回 Python。原生库仅负责采样重合成中的逐周期插值和重叠相加，NumPy 保留窗函数以复现浮点结果。Python 和 DLL 使用独立缓存键。MUSERELAY_ENGINE 可指定 auto、python 或 native，强制 native 缺库则报错。doctor 显示当前状态。更换 DLL 后重启 worker。请勿从未知来源安装原生二进制。

## 人声分离加速

Windows 版使用 DirectML，每个混音分析任务启动隔离进程，支持自动选择显存较大的硬件适配器。仅 Kim Vocal 2 分离使用 GPU。GAME、中文 CTC、采样渲染和分离前后频谱变换保留 CPU 路径。已有 CPU 依赖按 EXTRACT.md 安装。需要 GPU 时在同一个 Python 环境执行 python setup_gpu.py，自动通过 uv 或 pip 安装隔离的 onnxruntime-directml 1.24.4。默认目录位于本地应用数据的 MuseRelay/runtime/dml。MUSERELAY_DML 可覆盖目录。不要在 CPU 虚拟环境里直接覆盖 onnxruntime。GPU 运行库与 Python 版本和架构必须匹配。

extract 请求中 device 允许 auto（默认）、cpu、gpu。auto 遇到驱动、初始化、子进程或设备问题会在 CPU 重试并记录原因。gpu 要求后端实际执行，失败即报错。MUSERELAY_DEVICE_ID 按 doctor 的 DXGI 编号指定。输出 analysis.json 的 separation 字段含设备名、运行库版本和节点统计。诊断模式开启 profiling，只在临时目录保存，任务结束自动清理。长音频建议分段，临时目录需要容纳输入与人声浮点数据。直接使用本地文件，不上传音频。

## 从源码构建

C++17。使用 cmake -S native -B build，然后 cmake --build build --config Release，再 cmake --install build --config Release --prefix .。本次在 Windows x64 使用 Zig 0.14.1 直接编译，命令如下。

    zig c++ -O3 -s -flto -std=c++17 -ffp-contract=off -target x86_64-windows-gnu -mcpu=baseline -municode native/core.cpp -o muserelay.exe
    zig c++ -O3 -s -std=c++17 -ffp-contract=off -DMR_DLL -shared -target x86_64-windows-gnu -mcpu=baseline native/core.cpp -o mr_core.dll

新编译器或硬件必须复测，不默认跨平台逐样本一致。运行 python -m unittest discover -v，另在关闭缓存时比较两条采样路径。独立版比较解码后的 PCM，WAV 封装字段可不同。GPU 采用波形误差、分离指标、听感和下游 MIDI 综合验证。

    zig c++ -O3 -s -std=c++17 -fno-exceptions -fno-rtti -ffp-contract=off -target x86_64-windows-gnu -mcpu=baseline native/style.cpp -o mr_style.exe
    zig c++ -Os -s -ffp-contract=off -fno-exceptions -fno-rtti -nostdlib++ -shared native/refine.cpp -o mr_refine.dll

从 0.9.2 开始，ABI 1 增加可选 mr_phases 与 mr_hann，按实际脉冲宽度分配单个工作缓冲区。余弦用 NumPy 原地计算以保持精度。缺少两个扩展入口时走旧版窗口实现。完整包保留原来的分析库和可选 GPU 路径。只对便携播放器启用链接时优化。版本发布前核对 SHA256.txt，混用旧 DLL 仅用于兼容性测试。

## 脚本化构建、打包与安装同步

统一使用仓库根目录的 release.py（纯标准库，不依赖额外包）：

    python release.py build-native --stage dist/native-stage
    python release.py package --stage dist/native-stage --out dist --edition both
    python release.py sync-install --host all --edition lite --dry-run
    python release.py sync-install --host qoder --edition lite --python-pointer local-python.txt
    python release.py sync-install --host dsh --edition full --skill-name muserelay-full --python-pointer local-python.txt
    python release.py sync-install --target "安装的技能目录" --stage dist/native-stage --backup work/sync-backup --run-tests
    python release.py verify --dir "安装的技能目录"

- Zig 查找顺序：`--zig` 参数 > 环境变量 `ZIG` > 仓库根目录 `local-zig.txt`（已 gitignore，格式同 `local-python.txt`，取首个非空非 `#` 行作为 `zig.exe` 路径）> `PATH`。构建会记录 `zig version`，并从 ziglang 目录复制 5 份工具链许可证到 `stage/notices/`。
- `build-native` 直接调用 `zig c++`，源文件和输出文件都传解析后的绝对路径（正斜杠），不要把 Git Bash 的 `/c/...` 路径传给 zig，否则会报 `CacheCheckFailed`。缓存目录通过环境变量 `ZIG_LOCAL_CACHE_DIR` / `ZIG_GLOBAL_CACHE_DIR` 传入（默认 `stage` 同级的 `zig-cache/`），不要追加 `--cache-dir` 命令行参数，那会被转发给 clang 报未知选项。
- `muserelay.exe`（播放器）与 `mr_core.dll` 必须保留异常处理（`player.hpp` 抛异常），`muserelay.exe` 另需 `-flto -municode`；只有 `mr_style.exe` 和 `mr_refine.dll` 用 `-fno-exceptions -fno-rtti`。若改开 cmake，CMake 缓存目录须与旧生成器类型一致。
- `-flto` 会把构建路径嵌入中间对象，导致 `muserelay.exe` 在不同输出目录重编时文件大小不变、SHA256 改变（解码 PCM 输出一致）。因此 `SHA256.txt` 一律由最终暂存二进制现算生成，写 LF 换行（避免 Git Bash `sha256sum -c` 把 `\r` 读进文件名），不要手工照抄旧哈希。其余 3 个原生目标在同一 Zig 0.14.1 下与发布版逐字节一致。
- `package` 要求工作区干净（临时验证可加 `--allow-dirty`），支持 `--edition full`（默认）、`lite` 或 `both`。`full` 生成 `MuseRelay-<ver>-source.zip` / `win-x64.zip`；`lite` 排除 `FULL_ONLY_FILES`（`study*`、`ensemble*`、`guide_vocal`/`vocal_clone`、`theory*`、`semantic*`）并将 `SKILL.lite.md` 映射为 `SKILL.md`，生成 `MuseRelay-<ver>-lite-source.zip` / `lite-win-x64.zip`。打包前强制核对暂存二进制的 `SHA256.txt`，拒绝音频、私谱、`score.json`、`local-*.txt` 等文件及非法路径，并用 `ZipFile.testzip()` 校验完整性。
- `sync-install` 支持 `--host antigravity|codex|qoder|dsh|deepseek|deepseek-harness|all`、`--edition lite|full`、`--skill-name`（自定义目录名时同步改写 `SKILL.md` 的 frontmatter `name:`）与 `--python-pointer`（仅在目标目录缺少 `local-python.txt` 时写入，绝不覆盖已有配置）。同步 `lite` 到旧 `full` 目录时，只清理已知的 `FULL_ONLY_FILES`（若指定 `--backup` 会先备份），继续保留目标目录的 `local-*.txt` 及其他额外文件。`verify` 同时报告目录所属 `edition`。

## CPU 并行渲染

Lite 和 Full 的 x86-64 Zig 构建在运行时检查 AVX2、OSXSAVE 与 YMM 状态。支持时 mr_core.dll 在有窗口表的合成路径中每组处理四个双精度帧，尾部和不支持的处理器沿用标量逻辑。保留原有累加顺序及 -ffp-contract=off。可用 native_core.backend()[0].mr_avx2() 检查此构建的运行时选择。

完整渲染长度达到两秒时，默认用两个工作线程分别计算左右混响，随后在主线程做质检时并行编码 MP3。设置环境变量 MUSERELAY_THREADS=1 可关闭这两处并行以减少峰值内存，设为 2 恢复并行。该变量不限制第三方库线程。干声模式不启动此线程池。
