"""Unit tests for X / Instagram post fetching and Japanese NER (shop name & address)."""

from __future__ import annotations

import httpx

from backend.services.booking_parser import parse_wish_share_text
from backend.services.sns_ner import extract_place_entities


def test_extract_place_entities_from_pasted_caption() -> None:
    caption = (
        "【保存版】京都の穴場カフェ！\n"
        "📍京都市中京区三条通寺町東入石橋町14-2\n"
        "店名：スマート珈琲店\n"
        "ホットケーキが絶品でした #京都グルメ"
    )
    res = extract_place_entities(caption)
    assert res["shop_name"] == "スマート珈琲店"
    assert "中京区三条通寺町" in res["address"]
    assert res["area"] == "京都府"


def test_parse_wish_share_text_fetches_x_post_and_extracts_entities() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "publish.twitter.com/oembed" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "html": (
                        '<blockquote class="twitter-tweet">'
                        "<p>大阪・難波の「味乃家」行ってきた！<br>"
                        "住所: 大阪府大阪市中央区難波1-7-16</p>"
                        "</blockquote>"
                    )
                },
            )
        return httpx.Response(404)

    res = parse_wish_share_text(
        "https://x.com/example_user/status/1234567890",
        transport=httpx.MockTransport(handler),
    )
    assert res["source_platform"] == "X"
    assert res["shop_name"] == "味乃家"
    assert res["address"] == "大阪府大阪市中央区難波1-7-16"
    assert res["area"] == "大阪府"
    assert "味乃家" in res["post_text"]


def test_parse_wish_share_text_fetches_instagram_caption_and_extracts_entities() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "instagram.com/reel/ABC123/embed/captioned/" in str(request.url):
            return httpx.Response(
                200,
                text=(
                    '<div class="Caption">'
                    "📍 渋谷区神宮前4-12-10<br>"
                    "「表参道ベーカリーカフェ」のクロワッサン最高！"
                    "</div>"
                ),
            )
        return httpx.Response(404)

    res = parse_wish_share_text(
        "https://www.instagram.com/reel/ABC123/",
        transport=httpx.MockTransport(handler),
    )
    assert res["source_platform"] == "Instagram"
    assert res["shop_name"] == "表参道ベーカリーカフェ"
    assert "渋谷区神宮前4-12-10" in res["address"]
    assert res["area"] == "東京都"


def test_wishlist_google_maps_url_prioritizes_shop_name_over_address() -> None:
    from urllib.parse import quote_plus
    from frontend.tabs.wishlist import _build_wishlist_google_maps_url

    # Both shop name and address -> shop name wins
    u_both = _build_wishlist_google_maps_url(
        {"name": "スマート珈琲店", "memo": "住所: 京都市中京区三条通寺町東入石橋町14-2"}
    )
    assert u_both == f"https://www.google.com/maps/search/?api=1&query={quote_plus('スマート珈琲店')}"

    # Only address (generic placeholder name) -> address is used
    u_addr = _build_wishlist_google_maps_url(
        {"name": "SNS保存スポット", "memo": "住所: 大阪府大阪市中央区難波1-7-16"}
    )
    assert u_addr == f"https://www.google.com/maps/search/?api=1&query={quote_plus('大阪府大阪市中央区難波1-7-16')}"

    # Neither -> None
    assert _build_wishlist_google_maps_url({"name": "x.com", "memo": ""}) is None


def test_instagram_json_caption_and_pin_address_with_prev_line_shop() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "instagram.com/p/XYZ789/embed/captioned/" in str(request.url):
            return httpx.Response(
                200,
                text=(
                    '<script>{"edge_media_to_caption":{"edges":[{"node":{"text":'
                    '"スターバックス 渋谷店\\n📍東京都渋谷区神南1-2-3 2F\\n#渋谷カフェ"'
                    "}}]}}</script>"
                ),
            )
        return httpx.Response(404)

    res = parse_wish_share_text(
        "https://www.instagram.com/p/XYZ789/",
        transport=httpx.MockTransport(handler),
    )
    assert res["shop_name"] == "スターバックス 渋谷店"
    assert "東京都渋谷区神南1-2-3" in res["address"]
    assert res["area"] == "東京都"
