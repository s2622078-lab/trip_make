"""Frontend Streamlit tests using AppTest backed by an isolated FastAPI TestClient."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app
from frontend.api_client import ApiClient, ApiClientError
from frontend.japan_map import PREFECTURE_TILES, render_japan_map_html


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


APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


def test_japan_map_compact_mode_renders_all_47_prefectures(isolated_api: TestClient) -> None:
    prefectures = isolated_api.get("/api/prefectures").json()
    visited = [{"region_code": "JP-26", "source": "manual"}]

    html_default = render_japan_map_html(visited, prefectures)
    html_compact = render_japan_map_html(visited, prefectures, compact=True)

    assert "max-width: 680px;" in html_default
    assert "max-width: 480px;" in html_compact
    assert "達成状況: 1 / 47 都道府県" in html_compact
    for _, _, _, _, _, short in PREFECTURE_TILES:
        assert short in html_compact


def test_home_empty_state_navigation_and_quick_trip_creation(isolated_api: TestClient) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()

    assert not at.exception
    assert at.session_state["current_page"] == "home"

    # Sidebar exposes all 4 navigation buttons
    sidebar_labels = [b.label for b in at.sidebar.button]
    assert "🏠 ホーム" in sidebar_labels
    assert "🗂️ 計画" in sidebar_labels
    assert "✨ ウィッシュリスト" in sidebar_labels
    assert "🗺️ まとめ" in sidebar_labels

    # Quick-create a trip from the top Plan card
    at.text_input(key="home_quick_trip_title").input("秋の京都ゆる旅")
    at.text_input(key="home_quick_trip_dest").input("京都")
    submit_btns = [b for b in at.button if b.label == "計画をはじめる"]
    assert len(submit_btns) == 1
    submit_btns[0].click().run()

    assert not at.exception
    trips = isolated_api.get("/api/trips").json()
    assert len(trips) == 1
    assert trips[0]["title"] == "秋の京都ゆる旅"
    assert trips[0]["destination"] == "京都"


def test_home_quick_actions_and_all_page_navigation(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "沖縄ゆる旅",
            "origin": "東京",
            "destination": "沖縄",
            "start_window": "2026-10-01",
            "end_window": "2026-10-08",
            "nights": 2,
            "budget": 60000,
        },
    ).json()
    trip_id = trip["id"]

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # 1. Quick-write a plan item from the top Plan card
    at.text_input(key=f"home_quick_plan_text_{trip_id}").input("首里城へ行く")
    plan_submit = [b for b in at.button if b.label == "＋ 追加"]
    assert len(plan_submit) == 1
    plan_submit[0].click().run()
    assert not at.exception

    items = isolated_api.get(f"/api/trips/{trip_id}/wish-items").json()
    assert any(it["name"] == "首里城へ行く" and it["assigned_day"] == 1 for it in items)

    # 2. Quick-add a wishlist item from the Wishlist widget
    at.text_input(key=f"home_quick_wish_input_{trip_id}").input("ソーキそば屋")
    wish_submit = [b for b in at.button if b.label == "✨ サッと追加"]
    assert len(wish_submit) == 1
    wish_submit[0].click().run()
    assert not at.exception

    items = isolated_api.get(f"/api/trips/{trip_id}/wish-items").json()
    assert any(it["name"] == "ソーキそば屋" and it["assigned_day"] is None for it in items)

    # 3. Jump buttons on Home navigate to each page
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "plan"

    at.button(key="nav_btn_home").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    at.button(key="home_go_wishlist_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "wishlist"

    at.button(key="nav_btn_home").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    at.button(key="home_go_summary_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "summary"

    # 4. Sidebar navigation buttons switch across all pages cleanly
    for key, expected_page in [
        ("nav_btn_plan", "plan"),
        ("nav_btn_wishlist", "wishlist"),
        ("nav_btn_summary", "summary"),
        ("nav_btn_home", "home"),
    ]:
        at.button(key=key).click().run()
        assert not at.exception
        assert at.session_state["current_page"] == expected_page
