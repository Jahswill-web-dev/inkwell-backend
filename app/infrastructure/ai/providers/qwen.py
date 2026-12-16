"""OpenAI-compatible chat-completions adapter for Oracle-hosted Qwen."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.infrastructure.ai.contracts import AIInvalidOutput, AIProviderUnavailable
from app.infrastructure.ai.tracking import record_usage


class _Message(BaseModel):
    content: str


class _Choice(BaseModel):
    message: _Message
    finish_reason: str | None = None


class _Completion(BaseModel):
    choices: list[_Choice]


class QwenProvider:
    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str | None,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.transport = transport

    async def generate(
        self,
        *,
        instructions: str,
        input_text: str,
        max_output_tokens: int,
        model: str | None = None,
        output_schema: dict[str, Any] | None = None,
    ) -> str:
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport, trust_env=False
            ) as client:
                response = await client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json={
                        "model": model or self.model,
                        "messages": [
                            {"role": "system", "content": instructions},
                            {"role": "user", "content": input_text},
                        ],
                        "max_tokens": max_output_tokens,
                    },
                )
                response.raise_for_status()
        except (httpx.HTTPError, ValueError) as exc:
            raise AIProviderUnavailable() from exc
        try:
            record_usage(response.json())
            completion = _Completion.model_validate(response.json())
            choice = completion.choices[0]
            if choice.finish_reason == "length" or len(choice.message.content) > 65_536:
                raise AIInvalidOutput()
            return choice.message.content
        except AIInvalidOutput:
            raise
        except (ValueError, ValidationError, IndexError) as exc:
            raise AIInvalidOutput() from exc
