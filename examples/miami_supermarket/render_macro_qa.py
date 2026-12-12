r"""Photorealistic Miami Daylight Cycles GPU (`OPTIX`, Power-Safe) Multi-Angle & Interior Macro QA Renderer
for Sol Market — Miami Neighborhood Supermarket & Convenience Store.
"""
from __future__ import annotations

import math
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
RENDERS_DIR = os.path.join(THIS_DIR, "renders")

if "--compose-only" not in sys.argv:
    import bpy
    from mathutils import Vector

    ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
    for _p in (THIS_DIR, ENGINE_BLENDER):
        if _p not in sys.path:
            sys.path.insert(0, _p)

    from vflib import bake, core  # noqa: E402
    import build_miami_supermarket as builder  # noqa: E402


def setup_miami_sky_and_fill(sc: bpy.types.Scene, lighting_mode: str = "midday") -> bpy.types.Collection:
    st_col = core.fresh_collection("VF_MiamiMarket_Studio")
    world = bpy.data.worlds.get("VF_MiamiMarketSky") or bpy.data.worlds.new("VF_MiamiMarketSky")
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    try:
        sky.sky_type = "NISHITA"
        sky.sun_disc = True
        sky.sun_size = math.radians(1.0)
        sky.sun_elevation = math.radians(32.0)
        sky.sun_rotation = math.radians(136.0)
        sky.sun_intensity = 0.55
        bg.inputs["Strength"].default_value = 0.16
        sky.air_density = 1.25
        if hasattr(sky, "aerosol_density"):
            sky.aerosol_density = 0.48
        elif hasattr(sky, "dust_density"):
            sky.dust_density = 0.48
        sky.ozone_density = 3.2
    except Exception:
        pass

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geom.outputs["Incoming"], sep.inputs["Vector"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.clamp = True
    mr.inputs["From Min"].default_value = -0.02
    mr.inputs["From Max"].default_value = 0.04
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    haze_col = (0.18, 0.21, 0.25, 1.0)
    sky_col = bake.mix_rgba(nt, mr.outputs["Result"], sky.outputs["Color"], haze_col)
    nt.links.new(sky_col, bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    sc.world = world

    # Soft invisible interior bounce fill lights (`visible_glossy = False` -> ZERO disc glare in storefront glass!)
    fills = [
        ("VF_IntFill_Checkouts", (-6.2, 4.4, 3.60), (5.5, 3.6), 340.0, (0.96, 0.98, 1.0)),
        ("VF_IntFill_Aisles", (-2.6, 0.4, 3.60), (7.5, 5.2), 420.0, (0.97, 0.98, 1.0)),
        ("VF_IntFill_ProduceDeli", (6.8, 1.2, 3.60), (6.0, 7.0), 420.0, (1.00, 0.96, 0.90)),
        ("VF_IntFill_Stockroom", (-1.0, -5.8, 4.10), (14.0, 3.8), 320.0, (0.95, 0.97, 1.0)),
    ]
    for lname, loc, sz, energy, col_rgb in fills:
        ld = bpy.data.lights.new(lname, type="AREA")
        ld.shape = "RECTANGLE"
        ld.size = sz[0]
        ld.size_y = sz[1]
        ld.energy = energy
        ld.color = col_rgb
        lo = bpy.data.objects.new(lname, ld)
        lo.location = loc
        lo.rotation_euler = (0.0, 0.0, 0.0)
        lo.visible_glossy = False
        lo.visible_camera = False
        st_col.objects.link(lo)

    sc.render.film_transparent = False
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    sc.view_settings.exposure = -1.35
    return st_col


def render_cam(
    sc: bpy.types.Scene,
    st_col: bpy.types.Collection,
    loc: tuple[float, float, float],
    target: tuple[float, float, float],
    lens_mm: float,
    out_path: str,
    *,
    w: int = 1280,
    h: int = 720,
    samples: int = 48,
) -> None:
    cd = bpy.data.cameras.new("VF_MacroCam")
    cd.lens = lens_mm
    cd.clip_start = 0.05
    cd.clip_end = 400.0
    co = bpy.data.objects.new("VF_MacroCam", cd)
    co.location = Vector(loc)
    direction = Vector(target) - Vector(loc)
    co.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    st_col.objects.link(co)
    sc.camera = co
    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    bake.render_still_safe(sc, out_path)
    bpy.data.objects.remove(co, do_unlink=True)
    bpy.data.cameras.remove(cd)


CAMERAS = [
    ("hero_front_34.png", "1. Miami Daylight Hero 3/4 — Storefront, Canopy, Marquee & ICE/Vending", (17.5, 22.0, 3.6), (0.0, 2.0, 2.8), 28.0),
    ("hero_rear_dock.png", "2. Rear Service & Loading Dock 3/4 — Bay Door, Bollards & Receiving Sign", (-16.5, -20.5, 3.8), (-1.5, -5.5, 2.4), 28.0),
    ("int_checkouts_carts.png", "3. Interior — Checkout Lanes, POS Terminals, Cart Corral & Window Posters", (-1.2, 2.5, 1.95), (-7.2, 4.6, 1.15), 22.0),
    ("int_aisles_coolers.png", "4. Interior — Stocked Gondola Aisles, Bilingual Markers & Glass Coolers", (1.6, 4.5, 2.15), (-6.8, -1.8, 1.35), 22.0),
    ("int_produce_deli.png", "5. Interior — Fresh Produce Islands, Hanging CAD Scale & Miami Deli/Cafe", (1.8, 4.8, 2.10), (7.8, -0.6, 1.35), 22.0),
    ("int_deli_backprep_stock.png", "6. Interior — Deli Espresso, CAD Slicer, Bakery Showcase & Back Counter", (5.0, 1.6, 1.85), (9.6, -1.8, 1.25), 24.0),
]


def compose_sheet() -> None:
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    cw, ch, pad, hdr = 960, 540, 16, 40
    sheet = Image.new("RGB", (cw * 2 + pad * 3, (ch + hdr) * 3 + pad * 4), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for idx, (fname, title, *_rest) in enumerate(CAMERAS):
        r, c = divmod(idx, 2)
        x0 = pad + c * (cw + pad)
        y0 = pad + r * (ch + hdr + pad)
        draw.text((x0, y0 + 8), title, fill=(242, 246, 250), font=font)
        p = os.path.join(RENDERS_DIR, fname)
        if os.path.isfile(p):
            sheet.paste(Image.open(p).convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS), (x0, y0 + hdr))
    out = os.path.join(RENDERS_DIR, "interior_and_hero_sheet.png")
    sheet.save(out)
    print(f"[MacroQA] Composed {out}")


def main() -> int:
    os.makedirs(RENDERS_DIR, exist_ok=True)
    builder.build_all(clear_scene=True)
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    st_col = setup_miami_sky_and_fill(sc, lighting_mode="midday")
    try:
        for fname, _title, loc, tgt, lens in CAMERAS:
            sc.view_settings.exposure = -0.50 if fname.startswith("int_") else -1.55
            render_cam(sc, st_col, loc, tgt, lens, os.path.join(RENDERS_DIR, fname), w=1280, h=720, samples=44)
    finally:
        core.clear_collection(st_col)
        bpy.data.collections.remove(st_col)
    return 0


if __name__ == "__main__":
    if "--compose-only" in sys.argv:
        compose_sheet()
        raise SystemExit(0)
    raise SystemExit(main())
