from tg_codex_bridge.commands import parse_command
from tg_codex_bridge.routing import (
    contains_bot_mention,
    principal_key,
    strip_bot_mentions,
)


def test_parse_command_aliases() -> None:
    parsed = parse_command("/engine gemini")
    assert parsed is not None
    assert parsed.name == "provider"
    assert parsed.args == ["gemini"]

    parsed_zh = parse_command("/模型 gpt-5.4")
    assert parsed_zh is not None
    assert parsed_zh.name == "model"
    assert parsed_zh.args == ["gpt-5.4"]

    parsed_history = parse_command("/历史 3")
    assert parsed_history is not None
    assert parsed_history.name == "history"
    assert parsed_history.args == ["3"]

    parsed_status = parse_command("/status")
    assert parsed_status is not None
    assert parsed_status.name == "status"

    parsed_approve = parse_command("/同意")
    assert parsed_approve is not None
    assert parsed_approve.name == "approve"

    parsed_reject = parse_command("/reject")
    assert parsed_reject is not None
    assert parsed_reject.name == "reject"


def test_principal_key_group_is_user_isolated() -> None:
    key_a = principal_key("group", -1001, 111)
    key_b = principal_key("group", -1001, 222)
    assert key_a != key_b


def test_group_mention_detection_and_strip() -> None:
    text = "@MyBot 你好"
    assert contains_bot_mention(text, "MyBot")
    assert strip_bot_mentions(text, "MyBot") == "你好"
