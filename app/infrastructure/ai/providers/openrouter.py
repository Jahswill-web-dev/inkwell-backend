"""OpenRouter chat-completions adapter for shared AI tasks."""

from __future__ import annotations

from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.infrastructure.ai.contracts import (
    AICreditsRequired,
    AIInvalidOutput,
    AIProviderUnavailable,
)
from app.infrastructure.ai.tracking import record_usage


class _Message(BaseModel):
    content: str | None = None


class _Choice(BaseModel):
    message: _Message
    finish_reason: str | None = None


class _Completion(BaseModel):
    choices: list[_Choice]


class OpenRouterProvider:
    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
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
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport, trust_env=False
            ) as client:
                response = await client.post(
                    "https://openrouter.ai/api/v1/chat/completions",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": model or self.model,
                        "messages": [
                            {"role": "system", "content": instructions},
                            {"role": "user", "content": input_text},
                        ],
                        "max_tokens": max_output_tokens,
                        "response_format": (
                            {
                                "type": "json_schema",
                                "json_schema": {
                                    "name": "ai_task_response",
                                    "strict": True,
                                    "schema": output_schema,
                                },
                            }
                            if output_schema is not None
                            else {"type": "json_object"}
                        ),
                        **(
                            {"provider": {"require_parameters": True}}
                            if output_schema is not None
                            else {}
                        ),
                    },
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 402:
                raise AICreditsRequired() from exc
            raise AIProviderUnavailable() from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise AIProviderUnavailable() from exc

        try:
            record_usage(response.json())
            completion = _Completion.model_validate(response.json())
            choice = completion.choices[0]
            content = choice.message.content
            if choice.finish_reason == "length" or not content or len(content) > 65_536:
                raise AIInvalidOutput()
            return content
        except AIInvalidOutput:
            raise
        except (ValueError, ValidationError, IndexError) as exc:
            raise AIInvalidOutput() from exc
