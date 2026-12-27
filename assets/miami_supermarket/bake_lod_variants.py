r"""Velum Forge v1.3 Stage 5 & 6 Pipeline — Cycles GPU (`OPTIX`) Dedicated 2048x2048 PBR Baking,
Opt-In Variants (`--variants` / `generate_variants`) & Opt-In LODs (`--lods` / `generate_lods`),
Animated Armature/Action Preservation (`export_animations=True`), Roblox Bundle & Desktop Sync
for Sol Market — Miami Neighborhood Supermarket & Convenience Store.

Engineering Guarantees:
  1. Honors `asset_spec.json` + `VELUM_GENERATE_VARIANTS` / `VELUM_GENERATE_LODS` + CLI flags:
     - `generate_variants=False` (default): bakes ONLY 1 primary finish (`miami_sol_classic`, skips alternate palettes & lineup sheet).
     - `generate_lods=False` (default): exports `LOD0` only (skips `LOD1`–`LOD3` decimation & LOD comparison sheet).
  2. Dedicated Zero-Bleed `2048x2048` 6-Map PBR Texture Sets (`Color` sRGB + `Normal`, `Roughness`, `Metalness`, `AO`, `ORM`).
  3. Separate Emissive Neon & Bulb Objects (`sc_role="neon"`, `vf_is_bulb=True`) EXCLUDED from PBR baking!
  4. Transparent Architectural & Cooler Glass (`SM_Glass_Clear`, `SM_Glass_Cooler`) preserved intact!
  5. Dual-UV `GraphicUV` continuous island preservation across all 17 bilingual signs, posters, coolers, deli menu, aisle markers & POS!
  6. Skinned Armature Weight Preservation: never destroys vertex groups on animated sectional `Loading_Bay_Door_Frame` / `*_Glass`!
  7. Saves clean 4x Project Americas master `.blend` (`0 _src` suffixes), 1:1m `.glb`, Roblox bundle & Desktop showcase sync!

Run via `vforge bake`:
    .venv\Scripts\vforge.exe bake examples\miami_supermarket\bake_lod_variants.py --cooldown 0.6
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

    ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
    ENGINE_CAD = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "cad"))
    for _p in (THIS_DIR, ENGINE_BLENDER, ENGINE_CAD):
        if _p not in sys.path:
            sys.path.insert(0, _p)

    import cad_bridge  # noqa: E402
    from vflib import arch, bake, core, doors, export as vf_export, gameready  # noqa: E402
    import build_miami_supermarket as builder  # noqa: E402
    import render_macro_qa as macro_qa  # noqa: E402
    import scene_constants as sc_const  # noqa: E402

# Deterministic ordered list of 13 dedicated 2048x2048 PBR texture sets (+ dedicated 2K product_labels atlas!)
ATLAS_ORDER: list[str] = [
    "hero",
    "signage",
    "bay_doors",
    "rooftop_hvac",
    "int_arch",
    "deli_tile",
    "lighting",
    "checkouts",
    "gondolas",
    "coolers",
    "produce_deli",
    "stockroom",
    "cad_hardware",
]

# Sets using shared linked Mesh datablocks or clean self-contained cabinets -> isolate_for_ao=True (ZERO neighbor shadows!)
INSTANCED_SETS: set[str] = {
    "rooftop_hvac",
    "checkouts",
    "gondolas",
    "coolers",
    "produce_deli",
    "stockroom",
    "cad_hardware",
}

GLASS_MAT_NAMES: set[str] = {"SM_Glass_Clear", "SM_Glass_Cooler"}

# Dedicated razor-sharp pre-authored 2K/1K printed label & dial PBR sets preserved through baking (`GraphicUV -> UVMap`)!
PRESERVED_LABEL_SPECS: dict[str, dict] = {
    "SM_Product_Labels": {
        "set_name": "product_labels",
        "src_file": "product_labels_atlas.png",
        "res": 2048,
        "rough": 0.34,
        "metallic": 0.02,
        "spec_ior": 0.28,
    },
    "SM_Deli_Packaging": {
        "set_name": "deli_packaging",
        "src_file": "deli_packaging_atlas.png",
        "res": 2048,
        "rough": 0.46,
        "metallic": 0.01,
        "spec_ior": 0.22,
    },
    "SM_Shipping_Carton": {
        "set_name": "shipping_carton",
        "src_file": "shipping_carton_atlas.png",
        "res": 2048,
        "rough": 0.78,
        "metallic": 0.00,
        "spec_ior": 0.14,
    },
    "SM_Produce_Scale_Dial": {
        "set_name": "produce_scale_dial",
        "src_file": "produce_scale_dial.png",
        "res": 1024,
        "rough": 0.18,
        "metallic": 0.02,
        "spec_ior": 0.48,
    },
}
PRESERVED_LABEL_MAT_NAMES: set[str] = set(PRESERVED_LABEL_SPECS.keys())
PRESERVED_ATLAS_NAMES: set[str] = {str(v["set_name"]) for v in PRESERVED_LABEL_SPECS.values()}

# All 17 bilingual Dual-UV (`GraphicUV`) signage, poster, cooler, menu, aisle-marker & POS materials
CONTINUOUS_GRAPHIC_MATS: dict[str, tuple[float, float]] = {
    "SM_Sign_Marquee": (3.60, 1.05),
    "SM_Sign_FasciaL": (2.30, 0.48),
    "SM_Sign_FasciaR": (2.30, 0.48),
    "SM_Poster_Produce": (0.95, 1.32),
    "SM_Poster_Cafe": (0.95, 1.32),
    "SM_Poster_Drinks": (0.95, 1.32),
    "SM_Poster_Lotto": (0.95, 1.32),
    "SM_Sign_IceBox": (1.50, 0.56),
    "SM_Sign_Vending": (0.95, 1.45),
    "SM_Sign_Receiving": (1.05, 0.65),
    "SM_Sign_DeliMenu": (2.60, 1.06),
    "SM_Sign_CoolerDrinks": (3.40, 0.42),
    "SM_Sign_CoolerDairy": (3.80, 0.42),
    "SM_Sign_Aisle1": (1.60, 0.52),
    "SM_Sign_Aisle2": (1.60, 0.52),
    "SM_Sign_Aisle3": (1.60, 0.52),
    "SM_Screen_POS": (1.10, 0.78),
}

VARIANTS: list[dict] = [
    {
        "slug": "miami_sol_classic",
        "label": "1. Sol Market Classic Sand & Emerald",
        "palette": {},
        "lighting": "midday",
        "re_bake_atlases": tuple(ATLAS_ORDER),
    },
    {
        "slug": "little_havana_terracotta",
        "label": "2. Little Havana Warm Terracotta",
        "palette": {
            "stucco_a": "#EED6BE",
            "stucco_b": "#DFC4A8",
            "emerald_a": "#A43222",
            "emerald_b": "#7E2216",
            "terracotta_a": "#146B56",
            "terracotta_b": "#0D4E3E",
        },
        "lighting": "midday",
        "re_bake_atlases": ("hero", "signage"),
    },
    {
        "slug": "coral_gables_limestone",
        "label": "3. Coral Gables Limestone & Navy",
        "palette": {
            "stucco_a": "#ECE8DF",
            "stucco_b": "#DDD8CD",
            "emerald_a": "#1B3F66",
            "emerald_b": "#122B47",
            "terracotta_a": "#D48824",
            "terracotta_b": "#B06E18",
        },
        "lighting": "midday",
        "re_bake_atlases": ("hero", "signage"),
    },
    {
        "slug": "miami_beach_pastel_mint",
        "label": "4. Miami Beach Deco Pastel Mint",
        "palette": {
            "stucco_a": "#E6F0EA",
            "stucco_b": "#D5E4DC",
            "emerald_a": "#168074",
            "emerald_b": "#0E5F56",
            "terracotta_a": "#E26654",
            "terracotta_b": "#C24E3E",
        },
        "lighting": "midday",
        "re_bake_atlases": ("hero", "signage"),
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
    raw: dict[str, list[bpy.types.Object]] = {}
    for ob in meshes:
        aname = _resolve_atlas_name(ob)
        if aname in ("neon_bulbs", "pure_glass") or aname in PRESERVED_ATLAS_NAMES:
            continue
        raw.setdefault(aname, []).append(ob)
    ordered: dict[str, list[bpy.types.Object]] = {}
    for aname in ATLAS_ORDER:
        if aname in raw:
            ordered[aname] = raw[aname]
    for aname, objs in raw.items():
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


def _prepare_continuous_graphic_atlas_uvs(reps: list[bpy.types.Object]) -> None:
    """Delegate to universal zero-UV-collapse mixed graphic/regular/reserved atlas packer in `vflib.bake`."""
    bake.prepare_mixed_graphic_atlas_uvs(
        reps,
        continuous_graphic_mats=CONTINUOUS_GRAPHIC_MATS,
        reserved_unbaked_mats=(GLASS_MAT_NAMES | PRESERVED_LABEL_MAT_NAMES),
        graphic_uv_name="GraphicUV",
        angle_deg=58.0,
        margin=0.004,
    )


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
    bake.reweld_and_clamp_uvs(reps, weld_dist=1e-6 if reweld else 0.0)


def _prepare_shared_atlas_uvs(objs: list[bpy.types.Object], atlas_name: str) -> None:
    reps = _unique_mesh_reps(objs)
    if not reps:
        return
    if atlas_name == "bay_doors":
        _prepare_dedicated_single_set_uvs(reps, reweld=False)
        return
    if atlas_name in (
        "signage",
        "int_arch",
        "checkouts",
        "gondolas",
        "coolers",
        "produce_deli",
        "stockroom",
        "cad_hardware",
    ):
        _prepare_continuous_graphic_atlas_uvs(reps)
        return
    _prepare_dedicated_single_set_uvs(reps, reweld=True)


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
    prefix = f"T_SolMarket_{var_slug}_{atlas_name}"
    out: dict[str, str] = {}
    reps = _unique_mesh_reps(objs)
    m_px = 4 if atlas_name in ("signage", "hero", "int_arch", "coolers", "produce_deli") else 3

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

    ao_weight = 0.12 if atlas_name in ("signage", "coolers", "produce_deli", "int_arch") else 0.20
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

    if emit_glow > 0.0:
        bsdf.inputs["Emission Strength"].default_value = emit_glow
        nt.links.new(t_col.outputs["Color"], bsdf.inputs["Emission Color"])

    mat["sc_srgb"] = [0.76, 0.74, 0.70]
    mat["sc_roughness"] = 0.52
    mat["sc_metallic"] = 0.12
    mat["sc_role"] = "solid"
    return mat


def _build_preserved_label_pbr_sets(var_slug: str) -> tuple[dict[str, bpy.types.Material], dict[str, dict[str, str]]]:
    """Build dedicated razor-sharp 2K/1K 6-map PBR texture sets for all printed packaging, deli, carton & dial atlases!"""
    os.makedirs(TEX_DIR, exist_ok=True)
    mats_by_orig_name: dict[str, bpy.types.Material] = {}
    paths_by_set: dict[str, dict[str, str]] = {}

    for orig_mat_name, cfg in PRESERVED_LABEL_SPECS.items():
        set_name = str(cfg["set_name"])
        src_atlas = os.path.join(sc_const.TEX_SRC_DIR, str(cfg["src_file"]))
        res = int(cfg["res"])
        rough = float(cfg["rough"])
        met = float(cfg["metallic"])
        spec_ior = float(cfg["spec_ior"])

        prefix = f"T_SolMarket_{var_slug}_{set_name}"
        col_p = os.path.join(TEX_DIR, f"{prefix}_Color.png")
        shutil.copy2(src_atlas, col_p)

        norm_arr = np.empty((res, res, 4), dtype=np.float32)
        norm_arr[..., 0] = 0.5
        norm_arr[..., 1] = 0.5
        norm_arr[..., 2] = 1.0
        norm_arr[..., 3] = 1.0
        rgh_arr = np.full((res, res, 4), rough, dtype=np.float32)
        rgh_arr[..., 3] = 1.0
        met_arr = np.full((res, res, 4), met, dtype=np.float32)
        met_arr[..., 3] = 1.0
        ao_arr = np.full((res, res, 4), 0.96, dtype=np.float32)
        ao_arr[..., 3] = 1.0
        orm_arr = np.ones((res, res, 4), dtype=np.float32)
        orm_arr[..., 0] = 0.96
        orm_arr[..., 1] = rough
        orm_arr[..., 2] = met

        out = {"Color": col_p}
        for key, arr_data in (
            ("Normal", norm_arr),
            ("Roughness", rgh_arr),
            ("Metalness", met_arr),
            ("AO", ao_arr),
            ("ORM", orm_arr),
        ):
            p = os.path.join(TEX_DIR, f"{prefix}_{key}.png")
            bake.save_png_8bit(arr_data, p, "Non-Color")
            out[key] = p
        bmat = make_baked_pbr_material(
            f"M_SolMarket_{var_slug}_{set_name}_Baked",
            out,
            spec_ior=spec_ior,
            emit_glow=0.0,
        )
        mats_by_orig_name[orig_mat_name] = bmat
        paths_by_set[set_name] = out
        core.log(f"[Bake] Prepared dedicated {res}x{res} {set_name} PBR atlas -> {col_p}")

    return mats_by_orig_name, paths_by_set


def assign_preserved_label_objects(
    meshes: list[bpy.types.Object],
    preserved_label_mats: dict[str, bpy.types.Material],
) -> None:
    """Assign dedicated 2K/1K label/packaging/carton/dial PBR sets & copy `GraphicUV -> UVMap` on standalone label objects."""
    for ob in _unique_mesh_reps(meshes):
        me = ob.data
        mats_here = list(me.materials)
        if not mats_here:
            continue
        om = mats_here[0]
        if om is None or om.name not in preserved_label_mats:
            continue
        uv_m_layer = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
        uv_g_layer = me.uv_layers.get("GraphicUV")
        if uv_g_layer is not None:
            uv_m = uv_m_layer.data
            uv_g = uv_g_layer.data
            for i in range(min(len(uv_m), len(uv_g))):
                uv_m[i].uv = uv_g[i].uv
            me.uv_layers.remove(uv_g_layer)
        me.uv_layers.active = uv_m_layer
        target_mat = preserved_label_mats[om.name]
        me.materials.clear()
        me.materials.append(target_mat)
        for p in me.polygons:
            p.material_index = 0
        me.update()


def assign_baked_preserving_glass(
    objs: list[bpy.types.Object],
    baked_mat: bpy.types.Material,
    *,
    preserved_label_mats: dict[str, bpy.types.Material] | None = None,
) -> None:
    pl_map = dict(preserved_label_mats or {})
    for ob in _unique_mesh_reps(objs):
        me = ob.data
        old_mats = list(me.materials)
        preserved_slot_map: dict[int, int] = {}
        label_old_slots: set[int] = set()
        glass_old_slots: set[int] = set()
        new_mats: list[bpy.types.Material] = [baked_mat]
        for old_idx, om in enumerate(old_mats):
            if om is None:
                continue
            if om.name in GLASS_MAT_NAMES:
                preserved_slot_map[old_idx] = len(new_mats)
                glass_old_slots.add(old_idx)
                new_mats.append(om)
            elif om.name in pl_map:
                preserved_slot_map[old_idx] = len(new_mats)
                label_old_slots.add(old_idx)
                new_mats.append(pl_map[om.name])

        # Restore crisp full-res GraphicUV -> UVMap on preserved packaging/dial polygons, AND expand parked glass UVs!
        uv_m_layer = me.uv_layers.get("UVMap")
        uv_g_layer = me.uv_layers.get("GraphicUV")
        if uv_m_layer is not None:
            uv_m = uv_m_layer.data
            if label_old_slots and uv_g_layer is not None:
                uv_g = uv_g_layer.data
                for p in me.polygons:
                    if p.material_index in label_old_slots:
                        for li in p.loop_indices:
                            uv_m[li].uv = uv_g[li].uv
            if glass_old_slots:
                # Rescale parked [0.003..0.023] glass UVs back to generous [0.05..0.95] so ZERO_UV == 0 on glass too!
                for p in me.polygons:
                    if p.material_index in glass_old_slots:
                        for li in p.loop_indices:
                            uv = uv_m[li].uv
                            uv.x = max(0.02, min(0.98, 0.05 + ((uv.x - 0.003) / 0.020) * 0.90))
                            uv.y = max(0.02, min(0.98, 0.05 + ((uv.y - 0.003) / 0.020) * 0.90))

        poly_targets = [preserved_slot_map.get(p.material_index, 0) for p in me.polygons]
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
    collection_prefix: str = "MiamiSupermarket",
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
    classic_blend = os.path.join(VAR_DIR, "miami_supermarket_miami_sol_classic.blend")
    packed_proc_blend = os.path.join(VAR_DIR, "_classic_procedural_packed.blend")

    core.log("=== Building Master Sol Market Scene & Packing Dedicated 2K PBR Atlases ===")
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
        if slug != "miami_sol_classic":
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
        preserved_lbl_mats, preserved_lbl_paths = _build_preserved_label_pbr_sets(slug)
        tex_manifest.update(preserved_lbl_paths)
        assign_preserved_label_objects(meshes, preserved_lbl_mats)

        for aname, grp_objs in atlas_groups.items():
            atlas_res = 2048
            if slug != "miami_sol_classic" and aname not in vspec["re_bake_atlases"]:
                tpaths = dict(report["variants"]["miami_sol_classic"]["textures"][aname])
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
                sp_ior = 0.14
            elif aname in ("cad_hardware", "lighting", "rooftop_hvac", "deli_tile"):
                sp_ior = 0.42
            elif aname in ("hero", "int_arch"):
                sp_ior = 0.22
            else:
                sp_ior = 0.30

            # Never link Emission Color on baked PBR materials (breaks Roblox FBX SurfaceAppearance ColorMap import;
            # glowing emitters live exclusively on separate SM_Neon_* / vf_is_bulb objects!)
            emit_g = 0.0
            bmat = make_baked_pbr_material(
                f"M_SolMarket_{slug}_{aname}_Baked",
                tpaths,
                spec_ior=sp_ior,
                emit_glow=emit_g,
            )
            assign_baked_preserving_glass(grp_objs, bmat, preserved_label_mats=preserved_lbl_mats)
            tex_manifest[aname] = tpaths

        # Ensure EVERY baked object has strictly 1 material (universal Roblox/engine compatibility)
        meshes = bake.split_objects_by_material(meshes)

        # Export baked finish GLB preserving ALL armatures & NLA animations (`export_animations=True`)!
        glb_var = os.path.join(VAR_DIR, f"miami_supermarket_{slug}.glb")
        vf_export.export_animated_glb(glb_var, list(meshes) + list(armatures), export_animations=True, export_skins=True)
        # Restore showcase bay-door resting pose after glTF NLA sampling (`BAY_OPEN_FRAC = 0.50`)!
        arm_b = bpy.data.objects.get(f"{sc_const.BAY_NAME}_Armature")
        if arm_b is not None:
            doors.pose_sectional_bay_door(arm_b, sc_const.BAY_OPEN_FRAC)

        if slug == "miami_sol_classic":
            bpy.ops.wm.save_as_mainfile(filepath=classic_blend)

        st_col = macro_qa.setup_miami_sky_and_fill(sc, lighting_mode=vspec["lighting"])
        sc.view_settings.exposure = -0.75
        vp = os.path.join(RENDERS_DIR, f"variant_{slug}.png")
        macro_qa.render_cam(sc, st_col, (17.5, 22.0, 3.6), (0.0, 2.0, 2.8), 28.0, vp, w=1280, h=640, samples=48)

        if slug == "miami_sol_classic":
            sc.view_settings.exposure = -0.75
            macro_qa.render_cam(
                sc, st_col, (14.5, 19.5, 3.2), (0.0, 2.5, 2.6), 28.0,
                os.path.join(RENDERS_DIR, "baked_closeup.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (-16.5, -20.5, 3.8), (-1.5, -5.5, 2.4), 28.0,
                os.path.join(RENDERS_DIR, "baked_rear_dock.png"), w=1280, h=720, samples=52,
            )
            macro_qa.render_cam(
                sc, st_col, (23.5, 25.0, 14.5), (0.0, -1.0, 2.8), 32.0,
                os.path.join(RENDERS_DIR, "blender-render-check.png"), w=1600, h=900, samples=64,
            )
            sc.view_settings.exposure = -0.45
            macro_qa.render_cam(
                sc, st_col, (1.6, 4.5, 2.15), (-6.8, -1.8, 1.35), 22.0,
                os.path.join(RENDERS_DIR, "baked_interior_aisles.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (1.8, 4.8, 2.10), (7.8, -0.6, 1.35), 22.0,
                os.path.join(RENDERS_DIR, "baked_interior_deli.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (-1.05, 3.35, 1.42), (-2.50, 1.65, 1.00), 34.0,
                os.path.join(RENDERS_DIR, "baked_macro_products.png"), w=1280, h=720, samples=56,
            )
            macro_qa.render_cam(
                sc, st_col, (3.15, 2.35, 1.68), (5.20, 1.40, 1.05), 34.0,
                os.path.join(RENDERS_DIR, "baked_macro_produce_deli.png"), w=1280, h=720, samples=56,
            )

        core.clear_collection(st_col)
        bpy.data.collections.remove(st_col)

        report["variants"][slug] = {
            "label": vspec["label"],
            "glb": f"variants/miami_supermarket_{slug}.glb",
            "render": f"renders/variant_{slug}.png",
            "textures": tex_manifest,
        }

    # --- STAGE 6: LOD0 (+ opt-in LOD1..LOD3) + Clean Master Save & Roblox Studio Export ---
    if gen_variants:
        bpy.ops.wm.open_mainfile(filepath=classic_blend)
        sc = bpy.context.scene
        bake.enable_cycles_gpu(sc)
    col = bpy.data.collections.get(builder.COLL_NAME)
    lod0_objs = [o for o in col.all_objects if o.type == "MESH" and o.get("sc_part")]

    glb_lod0 = os.path.join(LOD_DIR, "miami_supermarket_LOD0.glb")
    shutil.copy2(os.path.join(VAR_DIR, "miami_supermarket_miami_sol_classic.glb"), glb_lod0)

    if gen_lods:
        lod_summary = _build_instanced_lod_chain(
            lod0_objs,
            LOD_DIR,
            "miami_supermarket",
            collection_prefix="MiamiSupermarket",
            planar_parts={
                "Supermarket_Shell",
                "Supermarket_Parapet_Coping",
                "Supermarket_Base_Plinth",
                "Supermarket_Facade_Trim",
                "Supermarket_Canopy_And_Signage",
                "Front_Storefront_West",
                "Front_Storefront_East",
                "Front_Entry_Transom",
                "East_Deli_Clerestory",
                "Loading_Bay_Portal",
                "Supermarket_Skylight_01",
                "Supermarket_Skylight_02",
                "Supermarket_Rooftop_Ducts",
                "Interior_Architecture",
            },
        )
        lod_summary["LOD0"]["glb"] = "lods/miami_supermarket_LOD0.glb"
    else:
        lod_summary = {
            "LOD0": {
                "tris": sum(gameready.triangle_count(o, False) for o in lod0_objs),
                "parts": len(lod0_objs),
                "screen_size": 1.0,
                "glb": "lods/miami_supermarket_LOD0.glb",
            }
        }
        core.log("[Stage6] generate_lods=False -> skipped LOD1-LOD3 decimation & lod_comparison_sheet.png (LOD0 only!).")
    report["lods"] = lod_summary

    # Verify skinned bay-door meshes remain 100% intact BEFORE saving Master files!
    skin_issues_final = bake.verify_skinned_meshes_intact(lod0_objs)
    if skin_issues_final:
        raise RuntimeError(f"Skinned mesh integrity failed before master save: {skin_issues_final}")

    master_blend = os.path.join(THIS_DIR, "miami_supermarket.blend")
    master_glb = os.path.join(THIS_DIR, "miami_supermarket.glb")
    shutil.copy2(glb_lod0, master_glb)

    out_desktop = os.path.join(core.DESIGN_OUTPUT_DIR, "MiamiSupermarket")
    os.makedirs(out_desktop, exist_ok=True)
    shutil.copy2(master_glb, os.path.join(out_desktop, "miami_supermarket.glb"))
    shutil.copy2(os.path.join(RENDERS_DIR, "blender-render-check.png"), os.path.join(out_desktop, "blender-render-check.png"))

    # Roblox Studio Bundle preserving ALL baked 2K PBR sets, separate Neon bulbs, usable door hinges & animated bay_doors!
    rbx_tex_dir = os.path.join(RBX_DIR, "textures")
    os.makedirs(rbx_tex_dir, exist_ok=True)
    rbx_tex_manifest = {}
    for aname, tdict in report["variants"]["miami_sol_classic"]["textures"].items():
        rbx_tex_manifest[aname] = {}
        for map_k, src_p in tdict.items():
            dst_p = os.path.join(rbx_tex_dir, os.path.basename(src_p))
            shutil.copy2(src_p, dst_p)
            rbx_tex_manifest[aname][map_k] = f"textures/{os.path.basename(src_p)}"

    lo, hi = core.world_bbox(lod0_objs)
    hero_mat = bpy.data.materials.get("M_SolMarket_miami_sol_classic_hero_Baked")

    rbx_grouped: dict[str, tuple[str, list[bpy.types.Object]]] = {}
    for ob in lod0_objs:
        aname = _resolve_atlas_name(ob)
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
                "rooftop_hvac": "Supermarket_HVAC_Units",
                "checkouts": "Retail_Checkouts_And_Carts",
                "gondolas": "Retail_Grocery_Gondolas",
                "produce_deli": "Retail_Produce_Islands",
                "stockroom": "Stockroom_Pallet_Racks",
                "cad_hardware": "Supermarket_CAD_Hardware",
                "product_labels": "Retail_Product_Labels",
                "deli_packaging": "Retail_Deli_Packaging",
                "shipping_carton": "Stockroom_Shipping_Cartons",
            }.get(aname, ob.name)
        else:
            gname = ob.name
        if gname not in rbx_grouped:
            rbx_grouped[gname] = (aname, [])
        rbx_grouped[gname][1].append(ob)

    mats_by_set = {
        aname: bpy.data.materials.get(f"M_SolMarket_miami_sol_classic_{aname}_Baked")
        for aname in report["variants"]["miami_sol_classic"]["textures"].keys()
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
                "Supermarket_Shell", "Interior_Architecture", "Supermarket_Base_Plinth",
                "Retail_Deli_DisplayCase", "Retail_Deli_BackPrep",
                "Retail_CoolerBank_Drinks", "Retail_CoolerBank_Dairy",
                "Exterior_Ice_Merchandiser", "Exterior_Drink_Vending",
            }),
            render_fidelity="Precise" if (
                gname.startswith("Supermarket_") or gname.startswith("Loading_Bay_") or gname.startswith("Front_")
            ) else "Automatic",
        )
        for gname, (aname, gobjs) in rbx_grouped.items()
    ]
    door_hinges = json.loads(str(sc.get("vf_door_hinges_json", "[]")))
    bay_metas = json.loads(str(sc.get("vf_bay_doors_json", "[]")))

    rbx_res = vf_export.export_roblox(
        "MiamiSupermarket",
        RBX_DIR,
        rbx_parts,
        source_collection=col,
        primary=dict(name="SupermarketRoot", center=(lo + hi) * 0.5, size=(hi - lo)),
        reference="Supermarket_Shell",
        spm=core.ARCH_STUDS_PER_METER,
        hinges=door_hinges,
        bay_doors=bay_metas,
        export_animations=True,
        export_glb=True,
        attributes={
            "storeName": "Sol Market — Supermercado • Grocery • Deli",
            "architecturalStyle": "Miami Neighborhood CBS Stucco Commercial Vernacular",
        },
        tags=["Architecture", "Miami", "Supermarket", "SolMarket", "VelumForge"],
        prebaked_material=hero_mat,
        prebaked_textures=rbx_tex_manifest.get("hero"),
        prebaked_texture_sets=report["variants"]["miami_sol_classic"]["textures"],
        prebaked_materials_by_set=mats_by_set,
        max_tris=350_000,
        extra_manifest={"atlases": rbx_tex_manifest, "lods": lod_summary},
    )

    # Apply 4x Project Americas architecture scale + verify skinned rigs, then save Master `.blend`!
    core.scale_scene_uniform(core.ARCH_SCALE, scene=sc)
    skin_issues_scaled = bake.verify_skinned_meshes_intact(lod0_objs)
    if skin_issues_scaled:
        raise RuntimeError(f"Skinned mesh integrity failed after 4x scaling: {skin_issues_scaled}")
    bpy.ops.wm.save_as_mainfile(filepath=master_blend)
    shutil.copy2(master_blend, os.path.join(out_desktop, "miami_supermarket.blend"))
    core.log(f"[Save] Clean 4x master .blend & 1:1m .glb saved (ZERO _src suffixes) -> {master_blend} & {out_desktop}")

    report["roblox"] = {
        "fbx": "roblox/MiamiSupermarket.fbx",
        "glb": "roblox/MiamiSupermarket.glb",
        "manifest": "roblox/MiamiSupermarket.manifest.json",
        "setup_luau": "roblox/MiamiSupermarket.studio_setup.luau",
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
    rep_path = os.path.join(THIS_DIR, "variants_and_lods_report.json")
    with open(rep_path, encoding="utf-8") as fh:
        rep = json.load(fh)
    if not rep.get("generate_variants", False):
        print("[Sheets] generate_variants=False -> skipped variants_lineup.png")
    if not rep.get("generate_lods", False):
        print("[Sheets] generate_lods=False -> skipped lod_comparison_sheet.png")


if __name__ == "__main__":
    if "--compose-sheets" in sys.argv:
        compose_sheets()
        raise SystemExit(0)
    raise SystemExit(main())
