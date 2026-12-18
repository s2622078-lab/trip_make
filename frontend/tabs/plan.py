"""Plan Page: Bookings (交通 / 宿 / 食事・アクティビティ), Route Flow (動線), and Wish bridge."""

from __future__ import annotations

import html
import os
import socket
from datetime import date, datetime, timedelta
from typing import Any, Callable
from urllib.parse import quote_plus

import streamlit as st

from backend.services.flight_search import (
    build_google_flights_url,
    build_google_hotels_url,
    generate_flight_date_pairs,
)
from frontend.api_client import ApiClient, ApiClientError
from frontend.tabs.dialogs import open_delete_trip_dialog, open_leave_trip_dialog
from frontend.tabs.itinerary import render_itinerary_tab
from frontend.tabs.schedule_bookings import booking_type_to_category


def _resolve_share_base_url() -> str:
    """Resolve the best accessible base URL (env override -> request Host -> LAN IP -> localhost)."""
    env_url = (os.environ.get("APP_SHARE_BASE_URL") or "").strip().rstrip("/")
    if env_url:
        return env_url

    try:
        headers = st.context.headers
        host = (headers.get("host") or "").strip()
        if host and not host.startswith(("127.0.0.1", "localhost")):
            proto = "https" if headers.get("x-forwarded-proto") == "https" else "http"
            return f"{proto}://{host}"
    except Exception:
        pass

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.2)
            s.connect(("8.8.8.8", 80))
            lan_ip = s.getsockname()[0]
            if lan_ip and not lan_ip.startswith("127."):
                return f"http://{lan_ip}:8501"
    except OSError:
        pass

    return "http://127.0.0.1:8501"


