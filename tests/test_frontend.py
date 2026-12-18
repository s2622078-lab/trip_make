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
from frontend.japan_map import PREFECTURE_SHAPES, render_japan_map_html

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


def test_japan_map_compact_mode_renders_all_47_prefectures(isolated_api: TestClient) -> None:
    prefectures = isolated_api.get("/api/prefectures").json()
    visited = [{"region_code": "JP-26", "source": "manual"}]

    html_default = render_japan_map_html(visited, prefectures)
    html_compact = render_japan_map_html(visited, prefectures, compact=True, borderless=True)

    assert "max-width: 640px;" in html_default
    assert "max-width: 480px;" in html_compact
    assert "border: none;" in html_compact
    assert "background: transparent;" in html_compact
    assert "達成状況: 1 / 47 都道府県" in html_compact
    assert len(PREFECTURE_SHAPES) == 47
    for code, short, _ in PREFECTURE_SHAPES:
        assert f"({code})" in html_compact
        for ch in short:
            assert ch in html_compact


def test_home_empty_state_buttons_and_sidebar_only_new_trip(isolated_api: TestClient) -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()

    assert not at.exception
    assert at.session_state["current_page"] == "home"

    # Sidebar contains top home icon button, "新しい旅行を設定", and "参加コードで参加" (no trip selector yet)
    assert len(at.sidebar.selectbox) == 0
    assert at.sidebar.button[0].key == "sidebar_home_btn"
    assert [b.label for b in at.sidebar.button] == [
        "",
        "ログイン / アカウント登録",
        "この条件で旅行を作成する",
        "計画に参加する",
    ]
    assert any("data:image/png;base64," in m.value for m in at.sidebar.markdown)
    assert [e.label for e in at.sidebar.expander] == [
        "新しい旅行を設定",
        "参加コードで参加",
    ]

    # Main Home area has 計画, Wish, and まとめ jump buttons
    assert at.button(key="home_go_plan_btn").label == "計画"
    assert at.button(key="home_go_wishlist_btn").label == "Wish"
    assert at.button(key="home_go_summary_btn").label == "まとめ一覧へ →"

    # Clicking 計画 jumps to the Plan page, and sidebar top icon returns Home
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "plan"

    at.button(key="sidebar_home_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    at.button(key="home_go_wishlist_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "wishlist"

    # Clicking sidebar top icon from Wishlist also returns Home
    at.button(key="sidebar_home_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    # Creating a trip from the sidebar "新しい旅行を設定" form works
    at.sidebar.text_input[0].input("秋の京都ゆる旅")
    [b for b in at.sidebar.button if b.label == "この条件で旅行を作成する"][0].click().run()
    assert not at.exception
    trips = isolated_api.get("/api/trips").json()
    assert [t["title"] for t in trips] == ["秋の京都ゆる旅"]


def test_home_navigation_buttons(isolated_api: TestClient) -> None:
    isolated_api.post(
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
    )

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # Fresh session starts on the "新しい旅行を作る" screen (no trip auto-selected)
    assert "selected_trip_id" not in at.session_state
    assert any(e.label == "新しい旅行を作る" for e in at.main.expander)

    # Sidebar lists past trips + status selector; clicking selects the trip
    assert "この条件で旅行を作成する" in [b.label for b in at.sidebar.button]
    assert any("10/1〜 沖縄" in b.label for b in at.sidebar.button)
    assert len(at.sidebar.selectbox) == 1

    tid_init = isolated_api.get("/api/trips").json()[0]["id"]
    at.button(key=f"sidebar_trip_btn_{tid_init}").click().run()
    assert not at.exception
    assert at.session_state["selected_trip_id"] == tid_init

    # Change trip status from 計画中 -> 旅行中 on Home, then -> 完了済み from Sidebar
    at.selectbox(key=f"home_trip_status_{tid_init}").select("旅行中").run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{tid_init}").json()["status"] == "旅行中"

    # When status is 旅行中, "ホームから消す" is not shown; when 完了済み, it clears Home's top trip without deleting it
    assert all(b.key != "home_clear_completed_trip_btn" for b in at.button)

    at.sidebar.selectbox(key=f"sidebar_trip_status_{tid_init}").select("完了済み").run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{tid_init}").json()["status"] == "完了済み"

    at.button(key="home_clear_completed_trip_btn").click().run()
    assert not at.exception
    assert "selected_trip_id" not in at.session_state
    assert any(e.label == "新しい旅行を作る" for e in at.main.expander)
    assert len(isolated_api.get("/api/trips").json()) == 1

    # Re-select the trip from the sidebar to continue navigation checks
    at.button(key=f"sidebar_trip_btn_{tid_init}").click().run()
    assert not at.exception

    # Jump buttons on Home navigate to each page and keep query_params in sync for reload
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "plan"
    assert at.query_params["page"] == "plan"
    assert at.query_params["trip"] == str(tid_init)

    at.button(key="back_home_btn_plan").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    at.button(key="home_go_wishlist_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "wishlist"

    at.button(key="back_home_btn_wishlist").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    at.button(key="home_go_summary_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "summary"

    at.button(key="back_home_btn_summary_list").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"

    # Edit trip directly from Home
    trips_before = isolated_api.get("/api/trips").json()
    assert len(trips_before) == 1
    tid = trips_before[0]["id"]
    at.button(key="home_edit_trip_btn").click().run()
    assert not at.exception
    at.text_input(key=f"home_ed_title_{tid}").input("沖縄グルメ旅")
    at.number_input(key=f"home_ed_budget_{tid}").set_value(85000)
    [b for b in at.button if b.label == "保存する"][0].click().run()
    assert not at.exception
    updated = isolated_api.get(f"/api/trips/{tid}").json()
    assert updated["title"] == "沖縄グルメ旅"
    assert updated["budget"] == 85000

    # Delete trip directly from Home (shows warning modal first, then confirms)
    at.button(key=f"home_trip_delete_{tid}").click().run()
    assert not at.exception
    assert len(at.warning) >= 1
    assert len(isolated_api.get("/api/trips").json()) == 1
    at.button(key=f"modal_del_yes_{tid}").click().run()
    assert not at.exception
    assert isolated_api.get("/api/trips").json() == []


def test_plan_bookings_categories_flow_and_wish_bridge(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "京都食べ歩き",
            "origin": "東京",
            "destination": "京都",
            "start_window": "2026-11-01",
            "end_window": "2026-11-05",
            "nights": 2,
            "confirmed_start_date": "2026-11-02",
            "budget": 50000,
        },
    ).json()
    trip_id = trip["id"]

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    at.button(key=f"sidebar_trip_btn_{trip_id}").click().run()
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception

    # 動線 (itinerary board) is always displayed directly without the 予約 switcher
    assert all(b.key != "plan_sec_btn_bookings" for b in at.button)
    assert any(r.key == f"itinerary_view_{trip_id}" for r in at.radio)

    # Verify Plan <-> Wish bridge
    at.button(key="plan_go_wish_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "wishlist"

    at.button(key="wish_go_plan_flow_btn").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "plan"

    # Delete trip from 計画 page (shows warning modal first, then confirms)
    at.button(key=f"plan_delete_trip_btn_{trip_id}").click().run()
    assert not at.exception
    assert len(at.warning) >= 1
    assert len(isolated_api.get("/api/trips").json()) == 1
    at.button(key=f"modal_del_yes_{trip_id}").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "home"
    assert isolated_api.get("/api/trips").json() == []


def test_summary_archive_list_and_edit_mode(isolated_api: TestClient) -> None:
    t1 = isolated_api.post(
        "/api/trips",
        json={
            "title": "山口ドライブ",
            "origin": "広島",
            "destination": "山口",
            "start_window": "2026-09-01",
            "end_window": "2026-09-06",
            "nights": 2,
            "confirmed_start_date": "2026-09-03",
            "budget": 35000,
        },
    ).json()
    t2 = isolated_api.post(
        "/api/trips",
        json={
            "title": "冬の札幌",
            "origin": "東京",
            "destination": "札幌",
            "start_window": "2026-10-10",
            "end_window": "2026-10-15",
            "nights": 3,
            "budget": 70000,
        },
    ).json()

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception

    # Click [編集] directly from Home's まとめ widget for t1
    at.button(key=f"home_summary_edit_{t1['id']}").click().run()
    assert not at.exception
    assert at.session_state["current_page"] == "summary"
    assert at.session_state["summary_editing_trip_id"] == t1["id"]

    # Test bulk photo deletion from まとめ edit mode
    from io import BytesIO
    from PIL import Image

    buf1, buf2 = BytesIO(), BytesIO()
    Image.new("RGB", (64, 64), color=(255, 0, 0)).save(buf1, format="JPEG")
    Image.new("RGB", (64, 64), color=(0, 255, 0)).save(buf2, format="JPEG")
    isolated_api.post(
        f"/api/trips/{t1['id']}/photos",
        files={"file": ("a.jpg", buf1.getvalue(), "image/jpeg")},
    )
    isolated_api.post(
        f"/api/trips/{t1['id']}/photos",
        files={"file": ("b.jpg", buf2.getvalue(), "image/jpeg")},
    )
    at.button(key="summary_back_to_list_btn").click().run()
    at.button(key=f"summary_edit_btn_{t1['id']}").click().run()
    assert len(isolated_api.get(f"/api/trips/{t1['id']}/photos").json()) == 2
    at.button(key=f"del_all_photos_btn_{t1['id']}").click().run()
    assert not at.exception
    at.button(key=f"modal_del_photos_yes_{t1['id']}").click().run()
    assert not at.exception
    assert isolated_api.get(f"/api/trips/{t1['id']}/photos").json() == []

    # Return to the まとめ archive list
    at.button(key="summary_back_to_list_btn").click().run()
    assert not at.exception
    assert "summary_editing_trip_id" not in at.session_state

    rendered_md = "\n".join(m.value for m in at.markdown)
    assert "9/3 山口" in rendered_md
    assert "10/10〜 札幌" in rendered_md

    # Open edit mode for t2 from the archive list and delete t2
    at.button(key=f"summary_edit_btn_{t2['id']}").click().run()
    assert not at.exception
    assert at.session_state["summary_editing_trip_id"] == t2["id"]

    at.button(key=f"summary_delete_trip_btn_{t2['id']}").click().run()
    assert not at.exception
    assert len(at.warning) >= 1
    at.button(key=f"modal_del_yes_{t2['id']}").click().run()
    assert not at.exception
    assert "summary_editing_trip_id" not in at.session_state
    remaining_ids = [t["id"] for t in isolated_api.get("/api/trips").json()]
    assert remaining_ids == [t1["id"]]


def test_plan_recommendations_quick_register(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "大阪ゆる旅",
            "origin": "東京",
            "destination": "大阪",
            "start_window": "2026-10-01",
            "end_window": "2026-10-07",
            "nights": 2,
            "budget": 40000,
        },
    ).json()
    trip_id = trip["id"]

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    at.button(key=f"sidebar_trip_btn_{trip_id}").click().run()
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception

    # Click 1-click "予約に仮登録" for cheapest transport and cheapest lodging
    at.button(key=f"rec_add_tr_{trip_id}_0").click().run()
    assert not at.exception
    assert at.session_state["booking_category"] == "transport"

    at.button(key=f"rec_add_lo_{trip_id}_0").click().run()
    assert not at.exception
    at.button(key=f"lodging_add_all_{trip_id}").click().run()
    assert not at.exception
    assert at.session_state["booking_category"] == "lodging"

    bookings = isolated_api.get(f"/api/trips/{trip_id}/bookings").json()
    lodging_bookings = [b for b in bookings if b["type"] == "宿"]
    assert [b["day_number"] for b in lodging_bookings] == [1, 2]
    assert any("高速バス" in b["title"] or b["type"] in ("飛行機", "新幹線") for b in bookings)


def test_home_title_and_notion_gallery_cards_with_photos(isolated_api: TestClient) -> None:
    from io import BytesIO
    from PIL import Image

    at_empty = AppTest.from_file(APP_PATH, default_timeout=15)
    at_empty.run()
    assert not at_empty.exception
    empty_md = "\n".join(m.value for m in at_empty.markdown)
    assert '<h1 class="tm-page-title">trip make</h1>' in empty_md
    assert "ギャラリー" in empty_md
    assert "tm-sample-card" in empty_md

    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "札幌グルメ旅",
            "origin": "東京",
            "destination": "札幌",
            "start_window": "2026-11-10",
            "end_window": "2026-11-15",
            "nights": 2,
            "confirmed_start_date": "2026-11-11",
            "budget": 55000,
        },
    ).json()
    tid = trip["id"]

    buf = BytesIO()
    Image.new("RGB", (64, 64), color=(120, 180, 240)).save(buf, format="JPEG")
    isolated_api.post(
        f"/api/trips/{tid}/photos",
        files={"file": ("sapporo.jpg", buf.getvalue(), "image/jpeg")},
    )

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    assert not at.exception
    rendered_md = "\n".join(m.value for m in at.markdown)
    assert '<h1 class="tm-page-title">trip make</h1>' in rendered_md
    assert "11/11 札幌" in rendered_md
    assert "data:image/jpeg;base64," in rendered_md
    assert "tm-new-slot-card" in rendered_md


def test_plan_best_and_other_dates_below_budget_box(isolated_api: TestClient) -> None:
    trip = isolated_api.post(
        "/api/trips",
        json={
            "title": "沖縄最安比較テスト",
            "origin": "東京",
            "destination": "沖縄",
            "start_window": "2026-10-01",
            "end_window": "2026-10-07",
            "nights": 2,
            "budget": 60000,
        },
    ).json()
    tid = trip["id"]

    # Record real prices for two date candidates so 10/05-10/07 is clearly cheapest
    isolated_api.put(
        f"/api/trips/{tid}/date-candidates",
        json={
            "start_date": "2026-10-02",
            "end_date": "2026-10-04",
            "transport_cost": 32000,
            "lodging_cost": 18000,
            "memo": "金曜発",
        },
    )
    isolated_api.put(
        f"/api/trips/{tid}/date-candidates",
        json={
            "start_date": "2026-10-05",
            "end_date": "2026-10-07",
            "transport_cost": 16000,
            "lodging_cost": 10000,
            "memo": "月曜発最安",
        },
    )

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()
    at.button(key=f"sidebar_trip_btn_{tid}").click().run()
    at.button(key="home_go_plan_btn").click().run()
    assert not at.exception

    plan_md = "\n".join(m.value for m in at.markdown)
    assert "1番いい日程（最安おすすめ）" in plan_md
    assert "2026/10/05(月)" in plan_md
    assert "¥26,000" in plan_md
    assert "最高値の日程より ¥24,000 お得" in plan_md
    assert "10/2(金)〜10/4(日)" in plan_md
    assert "¥50,000" in plan_md

    # Confirm the #1 cheapest date directly from the big card
    at.button(key=f"best_date_confirm_btn_{tid}").click().run()
    assert not at.exception
    updated_trip = isolated_api.get(f"/api/trips/{tid}").json()
    assert updated_trip["confirmed_start_date"] == "2026-10-05"
    assert at.button(key=f"best_date_confirm_btn_{tid}").label == "確定済み"

    # Switch confirmation to one of the compact other-date cards
    at.button(key=f"other_date_conf_{tid}_2026-10-02").click().run()
    assert not at.exception
    switched_trip = isolated_api.get(f"/api/trips/{tid}").json()
    assert switched_trip["confirmed_start_date"] == "2026-10-02"
