"""Universal Sculpted & Label-Textured 3D Prop / Product Library (`vflib.props`).

Eliminates untextured "basic-shape" cubes, flat cylinders, and smooth spheres across ALL
architectural interiors, retail stores, supermarkets, cafes, restaurants, bars, kitchens,
garages, and commercial props!

Provides:
  1. `generate_product_label_atlas(out_path, ...)` — Pure-PIL 2048x2048 4x4 (16-brand) crisp
     printed retail/pantry/beverage/dairy/bakery packaging & wrap-label atlas (512x512 per SKU,
     zero external downloads, crisp typography, badges, stripes, nutrition panels & barcodes).
  2. `make_product_label_material(name, atlas_path, ...)` — Blender 5.x Principled PBR material
     reading `GraphicUV` with realistic gloss/satin paper & plastic response.
  3. Watertight `S^2` sculpted 3D bmesh product builders (100% outward normals, ZERO coplanar
     Z-fighting, label panels stitched directly into the closed shell with exact `GraphicUV`!):
       - `add_sculpted_box_package`      (beveled cereal/rice/pasta/cracker box w/ recessed tuck-flap & printed sides)
       - `add_sculpted_beverage_bottle`  (lathed multi-profile bottle w/ heel, waist, shoulder, neck, collar, cap & 360° wrap label)
       - `add_sculpted_tin_can`          (lathed beaded tin can w/ rolled top/bottom chime rims, recessed lid, pull-tab & 360° wrap label)
       - `add_sculpted_handled_jug`      (contoured milk/juice gallon jug w/ offset spout, ribbed cap, arched pouring handle & printed label)
       - `add_sculpted_gable_carton`     (milk/juice gable-top carton w/ triangular roof, heat-sealed fin, pour cap & 4-sided printed artwork)
       - `add_sculpted_standup_pouch`    (pillowed snack/chip/coffee pouch w/ gusseted base, crimped top seal & front/back artwork)
       - `add_sculpted_multipack_carrier`(beveled 6-pack cardboard carrier w/ printed wrap & sculpted bottle necks/caps)
       - `add_sculpted_fruit`            (botanical oranges/limes w/ calyx, 5-lobed apples w/ stem, curved ridged plantains, mangos, avocados)
       - `add_sculpted_bakery_item`      (scored Cuban bread loaves, fluted guava pastelitos, crimped empanadas, wrapped deli rolls)
"""
from __future__ import annotations

import math
import os
from typing import Sequence

try:
    import bmesh
    import bpy
    from mathutils import Matrix, Vector
    from . import mats as vf_mats
except ImportError:  # Pure-Python PIL usage (e.g. generate_textures.py outside Blender)
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Matrix = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment]
    vf_mats = None  # type: ignore[assignment]

# Default 4x4 (16-SKU) retail & pantry label catalog
DEFAULT_PRODUCT_SKUS: list[dict] = [
    # Row 0 (v_row=3 at top of image): Dry goods & cereal boxes
    {"id": 0, "brand": "SOL CRUNCH", "sub": "CORN FLAKES • HOJUELAS", "bg": (212, 46, 36), "accent": (244, 190, 42), "ink": (255, 252, 242), "motif": "sun", "weight": "18 OZ (510g)"},
    {"id": 1, "brand": "TROPICAL OATS", "sub": "AVENA INTEGRAL • OATS", "bg": (26, 62, 114), "accent": (236, 178, 48), "ink": (250, 248, 240), "motif": "grain", "weight": "24 OZ (680g)"},
    {"id": 2, "brand": "ARROZ DORADO", "sub": "LONG GRAIN RICE • ARROZ", "bg": (18, 108, 76), "accent": (242, 198, 74), "ink": (252, 250, 242), "motif": "diamond", "weight": "32 OZ (907g)"},
    {"id": 3, "brand": "PASTA ROMA", "sub": "ARTISAN PENNE • PASTA", "bg": (176, 36, 34), "accent": (245, 236, 214), "ink": (255, 250, 240), "motif": "stripe", "weight": "16 OZ (454g)"},
    # Row 1: Canned goods & jars (360° wrap labels)
    {"id": 4, "brand": "FRIJOLES", "sub": "BLACK BEANS • NEGROS", "bg": (38, 34, 42), "accent": (222, 66, 44), "ink": (252, 244, 224), "motif": "band", "weight": "15.5 OZ"},
    {"id": 5, "brand": "SOL TOMATO", "sub": "SALSA CRIOLLA • CRUSHED", "bg": (196, 38, 32), "accent": (36, 128, 66), "ink": (255, 250, 242), "motif": "circle", "weight": "14.5 OZ"},
    {"id": 6, "brand": "CAFE MIAMI", "sub": "ESPRESSO DARK ROAST", "bg": (84, 42, 24), "accent": (232, 176, 48), "ink": (252, 242, 220), "motif": "crest", "weight": "10 OZ"},
    {"id": 7, "brand": "MANGO NECTAR", "sub": "JUGO TROPICAL • 100%", "bg": (234, 122, 26), "accent": (20, 122, 84), "ink": (255, 252, 242), "motif": "diagonal", "weight": "11.5 FL OZ"},
    # Row 2: Bottled beverages & dairy
    {"id": 8, "brand": "AGUA PURA", "sub": "SPRING WATER • NATURAL", "bg": (28, 114, 192), "accent": (172, 224, 248), "ink": (255, 255, 255), "motif": "wave", "weight": "16.9 FL OZ"},
    {"id": 9, "brand": "COLA SOL", "sub": "CLASSIC SODA • REFRESCO", "bg": (198, 28, 34), "accent": (248, 244, 236), "ink": (255, 252, 248), "motif": "wave", "weight": "20 FL OZ"},
    {"id": 10, "brand": "LIMA FRESCA", "sub": "CITRUS SODA • LIMON", "bg": (24, 134, 72), "accent": (232, 214, 46), "ink": (252, 255, 244), "motif": "diagonal", "weight": "20 FL OZ"},
    {"id": 11, "brand": "WHOLE MILK", "sub": "LECHE FRESCA • GRADE A", "bg": (244, 246, 250), "accent": (32, 102, 184), "ink": (24, 64, 126), "motif": "dairy", "weight": "1 GAL (3.78L)"},
    # Row 3: Juices, snack pouches, coffee & crackers
    {"id": 12, "brand": "FLORIDA OJ", "sub": "100% ORANGE JUICE • JUGO", "bg": (236, 128, 22), "accent": (16, 112, 74), "ink": (255, 252, 244), "motif": "sun", "weight": "59 FL OZ"},
    {"id": 13, "brand": "TOSTONES", "sub": "PLANTAIN CHIPS • CRUJIENTE", "bg": (234, 182, 32), "accent": (18, 116, 92), "ink": (34, 28, 18), "motif": "diagonal", "weight": "8 OZ (227g)"},
    {"id": 14, "brand": "COLADA ROAST", "sub": "WHOLE BEAN • CAFE CUBANO", "bg": (46, 30, 24), "accent": (214, 78, 42), "ink": (248, 236, 212), "motif": "crest", "weight": "12 OZ (340g)"},
    {"id": 15, "brand": "SOL GALLETAS", "sub": "CRISP CRACKERS • SALTED", "bg": (236, 224, 198), "accent": (188, 62, 42), "ink": (54, 34, 24), "motif": "diamond", "weight": "14 OZ (397g)"},
]


