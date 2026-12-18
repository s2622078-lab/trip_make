"""Self-contained SVG tile/cartogram map of Japan's 47 prefectures."""

from __future__ import annotations

import html
from typing import Any

_NAMES = {
    "01": "北海道", "02": "青森", "03": "岩手", "04": "宮城", "05": "秋田",
    "06": "山形", "07": "福島", "08": "茨城", "09": "栃木", "10": "群馬",
    "11": "埼玉", "12": "千葉", "13": "東京", "14": "神奈川", "15": "新潟",
    "16": "富山", "17": "石川", "18": "福井", "19": "山梨", "20": "長野",
    "21": "岐阜", "22": "静岡", "23": "愛知", "24": "三重", "25": "滋賀",
    "26": "京都", "27": "大阪", "28": "兵庫", "29": "奈良", "30": "和歌山",
    "31": "鳥取", "32": "島根", "33": "岡山", "34": "広島", "35": "山口",
    "36": "徳島", "37": "香川", "38": "愛媛", "39": "高知", "40": "福岡",
    "41": "佐賀", "42": "長崎", "43": "熊本", "44": "大分", "45": "宮崎",
    "46": "鹿児島", "47": "沖縄",
}

# 行(y) -> [(都道府県コード, x開始, x終了(含む))]
# 形を変えたいときはここだけ編集すればOK。
_LAYOUT: dict[int, list[tuple[str, int, int]]] = {
    0:  [("01", 17, 22)],
    1:  [("01", 17, 22)],
    2:  [("01", 17, 22)],
    3:  [("01", 17, 18)],
    4:  [("02", 17, 20)],
    5:  [("05", 17, 18), ("03", 19, 20)],
    6:  [("05", 17, 18), ("03", 19, 20)],
    7:  [("06", 17, 18), ("04", 19, 20)],
    8:  [("06", 17, 18), ("04", 19, 20)],
    9:  [("15", 16, 17), ("07", 18, 20)],
    10: [("17", 14, 14), ("16", 15, 15), ("15", 16, 17), ("07", 18, 20)],
    11: [("17", 14, 14), ("16", 15, 15), ("20", 16, 16), ("10", 17, 17),
         ("09", 18, 19), ("08", 20, 20)],
    12: [("26", 12, 12), ("18", 13, 14), ("21", 15, 15), ("20", 16, 16),
         ("10", 17, 17), ("11", 18, 19), ("08", 20, 20)],
    13: [("35", 4, 4), ("32", 5, 6), ("31", 7, 8), ("28", 9, 10), ("26", 11, 12),
         ("25", 13, 13), ("21", 14, 15), ("20", 16, 16), ("19", 17, 17),
         ("13", 18, 19), ("12", 20, 20)],
    14: [("42", 0, 0), ("41", 1, 1), ("40", 2, 3), ("35", 4, 4), ("34", 5, 6),
         ("33", 7, 8), ("28", 9, 10), ("27", 11, 11), ("29", 12, 12),
         ("25", 13, 13), ("23", 14, 15), ("20", 16, 16), ("19", 17, 17),
         ("14", 18, 19), ("12", 20, 20)],
    15: [("42", 0, 0), ("41", 1, 1), ("40", 2, 2), ("44", 3, 4), ("38", 5, 6),
         ("37", 7, 8), ("28", 10, 10), ("27", 11, 11),
         ("29", 12, 12), ("24", 13, 13), ("23", 14, 14), ("22", 15, 18),
         ("12", 20, 20)],
    16: [("42", 0, 0), ("43", 1, 3), ("44", 4, 4), ("39", 5, 6), ("36", 7, 8),
         ("30", 10, 12), ("24", 13, 13)],
    17: [("43", 2, 2), ("45", 3, 4)],
    18: [("46", 2, 3), ("45", 4, 4)],
    19: [("46", 2, 3)],
    # 沖縄は離島として1行あけて配置
    21: [("47", 1, 2)],
}


def _build_shapes() -> list[tuple[str, str, list[tuple[int, int]]]]:
    cells_by_code: dict[str, list[tuple[int, int]]] = {}
    for y, runs in _LAYOUT.items():
        for code, x0, x1 in runs:
            for x in range(x0, x1 + 1):
                cells_by_code.setdefault(code, []).append((x, y))
    return [(f"JP-{c}", _NAMES[c], cells_by_code[c]) for c in sorted(cells_by_code)]


PREFECTURE_SHAPES: list[tuple[str, str, list[tuple[int, int]]]] = _build_shapes()


