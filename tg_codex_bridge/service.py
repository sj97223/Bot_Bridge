from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path

from .commands import help_text
from .config import AppConfig
from .db import BridgeDB, ProviderSession
from .engines import EngineRunner, SendResult


def _other_provider(provider: str) -> str:
    return "gemini" if provider == "codex" else "codex"


_ABS_PATH_RE = re.compile(r"(?<!\w)(/(?:[^ \n\r\t`\"'<>|])+)")
_WRITE_HINTS = (
    "写",
    "创建",
    "删除",
    "修改",
    "移动",
    "重命名",
    "保存",
    "导出",
    "截图",
    "copy",
    "create",
    "write",
    "delete",
    "remove",
    "modify",
    "move",
    "rename",
    "save",
    "export",
    "screenshot",
)
_OUTSIDE_HINTS = ("desktop", "downloads", "桌面", "下载", "/users/", "/tmp/", "/var/", "/etc/")
_SANDBOX_BLOCK_HINTS = (
    "outside the workspace",
    "outside the allowed roots",
    "sandbox blocks writes outside",
    "not permitted",
    "permission denied",
    "operation not permitted",
)


@dataclass
class QueueJob:
    message: str
    future: asyncio.Future[str]


@dataclass(frozen=True)
class ProviderTurn:
    provider: str
    model: str
    result: SendResult


