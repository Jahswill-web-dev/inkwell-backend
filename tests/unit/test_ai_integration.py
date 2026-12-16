from __future__ import annotations

import json
import logging
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.infrastructure.ai.contracts import (
    AIConfigurationError,
    AICreditsRequired,
    AIInvalidOutput,
    AIProviderUnavailable,
    AITaskDisabled,
)
from app.infrastructure.ai.providers.openai import OpenAIProvider
from app.infrastructure.ai.providers.openrouter import OpenRouterProvider
from app.infrastructure.ai.providers.qwen import QwenProvider
from app.infrastructure.ai.service import AIService, create_ai_service
from app.infrastructure.ai.tasks import AITask
from app.modules.seo.ai_review import SEOReviewOutput


class ExampleOutput(BaseModel):
    recommendation: str


@pytest.mark.asyncio
async def test_direct_openai_review_accepts_completed_empty_result() -> None:
    config = settings(
        ai_enabled_tasks=["seo_fix_recommendations"],
        ai_provider_overrides={"seo_fix_recommendations": "openai"},
        OPENAI_API_KEY="test-key",
    )
    service = create_ai_service(config)
    adapter = service.providers["openai"]
    assert isinstance(adapter, OpenAIProvider)

    def respond(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.openai.com/v1/responses"
        assert request.headers["authorization"] == "Bearer test-key"
        body = json.loads(request.content)
        assert body["model"] == "gpt-6-luna"
        schema = body["text"]["format"]["schema"]
        item = schema["$defs"]["Recommendation"]
        assert item["additionalProperties"] is False
        assert "evidence_references" in item["required"]
        part = {"type": "output_text", "text": '{"fixes":[],"opportunities":[]}'}
        return httpx.Response(
            200, json={"status": "completed", "output": [{"type": "message", "content": [part]}]}
        )

    adapter.transport = httpx.MockTransport(respond)
    result = await service.generate(
        task=AITask.SEO_FIX_RECOMMENDATIONS,
        instructions="Review",
        input_text="facts",
        output_schema=SEOReviewOutput,
    )
    assert result.data.fixes == result.data.opportunities == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "payload", "error"),
    [
        (429, {"error": {"code": "insufficient_quota"}}, AICreditsRequired),
        (429, {"error": {"code": "rate_limit_exceeded"}}, AIProviderUnavailable),
        (200, {"status": "incomplete", "output": []}, AIInvalidOutput),
        (
            200,
            {
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "refusal"}]}],
            },
            AIInvalidOutput,
        ),
    ],
)
async def test_direct_openai_errors(
    status: int, payload: dict[str, Any], error: type[Exception]
) -> None:
    adapter = OpenAIProvider(
        api_key="test-key",
        model="gpt-6-luna",
        timeout=2,
        transport=httpx.MockTransport(lambda _: httpx.Response(status, json=payload)),
    )
    with pytest.raises(error):
        await adapter.generate(
            instructions="Review", input_text="facts", model=adapter.model, max_output_tokens=256
        )


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "postgresql+psycopg://user:pass@localhost/database",
        "jwt_secret_key": "a-secure-test-secret-with-32-characters",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class FakeProvider:
    model = "test-model"

    def __init__(self, response: str = '{"recommendation":"Fix the link"}') -> None:
        self.response = response
        self.calls: list[tuple[str, str, int, str]] = []

    async def generate(
        self,
        *,
        instructions: str,
        input_text: str,
        max_output_tokens: int,
        model: str,
        output_schema: dict[str, Any] | None = None,
    ) -> str:
        self.calls.append((instructions, input_text, max_output_tokens, model))
        return self.response


@pytest.mark.asyncio
async def test_disabled_task_never_calls_provider() -> None:
    provider = FakeProvider()
    service = AIService(settings(), {"qwen": provider})

    with pytest.raises(AITaskDisabled):
        await service.generate(
            task=AITask.SEO_FIX_RECOMMENDATIONS,
            instructions="instructions",
            input_text="site facts",
            output_schema=ExampleOutput,
        )
    assert provider.calls == []


