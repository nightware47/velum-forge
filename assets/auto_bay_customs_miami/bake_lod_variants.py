r"""Velum Forge v1.3 Stage 5 & 6 Pipeline — Cycles GPU (`OPTIX`) Dedicated 2048x2048 PBR Baking,
Opt-In Variants (`--variants` / `generate_variants`) & Opt-In LODs (`--lods` / `generate_lods`),
Animated Armature/Action Preservation (`export_animations=True`), Roblox Bundle & Desktop Sync.

Engineering Guarantees:
  1. Honors `asset_spec.json` + `VELUM_GENERATE_VARIANTS` / `VELUM_GENERATE_LODS` + CLI flags:
     - `generate_variants=False` (default): bakes ONLY 1 primary finish (`miami_classic_cyan`, skips extra palettes & lineup sheet).
     - `generate_lods=False` (default): exports `LOD0` only (skips `LOD1`–`LOD3` decimation & LOD comparison sheet).
  2. Dedicated Zero-Bleed `2048x2048` 6-Map PBR Texture Sets (`Color` sRGB + `Normal`, `Roughness`, `Metalness`, `AO`, `ORM`).
  3. Separate Emissive Neon & Bulb Objects (`sc_role="neon"`, `vf_is_bulb=True`) EXCLUDED from PBR baking!
  4. Transparent Architectural Glass (`AB_Glass_*`) preserved intact on glazing, entry doors & bay doors!
  5. Skinned Armature Weight Preservation: never destroys vertex groups on animated sectional bay door meshes (`BayDoor_*_Frame` / `*_Glass`)!
  6. Preserves ALL Blender 5.x Slotted NLA Animations (`export_animations=True`), `hinges` & `bay_doors` manifest metadata,
     and saves clean master `.blend` / `.glb` (`0 _src` suffixes) + Desktop showcase sync!

Run via `vforge bake`:
    .venv\Scripts\vforge.exe bake examples\auto_bay_customs_miami\bake_lod_variants.py --cooldown 0.6
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_DIR = os.path.join(THIS_DIR, "textures")
VAR_DIR = os.path.join(THIS_DIR, "variants")
LOD_DIR = os.path.join(THIS_DIR, "lods")
RBX_DIR = os.path.join(THIS_DIR, "roblox")
RENDERS_DIR = os.path.join(THIS_DIR, "renders")

if "--compose-sheets" not in sys.argv:
    import bmesh
    import bpy
    import numpy as np
    from mathutils import Vector

    ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
    ENGINE_CAD = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "cad"))
    for _p in (THIS_DIR, ENGINE_BLENDER, ENGINE_CAD):
        if _p not in sys.path:
            sys.path.insert(0, _p)

    import cad_bridge  # noqa: E402
    from vflib import arch, bake, core, doors, export as vf_export, gameready  # noqa: E402
    import build_auto_bay_customs_miami as builder  # noqa: E402
    import render_macro_qa as macro_qa  # noqa: E402
    import scene_constants as sc_const  # noqa: E402

# Deterministic ordered list of dedicated 2048x2048 PBR texture sets
ATLAS_ORDER: list[str] = [
    "hero",
    "hero_trim",
    "hero_openings",
    "signage",
    "street",
    "bay_doors",
    "rooftop_hvac",
    "int_arch",
    "int_openings",
    "lighting",
    "breeze_wall",
    "patio_umbrellas",
    "street_hardware",
    "nature",
    "shop_lift",
    "shop_scissor",
    "tool_chest",
    "forged_wheels",
    "brake_rotors",
    "wrap_rack",
    "shop_props",
    "showroom_counter",
    "vip_banquette",
    "lounge_chair",
    "barstool",
    "patio_table",
    "patio_chair",
    "showroom_pedestals",
    "gallery_art",
]

# Sets using shared linked Mesh datablocks -> bake 1 isolated representative per unique Mesh (ZERO neighbor shadows!)
INSTANCED_SETS: set[str] = {
    "rooftop_hvac",
    "street_hardware",
    "patio_umbrellas",
    "shop_lift",
    "tool_chest",
    "forged_wheels",
    "brake_rotors",
    "vip_banquette",
    "lounge_chair",
    "barstool",
    "patio_table",
    "patio_chair",
}

GLASS_MAT_NAMES: set[str] = {"AB_Glass_Clear", "AB_Glass_Frosted", "AB_Glass_Dark"}

CONTINUOUS_GRAPHIC_MATS: dict[str, tuple[float, float]] = {
    "AB_Sign_Marquee": (2.8, 0.72),
    "AB_Sign_Bay01": (1.6, 0.42),
    "AB_Sign_Bay02": (1.6, 0.42),
    "AB_Sign_Bay03": (1.6, 0.42),
    "AB_Sign_Pylon": (1.15, 2.15),
    "AB_Sign_NE2nd": (1.05, 0.34),
    "AB_Sign_28th": (1.05, 0.34),
    "AB_Sign_OneWay": (0.88, 0.36),
    "AB_Sign_VIPPark": (0.68, 0.88),
    "AB_Sign_Reception": (1.80, 0.95),
    "AB_Screen_Diag": (1.40, 0.88),
    "AB_Sign_Menu": (1.00, 1.45),
    "AB_Gallery_Art": (1.10, 1.10),
    "AB_Road_Blvd": (2.20, 0.90),
    "AB_Road_Side": (1.40, 1.60),
}

VARIANTS: list[dict] = [
    {
        "slug": "miami_classic_cyan",
        "label": "1. Miami Classic Ivory & Cyan",
        "palette": {},
        "lighting": "midday",
        "re_bake_atlases": tuple(ATLAS_ORDER),
    },
    {
        "slug": "wynwood_midnight_stealth",
        "label": "2. Wynwood Midnight Stealth",
        "palette": {
            "stucco_a": "#2E333B",
            "stucco_b": "#232830",
            "stucco_trim_a": "#525A66",
            "stucco_trim_b": "#424954",
            "cladding_a": "#16191E",
            "cladding_b": "#101318",
            "canopy_accent_a": "#009EB0",
            "canopy_accent_b": "#007888",
            "coral_accent_a": "#FF5644",
            "coral_accent_b": "#D63B2A",
            "breeze_a": "#343A44",
            "breeze_b": "#282D36",
            "umbrella_a": "#1A222A",
            "umbrella_b": "#11171D",
            "lift_accent_a": "#E0A814",
            "lift_accent_b": "#B8840C",
            "neon_primary": "#00F5FF",
            "neon_secondary": "#FF4F88",
        },
        "lighting": "midday",
        "re_bake_atlases": ("hero", "hero_trim", "hero_openings", "signage", "breeze_wall", "patio_umbrellas", "shop_lift"),
    },
    {
        "slug": "south_beach_sunset_coral",
        "label": "3. South Beach Sunset Coral",
        "palette": {
            "stucco_a": "#EBC8BA",
            "stucco_b": "#DAB2A2",
            "stucco_trim_a": "#FAF4EC",
            "stucco_trim_b": "#EEE5D8",
            "canopy_accent_a": "#5E1624",
            "canopy_accent_b": "#420D18",
            "coral_accent_a": "#F27059",
            "coral_accent_b": "#D4523C",
            "breeze_a": "#F8F2E9",
            "breeze_b": "#EAE1D4",
            "umbrella_a": "#6C1A2A",
            "umbrella_b": "#4D111D",
            "neon_primary": "#FF8C66",
            "neon_secondary": "#1EE8F5",
        },
        "lighting": "sunset",
        "re_bake_atlases": ("hero", "hero_trim", "hero_openings", "signage", "breeze_wall", "patio_umbrellas"),
    },
    {
        "slug": "ocean_drive_neon_twilight",
        "label": "4. Ocean Drive Neon Twilight",
        "palette": {
            "stucco_a": "#E2D9C4",
            "stucco_b": "#D2C8B0",
            "glass_tint": "#1B2E3A",
            "neon_primary": "#00F6FF",
            "neon_secondary": "#FF4E8A",
        },
        "lighting": "twilight",
        "re_bake_atlases": ("hero", "hero_trim", "hero_openings"),
    },
]


def _read_opt_in_flags() -> tuple[bool, bool]:
    """Resolve `(generate_variants, generate_lods)` from `asset_spec.json`, env vars, and CLI args (default False!)."""
    spec: dict = {}
    spec_path = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(spec_path):
        try:
            with open(spec_path, encoding="utf-8") as fh:
                spec = json.load(fh)
        except Exception:
            pass

    def _resolve(spec_key: str, env_key: str, pos_flag: str, neg_flag: str) -> bool:
        val = bool(spec.get(spec_key, False))
        env_raw = os.environ.get(env_key)
        if env_raw is not None and env_raw.strip():
            val = env_raw.strip().lower() in ("1", "true", "yes", "on")
        if pos_flag in sys.argv:
            val = True
        if neg_flag in sys.argv:
            val = False
        return val

    gen_variants = _resolve("generate_variants", "VELUM_GENERATE_VARIANTS", "--variants", "--no-variants")
    gen_lods = _resolve("generate_lods", "VELUM_GENERATE_LODS", "--lods", "--no-lods")
    return gen_variants, gen_lods


def _is_skinned_mesh(ob: bpy.types.Object) -> bool:
    return any(md.type == "ARMATURE" for md in ob.modifiers)


def _is_pure_glass_mesh(ob: bpy.types.Object) -> bool:
    if str(ob.get("sc_role") or "").lower() == "glass":
        return True
    mats = [s.material for s in ob.material_slots if s.material is not None]
    return bool(mats) and all(m.name in GLASS_MAT_NAMES for m in mats)


def _resolve_atlas_name(ob: bpy.types.Object) -> str:
    if ob.get("sc_role") == "neon" or ob.get("vf_is_bulb") or str(ob.get("vf_asset_set", "")) == "neon_bulbs":
        return "neon_bulbs"
    if _is_pure_glass_mesh(ob):
        return "pure_glass"
    aset = ob.get("vf_asset_set")
    if aset:
        return str(aset)
    return "hero"


def _resolve_atlas_groups(meshes: list[bpy.types.Object]) -> dict[str, list[bpy.types.Object]]:
    raw = bake.rebalance_atlas_groups_by_texel_density(
        bake.group_objects_by_asset_set(meshes, default_set="hero", exclude_neon=True, exclude_glass=True),
        res=2048,
        min_px_per_m=70.0,
    )
    ordered: dict[str, list[bpy.types.Object]] = {}
    for aname in ATLAS_ORDER:
        if aname in raw:
            ordered[aname] = raw[aname]
    for aname, objs in sorted(raw.items()):
        if aname not in ordered:
            ordered[aname] = objs
    return ordered


def _unique_mesh_reps(objs: list[bpy.types.Object]) -> list[bpy.types.Object]:
    reps: list[bpy.types.Object] = []
    seen: set[bpy.types.Mesh] = set()
    for ob in objs:
        if ob.data not in seen:
            seen.add(ob.data)
            reps.append(ob)
    return reps


def _set_col_tree_visible(col: bpy.types.Collection, visible: bool) -> None:
    core.set_collection_visible(col, visible)
    for child in col.children:
        _set_col_tree_visible(child, visible)


def _split_multi_mat_edges(objs: list[bpy.types.Object]) -> None:
    core.ensure_object_mode()
    for ob in objs:
        me = ob.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv_m = me.uv_layers["UVMap"]
        me.uv_layers.active = uv_m
        me.uv_layers.active_index = list(me.uv_layers).index(uv_m)
        if _is_skinned_mesh(ob):
            continue  # Never touch vertex topology/indices on skinned armature meshes!
        bm = bmesh.new()
        bm.from_mesh(me)
        border_edges = [e for e in bm.edges if len({f.material_index for f in e.link_faces}) > 1]
        if border_edges:
            bmesh.ops.split_edges(bm, edges=border_edges)
        bm.to_mesh(me)
        bm.free()


def _reweld_and_clamp_uvs(objs: list[bpy.types.Object], *, reweld: bool = True) -> None:
    for ob in objs:
        if _is_skinned_mesh(ob):
            # Clamp UVs directly on Mesh data so 100% of bone vertex-group weights remain untouched!
            uv_layer = ob.data.uv_layers.get("UVMap")
            if uv_layer is not None:
                for loop_uv in uv_layer.data:
                    loop_uv.uv.x = max(0.001, min(0.999, loop_uv.uv.x))
                    loop_uv.uv.y = max(0.001, min(0.999, loop_uv.uv.y))
            ob.data.update()
            continue
        bm_w = bmesh.new()
        bm_w.from_mesh(ob.data)
        if reweld:
            bmesh.ops.remove_doubles(bm_w, verts=bm_w.verts[:], dist=1e-6)
        uv_lay = bm_w.loops.layers.uv.get("UVMap")
        if uv_lay is not None:
            for f in bm_w.faces:
                for l in f.loops:
                    l[uv_lay].uv.x = max(0.001, min(0.999, l[uv_lay].uv.x))
                    l[uv_lay].uv.y = max(0.001, min(0.999, l[uv_lay].uv.y))
        bm_w.to_mesh(ob.data)
        bm_w.free()
        ob.data.update()


def _pack_into_rect(objs: list[bpy.types.Object], u0: float, v0: float, u1: float, v1: float, *, margin: float = 0.005) -> None:
    if not objs:
        return
    core.ensure_object_mode()
    for ob in objs:
        me = ob.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv_m = me.uv_layers["UVMap"]
        me.uv_layers.active = uv_m
        me.uv_layers.active_index = list(me.uv_layers).index(uv_m)

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(58.0), island_margin=margin, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=margin)
    bpy.ops.uv.seams_from_islands()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in objs:
        o.select_set(False)

    du, dv = (u1 - u0), (v1 - v0)
    for ob in objs:
        uv_layer = ob.data.uv_layers.get("UVMap")
        if uv_layer is not None:
            for loop_uv in uv_layer.data:
                loop_uv.uv.x = u0 + max(0.001, min(0.999, loop_uv.uv.x)) * du
                loop_uv.uv.y = v0 + max(0.001, min(0.999, loop_uv.uv.y)) * dv
        ob.data.update()


def _pack_face_subset_multi_into_rect(
    objs: list[bpy.types.Object],
    face_predicate,
    u0: float,
    v0: float,
    u1: float,
    v1: float,
    *,
    margin: float = 0.004,
) -> None:
    core.ensure_object_mode()
    active_obs: list[bpy.types.Object] = []
    sel_by_ob: dict[str, set[int]] = {}

    for ob in objs:
        me = ob.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv_m = me.uv_layers["UVMap"]
        me.uv_layers.active = uv_m
        me.uv_layers.active_index = list(me.uv_layers).index(uv_m)

        bm = bmesh.new()
        bm.from_mesh(me)
        for v in bm.verts:
            v.select = False
        for e in bm.edges:
            e.select = False
        sel_indices: set[int] = set()
        for f in bm.faces:
            mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
            mname = mat.name if mat is not None else ""
            hit = bool(face_predicate(f, mname))
            f.select = hit
            if hit:
                sel_indices.add(f.index)
                for v in f.verts:
                    v.select = True
                for e in f.edges:
                    e.select = True
        bm.to_mesh(me)
        bm.free()
        if sel_indices:
            active_obs.append(ob)
            sel_by_ob[ob.name] = sel_indices

    if not active_obs:
        return

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in active_obs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = active_obs[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(58.0), island_margin=margin, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=margin)
    bpy.ops.uv.seams_from_islands()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in active_obs:
        o.select_set(False)

    du, dv = (u1 - u0), (v1 - v0)
    for ob in active_obs:
        sel_indices = sel_by_ob[ob.name]
        bm2 = bmesh.new()
        bm2.from_mesh(ob.data)
        uv_lay = bm2.loops.layers.uv.get("UVMap")
        if uv_lay is not None:
            for f in bm2.faces:
                if f.index in sel_indices:
                    for l in f.loops:
                        l[uv_lay].uv.x = u0 + max(0.001, min(0.999, l[uv_lay].uv.x)) * du
                        l[uv_lay].uv.y = v0 + max(0.001, min(0.999, l[uv_lay].uv.y)) * dv
            bm2.to_mesh(ob.data)
        bm2.free()
        ob.data.update()


def _prepare_quadrant_botanical_uvs(reps: list[bpy.types.Object]) -> None:
    trunks = [o for o in reps if "Trunks" in o.name]
    hedges = [o for o in reps if "Hedges" in o.name]
    fronds = sorted([o for o in reps if "PalmFronds" in o.name], key=lambda o: o.name)

    _pack_into_rect(trunks, 0.015, 0.015, 0.475, 0.475, margin=0.006)
    _pack_into_rect(hedges, 0.525, 0.015, 0.985, 0.475, margin=0.004)

    n_f = max(1, len(fronds))
    col_w = 0.960 / n_f
    for idx, ob in enumerate(fronds):
        u0 = 0.020 + idx * col_w + 0.004
        u1 = 0.020 + (idx + 1) * col_w - 0.004
        v0, v1 = 0.525, 0.985
        du, dv = u1 - u0, v1 - v0
        uv_layer = ob.data.uv_layers.get("UVMap")
        if uv_layer is not None:
            for loop_uv in uv_layer.data:
                loop_uv.uv.x = u0 + max(0.001, min(0.999, loop_uv.uv.x)) * du
                loop_uv.uv.y = v0 + max(0.001, min(0.999, loop_uv.uv.y)) * dv
        ob.data.update()


def _prepare_street_uvs(reps: list[bpy.types.Object]) -> None:
    _split_multi_mat_edges(reps)
    roads = [o for o in reps if "Road" in o.name]
    sidewalks = [o for o in reps if "Sidewalks" in o.name]

    _pack_into_rect(sidewalks, 0.520, 0.015, 0.985, 0.985, margin=0.005)
    if roads:
        _pack_face_subset_multi_into_rect(
            roads, lambda f, mn: mn not in ("AB_Road_Blvd", "AB_Road_Side"),
            0.015, 0.015, 0.485, 0.285, margin=0.005,
        )
        for ob in roads:
            me = ob.data
            bm = bmesh.new()
            bm.from_mesh(me)
            uv_m = bm.loops.layers.uv.get("UVMap")
            uv_g = bm.loops.layers.uv.get("GraphicUV")
            if uv_m is not None and uv_g is not None:
                for f in bm.faces:
                    mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
                    if mat is None:
                        continue
                    fus = [l[uv_g].uv.x for l in f.loops]
                    fvs = [l[uv_g].uv.y for l in f.loops]
                    if (max(fus) - min(fus)) < 0.01 and (max(fvs) - min(fvs)) < 0.01:
                        continue
                    if mat.name == "AB_Road_Blvd":
                        c_x = sum(l.vert.co.x for l in f.loops) / max(1, len(f.loops))
                        u_off = 0.015 if c_x < 0.0 else 0.254
                        for l in f.loops:
                            l[uv_m].uv = (u_off + l[uv_g].uv.x * 0.228, 0.305 + l[uv_g].uv.y * 0.315)
                    elif mat.name == "AB_Road_Side":
                        c_y = sum(l.vert.co.y for l in f.loops) / max(1, len(f.loops))
                        u_off = 0.015 if c_y >= 1.0 else 0.254
                        for l in f.loops:
                            l[uv_m].uv = (u_off + l[uv_g].uv.x * 0.228, 0.640 + l[uv_g].uv.y * 0.345)
                bm.to_mesh(me)
            bm.free()
            me.update()
    _reweld_and_clamp_uvs(reps)


def _prepare_gallery_art_uvs(reps: list[bpy.types.Object]) -> None:
    _split_multi_mat_edges(reps)
    _pack_face_subset_multi_into_rect(
        reps, lambda f, mn: mn not in ("AB_Gallery_Art", "AB_Sign_Menu"),
        0.015, 0.015, 0.985, 0.240, margin=0.004,
    )
    for ob in reps:
        me = ob.data
        bm = bmesh.new()
        bm.from_mesh(me)
        uv_m = bm.loops.layers.uv.get("UVMap")
        uv_g = bm.loops.layers.uv.get("GraphicUV")
        if uv_m is not None and uv_g is not None:
            for f in bm.faces:
                mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
                if mat is None:
                    continue
                fus = [l[uv_g].uv.x for l in f.loops]
                fvs = [l[uv_g].uv.y for l in f.loops]
                if (max(fus) - min(fus)) < 0.01 or (max(fvs) - min(fvs)) < 0.01:
                    continue
                if mat.name == "AB_Gallery_Art":
                    for l in f.loops:
                        l[uv_m].uv = (0.015 + max(0.0, min(1.0, l[uv_g].uv.x)) * 0.625, 0.275 + max(0.0, min(1.0, l[uv_g].uv.y)) * 0.705)
                elif mat.name == "AB_Sign_Menu":
                    for l in f.loops:
                        l[uv_m].uv = (0.665 + max(0.0, min(1.0, l[uv_g].uv.x)) * 0.320, 0.275 + max(0.0, min(1.0, l[uv_g].uv.y)) * 0.705)
            bm.to_mesh(me)
        bm.free()
        me.update()
    _reweld_and_clamp_uvs(reps)


def _prepare_continuous_graphic_atlas_uvs(reps: list[bpy.types.Object]) -> None:
    core.ensure_object_mode()
    _split_multi_mat_edges(reps)

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in reps:
        o.select_set(True)
    bpy.context.view_layer.objects.active = reps[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(58.0), island_margin=0.004, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    for ob in reps:
        if _is_skinned_mesh(ob):
            continue
        me = ob.data
        bm = bmesh.new()
        bm.from_mesh(me)
        uv_m = bm.loops.layers.uv.get("UVMap")
        uv_g = bm.loops.layers.uv.get("GraphicUV")
        if uv_m is None:
            bm.free()
            continue

        for f in bm.faces:
            mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
            if mat is not None and mat.name in GLASS_MAT_NAMES:
                for l in f.loops:
                    l[uv_m].uv *= 0.05

        cont_slots = {
            idx: CONTINUOUS_GRAPHIC_MATS[mat.name]
            for idx, mat in enumerate(me.materials)
            if mat is not None and mat.name in CONTINUOUS_GRAPHIC_MATS
        }
        if uv_g is not None and cont_slots:
            bm.faces.ensure_lookup_table()
            visited: set[int] = set()
            island_idx = 0
            for f in bm.faces:
                if f.index in visited or f.material_index not in cont_slots:
                    continue
                stack = [f]
                comp = []
                visited.add(f.index)
                while stack:
                    cur = stack.pop()
                    comp.append(cur)
                    for e in cur.edges:
                        for nf in e.link_faces:
                            if nf.index not in visited and nf.material_index == f.material_index:
                                visited.add(nf.index)
                                stack.append(nf)
                g_us = [l[uv_g].uv.x for cf in comp for l in cf.loops]
                g_vs = [l[uv_g].uv.y for cf in comp for l in cf.loops]
                if (max(g_us) - min(g_us)) > 0.05 and (max(g_vs) - min(g_vs)) > 0.05:
                    su, sv = cont_slots[f.material_index]
                    ox = 6.0 + (island_idx % 8) * 5.0
                    oy = 6.0 + (island_idx // 8) * 5.0
                    for cf in comp:
                        fus = [l[uv_g].uv.x for l in cf.loops]
                        fvs = [l[uv_g].uv.y for l in cf.loops]
                        if (max(fus) - min(fus)) > 0.002 or (max(fvs) - min(fvs)) > 0.002:
                            for l in cf.loops:
                                l[uv_m].uv = (ox + l[uv_g].uv.x * su, oy + l[uv_g].uv.y * sv)
                        else:
                            for l in cf.loops:
                                l[uv_m].uv = (ox - 0.5 + l[uv_m].uv.x * 0.08, oy - 0.5 + l[uv_m].uv.y * 0.08)
                    island_idx += 1

        bm.to_mesh(me)
        bm.free()
        me.update()

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in reps:
        o.select_set(True)
    bpy.context.view_layer.objects.active = reps[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.004)
    bpy.ops.uv.seams_from_islands()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in reps:
        o.select_set(False)

    _reweld_and_clamp_uvs(reps)


def _prepare_dedicated_single_set_uvs(reps: list[bpy.types.Object], *, reweld: bool = True) -> None:
    _split_multi_mat_edges(reps)
    if len(reps) == 1:
        _pack_into_rect(reps, 0.012, 0.012, 0.988, 0.988, margin=0.005)
    else:
        n = len(reps)
        cols = int(math.ceil(math.sqrt(n)))
        rows = int(math.ceil(n / cols))
        cw, ch = 0.970 / cols, 0.970 / rows
        for idx, ob in enumerate(reps):
            r, c = divmod(idx, cols)
            u0 = 0.015 + c * cw + 0.005
            u1 = 0.015 + (c + 1) * cw - 0.005
            v0 = 0.015 + r * ch + 0.005
            v1 = 0.015 + (r + 1) * ch - 0.005
            _pack_into_rect([ob], u0, v0, u1, v1, margin=0.005)
    _reweld_and_clamp_uvs(reps, reweld=reweld)


def _prepare_shared_atlas_uvs(objs: list[bpy.types.Object], atlas_name: str) -> None:
    reps = _unique_mesh_reps(objs)
    if not reps:
        return
    if atlas_name == "nature":
        _prepare_quadrant_botanical_uvs(reps)
        return
    if atlas_name == "street":
        _prepare_street_uvs(reps)
        return
    if atlas_name == "gallery_art":
        _prepare_gallery_art_uvs(reps)
        return
    if atlas_name == "bay_doors":
        # Partition bay-door frames & tracks cleanly without disturbing Armature bone weights!
        _prepare_dedicated_single_set_uvs(reps, reweld=False)
        return
    if atlas_name in ("signage", "int_arch", "shop_props", "showroom_counter"):
        _prepare_continuous_graphic_atlas_uvs(reps)
        return
    if atlas_name == "hero":
        # Give each architectural mesh (shell, trim, glazing, monolithic frames & vents) its own dedicated
        # non-overlapping tile -> 0.0% UV overlap & crisp 2K texel density on doors/vents/mullions!
        _prepare_dedicated_single_set_uvs(reps, reweld=True)
        return
    _prepare_dedicated_single_set_uvs(reps, reweld=(atlas_name != "patio_umbrellas"))


def _create_bake_target_image(name: str, res: int, *, float_buf: bool = True) -> bpy.types.Image:
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(name, width=res, height=res, alpha=False, float_buffer=float_buf)
    img.colorspace_settings.name = "Non-Color"
    return img


def _set_active_bake_node(objs: list[bpy.types.Object], img: bpy.types.Image) -> list[tuple[bpy.types.NodeTree, bpy.types.Node]]:
    created = []
    seen = set()
    for ob in objs:
        for slot in ob.material_slots:
            mat = slot.material
            if mat is None or mat.node_tree is None or mat.name in seen:
                continue
            seen.add(mat.name)
            nt = mat.node_tree
            node = nt.nodes.new("ShaderNodeTexImage")
            node.image = img
            node.name = "__VF_BAKE_TARGET__"
            for n in nt.nodes:
                n.select = False
            node.select = True
            nt.nodes.active = node
            created.append((nt, node))
    return created


def _remove_nodes(pairs: list[tuple[bpy.types.NodeTree, bpy.types.Node]]) -> None:
    for nt, n in pairs:
        try:
            nt.nodes.remove(n)
        except Exception:
            pass


def _override_emit_socket(objs: list[bpy.types.Object], bsdf_input_name: str):
    saved = []
    seen = set()
    for ob in objs:
        for slot in ob.material_slots:
            mat = slot.material
            if mat is None or mat.node_tree is None or mat.name in seen:
                continue
            seen.add(mat.name)
            nt = mat.node_tree
            out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
            bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if out is None or bsdf is None:
                continue
            old_link = out.inputs["Surface"].links[0] if out.inputs["Surface"].links else None
            old_from = old_link.from_socket if old_link else None
            em = nt.nodes.new("ShaderNodeEmission")
            inp = bsdf.inputs[bsdf_input_name]
            if inp.is_linked:
                nt.links.new(inp.links[0].from_socket, em.inputs["Color"])
            else:
                val = inp.default_value
                if isinstance(val, (float, int)):
                    em.inputs["Color"].default_value = (float(val), float(val), float(val), 1.0)
                else:
                    em.inputs["Color"].default_value = tuple(val)
            nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
            saved.append((nt, out, em, old_from))
    return saved


def _restore_emit_override(saved) -> None:
    for nt, out, em, old_from in saved:
        try:
            nt.nodes.remove(em)
        except Exception:
            pass
        if old_from is not None:
            nt.links.new(old_from, out.inputs["Surface"])


def _run_bake_pass(
    sc: bpy.types.Scene,
    objs: list[bpy.types.Object],
    bake_type: str,
    res: int,
    *,
    samples: int = 8,
    margin: int = 4,
) -> np.ndarray:
    img = _create_bake_target_image(f"__vf_tmp_{bake_type}", res, float_buf=True)
    nodes = _set_active_bake_node(objs, img)
    try:
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = objs[0]
        sc.cycles.samples = samples
        sc.cycles.use_denoising = False
        sc.render.bake.margin = margin
        try:
            sc.render.bake.margin_type = "EXTEND"
        except Exception:
            pass
        sc.render.bake.use_clear = True
        if bake_type == "NORMAL":
            sc.render.bake.normal_space = "TANGENT"
            sc.render.bake.normal_r = "POS_X"
            sc.render.bake.normal_g = "POS_Y"
            sc.render.bake.normal_b = "POS_Z"
        bpy.ops.object.bake(type=bake_type)
        buf = np.empty(res * res * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        arr = buf.reshape((res, res, 4))
    finally:
        _remove_nodes(nodes)
        bpy.data.images.remove(img)
        for o in objs:
            o.select_set(False)
    bake.cooldown(0.30)
    return arr


def bake_atlas_set(
    sc: bpy.types.Scene,
    objs: list[bpy.types.Object],
    var_slug: str,
    atlas_name: str,
    *,
    res: int = 2048,
    shared_non_color: dict[str, str] | None = None,
    isolate_for_ao: bool = False,
) -> dict[str, str]:
    os.makedirs(TEX_DIR, exist_ok=True)
    prefix = f"T_AutoBay_{var_slug}_{atlas_name}"
    out: dict[str, str] = {}
    reps = _unique_mesh_reps(objs)
    m_px = 4 if atlas_name in ("signage", "hero", "street", "gallery_art") else 3

    saved_hide: list[tuple[bpy.types.Object, bool]] = []
    if isolate_for_ao:
        rep_set = set(reps)
        for o in bpy.data.objects:
            if o.type == "MESH" and o not in rep_set:
                saved_hide.append((o, o.hide_render))
                o.hide_render = True

    try:
        saved_bc = _override_emit_socket(reps, "Base Color")
        try:
            bc_lin = _run_bake_pass(sc, reps, "EMIT", res, samples=6, margin=m_px)
        finally:
            _restore_emit_override(saved_bc)

        if shared_non_color is not None:
            ao_path = shared_non_color["AO"]
            ao_img = bpy.data.images.load(ao_path, check_existing=False)
            ao_img.colorspace_settings.name = "Non-Color"
            ao_buf = np.empty(res * res * 4, dtype=np.float32)
            ao_img.pixels.foreach_get(ao_buf)
            ao_arr = ao_buf.reshape((res, res, 4))
            bpy.data.images.remove(ao_img)
            out.update(shared_non_color)
        else:
            ao_arr = _run_bake_pass(sc, reps, "AO", res, samples=24, margin=m_px)
            norm_arr = _run_bake_pass(sc, reps, "NORMAL", res, samples=8, margin=m_px)
            rough_arr = _run_bake_pass(sc, reps, "ROUGHNESS", res, samples=8, margin=m_px)
            saved_met = _override_emit_socket(reps, "Metallic")
            try:
                met_arr = _run_bake_pass(sc, reps, "EMIT", res, samples=6, margin=m_px)
            finally:
                _restore_emit_override(saved_met)

            orm_arr = np.ones((res, res, 4), dtype=np.float32)
            orm_arr[..., 0] = ao_arr[..., 0]
            orm_arr[..., 1] = rough_arr[..., 0]
            orm_arr[..., 2] = met_arr[..., 0]

            for key, arr_data in [
                ("Normal", norm_arr),
                ("Roughness", rough_arr),
                ("Metalness", met_arr),
                ("AO", ao_arr),
                ("ORM", orm_arr),
            ]:
                p = os.path.join(TEX_DIR, f"{prefix}_{key}.png")
                bake.save_png_8bit(arr_data, p, "Non-Color")
                out[key] = p
    finally:
        for o, prev in saved_hide:
            o.hide_render = prev

    ao_weight = 0.12 if atlas_name in ("signage", "gallery_art", "showroom_counter") else 0.20
    ao_fac = (1.0 - ao_weight) + ao_weight * np.clip(ao_arr[..., :3], 0.0, 1.0)
    col_comp = np.ones((res, res, 4), dtype=np.float32)
    col_comp[..., :3] = bake.lin_arr_to_srgb(bc_lin[..., :3] * ao_fac)
    col_path = os.path.join(TEX_DIR, f"{prefix}_Color.png")
    bake.save_png_8bit(col_comp, col_path, "sRGB")
    out["Color"] = col_path
    core.log(f"[Bake] Finished {prefix} ({res}x{res}, reps={len(reps)}, isolated={isolate_for_ao})")
    return out


def make_baked_pbr_material(name: str, tex_paths: dict[str, str], *, spec_ior: float = 0.24, emit_glow: float = 0.0) -> bpy.types.Material:
    old = bpy.data.materials.get(name)
    if old is not None:
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new(name)
    try:
        mat.use_nodes = True
    except Exception:
        pass
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    def _tex(path: str, cs: str):
        node = nt.nodes.new("ShaderNodeTexImage")
        im = bpy.data.images.load(path, check_existing=True)
        im.colorspace_settings.name = cs
        node.image = im
        return node

    t_col = _tex(tex_paths["Color"], "sRGB")
    t_norm = _tex(tex_paths["Normal"], "Non-Color")
    t_rgh = _tex(tex_paths["Roughness"], "Non-Color")
    t_met = _tex(tex_paths["Metalness"], "Non-Color")

    nt.links.new(t_col.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(t_rgh.outputs["Color"], bsdf.inputs["Roughness"])
    nt.links.new(t_met.outputs["Color"], bsdf.inputs["Metallic"])
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = spec_ior

    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = 0.85
    nt.links.new(t_norm.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])

    # Never wire Emission Color on baked Roblox PBR materials (breaks SurfaceAppearance ColorMap import;
    # glowing emitters live exclusively on separate <Fixture>_Bulb / sc_role="neon" objects excluded from baking).
    if "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Strength"].default_value = 0.0

    mat["sc_srgb"] = [0.75, 0.75, 0.72]
    mat["sc_roughness"] = 0.55
    mat["sc_metallic"] = 0.10
    mat["sc_role"] = "solid"
    return mat


def assign_baked_preserving_glass(objs: list[bpy.types.Object], baked_mat: bpy.types.Material) -> None:
    for ob in _unique_mesh_reps(objs):
        me = ob.data
        old_mats = list(me.materials)
        glass_slot_map: dict[int, int] = {}
        new_mats: list[bpy.types.Material] = [baked_mat]
        for old_idx, om in enumerate(old_mats):
            if om is not None and om.name in GLASS_MAT_NAMES:
                glass_slot_map[old_idx] = len(new_mats)
                new_mats.append(om)

        poly_targets = [glass_slot_map.get(p.material_index, 0) for p in me.polygons]
        me.materials.clear()
        for nm in new_mats:
            me.materials.append(nm)
        for p, tgt_idx in zip(me.polygons, poly_targets):
            p.material_index = tgt_idx

        if "GraphicUV" in me.uv_layers:
            me.uv_layers.remove(me.uv_layers["GraphicUV"])
        if "UVMap" in me.uv_layers:
            me.uv_layers.active = me.uv_layers["UVMap"]
        me.update()


def _build_instanced_lod_chain(
    lod0_objs: list[bpy.types.Object],
    out_lods_dir: str,
    asset_slug: str,
    *,
    collection_prefix: str = "AutoBay",
    planar_parts: set[str] | None = None,
) -> dict[str, dict]:
    os.makedirs(out_lods_dir, exist_ok=True)
    planar = planar_parts or set()
    tiers = [(1, 0.48, 0.50), (2, 0.24, 0.25), (3, 0.11, 0.10)]
    summary: dict[str, dict] = {
        "LOD0": {
            "tris": sum(gameready.triangle_count(o, False) for o in lod0_objs),
            "parts": len(lod0_objs),
            "screen_size": 1.0,
        }
    }

    for lvl, ratio, scr_sz in tiers:
        l_col = core.fresh_collection(f"{collection_prefix}_LOD{lvl}")
        decimated_by_mesh: dict[bpy.types.Mesh, bpy.types.Mesh] = {}
        lvl_objs: list[bpy.types.Object] = []

        for src in _unique_mesh_reps(lod0_objs):
            cp = src.copy()
            cp.data = src.data.copy()
            cp.data.name = f"{src.data.name}_LOD{lvl}"
            cp.name = f"__tmp_dec_{src.name}_LOD{lvl}"
            l_col.objects.link(cp)

            dec = cp.modifiers.new("VF_LOD_Decimate", "DECIMATE")
            is_planar = src.name in planar
            if is_planar:
                dec.decimate_type = "DISSOLVE"
                dec.angle_limit = math.radians({1: 1.8, 2: 2.6, 3: 3.4}.get(lvl, 3.0))
                dec.delimit = {"UV", "SEAM", "SHARP", "MATERIAL"}
                dec.use_dissolve_boundaries = False
            else:
                dec.decimate_type = "COLLAPSE"
                dec.ratio = ratio
                dec.delimit = {"UV", "SEAM", "SHARP"}
                dec.use_collapse_triangulate = True

            with bpy.context.temp_override(
                object=cp, active_object=cp, selected_objects=[cp], selected_editable_objects=[cp],
            ):
                bpy.ops.object.modifier_apply(modifier=dec.name)

            if is_planar:
                bm = bmesh.new()
                bm.from_mesh(cp.data)
                bmesh.ops.triangulate(bm, faces=bm.faces[:])
                bm.to_mesh(cp.data)
                bm.free()
                cp.data.update()

            decimated_by_mesh[src.data] = cp.data
            bpy.data.objects.remove(cp, do_unlink=True)

        for src in lod0_objs:
            lod_ob = bpy.data.objects.new(f"{src.name}_LOD{lvl}", decimated_by_mesh[src.data])
            lod_ob.matrix_world = src.matrix_world.copy()
            l_col.objects.link(lod_ob)
            lod_ob["sc_part"] = src.get("sc_part", src.name)
            lod_ob["sc_role"] = src.get("sc_role", "solid")
            if src.get("vf_asset_set"):
                lod_ob["vf_asset_set"] = src["vf_asset_set"]
            lvl_objs.append(lod_ob)

        glb_lod = os.path.join(out_lods_dir, f"{asset_slug}_LOD{lvl}.glb")
        vf_export.export_animated_glb(glb_lod, lvl_objs, export_animations=False, export_skins=False)

        tris = sum(gameready.triangle_count(o, False) for o in lvl_objs)
        summary[f"LOD{lvl}"] = {
            "tris": tris,
            "parts": len(lvl_objs),
            "unique_meshes": len(decimated_by_mesh),
            "screen_size": scr_sz,
            "glb": f"lods/{asset_slug}_LOD{lvl}.glb",
        }
        core.log(f"[LOD{lvl}] {tris:,} tris across {len(lvl_objs)} objects ({len(decimated_by_mesh)} unique meshes) -> {glb_lod}")

    return summary


def _setup_variant_lighting(sc: bpy.types.Scene, mood: str) -> bpy.types.Collection:
    st_col = macro_qa.setup_miami_sky_and_fill(sc, lighting_mode=mood)
    if mood == "midday":
        sc.view_settings.exposure = -0.62
    elif mood == "sunset":
        world = sc.world
        nt = world.node_tree
        sky = next((n for n in nt.nodes if n.type == "TEX_SKY"), None)
        bg = next((n for n in nt.nodes if n.type == "BACKGROUND"), None)
        if sky:
            try:
                sky.sun_elevation = math.radians(7.5)
                sky.sun_rotation = math.radians(118.0)
                sky.sun_intensity = 0.85
                if hasattr(sky, "aerosol_density"):
                    sky.aerosol_density = 1.8
                elif hasattr(sky, "dust_density"):
                    sky.dust_density = 1.8
                sky.ozone_density = 2.8
            except Exception:
                pass
        if bg:
            bg.inputs["Strength"].default_value = 0.30
        sc.view_settings.exposure = -0.35
    elif mood == "twilight":
        world = sc.world
        nt = world.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputWorld")
        bg = nt.nodes.new("ShaderNodeBackground")
        geom = nt.nodes.new("ShaderNodeNewGeometry")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(geom.outputs["Incoming"], sep.inputs["Vector"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.clamp = True
        mr.inputs["From Min"].default_value = -0.05
        mr.inputs["From Max"].default_value = 0.45
        nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
        twi_col = bake.mix_rgba(nt, mr.outputs["Result"], (0.14, 0.08, 0.22, 1.0), (0.015, 0.032, 0.095, 1.0))
        nt.links.new(twi_col, bg.inputs["Color"])
        bg.inputs["Strength"].default_value = 0.55
        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

        for ob in list(st_col.objects):
            if ob.type == "LIGHT":
                bpy.data.objects.remove(ob, do_unlink=True)
        for lx, ly, lz, col_l, eng in [
            (15.5, -2.8, 7.2, (0.85, 0.94, 1.00), 2600.0),
            (11.4, 5.9, 2.4, (0.12, 0.94, 1.00), 950.0),
            (-5.7, 4.4, 4.8, (1.00, 0.44, 0.62), 1150.0),
            (7.2, 4.6, 3.8, (0.15, 0.94, 1.00), 900.0),
            (7.2, -4.2, 3.8, (1.00, 0.80, 0.48), 1400.0),
            (0.0, -3.7, 4.4, (0.88, 0.96, 1.00), 1500.0),
            (-5.2, -3.7, 4.4, (0.86, 0.95, 1.00), 1400.0),
            (-10.4, -3.7, 4.4, (0.86, 0.95, 1.00), 1200.0),
        ]:
            pl = bpy.data.lights.new(f"VF_Night_{lx:.1f}_{ly:.1f}", "POINT")
            pl.energy = eng
            pl.color = col_l
            pl.shadow_soft_size = 0.75
            pob = bpy.data.objects.new(pl.name, pl)
            pob.location = (lx, ly, lz)
            pob.visible_glossy = False
            st_col.objects.link(pob)
        sc.view_settings.exposure = -0.15
    return st_col


def main() -> int:
    for d in (TEX_DIR, VAR_DIR, LOD_DIR, RBX_DIR, RENDERS_DIR):
        os.makedirs(d, exist_ok=True)

    gen_variants, gen_lods = _read_opt_in_flags()
    active_variants = VARIANTS if gen_variants else VARIANTS[:1]
    core.log(
        f"[Stage5-6] Opt-In Pipeline Config: generate_variants={gen_variants} "
        f"({len(active_variants)} finish{'es' if len(active_variants) != 1 else ''}), "
        f"generate_lods={gen_lods}"
    )

    shared_non_color_cache: dict[str, dict[str, str]] = {}
    classic_blend = os.path.join(VAR_DIR, "auto_bay_miami_classic_cyan.blend")
    packed_proc_blend = os.path.join(VAR_DIR, "_classic_procedural_packed.blend")

    # Build master scene ONCE (loads Project Americas workspace layout) BEFORE binding `sc` & Cycles GPU!
    core.log("=== Building Master Scene & Packing Dedicated 2K PBR Atlases ===")
    col, meshes = builder.build_all(clear_scene=True, palette_override={})
    sc = bpy.context.scene
    backend = bake.enable_cycles_gpu(sc)
    core.log(f"[Stage5-6] Cycles GPU backend active: {backend}")
    report: dict = {
        "backend": backend,
        "generate_variants": gen_variants,
        "generate_lods": gen_lods,
        "variants_count": len(active_variants),
        "variants": {},
        "lods": {},
        "roblox": {},
    }
    armatures = [o for o in col.all_objects if o.type == "ARMATURE"]
    atlas_groups = _resolve_atlas_groups(meshes)
    core.log(f"[Atlas] Resolved {len(atlas_groups)} dedicated 2K texture sets across {len(meshes)} meshes + {len(armatures)} armatures!")
    for aname, grp_objs in atlas_groups.items():
        _prepare_shared_atlas_uvs(grp_objs, aname)
        # Re-apply B-Rep planar split-normal hygiene to CAD meshes & crisp quad-preserving WEIGHTED_NORMAL to
        # architectural shells/windows/curtain-walls after UV packing (preserves UVs, linked datablocks & shading!)
        for rep_ob in _unique_mesh_reps(grp_objs):
            old_me = rep_ob.data
            old_me_name = old_me.name if old_me is not None else ""
            siblings = [o for o in grp_objs if o.data == old_me]
            if rep_ob.get("vf_cad_source") and not _is_skinned_mesh(rep_ob):
                cad_bridge.apply_cad_shading_hygiene(
                    rep_ob,
                    sharp_angle_deg=30.0,
                    planar_crease_deg=8.0,
                    use_weighted_normals=True,
                )
            elif (
                (
                    rep_ob.get("vf_window_role")
                    or rep_ob.get("vf_monolithic_frame")
                    or rep_ob.get("vf_arch_role") in ("wall_shell", "wall_vent", "plinth")
                )
                and not _is_skinned_mesh(rep_ob)
            ):
                arch.finalize_hard_surface(
                    rep_ob,
                    bevel_width=0.0,
                    sharp_angle_deg=32.0 if (rep_ob.get("vf_window_role") or rep_ob.get("vf_monolithic_frame")) else 35.0,
                    keep_quads=True,
                    weld_tol=0.0,
                )
            new_me = rep_ob.data
            for sib in siblings:
                if sib.data != new_me:
                    sib.data = new_me
            if old_me_name and new_me is not None and new_me.name != old_me_name:
                stale = bpy.data.meshes.get(old_me_name)
                if stale is not None and stale != new_me and stale.users == 0:
                    bpy.data.meshes.remove(stale)
                if bpy.data.meshes.get(old_me_name) is None:
                    new_me.name = old_me_name
    skin_issues = bake.verify_skinned_meshes_intact(meshes)
    if skin_issues:
        raise RuntimeError(f"Skinned mesh integrity failed after UV packing: {skin_issues}")
    if gen_variants:
        bpy.ops.wm.save_as_mainfile(filepath=packed_proc_blend)

    import scene_mats  # noqa: E402

    for vspec in active_variants:
        slug = vspec["slug"]
        core.log(f"=== Baking Finish: {slug} ({len(vspec['re_bake_atlases'])} sets) ===")
        if slug != "miami_classic_cyan":
            bpy.ops.wm.open_mainfile(filepath=packed_proc_blend)
            sc = bpy.context.scene
            bake.enable_cycles_gpu(sc)
            col = bpy.data.collections.get(builder.COLL_NAME)
            meshes = [o for o in col.all_objects if o.type == "MESH" and o.get("sc_part")]
            armatures = [o for o in col.all_objects if o.type == "ARMATURE"]
            atlas_groups = _resolve_atlas_groups(meshes)

            unique_reps = _unique_mesh_reps(meshes)
            slot_names_by_me = {
                ob.data.name: [m.name if m is not None else None for m in ob.data.materials]
                for ob in unique_reps
            }
            new_lib = scene_mats.build_material_library(palette_override=vspec["palette"])
            mat_by_name = {mat.name: mat for mat in new_lib.values()}
            for ob in unique_reps:
                me = ob.data
                for i, mname in enumerate(slot_names_by_me[me.name]):
                    if mname and mname in mat_by_name:
                        me.materials[i] = mat_by_name[mname]

        tex_manifest: dict[str, dict[str, str]] = {}

        for aname, grp_objs in atlas_groups.items():
            atlas_res = 2048
            if slug != "miami_classic_cyan" and aname not in vspec["re_bake_atlases"]:
                tpaths = dict(report["variants"]["miami_classic_cyan"]["textures"][aname])
            else:
                shared_nc = shared_non_color_cache.get(aname)
                tpaths = bake_atlas_set(
                    sc, grp_objs, slug, aname,
                    res=atlas_res,
                    shared_non_color=shared_nc,
                    isolate_for_ao=(aname in INSTANCED_SETS),
                )
                if aname not in shared_non_color_cache:
                    shared_non_color_cache[aname] = {k: v for k, v in tpaths.items() if k != "Color"}

            if aname == "signage":
                sp_ior = 0.12
            elif aname == "nature":
                sp_ior = 0.20
            elif aname in ("forged_wheels", "brake_rotors", "wrap_rack", "barstool", "showroom_counter", "showroom_pedestals", "lighting"):
                sp_ior = 0.42
            elif aname in ("hero", "hero_trim", "hero_openings", "street", "breeze_wall", "int_arch", "int_openings"):
                sp_ior = 0.22
            else:
                sp_ior = 0.30

            # Never wire Emission Color on baked Roblox PBR materials (breaks Roblox FBX SurfaceAppearance ColorMap
            # import; separate <Fixture>_Bulb / sc_role="neon" objects excluded from atlas_groups handle twilight glow!)
            bmat = make_baked_pbr_material(
                f"M_AutoBay_{slug}_{aname}_Baked",
                tpaths,
                spec_ior=sp_ior,
            )
            assign_baked_preserving_glass(grp_objs, bmat)
            tex_manifest[aname] = tpaths

        # Guarantee EVERY mesh has strictly 1 material (prunes any leftover unused slots or uncollapsed multi-mats)
        meshes = bake.split_objects_by_material(meshes)

        # Export baked finish GLB preserving ALL armatures & NLA animations (`export_animations=True`)!
        glb_var = os.path.join(VAR_DIR, f"auto_bay_customs_{slug}.glb")
        vf_export.export_animated_glb(glb_var, list(meshes) + list(armatures), export_animations=True, export_skins=True)
        # Restore showcase bay-door resting poses after glTF NLA sampling (Bay03=0.50 elbow bend, Bay02=1.00, Bay01=1.00)!
        for bname, open_frac in zip(sc_const.BAY_NAMES, sc_const.BAY_OPEN_FRACTIONS):
            arm_b = bpy.data.objects.get(f"{bname}_Armature")
            if arm_b is not None:
                doors.pose_sectional_bay_door(arm_b, open_frac)

        if slug == "miami_classic_cyan":
            bpy.ops.wm.save_as_mainfile(filepath=classic_blend)

        st_col = _setup_variant_lighting(sc, vspec["lighting"])
        vp = os.path.join(RENDERS_DIR, f"variant_{slug}.png")
        macro_qa.render_cam(sc, st_col, (22.5, 22.0, 4.2), (-1.2, -1.5, 3.2), 26.0, vp, w=1280, h=640, samples=48)

        if slug == "miami_classic_cyan":
            macro_qa.render_cam(
                sc, st_col, (-4.2, 23.0, 2.8), (-4.5, -3.5, 3.1), 28.0,
                os.path.join(RENDERS_DIR, "baked_closeup.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (-7.6, 2.8, 2.1), (-4.2, -9.2, 1.85), 25.0,
                os.path.join(RENDERS_DIR, "baked_macro_bay.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (5.4, -3.6, 1.95), (7.6, -9.6, 1.75), 28.0,
                os.path.join(RENDERS_DIR, "baked_macro_showroom.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (8.8, 2.6, 1.78), (5.8, -3.4, 1.28), 23.0,
                os.path.join(RENDERS_DIR, "baked_macro_bar.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (27.5, 27.5, 16.5), (-1.5, -1.5, 3.0), 34.0,
                os.path.join(RENDERS_DIR, "blender-render-check.png"), w=1600, h=900, samples=64,
            )

        core.clear_collection(st_col)
        bpy.data.collections.remove(st_col)

        report["variants"][slug] = {
            "label": vspec["label"],
            "glb": f"variants/auto_bay_customs_{slug}.glb",
            "render": f"renders/variant_{slug}.png",
            "textures": tex_manifest,
        }

    # --- STAGE 6: Reload baked miami_classic_cyan -> LOD0 (+ opt-in LOD1..LOD3) + Clean Master Save BEFORE Roblox Export! ---
    if gen_variants:
        bpy.ops.wm.open_mainfile(filepath=classic_blend)
        sc = bpy.context.scene
        bake.enable_cycles_gpu(sc)
    col = bpy.data.collections.get(builder.COLL_NAME)
    lod0_objs = [o for o in col.all_objects if o.type == "MESH" and o.get("sc_part")]

    glb_lod0 = os.path.join(LOD_DIR, "auto_bay_customs_miami_LOD0.glb")
    shutil.copy2(os.path.join(VAR_DIR, "auto_bay_customs_miami_classic_cyan.glb"), glb_lod0)

    if gen_lods:
        lod_summary = _build_instanced_lod_chain(
            lod0_objs,
            LOD_DIR,
            "auto_bay_customs_miami",
            collection_prefix="AutoBay",
            planar_parts={
                "AutoBay_Shell",
                "AutoBay_Facade_Trim",
                "AutoBay_Glazing",
                "AutoBay_EntryTransom",
                "AutoBay_BayPortal_01",
                "AutoBay_BayPortal_02",
                "AutoBay_BayPortal_03",
                "AutoBay_Skylight_01",
                "AutoBay_Skylight_02",
                "AutoBay_Skylight_03",
                "AutoBay_Rooftop_Ducts",
                "AutoBay_Canopy_And_Marquee",
                "Interior_Architecture",
                "Interior_Viewing_Window",
                "Street_RoadAndCurbs",
                "Street_SidewalksAndApron",
            },
        )
        lod_summary["LOD0"]["glb"] = "lods/auto_bay_customs_miami_LOD0.glb"

        st_col = _setup_variant_lighting(sc, "midday")
        lod_cols = {
            "LOD0": col,
            "LOD1": bpy.data.collections.get("AutoBay_LOD1"),
            "LOD2": bpy.data.collections.get("AutoBay_LOD2"),
            "LOD3": bpy.data.collections.get("AutoBay_LOD3"),
        }
        for lname in ("LOD0", "LOD1", "LOD2", "LOD3"):
            for k, c_ref in lod_cols.items():
                if c_ref is not None:
                    _set_col_tree_visible(c_ref, k == lname)
            macro_qa.render_cam(
                sc, st_col, (22.5, 22.0, 4.2), (-1.2, -1.5, 3.2), 26.0,
                os.path.join(RENDERS_DIR, f"lod_panel_{lname}.png"), w=960, h=540, samples=32,
            )
        for k, c_ref in lod_cols.items():
            if c_ref is not None:
                _set_col_tree_visible(c_ref, k == "LOD0")
        core.clear_collection(st_col)
        bpy.data.collections.remove(st_col)
    else:
        lod_summary = {
            "LOD0": {
                "tris": sum(gameready.triangle_count(o, False) for o in lod0_objs),
                "parts": len(lod0_objs),
                "screen_size": 1.0,
                "glb": "lods/auto_bay_customs_miami_LOD0.glb",
            }
        }
        core.log("[Stage6] generate_lods=False -> skipped LOD1-LOD3 decimation & lod_comparison_sheet.png (LOD0 only!).")
    report["lods"] = lod_summary

    # Verify skinned bay-door meshes remain 100% intact BEFORE saving Clean Master `.blend`!
    skin_issues_final = bake.verify_skinned_meshes_intact(lod0_objs)
    if skin_issues_final:
        raise RuntimeError(f"Skinned mesh integrity failed before master save: {skin_issues_final}")

    # Export 1:1m master GLB and 4.0-studs/m Roblox bundle first, then scale scene 4x for Master .blend
    master_blend = os.path.join(THIS_DIR, "auto_bay_customs_miami.blend")
    master_glb = os.path.join(THIS_DIR, "auto_bay_customs_miami.glb")
    shutil.copy2(glb_lod0, master_glb)

    out_desktop = os.path.join(core.DESIGN_OUTPUT_DIR, "AutoBayCustomsMiami")
    os.makedirs(out_desktop, exist_ok=True)
    shutil.copy2(master_glb, os.path.join(out_desktop, "auto_bay_customs_miami.glb"))
    shutil.copy2(os.path.join(RENDERS_DIR, "blender-render-check.png"), os.path.join(out_desktop, "blender-render-check.png"))

    # Roblox Studio Bundle preserving ALL baked PBR sets, separate `Neon` bulbs, usable door `hinges`, & animated `bay_doors`!
    rbx_tex_dir = os.path.join(RBX_DIR, "textures")
    os.makedirs(rbx_tex_dir, exist_ok=True)
    rbx_tex_manifest = {}
    for aname, tdict in report["variants"]["miami_classic_cyan"]["textures"].items():
        rbx_tex_manifest[aname] = {}
        for map_k, src_p in tdict.items():
            dst_p = os.path.join(rbx_tex_dir, os.path.basename(src_p))
            shutil.copy2(src_p, dst_p)
            rbx_tex_manifest[aname][map_k] = f"textures/{os.path.basename(src_p)}"

    lo, hi = core.world_bbox(lod0_objs)
    hero_mat = bpy.data.materials.get("M_AutoBay_miami_classic_cyan_hero_Baked")

    rbx_grouped: dict[str, tuple[str, list[bpy.types.Object]]] = {}
    for ob in lod0_objs:
        aname = _resolve_atlas_name(ob)
        # Keep skinned bay door parts, usable door leaves/frames, neon bulbs, and pure glass as individual parts!
        if (
            aname in ("neon_bulbs", "pure_glass")
            or _is_skinned_mesh(ob)
            or ob.get("vf_door_leaf")
            or ob.get("vf_door_frame")
            or ob.get("vf_bay_door_part")
        ):
            gname = ob.name
        elif ob.get("vf_instanced"):
            gname = {
                "rooftop_hvac": "AutoBay_HVAC_Units",
                "street_hardware": "Street_CAD_Hardware",
                "patio_umbrellas": "Patio_Umbrellas",
                "shop_lift": "Shop_TwoPost_Lifts",
                "tool_chest": "Shop_Rolling_ToolChests",
                "forged_wheels": "Forged_Display_Wheels",
                "brake_rotors": "Drilled_Display_Brakes",
                "vip_banquette": "Showroom_VIP_Banquette",
                "lounge_chair": "Showroom_Lounge_Armchairs",
                "barstool": "Showroom_Swivel_Barstools",
                "patio_table": "Patio_Bistro_Tables",
                "patio_chair": "Patio_Bistro_Chairs",
            }.get(aname, ob.name)
        else:
            gname = ob.name
        if gname not in rbx_grouped:
            rbx_grouped[gname] = (aname, [])
        rbx_grouped[gname][1].append(ob)

    mats_by_set = {
        aname: bpy.data.materials.get(f"M_AutoBay_miami_classic_cyan_{aname}_Baked")
        for aname in report["variants"]["miami_classic_cyan"]["textures"].keys()
    }
    rbx_parts = [
        dict(
            name=gname,
            objects=gobjs,
            role=(
                "neon" if aname == "neon_bulbs"
                else ("glass" if aname == "pure_glass" else ("solid" if aname == "hero" else f"baked_{aname}"))
            ),
            texture_set=None if aname in ("neon_bulbs", "pure_glass") else aname,
            material="Neon" if aname == "neon_bulbs" else ("Glass" if aname == "pure_glass" else "SmoothPlastic"),
            collide=(gname in {
                "AutoBay_Shell", "Street_RoadAndCurbs", "Street_SidewalksAndApron",
                "Patio_QuatrefoilBreezeWall", "Interior_Architecture", "Showroom_ReceptionCounter",
                "Street_MonumentPylonSign",
            }),
            render_fidelity="Precise" if (gname.startswith("AutoBay_") or gname.startswith("BayDoor_") or gname in {"Showroom_ReceptionCounter", "Street_MonumentPylonSign"}) else "Automatic",
        )
        for gname, (aname, gobjs) in rbx_grouped.items()
    ]
    door_hinges = json.loads(str(sc.get("vf_door_hinges_json", "[]")))
    bay_metas = json.loads(str(sc.get("vf_bay_doors_json", "[]")))

    rbx_res = vf_export.export_roblox(
        "AutoBayCustomsMiami",
        RBX_DIR,
        rbx_parts,
        source_collection=col,
        primary=dict(name="AutoBayRoot", center=(lo + hi) * 0.5, size=(hi - lo)),
        reference="AutoBay_Shell",
        spm=core.ARCH_STUDS_PER_METER,
        hinges=door_hinges,
        bay_doors=bay_metas,
        export_animations=True,
        export_glb=True,
        attributes={"address": "2800 NE 2nd Ave, Miami, FL 33137", "architecturalStyle": "MiMo / Miami Art Deco Industrial"},
        tags=["Architecture", "Miami", "AutoBayCustoms", "ExoticAutoShop", "VelumForge"],
        prebaked_material=hero_mat,
        prebaked_textures=rbx_tex_manifest.get("hero"),
        prebaked_texture_sets=report["variants"]["miami_classic_cyan"]["textures"],
        prebaked_materials_by_set=mats_by_set,
        max_tris=1_500_000,
        extra_manifest={"atlases": rbx_tex_manifest, "lods": lod_summary},
    )

    # Apply 4x Project Americas architecture scale + verify skinned rigs, then save Master `.blend`!
    core.scale_scene_uniform(core.ARCH_SCALE, scene=sc)
    skin_issues_scaled = bake.verify_skinned_meshes_intact(lod0_objs)
    if skin_issues_scaled:
        raise RuntimeError(f"Skinned mesh integrity failed after 4x scaling: {skin_issues_scaled}")
    bpy.ops.wm.save_as_mainfile(filepath=master_blend)
    shutil.copy2(master_blend, os.path.join(out_desktop, "auto_bay_customs_miami.blend"))
    core.log(f"[Save] Clean 4x master .blend & 1:1m .glb saved (ZERO _src suffixes) -> {master_blend} & {out_desktop}")
    report["roblox"] = {
        "fbx": "roblox/AutoBayCustomsMiami.fbx",
        "glb": "roblox/AutoBayCustomsMiami.glb",
        "manifest": "roblox/AutoBayCustomsMiami.manifest.json",
        "setup_luau": "roblox/AutoBayCustomsMiami.studio_setup.luau",
        "total_tris": rbx_res["data"]["totalTris"],
        "parts": len(rbx_res["data"]["parts"]),
        "sockets": len(rbx_res["data"]["sockets"]),
        "hinges": len(rbx_res["data"].get("hinges", [])),
        "bay_doors": len(rbx_res["data"].get("bay_doors", [])),
    }

    if os.path.isfile(packed_proc_blend):
        try:
            os.remove(packed_proc_blend)
        except OSError:
            pass

    rep_path = os.path.join(THIS_DIR, "variants_and_lods_report.json")
    with open(rep_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
    core.log(f"[Stage5-6] COMPLETE! Report written to {rep_path}")
    return 0


def compose_sheets() -> None:
    from PIL import Image, ImageDraw, ImageFont

    rep_path = os.path.join(THIS_DIR, "variants_and_lods_report.json")
    with open(rep_path, encoding="utf-8") as fh:
        rep = json.load(fh)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 24)
    except OSError:
        font = ImageFont.load_default()

    pad, hdr = 16, 44
    if rep.get("generate_variants", False):
        cw, ch = 960, 480
        v_sheet = Image.new("RGB", (cw * 2 + pad * 3, (ch + hdr) * 2 + pad * 3), (18, 20, 24))
        vd = ImageDraw.Draw(v_sheet)
        for idx, vspec in enumerate(VARIANTS):
            r, c = divmod(idx, 2)
            x0 = pad + c * (cw + pad)
            y0 = pad + r * (ch + hdr + pad)
            vd.text((x0, y0 + 8), vspec["label"], fill=(240, 244, 248), font=font)
            p = os.path.join(RENDERS_DIR, f"variant_{vspec['slug']}.png")
            if os.path.isfile(p):
                v_sheet.paste(Image.open(p).convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS), (x0, y0 + hdr))
        v_out = os.path.join(RENDERS_DIR, "variants_lineup.png")
        v_sheet.save(v_out)
        print(f"[Sheets] Composed {v_out}")
    else:
        print("[Sheets] generate_variants=False -> skipped variants_lineup.png")

    if rep.get("generate_lods", False):
        lw, lh = 960, 540
        l_sheet = Image.new("RGB", (lw * 2 + pad * 3, (lh + hdr) * 2 + pad * 3), (18, 20, 24))
        ld = ImageDraw.Draw(l_sheet)
        lod0_tris = max(1, rep["lods"]["LOD0"]["tris"])
        for idx, lname in enumerate(("LOD0", "LOD1", "LOD2", "LOD3")):
            r, c = divmod(idx, 2)
            x0 = pad + c * (lw + pad)
            y0 = pad + r * (lh + hdr + pad)
            info = rep["lods"][lname]
            pct = 100.0 * info["tris"] / lod0_tris
            ld.text((x0, y0 + 8), f"{lname}  —  {info['tris']:,} tris ({pct:.1f}%)  |  {info['parts']} parts", fill=(122, 238, 186), font=font)
            p = os.path.join(RENDERS_DIR, f"lod_panel_{lname}.png")
            if os.path.isfile(p):
                l_sheet.paste(Image.open(p).convert("RGB").resize((lw, lh), Image.Resampling.LANCZOS), (x0, y0 + hdr))
        l_out = os.path.join(RENDERS_DIR, "lod_comparison_sheet.png")
        l_sheet.save(l_out)
        print(f"[Sheets] Composed {l_out}")
    else:
        print("[Sheets] generate_lods=False -> skipped lod_comparison_sheet.png")


if __name__ == "__main__":
    if "--compose-sheets" in sys.argv:
        compose_sheets()
        raise SystemExit(0)
    raise SystemExit(main())
