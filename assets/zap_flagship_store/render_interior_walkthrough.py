r"""Render a 9-panel (3x3) Interior Walkthrough Contact Sheet for ZAP Flagship Store
covering EVERY interior room & functional zone via Cycles GPU (`OPTIX`, GPU denoiser):
  1. NW Entrance & Custom Miami JetCar
  2. Sneaker Wall Cages, LED Totems & ZAP Concrete Benches
  3. East Art Deco Sunburst Mural, Mannequins & White Spiral Staircase
  4. Fluted-Oak Cashwrap, POS Registers, Promo Board & Graphic Tee Gondola
  5. Community Recording Studio Pastel Art Deco Portal & ON AIR Neon
  6. Inside Recording Studio Control Room & Vocal Booth
  7. Mezzanine Executive Office (acs_01 Parity: Desk, Credenza, Vitrine, Platinum Plaque)
  8. Mezzanine VIP Waiting Lounge & Crimson Pop-Art Overview
  9. Back-of-House Sneaker Stockroom (192 ZAP Shoeboxes & Rear Service Exit)

Run ONLY via Velum Forge safe runner:
    .venv\Scripts\vforge.exe run assets\zap_flagship_store\render_interior_walkthrough.py
"""
from __future__ import annotations

import math
import os
import sys

import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import bake, core  # noqa: E402
import build_zap_store as builder  # noqa: E402

RENDERS_DIR = os.path.join(THIS_DIR, "renders")


def _add_area_light(name: str, loc: tuple[float, float, float], energy: float, size: float, size_y: float | None = None, color=(1.0, 0.96, 0.90), rot=(0.0, 0.0, 0.0)):
    ld = bpy.data.lights.new(name=name, type="AREA")
    ld.energy = energy
    ld.color = color
    ld.shape = "RECTANGLE" if size_y is not None else "SQUARE"
    ld.size = size
    if size_y is not None:
        ld.size_y = size_y
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    lo.rotation_euler = rot
    bpy.context.scene.collection.objects.link(lo)
    return lo


def _setup_interior_lights() -> None:
    # Daylight sky outside windows so glazing glows naturally into the retail floor
    world = bpy.context.scene.world
    if world is None:
        world = bpy.data.worlds.new("ZAP_Interior_World")
        bpy.context.scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.72, 0.85, 1.0, 1.0)
    bg.inputs["Strength"].default_value = 1.6
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # Exterior Miami sun streaming through NW/North/Collins storefronts
    sun_d = bpy.data.lights.new("Miami_Sun", type="SUN")
    sun_d.energy = 3.5
    sun_d.color = (1.0, 0.96, 0.88)
    sun_o = bpy.data.objects.new("Miami_Sun", sun_d)
    sun_o.rotation_euler = (math.radians(48.0), math.radians(-22.0), math.radians(145.0))
    bpy.context.scene.collection.objects.link(sun_o)

    # Main sales floor gallery ceiling fill lights (below bar joists Z=5.15 m)
    _add_area_light("L_Sales_NW", (-1.0, 4.5, 4.85), energy=900, size=4.5, size_y=4.5, color=(1.0, 0.97, 0.93))
    _add_area_light("L_Sales_NE", (6.5, 4.2, 4.85), energy=850, size=4.5, size_y=4.5, color=(1.0, 0.97, 0.93))
    _add_area_light("L_Sales_MidW", (-2.0, -1.5, 4.85), energy=850, size=4.5, size_y=4.5, color=(1.0, 0.97, 0.93))
    _add_area_light("L_Sales_MidE", (6.2, -1.5, 4.85), energy=900, size=4.5, size_y=4.5, color=(1.0, 0.96, 0.91))
    # Accent wall-wash for East Sunburst Mural & Spiral Staircase
    _add_area_light("L_Mural_Wash", (8.8, -2.5, 3.80), energy=450, size=3.2, size_y=1.6, color=(1.0, 0.95, 0.92), rot=(0.0, math.radians(-45.0), 0.0))

    # Recording Studio Control Room & Vocal Booth warm acoustic lights (below Z=2.70 m ceiling)
    _add_area_light("L_Studio_Ctrl", (2.2, -8.3, 2.58), energy=260, size=2.4, size_y=3.2, color=(1.0, 0.92, 0.82))
    _add_area_light("L_Studio_Vocal", (-0.95, -8.3, 2.58), energy=180, size=1.8, size_y=2.4, color=(1.0, 0.90, 0.80))

    # Mezzanine Executive Office (below Z=5.42 m drop ceiling) & VIP Lounge
    _add_area_light("L_Office_Main", (6.2, -8.4, 5.28), energy=520, size=4.6, size_y=3.2, color=(1.0, 0.96, 0.90))
    _add_area_light("L_Office_Art", (3.0, -8.5, 5.20), energy=220, size=2.0, size_y=2.0, color=(1.0, 0.95, 0.88))
    _add_area_light("L_Lounge_VIP", (-2.2, -8.4, 5.20), energy=360, size=3.4, size_y=2.8, color=(1.0, 0.96, 0.90))

    # Back-of-House Sneaker Stockroom & Fitting Rooms (below Z=2.70 m ceiling)
    _add_area_light("L_Stockroom", (-4.6, -8.4, 2.58), energy=280, size=2.8, size_y=3.6, color=(0.98, 0.98, 1.0))
    _add_area_light("L_Fittings", (7.6, -8.4, 2.58), energy=240, size=3.2, size_y=2.4, color=(1.0, 0.94, 0.86))


