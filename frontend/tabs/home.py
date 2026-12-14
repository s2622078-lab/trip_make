"""Home / Dashboard page: quick plan, wishlist widget, compact summary, and Japan map."""

from __future__ import annotations

import html
from datetime import date, timedelta
from typing import Any, Callable

import streamlit as st
import streamlit.components.v1 as components

from frontend.api_client import ApiClient, ApiClientError
from frontend.japan_map import render_japan_map_html

CATEGORIES = ["場所", "食", "体験", "宿"]
BUDGET_TIERS = ["無料", "安い", "高め"]
TIER_COLORS = {
    "無料": "#10B981",
    "安い": "#3B82F6",
    "高め": "#F59E0B",
}


def _booking_belongs_to_day(
    booking: dict[str, Any], day_num: int, confirmed_start: date | None
) -> bool:
    if booking["day_number"] == day_num:
        return True
    if booking["day_number"] is None and confirmed_start and booking["date"]:
        target = (confirmed_start + timedelta(days=day_num - 1)).isoformat()
        return booking["date"] == target
    return False


def _render_plan_section(
    client: ApiClient,
    trip: dict[str, Any] | None,
    wish_items: list[dict[str, Any]],
    bookings: list[dict[str, Any]],
    summary: dict[str, Any] | None,
    on_navigate: Callable[[str], None],
) -> None:
    with st.container(border=True):
        h_left, h_right = st.columns([3.5, 1.2])
        with h_left:
            st.markdown("### 🗂️ 計画")
            if trip is not None:
                route_txt = f"{trip['origin'] or '出発地未定'} → {trip['destination'] or '目的地未定'}"
                if trip["confirmed_start_date"]:
                    c_start = date.fromisoformat(trip["confirmed_start_date"])
                    c_end = c_start + timedelta(days=int(trip["nights"]))
                    date_txt = f"{c_start.isoformat()} 〜 {c_end.isoformat()}（確定）"
                else:
                    date_txt = f"{trip['start_window']} 〜 {trip['end_window']}（未確定）"
                st.caption(f"{route_txt}　|　{date_txt}　|　思ったことを軽くメモして日程に放り込めます")
            else:
                st.caption("まずは旅行を1つ作って、予定やウィッシュリストを気軽にメモしましょう。")

        with h_right:
            if st.button(
                "計画ページへ →",
                key="home_go_plan_btn",
                type="primary",
                use_container_width=True,
            ):
                on_navigate("plan")

        if trip is None:
            today = date.today()
            with st.form("home_quick_create_trip_form", clear_on_submit=True):
                c_title, c_dest, c_nights, c_btn = st.columns([2.5, 1.6, 0.9, 1.2])
                q_title = c_title.text_input(
                    "旅行タイトル",
                    placeholder="旅行タイトル（例: 秋の京都ゆる旅）",
                    label_visibility="collapsed",
                    key="home_quick_trip_title",
                )
                q_dest = c_dest.text_input(
                    "目的地",
                    placeholder="目的地（例: 京都）",
                    label_visibility="collapsed",
                    key="home_quick_trip_dest",
                )
                q_nights = c_nights.number_input(
                    "泊数",
                    min_value=1,
                    max_value=60,
                    value=2,
                    label_visibility="collapsed",
                    key="home_quick_trip_nights",
                )
                submitted = c_btn.form_submit_button(
                    "計画をはじめる", type="primary", use_container_width=True
                )
                if submitted:
                    if not q_title.strip():
                        st.error("旅行タイトルを入力してください。")
                    else:
                        try:
                            created = client.create_trip(
                                {
                                    "title": q_title.strip(),
                                    "origin": "",
                                    "destination": q_dest.strip(),
                                    "start_window": (today + timedelta(days=14)).isoformat(),
                                    "end_window": (today + timedelta(days=28)).isoformat(),
                                    "nights": int(q_nights),
                                    "must_include_date": None,
                                    "budget": 50000,
                                }
                            )
                            st.session_state["selected_trip_id"] = created["id"]
                            st.toast("旅行を作成しました！")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))
            return

        trip_id = trip["id"]
        total_days = int(trip["nights"]) + 1
        day_options: list[int | None] = list(range(1, total_days + 1)) + [None]

        with st.form(f"home_quick_plan_form_{trip_id}", clear_on_submit=True):
            c_txt, c_day, c_cat, c_add = st.columns([3.2, 1.1, 1.0, 1.0])
            q_text = c_txt.text_input(
                "予定を軽く書く",
                placeholder="軽く予定メモを書く（例: 清水寺へ行く / 夜はラーメン）",
                label_visibility="collapsed",
                key=f"home_quick_plan_text_{trip_id}",
            )
            q_day = c_day.selectbox(
                "日",
                options=day_options,
                format_func=lambda d: "未定" if d is None else f"{d}日目",
                label_visibility="collapsed",
                key=f"home_quick_plan_day_{trip_id}",
            )
            q_cat = c_cat.selectbox(
                "カテゴリ",
                options=CATEGORIES,
                label_visibility="collapsed",
                key=f"home_quick_plan_cat_{trip_id}",
            )
            submitted = c_add.form_submit_button(
                "＋ 追加", type="primary", use_container_width=True
            )
            if submitted:
                if not q_text.strip():
                    st.warning("予定メモを入力してください。")
                else:
                    try:
                        client.create_wish_item(
                            trip_id,
                            {
                                "name": q_text.strip(),
                                "category": q_cat,
                                "budget_tier": "安い",
                                "area": "",
                                "estimated_cost": 0,
                                "url": "",
                                "assigned_day": q_day,
                                "memo": "",
                            },
                        )
                        day_lbl = "未定" if q_day is None else f"{q_day}日目"
                        st.toast(f"「{q_text.strip()}」を{day_lbl}に追加しました")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

        confirmed_start = (
            date.fromisoformat(trip["confirmed_start_date"])
            if trip["confirmed_start_date"]
            else None
        )
        if summary is not None:
            rem = summary["remaining"]
            rem_color = "#0F766E" if rem >= 0 else "#DC2626"
            st.markdown(
                f"<div style='font-size:13px; color:#475569; margin-bottom:6px;'>"
                f"残り予算目安: <strong style='color:{rem_color};'>¥{rem:,}</strong>"
                f"（設定予算 ¥{summary['budget']:,}）</div>",
                unsafe_allow_html=True,
            )

        for start_idx in range(1, total_days + 1, 4):
            chunk = list(range(start_idx, min(start_idx + 4, total_days + 1)))
            cols = st.columns(len(chunk))
            for col, d_num in zip(cols, chunk):
                day_wishes = [w for w in wish_items if w["assigned_day"] == d_num]
                day_bookings = [
                    b for b in bookings if _booking_belongs_to_day(b, d_num, confirmed_start)
                ]
                entries = [f"🎫 {b['title']}" for b in day_bookings] + [
                    w["name"] for w in day_wishes
                ]
                with col:
                    with st.container(border=True):
                        date_str = ""
                        if confirmed_start is not None:
                            date_str = f" ({(confirmed_start + timedelta(days=d_num - 1)).strftime('%m/%d')})"
                        st.markdown(f"**{d_num}日目{date_str}**")
                        if not entries:
                            st.caption("未定")
                        else:
                            for entry in entries[:3]:
                                st.caption(f"• {entry}")
                            if len(entries) > 3:
                                st.caption(f"ほか {len(entries) - 3} 件")


