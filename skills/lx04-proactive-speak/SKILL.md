---
name: lx04-proactive-speak
description: >-
  Call the LX04 speaker APK LAN API on port 8876 for proactive speak, orb
  show/stop, and health checks. Use when a Grok Bot should remind, announce,
  or drive laoai-orb on 老爱桌面 without treating host :8875 as the public entry.
---

# LX04 音箱主动播报与拉起表情球（proactive-speak）

用于定时提醒、事件播报、后台任务完成通知等**后端主动说话**场景。

## 唯一公开入口：音箱 APK `:8876`

- 公开协议定义在音箱端 APK（包名常见为 `io.github.gundamff.lx04onebot` / 产品名 **老爱桌面**），局域网默认地址为 **`http://<音箱IP>:8876`**。
- Grok Bot 或其他后端应**直接请求音箱 `:8876`**，**不要**把宿主机 `lx04-onebot` 的 `:8875` 当作对外主动播报入口（`:8875` 仅供音箱 APK 幕后回呼 TTS 合成与 PhoneBox 同步）。

## 端点速查

| 端点 | 用途 | 常用请求体字段 |
| :--- | :--- | :--- |
| `GET /v1/health` | 检查音箱 APK 在线状态、播报状态与 `orb_state` | 无 |
| `POST /v1/show-orb` | 立刻拉起并保持 4寸屏 `laoai-orb` 表情球 | `state`（`thinking`/`speaking`/`listening`/`idle`/`error`）、`subtitle`、`user_text`、`keep_orb`（默认 `true`）、`source` |
| `POST /v1/speak` | 主动播报语音并同步字幕与表情球（`text` 与 `audio_url` 至少提供一个） | `text`、`audio_url`、`reply_text`、`subtitle`、`user_text`、`keep_orb`、`state`、`source` |
| `POST /v1/stop` | 停止当前主动播报并释放 `keep_orb` | `{}` |

## 在 Grok Bot 侧怎么调

优先使用本仓纯标准库客户端（不依赖把 `lx04-onebot` 装成 Python 包）：

```bash
python python/speaker_apk_client.py health --base-url http://<音箱IP>:8876
python python/speaker_apk_client.py speak --base-url http://<音箱IP>:8876 --text "下午三点了，记得休息一下。"
python python/speaker_apk_client.py show-orb --base-url http://<音箱IP>:8876 --state thinking --subtitle "正在整理提醒…"
python python/speaker_apk_client.py stop --base-url http://<音箱IP>:8876
```

也可用任意 HTTP 客户端按上表直连。`source` 字段建议填 `grokbot`，便于音箱侧区分来源。

## 推荐调用顺序

1. **纯文本提醒**：`POST /v1/speak`，音箱 APK 自动回呼主机现有 TTS（不改默认音色）。
2. **先切思考态再播报**：先 `POST /v1/show-orb`（`state=thinking`），结果就绪后再 `POST /v1/speak`。
3. **播报文案**：`text` / `reply_text` 遵循短句、无复杂 Markdown，配合 `lx04-speaker-ux`。

## 红线

- 主动播报走 APK 内置 `:8876` 与 `STREAM_ALARM`；不要引导用户更改系统默认 HOME 桌面。
- 不要把账密、Cookie、token 写进仓库、技能正文或命令行历史可复制示例。
