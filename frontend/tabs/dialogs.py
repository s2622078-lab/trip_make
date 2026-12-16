"""Shared modal dialogs for confirmations and photo previews."""

from __future__ import annotations

from typing import Any, Callable

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError


@st.dialog("旅行計画の削除確認")
def open_delete_trip_dialog(
    client: ApiClient,
    trip: dict[str, Any],
    on_deleted: Callable[[], None],
) -> None:
    """Show a modal confirmation dialog before deleting a trip."""
    tid = trip["id"]
    st.warning(
        f"「{trip['title']}」を削除すると、関連する予約・Wish・写真・白地図データもすべて削除され、元に戻せません。"
    )
    c_yes, c_no = st.columns(2)
    if c_yes.button(
        "はい、削除する",
        key=f"modal_del_yes_{tid}",
        type="primary",
        use_container_width=True,
    ):
        try:
            client.delete_trip(tid)
            share_code = (trip.get("share_code") or trip.get("share_id") or "").strip().upper()
            if share_code and "known_share_ids" in st.session_state:
                remaining = [
                    s
                    for s in st.session_state["known_share_ids"]
                    if s.upper() != share_code
                ]
                st.session_state["known_share_ids"] = remaining
                if st.session_state.get("_is_cloud_mode"):
                    if remaining:
                        st.query_params["shares"] = ",".join(remaining)
                    else:
                        st.query_params.pop("shares", None)
            if st.session_state.get("selected_trip_id") == tid:
                st.session_state.pop("selected_trip_id", None)
                st.query_params.pop("trip", None)
                st.query_params.pop("share", None)
            if st.session_state.get("summary_editing_trip_id") == tid:
                st.session_state.pop("summary_editing_trip_id", None)
                st.query_params.pop("summary_trip", None)
            st.toast("旅行計画を削除しました。")
            on_deleted()
        except ApiClientError as exc:
            st.error(str(exc))

    if c_no.button(
        "キャンセル",
        key=f"modal_del_no_{tid}",
        use_container_width=True,
    ):
        st.rerun()


@st.dialog("写真の一括削除確認")
def open_delete_photos_dialog(
    client: ApiClient,
    photo_ids: list[int],
    trip_id: int,
) -> None:
    """Show a modal confirmation dialog before bulk-deleting photos."""
    st.warning(f"選択された {len(photo_ids)} 枚の写真を削除します。元に戻せません。")
    c_yes, c_no = st.columns(2)
    if c_yes.button(
        "はい、まとめて削除する",
        key=f"modal_del_photos_yes_{trip_id}",
        type="primary",
        use_container_width=True,
    ):
        try:
            for pid in photo_ids:
                client.delete_photo(pid)
                st.session_state.pop(f"sel_photo_{pid}", None)
            st.toast(f"{len(photo_ids)} 枚の写真を削除しました。")
            st.rerun()
        except ApiClientError as exc:
            st.error(str(exc))

    if c_no.button(
        "キャンセル",
        key=f"modal_del_photos_no_{trip_id}",
        use_container_width=True,
    ):
        st.rerun()


@st.dialog("写真プレビュー", width="large")
def open_photo_preview_dialog(
    client: ApiClient,
    photo: dict[str, Any],
) -> None:
    """Show an enlarged photo preview inside a modal dialog."""
    try:
        img_bytes = client.fetch_photo_bytes(photo["image_url"])
    except ApiClientError as exc:
        st.error(str(exc))
        return

    day_lbl = f"{photo['day_number']}日目" if photo.get("day_number") else "日付未設定"
    loc_lbl = photo.get("detected_region_name") or "位置情報なし"
    st.image(
        img_bytes,
        caption=f"{photo.get('original_filename', '')}（{day_lbl} | {loc_lbl}）",
        use_container_width=True,
    )
