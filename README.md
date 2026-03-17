# Bot_Bridge (Telegram ↔ Codex/Gemini)

中文 | [English](#english)

## 中文

### 项目简介
`Bot_Bridge` 是一个 Telegram Bot 桥接服务，可把 TG 消息转发到本机 AI 引擎并回传结果。  
支持双引擎：
- `codex`（Codex CLI）
- `gemini`（Gemini CLI）

### 核心能力
- 会话级切换引擎：`/provider codex|gemini`
- 模型切换：`/model <name>`
- 当前引擎新会话：`/new`
- 查看会话状态：`/session`
- 查看最近历史：`/history [n]`
- 运行状态检查：`/status`
- 项目外写操作审批流：`/approve` / `/reject`
- 群聊仅 @Bot 响应，且群内按发言人隔离上下文
- 引擎失败自动回退一次（附 `fallback: <provider>`）
- 回复中包含本机文件路径时，自动发送图片/文档附件

### 快速开始
1. 复制配置：
```bash
cp .env.example .env
```
2. 编辑 `.env`（至少填写 `TELEGRAM_BOT_TOKEN`、`PAIR_CODE`）。
3. 启动：
```bash
bash scripts/run_bridge.sh
```

### 常用命令
- `/help` 查看帮助
- `/provider` 查看/切换引擎
- `/model` 查看/切换模型
- `/new` 新会话
- `/session` 会话信息
- `/history 5` 最近 5 条
- `/status` 服务状态与队列
- `/approve` 执行待审批任务（项目外写）
- `/reject` 拒绝待审批任务
- `/pair <code>` 用户授权

### 安全发布（推送 GitHub 前）
请执行下面清单：
1. 不提交 `.env`（已在 `.gitignore` 中忽略）
2. 确认不提交 `logs/`、`data/`、`output/`、`.playwright-cli/`、`.codex/`
3. 如果 token 曾出现在聊天、日志或截图中，先在 BotFather 轮换 token
4. 推送前再次扫描：
```bash
rg -n --hidden --glob '!.git' "(token|api[_-]?key|[0-9]{8,12}:[A-Za-z0-9_-]{30,})" .
```

### 测试
```bash
uv run --with pytest pytest -q
python3 -m compileall tg_codex_bridge tests
```

---

## English

### Overview
`Bot_Bridge` is a Telegram bot bridge that forwards Telegram messages to local AI CLIs and sends responses back to Telegram.  
Supported providers:
- `codex` (Codex CLI)
- `gemini` (Gemini CLI)

### Key Features
- Provider switching per principal: `/provider codex|gemini`
- Model switching: `/model <name>`
- Reset current provider session: `/new`
- Session inspection: `/session`
- Recent history: `/history [n]`
- Runtime status/queue: `/status`
- External-write approval flow: `/approve` / `/reject`
- Group mode: reply only when mentioned; per-speaker session isolation
- One-time automatic fallback when primary provider fails
- Auto-send local file paths in responses as Telegram attachments (image/document)

### Quick Start
1. Copy environment template:
```bash
cp .env.example .env
```
2. Fill `.env` (at minimum `TELEGRAM_BOT_TOKEN` and `PAIR_CODE`).
3. Run:
```bash
bash scripts/run_bridge.sh
```

### Security Checklist (Before GitHub Push)
1. Do not commit `.env` (already ignored by `.gitignore`)
2. Ensure runtime/state folders are not committed:
   `logs/`, `data/`, `output/`, `.playwright-cli/`, `.codex/`
3. Rotate tokens if they were ever exposed in logs/chats/screenshots
4. Re-scan repository:
```bash
rg -n --hidden --glob '!.git' "(token|api[_-]?key|[0-9]{8,12}:[A-Za-z0-9_-]{30,})" .
```

### Tests
```bash
uv run --with pytest pytest -q
python3 -m compileall tg_codex_bridge tests
```
