# 明早用音箱试聊「单位电脑」Grok Bot 助手（最小可试路径）

> [!WARNING]
> **现状诚实说明**：本仓的 OneBot 桥接、回帖脚本、Windows 启动脚本和离线 mock 联调测试均已就绪，但**目前还不能直接用音箱和单位电脑助手对话**。
> 在你本人完成下面 **「必须由用户亲自完成的步骤」**（确认创建 webhook 例程 + 复制 URL/key 写入本机忽略的 `config/secrets.local.json` + 临时切换 `lx04-onebot` 的 `reverse_ws_url`）之前，桥只会工作在 **stub 自检模式**。

## 真实接入方式（仅用公开文档能力，不编造宿主插件 API）

Grok Bot **没有** AstrBot 那种 `metadata.yaml` / `main.py` 宿主插件加载器。官方已文档化的外部唤醒入口是 **Webhook Routine**（见 [Routine triggers](https://docs.grok.com/grok-bot/routine-triggers)）：

1. 在 Grok Bot 里建一条触发器为 **webhook** 的例程。
2. 外部程序向例程 URL 发 `POST`，请求头带 `Authorization: Bearer <webhook_key>`，Body 为 JSON。
3. HTTP `200` 只代表例程**已接受并开始执行**，不代表回答已完成。
4. 例程在已连接的单位电脑上跑完后，通过本机 Shell 把短中文回答送回桥（`POST http://127.0.0.1:6202/v1/reply` 或写入 `runtime/replies/<turn_id>.json`），桥再用标准 OneBot v11 `send_private_msg` / `send_group_msg` 返回给 `lx04-onebot`，复用现有 Path B TTS 与 `laoai-orb` 表情球。

本桥默认使用**并行端口**，不碰现网 AstrBot 主路（常见 **6200**）：

- OneBot v11 反向 WebSocket 监听：`**0.0.0.0:6201**`（`/ws`）
- 本机回帖与健康检查 HTTP：`**127.0.0.1:6202**`（`GET /v1/health`、`POST /v1/reply`）

```text
LX04 Path B (老爱桌面)
   │  OneBot v11 reverse WS (临时切到 :6201；主路 AstrBot :6200 不动)
   ▼
onebot_grokbot_bridge.py (:6201 / :6202)
   │  HTTPS POST (Authorization: Bearer <webhook_key>)
   ▼
Grok Bot Webhook Routine (「单位电脑」助手)
   │  经已连接电脑 Shell 调用 send_bridge_reply.py / POST :6202/v1/reply
   ▼
onebot_grokbot_bridge.py --> send_private_msg --> lx04-onebot TTS / laoai-orb
```

---

## 一眼分清：已自动化 vs 明早必须你亲自做

| 环节 | 状态 | 责任方 | 说明 |
| :--- | :--- | :--- | :--- |
| OneBot v11 反向 WS 桥（`:6201`）+ 回帖 HTTP（`:6202`） | **已就绪** | 仓库代码 | 非阻塞收包（等待期间持续响应 Ping/Pong 与心跳）、支持私聊/群聊、重连兜底投递 |
| 回帖辅助脚本 `python/send_bridge_reply.py` | **已就绪** | 仓库代码 | 避免 Windows PowerShell 内联引号转义坑；HTTP 失败自动回退写文件 |
| Windows 启动脚本 `scripts/start_bridge.ps1` | **已就绪** | 仓库代码 | 不写死任何密钥，缺配置自动以 stub 模式启动 |
| 例程提示词正文 [`docs/routine-prompt.md`](routine-prompt.md) | **已准备好** | 仓库文档 | 明早直接复制到 Grok Bot 例程 |
| 单元与 mock 端到端测试（stub / webhook / 文件回退 / 错误 / 超时 / 重连） | **已通过** | 仓库测试 | 仅覆盖离线 mock，不代表真机已长跑 |
| **创建并确认 Webhook 例程** | **待完成** | **必须用户本人** | 需要你在「单位电脑」Grok Bot 对话里确认保存例程 |
| **复制 Webhook URL 与 key 写入 `config/secrets.local.json`** | **待完成** | **必须用户本人** | 密钥只在例程面板可见，助手和脚本都拿不到 |
| **临时修改 `lx04-onebot` 本地忽略配置 `reverse_ws_url`** | **待完成** | **必须用户本人** | 切到 `:6201` 试聊；试完改回 `6200`/AstrBot |
| **网络连通确认（跨机场景）** | **待确认** | **用户现场确认** | 若 `lx04-onebot` 与单位电脑不在同一台机器，需确保目标机可连单位电脑 TCP `6201` |

---

## 明早试跑步骤

### 第一步：在「单位电脑」Grok Bot 建并确认 Webhook 例程（必须用户本人）

1. 打开「单位电脑」这场 Grok Bot 对话，让助手创建一条 **webhook** 触发器的例程（建议名称：`LX04 speaker chat`），例程指令正文直接复用 [`docs/routine-prompt.md`](routine-prompt.md)。
2. 弹出例程确认卡时，由你本人点**确认/启用**。
3. 打开该例程设置面板，复制 **Webhook URL** 和 **Webhook key**。

### 第二步：在单位电脑填写本机忽略密钥（必须用户本人）

在 `lx04-grokbot-plugin` 仓库根目录：

```powershell
Copy-Item config\secrets.example.json config\secrets.local.json
```

编辑 `config/secrets.local.json`（已被 `.gitignore` 忽略，**切勿提交**）：

```json
{
  "webhook_url": "填入例程面板里的真实 Webhook URL",
  "webhook_key": "填入例程面板里的真实 Webhook key",
  "access_token": "",
  "reply_token": "",
  "speaker_apk_base_url": "http://<音箱局域网IP>:8876"
}
```

- `access_token`：仅当你的 `lx04-onebot` 配置了 OneBot `access_token` 时才填，用于校验 WS 连接；不填则允许免鉴权连接。
- `reply_token`：本机回帖接口 `:6202` 的可选独立口令；因为默认只监听 `127.0.0.1`，明早试跑留空即可。
- 也可以不写文件，改用环境变量 `LX04_GROKBOT_WEBHOOK_URL` 与 `LX04_GROKBOT_WEBHOOK_KEY`（环境变量优先级高于文件）。

### 第三步：在单位电脑启动桥并检查健康状态

```powershell
.\scripts\start_bridge.ps1 -VerboseLog
```

或直接运行 Python（无需额外设置 `PYTHONPATH`）：

```powershell
python python/onebot_grokbot_bridge.py --port 6201 --reply-port 6202 -v
```

另开一个终端检查本机健康接口（不泄露密钥）：

```powershell
Invoke-RestMethod http://127.0.0.1:6202/v1/health
```

- 若 `mode` 为 `webhook` 且 `webhook_configured` 为 `True`：说明配置生效。
- 若 `mode` 为 `stub`：说明还没填真实 URL/key（或仍保留了模板里的占位符），此时可先用来测试音箱到桥的 OneBot 接线。

### 第四步：先测接线（可选 stub 自检）再临时切 `lx04-onebot`

不要改 `lx04-onebot` 仓库默认示例文件，也不要改 AstrBot 服务端口（常见 `6200`）。只修改你本机运行中的 `lx04-onebot` 忽略配置文件（如 `config.local.toml`）：

1. 记录当前的 `onebot.reverse_ws_url`（例如 `ws://<AstrBot主机>:6200/ws`），方便试完恢复。
2. 临时将 `onebot.reverse_ws_url` 改为本桥地址：
   - 同机测试：`ws://127.0.0.1:6201/ws`
   - 跨机局域网：`ws://<运行桥的电脑IP>:6201/ws`（需 Windows 防火墙放行入站 TCP `6201`）
3. **超时提醒（重要）**：`lx04-onebot` 默认 `pipeline.agent_reply_timeout_seconds` 为 `25.0` 秒，而云端 Webhook 例程首次拉起 + 执行 Shell 回帖常需 20～60 秒。建议试聊期间在本地忽略配置里将该值临时调宽到 `90.0`（桥自身默认等待超时为 `90` 秒）。
4. 重载/重启 `lx04-onebot` 客户端后，确认桥终端日志出现 `OneBot client connected`，或健康接口里 `connected_clients` 变为 `1`。

### 第五步：对着 LX04 音箱开口试聊

1. 唤醒音箱，说一句短话（例如：「你好，你是哪台电脑的助手？」）。
2. 正常现象：表情球进入等待 → 桥日志出现 `webhook fire turn_id=...` → 例程在单位电脑执行回帖 → 桥日志出现 `reply received` → 音箱 TTS 播报短中文回答。
3. 常见播报提示对照：
   - 听到 **「桥已在本机就绪，但还没配 webhook」**：仍处于 `stub` 模式，检查 `secrets.local.json` 路径或是否留有占位符。
   - 听到 **「拒绝了这次呼叫 / 地址不存在 / 触发次数到了上限」**：对应 webhook 返回 401/403、404 或 429，对照例程面板核查 URL、key 与小时额度。
   - 听到 **「回复没有在时限内回到音箱桥」**：例程已被唤醒但没成功把 `{turn_id, text}` 送回 `:6202/v1/reply` 或 `runtime/replies/<turn_id>.json`。请打开 Grok Bot 例程运行记录，确认该例程能否在单位电脑上执行 Shell。

### 第六步：试完立刻恢复 AstrBot 主路

1. 将 `lx04-onebot` 本地忽略配置里的 `onebot.reverse_ws_url` 改回原来的 AstrBot 地址（常见端口 `6200`）；如之前调大了 `agent_reply_timeout_seconds`，可按需改回 `25.0`。
2. 重启/重载 `lx04-onebot` 连接，对着音箱说一句确认已切回 AstrBot。
3. 在单位电脑桥终端按 `Ctrl+C` 停止桥进程。AstrBot 服务全程未改动，无需额外操作。

---

## 本地离线自检（无需音箱、无需真实 webhook）

```powershell
python -m unittest discover -s tests -v
```

也可以手动启动 stub 模式并用健康口检查：

```powershell
.\scripts\start_bridge.ps1 -Mode stub -VerboseLog
```
