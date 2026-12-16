"""Direct OpenAI Responses API adapter."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import httpx

from app.infrastructure.ai.contracts import (
    AICreditsRequired,
    AIInvalidOutput,
    AIProviderUnavailable,
)
from app.infrastructure.ai.tracking import record_usage


def _strict_schema(value: Any) -> Any:
    # OpenAI requires every field, including nullable fields, in strict mode.
    if isinstance(value, dict):
        if value.get("type") == "object":
            value["additionalProperties"] = False
            value["required"] = list(value.get("properties", {}))
        if "const" in value:
            value["enum"] = [value.pop("const")]
        if "type" in value or "anyOf" in value:
            value.pop("default", None)
        for child in value.values():
            _strict_schema(child)
    elif isinstance(value, list):
        for child in value:
            _strict_schema(child)
    return value


class OpenAIProvider:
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
        model: str,
        output_schema: dict[str, Any] | None = None,
    ) -> str:
        fmt: dict[str, Any] = {"type": "json_object"}
        if output_schema is not None:
            fmt = {
                "type": "json_schema",
                "name": "ai_task_response",
                "strict": True,
                "schema": _strict_schema(deepcopy(output_schema)),
            }
        body = {
            "model": model,
            "instructions": instructions,
            "input": input_text,
            "store": False,
            "max_output_tokens": max_output_tokens,
            "text": {"format": fmt},
        }
        if model == "gpt-6-luna":
            body["reasoning"] = {"effort": "none"}
        try:
            async with httpx.AsyncClient(
                timeout=self.timeout, transport=self.transport, trust_env=False
            ) as client:
                response = await client.post(
                    "https://api.openai.com/v1/responses",
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                )
                response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 402:
                raise AICreditsRequired() from exc
            if exc.response.status_code == 429:
                try:
                    code = exc.response.json()["error"]["code"]
                except (ValueError, KeyError, TypeError):
                    code = None
                if code in ("insufficient_quota", "billing_hard_limit_reached"):
                    raise AICreditsRequired() from exc
            raise AIProviderUnavailable() from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise AIProviderUnavailable() from exc

        try:
            record_usage(response.json())
            data = response.json()
            if data["status"] != "completed":
                raise AIInvalidOutput()
            parts = [
                part
                for item in data["output"]
                if item["type"] == "message"
                for part in item["content"]
            ]
            if len(parts) != 1 or parts[0]["type"] != "output_text":
                raise AIInvalidOutput()
            content = parts[0]["text"]
            if not isinstance(content, str) or not content.strip() or len(content) > 65_536:
                raise AIInvalidOutput()
            return content
        except (ValueError, KeyError, TypeError) as exc:
            raise AIInvalidOutput() from exc
