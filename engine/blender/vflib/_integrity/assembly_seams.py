"""Monolithic welding, assembly seam gaps, pairwise clipping, datum planarity & light-leak audits (`vflib._integrity.assembly_seams`)."""
from __future__ import annotations

import json
import math
import os
import sys

from ._zones import (
    VF_ZONE_LAYER,
    dominant_zone_for_faces,
    emit_diagnostic,
    faces_world_centroid_and_bbox_mm,
    format_zone_tag,
    get_scene_scale_factor,
    parse_obj_zone_names,
    points_world_centroid_and_bbox_mm,
    resolve_zone_label,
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

from .hard_surface import classify_planar_transition_tri
from .seating_and_topo import _island_seating_metrics


def audit_monolithic_welding(
    objs,
    *,
    max_bvh_overlaps: int = 0,
    allow_multi_island_glass: bool = True,
    max_sliver_tris: int = 0,
    min_tri_angle_deg: float = 5.0,
    min_edge_len_m: float = 0.00035,
    max_frame_tri_ratio: float = 0.35,
) -> list[str]:
    """HARD QA ERROR gate rejecting unwelded stacked boxes, overlapping internal faces,
    open boundary tears, ngons, AND sloppy Boolean-triangulated corner artifacts (sliver
    triangles `< 5 deg`, clustered micro-edges `< 1.5 mm`, or `> 35%` Boolean-shredded tris
    on orthogonal/mitered frames, portal hoods, storefronts, thresholds, canopies, and doors).
    """
    from mathutils.bvhtree import BVHTree

    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []
    target_tokens = (
        "portalhood", "portal_hood", "portal_frame", "storefront", "threshold",
        "vestibule", "door_frame", "doorframe", "door_l", "door_r", "window_frame",
        "skylight", "wall_vent", "louver_vent", "canopy", "mullion",
        # Universal hard-surface structural housings/shells across ALL genres (weapons, vehicles, CAD, props, UGC)
        "receiver", "upperreceiver", "lowerreceiver", "handguard", "stockadapter",
        "stock_adapter", "buffertube", "buffer_tube", "optic_", "buis_", "foregrip",
        "pistolgrip", "pistol_grip", "suppressor", "flashhider", "flash_hider",
        "chassis", "housing", "enclosure",
    )
    target_roles = {
        "portal_frame", "portal_hood", "storefront", "threshold", "canopy",
        "door_frame", "window", "curtain_wall", "skylight", "wall_vent", "louver_vent",
        "weapon_core", "weapon_attachment",
    }
    multi_island_exempt_tokens = (
        "bolts", "pins", "takedownpins", "fastener", "screws", "rivets",
        "handguard",  # Handguards with flush-mounted collar bolts may declare vf_max_islands or vf_allow_multi_island
    )

    for ob in meshes:
        low = ob.name.lower()
        sc_role = str(ob.get("sc_role") or "").strip().lower()
        if sc_role in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue
        if allow_multi_island_glass and ("_glass" in low or low.endswith("glass")):
            continue
        # Skip animated sectional bay door multi-panel skinned meshes, beveled 3D font glyphs,
        # & explicit multi-island fastener/axle sets
        if (
            ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_bay_door"))
            or bool(ob.get("vf_allow_multi_island"))
            or bool(ob.get("vf_through_axle"))
            or bool(ob.get("vf_is_3d_text"))
            or bool(ob.get("vf_font_text"))
        ):
            continue

        role = _arch_role(ob)
        is_explicit_monolithic = bool(ob.get("vf_monolithic_frame")) or bool(ob.get("vf_monolithic_shell"))
        is_ugc_handle = bool(ob.get("vf_ugc_type")) or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        is_non_struct_prop = (
            str(ob.get("vf_detail_class") or "").strip().lower()
            in ("furniture", "secondary_prop", "merchandise", "decor")
        )
        eff_target_tokens = (
            tuple(t for t in target_tokens if t not in ("housing", "canopy", "chassis", "enclosure"))
            if ((is_ugc_handle or is_non_struct_prop) and not is_explicit_monolithic and not role)
            else target_tokens
        )
        is_target = (
            is_explicit_monolithic
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_door_frame"))
            or str(ob.get("vf_door_role") or "").strip().lower() in ("frame", "leaf")
            or role in target_roles
            or any(tok in low for tok in eff_target_tokens)
        )
        if not is_target:
            continue
        if not is_explicit_monolithic and any(ex in low for ex in multi_island_exempt_tokens):
            continue
        max_allowed_islands = max(1, int(ob.get("vf_max_islands", 1)))

        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        if len(bm.faces) == 0:
            bm.free()
            continue

        # 1. Connected loose island count
        visited: set[int] = set()
        islands = 0
        for v in bm.verts:
            if v.index in visited:
                continue
            islands += 1
            stack = [v]
            visited.add(v.index)
            while stack:
                cur = stack.pop()
                for e in cur.link_edges:
                    ov = e.other_vert(cur)
                    if ov.index not in visited:
                        visited.add(ov.index)
                        stack.append(ov)

        # 2. Manifold / boundary / ngon / signed volume checks
        nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
        bd = sum(1 for e in bm.edges if e.is_boundary)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        vol = float(bm.calc_volume(signed=True))

        # 3. Intra-object non-adjacent BVH overlap check (catches intersecting stacked boxes & internal faces!)
        bvh = BVHTree.FromBMesh(bm)
        bvh_seen: set[tuple[int, int]] = set()
        for i, j in bvh.overlap(bvh):
            if i >= j:
                continue
            pair = (i, j)
            if pair in bvh_seen:
                continue
            fa, fb = bm.faces[i], bm.faces[j]
            va = {v.index for v in fa.verts}
            if any(v.index in va for v in fb.verts):
                continue
            bvh_seen.add(pair)
        bvh_hits = len(bvh_seen)

        # 4. Clean-Topology Gate: catches sloppy Boolean-mashed corners (non-coplanar 3D sliver shards,
        #    clustered micro-edges < 0.35 mm, and >35% Boolean-shredded triangulation) while allowing
        #    clean native `BEVEL(MITER_ARC)` coplanar flat-face fan triangulation AND rigid hard-surface
        #    clean flat-face transition triangles (`min_angle >= 15 deg`, `aspect <= 8.0`)!
        is_rigid = not _is_organic_or_deforming_surface(ob)
        n_faces = len(bm.faces)
        n_tris = 0
        non_bevel_tris = 0
        sliver_tris = 0
        worst_ang = 180.0
        for f in bm.faces:
            if len(f.verts) == 3:
                n_tris += 1
                f_min_ang, _f_max_ang, f_aspect, f_adj_dihs, _f_area = _tri_metrics_bm(f)
                is_clean_planar = classify_planar_transition_tri(
                    f_min_ang, f_aspect, f_adj_dihs, is_rigid_hard_surface=is_rigid
                )
                # Check whether this triangle is a flat/smooth bevel-corner fan (shares a >= 2mm edge with
                # a near-coplanar neighbor quad/tri < 8 deg) vs an arbitrary Boolean-shredded triangle!
                coplanar_fan = is_clean_planar
                has_bevel_quad_nbr = is_clean_planar
                if not is_clean_planar and f.normal.length > 1e-6:
                    for fe in f.edges:
                        if fe.calc_length() < 0.002:
                            continue
                        for nf in fe.link_faces:
                            if nf is not f and nf.normal.length > 1e-6:
                                dih = math.degrees(f.normal.angle(nf.normal))
                                if dih < 8.0:
                                    coplanar_fan = True
                                    if len(nf.verts) == 4:
                                        has_bevel_quad_nbr = True
                if not has_bevel_quad_nbr:
                    non_bevel_tris += 1
                if f_min_ang < float(min_tri_angle_deg) and not coplanar_fan:
                    sliver_tris += 1
                    if f_min_ang < worst_ang:
                        worst_ang = f_min_ang

        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        max_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
        eff_min_edge_len = (
            float(min_edge_len_m)
            if max_dim >= 0.50
            else max(0.00005, float(min_edge_len_m) * (max_dim / 0.50))
        )
        tiny_edges = sum(1 for e in bm.edges if e.calc_length() < eff_min_edge_len)
        bm.free()

        tri_ratio = non_bevel_tris / max(n_faces, 1)

        issues = []
        if islands > max_allowed_islands:
            issues.append(
                f"{islands} loose unwelded islands (expected <= {max_allowed_islands} monolithic solid)"
            )
        if bvh_hits > int(max_bvh_overlaps):
            issues.append(f"{bvh_hits} non-adjacent BVH self-intersections (stacked/overlapping boxes or internal faces)")
        if nm > 0 or bd > 0:
            issues.append(f"non_manifold_edges={nm}, boundary_edges={bd} (expected watertight 0/0)")
        if ngons > 0:
            issues.append(f"{ngons} ngons (>4 verts)")
        if vol <= 0.0:
            issues.append(f"non-positive signed_volume={vol:.5f} (inverted normals)")
        if sliver_tris > int(max_sliver_tris):
            issues.append(
                f"{sliver_tris} Boolean sliver triangles (min_angle={worst_ang:.1f} deg < {min_tri_angle_deg:.1f} deg — misaligned miter/Boolean corner artifact!)"
            )
        if tiny_edges > 0:
            issues.append(
                f"{tiny_edges} clustered micro-edges (< {eff_min_edge_len * 1000.0:.2f} mm on {max_dim:.2f} m shell — Boolean corner vertex cluster!)"
            )
        if n_tris >= 12 and tri_ratio > float(max_frame_tri_ratio):
            issues.append(
                f"Boolean-shredded frame ({n_tris}/{n_faces} = {tri_ratio * 100:.0f}% tris > {max_frame_tri_ratio * 100:.0f}% — use pure-quad mitered sweeps / sculpted quadflow shells instead of Boolean-mashing boxes!)"
            )
        if issues:
            violations.append(
                f"MONOLITHIC WELD FAILURE on '{ob.name}': " + "; ".join(issues)
                + " — build with pure-quad shared-vertex shells / swept profiles / vflib.quadflow.weld_mesh_islands_manifold."
            )

    return violations


def audit_assembly_seam_gaps(
    objs,
    *,
    min_gap_m: float = 0.00008,
    max_gap_m: float = 0.015,
    ignore_pairs: set[tuple[str, str]] | None = None,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate rejecting unintended hairline / air gaps (`0.08 mm .. 15 mm`)
    between adjacent static parts across ALL Velum Forge categories (buildings, vehicles, boats,
    props, UGC, and in-place retextures).

    Exact `0.0000 mm` snapped vertex/edge/face contact (`d_min <= 0.08 mm`) AND slight flush pocket
    tuck (`d_min == 0.0`) PASS cleanly. Articulated/moving parts (`vf_movable`, `vf_door_leaf`,
    `vf_bay_door`, `vf_wheel`) are automatically exempted so functional clearances stay intact.
    """
    from mathutils.bvhtree import BVHTree

    def _is_articulated(ob) -> bool:
        low = ob.name.lower()
        return (
            bool(ob.get("vf_movable"))
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_bay_door"))
            or ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_wheel"))
            or str(ob.get("vf_door_role") or "").strip().lower() == "leaf"
            or "door_l" in low
            or "door_r" in low
        )

    meshes = sorted(
        [
            o for o in (objs or [])
            if o is not None and o.type == "MESH" and o.data is not None
            and len(o.data.polygons) > 0 and not _is_articulated(o)
        ],
        key=lambda o: o.name,
    )
    if len(meshes) < 2:
        # Also audit multi-island single-mesh assemblies (e.g. unified Roblox UGC Handles) for
        # floating disconnected sub-part islands sitting 0.25 mm .. max_gap_m away from the main body!
        if len(meshes) == 1 and not _is_exempt_organic_nature_or_cloth(meshes[0]) and not bool(meshes[0].get("vf_allow_floating_islands")):
            o0 = meshes[0]
            bm0 = _world_bmesh(o0, evaluated=False)
            try:
                _vi0, isls0 = _connected_islands_data(bm0)
                if len(isls0) >= 2:
                    bvhs0 = [_bvh_from_island(bm0, it["faces"]) for it in isls0]
                    vols0 = [_island_seating_metrics(bm0, it)["vol"] for it in isls0]
                    prim0 = max(range(len(isls0)), key=lambda idx: vols0[idx])
                    float_viols: list[str] = []
                    for s_idx, s_isl in enumerate(isls0):
                        if s_idx == prim0 or bvhs0[s_idx] is None:
                            continue
                        # Check if s_idx overlaps ANY other island
                        overlaps_any = any(
                            j != s_idx and bvhs0[j] is not None and bool(bvhs0[s_idx].overlap(bvhs0[j]))
                            for j in range(len(isls0))
                        )
                        if overlaps_any:
                            continue
                        d_min_isl = float("inf")
                        nearest_j = -1
                        for j, obvh in enumerate(bvhs0):
                            if j == s_idx or obvh is None:
                                continue
                            for vi in s_isl["verts"]:
                                _l, _n, _fi, d = obvh.find_nearest(bm0.verts[vi].co, float(max_gap_m) + 0.002)
                                if d is not None and d < d_min_isl:
                                    d_min_isl = float(d)
                                    nearest_j = j
                        if max(float(min_gap_m), 0.00025) < d_min_isl <= float(max_gap_m):
                            s_faces = [bm0.faces[fi] for fi in s_isl["faces"] if 0 <= fi < len(bm0.faces)]
                            sz_id, sz_lbl = dominant_zone_for_faces(o0, bm0, s_faces)
                            z_tag_lbl = sz_lbl
                            z_ids = [sz_id] if sz_id > 0 else []
                            if nearest_j >= 0:
                                h_faces = [bm0.faces[fi] for fi in isls0[nearest_j]["faces"] if 0 <= fi < len(bm0.faces)]
                                hz_id, hz_lbl = dominant_zone_for_faces(o0, bm0, h_faces)
                                if hz_lbl != sz_lbl:
                                    z_tag_lbl = f"{sz_lbl}<->{hz_lbl}"
                                if hz_id > 0 and hz_id not in z_ids:
                                    z_ids.append(hz_id)
                            cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(s_faces)
                            float_viols.append(
                                f"SEAM GAP / FLOATING SUB-PART on '{o0.name}' (island {s_idx}): "
                                f"disconnected sub-part hovers {d_min_isl * 1000.0:.2f} mm off assembly "
                                f"(limit <= 0.25 mm) — seat flush via vflib.quadflow.seat_subpart_on_host_bmesh or weld!"
                                + format_zone_tag(z_tag_lbl, cen_mm)
                            )
                            emit_diagnostic(
                                audit="seam-gap-audit",
                                severity="error",
                                obj_name=o0.name,
                                zone=z_tag_lbl,
                                zone_ids=z_ids,
                                count=1,
                                centroid_mm=cen_mm,
                                bbox_mm=bbox_mm,
                                detail=f"disconnected island {s_idx} hovers {d_min_isl * 1000.0:.2f} mm off assembly",
                            )
                    return float_viols
            finally:
                bm0.free()
        return []

    bpy.context.view_layer.update()
    data_map: dict[str, tuple[BVHTree, list[Vector], list[tuple[list[Vector], Vector, int]], Vector, Vector, list[int]]] = {}
    obj_by_name = {o.name: o for o in meshes}
    for o in meshes:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
        bm.normal_update()
        bvh = BVHTree.FromBMesh(bm)
        zlay = bm.faces.layers.int.get(VF_ZONE_LAYER)
        face_zids = [int(f[zlay]) for f in bm.faces] if zlay is not None else [0] * len(bm.faces)
        pts = [v.co.copy() for v in bm.verts] + [f.calc_center_median().copy() for f in bm.faces]
        # Store planar faces + face index for wedge-gap sampling on corner-touching pairs
        face_samples = [
            ([v.co.copy() for v in f.verts], f.normal.copy(), f.index)
            for f in bm.faces
            if f.normal.length > 0.5 and f.calc_area() >= 1e-7
        ]
        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        mn = Vector((min(xs), min(ys), min(zs)))
        mx = Vector((max(xs), max(ys), max(zs)))
        data_map[o.name] = (bvh, pts, face_samples, mn, mx, face_zids)
        bm.free()

    def _zone_at_face_idx(ob_name: str, face_idx: int | None) -> tuple[int, str]:
        ob_o = obj_by_name.get(ob_name)
        fz = data_map[ob_name][5]
        zid = fz[face_idx] if (face_idx is not None and 0 <= face_idx < len(fz)) else 0
        return zid, resolve_zone_label(ob_o, zid)

    def _detect_wedge_gap(
        faces_src: list[tuple[list[Vector], Vector, int]],
        bvh_dst: BVHTree,
        mn_dst: Vector,
        mx_dst: Vector,
        mgap: float,
    ) -> tuple[float, Vector | None, int | None, int | None]:
        """Detect flared/wedge air gaps on corner-touching pairs: a single facing seam face
        that touches `dst` at one end (`d <= 0.15 mm`) while gaping `0.5 mm .. max_gap_m`
        directly opposite a facing surface of `dst` (`n_hit . f_normal < -0.75`) at another end."""
        wedge_floor = max(float(min_gap_m), 0.0005)
        touch_eps = 0.00015
        worst_wedge = 0.0
        worst_pt = None
        worst_src_fi = None
        worst_dst_fi = None
        stride_f = max(1, len(faces_src) // 4000)
        for fverts, fnrm, src_fi in faces_src[::stride_f]:
            # Quick AABB proximity filter for this face
            if (
                max(p.x for p in fverts) < mn_dst.x - mgap or min(p.x for p in fverts) > mx_dst.x + mgap
                or max(p.y for p in fverts) < mn_dst.y - mgap or min(p.y for p in fverts) > mx_dst.y + mgap
                or max(p.z for p in fverts) < mn_dst.z - mgap or min(p.z for p in fverts) > mx_dst.z + mgap
            ):
                continue
            touch_locs: list[Vector] = []
            gap_candidates: list[Vector] = []
            for p in fverts:
                loc_n, _n_n, _i_n, d = bvh_dst.find_nearest(p, mgap + 0.002)
                if d is None or loc_n is None:
                    continue
                if d <= touch_eps:
                    touch_locs.append(loc_n)
                elif wedge_floor < d <= mgap:
                    gap_candidates.append(p)
            if not (touch_locs and gap_candidates):
                continue
            for p in gap_candidates:
                loc, n_hit, dst_fi, d_ray = bvh_dst.ray_cast(p + fnrm * 1e-4, fnrm, mgap)
                if loc is not None and n_hit is not None and d_ray is not None:
                    # True flared wedge gap: facing surface nearly anti-parallel (<= ~20 deg wedge)
                    # AND touch contact lies on the SAME continuous target plane (excludes stepped pockets/recesses!)
                    if wedge_floor < d_ray <= mgap and float(n_hit.dot(fnrm)) < -0.94:
                        if any(abs(float((loc - tl).dot(n_hit))) <= 0.0005 for tl in touch_locs):
                            if d_ray > worst_wedge:
                                worst_wedge = float(d_ray)
                                worst_pt = 0.5 * (p + loc)
                                worst_src_fi = src_fi
                                worst_dst_fi = dst_fi
        return worst_wedge, worst_pt, worst_src_fi, worst_dst_fi

    ign = ignore_pairs or set()
    violations: list[str] = []
    for i in range(len(meshes)):
        for j in range(i + 1, len(meshes)):
            na, nb = meshes[i].name, meshes[j].name
            if (na, nb) in ign or (nb, na) in ign:
                continue
            # Skip parent/child glass-on-door pairs already handled above
            bvh_a, pts_a, faces_a, mn_a, mx_a, _fz_a = data_map[na]
            bvh_b, pts_b, faces_b, mn_b, mx_b, _fz_b = data_map[nb]

            # Quick AABB proximity reject (> max_gap_m apart on any axis)
            axis_gaps = [
                max(0.0, mn_a[k] - mx_b[k], mn_b[k] - mx_a[k])
                for k in range(3)
            ]
            if max(axis_gaps) > float(max_gap_m):
                continue

            # Scale-aware lateral overlap (`min(10 mm, 35% of min_span)`) on at least 2 axes
            # so thin rails/struts/guards/UGC clasps (<10 mm) are checked while unrelated corner-near objects stay clean
            qualifying_ov = 0
            for k in range(3):
                ov_k = min(mx_a[k], mx_b[k]) - max(mn_a[k], mn_b[k])
                min_span_k = min(mx_a[k] - mn_a[k], mx_b[k] - mn_b[k])
                req_ov_k = max(0.0005, min(0.010, 0.35 * min_span_k))
                if ov_k >= req_ov_k:
                    qualifying_ov += 1
            if qualifying_ov < 2:
                continue

            # If meshes already touch / overlap: still sample corner-touching pairs for flared wedge gaps!
            if bvh_a.overlap(bvh_b):
                w_ab = _detect_wedge_gap(faces_a, bvh_b, mn_b, mx_b, float(max_gap_m))
                w_ba = _detect_wedge_gap(faces_b, bvh_a, mn_a, mx_a, float(max_gap_m))
                if w_ab[0] >= w_ba[0]:
                    w_gap, w_pt, fi_a, fi_b = w_ab
                else:
                    w_gap, w_pt, fi_b, fi_a = w_ba
                if w_gap > max(float(min_gap_m), 0.0005):
                    za_id, za_lbl = _zone_at_face_idx(na, fi_a)
                    zb_id, zb_lbl = _zone_at_face_idx(nb, fi_b)
                    z_pair = f"{za_lbl}<->{zb_lbl}"
                    w_cen = world_pt_to_mm(w_pt) if w_pt is not None else None
                    violations.append(
                        f"WEDGE SEAM GAP FAILURE: '{na}' <-> '{nb}' touch at one corner/edge but flare open into an "
                        f"unintended {w_gap * 1000.0:.2f} mm wedge air gap along the mating seam — snap ALL mating "
                        f"vertices/edges flush to 0.000 mm via vflib.quadflow.snap_boundary_vertices_to_mesh_surface!"
                        + format_zone_tag(z_pair, w_cen)
                    )
                    emit_diagnostic(
                        audit="seam-gap-audit",
                        severity="error",
                        obj_name=f"{na}<->{nb}",
                        zone=z_pair,
                        zone_ids=[z for z in (za_id, zb_id) if z > 0],
                        count=1,
                        centroid_mm=w_cen,
                        detail=f"wedge air gap {w_gap * 1000.0:.2f} mm",
                    )
                continue

            # Measure exact minimum surface-to-surface gap distance between A and B
            d_min = float("inf")
            best_pt_a = None
            best_pt_b = None
            best_fi_a = None
            best_fi_b = None
            for p in pts_a:
                if (
                    mn_b.x - max_gap_m <= p.x <= mx_b.x + max_gap_m
                    and mn_b.y - max_gap_m <= p.y <= mx_b.y + max_gap_m
                    and mn_b.z - max_gap_m <= p.z <= mx_b.z + max_gap_m
                ):
                    loc_b, _, fi_b, d = bvh_b.find_nearest(p, float(max_gap_m) + 0.002)
                    if d is not None and d < d_min:
                        d_min = d
                        best_pt_a = p
                        best_pt_b = loc_b
                        best_fi_b = fi_b
            for p in pts_b:
                if (
                    mn_a.x - max_gap_m <= p.x <= mx_a.x + max_gap_m
                    and mn_a.y - max_gap_m <= p.y <= mx_a.y + max_gap_m
                    and mn_a.z - max_gap_m <= p.z <= mx_a.z + max_gap_m
                ):
                    loc_a, _, fi_a, d = bvh_a.find_nearest(p, float(max_gap_m) + 0.002)
                    if d is not None and d < d_min:
                        d_min = d
                        best_pt_a = loc_a
                        best_pt_b = p
                        best_fi_a = fi_a

            if float(min_gap_m) < d_min <= float(max_gap_m):
                if best_fi_a is None and best_pt_a is not None:
                    _, _, best_fi_a, _ = bvh_a.find_nearest(best_pt_a)
                if best_fi_b is None and best_pt_b is not None:
                    _, _, best_fi_b, _ = bvh_b.find_nearest(best_pt_b)
                za_id, za_lbl = _zone_at_face_idx(na, best_fi_a)
                zb_id, zb_lbl = _zone_at_face_idx(nb, best_fi_b)
                z_pair = f"{za_lbl}<->{zb_lbl}"
                gap_mid = (
                    0.5 * (best_pt_a + best_pt_b)
                    if (best_pt_a is not None and best_pt_b is not None)
                    else (best_pt_a or best_pt_b)
                )
                g_cen = world_pt_to_mm(gap_mid) if gap_mid is not None else None
                violations.append(
                    f"SEAM GAP FAILURE: '{na}' <-> '{nb}' separated by unintended {d_min * 1000.0:.2f} mm air gap "
                    f"(snap mating vertices/edges to EXACT 0.000 mm contact via vflib.arch.snap_boundary_vertices_to_mesh_surface "
                    f"or tuck <= 4 mm cleanly into the mating surface — ZERO hairline/sky gaps!)."
                    + format_zone_tag(z_pair, g_cen)
                )
                emit_diagnostic(
                    audit="seam-gap-audit",
                    severity="error",
                    obj_name=f"{na}<->{nb}",
                    zone=z_pair,
                    zone_ids=[z for z in (za_id, zb_id) if z > 0],
                    count=1,
                    centroid_mm=g_cen,
                    detail=f"air gap {d_min * 1000.0:.2f} mm",
                )
    return violations


def audit_pairwise_inter_object_clipping(
    objs,
    *,
    max_penetration_m: float = 0.008,
    ignore_pairs: set[tuple[str, str]] | None = None,
) -> list[str]:
    """HARD QA ERROR gate catching GROSS volumetric inter-object clipping (`penetration > max_penetration_m`,
    default `8 mm`) using true 3D point-in-solid ray-parity + surface-distance measurement.

    REWARDS exact `0.000 mm` snapped coplanar contact (`penetration == 0.0`) AND permits minor `<= 8 mm`
    flush structural tuck when curved/non-coplanar parts cannot snap vertex-for-vertex, while hard-failing
    gross structural clipping (e.g., a frame poking `100 mm` through a hood or a seat poking through a floor).
    """
    from mathutils.bvhtree import BVHTree

    meshes = sorted(
        [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0],
        key=lambda o: o.name,
    )
    if len(meshes) < 2:
        return []

    bpy.context.view_layer.update()
    ray_dirs = (
        Vector((0.9132, 0.3114, 0.2627)).normalized(),
        Vector((-0.4271, 0.8593, 0.2814)).normalized(),
        Vector((0.2319, -0.3712, 0.8991)).normalized(),
    )

    def _is_strictly_inside(pt: Vector, bvh_target: BVHTree) -> bool:
        inside_votes = 0
        for rd in ray_dirs:
            hits = 0
            cur = pt.copy()
            for _ in range(32):
                loc, nrm, idx, dist = bvh_target.ray_cast(cur, rd)
                if loc is None:
                    break
                hits += 1
                cur = loc + rd * 1e-4
            if (hits % 2) == 1:
                inside_votes += 1
        return inside_votes >= 2

    data_map: dict[str, tuple[BVHTree, list[Vector], Vector, Vector]] = {}
    for o in meshes:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
        bvh = BVHTree.FromBMesh(bm)
        # Sample vertices, edge midpoints, and face centers for accurate volumetric penetration detection
        pts = [v.co.copy() for v in bm.verts]
        pts.extend(0.5 * (e.verts[0].co + e.verts[1].co) for e in bm.edges)
        pts.extend(f.calc_center_median().copy() for f in bm.faces)
        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        data_map[o.name] = (bvh, pts, Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))
        bm.free()

    ign = ignore_pairs or set()
    violations: list[str] = []
    eps_surf = 0.0004  # 0.4 mm surface tolerance so exact 0.0000 mm snapped contact has 0 penetration!

    for i in range(len(meshes)):
        for j in range(i + 1, len(meshes)):
            na, nb = meshes[i].name, meshes[j].name
            if (na, nb) in ign or (nb, na) in ign:
                continue
            bvh_a, pts_a, mn_a, mx_a = data_map[na]
            bvh_b, pts_b, mn_b, mx_b = data_map[nb]
            if (
                mx_a.x <= mn_b.x or mx_b.x <= mn_a.x
                or mx_a.y <= mn_b.y or mx_b.y <= mn_a.y
                or mx_a.z <= mn_b.z or mx_b.z <= mn_a.z
            ):
                continue
            if not bvh_a.overlap(bvh_b):
                continue

            thick_a = min(mx_a.x - mn_a.x, mx_a.y - mn_a.y, mx_a.z - mn_a.z)
            thick_b = min(mx_b.x - mn_b.x, mx_b.y - mn_b.y, mx_b.z - mn_b.z)
            min_obj_thickness = max(0.0, min(thick_a, thick_b))
            eff_max_pen = min(float(max_penetration_m), max(0.0018, 0.15 * min_obj_thickness))

            max_pen = 0.0
            deep_pts = 0
            for src_pts, dst_bvh, dst_mn, dst_mx in ((pts_a, bvh_b, mn_b, mx_b), (pts_b, bvh_a, mn_a, mx_a)):
                stride = max(1, len(src_pts) // 8000)
                for p in src_pts[::stride]:
                    if not (
                        dst_mn.x + eps_surf < p.x < dst_mx.x - eps_surf
                        and dst_mn.y + eps_surf < p.y < dst_mx.y - eps_surf
                        and dst_mn.z + eps_surf < p.z < dst_mx.z - eps_surf
                    ):
                        continue
                    _, _, _, d_surf = dst_bvh.find_nearest(p)
                    if d_surf is None or d_surf <= eff_max_pen:
                        continue
                    if _is_strictly_inside(p, dst_bvh):
                        deep_pts += 1
                        if d_surf > max_pen:
                            max_pen = d_surf
                        if deep_pts >= 32 and max_pen > eff_max_pen * 1.5:
                            break

            if deep_pts > 0 and max_pen > eff_max_pen:
                violations.append(
                    f"INTER-OBJECT CLIPPING: '{na}' <-> '{nb}' deep volumetric clipping "
                    f"(max_penetration={max_pen * 1000.0:.1f} mm > {eff_max_pen * 1000.0:.1f} mm at {deep_pts} interior sample(s) — "
                    f"snap mating vertices/edges cleanly at 0.000 mm or limit structural tuck <= {eff_max_pen * 1000.0:.1f} mm!)."
                )
    return violations


def audit_datum_planarity_and_coplanar_seams(
    objs,
    *,
    max_datum_drift_m: float = 0.00015,
    max_checked_warp_m: float = 0.015,
    min_face_area_m2: float = 1e-4,
    max_quad_twist_m: float = 0.00008,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching unintentionally sloped / warped flat resting planes
    and twisted bottom datum quads (e.g., when unconstrained 3D vertex snapping grabs a bottom cap
    face and lifts a flat floor/threshold underside by `0.5 mm` into a sloped ramp!).

    Checks every non-organic static datum mesh:
      1. Bottom resting faces (`n.z < -0.9985`, touching `z_min + 2 mm`, `area >= 1 cm^2`) on
         ground-resting parts, architectural solids, and primary chassis/rail decks MUST be
         dead-flat horizontal (`z_span <= 0.15 mm`) and planar (`quad_twist <= 0.08 mm`) — NEVER sloped!
      2. On architectural/monolithic parts (`vf_arch_role`, `vf_monolithic_frame`, or `vf_monolithic_shell`),
         ALL nearly horizontal datum faces (`|n.z| > 0.9985`, `< 3.1 deg` off horizontal, `area >= 1 cm^2`)
         MUST NOT carry unintended `0.15–15 mm` warp/drift.
    Elevated/internal movable mechanical sub-parts (`vf_movable=True`, `vf_weapon_control`, stock latches,
    angled levers/triggers/struts/gussets, or non-structural parts hovering `> 8 mm` above the assembly's
    resting ground datum), intentional ramps/roofs (`tilt > 3.1 deg`), smooth curved ergonomic/tubular strips,
    beveled 3D text, and organic/terrain/botanical geometry are cleanly exempted (zero false positives).
    """
    _ORGANIC_HINTS = (
        "leaf", "leaves", "foliage", "canopy", "bark", "trunk", "branch", "palm", "frond",
        "bush", "hedge", "shrub", "flower", "vine", "grass", "moss", "terrain", "rock",
        "boulder", "stone_mesh", "fish", "fin", "creature", "cloth", "fabric", "awning_fabric",
    )
    _PRIMARY_DATUM_TOKENS = (
        "receiver", "upperreceiver", "lowerreceiver", "toprail", "top_rail", "handguard",
        "threshold", "plinth", "floor_slab", "foundation", "base_plate", "podium",
    )
    _INTERNAL_MECH_SUBSTRS = (
        "latch", "lever", "trigger", "selector", "safety", "boltcatch", "bolt_catch",
        "magrelease", "mag_release", "charging", "paddle", "strut", "gusset", "rearweb",
        "rear_web", "aframe", "a_frame", "cheek", "buttpad", "sling", "swivel", "hammer",
        "fastener", "handle", "hinge", "knob", "dial", "switch", "bracket", "brace",
        "spring", "buis", "flipcap",
    )
    _INTERNAL_MECH_EXACT_TOKENS = frozenset({
        "bcg", "pin", "pins", "bolt", "bolts", "clip", "clips", "sight", "sights",
    })

    meshes = sorted(
        [
            o for o in (objs or [])
            if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        ],
        key=lambda o: o.name,
    )
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    min_drift = float(max_datum_drift_m)
    max_warp = float(max_checked_warp_m)
    min_area = float(min_face_area_m2)
    max_twist = float(max_quad_twist_m)

    # Pre-pass: compute assembly resting ground datum `scene_z_min` across eligible meshes so elevated
    # internal sub-parts (e.g., an M4 stock latch or floating control lever) are not mistaken for
    # ground-resting floor planes.
    eligible_cache: list[tuple[object, list[Vector], float, float]] = []
    scene_z_min = float("inf")
    for ob in meshes:
        low = ob.name.lower()
        if (
            bool(ob.get("vf_organic"))
            or bool(ob.get("vf_botanic"))
            or bool(ob.get("vf_foliage"))
            or bool(ob.get("vf_terrain"))
            or bool(ob.get("vf_cloth"))
            or bool(ob.get("vf_is_3d_text"))
            or bool(ob.get("vf_font_text"))
            or bool(ob.get("vf_allow_sloped_datum"))
            or any(h in low for h in _ORGANIC_HINTS)
        ):
            continue
        is_arch_solid = bool(ob.get("vf_arch_role")) or bool(ob.get("vf_monolithic_frame"))
        if _is_organic_or_deforming_surface(ob) and not is_arch_solid:
            continue
        mw = ob.matrix_world
        wverts = [mw @ v.co for v in ob.data.vertices]
        if not wverts:
            continue
        xs = [v.x for v in wverts]
        ys = [v.y for v in wverts]
        zs = [v.z for v in wverts]
        z_min_ob = min(zs)
        if z_min_ob < scene_z_min:
            scene_z_min = z_min_ob
        obj_max_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - z_min_ob, 1e-4)
        eligible_cache.append((ob, wverts, z_min_ob, obj_max_dim))

    multi_part_scene = len(meshes) >= 2

    for ob, _wverts, z_min, obj_max_dim in eligible_cache:
        low = ob.name.lower()
        arch_role_low = _arch_role(ob)
        is_rooftop_equip = arch_role_low == "rooftop_hvac"
        is_arch_solid = (bool(arch_role_low) and not is_rooftop_equip) or bool(ob.get("vf_monolithic_frame"))
        is_monolithic_shell = bool(ob.get("vf_monolithic_shell"))
        is_primary_chassis = is_monolithic_shell or is_rooftop_equip or any(tok in low for tok in _PRIMARY_DATUM_TOKENS)
        id_toks = _split_identifier_tokens(ob.name)
        is_movable_or_internal_mech = (
            (not is_arch_solid)
            and (not is_monolithic_shell)
            and (not is_rooftop_equip)
            and (
                bool(ob.get("vf_movable"))
                or bool(ob.get("vf_weapon_control"))
                or any(tok in low for tok in _INTERNAL_MECH_SUBSTRS)
                or bool(id_toks & _INTERNAL_MECH_EXACT_TOKENS)
            )
        )
        obj_rests_on_ground = (not multi_part_scene) or (z_min <= scene_z_min + 0.008)
        check_resting_bottom = (
            (is_arch_solid or is_primary_chassis or obj_rests_on_ground)
            and (not is_movable_or_internal_mech)
        )
        eff_min_area = min(min_area, max(1e-6, (obj_max_dim * obj_max_dim) * 0.0002))

        # Build fast edge-neighbor normal lookup for smooth curved cylinder/cone/ergonomic exemption
        # so tapered horizontal barrels/tubes/sculpted furniture never false-fail datum checks!
        bm_d = _world_bmesh(ob, evaluated=False)
        sloped_bot = 0
        max_bot_dz = 0.0
        twisted_bot = 0
        max_bot_twist = 0.0
        sloped_horiz = 0
        max_horiz_dz = 0.0
        twisted_horiz = 0
        max_horiz_twist = 0.0

        try:
            for f in bm_d.faces:
                if f.calc_area() < eff_min_area:
                    continue
                n_w = f.normal
                if n_w.length < 1e-8:
                    continue
                n_w = n_w.normalized()
                abs_nz = abs(float(n_w.z))
                if abs_nz <= 0.9985:
                    continue

                pverts = [v.co for v in f.verts]
                z_lo = min(v.z for v in pverts)
                z_hi = max(v.z for v in pverts)
                z_span = z_hi - z_lo
                is_resting_bot = (n_w.z < -0.9985) and (z_lo <= z_min + 0.002)
                twist = 0.0
                if len(pverts) >= 4:
                    ctr = f.calc_center_median()
                    twist = max(abs(float((v - ctr).dot(n_w))) for v in pverts)

                is_smooth_curved_strip = False
                if not is_arch_solid and f.smooth:
                    for e in f.edges:
                        if len(e.link_faces) == 2 and e.smooth:
                            nf = e.link_faces[0] if e.link_faces[1] is f else e.link_faces[1]
                            if nf.smooth and (0.08 < _edge_dihedral_deg(e) < 35.0):
                                is_smooth_curved_strip = True
                                break

                if is_resting_bot:
                    if not check_resting_bottom:
                        continue
                    if min_drift < z_span <= max_warp and not is_smooth_curved_strip:
                        sloped_bot += 1
                        if z_span > max_bot_dz:
                            max_bot_dz = z_span
                    if twist > max_twist and not (is_smooth_curved_strip and twist <= 0.0015):
                        twisted_bot += 1
                        if twist > max_bot_twist:
                            max_bot_twist = twist
                else:
                    # Non-bottom horizontal datum check:
                    # - Strict on architectural/monolithic solids and primary chassis/rail decks.
                    # - Exempts elevated/movable mechanical levers/latches/triggers/struts and smooth
                    #   curved ergonomic surfaces (e.g. sculpted chair seats/armrests/windscreens).
                    if is_movable_or_internal_mech:
                        continue
                    if twist > max_twist and not (is_smooth_curved_strip and twist <= 0.0015):
                        twisted_horiz += 1
                        if twist > max_horiz_twist:
                            max_horiz_twist = twist
                    check_nonbot_slope = (
                        is_arch_solid
                        or is_monolithic_shell
                        or (abs_nz > 0.99996 and obj_rests_on_ground)
                    )
                    if check_nonbot_slope and min_drift < z_span <= max_warp and not is_smooth_curved_strip:
                        sloped_horiz += 1
                        if z_span > max_horiz_dz:
                            max_horiz_dz = z_span
        finally:
            bm_d.free()

        if sloped_bot > 0 or twisted_bot > 0:
            violations.append(
                f"DATUM PLANARITY FAILURE: '{ob.name}' has warped/sloped resting bottom plane "
                f"(sloped_faces={sloped_bot}, max_z_drift={max_bot_dz * 1000.0:.2f} mm, "
                f"twisted_quads={twisted_bot}, max_twist={max_bot_twist * 1000.0:.2f} mm off flat Z={z_min:.4f} m) — "
                f"ALWAYS pass snap_axis / lock_axes=('Z',) to snap_boundary_vertices_to_mesh_surface "
                f"so resting bottoms stay 100% flat!"
            )
        elif sloped_horiz > 0 or twisted_horiz > 0:
            violations.append(
                f"DATUM PLANARITY FAILURE: '{ob.name}' has warped/micro-sloped horizontal datum face(s) "
                f"(sloped={sloped_horiz}, max_z_drift={max_horiz_dz * 1000.0:.2f} mm, "
                f"twisted={twisted_horiz}, max_twist={max_horiz_twist * 1000.0:.2f} mm) — lock orthogonal datum axes "
                f"when snapping or beveling!"
            )

    return violations


def audit_mating_profile_continuity(
    objs,
    *,
    max_outer_step_m: float = 0.0006,
    max_contour_step_m: float = 0.0008,
    contour_slices: int = 32,
    max_spine_gap_m: float = 0.00015,
    max_outer_seam_gap_m: float = 0.00015,
    seam_band_m: float = 0.012,
    spine_band_m: tuple[float, float] = (0.0062, 0.0018),
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate verifying ZERO-GAP flush cross-section continuity & unbroken linear spines
    across split modular assemblies (e.g. Upper Receiver -> Handguard continuous rail, vehicle body
    panels/beltlines, architectural parapet/cornice runs, split CAD housings).

    Checks objects tagged with a shared `vf_continuous_seam_group`:
      1. Outer hull seam gap (`seam_pos_start - seam_neg_end`) MUST be `<= max_outer_seam_gap_m`
         (default `0.15 mm` — strictly rejects `0.6 mm` daylight air slits! Use `0.0000 mm` outer
         contact + `2.0 mm` recessed conical inner end-caps via `compute_flush_split_seam_bounds`!).
      2. Outer lateral flank & top-deck height step across the mating seam MUST be `<= max_outer_step_m`
         (default `0.6 mm` — rejects unintended `1.2 mm+` width jumps or jagged overhangs!).
      3. Multi-height Z cross-section contour envelope (exact triangle-plane slicing across `contour_slices`
         height bands right beside the seam) MUST match within `<= max_contour_step_m` (default `1.2 mm` —
         catches lower-bevel / upper-chamfer / underside-skirt contour mismatches even when peak mid-width matches!).
      4. Continuous top-spine/rail/cornice base across the mating seam MUST NOT have a missing notch/gap
         `> max_spine_gap_m` (default `0.15 mm` — rejects BOTH `0.6 mm` slits AND `5–6 mm` broken rail gaps!).
      5. Objects tagged `vf_monolithic_shell=True` MUST NOT split their primary hull into `>= 2`
         large disconnected stacked slab islands occupying >35% of the same longitudinal span.
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.vertices) > 0
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    # 1. Check explicit `vf_monolithic_shell` single-shell continuity (anti-stacked-slab check)
    for ob in meshes:
        if not bool(ob.get("vf_monolithic_shell")):
            continue
        bm = _world_bmesh(ob)
        try:
            _vi, isl_list = _connected_islands_data(bm)
            if len(isl_list) > 1:
                total_f = max(1, sum(len(it["faces"]) for it in isl_list))
                all_mn = Vector((min(it["lo"].x for it in isl_list), min(it["lo"].y for it in isl_list), min(it["lo"].z for it in isl_list)))
                all_mx = Vector((max(it["hi"].x for it in isl_list), max(it["hi"].y for it in isl_list), max(it["hi"].z for it in isl_list)))
                main_span = max(all_mx.x - all_mn.x, all_mx.y - all_mn.y, all_mx.z - all_mn.z, 1e-4)
                major_slabs = 0
                for it in isl_list:
                    span = max(it["hi"].x - it["lo"].x, it["hi"].y - it["lo"].y, it["hi"].z - it["lo"].z)
                    if span >= 0.45 * main_span and len(it["faces"]) >= 0.10 * total_f:
                        major_slabs += 1
            else:
                major_slabs = len(isl_list)
        finally:
            bm.free()
        if major_slabs >= 2:
            violations.append(
                f"STACKED SLAB VIOLATION: '{ob.name}' has vf_monolithic_shell=True but contains {major_slabs} "
                f"large disconnected stacked hull islands — author as ONE shared-vertex continuous lofted shell "
                f"(e.g. vflib.weapons.add_quad_sculpted_milled_shell_y) so specular shading & bevels flow unbroken!"
            )

    # 2. Check cross-seam profile & continuous spine continuity across `vf_continuous_seam_group` pairs
    groups: dict[str, list[Any]] = {}
    for ob in meshes:
        grp = str(ob.get("vf_continuous_seam_group") or "").strip()
        if grp:
            groups.setdefault(grp, []).append(ob)

    for grp_name, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        wverts_map: dict[str, list[Vector]] = {}
        bounds_map: dict[str, tuple[Vector, Vector]] = {}
        for ob in members:
            mw = ob.matrix_world
            vs = [mw @ v.co for v in ob.data.vertices]
            wverts_map[ob.name] = vs
            bounds_map[ob.name] = (
                Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs))),
                Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs))),
            )

        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                oa, ob_ = members[i], members[j]
                mn_a, mx_a = bounds_map[oa.name]
                mn_b, mx_b = bounds_map[ob_.name]

                # Determine mating axis: the axis where one object sits immediately adjacent to the other
                # (signed gap or minor internal spigot overlap <= 18 mm, while other 2 axes strongly overlap)
                best_ax = None
                best_order = None
                best_sep = float("inf")
                for ax in (1, 0):  # Prioritize +Y longitudinal split, then +X lateral split
                    sep_ab = mn_b[ax] - mx_a[ax]  # A on -ax side, B on +ax side
                    sep_ba = mn_a[ax] - mx_b[ax]  # B on -ax side, A on +ax side
                    other_ax = 0 if ax == 1 else 1
                    ov_lat = min(mx_a[other_ax], mx_b[other_ax]) - max(mn_a[other_ax], mn_b[other_ax])
                    ov_z = min(mx_a.z, mx_b.z) - max(mn_a.z, mn_b.z)
                    if ov_lat < 0.010 or ov_z < 0.010:
                        continue
                    if -0.018 <= sep_ab <= 0.018 and abs(sep_ab) < best_sep:
                        best_sep = abs(sep_ab)
                        best_ax = ax
                        best_order = (oa, ob_)
                    if -0.018 <= sep_ba <= 0.018 and abs(sep_ba) < best_sep:
                        best_sep = abs(sep_ba)
                        best_ax = ax
                        best_order = (ob_, oa)

                if best_ax is None or best_order is None:
                    continue

                o_neg, o_pos = best_order
                vs_neg = wverts_map[o_neg.name]
                vs_pos = wverts_map[o_pos.name]
                mn_n, mx_n = bounds_map[o_neg.name]
                mn_p, mx_p = bounds_map[o_pos.name]
                lat_ax = 0 if best_ax == 1 else 1

                # Find true outer-hull split coordinate using outer lateral flank vertices (>= 76% of outer half-width),
                # strictly ignoring recessed internal alignment sleeves & rail spline keys!
                lat_span_n = mx_n[lat_ax] - mn_n[lat_ax]
                lat_span_p = mx_p[lat_ax] - mn_p[lat_ax]
                lat_ctr_n = 0.5 * (mn_n[lat_ax] + mx_n[lat_ax])
                lat_ctr_p = 0.5 * (mn_p[lat_ax] + mx_p[lat_ax])

                outer_neg_ax = [v[best_ax] for v in vs_neg if abs(v[lat_ax] - lat_ctr_n) >= 0.38 * lat_span_n]
                outer_pos_ax = [v[best_ax] for v in vs_pos if abs(v[lat_ax] - lat_ctr_p) >= 0.38 * lat_span_p]
                if not outer_neg_ax or not outer_pos_ax:
                    continue
                seam_neg_end = max(outer_neg_ax)
                seam_pos_start = min(outer_pos_ax)
                c_seam = 0.5 * (seam_neg_end + seam_pos_start)

                band_n = [v for v in vs_neg if (c_seam - seam_band_m) <= v[best_ax] <= (c_seam + 0.003)]
                band_p = [v for v in vs_pos if (c_seam - 0.003) <= v[best_ax] <= (c_seam + seam_band_m)]
                if len(band_n) < 6 or len(band_p) < 6:
                    continue

                # 2a. Check outer lateral flank flushness & top-deck height flushness right AT the seam band
                #     (Uses seam-local [lo, hi] extents rather than whole-part global bbox center so an asymmetric
                #      boss far from the seam — e.g. brass deflector, door handle, side mirror — never causes a false step!)
                band_lo_n = min(v[lat_ax] for v in band_n)
                band_hi_n = max(v[lat_ax] for v in band_n)
                band_lo_p = min(v[lat_ax] for v in band_p)
                band_hi_p = max(v[lat_ax] for v in band_p)
                hw_n = 0.5 * (band_hi_n - band_lo_n)
                hw_p = 0.5 * (band_hi_p - band_lo_p)
                lat_step = max(abs(band_lo_n - band_lo_p), abs(band_hi_n - band_hi_p))

                top_z_n = max(v.z for v in band_n)
                top_z_p = max(v.z for v in band_p)
                top_step = abs(top_z_n - top_z_p)

                if lat_step > float(max_outer_step_m):
                    violations.append(
                        f"MATING PROFILE STEP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' outer cross-section "
                        f"flank jumps by {lat_step * 1000.0:.2f} mm (half-widths {hw_n * 1000.0:.2f} mm vs {hw_p * 1000.0:.2f} mm, "
                        f"limit {max_outer_step_m * 1000.0:.2f} mm) across seam — match outer flush profile at split plane!"
                    )
                if top_step > float(max_outer_step_m):
                    violations.append(
                        f"MATING TOP-DECK STEP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' top deck/rail height "
                        f"jumps by {top_step * 1000.0:.2f} mm (limit {max_outer_step_m * 1000.0:.2f} mm) across seam!"
                    )

                # 2a. Check outer hull daylight slit (MUST meet flush at 0.000 mm, NEVER leave a 0.6 mm air gap!)
                outer_seam_gap = seam_pos_start - seam_neg_end
                if outer_seam_gap > float(max_outer_seam_gap_m):
                    violations.append(
                        f"SEAM AIR-SLIT GAP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' outer mating shells "
                        f"have a {outer_seam_gap * 1000.0:.2f} mm daylight slit (limit {max_outer_seam_gap_m * 1000.0:.2f} mm) — "
                        f"meet outer perimeters at EXACT 0.000 mm with 2.0 mm recessed conical inner end-caps & interlocking backing!"
                    )

                # 2b. Check continuous top-spine/rail base continuity right across seam (catches 0.6 mm slits & 5.9 mm broken rail notches!)
                ref_top_z = min(top_z_n, top_z_p)
                sp_lo = ref_top_z - float(spine_band_m[0])
                sp_hi = ref_top_z - float(spine_band_m[1])
                spine_n = [v[best_ax] for v in band_n if sp_lo <= v.z <= sp_hi]
                spine_p = [v[best_ax] for v in band_p if sp_lo <= v.z <= sp_hi]
                if spine_n and spine_p:
                    spine_gap = min(spine_p) - max(spine_n)
                    if spine_gap > float(max_spine_gap_m):
                        violations.append(
                            f"BROKEN CONTINUOUS SPINE/RAIL [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' top rail/spine "
                            f"has a {spine_gap * 1000.0:.2f} mm discontinuity gap across seam (limit {max_spine_gap_m * 1000.0:.2f} mm) — "
                            f"meet both spines at EXACT 0.000 mm with recessed conical end-caps, internal spline key & compute_split_rail_phase_origin!"
                        )

                # 2c. Exact multi-height cross-section contour matching right beside the mating seam!
                #     Slices actual mesh triangles against `c_seam ± 1.2 mm` across 32 slices reaching within
                #     0.4 mm of top/bottom bounds so even 3 mm bottom/top corner chamfers & shoulder curves match!
                z_ov_lo = max(min(v.z for v in band_n), min(v.z for v in band_p)) + 0.0004
                z_ov_hi = min(top_z_n, top_z_p) - 0.0004
                if (z_ov_hi - z_ov_lo) >= 0.012 and int(contour_slices) >= 4:
                    def _slice_contour_at_plane(ob_s, plane_c: float, z_samples: list[float]) -> dict[int, tuple[float, float]]:
                        bm_s = _world_bmesh(ob_s)
                        segs: list[tuple[float, float, float, float]] = []
                        try:
                            bmesh.ops.triangulate(bm_s, faces=bm_s.faces)
                            for f in bm_s.faces:
                                if len(f.verts) != 3:
                                    continue
                                pts = [v.co for v in f.verts]
                                ds = [p[best_ax] - plane_c for p in pts]
                                if (ds[0] > 0.0 and ds[1] > 0.0 and ds[2] > 0.0) or (ds[0] < 0.0 and ds[1] < 0.0 and ds[2] < 0.0):
                                    continue
                                cross_pts: list[tuple[float, float]] = []
                                for e0, e1 in ((0, 1), (1, 2), (2, 0)):
                                    d0, d1 = ds[e0], ds[e1]
                                    if abs(d0) <= 1e-8:
                                        cross_pts.append((float(pts[e0][lat_ax]), float(pts[e0].z)))
                                    elif (d0 > 0.0) != (d1 > 0.0):
                                        t = d0 / (d0 - d1)
                                        p0, p1 = pts[e0], pts[e1]
                                        cross_pts.append((
                                            float(p0[lat_ax] + t * (p1[lat_ax] - p0[lat_ax])),
                                            float(p0.z + t * (p1.z - p0.z)),
                                        ))
                                if len(cross_pts) >= 2:
                                    segs.append((cross_pts[0][0], cross_pts[0][1], cross_pts[1][0], cross_pts[1][1]))
                        finally:
                            bm_s.free()
                        env: dict[int, tuple[float, float]] = {}
                        for zi, zk in enumerate(z_samples):
                            xs: list[float] = []
                            for x0, z0, x1, z1 in segs:
                                if (z0 <= zk <= z1) or (z1 <= zk <= z0):
                                    dz = z1 - z0
                                    if abs(dz) < 1e-9:
                                        xs.extend([x0, x1])
                                    else:
                                        xs.append(x0 + ((zk - z0) / dz) * (x1 - x0))
                            if len(xs) >= 2:
                                env[zi] = (min(xs), max(xs))
                        return env

                    n_sl = int(contour_slices)
                    z_samples = [z_ov_lo + (z_ov_hi - z_ov_lo) * (k / max(1, n_sl - 1)) for k in range(n_sl)]
                    env_n = _slice_contour_at_plane(o_neg, c_seam - 0.0012, z_samples)
                    env_p = _slice_contour_at_plane(o_pos, c_seam + 0.0012, z_samples)
                    worst_step = 0.0
                    worst_info = None
                    for zi, zk in enumerate(z_samples):
                        if zi not in env_n or zi not in env_p:
                            continue
                        lo_n_z, hi_n_z = env_n[zi]
                        lo_p_z, hi_p_z = env_p[zi]
                        st_z = max(abs(lo_n_z - lo_p_z), abs(hi_n_z - hi_p_z))
                        if st_z > worst_step:
                            worst_step = st_z
                            worst_info = (zk, 0.5 * (hi_n_z - lo_n_z), 0.5 * (hi_p_z - lo_p_z))
                    if worst_info is not None and worst_step > float(max_contour_step_m):
                        w_z, w_hn, w_hp = worst_info
                        violations.append(
                            f"MATING CROSS-SECTION CONTOUR STEP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' "
                            f"outer cross-section mismatches by {worst_step * 1000.0:.2f} mm at Z={w_z:.4f} m "
                            f"(half-widths {w_hn * 1000.0:.2f} mm vs {w_hp * 1000.0:.2f} mm, limit {max_contour_step_m * 1000.0:.2f} mm) — "
                            f"match upper/lower bevel slopes & rear collar contour flush across the mating plane!"
                        )

    return violations


