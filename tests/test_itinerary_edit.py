"""Integration tests for category-free per-section add buttons and inline editing on the 計画 itinerary board."""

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


def test_plan_page_section_add_buttons_and_inline_editing(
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

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # Open trip and navigate to 計画 page
    at.button(key=f"sidebar_trip_btn_{tid}").click().run()
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception

    # Verify per-section add buttons exist directly without any category dropdown
    assert at.button(key=f"open_add_lodging_{tid}_1").label == "＋ 宿を追加"
    assert at.button(key=f"open_add_meal_{tid}_1").label == "＋ 食事を追加"
    assert at.button(key=f"open_add_spot_{tid}_1").label == "＋ 場所・やることを追加"
    assert at.button(key=f"open_add_transport_{tid}_1").label == "＋ 移動・交通を追加"

    # 1. Add lodging via "＋ 宿を追加" (booked=True -> Booking type='宿')
    at.button(key=f"open_add_lodging_{tid}_1").click().run()
    assert not at.exception
    at.text_input(key=f"add_title_lodging_{tid}_1").input("金沢ゲストハウス")
    at.number_input(key=f"add_cost_lodging_{tid}_1").set_value(6500)
    at.checkbox(key=f"add_booked_lodging_{tid}_1").check()
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_lodging_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    # 2. Add meal via "＋ 食事を追加" (default booked=False -> WishItem category='食')
    at.button(key=f"open_add_meal_{tid}_1").click().run()
    assert not at.exception
    at.text_input(key=f"add_title_meal_{tid}_1").input("近江町市場ランチ")
    at.number_input(key=f"add_cost_meal_{tid}_1").set_value(1800)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_meal_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    # 3. Add spot via "＋ 場所・やることを追加" (-> WishItem category='場所')
    at.button(key=f"open_add_spot_{tid}_1").click().run()
    assert not at.exception
    at.text_input(key=f"add_title_spot_{tid}_1").input("21世紀美術館")
    at.number_input(key=f"add_cost_spot_{tid}_1").set_value(1200)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_spot_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    # 4. Add transport via "＋ 移動・交通を追加" (infers '新幹線' from title without category select)
    at.button(key=f"open_add_transport_{tid}_1").click().run()
    assert not at.exception
    at.text_input(key=f"add_title_transport_{tid}_1").input("北陸新幹線かがやき")
    at.number_input(key=f"add_cost_transport_{tid}_1").set_value(14000)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_transport_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    wishes = isolated_api.get(f"/api/trips/{tid}/wish-items").json()
    assert {(w["category"], w["name"], w["estimated_cost"]) for w in wishes} == {
        ("食", "近江町市場ランチ", 1800),
        ("場所", "21世紀美術館", 1200),
    }

    bookings = isolated_api.get(f"/api/trips/{tid}/bookings").json()
    assert {(b["type"], b["title"], b["cost"]) for b in bookings} == {
        ("宿", "金沢ゲストハウス", 6500),
        ("新幹線", "北陸新幹線かがやき", 14000),
    }

    meal_id = next(w["id"] for w in wishes if w["category"] == "食")
    lodging_id = next(b["id"] for b in bookings if b["type"] == "宿")

    # 5. Edit the meal item inline (without category dropdown)
    at.button(key=f"edit_wish_toggle_1_{meal_id}").click().run()
    assert not at.exception
    at.text_input(key=f"ew_name_1_{meal_id}").input("近江町市場のどぐろ丼")
    at.number_input(key=f"ew_cost_1_{meal_id}").set_value(3200)
    [
        b
        for b in at.button
        if b.label == "保存" and f"edit_wish_form_1_{meal_id}" in b.key
    ][0].click().run()
    assert not at.exception

    updated_meal = next(
        w
        for w in isolated_api.get(f"/api/trips/{tid}/wish-items").json()
        if w["id"] == meal_id
    )
    assert updated_meal["name"] == "近江町市場のどぐろ丼"
    assert updated_meal["estimated_cost"] == 3200
    assert updated_meal["category"] == "食"

    # 6. Edit the lodging booking inline (update title & cost, move to Day 2)
    at.button(key=f"edit_booking_toggle_day1_{lodging_id}").click().run()
    assert not at.exception
    at.text_input(key=f"eb_title_day1_{lodging_id}").input("金沢町家ホテル")
    at.number_input(key=f"eb_cost_day1_{lodging_id}").set_value(8200)
    at.selectbox(key=f"eb_day_day1_{lodging_id}").select(2)
    [
        b
        for b in at.button
        if b.label == "保存" and f"edit_booking_form_day1_{lodging_id}" in b.key
    ][0].click().run()
    assert not at.exception

    updated_lodging = next(
        b
        for b in isolated_api.get(f"/api/trips/{tid}/bookings").json()
        if b["id"] == lodging_id
    )
    assert updated_lodging["title"] == "金沢町家ホテル"
    assert updated_lodging["cost"] == 8200
    assert updated_lodging["day_number"] == 2
