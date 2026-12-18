"""Global pytest fixtures ensuring tests never accidentally touch live .env Supabase credentials."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_supabase_env(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        from streamlit.runtime.secrets import Secrets, secrets_singleton

        monkeypatch.setattr(Secrets, "_parse", lambda self: {})
        monkeypatch.setattr(Secrets, "load_if_toml_exists", lambda self: False)
        monkeypatch.setattr(secrets_singleton, "_secrets", {})
    except Exception:
        pass

    for var in (
        "SUPABASE_URL",
        "SUPABASE_KEY",
        "SUPABASE_ANON_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "APP_PUBLIC_URL",
    ):
        monkeypatch.delenv(var, raising=False)
