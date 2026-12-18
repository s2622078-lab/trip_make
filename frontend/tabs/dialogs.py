"""Shared modal dialogs for confirmations and photo previews."""

from __future__ import annotations

from datetime import date, timedelta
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


@st.dialog("計画から抜ける確認")
def open_leave_trip_dialog(
    client: ApiClient,
    trip: dict[str, Any],
    member_name: str,
    on_left: Callable[[], None],
) -> None:
    """Show a modal confirmation dialog before leaving a shared trip without deleting it."""
    tid = trip["id"]
    st.warning(
        f"「{trip['title']}」から抜けると、自分の旅行一覧からこの計画が非表示になり、メンバー一覧からも外れます。"
    )
    st.caption(
        "旅行計画のデータ自体は削除されないため、他のメンバーは引き続き閲覧・編集できます。参加コードがあれば後から再参加できます。"
    )
    c_yes, c_no = st.columns(2)
    if c_yes.button(
        "はい、計画から抜ける",
        key=f"modal_leave_yes_{tid}",
        type="primary",
        use_container_width=True,
    ):
        try:
            client.leave_trip(tid, member_name=member_name)
            share_code = (trip.get("share_code") or trip.get("share_id") or "").strip().upper()
            if share_code and "known_share_ids" in st.session_state:
                remaining = [
                    s
                    for s in st.session_state["known_share_ids"]
                    if s.upper() != share_code
                ]
                st.session_state["known_share_ids"] = remaining
                if st.session_state.get("_is_isolated_mode") or st.session_state.get("_is_cloud_mode"):
                    if remaining and not st.session_state.get("auth_user"):
                        st.query_params["shares"] = ",".join(remaining)
                    else:
                        st.query_params.pop("shares", None)
            if st.session_state.get("selected_trip_id") == tid:
                st.session_state.pop("selected_trip_id", None)
                st.session_state["_cleared_active_trip"] = True
                st.query_params.pop("trip", None)
                st.query_params.pop("share", None)
            if st.session_state.get("summary_editing_trip_id") == tid:
                st.session_state.pop("summary_editing_trip_id", None)
                st.query_params.pop("summary_trip", None)
            st.session_state.pop("_synced_cookie_state", None)
            st.toast(f"「{trip['title']}」から抜けました。")
            on_left()
        except ApiClientError as exc:
            st.error(str(exc))

    if c_no.button(
        "キャンセル",
        key=f"modal_leave_no_{tid}",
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


@st.dialog("ログイン / アカウント登録")
def open_auth_dialog(
    client: ApiClient,
    on_authenticated: Callable[[dict[str, Any]], None],
) -> None:
    """Show a modal dialog for logging in or registering a new account to save trip plans."""
    st.caption(
        "ログインすると旅行計画がアカウントに自動保存され、URLをコピーしなくても別のブラウザやPCからいつでも開けます。"
        "現在開いている旅行計画も自動でアカウントに引き継がれます。"
    )
    claim_codes = list(st.session_state.get("known_share_ids", []))
    tab_login, tab_register = st.tabs(["ログイン", "新規登録"])

    with tab_login:
        with st.form("auth_modal_login_form"):
            login_id = st.text_input(
                "ユーザーID",
                placeholder="登録したユーザーIDを入力",
                key="auth_login_username",
            )
            login_pw = st.text_input(
                "パスワード",
                type="password",
                placeholder="パスワードを入力",
                key="auth_login_password",
            )
            login_submitted = st.form_submit_button(
                "ログインする",
                type="primary",
                use_container_width=True,
            )
            if login_submitted:
                if not login_id.strip() or not login_pw:
                    st.error("ユーザーIDとパスワードを入力してください。")
                else:
                    try:
                        res = client.login(
                            username=login_id.strip(),
                            password=login_pw,
                            claim_share_codes=claim_codes,
                        )
                        on_authenticated(res)
                    except ApiClientError as exc:
                        st.error(str(exc))

    with tab_register:
        default_disp = st.session_state.get("current_member_name", "")
        if default_disp == "自分":
            default_disp = ""
        with st.form("auth_modal_register_form"):
            reg_id = st.text_input(
                "ユーザーID（2文字以上・空白なし）",
                placeholder="例: taro_2026",
                key="auth_reg_username",
            )
            reg_disp = st.text_input(
                "表示名（メンバー名・任意）",
                value=default_disp,
                placeholder="例: たろう（未入力ならユーザーIDを使います）",
                key="auth_reg_display_name",
            )
            reg_pw = st.text_input(
                "パスワード（4文字以上）",
                type="password",
                placeholder="4文字以上で入力",
                key="auth_reg_password",
            )
            reg_pw_confirm = st.text_input(
                "パスワード（確認）",
                type="password",
                placeholder="もう一度同じパスワードを入力",
                key="auth_reg_password_confirm",
            )
            reg_submitted = st.form_submit_button(
                "アカウントを作成して保存する",
                type="primary",
                use_container_width=True,
            )
            if reg_submitted:
                if not reg_id.strip():
                    st.error("ユーザーIDを入力してください。")
                elif len(reg_pw) < 4:
                    st.error("パスワードは4文字以上で入力してください。")
                elif reg_pw != reg_pw_confirm:
                    st.error("確認用パスワードが一致しません。")
                else:
                    try:
                        res = client.register(
                            username=reg_id.strip(),
                            password=reg_pw,
                            display_name=reg_disp.strip(),
                            claim_share_codes=claim_codes,
                        )
                        on_authenticated(res)
                    except ApiClientError as exc:
                        st.error(str(exc))


@st.dialog("アカウント消去の確認")
def open_delete_account_dialog(
    client: ApiClient,
    auth_user: dict[str, Any],
    on_deleted: Callable[[], None],
) -> None:
    """Show a password-confirmed modal dialog before permanently deleting an account."""
    username = auth_user.get("username") or ""
    display_name = auth_user.get("display_name") or username
    st.warning(
        f"アカウント「{display_name}（ID: {username}）」を消去すると、ログイン情報とアカウントへの旅行計画の紐付けが削除され、元に戻せません。"
    )
    st.caption(
        "共有中の旅行計画データ自体は削除されないため、参加コードを知っている他メンバーは引き続き閲覧できます。"
    )
    with st.form("delete_account_confirm_form"):
        pw = st.text_input(
            "確認のため現在のパスワードを入力してください",
            type="password",
            placeholder="現在のパスワード",
            key="delete_account_password",
        )
        c_yes, c_no = st.columns(2)
        confirm_clicked = c_yes.form_submit_button(
            "はい、アカウントを消去する",
            type="primary",
            use_container_width=True,
        )
        cancel_clicked = c_no.form_submit_button(
            "キャンセル",
            use_container_width=True,
        )
        if cancel_clicked:
            st.rerun()
        if confirm_clicked:
            if not pw:
                st.error("パスワードを入力してください。")
            else:
                try:
                    client.delete_account(pw)
                    on_deleted()
                except ApiClientError as exc:
                    st.error(str(exc))


@st.dialog("宿を登録する日程を選択")
def open_lodging_day_select_dialog(
    client: ApiClient,
    trip: dict[str, Any],
    pending: dict[str, Any],
) -> None:
    """Allow selecting one or more days (or all stay nights) when registering a lodging booking."""
    tid = trip["id"]
    nights = max(1, int(trip.get("nights") or 1))
    raw_base = pending.get("base_date") or trip.get("confirmed_start_date") or trip["start_window"]
    try:
        base_d = date.fromisoformat(str(raw_base))
    except ValueError:
        base_d = date.fromisoformat(trip["start_window"])

    st.markdown(f"**{pending['title']}**")

    def _register_days(days_to_add: list[int]) -> None:
        if not days_to_add:
            st.warning("登録する日を1つ以上選択してください。")
            return
        total_cost = int(pending.get("cost") or 0)
        try:
            for idx, day_num in enumerate(days_to_add):
                stay_date = (base_d + timedelta(days=day_num - 1)).isoformat()
                client.create_booking(
                    tid,
                    {
                        "type": "宿",
                        "title": pending["title"],
                        "cost": total_cost if idx == 0 else 0,
                        "booking_url": pending.get("booking_url") or "",
                        "memo": pending.get("memo") or "",
                        "date": stay_date,
                        "day_number": day_num,
                    },
                )
            st.session_state["plan_section"] = "bookings"
            st.session_state["booking_category"] = "lodging"
            day_lbl = (
                f"全日程（1〜{nights}日目）"
                if len(days_to_add) == nights and nights > 1
                else "・".join(f"{d}日目" for d in days_to_add)
            )
            st.toast(f"「{pending['title']}」を {day_lbl} に仮登録しました。")
            st.rerun()
        except ApiClientError as exc:
            st.error(str(exc))

    if st.button(
        f"全日程（1日目〜{nights}日目）に追加",
        key=f"lodging_add_all_{tid}",
        type="primary",
        use_container_width=True,
    ):
        _register_days(list(range(1, nights + 1)))

    st.divider()
    st.caption("または登録する日をチェックボックスで選択してください")

    selected_days: list[int] = []
    for d in range(1, nights + 1):
        day_d = base_d + timedelta(days=d - 1)
        if st.checkbox(
            f"{d}日目（{day_d.isoformat()}）",
            value=(d == 1),
            key=f"lodging_day_chk_{tid}_{d}",
        ):
            selected_days.append(d)

    if st.button(
        "選択した日程に仮登録",
        key=f"lodging_add_selected_{tid}",
        use_container_width=True,
    ):
        _register_days(selected_days)
