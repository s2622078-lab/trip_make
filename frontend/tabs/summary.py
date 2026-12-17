"""Tab 4: Photo Upload (EXIF auto-paint), Collage Generator, and Japan Blank Map."""

from __future__ import annotations

import base64
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable

import streamlit as st
import streamlit.components.v1 as components

from backend.services.collage import (
    DEFAULT_NEWSPAPER_BODY,
    DEFAULT_NEWSPAPER_CAPTION_FIRST,
    DEFAULT_NEWSPAPER_CAPTION_SUB,
    DEFAULT_NEWSPAPER_FOOTER,
    DEFAULT_NEWSPAPER_HEADLINE,
)
from frontend.api_client import ApiClient, ApiClientError
from frontend.japan_map import render_japan_map_html
from frontend.photo_viewer import render_fullscreen_photo_viewer, scroll_to_collage_anchor
from frontend.tabs.dialogs import (
    open_delete_photos_dialog,
    open_delete_trip_dialog,
)

TEMPLATE_OPTIONS = {
    "poster": "王道ポスター型（カラーパレット）",
    "gradient": "グラデーション・アート型",
    "newspaper": "モダン新聞型・写真日記",
    "black_grid": "黒枠シンプルグリッド",
}

BORDER_SIZE_OPTIONS = {
    "thin": "細め (8px)",
    "medium": "標準 (18px)",
    "thick": "太め (32px)",
}


def _default_numeric_date(trip: dict[str, Any]) -> str:
    """Return numeric-only date string for minimal collage templates."""
    start_str = trip.get("confirmed_start_date") or trip.get("start_window")
    if not start_str:
        return date.today().strftime("%Y.%m.%d")
    try:
        start_d = date.fromisoformat(str(start_str)[:10])
    except ValueError:
        return date.today().strftime("%Y.%m.%d")
    if trip.get("confirmed_start_date") and int(trip.get("nights") or 0) > 0:
        end_d = start_d + timedelta(days=int(trip["nights"]))
        return f"{start_d.strftime('%Y.%m.%d')} - {end_d.strftime('%m.%d')}"
    return start_d.strftime("%Y.%m.%d")


