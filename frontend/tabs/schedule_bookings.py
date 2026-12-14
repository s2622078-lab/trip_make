"""Flexible Date Search (Cheapest Date Simulation) & Categorized Bookings Management."""

from __future__ import annotations

from datetime import date
from typing import Any, Callable

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError

BOOKING_TYPES = ["飛行機", "新幹線", "宿", "食事", "その他"]

BOOKING_CATEGORY_CONFIG: dict[str, dict[str, Any]] = {
    "transport": {
        "label": "🚄 交通",
        "types": ["飛行機", "新幹線"],
        "display_labels": {"飛行機": "飛行機", "新幹線": "新幹線"},
        "placeholder": "例: 羽田→那覇 Peach MM501 / のぞみ15号",
    },
    "lodging": {
        "label": "🏨 宿",
        "types": ["宿"],
        "display_labels": {"宿": "宿"},
        "placeholder": "例: ゲストハウス△△ / ホテル〇〇",
    },
    "food_activity": {
        "label": "🍽️ 食事・アクティビティ",
        "types": ["食事", "その他"],
        "display_labels": {"食事": "食事", "その他": "アクティビティ・その他"},
        "placeholder": "例: 〇〇食堂ディナー / 美ら海水族館チケット",
    },
}

CATEGORY_ORDER = ["transport", "lodging", "food_activity"]


TRANSPORT_TITLE_KEYWORDS = ("バス", "フェリー", "在来線", "電車", "青春18")


def booking_type_to_category(btype: str, title: str = "") -> str:
    """Map an API booking type (and title hint) to one of the 3 UI booking categories."""
    if btype in ("飛行機", "新幹線"):
        return "transport"
    if btype == "その他" and any(kw in title for kw in TRANSPORT_TITLE_KEYWORDS):
        return "transport"
    if btype == "宿":
        return "lodging"
    return "food_activity"


