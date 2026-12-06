# lx04-grokbot-plugin

面向 **小米小爱触屏音箱 LX04**（[`lx04-onebot`](https://github.com/gundamff/lx04-onebot) / 产品名 **老爱桌面**）的独立 **Grok Bot** 伴随支持仓库。

> [!WARNING]
> **当前状态：脚手架（Scaffold）**
> - 本仓提供可导入的 Grok Bot **Skills**（`SKILL.md`）、4寸音箱系统提示词参考、以及音箱 APK `:8876` 的纯标准库辅助客户端。
> - **尚未宣称** Grok Bot ↔ LX04 真机端到端长跑已完成验证。
> - **明确边界**：本仓只做 Grok Bot 侧支持；**不包含** AstrBot 插件、DSH 酒馆插件、Hermes 或刷机逻辑。严禁提交 API Key、Token、Cookie 或 APK。

---

## 相关仓库

| 仓库 | 职责边界 | 地址 |
| :--- | :--- | :--- |
| **lx04-grokbot-plugin（本仓库）** | Grok Bot 侧技能包 + `:8876` 辅助客户端 | [gundamff/lx04-grokbot-plugin](https://github.com/gundamff/lx04-grokbot-plugin) |
| **lx04-onebot** | 音箱主体应用（Path B、PhoneBox `laoai-orb`、OneBot、TTS、APK `:8876`） | [gundamff/lx04-onebot](https://github.com/gundamff/lx04-onebot) |
| **lx04-flash** | 刷机与设备准备 | [gundamff/lx04-flash](https://github.com/gundamff/lx04-flash) |
| **lx04-astrbot-plugin** | AstrBot 宿主插件（形态不同，能力意图对齐） | [gundamff/lx04-astrbot-plugin](https://github.com/gundamff/lx04-astrbot-plugin) |

其他 agent 插件请另建仓库，不要塞进 `lx04-onebot` 基础终端。

---

## Grok Bot 真实承载方式

Grok Bot **没有** AstrBot 那种 `data/plugins/` + `metadata.yaml` + `main.py` 的官方自定义宿主插件加载器。本仓按公开可复用的扩展点组织：

1. **Skills（主路径）**：`skills/*/SKILL.md`（YAML `name` / `description` + Markdown 步骤），导入 Grok Bot 私有技能库；后续可再打进 Bot Template。
2. **提示词参考**：`prompts/system_speaker_zh.md`（4寸横屏语音终端约束）。
3. **辅助脚本**：`python/speaker_apk_client.py`（纯标准库），在可访问音箱局域网的机器上调用 `:8876`。

详细说明见 [`docs/architecture.md`](docs/architecture.md)。

### 内置技能

| 技能目录 | 作用 |
| :--- | :--- |
| [`skills/lx04-speaker-ux`](skills/lx04-speaker-ux/SKILL.md) | 4寸横屏口语/字幕回复规范 |
| [`skills/lx04-proactive-speak`](skills/lx04-proactive-speak/SKILL.md) | 直连音箱 APK `:8876` 主动播报与表情球 |
| [`skills/lx04-grokbot-setup`](skills/lx04-grokbot-setup/SKILL.md) | 接线步骤、与 AstrBot 插件差异、仓边界 |

导入方式（任选其一，以当前 Grok Bot 产品界面为准）：

- 在与 Bot 的对话中附上本仓 `SKILL.md`，请 Bot **保存为私有技能**；或
- 按 Grok Bot / Cursor 技能文档，将技能目录放到个人技能库后启用。

本脚手架**不**伪造不存在的「一键安装到 Grok Bot 插件市场」API。



## 明早音箱试聊（OneBot 桥）

真实唤醒 Grok Bot 的方式是 **webhook 例程**（见官方 Routine triggers 文档），不是伪造宿主插件 API。

1. 运行 `python/onebot_grokbot_bridge.py`（默认 OneBot `:6201` + 回帖 HTTP `:6202`）。
2. 将 webhook URL/key 写入本机忽略的 `config/secrets.local.json`。
3. **临时**把 `lx04-onebot` 的 `reverse_ws_url` 指到该桥；试完改回 AstrBot。
4. 详细清单与「还缺用户本人哪一步」见 [`docs/morning-try.md`](docs/morning-try.md)。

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

- 无 AstrBot 式聊天指令（`/lx04_speak` 等）；Grok Bot 侧通过技能 + CLI/HTTP 完成同等意图
- 尚未提供已发布的 Bot Template 打包
- 尚未做 Grok Bot 真机提醒/播报长跑验证
- 主轮次对话仍由主体仓 OneBot（或其他后端）承载，本仓不实现对话网关

---

## 本地测试（无需音箱）

```bash
python -m unittest discover -s tests -v
```

覆盖：URL 规范化、TTS 分段预览、mock HTTP 客户端、技能 frontmatter 与 README 仓边界检查。

---

## 目录结构

```text
lx04-grokbot-plugin/
├── README.md
├── plugin.json                 # 仓元数据 / lx04-onebot 指针友好清单（platform=grokbot）
├── .gitignore
├── docs/architecture.md
├── prompts/system_speaker_zh.md
├── skills/
│   ├── lx04-speaker-ux/SKILL.md
│   ├── lx04-proactive-speak/SKILL.md
│   └── lx04-grokbot-setup/SKILL.md
├── python/speaker_apk_client.py
├── config/grokbot-companion.example.toml
└── tests/test_speaker_apk_client.py
```

---

## 许可证状态

- **许可待定（License TBD）**：与当前各 `lx04-*` 公开仓一致，暂不添加根目录 `LICENSE`。
