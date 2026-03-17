from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        os.environ.setdefault(key, value)


def _parse_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


def _parse_int_csv(value: str | None) -> set[int]:
    ids: set[int] = set()
    for item in _parse_csv(value):
        try:
            ids.add(int(item))
        except ValueError:
            continue
    return ids


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class AppConfig:
    telegram_bot_token: str
    pair_code: str | None
    allowed_user_ids: set[int]
    default_provider: str
    default_codex_model: str
    default_gemini_model: str
    codex_bin: str
    gemini_bin: str
    codex_workdir: str
    codex_no_sandbox: bool
    codex_model_allowlist: list[str]
    gemini_model_allowlist: list[str]
    db_path: str
    reply_timeout_sec: int
    telegram_ack_reaction: str
    telegram_status_thinking: str
    telegram_status_tool: str
    telegram_status_done: str

    @property
    def default_models(self) -> dict[str, str]:
        return {
            "codex": self.default_codex_model,
            "gemini": self.default_gemini_model,
        }

    @staticmethod
    def load() -> "AppConfig":
        _load_dotenv(Path(".env"))

        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError("TELEGRAM_BOT_TOKEN is required")

        default_provider = os.getenv("DEFAULT_PROVIDER", "codex").strip().lower()
        if default_provider not in {"codex", "gemini"}:
            default_provider = "codex"

        db_path = os.getenv("DB_PATH", "./data/bridge.db").strip()
        db_dir = Path(db_path).expanduser().resolve().parent
        db_dir.mkdir(parents=True, exist_ok=True)

        return AppConfig(
            telegram_bot_token=token,
            pair_code=os.getenv("PAIR_CODE", "").strip() or None,
            allowed_user_ids=_parse_int_csv(os.getenv("ALLOWED_USER_IDS")),
            default_provider=default_provider,
            default_codex_model=os.getenv("DEFAULT_CODEX_MODEL", "gpt-5.4").strip(),
            default_gemini_model=os.getenv(
                "DEFAULT_GEMINI_MODEL", "gemini-2.5-flash-lite"
            ).strip(),
            codex_bin=os.getenv(
                "CODEX_BIN", "/Applications/Codex.app/Contents/Resources/codex"
            ).strip(),
            gemini_bin=os.getenv("GEMINI_BIN", "gemini").strip(),
            codex_workdir=os.getenv("CODEX_WORKDIR", os.getcwd()).strip(),
            codex_no_sandbox=_parse_bool(os.getenv("CODEX_NO_SANDBOX"), True),
            codex_model_allowlist=_parse_csv(os.getenv("CODEX_MODEL_ALLOWLIST")),
            gemini_model_allowlist=_parse_csv(os.getenv("GEMINI_MODEL_ALLOWLIST")),
            db_path=str(Path(db_path).expanduser().resolve()),
            reply_timeout_sec=max(30, int(os.getenv("REPLY_TIMEOUT_SEC", "600"))),
            telegram_ack_reaction=os.getenv("TELEGRAM_ACK_REACTION", "👀").strip()
            or "👀",
            telegram_status_thinking=os.getenv("TELEGRAM_STATUS_THINKING", "🤔").strip()
            or "🤔",
            telegram_status_tool=os.getenv("TELEGRAM_STATUS_TOOL", "💻").strip() or "💻",
            telegram_status_done=os.getenv("TELEGRAM_STATUS_DONE", "✅").strip() or "✅",
        )