@pytest.mark.asyncio
async def test_task_override_selects_provider_and_validates_output(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeProvider()
    config = settings(
        ai_default_provider="other",
        ai_enabled_tasks=["seo_fix_recommendations"],
        ai_provider_overrides={"seo_fix_recommendations": "qwen"},
        ai_qwen_base_url="http://qwen:8000/v1",
        ai_qwen_model="qwen-test",
    )
    with caplog.at_level(logging.INFO, logger="app.infrastructure.ai.service"):
        result = await AIService(config, {"qwen": provider}).generate(
            task=AITask.SEO_FIX_RECOMMENDATIONS,
            instructions="secret instruction",
            input_text="private website content",
            output_schema=ExampleOutput,
        )

    assert result.data.recommendation == "Fix the link"
    assert (result.provider, result.model) == ("qwen", "test-model")
    assert len(provider.calls) == 1
    assert provider.calls[0][0].startswith("secret instruction\nReturn only a JSON object")
    assert provider.calls[0][1:] == ("private website content", 1024, "test-model")
    assert "task=seo_fix_recommendations provider=qwen model=test-model" in caplog.text
    assert "outcome=success" in caplog.text
    assert "secret instruction" not in caplog.text
    assert "private website content" not in caplog.text


@pytest.mark.asyncio
async def test_missing_provider_and_invalid_model_output_are_explicit() -> None:
    config = settings(ai_default_provider="missing", ai_enabled_tasks=["seo_fix_recommendations"])
    with pytest.raises(AIConfigurationError):
        await AIService(config, {}).generate(
            task=AITask.SEO_FIX_RECOMMENDATIONS,
            instructions="x",
            input_text="y",
            output_schema=ExampleOutput,
        )

    config = settings(
        ai_enabled_tasks=["seo_fix_recommendations"],
        ai_qwen_base_url="http://qwen:8000/v1",
        ai_qwen_model="qwen-test",
    )
    with pytest.raises(AIInvalidOutput):
        await AIService(config, {"qwen": FakeProvider('{"unexpected":"value"}')}).generate(
            task=AITask.SEO_FIX_RECOMMENDATIONS,
            instructions="x",
            input_text="y",
            output_schema=ExampleOutput,
        )


@pytest.mark.asyncio
async def test_default_provider_changes_without_changing_caller() -> None:
    provider = FakeProvider()
    config = settings(
        ai_default_provider="future_provider", ai_enabled_tasks=["seo_fix_recommendations"]
    )
    result = await AIService(config, {"future_provider": provider}).generate(
        task=AITask.SEO_FIX_RECOMMENDATIONS,
        instructions="x",
        input_text="y",
        output_schema=ExampleOutput,
    )
    assert result.provider == "future_provider"
    assert len(provider.calls) == 1


@pytest.mark.asyncio
async def test_task_model_override_reaches_provider() -> None:
    provider = FakeProvider()
    config = settings(
        ai_default_provider="openrouter",
        ai_enabled_tasks=["seo_fix_recommendations"],
        ai_openrouter_api_key="private-key",
        ai_openrouter_model="vendor/default",
        ai_model_overrides={"seo_fix_recommendations": "vendor/other"},
    )
    result = await AIService(config, {"openrouter": provider}).generate(
        task=AITask.SEO_FIX_RECOMMENDATIONS,
        instructions="x",
        input_text="y",
        output_schema=ExampleOutput,
    )
    assert result.model == "vendor/other"
    assert provider.calls[0][3] == "vendor/other"


def test_factory_registers_openrouter_provider() -> None:
    config = settings(
        ai_default_provider="openrouter",
        ai_enabled_tasks=["seo_fix_recommendations"],
        ai_openrouter_api_key="private-key",
        ai_openrouter_model="vendor/model",
    )
    provider = create_ai_service(config).providers["openrouter"]
    assert isinstance(provider, OpenRouterProvider)
    assert provider.model == "vendor/model"


@pytest.mark.asyncio
async def test_provider_failure_has_no_automatic_fallback(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class UnavailableProvider(FakeProvider):
        async def generate(
            self,
            *,
            instructions: str,
            input_text: str,
            max_output_tokens: int,
            model: str,
            output_schema: dict[str, Any] | None = None,
        ) -> str:
            raise AIProviderUnavailable()

    fallback = FakeProvider()
    config = settings(ai_default_provider="primary", ai_enabled_tasks=["seo_fix_recommendations"])
    with caplog.at_level(logging.INFO, logger="app.infrastructure.ai.service"):
        with pytest.raises(AIProviderUnavailable):
            service = AIService(config, {"primary": UnavailableProvider(), "fallback": fallback})
            await service.generate(
                task=AITask.SEO_FIX_RECOMMENDATIONS,
                instructions="secret instruction",
                input_text="private website content",
                output_schema=ExampleOutput,
            )
    assert fallback.calls == []
    assert "outcome=AIProviderUnavailable" in caplog.text
    assert "secret instruction" not in caplog.text
    assert "private website content" not in caplog.text


@pytest.mark.asyncio
async def test_qwen_adapter_sends_chat_request_and_reads_json() -> None:
    captured: dict[str, Any] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": '{"recommendation":"Fix the link"}'},
                        "finish_reason": "stop",
                    }
                ]
            },
        )

    provider = QwenProvider(
        base_url="http://qwen:8000/v1/",
        model="qwen-test",
        api_key="private-key",
        timeout=2,
        transport=httpx.MockTransport(respond),
    )
    content = await provider.generate(
        instructions="Use JSON", input_text="site facts", max_output_tokens=256
    )

    assert content == '{"recommendation":"Fix the link"}'
    assert captured == {
        "url": "http://qwen:8000/v1/chat/completions",
        "authorization": "Bearer private-key",
        "body": {
            "model": "qwen-test",
            "messages": [
                {"role": "system", "content": "Use JSON"},
                {"role": "user", "content": "site facts"},
            ],
            "max_tokens": 256,
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500])
async def test_qwen_adapter_reports_http_failure(status: int) -> None:
    provider = QwenProvider(
        base_url="http://qwen:8000/v1",
        model="qwen-test",
        api_key=None,
        timeout=2,
        transport=httpx.MockTransport(lambda _request: httpx.Response(status)),
    )
    with pytest.raises(AIProviderUnavailable):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)


