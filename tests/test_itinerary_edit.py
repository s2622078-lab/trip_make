"""Integration tests for per-section add buttons (including 朝/昼/夜/その他 meals) and inline editing."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app
from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.itinerary import format_meal_slot_memo, parse_meal_slot_memo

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


def test_meal_slot_memo_helpers() -> None:
    assert parse_meal_slot_memo("") == ("その他", "")
    assert parse_meal_slot_memo("抹茶パフェ") == ("その他", "抹茶パフェ")
    assert parse_meal_slot_memo("[朝] 7時オープン") == ("朝", "7時オープン")
    assert parse_meal_slot_memo("[昼]") == ("昼", "")
    assert parse_meal_slot_memo(format_meal_slot_memo("夜", "要予約")) == ("夜", "要予約")


def test_plan_page_section_add_buttons_and_meal_slots_editing(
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

    # Verify dedicated per-section add buttons exist including 朝 / 昼 / 夜 / その他 meals
    assert at.button(key=f"open_add_lodging_{tid}_1").label == "＋ 宿を追加"
    assert at.button(key=f"open_add_meal_morning_{tid}_1").label == "＋ 食事（朝）を追加"
    assert at.button(key=f"open_add_meal_lunch_{tid}_1").label == "＋ 食事（昼）を追加"
    assert at.button(key=f"open_add_meal_dinner_{tid}_1").label == "＋ 食事（夜）を追加"
    assert at.button(key=f"open_add_meal_other_{tid}_1").label == "＋ 食事（その他）を追加"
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

    # 2. Add breakfast ("朝"), lunch ("昼"), dinner ("夜"), and snack ("その他")
    for slug, meal_name, cost in [
        ("meal_morning", "ホテル和朝食", 1000),
        ("meal_lunch", "近江町市場ランチ", 1800),
        ("meal_dinner", "金沢おでん居酒屋", 3800),
        ("meal_other", "ひがし茶屋街抹茶パフェ", 1100),
    ]:
        at.button(key=f"open_add_{slug}_{tid}_1").click().run()
        assert not at.exception
        at.text_input(key=f"add_title_{slug}_{tid}_1").input(meal_name)
        at.number_input(key=f"add_cost_{slug}_{tid}_1").set_value(cost)
        [
            b
            for b in at.button
            if b.label == "追加" and f"add_form_{slug}_{tid}_1" in b.key
        ][0].click().run()
        assert not at.exception

    # 3. Add spot and transport
    at.button(key=f"open_add_spot_{tid}_1").click().run()
    at.text_input(key=f"add_title_spot_{tid}_1").input("21世紀美術館")
    at.number_input(key=f"add_cost_spot_{tid}_1").set_value(1200)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_spot_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    at.button(key=f"open_add_transport_{tid}_1").click().run()
    at.text_input(key=f"add_title_transport_{tid}_1").input("北陸新幹線かがやき")
    at.number_input(key=f"add_cost_transport_{tid}_1").set_value(14000)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_transport_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    wishes = isolated_api.get(f"/api/trips/{tid}/wish-items").json()
    meals_recorded = {
        w["name"]: parse_meal_slot_memo(w["memo"])[0]
        for w in wishes
        if w["category"] == "食"
    }
    assert meals_recorded == {
        "ホテル和朝食": "朝",
        "近江町市場ランチ": "昼",
        "金沢おでん居酒屋": "夜",
        "ひがし茶屋街抹茶パフェ": "その他",
    }

    lunch_id = next(w["id"] for w in wishes if w["name"] == "近江町市場ランチ")
    lodging_id = next(
        b["id"]
        for b in isolated_api.get(f"/api/trips/{tid}/bookings").json()
        if b["type"] == "宿"
    )

    # 4. Edit lunch item inline (rename, change cost, and switch meal slot 昼 -> 夜)
    at.button(key=f"edit_wish_toggle_1_{lunch_id}").click().run()
    assert not at.exception
    at.text_input(key=f"ew_name_1_{lunch_id}").input("近江町市場のどぐろ丼")
    at.number_input(key=f"ew_cost_1_{lunch_id}").set_value(3200)
    at.selectbox(key=f"ew_meal_slot_1_{lunch_id}").select("夜")
    at.text_input(key=f"ew_memo_1_{lunch_id}").input("18時予約")
    [
        b
        for b in at.button
        if b.label == "保存" and f"edit_wish_form_1_{lunch_id}" in b.key
    ][0].click().run()
    assert not at.exception

    updated_meal = next(
        w
        for w in isolated_api.get(f"/api/trips/{tid}/wish-items").json()
        if w["id"] == lunch_id
    )
    assert updated_meal["name"] == "近江町市場のどぐろ丼"
    assert updated_meal["estimated_cost"] == 3200
    assert parse_meal_slot_memo(updated_meal["memo"]) == ("夜", "18時予約")

    # 5. Edit lodging booking inline (update title & cost, move to Day 2)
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
