"""Plan Page: Bookings (交通 / 宿 / 食事・アクティビティ), Route Flow (動線), and Wish bridge."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Callable

import streamlit as st

from backend.services.flight_search import (
    build_google_flights_url,
    generate_flight_date_pairs,
)
from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.dialogs import open_delete_trip_dialog
from frontend.tabs.itinerary import render_itinerary_tab
from frontend.tabs.schedule_bookings import booking_type_to_category


def _render_share_and_members_panel(
    client: ApiClient,
    trip: dict[str, Any],
    total_estimated: int,
) -> None:
    """Render member management, invite code/URL sharing, and group memo board."""
    trip_id = trip["id"]
    try:
        share_info = client.get_trip_share(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    members = share_info["members"]
    member_count = share_info["member_count"]

    with st.expander(
        f"メンバー・共有（{member_count}名 / 参加コード: {share_info['share_code']}）",
        expanded=False,
    ):
        col_mem, col_share = st.columns([1.1, 1.2], gap="medium")

        with col_mem:
            st.markdown(f"#### 「{trip['title']}」の参加メンバー")
            if member_count >= 2:
                per_person = round(total_estimated / member_count)
                st.info(
                    f"1人あたり概算目安: ¥{per_person:,}（合計 ¥{total_estimated:,} ÷ {member_count}名）"
                )

            if not members:
                st.caption("まだメンバーは登録されていません。下のフォームから追加できます。")
            else:
                role_options = ["メンバー", "幹事"]

                def _on_member_role_change(member_id: int) -> None:
                    new_role = st.session_state[f"member_role_sel_{trip_id}_{member_id}"]
                    try:
                        client.update_member(trip_id, member_id, {"role": new_role})
                        st.toast(f"役割を「{new_role}」に変更しました。")
                    except ApiClientError as exc:
                        st.error(str(exc))

                for m in members:
                    mid = m["id"]
                    cur_role = m["role"] if m["role"] in role_options else "メンバー"
                    mc1, mc2, mc3 = st.columns([2.0, 1.4, 0.9])
                    mc1.markdown(f"**{m['name']}**")
                    mc2.selectbox(
                        "役割",
                        options=role_options,
                        index=role_options.index(cur_role),
                        key=f"member_role_sel_{trip_id}_{mid}",
                        label_visibility="collapsed",
                        on_change=_on_member_role_change,
                        args=(mid,),
                    )
                    if mc3.button("削除", key=f"del_member_{mid}", use_container_width=True):
                        try:
                            client.delete_member(trip_id, mid)
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

            with st.form(f"add_member_form_{trip_id}", clear_on_submit=True):
                ac1, ac2 = st.columns([2.0, 1.2])
                new_m_name = ac1.text_input(
                    "メンバー名",
                    placeholder="例: たろう",
                    key=f"add_member_name_{trip_id}",
                )
                new_m_role = ac2.selectbox(
                    "役割",
                    options=["メンバー", "幹事"],
                    key=f"add_member_role_{trip_id}",
                )
                if st.form_submit_button("メンバーを追加", use_container_width=True):
                    if not new_m_name.strip():
                        st.warning("メンバー名を入力してください。")
                    else:
                        try:
                            client.add_member(trip_id, new_m_name.strip(), role=new_m_role)
                            st.session_state.setdefault("current_member_name", new_m_name.strip())
                            st.toast(f"「{new_m_name.strip()}」を追加しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

        with col_share:
            st.markdown("#### 招待コード・共有")
            st.caption("他の人に下の参加コードまたは招待パラメータを共有すると、この旅行に参加できます。")
            st.markdown("**参加コード**")
            st.code(share_info["share_code"], language=None)
            st.markdown("**招待URLパラメータ（末尾に付けて共有）**")
            st.code(f"?invite={share_info['share_code']}", language=None)
            st.markdown("**LINE等への共有テキスト**")
            st.code(share_info["share_summary_text"], language=None)

        st.divider()
        default_author = (
            st.session_state.get("current_member_name")
            or (members[0]["name"] if members else "")
            or "メンバー"
        )
        _render_trip_comments_fragment(client, trip_id, default_author)


@st.fragment
def _render_trip_comments_fragment(
    client: ApiClient,
    trip_id: int,
    default_author: str,
) -> None:
    """Partial-rerun fragment for group memos so posting/deleting reloads only comments."""
    st.markdown("#### グループメモ（相談ボード）")
    try:
        comments = client.list_comments(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not comments:
        st.caption("まだメモはありません。行きたいお店や集合時間などを気軽に書けます。")
    else:
        for c in comments:
            cc1, cc2 = st.columns([4.2, 0.9])
            cc1.markdown(f"**{c['author_name']}**（{c['created_at']}）: {c['body']}")
            if cc2.button("削除", key=f"del_comment_{c['id']}", use_container_width=True):
                try:
                    client.delete_comment(trip_id, c["id"])
                    st.rerun(scope="fragment")
                except ApiClientError as exc:
                    st.error(str(exc))

    with st.form(f"add_comment_form_{trip_id}", clear_on_submit=True):
        fc1, fc2, fc3 = st.columns([1.2, 3.0, 0.9])
        c_author = fc1.text_input(
            "名前",
            value=default_author,
            key=f"comment_author_{trip_id}",
        )
        c_body = fc2.text_input(
            "メモ内容",
            placeholder="例: 2日目のランチはここどう？",
            key=f"comment_body_{trip_id}",
        )
        submitted = fc3.form_submit_button("送信", type="primary", use_container_width=True)
        if submitted:
            if not c_author.strip() or not c_body.strip():
                st.warning("名前とメモ内容を入力してください。")
            else:
                try:
                    client.add_comment(trip_id, c_author.strip(), c_body.strip())
                    st.session_state["current_member_name"] = c_author.strip()
                    st.rerun(scope="fragment")
                except ApiClientError as exc:
                    st.error(str(exc))


def _render_trip_condition_editor(client: ApiClient, trip: dict[str, Any]) -> None:
    """計画画面の中で出発地・目的地・出発可能期間・泊数・予算を直接編集できるようにする."""
    trip_id = trip["id"]
    needs_setup = not (trip.get("origin") or "").strip() or not (trip.get("destination") or "").strip()

    with st.expander("旅行の条件を設定・変更（出発地・目的地・期間・予算）", expanded=needs_setup):
        with st.form(f"plan_edit_trip_form_{trip_id}"):
            c1, c2, c3 = st.columns([1.4, 1, 1])
            title_val = c1.text_input("旅行タイトル（任意）", value=trip.get("title") or "")
            origin_val = c2.text_input("出発地", value=trip.get("origin") or "", placeholder="例: 東京")
            dest_val = c3.text_input("目的地", value=trip.get("destination") or "", placeholder="例: 京都")

            d1, d2, d3, d4 = st.columns([1.1, 1.1, 0.8, 1])
            start_val = d1.date_input(
                "出発可能期間（開始）",
                value=date.fromisoformat(trip["start_window"]),
            )
            end_val = d2.date_input(
                "出発可能期間（終了）",
                value=date.fromisoformat(trip["end_window"]),
            )
            nights_val = d3.number_input(
                "泊数",
                min_value=1,
                max_value=60,
                value=int(trip.get("nights") or 2),
            )
            budget_val = d4.number_input(
                "総予算 (円)",
                min_value=0,
                step=5000,
                value=int(trip.get("budget") or 50000),
            )

            if st.form_submit_button("この条件で最安プランを再計算する", type="primary", use_container_width=True):
                if end_val < start_val:
                    st.error("終了日は開始日以降にしてください。")
                else:
                    auto_title = title_val.strip() or (
                        f"{dest_val.strip()}ゆる旅" if dest_val.strip() else "マイゆる旅"
                    )
                    try:
                        client.update_trip(
                            trip_id,
                            {
                                "title": auto_title,
                                "origin": origin_val.strip(),
                                "destination": dest_val.strip(),
                                "start_window": start_val.isoformat(),
                                "end_window": end_val.isoformat(),
                                "nights": int(nights_val),
                                "budget": int(budget_val),
                            },
                        )
                        st.success("条件を更新しました！")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))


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

    saved_flights = trip.get("flight_search_results") or st.session_state.get(
        f"fs_last_result_{trip_id}"
    )
    has_saved_flights = isinstance(saved_flights, dict) and bool(saved_flights.get("candidates"))
    est_price = trip.get("estimated_flight_price")
    flight_badge = f"（採用航空券: ¥{est_price:,}）" if est_price is not None else ""

    with st.expander(
        f"最安値の移動方法・宿 自動提案{flight_badge}",
        expanded=not (has_transport and has_lodging) or has_saved_flights,
    ):
        with st.container(border=True):
            c1, c2, c3 = st.columns([1.4, 1.8, 1.2])
            c1.metric("最安セット目安（移動＋宿）", f"¥{rec['cheapest_combo_total']:,}")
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
            st.markdown("#### 最安の移動方法")
            if has_saved_flights:
                ch = saved_flights.get("cheapest") or (saved_flights.get("candidates") or [None])[0]
                if ch:
                    with st.container(border=True):
                        dep_lbl = saved_flights.get("departure_id") or ""
                        arr_lbl = saved_flights.get("arrival_id") or ""
                        al_lbl = f"（{ch['airline']}）" if ch.get("airline") else ""
                        st.markdown(
                            f"**SerpApi最安航空券 | {dep_lbl}→{arr_lbl}{al_lbl}**"
                        )
                        st.markdown(
                            f"往復概算 **¥{ch['lowest_price']:,}** | "
                            f"{_format_ja_date(ch['outbound_date'])} 〜 {_format_ja_date(ch['return_date'])}（{ch['nights']}泊）"
                        )
                        st.link_button(
                            "Google Flights で確認",
                            ch["google_flights_url"],
                            use_container_width=True,
                        )
            for idx, opt in enumerate(rec["transport_options"]):
                badge = "最安" if opt["is_cheapest"] else f"候補 #{idx + 1}"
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
            st.markdown("#### 最安の宿タイプ")
            for idx, opt in enumerate(rec["lodging_options"]):
                badge = "最安" if opt["is_cheapest"] else f"候補 #{idx + 1}"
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

        st.divider()
        _render_flight_search_section(client, trip)


_AIRPORT_HINTS: dict[str, str] = {
    "東京": "HND",
    "羽田": "HND",
    "成田": "NRT",
    "大阪": "KIX",
    "関西": "KIX",
    "伊丹": "ITM",
    "札幌": "CTS",
    "新千歳": "CTS",
    "北海道": "CTS",
    "沖縄": "OKA",
    "那覇": "OKA",
    "福岡": "FUK",
    "博多": "FUK",
    "名古屋": "NGO",
    "中部": "NGO",
    "仙台": "SDJ",
    "広島": "HIJ",
    "鹿児島": "KOJ",
    "熊本": "KMJ",
    "長崎": "NGS",
    "パリ": "CDG",
    "ソウル": "ICN",
    "台北": "TPE",
    "バンコク": "BKK",
}
_WEEKDAY_JA = ["月", "火", "水", "木", "金", "土", "日"]
_PRICE_LEVEL_LABELS = {
    "low": "安い（お得）",
    "typical": "標準的",
    "high": "高め",
}


def _guess_airport_code(place: str, default: str) -> str:
    txt = (place or "").strip()
    if len(txt) == 3 and txt.isalpha():
        return txt.upper()
    for kw, code in _AIRPORT_HINTS.items():
        if kw in txt:
            return code
    return default


def _format_ja_date(iso_str: str) -> str:
    d = date.fromisoformat(iso_str)
    return f"{d.strftime('%Y/%m/%d')}({_WEEKDAY_JA[d.weekday()]})"


def _format_searched_at(raw: str | None) -> str:
    if not raw:
        return ""
    try:
        dt_val = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt_val.strftime("%Y/%m/%d %H:%M") + " 取得"
    except Exception:
        return raw


def _render_flight_search_section(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render SerpApi Google Flights cheapest-date search inside 最安値の移動方法・宿 自動提案."""
    trip_id = trip["id"]
    saved_results = trip.get("flight_search_results") or st.session_state.get(
        f"fs_last_result_{trip_id}"
    )
    has_saved = isinstance(saved_results, dict) and bool(saved_results.get("candidates"))
    est_price = trip.get("estimated_flight_price")

    st.markdown("#### 航空券・最安日程検索（SerpApi Google Flights）")
    if True:
        today = date.today()
        raw_start = date.fromisoformat(trip["start_window"])
        raw_end = date.fromisoformat(trip["end_window"])
        def_start = max(today, raw_start)
        def_nights = min(14, max(1, int(trip.get("nights") or 3)))
        def_end = max(def_start + timedelta(days=def_nights), raw_end)

        def_dep = (
            saved_results.get("departure_id")
            if isinstance(saved_results, dict) and saved_results.get("departure_id")
            else _guess_airport_code(trip.get("origin", ""), "HND")
        )
        def_arr = (
            saved_results.get("arrival_id")
            if isinstance(saved_results, dict) and saved_results.get("arrival_id")
            else _guess_airport_code(trip.get("destination", ""), "CTS")
        )
        def_adults = (
            int(saved_results.get("adults"))
            if isinstance(saved_results, dict) and saved_results.get("adults")
            else 1
        )

        with st.form(f"flight_search_form_{trip_id}"):
            fc1, fc2, fc3, fc4 = st.columns([1.0, 1.0, 1.0, 1.0])
            dep_code = fc1.text_input(
                "出発空港 (IATA 3文字)",
                value=def_dep,
                max_chars=3,
                placeholder="例: HND",
                key=f"fs_dep_{trip_id}",
            ).strip().upper()
            arr_code = fc2.text_input(
                "到着空港 (IATA 3文字)",
                value=def_arr,
                max_chars=3,
                placeholder="例: CTS",
                key=f"fs_arr_{trip_id}",
            ).strip().upper()
            nights_in = fc3.number_input(
                "希望泊数",
                min_value=1,
                max_value=14,
                value=def_nights,
                key=f"fs_nights_{trip_id}",
            )
            adults_in = fc4.number_input(
                "大人人数",
                min_value=1,
                max_value=9,
                value=def_adults,
                key=f"fs_adults_{trip_id}",
            )

            dc1, dc2, dc3, dc4 = st.columns([1.2, 1.2, 1.3, 1.0])
            start_d = dc1.date_input(
                "候補期間（開始）",
                value=def_start,
                min_value=today,
                key=f"fs_start_{trip_id}",
            )
            end_d = dc2.date_input(
                "候補期間（終了）",
                value=def_end,
                min_value=today,
                key=f"fs_end_{trip_id}",
            )
            flex_in = dc3.checkbox(
                "前後±1泊も比較する",
                value=False,
                key=f"fs_flex_{trip_id}",
            )
            max_cand = dc4.selectbox(
                "比較上限",
                options=[5, 6, 7],
                index=0,
                key=f"fs_max_{trip_id}",
            )

            preview_valid = True
            try:
                sampled_preview, total_preview = generate_flight_date_pairs(
                    start_d,
                    end_d,
                    int(nights_in),
                    flexible_nights=bool(flex_in),
                    max_candidates=int(max_cand),
                )
                if total_preview > len(sampled_preview):
                    st.caption(
                        f"※API消費を抑えるため、全{total_preview}パターン中 {len(sampled_preview)}パターンを均等抽出して比較します。"
                    )
                else:
                    st.caption(f"比較対象: 全{total_preview}パターン（API消費: {total_preview}回）")
            except ValueError as exc:
                preview_valid = False
                st.warning(str(exc))

            b_col1, b_col2 = st.columns([1.5, 1.5])
            run_search = b_col1.form_submit_button(
                "最安日程・概算を検索",
                type="primary",
                use_container_width=True,
            )
            force_refresh = b_col2.form_submit_button(
                "最新価格で再検索",
                use_container_width=True,
                disabled=not has_saved,
            )

        if run_search or force_refresh:
            if not preview_valid:
                st.error("候補期間を希望泊数以上に設定してから検索してください。")
            elif len(dep_code) != 3 or not dep_code.isalpha() or len(arr_code) != 3 or not arr_code.isalpha():
                st.error("出発空港・到着空港は3文字のアルファベット（IATAコード: 例 HND, CTS）で入力してください。")
            else:
                try:
                    res = client.search_flights(
                        trip_id,
                        {
                            "departure_id": dep_code,
                            "arrival_id": arr_code,
                            "start_date": start_d.isoformat(),
                            "end_date": end_d.isoformat(),
                            "nights": int(nights_in),
                            "adults": int(adults_in),
                            "flexible_nights": bool(flex_in),
                            "max_candidates": int(max_cand),
                            "force_refresh": bool(force_refresh),
                        },
                    )
                    if res.get("candidates"):
                        st.session_state[f"fs_last_result_{trip_id}"] = res
                        st.session_state.pop(f"fs_error_{trip_id}", None)
                        st.toast("航空券の最安候補を保存しました。")
                        st.rerun()
                    else:
                        st.session_state[f"fs_error_{trip_id}"] = {
                            "error": res.get("error") or "航空券情報を取得できませんでした。",
                            "fallback_url": res.get("fallback_url")
                            or build_google_flights_url(
                                dep_code, arr_code, start_d, end_d, int(adults_in)
                            ),
                        }
                except ApiClientError as exc:
                    st.session_state[f"fs_error_{trip_id}"] = {
                        "error": str(exc),
                        "fallback_url": build_google_flights_url(
                            dep_code, arr_code, start_d, end_d, int(adults_in)
                        ),
                    }

        last_err = st.session_state.get(f"fs_error_{trip_id}")
        if last_err:
            st.error(last_err["error"])
            fb1, fb2 = st.columns([1.4, 2.0])
            fb1.link_button(
                "Google Flights で直接検索",
                last_err["fallback_url"],
                use_container_width=True,
            )
            with fb2.form(f"fs_manual_price_form_{trip_id}"):
                mc1, mc2 = st.columns([1.6, 1.0])
                manual_price = mc1.number_input(
                    "手入力で航空券概算を保存 (円)",
                    min_value=0,
                    step=1000,
                    value=int(est_price or 30000),
                    key=f"fs_manual_val_{trip_id}",
                )
                if mc2.form_submit_button("概算を保存", use_container_width=True):
                    try:
                        client.update_trip(
                            trip_id, {"estimated_flight_price": int(manual_price)}
                        )
                        st.toast(f"航空券概算 ¥{int(manual_price):,} を保存しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

        if has_saved:
            candidates = saved_results.get("candidates") or []
            cheapest = saved_results.get("cheapest") or candidates[0]
            searched_at_txt = _format_searched_at(
                trip.get("flight_searched_at") or saved_results.get("searched_at")
            )

            with st.container(border=True):
                c_out = _format_ja_date(cheapest["outbound_date"])
                c_ret = _format_ja_date(cheapest["return_date"])
                c_nights = int(cheapest["nights"])
                st.markdown(
                    f"**最安日程:** `{c_out}` 〜 `{c_ret}`（{c_nights}泊{c_nights + 1}日）"
                )
                hm1, hm2, hm3 = st.columns([1.2, 1.6, 1.4])
                hm1.metric("最安概算金額（往復）", f"¥{cheapest['lowest_price']:,}")
                t_range = cheapest.get("typical_price_range")
                if isinstance(t_range, list) and len(t_range) == 2:
                    hm2.markdown(f"**通常の相場:** ¥{t_range[0]:,} 〜 ¥{t_range[1]:,}")
                else:
                    lvl = _PRICE_LEVEL_LABELS.get(cheapest.get("price_level") or "", "相場情報なし")
                    hm2.markdown(f"**相場判定:** {lvl}")
                if hm3.button(
                    "この日程・概算を計画に反映",
                    key=f"apply_cheapest_flight_{trip_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        client.update_trip(
                            trip_id,
                            {
                                "confirmed_start_date": cheapest["outbound_date"],
                                "nights": c_nights,
                                "estimated_flight_price": int(cheapest["lowest_price"]),
                            },
                        )
                        dep_lbl = saved_results.get("departure_id") or dep_code
                        arr_lbl = saved_results.get("arrival_id") or arr_code
                        airline_lbl = f"（{cheapest['airline']}）" if cheapest.get("airline") else ""
                        client.create_booking(
                            trip_id,
                            {
                                "type": "飛行機",
                                "title": f"往復航空券 {dep_lbl}→{arr_lbl}{airline_lbl}",
                                "cost": int(cheapest["lowest_price"]),
                                "booking_url": cheapest["google_flights_url"],
                                "memo": f"SerpApi最安候補 ({c_out}〜{c_ret})",
                                "date": cheapest["outbound_date"],
                                "day_number": 1,
                            },
                        )
                        st.toast("最安日程と航空券概算を計画・予約に反映しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

            st.markdown("##### 比較候補一覧")
            for idx, cand in enumerate(candidates[:5], start=1):
                r1, r2, r3, r4, r5 = st.columns([0.5, 2.2, 0.8, 1.1, 1.2])
                r1.markdown(f"**#{idx}**")
                r2.markdown(
                    f"{_format_ja_date(cand['outbound_date'])} 〜 {_format_ja_date(cand['return_date'])}"
                )
                r3.markdown(f"{cand['nights']}泊")
                r4.markdown(f"**¥{cand['lowest_price']:,}**")
                lvl_txt = _PRICE_LEVEL_LABELS.get(cand.get("price_level") or "", "-")
                r5.link_button(
                    f"確認 ({lvl_txt})",
                    cand["google_flights_url"],
                    use_container_width=True,
                )

            st.caption(
                f"{searched_at_txt} | ※価格は検索時点の概算であり、予約時に変動する可能性があります。"
            )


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
    h_left.subheader("計画")
    if h_wish.button("Wishへ →", key="plan_go_wish_btn", use_container_width=True):
        on_navigate("wishlist")
    if h_home.button("← ホームへ戻る", key="back_home_btn_plan", use_container_width=True):
        on_navigate("home")
    if h_del.button("旅行を削除", key=f"plan_delete_trip_btn_{trip_id}", use_container_width=True):
        open_delete_trip_dialog(client, trip, on_deleted=lambda: on_navigate("home"))

    _render_trip_condition_editor(client, trip)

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

    _render_share_and_members_panel(client, trip, total_estimated=total_est)

    _render_recommendations_panel(client, trip)

    st.divider()

    render_itinerary_tab(
        client,
        trip,
        on_navigate=on_navigate,
        show_budget_meter=False,
    )