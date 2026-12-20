"""Velum Forge v2.5 Stage 5-6 — U.S. Army ASU Enlisted Service Cap (Roblox UGC Hat) 1K PBR Bake & Export.

User-locked settings (honored from `asset_spec.json`, env, and CLI — all 4 opt-in toggles default OFF):
  - `include_botanics  = False`
  - `include_roads     = False`
  - `generate_variants = False` -> 1 primary Enlisted ASU finish ONLY (no `variants_lineup.png`)
  - `generate_lods     = False` -> clean `LOD0` ONLY (no `LOD1`-`LOD3`, no `lod_comparison_sheet.png`)

Pipeline:
  1. Rebuild the single unified watertight Roblox UGC Hat (`ArmyASUEnlistedCap_Handle`, 1,940 tris,
     1 material slot, 1 UVMap, `HatAttachment` at `(0, 0, 0)`, 1:1 m physical scale) via
     `build_army_asu_enlisted_cap.build_all()`.
  2. Run a power-safe Cycles GPU-only (`OPTIX`) `1024x1024` cavity Ambient Occlusion bake
     (float32 `"Non-Color"` target, 3.2 cm AO distance) onto `UVMap` to capture authentic contact
     shadows under the rear saucer overhang, behind the chin strap & keepers, around the visor brow,
     and inside the hollow quilted satin interior cavity.
  3. Composite linear Base Color x linear cavity AO -> `bake.lin_arr_to_srgb` -> `bake.save_png_8bit`
     (`Color`, `Normal`, `Roughness`, `Metalness`, `AO`, and channel-packed `ORM` = R:AO, G:Rough,
     B:Metal) with atomic fsync writes (`0` zero-byte files, preserving non-zero `MetalnessMap` &
     `RoughnessMap` for Roblox `SurfaceAppearance`).
  4. Rewire the single `Baked_ArmyASUEnlistedCap_UGC` material cleanly to the baked `1024x1024` maps
     (`0` Emission Color links) and export the complete Roblox UGC Hat bundle via
     `vflib.export.export_roblox_ugc` (`ArmyASUEnlistedCap.fbx` at exact `3.5714 studs/m`,
     `ArmyASUEnlistedCap.glb` at `1:1 m`, `textures/` 1K maps, `ugc_manifest.json`,
     `ArmyASUEnlistedCap.studio_setup.luau`).
  5. Save framed `army_asu_enlisted_cap.blend` & `army_asu_enlisted_cap.glb`, render high-contrast
     pure-white studio showcase stills (`variant_enlisted_asu.png`, 1:1 `baked_photo_comparison.png`,
     `baked_closeup.png`, `baked_visor_closeup.png`, `baked_underside_closeup.png`), and sync master
     `.blend`, `.glb`, and `blender-render-check.png` to `core.DESIGN_OUTPUT_DIR`.

Run:
    vforge bake "examples/army_asu_enlisted_cap/bake_lod_variants.py"
"""
from __future__ import annotations

import importlib
import json
import math
import os
import shutil
import sys

import bpy
import numpy as np
from mathutils import Quaternion, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, REPO_ROOT, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_army_asu_enlisted_cap as builder  # noqa: E402
import cap_textures  # noqa: E402
from vflib import bake, core, export, ref_audit  # noqa: E402

importlib.reload(builder)

ASSET = "ArmyASUEnlistedCap"
SLUG = "army_asu_enlisted_cap"
UGC_TYPE = "hat"
BAKE_RES = 1024
AO_DISTANCE_M = 0.050

TEX_SRC_DIR = os.path.join(THIS_DIR, "textures_src")
TEX_DIR = os.path.join(THIS_DIR, "textures")
EXPORT_DIR = os.path.join(THIS_DIR, "export")
RENDERS_DIR = os.path.join(THIS_DIR, "renders")
REF_JPG = os.path.join(THIS_DIR, "references", "ref_hero_3q.jpg")
SPEC_JSON = os.path.join(THIS_DIR, "asset_spec.json")
MASTER_BLEND = os.path.join(THIS_DIR, f"{SLUG}.blend")
MASTER_GLB = os.path.join(THIS_DIR, f"{SLUG}.glb")
REPORT_JSON = os.path.join(THIS_DIR, "bake_report.json")