def _render_wishlist_section(
    client: ApiClient,
    trip: dict[str, Any] | None,
    wish_items: list[dict[str, Any]],
    on_navigate: Callable[[str], None],
) -> None:
    with st.container(border=True):
        h_left, h_right = st.columns([3.5, 1.2])
        with h_left:
            st.markdown("### ✨ ウィッシュリスト")
        with h_right:
            if st.button(
                "ウィッシュリストへ →",
                key="home_go_wishlist_btn",
                type="primary",
                use_container_width=True,
            ):
                on_navigate("wishlist")

        if trip is None:
            m1, m2, m3 = st.columns(3)
            m1.metric("ストック総数", "0件")
            m2.metric("未定", "0件")
            m3.metric("配置済み", "0件")
            st.caption("旅行を作成すると、行きたい場所やグルメをウィッシュリストにストックできます。")
            return

        trip_id = trip["id"]
        total_days = int(trip["nights"]) + 1
        unassigned = [w for w in wish_items if w["assigned_day"] is None]
        assigned = [w for w in wish_items if w["assigned_day"] is not None]
        cat_counts = {c: sum(1 for w in wish_items if w["category"] == c) for c in CATEGORIES}

        s1, s2, s3, s4 = st.columns(4)
        s1.metric("総数", f"{len(wish_items)}件")
        s2.metric("未定", f"{len(unassigned)}件")
        s3.metric("配置済み", f"{len(assigned)}件")
        s4.markdown(
            f"<div style='font-size:12px; color:#475569; padding-top:8px;'>"
            f"📍場所 {cat_counts['場所']} / 🍽️食 {cat_counts['食']}<br/>"
            f"🎟️体験 {cat_counts['体験']} / 🏨宿 {cat_counts['宿']}"
            f"</div>",
            unsafe_allow_html=True,
        )

        w_left, w_right = st.columns([1.25, 1.95], gap="medium")
        with w_left:
            with st.form(f"home_quick_wish_form_{trip_id}", clear_on_submit=True):
                st.caption("サッと追加（URL貼付もOK）")
                raw_input = st.text_input(
                    "スポット名 or 共有URL",
                    placeholder="例: 〇〇食堂 / GoogleマップURL",
                    label_visibility="collapsed",
                    key=f"home_quick_wish_input_{trip_id}",
                )
                fc1, fc2 = st.columns(2)
                w_cat = fc1.selectbox(
                    "カテゴリ",
                    options=CATEGORIES,
                    key=f"home_quick_wish_cat_{trip_id}",
                )
                w_tier = fc2.selectbox(
                    "予算感",
                    options=BUDGET_TIERS,
                    index=1,
                    key=f"home_quick_wish_tier_{trip_id}",
                )
                if st.form_submit_button("✨ サッと追加", use_container_width=True):
                    raw = raw_input.strip()
                    if not raw:
                        st.warning("スポット名またはURLを入力してください。")
                    else:
                        try:
                            name = raw
                            url = ""
                            area = ""
                            if "http://" in raw or "https://" in raw:
                                parsed = client.parse_wish_url(raw)
                                name = (parsed.get("name") or "").strip() or raw
                                url = parsed.get("url", "")
                                area = parsed.get("area", "")
                            client.create_wish_item(
                                trip_id,
                                {
                                    "name": name,
                                    "category": w_cat,
                                    "budget_tier": w_tier,
                                    "area": area,
                                    "estimated_cost": 0,
                                    "url": url,
                                    "assigned_day": None,
                                    "memo": "",
                                },
                            )
                            st.toast(f"「{name}」をウィッシュリストに追加しました")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

        with w_right:
            preview_items = (unassigned + assigned)[:4]
            if not preview_items:
                st.info("まだウィッシュリストは空です。左のフォームから追加できます。")
            else:
                for item in preview_items:
                    tier_color = TIER_COLORS.get(item["budget_tier"], "#64748B")
                    area_txt = item["area"] or "エリア未定"
                    cost_txt = f"¥{item['estimated_cost']:,}"
                    with st.container(border=True):
                        c_info, c_act = st.columns([2.3, 1.5])
                        with c_info:
                            safe_cat = html.escape(item["category"])
                            safe_name = html.escape(item["name"])
                            safe_tier = html.escape(item["budget_tier"])
                            st.markdown(
                                f"**[{safe_cat}] {safe_name}** "
                                f"<span style='background:{tier_color};color:#fff;"
                                f"padding:1px 7px;border-radius:999px;font-size:11px;'>"
                                f"{safe_tier}</span>",
                                unsafe_allow_html=True,
                            )
                            st.caption(f"📍 {area_txt} | 概算 {cost_txt}")

                        with c_act:
                            if item["assigned_day"] is None:
                                dc1, dc2 = st.columns([1.3, 1.0])
                                sel_day = dc1.selectbox(
                                    "日",
                                    options=list(range(1, total_days + 1)),
                                    format_func=lambda d: f"{d}日目",
                                    key=f"home_wish_day_{item['id']}",
                                    label_visibility="collapsed",
                                )
                                if dc2.button(
                                    "配置",
                                    key=f"home_wish_assign_{item['id']}",
                                    use_container_width=True,
                                ):
                                    try:
                                        client.update_wish_item(
                                            item["id"], {"assigned_day": sel_day}
                                        )
                                        st.rerun()
                                    except ApiClientError as exc:
                                        st.error(str(exc))
                            else:
                                st.markdown(
                                    f"<div style='text-align:right; font-size:13px; "
                                    f"color:#0F766E; font-weight:600; padding-top:6px;'>"
                                    f"✓ {item['assigned_day']}日目</div>",
                                    unsafe_allow_html=True,
                                )

                if len(wish_items) > 4:
                    st.caption(f"ほか {len(wish_items) - 4} 件あります")


