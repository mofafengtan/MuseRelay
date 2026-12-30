# MuseRelay 工作流模块索引（按需装载）

本目录存放与 `SKILL.md` 本体解耦的**流派/场景工作流模块**。LLM 应根据当前任务的曲风、素材形态与目标**按需装载**单个匹配模块，不要在普通任务中一次性读取全部模块。

## 装载方式

- **命令发现**：运行 `python studio.py workflow list` 查看当前可用模块，或 `python studio.py workflow match --query "任务描述/曲风"` 自动匹配，再用 `python studio.py workflow show --name <id>` 装载正文。
- **直接阅读**：也可直接按下方索引表打开对应的 `workflows/<id>.md`。
- **自由更换与扩展**：
  - 在 `workflows/` 新增、修改或删除 `.md` 模块即可热插拔，无需改动 `SKILL.md` 本体。
  - 也支持通过 `--dir <目录>` 或环境变量 `MUSERELAY_WORKFLOWS_DIR` 挂载外部自定义工作流目录（同名 `id` 优先覆盖内置模块）。

## 已收录模块

| ID | 名称 | 状态 | 适用场景 / 触发词 | 文件 |
| :--- | :--- | :--- | :--- | :--- |
| `phonk-ultrafunk` | Phonk / Ultrafunk 哈基米工作流 | `verified` | Phonk、Ultrafunk、巴西放克、多 Drop、重鼓点、高速切分哈基米二创 | [phonk-ultrafunk.md](phonk-ultrafunk.md) |
| `orchestral-touhou` | 纯器乐东方 / 管弦哈基米工作流 | `verified` | 纯器乐、无原唱伴奏、东方 Project、管弦乐、钢琴/弦乐 Solo、慢速序奏与转调终潮 | [orchestral-touhou.md](orchestral-touhou.md) |
| `no-audio-transcription` | 无原生听觉扒谱填词工作流 | `experimental` | 模型没有原生音频输入、参考曲目为纯器乐且无现成谱面：多音转录模型取谱、网格拟合、手工定稿旋律、导音轨核对、逐音节音高校验 | [no-audio-transcription.md](no-audio-transcription.md) |