# Mirror-gold & quilted interior UV boxes read directly from single-source-of-truth `cap_textures.UGC_UV_BOXES`
UGC_AO_WEIGHT_BOXES = {
    "medallion": (cap_textures.UGC_UV_BOXES["medallion"], 0.08),
    "medallion_back": (cap_textures.UGC_UV_BOXES["medallion_back"], 0.08),
    "button_l": (cap_textures.UGC_UV_BOXES["button_l"], 0.08),
    "button_r": (cap_textures.UGC_UV_BOXES["button_r"], 0.08),
    "liner_dome": (cap_textures.UGC_UV_BOXES["liner_dome"], 0.14),
}


def _read_spec_hero_pose() -> dict[str, float]:
    pose = {
        "lens_mm": 50.0,
        "azimuth_deg": 27.0,
        "elevation_deg": 21.0,
        "roll_deg": -3.0,
        "distance_scale": 1.18,
    }
    if os.path.isfile(SPEC_JSON):
        try:
            spec = json.loads(open(SPEC_JSON, "r", encoding="utf-8").read())
            refs_list = spec.get("references") or []
            if refs_list and isinstance(refs_list[0].get("camera"), dict):
                cam = refs_list[0]["camera"]
                for k in pose:
                    if k in cam:
                        pose[k] = float(cam[k])
        except Exception:
            pass
    return pose


def _load_png_float_bottom_up(path: str) -> np.ndarray:
    """Load an 8-bit PNG into raw `[H, W, 4]` float32 `[0, 1]` bottom-to-top without color-space mangling."""
    img = bpy.data.images.load(os.path.abspath(path), check_existing=False)
    try:
        img.colorspace_settings.name = "Non-Color"
        w, h = int(img.size[0]), int(img.size[1])
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        return buf.reshape((h, w, 4)).copy()
    finally:
        try:
            bpy.data.images.remove(img)
        except Exception:
            pass


def _srgb_to_lin(arr: np.ndarray) -> np.ndarray:
    a = np.clip(arr, 0.0, 1.0)
    return np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)


def _bake_gpu_ao_map(handle: bpy.types.Object, res: int = BAKE_RES) -> np.ndarray:
    """Power-safe Cycles OPTIX GPU cavity AO bake -> `(res, res, 4)` float32 bottom-to-top array."""
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    sc.cycles.samples = 64
    sc.cycles.use_adaptive_sampling = False
    sc.cycles.use_denoising = True
    sc.cycles.ao_bounces = 2
    sc.cycles.ao_bounces_render = 2

    if sc.world is None:
        sc.world = bpy.data.worlds.new("BakeWorld")
    if hasattr(sc.world, "light_settings"):
        sc.world.light_settings.distance = AO_DISTANCE_M

    # Hide reference helpers/dummies during AO bake so only the cap casts contact shadows on itself
    hidden_state = []
    for o in bpy.data.objects:
        if o is not handle:
            hidden_state.append((o, o.hide_render, o.hide_viewport))
            o.hide_render = True

    ao_img = bpy.data.images.new("__BakeAO_UGC", width=res, height=res, alpha=False, float_buffer=True)
    ao_img.colorspace_settings.name = "Non-Color"
    ao_img.generated_color = (1.0, 1.0, 1.0, 1.0)

    mat = handle.data.materials[0]
    nt = mat.node_tree
    tex_node = nt.nodes.new("ShaderNodeTexImage")
    tex_node.name = "__AO_Bake_Target"
    tex_node.image = ao_img
    for n in nt.nodes:
        n.select = False
    tex_node.select = True
    nt.nodes.active = tex_node

    uv_lay = handle.data.uv_layers.get(builder.UV_NAME) or handle.data.uv_layers[0]
    handle.data.uv_layers.active = uv_lay
    uv_lay.active_render = True

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    handle.hide_viewport = False
    handle.hide_render = False
    handle.select_set(True)
    bpy.context.view_layer.objects.active = handle

    try:
        sc.render.bake.margin = 10
        sc.render.bake.margin_type = "EXTEND"
        sc.render.bake.use_clear = True
        bpy.ops.object.bake(type="AO", margin=10, use_clear=True)

        buf = np.empty(res * res * 4, dtype=np.float32)
        ao_img.pixels.foreach_get(buf)
        arr = np.clip(buf.reshape((res, res, 4)).copy(), 0.0, 1.0)
        arr[..., 3] = 1.0
    finally:
        nt.nodes.remove(tex_node)
        bpy.data.images.remove(ao_img)
        for o, hr, hv in hidden_state:
            try:
                o.hide_render = hr
                o.hide_viewport = hv
            except ReferenceError:
                pass

    return arr


