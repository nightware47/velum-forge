r"""Procedural 2K Crisp Graphic Texture & Packaging Atlas Generator for ZAP Flagship Store (Vice City).

Generates all bespoke ZAP streetwear signage, the full-height Miami teal/coral-pink serrated Art Deco
sunburst mural (`acs_04`-`acs_06`), digital LED campaign screens, POS & DAW displays, gallery-grade
crimson/gold office artwork, ZAP 5x Platinum record plaque, JetCar Miami chrome-splatter livery,
true 3-panel-per-colorway 2K shoebox box-net atlas, and realistic stacked-fold streetwear tee atlas.
"""
from __future__ import annotations

import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFont

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_DIR = os.path.join(THIS_DIR, "textures_src")
os.makedirs(TEX_DIR, exist_ok=True)


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\impact.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\bahnschrift.ttf",
    ]
    for p in candidates:
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _draw_centered(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font, fill, stroke_w: int = 0, stroke_fill=None) -> None:
    bbox = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_w)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(
        (cx - 0.5 * tw - bbox[0], cy - 0.5 * th - bbox[1]),
        text,
        font=font,
        fill=fill,
        stroke_width=stroke_w,
        stroke_fill=stroke_fill,
    )


def _draw_fitted(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str, max_size: int, fill, bold: bool = True, stroke_w: int = 0, stroke_fill=None) -> None:
    x0, y0, x1, y1 = box
    bw = max(10, x1 - x0)
    bh = max(10, y1 - y0)
    sz = max_size
    while sz >= 12:
        f = _font(sz, bold=bold)
        bb = draw.textbbox((0, 0), text, font=f, stroke_width=stroke_w)
        if (bb[2] - bb[0]) <= bw * 0.94 and (bb[3] - bb[1]) <= bh * 0.90:
            _draw_centered(draw, 0.5 * (x0 + x1), 0.5 * (y0 + y1), text, f, fill, stroke_w=stroke_w, stroke_fill=stroke_fill)
            return
        sz = int(sz * 0.90)
    f = _font(12, bold=bold)
    _draw_centered(draw, 0.5 * (x0 + x1), 0.5 * (y0 + y1), text, f, fill)


def gen_miami_sunburst_mural() -> None:
    """High-contrast 2048x1024 serrated Miami teal, magenta & obsidian Art Deco sunburst mural (acs_04-acs_06)."""
    W, H = 2048, 1024
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    bg = np.full((H, W, 3), [238.0, 235.0, 230.0], dtype=np.float32)

    # Rich, deep gallery mural palette matching acs_04/acs_05/acs_06 (deep teal & crimson shadow crests!)
    palette = np.array([
        [8, 66, 74],      # deep obsidian-teal shadow
        [20, 168, 162],   # saturated Miami turquoise
        [102, 224, 212],  # electric aqua highlight
        [246, 232, 236],  # crisp airbrushed blush-white rim
        [236, 92, 142],   # vivid coral-pink
        [136, 22, 66],    # deep burgundy-magenta trough
        [244, 152, 182],  # warm Miami rose highlight
        [14, 114, 118],   # rich teal-jade shadow
        [18, 22, 28],     # razor-sharp black spray-paint accent line
        [44, 198, 186],   # vivid seafoam teal
    ], dtype=np.float32)

    centers = [
        (W * 0.24, H * 0.58, 1.05, 0.0),
        (W * 0.66, H * 0.44, 0.96, 1.3),
        (W * 0.46, H * 0.92, 0.72, 2.4),
    ]

    out = bg.copy()
    rng = np.random.default_rng(42)
    grain = rng.normal(0.0, 3.8, (H, W, 1)).astype(np.float32)

    for cx, cy, scale, phase in centers:
        dx = (xx - cx) / (W * 0.42 * scale)
        dy = (yy - cy) / (H * 0.68 * scale)
        r = np.sqrt(dx * dx + dy * dy)
        ang = np.arctan2(dy, dx)
        # Expressive multi-harmonic feathered palm-wave serration
        serr1 = 0.052 * np.sin(22.0 * ang + 6.0 * r + phase) + 0.026 * np.cos(44.0 * ang - 4.0 * r)
        serr2 = 0.022 * np.sin(11.0 * ang + 11.0 * r - phase) + 0.010 * np.cos(66.0 * ang + 2.0 * r)
        r_mod = np.maximum(0.0, r + serr1 + serr2)

        band_pos = np.clip(r_mod * 8.6, 0.0, 9.999)
        band_idx = np.floor(band_pos).astype(np.int32)
        frac = band_pos - band_idx

        c0 = palette[band_idx % len(palette)]
        c1 = palette[(band_idx + 1) % len(palette)]
        # Crisp airbrushed drop-shadow right behind each scalloped feather crest
        crest_shadow = (1.0 - 0.34 * np.exp(-((frac - 0.07) / 0.07) ** 2))[..., None]
        blend = np.clip((frac - 0.16) / 0.84, 0.0, 1.0)[..., None]
        highlight = (0.86 + 0.22 * np.sin(frac * math.pi))[..., None]
        ring_col = np.clip((c0 * (1.0 - blend * 0.62) + c1 * (blend * 0.62)) * highlight * crest_shadow + grain, 0, 255)

        alpha = np.clip((1.16 - r_mod) * 16.0, 0.0, 1.0)[..., None]
        out = out * (1.0 - alpha) + ring_col * alpha

    # Subtle airy upper-right plaster fade behind spiral staircase (acs_04 composition)
    fade_ur = np.clip(((xx / W - 0.80) * 3.8 + (0.24 - yy / H) * 2.4), 0.0, 1.0)[..., None]
    out = out * (1.0 - fade_ur * 0.72) + bg * (fade_ur * 0.72)
    Image.fromarray(out.astype(np.uint8)).save(os.path.join(TEX_DIR, "mural_miami_sunburst.png"))


