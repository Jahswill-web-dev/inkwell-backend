from __future__ import annotations

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and an optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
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

    ai_provider: Literal["vertex", "openrouter"] = "vertex"
    consultant_enabled: bool = True
    consultant_model: str = "gpt-5.6-luna"
    consultant_request_timeout_seconds: float = 120
    generation_performance_owner_email: str | None = None

    vertex_project_id: str | None = None
    vertex_location: str = "global"
    vertex_model_id: str = "gemini-2.5-flash"
    vertex_request_timeout_seconds: float = Field(default=45, gt=0)
    vertex_max_output_tokens: int = Field(default=4096, gt=0)

    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model_id: str = "deepseek/deepseek-v4-pro-0813"
    openrouter_request_timeout_seconds: float = Field(default=60, gt=0)
    openrouter_max_output_tokens: int = Field(default=4096, gt=0)
    openrouter_data_collection: Literal["allow", "deny"] = "deny"
    openrouter_allow_fallbacks: bool = True
    # OpenAI Live voice interviews
    openai_api_key: SecretStr | None = Field(default=None)
    openai_live_model: str = Field(default="gpt-live-1", min_length=1)
    openai_interview_question_model: str = Field(default="gpt-5.6-luna", min_length=1)
    openai_realtime_request_timeout_seconds: float = Field(default=20, gt=0)
    openai_knowledge_extraction_model: str = Field(default="gpt-5.6-luna", min_length=1)
    openai_knowledge_extraction_request_timeout_seconds: float = Field(default=60, gt=0)
    openai_knowledge_extraction_max_output_tokens: int = Field(default=4_000, gt=0)
    openai_reasoning_effort: Literal["none", "minimal", "low", "medium", "high", "xhigh"] = (
        "medium"
    )

    # Realtime voice interview provider. This is deliberately server-controlled;
    # interview guests cannot select or override it.
    voice_interview_provider: Literal["openai_live", "elevenlabs"] = "openai_live"
    elevenlabs_api_key: SecretStr | None = Field(default=None)
    elevenlabs_agent_id: str | None = Field(default=None, min_length=1)
    elevenlabs_webhook_secret: SecretStr | None = Field(default=None)
    elevenlabs_base_url: str = "https://api.elevenlabs.io"
    elevenlabs_request_timeout_seconds: float = Field(default=20, gt=0)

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

    @field_validator("openrouter_api_key", mode="before")
    @classmethod
    def normalize_openrouter_api_key(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(
        "openai_api_key", "elevenlabs_api_key", "elevenlabs_webhook_secret", mode="before"
    )
    @classmethod
    def normalize_openai_api_key(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("openrouter_base_url")
    @classmethod
    def validate_openrouter_base_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.startswith(("https://", "http://")):
            raise ValueError("OPENROUTER_BASE_URL must be an HTTP or HTTPS URL")
        return normalized

    @field_validator("elevenlabs_agent_id", mode="before")
    @classmethod
    def normalize_elevenlabs_agent_id(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value

    @field_validator("elevenlabs_base_url")
    @classmethod
    def validate_elevenlabs_base_url(cls, value: str) -> str:
        normalized = value.strip().rstrip("/")
        if not normalized.startswith(("https://", "http://")):
            raise ValueError("ELEVENLABS_BASE_URL must be an HTTP or HTTPS URL")
        return normalized

    @model_validator(mode="after")
    def reject_development_secret_in_production(self) -> Self:
        if self.app_env == "production" and self.jwt_secret_key.startswith("replace-"):
            raise ValueError("A non-development JWT secret is required in production")
        if self.app_env in {"staging", "production"}:
            if self.voice_interview_provider == "openai_live" and self.openai_api_key is None:
                raise ValueError("OPENAI_API_KEY is required for the selected voice provider")
            if self.voice_interview_provider == "elevenlabs" and (
                self.elevenlabs_api_key is None or self.elevenlabs_agent_id is None
            ):
                raise ValueError(
                    "ELEVENLABS_API_KEY and ELEVENLABS_AGENT_ID are required for the selected "
                    "voice provider"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide immutable settings instance."""

    return Settings()