class BridgeService:
    AUTH_BYPASS_COMMANDS = {"help", "pair", "whoami", "status"}

    def __init__(
        self,
        config: AppConfig,
        db: BridgeDB,
        runners: dict[str, EngineRunner],
    ) -> None:
        self.config = config
        self.db = db
        self.runners = runners
        self._project_root = Path(config.codex_workdir).expanduser().resolve()
        self._queues: dict[str, asyncio.Queue[QueueJob]] = {}
        self._workers: dict[str, asyncio.Task[None]] = {}

    def is_authorized(self, user_id: int) -> bool:
        return user_id in self.config.allowed_user_ids or self.db.is_authorized_user(user_id)

    async def shutdown(self) -> None:
        for task in self._workers.values():
            task.cancel()
        if self._workers:
            await asyncio.gather(*self._workers.values(), return_exceptions=True)
        self._workers.clear()
        self._queues.clear()

    async def enqueue_user_message(self, principal_key: str, message: str) -> str:
        queue = self._queues.get(principal_key)
        if queue is None:
            queue = asyncio.Queue()
            self._queues[principal_key] = queue
            self._workers[principal_key] = asyncio.create_task(
                self._worker_loop(principal_key, queue),
                name=f"bridge-worker:{principal_key}",
            )

        loop = asyncio.get_running_loop()
        future: asyncio.Future[str] = loop.create_future()
        await queue.put(QueueJob(message=message, future=future))
        return await future

    async def _worker_loop(self, principal_key: str, queue: asyncio.Queue[QueueJob]) -> None:
        while True:
            job = await queue.get()
            try:
                output = await self._process_message(principal_key, job.message)
                if not job.future.done():
                    job.future.set_result(output)
            except Exception as exc:  # pragma: no cover - defensive
                if not job.future.done():
                    job.future.set_result(f"处理失败: {exc}")
                self.db.audit("error", "turn_failed", f"{principal_key}: {exc}")
            finally:
                queue.task_done()

    async def _process_message(self, principal_key: str, message: str) -> str:
        provider = self.db.get_or_create_principal(principal_key, self.config.default_provider)
        if provider == "codex" and self._needs_external_write_approval(message):
            self.db.upsert_pending_approval(
                principal_key=principal_key,
                provider=provider,
                message=message,
                reason="detected external path write request",
            )
            return self._approval_prompt(message)
        try:
            primary = await self._run_provider_turn(
                principal_key, provider, message, privileged=False
            )
            if provider == "codex" and self._looks_like_sandbox_block(primary.result.text):
                self.db.upsert_pending_approval(
                    principal_key=principal_key,
                    provider=provider,
                    message=message,
                    reason="sandbox blocked external write",
                )
                return (
                    f"{primary.result.text}\n\n"
                    f"{self._approval_prompt(message)}"
                )
            self.db.add_turn(
                principal_key=principal_key,
                provider=primary.provider,
                model=primary.model,
                session_id=primary.result.session_id,
                user_message=message,
                assistant_text=primary.result.text,
            )
            return primary.result.text
        except Exception as primary_error:
            if provider == "codex" and self._looks_like_sandbox_block(str(primary_error)):
                self.db.upsert_pending_approval(
                    principal_key=principal_key,
                    provider=provider,
                    message=message,
                    reason=f"codex error: {primary_error}",
                )
                return self._approval_prompt(message)
            fallback_provider = _other_provider(provider)
            self.db.audit(
                "warn",
                "fallback_triggered",
                f"{principal_key}: {provider} -> {fallback_provider}: {primary_error}",
            )
            try:
                fallback = await self._run_provider_turn(
                    principal_key, fallback_provider, message, privileged=False
                )
                output = f"{fallback.result.text}\n\nfallback: {fallback_provider}"
                self.db.add_turn(
                    principal_key=principal_key,
                    provider=fallback.provider,
                    model=fallback.model,
                    session_id=fallback.result.session_id,
                    user_message=message,
                    assistant_text=output,
                    fallback_from=provider,
                )
                return output
            except Exception as fallback_error:
                detail = (
                    f"primary={provider} failed: {primary_error}; "
                    f"fallback={fallback_provider} failed: {fallback_error}"
                )
                self.db.audit("error", "fallback_failed", f"{principal_key}: {detail}")
                raise RuntimeError(detail) from fallback_error

    async def _run_provider_turn(
        self,
        principal_key: str,
        provider: str,
        message: str,
        privileged: bool = False,
    ) -> ProviderTurn:
        runner = self.runners[provider]
        state = self.db.get_provider_session(principal_key, provider)
        session_id = state.session_id if state else None
        model = self._current_model(provider, state)

        result = await runner.send(
            message=message, session_id=session_id, model=model, privileged=privileged
        )
        self.db.upsert_provider_session(
            principal_key=principal_key,
            provider=provider,
            session_id=result.session_id,
            current_model=model,
        )
        return ProviderTurn(provider=provider, model=model, result=result)

    def _current_model(self, provider: str, state: ProviderSession | None) -> str:
        if state and state.current_model:
            return state.current_model
        return self.runners[provider].default_model

    async def handle_command(
        self,
        *,
        principal_key: str,
        user_id: int,
        command: str,
        args: list[str],
        chat_id: int,
        bot_username: str | None,
    ) -> str:
        if command == "help":
            return help_text(bot_username)
        if command == "whoami":
            authorized = self.is_authorized(user_id)
            return (
                f"user_id={user_id}\n"
                f"chat_id={chat_id}\n"
                f"authorized={'yes' if authorized else 'no'}"
            )
        if command == "pair":
            return self._handle_pair(user_id, args)
        if command == "approve":
            return await self._handle_approve(principal_key)
        if command == "reject":
            return self._handle_reject(principal_key)

        provider = self.db.get_or_create_principal(principal_key, self.config.default_provider)

        if command == "provider":
            return self._handle_provider(principal_key, provider, args)
        if command == "model":
            return self._handle_model(principal_key, provider, args)
        if command == "new":
            self.db.reset_provider_session(principal_key, provider)
            return f"已重置当前会话（provider={provider}）"
        if command == "session":
            return self._handle_session(principal_key, provider)
        if command == "history":
            return self._handle_history(principal_key, args)
        if command == "status":
            return self._handle_status(principal_key)

        return "未知命令。输入 /help 查看可用命令。"

    def _handle_pair(self, user_id: int, args: list[str]) -> str:
        if not self.config.pair_code:
            return "配对已关闭，当前实例未配置 PAIR_CODE。"
        if not args:
            return "用法: /pair <code> 或 /配对 <code>"
        code = args[0].strip()
        if code != self.config.pair_code:
            return "配对失败：code 不正确。"
        self.db.add_authorized_user(user_id)
        self.db.audit("info", "user_paired", str(user_id))
        return "配对成功，你已加入白名单。"

    def _handle_provider(self, principal_key: str, current: str, args: list[str]) -> str:
        if not args:
            return f"当前 provider: {current}\n可选: codex, gemini"
        target = args[0].strip().lower()
        if target not in self.runners:
            return "provider 无效。可选: codex, gemini"

        self.db.set_current_provider(principal_key, target)
        state = self.db.get_provider_session(principal_key, target)
        model = self._current_model(target, state)
        session_id = state.session_id if state else None
        self.db.upsert_provider_session(principal_key, target, session_id, model)
        return f"已切换 provider: {target}\n当前模型: {model}"

    def _handle_model(self, principal_key: str, provider: str, args: list[str]) -> str:
        runner = self.runners[provider]
        state = self.db.get_provider_session(principal_key, provider)
        current_model = self._current_model(provider, state)

        if not args:
            models = runner.list_models()
            preview = ", ".join(models[:25])
            suffix = "" if len(models) <= 25 else ", ..."
            return (
                f"provider: {provider}\n"
                f"当前模型: {current_model}\n"
                f"可选模型: {preview}{suffix}"
            )

        target_model = args[0].strip()
        if not runner.validate_model(target_model):
            models = ", ".join(runner.list_models())
            return f"模型不可用: {target_model}\n可选: {models}"

        session_id = state.session_id if state else None
        self.db.upsert_provider_session(principal_key, provider, session_id, target_model)
        return f"已切换模型: {target_model}（provider={provider}）"

    def _handle_session(self, principal_key: str, current_provider: str) -> str:
        lines = [f"principal: {principal_key}", f"current_provider: {current_provider}"]
        for provider in ("codex", "gemini"):
            state = self.db.get_provider_session(principal_key, provider)
            model = self._current_model(provider, state)
            session_id = state.session_id if state and state.session_id else "-"
            lines.append(f"{provider}: model={model}, session_id={session_id}")
        return "\n".join(lines)

    def _handle_history(self, principal_key: str, args: list[str]) -> str:
        limit = 5
        if args:
            try:
                limit = int(args[0])
            except ValueError:
                return "用法: /history [n]，n 为 1-20 的整数。"
        if limit < 1 or limit > 20:
            return "用法: /history [n]，n 为 1-20 的整数。"

        turns = self.db.list_recent_turns(principal_key, limit)
        if not turns:
            return "还没有历史对话。先发一条消息再查看。"

        lines = [f"最近 {len(turns)} 条对话（新 -> 旧）:"]
        for turn in turns:
            session_id = turn.session_id or "-"
            user_text = self._shrink(turn.user_message, 120)
            assistant_text = self._shrink(turn.assistant_text, 160)
            fallback_note = f", fallback_from={turn.fallback_from}" if turn.fallback_from else ""
            lines.append(
                f"[{turn.ts}] {turn.provider}/{turn.model}, session={session_id}{fallback_note}"
            )
            lines.append(f"Q: {user_text}")
            lines.append(f"A: {assistant_text}")
        return "\n".join(lines)

    def _handle_status(self, principal_key: str) -> str:
        queue = self._queues.get(principal_key)
        principal_pending = queue.qsize() if queue else 0
        total_pending = sum(q.qsize() for q in self._queues.values())
        pending_approval = self.db.get_pending_approval(principal_key)
        pending_line = "pending_approval: no"
        if pending_approval:
            pending_line = (
                "pending_approval: yes "
                f"(provider={pending_approval.provider}, at={pending_approval.created_at})"
            )
        return (
            "bridge: online\n"
            f"workers: {len(self._workers)}\n"
            f"pending_for_this_principal: {principal_pending}\n"
            f"pending_total: {total_pending}\n"
            f"{pending_line}\n"
            f"principal: {principal_key}"
        )

    @staticmethod
    def _shrink(text: str, limit: int) -> str:
        normalized = " ".join(text.split())
        if len(normalized) <= limit:
            return normalized
        return f"{normalized[:limit-1]}…"

    async def _handle_approve(self, principal_key: str) -> str:
        pending = self.db.get_pending_approval(principal_key)
        if pending is None:
            return "没有待审批任务。"
        if pending.provider not in self.runners:
            self.db.clear_pending_approval(principal_key)
            return "待审批任务的 provider 无效，已清除。"

        try:
            turn = await self._run_provider_turn(
                principal_key=principal_key,
                provider=pending.provider,
                message=pending.message,
                privileged=True,
            )
        except Exception as exc:
            return f"批准后执行失败: {exc}"

        output = f"{turn.result.text}\n\napproved: {pending.provider}"
        self.db.add_turn(
            principal_key=principal_key,
            provider=turn.provider,
            model=turn.model,
            session_id=turn.result.session_id,
            user_message=pending.message,
            assistant_text=output,
        )
        self.db.clear_pending_approval(principal_key)
        return output

    def _handle_reject(self, principal_key: str) -> str:
        pending = self.db.get_pending_approval(principal_key)
        if pending is None:
            return "没有待审批任务。"
        self.db.clear_pending_approval(principal_key)
        return "已拒绝并清除待审批任务。"

    def _needs_external_write_approval(self, message: str) -> bool:
        lower = message.lower()
        if not any(h in lower for h in _WRITE_HINTS):
            return False

        paths = _ABS_PATH_RE.findall(message)
        for raw in paths:
            candidate = Path(raw).expanduser()
            try:
                resolved = candidate.resolve()
            except OSError:
                resolved = candidate
            if self._is_external_path(resolved):
                return True

        return any(h in lower for h in _OUTSIDE_HINTS)

    def _is_external_path(self, path: Path) -> bool:
        try:
            path.relative_to(self._project_root)
            return False
        except ValueError:
            return True

    @staticmethod
    def _looks_like_sandbox_block(text: str) -> bool:
        lower = text.lower()
        return any(hint in lower for hint in _SANDBOX_BLOCK_HINTS)

    def _approval_prompt(self, message: str) -> str:
        preview = self._shrink(message, 140)
        return (
            "检测到该请求可能涉及项目外目录的增删改，已暂停执行。\n"
            "发送 /approve（或 /同意）后将以全权限执行一次；"
            "发送 /reject（或 /拒绝）取消。\n"
            f"待审批内容: {preview}"
        )
