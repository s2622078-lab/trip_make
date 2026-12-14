"""Home / Dashboard page: 計画 & Wish navigation buttons, まとめ archive list, and Japan map."""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

import streamlit as st
import streamlit.components.v1 as components

from frontend.api_client import ApiClient, ApiClientError
from frontend.japan_map import render_japan_map_html
from frontend.tabs.dialogs import open_delete_trip_dialog
from frontend.tabs.summary import format_trip_archive_label


def _render_summary_and_map_section(
    client: ApiClient,
    trip: dict[str, Any] | None,
    trips: list[dict[str, Any]],
    bookings: list[dict[str, Any]],
    photos: list[dict[str, Any]],
    summary: dict[str, Any] | None,
    prefectures: list[dict[str, Any]],
    all_visited: list[dict[str, Any]],
    trip_visited: list[dict[str, Any]],
    on_navigate: Callable[..., None],
) -> None:
    col_sum, col_map = st.columns([1.05, 1.25], gap="medium")

    with col_sum:
        with st.container(border=True):
            h_left, h_right = st.columns([2.5, 1.5])
            with h_left:
                st.markdown("### まとめ")
            with h_right:
                if st.button(
                    "まとめ一覧へ →",
                    key="home_go_summary_btn",
                    type="primary",
                    use_container_width=True,
                ):
                    on_navigate("summary", clear_summary_trip=True)

            if not trips:
                visited_codes = {v["region_code"] for v in all_visited}
                m1, m2, m3 = st.columns(3)
                m1.metric("写真", "0枚")
                m2.metric("予約", "0件")
                m3.metric("訪問地域", f"{len(visited_codes)} / 47")
                st.caption("旅行を作成すると、まとめ一覧（編集）や写真プレビューをここで確認できます。")
            else:
                # Compact trip archive list (9/3 山口 [編集] [削除])
                for t in trips[:4]:
                    tid = t["id"]
                    label = format_trip_archive_label(t)
                    row_l, row_edit, row_del = st.columns([2.4, 0.9, 0.9])
                    row_l.markdown(f"**{label}**")
                    if row_edit.button(
                        "編集",
                        key=f"home_summary_edit_{tid}",
                        use_container_width=True,
                    ):
                        on_navigate("summary", summary_trip_id=tid)
                    if row_del.button(
                        "削除",
                        key=f"home_trip_delete_{tid}",
                        use_container_width=True,
                    ):
                        open_delete_trip_dialog(client, t, on_deleted=st.rerun)
                if len(trips) > 4:
                    st.caption(f"ほか {len(trips) - 4} 件の旅行があります")

                if trip is not None and summary is not None:
                    st.divider()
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

                    if photos:
                        st.markdown("**写真プレビュー**")
                        preview_photos = photos[:4]
                        p_cols = st.columns(2)
                        for idx, ph in enumerate(preview_photos):
                            with p_cols[idx % 2]:
                                try:
                                    img_bytes = client.fetch_photo_bytes(ph["image_url"])
                                    st.image(img_bytes, use_container_width=True)
                                except ApiClientError:
                                    st.caption(ph["original_filename"])

    with col_map:
        with st.container(border=True):
            st.markdown("### 白地図")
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