def gen_campaign_screens() -> None:
    """Widescreen ZAP digital wall screens, vertical LED totems, cashwrap promo, POS & studio DAW."""
    # 1. Widescreen campaign screen (1024x512)
    img = Image.new("RGB", (1024, 512), (10, 18, 24))
    d = ImageDraw.Draw(img)
    for y in range(512):
        t = y / 511.0
        r = int(12 + 30 * t + 36 * max(0.0, t - 0.55))
        g = int(42 + 98 * (1.0 - abs(t - 0.45) * 1.4))
        b = int(68 + 88 * (1.0 - t * 0.4))
        d.line([(0, y), (1024, y)], fill=(max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))))
    for rad in range(120, 480, 42):
        d.arc([512 - rad, 260 - rad, 512 + rad, 260 + rad], 190, 350, fill=(242, 88, 164), width=4)
    d.rectangle([28, 28, 996, 484], outline=(232, 190, 88), width=5)
    d.rectangle([42, 42, 982, 470], outline=(62, 224, 198), width=2)
    _draw_fitted(d, (80, 72, 944, 248), "ZAP", 168, (248, 214, 114), stroke_w=4, stroke_fill=(14, 20, 26))
    _draw_fitted(d, (90, 250, 934, 340), "VICE CITY FLAGSHIP", 64, (248, 250, 252))
    d.rectangle([220, 365, 804, 428], fill=(236, 74, 155))
    _draw_fitted(d, (230, 370, 794, 424), "COLLINS AVE  •  EXCLUSIVE DROPS", 34, (255, 255, 255))
    img.save(os.path.join(TEX_DIR, "screen_campaign_wide.png"))

    # 2. Vertical sneaker-wall LED totem (512x1024)
    img = Image.new("RGB", (512, 1024), (10, 22, 28))
    d = ImageDraw.Draw(img)
    for y in range(1024):
        t = y / 1023.0
        col = (
            int(12 + 200 * (t ** 2.1)),
            int(160 * (1.0 - 0.55 * t) + 28),
            int(172 * (1.0 - 0.25 * t) + 32),
        )
        d.line([(0, y), (512, y)], fill=col)
    for i in range(-4, 10):
        y0 = 280 + i * 70
        d.polygon([(0, y0), (512, y0 - 110), (512, y0 - 85), (0, y0 + 25)], fill=(18, 30, 38))
    d.rectangle([22, 22, 490, 1002], outline=(240, 204, 106), width=5)
    _draw_fitted(d, (40, 60, 472, 220), "ZAP", 148, (252, 222, 128), stroke_w=3, stroke_fill=(12, 16, 22))
    _draw_fitted(d, (40, 225, 472, 295), "FOOTWEAR LAB", 44, (255, 255, 255))
    d.rounded_rectangle([58, 360, 454, 650], radius=24, fill=(14, 24, 32), outline=(64, 228, 200), width=4)
    d.polygon([(95, 575), (415, 575), (425, 540), (355, 515), (275, 435), (175, 445), (125, 515), (92, 545)], fill=(246, 248, 250))
    d.polygon([(92, 575), (420, 575), (415, 605), (95, 605)], fill=(46, 214, 190))
    d.polygon([(200, 510), (320, 535), (285, 558), (185, 532)], fill=(238, 78, 156))
    _draw_fitted(d, (54, 700, 458, 790), "LIMITED EDITION", 48, (255, 255, 255))
    _draw_fitted(d, (54, 795, 458, 865), "SOUTH BEACH DROP", 36, (250, 224, 130))
    d.rectangle([72, 900, 440, 962], fill=(242, 242, 244))
    _draw_fitted(d, (80, 906, 432, 956), "673 COLLINS AVE", 32, (16, 22, 28))
    img.save(os.path.join(TEX_DIR, "screen_totem_vertical.png"))

    # 3. Cashwrap digital promo board (1024x512)
    img = Image.new("RGB", (1024, 512), (16, 22, 28))
    d = ImageDraw.Draw(img)
    for y in range(512):
        t = y / 511.0
        d.line([(0, y), (1024, y)], fill=(int(18 + 14 * t), int(28 + 38 * t), int(36 + 34 * t)))
    d.rectangle([20, 20, 1004, 492], outline=(230, 192, 96), width=4)
    d.rectangle([38, 38, 360, 474], fill=(24, 148, 138))
    _draw_fitted(d, (52, 70, 346, 200), "ZAP", 118, (252, 224, 128))
    _draw_fitted(d, (52, 210, 346, 280), "VIP CLUB", 46, (255, 255, 255))
    _draw_fitted(d, (52, 310, 346, 420), "EARN REWARDS\nON EVERY DROP", 30, (236, 248, 246))
    _draw_fitted(d, (395, 64, 972, 165), "CHECKOUT & PICKUP", 54, (250, 250, 252))
    rows = [
        ("EXCLUSIVE SNEAKERS", "SIZE RUNS 6 - 14"),
        ("ZAP GRAPHIC TEES", "2 FOR $30"),
        ("VICE HOODIES & CAPS", "NEW SEASON"),
        ("COMMUNITY STUDIO", "BOOK FREE SESSION"),
    ]
    for idx, (k, v) in enumerate(rows):
        ry = 195 + idx * 66
        d.line([(395, ry + 54), (968, ry + 54)], fill=(54, 72, 84), width=2)
        _draw_fitted(d, (395, ry, 710, ry + 48), k, 28, (220, 232, 236))
        _draw_fitted(d, (715, ry, 970, ry + 48), v, 28, (242, 198, 92))
    img.save(os.path.join(TEX_DIR, "screen_cashwrap_promo.png"))

    # 4. POS Screen (512x512)
    img = Image.new("RGB", (512, 512), (24, 28, 34))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 512, 68], fill=(22, 152, 142))
    _draw_fitted(d, (16, 10, 360, 58), "ZAP POS  •  REG 01", 30, (255, 255, 255))
    d.rectangle([18, 86, 305, 420], fill=(242, 244, 247))
    items = [("ZAP AIR LOW TEAL", "$180.00"), ("GRAPHIC TEE 2PK", "$30.00"), ("VICE CAP GOLD", "$45.00"), ("TAX (7%)", "$17.85")]
    for i, (nm, pr) in enumerate(items):
        yy = 104 + i * 54
        d.text((30, yy), nm, font=_font(20, True), fill=(30, 34, 42))
        d.text((218, yy), pr, font=_font(20, True), fill=(20, 120, 112))
        d.line([(28, yy + 36), (294, yy + 36)], fill=(210, 214, 220), width=1)
    d.rectangle([18, 434, 305, 492], fill=(28, 38, 46))
    _draw_fitted(d, (26, 440, 298, 486), "TOTAL: $272.85", 28, (112, 242, 214))
    for r in range(4):
        for c in range(2):
            bx0 = 324 + c * 88
            by0 = 86 + r * 98
            col = (232, 82, 148) if (r == 3 and c == 1) else (48, 56, 68)
            d.rounded_rectangle([bx0, by0, bx0 + 78, by0 + 84], radius=10, fill=col, outline=(90, 105, 118), width=2)
    img.save(os.path.join(TEX_DIR, "screen_pos.png"))

    # 5. Studio DAW Screen (1024x512)
    img = Image.new("RGB", (1024, 512), (18, 20, 26))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1024, 52], fill=(30, 34, 44))
    _draw_fitted(d, (16, 8, 440, 44), "ZAP STUDIO PRO  •  128 BPM  •  REC", 24, (86, 232, 204))
    d.ellipse([962, 14, 988, 40], fill=(242, 54, 62))
    track_cols = [(44, 214, 188), (238, 78, 152), (242, 194, 72), (82, 168, 246), (168, 102, 242)]
    for t_i, tc in enumerate(track_cols):
        ty = 66 + t_i * 68
        d.rectangle([14, ty, 190, ty + 58], fill=(32, 36, 46), outline=(58, 64, 78), width=1)
        d.text((24, ty + 18), f"TRK {t_i+1:02d}", font=_font(22, True), fill=tc)
        d.rectangle([200, ty, 1006, ty + 58], fill=(24, 28, 36))
        for x in range(208, 998, 6):
            amp = int(4 + 22 * abs(math.sin(x * 0.045 + t_i * 1.7) * math.cos(x * 0.013 - t_i)))
            d.line([(x, ty + 29 - amp), (x, ty + 29 + amp)], fill=tc, width=3)
    for i in range(16):
        mx = 24 + i * 62
        h = int(20 + 55 * abs(math.sin(i * 0.7 + 0.5)))
        d.rectangle([mx, 412, mx + 44, 496], fill=(28, 32, 40))
        d.rectangle([mx + 6, 492 - h, mx + 38, 492], fill=(56, 224, 162) if h < 58 else (242, 184, 58))
    img.save(os.path.join(TEX_DIR, "screen_studio_daw.png"))

    # 6. Retail Gondola Topper ("ZAP GRAPHIC TEES • 2 FOR $30")
    img = Image.new("RGB", (1024, 256), (22, 24, 28))
    d = ImageDraw.Draw(img)
    d.rectangle([10, 10, 1014, 246], outline=(232, 192, 92), width=6)
    d.rectangle([24, 24, 210, 232], fill=(30, 190, 168))
    _draw_fitted(d, (32, 40, 202, 216), "ZAP", 88, (18, 22, 26))
    _draw_fitted(d, (236, 36, 990, 118), "GRAPHIC T-SHIRTS", 62, (238, 200, 104))
    _draw_fitted(d, (236, 126, 990, 224), "2 TEES FOR $30", 84, (255, 255, 255))
    img.save(os.path.join(TEX_DIR, "sign_graphic_tees.png"))

    # 7. Concrete Bench Brass Inlay Plaque
    img = Image.new("RGB", (512, 512), (186, 178, 166))
    rng = np.random.default_rng(7)
    arr = np.array(img, dtype=np.float32) + rng.normal(0, 7.0, (512, 512, 3))
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img)
    d.rectangle([24, 24, 488, 488], outline=(196, 156, 64), width=8)
    _draw_fitted(d, (56, 70, 456, 265), "ZAP", 168, (212, 170, 72), stroke_w=2, stroke_fill=(124, 92, 32))
    d.line([(96, 285), (416, 285)], fill=(198, 158, 66), width=6)
    _draw_fitted(d, (56, 305, 456, 405), "VICE CITY", 72, (212, 170, 72), stroke_w=2, stroke_fill=(124, 92, 32))
    _draw_fitted(d, (96, 412, 416, 460), "COLLINS AVE FLAGSHIP", 28, (132, 108, 52))
    img.save(os.path.join(TEX_DIR, "sign_bench_plaque.png"))

    # 8. Exterior Curved-Sail Sub-Wordmark Sign Plate ("VICE CITY" + orange accent square)
    img = Image.new("RGB", (1024, 256), (218, 209, 194))
    d = ImageDraw.Draw(img)
    d.rectangle([16, 16, 1008, 240], fill=(30, 34, 40), outline=(228, 190, 92), width=6)
    _draw_fitted(d, (44, 34, 835, 222), "VICE CITY", 142, (248, 248, 246))
    d.rectangle([865, 68, 965, 168], fill=(242, 101, 34))
    img.save(os.path.join(TEX_DIR, "sign_facade_sub.png"))


