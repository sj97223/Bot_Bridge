from __future__ import annotations

import re


GROUP_TYPES = {"group", "supergroup"}


def principal_key(chat_type: str, chat_id: int, user_id: int) -> str:
    if chat_type in GROUP_TYPES:
        return f"tg:{chat_id}:user:{user_id}"
    return f"tg:dm:{user_id}"


def contains_bot_mention(text: str, bot_username: str | None) -> bool:
    if not bot_username:
        return False
    token = f"@{bot_username.lower()}"
    return token in text.lower()


def strip_bot_mentions(text: str, bot_username: str | None) -> str:
    if not bot_username:
        return text.strip()
    pattern = re.compile(rf"@{re.escape(bot_username)}\b", flags=re.IGNORECASE)
    cleaned = pattern.sub("", text)
    return re.sub(r"\s+", " ", cleaned).strip()