def _render_trip_edit_panel(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render an inline trip settings editor toggled by the Home edit button."""
    trip_id = trip["id"]
    with st.container(border=True):
        st.markdown(f"**「{trip['title']}」の編集**")
        with st.form(f"home_edit_trip_form_{trip_id}"):
            title = st.text_input("旅行タイトル*", value=trip["title"], key=f"home_ed_title_{trip_id}")
            c1, c2 = st.columns(2)
            origin = c1.text_input("出発地", value=trip["origin"], key=f"home_ed_origin_{trip_id}")
            destination = c2.text_input(
                "目的地", value=trip["destination"], key=f"home_ed_dest_{trip_id}"
            )

            d1, d2 = st.columns(2)
            start_w = d1.date_input(
                "出発可能期間（開始）",
                value=date.fromisoformat(trip["start_window"]),
                key=f"home_ed_start_{trip_id}",
            )
            end_w = d2.date_input(
                "出発可能期間（終了）",
                value=date.fromisoformat(trip["end_window"]),
                key=f"home_ed_end_{trip_id}",
            )

            n1, n2 = st.columns(2)
            nights = n1.number_input(
                "泊数",
                min_value=1,
                max_value=60,
                value=int(trip["nights"]),
                key=f"home_ed_nights_{trip_id}",
            )
            budget = n2.number_input(
                "総予算 (円)",
                min_value=0,
                step=5000,
                value=int(trip["budget"]),
                key=f"home_ed_budget_{trip_id}",
            )

            use_must = st.checkbox(
                "絶対にいたい日を指定する",
                value=trip["must_include_date"] is not None,
                key=f"home_ed_use_must_{trip_id}",
            )
            must_default = (
                date.fromisoformat(trip["must_include_date"])
                if trip["must_include_date"]
                else start_w
            )
            must_date = st.date_input(
                "絶対にいたい日", value=must_default, key=f"home_ed_must_{trip_id}"
            )

            b_save, b_close = st.columns(2)
            saved = b_save.form_submit_button("保存する", type="primary", use_container_width=True)
            closed = b_close.form_submit_button("閉じる", use_container_width=True)

            if closed:
                st.session_state["home_show_trip_edit"] = False
                st.rerun()

            if saved:
                if not title.strip():
                    st.error("旅行タイトルを入力してください。")
                elif end_w < start_w:
                    st.error("終了日は開始日以降にしてください。")
                elif use_must and not (start_w <= must_date <= end_w):
                    st.error("絶対にいたい日は出発可能期間内に設定してください。")
                else:
                    try:
                        client.update_trip(
                            trip_id,
                            {
                                "title": title.strip(),
                                "origin": origin.strip(),
                                "destination": destination.strip(),
                                "start_window": start_w.isoformat(),
                                "end_window": end_w.isoformat(),
                                "nights": int(nights),
                                "must_include_date": must_date.isoformat() if use_must else None,
                                "clear_must_include_date": not use_must,
                                "budget": int(budget),
                            },
                        )
                        st.session_state["home_show_trip_edit"] = False
                        st.toast("旅行情報を更新しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))


def render_home_page(
    client: ApiClient,
    trip: dict[str, Any] | None,
    trips: list[dict[str, Any]],
    on_navigate: Callable[..., None],
) -> None:
    """Render the top-level Home dashboard page."""
    if trip is not None:
        status_options = ["計画中", "旅行中", "完了済み"]
        cur_status = trip.get("status") or "計画中"
        if cur_status not in status_options:
            cur_status = "計画中"

        def _on_home_status_change(trip_id: int) -> None:
            new_val = st.session_state[f"home_trip_status_{trip_id}"]
            try:
                client.update_trip(trip_id, {"status": new_val})
                st.session_state[f"sidebar_trip_status_{trip_id}"] = new_val
                st.toast(f"ステータスを「{new_val}」に変更しました。")
            except ApiClientError as exc:
                st.error(str(exc))

        if cur_status == "完了済み":
            _, status_col, clear_col, edit_col, del_col = st.columns([1.0, 1.3, 0.6, 1.0, 1.0])
            if clear_col.button(
                "閉じる",
                key="home_clear_completed_trip_btn",
                use_container_width=True,
            ):
                st.session_state.pop("selected_trip_id", None)
                st.query_params.pop("trip", None)
                st.session_state["home_show_trip_edit"] = False
                st.rerun()
        else:
            _, status_col, edit_col, del_col = st.columns([1.8, 1.4, 1.0, 1.0])
        status_col.selectbox(
            "旅行ステータス",
            options=status_options,
            index=status_options.index(cur_status),
            key=f"home_trip_status_{trip['id']}",
            label_visibility="collapsed",
            on_change=_on_home_status_change,
            args=(trip["id"],),
        )

        if edit_col.button(
            "旅行を編集",
            key="home_edit_trip_btn",
            use_container_width=True,
        ):
            st.session_state["home_show_trip_edit"] = not st.session_state.get(
                "home_show_trip_edit", False
            )
            st.rerun()

        if del_col.button(
            "旅行を削除",
            key="home_delete_active_trip_btn",
            use_container_width=True,
        ):
            def _after_active_del() -> None:
                st.session_state["home_show_trip_edit"] = False
                st.rerun()

            open_delete_trip_dialog(client, trip, on_deleted=_after_active_del)

        if st.session_state.get("home_show_trip_edit", False):
            _render_trip_edit_panel(client, trip)
    st.markdown(
        """
        <style>
          .st-key-home_go_plan_btn button,
          .st-key-home_go_wishlist_btn button {
            min-height: 112px;
            border-radius: 16px;
            padding: 20px 24px;
            background-color: #FFFFFF !important;
            border: 2px solid #0F766E !important;
            color: #0F766E !important;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
            transition: transform 0.12s ease, box-shadow 0.12s ease, background-color 0.12s ease;
          }
          .st-key-home_go_plan_btn button:hover,
          .st-key-home_go_wishlist_btn button:hover {
            transform: translateY(-2px);
            background-color: #F0FDF4 !important;
            border-color: #0D9488 !important;
            box-shadow: 0 6px 16px rgba(15, 23, 42, 0.10);
          }
          .st-key-home_go_plan_btn button p,
          .st-key-home_go_wishlist_btn button p {
            font-size: 1.45rem !important;
            font-weight: 700 !important;
            color: #0F766E !important;
            margin: 0;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )

    col_plan, col_wish = st.columns(2, gap="medium")
    with col_plan:
        if st.button(
            "計画",
            key="home_go_plan_btn",
            type="secondary",
            use_container_width=True,
        ):
            on_navigate("plan")

    with col_wish:
        if st.button(
            "Wish",
            key="home_go_wishlist_btn",
            type="secondary",
            use_container_width=True,
        ):
            on_navigate("wishlist")

    st.markdown("<div style='height: 6px;'></div>", unsafe_allow_html=True)

    try:
        prefectures = client.list_prefectures()
        all_visited = client.list_visited_regions()
        if trip is not None:
            trip_id = trip["id"]
            bookings = client.list_bookings(trip_id)
            photos = client.list_photos(trip_id)
            summary = client.get_summary(trip_id)
            trip_visited = client.list_visited_regions(trip_id=trip_id)
        else:
            bookings = []
            photos = []
            summary = None
            trip_visited = []
    except ApiClientError as exc:
        st.error(str(exc))
        return

    _render_summary_and_map_section(
        client=client,
        trip=trip,
        trips=trips,
        bookings=bookings,
        photos=photos,
        summary=summary,
        prefectures=prefectures,
        all_visited=all_visited,
        trip_visited=trip_visited,
        on_navigate=on_navigate,
    )
