import pytest
from pydantic import ValidationError

from app.core.config import Settings


def valid_settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": "postgresql+psycopg://user:pass@localhost/database",
        "jwt_secret_key": "a-secure-test-secret-with-32-characters",
        "_env_file": None,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_normalizes_api_prefix() -> None:
    assert valid_settings(api_v1_prefix="v2/").api_v1_prefix == "/v2"


@pytest.mark.parametrize(
    "database_url",
    [
        "sqlite+aiosqlite:///test.db",
        "postgresql+asyncpg://user:pass@localhost/database",
        "not-a-url",
    ],
)
def test_rejects_unsupported_database_urls(database_url: str) -> None:
    with pytest.raises(ValidationError, match="postgresql\\+psycopg"):
        valid_settings(database_url=database_url)


def test_normalizes_render_postgres_database_url() -> None:
    settings = valid_settings(
        database_url="postgresql://render_user:secret@internal-host:5432/inkwell"
    )

    assert (
        settings.database_url
        == "postgresql+psycopg://render_user:secret@internal-host:5432/inkwell"
    )


def test_rejects_placeholder_secret_in_production() -> None:
    with pytest.raises(ValidationError, match="non-development JWT secret"):
        valid_settings(
            app_env="production",
            jwt_secret_key="replace-with-at-least-32-random-characters",
        )


@pytest.mark.parametrize(
    "field",
    [
        "login_rate_limit_email_failures",
        "login_rate_limit_ip_failures",
        "login_rate_limit_window_seconds",
    ],
)
def test_rejects_non_positive_login_rate_limit_settings(field: str) -> None:
    with pytest.raises(ValidationError):
        valid_settings(**{field: 0})


def test_production_no_longer_requires_retired_voice_credentials() -> None:
    settings = valid_settings(app_env="production")
    assert settings.app_env == "production"


def test_ai_tasks_are_disabled_by_default() -> None:
    assert valid_settings().ai_enabled_tasks == []


def test_enabled_qwen_task_requires_endpoint_and_model() -> None:
    with pytest.raises(ValidationError, match="AI_QWEN_BASE_URL"):
        valid_settings(ai_enabled_tasks=["seo_fix_recommendations"])


def test_ai_rejects_unknown_tasks_and_invalid_endpoint() -> None:
    with pytest.raises(ValidationError, match="Unknown AI tasks"):
        valid_settings(ai_enabled_tasks=["unknown_task"])
    with pytest.raises(ValidationError, match="HTTP\\(S\\) URL"):
        valid_settings(ai_qwen_base_url="file:///private/model")


def test_enabled_openrouter_task_requires_key_and_model() -> None:
    with pytest.raises(ValidationError, match="AI_OPENROUTER_API_KEY"):
        valid_settings(
            ai_default_provider="openrouter", ai_enabled_tasks=["seo_fix_recommendations"]
        )
    assert (
        valid_settings(
            ai_default_provider="openrouter",
            ai_enabled_tasks=["seo_fix_recommendations"],
            ai_openrouter_api_key="private-key",
            ai_openrouter_model="vendor/model",
        ).ai_openrouter_model
        == "vendor/model"
    )


def test_ai_rejects_unknown_or_empty_model_override() -> None:
    with pytest.raises(ValidationError, match="Unknown AI tasks"):
        valid_settings(ai_model_overrides={"unknown_task": "vendor/model"})
    with pytest.raises(ValidationError, match="model override"):
        valid_settings(ai_model_overrides={"seo_fix_recommendations": " "})


def test_existing_openrouter_environment_names_are_supported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "private-key")
    monkeypatch.setenv("OPENROUTER_MODEL_ID", "vendor/model")
    monkeypatch.setenv("OPENROUTER_MAX_OUTPUT_TOKENS", "4096")
    monkeypatch.setenv("AI_ENABLED_TASKS", '["seo_fix_recommendations"]')
    settings = valid_settings()
    assert settings.ai_default_provider == "openrouter"
    assert settings.ai_openrouter_api_key is not None
    assert settings.ai_openrouter_api_key.get_secret_value() == "private-key"
    assert settings.ai_openrouter_model == "vendor/model"
    assert settings.ai_max_output_tokens == 4096
