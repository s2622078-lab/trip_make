"""Global pytest fixtures ensuring tests never accidentally touch live .env Supabase credentials."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_supabase_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "SUPABASE_URL",
        "SUPABASE_KEY",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "APP_PUBLIC_URL",
    ):
        monkeypatch.delenv(var, raising=False)
