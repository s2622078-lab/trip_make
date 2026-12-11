"""Tab 4: Photo Upload (EXIF auto-paint), Collage Generator, and Japan Blank Map."""

from __future__ import annotations

from typing import Any

import streamlit as st
import streamlit.components.v1 as components

from frontend.api_client import ApiClient, ApiClientError
from frontend.japan_map import render_japan_map_html

TEMPLATE_OPTIONS = {
    "grid": "グリッド（最大9枚・正方形）",
    "polaroid": "ポラロイド風（最大4枚・縦長）",
    "magazine": "マガジン風（1枚メイン＋最大3枚サブ）",
}

THEME_OPTIONS = {
    "cream": "クリーム",
    "light": "ホワイト",
    "dark": "ダーク",
}


def render_summary_tab(client: ApiClient, trip: dict[str, Any]) -> None:
    trip_id = trip["id"]
    total_days = int(trip["nights"]) + 1

    st.subheader("1. 写真のアップロード（Exif位置情報から白地図を自動塗りつぶし）")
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
            "写真を選択（JPG / PNG / WEBP）",
            type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=True,
            key=f"sum_uploader_{trip_id}",
        )
        if st.button("アップロードしてExif解析", type="primary", key=f"sum_up_btn_{trip_id}"):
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
        st.markdown(f"**アップロード済み写真（{len(photos)}枚）**")
        cols = st.columns(4)
        for idx, ph in enumerate(photos):
            with cols[idx % 4]:
                with st.container(border=True):
                    img_bytes = client.fetch_photo_bytes(ph["image_url"])
                    st.image(img_bytes, use_container_width=True)
                    day_lbl = f"{ph['day_number']}日目" if ph["day_number"] else "日付未設定"
                    loc_lbl = ph["detected_region_name"] or "位置情報なし"
                    st.caption(f"{ph['original_filename']}\n{day_lbl} | 📍 {loc_lbl}")
                    if st.button("削除", key=f"del_photo_{ph['id']}", use_container_width=True):
                        client.delete_photo(ph["id"])
                        st.rerun()

    st.divider()
    st.subheader("2. SNS用コラージュ自動生成")
    if not photos:
        st.caption("写真を1枚以上アップロードするとコラージュを生成できます。")
    else:
        photo_labels = {
            p["id"]: f"#{p['id']} {p['original_filename']}"
            + (f" ({p['day_number']}日目)" if p["day_number"] else "")
            for p in photos
        }
        default_ids = [p["id"] for p in photos[:9]]

        c1, c2 = st.columns([2, 1])
        with c1:
            selected_ids = st.multiselect(
                "使う写真を選択",
                options=list(photo_labels.keys()),
                default=default_ids,
                format_func=lambda pid: photo_labels[pid],
                key=f"col_photos_{trip_id}",
            )
            col_title = st.text_input(
                "コラージュタイトル", value=trip["title"], key=f"col_title_{trip_id}"
            )
            col_sub = st.text_input(
                "サブタイトル",
                value=trip["destination"] or "",
                key=f"col_sub_{trip_id}",
            )
        with c2:
            template = st.selectbox(
                "テンプレート",
                options=list(TEMPLATE_OPTIONS.keys()),
                format_func=lambda k: TEMPLATE_OPTIONS[k],
                key=f"col_tpl_{trip_id}",
            )
            theme = st.selectbox(
                "カラーテーマ",
                options=list(THEME_OPTIONS.keys()),
                format_func=lambda k: THEME_OPTIONS[k],
                key=f"col_theme_{trip_id}",
            )

        collage_state_key = f"collage_png_{trip_id}"
        if st.button("コラージュ画像を生成", type="primary", key=f"gen_col_btn_{trip_id}"):
            if not selected_ids:
                st.warning("少なくとも1枚の写真を選択してください。")
            else:
                try:
                    png_bytes = client.create_collage(
                        trip_id,
                        {
                            "photo_ids": selected_ids,
                            "template": template,
                            "theme": theme,
                            "title": col_title,
                            "subtitle": col_sub,
                        },
                    )
                    st.session_state[collage_state_key] = png_bytes
                except ApiClientError as exc:
                    st.error(str(exc))

        if collage_state_key in st.session_state:
            st.image(
                st.session_state[collage_state_key],
                caption="生成されたコラージュプレビュー",
                width=460,
            )
            st.download_button(
                "PNG画像をダウンロード",
                data=st.session_state[collage_state_key],
                file_name=f"collage_trip_{trip_id}.png",
                mime="image/png",
            )

    st.divider()
    st.subheader("3. 行った場所の白地図塗りつぶし（日本47都道府県）")

    try:
        prefectures = client.list_prefectures()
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
