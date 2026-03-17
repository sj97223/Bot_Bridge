import asyncio
from pathlib import Path

from tg_codex_bridge.config import AppConfig
from tg_codex_bridge.db import BridgeDB
from tg_codex_bridge.engines.base import EngineRunner, SendResult
from tg_codex_bridge.service import BridgeService


class FakeRunner(EngineRunner):
    def __init__(self, name: str, default_model: str, should_fail: bool = False) -> None:
        self.name = name
        self._default_model = default_model
        self._should_fail = should_fail
        self.calls = 0
        self.privileged_calls: list[bool] = []

    @property
    def default_model(self) -> str:
        return self._default_model

    async def send(
        self,
        message: str,
        session_id: str | None,
        model: str,
        privileged: bool = False,
    ) -> SendResult:
        self.calls += 1
        self.privileged_calls.append(privileged)
        if self._should_fail:
            raise RuntimeError(f"{self.name} failed")
        sid = session_id or f"{self.name}-session-1"
        return SendResult(session_id=sid, text=f"{self.name}:{message}", usage=None, raw="")

    def list_models(self) -> list[str]:
        return [self._default_model]

    def validate_model(self, model: str) -> bool:
        return model == self._default_model


def _build_config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        telegram_bot_token="x",
        pair_code="1234",
        allowed_user_ids=set(),
        default_provider="codex",
        default_codex_model="gpt-5.4",
        default_gemini_model="gemini-2.5-flash-lite",
        codex_bin="codex",
        gemini_bin="gemini",
        codex_workdir=str(tmp_path),
        codex_no_sandbox=True,
        codex_model_allowlist=[],
        gemini_model_allowlist=[],
        db_path=str(tmp_path / "bridge.db"),
        reply_timeout_sec=300,
        telegram_ack_reaction="👀",
        telegram_status_thinking="🤔",
        telegram_status_tool="💻",
        telegram_status_done="✅",
    )


def test_fallback_works_without_changing_current_provider(tmp_path: Path) -> None:
    config = _build_config(tmp_path)
    db = BridgeDB(config.db_path)
    service = BridgeService(
        config=config,
        db=db,
        runners={
            "codex": FakeRunner("codex", "gpt-5.4", should_fail=True),
            "gemini": FakeRunner("gemini", "gemini-2.5-flash-lite", should_fail=False),
        },
    )

    out = asyncio.run(service._process_message("tg:dm:1", "hello"))  # noqa: SLF001
    assert "gemini:hello" in out
    assert "fallback: gemini" in out
    assert db.get_current_provider("tg:dm:1") == "codex"

    db.close()


def test_new_resets_only_current_provider_session(tmp_path: Path) -> None:
    config = _build_config(tmp_path)
    db = BridgeDB(config.db_path)
    service = BridgeService(
        config=config,
        db=db,
        runners={
            "codex": FakeRunner("codex", "gpt-5.4"),
            "gemini": FakeRunner("gemini", "gemini-2.5-flash-lite"),
        },
    )

    principal = "tg:dm:2"
    db.set_current_provider(principal, "codex")
    db.upsert_provider_session(principal, "codex", "codex-sid", "gpt-5.4")
    db.upsert_provider_session(principal, "gemini", "gemini-sid", "gemini-2.5-flash-lite")

    asyncio.run(
        service.handle_command(
            principal_key=principal,
            user_id=2,
            command="new",
            args=[],
            chat_id=2,
            bot_username="mybot",
        )
    )

    codex_state = db.get_provider_session(principal, "codex")
    gemini_state = db.get_provider_session(principal, "gemini")
    assert codex_state is not None
    assert codex_state.session_id is None
    assert gemini_state is not None
    assert gemini_state.session_id == "gemini-sid"

    db.close()


def test_history_command_returns_recent_turns(tmp_path: Path) -> None:
    config = _build_config(tmp_path)
    db = BridgeDB(config.db_path)
    service = BridgeService(
        config=config,
        db=db,
        runners={
            "codex": FakeRunner("codex", "gpt-5.4"),
            "gemini": FakeRunner("gemini", "gemini-2.5-flash-lite"),
        },
    )

    principal = "tg:dm:3"
    asyncio.run(service._process_message(principal, "hello"))  # noqa: SLF001
    history = asyncio.run(
        service.handle_command(
            principal_key=principal,
            user_id=3,
            command="history",
            args=["5"],
            chat_id=3,
            bot_username="mybot",
        )
    )
    assert "最近 1 条对话" in history
    assert "Q: hello" in history
    assert "A: codex:hello" in history

    status = asyncio.run(
        service.handle_command(
            principal_key=principal,
            user_id=3,
            command="status",
            args=[],
            chat_id=3,
            bot_username="mybot",
        )
    )
    assert "bridge: online" in status

    db.close()


def test_external_write_requires_approve_then_runs_privileged(tmp_path: Path) -> None:
    config = _build_config(tmp_path)
    db = BridgeDB(config.db_path)
    codex_runner = FakeRunner("codex", "gpt-5.4")
    service = BridgeService(
        config=config,
        db=db,
        runners={
            "codex": codex_runner,
            "gemini": FakeRunner("gemini", "gemini-2.5-flash-lite"),
        },
    )

    principal = "tg:dm:4"
    msg = "请把文件写到 /Users/jisong/Downloads/a.txt"
    out = asyncio.run(service._process_message(principal, msg))  # noqa: SLF001
    assert "已暂停执行" in out
    assert codex_runner.calls == 0

    approved = asyncio.run(
        service.handle_command(
            principal_key=principal,
            user_id=4,
            command="approve",
            args=[],
            chat_id=4,
            bot_username="mybot",
        )
    )
    assert "approved: codex" in approved
    assert codex_runner.calls == 1
    assert codex_runner.privileged_calls == [True]

    rejected = asyncio.run(
        service.handle_command(
            principal_key=principal,
            user_id=4,
            command="reject",
            args=[],
            chat_id=4,
            bot_username="mybot",
        )
    )
    assert "没有待审批任务" in rejected

    db.close()