def gen_office_artworks() -> None:
    """Executive office museum-framed bold crimson/gold/obsidian Neo-Expressionist portrait & 5x Platinum plaque."""
    W, H = 1024, 1024
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    rng = np.random.default_rng(99)
    dist_c = np.sqrt(((xx - 512) / 512.0) ** 2 + ((yy - 430) / 512.0) ** 2)
    # Gallery crimson canvas with impasto horizontal brush texture
    brush = 6.0 * np.sin(yy * 0.18 + 2.0 * np.sin(xx * 0.02))
    r = np.clip(198 - 52 * dist_c + brush + rng.normal(0, 4.5, (H, W)), 0, 255)
    g = np.clip(22 - 8 * dist_c + rng.normal(0, 2.2, (H, W)), 0, 255)
    b = np.clip(28 - 8 * dist_c + rng.normal(0, 2.2, (H, W)), 0, 255)
    img = Image.fromarray(np.stack([r, g, b], axis=-1).astype(np.uint8))
    d = ImageDraw.Draw(img)

    # Dramatic dark-crimson Art Deco radial sunburst beams
    for a_deg in range(-78, 82, 11):
        rad = math.radians(a_deg - 90)
        x1 = 512 + 680 * math.cos(rad)
        y1 = 620 + 680 * math.sin(rad)
        x2 = 512 + 680 * math.cos(rad + 0.062)
        y2 = 620 + 680 * math.sin(rad + 0.062)
        d.polygon([(512, 620), (x1, y1), (x2, y2)], fill=(142, 14, 22))

    # Expressive Neo-Expressionist portrait bust + golden crown (acs_01 gallery centerpiece feel!)
    d.ellipse([212, 192, 812, 792], fill=(16, 16, 20), outline=(236, 198, 98), width=14)
    d.ellipse([246, 226, 778, 758], outline=(236, 198, 98), width=4)
    # Stylized broad-shouldered icon silhouette + gold chain
    d.polygon([(290, 745), (340, 560), (440, 520), (584, 520), (684, 560), (734, 745)], fill=(36, 34, 40), outline=(236, 198, 98))
    d.ellipse([416, 340, 608, 545], fill=(54, 42, 36), outline=(236, 198, 98), width=6)
    # Iconic dark aviator shades with teal/pink Miami sunset reflection
    d.rounded_rectangle([438, 412, 504, 456], radius=10, fill=(24, 196, 182), outline=(240, 204, 102), width=4)
    d.rounded_rectangle([520, 412, 586, 456], radius=10, fill=(238, 74, 154), outline=(240, 204, 102), width=4)
    d.line([(504, 426), (520, 426)], fill=(240, 204, 102), width=5)
    # Bold Basquiat-inspired 5-point golden crown floating above
    crown_pts = [
        (362, 336), (344, 232), (432, 290), (512, 204),
        (592, 290), (680, 232), (662, 336),
    ]
    d.polygon(crown_pts, fill=(242, 204, 102), outline=(255, 238, 178))
    d.rectangle([362, 336, 662, 360], fill=(242, 204, 102))
    # Heavy gold chain & ZAP medallion on chest
    d.arc([412, 470, 612, 660], 20, 160, fill=(242, 204, 102), width=12)
    d.ellipse([472, 622, 552, 702], fill=(242, 204, 102), outline=(255, 240, 180), width=4)
    bolt = [(518, 636), (492, 666), (512, 666), (502, 692), (534, 658), (514, 658)]
    d.polygon(bolt, fill=(18, 22, 28))

    _draw_fitted(d, (180, 820, 844, 945), "ZAP  •  VICE CITY", 76, (244, 208, 110), stroke_w=3, stroke_fill=(14, 14, 18))
    d.rectangle([36, 36, 988, 988], outline=(236, 198, 98), width=8)
    img.save(os.path.join(TEX_DIR, "art_office_portrait.png"))

    # 2. Framed ZAP 5x Platinum Record Plaque (1024x768)
    img = Image.new("RGB", (1024, 768), (22, 26, 34))
    d = ImageDraw.Draw(img)
    d.rectangle([28, 28, 996, 740], fill=(16, 20, 28), outline=(218, 184, 96), width=8)
    d.rectangle([48, 48, 976, 720], outline=(80, 214, 196), width=3)
    for cx, c_disc, c_lbl in [(320, (214, 222, 230), (32, 186, 170)), (704, (232, 196, 102), (232, 74, 148))]:
        d.ellipse([cx - 165, 92, cx + 165, 422], fill=c_disc, outline=(250, 250, 252), width=4)
        for rr in range(150, 65, -14):
            d.ellipse([cx - rr, 257 - rr, cx + rr, 257 + rr], outline=(145, 152, 162), width=2)
        d.ellipse([cx - 56, 201, cx + 56, 313], fill=c_lbl, outline=(24, 24, 28), width=3)
        d.ellipse([cx - 10, 247, cx + 10, 267], fill=(16, 20, 28))
    d.rectangle([168, 468, 856, 672], fill=(220, 186, 98), outline=(252, 232, 168), width=4)
    _draw_fitted(d, (190, 482, 834, 546), "ZAP RECORDS  •  5X PLATINUM", 44, (22, 22, 26))
    _draw_fitted(d, (190, 550, 834, 608), "PRESENTED TO ZAP VICE CITY FLAGSHIP", 30, (36, 32, 24))
    _draw_fitted(d, (190, 610, 834, 656), "OVER 5,000,000 STREAMS WORLDWIDE", 26, (54, 46, 30))
    img.save(os.path.join(TEX_DIR, "art_platinum_plaque.png"))


