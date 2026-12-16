"""Tab 3: Timeline-free Day Board (editable lodging, meals, spots, bookings, budget meter, day albums)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable
from urllib.parse import quote

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError

WISH_CATEGORIES = ["宿", "食", "場所", "体験"]
BUDGET_TIERS = ["無料", "安い", "高め"]
BOOKING_TYPES = ["宿", "食事", "飛行機", "新幹線", "その他"]

ADD_ITEM_KINDS: list[tuple[str, str, str]] = [
    ("宿（予定・候補）", "wish", "宿"),
    ("食事（予定・候補）", "wish", "食"),
    ("行きたい場所（予定・候補）", "wish", "場所"),
    ("体験・やること（予定・候補）", "wish", "体験"),
    ("宿（予約済み）", "booking", "宿"),
    ("食事（予約済み）", "booking", "食事"),
    ("飛行機（予約済み）", "booking", "飛行機"),
    ("新幹線（予約済み）", "booking", "新幹線"),
    ("その他（予約済み）", "booking", "その他"),
]


def _build_day_route_url(trip: dict[str, Any], day_wishes: list[dict[str, Any]]) -> str | None:
    """Build a Google Maps multi-stop directions URL when a day has 2+ spots."""
    dest = (trip.get("destination") or "").strip()
    places: list[str] = []
    for w in day_wishes:
        name = (w.get("name") or "").strip()
        if not name:
            continue
        area = (w.get("area") or "").strip()
        hint = area or dest
        query = f"{name} {hint}".strip() if hint and hint not in name else name
        places.append(query)
    if len(places) < 2:
        return None
    origin = quote(places[0])
    destination = quote(places[-1])
    waypoints = ""
    if len(places) > 2:
        waypoints = f"&waypoints={quote('|'.join(places[1:-1]))}"
    return f"https://www.google.com/maps/dir/?api=1&origin={origin}&destination={destination}{waypoints}"


def _render_booking_card_in_day(
    client: ApiClient,
    booking: dict[str, Any],
    trip: dict[str, Any],
    scope_key: str,
    total_days: int,
) -> None:
    """Render an editable booking card (lodging, meal, transport, etc.) inside a day column or tray."""
    bid = booking["id"]
    edit_flag_key = f"itinerary_edit_booking_{bid}"
    is_editing = st.session_state.get(edit_flag_key, False)
    is_lodging = booking["type"] == "宿"

    with st.container(border=True):
        prefix = "予約済み" if is_lodging else booking["type"]
        date_txt = f" | {booking['date']}" if booking.get("date") else ""
        st.markdown(f"**[{prefix}] {booking['title']}**（¥{booking['cost']:,}{date_txt}）")
        if booking.get("memo"):
            st.caption(booking["memo"])
        if booking.get("booking_url"):
            st.markdown(f"[予約リンクを開く]({booking['booking_url']})")

        btn_c1, btn_c2 = st.columns(2)
        if btn_c1.button(
            "閉じる" if is_editing else "編集",
            key=f"edit_booking_toggle_{scope_key}_{bid}",
            use_container_width=True,
        ):
            st.session_state[edit_flag_key] = not is_editing
            st.rerun()
        if btn_c2.button(
            "削除",
            key=f"del_booking_day_{scope_key}_{bid}",
            use_container_width=True,
        ):
            try:
                client.delete_booking(bid)
                st.session_state.pop(edit_flag_key, None)
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))

        if is_editing:
            day_options: list[int | None] = [None] + list(range(1, total_days + 1))
            cur_day = booking.get("day_number")
            day_idx = day_options.index(cur_day) if cur_day in day_options else 0
            type_idx = (
                BOOKING_TYPES.index(booking["type"])
                if booking["type"] in BOOKING_TYPES
                else len(BOOKING_TYPES) - 1
            )
            default_d = (
                date.fromisoformat(booking["date"])
                if booking.get("date")
                else (
                    date.fromisoformat(trip["confirmed_start_date"])
                    if trip.get("confirmed_start_date")
                    else date.fromisoformat(trip["start_window"])
                )
            )

            with st.form(f"edit_booking_form_{scope_key}_{bid}"):
                new_title = st.text_input(
                    "タイトル*",
                    value=booking["title"],
                    key=f"eb_title_{scope_key}_{bid}",
                )
                fc1, fc2 = st.columns(2)
                new_type = fc1.selectbox(
                    "種別",
                    options=BOOKING_TYPES,
                    index=type_idx,
                    key=f"eb_type_{scope_key}_{bid}",
                )
                new_cost = fc2.number_input(
                    "金額 (円)",
                    min_value=0,
                    step=100,
                    value=int(booking["cost"]),
                    key=f"eb_cost_{scope_key}_{bid}",
                )
                fd1, fd2 = st.columns(2)
                new_day = fd1.selectbox(
                    "配置日",
                    options=day_options,
                    index=day_idx,
                    format_func=lambda d: "指定なし" if d is None else f"{d}日目",
                    key=f"eb_day_{scope_key}_{bid}",
                )
                use_date = fd2.checkbox(
                    "利用日を指定",
                    value=bool(booking.get("date")),
                    key=f"eb_use_date_{scope_key}_{bid}",
                )
                new_date = st.date_input(
                    "利用日",
                    value=default_d,
                    key=f"eb_date_{scope_key}_{bid}",
                )
                new_url = st.text_input(
                    "予約URL",
                    value=booking.get("booking_url") or "",
                    key=f"eb_url_{scope_key}_{bid}",
                )
                new_memo = st.text_input(
                    "メモ",
                    value=booking.get("memo") or "",
                    key=f"eb_memo_{scope_key}_{bid}",
                )

                sc1, sc2 = st.columns(2)
                saved = sc1.form_submit_button(
                    "保存", type="primary", use_container_width=True
                )
                cancelled = sc2.form_submit_button(
                    "キャンセル", use_container_width=True
                )

                if cancelled:
                    st.session_state[edit_flag_key] = False
                    st.rerun()

                if saved:
                    if not new_title.strip():
                        st.error("タイトルを入力してください。")
                    else:
                        payload: dict[str, Any] = {
                            "type": new_type,
                            "title": new_title.strip(),
                            "cost": int(new_cost),
                            "booking_url": new_url.strip(),
                            "memo": new_memo.strip(),
                        }
                        if new_day is None:
                            payload["clear_day_number"] = True
                        else:
                            payload["day_number"] = new_day

                        if use_date:
                            payload["date"] = new_date.isoformat()
                        else:
                            payload["clear_date"] = True

                        try:
                            client.update_booking(bid, payload)
                            st.session_state[edit_flag_key] = False
                            st.toast("予約項目を更新しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))


def _render_wish_card_in_day(
    client: ApiClient,
    item: dict[str, Any],
    current_day: int,
    total_days: int,
    *,
    is_lodging: bool = False,
) -> None:
    """Render an editable Wish card (lodging candidate, meal, spot, experience) inside a day column."""
    wid = item["id"]
    edit_flag_key = f"itinerary_edit_wish_{wid}"
    is_editing = st.session_state.get(edit_flag_key, False)
    area_txt = f" | {item['area']}" if item.get("area") else ""
    tier_txt = f" | {item['budget_tier']}" if item.get("budget_tier") else ""
    prefix = "[候補] " if is_lodging else ""

    with st.container(border=True):
        st.markdown(
            f"**{prefix}{item['name']}**（¥{item['estimated_cost']:,}{area_txt}{tier_txt}）"
        )
        if item.get("memo"):
            st.caption(item["memo"])
        if item.get("url"):
            st.markdown(f"[リンクを開く]({item['url']})")

        act1, act2 = st.columns(2)
        if act1.button(
            "閉じる" if is_editing else "編集",
            key=f"edit_wish_toggle_{current_day}_{wid}",
            use_container_width=True,
        ):
            st.session_state[edit_flag_key] = not is_editing
            st.rerun()
        if act2.button(
            "削除",
            key=f"del_wish_day_{current_day}_{wid}",
            use_container_width=True,
        ):
            try:
                client.delete_wish_item(wid)
                st.session_state.pop(edit_flag_key, None)
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))

        move_choices = [None] + [d for d in range(1, total_days + 1) if d != current_day]
        mc1, mc2 = st.columns([2, 1])
        target_day = mc1.selectbox(
            "移動先",
            options=move_choices,
            format_func=lambda d: "未定に戻す" if d is None else f"{d}日目へ移動",
            key=f"move_sel_{current_day}_{wid}",
            label_visibility="collapsed",
        )
        if mc2.button("移動", key=f"move_btn_{current_day}_{wid}", use_container_width=True):
            try:
                payload = (
                    {"clear_assigned_day": True}
                    if target_day is None
                    else {"assigned_day": target_day}
                )
                client.update_wish_item(wid, payload)
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))

        if is_editing:
            cat_idx = (
                WISH_CATEGORIES.index(item["category"])
                if item["category"] in WISH_CATEGORIES
                else 2
            )
            tier_idx = (
                BUDGET_TIERS.index(item["budget_tier"])
                if item.get("budget_tier") in BUDGET_TIERS
                else 1
            )
            day_options: list[int | None] = [None] + list(range(1, total_days + 1))
            cur_assigned = item.get("assigned_day")
            day_idx = (
                day_options.index(cur_assigned) if cur_assigned in day_options else 0
            )

            with st.form(f"edit_wish_form_{current_day}_{wid}"):
                new_name = st.text_input(
                    "項目名*",
                    value=item["name"],
                    key=f"ew_name_{current_day}_{wid}",
                )
                ec1, ec2 = st.columns(2)
                new_cat = ec1.selectbox(
                    "カテゴリ",
                    options=WISH_CATEGORIES,
                    index=cat_idx,
                    key=f"ew_cat_{current_day}_{wid}",
                )
                new_cost = ec2.number_input(
                    "概算費用 (円)",
                    min_value=0,
                    step=100,
                    value=int(item["estimated_cost"]),
                    key=f"ew_cost_{current_day}_{wid}",
                )
                ec3, ec4 = st.columns(2)
                new_tier = ec3.selectbox(
                    "予算感",
                    options=BUDGET_TIERS,
                    index=tier_idx,
                    key=f"ew_tier_{current_day}_{wid}",
                )
                new_day = ec4.selectbox(
                    "配置日",
                    options=day_options,
                    index=day_idx,
                    format_func=lambda d: "未定" if d is None else f"{d}日目",
                    key=f"ew_day_{current_day}_{wid}",
                )
                new_area = st.text_input(
                    "エリア",
                    value=item.get("area") or "",
                    key=f"ew_area_{current_day}_{wid}",
                )
                new_url = st.text_input(
                    "URL",
                    value=item.get("url") or "",
                    key=f"ew_url_{current_day}_{wid}",
                )
                new_memo = st.text_input(
                    "メモ",
                    value=item.get("memo") or "",
                    key=f"ew_memo_{current_day}_{wid}",
                )

                sc1, sc2 = st.columns(2)
                saved = sc1.form_submit_button(
                    "保存", type="primary", use_container_width=True
                )
                cancelled = sc2.form_submit_button(
                    "キャンセル", use_container_width=True
                )

                if cancelled:
                    st.session_state[edit_flag_key] = False
                    st.rerun()

                if saved:
                    if not new_name.strip():
                        st.error("項目名を入力してください。")
                    else:
                        update_payload: dict[str, Any] = {
                            "name": new_name.strip(),
                            "category": new_cat,
                            "estimated_cost": int(new_cost),
                            "budget_tier": new_tier,
                            "area": new_area.strip(),
                            "url": new_url.strip(),
                            "memo": new_memo.strip(),
                        }
                        if new_day is None:
                            update_payload["clear_assigned_day"] = True
                        else:
                            update_payload["assigned_day"] = new_day

                        try:
                            client.update_wish_item(wid, update_payload)
                            st.session_state[edit_flag_key] = False
                            st.toast("日程項目を更新しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))


def _render_add_day_item_expander(
    client: ApiClient,
    trip: dict[str, Any],
    day_num: int,
    day_date: str | None,
) -> None:
    """Allow adding a new lodging, meal, spot, or booking directly into a specific day."""
    trip_id = trip["id"]
    kind_labels = [k[0] for k in ADD_ITEM_KINDS]
    kind_lookup = {k[0]: (k[1], k[2]) for k in ADD_ITEM_KINDS}

    with st.expander("この日に項目を追加（宿・食事・場所・予約）", expanded=False):
        with st.form(f"add_day_item_form_{trip_id}_{day_num}"):
            selected_label = st.selectbox(
                "追加する種類",
                options=kind_labels,
                index=1,
                key=f"add_kind_{trip_id}_{day_num}",
            )
            title_val = st.text_input(
                "項目名 / タイトル*",
                placeholder="例: ホテル〇〇 / 〇〇食堂 / 〇〇美術館",
                key=f"add_title_{trip_id}_{day_num}",
            )
            ac1, ac2 = st.columns(2)
            cost_val = ac1.number_input(
                "金額・概算費用 (円)",
                min_value=0,
                step=100,
                value=0,
                key=f"add_cost_{trip_id}_{day_num}",
            )
            tier_val = ac2.selectbox(
                "予算感（予定項目用）",
                options=BUDGET_TIERS,
                index=1,
                key=f"add_tier_{trip_id}_{day_num}",
            )
            area_val = st.text_input(
                "エリア（任意・予定項目用）",
                placeholder="例: 祇園 / 博多 / 那覇",
                key=f"add_area_{trip_id}_{day_num}",
            )
            url_val = st.text_input(
                "URL（任意）",
                key=f"add_url_{trip_id}_{day_num}",
            )
            memo_val = st.text_input(
                "メモ（任意）",
                key=f"add_memo_{trip_id}_{day_num}",
            )

            if st.form_submit_button(
                "この日に追加する", type="primary", use_container_width=True
            ):
                if not title_val.strip():
                    st.error("項目名を入力してください。")
                else:
                    target_entity, subtype = kind_lookup[selected_label]
                    try:
                        if target_entity == "wish":
                            client.create_wish_item(
                                trip_id,
                                {
                                    "name": title_val.strip(),
                                    "category": subtype,
                                    "budget_tier": tier_val,
                                    "area": area_val.strip(),
                                    "estimated_cost": int(cost_val),
                                    "url": url_val.strip(),
                                    "assigned_day": day_num,
                                    "memo": memo_val.strip(),
                                },
                            )
                        else:
                            client.create_booking(
                                trip_id,
                                {
                                    "type": subtype,
                                    "title": title_val.strip(),
                                    "cost": int(cost_val),
                                    "booking_url": url_val.strip(),
                                    "memo": memo_val.strip(),
                                    "date": day_date,
                                    "day_number": day_num,
                                },
                            )
                        st.toast(f"{day_num}日目に「{title_val.strip()}」を追加しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))


def _render_day_column(
    client: ApiClient,
    trip: dict[str, Any],
    day_num: int,
    day_summary: dict[str, Any],
    day_wishes: list[dict[str, Any]],
    day_bookings: list[dict[str, Any]],
    day_photos: list[dict[str, Any]],
    unassigned_wishes: list[dict[str, Any]],
    total_days: int,
) -> None:
    trip_id = trip["id"]
    date_label = f" ({day_summary['date']})" if day_summary.get("date") else ""

    with st.container(border=True):
        st.markdown(f"### {day_num}日目{date_label}")
        st.caption(f"この日の概算小計: **¥{day_summary['subtotal']:,}**")

        ordered_areas = list(
            dict.fromkeys(w["area"].strip() for w in day_wishes if w["area"].strip())
        ) or day_summary.get("areas", [])
        if ordered_areas:
            st.caption("エリア動線: " + " → ".join(ordered_areas))
        if day_summary.get("area_warning"):
            st.warning(
                "この日に3つ以上のエリアが混在しています。移動が大変なら別日にずらすのもおすすめです。"
            )
        route_url = _build_day_route_url(trip, day_wishes)
        if route_url:
            st.link_button("Googleマップで動線を見る", route_url, use_container_width=True)

        # Fixed slot: Today's Lodging
        st.markdown("**今日の宿（固定枠）**")
        lodging_bookings = [b for b in day_bookings if b["type"] == "宿"]
        lodging_wishes = [w for w in day_wishes if w["category"] == "宿"]

        if not lodging_bookings and not lodging_wishes:
            st.caption("未設定（下の「この日に項目を追加」またはWishリストから宿を追加できます）")
        for lb in lodging_bookings:
            _render_booking_card_in_day(
                client, lb, trip, scope_key=f"day{day_num}", total_days=total_days
            )
        for lw in lodging_wishes:
            _render_wish_card_in_day(
                client, lw, day_num, total_days, is_lodging=True
            )

        # Free slots: Bookings, Meals, and Places/Experiences
        food_items = [w for w in day_wishes if w["category"] == "食"]
        spot_items = [w for w in day_wishes if w["category"] in ("場所", "体験")]
        other_bookings = [b for b in day_bookings if b["type"] != "宿"]

        if other_bookings:
            st.markdown("**この日の予約（交通・食事など）**")
            for ob in other_bookings:
                _render_booking_card_in_day(
                    client, ob, trip, scope_key=f"day{day_num}", total_days=total_days
                )

        st.markdown("**食事**")
        if not food_items:
            st.caption("まだ入っていません")
        for fw in food_items:
            _render_wish_card_in_day(client, fw, day_num, total_days)

        st.markdown("**行きたい場所・やること**")
        if not spot_items:
            st.caption("まだ入っていません")
        for sw in spot_items:
            _render_wish_card_in_day(client, sw, day_num, total_days)

        # Direct inline creation on this day
        _render_add_day_item_expander(
            client, trip, day_num, day_summary.get("date")
        )

        # Quick add from unassigned wishlist
        if unassigned_wishes:
            options = {
                w["id"]: f"[{w['category']}] {w['name']} ({w['area'] or 'エリア未定'})"
                for w in unassigned_wishes
            }
            chosen_id = st.selectbox(
                "未定リストからこの日に追加",
                options=list(options.keys()),
                format_func=lambda wid: options[wid],
                key=f"quick_add_sel_{trip_id}_{day_num}",
            )
            if st.button(
                "この日に追加",
                key=f"quick_add_btn_{trip_id}_{day_num}",
                use_container_width=True,
            ):
                try:
                    client.update_wish_item(chosen_id, {"assigned_day": day_num})
                    st.rerun()
                except ApiClientError as exc:
                    st.error(str(exc))

        # Day Album
        with st.expander(
            f"{day_num}日目のアルバム（{len(day_photos)}枚）", expanded=False
        ):
            uploaded = st.file_uploader(
                f"{day_num}日目の写真をアップロード",
                type=["jpg", "jpeg", "png", "webp"],
                accept_multiple_files=True,
                key=f"day_upload_{trip_id}_{day_num}",
            )
            if uploaded and st.button(
                "この日に写真を保存", key=f"day_upload_btn_{trip_id}_{day_num}"
            ):
                for uf in uploaded:
                    res = client.upload_photo(
                        trip_id,
                        uf.name,
                        uf.getvalue(),
                        uf.type or "image/jpeg",
                        day_number=day_num,
                    )
                    if res.get("auto_marked_region"):
                        reg = res["auto_marked_region"]
                        st.toast(
                            f"Exifから「{reg['region_name']}」を白地図に記録しました！"
                        )
                st.rerun()

            if day_photos:
                p_cols = st.columns(2)
                for idx, ph in enumerate(day_photos):
                    img_bytes = client.fetch_photo_bytes(ph["image_url"])
                    with p_cols[idx % 2]:
                        st.image(
                            img_bytes,
                            caption=ph["original_filename"],
                            use_container_width=True,
                        )


def render_itinerary_tab(
    client: ApiClient,
    trip: dict[str, Any],
    *,
    on_navigate: Callable[..., None] | None = None,
    show_budget_meter: bool = True,
) -> None:
    trip_id = trip["id"]
    total_days = int(trip["nights"]) + 1

    try:
        summary = client.get_summary(trip_id)
        wish_items = client.list_wish_items(trip_id)
        bookings = client.list_bookings(trip_id)
        photos = client.list_photos(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if show_budget_meter:
        st.subheader("予算メーター")
        budget = summary["budget"]
        total_est = summary["total_estimated"]
        remaining = summary["remaining"]

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("設定予算", f"¥{budget:,}")
        m2.metric("予約＋配置済み概算", f"¥{total_est:,}")
        m3.metric(
            "残り予算",
            f"¥{remaining:,}",
            delta="余裕あり" if remaining >= 0 else f"¥{abs(remaining):,} 超過",
            delta_color="normal" if remaining >= 0 else "inverse",
        )
        m4.metric("未配置ウィッシュ概算", f"¥{summary['unassigned_wish_total']:,}")

        if budget > 0:
            ratio = min(1.0, total_est / budget)
            st.progress(ratio, text=f"予算消化率: {round(total_est / budget * 100)}%")

        st.divider()

    confirmed_start = (
        date.fromisoformat(trip["confirmed_start_date"])
        if trip["confirmed_start_date"]
        else None
    )

    def _booking_belongs_to_day(b: dict[str, Any], d_num: int) -> bool:
        if b["day_number"] == d_num:
            return True
        if b["day_number"] is None and confirmed_start and b["date"]:
            target = (confirmed_start + timedelta(days=d_num - 1)).isoformat()
            return b["date"] == target
        return False

    unassigned = [w for w in wish_items if w["assigned_day"] is None]
    unassigned_bookings = [
        b
        for b in bookings
        if not any(_booking_belongs_to_day(b, d) for d in range(1, total_days + 1))
    ]

    if on_navigate is not None:
        br_l, br_r = st.columns([3.2, 1.5])
        br_l.caption(f"Wishリストと連携中（未定: {len(unassigned)}件）")
        if br_r.button(
            "Wishリストを開く →",
            key=f"itinerary_go_wish_{trip_id}",
            use_container_width=True,
        ):
            on_navigate("wishlist")

    with st.expander(
        f"未定ウィッシュリスト（{len(unassigned)}件）をまとめて日割り・編集する",
        expanded=False,
    ):
        if not unassigned:
            st.caption("未定のウィッシュリストはありません。")
        else:
            for uw in unassigned:
                uc1, uc2, uc3 = st.columns([3, 1.5, 1])
                uc1.markdown(
                    f"**[{uw['category']}] {uw['name']}**（{uw['area'] or 'エリア未定'} / ¥{uw['estimated_cost']:,}）"
                )
                sel_day = uc2.selectbox(
                    "日",
                    options=list(range(1, total_days + 1)),
                    format_func=lambda d: f"{d}日目",
                    key=f"tray_day_{uw['id']}",
                    label_visibility="collapsed",
                )
                if uc3.button(
                    "配置", key=f"tray_btn_{uw['id']}", use_container_width=True
                ):
                    client.update_wish_item(uw["id"], {"assigned_day": sel_day})
                    st.rerun()

    if unassigned_bookings:
        with st.expander(
            f"日程未割当の予約（{len(unassigned_bookings)}件）を編集・日割りする",
            expanded=False,
        ):
            for ub in unassigned_bookings:
                _render_booking_card_in_day(
                    client, ub, trip, scope_key="unassigned", total_days=total_days
                )

    st.subheader("1日ごとのゆるいボード（時間軸なし）")
    view_mode = st.radio(
        "表示モード",
        ["ボード表示（全日程）", "1日フォーカス表示（タブ切替）"],
        horizontal=True,
        key=f"itinerary_view_{trip_id}",
    )

    days_by_num = {d["day_number"]: d for d in summary["days"]}

    if view_mode == "1日フォーカス表示（タブ切替）":
        tab_labels = [f"{d}日目" for d in range(1, total_days + 1)]
        day_tabs = st.tabs(tab_labels)
        for d_num, d_tab in enumerate(day_tabs, start=1):
            with d_tab:
                _render_day_column(
                    client=client,
                    trip=trip,
                    day_num=d_num,
                    day_summary=days_by_num[d_num],
                    day_wishes=[w for w in wish_items if w["assigned_day"] == d_num],
                    day_bookings=[
                        b for b in bookings if _booking_belongs_to_day(b, d_num)
                    ],
                    day_photos=[p for p in photos if p["day_number"] == d_num],
                    unassigned_wishes=unassigned,
                    total_days=total_days,
                )
    else:
        for start_idx in range(1, total_days + 1, 3):
            chunk = list(range(start_idx, min(start_idx + 3, total_days + 1)))
            cols = st.columns(len(chunk))
            for col, d_num in zip(cols, chunk):
                with col:
                    _render_day_column(
                        client=client,
                        trip=trip,
                        day_num=d_num,
                        day_summary=days_by_num[d_num],
                        day_wishes=[
                            w for w in wish_items if w["assigned_day"] == d_num
                        ],
                        day_bookings=[
                            b for b in bookings if _booking_belongs_to_day(b, d_num)
                        ],
                        day_photos=[p for p in photos if p["day_number"] == d_num],
                        unassigned_wishes=unassigned,
                        total_days=total_days,
                    )