def render_date_search_section(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render flexible date pattern search, price comparison, and date confirmation."""
    trip_id = trip["id"]
    st.caption(
        "期間の幅・泊数・絶対にいたい日を指定すると全日程パターンを自動生成します。"
        "各サイトの検索リンクから実価格を調べ、金額を入力すると最安順にランキング表示されます。"
    )

    with st.expander("探索条件を変更する", expanded=False):
        with st.form(f"edit_search_cond_{trip_id}"):
            c1, c2 = st.columns(2)
            with c1:
                origin = st.text_input("出発地", value=trip["origin"])
                start_w = st.date_input(
                    "出発可能期間の開始日",
                    value=date.fromisoformat(trip["start_window"]),
                )
                nights = st.number_input(
                    "泊数", min_value=1, max_value=60, value=int(trip["nights"])
                )
            with c2:
                destination = st.text_input("目的地", value=trip["destination"])
                end_w = st.date_input(
                    "出発可能期間の終了日",
                    value=date.fromisoformat(trip["end_window"]),
                )
                use_must = st.checkbox(
                    "絶対にいたい日を指定する",
                    value=trip["must_include_date"] is not None,
                )
                must_default = (
                    date.fromisoformat(trip["must_include_date"])
                    if trip["must_include_date"]
                    else start_w
                )
                must_d = st.date_input("絶対にいたい日", value=must_default)

            submitted = st.form_submit_button("条件を更新して再計算", type="primary")
            if submitted:
                if end_w < start_w:
                    st.error("終了日は開始日以降を指定してください。")
                elif use_must and not (start_w <= must_d <= end_w):
                    st.error("絶対にいたい日は期間の幅の中に設定してください。")
                else:
                    try:
                        client.update_trip(
                            trip_id,
                            {
                                "origin": origin,
                                "destination": destination,
                                "start_window": start_w.isoformat(),
                                "end_window": end_w.isoformat(),
                                "nights": int(nights),
                                "must_include_date": must_d.isoformat() if use_must else None,
                                "clear_must_include_date": not use_must,
                            },
                        )
                        st.success("探索条件を更新しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

    try:
        patterns = client.get_date_patterns(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not patterns:
        st.warning(
            "条件に一致する日程パターンがありません。期間の幅や泊数、絶対にいたい日を見直してください。"
        )
        return

    priced_count = sum(1 for p in patterns if p["has_price"])
    st.info(
        f"候補パターン: **{len(patterns)}件**（うち実価格登録済み: **{priced_count}件**）"
        " — 安い日程が上に並びます。"
    )

    for idx, pat in enumerate(patterns):
        start_s = pat["start_date"]
        end_s = pat["end_date"]
        badge = "👑 確定日程" if pat["is_confirmed"] else f"候補 #{idx + 1}"
        price_label = (
            f"合計 ¥{pat['total_cost']:,}"
            if pat["has_price"] and pat["total_cost"] is not None
            else "価格未入力"
        )

        with st.container(border=True):
            top_l, top_r = st.columns([3, 2])
            with top_l:
                st.markdown(
                    f"**{badge}**　|　`{start_s}` 〜 `{end_s}`（{pat['nights']}泊{pat['nights'] + 1}日）"
                )
            with top_r:
                st.markdown(
                    f"<div style='text-align:right; font-weight:700; color:#0F766E;'>{price_label}</div>",
                    unsafe_allow_html=True,
                )

            urls = pat["search_urls"]
            link_cols = st.columns(5)
            link_cols[0].link_button("Google Flights", urls["google_flights"], use_container_width=True)
            link_cols[1].link_button("Skyscanner", urls["skyscanner"], use_container_width=True)
            link_cols[2].link_button("楽天トラベル", urls["rakuten_travel"], use_container_width=True)
            link_cols[3].link_button("じゃらん", urls["jalan"], use_container_width=True)
            link_cols[4].link_button("Google Hotels", urls["google_hotels"], use_container_width=True)

            with st.expander("調べた交通費・宿代を保存 / 日程を確定する", expanded=pat["is_confirmed"]):
                with st.form(f"cand_form_{trip_id}_{start_s}_{end_s}"):
                    fc1, fc2, fc3 = st.columns([1, 1, 2])
                    with fc1:
                        t_cost = st.number_input(
                            "交通費 (円)",
                            min_value=0,
                            step=500,
                            value=int(pat["transport_cost"] or 0),
                            key=f"t_cost_{trip_id}_{start_s}",
                        )
                    with fc2:
                        l_cost = st.number_input(
                            "宿代合計 (円)",
                            min_value=0,
                            step=500,
                            value=int(pat["lodging_cost"] or 0),
                            key=f"l_cost_{trip_id}_{start_s}",
                        )
                    with fc3:
                        memo = st.text_input(
                            "メモ（航空会社・宿名など）",
                            value=pat.get("memo", ""),
                            key=f"c_memo_{trip_id}_{start_s}",
                        )
                    b1, b2 = st.columns(2)
                    save_price = b1.form_submit_button("この金額で保存", use_container_width=True)
                    confirm_btn = b2.form_submit_button(
                        "この日程で確定する" if not pat["is_confirmed"] else "確定中",
                        type="primary",
                        use_container_width=True,
                    )

                    if save_price:
                        try:
                            client.upsert_date_candidate(
                                trip_id,
                                {
                                    "start_date": start_s,
                                    "end_date": end_s,
                                    "transport_cost": int(t_cost),
                                    "lodging_cost": int(l_cost),
                                    "memo": memo,
                                },
                            )
                            st.success("実価格を保存しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

                    if confirm_btn:
                        try:
                            if t_cost > 0 or l_cost > 0 or memo.strip():
                                client.upsert_date_candidate(
                                    trip_id,
                                    {
                                        "start_date": start_s,
                                        "end_date": end_s,
                                        "transport_cost": int(t_cost),
                                        "lodging_cost": int(l_cost),
                                        "memo": memo,
                                    },
                                )
                            client.update_trip(trip_id, {"confirmed_start_date": start_s})
                            st.success(f"日程を {start_s} 〜 {end_s} で確定しました！")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))


def render_categorized_bookings_section(
    client: ApiClient,
    trip: dict[str, Any],
    active_category: str,
    on_select_category: Callable[[str], None],
) -> None:
    """Render booking category tabs (交通 / 宿 / 食事・アクティビティ), email parser, add form, and list."""
    trip_id = trip["id"]
    if active_category not in BOOKING_CATEGORY_CONFIG:
        active_category = "transport"

    try:
        bookings = client.list_bookings(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    grouped: dict[str, list[dict[str, Any]]] = {k: [] for k in CATEGORY_ORDER}
    for b in bookings:
        grouped[booking_type_to_category(b["type"], b["title"])].append(b)

    # Category selector tabs (交通 / 宿 / 食事・アクティビティ)
    cat_cols = st.columns(3)
    for col, cat_key in zip(cat_cols, CATEGORY_ORDER):
        cfg = BOOKING_CATEGORY_CONFIG[cat_key]
        cat_items = grouped[cat_key]
        cat_total = sum(b["cost"] for b in cat_items)
        btn_type = "primary" if active_category == cat_key else "secondary"
        btn_label = f"{cfg['label']} ({len(cat_items)}件 / ¥{cat_total:,})"
        if col.button(
            btn_label,
            key=f"booking_cat_btn_{cat_key}",
            type=btn_type,
            use_container_width=True,
        ):
            on_select_category(cat_key)

    parse_msg_key = f"booking_parse_msg_{trip_id}"
    if parse_msg_key in st.session_state:
        st.success(st.session_state.pop(parse_msg_key))

   

    cat_cfg = BOOKING_CATEGORY_CONFIG[active_category]
    allowed_types: list[str] = cat_cfg["types"]
    display_labels: dict[str, str] = cat_cfg["display_labels"]

    total_days = int(trip["nights"]) + 1
    day_options: list[int | None] = [None] + list(range(1, total_days + 1))
    default_b_date = (
        date.fromisoformat(trip["confirmed_start_date"])
        if trip["confirmed_start_date"]
        else date.fromisoformat(trip["start_window"])
    )

    type_key = f"b_type_{trip_id}_{active_category}"
    title_key = f"b_title_{trip_id}_{active_category}"
    cost_key = f"b_cost_{trip_id}_{active_category}"
    url_key = f"b_url_{trip_id}_{active_category}"
    day_key = f"b_day_{trip_id}_{active_category}"
    use_date_key = f"b_use_date_{trip_id}_{active_category}"
    date_key = f"b_date_{trip_id}_{active_category}"
    memo_key = f"b_memo_{trip_id}_{active_category}"
    reset_key = f"booking_reset_{trip_id}_{active_category}"

    if st.session_state.pop(reset_key, False):
        st.session_state[title_key] = ""
        st.session_state[cost_key] = 0
        st.session_state[url_key] = ""
        st.session_state[day_key] = None
        st.session_state[use_date_key] = False
        st.session_state[date_key] = default_b_date
        st.session_state[memo_key] = ""

    if st.session_state.get(type_key) not in allowed_types:
        st.session_state[type_key] = allowed_types[0]
    st.session_state.setdefault(title_key, "")
    st.session_state.setdefault(cost_key, 0)
    st.session_state.setdefault(url_key, "")
    st.session_state.setdefault(day_key, None)
    st.session_state.setdefault(use_date_key, False)
    st.session_state.setdefault(date_key, default_b_date)
    st.session_state.setdefault(memo_key, "")


def render_schedule_bookings_tab(client: ApiClient, trip: dict[str, Any]) -> None:
    """Backward-compatible wrapper rendering both date search and categorized bookings."""
    st.subheader("1. 柔軟な日程探索（最安日シミュレーション）")
    render_date_search_section(client, trip)

    st.divider()
    st.subheader("2. 予約管理（交通 / 宿 / 食事・アクティビティ）")
    st.session_state.setdefault("booking_category", "transport")

    def _select_cat(cat_key: str) -> None:
        st.session_state["booking_category"] = cat_key
        st.rerun()

    render_categorized_bookings_section(
        client,
        trip,
        active_category=st.session_state["booking_category"],
        on_select_category=_select_cat,
    )
