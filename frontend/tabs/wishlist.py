"""Tab 2: Wishlist (Pecobell-style SNS video/post clipper + spot stock by area)."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Callable
from urllib.parse import quote_plus

import streamlit as st
import streamlit.components.v1 as components

from frontend.api_client import ApiClient, ApiClientError

CATEGORIES = ["場所", "食", "体験", "宿"]
BUDGET_TIERS = ["無料", "安い", "高め"]
TIER_COLORS = {
    "無料": "#10B981",
    "安い": "#3B82F6",
    "高め": "#F59E0B",
}


_GENERIC_WISH_NAMES = {
    "気になるスポット",
    "sns保存スポット",
    "www.instagram.com",
    "instagram.com",
    "x.com",
    "twitter.com",
    "www.tiktok.com",
    "tiktok.com",
}


def _extract_address_from_memo(memo: str) -> str:
    m = re.search(r"住所[:：]\s*([^/\n]+)", memo or "")
    return m.group(1).strip() if m else ""


def _build_wishlist_google_maps_url(item: dict[str, Any]) -> str | None:
    """Build a Google Maps search URL prioritizing address over shop/spot name."""
    raw_name = (item.get("name") or "").strip()
    is_real_name = bool(raw_name) and raw_name.lower() not in _GENERIC_WISH_NAMES and "." not in raw_name
    address = (item.get("address") or "").strip() or _extract_address_from_memo(
        item.get("memo") or ""
    )

    if address:
        query = address
    elif is_real_name:
        query = raw_name
    else:
        return None
    return f"https://www.google.com/maps/search/?api=1&query={quote_plus(query)}"


def _extract_instagram_embed_url(url: str) -> str | None:
    """Return Instagram embed URL if the link is an Instagram post or reel."""
    m = re.search(r"https?://(?:www\.)?instagram\.com/(reel|p|tv)/([A-Za-z0-9_-]+)", url)
    if m:
        kind, code = m.group(1), m.group(2)
        return f"https://www.instagram.com/{kind}/{code}/embed"
    return None


def _detect_sns_badge(url: str) -> tuple[str, str]:
    """Return (label, bg_color) based on URL domain."""
    u = url.lower()
    if "instagram.com" in u:
        return ("Instagram動画/投稿", "#E1306C")
    if "x.com" in u or "twitter.com" in u:
        return ("X (Twitter)", "#0F172A")
    if "tiktok.com" in u:
        return ("TikTok動画", "#0F172A")
    if "youtube.com" in u or "youtu.be" in u:
        return ("YouTube", "#EF4444")
    if "maps.app.goo.gl" in u or "google.com/maps" in u:
        return ("Googleマップ", "#2563EB")
    return ("Webリンク", "#64748B")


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
            "計画（動線）へ →",
            key="wish_go_plan_flow_btn",
            use_container_width=True,
        ):
            on_navigate("plan", plan_section="flow")
        if br_book.button(
            "予約へ →",
            key="wish_go_plan_bookings_btn",
            use_container_width=True,
        ):
            on_navigate("plan", plan_section="bookings")

    st.subheader("ウィッシュリスト")
    st.caption("インスタのリール動画やTikTok、Googleマップの共有リンクを貼るだけで、スポット＆動画メモをまとめて保存できます。")

    # ぺこベル風：SNS動画・共有リンクのワンタップ保存ボックス
    with st.container(border=True):
        st.markdown("#### SNS動画・投稿をそのまま保存")
        share_text = st.text_area(
            "X (Twitter) / Instagram / TikTok / Googleマップの「リンクをコピー」または投稿テキストを貼り付け",
            placeholder="例: https://x.com/... または https://www.instagram.com/reel/... （投稿文から店名・住所を自動抽出・最大2,200文字）",
            height=80,
            max_chars=2200,
            key=f"wish_share_input_{trip_id}",
        )
        sc1, sc2, sc3 = st.columns([1.2, 1.2, 1.6])
        quick_cat = sc1.selectbox("ジャンル", CATEGORIES, index=1, key=f"quick_cat_{trip_id}")
        quick_area = sc2.text_input("エリア（任意）", placeholder="例: 祇園 / 新宿", key=f"quick_area_{trip_id}")
        quick_note = sc3.text_input("ひとことメモ（任意）", placeholder="例: 抹茶パフェが有名・要予約", key=f"quick_note_{trip_id}")

        if st.button(
            "投稿を読み込んで確認する",
            type="primary",
            key=f"quick_parse_wish_btn_{trip_id}",
            use_container_width=True,
        ):
            if not share_text.strip():
                st.warning("SNSのURLまたは共有テキストを貼り付けてください。")
            else:
                try:
                    parsed = client.parse_wish_url(share_text)
                    spot_name = (parsed.get("shop_name") or parsed.get("name") or "").strip() or "SNS保存スポット"
                    spot_url = (parsed.get("url") or "").strip()
                    if not spot_url and "http" in share_text:
                        m_url = re.search(r"https?://\S+", share_text)
                        if m_url:
                            spot_url = m_url.group(0)
                    spot_area = quick_area.strip() or (parsed.get("area") or "").strip()
                    spot_addr = (parsed.get("address") or "").strip()
                    memo_parts = []
                    if quick_note.strip():
                        memo_parts.append(quick_note.strip())
                    raw_clean = share_text.replace(spot_url, "").strip()
                    if raw_clean and raw_clean != spot_name:
                        memo_parts.append(f"引用: {raw_clean[:2200]}")
                    elif parsed.get("post_text"):
                        memo_parts.append(f"投稿: {parsed['post_text'][:2200]}")

                    st.session_state[f"wish_pending_save_{trip_id}"] = {
                        "name": spot_name,
                        "category": quick_cat,
                        "area": spot_area,
                        "address": spot_addr,
                        "url": spot_url,
                        "memo": " / ".join(memo_parts),
                        "post_text": parsed.get("post_text") or "",
                        "source_platform": parsed.get("source_platform") or "SNS",
                    }
                    # Reset confirmation widget keys so fresh parse values populate them
                    for k_pfx in ("pc_name_", "pc_area_", "pc_addr_", "pc_url_", "pc_memo_"):
                        st.session_state.pop(f"{k_pfx}{trip_id}", None)
                except ApiClientError as exc:
                    st.error(str(exc))

        pending = st.session_state.get(f"wish_pending_save_{trip_id}")
        if isinstance(pending, dict):
            with st.container(border=True):
                p_lbl = pending.get("source_platform") or "SNS"
                st.markdown(f"**保存前の確認・修正（{p_lbl}）**")
                if not pending.get("post_text") and p_lbl in ("Instagram", "X"):
                    st.warning(
                        f"{p_lbl} 側のアクセス制限によりURLのみから本文を取得できませんでした。"
                        "必要に応じて下で直接入力するか、投稿のキャプション文も一緒に貼り付けて再読み込みしてください。"
                    )
                elif pending.get("post_text"):
                    st.caption(f"取得した投稿内容: {pending['post_text']}")

                pc1, pc2 = st.columns([2, 1])
                c_name = pc1.text_input(
                    "スポット / 店名*",
                    value=pending.get("name") or "",
                    key=f"pc_name_{trip_id}",
                )
                c_area = pc2.text_input(
                    "エリア",
                    value=pending.get("area") or "",
                    key=f"pc_area_{trip_id}",
                )
                c_addr = st.text_input(
                    "住所（Googleマップ検索で優先）",
                    value=pending.get("address") or "",
                    placeholder="例: 東京都渋谷区神南1-2-3",
                    key=f"pc_addr_{trip_id}",
                )
                pc3, pc4 = st.columns([1.4, 1.6])
                c_url = pc3.text_input(
                    "URL",
                    value=pending.get("url") or "",
                    key=f"pc_url_{trip_id}",
                )
                c_memo = pc4.text_input(
                    "メモ",
                    value=pending.get("memo") or "",
                    key=f"pc_memo_{trip_id}",
                )

                preview_gmap = _build_wishlist_google_maps_url(
                    {"name": c_name, "address": c_addr}
                )
                if preview_gmap:
                    st.link_button("Googleマップで場所を確認", preview_gmap)

                cb_save, cb_cancel = st.columns(2)
                if cb_save.button(
                    "この内容で保存する",
                    type="primary",
                    key=f"confirm_save_wish_btn_{trip_id}",
                    use_container_width=True,
                ):
                    if not c_name.strip():
                        st.error("スポット / 店名を入力してください。")
                    else:
                        final_memo_parts = []
                        if c_addr.strip():
                            final_memo_parts.append(f"住所: {c_addr.strip()}")
                        if c_memo.strip():
                            final_memo_parts.append(c_memo.strip())
                        try:
                            client.create_wish_item(
                                trip_id,
                                {
                                    "name": c_name.strip(),
                                    "category": pending.get("category") or quick_cat,
                                    "budget_tier": "安い",
                                    "area": c_area.strip(),
                                    "estimated_cost": 0,
                                    "url": c_url.strip(),
                                    "assigned_day": None,
                                    "memo": " / ".join(final_memo_parts),
                                },
                            )
                            st.session_state.pop(f"wish_pending_save_{trip_id}", None)
                            st.success(f"「{c_name.strip()}」をウィッシュリストに保存しました！")
                            st.rerun()
                        except ApiClientError as exc:
                            st.error(str(exc))

                if cb_cancel.button(
                    "キャンセル",
                    key=f"cancel_save_wish_btn_{trip_id}",
                    use_container_width=True,
                ):
                    st.session_state.pop(f"wish_pending_save_{trip_id}", None)
                    st.rerun()

    day_options = [None] + list(range(1, total_days + 1))
    with st.expander("詳細を指定して追加する（予算感・金額・日程も設定）", expanded=False):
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
            w_url = c6.text_input("URL（インスタ・TikTok・地図など）", key=f"w_url_{trip_id}")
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
        st.info("まだウィッシュリストは空です。上の枠にインスタやTikTokのURLを貼ってストックしてみましょう！")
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
        st.markdown(f"### {area_name}（{len(area_items)}件）")
        for it in area_items:
            tier_color = TIER_COLORS.get(it["budget_tier"], "#64748B")
            assigned_label = f"{it['assigned_day']}日目" if it["assigned_day"] else "未定"
            item_url = (it.get("url") or "").strip()

            with st.container(border=True):
                col_info, col_assign, col_del = st.columns([4, 2, 0.8])
                with col_info:
                    sns_html = ""
                    if item_url:
                        s_label, s_color = _detect_sns_badge(item_url)
                        sns_html = (
                            f" <span style='background:{s_color};color:#fff;padding:2px 8px;"
                            f"border-radius:999px;font-size:11px;'>{s_label}</span>"
                        )

                    st.markdown(
                        f"**[{it['category']}] {it['name']}** "
                        f"<span style='background:{tier_color};color:#fff;padding:2px 8px;border-radius:999px;font-size:12px;'>{it['budget_tier']}</span>"
                        f"{sns_html} "
                        f"概算 **¥{it['estimated_cost']:,}** | 配置: `{assigned_label}`",
                        unsafe_allow_html=True,
                    )
                    if it["memo"]:
                        st.caption(it["memo"])
                    gmap_url = _build_wishlist_google_maps_url(it)
                    if item_url and gmap_url:
                        lb1, lb2 = st.columns(2)
                        lb1.link_button("保存した動画・リンクを開く", item_url, use_container_width=True)
                        lb2.link_button("Googleマップで検索", gmap_url, use_container_width=True)
                    elif item_url:
                        st.link_button("保存した動画・リンクを開く", item_url)
                    elif gmap_url:
                        st.link_button("Googleマップで検索", gmap_url)
                    if item_url:
                        embed_url = _extract_instagram_embed_url(item_url)
                        if embed_url:
                            with st.expander("Instagramプレビューを表示"):
                                components.iframe(embed_url, height=460, scrolling=True)

                    with st.expander("内容を編集（店名・住所・エリアなど）", expanded=False):
                        cur_addr = _extract_address_from_memo(it.get("memo") or "")
                        cur_memo_body = re.sub(
                            r"(?:^|\s*/\s*)住所[:：]\s*[^/\n]+", "", it.get("memo") or ""
                        ).strip(" /")
                        with st.form(f"edit_wish_form_{it['id']}"):
                            ec1, ec2, ec3 = st.columns([2, 1, 1])
                            e_name = ec1.text_input(
                                "スポット / 店名*",
                                value=it["name"],
                                key=f"ew_name_{it['id']}",
                            )
                            e_cat = ec2.selectbox(
                                "カテゴリ",
                                options=CATEGORIES,
                                index=CATEGORIES.index(it["category"])
                                if it["category"] in CATEGORIES
                                else 0,
                                key=f"ew_cat_{it['id']}",
                            )
                            e_tier = ec3.selectbox(
                                "予算感",
                                options=BUDGET_TIERS,
                                index=BUDGET_TIERS.index(it["budget_tier"])
                                if it["budget_tier"] in BUDGET_TIERS
                                else 1,
                                key=f"ew_tier_{it['id']}",
                            )
                            ec4, ec5, ec6 = st.columns([1.2, 1.0, 1.5])
                            e_area = ec4.text_input(
                                "エリア",
                                value=it.get("area") or "",
                                key=f"ew_area_{it['id']}",
                            )
                            e_cost = ec5.number_input(
                                "概算費用 (円)",
                                min_value=0,
                                step=100,
                                value=int(it.get("estimated_cost") or 0),
                                key=f"ew_cost_{it['id']}",
                            )
                            e_url = ec6.text_input(
                                "URL",
                                value=item_url,
                                key=f"ew_url_{it['id']}",
                            )
                            e_addr = st.text_input(
                                "住所（Googleマップ検索で優先）",
                                value=cur_addr,
                                placeholder="例: 東京都渋谷区神南1-2-3",
                                key=f"ew_addr_{it['id']}",
                            )
                            e_memo = st.text_input(
                                "メモ",
                                value=cur_memo_body,
                                key=f"ew_memo_{it['id']}",
                            )
                            if st.form_submit_button("変更を保存", type="primary"):
                                if not e_name.strip():
                                    st.error("スポット / 店名を入力してください。")
                                else:
                                    merged_memo_parts = []
                                    if e_addr.strip():
                                        merged_memo_parts.append(f"住所: {e_addr.strip()}")
                                    if e_memo.strip():
                                        merged_memo_parts.append(e_memo.strip())
                                    try:
                                        client.update_wish_item(
                                            it["id"],
                                            {
                                                "name": e_name.strip(),
                                                "category": e_cat,
                                                "budget_tier": e_tier,
                                                "area": e_area.strip(),
                                                "estimated_cost": int(e_cost),
                                                "url": e_url.strip(),
                                                "memo": " / ".join(merged_memo_parts),
                                            },
                                        )
                                        st.toast(f"「{e_name.strip()}」を更新しました。")
                                        st.rerun()
                                    except ApiClientError as exc:
                                        st.error(str(exc))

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