r"""Velum Forge v3.0 Stage 5 & 6 Pipeline — Cycles GPU (`OPTIX`) Dedicated 2048x2048 PBR Baking,
Clean LOD0 Single-Finish Export & Project Americas 4.0x World-Anchored Staging `.blend` Generator
for ZAP Flagship Store (Collins Ave & 7th Street, Vice City).

Run via `vforge bake`:
    .venv\Scripts\vforge.exe bake assets\zap_flagship_store\bake_and_sync.py --cooldown 0.6
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TEX_DIR = os.path.join(THIS_DIR, "textures")
RBX_DIR = os.path.join(THIS_DIR, "roblox")
RENDERS_DIR = os.path.join(THIS_DIR, "renders")
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import bake, core, export as vf_export, gameready  # noqa: E402
import build_zap_store as builder  # noqa: E402
import scene_constants as sc_const  # noqa: E402

VAR_SLUG = "zap_vice_flagship"

ATLAS_ORDER: list[str] = [
    "hero",
    "roof_deck",
    "hero_trim",
    "windows",
    "doors",
    "signage",
    "rooftop_hvac",
    "int_floor_sales",
    "int_floor_back",
    "int_floor",
    "int_arch",
    "staircase",
    "guardrails",
    "ceiling_mep",
    "lighting",
    "lighting_track",
    "jetcar_hero",
    "sneaker_wall",
    "sneakers",
    "benches",
    "apparel_fixtures",
    "mannequins",
    "apparel_stock",
    "cashwrap",
    "studio_gear",
    "studio_acoustics",
    "office_hero",
    "fitting_rooms",
    "stockroom",
]

INSTANCED_SETS: set[str] = {
    "rooftop_hvac",
    "hero_trim",
    "staircase",
    "lighting",
    "sneakers",
    "benches",
    "apparel_fixtures",
    "mannequins",
    "apparel_stock",
    "stockroom",
}

GLASS_MAT_NAMES: set[str] = {"ZAP_Glass_Clear", "ZAP_Glass_Studio", "ZAP_Acrylic_Clear"}

PRESERVED_LABEL_SPECS: dict[str, dict] = {
    "ZAP_Mural_Sunburst": {"set_name": "mural_sunburst", "src_file": "mural_miami_sunburst.png", "res": 2048, "rough": 0.72, "metallic": 0.00, "spec_ior": 0.10, "emission": 0.0},
    "ZAP_JetCar_Livery": {"set_name": "jetcar_livery", "src_file": "jetcar_livery.png", "res": 2048, "rough": 0.12, "metallic": 0.56, "spec_ior": 0.65, "emission": 0.0},
    "ZAP_Shoebox_Atlas": {"set_name": "shoebox_atlas", "src_file": "zap_shoebox_atlas.png", "res": 2048, "rough": 0.52, "metallic": 0.00, "spec_ior": 0.18, "emission": 0.0},
    "ZAP_Apparel_Atlas": {"set_name": "apparel_atlas", "src_file": "zap_apparel_atlas.png", "res": 2048, "rough": 0.84, "metallic": 0.00, "spec_ior": 0.07, "emission": 0.0},
    "ZAP_Screen_Campaign": {"set_name": "screen_campaign", "src_file": "screen_campaign_wide.png", "res": 1024, "rough": 0.20, "metallic": 0.02, "spec_ior": 0.35, "emission": 0.45},
    "ZAP_Screen_Totem": {"set_name": "screen_totem", "src_file": "screen_totem_vertical.png", "res": 1024, "rough": 0.20, "metallic": 0.02, "spec_ior": 0.35, "emission": 0.45},
    "ZAP_Screen_Cashwrap": {"set_name": "screen_cashwrap", "src_file": "screen_cashwrap_promo.png", "res": 1024, "rough": 0.20, "metallic": 0.02, "spec_ior": 0.35, "emission": 0.45},
    "ZAP_Screen_POS": {"set_name": "screen_pos", "src_file": "screen_pos.png", "res": 512, "rough": 0.22, "metallic": 0.02, "spec_ior": 0.30, "emission": 0.40},
    "ZAP_Screen_DAW": {"set_name": "screen_daw", "src_file": "screen_studio_daw.png", "res": 1024, "rough": 0.20, "metallic": 0.02, "spec_ior": 0.32, "emission": 0.45},
    "ZAP_Sign_Tees": {"set_name": "sign_tees", "src_file": "sign_graphic_tees.png", "res": 1024, "rough": 0.48, "metallic": 0.00, "spec_ior": 0.14, "emission": 0.0},
    "ZAP_Sign_Bench": {"set_name": "sign_bench", "src_file": "sign_bench_plaque.png", "res": 512, "rough": 0.42, "metallic": 0.24, "spec_ior": 0.22, "emission": 0.0},
    "ZAP_Sign_FacadeSub": {"set_name": "sign_facade_sub", "src_file": "sign_facade_sub.png", "res": 1024, "rough": 0.38, "metallic": 0.00, "spec_ior": 0.20, "emission": 0.0},
    "ZAP_Art_Portrait": {"set_name": "art_portrait", "src_file": "art_office_portrait.png", "res": 1024, "rough": 0.58, "metallic": 0.00, "spec_ior": 0.10, "emission": 0.0},
    "ZAP_Art_Platinum": {"set_name": "art_platinum", "src_file": "art_platinum_plaque.png", "res": 1024, "rough": 0.24, "metallic": 0.30, "spec_ior": 0.32, "emission": 0.0},
}
PRESERVED_MAT_NAMES: set[str] = set(PRESERVED_LABEL_SPECS.keys())


def _is_pure_glass(ob: bpy.types.Object) -> bool:
    if str(ob.get("sc_role") or "").lower() == "glass":
        return True
    ms = [s.material for s in ob.material_slots if s.material is not None]
    return bool(ms) and all(m.name in GLASS_MAT_NAMES for m in ms)


def _is_neon(ob: bpy.types.Object) -> bool:
    return bool(ob.get("vf_is_bulb")) or str(ob.get("sc_role") or "").lower() == "neon"


def _is_preserved_label_obj(ob: bpy.types.Object) -> bool:
    ms = [s.material for s in ob.material_slots if s.material is not None]
    return bool(ms) and all(m.name in PRESERVED_MAT_NAMES for m in ms)


def _unique_reps(objs: list[bpy.types.Object]) -> list[bpy.types.Object]:
    reps: list[bpy.types.Object] = []
    seen: set[int] = set()
    for ob in objs:
        if ob.data is not None and ob.data.as_pointer() not in seen:
            seen.add(ob.data.as_pointer())
            reps.append(ob)
    return reps


def _make_baked_mat(
    name: str,
    tex_paths: dict[str, str],
    *,
    spec_ior: float = 0.24,
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    old = bpy.data.materials.get(name)
    if old is not None:
        bpy.data.materials.remove(old)
    mat = bpy.data.materials.new(name)
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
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
    if emission_strength > 0.0 and "Emission Color" in bsdf.inputs and "Emission Strength" in bsdf.inputs:
        nt.links.new(t_col.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = float(emission_strength)

    nm = nt.nodes.new("ShaderNodeNormalMap")
    nm.inputs["Strength"].default_value = 0.85
    nt.links.new(t_norm.outputs["Color"], nm.inputs["Color"])
    nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    mat["sc_role"] = "solid"
    return mat


def _build_preserved_sets() -> tuple[dict[str, bpy.types.Material], dict[str, dict[str, str]]]:
    os.makedirs(TEX_DIR, exist_ok=True)
    mats_by_orig: dict[str, bpy.types.Material] = {}
    paths_by_set: dict[str, dict[str, str]] = {}
    for orig_name, cfg in PRESERVED_LABEL_SPECS.items():
        sname = str(cfg["set_name"])
        src_p = os.path.join(sc_const.TEX_SRC_DIR, str(cfg["src_file"]))
        res = int(cfg["res"])
        rough = float(cfg["rough"])
        met = float(cfg["metallic"])
        prefix = f"T_ZAP_{VAR_SLUG}_{sname}"
        col_p = os.path.join(TEX_DIR, f"{prefix}_Color.png")
        shutil.copy2(src_p, col_p)
        # Compact 16x16 uniform non-color maps (lightweight & Roblox SurfaceAppearance compliant!)
        r_nc = 16
        norm_arr = np.empty((r_nc, r_nc, 4), dtype=np.float32)
        norm_arr[..., 0] = 0.5
        norm_arr[..., 1] = 0.5
        norm_arr[..., 2] = 1.0
        norm_arr[..., 3] = 1.0
        rgh_arr = np.full((r_nc, r_nc, 4), rough, dtype=np.float32)
        rgh_arr[..., 3] = 1.0
        met_arr = np.full((r_nc, r_nc, 4), met, dtype=np.float32)
        met_arr[..., 3] = 1.0
        ao_arr = np.full((r_nc, r_nc, 4), 0.96, dtype=np.float32)
        ao_arr[..., 3] = 1.0
        orm_arr = np.ones((r_nc, r_nc, 4), dtype=np.float32)
        orm_arr[..., 0] = 0.96
        orm_arr[..., 1] = rough
        orm_arr[..., 2] = met
        out = {"Color": col_p}
        for key, arr in (("Normal", norm_arr), ("Roughness", rgh_arr), ("Metalness", met_arr), ("AO", ao_arr), ("ORM", orm_arr)):
            p = os.path.join(TEX_DIR, f"{prefix}_{key}.png")
            bake.save_png_8bit(arr, p, "Non-Color")
            out[key] = p
        mats_by_orig[orig_name] = _make_baked_mat(
            f"M_ZAP_{sname}_Baked",
            out,
            spec_ior=float(cfg["spec_ior"]),
            emission_strength=float(cfg.get("emission", 0.0)),
        )
        paths_by_set[sname] = out
    return mats_by_orig, paths_by_set


def _prepare_set_uvs(reps: list[bpy.types.Object]) -> None:
    core.ensure_object_mode()
    # Split edges at material boundaries & cross-section rail cuts so smart_project never bleeds materials
    # or collapses 13 m thin-strip rails into needle islands (`reweld_and_clamp_uvs` re-welds 3D verts below!)
    rail_split_names = {
        "ZAP_TrackLight_Grid", "ZAP_Mezzanine_Guardrail_W", "ZAP_Mezzanine_Guardrail_E",
        "ZAP_Parapet_Coping", "ZAP_Exterior_Plinth",
    }
    for ob in reps:
        me = ob.data
        uv_m = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
        me.uv_layers.active = uv_m
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.normal_update()
        split_es = {e for e in bm.edges if len({f.material_index for f in e.link_faces}) > 1}
        if ob.name in rail_split_names:
            # Split cross-section bisect rings separating collinear rail quads (`< 12 cm` ring edges between coplanar quads)
            for e in bm.edges:
                if len(e.link_faces) == 2 and e.calc_length() < 0.12:
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    if f0.normal.dot(f1.normal) > 0.995:
                        split_es.add(e)
        if "Rear_Vent" in ob.name or "Hardware" in ob.name:
            # Split crease edges >= 40 deg on louvers & door hardware so smart_project never overlaps blades/cylinders!
            cos_40 = math.cos(math.radians(40.0))
            for e in bm.edges:
                if len(e.link_faces) == 2 and e.link_faces[0].normal.dot(e.link_faces[1].normal) < cos_40:
                    split_es.add(e)
        if split_es:
            bmesh.ops.split_edges(bm, edges=list(split_es))
        bm.to_mesh(me)
        bm.free()

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in reps:
        o.select_set(True)
    bpy.context.view_layer.objects.active = reps[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    has_door_hw = any("Hardware" in o.name for o in reps)
    ang_lim = math.radians(32.0) if has_door_hw else math.radians(58.0)
    bpy.ops.uv.smart_project(angle_limit=ang_lim, island_margin=0.004, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.004)
    bpy.ops.uv.seams_from_islands()
    bpy.ops.object.mode_set(mode="OBJECT")
    for o in reps:
        o.select_set(False)
    bake.reweld_and_clamp_uvs(reps, margin=0.001, weld_dist=1e-6)
    # Zero-UV safety guard: guarantee NO face anywhere collapses to ua < 1e-8 after packing/clamping!
    for ob in reps:
        me = ob.data
        if not me.uv_layers:
            continue
        bm = bmesh.new()
        bm.from_mesh(me)
        uv_lay = bm.loops.layers.uv.active
        fixed_any = False
        if uv_lay is not None:
            for f in bm.faces:
                uvs = [lp[uv_lay].uv for lp in f.loops]
                if len(uvs) < 3:
                    continue
                ua = 0.0
                for i in range(1, len(uvs) - 1):
                    ua += 0.5 * abs((uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y) - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y))
                if ua < 1e-8:
                    cx = max(0.004, min(0.996, sum(u.x for u in uvs) / len(uvs)))
                    cy = max(0.004, min(0.996, sum(u.y for u in uvs) / len(uvs)))
                    r_u = 0.0015
                    for k, lp in enumerate(f.loops):
                        ang = math.tau * k / len(f.loops)
                        lp[uv_lay].uv = (cx + r_u * math.cos(ang), cy + r_u * math.sin(ang))
                    fixed_any = True
        if fixed_any:
            bm.to_mesh(me)
            me.update()
        bm.free()


def _override_emit_socket(objs: list[bpy.types.Object], sock_name: str):
    saved = []
    seen = set()
    for ob in objs:
        for slot in ob.material_slots:
            mat = slot.material
            if mat is None or mat in seen or not mat.node_tree:
                continue
            seen.add(mat)
            nt = mat.node_tree
            out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
            bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if out is None or bsdf is None:
                continue
            orig_links = [(l.from_socket, l.to_socket) for l in out.inputs["Surface"].links]
            for l in list(out.inputs["Surface"].links):
                nt.links.remove(l)
            em = nt.nodes.new("ShaderNodeEmission")
            em.inputs["Strength"].default_value = 1.0
            sock = bsdf.inputs.get(sock_name)
            if sock is not None and sock.is_linked:
                nt.links.new(sock.links[0].from_socket, em.inputs["Color"])
            elif sock is not None:
                val = sock.default_value
                if isinstance(val, (int, float)):
                    em.inputs["Color"].default_value = (float(val), float(val), float(val), 1.0)
                else:
                    em.inputs["Color"].default_value = tuple(val)
            nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
            saved.append((nt, out, em, orig_links))
    return saved


def _restore_emit_override(saved) -> None:
    for nt, out, em, orig_links in saved:
        for l in list(out.inputs["Surface"].links):
            nt.links.remove(l)
        nt.nodes.remove(em)
        for f_s, t_s in orig_links:
            nt.links.new(f_s, t_s)


def _run_bake_pass(sc: bpy.types.Scene, reps: list[bpy.types.Object], bake_type: str, res: int, samples: int, margin: int) -> np.ndarray:
    img = bpy.data.images.new(f"__vf_zap_bk_{bake_type}", width=res, height=res, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    created_nodes = []
    seen_mats = set()
    for ob in reps:
        for slot in ob.material_slots:
            mat = slot.material
            if mat is None or mat in seen_mats or not mat.node_tree:
                continue
            seen_mats.add(mat)
            nt = mat.node_tree
            node = nt.nodes.new("ShaderNodeTexImage")
            node.image = img
            for n in nt.nodes:
                n.select = False
            node.select = True
            nt.nodes.active = node
            created_nodes.append((nt, node))
    try:
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in reps:
            o.select_set(True)
        bpy.context.view_layer.objects.active = reps[0]
        sc.cycles.samples = samples
        sc.cycles.use_denoising = False
        sc.render.bake.margin = margin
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
        for nt, node in created_nodes:
            try:
                nt.nodes.remove(node)
            except Exception:
                pass
        bpy.data.images.remove(img)
        for o in reps:
            o.select_set(False)
    return arr


def _make_joined_bake_proxy(sc: bpy.types.Scene, reps: list[bpy.types.Object], name: str) -> bpy.types.Object:
    """Combine `len(reps) > 1` objects into a single temporary world-space mesh preserving exact `UVMap`,
    material slots, and split normals so Cycles runs 5 GPU passes instead of `5 * N`!
    """
    core.ensure_object_mode()
    dups: list[bpy.types.Object] = []
    for ob in reps:
        d = ob.copy()
        d.data = ob.data.copy()
        d.parent = None
        d.matrix_world = ob.matrix_world.copy()
        sc.collection.objects.link(d)
        dups.append(d)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for d in dups:
        d.select_set(True)
    bpy.context.view_layer.objects.active = dups[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if len(dups) > 1:
        bpy.ops.object.join()
    proxy = bpy.context.view_layer.objects.active
    proxy.name = f"__vf_proxy_{name}"
    proxy.data.name = f"__vf_proxy_{name}_me"
    if "UVMap" in proxy.data.uv_layers:
        uv = proxy.data.uv_layers["UVMap"]
        proxy.data.uv_layers.active = uv
        proxy.data.uv_layers.active_render = uv
    proxy.select_set(False)
    return proxy


def _bake_atlas(sc: bpy.types.Scene, objs: list[bpy.types.Object], atlas_name: str, *, res: int = 2048, isolate_for_ao: bool = False) -> dict[str, str]:
    os.makedirs(TEX_DIR, exist_ok=True)
    reps = _unique_reps(objs)
    prefix = f"T_ZAP_{VAR_SLUG}_{atlas_name}"
    rep_set = set(reps)

    proxy = _make_joined_bake_proxy(sc, reps, atlas_name) if len(reps) > 1 else None
    bake_targets = [proxy] if proxy is not None else reps
    target_set = set(bake_targets)

    # Always hide all non-target meshes for the 4 deterministic surface shader passes (EMIT/NORMAL/ROUGHNESS)
    # AND keep original `reps` hidden while `proxy` bakes AO (zero proxy-vs-original self-occlusion!).
    saved_hide_all = []
    for o in bpy.data.objects:
        if o.type == "MESH" and o not in target_set:
            saved_hide_all.append((o, o.hide_render))
            o.hide_render = True
    try:
        saved_bc = _override_emit_socket(bake_targets, "Base Color")
        try:
            bc_lin = _run_bake_pass(sc, bake_targets, "EMIT", res, samples=1, margin=4)
        finally:
            _restore_emit_override(saved_bc)
        norm_arr = _run_bake_pass(sc, bake_targets, "NORMAL", res, samples=1, margin=4)
        rough_arr = _run_bake_pass(sc, bake_targets, "ROUGHNESS", res, samples=1, margin=4)
        saved_met = _override_emit_socket(bake_targets, "Metallic")
        try:
            met_arr = _run_bake_pass(sc, bake_targets, "EMIT", res, samples=1, margin=4)
        finally:
            _restore_emit_override(saved_met)

        # For AO: restore non-stock occluders only when `isolate_for_ao=False` (NEVER unhide `rep_set` if using proxy!)
        if not isolate_for_ao:
            for o, prev in saved_hide_all:
                if proxy is not None and o in rep_set:
                    continue
                nm = o.name
                if not any(t in nm for t in ("_Sneaker_", "ZAP_StockBox_", "_Tee_", "_Stack_")):
                    o.hide_render = prev
        ao_arr = _run_bake_pass(sc, bake_targets, "AO", res, samples=8, margin=4)
    finally:
        for o, prev in saved_hide_all:
            o.hide_render = prev
        if proxy is not None:
            p_me = proxy.data
            bpy.data.objects.remove(proxy, do_unlink=True)
            if p_me is not None and p_me.users == 0:
                bpy.data.meshes.remove(p_me)
    bake.cooldown(0.25)

    orm_arr = np.ones((res, res, 4), dtype=np.float32)
    orm_arr[..., 0] = ao_arr[..., 0]
    orm_arr[..., 1] = rough_arr[..., 0]
    orm_arr[..., 2] = met_arr[..., 0]

    ao_fac = 0.80 + 0.20 * np.clip(ao_arr[..., :3], 0.0, 1.0)
    col_comp = np.ones((res, res, 4), dtype=np.float32)
    col_comp[..., :3] = bake.lin_arr_to_srgb(bc_lin[..., :3] * ao_fac)

    out: dict[str, str] = {}
    col_p = os.path.join(TEX_DIR, f"{prefix}_Color.png")
    bake.save_png_8bit(col_comp, col_p, "sRGB")
    out["Color"] = col_p
    for key, arr in (("Normal", norm_arr), ("Roughness", rough_arr), ("Metalness", met_arr), ("AO", ao_arr), ("ORM", orm_arr)):
        p = os.path.join(TEX_DIR, f"{prefix}_{key}.png")
        bake.save_png_8bit(arr, p, "Non-Color")
        out[key] = p
    core.log(f"[Bake] Finished {prefix} ({res}x{res}, reps={len(reps)}, isolated={isolate_for_ao})")
    sys.stdout.flush()
    return out


def main() -> int:
    ctx = bake.resolve_bake_context(THIS_DIR, builder_module=builder, argv=sys.argv)
    eff_tier = (os.environ.get("VELUM_DETAIL_TIER") or "").strip().lower() or getattr(ctx, "detail_tier", None) or "high"
    col, meshes = builder.build_all(clear_scene=True, detail_tier=eff_tier)
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)

    preserved_mats, all_texture_sets = _build_preserved_sets()

    baked_mats_by_set: dict[str, bpy.types.Material] = {}
    for orig_name, cfg in PRESERVED_LABEL_SPECS.items():
        if orig_name in preserved_mats:
            baked_mats_by_set[str(cfg["set_name"])] = preserved_mats[orig_name]

    # Re-assign preserved 2K graphic/mural/livery/packaging objects cleanly (promote GraphicUV -> UVMap!)
    # Track mesh pointers in `processed_label_set` so ALL instances of shared preserved meshes stay preserved!
    bake_candidates: list[bpy.types.Object] = []
    processed_label_set: dict[int, str] = {}
    obj_to_set: dict[str, str] = {}
    for ob in meshes:
        if _is_neon(ob) or _is_pure_glass(ob):
            continue
        ptr = ob.data.as_pointer()
        if ptr in processed_label_set:
            sname = processed_label_set[ptr]
            obj_to_set[ob.name] = sname
            ob["vf_asset_set"] = sname
            continue
        if _is_preserved_label_obj(ob):
            orig_m = ob.material_slots[0].material
            sname = str(PRESERVED_LABEL_SPECS[orig_m.name]["set_name"])
            processed_label_set[ptr] = sname
            obj_to_set[ob.name] = sname
            ob["vf_asset_set"] = sname
            if orig_m is not None and orig_m.name in preserved_mats:
                ob.data.materials.clear()
                ob.data.materials.append(preserved_mats[orig_m.name])
            # Promote upright GraphicUV -> UVMap so baked single-UV shader maps murals/screens/signs 1:1!
            if "GraphicUV" in ob.data.uv_layers:
                if "UVMap" in ob.data.uv_layers:
                    ob.data.uv_layers.remove(ob.data.uv_layers["UVMap"])
                gr = ob.data.uv_layers["GraphicUV"]
                gr.name = "UVMap"
                ob.data.uv_layers.active = gr
                ob.data.uv_layers.active_render = gr
            continue
        bake_candidates.append(ob)

    # Group by vf_asset_set & auto-rebalance for >= 80 px/m texel density
    raw_groups: dict[str, list[bpy.types.Object]] = {}
    for ob in bake_candidates:
        aset = str(ob.get("vf_asset_set") or "hero")
        if aset == "mural_hero":
            aset = "signage"  # Merge thin mural frame backing into signage atlas
        raw_groups.setdefault(aset, []).append(ob)

    ordered_groups: dict[str, list[bpy.types.Object]] = {}
    for k in ATLAS_ORDER:
        if k in raw_groups:
            ordered_groups[k] = raw_groups[k]
    for k, v in raw_groups.items():
        if k not in ordered_groups:
            ordered_groups[k] = v

    groups = bake.rebalance_atlas_groups_by_texel_density(ordered_groups, res=ctx.bake_res, min_px_per_m=80.0)
    core.log(f"[Bake] Planned {len(groups)} 2K PBR atlases: {list(groups.keys())}")
    sys.stdout.flush()

    reuse_tex = (
        "--reuse-baked-textures" in sys.argv
        or os.environ.get("VELUM_REUSE_BAKED_TEXTURES", "").strip().lower() in ("1", "true", "yes")
        or os.environ.get("VELUM_REUSE_BAKED_MAPS", "").strip().lower() in ("1", "true", "yes")
    )
    if os.environ.get("VELUM_REUSE_BAKED_MAPS", "").strip().lower() in ("0", "false", "no"):
        reuse_tex = False
    for aset, objs in groups.items():
        reps = _unique_reps(objs)
        if not reps:
            continue
        _prepare_set_uvs(reps)
        prefix = f"T_ZAP_{VAR_SLUG}_{aset}"
        cached = {
            k: os.path.join(TEX_DIR, f"{prefix}_{k}.png")
            for k in ("Color", "Normal", "Roughness", "Metalness", "AO", "ORM")
        }
        if reuse_tex and all(os.path.isfile(p) and os.path.getsize(p) > 0 for p in cached.values()):
            paths = cached
            core.log(f"[Bake] Reusing fresh 2K atlas {prefix} (reps={len(reps)})")
        else:
            base_set = aset.split("_")[0] if aset not in INSTANCED_SETS else aset
            iso = (aset in INSTANCED_SETS) or (base_set in INSTANCED_SETS)
            paths = _bake_atlas(sc, objs, aset, res=ctx.bake_res, isolate_for_ao=iso)
        all_texture_sets[aset] = paths
        bmat = _make_baked_mat(f"M_ZAP_{aset}_Baked", paths)
        baked_mats_by_set[aset] = bmat
        for o in objs:
            obj_to_set[o.name] = aset
            o["vf_asset_set"] = aset
        for rep in reps:
            rep.data.materials.clear()
            rep.data.materials.append(bmat)
            if "GraphicUV" in rep.data.uv_layers and "UVMap" in rep.data.uv_layers:
                rep.data.uv_layers.remove(rep.data.uv_layers["GraphicUV"])

    # Clean LOD0 1:1m GLB + Roblox Export Bundle (strictly <20k tris per part, 10 usable hinged doors!)
    os.makedirs(RBX_DIR, exist_ok=True)
    glb_path = os.path.join(THIS_DIR, "zap_flagship_store.glb")
    vf_export.export_animated_glb(glb_path, list(meshes), export_animations=True, export_skins=False)

    hinges_list = json.loads(bpy.context.scene.get("vf_door_hinges_json", "[]") or "[]")
    rbx_parts = []
    for ob in meshes:
        if ob.type != "MESH" or bool(ob.get("vf_no_export")) or bool(ob.get("vf_ignore_qa")):
            continue
        spec = {
            "name": ob.name,
            "objects": [ob],
            "role": str(ob.get("sc_role") or "solid"),
        }
        if ob.name in obj_to_set:
            spec["texture_set"] = obj_to_set[ob.name]
        rbx_parts.append(spec)

    vf_export.export_roblox(
        "ZAP_Flagship_Store",
        RBX_DIR,
        rbx_parts,
        source_collection=col,
        reference="ZAP_Shell",
        primary=None,
        hinges=hinges_list,
        prebaked_texture_sets=all_texture_sets,
        prebaked_materials_by_set=baked_mats_by_set,
        max_tris=gameready.ROBLOX_MAX_TRIS_PER_MESH,
        target_studs_per_meter=core.ARCH_STUDS_PER_METER,
        export_animations=False,
    )

    # Save 4.0x Project Americas master `.blend` at local origin
    core.scale_scene_uniform(core.ARCH_SCALE)
    blend_path = os.path.join(THIS_DIR, "zap_flagship_store.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)

    # Also write world-anchored staging `.blend` positioned at exact `Project Americas10.blend` ZAP origin!
    # Shift all objects in `ZAP` collection cleanly by `PA_WORLD_ORIGIN_BU` (preserving shared instanced meshes!)
    ox, oy, oz = sc_const.PA_WORLD_ORIGIN_BU
    for ob in col.all_objects:
        if ob.parent is None:
            ob.location = Vector((ob.location.x + ox, ob.location.y + oy, ob.location.z + oz))
    bpy.context.view_layer.update()

    # Keep only `ZAP` collection in compact staging `.blend` for fast clean `bpy.data.libraries.load`!
    staging_path = os.path.join(THIS_DIR, "zap_for_project_americas.blend")
    bpy.data.libraries.write(staging_path, {col}, path_remap="ABSOLUTE", compress=True)
    core.log(f"[Sync] Wrote world-anchored Project Americas staging blend -> {staging_path}")

    bake.build_bake_report(
        ctx,
        textures=all_texture_sets,
        export={"glb": glb_path, "blend": blend_path, "staging_blend": staging_path, "roblox_dir": RBX_DIR},
        out_path=os.path.join(THIS_DIR, "bake_report.json"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
