from __future__ import annotations

from dataclasses import dataclass


ALIAS_TO_COMMAND = {
    "help": "help",
    "帮助": "help",
    "provider": "provider",
    "engine": "provider",
    "引擎": "provider",
    "model": "model",
    "模型": "model",
    "new": "new",
    "新会话": "new",
    "session": "session",
    "会话": "session",
    "history": "history",
    "历史": "history",
    "status": "status",
    "状态": "status",
    "approve": "approve",
    "同意": "approve",
    "reject": "reject",
    "拒绝": "reject",
    "pair": "pair",
    "配对": "pair",
    "whoami": "whoami",
    "我的id": "whoami",
    "我的ID": "whoami",
}


@dataclass(frozen=True)
class ParsedCommand:
    name: str
    args: list[str]


def parse_command(text: str) -> ParsedCommand | None:
    raw = text.strip()
    if not raw.startswith("/"):
        return None

    parts = raw.split()
    token = parts[0][1:]
    if not token:
        return None

    if "@" in token:
        token = token.split("@", 1)[0]

    normalized = token.lower()
    command = ALIAS_TO_COMMAND.get(normalized, ALIAS_TO_COMMAND.get(token))
    if command is None:
        return None

    return ParsedCommand(name=command, args=parts[1:])


def help_text(bot_username: str | None = None) -> str:
    mention_hint = ""
    if bot_username:
        mention_hint = f"\n群聊里请带 @ {bot_username} 再发送命令或消息。"
    return (
        "可用命令:\n"
        "/provider|/engine|/引擎 [codex|gemini] - 查看或切换引擎\n"
        "/model|/模型 [model] - 查看或切换当前引擎模型\n"
        "/new|/新会话 - 重置当前引擎会话\n"
        "/session|/会话 - 查看当前会话状态\n"
        "/history|/历史 [n] - 查看最近 n 轮对话（默认 5）\n"
        "/status|/状态 - 查看服务在线状态与队列\n"
        "/approve|/同意 - 执行上一个待审批任务（允许项目外写操作）\n"
        "/reject|/拒绝 - 丢弃上一个待审批任务\n"
        "/pair|/配对 <code> - 授权当前 Telegram 用户\n"
        "/whoami|/我的ID - 查看当前 user/chat id\n"
        "/help|/帮助 - 查看帮助"
        f"{mention_hint}"
    )
