"""Tests for user registration, login, session persistence, logout, and cross-device trip saving."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.config import SupabaseSettings
from backend.db import init_db
from backend.main import app
from backend.repository import SupabaseRepository
from tests.test_supabase_and_sharing import FakeSupabaseBackend

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


def test_auth_register_login_claim_and_logout_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    init_db()

    with TestClient(app) as tc:
        # 1. Guest creates a trip before registering, and another stranger creates a separate trip
        guest_trip = tc.post(
            "/api/trips",
            json={
                "title": "登録前に作った京都旅",
                "origin": "東京",
                "destination": "京都",
                "start_window": "2026-10-01",
                "end_window": "2026-10-05",
                "nights": 2,
                "budget": 45000,
            },
        ).json()
        stranger_trip = tc.post(
            "/api/trips",
            json={
                "title": "他人の沖縄旅",
                "origin": "大阪",
                "destination": "沖縄",
                "start_window": "2026-11-01",
                "end_window": "2026-11-05",
                "nights": 2,
                "budget": 80000,
            },
        ).json()

        # Validation errors: short password & duplicate username
        short_pw = tc.post(
            "/api/auth/register",
            json={"username": "taro", "password": "123"},
        )
        assert short_pw.status_code == 422

        # 2. Register account while claiming guest_trip
        reg = tc.post(
            "/api/auth/register",
            json={
                "username": "Taro_2026",
                "password": "secret-password",
                "display_name": "たろう",
                "claim_share_codes": [guest_trip["share_code"], "NONEXISTENT99"],
            },
        )
        assert reg.status_code == 201
        reg_data = reg.json()
        token = reg_data["token"]
        assert reg_data["user"]["username"] == "Taro_2026"
        assert reg_data["user"]["display_name"] == "たろう"
        assert reg_data["share_codes"] == [guest_trip["share_code"]]

        # Duplicate username (case-insensitive) returns 409
        dup = tc.post(
            "/api/auth/register",
            json={"username": "taro_2026", "password": "another-password"},
        )
        assert dup.status_code == 409

        # Wrong password returns 401
        bad_login = tc.post(
            "/api/auth/login",
            json={"username": "taro_2026", "password": "wrong-password"},
        )
        assert bad_login.status_code == 401

        auth_headers = {"Authorization": f"Bearer {token}"}

        # 3. Create a second trip while logged in -> auto-saved to account & organizer uses display_name
        authed_trip = tc.post(
            "/api/trips",
            headers=auth_headers,
            json={
                "title": "ログイン後の北海道旅",
                "origin": "東京",
                "destination": "札幌",
                "start_window": "2026-12-01",
                "end_window": "2026-12-06",
                "nights": 3,
                "budget": 75000,
            },
        ).json()
        members = tc.get(f"/api/trips/{authed_trip['id']}/members").json()
        assert [(m["name"], m["role"]) for m in members] == [("たろう", "幹事")]

        # 4. On a fresh device (empty share_ids=""), logged-in GET /api/trips returns BOTH saved trips
        #    and NEVER returns stranger_trip!
        my_trips = tc.get(
            "/api/trips", params={"share_ids": ""}, headers=auth_headers
        ).json()
        assert {t["id"] for t in my_trips} == {guest_trip["id"], authed_trip["id"]}
        assert stranger_trip["id"] not in {t["id"] for t in my_trips}

        # 5. Joining a friend's trip while logged in also links it to the user's account
        friend_trip = tc.post(
            "/api/trips",
            json={
                "title": "友人の金沢旅",
                "origin": "名古屋",
                "destination": "金沢",
                "start_window": "2026-10-20",
                "end_window": "2026-10-24",
                "nights": 2,
                "budget": 50000,
            },
        ).json()
        join_resp = tc.post(
            "/api/trips/join",
            headers=auth_headers,
            json={"share_code": friend_trip["share_code"], "member_name": "たろう"},
        )
        assert join_resp.status_code == 200

        me = tc.get("/api/auth/me", headers=auth_headers).json()
        assert set(me["share_codes"]) == {
            guest_trip["share_code"],
            authed_trip["share_code"],
            friend_trip["share_code"],
        }

        # 6. Deleting a trip removes it from saved share_codes
        assert tc.delete(f"/api/trips/{guest_trip['id']}", headers=auth_headers).status_code == 204
        me_after_del = tc.get("/api/auth/me", headers=auth_headers).json()
        assert set(me_after_del["share_codes"]) == {
            authed_trip["share_code"],
            friend_trip["share_code"],
        }

        # 7. Logout revokes session token immediately; re-login restores saved trips
        assert tc.post("/api/auth/logout", headers=auth_headers).status_code == 204
        assert tc.get("/api/auth/me", headers=auth_headers).status_code == 401

        relogin = tc.post(
            "/api/auth/login",
            json={"username": "taro_2026", "password": "secret-password"},
        )
        assert relogin.status_code == 200
        assert set(relogin.json()["share_codes"]) == {
            authed_trip["share_code"],
            friend_trip["share_code"],
        }


def test_supabase_auth_works_both_with_tables_and_storage_fallback() -> None:
    settings = SupabaseSettings(
        url="https://example.supabase.co",
        key="test-key",
        storage_bucket="trip-photos",
        app_public_url="https://yurutabi.streamlit.app",
    )

    # Case A: PostgREST tables exist (schema.sql applied)
    fake_with_tables = FakeSupabaseBackend()
    repo_tables = SupabaseRepository(
        settings=settings, transport=httpx.MockTransport(fake_with_tables.handler)
    )
    trip_a = repo_tables.create_trip(
        {
            "title": "Supabaseテーブル旅",
            "origin": "東京",
            "destination": "福岡",
            "start_window": "2026-10-01",
            "end_window": "2026-10-04",
            "nights": 2,
            "budget": 50000,
        }
    )
    u_a = repo_tables.create_user("hanako", "hanako", "はなこ", "hash_a")
    codes_a = repo_tables.add_user_share_codes(u_a["id"], [trip_a["share_code"]])
    assert codes_a == [trip_a["share_code"]]
    repo_tables.create_session(u_a["id"], "tok_hash_1", "2099-01-01T00:00:00+00:00")
    assert repo_tables.get_user_by_session_token_hash("tok_hash_1")["username"] == "hanako"
    repo_tables.delete_session("tok_hash_1")
    assert repo_tables.get_user_by_session_token_hash("tok_hash_1") is None

    # Case B: Pre-migration Supabase project (app_users table missing -> automatic Storage fallback)
    fake_no_auth_tables = FakeSupabaseBackend()
    for tbl in ("app_users", "app_sessions", "user_trips"):
        fake_no_auth_tables.tables.pop(tbl, None)

    orig_handler = fake_no_auth_tables.handler

    def pre_migration_handler(request: httpx.Request) -> httpx.Response:
        for tbl in ("app_users", "app_sessions", "user_trips"):
            if request.url.path == f"/rest/v1/{tbl}":
                return httpx.Response(
                    404,
                    json={"code": "PGRST205", "message": f"Could not find table public.{tbl}"},
                )
        return orig_handler(request)

    repo_fallback = SupabaseRepository(
        settings=settings, transport=httpx.MockTransport(pre_migration_handler)
    )
    trip_b = repo_fallback.create_trip(
        {
            "title": "マイグレーション前フォールバック旅",
            "origin": "東京",
            "destination": "長崎",
            "start_window": "2026-11-01",
            "end_window": "2026-11-04",
            "nights": 2,
            "budget": 60000,
        }
    )
    u_b = repo_fallback.create_user("jiro", "jiro", "じろう", "hash_b")
    assert repo_fallback.get_user_by_username_key("jiro") is not None
    codes_b = repo_fallback.add_user_share_codes(u_b["id"], [trip_b["share_code"]])
    assert codes_b == [trip_b["share_code"]]
    repo_fallback.create_session(u_b["id"], "tok_hash_2", "2099-01-01T00:00:00+00:00")
    resolved_b = repo_fallback.get_user_by_session_token_hash("tok_hash_2")
    assert resolved_b is not None and resolved_b["display_name"] == "じろう"
    # Auth objects in Storage are never readable through read_photo_bytes
    assert repo_fallback.read_photo_bytes("_auth/sessions/tok_hash_2.json") is None
    repo_fallback.delete_session("tok_hash_2")
    assert repo_fallback.get_user_by_session_token_hash("tok_hash_2") is None


def test_frontend_signup_claims_guest_trip_logout_hides_and_login_on_new_device_restores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import streamlit as st

    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TRIP_MAKE_ISOLATED_SESSIONS", "1")
    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    init_db()

    # 1. Guest opens app and creates a trip before logging in
    pc1 = AppTest.from_file(APP_PATH, default_timeout=15)
    pc1.run()
    assert not pc1.exception
    pc1.text_input[0].input("金沢グルメ遠征")
    pc1.text_input[2].input("金沢")
    [b for b in pc1.main.button if b.label == "この条件で旅行を作成する"][0].click().run()
    assert not pc1.exception
    kanazawa_id = pc1.session_state["selected_trip_id"]

    # 2. Guest clicks "ログイン / アカウント登録" in sidebar and registers an account
    pc1.sidebar.button(key="sidebar_open_auth_btn").click().run()
    assert not pc1.exception
    pc1.text_input(key="auth_reg_username").input("yama_user")
    pc1.text_input(key="auth_reg_display_name").input("やま")
    pc1.text_input(key="auth_reg_password").input("pass1234")
    pc1.text_input(key="auth_reg_password_confirm").input("pass1234")
    [b for b in pc1.button if b.label == "アカウントを作成して保存する"][0].click().run()
    assert not pc1.exception

    assert pc1.session_state["auth_user"]["username"] == "yama_user"
    assert pc1.session_state["current_member_name"] == "やま"
    assert any("ログイン中: やま（ID: yama_user）" in c.value for c in pc1.sidebar.caption)
    # Logged-in users don't expose private share lists in ?shares= URL parameter
    assert "shares" not in pc1.query_params
    saved_token = pc1.session_state["auth_token"]

    # 3. Create a second trip while logged in
    pc1.button(key="home_new_trip_btn").click().run()
    assert not pc1.exception
    assert "selected_trip_id" not in pc1.session_state
    pc1.text_input[0].input("屋久島トレッキング")
    pc1.text_input[2].input("屋久島")
    [b for b in pc1.main.button if b.label == "この条件で旅行を作成する"][0].click().run()
    assert not pc1.exception
    yakushima_id = pc1.session_state["selected_trip_id"]
    assert yakushima_id != kanazawa_id

    # 4. Reload browser with tm_auth_token cookie -> automatically stays logged in with both trips
    monkeypatch.setattr(
        st,
        "context",
        SimpleNamespace(cookies={"tm_auth_token": saved_token}),
        raising=False,
    )
    reloaded = AppTest.from_file(APP_PATH, default_timeout=15)
    reloaded.run()
    assert not reloaded.exception
    assert reloaded.session_state["auth_user"]["username"] == "yama_user"
    reloaded_sidebar_btns = [b.label for b in reloaded.sidebar.button]
    assert any("金沢" in lbl for lbl in reloaded_sidebar_btns)
    assert any("屋久島" in lbl for lbl in reloaded_sidebar_btns)

    # 5. Click "ログアウト" on pc1 -> clears trips from screen immediately
    monkeypatch.setattr(st, "context", SimpleNamespace(cookies={}), raising=False)
    pc1.sidebar.button(key="sidebar_logout_btn").click().run()
    assert not pc1.exception
    assert "auth_user" not in pc1.session_state
    assert "selected_trip_id" not in pc1.session_state
    logged_out_btns = [b.label for b in pc1.sidebar.button]
    assert not any("金沢" in lbl or "屋久島" in lbl for lbl in logged_out_btns)

    # 6. Open a brand-new PC/browser (ZERO cookies, ZERO URL query params) and log in -> both trips restored!
    pc2 = AppTest.from_file(APP_PATH, default_timeout=15)
    pc2.run()
    assert not pc2.exception
    assert not any("金沢" in b.label or "屋久島" in b.label for b in pc2.sidebar.button)

    pc2.button(key="home_open_auth_btn").click().run()
    assert not pc2.exception
    pc2.text_input(key="auth_login_username").input("yama_user")
    pc2.text_input(key="auth_login_password").input("pass1234")
    [b for b in pc2.button if b.label == "ログインする"][0].click().run()
    assert not pc2.exception

    assert pc2.session_state["auth_user"]["username"] == "yama_user"
    assert pc2.session_state["selected_trip_id"] in {kanazawa_id, yakushima_id}
    pc2_sidebar_btns = [b.label for b in pc2.sidebar.button]
    assert any("金沢" in lbl for lbl in pc2_sidebar_btns)
    assert any("屋久島" in lbl for lbl in pc2_sidebar_btns)


def test_leave_shared_trip_removes_only_self_and_preserves_trip_for_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TRIP_MAKE_ISOLATED_SESSIONS", "1")
    monkeypatch.delenv("API_BASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    init_db()

    with TestClient(app) as tc:
        owner = tc.post(
            "/api/auth/register",
            json={"username": "owner1", "password": "pw1234", "display_name": "オーナー"},
        ).json()
        owner_hdr = {"Authorization": f"Bearer {owner['token']}"}
        trip = tc.post(
            "/api/trips",
            headers=owner_hdr,
            json={
                "title": "みんなで箱根温泉",
                "origin": "東京",
                "destination": "箱根",
                "start_window": "2026-11-01",
                "end_window": "2026-11-03",
                "nights": 1,
                "budget": 40000,
            },
        ).json()
        tid = trip["id"]
        code = trip["share_code"]

        guest_user = tc.post(
            "/api/auth/register",
            json={"username": "member2", "password": "pw1234", "display_name": "はなこ"},
        ).json()
        member_hdr = {"Authorization": f"Bearer {guest_user['token']}"}
        tc.post(
            "/api/trips/join",
            headers=member_hdr,
            json={"share_code": code, "member_name": "はなこ"},
        )
        assert {m["name"] for m in tc.get(f"/api/trips/{tid}/members").json()} == {
            "オーナー",
            "はなこ",
        }

    # Member2 logs in on Streamlit UI, opens Plan page, and clicks "計画から抜ける"
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    at.button(key="home_open_auth_btn").click().run()
    at.text_input(key="auth_login_username").input("member2")
    at.text_input(key="auth_login_password").input("pw1234")
    [b for b in at.button if b.label == "ログインする"][0].click().run()
    assert not at.exception
    assert at.session_state["selected_trip_id"] == tid

    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception
    at.button(key=f"members_leave_trip_btn_{tid}").click().run()
    assert not at.exception
    assert len(at.warning) >= 1

    at.button(key=f"modal_leave_yes_{tid}").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"
    assert "selected_trip_id" not in at.session_state
    assert not any("箱根" in b.label for b in at.sidebar.button)

    # Verify trip still exists for owner, while member2 was removed from members and saved trips
    with TestClient(app) as tc:
        assert tc.get(f"/api/trips/{tid}").status_code == 200
        assert [m["name"] for m in tc.get(f"/api/trips/{tid}/members").json()] == ["オーナー"]
        assert tc.get("/api/trips", params={"share_ids": ""}, headers=member_hdr).json() == []
        assert [
            t["id"]
            for t in tc.get("/api/trips", params={"share_ids": ""}, headers=owner_hdr).json()
        ] == [tid]
