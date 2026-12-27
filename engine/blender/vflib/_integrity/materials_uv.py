"""Shader mapping, glass separation, single-material, texel-density & UV budget audits (`vflib._integrity.materials_uv`)."""
from __future__ import annotations

import json
import math
import os
import sys

from ._zones import (
    dominant_zone_for_faces,
    emit_diagnostic,
    faces_world_centroid_and_bbox_mm,
    format_zone_tag,
    get_scene_scale_factor,
    parse_obj_zone_names,
    points_world_centroid_and_bbox_mm,
    world_pt_to_mm,
)
from ._common import (
    BVHTree,
    Vector,
    _NATURE_CLOTH_ORGANIC_EXACT_TOKENS,
    _NATURE_CLOTH_ORGANIC_SUBSTRS,
    _ORGANIC_SURFACE_EXACT_TOKENS,
    _ORGANIC_SURFACE_SUBSTRS,
    _aabb_overlap,
    _arch_role,
    _bay_door_id,
    _bay_role,
    _build_site_ground_bvh,
    _bvh_from_island,
    _clip_poly_2d,
    _connected_islands_data,
    _dist_point_to_polyline,
    _dist_point_to_segment,
    _edge_dihedral_deg,
    _edge_uv_continuous,
    _faces_2d_overlap_ratio,
    _fit_plane_newell,
    _import_vflib_sibling,
    _infer_detail_class,
    _is_cad_brep_mesh,
    _is_exempt_organic_nature_or_cloth,
    _is_exterior_wall_candidate,
    _is_glass_face,
    _is_glass_island,
    _is_glass_material,
    _is_glass_or_neon_or_helper,
    _is_organic_or_deforming_surface,
    _is_point_strictly_inside_bvh,
    _is_wall_shell_candidate,
    _min_point_cloud_dist,
    _name_tokens,
    _ortho_basis_for_plane,
    _parse_meta_prop,
    _parse_points_2d_prop,
    _parse_points_prop,
    _parse_vec3_prop,
    _point_outside_aabb_dist,
    _poly_area_2d,
    _principal_xy_axes,
    _sample_ground_z_under,
    _split_identifier_tokens,
    _tri_metrics_bm,
    _world_bmesh,
    bmesh,
    bpy,
    core,
    ensure_positive_signed_volume,
    verify_socket_contact,
)


def _mat_has_image_base_color(mat: bpy.types.Material | None) -> bool:
    """Return True if `mat` drives Base Color with a loaded `ShaderNodeTexImage` or is tagged as a label material."""
    if mat is None:
        return False
    if bool(mat.get("vf_product_label_mat")):
        return True
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return False
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return False
    bc = bsdf.inputs.get("Base Color")
    if bc is None or not bc.is_linked:
        return False
    visited = set()
    stack = [lk.from_node for lk in bc.links]
    while stack:
        node = stack.pop()
        if node in visited:
            continue
        visited.add(node)
        if node.type == "TEX_IMAGE" and getattr(node, "image", None) is not None:
            return True
        for inp in node.inputs:
            if inp.is_linked:
                for lk in inp.links:
                    stack.append(lk.from_node)
    return False


def audit_shader_mappings(objs) -> list[str]:
    """Universal Hard-Surface Shader Mapping Audit (HARD QA ERROR).

    Catches 2D procedural masonry/tile nodes (`ShaderNodeTexBrick`, `ShaderNodeTexChecker`)
    fed raw XY `Object`/`Generated` coordinates on vertical wall faces (`±X` / `±Y`), which
    causes vertical stripes on `±X` walls and flat solid smears on `±Y` walls.
    Require `vflib.mats.make_wall_aligned_coords()` (`U=X+Y, V=Z`), rotated mapping, or UV coords!
    """
    violations: list[str] = []
    seen_mats: set[tuple[int, str]] = set()
    dg = bpy.context.evaluated_depsgraph_get()

    def _trace_vector_alignment(vec_sock, depth: int = 8) -> tuple[bool, str]:
        """Return `(is_wall_safe, source_desc)`. True if UV, Z-swapped CombineXYZ, or X/Y-rotated Mapping."""
        if not vec_sock.is_linked:
            return False, "unlinked Generated XY"
        if depth <= 0:
            return True, "complex"
        lk = vec_sock.links[0]
        node = lk.from_node
        out_name = lk.from_socket.name
        if node.type == "UVMAP":
            return True, "UVMap"
        if node.type == "TEX_COORD":
            if out_name == "UV":
                return True, "TexCoord.UV"
            return False, f"TexCoord.{out_name}"
        if node.type == "NEW_GEOMETRY":
            return False, f"Geometry.{out_name}"
        if node.type == "COMBXYZ":
            # Wall-aligned if Y (or X) receives Z from a SeparateXYZ node!
            for ch in ("X", "Y"):
                ch_inp = node.inputs.get(ch)
                if ch_inp and ch_inp.is_linked:
                    src_n = ch_inp.links[0].from_node
                    src_s = ch_inp.links[0].from_socket.name
                    if src_n.type == "SEPXYZ" and src_s == "Z":
                        return True, "WallAligned(Z)"
                    # Also accept Math chain fed by SepXYZ.Z
                    sub_stack = [src_n]
                    sub_seen = set()
                    while sub_stack:
                        sn = sub_stack.pop()
                        if sn in sub_seen:
                            continue
                        sub_seen.add(sn)
                        for sinp in sn.inputs:
                            if sinp.is_linked:
                                flk = sinp.links[0]
                                if flk.from_node.type == "SEPXYZ" and flk.from_socket.name == "Z":
                                    return True, "WallAligned(Z)"
                                sub_stack.append(flk.from_node)
            return False, "CombineXYZ(no Z)"
        if node.type == "MAPPING":
            rot = node.inputs.get("Rotation")
            if rot is not None and not rot.is_linked:
                rx, ry, _rz = rot.default_value
                if abs(float(rx)) >= math.radians(15.0) or abs(float(ry)) >= math.radians(15.0):
                    return True, "RotatedMapping"
            v_in = node.inputs.get("Vector")
            if v_in is not None:
                return _trace_vector_alignment(v_in, depth - 1)
            return False, "Mapping(unlinked)"
        # Any other vector transform: trace upstream Vector input if present
        v_in = node.inputs.get("Vector")
        if v_in is not None:
            return _trace_vector_alignment(v_in, depth - 1)
        return True, node.type

    seen_data: set[int] = set()
    for ob in objs:
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        # Quick pre-check: does object even use any TexBrick or TexChecker material?
        cand_slots: dict[int, bpy.types.Material] = {}
        for si, slot in enumerate(ob.material_slots):
            mat = slot.material
            if mat is None or getattr(mat, "node_tree", None) is None:
                continue
            if any(n.type in ("TEX_BRICK", "TEX_CHECKER") for n in mat.node_tree.nodes):
                cand_slots[si] = mat
        if not cand_slots:
            continue

        # Measure vertical (±X / ±Y) vs total face area per candidate material in world space
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            vert_area_by_slot: dict[int, float] = {}
            tot_area_by_slot: dict[int, float] = {}
            for f in bm.faces:
                if f.material_index not in cand_slots:
                    continue
                fa = float(f.calc_area())
                tot_area_by_slot[f.material_index] = tot_area_by_slot.get(f.material_index, 0.0) + fa
                fn = f.normal
                if fn.length < 0.5:
                    continue
                if abs(fn.z) < 0.35 and (abs(fn.x) > 0.70 or abs(fn.y) > 0.70):
                    vert_area_by_slot[f.material_index] = vert_area_by_slot.get(f.material_index, 0.0) + fa
        finally:
            bm.free()

        for si, mat in cand_slots.items():
            v_a = vert_area_by_slot.get(si, 0.0)
            t_a = max(tot_area_by_slot.get(si, 0.0), 1e-6)
            # Only flag vertical-wall materials (ignore horizontal floor/ceiling slabs whose thin perimeter edges happen to be vertical!)
            if v_a < 0.50 or (v_a / t_a) < 0.35:
                continue
            key = (ptr, mat.name)
            if key in seen_mats:
                continue
            seen_mats.add(key)
            for node in mat.node_tree.nodes:
                if node.type not in ("TEX_BRICK", "TEX_CHECKER"):
                    continue
                if not any(out.is_linked for out in node.outputs):
                    continue
                vec_inp = node.inputs.get("Vector")
                if vec_inp is None:
                    continue
                is_safe, src_desc = _trace_vector_alignment(vec_inp)
                if not is_safe:
                    violations.append(
                        f"{mat.name} on {ob.name}: {node.type} uses raw XY ({src_desc}) on vertical wall faces "
                        f"({vert_area_by_slot[si]:.1f}m² — causes vertical stripes on ±X walls & flat smears on ±Y walls; "
                        f"use vflib.mats.make_wall_aligned_coords() or UV coordinates!)"
                    )
    return violations


