from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class SendResult:
    session_id: str
    text: str
    usage: dict[str, Any] | None
    raw: str


class EngineRunner(ABC):
    name: str

    @property
    @abstractmethod
    def default_model(self) -> str: ...

    @abstractmethod
    async def send(
        self,
        message: str,
        session_id: str | None,
        model: str,
        privileged: bool = False,
    ) -> SendResult: ...

    @abstractmethod
    def list_models(self) -> list[str]: ...

    @abstractmethod
    def validate_model(self, model: str) -> bool: ...
