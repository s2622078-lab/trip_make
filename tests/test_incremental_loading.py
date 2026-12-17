"""Tests verifying incremental loading: only mutated resources are refetched."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend import revisions
from backend.db import init_db
from backend.main import app
from frontend.api_client import ApiClient, ApiClientError


@pytest.fixture()
def tracked_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[ApiClient, TestClient, list[tuple[str, str]]]:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    revisions.reset()
    init_db()
    calls: list[tuple[str, str]] = []

    with TestClient(app) as tc:
        client = ApiClient(use_session_cache=False)

        def fake_request(self: ApiClient, method: str, path: str, **kwargs: Any) -> Any:
            kwargs.pop("timeout", None)
            calls.append((method, path))
            resp = tc.request(method, path, **kwargs)
            if resp.status_code >= 400:
                raise ApiClientError(f"APIエラー ({resp.status_code}): {resp.text}")
            if resp.status_code == 204 or not resp.content:
                return None
            if "application/json" in resp.headers.get("content-type", ""):
                return resp.json()
            return resp.content

        monkeypatch.setattr(ApiClient, "_request", fake_request)
        yield client, tc, calls


def test_only_mutated_resources_are_reloaded(
    tracked_client: tuple[ApiClient, TestClient, list[tuple[str, str]]],
) -> None:
    client, _tc, calls = tracked_client

    trip = client.create_trip(
        {
            "title": "軽量化テスト旅",
            "origin": "東京",
            "destination": "京都",
            "start_window": "2026-10-01",
            "end_window": "2026-10-05",
            "nights": 2,
            "budget": 50000,
        }
    )
    tid = trip["id"]

    # Prime caches for all resources
    client.list_trips()
    client.list_prefectures()
    client.list_bookings(tid)
    client.list_wish_items(tid)
    client.list_photos(tid)
    client.list_members(tid)
    client.list_comments(tid)
    client.get_summary(tid)
    client.sync_revisions()
    calls.clear()

    # 1. Re-reading unchanged resources performs ZERO backend requests
    client.list_trips()
    client.list_prefectures()
    client.list_bookings(tid)
    client.list_wish_items(tid)
    client.list_photos(tid)
    client.list_members(tid)
    client.list_comments(tid)
    client.get_summary(tid)
    assert calls == []

    # 2. Adding a booking reloads ONLY bookings and summary (not wish_items, photos, members, comments, trips)
    client.create_booking(
        tid,
        {
            "type": "宿",
            "title": "京都ホテル",
            "cost": 12000,
            "booking_url": "",
            "memo": "",
            "date": "2026-10-02",
            "day_number": 1,
        },
    )
    calls.clear()

    bookings = client.list_bookings(tid)
    summary = client.get_summary(tid)
    client.list_wish_items(tid)
    client.list_photos(tid)
    client.list_members(tid)
    client.list_comments(tid)
    client.list_trips()
    client.list_prefectures()

    assert len(bookings) == 1
    assert summary["bookings_total"] == 12000
    assert calls == [
        ("GET", f"/api/trips/{tid}/bookings"),
        ("GET", f"/api/trips/{tid}/summary"),
    ]

    # 3. Adding a comment reloads ONLY comments
    client.add_comment(tid, "自分", "集合は9時！")
    calls.clear()

    comments = client.list_comments(tid)
    client.list_bookings(tid)
    client.list_wish_items(tid)
    client.list_photos(tid)
    client.list_members(tid)
    client.get_summary(tid)
    assert len(comments) == 1
    assert calls == [("GET", f"/api/trips/{tid}/comments")]


def test_sync_revisions_evicts_only_externally_updated_resource(
    tracked_client: tuple[ApiClient, TestClient, list[tuple[str, str]]],
) -> None:
    client, tc, calls = tracked_client

    trip = client.create_trip(
        {
            "title": "外部更新テスト",
            "origin": "東京",
            "destination": "札幌",
            "start_window": "2026-11-01",
            "end_window": "2026-11-04",
            "nights": 2,
            "budget": 60000,
        }
    )
    tid = trip["id"]

    # Prime caches and record initial revision snapshot
    assert client.list_photos(tid) == []
    assert client.list_bookings(tid) == []
    assert client.list_wish_items(tid) == []
    client.sync_revisions()
    calls.clear()

    # Simulate an external writer uploading a photo directly to FastAPI
    buf = BytesIO()
    Image.new("RGB", (32, 32), color=(10, 120, 200)).save(buf, format="JPEG")
    resp = tc.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("ext.jpg", buf.getvalue(), "image/jpeg")},
    )
    assert resp.status_code == 201

    # Sync revisions -> ONLY photos:{tid} (and visited_regions) is evicted; bookings & wish_items stay cached
    changed = client.sync_revisions()
    assert f"photos:{tid}" in changed
    calls.clear()

    photos = client.list_photos(tid)
    client.list_bookings(tid)
    client.list_wish_items(tid)
    assert len(photos) == 1
    assert calls == [("GET", f"/api/trips/{tid}/photos")]
