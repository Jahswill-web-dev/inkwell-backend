"""Provider-independent contracts for AI tasks."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel


class AIProvider(Protocol):
    model: str

    async def generate(
        self,
        *,
        instructions: str,
        input_text: str,
        max_output_tokens: int,
        model: str,
        output_schema: dict[str, Any] | None = None,
    ) -> str: ...


@dataclass(frozen=True)
class AIResult[OutputT: BaseModel]:
    data: OutputT
    provider: str
    model: str


class AIError(Exception):
    """A safe, expected failure in a shared AI task."""


class AITaskDisabled(AIError):
    def __init__(self) -> None:
        super().__init__("This AI task is disabled")


class AIProviderUnavailable(AIError):
    def __init__(self) -> None:
        super().__init__("The AI provider is unavailable")


class AICreditsRequired(AIError):
    def __init__(self) -> None:
        super().__init__("The AI provider requires credits or a higher spending limit")


class AIInvalidOutput(AIError):
    def __init__(self) -> None:
        super().__init__("The AI provider returned invalid output")


class AIConfigurationError(AIError):
    def __init__(self) -> None:
        super().__init__("The AI provider is not configured")
