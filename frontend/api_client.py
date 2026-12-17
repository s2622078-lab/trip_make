"""Client wrapper supporting both HTTP FastAPI server and in-process ASGI mode for Streamlit Cloud."""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

_ASGI_INIT_DONE = False


def extract_share_id_from_input(raw: str) -> str:
    """Extract a trip share_code/share_id from either a pasted code or a full shared URL."""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    if (
        "://" in cleaned
        or cleaned.startswith("?")
        or "share=" in cleaned
        or "invite=" in cleaned
        or "trip=" in cleaned
    ):
        parsed = urlparse(
            cleaned if "://" in cleaned else f"http://placeholder/{cleaned.lstrip('/')}"
        )
        qs = parse_qs(parsed.query)
        if qs.get("invite"):
            return qs["invite"][0].strip()
        if qs.get("share"):
            return qs["share"][0].strip()
        if qs.get("trip") and not qs["trip"][0].strip().isdigit():
            return qs["trip"][0].strip()
    return cleaned


async def _dispatch_inprocess_asgi(
    method: str, path: str, timeout: float, **kwargs: Any
) -> httpx.Response:
    global _ASGI_INIT_DONE
    from backend.config import get_supabase_settings
    from backend.db import get_db_path, init_db
    from backend.main import app as backend_app

    if not _ASGI_INIT_DONE:
        settings = get_supabase_settings()
        if not settings.enabled or get_db_path().exists():
            init_db()
        _ASGI_INIT_DONE = True

    transport = httpx.ASGITransport(app=backend_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://inprocess", timeout=timeout
    ) as client:
        return await client.request(method, path, **kwargs)


def _run_inprocess_request(
    method: str, path: str, timeout: float, **kwargs: Any
) -> httpx.Response:
    try:
        asyncio.get_running_loop()
        has_loop = True
    except RuntimeError:
        has_loop = False

    if not has_loop:
        return asyncio.run(_dispatch_inprocess_asgi(method, path, timeout, **kwargs))

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(
            asyncio.run, _dispatch_inprocess_asgi(method, path, timeout, **kwargs)
        )
        return future.result()


class ApiClientError(RuntimeError):
    """Raised when the backend API returns an error or is unreachable."""


