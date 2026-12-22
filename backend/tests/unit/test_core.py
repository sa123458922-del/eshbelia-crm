from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.core.clock import cairo_today, to_cairo
from app.core.config import Environment, Settings


class TestSettings:
    def test_builds_psycopg_url_from_parts(self) -> None:
        s = Settings(
            postgres_user="u",
            postgres_password="p@ss",
            postgres_host="db",
            postgres_port=5433,
            postgres_db="crm",
            DATABASE_URL=None,
        )
        assert s.database_url == "postgresql+psycopg://u:p%40ss@db:5433/crm"

    def test_explicit_database_url_wins(self) -> None:
        s = Settings(DATABASE_URL="postgresql+psycopg://x:y@h/d")
        assert s.database_url == "postgresql+psycopg://x:y@h/d"

    def test_cors_origins_comma_separated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CORS_ORIGINS", "http://a.test, https://b.test")
        assert Settings().cors_origins == ["http://a.test", "https://b.test"]

    @pytest.mark.parametrize("secret", ["change-me", "short-but-not-default"])
    def test_production_rejects_weak_secret(self, secret: str) -> None:
        with pytest.raises(ValidationError, match="SECRET_KEY"):
            Settings(app_env=Environment.PRODUCTION, secret_key=secret)

    def test_production_accepts_strong_secret(self) -> None:
        s = Settings(
            app_env=Environment.PRODUCTION,
            secret_key="k" * 48,
            field_encryption_key="f" * 48,
        )
        assert s.is_production

    def test_production_requires_field_encryption_key(self) -> None:
        with pytest.raises(ValidationError, match="FIELD_ENCRYPTION_KEY"):
            Settings(app_env=Environment.PRODUCTION, secret_key="k" * 48)


class TestClock:
    def test_cairo_business_date_rolls_over_before_utc(self) -> None:
        # 22:30 UTC on 22 Dec is 00:30 on 23 Dec in Cairo (UTC+2 in winter).
        now = datetime(2026, 12, 22, 22, 30, tzinfo=UTC)
        assert cairo_today(now).isoformat() == "2026-12-23"

    def test_summer_offset_is_utc_plus_3(self) -> None:
        # Egypt observes daylight saving time again since 2023.
        july = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
        assert to_cairo(july).utcoffset() is not None
        assert to_cairo(july).hour == 15

    def test_naive_datetime_rejected(self) -> None:
        with pytest.raises(ValueError, match="naive"):
            to_cairo(datetime(2026, 1, 1))  # noqa: DTZ001
