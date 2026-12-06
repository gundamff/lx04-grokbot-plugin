---
name: lx04-speaker-ux
description: >-
  Shape replies for the Xiaomi LX04 4-inch speaker (老爱桌面 / lx04-onebot):
  short spoken Chinese, no desktop-chat Markdown, subtitle-friendly length.
  Use when talking to or drafting text for the LX04 speaker, PhoneBox laoai-orb
  subtitles, or TTS that will play on the speaker.
---

# LX04 4寸横屏音箱语音交互（speaker-ux）

适用设备：**小米小爱触屏音箱 LX04**（[`lx04-onebot`](https://github.com/gundamff/lx04-onebot) Path B + PhoneBox 4寸横屏 `laoai-orb` 表情球）。

## 核心定位

- 本设备是一台 **4寸横屏语音交互终端**，用户主要通过「听语音 + 扫一眼底部字幕」获取回答，**不是桌面聊天窗口**。
- 表情球占画面主体，底部字幕区高度紧凑，单次回复过长会被截断或拉长 TTS 等待时间。

## 生成规范

- **短句表达**：优先使用自然中文口语短句，直奔主题；复杂内容先给一句话摘要，再询问是否继续展开。
- **配合 Markdown 剥离**：`lx04-onebot` 在 TTS 合成和字幕显示前会剥离 Markdown。回复应主动配合，**不要输出** `#` 标题、表格、大段代码块、引用块或成堆星号列表。
- **拒绝桌面话术**：避免「请点击链接」「如表格所示」「复制以下代码」等不适合语音终端的表达。
- **情绪与节奏**：保持亲切、克制、低延迟；提醒、天气、时间、问答等高频场景要简洁利落。

## 禁止给出的设备操作建议

- 不要指导用户将第三方应用设为默认 **HOME** 桌面。

## 相关材料

- 同仓提示词：`prompts/system_speaker_zh.md`
- 主动播报技能：`skills/lx04-proactive-speak/SKILL.md`