def audit_through_seam_light_leaks(
    objs,
    *,
    ray_step_m: float = 0.00025,
    span_step_m: float = 0.0015,
    max_seam_slit_m: float = 0.0028,
    min_leak_rays: int = 2,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate that casts 3D BVH through-rays perpendicular to EVERY mating seam
    across the assembled opaque scene to catch see-through daylight slits, T-holes under rails/trims,
    and levitating horizontal/vertical splits that `min_dist` seam-gap checks miss when an internal pin touches!

    Works across ALL 3D categories (firearms, vehicles, architecture, props, CAD housings):
      - Builds ONE combined BVH across all visible opaque meshes (glass/neon/helpers excluded).
      - Finds every adjacent mating pair `(A, B)` whose bounding boxes meet or slightly overlap (`-15 mm .. +2.0 mm`)
        with `>= 10 mm` shared silhouette overlap.
      - Casts dense `ray_step_m` (`0.25 mm`) rays across the narrow seam window `[c_seam - 2.0 mm, c_seam + 2.0 mm]`
        ONLY at cross-section rows where BOTH flanks (`c_seam - 6.0 mm` AND `c_seam + 6.0 mm`) hit solid opaque
        geometry — guaranteeing genuine cutouts/windows/slots (`>= 8 mm` wide) NEVER trigger false positives while
        EVERY unintended `0.20..2.80 mm` through-seam daylight crack or rail T-hole is caught immediately!
    """
    from mathutils.bvhtree import BVHTree

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.vertices) > 0
        and not o.name.startswith("VF_") and not o.name.startswith("Ref_")
        and str(o.get("sc_role") or "").strip().lower() not in ("glass", "neon")
        and not bool(o.get("vf_is_bulb"))
        and not bool(o.get("vf_door_leaf"))
        and not bool(o.get("vf_bay_door"))
        and o.get("vf_bay_door_id") is None
        and not bool(o.get("vf_movable"))
        and not bool(o.get("vf_wheel"))
    ]
    if len(meshes) < 2:
        return []

    bpy.context.view_layer.update()
    sc_scale = max(float(bpy.context.scene.get("vf_scene_scale") or 1.0), 1e-3)
    verts_all: list[Vector] = []
    tris_all: list[tuple[int, int, int]] = []
    bboxes: dict[str, tuple[Vector, Vector]] = {}

    for ob in meshes:
        bm = _world_bmesh(ob)
        try:
            bmesh.ops.triangulate(bm, faces=bm.faces)
            base = len(verts_all)
            xs, ys, zs = [], [], []
            for v in bm.verts:
                p = v.co.copy()
                verts_all.append(p)
                xs.append(p.x)
                ys.append(p.y)
                zs.append(p.z)
            if not xs:
                continue
            bboxes[ob.name] = (Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))
            for f in bm.faces:
                if len(f.verts) == 3:
                    tris_all.append((f.verts[0].index + base, f.verts[1].index + base, f.verts[2].index + base))
        finally:
            bm.free()

    if not tris_all or len(bboxes) < 2:
        return []

    g_lo = Vector((min(b[0].x for b in bboxes.values()), min(b[0].y for b in bboxes.values()), min(b[0].z for b in bboxes.values())))
    g_hi = Vector((max(b[1].x for b in bboxes.values()), max(b[1].y for b in bboxes.values()), max(b[1].z for b in bboxes.values())))
    max_dim = max(g_hi.x - g_lo.x, g_hi.y - g_lo.y, g_hi.z - g_lo.z) / max(sc_scale, 1e-3)

    # Adaptive scale-aware grid & ray spacing (NO 4.0 m ceiling — works across weapons, props, vehicles & buildings!)
    size_factor = max(1.0, min(12.0, max_dim / 2.5)) if max_dim > 2.5 else 1.0
    sqrt_sf = math.sqrt(size_factor)
    bvh = BVHTree.FromPolygons(verts_all, tris_all, epsilon=0.0)
    ray_step = float(ray_step_m) * sc_scale * min(4.0, sqrt_sf)
    span_step = float(span_step_m) * sc_scale * size_factor
    flank_off = 0.0060 * sc_scale * min(4.0, size_factor)
    half_win = 0.0022 * sc_scale * min(3.0, sqrt_sf)
    max_slit = float(max_seam_slit_m) * sc_scale * min(3.0, sqrt_sf)
    max_span_samples = 180
    ray_span = max(2.0, (g_hi - g_lo).length * 2.5)
    x_orig = g_lo.x - 0.5 * ray_span
    z_orig = g_hi.z + 0.5 * ray_span
    y_orig = g_lo.y - 0.5 * ray_span

    def _hit_x(y_q: float, z_q: float) -> bool:
        return bvh.ray_cast(Vector((x_orig, y_q, z_q)), Vector((1.0, 0.0, 0.0)), ray_span * 2.0)[0] is not None

    def _hit_y(x_q: float, z_q: float) -> bool:
        return bvh.ray_cast(Vector((x_q, y_orig, z_q)), Vector((0.0, 1.0, 0.0)), ray_span * 2.0)[0] is not None

    def _hit_z(x_q: float, y_q: float) -> bool:
        return bvh.ray_cast(Vector((x_q, y_q, z_orig)), Vector((0.0, 0.0, -1.0)), ray_span * 2.0)[0] is not None

    violations: list[str] = []
    seen_seams: set[tuple[str, int, int]] = set()
    valid_meshes = [o for o in meshes if o.name in bboxes]

    for i in range(len(valid_meshes)):
        oa = valid_meshes[i]
        mna, mxa = bboxes[oa.name]
        for j in range(i + 1, len(valid_meshes)):
            ob = valid_meshes[j]
            mnb, mxb = bboxes[ob.name]
            ov_x = min(mxa.x, mxb.x) - max(mna.x, mnb.x)
            ov_y = min(mxa.y, mxb.y) - max(mna.y, mnb.y)
            ov_z = min(mxa.z, mxb.z) - max(mna.z, mnb.z)

            # 1) Y-axis vertical seam (viewed along +X AND top-down -Z)
            if ov_x >= 0.006 * sc_scale and ov_z >= 0.010 * sc_scale:
                for (o1, mn1, mx1, o2, mn2, mx2) in ((oa, mna, mxa, ob, mnb, mxb), (ob, mnb, mxb, oa, mna, mxa)):
                    sep = mn2.y - mx1.y
                    if not (-0.015 * sc_scale <= sep <= 0.0020 * sc_scale):
                        continue
                    same_grp = bool(
                        str(o1.get("vf_continuous_seam_group") or "").strip()
                        and str(o1.get("vf_continuous_seam_group") or "").strip() == str(o2.get("vf_continuous_seam_group") or "").strip()
                    )
                    c_y = 0.5 * (mx1.y + mn2.y) if sep >= -0.0015 * sc_scale else mn2.y
                    if same_grp:
                        mw1, mw2 = o1.matrix_world, o2.matrix_world
                        z_mid1 = 0.5 * (mn1.z + mx1.z)
                        z_mid2 = 0.5 * (mn2.z + mx2.z)
                        oy1 = [((mw1 @ v.co).y) for v in o1.data.vertices if (mw1 @ v.co).z >= z_mid1]
                        oy2 = [((mw2 @ v.co).y) for v in o2.data.vertices if (mw2 @ v.co).z >= z_mid2]
                        if oy1 and oy2:
                            c_y = 0.5 * (max(oy1) + min(oy2))
                    seam_key = ("Y", int(round(c_y / (0.003 * sc_scale))), 0)
                    if seam_key in seen_seams:
                        continue
                    y_lo, y_hi = c_y - half_win, c_y + half_win
                    z0 = max(mn1.z, mn2.z) + 0.0020 * sc_scale
                    z1 = min(mx1.z, mx2.z) - 0.0020 * sc_scale
                    if z1 <= z0:
                        continue
                    ny = min(32, max(5, int((y_hi - y_lo) / ray_step) + 1))
                    nz = min(max_span_samples, max(5, int((z1 - z0) / span_step) + 1))
                    leaks_side: list[tuple[float, float]] = []
                    for iz in range(nz):
                        zv = z0 + (z1 - z0) * iz / max(1, nz - 1)
                        if not (_hit_x(c_y - flank_off, zv) and _hit_x(c_y + flank_off, zv)):
                            continue
                        row_miss: list[float] = []
                        for iy in range(ny):
                            yv = y_lo + (y_hi - y_lo) * iy / max(1, ny - 1)
                            if not _hit_x(yv, zv):
                                row_miss.append(yv)
                        if row_miss and (max(row_miss) - min(row_miss)) <= max_slit:
                            for yv in row_miss:
                                leaks_side.append((yv, zv))
                    x0 = max(mn1.x, mn2.x) + 0.0020 * sc_scale
                    x1 = min(mx1.x, mx2.x) - 0.0020 * sc_scale
                    leaks_top: list[tuple[float, float]] = []
                    if x1 > x0:
                        nx = min(max_span_samples, max(5, int((x1 - x0) / span_step) + 1))
                        for ix in range(nx):
                            xv = x0 + (x1 - x0) * ix / max(1, nx - 1)
                            if not (_hit_z(xv, c_y - flank_off) and _hit_z(xv, c_y + flank_off)):
                                continue
                            row_miss_t: list[float] = []
                            for iy in range(ny):
                                yv = y_lo + (y_hi - y_lo) * iy / max(1, ny - 1)
                                if not _hit_z(xv, yv):
                                    row_miss_t.append(yv)
                            if row_miss_t and (max(row_miss_t) - min(row_miss_t)) <= max_slit:
                                for yv in row_miss_t:
                                    leaks_top.append((xv, yv))
                    if len(leaks_side) >= min_leak_rays or len(leaks_top) >= min_leak_rays:
                        seen_seams.add(seam_key)
                        parts_msg = []
                        if len(leaks_side) >= min_leak_rays:
                            ys = [p[0] for p in leaks_side]
                            zs = [p[1] for p in leaks_side]
                            parts_msg.append(
                                f"side={len(leaks_side)} rays (Y=[{min(ys):.4f}..{max(ys):.4f}], Z=[{min(zs):.4f}..{max(zs):.4f}])"
                            )
                        if len(leaks_top) >= min_leak_rays:
                            ys = [p[1] for p in leaks_top]
                            parts_msg.append(f"top={len(leaks_top)} rays (Y=[{min(ys):.4f}..{max(ys):.4f}])")
                        violations.append(
                            f"SEAM LIGHT-LEAK / THROUGH-HOLE (Y-seam): '{o1.name}' <-> '{o2.name}' has daylight passing "
                            f"straight through seam ({', '.join(parts_msg)}) — close outer shells to EXACT 0.000 mm with "
                            f"recessed conical inner end-caps + internal interlocking backing flange (ZERO 0.6 mm air slits)!"
                        )

            # 2) Z-axis horizontal seam (e.g. Upper <-> Lower receiver split, stepped chassis/deck seam, viewed along +X)
            if ov_x >= 0.008 * sc_scale and ov_y >= 0.015 * sc_scale:
                for (o1, mn1, mx1, o2, mn2, mx2) in ((oa, mna, mxa, ob, mnb, mxb), (ob, mnb, mxb, oa, mna, mxa)):
                    sep = mn2.z - mx1.z
                    is_stepped_seat = (mn1.z + 0.008 * sc_scale < mn2.z < mx1.z - 0.002 * sc_scale) and (mx2.z > mx1.z - 0.002 * sc_scale)
                    if not ((-0.006 * sc_scale <= sep <= 0.0020 * sc_scale) or is_stepped_seat):
                        continue
                    c_z = 0.5 * (mx1.z + mn2.z) if (-0.0015 * sc_scale <= sep <= 0.0020 * sc_scale) else mn2.z
                    seam_key = ("Z", int(round(c_z / (0.003 * sc_scale))), 0)
                    if seam_key in seen_seams:
                        continue
                    z_lo, z_hi = c_z - half_win, c_z + half_win
                    y0 = max(mn1.y, mn2.y) + 0.0030 * sc_scale
                    y1 = min(mx1.y, mx2.y) - 0.0030 * sc_scale
                    if y1 <= y0:
                        continue
                    nz = min(32, max(5, int((z_hi - z_lo) / ray_step) + 1))
                    ny = min(max_span_samples, max(5, int((y1 - y0) / (span_step * 1.5)) + 1))
                    leaks_z: list[tuple[float, float]] = []
                    for iy in range(ny):
                        yv = y0 + (y1 - y0) * iy / max(1, ny - 1)
                        if not (_hit_x(yv, c_z - flank_off) and _hit_x(yv, c_z + flank_off)):
                            continue
                        row_miss_z: list[float] = []
                        for iz in range(nz):
                            zv = z_lo + (z_hi - z_lo) * iz / max(1, nz - 1)
                            if not _hit_x(yv, zv):
                                row_miss_z.append(zv)
                        if row_miss_z and (max(row_miss_z) - min(row_miss_z)) <= max_slit:
                            for zv in row_miss_z:
                                leaks_z.append((yv, zv))
                    if len(leaks_z) >= min_leak_rays:
                        seen_seams.add(seam_key)
                        ys = [p[0] for p in leaks_z]
                        zs = [p[1] for p in leaks_z]
                        violations.append(
                            f"SEAM LIGHT-LEAK / THROUGH-HOLE (Z-seam): '{o1.name}' <-> '{o2.name}' has {len(leaks_z)} "
                            f"daylight rays passing through horizontal split (Y=[{min(ys):.4f}..{max(ys):.4f}], "
                            f"Z=[{min(zs):.4f}..{max(zs):.4f}]) — seat outer skirt at EXACT 0.000 mm with angled inner bevel & internal dust-seal lip!"
                        )

            # 3) X-axis lateral seam (e.g. left/right split housings or vehicle door/fender, viewed along +Y)
            if ov_y >= 0.010 * sc_scale and ov_z >= 0.010 * sc_scale:
                for (o1, mn1, mx1, o2, mn2, mx2) in ((oa, mna, mxa, ob, mnb, mxb), (ob, mnb, mxb, oa, mna, mxa)):
                    sep = mn2.x - mx1.x
                    if not (-0.008 * sc_scale <= sep <= 0.0020 * sc_scale):
                        continue
                    c_x = 0.5 * (mx1.x + mn2.x) if sep >= -0.0015 * sc_scale else mn2.x
                    seam_key = ("X", int(round(c_x / (0.003 * sc_scale))), 0)
                    if seam_key in seen_seams:
                        continue
                    x_lo, x_hi = c_x - half_win, c_x + half_win
                    z0 = max(mn1.z, mn2.z) + 0.0020 * sc_scale
                    z1 = min(mx1.z, mx2.z) - 0.0020 * sc_scale
                    if z1 <= z0:
                        continue
                    nx = min(32, max(5, int((x_hi - x_lo) / ray_step) + 1))
                    nz = min(max_span_samples, max(5, int((z1 - z0) / span_step) + 1))
                    leaks_x: list[tuple[float, float]] = []
                    for iz in range(nz):
                        zv = z0 + (z1 - z0) * iz / max(1, nz - 1)
                        if not (_hit_y(c_x - flank_off, zv) and _hit_y(c_x + flank_off, zv)):
                            continue
                        row_miss_x: list[float] = []
                        for ix in range(nx):
                            xv = x_lo + (x_hi - x_lo) * ix / max(1, nx - 1)
                            if not _hit_y(xv, zv):
                                row_miss_x.append(xv)
                        if row_miss_x and (max(row_miss_x) - min(row_miss_x)) <= max_slit:
                            for xv in row_miss_x:
                                leaks_x.append((xv, zv))
                    if len(leaks_x) >= min_leak_rays:
                        seen_seams.add(seam_key)
                        xs = [p[0] for p in leaks_x]
                        zs = [p[1] for p in leaks_x]
                        violations.append(
                            f"SEAM LIGHT-LEAK / THROUGH-HOLE (X-seam): '{o1.name}' <-> '{o2.name}' has {len(leaks_x)} "
                            f"daylight rays passing through lateral split (X=[{min(xs):.4f}..{max(xs):.4f}], "
                            f"Z=[{min(zs):.4f}..{max(zs):.4f}]) — close split to 0.000 mm with recessed conical caps & interlocking overlap!"
                        )

    return violations


def audit_coplanar_zfighting_and_holes(
    objs,
    *,
    zf_eps_m: float = 0.0025,
    small_face_eps_m: float = 0.0012,
    opp_eps_m: float = 0.0005,
    min_panel_overlap_area_m2: float = 0.0025,
    min_hole_perim_m: float = 0.04,
    check_open_holes: bool = True,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`coplanar-zfighting-and-hole-audit`): Catch intra/inter-object coplanar Z-fighting (<= 2.5mm) & open architectural holes (v3.3).

    Check A — Coplanar Overlapping Faces (Intra-Mesh & Inter-Object):
      - Same-facing parallel faces (`dot >= cos(8 deg)`) within `<= 2.5 mm` (`zf_eps_m * sc`) on architectural
        panels (`2D overlap area >= 0.0025 m^2`, i.e., `5cm x 5cm`) OR `<= 1.2 mm` on smaller faces (`>= 0.0004 m^2`,
        `>= 20%` overlap ratio) — catching stairwell fascia/ceiling/floor coplanar overlaps missed by `1.0 mm` checks!
      - Opposite-facing coplanar zero-thickness doubled sheets / overlapping fascia-soffit faces within `<= 0.5 mm`
        inside the same object (or same connected island), exempting flush modular/floor rest contacts.
    Check B — Unintended Open Boundary Holes / Slits in Closed Architectural Shells, Bulkheads & Fascias:
      - Detects open boundary edge loops (`len(e.link_faces) == 1`, perimeter `>= 40 mm`) in closed 3D architectural
        shells, bulkheads, fascias, ceilings, floors, canopies, and cores (opt-out: `vf_open_shell=True`).
    Fix via `vflib.arch.resolve_coplanar_zfighting_faces(...)` or `vflib.arch.build_welded_opening_fascia_bmesh(...)`.
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    eps_panel = max(0.0010, float(zf_eps_m)) * sc
    eps_small = max(0.0006, min(float(small_face_eps_m), float(zf_eps_m))) * sc
    eps_opp = max(0.0002, float(opp_eps_m)) * sc
    min_panel_a = max(1e-4, float(min_panel_overlap_area_m2)) * sc * sc
    min_small_a = 0.0004 * sc * sc
    min_hole_p = max(0.01, float(min_hole_perim_m)) * sc
    cos_8deg = math.cos(math.radians(8.0))

    shell_kw = (
        "wall", "shell", "ceiling", "ceil", "soffit", "floor", "slab", "deck", "fascia",
        "bulkhead", "canopy", "marquee", "stairwell", "stair", "core", "pilaster",
        "column", "parapet", "coping", "plinth", "arch", "frame", "jamb", "portal",
        "casing", "roof", "coaming", "beam", "sill",
    )
    shell_roles = (
        "wall_shell", "floor", "floor_slab", "slab", "ceiling", "ceiling_slab", "soffit",
        "canopy", "fascia", "bulkhead", "stairwell", "stair", "core", "pilaster",
        "parapet_coping", "parapet_step", "plinth", "door_frame", "window_frame",
        "portal_frame", "skylight", "wall_vent", "roof",
    )
    open_exempt_kw = ("leaf", "foliage", "plant", "tree", "palm", "cloth", "curtain", "napkin", "paper", "card", "decal")

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_allow_coplanar_overlap"))
        and not bool(o.get("vf_is_3d_text"))
    ]
    if not meshes:
        return []

    def _is_mutually_exclusive(oa, ob_) -> bool:
        sa = str(oa.get("vf_modular_slot") or "").strip()
        sb = str(ob_.get("vf_modular_slot") or "").strip()
        if not sa or not sb or sa != sb:
            return False
        va = str(oa.get("vf_modular_variant") or "").strip()
        vb = str(ob_.get("vf_modular_variant") or "").strip()
        return bool(va and vb and va != vb)

    def _face_2d_overlap_area(f1_pts: list[Vector], n1: Vector, f2_pts: list[Vector]) -> tuple[float, float, float]:
        u, v = _ortho_basis_for_plane(n1)
        p1 = [(float(p.dot(u)), float(p.dot(v))) for p in f1_pts]
        p2 = [(float(p.dot(u)), float(p.dot(v))) for p in f2_pts]
        # Fast 2D AABB pre-reject
        if (
            max(p[0] for p in p1) < min(p[0] for p in p2) - 1e-6
            or max(p[0] for p in p2) < min(p[0] for p in p1) - 1e-6
            or max(p[1] for p in p1) < min(p[1] for p in p2) - 1e-6
            or max(p[1] for p in p2) < min(p[1] for p in p1) - 1e-6
        ):
            return 0.0, 0.0, 0.0
        a1 = _poly_area_2d(p1)
        a2 = _poly_area_2d(p2)
        if a1 < 1e-10 or a2 < 1e-10:
            return 0.0, a1, a2
        # Ensure CCW winding for clipping
        s1 = sum(p1[k][0] * p1[(k + 1) % len(p1)][1] - p1[(k + 1) % len(p1)][0] * p1[k][1] for k in range(len(p1)))
        s2 = sum(p2[k][0] * p2[(k + 1) % len(p2)][1] - p2[(k + 1) % len(p2)][0] * p2[k][1] for k in range(len(p2)))
        if s1 < 0.0:
            p1.reverse()
        if s2 < 0.0:
            p2.reverse()
        clipped = _clip_poly_2d(p1, p2)
        if len(clipped) < 3:
            return 0.0, a1, a2
        return _poly_area_2d(clipped), a1, a2

    records: list[dict] = []
    seen_proto: set[tuple] = set()
    violations: list[str] = []

    try:
        for ob in meshes:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            if not bm.faces:
                bm.free()
                continue
            xs = [float(v.co.x) for v in bm.verts]
            ys = [float(v.co.y) for v in bm.verts]
            zs = [float(v.co.z) for v in bm.verts]
            lo = Vector((min(xs), min(ys), min(zs)))
            hi = Vector((max(xs), max(ys), max(zs)))
            vert_isl, isls = _connected_islands_data(bm)
            isl_closed: dict[int, bool] = {}
            for isl in isls:
                gid = int(isl["id"])
                isl_closed[gid] = all(
                    len(e.link_faces) == 2
                    for fi_i in isl["faces"]
                    if 0 <= fi_i < len(bm.faces)
                    for e in bm.faces[fi_i].edges
                )
            bvh = BVHTree.FromBMesh(bm)
            me_ptr = ob.data.as_pointer() if ob.data is not None else 0
            s = ob.scale
            has_topo_mods = any(
                getattr(md, "show_viewport", True) and md.type not in ("EDGE_SPLIT", "WEIGHTED_NORMAL")
                for md in ob.modifiers
            )
            pkey = (me_ptr, round(float(s.x), 4), round(float(s.y), 4), round(float(s.z), 4)) if (me_ptr and not has_topo_mods) else None
            is_dup_proto = bool(pkey is not None and pkey in seen_proto)
            if pkey is not None:
                seen_proto.add(pkey)
            records.append({
                "ob": ob,
                "bm": bm,
                "bvh": bvh,
                "lo": lo,
                "hi": hi,
                "vert_isl": vert_isl,
                "isl_closed": isl_closed,
                "is_dup_proto": is_dup_proto,
            })

        def _is_coplanar_zfight(
            f1: bmesh.types.BMFace,
            f2: bmesh.types.BMFace,
            *,
            same_obj: bool,
            same_isl: bool,
            obj_is_hybrid: bool,
            both_closed: bool = True,
        ) -> tuple[bool, float, float]:
            n1, n2 = f1.normal, f2.normal
            if n1.length < 0.5 or n2.length < 0.5:
                return False, 0.0, 0.0
            dot_n = float(n1.dot(n2))
            if abs(dot_n) < cos_8deg:
                return False, 0.0, 0.0
            pts1 = [v.co for v in f1.verts]
            pts2 = [v.co for v in f2.verts]
            c1 = f1.calc_center_median()
            c2 = f2.calc_center_median()
            pd1 = abs(float((c1 - pts2[0]).dot(n2)))
            pd2 = abs(float((c2 - pts1[0]).dot(n1)))
            pd = max(pd1, pd2)
            if pd > eps_panel:
                return False, 0.0, 0.0
            ov_a, a1, a2 = _face_2d_overlap_area(pts1, n1, pts2)
            if ov_a <= 1e-8:
                return False, 0.0, 0.0
            min_a = min(a1, a2)
            ratio = ov_a / max(min_a, 1e-10)
            if dot_n > 0.0:
                if ov_a >= min_panel_a and ratio >= 0.10 and pd <= eps_panel:
                    return True, pd, ov_a
                if min_a >= min_small_a and ratio >= 0.20 and pd <= eps_small:
                    return True, pd, ov_a
                return False, 0.0, 0.0
            # Opposite-facing: ONLY flag intra-object zero-thickness doubled sheets (same_isl)
            # or open-sheet back-to-back collisions (`not both_closed`). Distinct closed solids
            # resting flush back-to-back (cushion on seat pan, countertop on cabinet) are hidden
            # interior contacts with zero visual z-fighting!
            if same_obj and pd <= eps_opp and ratio >= 0.25 and not obj_is_hybrid:
                if same_isl:
                    return True, pd, ov_a
                if (not both_closed) and ov_a >= min_panel_a:
                    return True, pd, ov_a
            return False, 0.0, 0.0

        # ---- Check A1: Intra-Mesh Coplanar Z-Fighting ----
        for rec in records:
            if rec["is_dup_proto"]:
                continue
            ob = rec["ob"]
            bm = rec["bm"]
            bvh = rec["bvh"]
            vert_isl = rec["vert_isl"]
            is_hybrid = str(ob.get("vf_assembly_mode") or "").strip().lower() == "hybrid" or bool(ob.get("vf_ugc_type"))
            n_f = len(bm.faces)
            if n_f < 2:
                continue
            step = max(1, n_f // 25000)
            hits_pts: list[Vector] = []
            hit_faces: list[bmesh.types.BMFace] = []
            max_ov_a = 0.0
            min_pd = float("inf")
            seen_pairs: set[tuple[int, int]] = set()

            for fi in range(0, n_f, step):
                f1 = bm.faces[fi]
                if f1.normal.length < 0.5 or len(f1.verts) < 3:
                    continue
                if float(f1.calc_area()) < min_small_a:
                    continue
                pts1 = [v.co for v in f1.verts]
                vset1 = {v.index for v in f1.verts}
                c1 = f1.calc_center_median()
                probes = [c1]
                # Multi-point probes on large faces so long fascia slabs meet small rim quads!
                if max((p - c1).length_squared for p in pts1) > (0.18 * sc) ** 2:
                    for k_p in range(len(pts1)):
                        probes.append(c1.lerp(pts1[k_p], 0.55))
                        probes.append(0.5 * (pts1[k_p] + pts1[(k_p + 1) % len(pts1)]))
                cand_js: set[int] = set()
                for pr in probes[:9]:
                    for _, _, fj_idx, _ in bvh.find_nearest_range(pr, eps_panel * 1.15):
                        if fj_idx is not None and fj_idx != fi:
                            cand_js.add(fj_idx)
                for fj in cand_js:
                    pair_k = (fi, fj) if fi < fj else (fj, fi)
                    if pair_k in seen_pairs:
                        continue
                    f2 = bm.faces[fj]
                    if any(v.index in vset1 for v in f2.verts):
                        continue
                    g1 = vert_isl[f1.verts[0].index]
                    g2 = vert_isl[f2.verts[0].index]
                    isl_cl = rec["isl_closed"]
                    ok_zf, pd, ov_a = _is_coplanar_zfight(
                        f1,
                        f2,
                        same_obj=True,
                        same_isl=(g1 == g2),
                        obj_is_hybrid=is_hybrid,
                        both_closed=(isl_cl.get(g1, True) and isl_cl.get(g2, True)),
                    )
                    if ok_zf:
                        seen_pairs.add(pair_k)
                        hits_pts.append(0.5 * (c1 + f2.calc_center_median()))
                        hit_faces.append(f1)
                        if ov_a > max_ov_a:
                            max_ov_a = ov_a
                        if pd < min_pd:
                            min_pd = pd
                        if len(seen_pairs) >= 64:
                            break
                if len(seen_pairs) >= 64:
                    break

            if seen_pairs:
                z_id, z_lbl = dominant_zone_for_faces(ob, bm, hit_faces)
                cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(hits_pts)
                violations.append(
                    f"INTRA-MESH COPLANAR Z-FIGHTING on '{ob.name}': {len(seen_pairs)} overlapping coplanar "
                    f"face pair(s) (offset={min_pd / sc * 1000.0:.2f}mm <= {zf_eps_m * 1000.0:.1f}mm, "
                    f"max_overlap={max_ov_a / (sc * sc) * 1e4:.1f}cm^2) — delete redundant coplanar backing faces "
                    f"via vflib.arch.resolve_coplanar_zfighting_faces()!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="coplanar-zfighting-and-hole-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[z_id] if z_id > 0 else [],
                    count=len(seen_pairs),
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail=f"{len(seen_pairs)} intra-mesh coplanar z-fighting face pair(s) (offset {min_pd / sc * 1000.0:.2f}mm)",
                )

        # ---- Check A2: Inter-Object Coplanar Z-Fighting ----
        n_rec = len(records)
        for ia in range(n_rec):
            ra = records[ia]
            oa = ra["ob"]
            for ib in range(ia + 1, n_rec):
                rb = records[ib]
                ob_ = rb["ob"]
                if _is_mutually_exclusive(oa, ob_):
                    continue
                if not _aabb_overlap(ra["lo"], ra["hi"], rb["lo"], rb["hi"], margin=eps_panel):
                    continue
                ov_lo = Vector((max(ra["lo"].x, rb["lo"].x) - eps_panel, max(ra["lo"].y, rb["lo"].y) - eps_panel, max(ra["lo"].z, rb["lo"].z) - eps_panel))
                ov_hi = Vector((min(ra["hi"].x, rb["hi"].x) + eps_panel, min(ra["hi"].y, rb["hi"].y) + eps_panel, min(ra["hi"].z, rb["hi"].z) + eps_panel))

                src_r, dst_r = (ra, rb) if len(ra["bm"].faces) <= len(rb["bm"].faces) else (rb, ra)
                src_bm, dst_bm, dst_bvh = src_r["bm"], dst_r["bm"], dst_r["bvh"]
                step_b = max(1, len(src_bm.faces) // 20000)
                pair_hits: list[Vector] = []
                src_hit_faces: list[bmesh.types.BMFace] = []
                min_pd = float("inf")
                max_ov_a = 0.0
                seen_ij: set[tuple[int, int]] = set()

                for fi in range(0, len(src_bm.faces), step_b):
                    f1 = src_bm.faces[fi]
                    if f1.normal.length < 0.5 or len(f1.verts) < 3 or float(f1.calc_area()) < min_small_a:
                        continue
                    pts1 = [v.co for v in f1.verts]
                    if (
                        max(p.x for p in pts1) < ov_lo.x or min(p.x for p in pts1) > ov_hi.x
                        or max(p.y for p in pts1) < ov_lo.y or min(p.y for p in pts1) > ov_hi.y
                        or max(p.z for p in pts1) < ov_lo.z or min(p.z for p in pts1) > ov_hi.z
                    ):
                        continue
                    c1 = f1.calc_center_median()
                    probes = [c1]
                    if max((p - c1).length_squared for p in pts1) > (0.18 * sc) ** 2:
                        for k_p in range(len(pts1)):
                            probes.append(c1.lerp(pts1[k_p], 0.55))
                            probes.append(0.5 * (pts1[k_p] + pts1[(k_p + 1) % len(pts1)]))
                    cand_js: set[int] = set()
                    for pr in probes[:9]:
                        for _, _, fj_idx, _ in dst_bvh.find_nearest_range(pr, eps_panel * 1.15):
                            if fj_idx is not None:
                                cand_js.add(fj_idx)
                    for fj in cand_js:
                        if (fi, fj) in seen_ij:
                            continue
                        f2 = dst_bm.faces[fj]
                        ok_zf, pd, ov_a = _is_coplanar_zfight(
                            f1, f2, same_obj=False, same_isl=False, obj_is_hybrid=False
                        )
                        if ok_zf:
                            seen_ij.add((fi, fj))
                            pair_hits.append(0.5 * (c1 + f2.calc_center_median()))
                            src_hit_faces.append(f1)
                            if ov_a > max_ov_a:
                                max_ov_a = ov_a
                            if pd < min_pd:
                                min_pd = pd
                            if len(seen_ij) >= 64:
                                break
                    if len(seen_ij) >= 64:
                        break

                if seen_ij:
                    z_id, z_lbl = dominant_zone_for_faces(src_r["ob"], src_bm, src_hit_faces)
                    cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(pair_hits)
                    violations.append(
                        f"INTER-OBJECT COPLANAR Z-FIGHTING between '{oa.name}' <-> '{ob_.name}': {len(seen_ij)} "
                        f"overlapping coplanar face pair(s) (offset={min_pd / sc * 1000.0:.2f}mm <= {zf_eps_m * 1000.0:.1f}mm, "
                        f"max_overlap={max_ov_a / (sc * sc) * 1e4:.1f}cm^2) — delete overlapping faces or build welded "
                        f"opening collar via vflib.arch.build_welded_opening_fascia_bmesh()!"
                        + format_zone_tag(z_lbl, cen_mm)
                    )
                    emit_diagnostic(
                        audit="coplanar-zfighting-and-hole-audit",
                        severity="error",
                        obj_name=f"{oa.name}<->{ob_.name}",
                        zone=z_lbl,
                        zone_ids=[z_id] if z_id > 0 else [],
                        count=len(seen_ij),
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"{len(seen_ij)} inter-object coplanar z-fighting face pair(s) (offset {min_pd / sc * 1000.0:.2f}mm)",
                    )

        # ---- Check B: Unintended Open Boundary Holes / Slits in Closed 3D Architectural Shells & Fascias ----
        if check_open_holes:
            for rec in records:
                if rec["is_dup_proto"]:
                    continue
                ob = rec["ob"]
                if bool(ob.get("vf_open_shell")) or bool(ob.get("vf_allow_open_shell")) or _is_exempt_organic_nature_or_cloth(ob):
                    continue
                low = ob.name.lower()
                if any(k in low for k in open_exempt_kw):
                    continue
                role = _arch_role(ob)
                is_arch_shell = role in shell_roles or any(k in low for k in shell_kw)
                if not is_arch_shell:
                    continue
                bm = rec["bm"]
                dims = rec["hi"] - rec["lo"]
                # Skip intentional 1-sided zero-thickness sheets (`min_dim < 12 mm`)
                if min(float(dims.x), float(dims.y), float(dims.z)) < 0.012 * sc:
                    continue
                open_edges = [e for e in bm.edges if len(e.link_faces) == 1]
                if len(open_edges) < 3:
                    continue
                # Skip genuinely 1-sided open sheets/canopies (> 40% open edges, e.g. single-sheet roof/canopy),
                # while catching 5-face missing-side bulkheads (4/12 = 33.3% open edges!) and real cutouts!
                if len(open_edges) / max(1, len(bm.edges)) > 0.40:
                    continue

                # Trace connected open-boundary loops/chains
                adj: dict[int, list[bmesh.types.BMEdge]] = {}
                for e in open_edges:
                    adj.setdefault(e.verts[0].index, []).append(e)
                    adj.setdefault(e.verts[1].index, []).append(e)
                visited_e: set[int] = set()
                hole_loops: list[tuple[float, list[Vector], list[bmesh.types.BMFace]]] = []
                for e0 in open_edges:
                    if e0.index in visited_e:
                        continue
                    stack = [e0]
                    comp_e: list[bmesh.types.BMEdge] = []
                    visited_e.add(e0.index)
                    while stack:
                        ce = stack.pop()
                        comp_e.append(ce)
                        for v in ce.verts:
                            for ne in adj.get(v.index, ()):
                                if ne.index not in visited_e:
                                    visited_e.add(ne.index)
                                    stack.append(ne)
                    if len(comp_e) < 3:
                        continue
                    perim = sum(float(ce.calc_length()) for ce in comp_e)
                    if perim < min_hole_p:
                        continue
                    pts_h = [v.co.copy() for ce in comp_e for v in ce.verts]
                    adj_f = [ce.link_faces[0] for ce in comp_e if ce.link_faces]
                    hole_loops.append((perim, pts_h, adj_f))

                if hole_loops:
                    hole_loops.sort(key=lambda t: t[0], reverse=True)
                    worst_perim, worst_pts, worst_faces = hole_loops[0]
                    z_id, z_lbl = dominant_zone_for_faces(ob, bm, worst_faces)
                    cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(worst_pts)
                    hx = (max(p.x for p in worst_pts) - min(p.x for p in worst_pts)) / sc * 1000.0
                    hy = (max(p.y for p in worst_pts) - min(p.y for p in worst_pts)) / sc * 1000.0
                    hz = (max(p.z for p in worst_pts) - min(p.z for p in worst_pts)) / sc * 1000.0
                    dims_sorted = sorted((hx, hy, hz), reverse=True)
                    violations.append(
                        f"OPEN BOUNDARY HOLE / SLIT on architectural shell '{ob.name}': {len(hole_loops)} "
                        f"unintended open boundary hole(s) (largest {dims_sorted[0]:.0f}x{dims_sorted[1]:.0f}mm, "
                        f"perimeter={worst_perim / sc * 1000.0:.0f}mm, {len(open_edges)} open edges) — close "
                        f"bulkhead/fascia/shell watertightly via vflib.arch.build_welded_opening_fascia_bmesh()!"
                        + format_zone_tag(z_lbl, cen_mm)
                    )
                    emit_diagnostic(
                        audit="coplanar-zfighting-and-hole-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=z_lbl,
                        zone_ids=[z_id] if z_id > 0 else [],
                        count=len(hole_loops),
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"{len(hole_loops)} open boundary hole(s), largest {dims_sorted[0]:.0f}x{dims_sorted[1]:.0f}mm",
                    )
    finally:
        for rec in records:
            rec["bm"].free()

    return violations
