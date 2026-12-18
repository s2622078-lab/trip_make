"""Tests for Share ID multi-user collaboration, SupabaseRepository, SQLite->Supabase sync, and Streamlit Cloud mode."""

from __future__ import annotations

import json
import re
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from streamlit.testing.v1 import AppTest

from backend.config import SupabaseSettings
from backend.db import init_db
from backend.main import app
from backend.repository import SqliteRepository, SupabaseRepository
from backend.services.supabase_sync import sync_sqlite_to_supabase
from frontend.api_client import ApiClient, extract_share_id_from_input

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


class FakeSupabaseBackend:
    """In-memory PostgREST + Supabase Storage emulator for deterministic httpx.MockTransport testing."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {
            "trips": [],
            "date_candidates": [],
            "wish_items": [],
            "bookings": [],
            "photos": [],
            "collages": [],
            "visited_regions": [],
            "trip_members": [],
            "trip_comments": [],
            "app_users": [],
            "app_sessions": [],
            "user_trips": [],
        }
        self.counters: dict[str, int] = {k: 1 for k in self.tables}
        self.storage: dict[str, bytes] = {}

    def _matches(self, row: dict[str, Any], params: dict[str, list[str]]) -> bool:
        for col, exprs in params.items():
            if col in ("order", "limit", "on_conflict", "select"):
                continue
            expr = exprs[0]
            val = row.get(col)
            if expr.startswith("eq."):
                target = expr[3:]
                if val is None or str(val) != target:
                    return False
            elif expr == "is.null":
                if val is not None:
                    return False
            elif expr.startswith("in.(") and expr.endswith(")"):
                inner = expr[4:-1]
                items = [
                    tok.strip().strip('"')
                    for tok in inner.split(",")
                    if tok.strip()
                ]
                if val is None or str(val) not in items:
                    return False
        return True

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = parse_qs(request.url.query.decode("utf-8"))

        # Storage endpoints
        storage_match = re.match(r"^/storage/v1/object/(?:public/)?([^/]+)/(.+)$", path)
        if storage_match:
            bucket, obj_path = storage_match.group(1), storage_match.group(2)
            key = f"{bucket}/{obj_path}"
            if request.method == "POST":
                self.storage[key] = request.content
                return httpx.Response(200, json={"Key": key})
            if request.method == "GET":
                if key not in self.storage:
                    return httpx.Response(404, json={"error": "not_found"})
                return httpx.Response(200, content=self.storage[key])
            if request.method == "DELETE":
                self.storage.pop(key, None)
                return httpx.Response(200, json={"message": "deleted"})

        # PostgREST endpoints
        rest_match = re.match(r"^/rest/v1/([a-z_]+)$", path)
        if not rest_match:
            return httpx.Response(404, json={"error": f"unknown path {path}"})

        table = rest_match.group(1)
        rows = self.tables[table]

        if request.method == "GET":
            matched = [dict(r) for r in rows if self._matches(r, params)]
            if "order" in params:
                if "id.desc" in params["order"][0]:
                    matched.sort(key=lambda r: -int(r["id"]))
                elif "id.asc" in params["order"][0]:
                    matched.sort(key=lambda r: int(r["id"]))
            if "limit" in params:
                matched = matched[: int(params["limit"][0])]
            return httpx.Response(200, json=matched)

        if request.method == "POST":
            body = json.loads(request.content.decode("utf-8"))
            on_conflict = params.get("on_conflict", [None])[0]
            if on_conflict:
                keys = [k.strip() for k in on_conflict.split(",")]
                for existing in rows:
                    if all(existing.get(k) == body.get(k) for k in keys):
                        existing.update(body)
                        return httpx.Response(200, json=[dict(existing)])

            new_row = dict(body)
            new_row["id"] = self.counters[table]
            self.counters[table] += 1
            ts_col = "joined_at" if table == "trip_members" else "created_at"
            new_row.setdefault(ts_col, "2026-12-15T13:00:00+00:00")
            rows.append(new_row)
            return httpx.Response(201, json=[dict(new_row)])

        if request.method == "PATCH":
            body = json.loads(request.content.decode("utf-8"))
            updated: list[dict[str, Any]] = []
            for r in rows:
                if self._matches(r, params):
                    r.update(body)
                    updated.append(dict(r))
            return httpx.Response(200, json=updated)

        if request.method == "DELETE":
            if table == "trips":
                deleted_ids = {r["id"] for r in rows if self._matches(r, params)}
                for child_tbl in (
                    "date_candidates",
                    "wish_items",
                    "bookings",
                    "photos",
                    "collages",
                    "trip_members",
                    "trip_comments",
                ):
                    self.tables[child_tbl] = [
                        c
                        for c in self.tables[child_tbl]
                        if c.get("trip_id") not in deleted_ids
                    ]
                for vr in self.tables["visited_regions"]:
                    if vr.get("trip_id") in deleted_ids:
                        vr["trip_id"] = None
            self.tables[table] = [r for r in rows if not self._matches(r, params)]
            return httpx.Response(204)

        return httpx.Response(405)


def test_extract_share_id_from_input_variants() -> None:
    assert extract_share_id_from_input("  k9Qx2mP4vL ") == "k9Qx2mP4vL"
    assert (
        extract_share_id_from_input("https://app.streamlit.app/?share=k9Qx2mP4vL&page=plan")
        == "k9Qx2mP4vL"
    )
    assert extract_share_id_from_input("?share=Ab3Cd4Ef5G") == "Ab3Cd4Ef5G"
    assert (
        extract_share_id_from_input("https://app.streamlit.app/?trip=Xy7Zw8Qr9T")
        == "Xy7Zw8Qr9T"
    )


def test_share_id_filtering_and_lookup_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    init_db()

    with TestClient(app) as tc:
        t1 = tc.post(
            "/api/trips",
            json={
                "title": "グループAの沖縄旅行",
                "origin": "東京",
                "destination": "沖縄",
                "start_window": "2026-10-01",
                "end_window": "2026-10-06",
                "nights": 2,
                "budget": 50000,
            },
        ).json()
        t2 = tc.post(
            "/api/trips",
            json={
                "title": "グループBの北海道旅行",
                "origin": "大阪",
                "destination": "札幌",
                "start_window": "2026-11-01",
                "end_window": "2026-11-06",
                "nights": 2,
                "budget": 60000,
            },
        ).json()

        assert len(t1["share_id"]) == 8
        assert len(t2["share_id"]) == 8
        assert t1["share_code"] == t1["share_id"]
        assert t2["share_code"] == t2["share_id"]
        assert t1["share_id"] != t2["share_id"]

        # Empty share_ids filter hides all trips
        assert tc.get("/api/trips", params={"share_ids": ""}).json() == []

        # Passing only t1's share_id returns exclusively t1
        only_t1 = tc.get("/api/trips", params={"share_ids": t1["share_id"]}).json()
        assert [t["id"] for t in only_t1] == [t1["id"]]

        # Lookup by share_id works and returns 404 for unknown codes
        found_t2 = tc.get(f"/api/trips/by-share/{t2['share_id']}").json()
        assert found_t2["id"] == t2["id"]
        assert tc.get("/api/trips/by-share/nonexistent999").status_code == 404

        # Visited regions filtered by allowed trip_ids isolates map data per group
        tc.post("/api/visited-regions", json={"region_code": "JP-47", "trip_id": t1["id"]})
        tc.post("/api/visited-regions", json={"region_code": "JP-01", "trip_id": t2["id"]})

        assert tc.get("/api/visited-regions", params={"trip_ids": ""}).json() == []
        reg_t1 = tc.get(
            "/api/visited-regions", params={"trip_ids": str(t1["id"])}
        ).json()
        assert [r["region_code"] for r in reg_t1] == ["JP-47"]


def test_supabase_repository_crud_and_idempotent_sqlite_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    sqlite_repo = SqliteRepository()

    # Populate local SQLite with a trip, date candidate, wish item, booking, photo, and region
    local_trip = sqlite_repo.create_trip(
        {
            "title": "ローカル京都旅",
            "origin": "東京",
            "destination": "京都",
            "start_window": "2026-10-01",
            "end_window": "2026-10-05",
            "nights": 2,
            "budget": 45000,
            "status": "計画中",
        }
    )
    lt_id = local_trip["id"]
    sqlite_repo.upsert_date_candidate(
        lt_id,
        {
            "start_date": "2026-10-02",
            "end_date": "2026-10-04",
            "transport_cost": 14000,
            "lodging_cost": 12000,
            "memo": "新幹線ぷらっとこだま",
        },
    )
    sqlite_repo.create_wish_item(
        lt_id,
        {
            "category": "場所",
            "name": "伏見稲荷大社",
            "area": "京都",
            "budget_tier": "無料",
            "url": "",
            "estimated_cost": 0,
            "assigned_day": 1,
            "memo": "",
        },
    )
    sqlite_repo.create_booking(
        lt_id,
        {
            "type": "宿",
            "title": "京都ゲストハウス",
            "cost": 12000,
            "booking_url": "https://example.com",
            "memo": "",
            "date": "2026-10-02",
            "day_number": 1,
        },
    )
    img_buf = BytesIO()
    Image.new("RGB", (80, 80), color=(20, 160, 120)).save(img_buf, format="JPEG")
    sqlite_repo.save_photo(
        trip_id=lt_id,
        day_number=1,
        orig_name="fushimi.jpg",
        ext=".jpg",
        content_type="image/jpeg",
        raw_bytes=img_buf.getvalue(),
        exif={"latitude": 34.9671, "longitude": 135.7727, "taken_at": "2026-10-02 09:00:00"},
        detected_code="JP-26",
    )
    sqlite_repo.add_visited_region("JP-26", "京都府", lt_id, source="exif")

    # Sync to simulated Supabase
    fake_sb = FakeSupabaseBackend()
    settings = SupabaseSettings(
        url="https://example.supabase.co",
        key="test-key",
        storage_bucket="trip-photos",
        app_public_url="https://yurutabi.streamlit.app",
    )
    sb_repo = SupabaseRepository(
        settings=settings, transport=httpx.MockTransport(fake_sb.handler)
    )

    first_sync = sync_sqlite_to_supabase(sqlite_repo, sb_repo)
    assert first_sync["synced_trips"] == 1
    assert first_sync["synced_candidates"] == 1
    assert first_sync["synced_wish_items"] == 1
    assert first_sync["synced_bookings"] == 1
    assert first_sync["synced_photos"] == 1
    assert first_sync["synced_regions"] == 1
    assert first_sync["share_ids"] == [local_trip["share_id"]]

    # Running sync a second time is idempotent (no duplicate wishes/bookings/photos/trips)
    second_sync = sync_sqlite_to_supabase(sqlite_repo, sb_repo)
    assert len(sb_repo.list_trips()) == 1
    remote_trip = sb_repo.get_trip_by_share_id(local_trip["share_id"])
    assert remote_trip is not None
    assert second_sync["synced_wish_items"] == 0
    assert second_sync["synced_bookings"] == 0
    assert second_sync["synced_photos"] == 0
    assert len(sb_repo.list_wish_items(remote_trip["id"])) == 1
    assert len(sb_repo.list_bookings(remote_trip["id"])) == 1
    remote_photos = sb_repo.list_photos(remote_trip["id"])
    assert len(remote_photos) == 1
    assert sb_repo.read_photo_bytes(remote_photos[0]["file_path"]) == img_buf.getvalue()

    # Header photo selection and cleanup also work on SupabaseRepository
    rp_id = remote_photos[0]["id"]
    with_hdr = sb_repo.update_trip(
        remote_trip["id"], {**remote_trip, "header_photo_id": rp_id}
    )
    assert with_hdr["header_photo_id"] == rp_id
    assert with_hdr["header_image_url"] is not None
    sb_repo.delete_photo(rp_id)
    after_hdr_del = sb_repo.get_trip(remote_trip["id"])
    assert after_hdr_del is not None
    assert after_hdr_del["header_photo_id"] is None
    assert after_hdr_del["header_image_url"] is None

    # Saved collages work on SupabaseRepository too
    saved_col = sb_repo.save_collage(
        trip_id=remote_trip["id"],
        title="京都まとめ",
        subtitle="2026.10",
        template="polaroid",
        theme="cream",
        raw_bytes=img_buf.getvalue(),
    )
    assert len(sb_repo.list_collages(remote_trip["id"])) == 1
    assert sb_repo.read_photo_bytes(saved_col["file_path"]) == img_buf.getvalue()
    sb_repo.delete_collage(saved_col["id"])
    assert sb_repo.list_collages(remote_trip["id"]) == []


def test_inprocess_cloud_mode_multiuser_share_id_collaboration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify two independent browser sessions on Streamlit Cloud share only unlocked trips."""
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    # Unset API_BASE_URL so ApiClient runs in-process ASGI mode just like Streamlit Community Cloud
    monkeypatch.delenv("API_BASE_URL", raising=False)

    fake_sb = FakeSupabaseBackend()
    settings = SupabaseSettings(
        url="https://example.supabase.co",
        key="test-key",
        storage_bucket="trip-photos",
        app_public_url="https://yurutabi.streamlit.app",
    )
    sb_repo = SupabaseRepository(
        settings=settings, transport=httpx.MockTransport(fake_sb.handler)
    )
    monkeypatch.setenv("SUPABASE_URL", settings.url)
    monkeypatch.setenv("SUPABASE_KEY", settings.key)
    monkeypatch.setattr("backend.routers.trips.get_repository", lambda: sb_repo)
    monkeypatch.setattr("backend.routers.wish_items.get_repository", lambda: sb_repo)
    monkeypatch.setattr("backend.routers.bookings.get_repository", lambda: sb_repo)
    monkeypatch.setattr("backend.routers.photos.get_repository", lambda: sb_repo)
    monkeypatch.setattr("backend.routers.regions.get_repository", lambda: sb_repo)
    monkeypatch.setattr("backend.routers.collaboration.get_repository", lambda: sb_repo)
    monkeypatch.setattr("backend.main.get_repository", lambda: sb_repo)

    # Confirm ApiClient uses in-process ASGI mode without needing uvicorn
    direct_client = ApiClient()
    assert direct_client.use_inprocess is True
    assert direct_client.health() is True
    assert direct_client.storage_info()["storage_mode"] == "supabase"

    # User A creates two trips in Supabase: shared_trip and private_trip
    shared_trip = direct_client.create_trip(
        {
            "title": "みんなで金沢旅行",
            "origin": "東京",
            "destination": "金沢",
            "start_window": "2026-10-10",
            "end_window": "2026-10-15",
            "nights": 2,
            "budget": 50000,
        }
    )
    private_trip = direct_client.create_trip(
        {
            "title": "秘密の別グループ旅行",
            "origin": "東京",
            "destination": "福岡",
            "start_window": "2026-11-10",
            "end_window": "2026-11-15",
            "nights": 2,
            "budget": 55000,
        }
    )

    # User B opens the Streamlit Cloud app fresh -> sees ZERO trips (private_trip & shared_trip hidden)
    user_b = AppTest.from_file(APP_PATH, default_timeout=15)
    user_b.run()
    assert not user_b.exception
    assert "selected_trip_id" not in user_b.session_state
    sidebar_labels_initial = [b.label for b in user_b.sidebar.button]
    assert not any("金沢" in lbl or "福岡" in lbl for lbl in sidebar_labels_initial)

    # User B enters shared_trip's Share Code in sidebar "参加コードで参加" and joins as "はなこ"
    user_b.sidebar.text_input(key="sidebar_join_code").input(shared_trip["share_code"])
    user_b.sidebar.text_input(key="sidebar_join_name").input("はなこ")
    [b for b in user_b.sidebar.button if b.label == "計画に参加する"][0].click().run()
    assert not user_b.exception
    assert user_b.session_state["selected_trip_id"] == shared_trip["id"]

    # User B sees ONLY shared_trip ("金沢") in sidebar, NOT private_trip ("福岡")
    sidebar_labels_after = [b.label for b in user_b.sidebar.button]
    assert any("金沢" in lbl for lbl in sidebar_labels_after)
    assert not any("福岡" in lbl for lbl in sidebar_labels_after)

    # Verify User B was added to shared_trip's members in Supabase
    members = direct_client.list_members(shared_trip["id"])
    assert {m["name"] for m in members} == {"自分", "はなこ"}

    # User B edits the shared trip (adds a Wish item on the Wish page)
    user_b.button(key="back_home_btn_plan").click().run()
    assert not user_b.exception
    user_b.button(key="home_go_wishlist_btn").click().run()
    assert not user_b.exception
    tid_s = shared_trip["id"]
    user_b.text_area(key=f"wish_share_input_{tid_s}").input("近江町市場海鮮丼")
    user_b.button(key=f"quick_parse_wish_btn_{tid_s}").click().run()
    assert not user_b.exception
    user_b.button(key=f"confirm_save_wish_btn_{tid_s}").click().run()
    assert not user_b.exception

    # Verify User B's edit is persisted in Supabase for all collaborators
    synced_wishes = direct_client.list_wish_items(shared_trip["id"])
    assert len(synced_wishes) == 1
    assert "近江町市場" in synced_wishes[0]["name"]
    assert direct_client.list_wish_items(private_trip["id"]) == []