class ApiClient:
    """Thin wrapper over FastAPI endpoints (HTTP when API_BASE_URL is set, else in-process ASGI)."""

    def __init__(self, base_url: str | None = None, timeout: float = 15.0) -> None:
        raw_env_url = os.environ.get("API_BASE_URL", "").strip()
        explicit_url = (base_url or raw_env_url).rstrip("/")
        self.use_inprocess = not bool(explicit_url)
        self.base_url = explicit_url or "http://inprocess"
        self.timeout = timeout
        self.allowed_trip_ids: list[int] | None = None

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        req_timeout = kwargs.pop("timeout", self.timeout)
        try:
            if self.use_inprocess:
                resp = _run_inprocess_request(method, path, req_timeout, **kwargs)
            else:
                with httpx.Client(base_url=self.base_url, timeout=req_timeout) as client:
                    resp = client.request(method, path, **kwargs)
        except httpx.RequestError as exc:
            raise ApiClientError(
                f"バックエンドAPI ({self.base_url}) に接続できません。サーバーが起動しているか確認してください。"
            ) from exc

        if resp.status_code >= 400:
            detail = resp.text
            try:
                data = resp.json()
                detail = data.get("detail", detail)
            except Exception:
                pass
            raise ApiClientError(f"APIエラー ({resp.status_code}): {detail}")

        if resp.status_code == 204 or not resp.content:
            return None

        content_type = resp.headers.get("content-type", "")
        if "application/json" in content_type:
            return resp.json()
        return resp.content

    def health(self) -> bool:
        try:
            data = self._request("GET", "/api/health")
            return bool(data and data.get("status") == "ok")
        except ApiClientError:
            return False

    def storage_info(self) -> dict[str, Any]:
        try:
            data = self._request("GET", "/api/storage-info")
            if isinstance(data, dict):
                return data
        except ApiClientError:
            pass
        return {
            "storage_mode": "sqlite",
            "has_local_sqlite": False,
            "app_public_url": "",
        }

    def sync_sqlite_to_supabase(self) -> dict[str, Any]:
        return self._request("POST", "/api/sync/sqlite-to-supabase", timeout=60.0)

    # --- Trips ---
    def list_trips(self, share_ids: list[str] | None = None) -> list[dict[str, Any]]:
        if share_ids is not None:
            joined = ",".join(s.strip() for s in share_ids if s and s.strip())
            return self._request("GET", "/api/trips", params={"share_ids": joined})
        return self._request("GET", "/api/trips")

    def get_trip(self, trip_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/trips/{trip_id}")

    def get_trip_by_share_id(self, share_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/trips/by-share/{share_id.strip()}")

    def create_trip(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/trips", json=payload)

    def update_trip(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/api/trips/{trip_id}", json=payload)

    def delete_trip(self, trip_id: int) -> None:
        self._request("DELETE", f"/api/trips/{trip_id}")

    def get_date_patterns(self, trip_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/trips/{trip_id}/date-patterns")

    def upsert_date_candidate(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/api/trips/{trip_id}/date-candidates", json=payload)

    def get_summary(self, trip_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/trips/{trip_id}/summary")

    def get_recommendations(self, trip_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/trips/{trip_id}/recommendations")

    # --- Wish Items ---
    def list_wish_items(self, trip_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/trips/{trip_id}/wish-items")

    def create_wish_item(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/trips/{trip_id}/wish-items", json=payload)

    def update_wish_item(self, item_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/api/wish-items/{item_id}", json=payload)

    def delete_wish_item(self, item_id: int) -> None:
        self._request("DELETE", f"/api/wish-items/{item_id}")

    def parse_wish_url(self, text: str) -> dict[str, Any]:
        return self._request("POST", "/api/wish-items/parse-url", json={"text": text})

    # --- Bookings ---
    def list_bookings(self, trip_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/trips/{trip_id}/bookings")

    def create_booking(self, trip_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/api/trips/{trip_id}/bookings", json=payload)

    def update_booking(self, booking_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", f"/api/bookings/{booking_id}", json=payload)

    def delete_booking(self, booking_id: int) -> None:
        self._request("DELETE", f"/api/bookings/{booking_id}")

    def parse_booking(self, text: str) -> dict[str, Any]:
        return self._request("POST", "/api/bookings/parse", json={"text": text})

    # --- Photos & Collage ---
    def list_photos(self, trip_id: int, day_number: int | None = None) -> list[dict[str, Any]]:
        params = {"day_number": day_number} if day_number is not None else None
        return self._request("GET", f"/api/trips/{trip_id}/photos", params=params)

    def upload_photo(
        self,
        trip_id: int,
        filename: str,
        content: bytes,
        content_type: str,
        day_number: int | None = None,
    ) -> dict[str, Any]:
        data = {"day_number": str(day_number)} if day_number is not None else {}
        files = {"file": (filename, content, content_type)}
        return self._request(
            "POST", f"/api/trips/{trip_id}/photos", data=data, files=files
        )

    def delete_photo(self, photo_id: int) -> None:
        self._request("DELETE", f"/api/photos/{photo_id}")

    def fetch_photo_bytes(self, image_url: str) -> bytes:
        return self._request("GET", image_url)

    def create_collage(self, trip_id: int, payload: dict[str, Any]) -> bytes:
        return self._request("POST", f"/api/trips/{trip_id}/collage", json=payload, timeout=30.0)

    # --- Regions ---
    def list_prefectures(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/prefectures")

    def list_visited_regions(
        self,
        trip_id: int | None = None,
        trip_ids: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        if trip_id is not None:
            return self._request("GET", "/api/visited-regions", params={"trip_id": trip_id})
        effective_ids = trip_ids if trip_ids is not None else self.allowed_trip_ids
        if effective_ids is not None:
            joined = ",".join(str(i) for i in effective_ids)
            return self._request("GET", "/api/visited-regions", params={"trip_ids": joined})
        return self._request("GET", "/api/visited-regions")

    def add_visited_region(self, region_code: str, trip_id: int | None = None) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/visited-regions",
            json={"region_code": region_code, "trip_id": trip_id},
        )

    def delete_visited_region(self, region_id: int) -> None:
        self._request("DELETE", f"/api/visited-regions/{region_id}")

    # --- Collaboration & Sharing ---
    def get_trip_share(self, trip_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/trips/{trip_id}/share")

    def join_trip(
        self, share_code: str, member_name: str, role: str = "メンバー"
    ) -> dict[str, Any]:
        clean_code = extract_share_id_from_input(share_code)
        return self._request(
            "POST",
            "/api/trips/join",
            json={"share_code": clean_code, "member_name": member_name, "role": role},
        )

    def list_members(self, trip_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/trips/{trip_id}/members")

    def add_member(
        self, trip_id: int, name: str, role: str = "メンバー"
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/trips/{trip_id}/members",
            json={"name": name, "role": role},
        )

    def update_member(
        self, trip_id: int, member_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        return self._request(
            "PATCH", f"/api/trips/{trip_id}/members/{member_id}", json=payload
        )

    def update_member_plan(
        self, trip_id: int, member_id: int, payload: dict[str, Any]
    ) -> dict[str, Any]:
        res = self._request(
            "PATCH", f"/api/trips/{trip_id}/members/{member_id}/plan", json=payload
        )
        self.invalidate_tags(f"members:{trip_id}", f"share_info:{trip_id}")
        return res
    def delete_member(self, trip_id: int, member_id: int) -> None:
        self._request("DELETE", f"/api/trips/{trip_id}/members/{member_id}")

    def list_comments(self, trip_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/trips/{trip_id}/comments")

    def add_comment(
        self, trip_id: int, author_name: str, body: str
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/api/trips/{trip_id}/comments",
            json={"author_name": author_name, "body": body},
        )

    def delete_comment(self, trip_id: int, comment_id: int) -> None:
        self._request("DELETE", f"/api/trips/{trip_id}/comments/{comment_id}")
