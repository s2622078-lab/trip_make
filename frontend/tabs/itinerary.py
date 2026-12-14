"""Tab 3: Timeline-free Day Board (lodging slot, food/places cards, budget meter, day albums)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable
from urllib.parse import quote

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError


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
            st.caption("🧭 エリア動線: " + " → ".join(ordered_areas))
        if day_summary.get("area_warning"):
            st.warning(
                "この日に3つ以上のエリアが混在しています。移動が大変なら別日にずらすのもおすすめです。"
            )
        route_url = _build_day_route_url(trip, day_wishes)
        if route_url:
            st.link_button("🗺️ Googleマップで動線を見る", route_url, use_container_width=True)

        # Fixed slot: Today's Lodging
        st.markdown("**🏨 今日の宿（固定枠）**")
        lodging_bookings = [b for b in day_bookings if b["type"] == "宿"]
        lodging_wishes = [w for w in day_wishes if w["category"] == "宿"]

        if lodging_bookings:
            for lb in lodging_bookings:
                st.success(f"予約済み: {lb['title']} (¥{lb['cost']:,})")
        elif lodging_wishes:
            for lw in lodging_wishes:
                c1, c2 = st.columns([3, 1])
                c1.info(f"候補: {lw['name']} (¥{lw['estimated_cost']:,})")
                if c2.button("外す", key=f"rm_lodge_{day_num}_{lw['id']}"):
                    client.update_wish_item(lw["id"], {"clear_assigned_day": True})
                    st.rerun()
        else:
            st.caption("未設定（宿の予約またはウィッシュリストの『宿』を割り当てられます）")

        # Free slots: Food & Places/Experiences
        food_items = [w for w in day_wishes if w["category"] == "食"]
        spot_items = [w for w in day_wishes if w["category"] in ("場所", "体験")]
        other_bookings = [b for b in day_bookings if b["type"] != "宿"]

        if other_bookings:
            st.markdown("**🎫 この日の予約（交通・食事など）**")
            for ob in other_bookings:
                st.markdown(f"- **[{ob['type']}]** {ob['title']}（¥{ob['cost']:,}）")

        st.markdown("**🍽️ 食事**")
        if not food_items:
            st.caption("まだ入っていません")
        for fw in food_items:
            _render_wish_card_in_day(client, fw, day_num, total_days)

        st.markdown("**📍 行きたい場所・やること**")
        if not spot_items:
            st.caption("まだ入っていません")
        for sw in spot_items:
            _render_wish_card_in_day(client, sw, day_num, total_days)

        # Quick add from unassigned wishlist
        if unassigned_wishes:
            options = {w["id"]: f"[{w['category']}] {w['name']} ({w['area'] or 'エリア未定'})" for w in unassigned_wishes}
            chosen_id = st.selectbox(
                "未定リストからこの日に追加",
                options=list(options.keys()),
                format_func=lambda wid: options[wid],
                key=f"quick_add_sel_{trip_id}_{day_num}",
            )
            if st.button("この日に追加", key=f"quick_add_btn_{trip_id}_{day_num}", use_container_width=True):
                try:
                    client.update_wish_item(chosen_id, {"assigned_day": day_num})
                    st.rerun()
                except ApiClientError as exc:
                    st.error(str(exc))

        # Day Album
        with st.expander(f"📷 {day_num}日目のアルバム（{len(day_photos)}枚）", expanded=False):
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
                        st.toast(f"Exifから「{reg['region_name']}」を白地図に記録しました！")
                st.rerun()

            if day_photos:
                p_cols = st.columns(2)
                for idx, ph in enumerate(day_photos):
                    img_bytes = client.fetch_photo_bytes(ph["image_url"])
                    with p_cols[idx % 2]:
                        st.image(img_bytes, caption=ph["original_filename"], use_container_width=True)


def _render_wish_card_in_day(
    client: ApiClient, item: dict[str, Any], current_day: int, total_days: int
) -> None:
    area_txt = f" | {item['area']}" if item["area"] else ""
    with st.container(border=True):
        st.markdown(f"**{item['name']}**（¥{item['estimated_cost']:,}{area_txt}）")
        if item["memo"]:
            st.caption(item["memo"])
        move_choices = [None] + [d for d in range(1, total_days + 1) if d != current_day]
        c1, c2 = st.columns([2, 1])
        target_day = c1.selectbox(
            "移動先",
            options=move_choices,
            format_func=lambda d: "未定に戻す" if d is None else f"{d}日目へ移動",
            key=f"move_sel_{current_day}_{item['id']}",
            label_visibility="collapsed",
        )
        if c2.button("移動", key=f"move_btn_{current_day}_{item['id']}", use_container_width=True):
            try:
                payload = (
                    {"clear_assigned_day": True}
                    if target_day is None
                    else {"assigned_day": target_day}
                )
                client.update_wish_item(item["id"], payload)
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))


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
        # Real-time Budget Meter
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

    unassigned = [w for w in wish_items if w["assigned_day"] is None]
    if on_navigate is not None:
        br_l, br_r = st.columns([3.2, 1.5])
        br_l.caption(f"✨ Wishリストと連携中（未定: {len(unassigned)}件）")
        if br_r.button(
            "✨ Wishリストを開く →",
            key=f"itinerary_go_wish_{trip_id}",
            use_container_width=True,
        ):
            on_navigate("wishlist")
    with st.expander(f"📦 未定ウィッシュリスト（{len(unassigned)}件）をまとめて日割りする", expanded=False):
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
                if uc3.button("配置", key=f"tray_btn_{uw['id']}", use_container_width=True):
                    client.update_wish_item(uw["id"], {"assigned_day": sel_day})
                    st.rerun()

    st.subheader("1日ごとのゆるいボード（時間軸なし）")
    view_mode = st.radio(
        "表示モード",
        ["ボード表示（全日程）", "1日フォーカス表示（タブ切替）"],
        horizontal=True,
        key=f"itinerary_view_{trip_id}",
    )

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
                    day_bookings=[b for b in bookings if _booking_belongs_to_day(b, d_num)],
                    day_photos=[p for p in photos if p["day_number"] == d_num],
                    unassigned_wishes=unassigned,
                    total_days=total_days,
                )
    else:
        # Render up to 3 columns per row so wide trips stay readable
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
                        day_wishes=[w for w in wish_items if w["assigned_day"] == d_num],
                        day_bookings=[b for b in bookings if _booking_belongs_to_day(b, d_num)],
                        day_photos=[p for p in photos if p["day_number"] == d_num],
                        unassigned_wishes=unassigned,
                        total_days=total_days,
                    )