def audit_prop_and_texture_quality(objs) -> dict[str, list[str]]:
    """Universal 3D Prop Silhouette & Texture/Texel-Density Quality Audit.

    Enforces two universal quality gates across ALL buildings & prop assets:
    1. **Basic-Shape / Untextured Merchandise Detector (HARD QA ERROR):**
       Audits retail, shelf, cooler, display, grocery, produce, bakery, bar, and merchandise
       fixtures. Flags meshes whose compact product-sized islands (`0.045..0.44 m`) are built
       from untextured basic primitives (blank plain boxes, constant-radius flat cylinders, or
       smooth spheres with zero sculpted silhouette detail and zero printed `ShaderNodeTexImage`
       packaging/label artwork).
    2. **Architectural Tile / Pattern Baked Texel-Density Guard (QA WARNING):**
       Flags large architectural/interior meshes (`>= 40 m²`) where a detailed procedural tile/brick
       material covers `< 8%` of total mesh area (which causes subway tile/brick detail to blur out
       when baked onto a shared 2K atlas; split into its own dedicated mesh & `vf_asset_set`!).
    """
    errors: list[str] = []
    warnings: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return {"errors": errors, "warnings": warnings}

    merch_kw = (
        "gondola", "cooler", "merchandise", "product", "products", "grocery", "produce",
        "bakery", "deli_display", "displaycase", "display_case", "pantry", "liquor",
        "bar_bottles", "shelfstock", "shelf_stock", "retail_display", "store_display",
        "snack_rack", "beverage_rack", "checkout", "stockroom", "pallet",
    )
    merch_excl = (
        "cartcorral", "shoppingcart", "hood",
        "menu", "slicer", "scale", "bollard", "bumper", "backprep", "vending", "ice_merch",
        "shell", "wall", "door", "window", "lighting", "hvac", "skylight",
    )
    packaged_kw = (
        "gondola", "cooler", "merchandise", "product", "grocery", "pantry",
        "shelfstock", "shelf_stock", "liquor", "bar_bottles", "stockroom", "pallet",
    )

    seen_data: set[int] = set()
    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        low = ob.name.lower()
        aset = str(ob.get("vf_asset_set") or "").lower()
        cls = _infer_detail_class(ob)

        # ---- Check 2: Architectural / interior tile texel-density starvation warning ----
        if cls in ("arch_shell", "secondary_prop"):
            tile_slots = {}
            for si, slot in enumerate(ob.material_slots):
                mat = slot.material
                if mat is None or getattr(mat, "node_tree", None) is None:
                    continue
                if bool(mat.get("vf_wall_aligned_tile")) or any(
                    n.type == "TEX_BRICK" and "tile" in mat.name.lower() and "floor" not in mat.name.lower() and "ceil" not in mat.name.lower()
                    for n in mat.node_tree.nodes
                ):
                    tile_slots[si] = mat
            if tile_slots:
                bm_a = _world_bmesh(ob, dg=dg, evaluated=True)
                try:
                    tot_area = sum(float(f.calc_area()) for f in bm_a.faces)
                    if tot_area >= 40.0:
                        for si, mat in tile_slots.items():
                            m_area = sum(float(f.calc_area()) for f in bm_a.faces if f.material_index == si)
                            if m_area >= 0.50:
                                pct = 100.0 * m_area / tot_area
                                if pct < 8.0:
                                    warnings.append(
                                        f"texel-density: {ob.name} material {mat.name} covers only {pct:.1f}% "
                                        f"({m_area:.1f}m² of {tot_area:.1f}m²) — split detailed tile wall into its own "
                                        f"dedicated mesh & vf_asset_set so 2K baking preserves crisp grout joints!"
                                    )
                finally:
                    bm_a.free()

        # ---- Check 1: Merchandise / Product Basic-Shape & Untextured Prop Detector ----
        explicit_prod = bool(ob.get("vf_has_products"))
        is_merch = explicit_prod or (
            any(k in low or k in aset for k in merch_kw) and not any(ex in low for ex in merch_excl)
        )
        if not is_merch:
            continue
        is_shipping_carton_obj = ("shipping_carton" in low) or ("shipping_carton" in aset)
        is_packaged = (explicit_prod or any(k in low or k in aset for k in packaged_kw)) and not is_shipping_carton_obj

        slot_has_img = [_mat_has_image_base_color(s.material) for s in ob.material_slots]
        has_img_sibling = any(
            o is not ob
            and (o.get("vf_split_from") == ob.name or o.name.startswith(ob.name + "_"))
            and any(_mat_has_image_base_color(s.material) for s in o.material_slots)
            for o in meshes
        )
        slot_is_glass = [
            (s.material is not None and ("glass" in s.material.name.lower() or str(s.material.get("sc_role") or "").lower() == "glass"))
            for s in ob.material_slots
        ]

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)
            prod_count = 0
            textured_count = 0
            basic_untextured = 0
            basic_shapes = 0

            for isl in isls:
                dims = isl["dims"]
                max_d = max(float(dims.x), float(dims.y), float(dims.z))
                min_d = min(float(dims.x), float(dims.y), float(dims.z))
                if not (0.045 <= max_d <= 0.44 and min_d >= 0.022):
                    continue
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                iverts = [bm.verts[vi] for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                if len(ifaces) < 4 or not iverts:
                    continue
                # Ignore glass panes
                if all(0 <= f.material_index < len(slot_is_glass) and slot_is_glass[f.material_index] for f in ifaces):
                    continue

                prod_count += 1
                has_img = any(0 <= f.material_index < len(slot_has_img) and slot_has_img[f.material_index] for f in ifaces)
                if has_img:
                    textured_count += 1

                # Classify whether this island is a basic primitive shape (plain box, constant-radius cylinder, or smooth ellipsoid)
                tot_f_area = sum(float(f.calc_area()) for f in ifaces)
                if tot_f_area < 1e-7:
                    continue

                # (a) Basic plain cuboid/box: >= 82% area strictly axis-aligned & single-tier silhouette (<= 32 verts & <= 30 faces)
                ortho_area = sum(
                    float(f.calc_area()) for f in ifaces
                    if f.normal.length > 0.5 and max(abs(f.normal.x), abs(f.normal.y), abs(f.normal.z)) > 0.96
                )
                is_basic_box = (ortho_area / tot_f_area >= 0.82) and (len(iverts) <= 32) and (len(ifaces) <= 30)

                # (b) Basic constant-radius flat cylinder: vertical sides have uniform radial distance from centerline
                is_basic_cyl = False
                if not is_basic_box and float(dims.z) >= 0.05:
                    lo_z, hi_z = float(isl["lo"].z), float(isl["hi"].z)
                    cx_i, cy_i = 0.5 * (float(isl["lo"].x) + float(isl["hi"].x)), 0.5 * (float(isl["lo"].y) + float(isl["hi"].y))
                    side_rads = []
                    mid_verts = 0
                    for v in iverts:
                        fz = (float(v.co.z) - lo_z) / max(1e-6, hi_z - lo_z)
                        rr = math.hypot(float(v.co.x) - cx_i, float(v.co.y) - cy_i)
                        if rr > 0.004:
                            side_rads.append((fz, rr))
                        if 0.12 < fz < 0.88:
                            mid_verts += 1
                    # A plain cylinder has 0 intermediate silhouette rings between z=0 and z=1, OR constant radius across all rings
                    if side_rads:
                        r_max = max(r for _, r in side_rads)
                        r_min = min(r for _, r in side_rads)
                        if (mid_verts == 0 and (r_max - r_min) / max(r_max, 1e-6) < 0.05) or (
                            len(iverts) <= 38 and (r_max - r_min) / max(r_max, 1e-6) < 0.04
                        ):
                            # Confirm it actually has top/bottom horizontal caps (flat cylinder)
                            cap_area = sum(float(f.calc_area()) for f in ifaces if abs(f.normal.z) > 0.95)
                            if cap_area / tot_f_area >= 0.12:
                                is_basic_cyl = True

                # (c) Basic smooth UV-sphere/ellipsoid on produce/food (every vertex satisfies (dx/rx)^2+(dy/ry)^2+(dz/rz)^2 ~= 1)
                is_basic_sphere = False
                if not is_basic_box and not is_basic_cyl and any(k in low for k in ("produce", "fruit", "deli", "bakery")):
                    rx = max(0.01, 0.5 * float(dims.x))
                    ry = max(0.01, 0.5 * float(dims.y))
                    rz = max(0.01, 0.5 * float(dims.z))
                    cen = 0.5 * (isl["lo"] + isl["hi"])
                    errs_q = []
                    for v in iverts:
                        q = ((float(v.co.x) - cen.x) / rx) ** 2 + ((float(v.co.y) - cen.y) / ry) ** 2 + ((float(v.co.z) - cen.z) / rz) ** 2
                        errs_q.append(abs(math.sqrt(max(q, 0.0)) - 1.0))
                    if errs_q and (sum(errs_q) / len(errs_q)) < 0.025 and max(errs_q) < 0.06:
                        is_basic_sphere = True

                if is_basic_box or is_basic_cyl or is_basic_sphere:
                    basic_shapes += 1
                    if not has_img:
                        basic_untextured += 1

            if prod_count >= 6:
                if basic_untextured >= 6 and (basic_untextured / prod_count) >= 0.30:
                    errors.append(
                        f"{ob.name}: {basic_untextured}/{prod_count} product/prop islands are untextured basic primitives "
                        f"(plain boxes/flat cylinders/smooth spheres) — replace with sculpted vflib.props silhouettes "
                        f"(bottles w/ necks & caps, beaded cans, gabled cartons, handled jugs, sculpted produce/bakery) "
                        f"and printed label textures!"
                    )
                elif is_packaged and textured_count == 0 and not has_img_sibling:
                    errors.append(
                        f"{ob.name}: 0/{prod_count} retail merchandise items use printed label/packaging textures — "
                        f"map products onto a crisp vflib.props label atlas (ShaderNodeTexImage) instead of blank flat plastic!"
                    )
                elif is_packaged and basic_shapes >= 6 and (basic_shapes / prod_count) >= 0.55:
                    errors.append(
                        f"{ob.name}: {basic_shapes}/{prod_count} merchandise items are plain basic boxes/flat cylinders "
                        f"without sculpted packaging silhouettes (necks, caps, chime rims, gables, handles, or tucked seams)!"
                    )

            # (d) Buried / sunken product & produce embed audit (catches fruit/items buried > 30% inside solid wood/cabinet blocks!)
            support_boxes = [
                isl for isl in isls
                if float(isl["dims"].x) >= 0.25 and float(isl["dims"].y) >= 0.25 and float(isl["dims"].z) >= 0.045
                and len(isl["faces"]) <= 180
            ]
            if support_boxes and prod_count >= 4:
                buried_cnt = 0
                for isl in isls:
                    d = isl["dims"]
                    max_d = max(float(d.x), float(d.y), float(d.z))
                    min_d = min(float(d.x), float(d.y), float(d.z))
                    if not (0.045 <= max_d <= 0.28 and min_d >= 0.025 and float(d.z) >= 0.035):
                        continue
                    cx_p = 0.5 * (float(isl["lo"].x) + float(isl["hi"].x))
                    cy_p = 0.5 * (float(isl["lo"].y) + float(isl["hi"].y))
                    z0_p, z1_p = float(isl["lo"].z), float(isl["hi"].z)
                    h_p = max(1e-4, z1_p - z0_p)
                    for sb in support_boxes:
                        if sb is isl:
                            continue
                        if (
                            float(sb["lo"].x) + 0.015 <= cx_p <= float(sb["hi"].x) - 0.015
                            and float(sb["lo"].y) + 0.015 <= cy_p <= float(sb["hi"].y) - 0.015
                        ):
                            z_top_s = float(sb["hi"].z)
                            z_bot_s = float(sb["lo"].z)
                            if z0_p < z_top_s and z1_p > z_top_s and z0_p >= z_bot_s - 0.01:
                                embed = z_top_s - z0_p
                                if embed > 0.016 and (embed / h_p) > 0.30:
                                    buried_cnt += 1
                                    break
                if buried_cnt >= 4:
                    errors.append(
                        f"{ob.name}: {buried_cnt} produce/product items are buried > 30% deep inside solid support block(s) — "
                        f"use open hollow crates (vflib.props.add_slatted_produce_crate) and seat items cleanly ON TOP (`resting_on_z=True`)!"
                    )

            # (e) Clipped / wall-embedded product handle guard (catches jug/mug handles trapped inside container body with < 8 mm finger gap!)
            container_isls = [
                isl for isl in isls
                if 0.14 <= float(isl["dims"].z) <= 0.36
                and 0.08 <= float(isl["dims"].x) <= 0.24
                and 0.08 <= float(isl["dims"].y) <= 0.24
                and len(isl["faces"]) >= 32
            ]
            if container_isls:
                clipped_handles = 0
                for hisl in isls:
                    hd = hisl["dims"]
                    h_min = min(float(hd.x), float(hd.y), float(hd.z))
                    h_max = max(float(hd.x), float(hd.y), float(hd.z))
                    if not (0.010 <= h_min <= 0.038 and 0.06 <= h_max <= 0.18 and 0.05 <= float(hd.z) <= 0.18 and len(hisl["faces"]) >= 20):
                        continue
                    h_lo, h_hi = hisl["lo"], hisl["hi"]
                    for cisl in container_isls:
                        if cisl is hisl:
                            continue
                        c_lo, c_hi = cisl["lo"], cisl["hi"]
                        # Handle overlaps container vertically and horizontally on one side
                        if h_hi.z < c_lo.z + 0.03 or h_lo.z > c_hi.z - 0.01:
                            continue
                        if h_hi.x < c_lo.x - 0.04 or h_lo.x > c_hi.x + 0.04 or h_hi.y < c_lo.y - 0.04 or h_lo.y > c_hi.y + 0.04:
                            continue
                        # Measure maximum outward protrusion beyond the container AABB in XY
                        protr_x = max(float(h_hi.x - c_hi.x), float(c_lo.x - h_lo.x))
                        protr_y = max(float(h_hi.y - c_hi.y), float(c_lo.y - h_lo.y))
                        max_protr = max(protr_x, protr_y)
                        # A wall-stabbed jug handle barely pokes out 2..12 mm past the wall instead of clearing >= 16 mm!
                        if -0.005 <= max_protr < 0.014:
                            clipped_handles += 1
                            break
                if clipped_handles >= 2:
                    errors.append(
                        f"{ob.name}: {clipped_handles} container handle(s) clip into / skim their own body wall "
                        f"(protrusion < 14 mm — sweep exterior arched handles cleanly outside the container via vflib.props.add_sculpted_handled_jug)!"
                    )
        finally:
            bm.free()

    return {"errors": errors, "warnings": warnings}


def audit_per_island_normals_and_uvs(objs) -> list[str]:
    """Universal Per-Island Signed-Volume Normal, Twisted-Quad & Zero-UV Collapse Audit (HARD QA ERROR).

    Catches three silent asset bugs across EVERY mesh in any building or prop scene:
      1. Any closed manifold island with negative signed volume (`vol < -1e-6`, inverted inside-out normals).
      2. Severely twisted/bowtie non-planar quads (`dot(n1, n2) < 0.35`, collapsed handles/swept tubes).
      3. UV-mapped / image-textured meshes where `> 8%` (`>= 25` faces) have collapsed zero UV area (`< 1e-9`).
    """
    violations: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    seen_data: set[int] = set()

    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        has_img_mat = any(_mat_has_image_base_color(s.material) for s in ob.material_slots)
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)

            neg_islands = 0
            neg_faces_all = []
            for isl in isls:
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                if len(ifaces) < 4:
                    continue
                is_closed = all(len(e.link_faces) == 2 for f in ifaces for e in f.edges)
                if not is_closed:
                    continue
                ref_p = ifaces[0].verts[0].co
                vol = 0.0
                for cf in ifaces:
                    vs = [v.co - ref_p for v in cf.verts]
                    v0 = vs[0]
                    for i in range(1, len(vs) - 1):
                        vol += float(v0.dot(vs[i].cross(vs[i + 1]))) / 6.0
                if vol < -1e-8:
                    neg_islands += 1
                    neg_faces_all.extend(ifaces)
            if neg_islands > 0:
                z_id, z_lbl = dominant_zone_for_faces(ob, bm, neg_faces_all)
                cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(neg_faces_all)
                msg_inv = (
                    f"{ob.name}: {neg_islands} closed island(s) have inverted inside-out normals (negative signed volume) — "
                    f"fix outward face winding / run ensure_all_islands_outward()!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                violations.append(msg_inv)
                emit_diagnostic(
                    audit="island-normal-uv-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[z_id] if z_id > 0 else [],
                    count=neg_islands,
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail="inverted inside-out closed island(s)",
                )

            twisted_q = 0
            twisted_faces = []
            for f in bm.faces:
                if len(f.verts) == 4:
                    v0, v1, v2, v3 = [v.co for v in f.verts]
                    n1 = (v1 - v0).cross(v2 - v0)
                    n2 = (v2 - v0).cross(v3 - v0)
                    if n1.length > 1e-8 and n2.length > 1e-8 and float(n1.normalized().dot(n2.normalized())) < 0.35:
                        twisted_q += 1
                        twisted_faces.append(f)
            if twisted_q >= 4:
                z_id, z_lbl = dominant_zone_for_faces(ob, bm, twisted_faces)
                cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(twisted_faces)
                violations.append(
                    f"{ob.name}: {twisted_q} severely twisted/bowtie non-planar quads (broken swept tube/handle geometry)!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="island-normal-uv-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[z_id] if z_id > 0 else [],
                    count=twisted_q,
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail="severely twisted/bowtie non-planar quads",
                )

            if has_img_mat and len(bm.faces) >= 40:
                uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
                # Only check UVMap zero-area when UVMap is actually consumed by a baked/image shader (not procedural GraphicUV-only)
                uses_uvmap = False
                for s in ob.material_slots:
                    m = s.material
                    if m is None or getattr(m, "node_tree", None) is None:
                        continue
                    has_tex = any(n.type == "TEX_IMAGE" and getattr(n, "image", None) is not None for n in m.node_tree.nodes)
                    uses_graphic_only = any(
                        n.type == "UVMAP" and str(getattr(n, "uv_map", "") or "") == "GraphicUV"
                        for n in m.node_tree.nodes
                    )
                    if has_tex and not uses_graphic_only:
                        uses_uvmap = True
                        break
                if uses_uvmap and uv_lay is not None:
                    zero_uv = 0
                    zero_uv_faces = []
                    for f in bm.faces:
                        uvs = [l[uv_lay].uv for l in f.loops]
                        if len(uvs) < 3:
                            continue
                        ua = 0.0
                        for i in range(1, len(uvs) - 1):
                            ua += abs(
                                (uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y)
                                - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y)
                            ) * 0.5
                        if ua < 1e-9:
                            zero_uv += 1
                            zero_uv_faces.append(f)
                    pct_z = 100.0 * zero_uv / len(bm.faces)
                    if zero_uv >= 25 and pct_z > 8.0:
                        z_id, z_lbl = dominant_zone_for_faces(ob, bm, zero_uv_faces)
                        cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(zero_uv_faces)
                        violations.append(
                            f"{ob.name}: {zero_uv}/{len(bm.faces)} faces ({pct_z:.1f}%) have collapsed ZERO UV area on UVMap — "
                            f"fix UV packing scale ratio so small hardware/bevel islands are not crushed!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="island-normal-uv-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=zero_uv,
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"{zero_uv}/{len(bm.faces)} ({pct_z:.1f}%) collapsed ZERO_UV faces",
                        )
        finally:
            bm.free()

    return violations


