"""Pillow & NumPy collage generator with 4 curated templates."""

from __future__ import annotations

import colorsys
import math
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Callable, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

DEFAULT_NEWSPAPER_HEADLINE = "年末年始大お友達ツアー"
DEFAULT_NEWSPAPER_BODY = (
    "2026年ももう終わり。この１年間で私たちにもたらされた変化はなんだろう。お友達契約からもう何年が経過したかわからない。この歳の変わり目で契約更新しよう。"
)
DEFAULT_NEWSPAPER_CAPTION = "写真について記入"
DEFAULT_NEWSPAPER_FOOTER = "本日の旅メモ ｜ 天気：晴れ ｜ 場所：都内散策"

SANS_FONT_CANDIDATES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc",
    "/Library/Fonts/YuGothic-Medium.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]

SANS_BOLD_CANDIDATES = [
    "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
    "/System/Library/Fonts/ヒラギノ角ゴシック W7.ttc",
    "/Library/Fonts/YuGothic-Bold.otf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/ipafont-gothic/ipagp.ttf",
    "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
]

SERIF_FONT_CANDIDATES: list[tuple[str, int]] = [
    ("/System/Library/Fonts/ヒラギノ明朝 ProN.ttc", 0),
    ("/System/Library/Fonts/Supplemental/Songti.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", 0),
    ("/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc", 0),
    ("/usr/share/fonts/opentype/ipafont-mincho/ipamp.ttf", 0),
    ("/usr/share/fonts/truetype/fonts-japanese-mincho.ttf", 0),
    *((p, 0) for p in SANS_FONT_CANDIDATES),
]

SERIF_BOLD_CANDIDATES: list[tuple[str, int]] = [
    ("/System/Library/Fonts/ヒラギノ明朝 ProN.ttc", 2),
    ("/System/Library/Fonts/ヒラギノ明朝 ProN.ttc", 0),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc", 0),
    ("/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc", 0),
    ("/usr/share/fonts/truetype/noto/NotoSerifCJK-Bold.ttc", 0),
    ("/usr/share/fonts/opentype/ipafont-mincho/ipamp.ttf", 0),
    ("/usr/share/fonts/truetype/fonts-japanese-mincho.ttf", 0),
    *((p, 0) for p in SANS_BOLD_CANDIDATES),
]


def _load_font(
    size: int,
    *,
    serif: bool = False,
    bold: bool = False,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if serif:
        candidates = SERIF_BOLD_CANDIDATES if bold else SERIF_FONT_CANDIDATES
    else:
        raw = SANS_BOLD_CANDIDATES if bold else SANS_FONT_CANDIDATES
        candidates = [(p, 0) for p in raw]

    for path, font_index in candidates:
        p = Path(path)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size, index=font_index)
            except Exception:
                continue
    return ImageFont.load_default()


def _open_rgb_images(
    image_paths: Sequence[Path] | None,
    limit: int | None,
    image_bytes_list: Sequence[bytes] | None = None,
) -> list[Image.Image]:
    opened: list[Image.Image] = []
    if image_bytes_list is not None:
        items = list(image_bytes_list)[:limit] if limit is not None else list(image_bytes_list)
        for raw in items:
            if not raw:
                continue
            with Image.open(BytesIO(raw)) as img:
                fixed = ImageOps.exif_transpose(img).convert("RGB")
                opened.append(fixed.copy())
        return opened

    paths = list(image_paths or [])
    if limit is not None:
        paths = paths[:limit]
    for path in paths:
        if not path.exists():
            continue
        with Image.open(path) as img:
            fixed = ImageOps.exif_transpose(img).convert("RGB")
            opened.append(fixed.copy())
    return opened


def _wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int | None = None,
) -> list[str]:
    """Wrap Japanese and Latin text accurately by pixel width."""
    lines: list[str] = []
    for raw_para in text.splitlines():
        para = raw_para.strip()
        if not para:
            if lines and (max_lines is None or len(lines) < max_lines):
                lines.append("")
            continue
        current = ""
        for ch in para:
            candidate = current + ch
            if draw.textlength(candidate, font=font) <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = ch
                if max_lines is not None and len(lines) >= max_lines:
                    break
        if current and (max_lines is None or len(lines) < max_lines):
            lines.append(current)
        if max_lines is not None and len(lines) >= max_lines:
            break

    if max_lines is not None and len(lines) > max_lines:
        lines = lines[:max_lines]
    return lines


