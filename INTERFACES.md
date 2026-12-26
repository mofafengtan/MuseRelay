# MuseRelay 0.9.7 调用与工程约定

按宿主安装对应运行副本（Antigravity 位于 `~/.agents/skills/muserelay`，Codex 位于 `~/.codex/skills/muserelay`，均由开发仓 `release.py sync-install --host all` 同步，严禁在安装副本中独立改源码）。日常默认由 Agent 执行本地 CLI。无需启动服务、配置额外模型密钥或安装 MCP。所有入口只适用于可信本地工程和素材。外部宿主若以后开放远程调用，必须自行校验文件访问范围和调用权限。

## 宿主适配（Antigravity / Codex）

- **Antigravity**：全局技能放 `~/.agents/skills/muserelay`（或工作区 `.agents/skills/muserelay`），开发仓根部 `AGENTS.md` 会被自动加载；主模型可直接通过 `read_file` 实听 `.wav` / `.mp3` / `.flac` 并交付可点击 `file:///` 链接，无需浏览器或 HTML 播放器。
- **Codex**：全局技能放 `~/.codex/skills/muserelay`。
- **双宿主同步**：在开发仓执行 `python release.py sync-install --host all --stage dist/native-stage`，同步运行代码与原生二进制的同时自动保留各目录的 `local-python.txt`、`local-zig.txt`、`local-gemini-key.txt`、`local-minimax-key.txt`。

## 四个模块

|模块|入口|职责|
|---|---|---|
|决策|SKILL.md|将用户灵感与反馈落实到意图、谱面和验收安排|
|知识|knowledge.py、pitch.json、COMMUNITY.md|匹配概念、音高曲线与可追溯的方法|
|制作|engine.py、craft.py 及合成后端|创作、字音分配、分轨、批量渲染与本地缓存|
|评价|evaluation.py、analysis_audio.py|读取测量证据，区分干声与完整交付，按风险返回相关知识和未验证事项|

studio.py、worker.py 和 mcp_adapter.py 共用 api.call。project.py 管理工程与修订。制作模块不依赖命令行解析或 MCP。guide、review、tools 无需音频库。评价遇到异常会给出定位建议，由 Agent 判断是否修订并保留原版。模型实听记录单独维护，代码不会把低风险标为用户认可。

## CLI

在安装目录用对应解释器运行。工程、音源和输出推荐传绝对路径。输出目录必须为新路径。以下是 Agent 内部示例。

    python studio.py tools
    python studio.py compile-native score.json --out song.mrp
    python studio.py extract 请求.json --out 新目录
    python studio.py voice-build 素材目录 --out 本地库.json
    python studio.py guide "先静后燃，保留主旋律"
    python studio.py create "先静后燃 120 bpm" --out v1
    python studio.py review v1
    python studio.py revise v1/score.json change.json --feedback "伴奏轻一点" --lock lead --out v2
    python studio.py batch v1/score.json v2/score.json --dry-only --out takes

change.json 可以是 {"backing_db":-3}。原有 sing、analyze、transcribe、bank-info、render 和 doctor 参数不变。review 读取该次导出的 score.json、qc.json。若之后改动音频，需重新分析实际文件。不能把历史报告当作对新文件的测量。

## 工程版本

软件版本和工程版本独立。继续使用 format 1 的 score.json。旧谱面缺 format 时按 1 读取，其他版本报错。保留额外字段。最小可渲染示例为

    {"format":1,"idea":"示例","bpm":120,"lead":[[0.1,64,0.4,1]],"timbre":"bell","arrangement":[],"lead_db":0,"backing_db":0,"room":0}

音符用原文件时间轴，lead 依次为秒、MIDI 音高、持续秒、力度倍率。expression、采样、编曲和增益见 SKILL.md。工程仍引用外部素材。sing 请求是导入格式，最终持久化为同一份 score.json。每次修订另存并追加 history。逐轨批次结果按 batch.json 映射。仅干声时 review 不声称检查过 MP3。

## Python 与 MCP 预留

将技能目录放在 Python 导入路径前端，在独立进程中运行。

    from api import call
    result = call("guide", {"request":"保留旋律"})
    from mcp_adapter import list_tools, call_tool
    descriptors = list_tools()
    assert result == call_tool("guide", {"request":"保留旋律"})

每项描述提供 name、description、inputSchema。参数使用 JSON 类型，路径用字符串，dry_only 用布尔值，sample、lock、scores 用字符串数组。调用成功返回 JSON 兼容值，失败抛 Python 异常。这里预留工具枚举与分派，未实现 MCP 握手、协议传输或客户端注册。worker 是自定义本地 JSONL 接口。

## 临时进程

连续修订同一曲目时可运行 python studio.py worker --idle 90。通过 UTF-8 标准输入发送每行一个请求并读取对应的一行标准输出。示例为

    {"id":1,"name":"guide","arguments":{"request":"抢字"}}
    {"id":2,"name":"review","arguments":{"folder":"v1"}}

返回字段包含 id、ok 和 result 或 error。串行执行，一条失败后可继续。每次调用沿用启动目录，输入使用本地文件路径，不把音频编码塞进请求。关闭输入或空闲达到 1 到 3600 秒的指定时限后退出。不会中断正在执行的渲染。没有端口、开机启动或后台守护服务。

## 0.9.7 后端检查

- python studio.py doctor 和 diffuse 的 dry_run 不发起服务请求。旧客户端需将 dry_run.ready 改为读取 configured，ready 在没有实际探测时为空。
- python studio.py backends 检查 ACE-Step 和局域网 MiniMax，不启动服务、不提交生成、不请求云端。可配 --request 文件，内容如 {"start_ace":true,"firefox":"local","evidence":["D:/music/take1"]}。均为可选项。Firefox 另有 off、live、login，详见 WEB_WORKFLOW.md。
- configured 表示端点、浏览器依赖或密钥存在。online 表示实测服务响应。ready 表示节点和模型检查通过。generation_verified 表示指定输出已完成、通过解码且包含非静音数据。null 表示未验证。历史记录与当前在线状态独立。该检查不评估音质，也不代替主模型实听。
- evidence 接受此版本五个主后端以当前端点生成的目录。校验 diffusion.json、模型与端点、输出文件名、SHA-256 和音频。未经验证的导入、旧记录、不同端点或被改动的文件会被拒绝。它是本地一致性检查，不提供第三方签名认证。
- 实际 ACE-Step 请求默认 auto_start 为 true。使用 studio.py auth --request 设置 {"action":"set","comfyui_dir":"D:/ComfyUI"} 或环境变量 MUSERELAY_COMFYUI_DIR，目录须包含 main.py 和 venv 解释器。仅在本机回环 HTTP 高端口明确拒绝连接时启动，禁用自定义节点和自动开网页，最多等待约 120 秒。日志在用户配置目录的 comfyui-start.log。启动失败检查 reason。已有服务不会被重启，局域网服务不会被远程启动。
- 运行时端点依次使用请求、环境变量、共享配置和默认值。请求不可指定可执行文件。验证 Firefox 本地下载模拟时设置 MUSERELAY_TEST_FIREFOX=1，运行 python -m unittest discover -v。

- probe_cloud 默认为 false。显式设为 true 时向两个云端 HTTPS 入口发送无 API 密钥、无正文的 HEAD 请求。HTTP 401、403、405、429 只能证明端点返回了响应，不能证明鉴权、额度或模型可用。重定向、404 或网关错误标为未确认。