@pytest.mark.asyncio
async def test_qwen_adapter_reports_timeout_and_truncated_output() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = QwenProvider(
        base_url="http://qwen:8000/v1",
        model="qwen-test",
        api_key=None,
        timeout=2,
        transport=httpx.MockTransport(timeout),
    )
    with pytest.raises(AIProviderUnavailable):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)

    provider = QwenProvider(
        base_url="http://qwen:8000/v1",
        model="qwen-test",
        api_key=None,
        timeout=2,
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200, json={"choices": [{"message": {"content": "{}"}, "finish_reason": "length"}]}
            )
        ),
    )
    with pytest.raises(AIInvalidOutput):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)


@pytest.mark.asyncio
async def test_openrouter_adapter_sends_json_request_with_selected_model() -> None:
    captured: dict[str, Any] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"recommendation":"Fix it"}'}, "finish_reason": "stop"}
                ]
            },
        )

    provider = OpenRouterProvider(
        api_key="private-key",
        model="vendor/default",
        timeout=2,
        transport=httpx.MockTransport(respond),
    )
    content = await provider.generate(
        instructions="Use JSON",
        input_text="site facts",
        max_output_tokens=256,
        model="vendor/selected",
    )
    assert content == '{"recommendation":"Fix it"}'
    assert captured == {
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "authorization": "Bearer private-key",
        "body": {
            "model": "vendor/selected",
            "messages": [
                {"role": "system", "content": "Use JSON"},
                {"role": "user", "content": "site facts"},
            ],
            "max_tokens": 256,
            "response_format": {"type": "json_object"},
        },
    }


@pytest.mark.asyncio
async def test_openrouter_adapter_requires_schema_capable_endpoint() -> None:
    captured: dict[str, Any] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": '{"recommendation":"Fix it"}'}}]},
        )

    provider = OpenRouterProvider(
        api_key="private-key",
        model="openrouter/free",
        timeout=2,
        transport=httpx.MockTransport(respond),
    )
    schema = ExampleOutput.model_json_schema()
    await provider.generate(
        instructions="Use JSON",
        input_text="site facts",
        max_output_tokens=256,
        output_schema=schema,
    )

    assert captured["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "ai_task_response", "strict": True, "schema": schema},
    }
    assert captured["provider"] == {"require_parameters": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 429, 500])
async def test_openrouter_adapter_reports_http_failure(status: int) -> None:
    provider = OpenRouterProvider(
        api_key="private-key",
        model="vendor/model",
        timeout=2,
        transport=httpx.MockTransport(lambda _request: httpx.Response(status)),
    )
    with pytest.raises(AIProviderUnavailable):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)


@pytest.mark.asyncio
async def test_openrouter_adapter_reports_payment_required() -> None:
    provider = OpenRouterProvider(
        api_key="private-key",
        model="vendor/model",
        timeout=2,
        transport=httpx.MockTransport(lambda _request: httpx.Response(402)),
    )
    with pytest.raises(AICreditsRequired):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)


@pytest.mark.asyncio
async def test_openrouter_adapter_reports_timeout() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    provider = OpenRouterProvider(
        api_key="private-key",
        model="vendor/model",
        timeout=2,
        transport=httpx.MockTransport(timeout),
    )
    with pytest.raises(AIProviderUnavailable):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)


@pytest.mark.asyncio
@pytest.mark.parametrize("content,finish_reason", [(None, "stop"), ("{}", "length")])
async def test_openrouter_adapter_rejects_empty_or_truncated_output(
    content: str | None, finish_reason: str
) -> None:
    def respond(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]},
        )

    provider = OpenRouterProvider(
        api_key="private-key",
        model="vendor/model",
        timeout=2,
        transport=httpx.MockTransport(respond),
    )
    with pytest.raises(AIInvalidOutput):
        await provider.generate(instructions="x", input_text="y", max_output_tokens=256)