def _build_baked_1k_texture_set(handle: bpy.types.Object) -> dict[str, str]:
    """Bake GPU cavity AO, composite with 2x-SSAA 1K PBR source atlas, write atomic 6-map set."""
    src_paths = {
        k: os.path.join(TEX_SRC_DIR, f"ugc_atlas_{k}.png")
        for k in ("Color", "Normal", "Roughness", "Metalness")
    }
    for k, p in src_paths.items():
        if not os.path.isfile(p):
            raise FileNotFoundError(f"Missing 1K source atlas map ({k}): {p}")

    ao_rgba = _bake_gpu_ao_map(handle, res=BAKE_RES)
    ao_f = ao_rgba[..., 0]

    # Reset textures/ cleanly (remove stale legacy 2K prop textures)
    if os.path.isdir(TEX_DIR):
        shutil.rmtree(TEX_DIR)
    os.makedirs(TEX_DIR, exist_ok=True)

    c_srgb = _load_png_float_bottom_up(src_paths["Color"])
    n_rgba = _load_png_float_bottom_up(src_paths["Normal"])
    r_rgba = _load_png_float_bottom_up(src_paths["Roughness"])
    m_rgba = _load_png_float_bottom_up(src_paths["Metalness"])

    # Bottom-to-top UV mask matching Blender image pixel row order (row 0 = v=0, row H-1 = v=1)
    ao_strength = np.full((BAKE_RES, BAKE_RES), 0.24, dtype=np.float32)
    for _name, ((u0, v0, u1, v1), wt) in UGC_AO_WEIGHT_BOXES.items():
        x0 = max(0, int(round(u0 * BAKE_RES)))
        x1 = min(BAKE_RES, int(round(u1 * BAKE_RES)))
        y0 = max(0, int(round(v0 * BAKE_RES)))
        y1 = min(BAKE_RES, int(round(v1 * BAKE_RES)))
        ao_strength[y0:y1, x0:x1] = wt

    c_lin = c_srgb.copy()
    c_lin[..., :3] = _srgb_to_lin(c_srgb[..., :3])
    ao_mul = (1.0 - ao_strength) + ao_strength * ao_f
    c_lin[..., :3] *= ao_mul[..., None]
    c_lin[..., 3] = 1.0

    c_out_srgb = bake.lin_arr_to_srgb(c_lin)
    c_out_srgb[..., 3] = 1.0

    ao_gray = np.empty((BAKE_RES, BAKE_RES, 4), dtype=np.float32)
    ao_gray[..., 0] = ao_f
    ao_gray[..., 1] = ao_f
    ao_gray[..., 2] = ao_f
    ao_gray[..., 3] = 1.0

    orm = np.empty((BAKE_RES, BAKE_RES, 4), dtype=np.float32)
    orm[..., 0] = ao_f
    orm[..., 1] = r_rgba[..., 0]
    orm[..., 2] = m_rgba[..., 0]
    orm[..., 3] = 1.0

    prefix = f"T_{ASSET}_ugc"
    paths = {
        "Color": os.path.join(TEX_DIR, f"{prefix}_Color.png"),
        "Normal": os.path.join(TEX_DIR, f"{prefix}_Normal.png"),
        "Roughness": os.path.join(TEX_DIR, f"{prefix}_Roughness.png"),
        "Metalness": os.path.join(TEX_DIR, f"{prefix}_Metalness.png"),
        "AO": os.path.join(TEX_DIR, f"{prefix}_AO.png"),
        "ORM": os.path.join(TEX_DIR, f"{prefix}_ORM.png"),
    }

    for key, arr, cs in (
        ("Color", c_out_srgb, "sRGB"),
        ("Normal", n_rgba, "Non-Color"),
        ("Roughness", r_rgba, "Non-Color"),
        ("Metalness", m_rgba, "Non-Color"),
        ("AO", ao_gray, "Non-Color"),
        ("ORM", orm, "Non-Color"),
    ):
        saved = bake.save_png_8bit(arr, paths[key], cs)
        if saved is not None:
            try:
                bpy.data.images.remove(saved)
            except Exception:
                pass
        if not os.path.isfile(paths[key]) or os.path.getsize(paths[key]) <= 0:
            raise RuntimeError(f"Zero-byte or missing texture output: {paths[key]}")

    core.log(
        f"Baked 1024x1024 UGC PBR set -> {TEX_DIR} | "
        f"AO mean={float(ao_f.mean()):.3f} min={float(ao_f.min()):.3f}"
    )
    return paths


