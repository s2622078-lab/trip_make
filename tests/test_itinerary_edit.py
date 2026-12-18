"""Integration tests for single meal registration with 朝/昼/夜/その他 pulldown and inline editing."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from backend.db import init_db
from backend.main import app
from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.itinerary import (
    format_meal_slot_memo,
    format_spot_slot_memo,
    parse_meal_slot_memo,
    parse_spot_slot_memo,
)

APP_PATH = Path(__file__).resolve().parent.parent / "frontend" / "app.py"


@pytest.fixture()
def isolated_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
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


def test_spot_slot_memo_helpers() -> None:
    assert parse_spot_slot_memo("") == ("指定なし", "")
    assert parse_spot_slot_memo("チケット事前購入") == ("指定なし", "チケット事前購入")
    assert format_spot_slot_memo("指定なし", "チケット事前購入") == "チケット事前購入"
    assert parse_spot_slot_memo(format_spot_slot_memo("午前", "9時開館")) == ("午前", "9時開館")
    assert parse_spot_slot_memo(format_spot_slot_memo("午後", "")) == ("午後", "")
    assert parse_spot_slot_memo(format_spot_slot_memo("夜", "ライトアップ")) == ("夜", "ライトアップ")


def test_plan_page_meal_pulldown_registration_and_inline_editing(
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

    # Verify one clean add button per section (宿, 食事, 場所・やること, 移動・交通)
    assert at.button(key=f"open_add_lodging_{tid}_1").label == "＋ 宿を追加"
    assert at.button(key=f"open_add_meal_{tid}_1").label == "＋ 食事を追加"
    assert at.button(key=f"open_add_spot_{tid}_1").label == "＋ 場所・やることを追加"
    assert at.button(key=f"open_add_transport_{tid}_1").label == "＋ 移動・交通を追加"

    # 1. Register meals using the single "＋ 食事を追加" button + 朝/昼/夜/その他 pulldown
    for slot_choice, meal_name, cost in [
        ("朝", "ホテル和朝食", 1000),
        ("昼", "近江町市場ランチ", 1800),
        ("その他", "ひがし茶屋街抹茶パフェ", 1100),
    ]:
        at.button(key=f"open_add_meal_{tid}_1").click().run()
        assert not at.exception
        at.text_input(key=f"add_title_meal_{tid}_1").input(meal_name)
        at.selectbox(key=f"add_meal_slot_meal_{tid}_1").select(slot_choice)
        at.number_input(key=f"add_cost_meal_{tid}_1").set_value(cost)
        [
            b
            for b in at.button
            if b.label == "追加" and f"add_form_meal_{tid}_1" in b.key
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
        "ひがし茶屋街抹茶パフェ": "その他",
    }

    lunch_id = next(w["id"] for w in wishes if w["name"] == "近江町市場ランチ")

    # 2. Change a registered meal's slot directly via its inline card pulldown (昼 -> 夜)
    at.selectbox(key=f"meal_slot_sel_wish_1_{lunch_id}").select("夜").run()
    assert not at.exception
    after_inline = next(
        w
        for w in isolated_api.get(f"/api/trips/{tid}/wish-items").json()
        if w["id"] == lunch_id
    )
    assert parse_meal_slot_memo(after_inline["memo"])[0] == "夜"

    # 3. Edit the meal inline (rename, update cost & memo)
    at.button(key=f"edit_wish_toggle_1_{lunch_id}").click().run()
    assert not at.exception
    at.text_input(key=f"ew_name_1_{lunch_id}").input("近江町市場のどぐろディナー")
    at.number_input(key=f"ew_cost_1_{lunch_id}").set_value(3500)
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
    assert updated_meal["name"] == "近江町市場のどぐろディナー"
    assert updated_meal["estimated_cost"] == 3500
    assert parse_meal_slot_memo(updated_meal["memo"]) == ("夜", "18時予約")

    # 4. Add & edit lodging booking via "＋ 宿を追加"
    at.button(key=f"open_add_lodging_{tid}_1").click().run()
    at.text_input(key=f"add_title_lodging_{tid}_1").input("金沢ゲストハウス")
    at.number_input(key=f"add_cost_lodging_{tid}_1").set_value(6500)
    at.checkbox(key=f"add_booked_lodging_{tid}_1").check()
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_lodging_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    bookings = isolated_api.get(f"/api/trips/{tid}/bookings").json()
    assert len(bookings) == 1
    lodging_id = bookings[0]["id"]

    at.button(key=f"edit_booking_toggle_day1_{lodging_id}").click().run()
    at.text_input(key=f"eb_title_day1_{lodging_id}").input("金沢町家ホテル")
    at.number_input(key=f"eb_cost_day1_{lodging_id}").set_value(8200)
    [
        b
        for b in at.button
        if b.label == "保存" and f"edit_booking_form_day1_{lodging_id}" in b.key
    ][0].click().run()
    assert not at.exception

    updated_lodging = isolated_api.get(f"/api/trips/{tid}/bookings").json()[0]
    assert updated_lodging["title"] == "金沢町家ホテル"
    assert updated_lodging["cost"] == 8200

    # 5. Add spots with optional 午前/午後/夜 selection (and default 指定なし)
    at.button(key=f"open_add_spot_{tid}_1").click().run()
    assert not at.exception
    # Default is 指定なし (optional)
    at.text_input(key=f"add_title_spot_{tid}_1").input("兼六園")
    at.number_input(key=f"add_cost_spot_{tid}_1").set_value(320)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_spot_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    # Add another spot with "午前" explicitly selected
    at.button(key=f"open_add_spot_{tid}_1").click().run()
    at.text_input(key=f"add_title_spot_{tid}_1").input("21世紀美術館")
    at.selectbox(key=f"add_spot_slot_spot_{tid}_1").select("午前")
    at.number_input(key=f"add_cost_spot_{tid}_1").set_value(1200)
    [
        b
        for b in at.button
        if b.label == "追加" and f"add_form_spot_{tid}_1" in b.key
    ][0].click().run()
    assert not at.exception

    spots = [
        w
        for w in isolated_api.get(f"/api/trips/{tid}/wish-items").json()
        if w["category"] == "場所"
    ]
    spot_map = {w["name"]: w for w in spots}
    assert spot_map["兼六園"]["memo"] == ""
    assert parse_spot_slot_memo(spot_map["21世紀美術館"]["memo"]) == ("午前", "")

    # Change 兼六園 from 指定なし -> 夜 via inline card pulldown, then back to 指定なし
    kenroku_id = spot_map["兼六園"]["id"]
    at.selectbox(key=f"spot_slot_sel_wish_1_{kenroku_id}").select("夜").run()
    assert not at.exception
    after_spot_slot = next(
        w
        for w in isolated_api.get(f"/api/trips/{tid}/wish-items").json()
        if w["id"] == kenroku_id
    )
    assert parse_spot_slot_memo(after_spot_slot["memo"]) == ("夜", "")

    at.selectbox(key=f"spot_slot_sel_wish_1_{kenroku_id}").select("指定なし").run()
    assert not at.exception
    cleared_spot_slot = next(
        w
        for w in isolated_api.get(f"/api/trips/{tid}/wish-items").json()
        if w["id"] == kenroku_id
    )
    assert cleared_spot_slot["memo"] == ""
