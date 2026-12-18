"""Tab 3: Timeline-free Day Board (editable lodging, meals, spots, bookings, budget meter, day albums)."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Callable
from urllib.parse import quote

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError

BUDGET_TIERS = ["無料", "安い", "高め"]
MEAL_SLOTS: list[tuple[str, str]] = [
    ("朝", "morning"),
    ("昼", "lunch"),
    ("夜", "dinner"),
    ("その他", "other"),
]
MEAL_SLOT_NAMES = [s[0] for s in MEAL_SLOTS]
_MEAL_MEMO_RE = re.compile(r"^\[(?:食事[:：])?(朝|昼|夜|その他)\]\s*(.*)$", re.DOTALL)

SPOT_SLOT_OPTIONS = ["指定なし", "午前", "午後", "夜"]
_SPOT_SORT_ORDER = {"午前": 0, "午後": 1, "夜": 2, "指定なし": 3}
_SPOT_MEMO_RE = re.compile(r"^\[(午前|午後|夜)\]\s*(.*)$", re.DOTALL)


def parse_meal_slot_memo(raw_memo: str | None) -> tuple[str, str]:
    """Extract ('朝'|'昼'|'夜'|'その他', clean_memo) from a meal's memo string."""
    text = (raw_memo or "").strip()
    m = _MEAL_MEMO_RE.match(text)
    if m:
        return m.group(1), m.group(2).strip()
    return "その他", text


def format_meal_slot_memo(slot: str, clean_memo: str) -> str:
    """Encode meal slot tag and user memo into a single memo string."""
    valid_slot = slot if slot in MEAL_SLOT_NAMES else "その他"
    body = clean_memo.strip()
    return f"[{valid_slot}] {body}".strip()


def parse_spot_slot_memo(raw_memo: str | None) -> tuple[str, str]:
    """Extract ('指定なし'|'午前'|'午後'|'夜', clean_memo) from a spot's memo string."""
    text = (raw_memo or "").strip()
    m = _SPOT_MEMO_RE.match(text)
    if m:
        return m.group(1), m.group(2).strip()
    return "指定なし", text


def format_spot_slot_memo(slot: str | None, clean_memo: str) -> str:
    """Encode optional spot time slot ('午前'|'午後'|'夜') and memo; omit tag when '指定なし'."""
    body = clean_memo.strip()
    if slot in ("午前", "午後", "夜"):
        return f"[{slot}] {body}".strip()
    return body


