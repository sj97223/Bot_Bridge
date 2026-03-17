from __future__ import annotations

import asyncio
import json
from typing import Any

from .base import EngineRunner, SendResult


def parse_gemini_json(stdout: str, fallback_session_id: str | None = None) -> SendResult:
    data: dict[str, Any] | None = None

    lines = stdout.splitlines()
    for idx, line in enumerate(lines):
        if line.lstrip().startswith("{"):
            candidate = "\n".join(lines[idx:])
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    data = parsed
                    break
            except json.JSONDecodeError:
                continue

    if data is None:
        first = stdout.find("{")
        last = stdout.rfind("}")
        if first >= 0 and last > first:
            try:
                parsed = json.loads(stdout[first : last + 1])
                if isinstance(parsed, dict):
                    data = parsed
            except json.JSONDecodeError:
                data = None

    if data is None:
        raise RuntimeError("Gemini output did not contain JSON payload")

    session_id = data.get("session_id") or fallback_session_id
    text = str(data.get("response", "")).strip()
    usage = data.get("stats")
    if not session_id:
        raise RuntimeError("Gemini output missing session_id")
    if not text:
        raise RuntimeError("Gemini output missing response text")

    return SendResult(
        session_id=str(session_id),
        text=text,
        usage=usage if isinstance(usage, dict) else None,
        raw=stdout,
    )


class GeminiRunner(EngineRunner):
    name = "gemini"

    def __init__(
        self,
        bin_path: str,
        workdir: str,
        default_model: str,
        allowlist: list[str],
        timeout_sec: int,
    ) -> None:
        self._bin_path = bin_path
        self._workdir = workdir
        self._default_model = default_model
        self._allowlist = allowlist
        self._timeout_sec = timeout_sec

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
        command = [self._bin_path]
        if session_id:
            command.extend(["--resume", session_id])
        command.extend(["-p", message, "-o", "json", "-m", model])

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
            raise RuntimeError("Gemini command timed out") from exc

        stdout = stdout_b.decode("utf-8", errors="replace")
        stderr = stderr_b.decode("utf-8", errors="replace")
        if proc.returncode != 0:
            detail = stderr.strip() or stdout.strip() or f"exit={proc.returncode}"
            raise RuntimeError(f"Gemini command failed: {detail}")

        payload = f"{stdout}\n{stderr}".strip()
        return parse_gemini_json(payload, fallback_session_id=session_id)

    def list_models(self) -> list[str]:
        if self._allowlist:
            return self._allowlist
        return [self._default_model]

    def validate_model(self, model: str) -> bool:
        candidate = model.strip()
        if not candidate:
            return False
        if self._allowlist:
            return candidate in self._allowlist
        return True
