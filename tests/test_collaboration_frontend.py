"""Frontend tests for multi-user trip collaboration, sharing, and invite joining."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app
from frontend.api_client import ApiClient, ApiClientError

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


@pytest.fixture()
def isolated_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("TRIP_MAKE_DATA_DIR", str(tmp_path))
    init_db()
    with TestClient(app) as tc:

        def fake_request(self: ApiClient, method: str, path: str, **kwargs: Any) -> Any:
            kwargs.pop("timeout", None)
            resp = tc.request(method, path, **kwargs)
            if resp.status_code >= 400:
                detail = resp.text
                try:
                    detail = resp.json().get("detail", detail)
                except Exception:
                    pass
                raise ApiClientError(f"APIエラー ({resp.status_code}): {detail}")
            if resp.status_code == 204 or not resp.content:
                return None
            if "application/json" in resp.headers.get("content-type", ""):
                return resp.json()
            return resp.content

        monkeypatch.setattr(ApiClient, "_request", fake_request)
        yield tc


def test_plan_collaboration_members_comments_and_join(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "友達と福岡旅",
            "origin": "東京",
            "destination": "福岡",
            "start_window": "2026-12-01",
            "end_window": "2026-12-05",
            "nights": 2,
            "budget": 80000,
        },
    ).json()
    tid = trip["id"]
    code = trip["share_code"]

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    at.button(key=f"sidebar_trip_btn_{tid}").click().run()
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception

    # Add a member via 計画 -> メンバー・共有
    at.text_input(key=f"add_member_name_{tid}").input("たろう")
    at.selectbox(key=f"add_member_role_{tid}").select("幹事")
    [b for b in at.button if b.label == "メンバーを追加"][0].click().run()
    assert not at.exception

    # Join via sidebar "参加コードで参加"
    at.sidebar.text_input(key="sidebar_join_code").input(code)
    at.sidebar.text_input(key="sidebar_join_name").input("はなこ")
    [b for b in at.sidebar.button if b.label == "計画に参加する"][0].click().run()
    assert not at.exception

    members = isolated_api.get(f"/api/trips/{tid}/members").json()
    assert {m["name"] for m in members} == {"自分", "たろう", "はなこ"}

    # Post a group memo comment
    at.text_input(key=f"comment_author_{tid}").input("はなこ")
    at.text_input(key=f"comment_body_{tid}").input("もつ鍋予約しよう！")
    [b for b in at.button if b.label == "送信"][0].click().run()
    assert not at.exception

    comments = isolated_api.get(f"/api/trips/{tid}/comments").json()
    assert len(comments) == 1
    assert comments[0]["body"] == "もつ鍋予約しよう！"

    # Inline role change for はなこ persists via PATCH
    hanako = next(m for m in members if m["name"] == "はなこ")
    at.selectbox(key=f"member_role_sel_{tid}_{hanako['id']}").select("幹事").run()
    assert not at.exception
    updated_members = isolated_api.get(f"/api/trips/{tid}/members").json()
    assert next(m for m in updated_members if m["id"] == hanako["id"])["role"] == "幹事"

    # Creating a second trip from sidebar with comma-separated members sets its own member list
    at.sidebar.text_input[0].input("家族で熱海")
    at.sidebar.text_input[3].input("ママ, パパ")
    [b for b in at.sidebar.button if b.label == "この条件で旅行を作成する"][0].click().run()
    assert not at.exception

    all_trips = isolated_api.get("/api/trips").json()
    trip2 = next(t for t in all_trips if t["title"] == "家族で熱海")
    trip2_members = isolated_api.get(f"/api/trips/{trip2['id']}/members").json()
    assert [(m["name"], m["role"]) for m in trip2_members] == [
        ("自分", "幹事"),
        ("ママ", "メンバー"),
        ("パパ", "メンバー"),
    ]
    # Original trip's members stay completely separate
    assert {m["name"] for m in isolated_api.get(f"/api/trips/{tid}/members").json()} == {
        "自分",
        "たろう",
        "はなこ",
    }
