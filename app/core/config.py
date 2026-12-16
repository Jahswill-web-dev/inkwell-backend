from __future__ import annotations

from functools import lru_cache
from typing import Literal, Self

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from app.infrastructure.ai.tasks import AITask


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and an optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_name: str = "Inkwell API"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = Field(default=False, validation_alias="APP_DEBUG")
    api_v1_prefix: str = "/api/v1"

    database_url: str
    test_database_url: str | None = None
    database_echo: bool = False

    cors_origins: list[str] = Field(default_factory=list)

    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: Literal["HS256"] = "HS256"
    jwt_access_token_expire_minutes: int = Field(default=30, gt=0)
    refresh_session_days: int = Field(default=30, gt=0)
    jwt_issuer: str = "inkwell-api"
    jwt_audience: str = "inkwell-client"

    login_rate_limit_email_failures: int = Field(default=5, gt=0)
    login_rate_limit_ip_failures: int = Field(default=20, gt=0)
    login_rate_limit_window_seconds: int = Field(default=900, gt=0)

    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str = "http://localhost:3000/integrations/google/callback"
    seo_token_key: SecretStr | None = None
    dataforseo_login: SecretStr | None = None
    dataforseo_password: SecretStr | None = None
    dataforseo_daily_limit: int = Field(default=10, ge=0, le=10000)
    seo_browser_enabled: bool = True
    seo_asset_limit: int = Field(default=36, ge=0, le=100)
    seo_pagespeed_key: SecretStr | None = None
    seo_gsc_properties: dict[str, str] = Field(default_factory=dict)
    seo_crux_key: SecretStr | None = None
    seo_gsc_tokens: dict[str, SecretStr] = Field(default_factory=dict)
    seo_region: str | None = None
    seo_audit_max_pages: int = Field(default=20, ge=1, le=20)
    seo_audit_request_delay_seconds: float = Field(default=0.5, ge=0.2)
    seo_audit_timeout_seconds: float = Field(default=8, gt=0, le=30)
    seo_audit_max_response_bytes: int = Field(default=1_000_000, ge=10_000, le=5_000_000)

    ai_default_provider: str = Field(
        default="qwen", validation_alias=AliasChoices("AI_DEFAULT_PROVIDER", "AI_PROVIDER")
    )
    ai_enabled_tasks: list[str] = Field(default_factory=list)
    ai_provider_overrides: dict[str, str] = Field(default_factory=dict)
    ai_model_overrides: dict[str, str] = Field(default_factory=dict)
    ai_qwen_base_url: str | None = None
    ai_qwen_model: str | None = None
    ai_qwen_api_key: SecretStr | None = None
    ai_openai_api_key: SecretStr | None = Field(
        default=None, validation_alias=AliasChoices("AI_OPENAI_API_KEY", "OPENAI_API_KEY")
    )
    ai_openai_model: str = "gpt-6-luna"
    ai_openrouter_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("AI_OPENROUTER_API_KEY", "OPENROUTER_API_KEY"),
    )
    ai_openrouter_model: str | None = Field(
        default=None,
        validation_alias=AliasChoices("AI_OPENROUTER_MODEL", "OPENROUTER_MODEL_ID"),
    )
    ai_request_timeout_seconds: float = Field(
        default=60,
        gt=0,
        le=300,
        validation_alias=AliasChoices(
            "AI_REQUEST_TIMEOUT_SECONDS", "OPENROUTER_REQUEST_TIMEOUT_SECONDS"
        ),
    )
    ai_max_output_tokens: int = Field(
        default=1024,
        ge=64,
        le=8192,
        validation_alias=AliasChoices("AI_MAX_OUTPUT_TOKENS", "OPENROUTER_MAX_OUTPUT_TOKENS"),
    )

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @field_validator("api_v1_prefix")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        normalized = "/" + value.strip("/")
        if normalized == "/":
            raise ValueError("API_V1_PREFIX must not be the root path")
        return normalized

    @field_validator("database_url", "test_database_url")
    @classmethod
    def validate_database_url(cls, value: str | None) -> str | None:
        if value is None:
            return value
        try:
            url = make_url(value)
        except Exception as exc:
            raise ValueError(
                "Database URL must be valid and use the postgresql+psycopg async driver"
            ) from exc
        # Render's managed Postgres connection string uses the generic
        # ``postgresql://`` scheme. Select psycopg explicitly so SQLAlchemy
        # creates the async engine expected by the application.
        if url.drivername == "postgresql":
            return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)
        if url.drivername != "postgresql+psycopg":
            raise ValueError("Database URL must use the postgresql+psycopg async driver")
        return value

    @model_validator(mode="after")
    def reject_development_secret_in_production(self) -> Self:
        if self.app_env == "production" and self.jwt_secret_key.startswith("replace-"):
            raise ValueError("A non-development JWT secret is required in production")
        valid_tasks = {task.value for task in AITask}
        if (
            unknown := (
                set(self.ai_enabled_tasks)
                | set(self.ai_provider_overrides)
                | set(self.ai_model_overrides)
            )
            - valid_tasks
        ):
            raise ValueError(f"Unknown AI tasks: {', '.join(sorted(unknown))}")
        if not self.ai_default_provider.strip() or any(
            not provider.strip() for provider in self.ai_provider_overrides.values()
        ):
            raise ValueError("AI provider names cannot be empty")
        if any(not model.strip() for model in self.ai_model_overrides.values()):
            raise ValueError("AI model override names cannot be empty")
        selected = {
            self.ai_provider_overrides.get(task, self.ai_default_provider)
            for task in self.ai_enabled_tasks
        }
        if "qwen" in selected and (not self.ai_qwen_base_url or not self.ai_qwen_model):
            raise ValueError("Enabled Qwen AI tasks require AI_QWEN_BASE_URL and AI_QWEN_MODEL")
        if "openai" in selected and (
            not self.ai_openai_api_key
            or not self.ai_openai_api_key.get_secret_value().strip()
            or not self.ai_openai_model.strip()
        ):
            raise ValueError("Enabled OpenAI tasks require OPENAI_API_KEY and a model")
        if "openrouter" in selected and (
            not self.ai_openrouter_api_key or not self.ai_openrouter_model
        ):
            raise ValueError(
                "Enabled OpenRouter AI tasks require AI_OPENROUTER_API_KEY and AI_OPENROUTER_MODEL"
            )
        if self.ai_qwen_base_url:
            from urllib.parse import urlsplit

            url = urlsplit(self.ai_qwen_base_url)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise ValueError(
                    "AI_QWEN_BASE_URL must be an HTTP(S) URL without query or fragment"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide immutable settings instance."""

    return Settings()
