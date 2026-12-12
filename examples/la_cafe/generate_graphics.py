"""Generate crisp programmatic 2D graphics for La Cafe (`textures_src/`) using Pillow.

Produces high-resolution artwork for Dual-UV (`GraphicUV`) mapping:
- Forest-green "La Cafe" scalloped awning banners (Ocean Dr front & 8th St side)
- Tan "the hotel @ 800" side entrance awning strip
- Dark charcoal "La Cafe" hostess podium emblem plaque
- Freestanding steel menu display sheet ("LA CAFE — Breakfast • Espresso • Cocktails")
- Interior chalkboard specials & espresso menu behind bar
- 8 distinct museum-quality Miami Art Deco / tropical botanical / cafe framed wall artworks
- Miami Beach street signage (ADA plaque, street corner markers, circular Cafe badge, curb stencil)
"""
from __future__ import annotations

import math
import os
from PIL import Image, ImageDraw, ImageFont

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_SRC = os.path.join(THIS_DIR, "textures_src")


def _font(size: int, bold: bool = False, serif: bool = False, italic: bool = False):
    candidates = []
    win_fonts = r"C:\Windows\Fonts"
    if serif and italic:
        candidates += ["georgiai.ttf", "timesi.ttf", "palai.ttf", "Gabriola.ttf"]
    elif serif and bold:
        candidates += ["georgiab.ttf", "timesbd.ttf", "palab.ttf"]
    elif serif:
        candidates += ["georgia.ttf", "times.ttf", "pala.ttf"]
    elif bold:
        candidates += ["arialbd.ttf", "segoeuib.ttf", "calibrib.ttf", "verdanab.ttf"]
    else:
        candidates += ["arial.ttf", "segoeui.ttf", "calibri.ttf", "verdana.ttf"]
    for fn in candidates:
        p = os.path.join(win_fonts, fn)
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _centered_text(draw: ImageDraw.ImageDraw, cx: float, cy: float, text: str, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw * 0.5 - bbox[0], cy - th * 0.5 - bbox[1]), text, font=font, fill=fill)


def _save(img: Image.Image, filename: str) -> str:
    os.makedirs(TEX_SRC, exist_ok=True)
    p = os.path.join(TEX_SRC, filename)
    img.save(p, "PNG")
    return p


