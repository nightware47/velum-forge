"""Velum Forge Stages 5 & 6 for La Cafe:
- Dedicated Cycles GPU (OPTIX/CUDA) `2048x2048` per-set PBR baking (`Color`, `Normal`, `Roughness`, `Metalness`, `AO`, `ORM` + optional `Emission`)
- Preserves continuous unbroken `GraphicUV` rectangles on awnings, hostess podium, menu stand, bar chalkboard, 8 framed artworks & curb stencil, then strips `GraphicUV`
- `isolate_for_ao=True` on all instanced sets & botanicals so zero neighbor shadows contaminate shared prototypes
- Preserves transparent architectural storefront glass (`arch_glass`) without opaque overwrite
- Single-pack multi-variant UV reuse across 3 Miami Beach architectural colorways (Classic Ocean Dr, Historic Art Deco Mint, Sunset Coral Deco)
- Instance-aware seam-locked 4-tier `LOD0`–`LOD3` chain (`delimit={'UV','SEAM','SHARP'}` + planar `DISSOLVE` on flat glass/awnings/shell)
- Clean Roblox Studio export (`export/LaCafe.fbx`, `.manifest.json`, `.studio_setup.luau`) with ZERO `_src` Outliner suffixes in saved `.blend` files
- Composes `variants_lineup.png` & `lod_comparison_sheet.png`, renders baked hero/interior/macro close-ups, and syncs clean output to Desktop showcase folder.

Run safely via:
    vforge bake "examples/la_cafe/bake_lod_variants.py" --cooldown 0.6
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
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import bake, core, export as vf_export, gameready  # noqa: E402
import scene_config as cfg  # noqa: E402
import scene_mats  # noqa: E402
import build_la_cafe  # noqa: E402
import render_showcase  # noqa: E402


# Asset set order & flags
SKIP_BAKE_SETS = {"arch_glass"}  # Keep true transmissive architectural glass!
INSTANCED_AO_ISOLATE_SETS = {
    "patio_chair",
    "patio_table",
    "patio_umbrellas",
    "int_barstool",
    "int_lighting",
    "botanicals",
}
EMISSIVE_SETS = {
    "int_lighting",
    "int_bar",
    "int_gallery_art",
    "patio_table",
}
PLANAR_LOD_OBJECTS = {
    "LaCafe_StorefrontGlass",
    "LaCafe_WindowsAndFrames",
    "LaCafe_Awnings",
    "LaCafe_ExteriorSigns",
    "LaCafe_RoadBase",
    "LaCafe_SidewalksAndCurbs",
    "LaCafe_BuildingShell",
}

VARIANTS = [
    {
        "slug": "classic_ocean_dr",
        "label": "1. Classic Ocean Dr (Hero)",
        "palette": {},
        "lighting": "midday",
        "re_bake_sets": None,  # Bake all opaque sets on first pass
    },
    {
        "slug": "art_deco_mint",
        "label": "2. Historic Art Deco Mint",
        "palette": {
            "stucco_cream_a": "#D2E8DD",
            "stucco_cream_b": "#BEDAC9",
            "plinth_warm": "#BDD3C6",
            "stucco_white_a": "#FAFBF8",
            "stucco_white_b": "#EFF3EE",
            "awning_green_a": "#0C5258",
            "awning_green_b": "#083A3F",
            "awning_tint": "#0C5258",
            "umbrella_green_a": "#0E6066",
            "umbrella_green_b": "#084449",
            "balc_divider_green": "#0F4A50",
            "sidewalk_pink": "#CEB8A5",
        },
        "lighting": "midday",
        "re_bake_sets": ("arch_shell", "signage_awnings", "patio_umbrellas", "street_sidewalk"),
    },
    {
        "slug": "sunset_coral_deco",
        "label": "3. Sunset Coral Deco",
        "palette": {
            "stucco_cream_a": "#EFCDBB",
            "stucco_cream_b": "#E2B8A4",
            "plinth_warm": "#D9B4A1",
            "breeze_a": "#FBF5EC",
            "breeze_b": "#EFE5D6",
            "awning_green_a": "#5B1726",
            "awning_green_b": "#3E0D18",
            "awning_tint": "#5B1726",
            "umbrella_green_a": "#6B1D2E",
            "umbrella_green_b": "#4A111D",
            "balc_divider_green": "#4D1723",
        },
        "lighting": "sunset",
        "re_bake_sets": ("arch_shell", "arch_breeze", "signage_awnings", "patio_umbrellas"),
    },
]


def _unique_mesh_reps(objs: list[bpy.types.Object]) -> list[bpy.types.Object]:
    """Return one representative object per unique `ob.data` Mesh datablock."""
    reps: list[bpy.types.Object] = []
    seen: set[int] = set()
    for ob in objs:
        if ob.type == "MESH" and ob.data is not None:
            ptr = ob.data.as_pointer()
            if ptr not in seen:
                seen.add(ptr)
                reps.append(ob)
    return reps


def _set_col_tree_visible(col: bpy.types.Collection, visible: bool) -> None:
    core.set_collection_visible(col, visible)
    for child in col.children:
        _set_col_tree_visible(child, visible)


def _split_multi_mat_edges(objs: list[bpy.types.Object]) -> None:
    """Split edges along material transitions before UV packing so baked borders stay razor-sharp."""
    core.ensure_object_mode()
    for ob in objs:
        me = ob.data
        if "UVMap" not in me.uv_layers:
            me.uv_layers.new(name="UVMap")
        uv_m = me.uv_layers["UVMap"]
        me.uv_layers.active = uv_m
        me.uv_layers.active_index = list(me.uv_layers).index(uv_m)
        bm = bmesh.new()
        bm.from_mesh(me)
        border_edges = [e for e in bm.edges if len({f.material_index for f in e.link_faces}) > 1]
        if border_edges:
            bmesh.ops.split_edges(bm, edges=border_edges)
        bm.to_mesh(me)
        bm.free()


def _reweld_and_clamp_uvs(objs: list[bpy.types.Object]) -> None:
    """Re-weld exact split border pairs (`1e-6` preserves watertightness) and clamp all UVMap coords into [0.002..0.998]."""
    for ob in objs:
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-6)
        uv_lay = bm.loops.layers.uv.get("UVMap")
        if uv_lay is not None:
            for f in bm.faces:
                for l in f.loops:
                    l[uv_lay].uv.x = max(0.002, min(0.998, l[uv_lay].uv.x))
                    l[uv_lay].uv.y = max(0.002, min(0.998, l[uv_lay].uv.y))
        bm.to_mesh(ob.data)
        bm.free()
        ob.data.update()


def _pack_into_rect(objs: list[bpy.types.Object], u0: float, v0: float, u1: float, v1: float, *, margin: float = 0.005) -> None:
    """Smart-project & pack `objs` cleanly into `[u0..u1] x [v0..v1]` of `UVMap`."""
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
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        uv_lay = bm.loops.layers.uv.get("UVMap")
        if uv_lay is not None:
            for f in bm.faces:
                for l in f.loops:
                    l[uv_lay].uv.x = u0 + max(0.001, min(0.999, l[uv_lay].uv.x)) * du
                    l[uv_lay].uv.y = v0 + max(0.001, min(0.999, l[uv_lay].uv.y)) * dv
            bm.to_mesh(ob.data)
        bm.free()
        ob.data.update()


def _pack_face_subset_into_rect(
    objs: list[bpy.types.Object],
    face_predicate,
    u0: float,
    v0: float,
    u1: float,
    v1: float,
    *,
    margin: float = 0.005,
) -> None:
    """Smart-project & pack ONLY faces matching `face_predicate(face, mat_name)` into `[u0..u1] x [v0..v1]`."""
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
        bm.faces.ensure_lookup_table()
        for v in bm.verts:
            v.select = False
        for e in bm.edges:
            e.select = False
        sel_idx: set[int] = set()
        for f in bm.faces:
            mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
            mname = mat.name if mat is not None else ""
            hit = bool(face_predicate(f, mname))
            f.select = hit
            if hit:
                sel_idx.add(f.index)
                for v in f.verts:
                    v.select = True
                for e in f.edges:
                    e.select = True
        bm.to_mesh(me)
        bm.free()
        if sel_idx:
            active_obs.append(ob)
            sel_by_ob[ob.name] = sel_idx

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
        sel_idx = sel_by_ob[ob.name]
        bm2 = bmesh.new()
        bm2.from_mesh(ob.data)
        uv_lay = bm2.loops.layers.uv.get("UVMap")
        if uv_lay is not None:
            for f in bm2.faces:
                if f.index in sel_idx:
                    for l in f.loops:
                        l[uv_lay].uv.x = u0 + max(0.001, min(0.999, l[uv_lay].uv.x)) * du
                        l[uv_lay].uv.y = v0 + max(0.001, min(0.999, l[uv_lay].uv.y)) * dv
            bm2.to_mesh(ob.data)
        bm2.free()
        ob.data.update()


def _map_graphic_faces_direct(
    reps: list[bpy.types.Object],
    mat_name: str,
    u0: float,
    v0: float,
    u1: float,
    v1: float,
) -> None:
    """Copy `GraphicUV` directly onto `[u0..u1] x [v0..v1]` in `UVMap` for all faces of `mat_name`."""
    du, dv = (u1 - u0), (v1 - v0)
    for ob in reps:
        me = ob.data
        bm = bmesh.new()
        bm.from_mesh(me)
        uv_m = bm.loops.layers.uv.get("UVMap")
        uv_g = bm.loops.layers.uv.get("GraphicUV")
        if uv_m is not None and uv_g is not None:
            changed = False
            for f in bm.faces:
                mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
                if mat is None or mat.name != mat_name:
                    continue
                for l in f.loops:
                    l[uv_m].uv = (
                        u0 + max(0.0, min(1.0, l[uv_g].uv.x)) * du,
                        v0 + max(0.0, min(1.0, l[uv_g].uv.y)) * dv,
                    )
                changed = True
            if changed:
                bm.to_mesh(me)
        bm.free()
        me.update()


def _map_graphic_components_stacked(
    reps: list[bpy.types.Object],
    mat_names: set[str],
    rects: list[tuple[float, float, float, float]],
) -> None:
    """Map each connected component of `mat_names` cleanly onto its own dedicated rectangle from `rects`."""
    comp_idx = 0
    for ob in reps:
        me = ob.data
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        uv_m = bm.loops.layers.uv.get("UVMap")
        uv_g = bm.loops.layers.uv.get("GraphicUV")
        if uv_m is None or uv_g is None:
            bm.free()
            continue
        visited: set[int] = set()
        changed = False
        for f in bm.faces:
            if f.index in visited:
                continue
            mat = me.materials[f.material_index] if f.material_index < len(me.materials) else None
            if mat is None or mat.name not in mat_names:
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
            u0, v0, u1, v1 = rects[min(comp_idx, len(rects) - 1)]
            comp_idx += 1
            du, dv = (u1 - u0), (v1 - v0)
            for cf in comp:
                for l in cf.loops:
                    l[uv_m].uv = (
                        u0 + max(0.0, min(1.0, l[uv_g].uv.x)) * du,
                        v0 + max(0.0, min(1.0, l[uv_g].uv.y)) * dv,
                    )
            changed = True
        if changed:
            bm.to_mesh(me)
        bm.free()
        me.update()


def prepare_set_uvs(asset_set: str, objs: list[bpy.types.Object]) -> None:
    """Prepare crisp non-overlapping `2048x2048` `UVMap` layout per `vf_asset_set`, preserving continuous `GraphicUV` strips!"""
    reps = _unique_mesh_reps(objs)
    if not reps:
        return

    if asset_set == "signage_awnings":
        # Bottom-Left: solid canopy fabric, scallops & metal framing
        # Bottom-Right: ADA plaque & Corner circular badge (~310x310 px each!)
        # Top 5 full-width bands: 5 awning banners (~1980 x 215 px each -> razor-sharp "La Cafe" & "the hotel @ 800"!)
        _split_multi_mat_edges(reps)
        graphic_mats = {
            "LC_Awning_Front_Graphic",
            "LC_Awning_Side_Graphic",
            "LC_Awning_Hotel_Graphic",
            "LC_Sign_ADA_Graphic",
            "LC_Sign_Badge_Graphic",
        }
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn not in graphic_mats,
            0.015, 0.015, 0.650, 0.355, margin=0.005,
        )
        _map_graphic_faces_direct(reps, "LC_Sign_ADA_Graphic", 0.675, 0.015, 0.820, 0.355)
        _map_graphic_faces_direct(reps, "LC_Sign_Badge_Graphic", 0.840, 0.015, 0.985, 0.355)
        banner_rects = [
            (0.015, 0.380 + i * 0.120, 0.985, 0.380 + i * 0.120 + 0.106)
            for i in range(5)
        ]
        _map_graphic_components_stacked(
            reps,
            {"LC_Awning_Front_Graphic", "LC_Awning_Side_Graphic", "LC_Awning_Hotel_Graphic"},
            banner_rects,
        )
        _reweld_and_clamp_uvs(reps)
        return

    if asset_set == "patio_host":
        # Bottom strip: charcoal podium body, walnut counter & stainless menu frame
        # Top-Left: Hostess Podium front graphic (`960 x 1250 px`!)
        # Top-Right: Menu Board sheet graphic (`960 x 1250 px`!)
        _split_multi_mat_edges(reps)
        g_mats = {"LC_Host_Front_Graphic", "LC_Menu_Sheet_Graphic"}
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn not in g_mats,
            0.015, 0.015, 0.985, 0.345, margin=0.005,
        )
        _map_graphic_faces_direct(reps, "LC_Host_Front_Graphic", 0.015, 0.370, 0.485, 0.985)
        _map_graphic_faces_direct(reps, "LC_Menu_Sheet_Graphic", 0.515, 0.370, 0.985, 0.985)
        _reweld_and_clamp_uvs(reps)
        return

    if asset_set == "int_bar":
        # Bottom 68%: entire L-bar, emerald flutes, marble top, footrail, bottles, backbar & CAD espresso machine
        # Top band: crisp `"LA CAFE • BAR & ROASTERY"` chalkboard (`1300 x 580 px`!)
        _split_multi_mat_edges(reps)
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn != "LC_Bar_Chalkboard_Graphic",
            0.015, 0.015, 0.985, 0.675, margin=0.004,
        )
        _map_graphic_faces_direct(reps, "LC_Bar_Chalkboard_Graphic", 0.140, 0.700, 0.860, 0.985)
        _reweld_and_clamp_uvs(reps)
        return

    if asset_set == "int_gallery_art":
        # Bottom half: all 8 3D mitered walnut frames, brass inner fillets, cream mats & brass gooseneck picture lights
        # Top half `[0.015..0.985] x [0.495..0.980]`: exact 2:1 4x2 artwork atlas (`~496 x 496 px` per painting!)
        _split_multi_mat_edges(reps)
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn != "LC_Gallery_Art_Graphic",
            0.015, 0.015, 0.985, 0.470, margin=0.004,
        )
        _map_graphic_faces_direct(reps, "LC_Gallery_Art_Graphic", 0.015, 0.495, 0.985, 0.980)
        _reweld_and_clamp_uvs(reps)
        return

    if asset_set == "street_sidewalk":
        # Main area: concrete/terracotta sidewalks, yellow curbs, tactile ramp, asphalt, CAD trash bin & manhole
        # Top band: crisp `"VALET ONLY"` curb stencil (`950 x 235 px`!)
        _split_multi_mat_edges(reps)
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn != "LC_Curb_Valet_Graphic",
            0.015, 0.015, 0.985, 0.845, margin=0.005,
        )
        _map_graphic_components_stacked(
            reps,
            {"LC_Curb_Valet_Graphic"},
            [(0.015, 0.870, 0.485, 0.985), (0.515, 0.870, 0.985, 0.985)],
        )
        _reweld_and_clamp_uvs(reps)
        return

    if asset_set == "arch_shell":
        # Give high-frequency interior checkered terrazzo floor a dedicated high-texel upper band (~1986x880 px!)
        # so black-and-white checker edges stay razor-sharp post-bake while stucco/walls/windows pack cleanly below!
        _split_multi_mat_edges(reps)
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn != "LC_Int_Floor_Checker",
            0.015, 0.015, 0.985, 0.530, margin=0.004,
        )
        _pack_face_subset_into_rect(
            reps, lambda f, mn: mn == "LC_Int_Floor_Checker",
            0.015, 0.555, 0.985, 0.985, margin=0.004,
        )
        _reweld_and_clamp_uvs(reps)
        return

    if asset_set == "botanicals":
        # 3-region partition prevents magenta bougainvillea bleeding onto green palm fronds or terracotta planters!
        _split_multi_mat_edges(reps)
        boug = [o for o in reps if "Bougainvillea" in o.name]
        planters = [o for o in reps if ("Planter" in o.name or "Ficus" in o.name)]
        trees = [o for o in reps if o not in boug and o not in planters]
        _pack_into_rect(boug, 0.015, 0.015, 0.475, 0.475, margin=0.005)
        _pack_into_rect(planters, 0.525, 0.015, 0.985, 0.475, margin=0.005)
        _pack_into_rect(trees, 0.015, 0.525, 0.985, 0.985, margin=0.004)
        _reweld_and_clamp_uvs(reps)
        return

    # Standard dedicated full-frame 2048x2048 single-set pack
    _split_multi_mat_edges(reps)
    _pack_into_rect(reps, 0.012, 0.012, 0.988, 0.988, margin=0.005)
    _reweld_and_clamp_uvs(reps)


def _create_bake_target_image(name: str, res: int) -> bpy.types.Image:
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(name, width=res, height=res, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"
    return img


def _set_active_bake_node(objs: list[bpy.types.Object], img: bpy.types.Image):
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


def _remove_nodes(pairs) -> None:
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
    img = _create_bake_target_image(f"__vf_tmp_{bake_type}", res)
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
    bake.cooldown(0.45)
    return arr


def bake_asset_set(
    sc: bpy.types.Scene,
    objs: list[bpy.types.Object],
    var_slug: str,
    asset_set: str,
    *,
    res: int = 2048,
    shared_non_color: dict[str, str] | None = None,
    isolate_for_ao: bool = False,
    bake_emission: bool = False,
) -> dict[str, str]:
    """Bake dedicated `2048x2048` 6-map PBR set (+ optional `Emission` map for glowing interior practicals)."""
    os.makedirs(cfg.TEX_DIR, exist_ok=True)
    prefix = f"T_LaCafe_{var_slug}_{asset_set}"
    out: dict[str, str] = {}
    reps = _unique_mesh_reps(objs)
    m_px = 4 if asset_set in ("signage_awnings", "arch_shell", "street_sidewalk", "int_gallery_art") else 3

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
                p = os.path.join(cfg.TEX_DIR, f"{prefix}_{key}.png")
                bake.save_png_8bit(arr_data, p, "Non-Color")
                out[key] = p

            if bake_emission:
                em_lin = _run_bake_pass(sc, reps, "EMIT", res, samples=6, margin=m_px)
                em_scaled = np.ones((res, res, 4), dtype=np.float32)
                em_scaled[..., :3] = bake.lin_arr_to_srgb(np.clip(em_lin[..., :3] / 4.5, 0.0, 1.0))
                em_p = os.path.join(cfg.TEX_DIR, f"{prefix}_Emission.png")
                bake.save_png_8bit(em_scaled, em_p, "sRGB")
                out["Emission"] = em_p
    finally:
        for o, prev in saved_hide:
            o.hide_render = prev

    # Subtle AO modulation into Color (lighter on crisp signage & paintings so typography/art stays vibrant!)
    ao_weight = 0.10 if asset_set in ("signage_awnings", "patio_host", "int_gallery_art") else 0.20
    ao_fac = (1.0 - ao_weight) + ao_weight * np.clip(ao_arr[..., :3], 0.0, 1.0)
    col_comp = np.ones((res, res, 4), dtype=np.float32)
    col_comp[..., :3] = bake.lin_arr_to_srgb(bc_lin[..., :3] * ao_fac)
    col_path = os.path.join(cfg.TEX_DIR, f"{prefix}_Color.png")
    bake.save_png_8bit(col_comp, col_path, "sRGB")
    out["Color"] = col_path
    core.log(f"[Bake] Finished {prefix} ({res}x{res}, reps={len(reps)}, isolated={isolate_for_ao}, em={bake_emission})")
    return out


def make_baked_pbr_material(name: str, tex_paths: dict[str, str], *, spec_ior: float = 0.24) -> bpy.types.Material:
    """Create a clean engine-ready Principled BSDF driven strictly by the baked 2K PBR PNG maps!"""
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

    if "Emission" in tex_paths and os.path.isfile(tex_paths["Emission"]):
        t_em = _tex(tex_paths["Emission"], "sRGB")
        nt.links.new(t_em.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = 4.5

    mat["sc_srgb"] = [0.75, 0.75, 0.72]
    mat["sc_roughness"] = 0.65
    mat["sc_metallic"] = 0.05
    mat["sc_role"] = "solid"
    return mat


def assign_baked_and_strip_graphic_uv(objs: list[bpy.types.Object], baked_mat: bpy.types.Material) -> None:
    """Assign baked PBR material and strip auxiliary `GraphicUV` once per unique Mesh datablock."""
    for ob in _unique_mesh_reps(objs):
        me = ob.data
        me.materials.clear()
        me.materials.append(baked_mat)
        for p in me.polygons:
            p.material_index = 0
        if "GraphicUV" in me.uv_layers:
            me.uv_layers.remove(me.uv_layers["GraphicUV"])
        if "UVMap" in me.uv_layers:
            me.uv_layers.active = me.uv_layers["UVMap"]
        me.update()


def build_instanced_lod_chain(lod0_objs: list[bpy.types.Object]) -> dict[str, dict]:
    """Instance-aware 4-tier seam-locked `LOD0`–`LOD3` generator (`100% / ~50% / ~25% / ~10%`)."""
    os.makedirs(cfg.LOD_DIR, exist_ok=True)
    tiers = [
        (1, 0.48, 0.50),
        (2, 0.24, 0.25),
        (3, 0.11, 0.10),
    ]
    summary: dict[str, dict] = {
        "LOD0": {
            "tris": sum(gameready.triangle_count(o, False) for o in lod0_objs),
            "parts": len(lod0_objs),
            "unique_meshes": len(_unique_mesh_reps(lod0_objs)),
            "screen_size": 1.0,
            "glb": "lods/la_cafe_LOD0.glb",
        }
    }

    for lvl, ratio, scr_sz in tiers:
        l_col = core.fresh_collection(f"LaCafe_LOD{lvl}")
        decimated_by_mesh: dict[int, bpy.types.Mesh] = {}
        lvl_objs: list[bpy.types.Object] = []

        for src in _unique_mesh_reps(lod0_objs):
            cp = src.copy()
            cp.data = src.data.copy()
            cp.data.name = f"{src.data.name}_LOD{lvl}"
            cp.name = f"__tmp_dec_{src.name}_LOD{lvl}"
            l_col.objects.link(cp)

            dec = cp.modifiers.new("VF_LOD_Decimate", "DECIMATE")
            is_planar = src.name in PLANAR_LOD_OBJECTS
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
                object=cp,
                active_object=cp,
                selected_objects=[cp],
                selected_editable_objects=[cp],
            ):
                bpy.ops.object.modifier_apply(modifier=dec.name)

            if is_planar:
                bm = bmesh.new()
                bm.from_mesh(cp.data)
                bmesh.ops.triangulate(bm, faces=bm.faces[:])
                bm.to_mesh(cp.data)
                bm.free()
                cp.data.update()

            decimated_by_mesh[src.data.as_pointer()] = cp.data
            bpy.data.objects.remove(cp, do_unlink=True)

        for src in lod0_objs:
            lod_ob = bpy.data.objects.new(f"{src.name}_LOD{lvl}", decimated_by_mesh[src.data.as_pointer()])
            lod_ob.matrix_world = src.matrix_world.copy()
            l_col.objects.link(lod_ob)
            lod_ob["sc_part"] = src.get("sc_part", src.name)
            lod_ob["sc_role"] = src.get("sc_role", "solid")
            if src.get("vf_asset_set"):
                lod_ob["vf_asset_set"] = src["vf_asset_set"]
            lvl_objs.append(lod_ob)

        glb_lod = os.path.join(cfg.LOD_DIR, f"la_cafe_LOD{lvl}.glb")
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in lvl_objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = lvl_objs[0]
        bpy.ops.export_scene.gltf(filepath=glb_lod, use_selection=True, export_format="GLB", export_apply=True)
        for o in lvl_objs:
            o.select_set(False)

        tris = sum(gameready.triangle_count(o, False) for o in lvl_objs)
        summary[f"LOD{lvl}"] = {
            "tris": tris,
            "parts": len(lvl_objs),
            "unique_meshes": len(decimated_by_mesh),
            "screen_size": scr_sz,
            "glb": f"lods/la_cafe_LOD{lvl}.glb",
        }
        core.log(f"[LOD{lvl}] {tris:,} tris across {len(lvl_objs)} objects ({len(decimated_by_mesh)} unique meshes) -> {glb_lod}")

    return summary


def _setup_variant_lighting(sc: bpy.types.Scene, mood: str) -> bpy.types.Collection:
    lcol = render_showcase.setup_miami_lighting(sc, mode="midday")
    if mood == "sunset":
        nt = sc.world.node_tree
        sky = next((n for n in nt.nodes if n.type == "TEX_SKY"), None)
        bg = next((n for n in nt.nodes if n.type == "BACKGROUND"), None)
        if sky:
            try:
                sky.sun_elevation = math.radians(15.0)
                sky.sun_rotation = math.radians(122.0)
                if hasattr(sky, "aerosol_density"):
                    sky.aerosol_density = 1.45
                elif hasattr(sky, "dust_density"):
                    sky.dust_density = 1.45
            except Exception:
                pass
        if bg:
            bg.inputs["Strength"].default_value = 0.56
        sc.view_settings.exposure = 0.05
    else:
        sc.view_settings.exposure = -0.15
    try:
        sc.view_settings.view_transform = "AgX"
        sc.view_settings.look = "AgX - Punchy"
    except TypeError:
        pass
    return lcol


def _render_cam(sc, lcol, loc, tgt, lens: float, out_path: str, w: int = 1280, h: int = 760, samples: int = 48) -> None:
    cd = bpy.data.cameras.new("VF_VarCam")
    cam = bpy.data.objects.new("VF_VarCam", cd)
    lcol.objects.link(cam)
    sc.camera = cam
    cam.location = Vector(loc)
    cam.data.lens = lens
    cam.data.clip_start = 0.05
    cam.data.clip_end = 300.0
    cam.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    bake.render_still_safe(sc, out_path, cooldown_sec=0.45)


def _compose_sheets(report: dict) -> None:
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 26)
        font_sm = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 19)
    except OSError:
        font = ImageFont.load_default()
        font_sm = font

    # 1. 3-Variant Side-by-Side Lineup Sheet (`variants_lineup.png`)
    cw, ch, pad, hdr = 820, 490, 18, 48
    v_sheet = Image.new("RGB", (cw * 3 + pad * 4, ch + hdr + pad * 2), (18, 21, 26))
    vd = ImageDraw.Draw(v_sheet)
    for idx, vspec in enumerate(VARIANTS):
        x0 = pad + idx * (cw + pad)
        y0 = pad
        vd.text((x0 + 4, y0 + 10), vspec["label"], fill=(242, 245, 248), font=font)
        p = os.path.join(cfg.RENDERS_DIR, f"variant_{vspec['slug']}.png")
        if os.path.isfile(p):
            v_sheet.paste(Image.open(p).convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS), (x0, y0 + hdr))
    v_out = os.path.join(cfg.RENDERS_DIR, "variants_lineup.png")
    v_sheet.save(v_out)

    # 2. 4-Tier LOD Comparison Sheet (`lod_comparison_sheet.png`)
    lw, lh = 960, 560
    l_sheet = Image.new("RGB", (lw * 2 + pad * 3, (lh + hdr) * 2 + pad * 3), (18, 21, 26))
    ld = ImageDraw.Draw(l_sheet)
    lod0_tris = max(1, report["lods"]["LOD0"]["tris"])
    for idx, lname in enumerate(("LOD0", "LOD1", "LOD2", "LOD3")):
        r, c = divmod(idx, 2)
        x0 = pad + c * (lw + pad)
        y0 = pad + r * (lh + hdr + pad)
        info = report["lods"][lname]
        pct = 100.0 * info["tris"] / lod0_tris
        ld.text(
            (x0 + 4, y0 + 10),
            f"{lname}  —  {info['tris']:,} tris ({pct:.1f}%)  |  {info['parts']} objects ({info['unique_meshes']} unique meshes)",
            fill=(128, 240, 192),
            font=font_sm,
        )
        p = os.path.join(cfg.RENDERS_DIR, f"lod_panel_{lname}.png")
        if os.path.isfile(p):
            l_sheet.paste(Image.open(p).convert("RGB").resize((lw, lh), Image.Resampling.LANCZOS), (x0, y0 + hdr))
    l_out = os.path.join(cfg.RENDERS_DIR, "lod_comparison_sheet.png")
    l_sheet.save(l_out)
    core.log(f"[Sheets] Composed {v_out} & {l_out}")


def _resolve_asset_sets(meshes: list[bpy.types.Object]) -> dict[str, list[bpy.types.Object]]:
    groups: dict[str, list[bpy.types.Object]] = {}
    for ob in meshes:
        aset = str(ob.get("vf_asset_set", "misc"))
        groups.setdefault(aset, []).append(ob)
    return dict(sorted(groups.items()))


def main() -> int:
    for d in (cfg.TEX_DIR, cfg.VAR_DIR, cfg.LOD_DIR, cfg.EXPORT_DIR, cfg.RENDERS_DIR):
        os.makedirs(d, exist_ok=True)

    sc = bpy.context.scene
    backend = bake.enable_cycles_gpu(sc)
    core.log(f"[LaCafe Stage 5-6] Cycles GPU backend active: {backend}")

    # 1. Build clean procedural scene ONCE & pack ALL opaque per-set 2K UV atlases ONCE (bit-identical UVs across all 3 variants!)
    packed_proc_blend = os.path.join(cfg.VAR_DIR, "_classic_procedural_packed.blend")
    classic_blend = os.path.join(cfg.VAR_DIR, "la_cafe_classic_ocean_dr.blend")

    build_la_cafe.build_scene(palette_overrides=None, save_blend=False, export_glb=False)
    root_col = bpy.data.collections.get("LaCafe")
    meshes = [o for o in root_col.all_objects if o.type == "MESH" and o.get("sc_part")]
    set_groups = _resolve_asset_sets(meshes)
    core.log(f"[Stage 5] Packing dedicated 2048x2048 UV atlases for {len(set_groups)} asset sets ({len(meshes)} objects)")
    for aset, grp in set_groups.items():
        if aset in SKIP_BAKE_SETS:
            continue
        prepare_set_uvs(aset, grp)
    bpy.ops.wm.save_as_mainfile(filepath=packed_proc_blend)

    shared_non_color_cache: dict[str, dict[str, str]] = {}
    report: dict = {"asset": "la_cafe", "backend": backend, "variants": {}, "lods": {}, "export": {}}

    # 2. Bake Classic Ocean Dr (all 14 opaque 2K sets) + Mint & Sunset Coral variants (re-baking only changed Color maps!)
    for vspec in VARIANTS:
        slug = vspec["slug"]
        re_bake = vspec["re_bake_sets"]
        core.log(f"=== Stage 5 Baking Variant: {slug} ===")

        if slug != "classic_ocean_dr":
            bpy.ops.wm.open_mainfile(filepath=packed_proc_blend)
            sc = bpy.context.scene
            bake.enable_cycles_gpu(sc)
            root_col = bpy.data.collections.get("LaCafe")
            meshes = [o for o in root_col.all_objects if o.type == "MESH" and o.get("sc_part")]
            set_groups = _resolve_asset_sets(meshes)

            unique_reps = _unique_mesh_reps(meshes)
            slot_names_by_me = {
                ob.data.name: [m.name if m is not None else None for m in ob.data.materials]
                for ob in unique_reps
            }
            new_lib = scene_mats.build_materials(vspec["palette"])
            mat_by_name = {mat.name: mat for mat in new_lib.values()}
            for ob in unique_reps:
                me = ob.data
                for i, mname in enumerate(slot_names_by_me[me.name]):
                    if mname and mname in mat_by_name:
                        me.materials[i] = mat_by_name[mname]

        tex_manifest: dict[str, dict[str, str]] = {}
        for aset, grp in set_groups.items():
            if aset in SKIP_BAKE_SETS:
                continue

            if slug != "classic_ocean_dr" and re_bake is not None and aset not in re_bake:
                tpaths = dict(report["variants"]["classic_ocean_dr"]["textures"][aset])
            else:
                shared_nc = shared_non_color_cache.get(aset)
                tpaths = bake_asset_set(
                    sc, grp, slug, aset,
                    res=2048,
                    shared_non_color=shared_nc,
                    isolate_for_ao=(aset in INSTANCED_AO_ISOLATE_SETS),
                    bake_emission=(aset in EMISSIVE_SETS),
                )
                if aset not in shared_non_color_cache:
                    shared_non_color_cache[aset] = {k: v for k, v in tpaths.items() if k != "Color"}

            if aset in ("signage_awnings", "patio_umbrellas"):
                sp_ior = 0.08  # Keep baked matte canvas & awnings glare-free!
            elif aset == "botanicals":
                sp_ior = 0.18
            elif aset in ("patio_table", "int_bar", "int_barstool", "int_lighting", "int_gallery_art"):
                sp_ior = 0.36
            else:
                sp_ior = 0.24

            bmat = make_baked_pbr_material(f"M_LaCafe_{slug}_{aset}_Baked", tpaths, spec_ior=sp_ior)
            assign_baked_and_strip_graphic_uv(grp, bmat)
            tex_manifest[aset] = tpaths

        # Export baked variant GLB
        glb_var = os.path.join(cfg.VAR_DIR, f"la_cafe_{slug}.glb")
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in meshes:
            o.select_set(True)
        bpy.context.view_layer.objects.active = meshes[0]
        bpy.ops.export_scene.gltf(filepath=glb_var, use_selection=True, export_format="GLB", export_apply=True)
        for o in meshes:
            o.select_set(False)

        if slug == "classic_ocean_dr":
            bpy.ops.wm.save_as_mainfile(filepath=classic_blend)

        # Render variant hero + baked proof renders (on hero classic_ocean_dr)
        lcol = _setup_variant_lighting(sc, vspec["lighting"])
        _render_cam(
            sc, lcol, (16.2, 16.8, 2.25), (0.6, 0.6, 4.35), 24.0,
            os.path.join(cfg.RENDERS_DIR, f"variant_{slug}.png"), w=1280, h=760, samples=48,
        )
        if slug == "classic_ocean_dr":
            shutil.copy2(
                os.path.join(cfg.RENDERS_DIR, f"variant_{slug}.png"),
                os.path.join(cfg.RENDERS_DIR, "baked_hero_se_corner.png"),
            )
            _render_cam(
                sc, lcol, (0.2, 19.6, 2.15), (0.0, 2.2, 4.55), 24.0,
                os.path.join(cfg.RENDERS_DIR, "baked_front_ocean_dr.png"), w=1280, h=760, samples=48,
            )
            _render_cam(
                sc, lcol, (2.65, 8.20, 1.48), (1.05, 5.40, 0.92), 38.0,
                os.path.join(cfg.RENDERS_DIR, "baked_closeup.png"), w=1280, h=760, samples=56,
            )
            _render_cam(
                sc, lcol, (4.55, 7.65, 1.32), (3.10, 6.75, 0.80), 50.0,
                os.path.join(cfg.RENDERS_DIR, "baked_macro_bistro.png"), w=1280, h=760, samples=56,
            )
            _render_cam(
                sc, lcol, (11.65, 11.15, 1.85), (7.65, 7.15, 0.55), 32.0,
                os.path.join(cfg.RENDERS_DIR, "baked_macro_curb.png"), w=1280, h=760, samples=56,
            )
            _render_cam(
                sc, lcol, (2.65, 1.35, 1.58), (-2.65, -3.95, 1.48), 24.0,
                os.path.join(cfg.RENDERS_DIR, "baked_interior_bar.png"), w=1280, h=760, samples=56,
            )
            _render_cam(
                sc, lcol, (-1.10, 1.45, 1.65), (-6.35, -0.45, 1.75), 26.0,
                os.path.join(cfg.RENDERS_DIR, "baked_interior_gallery.png"), w=1280, h=760, samples=56,
            )
        core.clear_collection(lcol)
        bpy.data.collections.remove(lcol)

        report["variants"][slug] = {
            "label": vspec["label"],
            "glb": f"variants/la_cafe_{slug}.glb",
            "render": f"renders/variant_{slug}.png",
            "textures": tex_manifest,
        }

    # 3. Stage 6: Reload clean baked classic_ocean_dr -> Instance-Aware LOD0..LOD3 + Save Clean Master `.blend` (0 `_src`!)
    bpy.ops.wm.open_mainfile(filepath=classic_blend)
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    root_col = bpy.data.collections.get("LaCafe")
    lod0_objs = [o for o in root_col.all_objects if o.type == "MESH" and o.get("sc_part")]

    glb_lod0 = os.path.join(cfg.LOD_DIR, "la_cafe_LOD0.glb")
    shutil.copy2(os.path.join(cfg.VAR_DIR, "la_cafe_classic_ocean_dr.glb"), glb_lod0)

    lod_summary = build_instanced_lod_chain(lod0_objs)
    report["lods"] = lod_summary

    # Render LOD0..LOD3 side-by-side panels from identical hero angle
    lcol = _setup_variant_lighting(sc, "midday")
    lod_cols = {
        "LOD0": root_col,
        "LOD1": bpy.data.collections.get("LaCafe_LOD1"),
        "LOD2": bpy.data.collections.get("LaCafe_LOD2"),
        "LOD3": bpy.data.collections.get("LaCafe_LOD3"),
    }
    for lname in ("LOD0", "LOD1", "LOD2", "LOD3"):
        for k, c_ref in lod_cols.items():
            if c_ref is not None:
                _set_col_tree_visible(c_ref, k == lname)
        _render_cam(
            sc, lcol, (16.2, 16.8, 2.25), (0.6, 0.6, 4.35), 24.0,
            os.path.join(cfg.RENDERS_DIR, f"lod_panel_{lname}.png"), w=960, h=560, samples=32,
        )
    for k, c_ref in lod_cols.items():
        if c_ref is not None:
            _set_col_tree_visible(c_ref, k == "LOD0")
    core.clear_collection(lcol)
    bpy.data.collections.remove(lcol)

    # Save CLEAN master `.blend` (with all 4 LOD collections and ZERO `_src` Outliner suffixes!) BEFORE Roblox export!
    master_blend = os.path.join(THIS_DIR, "la_cafe.blend")
    master_glb = os.path.join(THIS_DIR, "la_cafe.glb")
    lods_blend = os.path.join(THIS_DIR, "la_cafe_variants_lods.blend")
    bpy.ops.wm.save_as_mainfile(filepath=master_blend)
    shutil.copy2(master_blend, lods_blend)
    shutil.copy2(glb_lod0, master_glb)

    # 4. Clean Roblox Studio Export preserving ALL per-set 2K PBR texture maps (`TEXTURE_SETS`)!
    exp_tex_dir = os.path.join(cfg.EXPORT_DIR, "textures")
    os.makedirs(exp_tex_dir, exist_ok=True)
    exp_tex_manifest: dict[str, dict[str, str]] = {}
    for aset, tdict in report["variants"]["classic_ocean_dr"]["textures"].items():
        exp_tex_manifest[aset] = {}
        for map_k, src_p in tdict.items():
            dst_p = os.path.join(exp_tex_dir, os.path.basename(src_p))
            shutil.copy2(src_p, dst_p)
            exp_tex_manifest[aset][map_k] = f"textures/{os.path.basename(src_p)}"

    lo, hi = core.world_bbox(lod0_objs)
    hero_mat = bpy.data.materials.get("M_LaCafe_classic_ocean_dr_arch_shell_Baked")
    baked_mats_by_set = {
        aset: bpy.data.materials.get(f"M_LaCafe_classic_ocean_dr_{aset}_Baked")
        for aset in exp_tex_manifest
        if bpy.data.materials.get(f"M_LaCafe_classic_ocean_dr_{aset}_Baked") is not None
    }

    # Group instanced sets cleanly into semantic MeshParts (each well below limits) while keeping hero parts standalone
    grouped: dict[str, tuple[str, list[bpy.types.Object]]] = {}
    for ob in lod0_objs:
        aset = str(ob.get("vf_asset_set", "misc"))
        if ob.get("vf_instanced"):
            gname = {
                "patio_chair": "LaCafe_PatioAndIntChairs",
                "patio_table": "LaCafe_BistroTables",
                "patio_umbrellas": "LaCafe_MarketUmbrellas",
                "int_barstool": "LaCafe_Barstools",
                "int_lighting": "LaCafe_LightingFixtures",
                "botanicals": "LaCafe_PottedPlantsAndTrees",
            }.get(aset, ob.name)
        else:
            gname = ob.name
        if gname not in grouped:
            grouped[gname] = (aset, [])
        grouped[gname][1].append(ob)

    rbx_parts = [
        dict(
            name=gname,
            objects=gobjs,
            role="glass" if aset == "arch_glass" else f"baked_{aset}",
            texture_set=None if aset == "arch_glass" else aset,
            collide=(aset in {"arch_shell", "arch_breeze", "street_sidewalk", "patio_host", "int_bar"}),
            render_fidelity="Precise" if aset in {"arch_shell", "signage_awnings", "patio_host", "int_bar", "int_gallery_art"} else "Automatic",
        )
        for gname, (aset, gobjs) in grouped.items()
    ]
    exp_res = vf_export.export_roblox(
        "LaCafe",
        cfg.EXPORT_DIR,
        rbx_parts,
        source_collection=root_col,
        primary=dict(name="LaCafeRoot", center=(lo + hi) * 0.5, size=(hi - lo)),
        reference="LaCafe_BuildingShell",
        attributes={"cafeName": "La Cafe", "architecturalStyle": "Miami Beach MiMo / Art Deco"},
        tags=["Architecture", "Cafe", "LaCafe", "SouthBeach", "VelumForge"],
        prebaked_material=hero_mat,
        prebaked_textures=exp_tex_manifest.get("arch_shell", {}),
        prebaked_texture_sets=exp_tex_manifest,
        prebaked_materials_by_set=baked_mats_by_set,
        extra_manifest={"texture_sets": exp_tex_manifest, "lods": lod_summary},
        max_tris=2_000_000,
    )
    report["export"] = {
        "fbx": "export/LaCafe.fbx",
        "manifest": "export/LaCafe.manifest.json",
        "setup_luau": "export/LaCafe.studio_setup.luau",
        "total_tris": exp_res["data"]["totalTris"],
        "parts": len(exp_res["data"]["parts"]),
    }

    # Remove temporary procedural staging blend
    if os.path.isfile(packed_proc_blend):
        try:
            os.remove(packed_proc_blend)
        except OSError:
            pass

    # Compose side-by-side variant lineup & LOD comparison sheets
    _compose_sheets(report)

    rep_path = os.path.join(THIS_DIR, "variants_and_lods_report.json")
    with open(rep_path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)

    # 5. Sync clean master deliverables to Desktop showcase output (`core.DESIGN_OUTPUT_DIR/la_cafe`)
    out_desktop = os.path.join(core.DESIGN_OUTPUT_DIR, "la_cafe")
    os.makedirs(out_desktop, exist_ok=True)
    for fname in ("la_cafe.blend", "la_cafe.glb", "la_cafe_variants_lods.blend", "variants_and_lods_report.json"):
        src = os.path.join(THIS_DIR, fname)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(out_desktop, fname))
    for sub in ("variants", "lods", "textures", "export", "renders", "reviews"):
        src_d = os.path.join(THIS_DIR, sub)
        dst_d = os.path.join(out_desktop, sub)
        if os.path.isdir(src_d):
            shutil.copytree(src_d, dst_d, dirs_exist_ok=True)
    core.log(f"[Stage 5-6] COMPLETE! Clean deliverables synced to {out_desktop}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
