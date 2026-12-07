# lx04-grokbot-plugin

面向 **小米小爱触屏音箱 LX04**（[`lx04-onebot`](https://github.com/gundamff/lx04-onebot) / 产品名 **老爱桌面**）的独立 **Grok Bot** 伴随支持仓库。

> [!WARNING]
> **当前状态：脚手架 + 最小可试 OneBot 桥（尚未宣称真机长跑已通过）**
> - 本仓提供可导入的 Grok Bot **Skills**（`SKILL.md`）、4寸音箱系统提示词参考、音箱 APK `:8876` 纯标准库辅助客户端，以及面向明早试聊的 **OneBot v11 反向 WS → Webhook 例程桥**（默认并行端口 `:6201` / `:6202`，不占 AstrBot 常见的 `:6200`）。
> - **诚实边界**：在用户本人于 Grok Bot 里确认创建 webhook 例程、把 URL/key 写入本机忽略的 `config/secrets.local.json`、并临时将 `lx04-onebot` 的 `reverse_ws_url` 指向 `:6201` 之前，**还不能**直接用音箱与单位电脑助手对话（此时桥仅以 stub 模式回应自检提示）。
> - **明确边界**：本仓只做 Grok Bot 侧支持；**不包含** AstrBot 插件、DSH 酒馆插件、自定义 KWS、全双工 realtime 或刷机逻辑。严禁提交 API Key、Token、Cookie、Webhook Key 或 APK。

---

## 相关仓库

| 仓库 | 职责边界 | 地址 |
| :--- | :--- | :--- |
| **lx04-grokbot-plugin（本仓库）** | Grok Bot 侧技能包 + `:8876` 客户端 + OneBot→Webhook 试聊桥 | [gundamff/lx04-grokbot-plugin](https://github.com/gundamff/lx04-grokbot-plugin) |
| **lx04-onebot** | 音箱主体应用（Path B、PhoneBox `laoai-orb`、OneBot、TTS、APK `:8876`） | [gundamff/lx04-onebot](https://github.com/gundamff/lx04-onebot) |
| **lx04-flash** | 刷机与设备准备 | [gundamff/lx04-flash](https://github.com/gundamff/lx04-flash) |
| **lx04-astrbot-plugin** | AstrBot 宿主插件（形态不同，能力意图对齐） | [gundamff/lx04-astrbot-plugin](https://github.com/gundamff/lx04-astrbot-plugin) |

其他 agent 插件请另建仓库，不要塞进 `lx04-onebot` 基础终端。

---

## Grok Bot 真实承载方式

Grok Bot **没有** AstrBot 那种 `data/plugins/` + `metadata.yaml` + `main.py` 的官方自定义宿主插件加载器。本仓只使用公开可复用的真实扩展点：

1. **Skills（能力规范）**：`skills/*/SKILL.md`（YAML `name` / `description` + Markdown 步骤），导入 Grok Bot 私有技能库；后续可再打进 Bot Template。
2. **Webhook Routine（音箱对话唤醒路径）**：见官方 [Routine triggers](https://docs.grok.com/grok-bot/routine-triggers)，由本仓 `python/onebot_grokbot_bridge.py` 承接标准 OneBot v11 反向 WS 并转发到 webhook，再等待回帖送回 `lx04-onebot`。
3. **提示词与辅助脚本**：`prompts/system_speaker_zh.md`、`python/speaker_apk_client.py`（直连 `:8876`）、`python/send_bridge_reply.py`（例程回帖助手）。

详细说明见 [`docs/architecture.md`](docs/architecture.md)。

### 内置技能

| 技能目录 | 作用 |
| :--- | :--- |
| [`skills/lx04-speaker-ux`](skills/lx04-speaker-ux/SKILL.md) | 4寸横屏口语/字幕回复规范 |
| [`skills/lx04-proactive-speak`](skills/lx04-proactive-speak/SKILL.md) | 直连音箱 APK `:8876` 主动播报与表情球 |
| [`skills/lx04-grokbot-setup`](skills/lx04-grokbot-setup/SKILL.md) | 接线步骤、与 AstrBot 插件差异、仓边界 |

导入方式（任选其一，以当前 Grok Bot 产品界面为准）：

- 在与 Bot 的对话中附上本仓 `SKILL.md`，请 Bot **保存为私有技能**；或
- 按 Grok Bot 技能文档，将技能目录放到个人技能库后启用。

本仓**不**伪造不存在的「一键安装到 Grok Bot 插件市场」API。

---

## 明早音箱试聊（OneBot → Webhook 并行桥）

路径：`lx04-onebot`（Path B）→ `ws://127.0.0.1:6201/ws`（`onebot_grokbot_bridge.py`）→ Grok Bot **webhook 例程** → 回帖到本地 HTTP `http://127.0.0.1:6202/v1/reply` → `lx04-onebot` TTS 播报。桥刻意使用**并行端口**，不改坏现网 AstrBot 主路（默认 `:6200`）：

1. 在 Grok Bot 里创建并确认 **webhook** 例程（提示词正文见 [`docs/routine-prompt.md`](docs/routine-prompt.md)）。
2. 复制 `config/secrets.example.json` 为本机忽略的 `config/secrets.local.json`，填入例程面板里的 Webhook URL 和 key（或改用环境变量 `LX04_GROKBOT_WEBHOOK_URL` / `LX04_GROKBOT_WEBHOOK_KEY`，切勿提交密钥）。
3. 启动桥（Windows 一键脚本或直接跑 Python，默认 OneBot `:6201` + 回帖 HTTP `:6202`）：
   ```powershell
   .\scripts\start_bridge.ps1 -VerboseLog
   # 或直接运行 Python：
   # python python/onebot_grokbot_bridge.py --port 6201 --reply-port 6202 -v
   ```
   未配真实 webhook 时默认进入 **stub** 模式，返回「桥已就绪但缺 webhook」用于自检接线。
4. **临时**把本机 `lx04-onebot` 忽略配置里的 `onebot.reverse_ws_url` 指到 `ws://127.0.0.1:6201/ws`（同机）或 `ws://<跑桥电脑IP>:6201/ws`（局域网）；**试完改回 `:6200`（AstrBot）即可**。
5. 完整明早步骤、**用户必须亲自完成的清单**与排障说明见 [`docs/morning-try.md`](docs/morning-try.md)；最近一次交接摘要见 [`docs/agy-handoff-result.md`](docs/agy-handoff-result.md)。

### 实测耗时摘要（2026-12-07）

在 2026-12-07（UTC+8）同一套 Path B 音箱链路下的 3 轮真机试聊实测中（回复内容均切题）：

- **云端例程等待（`cloud wait`，webhook 触发 → `/v1/reply`）**：约 **47–77 s**（实测 `47.035 s` / `54.328 s` / `77.096 s`）
- **整轮提交到首段播报就绪（`chat_wait_s`）**：约 **50–80 s**（实测 `50.14 s` / `56.81 s` / `80.10 s`）
- **首段 TTS 合成（`tts_first_seg_ms`）**：约 **2 s**（实测 `1865–2351 ms`），本地桥自身开销 `< 1 s`

主要延迟集中在 **Grok Bot 云端例程等待**，而非本地 Path B、OneBot 桥或 TTS 合成。与 AstrBot、官方 DSH headless 的完整分阶段对比见：[Path B 三种音箱对话后端分阶段耗时对比（2026-12-07）](https://github.com/gundamff/lx04-onebot/blob/main/docs/path-b-backend-latency-compare-20261207.md)。

---

## `:8876` 主动播报契约摘要

与 [`lx04-astrbot-plugin`](https://github.com/gundamff/lx04-astrbot-plugin) 对齐的公开局域网契约（定义在音箱 APK **老爱桌面**上）：

| 端点 | 用途 |
| :--- | :--- |
| `GET /v1/health` | 健康检查与播报 / orb 状态 |
| `POST /v1/show-orb` | 拉起并保持 `laoai-orb` |
| `POST /v1/speak` | 主动播报（`text` 或 `audio_url`） |
| `POST /v1/stop` | 停止播报并释放 `keep_orb` |

宿主机 `lx04-onebot` 的 `:8875` **仅作内部协助**，不是对外主动播报入口。

```bash
python python/speaker_apk_client.py health --base-url http://<音箱IP>:8876
python python/speaker_apk_client.py speak --base-url http://<音箱IP>:8876 --text "测试一下主动播报。"
```

本地配置示例见 [`config/grokbot-companion.example.toml`](config/grokbot-companion.example.toml)（复制为 `*.local.toml`，已被 `.gitignore` 忽略）。

---

## 与 AstrBot 插件的对齐

**对齐：**

- 音箱系统提示词 / 语音 UX 约束
- 直连 `:8876` 主动播报与 orb 状态
- 与 `lx04-onebot`、`lx04-flash` 的仓边界

**刻意不同 / 留给下一步：**

- 无 AstrBot 式宿主聊天指令（`/lx04_speak` 等）；Grok Bot 侧通过技能 + CLI/HTTP 完成同等意图
- 音箱主轮次对话接入通过并行端口的 OneBot → Webhook 桥实现，不改动 `lx04-onebot` 默认指向，也不影响现网 AstrBot 主路
- 尚未提供已发布的 Bot Template 打包，尚未宣称真机长跑验证

---

## 本地测试（无需音箱、无需真实 webhook）

```bash
python -m unittest discover -s tests -v
```

覆盖：`:8876` 客户端、URL 规范化、TTS 分段预览、技能 frontmatter 与公开仓边界检查，以及 OneBot 反向 WS 桥的 stub / mock webhook HTTP 往返 / 群聊与文件回退 / 错误与超时 / 断线重连兜底投递测试。

---

## 目录结构

```text
lx04-grokbot-plugin/
├── README.md
├── plugin.json                        # 仓元数据 / lx04-onebot 指针友好清单（platform=grokbot）
├── .gitignore
├── config/
│   ├── grokbot-companion.example.toml
│   └── secrets.example.json           # 复制为 secrets.local.json（已 gitignore）
├── docs/
│   ├── architecture.md
│   ├── morning-try.md                 # 明早试聊步骤与人工必做清单
│   ├── routine-prompt.md              # Webhook 例程提示词正文
│   └── agy-handoff-result.md          # 实现审查、测试结果与交接摘要
├── prompts/
│   └── system_speaker_zh.md
├── python/
│   ├── onebot_grokbot_bridge.py       # OneBot v11 反向 WS (:6201) -> Webhook 桥
│   ├── send_bridge_reply.py           # 例程回帖助手（HTTP :6202 + 文件兜底）
│   ├── speaker_apk_client.py          # 音箱 APK :8876 纯标准库客户端
│   └── stdlib_ws.py                   # 纯标准库 RFC 6455 WebSocket
├── scripts/
│   └── start_bridge.ps1               # Windows 启动脚本（无硬编码密钥）
├── skills/
│   ├── lx04-speaker-ux/SKILL.md
│   ├── lx04-proactive-speak/SKILL.md
│   └── lx04-grokbot-setup/SKILL.md
└── tests/
    ├── test_onebot_bridge.py
    └── test_speaker_apk_client.py
```

---

## 许可证状态

- **许可待定（License TBD）**：与当前各 `lx04-*` 公开仓一致，暂不添加根目录 `LICENSE`。
