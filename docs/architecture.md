# 架构说明（Grok Bot 伴随支持）

## 为什么不是 AstrBot 那种插件目录？

[`lx04-astrbot-plugin`](https://github.com/gundamff/lx04-astrbot-plugin) 面向 **AstrBot** 宿主：有 `metadata.yaml`、`_conf_schema.json`、`main.py` 指令与 `on_llm_request` 注入点。

**Grok Bot** 公开可复用的扩展点主要是：

1. **Skills**：带 YAML frontmatter（`name` / `description`）的 `SKILL.md`，可写入私有技能库，也可后续打进 Bot Template。
2. **Bot Templates**：打包技能、记忆与标准插件的分享形态（本仓脚手架阶段仅预留说明，不宣称已发布模板）。
3. **本机/局域网辅助代码**：例如本仓 `python/speaker_apk_client.py`，由 Bot 在可访问音箱局域网的环境里通过命令行调用。

因此本仓命名虽与 `*-plugin` 兄弟仓对齐，但**落地形态是 skill 包 + 辅助客户端**，不是伪造一套不存在的 Grok Bot 宿主插件 API。

## 通信边界

```text
Grok Bot (skills + optional CLI helpers)
        |  LAN HTTP
        v
LX04 音箱 APK 老爱桌面 :8876   ----幕后回呼---->  宿主机 lx04-onebot :8875
        ^
        |  主轮次对话仍走 OneBot 等主体仓路径（本仓不替代）
```

- **主动播报 / 表情球**：只打音箱 `:8876`。
- **主对话**：继续由 [`lx04-onebot`](https://github.com/gundamff/lx04-onebot) 的 Path B + OneBot（或其他已接入后端）负责；本仓不实现 OneBot 服务端。

## 状态

当前为 **脚手架 / 未宣称真机长跑验证**。本地单元测试覆盖 URL 规范化、TTS 分段预览、mock HTTP 客户端与仓边界检查。


## Morning chat bridge (OneBot → webhook)

Documented Grok Bot inbound path is a **webhook routine** (not a custom host plugin API).

`python/onebot_grokbot_bridge.py` listens for OneBot v11 reverse WebSocket on a **parallel** port (default **6201**) so an existing AstrBot reverse-WS (often **6200**) is untouched. It POSTs ASR text to the routine webhook, waits for `POST /v1/reply` on localhost **6202** (or a reply file under `runtime/replies/`), then returns `send_private_msg` to `lx04-onebot` for the existing TTS / orb path.

See [`morning-try.md`](morning-try.md) and [`routine-prompt.md`](routine-prompt.md).