def _is_transparent_glass_material(mat) -> bool:
    """Return True if `mat` is a transparent glass material (`SM_Glass_*` / `Alpha < 0.9` / `Transmission > 0.3`)."""
    if mat is None:
        return False
    if str(mat.get("sc_role") or "").strip().lower() == "glass":
        return True
    low = mat.name.lower()
    if any(ex in low for ex in ("frame", "mullion", "anodiz", "metal", "alum", "steel", "stucco", "concrete", "wood", "trim", "gasket", "seal")):
        return False
    if low.startswith("sm_glass") or "glass" in low or "glazing" in low or "windshield" in low:
        return True
    nt = getattr(mat, "node_tree", None)
    if getattr(mat, "use_nodes", False) and nt is not None:
        for node in nt.nodes:
            if node.type == "BSDF_PRINCIPLED":
                tr = node.inputs.get("Transmission Weight") or node.inputs.get("Transmission")
                if tr is not None and not tr.is_linked and float(tr.default_value) > 0.30:
                    return True
                al = node.inputs.get("Alpha")
                if al is not None and not al.is_linked and float(al.default_value) < 0.90:
                    return True
    return False


def audit_glass_material_separation(objs) -> list[str]:
    """Reject any mesh mixing transparent glass materials with opaque structural/frame materials on the SAME object.

    Guarantees architectural windows, door leaves, skylights, coolers, display cases, and vehicle
    windshields keep glass on separate pure-glass `*_Glass` meshes (respecting neon bulbs & botanicals).
    """
    violations: list[str] = []
    if bpy is None:
        return violations
    seen_data: set[int] = set()
    for ob in (objs or []):
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            continue
        if str(ob.get("sc_role") or "").strip().lower() == "neon" or bool(ob.get("vf_is_bulb")):
            continue
        if _infer_detail_class(ob) == "botanical":
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        slots = ob.material_slots
        if len(slots) < 2:
            continue
        n_polys = len(ob.data.polygons)
        mat_idx = [0] * n_polys
        ob.data.polygons.foreach_get("material_index", mat_idx)
        used = sorted(set(mat_idx))
        if len(used) < 2:
            continue

        glass_names: list[str] = []
        opaque_names: list[str] = []
        for si in used:
            mat = slots[si].material if 0 <= si < len(slots) else None
            if mat is None:
                opaque_names.append(f"<empty:{si}>")
            elif _is_transparent_glass_material(mat):
                glass_names.append(mat.name)
            else:
                opaque_names.append(mat.name)

        if glass_names and opaque_names:
            violations.append(
                f"{ob.name}: mixes transparent glass material(s) {glass_names} with opaque material(s) "
                f"{opaque_names} on the SAME mesh object — separate glazing into a pure-glass *_Glass object (sc_role='glass')!"
            )
    return violations


def _is_preserved_label_mat(mat) -> bool:
    if mat is None:
        return False
    if bool(mat.get("vf_product_label_mat")) or bool(mat.get("vf_preserved_label")):
        return True
    low = mat.name.lower()
    return any(
        k in low
        for k in ("product_label", "deli_packaging", "shipping_carton", "scale_dial", "label_atlas")
    )


def _is_baked_pbr_mat(mat) -> bool:
    if mat is None:
        return False
    low = mat.name.lower()
    if low.endswith("_baked"):
        return True
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return False
    tex_imgs = [n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image is not None]
    if len(tex_imgs) >= 3 and any(n.type == "NORMAL_MAP" for n in nt.nodes):
        return True
    return False


def audit_single_material_per_object(objs, *, baked_only: bool = False) -> list[str]:
    """Ensure mesh objects do not mix incompatible or uncollapsed multiple materials on one object.

    - Post-bake / Export (`baked_only=True`, or any object already using baked PBR maps):
      EVERY mesh object must use strictly `<= 1` material (`len(used_slots) <= 1`).
    - Pre-bake (`baked_only=False`):
      Procedural fixture materials that bake into one shared atlas are allowed together,
      while mixing a dedicated preserved label/packaging/carton/dial atlas with other materials
      on the same mesh is flagged immediately so Stage 2/4 keeps them as separate objects.
    (Glass+opaque mixing is checked by `audit_glass_material_separation`.)
    """
    violations: list[str] = []
    if bpy is None:
        return violations
    seen_data: set[int] = set()
    seen_em_mats: set[int] = set()
    for ob in (objs or []):
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            continue
        if bool(getattr(ob, "hide_render", False)):
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        slots = ob.material_slots
        if len(slots) == 0:
            continue
        n_polys = len(ob.data.polygons)
        mat_idx = [0] * n_polys
        ob.data.polygons.foreach_get("material_index", mat_idx)
        used = sorted(set(mat_idx))
        for si in used:
            m = slots[si].material if 0 <= si < len(slots) else None
            if m is not None and m.as_pointer() not in seen_em_mats and _is_baked_pbr_mat(m):
                seen_em_mats.add(m.as_pointer())
                bsdf = (
                    next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                    if getattr(m, "node_tree", None) is not None
                    else None
                )
                em_inp = bsdf.inputs.get("Emission Color") if bsdf is not None else None
                if em_inp is not None and em_inp.is_linked:
                    violations.append(
                        f"{m.name}: baked PBR material links Principled BSDF.Emission Color to a texture — "
                        f"disconnect Emission Color so Roblox FBX SurfaceAppearance imports ColorMap cleanly!"
                    )
        if len(used) < 2:
            if baked_only and len(slots) > 1:
                slot_names = [s.material.name if s.material is not None else "<empty>" for s in slots]
                violations.append(
                    f"{ob.name}: carries {len(slots)} material slots {slot_names} (unused extra slots) — "
                    f"prune/split via vflib.bake.split_objects_by_material so every object has strictly 1 material slot!"
                )
            continue

        used_mats = [slots[si].material if 0 <= si < len(slots) else None for si in used]
        names = [m.name if m is not None else f"<empty:{si}>" for si, m in zip(used, used_mats)]
        # Skip pure glass+opaque already reported by audit_glass_material_separation when pre-bake
        has_glass = any(m is not None and _is_transparent_glass_material(m) for m in used_mats)
        has_opaque = any(m is None or not _is_transparent_glass_material(m) for m in used_mats)
        if has_glass and has_opaque and not baked_only:
            continue

        obj_is_baked = any(_is_baked_pbr_mat(m) for m in used_mats)
        if baked_only or obj_is_baked:
            violations.append(
                f"{ob.name}: uses {len(used)} materials {names} on ONE mesh object — "
                f"separate via vflib.bake.split_objects_by_material (or bake into 1 atlas) so every object has 1 material!"
            )
            continue

        preserved = [m.name for m in used_mats if m is not None and _is_preserved_label_mat(m)]
        others = [m.name for m in used_mats if m is not None and not _is_preserved_label_mat(m)]
        if preserved and others:
            violations.append(
                f"{ob.name}: mixes dedicated texture/label atlas {preserved} with material(s) {others} on ONE mesh — "
                f"split into separate single-material objects via vflib.bake.split_objects_by_material so Roblox/engines keep both textures!"
            )
    return violations


