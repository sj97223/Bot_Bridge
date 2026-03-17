from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from pathlib import Path
from typing import Awaitable
from urllib.parse import unquote

from telegram import (
    BotCommand,
    BotCommandScopeAllGroupChats,
    BotCommandScopeAllPrivateChats,
    ReactionTypeEmoji,
    Update,
)
from telegram.constants import ChatAction
from telegram.ext import Application, ApplicationBuilder, ContextTypes, MessageHandler, filters

from .commands import parse_command
from .config import AppConfig
from .db import BridgeDB
from .engines import CodexRunner, GeminiRunner
from .routing import GROUP_TYPES, contains_bot_mention, principal_key, strip_bot_mentions
from .service import BridgeService


_MARKDOWN_LOCAL_LINK_RE = re.compile(r"\[[^\]]+\]\((/[^)\s]+)\)")
_ABS_LOCAL_PATH_RE = re.compile(r"(?<!\w)(/(?:[^ \n\r\t`\"'<>|])+)")
_QUOTED_LOCAL_PATH_RE = re.compile(r"[`'\"](/[^`'\"]+)[`'\"]")
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_MAX_ATTACHMENT_BYTES = 45 * 1024 * 1024


def _split_chunks(text: str, chunk_size: int = 3900) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > chunk_size:
        split_at = remaining.rfind("\n", 0, chunk_size)
        if split_at <= 0:
            split_at = chunk_size
        chunks.append(remaining[:split_at])
        remaining = remaining[split_at:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


async def _send_text(update: Update, text: str) -> None:
    message = update.effective_message
    if message is None:
        return
    for part in _split_chunks(text):
        await message.reply_text(part)
    await _send_detected_attachments(message, text)


def _extract_local_file_paths(text: str) -> list[Path]:
    candidates: list[str] = []
    candidates.extend(_MARKDOWN_LOCAL_LINK_RE.findall(text))
    candidates.extend(_ABS_LOCAL_PATH_RE.findall(text))
    candidates.extend(_QUOTED_LOCAL_PATH_RE.findall(text))

    seen: set[str] = set()
    resolved_paths: list[Path] = []
    for raw in candidates:
        decoded = unquote(raw).strip().rstrip(".,;:!?)")
        path = Path(decoded)
        if not path.is_absolute():
            continue
        try:
            resolved = path.resolve()
        except OSError:
            continue
        key = str(resolved)
        if key in seen:
            continue
        if resolved.exists() and resolved.is_file():
            seen.add(key)
            resolved_paths.append(resolved)
    return resolved_paths


async def _send_detected_attachments(message, text: str) -> None:
    paths = _extract_local_file_paths(text)
    if not paths:
        return

    sent = 0
    for path in paths[:3]:
        try:
            size = path.stat().st_size
            if size > _MAX_ATTACHMENT_BYTES:
                await message.reply_text(f"文件过大，未发送: {path.name}")
                continue
            suffix = path.suffix.lower()
            with path.open("rb") as fp:
                if suffix in _IMAGE_EXTS:
                    await message.reply_photo(photo=fp, filename=path.name)
                else:
                    await message.reply_document(document=fp, filename=path.name)
            sent += 1
        except Exception as exc:  # pragma: no cover - Telegram/network/file platform behavior
            logging.warning("Failed sending attachment %s: %s", path, exc)
    if sent == 0 and paths:
        await message.reply_text("检测到本地文件路径，但附件发送失败。")


def _unauthorized_text() -> str:
    return "未授权。请先用 /pair <code>（或 /配对 <code>）完成配对。"


async def _set_reaction(update: Update, emoji: str) -> None:
    message = update.effective_message
    if message is None or not emoji:
        return
    try:
        await message.set_reaction(reaction=[ReactionTypeEmoji(emoji)])
    except Exception as exc:  # pragma: no cover - network/platform behavior
        logging.debug("set_reaction failed: %s", exc)


async def _typing_heartbeat(
    context: ContextTypes.DEFAULT_TYPE, chat_id: int, interval_sec: float = 3.5
) -> None:
    while True:
        try:
            await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
        except Exception as exc:  # pragma: no cover - Telegram network/platform behavior
            logging.debug("typing heartbeat failed: %s", exc)
        await asyncio.sleep(interval_sec)


async def _with_typing(
    context: ContextTypes.DEFAULT_TYPE,
    chat_id: int,
    awaitable: Awaitable[str],
) -> str:
    task = asyncio.create_task(_typing_heartbeat(context, chat_id))
    try:
        return await awaitable
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def _handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    user = update.effective_user
    chat = update.effective_chat
    if message is None or user is None or chat is None or not message.text:
        return

    service: BridgeService = context.application.bot_data["service"]
    bot_username: str | None = context.application.bot_data.get("bot_username")
    raw_text = message.text.strip()
    chat_type = chat.type

    if chat_type in GROUP_TYPES:
        if not contains_bot_mention(raw_text, bot_username):
            return
        normalized_text = strip_bot_mentions(raw_text, bot_username)
    else:
        normalized_text = raw_text

    if not normalized_text:
        return

    parsed = parse_command(normalized_text)
    principal = principal_key(chat_type=chat_type, chat_id=chat.id, user_id=user.id)
    authorized = service.is_authorized(user.id)
    reactions: dict[str, str] = context.application.bot_data["reactions"]

    if parsed is not None:
        await _set_reaction(update, reactions["ack"])
        if not authorized and parsed.name not in BridgeService.AUTH_BYPASS_COMMANDS:
            await _send_text(update, _unauthorized_text())
            await _set_reaction(update, reactions["done"])
            return
        await _set_reaction(update, reactions["thinking"])
        result = await _with_typing(
            context,
            chat.id,
            service.handle_command(
                principal_key=principal,
                user_id=user.id,
                command=parsed.name,
                args=parsed.args,
                chat_id=chat.id,
                bot_username=bot_username,
            ),
        )
        await _send_text(update, result)
        await _set_reaction(update, reactions["done"])
        return

    if not authorized:
        await _set_reaction(update, reactions["ack"])
        await _send_text(update, _unauthorized_text())
        await _set_reaction(update, reactions["done"])
        return

    await _set_reaction(update, reactions["ack"])
    await _set_reaction(update, reactions["thinking"])
    await _set_reaction(update, reactions["tool"])
    result = await _with_typing(
        context,
        chat.id,
        service.enqueue_user_message(principal_key=principal, message=normalized_text),
    )
    await _send_text(update, result)
    await _set_reaction(update, reactions["done"])


async def _on_startup(application: Application) -> None:
    me = await application.bot.get_me()
    application.bot_data["bot_username"] = me.username
    private_commands = [
        BotCommand("help", "查看帮助"),
        BotCommand("provider", "查看或切换引擎 codex/gemini"),
        BotCommand("engine", "provider 别名"),
        BotCommand("model", "查看或切换当前引擎模型"),
        BotCommand("new", "重置当前引擎会话"),
        BotCommand("session", "查看当前会话状态"),
        BotCommand("history", "查看最近对话: /history 5"),
        BotCommand("status", "查看服务在线状态"),
        BotCommand("approve", "批准待审批任务（项目外写）"),
        BotCommand("reject", "拒绝待审批任务"),
        BotCommand("pair", "配对白名单: /pair <code>"),
        BotCommand("whoami", "显示当前 user/chat id"),
    ]
    group_commands = [
        BotCommand("help", "查看帮助（群里请@机器人）"),
        BotCommand("provider", "切换引擎（群里请@机器人）"),
        BotCommand("model", "切换模型（群里请@机器人）"),
        BotCommand("new", "新会话（群里请@机器人）"),
        BotCommand("session", "查看会话（群里请@机器人）"),
        BotCommand("history", "查看最近对话（群里请@机器人）"),
        BotCommand("status", "查看服务状态"),
        BotCommand("approve", "批准待审批任务"),
        BotCommand("reject", "拒绝待审批任务"),
        BotCommand("whoami", "查看ID"),
    ]
    try:
        await application.bot.set_my_commands(
            private_commands, scope=BotCommandScopeAllPrivateChats()
        )
        await application.bot.set_my_commands(
            group_commands, scope=BotCommandScopeAllGroupChats()
        )
    except Exception as exc:  # pragma: no cover - Telegram network/platform
        logging.warning("Failed to register bot commands: %s", exc)
    logging.info("Bot started as @%s", me.username)


async def _on_shutdown(application: Application) -> None:
    service: BridgeService = application.bot_data["service"]
    db: BridgeDB = application.bot_data["db"]
    await service.shutdown()
    db.close()


def create_application(config: AppConfig) -> Application:
    db = BridgeDB(config.db_path)

    codex_runner = CodexRunner(
        bin_path=config.codex_bin,
        workdir=config.codex_workdir,
        default_model=config.default_codex_model,
        allowlist=config.codex_model_allowlist,
        timeout_sec=config.reply_timeout_sec,
        no_sandbox=config.codex_no_sandbox,
    )
    gemini_runner = GeminiRunner(
        bin_path=config.gemini_bin,
        workdir=config.codex_workdir,
        default_model=config.default_gemini_model,
        allowlist=config.gemini_model_allowlist,
        timeout_sec=config.reply_timeout_sec,
    )
    service = BridgeService(
        config=config,
        db=db,
        runners={"codex": codex_runner, "gemini": gemini_runner},
    )

    app = (
        ApplicationBuilder()
        .token(config.telegram_bot_token)
        .post_init(_on_startup)
        .post_shutdown(_on_shutdown)
        .build()
    )
    app.bot_data["service"] = service
    app.bot_data["db"] = db
    app.bot_data["reactions"] = {
        "ack": config.telegram_ack_reaction,
        "thinking": config.telegram_status_thinking,
        "tool": config.telegram_status_tool,
        "done": config.telegram_status_done,
    }
    app.add_handler(MessageHandler(filters.TEXT, _handle_text))
    return app


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # Avoid leaking bot token via request URLs in INFO logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    config = AppConfig.load()
    app = create_application(config)
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