def _measure_wrapped_height(
    lines: list[str],
    font_size: int,
    line_spacing: int,
) -> int:
    total = 0
    for line in lines:
        if not line:
            total += max(8, font_size // 2)
        else:
            total += font_size + line_spacing
    return total


def _draw_wrapped_text(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    max_width: int,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int],
    *,
    line_spacing: int = 8,
    max_lines: int | None = None,
    align: str = "left",
) -> int:
    """Draw wrapped text and return bottom Y coordinate."""
    clean = text.strip()
    if not clean:
        return y
    lines = _wrap_text(draw, clean, font, max_width=max_width, max_lines=max_lines)
    font_size = getattr(font, "size", 22)
    cur_y = y
    for line in lines:
        if not line:
            cur_y += max(8, font_size // 2)
            continue
        w = draw.textlength(line, font=font)
        draw_x = x + (max_width - w) / 2 if align == "center" else (x + max_width - w if align == "right" else x)
        draw.text((draw_x, cur_y), line, fill=fill, font=font)
        cur_y += font_size + line_spacing
    return cur_y


def _extract_palette(images: list[Image.Image], count: int = 5) -> list[tuple[int, int, int]]:
    """Extract representative RGB colors from images using Pillow quantize()."""
    sample_size = 72
    strip = Image.new("RGB", (sample_size * len(images), sample_size))
    for idx, img in enumerate(images):
        thumb = ImageOps.fit(img, (sample_size, sample_size), method=Image.Resampling.BILINEAR)
        strip.paste(thumb, (idx * sample_size, 0))

    quantized = strip.quantize(colors=24, method=Image.Quantize.MEDIANCUT)
    raw_palette = quantized.getpalette() or []
    color_counts = quantized.getcolors(maxcolors=256) or []
    color_counts.sort(key=lambda item: item[0], reverse=True)

    candidates: list[tuple[int, int, int]] = []
    for _freq, pal_idx in color_counts:
        base = pal_idx * 3
        if base + 2 < len(raw_palette):
            rgb = (raw_palette[base], raw_palette[base + 1], raw_palette[base + 2])
            candidates.append(rgb)

    if not candidates:
        candidates = [(64, 96, 128), (180, 140, 100), (100, 140, 120), (200, 180, 160), (45, 55, 72)]

    def _dist_sq(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2

    def _is_extreme_neutral(rgb: tuple[int, int, int]) -> bool:
        lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]
        sat = max(rgb) - min(rgb)
        return (lum > 242 or lum < 14) and sat < 18

    picked: list[tuple[int, int, int]] = []
    for min_dist_sq in (3200, 1400, 400, 0):
        for rgb in candidates:
            if min_dist_sq >= 1400 and _is_extreme_neutral(rgb):
                continue
            if all(_dist_sq(rgb, existing) >= min_dist_sq for existing in picked):
                picked.append(rgb)
                if len(picked) >= count:
                    return picked

    # If the source images have very few distinct colors (e.g. solid synthetic test image),
    # pad gracefully with subtle tonal shifts of the primary color so count is always satisfied.
    base = picked[0] if picked else candidates[0]
    shifts = [0.82, 1.18, 0.65, 1.32]
    idx = 0
    while len(picked) < count:
        factor = shifts[idx % len(shifts)]
        shifted = (
            max(0, min(255, int(base[0] * factor + (18 if factor > 1 else 0)))),
            max(0, min(255, int(base[1] * factor + (18 if factor > 1 else 0)))),
            max(0, min(255, int(base[2] * factor + (18 if factor > 1 else 0)))),
        )
        picked.append(shifted)
        idx += 1

    return picked[:count]


def _pick_photo_frame_color(
    img: Image.Image, bg_rgb: tuple[int, int, int]
) -> tuple[int, int, int]:
    """Extract a representative color from a single photo and ensure contrast against bg_rgb."""
    candidates = _extract_palette([img], count=2)
    base = candidates[0]

    def _dist_sq(a: tuple[int, int, int], b: tuple[int, int, int]) -> int:
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2

    if (
        len(candidates) > 1
        and _dist_sq(base, bg_rgb) < 2200
        and _dist_sq(candidates[1], bg_rgb) > _dist_sq(base, bg_rgb) * 1.6
    ):
        base = candidates[1]

    r, g, b = (c / 255.0 for c in base)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if s > 0.05:
        s = min(0.85, s * 1.08 + 0.04)

    bg_lum = (0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2]) / 255.0
    if _dist_sq(base, bg_rgb) < 2800:
        l = min(0.92, l + 0.20) if bg_lum < 0.55 else max(0.14, l - 0.20)

    nr, ng, nb = colorsys.hls_to_rgb(h, l, s)
    return (int(round(nr * 255)), int(round(ng * 255)), int(round(nb * 255)))


def _apply_block_drop_shadow(
    canvas: Image.Image,
    x: int,
    y: int,
    w: int,
    h: int,
    *,
    shadow_alpha: int = 72,
) -> None:
    """Cast a crisp rectangular Gaussian drop shadow behind a unified collage block."""
    pad = 36
    shadow = Image.new("RGBA", (w + pad * 2, h + pad * 2), (0, 0, 0, 0))
    shadow_draw = ImageDraw.Draw(shadow)
    shadow_draw.rectangle(
        [pad, pad + 10, pad + w - 1, pad + h + 9],
        fill=(0, 0, 0, shadow_alpha),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=14))
    canvas_rgba = canvas.convert("RGBA")
    canvas_rgba.alpha_composite(shadow, dest=(x - pad, y - pad))
    canvas.paste(canvas_rgba.convert("RGB"))


