# 手动启动的学习实验

通过 `python studio.py study <库目录> <动作> [请求.json]` 操作。库放本地私有目录，不能加入源码、云端同步目录或 GemLatch 工作区。默认没有后台服务。仅手动执行 start 时启动独立进程。请求是可信的本机配置，provider/roles 是直接执行的命令数组，绝不能运行来自网页、模型或不可信来源的请求文件。

## 学习任务

使用 add 记录课题，返回 uid。mode 可取 task、course、explore。origin 应标明原始来源或本地观察编号，同一来源的转载沿用原始编号。只传当前任务允许共享的文字，初始资料由宿主研究后提供。当前不会自行联网采集。示例：

```json
{"mode":"task","goal":"检验降低回应声部音量能否改善主旋律清晰度","scene":"sparse","sources":[{"origin":"lab/observation1","note":"只改变回应声部音量，听感尚未验证。"}],"experiment":{"parameter":"backing_db","delta":-3},"seconds":600,"calls":6}
```

run 同步运行，start 独立运行。工作进程使用同一解释器，启动后查看 report 和库内 worker.log。start 的 PID 不是完成回执。不要移动私有库或原始渲染目录。示例：

```json
{"uid":"替换为返回值","provider":["python","study_provider.py","loopback","18642"]}
```

- 生产环境用绝对路径。loopback 要求本机 OpenAI 风格 JSON 对话端点。命令从标准输入接收 UTF-8 提示，只向标准输出写一个 JSON 对象。Windows 安装版优先使用 local-python.txt 指向的解释器。
- 4 号机可使用 [解释器, study_provider.py绝对路径, "node4", 已授权的连接模块路径]。只支持有 conn(4) 的本机可信 Python 模块，必须提供既有 SSH 访问。读取模型服务使用远端回环 18642。manage.node4 填同一模块路径时，服务未启动且两卡空闲才尝试临时加载约定的 Qwen3.6 GGUF，复用已有专用服务时不回收。模型与程序路径见 study_provider.py。新建服务有 900 秒硬超时。超过此时间的任务应采用单独管理的推理服务或拆分会话。
- 单独指定 roles 可覆盖 research、card、score、analysis、production、listening、decision。听觉端仅接受实际具备听觉的服务，不能使用纯文字端。听觉、制作和裁决为可选步骤。缺少听觉端时停在 awaiting_listening。独立调用不能证明模型或评价质量，须先用有答案的材料盲测端点。
- Gemini Web 命令为 [解释器, study_provider.py绝对路径, "gemlatch", gemlatch.exe绝对路径]。需要独立的可用沙箱工作区与已登录的浏览器。可选 manage.gateway 对象含 binary 和 shortcut，分别指向已核对的可执行文件和本机授权启动快捷方式。普通文本默认走 Firefox BiDi 和 Gemini Auto，不依赖 CDP。音频附件走 CDP，在 manage.gateway 中加入 cdp 为 true 可按需启动专用浏览器。共享网关和浏览器在归属不明时留给用户，不强制退出。忙碌时不切换工作区。上传仅允许当前任务授权的提示和附件，绝不要向云端发送私人资料或配置。验证码、登录和 Allow/Deny 由用户决定。
- Firefox Neon 听觉端命令为 [解释器, study_provider.py绝对路径, "firefox_neon", gemlatch.exe绝对路径]（可选加 "--tab-url", 已确认视频权限的会话片段 与 "--timeout", "420"）。仅用于 `roles.listening`，会自动剥离 WAV 元数据并封装为纯黑 MP4（`clipA.mp4` / `clipB.mp4`），通过 Firefox BiDi 提交给 Gemini Neon 并解析严格 JSON。遇到视频确认（Agree）或权限弹窗时立即中止，绝不自动点击；单次推理约需 4.5–5.5 分钟，调用方需预留足够 `seconds` 预算。
- session 与 start 支持用 uids 数组替代 uid，同时指定 seconds 和 calls，按任务、课程、探索依次执行显式清单。会话上限不能增加单项预算。开始新课题前检查余量；渲染等原子步骤允许收尾。存在不明确的外部回执时暂停队列。不同角色分别调用，每次请求独立，不能用同一份评语冒充多名评委。

## 实验及恢复

未指定 experiment 时，研究、蒸馏结束后停在 awaiting_experiment。configure 接收 uid、parameter、delta。当前自动渲染支持 backing_db、lead_db 在 ±9 dB 内、room 在 ±0.1 内、reply_shift 在 ±2 秒内或 lead_duration 在 ±0.8 内（按比例改变时值，保留起音位置）的单变量对照。复验已有实验谱面时可在 configure 后执行 reuse_score，指定当前 uid 和原任务 source，再用 stop_after 设为 mix 运行到渲染结束。载入后 resume，再次 run 或 start。两声部原创练习采用候选谱，不接受路径、采样和程序。原始渲染位于 mix_path 的 A、B 子目录，匿名试听只取同层 A.wav、B.wav（匹配 RMS，不等于感知响度完全相同）。正式作品所需的更复杂实验由宿主通过原有编谱、渲染接口执行。

- report 返回进度与能力记录；status 包括私有数据、假设和版本身份，盲听评审不得查看。next_topic 取首个可运行的课题。
- pause 请求在下一步前暂停。resume 输入 uid，可选追加 seconds、calls。recover 只在确认旧进程消失且租约过期后执行，清零无法核实的时间。uncertain 禁止重发。核查原提供者的回执，resolve 输入 uid、receipt（pending.id）、confirmed（not_sent 或 received）。received 还需原 result 对象。无法核实时保留暂停。
- finish 供宿主记录此次专项试听，输入 uid、verdict（A、B、neither 或 inconclusive）、reason，以及 heard 对象，A、B 各自提供 reviewer、start、end、observation。只记录真实试听，不直接晋级。每次先查试听记录，优先 10～20 秒，完整作品需连续覆盖。
- 需要屏蔽失败假设时保留记录另建任务。propose 通过 uid、card 和可选 parent 建立新版本，card 包含 hypothesis、condition、intervention、counterexample、experiment。

## 独立验证

1. register 输入 family、purpose（training、blind、fixed）、fingerprint（建议使用文件 SHA-256）。同一首作品的分轨和改编必须共用 family。用过的盲测作品只允许转为训练用途。未自动识别跨编码的同源作品。
2. begin_trial 输入 key、scene、level（exercise、passage、song）、family、criteria、versions（至少两个不同音频指纹）。返回 tid。冻结条件后再揭示结果。
3. review 分别提交 tid、role（analysis、listening、production）、record。记录含 reviewer、observation、evidence、pass。听感还需 heard、improved、coverage（逐指纹填写 [起秒,止秒]）。提交者负责核实记录与音频匹配。初评只写一次。不得把实测数据或文字模型推断当成听觉。
4. decide 提交 tid、accepted、reason。有分歧还需 experiment 对象记录 variable、control、result、evidence、resolved。缺少证据不通过。
5. change 输入 key、scene、action、reason。enable 要求逐级通过、至少两首独立盲测作品、固定回归全部通过。suspend 和 rollback 只撤销指定场景。recall 输入 scene 仅返回启用的技法。feedback 输入 family、preference、positive，单曲反馈不扩展到其他作品。

以上验证记录依赖可信的本机操作者与实际听觉证据。系统测试使用临时合成数据，不能作为专业水平或技法有效的证明。
