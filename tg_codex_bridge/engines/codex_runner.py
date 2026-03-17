from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from .base import EngineRunner, SendResult


def _extract_item_text(item: dict[str, Any]) -> str:
    direct = item.get("text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    content = item.get("content")
    if isinstance(content, list):
        chunks: list[str] = []
        for block in content:
            if not isinstance(block, dict):
                continue
            for key in ("text", "output_text"):
                value = block.get(key)
                if isinstance(value, str) and value.strip():
                    chunks.append(value.strip())
        if chunks:
            return "\n".join(chunks).strip()

    return ""


def parse_codex_jsonl(stdout: str, fallback_session_id: str | None = None) -> SendResult:
    thread_id = fallback_session_id
    usage: dict[str, Any] | None = None
    messages: list[str] = []
    error_detail: str | None = None

    for raw in stdout.splitlines():
        line = raw.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue

        if event.get("type") == "thread.started":
            thread_id = event.get("thread_id") or thread_id
            continue

        if event.get("type") == "item.completed":
            item = event.get("item", {})
            if item.get("type") == "agent_message":
                text = _extract_item_text(item)
                if text:
                    messages.append(text)
            continue

        if event.get("type") == "error":
            message = event.get("message")
            if isinstance(message, str) and message.strip():
                error_detail = message.strip()
            continue

        if event.get("type") == "turn.completed":
            raw_usage = event.get("usage")
            usage = raw_usage if isinstance(raw_usage, dict) else None

    text = "\n\n".join(messages).strip()
    if not thread_id:
        raise RuntimeError("Codex output missing thread_id")
    if not text:
        if error_detail:
            raise RuntimeError(f"Codex error: {error_detail}")
        raise RuntimeError("Codex output missing assistant text")

    return SendResult(session_id=thread_id, text=text, usage=usage, raw=stdout)


class CodexRunner(EngineRunner):
    name = "codex"

    def __init__(
        self,
        bin_path: str,
        workdir: str,
        default_model: str,
        allowlist: list[str],
        timeout_sec: int,
        no_sandbox: bool,
    ) -> None:
        self._bin_path = bin_path
        self._workdir = workdir
        self._default_model = default_model
        self._allowlist = allowlist
        self._timeout_sec = timeout_sec
        self._no_sandbox = no_sandbox

    @property
    def default_model(self) -> str:
        return self._default_model

    async def _send_with_mode(
        self,
        *,
        message: str,
        session_id: str | None,
        model: str,
        privileged: bool,
    ) -> SendResult:
        full_access = self._no_sandbox or privileged
        command = [self._bin_path, "--ask-for-approval", "never", "exec"]
        if full_access:
            command.append("--dangerously-bypass-approvals-and-sandbox")
        else:
            command.extend(["-s", "workspace-write"])
        if session_id:
            command.extend(["resume", session_id])
        command.extend(
            [
                "--json",
                "--skip-git-repo-check",
                "-m",
                model,
                message,
            ]
        )

        proc = await asyncio.create_subprocess_exec(
            *command,
            cwd=self._workdir,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(), timeout=self._timeout_sec
            )
        except asyncio.TimeoutError as exc:
            proc.kill()
            await proc.communicate()
            raise RuntimeError("Codex command timed out") from exc

        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace")
        if proc.returncode != 0:
            detail = stderr.strip() or stdout.strip() or f"exit={proc.returncode}"
            raise RuntimeError(f"Codex command failed: {detail}")

        result = parse_codex_jsonl(stdout, fallback_session_id=session_id)
        if stderr.strip():
            result.raw = f"{stdout}\n[stderr]\n{stderr}"
        return result

    async def send(
        self,
        message: str,
        session_id: str | None,
        model: str,
        privileged: bool = False,
    ) -> SendResult:
        return await self._send_with_mode(
            message=message,
            session_id=session_id,
            model=model,
            privileged=privileged,
        )

    def list_models(self) -> list[str]:
        if self._allowlist:
            return self._allowlist

        cache_path = Path.home() / ".codex" / "models_cache.json"
        if not cache_path.exists():
            return [self._default_model]

        try:
            data = json.loads(cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return [self._default_model]

        models = []
        for item in data.get("models", []):
            slug = item.get("slug")
            visibility = item.get("visibility", "list")
            if isinstance(slug, str) and slug and visibility != "hidden":
                models.append(slug)
        if not models:
            return [self._default_model]
        return models

    def validate_model(self, model: str) -> bool:
        candidate = model.strip()
        if not candidate:
            return False
        if self._allowlist:
            return candidate in self._allowlist
        return candidate in self.list_models()
