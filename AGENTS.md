# MuseRelay 本地开发

本仓库是 MuseRelay 的开发源。已安装的技能目录是运行副本。后续开发先核对所在仓库、分支和 git status，保留用户未提交的修改。直接在仓库中开发，用 Git 记录每个经过验证的独立改动。不要在安装副本中单独维护另一份源码。

使用项目解释器运行 python -m unittest discover -v。改动音频处理时用相同输入与基线版本回归，记录耗时、峰值内存和音频差异。私有歌曲、声库、缓存、环境路径和个人反馈留在仓库外，提交前检查 git diff --cached。

发布前核对版本号和依赖锁，验证后用 v主版本.次版本 格式创建附注标签。保留已有标签。同步已验证的运行文件到安装目录时保留本机配置。未经用户明确授权，不添加远端或推送。

原生编译、打包和安装同步用 release.py（build-native / package / sync-install / verify，细节见 NATIVE.md）。本机 Zig 路径写在被忽略的 local-zig.txt，不进 Git。正式发布包不带 AGENTS.md、本机配置和任何私谱或音频。没有可用远端时，可用 git bundle create <仓库外路径> --all 做本地备份并用 git bundle verify 核验。

v0.1 至 v0.4 根据本地 ZIP 快照依次重建。提交时间为导入时间，原包 SHA-256 记录在各提交说明中。
