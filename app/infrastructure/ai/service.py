"""Route feature requests to configured AI providers and validate their output."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from time import perf_counter

from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.infrastructure.ai.contracts import (
    AIConfigurationError,
    AIInvalidOutput,
    AIProvider,
    AIResult,
    AITaskDisabled,
)
from app.infrastructure.ai.providers.openai import OpenAIProvider
from app.infrastructure.ai.providers.openrouter import OpenRouterProvider
from app.infrastructure.ai.providers.qwen import QwenProvider
from app.infrastructure.ai.tasks import AITask
from app.infrastructure.ai.tracking import record

logger = logging.getLogger(__name__)


class AIService:
    def __init__(self, settings: Settings, providers: Mapping[str, AIProvider]) -> None:
        self.settings = settings
        self.providers = providers

    async def generate[OutputT: BaseModel](
        self,
        *,
        task: AITask,
        instructions: str,
        input_text: str,
        output_schema: type[OutputT],
    ) -> AIResult[OutputT]:
        provider_name = self.settings.ai_provider_overrides.get(
            task.value, self.settings.ai_default_provider
        )
        provider = self.providers.get(provider_name)
        model = (
            self.settings.ai_model_overrides.get(task.value, provider.model) if provider else "none"
        )
        record(provider=provider_name, model=model)
        started = perf_counter()
        outcome = "success"
        try:
            if task.value not in self.settings.ai_enabled_tasks:
                raise AITaskDisabled()
            if provider is None:
                raise AIConfigurationError()
            schema_dict = output_schema.model_json_schema()
            schema = json.dumps(schema_dict, separators=(",", ":"))
            json_instructions = (
                f"{instructions}\nReturn only a JSON object matching this schema: {schema}"
                if not isinstance(provider, (OpenRouterProvider, OpenAIProvider))
                else f"{instructions}\nReturn a JSON object with the required fields."
            )
            raw = await provider.generate(
                instructions=json_instructions,
                input_text=input_text,
                max_output_tokens=self.settings.ai_max_output_tokens,
                model=model,
                output_schema=schema_dict,
            )
            if len(raw) > 65_536:
                raise AIInvalidOutput()
            try:
                data = output_schema.model_validate_json(raw)
            except (ValidationError, ValueError) as exc:
                raise AIInvalidOutput() from exc
            return AIResult(data=data, provider=provider_name, model=model)
        except Exception as exc:
            outcome = type(exc).__name__
            raise
        finally:
            logger.info(
                "ai_task task=%s provider=%s model=%s duration_ms=%.0f outcome=%s",
                task.value,
                provider_name,
                model,
                (perf_counter() - started) * 1000,
                outcome,
            )


def create_ai_service(settings: Settings) -> AIService:
    providers: dict[str, AIProvider] = {}
    if settings.ai_openai_api_key:
        providers["openai"] = OpenAIProvider(
            api_key=settings.ai_openai_api_key.get_secret_value(),
            model=settings.ai_openai_model,
            timeout=settings.ai_request_timeout_seconds,
        )
    if settings.ai_qwen_base_url and settings.ai_qwen_model:
        providers["qwen"] = QwenProvider(
            base_url=settings.ai_qwen_base_url,
            model=settings.ai_qwen_model,
            api_key=settings.ai_qwen_api_key.get_secret_value()
            if settings.ai_qwen_api_key
            else None,
            timeout=settings.ai_request_timeout_seconds,
        )
    if settings.ai_openrouter_api_key and settings.ai_openrouter_model:
        providers["openrouter"] = OpenRouterProvider(
            api_key=settings.ai_openrouter_api_key.get_secret_value(),
            model=settings.ai_openrouter_model,
            timeout=settings.ai_request_timeout_seconds,
        )
    return AIService(settings, providers)