def _infer_transport_booking_type(title: str) -> str:
    """Infer transport booking type from title keywords without requiring a category dropdown."""
    t = title.lower()
    if any(k in t for k in ("新幹線", "のぞみ", "ひかり", "こだま", "はやぶさ", "かがやき", "みずほ", "さくら")):
        return "新幹線"
    if any(k in t for k in ("飛行機", "フライト", "空港", "便", "ana", "jal", "peach", "jetstar", "skymark")):
        return "飛行機"
    return "その他"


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
    is_meal = booking["type"] == "食事"
    meal_slot, display_memo = (
        parse_meal_slot_memo(booking.get("memo"))
        if is_meal
        else ("その他", (booking.get("memo") or "").strip())
    )

    with st.container(border=True):
        slot_prefix = f"[{meal_slot}] " if is_meal else ""
        prefix = "予約済み" if (is_lodging or is_meal) else booking["type"]
        date_txt = f" | {booking['date']}" if booking.get("date") else ""
        st.markdown(
            f"**{slot_prefix}[{prefix}] {booking['title']}**（¥{booking['cost']:,}{date_txt}）"
        )
        if display_memo:
            st.caption(display_memo)
        if booking.get("booking_url"):
            st.markdown(f"[予約リンクを開く]({booking['booking_url']})")

        if is_meal:
            inline_b_slot_key = f"meal_slot_sel_booking_{scope_key}_{bid}"

            def _on_booking_slot_change(
                b_id: int = bid,
                s_key: str = inline_b_slot_key,
                ed_key: str = f"eb_meal_slot_{scope_key}_{bid}",
                cur_memo: str = display_memo,
            ) -> None:
                chosen = st.session_state[s_key]
                try:
                    client.update_booking(
                        b_id, {"memo": format_meal_slot_memo(chosen, cur_memo)}
                    )
                    st.session_state[ed_key] = chosen
                except ApiClientError as exc:
                    st.error(str(exc))

            st.selectbox(
                "食事の区分",
                options=MEAL_SLOT_NAMES,
                index=MEAL_SLOT_NAMES.index(meal_slot),
                key=inline_b_slot_key,
                label_visibility="collapsed",
                on_change=_on_booking_slot_change,
            )

        btn_c1, btn_c2 = st.columns(2)
        if btn_c1.button(
            "閉じる" if is_editing else "編集",
            key=f"edit_booking_toggle_{scope_key}_{bid}",
            use_container_width=True,
        ):
            st.session_state[edit_flag_key] = not is_editing
            st.rerun(scope="fragment")
        if btn_c2.button(
            "削除",
            key=f"del_booking_day_{scope_key}_{bid}",
            use_container_width=True,
        ):
            try:
                client.delete_booking(bid)
                st.session_state.pop(edit_flag_key, None)
                st.rerun(scope="fragment")
            except ApiClientError as exc:
                st.error(str(exc))

        if is_editing:
            day_options: list[int | None] = [None] + list(range(1, total_days + 1))
            cur_day = booking.get("day_number")
            day_idx = day_options.index(cur_day) if cur_day in day_options else 0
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
                new_cost = fc1.number_input(
                    "金額 (円)",
                    min_value=0,
                    step=100,
                    value=int(booking["cost"]),
                    key=f"eb_cost_{scope_key}_{bid}",
                )
                new_day = fc2.selectbox(
                    "配置日",
                    options=day_options,
                    index=day_idx,
                    format_func=lambda d: "指定なし" if d is None else f"{d}日目",
                    key=f"eb_day_{scope_key}_{bid}",
                )
                fd1, fd2 = st.columns([1, 1.4])
                use_date = fd1.checkbox(
                    "利用日を指定",
                    value=bool(booking.get("date")),
                    key=f"eb_use_date_{scope_key}_{bid}",
                )
                new_date = fd2.date_input(
                    "利用日",
                    value=default_d,
                    key=f"eb_date_{scope_key}_{bid}",
                )
                if is_meal:
                    new_meal_slot = st.selectbox(
                        "食事の区分",
                        options=MEAL_SLOT_NAMES,
                        index=MEAL_SLOT_NAMES.index(meal_slot),
                        key=f"eb_meal_slot_{scope_key}_{bid}",
                    )
                else:
                    new_meal_slot = "その他"
                new_url = st.text_input(
                    "予約URL",
                    value=booking.get("booking_url") or "",
                    key=f"eb_url_{scope_key}_{bid}",
                )
                new_memo = st.text_input(
                    "メモ",
                    value=display_memo,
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
                    st.rerun(scope="fragment")

                if saved:
                    if not new_title.strip():
                        st.error("タイトルを入力してください。")
                    else:
                        encoded_memo = (
                            format_meal_slot_memo(new_meal_slot, new_memo)
                            if is_meal
                            else new_memo.strip()
                        )
                        payload: dict[str, Any] = {
                            "title": new_title.strip(),
                            "cost": int(new_cost),
                            "booking_url": new_url.strip(),
                            "memo": encoded_memo,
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
                            st.session_state.pop(
                                f"meal_slot_sel_booking_{scope_key}_{bid}", None
                            )
                            st.toast("予約項目を更新しました。")
                            st.rerun(scope="fragment")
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
    is_meal = item.get("category") == "食"
    is_spot = item.get("category") in ("場所", "体験")
    if is_meal:
        meal_slot, display_memo = parse_meal_slot_memo(item.get("memo"))
        spot_slot = "指定なし"
    elif is_spot:
        spot_slot, display_memo = parse_spot_slot_memo(item.get("memo"))
        meal_slot = "その他"
    else:
        meal_slot = "その他"
        spot_slot = "指定なし"
        display_memo = (item.get("memo") or "").strip()
    area_txt = f" | {item['area']}" if item.get("area") else ""
    tier_txt = f" | {item['budget_tier']}" if item.get("budget_tier") else ""
    prefix = "[候補] " if is_lodging else ""

    with st.container(border=True):
        if is_meal:
            slot_prefix = f"[{meal_slot}] "
        elif is_spot and spot_slot != "指定なし":
            slot_prefix = f"[{spot_slot}] "
        else:
            slot_prefix = ""
        st.markdown(
            f"**{slot_prefix}{prefix}{item['name']}**（¥{item['estimated_cost']:,}{area_txt}{tier_txt}）"
        )
        if display_memo:
            st.caption(display_memo)
        if item.get("url"):
            st.markdown(f"[リンクを開く]({item['url']})")

        if is_meal:
            inline_w_slot_key = f"meal_slot_sel_wish_{current_day}_{wid}"

            def _on_wish_slot_change(
                w_id: int = wid,
                s_key: str = inline_w_slot_key,
                ed_key: str = f"ew_meal_slot_{current_day}_{wid}",
                cur_memo: str = display_memo,
            ) -> None:
                chosen = st.session_state[s_key]
                try:
                    client.update_wish_item(
                        w_id, {"memo": format_meal_slot_memo(chosen, cur_memo)}
                    )
                    st.session_state[ed_key] = chosen
                except ApiClientError as exc:
                    st.error(str(exc))

            st.selectbox(
                "食事の区分",
                options=MEAL_SLOT_NAMES,
                index=MEAL_SLOT_NAMES.index(meal_slot),
                key=inline_w_slot_key,
                label_visibility="collapsed",
                on_change=_on_wish_slot_change,
            )
        elif is_spot:
            inline_spot_slot_key = f"spot_slot_sel_wish_{current_day}_{wid}"

            def _on_spot_slot_change(
                w_id: int = wid,
                s_key: str = inline_spot_slot_key,
                ed_key: str = f"ew_spot_slot_{current_day}_{wid}",
                cur_memo: str = display_memo,
            ) -> None:
                chosen = st.session_state[s_key]
                try:
                    client.update_wish_item(
                        w_id, {"memo": format_spot_slot_memo(chosen, cur_memo)}
                    )
                    st.session_state[ed_key] = chosen
                except ApiClientError as exc:
                    st.error(str(exc))

            st.selectbox(
                "時間帯（任意）",
                options=SPOT_SLOT_OPTIONS,
                index=SPOT_SLOT_OPTIONS.index(spot_slot),
                format_func=lambda s: "時間帯: 指定なし" if s == "指定なし" else f"時間帯: {s}",
                key=inline_spot_slot_key,
                label_visibility="collapsed",
                on_change=_on_spot_slot_change,
            )

        act1, act2 = st.columns(2)
        if act1.button(
            "閉じる" if is_editing else "編集",
            key=f"edit_wish_toggle_{current_day}_{wid}",
            use_container_width=True,
        ):
            st.session_state[edit_flag_key] = not is_editing
            st.rerun(scope="fragment")
        if act2.button(
            "削除",
            key=f"del_wish_day_{current_day}_{wid}",
            use_container_width=True,
        ):
            try:
                client.delete_wish_item(wid)
                st.session_state.pop(edit_flag_key, None)
                st.rerun(scope="fragment")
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
                st.rerun(scope="fragment")
            except ApiClientError as exc:
                st.error(str(exc))

        if is_editing:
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
                new_cost = ec1.number_input(
                    "概算費用 (円)",
                    min_value=0,
                    step=100,
                    value=int(item["estimated_cost"]),
                    key=f"ew_cost_{current_day}_{wid}",
                )
                new_tier = ec2.selectbox(
                    "予算感",
                    options=BUDGET_TIERS,
                    index=tier_idx,
                    key=f"ew_tier_{current_day}_{wid}",
                )
                ec3, ec4 = st.columns(2)
                new_day = ec3.selectbox(
                    "配置日",
                    options=day_options,
                    index=day_idx,
                    format_func=lambda d: "未定" if d is None else f"{d}日目",
                    key=f"ew_day_{current_day}_{wid}",
                )
                new_area = ec4.text_input(
                    "エリア",
                    value=item.get("area") or "",
                    key=f"ew_area_{current_day}_{wid}",
                )
                if is_meal:
                    new_meal_slot = st.selectbox(
                        "食事の区分",
                        options=MEAL_SLOT_NAMES,
                        index=MEAL_SLOT_NAMES.index(meal_slot),
                        key=f"ew_meal_slot_{current_day}_{wid}",
                    )
                    new_spot_slot = "指定なし"
                elif is_spot:
                    new_spot_slot = st.selectbox(
                        "時間帯（任意）",
                        options=SPOT_SLOT_OPTIONS,
                        index=SPOT_SLOT_OPTIONS.index(spot_slot),
                        key=f"ew_spot_slot_{current_day}_{wid}",
                    )
                    new_meal_slot = "その他"
                else:
                    new_meal_slot = "その他"
                    new_spot_slot = "指定なし"
                new_url = st.text_input(
                    "URL",
                    value=item.get("url") or "",
                    key=f"ew_url_{current_day}_{wid}",
                )
                new_memo = st.text_input(
                    "メモ",
                    value=display_memo,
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
                    st.rerun(scope="fragment")

                if saved:
                    if not new_name.strip():
                        st.error("項目名を入力してください。")
                    else:
                        if is_meal:
                            encoded_memo = format_meal_slot_memo(new_meal_slot, new_memo)
                        elif is_spot:
                            encoded_memo = format_spot_slot_memo(new_spot_slot, new_memo)
                        else:
                            encoded_memo = new_memo.strip()
                        update_payload: dict[str, Any] = {
                            "name": new_name.strip(),
                            "estimated_cost": int(new_cost),
                            "budget_tier": new_tier,
                            "area": new_area.strip(),
                            "url": new_url.strip(),
                            "memo": encoded_memo,
                        }
                        if new_day is None:
                            update_payload["clear_assigned_day"] = True
                        else:
                            update_payload["assigned_day"] = new_day

                        try:
                            client.update_wish_item(wid, update_payload)
                            st.session_state[edit_flag_key] = False
                            st.session_state.pop(
                                f"meal_slot_sel_wish_{current_day}_{wid}", None
                            )
                            st.session_state.pop(
                                f"spot_slot_sel_wish_{current_day}_{wid}", None
                            )
                            st.toast("日程項目を更新しました。")
                            st.rerun(scope="fragment")
                        except ApiClientError as exc:
                            st.error(str(exc))


def _render_section_add_button_and_form(
    client: ApiClient,
    trip: dict[str, Any],
    day_num: int,
    day_date: str | None,
    *,
    section_slug: str,
    button_label: str,
    name_label: str,
    placeholder: str,
    wish_category: str | None,
    booking_type: str,
    allow_booked_toggle: bool = True,
    enable_meal_slot_select: bool = False,
    enable_spot_slot_select: bool = False,
) -> None:
    """Render a dedicated '+ 追加' button and category-free inline form for one section."""
    trip_id = trip["id"]
    open_key = f"show_add_{section_slug}_{trip_id}_{day_num}"
    is_open = st.session_state.get(open_key, False)

    if not is_open:
        if st.button(
            button_label,
            key=f"open_add_{section_slug}_{trip_id}_{day_num}",
            use_container_width=True,
        ):
            st.session_state[open_key] = True
            st.rerun(scope="fragment")
        return

    with st.container(border=True):
        with st.form(f"add_form_{section_slug}_{trip_id}_{day_num}"):
            title_val = st.text_input(
                name_label,
                placeholder=placeholder,
                key=f"add_title_{section_slug}_{trip_id}_{day_num}",
            )
            if enable_meal_slot_select:
                chosen_meal_slot = st.selectbox(
                    "時間帯（朝・昼・夜・その他）",
                    options=MEAL_SLOT_NAMES,
                    index=1,
                    key=f"add_meal_slot_{section_slug}_{trip_id}_{day_num}",
                )
            else:
                chosen_meal_slot = None

            if enable_spot_slot_select:
                chosen_spot_slot = st.selectbox(
                    "時間帯（任意：指定なし・午前・午後・夜）",
                    options=SPOT_SLOT_OPTIONS,
                    index=0,
                    key=f"add_spot_slot_{section_slug}_{trip_id}_{day_num}",
                )
            else:
                chosen_spot_slot = None
            if wish_category is not None:
                ac1, ac2 = st.columns([1.3, 1])
                cost_val = ac1.number_input(
                    "金額・概算費用 (円)",
                    min_value=0,
                    step=100,
                    value=0,
                    key=f"add_cost_{section_slug}_{trip_id}_{day_num}",
                )
                is_booked = (
                    ac2.checkbox(
                        "予約済み",
                        value=False,
                        key=f"add_booked_{section_slug}_{trip_id}_{day_num}",
                    )
                    if allow_booked_toggle
                    else False
                )
                area_val = st.text_input(
                    "エリア（任意）",
                    placeholder="例: 祇園 / 博多 / 那覇",
                    key=f"add_area_{section_slug}_{trip_id}_{day_num}",
                )
            else:
                cost_val = st.number_input(
                    "金額 (円)",
                    min_value=0,
                    step=100,
                    value=0,
                    key=f"add_cost_{section_slug}_{trip_id}_{day_num}",
                )
                is_booked = True
                area_val = ""

            url_val = st.text_input(
                "URL（任意）",
                key=f"add_url_{section_slug}_{trip_id}_{day_num}",
            )
            memo_val = st.text_input(
                "メモ（任意）",
                key=f"add_memo_{section_slug}_{trip_id}_{day_num}",
            )

            bc1, bc2 = st.columns(2)
            submitted = bc1.form_submit_button(
                "追加", type="primary", use_container_width=True
            )
            cancelled = bc2.form_submit_button(
                "キャンセル", use_container_width=True
            )

            if cancelled:
                st.session_state[open_key] = False
                st.rerun(scope="fragment")

            if submitted:
                if not title_val.strip():
                    st.error(f"{name_label.rstrip('*')}を入力してください。")
                else:
                    if chosen_meal_slot is not None:
                        final_memo = format_meal_slot_memo(chosen_meal_slot, memo_val)
                    elif chosen_spot_slot is not None:
                        final_memo = format_spot_slot_memo(chosen_spot_slot, memo_val)
                    else:
                        final_memo = memo_val.strip()
                    try:
                        if not is_booked and wish_category is not None:
                            tier = (
                                "無料"
                                if int(cost_val) == 0
                                else ("高め" if int(cost_val) >= 5000 else "安い")
                            )
                            client.create_wish_item(
                                trip_id,
                                {
                                    "name": title_val.strip(),
                                    "category": wish_category,
                                    "budget_tier": tier,
                                    "area": area_val.strip(),
                                    "estimated_cost": int(cost_val),
                                    "url": url_val.strip(),
                                    "assigned_day": day_num,
                                    "memo": final_memo,
                                },
                            )
                        else:
                            resolved_type = (
                                _infer_transport_booking_type(title_val.strip())
                                if section_slug == "transport"
                                else booking_type
                            )
                            client.create_booking(
                                trip_id,
                                {
                                    "type": resolved_type,
                                    "title": title_val.strip(),
                                    "cost": int(cost_val),
                                    "booking_url": url_val.strip(),
                                    "memo": final_memo,
                                    "date": day_date,
                                    "day_number": day_num,
                                },
                            )
                        st.session_state[open_key] = False
                        st.toast(f"{day_num}日目に「{title_val.strip()}」を追加しました。")
                        st.rerun(scope="fragment")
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
    day_date = day_summary.get("date")
    date_label = f" ({day_date})" if day_date else ""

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

        # 1. Fixed slot: Today's Lodging
        st.markdown("**今日の宿（固定枠）**")
        lodging_bookings = [b for b in day_bookings if b["type"] == "宿"]
        lodging_wishes = [w for w in day_wishes if w["category"] == "宿"]

        if not lodging_bookings and not lodging_wishes:
            st.caption("未設定")
        for lb in lodging_bookings:
            _render_booking_card_in_day(
                client, lb, trip, scope_key=f"day{day_num}", total_days=total_days
            )
        for lw in lodging_wishes:
            _render_wish_card_in_day(
                client, lw, day_num, total_days, is_lodging=True
            )
        _render_section_add_button_and_form(
            client,
            trip,
            day_num,
            day_date,
            section_slug="lodging",
            button_label="＋ 宿を追加",
            name_label="宿名*",
            placeholder="例: ホテル〇〇 / ゲストハウス△△",
            wish_category="宿",
            booking_type="宿",
        )

        # 2. Meals (single '+ 食事を追加' button with 朝/昼/夜/その他 pulldown, sorted chronologically)
        food_bookings = sorted(
            [b for b in day_bookings if b["type"] == "食事"],
            key=lambda b: (
                MEAL_SLOT_NAMES.index(parse_meal_slot_memo(b.get("memo"))[0]),
                b["id"],
            ),
        )
        food_items = sorted(
            [w for w in day_wishes if w["category"] == "食"],
            key=lambda w: (
                MEAL_SLOT_NAMES.index(parse_meal_slot_memo(w.get("memo"))[0]),
                w["id"],
            ),
        )

        st.markdown("**食事**")
        if not food_bookings and not food_items:
            st.caption("まだ入っていません")
        for fb in food_bookings:
            _render_booking_card_in_day(
                client, fb, trip, scope_key=f"day{day_num}", total_days=total_days
            )
        for fw in food_items:
            _render_wish_card_in_day(client, fw, day_num, total_days)
        _render_section_add_button_and_form(
            client,
            trip,
            day_num,
            day_date,
            section_slug="meal",
            button_label="＋ 食事を追加",
            name_label="店名・食事名*",
            placeholder="例: 〇〇食堂 / 海鮮丼ランチ / 居酒屋〇〇",
            wish_category="食",
            booking_type="食事",
            enable_meal_slot_select=True,
        )

        # 3. Places & Activities (optional 午前 / 午後 / 夜 selection, sorted chronologically)
        spot_items = sorted(
            [w for w in day_wishes if w["category"] in ("場所", "体験")],
            key=lambda w: (
                _SPOT_SORT_ORDER.get(parse_spot_slot_memo(w.get("memo"))[0], 3),
                w["id"],
            ),
        )
        st.markdown("**行きたい場所・やること**")
        if not spot_items:
            st.caption("まだ入っていません")
        for sw in spot_items:
            _render_wish_card_in_day(client, sw, day_num, total_days)
        _render_section_add_button_and_form(
            client,
            trip,
            day_num,
            day_date,
            section_slug="spot",
            button_label="＋ 場所・やることを追加",
            name_label="スポット・やること*",
            placeholder="例: 〇〇美術館 / 食べ歩き",
            wish_category="場所",
            booking_type="その他",
            allow_booked_toggle=False,
            enable_spot_slot_select=True,
        )

        # 4. Transport & Other Bookings
        transport_bookings = [
            b for b in day_bookings if b["type"] not in ("宿", "食事")
        ]
        st.markdown("**移動・交通**")
        if not transport_bookings:
            st.caption("まだ入っていません")
        for tb in transport_bookings:
            _render_booking_card_in_day(
                client, tb, trip, scope_key=f"day{day_num}", total_days=total_days
            )
        _render_section_add_button_and_form(
            client,
            trip,
            day_num,
            day_date,
            section_slug="transport",
            button_label="＋ 移動・交通を追加",
            name_label="移動手段・便名*",
            placeholder="例: のぞみ15号 / 羽田→那覇 Peach / レンタカー",
            wish_category=None,
            booking_type="その他",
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
                    st.rerun(scope="fragment")
                except ApiClientError as exc:
                    st.error(str(exc))

        # Day Album
        with st.expander(
            f"{day_num}日目のアルバム（{len(day_photos)}枚）", expanded=False
        ):
            uploaded = st.file_uploader(
                f"{day_num}日目の写真をアップロード",
                type=["jpg", "jpeg", "png", "webp", "heic", "heif"],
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
                st.rerun(scope="fragment")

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


@st.fragment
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
                    st.rerun(scope="fragment")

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
        st.markdown(
            f"""
            <style>
            .st-key-itinerary_hscroll_{trip_id} [data-testid="stHorizontalBlock"] {{
                display: flex !important;
                flex-wrap: nowrap !important;
                overflow-x: auto !important;
                gap: 1rem !important;
                padding-bottom: 0.75rem !important;
                align-items: flex-start !important;
            }}
            .st-key-itinerary_hscroll_{trip_id} [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{
                flex: 0 0 320px !important;
                min-width: 320px !important;
                max-width: 360px !important;
            }}
            </style>
            """,
            unsafe_allow_html=True,
        )
        with st.container(key=f"itinerary_hscroll_{trip_id}"):
            cols = st.columns(total_days)
            for col, d_num in zip(cols, range(1, total_days + 1)):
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
