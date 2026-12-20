"""Procedural High-Resolution PBR Source Texture Generator for U.S. Army ASU Enlisted Service Cap.

Generates strictly paired Non-Color relief/mask maps (`*_relief.png`, grayscale `L`) and
sRGB Base Color albedo maps (`*_srgb.png`, `RGB`) inside `textures_src/` so Cycles QA
experiences zero color-space mismatches:

  1. `coat_of_arms_relief.png` + `coat_of_arms_srgb.png` (1024x1024):
       Rimless pale 22k champagne mirror gold (#E8D59B..#FBF0CB, ZERO outer ring border)
       with compact V-wing U.S. Coat of Arms centered (~63% height x ~58% width) & subtle AO.
  2. `side_button_relief.png` + `side_button_srgb.png` (512x512):
       Embossed pale 22k champagne gold Army Coat of Arms side strap button.
  3. `gold_braid_relief.png` + `gold_braid_srgb.png` (1024x256, X-tileable):
       Matte-satin woven two-vellum Army gold (#D6A035..#EBB94E) with ~6 longitudinal ribs,
       soft satin center fold (no dark split), & bold crisp gold sawtooth lower stitch-teeth.
  4. `mohair_band_relief.png` + `mohair_band_srgb.png` (1024x256, XY-tileable):
       Warm dark espresso-charcoal (#201B18 mean) finer ribbed basketweave mohair band.
  5. `visor_stitch_relief.png` + `visor_stitch_srgb.png` (1024x256, X-tileable):
       Glossy black bound outer lip + crisp unmistakable dotted perimeter stitch row.
  6. `interior_liner_relief.png` + `interior_liner_srgb.png` (1024x1024):
       Polar layout: deep midnight-navy diamond-quilted satin crown liner (r <= 0.365)
       with gold-foil stamped U.S. Army crest shield center (r <= 0.14) and dark
       stitched leatherette sweatband rim (r = 0.365..0.50, extended to corners).
  7. `crown_wool_relief.png` + `crown_wool_srgb.png` (1024x1024, XY-tileable):
       Deep tailored Army Blue navy wool serge/elastique micro-twill (#111520..#191E2C).
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:  # Blender bundled Python without Pillow only needs UGC_UV_BOXES & prebuilt PNGs
    Image = ImageDraw = ImageFilter = ImageFont = None  # type: ignore

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_SRC_DIR = os.path.join(THIS_DIR, "textures_src")


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = (
        ["georgiab.ttf", "timesbd.ttf", "cambriab.ttf", "arialbd.ttf"]
        if bold
        else ["georgia.ttf", "times.ttf", "cambria.ttf", "arial.ttf"]
    )
    for fn in candidates:
        p = fonts_dir / fn
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _fbm_2d(h: int, w: int, seed: int = 42, octaves: tuple[int, ...] = (16, 32, 64, 128)) -> np.ndarray:
    """Fast deterministic tileable-friendly multi-octave noise in [0, 1]."""
    rng = np.random.default_rng(seed)
    acc = np.zeros((h, w), dtype=np.float32)
    amp = 1.0
    tot = 0.0
    for grid in octaves:
        raw = rng.random((grid, grid), dtype=np.float32)
        im_g = Image.fromarray((raw * 255.0).astype(np.uint8), mode="L").resize((w, h), Image.Resampling.BICUBIC)
        acc += (np.asarray(im_g, dtype=np.float32) / 255.0) * amp
        tot += amp
        amp *= 0.52
    return np.clip(acc / max(tot, 1e-6), 0.0, 1.0)


def _star_poly(cx: float, cy: float, r_outer: float, r_inner: float, rot_deg: float = -90.0) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(10):
        ang = math.radians(rot_deg + i * 36.0)
        r = r_outer if (i % 2 == 0) else r_inner
        pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    return pts


def _draw_curved_text(
    draw_img: Image.Image,
    text: str,
    cx: float,
    cy: float,
    radius: float,
    center_angle_deg: float,
    span_deg: float,
    font: ImageFont.ImageFont,
    fill: int,
    bottom: bool = False,
) -> None:
    """Stamp crisp anti-aliased text along a circular arc."""
    if not text:
        return
    n = len(text)
    step = span_deg / max(n - 1, 1) if n > 1 else 0.0
    start = center_angle_deg - span_deg * 0.5
    for idx, ch in enumerate(text):
        if ch == " ":
            continue
        ang_deg = start + idx * step if not bottom else (center_angle_deg + span_deg * 0.5 - idx * step)
        ang = math.radians(ang_deg)
        px = cx + math.cos(ang) * radius
        py = cy + math.sin(ang) * radius
        tile_sz = int(max(48, getattr(font, "size", 24) * 2.4))
        tile = Image.new("L", (tile_sz, tile_sz), 0)
        td = ImageDraw.Draw(tile)
        bb = td.textbbox((0, 0), ch, font=font)
        cw, ch_h = bb[2] - bb[0], bb[3] - bb[1]
        td.text(((tile_sz - cw) * 0.5 - bb[0], (tile_sz - ch_h) * 0.5 - bb[1]), ch, fill=fill, font=font)
        rot_deg = -(ang_deg + 90.0) if not bottom else -(ang_deg - 90.0)
        rot_tile = tile.rotate(rot_deg, resample=Image.Resampling.BICUBIC)
        ox = int(round(px - tile_sz * 0.5))
        oy = int(round(py - tile_sz * 0.5))
        # Max-composite glyph into target image
        x0 = max(0, ox)
        y0 = max(0, oy)
        x1 = min(draw_img.width, ox + tile_sz)
        y1 = min(draw_img.height, oy + tile_sz)
        if x1 > x0 and y1 > y0:
            crop_dst = np.asarray(draw_img.crop((x0, y0, x1, y1)), dtype=np.uint8)
            crop_src = np.asarray(
                rot_tile.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy)), dtype=np.uint8
            )
            merged = np.maximum(crop_dst, crop_src)
            draw_img.paste(Image.fromarray(merged, mode="L"), (x0, y0))


def _render_coat_of_arms_emblem(s: int, beaded_rim: bool = False, compact_v_wing: bool = False) -> tuple[np.ndarray, np.ndarray]:
    """Render die-struck U.S. Great Seal / Army Coat of Arms relief & mask at size s x s.

    When `compact_v_wing=True` (front Enlisted disk per Crop 3):
      - ZERO outer coin rim or border ring (plain rimless gently domed mirror gold disk)
      - Compact upward-swept V-wing eagle (~24 mm tall x 22 mm wide inside 38.1 mm disk)
        leaving generous clean mirror-gold border around sides & top.
    """
    base = Image.new("L", (s, s), 28)
    d_base = ImageDraw.Draw(base)
    cx = cy = s * 0.5

    if beaded_rim:
        r_rim_out = s * 0.486
        r_rim_in = s * 0.428
        d_base.ellipse([cx - r_rim_out, cy - r_rim_out, cx + r_rim_out, cy + r_rim_out], fill=54)
        d_base.ellipse([cx - r_rim_in, cy - r_rim_in, cx + r_rim_in, cy + r_rim_in], fill=28)
        n_beads = 56
        r_bead_ring = s * 0.456
        r_bead = s * 0.015
        for i in range(n_beads):
            a = 2.0 * math.pi * i / n_beads
            bx = cx + math.cos(a) * r_bead_ring
            by = cy + math.sin(a) * r_bead_ring
            d_base.ellipse([bx - r_bead, by - r_bead, bx + r_bead, by + r_bead], fill=215)

    # Scale emblem body to fill ~84-86% of the 38.1 mm disk (compact_v_wing keeps V-wing shape)
    es = s * (0.96 if compact_v_wing else 1.0)
    ox_off = cx - es * 0.5
    oy_off = cy - es * 0.485

    def sx(v: float) -> float:
        return ox_off + v * es

    def sy(v: float) -> float:
        return oy_off + v * es

    # Layer 1: Crest glory rays, cloud ring & 13 stars (upper center)
    crest = Image.new("L", (s, s), 0)
    dc = ImageDraw.Draw(crest)
    crest_cx = sx(0.5)
    crest_cy = sy(0.245)
    crest_r = es * 0.092

    for i in range(36):
        a = 2.0 * math.pi * i / 36.0
        r0 = crest_r * 0.15
        r1 = crest_r * 0.96
        dc.line(
            [(crest_cx + math.cos(a) * r0, crest_cy + math.sin(a) * r0),
             (crest_cx + math.cos(a) * r1, crest_cy + math.sin(a) * r1)],
            fill=110,
            width=max(1, int(round(es * 0.0028))),
        )
    n_puffs = 18
    for i in range(n_puffs):
        a = 2.0 * math.pi * i / n_puffs
        px = crest_cx + math.cos(a) * crest_r
        py = crest_cy + math.sin(a) * crest_r
        pr = es * 0.020
        dc.ellipse([px - pr, py - pr, px + pr, py + pr], fill=215)
    dc.ellipse(
        [crest_cx - crest_r * 0.86, crest_cy - crest_r * 0.86,
         crest_cx + crest_r * 0.86, crest_cy + crest_r * 0.86],
        fill=55,
    )
    for i in range(28):
        a = 2.0 * math.pi * i / 28.0
        dc.line(
            [(crest_cx + math.cos(a) * (crest_r * 0.12), crest_cy + math.sin(a) * (crest_r * 0.12)),
             (crest_cx + math.cos(a) * (crest_r * 0.84), crest_cy + math.sin(a) * (crest_r * 0.84))],
            fill=125,
            width=max(1, int(round(es * 0.0022))),
        )
    star_rows = [
        (0.0, -0.58, [0.0]),
        (0.0, -0.29, [-0.51, -0.17, 0.17, 0.51]),
        (0.0,  0.00, [-0.34, 0.0, 0.34]),
        (0.0,  0.29, [-0.51, -0.17, 0.17, 0.51]),
        (0.0,  0.58, [0.0]),
    ]
    sr_out = es * 0.0115
    sr_in = sr_out * 0.44
    for _, ry, xs in star_rows:
        for rx in xs:
            stx = crest_cx + rx * crest_r * 0.82
            sty = crest_cy + ry * crest_r * 0.82
            dc.polygon(_star_poly(stx, sty, sr_out, sr_in), fill=244)

    # Layer 2: Eagle wings (compact upward V-wing profile when compact_v_wing=True), tail, branch & arrows
    eagle = Image.new("L", (s, s), 0)
    de = ImageDraw.Draw(eagle)
    wing_w_scale = 0.86 if compact_v_wing else 1.0

    for side in (-1.0, 1.0):
        wing_pts = [
            (cx + side * es * 0.04, sy(0.43)),
            (cx + side * es * 0.14 * wing_w_scale, sy(0.35)),
            (cx + side * es * 0.26 * wing_w_scale, sy(0.28)),
            (cx + side * es * 0.31 * wing_w_scale, sy(0.39)),
            (cx + side * es * 0.22 * wing_w_scale, sy(0.54)),
            (cx + side * es * 0.08, sy(0.56)),
        ]
        de.polygon(wing_pts, fill=178)

        n_prim = 11
        for k in range(n_prim):
            t = k / (n_prim - 1)
            # Swept upward V-shape for compact_v_wing
            ang = math.radians((-64.0 if compact_v_wing else -52.0) + t * (68.0 if compact_v_wing else 82.0))
            x0 = cx + side * es * (0.12 + 0.05 * math.cos(t * 1.4)) * wing_w_scale
            y0 = sy(0.38 + t * 0.13)
            flen = es * (0.235 - 0.070 * (t ** 1.3)) * (0.86 if compact_v_wing else 1.0)
            x1 = x0 + side * math.cos(ang) * flen
            y1 = y0 + math.sin(ang) * flen
            nx_p = -math.sin(ang) * side
            ny_p = math.cos(ang)
            w0 = es * 0.0135
            w1 = es * 0.0065
            blade = [
                (x0 - nx_p * w0, y0 - ny_p * w0),
                (x1 - nx_p * w1, y1 - ny_p * w1),
                (x1 + side * math.cos(ang) * es * 0.012, y1 + math.sin(ang) * es * 0.012),
                (x1 + nx_p * w1, y1 + ny_p * w1),
                (x0 + nx_p * w0, y0 + ny_p * w0),
            ]
            de.polygon(blade, fill=218 - k * 3)
            de.line([(x0, y0), (x1, y1)], fill=244, width=max(1, int(round(es * 0.0026))))
            de.line(
                [(x0 + nx_p * w0 * 0.92, y0 + ny_p * w0 * 0.92),
                 (x1 + nx_p * w1 * 0.92, y1 + ny_p * w1 * 0.92)],
                fill=88,
                width=max(1, int(round(es * 0.0022))),
            )

        for row in range(3):
            n_cov = 7 - row
            for j in range(n_cov):
                u = j / max(n_cov - 1, 1)
                fx = cx + side * es * (0.08 + u * (0.19 - row * 0.03)) * wing_w_scale
                fy = sy(0.375 + row * 0.036 - u * 0.052)
                fang = math.radians(side * (-28.0 + u * 42.0))
                fl = es * (0.029 - row * 0.003)
                fw = es * (0.0125 - row * 0.001)
                tip_x = fx + side * math.cos(fang) * fl * 0.65
                tip_y = fy + math.sin(fang) * fl * 0.65 + fl * 0.55
                cov_poly = [
                    (fx - fw, fy),
                    (fx, fy - fl * 0.35),
                    (fx + fw, fy),
                    (tip_x + fw * 0.5, tip_y),
                    (tip_x, tip_y + fl * 0.25),
                    (tip_x - fw * 0.5, tip_y),
                ]
                de.polygon(cov_poly, fill=224 - row * 12, outline=96)

    # Tail feathers fan
    for k in range(9):
        t = (k - 4) / 4.0
        ang = math.radians(90.0 - t * 24.0)
        x0 = cx + t * es * 0.036
        y0 = sy(0.655)
        flen = es * (0.165 - abs(t) * 0.028)
        x1 = x0 + math.cos(ang) * flen
        y1 = y0 + math.sin(ang) * flen
        nx_p = -math.sin(ang)
        ny_p = math.cos(ang)
        w = es * 0.014
        de.polygon(
            [(x0 - nx_p * w, y0 - ny_p * w),
             (x1 - nx_p * w * 0.7, y1 - ny_p * w * 0.7),
             (x1 + math.cos(ang) * es * 0.012, y1 + math.sin(ang) * es * 0.012),
             (x1 + nx_p * w * 0.7, y1 + ny_p * w * 0.7),
             (x0 + nx_p * w, y0 + ny_p * w)],
            fill=210,
        )
        de.line([(x0, y0), (x1, y1)], fill=242, width=max(1, int(round(es * 0.0026))))
        de.line([(x0 - nx_p * w, y0 - ny_p * w), (x1 - nx_p * w * 0.7, y1 - ny_p * w * 0.7)],
                fill=90, width=max(1, int(round(es * 0.002))))

    # Eagle neck & head (facing viewer's left / heraldic dexter)
    neck_pts = [
        (cx - es * 0.055, sy(0.445)),
        (cx - es * 0.052, sy(0.365)),
        (cx - es * 0.028, sy(0.320)),
        (cx + es * 0.032, sy(0.325)),
        (cx + es * 0.052, sy(0.380)),
        (cx + es * 0.055, sy(0.445)),
    ]
    de.polygon(neck_pts, fill=232)
    de.ellipse([cx - es * 0.058, sy(0.298), cx + es * 0.026, sy(0.368)], fill=242)
    beak_pts = [
        (cx - es * 0.045, sy(0.312)),
        (cx - es * 0.095, sy(0.326)),
        (cx - es * 0.102, sy(0.348)),
        (cx - es * 0.084, sy(0.338)),
        (cx - es * 0.042, sy(0.342)),
    ]
    de.polygon(beak_pts, fill=235)
    de.ellipse([cx - es * 0.034, sy(0.318), cx - es * 0.016, sy(0.334)], fill=95)
    de.ellipse([cx - es * 0.029, sy(0.322), cx - es * 0.021, sy(0.330)], fill=248)

    for side in (-1.0, 1.0):
        de.polygon(
            [(cx + side * es * 0.06, sy(0.60)),
             (cx + side * es * 0.13, sy(0.66)),
             (cx + side * es * 0.11, sy(0.72)),
             (cx + side * es * 0.04, sy(0.66))],
            fill=218,
        )
        for t_idx in range(-1, 2):
            tx0 = cx + side * es * 0.115
            ty0 = sy(0.705)
            tx1 = tx0 + side * es * (0.026 + t_idx * 0.008)
            ty1 = ty0 + es * (0.026 - abs(t_idx) * 0.006)
            de.line([(tx0, ty0), (tx1, ty1)], fill=242, width=max(2, int(round(es * 0.009))))

    # Olive branch (viewer's left)
    branch_pts = [
        (cx - es * 0.075, sy(0.745)),
        (cx - es * 0.155, sy(0.705)),
        (cx - es * 0.235, sy(0.625)),
        (cx - es * 0.290, sy(0.550)),
    ]
    de.line(branch_pts, fill=225, width=max(2, int(round(es * 0.007))))
    leaf_specs = [
        (-0.135, 0.70, -135), (-0.165, 0.73, 145),
        (-0.180, 0.66, -120), (-0.210, 0.69, 155),
        (-0.215, 0.61, -110), (-0.245, 0.64, 160),
        (-0.250, 0.57, -105), (-0.280, 0.60, 165),
        (-0.270, 0.535, -95), (-0.305, 0.555, 175),
        (-0.295, 0.505, -125),
    ]
    for lx_f, ly_f, lang in leaf_specs:
        lx = cx + lx_f * es
        ly = sy(ly_f)
        la = math.radians(lang)
        lr1, lr2 = es * 0.024, es * 0.0095
        leaf_poly = []
        for p_i in range(12):
            th = 2.0 * math.pi * p_i / 12.0
            px_l = math.cos(th) * lr1
            py_l = math.sin(th) * lr2
            rx = px_l * math.cos(la) - py_l * math.sin(la)
            ry = px_l * math.sin(la) + py_l * math.cos(la)
            leaf_poly.append((lx + rx, ly + ry))
        de.polygon(leaf_poly, fill=236, outline=115)
    for ox_f, oy_f in [(-0.17, 0.685), (-0.23, 0.625), (-0.265, 0.575), (-0.20, 0.655)]:
        orad = es * 0.0085
        de.ellipse([cx + ox_f * es - orad, sy(oy_f) - orad, cx + ox_f * es + orad, sy(oy_f) + orad], fill=248)

    # 13 arrows bundle (viewer's right)
    for k in range(13):
        t = (k - 6) / 6.0
        ang = math.radians(-42.0 + t * 14.0)
        mx = cx + es * 0.140 + t * es * 0.009
        my = sy(0.700) + t * es * 0.009
        ax0 = mx - math.cos(ang) * es * 0.090
        ay0 = my - math.sin(ang) * es * 0.090
        ax1 = mx + math.cos(ang) * es * 0.140
        ay1 = my + math.sin(ang) * es * 0.140
        de.line([(ax0, ay0), (ax1, ay1)], fill=222, width=max(1, int(round(es * 0.0038))))
        nx_a = -math.sin(ang)
        ny_a = math.cos(ang)
        tip = (ax1 + math.cos(ang) * es * 0.017, ay1 + math.sin(ang) * es * 0.017)
        de.polygon(
            [tip,
             (ax1 - nx_a * es * 0.0075, ay1 - ny_a * es * 0.0075),
             (ax1 + nx_a * es * 0.0075, ay1 + ny_a * es * 0.0075)],
            fill=246,
        )
        de.line(
            [(ax0, ay0), (ax0 - nx_a * es * 0.010 - math.cos(ang) * es * 0.014, ay0 - ny_a * es * 0.010 - math.sin(ang) * es * 0.014)],
            fill=235,
            width=max(1, int(round(es * 0.0025))),
        )
        de.line(
            [(ax0, ay0), (ax0 + nx_a * es * 0.010 - math.cos(ang) * es * 0.014, ay0 + ny_a * es * 0.010 - math.sin(ang) * es * 0.014)],
            fill=235,
            width=max(1, int(round(es * 0.0025))),
        )

    # Layer 3: Center Escutcheon Shield (13 alternating vertical pales + horizontal chief)
    shield = Image.new("L", (s, s), 0)
    ds = ImageDraw.Draw(shield)
    sh_top = sy(0.435)
    sh_mid = sy(0.565)
    sh_bot = sy(0.680)
    sh_w = es * 0.095
    shield_poly = [
        (cx - sh_w, sh_top),
        (cx + sh_w, sh_top),
        (cx + sh_w, sh_mid),
        (cx + sh_w * 0.80, sh_mid + es * 0.055),
        (cx + sh_w * 0.42, sh_bot - es * 0.022),
        (cx, sh_bot),
        (cx - sh_w * 0.42, sh_bot - es * 0.022),
        (cx - sh_w * 0.80, sh_mid + es * 0.055),
        (cx - sh_w, sh_mid),
    ]
    ds.polygon(shield_poly, fill=140)
    stripe_layer = Image.new("L", (s, s), 130)
    dsl = ImageDraw.Draw(stripe_layer)
    chief_y = sh_top + es * 0.068
    n_pales = 13
    pale_w = (2.0 * sh_w) / n_pales
    for p_i in range(n_pales):
        px0 = cx - sh_w + p_i * pale_w
        px1 = px0 + pale_w
        val = 236 if (p_i % 2 == 0) else 105
        dsl.rectangle([px0, chief_y, px1, sh_bot], fill=val)
    dsl.rectangle([cx - sh_w, sh_top, cx + sh_w, chief_y], fill=115)
    for hy in range(int(sh_top), int(chief_y), max(2, int(round(es * 0.005)))):
        dsl.line([(cx - sh_w, hy), (cx + sh_w, hy)], fill=148, width=1)
    sh_mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(sh_mask).polygon(shield_poly, fill=255)
    sh_arr = np.where(np.asarray(sh_mask) > 128, np.asarray(stripe_layer), np.asarray(shield))
    shield = Image.fromarray(sh_arr.astype(np.uint8), mode="L")
    ds = ImageDraw.Draw(shield)
    ds.line(shield_poly + [shield_poly[0]], fill=248, width=max(2, int(round(es * 0.0085))))
    ds.line([(cx - sh_w, chief_y), (cx + sh_w, chief_y)], fill=248, width=max(2, int(round(es * 0.007))))

    # Layer 4: "E PLURIBUS UNUM" undulating ribbon in eagle's beak
    ribbon = Image.new("L", (s, s), 0)
    dr = ImageDraw.Draw(ribbon)
    rib_top_pts = []
    rib_bot_pts = []
    rib_half_w = es * (0.215 if compact_v_wing else 0.255)
    for i in range(41):
        u = -1.0 + 2.0 * (i / 40.0)
        rx = cx + u * rib_half_w
        wave = math.cos(u * math.pi * 0.85) * es * 0.020
        ry = sy(0.352) + wave - abs(u) * es * 0.009
        rib_top_pts.append((rx, ry - es * 0.016))
        rib_bot_pts.append((rx, ry + es * 0.016))
    rib_poly = rib_top_pts + list(reversed(rib_bot_pts))
    dr.polygon(rib_poly, fill=226)
    dr.line(rib_top_pts, fill=248, width=max(1, int(round(es * 0.0035))))
    dr.line(rib_bot_pts, fill=145, width=max(1, int(round(es * 0.0035))))

    rib_font = _load_font(max(10, int(round(es * 0.022))), bold=True)
    motto = "E PLURIBUS UNUM"
    n_ch = len(motto)
    for i, ch in enumerate(motto):
        if ch == " ":
            continue
        u = -0.82 + 1.64 * (i / max(n_ch - 1, 1))
        rx = cx + u * rib_half_w
        wave = math.cos(u * math.pi * 0.85) * es * 0.020
        ry = sy(0.352) + wave - abs(u) * es * 0.009
        tile_sz = max(24, int(round(es * 0.044)))
        t_im = Image.new("L", (tile_sz, tile_sz), 0)
        td = ImageDraw.Draw(t_im)
        bb = td.textbbox((0, 0), ch, font=rib_font)
        td.text(((tile_sz - (bb[2] - bb[0])) * 0.5 - bb[0], (tile_sz - (bb[3] - bb[1])) * 0.5 - bb[1]),
                ch, fill=255, font=rib_font)
        du = 0.02
        dy = (math.cos((u + du) * math.pi * 0.85) - math.cos((u - du) * math.pi * 0.85)) * es * 0.020
        dx = 2.0 * du * rib_half_w
        ang = -math.degrees(math.atan2(dy, dx))
        t_rot = t_im.rotate(ang, resample=Image.Resampling.BICUBIC)
        ox = int(round(rx - tile_sz * 0.5))
        oy = int(round(ry - tile_sz * 0.5))
        x0, y0 = max(0, ox), max(0, oy)
        x1, y1 = min(s, ox + tile_sz), min(s, oy + tile_sz)
        if x1 > x0 and y1 > y0:
            dst_c = np.asarray(ribbon.crop((x0, y0, x1, y1)), dtype=np.float32)
            src_c = np.asarray(t_rot.crop((x0 - ox, y0 - oy, x1 - ox, y1 - oy)), dtype=np.float32) / 255.0
            out_c = np.clip(dst_c * (1.0 - 0.72 * src_c), 0.0, 255.0).astype(np.uint8)
            ribbon.paste(Image.fromarray(out_c, mode="L"), (x0, y0))

    a_base = np.asarray(base, dtype=np.float32)
    a_crest = np.asarray(crest, dtype=np.float32)
    a_eagle = np.asarray(eagle, dtype=np.float32)
    a_shield = np.asarray(shield, dtype=np.float32)
    a_ribbon = np.asarray(ribbon, dtype=np.float32)

    relief = a_base.copy()
    relief = np.where(a_crest > 2, np.maximum(relief, a_crest), relief)
    relief = np.where(a_eagle > 8, a_eagle, relief)
    relief = np.where(a_shield > 8, a_shield, relief)
    relief = np.where(a_ribbon > 8, a_ribbon, relief)

    emblem_mask = np.clip((relief - 42.0) / 140.0, 0.0, 1.0)

    # Sharpened multi-level sculpted die-struck bevels (0.78 sharp + 0.22 domed bevel)
    sharp_u8 = Image.fromarray(np.clip(relief, 0, 255).astype(np.uint8), mode="L")
    bevel_soft = np.asarray(sharp_u8.filter(ImageFilter.GaussianBlur(radius=max(1.8, s / 800.0))), dtype=np.float32)
    relief = np.where(emblem_mask > 0.02, 0.78 * relief + 0.22 * bevel_soft, a_base)

    grain = (_fbm_2d(s, s, seed=77, octaves=(64, 128, 256)) - 0.5) * 5.0
    relief = np.clip(relief + grain * emblem_mask, 0.0, 255.0)

    relief_im = Image.fromarray(relief.astype(np.uint8), mode="L")
    return np.asarray(relief_im, dtype=np.float32), emblem_mask


def _brass_srgb_from_relief(relief: np.ndarray, emblem_mask: np.ndarray) -> Image.Image:
    """Derive photographic 22k champagne mirror-gold sRGB (#EEDBA4..#FFF6D0) with rich #4E3710..#6E501C crevices."""
    h_norm = np.clip(relief / 255.0, 0.0, 1.0)
    rel_u8 = Image.fromarray(np.clip(relief, 0, 255).astype(np.uint8), mode="L")
    blur_near = np.asarray(rel_u8.filter(ImageFilter.GaussianBlur(radius=max(3.0, relief.shape[0] / 160.0))), dtype=np.float32) / 255.0
    blur_wide = np.asarray(rel_u8.filter(ImageFilter.GaussianBlur(radius=max(7.0, relief.shape[0] / 72.0))), dtype=np.float32) / 255.0

    # Deep warm-bronze crevice shadows around eagle/shield/13-star glory/scroll/arrows
    cavity_near = np.clip((blur_near - h_norm) * 5.6, 0.0, 1.0)
    cavity_halo = np.clip((blur_wide - h_norm) * 2.8, 0.0, 1.0) * (1.0 - emblem_mask * 0.55)
    recess_in_emblem = np.clip((0.58 - h_norm) / 0.38, 0.0, 1.0) * emblem_mask
    ao_dark = np.clip(np.maximum(cavity_near, np.maximum(cavity_halo * 0.75, recess_in_emblem * 0.88)), 0.0, 1.0)

    # Rimless pale champagne mirror background (#EEDBA4) -> bright crests (#FFF6D0)
    disk_r, disk_g, disk_b = 238.0, 219.0, 164.0
    emb_r = 230.0 + 25.0 * h_norm
    emb_g = 208.0 + 38.0 * h_norm
    emb_b = 140.0 + 68.0 * (h_norm ** 1.25)

    r = disk_r * (1.0 - emblem_mask) + emb_r * emblem_mask
    g = disk_g * (1.0 - emblem_mask) + emb_g * emblem_mask
    b = disk_b * (1.0 - emblem_mask) + emb_b * emblem_mask

    # Deep warm-bronze crevice shadows (#4E3710..#6E501C = ~94, 68, 22)
    r = r * (1.0 - 0.80 * ao_dark) + 94.0 * (0.80 * ao_dark)
    g = g * (1.0 - 0.82 * ao_dark) + 68.0 * (0.82 * ao_dark)
    b = b * (1.0 - 0.88 * ao_dark) + 22.0 * (0.88 * ao_dark)

    rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB")


def generate_coat_of_arms(out_relief: str, out_srgb: str, size: int = 1024) -> None:
    ss = size * 2
    relief_ss, mask_ss = _render_coat_of_arms_emblem(ss, beaded_rim=False, compact_v_wing=True)
    relief_im = Image.fromarray(relief_ss.astype(np.uint8), mode="L").resize((size, size), Image.Resampling.LANCZOS)
    mask_im = Image.fromarray((mask_ss * 255.0).astype(np.uint8), mode="L").resize((size, size), Image.Resampling.LANCZOS)
    srgb_im = _brass_srgb_from_relief(np.asarray(relief_im, dtype=np.float32), np.asarray(mask_im, dtype=np.float32) / 255.0)
    relief_im.save(out_relief, format="PNG")
    srgb_im.save(out_srgb, format="PNG")


def generate_side_button(out_relief: str, out_srgb: str, size: int = 512) -> None:
    ss = size * 2
    relief_ss, mask_ss = _render_coat_of_arms_emblem(ss, beaded_rim=True, compact_v_wing=False)
    relief_im = Image.fromarray(relief_ss.astype(np.uint8), mode="L").resize((size, size), Image.Resampling.LANCZOS)
    mask_im = Image.fromarray((mask_ss * 255.0).astype(np.uint8), mode="L").resize((size, size), Image.Resampling.LANCZOS)
    srgb_im = _brass_srgb_from_relief(np.asarray(relief_im, dtype=np.float32), np.asarray(mask_im, dtype=np.float32) / 255.0)
    relief_im.save(out_relief, format="PNG")
    srgb_im.save(out_srgb, format="PNG")


def generate_gold_braid(out_relief: str, out_srgb: str, width: int = 1024, height: int = 256) -> None:
    """Tileable 1/2-inch Enlisted gold lace matching Crop 4:
    soft matte-satin woven two-vellum Army gold (#D6A035..#EBB94E, no harsh dark center split)
    with ~6 longitudinal woven horizontal ribs + bold, crisp gold sawtooth stitch-teeth along bottom edge.
    """
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    u = xx / float(width)         # 0..1 (exact X-tileable)
    v = 1.0 - yy / float(height)  # 0 at bottom (mohair seam), 1 at top (crown seam)

    # Soft two-vellum matte-satin profile (gentle satin fold at v=0.55, NO dark metallic split)
    lower_dome = np.maximum(np.sin(np.clip((v - 0.15) / 0.40, 0.0, 1.0) * math.pi), 0.0) ** 0.28
    upper_dome = np.maximum(np.sin(np.clip((v - 0.55) / 0.44, 0.0, 1.0) * math.pi), 0.0) ** 0.28
    band_domes = np.maximum(lower_dome, upper_dome)

    # ~6 fine longitudinal woven horizontal ribs across the two vellum halves + gentle satin cross-weave
    long_ribs = 0.5 + 0.5 * np.sin(np.clip((v - 0.15) / 0.84, 0.0, 1.0) * 2.0 * math.pi * 6.0)
    cross_weave = 0.5 + 0.5 * np.cos(u * 2.0 * math.pi * 40.0 + v * 2.0 * math.pi * 6.0)

    # Soft subtle satin fold crease at v=0.55 (gentle shading dip 0.78, not a harsh dark stripe!)
    soft_fold = 1.0 - 0.22 * np.exp(-((v - 0.55) / 0.022) ** 2)
    lower_seam = 1.0 - 0.18 * np.exp(-((v - 0.155) / 0.015) ** 2)
    lace_body = (0.56 + 0.20 * band_domes + 0.16 * long_ribs + 0.06 * cross_weave) * soft_fold * lower_seam

    # Bold crisp evenly-spaced gold sawtooth/zigzag stitch-teeth along the bottom edge (V=0.01..0.16)
    # 36 crisp teeth per tile (= 144 teeth around cap -> bold & unmistakable biting into dark mohair)
    n_teeth = 36.0
    t_phase = (u * n_teeth) % 1.0
    tooth_dist = np.abs(t_phase - 0.5)
    v_tooth_norm = np.clip((0.165 - v) / 0.150, 0.0, 1.0)  # 0 at top of tooth, 1 at tip
    half_w = 0.40 - 0.16 * v_tooth_norm
    tooth_x = np.clip((half_w - tooth_dist) / 0.075 + 0.5, 0.0, 1.0)
    tooth_v = np.clip((v - 0.010) / 0.018, 0.0, 1.0) * np.clip((0.170 - v) / 0.018, 0.0, 1.0)
    tooth_mask = tooth_x * tooth_v

    in_upper = np.clip((v - 0.145) / 0.018, 0.0, 1.0)
    gold_mask = np.maximum(in_upper, tooth_mask)

    h_field = np.where(in_upper > tooth_mask, lace_body * in_upper, 0.10 + 0.78 * tooth_mask)
    h_field = np.clip(h_field, 0.04, 0.96)

    noise = (_fbm_2d(height, width, seed=19, octaves=(16, 32, 64)) - 0.5) * 0.022
    h_field = np.clip(h_field + noise * gold_mask, 0.03, 0.98)

    Image.fromarray((h_field * 255.0).astype(np.uint8), mode="L").save(out_relief, format="PNG")

    # sRGB: rich saturated matte-satin Army gold (#B87B14..#E8AF2E, zero pale cream washout),
    # espresso-black (#14110F) in tooth notches
    t = np.clip((h_field - 0.42) / 0.52, 0.0, 1.0)
    gold_r = 184.0 + 48.0 * t
    gold_g = 123.0 + 52.0 * t
    gold_b = 20.0 + 26.0 * t

    dark_r, dark_g, dark_b = 20.0, 17.0, 15.0  # matches mohair_band #14110F cleanly!
    r = dark_r * (1.0 - gold_mask) + gold_r * gold_mask
    g = dark_g * (1.0 - gold_mask) + gold_g * gold_mask
    b = dark_b * (1.0 - gold_mask) + gold_b * gold_mask

    rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(out_srgb, format="PNG")


def generate_mohair_band(out_relief: str, out_srgb: str, width: int = 1024, height: int = 256) -> None:
    """XY-tileable warm dark espresso-charcoal (#201B18 mean) finer ribbed basketweave mohair band."""
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    # 40x8 basketweave cycles -> 80x16 fine tight ribbed mohair cords matching Crops 2 & 4
    nx = (xx / float(width)) * 40.0
    ny = (yy / float(height)) * 8.0

    ix = np.floor(nx * 2.0).astype(np.int32)
    iy = np.floor(ny * 2.0).astype(np.int32)
    fx = (nx * 2.0) % 1.0
    fy = (ny * 2.0) % 1.0

    is_horiz = ((ix + iy) % 2) == 0

    horiz_cord = (np.sin(fy * math.pi) ** 0.50) * (0.86 + 0.14 * np.sin(fx * math.pi))
    horiz_fibers = 0.08 * np.sin(fy * math.pi * 5.0)
    vert_cord = (np.sin(fx * math.pi) ** 0.50) * (0.86 + 0.14 * np.sin(fy * math.pi))
    vert_fibers = 0.08 * np.sin(fx * math.pi * 5.0)

    weave = np.where(is_horiz, horiz_cord + horiz_fibers, vert_cord + vert_fibers)
    edge_x = np.clip(np.minimum(fx, 1.0 - fx) / 0.10, 0.0, 1.0)
    edge_y = np.clip(np.minimum(fy, 1.0 - fy) / 0.10, 0.0, 1.0)
    cell_mask = edge_x * edge_y

    fuzz = (_fbm_2d(height, width, seed=55, octaves=(48, 96, 192)) - 0.5) * 0.08
    h_field = np.clip(0.08 + 0.86 * weave * (0.30 + 0.70 * cell_mask) + fuzz, 0.02, 0.98)

    Image.fromarray((h_field * 255.0).astype(np.uint8), mode="L").save(out_relief, format="PNG")

    # sRGB: deep espresso-black (#14110F = RGB 20, 17, 15 mean; #0A0908 crevices -> #1E1916 crests)
    r = 9.0 + 19.0 * h_field
    g = 7.5 + 16.0 * h_field
    b = 6.5 + 14.0 * h_field
    rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(out_srgb, format="PNG")


def generate_visor_stitch(out_relief: str, out_srgb: str, width: int = 1024, height: int = 256) -> None:
    """X-tileable glossy patent-leather visor with prominent 4 mm bound outer lip + super crisp,
    unmistakable dotted perimeter stitch row (Crop 5).
    """
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    u = xx / float(width)
    v = 1.0 - yy / float(height)  # 0 = outer visor rim edge, 1 = inner glossy visor top

    # Smooth glossy patent field (~0.40 baseline)
    h_field = np.full((height, width), 0.40, dtype=np.float32)

    # Prominent ~4 mm raised bound outer lip across v in [0.01, 0.40]
    welt_in = np.clip((v - 0.01) / 0.05, 0.0, 1.0)
    welt_out = np.clip((0.40 - v) / 0.04, 0.0, 1.0)
    welt_dome = np.maximum(np.sin(np.clip((v - 0.01) / 0.39, 0.0, 1.0) * math.pi), 0.0) ** 0.38
    h_field = h_field + 0.44 * welt_dome * welt_in * welt_out

    # Deep crisp bound-edge seam tuck at v = 0.405
    crease = np.exp(-((v - 0.405) / 0.016) ** 2)
    h_field -= 0.34 * crease

    # Super crisp, unmistakable dotted perimeter stitch row along v = 0.215 (28 bold discrete dots/tile)
    n_dots = 28.0
    st_phase = (u * n_dots) % 1.0
    dx = (st_phase - 0.5) * 1.0
    dy = (v - 0.215) / 0.070
    r2_dot = (dx / 0.24) ** 2 + (dy / 0.85) ** 2

    # Crisp dark recessed needle-dimple ring + bright raised glossy stitch dot center
    dimple_ring = np.exp(-((np.sqrt(r2_dot) - 0.95) / 0.32) ** 2)
    dot_bead = np.exp(-(r2_dot / 0.42))
    # Subtle continuous stitch channel line
    channel = np.exp(-((v - 0.215) / 0.022) ** 2)

    h_field -= 0.14 * channel
    h_field -= 0.38 * dimple_ring
    h_field += 0.54 * dot_bead

    grain = (_fbm_2d(height, width, seed=88, octaves=(64, 128)) - 0.5) * 0.012
    h_field = np.clip(h_field + grain, 0.02, 0.99)

    Image.fromarray((h_field * 255.0).astype(np.uint8), mode="L").save(out_relief, format="PNG")

    # sRGB: deep jet-black patent leather (#040405 in dimples -> #16161B on dotted stitch beads)
    r = 4.0 + 18.0 * h_field
    g = 4.0 + 18.0 * h_field
    b = 5.0 + 20.0 * h_field
    rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(out_srgb, format="PNG")


def generate_crown_wool(out_relief: str, out_srgb: str, size: int = 1024) -> None:
    """XY-tileable deep tailored Army Blue navy wool serge/elastique micro-twill (#111520..#191E2C)."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    u = xx / float(size)
    v = yy / float(size)

    # Steep ~60 deg Army wool serge 2x2 twill wale (exact integer periodic frequencies for seamless XY tiling)
    # 128 diagonal twill wales across width, 64 vertical cross-yarns
    twill_phase = (u * 128.0 + v * 64.0) % 1.0
    twill_rib = np.sin(twill_phase * 2.0 * math.pi)
    cross_yarn = np.cos(u * 2.0 * math.pi * 128.0) * np.cos(v * 2.0 * math.pi * 128.0)

    # Fine soft wool nap / micro-fuzz (tileable periodic blend + multi-octave fbm)
    fuzz = (_fbm_2d(size, size, seed=91, octaves=(64, 128, 256)) - 0.5) * 0.24
    h_field = np.clip(0.50 + 0.26 * twill_rib + 0.10 * cross_yarn + fuzz, 0.05, 0.95)

    Image.fromarray((h_field * 255.0).astype(np.uint8), mode="L").save(out_relief, format="PNG")

    # sRGB: near-black midnight navy wool serge (#080A12 troughs to #0D101B crests)
    t = np.clip(h_field, 0.0, 1.0)
    r = 7.5 + 6.0 * t
    g = 9.5 + 7.0 * t
    b = 16.5 + 11.0 * t
    rgb = np.stack([np.clip(r, 0, 255), np.clip(g, 0, 255), np.clip(b, 0, 255)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(out_srgb, format="PNG")


def generate_interior_liner(out_relief: str, out_srgb: str, size: int = 1024) -> None:
    """Polar interior crown liner: gold-foil crest center (r<=0.14), diamond-quilted satin (r<=0.365),
    and dark stitched leatherette sweatband rim (r=0.365..0.50+, filling to corners).
    """
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    nx = (xx - size * 0.5) / float(size)
    ny = (yy - size * 0.5) / float(size)
    r = np.sqrt(nx * nx + ny * ny)
    theta = np.arctan2(ny, nx)

    # 1) Midnight-navy diamond-quilted satin (base everywhere inside r <= 0.365)
    # Diamond grid rotated 45 deg
    d1 = (nx + ny) * 18.0
    d2 = (nx - ny) * 18.0
    f1 = np.abs((d1 % 1.0) - 0.5) * 2.0  # 0 at seam, 1 at center
    f2 = np.abs((d2 % 1.0) - 0.5) * 2.0
    puff = np.clip(np.minimum(f1, f2), 0.0, 1.0) ** 0.55
    quilt_seam = np.exp(-(np.minimum(f1, f2) / 0.09) ** 2)
    # Stitched dashes along the diamond seams
    dash = 0.5 + 0.5 * np.sin((d1 + d2) * math.pi * 4.0)
    quilt_h = np.clip(0.32 + 0.52 * puff - 0.22 * quilt_seam + 0.10 * quilt_seam * dash, 0.05, 0.95)

    # 2) Dark leatherette sweatband rim (r >= 0.365)
    leath_grain = _fbm_2d(size, size, seed=31, octaves=(64, 128, 256, 384))
    sweat_h = 0.42 + 0.16 * (leath_grain - 0.5)
    # Piping cord at inner transition r = 0.365
    piping = np.exp(-((r - 0.365) / 0.008) ** 2)
    sweat_h += 0.28 * piping
    # Concentric perimeter stitches on leather sweatband at r = 0.388 and r = 0.472
    st_ang = (theta * 72.0 / math.pi) % 1.0
    st_pill = np.clip(1.0 - (np.abs(st_ang - 0.5) / 0.32) ** 2.6, 0.0, 1.0)
    for r_st in (0.388, 0.472):
        gr = np.exp(-((r - r_st) / 0.0055) ** 2)
        th_r = np.exp(-((r - r_st) / 0.0032) ** 2)
        sweat_h = sweat_h - 0.14 * gr + 0.32 * st_pill * th_r
    sweat_h = np.clip(sweat_h, 0.04, 0.96)

    sweat_mask = np.clip((r - 0.358) / 0.014, 0.0, 1.0)
    liner_h = quilt_h * (1.0 - sweat_mask) + sweat_h * sweat_mask

    # 3) Center gold-foil stamped U.S. Army crest shield (r <= 0.140)
    crest_r_lim = 0.135
    crest_bg_mask = np.clip((crest_r_lim - r) / 0.008, 0.0, 1.0)
    # Smooth satin medallion backing under the gold foil
    liner_h = liner_h * (1.0 - crest_bg_mask) + 0.45 * crest_bg_mask

    # Draw crisp gold foil crest mask at 2x resolution
    foil_im = Image.new("L", (size, size), 0)
    df = ImageDraw.Draw(foil_im)
    cx = cy = size * 0.5
    # Double circular gold-foil frame rings
    for rr, rw in [(0.132, 0.0045), (0.120, 0.0025), (0.082, 0.0022)]:
        rad = size * rr
        df.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], outline=245, width=max(2, int(round(size * rw))))

    # Curved serif legend around medallion ring
    arc_font = _load_font(int(round(size * 0.023)), bold=True)
    _draw_curved_text(foil_im, "U.S. ARMY", cx, cy, size * 0.101, -90.0, 96.0, arc_font, 250, bottom=False)
    _draw_curved_text(foil_im, "SERVICE CAP", cx, cy, size * 0.102, 90.0, 118.0, arc_font, 240, bottom=True)

    # Mini Coat of Arms emblem in center (r <= 0.075)
    mini_sz = int(round(size * 0.16))
    mini_rel, mini_mask = _render_coat_of_arms_emblem(mini_sz * 2, beaded_rim=False)
    mini_foil = Image.fromarray((np.clip(mini_mask * 255.0, 0, 255)).astype(np.uint8), mode="L").resize(
        (mini_sz, mini_sz), Image.Resampling.LANCZOS
    )
    ox = int(round(cx - mini_sz * 0.5))
    oy = int(round(cy - mini_sz * 0.5))
    cur_crop = np.asarray(foil_im.crop((ox, oy, ox + mini_sz, oy + mini_sz)), dtype=np.uint8)
    foil_im.paste(Image.fromarray(np.maximum(cur_crop, np.asarray(mini_foil)), mode="L"), (ox, oy))

    foil_mask = np.asarray(foil_im, dtype=np.float32) / 255.0
    final_h = np.clip(liner_h + 0.34 * foil_mask, 0.02, 0.99)
    Image.fromarray((final_h * 255.0).astype(np.uint8), mode="L").save(out_relief, format="PNG")

    # sRGB composition:
    # - Deep midnight-navy quilted satin (#060912 in seams to #101830 on puffs, zero bright denim blue)
    sat_r = 6.0 + 10.0 * quilt_h
    sat_g = 9.0 + 15.0 * quilt_h
    sat_b = 18.0 + 30.0 * quilt_h

    # - Dark espresso-charcoal stitched leather sweatband (#241C18 to #382B24, crisp stitch highlight)
    lea_r = 28.0 + 36.0 * sweat_h
    lea_g = 22.0 + 28.0 * sweat_h
    lea_b = 19.0 + 24.0 * sweat_h

    base_r = sat_r * (1.0 - sweat_mask) + lea_r * sweat_mask
    base_g = sat_g * (1.0 - sweat_mask) + lea_g * sweat_mask
    base_b = sat_b * (1.0 - sweat_mask) + lea_b * sweat_mask

    # - Gold-foil crest stamp (#E6C05C..#F5D882)
    base_r = base_r * (1.0 - foil_mask) + 236.0 * foil_mask
    base_g = base_g * (1.0 - foil_mask) + 198.0 * foil_mask
    base_b = base_b * (1.0 - foil_mask) + 92.0 * foil_mask

    rgb = np.stack([np.clip(base_r, 0, 255), np.clip(base_g, 0, 255), np.clip(base_b, 0, 255)], axis=-1).astype(np.uint8)
    Image.fromarray(rgb, mode="RGB").save(out_srgb, format="PNG")


def build_all(out_dir: str = TEX_SRC_DIR) -> list[tuple[str, str, tuple[int, int]]]:
    os.makedirs(out_dir, exist_ok=True)
    specs = [
        ("coat_of_arms", generate_coat_of_arms, (1024, 1024)),
        ("side_button", generate_side_button, (512, 512)),
        ("gold_braid", generate_gold_braid, (1024, 256)),
        ("mohair_band", generate_mohair_band, (1024, 256)),
        ("visor_stitch", generate_visor_stitch, (1024, 256)),
        ("interior_liner", generate_interior_liner, (1024, 1024)),
        ("crown_wool", generate_crown_wool, (1024, 1024)),
    ]
    results: list[tuple[str, str, tuple[int, int]]] = []
    for stem, fn, dims in specs:
        p_rel = os.path.join(out_dir, f"{stem}_relief.png")
        p_srgb = os.path.join(out_dir, f"{stem}_srgb.png")
        fn(p_rel, p_srgb)
        results.append((p_rel, p_srgb, dims))
        print(f"Generated {stem}_relief.png & {stem}_srgb.png ({dims[0]}x{dims[1]})")
    build_ugc_atlas(out_dir=out_dir)
    return results


# ---------------------------------------------------------------------------
# Velum Forge v2.5 Roblox UGC Hero-Weighted 1024x1024 PBR Atlas (2x-SSAA)
# Single-source-of-truth UV boxes (u0, v0, u1, v1) in Blender UV space [0..1]
# ---------------------------------------------------------------------------
UGC_UV_BOXES: dict[str, tuple[float, float, float, float]] = {
    "medallion":      (0.012, 0.562, 0.432, 0.982),  # 430x430 (~9.3 px/mm on 46.5mm UGC disk!)
    "medallion_back": (0.448, 0.938, 0.492, 0.982),  # 45x45 back/rim of disk
    "button_l":       (0.448, 0.822, 0.542, 0.916),  # 96x96 left 11.8mm button
    "button_r":       (0.556, 0.822, 0.650, 0.916),  # 96x96 right 11.8mm button
    "strap":          (0.666, 0.878, 0.988, 0.982),  # 330x106 glossy patent chin strap
    "keeper_l":       (0.666, 0.812, 0.818, 0.864),  # 156x53 left keeper
    "keeper_r":       (0.834, 0.812, 0.988, 0.864),  # 156x53 right keeper
    "visor_top":      (0.448, 0.562, 0.988, 0.796),  # 553x240 glossy patent visor + 56 dotted stitches
    "gold_braid":     (0.012, 0.432, 0.988, 0.546),  # 999x117 matte-satin 2-vellum gold braid + sawtooth
    "mohair_band":    (0.012, 0.252, 0.988, 0.416),  # 999x168 coarse espresso-charcoal mohair
    "crown_side":     (0.012, 0.012, 0.412, 0.236),  # 410x229 navy wool twill + topstitched piping seam
    "crown_top":      (0.428, 0.012, 0.648, 0.236),  # 225x229 planar top crown deck (zero starburst)
    "liner_dome":     (0.664, 0.012, 0.874, 0.236),  # 215x229 quilted navy satin + U.S. Army seal
    "sweatband":      (0.890, 0.118, 0.988, 0.236),  # 100x121 stitched brown leatherette sweatband
    "undervisor":     (0.890, 0.012, 0.988, 0.104),  # 100x94 matte dark under-visor
}


def _height_to_opengl_normal(height_f: np.ndarray, strength: float = 4.0) -> np.ndarray:
    """Convert `[0..1]` float32 heightfield to OpenGL (`+X` right, `+Y` up, `+Z` out) uint8 RGB normal."""
    p = np.pad(height_f.astype(np.float32), ((1, 1), (1, 1)), mode="edge")
    # Scharr 3x3 gradient (note image y increases downward, so +Y up normal = +dH/dy_img)
    gx = (
        3.0 * p[:-2, 2:] + 10.0 * p[1:-1, 2:] + 3.0 * p[2:, 2:]
        - (3.0 * p[:-2, :-2] + 10.0 * p[1:-1, :-2] + 3.0 * p[2:, :-2])
    ) / 32.0
    gy = (
        3.0 * p[2:, :-2] + 10.0 * p[2:, 1:-1] + 3.0 * p[2:, 2:]
        - (3.0 * p[:-2, :-2] + 10.0 * p[:-2, 1:-1] + 3.0 * p[:-2, 2:])
    ) / 32.0
    nx = -gx * float(strength)
    ny = gy * float(strength)
    nz = np.ones_like(nx, dtype=np.float32)
    inv = 1.0 / np.sqrt(np.maximum(nx * nx + ny * ny + nz * nz, 1e-12))
    nx *= inv
    ny *= inv
    nz *= inv
    out = np.empty((height_f.shape[0], height_f.shape[1], 3), dtype=np.uint8)
    out[..., 0] = np.clip((nx * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out[..., 1] = np.clip((ny * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out[..., 2] = np.clip((nz * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return out


def _paste_padded_region(
    canvas_c: np.ndarray,
    canvas_n: np.ndarray,
    canvas_r: np.ndarray,
    canvas_m: np.ndarray,
    box: tuple[float, float, float, float],
    c_arr: np.ndarray,
    n_arr: np.ndarray,
    r_arr: np.ndarray,
    m_arr: np.ndarray,
    pad_px: int = 8,
) -> None:
    """Paste `(Color, Normal, Roughness, Metalness)` into Blender UV box `(u0,v0,u1,v1)` with edge bleed."""
    H, W = canvas_c.shape[:2]
    u0, v0, u1, v1 = box
    x0 = int(round(u0 * W))
    x1 = int(round(u1 * W))
    y0 = int(round((1.0 - v1) * H))
    y1 = int(round((1.0 - v0) * H))
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)

    def _rs(arr: np.ndarray, mode: str) -> np.ndarray:
        im = Image.fromarray(arr, mode=mode)
        if im.size != (bw, bh):
            im = im.resize((bw, bh), Image.Resampling.LANCZOS)
        return np.asarray(im, dtype=np.uint8)

    c_r = _rs(c_arr, "RGB")
    n_r = _rs(n_arr, "RGB")
    r_r = _rs(r_arr, "L")
    m_r = _rs(m_arr, "L")

    # Apply edge-clamp bleed padding strictly inside each box's gutter
    px0 = max(0, x0 - pad_px)
    py0 = max(0, y0 - pad_px)
    px1 = min(W, x1 + pad_px)
    py1 = min(H, y1 + pad_px)
    lx = x0 - px0
    rx = px1 - x1
    ty = y0 - py0
    by = py1 - y1

    canvas_c[py0:py1, px0:px1] = np.pad(c_r, ((ty, by), (lx, rx), (0, 0)), mode="edge")
    canvas_n[py0:py1, px0:px1] = np.pad(n_r, ((ty, by), (lx, rx), (0, 0)), mode="edge")
    canvas_r[py0:py1, px0:px1] = np.pad(r_r, ((ty, by), (lx, rx)), mode="edge")
    canvas_m[py0:py1, px0:px1] = np.pad(m_r, ((ty, by), (lx, rx)), mode="edge")


def build_ugc_atlas(out_dir: str = TEX_SRC_DIR, res: int = 1024) -> dict[str, str]:
    """Compose 2x-SSAA hero-weighted Roblox UGC PBR atlas (`Color`, `Normal`, `Roughness`, `Metalness`)."""
    os.makedirs(out_dir, exist_ok=True)
    ss = int(res) * 2  # 2x-SSAA (2048 -> Lanczos 1024)

    canvas_c = np.full((ss, ss, 3), (12, 15, 22), dtype=np.uint8)
    canvas_n = np.full((ss, ss, 3), (128, 128, 255), dtype=np.uint8)
    canvas_r = np.full((ss, ss), 210, dtype=np.uint8)
    canvas_m = np.zeros((ss, ss), dtype=np.uint8)

    def _load_pair(stem: str) -> tuple[np.ndarray, np.ndarray]:
        c = np.asarray(Image.open(os.path.join(out_dir, f"{stem}_srgb.png")).convert("RGB"), dtype=np.uint8)
        r = np.asarray(Image.open(os.path.join(out_dir, f"{stem}_relief.png")).convert("L"), dtype=np.uint8)
        return c, r

    def _scale_srgb_linear(rgb_u8: np.ndarray, gain: float = 1.0, tint_hex: str | None = None, tint_fac: float = 0.0) -> np.ndarray:
        f = rgb_u8.astype(np.float32) / 255.0
        lin = np.where(f <= 0.04045, f / 12.92, ((f + 0.055) / 1.055) ** 2.4)
        lin *= float(gain)
        if tint_hex and tint_fac > 0.0:
            th = tint_hex.lstrip("#")
            tr, tg, tb = (int(th[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
            t_lin = np.array([tr, tg, tb], dtype=np.float32)
            t_lin = np.where(t_lin <= 0.04045, t_lin / 12.92, ((t_lin + 0.055) / 1.055) ** 2.4)
            lin = lin * (1.0 - tint_fac) + (lin * t_lin[None, None, :]) * tint_fac
        lin = np.clip(lin, 0.0, 1.0)
        srgb = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * (lin ** (1.0 / 2.4)) - 0.055)
        return np.clip(srgb * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)

    # 1. Hero 38.1mm Rimless Coat of Arms Medallion (100% texture-only die-struck relief!)
    coa_c, coa_rel = _load_pair("coat_of_arms")
    coa_h = coa_rel.astype(np.float32) / 255.0
    coa_n = _height_to_opengl_normal(coa_h, strength=15.5)
    # Burnished crevice contrast so the stamped U.S. Coat of Arms pops crisply at both macro & 700px hero distances!
    recess = np.clip((0.46 - coa_h) / 0.46, 0.0, 1.0)
    ridge = np.clip((coa_h - 0.56) / 0.44, 0.0, 1.0)
    coa_c_f = coa_c.astype(np.float32)
    coa_c_f[..., 0] = np.clip(coa_c_f[..., 0] * (1.0 - 0.46 * recess + 0.08 * ridge), 0.0, 255.0)
    coa_c_f[..., 1] = np.clip(coa_c_f[..., 1] * (1.0 - 0.52 * recess + 0.07 * ridge), 0.0, 255.0)
    coa_c_f[..., 2] = np.clip(coa_c_f[..., 2] * (1.0 - 0.62 * recess + 0.05 * ridge), 0.0, 255.0)
    coa_c = coa_c_f.astype(np.uint8)
    # Mirror-polished 22k gold dome field (rough=0.020) vs burnished eagle recesses (rough=0.38) & satin feather peaks
    coa_r = np.clip((0.024 + 0.36 * recess + 0.14 * ridge * (1.0 - 0.45 * ridge)) * 255.0, 5.0, 255.0).astype(np.uint8)
    coa_m = np.full_like(coa_rel, 254, dtype=np.uint8)  # ~0.996 mirror metallic 22k gold
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["medallion"], coa_c, coa_n, coa_r, coa_m, pad_px=10)

    # Medallion back/rim solid mirror gold
    mb_c = np.full((64, 64, 3), (226, 204, 146), dtype=np.uint8)
    mb_n = np.full((64, 64, 3), (128, 128, 255), dtype=np.uint8)
    mb_r = np.full((64, 64), 22, dtype=np.uint8)
    mb_m = np.full((64, 64), 252, dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["medallion_back"], mb_c, mb_n, mb_r, mb_m, pad_px=8)

    # 2. Left & Right 11.8mm Side Buttons (separate non-overlapping boxes)
    btn_c, btn_rel = _load_pair("side_button")
    btn_h = btn_rel.astype(np.float32) / 255.0
    btn_n = _height_to_opengl_normal(btn_h, strength=8.0)
    btn_r = np.clip((0.32 - 0.26 * btn_h) * 255.0, 14.0, 255.0).astype(np.uint8)
    btn_m = np.full_like(btn_rel, 248, dtype=np.uint8)
    for k in ("button_l", "button_r"):
        _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES[k], btn_c, btn_n, btn_r, btn_m, pad_px=8)

    # 3. Glossy Black Patent Chin Strap & Twin Keepers
    st_c = np.full((128, 256, 3), (8, 9, 12), dtype=np.uint8)
    # Subtle micro-bevel along top & bottom edges of strap
    sy = np.linspace(0.0, 1.0, 128, dtype=np.float32)[:, None]
    st_h = np.clip(np.minimum(sy / 0.12, (1.0 - sy) / 0.12), 0.0, 1.0)
    st_h = np.broadcast_to(st_h, (128, 256)).copy()
    st_n = _height_to_opengl_normal(st_h, strength=2.2)
    st_r = np.full((128, 256), 18, dtype=np.uint8)  # 0.07 glossy patent
    st_m = np.zeros((128, 256), dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["strap"], st_c, st_n, st_r, st_m, pad_px=8)
    for k in ("keeper_l", "keeper_r"):
        _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES[k], st_c, st_n, st_r, st_m, pad_px=8)

    # 4. Glossy Patent Visor Top + Bound Edge Welt + 56 Unmistakable Dotted Perimeter Stitches!
    # Build high-resolution 1106x480 strip directly (v=0 outer lip -> v=1 brow inner edge)
    vw, vh = 1106, 480
    vx = np.linspace(0.0, 1.0, vw, dtype=np.float32)[None, :]
    # PIL y=0 is v=1 (inner brow), y=vh-1 is v=0 (outer curved lip!)
    vy_v = np.linspace(1.0, 0.0, vh, dtype=np.float32)[:, None]
    # Bound leather outer edge lip from v=0.00..0.155 with crisp inner welt groove at v=0.155
    welt_body = np.clip(1.0 - ((vy_v - 0.075) / 0.078) ** 2, 0.0, 1.0) * (vy_v <= 0.155)
    welt_groove = np.exp(-((vy_v - 0.162) / 0.015) ** 2)
    # 56 crisp fine thread stitches running inside the bound edge at v=0.102!
    # Keep relief gentle (~10-14 deg max normal tilt, NEVER 49 deg fish-eye mirror craters!)
    n_dots = 56
    dot_phase = (vx * n_dots) % 1.0
    du = (dot_phase - 0.5) / 0.24
    dv = (vy_v - 0.102) / 0.024
    d2 = du * du + dv * dv
    dot_pit = np.exp(-d2 * 1.65)
    dot_rim = np.exp(-((np.sqrt(d2) - 1.15) / 0.45) ** 2)
    vis_h = 0.52 + 0.09 * welt_body - 0.10 * welt_groove - 0.14 * dot_pit + 0.08 * dot_rim
    vis_h = np.clip(vis_h, 0.0, 1.0)
    vis_n = _height_to_opengl_normal(vis_h, strength=2.4)
    # Deep jet-black patent (#060709) with subtle fine stitch-thread sheen & zero glossy blister contrast
    vis_lum = np.clip(7.0 + 5.0 * welt_body + 8.0 * dot_rim - 3.0 * dot_pit, 4.0, 22.0)
    vis_c = np.stack([vis_lum, vis_lum * 1.02, vis_lum * 1.10], axis=-1).astype(np.uint8)
    # Smooth patent blade (rough=0.055), satin welt edge (rough=0.09), matte waxed thread stitches (rough=0.40)
    vis_r = np.clip((0.055 + 0.035 * welt_body + 0.34 * dot_pit + 0.10 * welt_groove) * 255.0, 14.0, 255.0).astype(np.uint8)
    vis_m = np.zeros((vh, vw), dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["visor_top"], vis_c, vis_n, vis_r, vis_m, pad_px=8)

    # 5. Gold Braid Strip (tiled 4x horizontally for crisp woven ribs + bold sawtooth teeth!)
    gb_c, gb_rel = _load_pair("gold_braid")
    gb_c_rich = _scale_srgb_linear(gb_c, gain=0.78, tint_hex="#D69B24", tint_fac=0.22)
    gb_c4 = np.tile(gb_c_rich, (1, 4, 1))
    gb_h4 = np.tile(gb_rel.astype(np.float32) / 255.0, (1, 4))
    gb_n4 = _height_to_opengl_normal(gb_h4, strength=7.5)
    gb_r4 = np.clip((0.66 - 0.18 * gb_h4) * 255.0, 90.0, 220.0).astype(np.uint8)
    gb_m4 = np.full(gb_h4.shape, 16, dtype=np.uint8)  # ~0.06 matte-satin rayon/nylon braid
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["gold_braid"], gb_c4, gb_n4, gb_r4, gb_m4, pad_px=8)

    # 6. Coarse Espresso-Charcoal Mohair Band Strip (tiled 4x horizontally!)
    mh_c, mh_rel = _load_pair("mohair_band")
    mh_c_deep = _scale_srgb_linear(mh_c, gain=0.88)
    mh_c4 = np.tile(mh_c_deep, (1, 4, 1))
    mh_h4 = np.tile(mh_rel.astype(np.float32) / 255.0, (1, 4))
    mh_n4 = _height_to_opengl_normal(mh_h4, strength=5.0)
    mh_r4 = np.clip((0.92 - 0.14 * mh_h4) * 255.0, 175.0, 245.0).astype(np.uint8)
    mh_m4 = np.zeros(mh_h4.shape, dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["mohair_band"], mh_c4, mh_n4, mh_r4, mh_m4, pad_px=8)

    # 7. Midnight-Navy Wool Serge Micro-Twill (Soft Matte Fine Wool Nap — ZERO diagonal moire aliasing!)
    cw_c, cw_rel = _load_pair("crown_wool")
    cw_c_deep = _scale_srgb_linear(cw_c, gain=0.72)
    # Build ultra-fine isotropic wool felt/serge micro-nap so 15cm macros show soft tailored cloth (no ridges!)
    ch_px, cw_px = cw_rel.shape
    cw_nap = _fbm_2d(ch_px, cw_px, seed=77, octaves=(64, 128, 256))
    cw_h = np.clip(0.5 + 0.18 * (cw_nap - 0.5), 0.0, 1.0)
    # Subtle topstitched crown piping seam along v=0.84 (just below outer rolled bullnose, matching Crop 1 & NB3 Normal!)
    cw_side_h = cw_h.copy()
    v_grid = np.linspace(1.0, 0.0, ch_px, dtype=np.float32)[:, None]
    u_grid = np.linspace(0.0, 1.0, cw_px, dtype=np.float32)[None, :]
    seam_groove = np.exp(-((v_grid - 0.84) / 0.009) ** 2)
    stitch_dash = 0.5 + 0.5 * np.cos(2.0 * math.pi * u_grid * 120.0)
    cw_side_h = np.clip(cw_side_h - 0.24 * seam_groove * (0.45 + 0.55 * stitch_dash), 0.0, 1.0)
    cw_side_c = np.clip(cw_c_deep.astype(np.float32) * (1.0 - 0.20 * seam_groove), 0.0, 255.0).astype(np.uint8)
    cw_side_n = _height_to_opengl_normal(cw_side_h, strength=1.15)
    cw_top_n = _height_to_opengl_normal(cw_h, strength=0.85)
    cw_r = np.clip((0.94 - 0.05 * cw_nap) * 255.0, 212.0, 248.0).astype(np.uint8)
    cw_m = np.zeros_like(cw_rel, dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["crown_side"], cw_side_c, cw_side_n, cw_r, cw_m, pad_px=8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["crown_top"], cw_c_deep, cw_top_n, cw_r, cw_m, pad_px=8)

    # 8. Hollow Interior Liner (Planar Quilted Navy Satin + U.S. Army Seal) & Sweatband
    ln_c, ln_rel = _load_pair("interior_liner")
    # Crop inner quilted dome region (r <= 0.37 around center -> [0.13..0.87])
    lh, lw = ln_c.shape[:2]
    i0, i1 = int(round(0.13 * lw)), int(round(0.87 * lw))
    dome_c = ln_c[i0:i1, i0:i1]
    dome_h = ln_rel[i0:i1, i0:i1].astype(np.float32) / 255.0
    dome_n = _height_to_opengl_normal(dome_h, strength=4.5)
    dome_r = np.clip((0.56 - 0.24 * dome_h) * 255.0, 65.0, 190.0).astype(np.uint8)
    # Metallic gold foil on crest text/eagle (bright yellow pixels in dome_c)
    gold_foil = ((dome_c[..., 0].astype(np.float32) > 130.0) & (dome_c[..., 1].astype(np.float32) > 105.0) & (dome_c[..., 2].astype(np.float32) < 95.0))
    dome_m = np.where(gold_foil, 210, 0).astype(np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["liner_dome"], dome_c, dome_n, dome_r, dome_m, pad_px=8)

    # Stitched leatherette sweatband strip
    sw_c = np.full((256, 256, 3), (38, 29, 25), dtype=np.uint8)
    sw_noise = _fbm_2d(256, 256, seed=108, octaves=(16, 32, 64))
    sy_sw = np.linspace(1.0, 0.0, 256, dtype=np.float32)[:, None]
    sx_sw = np.linspace(0.0, 1.0, 256, dtype=np.float32)[None, :]
    sw_stitch = np.exp(-((sy_sw - 0.18) / 0.025) ** 2) * (0.5 + 0.5 * np.cos(2.0 * math.pi * sx_sw * 32.0))
    sw_h = np.clip(0.5 + 0.14 * (sw_noise - 0.5) + 0.28 * sw_stitch, 0.0, 1.0)
    sw_c = np.clip(sw_c.astype(np.float32) * (0.85 + 0.30 * sw_noise[..., None]) + sw_stitch[..., None] * 18.0, 0.0, 255.0).astype(np.uint8)
    sw_n = _height_to_opengl_normal(sw_h, strength=3.5)
    sw_r = np.clip((0.46 + 0.12 * (1.0 - sw_noise)) * 255.0, 80.0, 180.0).astype(np.uint8)
    sw_m = np.zeros((256, 256), dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["sweatband"], sw_c, sw_n, sw_r, sw_m, pad_px=8)

    # 9. Matte Dark Under-Visor
    uv_c = np.full((128, 128, 3), (12, 16, 14), dtype=np.uint8)
    uv_n = np.full((128, 128, 3), (128, 128, 255), dtype=np.uint8)
    uv_r = np.full((128, 128), 152, dtype=np.uint8)  # 0.60 matte dark satin undervisor
    uv_m = np.zeros((128, 128), dtype=np.uint8)
    _paste_padded_region(canvas_c, canvas_n, canvas_r, canvas_m, UGC_UV_BOXES["undervisor"], uv_c, uv_n, uv_r, uv_m, pad_px=8)

    # Downsample cleanly 2x-SSAA (2048 -> 1024) with Lanczos and re-normalize Normal vectors!
    im_c = Image.fromarray(canvas_c, mode="RGB").resize((res, res), Image.Resampling.LANCZOS)
    im_n_raw = np.asarray(Image.fromarray(canvas_n, mode="RGB").resize((res, res), Image.Resampling.LANCZOS), dtype=np.float32)
    nvec = (im_n_raw / 255.0) * 2.0 - 1.0
    nlen = np.sqrt(np.maximum(np.sum(nvec * nvec, axis=-1, keepdims=True), 1e-12))
    nvec /= nlen
    im_n = Image.fromarray(np.clip((nvec * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8), mode="RGB")
    im_r = Image.fromarray(canvas_r, mode="L").resize((res, res), Image.Resampling.LANCZOS)
    im_m = Image.fromarray(canvas_m, mode="L").resize((res, res), Image.Resampling.LANCZOS)

    out_paths = {
        "Color": os.path.join(out_dir, "ugc_atlas_Color.png"),
        "Normal": os.path.join(out_dir, "ugc_atlas_Normal.png"),
        "Roughness": os.path.join(out_dir, "ugc_atlas_Roughness.png"),
        "Metalness": os.path.join(out_dir, "ugc_atlas_Metalness.png"),
    }
    im_c.save(out_paths["Color"], format="PNG")
    im_n.save(out_paths["Normal"], format="PNG")
    im_r.save(out_paths["Roughness"], format="PNG")
    im_m.save(out_paths["Metalness"], format="PNG")
    print(f"Generated 2x-SSAA {res}x{res} UGC PBR Atlas -> {out_dir}")
    return out_paths


def build_preview_sheet(out_path: str, src_dir: str = TEX_SRC_DIR) -> str:
    """Create a labeled 2x7 composite preview sheet showing sRGB (left) and Relief (right) for all 7 pairs."""
    stems = [
        ("coat_of_arms", "Coat of Arms Medallion (1024x1024)"),
        ("side_button", "Side Strap Button (512x512)"),
        ("gold_braid", "Enlisted Gold Braid (1024x256)"),
        ("mohair_band", "Coarse Mohair Band (1024x256)"),
        ("visor_stitch", "Patent Visor Welt & Stitch (1024x256)"),
        ("interior_liner", "Quilted Satin & Sweatband Liner (1024x1024)"),
        ("crown_wool", "Navy Wool Serge Micro-Twill (1024x1024)"),
    ]
    cw, ch = 512, 220
    pad = 18
    sheet_w = pad * 3 + cw * 2
    sheet_h = pad * (len(stems) + 1) + ch * len(stems)
    sheet = Image.new("RGB", (sheet_w, sheet_h), (18, 20, 26))
    draw = ImageDraw.Draw(sheet)
    font = _load_font(16, bold=True)

    for row, (stem, label) in enumerate(stems):
        y0 = pad + row * (ch + pad)
        im_srgb = Image.open(os.path.join(src_dir, f"{stem}_srgb.png")).convert("RGB")
        im_rel = Image.open(os.path.join(src_dir, f"{stem}_relief.png")).convert("RGB")

        # Fit keeping aspect ratio inside (cw, ch - 26)
        box_h = ch - 26
        for col, (im, tag) in enumerate([(im_srgb, "sRGB"), (im_rel, "Non-Color Relief")]):
            x0 = pad + col * (cw + pad)
            scale = min(cw / im.width, box_h / im.height)
            nw, nh = max(1, int(round(im.width * scale))), max(1, int(round(im.height * scale)))
            resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
            px = x0 + (cw - nw) // 2
            py = y0 + 24 + (box_h - nh) // 2
            draw.rectangle([x0, y0 + 22, x0 + cw, y0 + ch], fill=(10, 12, 16), outline=(55, 62, 78))
            sheet.paste(resized, (px, py))
            draw.text((x0 + 4, y0 + 2), f"{label} [{tag}]", fill=(225, 228, 236), font=font)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    sheet.save(out_path, format="PNG")
    return out_path


if __name__ == "__main__":
    build_all()
