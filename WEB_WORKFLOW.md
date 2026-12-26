# MuseRelay 网页版音乐生成自动化工作流（GemLatch / Antigravity + Gemini 网页版 Lyria 3）

当用户希望用 **Google Gemini 网页版**（`https://gemini.google.com/app`）生成音乐片段而不消耗 API 额度时，可通过 **GemLatch**（`backend: "gemini-web-lyria3"`）或 **Antigravity 浏览器子代理 + `studio.py web-ingest`** 驱动网页生成，并无缝接回 MuseRelay 可编辑谱面与主模型评审闭环。

> **重要能力边界（Lyria 3 vs Lyria 4）**：
> 目前 Gemini 网页版内置的音乐生成模型为 **Lyria 3**（约 **30 秒短片段**），支持文生曲、词生曲与图生曲（`reference_image`），**不具备** Lyria 4 API 的以下能力：
> - 不支持完整长曲生成（`duration > 45` 会被拒绝；长曲请用 `lyria-4` / `ace-step-1.5` / `minimax-music3`）
> - 不支持 `previous_interaction_id` 多轮音频精修
> - 不支持固定 `seed`
> - 不支持参考音频直传（`reference_audio`）
> - 不支持无损 `wav` 直出（网页导出为 `.mp3` 片段）

## 路径 A：通过 GemLatch 直接派发（推荐）

前提：本机已启动 GemLatch 网关（`3006`）且已登录 Gemini 的 Chrome/Edge 调试窗口（CDP `9222`）在线。

```json
{
  "backend": "gemini-web-lyria3",
  "prompt": "Warm upbeat Mandarin indie pop, acoustic guitar and electric piano, female vocal",
  "lyrics": "晚风吹过霓虹的街角\n耳机里循环着旧歌谣",
  "bpm": 116,
  "dry_run": false
}
```

```powershell
python studio.py diffuse req.json --out <新扩散目录>
```

- 自动检测本机 `gemlatch.exe`（优先 `GEMLATCH_BIN` 环境变量 → `~/.config/muserelay/config.json` 的 `gemlatch_bin` → `PATH` → 默认安装路径），严禁读取或打印任何 `secret.key` / `lead.key` / `current-mcp-url.txt`。
- 严格遵守 GemLatch 退出码边界：网关不可达（`10`）、需人工登录/验证码/Allow 确认（`4`）、CDP 不可用（`12`）时立即报错停止，绝不静默回退或绕过人工确认。
- 若网页已生成但尚未点击卡片下载按钮，按提示下载后直接执行下方 `studio.py web-ingest` 接管入库。

## 路径 B：Antigravity `browser` 子代理 + `studio.py web-ingest`

## 长效免重复授权机制（参考 `github-ops` / `quarkclouddrive`）

MuseRelay 在用户级目录 `~/.config/muserelay/` 统一保存共享配置与持久化状态，**同一操作系统用户下的 Antigravity、Codex、CLI 共用一份配置，一次配置/登录长期复用，不再跨技能目录重复拷贝密钥或每次重填代理**：

- `~/.config/muserelay/config.json`（POSIX `600` 权限，位于仓库外，永不入库或进发布包）：统一保存 `gemini_api_key`、`minimax_api_key`、`proxy`、`comfyui_url`、`minimax_url`、`web_profile_dir`、`web_downloads_dir`。
- `~/.config/muserelay/web-profile/`：独立持久化浏览器用户数据目录（登录一次 Google / Gemini 账号即可长期复用会话，无需每次重新授权）。
- `~/.config/muserelay/web-downloads/`：默认网页下载接管目录，`studio.py web-ingest` 未传 `audio` / `watch_dir` 时自动读取该目录最新音频。

常用管理命令（不打印任何明文密钥）：

```powershell
# 查看当前共享凭据、代理与持久化网页目录状态
python studio.py auth

# 一键迁移旧版技能目录里的 local-gemini-key.txt / local-minimax-key.txt 到共享配置
# req.json: {"action": "migrate", "proxy": "http://192.168.3.13:1082"}
python studio.py auth --request req.json
```

## 适用原则与安全边界

