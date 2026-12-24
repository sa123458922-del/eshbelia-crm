"""Application settings, loaded from environment variables (and .env in local runs)."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, computed_field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_WEAK_SECRETS = {
    "",
    "change-me",
    "change-me-to-a-long-random-string",
    "change-me-to-another-long-random-string",
    "dev-only-insecure-secret-key-change-me",
    "dev-only-insecure-field-key-change-me",
    "secret",
}


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Local runs from backend/ pick up the repo-root .env; containers get env from compose.
        env_file=("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # General
    app_env: Environment = Environment.DEVELOPMENT
    app_name: str = "Eshbelia CRM"
    app_version: str = "0.1.0"
    app_timezone: str = "Africa/Cairo"
    app_default_locale: Literal["ar", "en"] = "ar"
    app_currency: str = "EGP"
    log_level: str = "INFO"
    log_json: bool = True
    api_reload: bool = False

    # Security
    # Development default only: production refuses to start with it (see below).
    secret_key: SecretStr = SecretStr("dev-only-insecure-secret-key-change-me")
    # Encrypts personal identifiers at rest (national IDs). Kept apart from SECRET_KEY so
    # rotating that one never makes stored data unreadable. Development default only.
    field_encryption_key: SecretStr = SecretStr("dev-only-insecure-field-key-change-me")
    access_token_ttl_minutes: int = Field(default=15, ge=1, le=240)
    refresh_token_ttl_days: int = Field(default=14, ge=1, le=90)
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000"]
    )

    # PostgreSQL
    postgres_db: str = "eshbelia"
    postgres_user: str = "eshbelia"
    postgres_password: SecretStr = SecretStr("eshbelia-dev-password")
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    database_url_override: str | None = Field(default=None, alias="DATABASE_URL")
    db_pool_size: int = 10
    db_max_overflow: int = 10

    # Redis / Celery
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # Email
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_user: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = "Eshbelia CRM <no-reply@eshbelia.local>"
    smtp_starttls: bool = False
    smtp_timeout_seconds: float = 10.0
    # Where links in emails point (the web app), without a trailing slash.
    web_base_url: str = "http://localhost:3000"

    # Files
    storage_dir: str = "./storage"
    max_upload_mb: int = 20

    # Health checks
    health_check_timeout_seconds: float = 2.0

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @model_validator(mode="after")
    def _reject_weak_secret_in_production(self) -> Settings:
        if self.app_env is Environment.PRODUCTION:
            secret = self.secret_key.get_secret_value()
            if secret in _WEAK_SECRETS or len(secret) < 32:
                msg = "SECRET_KEY must be set to a random value of at least 32 characters"
                raise ValueError(msg)
            field_key = self.field_encryption_key.get_secret_value()
            if field_key in _WEAK_SECRETS or len(field_key) < 32:
                msg = "FIELD_ENCRYPTION_KEY must be set to a random value of at least 32 characters"
                raise ValueError(msg)
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def database_url(self) -> str:
        """SQLAlchemy URL using the psycopg 3 driver (async and sync capable)."""
        if self.database_url_override:
            return self.database_url_override
        user = quote_plus(self.postgres_user)
        password = quote_plus(self.postgres_password.get_secret_value())
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )

    @property
    def is_production(self) -> bool:
        return self.app_env is Environment.PRODUCTION


@lru_cache
def get_settings() -> Settings:
    return Settings()