def _render_share_and_members_panel(
    client: ApiClient,
    trip: dict[str, Any],
    total_estimated: int,
    on_left: Callable[[], None] | None = None,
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

            st.markdown(
                f"""
                <style>
                  .st-key-members_leave_trip_btn_{trip_id} {{
                    display: flex;
                    justify-content: flex-end;
                    margin-top: 12px;
                  }}
                  .st-key-members_leave_trip_btn_{trip_id} button {{
                    background: transparent !important;
                    border: none !important;
                    box-shadow: none !important;
                    color: #94A3B8 !important;
                    padding: 2px 4px !important;
                    min-height: 22px !important;
                    height: auto !important;
                  }}
                  .st-key-members_leave_trip_btn_{trip_id} button p {{
                    font-size: 0.72rem !important;
                    font-weight: 400 !important;
                    text-decoration: underline;
                  }}
                  .st-key-members_leave_trip_btn_{trip_id} button:hover {{
                    color: #64748B !important;
                    background: transparent !important;
                  }}
                </style>
                """,
                unsafe_allow_html=True,
            )
            if st.button(
                "この計画から抜ける",
                key=f"members_leave_trip_btn_{trip_id}",
            ):
                cur_m = (
                    (st.session_state.get("auth_user") or {}).get("display_name")
                    or st.session_state.get("current_member_name")
                    or ""
                )
                open_leave_trip_dialog(
                    client,
                    trip,
                    member_name=str(cur_m),
                    on_left=on_left or st.rerun,
                )

        with col_share:
            invite_url = f"{_resolve_share_base_url()}/?invite={share_info['share_code']}"
            share_text = f"{share_info['share_summary_text']}\n招待URL: {invite_url}"

            st.markdown("#### 招待コード・共有")
            st.caption("他の人に下の参加コードまたは招待URLを共有すると、この旅行に参加できます。")
            st.markdown("**参加コード**")
            st.code(share_info["share_code"], language=None)
            st.markdown("**招待URL（そのまま開いて共有）**")
            st.code(invite_url, language=None)
            st.markdown("**LINE等への共有テキスト**")
            st.code(share_text, language=None)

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


def _render_trip_condition_editor(
    client: ApiClient,
    trip: dict[str, Any],
    active_member: dict[str, Any] | None = None,
) -> None:
    """計画画面の中で出発地・目的地・出発可能期間・泊数・予算を直接編集できるようにする."""
    trip_id = trip["id"]
    member_key = active_member["id"] if active_member else "shared"
    member_label = f"（{active_member['name']} の個人設定）" if active_member else "（共有設定）"
    needs_setup = not (trip.get("origin") or "").strip() or not (trip.get("destination") or "").strip()

    with st.expander(
        f"旅行の条件を設定・変更{member_label}（出発地・目的地・期間・予算）",
        expanded=needs_setup,
    ):
        with st.form(f"plan_edit_trip_form_{trip_id}_{member_key}"):
            c1, c2, c3 = st.columns([1.4, 1, 1])
            title_val = c1.text_input("旅行タイトル（任意）", value=trip.get("title") or "")
            origin_val = c2.text_input(
                f"出発地{member_label}",
                value=trip.get("origin") or "",
                placeholder="例: 東京",
            )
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
                f"予算 (円){member_label}",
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
                        trip_payload: dict[str, Any] = {
                            "title": auto_title,
                            "destination": dest_val.strip(),
                            "start_window": start_val.isoformat(),
                            "end_window": end_val.isoformat(),
                            "nights": int(nights_val),
                        }
                        if active_member:
                            client.update_trip(trip_id, trip_payload)
                            client.update_member_plan(
                                trip_id,
                                active_member["id"],
                                {
                                    "origin": origin_val.strip(),
                                    "budget": int(budget_val),
                                },
                            )
                        else:
                            trip_payload["origin"] = origin_val.strip()
                            trip_payload["budget"] = int(budget_val)
                            client.update_trip(trip_id, trip_payload)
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

    saved_flights = st.session_state.get(f"fs_last_result_{trip_id}") or trip.get(
        "flight_search_results"
    )
    saved_hotel_search = (
        saved_flights.get("hotel_search") if isinstance(saved_flights, dict) else None
    )
    has_saved_flights = isinstance(saved_flights, dict) and bool(saved_flights.get("candidates"))
    has_saved_transit = isinstance(saved_flights, dict) and bool(saved_flights.get("transit_routes"))
    has_saved_hotels = isinstance(saved_hotel_search, dict) and bool(
        saved_hotel_search.get("properties")
    )
    est_price = trip.get("estimated_flight_price")
    flight_badge = f"（採用交通費: ¥{est_price:,}）" if est_price is not None else ""

    with st.expander(
        f"最安値の移動方法・宿 自動提案{flight_badge}",
        expanded=not (has_transport and has_lodging) or has_saved_flights or has_saved_transit or has_saved_hotels,
    ):
        with st.container(border=True):
            c1, c2 = st.columns([2.2, 1.2])
            dist_txt = f" | 直線距離 約{rec['distance_km']}km" if rec.get("distance_km") else ""
            c1.markdown(
                f"**おすすめ日程:** `{rec['recommended_start_date']}` 〜 `{rec['recommended_end_date']}`\n\n"
                f"理由: {rec['date_reason']}{dist_txt}"
            )
            if rec["budget"] > 0:
                c2.metric("設定中の総予算", f"¥{rec['budget']:,}")
            else:
                c2.caption("総予算未設定")
            st.caption(
                "検索条件に連動したリンクから実際の空席・空室価格を確認できます。実価格を取得する場合は上の「条件付き最安検索」を実行してください。"
            )

        st.divider()
        _render_flight_search_section(client, trip)

        sb = _get_search_box_params(trip, saved_flights if isinstance(saved_flights, dict) else None)
        link_start_d, link_end_d = _resolve_plan_link_dates(
            sb["start_date"],
            sb["nights"],
        )
        autofilled_lodging_urls = _build_autofilled_lodging_urls(sb, link_start_d, link_end_d)

        st.divider()
        st.caption(
            f"検索条件を参照してリンクを自動生成中: "
            f"飛行機 `{sb['dep_code']}→{sb['arr_code']}` / "
            f"その他 `{sb['transit_orig']}→{sb['transit_dest']}` / "
            f"`{link_start_d.isoformat()} 〜 {link_end_d.isoformat()}`（{sb['nights']}泊・大人{sb['adults']}名）"
        )
        col_tr, col_lo = st.columns(2, gap="medium")

        with col_tr:
            st.markdown("#### 最安の移動方法")
            if has_saved_transit:
                bt = saved_flights.get("best_transit_route") or (
                    saved_flights.get("transit_routes") or [None]
                )[0]
                if bt:
                    with st.container(border=True):
                        st.markdown(f"**最適経路 | {bt['mode']}（{bt['route_summary']}）**")
                        st.markdown(
                            f"往復概算 **¥{bt['estimated_cost']:,}** | {bt['duration_label']}"
                        )
                        st.link_button("確認・予約", bt["url"], use_container_width=True)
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
                        time_parts: list[str] = []
                        if ch.get("outbound_departure_time") or ch.get("outbound_arrival_time"):
                            time_parts.append(
                                f"往路 {ch.get('outbound_departure_time', '')}→{ch.get('outbound_arrival_time', '')}"
                            )
                        if ch.get("return_departure_time") or ch.get("return_arrival_time"):
                            time_parts.append(
                                f"復路 {ch.get('return_departure_time', '')}→{ch.get('return_arrival_time', '')}"
                            )
                        st.markdown(
                            f"往復概算 **¥{ch['lowest_price']:,}** | "
                            f"{_format_ja_date(ch['outbound_date'])} 〜 {_format_ja_date(ch['return_date'])}（{ch['nights']}泊）"
                        )
                        if time_parts:
                            st.caption(" / ".join(time_parts))
                        st.link_button(
                            "Google Flights で確認",
                            ch["google_flights_url"],
                            use_container_width=True,
                        )
            use_plane_now = bool(st.session_state.get(f"tm_plane_{trip_id}", True))
            use_other_now = bool(st.session_state.get(f"tm_other_{trip_id}", True))
            filtered_transport_opts = [
                opt
                for opt in rec["transport_options"]
                if (opt.get("booking_type") == "飛行機" and use_plane_now)
                or (opt.get("booking_type") != "飛行機" and use_other_now)
            ]
            if not filtered_transport_opts:
                st.info("「対象の移動手段」で飛行機またはそれ以外の少なくとも1つを選択してください。")
            for idx, opt in enumerate(filtered_transport_opts):
                opt_url, opt_label = _build_autofilled_transport_url(
                    opt["mode"],
                    opt["search_url"],
                    opt["search_label"],
                    sb,
                    link_start_d,
                    link_end_d,
                )
                with st.container(border=True):
                    st.markdown(f"**{opt['mode']}**")
                    st.caption(f"{opt['duration_hint']} | {opt['reason']}")
                    b1, b2 = st.columns(2)
                    b1.link_button(opt_label, opt_url, use_container_width=True)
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
                                    "cost": 0,
                                    "booking_url": opt_url,
                                    "memo": opt["reason"],
                                    "date": link_start_d.isoformat(),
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
            st.markdown("#### 宿を探す")
            if has_saved_hotels:
                ch_h = saved_hotel_search.get("cheapest") or (
                    saved_hotel_search.get("properties") or [None]
                )[0]
                if ch_h:
                    with st.container(border=True):
                        h_price = ch_h.get("total_rate") or ch_h.get("rate_per_night")
                        price_txt = f"**¥{h_price:,}**" if h_price is not None else "価格要確認"
                        rating_txt = (
                            f" | ★{ch_h['overall_rating']}"
                            if ch_h.get("overall_rating") is not None
                            else ""
                        )
                        st.markdown(f"**SerpApiおすすめ宿 | {ch_h['name']}**")
                        st.markdown(
                            f"目安 {price_txt}{rating_txt}（{saved_hotel_search['check_in_date']}〜{saved_hotel_search['check_out_date']}）"
                        )
                        hb1, hb2 = st.columns(2)
                        hb1.link_button("詳細を見る", ch_h["link"], use_container_width=True)
                        if hb2.button(
                            "予約に仮登録",
                            key=f"rec_add_serp_hotel_{trip_id}",
                            use_container_width=True,
                        ):
                            try:
                                client.create_booking(
                                    trip_id,
                                    {
                                        "type": "宿",
                                        "title": ch_h["name"],
                                        "cost": int(h_price or 0),
                                        "booking_url": ch_h["link"],
                                        "memo": f"SerpApi宿検索 ({saved_hotel_search['check_in_date']}〜{saved_hotel_search['check_out_date']})",
                                        "date": saved_hotel_search["check_in_date"],
                                        "day_number": 1,
                                    },
                                )
                                st.toast(f"「{ch_h['name']}」を宿予約に仮登録しました。")
                                st.rerun()
                            except ApiClientError as exc:
                                st.error(str(exc))

            hotel_area = sb["hotel_query"] or sb["transit_dest"]
            with st.container(border=True):
                st.markdown(f"**{hotel_area} の宿を検索（日にち・エリア自動入力）**")
                st.caption(
                    f"チェックイン `{link_start_d.isoformat()}` 〜 チェックアウト `{link_end_d.isoformat()}` / 大人{sb['adults']}名"
                )
                b1, b2, b3 = st.columns([1.1, 1.1, 1.0])
                b1.link_button(
                    "楽天トラベルで検索",
                    autofilled_lodging_urls["rakuten_travel"],
                    use_container_width=True,
                )
                b2.link_button(
                    "Google で検索",
                    autofilled_lodging_urls["google_hotels"],
                    use_container_width=True,
                )
                if b3.button(
                    "予約に仮登録",
                    key=f"rec_add_lo_{trip_id}_0",
                    use_container_width=True,
                ):
                    suggested_hotel_title = f"【宿】{hotel_area}（{sb['nights']}泊）"
                    try:
                        client.create_booking(
                            trip_id,
                            {
                                "type": "宿",
                                "title": suggested_hotel_title,
                                "cost": 0,
                                "booking_url": autofilled_lodging_urls["rakuten_travel"],
                                "memo": f"{hotel_area} ({link_start_d.isoformat()}〜{link_end_d.isoformat()})",
                                "date": link_start_d.isoformat(),
                                "day_number": 1,
                            },
                        )
                        st.session_state["plan_section"] = "bookings"
                        st.session_state["booking_category"] = "lodging"
                        st.toast(f"「{suggested_hotel_title}」を宿予約に仮登録しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

            wish_lodging_opts = [
                opt for opt in rec["lodging_options"] if opt.get("source") == "wishlist"
            ]
            for w_idx, opt in enumerate(wish_lodging_opts, start=1):
                with st.container(border=True):
                    st.markdown(f"**{opt['style']}**")
                    st.markdown(f"Wish登録金額: **¥{opt['total_cost']:,}**")
                    st.caption(opt["reason"])
                    if st.button(
                        "このWish宿を仮登録",
                        key=f"rec_add_lo_{trip_id}_{w_idx}",
                        use_container_width=True,
                    ):
                        try:
                            client.create_booking(
                                trip_id,
                                {
                                    "type": "宿",
                                    "title": opt["suggested_title"],
                                    "cost": int(opt["total_cost"]),
                                    "booking_url": autofilled_lodging_urls["rakuten_travel"],
                                    "memo": opt["reason"],
                                    "date": link_start_d.isoformat(),
                                    "day_number": 1,
                                },
                            )
                            st.session_state["plan_section"] = "bookings"
                            st.session_state["booking_category"] = "lodging"
                            st.toast(f"「{opt['suggested_title']}」を宿予約に仮登録しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))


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


def _coerce_date(val: Any, fallback: date) -> date:
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val)
        except ValueError:
            pass
    return fallback


def _get_search_box_defaults(
    trip: dict[str, Any], saved_results: dict[str, Any] | None
) -> dict[str, Any]:
    """Compute default values for the conditional transport & hotel search box."""
    saved_hotel = (
        saved_results.get("hotel_search") if isinstance(saved_results, dict) else None
    )
    today = date.today()
    raw_start = date.fromisoformat(trip["start_window"])
    raw_end = date.fromisoformat(trip["end_window"])
    def_start = max(today, raw_start)
    def_nights = min(14, max(1, int(trip.get("nights") or 3)))
    def_end = max(def_start + timedelta(days=def_nights), raw_end)

    return {
        "today": today,
        "start_date": def_start,
        "end_date": def_end,
        "nights": def_nights,
        "dep_code": (
            saved_results.get("departure_id")
            if isinstance(saved_results, dict) and saved_results.get("departure_id")
            else _guess_airport_code(trip.get("origin", ""), "HND")
        ),
        "arr_code": (
            saved_results.get("arrival_id")
            if isinstance(saved_results, dict) and saved_results.get("arrival_id")
            else _guess_airport_code(trip.get("destination", ""), "CTS")
        ),
        "adults": (
            int(saved_results.get("adults"))
            if isinstance(saved_results, dict) and saved_results.get("adults")
            else 1
        ),
        "hotel_query": (
            saved_hotel.get("query")
            if isinstance(saved_hotel, dict) and saved_hotel.get("query")
            else (trip.get("destination") or "東京")
        ),
        "transit_orig": (
            saved_results.get("transit_origin")
            if isinstance(saved_results, dict) and saved_results.get("transit_origin")
            else (trip.get("origin") or "東京")
        ),
        "transit_dest": (
            saved_results.get("transit_destination")
            if isinstance(saved_results, dict) and saved_results.get("transit_destination")
            else (trip.get("destination") or "京都")
        ),
    }


def _get_search_box_params(
    trip: dict[str, Any], saved_results: dict[str, Any] | None
) -> dict[str, Any]:
    """Read current search-box widget values from session_state with safe defaults."""
    trip_id = trip["id"]
    defs = _get_search_box_defaults(trip, saved_results)
    dep_raw = str(st.session_state.get(f"fs_dep_{trip_id}") or defs["dep_code"]).strip().upper()
    arr_raw = str(st.session_state.get(f"fs_arr_{trip_id}") or defs["arr_code"]).strip().upper()
    nights = max(1, int(st.session_state.get(f"fs_nights_{trip_id}") or defs["nights"]))
    adults = max(1, int(st.session_state.get(f"fs_adults_{trip_id}") or defs["adults"]))
    t_orig = str(st.session_state.get(f"ts_orig_{trip_id}") or defs["transit_orig"]).strip()
    t_dest = str(st.session_state.get(f"ts_dest_{trip_id}") or defs["transit_dest"]).strip()
    h_query = str(st.session_state.get(f"hs_query_{trip_id}") or defs["hotel_query"]).strip()
    start_d = _coerce_date(st.session_state.get(f"fs_start_{trip_id}"), defs["start_date"])
    end_d = _coerce_date(st.session_state.get(f"fs_end_{trip_id}"), defs["end_date"])
    if end_d < start_d:
        end_d = start_d + timedelta(days=nights)

    return {
        "dep_code": dep_raw or defs["dep_code"],
        "arr_code": arr_raw or defs["arr_code"],
        "nights": nights,
        "adults": adults,
        "transit_orig": t_orig or defs["transit_orig"],
        "transit_dest": t_dest or defs["transit_dest"],
        "hotel_query": h_query or t_dest or defs["hotel_query"],
        "start_date": start_d,
        "end_date": end_d,
    }


def _resolve_plan_link_dates(
    search_start: date,
    nights: int,
) -> tuple[date, date]:
    """Use the first day of the candidate window (出発可能日の初日) and nights for search URLs."""
    return search_start, search_start + timedelta(days=max(1, int(nights)))


def _build_autofilled_transport_url(
    mode: str,
    fallback_url: str,
    fallback_label: str,
    params: dict[str, Any],
    start_d: date,
    end_d: date,
) -> tuple[str, str]:
    """Build an autofilled transport search URL referencing the search box inputs."""
    orig = params["transit_orig"]
    dest = params["transit_dest"]
    yahoo_base = (
        f"https://transit.yahoo.co.jp/search/result"
        f"?from={quote_plus(orig)}&to={quote_plus(dest)}"
        f"&y={start_d.year}&m={start_d.month:02d}&d={start_d.day:02d}"
    )

    if "LCC" in mode or "航空" in mode or "飛行機" in mode:
        return (
            build_google_flights_url(
                params["dep_code"], params["arr_code"], start_d, end_d, params["adults"]
            ),
            fallback_label,
        )
    if "新幹線" in mode:
        return f"{yahoo_base}&shin=1&ex=1&hb=0&lb=0", "Yahoo!乗換案内で新幹線検索"
    if "バス" in mode:
        return f"{yahoo_base}&shin=0&ex=0&hb=1&lb=1", "Yahoo!乗換案内でバス検索"
    if "フェリー" in mode:
        return fallback_url, fallback_label
    return yahoo_base, fallback_label


def _build_autofilled_lodging_urls(
    params: dict[str, Any],
    start_d: date,
    end_d: date,
) -> dict[str, str]:
    """Build autofilled lodging search URLs referencing the search box inputs."""
    hotel_q = params["hotel_query"] or params["transit_dest"]
    adults = params["adults"]
    return {
        "rakuten_travel": (
            "https://kw.travel.rakuten.co.jp/keyword/Search.do"
            f"?f_query={quote_plus(hotel_q, encoding='cp932', errors='ignore')}"
            f"&f_nen1={start_d.year}&f_tuki1={start_d.month}&f_hi1={start_d.day}"
            f"&f_nen2={end_d.year}&f_tuki2={end_d.month}&f_hi2={end_d.day}"
            f"&f_otona_su={adults}&f_heya_su=1"
        ),
        "google_hotels": build_google_hotels_url(hotel_q, start_d, end_d, adults),
    }


def _render_flight_search_section(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render SerpApi Google Flights & Hotels conditional search inside 最安値の移動方法・宿 自動提案."""
    trip_id = trip["id"]
    saved_results = st.session_state.get(f"fs_last_result_{trip_id}") or trip.get(
        "flight_search_results"
    )
    saved_hotel_search = (
        saved_results.get("hotel_search") if isinstance(saved_results, dict) else None
    )
    has_saved_flights = isinstance(saved_results, dict) and bool(saved_results.get("candidates"))
    has_saved_transit = isinstance(saved_results, dict) and bool(saved_results.get("transit_routes"))
    has_saved_hotels = isinstance(saved_hotel_search, dict) and bool(
        saved_hotel_search.get("properties")
    )
    has_saved = has_saved_flights or has_saved_transit or has_saved_hotels
    est_price = trip.get("estimated_flight_price")

    st.markdown("#### 移動方法・宿 条件付き最安検索（飛行機 / 新幹線 / 電車 / 路線バス ＋ 宿）")
    if True:
        defs = _get_search_box_defaults(
            trip, saved_results if isinstance(saved_results, dict) else None
        )
        today = defs["today"]
        def_start = defs["start_date"]
        def_nights = defs["nights"]
        def_end = defs["end_date"]
        def_dep = defs["dep_code"]
        def_arr = defs["arr_code"]
        def_adults = defs["adults"]
        def_hotel_q = defs["hotel_query"]
        def_transit_orig = defs["transit_orig"]
        def_transit_dest = defs["transit_dest"]

        st.markdown("**1. 検索対象 & 移動手段（即時切替）**")
        tg1, tg2 = st.columns(2)
        do_flights = tg1.checkbox(
            "移動方法を検索する",
            value=True,
            key=f"fs_do_flights_{trip_id}",
        )
        do_hotels = tg2.checkbox(
            "宿も一緒に検索する",
            value=True,
            key=f"fs_do_hotels_{trip_id}",
        )

        st.caption("対象の移動手段（飛行機 / それ以外を選択）")
        tm1, tm2 = st.columns(2)
        use_plane = tm1.checkbox("飛行機", value=True, key=f"tm_plane_{trip_id}")
        use_other_transit = tm2.checkbox(
            "それ以外（新幹線・電車・路線バス）",
            value=True,
            key=f"tm_other_{trip_id}",
        )

        with st.form(f"flight_search_form_{trip_id}"):
            st.caption("移動・航空券オプション（チェックボックス）")
            fo1, fo2, fo3 = st.columns(3)
            nonstop_only = fo1.checkbox(
                "直行便のみ",
                value=False,
                key=f"fs_nonstop_{trip_id}",
            )
            carry_on_bags = fo2.checkbox(
                "機内持ち込み手荷物あり",
                value=False,
                key=f"fs_bags_{trip_id}",
            )
            flex_in = fo3.checkbox(
                "前後±1泊も比較する",
                value=False,
                key=f"fs_flex_{trip_id}",
            )

            st.caption("宿オプション（チェックボックス）")
            ho1, ho2, ho3, ho4, ho5 = st.columns(5)
            h_free_cancel = ho1.checkbox(
                "無料キャンセル可",
                value=False,
                key=f"hs_free_cancel_{trip_id}",
            )
            h_smoke_free = ho2.checkbox(
                "禁煙",
                value=False,
                key=f"hs_smoke_free_{trip_id}",
            )
            h_wifi = ho3.checkbox(
                "無料Wi-Fi",
                value=False,
                key=f"hs_wifi_{trip_id}",
            )
            h_breakfast = ho4.checkbox(
                "朝食無料",
                value=False,
                key=f"hs_breakfast_{trip_id}",
            )
            h_parking = ho5.checkbox(
                "無料駐車場",
                value=False,
                key=f"hs_parking_{trip_id}",
            )

            ho6, ho7, ho8, ho9, ho10 = st.columns(5)
            h_spa = ho6.checkbox(
                "スパ・温泉",
                value=False,
                key=f"hs_spa_{trip_id}",
            )
            h_pool = ho7.checkbox(
                "プール",
                value=False,
                key=f"hs_pool_{trip_id}",
            )
            h_fitness = ho8.checkbox(
                "フィットネス",
                value=False,
                key=f"hs_fitness_{trip_id}",
            )
            h_pet = ho9.checkbox(
                "ペット可",
                value=False,
                key=f"hs_pet_{trip_id}",
            )
            h_ac = ho10.checkbox(
                "エアコン完備",
                value=False,
                key=f"hs_ac_{trip_id}",
            )

            st.markdown("**2. 基本パラメータ & 詳細条件**")
            fc1, fc2, fc3, fc4 = st.columns([1.0, 1.0, 1.0, 1.0])
            dep_code = fc1.text_input(
                "飛行機: 出発空港 (IATA 3文字)",
                value=def_dep,
                max_chars=3,
                placeholder="例: HND",
                key=f"fs_dep_{trip_id}",
            ).strip().upper()
            arr_code = fc2.text_input(
                "飛行機: 到着空港 (IATA 3文字)",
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

            tc_o, tc_d = st.columns(2)
            transit_orig = tc_o.text_input(
                "それ以外（新幹線・電車・バス）: 出発地点",
                value=def_transit_orig,
                placeholder="例: 東京駅 / 新宿",
                key=f"ts_orig_{trip_id}",
            )
            transit_dest = tc_d.text_input(
                "それ以外（新幹線・電車・バス）: 到着地点",
                value=def_transit_dest,
                placeholder="例: 京都駅 / 博多",
                key=f"ts_dest_{trip_id}",
            )

            dc1, dc2, dc3, dc4 = st.columns([1.1, 1.1, 1.1, 0.9])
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
            travel_class_opts = {
                "エコノミー": 1,
                "プレミアムエコノミー": 2,
                "ビジネス": 3,
                "ファースト": 4,
            }
            travel_class_lbl = dc3.selectbox(
                "座席クラス",
                options=list(travel_class_opts.keys()),
                index=0,
                key=f"fs_class_{trip_id}",
            )
            max_cand = dc4.selectbox(
                "比較上限",
                options=[5, 6, 7],
                index=0,
                key=f"fs_max_{trip_id}",
            )

            fp1, fp2, fp3, fp4 = st.columns([1.1, 1.1, 1.0, 1.0])
            t_sort_opts = {
                "価格が安い順": "cheapest",
                "時間が早い順": "fastest",
                "優先交通手段順": "priority",
            }
            t_sort_lbl = fp1.selectbox(
                "移動手段の並び順",
                options=list(t_sort_opts.keys()),
                index=0,
                key=f"ts_sort_{trip_id}",
            )
            pref_opts = ["指定なし", "飛行機", "新幹線", "電車", "路線バス"]
            pref_lbl = fp2.selectbox(
                "優先度が高い交通手段",
                options=pref_opts,
                index=0,
                key=f"ts_pref_{trip_id}",
            )
            stops_opts = {"指定なし": 0, "1回以下": 2, "2回以下": 3}
            stops_lbl = fp3.selectbox(
                "乗り継ぎ上限（飛行機）",
                options=list(stops_opts.keys()),
                index=0,
                key=f"fs_stops_{trip_id}",
            )
            flight_max_p = fp4.number_input(
                "交通費上限 (円 / 0=無制限)",
                min_value=0,
                step=5000,
                value=0,
                key=f"fs_max_price_{trip_id}",
            )

            hp1, hp2, hp3, hp4, hp5 = st.columns([1.3, 1.1, 1.0, 1.0, 1.1])
            hotel_q = hp1.text_input(
                "宿泊エリア・キーワード",
                value=def_hotel_q,
                placeholder="例: 札幌駅 / 祇園",
                key=f"hs_query_{trip_id}",
            )
            hotel_max_p = hp2.number_input(
                "宿1泊上限 (円 / 0=無制限)",
                min_value=0,
                step=2000,
                value=0,
                key=f"hs_max_price_{trip_id}",
            )
            rating_opts = {"指定なし": None, "3.5以上": 7, "4.0以上": 8, "4.5以上": 9}
            rating_lbl = hp3.selectbox(
                "宿の最低評価",
                options=list(rating_opts.keys()),
                index=0,
                key=f"hs_rating_{trip_id}",
            )
            class_opts = {"指定なし": None, "3つ星以上": "3,4,5", "4つ星以上": "4,5", "5つ星": "5"}
            class_lbl = hp4.selectbox(
                "ホテルランク",
                options=list(class_opts.keys()),
                index=0,
                key=f"hs_class_{trip_id}",
            )
            sort_opts = {"料金が安い順": 3, "評価が高い順": 8, "レビュー数順": 13}
            sort_lbl = hp5.selectbox(
                "宿の並び順",
                options=list(sort_opts.keys()),
                index=0,
                key=f"hs_sort_{trip_id}",
            )

            selected_modes: list[str] = []
            if use_plane:
                selected_modes.append("飛行機")
            if use_other_transit:
                selected_modes.extend(["新幹線", "電車", "路線バス"])

            preview_valid = True
            if do_flights and use_plane:
                try:
                    sampled_preview, total_preview = generate_flight_date_pairs(
                        start_d,
                        end_d,
                        int(nights_in),
                        flexible_nights=bool(flex_in),
                        max_candidates=int(max_cand),
                    )
                    hotel_note = " ＋ 宿1回" if do_hotels else ""
                    if total_preview > len(sampled_preview):
                        st.caption(
                            f"※API消費を抑えるため、全{total_preview}パターン中 {len(sampled_preview)}パターンを均等抽出して比較します{hotel_note}。"
                        )
                    else:
                        st.caption(
                            f"比較対象: 全{total_preview}パターン（API消費: 航空券{total_preview}回{hotel_note}）"
                        )
                except ValueError as exc:
                    preview_valid = False
                    st.warning(str(exc))
            elif do_flights:
                hotel_note = " ＋ 宿1回" if do_hotels else ""
                st.caption(f"新幹線・電車・路線バスで最適経路を算出します（SerpApi消費: 0回{hotel_note}）")
            elif do_hotels:
                st.caption("宿のみ検索（API消費: 1回）")

            b_col1, b_col2, b_col3 = st.columns([1.3, 1.0, 1.1])
            run_search = b_col1.form_submit_button(
                "最安日程・概算を検索",
                type="primary",
                use_container_width=True,
            )
            run_hotel_only = b_col2.form_submit_button(
                "宿のみ検索",
                use_container_width=True,
            )
            force_refresh = b_col3.form_submit_button(
                "最新価格で再検索",
                use_container_width=True,
                disabled=not has_saved,
            )

        if run_search or run_hotel_only or force_refresh:
            eff_do_flights = False if run_hotel_only else bool(do_flights)
            eff_do_hotels = True if run_hotel_only else bool(do_hotels)

            if not eff_do_flights and not eff_do_hotels:
                st.error("「移動方法を検索する」または「宿も一緒に検索する」の少なくとも1つにチェックを入れてください。")
            elif eff_do_flights and not selected_modes:
                st.error("「飛行機」または「それ以外（新幹線・電車・路線バス）」の少なくとも1つを選択してください。")
            elif eff_do_flights and use_plane and not preview_valid:
                st.error("候補期間を希望泊数以上に設定してから検索してください。")
            elif eff_do_flights and use_plane and (len(dep_code) != 3 or not dep_code.isalpha() or len(arr_code) != 3 or not arr_code.isalpha()):
                st.error("出発空港・到着空港は3文字のアルファベット（IATAコード: 例 HND, CTS）で入力してください。")
            else:
                amenities_ids: list[int] = []
                if h_wifi:
                    amenities_ids.append(35)
                if h_breakfast:
                    amenities_ids.append(9)
                if h_parking:
                    amenities_ids.append(1)
                if h_spa:
                    amenities_ids.append(10)
                if h_pool:
                    amenities_ids.append(4)
                if h_fitness:
                    amenities_ids.append(7)
                if h_pet:
                    amenities_ids.append(19)
                if h_ac:
                    amenities_ids.append(40)

                try:
                    res = client.search_flights(
                        trip_id,
                        {
                            "departure_id": dep_code if len(dep_code) == 3 else "HND",
                            "arrival_id": arr_code if len(arr_code) == 3 else "CTS",
                            "start_date": start_d.isoformat(),
                            "end_date": end_d.isoformat(),
                            "nights": int(nights_in),
                            "adults": int(adults_in),
                            "flexible_nights": bool(flex_in),
                            "max_candidates": int(max_cand),
                            "force_refresh": bool(force_refresh),
                            "search_flights": eff_do_flights,
                            "transit_origin": transit_orig.strip(),
                            "transit_destination": transit_dest.strip(),
                            "transport_modes": selected_modes or ["飛行機", "新幹線", "電車", "路線バス"],
                            "transport_sort_by": t_sort_opts[t_sort_lbl],
                            "preferred_transport": None if pref_lbl == "指定なし" else pref_lbl,
                            "nonstop_only": bool(nonstop_only),
                            "stops": None if nonstop_only else (stops_opts[stops_lbl] or None),
                            "carry_on_bags": bool(carry_on_bags),
                            "travel_class": travel_class_opts[travel_class_lbl],
                            "flight_max_price": int(flight_max_p) if flight_max_p > 0 else None,
                            "search_hotels": eff_do_hotels,
                            "hotel_query": hotel_q.strip(),
                            "hotel_free_cancellation": bool(h_free_cancel),
                            "hotel_smoke_free": bool(h_smoke_free),
                            "hotel_amenities": amenities_ids,
                            "hotel_max_price": int(hotel_max_p) if hotel_max_p > 0 else None,
                            "hotel_min_rating": rating_opts[rating_lbl],
                            "hotel_class": class_opts[class_lbl],
                            "hotel_sort_by": sort_opts[sort_lbl],
                        },
                    )
                    got_flights = eff_do_flights and bool(res.get("candidates") or res.get("transit_routes"))
                    got_hotels = eff_do_hotels and bool((res.get("hotel_search") or {}).get("properties"))
                    if got_flights or got_hotels:
                        st.session_state[f"fs_last_result_{trip_id}"] = res
                        st.session_state.pop(f"fs_error_{trip_id}", None)
                        if res.get("error") or (res.get("hotel_search") or {}).get("error"):
                            st.toast("一部取得できた検索結果を保存しました。")
                        else:
                            st.toast("航空券・宿の検索結果を保存しました。")
                        st.rerun()
                    else:
                        hotel_err = (res.get("hotel_search") or {}).get("error")
                        combined_err = " / ".join(
                            msg for msg in (res.get("error"), hotel_err) if msg
                        ) or "検索結果を取得できませんでした。"
                        st.session_state[f"fs_error_{trip_id}"] = {
                            "error": combined_err,
                            "fallback_url": res.get("fallback_url")
                            or build_google_flights_url(
                                dep_code, arr_code, start_d, start_d + timedelta(days=int(nights_in)), int(adults_in)
                            ),
                            "hotel_fallback_url": (res.get("hotel_search") or {}).get("fallback_url")
                            or build_google_hotels_url(
                                hotel_q, start_d, start_d + timedelta(days=int(nights_in)), int(adults_in)
                            ),
                        }
                except ApiClientError as exc:
                    st.session_state[f"fs_error_{trip_id}"] = {
                        "error": str(exc),
                        "fallback_url": build_google_flights_url(
                            dep_code, arr_code, start_d, start_d + timedelta(days=int(nights_in)), int(adults_in)
                        ),
                        "hotel_fallback_url": build_google_hotels_url(
                            hotel_q, start_d, start_d + timedelta(days=int(nights_in)), int(adults_in)
                        ),
                    }

        last_err = st.session_state.get(f"fs_error_{trip_id}")
        if last_err:
            st.error(last_err["error"])
            fb1, fb_h, fb2 = st.columns([1.2, 1.2, 2.0])
            fb1.link_button(
                "Google Flights で直接検索",
                last_err["fallback_url"],
                use_container_width=True,
            )
            if last_err.get("hotel_fallback_url"):
                fb_h.link_button(
                    "Google Hotels で直接検索",
                    last_err["hotel_fallback_url"],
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

        if has_saved_transit:
            transit_routes = saved_results.get("transit_routes") or []
            best_route = saved_results.get("best_transit_route") or transit_routes[0]
            sort_mode_lbl = {
                "cheapest": "価格が安い順",
                "fastest": "時間が早い順",
                "priority": "優先交通手段順",
            }.get(saved_results.get("transport_sort_by") or "cheapest", "価格が安い順")
            pref_txt = (
                f"（優先: {saved_results['preferred_transport']}）"
                if saved_results.get("preferred_transport")
                else ""
            )

            with st.container(border=True):
                st.markdown(
                    f"**最適な移動経路（{sort_mode_lbl}{pref_txt}）:** "
                    f"**{best_route['mode']}** | `{best_route['route_summary']}`"
                )
                tr1, tr2, tr3 = st.columns([1.2, 1.2, 1.5])
                tr1.metric("往復概算金額", f"¥{best_route['estimated_cost']:,}")
                tr2.metric("片道所要時間目安", best_route["duration_label"])
                if tr3.button(
                    "この経路・概算を計画に反映",
                    key=f"apply_best_transit_{trip_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        client.update_trip(
                            trip_id,
                            {
                                "confirmed_start_date": best_route["outbound_date"],
                                "nights": int(best_route["nights"]),
                                "estimated_flight_price": int(best_route["estimated_cost"]),
                            },
                        )
                        tr_nights = int(best_route["nights"])
                        client.create_booking(
                            trip_id,
                            {
                                "type": best_route["booking_type"],
                                "title": f"往路 {best_route['mode']} {best_route['route_summary']}",
                                "cost": int(best_route["estimated_cost"]),
                                "booking_url": best_route["url"],
                                "memo": f"{sort_mode_lbl}で最適経路として選択（{best_route['duration_label']}）",
                                "date": best_route["outbound_date"],
                                "day_number": 1,
                            },
                        )
                        if best_route.get("return_date"):
                            client.create_booking(
                                trip_id,
                                {
                                    "type": best_route["booking_type"],
                                    "title": f"復路 {best_route['mode']} {best_route['route_summary']}",
                                    "cost": 0,
                                    "booking_url": best_route["url"],
                                    "memo": f"復路（往復概算は往路に計上 / {best_route['duration_label']}）",
                                    "date": best_route["return_date"],
                                    "day_number": tr_nights + 1,
                                },
                            )
                        st.toast(f"最適経路（{best_route['mode']}・往復）を計画・予約に反映しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

            st.markdown("##### 移動方法 比較一覧")
            plane_route = next((r for r in transit_routes if r["mode"] == "飛行機"), None)
            best_other = next((r for r in transit_routes if r["mode"] != "飛行機"), None)
            if plane_route and best_other:
                with st.container(border=True):
                    st.markdown("**飛行機 vs それ以外（所要時間・金額比較）**")
                    cmp1, cmp2 = st.columns(2, gap="medium")
                    cost_diff = best_other["estimated_cost"] - plane_route["estimated_cost"]
                    time_diff = best_other["duration_minutes"] - plane_route["duration_minutes"]
                    with cmp1:
                        st.markdown(f"**飛行機**（{plane_route['route_summary']}）")
                        st.metric("往復金額", f"¥{plane_route['estimated_cost']:,}")
                        st.metric("片道所要時間", plane_route["duration_label"])
                    with cmp2:
                        st.markdown(
                            f"**それ以外: {best_other['mode']}**（{best_other['route_summary']}）"
                        )
                        st.metric(
                            "往復金額",
                            f"¥{best_other['estimated_cost']:,}",
                            delta=f"飛行機より ¥{abs(cost_diff):,} {'高い' if cost_diff > 0 else '安い'}"
                            if cost_diff != 0
                            else "同額",
                            delta_color="inverse" if cost_diff > 0 else "normal",
                        )
                        st.metric(
                            "片道所要時間",
                            best_other["duration_label"],
                            delta=f"飛行機より {abs(time_diff)}分 {'遅い' if time_diff > 0 else '早い'}"
                            if time_diff != 0
                            else "同じ",
                            delta_color="inverse" if time_diff > 0 else "normal",
                        )

            for idx, rt in enumerate(transit_routes, start=1):
                tc1, tc2, tc3, tc4, tc5 = st.columns([0.5, 1.6, 1.1, 1.0, 1.1])
                tc1.markdown(f"**#{idx}**")
                tc2.markdown(f"**{rt['mode']}**（{rt['route_summary']}）")
                tc3.markdown(rt["duration_label"])
                tc4.markdown(f"**¥{rt['estimated_cost']:,}**")
                tc5.link_button("確認・予約", rt["url"], use_container_width=True)

        if has_saved_flights:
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
                ch_time_parts: list[str] = []
                if cheapest.get("outbound_departure_time") or cheapest.get("outbound_arrival_time"):
                    ch_time_parts.append(
                        f"往路 {cheapest.get('outbound_departure_time', '')}→{cheapest.get('outbound_arrival_time', '')}"
                    )
                if cheapest.get("return_departure_time") or cheapest.get("return_arrival_time"):
                    ch_time_parts.append(
                        f"復路 {cheapest.get('return_departure_time', '')}→{cheapest.get('return_arrival_time', '')}"
                    )
                if ch_time_parts:
                    st.caption("最安便時刻: " + " / ".join(ch_time_parts))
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
                        out_t_lbl = (
                            f" {cheapest.get('outbound_departure_time', '')}→{cheapest.get('outbound_arrival_time', '')}"
                            if cheapest.get("outbound_departure_time") or cheapest.get("outbound_arrival_time")
                            else ""
                        )
                        ret_t_lbl = (
                            f" {cheapest.get('return_departure_time', '')}→{cheapest.get('return_arrival_time', '')}"
                            if cheapest.get("return_departure_time") or cheapest.get("return_arrival_time")
                            else ""
                        )
                        client.create_booking(
                            trip_id,
                            {
                                "type": "飛行機",
                                "title": f"往路航空券 {dep_lbl}→{arr_lbl}{airline_lbl}",
                                "cost": int(cheapest["lowest_price"]),
                                "booking_url": cheapest["google_flights_url"],
                                "memo": f"SerpApi最安候補 往路{out_t_lbl} ({c_out}〜{c_ret})".strip(),
                                "date": cheapest["outbound_date"],
                                "day_number": 1,
                            },
                        )
                        client.create_booking(
                            trip_id,
                            {
                                "type": "飛行機",
                                "title": f"復路航空券 {arr_lbl}→{dep_lbl}{airline_lbl}",
                                "cost": 0,
                                "booking_url": cheapest["google_flights_url"],
                                "memo": f"SerpApi最安候補 復路{ret_t_lbl}（往復合計は往路に計上 / {c_out}〜{c_ret}）".strip(),
                                "date": cheapest["return_date"],
                                "day_number": c_nights + 1,
                            },
                        )
                        st.toast("最安日程と往復航空券を計画・予約に反映しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

            st.markdown("##### 航空券 比較候補一覧")
            for idx, cand in enumerate(candidates[:5], start=1):
                r1, r2, r3, r4, r5 = st.columns([0.5, 2.2, 0.8, 1.1, 1.2])
                r1.markdown(f"**#{idx}**")
                cand_time = (
                    f"（往路 {cand.get('outbound_departure_time', '')}→{cand.get('outbound_arrival_time', '')}）"
                    if cand.get("outbound_departure_time") or cand.get("outbound_arrival_time")
                    else ""
                )
                r2.markdown(
                    f"{_format_ja_date(cand['outbound_date'])} 〜 {_format_ja_date(cand['return_date'])}{cand_time}"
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
        elif isinstance(saved_results, dict) and saved_results.get("error"):
            st.warning(f"航空券検索（SerpApi）: {saved_results['error']}")
            if saved_results.get("fallback_url"):
                st.link_button(
                    "Google Flights で直接検索",
                    saved_results["fallback_url"],
                )

        if has_saved_hotels:
            props = saved_hotel_search.get("properties") or []
            st.markdown(
                f"##### 宿 検索結果一覧（{saved_hotel_search['query']} / {saved_hotel_search['check_in_date']} 〜 {saved_hotel_search['check_out_date']}）"
            )
            for idx, prop in enumerate(props[:5], start=1):
                h_total = prop.get("total_rate")
                h_night = prop.get("rate_per_night")
                cost_val = h_total if h_total is not None else (h_night or 0)
                price_str = (
                    f"合計 ¥{h_total:,}"
                    if h_total is not None
                    else (f"1泊 ¥{h_night:,}" if h_night is not None else "価格要確認")
                )
                badges: list[str] = []
                if prop.get("hotel_class"):
                    badges.append(f"{prop['hotel_class']}つ星")
                if prop.get("overall_rating") is not None:
                    badges.append(f"★{prop['overall_rating']}")
                if prop.get("free_cancellation"):
                    badges.append("無料キャンセル")
                badge_txt = " / ".join(badges) if badges else "-"

                hc1, hc2, hc3, hc4, hc5 = st.columns([0.5, 2.1, 1.3, 1.0, 1.1])
                hc1.markdown(f"**#{idx}**")
                hc2.markdown(f"**{prop['name']}**")
                hc3.markdown(f"{price_str}（{badge_txt}）")
                hc4.link_button("詳細", prop["link"], use_container_width=True)
                if hc5.button(
                    "予約に仮登録",
                    key=f"hs_add_booking_{trip_id}_{idx}",
                    use_container_width=True,
                ):
                    try:
                        client.create_booking(
                            trip_id,
                            {
                                "type": "宿",
                                "title": prop["name"],
                                "cost": int(cost_val),
                                "booking_url": prop["link"],
                                "memo": f"SerpApi宿検索 ({badge_txt})",
                                "date": saved_hotel_search["check_in_date"],
                                "day_number": 1,
                            },
                        )
                        st.toast(f"「{prop['name']}」を宿予約に仮登録しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

            h_searched_txt = _format_searched_at(saved_hotel_search.get("searched_at"))
            st.caption(
                f"{h_searched_txt} | ※宿泊料金・空室状況は検索時点の概算であり、予約時に変動する可能性があります。"
            )
        elif isinstance(saved_hotel_search, dict) and saved_hotel_search.get("error"):
            st.warning(f"宿検索: {saved_hotel_search['error']}")
            if saved_hotel_search.get("fallback_url"):
                st.link_button(
                    "Google Hotels で直接検索",
                    saved_hotel_search["fallback_url"],
                )


def _format_short_ja_date(iso_str: str) -> str:
    d = date.fromisoformat(iso_str)
    return f"{d.month}/{d.day}({_WEEKDAY_JA[d.weekday()]})"


def _build_ranked_date_rows(
    client: ApiClient,
    trip: dict[str, Any],
) -> list[dict[str, Any]]:
    """Combine date patterns, registered prices, SerpApi flight results, and weekday estimates."""
    trip_id = trip["id"]
    patterns = client.get_date_patterns(trip_id)
    try:
        rec = client.get_recommendations(trip_id)
    except ApiClientError:
        rec = None

    saved_flights = trip.get("flight_search_results")
    flight_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    if isinstance(saved_flights, dict):
        for cand in saved_flights.get("candidates") or []:
            out_d = cand.get("outbound_date")
            ret_d = cand.get("return_date")
            if out_d and ret_d and (out_d, ret_d) not in flight_by_pair:
                flight_by_pair[(out_d, ret_d)] = cand

    base_tr = 0
    base_lo = 0
    if isinstance(rec, dict):
        t_opts = rec.get("transport_options") or []
        l_opts = rec.get("lodging_options") or []
        if t_opts:
            base_tr = int(t_opts[0].get("estimated_cost") or 0)
        if l_opts:
            base_lo = int(l_opts[0].get("total_cost") or 0)

    rows: list[dict[str, Any]] = []
    for pat in patterns:
        s_iso = pat["start_date"]
        e_iso = pat["end_date"]
        nights = int(pat["nights"])
        s_d = date.fromisoformat(s_iso)
        weekend_nights = sum(
            1 for i in range(nights) if (s_d + timedelta(days=i)).weekday() in (4, 5)
        )
        f_cand = flight_by_pair.get((s_iso, e_iso))

        if pat.get("has_price") and pat.get("total_cost") is not None:
            eff_cost: int | None = int(pat["total_cost"])
            cost_source = "実価格登録"
            has_actual = True
        elif f_cand is not None and f_cand.get("lowest_price") is not None:
            flight_p = int(f_cand["lowest_price"])
            lo_est = round(base_lo * (1.0 + 0.18 * weekend_nights) / 100) * 100 if base_lo else 0
            eff_cost = flight_p + lo_est
            cost_source = f"航空券実測 ¥{flight_p:,}＋宿目安" if lo_est else "航空券実測"
            has_actual = True
        elif base_tr or base_lo:
            tr_est = round(base_tr * (1.0 + 0.12 * weekend_nights) / 100) * 100
            lo_est = round(base_lo * (1.0 + 0.22 * weekend_nights) / 100) * 100
            eff_cost = tr_est + lo_est
            cost_source = "曜日傾向目安"
            has_actual = False
        else:
            eff_cost = None
            cost_source = "未計測"
            has_actual = False

        rows.append(
            {
                **pat,
                "weekend_nights": weekend_nights,
                "effective_cost": eff_cost,
                "cost_source": cost_source,
                "has_actual": has_actual,
            }
        )

    rows.sort(
        key=lambda r: (
            0 if r["has_actual"] else 1,
            r["effective_cost"] if r["effective_cost"] is not None else 10**12,
            r["weekend_nights"],
            r["start_date"],
        )
    )
    for rank_idx, row in enumerate(rows, start=1):
        row["rank"] = rank_idx
    return rows


def _render_best_and_other_dates_section(client: ApiClient, trip: dict[str, Any]) -> None:
    """Render the #1 cheapest date prominently and other candidate dates compactly below the budget box."""
    trip_id = trip["id"]
    try:
        rows = _build_ranked_date_rows(client, trip)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not rows:
        st.info(
            "現在の探索期間・泊数に一致する日程候補がありません。"
            "上の「旅行の条件を設定・変更」から期間や泊数を見直してください。"
        )
        return

    best = rows[0]
    best_cost = best.get("effective_cost")
    priced_vals = [int(r["effective_cost"]) for r in rows if r.get("effective_cost") is not None]
    max_cost = max(priced_vals) if priced_vals else None
    savings = (
        max_cost - best_cost
        if (max_cost is not None and best_cost is not None and max_cost > best_cost)
        else 0
    )

    best_range = f"{_format_ja_date(best['start_date'])} 〜 {_format_ja_date(best['end_date'])}"
    cost_txt = f"¥{best_cost:,}" if best_cost is not None else "価格未入力"
    savings_txt = f"最高値の日程より ¥{savings:,} お得" if savings > 0 else "探索期間内で最安候補"
    wk_note = (
        "金曜・土曜泊なし（平日中心）"
        if best["weekend_nights"] == 0
        else f"金曜・土曜泊 {best['weekend_nights']}泊含む"
    )
    badge_txt = "1番いい日程（最安おすすめ）・確定中" if best.get("is_confirmed") else "1番いい日程（最安おすすめ）"
    confirmed_other_note = ""
    if trip.get("confirmed_start_date") and not best.get("is_confirmed"):
        c_s = trip["confirmed_start_date"]
        c_e = (date.fromisoformat(c_s) + timedelta(days=int(trip["nights"]))).isoformat()
        confirmed_other_note = f" ｜ 現在の確定日程: {_format_short_ja_date(c_s)} 〜 {_format_short_ja_date(c_e)}"

    hero_l, hero_r = st.columns([3.4, 1.1], vertical_alignment="center")
    hero_l.markdown(
        f"""
        <div style="background:linear-gradient(135deg,#ECFDF5 0%,#EFF6FF 100%);
                    border:2px solid #10B981;border-radius:14px;padding:14px 18px;margin:4px 0 8px 0;">
          <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">
            <span style="background:#059669;color:#FFFFFF;padding:3px 10px;border-radius:999px;font-size:12px;font-weight:700;">
              {html.escape(badge_txt)}
            </span>
            <span style="font-size:12.5px;color:#047857;font-weight:700;">{html.escape(savings_txt)}</span>
          </div>
          <div style="font-size:1.38rem;font-weight:800;color:#0F172A;margin:8px 0 4px 0;line-height:1.25;">
            {html.escape(best_range)}（{best['nights']}泊{best['nights'] + 1}日）
          </div>
          <div style="font-size:0.95rem;color:#334155;">
            目安合計: <strong style="color:#0F766E;font-size:1.15rem;">{html.escape(cost_txt)}</strong>
            <span style="font-size:0.84rem;color:#475569;">
              （{html.escape(best['cost_source'])} / {html.escape(wk_note)}{html.escape(confirmed_other_note)}）
            </span>
          </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if best.get("is_confirmed"):
        hero_r.button(
            "確定済み",
            key=f"best_date_confirm_btn_{trip_id}",
            disabled=True,
            use_container_width=True,
        )
    else:
        if hero_r.button(
            "この日程で確定",
            key=f"best_date_confirm_btn_{trip_id}",
            type="primary",
            use_container_width=True,
        ):
            try:
                client.update_trip(trip_id, {"confirmed_start_date": best["start_date"]})
                st.toast(f"日程を {best['start_date']} 〜 {best['end_date']} で確定しました！")
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))

    other_rows = rows[1:]
    if other_rows:
        st.caption(f"他の候補日程（安い順・全{len(rows)}件）")
        preview_others = other_rows[:4]
        cols = st.columns(len(preview_others), gap="small")
        for col, row in zip(cols, preview_others):
            s_iso = row["start_date"]
            e_iso = row["end_date"]
            r_cost = row.get("effective_cost")
            is_conf = bool(row.get("is_confirmed"))
            border_css = "2px solid #3B82F6" if is_conf else "1px solid #E2E8F0"
            bg_css = "#EFF6FF" if is_conf else "#FFFFFF"
            wk_lbl = "平日のみ" if row["weekend_nights"] == 0 else f"金土{row['weekend_nights']}泊"
            diff_txt = (
                f"+¥{r_cost - best_cost:,}"
                if (r_cost is not None and best_cost is not None and r_cost > best_cost)
                else ""
            )
            cost_line = f"¥{r_cost:,}" if r_cost is not None else "未入力"
            date_lbl = f"{_format_short_ja_date(s_iso)}〜{_format_short_ja_date(e_iso)}"
            rank_tag = f"#{row['rank']} 確定中" if is_conf else f"#{row['rank']}"

            with col:
                st.markdown(
                    f"""
                    <div style="border:{border_css};background:{bg_css};border-radius:10px;
                                padding:8px 10px;margin-bottom:4px;">
                      <div style="display:flex;justify-content:space-between;align-items:center;
                                  font-size:11px;color:#64748B;margin-bottom:2px;">
                        <strong style="color:#334155;">{html.escape(rank_tag)}</strong>
                        <span>{html.escape(wk_lbl)}</span>
                      </div>
                      <div style="font-size:0.84rem;font-weight:700;color:#0F172A;white-space:nowrap;
                                  overflow:hidden;text-overflow:ellipsis;">
                        {html.escape(date_lbl)}
                      </div>
                      <div style="font-size:0.8rem;color:#0F766E;font-weight:700;margin-top:2px;">
                        {html.escape(cost_line)}
                        <span style="font-weight:400;font-size:11px;color:#64748B;">{html.escape(diff_txt)}</span>
                      </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if is_conf:
                    st.button(
                        "確定中",
                        key=f"other_date_conf_{trip_id}_{s_iso}",
                        disabled=True,
                        use_container_width=True,
                    )
                else:
                    if st.button(
                        "この日程に確定",
                        key=f"other_date_conf_{trip_id}_{s_iso}",
                        use_container_width=True,
                    ):
                        try:
                            client.update_trip(trip_id, {"confirmed_start_date": s_iso})
                            st.toast(f"日程を {s_iso} 〜 {e_iso} で確定しました！")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

    with st.expander(f"すべての候補日程（全{len(rows)}件）を見る・実価格を入力", expanded=False):
        for row in rows:
            s_iso = row["start_date"]
            e_iso = row["end_date"]
            r_cost = row.get("effective_cost")
            price_str = f"¥{r_cost:,}（{row['cost_source']}）" if r_cost is not None else "価格未入力"
            wk_lbl = "平日中心" if row["weekend_nights"] == 0 else f"金土{row['weekend_nights']}泊"
            r1, r2, r3 = st.columns([2.2, 1.3, 1.0])
            r1.markdown(
                f"**#{row['rank']}** `{_format_ja_date(s_iso)}` 〜 `{_format_ja_date(e_iso)}`（{wk_lbl}）"
            )
            r2.markdown(f"**{price_str}**")
            if row.get("is_confirmed"):
                r3.button(
                    "確定中",
                    key=f"all_date_conf_{trip_id}_{s_iso}",
                    disabled=True,
                    use_container_width=True,
                )
            elif r3.button(
                "確定する",
                key=f"all_date_conf_{trip_id}_{s_iso}",
                use_container_width=True,
            ):
                try:
                    client.update_trip(trip_id, {"confirmed_start_date": s_iso})
                    st.toast(f"日程を {s_iso} 〜 {e_iso} で確定しました！")
                    st.rerun()
                except ApiClientError as exc:
                    st.error(str(exc))

            urls = row["search_urls"]
            lc = st.columns(4)
            lc[0].link_button("Google Flights", urls["google_flights"], use_container_width=True)
            lc[1].link_button("Skyscanner", urls["skyscanner"], use_container_width=True)
            lc[2].link_button("楽天トラベル", urls["rakuten_travel"], use_container_width=True)
            lc[3].link_button("Google Hotels", urls["google_hotels"], use_container_width=True)

            with st.form(f"inline_date_price_{trip_id}_{s_iso}"):
                pc1, pc2, pc3, pc4 = st.columns([1.0, 1.0, 1.6, 1.0])
                t_in = pc1.number_input(
                    "交通費(円)",
                    min_value=0,
                    step=500,
                    value=int(row["transport_cost"] or 0),
                    key=f"id_t_{trip_id}_{s_iso}",
                )
                l_in = pc2.number_input(
                    "宿代(円)",
                    min_value=0,
                    step=500,
                    value=int(row["lodging_cost"] or 0),
                    key=f"id_l_{trip_id}_{s_iso}",
                )
                m_in = pc3.text_input(
                    "メモ",
                    value=row.get("memo") or "",
                    key=f"id_m_{trip_id}_{s_iso}",
                )
                if pc4.form_submit_button("価格を保存", use_container_width=True):
                    try:
                        client.upsert_date_candidate(
                            trip_id,
                            {
                                "start_date": s_iso,
                                "end_date": e_iso,
                                "transport_cost": int(t_in),
                                "lodging_cost": int(l_in),
                                "memo": m_in,
                            },
                        )
                        client.invalidate_tags(f"recommendations:{trip_id}")
                        st.toast("実価格を保存しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))


def _build_member_trip(
    trip: dict[str, Any], member: dict[str, Any] | None
) -> dict[str, Any]:
    """共有の trip に、選択中メンバーの個人設定（出発地・予算・航空券）を上書きする."""
    merged = dict(trip)
    if not member:
        return merged
    for key in (
            "origin",
            "budget",
            "estimated_flight_price",
            "flight_search_results",
            "flight_searched_at",
        ):
            if member.get(key) is not None:
                merged[key] = member[key]
            if member.get("origin") and member.get("origin") != trip.get("origin"):
                if member.get("flight_search_results") is None:
                    merged["flight_search_results"] = None
                    merged["flight_searched_at"] = None
                    merged["estimated_flight_price"] = None
            return merged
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

    # 個人プラン切り替え
    try:
        members = client.list_members(trip_id)
    except ApiClientError:
        members = []

    active_member: dict[str, Any] | None = None
    if members:
        member_names = [m["name"] for m in members]
        default_name = st.session_state.get("current_member_name")
        default_idx = member_names.index(default_name) if default_name in member_names else 0
        selected_name = st.selectbox(
            "表示・編集するメンバー（出発地・予算が個人別に切り替わります）",
            options=member_names,
            index=default_idx,
            key=f"plan_active_member_{trip_id}",
        )
        st.session_state["current_member_name"] = selected_name
        active_member = next((m for m in members if m["name"] == selected_name), None)

    effective_trip = _build_member_trip(trip, active_member)

    try:
        summary = client.get_summary(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    budget = int(effective_trip.get("budget") or 0)
    total_est = summary["total_estimated"]
    remaining = budget - total_est

    _render_share_and_members_panel(
        client,
        effective_trip,
        total_estimated=total_est,
        on_left=lambda: on_navigate("home"),
    )

    _render_trip_condition_editor(client, effective_trip, active_member=active_member)

    # Real-time compact budget meter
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

    _render_best_and_other_dates_section(client, effective_trip)

    _render_recommendations_panel(client, effective_trip)

    st.divider()

    render_itinerary_tab(
        client,
        effective_trip,
        on_navigate=on_navigate,
        show_budget_meter=False,
    )