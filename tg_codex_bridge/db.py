from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


@dataclass
class ProviderSession:
    principal_key: str
    provider: str
    session_id: str | None
    current_model: str | None
    updated_at: str


@dataclass
class ChatTurn:
    id: int
    principal_key: str
    provider: str
    model: str
    session_id: str | None
    user_message: str
    assistant_text: str
    fallback_from: str | None
    ts: str


@dataclass
class PendingApproval:
    principal_key: str
    provider: str
    message: str
    reason: str
    created_at: str


class BridgeDB:
    def __init__(self, db_path: str) -> None:
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS principals (
                  principal_key TEXT PRIMARY KEY,
                  current_provider TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_sessions (
                  principal_key TEXT NOT NULL,
                  provider TEXT NOT NULL,
                  session_id TEXT,
                  current_model TEXT,
                  updated_at TEXT NOT NULL,
                  PRIMARY KEY (principal_key, provider)
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS authorized_users (
                  user_id INTEGER PRIMARY KEY,
                  added_at TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  level TEXT NOT NULL,
                  event TEXT NOT NULL,
                  detail TEXT,
                  ts TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS turns (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  principal_key TEXT NOT NULL,
                  provider TEXT NOT NULL,
                  model TEXT NOT NULL,
                  session_id TEXT,
                  user_message TEXT NOT NULL,
                  assistant_text TEXT NOT NULL,
                  fallback_from TEXT,
                  ts TEXT NOT NULL
                )
                """
            )
            cur.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_turns_principal_ts
                ON turns(principal_key, id DESC)
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS pending_approvals (
                  principal_key TEXT PRIMARY KEY,
                  provider TEXT NOT NULL,
                  message TEXT NOT NULL,
                  reason TEXT NOT NULL,
                  created_at TEXT NOT NULL
                )
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def audit(self, level: str, event: str, detail: str = "") -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log(level, event, detail, ts) VALUES(?, ?, ?, ?)",
                (level, event, detail, _now()),
            )
            self._conn.commit()

    def is_authorized_user(self, user_id: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM authorized_users WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        return row is not None

    def add_authorized_user(self, user_id: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO authorized_users(user_id, added_at)
                VALUES(?, ?)
                ON CONFLICT(user_id) DO UPDATE SET added_at = excluded.added_at
                """,
                (user_id, _now()),
            )
            self._conn.commit()

    def get_or_create_principal(self, principal_key: str, default_provider: str) -> str:
        with self._lock:
            row = self._conn.execute(
                "SELECT current_provider FROM principals WHERE principal_key = ?",
                (principal_key,),
            ).fetchone()
            if row:
                return str(row["current_provider"])

            self._conn.execute(
                """
                INSERT INTO principals(principal_key, current_provider, updated_at)
                VALUES(?, ?, ?)
                """,
                (principal_key, default_provider, _now()),
            )
            self._conn.commit()
        return default_provider

    def set_current_provider(self, principal_key: str, provider: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO principals(principal_key, current_provider, updated_at)
                VALUES(?, ?, ?)
                ON CONFLICT(principal_key) DO UPDATE SET
                  current_provider = excluded.current_provider,
                  updated_at = excluded.updated_at
                """,
                (principal_key, provider, _now()),
            )
            self._conn.commit()

    def get_current_provider(self, principal_key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT current_provider FROM principals WHERE principal_key = ?",
                (principal_key,),
            ).fetchone()
        return str(row["current_provider"]) if row else None

    def get_provider_session(
        self, principal_key: str, provider: str
    ) -> ProviderSession | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT principal_key, provider, session_id, current_model, updated_at
                FROM provider_sessions
                WHERE principal_key = ? AND provider = ?
                """,
                (principal_key, provider),
            ).fetchone()
        if row is None:
            return None
        return ProviderSession(
            principal_key=str(row["principal_key"]),
            provider=str(row["provider"]),
            session_id=row["session_id"],
            current_model=row["current_model"],
            updated_at=str(row["updated_at"]),
        )

    def upsert_provider_session(
        self,
        principal_key: str,
        provider: str,
        session_id: str | None,
        current_model: str | None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO provider_sessions(
                  principal_key, provider, session_id, current_model, updated_at
                )
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(principal_key, provider) DO UPDATE SET
                  session_id = excluded.session_id,
                  current_model = excluded.current_model,
                  updated_at = excluded.updated_at
                """,
                (principal_key, provider, session_id, current_model, _now()),
            )
            self._conn.commit()

    def reset_provider_session(self, principal_key: str, provider: str) -> None:
        current = self.get_provider_session(principal_key, provider)
        model = current.current_model if current else None
        self.upsert_provider_session(principal_key, provider, None, model)

    def add_turn(
        self,
        *,
        principal_key: str,
        provider: str,
        model: str,
        session_id: str | None,
        user_message: str,
        assistant_text: str,
        fallback_from: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO turns(
                  principal_key, provider, model, session_id,
                  user_message, assistant_text, fallback_from, ts
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    principal_key,
                    provider,
                    model,
                    session_id,
                    user_message,
                    assistant_text,
                    fallback_from,
                    _now(),
                ),
            )
            self._conn.commit()

    def list_recent_turns(self, principal_key: str, limit: int) -> list[ChatTurn]:
        safe_limit = max(1, min(30, limit))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                  id, principal_key, provider, model, session_id,
                  user_message, assistant_text, fallback_from, ts
                FROM turns
                WHERE principal_key = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (principal_key, safe_limit),
            ).fetchall()
        return [
            ChatTurn(
                id=int(row["id"]),
                principal_key=str(row["principal_key"]),
                provider=str(row["provider"]),
                model=str(row["model"]),
                session_id=row["session_id"],
                user_message=str(row["user_message"]),
                assistant_text=str(row["assistant_text"]),
                fallback_from=row["fallback_from"],
                ts=str(row["ts"]),
            )
            for row in rows
        ]

    def upsert_pending_approval(
        self, principal_key: str, provider: str, message: str, reason: str
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO pending_approvals(
                  principal_key, provider, message, reason, created_at
                )
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(principal_key) DO UPDATE SET
                  provider = excluded.provider,
                  message = excluded.message,
                  reason = excluded.reason,
                  created_at = excluded.created_at
                """,
                (principal_key, provider, message, reason, _now()),
            )
            self._conn.commit()

    def get_pending_approval(self, principal_key: str) -> PendingApproval | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT principal_key, provider, message, reason, created_at
                FROM pending_approvals
                WHERE principal_key = ?
                """,
                (principal_key,),
            ).fetchone()
        if row is None:
            return None
        return PendingApproval(
            principal_key=str(row["principal_key"]),
            provider=str(row["provider"]),
            message=str(row["message"]),
            reason=str(row["reason"]),
            created_at=str(row["created_at"]),
        )

    def clear_pending_approval(self, principal_key: str) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM pending_approvals WHERE principal_key = ?",
                (principal_key,),
            )
            self._conn.commit()
