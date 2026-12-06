# 交接结果：LX04 音箱 ↔「单位电脑」Grok Bot 明早最小可试路径

> **诚实结论**：本仓 OneBot 反向 WS 桥、回帖脚本、Windows 启动脚本、文档与离线 mock 联调测试已全部完成并跑通；但在你明天早上本人完成 **① 确认创建 Grok Bot Webhook 例程、② 复制 URL/key 写入本机忽略的 `config/secrets.local.json`、③ 临时将 `lx04-onebot` 的 `reverse_ws_url` 指向 `:6201`** 这三步之前，**还不能**真的用音箱与单位电脑助手对话。

## 一、本次审查发现与代码改进

对照 `lx04-onebot` 的 OneBot v11 协议实现（`reverse_ws.py` / `local_echo_server.py` / `stdlib_ws.py` / `protocol.py`）审查了已有桥代码，修正并补全了以下关键问题：

1. **修复 WS 接收循环在等待 webhook 期间阻塞的问题**（`python/onebot_grokbot_bridge.py`）
   - 原实现在 `while True: conn.recv()` 循环内同步 `await self._answer()`；若例程耗时超过 20～40 秒，会阻塞 Ping/Pong 与 OneBot 心跳帧，导致 `websockets` 客户端主动断连。
   - 现改为异步任务派发每轮消息，接收循环始终响应 Ping/Pong、心跳与 API ACK。
2. **修复 `reply_port=0` 绑定端口未回填的问题**
   - 现统一通过 `bound_ws_port` / `bound_reply_port` 读取实际监听端口，并写入健康接口与 webhook `reply_http`。
3. **消除快回帖竞态条件与 Windows UTF-8 BOM 陷阱**
   - 在触发 `post_webhook()` 之前先在 `ReplyInbox` 注册 `turn_id` Future，避免快回帖丢失。
   - 读取 `config/secrets.local.json` 与 `runtime/replies/<turn_id>.json` 均使用 `utf-8-sig`，避免 Windows PowerShell 默认 UTF-8 BOM 导致 `JSONDecodeError`；文件写入采用临时文件 + `os.replace` 原子替换，并对 `turn_id` 做字符集校验防路径穿越。
4. **拆分 OneBot `access_token` 与本机回帖 `reply_token`**
   - 原实现复用了 `access_token`，若用户为 OneBot 配置了 token，会导致本机 `:6202/v1/reply` 意外返回 401。现分离为独立可选的 `reply_token`（`:6202` 默认仅绑定 `127.0.0.1`），同时 OneBot WS 同时兼容 `Authorization: Bearer` 头与 `?access_token=` 查询参数。
5. **补齐占位符识别、错误分级、重连兜底与健康接口**
   - 复制示例文件未替换占位符时自动保持 `stub` 模式并打印告警，不再误发无效 webhook。
   - 区分 401/403（密钥错误）、404（URL 错误）、429（小时额度超限）与超时，返回清晰中文语音提示。
   - 若等待例程期间 `lx04-onebot` 因超时自动重连，回帖到达后可兜底投递到最新活跃 OneBot 连接。
   - `GET /v1/health` 返回无密钥状态快照（`mode`、`ws_port`、`reply_port`、`webhook_configured`、`connected_clients`、`pending_turns`）。
   - 修复 `config/secrets.example.json` 中遗留的非 Grok Bot 占位域名。
6. **新增例程回帖助手与 Windows 启动脚本**
   - `python/send_bridge_reply.py`：支持 `--stdin` 读正文规避 PowerShell 引号转义问题；HTTP `:6202` 失败时自动回退原子写文件。
   - `scripts/start_bridge.ps1`：无硬编码密钥的一键启动脚本，默认 `:6201` / `:6202`，不碰 `:6200`。
7. **补强 `python/stdlib_ws.py`**
   - 客户端握手校验 `Sec-WebSocket-Accept`、服务端 `stop()` 主动关闭活跃连接、新增 `is_closed` 与 `ping()`。

## 二、测试结果

在单位机上执行：

```powershell
python -m unittest discover -s tests -v
```

- **结果**：全部通过（23 个测试，0 失败、0 错误，均使用临时目录隔离，无残留文件）。
- **覆盖范围**：
  - 默认端口确认（`6201` / `6202`，不占 `6200`）
  - 文本段 / CQ 码提取、占位符识别、`turn_id` 合法性、UTF-8 BOM secrets 加载与环境变量覆盖
  - `stub` 模式 OneBot 往返 + `/v1/health` 诊断接口
  - Mock Webhook + Mock OneBot 客户端完整私聊往返（含等待期间心跳 + WS Ping 保活验证）
  - Mock Webhook 群聊 + UTF-8 BOM 文件回帖兜底往返
  - Webhook 401 鉴权失败与回复超时中文语音提示
  - 客户端等待期间断线重连后的兜底投递
  - `send_bridge_reply.py` HTTP 不可达时的文件兜底
  - `:8876` 客户端单测与公开文档/仓边界检查

## 三、明早怎么试（简版，详版见 [`morning-try.md`](morning-try.md)）

1. 在「单位电脑」Grok Bot 对话里，用 [`routine-prompt.md`](routine-prompt.md) 的正文创建并**确认启用**一条 **webhook** 例程。
2. 从例程面板复制 Webhook URL 与 key，写入本机忽略的 `config/secrets.local.json`（参考 `config/secrets.example.json`）。
3. 在单位电脑启动桥：`.\scripts\start_bridge.ps1 -VerboseLog`，确认 `http://127.0.0.1:6202/v1/health` 显示 `mode=webhook`。
4. **临时**把运行中 `lx04-onebot` 本地忽略配置里的 `onebot.reverse_ws_url` 改为 `ws://<单位电脑IP>:6201/ws`（建议顺手将 `pipeline.agent_reply_timeout_seconds` 临时调宽到 `90.0`）；确认防火墙放行 TCP `6201`。
5. 唤醒 LX04 音箱说一句短话，听取单位电脑助手回答。
6. 试完把 `reverse_ws_url` 改回 AstrBot（常见端口 `6200`），重启 `lx04-onebot` 连接并 `Ctrl+C` 关掉桥进程即可恢复主路。

## 四、明确还缺什么（无法由本轮自动化代劳）

- **用户确认创建 Grok Bot Webhook 例程**（需要本人点确认卡）。
- **用户复制 Webhook URL 与 key 到本机 `config/secrets.local.json`**（密钥仅在例程面板可见）。
- **用户临时切换 `lx04-onebot` 本地忽略配置中的 `reverse_ws_url`（以及跨机场景确认 TCP `6201` 可达）**。
- **明早真机实测**：包含 Grok Bot 云端 webhook 触发延迟、通过单位电脑 Shell 回帖到 `:6202` 的实际链路以及真机 TTS 播报体验。
