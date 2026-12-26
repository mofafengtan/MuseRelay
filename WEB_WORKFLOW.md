# MuseRelay 0.9.7 · Firefox 网页音乐

Gemini 网页只使用 Firefox。驱动采用 WebDriver BiDi，连接到新启动的 Firefox 实例，不调用默认浏览器、Edge、CDP 或 GemLatch。默认使用独立配置。旧的 gemlatch-lyria3 名称仅兼容请求路由，也走 Firefox。

## 复用 Windows 现有登录

使用环境变量 MUSERELAY_FIREFOX_PROFILE 指定 profiles.ini 中唯一的配置名（例如 default-release），仅对该进程生效。也可通过 auth 设置 firefox_profile_name。优先使用环境变量，清除两项可恢复默认隔离模式。请先保存工作并正常退出该配置的 Firefox。在会话结束前不要在自动化窗口中处理其他任务，结束时会正常关闭该实例。配置占用时返回 profile_busy。Firefox 自行读取并维护登录状态，MuseRelay 不复制 Cookie。已有登录过期、隐私模式或浏览器退出时清理站点数据都可能导致需要重新登录。

## 首次使用

1. 使用项目锁文件安装依赖。已有 Python 环境需要 websockets 15.x。找不到 Firefox 时，用环境变量 MUSERELAY_FIREFOX_BIN 或 studio.py auth 的 firefox_bin 指定 Firefox 可执行程序绝对路径。
2. 在工作区准备 JSON 文件，写入 {"firefox":"local"}。运行 python studio.py backends --request 请求.json 可检查独立实例的启动、BiDi 协议和本地页面。改为 live 后只检测 Gemini 页面，不提交提示词。
3. 如需登录，使用 {"firefox":"login"} 运行同一命令。在专用窗口本人登录，程序最多等 240 秒，不读取密码、不点击登录、验证码或授权。首次登录后重跑 live。独立目录位于用户配置根下的 firefox-profile，不复制日常浏览器配置。
4. signed_in_editor 表示检测到了账号入口和编辑器，音乐工具资格、可用额度和下载仍需实测。needs_human、login_unconfirmed 或 editor_unavailable 均无法证明服务可生成。

## 请求与下载

沿用 python studio.py diffuse 请求.json --out 新目录。先使用以下预检请求。

```json
{"backend":"gemini-web","browser":"firefox","prompt":"轻柔的电钢琴与刷鼓，纯器乐","bpm":112,"dry_run":true}
```

获得生成授权后移除 dry_run。模型名 gemini-web-lyria3 表示按短片段约束构造请求。网页实际使用的模型版本由服务提供方决定。输入歌词用 lyrics。仅在用户明确同意时设置 confirm_upload 为 true 并提供 reference_image，必须找到文件控件并确认预览。界面不同可能导致失败。禁止参考音频、指定 seed、跨轮 ID、超过 45 秒或 WAV 直出。

程序只在固定 Gemini 来源的空白对话中发送一次。每次请求都在下载目录下独立建子目录，只接收单个大小稳定、头部符合 MP3 的文件。音频解码通过后 generation_verified 才为 true。未识别到控件、弹出登录或等待超时会停止。若已经发送，先检查专用 Firefox 的历史会话，避免重复生成。可由用户在 Firefox 手动下载后用 web-ingest 接续。

```json
{"audio":"D:/music/download.mp3","platform":"gemini-web","title":"示例工程","bpm":112,"to_score":{"mode":"backing","render":false}}
```

运行 python studio.py web-ingest 请求.json --out 新目录。可明确指定 watch_dir 与 since_epoch，默认根目录是用户配置目录下的 web-downloads。手动导入不作为自动生成成功的证据。
