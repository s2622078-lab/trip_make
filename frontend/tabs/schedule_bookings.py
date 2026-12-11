"""Tab 1: Flexible Date Search (Cheapest Date Simulation) & Bookings Management."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError

BOOKING_TYPES = ["飛行機", "新幹線", "宿", "食事", "その他"]


def render_schedule_bookings_tab(client: ApiClient, trip: dict[str, Any]) -> None:
    trip_id = trip["id"]
    st.subheader("1. 柔軟な日程探索（最安日シミュレーション）")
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
    else:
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
                                client.update_trip(
                                    trip_id, {"confirmed_start_date": start_s}
                                )
                                st.success(f"日程を {start_s} 〜 {end_s} で確定しました！")
                                st.rerun()
                            except ApiClientError as exc:
                                st.error(str(exc))

    st.divider()
    st.subheader("2. 予約管理（メール・URL貼り付け自動登録）")

    parse_key_prefix = f"booking_prefill_{trip_id}"
    if parse_key_prefix not in st.session_state:
        st.session_state[parse_key_prefix] = {
            "type": "その他",
            "title": "",
            "cost": 0,
            "booking_url": "",
            "date": None,
            "memo": "",
        }

    with st.container(border=True):
        raw_paste = st.text_area(
            "予約確認メールの本文や予約URLをそのまま貼り付け",
            placeholder="例:\nホテル名: ゲストハウス〇〇\nチェックイン: 2026/09/03\n合計: ¥9,800\nhttps://travel.rakuten.co.jp/...",
            height=110,
            key=f"raw_booking_paste_{trip_id}",
        )
        if st.button("テキスト / URLから自動読み取り", key=f"parse_booking_btn_{trip_id}"):
            if not raw_paste.strip():
                st.warning("貼り付け欄が空です。")
            else:
                try:
                    parsed = client.parse_booking(raw_paste)
                    st.session_state[parse_key_prefix] = {
                        "type": parsed["type"],
                        "title": parsed["title"],
                        "cost": int(parsed["cost"] or 0),
                        "booking_url": parsed.get("booking_url", ""),
                        "date": parsed.get("date"),
                        "memo": parsed.get("memo", ""),
                    }
                    # Sync widget keys so form updates immediately
                    st.session_state[f"b_type_{trip_id}"] = parsed["type"]
                    st.session_state[f"b_title_{trip_id}"] = parsed["title"]
                    st.session_state[f"b_cost_{trip_id}"] = int(parsed["cost"] or 0)
                    st.session_state[f"b_url_{trip_id}"] = parsed.get("booking_url", "")
                    st.session_state[f"b_memo_{trip_id}"] = parsed.get("memo", "")
                    if parsed.get("date"):
                        try:
                            st.session_state[f"b_use_date_{trip_id}"] = True
                            st.session_state[f"b_date_{trip_id}"] = date.fromisoformat(parsed["date"])
                        except ValueError:
                            pass
                    st.success("予約情報を抽出しました。下のフォームで確認して登録してください。")
                except ApiClientError as exc:
                    st.error(str(exc))

    prefill = st.session_state[parse_key_prefix]
    total_days = int(trip["nights"]) + 1
    day_options = [None] + list(range(1, total_days + 1))

    with st.form(f"create_booking_form_{trip_id}"):
        r1c1, r1c2, r1c3 = st.columns([1, 2, 1])
        b_type = r1c1.selectbox(
            "種別",
            options=BOOKING_TYPES,
            index=BOOKING_TYPES.index(prefill["type"]) if prefill["type"] in BOOKING_TYPES else 4,
            key=f"b_type_{trip_id}",
        )
        b_title = r1c2.text_input(
            "予約タイトル*",
            value=prefill["title"],
            placeholder="例: 羽田→那覇 Peach MM501 / ゲストハウス△△",
            key=f"b_title_{trip_id}",
        )
        b_cost = r1c3.number_input(
            "金額 (円)",
            min_value=0,
            step=100,
            value=int(prefill["cost"]),
            key=f"b_cost_{trip_id}",
        )

        r2c1, r2c2, r2c3 = st.columns([2, 1, 1])
        b_url = r2c1.text_input(
            "予約URL",
            value=prefill["booking_url"],
            key=f"b_url_{trip_id}",
        )
        b_day = r2c2.selectbox(
            "紐付ける日程",
            options=day_options,
            format_func=lambda d: "指定なし" if d is None else f"{d}日目",
            key=f"b_day_{trip_id}",
        )
        with r2c3:
            b_use_date = st.checkbox("日付を指定", value=prefill["date"] is not None, key=f"b_use_date_{trip_id}")
            default_b_date = (
                date.fromisoformat(prefill["date"])
                if prefill["date"]
                else (
                    date.fromisoformat(trip["confirmed_start_date"])
                    if trip["confirmed_start_date"]
                    else date.fromisoformat(trip["start_window"])
                )
            )
            b_date = st.date_input("利用日", value=default_b_date, key=f"b_date_{trip_id}")

        b_memo = st.text_area("メモ", value=prefill["memo"], height=70, key=f"b_memo_{trip_id}")
        if st.form_submit_button("予約を登録する", type="primary"):
            if not b_title.strip():
                st.error("予約タイトルを入力してください。")
            else:
                try:
                    client.create_booking(
                        trip_id,
                        {
                            "type": b_type,
                            "title": b_title.strip(),
                            "cost": int(b_cost),
                            "booking_url": b_url.strip(),
                            "memo": b_memo.strip(),
                            "date": b_date.isoformat() if b_use_date else None,
                            "day_number": b_day,
                        },
                    )
                    st.success("予約を登録しました。")
                    st.rerun()
                except ApiClientError as exc:
                    st.error(str(exc))

    try:
        bookings = client.list_bookings(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not bookings:
        st.caption("まだ予約が登録されていません。")
    else:
        total_b = sum(b["cost"] for b in bookings)
        st.markdown(f"**登録済みの予約（{len(bookings)}件 / 合計 ¥{total_b:,}）**")
        for b in bookings:
            with st.container(border=True):
                c1, c2, c3 = st.columns([4, 2, 1])
                day_tag = f"{b['day_number']}日目" if b["day_number"] else "日程未割当"
                date_tag = b["date"] or "日付未設定"
                c1.markdown(
                    f"**[{b['type']}] {b['title']}**\n\n"
                    f"📅 {date_tag}　|　🗂️ {day_tag}"
                )
                if b["memo"]:
                    c1.caption(b["memo"])
                c2.markdown(f"**¥{b['cost']:,}**")
                if b["booking_url"]:
                    c2.link_button("予約ページ", b["booking_url"])
                if c3.button("削除", key=f"del_booking_{b['id']}"):
                    try:
                        client.delete_booking(b["id"])
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))
