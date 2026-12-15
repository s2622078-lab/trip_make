"""Self-contained SVG tile/cartogram map of Japan's 47 prefectures."""

from __future__ import annotations

import html
from typing import Any

# Grid layout (col, row, w, h, code, short_label) on a 15x14 grid.
# Geographic placement: Hokkaido top-right down to Okinawa bottom-left.
PREFECTURE_TILES: list[tuple[int, int, int, int, str, str]] = [
    # Hokkaido & Tohoku
    (11, 0, 3, 2, "JP-01", "北海道"),
    (11, 2, 2, 1, "JP-02", "青森"),
    (11, 3, 1, 1, "JP-05", "秋田"),
    (12, 3, 1, 1, "JP-03", "岩手"),
    (11, 4, 1, 1, "JP-06", "山形"),
    (12, 4, 1, 1, "JP-04", "宮城"),
    (11, 5, 2, 1, "JP-07", "福島"),
    # Kanto
    (10, 6, 1, 1, "JP-10", "群馬"),
    (11, 6, 1, 1, "JP-09", "栃木"),
    (12, 6, 1, 1, "JP-08", "茨城"),
    (10, 7, 1, 1, "JP-11", "埼玉"),
    (11, 7, 1, 1, "JP-13", "東京"),
    (12, 7, 1, 2, "JP-12", "千葉"),
    (10, 8, 2, 1, "JP-14", "神奈川"),
    # Chubu & Hokuriku
    (9, 4, 2, 1, "JP-15", "新潟"),
    (8, 4, 1, 1, "JP-16", "富山"),
    (7, 4, 1, 1, "JP-17", "石川"),
    (7, 5, 1, 1, "JP-18", "福井"),
    (8, 5, 1, 2, "JP-21", "岐阜"),
    (9, 5, 1, 2, "JP-20", "長野"),
    (9, 7, 1, 1, "JP-19", "山梨"),
    (9, 8, 1, 1, "JP-22", "静岡"),
    (8, 7, 1, 2, "JP-23", "愛知"),
    # Kansai
    (6, 5, 1, 2, "JP-26", "京都"),
    (7, 6, 1, 1, "JP-25", "滋賀"),
    (7, 7, 1, 2, "JP-24", "三重"),
    (5, 6, 1, 2, "JP-28", "兵庫"),
    (6, 7, 1, 1, "JP-27", "大阪"),
    (6, 8, 1, 1, "JP-29", "奈良"),
    (5, 8, 2, 1, "JP-30", "和歌山"),
    # Chugoku
    (4, 6, 1, 1, "JP-31", "鳥取"),
    (3, 6, 1, 1, "JP-32", "島根"),
    (4, 7, 1, 1, "JP-33", "岡山"),
    (3, 7, 1, 1, "JP-34", "広島"),
    (2, 6, 1, 2, "JP-35", "山口"),
    # Shikoku
    (3, 9, 1, 1, "JP-38", "愛媛"),
    (4, 9, 1, 1, "JP-37", "香川"),
    (3, 10, 1, 1, "JP-39", "高知"),
    (4, 10, 1, 1, "JP-36", "徳島"),
    # Kyushu & Okinawa
    (1, 8, 1, 1, "JP-40", "福岡"),
    (0, 8, 1, 1, "JP-41", "佐賀"),
    (0, 9, 1, 1, "JP-42", "長崎"),
    (1, 9, 1, 1, "JP-43", "熊本"),
    (2, 8, 1, 1, "JP-44", "大分"),
    (2, 9, 1, 1, "JP-45", "宮崎"),
    (1, 10, 1, 1, "JP-46", "鹿児島"),
    (0, 12, 2, 1, "JP-47", "沖縄"),
]


