"""Password hashing, username normalization, and opaque session token utilities."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

PBKDF2_ITERATIONS = 200_000
SESSION_TTL_DAYS = 30


def validate_and_normalize_username(raw_username: str) -> tuple[str, str]:
    """Validate username (2..64 chars, no whitespace) and return (clean_username, username_key)."""
    clean = raw_username.strip()
    if len(clean) < 2 or len(clean) > 64:
        raise ValueError("ユーザーIDは2文字以上64文字以下で入力してください。")
    if any(ch.isspace() or ord(ch) < 32 for ch in clean):
        raise ValueError("ユーザーIDに空白や制御文字は使用できません。")
    return clean, clean.lower()


def validate_password(raw_password: str) -> None:
    """Validate password minimum length."""
    if len(raw_password) < 4:
        raise ValueError("パスワードは4文字以上で入力してください。")
    if len(raw_password) > 256:
        raise ValueError("パスワードが長すぎます。")


def hash_password(password: str) -> str:
    """Hash a password with PBKDF2-HMAC-SHA256 and a 16-byte random salt."""
    validate_password(password)
    salt_hex = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt_hex}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2-HMAC-SHA256 hash in constant time."""
    try:
        algo, iter_str, salt_hex, expected_hex = stored_hash.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        iterations = int(iter_str)
        dk = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            iterations,
        )
        return hmac.compare_digest(dk.hex(), expected_hex)
    except Exception:
        return False


def generate_session_token() -> tuple[str, str]:
    """Generate a 256-bit opaque session token and return (raw_token, sha256_hex_hash)."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def hash_session_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of an opaque session token."""
    return hashlib.sha256(raw_token.strip().encode("utf-8")).hexdigest()


def build_session_expiry_iso(days: int = SESSION_TTL_DAYS) -> str:
    """Return an ISO-8601 UTC timestamp `days` from now."""
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def is_iso_timestamp_expired(expires_at: str) -> bool:
    """Return True if an ISO-8601 timestamp is in the past or unparseable."""
    if not expires_at:
        return True
    try:
        normalized = expires_at.strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt <= datetime.now(timezone.utc)
    except Exception:
        return True