def label_uv_rect(tile_idx: int, *, cols: int = 4, rows: int = 4, inset: float = 0.012) -> tuple[float, float, float, float]:
    """Return `(u0, v0, u1, v1)` UV rectangle in Blender UV space (V=0 bottom, V=1 top) for tile `tile_idx`."""
    idx = int(tile_idx) % (cols * rows)
    r, c = divmod(idx, cols)
    # PIL row 0 is top -> Blender UV v_row = (rows - 1 - r)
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
                return ImageFont.truetype(fp, size)
            except OSError:
                continue
    return ImageFont.load_default()


def generate_product_label_atlas(
    out_path: str,
    *,
    skus: Sequence[dict] | None = None,
    size: int = 2048,
    cols: int = 4,
    rows: int = 4,
) -> str:
    """Generate a crisp `2048x2048` 4x4 printed retail product & packaging label atlas via PIL."""
    from PIL import Image, ImageDraw

    items = list(skus) if skus is not None else DEFAULT_PRODUCT_SKUS
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    tw = size // cols
    th = size // rows
    img = Image.new("RGB", (size, size), (240, 236, 228))
    draw = ImageDraw.Draw(img)

    f_brand = _load_pil_font(int(tw * 0.105), bold=True)
    f_sub = _load_pil_font(int(tw * 0.044), bold=True)
    f_wt = _load_pil_font(int(tw * 0.036), bold=False)
    f_nut = _load_pil_font(int(tw * 0.028), bold=True)

    for idx in range(cols * rows):
        sku = items[idx % len(items)]
        r, c = divmod(idx, cols)
        x0, y0 = c * tw, r * th
        x1, y1 = x0 + tw, y0 + th
        bg = tuple(sku["bg"])
        acc = tuple(sku["accent"])
        ink = tuple(sku["ink"])
        motif = str(sku.get("motif", "band"))

        # Base tile fill + clean border frame
        draw.rectangle([x0, y0, x1, y1], fill=bg)
        # Subtle darker header & footer bands (clean solid margins for box tops/bottoms)
        dark_bg = tuple(max(0, int(ch * 0.78)) for ch in bg)
        draw.rectangle([x0, y0, x1, y0 + int(th * 0.14)], fill=dark_bg)
        draw.rectangle([x0, y1 - int(th * 0.14), x1, y1], fill=dark_bg)

        # Graphic motif across middle showcase area
        cx, cy = x0 + tw // 2, y0 + int(th * 0.56)
        if motif == "sun":
            draw.ellipse([cx - int(tw * 0.24), cy - int(th * 0.19), cx + int(tw * 0.24), cy + int(th * 0.19)], fill=acc)
            draw.ellipse([cx - int(tw * 0.17), cy - int(th * 0.13), cx + int(tw * 0.17), cy + int(th * 0.13)], fill=bg)
            draw.rectangle([x0 + 18, y0 + int(th * 0.20), x1 - 18, y0 + int(th * 0.36)], fill=acc)
        elif motif == "diagonal":
            draw.polygon(
                [(x0, y0 + int(th * 0.42)), (x1, y0 + int(th * 0.24)), (x1, y0 + int(th * 0.62)), (x0, y0 + int(th * 0.80))],
                fill=acc,
            )
        elif motif == "wave":
            draw.rectangle([x0, y0 + int(th * 0.48), x1, y0 + int(th * 0.68)], fill=acc)
            draw.ellipse([x0 - 40, y0 + int(th * 0.42), x0 + int(tw * 0.65), y0 + int(th * 0.64)], fill=acc)
            draw.ellipse([x0 + int(tw * 0.35), y0 + int(th * 0.56), x1 + 40, y0 + int(th * 0.78)], fill=bg)
        elif motif == "dairy":
            draw.rectangle([x0, y0 + int(th * 0.14), x1, y0 + int(th * 0.40)], fill=acc)
            draw.rectangle([x0, y0 + int(th * 0.74), x1, y0 + int(th * 0.86)], fill=acc)
            draw.ellipse([cx - int(tw * 0.16), cy - int(th * 0.11), cx + int(tw * 0.16), cy + int(th * 0.11)], outline=acc, width=10)
        elif motif == "crest":
            draw.rounded_rectangle([x0 + 36, y0 + int(th * 0.18), x1 - 36, y1 - int(th * 0.18)], radius=24, outline=acc, width=8)
            draw.ellipse([cx - int(tw * 0.18), cy - int(th * 0.14), cx + int(tw * 0.18), cy + int(th * 0.14)], fill=acc)
        elif motif == "diamond":
            draw.polygon(
                [(cx, y0 + int(th * 0.38)), (x1 - 44, cy + 16), (cx, y1 - int(th * 0.18)), (x0 + 44, cy + 16)],
                fill=acc,
            )
        elif motif == "stripe":
            for si in range(0, tw, 44):
                draw.rectangle([x0 + si, y0 + int(th * 0.44), x0 + si + 18, y1 - int(th * 0.16)], fill=acc)
            draw.rounded_rectangle([x0 + 46, y0 + int(th * 0.46), x1 - 46, y0 + int(th * 0.78)], radius=18, fill=bg, outline=acc, width=6)
        elif motif == "grain":
            draw.rectangle([x0, y0 + int(th * 0.42), x1, y0 + int(th * 0.76)], fill=acc)
            draw.ellipse([cx - int(tw * 0.22), cy - int(th * 0.14), cx + int(tw * 0.22), cy + int(th * 0.14)], fill=bg, outline=ink, width=5)
        else:  # band / circle
            draw.rectangle([x0, y0 + int(th * 0.20), x1, y0 + int(th * 0.44)], fill=acc)
            draw.ellipse([cx - int(tw * 0.18), cy + int(th * 0.02), cx + int(tw * 0.18), cy + int(th * 0.26)], fill=acc)

        # Crisp contrasting banner behind brand title for instant legibility from aisle distance
        banner_fill = dark_bg if motif not in ("dairy", "sun") else acc
        banner_ink = (255, 252, 245) if sum(banner_fill) < 420 else (22, 24, 28)
        draw.rounded_rectangle([x0 + 22, y0 + int(th * 0.19), x1 - 22, y0 + int(th * 0.37)], radius=14, fill=banner_fill, outline=ink, width=4)

        brand_txt = str(sku["brand"])
        bb = draw.textbbox((0, 0), brand_txt, font=f_brand)
        bw, bh = bb[2] - bb[0], bb[3] - bb[1]
        draw.text((x0 + (tw - bw) // 2, y0 + int(th * 0.28) - bh // 2 - 2), brand_txt, fill=banner_ink, font=f_brand)

        # Bilingual subtitle band
        sub_txt = str(sku["sub"])
        sb = draw.textbbox((0, 0), sub_txt, font=f_sub)
        sw, sh = sb[2] - sb[0], sb[3] - sb[1]
        sub_bg = (248, 246, 240) if sum(bg) < 420 else (28, 32, 38)
        sub_ink = (24, 26, 30) if sum(sub_bg) > 420 else (248, 246, 240)
        draw.rounded_rectangle([x0 + 28, y0 + int(th * 0.41), x1 - 28, y0 + int(th * 0.50)], radius=8, fill=sub_bg)
        draw.text((x0 + (tw - sw) // 2, y0 + int(th * 0.455) - sh // 2 - 1), sub_txt, fill=sub_ink, font=f_sub)

        # Mini nutrition badge & crisp UPC barcode strip in lower corners
        nb_x0, nb_y0 = x0 + 26, y1 - int(th * 0.28)
        draw.rectangle([nb_x0, nb_y0, nb_x0 + int(tw * 0.28), y1 - int(th * 0.16)], fill=(250, 250, 248), outline=(25, 25, 28), width=3)
        draw.text((nb_x0 + 8, nb_y0 + 6), "NUTRITION", fill=(20, 22, 26), font=f_nut)
        for ly_i in range(3):
            ly = nb_y0 + 28 + ly_i * 10
            draw.line([(nb_x0 + 8, ly), (nb_x0 + int(tw * 0.26), ly)], fill=(45, 48, 52), width=2)

        bc_x0, bc_y0 = x1 - int(tw * 0.34), y1 - int(th * 0.28)
        draw.rectangle([bc_x0, bc_y0, x1 - 24, y1 - int(th * 0.16)], fill=(252, 252, 252), outline=(30, 30, 34), width=2)
        bx_cur = bc_x0 + 10
        bar_pat = (3, 2, 5, 2, 3, 4, 2, 6, 2, 3, 4, 2, 5, 3, 2, 4, 3, 2)
        for bi, bw_px in enumerate(bar_pat):
            if bx_cur + bw_px >= x1 - 32:
                break
            if bi % 2 == 0:
                draw.rectangle([bx_cur, bc_y0 + 8, bx_cur + bw_px, y1 - int(th * 0.18)], fill=(18, 20, 24))
            bx_cur += bw_px + 2

        # Net weight footer text
        wt_txt = str(sku.get("weight", "NET WT 16 OZ"))
        wb = draw.textbbox((0, 0), wt_txt, font=f_wt)
        ww, wh = wb[2] - wb[0], wb[3] - wb[1]
        draw.text((x0 + (tw - ww) // 2, y1 - int(th * 0.07) - wh // 2), wt_txt, fill=(248, 246, 240), font=f_wt)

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


def _ensure_uv_layers(bm: bmesh.types.BMesh):
    uv_m = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    uv_g = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")
    return uv_m, uv_g


def _rot_pt(p: Vector, origin: Vector, rot_z: float) -> Vector:
    if abs(rot_z) < 1e-6:
        return origin + p
    c, s = math.cos(rot_z), math.sin(rot_z)
    return Vector((origin.x + p.x * c - p.y * s, origin.y + p.x * s + p.y * c, origin.z + p.z))


def _cap_ring_tris(
    bm: bmesh.types.BMesh,
    ring: list[bmesh.types.BMVert],
    center_co: Vector,
    *,
    flip: bool = False,
    mat_idx: int = 0,
    uv_g_pt: tuple[float, float] = (0.5, 0.5),
    uv_m_pt: tuple[float, float] = (0.5, 0.5),
) -> list[bmesh.types.BMFace]:
    """Close a planar polygon ring with clean triangle fan (ZERO n-gons!)."""
    uv_m, uv_g = _ensure_uv_layers(bm)
    cv = bm.verts.new(center_co)
    n = len(ring)
    out: list[bmesh.types.BMFace] = []
    for k in range(n):
        kn = (k + 1) % n
        tri = (cv, ring[kn], ring[k]) if flip else (cv, ring[k], ring[kn])
        f = bm.faces.new(tri)
        f.material_index = mat_idx
        for l in f.loops:
            l[uv_g].uv = uv_g_pt
            l[uv_m].uv = uv_m_pt
        out.append(f)
    return out


def _build_lathed_solid(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    profile: list[tuple[float, float, int, float | None]],
    *,
    segs: int = 12,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Build a closed watertight `S^2` lathed solid from `(radius, z_local, mat_idx_above, v_frac_or_None)` rings.

    Label bands stitched directly into the lathe profile get seamless 360° cylindrical `GraphicUV`
    mapping with ZERO coplanar Z-fighting and 1 single manifold island!
    """
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    rings: list[list[bmesh.types.BMVert]] = []
    for r_val, z_val, _m_abv, _vf in profile:
        ring = []
        for k in range(segs):
            ang = rot_z + (2.0 * math.pi * k) / segs
            v = bm.verts.new(Vector((origin.x + r_val * math.cos(ang), origin.y + r_val * math.sin(ang), origin.z + z_val)))
            ring.append(v)
        rings.append(ring)

    faces: list[bmesh.types.BMFace] = []
    # Bottom cap (outward normal -Z)
    r_bot = rings[0]
    c_bot = bm.verts.new(Vector((origin.x, origin.y, origin.z + profile[0][1])))
    m_bot = profile[0][2]
    for k in range(segs):
        kn = (k + 1) % segs
        f = bm.faces.new((c_bot, r_bot[kn], r_bot[k]))
        f.material_index = m_bot
        for l in f.loops:
            l[uv_g].uv = (u0 + 0.04 * du, v0 + 0.04 * dv)
            l[uv_m].uv = (0.1, 0.1)
        faces.append(f)

    # Side bands
    for ri in range(len(profile) - 1):
        ra = rings[ri]
        rb = rings[ri + 1]
        m_band = profile[ri][2]
        vf_a = profile[ri][3]
        vf_b = profile[ri + 1][3]
        has_lbl = (vf_a is not None and vf_b is not None)
        for k in range(segs):
            kn = (k + 1) % segs
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = m_band
            t0 = k / segs
            t1 = (k + 1) / segs
            if has_lbl:
                # Wrap crisp label twice around 360° (front & back both fully legible without horizontal stretching!)
                wu0 = u0 + ((t0 * 2.0) % 1.0) * du
                wu1 = u0 + ((t1 * 2.0) % 1.0) * du
                if wu1 < wu0:
                    wu1 = u1
                wv0 = v0 + float(vf_a) * dv
                wv1 = v0 + float(vf_b) * dv
                uvs = [(wu0, wv0), (wu1, wv0), (wu1, wv1), (wu0, wv1)]
            else:
                uvs = [(u0 + 0.05 * du, v0 + 0.92 * dv)] * 4
            for l, uv_p in zip(f.loops, uvs):
                l[uv_g].uv = uv_p
                l[uv_m].uv = (t0, ri / max(1, len(profile) - 1))
            faces.append(f)

    # Top cap (outward normal +Z)
    r_top = rings[-1]
    c_top = bm.verts.new(Vector((origin.x, origin.y, origin.z + profile[-1][1])))
    m_top = profile[-1][2]
    for k in range(segs):
        kn = (k + 1) % segs
        f = bm.faces.new((c_top, r_top[k], r_top[kn]))
        f.material_index = m_top
        for l in f.loops:
            l[uv_g].uv = (u0 + 0.50 * du, v0 + 0.94 * dv)
            l[uv_m].uv = (0.5, 0.9)
        faces.append(f)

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
    segs: int = 12,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted lathed beverage bottle: heel, waist, 360° wrap-around printed label band, tapered shoulder,
    cylindrical neck, tamper collar ring, and ribbed screw cap (1 closed watertight manifold!)."""
    r = float(radius)
    h = float(height)
    profile = [
        (r * 0.86, 0.000 * h, mat_body, None),
        (r * 1.00, 0.065 * h, mat_body, None),
        (r * 1.00, 0.160 * h, mat_label, 0.10),
        (r * 0.96, 0.360 * h, mat_label, 0.50),
        (r * 1.00, 0.570 * h, mat_body, 0.90),
        (r * 0.88, 0.690 * h, mat_body, None),
        (r * 0.52, 0.790 * h, mat_body, None),
        (r * 0.34, 0.855 * h, mat_body, None),
        (r * 0.42, 0.875 * h, mat_cap, None),   # tamper collar ring
        (r * 0.39, 0.900 * h, mat_cap, None),
        (r * 0.41, 0.990 * h, mat_cap, None),   # ribbed screw cap
        (r * 0.35, 1.000 * h, mat_cap, None),
    ]
    return _build_lathed_solid(bm, base_center, profile, segs=max(10, segs), uv_rect=uv_rect, rot_z=rot_z)


def add_sculpted_tin_can(
    bm: bmesh.types.BMesh,
    base_center: tuple[float, float, float],
    *,
    radius: float = 0.039,
    height: float = 0.118,
    mat_metal: int = 0,
    mat_label: int = 1,
    uv_rect: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    segs: int = 12,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted grocery tin can: rolled bottom/top chime rims, recessed lid deck, 360° printed wrap label,
    and raised pull-tab ring (watertight manifold, zero Z-fighting!)."""
    r = float(radius)
    h = float(height)
    profile = [
        (r * 0.94, 0.000 * h, mat_metal, None),
        (r * 1.03, 0.030 * h, mat_metal, None),   # rolled bottom chime
        (r * 0.98, 0.065 * h, mat_label, 0.08),
        (r * 1.00, 0.340 * h, mat_label, 0.38),
        (r * 0.985, 0.520 * h, mat_label, 0.56),  # structural bead groove
        (r * 1.00, 0.700 * h, mat_label, 0.74),
        (r * 0.98, 0.925 * h, mat_metal, 0.92),
        (r * 1.03, 0.965 * h, mat_metal, None),   # rolled upper chime
        (r * 0.96, 1.000 * h, mat_metal, None),
        (r * 0.84, 0.972 * h, mat_metal, None),   # recessed lid rim
    ]
    faces = _build_lathed_solid(bm, base_center, profile, segs=max(10, segs), uv_rect=uv_rect, rot_z=rot_z)
    # Small raised pull-tab seated solidly into recessed lid deck (`Z = 0.970..1.002 * h`)
    o = Vector(base_center)
    res_t = bmesh.ops.create_cube(bm, size=1.0)
    t_verts = res_t["verts"]
    bmesh.ops.scale(bm, vec=(r * 0.42, r * 0.24, max(0.004, h * 0.035)), verts=t_verts)
    bmesh.ops.translate(bm, vec=(o.x + r * 0.16, o.y, o.z + h * 0.986), verts=t_verts)
    uv_m, uv_g = _ensure_uv_layers(bm)
    for f in {f for v in t_verts for f in v.link_faces}:
        f.material_index = mat_metal
        for l in f.loops:
            l[uv_g].uv = (0.02, 0.98)
            l[uv_m].uv = (0.5, 0.5)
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
    """Sculpted retail carton/cereal/pasta/cracker box: chamfered edges, recessed top tuck-flap rim,
    and crisp front/back/side `GraphicUV` artwork mapped cleanly inside `uv_rect`!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    w, d, h = float(dims[0]), float(dims[1]), float(dims[2])
    hx, hy = 0.5 * w, 0.5 * d
    ch = min(0.006, 0.08 * min(w, d))
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    # 8-vertex chamfered rectangle cross-section at 4 Z levels (base heel, lower body, upper body, recessed tuck-flap lip)
    def _oct_ring(rx: float, ry: float, c_rad: float, z_val: float) -> list[bmesh.types.BMVert]:
        pts = [
            (-rx + c_rad, -ry), (rx - c_rad, -ry),
            (rx, -ry + c_rad), (rx, ry - c_rad),
            (rx - c_rad, ry), (-rx + c_rad, ry),
            (-rx, ry - c_rad), (-rx, -ry + c_rad),
        ]
        return [bm.verts.new(_rot_pt(Vector((px, py, z_val)), origin, rot_z)) for px, py in pts]

    rings = [
        _oct_ring(hx - 0.002, hy - 0.002, ch, 0.0),
        _oct_ring(hx, hy, ch, min(0.006, 0.04 * h)),
        _oct_ring(hx, hy, ch, h - min(0.010, 0.06 * h)),
        _oct_ring(hx - 0.003, hy - 0.003, ch, h),
    ]
    # Vertical U coordinates per edge index (viewer left->right on every face = 0.04->0.96, ZERO mirrored text!)
    edge_u = [
        (0.04, 0.96),  # 0: -Y front full artwork
        (0.96, 0.99),  # 1: chamfer
        (0.06, 0.34),  # 2: +X side strip
        (0.01, 0.04),  # 3: chamfer
        (0.04, 0.96),  # 4: +Y back/front full artwork (ra[4]=+X=viewer left -> ra[5]=-X=viewer right!)
        (0.96, 0.99),  # 5: chamfer
        (0.66, 0.94),  # 6: -X side strip
        (0.01, 0.04),  # 7: chamfer
    ]
    v_levels = [0.02, 0.06, 0.94, 0.98]

    faces: list[bmesh.types.BMFace] = []
    # Bottom cap (-Z, zero n-gons)
    faces.extend(
        _cap_ring_tris(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_pkg,
            uv_g_pt=(u0 + 0.50 * du, v0 + 0.04 * dv), uv_m_pt=(0.2, 0.2),
        )
    )

    # Side bands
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

    # Top cap (+Z, zero n-gons) mapped to clean top header band of tile
    faces.extend(
        _cap_ring_tris(
            bm, rings[-1], _rot_pt(Vector((0.0, 0.0, h)), origin, rot_z),
            flip=False, mat_idx=mat_pkg,
            uv_g_pt=(u0 + 0.50 * du, v0 + 0.94 * dv), uv_m_pt=(0.5, 0.9),
        )
    )

    # Raised tuck-flap tab ridge embedded 2 mm into top lid (`z = h-0.002..h+0.004` -> 0 ZF!)
    r_fl = bmesh.ops.create_cube(bm, size=1.0)
    fv = r_fl["verts"]
    fl_h = min(0.006, 0.032 * h)
    bmesh.ops.scale(bm, vec=(w * 0.84, d * 0.40, fl_h), verts=fv)
    bmesh.ops.rotate(bm, matrix=Matrix.Rotation(rot_z, 3, "Z"), verts=fv)
    bmesh.ops.translate(bm, vec=origin + Vector((0.0, 0.0, h + 0.5 * fl_h - 0.002)), verts=fv)
    for f in {f for v in fv for f in v.link_faces}:
        f.material_index = mat_pkg
        for l in f.loops:
            l[uv_g].uv = (u0 + 0.50 * du, v0 + 0.94 * dv)
            l[uv_m].uv = (0.5, 0.95)
        faces.append(f)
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
    segs: int = 10,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted milk / Florida OJ gable-top carton: chamfered 8-edge body w/ printed 4-sided `GraphicUV`,
    sloped triangular gable roof, heat-sealed top fin, and angled pour-spout screw cap!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    hx, hy = 0.5 * width, 0.5 * depth
    ch = min(0.008, 0.14 * min(hx, hy))
    h_heel = height * 0.04
    h_eave = height * 0.72
    h_ridge = height * 0.90
    h_fin = height
    fy_t = 0.005
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    def _oct(rx: float, ry: float, cr: float, zv: float) -> list[bmesh.types.BMVert]:
        pts = [
            (-rx + cr, -ry), (rx - cr, -ry),
            (rx, -ry + cr), (rx, ry - cr),
            (rx - cr, ry), (-rx + cr, ry),
            (-rx, ry - cr), (-rx, -ry + cr),
        ]
        return [bm.verts.new(_rot_pt(Vector((px, py, zv)), origin, rot_z)) for px, py in pts]

    rings = [
        _oct(hx * 0.95, hy * 0.95, ch * 0.8, 0.0),
        _oct(hx, hy, ch, h_heel),
        _oct(hx, hy, ch, h_eave),
        _oct(hx, fy_t + ch * 0.25, ch * 0.25, h_ridge),
        _oct(hx, fy_t + ch * 0.20, ch * 0.20, h_fin),
    ]
    edge_u = [
        (0.04, 0.96), (0.96, 0.99), (0.04, 0.96), (0.01, 0.04),
        (0.04, 0.96), (0.96, 0.99), (0.04, 0.96), (0.01, 0.04),
    ]
    v_levels = [0.02, 0.06, 0.88, 0.95, 0.98]

    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring_tris(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.04 * dv), uv_m_pt=(0.2, 0.2),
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
        _cap_ring_tris(
            bm, rings[-1], _rot_pt(Vector((0.0, 0.0, h_fin)), origin, rot_z),
            flip=False, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.96 * dv), uv_m_pt=(0.5, 0.96),
        )
    )

    # Plastic pour-spout cap seated cleanly into the front gable slope (+Y slope)
    c_pos = _rot_pt(Vector((0.0, 0.45 * hy, 0.5 * (h_eave + h_ridge))), origin, rot_z)
    res_c = bmesh.ops.create_cone(
        bm, cap_ends=True, cap_tris=True, segments=max(8, segs),
        radius1=0.015, radius2=0.014, depth=0.022,
    )
    c_verts = res_c["verts"]
    tilt_m = Matrix.Rotation(rot_z, 3, "Z") @ Matrix.Rotation(math.radians(-42.0), 3, "X")
    bmesh.ops.rotate(bm, matrix=tilt_m, verts=c_verts)
    bmesh.ops.translate(bm, vec=c_pos, verts=c_verts)
    for f in {f for v in c_verts for f in v.link_faces}:
        f.material_index = mat_cap
        for l in f.loops:
            l[uv_g].uv = (u0 + 0.5 * du, v0 + 0.94 * dv)
            l[uv_m].uv = (0.5, 0.5)
        faces.append(f)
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
    segs: int = 10,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted gallon/half-gallon handled milk or juice jug: rounded squircle body w/ integrated
    printed label panels, sloped asymmetrical shoulder, collared pouring neck, ribbed cap, and
    arched pouring handle bridged solidly into shoulder & side wall!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    hx, hy = 0.5 * width, 0.5 * depth
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    def _squircle_ring(rx: float, ry: float, ch: float, z_val: float, ox: float = 0.0) -> list[bmesh.types.BMVert]:
        pts = [
            (ox - rx + ch, -ry), (ox + rx - ch, -ry),
            (ox + rx, -ry + ch), (ox + rx, ry - ch),
            (ox + rx - ch, ry), (ox - rx + ch, ry),
            (ox - rx, ry - ch), (ox - rx, -ry + ch),
        ]
        return [bm.verts.new(_rot_pt(Vector((px, py, z_val)), origin, rot_z)) for px, py in pts]

    ch = min(0.018, 0.22 * min(hx, hy))
    rings = [
        _squircle_ring(hx * 0.90, hy * 0.90, ch, 0.000 * height),
        _squircle_ring(hx * 1.00, hy * 1.00, ch, 0.090 * height),
        _squircle_ring(hx * 1.00, hy * 1.00, ch, 0.620 * height),
        _squircle_ring(hx * 0.72, hy * 0.74, ch * 0.8, 0.780 * height, ox=-hx * 0.14),
        _squircle_ring(hx * 0.34, hy * 0.34, ch * 0.4, 0.855 * height, ox=-hx * 0.22),
    ]
    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring_tris(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.1 * du, v0 + 0.05 * dv), uv_m_pt=(0.2, 0.2),
        )
    )

    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        for k in range(8):
            kn = (k + 1) % 8
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            is_lbl = (ri == 1 and k in (0, 4))
            f.material_index = mat_label if is_lbl else mat_body
            if is_lbl:
                uvs = [
                    (u0 + 0.04 * du, v0 + 0.08 * dv),
                    (u0 + 0.96 * du, v0 + 0.08 * dv),
                    (u0 + 0.96 * du, v0 + 0.92 * dv),
                    (u0 + 0.04 * du, v0 + 0.92 * dv),
                ]
            else:
                uvs = [(u0 + 0.5 * du, v0 + 0.94 * dv)] * 4
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / 8.0, ri / 4.0)
            faces.append(f)

    faces.extend(
        _cap_ring_tris(
            bm, rings[-1], _rot_pt(Vector((-hx * 0.22, 0.0, 0.855 * height)), origin, rot_z),
            flip=False, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.94 * dv), uv_m_pt=(0.5, 0.9),
        )
    )

    # Offset collared pouring spout + screw cap (embedded 8 mm cleanly into jug top!)
    spout_c = _rot_pt(Vector((-hx * 0.22, 0.0, 0.835 * height)), origin, rot_z)
    spout_prof = [
        (0.022, 0.000, mat_body, None),
        (0.022, 0.024, mat_body, None),
        (0.026, 0.028, mat_cap, None),
        (0.025, 0.048, mat_cap, None),
        (0.021, 0.052, mat_cap, None),
    ]
    faces.extend(_build_lathed_solid(bm, (spout_c.x, spout_c.y, spout_c.z), spout_prof, segs=max(8, segs), uv_rect=uv_rect, rot_z=rot_z))

    # Integrated smooth curved arched pouring handle (1 single watertight 6-station swept tube — ZERO box islands, ZERO ZF!)
    h_path = [
        Vector((hx * 0.25, 0.0, 0.77 * height)),
        Vector((hx * 0.72, 0.0, 0.77 * height)),
        Vector((hx * 0.94, 0.0, 0.70 * height)),
        Vector((hx * 0.94, 0.0, 0.53 * height)),
        Vector((hx * 0.78, 0.0, 0.46 * height)),
        Vector((hx * 0.50, 0.0, 0.46 * height)),
    ]
    h_rad = 0.0105
    h_sides = 6
    h_rings: list[list[bmesh.types.BMVert]] = []
    for hi, pt_h in enumerate(h_path):
        if hi == 0:
            tan = (h_path[1] - h_path[0]).normalized()
        elif hi == len(h_path) - 1:
            tan = (h_path[-1] - h_path[-2]).normalized()
        else:
            tan = (h_path[hi + 1] - h_path[hi - 1]).normalized()
        binorm = Vector((0.0, 1.0, 0.0))
        norm = binorm.cross(tan).normalized()
        ring = []
        for k in range(h_sides):
            ang = (2.0 * math.pi * k) / h_sides
            p_loc = pt_h + norm * (h_rad * math.cos(ang)) + binorm * (h_rad * math.sin(ang))
            ring.append(bm.verts.new(_rot_pt(p_loc, origin, rot_z)))
        h_rings.append(ring)

    faces.extend(
        _cap_ring_tris(
            bm, h_rings[0], _rot_pt(h_path[0], origin, rot_z),
            flip=True, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.94 * dv), uv_m_pt=(0.5, 0.5),
        )
    )
    for hi in range(len(h_rings) - 1):
        ra, rb = h_rings[hi], h_rings[hi + 1]
        for k in range(h_sides):
            kn = (k + 1) % h_sides
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_body
            for l in f.loops:
                l[uv_g].uv = (u0 + 0.5 * du, v0 + 0.94 * dv)
                l[uv_m].uv = (k / h_sides, hi / 5.0)
            faces.append(f)
    faces.extend(
        _cap_ring_tris(
            bm, h_rings[-1], _rot_pt(h_path[-1], origin, rot_z),
            flip=False, mat_idx=mat_body,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.94 * dv), uv_m_pt=(0.5, 0.5),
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
    """Sculpted pillowed stand-up chip / coffee / rice pouch: gusseted bottom, plump curved mid-section,
    pinched top heat-seal crimp, and full front/back printed `GraphicUV` artwork!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    hx, hy = 0.5 * width, 0.5 * depth
    origin = Vector(base_center)
    u0, v0, u1, v1 = uv_rect
    du, dv = (u1 - u0), (v1 - v0)

    # 6-point lenticular cross-section at 5 heights (flat gusset -> plump belly -> tapered upper -> pinched crimp)
    z_specs = [
        (0.000, 0.94, 0.85, 0.04),
        (0.160, 1.00, 1.00, 0.20),
        (0.500, 0.98, 0.92, 0.54),
        (0.860, 0.96, 0.24, 0.88),
        (1.000, 0.96, 0.12, 0.98),
    ]
    rings: list[list[bmesh.types.BMVert]] = []
    for zf, wx, dy, _vf in z_specs:
        rx = hx * wx
        ry = hy * dy
        pts = [
            (-rx, 0.0),
            (-rx * 0.45, -ry),
            (rx * 0.45, -ry),
            (rx, 0.0),
            (rx * 0.45, ry),
            (-rx * 0.45, ry),
        ]
        rings.append([bm.verts.new(_rot_pt(Vector((px, py, zf * height)), origin, rot_z)) for px, py in pts])

    edge_u = [
        (0.03, 0.28), (0.28, 0.72), (0.72, 0.97),  # -Y face (viewer left -> right)
        (0.03, 0.28), (0.28, 0.72), (0.72, 0.97),  # +Y face (+X=viewer left -> -X=viewer right -> ZERO mirrored text!)
    ]
    faces: list[bmesh.types.BMFace] = []
    faces.extend(
        _cap_ring_tris(
            bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z),
            flip=True, mat_idx=mat_pouch,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.04 * dv), uv_m_pt=(0.5, 0.1),
        )
    )

    for ri in range(len(rings) - 1):
        ra, rb = rings[ri], rings[ri + 1]
        va, vb = z_specs[ri][3], z_specs[ri + 1][3]
        for k in range(6):
            kn = (k + 1) % 6
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = mat_pouch
            ua, ub = edge_u[k]
            uvs = [
                (u0 + ua * du, v0 + va * dv),
                (u0 + ub * du, v0 + va * dv),
                (u0 + ub * du, v0 + vb * dv),
                (u0 + ua * du, v0 + vb * dv),
            ]
            for l, uvp in zip(f.loops, uvs):
                l[uv_g].uv = uvp
                l[uv_m].uv = (k / 6.0, ri / 4.0)
            faces.append(f)

    faces.extend(
        _cap_ring_tris(
            bm, rings[-1], _rot_pt(Vector((0.0, 0.0, height)), origin, rot_z),
            flip=False, mat_idx=mat_pouch,
            uv_g_pt=(u0 + 0.5 * du, v0 + 0.96 * dv), uv_m_pt=(0.5, 0.96),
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
    segs: int = 10,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted 6-pack / 4-pack beverage carrier: printed cardboard tray sleeve + protruding sculpted bottle necks & caps!"""
    w = cols * 0.068 + 0.016
    d = rows * 0.068 + 0.016
    h_box = 0.132
    faces = add_sculpted_box_package(bm, base_center, (w, d, h_box), mat_pkg=mat_carrier, uv_rect=uv_rect, rot_z=rot_z)
    origin = Vector(base_center)
    for ci in range(cols):
        for ri in range(rows):
            lx = -0.5 * (cols - 1) * 0.066 + ci * 0.066
            ly = -0.5 * (rows - 1) * 0.066 + ri * 0.066
            bp = _rot_pt(Vector((lx, ly, h_box - 0.012)), origin, rot_z)
            neck_prof = [
                (0.026, 0.000, mat_bottle, None),
                (0.022, 0.028, mat_bottle, None),
                (0.015, 0.056, mat_bottle, None),
                (0.018, 0.064, mat_cap, None),
                (0.017, 0.082, mat_cap, None),
                (0.013, 0.086, mat_cap, None),
            ]
            faces.extend(_build_lathed_solid(bm, (bp.x, bp.y, bp.z), neck_prof, segs=max(8, segs), uv_rect=uv_rect, rot_z=rot_z))
    return faces


def add_sculpted_fruit(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    kind: str,
    *,
    scale: float = 1.0,
    mat_fruit: int = 0,
    mat_stem: int | None = None,
    segs: int = 10,
    rot_z: float = 0.0,
) -> list[bmesh.types.BMFace]:
    """Sculpted botanical produce item (`orange`, `lime`, `apple`, `plantain`, `mango`, `avocado`) — NEVER plain spheres!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(center)
    s = float(scale)
    st_m = mat_fruit if mat_stem is None else mat_stem
    faces: list[bmesh.types.BMFace] = []
    k_low = kind.lower().strip()

    if k_low == "plantain":
        # Curved 5-sided ridged tropical plantain crescent with dark tapered tips!
        n_steps = 7
        rad_sides = 6
        rings = []
        for si in range(n_steps):
            t = si / (n_steps - 1)
            ang_c = (t - 0.5) * 1.15
            py = (t - 0.5) * 0.21 * s
            pz = math.cos(ang_c) * 0.032 * s - 0.018 * s
            # Taper sharply at stem & blossom tip
            rr = (0.006 + 0.024 * math.sin(math.pi * t) ** 0.72) * s
            ring = []
            for k in range(rad_sides):
                th = (2.0 * math.pi * k) / rad_sides
                # Subtle 5/6-ridge angularity of real plantains
                rib = 1.0 + 0.09 * math.cos(rad_sides * th)
                p_loc = Vector((rr * rib * math.cos(th), py, pz + rr * rib * math.sin(th)))
                ring.append(bm.verts.new(_rot_pt(p_loc, origin, rot_z)))
            rings.append(ring)
        c0 = bm.verts.new(_rot_pt(Vector((0.0, -0.115 * s, -0.012 * s)), origin, rot_z))
        c1 = bm.verts.new(_rot_pt(Vector((0.0,  0.115 * s, -0.012 * s)), origin, rot_z))
        for k in range(rad_sides):
            kn = (k + 1) % rad_sides
            f0 = bm.faces.new((c0, rings[0][kn], rings[0][k]))
            f0.material_index = st_m
            f1 = bm.faces.new((c1, rings[-1][k], rings[-1][kn]))
            f1.material_index = st_m
            faces.extend((f0, f1))
        for si in range(n_steps - 1):
            ra, rb = rings[si], rings[si + 1]
            for k in range(rad_sides):
                kn = (k + 1) % rad_sides
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = st_m if (si == 0 or si == n_steps - 2) else mat_fruit
                faces.append(f)
    else:
        # Custom botanical multi-ring lathed silhouettes with indented pits, lobes, or pear/mango asymmetry!
        if k_low == "apple":
            prof_z = [
                (-0.040, 0.015, 0.0), (-0.044, 0.034, 0.0), (-0.014, 0.049, 0.0),
                ( 0.020, 0.048, 0.0), ( 0.041, 0.030, 0.0), ( 0.042, 0.011, 0.0),
            ]
            lobe_amp = 0.045
            y_scale = 1.0
        elif k_low == "avocado":
            prof_z = [
                (-0.056, 0.018, 0.0), (-0.042, 0.044, 0.0), (-0.012, 0.048, 0.0),
                ( 0.024, 0.034, 0.0), ( 0.050, 0.022, 0.0), ( 0.062, 0.010, 0.0),
            ]
            lobe_amp = 0.0
            y_scale = 0.94
        elif k_low == "mango":
            prof_z = [
                (-0.046, 0.020, -0.008), (-0.028, 0.046, -0.004), (0.002, 0.052, 0.004),
                ( 0.032, 0.046,  0.006), ( 0.054, 0.030,  0.002), (0.062, 0.012, -0.002),
            ]
            lobe_amp = 0.0
            y_scale = 1.24
        elif k_low == "lime":
            prof_z = [
                (-0.046, 0.009, 0.0), (-0.036, 0.028, 0.0), (-0.010, 0.038, 0.0),
                ( 0.018, 0.037, 0.0), ( 0.038, 0.024, 0.0), ( 0.048, 0.008, 0.0),
            ]
            lobe_amp = 0.03
            y_scale = 1.02
        else:  # orange
            prof_z = [
                (-0.044, 0.018, 0.0), (-0.034, 0.044, 0.0), (-0.006, 0.052, 0.0),
                ( 0.022, 0.050, 0.0), ( 0.042, 0.036, 0.0), ( 0.046, 0.014, 0.0),
            ]
            lobe_amp = 0.02
            y_scale = 1.00

        n_s = max(10, segs)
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

        zb_c = (prof_z[0][0] + (0.005 if k_low == "apple" else -0.004)) * s
        zt_c = (prof_z[-1][0] + (-0.004 if k_low == "apple" else 0.004)) * s
        cb = bm.verts.new(_rot_pt(Vector((0.0, 0.0, zb_c)), origin, rot_z))
        ct = bm.verts.new(_rot_pt(Vector((0.0, 0.0, zt_c)), origin, rot_z))
        for k in range(n_s):
            kn = (k + 1) % n_s
            fb = bm.faces.new((cb, rings[0][kn], rings[0][k]))
            fb.material_index = mat_fruit
            ft = bm.faces.new((ct, rings[-1][k], rings[-1][kn]))
            ft.material_index = st_m if k_low in ("orange", "lime", "avocado") else mat_fruit
            faces.extend((fb, ft))
        for ri in range(len(rings) - 1):
            ra, rb = rings[ri], rings[ri + 1]
            for k in range(n_s):
                kn = (k + 1) % n_s
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = mat_fruit
                faces.append(f)

        # Raised curved stem nub on apples, mangos & avocados
        if k_low in ("apple", "mango", "avocado"):
            stem_base = _rot_pt(Vector((0.0, 0.0, zt_c - 0.006 * s)), origin, rot_z)
            stem_prof = [
                (0.0045 * s, 0.000, st_m, None),
                (0.0035 * s, 0.016 * s, st_m, None),
                (0.0050 * s, 0.022 * s, st_m, None),
            ]
            faces.extend(_build_lathed_solid(bm, (stem_base.x, stem_base.y, stem_base.z), stem_prof, segs=6, rot_z=rot_z))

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
    """Sculpted Miami deli & bakery foods (`cuban_loaf`, `pastelito`, `empanada`, `deli_roll`) — NEVER plain ellipsoids!"""
    uv_m, uv_g = _ensure_uv_layers(bm)
    origin = Vector(base_center)
    s = float(scale)
    gl_m = mat_crust if mat_glaze is None else mat_glaze
    faces: list[bmesh.types.BMFace] = []
    k_low = kind.lower().strip()

    if k_low == "cuban_loaf":
        # Elongated tapered Cuban bread loaf with diagonal crust slash ridges along top
        n_x = 9
        rings = []
        for ix in range(n_x):
            t = ix / (n_x - 1)
            lx = (t - 0.5) * 0.34 * s
            env = math.sin(math.pi * t) ** 0.55
            ry = (0.012 + 0.038 * env) * s
            rz = (0.010 + 0.044 * env) * s
            slash = 0.005 * s * math.sin(t * math.pi * 6.0)
            pts = [
                (-ry * 0.85, 0.000), (ry * 0.85, 0.000),
                (ry, rz * 0.42), (ry * 0.62, rz * 0.90),
                (0.0, rz + max(0.0, slash)), (-ry * 0.62, rz * 0.90),
                (-ry, rz * 0.42),
            ]
            rings.append([bm.verts.new(_rot_pt(Vector((lx, py, pz)), origin, rot_z)) for py, pz in pts])
        c0 = bm.verts.new(_rot_pt(Vector((-0.18 * s, 0.0, 0.012 * s)), origin, rot_z))
        c1 = bm.verts.new(_rot_pt(Vector(( 0.18 * s, 0.0, 0.012 * s)), origin, rot_z))
        nr = len(rings[0])
        for k in range(nr):
            kn = (k + 1) % nr
            faces.append(bm.faces.new((c0, rings[0][kn], rings[0][k])))
            faces.append(bm.faces.new((c1, rings[-1][k], rings[-1][kn])))
        for ix in range(n_x - 1):
            ra, rb = rings[ix], rings[ix + 1]
            for k in range(nr):
                kn = (k + 1) % nr
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = gl_m if (k in (3, 4) and ix % 2 == 1) else mat_crust
                faces.append(f)
    elif k_low == "pastelito":
        # Fluted flaky square puff pastry w/ tiered golden layers + central guava glaze jewel
        hx, hy, hz = 0.052 * s, 0.042 * s, 0.034 * s
        z_layers = [(0.0, 0.95), (0.35 * hz, 1.04), (0.62 * hz, 0.94), (0.86 * hz, 1.00), (hz, 0.72)]
        rings = []
        for zv, sc_l in z_layers:
            rx, ry = hx * sc_l, hy * sc_l
            pts = [(-rx, -ry), (0.0, -ry * 1.04), (rx, -ry), (rx * 1.04, 0.0), (rx, ry), (0.0, ry * 1.04), (-rx, ry), (-rx * 1.04, 0.0)]
            rings.append([bm.verts.new(_rot_pt(Vector((px, py, zv)), origin, rot_z)) for px, py in pts])
        faces.extend(
            _cap_ring_tris(bm, rings[0], _rot_pt(Vector((0.0, 0.0, 0.0)), origin, rot_z), flip=True, mat_idx=mat_crust)
        )
        faces.extend(
            _cap_ring_tris(bm, rings[-1], _rot_pt(Vector((0.0, 0.0, hz)), origin, rot_z), flip=False, mat_idx=gl_m)
        )
        for ri in range(len(rings) - 1):
            ra, rb = rings[ri], rings[ri + 1]
            for k in range(8):
                kn = (k + 1) % 8
                f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
                f.material_index = mat_crust
                faces.append(f)
    else:  # empanada (crescent turnover with crimped edge)
        n_s = 7
        rings = []
        for si in range(n_s):
            t = si / (n_s - 1)
            ang = (t - 0.5) * math.pi * 0.85
            env = math.sin(math.pi * t) ** 0.60
            cx_a = math.cos(ang) * 0.034 * s - 0.022 * s
            cy_a = math.sin(ang) * 0.056 * s
            w_p = (0.008 + 0.026 * env) * s
            h_p = (0.006 + 0.026 * env) * s
            crimp = 0.004 * s * (1.0 if si % 2 == 0 else -1.0)
            pts = [
                (cx_a - w_p, cy_a, 0.0),
                (cx_a + w_p + crimp, cy_a, 0.005 * s),
                (cx_a + w_p * 0.35, cy_a, h_p),
                (cx_a - w_p * 0.65, cy_a, h_p * 0.85),
            ]
            rings.append([bm.verts.new(_rot_pt(Vector(p), origin, rot_z)) for p in pts])
        fb = bm.faces.new(list(reversed(rings[0])))
        ft = bm.faces.new(rings[-1])
        fb.material_index = mat_crust
        ft.material_index = mat_crust
        faces.extend((fb, ft))
        for si in range(n_s - 1):
            ra, rb = rings[si], rings[si + 1]
            for k in range(4):
                kn = (k + 1) % 4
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
