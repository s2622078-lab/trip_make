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

SHARE_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_share_code(length: int = 8) -> str:
    """Generate an uppercase alphanumeric invite/share code without ambiguous characters."""
    return "".join(secrets.choice(SHARE_CODE_ALPHABET) for _ in range(length))


def generate_share_id(length: int = 8) -> str:
    """Alias for generate_share_code so share_code and share_id use a unified format."""
    return generate_share_code(length=length)


def _read_setting(key: str, default: str = "") -> str:
    """Read setting from environment variables first, falling back to Streamlit secrets."""
    env_val = os.environ.get(key)
    if env_val is not None and env_val.strip():
        return env_val.strip()

    if "pytest" not in sys.modules and "PYTEST_CURRENT_TEST" not in os.environ:
        try:
            if "streamlit" in sys.modules:
                import streamlit as st

                val = st.secrets.get(key, "")
                if val is not None and str(val).strip():
                    return str(val).strip()
                for sec_val in st.secrets.values():
                    if isinstance(sec_val, dict) or hasattr(sec_val, "get"):
                        nested = sec_val.get(key, "")
                        if nested is not None and str(nested).strip():
                            return str(nested).strip()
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
    raw_url = _read_setting("SUPABASE_URL").strip().strip('"').strip("'").rstrip("/")
    if raw_url and not raw_url.startswith(("http://", "https://")):
        raw_url = f"https://{raw_url}"
    url = raw_url
    key = (
        _read_setting("SUPABASE_KEY")
        or _read_setting("SUPABASE_SERVICE_ROLE_KEY")
        or _read_setting("SUPABASE_ANON_KEY")
    ).strip().strip('"').strip("'")
    bucket = _read_setting("SUPABASE_STORAGE_BUCKET", "trip-photos")
    public_url = _read_setting("APP_PUBLIC_URL").rstrip("/")
    return SupabaseSettings(
        url=url,
        key=key,
        storage_bucket=bucket,
        app_public_url=public_url,
    )


def get_serpapi_key() -> str:
    """Return SerpApi API key from environment variables or Streamlit secrets."""
    return _read_setting("SERPAPI_KEY").strip().strip('"').strip("'")


def get_mapbox_key() -> str:
    """Return Mapbox API token from environment variables or Streamlit secrets."""
    raw = (
        _read_setting("MAPBOX_API_KEY")
        or _read_setting("MAPBOX_TOKEN")
        or _read_setting("MAPBOX_ACCESS_TOKEN")
    )
    return raw.strip().strip('"').strip("'")


def get_google_maps_key() -> str:
    """Return Google Maps API key from environment variables or Streamlit secrets."""
    return _read_setting("GOOGLE_MAPS_API_KEY").strip().strip('"').strip("'")