def audit_atlas_texel_density(
    objs,
    *,
    default_res: int = 2048,
    min_multi_px_per_m: float = 55.0,
    warn_multi_px_per_m: float = 80.0,
    pack_eff: float = 0.70,
) -> dict:
    """Detect overcrowded 2K bake atlases where multiple objects dilute UV texel density below crisp thresholds."""
    errors: list[str] = []
    warnings: list[str] = []
    by_set: dict[str, dict] = {}
    if bpy is None:
        return {"errors": errors, "warnings": warnings, "sets": by_set}

    seen_data: set[int] = set()
    for ob in (objs or ()):
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            continue
        if bool(getattr(ob, "hide_render", False)):
            continue
        role = str(ob.get("sc_role") or "").strip().lower()
        if role in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue
        slots = [s.material for s in ob.material_slots if s.material is not None]
        if slots and all(_is_transparent_glass_material(m) or _is_preserved_label_mat(m) for m in slots):
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        # Skip architectural meshes scaled by 4x ARCH_SCALE for texel density if caller passed unnormalized scene
        sc_scale = 1.0
        try:
            sc_scale = max(1e-4, float(bpy.context.scene.get("vf_scene_scale") or 1.0))
        except Exception:
            sc_scale = 1.0
        area = sum(float(p.area) for p in ob.data.polygons) / (sc_scale * sc_scale)
        aset = str(ob.get("vf_asset_set") or "").strip()
        if not aset:
            continue
        rec = by_set.setdefault(aset, {"area": 0.0, "objects": [], "res": int(default_res)})
        rec["area"] += area
        rec["objects"].append((ob.name, area))
        for m in slots:
            if _is_baked_pbr_mat(m) and getattr(m, "node_tree", None) is not None:
                for n in m.node_tree.nodes:
                    if n.type == "TEX_IMAGE" and n.image is not None and n.image.size[0] > 0:
                        rec["res"] = max(int(rec["res"]), int(n.image.size[0]))
                        break

    for aset, rec in sorted(by_set.items()):
        n_obs = len(rec["objects"])
        area = max(1e-6, float(rec["area"]))
        res = max(256, int(rec["res"]))
        px_per_m = math.sqrt((float(res) * float(res) * float(pack_eff)) / area)
        rec["px_per_m"] = round(px_per_m, 1)
        rec["object_count"] = n_obs
        if n_obs >= 2:
            if px_per_m < float(min_multi_px_per_m):
                errors.append(
                    f"atlas '{aset}' packs {n_obs} meshes ({area:.1f} m^2) into one {res}x{res} texture "
                    f"(~{px_per_m:.1f} px/m < {min_multi_px_per_m:.0f} px/m) — split large shells from openings/trim "
                    f"or rebalance with vflib.bake.rebalance_atlas_groups_by_texel_density!"
                )
            elif px_per_m < float(warn_multi_px_per_m):
                warnings.append(
                    f"atlas '{aset}' packs {n_obs} meshes ({area:.1f} m^2) into {res}x{res} "
                    f"(~{px_per_m:.1f} px/m < {warn_multi_px_per_m:.0f} px/m)"
                )
    return {"errors": errors, "warnings": warnings, "sets": by_set}


def _uv_layer_for_image_node(img_node) -> tuple[str | None, bool]:
    """Return `(uv_layer_name, uses_uv_coords)` for a `ShaderNodeTexImage` node."""
    vec_inp = img_node.inputs.get("Vector") if img_node.inputs else None
    if vec_inp is None or not vec_inp.is_linked:
        return ("", True)  # Default Blender UVMap
    visited = set()
    stack = [lk.from_socket for lk in vec_inp.links]
    while stack:
        sock = stack.pop()
        node = sock.node
        if node in visited:
            continue
        visited.add(node)
        if node.type == "UVMAP":
            return (str(getattr(node, "uv_map", "") or ""), True)
        if node.type == "TEX_COORD":
            if sock.name == "UV":
                return ("", True)
            return (None, False)  # Object / Generated / Camera / Normal
        for inp in getattr(node, "inputs", ()):
            if inp.is_linked:
                for lk in inp.links:
                    stack.append(lk.from_socket)
    return ("", True)


def _material_uvmap_images(mat) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]]]:
    """Inspect `mat` node tree -> `(uvmap_base_images, all_uv_images)` as `(img_ptr, img_name, uv_layer_name)`."""
    if mat is None or getattr(mat, "node_tree", None) is None:
        return [], []
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    base_nodes = set()
    if bsdf is not None:
        bc = bsdf.inputs.get("Base Color")
        if bc is not None and bc.is_linked:
            vis = set()
            st = [lk.from_node for lk in bc.links]
            while st:
                nd = st.pop()
                if nd in vis:
                    continue
                vis.add(nd)
                if nd.type == "TEX_IMAGE":
                    base_nodes.add(nd)
                for inp in nd.inputs:
                    if inp.is_linked:
                        for lk in inp.links:
                            st.append(lk.from_node)

    uvmap_imgs: list[tuple[int, str, str]] = []
    all_uv_imgs: list[tuple[int, str, str]] = []
    for n in nt.nodes:
        if n.type != "TEX_IMAGE" or getattr(n, "image", None) is None:
            continue
        uv_name, uses_uv = _uv_layer_for_image_node(n)
        if not uses_uv:
            continue
        img = n.image
        rec = (img.as_pointer(), img.name, uv_name or "")
        all_uv_imgs.append(rec)
        if n in base_nodes and (uv_name or "") in ("", "UVMap"):
            uvmap_imgs.append(rec)
    return uvmap_imgs, all_uv_imgs


def _raster_uv_coverage_pct(uv_tris: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]], res: int = 128) -> tuple[float, float]:
    """Return `(bbox_coverage_pct, raster_coverage_pct)` in `[0, 1]^2`."""
    import numpy as np

    if not uv_tris:
        return 0.0, 0.0
    occ = np.zeros((res, res), dtype=bool)
    u_min = 1.0
    v_min = 1.0
    u_max = 0.0
    v_max = 0.0
    for p0, p1, p2 in uv_tris:
        xs = (p0[0], p1[0], p2[0])
        ys = (p0[1], p1[1], p2[1])
        u0 = max(0.0, min(xs))
        u1 = min(1.0, max(xs))
        v0 = max(0.0, min(ys))
        v1 = min(1.0, max(ys))
        if u1 <= u0 or v1 <= v0:
            continue
        u_min = min(u_min, u0)
        u_max = max(u_max, u1)
        v_min = min(v_min, v0)
        v_max = max(v_max, v1)
        ix0 = max(0, int(u0 * res))
        ix1 = min(res, int(u1 * res) + 1)
        iy0 = max(0, int(v0 * res))
        iy1 = min(res, int(v1 * res) + 1)
        if ix0 >= ix1 or iy0 >= iy1:
            continue
        cx, cy = np.meshgrid((np.arange(ix0, ix1) + 0.5) / res, (np.arange(iy0, iy1) + 0.5) / res, indexing="ij")
        d0 = (p1[0] - p0[0]) * (cy - p0[1]) - (p1[1] - p0[1]) * (cx - p0[0])
        d1 = (p2[0] - p1[0]) * (cy - p1[1]) - (p2[1] - p1[1]) * (cx - p1[0])
        d2 = (p0[0] - p2[0]) * (cy - p2[1]) - (p0[1] - p2[1]) * (cx - p2[0])
        inside = ((d0 >= -1e-6) & (d1 >= -1e-6) & (d2 >= -1e-6)) | ((d0 <= 1e-6) & (d1 <= 1e-6) & (d2 <= 1e-6))
        occ[ix0:ix1, iy0:iy1] |= inside

    bbox_pct = 100.0 * max(0.0, u_max - u_min) * max(0.0, v_max - v_min) if u_max > u_min and v_max > v_min else 0.0
    raster_pct = 100.0 * float(occ.sum()) / float(res * res)
    return round(bbox_pct, 2), round(raster_pct, 2)