def _make_awning_la_cafe(filename: str, w: int = 2048, h: int = 256, subtitle: str = "OCEAN DRIVE  •  MIAMI BEACH"):
    """Wide valance aspect (~8:1) with gracefully proportioned centered 'La Cafe' script logo."""
    img = Image.new("RGB", (w, h), (13, 82, 56))
    dr = ImageDraw.Draw(img)
    # Subtle vertical woven canvas texture ribs
    for x in range(0, w, 5):
        c = (11, 76, 51) if (x // 5) % 2 == 0 else (15, 87, 60)
        dr.line([(x, 0), (x, h)], fill=c, width=2)
    # Refined thin gold Deco border line near top and bottom of valance
    dr.line([(40, 18), (w - 40, 18)], fill=(214, 185, 118), width=3)
    dr.line([(40, h - 18), (w - 40, h - 18)], fill=(214, 185, 118), width=3)
    # Compact, un-stretched centered script/serif 'La Cafe' matching real valance scale!
    f_main = _font(118, serif=True, italic=True)
    f_sub = _font(28, bold=True)
    _centered_text(dr, w * 0.5 + 3, h * 0.44 + 3, "La Cafe", f_main, (6, 34, 22))
    _centered_text(dr, w * 0.5, h * 0.44, "La Cafe", f_main, (250, 246, 234))
    # Subtle ornamental gold flourishes flanking the title
    for side in (-1, 1):
        x0 = w * 0.5 + side * 245
        x1 = w * 0.5 + side * 430
        dr.line([(x0, h * 0.46), (x1, h * 0.46)], fill=(218, 190, 122), width=3)
        dr.ellipse([x1 - 6, h * 0.46 - 6, x1 + 6, h * 0.46 + 6], fill=(218, 190, 122))
    _centered_text(dr, w * 0.5, h * 0.80, subtitle, f_sub, (232, 222, 192))
    return _save(img, filename)


def _make_awning_hotel800():
    w, h = 1536, 256
    img = Image.new("RGB", (w, h), (144, 108, 74))
    dr = ImageDraw.Draw(img)
    for x in range(0, w, 5):
        c = (138, 102, 70) if (x // 5) % 2 == 0 else (150, 114, 79)
        dr.line([(x, 0), (x, h)], fill=c, width=2)
    dr.line([(36, 20), (w - 36, 20)], fill=(242, 234, 218), width=3)
    dr.line([(36, h - 20), (w - 36, h - 20)], fill=(242, 234, 218), width=3)
    f_main = _font(88, serif=True, italic=True)
    _centered_text(dr, w * 0.5, h * 0.50, "the hotel @ 800", f_main, (250, 245, 234))
    return _save(img, "awning_hotel_800.png")


def _make_host_podium():
    w, h = 1024, 1400
    img = Image.new("RGB", (w, h), (44, 48, 54))
    dr = ImageDraw.Draw(img)
    # Decorative Art Deco triple frame
    dr.rectangle([48, 48, w - 48, h - 48], outline=(214, 182, 112), width=8)
    dr.rectangle([72, 72, w - 72, h - 72], outline=(168, 148, 104), width=3)
    # Circular crest medallion
    cx, cy = w // 2, 470
    r = 250
    dr.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(16, 78, 54), outline=(222, 190, 118), width=10)
    dr.ellipse([cx - r + 24, cy - r + 24, cx + r - 24, cy + r - 24], outline=(240, 232, 210), width=3)
    _centered_text(dr, cx, cy - 28, "LC", _font(180, serif=True, bold=True), (248, 240, 218))
    _centered_text(dr, cx, cy + 125, "EST. 1988", _font(44, bold=True), (220, 190, 120))
    _centered_text(dr, cx, 870, "La Cafe", _font(148, serif=True, italic=True), (250, 246, 234))
    dr.line([(200, 975), (w - 200, 975)], fill=(214, 182, 112), width=4)
    _centered_text(dr, cx, 1055, "CAFE • ESPRESSO • BAR", _font(46, bold=True), (222, 214, 195))
    _centered_text(dr, cx, 1150, "PLEASE WAIT TO BE SEATED", _font(36, bold=False), (186, 192, 200))
    return _save(img, "host_podium_front.png")


def _make_menu_board():
    w, h = 1024, 1400
    img = Image.new("RGB", (w, h), (247, 242, 230))
    dr = ImageDraw.Draw(img)
    # Header green band
    dr.rectangle([0, 0, w, 240], fill=(14, 82, 56))
    dr.rectangle([28, 28, w - 28, h - 28], outline=(188, 152, 82), width=5)
    dr.rectangle([42, 42, w - 42, h - 42], outline=(14, 82, 56), width=2)
    _centered_text(dr, w * 0.5, 105, "La Cafe", _font(118, serif=True, italic=True), (250, 246, 234))
    _centered_text(dr, w * 0.5, 192, "ALL-DAY BISTRO & ESPRESSO BAR", _font(32, bold=True), (224, 196, 128))

    sections = [
        ("MORNING & ESPRESSO", [
            ("Cuban Cortadito / Café con Leche", "$6"),
            ("Artisan Almond Croissant & Berries", "$11"),
            ("Eggs Benedict Ocean Drive", "$19"),
            ("Avocado Brioche Toast & Poached Egg", "$18"),
        ]),
        ("BISTRO PLATES", [
            ("Niçoise Tuna & Heirloom Tomato Salad", "$24"),
            ("Truffle Gruyère Croque Monsieur", "$21"),
            ("Grilled Mahi-Mahi Tropical Tacos", "$26"),
            ("Burrata, Heirloom Fig & Prosciutto", "$22"),
        ]),
        ("SIGNATURE COCKTAILS", [
            ("South Beach Espresso Martini", "$18"),
            ("Miami Spritz — Aperol & Blood Orange", "$16"),
            ("Emerald Mojito — Mint & Key Lime", "$17"),
        ]),
    ]
    y = 290
    f_sec = _font(40, serif=True, bold=True)
    f_item = _font(30, serif=False)
    f_price = _font(30, bold=True)
    for title, rows in sections:
        dr.text((88, y), title, font=f_sec, fill=(14, 82, 56))
        y += 52
        dr.line([(88, y), (w - 88, y)], fill=(192, 160, 96), width=3)
        y += 22
        for name, price in rows:
            dr.text((92, y), name, font=f_item, fill=(38, 36, 32))
            pb = dr.textbbox((0, 0), price, font=f_price)
            dr.text((w - 92 - (pb[2] - pb[0]), y), price, font=f_price, fill=(14, 82, 56))
            y += 54
        y += 28
    _centered_text(dr, w * 0.5, h - 78, "800 OCEAN DRIVE  •  OPEN DAILY 7AM – MIDNIGHT", _font(28, bold=True), (110, 96, 76))
    return _save(img, "menu_board_sheet.png")


def _make_bar_chalkboard():
    w, h = 1024, 640
    img = Image.new("RGB", (w, h), (26, 32, 30))
    dr = ImageDraw.Draw(img)
    dr.rectangle([24, 24, w - 24, h - 24], outline=(218, 190, 120), width=5)
    dr.rectangle([38, 38, w - 38, h - 38], outline=(98, 118, 108), width=2)
    _centered_text(dr, w * 0.5, 96, "LA CAFE  •  BAR & ROASTERY", _font(54, serif=True, bold=True), (248, 242, 224))
    dr.line([(120, 146), (w - 120, 146)], fill=(214, 182, 112), width=3)
    left_items = [
        ("ESPRESSO", "$5"), ("CAPPUCCINO", "$7"), ("CORTADITO", "$6"),
        ("COLD BREW", "$7"), ("MATCHA LATTE", "$8"),
    ]
    right_items = [
        ("ESPRESSO MARTINI", "$18"), ("KEY LIME MOJITO", "$17"),
        ("APEROL SPRITZ", "$16"), ("CHAMPAGNE COUPE", "$20"),
        ("NEGRONI CLASSICO", "$18"),
    ]
    f_h = _font(34, bold=True)
    f_r = _font(30, bold=False)
    dr.text((78, 178), "COFFEE BAR", font=f_h, fill=(224, 194, 124))
    dr.text((545, 178), "COCKTAILS", font=f_h, fill=(224, 194, 124))
    for i, (nm, pr) in enumerate(left_items):
        yy = 236 + i * 68
        dr.text((78, yy), nm, font=f_r, fill=(238, 236, 228))
        dr.text((405, yy), pr, font=f_r, fill=(220, 196, 134))
    for i, (nm, pr) in enumerate(right_items):
        yy = 236 + i * 68
        dr.text((545, yy), nm, font=f_r, fill=(238, 236, 228))
        dr.text((885, yy), pr, font=f_r, fill=(220, 196, 134))
    return _save(img, "bar_chalkboard.png")


def _make_gallery_art_atlas():
    """Create a 4x2 (2048x1024) museum gallery atlas with 8 distinct framed art paintings!"""
    W, H = 2048, 1024
    cw, ch = W // 4, H // 2
    atlas = Image.new("RGB", (W, H), (242, 238, 228))

    def _tile(col: int, row: int):
        im = Image.new("RGB", (cw, ch), (245, 240, 230))
        return im, ImageDraw.Draw(im), (col * cw, row * ch)

    # 0: Art Deco Miami Beach Palm Sunset Poster
    im, dr, pos = _tile(0, 0)
    for y in range(ch):
        t = y / ch
        r = int(242 * (1 - t) + 216 * t)
        g = int(172 * (1 - t) + 92 * t)
        b = int(118 * (1 - t) + 122 * t)
        dr.line([(0, y), (cw, y)], fill=(r, g, b))
    # Deco golden sun & rays
    dr.ellipse([136, 120, 376, 360], fill=(252, 228, 146))
    for a in range(0, 180, 15):
        rad = math.radians(a)
        dr.line([(256, 240), (256 + math.cos(rad) * 260, 240 - math.sin(rad) * 260)], fill=(252, 234, 174), width=3)
    # Ocean horizon
    dr.rectangle([0, 340, cw, ch], fill=(22, 112, 118))
    for y in range(350, ch, 18):
        dr.line([(40, y), (cw - 40, y)], fill=(66, 162, 164), width=3)
    # Silhouette palm trunk & fronds
    dr.polygon([(82, ch), (112, ch), (168, 210), (150, 206)], fill=(18, 36, 34))
    for ang, ln in [(-150, 110), (-115, 130), (-75, 135), (-35, 145), (5, 130), (35, 105)]:
        ra = math.radians(ang)
        ex, ey = 160 + math.cos(ra) * ln, 205 + math.sin(ra) * ln
        dr.line([(160, 205), (ex, ey)], fill=(14, 48, 36), width=9)
    dr.rectangle([20, 20, cw - 20, ch - 20], outline=(248, 240, 220), width=6)
    _centered_text(dr, cw * 0.5, ch - 52, "MIAMI BEACH", _font(40, serif=True, bold=True), (250, 244, 226))
    atlas.paste(im, pos)

    # 1: Botanical Monstera & Bird of Paradise Study on Cream Linen
    im, dr, pos = _tile(1, 0)
    dr.rectangle([0, 0, cw, ch], fill=(240, 234, 220))
    dr.rectangle([24, 24, cw - 24, ch - 24], outline=(186, 166, 128), width=4)
    # Lush stylized botanical leaves
    dr.ellipse([110, 110, 340, 360], fill=(24, 86, 56))
    dr.ellipse([190, 165, 405, 395], fill=(38, 114, 72))
    # Fenestration cuts
    for fy in (175, 225, 275):
        dr.line([(120, fy), (210, fy + 10)], fill=(240, 234, 220), width=12)
    # Bird of paradise orange crest
    dr.polygon([(256, 210), (380, 115), (330, 200)], fill=(232, 104, 34))
    dr.polygon([(270, 215), (410, 155), (340, 225)], fill=(244, 154, 40))
    dr.polygon([(280, 220), (355, 145), (310, 235)], fill=(42, 72, 156))
    dr.line([(250, 445), (258, 210)], fill=(26, 74, 46), width=8)
    _centered_text(dr, cw * 0.5, ch - 46, "FLORA TROPICA", _font(28, serif=True), (64, 72, 62))
    atlas.paste(im, pos)

    # 2: Vintage Parisian/Miami Espresso Cup & Croissant Art Deco Print
    im, dr, pos = _tile(2, 0)
    dr.rectangle([0, 0, cw, ch], fill=(24, 62, 52))
    dr.rectangle([24, 24, cw - 24, ch - 24], outline=(222, 188, 114), width=5)
    # Golden saucer & porcelain espresso cup
    dr.ellipse([110, 330, 402, 400], fill=(244, 238, 226), outline=(212, 178, 104), width=5)
    dr.chord([145, 210, 367, 365], start=0, end=180, fill=(250, 246, 238), outline=(212, 178, 104), width=4)
    dr.rectangle([145, 210, 367, 290], fill=(250, 246, 238))
    dr.arc([340, 225, 412, 305], start=-90, end=90, fill=(250, 246, 238), width=14)
    dr.ellipse([148, 196, 364, 232], fill=(78, 42, 22), outline=(212, 178, 104), width=4)
    # Rising gold steam curls
    for sx in (210, 256, 302):
        dr.arc([sx - 18, 95, sx + 18, 185], start=260, end=95, fill=(234, 206, 138), width=6)
    _centered_text(dr, cw * 0.5, 72, "CAFÉ ESPRESSO", _font(42, serif=True, bold=True), (246, 236, 210))
    _centered_text(dr, cw * 0.5, ch - 54, "LA CAFE • OCEAN DR", _font(28, bold=True), (222, 188, 114))
    atlas.paste(im, pos)

    # 3: Geometric Art Deco Pastel Facade Architecture Study
    im, dr, pos = _tile(3, 0)
    dr.rectangle([0, 0, cw, ch], fill=(116, 174, 208))
    # Stepped pastel coral & mint Art Deco towers
    dr.rectangle([70, 170, 240, ch], fill=(242, 232, 214))
    dr.rectangle([200, 110, 430, ch], fill=(238, 184, 168))
    dr.rectangle([250, 74, 380, 115], fill=(246, 238, 224))
    # Horizontal Deco eyebrow fins & teal windows
    for yy in (165, 245, 325, 405):
        dr.rectangle([185, yy, 445, yy + 14], fill=(250, 246, 238))
        dr.rectangle([232, yy + 22, 398, yy + 62], fill=(28, 92, 96))
    for yy in (220, 300, 380):
        dr.rectangle([92, yy, 185, yy + 48], fill=(38, 118, 112))
    dr.rectangle([20, 20, cw - 20, ch - 20], outline=(250, 244, 232), width=6)
    atlas.paste(im, pos)

    # 4: Abstract Coastal Turquoise & Gold Leaf Horizon
    im, dr, pos = _tile(0, 1)
    for y in range(ch):
        t = y / ch
        if t < 0.48:
            c = (int(238 - 30 * t), int(232 - 18 * t), int(218 - 10 * t))
        elif t < 0.72:
            s = (t - 0.48) / 0.24
            c = (int(52 + 40 * s), int(148 + 30 * s), int(156 + 16 * s))
        else:
            s = (t - 0.72) / 0.28
            c = (int(228 - 20 * s), int(206 - 24 * s), int(166 - 22 * s))
        dr.line([(0, y), (cw, y)], fill=c)
    # Gold leaf brushstroke horizon & sun disc
    dr.rectangle([42, 236, cw - 42, 254], fill=(214, 178, 92))
    dr.ellipse([306, 92, 412, 198], fill=(226, 190, 102))
    dr.rectangle([20, 20, cw - 20, ch - 20], outline=(248, 244, 236), width=5)
    atlas.paste(im, pos)

    # 5: Flamingo & Palm Leaf Deco Illustration
    im, dr, pos = _tile(1, 1)
    dr.rectangle([0, 0, cw, ch], fill=(216, 234, 224))
    dr.ellipse([96, 84, 416, 404], fill=(250, 234, 212))
    # Stylized coral flamingo silhouette
    dr.ellipse([186, 225, 326, 305], fill=(232, 92, 116))
    dr.line([(256, 300), (256, 435)], fill=(196, 66, 88), width=8)
    dr.line([(240, 300), (288, 370)], fill=(196, 66, 88), width=7)
    dr.line([(288, 370), (256, 385)], fill=(196, 66, 88), width=7)
    dr.arc([185, 118, 260, 255], start=180, end=360, fill=(232, 92, 116), width=16)
    dr.ellipse([172, 116, 216, 152], fill=(232, 92, 116))
    dr.polygon([(176, 134), (144, 152), (178, 150)], fill=(34, 34, 38))
    dr.rectangle([22, 22, cw - 22, ch - 22], outline=(18, 84, 62), width=6)
    atlas.paste(im, pos)

    # 6: Vintage Cocktail Coupe & Citrus Still Life
    im, dr, pos = _tile(2, 1)
    dr.rectangle([0, 0, cw, ch], fill=(38, 46, 56))
    dr.rectangle([24, 24, cw - 24, ch - 24], outline=(214, 182, 114), width=5)
    # Art Deco amber cocktail coupe
    dr.polygon([(140, 170), (372, 170), (256, 280)], fill=(236, 138, 52), outline=(248, 242, 226))
    dr.line([(140, 170), (372, 170)], fill=(248, 242, 226), width=5)
    dr.line([(256, 280), (256, 398)], fill=(248, 242, 226), width=8)
    dr.ellipse([186, 388, 326, 412], fill=(248, 242, 226))
    # Blood orange wheel garnish
    dr.ellipse([315, 122, 395, 202], fill=(244, 166, 44), outline=(252, 232, 164), width=5)
    _centered_text(dr, cw * 0.5, 80, "APERITIVO", _font(44, serif=True, bold=True), (244, 224, 168))
    atlas.paste(im, pos)

    # 7: Monochrome Vintage Ocean Drive Architectural Sketch
    im, dr, pos = _tile(3, 1)
    dr.rectangle([0, 0, cw, ch], fill=(236, 230, 218))
    dr.rectangle([28, 28, cw - 28, ch - 28], outline=(48, 46, 42), width=4)
    # Crisp architectural elevation line-drawing of La Cafe's 3 breeze-block bands!
    dr.rectangle([76, 120, 436, 410], outline=(38, 36, 34), width=5)
    for by in (128, 206, 284):
        dr.rectangle([70, by, 442, by + 44], fill=(248, 245, 238), outline=(38, 36, 34), width=4)
        for bx in range(84, 434, 26):
            dr.line([(bx, by + 4), (bx + 20, by + 40)], fill=(76, 72, 66), width=2)
            dr.line([(bx + 20, by + 4), (bx, by + 40)], fill=(76, 72, 66), width=2)
    # Ground awning silhouette
    dr.polygon([(72, 340), (440, 340), (456, 382), (56, 382)], fill=(38, 62, 52), outline=(30, 30, 30))
    _centered_text(dr, cw * 0.5, ch - 52, "800 OCEAN DR • 1938", _font(30, serif=True, bold=True), (44, 42, 38))
    atlas.paste(im, pos)

    return _save(atlas, "gallery_art_atlas.png")


def _make_misc_signs():
    # ADA blue accessibility plaque (seen on 8th St corner column in Ref 3)
    ada = Image.new("RGB", (256, 340), (18, 76, 152))
    dr = ImageDraw.Draw(ada)
    dr.rectangle([10, 10, 246, 330], outline=(245, 245, 245), width=6)
    dr.ellipse([104, 62, 150, 108], fill=(245, 245, 245))
    dr.arc([70, 130, 178, 238], start=35, end=275, fill=(245, 245, 245), width=14)
    dr.line([(122, 112), (122, 178), (176, 178), (194, 232)], fill=(245, 245, 245), width=14)
    _centered_text(dr, 128, 286, "ENTRANCE", _font(34, bold=True), (245, 245, 245))
    _save(ada, "sign_ada.png")

    # Hanging round cafe emblem sign (seen on SE corner in Ref 5)
    badge = Image.new("RGB", (512, 512), (14, 82, 56))
    dr = ImageDraw.Draw(badge)
    dr.ellipse([18, 18, 494, 494], fill=(208, 112, 58), outline=(248, 242, 224), width=14)
    dr.ellipse([48, 48, 464, 464], fill=(16, 82, 56), outline=(224, 192, 116), width=6)
    _centered_text(dr, 256, 222, "La Cafe", _font(96, serif=True, italic=True), (250, 245, 232))
    _centered_text(dr, 256, 326, "EST. 1988", _font(36, bold=True), (226, 196, 124))
    _save(badge, "sign_corner_badge.png")

    # Yellow curb "VALET ONLY" stencil
    curb = Image.new("RGB", (1024, 256), (215, 167, 50))
    dr = ImageDraw.Draw(curb)
    _centered_text(dr, 512, 128, "VALET ONLY", _font(112, bold=True), (28, 28, 26))
    _save(curb, "curb_valet.png")


def generate_all() -> dict[str, str]:
    out = {
        "awning_front": _make_awning_la_cafe("awning_la_cafe_front.png", 2048, 256, "OCEAN DRIVE  •  MIAMI BEACH"),
        "awning_side": _make_awning_la_cafe("awning_la_cafe_side.png", 2048, 256, "CAFE  •  ESPRESSO  •  PATIO"),
        "awning_hotel800": _make_awning_hotel800(),
        "host_podium": _make_host_podium(),
        "menu_board": _make_menu_board(),
        "bar_chalkboard": _make_bar_chalkboard(),
        "gallery_art": _make_gallery_art_atlas(),
    }
    _make_misc_signs()
    print(f"[LaCafe Graphics] Generated {len(out) + 3} high-res textures in {TEX_SRC}")
    return out


if __name__ == "__main__":
    generate_all()
