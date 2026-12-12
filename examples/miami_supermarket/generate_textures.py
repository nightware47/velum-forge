r"""High-Resolution Bilingual Miami Supermarket 2D Signage, Window Posters, Ice Merchandiser,
Cooler Headers, Aisle Markers & Deli Menu Texture Generator for Sol Market — Miami.

Writes crisp sRGB PNG textures into `textures_src/` for Dual-UV (`GraphicUV`) mapping & 2K PBR baking.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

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


def _textured_bg(w: int, h: int, base_rgb: tuple[int, int, int], seed: int = 11, grain: float = 3.8) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.zeros((h, w, 3), dtype=np.float32)
    arr[..., 0], arr[..., 1], arr[..., 2] = base_rgb
    grad = np.linspace(1.07, 0.91, h, dtype=np.float32)[:, None]
    noise = rng.normal(0.0, grain, (h, w))
    out = arr * grad[..., None] + noise[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


def gen_main_marquee() -> None:
    """Primary front storefront bilingual cabinet sign: SOL MARKET — SUPERMERCADO & DELI."""
    w, h = 2048, 512
    img = _textured_bg(w, h, (14, 96, 76), seed=101, grain=3.2)
    draw = ImageDraw.Draw(img)

    # Cream inner panel framing + terracotta & mango-gold Miami borders
    draw.rectangle([16, 16, w - 16, h - 16], outline=(238, 174, 42), width=8)
    draw.rectangle([32, 32, w - 32, h - 32], fill=(246, 240, 228), outline=(196, 56, 40), width=6)

    # Left sun-emblem badge
    cx_s, cy_s = 215, h * 0.5
    draw.ellipse([cx_s - 108, cy_s - 108, cx_s + 108, cy_s + 108], fill=(14, 102, 80), outline=(234, 166, 34), width=8)
    draw.ellipse([cx_s - 66, cy_s - 66, cx_s + 66, cy_s + 66], fill=(238, 166, 30))
    draw.rectangle([cx_s - 78, cy_s + 24, cx_s + 78, cy_s + 40], fill=(198, 56, 40))
    draw.rectangle([cx_s - 64, cy_s + 48, cx_s + 64, cy_s + 60], fill=(246, 240, 228))

    # Right bilingual stamp
    cx_r = w - 215
    draw.rounded_rectangle([cx_r - 125, 118, cx_r + 125, h - 118], radius=18, fill=(198, 56, 40), outline=(234, 166, 34), width=5)
    f_badge = _font(["bahnschrift.ttf", "arialbd.ttf"], 54)
    f_badge_s = _font(["bahnschrift.ttf", "arialbd.ttf"], 34)
    _text_center(draw, cx_r, 188, "OPEN", f_badge, (250, 246, 238))
    _text_center(draw, cx_r, 248, "DAILY", f_badge, (248, 210, 88))
    _text_center(draw, cx_r, 320, "7AM - 11PM", f_badge_s, (250, 246, 238))

    # Main Title
    f_main = _font(["impact.ttf", "arialbd.ttf", "bahnschrift.ttf"], 164)
    f_sub = _font(["bahnschrift.ttf", "arialbd.ttf"], 52)
    f_tag = _font(["bahnschrift.ttf", "arialbd.ttf"], 38)

    _text_center(draw, w * 0.5 + 4, 178 + 4, "SOL MARKET", f_main, (186, 174, 152))
    _text_center(draw, w * 0.5, 178, "SOL MARKET", f_main, (14, 92, 74))

    # Red ribbon bar for SUPERMERCADO & CONVENIENCE
    draw.rounded_rectangle([395, 286, w - 395, 362], radius=10, fill=(196, 56, 40))
    _text_center(draw, w * 0.5, 324, "SUPERMERCADO  •  GROCERY  •  DELI", f_sub, (252, 248, 240))

    _text_center(
        draw, w * 0.5, 422,
        "FRESH PRODUCE  •  CARNICERIA  •  BAKERY  •  CAFE CUBANO  •  COLD DRINKS & ICE",
        f_tag, (32, 44, 42),
    )
    img.save(OUT_DIR / "sign_main_marquee.png")


def gen_canopy_department_strips() -> None:
    """Left and right awning fascia banners mounted cleanly on the emerald canopy front face."""
    specs = [
        ("sign_fascia_left.png", "FRESH PRODUCE  •  CARNICERIA  •  GROCERIES  •  JUICES", (248, 212, 92)),
        ("sign_fascia_right.png", "BAKERY  •  DELI  •  CAFE CUBANO  •  COLD DRINKS  •  HIELO", (248, 212, 92)),
    ]
    w, h = 1536, 192
    f = _font(["bahnschrift.ttf", "arialbd.ttf"], 56)
    for fname, label, col_txt in specs:
        img = _textured_bg(w, h, (16, 98, 78), seed=150, grain=2.5)
        draw = ImageDraw.Draw(img)
        draw.rectangle([0, 0, w, 18], fill=(198, 56, 40))
        draw.rectangle([0, h - 18, w, h], fill=(232, 168, 36))
        _text_center(draw, w * 0.5, h * 0.5, label, f, col_txt)
        img.save(OUT_DIR / fname)


def gen_window_posters() -> None:
    """Authentic Miami neighborhood supermarket window special posters mounted inside storefront glazing."""
    specs = [
        (
            "poster_produce.png",
            (18, 108, 74),
            (238, 174, 34),
            "FRESH MIAMI",
            "PRODUCE",
            "PLANTAINS  •  MANGOS",
            "AVOCADOS  •  LIMES",
            "$0.79 / LB",
        ),
        (
            "poster_cafe.png",
            (184, 48, 36),
            (244, 194, 62),
            "HOT DELI &",
            "CAFE CUBANO",
            "CUBAN SANDWICH $7.99",
            "COLADA • CORTADITO $1.75",
            "FRESH DAILY!",
        ),
        (
            "poster_drinks.png",
            (24, 78, 134),
            (244, 198, 54),
            "ICE COLD",
            "SODA & JUICE",
            "12-PACKS  •  MALTA",
            "JUGOS  •  WATER",
            "ALWAYS COLD!",
        ),
        (
            "poster_lotto.png",
            (210, 128, 18),
            (20, 96, 74),
            "FLORIDA",
            "ATM & SERVICES",
            "MONEY ORDERS • BILL PAY",
            "EBT / WIC ACCEPTED",
            "INSIDE!",
        ),
    ]
    w, h = 768, 1024
    f_top = _font(["bahnschrift.ttf", "arialbd.ttf"], 72)
    f_big = _font(["impact.ttf", "arialbd.ttf"], 114)
    f_mid = _font(["bahnschrift.ttf", "arialbd.ttf"], 48)
    f_prc = _font(["impact.ttf", "arialbd.ttf"], 98)

    for fname, bg_c, acc_c, t1, t2, l1, l2, prc in specs:
        img = _textured_bg(w, h, (248, 244, 234), seed=210, grain=2.4)
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, w - 20, h - 20], outline=bg_c, width=16)
        draw.rectangle([36, 36, w - 36, 370], fill=bg_c)
        _text_center(draw, w * 0.5, 130, t1, f_top, acc_c)
        _text_center(draw, w * 0.5, 255, t2, f_big, (252, 250, 246))

        _text_center(draw, w * 0.5, 480, l1, f_mid, (30, 36, 40))
        draw.rectangle([110, 536, w - 110, 542], fill=acc_c)
        _text_center(draw, w * 0.5, 606, l2, f_mid, (30, 36, 40))

        draw.rounded_rectangle([76, 710, w - 76, 930], radius=22, fill=acc_c, outline=bg_c, width=8)
        _text_center(draw, w * 0.5, 820, prc, f_prc, (20, 24, 28) if sum(acc_c) > 420 else (252, 250, 246))
        img.save(OUT_DIR / fname)


def gen_ice_box_and_vending() -> None:
    """Exterior commercial ICE / HIELO merchandiser header + cold drink vending graphic."""
    # Ice box header
    w, h = 1024, 384
    img = _textured_bg(w, h, (22, 108, 178), seed=301, grain=3.0)
    draw = ImageDraw.Draw(img)
    draw.rectangle([14, 14, w - 14, h - 14], outline=(232, 244, 252), width=8)
    # Subtle icicle zig-zag along top
    pts = [(22, 22)]
    for ix in range(22, w - 20, 64):
        pts.extend([(ix + 32, 82), (ix + 64, 22)])
    pts.append((w - 22, 22))
    draw.polygon(pts, fill=(214, 238, 252))

    f_ice = _font(["impact.ttf", "arialbd.ttf"], 144)
    _text_center(draw, w * 0.5 + 4, 184 + 4, "ICE  •  HIELO", f_ice, (10, 52, 92))
    _text_center(draw, w * 0.5, 184, "ICE  •  HIELO", f_ice, (252, 254, 255))
    # Auto-fitted subtitle strictly inside the white inner frame (`x in [36..w-36]`, ZERO left/right text clipping!)
    sub_txt = "CRYSTAL CLEAR BAGGED ICE  •  7 LB & 20 LB"
    sub_sz = 46
    f_sub = _font(["bahnschrift.ttf", "arialbd.ttf"], sub_sz)
    while sub_sz >= 20:
        f_sub = _font(["bahnschrift.ttf", "arialbd.ttf"], sub_sz)
        bb_s = draw.textbbox((0, 0), sub_txt, font=f_sub)
        if (bb_s[2] - bb_s[0]) <= (w - 84):
            break
        sub_sz -= 2
    _text_center(draw, w * 0.5, 308, sub_txt, f_sub, (204, 236, 252))
    img.save(OUT_DIR / "sign_ice_box.png")

    # Cold drink vending front graphic
    wv, hv = 768, 1280
    iv = _textured_bg(wv, hv, (192, 34, 36), seed=305, grain=3.0)
    dv = ImageDraw.Draw(iv)
    dv.rectangle([20, 20, wv - 20, hv - 20], outline=(248, 240, 224), width=10)
    dv.ellipse([104, 150, wv - 104, 620], fill=(246, 240, 228), outline=(238, 176, 38), width=12)
    f_v1 = _font(["impact.ttf", "arialbd.ttf"], 124)
    f_v2 = _font(["bahnschrift.ttf", "arialbd.ttf"], 62)
    f_v3 = _font(["bahnschrift.ttf", "arialbd.ttf"], 48)
    _text_center(dv, wv * 0.5, 330, "COLD", f_v1, (192, 34, 36))
    _text_center(dv, wv * 0.5, 455, "DRINKS", f_v1, (18, 92, 74))
    _text_center(dv, wv * 0.5, 760, "REFRESCOS FRIOS", f_v2, (252, 246, 232))
    _text_center(dv, wv * 0.5, 865, "SODA • AGUA • JUGOS", f_v3, (250, 214, 96))
    dv.rounded_rectangle([128, 975, wv - 128, 1140], radius=16, fill=(24, 30, 36), outline=(218, 224, 230), width=4)
    _text_center(dv, wv * 0.5, 1058, "$1.50  •  TAP / CASH", f_v3, (118, 240, 192))
    iv.save(OUT_DIR / "sign_vending.png")


def gen_interior_signage() -> None:
    """Deli/Bakery backlit menu board, cooler department valances, and bilingual aisle markers."""
    # 1. Deli & Cafe Cubano Menu Board
    w, h = 1536, 768
    img = _textured_bg(w, h, (26, 34, 32), seed=401, grain=3.2)
    draw = ImageDraw.Draw(img)
    draw.rectangle([18, 18, w - 18, h - 18], outline=(232, 168, 44), width=6)
    draw.rectangle([18, 18, w - 18, 148], fill=(16, 98, 76))
    f_hdr = _font(["impact.ttf", "arialbd.ttf"], 78)
    f_col = _font(["bahnschrift.ttf", "arialbd.ttf"], 46)
    f_itm = _font(["bahnschrift.ttf", "arialbd.ttf"], 36)
    _text_center(draw, w * 0.5, 84, "SOL DELI  •  BAKERY  •  CAFE CUBANO", f_hdr, (250, 246, 236))

    left_items = [
        ("CUBAN SANDWICH", "$8.49"),
        ("MEDIANOCHE", "$7.99"),
        ("PAN CON BISTEC", "$9.49"),
        ("ROPA VIEJA PLATE", "$10.99"),
        ("CHICKEN EMPANADA", "$2.50"),
    ]
    right_items = [
        ("CAFECITO / COLADA", "$1.75"),
        ("CORTADITO", "$2.25"),
        ("CAFE CON LECHE", "$3.25"),
        ("GUAVA PASTELITO", "$1.95"),
        ("FRESH CUBAN BREAD", "$2.49"),
    ]
    draw.text((76, 178), "HOT SANDWICHES & DELI", font=f_col, fill=(244, 186, 56))
    draw.text((810, 178), "CAFE CUBANO & BAKERY", font=f_col, fill=(238, 108, 86))
    draw.rectangle([76, 236, 720, 242], fill=(232, 168, 44))
    draw.rectangle([810, 236, w - 76, 242], fill=(214, 72, 54))
    draw.rectangle([766, 176, 770, h - 54], fill=(64, 78, 74))

    for i, (nm, pr) in enumerate(left_items):
        y = 274 + i * 86
        draw.text((76, y), nm, font=f_itm, fill=(242, 244, 240))
        bb = draw.textbbox((0, 0), pr, font=f_itm)
        draw.text((720 - (bb[2] - bb[0]), y), pr, font=f_itm, fill=(134, 234, 188))
    for i, (nm, pr) in enumerate(right_items):
        y = 274 + i * 86
        draw.text((810, y), nm, font=f_itm, fill=(242, 244, 240))
        bb = draw.textbbox((0, 0), pr, font=f_itm)
        draw.text((w - 76 - (bb[2] - bb[0]), y), pr, font=f_itm, fill=(248, 206, 98))
    img.save(OUT_DIR / "sign_deli_menu.png")

    # 2. Cooler Valance Banners (Dairy & Cold Beverages)
    wc, hc = 1536, 256
    fc = _font(["impact.ttf", "arialbd.ttf"], 92)
    for fname, title, bg in (
        ("sign_cooler_drinks.png", "COLD DRINKS  •  MALTA  •  BEBIDAS FRIAS", (18, 82, 134)),
        ("sign_cooler_dairy.png", "DAIRY  •  EGGS  •  FROZEN  •  LACTEOS", (16, 102, 78)),
    ):
        ic = _textured_bg(wc, hc, bg, seed=420, grain=2.5)
        dc = ImageDraw.Draw(ic)
        dc.rectangle([10, 10, wc - 10, hc - 10], outline=(244, 206, 84), width=6)
        _text_center(dc, wc * 0.5, hc * 0.5, title, fc, (250, 250, 246))
        ic.save(OUT_DIR / fname)

    # 3. Hanging Bilingual Aisle Markers (Aisles 1, 2, 3)
    wa, ha = 1024, 320
    f_num = _font(["impact.ttf", "arialbd.ttf"], 148)
    f_ais = _font(["bahnschrift.ttf", "arialbd.ttf"], 54)
    aisle_specs = [
        ("sign_aisle_1.png", "1", "DRINKS & JUICES", "BEBIDAS • CAFE • AGUA"),
        ("sign_aisle_2.png", "2", "RICE, BEANS & PASTA", "ARROZ • FRIJOLES • SALSAS"),
        ("sign_aisle_3.png", "3", "SNACKS & HOUSEHOLD", "GALLETAS • CEREAL • HOGAR"),
    ]
    for fname, num, en, es in aisle_specs:
        ia = _textured_bg(wa, ha, (246, 240, 228), seed=450 + int(num), grain=2.4)
        da = ImageDraw.Draw(ia)
        da.rectangle([12, 12, wa - 12, ha - 12], outline=(16, 98, 76), width=10)
        da.rectangle([22, 22, 236, ha - 22], fill=(198, 56, 40))
        _text_center(da, 129, ha * 0.5, num, f_num, (252, 248, 240))
        _text_center(da, 624, 114, en, f_ais, (16, 86, 68))
        da.rectangle([276, 168, wa - 48, 174], fill=(232, 168, 36))
        _text_center(da, 624, 228, es, f_ais, (64, 52, 42))
        ia.save(OUT_DIR / fname)

    # 4. POS Checkout Screen Graphic + Rear Loading Bay Receiving Sign
    wr, hr = 1024, 512
    ir = _textured_bg(wr, hr, (238, 236, 230), seed=480, grain=2.8)
    dr = ImageDraw.Draw(ir)
    dr.rectangle([16, 16, wr - 16, hr - 16], outline=(194, 42, 34), width=14)
    dr.rectangle([30, 30, wr - 30, 185], fill=(194, 42, 34))
    f_r1 = _font(["impact.ttf", "arialbd.ttf"], 98)
    f_r2 = _font(["bahnschrift.ttf", "arialbd.ttf"], 66)
    f_r3 = _font(["bahnschrift.ttf", "arialbd.ttf"], 46)
    _text_center(dr, wr * 0.5, 108, "RECEIVING / ENTREGAS", f_r1, (252, 250, 246))
    _text_center(dr, wr * 0.5, 286, "DELIVERIES ONLY  •  6AM - 4PM", f_r2, (24, 30, 34))
    _text_center(dr, wr * 0.5, 396, "SOL MARKET MIAMI  •  RING BELL AT DOOR", f_r3, (16, 98, 76))
    ir.save(OUT_DIR / "sign_receiving.png")

    wp, hp = 512, 384
    ip = Image.new("RGB", (wp, hp), (18, 28, 38))
    dp = ImageDraw.Draw(ip)
    dp.rectangle([0, 0, wp, 62], fill=(16, 108, 82))
    fp1 = _font(["bahnschrift.ttf", "arialbd.ttf"], 32)
    fp2 = _font(["consolab.ttf", "arialbd.ttf"], 26)
    dp.text((20, 14), "SOL MARKET POS — LANE ACTIVE", font=fp1, fill=(248, 250, 248))
    lines = [
        "PLANTAINS 2.4 LB       $1.89",
        "CAFE BUSTELO 10OZ      $4.99",
        "WHOLE MILK 1 GAL       $3.89",
        "CUBAN BREAD LOAF       $2.49",
        "MANGO NECTAR 6-PK      $5.49",
    ]
    for i, ln in enumerate(lines):
        dp.text((22, 84 + i * 40), ln, font=fp2, fill=(214, 236, 226))
    dp.rectangle([16, 294, wp - 16, 368], fill=(24, 42, 56), outline=(80, 220, 170), width=3)
    dp.text((28, 314), "TOTAL DUE:          $18.75", font=fp1, fill=(116, 246, 186))
    ip.save(OUT_DIR / "screen_pos.png")


def main() -> int:
    import sys

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gen_main_marquee()
    gen_canopy_department_strips()
    gen_window_posters()
    gen_ice_box_and_vending()
    gen_interior_signage()

    # Universal Velum Forge 2048x2048 16-SKU bilingual printed packaging & wrap-label atlas!
    eng_bl = str((Path(__file__).resolve().parent.parent.parent / "engine" / "blender").resolve())
    if eng_bl not in sys.path:
        sys.path.insert(0, eng_bl)
    import importlib.util

    spec_p = importlib.util.spec_from_file_location("vf_props_pil", Path(eng_bl) / "vflib" / "props.py")
    mod_p = importlib.util.module_from_spec(spec_p)
    spec_p.loader.exec_module(mod_p)
    mod_p.generate_product_label_atlas(str(OUT_DIR / "product_labels_atlas.png"))
    mod_p.generate_deli_packaging_atlas(str(OUT_DIR / "deli_packaging_atlas.png"))
    mod_p.generate_shipping_carton_atlas(str(OUT_DIR / "shipping_carton_atlas.png"))
    mod_p.generate_produce_scale_dial(str(OUT_DIR / "produce_scale_dial.png"), store_name="SOL MARKET")

    files = sorted(p.name for p in OUT_DIR.glob("*.png"))
    print(f"[Textures] Generated {len(files)} bilingual Miami supermarket textures in {OUT_DIR}: {files}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