def _aim_camera(cam_obj: bpy.types.Object, eye: tuple[float, float, float], target: tuple[float, float, float], lens_mm: float = 24.0) -> None:
    cam_obj.location = Vector(eye)
    direction = Vector(target) - Vector(eye)
    cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam_obj.data.lens = lens_mm
    cam_obj.data.clip_start = 0.05
    cam_obj.data.clip_end = 150.0


def main() -> int:
    os.makedirs(RENDERS_DIR, exist_ok=True)
    # Optional: pass --baked-blend <path> or VELUM_BAKED_BLEND to render baked scene instead of procedural build
    baked_blend = os.environ.get("VELUM_BAKED_BLEND") or None
    for i, a in enumerate(sys.argv):
        if a == "--baked-blend" and i + 1 < len(sys.argv):
            baked_blend = sys.argv[i + 1]

    scale_mult = 1.0
    out_name = "interior_walkthrough.png"
    if baked_blend and os.path.isfile(baked_blend):
        bpy.ops.wm.open_mainfile(filepath=baked_blend)
        scale_mult = 4.0  # zap_flagship_store.blend is saved at 4.0x arch scale!
        out_name = "interior_walkthrough_baked.png"
        # Print exact world-anchored staging blend bbox verification too!
        staging_p = os.path.join(THIS_DIR, "zap_for_project_americas.blend")
        if os.path.isfile(staging_p):
            with bpy.data.libraries.load(staging_p, link=False) as (d_from, d_to):
                if "ZAP_Shell" in d_from.objects:
                    d_to.objects = ["ZAP_Shell"]
            sh = d_to.objects[0] if d_to.objects else None
            if sh is not None:
                pts = [sh.matrix_world @ Vector(c) for c in sh.bound_box]
                lo_s = (min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))
                hi_s = (max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))
                core.log(
                    f"[StagingCheck] ZAP_Shell world bbox BU: "
                    f"min=({lo_s[0]:.4f}, {lo_s[1]:.4f}, {lo_s[2]:.4f}) "
                    f"max=({hi_s[0]:.4f}, {hi_s[1]:.4f}, {hi_s[2]:.4f}) "
                    f"RobloxPkg={sh.get('Roblox Package ID')}"
                )
                bpy.data.objects.remove(sh, do_unlink=True)
    else:
        builder.build_all(clear_scene=True, detail_tier="standard")

    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    sc.cycles.samples = 48
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 10
    sc.cycles.diffuse_bounces = 4
    sc.cycles.glossy_bounces = 4
    sc.cycles.transmission_bounces = 10
    sc.cycles.transparent_max_bounces = 16
    # Ensure all pure-glass meshes pass direct sunlight noiselessly in Cycles
    for _o in bpy.data.objects:
        if _o.type == "MESH" and (str(_o.get("sc_role") or "").lower() == "glass" or _o.name.endswith("_Glass")):
            _o.visible_shadow = False
    sc.render.resolution_x = 800
    sc.render.resolution_y = 450
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    sc.view_settings.exposure = 0.25

    _setup_interior_lights()
    if scale_mult != 1.0:
        for lo in bpy.data.objects:
            if lo.type == "LIGHT" and lo.data.type == "AREA":
                lo.location = Vector((lo.location.x * scale_mult, lo.location.y * scale_mult, lo.location.z * scale_mult))
                lo.data.size *= scale_mult
                if lo.data.shape == "RECTANGLE":
                    lo.data.size_y *= scale_mult
                lo.data.energy *= (scale_mult * scale_mult)

    cam_data = bpy.data.cameras.new("WalkthroughCam")
    cam_obj = bpy.data.objects.new("WalkthroughCam", cam_data)
    sc.collection.objects.link(cam_obj)
    sc.camera = cam_obj

    shots = [
        ("1. NW ENTRANCE & CUSTOM JETCAR", (-3.85, 6.25, 1.80), (-0.15, 3.65, 0.88), 22.0),
        ("2. SNEAKER WALL CAGES & ZAP BENCHES", (1.20, 2.35, 1.72), (1.30, 8.20, 1.48), 20.0),
        ("3. EAST SUNBURST MURAL & SPIRAL STAIR", (1.20, 2.30, 2.15), (9.40, -3.50, 2.15), 21.0),
        ("4. FLUTED-OAK CASHWRAP & TEE GONDOLA", (2.40, 0.40, 1.85), (7.80, 5.10, 1.50), 22.0),
        ("5. RECORDING STUDIO ART DECO PORTAL", (0.90, -1.50, 1.65), (0.90, -6.80, 1.40), 22.0),
        ("6. STUDIO CONTROL ROOM & VOCAL BOOTH", (3.55, -6.10, 1.65), (0.20, -8.35, 1.10), 20.0),
        ("7. MEZZANINE EXECUTIVE OFFICE (ACS_01)", (2.85, -6.65, 4.35), (7.50, -9.25, 3.65), 20.0),
        ("8. MEZZANINE VIP LOUNGE & GALLERY ART", (-5.40, -6.25, 4.35), (-0.30, -8.55, 3.70), 20.0),
        ("9. SNEAKER STOCKROOM & REAR EXIT", (-4.60, -6.10, 1.65), (-4.65, -10.80, 1.15), 20.0),
    ]

    tiles: list[tuple[str, str]] = []
    tmp_dir = os.path.join(RENDERS_DIR, "_walkthrough_tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    for idx, (label, eye, target, lens_mm) in enumerate(shots, start=1):
        eye_s = (eye[0] * scale_mult, eye[1] * scale_mult, eye[2] * scale_mult)
        tgt_s = (target[0] * scale_mult, target[1] * scale_mult, target[2] * scale_mult)
        _aim_camera(cam_obj, eye_s, tgt_s, lens_mm=lens_mm)
        p = os.path.join(tmp_dir, f"shot_{idx:02d}.png")
        sc.render.filepath = p
        bpy.ops.render.render(write_still=True)
        tiles.append((label, p))
        core.log(f"[Walkthrough] Rendered {idx}/9: {label}")

    # Also render a sunlit NW street-view Exterior Hero shot (matching Google Street View Collins Ave & 7th St)
    hero_name = "baked_exterior_hero.png" if (baked_blend and os.path.isfile(baked_blend)) else "exterior_hero.png"
    sc.render.resolution_x = 1280
    sc.render.resolution_y = 760
    sc.cycles.samples = 64
    sc.view_settings.exposure = 0.05
    sun_o = bpy.data.objects.get("Miami_Sun")
    if sun_o is not None and sun_o.type == "LIGHT":
        sun_o.rotation_euler = (math.radians(42.0), math.radians(18.0), math.radians(-130.0))
        sun_o.data.energy = 4.2
    eye_h = (-19.2 * scale_mult, 16.2 * scale_mult, 3.1 * scale_mult)
    tgt_h = (-0.8 * scale_mult, 1.2 * scale_mult, 4.3 * scale_mult)
    _aim_camera(cam_obj, eye_h, tgt_h, lens_mm=28.0)
    hero_path = os.path.join(RENDERS_DIR, hero_name)
    sc.render.filepath = hero_path
    bpy.ops.render.render(write_still=True)
    core.log(f"[Walkthrough] Rendered exterior hero -> {hero_path}")

    # Compose 3x3 labeled contact sheet using PIL (if installed in Blender's Python) or skip cleanly
    try:
        from PIL import Image, ImageDraw, ImageFont
        tw, th = 800, 450
        sheet = Image.new("RGB", (tw * 3, th * 3), (14, 15, 18))
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype("arialbd.ttf", 18)
        except Exception:
            font = ImageFont.load_default()
        for idx, (label, p) in enumerate(tiles):
            col_i = idx % 3
            row_i = idx // 3
            x0, y0 = col_i * tw, row_i * th
            with Image.open(p) as im:
                sheet.paste(im.convert("RGB").resize((tw, th)), (x0, y0))
            draw.rectangle([x0, y0, x0 + tw, y0 + 30], fill=(12, 14, 18))
            draw.text((x0 + 10, y0 + 6), label, fill=(245, 224, 165), font=font)
        out_path = os.path.join(RENDERS_DIR, out_name)
        sheet.save(out_path)
        core.log(f"[Walkthrough] Saved 9-panel contact sheet -> {out_path}")
    except ImportError:
        import json as _json
        meta_p = os.path.join(tmp_dir, "tiles_meta.json")
        with open(meta_p, "w", encoding="utf-8") as fh:
            _json.dump({"out_name": out_name, "tiles": tiles}, fh, indent=2)
        core.log(f"[Walkthrough] Saved 9 rendered tiles + manifest -> {meta_p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