def render_japan_map_html(
    visited_regions: list[dict[str, Any]],
    prefectures: list[dict[str, Any]],
    compact: bool = False,
    borderless: bool = False,
) -> str:
    """Return a self-contained HTML+SVG string rendering the 47-prefecture Japan map."""
    name_by_code = {p["code"]: p["name"] for p in prefectures}
    sources_by_code: dict[str, set[str]] = {}
    for reg in visited_regions:
        sources_by_code.setdefault(reg["region_code"], set()).add(reg["source"])

    cell = 44
    gap = 4
    pad = 16
    svg_w = 14 * (cell + gap) + pad * 2
    svg_h = 13 * (cell + gap) + pad * 2

    rects: list[str] = []
    for col, row, w_cells, h_cells, code, short in PREFECTURE_TILES:
        x = pad + col * (cell + gap)
        y = pad + row * (cell + gap)
        w = w_cells * cell + (w_cells - 1) * gap
        h = h_cells * cell + (h_cells - 1) * gap

        srcs = sources_by_code.get(code, set())
        full_name = name_by_code.get(code, short)
        if "exif" in srcs:
            fill = "#10B981"
            stroke = "#047857"
            text_color = "#FFFFFF"
            status_text = "写真Exifで自動塗りつぶし"
        elif "manual" in srcs:
            fill = "#3B82F6"
            stroke = "#1D4ED8"
            text_color = "#FFFFFF"
            status_text = "手動登録で塗りつぶし"
        else:
            fill = "#E5E7EB"
            stroke = "#CBD5E1"
            text_color = "#334155"
            status_text = "未訪問"

        label_escaped = html.escape(short)
        tip_escaped = html.escape(f"{full_name} ({code}) - {status_text}")

        rects.append(
            f'<g class="pref-tile">'
            f'<title>{tip_escaped}</title>'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="7" ry="7" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5" />'
            f'<text x="{x + w / 2}" y="{y + h / 2 + 4}" text-anchor="middle" '
            f'font-size="11.5" font-weight="600" fill="{text_color}">{label_escaped}</text>'
            f'</g>'
        )

    visited_count = len(sources_by_code)

    body_pad = "0px" if borderless else ("4px" if compact else "8px")
    card_bg = "transparent" if borderless else "#FFFFFF"
    card_border = "none" if borderless else "1px solid #E2E8F0"
    card_radius = "0" if borderless else "14px"
    card_pad = "0" if borderless else ("10px 12px" if compact else "14px 16px")
    legend_gap = "10px" if compact else "16px"
    legend_mb = "8px" if compact else "10px"
    legend_fs = "12px" if compact else "13px"
    svg_max_w = "480px" if compact else "680px"

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8" />
      <style>
        body {{
          margin: 0;
          padding: {body_pad};
          font-family: -apple-system, BlinkMacSystemFont, "Hiragino Sans", "Noto Sans JP", sans-serif;
          background: transparent;
          color: #1E293B;
        }}
        .map-card {{
          background: {card_bg};
          border: {card_border};
          border-radius: {card_radius};
          padding: {card_pad};
        }}
        .legend {{
          display: flex;
          flex-wrap: wrap;
          gap: {legend_gap};
          align-items: center;
          margin-bottom: {legend_mb};
          font-size: {legend_fs};
        }}
        .legend-item {{
          display: flex;
          align-items: center;
          gap: 6px;
        }}
        .swatch {{
          width: 14px;
          height: 14px;
          border-radius: 4px;
          display: inline-block;
        }}
        .pref-tile rect {{
          transition: opacity 0.15s ease, transform 0.15s ease;
          cursor: pointer;
        }}
        .pref-tile:hover rect {{
          opacity: 0.84;
          stroke-width: 2.4;
        }}
        .svg-wrap {{
          width: 100%;
          overflow-x: auto;
          display: flex;
          justify-content: center;
        }}
      </style>
    </head>
    <body>
      <div class="map-card">
        <div class="legend">
          <strong>達成状況: {visited_count} / 47 都道府県</strong>
          <span class="legend-item"><span class="swatch" style="background:#10B981;"></span>写真Exif自動</span>
          <span class="legend-item"><span class="swatch" style="background:#3B82F6;"></span>手動登録</span>
          <span class="legend-item"><span class="swatch" style="background:#E5E7EB; border:1px solid #CBD5E1;"></span>未訪問</span>
        </div>
        <div class="svg-wrap">
          <svg viewBox="0 0 {svg_w} {svg_h}" width="100%" style="max-width: {svg_max_w}; height: auto;">
            {''.join(rects)}
          </svg>
        </div>
      </div>
    </body>
    </html>
    """