def audit_uv_atlas_budget_and_orientation(
    objs,
    *,
    min_coverage_pct: float = 45.0,
    max_hidden_pct: float = 2.0,
) -> dict:
    """Universal Pre-Bake & Baked UV Atlas Budget, Polar-Cap & Signage Handedness Audit (`uv-budget-audit`).

    1. Detects `uv.pack_islands` thin-strip collapse where visible UV bounding coverage `< 45%`
       on baked/`UVMap` image-textured meshes (skips procedural untextured meshes and tiling UVs).
    2. Detects buried/internal hidden faces wasting `> 2%` of atlas UV area.
    3. Detects polar-fan UV singularities on flat horizontal caps (`> 8` radial tris sharing a
       center vertex with `> 0.5` U-jump seam).
    4. Detects inverted `+U/+V` UV handedness (`det(J) < 0`) on signage/plaque/label faces.
    """
    errors: list[str] = []
    warnings: list[str] = []
    per_obj: dict[str, dict] = {}
    if bpy is None:
        return {"errors": errors, "warnings": warnings, "objects": per_obj}

    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    seen_data: set[int] = set()

    # Shared atlas groups keyed by Base Color UVMap image pointer (so multi-object vf_asset_set bakes aggregate cleanly!)
    atlas_groups: dict[tuple[int, str], dict] = {}

    signage_kws = (
        "sign", "signage", "fascia", "plaque", "label", "poster", "menu", "dial",
        "decal", "emblem", "logo", "banner", "graphic", "carton", "packaging",
    )
    shared_catalog_kws = (
        "product_label", "deli_pack", "shipping_carton", "scale_dial", "label_atlas",
    )

    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        if str(ob.get("sc_role") or "").strip().lower() in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            uv_default = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active

            # --- Check 3: Polar-fan UV singularities on flat horizontal caps ---
            polar_caps = 0
            if uv_default is not None:
                for v in bm.verts:
                    if len(v.link_faces) <= 8:
                        continue
                    tri_faces = [f for f in v.link_faces if len(f.verts) == 3 and f.normal.length > 0.5]
                    if len(tri_faces) <= 8:
                        continue
                    if not all(abs(f.normal.z) > 0.85 for f in tri_faces):
                        continue
                    u_vals = [float(lp[uv_default].uv.x) for f in tri_faces for lp in f.loops if lp.vert == v]
                    if u_vals and (max(u_vals) - min(u_vals)) > 0.50:
                        polar_caps += 1
            if polar_caps > 0:
                errors.append(
                    f"{ob.name}: {polar_caps} polar-fan UV singularity on flat horizontal cap "
                    f"(>8 radial tris share a center vertex with >0.5 U-jump seam — use planar (X,Y) UVs for flat caps!)"
                )

            # Inspect per-slot materials for UVMap image textures & signage handedness
            slot_uvmap_img: dict[int, tuple[int, str, str]] = {}
            slot_all_uv_imgs: dict[int, list[tuple[int, str, str]]] = {}
            for si, slot in enumerate(ob.material_slots):
                mat = slot.material
                if mat is None or _is_transparent_glass_material(mat):
                    continue
                base_imgs, all_imgs = _material_uvmap_images(mat)
                if base_imgs:
                    slot_uvmap_img[si] = base_imgs[0]
                if all_imgs:
                    slot_all_uv_imgs[si] = all_imgs

            # --- Check 4: Inverted +U/+V UV handedness on signage/plaque/label faces ---
            ob_low = ob.name.lower()
            aset_low = str(ob.get("vf_asset_set") or "").lower()
            is_sign_obj = any(k in ob_low or k in aset_low for k in signage_kws)
            mirrored_faces = 0
            checked_sign_area = 0.0
            mirrored_sign_area = 0.0
            for f in bm.faces:
                if len(f.verts) < 3 or f.normal.length < 0.5:
                    continue
                si = f.material_index
                mat = ob.material_slots[si].material if 0 <= si < len(ob.material_slots) else None
                mat_low = mat.name.lower() if mat is not None else ""
                imgs_here = slot_all_uv_imgs.get(si, [])
                uses_graphic = any(uvn == "GraphicUV" for _, _, uvn in imgs_here)
                is_sign_face = uses_graphic or (imgs_here and (is_sign_obj or any(k in mat_low for k in signage_kws)))
                if not is_sign_face:
                    continue
                f_area = float(f.calc_area())
                if f_area < 0.0005:
                    continue
                uv_name = next((uvn for _, _, uvn in imgs_here if uvn), "")
                f_uv = (bm.loops.layers.uv.get(uv_name) if uv_name else None) or uv_default
                if f_uv is None:
                    continue

                nw = f.normal.normalized()
                if abs(nw.z) < 0.70:
                    up_v = Vector((0.0, 0.0, 1.0)) - nw.z * nw
                    if up_v.length < 1e-6:
                        continue
                    up_v.normalize()
                    right_v = up_v.cross(nw).normalized()
                else:
                    right_v = Vector((1.0, 0.0, 0.0)) - nw.x * nw
                    if right_v.length < 1e-6:
                        right_v = Vector((0.0, 1.0, 0.0)) - nw.y * nw
                    right_v.normalize()
                    up_v = nw.cross(right_v).normalized()

                l0, l1, l2 = f.loops[0], f.loops[1], f.loops[2]
                p0, p1, p2 = l0.vert.co, l1.vert.co, l2.vert.co
                uv0, uv1, uv2 = l0[f_uv].uv, l1[f_uv].uv, l2[f_uv].uv
                r1, u1 = float((p1 - p0).dot(right_v)), float((p1 - p0).dot(up_v))
                r2, u2 = float((p2 - p0).dot(right_v)), float((p2 - p0).dot(up_v))
                du1, dv1 = float(uv1.x - uv0.x), float(uv1.y - uv0.y)
                du2, dv2 = float(uv2.x - uv0.x), float(uv2.y - uv0.y)
                det_w = r1 * u2 - r2 * u1
                det_uv = du1 * dv2 - du2 * dv1
                if abs(det_w) < 1e-8 or abs(det_uv) < 1e-9:
                    continue
                checked_sign_area += f_area
                if (det_w * det_uv) < 0.0:
                    mirrored_faces += 1
                    mirrored_sign_area += f_area

            if mirrored_faces > 0 and checked_sign_area > 0.0 and (mirrored_sign_area / checked_sign_area) > 0.05:
                errors.append(
                    f"{ob.name}: inverted/mirrored +U/+V UV handedness on {mirrored_faces} signage/plaque/label face(s) "
                    f"(det(J) < 0 — text renders backwards!)"
                )

            # --- Check 1 & 2: Collect UV triangles for UVMap image-textured atlas groups ---
            if slot_uvmap_img and uv_default is not None and len(bm.faces) >= 4:
                # Sample enclosed/hidden faces quickly via raycast when mesh is multi-island or >= 12 faces
                bvh_self = BVHTree.FromBMesh(bm, epsilon=0.0) if len(bm.faces) >= 12 else None
                for f in bm.faces:
                    si = f.material_index
                    img_rec = slot_uvmap_img.get(si)
                    if img_rec is None:
                        continue
                    img_ptr, img_name, _ = img_rec
                    if any(k in img_name.lower() for k in shared_catalog_kws) or bool(ob.get("vf_has_products")):
                        continue
                    pts = [(float(lp[uv_default].uv.x), float(lp[uv_default].uv.y)) for lp in f.loops]
                    if len(pts) < 3:
                        continue
                    grp_key = (img_ptr, img_name)
                    grp = atlas_groups.setdefault(
                        grp_key,
                        {
                            "img_name": img_name,
                            "objects": set(),
                            "tris": [],
                            "total_loops": 0,
                            "oob_loops": 0,
                            "total_uv_area": 0.0,
                            "hidden_uv_area": 0.0,
                            "sample_step": 1,
                        },
                    )
                    grp["objects"].add(ob.name)
                    for px, py in pts:
                        grp["total_loops"] += 1
                        if px < -0.05 or py < -0.05 or px > 1.05 or py > 1.05:
                            grp["oob_loops"] += 1
                    face_uv_area = 0.0
                    for k in range(1, len(pts) - 1):
                        p0, p1, p2 = pts[0], pts[k], pts[k + 1]
                        tri_a = 0.5 * abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1]))
                        face_uv_area += tri_a
                        grp["tris"].append((p0, p1, p2))
                    grp["total_uv_area"] += face_uv_area

                    # Hidden internal face check (outward normal immediately hits back of enclosing shell within 1.5 mm)
                    if bvh_self is not None and face_uv_area > 1e-8 and f.normal.length > 0.5:
                        # Stride large meshes so hidden-face raycast remains < 0.5s
                        if len(bm.faces) <= 400 or (f.index % max(1, len(bm.faces) // 400)) == 0:
                            nrm = f.normal.normalized()
                            cen = f.calc_center_median()
                            hit_loc, hit_n, _hi, _dist = bvh_self.ray_cast(cen + nrm * 0.0003, nrm, 0.0018)
                            if hit_loc is not None and hit_n is not None and float(hit_n.dot(nrm)) < -0.85:
                                grp["hidden_uv_area"] += face_uv_area * (max(1, len(bm.faces) // 400) if len(bm.faces) > 400 else 1)

            per_obj[ob.name] = {
                "polar_caps": polar_caps,
                "mirrored_sign_faces": mirrored_faces,
            }
        finally:
            bm.free()

    for (_img_ptr, img_name), grp in atlas_groups.items():
        if not grp["tris"] or grp["total_loops"] == 0:
            continue
        oob_ratio = grp["oob_loops"] / max(1, grp["total_loops"])
        if oob_ratio > 0.15:
            # Tiling texture (UVs intentionally span outside [0, 1]) -> skip atlas packing coverage check
            continue
        bbox_pct, raster_pct = _raster_uv_coverage_pct(grp["tris"], res=128)
        hidden_pct = min(100.0, 100.0 * grp["hidden_uv_area"] / max(1e-9, grp["total_uv_area"]))
        obj_names = sorted(grp["objects"])
        lbl = obj_names[0] if len(obj_names) == 1 else f"{obj_names[0]}(+{len(obj_names)-1} on {img_name})"
        for oname in obj_names:
            per_obj.setdefault(oname, {}).update(
                {
                    "uv_atlas": img_name,
                    "uv_bbox_coverage_pct": bbox_pct,
                    "uv_raster_coverage_pct": raster_pct,
                    "uv_hidden_pct": round(hidden_pct, 2),
                }
            )
        if bbox_pct < float(min_coverage_pct) or raster_pct < float(min_coverage_pct) * 0.40:
            errors.append(
                f"{lbl}: visible UV atlas coverage on '{img_name}' is only {bbox_pct:.1f}% bbox "
                f"({raster_pct:.1f}% raster) < {min_coverage_pct:.0f}% — fix uv.pack_islands thin-strip collapse / repack islands cleanly!"
            )
        if hidden_pct > float(max_hidden_pct):
            warnings.append(
                f"{lbl}: {hidden_pct:.1f}% UV atlas area on '{img_name}' is wasted on buried internal faces (>{max_hidden_pct:.1f}%)"
            )

    return {"errors": errors, "warnings": warnings, "objects": per_obj}


def audit_micro_prop_realism(
    objs,
    *,
    min_tableware_circle_segs: int = 28,
    min_handrail_tube_segs: int = 20,
    max_curved_rail_chord_m: float = 0.16,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`micro-prop-craft-audit`): Catch boxified tableware, faceted plates/rails & wrong linen materials (v3.2).

    Closes the thin-prop loophole (`2..35 mm`) missed by `audit_prop_and_texture_quality`:
      1. Flat boxified cutlery bars, rectangular napkin bricks, or un-sculpted tableware islands (`<= 36` faces & `>= 85%` ortho).
      2. Faceted polygonal circular plates, bowls, saucers, or wine glasses (`< 28` outer-rim segments).
      3. Forbidden material-role mismatches (e.g. `leather`/`metal`/`wood` assigned to linen napkins!).
      4. Faceted curved balustrade handrails (`< 20` cross-section tube segs OR curved arc chords `> 160 mm`).
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    max_chord = max(0.05, float(max_curved_rail_chord_m)) * sc
    min_tw_segs = max(16, int(min_tableware_circle_segs))
    min_hr_segs = max(12, int(min_handrail_tube_segs))

    tableware_kw = (
        "tableware", "place_setting", "cutlery", "fork", "knife", "spoon", "napkin",
        "plate", "saucer", "bowl", "wine_glass", "glassware", "goblet", "tumbler",
        "dining_set", "silverware", "flatware", "table_set", "linen", "china", "porcelain",
    )
    rail_kw = ("balustr", "handrail", "guardrail", "stair_rail", "mezz_rail", "railing", "banister")
    cloth_kw = ("napkin", "linen", "tablecloth", "cloth_fold")
    forbidden_on_cloth = ("leather", "metal", "steel", "brass", "chrome", "iron", "wood", "walnut", "oak", "concrete", "stone", "brick", "glass")
    ceramic_kw = ("plate", "porcelain", "china", "saucer", "bowl")
    forbidden_on_ceramic = ("leather", "wood", "walnut", "oak", "brick", "concrete", "asphalt")

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_is_bulb"))
        and str(o.get("sc_role") or "").strip().lower() != "neon"
    ]
    if not meshes:
        return []

    violations: list[str] = []
    seen_data: set[int] = set()

    for ob in meshes:
        me_ptr = ob.data.as_pointer()
        if me_ptr in seen_data:
            continue
        seen_data.add(me_ptr)

        low = ob.name.lower()
        aset = str(ob.get("vf_asset_set") or "").lower()
        role = _arch_role(ob)
        is_tw_obj = any(k in low or k in aset for k in tableware_kw)
        is_rail_obj = role in ("balustrade", "railing", "handrail") or any(k in low for k in rail_kw)
        if not is_tw_obj and not is_rail_obj:
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)

            # ---- Part A: Fine-Dining Tableware & Linen Craft Checks ----
            if is_tw_obj:
                box_bad = 0
                box_faces_rep: list[bmesh.types.BMFace] = []
                box_zone_lbl = f"{ob.name}:untagged"
                box_zone_id = 0

                faceted_bad: list[tuple[int, str, int, list[bmesh.types.BMFace]]] = []
                mat_mismatch_seen: set[tuple[str, str]] = set()

                for isl in isls:
                    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                    iverts = [bm.verts[vi] for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                    if len(ifaces) < 4 or len(iverts) < 6:
                        continue
                    dims = isl["dims"]
                    max_d = max(float(dims.x), float(dims.y), float(dims.z))
                    if not (0.025 * sc <= max_d <= 0.48 * sc):
                        continue

                    z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)
                    z_low = f"{low} {z_lbl.lower()}"

                    # (A3) Material-role mismatch check (e.g. leather on linen napkin!)
                    used_mats = set(f.material_index for f in ifaces)
                    for mi in used_mats:
                        mat = ob.material_slots[mi].material if (0 <= mi < len(ob.material_slots)) else None
                        if mat is None:
                            continue
                        m_low = f"{mat.name.lower()} {str(mat.get('vf_material_role') or '').lower()}"
                        is_cloth_isl = any(k in z_lbl.lower() for k in cloth_kw) or (
                            any(k in low for k in cloth_kw) and not any(k in z_lbl.lower() for k in ("plate", "fork", "knife", "glass"))
                        )
                        if is_cloth_isl and any(bk in m_low for bk in forbidden_on_cloth):
                            mkey = (ob.name, mat.name)
                            if mkey not in mat_mismatch_seen:
                                mat_mismatch_seen.add(mkey)
                                cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(ifaces)
                                violations.append(
                                    f"FORBIDDEN MATERIAL ON LINEN/CLOTH on '{ob.name}': material '{mat.name}' "
                                    f"assigned to cloth/napkin zone '{z_lbl}' — use vflib.mats.build_woven_linen_material()!"
                                    + format_zone_tag(z_lbl, cen_mm)
                                )
                                emit_diagnostic(
                                    audit="micro-prop-craft-audit",
                                    severity="error",
                                    obj_name=ob.name,
                                    zone=z_lbl,
                                    zone_ids=[z_id] if z_id > 0 else [],
                                    count=len(ifaces),
                                    centroid_mm=cen_mm,
                                    bbox_mm=bbox_mm,
                                    detail=f"wrong material '{mat.name}' on linen napkin",
                                )
                        is_cer_isl = any(k in z_lbl.lower() for k in ceramic_kw) or (
                            any(k in low for k in ceramic_kw) and not any(k in z_lbl.lower() for k in ("napkin", "fork", "knife", "glass"))
                        )
                        if is_cer_isl and any(bk in m_low for bk in forbidden_on_ceramic):
                            mkey = (ob.name, mat.name)
                            if mkey not in mat_mismatch_seen:
                                mat_mismatch_seen.add(mkey)
                                cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(ifaces)
                                violations.append(
                                    f"FORBIDDEN MATERIAL ON PORCELAIN/PLATE on '{ob.name}': material '{mat.name}' "
                                    f"assigned to ceramic tableware '{z_lbl}' — use vflib.mats.build_glazed_porcelain_material()!"
                                    + format_zone_tag(z_lbl, cen_mm)
                                )
                                emit_diagnostic(
                                    audit="micro-prop-craft-audit",
                                    severity="error",
                                    obj_name=ob.name,
                                    zone=z_lbl,
                                    zone_ids=[z_id] if z_id > 0 else [],
                                    count=len(ifaces),
                                    centroid_mm=cen_mm,
                                    bbox_mm=bbox_mm,
                                    detail=f"wrong material '{mat.name}' on porcelain tableware",
                                )

                    # (A1) Boxified flat-bar cutlery / brick napkin detector (dominant local-ortho basis catches rotated bars!)
                    tot_a = sum(float(f.calc_area()) for f in ifaces)
                    if tot_a > 1e-8:
                        ax0 = max(ifaces, key=lambda f: float(f.calc_area())).normal
                        if ax0.length > 1e-6:
                            ax0 = ax0.normalized()
                            ax1 = None
                            best_a1 = -1.0
                            for f in ifaces:
                                if f.normal.length < 1e-6:
                                    continue
                                nn = f.normal.normalized()
                                if abs(float(nn.dot(ax0))) > 0.30:
                                    continue
                                fa = float(f.calc_area())
                                if fa > best_a1:
                                    proj = nn - ax0 * float(nn.dot(ax0))
                                    if proj.length > 1e-6:
                                        best_a1 = fa
                                        ax1 = proj.normalized()
                            if ax1 is None:
                                ref = Vector((0.0, 0.0, 1.0)) if abs(ax0.z) < 0.9 else Vector((1.0, 0.0, 0.0))
                                ax1 = (ref - ax0 * float(ref.dot(ax0))).normalized()
                            ax2 = ax0.cross(ax1).normalized()
                            ortho_a = sum(
                                float(f.calc_area()) for f in ifaces
                                if f.normal.length > 1e-6
                                and max(
                                    abs(float(f.normal.normalized().dot(ax0))),
                                    abs(float(f.normal.normalized().dot(ax1))),
                                    abs(float(f.normal.normalized().dot(ax2))),
                                ) >= 0.985
                            )
                            ortho_pct = ortho_a / tot_a
                            bevel_e = 0
                            seen_e: set[int] = set()
                            for f in ifaces:
                                for e in f.edges:
                                    if e.index not in seen_e and len(e.link_faces) == 2:
                                        seen_e.add(e.index)
                                        dih = _edge_dihedral_deg(e)
                                        if 5.0 < dih < 80.0:
                                            bevel_e += 1
                            is_flat_box = (
                                (len(ifaces) <= 36 and ortho_pct >= 0.85)
                                or (len(ifaces) <= 60 and bevel_e == 0 and ortho_pct >= 0.92)
                            )
                            if is_flat_box:
                                box_bad += 1
                                if not box_faces_rep:
                                    box_faces_rep = ifaces
                                    box_zone_lbl = z_lbl
                                    box_zone_id = z_id
                                continue

                    # (A2) Faceted circular tableware detector (plates, bowls, saucers, wine glasses `< 28` rim segs)
                    dx, dy, dz = float(dims.x), float(dims.y), float(dims.z)
                    d_xy_max = max(dx, dy)
                    d_xy_min = min(dx, dy)
                    if 0.05 * sc <= d_xy_max <= 0.42 * sc and d_xy_min / max(d_xy_max, 1e-6) >= 0.84 and len(ifaces) >= 12:
                        cx_i = 0.5 * (float(isl["lo"].x) + float(isl["hi"].x))
                        cy_i = 0.5 * (float(isl["lo"].y) + float(isl["hi"].y))
                        v_rads = [
                            (math.hypot(float(v.co.x) - cx_i, float(v.co.y) - cy_i), float(v.co.z), v)
                            for v in iverts
                        ]
                        r_max, z_at_rmax, _ = max(v_rads, key=lambda t: t[0])
                        if r_max >= 0.025 * sc:
                            # Count vertices lying strictly on the single outermost circumferential rim ring
                            rim_vs = [
                                (r_v, v_obj) for r_v, z_v, v_obj in v_rads
                                if r_v >= 0.95 * r_max and abs(z_v - z_at_rmax) <= max(0.0012 * sc, 0.04 * dz)
                            ]
                            # Verify rim is actually circular (radial uniformity < 5% and angular coverage >= 300 deg)
                            if len(rim_vs) >= 6:
                                angs = sorted(
                                    math.atan2(float(v_obj.co.y) - cy_i, float(v_obj.co.x) - cx_i)
                                    for _, v_obj in rim_vs
                                )
                                max_gap = max(
                                    (angs[(k + 1) % len(angs)] - angs[k]) % math.tau for k in range(len(angs))
                                )
                                if (math.tau - max_gap) >= math.radians(300.0):
                                    # Deduplicate vertices at near-identical angles (< 1.5 deg apart)
                                    uniq_angs = [angs[0]]
                                    for a in angs[1:]:
                                        if (a - uniq_angs[-1]) > math.radians(1.5):
                                            uniq_angs.append(a)
                                    if len(uniq_angs) > 1 and (math.tau - (uniq_angs[-1] - uniq_angs[0])) <= math.radians(1.5):
                                        uniq_angs.pop()
                                    ring_segs = len(uniq_angs)
                                    if 6 <= ring_segs < min_tw_segs:
                                        faceted_bad.append((ring_segs, z_lbl, z_id, ifaces))

                if box_bad > 0:
                    cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(box_faces_rep)
                    violations.append(
                        f"BOXIFIED / FLAT-BAR TABLEWARE on '{ob.name}': {box_bad} tableware/cutlery/napkin island(s) "
                        f"are primitive boxes or flat bars (<= 36 faces & >= 85% ortho) — use sculpted "
                        f"vflib.props.add_fine_dining_place_setting_bmesh / add_sculpted_cutlery_fork_bmesh / "
                        f"add_sculpted_cutlery_knife_bmesh / add_folded_linen_napkin_bmesh!"
                        + format_zone_tag(box_zone_lbl, cen_mm)
                    )
                    emit_diagnostic(
                        audit="micro-prop-craft-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=box_zone_lbl,
                        zone_ids=[box_zone_id] if box_zone_id > 0 else [],
                        count=box_bad,
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"{box_bad} boxified flat-bar tableware/napkin island(s)",
                    )
                if faceted_bad:
                    worst_segs, w_zlbl, w_zid, w_faces = min(faceted_bad, key=lambda t: t[0])
                    cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(w_faces)
                    violations.append(
                        f"FACETED CIRCULAR TABLEWARE on '{ob.name}': {len(faceted_bad)} circular plate/bowl/glass "
                        f"island(s) have only {worst_segs} rim segments (< {min_tw_segs} min) — author with "
                        f"vflib.props.add_porcelain_plate_bmesh(segs=36) / add_crystal_wine_glass_bmesh(segs=32)!"
                        + format_zone_tag(w_zlbl, cen_mm)
                    )
                    emit_diagnostic(
                        audit="micro-prop-craft-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=w_zlbl,
                        zone_ids=[w_zid] if w_zid > 0 else [],
                        count=len(faceted_bad),
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"faceted circular tableware ({worst_segs} rim segs < {min_tw_segs})",
                    )

            # ---- Part B: Faceted Curved Handrail Tube & Coarse Polygonal Arc Chord Audit ----
            if is_rail_obj:
                for isl in isls:
                    dims = isl["dims"]
                    d_xy = max(float(dims.x), float(dims.y))
                    if d_xy < 0.45 * sc:
                        continue
                    # Skip vertical posts (`dz / d_xy >= 3.0`) and wide solid walls/slabs
                    if float(dims.z) / max(d_xy, 1e-5) >= 2.2:
                        continue
                    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                    iverts = [bm.verts[vi] for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                    if len(ifaces) < 16 or len(iverts) < 16:
                        continue

                    # Identify tubular handrail geometry: cylindrical quad strip with cross-section rings
                    # Measure cross-section ring segment count via circumferential edge cycle around a mid-rail vertex!
                    iv_set = {v.index for v in iverts}
                    # Collect edge lengths in this island; circumferential tube edges are short (`<= 35 mm*sc`),
                    # longitudinal spine edges are longer (`>= 30 mm*sc`) and perpendicular to circumferential edges!
                    isl_edges = list({e for f in ifaces for e in f.edges})
                    circ_adj: dict[int, list[int]] = {}
                    long_edges: list[bmesh.types.BMEdge] = []
                    for e in isl_edges:
                        elen = float(e.calc_length())
                        if elen < 1e-5:
                            continue
                        if len(e.link_faces) == 2:
                            dih = _edge_dihedral_deg(e)
                            # Along a tube: longitudinal meridian edges have smooth cylindrical dihedral (3..65 deg)
                            # while circumferential cross-section ring edges are nearly coplanar (0..22 deg) and short!
                            if elen <= 0.032 * sc:
                                circ_adj.setdefault(e.verts[0].index, []).append(e.verts[1].index)
                                circ_adj.setdefault(e.verts[1].index, []).append(e.verts[0].index)
                            if elen >= 0.025 * sc and dih >= 2.0:
                                long_edges.append(e)

                    # Trace one clean circular cross-section ring (shortest closed planar circular loop `len >= 4`)
                    detected_ring_segs: int | None = None
                    for start_v, nbrs in list(circ_adj.items())[:80]:
                        if len(nbrs) < 2:
                            continue
                        # Find planar circular cycle using smooth direction continuity
                        for nxt_v in nbrs:
                            path = [start_v, nxt_v]
                            seen_p = {start_v, nxt_v}
                            closed = False
                            for _ in range(48):
                                cur, prev = path[-1], path[-2]
                                d_in = bm.verts[cur].co - bm.verts[prev].co
                                if d_in.length < 1e-8:
                                    break
                                d_in.normalize()
                                best_dot = 0.25
                                pick = None
                                for cand in circ_adj.get(cur, ()):
                                    if cand == prev:
                                        continue
                                    d_out = bm.verts[cand].co - bm.verts[cur].co
                                    if d_out.length < 1e-8:
                                        continue
                                    dot_v = float(d_in.dot(d_out.normalized()))
                                    if cand == start_v and len(path) >= 4 and dot_v > 0.20:
                                        closed = True
                                        break
                                    if cand not in seen_p and dot_v > best_dot:
                                        best_dot = dot_v
                                        pick = cand
                                if closed or pick is None:
                                    break
                                path.append(pick)
                                seen_p.add(pick)
                            if closed and 4 <= len(path) <= 48:
                                pts_r = [bm.verts[vi].co for vi in path]
                                c_r = sum(pts_r, Vector((0.0, 0.0, 0.0))) / float(len(pts_r))
                                rads = [float((p - c_r).length) for p in pts_r]
                                r_mean = sum(rads) / len(rads)
                                if 0.008 * sc <= r_mean <= 0.065 * sc:
                                    if (max(abs(r - r_mean) for r in rads) / max(r_mean, 1e-6)) < 0.12:
                                        detected_ring_segs = len(path)
                                        break
                        if detected_ring_segs is not None:
                            break

                    z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)
                    if detected_ring_segs is not None and detected_ring_segs < min_hr_segs:
                        cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(ifaces)
                        violations.append(
                            f"FACETED HANDRAIL TUBE CROSS-SECTION on '{ob.name}': handrail has only "
                            f"{detected_ring_segs} circumferential segments (< {min_hr_segs} min) — author smooth "
                            f"rails via vflib.arch.add_continuous_balustrade_bmesh(tube_segs=24)!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="micro-prop-craft-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=detected_ring_segs,
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"faceted handrail cross-section ({detected_ring_segs} segs < {min_hr_segs})",
                        )

                    # Check curved arc chord lengths along longitudinal meridian edges (`2.5..42 deg` bend!)
                    long_by_v: dict[int, list[bmesh.types.BMEdge]] = {}
                    for e in long_edges:
                        long_by_v.setdefault(e.verts[0].index, []).append(e)
                        long_by_v.setdefault(e.verts[1].index, []).append(e)

                    worst_chord = 0.0
                    worst_pt = None
                    for vi, elist in long_by_v.items():
                        if len(elist) != 2:
                            continue
                        e0, e1 = elist[0], elist[1]
                        l0, l1 = float(e0.calc_length()), float(e1.calc_length())
                        if max(l0, l1) <= max_chord:
                            continue
                        v_mid = bm.verts[vi]
                        d0 = (v_mid.co - e0.other_vert(v_mid).co)
                        d1 = (e1.other_vert(v_mid).co - v_mid.co)
                        if d0.length < 1e-6 or d1.length < 1e-6:
                            continue
                        cos_b = max(-1.0, min(1.0, float(d0.normalized().dot(d1.normalized()))))
                        bend_deg = math.degrees(math.acos(cos_b))
                        # Curved arc (not dead-straight stair flight < 2.5 deg and not crisp 90 deg miter corner > 45 deg)
                        if 2.5 <= bend_deg <= 45.0:
                            c_len = max(l0, l1)
                            if c_len > worst_chord:
                                worst_chord = c_len
                                worst_pt = v_mid.co.copy()

                    if worst_chord > max_chord and worst_pt is not None:
                        cen_mm = world_pt_to_mm(worst_pt)
                        _, bbox_mm = faces_world_centroid_and_bbox_mm(ifaces)
                        violations.append(
                            f"COARSE CURVED HANDRAIL CHORD on '{ob.name}': curved rail segment chord is "
                            f"{worst_chord / sc * 1000.0:.0f}mm (> {max_curved_rail_chord_m * 1000.0:.0f}mm max) — "
                            f"densify curved rails via vflib.arch.add_continuous_balustrade_bmesh(max_chord_m=0.12)!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="micro-prop-craft-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=1,
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"coarse curved handrail chord {worst_chord / sc * 1000.0:.0f}mm > {max_curved_rail_chord_m * 1000.0:.0f}mm",
                        )
        finally:
            bm.free()

    return violations


def audit_first_try_craft_realism(
    objs,
    *,
    detail_tier: str = "standard",
    asset_kind: str | None = None,
    asset_dir: str | None = None,
    max_curved_uv_seam_frac: float = 0.35,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`first-try-craft-realism-audit`): Universal First-Try Image-7 Realism & Craft Gate across ALL 8 categories (v3.3).

    Prevents low-effort placeholder iterations BEFORE visual review:
      1. Rejects primitive-fallback un-beveled boxes/slabs (`<= 24` faces, `>= 90%` local-ortho, `0` bevel edges)
         on ANY hero prop, furniture, seating, table, fixture, appliance, weapon part, vehicle part, or UGC accessory.
      2. Rejects low-segment faceted curved hero silhouettes (`< 16` standard / `< 20` high/ultra on circular rims >= 8 cm).
      3. Rejects shattered per-face UV seams on smooth curved surfaces (`> 35%` internal UV-seam edges across smooth
         curved edges `1.5° < dihedral < 30°` — directly catching MikkTSpace tangent-flipping normal-map faceting like Image 5!).
      4. Enforces Stage 0 `component_craft_manifest` declared in `<asset_dir>/asset_brief.json` when present.
    """
    tier_low = str(detail_tier or "standard").strip().lower()
    if tier_low == "off":
        return []
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)

    min_curve_segs = 20 if tier_low in ("high", "ultra") else (16 if tier_low == "standard" else 12)
    arch_shell_roles = {
        "wall_shell", "floor", "floor_slab", "slab", "ceiling", "ceiling_slab", "soffit",
        "site_ground", "site_pavement", "plinth", "parapet_coping", "parapet_step", "roof",
        "door_frame", "window_frame", "portal_frame", "skylight", "wall_vent", "curtain_wall",
        "beam", "ceiling_beam", "radial_beam", "pilaster", "sill", "window_sill", "stairwell",
        "bulkhead", "fascia", "core",
    }
    arch_shell_kw = (
        "wall", "floor", "ceiling", "ceil", "soffit", "slab", "roof", "parapet", "coping",
        "plinth", "site_ground", "pavement", "road", "sidewalk", "curb", "apron", "beam",
        "pilaster", "mullion", "sill", "jamb", "frame", "casing", "threshold", "bulkhead",
        "fascia", "stair", "tread", "riser", "core", "shaft", "deck", "terrazzo", "carpet",
        "sign_plate", "plaque", "screen", "window", "door_leaf", "baydoor", "bay_door",
    )
    hero_prop_kw = (
        "chair", "stool", "barstool", "table", "dining", "banquette", "sofa", "couch", "bench",
        "counter", "bar", "pedestal", "rack", "cabinet", "shelf", "display", "lamp", "pendant",
        "sconce", "chandelier", "vase", "bottle", "cup", "mug", "plate", "bowl", "fork", "knife",
        "napkin", "tableware", "furniture", "receiver", "handguard", "grip", "stock", "barrel",
        "optic", "magazine", "trigger", "selector", "hull", "wheel", "seat", "console", "helm",
        "hat", "cap", "helmet", "visor", "handle", "prop", "fixture", "faucet", "sink", "espresso",
    )

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_no_export"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_allow_primitive_fallback"))
        and not bool(o.get("vf_allow_simple_hull"))
    ]
    if not meshes:
        return []

    violations: list[str] = []
    seen_data: set[int] = set()
    kind_low = str(asset_kind or "").strip().lower()

    # Load optional Stage 0 component_craft_manifest from asset_brief.json
    manifest_entries: list[dict] = []
    if asset_dir:
        brief_p = os.path.join(str(asset_dir), "asset_brief.json")
        if os.path.isfile(brief_p):
            try:
                with open(brief_p, encoding="utf-8-sig") as fh:
                    bdoc = json.load(fh)
                raw_m = bdoc.get("component_craft_manifest")
                if isinstance(raw_m, list):
                    manifest_entries = [e for e in raw_m if isinstance(e, dict)]
            except Exception:
                pass

    for ob in meshes:
        me_ptr = ob.data.as_pointer()
        if me_ptr in seen_data:
            continue
        seen_data.add(me_ptr)

        low = ob.name.lower()
        role = _arch_role(ob)
        dcls = _infer_detail_class(ob)
        is_arch_struct = (role in arch_shell_roles) or (dcls == "arch_shell") or (
            any(k in low for k in arch_shell_kw) and not any(k in low for k in ("chair", "table", "stool", "dining", "banquette", "lamp", "sofa", "prop", "furniture"))
        )
        is_hero_prop = (
            dcls in ("hero_prop", "furniture", "cad_hardware")
            or kind_low in ("prop", "weapon", "vehicle", "ugc", "organic", "cad")
            or any(k in low for k in hero_prop_kw)
            or bool(ob.get("vf_ugc_type"))
        )

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            n_faces = len(bm.faces)
            if n_faces < 4:
                continue
            _, isls = _connected_islands_data(bm)
            uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active

            # ---- Check 1: Primitive-Fallback Un-Beveled Box Placeholder on Hero Props/Furniture/Assets ----
            if is_hero_prop and not is_arch_struct and not bool(ob.get("vf_allow_orthogonal_grid")):
                dims_all = Vector((
                    max(float(v.co.x) for v in bm.verts) - min(float(v.co.x) for v in bm.verts),
                    max(float(v.co.y) for v in bm.verts) - min(float(v.co.y) for v in bm.verts),
                    max(float(v.co.z) for v in bm.verts) - min(float(v.co.z) for v in bm.verts),
                ))
                max_d = max(float(dims_all.x), float(dims_all.y), float(dims_all.z))
                if max_d >= 0.08 * sc and n_faces <= 24 and len(isls) <= 2:
                    all_faces = list(bm.faces)
                    tot_a = sum(float(f.calc_area()) for f in all_faces)
                    if tot_a > 1e-8:
                        ax0 = max(all_faces, key=lambda f: float(f.calc_area())).normal
                        if ax0.length > 1e-6:
                            ax0 = ax0.normalized()
                            ax1 = None
                            best_a1 = -1.0
                            for f in all_faces:
                                if f.normal.length < 1e-6:
                                    continue
                                nn = f.normal.normalized()
                                if abs(float(nn.dot(ax0))) > 0.30:
                                    continue
                                fa = float(f.calc_area())
                                if fa > best_a1:
                                    proj = nn - ax0 * float(nn.dot(ax0))
                                    if proj.length > 1e-6:
                                        best_a1 = fa
                                        ax1 = proj.normalized()
                            if ax1 is None:
                                ref = Vector((0.0, 0.0, 1.0)) if abs(ax0.z) < 0.9 else Vector((1.0, 0.0, 0.0))
                                ax1 = (ref - ax0 * float(ref.dot(ax0))).normalized()
                            ax2 = ax0.cross(ax1).normalized()
                            ortho_a = sum(
                                float(f.calc_area()) for f in all_faces
                                if f.normal.length > 1e-6
                                and max(
                                    abs(float(f.normal.normalized().dot(ax0))),
                                    abs(float(f.normal.normalized().dot(ax1))),
                                    abs(float(f.normal.normalized().dot(ax2))),
                                ) >= 0.985
                            )
                            bevel_e = sum(
                                1 for e in bm.edges
                                if len(e.link_faces) == 2 and (5.0 < _edge_dihedral_deg(e) < 80.0)
                            )
                            if (ortho_a / tot_a) >= 0.90 and bevel_e == 0:
                                z_id, z_lbl = dominant_zone_for_faces(ob, bm, all_faces)
                                cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(all_faces)
                                violations.append(
                                    f"PRIMITIVE-FALLBACK PLACEHOLDER MESH on '{ob.name}': hero asset/prop has only "
                                    f"{n_faces} faces, 0 bevels, and {ortho_a / tot_a * 100.0:.0f}% orthogonal box faces "
                                    f"— build real sculpted multi-part anatomy from Iteration 1 (Image-7 craft standard)!"
                                    + format_zone_tag(z_lbl, cen_mm)
                                )
                                emit_diagnostic(
                                    audit="first-try-craft-realism-audit",
                                    severity="error",
                                    obj_name=ob.name,
                                    zone=z_lbl,
                                    zone_ids=[z_id] if z_id > 0 else [],
                                    count=n_faces,
                                    centroid_mm=cen_mm,
                                    bbox_mm=bbox_mm,
                                    detail=f"primitive-fallback box ({n_faces} faces, 0 bevels, {ortho_a / tot_a * 100.0:.0f}% ortho)",
                                )

            # ---- Check 2: Faceted Circular Hero Silhouettes (`< 16` std / `< 20` high) ----
            if is_hero_prop and not is_arch_struct:
                for isl in isls:
                    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                    iverts = [bm.verts[vi] for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                    if len(ifaces) < 8 or len(iverts) < 12:
                        continue
                    dims = isl["dims"]
                    d_xy_max = max(float(dims.x), float(dims.y))
                    d_xy_min = min(float(dims.x), float(dims.y))
                    if d_xy_max < 0.08 * sc or d_xy_min / max(d_xy_max, 1e-6) < 0.86:
                        continue
                    req_s = min_curve_segs if d_xy_max >= 0.18 * sc else min(16, min_curve_segs)
                    cx_i = 0.5 * (float(isl["lo"].x) + float(isl["hi"].x))
                    cy_i = 0.5 * (float(isl["lo"].y) + float(isl["hi"].y))
                    v_rads = [(math.hypot(float(v.co.x) - cx_i, float(v.co.y) - cy_i), float(v.co.z), v) for v in iverts]
                    r_max, z_at_rmax, _ = max(v_rads, key=lambda t: t[0])
                    if r_max < 0.04 * sc:
                        continue
                    rim_vs = [
                        (r_v, v_obj) for r_v, z_v, v_obj in v_rads
                        if r_v >= 0.95 * r_max and abs(z_v - z_at_rmax) <= max(0.002 * sc, 0.04 * float(dims.z))
                    ]
                    if len(rim_vs) >= 6:
                        angs = sorted(math.atan2(float(v_obj.co.y) - cy_i, float(v_obj.co.x) - cx_i) for _, v_obj in rim_vs)
                        max_gap = max((angs[(k + 1) % len(angs)] - angs[k]) % math.tau for k in range(len(angs)))
                        if (math.tau - max_gap) >= math.radians(300.0):
                            uniq = [angs[0]]
                            for a in angs[1:]:
                                if (a - uniq[-1]) > math.radians(1.5):
                                    uniq.append(a)
                            if len(uniq) > 1 and (math.tau - (uniq[-1] - uniq[0])) <= math.radians(1.5):
                                uniq.pop()
                            if 6 <= len(uniq) < req_s:
                                z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)
                                cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(ifaces)
                                violations.append(
                                    f"FACETED CURVED HERO SILHOUETTE on '{ob.name}': circular island "
                                    f"(dia={d_xy_max / sc * 1000.0:.0f}mm) has only {len(uniq)} rim segments "
                                    f"(< {req_s} required for tier '{tier_low}') — increase curve segments!"
                                    + format_zone_tag(z_lbl, cen_mm)
                                )
                                emit_diagnostic(
                                    audit="first-try-craft-realism-audit",
                                    severity="error",
                                    obj_name=ob.name,
                                    zone=z_lbl,
                                    zone_ids=[z_id] if z_id > 0 else [],
                                    count=len(uniq),
                                    centroid_mm=cen_mm,
                                    bbox_mm=bbox_mm,
                                    detail=f"faceted hero curve ({len(uniq)} segs < {req_s})",
                                )
                                break

            # ---- Check 3: Shattered Per-Face UV Seams on Smooth Curved Surfaces (Image-5 Normal-Map Faceting!) ----
            if uv_lay is not None and not bool(ob.get("vf_allow_per_face_uvs")):
                curved_smooth_edges = 0
                curved_uv_seam_edges = 0
                curved_area_tot = 0.0
                curved_area_broken = 0.0
                min_face_a = 0.00008 * sc * sc  # Ignore sub-0.8cm^2 micro-chamfer edge bevels (e.g. 4mm step flashings)
                min_broken_area = 0.004 * sc * sc  # >= 40 cm^2 of visibly curved surface
                seam_faces: list[bmesh.types.BMFace] = []
                for e in bm.edges:
                    if len(e.link_faces) != 2:
                        continue
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    if not (f0.smooth and f1.smooth):
                        continue
                    if f0.material_index != f1.material_index:
                        continue
                    dih = _edge_dihedral_deg(e)
                    if 1.5 < dih < 30.0:
                        a0, a1 = float(f0.calc_area()), float(f1.calc_area())
                        if min(a0, a1) < min_face_a:
                            continue
                        w_a = 0.5 * (a0 + a1)
                        curved_smooth_edges += 1
                        curved_area_tot += w_a
                        if not _edge_uv_continuous(e, uv_lay, tol=2e-3):
                            curved_uv_seam_edges += 1
                            curved_area_broken += w_a
                            if len(seam_faces) < 32:
                                seam_faces.append(f0)
                if curved_smooth_edges >= 24 and curved_area_tot > 1e-8 and curved_area_broken >= min_broken_area:
                    seam_frac = curved_area_broken / curved_area_tot
                    eff_uv_seam_lim = (
                        max(float(max_curved_uv_seam_frac), 0.45)
                        if (bool(ob.get("vf_cad_source")) and bool(ob.get("vf_cad_weighted_normals")))
                        else float(max_curved_uv_seam_frac)
                    )
                    if seam_frac > eff_uv_seam_lim:
                        z_id, z_lbl = dominant_zone_for_faces(ob, bm, seam_faces or list(bm.faces))
                        cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(seam_faces or list(bm.faces))
                        violations.append(
                            f"SHATTERED PER-FACE UV SEAMS ON CURVED SURFACE on '{ob.name}': "
                            f"{curved_uv_seam_edges}/{curved_smooth_edges} ({seam_frac * 100.0:.1f}% area > "
                            f"{eff_uv_seam_lim * 100.0:.0f}% max) smooth curved edges break UV continuity — "
                            f"rotates MikkTSpace tangents per quad causing checkerboard normal-map faceting! "
                            f"Unwrap curved upholstery/wood/organic islands with continuous cylindrical/parametric UVs!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="first-try-craft-realism-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=curved_uv_seam_edges,
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"{seam_frac * 100.0:.1f}% shattered UV seams on curved surface ({curved_uv_seam_edges}/{curved_smooth_edges})",
                        )
        finally:
            bm.free()

    # ---- Check 4: Stage 0 `component_craft_manifest` Compliance (from asset_brief.json) ----
    if manifest_entries:
        for entry in manifest_entries:
            comp_id = str(entry.get("component_id") or entry.get("name") or "").strip()
            pattern = str(entry.get("match_token") or comp_id).strip().lower()
            if not pattern:
                continue
            min_f = int(entry.get("min_faces") or 48)
            matched = [o for o in meshes if pattern in o.name.lower()]
            for mob in matched:
                if len(mob.data.polygons) < min_f:
                    corners = [mob.matrix_world @ Vector(c) for c in mob.bound_box]
                    cen_mm = world_pt_to_mm(sum(corners, Vector((0.0, 0.0, 0.0))) / float(max(1, len(corners))))
                    violations.append(
                        f"CRAFT MANIFEST UNDER-SCULPTED COMPONENT on '{mob.name}' (manifest '{comp_id}'): "
                        f"{len(mob.data.polygons)} faces < declared min_faces={min_f} — build full sculpted "
                        f"sub-part anatomy ({entry.get('required_subparts', [])}) on Iteration 1!"
                        + format_zone_tag(f"{mob.name}:{comp_id}", cen_mm)
                    )
                    emit_diagnostic(
                        audit="first-try-craft-realism-audit",
                        severity="error",
                        obj_name=mob.name,
                        zone=f"{mob.name}:{comp_id}",
                        zone_ids=[],
                        count=len(mob.data.polygons),
                        centroid_mm=cen_mm,
                        detail=f"manifest '{comp_id}': {len(mob.data.polygons)} faces < min_faces={min_f}",
                    )

    return violations