def _render_summary_and_map_section(
    client: ApiClient,
    trip: dict[str, Any] | None,
    bookings: list[dict[str, Any]],
    photos: list[dict[str, Any]],
    summary: dict[str, Any] | None,
    prefectures: list[dict[str, Any]],
    all_visited: list[dict[str, Any]],
    trip_visited: list[dict[str, Any]],
    on_navigate: Callable[[str], None],
) -> None:
    col_sum, col_map = st.columns([1.05, 1.25], gap="medium")

    with col_sum:
        with st.container(border=True):
            h_left, h_right = st.columns([2.6, 1.4])
            with h_left:
                st.markdown("### 🗺️ まとめ")
            with h_right:
                if st.button(
                    "まとめへ →",
                    key="home_go_summary_btn",
                    type="primary",
                    use_container_width=True,
                ):
                    on_navigate("summary")

            if trip is None:
                visited_codes = {v["region_code"] for v in all_visited}
                m1, m2, m3 = st.columns(3)
                m1.metric("写真", "0枚")
                m2.metric("予約", "0件")
                m3.metric("訪問地域", f"{len(visited_codes)} / 47")
                st.caption("旅行を作成すると、予算消化率・写真プレビュー・訪問地域のまとめをここで確認できます。")
            else:
                assert summary is not None
                budget = summary["budget"]
                total_est = summary["total_estimated"]
                remaining = summary["remaining"]
                trip_codes = {v["region_code"] for v in trip_visited}

                r1c1, r1c2 = st.columns(2)
                r1c1.metric("概算合計", f"¥{total_est:,}", f"予算 ¥{budget:,}")
                r1c2.metric("残り予算", f"¥{remaining:,}")

                r2c1, r2c2 = st.columns(2)
                r2c1.metric("予約 / 写真", f"{len(bookings)}件 / {len(photos)}枚")
                r2c2.metric("この旅の訪問地域", f"{len(trip_codes)} / 47")

                if budget > 0:
                    ratio = min(1.0, total_est / budget)
                    st.progress(ratio, text=f"予算消化率: {round(total_est / budget * 100)}%")

                st.markdown("**📷 写真プレビュー**")
                if not photos:
                    st.caption("写真はまだアップロードされていません。")
                else:
                    preview_photos = photos[:4]
                    p_cols = st.columns(2)
                    for idx, ph in enumerate(preview_photos):
                        with p_cols[idx % 2]:
                            try:
                                img_bytes = client.fetch_photo_bytes(ph["image_url"])
                                st.image(img_bytes, use_container_width=True)
                            except ApiClientError:
                                st.caption(ph["original_filename"])

                st.markdown("**📍 この旅で記録した地域**")
                if not trip_visited:
                    st.caption("まだ記録がありません（写真Exifまたはまとめページから記録できます）")
                else:
                    unique_names = list(dict.fromkeys(v["region_name"] for v in trip_visited))
                    badges = " ".join(
                        f"<span style='background:#E0F2FE;color:#0369A1;padding:2px 8px;"
                        f"border-radius:999px;font-size:12px;margin-right:4px;'>"
                        f"{html.escape(name)}</span>"
                        for name in unique_names
                    )
                    st.markdown(badges, unsafe_allow_html=True)

    with col_map:
        with st.container(border=True):
            st.markdown("### 🗾 白地図")
            if trip is not None:
                trip_id = trip["id"]
                scope = st.radio(
                    "表示範囲",
                    ["全旅行の累計", "この旅行のみ"],
                    horizontal=True,
                    label_visibility="collapsed",
                    key=f"home_map_scope_{trip_id}",
                )
                shown_visited = all_visited if scope == "全旅行の累計" else trip_visited
            else:
                shown_visited = all_visited

            map_html = render_japan_map_html(shown_visited, prefectures, compact=True)
            components.html(map_html, height=520, scrolling=False)


def render_home_page(
    client: ApiClient,
    trip: dict[str, Any] | None,
    on_navigate: Callable[[str], None],
) -> None:
    """Render the top-level Home dashboard page."""
    try:
        prefectures = client.list_prefectures()
        all_visited = client.list_visited_regions()
        if trip is not None:
            trip_id = trip["id"]
            wish_items = client.list_wish_items(trip_id)
            bookings = client.list_bookings(trip_id)
            photos = client.list_photos(trip_id)
            summary = client.get_summary(trip_id)
            trip_visited = client.list_visited_regions(trip_id=trip_id)
        else:
            wish_items = []
            bookings = []
            photos = []
            summary = None
            trip_visited = []
    except ApiClientError as exc:
        st.error(str(exc))
        return

    _render_plan_section(client, trip, wish_items, bookings, summary, on_navigate)
    _render_wishlist_section(client, trip, wish_items, on_navigate)
    _render_summary_and_map_section(
        client=client,
        trip=trip,
        bookings=bookings,
        photos=photos,
        summary=summary,
        prefectures=prefectures,
        all_visited=all_visited,
        trip_visited=trip_visited,
        on_navigate=on_navigate,
    )
