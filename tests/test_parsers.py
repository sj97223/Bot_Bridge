from tg_codex_bridge.engines.codex_runner import parse_codex_jsonl
from tg_codex_bridge.engines.gemini_runner import parse_gemini_json


def test_parse_codex_jsonl_success() -> None:
    output = """
noise line
{"type":"thread.started","thread_id":"thread-123"}
{"type":"turn.started"}
{"type":"item.completed","item":{"type":"agent_message","text":"hello"}}
{"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":2}}
"""
    result = parse_codex_jsonl(output)
    assert result.session_id == "thread-123"
    assert result.text == "hello"
    assert result.usage == {"input_tokens": 1, "output_tokens": 2}


def test_parse_codex_jsonl_content_blocks() -> None:
    output = """
{"type":"thread.started","thread_id":"thread-xyz"}
{"type":"item.completed","item":{"type":"agent_message","content":[{"type":"output_text","text":"hello from content"}]}}
"""
    result = parse_codex_jsonl(output)
    assert result.session_id == "thread-xyz"
    assert result.text == "hello from content"


def test_parse_gemini_json_success() -> None:
    output = """
Loaded cached credentials.
{
  "session_id": "gem-1",
  "response": "ok",
  "stats": {"tokens": {"total": 12}}
}
"""
    result = parse_gemini_json(output)
    assert result.session_id == "gem-1"
    assert result.text == "ok"
    assert result.usage == {"tokens": {"total": 12}}