def _rewire_baked_material(handle: bpy.types.Object, baked_paths: dict[str, str]) -> bpy.types.Material:
    """Replace the single material on `handle` cleanly with the baked 1024x1024 maps (0 Emission links!)."""
    mat = bpy.data.materials.new(name=f"Baked_{ASSET}_UGC")
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (520, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (220, 0)
    bsdf.inputs["IOR"].default_value = 1.50
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.50
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = builder.UV_NAME
    uv.location = (-660, 0)

    def _add_img(key: str, cs: str, y_pos: int):
        img = bpy.data.images.load(baked_paths[key], check_existing=False)
        img.colorspace_settings.name = cs
        try:
            img.pack()
        except Exception:
            pass
        node = nt.nodes.new("ShaderNodeTexImage")
        node.location = (-360, y_pos)
        node.image = img
        node.extension = "EXTEND"
        nt.links.new(uv.outputs["UV"], node.inputs["Vector"])
        return node

    t_c = _add_img("Color", "sRGB", 340)
    t_m = _add_img("Metalness", "Non-Color", 80)
    t_r = _add_img("Roughness", "Non-Color", -180)
    t_n = _add_img("Normal", "Non-Color", -440)

    nt.links.new(t_c.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(t_m.outputs["Color"], bsdf.inputs["Metallic"])
    nt.links.new(t_r.outputs["Color"], bsdf.inputs["Roughness"])

    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.location = (-40, -440)
    nmap.inputs["Strength"].default_value = 1.0
    nt.links.new(t_n.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])

    handle.data.materials.clear()
    handle.data.materials.append(mat)
    for m in list(bpy.data.materials):
        if m is not mat and m.users == 0:
            try:
                bpy.data.materials.remove(m)
            except Exception:
                pass
    return mat


def _composite_rgba_over_white(png_path: str) -> str:
    """Alpha-composite a transparent Cycles RGBA render (with soft shadow catcher) over pure `#FFFFFF`."""
    rgba = ref_audit._load_image_rgba(png_path).astype(np.float32) / 255.0
    a = rgba[..., 3:4]
    rgb = np.clip(rgba[..., :3] * a + 1.0 * (1.0 - a), 0.0, 1.0)
    out_u8 = np.empty_like(rgba, dtype=np.uint8)
    out_u8[..., :3] = np.clip(rgb * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out_u8[..., 3] = 255
    return ref_audit._save_png_rgba(out_u8, png_path)


def _setup_pure_white_studio(handle: bpy.types.Object) -> bpy.types.Collection:
    """High-contrast pure-white negative-fill studio matching `ref_hero_3q.jpg` reflections & shadows."""
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    sc.cycles.samples = 96
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.012
    sc.cycles.use_denoising = True
    sc.render.resolution_x = 1024
    sc.render.resolution_y = 1024
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.render.film_transparent = True
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - High Contrast"
    except Exception:
        sc.view_settings.look = "None"
    sc.view_settings.exposure = -0.40

    # Negative-fill dark studio environment so navy wool stays deep midnight-navy and mirror-gold/patent get crisp contrast
    world = bpy.data.worlds.new("UGC_PureWhite_World")
    sc.world = world
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg_env = nt.nodes.new("ShaderNodeBackground")
    bg_env.inputs["Color"].default_value = (0.14, 0.15, 0.17, 1.0)
    bg_env.inputs["Strength"].default_value = 0.35
    nt.links.new(bg_env.outputs["Background"], out.inputs["Surface"])

    rig_col = core.fresh_collection("VF_StudioRig_tmp")
    lo, hi = core.world_bbox([handle])
    ctr = (lo + hi) * 0.5

    bpy.ops.mesh.primitive_plane_add(size=2.4, location=(ctr.x, ctr.y, lo.z - 0.001))
    floor = bpy.context.active_object
    floor.name = "StudioShadowCatcher"
    floor.is_shadow_catcher = True
    for c in list(floor.users_collection):
        c.objects.unlink(floor)
    rig_col.objects.link(floor)

    def _area(name: str, loc: tuple, tgt: Vector, energy: float, size: float, color=(1.0, 1.0, 1.0), size_y=None):
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = energy
        ld.color = color
        ld.shape = "RECTANGLE" if size_y is not None else "SQUARE"
        ld.size = size
        if size_y is not None:
            ld.size_y = size_y
        lo_ob = bpy.data.objects.new(name, ld)
        lo_ob.location = Vector(loc)
        lo_ob.rotation_euler = (tgt - lo_ob.location).to_track_quat("-Z", "Y").to_euler()
        rig_col.objects.link(lo_ob)
        return lo_ob

    # Key softbox positioned to throw crisp crescent specular on patent visor & warm gleam on 22k gold medallion
    _area("Studio_Key", (ctr.x + 0.58, ctr.y + 0.86, ctr.z + 0.72), ctr, energy=36.0, size=0.48, size_y=0.34, color=(1.0, 0.99, 0.95))
    _area("Studio_Fill", (ctr.x - 0.85, ctr.y + 0.50, ctr.z + 0.32), ctr, energy=11.0, size=0.85, color=(0.94, 0.96, 1.0))
    _area("Studio_TopRim", (ctr.x - 0.15, ctr.y - 0.52, ctr.z + 0.92), ctr, energy=12.0, size=0.68, color=(0.98, 0.99, 1.0))
    _area("Studio_BounceLow", (ctr.x + 0.25, ctr.y + 0.52, ctr.z - 0.42), ctr, energy=4.5, size=0.55, color=(1.0, 0.98, 0.94))
    return rig_col


def _make_camera(rig_col: bpy.types.Collection, name: str, loc: Vector, tgt: Vector, lens_mm: float = 50.0, roll_deg: float = 0.0) -> bpy.types.Object:
    cd = bpy.data.cameras.new(name)
    cd.type = "PERSP"
    cd.lens = float(lens_mm)
    cd.clip_start = 0.005
    cd.clip_end = 50.0
    cam = bpy.data.objects.new(name, cd)
    cam.location = loc
    rot_q = (tgt - loc).to_track_quat("-Z", "Y")
    if abs(roll_deg) > 1e-4:
        rot_q = rot_q @ Quaternion((0.0, 0.0, 1.0), math.radians(roll_deg))
    cam.rotation_euler = rot_q.to_euler()
    rig_col.objects.link(cam)
    return cam


def _compose_photo_comparison(ref_path: str, model_path: str, out_path: str) -> str:
    """Pure-NumPy 1:1 tight-bbox aligned side-by-side comparison (`ref_hero_3q.jpg` vs baked 1K UGC model)."""
    ref_rgba = ref_audit._load_image_rgba(ref_path)
    mod_rgba = ref_audit._load_image_rgba(model_path)

    def _tight_fit_square(rgba: np.ndarray, out_sz: int = 720, pad_frac: float = 0.08) -> np.ndarray:
        mask = np.any(rgba[..., :3] < 242, axis=-1)
        ys, xs = np.where(mask)
        if xs.size == 0:
            return ref_audit._resize_rgba(rgba, out_sz, out_sz)
        x0, x1 = int(xs.min()), int(xs.max()) + 1
        y0, y1 = int(ys.min()), int(ys.max()) + 1
        crop = rgba[y0:y1, x0:x1]
        bh, bw = crop.shape[:2]
        side = max(1, int(round(max(bw, bh) * (1.0 + 2.0 * pad_frac))))
        sq = np.full((side, side, 4), 255, dtype=np.uint8)
        ox = (side - bw) // 2
        oy = (side - bh) // 2
        sq[oy : oy + bh, ox : ox + bw] = crop
        return ref_audit._resize_rgba(sq, out_sz, out_sz)

    left = _tight_fit_square(ref_rgba, 720)
    right = _tight_fit_square(mod_rgba, 720)
    gap = 12
    pad = 12
    w_tot = pad * 2 + 720 * 2 + gap
    h_tot = pad * 2 + 720
    canvas = np.full((h_tot, w_tot, 4), (24, 27, 34, 255), dtype=np.uint8)
    canvas[pad : pad + 720, pad : pad + 720] = left
    canvas[pad : pad + 720, pad + 720 + gap : pad + 1440 + gap] = right
    return ref_audit._save_png_rgba(canvas, out_path)


def _render_showcase_stills(handle: bpy.types.Object) -> dict[str, str]:
    os.makedirs(RENDERS_DIR, exist_ok=True)
    sc = bpy.context.scene
    pose = _read_spec_hero_pose()
    lo, hi = core.world_bbox([handle])
    ctr = (lo + hi) * 0.5
    rad = max((hi - lo).length * 0.5, 0.05)

    hidden = []
    for o in bpy.data.objects:
        if o is not handle:
            hidden.append((o, o.hide_render))
            o.hide_render = True

    rig_col = _setup_pure_white_studio(handle)
    rendered: dict[str, str] = {}
    try:
        # 1. Hero 3/4 matched perspective camera (exact solved pose from asset_spec.json)
        lens_mm = pose["lens_mm"]
        az = math.radians(pose["azimuth_deg"])
        el = math.radians(pose["elevation_deg"])
        rl = pose["roll_deg"]
        dist_s = pose["distance_scale"]
        fov = 2.0 * math.atan(36.0 / (2.0 * max(lens_mm, 8.0)))
        dist = rad / max(math.sin(fov * 0.5), 0.12) * dist_s
        hero_dir = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
        cam_hero = _make_camera(rig_col, "Cam_Hero", ctr + hero_dir * dist, ctr, lens_mm=lens_mm, roll_deg=rl)

        sc.camera = cam_hero
        hero_out = os.path.join(RENDERS_DIR, "variant_enlisted_asu.png")
        bake.render_still_safe(sc, hero_out)
        _composite_rgba_over_white(hero_out)
        rendered["hero"] = hero_out

        if os.path.isfile(REF_JPG):
            comp_out = os.path.join(RENDERS_DIR, "baked_photo_comparison.png")
            rendered["photo_comparison"] = _compose_photo_comparison(REF_JPG, hero_out, comp_out)

        # 2. Hero Detail Macro (38.1mm texture-only Coat of Arms, gold braid, mohair, keeper & chin strap)
        med_tgt = Vector((0.0, hi.y * 0.58, ctr.z + 0.015))
        cam_macro = _make_camera(
            rig_col,
            "Cam_MedallionMacro",
            med_tgt + Vector((0.115, 0.235, 0.045)),
            med_tgt,
            lens_mm=85.0,
        )
        sc.camera = cam_macro
        macro_out = os.path.join(RENDERS_DIR, "baked_closeup.png")
        bake.render_still_safe(sc, macro_out)
        _composite_rgba_over_white(macro_out)
        rendered["closeup"] = macro_out

        # 3. Visor Dotted Stitch & Patent Welt Macro
        vis_tgt = Vector((0.025, hi.y * 0.72, lo.z + 0.028))
        cam_vis = _make_camera(
            rig_col,
            "Cam_VisorMacro",
            vis_tgt + Vector((0.14, 0.21, 0.105)),
            vis_tgt,
            lens_mm=75.0,
        )
        sc.camera = cam_vis
        vis_out = os.path.join(RENDERS_DIR, "baked_visor_closeup.png")
        bake.render_still_safe(sc, vis_out)
        _composite_rgba_over_white(vis_out)
        rendered["visor_closeup"] = vis_out

        # 4. Hollow Wearable Underside / Quilted Satin U.S. Army Crest Macro
        floor = bpy.data.objects.get("StudioShadowCatcher")
        if floor:
            floor.hide_render = True
        ld_u = bpy.data.lights.new("Studio_UndersideFill", type="AREA")
        ld_u.energy = 14.0
        ld_u.size = 0.55
        lu_ob = bpy.data.objects.new("Studio_UndersideFill", ld_u)
        lu_ob.location = ctr + Vector((0.08, 0.14, -0.45))
        lu_ob.rotation_euler = (ctr - lu_ob.location).to_track_quat("-Z", "Y").to_euler()
        rig_col.objects.link(lu_ob)

        cam_bot = _make_camera(
            rig_col,
            "Cam_UndersideMacro",
            ctr + Vector((0.02, -0.04, -0.50)),
            ctr + Vector((0.0, -0.01, 0.02)),
            lens_mm=55.0,
        )
        sc.camera = cam_bot
        bot_out = os.path.join(RENDERS_DIR, "baked_underside_closeup.png")
        bake.render_still_safe(sc, bot_out)
        _composite_rgba_over_white(bot_out)
        rendered["underside_closeup"] = bot_out
    finally:
        core.clear_collection(rig_col)
        bpy.data.collections.remove(rig_col)
        for o, hr in hidden:
            try:
                o.hide_render = hr
            except ReferenceError:
                pass
        w = bpy.data.worlds.get("UGC_PureWhite_World")
        if w is not None:
            sc.world = None
            try:
                bpy.data.worlds.remove(w)
            except Exception:
                pass

    check_out = os.path.join(RENDERS_DIR, "blender-render-check.png")
    shutil.copy2(rendered["hero"], check_out)
    rendered["render_check"] = check_out
    return rendered


def main() -> int:
    _col, meshes = builder.build_all(clear_scene=True)
    handle = meshes[0]
    att_ob = bpy.data.objects.get("HatAttachment")

    # 1. Bake real 1024x1024 Cycles GPU AO & compose final 6-map PBR set
    baked_paths = _build_baked_1k_texture_set(handle)
    _rewire_baked_material(handle, baked_paths)

    # 2. Clean export/ and export v2.5 Roblox UGC Hat bundle (`3.5714 studs/m` FBX + `1:1 m` GLB + manifest + Luau)
    if os.path.isdir(EXPORT_DIR):
        shutil.rmtree(EXPORT_DIR)
    os.makedirs(EXPORT_DIR, exist_ok=True)

    ugc_res = export.export_roblox_ugc(
        ASSET,
        EXPORT_DIR,
        handle,
        ugc_type=UGC_TYPE,
        attachment_name="HatAttachment",
        attachment_ob=att_ob,
        textures=baked_paths,
        scale_mode=builder.SCALE_MODE,
        export_glb=True,
        attributes={
            "Archetype": "Accessory",
            "Uniform": "U.S. Army ASU Enlisted Service Cap",
            "VelumForgeVersion": "2.8",
        },
        tags=("VelumForge", "RobloxUGC", "Hat", "USArmy", "ASU"),
    )

    # 3. Copy clean 1:1 m GLB to asset root & save framed master .blend (1:1 m, NO ARCH_SCALE 4x!)
    shutil.copy2(ugc_res["glb"], MASTER_GLB)
    core.save_blend_framed(MASTER_BLEND, objs=[handle])

    # 4. Render high-contrast pure-white studio showcase stills
    rendered = _render_showcase_stills(handle)

    # 5. Sync deliverables to Desktop Design Model Output
    os.makedirs(core.DESIGN_OUTPUT_DIR, exist_ok=True)
    synced = {}
    for src, dst_name in (
        (MASTER_BLEND, f"{SLUG}.blend"),
        (MASTER_GLB, f"{SLUG}.glb"),
        (rendered["render_check"], "blender-render-check.png"),
    ):
        dst = os.path.join(core.DESIGN_OUTPUT_DIR, dst_name)
        shutil.copy2(src, dst)
        synced[dst_name] = dst

    # 6. Write bake_report.json
    report = {
        "schema": "velum-forge/bake-report/v2.5",
        "asset": ASSET,
        "slug": SLUG,
        "kind": "ugc",
        "ugc_type": UGC_TYPE,
        "bake_res": BAKE_RES,
        "generate_variants": False,
        "generate_lods": False,
        "textures": baked_paths,
        "export": {
            "fbx": ugc_res["fbx"],
            "glb": ugc_res["glb"],
            "manifest": ugc_res["manifest"],
            "setup_luau": ugc_res["setup"],
        },
        "ugc_metrics": ugc_res["audit"]["metrics"],
        "renders": rendered,
        "master_blend": MASTER_BLEND,
        "master_glb": MASTER_GLB,
        "desktop_synced": synced,
    }
    with open(REPORT_JSON, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    core.log(f"Stage 5-6 UGC Bake & Export COMPLETE -> {REPORT_JSON}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
