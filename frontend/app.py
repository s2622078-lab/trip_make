"""Streamlit main entry point for ゆる旅プランナー."""

from __future__ import annotations

import html
from datetime import date, timedelta
from typing import Any

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.home import render_home_page
from frontend.tabs.itinerary import render_itinerary_tab
from frontend.tabs.schedule_bookings import render_schedule_bookings_tab
from frontend.tabs.summary import render_summary_tab
from frontend.tabs.wishlist import render_wishlist_tab

PAGE_HOME = "home"
PAGE_PLAN = "plan"
PAGE_WISHLIST = "wishlist"
PAGE_SUMMARY = "summary"

NAV_ITEMS: list[tuple[str, str, str]] = [
    (PAGE_HOME, "🏠 ホーム", "nav_btn_home"),
    (PAGE_PLAN, "🗂️ 計画", "nav_btn_plan"),
    (PAGE_WISHLIST, "✨ ウィッシュリスト", "nav_btn_wishlist"),
    (PAGE_SUMMARY, "🗺️ まとめ", "nav_btn_summary"),
]

st.set_page_config(
    page_title="ゆる旅プランナー | 安さ優先・時間軸なし旅行計画",
    page_icon="🎒",
    layout="wide",
)

st.markdown(
    """
    <style>
      .trip-hero {
        background: linear-gradient(135deg, #F0FDF4 0%, #EFF6FF 100%);
        border: 1px solid #D1FAE5;
        border-radius: 14px;
        padding: 16px 20px;
        margin-bottom: 14px;
      }
      .trip-hero h2 {
        margin: 0 0 6px 0;
        color: #0F172A;
      }
      .trip-meta {
        color: #334155;
        font-size: 14px;
      }
    </style>
    """,
    unsafe_allow_html=True,
)


def _navigate_to(page: str) -> None:
    st.session_state["current_page"] = page
    st.rerun()


def _render_back_home_bar(title: str | None = None, key_suffix: str = "sub") -> None:
    col_l, col_r = st.columns([4, 1.2])
    if title:
        col_l.subheader(title)
    if col_r.button("← ホームへ戻る", key=f"back_home_btn_{key_suffix}", use_container_width=True):
        _navigate_to(PAGE_HOME)


def _render_create_trip_form(client: ApiClient, key_prefix: str) -> None:
    today = date.today()
    with st.form(f"{key_prefix}_trip_form"):
        title = st.text_input("旅行タイトル*", placeholder="例: 秋の京都ゆる旅 / 沖縄ライブ遠征")
        c1, c2 = st.columns(2)
        origin = c1.text_input("出発地", placeholder="例: 東京")
        destination = c2.text_input("目的地", placeholder="例: 京都")

        d1, d2 = st.columns(2)
        start_w = d1.date_input("出発可能期間（開始）", value=today + timedelta(days=14))
        end_w = d2.date_input("出発可能期間（終了）", value=today + timedelta(days=28))

        n1, n2 = st.columns(2)
        nights = n1.number_input("泊数", min_value=1, max_value=60, value=2)
        budget = n2.number_input("総予算 (円)", min_value=0, step=5000, value=50000)

        use_must = st.checkbox("絶対にいたい日を指定する（ライブやイベント日など）", value=False)
        must_date = st.date_input("絶対にいたい日", value=today + timedelta(days=18))

        submitted = st.form_submit_button("この条件で旅行を作成する", type="primary", use_container_width=True)
        if submitted:
            if not title.strip():
                st.error("旅行タイトルを入力してください。")
                return
            if end_w < start_w:
                st.error("終了日は開始日以降にしてください。")
                return
            if use_must and not (start_w <= must_date <= end_w):
                st.error("絶対にいたい日は出発可能期間内に設定してください。")
                return
            try:
                created = client.create_trip(
                    {
                        "title": title.strip(),
                        "origin": origin.strip(),
                        "destination": destination.strip(),
                        "start_window": start_w.isoformat(),
                        "end_window": end_w.isoformat(),
                        "nights": int(nights),
                        "must_include_date": must_date.isoformat() if use_must else None,
                        "budget": int(budget),
                    }
                )
                st.session_state["selected_trip_id"] = created["id"]
                st.success("旅行を作成しました！")
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))


