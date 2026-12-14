"""Plan Page: Bookings (交通 / 宿 / 食事・アクティビティ), Route Flow (動線), and Wish bridge."""

from __future__ import annotations

from typing import Any, Callable

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.dialogs import open_delete_trip_dialog
from frontend.tabs.itinerary import render_itinerary_tab
from frontend.tabs.schedule_bookings import booking_type_to_category


def _render_recommendations_panel(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render automatic cheapest transport & lodging recommendations inside 計画."""
    trip_id = trip["id"]
    try:
        rec = client.get_recommendations(trip_id)
        bookings = client.list_bookings(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    cats = {booking_type_to_category(b["type"], b["title"]) for b in bookings}
    has_transport = "transport" in cats
    has_lodging = "lodging" in cats

    with st.expander(
        "💡 最安値の移動方法・宿 自動提案",
        expanded=not (has_transport and has_lodging),
    ):
        with st.container(border=True):
            c1, c2, c3 = st.columns([1.4, 1.8, 1.2])
            c1.metric("🏆 最安セット目安（移動＋宿）", f"¥{rec['cheapest_combo_total']:,}")
            dist_txt = f" | 直線距離 約{rec['distance_km']}km" if rec.get("distance_km") else ""
            c2.markdown(
                f"**おすすめ日程:** `{rec['recommended_start_date']}` 〜 `{rec['recommended_end_date']}`\n\n"
                f"理由: {rec['date_reason']}{dist_txt}"
            )
            if rec["budget"] > 0:
                rem_c = rec["remaining_after_combo"]
                c3.metric(
                    "最安セット後の残り予算",
                    f"¥{rem_c:,}",
                    delta="予算内" if rem_c >= 0 else f"¥{abs(rem_c):,} 超過",
                    delta_color="normal" if rem_c >= 0 else "inverse",
                )
            else:
                c3.caption("総予算未設定")
            st.caption(rec["disclaimer"])

        col_tr, col_lo = st.columns(2, gap="medium")

        with col_tr:
            st.markdown("#### 🚄 最安の移動方法")
            for idx, opt in enumerate(rec["transport_options"]):
                badge = "🏆 最安" if opt["is_cheapest"] else f"候補 #{idx + 1}"
                with st.container(border=True):
                    st.markdown(f"**{badge} | {opt['mode']}**")
                    st.markdown(
                        f"往復目安 **¥{opt['estimated_cost']:,}**"
                        f"（¥{opt['min_cost']:,} 〜 ¥{opt['max_cost']:,}） | {opt['duration_hint']}"
                    )
                    st.caption(opt["reason"])
                    b1, b2 = st.columns(2)
                    b1.link_button(opt["search_label"], opt["search_url"], use_container_width=True)
                    if b2.button(
                        "予約に仮登録",
                        key=f"rec_add_tr_{trip_id}_{idx}",
                        use_container_width=True,
                    ):
                        try:
                            client.create_booking(
                                trip_id,
                                {
                                    "type": opt["booking_type"],
                                    "title": opt["suggested_title"],
                                    "cost": opt["estimated_cost"],
                                    "booking_url": opt["search_url"],
                                    "memo": opt["reason"],
                                    "date": rec["recommended_start_date"],
                                    "day_number": 1,
                                },
                            )
                            st.session_state["plan_section"] = "bookings"
                            st.session_state["booking_category"] = "transport"
                            st.toast(f"「{opt['suggested_title']}」を交通予約に仮登録しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

        with col_lo:
            st.markdown("#### 🏨 最安の宿タイプ")
            for idx, opt in enumerate(rec["lodging_options"]):
                badge = "🏆 最安" if opt["is_cheapest"] else f"候補 #{idx + 1}"
                with st.container(border=True):
                    st.markdown(f"**{badge} | {opt['style']}**")
                    st.markdown(
                        f"合計目安 **¥{opt['total_cost']:,}**（1泊あたり約 ¥{opt['per_night_cost']:,}）"
                    )
                    st.caption(opt["reason"])
                    b1, b2, b3 = st.columns([1, 1, 1.1])
                    b1.link_button(
                        "楽天(安順)", opt["search_urls"]["rakuten_travel"], use_container_width=True
                    )
                    b2.link_button(
                        "Google", opt["search_urls"]["google_hotels"], use_container_width=True
                    )
                    if b3.button(
                        "予約に仮登録",
                        key=f"rec_add_lo_{trip_id}_{idx}",
                        use_container_width=True,
                    ):
                        try:
                            client.create_booking(
                                trip_id,
                                {
                                    "type": "宿",
                                    "title": opt["suggested_title"],
                                    "cost": opt["total_cost"],
                                    "booking_url": opt["search_urls"]["rakuten_travel"],
                                    "memo": opt["reason"],
                                    "date": rec["recommended_start_date"],
                                    "day_number": 1,
                                },
                            )
                            st.session_state["plan_section"] = "bookings"
                            st.session_state["booking_category"] = "lodging"
                            st.toast(f"「{opt['suggested_title']}」を宿予約に仮登録しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))


def render_plan_page(
    client: ApiClient,
    trip: dict[str, Any],
    on_navigate: Callable[..., None],
) -> None:
    """Render the unified 計画 page with 予約 (交通/宿/食事・アクティビティ), 動線, and Wish bridge."""
    st.session_state.setdefault("plan_section", "bookings")
    st.session_state.setdefault("booking_category", "transport")

    trip_id = trip["id"]

    h_left, h_wish, h_home, h_del = st.columns([2.4, 1.1, 1.1, 1.1])
    h_left.subheader("🗂️ 計画")
    if h_wish.button("✨ Wishへ →", key="plan_go_wish_btn", use_container_width=True):
        on_navigate("wishlist")
    if h_home.button("← ホームへ戻る", key="back_home_btn_plan", use_container_width=True):
        on_navigate("home")
    if h_del.button("🗑️ 旅行を削除", key=f"plan_delete_trip_btn_{trip_id}", use_container_width=True):
        open_delete_trip_dialog(client, trip, on_deleted=lambda: on_navigate("home"))

    # Real-time compact budget meter
    try:
        summary = client.get_summary(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    budget = summary["budget"]
    total_est = summary["total_estimated"]
    remaining = summary["remaining"]

    with st.container(border=True):
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("設定予算", f"¥{budget:,}")
        m2.metric("予約＋配置済み概算", f"¥{total_est:,}")
        m3.metric(
            "残り予算",
            f"¥{remaining:,}",
            delta="余裕あり" if remaining >= 0 else f"¥{abs(remaining):,} 超過",
            delta_color="normal" if remaining >= 0 else "inverse",
        )
        m4.metric("未配置Wish概算", f"¥{summary['unassigned_wish_total']:,}")
        if budget > 0:
            ratio = min(1.0, total_est / budget)
            st.progress(ratio, text=f"予算消化率: {round(total_est / budget * 100)}%")

    _render_recommendations_panel(client, trip)

    st.divider()

    render_itinerary_tab(
        client,
        trip,
        on_navigate=on_navigate,
        show_budget_meter=False,
    )
