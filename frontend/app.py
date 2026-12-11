"""Streamlit main entry point for ゆる旅プランナー."""

from __future__ import annotations

import html
from datetime import date, timedelta

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.itinerary import render_itinerary_tab
from frontend.tabs.schedule_bookings import render_schedule_bookings_tab
from frontend.tabs.summary import render_summary_tab
from frontend.tabs.wishlist import render_wishlist_tab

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


def main() -> None:
    client = ApiClient()

    with st.sidebar:
        st.title("🎒 ゆる旅プランナー")
        st.caption("安さ優先・時間軸なしの自由な旅行計画")

        healthy = client.health()
        if healthy:
            st.success("API接続中 (SQLiteローカル保存)")
        else:
            st.error("API未接続 (`./run.sh` または uvicorn を起動してください)")
            st.stop()

        try:
            trips = client.list_trips()
        except ApiClientError as exc:
            st.error(str(exc))
            st.stop()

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

    if selected_id is None:
        st.header("ようこそ！ 🎒 ゆる旅プランナーへ")
        st.write(
            "「期間の幅＋泊数」から最安日程を探し、時間軸なしのボードにウィッシュリストを放り込むだけの旅行計画アプリです。"
        )
        st.info("まだ旅行データはありません（モックデータなし）。最初の旅行を作成して始めましょう！")
        _render_create_trip_form(client, "onboarding")
        return

    trip = trip_map[selected_id]
    route_txt = (
        f"{trip['origin'] or '出発地未定'} → {trip['destination'] or '目的地未定'}"
    )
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

    tab1, tab2, tab3, tab4 = st.tabs(
        [
            "📅 1. 日程＆予約",
            "✨ 2. ウィッシュリスト",
            "🗂️ 3. 旅行計画（予定）",
            "🗺️ 4. 旅行まとめ",
        ]
    )

    with tab1:
        render_schedule_bookings_tab(client, trip)
    with tab2:
        render_wishlist_tab(client, trip)
    with tab3:
        render_itinerary_tab(client, trip)
    with tab4:
        render_summary_tab(client, trip)


if __name__ == "__main__":
    main()