def _render_trip_hero(trip: dict[str, Any]) -> None:
    route_txt = f"{trip['origin'] or '出発地未定'} → {trip['destination'] or '目的地未定'}"
    if trip["confirmed_start_date"]:
        c_start = date.fromisoformat(trip["confirmed_start_date"])
        c_end = c_start + timedelta(days=int(trip["nights"]))
        date_txt = f"確定日程: {c_start.isoformat()} 〜 {c_end.isoformat()}（{trip['nights']}泊{trip['nights'] + 1}日）"
    else:
        date_txt = f"探索期間: {trip['start_window']} 〜 {trip['end_window']}（{trip['nights']}泊{trip['nights'] + 1}日 / 未確定）"

    st.markdown(
        f"""
        <div class="trip-hero">
          <h2>{html.escape(trip['title'])}</h2>
          <div class="trip-meta">
            ✈️ {html.escape(route_txt)}　|　📅 {html.escape(date_txt)}　|　💰 総予算: ¥{trip['budget']:,}
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_empty_subpage(client: ApiClient, key_prefix: str) -> None:
    _render_back_home_bar("旅行データを作成してください", key_suffix=key_prefix)
    st.info("まだ旅行データはありません（モックデータなし）。最初の旅行を作成して始めましょう！")
    _render_create_trip_form(client, key_prefix)


def main() -> None:
    client = ApiClient()
    st.session_state.setdefault("current_page", PAGE_HOME)
    if st.session_state["current_page"] not in {PAGE_HOME, PAGE_PLAN, PAGE_WISHLIST, PAGE_SUMMARY}:
        st.session_state["current_page"] = PAGE_HOME

    with st.sidebar:
        st.title("🎒 ゆる旅プランナー")
        st.caption("安さ優先・時間軸なしの自由な旅行計画")

        healthy = client.health()
        if not healthy:
            st.error("API未接続 (`./run.sh` または uvicorn を起動してください)")
            st.stop()

        st.markdown("#### メニュー")
        current_page = st.session_state["current_page"]
        for page_key, label, btn_key in NAV_ITEMS:
            btn_type = "primary" if current_page == page_key else "secondary"
            if st.button(label, key=btn_key, type=btn_type, use_container_width=True):
                _navigate_to(page_key)

        st.divider()

        try:
            trips = client.list_trips()
        except ApiClientError as exc:
            st.error(str(exc))
            st.stop()

        trip_map: dict[int, dict[str, Any]] = {}
        if trips:
            trip_map = {t["id"]: t for t in trips}
            trip_ids = list(trip_map.keys())
            current_id = st.session_state.get("selected_trip_id")
            if current_id not in trip_map:
                current_id = trip_ids[0]
                st.session_state["selected_trip_id"] = current_id

            selected_id = st.selectbox(
                "表示中の旅行",
                options=trip_ids,
                index=trip_ids.index(current_id),
                format_func=lambda tid: f"{trip_map[tid]['title']} ({trip_map[tid]['nights']}泊)",
                key="trip_selector",
            )
            st.session_state["selected_trip_id"] = selected_id
        else:
            selected_id = None

        with st.expander("＋ 新しい旅行を作成", expanded=not bool(trips)):
            _render_create_trip_form(client, "sidebar")

        if selected_id is not None:
            active_trip = trip_map[selected_id]
            with st.expander("この旅行の設定・削除", expanded=False):
                with st.form(f"update_trip_meta_{selected_id}"):
                    new_title = st.text_input("タイトル", value=active_trip["title"])
                    new_budget = st.number_input(
                        "総予算 (円)", min_value=0, step=5000, value=int(active_trip["budget"])
                    )
                    if st.form_submit_button("保存"):
                        if new_title.strip():
                            client.update_trip(
                                selected_id,
                                {"title": new_title.strip(), "budget": int(new_budget)},
                            )
                            st.rerun()

                if st.button("この旅行を削除", type="secondary", use_container_width=True):
                    client.delete_trip(selected_id)
                    st.session_state.pop("selected_trip_id", None)
                    st.rerun()

        st.caption("🟢 API接続中 (SQLiteローカル保存)")

    trip = trip_map[selected_id] if selected_id is not None else None
    if trip is not None:
        _render_trip_hero(trip)

    current_page = st.session_state["current_page"]
    if current_page == PAGE_HOME:
        render_home_page(client, trip, on_navigate=_navigate_to)
    elif current_page == PAGE_PLAN:
        if trip is None:
            _render_empty_subpage(client, "plan_onboarding")
        else:
            _render_back_home_bar("🗂️ 計画", key_suffix="plan")
            tab_board, tab_schedule = st.tabs(
                ["🗂️ 旅行計画（予定ボード）", "📅 日程探索＆予約管理"]
            )
            with tab_board:
                render_itinerary_tab(client, trip)
            with tab_schedule:
                render_schedule_bookings_tab(client, trip)
    elif current_page == PAGE_WISHLIST:
        if trip is None:
            _render_empty_subpage(client, "wish_onboarding")
        else:
            _render_back_home_bar("✨ ウィッシュリスト", key_suffix="wishlist")
            render_wishlist_tab(client, trip)
    elif current_page == PAGE_SUMMARY:
        if trip is None:
            _render_empty_subpage(client, "summary_onboarding")
        else:
            _render_back_home_bar("🗺️ まとめ", key_suffix="summary")
            render_summary_tab(client, trip)


if __name__ == "__main__":
    main()
