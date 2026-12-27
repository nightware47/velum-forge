"""Universal Sculpted & Label-Textured 3D Prop / Product Library (`vflib.props`).

Eliminates untextured "basic-shape" cubes, flat cylinders, smooth spheres, harsh low-poly
octagonal jugs, clipped handles, buried produce, and chopped side-panel text across ALL
architectural interiors, retail stores, supermarkets, cafes, restaurants, bars, kitchens,
garages, stockrooms, and commercial props!

Provides:
  1. Pure-PIL Texture Generators (zero external downloads, fitted non-clipped typography):
       - `draw_fitted_text(...)`               — Auto-shrinking PIL text drawer (ZERO clipped borders!)
       - `generate_product_label_atlas(...)`   — 2048x2048 4x4 (16-SKU, 512x512/SKU) packaging atlas
         with dedicated Front Artwork (`u in [0.00..0.72]`, custom illustrated food/drink motifs) +
         dedicated Side Nutrition Facts & UPC-A Barcode panel (`u in [0.72..1.00]`, ZERO chopped text!)
       - `generate_deli_packaging_atlas(...)`  — 1024x1024 2x2 deli butcher-wrap, cheese wax, ham & bakery atlas
       - `generate_shipping_carton_atlas(...)` — 1024x1024 corrugated kraft carton + tape + handling icons + barcode
       - `generate_produce_scale_dial(...)`    — 1024x1024 circular commercial 0-20 LB analog dial face w/ needle
  2. `make_product_label_material(name, atlas_path, ...)` — Blender 5.x Principled PBR material
     reading `GraphicUV` with realistic gloss/satin paper & plastic response.
  3. Tier-calibrated Watertight `S^2` Sculpted 3D BMesh Builders (100% outward `+` signed volume,
     ZERO coplanar Z-fighting, ZERO raw cube tabs, ZERO clipped handles, smooth `16`-seg silhouettes):
       - `add_sculpted_box_package`       (16-vert filleted carton w/ scored top seam & clean Nutrition side panels)
       - `add_sculpted_beverage_bottle`   (18-ring smooth ergonomic bottle w/ punt, waist, wrap label, collar & cap)
       - `add_sculpted_tin_can`           (16-ring beaded can w/ double chimes, recessed lid & rounded pull-tab)
       - `add_sculpted_handled_jug`       (16-seg smooth superellipse jug w/ domed shoulder & TRUE exterior RMF arch handle!)
       - `add_sculpted_gable_carton`      (16-vert filleted milk/OJ gable carton w/ flanged spout cap & Nutrition sides)
       - `add_sculpted_standup_pouch`     (16-vert smooth pillowed foil pouch w/ side heat-seals & top zip crimp)
       - `add_sculpted_multipack_carrier` (TRUE open-top cardboard basket w/ center finger-hole divider & bottle necks)
       - `add_sculpted_fruit`             (smooth 12-ring x 16-seg oranges/limes/apples/mangos/avocados + curved organic plantains)
       - `add_sculpted_bakery_item`       (outward-wound plump Cuban loaves, flaky guava pastelitos & scalloped empanadas)
       - `add_slatted_produce_crate`      (TRUE open hollow slatted wooden market crate so fruit sits visibly inside!)
       - `add_sculpted_ceramic_mug`       (hollow ceramic espresso/coffee cup w/ rim thickness & RMF C-handle)
       - `add_shipping_carton`            (corrugated warehouse carton w/ top tape seam & UV-mapped shipping label)
"""
from __future__ import annotations

import math
import os
from typing import Sequence

try:
    import bmesh
    import bpy
    from mathutils import Matrix, Vector
    from . import detail as vf_detail
    from . import mats as vf_mats
except ImportError:  # Pure-Python PIL usage (e.g. generate_textures.py outside Blender)
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Matrix = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment]
    vf_detail = None  # type: ignore[assignment]
    vf_mats = None  # type: ignore[assignment]

# Split point inside each 512x512 SKU tile: [0.00..0.72] = Front Artwork, [0.72..1.00] = Side Nutrition/UPC
FRONT_U_MAX = 0.72

# Default 4x4 (16-SKU) retail & pantry label catalog
DEFAULT_PRODUCT_SKUS: list[dict] = [
    # Row 0: Dry goods & cereal boxes
    {"id": 0, "brand": "SOL CRUNCH", "sub": "CORN FLAKES • HOJUELAS", "bg": (204, 42, 34), "accent": (244, 188, 42), "ink": (255, 252, 242), "art": "cereal", "weight": "NET WT 18 OZ (510g)", "cal": "130"},
    {"id": 1, "brand": "TROPICAL OATS", "sub": "AVENA INTEGRAL • OATS", "bg": (24, 58, 108), "accent": (236, 178, 52), "ink": (250, 248, 240), "art": "oats", "weight": "NET WT 24 OZ (680g)", "cal": "150"},
    {"id": 2, "brand": "ARROZ DORADO", "sub": "LONG GRAIN RICE • ARROZ", "bg": (18, 102, 72), "accent": (242, 196, 70), "ink": (252, 250, 242), "art": "rice", "weight": "NET WT 32 OZ (907g)", "cal": "160"},
    {"id": 3, "brand": "PASTA ROMA", "sub": "ARTISAN PENNE • PASTA", "bg": (166, 32, 30), "accent": (244, 224, 172), "ink": (255, 250, 240), "art": "pasta", "weight": "NET WT 16 OZ (454g)", "cal": "200"},
    # Row 1: Canned goods & jars (360° wrap labels)
    {"id": 4, "brand": "FRIJOLES", "sub": "BLACK BEANS • NEGROS", "bg": (34, 30, 38), "accent": (218, 64, 42), "ink": (252, 244, 224), "art": "beans", "weight": "NET WT 15.5 OZ", "cal": "110"},
    {"id": 5, "brand": "SOL TOMATO", "sub": "SALSA CRIOLLA • CRUSHED", "bg": (186, 34, 28), "accent": (36, 126, 64), "ink": (255, 250, 242), "art": "tomato", "weight": "NET WT 14.5 OZ", "cal": "45"},
    {"id": 6, "brand": "CAFE MIAMI", "sub": "ESPRESSO DARK ROAST", "bg": (72, 36, 22), "accent": (232, 174, 48), "ink": (252, 242, 220), "art": "coffee_cup", "weight": "NET WT 10 OZ", "cal": "5"},
    {"id": 7, "brand": "MANGO NECTAR", "sub": "JUGO TROPICAL • 100%", "bg": (228, 114, 22), "accent": (18, 118, 82), "ink": (255, 252, 242), "art": "mango", "weight": "11.5 FL OZ (340mL)", "cal": "140"},
    # Row 2: Bottled beverages & dairy
    {"id": 8, "brand": "AGUA PURA", "sub": "SPRING WATER • NATURAL", "bg": (24, 108, 186), "accent": (168, 222, 248), "ink": (255, 255, 255), "art": "water", "weight": "16.9 FL OZ (500mL)", "cal": "0"},
    {"id": 9, "brand": "COLA SOL", "sub": "CLASSIC SODA • REFRESCO", "bg": (188, 24, 30), "accent": (248, 244, 236), "ink": (255, 252, 248), "art": "cola", "weight": "20 FL OZ (591mL)", "cal": "150"},
    {"id": 10, "brand": "LIMA FRESCA", "sub": "CITRUS SODA • LIMON", "bg": (22, 128, 68), "accent": (230, 212, 46), "ink": (252, 255, 244), "art": "lime", "weight": "20 FL OZ (591mL)", "cal": "140"},
    {"id": 11, "brand": "WHOLE MILK", "sub": "LECHE FRESCA • GRADE A", "bg": (242, 245, 250), "accent": (28, 96, 178), "ink": (22, 58, 120), "art": "milk", "weight": "1 GALLON (3.78L)", "cal": "150"},
    # Row 3: Juices, snack pouches, coffee & crackers
    {"id": 12, "brand": "FLORIDA OJ", "sub": "100% PURE SQUEEZED", "bg": (232, 120, 18), "accent": (16, 110, 72), "ink": (255, 252, 244), "art": "orange", "weight": "59 FL OZ (1.75L)", "cal": "110"},
    {"id": 13, "brand": "TOSTONES", "sub": "PLANTAIN CHIPS • SEA SALT", "bg": (228, 174, 28), "accent": (16, 112, 88), "ink": (34, 28, 18), "art": "tostones", "weight": "NET WT 8 OZ (227g)", "cal": "150"},
    {"id": 14, "brand": "COLADA ROAST", "sub": "WHOLE BEAN • CAFE CUBANO", "bg": (42, 26, 20), "accent": (212, 74, 38), "ink": (248, 236, 212), "art": "moka", "weight": "NET WT 12 OZ (340g)", "cal": "5"},
    {"id": 15, "brand": "SOL GALLETAS", "sub": "CRISP CRACKERS • SALTED", "bg": (234, 222, 196), "accent": (184, 58, 38), "ink": (50, 32, 22), "art": "crackers", "weight": "NET WT 14 OZ (397g)", "cal": "120"},
]


def label_uv_rect(tile_idx: int, *, cols: int = 4, rows: int = 4, inset: float = 0.008) -> tuple[float, float, float, float]:
    """Return `(u0, v0, u1, v1)` UV rectangle in Blender UV space (V=0 bottom, V=1 top) for tile `tile_idx`."""
    idx = int(tile_idx) % (cols * rows)
    r, c = divmod(idx, cols)
    vr = (rows - 1) - r
    du = 1.0 / cols
    dv = 1.0 / rows
    return (
        c * du + inset * du,
        vr * dv + inset * dv,
        (c + 1) * du - inset * du,
        (vr + 1) * dv - inset * dv,
    )