def _cells_to_polygon_path(cells: list[tuple[int, int]], unit: float, pad: float, gap: float) -> tuple[str, float, float]:
    """セル集合の外周をたどり、1つのSVG <path> とラベル配置用の中心座標(cx, cy)を返す。"""
    cell_set = set(cells)
    inset = gap / 2.0

    # 1) 整数グリッド上で、外周の辺を時計回り(画面座標)の有向辺として集める
    edges: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for x, y in cells:
        if (x, y - 1) not in cell_set:
            edges.setdefault((x, y), []).append((x + 1, y))
        if (x + 1, y) not in cell_set:
            edges.setdefault((x + 1, y), []).append((x + 1, y + 1))
        if (x, y + 1) not in cell_set:
            edges.setdefault((x + 1, y + 1), []).append((x, y + 1))
        if (x - 1, y) not in cell_set:
            edges.setdefault((x, y + 1), []).append((x, y))

    # 2) 辺をつないでループにする(各頂点の入次数=出次数なので必ず閉じる)
    loops: list[list[tuple[int, int]]] = []
    while edges:
        start = next(iter(edges))
        loop = [start]
        curr = start
        while True:
            outs = edges[curr]
            nxt = outs.pop()
            if not outs:
                del edges[curr]
            if nxt == start:
                break
            loop.append(nxt)
            curr = nxt
        loops.append(loop)

    # 3) 各頂点を内側にずらして県境に隙間を作り、path文字列にする
    path_parts: list[str] = []
    for loop in loops:
        n = len(loop)
        pts: list[tuple[float, float]] = []
        for i in range(n):
            prev, cur, nxt = loop[i - 1], loop[i], loop[(i + 1) % n]
            d1 = (cur[0] - prev[0], cur[1] - prev[1])
            d2 = (nxt[0] - cur[0], nxt[1] - cur[1])
            if d1 == d2:  # 直線上の頂点は不要
                continue
            # 内向き法線 = (-dy, dx)
            n1 = (-d1[1], d1[0])
            n2 = (-d2[1], d2[0])
            px = pad + cur[0] * unit + inset * (n1[0] + n2[0])
            py = pad + cur[1] * unit + inset * (n1[1] + n2[1])
            pts.append((px, py))
        if not pts:
            continue
        cmds = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
        cmds += [f"L {px:.1f} {py:.1f}" for px, py in pts[1:]]
        cmds.append("Z")
        path_parts.append(" ".join(cmds))

    # ラベル位置: 最も横幅のある行(同数なら複数行)の中央に置く
    rows: dict[int, list[int]] = {}
    for x, y in cells:
        rows.setdefault(y, []).append(x)
    max_n = max(len(v) for v in rows.values())
    best_rows = [y for y, v in rows.items() if len(v) == max_n]
    best_cells = [(x, y) for x, y in cells if y in best_rows]
    avg_x = sum(x + 0.5 for x, _ in best_cells) / len(best_cells)
    avg_y = sum(y + 0.5 for y in best_rows) / len(best_rows)
    return " ".join(path_parts), pad + avg_x * unit, pad + avg_y * unit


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

    unit = 24.0
    gap = 2.0
    pad = 16.0
    all_cells = [c for _, _, cells in PREFECTURE_SHAPES for c in cells]
    svg_w = int((max(x for x, _ in all_cells) + 1) * unit + pad * 2)
    svg_h = int((max(y for _, y in all_cells) + 1) * unit + pad * 2)

    shapes: list[str] = []
    for code, short, cells in PREFECTURE_SHAPES:
        d_path, label_x, label_y = _cells_to_polygon_path(cells, unit, pad, gap)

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
            # 未訪問：白地図スタイル
            fill = "#FFFFFF"
            stroke = "#64748B"
            text_color = "#1E293B"
            status_text = "未訪問"

        label_escaped = html.escape(short)
        tip_escaped = html.escape(f"{full_name} ({code}) - {status_text}")

        xs = {c[0] for c in cells}
        ys = {c[1] for c in cells}
        is_vertical = len(xs) == 1 and len(ys) >= 2 and len(short) >= 2
        if is_vertical:
            chars = "".join(
                f'<tspan x="{label_x:.1f}" dy="{0 if i == 0 else 11.5}">{html.escape(ch)}</tspan>'
                for i, ch in enumerate(short)
            )
            start_y = label_y - ((len(short) - 1) * 11.5) / 2 + 3.5
            text_el = (
                f'<text x="{label_x:.1f}" y="{start_y:.1f}" text-anchor="middle" '
                f'font-size="10.5" font-weight="600" fill="{text_color}">{chars}</text>'
            )
        else:
            font_size = "10" if len(short) >= 3 and len(xs) <= 2 else "11"
            text_el = (
                f'<text x="{label_x:.1f}" y="{label_y + 3.8:.1f}" text-anchor="middle" '
                f'font-size="{font_size}" font-weight="600" fill="{text_color}">{label_escaped}</text>'
            )

        shapes.append(
            f'<g class="pref-tile">'
            f'<title>{tip_escaped}</title>'
            f'<path d="{d_path}" fill="{fill}" stroke="{stroke}" stroke-width="1.3" stroke-linejoin="round" />'
            f'{text_el}'
            f'</g>'
        )

    visited_count = len(sources_by_code)

    body_pad = "0px" if borderless else ("4px" if compact else "8px")
    # 白タイルが映えるように背景を極薄いグレー(#F8FAFC)に設定
    card_bg = "transparent" if borderless else "#F8FAFC"
    card_border = "none" if borderless else "1px solid #E2E8F0"
    card_radius = "0" if borderless else "14px"
    card_pad = "0" if borderless else ("10px 12px" if compact else "14px 16px")
    legend_gap = "10px" if compact else "16px"
    legend_mb = "8px" if compact else "10px"
    legend_fs = "12px" if compact else "13px"
    svg_max_w = "480px" if compact else "640px"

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
          color: #0F172A;
          background: rgba(248, 250, 252, 0.94);
          border: 1px solid #E2E8F0;
          border-radius: 8px;
          padding: 6px 10px;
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
        .pref-tile path {{
          transition: opacity 0.15s ease;
          cursor: pointer;
        }}
        .pref-tile:hover path {{
          opacity: 0.84;
          stroke-width: 2.2;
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
          <span class="legend-item"><span class="swatch" style="background:#FFFFFF; border:1.3px solid #64748B;"></span>未訪問</span>
        </div>
        <div class="svg-wrap">
          <svg viewBox="0 0 {svg_w} {svg_h}" width="100%" style="max-width: {svg_max_w}; height: auto;">
            {''.join(shapes)}
          </svg>
        </div>
      </div>
    </body>
    </html>
    """