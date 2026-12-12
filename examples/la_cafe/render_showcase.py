"""Photorealistic Cycles GPU Showcase Renderer for La Cafe (Street View Heroes, Interior Bar & Art Gallery, Macro Close-Ups).

Uses Nishita sunlit Miami sky (with Blender 5.3 `aerosol_density` guard), warm interior practical + bounce fill lights
(`visible_glossy = False` so ZERO white helper light discs reflect in glass or chrome!), and `vflib.bake.render_still_safe`.
"""
from __future__ import annotations

import math
import os
import sys

import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import bake, core  # noqa: E402
import scene_config as cfg  # noqa: E402


def setup_miami_lighting(sc: bpy.types.Scene, mode: str = "midday") -> bpy.types.Collection:
    """Create Nishita sunlit Miami sky + warm interior bar/gallery practical lights (visible_glossy=False on fill lights!)."""
    lcol = core.fresh_collection("SC_Studio")

    # Nishita Physical Sky World
    w = bpy.data.worlds.get("LaCafe_MiamiSky") or bpy.data.worlds.new("LaCafe_MiamiSky")
    try:
        w.use_nodes = True
    except (AttributeError, TypeError):
        pass
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    sky = nt.nodes.new("ShaderNodeTexSky")
    for sky_enum in ("MULTIPLE_SCATTERING", "NISHITA", "SINGLE_SCATTERING"):
        try:
            sky.sky_type = sky_enum
            break
        except TypeError:
            continue
    if hasattr(sky, "sun_disc"):
        sky.sun_disc = True
    if hasattr(sky, "sun_size"):
        sky.sun_size = math.radians(0.85)
    if hasattr(sky, "sun_intensity"):
        sky.sun_intensity = 1.0
    if mode == "twilight":
        sky.sun_elevation = math.radians(7.0)
        sky.sun_rotation = math.radians(225.0)
        bg.inputs["Strength"].default_value = 0.28
    else:
        # Bright South Beach morning/midday sun from SE shining directly onto Ocean Dr & 8th St facades!
        sky.sun_elevation = math.radians(44.0)
        sky.sun_rotation = math.radians(145.0)
        bg.inputs["Strength"].default_value = 0.72
    # Blender 5.3 guard (`aerosol_density` vs `dust_density`)!
    if hasattr(sky, "aerosol_density"):
        sky.aerosol_density = 0.35
    elif hasattr(sky, "dust_density"):
        sky.dust_density = 0.35
    if hasattr(sky, "air_density"):
        sky.air_density = 1.15
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    sc.world = w

    # Interior warm practical & invisible bounce lights (`visible_glossy = False` -> zero glass disc reflections!)
    def _add_area(name, loc, target, energy, size_x, size_y, color=(1.0, 0.88, 0.72)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.shape = "RECTANGLE"
        ld.size = size_x
        ld.size_y = size_y
        ld.energy = energy
        ld.color = color
        ob = bpy.data.objects.new(name, ld)
        ob.location = Vector(loc)
        ob.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        ob.visible_glossy = False  # Critical Velum Forge guardrail: zero white reflection discs in glass!
        lcol.objects.link(ob)
        return ob

    def _add_point(name, loc, energy, radius=0.14, color=(1.0, 0.84, 0.62)):
        ld = bpy.data.lights.new(name, "POINT")
        ld.energy = energy
        ld.shadow_soft_size = radius
        ld.color = color
        ob = bpy.data.objects.new(name, ld)
        ob.location = Vector(loc)
        ob.visible_glossy = False
        lcol.objects.link(ob)
        return ob

    boost = 1.6 if mode == "twilight" else 1.0
    # Soft warm interior dining & bar wash
    _add_area("VF_IntBarWash", (-2.4, -3.5, 3.25), (-2.4, -4.6, 1.4), 520 * boost, 4.2, 1.2)
    _add_area("VF_IntDiningFill", (2.6, -1.8, 3.25), (3.4, -4.4, 1.5), 420 * boost, 3.6, 2.2)
    _add_area("VF_IntArtGalleryFill", (-4.4, -0.2, 3.15), (-6.4, -0.2, 1.9), 260 * boost, 1.2, 3.8)
    _add_area("VF_IntFrontBounce", (0.2, 1.4, 3.10), (0.0, -2.5, 1.5), 320 * boost, 4.0, 1.4, color=(1.0, 0.94, 0.86))
    # Warm pendant pools over bar & dining tables
    for i, ploc in enumerate([(-4.1, -3.3, 2.42), (-2.25, -3.3, 2.42), (-0.4, -3.3, 2.42), (3.8, -4.1, 2.42), (3.8, 0.25, 2.42)]):
        _add_point(f"VF_PendPool_{i+1}", ploc, 110 * boost)

    return lcol


def render_showcase_shots(out_dir: str, prefix: str = "showcase", samples: int = 48, res=(1280, 820), mode: str = "midday") -> list[str]:
    """Render 6 photorealistic showcase cameras: SE Corner, Ocean Dr Front, 8th St Side, Interior Bar, Art Gallery & Patio Macro."""
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc, use_denoising=True)
    sc.cycles.samples = int(samples)
    sc.render.resolution_x, sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    try:
        sc.view_settings.view_transform = "AgX"
        sc.view_settings.look = "AgX - Punchy"
    except TypeError:
        try:
            sc.view_settings.view_transform = "AgX"
        except TypeError:
            pass
    sc.view_settings.exposure = -0.15 if mode == "midday" else 0.10

    lcol = setup_miami_lighting(sc, mode=mode)
    cam_data = bpy.data.cameras.new("LaCafe_ShowcaseCam")
    cam = bpy.data.objects.new("LaCafe_ShowcaseCam", cam_data)
    lcol.objects.link(cam)
    sc.camera = cam

    shots = [
        # 1. Iconic SE Corner Street View Hero (matching Ref 5!)
        ("01_hero_se_corner", (16.2, 16.8, 2.25), (0.6, 0.6, 4.35), 24.0),
        # 2. Direct Ocean Dr Front Facade & Patio (matching Ref 4!)
        ("02_front_ocean_dr", (0.2, 19.6, 2.15), (0.0, 2.2, 4.55), 24.0),
        # 3. 8th St Side Elevation & Corner Porch (matching Ref 3!)
        ("03_side_8th_st", (20.2, -2.4, 2.15), (5.5, -2.4, 4.50), 24.0),
        # 4. Interior Eye-Level Hero: Furnished Bar, Brass Footrail, Espresso Machine, Barstools & Backbar!
        ("04_interior_bar", (2.65, 1.35, 1.58), (-2.65, -3.95, 1.48), 24.0),
        # 5. Interior Gallery & Dining Lounge: 3D Mitered Framed Wall Art, Picture Lights, Tufted Banquettes & Tables!
        ("05_interior_art_gallery", (-1.10, 1.45, 1.65), (-6.35, -0.45, 1.75), 26.0),
        # 6. Patio Macro Close-Up: Unobstructed Host Podium, Stainless Menu Stand, Quatrefoil Breeze Wall & Potted Palms!
        ("06_patio_macro", (2.65, 8.20, 1.48), (1.05, 5.40, 0.92), 38.0),
        # 7. High-Poly Tableware & Curved Bentwood Chair Macro: 36-seg Marble Rim, 24-seg Cups/Glasses & substeps=3 Frames!
        ("07_macro_bistro_tableware", (4.55, 7.65, 1.32), (3.10, 6.75, 0.80), 50.0),
        # 8. Streetscape Architectural Macro: 28-seg Bullnose Yellow Curb, 3D ADA Truncated-Dome Ramp, Quatrefoil Breeze & Hedge!
        ("08_macro_corner_curb", (11.65, 11.15, 1.85), (7.65, 7.15, 0.55), 32.0),
    ]

    os.makedirs(out_dir, exist_ok=True)
    rendered: list[str] = []
    for tag, loc, tgt, lens in shots:
        cam.data.lens = lens
        cam.data.clip_start = 0.05
        cam.data.clip_end = 300.0
        cam.location = Vector(loc)
        cam.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        out_png = os.path.join(out_dir, f"{prefix}_{tag}.png")
        bake.render_still_safe(sc, out_png)
        rendered.append(out_png)
        print(f"[Showcase] Rendered {out_png}")

    core.clear_collection(lcol)
    bpy.data.collections.remove(lcol)
    return rendered


def main() -> int:
    blend_p = os.path.join(THIS_DIR, "la_cafe.blend")
    if os.path.isfile(blend_p):
        bpy.ops.wm.open_mainfile(filepath=blend_p)
    render_showcase_shots(cfg.RENDERS_DIR, prefix="showcase", samples=48)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
