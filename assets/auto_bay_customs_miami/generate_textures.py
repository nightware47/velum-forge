r"""High-Resolution 2D Signage, Marquee, Pavement & Telemetry Texture Generator for Auto Bay Customs — Miami.

Generates crisp, photorealistic sRGB PNG assets into `textures_src/` for Dual-UV (`GraphicUV`) mapping
and dedicated 2K PBR Cycles baking.
"""
from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

THIS_DIR = Path(__file__).resolve().parent
OUT_DIR = THIS_DIR / "textures_src"


def _font(names: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fdir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for n in names:
        p = fdir / n
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_center(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font, fill) -> None:
    bb = draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    draw.text((cx - tw * 0.5 - bb[0], cy - th * 0.5 - bb[1]), text, font=font, fill=fill)


def _brushed_metal_bg(w: int, h: int, base_rgb: tuple[int, int, int], seed: int = 11, grain: float = 5.0) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.zeros((h, w, 3), dtype=np.float32)
    arr[..., 0], arr[..., 1], arr[..., 2] = base_rgb
    # Horizontal brushed aluminum streaks + subtle vertical lighting sheen
    streaks = rng.normal(0.0, grain, (h, 1)) + rng.normal(0.0, grain * 0.45, (h, w))
    grad = np.linspace(1.10, 0.88, h, dtype=np.float32)[:, None]
    out = arr * grad[..., None] + streaks[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


def _draw_deco_wings(draw: ImageDraw.ImageDraw, cx: float, cy: float, span: float, color: tuple[int, int, int]) -> None:
    """Crisp Miami Art Deco horizontal speed-line wings flanking a central diamond emblem."""
    # Center stepped diamond
    r = span * 0.085
    draw.polygon([(cx, cy - r), (cx + r * 1.15, cy), (cx, cy + r), (cx - r * 1.15, cy)], fill=color)
    for k, (dy, frac, th) in enumerate([(-r * 0.52, 1.0, 5), (0.0, 0.80, 4), (r * 0.52, 0.58, 3)]):
        x_in = cx + r * 1.45
        x_out = cx + span * 0.5 * frac
        draw.rectangle([x_in, cy + dy - th * 0.5, x_out, cy + dy + th * 0.5], fill=color)
        draw.rectangle([cx - (x_out - cx), cy + dy - th * 0.5, cx - (x_in - cx), cy + dy + th * 0.5], fill=color)


def gen_marquee_main_sign() -> None:
    w, h = 2048, 512
    img = _brushed_metal_bg(w, h, (26, 31, 38), seed=101, grain=4.2)
    draw = ImageDraw.Draw(img)

    # Outer double Art Deco border frame (Miami Cyan + Sunset Coral inner pinstripe)
    draw.rectangle([18, 18, w - 18, h - 18], outline=(0, 198, 214), width=6)
    draw.rectangle([34, 34, w - 34, h - 34], outline=(245, 114, 96), width=3)

    # Corner Art Deco stepped accents
    for sx in (52, w - 140):
        for sy in (52, h - 76):
            draw.rectangle([sx, sy, sx + 88, sy + 6], fill=(0, 198, 214))
            draw.rectangle([sx + 16, sy + 12, sx + 72, sy + 16], fill=(245, 114, 96))

    # Top deco wing accent
    _draw_deco_wings(draw, w * 0.5, 92, 620, (0, 206, 222))

    # Main bold architectural typography
    f_main = _font(["bahnschrift.ttf", "arialbd.ttf", "segoeuib.ttf"], 148)
    f_sub = _font(["bahnschrift.ttf", "arialbd.ttf", "segoeuib.ttf"], 42)
    _text_center(draw, w * 0.5 + 5, 242 + 5, "AUTO BAY CUSTOMS", f_main, (6, 9, 12))
    _text_center(draw, w * 0.5, 242, "AUTO BAY CUSTOMS", f_main, (248, 250, 252))

    # Thin divider bar
    draw.rectangle([190, 340, w - 190, 346], fill=(0, 198, 214))
    draw.rectangle([420, 346, w - 420, 350], fill=(245, 114, 96))

    # Subtitle
    _text_center(
        draw, w * 0.5, 412,
        "MIAMI  •  EXOTIC PERFORMANCE  •  BESPOKE WRAPS  •  FORGED WHEELS",
        f_sub, (186, 228, 236),
    )
    img.save(OUT_DIR / "marquee_main_sign.png")


def gen_bay_headers() -> None:
    specs = [
        ("bay_header_01.png", "01", "DETAILING & AERO LAB", (0, 204, 220)),
        ("bay_header_02.png", "02", "BESPOKE WRAPS & WHEELS", (248, 118, 98)),
        ("bay_header_03.png", "03", "PERFORMANCE & DYNO", (0, 204, 220)),
    ]
    w, h = 1024, 256
    f_num = _font(["bahnschrift.ttf", "arialbd.ttf"], 124)
    f_lbl = _font(["bahnschrift.ttf", "arialbd.ttf"], 54)
    for fname, num, label, accent in specs:
        img = _brushed_metal_bg(w, h, (24, 28, 34), seed=200 + int(num), grain=3.5)
        draw = ImageDraw.Draw(img)
        draw.rectangle([10, 10, w - 10, h - 10], outline=(78, 86, 98), width=4)
        draw.rectangle([14, h - 26, w - 14, h - 14], fill=accent)
        # Left number pill
        draw.rectangle([28, 28, 224, h - 42], fill=accent)
        _text_center(draw, 126, (28 + h - 42) * 0.5 - 4, num, f_num, (14, 18, 22))
        # Bay label
        _text_center(draw, 616, (28 + h - 42) * 0.5 - 2, label, f_lbl, (244, 247, 250))
        img.save(OUT_DIR / fname)


def gen_pylon_monument_sign() -> None:
    w, h = 1024, 2048
    img = _brushed_metal_bg(w, h, (24, 29, 36), seed=303, grain=4.0)
    draw = ImageDraw.Draw(img)

    # Outer architectural bronze/cyan Art Deco frame
    draw.rectangle([26, 26, w - 26, h - 26], outline=(0, 202, 218), width=8)
    draw.rectangle([46, 46, w - 46, h - 46], outline=(244, 114, 96), width=4)

    # Header Deco Emblem
    _draw_deco_wings(draw, w * 0.5, 175, 760, (0, 208, 224))

    f_big = _font(["bahnschrift.ttf", "arialbd.ttf"], 168)
    f_med = _font(["bahnschrift.ttf", "arialbd.ttf"], 114)
    f_city = _font(["bahnschrift.ttf", "arialbd.ttf"], 72)
    f_item = _font(["bahnschrift.ttf", "arialbd.ttf"], 54)
    f_addr = _font(["bahnschrift.ttf", "arialbd.ttf"], 52)

    _text_center(draw, w * 0.5, 365, "AUTO BAY", f_big, (248, 250, 252))
    _text_center(draw, w * 0.5, 515, "CUSTOMS", f_med, (0, 212, 228))

    # Coral accent pill for MIAMI
    draw.rounded_rectangle([240, 620, w - 240, 728], radius=14, fill=(235, 96, 80))
    _text_center(draw, w * 0.5, 674, "M I A M I", f_city, (252, 250, 248))

    # Horizontal divider
    draw.rectangle([100, 805, w - 100, 813], fill=(0, 202, 218))

    # Services list
    services = [
        "EXOTIC TUNING & DYNO",
        "BESPOKE VINYL WRAPS",
        "FORGED CONCAVE WHEELS",
        "CARBON FIBER AERO",
        "CERAMIC & PPF STUDIO",
    ]
    for idx, svc in enumerate(services):
        y = 925 + idx * 142
        draw.rounded_rectangle([96, y - 48, w - 96, y + 48], radius=10, fill=(34, 41, 50), outline=(64, 76, 90), width=2)
        draw.rectangle([96, y - 48, 114, y + 48], fill=(0, 204, 220) if idx % 2 == 0 else (244, 114, 96))
        _text_center(draw, w * 0.5 + 10, y, svc, f_item, (236, 242, 246))

    # Bottom address block
    draw.rectangle([100, 1690, w - 100, 1698], fill=(244, 114, 96))
    _text_center(draw, w * 0.5, 1790, "2840 NE 2ND AVE", f_addr, (242, 245, 248))
    _text_center(draw, w * 0.5, 1875, "WYNWOOD  •  MIAMI, FL", f_addr, (162, 218, 228))
    img.save(OUT_DIR / "pylon_monument_sign.png")


def gen_reception_emblem() -> None:
    w, h = 1024, 512
    img = _brushed_metal_bg(w, h, (20, 24, 30), seed=404, grain=3.2)
    draw = ImageDraw.Draw(img)
    draw.rectangle([18, 18, w - 18, h - 18], outline=(206, 170, 96), width=5)
    _draw_deco_wings(draw, w * 0.5, 110, 620, (206, 170, 96))
    f1 = _font(["bahnschrift.ttf", "arialbd.ttf"], 98)
    f2 = _font(["bahnschrift.ttf", "arialbd.ttf"], 54)
    f3 = _font(["bahnschrift.ttf", "arialbd.ttf"], 34)
    _text_center(draw, w * 0.5, 238, "AUTO BAY", f1, (246, 244, 238))
    _text_center(draw, w * 0.5, 336, "CUSTOMS  •  MIAMI", f2, (0, 212, 226))
    _text_center(draw, w * 0.5, 424, "BESPOKE AUTOMOTIVE ATELIER", f3, (214, 182, 116))
    img.save(OUT_DIR / "reception_emblem.png")


def gen_service_menu_board() -> None:
    w, h = 1024, 1536
    img = _brushed_metal_bg(w, h, (22, 26, 32), seed=505, grain=3.0)
    draw = ImageDraw.Draw(img)
    draw.rectangle([28, 28, w - 28, h - 28], outline=(206, 172, 102), width=4)
    f_hdr = _font(["bahnschrift.ttf", "arialbd.ttf"], 66)
    f_sub = _font(["bahnschrift.ttf", "arialbd.ttf"], 36)
    f_row = _font(["bahnschrift.ttf", "arialbd.ttf"], 42)
    f_desc = _font(["segoeui.ttf", "arial.ttf"], 28)

    _text_center(draw, w * 0.5, 118, "BESPOKE STUDIO MENU", f_hdr, (248, 248, 246))
    _text_center(draw, w * 0.5, 184, "AUTO BAY CUSTOMS  •  MIAMI, FLORIDA", f_sub, (0, 206, 222))
    draw.rectangle([88, 232, w - 88, 238], fill=(206, 172, 102))

    packages = [
        ("FULL COLOR-SHIFT WRAP", "$4,800+", "3M / Inozetek satin, metallic, or liquid chrome full-body wrap"),
        ("FORGED MONOBLOCK WHEELS", "$6,400+", "21-22\" CNC-machined 6061-T6 forged concave alloy set"),
        ("STAGE 3 TWIN-TURBO TUNE", "$9,200+", "Titanium downpipes, custom ECU calibration & dyno pull"),
        ("DRY CARBON AERO KIT", "$8,500+", "Front splitter, side skirts, rear diffuser & GT wing"),
        ("FULL BODY STEALTH PPF", "$6,900+", "10-mil self-healing paint protection film + 9H ceramic"),
        ("CALIPER & ROTOR UPGRADE", "$3,200+", "Custom powder-coated 6-piston calipers & drilled rotors"),
    ]
    for i, (title, price, desc) in enumerate(packages):
        y = 330 + i * 185
        draw.text((88, y), title, font=f_row, fill=(244, 246, 248))
        bb = draw.textbbox((0, 0), price, font=f_row)
        pw = bb[2] - bb[0]
        draw.text((w - 88 - pw, y), price, font=f_row, fill=(0, 210, 224) if i % 2 == 0 else (246, 124, 102))
        draw.text((88, y + 58), desc, font=f_desc, fill=(176, 186, 198))
        draw.rectangle([88, y + 120, w - 88, y + 123], fill=(56, 66, 78))

    img.save(OUT_DIR / "service_menu_board.png")


def gen_diag_screen_telemetry() -> None:
    w, h = 1024, 640
    img = Image.new("RGB", (w, h), (12, 16, 22))
    draw = ImageDraw.Draw(img)
    # Grid lines
    for gx in range(80, 960, 80):
        draw.line([(gx, 96), (gx, 540)], fill=(28, 38, 50), width=2)
    for gy in range(96, 541, 64):
        draw.line([(80, gy), (960, gy)], fill=(28, 38, 50), width=2)
    draw.rectangle([80, 96, 960, 540], outline=(68, 92, 114), width=3)

    # Header bar
    draw.rectangle([0, 0, w, 68], fill=(18, 24, 34))
    f_h = _font(["bahnschrift.ttf", "arialbd.ttf"], 32)
    f_s = _font(["bahnschrift.ttf", "arialbd.ttf"], 26)
    draw.text((30, 18), "AUTO BAY DYNO LAB  —  ECU TELEMETRY  |  842 WHP  /  718 LB-FT", font=f_h, fill=(0, 222, 236))

    # Horsepower curve (Miami Cyan) & Torque curve (Sunset Coral)
    hp_pts, tq_pts = [], []
    for k in range(60):
        t = k / 59.0
        x = 90 + t * 860
        hp = 520 - (390 * (t ** 1.35) * (1.0 - 0.08 * max(0.0, t - 0.85) * 6.0))
        tq = 470 - (320 * math.sin(math.pi * (0.15 + 0.78 * t)) ** 0.75)
        hp_pts.append((x, hp))
        tq_pts.append((x, tq))
    draw.line(hp_pts, fill=(0, 226, 242), width=6)
    draw.line(tq_pts, fill=(252, 116, 94), width=6)

    draw.text((90, 566), "RPM: 2000 — 8500    |    BOOST: 21.4 PSI    |    AFR: 11.8:1    |    IAT: 34 C", font=f_s, fill=(208, 222, 234))
    img.save(OUT_DIR / "diag_screen_telemetry.png")


def gen_road_textures() -> None:
    # 1. Main Miami Boulevard Asphalt with green bike lane + double yellow + dashed white lane
    w, h = 2048, 1024
    rng = np.random.default_rng(77)
    base = np.full((h, w, 3), (62, 65, 70), dtype=np.float32)
    agg = rng.normal(0.0, 8.5, (h, w))
    fine = rng.normal(0.0, 4.0, (h, w))
    arr = base + (agg + fine)[..., None]
    # Subtle longitudinal tire tracks
    y_norm = np.linspace(0.0, 1.0, h, dtype=np.float32)
    wear = (
        np.exp(-((y_norm - 0.36) / 0.055) ** 2)
        + np.exp(-((y_norm - 0.56) / 0.055) ** 2)
        + np.exp(-((y_norm - 0.78) / 0.055) ** 2)
    )
    arr -= wear[:, None, None] * 11.0

    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
    draw = ImageDraw.Draw(img)

    # Inner curb edge (v=0..0.20 => y=h..0.80*h in image space? PIL y=0 is top = UV v=1!)
    # Let's map UV v=0 -> south (building/curb side, y=h), UV v=1 -> north (road center, y=0)
    # Green Miami bike lane near curb (y = 770..960)
    bike_arr = np.array(img)
    bike_slice = bike_arr[770:968, :, :].astype(np.float32)
    bike_tint = np.array([26.0, 118.0, 74.0], dtype=np.float32)
    bike_arr[770:968, :, :] = np.clip(bike_slice * 0.35 + bike_tint * 0.65, 0, 255).astype(np.uint8)
    img = Image.fromarray(bike_arr, mode="RGB")
    draw = ImageDraw.Draw(img)

    # Crisp white bike-lane boundary lines
    draw.rectangle([0, 756, w, 774], fill=(224, 226, 228))
    draw.rectangle([0, 964, w, 980], fill=(224, 226, 228))

    # Dashed white lane separator at y = 415
    for dx in range(40, w, 240):
        draw.rectangle([dx, 408, dx + 130, 424], fill=(224, 226, 228))

    # Double yellow centerline near top (y = 78 & 108)
    draw.rectangle([0, 72, w, 90], fill=(228, 178, 36))
    draw.rectangle([0, 104, w, 122], fill=(228, 178, 36))

    img = img.filter(ImageFilter.GaussianBlur(radius=0.4))
    img.save(OUT_DIR / "road_miami_blvd.png")

    # 2. Cross-street & crosswalk asphalt
    ws, hs = 1024, 1024
    rng2 = np.random.default_rng(88)
    base2 = np.full((hs, ws, 3), (62, 65, 70), dtype=np.float32)
    arr2 = base2 + rng2.normal(0.0, 9.5, (hs, ws))[..., None]
    img2 = Image.fromarray(np.clip(arr2, 0, 255).astype(np.uint8), mode="RGB")
    draw2 = ImageDraw.Draw(img2)
    # Crosswalk white zebra stripes near v=0.80..0.95
    for x0 in range(90, ws - 90, 145):
        draw2.rectangle([x0, 96, x0 + 78, 290], fill=(226, 228, 230))
    # Stop bar
    draw2.rectangle([70, 340, ws - 70, 368], fill=(226, 228, 230))
    img2.save(OUT_DIR / "road_side_st.png")


def gen_street_signs() -> None:
    # Miami green street name blades
    for fname, name, blk in [
        ("sign_street_ne2nd.png", "NE 2ND AVE", "2800"),
        ("sign_street_28th.png", "NW 28TH ST", "200"),
    ]:
        w, h = 1024, 256
        img = Image.new("RGB", (w, h), (12, 92, 54))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle([14, 14, w - 14, h - 14], radius=22, outline=(244, 248, 246), width=10)
        f_st = _font(["bahnschrift.ttf", "arialbd.ttf"], 114)
        f_bl = _font(["bahnschrift.ttf", "arialbd.ttf"], 46)
        _text_center(draw, w * 0.45, h * 0.5, name, f_st, (248, 250, 248))
        _text_center(draw, w * 0.88, h * 0.34, blk, f_bl, (240, 246, 242))
        img.save(OUT_DIR / fname)

    # ONE WAY sign
    w, h = 1024, 384
    img = Image.new("RGB", (w, h), (22, 24, 26))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([14, 14, w - 14, h - 14], radius=24, outline=(240, 242, 244), width=10)
    # White arrow polygon
    draw.polygon([(90, 128), (690, 128), (690, 62), (930, 192), (690, 322), (690, 256), (90, 256)], fill=(244, 246, 248))
    f_ow = _font(["bahnschrift.ttf", "arialbd.ttf"], 108)
    _text_center(draw, 445, 192, "ONE WAY", f_ow, (18, 20, 22))
    img.save(OUT_DIR / "sign_one_way.png")

    # VIP Customer Parking Sign
    w, h = 768, 1024
    img = Image.new("RGB", (w, h), (242, 244, 246))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([20, 20, w - 20, h - 20], radius=32, outline=(24, 28, 34), width=14)
    draw.rounded_rectangle([42, 42, w - 42, 256], radius=18, fill=(24, 28, 34))
    f_t1 = _font(["bahnschrift.ttf", "arialbd.ttf"], 72)
    f_t2 = _font(["bahnschrift.ttf", "arialbd.ttf"], 84)
    f_t3 = _font(["bahnschrift.ttf", "arialbd.ttf"], 48)
    _text_center(draw, w * 0.5, 118, "AUTO BAY", f_t1, (248, 250, 252))
    _text_center(draw, w * 0.5, 198, "CUSTOMS MIAMI", f_t3, (0, 212, 226))
    _text_center(draw, w * 0.5, 420, "VIP CLIENT", f_t2, (24, 28, 34))
    _text_center(draw, w * 0.5, 530, "PARKING", f_t2, (24, 28, 34))
    _text_center(draw, w * 0.5, 640, "ONLY", f_t2, (206, 44, 38))
    draw.rectangle([90, 742, w - 90, 750], fill=(206, 44, 38))
    _text_center(draw, w * 0.5, 840, "UNAUTHORIZED VEHICLES", f_t3, (46, 52, 58))
    _text_center(draw, w * 0.5, 912, "TOWED AT OWNER EXPENSE", f_t3, (196, 38, 32))
    img.save(OUT_DIR / "sign_customers_only.png")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gen_marquee_main_sign()
    gen_bay_headers()
    gen_pylon_monument_sign()
    gen_reception_emblem()
    gen_service_menu_board()
    gen_diag_screen_telemetry()
    gen_road_textures()
    gen_street_signs()
    print(f"[generate_textures] Generated crisp 2D Miami signage & road textures -> {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
