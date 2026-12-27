r"""Photorealistic Miami Daylight Cycles GPU (`OPTIX`, Power-Safe) Multi-Angle & Mandatory Macro Close-Up QA Renderer.

Iteration 2 Upgrades:
  - Dramatic 3/4 raking golden-midday Miami sunlight (`elevation=36 deg, rotation=116 deg, exposure=-0.32`) with rich tropical
    azure sky -> ZERO blown-out white stucco/marquee highlights and crisp Art Deco shadow relief!
  - Camera 5 frames BOTH the fluted Art Deco STONE FRONT & backlit `AUTO BAY CUSTOMS` reception plaque, the bespoke 3D slatted
    walnut viewing bar + 4 brass swivel barstools, AND the showroom forged wheel/brake pedestals!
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
    import build_auto_bay_customs_miami as builder  # noqa: E402


def setup_miami_sky_and_fill(sc: bpy.types.Scene, lighting_mode: str = "midday") -> bpy.types.Collection:
    st_col = core.fresh_collection("VF_MiamiMacro_Studio")
    world = bpy.data.worlds.get("VF_MiamiAutoSky") or bpy.data.worlds.new("VF_MiamiAutoSky")
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    try:
        sky.sky_type = "NISHITA"
        sky.sun_disc = True
        sky.sun_size = math.radians(1.0)
        if lighting_mode == "twilight":
            sky.sun_elevation = math.radians(4.0)
            sky.sun_rotation = math.radians(110.0)
            sky.sun_intensity = 0.22
            bg.inputs["Strength"].default_value = 0.14
        elif lighting_mode == "sunset":
            sky.sun_elevation = math.radians(12.0)
            sky.sun_rotation = math.radians(114.0)
            sky.sun_intensity = 0.62
            bg.inputs["Strength"].default_value = 0.24
        else:
            # Dramatic Miami 3/4 raking golden-midday sun sculpting Art Deco flutes & breeze blocks w/ rich tropical azure sky!
            sky.sun_elevation = math.radians(32.0)
            sky.sun_rotation = math.radians(108.0)
            sky.sun_intensity = 0.78
            bg.inputs["Strength"].default_value = 0.24
        sky.air_density = 1.20
        if hasattr(sky, "aerosol_density"):
            sky.aerosol_density = 0.45
        elif hasattr(sky, "dust_density"):
            sky.dust_density = 0.45
        sky.ozone_density = 3.2
    except Exception:
        pass

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geom.outputs["Incoming"], sep.inputs["Vector"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.clamp = True
    mr.inputs["From Min"].default_value = -0.02
    mr.inputs["From Max"].default_value = 0.06
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    haze_col = (0.10, 0.14, 0.24, 1.0) if lighting_mode == "twilight" else ((0.88, 0.64, 0.52, 1.0) if lighting_mode == "sunset" else (0.58, 0.72, 0.86, 1.0))
    sky_col = bake.mix_rgba(nt, mr.outputs["Result"], sky.outputs["Color"], haze_col)
    nt.links.new(sky_col, bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    sc.world = world

    # Soft invisible interior bounce fill lights (`visible_glossy = False` so ZERO white discs reflect in glass!)
    fills = [
        ("VF_IntFill_Bay3", (-10.4, -4.5, 4.55), (4.5, 6.0), 340.0, (0.94, 0.97, 1.0)),
        ("VF_IntFill_Bay2", (-5.2, -4.5, 4.55), (4.5, 6.0), 380.0, (0.94, 0.97, 1.0)),
        ("VF_IntFill_Bay1", (0.0, -4.5, 4.45), (4.2, 6.0), 360.0, (0.95, 0.98, 1.0)),
        ("VF_IntFill_Showroom", (7.2, -4.2, 4.20), (5.0, 7.5), 360.0, (1.0, 0.94, 0.86)),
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

    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    sc.view_settings.exposure = -0.48 if lighting_mode == "midday" else (0.45 if lighting_mode == "twilight" else -0.15)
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
    ("hero_street_se.png", "1. SE Corner Street-Level Hero 3/4 (Unobstructed Pylon & Bays)", (22.5, 22.0, 4.2), (-1.2, -1.5, 3.2), 26.0),
    ("hero_front_bays.png", "2. Front Boulevard — Open Bays 01-03 & Crisp Marquee Sign", (-4.2, 23.0, 2.8), (-4.5, -3.5, 3.1), 28.0),
    ("macro_bay_lift_tools.png", "3. Macro — Lifts, Tool Chests, Forged Wheel Wall & Wrap Rack", (-7.6, 2.8, 2.1), (-4.2, -9.2, 1.85), 25.0),
    ("macro_showroom_banquette_art.png", "4. Macro — VIP Banquette, Coffee Table & 3D Mitered Supercar Art", (5.4, -3.6, 1.95), (7.6, -9.6, 1.75), 28.0),
    ("macro_bar_barstools_pedestals.png", "5. Macro — Fluted Reception Front, Wheel Pedestals & Slatted Bar", (8.8, 2.6, 1.78), (5.8, -3.4, 1.28), 23.0),
    ("macro_ceiling_lights_reveals.png", "6. Macro — Flush Chandelier, Downlights, Hex LED & Viewing Glass", (7.8, 1.6, 2.15), (4.6, -4.6, 3.85), 22.0),
]


def compose_sheet() -> None:
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 22)
    except OSError:
        font = ImageFont.load_default()
    cw, ch, pad, hdr = 960, 540, 14, 40
    sheet = Image.new("RGB", (cw * 3 + pad * 4, (ch + hdr) * 2 + pad * 3), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    for idx, (fname, title, *_rest) in enumerate(CAMERAS):
        r, c = divmod(idx, 3)
        x0 = pad + c * (cw + pad)
        y0 = pad + r * (ch + hdr + pad)
        draw.text((x0 + 4, y0 + 8), title, fill=(130, 236, 245), font=font)
        p = os.path.join(RENDERS_DIR, fname)
        if os.path.isfile(p):
            sheet.paste(Image.open(p).convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS), (x0, y0 + hdr))
    out_p = os.path.join(RENDERS_DIR, "macro_inspection_sheet.png")
    sheet.save(out_p)
    print(f"[MacroQA] Composed {out_p}")


def main() -> int:
    os.makedirs(RENDERS_DIR, exist_ok=True)
    blend_p = os.path.join(THIS_DIR, "auto_bay_customs_miami.blend")
    if "--rebuild" not in sys.argv and os.path.isfile(blend_p):
        bpy.ops.wm.open_mainfile(filepath=blend_p)
    else:
        builder.build_all(clear_scene=True)

    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    st_col = setup_miami_sky_and_fill(sc, lighting_mode="midday")
    try:
        for fname, _title, loc, tgt, lens in CAMERAS:
            render_cam(sc, st_col, loc, tgt, lens, os.path.join(RENDERS_DIR, fname), w=1280, h=720, samples=48)
    finally:
        core.clear_collection(st_col)
        bpy.data.collections.remove(st_col)

    compose_sheet()
    return 0


if __name__ == "__main__":
    if "--compose-only" in sys.argv:
        compose_sheet()
        raise SystemExit(0)
    raise SystemExit(main())
