"""Tab 2: Wishlist (stock spots, tag budget tier, auto-group by area)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Callable

import streamlit as st

from frontend.api_client import ApiClient, ApiClientError

CATEGORIES = ["場所", "食", "体験", "宿"]
BUDGET_TIERS = ["無料", "安い", "高め"]
TIER_COLORS = {
    "無料": "#10B981",
    "安い": "#3B82F6",
    "高め": "#F59E0B",
}


def render_wishlist_tab(
    client: ApiClient,
    trip: dict[str, Any],
    on_navigate: Callable[..., None] | None = None,
) -> None:
    trip_id = trip["id"]
    total_days = int(trip["nights"]) + 1

    if on_navigate is not None:
        br_cap, br_flow, br_book = st.columns([2.4, 1.3, 1.3])
        br_cap.caption("計画（動線・予約）と双方向に連携しています")
        if br_flow.button(
            "🧭 計画（動線）へ →",
            key="wish_go_plan_flow_btn",
            use_container_width=True,
        ):
            on_navigate("plan", plan_section="flow")
        if br_book.button(
            "📋 予約へ →",
            key="wish_go_plan_bookings_btn",
            use_container_width=True,
        ):
            on_navigate("plan", plan_section="bookings")

    st.subheader("ウィッシュリスト（行きたい場所・食べたいもの）")
    st.caption("GoogleマップやSNSの共有テキスト・URLを貼り付けてサクッとストックし、エリア別に整理できます。")

    with st.container(border=True):
        share_text = st.text_input(
            "Googleマップ / SNS共有リンクを貼り付け（1タップ入力補助）",
            placeholder="例: 美ら海水族館 https://maps.app.goo.gl/...",
            key=f"wish_share_input_{trip_id}",
        )
        if st.button("URL・共有テキストから自動入力", key=f"parse_wish_btn_{trip_id}"):
            if not share_text.strip():
                st.warning("リンクまたはテキストを入力してください。")
            else:
                try:
                    parsed = client.parse_wish_url(share_text)
                    st.session_state[f"w_name_{trip_id}"] = parsed["name"]
                    st.session_state[f"w_url_{trip_id}"] = parsed["url"]
                    if parsed["area"]:
                        st.session_state[f"w_area_{trip_id}"] = parsed["area"]
                    st.success("スポット情報を入力欄にセットしました。")
                except ApiClientError as exc:
                    st.error(str(exc))

    day_options = [None] + list(range(1, total_days + 1))
    with st.form(f"create_wish_form_{trip_id}"):
        c1, c2, c3 = st.columns([2, 1, 1])
        w_name = c1.text_input(
            "スポット / グルメ名*",
            placeholder="例: 〇〇食堂 / 〇〇美術館",
            key=f"w_name_{trip_id}",
        )
        w_cat = c2.selectbox("カテゴリ", options=CATEGORIES, key=f"w_cat_{trip_id}")
        w_tier = c3.selectbox("予算感", options=BUDGET_TIERS, index=1, key=f"w_tier_{trip_id}")

        c4, c5, c6, c7 = st.columns([1.5, 1, 1.5, 1])
        w_area = c4.text_input(
            "エリア（自動グループ化用）",
            placeholder="例: 祇園 / 那覇 / 栄",
            key=f"w_area_{trip_id}",
        )
        w_cost = c5.number_input(
            "概算費用 (円)", min_value=0, step=100, value=0, key=f"w_cost_{trip_id}"
        )
        w_url = c6.text_input("URL", key=f"w_url_{trip_id}")
        w_day = c7.selectbox(
            "割り当て日",
            options=day_options,
            format_func=lambda d: "未定" if d is None else f"{d}日目",
            key=f"w_day_{trip_id}",
        )
        w_memo = st.text_input("メモ", key=f"w_memo_{trip_id}")

        if st.form_submit_button("ウィッシュリストに追加", type="primary"):
            if not w_name.strip():
                st.error("スポット名を入力してください。")
            else:
                try:
                    client.create_wish_item(
                        trip_id,
                        {
                            "name": w_name.strip(),
                            "category": w_cat,
                            "budget_tier": w_tier,
                            "area": w_area.strip(),
                            "estimated_cost": int(w_cost),
                            "url": w_url.strip(),
                            "assigned_day": w_day,
                            "memo": w_memo.strip(),
                        },
                    )
                    st.success("ウィッシュリストに追加しました。")
                    st.rerun()
                except ApiClientError as exc:
                    st.error(str(exc))

    try:
        items = client.list_wish_items(trip_id)
    except ApiClientError as exc:
        st.error(str(exc))
        return

    if not items:
        st.info("まだウィッシュリストは空です。気になるお店や観光スポットを追加しましょう。")
        return

    st.divider()
    f1, f2, f3 = st.columns(3)
    filter_cat = f1.multiselect("カテゴリ絞り込み", CATEGORIES, default=[])
    filter_tier = f2.multiselect("予算感絞り込み", BUDGET_TIERS, default=[])
    filter_state = f3.selectbox("状態", ["すべて", "未定のみ", "予定に配置済み"])

    filtered = []
    for it in items:
        if filter_cat and it["category"] not in filter_cat:
            continue
        if filter_tier and it["budget_tier"] not in filter_tier:
            continue
        if filter_state == "未定のみ" and it["assigned_day"] is not None:
            continue
        if filter_state == "予定に配置済み" and it["assigned_day"] is None:
            continue
        filtered.append(it)

    if not filtered:
        st.warning("条件に一致する項目がありません。")
        return

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for it in filtered:
        area_key = it["area"].strip() or "エリア未設定"
        grouped[area_key].append(it)

    for area_name in sorted(grouped.keys(), key=lambda k: (k == "エリア未設定", k)):
        area_items = grouped[area_name]
        st.markdown(f"### 📍 {area_name}（{len(area_items)}件）")
        for it in area_items:
            tier_color = TIER_COLORS.get(it["budget_tier"], "#64748B")
            assigned_label = f"{it['assigned_day']}日目" if it["assigned_day"] else "未定"

            with st.container(border=True):
                col_info, col_assign, col_del = st.columns([4, 2, 0.8])
                with col_info:
                    st.markdown(
                        f"**[{it['category']}] {it['name']}**　"
                        f"<span style='background:{tier_color};color:#fff;padding:2px 8px;border-radius:999px;font-size:12px;'>{it['budget_tier']}</span>　"
                        f"概算 **¥{it['estimated_cost']:,}**　|　配置: `{assigned_label}`",
                        unsafe_allow_html=True,
                    )
                    if it["memo"]:
                        st.caption(it["memo"])
                    if it["url"]:
                        st.markdown(f"[リンクを開く]({it['url']})")

                with col_assign:
                    cur_idx = (
                        day_options.index(it["assigned_day"])
                        if it["assigned_day"] in day_options
                        else 0
                    )
                    new_day = st.selectbox(
                        "日程へ配置",
                        options=day_options,
                        index=cur_idx,
                        format_func=lambda d: "未定" if d is None else f"{d}日目",
                        key=f"wish_assign_sel_{it['id']}",
                        label_visibility="collapsed",
                    )
                    if st.button("配置を更新", key=f"wish_assign_btn_{it['id']}", use_container_width=True):
                        try:
                            payload = (
                                {"clear_assigned_day": True}
                                if new_day is None
                                else {"assigned_day": new_day}
                            )
                            client.update_wish_item(it["id"], payload)
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

                with col_del:
                    if st.button("削除", key=f"del_wish_{it['id']}", use_container_width=True):
                        try:
                            client.delete_wish_item(it["id"])
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))
