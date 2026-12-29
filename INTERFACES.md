# MuseRelay 0.9.7 调用、版本分层与多宿主约定

支持精简版（`lite`）与完全体（`full`）分开打包或并存安装；日常默认由 Agent 执行本地 CLI。无需启动服务、配置额外模型密钥或安装 MCP。所有入口只适用于可信本地工程和素材。外部宿主若以后开放远程调用，必须自行校验文件访问范围和调用权限。

## 精简版与完全体

- **Lite（精简版）**：保留核心编谱渲染、音 MAD / 采样与 UTAU 演唱、`extract`（含 Kim / Roformer 双专精）、`sf2-render`、`refine` / `music-lab`（含 `deoverlap`）、`style-*`、SQLite FTS5 `recall`/`learn`、`review`/`judge` 与原生核心；自动隐藏未安装的扩展命令，跳过 `theory-review.json` 钩子，使用精简 `SKILL.md`（来自仓库 `SKILL.lite.md`）。
- **Full（完全体）**：在 Lite 基础上额外包含 `study` 实验编排、`ensemble` 多轨续写、`guide-vocal`/`voice-clone`（DiffSinger + Seed-VC）、`theory` 离线乐理卡片库与 `semantic` BGE 向量检索。
- 两者共用 `format 1` 的 `score.json` 与 `v1.sqlite`，工程双向互通；运行 `python studio.py doctor` 可通过 `edition` 字段确认当前为 `lite` 或 `full`。

## 多宿主安装路径

`SKILL.md` 的 YAML frontmatter 同时包含 `name`、`description` 与 `whenToUse`，兼容以下四个宿主（统一通过 `release.py sync-install --host ...` 同步）：

| 宿主 | `--host` 预设 | 默认技能目录 | 说明 |
|---|---|---|---|
| Antigravity | `antigravity` | `~/.agents/skills/<skill-name>` | 全局技能目录 |
| Codex | `codex` | `~/.codex/skills/<skill-name>` | 全局技能目录 |
| Qoder | `qoder` | `~/.qoder/skills/<skill-name>` | 支持自动触发与 `/<skill-name>` 手动调用；更新后 CLI 可用 `/skills reload` 刷新 |
| DeepSeek Harness (`dsh`) | `dsh`（别名 `deepseek`、`deepseek-harness`） | `~/.dsh/skills/<skill-name>` | 支持渐进式按需加载（`whenToUse` + `ctx.skills.get`） |
| DeepSeek Harness Desktop | `dsh-desktop`（别名 `deepseek-desktop`） | `~/.dsh/profiles/desktop/.dsh/skills/<skill-name>` | 桌面端独立 profile 技能目录 |

需要精简版与完全体在同一宿主并存时，可使用 `--edition lite --skill-name muserelay` 与 `--edition full --skill-name muserelay-full`，`release.py` 会自动把目标目录 `SKILL.md` 的 frontmatter `name:` 改写为对应目录名。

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
