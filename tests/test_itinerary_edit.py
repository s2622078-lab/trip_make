"""Integration tests for adding, editing, moving, and deleting lodging/meals/bookings on the 計画 itinerary board."""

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


def test_plan_page_add_edit_and_delete_lodging_meal_and_booking(
    isolated_api: TestClient,
) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "金沢ゆる旅",
            "origin": "東京",
            "destination": "金沢",
            "start_window": "2026-10-01",
            "end_window": "2026-10-05",
            "nights": 2,
            "confirmed_start_date": "2026-10-02",
            "budget": 50000,
        },
    ).json()
    tid = trip["id"]

    # Seed 1 meal wish item and 1 lodging booking on Day 1
    meal = isolated_api.post(
        f"/api/trips/{tid}/wish-items",
        json={
            "category": "食",
            "name": "近江町市場ランチ",
            "area": "近江町",
            "budget_tier": "安い",
            "estimated_cost": 1800,
            "assigned_day": 1,
            "memo": "海鮮丼",
        },
    ).json()
    lodging = isolated_api.post(
        f"/api/trips/{tid}/bookings",
        json={
            "type": "宿",
            "title": "金沢ゲストハウス",
            "cost": 6500,
            "date": "2026-10-02",
            "day_number": 1,
            "memo": "チェックイン16時",
        },
    ).json()

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # Open trip and navigate to 計画 page
    at.button(key=f"sidebar_trip_btn_{tid}").click().run()
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception

    # 1. Edit the 食事 Wish item inline on Day 1
    at.button(key=f"edit_wish_toggle_1_{meal['id']}").click().run()
    assert not at.exception
    at.text_input(key=f"ew_name_1_{meal['id']}").input("近江町市場のどぐろ丼")
    at.number_input(key=f"ew_cost_1_{meal['id']}").set_value(3200)
    at.text_input(key=f"ew_memo_1_{meal['id']}").input("11時開店")
    # Click "保存" inside edit_wish_form
    [
        b
        for b in at.button
        if b.label == "保存" and f"edit_wish_form_1_{meal['id']}" in b.key
    ][0].click().run()
    assert not at.exception

    wishes_after = isolated_api.get(f"/api/trips/{tid}/wish-items").json()
    assert wishes_after[0]["name"] == "近江町市場のどぐろ丼"
    assert wishes_after[0]["estimated_cost"] == 3200
    assert wishes_after[0]["memo"] == "11時開店"

    # 2. Edit the 宿 Booking item inline on Day 1 (update title, cost, and move to Day 2)
    at.button(key=f"edit_booking_toggle_day1_{lodging['id']}").click().run()
    assert not at.exception
    at.text_input(key=f"eb_title_day1_{lodging['id']}").input("金沢町家ホテル")
    at.number_input(key=f"eb_cost_day1_{lodging['id']}").set_value(8200)
    at.selectbox(key=f"eb_day_day1_{lodging['id']}").select(2)
    [
        b
        for b in at.button
        if b.label == "保存" and f"edit_booking_form_day1_{lodging['id']}" in b.key
    ][0].click().run()
    assert not at.exception

    bookings_after = isolated_api.get(f"/api/trips/{tid}/bookings").json()
    assert bookings_after[0]["title"] == "金沢町家ホテル"
    assert bookings_after[0]["cost"] == 8200
    assert bookings_after[0]["day_number"] == 2

    # 3. Directly add a new 宿（予定・候補） item onto Day 1 from the 計画 page
    at.selectbox(key=f"add_kind_{tid}_1").select("宿（予定・候補）")
    at.text_input(key=f"add_title_{tid}_1").input("片町カプセルホテル")
    at.number_input(key=f"add_cost_{tid}_1").set_value(4000)
    [
        b
        for b in at.button
        if b.label == "この日に追加する" and f"add_day_item_form_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    all_wishes = isolated_api.get(f"/api/trips/{tid}/wish-items").json()
    assert len(all_wishes) == 2
    assert any(
        w["category"] == "宿"
        and w["name"] == "片町カプセルホテル"
        and w["estimated_cost"] == 4000
        and w["assigned_day"] == 1
        for w in all_wishes
    )

    # 4. Delete the meal wish item and the booking directly from the Day Board
    at.button(key=f"del_wish_day_1_{meal['id']}").click().run()
    assert not at.exception
    assert len(isolated_api.get(f"/api/trips/{tid}/wish-items").json()) == 1

    at.button(key=f"del_booking_day_day2_{lodging['id']}").click().run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{tid}/bookings").json() == []
