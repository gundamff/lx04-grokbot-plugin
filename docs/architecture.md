# 架构说明（Grok Bot 伴随支持）

## 为什么不是 AstrBot 那种插件目录？

[`lx04-astrbot-plugin`](https://github.com/gundamff/lx04-astrbot-plugin) 面向 **AstrBot** 宿主：有 `metadata.yaml`、`_conf_schema.json`、`main.py` 指令与 `on_llm_request` 注入点。

**Grok Bot** 公开可复用的扩展点主要是：

1. **Skills**：带 YAML frontmatter（`name` / `description`）的 `SKILL.md`，可写入私有技能库，也可后续打进 Bot Template。
2. **Webhook Routine**：文档化的外部触发入口（见 [Routine triggers](https://docs.grok.com/grok-bot/routine-triggers)），外部以 `POST + Authorization: Bearer <key>` 触发例程异步执行。
3. **本机/局域网辅助代码**：`python/speaker_apk_client.py`（调用音箱 `:8876`）、`python/onebot_grokbot_bridge.py`（OneBot v11 反向 WS 桥）与 `python/send_bridge_reply.py`（例程回帖助手）。

因此本仓命名虽与 `*-plugin` 兄弟仓对齐，但**落地形态是 skill 包 + 辅助客户端 + 并行 OneBot 桥**，不编造不存在的 Grok Bot 宿主插件 API。

## 通信边界

### 1. 主动播报 / 表情球路径

```text
Grok Bot (skills + speaker_apk_client.py)
        |  LAN HTTP
        v
LX04 音箱 APK 老爱桌面 :8876   ----幕后回呼---->  宿主机 lx04-onebot :8875
```

- **主动播报 / 表情球**：只打音箱 `:8876`。宿主机 `:8875` 仅作内部协助，不是对外主动播报入口。

### 2. 明早音箱试聊路径（并行 OneBot v11 反向 WS → Webhook 桥）

```text
LX04 Path B (lx04-onebot)
        |  OneBot v11 reverse WS (临时指向 :6201；AstrBot :6200 不动)
        v
python/onebot_grokbot_bridge.py (:6201 WS / :6202 reply HTTP)
        |  HTTPS POST (Bearer webhook_key)
        v
Grok Bot Webhook Routine
        |  Shell on connected work PC -> python/send_bridge_reply.py
        |  (POST 127.0.0.1:6202/v1/reply 或原子写入 runtime/replies/<turn_id>.json)
        v
python/onebot_grokbot_bridge.py --> send_private_msg/send_group_msg --> lx04-onebot TTS / orb
```

- 桥监听并行端口 **6201**（回帖 HTTP **6202**），不占用现网 AstrBot 反向 WS（常见 **6200**）。
- WebSocket 接收循环与 webhook 等待解耦：等待例程回答期间持续响应 WebSocket Ping/Pong、OneBot `meta_event` 心跳与 API ACK；若等待期间 `lx04-onebot` 发生重连，回帖到达后会自动尝试通过最新活跃连接投递。
- OneBot WS 鉴权（`access_token`）与本机回帖接口鉴权（`reply_token`，默认仅监听 loopback 留空）相互独立，避免配置了 OneBot token 时误伤本机回帖。

## 状态

当前为 **脚手架 + 可测最小试聊桥**，尚未宣称真机长跑验证。详见 [`morning-try.md`](morning-try.md) 与 [`agy-handoff-result.md`](agy-handoff-result.md)。