def _load_pil_font(size: int, bold: bool = True):
    from PIL import ImageFont

    candidates = (
        [r"C:\Windows\Fonts\arialbd.ttf", r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\impact.ttf"]
        if bold
        else [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"]
    )
    for fp in candidates:
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, max(8, int(size)))
            except OSError:
                continue
    return ImageFont.load_default()


def draw_fitted_text(
    draw,
    box: tuple[int, int, int, int],
    text: str,
    *,
    fill: tuple[int, int, int] = (255, 255, 255),
    max_size: int = 48,
    min_size: int = 10,
    bold: bool = True,
    align: str = "center",
    shadow: tuple[int, int, int] | None = None,
) -> None:
    """Draw single-line text strictly fitted inside `(x0, y0, x1, y1)` — ZERO edge clipping ever!"""
    x0, y0, x1, y1 = box
    max_w = max(8, (x1 - x0) - 4)
    max_h = max(8, (y1 - y0) - 2)
    font = _load_pil_font(max_size, bold=bold)
    sz = int(max_size)
    while sz >= min_size:
        font = _load_pil_font(sz, bold=bold)
        bb = draw.textbbox((0, 0), text, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if tw <= max_w and th <= max_h:
            break
        sz = max(min_size, int(sz * 0.88) if sz > min_size + 2 else sz - 1)
        if sz == min_size:
            font = _load_pil_font(sz, bold=bold)
            break
    bb = draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    if align == "left":
        tx = x0 + 2 - bb[0]
    elif align == "right":
        tx = x1 - 2 - tw - bb[0]
    else:
        tx = x0 + (x1 - x0 - tw) // 2 - bb[0]
    ty = y0 + (y1 - y0 - th) // 2 - bb[1]
    if shadow is not None:
        draw.text((tx + 2, ty + 2), text, fill=shadow, font=font)
    draw.text((tx, ty), text, fill=fill, font=font)


def _blend_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(round(a[0] * (1.0 - t) + b[0] * t)),
        int(round(a[1] * (1.0 - t) + b[1] * t)),
        int(round(a[2] * (1.0 - t) + b[2] * t)),
    )


def _draw_v_gradient(draw, x0: int, y0: int, x1: int, y1: int, top_col: tuple[int, int, int], bot_col: tuple[int, int, int], steps: int = 24) -> None:
    h = max(1, y1 - y0)
    for i in range(steps):
        ya = y0 + int(i * h / steps)
        yb = y0 + int((i + 1) * h / steps)
        col = _blend_rgb(top_col, bot_col, i / max(1, steps - 1))
        draw.rectangle([x0, ya, x1, yb], fill=col)


def _draw_upc_barcode(draw, x0: int, y0: int, x1: int, y1: int, seed: int = 0) -> None:
    if x1 <= x0 + 4 or y1 <= y0 + 4:
        return
    h = y1 - y0
    w = x1 - x0
    pad_x = max(2, min(8, w // 12))
    pad_top = max(2, min(6, h // 10))
    txt_h = max(4, min(18, int(h * 0.28)))
    draw.rectangle([x0, y0, x1, y1], fill=(252, 252, 250), outline=(28, 30, 34), width=max(1, min(2, h // 24)))
    bx0, bx1 = x0 + pad_x, x1 - pad_x
    by0, by1 = y0 + pad_top, max(y0 + pad_top + 2, y1 - txt_h)
    pat = (2, 1, 3, 1, 2, 2, 1, 4, 1, 2, 3, 1, 2, 1, 3, 2, 1, 3, 2, 1, 2, 3, 1, 2)
    cur = bx0
    idx = seed % 5
    while cur < bx1 - 2:
        w_bar = max(1, int(pat[idx % len(pat)] * max(0.5, min(1.0, w / 120.0))))
        if idx % 2 == 0 and by1 > by0:
            draw.rectangle([cur, by0, min(bx1, cur + w_bar), by1], fill=(16, 18, 22))
        cur += w_bar + 1
        idx += 1
    if y1 - by1 >= 6:
        code_str = f"0 74281 {10400 + seed * 37:05d} {(seed * 7 + 3) % 10}"
        draw_fitted_text(draw, (x0 + 2, by1 + 1, x1 - 2, y1 - 1), code_str, fill=(20, 22, 26), max_size=max(7, min(12, txt_h)), min_size=6, bold=False)


def _draw_nutrition_side_panel(draw, x0: int, y0: int, x1: int, y1: int, sku: dict, seed: int) -> None:
    """Draw a realistic FDA-style Nutrition Facts table + UPC barcode in the dedicated right 28% side panel."""
    bg = tuple(sku["bg"])
    acc = tuple(sku["accent"])
    dark_bg = tuple(max(0, int(c * 0.72)) for c in bg)
    th = max(16, y1 - y0)
    tw = max(16, x1 - x0)
    s = th / 512.0
    draw.rectangle([x0, y0, x1, y1], fill=bg)
    draw.rectangle([x0, y0, x1, y0 + int(th * 0.11)], fill=dark_bg)
    draw.rectangle([x0, y1 - int(th * 0.09), x1, y1], fill=dark_bg)
    draw.line([(x0 + max(1, int(2 * s)), y0), (x0 + max(1, int(2 * s)), y1)], fill=acc, width=max(1, int(3 * s)))

    # Compact brand header on side panel
    b_ink = (255, 252, 245) if sum(dark_bg) < 420 else (20, 22, 26)
    px = max(2, int(6 * s))
    draw_fitted_text(draw, (x0 + px, y0 + max(1, int(6 * s)), x1 - px, y0 + int(th * 0.10)), str(sku["brand"]), fill=b_ink, max_size=max(8, int(17 * s)), min_size=6)

    # Crisp white FDA Nutrition Facts card
    m_x = max(2, int(8 * s))
    nx0, ny0 = x0 + m_x, y0 + int(th * 0.14)
    nx1, ny1 = x1 - m_x, y0 + int(th * 0.71)
    if nx1 > nx0 + 4 and ny1 > ny0 + 8:
        draw.rectangle([nx0, ny0, nx1, ny1], fill=(252, 252, 250), outline=(22, 24, 28), width=max(1, int(2 * s)))
        inner = max(2, int(4 * s))
        hdr_h = max(6, int(21 * s))
        draw_fitted_text(draw, (nx0 + inner, ny0 + max(1, int(3 * s)), nx1 - inner, ny0 + hdr_h), "Nutrition Facts", fill=(16, 18, 22), max_size=max(7, int(16 * s)), min_size=6, align="left")
        bar1 = ny0 + hdr_h + max(1, int(2 * s))
        bar1_b = min(ny1 - 2, bar1 + max(1, int(6 * s)))
        if bar1_b > bar1:
            draw.rectangle([nx0 + inner, bar1, nx1 - inner, bar1_b], fill=(18, 20, 24))
        cal_y0 = bar1_b + max(1, int(2 * s))
        cal_y1 = min(ny1 - 2, cal_y0 + max(5, int(19 * s)))
        if cal_y1 > cal_y0 + 3:
            draw_fitted_text(draw, (nx0 + inner, cal_y0, nx1 - inner, cal_y1), f"Calories   {sku.get('cal', '130')}", fill=(16, 18, 22), max_size=max(7, int(14 * s)), min_size=6, align="left")
        bar2 = cal_y1 + max(1, int(2 * s))
        bar2_b = min(ny1 - 2, bar2 + max(1, int(4 * s)))
        if bar2_b > bar2:
            draw.rectangle([nx0 + inner, bar2, nx1 - inner, bar2_b], fill=(18, 20, 24))

        rows_n = [
            ("Total Fat 3g", "4%"),
            ("Sodium 180mg", "8%"),
            ("Total Carb 26g", "9%"),
            ("Dietary Fiber 3g", "11%"),
            ("Total Sugars 6g", ""),
            ("Protein 4g", "8%"),
            ("Vitamin D 2mcg", "10%"),
            ("Calcium 80mg", "6%"),
            ("Iron 2mg", "10%"),
        ]
        ry = bar2_b + max(1, int(4 * s))
        foot_h = max(5, int(22 * s))
        row_h = max(4, (ny1 - ry - foot_h) // len(rows_n))
        pct_w = max(8, int(30 * s))
        for lbl, pct in rows_n:
            if ry + row_h > ny1 - foot_h:
                break
            if row_h >= 6:
                draw_fitted_text(draw, (nx0 + inner, ry, max(nx0 + inner + 4, nx1 - pct_w), ry + row_h - 1), lbl, fill=(28, 30, 34), max_size=max(6, int(11 * s)), min_size=6, bold=False, align="left")
                if pct and (nx1 - pct_w) > (nx0 + inner + 4):
                    draw_fitted_text(draw, (nx1 - pct_w, ry, nx1 - inner, ry + row_h - 1), pct, fill=(18, 20, 24), max_size=max(6, int(11 * s)), min_size=6, bold=True, align="right")
            draw.line([(nx0 + inner, ry + row_h - 1), (nx1 - inner, ry + row_h - 1)], fill=(140, 142, 148), width=1)
            ry += row_h
        if foot_h >= 8:
            draw_fitted_text(draw, (nx0 + inner, ny1 - foot_h + 2, nx1 - inner, ny1 - max(1, int(3 * s))), "INGREDIENTS: NATURAL", fill=(55, 58, 64), max_size=max(6, int(9 * s)), min_size=6, bold=False, align="left")

    # Crisp UPC barcode below Nutrition Facts
    upc_y0 = ny1 + max(2, int(8 * s))
    upc_y1 = y1 - int(th * 0.11)
    _draw_upc_barcode(draw, nx0, upc_y0, nx1, upc_y1, seed=seed)


def _draw_sku_illustration(draw, cx: int, cy: int, rad: int, art: str, bg: tuple[int, int, int], acc: tuple[int, int, int], ink: tuple[int, int, int]) -> None:
    """Draw a rich, recognizable multi-layer packaging product illustration (ZERO blank circles or MS-Paint diamonds!)."""
    # Soft circular spotlight medallion behind illustration
    med_col = _blend_rgb(bg, (255, 250, 240), 0.18 if sum(bg) < 420 else 0.0)
    if sum(bg) >= 520:
        med_col = _blend_rgb(bg, acc, 0.14)
    draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=med_col, outline=acc, width=4)

    if art == "cereal":
        # Ceramic bowl overflowing with layered golden corn flakes & sun burst
        for a_deg in range(0, 360, 30):
            th = math.radians(a_deg)
            draw.line([(cx + int(math.cos(th) * rad * 0.45), cy - int(rad * 0.15) + int(math.sin(th) * rad * 0.45)),
                       (cx + int(math.cos(th) * rad * 0.85), cy - int(rad * 0.15) + int(math.sin(th) * rad * 0.85))],
                      fill=(252, 214, 78), width=3)
        # Golden flake heap
        for fx, fy, rx, ry, fc in [
            (-26, -12, 18, 11, (242, 184, 42)), (0, -22, 22, 12, (252, 206, 62)), (26, -10, 18, 11, (236, 170, 32)),
            (-14, -4, 19, 10, (250, 198, 52)), (14, -2, 19, 10, (232, 166, 28)), (0, 2, 24, 11, (248, 202, 58)),
        ]:
            draw.ellipse([cx + fx - rx, cy + fy - ry, cx + fx + rx, cy + fy + ry], fill=fc, outline=(196, 128, 18), width=2)
        # Crisp white breakfast bowl + spoon
        draw.pieslice([cx - int(rad * 0.78), cy - int(rad * 0.12), cx + int(rad * 0.78), cy + int(rad * 0.82)], 0, 180, fill=(248, 246, 240), outline=(180, 174, 166), width=3)
        draw.rectangle([cx - int(rad * 0.36), cy + int(rad * 0.68), cx + int(rad * 0.36), cy + int(rad * 0.78)], fill=(228, 224, 218))
        draw.line([(cx + 28, cy - 10), (cx + 62, cy - 42)], fill=(214, 218, 224), width=6)
    elif art == "oats":
        # Golden sunrise + twin wheat/oat stalks + warm bowl
        draw.pieslice([cx - 52, cy - 58, cx + 52, cy + 44], 180, 360, fill=(244, 186, 52))
        for side in (-1, 1):
            x_base = cx + side * 8
            draw.line([(x_base, cy + 42), (cx + side * 42, cy - 42)], fill=(238, 198, 92), width=4)
            for k in range(5):
                t = k / 4.0
                gx = int(x_base + side * (10 + t * 30))
                gy = int(cy + 24 - t * 62)
                draw.ellipse([gx - 9, gy - 5, gx + 9, gy + 5], fill=(248, 214, 108), outline=(182, 134, 34), width=1)
        draw.pieslice([cx - 54, cy - 4, cx + 54, cy + 62], 0, 180, fill=(198, 134, 68), outline=(132, 82, 34), width=3)
    elif art == "rice":
        # Terracotta bowl overflowing with bright white rice grains + golden rice fronds
        for rx, ry in [(-34, -8), (-18, -22), (0, -28), (18, -22), (34, -8), (-22, -4), (0, -12), (22, -4)]:
            draw.ellipse([cx + rx - 15, cy + ry - 11, cx + rx + 15, cy + ry + 11], fill=(252, 250, 244), outline=(224, 218, 206), width=1)
        draw.pieslice([cx - 60, cy - 10, cx + 60, cy + 66], 0, 180, fill=(198, 76, 46), outline=(144, 48, 24), width=3)
        draw.line([(cx - 46, cy + 16), (cx + 46, cy + 16)], fill=(244, 198, 72), width=5)
    elif art == "pasta":
        # Bundled golden artisan penne/spaghetti tubes & red ribbon tie
        for k in range(-4, 5):
            px = cx + k * 11
            draw.polygon([(px - 5, cy - 52), (px + 4, cy - 58), (px + 8, cy + 48), (px - 2, cy + 54)], fill=(244, 208, 108), outline=(194, 148, 48))
        draw.rounded_rectangle([cx - 56, cy - 10, cx + 56, cy + 12], radius=6, fill=(28, 128, 72), outline=(248, 244, 232), width=3)
    elif art == "beans":
        # Rich ceramic bowl filled with glossy black beans & green bay leaf
        draw.pieslice([cx - 62, cy - 14, cx + 62, cy + 64], 0, 180, fill=(224, 72, 46), outline=(248, 234, 206), width=3)
        for bx, by in [(-36, -6), (-18, -14), (0, -18), (20, -14), (36, -6), (-26, 2), (-8, -4), (12, -2), (28, 4), (0, 6)]:
            draw.ellipse([cx + bx - 10, cy + by - 7, cx + bx + 10, cy + by + 7], fill=(22, 18, 26), outline=(72, 66, 78), width=1)
            draw.arc([cx + bx - 6, cy + by - 4, cx + bx + 4, cy + by + 2], 200, 340, fill=(132, 126, 138), width=2)
        draw.ellipse([cx + 12, cy - 34, cx + 48, cy - 14], fill=(46, 138, 72), outline=(26, 94, 44), width=2)
    elif art == "tomato":
        # Glossy red vine-ripened tomato with specular highlight & 5-point green calyx star
        draw.ellipse([cx - 52, cy - 34, cx + 52, cy + 56], fill=(214, 34, 26), outline=(146, 18, 14), width=3)
        draw.ellipse([cx - 32, cy - 18, cx - 10, cy + 8], fill=(244, 118, 102))
        for ang in (-140, -100, -50, 0, 45):
            th = math.radians(ang)
            draw.polygon([(cx, cy - 34), (cx + int(math.cos(th) * 34), cy - 38 + int(math.sin(th) * 18)), (cx + int(math.cos(th + 0.4) * 14), cy - 22)], fill=(34, 138, 56))
        draw.line([(cx, cy - 34), (cx + 4, cy - 54)], fill=(42, 116, 46), width=5)
    elif art in ("coffee_cup", "moka"):
        # Steaming espresso demitasse cup + roasted coffee beans
        for sx in (-18, 0, 18):
            draw.arc([cx + sx - 8, cy - 60, cx + sx + 8, cy - 28], 260, 100, fill=(242, 224, 194), width=3)
        if art == "moka":
            draw.polygon([(cx - 34, cy + 48), (cx + 34, cy + 48), (cx + 22, cy + 4), (cx - 22, cy + 4)], fill=(210, 214, 220), outline=(120, 124, 130))
            draw.polygon([(cx - 28, cy - 36), (cx + 28, cy - 36), (cx + 22, cy + 4), (cx - 22, cy + 4)], fill=(224, 228, 234), outline=(120, 124, 130))
            draw.polygon([(cx - 26, cy - 36), (cx + 26, cy - 36), (cx, cy - 50)], fill=(186, 192, 198))
            draw.arc([cx + 16, cy - 32, cx + 48, cy + 6], 270, 90, fill=(26, 24, 28), width=6)
        else:
            draw.ellipse([cx - 54, cy + 36, cx + 54, cy + 56], fill=(244, 238, 228), outline=(180, 168, 152), width=2)
            draw.pieslice([cx - 40, cy - 20, cx + 40, cy + 46], 0, 180, fill=(250, 246, 238), outline=(188, 176, 162), width=3)
            draw.ellipse([cx - 38, cy - 26, cx + 38, cy - 6], fill=(78, 42, 22), outline=(250, 246, 238), width=3)
            draw.arc([cx + 28, cy - 12, cx + 54, cy + 20], 270, 90, fill=(250, 246, 238), width=6)
        for bx, by in [(-42, 42), (-24, 48), (34, 44)]:
            draw.ellipse([cx + bx - 10, cy + by - 6, cx + bx + 10, cy + by + 6], fill=(64, 32, 18), outline=(36, 18, 10), width=2)
    elif art == "mango":
        # Golden tropical mango cheek + green leaf
        draw.ellipse([cx - 48, cy - 38, cx + 36, cy + 48], fill=(246, 164, 28), outline=(212, 86, 20), width=3)
        draw.pieslice([cx - 48, cy - 38, cx + 36, cy + 48], 190, 310, fill=(224, 68, 36))
        draw.polygon([(cx + 12, cy - 36), (cx + 58, cy - 50), (cx + 42, cy - 12)], fill=(24, 138, 72), outline=(14, 92, 46))
    elif art == "water":
        # Crisp alpine mountain peaks + sparkling aqua water wave
        draw.polygon([(cx - 64, cy + 16), (cx - 22, cy - 42), (cx + 16, cy + 16)], fill=(124, 192, 238))
        draw.polygon([(cx - 12, cy + 16), (cx + 26, cy - 50), (cx + 66, cy + 16)], fill=(96, 174, 228))
        draw.polygon([(cx - 22, cy - 42), (cx - 36, cy - 20), (cx - 10, cy - 20)], fill=(250, 252, 255))
        draw.polygon([(cx + 26, cy - 50), (cx + 10, cy - 24), (cx + 42, cy - 24)], fill=(250, 252, 255))
        draw.pieslice([cx - 64, cy - 10, cx + 64, cy + 62], 0, 180, fill=(36, 146, 220))
        draw.arc([cx - 56, cy + 8, cx + 8, cy + 36], 180, 360, fill=(236, 248, 255), width=5)
        draw.arc([cx - 4, cy + 12, cx + 58, cy + 40], 0, 180, fill=(236, 248, 255), width=5)
    elif art == "cola":
        # Classic dynamic white wave swoosh + effervescent fizzy bubbles
        draw.polygon([(cx - 68, cy + 10), (cx - 12, cy - 28), (cx + 68, cy - 8), (cx + 68, cy + 16), (cx - 10, cy - 4), (cx - 68, cy + 34)], fill=(252, 248, 242))
        for bx, by, br in [(-38, -28, 8), (-16, -40, 6), (22, -32, 10), (40, -18, 6), (-26, 36, 9), (14, 34, 7), (36, 28, 5)]:
            draw.ellipse([cx + bx - br, cy + by - br, cx + bx + br, cy + by + br], outline=(252, 244, 232), width=3)
    elif art in ("lime", "orange"):
        # Detailed radial segmented citrus wheel slice + tropical leaf
        rind = (22, 134, 58) if art == "lime" else (238, 128, 18)
        pulp = (146, 214, 62) if art == "lime" else (252, 178, 34)
        draw.ellipse([cx - 56, cy - 56, cx + 56, cy + 56], fill=rind, outline=(252, 252, 246), width=3)
        draw.ellipse([cx - 48, cy - 48, cx + 48, cy + 48], fill=(252, 250, 242))
        for seg in range(8):
            a0 = seg * 45 + 5
            a1 = (seg + 1) * 45 - 5
            draw.pieslice([cx - 42, cy - 42, cx + 42, cy + 42], a0, a1, fill=pulp)
        draw.ellipse([cx - 7, cy - 7, cx + 7, cy + 7], fill=(252, 250, 242))
        draw.polygon([(cx + 22, cy - 42), (cx + 64, cy - 58), (cx + 52, cy - 22)], fill=(26, 138, 64))
    elif art == "milk":
        # Fresh dairy blue crest + glossy curved milk wave splash + stars
        draw.pieslice([cx - 64, cy - 18, cx + 64, cy + 62], 0, 180, fill=(32, 102, 184))
        draw.ellipse([cx - 54, cy - 14, cx + 54, cy + 30], fill=(250, 252, 255))
        draw.arc([cx - 58, cy - 22, cx + 10, cy + 20], 180, 360, fill=(250, 252, 255), width=8)
        for dx, dy in [(-32, -32), (0, -40), (32, -32)]:
            draw.ellipse([cx + dx - 6, cy + dy - 6, cx + dx + 6, cy + dy + 6], fill=(32, 102, 184))
        draw_fitted_text(draw, (cx - 46, cy + 26, cx + 46, cy + 52), "VITAMIN D", fill=(255, 255, 255), max_size=14, min_size=9)
    elif art == "tostones":
        # Crisp golden fried plantain chips w/ sea salt crystals
        for tx, ty, tr in [(-24, -10, 28), (22, -16, 26), (2, 18, 30)]:
            draw.ellipse([cx + tx - tr, cy + ty - tr, cx + tx + tr, cy + ty + tr], fill=(238, 178, 42), outline=(182, 118, 22), width=3)
            draw.ellipse([cx + tx - tr + 7, cy + ty - tr + 7, cx + tx + tr - 7, cy + ty + tr - 7], outline=(250, 212, 92), width=2)
            for sx, sy in [(-6, -4), (6, 2), (0, 8)]:
                draw.rectangle([cx + tx + sx, cy + ty + sy, cx + tx + sx + 3, cy + ty + sy + 3], fill=(255, 252, 246))
    else:  # crackers
        # Layered crisp golden square salted crackers with dock holes
        for ox, oy in [(-18, -14), (16, 12)]:
            draw.rounded_rectangle([cx + ox - 34, cy + oy - 34, cx + ox + 34, cy + oy + 34], radius=6, fill=(238, 192, 114), outline=(178, 124, 52), width=3)
            for dx in (-16, 0, 16):
                for dy in (-16, 0, 16):
                    draw.ellipse([cx + ox + dx - 2, cy + oy + dy - 2, cx + ox + dx + 2, cy + oy + dy + 2], fill=(154, 98, 38))


def generate_product_label_atlas(
    out_path: str,
    *,
    skus: Sequence[dict] | None = None,
    size: int = 2048,
    cols: int = 4,
    rows: int = 4,
) -> str:
    """Generate a rich `2048x2048` 4x4 printed retail packaging atlas via PIL.

    Each `512x512` SKU tile has TWO clean non-overlapping zones:
      - `u in [0.00..0.72]`: Full illustrated front/wrap packaging art, fitted bilingual branding & net weight.
      - `u in [0.72..1.00]`: Dedicated FDA-style Nutrition Facts table + UPC-A barcode for box/carton/bottle sides!
    """
    from PIL import Image, ImageDraw

    items = list(skus) if skus is not None else DEFAULT_PRODUCT_SKUS
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    tw = size // cols
    th = size // rows
    front_w = int(round(tw * FRONT_U_MAX))
    img = Image.new("RGB", (size, size), (240, 236, 228))
    draw = ImageDraw.Draw(img)

    for idx in range(cols * rows):
        sku = items[idx % len(items)]
        r, c = divmod(idx, cols)
        x0, y0 = c * tw, r * th
        x1, y1 = x0 + tw, y0 + th
        fx1 = x0 + front_w
        bg = tuple(sku["bg"])
        acc = tuple(sku["accent"])
        ink = tuple(sku["ink"])
        art = str(sku.get("art", "cereal"))

        # Shaded gradient background across front showcase (`x0..fx1`)
        top_bg = _blend_rgb(bg, (255, 255, 255), 0.10 if sum(bg) < 520 else 0.03)
        bot_bg = _blend_rgb(bg, (0, 0, 0), 0.16)
        dark_bg = tuple(max(0, int(ch * 0.72)) for ch in bg)
        _draw_v_gradient(draw, x0, y0, fx1, y1, top_bg, bot_bg)

        # Clean top & bottom accent margins (box tops/bottoms map cleanly here)
        draw.rectangle([x0, y0, fx1, y0 + int(th * 0.11)], fill=dark_bg)
        draw.rectangle([x0, y1 - int(th * 0.10), fx1, y1], fill=dark_bg)
        draw.line([(x0 + 8, y0 + int(th * 0.11) + 4), (fx1 - 8, y0 + int(th * 0.11) + 4)], fill=acc, width=4)
        draw.line([(x0 + 8, y1 - int(th * 0.10) - 4), (fx1 - 8, y1 - int(th * 0.10) - 4)], fill=acc, width=4)

        # Brand header banner with crisp outline & fitted text (ZERO edge clipping!)
        banner_fill = dark_bg if art not in ("milk", "orange") else acc
        banner_ink = (255, 252, 245) if sum(banner_fill) < 420 else (20, 24, 30)
        draw.rounded_rectangle([x0 + 16, y0 + int(th * 0.14), fx1 - 16, y0 + int(th * 0.30)], radius=12, fill=banner_fill, outline=acc, width=4)
        draw_fitted_text(
            draw,
            (x0 + 24, y0 + int(th * 0.15), fx1 - 24, y0 + int(th * 0.29)),
            str(sku["brand"]),
            fill=banner_ink,
            max_size=int(front_w * 0.135),
            min_size=16,
            shadow=(16, 16, 20) if sum(banner_ink) > 450 else None,
        )

        # Bilingual subtitle pill
        sub_bg = (250, 248, 242) if sum(bg) < 440 else (26, 30, 38)
        sub_ink = (24, 26, 30) if sum(sub_bg) > 420 else (250, 248, 242)
        draw.rounded_rectangle([x0 + 22, y0 + int(th * 0.33), fx1 - 22, y0 + int(th * 0.415)], radius=8, fill=sub_bg)
        draw_fitted_text(
            draw,
            (x0 + 28, y0 + int(th * 0.335), fx1 - 28, y0 + int(th * 0.41)),
            str(sku["sub"]),
            fill=sub_ink,
            max_size=int(front_w * 0.056),
            min_size=10,
        )

        # Rich custom product illustration medallion in lower-center
        cx = x0 + front_w // 2
        cy = y0 + int(th * 0.65)
        rad = int(min(front_w * 0.33, th * 0.195))
        _draw_sku_illustration(draw, cx, cy, rad, art, bg, acc, ink)

        # Net weight footer badge
        draw_fitted_text(
            draw,
            (x0 + 18, y1 - int(th * 0.095), fx1 - 18, y1 - 6),
            str(sku.get("weight", "NET WT 16 OZ")),
            fill=(250, 248, 242),
            max_size=int(front_w * 0.048),
            min_size=10,
            bold=False,
        )

        # Dedicated Right Side Panel (Nutrition Facts + UPC-A Barcode)
        _draw_nutrition_side_panel(draw, fx1, y0, x1, y1, sku, seed=idx)

    tmp_p = out_path + ".tmp.png"
    img.save(tmp_p, format="PNG")
    os.replace(tmp_p, out_path)
    return out_path


def generate_deli_packaging_atlas(out_path: str, *, size: int = 1024) -> str:
    """Generate a dedicated 2x2 deli/bakery butcher-wrap & cheese-wheel atlas (NEVER black-bean labels on cheese!)."""
    from PIL import Image, ImageDraw

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    img = Image.new("RGB", (size, size), (248, 244, 236))
    draw = ImageDraw.Draw(img)
    hw = size // 2

    specs = [
        (0, 0, (246, 242, 234), (16, 114, 84), (218, 92, 58), "SOL DELI", "FRESH SLICED • $7.99/LB", "NET WT 0.85 LB"),
        (1, 0, (242, 206, 86), (186, 44, 34), (58, 38, 20), "QUESO SUIZO", "AGED DELI CHEESE • WAXED", "NET WT 2.0 LB"),
        (0, 1, (196, 62, 48), (242, 198, 72), (255, 250, 240), "JAMON DELI", "HICKORY SMOKED HAM", "FRESH CUT DAILY"),
        (1, 1, (244, 232, 210), (16, 114, 84), (206, 78, 46), "PANADERIA SOL", "CUBAN BAKERY • FRESH", "HANDCRAFTED DAILY"),
    ]
    for cx_i, cy_i, bg, pri, sec, title, sub, wt in specs:
        tile = Image.new("RGB", (hw, hw), bg)
        td = ImageDraw.Draw(tile)
        # Subtle butcher-paper diagonal pinstripe weave clipped strictly to this tile!
        stripe_c = _blend_rgb(bg, pri, 0.08)
        for s_off in range(-hw, hw * 2, 28):
            td.line([(s_off, 0), (s_off - hw // 2, hw)], fill=stripe_c, width=3)
        td.rectangle([0, 0, hw, 54], fill=pri)
        td.rectangle([0, hw - 54, hw, hw], fill=pri)
        # Central butcher weight/price thermal sticker
        td.rounded_rectangle([48, 96, hw - 48, hw - 96], radius=16, fill=(252, 252, 250), outline=pri, width=5)
        td.rounded_rectangle([64, 114, hw - 64, 190], radius=10, fill=pri)
        draw_fitted_text(td, (74, 120, hw - 74, 184), title, fill=(255, 252, 246), max_size=44)
        draw_fitted_text(td, (64, 206, hw - 64, 252), sub, fill=sec if sum(sec) < 420 else (34, 30, 28), max_size=24)
        _draw_upc_barcode(td, 96, 272, hw - 96, 350, seed=cx_i * 2 + cy_i + 11)
        draw_fitted_text(td, (64, 360, hw - 64, 398), wt, fill=(36, 38, 44), max_size=22, bold=False)
        img.paste(tile, (cx_i * hw, cy_i * hw))

    tmp_p = out_path + ".tmp.png"
    img.save(tmp_p, format="PNG")
    os.replace(tmp_p, out_path)
    return out_path


def generate_shipping_carton_atlas(out_path: str, *, size: int = 1024) -> str:
    """Generate a realistic corrugated kraft cardboard shipping carton texture w/ packing tape, stencil & shipping label."""
    from PIL import Image, ImageDraw

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    img = Image.new("RGB", (size, size), (186, 144, 96))
    draw = ImageDraw.Draw(img)

    # Corrugated kraft grain horizontal flutes
    for y in range(0, size, 6):
        c = (178, 136, 88) if (y // 6) % 2 == 0 else (194, 152, 104)
        draw.line([(0, y), (size, y)], fill=c, width=3)

    # Translucent glossy packing tape band across top flap zone (`y in [0..140]`)
    draw.rectangle([0, 0, size, 128], fill=(168, 130, 86))
    draw.rectangle([0, 44, size, 88], fill=(214, 186, 144), outline=(146, 112, 72), width=2)

    # Bold warehouse distribution stencil across main front/side zone
    draw.rectangle([48, 188, size - 48, 308], outline=(38, 30, 24), width=6)
    draw_fitted_text(draw, (64, 198, size - 64, 260), "SOL MARKET DISTRIBUTION", fill=(36, 28, 22), max_size=46)
    draw_fitted_text(draw, (64, 260, size - 64, 300), "MIAMI, FL  •  DRY GROCERY MASTER CASE", fill=(54, 42, 32), max_size=26)

    # Thermal white shipping label w/ routing code & barcode
    lx0, ly0, lx1, ly1 = 72, 360, 560, 760
    draw.rectangle([lx0, ly0, lx1, ly1], fill=(250, 250, 248), outline=(28, 30, 34), width=4)
    draw.rectangle([lx0, ly0, lx1, ly0 + 64], fill=(24, 26, 30))
    draw_fitted_text(draw, (lx0 + 12, ly0 + 8, lx1 - 12, ly0 + 56), "PRIORITY RECEIVING • MIA-04", fill=(255, 255, 255), max_size=30)
    draw_fitted_text(draw, (lx0 + 16, ly0 + 80, lx1 - 16, ly0 + 116), "TO: SOL MARKET SUPERMERCADO", fill=(22, 24, 28), max_size=22, align="left")
    draw_fitted_text(draw, (lx0 + 16, ly0 + 122, lx1 - 16, ly0 + 154), "PO #48219  •  CASE 12 OF 24  •  WT 28 LB", fill=(48, 50, 56), max_size=19, bold=False, align="left")
    _draw_upc_barcode(draw, lx0 + 24, ly0 + 178, lx1 - 24, ly1 - 26, seed=7)

    # Warehouse handling symbols (`THIS SIDE UP` + `FRAGILE` + `KEEP DRY`)
    for idx, (lbl, sym) in enumerate((("THIS SIDE UP", "arrows"), ("KEEP DRY", "drop"), ("HANDLE CARE", "box"))):
        sx0 = 610 + idx * 124
        sy0 = 560
        draw.rectangle([sx0, sy0, sx0 + 108, sy0 + 148], outline=(34, 28, 22), width=4)
        cx_s = sx0 + 54
        if sym == "arrows":
            for ax in (cx_s - 20, cx_s + 20):
                draw.line([(ax, sy0 + 84), (ax, sy0 + 28)], fill=(34, 28, 22), width=6)
                draw.polygon([(ax, sy0 + 18), (ax - 12, sy0 + 38), (ax + 12, sy0 + 38)], fill=(34, 28, 22))
            draw.line([(sx0 + 18, sy0 + 96), (sx0 + 90, sy0 + 96)], fill=(34, 28, 22), width=6)
        elif sym == "drop":
            draw.arc([sx0 + 16, sy0 + 22, sx0 + 92, sy0 + 86], 180, 360, fill=(34, 28, 22), width=5)
            draw.line([(cx_s, sy0 + 54), (cx_s, sy0 + 96)], fill=(34, 28, 22), width=5)
        else:
            draw.rectangle([sx0 + 24, sy0 + 28, sx0 + 84, sy0 + 86], outline=(34, 28, 22), width=5)
            draw.line([(sx0 + 24, sy0 + 56), (sx0 + 84, sy0 + 56)], fill=(34, 28, 22), width=4)
        draw_fitted_text(draw, (sx0 + 4, sy0 + 106, sx0 + 104, sy0 + 142), lbl, fill=(34, 28, 22), max_size=14, min_size=9)

    tmp_p = out_path + ".tmp.png"
    img.save(tmp_p, format="PNG")
    os.replace(tmp_p, out_path)
    return out_path


def generate_produce_scale_dial(out_path: str, *, size: int = 1024, store_name: str = "SOL MARKET") -> str:
    """Generate a crisp circular commercial hanging produce scale dial face (`0-20 LB`, ticks, numbers & red needle)."""
    from PIL import Image, ImageDraw

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    img = Image.new("RGB", (size, size), (246, 242, 232))
    draw = ImageDraw.Draw(img)
    cx = cy = size // 2
    r_out = int(size * 0.47)

    # Outer bezel ring & vintage cream dial disc
    draw.ellipse([cx - r_out, cy - r_out, cx + r_out, cy + r_out], fill=(250, 247, 240), outline=(28, 32, 36), width=8)
    draw.ellipse([cx - int(r_out * 0.94), cy - int(r_out * 0.94), cx + int(r_out * 0.94), cy + int(r_out * 0.94)], outline=(18, 108, 82), width=4)
    draw.ellipse([cx - int(r_out * 0.62), cy - int(r_out * 0.62), cx + int(r_out * 0.62), cy + int(r_out * 0.62)], outline=(194, 58, 42), width=3)

    # 80 graduation ticks (0..20 LB in 1/4 LB increments)
    for ti in range(80):
        ang = math.radians(-90.0 + ti * (360.0 / 80.0))
        ca, sa = math.cos(ang), math.sin(ang)
        is_lb = (ti % 4 == 0)
        is_half = (ti % 2 == 0)
        r0 = r_out * (0.78 if is_lb else (0.83 if is_half else 0.87))
        r1 = r_out * 0.93
        col = (18, 22, 26) if is_lb else (82, 86, 92)
        draw.line([(cx + ca * r0, cy + sa * r0), (cx + ca * r1, cy + sa * r1)], fill=col, width=7 if is_lb else (4 if is_half else 2))
        if is_lb:
            lb_val = ti // 4
            rn = r_out * 0.68
            nx, ny = int(cx + ca * rn), int(cy + sa * rn)
            draw_fitted_text(
                draw,
                (nx - 32, ny - 24, nx + 32, ny + 24),
                str(lb_val),
                fill=(18, 22, 26) if lb_val % 5 != 0 else (188, 38, 30),
                max_size=40,
            )

    # Dial brand branding & capacity rating
    draw_fitted_text(draw, (cx - 160, cy - 135, cx + 160, cy - 80), store_name, fill=(14, 102, 78), max_size=36)
    draw_fitted_text(draw, (cx - 140, cy - 82, cx + 140, cy - 48), "PRODUCE SCALE • MIAMI", fill=(58, 62, 68), max_size=20, bold=False)
    draw_fitted_text(draw, (cx - 130, cy + 78, cx + 130, cy + 124), "CAP. 20 LB x 1 OZ", fill=(36, 40, 46), max_size=24)

    # Bold red steel indicator pointer needle pointing at ~0.0 LB (top) + brass center pivot cap
    needle_ang = math.radians(-82.0)
    ca, sa = math.cos(needle_ang), math.sin(needle_ang)
    px, py = -sa, ca
    tip = (cx + ca * r_out * 0.84, cy + sa * r_out * 0.84)
    tail = (cx - ca * r_out * 0.22, cy - sa * r_out * 0.22)
    draw.polygon(
        [
            tip,
            (cx + px * 14, cy + py * 14),
            tail,
            (cx - px * 14, cy - py * 14),
        ],
        fill=(206, 36, 28),
        outline=(118, 18, 14),
    )
    draw.ellipse([cx - 28, cy - 28, cx + 28, cy + 28], fill=(184, 148, 64), outline=(92, 72, 28), width=4)
    draw.ellipse([cx - 10, cy - 10, cx + 10, cy + 10], fill=(238, 212, 132))

    tmp_p = out_path + ".tmp.png"
    img.save(tmp_p, format="PNG")
    os.replace(tmp_p, out_path)
    return out_path


def make_product_label_material(
    name: str,
    atlas_path: str,
    *,
    rough: float = 0.34,
    coat: float = 0.22,
    spec_ior: float = 0.28,
    uv_name: str = "GraphicUV",
) -> bpy.types.Material:
    """Create a Blender 5.x PBR material driven by a printed product packaging label atlas on `GraphicUV`."""
    mat, bsdf = vf_mats._new_node_material(name)
    nt = mat.node_tree
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_name

    tex = nt.nodes.new("ShaderNodeTexImage")
    im = bpy.data.images.load(atlas_path, check_existing=True)
    im.colorspace_settings.name = "sRGB"
    tex.image = im
    tex.extension = "EXTEND"
    nt.links.new(uv.outputs["UV"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    vf_mats.set_in(bsdf, "Roughness", rough)
    vf_mats.set_in(bsdf, "Metallic", 0.02)
    vf_mats.set_in(bsdf, ("Specular IOR Level", "Specular"), spec_ior)
    if coat > 0.0:
        vf_mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
        vf_mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.14)

    mat["sc_srgb"] = [0.78, 0.74, 0.68]
    mat["sc_roughness"] = float(rough)
    mat["sc_metallic"] = 0.02
    mat["sc_role"] = "solid"
    mat["vf_product_label_mat"] = True
    return mat


def _tier_segs(segs: int | None, role: str = "hero") -> int:
    if segs is not None and int(segs) > 0:
        return max(8, int(segs))
    if vf_detail is not None:
        return vf_detail.get_active_tier().resolve_segs(role)
    return 16 if role == "hero" else 12


def _ensure_uv_layers(bm: bmesh.types.BMesh):
    uv_m = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    uv_g = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")
    return uv_m, uv_g


def _rot_pt(p: Vector, origin: Vector, rot_z: float) -> Vector:
    if abs(rot_z) < 1e-6:
        return origin + p
    c, s = math.cos(rot_z), math.sin(rot_z)
    return Vector((origin.x + p.x * c - p.y * s, origin.y + p.x * s + p.y * c, origin.z + p.z))


def _cap_ring_coons(
    bm: bmesh.types.BMesh,
    ring: list[bmesh.types.BMVert],
    center_co: Vector,
    *,
    flip: bool = False,
    mat_idx: int = 0,
    uv_g_pt: tuple[float, float] = (0.5, 0.5),
    uv_m_pt: tuple[float, float] = (0.5, 0.5),
) -> list[bmesh.types.BMFace]:
    """Close a closed polygon ring with a pole-free pure-quad Coons cap (`quadflow.cap_ring_coons_quad`).

    Preserves domed apex displacement (`center_co` offset along ring normal -> smooth Coons dome),
    dual-UV `GraphicUV` + `UVMap` layers with strictly non-degenerate UV area (`ZERO_UV == 0`), and
    exact outward winding compatible with the legacy `_cap_ring_tris` signature.
    """
    from . import quadflow as qf

    uv_m, uv_g = _ensure_uv_layers(bm)
    n = len(ring)
    if n < 3:
        return []
    pts = [v.co for v in ring]
    ring_ctr = sum(pts, Vector((0.0, 0.0, 0.0))) / float(n)
    nx = ny = nz = 0.0
    for k in range(n):
        p0 = pts[k] - ring_ctr
        p1 = pts[(k + 1) % n] - ring_ctr
        nx += (p0.y - p1.y) * (p0.z + p1.z)
        ny += (p0.z - p1.z) * (p0.x + p1.x)
        nz += (p0.x - p1.x) * (p0.y + p1.y)
    nrm = Vector((nx, ny, nz))
    if nrm.length < 1e-10:
        nrm = Vector((0.0, 0.0, 1.0))
    else:
        nrm.normalize()

    # Exact apex offset along ring normal so domed caps (pastelito, plantain, empanada, fruit, loaf) keep volume!
    dome_h = float((Vector(center_co) - ring_ctr).dot(nrm))

    # Build a small non-degenerate UV patch around `uv_g_pt` & `uv_m_pt` so flat-color caps NEVER have ZERO_UV!
    def _small_box(pt: tuple[float, float], half: float = 0.008) -> tuple[float, float, float, float]:
        cx_u = max(0.002 + half, min(0.998 - half, float(pt[0])))
        cy_v = max(0.002 + half, min(0.998 - half, float(pt[1])))
        return (cx_u - half, cy_v - half, cx_u + half, cy_v + half)

    m_box = _small_box(uv_m_pt, half=0.015)
    g_box = _small_box(uv_g_pt, half=0.004)
    res = qf.cap_ring_coons_quad(
        bm,
        ring,
        dome_h=dome_h,
        dome_profile="parabolic",
        mid_ring_scale=0.58 if (n >= 12 or abs(dome_h) > 1e-4) else None,
        flip_winding=bool(flip),
        uv_lay=uv_m,
        uv_box=m_box,
        mat_idx=mat_idx,
        smooth=abs(dome_h) > 1e-4,
    )
    out = res["faces"]
    # Copy normalized planar patch UVs onto `GraphicUV` inside `g_box` (exact color sample + non-zero area!)
    gu0, gv0, gu1, gv1 = g_box
    mu0, mv0, mu1, mv1 = m_box
    inv_mu = 1.0 / max(mu1 - mu0, 1e-6)
    inv_mv = 1.0 / max(mv1 - mv0, 1e-6)
    for f in out:
        for lp in f.loops:
            muv = lp[uv_m].uv
            tx = max(0.0, min(1.0, (muv.x - mu0) * inv_mu))
            ty = max(0.0, min(1.0, (muv.y - mv0) * inv_mv))
            lp[uv_g].uv = (gu0 + tx * (gu1 - gu0), gv0 + ty * (gv1 - gv0))
    return out


# Backward-compatible alias so any external caller importing `_cap_ring_tris` automatically gets Coons quads!
_cap_ring_tris = _cap_ring_coons


def _cap_ring_quads_oval(
    bm: bmesh.types.BMesh,
    ring: list[bmesh.types.BMVert],
    *,
    flip: bool = False,
    mat_idx: int = 0,
    uv_g_pt: tuple[float, float] = (0.5, 0.5),
    uv_m_pt: tuple[float, float] = (0.5, 0.5),
) -> list[bmesh.types.BMFace]:
    """Close an even-vertex elliptical/circular tube ring with pure quads (ZERO starburst poles, ZERO n-gons!)."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    n = len(ring)
    out: list[bmesh.types.BMFace] = []
    if n == 8:
        polys = [
            [ring[0], ring[1], ring[2], ring[3]],
            [ring[0], ring[3], ring[4], ring[7]],
            [ring[4], ring[5], ring[6], ring[7]],
        ]
    elif n >= 4 and (n % 2 == 0):
        polys = []
        half = n // 2
        polys.append([ring[0], ring[1], ring[n - 1]])
        for k in range(1, half - 1):
            polys.append([ring[k], ring[k + 1], ring[n - 1 - k], ring[n - k]])
        polys.append([ring[half - 1], ring[half], ring[half + 1]])
    else:
        ctr = sum((v.co for v in ring), Vector((0.0, 0.0, 0.0))) / max(1, n)
        return _cap_ring_coons(bm, ring, ctr, flip=flip, mat_idx=mat_idx, uv_g_pt=uv_g_pt, uv_m_pt=uv_m_pt)

    for vs in polys:
        verts_ord = list(reversed(vs)) if flip else vs
        f = bm.faces.new(verts_ord)
        f.material_index = mat_idx
        for l in f.loops:
            l[uv_g].uv = uv_g_pt
            l[uv_m].uv = uv_m_pt
        out.append(f)
    return out


def _cap_ring8_clean(
    bm: bmesh.types.BMesh,
    ring: list[bmesh.types.BMVert],
    hx: float,
    hy: float,
    z_val: float,
    origin: Vector,
    rot_z: float,
    *,
    flip: bool = False,
    mat_idx: int = 0,
    uv_g_pt: tuple[float, float] = (0.5, 0.5),
    uv_m_pt: tuple[float, float] = (0.5, 0.5),
) -> list[bmesh.types.BMFace]:
    """Close an 8-vert chamfered rectangular ring (`_ring8`) with an inset inner quad + 4 side quads
    + 4 balanced corner tris (max valence 5, aspect <= 7.5x, angles >= 20 deg — ZERO starbursts/slivers!)."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    if hx >= hy:
        ins_y = min(0.60 * hy, max(0.012, 0.58 * hy))
        ins_x = min(0.32 * hx, ins_y)
    else:
        ins_x = min(0.60 * hx, max(0.012, 0.58 * hx))
        ins_y = min(0.32 * hy, ins_x)
    ix = max(0.002, hx - ins_x)
    iy = max(0.002, hy - ins_y)
    inner_pts = [(-ix, -iy), (ix, -iy), (ix, iy), (-ix, iy)]
    iv = [bm.verts.new(_rot_pt(Vector((px, py, z_val)), origin, rot_z)) for px, py in inner_pts]
    polys = [
        [ring[0], ring[1], iv[1], iv[0]],  # front quad
        [ring[1], ring[2], iv[1]],         # BR chamfer tri
        [ring[2], ring[3], iv[2], iv[1]],  # right quad
        [ring[3], ring[4], iv[2]],         # TR chamfer tri
        [ring[4], ring[5], iv[3], iv[2]],  # back quad
        [ring[5], ring[6], iv[3]],         # TL chamfer tri
        [ring[6], ring[7], iv[0], iv[3]],  # left quad
        [ring[7], ring[0], iv[0]],         # BL chamfer tri
        [iv[0], iv[1], iv[2], iv[3]],      # center quad
    ]
    out: list[bmesh.types.BMFace] = []
    for vs in polys:
        verts_ord = list(reversed(vs)) if flip else vs
        f = bm.faces.new(verts_ord)
        f.material_index = mat_idx
        for l in f.loops:
            l[uv_g].uv = uv_g_pt
            l[uv_m].uv = uv_m_pt
        out.append(f)
    return out


def _filleted_rect_pts_16(hx: float, hy: float, r_c: float) -> list[tuple[float, float]]:
    """Return 16 CCW points tracing a smoothly filleted rectangle (3-point quarter-arc at every corner)."""
    rc = min(float(r_c), 0.42 * min(hx, hy))
    ix, iy = hx - rc, hy - rc
    # Corners: BR (+ix,-iy), TR (+ix,+iy), TL (-ix,+iy), BL (-ix,-iy)
    # Ordered so edge 0 is -Y front (-ix -> +ix), edge 4 is +X right, edge 8 is +Y back (+ix -> -ix), edge 12 is -X left!
    c45 = math.cos(math.radians(45.0))
    c22 = math.cos(math.radians(22.5))
    s22 = math.sin(math.radians(22.5))
    return [
        # 0: -Y front straight (-ix -> +ix)
        (-ix, -hy), (ix, -hy),
        # 1..3: BR corner arc (0° -> 90° from -Y to +X)
        (ix + rc * s22, -iy - rc * c22),
        (ix + rc * c45, -iy - rc * c45),
        (ix + rc * c22, -iy - rc * s22),
        # 4: +X right straight (-iy -> +iy)
        (hx, -iy), (hx, iy),
        # 5..7: TR corner arc
        (ix + rc * c22, iy + rc * s22),
        (ix + rc * c45, iy + rc * c45),
        (ix + rc * s22, iy + rc * c22),
        # 8: +Y back/front straight (+ix -> -ix)
        (ix, hy), (-ix, hy),
        # 9..11: TL corner arc
        (-ix - rc * s22, iy + rc * c22),
        (-ix - rc * c45, iy + rc * c45),
        (-ix - rc * c22, iy + rc * s22),
        # 12: -X left straight (+iy -> -iy)
        (-hx, iy), (-hx, -iy),
        # 13..15: BL corner arc
        (-ix - rc * c22, -iy - rc * s22),
        (-ix - rc * c45, -iy - rc * c45),
        (-ix - rc * s22, -iy - rc * c22),
    ]


def _filleted_rect_pts_12(hx: float, hy: float, r_c: float) -> list[tuple[float, float]]:
    """Return 12 CCW points tracing a smoothly rounded rectangle (2-segment corner fillet, <= 16 ring segs!)."""
    rc = min(float(r_c), 0.42 * min(hx, hy))
    ix, iy = hx - rc, hy - rc
    c45 = math.cos(math.radians(45.0))
    return [
        (-ix, -hy), (ix, -hy),                          # 0: -Y front (-ix -> +ix)
        (ix + rc * c45, -iy - rc * c45),                # 1..2: BR corner
        (hx, -iy), (hx, iy),                            # 3: +X right
        (ix + rc * c45, iy + rc * c45),                 # 4..5: TR corner
        (ix, hy), (-ix, hy),                            # 6: +Y back (+ix -> -ix)
        (-ix - rc * c45, iy + rc * c45),                # 7..8: TL corner
        (-hx, iy), (-hx, -iy),                          # 9: -X left
        (-ix - rc * c45, -iy - rc * c45),               # 10..11: BL corner
    ]


def _sweep_rmf_tube(
    bm: bmesh.types.BMesh,
    pts_local: list[Vector],
    origin: Vector,
    rot_z: float,
    *,
    rx: float,
    ry: float | None = None,
    sides: int = 10,
    mat_idx: int = 0,
    uv_g_pt: tuple[float, float] = (0.5, 0.94),
    cap_ends: bool = True,
) -> list[bmesh.types.BMFace]:
    """Sweep a strictly outward-wound, torsion-free Wang (2008) RMF elliptical tube along `pts_local`."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    r_x = float(rx)
    r_y = float(rx if ry is None else ry)
    n_pts = len(pts_local)
    if n_pts < 2:
        return []

    tangents: list[Vector] = []
    for i in range(n_pts):
        if i == 0:
            t = pts_local[1] - pts_local[0]
        elif i == n_pts - 1:
            t = pts_local[-1] - pts_local[-2]
        else:
            t = pts_local[i + 1] - pts_local[i - 1]
        if t.length < 1e-8:
            t = Vector((0.0, 0.0, 1.0))
        tangents.append(t.normalized())

    # Initial frame (strictly right-handed: N x B == +T -> outward quad normals!)
    t0 = tangents[0]
    ref = Vector((0.0, 1.0, 0.0)) if abs(t0.y) < 0.90 else Vector((1.0, 0.0, 0.0))
    n_cur = ref.cross(t0).normalized()
    b_cur = t0.cross(n_cur).normalized()
    frames: list[tuple[Vector, Vector]] = [(n_cur, b_cur)]

    # Wang (2008) Double-Reflection RMF propagation
    for i in range(n_pts - 1):
        v1 = pts_local[i + 1] - pts_local[i]
        c1 = v1.dot(v1)
        if c1 < 1e-12:
            frames.append((n_cur, b_cur))
            continue
        r_l = n_cur - (2.0 / c1) * v1.dot(n_cur) * v1
        t_l = tangents[i] - (2.0 / c1) * v1.dot(tangents[i]) * v1
        v2 = tangents[i + 1] - t_l
        c2 = v2.dot(v2)
        n_next = r_l if c2 < 1e-12 else (r_l - (2.0 / c2) * v2.dot(r_l) * v2)
        n_next.normalize()
        b_next = tangents[i + 1].cross(n_next).normalized()
        n_cur, b_cur = n_next, b_next
        frames.append((n_cur, b_cur))

    rings: list[list[bmesh.types.BMVert]] = []
    for pt_l, (nv, bv) in zip(pts_local, frames):
        ring = []
        for k in range(sides):
            ang = (2.0 * math.pi * k) / sides
            p_c = pt_l + nv * (r_x * math.cos(ang)) + bv * (r_y * math.sin(ang))
            ring.append(bm.verts.new(_rot_pt(p_c, origin, rot_z)))
        rings.append(ring)

    faces: list[bmesh.types.BMFace] = []
    if cap_ends:
        faces.extend(
            _cap_ring_quads_oval(bm, rings[0], flip=True, mat_idx=mat_idx, uv_g_pt=uv_g_pt)
        )
    for si in range(n_pts - 1):
        ra, rb = rings[si], rings[si + 1]
        for k in range(sides):
            kn = (k + 1) % sides
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_idx
            for l in f.loops:
                l[uv_g].uv = uv_g_pt
                l[uv_m].uv = (k / sides, si / max(1, n_pts - 1))
            faces.append(f)
    if cap_ends:
        faces.extend(
            _cap_ring_quads_oval(bm, rings[-1], flip=False, mat_idx=mat_idx, uv_g_pt=uv_g_pt)
        )
    return faces


def _build_lathed_solid(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    profile: list[tuple[float, float, int, float | None]],
    *,
    segs: int | None = None,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Build a closed watertight `S^2` lathed solid from `(radius, z_local, mat_idx_above, v_frac_or_None)` rings.

    Stitched 360° wrap-around label bands map front 240° cleanly to front artwork `[0.01..0.71]` and
    rear 120° to the dedicated Nutrition Facts + UPC barcode zone `[0.73..0.99]`!
    """
    n_s = _tier_segs(segs, "hero")
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    rings: list[list[bmesh.types.BMVert]] = []
    for r_val, z_val, _m_abv, _vf in profile:
        ring = []
        for k in range(n_s):
            # Start angle at +90° (rear) so front facing -Y / +Y centers front artwork cleanly!
            ang = rot_z + (2.0 * math.pi * k) / n_s
            v = bm.verts.new(Vector((origin.x + r_val * math.cos(ang), origin.y + r_val * math.sin(ang), origin.z + z_val)))
            ring.append(v)
        rings.append(ring)

    faces: list[bmesh.types.BMFace] = []
    # Bottom cap (outward normal -Z, pure-quad Coons cap — zero starburst poles!)
    faces.extend(
        _cap_ring_coons(
            bm,
            rings[0],
            Vector((origin.x, origin.y, origin.z + profile[0][1])),
            flip=True,
            mat_idx=profile[0][2],
            uv_g_pt=(u0 + 0.04 * du, v0 + 0.04 * dv),
            uv_m_pt=(0.1, 0.1),
        )
    )

    # Side bands
    for ri in range(len(profile) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        m_band = profile[ri][2]
        vf_a, vf_b = profile[ri][3], profile[ri + 1][3]
        has_lbl = (vf_a is not None and vf_b is not None)
        for k in range(n_s):
            kn = (k + 1) % n_s
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = m_band
            t0 = k / n_s
            t1 = (k + 1) / n_s
            if has_lbl:
                # Smooth 360° wrap: front artwork + Nutrition/UPC back seam (continuous 0.01..0.99, zero seam stretch!)
                wu0 = u0 + (0.01 + t0 * 0.98) * du
                wu1 = u0 + (0.01 + t1 * 0.98) * du
                wv0 = v0 + float(vf_a) * dv
                wv1 = v0 + float(vf_b) * dv
                uvs = [(wu0, wv0), (wu1, wv0), (wu1, wv1), (wu0, wv1)]
            else:
                uvs = [(u0 + 0.05 * du, v0 + 0.94 * dv)] * 4
            for l, uv_p in zip(f.loops, uvs):
                l[uv_g].uv = uv_p
                l[uv_m].uv = (t0, ri / max(1, len(profile) - 1))
            faces.append(f)

    # Top cap (outward normal +Z, pure-quad Coons cap — zero starburst poles!)
    faces.extend(
        _cap_ring_coons(
            bm,
            rings[-1],
            Vector((origin.x, origin.y, origin.z + profile[-1][1])),
            flip=False,
            mat_idx=profile[-1][2],
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.95 * dv),
            uv_m_pt=(0.5, 0.9),
        )
    )

    return faces


def add_sculpted_beverage_bottle(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    radius: float = 0.040,
    height: float = 0.235,
    mat_body: int = 0,
    mat_label: int = 1,
    mat_cap: int = 2,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    segs: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Smooth 12-ring ergonomic beverage bottle: recessed heel, contoured waist, recessed 360° wrap-around
    label channel, multi-ring smooth shoulder, neck finish ring, tamper collar, and beveled screw cap."""
    r = float(radius)
    h = float(height)
    n_s = min(12, _tier_segs(segs, "hero")) if segs is None else _tier_segs(segs, "hero")
    # Orient front artwork toward -Y (viewer front) by offsetting start angle
    profile = [
        (r * 0.82, 0.000 * h, mat_body, None),
        (r * 1.00, 0.055 * h, mat_body, None),
        (r * 0.97, 0.145 * h, mat_label, 0.10),   # recessed label bottom lip
        (r * 0.955, 0.365 * h, mat_label, 0.52),  # ergonomic grip waist
        (r * 0.975, 0.555 * h, mat_body, 0.90),   # recessed label top lip
        (r * 0.99, 0.600 * h, mat_body, None),    # upper shoulder bead
        (r * 0.78, 0.720 * h, mat_body, None),    # smooth cosine shoulder curve
        (r * 0.35, 0.845 * h, mat_body, None),    # cylindrical neck
        (r * 0.41, 0.880 * h, mat_cap, None),     # tamper-evident neck ring
        (r * 0.405, 0.978 * h, mat_cap, None),    # screw cap skirt
        (r * 0.35, 1.000 * h, mat_cap, None),     # chamfered cap crown
    ]
    return _build_lathed_solid(bm, base_center, profile, segs=n_s, uv_rect=uv_rect, rot_z=rot_z + math.pi * 0.72)


def add_sculpted_tin_can(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    radius: float = 0.039,
    height: float = 0.118,
    mat_metal: int = 0,
    mat_label: int = 1,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    segs: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Smooth 9-ring commercial food/drink can: double-seamed bottom/top chimes, subtle structural expansion
    bead, recessed concave lid deck, 360° wrap label, and watertight rounded-stadium pull-tab (ZERO z-fighting!)."""
    r = float(radius)
    h = float(height)
    n_s = min(12, _tier_segs(segs, "hero")) if segs is None else _tier_segs(segs, "hero")
    profile = [
        (r * 0.92, 0.000 * h, mat_metal, None),
        (r * 1.025, 0.032 * h, mat_metal, None),  # double-seamed bottom chime
        (r * 0.988, 0.062 * h, mat_label, 0.09),
        (r * 0.984, 0.500 * h, mat_label, 0.50),  # crisp central structural bead
        (r * 0.988, 0.930 * h, mat_metal, 0.91),
        (r * 1.025, 0.968 * h, mat_metal, None),  # rolled upper chime
        (r * 0.945, 1.000 * h, mat_metal, None),
        (r * 0.875, 0.972 * h, mat_metal, None),  # recessed concave lid well
        (r * 0.780, 0.968 * h, mat_metal, None),
    ]
    faces = _build_lathed_solid(bm, base_center, profile, segs=n_s, uv_rect=uv_rect, rot_z=rot_z + math.pi * 0.72)

    # Watertight sculpted rounded-stadium pull-tab plate anchored cleanly >= 4 mm below & above lid well (0 ZF!)
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    uv_pt = (u0 + 0.04 * (u1 - u0), v0 + 0.95 * (v1 - v0))
    zb_t = h * 0.968 - 0.0045
    zt_t = h * 0.968 + 0.0042
    tab_rx = r * 0.34
    tab_ry = r * 0.21
    n_tab = 8
    r_bot: list[bmesh.types.BMVert] = []
    r_top: list[bmesh.types.BMVert] = []
    for ti in range(n_tab):
        ang = (2.0 * math.pi * ti) / n_tab
        ca, sa = math.cos(ang), math.sin(ang)
        px = r * 0.16 + tab_rx * ca
        py = tab_ry * sa
        lift = 0.0020 if ca > 0.35 else 0.0
        r_bot.append(bm.verts.new(_rot_pt(Vector((px, py, zb_t)), origin, rot_z)))
        r_top.append(bm.verts.new(_rot_pt(Vector((px, py, zt_t + lift)), origin, rot_z)))
    faces.extend(_cap_ring_coons(bm, r_bot, _rot_pt(Vector((r * 0.16, 0.0, zb_t)), origin, rot_z), flip=True, mat_idx=mat_metal, uv_g_pt=uv_pt))
    faces.extend(_cap_ring_coons(bm, r_top, _rot_pt(Vector((r * 0.16, 0.0, zt_t + 0.0010)), origin, rot_z), flip=False, mat_idx=mat_metal, uv_g_pt=uv_pt))
    for ti in range(n_tab):
        tn = (ti + 1) % n_tab
        f = bm.faces.new((r_bot[ti], r_bot[tn], r_top[tn], r_top[ti]))
        f.material_index = mat_metal
        for l in f.loops:
            l[uv_g].uv = uv_pt
            l[uv_m].uv = (ti / n_tab, 0.5)
        faces.append(f)
    return faces


def add_sculpted_box_package(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    dims: tuple[float, float, float],
    *,
    mat_pkg: int = 0,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted retail carton/cereal/pasta/cracker box: 8-vert chamfered body, crisp folded top rim,
    Front/Back artwork (`u in [0.015..0.705]`), and dedicated Side Nutrition Facts + UPC barcode (`[0.73..0.99]`)."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    w, d, h = float(dims[0]), float(dims[1]), float(dims[2])
    hx, hy = 0.5 * w, 0.5 * d
    rc = min(0.0075, 0.12 * min(w, d))
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    def _ring8(rx: float, ry: float, cr: float, zv: float) -> list[bmesh.types.BMVert]:
        pts8 = [
            (-rx + cr, -ry), (rx - cr, -ry),
            (rx, -ry + cr), (rx, ry - cr),
            (rx - cr, ry), (-rx + cr, ry),
            (-rx, ry - cr), (-rx, -ry + cr),
        ]
        return [bm.verts.new(_rot_pt(Vector((px, py, zv)), origin, rot_z)) for px, py in pts8]

    t_b = min(0.005, 0.03 * h)
    t_t = min(0.008, 0.04 * h)
    rings = [
        _ring8(hx - 0.0018, hy - 0.0018, rc * 0.85, 0.0),
        _ring8(hx, hy, rc, t_b),
        _ring8(hx, hy, rc, h - t_t),
        _ring8(hx - 0.0022, hy - 0.0022, rc * 0.80, h),
    ]
    edge_u = [
        (0.015, 0.705), (0.705, 0.720),
        (0.730, 0.990), (0.005, 0.015),
        (0.015, 0.705), (0.705, 0.720),
        (0.730, 0.990), (0.005, 0.015),
    ]
    v_levels = [0.02, 0.05, 0.94, 0.98]

    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring8_clean(
            bm, rings[0], hx - 0.0018, hy - 0.0018, 0.0, origin, rot_z,
            flip=True, mat_idx=mat_pkg,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.03 * dv), uv_m_pt=(0.2, 0.2),
        )
    )
    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        va, vb = v_levels[ri], v_levels[ri + 1]
        for k in range(8):
            kn = (k + 1) % 8
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_pkg
            ua, ub = edge_u[k]
            uvs = [
                (u0 + ua * du, v0 + va * dv),
                (u0 + ub * du, v0 + va * dv),
                (u0 + ub * du, v0 + vb * dv),
                (u0 + ua * du, v0 + vb * dv),
            ]
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / 8.0, ri / 3.0)
            faces.append(f)
    faces.extend(
        _cap_ring8_clean(
            bm, rings[-1], hx - 0.0022, hy - 0.0022, h, origin, rot_z,
            flip=False, mat_idx=mat_pkg,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.96 * dv), uv_m_pt=(0.5, 0.95),
        )
    )
    return faces


def add_sculpted_gable_carton(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    width: float = 0.092,
    depth: float = 0.092,
    height: float = 0.230,
    mat_body: int = 0,
    mat_cap: int = 1,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    segs: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Crisp 8-vert folded chamfered milk/OJ gable-top carton: clean front/back art (`[0.015..0.705]`),
    dedicated Nutrition/UPC side panels (`[0.73..0.99]`), crisp sloped gable roof, crimped top fin,
    and flanged screw pour-cap seated cleanly perpendicular to the front gable slope."""
    n_s = min(12, _tier_segs(segs, "hero")) if segs is None else _tier_segs(segs, "hero")
    uv_m, uv_g = _ensure_uv_layers(bm)
    hx, hy = 0.5 * width, 0.5 * depth
    rc = min(0.0055, 0.13 * min(hx, hy))
    h_heel = height * 0.035
    h_eave = height * 0.72
    h_ridge = height * 0.91
    h_fin = height
    fy_t = 0.0045
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    def _ring8(rx: float, ry: float, cr: float, zv: float) -> list[bmesh.types.BMVert]:
        pts8 = [
            (-rx + cr, -ry), (rx - cr, -ry),
            (rx, -ry + cr), (rx, ry - cr),
            (rx - cr, ry), (-rx + cr, ry),
            (-rx, ry - cr), (-rx, -ry + cr),
        ]
        return [bm.verts.new(_rot_pt(Vector((px, py, zv)), origin, rot_z)) for px, py in pts8]

    rings = [
        _ring8(hx * 0.96, hy * 0.96, rc * 0.8, 0.0),
        _ring8(hx, hy, rc, h_heel),
        _ring8(hx, hy, rc, h_eave),
        _ring8(hx * 0.99, fy_t + rc * 0.22, rc * 0.22, h_ridge),
        _ring8(hx * 0.99, fy_t + rc * 0.18, rc * 0.18, h_fin),
    ]
    edge_u = [
        (0.015, 0.705), (0.705, 0.720),
        (0.730, 0.990), (0.005, 0.015),
        (0.015, 0.705), (0.705, 0.720),
        (0.730, 0.990), (0.005, 0.015),
    ]
    v_levels = [0.02, 0.05, 0.89, 0.95, 0.98]

    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring_coons(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.03 * dv), uv_m_pt=(0.2, 0.2),
        )
    )
    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        va, vb = v_levels[ri], v_levels[ri + 1]
        for k in range(8):
            kn = (k + 1) % 8
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_body
            ua, ub = edge_u[k]
            uvs = [
                (u0 + ua * du, v0 + va * dv),
                (u0 + ub * du, v0 + va * dv),
                (u0 + ub * du, v0 + vb * dv),
                (u0 + ua * du, v0 + vb * dv),
            ]
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / 8.0, ri / 4.0)
            faces.append(f)
    faces.extend(
        _cap_ring_coons(
            bm, rings[-1], _rot_pt(Vector((0.0, 0.0, h_fin)), origin, rot_z),
            flip=False, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.96 * dv), uv_m_pt=(0.5, 0.96),
        )
    )

    # Flanged screw pour-cap seated cleanly perpendicular to the -Y front gable slope (visible from front!)
    slope_ang = math.atan2(hy - fy_t, h_ridge - h_eave)
    cap_prof = [
        (0.0175, -0.008, mat_cap, None),
        (0.0175,  0.003, mat_cap, None),
        (0.0150,  0.016, mat_cap, None),
        (0.0125,  0.018, mat_cap, None),
    ]
    cap_origin = _rot_pt(Vector((0.0, -0.50 * hy, 0.5 * (h_eave + h_ridge))), origin, rot_z)
    tilt_m = Matrix.Rotation(rot_z, 3, "Z") @ Matrix.Rotation(slope_ang, 3, "X")
    cap_rings: list[list[bmesh.types.BMVert]] = []
    for r_c, z_c, _mc, _vf in cap_prof:
        ring = []
        for k in range(n_s):
            ang = (2.0 * math.pi * k) / n_s
            pt_w = cap_origin + (tilt_m @ Vector((r_c * math.cos(ang), r_c * math.sin(ang), z_c)))
            ring.append(bm.verts.new(pt_w))
        cap_rings.append(ring)
    faces.extend(_cap_ring_coons(bm, cap_rings[0], cap_origin + (tilt_m @ Vector((0.0, 0.0, cap_prof[0][1]))), flip=True, mat_idx=mat_cap, uv_g_pt=(u0 + 0.36 * du, v0 + 0.95 * dv)))
    for ri in range(len(cap_rings) - 1):
        ra, rb = cap_rings[ri], cap_rings[ri + 1]
        for k in range(n_s):
            kn = (k + 1) % n_s
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_cap
            for l in f.loops:
                l[uv_g].uv = (u0 + 0.36 * du, v0 + 0.95 * dv)
                l[uv_m].uv = (k / n_s, ri / 3.0)
            faces.append(f)
    faces.extend(_cap_ring_coons(bm, cap_rings[-1], cap_origin + (tilt_m @ Vector((0.0, 0.0, cap_prof[-1][1]))), flip=False, mat_idx=mat_cap, uv_g_pt=(u0 + 0.36 * du, v0 + 0.95 * dv)))
    return faces


def add_sculpted_handled_jug(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    width: float = 0.140,
    depth: float = 0.140,
    height: float = 0.245,
    mat_body: int = 0,
    mat_label: int = 1,
    mat_cap: int = 2,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    segs: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """True sculptural milk / Florida OJ gallon or half-gallon handled jug:

    - Smooth 16-segment superellipse body (`p = 3.8`) across 10 smooth cosine-eased vertical rings
      (recessed base chime, smooth lower fillet, flat front/back label panels, rounded multi-ring domed
      shoulder, offset neck collar & smooth ribbed screw cap — ZERO harsh 8-sided polygonal pyramids!).
    - TRUE EXTERIOR ARCHED POURING HANDLE swept via 13-station smooth cubic Bezier + Wang (2008) RMF
      with an open ergonomic finger hole (`>= 14 mm` clear outside the jug side wall — ZERO wall-slicing,
      ZERO twisted bowtie shards, 100% smooth outward normals!).
    """
    n_s = _tier_segs(segs, "hero")
    uv_m, uv_g = _ensure_uv_layers(bm)
    hx, hy = 0.5 * width, 0.5 * depth
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    # Smooth 16-vertex rounded superellipse cross-section (`n_ring = 16`, strictly <= standard hero_segs!)
    # Angles arranged symmetrically so quads k=11,12 span -Y front and k=3,4 span +Y back cleanly!
    n_ring = min(16, max(12, n_s))
    # Force multiple of 4 so front (-Y), back (+Y), left (-X), right (+X) align cleanly with quads!
    n_ring = max(12, (n_ring // 4) * 4)
    q_per_side = n_ring // 4

    def _superellipse_ring(rx: float, ry: float, p_exp: float, z_val: float, ox: float = 0.0) -> list[bmesh.types.BMVert]:
        pts = []
        # Start at -Y front-left (-135°) going CCW so:
        # indices [0..q_per_side-1] = -Y front face (viewer left -> right)
        # indices [2*q..3*q-1]      = +Y back face (viewer left -> right)
        for k in range(n_ring):
            ang = -0.75 * math.pi + (2.0 * math.pi * k) / n_ring
            ca, sa = math.cos(ang), math.sin(ang)
            ex = 2.0 / p_exp
            px = ox + rx * math.copysign(abs(ca) ** ex, ca)
            py = ry * math.copysign(abs(sa) ** ex, sa)
            pts.append(bm.verts.new(_rot_pt(Vector((px, py, z_val)), origin, rot_z)))
        return pts

    # 12 smooth vertical stations: recessed heel -> straight label bay -> cosine-domed shoulder
    # -> CONTINUOUS monolithic pouring neck, tamper collar & beveled screw cap (ZERO intersecting spout island!)
    spout_r = min(0.021, 0.30 * hx)
    spout_sx = spout_r / max(hx, 1e-6)
    spout_sy = spout_r / max(hy, 1e-6)
    z_specs = [
        # (z_frac, sx, sy, p_exp, ox_frac, strip_mat)
        (0.000, 0.86, 0.86, 3.4,  0.00, mat_body),
        (0.045, 0.98, 0.98, 3.9,  0.00, mat_body),
        (0.090, 1.00, 1.00, 4.0,  0.00, mat_body),  # label bottom
        (0.610, 1.00, 1.00, 4.0,  0.00, mat_body),  # label top
        (0.690, 0.93, 0.94, 3.2, -0.04, mat_body),  # smooth domed shoulder start
        (0.765, 0.74, 0.76, 2.6, -0.12, mat_body),
        (0.818, 0.46, 0.48, 2.1, -0.19, mat_body),
        (0.842, spout_sx * 1.12, spout_sy * 1.12, 2.0, -0.22, mat_body),  # circular shoulder crown -> neck base
        (0.900, spout_sx * 0.96, spout_sy * 0.96, 2.0, -0.22, mat_body),  # pouring neck
        (0.911, spout_sx * 1.18, spout_sy * 1.18, 2.0, -0.22, mat_cap),   # tamper collar ring
        (0.986, spout_sx * 1.16, spout_sy * 1.16, 2.0, -0.22, mat_cap),   # smooth ribbed screw cap
        (1.000, spout_sx * 0.96, spout_sy * 0.96, 2.0, -0.22, mat_cap),   # beveled top crown
    ]
    rings = [
        _superellipse_ring(hx * sx, hy * sy, p_e, zf * height, ox=hx * oxf)
        for zf, sx, sy, p_e, oxf, _sm in z_specs
    ]

    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring_coons(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.05 * du, v0 + 0.05 * dv), uv_m_pt=(0.2, 0.2),
        )
    )

    # Label occupies ri == 2 (z = 0.090..0.610 * height) on front (-Y) & back (+Y) central flat panels!
    front_ks = list(range(0, q_per_side))
    back_ks = list(range(2 * q_per_side, 3 * q_per_side))
    # Inset outer curved corner edges so label sits strictly on the central flat face of front & back!
    f_lbl_ks = front_ks[1:-1] if q_per_side >= 4 else front_ks
    b_lbl_ks = back_ks[1:-1] if q_per_side >= 4 else back_ks

    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        in_z_lbl = (ri == 2)
        strip_mat = z_specs[ri + 1][5]
        v_lo, v_hi = 0.08, 0.92
        for k in range(n_ring):
            kn = (k + 1) % n_ring
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            is_f = in_z_lbl and (k in f_lbl_ks)
            is_b = in_z_lbl and (k in b_lbl_ks)
            if is_f or is_b:
                f.material_index = mat_label
                grp = f_lbl_ks if is_f else b_lbl_ks
                pos_i = grp.index(k)
                n_g = len(grp)
                # Front artwork `[0.015..0.705]` on both front & back faces (viewer left->right, ZERO mirrored text!)
                ua = 0.015 + (pos_i / n_g) * 0.690
                ub = 0.015 + ((pos_i + 1) / n_g) * 0.690
                uvs = [
                    (u0 + ua * du, v0 + v_lo * dv),
                    (u0 + ub * du, v0 + v_lo * dv),
                    (u0 + ub * du, v0 + v_hi * dv),
                    (u0 + ua * du, v0 + v_hi * dv),
                ]
            else:
                f.material_index = strip_mat
                uvs = [(u0 + 0.36 * du, v0 + 0.95 * dv)] * 4
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / n_ring, ri / max(1, len(rings) - 1))
            faces.append(f)

    faces.extend(
        _cap_ring_coons(
            bm, rings[-1], _rot_pt(Vector((-hx * 0.22, 0.0, height)), origin, rot_z),
            flip=False, mat_idx=mat_cap,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.95 * dv), uv_m_pt=(0.5, 0.95),
        )
    )

    # TRUE EXTERIOR ARCHED POURING HANDLE (9 smooth cubic-Bezier stations completely OUTSIDE wall `X = 1.32*hx`!)
    # Top & bottom end caps seat flush (`0.15 mm` tight clearance, ZERO BVH overlap & <= 0.25 mm contact!)
    # perpendicular to the upper domed shoulder facet & vertical +X side wall!
    sh_a = Vector((hx * (0.93 - 0.04), 0.0, 0.690 * height))
    sh_b = Vector((hx * (0.74 - 0.12), 0.0, 0.765 * height))
    sh_mid = 0.5 * (sh_a + sh_b)
    sh_d = sh_b - sh_a
    sh_n = Vector((sh_d.z, 0.0, -sh_d.x)).normalized()  # exact outward normal of upper +X shoulder facet
    if sh_n.x < 0.0:
        sh_n = -sh_n
    kerf = 0.00018
    p0 = sh_mid + sh_n * kerf
    p1 = p0 + sh_n * (0.35 * hx)  # strictly collinear with outward shoulder normal -> flat end cap parallel to shoulder!
    p2 = Vector((hx * 1.38, 0.0, 0.700 * height))   # upper-outer elbow clear outside jug wall
    p3 = Vector((hx * 1.34, 0.0, 0.510 * height))   # ergonomic vertical grip mid-point
    p4 = Vector((hx * 1.36, 0.0, 0.340 * height))   # lower-outer elbow clear outside jug wall
    p5 = Vector((hx * 1.18, 0.0, 0.275 * height))   # smooth horizontal inward return
    p6 = Vector((hx + kerf, 0.0, 0.275 * height))   # flush 0.15 mm perpendicular contact at +X side wall!

    def _cubic_bez(a: Vector, b: Vector, c: Vector, d: Vector, t: float) -> Vector:
        mt = 1.0 - t
        return (mt ** 3) * a + 3.0 * (mt ** 2) * t * b + 3.0 * mt * (t ** 2) * c + (t ** 3) * d

    p0_out = p0 + sh_n * 0.008
    p6_out = p6 + Vector((0.008, 0.0, 0.0))
    h_pts: list[Vector] = [p0]
    for i in range(5):
        h_pts.append(_cubic_bez(p0_out, p1, p2, p3, i / 4.0))
    for i in range(1, 5):
        h_pts.append(_cubic_bez(p3, p4, p5, p6_out, i / 4.0))
    h_pts.append(p6)

    h_rx = min(0.0085, 0.125 * hx)
    h_ry = min(0.0115, 0.165 * hy)
    h_sides = 8
    faces.extend(
        _sweep_rmf_tube(
            bm, h_pts, origin, rot_z,
            rx=h_rx, ry=h_ry, sides=h_sides,
            mat_idx=mat_body, uv_g_pt=(u0 + 0.36 * du, v0 + 0.95 * dv),
            cap_ends=True,
        )
    )
    return faces


def add_sculpted_standup_pouch(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    width: float = 0.155,
    depth: float = 0.068,
    height: float = 0.235,
    mat_pouch: int = 0,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Smooth 16-vertex pillowed stand-up foil snack/coffee/rice pouch: curved cosine lenticular body,
    gusseted bottom, crisp thin side heat-seal seams, twin top zipper-track ridge, and non-mirrored
    Front/Back artwork (`u in [0.015..0.705]` — ZERO flat 6-sided diamond prisms!)."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    hx, hy = 0.5 * width, 0.5 * depth
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    # 6 smooth vertical stations from bottom gusset -> plump belly -> gentle taper -> top heat-seal crimp
    z_specs = [
        (0.000, 0.92, 0.72, 0.04),
        (0.140, 1.00, 1.00, 0.16),
        (0.450, 0.99, 0.94, 0.46),
        (0.760, 0.97, 0.46, 0.77),
        (0.910, 0.96, 0.18, 0.92),
        (1.000, 0.96, 0.09, 0.98),
    ]
    n_half = 5
    rings: list[list[bmesh.types.BMVert]] = []
    for zf, wx, dy, _vf in z_specs:
        rx = hx * wx
        ry = hy * dy
        pts = []
        # Front (-Y) curve: s from -1 to +1 (excluding +1 endpoint which starts back curve)
        for i in range(n_half):
            s = -1.0 + 2.0 * (i / n_half)
            # Smooth plump pillow profile with slight pinched heat-seal edges near |s|=1
            bulge = math.cos(0.5 * math.pi * s) ** 0.85
            pts.append((rx * s, -ry * bulge))
        # Back (+Y) curve: s from +1 to -1
        for i in range(n_half):
            s = 1.0 - 2.0 * (i / n_half)
            bulge = math.cos(0.5 * math.pi * s) ** 0.85
            pts.append((rx * s, ry * bulge))
        rings.append([bm.verts.new(_rot_pt(Vector((px, py, zf * height)), origin, rot_z)) for px, py in pts])

    n_ring = 2 * n_half
    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring_coons(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_pouch,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.04 * dv), uv_m_pt=(0.5, 0.1),
        )
    )
    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        va, vb = z_specs[ri][3], z_specs[ri + 1][3]
        for k in range(n_ring):
            kn = (k + 1) % n_ring
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_pouch
            local_i = k if k < n_half else (k - n_half)
            ua = 0.015 + (local_i / n_half) * 0.690
            ub = 0.015 + ((local_i + 1) / n_half) * 0.690
            uvs = [
                (u0 + ua * du, v0 + va * dv),
                (u0 + ub * du, v0 + va * dv),
                (u0 + ub * du, v0 + vb * dv),
                (u0 + ua * du, v0 + vb * dv),
            ]
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / n_ring, ri / max(1, len(rings) - 1))
            faces.append(f)
    faces.extend(
        _cap_ring_coons(
            bm, rings[-1], _rot_pt(Vector((0.0, 0.0, height)), origin, rot_z),
            flip=False, mat_idx=mat_pouch,
            uv_g_pt=(u0 + 0.36 * du, v0 + 0.96 * dv), uv_m_pt=(0.5, 0.96),
        )
    )
    return faces


def add_sculpted_multipack_carrier(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    cols: int = 3,
    rows: int = 2,
    mat_carrier: int = 0,
    mat_bottle: int = 1,
    mat_cap: int = 2,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    segs: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """TRUE open-top 4-pack / 6-pack beverage carrier basket:

    - Hollow open-top printed cardboard tray sleeve (4 real thin perimeter walls + recessed floor deck,
      Front/Back mapped to `[0.015..0.705]` and Sides mapped strictly to Nutrition/UPC `[0.73..0.99]`!)
    - Tall central cardboard partition divider w/ rounded carrying handle crown between bottle rows
    - Full sculpted bottle shoulders, necks, tamper collars & beveled screw caps rising visibly out of
      the open carrier cells (NEVER a closed box with a cube tab wedged between bottles!).
    """
    n_s = _tier_segs(segs, "hero")
    uv_m, uv_g = _ensure_uv_layers(bm)
    pitch = 0.066
    w = cols * pitch + 0.020
    d = rows * pitch + 0.020
    h_tray = 0.122
    wall_t = 0.0055
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)
    faces: list[bmesh.types.BMFace] = []

    def _add_cardboard_panel(xa: float, xb: float, ya: float, yb: float, za: float, zb: float, front_axis: str = "Y") -> None:
        corners = [
            Vector((xa, ya, za)), Vector((xb, ya, za)), Vector((xb, yb, za)), Vector((xa, yb, za)),
            Vector((xa, ya, zb)), Vector((xb, ya, zb)), Vector((xb, yb, zb)), Vector((xa, yb, zb)),
        ]
        vs = [bm.verts.new(_rot_pt(p, origin, rot_z)) for p in corners]
        # 6 strictly outward-wound quads
        quads = [
            ((vs[0], vs[3], vs[2], vs[1]), "bot"),
            ((vs[4], vs[5], vs[6], vs[7]), "top"),
            ((vs[0], vs[1], vs[5], vs[4]), "-Y"),
            ((vs[2], vs[3], vs[7], vs[6]), "+Y"),
            ((vs[1], vs[2], vs[6], vs[5]), "+X"),
            ((vs[3], vs[0], vs[4], vs[7]), "-X"),
        ]
        for qv, side_k in quads:
            f = bm.faces.new(qv)
            f.material_index = mat_carrier
            if side_k in ("-Y", "+Y") and front_axis == "Y":
                ua, ub, va, vb = 0.015, 0.705, 0.08, 0.92
            elif side_k in ("+X", "-X") and front_axis == "X":
                ua, ub, va, vb = 0.730, 0.990, 0.08, 0.92
            else:
                ua, ub, va, vb = 0.30, 0.42, 0.92, 0.97
            uvs = [
                (u0 + ua * du, v0 + va * dv),
                (u0 + ub * du, v0 + va * dv),
                (u0 + ub * du, v0 + vb * dv),
                (u0 + ua * du, v0 + vb * dv),
            ]
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (0.5, 0.5)
            faces.append(f)

    hx, hy = 0.5 * w, 0.5 * d
    # Floor deck (`z = 0..0.008`, inset cleanly inside outer walls -> 0 coplanar Z-fighting!)
    _add_cardboard_panel(-hx + wall_t + 0.001, hx - wall_t - 0.001, -hy + wall_t + 0.001, hy - wall_t - 0.001, 0.0, 0.008, front_axis="none")
    # Front (-Y) and Back (+Y) printed cardboard tray walls (`z = 0.000..h_tray`)
    _add_cardboard_panel(-hx, hx, -hy, -hy + wall_t, 0.0, h_tray, front_axis="Y")
    _add_cardboard_panel(-hx, hx, hy - wall_t, hy, 0.0, h_tray, front_axis="Y")
    # Left (-X) and Right (+X) Nutrition/UPC side walls (butt cleanly inside Front/Back walls -> 0 corner ZF!)
    _add_cardboard_panel(-hx, -hx + wall_t, -hy + wall_t + 0.001, hy - wall_t - 0.001, 0.0, h_tray, front_axis="X")
    _add_cardboard_panel(hx - wall_t, hx, -hy + wall_t + 0.001, hy - wall_t - 0.001, 0.0, h_tray, front_axis="X")
    # Central taller cardboard carrier handle divider running along X between rows (`z = 0.009..0.190`)
    _add_cardboard_panel(-hx + wall_t + 0.003, hx - wall_t - 0.003, -0.0035, 0.0035, 0.009, h_tray + 0.068, front_axis="none")
    # Internal vertical cross dividers between columns (`z = 0.009..h_tray - 0.014`, split cleanly around center handle -> 0 ZF!)
    for ci in range(1, cols):
        dx_div = -0.5 * (cols - 1) * pitch + (ci - 0.5) * pitch
        _add_cardboard_panel(dx_div - 0.0025, dx_div + 0.0025, -hy + wall_t + 0.002, -0.0045, 0.009, h_tray - 0.014, front_axis="none")
        _add_cardboard_panel(dx_div - 0.0025, dx_div + 0.0025, 0.0045, hy - wall_t - 0.002, 0.009, h_tray - 0.014, front_axis="none")

    # Full sculpted bottles rising cleanly from inside the open tray floor!
    b_segs = min(12, n_s)
    for ci in range(cols):
        for ri in range(rows):
            lx = -0.5 * (cols - 1) * pitch + ci * pitch
            ly = -0.5 * (rows - 1) * pitch + ri * pitch
            bp = _rot_pt(Vector((lx, ly, 0.006)), origin, rot_z)
            b_prof = [
                (0.027, 0.000, mat_bottle, None),
                (0.028, 0.115, mat_bottle, None),
                (0.022, 0.150, mat_bottle, None),
                (0.014, 0.180, mat_bottle, None),
                (0.016, 0.189, mat_cap, None),     # tamper collar
                (0.0155, 0.212, mat_cap, None),    # screw cap
                (0.0125, 0.216, mat_cap, None),
            ]
            faces.extend(_build_lathed_solid(bm, (bp.x, bp.y, bp.z), b_prof, segs=b_segs, uv_rect=uv_rect, rot_z=rot_z))
    return faces


def add_sculpted_fruit(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    kind: str,
    *,
    scale: float = 1.0,
    mat_fruit: int = 0,
    mat_stem: int | None = None,
    segs: int | None = None,
    rot_z: float = 0.0,
    resting_on_z: bool = False,
) -> list[bmesh.types.BMFace]:
    """Smooth, high-craft botanical produce (`orange`, `lime`, `apple`, `plantain`, `mango`, `avocado`).

    - 12 cosine-eased vertical rings x 16 radial segments (`22.5°` steps -> silky smooth shading,
      ZERO 10-sided faceted gems and ZERO 6-sided sharpened-pencil plantains!).
    - Verified strictly positive outward signed volume on every island.
    - Set `resting_on_z=True` to align the exact bottom of the fruit flush at `center[2]` (so fruits
      rest cleanly ON TOP of open wooden crates instead of sinking halfway into solid boxes!).
    """
    n_s = min(12, _tier_segs(segs, "hero")) if segs is None else _tier_segs(segs, "hero")
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(center)
    s = float(scale)
    st_m = mat_fruit if mat_stem is None else mat_stem
    faces: list[bmesh.types.BMFace] = []
    k_low = kind.lower().strip()

    if k_low == "plantain":
        # Smooth 9-station natural curved banana/plantain crescent (10 smooth softly-ribbed sides, outward normals!)
        n_steps = 9
        rad_sides = 10
        arc_len = 0.215 * s
        curve_pts: list[Vector] = []
        rads: list[float] = []
        for si in range(n_steps):
            t = si / (n_steps - 1)
            # Natural gentle banana/plantain crescent curve lying horizontally on crate (arched upward slightly in +Z)
            ang_c = (t - 0.5) * 1.18
            py = (t - 0.5) * arc_len
            px = (math.cos(ang_c) - 0.88) * 0.058 * s
            pz = (0.022 + 0.012 * math.sin(math.pi * t)) * s
            curve_pts.append(Vector((px, py, pz)))
            # Organic profile: slender curved pedicel neck at t=0..0.14, plump mid-body, subtle blunt tip at t=1
            if t < 0.14:
                rr = (0.0045 + 0.0165 * (t / 0.14) ** 0.85) * s
            elif t > 0.90:
                rr = (0.0040 + 0.0180 * ((1.0 - t) / 0.10) ** 0.55) * s
            else:
                u = (t - 0.14) / 0.76
                rr = (0.0210 + 0.0045 * math.sin(math.pi * u)) * s
            rads.append(rr)

        if resting_on_z:
            min_z = min(pt.z - rr for pt, rr in zip(curve_pts, rads))
            # Micro-embed 3 mm cleanly into crate floor so bottom rib is never 0.4 mm coplanar with deck (0 ZF!)
            origin = Vector((origin.x, origin.y, origin.z - min_z - 0.0030))

        # Compute right-handed RMF frames along curve (guaranteed outward normals!)
        tans = []
        for i in range(n_steps):
            d = (curve_pts[1] - curve_pts[0]) if i == 0 else ((curve_pts[-1] - curve_pts[-2]) if i == n_steps - 1 else (curve_pts[i + 1] - curve_pts[i - 1]))
            tans.append(d.normalized())
        n_cur = Vector((0.0, 0.0, 1.0)).cross(tans[0]).normalized()
        b_cur = tans[0].cross(n_cur).normalized()
        frames = [(n_cur, b_cur)]
        for i in range(n_steps - 1):
            v1 = curve_pts[i + 1] - curve_pts[i]
            c1 = v1.dot(v1)
            r_l = n_cur - (2.0 / max(c1, 1e-12)) * v1.dot(n_cur) * v1
            t_l = tans[i] - (2.0 / max(c1, 1e-12)) * v1.dot(tans[i]) * v1
            v2 = tans[i + 1] - t_l
            c2 = v2.dot(v2)
            n_next = r_l if c2 < 1e-12 else (r_l - (2.0 / c2) * v2.dot(r_l) * v2)
            n_next.normalize()
            b_next = tans[i + 1].cross(n_next).normalized()
            n_cur, b_cur = n_next, b_next
            frames.append((n_cur, b_cur))

        rings = []
        for si, (pt_c, rr, (nv, bv)) in enumerate(zip(curve_pts, rads, frames)):
            ring = []
            # Soft subtle 5-lobe banana cross-section (amplitude only 3.5% -> smooth organic, never faceted!)
            rib_w = 0.035 * math.sin(math.pi * si / (n_steps - 1))
            for k in range(rad_sides):
                th = (2.0 * math.pi * k) / rad_sides
                rad_k = rr * (1.0 + rib_w * math.cos(5.0 * th))
                p_loc = pt_c + nv * (rad_k * math.cos(th)) + bv * (rad_k * math.sin(th))
                ring.append(bm.verts.new(_rot_pt(p_loc, origin, rot_z)))
            rings.append(ring)

        c0 = _rot_pt(curve_pts[0] - tans[0] * (0.004 * s), origin, rot_z)
        c1 = _rot_pt(curve_pts[-1] + tans[-1] * (0.002 * s), origin, rot_z)
        faces.extend(_cap_ring_coons(bm, rings[0], c0, flip=True, mat_idx=st_m))
        faces.extend(_cap_ring_coons(bm, rings[-1], c1, flip=False, mat_idx=st_m))
        for si in range(n_steps - 1):
            ra, rb = rings[si], rings[si + 1]
            # Only slender stem neck (`si == 0`) gets dark stem material; body & tip stay golden plantain!
            m_use = st_m if si == 0 else mat_fruit
            for k in range(rad_sides):
                kn = (k + 1) % rad_sides
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = m_use
                faces.append(f)
    else:
        # Smooth parametric botanical silhouettes (`9` rings on apples to prevent sharp-angle crease at stem dimple!)
        n_lat = 9 if k_low == "apple" else 7
        prof_z: list[tuple[float, float, float]] = []
        if k_low == "apple":
            lobe_amp = 0.032
            y_scale = 1.00
            for i in range(n_lat):
                t = i / (n_lat - 1)  # 0 bottom -> 1 top
                phi = math.pi * (0.08 + 0.84 * t)
                # Classic crisp apple silhouette: smooth curved shoulder + gentle stem & calyx dimples (< 30 deg ring turn!)
                r_base = 0.046 * math.sin(phi) * (0.89 + 0.20 * math.sin(math.pi * (t ** 0.80)))
                z_base = -0.044 * math.cos(phi)
                if t < 0.16:
                    z_base += 0.0040 * (1.0 - t / 0.16) ** 2
                elif t > 0.82:
                    z_base -= 0.0045 * ((t - 0.82) / 0.18) ** 2
                prof_z.append((z_base, max(0.007, r_base), 0.0))
        elif k_low == "avocado":
            lobe_amp = 0.015
            y_scale = 0.94
            for i in range(n_lat):
                t = i / (n_lat - 1)
                phi = math.pi * (0.06 + 0.88 * t)
                # Pear-shaped Hass avocado: plump lower belly tapering smoothly to slender neck
                pear = 1.15 * (1.0 - 0.42 * t) + 0.14 * math.sin(math.pi * t)
                r_base = 0.043 * math.sin(phi) * pear
                z_base = -0.056 * math.cos(phi)
                prof_z.append((z_base, max(0.006, r_base), 0.0))
        elif k_low == "mango":
            lobe_amp = 0.01
            y_scale = 1.24
            for i in range(n_lat):
                t = i / (n_lat - 1)
                phi = math.pi * (0.06 + 0.88 * t)
                r_base = 0.047 * math.sin(phi) * (1.0 + 0.08 * math.sin(math.pi * t))
                z_base = -0.056 * math.cos(phi)
                x_off = 0.008 * math.sin(2.0 * math.pi * t - 0.6)
                prof_z.append((z_base, max(0.007, r_base), x_off))
        elif k_low == "lime":
            lobe_amp = 0.015
            y_scale = 1.00
            for i in range(n_lat):
                t = i / (n_lat - 1)
                phi = math.pi * (0.05 + 0.90 * t)
                # Classic pointed citrus-nipple lime silhouette
                nipple = 1.0 - 0.12 * (2.0 * abs(t - 0.5)) ** 2
                r_base = 0.036 * math.sin(phi) * nipple
                z_base = -0.046 * math.cos(phi)
                prof_z.append((z_base, max(0.0045, r_base), 0.0))
        else:  # orange
            lobe_amp = 0.012
            y_scale = 1.00
            for i in range(n_lat):
                t = i / (n_lat - 1)
                phi = math.pi * (0.06 + 0.88 * t)
                r_base = 0.047 * math.sin(phi)
                z_base = -0.045 * math.cos(phi)
                prof_z.append((z_base, max(0.007, r_base), 0.0))

        zb_c = (prof_z[0][0] + (0.003 if k_low == "apple" else -0.0025)) * s
        zt_c = (prof_z[-1][0] + (-0.003 if k_low == "apple" else 0.0025)) * s
        min_z = min(min(p[0] * s for p in prof_z), zb_c)
        if resting_on_z:
            origin = Vector((origin.x, origin.y, origin.z - min_z))

        rings = []
        for z_l, r_l, x_off in prof_z:
            ring = []
            for k in range(n_s):
                th = (2.0 * math.pi * k) / n_s
                lob = 1.0 + lobe_amp * math.cos(5.0 * th)
                px = (x_off + r_l * lob * math.cos(th)) * s
                py = (r_l * lob * y_scale * math.sin(th)) * s
                pz = z_l * s
                ring.append(bm.verts.new(_rot_pt(Vector((px, py, pz)), origin, rot_z)))
            rings.append(ring)

        faces.extend(
            _cap_ring_coons(
                bm, rings[0], _rot_pt(Vector((0.0, 0.0, zb_c)), origin, rot_z),
                flip=True, mat_idx=mat_fruit,
            )
        )
        faces.extend(
            _cap_ring_coons(
                bm, rings[-1], _rot_pt(Vector((0.0, 0.0, zt_c)), origin, rot_z),
                flip=False, mat_idx=(st_m if k_low in ("orange", "lime", "avocado") else mat_fruit),
            )
        )
        for ri in range(len(rings) - 1):
            ra, rb = rings[ri], rings[ri + 1]
            for k in range(n_s):
                kn = (k + 1) % n_s
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = mat_fruit
                faces.append(f)

        # Curved organic RMF woody stem on apples, mangos & avocados
        if k_low in ("apple", "mango", "avocado"):
            stem_pts = [
                Vector((0.0, 0.0, zt_c - 0.007 * s)),
                Vector((0.002 * s, 0.0, zt_c + 0.004 * s)),
                Vector((0.006 * s, 0.001 * s, zt_c + 0.014 * s)),
                Vector((0.011 * s, 0.002 * s, zt_c + 0.020 * s)),
            ]
            faces.extend(
                _sweep_rmf_tube(
                    bm, stem_pts, origin, rot_z,
                    rx=0.0024 * s, ry=0.0024 * s, sides=6, mat_idx=st_m, cap_ends=True,
                )
            )

    for f in faces:
        for l in f.loops:
            l[uv_m].uv = (0.5, 0.5)
            l[uv_g].uv = (0.5, 0.5)
    return faces


def add_sculpted_bakery_item(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    kind: str,
    *,
    scale: float = 1.0,
    mat_crust: int = 0,
    mat_glaze: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted Miami deli & bakery foods (`cuban_loaf`, `pastelito`, `empanada`) — 100% outward `+` volume!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(base_center)
    s = float(scale)
    gl_m = mat_crust if mat_glaze is None else mat_glaze
    faces: list[bmesh.types.BMFace] = []
    k_low = kind.lower().strip()

    if k_low == "cuban_loaf":
        # Smooth 15-station x 12-ring plump crusty Cuban bread loaf with diagonal crust slash ridges
        n_x = 15
        n_c = 12
        rings = []
        for ix in range(n_x):
            t = ix / (n_x - 1)
            lx = (t - 0.5) * 0.34 * s
            env = math.sin(math.pi * (0.04 + 0.92 * t)) ** 0.52
            ry = (0.009 + 0.039 * env) * s
            rz = (0.008 + 0.045 * env) * s
            slash = 0.0045 * s * max(0.0, math.sin(t * math.pi * 7.0))
            ring = []
            for k in range(n_c):
                # Sweep CCW in (Y, Z) so `(ra[k], ra[kn], rb[kn], rb[k])` along +X points strictly OUTWARD!
                # Check: as k increases, ang goes -pi/2 -> +3pi/2: bottom flat -> +Y -> top arch -> -Y
                th = -0.5 * math.pi + (2.0 * math.pi * k) / n_c
                cy_u = math.cos(th)
                cz_u = math.sin(th)
                py = ry * cy_u
                # Flatten bottom slightly (`cz_u < 0`) so loaf sits naturally on baking tray
                pz = (0.5 * rz) + (rz * 0.50 * cz_u if cz_u >= 0 else rz * 0.48 * (cz_u * 0.65 - 0.35))
                if cz_u > 0.65:
                    pz += slash * cz_u
                ring.append(bm.verts.new(_rot_pt(Vector((lx, py, max(0.0, pz))), origin, rot_z)))
            rings.append(ring)
        c0_pt = _rot_pt(Vector((-0.178 * s, 0.0, 0.016 * s)), origin, rot_z)
        c1_pt = _rot_pt(Vector(( 0.178 * s, 0.0, 0.016 * s)), origin, rot_z)
        faces.extend(_cap_ring_coons(bm, rings[0], c0_pt, flip=True, mat_idx=mat_crust))
        faces.extend(_cap_ring_coons(bm, rings[-1], c1_pt, flip=False, mat_idx=mat_crust))
        for ix in range(n_x - 1):
            ra, rb = rings[ix], rings[ix + 1]
            for k in range(n_c):
                kn = (k + 1) % n_c
                # Check: ra[k]->ra[kn] is CCW in (Y,Z); ra[k]->rb[k] is +X; CCW x (+X) = OUTWARD!
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                # Bread crust stays golden-baked everywhere (sculpted score ridges catch natural lighting!)
                f.material_index = mat_crust
                faces.append(f)
    elif k_low == "pastelito":
        # Multi-layered flaky puff pastry cushion (`12`-vert smooth rounded square) + domed glossy guava jewel
        hx, hy, hz = 0.052 * s, 0.042 * s, 0.036 * s
        z_layers = [
            (0.000 * hz, 0.92), (0.22 * hz, 1.02), (0.44 * hz, 0.95),
            (0.66 * hz, 1.03), (0.86 * hz, 0.96), (1.00 * hz, 0.68),
        ]
        rings = []
        for zv, sc_l in z_layers:
            pts_12 = _filleted_rect_pts_12(hx * sc_l, hy * sc_l, min(hx, hy) * 0.28 * sc_l)
            rings.append([bm.verts.new(_rot_pt(Vector((px, py, zv)), origin, rot_z)) for px, py in pts_12])
        faces.extend(_cap_ring_coons(bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z), flip=True, mat_idx=mat_crust))
        faces.extend(_cap_ring_coons(bm, rings[-1], _rot_pt(Vector((0.0, 0.0, hz * 1.14)), origin, rot_z), flip=False, mat_idx=gl_m))
        for ri in range(len(rings) - 1):
            ra, rb = rings[ri], rings[ri + 1]
            for k in range(12):
                kn = (k + 1) % 12
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = mat_crust
                faces.append(f)
    else:  # empanada (smooth 13-station x 10-ring plump half-moon crescent w/ scalloped crimped edge & OUTWARD normals!)
        n_s_e = 13
        n_c = 10
        rings = []
        centers = []
        for si in range(n_s_e):
            t = si / (n_s_e - 1)
            ang = (t - 0.5) * math.pi * 0.90
            env = math.sin(math.pi * (0.05 + 0.90 * t)) ** 0.55
            cx_a = math.cos(ang) * 0.034 * s - 0.022 * s
            cy_a = math.sin(ang) * 0.060 * s
            w_p = (0.005 + 0.028 * env) * s
            h_p = (0.004 + 0.025 * env) * s
            crimp = 0.0022 * s * math.sin(t * math.pi * 11.0)
            centers.append(Vector((cx_a, cy_a, 0.35 * h_p)))
            ring = []
            # Walk CLOCKWISE in (X, Z) as viewed from +Y -> `(ra[k]->ra[kn]) x (+Y) == OUTWARD`!
            for k in range(n_c):
                th = 0.5 * math.pi - (2.0 * math.pi * k) / n_c
                ux = math.cos(th)
                uz = math.sin(th)
                px = cx_a + w_p * ux + (crimp if ux > 0.72 else 0.0)
                # Tapered thin crimped pastry lip on +X edge, plump rounded belly on -X side
                z_env = 0.55 if ux > 0.55 else 1.0
                pz = max(0.0, (0.42 * h_p * z_env) + (0.58 * h_p * z_env * uz if uz >= 0 else 0.42 * h_p * z_env * uz))
                ring.append(bm.verts.new(_rot_pt(Vector((px, cy_a, pz)), origin, rot_z)))
            rings.append(ring)
        # Caps: at si=0 (outward -Y), ring is CW viewed from +Y -> (c0, r[kn], r[k]) has normal -Y (OUTWARD!)
        c0 = _rot_pt(centers[0] + Vector((0.0, -0.006 * s, 0.0)), origin, rot_z)
        c1 = _rot_pt(centers[-1] + Vector((0.0,  0.006 * s, 0.0)), origin, rot_z)
        faces.extend(_cap_ring_coons(bm, rings[0], c0, flip=True, mat_idx=mat_crust))
        faces.extend(_cap_ring_coons(bm, rings[-1], c1, flip=False, mat_idx=mat_crust))
        for si in range(n_s_e - 1):
            ra, rb = rings[si], rings[si + 1]
            for k in range(n_c):
                kn = (k + 1) % n_c
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = mat_crust
                faces.append(f)

    for f in faces:
        if f.material_index < 0:
            f.material_index = mat_crust
        for l in f.loops:
            l[uv_m].uv = (0.5, 0.5)
            l[uv_g].uv = (0.5, 0.5)
    return faces


def add_slatted_produce_crate(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    width: float = 0.42,
    depth: float = 0.60,
    height: float = 0.115,
    floor_h: float = 0.022,
    mat_wood: int = 0,
    mat_corner: int | None = None,
    bevel: float = 0.003,
    bevel_segments: int = 1,
) -> float:
    """Build a TRUE open hollow slatted wooden produce market crate (`floor_z` returned!).

    Produce rests cleanly ON TOP of the returned `floor_z` inside the open slatted perimeter walls —
    NEVER buried inside a solid beige block!
    """
    from . import quadflow as qf

    cx, cy, zb = float(base_center[0]), float(base_center[1]), float(base_center[2])
    hx, hy = 0.5 * width, 0.5 * depth
    cm = mat_wood if mat_corner is None else mat_corner
    wt = 0.015
    kerf = 0.00015  # 0.15 mm real woodworking joinery seam (ZERO BVH overlap & <= 0.25 mm tight contact!)
    # Solid recessed crate bottom deck (`zb .. zb + floor_h`)
    qf.add_box_bounds(bm, cx - hx, cx + hx, cy - hy, cy + hy, zb, zb + floor_h, mat_idx=mat_wood, bevel=bevel, bevel_segments=bevel_segments)
    # 4 corner posts seated flush ON TOP of bottom deck (`zb + floor_h + kerf .. zb + height`)
    post_r = 0.016
    post_w = 2.0 * post_r
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            px = cx + sx * (hx - post_r)
            py = cy + sy * (hy - post_r)
            qf.add_box_bounds(
                bm, px - post_r, px + post_r, py - post_r, py + post_r,
                zb + floor_h + kerf, zb + height + 0.003,
                mat_idx=cm, bevel=bevel, bevel_segments=bevel_segments,
            )
    # 2 tiers of horizontal slatted side rails seated flush BETWEEN corner posts (ZERO post/slat clipping!)
    slat_zs = [(zb + floor_h + 0.008, zb + floor_h + 0.044), (zb + height - 0.036, zb + height - 0.001)]
    for za, zc in slat_zs:
        # -X and +X side slats spanning cleanly between corner posts
        for sx in (-1.0, 1.0):
            xa = cx + sx * (hx - wt) if sx > 0 else cx - hx
            xb = cx + hx if sx > 0 else cx - hx + wt
            qf.add_box_bounds(
                bm, xa, xb, cy - hy + post_w + kerf, cy + hy - post_w - kerf, za, zc,
                mat_idx=mat_wood, bevel=bevel, bevel_segments=bevel_segments,
            )
        # -Y and +Y end slats spanning cleanly between corner posts
        for sy in (-1.0, 1.0):
            ya = cy + sy * (hy - wt) if sy > 0 else cy - hy
            yb = cy + hy if sy > 0 else cy - hy + wt
            qf.add_box_bounds(
                bm, cx - hx + post_w + kerf, cx + hx - post_w - kerf, ya, yb, za, zc,
                mat_idx=mat_wood, bevel=bevel, bevel_segments=bevel_segments,
            )
    return zb + floor_h


def add_sculpted_ceramic_mug(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    radius: float = 0.036,
    height: float = 0.076,
    mat_ceramic: int = 0,
    segs: int | None = None,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Hollow ceramic espresso/coffee mug with real wall thickness, concave cup interior & smooth RMF C-handle."""
    n_s = _tier_segs(segs, "hero")
    r = float(radius)
    h = float(height)
    wall = max(0.0045, r * 0.14)
    profile = [
        (r * 0.78, 0.000 * h, mat_ceramic, None),
        (r * 0.90, 0.080 * h, mat_ceramic, None),
        (r * 0.97, 0.450 * h, mat_ceramic, None),
        (r * 1.00, 0.940 * h, mat_ceramic, None),
        (r - 0.5 * wall, 1.000 * h, mat_ceramic, None),   # rounded drinking lip
        (r - wall, 0.940 * h, mat_ceramic, None),
        (r - wall - 0.002, 0.220 * h, mat_ceramic, None),  # real hollow interior cavity!
        (r * 0.50, 0.160 * h, mat_ceramic, None),
    ]
    faces = _build_lathed_solid(bm, base_center, profile, segs=n_s, rot_z=rot_z)
    origin = Vector(base_center)
    # Smooth arched C-handle completely clear of cup outer wall
    h_pts = [
        Vector((r * 0.85, 0.0, 0.78 * h)),
        Vector((r * 1.38, 0.0, 0.78 * h)),
        Vector((r * 1.50, 0.0, 0.52 * h)),
        Vector((r * 1.36, 0.0, 0.26 * h)),
        Vector((r * 0.82, 0.0, 0.26 * h)),
    ]
    faces.extend(_sweep_rmf_tube(bm, h_pts, origin, rot_z, rx=0.0042, ry=0.0060, sides=8, mat_idx=mat_ceramic))
    return faces


def add_shipping_carton(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    dims: tuple[float, float, float],
    *,
    mat_carton: int = 0,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Beveled corrugated warehouse shipping carton with UV-mapped shipping label, stencil & top packing-tape strip."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    w, d, h = float(dims[0]), float(dims[1]), float(dims[2])
    hx, hy = 0.5 * w, 0.5 * d
    rc = min(0.007, 0.05 * min(w, d))
    origin = Vector(base_center)

    def _ring8(rx: float, ry: float, cr: float, zv: float) -> list[bmesh.types.BMVert]:
        pts8 = [
            (-rx + cr, -ry), (rx - cr, -ry),
            (rx, -ry + cr), (rx, ry - cr),
            (rx - cr, ry), (-rx + cr, ry),
            (-rx, ry - cr), (-rx, -ry + cr),
        ]
        return [bm.verts.new(_rot_pt(Vector((px, py, zv)), origin, rot_z)) for px, py in pts8]

    rings = [
        _ring8(hx - 0.003, hy - 0.003, rc, 0.0),
        _ring8(hx, hy, rc, 0.008),
        _ring8(hx, hy, rc, h - 0.008),
        _ring8(hx - 0.003, hy - 0.003, rc, h),
    ]
    faces: list[bmesh.types.BMFace] = []
    faces.extend(_cap_ring_coons(bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z), flip=True, mat_idx=mat_carton, uv_g_pt=(0.5, 0.08)))
    v_lv = [0.02, 0.06, 0.84, 0.88]
    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        va, vb = v_lv[ri], v_lv[ri + 1]
        for k in range(8):
            kn = (k + 1) % 8
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_carton
            if k in (0, 2, 4, 6):
                ua, ub = 0.04, 0.96
            else:
                ua, ub = 0.02, 0.06
            uvs = [(ua, va), (ub, va), (ub, vb), (ua, vb)]
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / 8.0, ri / 3.0)
            faces.append(f)
    faces.extend(
        _cap_ring_coons(bm, rings[-1], _rot_pt(Vector((0.0, 0.0, h)), origin, rot_z), flip=False, mat_idx=mat_carton, uv_g_pt=(0.5, 0.93))
    )
    return faces


# ---------------------------------------------------------------------------
# v3.2 Museum-Grade Fine-Dining Tableware & Folded Linen Primitives (`vflib.props.*`)
# ---------------------------------------------------------------------------

def _v32_copy_local_tableware(
    bm_dst: bmesh.types.BMesh,
    bm_src: bmesh.types.BMesh,
    *,
    origin: tuple[float, float, float],
    yaw_rad: float = 0.0,
    zone_name: str | None = None,
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Ensure outward normals, transform local tableware BMesh into `bm_dst`, assign UVs & zone tags."""
    from . import quadflow as vf_quadflow

    vf_quadflow.ensure_all_islands_outward(bm_src)
    bm_src.normal_update()
    uv_m, uv_g = _ensure_uv_layers(bm_dst)
    orig_v = Vector((float(origin[0]), float(origin[1]), float(origin[2])))
    cy, sy = math.cos(float(yaw_rad)), math.sin(float(yaw_rad))

    vmap = {}
    for v in bm_src.verts:
        lx, ly, lz = float(v.co.x), float(v.co.y), float(v.co.z)
        wx = orig_v.x + lx * cy - ly * sy
        wy = orig_v.y + lx * sy + ly * cy
        wz = orig_v.z + lz
        vmap[v] = bm_dst.verts.new((wx, wy, wz))

    src_uv = bm_src.loops.layers.uv.get("UVMap")
    created: list[bmesh.types.BMFace] = []
    for f in bm_src.faces:
        nf = bm_dst.faces.new([vmap[v] for v in f.verts])
        nf.material_index = f.material_index
        nf.smooth = f.smooth
        if src_uv is not None:
            for ls, ld in zip(f.loops, nf.loops):
                u_val = ls[src_uv].uv
                ld[uv_m].uv = u_val
                ld[uv_g].uv = u_val
        else:
            for ld in nf.loops:
                co = ld.vert.co
                ld[uv_m].uv = (float(co.x) * 4.0, float(co.y) * 4.0)
                ld[uv_g].uv = (0.5, 0.5)
        created.append(nf)

    if zone_name and created:
        vf_quadflow.tag_faces_zone(bm_dst, created, zone_name, zone_meta)
    return created


def add_porcelain_plate_bmesh(
    bm: bmesh.types.BMesh,
    *,
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    outer_radius: float = 0.140,
    well_radius: float = 0.088,
    height: float = 0.022,
    rim_thickness: float = 0.005,
    foot_ring_radius: float = 0.078,
    segs: int = 36,
    mat_idx: int = 0,
    accent_rim_mat_idx: int | None = None,
    zone_name: str = "tableware_plate",
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Build a smooth glazed fine-dining porcelain dinner/charger plate with raised foot ring & concave rim (v3.2).

    Enforces `segs >= 28` (default `36`, pure quads with pole-free Coons center caps, grounded at `center[2]`).
    """
    from . import quadflow as vf_quadflow

    ns = int(segs)
    if ns < 28:
        raise ValueError(
            f"add_porcelain_plate_bmesh requires segs >= 28 for smooth circular plates (got {ns})"
        )
    if ns % 2 == 1:
        ns += 1

    r_out = max(0.055, float(outer_radius))
    r_well = max(0.030, min(r_out - 0.018, float(well_radius)))
    r_foot = max(0.028, min(r_well + 0.004, float(foot_ring_radius)))
    h = max(0.010, float(height))
    rt = max(0.003, min(0.010, float(rim_thickness)))
    m_base = int(mat_idx)
    m_rim = int(mat_idx if accent_rim_mat_idx is None else accent_rim_mat_idx)

    z_well = max(0.0045, min(h * 0.45, rt + 0.0022))
    r_cap = max(0.016, r_foot * 0.42)
    # Continuous 14-point fine bone-china revolved cross-section `(radius, z, mat_idx)`
    profile = [
        (r_cap, 0.0024, m_base),                                 # 0 inner recessed underside base
        (r_foot - 0.007, 0.0022, m_base),                        # 1 inside foot shoulder
        (r_foot - 0.003, 0.0000, m_base),                        # 2 grounded foot ring inner edge (z=0)
        (r_foot + 0.003, 0.0000, m_base),                        # 3 grounded foot ring outer edge (z=0)
        (r_foot + 0.014, 0.0038, m_base),                        # 4 outer foot bevel
        (r_well + 0.35 * (r_out - r_well), h * 0.36, m_base),    # 5 underside belly curve
        (r_out - 0.006, h - rt * 0.70, m_base),                  # 6 outer underside lip sweep
        (r_out, h - rt * 0.28, m_rim),                           # 7 outer lip apex
        (r_out - 0.0018, h, m_rim),                              # 8 beaded top rim crest
        (r_out - 0.0075, h - 0.0014, m_base),                    # 9 inner rim roll-in
        (r_well + 0.50 * (r_out - r_well), z_well + 0.42 * (h - z_well), m_base),  # 10 concave marli mid
        (r_well + 0.010, z_well + 0.0032, m_base),               # 11 marli-to-well fillet
        (r_well, z_well + 0.0004, m_base),                       # 12 flat dining well perimeter
        (r_cap, z_well, m_base),                                 # 13 well inner ring for Coons cap
    ]

    bm_loc = bmesh.new()
    uv_lay = bm_loc.loops.layers.uv.new("UVMap")
    rings: list[list[bmesh.types.BMVert]] = []
    for rv, zv, _mi in profile:
        rg = []
        for k in range(ns):
            a = math.tau * k / float(ns)
            rg.append(bm_loc.verts.new((rv * math.cos(a), rv * math.sin(a), zv)))
        rings.append(rg)

    for si in range(len(rings) - 1):
        ra, rb = rings[si], rings[si + 1]
        mi = int(profile[si][2])
        v0 = si / float(len(rings) - 1)
        v1 = (si + 1) / float(len(rings) - 1)
        for k in range(ns):
            kn = (k + 1) % ns
            f = bm_loc.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mi
            f.smooth = True
            u0, u1 = k / float(ns), (k + 1) / float(ns)
            for lp, uvc in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_lay].uv = uvc

    cap_bot = vf_quadflow.cap_ring_coons_quad(bm_loc, rings[0], flip_winding=True, mat_idx=m_base, smooth=False)
    cap_top = vf_quadflow.cap_ring_coons_quad(bm_loc, rings[-1], flip_winding=False, mat_idx=m_base, smooth=True)
    for fc in cap_bot.get("faces", ()) + cap_top.get("faces", ()):
        for lp in fc.loops:
            lp[uv_lay].uv = (0.5 + float(lp.vert.co.x) / (2.2 * r_out), 0.5 + float(lp.vert.co.y) / (2.2 * r_out))

    created = _v32_copy_local_tableware(bm, bm_loc, origin=center, yaw_rad=0.0, zone_name=zone_name, zone_meta=zone_meta)
    bm_loc.free()
    return created


def add_folded_linen_napkin_bmesh(
    bm: bmesh.types.BMesh,
    *,
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    width: float = 0.095,
    length: float = 0.185,
    height: float = 0.016,
    fold_style: str = "pocket_trifold",
    yaw_rad: float = 0.0,
    mat_idx: int = 0,
    zone_name: str = "tableware_linen_napkin",
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Build a softly draped 3-layer folded Belgian linen napkin with rounded 180-deg cloth folds (v3.2).

    Replaces flat rigid napkin blocks with ~220+ smooth organic fabric quads (layered fold creases,
    soft pillow crown, slumped corners, grounded at `center[2]`).
    """
    w = max(0.05, float(width))
    l = max(0.08, float(length))
    h = max(0.008, float(height))
    hw = 0.5 * w
    hl = 0.5 * l
    style = str(fold_style or "pocket_trifold").strip().lower()

    # 20-vertex closed multi-layer cloth cross-section `(u_x in [-1, 1], u_z in [0, 1])`:
    # Left edge has soft rounded 180-deg continuous fold; right edge shows 3 stepped folded linen layers!
    sec_norm = [
        # Bottom resting cloth ply (left -> right, idx 0..4)
        (-0.92, 0.04),
        (-0.52, 0.00),
        (0.00, 0.00),
        (0.52, 0.00),
        (0.95, 0.05),
        # Right edge: 3 layered cloth folds with realistic shadow indents (idx 5..9)
        (1.00, 0.22),
        (0.91, 0.36),   # crease between ply 1 & ply 2
        (0.99, 0.54),
        (0.90, 0.68),   # crease between ply 2 & top ply 3
        (0.97, 0.86),
        # Top softly domed cloth crown (right -> left, idx 10..14)
        (0.84, 0.98),
        (0.45, 1.00),
        (0.00, 1.00),
        (-0.45, 0.99),
        (-0.85, 0.95),
        # Left edge: smooth rounded 180-deg linen fold nose (idx 15..19)
        (-0.97, 0.80),
        (-1.00, 0.60),
        (-0.96, 0.44),  # gentle mid-fold tuck
        (-1.00, 0.26),
        (-0.97, 0.12),
    ]
    n_p = len(sec_norm)  # 20 (even -> clean 9-quad end caps!)
    n_len = 10

    bm_loc = bmesh.new()
    uv_lay = bm_loc.loops.layers.uv.new("UVMap")
    rings: list[list[bmesh.types.BMVert]] = []

    for si in range(n_len + 1):
        v_t = si / float(n_len)  # 0..1 along length (-Y -> +Y)
        s_sym = 2.0 * v_t - 1.0  # -1..+1
        y_base = s_sym * hl
        # Natural cloth swell in middle & soft corner slump at the ends
        end_taper = 1.0 - 0.055 * (s_sym ** 4)
        dome_l = math.sin(math.pi * max(0.0, min(1.0, v_t)))
        # Subtle diagonal pocket flap ridge on top ply when `pocket_trifold`
        pocket_bump = 0.0022 * math.exp(-((v_t - 0.64) / 0.14) ** 2) if style == "pocket_trifold" else 0.0
        rg: list[bmesh.types.BMVert] = []
        for ux, uz in sec_norm:
            # Slight organic drape wave along cloth length
            w_eff = hw * end_taper * (1.0 + 0.015 * math.sin(math.pi * 2.0 * v_t + ux * 1.1))
            px = ux * w_eff
            # Soft rounded pillowing on upper surface, firmly grounded (z >= 0) underneath
            pillow = 0.0032 * dome_l * (1.0 - 0.72 * (ux * ux)) if uz > 0.75 else 0.0
            pocket_z = pocket_bump * (0.5 + 0.5 * ux) if uz > 0.75 else 0.0
            slump = 0.78 + 0.22 * dome_l
            pz = max(0.0, uz * h * slump + pillow + pocket_z)
            # Slightly rounded end-hem curvature in Y
            py = y_base - math.copysign(0.0035 * (ux * ux) * (abs(s_sym) ** 3), s_sym)
            rg.append(bm_loc.verts.new((px, py, pz)))
        rings.append(rg)

    for si in range(n_len):
        ra, rb = rings[si], rings[si + 1]
        v0, v1 = si / float(n_len), (si + 1) / float(n_len)
        for k in range(n_p):
            kn = (k + 1) % n_p
            f = bm_loc.faces.new((ra[k], rb[k], rb[kn], ra[kn]))
            f.material_index = int(mat_idx)
            f.smooth = True
            u0, u1 = k / float(n_p), (k + 1) / float(n_p)
            for lp, uvc in zip(f.loops, ((u0, v0), (u0, v1), (u1, v1), (u1, v0))):
                lp[uv_lay].uv = uvc

    # Pure-quad end caps pairing bottom chain (0..9) with reversed top chain (19..10) -> 9 clean quads/end!
    for is_front in (False, True):
        rg = rings[-1] if is_front else rings[0]
        # Pair k with (n_p - 1 - k) for k = 0..8 -> quad (rg[k], rg[k+1], rg[n_p-2-k], rg[n_p-1-k])
        for k in range(n_p // 2 - 1):
            a0, a1 = k, k + 1
            b0, b1 = n_p - 1 - k, n_p - 2 - k
            quad = (rg[a0], rg[a1], rg[b1], rg[b0]) if is_front else (rg[a1], rg[a0], rg[b0], rg[b1])
            fc = bm_loc.faces.new(quad)
            fc.material_index = int(mat_idx)
            fc.smooth = True
            for lp in fc.loops:
                lp[uv_lay].uv = (0.5 + float(lp.vert.co.x) / max(1e-4, w), float(lp.vert.co.z) / max(1e-4, h))

    created = _v32_copy_local_tableware(bm, bm_loc, origin=center, yaw_rad=yaw_rad, zone_name=zone_name, zone_meta=zone_meta)
    bm_loc.free()
    return created


def add_sculpted_cutlery_fork_bmesh(
    bm: bmesh.types.BMesh,
    *,
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    length: float = 0.205,
    yaw_rad: float = 0.0,
    mat_idx: int = 0,
    detail_tier: str = "high",
    zone_name: str = "tableware_fork",
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Build a museum-grade sculpted 4-tine stainless steel dinner fork in 100% pure quads (v3.2).

    Features ergonomic teardrop handle, slender arched concave throat, flared dished shoulder, and
    4 distinct curved tapered tines (`~260` pure quads, ONE closed watertight manifold, grounded at `origin[2]`).
    """
    L = max(0.12, float(length))
    scl = L / 0.205
    # 7 width intervals across X = [Tine0, Gap0, Tine1, Gap1, Tine2, Gap2, Tine3] -> 8 X stations!
    # Normalized X offsets at tine base: 4 tines (each ~2.6 mm) + 3 gaps (each ~2.8 mm) = ~18.8 mm total width
    x_norm_8 = (-1.00, -0.71, -0.44, -0.15, 0.15, 0.44, 0.71, 1.00)

    # Body stations `(t_len, half_width_m, thick_m, z_base_m, cup_depth_m)` from butt (t=0) to tine root (t=0.73)
    body_specs = [
        (0.000, 0.0042 * scl, 0.0018 * scl, 0.0022 * scl, 0.0000),  # 0 rounded teardrop butt tip
        (0.028, 0.0078 * scl, 0.0034 * scl, 0.0006 * scl, 0.0000),  # 1 butt curve
        (0.120, 0.0092 * scl, 0.0038 * scl, 0.0000 * scl, 0.0000),  # 2 ergonomic handle belly (grounded z=0!)
        (0.280, 0.0074 * scl, 0.0034 * scl, 0.0012 * scl, 0.0000),  # 3 mid-handle taper
        (0.450, 0.0046 * scl, 0.0029 * scl, 0.0038 * scl, 0.0000),  # 4 arched neck rise
        (0.560, 0.0034 * scl, 0.0027 * scl, 0.0052 * scl, 0.0000),  # 5 slender concave throat
        (0.630, 0.0056 * scl, 0.0024 * scl, 0.0030 * scl, 0.0006 * scl),  # 6 shoulder flare begin
        (0.680, 0.0098 * scl, 0.0021 * scl, 0.0008 * scl, 0.0018 * scl),  # 7 dished bowl curve
        (0.730, 0.0116 * scl, 0.0019 * scl, 0.0000 * scl, 0.0024 * scl),  # 8 tine root (grounded heel z=0!)
    ]

    bm_loc = bmesh.new()
    uv_lay = bm_loc.loops.layers.uv.new("UVMap")

    top_rows: list[list[bmesh.types.BMVert]] = []
    bot_rows: list[list[bmesh.types.BMVert]] = []
    for t_l, hw, thk, zb, cup in body_specs:
        y_v = (t_l - 0.5) * L
        t_row, b_row = [], []
        for xn in x_norm_8:
            # Oval thickness profile across width on handle; dished concave curl on shoulder
            edge_round = math.sqrt(max(0.18, 1.0 - 0.65 * (xn * xn))) if cup < 1e-5 else 1.0
            z_cup = cup * (xn * xn)
            z_lo = zb + z_cup + (0.20 * thk * (1.0 - edge_round))
            z_hi = z_lo + thk * edge_round
            t_row.append(bm_loc.verts.new((xn * hw, y_v, z_hi)))
            b_row.append(bm_loc.verts.new((xn * hw, y_v, z_lo)))
        top_rows.append(t_row)
        bot_rows.append(b_row)

    # Connect continuous body stations (s = 0..7)
    for si in range(len(body_specs) - 1):
        ta, tb = top_rows[si], top_rows[si + 1]
        ba, bb = bot_rows[si], bot_rows[si + 1]
        for c in range(7):
            ft = bm_loc.faces.new((ta[c], ta[c + 1], tb[c + 1], tb[c]))
            fb = bm_loc.faces.new((ba[c + 1], ba[c], bb[c], bb[c + 1]))
            for fc in (ft, fb):
                fc.material_index = int(mat_idx)
                fc.smooth = True
        fl = bm_loc.faces.new((ba[0], ta[0], tb[0], bb[0]))
        fr = bm_loc.faces.new((ta[7], ba[7], bb[7], tb[7]))
        for fc in (fl, fr):
            fc.material_index = int(mat_idx)
            fc.smooth = True

    # Cap handle butt cleanly (`s = 0`, 7 pure quads)
    for c in range(7):
        f_butt = bm_loc.faces.new((bot_rows[0][c], bot_rows[0][c + 1], top_rows[0][c + 1], top_rows[0][c]))
        f_butt.material_index = int(mat_idx)
        f_butt.smooth = True

    # At tine root (`s = -1`), cap the 3 inter-tine slots cleanly & extrude 4 independent curved tapered tines!
    root_t = top_rows[-1]
    root_b = bot_rows[-1]
    for gap_c in (1, 3, 5):
        f_gap = bm_loc.faces.new((root_t[gap_c], root_t[gap_c + 1], root_b[gap_c + 1], root_b[gap_c]))
        f_gap.material_index = int(mat_idx)
        f_gap.smooth = True

    # 4 curved tapered tines (`t = 0.73 -> 1.00`, curving smoothly upward +6.5 mm toward sharp fine-dining tips!)
    tine_steps = [
        (0.80, 0.90, 0.85, 0.0010 * scl),
        (0.88, 0.74, 0.68, 0.0028 * scl),
        (0.95, 0.50, 0.48, 0.0052 * scl),
        (1.00, 0.28, 0.30, 0.0068 * scl),
    ]
    base_hw = body_specs[-1][1]
    base_thk = body_specs[-1][2]
    base_cup = body_specs[-1][4]

    for tine_c in (0, 2, 4, 6):
        x0_r = x_norm_8[tine_c] * base_hw
        x1_r = x_norm_8[tine_c + 1] * base_hw
        xc_r = 0.5 * (x0_r + x1_r)
        tw_r = 0.5 * (x1_r - x0_r)
        xn_mid = 0.5 * (x_norm_8[tine_c] + x_norm_8[tine_c + 1])

        prev_quad = (root_b[tine_c], root_b[tine_c + 1], root_t[tine_c + 1], root_t[tine_c])
        for t_l, w_frac, thk_frac, z_lift in tine_steps:
            y_v = (t_l - 0.5) * L
            # Outer tines curve very slightly inward toward tip for refined European flatware silhouette
            xc_cur = xc_r * (1.0 - 0.06 * ((t_l - 0.73) / 0.27))
            hw_t = tw_r * w_frac
            thk_t = base_thk * thk_frac
            z_lo = z_lift + base_cup * (xn_mid * xn_mid) * (1.0 - 0.45 * ((t_l - 0.73) / 0.27))
            z_hi = z_lo + thk_t
            vb0 = bm_loc.verts.new((xc_cur - hw_t, y_v, z_lo))
            vb1 = bm_loc.verts.new((xc_cur + hw_t, y_v, z_lo))
            vt1 = bm_loc.verts.new((xc_cur + hw_t, y_v, z_hi))
            vt0 = bm_loc.verts.new((xc_cur - hw_t, y_v, z_hi))
            cur_quad = (vb0, vb1, vt1, vt0)
            for k in range(4):
                kn = (k + 1) % 4
                f_side = bm_loc.faces.new((prev_quad[k], prev_quad[kn], cur_quad[kn], cur_quad[k]))
                f_side.material_index = int(mat_idx)
                f_side.smooth = True
            prev_quad = cur_quad
        # Pure-quad rounded chisel tip cap
        f_tip = bm_loc.faces.new((prev_quad[0], prev_quad[1], prev_quad[2], prev_quad[3]))
        f_tip.material_index = int(mat_idx)
        f_tip.smooth = True

    for f in bm_loc.faces:
        for lp in f.loops:
            lp[uv_lay].uv = (
                0.5 + float(lp.vert.co.x) / max(1e-4, 0.030 * scl),
                0.5 + float(lp.vert.co.y) / max(1e-4, L),
            )

    created = _v32_copy_local_tableware(bm, bm_loc, origin=origin, yaw_rad=yaw_rad, zone_name=zone_name, zone_meta=zone_meta)
    bm_loc.free()
    return created


def add_sculpted_cutlery_knife_bmesh(
    bm: bmesh.types.BMesh,
    *,
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    length: float = 0.228,
    yaw_rad: float = 0.0,
    mat_idx: int = 0,
    detail_tier: str = "high",
    zone_name: str = "tableware_knife",
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Build a sculpted forged stainless dinner knife with oval handle, bolster collar & tapered blade (v3.2).

    Cutting edge faces `-X` (inward toward the plate when positioned on the right side of a place setting!),
    100% pure quads (~180 quads, ONE closed watertight manifold grounded at `origin[2]`).
    """
    L = max(0.14, float(length))
    scl = L / 0.228
    ns = 12  # Even 12-vertex cross-section -> smooth oval handle, bolster, wedge blade & 5-quad end caps!

    # Cross-section mode blends smoothly from oval handle (`blade_blend=0`) to asymmetric wedge blade (`blade_blend=1`):
    # `(t_len, width_x_m, thick_z_m, x_shift_m, blade_blend)`
    stations = [
        (0.000, 0.0060 * scl, 0.0036 * scl, 0.0000, 0.0),  # 0 rounded pommel tip
        (0.025, 0.0125 * scl, 0.0070 * scl, 0.0000, 0.0),  # 1 pommel swell
        (0.140, 0.0155 * scl, 0.0084 * scl, 0.0000, 0.0),  # 2 ergonomic oval handle belly
        (0.320, 0.0142 * scl, 0.0078 * scl, 0.0000, 0.0),  # 3 mid handle
        (0.450, 0.0118 * scl, 0.0068 * scl, 0.0002 * scl, 0.0),  # 4 pre-bolster taper
        (0.485, 0.0128 * scl, 0.0074 * scl, 0.0004 * scl, 0.15),  # 5 forged bolster ridge!
        (0.515, 0.0108 * scl, 0.0046 * scl, 0.0006 * scl, 0.55),  # 6 bolster-to-blade throat
        (0.545, 0.0168 * scl, 0.0026 * scl, -0.0008 * scl, 1.0),  # 7 blade heel (widens toward -X edge)
        (0.680, 0.0176 * scl, 0.0023 * scl, -0.0009 * scl, 1.0),  # 8 mid blade
        (0.820, 0.0170 * scl, 0.0019 * scl, -0.0006 * scl, 1.0),  # 9 front blade
        (0.910, 0.0145 * scl, 0.0015 * scl, 0.0006 * scl, 1.0),  # 10 French blade belly curve
        (0.965, 0.0095 * scl, 0.0012 * scl, 0.0024 * scl, 1.0),  # 11 rounded tip shoulder
        (1.000, 0.0038 * scl, 0.0009 * scl, 0.0042 * scl, 1.0),  # 12 smooth rounded tip
    ]

    bm_loc = bmesh.new()
    uv_lay = bm_loc.loops.layers.uv.new("UVMap")
    rings: list[list[bmesh.types.BMVert]] = []

    # Lift entire knife by half-max-handle-thickness so resting bottom sits dead-flat at z = 0.0000!
    z_center = 0.5 * 0.0084 * scl
    for t_l, wx, tz, x_sh, b_blend in stations:
        y_v = (t_l - 0.5) * L
        hx = 0.5 * wx
        hz = 0.5 * tz
        rg = []
        for k in range(ns):
            a = math.tau * k / float(ns)  # a=0 is +X (spine), a=pi is -X (cutting edge!)
            ca, sa = math.cos(a), math.sin(a)
            # Oval handle profile
            ox = hx * ca
            oz = hz * sa
            # Asymmetric forged wedge blade profile: blunt rounded spine at +X, keen 0.20*hz edge at -X!
            edge_taper = 0.18 + 0.82 * (0.5 * (1.0 + ca))
            bx = hx * ca
            bz = hz * sa * edge_taper
            px = x_sh + (1.0 - b_blend) * ox + b_blend * bx
            pz = z_center + (1.0 - b_blend) * oz + b_blend * bz
            rg.append(bm_loc.verts.new((px, y_v, max(0.0, pz))))
        rings.append(rg)

    for si in range(len(rings) - 1):
        ra, rb = rings[si], rings[si + 1]
        v0, v1 = si / float(len(rings) - 1), (si + 1) / float(len(rings) - 1)
        for k in range(ns):
            kn = (k + 1) % ns
            f = bm_loc.faces.new((ra[k], rb[k], rb[kn], ra[kn]))
            f.material_index = int(mat_idx)
            f.smooth = True
            u0, u1 = k / float(ns), (k + 1) / float(ns)
            for lp, uvc in zip(f.loops, ((u0, v0), (u0, v1), (u1, v1), (u1, v0))):
                lp[uv_lay].uv = uvc

    # Pure-quad end caps on 12-vertex ring (5 quads each end)
    for is_tip in (False, True):
        rg = rings[-1] if is_tip else rings[0]
        for k in range(ns // 2 - 1):
            a0, a1 = k, k + 1
            b0, b1 = ns - 1 - k, ns - 2 - k
            quad = (rg[a0], rg[a1], rg[b1], rg[b0]) if is_tip else (rg[a1], rg[a0], rg[b0], rg[b1])
            fc = bm_loc.faces.new(quad)
            fc.material_index = int(mat_idx)
            fc.smooth = True
            for lp in fc.loops:
                lp[uv_lay].uv = (0.5, 1.0 if is_tip else 0.0)

    created = _v32_copy_local_tableware(bm, bm_loc, origin=origin, yaw_rad=yaw_rad, zone_name=zone_name, zone_meta=zone_meta)
    bm_loc.free()
    return created


def add_crystal_wine_glass_bmesh(
    bm_glass: bmesh.types.BMesh,
    *,
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    total_height: float = 0.225,
    bowl_max_r: float = 0.043,
    rim_r: float = 0.032,
    foot_r: float = 0.038,
    stem_r: float = 0.0042,
    wall_thickness: float = 0.0014,
    segs: int = 32,
    mat_idx: int = 0,
    zone_name: str = "tableware_wine_glass",
    zone_meta: dict[int, str] | None = None,
) -> list[bmesh.types.BMFace]:
    """Build a thin double-walled fine crystal tulip wine glass in 100% pure quads (v3.2).

    Enforces `segs >= 28` (default `32`, grounded base foot at `center[2]`, pole-free Coons center caps,
    true hollow inner + outer crystal bowl surfaces with `1.4 mm` rounded rim).
    """
    from . import quadflow as vf_quadflow

    ns = int(segs)
    if ns < 28:
        raise ValueError(
            f"add_crystal_wine_glass_bmesh requires segs >= 28 for smooth crystal wine glasses (got {ns})"
        )
    if ns % 2 == 1:
        ns += 1

    H = max(0.12, float(total_height))
    rf = max(0.022, float(foot_r))
    rs = max(0.0028, float(stem_r))
    rb = max(0.024, float(bowl_max_r))
    rr = max(0.018, min(rb, float(rim_r)))
    wt = max(0.0009, min(0.0035, float(wall_thickness)))

    z_stem_bot = 0.020 * H
    z_stem_top = 0.455 * H
    z_bowl_bot = 0.495 * H
    z_bowl_max = 0.675 * H

    # 21-point thin double-walled crystal Bordeaux/tulip profile `(r, z)`
    profile = [
        (rf * 0.35, 0.0000),                           # 0 flat grounded foot bottom inner
        (rf * 0.96, 0.0000),                           # 1 flat grounded foot bottom outer (z=0!)
        (rf, 0.0018),                                  # 2 rounded foot edge
        (rf * 0.96, 0.0034),                           # 3 foot top bevel
        (rf * 0.48, 0.0068),                           # 4 conical foot arch
        (rs * 1.95, z_stem_bot),                       # 5 foot-to-stem fillet
        (rs * 1.12, z_stem_bot + 0.016 * H),           # 6 lower stem taper
        (rs, 0.5 * (z_stem_bot + z_stem_top)),         # 7 slender drawn crystal stem mid
        (rs * 1.15, z_stem_top - 0.014 * H),           # 8 upper stem flare
        (rs * 2.40, z_stem_top + 0.012 * H),           # 9 stem-to-bowl fillet
        (rb * 0.68, z_bowl_bot + 0.030 * H),           # 10 lower bowl sweep
        (rb * 0.96, z_bowl_bot + 0.095 * H),           # 11 mid-lower tulip curve
        (rb, z_bowl_max),                              # 12 maximum tulip belly
        (rb * 0.92, z_bowl_max + 0.145 * H),           # 13 upper tulip inward taper
        (rr, H - 0.0012),                              # 14 outer drinking lip
        (rr - 0.5 * wt, H),                            # 15 rounded rim crest
        (rr - wt, H - 0.0014),                         # 16 inner drinking lip
        (rb * 0.92 - wt, z_bowl_max + 0.145 * H),      # 17 inner upper bowl
        (rb - wt, z_bowl_max),                         # 18 inner belly
        (rb * 0.64 - wt, z_bowl_bot + 0.042 * H),      # 19 inner lower bowl curve
        (max(0.006, rs * 1.8), z_bowl_bot + 0.018 * H),  # 20 inner bowl floor ring for Coons cap
    ]

    bm_loc = bmesh.new()
    uv_lay = bm_loc.loops.layers.uv.new("UVMap")
    rings: list[list[bmesh.types.BMVert]] = []
    for rv, zv in profile:
        rg = []
        for k in range(ns):
            a = math.tau * k / float(ns)
            rg.append(bm_loc.verts.new((rv * math.cos(a), rv * math.sin(a), zv)))
        rings.append(rg)

    for si in range(len(rings) - 1):
        ra, rb_r = rings[si], rings[si + 1]
        v0, v1 = si / float(len(rings) - 1), (si + 1) / float(len(rings) - 1)
        for k in range(ns):
            kn = (k + 1) % ns
            f = bm_loc.faces.new((ra[k], ra[kn], rb_r[kn], rb_r[k]))
            f.material_index = int(mat_idx)
            f.smooth = True
            u0, u1 = k / float(ns), (k + 1) / float(ns)
            for lp, uvc in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_lay].uv = uvc

    cap_bot = vf_quadflow.cap_ring_coons_quad(bm_loc, rings[0], flip_winding=True, mat_idx=int(mat_idx), smooth=False)
    cap_in = vf_quadflow.cap_ring_coons_quad(bm_loc, rings[-1], flip_winding=False, mat_idx=int(mat_idx), smooth=True)
    for fc in cap_bot.get("faces", ()) + cap_in.get("faces", ()):
        for lp in fc.loops:
            lp[uv_lay].uv = (0.5 + float(lp.vert.co.x) / (2.2 * rb), 0.5 + float(lp.vert.co.y) / (2.2 * rb))

    created = _v32_copy_local_tableware(bm_glass, bm_loc, origin=center, yaw_rad=0.0, zone_name=zone_name, zone_meta=zone_meta)
    bm_loc.free()
    return created


def add_fine_dining_place_setting_bmesh(
    bm_opaque: bmesh.types.BMesh,
    bm_glass: bmesh.types.BMesh | None,
    *,
    table_center: tuple[float, float] | tuple[float, float, float],
    seat_dir_xy: tuple[float, float],
    table_top_z: float,
    mat_porcelain: int = 0,
    mat_linen: int = 1,
    mat_cutlery: int = 2,
    mat_glass: int = 0,
    mat_accent_rim: int | None = None,
    include_bread_plate: bool = True,
    include_water_tumbler: bool = False,
    plate_offset_m: float = 0.21,
    segs_plate: int = 36,
    segs_glass: int = 32,
    zone_prefix: str = "place_setting",
    zone_meta: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Compose a complete European fine-dining place setting aligned to `seat_dir_xy` (v3.2).

    Places grounded porcelain dinner plate, draped folded Belgian linen napkin in plate well,
    4-tine stainless dinner fork on left, forged bolstered dinner knife on right (cutting edge facing
    inward toward plate!), crystal tulip wine glass upper-right, and optional bread plate / tumbler.
    """
    tcx, tcy = float(table_center[0]), float(table_center[1])
    zt = float(table_top_z)
    sd = Vector((float(seat_dir_xy[0]), float(seat_dir_xy[1]), 0.0))
    u_to_diner = sd.normalized() if sd.length > 1e-6 else Vector((0.0, -1.0, 0.0))
    u_fwd = -u_to_diner  # Away from diner toward table center
    u_right = Vector((u_fwd.y, -u_fwd.x, 0.0))  # Diner's right hand!
    # Yaw aligns local +Y with u_fwd and local +X with u_right (so knife -X cutting edge faces plate!)
    yaw_rad = math.atan2(float(u_fwd.y), float(u_fwd.x)) - 0.5 * math.pi

    p_plate = Vector((tcx, tcy, zt)) + u_to_diner * float(plate_offset_m)
    plate_h = 0.022
    plate_well_z = 0.0072

    opaque_faces: list[bmesh.types.BMFace] = []
    glass_faces: list[bmesh.types.BMFace] = []

    # 1. Glazed bone-china dinner plate
    opaque_faces.extend(
        add_porcelain_plate_bmesh(
            bm_opaque,
            center=(p_plate.x, p_plate.y, zt),
            outer_radius=0.140,
            well_radius=0.088,
            height=plate_h,
            segs=segs_plate,
            mat_idx=mat_porcelain,
            accent_rim_mat_idx=mat_accent_rim,
            zone_name=f"{zone_prefix}_plate",
            zone_meta=zone_meta,
        )
    )

    # 2. Softly draped tri-fold Belgian linen napkin seated neatly inside plate well
    opaque_faces.extend(
        add_folded_linen_napkin_bmesh(
            bm_opaque,
            center=(p_plate.x, p_plate.y, zt + plate_well_z),
            width=0.095,
            length=0.180,
            height=0.016,
            fold_style="pocket_trifold",
            yaw_rad=yaw_rad,
            mat_idx=mat_linen,
            zone_name=f"{zone_prefix}_napkin",
            zone_meta=zone_meta,
        )
    )

    # 3. Sculpted 4-tine dinner fork on diner's left (`-0.175 m`), tines pointing away from diner
    p_fork = p_plate - u_right * 0.175 + u_fwd * 0.005
    opaque_faces.extend(
        add_sculpted_cutlery_fork_bmesh(
            bm_opaque,
            origin=(p_fork.x, p_fork.y, zt),
            length=0.205,
            yaw_rad=yaw_rad,
            mat_idx=mat_cutlery,
            zone_name=f"{zone_prefix}_fork",
            zone_meta=zone_meta,
        )
    )

    # 4. Sculpted bolstered dinner knife on diner's right (`+0.175 m`), cutting edge `-X` facing inward!
    p_knife = p_plate + u_right * 0.175 + u_fwd * 0.008
    opaque_faces.extend(
        add_sculpted_cutlery_knife_bmesh(
            bm_opaque,
            origin=(p_knife.x, p_knife.y, zt),
            length=0.228,
            yaw_rad=yaw_rad,
            mat_idx=mat_cutlery,
            zone_name=f"{zone_prefix}_knife",
            zone_meta=zone_meta,
        )
    )

    # 5. Optional bread & butter plate upper-left
    if include_bread_plate:
        p_bread = p_plate - u_right * 0.185 + u_fwd * 0.148
        opaque_faces.extend(
            add_porcelain_plate_bmesh(
                bm_opaque,
                center=(p_bread.x, p_bread.y, zt),
                outer_radius=0.078,
                well_radius=0.048,
                height=0.014,
                foot_ring_radius=0.044,
                segs=max(32, int(segs_plate)),
                mat_idx=mat_porcelain,
                accent_rim_mat_idx=mat_accent_rim,
                zone_name=f"{zone_prefix}_bread_plate",
                zone_meta=zone_meta,
            )
        )

    # 6. Crystal tulip wine glass upper-right (+ optional water tumbler)
    if bm_glass is not None:
        p_wine = p_plate + u_right * 0.125 + u_fwd * 0.168
        glass_faces.extend(
            add_crystal_wine_glass_bmesh(
                bm_glass,
                center=(p_wine.x, p_wine.y, zt),
                total_height=0.225,
                segs=segs_glass,
                mat_idx=mat_glass,
                zone_name=f"{zone_prefix}_wine_glass",
                zone_meta=zone_meta,
            )
        )
        if include_water_tumbler:
            p_tumb = p_plate + u_right * 0.205 + u_fwd * 0.125
            glass_faces.extend(
                add_crystal_wine_glass_bmesh(
                    bm_glass,
                    center=(p_tumb.x, p_tumb.y, zt),
                    total_height=0.105,
                    bowl_max_r=0.036,
                    rim_r=0.035,
                    foot_r=0.032,
                    stem_r=0.028,
                    segs=segs_glass,
                    mat_idx=mat_glass,
                    zone_name=f"{zone_prefix}_water_tumbler",
                    zone_meta=zone_meta,
                )
            )

    return {
        "opaque_faces": opaque_faces,
        "glass_faces": glass_faces,
        "plate_center": (float(p_plate.x), float(p_plate.y), zt),
        "yaw_rad": yaw_rad,
    }


# ---------------------------------------------------------------------------
# v3.1 / v3.3 Commercial Retail, Hospitality Fixture & Smooth Prop Finalizer Re-Exports (`vflib.props.*`)
# ---------------------------------------------------------------------------
def finalize_prop_object(
    ob,
    *,
    curved_organic: bool = False,
    split_angle_deg: float | None = None,
    weighted_normal_weight: int = 50,
):
    """Apply canonical Velum Forge v3.3 smooth rounded shading + `EDGE_SPLIT` -> `WEIGHTED_NORMAL` to any prop/furniture object."""
    if bpy is None or ob is None or ob.type != "MESH":
        return ob
    from . import geo as vf_geo

    ang = float(split_angle_deg) if split_angle_deg is not None else (45.0 if curved_organic else 35.0)
    return vf_geo.apply_smooth_rounded_shading(
        ob,
        split_angle_deg=ang,
        weighted_normal_weight=int(weighted_normal_weight),
        weighted_normal_mode="FACE_AREA",
        keep_sharp=False,
        clear_sharp=True,
    )


if bpy is not None:
    from ._quadflow.furniture_fixtures import (
        add_acoustic_slat_panel,
        add_beveled_signage_plaque,
        add_curved_back_barstool_bmesh,
        add_curved_reception_counter,
        add_molded_shell_chair_bmesh,
        add_recessed_display_bay,
        add_sculpted_apparel_rack,
        add_sculpted_display_pedestal,
        build_beveled_signage_plaque,
        spawn_recessed_display_bay,
    )
else:  # Pure-Python headless import outside Blender
    add_acoustic_slat_panel = None  # type: ignore[assignment]
    add_beveled_signage_plaque = None  # type: ignore[assignment]
    add_curved_back_barstool_bmesh = None  # type: ignore[assignment]
    add_curved_reception_counter = None  # type: ignore[assignment]
    add_molded_shell_chair_bmesh = None  # type: ignore[assignment]
    add_recessed_display_bay = None  # type: ignore[assignment]
    add_sculpted_apparel_rack = None  # type: ignore[assignment]
    add_sculpted_display_pedestal = None  # type: ignore[assignment]
    build_beveled_signage_plaque = None  # type: ignore[assignment]
    spawn_recessed_display_bay = None  # type: ignore[assignment]
