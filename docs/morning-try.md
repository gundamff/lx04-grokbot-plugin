# 明早用音箱试聊「单位电脑」助手（最小可试路径）

> 状态：桥接代码已落地，**还不能假装已经能对话**。完整走通需要你本人在 Grok Bot 里确认一条 **webhook 例程**，并把例程面板里的 URL / 密钥写入本机忽略文件。

## 真实接入方式（不编造）

Grok Bot **没有** AstrBot 那种宿主插件加载器。对外唤醒已文档化的方式是：

1. 建一条带 **webhook** 触发器的 Routine（[Routine triggers](https://docs.grok.com/grok-bot/routine-triggers)）。
2. 外部进程 `POST` 到例程 URL，头：`Authorization: Bearer <webhook_key>`，可选 JSON body。
3. `200` 只表示例程**已接受**并开始跑，不表示回答已完成。

本仓 `python/onebot_grokbot_bridge.py` 扮演「假 AstrBot」：吃标准 OneBot v11 **反向 WebSocket**，把识别文本打到上述 webhook，再等例程把回答 POST 回本机 `http://127.0.0.1:6202/v1/reply`，最后用 `send_private_msg` 交回 `lx04-onebot` 走现有 TTS / 表情球。

默认监听 **6201**，刻意避开现网 AstrBot 反向 WS（常见 **6200**），避免改坏主路。

```text
LX04 Path B  --OneBot reverse WS-->  bridge :6201  --HTTPS webhook-->  Grok Bot routine
                                         ^                                   |
                                         |         POST /v1/reply :6202      |
                                         +-------- (Shell on work PC) <------+
                                         |
                                         +--> send_private_msg --> lx04-onebot TTS / orb
```

## 明早试跑清单

### A. 你必须本人完成的（机器人代劳不了）

1. **在「单位电脑」这场 Grok Bot 对话里确认创建 webhook 例程**（若助手弹出确认卡，点允许）。例程意图见 [`routine-prompt.md`](routine-prompt.md)。
2. 打开该例程面板，复制 **Webhook URL** 与 **Webhook key**（助手看不到密钥，只能你复制）。
3. 在跑桥的电脑上写入忽略文件 `config/secrets.local.json`（可参考 `config/secrets.example.json`），填入 URL 与 key；可选填 `speaker_apk_base_url`。
4. **临时切换** `lx04-onebot` 的 `onebot.reverse_ws_url` 到桥地址，例如 `ws://<跑桥电脑的局域网IP>:6201/ws`（不要改 AstrBot 自己的监听；试完可改回 AstrBot）。若 `lx04-onebot` 与桥在同一台机，也可用 `ws://127.0.0.1:6201/ws`。
5. 确认音箱 Path B / 宿主机桥接仍按主体仓方式在跑；音箱与跑 `lx04-onebot` 的电脑同网。

### B. 启动桥（单位机示例）

```powershell
cd <this-repo>
$env:PYTHONPATH = "python"
python python/onebot_grokbot_bridge.py --port 6201 --reply-port 6202 -v
```

未配置 webhook 时默认 **stub** 模式：仍会 OneBot 回一句「桥已就绪但缺 webhook」，用来验证接线，但不是真助手。

### C. 音箱侧怎么说

1. 唤醒音箱，说一句短话（例如「你好，你是谁」）。
2. 期望：表情球 → 例程被 webhook 拉起 → 短中文回答经 OneBot 回到 `lx04-onebot` → TTS 播报。
3. 若只听到 stub 提示：secrets 未配或 mode 仍是 stub。
4. 若听到「呼叫失败」：例程未启用 / URL 或 key 错 / 小时额度撞限。
5. 若听到「醒来但回复没回来」：例程没有把 `{turn_id,text}` POST 回 `:6202/v1/reply`（或没写 `runtime/replies/<turn_id>.json`）。此时请打开例程运行记录，并确认 Grok Bot 能对跑桥那台电脑执行 Shell。

### D. 试完恢复 AstrBot 主路

把 `reverse_ws_url` 改回 AstrBot 地址（现网常见端口 **6200**），重启/重载 `lx04-onebot` 客户端连接即可。桥进程可关掉。AstrBot 服务本身无需改端口。

## 本阶段明确还缺什么

| 项 | 谁做 | 说明 |
| :--- | :--- | :--- |
| Webhook 例程确认卡 | **用户** | 助手可起草，保存常需你点确认 |
| Webhook URL / key 写入 secrets | **用户** | 密钥只在例程面板，助手读不到 |
| `reverse_ws_url` 临时切到 :6201 | **用户或助手代改本地忽略配置** | 不改仓库默认；试完改回 |
| 例程用 Shell 回帖到 :6202 | 例程运行时 | 需 Grok Bot 已连接跑桥电脑 |
| 端到端真机长跑验证 | 明早实机 | 今夜不宣称已验证 |

## 本地自检（不必音箱）

```powershell
$env:PYTHONPATH = "python"
python -m unittest discover -s tests -v
python python/onebot_grokbot_bridge.py --mode stub --port 0
```

端口 `0` 仅用于开发；实机联调请固定 `6201`。