def gen_packaging_and_apparel_atlases() -> None:
    """2K Face-Matched Shoebox Box-Net Atlas, Realistic Stacked-Fold Tee Atlas & Exotic JetCar Livery."""
    # 1. ZAP Shoebox Box-Net Atlas (2048x2048 -> 4 quadrants, each quadrant has 3 dedicated non-cropped panels!)
    #    In PIL coords (y=0 top, y=1024 bottom -> UV v=1.0 top, v=0.0 bottom):
    #      - Top half (PIL y=[0..512], UV local v=[0.50..1.00]): Full crisp LID TOP (`ZAP` crest + border)
    #      - Bottom-left (PIL x=[0..512], y=[512..1024], UV local u=[0..0.50], v=[0..0.50]): FRONT/BACK END (SKU + Barcode)
    #      - Bottom-right (PIL x=[512..1024], y=[512..1024], UV local u=[0.50..1.00], v=[0..0.50]): LONG SIDE (`ZAP • VICE CITY`)
    img = Image.new("RGB", (2048, 2048), (242, 238, 232))
    d = ImageDraw.Draw(img)
    styles = [
        ((0, 0), (20, 24, 30), (34, 212, 188), "ZAP AIR LOW", "TEAL / WHITE • US 10.5"),
        ((1024, 0), (228, 66, 142), (248, 246, 248), "ZAP VICE HIGH", "CORAL / GOLD • US 11"),
        ((0, 1024), (218, 178, 76), (18, 22, 28), "ZAP GOLD EDITION", "BRASS / OBSIDIAN • US 9.5"),
        ((1024, 1024), (20, 146, 138), (250, 248, 244), "ZAP SOUTH BEACH", "AQUA / PINK • US 10"),
    ]
    for (ox, oy), bg, acc, title, sub in styles:
        ink_main = (252, 252, 252) if sum(bg) < 420 else (18, 22, 28)
        d.rectangle([ox, oy, ox + 1024, oy + 1024], fill=bg)
        # Panel A: Lid Top [ox..ox+1024, oy..oy+512]
        d.rectangle([ox + 26, oy + 26, ox + 998, oy + 486], outline=acc, width=10)
        d.rectangle([ox + 26, oy + 380, ox + 998, oy + 432], fill=acc)
        _draw_fitted(d, (ox + 120, oy + 58, ox + 904, oy + 362), "ZAP", 240, acc)
        _draw_fitted(d, (ox + 80, oy + 384, ox + 944, oy + 428), "VICE CITY FLAGSHIP  •  COLLINS AVE", 32, (18, 22, 28) if sum(acc) > 360 else (250, 250, 250))

        # Panel B: End Label w/ SKU & Barcode [ox..ox+512, oy+512..oy+1024]
        d.rectangle([ox + 18, oy + 530, ox + 494, oy + 1006], outline=acc, width=6)
        _draw_fitted(d, (ox + 34, oy + 548, ox + 478, oy + 634), title, 48, ink_main)
        d.rectangle([ox + 42, oy + 654, ox + 470, oy + 964], fill=(248, 248, 246), outline=(40, 44, 52), width=4)
        _draw_fitted(d, (ox + 56, oy + 672, ox + 456, oy + 746), sub, 32, (20, 24, 30))
        for bx in range(ox + 72, ox + 440, 10):
            w = 3 if ((bx // 10) % 3 == 0) else 6
            d.rectangle([bx, oy + 768, bx + w, oy + 924], fill=(16, 18, 22))

        # Panel C: Long Side Panel [ox+512..ox+1024, oy+512..oy+1024]
        d.rectangle([ox + 530, oy + 530, ox + 1006, oy + 1006], outline=acc, width=6)
        d.rectangle([ox + 530, oy + 736, ox + 1006, oy + 790], fill=acc)
        _draw_fitted(d, (ox + 556, oy + 564, ox + 980, oy + 720), "ZAP", 128, acc)
        _draw_fitted(d, (ox + 556, oy + 818, ox + 980, oy + 960), title, 44, ink_main)
    img.save(os.path.join(TEX_DIR, "zap_shoebox_atlas.png"))

    # 2. Streetwear Folded-Tee Stack Atlas (2048x2048 -> 4 colorways, each quadrant has:
    #      - Top [0..1024, 0..640] (UV local v=[0.375..1.0]): Crisp centered streetwear chest graphic (+Z top face!)
    #      - Bottom [0..1024, 640..1024] (UV local v=[0.0..0.375]): Realistic 5-layer folded cotton fabric stack edges!)
    img = Image.new("RGB", (2048, 2048), (240, 240, 240))
    d = ImageDraw.Draw(img)
    tees = [
        ((0, 0), (244, 244, 246), (22, 188, 170), (236, 76, 152), "ZAP", "MIAMI BEACH"),
        ((1024, 0), (196, 30, 42), (248, 248, 250), (240, 198, 86), "VICE", "COLLINS AVE"),
        ((0, 1024), (24, 28, 36), (242, 202, 92), (50, 214, 192), "ZAP", "FLAGSHIP '26"),
        ((1024, 1024), (38, 196, 180), (240, 88, 162), (255, 255, 255), "SOUTH", "BEACH CLUB"),
    ]
    for (ox, oy), bg, c1, c2, t1, t2 in tees:
        d.rectangle([ox, oy, ox + 1024, oy + 1024], fill=bg)
        # Fine jersey cotton knit rib grain across entire tile
        for y in range(oy, oy + 1024, 6):
            d.line([(ox, y), (ox + 1024, y)], fill=tuple(max(0, c - 7) for c in bg), width=2)
        # Top Face Chest Medallion [ox..ox+1024, oy..oy+640]
        cx, cy = ox + 512, oy + 290
        for rad, col in [(200, c1), (160, c2), (124, bg)]:
            d.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=col)
        _draw_fitted(d, (ox + 200, oy + 204, ox + 824, oy + 362), t1, 118, c1 if bg != c1 else (20, 20, 24))
        _draw_fitted(d, (ox + 160, oy + 505, ox + 864, oy + 605), t2, 64, c2 if sum(bg) < 350 else (24, 28, 36))
        # Side Faces: Realistic 5 Stacked Folded T-Shirt Layers with dark shadow folds [oy+640..oy+1024]!
        layer_h = 384 // 5
        for li in range(5):
            ly0 = oy + 640 + li * layer_h
            ly1 = ly0 + layer_h
            tint_shift = -8 if (li % 2 == 1) else 4
            lcol = tuple(max(0, min(255, c + tint_shift)) for c in bg)
            d.rectangle([ox, ly0, ox + 1024, ly1], fill=lcol)
            # Dark shadow seam line between stacked shirts + soft rounded fold highlight
            d.rectangle([ox, ly0, ox + 1024, ly0 + 9], fill=tuple(max(0, int(c * 0.58)) for c in bg))
            d.rectangle([ox, ly0 + 12, ox + 1024, ly0 + 20], fill=tuple(min(255, int(c * 1.07 + 8)) for c in bg))
            # Subtle hem stitch dash along each folded edge
            stitch_col = tuple(max(0, int(c * 0.80)) for c in bg)
            for sx in range(ox + 16, ox + 1008, 22):
                d.line([(sx, ly0 + layer_h // 2), (sx + 10, ly0 + layer_h // 2)], fill=stitch_col, width=2)
    img.save(os.path.join(TEX_DIR, "zap_apparel_atlas.png"))

    # 3. Exotic JetCar Miami Electric-Turquoise & Hot-Pink Chrome Splatter Livery (2048x1024, acs_02 & acs_05)
    #    UVMap layout on JetCar hull: u=0..1 wraps around hull girth (u=0.5 = hood/deck center!), v=0 (stern) -> v=1 (nose)!
    W, H = 2048, 1024
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = xx / W
    v = 1.0 - (yy / H)  # PIL top = UV v=1 (nose), PIL bottom = UV v=0 (stern)

    # Diagonal swept hot-pink stern/flanks colliding with electric Miami turquoise hood & front fenders!
    wave = 0.44 + 0.16 * np.sin(u * math.tau * 2.0) + 0.08 * np.cos(u * math.tau * 5.0 + v * 5.0) + 0.04 * np.sin((u + v) * 26.0)
    teal = np.array([18.0, 228.0, 186.0], dtype=np.float32)
    pink = np.array([244.0, 38.0, 162.0], dtype=np.float32)
    violet = np.array([148.0, 48.0, 224.0], dtype=np.float32)
    fac = np.clip((v - wave) * 8.5 + 0.5, 0.0, 1.0)[..., None]
    rim = np.exp(-((v - wave) * 15.0) ** 2)[..., None]
    col = pink * (1.0 - fac) + teal * fac
    col = col * (1.0 - rim * 0.72) + violet * (rim * 0.72)

    # Subtle metallic pearl flake sparkle
    rng = np.random.default_rng(123)
    flake = rng.normal(0.0, 4.5, (H, W, 1)).astype(np.float32)
    img_jc = Image.fromarray(np.clip(col + flake, 0, 255).astype(np.uint8))
    d = ImageDraw.Draw(img_jc)

    # Dynamic racing paint splatter & forward speed streaks along transition
    for _ in range(260):
        px = int(rng.uniform(0, W))
        u_p = px / W
        v_mid = 0.44 + 0.16 * math.sin(u_p * math.tau * 2.0)
        py_mid = int((1.0 - v_mid) * H)
        py = int(py_mid + rng.normal(0, 115))
        rad = int(rng.uniform(4, 26))
        sp_col = (248, 44, 168) if py < py_mid else (24, 234, 192)
        d.ellipse([px - rad, py - rad, px + rad, py + rad], fill=sp_col)

    # Crisp double gold-edged racing pinstripe along nose hood centerline (`u ~ 0.50`)
    d.rectangle([W // 2 - 22, 48, W // 2 - 12, int(H * 0.36)], fill=(244, 206, 104))
    d.rectangle([W // 2 + 12, 48, W // 2 + 22, int(H * 0.36)], fill=(244, 206, 104))
    # Nose ZAP crest emblem
    d.ellipse([W // 2 - 58, 92, W // 2 + 58, 208], fill=(16, 20, 26), outline=(244, 206, 104), width=6)
    _draw_fitted(d, (W // 2 - 44, 118, W // 2 + 44, 184), "ZAP", 42, (244, 206, 104))
    img_jc.save(os.path.join(TEX_DIR, "jetcar_livery.png"))


def main() -> None:
    gen_miami_sunburst_mural()
    gen_campaign_screens()
    gen_office_artworks()
    gen_packaging_and_apparel_atlases()
    files = sorted(os.listdir(TEX_DIR))
    print(f"Generated {len(files)} ZAP Flagship 2K graphic textures in {TEX_DIR}:")
    for fn in files:
        sz = os.path.getsize(os.path.join(TEX_DIR, fn))
        print(f"  - {fn} ({sz:,} bytes)")


if __name__ == "__main__":
    main()