def _photo_data_uri(img_bytes: bytes, filename: str) -> str:
    lower = filename.lower()
    mime = "image/png" if lower.endswith(".png") else ("image/webp" if lower.endswith(".webp") else "image/jpeg")
    b64 = base64.b64encode(img_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


def format_trip_short_date(trip: dict[str, Any]) -> str:
    """Format trip start date as M/D (confirmed) or M/D〜 (window)."""
    if trip.get("confirmed_start_date"):
        d = date.fromisoformat(trip["confirmed_start_date"])
        return f"{d.month}/{d.day}"
    d = date.fromisoformat(trip["start_window"])
    return f"{d.month}/{d.day}〜"


def format_trip_archive_label(trip: dict[str, Any]) -> str:
    """Format a trip archive entry like '9/3 山口'."""
    date_str = format_trip_short_date(trip)
    place = (trip.get("destination") or "").strip()
    if place:
        return f"{date_str} {place}"
    return f"{date_str} {trip['title']}"


def render_summary_page(
    client: ApiClient,
    trips: list[dict[str, Any]],
    on_navigate: Callable[..., None],
) -> None:
    """Render the まとめ archive list ('9/3 山口 [編集]') or the selected trip's summary editor."""
    editing_id = st.session_state.get("summary_editing_trip_id")
    editing_trip = next((t for t in trips if t["id"] == editing_id), None)

    if editing_trip is None:
        h_left, h_right = st.columns([4, 1.2])
        h_left.subheader("まとめ")
        if h_right.button(
            "← ホームへ戻る", key="back_home_btn_summary_list", use_container_width=True
        ):
            on_navigate("home")

        if not trips:
            st.info("まだ旅行まとめはありません。ホームまたはサイドバーから旅行を作成しましょう。")
        else:
            st.caption("旅行ごとのまとめを選んで「編集」から写真・コラージュ・訪問地域を編集できます。")
            try:
                all_visited = client.list_visited_regions()
            except ApiClientError as exc:
                st.error(str(exc))
                all_visited = []

            regions_by_trip: dict[int, list[str]] = defaultdict(list)
            for vr in all_visited:
                if vr.get("trip_id") is not None:
                    regions_by_trip[vr["trip_id"]].append(vr["region_name"])

            for t in trips:
                tid = t["id"]
                label = format_trip_archive_label(t)
                place = (t.get("destination") or "").strip()
                try:
                    t_photos = client.list_photos(tid)
                except ApiClientError:
                    t_photos = []
                n_photos = len(t_photos)
                thumb_url = t.get("header_image_url") or (
                    t_photos[0]["image_url"] if t_photos else None
                )
                visited_names = list(dict.fromkeys(regions_by_trip.get(tid, [])))
                visited_txt = "・".join(visited_names) if visited_names else "未記録"

                with st.container(border=True):
                    c_thumb, c_title, c_meta, c_btn = st.columns([1.1, 2.4, 2.0, 1.0])
                    with c_thumb:
                        if thumb_url:
                            try:
                                thumb_bytes = client.fetch_photo_bytes(thumb_url)
                                st.image(thumb_bytes, use_container_width=True)
                            except ApiClientError:
                                st.caption("No Image")
                        else:
                            st.markdown(
                                "<div style='height:76px;background:#F1F5F9;border-radius:8px;"
                                "display:flex;align-items:center;justify-content:center;"
                                "color:#94A3B8;font-size:12px;'>No Photo</div>",
                                unsafe_allow_html=True,
                            )
                    with c_title:
                        st.markdown(f"#### {label}")
                        if place and t["title"] != place:
                            st.caption(f"{t['title']}（{t['nights']}泊{t['nights'] + 1}日）")
                        else:
                            st.caption(f"{t['nights']}泊{t['nights'] + 1}日")
                    with c_meta:
                        st.caption(f"写真 {n_photos}枚　|　予算 ¥{t['budget']:,}")
                        st.caption(f"訪問地域: {visited_txt}")
                    with c_btn:
                        if st.button(
                            "編集",
                            key=f"summary_edit_btn_{tid}",
                            type="primary",
                            use_container_width=True,
                        ):
                            on_navigate("summary", summary_trip_id=tid)

        st.divider()
        st.subheader("行った場所の白地図（全旅行の累計）")
        try:
            prefectures = client.list_prefectures()
            all_visited_map = client.list_visited_regions()
            map_html = render_japan_map_html(all_visited_map, prefectures)
            components.html(map_html, height=690, scrolling=False)
        except ApiClientError as exc:
            st.error(str(exc))
        return

    # Edit view for a specific trip
    e_id = editing_trip["id"]
    h_title, h_list, h_plan, h_home = st.columns([2.8, 1.2, 1.1, 1.1])
    h_title.subheader(f"{format_trip_archive_label(editing_trip)} — まとめ編集")
    if h_list.button("← 一覧に戻る", key="summary_back_to_list_btn", use_container_width=True):
        on_navigate("summary", clear_summary_trip=True)
    if h_plan.button("計画へ", key="summary_edit_go_plan_btn", use_container_width=True):
        st.session_state["selected_trip_id"] = e_id
        on_navigate("plan")
    if h_home.button("← ホーム", key="back_home_btn_summary_edit", use_container_width=True):
        on_navigate("home")

    with st.expander("基本情報を編集（タイトル・目的地・確定日・予算）", expanded=False):
        with st.form(f"summary_edit_trip_meta_{e_id}"):
            fc1, fc2 = st.columns(2)
            ed_title = fc1.text_input("タイトル*", value=editing_trip["title"])
            ed_dest = fc2.text_input("目的地", value=editing_trip["destination"])

            fc3, fc4, fc5 = st.columns([1.2, 1.2, 1])
            use_conf = fc3.checkbox(
                "確定日を設定",
                value=editing_trip["confirmed_start_date"] is not None,
                key=f"sum_use_conf_{e_id}",
            )
            conf_default = (
                date.fromisoformat(editing_trip["confirmed_start_date"])
                if editing_trip["confirmed_start_date"]
                else date.fromisoformat(editing_trip["start_window"])
            )
            ed_conf = fc4.date_input("開始日", value=conf_default, key=f"sum_conf_d_{e_id}")
            ed_budget = fc5.number_input(
                "総予算 (円)",
                min_value=0,
                step=5000,
                value=int(editing_trip["budget"]),
                key=f"sum_budget_{e_id}",
            )

            if st.form_submit_button("基本情報を更新", type="primary"):
                if not ed_title.strip():
                    st.error("タイトルを入力してください。")
                else:
                    try:
                        client.update_trip(
                            e_id,
                            {
                                "title": ed_title.strip(),
                                "destination": ed_dest.strip(),
                                "budget": int(ed_budget),
                                "confirmed_start_date": ed_conf.isoformat() if use_conf else None,
                                "clear_confirmed_start_date": not use_conf,
                            },
                        )
                        st.success("基本情報を更新しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

        if st.button(
            "この旅行を削除",
            key=f"summary_delete_trip_btn_{e_id}",
            type="secondary",
            use_container_width=True,
        ):
            open_delete_trip_dialog(
                client,
                editing_trip,
                on_deleted=lambda: on_navigate("summary", clear_summary_trip=True),
            )

    render_summary_tab(client, editing_trip)


def render_summary_tab(client: ApiClient, trip: dict[str, Any]) -> None:
    trip_id = trip["id"]
    total_days = int(trip["nights"]) + 1

    st.subheader("1. 写真のアップロード")
    day_options = [None] + list(range(1, total_days + 1))

    with st.container(border=True):
        c1, c2 = st.columns([1, 2])
        upload_day = c1.selectbox(
            "写真の撮影日（任意）",
            options=day_options,
            format_func=lambda d: "指定なし" if d is None else f"{d}日目",
            key=f"sum_up_day_{trip_id}",
        )
        files = c2.file_uploader(
            "写真を選択（JPG / PNG / WEBP / HEIC）",
            type=["jpg", "jpeg", "png", "webp", "heic", "heif"],
            accept_multiple_files=True,
            key=f"sum_uploader_{trip_id}",
        )
        if st.button("写真をアップロード", type="primary", key=f"sum_up_btn_{trip_id}"):
            if not files:
                st.warning("アップロードする写真を選択してください。")
            else:
                detected_names: list[str] = []
                for uf in files:
                    try:
                        res = client.upload_photo(
                            trip_id,
                            uf.name,
                            uf.getvalue(),
                            uf.type or "image/jpeg",
                            day_number=upload_day,
                        )
                        if res.get("auto_marked_region"):
                            detected_names.append(res["auto_marked_region"]["region_name"])
                    except ApiClientError as exc:
                        st.error(f"{uf.name}: {exc}")
                if detected_names:
                    unique_names = "・".join(dict.fromkeys(detected_names))
                    st.success(f"アップロード完了！Exif位置情報から「{unique_names}」を白地図に自動記録しました。")
                else:
                    st.success("アップロード完了！（Exif GPSが含まれない場合は下の白地図セクションから手動登録できます）")
                st.rerun()

    try:
        photos = client.list_photos(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not photos:
        st.info("まだ写真がアップロードされていません。")
    else:
        current_header_id = trip.get("header_photo_id")
        photo_by_id = {ph["id"]: ph for ph in photos}
        header_options: list[int | None] = [None] + [ph["id"] for ph in photos]
        header_idx = (
            header_options.index(current_header_id) if current_header_id in photo_by_id else 0
        )

        with st.container(border=True):
            if current_header_id in photo_by_id:
                cur_ph = photo_by_id[current_header_id]
                st.markdown(
                    f"<div style='display:inline-flex;align-items:center;gap:6px;"
                    f"background:#DCFCE7;color:#15803D;border:1px solid #86EFAC;"
                    f"border-radius:999px;padding:3px 12px;font-size:13px;font-weight:700;"
                    f"margin-bottom:8px;'>✓ ヘッダーに選択済み: #{current_header_id} {cur_ph['original_filename']}</div>",
                    unsafe_allow_html=True,
                )
            else:
                st.caption("現在は「自動（最新の写真）」が表紙に使われます。下の写真からヘッダー画像を選べます。")
            hs_c1, hs_c2 = st.columns([3.0, 1.2])
            chosen_header_id = hs_c1.selectbox(
                "まとめのヘッダー画像（ホーム・まとめ一覧の表紙にも使われます）",
                options=header_options,
                index=header_idx,
                format_func=lambda pid: (
                    "自動（最新の写真）"
                    if pid is None
                    else ("【選択済み】" if pid == current_header_id else "")
                    + f"#{pid} {photo_by_id[pid]['original_filename']}"
                    + (
                        f" ({photo_by_id[pid]['day_number']}日目)"
                        if photo_by_id[pid].get("day_number")
                        else ""
                    )
                ),
                key=f"header_photo_sel_{trip_id}",
            )
            with hs_c2:
                st.markdown("<div style='height: 28px;'></div>", unsafe_allow_html=True)
                if st.button(
                    "ヘッダーを更新",
                    key=f"apply_header_photo_btn_{trip_id}",
                    type="primary",
                    use_container_width=True,
                ):
                    try:
                        if chosen_header_id is None:
                            client.update_trip(trip_id, {"clear_header_photo": True})
                            st.toast("ヘッダー画像を自動に戻しました。")
                        else:
                            client.update_trip(trip_id, {"header_photo_id": chosen_header_id})
                            st.toast("まとめのヘッダー画像を設定しました。")
                        st.rerun()
                    except ApiClientError as exc:
                        st.error(str(exc))

        selected_photo_ids = [
            ph["id"] for ph in photos if st.session_state.get(f"sel_photo_{ph['id']}", False)
        ]

        # Precompute photo metadata and data URIs so the fullscreen viewer can run
        # BEFORE any `sel_photo_{pid}` checkbox widgets are instantiated.
        prepared_photos: list[dict[str, Any]] = []
        viewer_photos: list[dict[str, Any]] = []
        for idx, ph in enumerate(photos):
            pid = ph["id"]
            img_bytes = client.fetch_photo_bytes(ph["image_url"])
            data_uri = _photo_data_uri(img_bytes, ph.get("original_filename") or "")
            day_lbl = f"{ph['day_number']}日目" if ph["day_number"] else "日付未設定"
            loc_lbl = ph["detected_region_name"] or "位置情報なし"
            prepared_photos.append(
                {
                    "photo": ph,
                    "idx": idx,
                    "pid": pid,
                    "data_uri": data_uri,
                    "day_lbl": day_lbl,
                    "loc_lbl": loc_lbl,
                }
            )
            viewer_photos.append(
                {
                    "id": pid,
                    "src": data_uri,
                    "filename": ph["original_filename"],
                    "meta": f"{day_lbl} | {loc_lbl}",
                }
            )

        if st.session_state.get(f"photo_viewer_open_{trip_id}", False):
            action = render_fullscreen_photo_viewer(
                trip_id=trip_id,
                photos_payload=viewer_photos,
                initial_index=st.session_state.get(f"photo_viewer_index_{trip_id}", 0),
                selected_ids=selected_photo_ids,
                open_nonce=st.session_state.get(f"photo_viewer_nonce_{trip_id}", 0),
            )
            if action is not None:
                new_selected = {int(v) for v in action.get("selected_ids", [])}
                for ph in photos:
                    st.session_state[f"sel_photo_{ph['id']}"] = ph["id"] in new_selected
                st.session_state[f"photo_viewer_open_{trip_id}"] = False
                if action.get("type") == "create_collage" and new_selected:
                    st.session_state[f"col_photos_{trip_id}"] = [
                        ph["id"] for ph in photos if ph["id"] in new_selected
                    ]
                    st.session_state[f"scroll_to_collage_{trip_id}"] = True
                st.rerun()

        ph_h1, ph_h2, ph_h3 = st.columns([2.2, 1.4, 1.2])
        ph_h1.markdown(f"**アップロード済み写真（{len(photos)}枚）**")
        if ph_h2.button(
            f"選択を削除（{len(selected_photo_ids)}枚）",
            key=f"del_sel_photos_btn_{trip_id}",
            disabled=not selected_photo_ids,
            use_container_width=True,
        ):
            open_delete_photos_dialog(client, selected_photo_ids, trip_id)
        if ph_h3.button(
            "すべて削除",
            key=f"del_all_photos_btn_{trip_id}",
            use_container_width=True,
        ):
            open_delete_photos_dialog(client, [ph["id"] for ph in photos], trip_id)

        cols = st.columns(4)
        photo_btn_css: list[str] = []
        for item in prepared_photos:
            ph = item["photo"]
            idx = item["idx"]
            pid = item["pid"]
            data_uri = item["data_uri"]
            day_lbl = item["day_lbl"]
            loc_lbl = item["loc_lbl"]
            with cols[idx % 4]:
                is_header = pid == current_header_id
                is_selected = bool(st.session_state.get(f"sel_photo_{pid}", False))

                with st.container(border=True, key=f"summary_photo_card_{pid}"):
                    top_l, top_r = st.columns([1.0, 1.8])
                    top_l.checkbox("選択", key=f"sel_photo_{pid}")
                    badges: list[str] = []
                    if is_selected:
                        badges.append(
                            "<span style='background:#DBEAFE;color:#1D4ED8;"
                            "border:1px solid #93C5FD;border-radius:999px;"
                            "padding:2px 8px;font-size:11px;font-weight:700;'>"
                            "✓ 選択中</span>"
                        )
                    if is_header:
                        badges.append(
                            "<span style='background:#DCFCE7;color:#15803D;"
                            "border:1px solid #86EFAC;border-radius:999px;"
                            "padding:2px 8px;font-size:11px;font-weight:700;'>"
                            "✓ ヘッダー選択済み</span>"
                        )
                    if badges:
                        top_r.markdown(
                            "<div style='display:flex;flex-wrap:wrap;justify-content:flex-end;"
                            f"gap:4px;margin-top:4px;'>{''.join(badges)}</div>",
                            unsafe_allow_html=True,
                        )

                    if is_selected:
                        card_border_css = f"""
                        .st-key-summary_photo_card_{pid} {{
                          border: 2.5px solid #2563EB !important;
                          background-color: #EFF6FF !important;
                          box-shadow: 0 4px 12px rgba(37, 99, 235, 0.14) !important;
                        }}
                        """
                        img_border = "3px solid #2563EB"
                    elif is_header:
                        card_border_css = f"""
                        .st-key-summary_photo_card_{pid} {{
                          border: 2px solid #0F766E !important;
                          background-color: #F0FDF4 !important;
                        }}
                        """
                        img_border = "3px solid #0F766E"
                    else:
                        card_border_css = ""
                        img_border = "1px solid #E2E8F0"

                    photo_btn_css.append(
                        f"""
                        {card_border_css}
                        .st-key-summary_zoom_photo_{pid} button {{
                          width: 100% !important;
                          height: 150px !important;
                          min-height: 150px !important;
                          padding: 0 !important;
                          border-radius: 8px !important;
                          border: {img_border} !important;
                          background-image: url("{data_uri}") !important;
                          background-size: cover !important;
                          background-position: center !important;
                          background-color: transparent !important;
                        }}
                        .st-key-summary_zoom_photo_{pid} button p {{
                          display: none !important;
                        }}
                        """
                    )
                    if st.button(" ", key=f"summary_zoom_photo_{pid}", use_container_width=True):
                        st.session_state[f"photo_viewer_open_{trip_id}"] = True
                        st.session_state[f"photo_viewer_index_{trip_id}"] = idx
                        st.session_state[f"photo_viewer_nonce_{trip_id}"] = (
                            st.session_state.get(f"photo_viewer_nonce_{trip_id}", 0) + 1
                        )
                        st.rerun()
                    st.caption(f"{ph['original_filename']}\n{day_lbl} | {loc_lbl}")
                    if is_header:
                        if st.button(
                            "選択済み（解除）",
                            key=f"clear_header_photo_{pid}",
                            type="primary",
                            use_container_width=True,
                        ):
                            try:
                                client.update_trip(trip_id, {"clear_header_photo": True})
                                st.rerun()
                            except ApiClientError as exc:
                                st.error(str(exc))
                    else:
                        if st.button(
                            "ヘッダーに設定",
                            key=f"set_header_photo_{pid}",
                            use_container_width=True,
                        ):
                            try:
                                client.update_trip(trip_id, {"header_photo_id": pid})
                                st.rerun()
                            except ApiClientError as exc:
                                st.error(str(exc))
                    if st.button("削除", key=f"del_photo_{pid}", use_container_width=True):
                        client.delete_photo(pid)
                        st.session_state.pop(f"sel_photo_{pid}", None)
                        st.session_state[f"photo_viewer_open_{trip_id}"] = False
                        st.rerun()
        if photo_btn_css:
            st.markdown(f"<style>{''.join(photo_btn_css)}</style>", unsafe_allow_html=True)

        # Sticky footer bar for photo selection -> collage flow
        selected_photo_ids = [
            ph["id"] for ph in photos if st.session_state.get(f"sel_photo_{ph['id']}", False)
        ]
        st.markdown(
            f"""
            <style>
              .st-key-gallery_sticky_footer_{trip_id} {{
                position: sticky;
                bottom: 12px;
                z-index: 90;
                background: rgba(255, 255, 255, 0.94);
                backdrop-filter: blur(10px);
                border: 1px solid #CBD5E1;
                border-radius: 14px;
                padding: 10px 16px;
                box-shadow: 0 8px 24px rgba(15, 23, 42, 0.12);
                margin-top: 8px;
              }}
            </style>
            """,
            unsafe_allow_html=True,
        )
        with st.container(key=f"gallery_sticky_footer_{trip_id}"):
            gf_l, gf_r = st.columns([2.6, 1.4])
            with gf_l:
                st.markdown(f"**選択中: {len(selected_photo_ids)}枚**")
                if not selected_photo_ids:
                    st.caption("写真をタップして拡大表示・選択できます。")
            with gf_r:
                if st.button(
                    f"コラージュを作成（{len(selected_photo_ids)}枚）"
                    if selected_photo_ids
                    else "コラージュを作成",
                    key=f"gallery_create_collage_btn_{trip_id}",
                    type="primary",
                    disabled=not selected_photo_ids,
                    use_container_width=True,
                ):
                    st.session_state[f"col_photos_{trip_id}"] = list(selected_photo_ids)
                    st.session_state[f"scroll_to_collage_{trip_id}"] = True
                    st.rerun()

    st.divider()
    st.markdown(f'<div id="collage-section-{trip_id}"></div>', unsafe_allow_html=True)
    st.subheader("2. SNS用コラージュ自動生成")
    if st.session_state.pop(f"scroll_to_collage_{trip_id}", False):
        scroll_nonce = st.session_state.get(f"scroll_collage_nonce_{trip_id}", 0) + 1
        st.session_state[f"scroll_collage_nonce_{trip_id}"] = scroll_nonce
        scroll_to_collage_anchor(trip_id, nonce=scroll_nonce)
    if not photos:
        st.caption("写真を1枚以上アップロードするとコラージュを生成できます。")
    else:
        photo_labels = {
            p["id"]: f"#{p['id']} {p['original_filename']}"
            + (f" ({p['day_number']}日目)" if p["day_number"] else "")
            for p in photos
        }
        default_ids = [p["id"] for p in photos[:9]]
        col_key = f"col_photos_{trip_id}"
        if col_key not in st.session_state:
            st.session_state[col_key] = default_ids
        else:
            st.session_state[col_key] = [
                pid for pid in st.session_state[col_key] if pid in photo_labels
            ]

        c1, c2 = st.columns([1.4, 1.0])
        with c1:
            selected_ids = st.multiselect(
                "使う写真を選択",
                options=list(photo_labels.keys()),
                format_func=lambda pid: photo_labels[pid],
                key=col_key,
            )
        with c2:
            template = st.selectbox(
                "テンプレート",
                options=list(TEMPLATE_OPTIONS.keys()),
                format_func=lambda k: TEMPLATE_OPTIONS[k],
                key=f"col_tpl_{trip_id}",
            )

        default_date = _default_numeric_date(trip)
        news_date = default_date
        headline = ""
        article_body = ""
        footer_memo = ""
        photo_captions: list[str] = []
        border_size = "medium"

        if template in ("poster", "gradient"):
            st.caption(f"自動配置される日付（数字のみ）: {default_date}")
        elif template == "newspaper":
            news_today = date.today().strftime("%Y.%m.%d")
            n_col1, n_col2 = st.columns([1, 2])
            with n_col1:
                news_date = st.text_input(
                    "日付",
                    value=news_today,
                    key=f"col_news_date_{trip_id}",
                )
            with n_col2:
                headline = st.text_input(
                    "大見出し",
                    value=DEFAULT_NEWSPAPER_HEADLINE,
                    placeholder="例：年末年始大お友達ツアー",
                    key=f"col_headline_{trip_id}",
                )
            article_body = st.text_area(
                "本文（メイン記事）",
                value=DEFAULT_NEWSPAPER_BODY,
                height=110,
                placeholder="リード文や旅のエピソードを入力してください（未入力時は仮テキストが入ります）",
                key=f"col_body_{trip_id}",
            )
            footer_memo = st.text_input(
                "旅メモ / フッター情報",
                value=DEFAULT_NEWSPAPER_FOOTER,
                placeholder="例：本日の旅メモ ｜ 天気：晴れ ｜ 場所：都内散策",
                key=f"col_footer_{trip_id}",
            )
            if selected_ids:
                with st.expander("各写真のキャプション（最大5枚）", expanded=True):
                    for idx_p, pid in enumerate(selected_ids[:5], start=1):
                        default_cap = (
                            DEFAULT_NEWSPAPER_CAPTION_FIRST
                            if idx_p == 1
                            else DEFAULT_NEWSPAPER_CAPTION_SUB
                        )
                        cap_val = st.text_input(
                            f"写真{idx_p}（{photo_labels[pid]}）",
                            value=default_cap,
                            key=f"col_news_cap_{trip_id}_{idx_p}_{pid}",
                        )
                        photo_captions.append(cap_val)
        elif template == "black_grid":
            border_size = st.radio(
                "枠線の太さ",
                options=list(BORDER_SIZE_OPTIONS.keys()),
                format_func=lambda k: BORDER_SIZE_OPTIONS[k],
                index=1,
                horizontal=True,
                key=f"col_border_{trip_id}",
            )
            st.caption("選択した写真の枚数に応じて、文字なしの均等な黒枠グリッドを作成します。")

        def _build_collage_payload() -> dict[str, Any]:
            if template == "newspaper":
                return {
                    "photo_ids": selected_ids,
                    "template": template,
                    "date_text": news_date,
                    "headline": headline,
                    "article_body": article_body,
                    "photo_captions": photo_captions,
                    "footer_memo": footer_memo,
                }
            if template == "black_grid":
                return {
                    "photo_ids": selected_ids,
                    "template": template,
                    "border_size": border_size,
                }
            return {
                "photo_ids": selected_ids,
                "template": template,
                "date_text": default_date,
            }

        collage_state_key = f"collage_png_{trip_id}"
        collage_payload_key = f"collage_payload_{trip_id}"
        if st.button("コラージュ画像を生成", type="primary", key=f"gen_col_btn_{trip_id}"):
            if not selected_ids:
                st.warning("少なくとも1枚の写真を選択してください。")
            else:
                payload = _build_collage_payload()
                try:
                    png_bytes = client.create_collage(trip_id, payload)
                    st.session_state[collage_state_key] = png_bytes
                    st.session_state[collage_payload_key] = payload
                except ApiClientError as exc:
                    st.error(str(exc))

        if collage_state_key in st.session_state:
            st.image(
                st.session_state[collage_state_key],
                caption="生成されたコラージュプレビュー",
                width=460,
            )
            act_l, act_r = st.columns([1.2, 1.2])
            act_l.download_button(
                "PNG画像をダウンロード",
                data=st.session_state[collage_state_key],
                file_name=f"collage_trip_{trip_id}.png",
                mime="image/png",
                use_container_width=True,
            )
            if act_r.button(
                "このコラージュを保存",
                key=f"save_col_btn_{trip_id}",
                type="primary",
                use_container_width=True,
            ):
                save_payload = st.session_state.get(collage_payload_key) or _build_collage_payload()
                try:
                    client.save_collage(trip_id, save_payload)
                    st.toast("コラージュを保存しました！")
                    st.rerun()
                except ApiClientError as exc:
                    st.error(str(exc))

    st.divider()
    st.subheader("3. 作成済みコラージュ一覧")
    try:
        saved_collages = client.list_collages(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        saved_collages = []

    if not saved_collages:
        st.info("まだ作成されたコラージュはありません")
    else:
        prepared_collages: list[dict[str, Any]] = []
        viewer_collages: list[dict[str, Any]] = []
        for idx, col in enumerate(saved_collages):
            cid = col["id"]
            try:
                c_bytes = client.fetch_photo_bytes(col["image_url"])
            except ApiClientError:
                c_bytes = b""
            data_uri = _photo_data_uri(c_bytes, f"collage_{cid}.png") if c_bytes else ""
            tpl_key = col.get("template", "poster")
            tpl_lbl = TEMPLATE_OPTIONS.get(tpl_key, tpl_key)
            theme_val = col.get("theme") or ""
            thm_lbl = BORDER_SIZE_OPTIONS.get(theme_val, "") if tpl_key == "black_grid" else ""
            created_lbl = (col.get("created_at") or "")[:16].replace("T", " ")
            title_lbl = col.get("title") or trip["title"]
            meta_lbl = " | ".join(p for p in (tpl_lbl, thm_lbl, created_lbl) if p)
            prepared_collages.append(
                {
                    "collage": col,
                    "idx": idx,
                    "cid": cid,
                    "bytes": c_bytes,
                    "data_uri": data_uri,
                    "title_lbl": title_lbl,
                    "tpl_lbl": tpl_lbl,
                    "thm_lbl": thm_lbl,
                    "created_lbl": created_lbl,
                }
            )
            if data_uri:
                viewer_collages.append(
                    {
                        "id": cid,
                        "src": data_uri,
                        "filename": title_lbl,
                        "meta": meta_lbl,
                    }
                )

        if st.session_state.get(f"collage_viewer_open_{trip_id}", False) and viewer_collages:
            c_action = render_fullscreen_photo_viewer(
                trip_id=trip_id,
                photos_payload=viewer_collages,
                initial_index=st.session_state.get(f"collage_viewer_index_{trip_id}", 0),
                selected_ids=[],
                open_nonce=st.session_state.get(f"collage_viewer_nonce_{trip_id}", 0),
                read_only=True,
                viewer_id="collages",
            )
            if c_action is not None:
                st.session_state[f"collage_viewer_open_{trip_id}"] = False
                st.rerun()

        c_cols = st.columns(3)
        collage_btn_css: list[str] = []
        for item in prepared_collages:
            col = item["collage"]
            cid = item["cid"]
            idx = item["idx"]
            c_bytes = item["bytes"]
            data_uri = item["data_uri"]
            with c_cols[idx % 3]:
                with st.container(border=True, key=f"saved_collage_card_{cid}"):
                    if data_uri:
                        collage_btn_css.append(
                            f"""
                            .st-key-summary_zoom_collage_{cid} button {{
                              width: 100% !important;
                              height: 220px !important;
                              min-height: 220px !important;
                              padding: 0 !important;
                              border-radius: 8px !important;
                              border: 1px solid #E2E8F0 !important;
                              background-image: url("{data_uri}") !important;
                              background-size: contain !important;
                              background-repeat: no-repeat !important;
                              background-position: center !important;
                              background-color: #F8FAFC !important;
                            }}
                            .st-key-summary_zoom_collage_{cid} button p {{
                              display: none !important;
                            }}
                            """
                        )
                        if st.button(" ", key=f"summary_zoom_collage_{cid}", use_container_width=True):
                            st.session_state[f"collage_viewer_open_{trip_id}"] = True
                            st.session_state[f"collage_viewer_index_{trip_id}"] = idx
                            st.session_state[f"collage_viewer_nonce_{trip_id}"] = (
                                st.session_state.get(f"collage_viewer_nonce_{trip_id}", 0) + 1
                            )
                            st.rerun()
                    st.markdown(f"**{item['title_lbl']}**")
                    sub_line = " | ".join(
                        p for p in (item["thm_lbl"], item["created_lbl"]) if p
                    )
                    st.caption(
                        f"{item['tpl_lbl']}\n{sub_line}" if sub_line else item["tpl_lbl"]
                    )
                    if c_bytes:
                        st.download_button(
                            "ダウンロード",
                            data=c_bytes,
                            file_name=f"collage_trip_{trip_id}_{cid}.png",
                            mime="image/png",
                            key=f"dl_saved_collage_{cid}",
                            use_container_width=True,
                        )
                    if st.button("削除", key=f"del_saved_collage_{cid}", use_container_width=True):
                        try:
                            client.delete_collage(cid, trip_id=trip_id)
                            st.session_state[f"collage_viewer_open_{trip_id}"] = False
                            st.toast("コラージュを削除しました。")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))
        if collage_btn_css:
            st.markdown(f"<style>{''.join(collage_btn_css)}</style>", unsafe_allow_html=True)

    st.divider()
    st.subheader("4. 行った場所の白地図塗りつぶし（日本47都道府県）")

    try:
        prefectures = client.list_prefectures()
        st.caption("写真をアップロードすると白地図が埋まるよ")
        scope = st.radio(
            "表示範囲",
            ["全旅行の累計", "この旅行のみ"],
            horizontal=True,
            key=f"map_scope_{trip_id}",
        )
        visited = (
            client.list_visited_regions()
            if scope == "全旅行の累計"
            else client.list_visited_regions(trip_id=trip_id)
        )
    except ApiClientError as exc:
        st.error(str(exc))
        return

    map_html = render_japan_map_html(visited, prefectures)
    components.html(map_html, height=690, scrolling=False)

    with st.expander("手動で都道府県を追加・解除する（Exifがない写真用）", expanded=False):
        pref_options = {p["code"]: f"{p['name']} ({p['region_group']})" for p in prefectures}
        mc1, mc2 = st.columns([3, 1])
        chosen_pref = mc1.selectbox(
            "都道府県を選択",
            options=list(pref_options.keys()),
            format_func=lambda code: pref_options[code],
            key=f"manual_pref_sel_{trip_id}",
        )
        if mc2.button("この旅行で塗りつぶす", key=f"manual_pref_btn_{trip_id}", use_container_width=True):
            try:
                client.add_visited_region(chosen_pref, trip_id=trip_id)
                st.success("白地図に登録しました。")
                st.rerun()
            except ApiClientError as exc:
                st.error(str(exc))

        if visited:
            st.markdown("**記録済みの地域**")
            for vr in visited:
                vc1, vc2 = st.columns([4, 1])
                src_txt = "Exif自動" if vr["source"] == "exif" else "手動"
                vc1.write(f"- {vr['region_name']}（{vr['region_code']} / {src_txt}）")
                if vc2.button("削除", key=f"del_vr_{vr['id']}"):
                    client.delete_visited_region(vr["id"])
                    st.rerun()
