"""User registration, login, session verification, logout, and account trip claiming."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status

from backend.repository import get_repository
from backend.schemas import (
    AuthClaimTripsRequest,
    AuthDeleteAccountRequest,
    AuthLoginRequest,
    AuthMeResponse,
    AuthRegisterRequest,
    AuthSessionResponse,
    AuthUserResponse,
)
from backend.services.auth_utils import (
    build_session_expiry_iso,
    generate_session_token,
    hash_password,
    hash_session_token,
    validate_and_normalize_username,
    validate_password,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def get_optional_current_user(
    authorization: Optional[str] = Header(default=None),
) -> Optional[dict[str, Any]]:
    token = extract_bearer_token(authorization)
    if not token:
        return None
    repo = get_repository()
    return repo.get_user_by_session_token_hash(hash_session_token(token))


def get_required_current_user(
    current_user: Optional[dict[str, Any]] = Depends(get_optional_current_user),
) -> dict[str, Any]:
    if not current_user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="ログインセッションが無効または期限切れです。再度ログインしてください。",
        )
    return current_user


def _to_user_response(user: dict[str, Any]) -> AuthUserResponse:
    return AuthUserResponse(
        id=user["id"],
        username=user["username"],
        display_name=user["display_name"],
        created_at=str(user.get("created_at") or ""),
    )


@router.post(
    "/register",
    response_model=AuthSessionResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_user(payload: AuthRegisterRequest):
    try:
        clean_username, username_key = validate_and_normalize_username(payload.username)
        validate_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    display_name = payload.display_name.strip() or clean_username
    repo = get_repository()
    if repo.get_user_by_username_key(username_key) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="このユーザーIDは既に使われています。別のユーザーIDを指定してください。",
        )

    pw_hash = hash_password(payload.password)
    user = repo.create_user(
        username=clean_username,
        username_key=username_key,
        display_name=display_name,
        password_hash=pw_hash,
    )
    saved_codes = repo.add_user_share_codes(user["id"], payload.claim_share_codes)

    raw_token, token_hash = generate_session_token()
    repo.create_session(user["id"], token_hash, build_session_expiry_iso())

    return AuthSessionResponse(
        token=raw_token,
        user=_to_user_response(user),
        share_codes=saved_codes,
    )


@router.post("/login", response_model=AuthSessionResponse)
def login_user(payload: AuthLoginRequest):
    clean = payload.username.strip()
    if not clean or not payload.password:
        raise HTTPException(
            status_code=422,
            detail="ユーザーIDとパスワードを入力してください。",
        )

    repo = get_repository()
    user = repo.get_user_by_username_key(clean.lower())
    if not user or not verify_password(payload.password, user.get("password_hash", "")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="ユーザーIDまたはパスワードが正しくありません。",
        )

    saved_codes = repo.add_user_share_codes(user["id"], payload.claim_share_codes)
    raw_token, token_hash = generate_session_token()
    repo.create_session(user["id"], token_hash, build_session_expiry_iso())

    return AuthSessionResponse(
        token=raw_token,
        user=_to_user_response(user),
        share_codes=saved_codes,
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout_user(authorization: Optional[str] = Header(default=None)):
    token = extract_bearer_token(authorization)
    if token:
        repo = get_repository()
        repo.delete_session(hash_session_token(token))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=AuthMeResponse)
def get_current_user_info(
    current_user: dict[str, Any] = Depends(get_required_current_user),
):
    repo = get_repository()
    saved_codes = repo.list_user_share_codes(current_user["id"])
    return AuthMeResponse(
        user=_to_user_response(current_user),
        share_codes=saved_codes,
    )


@router.post("/trips/claim", response_model=AuthMeResponse)
def claim_user_trips(
    payload: AuthClaimTripsRequest,
    current_user: dict[str, Any] = Depends(get_required_current_user),
):
    repo = get_repository()
    saved_codes = repo.add_user_share_codes(current_user["id"], payload.share_codes)
    return AuthMeResponse(
        user=_to_user_response(current_user),
        share_codes=saved_codes,
    )


@router.post("/delete-account", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: AuthDeleteAccountRequest,
    authorization: Optional[str] = Header(default=None),
    current_user: dict[str, Any] = Depends(get_required_current_user),
):
    repo = get_repository()
    full_user = repo.get_user_by_id(current_user["id"])
    if not full_user or not verify_password(
        payload.password, full_user.get("password_hash", "")
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="パスワードが正しくありません。",
        )
    token = extract_bearer_token(authorization)
    token_hash = hash_session_token(token) if token else None
    repo.delete_user(current_user["id"], token_hash=token_hash)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
