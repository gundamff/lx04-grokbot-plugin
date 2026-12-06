---
name: lx04-grokbot-setup
description: >-
  Wire a Grok Bot to 老爱桌面 (LX04 / lx04-onebot): install speaker skills,
  point at speaker APK :8876, and keep host/flash repos separate. Use when
  setting up Grok Bot support for LX04 or explaining how this repo differs
  from the AstrBot plugin.
---

# 把 Grok Bot 接到老爱桌面（setup）

## 仓库分工（先分清再动手）

| 仓库 | 职责 |
| :--- | :--- |
| [`lx04-onebot`](https://github.com/gundamff/lx04-onebot) | 音箱主体与宿主机运行时（Path B、OneBot、TTS、PhoneBox `laoai-orb`、APK `:8876`） |
| [`lx04-flash`](https://github.com/gundamff/lx04-flash) | 刷机与设备准备 |
| [`lx04-astrbot-plugin`](https://github.com/gundamff/lx04-astrbot-plugin) | AstrBot 宿主插件（`metadata.yaml` / `main.py` 指令） |
| **本仓 `lx04-grokbot-plugin`** | **Grok Bot 侧**技能包 + `:8876` 辅助客户端（不是 AstrBot 式插件） |

## Grok Bot 真实承载方式（不要编造宿主 API）

Grok Bot **没有** AstrBot 那种 `data/plugins/` + `metadata.yaml` 的自动加载插件形态。本仓落地方式是：

1. **Skills（主路径）**：把 `skills/*/SKILL.md` 保存进 Grok Bot 的私有技能库（聊天里让 Bot 按文件保存，或按产品文档导入个人/团队技能）。
2. **提示词**：需要时把 `prompts/system_speaker_zh.md` 作为音箱向系统提示词参考，由 Bot 记忆或技能引用，而不是假装存在官方「注入钩子」。
3. **辅助脚本**：用 `python/speaker_apk_client.py`（纯标准库）在可访问音箱局域网的机器上探测/播报。
4. **Bot 模板（可选，后续）**：验证技能可用后，再考虑把技能打进可分享的 Bot Template；本脚手架阶段不宣称已发布模板。

## 最小接线步骤

1. 确认音箱 APK（老爱桌面）已在 LX04 上运行，且宿主机 `lx04-onebot` Path B / OneBot 主对话链路按主体仓文档可用。
2. 在与音箱同一局域网的机器上：`python python/speaker_apk_client.py health --base-url http://<音箱IP>:8876`。
3. 将本仓三个技能导入 Grok Bot：`lx04-speaker-ux`、`lx04-proactive-speak`、`lx04-grokbot-setup`。
4. 复制 `config/grokbot-companion.example.toml` 为本地忽略文件，只填音箱 `:8876` 地址；**不要提交密钥**。
5. 用一句短提醒试 `speak`；主轮次对话仍走 `lx04-onebot` ↔ 所选后端（例如 OneBot），本仓不替代主体仓。

## 与 AstrBot 插件的对齐与差异

**对齐（能力意图相同）：**

- 4寸音箱口语/字幕约束
- 直连 `:8876` 主动播报与表情球
- 与 `lx04-onebot` / `lx04-flash` 三仓边界一致

**差异（形态不同）：**

- AstrBot：宿主插件入口 + WebUI 配置 Schema + 聊天指令（`/lx04_speak` 等）
- Grok Bot：可共享 `SKILL.md` + 可选 Bot Template + 本机/局域网辅助脚本；**无**官方自定义宿主插件加载器可挂 `main.py`

## 本阶段明确不做

- 不宣称已完成 Grok Bot ↔ LX04 端到端长跑验证
- 不把 DSH / Hermes / 额度看板塞进本仓
- 不把主体运行时或刷机逻辑并回本仓