- **严禁绕过登录或验证码**：浏览器遇到账号登录、两步验证、人机校验（CAPTCHA）或付费确认页时，必须立即暂停，请用户在浏览器面板亲自完成，再用 `send_message` 恢复同一个浏览器子代理继续执行。
- **不覆盖已有目录**：每次入库与转谱均输出到新目录，保留原始下载文件名、SHA-256、提示词与歌词溯源。
- **评审仍由主模型完成**：下载入库后由 Antigravity 主模型直接用 `read_file` 实听音频，并结合 `studio.py analyze` / `review` / `judge` 给出结论。

## 标准四步自动化闭环

### 1. 准备提示词与时间戳

将用户的口语需求整理成结构化音乐提示词（曲风、配器、BPM、情绪、人声性别/语种、分段歌词 `[Verse]` / `[Chorus]`），并记录当前 Unix 时间戳 `since_epoch`（用于按时间过滤最新下载文件）。

### 2. 委派 Antigravity `browser` 子代理执行网页生成与下载

调用 `invoke_subagent`（`TypeName: "browser"`，`Model: "flash"`），在任务描述中明确给出：
1. 目标网址：`https://gemini.google.com/app`（或用户指定的 `https://aistudio.google.com/`）。
2. 若出现登录页、二次验证或人机校验，**立即暂停并回报主代理**，等待用户操作完成后通过 `send_message` 继续。
3. 在输入框填入整理好的提示词与歌词并触发音乐生成（Gemini 网页版中若需选择音乐工具/Lyria 选项则先勾选）。
4. 等待音频生成完成后，点击音频卡片的下载按钮将 `.mp3` / `.wav` 保存到浏览器下载目录。
5. 返回：下载后的完整文件路径、当前页面 URL、以及页面中生成的歌名/歌词说明文本。

### 3. 一键入库与转谱（`studio.py web-ingest`）

拿到浏览器子代理返回的下载路径（或下载目录 `watch_dir` + `since_epoch`）后，写一份 UTF-8 JSON 请求文件，例如：

```json
{
  "audio": "C:/path/to/downloaded.mp3",
  "platform": "gemini-web",
  "model": "lyria-web",
  "title": "Midnight Ride",
  "bpm": 116,
  "prompt": "Warm upbeat Mandarin indie pop, 116 BPM, female lead vocal...",
  "lyrics": "晚风吹过霓虹的街角\n耳机里循环着旧歌谣",
  "source_url": "https://gemini.google.com/app",
  "to_score": {
    "mode": "backing",
    "render": false
  }
}
```

- 若未拿到精确文件名，可省略 `audio`，改传 `"watch_dir": "<下载目录>"` 与 `"since_epoch": <开始时间戳>`（可选 `"filename_contains"`），工具会自动选取最新且非 `.crdownload`/`.part`/`.tmp` 的有效音频。
- 可先设 `"dry_run": true` 预检文件发现与元数据，不复制、不写盘、不加载音频重依赖。
- 运行：

```powershell
python studio.py web-ingest req.json --out <新扩散目录>
```

命令会：
1. 复制（或设 `"move": true` 移动）音频为 `<新扩散目录>/generated.<ext>` 并计算 SHA-256；
2. 写出标准 `diffusion.json`（`provenance: "web_diffusion_asset"`，并自动合成供 `diffuse-to-score` 解析的 `output_text`）；
3. 若请求包含 `to_score`，自动链式调用 `diffuse-to-score`（支持 `mode: "backing"` 或 `mode: "extract"`）在 `<新扩散目录>/project`（或 `to_score.out`）产出可编辑 `format 1` `score.json`。

### 4. 主模型实听评审与精修交付

1. 用 `read_file` 直接实听 `<新扩散目录>/generated.<ext>`（长曲用 `StartTime` / `EndTime` 聚焦 10–20 秒关键段落）。
2. 运行 `python studio.py analyze <音频路径>` 获取时长、RMS、峰值、频谱质心与脉冲速度。
3. 交付可点击的 `file:///` 音频与工程链接；如需局部改唱法/伴奏，直接对 `project/score.json` 走 `preview-revise` / `revise` / `render` / `judge`。