def _partition_mosaic(
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    count: int,
    depth: int = 0,
) -> list[tuple[int, int, int, int]]:
    """Recursively partition (x0, y0, x1, y1) into `count` asymmetric gapless boxes."""
    if count <= 1:
        return [(x0, y0, x1, y1)]

    w = x1 - x0
    h = y1 - y0

    if w > int(h * 1.18):
        split_horizontal = True
    elif h > int(w * 1.22):
        split_horizontal = False
    else:
        split_horizontal = depth % 2 == 1

    if count == 2:
        k1, k2 = 1, 1
        ratio = 0.62 if depth % 2 == 0 else 0.38
    elif count == 3:
        k1, k2 = 1, 2
        ratio = 0.56 if depth % 2 == 0 else 0.42
    elif count == 4:
        k1, k2 = (2, 2) if depth == 0 else (1, 3)
        ratio = 0.55 if k1 == 2 else 0.44
    elif count == 5:
        k1, k2 = 2, 3
        ratio = 0.46 if split_horizontal else 0.54
    elif count == 6:
        k1, k2 = 2, 4
        ratio = 0.44
    else:
        weights = (0.37, 0.62, 0.41, 0.59)
        target_w = weights[depth % len(weights)]
        k1 = max(1, min(count - 1, round(count * target_w)))
        k2 = count - k1
        nudge = 0.04 if depth % 2 == 0 else -0.04
        ratio = max(0.32, min(0.68, k1 / count + nudge))

    # Stagger child depths (+1 vs +2) so adjacent branches never mirror identical seams
    if split_horizontal:
        min_side = min(40, max(12, w // 4))
        cut_x = x0 + int(round(w * ratio))
        cut_x = max(x0 + min_side, min(x1 - min_side, cut_x))
        return _partition_mosaic(x0, y0, cut_x, y1, k1, depth + 1) + _partition_mosaic(
            cut_x, y0, x1, y1, k2, depth + 2
        )

    min_side = min(40, max(12, h // 4))
    cut_y = y0 + int(round(h * ratio))
    cut_y = max(y0 + min_side, min(y1 - min_side, cut_y))
    return _partition_mosaic(x0, y0, x1, cut_y, k1, depth + 1) + _partition_mosaic(
        x0, cut_y, x1, y1, k2, depth + 2
    )


def _compute_row_rects(
    n: int,
    area_x: int,
    area_y: int,
    area_w: int,
    area_h: int,
    gap: int,
) -> list[tuple[int, int, int, int]]:
    """Arrange 1..N photos cleanly across rows with full-width final row."""
    if n == 1:
        row_counts = [1]
    elif n == 2:
        row_counts = [1, 1]
    elif n == 3:
        row_counts = [1, 2]
    elif n == 4:
        row_counts = [2, 2]
    elif n <= 6:
        row_counts = [2, n - 2]
    elif n <= 9:
        row_counts = [3, 3, n - 6]
    else:
        cols = 3
        row_counts = []
        rem = n
        while rem > 0:
            take = min(cols, rem)
            row_counts.append(take)
            rem -= take

    rows = len(row_counts)
    total_row_gap = gap * (rows - 1)
    # Give a single hero row slightly more vertical weight when paired with 2-col rows
    if n == 3:
        h0 = int((area_h - total_row_gap) * 0.56)
        h1 = (area_h - total_row_gap) - h0
        row_heights = [h0, h1]
    else:
        base_h = (area_h - total_row_gap) // rows
        row_heights = [base_h] * (rows - 1) + [
            (area_h - total_row_gap) - base_h * (rows - 1)
        ]

    rects: list[tuple[int, int, int, int]] = []
    cur_y = area_y
    for r_idx, cnt in enumerate(row_counts):
        rh = row_heights[r_idx]
        avail_w = area_w - gap * (cnt - 1)
        base_w = avail_w // cnt
        cur_x = area_x
        for c_idx in range(cnt):
            cw = base_w if c_idx < cnt - 1 else (area_x + area_w - cur_x)
            rects.append((cur_x, cur_y, cw, rh))
            cur_x += cw + gap
        cur_y += rh + gap
    return rects


# ---------------------------------------------------------------------------
# 1. 王道ポスター型（カラーパレット・ポスター） 1200 x 1600
# ---------------------------------------------------------------------------


def _render_poster(images: list[Image.Image], *, date_text: str) -> Image.Image:
    width, height = 1200, 1600
    bg_color = (248, 246, 240)  # #F8F6F0
    ink_color = (56, 52, 48)
    canvas = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(canvas)

    margin_x = 92
    top_margin = 96
    gap = 14
    bottom_band_h = 210
    grid_w = width - margin_x * 2
    grid_h = height - top_margin - bottom_band_h

    rects = _compute_row_rects(
        len(images), margin_x, top_margin, grid_w, grid_h, gap
    )
    for img, (rx, ry, rw, rh) in zip(images, rects):
        fitted = ImageOps.fit(img, (rw, rh), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, (rx, ry))

    # Extracted 5-color horizontal palette lines (no hex codes or English labels)
    palette = _extract_palette(images, count=5)
    bar_y = top_margin + grid_h + 52
    bar_h = 16
    seg_gap = 6
    total_bar_w = grid_w
    seg_w = (total_bar_w - seg_gap * (len(palette) - 1)) // len(palette)
    cur_x = margin_x
    for idx, rgb in enumerate(palette):
        w_this = seg_w if idx < len(palette) - 1 else (margin_x + total_bar_w - cur_x)
        draw.rectangle([cur_x, bar_y, cur_x + w_this, bar_y + bar_h], fill=rgb)
        cur_x += w_this + seg_gap

    clean_date = date_text.strip()
    if clean_date:
        date_font = _load_font(26, serif=True, bold=False)
        _draw_wrapped_text(
            draw,
            margin_x,
            bar_y + bar_h + 36,
            grid_w,
            clean_date,
            date_font,
            ink_color,
            max_lines=1,
            align="center",
        )

    return canvas


# ---------------------------------------------------------------------------
# 2. グラデーション・アート型（カラーオーラ・グラデーション） 1200 x 1600
# ---------------------------------------------------------------------------


def _build_aura_gradient(
    width: int, height: int, colors: list[tuple[int, int, int]]
) -> Image.Image:
    """Create a smooth, band-free multi-color aura gradient using NumPy."""
    c = list(colors)
    while len(c) < 4:
        c.append(c[-1])

    y_lin = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
    x_lin = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]

    # Smooth diagonal base between c[0] and c[1]
    diag = np.clip(0.55 * x_lin + 0.45 * y_lin, 0.0, 1.0)
    # Smooth S-curve
    diag_s = diag * diag * (3.0 - 2.0 * diag)

    c0 = np.array(c[0], dtype=np.float32).reshape(1, 1, 3)
    c1 = np.array(c[1], dtype=np.float32).reshape(1, 1, 3)
    c2 = np.array(c[2], dtype=np.float32).reshape(1, 1, 3)
    c3 = np.array(c[3], dtype=np.float32).reshape(1, 1, 3)

    base = c0 * (1.0 - diag_s[..., None]) + c1 * diag_s[..., None]

    # Radial aura blooms for c[2] and c[3]
    r2 = np.exp(-(((x_lin - 0.22) ** 2) / 0.26 + ((y_lin - 0.25) ** 2) / 0.22))
    r3 = np.exp(-(((x_lin - 0.80) ** 2) / 0.28 + ((y_lin - 0.72) ** 2) / 0.24))

    w2 = (r2 * 0.52)[..., None]
    w3 = (r3 * 0.50)[..., None]
    blended = base * (1.0 - w2) + c2 * w2
    blended = blended * (1.0 - w3) + c3 * w3

    # Subtle deterministic dither to prevent 8-bit gradient banding
    rng = np.random.default_rng(42)
    dither = rng.uniform(-0.6, 0.6, size=blended.shape).astype(np.float32)
    arr = np.clip(blended + dither, 0.0, 255.0).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")


def _render_gradient(images: list[Image.Image], *, date_text: str) -> Image.Image:
    width, height = 1200, 1600
    palette = _extract_palette(images, count=4)
    grad_bg = _build_aura_gradient(width, height, palette)
    canvas = grad_bg.copy()
    draw = ImageDraw.Draw(canvas)

    # Wide outer margins keep aura gradient visible; central block packs all photos gaplessly
    margin_x = 100
    top_margin = 108
    bottom_reserve = 252
    area_w = width - margin_x * 2  # 1000px
    area_h = height - top_margin - bottom_reserve  # 1240px

    _apply_block_drop_shadow(
        canvas, margin_x, top_margin, area_w, area_h, shadow_alpha=72
    )

    boxes = _partition_mosaic(
        margin_x, top_margin, margin_x + area_w, top_margin + area_h, len(images)
    )
    for img, (x0, y0, x1, y1) in zip(images, boxes):
        tile_w = x1 - x0
        tile_h = y1 - y0
        bg_patch = np.asarray(grad_bg.crop((x0, y0, x1, y1)), dtype=np.float32)
        bg_mean = bg_patch.mean(axis=(0, 1))
        bg_rgb = (int(bg_mean[0]), int(bg_mean[1]), int(bg_mean[2]))
        frame_color = _pick_photo_frame_color(img, bg_rgb)

        border_px = min(11, max(4, min(tile_w, tile_h) // 10))
        photo_w = max(8, tile_w - border_px * 2)
        photo_h = max(8, tile_h - border_px * 2)
        fitted = ImageOps.fit(img, (photo_w, photo_h), method=Image.Resampling.LANCZOS)

        tile = Image.new("RGB", (tile_w, tile_h), frame_color)
        tile.paste(fitted, (border_px, border_px))
        canvas.paste(tile, (x0, y0))

    clean_date = date_text.strip()
    if clean_date:
        bottom_strip = np.asarray(canvas.crop((0, height - 160, width, height)), dtype=np.float32)
        mean_rgb = bottom_strip.mean(axis=(0, 1))
        lum = 0.299 * mean_rgb[0] + 0.587 * mean_rgb[1] + 0.114 * mean_rgb[2]
        text_color = (24, 24, 27) if lum > 170 else (255, 255, 255)

        date_font = _load_font(25, serif=False, bold=False)
        _draw_wrapped_text(
            draw,
            margin_x,
            height - 130,
            area_w,
            clean_date,
            date_font,
            text_color,
            max_lines=1,
            align="center",
        )

    return canvas


# ---------------------------------------------------------------------------
# 3. モダン新聞型・写真日記（クリーン紙面） 1200 x 1600
# ---------------------------------------------------------------------------


def _fit_serif_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    max_height: int,
    sizes: Sequence[int],
    *,
    bold: bool = False,
    line_spacing_fn: Sequence[int] | None = None,
    max_lines: int | None = None,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, int, int]:
    """Select the largest Mincho font size that fits inside max_width x max_height."""
    for idx, size in enumerate(sizes):
        font = _load_font(size, serif=True, bold=bold)
        spacing = line_spacing_fn[idx] if line_spacing_fn is not None else max(6, int(size * 0.42))
        lines = _wrap_text(draw, text, font, max_width=max_width, max_lines=None)
        if max_lines is not None and len(lines) > max_lines:
            continue
        needed_h = _measure_wrapped_height(lines, size, spacing)
        if needed_h <= max_height:
            return font, size, spacing
    last_size = sizes[-1]
    last_spacing = line_spacing_fn[-1] if line_spacing_fn is not None else max(6, int(last_size * 0.42))
    return _load_font(last_size, serif=True, bold=bold), last_size, last_spacing


def _paste_with_caption(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    img: Image.Image,
    box: tuple[int, int, int, int],
    caption: str,
    *,
    ink: tuple[int, int, int],
    cap_sizes: Sequence[int] = (18, 16, 15),
    max_cap_lines: int = 4,
) -> None:
    """Paste photo cropped to fit while reserving exact multi-line Mincho caption height."""
    x, y, w, h = box
    clean_cap = caption.strip()
    if not clean_cap:
        fitted = ImageOps.fit(img, (w, h), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, (x, y))
        return

    max_cap_h = max(36, int(h * 0.34))
    cap_font, cap_size, cap_spacing = _fit_serif_font(
        draw,
        clean_cap,
        w,
        max_cap_h,
        cap_sizes,
        bold=False,
        line_spacing_fn=[max(4, int(s * 0.35)) for s in cap_sizes],
        max_lines=max_cap_lines,
    )
    lines = _wrap_text(draw, clean_cap, cap_font, max_width=w, max_lines=max_cap_lines)
    cap_block_h = _measure_wrapped_height(lines, cap_size, cap_spacing) + 12
    photo_h = max(90, h - cap_block_h)
    fitted = ImageOps.fit(img, (w, photo_h), method=Image.Resampling.LANCZOS)
    canvas.paste(fitted, (x, y))

    _draw_wrapped_text(
        draw,
        x,
        y + photo_h + 10,
        w,
        clean_cap,
        cap_font,
        ink,
        line_spacing=cap_spacing,
        max_lines=max_cap_lines,
        align="left",
    )


def _draw_sub_photos_row(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    subs: Sequence[Image.Image],
    start_photo_idx: int,
    cap_fn: Callable[[int], str],
    *,
    margin_x: int,
    inner_w: int,
    sub_y: int,
    sub_h: int,
    gap: int,
    rule_gray: tuple[int, int, int],
    ink: tuple[int, int, int],
) -> None:
    """Render 1..3 lower editorial photos with varied widths, ratios, and vertical dividers."""
    if len(subs) == 1:
        _paste_with_caption(
            canvas,
            draw,
            subs[0],
            (margin_x, sub_y, int(inner_w * 0.64), sub_h),
            cap_fn(start_photo_idx),
            ink=ink,
        )
        return

    if len(subs) == 2:
        w0 = int((inner_w - gap) * 0.57)
        w1 = inner_w - w0 - gap
        div_x = margin_x + w0 + gap // 2
        draw.line([(div_x, sub_y), (div_x, sub_y + sub_h)], fill=rule_gray, width=1)
        _paste_with_caption(
            canvas,
            draw,
            subs[0],
            (margin_x, sub_y, w0, sub_h),
            cap_fn(start_photo_idx),
            ink=ink,
        )
        _paste_with_caption(
            canvas,
            draw,
            subs[1],
            (margin_x + w0 + gap, sub_y, w1, int(sub_h * 0.90)),
            cap_fn(start_photo_idx + 1),
            ink=ink,
        )
        return

    # 3 sub-photos: 44% / 28% / 28% with vertical dividers and varied vertical balance
    w0 = int((inner_w - gap * 2) * 0.44)
    rem_w = inner_w - w0 - gap * 2
    w1 = rem_w // 2
    w2 = rem_w - w1
    div1_x = margin_x + w0 + gap // 2
    div2_x = margin_x + w0 + gap + w1 + gap // 2
    draw.line([(div1_x, sub_y), (div1_x, sub_y + sub_h)], fill=rule_gray, width=1)
    draw.line([(div2_x, sub_y), (div2_x, sub_y + sub_h)], fill=rule_gray, width=1)
    _paste_with_caption(
        canvas,
        draw,
        subs[0],
        (margin_x, sub_y, w0, sub_h),
        cap_fn(start_photo_idx),
        ink=ink,
    )
    _paste_with_caption(
        canvas,
        draw,
        subs[1],
        (margin_x + w0 + gap, sub_y, w1, int(sub_h * 0.88)),
        cap_fn(start_photo_idx + 1),
        ink=ink,
    )
    _paste_with_caption(
        canvas,
        draw,
        subs[2],
        (margin_x + w0 + gap * 2 + w1, sub_y, w2, sub_h),
        cap_fn(start_photo_idx + 2),
        ink=ink,
    )


def _render_newspaper(
    images: list[Image.Image],
    *,
    date_text: str,
    headline: str,
    article_body: str,
    photo_captions: Sequence[str],
    footer_memo: str,
) -> Image.Image:
    width, height = 1200, 1600
    bg_color = (255, 255, 255)
    black = (17, 17, 17)
    muted = (78, 84, 94)
    rule_gray = (196, 203, 212)

    canvas = Image.new("RGB", (width, height), bg_color)
    draw = ImageDraw.Draw(canvas)

    margin_x = 68
    inner_w = width - margin_x * 2
    cur_y = 54

    # Thorough fallback defaults so blank inputs never leave empty newspaper gaps
    clean_date = date_text.strip() or date.today().strftime("%Y.%m.%d")
    clean_headline = headline.strip() or DEFAULT_NEWSPAPER_HEADLINE
    clean_body = article_body.strip() or DEFAULT_NEWSPAPER_BODY
    clean_footer = footer_memo.strip() or DEFAULT_NEWSPAPER_FOOTER
    raw_captions = [c.strip() for c in photo_captions]

    def _cap(i: int) -> str:
        if i < len(raw_captions) and raw_captions[i]:
            return raw_captions[i]
        return DEFAULT_NEWSPAPER_CAPTION

    # Top masthead thin rule
    draw.line([(margin_x, cur_y), (width - margin_x, cur_y)], fill=black, width=2)
    cur_y += 14

    date_font = _load_font(20, serif=True, bold=False)
    cur_y = _draw_wrapped_text(
        draw,
        margin_x,
        cur_y,
        inner_w,
        clean_date,
        date_font,
        muted,
        line_spacing=4,
        max_lines=1,
        align="right",
    )
    cur_y += 4

    head_font, _hsize, head_spacing = _fit_serif_font(
        draw,
        clean_headline,
        inner_w,
        140,
        (56, 48, 40, 34),
        bold=True,
        line_spacing_fn=(10, 8, 8, 6),
        max_lines=2,
    )
    cur_y = _draw_wrapped_text(
        draw,
        margin_x,
        cur_y,
        inner_w,
        clean_headline,
        head_font,
        black,
        line_spacing=head_spacing,
        max_lines=2,
        align="left",
    )
    cur_y += 12

    draw.line([(margin_x, cur_y), (width - margin_x, cur_y)], fill=black, width=1)
    cur_y += 22

    # Reserve exact footer band height in Mincho
    footer_font = _load_font(19, serif=True, bold=False)
    f_lines = _wrap_text(draw, clean_footer, footer_font, max_width=inner_w, max_lines=2)
    footer_h = 26 + _measure_wrapped_height(f_lines, 19, 6) + 10
    bottom_limit = height - 52 - footer_h
    avail_h = max(420, bottom_limit - cur_y)

    gap = 26
    col_gutter = 28
    n = len(images)

    if n == 1:
        hero_h = int(avail_h * 0.72)
        _paste_with_caption(
            canvas,
            draw,
            images[0],
            (margin_x, cur_y, inner_w, hero_h),
            _cap(0),
            ink=muted,
            cap_sizes=(19, 17, 15),
        )
        text_y = cur_y + hero_h + 20
        draw.line([(margin_x, text_y), (width - margin_x, text_y)], fill=rule_gray, width=1)
        text_y += 18
        text_h = max(80, bottom_limit - text_y)
        body_font, b_size, b_spacing = _fit_serif_font(
            draw,
            clean_body,
            inner_w,
            text_h,
            (23, 21, 19, 17),
            bold=False,
        )
        _draw_wrapped_text(
            draw,
            margin_x,
            text_y,
            inner_w,
            clean_body,
            body_font,
            black,
            line_spacing=b_spacing,
            max_lines=max(2, text_h // (b_size + b_spacing)),
        )
    elif n == 2:
        top_h = int(avail_h * 0.56)
        _paste_with_caption(
            canvas,
            draw,
            images[0],
            (margin_x, cur_y, inner_w, top_h),
            _cap(0),
            ink=muted,
            cap_sizes=(19, 17, 15),
        )
        row2_y = cur_y + top_h + 20
        draw.line([(margin_x, row2_y), (width - margin_x, row2_y)], fill=rule_gray, width=1)
        row2_y += 20
        row2_h = max(180, bottom_limit - row2_y)
        left_w = int((inner_w - col_gutter) * 0.54)
        right_x = margin_x + left_w + col_gutter
        right_w = inner_w - left_w - col_gutter
        div_x = margin_x + left_w + col_gutter // 2
        draw.line([(div_x, row2_y), (div_x, bottom_limit - 4)], fill=rule_gray, width=1)
        _paste_with_caption(
            canvas,
            draw,
            images[1],
            (margin_x, row2_y, left_w, row2_h),
            _cap(1),
            ink=muted,
        )
        body_font, b_size, b_spacing = _fit_serif_font(
            draw,
            clean_body,
            right_w,
            row2_h - 8,
            (22, 20, 18, 16),
            bold=False,
        )
        _draw_wrapped_text(
            draw,
            right_x,
            row2_y + 4,
            right_w,
            clean_body,
            body_font,
            black,
            line_spacing=b_spacing,
            max_lines=max(2, row2_h // (b_size + b_spacing)),
        )
    elif n in (3, 4):
        top_h = int(avail_h * 0.54)
        hero_w = int((inner_w - col_gutter) * 0.63)
        art_x = margin_x + hero_w + col_gutter
        art_w = inner_w - hero_w - col_gutter
        div_x = margin_x + hero_w + col_gutter // 2
        _paste_with_caption(
            canvas,
            draw,
            images[0],
            (margin_x, cur_y, hero_w, top_h),
            _cap(0),
            ink=muted,
        )
        draw.line([(div_x, cur_y), (div_x, cur_y + top_h)], fill=rule_gray, width=1)
        body_font, b_size, b_spacing = _fit_serif_font(
            draw,
            clean_body,
            art_w,
            top_h - 8,
            (21, 19, 17, 15),
            bold=False,
        )
        _draw_wrapped_text(
            draw,
            art_x,
            cur_y + 4,
            art_w,
            clean_body,
            body_font,
            black,
            line_spacing=b_spacing,
            max_lines=max(3, top_h // (b_size + b_spacing)),
        )

        sub_y = cur_y + top_h + 20
        draw.line([(margin_x, sub_y), (width - margin_x, sub_y)], fill=rule_gray, width=1)
        sub_y += 20
        sub_h = max(180, bottom_limit - sub_y)
        _draw_sub_photos_row(
            canvas,
            draw,
            images[1:n],
            1,
            _cap,
            margin_x=margin_x,
            inner_w=inner_w,
            sub_y=sub_y,
            sub_h=sub_h,
            gap=gap,
            rule_gray=rule_gray,
            ink=muted,
        )
    else:
        # 5+ photos: Hero 1 left + article body & photo 2 stacked right; photos 3..5 in 3 asymmetric columns below
        top_h = int(avail_h * 0.56)
        hero_w = int((inner_w - col_gutter) * 0.62)
        right_x = margin_x + hero_w + col_gutter
        right_w = inner_w - hero_w - col_gutter
        div_x = margin_x + hero_w + col_gutter // 2
        _paste_with_caption(
            canvas,
            draw,
            images[0],
            (margin_x, cur_y, hero_w, top_h),
            _cap(0),
            ink=muted,
        )
        draw.line([(div_x, cur_y), (div_x, cur_y + top_h)], fill=rule_gray, width=1)

        art_h = int(top_h * 0.38)
        body_font, b_size, b_spacing = _fit_serif_font(
            draw,
            clean_body,
            right_w,
            art_h - 8,
            (20, 18, 16, 15),
            bold=False,
        )
        _draw_wrapped_text(
            draw,
            right_x,
            cur_y + 2,
            right_w,
            clean_body,
            body_font,
            black,
            line_spacing=b_spacing,
            max_lines=max(2, art_h // (b_size + b_spacing)),
        )
        mid_rule_y = cur_y + art_h + 10
        draw.line([(right_x, mid_rule_y), (right_x + right_w, mid_rule_y)], fill=rule_gray, width=1)
        photo2_y = mid_rule_y + 14
        photo2_h = max(140, (cur_y + top_h) - photo2_y)
        _paste_with_caption(
            canvas,
            draw,
            images[1],
            (right_x, photo2_y, right_w, photo2_h),
            _cap(1),
            ink=muted,
        )

        sub_y = cur_y + top_h + 20
        draw.line([(margin_x, sub_y), (width - margin_x, sub_y)], fill=rule_gray, width=1)
        sub_y += 20
        sub_h = max(180, bottom_limit - sub_y)
        _draw_sub_photos_row(
            canvas,
            draw,
            images[2:5],
            2,
            _cap,
            margin_x=margin_x,
            inner_w=inner_w,
            sub_y=sub_y,
            sub_h=sub_h,
            gap=gap,
            rule_gray=rule_gray,
            ink=muted,
        )

    fy = height - 52 - footer_h + 10
    draw.line([(margin_x, fy), (width - margin_x, fy)], fill=black, width=1)
    _draw_wrapped_text(
        draw,
        margin_x,
        fy + 14,
        inner_w,
        clean_footer,
        footer_font,
        muted,
        line_spacing=6,
        max_lines=2,
        align="left",
    )

    return canvas


# ---------------------------------------------------------------------------
# 4. 黒枠シンプルグリッド（枚数自由・自動レイアウト） 幅 1200px・高さ動的
# ---------------------------------------------------------------------------

BORDER_PX_MAP = {
    "thin": 8,
    "medium": 18,
    "thick": 32,
}


def _render_black_grid(
    images: list[Image.Image], *, border_size: str = "medium"
) -> Image.Image:
    width = 1200
    gap = BORDER_PX_MAP.get(border_size, 18)
    bg_color = (0, 0, 0)

    n = len(images)
    if n == 1:
        # Single photo: preserve natural aspect ratio cleanly (clamped within 4:5 .. 16:9)
        img = images[0]
        inner_w = width - gap * 2
        aspect = img.height / max(1, img.width)
        aspect = max(0.5625, min(1.35, aspect))
        inner_h = int(round(inner_w * aspect))
        height = inner_h + gap * 2
        canvas = Image.new("RGB", (width, height), bg_color)
        fitted = ImageOps.fit(img, (inner_w, inner_h), method=Image.Resampling.LANCZOS)
        canvas.paste(fitted, (gap, gap))
        return canvas

    cols = math.ceil(math.sqrt(n))
    rows = math.ceil(n / cols)
    total_inner_w = width - gap * 2

    # Base cell height matches a standard col width (~square) so grid feels crisp & balanced
    std_cell_w = (total_inner_w - gap * (cols - 1)) // cols
    row_h = max(120, std_cell_w)
    height = gap + rows * row_h + rows * gap

    canvas = Image.new("RGB", (width, height), bg_color)

    idx = 0
    for r in range(rows):
        count_in_row = min(cols, n - idx)
        avail_w = total_inner_w - gap * (count_in_row - 1)
        base_w = avail_w // count_in_row
        cur_x = gap
        y = gap + r * (row_h + gap)
        for c in range(count_in_row):
            # Distribute remainder pixels to the rightmost cell so edges align flush
            cw = base_w if c < count_in_row - 1 else (gap + total_inner_w - cur_x)
            fitted = ImageOps.fit(images[idx], (cw, row_h), method=Image.Resampling.LANCZOS)
            canvas.paste(fitted, (cur_x, y))
            cur_x += cw + gap
            idx += 1

    return canvas


# ---------------------------------------------------------------------------
# Public Entry Point
# ---------------------------------------------------------------------------


def generate_collage(
    image_paths: Sequence[Path] | None = None,
    template: str = "poster",
    title: str = "",
    subtitle: str = "",
    theme: str = "",
    image_bytes_list: Sequence[bytes] | None = None,
    *,
    date_text: str = "",
    headline: str = "",
    article_body: str = "",
    photo_captions: Sequence[str] = (),
    footer_memo: str = "",
    border_size: str = "medium",
) -> bytes:
    """Generate a PNG collage from image paths or raw bytes and return PNG bytes."""
    del title, subtitle, theme  # Kept in signature only for backwards call compatibility
    limits: dict[str, int | None] = {
        "poster": 9,
        "gradient": None,
        "newspaper": 5,
        "black_grid": None,
    }
    limit = limits.get(template, 9)
    images = _open_rgb_images(
        image_paths, limit=limit, image_bytes_list=image_bytes_list
    )
    if not images:
        raise ValueError("コラージュに使える画像がありません。")

    if template == "gradient":
        result = _render_gradient(images, date_text=date_text)
    elif template == "newspaper":
        result = _render_newspaper(
            images,
            date_text=date_text,
            headline=headline,
            article_body=article_body,
            photo_captions=photo_captions,
            footer_memo=footer_memo,
        )
    elif template == "black_grid":
        result = _render_black_grid(images, border_size=border_size)
    else:
        result = _render_poster(images, date_text=date_text)

    buf = BytesIO()
    result.save(buf, format="PNG")
    return buf.getvalue()
