---
id: phonk-ultrafunk
title: Phonk / Ultrafunk 哈基米固化工作流
status: verified
tags: [phonk, ultrafunk, funk, drop, hachimi, otomad, drums]
triggers: [phonk, ultrafunk, 放克, 巴西放克, drop, 重鼓点, 护鼓, 侧链, 哈基米]
summary: 适用于多 Drop、重鼓点、高速切分的 Phonk / Ultrafunk 哈基米二创：跨多 Drop 定锚测速、长短元音严格派位防断口、立体声湿混与护鼓母带。
---

# Phonk / Ultrafunk 哈基米固化工作流（已验收）

## 1. 跨多 Drop 定锚测速

- 不得凭单段估速；须跨 Intro 与各 Drop 做包络互相关锁定精准 BPM（误差 `<= 7 ms`），防止开头抢拍与后段漂移。

## 2. 长短元音严格派位防断口

- `>= 200 ms` 长拍位强制使用长原生元音切片（`米2/多/噶/曼/波/叮/咚/鸡/叫/压/库/路2/里/咩`），短元音（`哈/基/阿/西/哦/马`）仅放十六分快位，严禁短字塞长拍后硬截产生 50–150 ms 死寂断口。
- 配合 `music-lab deoverlap`（`margin_ms=2, tail_fade_ms=20, tail_fade_db=-3.5`）达成 0 撞车、句内 p90 间隙 `<= 21 ms`、`qc flags=0`。

## 3. 立体声湿混与护鼓母带

- **干声隔离**：干声 `lead.wav` 保持无效果链，混音另存。
- **人声链**：`150 Hz` 高通、`1.05 kHz +2 dB` 暖厚、`4.5 kHz -4.2 dB` 去刺、`9.5 kHz +3.5 dB` 空气架（不切 `9.5 kHz` 砖墙低通）+ Haas 立体声叠轨（`S/M ≈ -7~-8 dB`）+ 闪避式立体声板式混响 + 拍速同步乒乓延迟 + Drop 轻度四分侧链。
- **伴奏与总线**：伴奏用 `170 Hz` 零相移分频无损回填原曲底鼓超低音并做鼓组瞬态增强；禁止总线挂低阈值重压缩压扁鼓点与段落动态，改用分段平滑电平自动化还原原曲宏观响度弧线 + `-2.5 dBFS` 以上透明软削波（峰值 `<= -0.5 dBFS`，零削波）。
