"""HTTP client wrapper for communicating with the local FastAPI backend."""

from __future__ import annotations

import os
from typing import Any

import httpx


class ApiClientError(RuntimeError):
    """Raised when the backend API returns an error or is unreachable."""


class ApiClient:
    """Thin wrapper over FastAPI endpoints."""

    def __init__(self, base_url: str | None = None, timeout: float = 15.0) -> None:
        self.base_url = (
            base_url or os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")
        ).rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            with httpx.Client(base_url=self.base_url, timeout=self.timeout) as client:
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

    # --- Trips ---
    def list_trips(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/trips")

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

    def list_visited_regions(self, trip_id: int | None = None) -> list[dict[str, Any]]:
        params = {"trip_id": trip_id} if trip_id is not None else None
        return self._request("GET", "/api/visited-regions", params=params)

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
        return self._request(
            "POST",
            "/api/trips/join",
            json={"share_code": share_code, "member_name": member_name, "role": role},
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
