"""Runtime configuration for local SQLite vs Supabase cloud storage."""

from __future__ import annotations

import os
import secrets
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if "pytest" not in sys.modules and "PYTEST_CURRENT_TEST" not in os.environ:
    load_dotenv(PROJECT_ROOT / ".env", override=False)

SHARE_ID_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def generate_share_id(length: int = 10) -> str:
    """Generate an unguessable, URL-safe, human-readable Share ID for a trip."""
    return "".join(secrets.choice(SHARE_ID_ALPHABET) for _ in range(length))


def _read_setting(key: str, default: str = "") -> str:
    """Read setting from environment variables first, falling back to Streamlit secrets."""
    env_val = os.environ.get(key)
    if env_val is not None and env_val.strip():
        return env_val.strip()

    # Only inspect st.secrets if streamlit is already loaded in a running Streamlit session
    try:
        import sys

        if "streamlit" in sys.modules:
            import streamlit as st
            from streamlit.runtime.scriptrunner import get_script_run_ctx

            if get_script_run_ctx() is not None:
                val = st.secrets.get(key, "")
                if val is not None and str(val).strip():
                    return str(val).strip()
    except Exception:
        pass

    return default


@dataclass(frozen=True)
class SupabaseSettings:
    url: str
    key: str
    storage_bucket: str
    app_public_url: str

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.key)


def get_supabase_settings() -> SupabaseSettings:
    url = _read_setting("SUPABASE_URL").rstrip("/")
    key = (
        _read_setting("SUPABASE_KEY")
        or _read_setting("SUPABASE_SERVICE_ROLE_KEY")
        or _read_setting("SUPABASE_ANON_KEY")
    )
    bucket = _read_setting("SUPABASE_STORAGE_BUCKET", "trip-photos")
    public_url = _read_setting("APP_PUBLIC_URL").rstrip("/")
    return SupabaseSettings(
        url=url,
        key=key,
        storage_bucket=bucket,
        app_public_url=public_url,
    )
