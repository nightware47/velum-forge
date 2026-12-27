"""Wall continuity, plinth miters, site pavement, lighting, trim & fixture audits (`vflib._integrity.arch_site`)."""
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


def audit_grounding_and_clearances(objs, floor_z=0.0, obstacles_xy_r=(), tol=0.003):
    """Audit world `min_z >= floor_z - tol`, floating plinths (`min_z > expected_ground_z + tol`),
    and `2D` clearance from obstacle `(x, y, r)` circles."""
    import bpy
    from mathutils import Vector

    bpy.context.view_layer.update()
    violations = []
    bvh_ground, ground_top_z = _build_site_ground_bvh(objs)
    for o in objs:
        if o is None or o.type != "MESH" or not o.bound_box:
            continue
        corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
        mnz = min(c.z for c in corners)
        mxz = max(c.z for c in corners)
        cx = 0.5 * (min(c.x for c in corners) + max(c.x for c in corners))
        cy = 0.5 * (min(c.y for c in corners) + max(c.y for c in corners))
        if mnz < floor_z - tol:
            violations.append(f"{o.name}: min_z={mnz:.4f} < floor_z={floor_z:.4f}")
        # Floating plinth check (`vf_arch_role == "plinth"` or `*Plinth*`)
        is_plinth = _arch_role(o) == "plinth" or "plinth" in o.name.lower()
        if is_plinth:
            if o.get("vf_ground_z") is not None:
                exp_gz = float(o.get("vf_ground_z"))
            else:
                fb = ground_top_z if ground_top_z is not None else float(floor_z)
                exp_gz = _sample_ground_z_under(bvh_ground, cx, cy, mxz + 0.20, fb)
            if mnz > exp_gz + tol:
                violations.append(
                    f"{o.name}: floating plinth base (min_z={mnz:.4f}m > expected_ground_z={exp_gz:.4f}m "
                    f"+ {tol * 1000.0:.1f}mm; gap={(mnz - exp_gz) * 1000.0:.1f}mm)"
                )
        if obstacles_xy_r:
            rx = 0.5 * (max(c.x for c in corners) - min(c.x for c in corners))
            ry = 0.5 * (max(c.y for c in corners) - min(c.y for c in corners))
            r_obj = min(rx, ry) * 0.45
            for ox, oy, orad in obstacles_xy_r:
                dist = ((cx - ox) ** 2 + (cy - oy) ** 2) ** 0.5
                if dist < (orad + r_obj - tol):
                    violations.append(f"{o.name}: overlaps obstacle ({ox:.2f},{oy:.2f}) dist={dist:.3f}")
    return violations


def audit_lighting_fixtures(objs, ceiling_z=None, tol=0.002):
    """Audit architectural lighting: zero upward ceiling clipping (`max_z <= ceiling_z + tol`) & separate `neon` bulbs."""
    import bpy
    from mathutils import Vector

    bpy.context.view_layer.update()
    violations = []
    meshes = [o for o in objs if o is not None and o.type == "MESH" and o.bound_box]
    light_kw = ("pendant", "chandelier", "downlight", "sconce", "lantern", "lamp", "picture_light")
    neon_bulbs = [
        o for o in meshes
        if str(o.get("sc_role") or "").lower() == "neon" or bool(o.get("vf_is_bulb"))
    ]
    fixtures = [
        o for o in meshes
        if o not in neon_bulbs and any(k in o.name.lower() for k in light_kw)
    ]

    if fixtures and not neon_bulbs:
        violations.append(
            f"Found {len(fixtures)} light fixture housing(s) ({fixtures[0].name}...) with 0 separate sc_role='neon' bulb objects"
        )

    if ceiling_z is not None:
        cz = float(ceiling_z)
        ceiling_kw = ("pendant", "chandelier", "downlight", "soffit")
        for o in fixtures + neon_bulbs:
            low = o.name.lower()
            if not any(k in low for k in ceiling_kw):
                continue
            corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
            mxz = max(c.z for c in corners)
            if mxz > cz + tol:
                violations.append(f"{o.name}: clips upward through ceiling (max_z={mxz:.4f} > ceiling_z={cz:.4f})")
    return violations


def audit_pipe_and_lamp_joints(objs) -> list[str]:
    """Audit streetlight / lamp arm tubes vs vertical poles and `sc_role='neon'` LED diffusers.

    Detects:
    - Arm/pipe tubes penetrating into or protruding below `sc_role='neon'` LED diffuser lenses.
    - Cantilevered lamp/pipe arms exiting through the back face of vertical poles or stabbing
      through the pole centerline without an outer-wall socket/collar.
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []
    neon_objs = [
        o for o in meshes
        if str(o.get("sc_role") or "").lower() == "neon" or bool(o.get("vf_is_bulb"))
    ]
    neon_set = set(neon_objs)

    pipe_kw = (
        "street", "lamp", "light", "pole", "post", "luminaire", "pipe", "arm",
        "hardware", "fixture", "sconce", "lantern", "pendant",
    )
    pipe_excl = ("monument", "pylon", "marquee", "canopy", "road", "sidewalk")
    pipe_objs = [
        o for o in meshes
        if o not in neon_set
        and (
            bool(o.get("vf_pipe_arm"))
            or bool(o.get("vf_lamp_pole"))
            or (
                any(k in o.name.lower() for k in pipe_kw)
                and not any(ex in o.name.lower() for ex in pipe_excl)
            )
        )
    ]
    if not pipe_objs:
        return []

    # Cache world BMesh + islands for pipe_objs and overlapping neon_objs
    pipe_data = {}
    neon_data = {}
    try:
        for ob in pipe_objs:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            _, isls = _connected_islands_data(bm)
            lo = Vector((min(i["lo"].x for i in isls), min(i["lo"].y for i in isls), min(i["lo"].z for i in isls))) if isls else Vector()
            hi = Vector((max(i["hi"].x for i in isls), max(i["hi"].y for i in isls), max(i["hi"].z for i in isls))) if isls else Vector()
            pipe_data[ob] = (bm, isls, lo, hi)

        for nob in neon_objs:
            corners = [nob.matrix_world @ Vector(c) for c in nob.bound_box]
            nlo = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
            nhi = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
            if any(_aabb_overlap(nlo, nhi, p_lo, p_hi, margin=0.02) for _, _, p_lo, p_hi in pipe_data.values()):
                bm = _world_bmesh(nob, dg=dg, evaluated=True)
                _, isls = _connected_islands_data(bm)
                neon_data[nob] = (bm, isls, nlo, nhi)

        # ---- 1. Pipe / lamp arm vs LED diffuser lens penetration ----
        reported_lens = set()
        for pob, (bm_p, p_isls, p_lo, p_hi) in pipe_data.items():
            for nob, (bm_n, n_isls, n_lo, n_hi) in neon_data.items():
                if not _aabb_overlap(p_lo, p_hi, n_lo, n_hi, margin=0.002):
                    continue
                for n_isl in n_isls:
                    nl, nh, nd = n_isl["lo"], n_isl["hi"], n_isl["dims"]
                    bvh_n = None
                    for p_isl in p_isls:
                        pl, ph, pd = p_isl["lo"], p_isl["hi"], p_isl["dims"]
                        if not _aabb_overlap(pl, ph, nl, nh, margin=0.001):
                            continue
                        is_arm = (
                            bool(pob.get("vf_pipe_arm"))
                            or (
                                max(pd.x, pd.y, pd.z) > 0.50
                                and min(pd.x, pd.y, pd.z) <= 0.25
                                and (pd.x > nd.x + 0.30 or pd.y > nd.y + 0.30)
                                and (
                                    pd.z > nd.z + 0.15
                                    or (max(pd.x, pd.y) / max(min(pd.x, pd.y), 1e-4) > 3.5 and nd.z < 0.08)
                                )
                            )
                        )
                        if bvh_n is None:
                            bvh_n = _bvh_from_island(bm_n, n_isl["faces"])
                            if bvh_n is None:
                                break
                        bvh_p = _bvh_from_island(bm_p, p_isl["faces"])
                        if bvh_p is None or not bvh_p.overlap(bvh_n):
                            continue

                        key = (pob.name, nob.name, n_isl["id"])
                        if is_arm and key not in reported_lens:
                            # Confirm real lens interior/bottom penetration (> 12 mm into lens or protruding below lens),
                            # not a benign <= 5 mm flush channel mount behind a neon tube!
                            ov_x = min(ph.x, nh.x) - max(pl.x, nl.x)
                            ov_y = min(ph.y, nh.y) - max(pl.y, nl.y)
                            ov_z = min(ph.z, nh.z) - max(pl.z, nl.z)
                            deep_pierce = (
                                pl.z < nl.z - 0.0015
                                or (min(ov_x, ov_y) > 0.015 and ov_z > 0.010)
                            )
                            if deep_pierce:
                                reported_lens.add(key)
                                violations.append(
                                    f"{pob.name} -> {nob.name}: lamp/pipe arm penetrates LED diffuser/lens "
                                    f"at ({n_isl['center'].x:.2f}, {n_isl['center'].y:.2f}, {nl.z:.2f}) "
                                    f"(arm_z_min={pl.z:.4f} vs lens_z_min={nl.z:.4f})"
                                )
                                continue

                        # Even for non-arm housings, flag geometry poking BELOW bottom emitting face of flat LED lens
                        if nd.z < 0.08 and max(nd.x, nd.y) > 0.12 and key not in reported_lens:
                            below_zs = [
                                bm_p.verts[vi].co.z
                                for vi in p_isl["verts"]
                                if (nl.x + 0.005 <= bm_p.verts[vi].co.x <= nh.x - 0.005)
                                and (nl.y + 0.005 <= bm_p.verts[vi].co.y <= nh.y - 0.005)
                                and bm_p.verts[vi].co.z < nl.z - 0.0015
                            ]
                            if below_zs:
                                reported_lens.add(key)
                                violations.append(
                                    f"{pob.name} -> {nob.name}: fixture/arm protrudes below LED diffuser "
                                    f"emitting face ({min(below_zs):.4f} < {nl.z:.4f})"
                                )

        # ---- 2. Cantilevered arm exit through pole back face / uncollared centerline stab ----
        poles = []
        for pob, (bm_p, p_isls, _, _) in pipe_data.items():
            for isl in p_isls:
                d = isl["dims"]
                if d.z >= 2.50 and 0.05 <= d.x <= 0.55 and 0.05 <= d.y <= 0.55:
                    if d.z / max(d.x, d.y) >= 6.0 and 0.65 <= (d.x / max(d.y, 1e-6)) <= 1.55:
                        # Estimate shaft axis and radius profile r(z)
                        upper_vs = [bm_p.verts[vi].co for vi in isl["verts"] if bm_p.verts[vi].co.z > isl["lo"].z + 0.35 * d.z]
                        if not upper_vs:
                            continue
                        px = sum(v.x for v in upper_vs) / len(upper_vs)
                        py = sum(v.y for v in upper_vs) / len(upper_vs)
                        z_lo, z_hi = isl["lo"].z, isl["hi"].z
                        bot_r = max((math.hypot(bm_p.verts[vi].co.x - px, bm_p.verts[vi].co.y - py)
                                     for vi in isl["verts"] if bm_p.verts[vi].co.z <= z_lo + 0.20 * d.z), default=0.5 * max(d.x, d.y))
                        top_r = max((math.hypot(bm_p.verts[vi].co.x - px, bm_p.verts[vi].co.y - py)
                                     for vi in isl["verts"] if bm_p.verts[vi].co.z >= z_hi - 0.20 * d.z), default=0.5 * min(d.x, d.y))
                        poles.append((pob, bm_p, isl, px, py, z_lo, z_hi, bot_r, top_r))

        for pob, bm_p, p_isl, px, py, z_lo, z_hi, bot_r, top_r in poles:
            p_xy = Vector((px, py, 0.0))
            for aob, (bm_a, a_isls, _, _) in pipe_data.items():
                for a_isl in a_isls:
                    if aob == pob and a_isl["id"] == p_isl["id"]:
                        continue
                    if not _aabb_overlap(p_isl["lo"], p_isl["hi"], a_isl["lo"], a_isl["hi"], margin=0.06):
                        continue
                    if a_isl["hi"].z < z_lo + 1.50:
                        continue
                    # Compute horizontal reach away from pole center
                    a_pts = [bm_a.verts[vi].co for vi in a_isl["verts"]]
                    if not a_pts:
                        continue
                    far_pt = max(a_pts, key=lambda v: math.hypot(v.x - px, v.y - py))
                    reach_vec = Vector((far_pt.x - px, far_pt.y - py, 0.0))
                    reach = reach_vec.length
                    if reach < 0.65:
                        continue
                    u_arm = reach_vec.normalized()

                    # Inspect arm vertices in the pole mounting zone
                    near_pts = [
                        v for v in a_pts
                        if (Vector((v.x - px, v.y - py, 0.0)).dot(u_arm) < 0.35)
                        and abs((v.x - px) * (-u_arm.y) + (v.y - py) * u_arm.x) <= max(bot_r, top_r) + 0.15
                    ]
                    if not near_pts:
                        continue
                    min_pt = min(near_pts, key=lambda v: (v.x - px) * u_arm.x + (v.y - py) * u_arm.y)
                    min_proj = (min_pt.x - px) * u_arm.x + (min_pt.y - py) * u_arm.y
                    t_z = max(0.0, min(1.0, (min_pt.z - z_lo) / max(z_hi - z_lo, 1e-6)))
                    r_local = bot_r + t_z * (top_r - bot_r)

                    if min_proj < -r_local - 0.002:
                        violations.append(
                            f"{aob.name}: lamp/pipe arm exits through back face of pole '{pob.name}' "
                            f"(min_proj={min_proj:.4f}m < -r_pole={-r_local:.4f}m at z={min_pt.z:.2f}m)"
                        )
                    elif min_proj < 0.005:
                        # Check if a cast mounting collar wraps the pole at this junction height
                        has_collar = bool(aob.get("vf_has_collar"))
                        if not has_collar:
                            for cob, (_, c_isls, _, _) in pipe_data.items():
                                for c_isl in c_isls:
                                    if (cob == pob and c_isl["id"] == p_isl["id"]) or (cob == aob and c_isl["id"] == a_isl["id"]):
                                        continue
                                    cd = c_isl["dims"]
                                    if (
                                        c_isl["lo"].z - 0.08 <= min_pt.z <= c_isl["hi"].z + 0.08
                                        and math.hypot(c_isl["center"].x - px, c_isl["center"].y - py) < r_local + 0.08
                                        and 0.03 <= cd.z <= 0.45
                                        and 2.0 * r_local < max(cd.x, cd.y) < 0.45
                                    ):
                                        has_collar = True
                                        break
                                if has_collar:
                                    break
                        if not has_collar:
                            violations.append(
                                f"{aob.name}: lamp/pipe arm penetrates to/past pole centerline of '{pob.name}' "
                                f"without outer-wall socket collar (min_proj={min_proj:.4f}m, r_pole={r_local:.4f}m at z={min_pt.z:.2f}m)"
                            )
    finally:
        for bm, _, _, _ in pipe_data.values():
            bm.free()
        for bm, _, _, _ in neon_data.values():
            bm.free()

    return violations


def audit_trim_and_opening_clearances(objs, wall_objs=None) -> list[str]:
    """Audit horizontal trim / belt courses / plinths / canopy tie-rods against wall vents,
    louvers, and door/window openings (inter-object AND intra-mesh fallback for `*Facade_Trim*`).

    Catches:
    - Horizontal belt courses or trim slicing across wall louver vents (screenshot #2).
    - Canopy tie-rods/brackets slicing through horizontal belt courses or openings (screenshots #1/#4).
    - Horizontal trim / plinths slicing across clear door/window openings.
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    trim_obs: list[bpy.types.Object] = []
    vent_obs: list[bpy.types.Object] = []
    door_open_obs: list[bpy.types.Object] = []

    for ob in meshes:
        role = _arch_role(ob)
        low = ob.name.lower()
        if role == "wall_vent" or any(k in low for k in ("vent", "louver", "louvre", "grille")):
            if not any(ex in low for ex in ("hvac", "wheel", "brake", "trench", "grate")):
                vent_obs.append(ob)
                continue
        if role in ("trim_belt", "plinth", "canopy") or any(
            k in low for k in ("trim", "belt", "cornice", "molding", "plinth", "canopy", "awning")
        ):
            if not any(ex in low for ex in ("interior", "sign", "neon", "bulb")):
                trim_obs.append(ob)
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        if d_role == "leaf" or bool(ob.get("vf_door_leaf")):
            door_open_obs.append(ob)

    bm_cache: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict], BVHTree | None, Vector, Vector]] = {}

    def _get_cached(ob: bpy.types.Object):
        hit = bm_cache.get(ob)
        if hit is not None:
            return hit
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        _, isls = _connected_islands_data(bm)
        bvh = BVHTree.FromBMesh(bm) if len(bm.faces) > 0 else None
        if bm.verts:
            lo = Vector((min(v.co.x for v in bm.verts), min(v.co.y for v in bm.verts), min(v.co.z for v in bm.verts)))
            hi = Vector((max(v.co.x for v in bm.verts), max(v.co.y for v in bm.verts), max(v.co.z for v in bm.verts)))
        else:
            lo, hi = Vector(), Vector()
        bm_cache[ob] = (bm, isls, bvh, lo, hi)
        return bm_cache[ob]

    try:
        # ---- 1. Tagged / separate inter-object Trim vs Wall Vents ----
        for tob in trim_obs:
            _, _, t_bvh, t_lo, t_hi = _get_cached(tob)
            if t_bvh is None:
                continue
            for vob in vent_obs:
                if vob == tob:
                    continue
                _, _, v_bvh, v_lo, v_hi = _get_cached(vob)
                if v_bvh is None or not _aabb_overlap(t_lo, t_hi, v_lo, v_hi, margin=0.0):
                    continue
                if t_bvh.overlap(v_bvh):
                    violations.append(
                        f"{tob.name}: wall trim / belt course intersects wall vent/louver '{vob.name}' "
                        f"at ({0.5 * (v_lo.x + v_hi.x):.2f}, {0.5 * (v_lo.y + v_hi.y):.2f}, {0.5 * (v_lo.z + v_hi.z):.2f})"
                    )

        # ---- 2. Trim (`trim_belt` / `plinth`) slicing across clear door leaf openings ----
        for tob in trim_obs:
            role_t = _arch_role(tob)
            if role_t == "canopy" or "canopy" in tob.name.lower() or "marquee" in tob.name.lower():
                continue
            bm_t, t_isls, _, t_lo, t_hi = _get_cached(tob)
            if not t_isls:
                continue
            for dob in door_open_obs:
                _, _, _, d_lo, d_hi = _get_cached(dob)
                # Shrink door leaf clear zone inward by 35mm on all sides so flush thresholds/casings never false-hit
                d_in_lo = d_lo + Vector((0.035, 0.035, 0.035))
                d_in_hi = d_hi - Vector((0.035, 0.035, 0.035))
                # Expand slightly along thin door thickness axis so a belt crossing the door face is caught
                dims_d = d_hi - d_lo
                if dims_d.x < dims_d.y:
                    d_in_lo.x, d_in_hi.x = d_lo.x - 0.02, d_hi.x + 0.02
                else:
                    d_in_lo.y, d_in_hi.y = d_lo.y - 0.02, d_hi.y + 0.02
                if not _aabb_overlap(t_lo, t_hi, d_in_lo, d_in_hi, margin=0.0):
                    continue
                # Build tiny clear-zone test box BVH
                box_verts = [
                    Vector((x, y, z))
                    for x in (d_in_lo.x, d_in_hi.x)
                    for y in (d_in_lo.y, d_in_hi.y)
                    for z in (d_in_lo.z, d_in_hi.z)
                ]
                box_tris = [
                    (0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5),
                    (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
                    (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3),
                ]
                box_bvh = BVHTree.FromPolygons(box_verts, box_tris, epsilon=0.0)
                for isl in t_isls:
                    if not _aabb_overlap(isl["lo"], isl["hi"], d_in_lo, d_in_hi, margin=0.0):
                        continue
                    # Skip door sill/stoop mats sitting flat near floor
                    if isl["dims"].z < 0.04 and isl["hi"].z < d_lo.z + 0.06:
                        continue
                    ibvh = _bvh_from_island(bm_t, isl["faces"])
                    if ibvh is not None and ibvh.overlap(box_bvh):
                        violations.append(
                            f"{tob.name}: trim/belt element slices across door opening '{dob.name}' "
                            f"at z=[{isl['lo'].z:.2f},{isl['hi'].z:.2f}]m"
                        )
                        break

        # ---- 3. Intra-mesh Fallback for merged `*Facade_Trim*` meshes (belt course vs vents / canopy tie-rods) ----
        for tob in trim_obs:
            bm_t, t_isls, _, t_lo, t_hi = _get_cached(tob)
            if len(t_isls) < 4:
                continue
            z_span = t_hi.z - t_lo.z
            if z_span < 2.0:
                continue

            # (3a) Horizontal belt-course islands: wide horizontal bands (`>= 3.0m`, thin in Z `0.03..0.32m`, elevated)
            belt_isls = [
                isl for isl in t_isls
                if 0.03 <= isl["dims"].z <= 0.32
                and max(isl["dims"].x, isl["dims"].y) >= 3.0
                and (t_lo.z + 1.0) <= isl["lo"].z <= (t_hi.z - 0.50)
            ]
            if not belt_isls:
                continue

            # (3b) Detect louver vent assemblies: clusters of >= 3 stacked parallel horizontal slats OR vent frames around them
            slat_cands = [
                isl for isl in t_isls
                if 0.015 <= isl["dims"].z <= 0.12
                and 0.35 <= max(isl["dims"].x, isl["dims"].y) <= 2.40
                and min(isl["dims"].x, isl["dims"].y) <= 0.25
                and isl["lo"].z >= t_lo.z + 1.0
            ]
            # Group slats sharing similar XY center (within 0.15m) and similar width
            vent_clusters: list[tuple[Vector, Vector, list[dict]]] = []
            used_slats: set[int] = set()
            for s in slat_cands:
                if s["id"] in used_slats:
                    continue
                grp = [
                    o for o in slat_cands
                    if o["id"] not in used_slats
                    and math.hypot(o["center"].x - s["center"].x, o["center"].y - s["center"].y) < 0.18
                    and abs(max(o["dims"].x, o["dims"].y) - max(s["dims"].x, s["dims"].y)) < 0.15
                    and abs(o["center"].z - s["center"].z) < 1.20
                ]
                if len(grp) >= 3:
                    for g in grp:
                        used_slats.add(g["id"])
                    vlo = Vector((min(g["lo"].x for g in grp), min(g["lo"].y for g in grp), min(g["lo"].z for g in grp)))
                    vhi = Vector((max(g["hi"].x for g in grp), max(g["hi"].y for g in grp), max(g["hi"].z for g in grp)))
                    # Include surrounding vent frame bars within 0.12m of the louver slats
                    frame_isls = [
                        isl for isl in t_isls
                        if isl not in belt_isls
                        and max(isl["dims"].x, isl["dims"].y) <= max(vhi.x - vlo.x, vhi.y - vlo.y) + 0.35
                        and isl["dims"].z <= (vhi.z - vlo.z) + 0.35
                        and _aabb_overlap(isl["lo"], isl["hi"], vlo, vhi, margin=0.12)
                    ]
                    all_v = grp + [fi for fi in frame_isls if fi not in grp]
                    vlo_f = Vector((min(g["lo"].x for g in all_v), min(g["lo"].y for g in all_v), min(g["lo"].z for g in all_v)))
                    vhi_f = Vector((max(g["hi"].x for g in all_v), max(g["hi"].y for g in all_v), max(g["hi"].z for g in all_v)))
                    vent_clusters.append((vlo_f, vhi_f, all_v))

            # (3c) Detect diagonal canopy tie-rods (thin sloped rods `<= 0.08m` wide, `0.20..1.10m` tall)
            rod_isls = [
                isl for isl in t_isls
                if isl not in belt_isls
                and 0.008 <= min(isl["dims"].x, isl["dims"].y) <= 0.08
                and 0.25 <= max(isl["dims"].x, isl["dims"].y) <= 1.20
                and 0.18 <= isl["dims"].z <= 1.10
                and isl["lo"].z >= t_lo.z + 1.5
            ]

            for belt in belt_isls:
                b_bvh = None
                for vlo, vhi, v_parts in vent_clusters:
                    if not _aabb_overlap(belt["lo"], belt["hi"], vlo, vhi, margin=0.0):
                        continue
                    if b_bvh is None:
                        b_bvh = _bvh_from_island(bm_t, belt["faces"])
                    if b_bvh is None:
                        break
                    hit_vent = False
                    for vp in v_parts:
                        if not _aabb_overlap(belt["lo"], belt["hi"], vp["lo"], vp["hi"], margin=0.0):
                            continue
                        vbvh = _bvh_from_island(bm_t, vp["faces"])
                        if vbvh is not None and b_bvh.overlap(vbvh):
                            hit_vent = True
                            break
                    if hit_vent:
                        vc = (vlo + vhi) * 0.5
                        violations.append(
                            f"{tob.name}: horizontal belt course (z=[{belt['lo'].z:.2f},{belt['hi'].z:.2f}]m) "
                            f"slices through wall louver vent at ({vc.x:.2f}, {vc.y:.2f}, {vc.z:.2f}) — "
                            f"segment belt course around vents via WallShellBuilder.add_horizontal_trim"
                        )

                for rod in rod_isls:
                    if not _aabb_overlap(belt["lo"], belt["hi"], rod["lo"], rod["hi"], margin=0.0):
                        continue
                    if b_bvh is None:
                        b_bvh = _bvh_from_island(bm_t, belt["faces"])
                    if b_bvh is None:
                        break
                    rbvh = _bvh_from_island(bm_t, rod["faces"])
                    if rbvh is not None and b_bvh.overlap(rbvh):
                        rc = rod["center"]
                        violations.append(
                            f"{tob.name}: canopy tie-rod/bracket at ({rc.x:.2f}, {rc.y:.2f}, {rc.z:.2f}) "
                            f"slices through horizontal belt course (z=[{belt['lo'].z:.2f},{belt['hi'].z:.2f}]m)"
                        )
    finally:
        for bm, _, _, _, _ in bm_cache.values():
            bm.free()

    return violations


def audit_cad_sharp_creases(objs) -> list[str]:
    """Audit CAD / machined hardware meshes for broken smooth-shaded sharp-crease planar stars (#10).

    Flags a HARD QA ERROR if a CAD mesh (`vf_cad_source`, `cad_hardware`, or machined display part):
    1. Has smooth-shaded planar polygons bordering `>= 45 deg` dihedral crease edges with NO sharp edge
       or split-normal modifier (`EDGE_SPLIT` / `WEIGHTED_NORMAL` / Geometry Nodes `Smooth by Angle`), OR
    2. Has evaluated rendered `corner_normals` bending `> 20 deg` away from geometric face normals on
       coplanar planar regions (the exact mathematical cause of wheel-hub & brake-rotor star shading!).
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []
    seen_proto: set[int] = set()
    cos_1deg = math.cos(math.radians(1.0))
    cos_2deg = math.cos(math.radians(2.0))
    cos_20deg = math.cos(math.radians(20.0))
    cos_35deg = math.cos(math.radians(35.0))
    cos_38deg = math.cos(math.radians(38.0))
    cos_45deg = math.cos(math.radians(45.0))

    for ob in meshes:
        cls = _infer_detail_class(ob)
        is_cad = (
            bool(ob.get("vf_cad_source"))
            or cls == "cad_hardware"
            or _arch_role(ob) == "rooftop_hvac"
            or any(k in ob.name.lower() for k in ("wheel", "rotor", "brake", "caliper", "hvac", "hydrant", "bollard"))
        )
        if not is_cad:
            continue
        me_ptr = ob.data.as_pointer() if ob.data is not None else 0
        if me_ptr and not ob.modifiers and me_ptr in seen_proto:
            continue
        if me_ptr and not ob.modifiers:
            seen_proto.add(me_ptr)

        ev_ob = ob.evaluated_get(dg)
        me = ev_ob.to_mesh()
        try:
            n_polys = len(me.polygons)
            if n_polys < 4:
                continue

            # Check if any polygon is smooth-shaded
            smooth_flags = [False] * n_polys
            me.polygons.foreach_get("use_smooth", smooth_flags)
            if not any(smooth_flags):
                continue

            bm = bmesh.new()
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.normal_update()

            # Build sharp-edge lookup (Blender 5.x `sharp_edge` attribute + `e.smooth`)
            sharp_attr = me.attributes.get("sharp_edge")
            sharp_arr = None
            if sharp_attr is not None and len(sharp_attr.data) == len(bm.edges):
                sharp_arr = [False] * len(bm.edges)
                sharp_attr.data.foreach_get("value", sharp_arr)

            # Identify true multi-triangle B-Rep planar patches matching `cad_bridge.apply_cad_shading_hygiene`:
            # flood-fill connected coplanar faces within 1.0 deg, require >= 3 faces & meaningful area (>= 1e-4 m^2),
            # and exclude smooth curved cylinder/torus meridian strips whose perimeter predominantly borders
            # smooth curved neighbors (2 deg < dihedral < 35 deg) rather than steep >= 38 deg creases!
            coplanar_faces: set[int] = set()
            unsharpened_steep_planar = 0
            n_bm_faces = len(bm.faces)
            face_patch_id = [-1] * n_bm_faces
            for f in bm.faces:
                if face_patch_id[f.index] >= 0:
                    continue
                ref_n = f.normal
                if ref_n.length < 0.5:
                    face_patch_id[f.index] = -2
                    continue
                ref_n = ref_n.copy()
                pid = f.index
                stack = [f]
                patch_faces = []
                face_patch_id[f.index] = pid
                while stack:
                    cur = stack.pop()
                    patch_faces.append(cur)
                    for e in cur.edges:
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == cur else e.link_faces[1]
                        if face_patch_id[nf.index] < 0 and nf.normal.length >= 0.5 and float(nf.normal.dot(ref_n)) >= cos_1deg:
                            face_patch_id[nf.index] = pid
                            stack.append(nf)
                if len(patch_faces) < 3:
                    continue
                total_area = sum(max(0.0, float(pf.calc_area())) for pf in patch_faces)
                if total_area < 1.0e-4:
                    continue
                # Distinguish true flat hubs/rotors/flanges from smooth cylinder/torus meridian strips:
                # on a smooth curved strip, boundary edges predominantly border smooth curved facets (2..35 deg).
                curved_bdy_len = 0.0
                steep_bdy_len = 0.0
                patch_fset = {pf.index for pf in patch_faces}
                for pf in patch_faces:
                    for e in pf.edges:
                        if len(e.link_faces) != 2:
                            continue
                        of = e.link_faces[0] if e.link_faces[1] == pf else e.link_faces[1]
                        if of.index in patch_fset:
                            continue
                        if of.normal.length < 0.5:
                            continue
                        ed = float(pf.normal.dot(of.normal))
                        elen = float(e.calc_length())
                        if ed <= cos_38deg:
                            steep_bdy_len += elen
                        elif cos_35deg <= ed < cos_2deg and of.smooth:
                            curved_bdy_len += elen
                if curved_bdy_len > steep_bdy_len and curved_bdy_len > 1e-5:
                    continue
                for pf in patch_faces:
                    coplanar_faces.add(pf.index)

            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if not (f0.smooth and f1.smooth):
                    continue
                n0, n1 = f0.normal, f1.normal
                if n0.length < 0.5 or n1.length < 0.5:
                    continue
                if float(n0.dot(n1)) <= cos_45deg:
                    is_sharp = (not e.smooth) or (sharp_arr is not None and sharp_arr[e.index])
                    if not is_sharp and (f0.index in coplanar_faces or f1.index in coplanar_faces):
                        unsharpened_steep_planar += 1

            bm.free()

            # Direct check on Blender's actual evaluated `corner_normals` for coplanar smooth planar faces!
            bad_planar_polys = 0
            max_dev_deg = 0.0
            if coplanar_faces and hasattr(me, "corner_normals"):
                cn = me.corner_normals
                for fi in coplanar_faces:
                    if not smooth_flags[fi]:
                        continue
                    poly = me.polygons[fi]
                    pn = poly.normal
                    if pn.length < 0.5:
                        continue
                    poly_bad = False
                    for li in poly.loop_indices:
                        ln = cn[li].vector
                        d = max(-1.0, min(1.0, float(pn.dot(ln))))
                        if d < cos_20deg:
                            dev = math.degrees(math.acos(d))
                            if dev > max_dev_deg:
                                max_dev_deg = dev
                            poly_bad = True
                    if poly_bad:
                        bad_planar_polys += 1

            if unsharpened_steep_planar >= 4 or (bad_planar_polys >= 4 and max_dev_deg >= 22.0):
                reasons = []
                if unsharpened_steep_planar >= 4:
                    reasons.append(f"{unsharpened_steep_planar} unsharpened >=45 deg smooth edges on planar faces")
                if bad_planar_polys >= 4 and max_dev_deg >= 22.0:
                    reasons.append(
                        f"{bad_planar_polys} planar smooth faces with star-shading normal bleed "
                        f"(max corner-normal deviation={max_dev_deg:.1f} deg > 20 deg)"
                    )
                violations.append(
                    f"{ob.name}: CAD planar sharp-crease shading artifact ({'; '.join(reasons)}) — "
                    f"set flat shading on planar faces or apply crisp split normals (`EDGE_SPLIT` / `set_sharp_from_angle` + `WEIGHTED_NORMAL`)"
                )
        finally:
            ev_ob.to_mesh_clear()

    return violations


def audit_wall_continuity(wall_objs, parapet_tol: float = 0.02, interior_objs=None, all_objs=None) -> list[str]:
    """Audit architectural wall shells, trim bases, pilasters, parapets & interior slabs:
    1. Excessive disconnected wall box islands (`> 12` islands on a monolithic `arch_shell`).
    2. Unclosed parapet step-down cavities, overhanging coping ends (`> 40 mm` past masonry support),
       and unclosed vertical parapet height steps (`> 50 mm`).
    3. Rectangular floor/ceiling slab corners poking outside curved/exterior building shells.
    4. Floating plinth bases (`min_z > expected_ground_z + 3 mm`).
    5. Cantilevered / floating pilasters (`min_z > expected_ground_z + 50 mm` overhanging plinth/wall
       support below by `> 10 mm`).
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    all_in = [o for o in (wall_objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    scene_pool = [o for o in (all_objs if all_objs is not None else all_in) if o is not None and o.type == "MESH" and o.data is not None]
    if not all_in and not scene_pool:
        return []

    violations: list[str] = []

    ext_objs = []
    int_objs = list(interior_objs or [])
    int_set = set(int_objs)
    for ob in all_in:
        low = ob.name.lower()
        if "interior" in low or any(k in low for k in ("_floor", "_ceil", "floor_slab", "ceiling_slab")):
            if ob not in int_set:
                int_objs.append(ob)
                int_set.add(ob)
        else:
            ext_objs.append(ob)

    ext_bms = {}
    int_bms = {}
    main_shell_obs: set[bpy.types.Object] = set()
    try:
        # ---- Gather exterior wall shells & check island count ----
        shell_verts: list[Vector] = []
        shell_tris: list[tuple[int, int, int]] = []
        shell_tri_island: list[tuple[str, int]] = []
        ext_vert_verts: list[Vector] = []
        ext_vert_tris: list[tuple[int, int, int]] = []
        z_bldg_min = math.inf
        z_bldg_max = -math.inf

        for ob in ext_objs:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            _, isls = _connected_islands_data(bm)
            ext_bms[ob] = (bm, isls)
            if not isls:
                continue

            low = ob.name.lower()
            ob_role = _arch_role(ob)
            is_door_or_trim = (
                str(ob.get("vf_door_role") or "") != ""
                or bool(ob.get("vf_door_frame"))
                or bool(ob.get("vf_door_leaf"))
                or str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "") != ""
                or ob_role in ("plinth", "pilaster", "parapet_coping", "parapet_step", "trim_belt", "wall_vent", "canopy")
                or any(k in low for k in ("glaz", "breeze", "canopy", "marquee", "hvac", "baydoor", "bay_door", "lighting", "door_frame", "door_leaf", "plinth", "pilaster", "parapet", "coping"))
            )
            is_main_shell = (
                ob_role == "wall_shell"
                or str(ob.get("vf_detail_class") or "").lower() == "arch_shell"
                or any(k in low for k in ("shell", "exterior_wall", "building_shell", "walls"))
            ) and not is_door_or_trim

            if is_main_shell and len(isls) > 12:
                violations.append(
                    f"{ob.name}: excessive disconnected wall box islands ({len(isls)} islands > 12 max "
                    f"for monolithic arch_shell — build welded walls via vflib.arch.WallShellBuilder)"
                )

            for isl in isls:
                z_bldg_min = min(z_bldg_min, isl["lo"].z)
                z_bldg_max = max(z_bldg_max, isl["hi"].z)

            # Add exterior shell faces to parapet BVH (main shell objects) & vertical wall BVH (shells + glazing)
            if is_main_shell:
                main_shell_obs.add(ob)
                base = len(shell_verts)
                shell_verts.extend(v.co.copy() for v in bm.verts)
                for isl in isls:
                    for fi in isl["faces"]:
                        f = bm.faces[fi]
                        if len(f.verts) >= 3:
                            v0 = base + f.verts[0].index
                            for k in range(1, len(f.verts) - 1):
                                shell_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                                shell_tri_island.append((ob.name, isl["id"]))

            # Vertical exterior faces (walls + glazing) for interior slab poke-through detection
            if is_main_shell or any(k in low for k in ("glaz", "curtain", "storefront")):
                base_v = len(ext_vert_verts)
                ext_vert_verts.extend(v.co.copy() for v in bm.verts)
                for f in bm.faces:
                    if len(f.verts) >= 3 and abs(f.normal.z) < 0.30:
                        v0 = base_v + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            ext_vert_tris.append((v0, base_v + f.verts[k].index, base_v + f.verts[k + 1].index))

        bldg_h = (z_bldg_max - z_bldg_min) if z_bldg_max > z_bldg_min else 0.0
        shell_bvh = BVHTree.FromPolygons(shell_verts, shell_tris, epsilon=0.0) if shell_tris else None

        # ---- 2. Unclosed parapet step-down cavities ----
        if shell_bvh is not None and bldg_h >= 2.50:
            parapet_z_floor = z_bldg_min + 0.60 * bldg_h
            for ob, (bm, isls) in ext_bms.items():
                low = ob.name.lower()
                if any(k in low for k in ("glaz", "breeze", "canopy", "marquee", "hvac", "baydoor", "lighting")):
                    continue
                for isl in isls:
                    d = isl["dims"]
                    # Candidate parapet coping / upper cap band near roof line
                    if isl["lo"].z < parapet_z_floor:
                        continue
                    if not (0.02 <= d.z <= 0.25 and max(d.x, d.y) >= 1.50 and 0.12 <= min(d.x, d.y) <= 0.85):
                        continue
                    long_x = d.x >= d.y
                    perp = Vector((0.0, 1.0, 0.0)) if long_x else Vector((1.0, 0.0, 0.0))
                    c = isl["center"]
                    open_gaps = []
                    for s_idx in range(5):
                        frac = 0.15 + 0.70 * (s_idx / 4.0)
                        if long_x:
                            px = isl["lo"].x + frac * d.x
                            py = c.y
                        else:
                            px = c.x
                            py = isl["lo"].y + frac * d.y
                        start = Vector((px, py, isl["lo"].z - 0.002))
                        # Raycast straight down ignoring self-island
                        cur = start.copy()
                        rem = 1.25
                        down_hit_dist = None
                        for _ in range(6):
                            loc, hit_n, ti, dist = shell_bvh.ray_cast(cur, Vector((0.0, 0.0, -1.0)), rem)
                            if loc is None or ti is None:
                                break
                            if shell_tri_island[ti] == (ob.name, isl["id"]):
                                step = dist + 1e-4
                                rem -= step
                                if rem <= 1e-4:
                                    break
                                cur = loc + Vector((0.0, 0.0, -1e-4))
                                continue
                            if hit_n is not None and hit_n.z > 0.85:
                                down_hit_dist = (start - loc).length
                            break
                        if down_hit_dist is not None and parapet_tol < down_hit_dist < 1.20:
                            # Confirm mid-gap is an open horizontal cavity (air passes straight across wall thickness!)
                            z_mid = isl["lo"].z - 0.5 * down_hit_dist
                            p_air = Vector((px, py, z_mid))
                            air_blocked = False
                            for sign in (1.0, -1.0):
                                loc_h, _, ti_h, _ = shell_bvh.ray_cast(p_air - perp * sign * 0.45, perp * sign, 0.90)
                                if loc_h is not None and ti_h is not None and shell_tri_island[ti_h] != (ob.name, isl["id"]):
                                    air_blocked = True
                                    break
                            if not air_blocked:
                                open_gaps.append(down_hit_dist)
                    if len(open_gaps) >= 2:
                        violations.append(
                            f"{ob.name}: unclosed parapet step-down cavity ({max(open_gaps):.3f} m open vertical gap "
                            f"below coping at z={isl['lo'].z:.2f} m, X=[{isl['lo'].x:.2f},{isl['hi'].x:.2f}], "
                            f"Y=[{isl['lo'].y:.2f},{isl['hi'].y:.2f}])"
                        )

        # ---- 3. Rectangular interior floor/ceiling slab corner poke-throughs ----
        ext_vert_bvh = BVHTree.FromPolygons(ext_vert_verts, ext_vert_tris, epsilon=0.0) if ext_vert_tris else None
        if ext_vert_bvh is not None:
            for iob in int_objs:
                low = iob.name.lower()
                if any(k in low for k in ("sidewalk", "road", "apron", "curb", "patio", "canopy", "marquee", "eyebrow", "balcony")):
                    continue
                bm_i = _world_bmesh(iob, dg=dg, evaluated=True)
                _, i_isls = _connected_islands_data(bm_i)
                int_bms[iob] = (bm_i, i_isls)
                for isl in i_isls:
                    d = isl["dims"]
                    if not (0.01 <= d.z <= 0.45 and d.x >= 2.50 and d.y >= 2.50):
                        continue
                    cx, cy = isl["center"].x, isl["center"].y
                    z_mid = isl["center"].z
                    # Sample farthest outer vertex in 16 angular sectors around slab centroid
                    sector_best: dict[int, tuple[float, Vector]] = {}
                    for vi in isl["verts"]:
                        p = bm_i.verts[vi].co
                        rx, ry = p.x - cx, p.y - cy
                        r2 = rx * rx + ry * ry
                        if r2 < 0.25:
                            continue
                        sec = int(((math.atan2(ry, rx) + math.pi) / (2.0 * math.pi)) * 16.0) % 16
                        prev = sector_best.get(sec)
                        if prev is None or r2 > prev[0]:
                            sector_best[sec] = (r2, p.copy())

                    worst_poke = None
                    for _, vp in sector_best.values():
                        vec = Vector((vp.x - cx, vp.y - cy, 0.0))
                        dist_c = vec.length
                        if dist_c < 0.50:
                            continue
                        dir_out = vec.normalized()
                        dir_in = -dir_out
                        for z_test in (z_mid, isl["lo"].z + 0.01, isl["hi"].z - 0.01):
                            pt = Vector((vp.x, vp.y, z_test))
                            # Confirm `pt` is truly outside (no exterior wall further outward)
                            out_loc, _, _, _ = ext_vert_bvh.ray_cast(pt + dir_out * 0.02, dir_out, 50.0)
                            if out_loc is not None:
                                continue
                            loc, hit_n, _, d_hit = ext_vert_bvh.ray_cast(pt, dir_in, dist_c * 0.85)
                            if loc is not None and d_hit > 0.05 and hit_n is not None and hit_n.dot(dir_out) > 0.25:
                                if worst_poke is None or d_hit > worst_poke[0]:
                                    worst_poke = (d_hit, pt)
                                break
                    if worst_poke is not None:
                        d_poke, pt_poke = worst_poke
                        violations.append(
                            f"{iob.name}: rectangular floor/ceiling slab corner pokes {d_poke:.3f} m outside "
                            f"exterior shell at ({pt_poke.x:.2f}, {pt_poke.y:.2f}, {pt_poke.z:.2f}) — "
                            f"clip interior slabs with Footprint2D.extrude_slab()"
                        )

        # ---- 4. Floating Plinth, Cantilevered Pilaster & Stepped Parapet Overhang Audits (#3, #7, #8) ----
        bvh_ground, ground_top_z = _build_site_ground_bvh(scene_pool, dg=dg)
        fallback_ground_z = float(ground_top_z) if ground_top_z is not None else (
            float(z_bldg_min) if z_bldg_min < math.inf else 0.0
        )

        # Compute building XY centroid from main exterior shells
        if shell_verts:
            bldg_cx = 0.5 * (min(v.x for v in shell_verts) + max(v.x for v in shell_verts))
            bldg_cy = 0.5 * (min(v.y for v in shell_verts) + max(v.y for v in shell_verts))
        else:
            bldg_cx, bldg_cy = 0.0, 0.0

        # Gather facade trim / plinth / pilaster / parapet objects from scene_pool
        extra_bms: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict]]] = {}
        try:
            def _get_arch_bm(ob: bpy.types.Object):
                if ob in ext_bms:
                    return ext_bms[ob]
                if ob in extra_bms:
                    return extra_bms[ob]
                bm = _world_bmesh(ob, dg=dg, evaluated=True)
                _, isls = _connected_islands_data(bm)
                extra_bms[ob] = (bm, isls)
                return extra_bms[ob]

            plinth_obs: list[bpy.types.Object] = []
            pilaster_obs: list[bpy.types.Object] = []
            coping_obs: list[bpy.types.Object] = []
            facade_trim_obs: list[bpy.types.Object] = []

            for ob in scene_pool:
                role = _arch_role(ob)
                low = ob.name.lower()
                if role == "plinth" or "plinth" in low:
                    plinth_obs.append(ob)
                if role == "pilaster" or "pilaster" in low:
                    pilaster_obs.append(ob)
                if role in ("parapet_coping", "parapet_step") or any(k in low for k in ("parapet", "coping")):
                    coping_obs.append(ob)
                if any(k in low for k in ("facade_trim", "wall_trim", "exterior_trim")) or role == "trim_belt":
                    facade_trim_obs.append(ob)

            # Build combined support surface point/island list (wall shells + plinths + grounded pilaster pedestals)
            support_verts: list[Vector] = list(shell_verts)
            support_tris: list[tuple[int, int, int]] = list(shell_tris)
            for pob in plinth_obs:
                bm_p, _ = _get_arch_bm(pob)
                base = len(support_verts)
                support_verts.extend(v.co.copy() for v in bm_p.verts)
                for f in bm_p.faces:
                    if len(f.verts) >= 3:
                        v0 = base + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            support_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))

            # Include grounded islands of `pilaster_obs` (`lo.z <= exp_gz + 0.05`, e.g. `wrapped_pedestal`
            # concrete bases) in `support_bvh` so pilaster shafts seated on their own grounded pedestals pass cleanly,
            # while truly floating cantilevered pilasters (`lo.z > exp_gz + 0.05`) STILL fail!
            for pil_ob in pilaster_obs:
                bm_pil, pil_isls = _get_arch_bm(pil_ob)
                for isl in pil_isls:
                    if pil_ob.get("vf_ground_z") is not None:
                        exp_gz_p = float(pil_ob.get("vf_ground_z"))
                    else:
                        exp_gz_p = _sample_ground_z_under(
                            bvh_ground, isl["center"].x, isl["center"].y, isl["hi"].z + 0.20, fallback_ground_z
                        )
                    if isl["lo"].z <= exp_gz_p + 0.05:
                        v_map_p: dict[int, int] = {}
                        for fi in isl["faces"]:
                            f = bm_pil.faces[fi]
                            if len(f.verts) < 3:
                                continue
                            f_ids = []
                            for v in f.verts:
                                if v.index not in v_map_p:
                                    v_map_p[v.index] = len(support_verts)
                                    support_verts.append(v.co.copy())
                                f_ids.append(v_map_p[v.index])
                            for k in range(1, len(f_ids) - 1):
                                support_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))

            def _is_tubular_vertical_island(bm_chk: bmesh.types.BMesh, isl_chk: dict) -> bool:
                """Return True when a tall vertical island has curved/cylindrical side normals
                (downspouts, conduits, pipes) rather than flat rectangular pilaster faces."""
                side_faces = []
                tot_a = 0.0
                for fi in isl_chk["faces"]:
                    f = bm_chk.faces[fi]
                    n = f.normal
                    if abs(n.z) < 0.35 and n.length > 0.5:
                        a = max(0.0, float(f.calc_area()))
                        if a > 1e-8:
                            h_len = math.hypot(n.x, n.y)
                            if h_len > 1e-6:
                                side_faces.append((n.x / h_len, n.y / h_len, a))
                                tot_a += a
                if len(side_faces) < 6 or tot_a <= 1e-7:
                    return False
                dom_x, dom_y, _ = max(side_faces, key=lambda t: t[2])
                cos_12 = math.cos(math.radians(12.0))
                ortho_a = 0.0
                for nx, ny, a in side_faces:
                    d_par = abs(nx * dom_x + ny * dom_y)
                    d_perp = abs(-nx * dom_y + ny * dom_x)
                    if d_par >= cos_12 or d_perp >= cos_12:
                        ortho_a += a
                return (ortho_a / tot_a) < 0.65

            has_tagged_pilasters = any(_arch_role(o) == "pilaster" for o in pilaster_obs)

            # Also include base plinth islands inside merged `*Facade_Trim*` as support for pilasters
            trim_plinth_isls: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
            trim_pilaster_isls: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
            trim_coping_isls: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
            for tob in facade_trim_obs:
                bm_t, t_isls = _get_arch_bm(tob)
                for isl in t_isls:
                    d = isl["dims"]
                    # Base plinth band near ground datum
                    if (
                        0.15 <= d.z <= 0.75
                        and max(d.x, d.y) >= 0.65
                        and isl["lo"].z <= fallback_ground_z + 0.15
                    ):
                        trim_plinth_isls.append((tob, bm_t, isl))
                        v_map = {}
                        for fi in isl["faces"]:
                            f = bm_t.faces[fi]
                            if len(f.verts) < 3:
                                continue
                            f_ids = []
                            for v in f.verts:
                                if v.index not in v_map:
                                    v_map[v.index] = len(support_verts)
                                    support_verts.append(v.co.copy())
                                f_ids.append(v_map[v.index])
                            for k in range(1, len(f_ids) - 1):
                                support_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                    # Tall narrow rectangular vertical wall pilaster rib starting above plinth/ground
                    # (skip when tagged `pilaster_obs` already exist, ignore cylindrical downspouts/conduits,
                    # and ignore upper-wall vertical trim ribs starting > 0.85 m above ground!)
                    elif (
                        not has_tagged_pilasters
                        and d.z >= 1.80
                        and 0.05 <= min(d.x, d.y) <= 0.40
                        and 0.06 <= max(d.x, d.y) <= 0.60
                        and (d.z / max(d.x, d.y, 1e-4)) >= 4.0
                        and (fallback_ground_z + 0.05) < isl["lo"].z <= (fallback_ground_z + 0.85)
                        and not _is_tubular_vertical_island(bm_t, isl)
                    ):
                        # Must be near an exterior wall face (not a freestanding sign post far away)
                        if shell_bvh is not None:
                            _, _, _, d_sh = shell_bvh.find_nearest(isl["center"])
                            if d_sh is not None and d_sh <= 0.35:
                                trim_pilaster_isls.append((tob, bm_t, isl))
                    # Roofline parapet coping band
                    elif (
                        bldg_h >= 2.50
                        and isl["lo"].z >= (z_bldg_min + 0.55 * bldg_h)
                        and 0.02 <= d.z <= 0.25
                        and max(d.x, d.y) >= 1.00
                        and 0.12 <= min(d.x, d.y) <= 0.90
                    ):
                        trim_coping_isls.append((tob, bm_t, isl))

            support_bvh = BVHTree.FromPolygons(support_verts, support_tris, epsilon=0.0) if support_tris else None

            # (4a) Floating Plinth Checks (tagged `vf_arch_role=="plinth"` / `*Plinth*` AND fallback trim plinth islands)
            for pob in plinth_obs:
                bm_p, p_isls = _get_arch_bm(pob)
                if not p_isls:
                    continue
                for isl in p_isls:
                    if pob.get("vf_ground_z") is not None:
                        exp_gz = float(pob.get("vf_ground_z"))
                    else:
                        exp_gz = _sample_ground_z_under(
                            bvh_ground, isl["center"].x, isl["center"].y, isl["hi"].z + 0.20, fallback_ground_z
                        )
                    if isl["lo"].z > exp_gz + 0.003:
                        violations.append(
                            f"{pob.name}: floating plinth base at ({isl['center'].x:.2f}, {isl['center'].y:.2f}) "
                            f"(min_z={isl['lo'].z:.4f}m > expected_ground_z={exp_gz:.4f}m + 3mm; "
                            f"gap={(isl['lo'].z - exp_gz) * 1000.0:.1f}mm)"
                        )
                        break

            for tob, _, isl in trim_plinth_isls:
                if tob in plinth_obs:
                    continue
                if tob.get("vf_ground_z") is not None:
                    exp_gz = float(tob.get("vf_ground_z"))
                else:
                    # Sample several points along the plinth outer base perimeter against site_ground BVH
                    d = isl["dims"]
                    long_x = d.x >= d.y
                    sample_gzs = []
                    for f_s in (0.15, 0.50, 0.85):
                        sx = (isl["lo"].x + f_s * d.x) if long_x else isl["center"].x
                        sy = isl["center"].y if long_x else (isl["lo"].y + f_s * d.y)
                        gz_s = _sample_ground_z_under(bvh_ground, sx, sy, isl["hi"].z + 0.20, fallback_ground_z)
                        sample_gzs.append(gz_s)
                    exp_gz = min(sample_gzs) if sample_gzs else fallback_ground_z
                if isl["lo"].z > exp_gz + 0.003:
                    violations.append(
                        f"{tob.name}: floating plinth island at ({isl['center'].x:.2f}, {isl['center'].y:.2f}) "
                        f"(min_z={isl['lo'].z:.4f}m > ground_z={exp_gz:.4f}m + 3mm; "
                        f"gap={(isl['lo'].z - exp_gz) * 1000.0:.1f}mm)"
                    )

            # (4a-2) Missing Outer-Corner Miter Wedge Checks on Plinths & Horizontal Belt-Course Trims!
            if shell_bvh is not None and main_shell_obs:
                corner_trim_obs: list[bpy.types.Object] = []
                seen_ct: set[bpy.types.Object] = set()
                for ob_c in plinth_obs + facade_trim_obs:
                    if ob_c in seen_ct:
                        continue
                    role_c = _arch_role(ob_c)
                    low_c = ob_c.name.lower()
                    if (
                        role_c in ("plinth", "trim_belt")
                        or "plinth" in low_c
                        or any(k in low_c for k in ("belt_course", "beltcourse", "horizontal_trim"))
                    ):
                        seen_ct.add(ob_c)
                        corner_trim_obs.append(ob_c)
                if corner_trim_obs:
                    shell_entries_c = [(ob, ext_bms[ob][0]) for ob in main_shell_obs if ob in ext_bms]
                    trim_entries_c = [(ob, _get_arch_bm(ob)[0], _get_arch_bm(ob)[1]) for ob in corner_trim_obs]
                    violations.extend(
                        _audit_plinth_corner_miters(shell_entries_c, shell_bvh, trim_entries_c)
                    )

            # (4b) Cantilevered / Floating Pilaster Checks (tagged + fallback facade trim pilasters!)
            def _check_pilaster_island(owner_ob: bpy.types.Object, isl: dict) -> str | None:
                if owner_ob.get("vf_ground_z") is not None:
                    exp_gz = float(owner_ob.get("vf_ground_z"))
                else:
                    exp_gz = _sample_ground_z_under(
                        bvh_ground, isl["center"].x, isl["center"].y, isl["hi"].z + 0.20, fallback_ground_z
                    )
                if isl["lo"].z <= exp_gz + 0.05:
                    return None
                if support_bvh is None:
                    return None
                # Determine outward direction from building center (snapped to the pilaster's thin normal axis)
                d = isl["dims"]
                c = isl["center"]
                if d.x < d.y:
                    out_dir = Vector((1.0 if c.x >= bldg_cx else -1.0, 0.0, 0.0))
                else:
                    out_dir = Vector((0.0, 1.0 if c.y >= bldg_cy else -1.0, 0.0))
                u_dir = Vector((-out_dir.y, out_dir.x, 0.0))
                pil_out_max = max(isl["lo"].dot(out_dir), isl["hi"].dot(out_dir))
                pil_out_min = min(isl["lo"].dot(out_dir), isl["hi"].dot(out_dir))
                pil_u_c = c.dot(u_dir)

                # Probe straight DOWN starting 25mm ABOVE pilaster bottom (so both flush AND embedded
                # pilasters reliably hit the top face of any plinth/water-table below them!)
                z_probe_start = isl["lo"].z + 0.025
                # First check if outermost face (`pil_out_max - 0.003`) has support within 0.04m below pilaster base
                outer_probe = out_dir * (pil_out_max - 0.003) + u_dir * pil_u_c + Vector((0.0, 0.0, z_probe_start))
                loc_out, _, _, _ = support_bvh.ray_cast(outer_probe, Vector((0.0, 0.0, -1.0)), 0.14)
                if loc_out is not None and loc_out.z >= isl["lo"].z - 0.04:
                    return None  # Outer edge is solidly supported!

                # Scan inward from `pil_out_max` to `pil_out_min` in 2mm steps to measure exact cantilever overhang
                last_supported = pil_out_min
                n_steps = max(8, int(math.ceil((pil_out_max - pil_out_min) / 0.002)))
                for si in range(n_steps + 1):
                    t_s = si / float(n_steps)
                    p_out = pil_out_min + t_s * (pil_out_max - pil_out_min)
                    probe = out_dir * p_out + u_dir * pil_u_c + Vector((0.0, 0.0, z_probe_start))
                    loc_s, _, _, _ = support_bvh.ray_cast(probe, Vector((0.0, 0.0, -1.0)), 0.14)
                    if loc_s is not None and loc_s.z >= isl["lo"].z - 0.04:
                        last_supported = p_out
                overhang = pil_out_max - last_supported
                if overhang > 0.010:
                    return (
                        f"{owner_ob.name}: cantilevered/floating pilaster at ({c.x:.2f}, {c.y:.2f}, z={isl['lo'].z:.3f}m) "
                        f"overhangs plinth/wall support below by {overhang * 1000.0:.1f} mm (> 10.0 mm max)"
                    )
                return None

            reported_pil_zones: list[tuple[str, float, float]] = []
            for pil_ob in pilaster_obs:
                _, p_isls = _get_arch_bm(pil_ob)
                for isl in p_isls:
                    err = _check_pilaster_island(pil_ob, isl)
                    if err:
                        violations.append(err)
                        break

            for tob, _, isl in trim_pilaster_isls:
                if tob in pilaster_obs:
                    continue
                err = _check_pilaster_island(tob, isl)
                if err:
                    # Group identical facade run into at most 2 concise reports per wall face
                    c = isl["center"]
                    if sum(1 for rn, rx, ry in reported_pil_zones if rn == tob.name and (abs(rx - c.x) < 0.25 or abs(ry - c.y) < 0.25)) < 1:
                        reported_pil_zones.append((tob.name, c.x, c.y))
                        violations.append(err)

            # (4c) Stepped Parapet Coping Overhang (`> 40 mm`) & Unclosed Vertical Step Transition (`> 50 mm`)
            if shell_bvh is not None:
                coping_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
                flashing_isls: list[dict] = []
                for cob in coping_obs:
                    bm_c, c_isls = _get_arch_bm(cob)
                    for isl in c_isls:
                        d_c = isl["dims"]
                        if max(d_c.x, d_c.y) >= 0.40 and 0.015 <= d_c.z <= 0.30:
                            coping_entries.append((cob, bm_c, isl))
                        elif d_c.z >= 0.10:
                            # Solid vertical return coping flashing island (e.g. from `build_parapet_coping`)
                            flashing_isls.append(isl)
                # When dedicated tagged `coping_obs` already exist, run parapet coping checks strictly on them
                # (avoid mistaking decorative marquee tower trims in `*Facade_Trim*` for parapet copings!)
                if not coping_entries:
                    for tob, bm_t, isl in trim_coping_isls:
                        if tob not in coping_obs:
                            coping_entries.append((tob, bm_t, isl))

                # Check unsupported overhanging coping ends (`> 40 mm` past masonry support below)
                def _ray_down_wall_support(px: float, py: float, z_lo: float, z_hi: float, ignore_key) -> float | None:
                    """Cast straight down from `z_hi - 0.005` ignoring self-island; return gap below `z_lo` (0 if flush/skirted)."""
                    z_start = max(z_lo + 0.015, z_hi - 0.005)
                    cur = Vector((px, py, z_start))
                    rem = (z_start - z_lo) + 0.25
                    for _ in range(6):
                        loc_d, _, ti_d, dist_d = shell_bvh.ray_cast(cur, Vector((0.0, 0.0, -1.0)), rem)
                        if loc_d is None or ti_d is None:
                            return None
                        if shell_tri_island[ti_d] == ignore_key:
                            step = dist_d + 1e-4
                            rem -= step
                            if rem <= 1e-4:
                                return None
                            cur = loc_d + Vector((0.0, 0.0, -1e-4))
                            continue
                        return max(0.0, z_lo - loc_d.z)
                    return None

                for cob, bm_c, isl in coping_entries:
                    d = isl["dims"]
                    long_x = d.x >= d.y
                    span = d.x if long_x else d.y
                    if span < 0.40:
                        continue
                    c = isl["center"]
                    self_key = (cob.name, isl["id"])
                    # Confirm this coping actually sits on masonry somewhere along its middle span
                    mid_gap = _ray_down_wall_support(c.x, c.y, isl["lo"].z, isl["hi"].z, self_key)
                    if mid_gap is None or mid_gap > 0.08:
                        continue
                    # Check both ends (near 0.0 and near 1.0 along the coping length)
                    perp_span = d.y if long_x else d.x
                    perp_offs = (0.0, -0.32 * perp_span, 0.32 * perp_span)
                    for end_sign, end_name in ((-1, "start"), (1, "end")):
                        unsupported_len = 0.0
                        max_walk = min(0.50, span * 0.45)
                        step_m = 0.010
                        n_walk = int(max_walk / step_m)
                        tip_pos = isl["lo"].x if (long_x and end_sign < 0) else (
                            isl["hi"].x if (long_x and end_sign > 0) else (
                                isl["lo"].y if end_sign < 0 else isl["hi"].y
                            )
                        )
                        inward = 1.0 if end_sign < 0 else -1.0
                        found_support = False
                        for wi in range(1, n_walk + 1):
                            off = wi * step_m
                            pos = tip_pos + inward * off
                            hit_any = False
                            for po in perp_offs:
                                px = pos if long_x else (c.x + po)
                                py = (c.y + po) if long_x else pos
                                gap_d = _ray_down_wall_support(px, py, isl["lo"].z, isl["hi"].z, self_key)
                                if gap_d is not None and gap_d <= 0.06:
                                    hit_any = True
                                    break
                            if hit_any:
                                found_support = True
                                unsupported_len = (wi - 1) * step_m
                                break
                        if not found_support:
                            unsupported_len = max_walk
                        if unsupported_len > 0.040:
                            violations.append(
                                f"{cob.name}: unsupported overhanging parapet coping {end_name} "
                                f"({unsupported_len * 1000.0:.1f} mm > 40.0 mm past masonry support at "
                                f"z={isl['lo'].z:.2f}m, ({c.x:.2f}, {c.y:.2f}))"
                            )
                            break

                # Check stepped parapet transitions (`> 50 mm` height step between adjacent coping runs)
                from mathutils.kdtree import KDTree

                def _island_xy_samples(bm_src: bmesh.types.BMesh, isl_src: dict, step_m: float = 0.20) -> list[Vector]:
                    bm_src.verts.ensure_lookup_table()
                    bm_src.faces.ensure_lookup_table()
                    pts: list[Vector] = []
                    seen_e: set[int] = set()
                    for vi in isl_src["verts"]:
                        co = bm_src.verts[vi].co
                        pts.append(Vector((co.x, co.y, 0.0)))
                    for fi in isl_src["faces"]:
                        f = bm_src.faces[fi]
                        for e in f.edges:
                            if e.index in seen_e:
                                continue
                            seen_e.add(e.index)
                            p0 = Vector((e.verts[0].co.x, e.verts[0].co.y, 0.0))
                            p1 = Vector((e.verts[1].co.x, e.verts[1].co.y, 0.0))
                            elen = (p1 - p0).length
                            if elen > step_m * 1.25:
                                n_sub = max(2, int(math.ceil(elen / step_m)))
                                for si in range(1, n_sub):
                                    pts.append(p0.lerp(p1, si / float(n_sub)))
                    return pts

                coping_xy_cache: dict[tuple[str, int], tuple[list[Vector], KDTree | None]] = {}

                def _get_coping_xy_kd(cob_src, bm_src, isl_src):
                    ckey = (cob_src.name, isl_src["id"])
                    if ckey not in coping_xy_cache:
                        pts = _island_xy_samples(bm_src, isl_src, step_m=0.20)
                        if pts:
                            kd = KDTree(len(pts))
                            for idx_p, pt in enumerate(pts):
                                kd.insert(pt, idx_p)
                            kd.balance()
                        else:
                            kd = None
                        coping_xy_cache[ckey] = (pts, kd)
                    return coping_xy_cache[ckey]

                reported_step_zones: set[tuple[str, int, int]] = set()
                for i in range(len(coping_entries)):
                    cob_a, bm_a, ia = coping_entries[i]
                    for j in range(i + 1, len(coping_entries)):
                        cob_b, bm_b, ib = coping_entries[j]
                        dz_step = abs(ia["hi"].z - ib["hi"].z)
                        if not (0.05 < dz_step < 2.50):
                            continue
                        # Quick AABB pre-filter in XY within 0.45m
                        if not (
                            ia["lo"].x - 0.45 <= ib["hi"].x
                            and ia["hi"].x + 0.45 >= ib["lo"].x
                            and ia["lo"].y - 0.45 <= ib["hi"].y
                            and ia["hi"].y + 0.45 >= ib["lo"].y
                        ):
                            continue
                        if ia["hi"].z > ib["hi"].z:
                            hi_cob, hi_bm, hi_isl = cob_a, bm_a, ia
                            lo_cob, lo_bm, lo_isl = cob_b, bm_b, ib
                        else:
                            hi_cob, hi_bm, hi_isl = cob_b, bm_b, ib
                            lo_cob, lo_bm, lo_isl = cob_a, bm_a, ia

                        # Locate ALL real physical step junctions via closest XY sample clusters
                        # (handles L/U/curved stepped parapets whose AABB midpoint falls in empty roof air!)
                        hi_pts, _ = _get_coping_xy_kd(hi_cob, hi_bm, hi_isl)
                        _, lo_kd = _get_coping_xy_kd(lo_cob, lo_bm, lo_isl)
                        cell_best: dict[tuple[int, int], tuple[Vector, Vector, float]] = {}
                        if hi_pts and lo_kd is not None:
                            for p_hi in hi_pts:
                                co_lo, _, dist_xy = lo_kd.find(p_hi)
                                if co_lo is None or dist_xy > 0.45:
                                    continue
                                mid = 0.5 * (p_hi + co_lo)
                                gkey = (int(math.floor(mid.x * 10.0)), int(math.floor(mid.y * 10.0)))
                                prev = cell_best.get(gkey)
                                if prev is None or dist_xy < prev[2]:
                                    cell_best[gkey] = (p_hi, co_lo, float(dist_xy))

                        # Connected-component clustering of close pairs within 0.75m
                        items = list(cell_best.values())
                        n_it = len(items)
                        visited_c = [False] * n_it
                        step_junctions: list[tuple[float, float, float, float, float]] = []
                        for ci in range(n_it):
                            if visited_c[ci]:
                                continue
                            visited_c[ci] = True
                            comp = [items[ci]]
                            q_c = [ci]
                            while q_c:
                                cur_idx = q_c.pop()
                                m_cur = 0.5 * (items[cur_idx][0] + items[cur_idx][1])
                                for ni in range(n_it):
                                    if visited_c[ni]:
                                        continue
                                    m_nxt = 0.5 * (items[ni][0] + items[ni][1])
                                    if (m_cur - m_nxt).length <= 0.75:
                                        visited_c[ni] = True
                                        comp.append(items[ni])
                                        q_c.append(ni)
                            min_d_c = min(it[2] for it in comp)
                            core = [it for it in comp if it[2] <= min_d_c + 0.06]
                            jx = sum(0.5 * (it[0].x + it[1].x) for it in core) / len(core)
                            jy = sum(0.5 * (it[0].y + it[1].y) for it in core) / len(core)
                            hx = sum(it[0].x for it in core) / len(core)
                            hy = sum(it[0].y for it in core) / len(core)
                            step_junctions.append((jx, jy, hx, hy, min_d_c))

                        # Also consult recorded `vf_parapet_steps_json` on `build_parapet_coping` objects
                        # (supplementing any matching step not already covered by a geometric cluster)
                        for src_cob in (hi_cob, lo_cob) if lo_cob is not hi_cob else (hi_cob,):
                            raw_steps = src_cob.get("vf_parapet_steps_json")
                            if not raw_steps:
                                continue
                            try:
                                parsed_steps = json.loads(str(raw_steps))
                            except Exception:
                                parsed_steps = []
                            if not isinstance(parsed_steps, list):
                                continue
                            for st in parsed_steps:
                                if not isinstance(st, dict):
                                    continue
                                p_out = st.get("p_out")
                                if not isinstance(p_out, (list, tuple)) or len(p_out) < 2:
                                    continue
                                st_zlo = float(st.get("z_low", -1e9))
                                st_zhi = float(st.get("z_high", -1e9))
                                if abs(st_zlo - lo_isl["hi"].z) > 0.25 and abs(st_zlo - lo_isl["lo"].z) > 0.25:
                                    continue
                                if abs(st_zhi - hi_isl["hi"].z) > 0.25 and abs(st_zhi - hi_isl["lo"].z) > 0.25:
                                    continue
                                wp = src_cob.matrix_world @ Vector((float(p_out[0]), float(p_out[1]), st_zlo))
                                if any(math.hypot(wp.x - ex, wp.y - ey) <= 0.75 for ex, ey, _, _, _ in step_junctions):
                                    continue
                                step_junctions.append((float(wp.x), float(wp.y), float(wp.x), float(wp.y), 0.0))

                        if not step_junctions:
                            continue

                        z_mid_step = 0.5 * (lo_isl["hi"].z + hi_isl["lo"].z)
                        for jx, jy, hx, hy, min_d_c in step_junctions:
                            skey = (hi_cob.name, int(round(jx * 2.0)), int(round(jy * 2.0)))
                            if skey in reported_step_zones:
                                continue
                            # Accept verified physical vertical return coping flashing inside `coping_obs` covering `(jx, jy)` & step Z!
                            has_flashing = any(
                                fl["dims"].z >= max(0.10, dz_step * 0.65)
                                and (fl["lo"].x - 0.18) <= jx <= (fl["hi"].x + 0.18)
                                and (fl["lo"].y - 0.18) <= jy <= (fl["hi"].y + 0.18)
                                and fl["lo"].z <= (lo_isl["hi"].z + 0.03)
                                and fl["hi"].z >= (hi_isl["lo"].z - 0.03)
                                for fl in flashing_isls
                            )
                            if has_flashing:
                                continue
                            # Otherwise check if solid vertical riser exists directly below the high coping edge at the step
                            gap_v = _ray_down_wall_support(jx, jy, hi_isl["lo"].z, hi_isl["hi"].z, (hi_cob.name, hi_isl["id"]))
                            if (gap_v is None or gap_v > 0.06) and min_d_c <= 0.03:
                                # When coping runs abut tightly, also probe slightly inward on high coping centerline
                                # so a ray grazing the exact vertical riser plane doesn't false-miss masonry below!
                                gap_h = _ray_down_wall_support(hx, hy, hi_isl["lo"].z, hi_isl["hi"].z, (hi_cob.name, hi_isl["id"]))
                                if gap_h is not None and (gap_v is None or gap_h < gap_v):
                                    gap_v = gap_h
                            if gap_v is None or gap_v > 0.06:
                                reported_step_zones.add(skey)
                                violations.append(
                                    f"{hi_cob.name}: unclosed stepped parapet vertical transition "
                                    f"(step={dz_step:.3f}m at ({jx:.2f}, {jy:.2f}, z={z_mid_step:.2f}m) — "
                                    f"missing vertical riser support / return coping flashing)"
                                )

            # ---- 5. Unwelded Overlapping Structural Walls / T-Junctions & Stepped Parapet Bulkhead Straddling ----
            # Collect structural masonry wall / bulkhead / partition islands ONLY
            # (`thickness >= 0.14 m`, `height >= 0.85 m`, `length >= 1.20 m`, non-glass)
            # -> excludes roof/floor slabs (`d.z < 0.85`), thin wainscot/trim (`t < 0.14`), columns, furniture, & truss pins!
            for iob in int_objs:
                if iob not in int_bms:
                    bm_i = _world_bmesh(iob, dg=dg, evaluated=True)
                    _, i_isls = _connected_islands_data(bm_i)
                    int_bms[iob] = (bm_i, i_isls)

            struct_wall_isls: list[dict] = []
            seen_struct_obs: set[bpy.types.Object] = set()
            for ob_src, (bm_src, isls_src), is_ext_shell in (
                [(ob, ext_bms[ob], True) for ob in ext_bms if ob in main_shell_obs]
                + [(ob, int_bms[ob], False) for ob in int_bms]
            ):
                if ob_src in seen_struct_obs:
                    continue
                seen_struct_obs.add(ob_src)
                low_s = ob_src.name.lower()
                if any(ex in low_s for ex in ("sidewalk", "road", "apron", "curb", "canopy", "marquee", "glaz", "window", "door")):
                    continue
                for isl in isls_src:
                    d = isl["dims"]
                    if min(d.x, d.y) < 0.14 or d.z < 0.85 or max(d.x, d.y) < 1.20:
                        continue
                    if _is_glass_island(ob_src, bm_src, isl):
                        continue
                    bvh_w = _bvh_from_island(bm_src, isl["faces"])
                    if bvh_w is None:
                        continue
                    struct_wall_isls.append(
                        {
                            "ob": ob_src,
                            "bm": bm_src,
                            "isl": isl,
                            "bvh": bvh_w,
                            "is_ext_shell": is_ext_shell,
                            "vol": float(d.x * d.y * d.z),
                        }
                    )

            def _shrunk_island_bvh(bm_s: bmesh.types.BMesh, isl_s: dict, shrink: float) -> BVHTree | None:
                lo_s, hi_s, d_s = isl_s["lo"], isl_s["hi"], isl_s["dims"]
                sx = min(shrink, 0.35 * d_s.x)
                sy = min(shrink, 0.35 * d_s.y)
                sz = min(shrink, 0.35 * d_s.z)
                v_map: dict[int, int] = {}
                s_verts: list[Vector] = []
                s_tris: list[tuple[int, int, int]] = []
                is_slab_like = min(d_s.x, d_s.y) <= 0.90
                for fi in isl_s["faces"]:
                    f = bm_s.faces[fi]
                    if len(f.verts) < 3:
                        continue
                    f_ids = []
                    for v in f.verts:
                        mapped = v_map.get(v.index)
                        if mapped is None:
                            mapped = len(s_verts)
                            v_map[v.index] = mapped
                            p = v.co
                            if is_slab_like:
                                nx = max(lo_s.x + sx, min(hi_s.x - sx, p.x))
                                ny = max(lo_s.y + sy, min(hi_s.y - sy, p.y))
                                nz = max(lo_s.z + sz, min(hi_s.z - sz, p.z))
                                s_verts.append(Vector((nx, ny, nz)))
                            else:
                                vn = v.normal
                                s_verts.append(p - vn * shrink if vn.length > 0.5 else p.copy())
                        f_ids.append(mapped)
                    for k in range(1, len(f_ids) - 1):
                        s_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                if not s_tris:
                    return None
                return BVHTree.FromPolygons(s_verts, s_tris, epsilon=0.0)

            # (5a) Cross-island & inter-object unwelded structural wall BVH overlaps
            for i in range(len(struct_wall_isls)):
                ea = struct_wall_isls[i]
                ia = ea["isl"]
                for j in range(i + 1, len(struct_wall_isls)):
                    eb = struct_wall_isls[j]
                    ib = eb["isl"]
                    same_ob = ea["ob"] == eb["ob"]
                    min_pen = 0.015 if same_ob else 0.012
                    ov_x = min(ia["hi"].x, ib["hi"].x) - max(ia["lo"].x, ib["lo"].x)
                    ov_y = min(ia["hi"].y, ib["hi"].y) - max(ia["lo"].y, ib["lo"].y)
                    ov_z = min(ia["hi"].z, ib["hi"].z) - max(ia["lo"].z, ib["lo"].z)
                    if ov_x <= min_pen or ov_y <= min_pen or ov_z <= max(min_pen, 0.05):
                        continue
                    raw_pairs = ea["bvh"].overlap(eb["bvh"])
                    if len(raw_pairs) < 4:
                        continue
                    # Shrink the smaller-volume wall island by `min_pen` to verify true 3D penetration depth > min_pen!
                    small, large = (ea, eb) if ea["vol"] <= eb["vol"] else (eb, ea)
                    bvh_shr = _shrunk_island_bvh(small["bm"], small["isl"], min_pen)
                    if bvh_shr is None or not bvh_shr.overlap(large["bvh"]):
                        continue
                    # Estimate penetration depth in mm for crisp diagnostic output
                    est_pen_mm = min_pen * 1000.0
                    for probe_d in (0.020, 0.025, 0.030, 0.035, 0.045, 0.060):
                        if probe_d <= min_pen:
                            continue
                        bvh_p = _shrunk_island_bvh(small["bm"], small["isl"], probe_d)
                        if bvh_p is not None and bvh_p.overlap(large["bvh"]):
                            est_pen_mm = probe_d * 1000.0
                        else:
                            break
                    if same_ob:
                        violations.append(
                            f"{ea['ob'].name}: unwelded overlapping structural wall/bulkhead islands "
                            f"(island {ia['id']} <-> island {ib['id']}, >= {est_pen_mm:.0f} mm penetration "
                            f"across {len(raw_pairs)} tri pairs — weld via WallShellBuilder.add_cross_wall / weld_wall_solids)"
                        )
                    else:
                        violations.append(
                            f"{ea['ob'].name} <-> {eb['ob'].name}: unwelded structural wall/partition T-junction "
                            f"overlap (island {ia['id']} <-> island {ib['id']}, >= {est_pen_mm:.0f} mm penetration "
                            f"across {len(raw_pairs)} tri pairs — weld or terminate flush at interior wall face)"
                        )

            # (5b) Stepped Parapet Bulkhead / Cross-Wall Step-Straddling Audit
            if shell_bvh is not None and bldg_h >= 2.50:
                parapet_steps = _detect_parapet_steps_geom(
                    [(ob, ext_bms[ob][0], ext_bms[ob][1]) for ob in ext_bms if ob in main_shell_obs],
                    shell_bvh,
                    z_bldg_min,
                    bldg_h,
                    bldg_cx,
                    bldg_cy,
                )
                reported_straddle: set[tuple[int, int]] = set()
                for st in parapet_steps:
                    p_st = st["pos"]
                    n_low = st["n_low"]
                    t_wall = st["t_wall"]
                    inward_t = st["inward_t"]
                    z_lo_s = st["z_low"]
                    z_hi_s = st["z_high"]
                    st_t0, st_t1 = st["t_min"], st["t_max"]
                    step_u = p_st.dot(n_low)
                    st_key = (int(round(p_st.x * 2.0)), int(round(p_st.y * 2.0)))

                    # (5b-1) Check separate orthogonal structural wall / bulkhead islands straddling this parapet step
                    for ew in struct_wall_isls:
                        w_isl = ew["isl"]
                        if ew["ob"].name == st["ob_name"] and w_isl["id"] == st["island_id"]:
                            continue
                        if w_isl["hi"].z <= z_lo_s + 0.04:
                            continue
                        w_pts = [ew["bm"].verts[vi].co for vi in w_isl["verts"]]
                        if not w_pts:
                            continue
                        w_ts = [p.dot(t_wall) for p in w_pts]
                        wt0, wt1 = min(w_ts), max(w_ts)
                        # Must meet or overlap the stepped parapet wall along `t_wall` (within 0.65 m)
                        if wt1 < st_t0 - 0.65 or wt0 > st_t1 + 0.65:
                            continue
                        hi_pts = [p for p in w_pts if p.z > z_lo_s + 0.04] or w_pts
                        us_hi = [p.dot(n_low) for p in hi_pts]
                        low_prot = max(us_hi) - step_u
                        high_ext = step_u - min(us_hi)
                        if low_prot > 0.012 and high_ext > 0.012:
                            reported_straddle.add(st_key)
                            violations.append(
                                f"{ew['ob'].name}: roof bulkhead / cross-wall (island {w_isl['id']}) straddles "
                                f"stepped parapet transition at ({p_st.x:.2f}, {p_st.y:.2f}, z={z_lo_s:.2f}->{z_hi_s:.2f}m), "
                                f"protruding {low_prot * 1000.0:.1f} mm past step plane onto low side (> 12.0 mm max — "
                                f"align bulkhead outer face flush with parapet step plane)"
                            )

                    # (5b-2) Also detect WELDED bulkhead corner stubs straddling the step plane right behind the parapet!
                    if st_key not in reported_straddle:
                        z_mid_s = 0.5 * (z_lo_s + z_hi_s)
                        t_inner = st["t_inner"]
                        for d_in in (0.10, 0.24):
                            p_probe_t = inward_t * (t_inner + d_in)
                            # Cast from 0.45 m into the low-side open roof air toward `-n_low` (high side)
                            p_low_air = n_low * (step_u + 0.45) + p_probe_t + Vector((0.0, 0.0, z_mid_s))
                            loc_l, hit_nl, _, _ = shell_bvh.ray_cast(p_low_air, -n_low, 0.44)
                            if loc_l is not None:
                                prot = loc_l.dot(n_low) - step_u
                                if 0.012 < prot < 0.40:
                                    # Confirm solid bulkhead also extends onto the high side (`u < step_u - 0.012`)
                                    p_hi_air = n_low * (step_u - 0.45) + p_probe_t + Vector((0.0, 0.0, z_mid_s))
                                    loc_h, _, _, _ = shell_bvh.ray_cast(p_hi_air, n_low, 0.44)
                                    if loc_h is not None and (step_u - loc_h.dot(n_low)) > 0.012:
                                        reported_straddle.add(st_key)
                                        violations.append(
                                            f"{st['ob_name']}: bulkhead / cross-wall straddles stepped parapet "
                                            f"transition at ({p_st.x:.2f}, {p_st.y:.2f}, z={z_lo_s:.2f}->{z_hi_s:.2f}m), "
                                            f"leaving a {prot * 1000.0:.1f} mm protruding corner stub on low side "
                                            f"(> 12.0 mm max — align bulkhead side face flush with step plane)"
                                        )
                                        break
        finally:
            for bm, _ in extra_bms.values():
                bm.free()
    finally:
        for bm, _ in ext_bms.values():
            bm.free()
        for bm, _ in int_bms.values():
            bm.free()

    return violations


def _detect_parapet_steps_geom(
    shell_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, list[dict]]],
    shell_bvh: BVHTree,
    z_bldg_min: float,
    bldg_h: float,
    bldg_cx: float,
    bldg_cy: float,
) -> list[dict]:
    """Detect physical stepped parapet height transitions (`dz > 0.05 m`) directly from exterior wall shell riser faces."""
    from mathutils import Vector

    if shell_bvh is None or bldg_h < 2.0:
        return []
    z_thresh = z_bldg_min + 0.65 * bldg_h
    steps: list[dict] = []

    for ob, bm, isls in shell_entries:
        for isl in isls:
            if isl["hi"].z < z_thresh:
                continue
            for fi in isl["faces"]:
                f = bm.faces[fi]
                if len(f.verts) < 3:
                    continue
                fn = f.normal
                if fn.length < 0.5 or abs(fn.z) > 0.20:
                    continue
                fpts = [v.co for v in f.verts]
                fz0 = min(p.z for p in fpts)
                fz1 = max(p.z for p in fpts)
                dz_f = fz1 - fz0
                if not (0.05 < dz_f < 2.50) or fz1 < z_thresh:
                    continue
                n_low = Vector((fn.x, fn.y, 0.0)).normalized()
                t_wall = Vector((-n_low.y, n_low.x, 0.0)).normalized()
                ts = [p.dot(t_wall) for p in fpts]
                t_min, t_max = min(ts), max(ts)
                w_f = t_max - t_min
                if not (0.12 <= w_f <= 0.85):
                    continue
                fc = f.calc_center_median()
                # Verify real stepped parapet: lower parapet top face on `+n_low` side AND higher top face on `-n_low` side
                p_low_top = Vector((fc.x, fc.y, fz1 + 0.25)) + n_low * 0.14
                p_hi_top = Vector((fc.x, fc.y, fz1 + 0.25)) - n_low * 0.14
                loc_lo, hn_lo, _, _ = shell_bvh.ray_cast(p_low_top, Vector((0.0, 0.0, -1.0)), dz_f + 0.45)
                loc_hi, hn_hi, _, _ = shell_bvh.ray_cast(p_hi_top, Vector((0.0, 0.0, -1.0)), 0.45)
                if (
                    loc_lo is None or hn_lo is None or hn_lo.z < 0.85 or abs(loc_lo.z - fz0) > 0.08
                    or loc_hi is None or hn_hi is None or hn_hi.z < 0.85 or abs(loc_hi.z - fz1) > 0.08
                ):
                    continue
                # Deduplicate triangulated pairs belonging to the same riser face
                dup = False
                for ex in steps:
                    if (
                        ex["n_low"].dot(n_low) > 0.95
                        and math.hypot(ex["pos"].x - fc.x, ex["pos"].y - fc.y) < 0.45
                    ):
                        ex["z_low"] = min(ex["z_low"], fz0)
                        ex["z_high"] = max(ex["z_high"], fz1)
                        ex["t_min"] = min(ex["t_min"], t_min)
                        ex["t_max"] = max(ex["t_max"], t_max)
                        dup = True
                        break
                if dup:
                    continue
                to_center = Vector((bldg_cx - fc.x, bldg_cy - fc.y, 0.0))
                inward_t = t_wall if to_center.dot(t_wall) >= 0.0 else -t_wall
                in_projs = [p.dot(inward_t) for p in fpts]
                steps.append(
                    {
                        "ob_name": ob.name,
                        "island_id": isl["id"],
                        "pos": Vector((fc.x, fc.y, 0.5 * (fz0 + fz1))),
                        "n_low": n_low,
                        "t_wall": t_wall,
                        "inward_t": inward_t,
                        "t_min": t_min,
                        "t_max": t_max,
                        "t_inner": max(in_projs),
                        "z_low": fz0,
                        "z_high": fz1,
                    }
                )
    return steps


def _audit_plinth_corner_miters(
    shell_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh]],
    shell_bvh: BVHTree,
    trim_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, list[dict]]],
) -> list[str]:
    """Detect missing outer-corner miter wedges on plinths & horizontal belt-course trims at sharp
    exterior wall corners (where two adjacent wall runs stop flat within `1..15 mm` of the corner
    edge leaving an exposed triangular/square `proj x proj` corner notch).
    """
    from mathutils import Vector

    if not shell_entries or shell_bvh is None or not trim_entries:
        return []

    def _extract_sharp_outer_corners(z_lo: float, z_hi: float) -> list[dict]:
        """Extract sharp convex outer wall corners (45..135 deg) from exterior wall shells at `[z_lo, z_hi]`."""
        z_mid = 0.5 * (z_lo + z_hi)
        wall_segs: list[dict] = []
        plane_runs: dict[tuple[int, int, int], list[tuple[float, float, float, Vector]]] = {}
        for _, bm_w in shell_entries:
            for f in bm_w.faces:
                if len(f.verts) < 3:
                    continue
                fn = f.normal
                if fn.length < 0.5 or abs(fn.z) > 0.20:
                    continue
                fpts = [v.co for v in f.verts]
                if min(p.z for p in fpts) > z_mid + 0.04 or max(p.z for p in fpts) < z_mid - 0.04:
                    continue
                n_xy = Vector((fn.x, fn.y, 0.0))
                if n_xy.length < 0.5:
                    continue
                n_xy.normalize()
                t_xy = Vector((-n_xy.y, n_xy.x, 0.0))
                d_pl = sum(p.dot(n_xy) for p in fpts) / len(fpts)
                ts = [p.dot(t_xy) for p in fpts]
                t0, t1 = min(ts), max(ts)
                if (t1 - t0) < 0.04:
                    continue
                key = (int(round(n_xy.x * 40.0)), int(round(n_xy.y * 40.0)), int(round(d_pl * 40.0)))
                plane_runs.setdefault(key, []).append((t0, t1, d_pl, n_xy))

        for items in plane_runs.values():
            n_xy = sum((it[3] for it in items), Vector((0.0, 0.0, 0.0))).normalized()
            t_xy = Vector((-n_xy.y, n_xy.x, 0.0))
            d_pl = sum(it[2] for it in items) / len(items)
            ivs = sorted((it[0], it[1]) for it in items)
            merged: list[list[float]] = []
            for a, b in ivs:
                if not merged or a > merged[-1][1] + 0.04:
                    merged.append([a, b])
                else:
                    merged[-1][1] = max(merged[-1][1], b)
            for a, b in merged:
                if (b - a) < 0.45:
                    continue
                pa = n_xy * d_pl + t_xy * a
                pb = n_xy * d_pl + t_xy * b
                wall_segs.append({"pa": pa, "pb": pb, "n": n_xy, "d": d_pl, "len": b - a})

        corners: list[dict] = []
        seen_c: set[tuple[int, int]] = set()
        for i in range(len(wall_segs)):
            sa = wall_segs[i]
            na = sa["n"]
            for j in range(i + 1, len(wall_segs)):
                sb = wall_segs[j]
                nb = sb["n"]
                dot_n = float(na.dot(nb))
                # Sharp corner between 45 and 135 degrees (excludes collinear walls & smooth filleted arcs!)
                if not (-0.72 <= dot_n <= 0.72):
                    continue
                det = na.x * nb.y - na.y * nb.x
                if abs(det) < 0.25:
                    continue
                cx = (sa["d"] * nb.y - na.y * sb["d"]) / det
                cy = (na.x * sb["d"] - sa["d"] * nb.x) / det
                pc = Vector((cx, cy, 0.0))

                da_a = (sa["pa"] - pc).length
                da_b = (sa["pb"] - pc).length
                db_a = (sb["pa"] - pc).length
                db_b = (sb["pb"] - pc).length
                if min(da_a, da_b) > 0.045 or min(db_a, db_b) > 0.045:
                    continue

                ta = (sa["pb"] - sa["pa"]).normalized() if da_a <= da_b else (sa["pa"] - sa["pb"]).normalized()
                tb = (sb["pb"] - sb["pa"]).normalized() if db_a <= db_b else (sb["pa"] - sb["pb"]).normalized()
                # Convex outer corner test: each wall runs BEHIND the other wall's outward normal plane!
                if ta.dot(nb) > -0.25 or tb.dot(na) > -0.25:
                    continue

                # Confirm outward corner bisector points into open exterior air (not interior room)
                n_bis = (na + nb)
                if n_bis.length < 1e-6:
                    continue
                n_bis.normalize()
                p_air_start = Vector((cx, cy, z_mid)) + n_bis * 0.04
                loc_air, _, _, d_air = shell_bvh.ray_cast(p_air_start, n_bis, 0.30)
                if loc_air is not None and d_air is not None and d_air < 0.25:
                    continue

                ckey = (int(round(cx * 5.0)), int(round(cy * 5.0)))
                if ckey in seen_c:
                    continue
                seen_c.add(ckey)
                corners.append(
                    {
                        "pos": Vector((cx, cy, 0.0)),
                        "na": na,
                        "ta": ta,
                        "nb": nb,
                        "tb": tb,
                        "det": det,
                    }
                )
        return corners

    violations: list[str] = []
    for tob, bm_t, t_isls in trim_entries:
        if not t_isls or len(bm_t.faces) == 0:
            continue
        bvh_t = BVHTree.FromBMesh(bm_t)
        # Cluster trim islands into horizontal Z bands (handles both single plinth & multi-belt trim objects)
        z_bands: list[list[float]] = []
        for isl in t_isls:
            dz = float(isl["dims"].z)
            if not (0.025 <= dz <= 1.20):
                continue
            if max(float(isl["dims"].x), float(isl["dims"].y)) < 0.40:
                continue
            zl, zh = float(isl["lo"].z), float(isl["hi"].z)
            merged = False
            for zb in z_bands:
                if zl <= zb[1] + 0.04 and zh >= zb[0] - 0.04:
                    zb[0] = min(zb[0], zl)
                    zb[1] = max(zb[1], zh)
                    merged = True
                    break
            if not merged:
                z_bands.append([zl, zh])

        reported_corners: set[tuple[int, int, int]] = set()
        for z_lo, z_hi in z_bands:
            z_mid = 0.5 * (z_lo + z_hi)
            corners = _extract_sharp_outer_corners(z_lo, z_hi)
            for cinfo in corners:
                pc = cinfo["pos"]
                na, ta = cinfo["na"], cinfo["ta"]
                nb, tb = cinfo["nb"], cinfo["tb"]
                det = cinfo["det"]

                # Measure projection of plinth/belt on BOTH adjacent walls away from corner (0.10m & 0.24m)
                def _measure_proj(n_w: Vector, t_w: Vector) -> float | None:
                    projs = []
                    for d_along in (0.10, 0.24):
                        p_s = Vector((pc.x, pc.y, z_mid)) + t_w * d_along + n_w * 0.35
                        loc, _, _, _ = bvh_t.ray_cast(p_s, -n_w, 0.37)
                        if loc is not None:
                            pr = (loc - Vector((pc.x, pc.y, z_mid))).dot(n_w)
                            if 0.012 <= pr <= 0.35:
                                projs.append(float(pr))
                    return min(projs) if len(projs) == 2 else None

                proj_a = _measure_proj(na, ta)
                proj_b = _measure_proj(nb, tb)
                if proj_a is None or proj_b is None:
                    continue

                proj = min(proj_a, proj_b)
                # Confirm BOTH runs actually reach near the corner (`<= 18 mm` from corner line — skips doors/openings!)
                near_a_pt = Vector((pc.x, pc.y, z_mid)) + ta * 0.018 + na * 0.35
                near_b_pt = Vector((pc.x, pc.y, z_mid)) + tb * 0.018 + nb * 0.35
                loc_na, _, _, _ = bvh_t.ray_cast(near_a_pt, -na, 0.37)
                loc_nb, _, _, _ = bvh_t.ray_cast(near_b_pt, -nb, 0.37)
                if loc_na is None or loc_nb is None:
                    continue
                if (loc_na - Vector((pc.x, pc.y, z_mid))).dot(na) < 0.010:
                    continue
                if (loc_nb - Vector((pc.x, pc.y, z_mid))).dot(nb) < 0.010:
                    continue

                # Compute exact miter corner offset solving `v_m · na = proj` and `v_m · nb = proj`
                vx = (proj * nb.y - na.y * proj) / det
                vy = (na.x * proj - proj * nb.x) / det
                v_miter = Vector((vx, vy, 0.0))

                # Probe outer corner wedge interior at 0.35 and 0.60 of miter offset
                # (a mitered OR 45-deg chamfered corner hits solid trim at 0.35; a flat-stopped notch hits AIR at both!)
                hit_corner = False
                for frac in (0.35, 0.60):
                    pt_c = pc + v_miter * frac
                    loc_dn, _, _, _ = bvh_t.ray_cast(
                        Vector((pt_c.x, pt_c.y, z_hi + 0.08)),
                        Vector((0.0, 0.0, -1.0)),
                        (z_hi - z_lo) + 0.12,
                    )
                    if loc_dn is not None and loc_dn.z >= z_lo + 0.15 * (z_hi - z_lo):
                        hit_corner = True
                        break

                if not hit_corner:
                    rkey = (int(round(pc.x * 5.0)), int(round(pc.y * 5.0)), int(round(z_mid * 5.0)))
                    if rkey not in reported_corners:
                        reported_corners.add(rkey)
                        violations.append(
                            f"{tob.name}: missing outer-corner miter wedge at sharp wall corner "
                            f"({pc.x:.2f}, {pc.y:.2f}, z=[{z_lo:.2f},{z_hi:.2f}]m, proj={proj * 1000.0:.0f}mm — "
                            f"both adjacent plinth/trim runs stop flat leaving an exposed corner notch; "
                            f"wrap closed sweep cleanly across s=0)"
                        )

    return violations


def audit_site_ground_continuity(objs, wall_objs=None) -> list[str]:
    """Audit site pavement, road, curb, sidewalk & apron continuity (when site meshes exist).

    No-op on building-only scenes (`include_roads=False` with ZERO site meshes).
    Hard QA Error gates:
    1. Narrow linear seam cracks / trenches (`1.5 .. 35.0 mm`): detects axis-aligned slab edges
       separated by `1.5 .. 35 mm` where midpoint probes fall into a sudden vertical drop (`>= 8 mm`
       below BOTH adjacent sides) OR hit void air while both adjacent sides hit `site_ground`.
    2. Enclosed site pavement pits / holes (`0.06 m` XY grid): detects interior void holes OR
       abrupt sunken pits (`>= 45 mm` below ALL 4 cardinal rims within `<= 1.2 m` with abrupt rim
       step-downs), cleanly ignoring smooth sloped ramps, continuous road-to-curb edges, L-shaped
       outer road boundaries, and building interiors.
    3. Non-Manifold Site Pavement Tear Check: on every thick closed `site_ground` pavement/road/
       curb/sidewalk/apron slab island (`dims.z >= 0.030 m`, skipping thin paint stripe decals
       `< 3 cm` thick), verifies `0` non-manifold / open boundary edges (`len(e.link_faces) != 2`)
       to catch T-junction slab tears immediately.
    """
    import numpy as np
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    site_excl = (
        "wall", "shell", "roof", "parapet", "plinth", "pilaster", "canopy", "marquee",
        "awning", "door", "window", "glaz", "curtain", "vent", "louver", "hvac", "sign",
        "lamp", "light", "pole", "bulb", "neon", "bollard", "hydrant", "palm", "tree",
        "hedge", "botanical", "plant", "chair", "table", "stool", "bench", "vehicle",
        "car", "lift", "wheel", "brake", "umbrella", "trash", "bin",
    )
    site_kw = ("roadandcurbs", "sidewalksandapron", "sidewalk", "apron", "pavement", "road", "ground_slab", "plaza")

    site_objs: list[bpy.types.Object] = []
    for ob in meshes:
        role = _arch_role(ob)
        cls = str(ob.get("vf_detail_class") or "").strip().lower()
        low = ob.name.lower()
        if role == "site_ground" or cls == "site_ground":
            site_objs.append(ob)
            continue
        if any(k in low for k in site_kw) and not any(ex in low for ex in site_excl):
            site_objs.append(ob)

    if not site_objs:
        return []

    site_set = set(site_objs)
    if wall_objs is not None:
        bldg_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in site_set]
    else:
        bldg_cands = []
    bldg_cand_set = set(bldg_cands)
    # Also include interior floor slabs & architectural wall shells as valid building-interior solid mask
    for ob in meshes:
        if ob in site_set or ob in bldg_cand_set:
            continue
        low = ob.name.lower()
        if any(ex in low for ex in ("canopy", "marquee", "awning", "patio", "balcony", "eyebrow", "breeze", "sign")):
            continue
        if _is_wall_shell_candidate(ob) or any(k in low for k in ("interior", "floor_slab", "_floor")):
            bldg_cands.append(ob)
            bldg_cand_set.add(ob)

    # 1. Build unified world-space BVH of all `site_ground` meshes (+ building floor/wall-base solid mask)
    u_verts: list[Vector] = []
    u_tris: list[tuple[int, int, int]] = []
    u_is_bldg: list[bool] = []
    site_x_edges: list[float] = []
    site_y_edges: list[float] = []
    site_xs: list[float] = []
    site_ys: list[float] = []
    site_zs: list[float] = []
    pavement_nm_viols: list[str] = []

    for sob in site_objs:
        bm = _world_bmesh(sob, dg=dg, evaluated=True)
        try:
            # Pass 3 pre-triangulation inspection: detect non-manifold / open boundary edges on thick closed
            # site pavement slab islands (`dims.z >= 0.030 m`, skipping thin paint stripe decals < 3 cm thick).
            vert_isl_s, isls_s = _connected_islands_data(bm)
            if isls_s:
                nm_by_isl: dict[int, list] = {}
                for e in bm.edges:
                    if len(e.link_faces) != 2:
                        gi = vert_isl_s[e.verts[0].index]
                        nm_by_isl.setdefault(gi, []).append(e)
                for isl in isls_s:
                    if float(isl["dims"].z) < 0.030 or not isl["faces"]:
                        continue
                    nm_edges = nm_by_isl.get(isl["id"])
                    if nm_edges:
                        samples: list[str] = []
                        seen_pts: set[tuple[float, float]] = set()
                        for e in nm_edges:
                            mid = (e.verts[0].co + e.verts[1].co) * 0.5
                            pk = (round(float(mid.x), 2), round(float(mid.y), 2))
                            if pk not in seen_pts:
                                seen_pts.add(pk)
                                samples.append(f"({mid.x:.2f}, {mid.y:.2f}, {mid.z:.2f})")
                                if len(samples) >= 4:
                                    break
                        if not samples:
                            mid = (nm_edges[0].verts[0].co + nm_edges[0].verts[1].co) * 0.5
                            samples.append(f"({mid.x:.2f}, {mid.y:.2f}, {mid.z:.2f})")
                        pavement_nm_viols.append(
                            f"{sob.name}: non-manifold site pavement tear on slab island {isl['id']} "
                            f"(dims.z={float(isl['dims'].z) * 1000.0:.0f}mm, {len(nm_edges)} non-manifold/open "
                            f"boundary edges, e.g. {', '.join(samples)})"
                        )

            # Triangulate concave n-gons properly before building BVH so pierced holes never get bridged by fan-triangulation!
            ngons = [f for f in bm.faces if len(f.verts) > 4]
            if ngons:
                bmesh.ops.triangulate(bm, faces=ngons)
                bm.verts.ensure_lookup_table()
                bm.edges.ensure_lookup_table()
                bm.faces.ensure_lookup_table()
                bm.normal_update()
            base = len(u_verts)
            for v in bm.verts:
                u_verts.append(v.co.copy())
                site_xs.append(float(v.co.x))
                site_ys.append(float(v.co.y))
                site_zs.append(float(v.co.z))
            for f in bm.faces:
                if len(f.verts) < 3:
                    continue
                fn = f.normal
                if fn.length > 0.5 and abs(fn.z) < 0.35:
                    if abs(fn.x) > 0.90:
                        site_x_edges.append(float(f.calc_center_median().x))
                    elif abs(fn.y) > 0.90:
                        site_y_edges.append(float(f.calc_center_median().y))
                v0 = base + f.verts[0].index
                for k in range(1, len(f.verts) - 1):
                    u_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                    u_is_bldg.append(False)
            for e in bm.edges:
                if len(e.link_faces) == 1:
                    p0, p1 = e.verts[0].co, e.verts[1].co
                    dx, dy = abs(p1.x - p0.x), abs(p1.y - p0.y)
                    if dx < 1e-3 and dy > 0.05:
                        site_x_edges.append(0.5 * (float(p0.x) + float(p1.x)))
                    elif dy < 1e-3 and dx > 0.05:
                        site_y_edges.append(0.5 * (float(p0.y) + float(p1.y)))
        finally:
            bm.free()

    if not u_tris or not site_xs:
        return pavement_nm_viols

    sx0, sx1 = min(site_xs), max(site_xs)
    sy0, sy1 = min(site_ys), max(site_ys)
    sz0, sz1 = min(site_zs), max(site_zs)
    span_x = sx1 - sx0
    span_y = sy1 - sy0
    if span_x < 0.5 or span_y < 0.5:
        return pavement_nm_viols

    # Add building floor slabs & ground-level wall footprints (`z <= sz1 + 0.65`) to unified BVH as valid solid mask!
    bldg_z_cap = sz1 + 0.65
    bldg_mask_verts: list[Vector] = []
    bldg_mask_tris: list[tuple[int, int, int]] = []
    for bob in bldg_cands:
        bm = _world_bmesh(bob, dg=dg, evaluated=True)
        try:
            ngons = [f for f in bm.faces if len(f.verts) > 4]
            if ngons:
                bmesh.ops.triangulate(bm, faces=ngons)
                bm.verts.ensure_lookup_table()
                bm.faces.ensure_lookup_table()
                bm.normal_update()
            v_map_u: dict[int, int] = {}
            v_map_b: dict[int, int] = {}
            for f in bm.faces:
                if len(f.verts) < 3:
                    continue
                fzs = [v.co.z for v in f.verts]
                if min(fzs) > bldg_z_cap or max(fzs) < sz0 - 0.50:
                    continue
                # Include horizontal floor/slab faces & low wall footprints (avoid roof/canopy overhangs!)
                if max(fzs) > bldg_z_cap + 0.15 and abs(f.normal.z) < 0.50:
                    continue
                u_ids = []
                b_ids = []
                for v in f.verts:
                    vi = v.index
                    mu = v_map_u.get(vi)
                    if mu is None:
                        mu = len(u_verts)
                        v_map_u[vi] = mu
                        u_verts.append(v.co.copy())
                    u_ids.append(mu)
                    mb = v_map_b.get(vi)
                    if mb is None:
                        mb = len(bldg_mask_verts)
                        v_map_b[vi] = mb
                        bldg_mask_verts.append(v.co.copy())
                    b_ids.append(mb)
                for k in range(1, len(u_ids) - 1):
                    u_tris.append((u_ids[0], u_ids[k], u_ids[k + 1]))
                    u_is_bldg.append(True)
                    bldg_mask_tris.append((b_ids[0], b_ids[k], b_ids[k + 1]))
        finally:
            bm.free()

    unified_bvh = BVHTree.FromPolygons(u_verts, u_tris, epsilon=0.0)
    bldg_bvh = BVHTree.FromPolygons(bldg_mask_verts, bldg_mask_tris, epsilon=0.0) if bldg_mask_tris else None

    z_cast_top = sz1 + 0.80
    z_cast_dist = (z_cast_top - sz0) + 1.00
    down_vec = Vector((0.0, 0.0, -1.0))

    def _sample_surface(x: float, y: float) -> tuple[float | None, bool, float]:
        """Return `(z_hit, is_bldg_hit, normal_z)` at `(x, y)` on `unified_bvh`."""
        loc, hit_n, ti, _ = unified_bvh.ray_cast(Vector((x, y, z_cast_top)), down_vec, z_cast_dist)
        if loc is None or ti is None:
            return None, False, 0.0
        nz = float(hit_n.z) if hit_n is not None else 1.0
        return float(loc.z), bool(u_is_bldg[ti]), nz

    def _cluster_coords(vals: list[float], eps: float = 0.0008) -> list[float]:
        if not vals:
            return []
        sv = sorted(vals)
        out: list[float] = []
        acc = sv[0]
        cnt = 1
        prev = sv[0]
        for v in sv[1:]:
            if v - prev <= eps:
                acc += v
                cnt += 1
            else:
                out.append(acc / cnt)
                acc = v
                cnt = 1
            prev = v
        out.append(acc / cnt)
        return out

    violations: list[str] = []

    # ---- Pass 1: Narrow Linear Seam Cracks / Trenches (1.5 .. 35.0 mm) ----
    cx_list = _cluster_coords(site_x_edges if site_x_edges else site_xs)
    cy_list = _cluster_coords(site_y_edges if site_y_edges else site_ys)
    reported_x_seams: list[tuple[float, float]] = []
    reported_y_seams: list[tuple[float, float]] = []

    for axis_name, coords, t_min, t_max, rep_list in (
        ("X", cx_list, sy0, sy1, reported_x_seams),
        ("Y", cy_list, sx0, sx1, reported_y_seams),
    ):
        # Collect raw failing narrow seam intervals first so adjacent slivers of one gap merge cleanly
        raw_hits: list[dict] = []
        n_probes = max(24, min(160, int(round((t_max - t_min) / 0.35))))
        for a, b in zip(coords, coords[1:]):
            w = b - a
            if not (0.0015 <= w <= 0.035):
                continue
            mid = 0.5 * (a + b)
            off_near = max(0.05, 0.5 * w + 0.025)
            off_wide = max(0.15, 0.5 * w + 0.06)
            fail_ts: list[float] = []
            max_drop = 0.0
            has_void = False
            for pi in range(n_probes):
                t = t_min + ((pi + 0.5) / n_probes) * (t_max - t_min)
                if axis_name == "X":
                    px, py = mid, t
                    lx, ly, rx, ry = mid - off_near, t, mid + off_near, t
                    wlx, wly, wrx, wry = mid - off_wide, t, mid + off_wide, t
                else:
                    px, py = t, mid
                    lx, ly, rx, ry = t, mid - off_near, t, mid + off_near
                    wlx, wly, wrx, wry = t, mid - off_wide, t, mid + off_wide

                zm, b_m, _ = _sample_surface(px, py)
                if b_m:
                    continue  # Covered cleanly by interior building floor/wall mask
                zl, _, nzl = _sample_surface(lx, ly)
                zr, _, nzr = _sample_surface(rx, ry)

                is_crack = False
                if zm is None:
                    # Void crack if BOTH sides at +-off_wide hit solid ground
                    zwl, _, _ = _sample_surface(wlx, wly)
                    zwr, _, _ = _sample_surface(wrx, wry)
                    if zwl is not None and zwr is not None:
                        is_crack = True
                        has_void = True
                elif zl is not None and zr is not None and nzl > 0.70 and nzr > 0.70:
                    drop = min(zl, zr) - zm
                    if drop >= 0.008:
                        is_crack = True
                        if drop > max_drop:
                            max_drop = drop

                if is_crack:
                    fail_ts.append(t)

            if len(fail_ts) >= 2:
                raw_hits.append(
                    {
                        "a": a,
                        "b": b,
                        "t0": min(fail_ts),
                        "t1": max(fail_ts),
                        "count": len(fail_ts),
                        "max_drop": max_drop,
                        "has_void": has_void,
                    }
                )

        # Merge adjacent/overlapping seam intervals within 25 mm on the same axis & overlapping transverse span
        merged_hits: list[dict] = []
        for h in raw_hits:
            merged = False
            for m in merged_hits:
                if h["a"] <= m["b"] + 0.025 and h["t0"] <= m["t1"] + 0.50 and h["t1"] >= m["t0"] - 0.50:
                    m["b"] = max(m["b"], h["b"])
                    m["t0"] = min(m["t0"], h["t0"])
                    m["t1"] = max(m["t1"], h["t1"])
                    m["count"] = max(m["count"], h["count"])
                    m["max_drop"] = max(m["max_drop"], h["max_drop"])
                    m["has_void"] = m["has_void"] or h["has_void"]
                    merged = True
                    break
            if not merged:
                merged_hits.append(dict(h))

        for m in merged_hits:
            w_mm = (m["b"] - m["a"]) * 1000.0
            mid_v = 0.5 * (m["a"] + m["b"])
            rep_list.append((m["a"], m["b"]))
            other_axis = "Y" if axis_name == "X" else "X"
            desc = "open void" if m["has_void"] else f"{m['max_drop'] * 1000.0:.0f} mm vertical drop"
            violations.append(
                f"site pavement seam crack/trench of {w_mm:.1f} mm at {axis_name}={mid_v:.3f}m "
                f"({axis_name}=[{m['a']:.3f}..{m['b']:.3f}], {other_axis}=[{m['t0']:.2f}..{m['t1']:.2f}], {desc})"
            )

    # ---- Pass 2: Enclosed Site Pavement Pit / Hole Grid Scan (`0.06 m` XY grid) ----
    step = max(0.06, max(span_x, span_y) / 650.0)
    nx = max(3, int(math.floor(span_x / step)))
    ny = max(3, int(math.floor(span_y / step)))
    xs_g = sx0 + (np.arange(nx, dtype=np.float64) + 0.5) * (span_x / nx)
    ys_g = sy0 + (np.arange(ny, dtype=np.float64) + 0.5) * (span_y / ny)
    dx_g = span_x / nx
    dy_g = span_y / ny

    z_grid = np.full((nx, ny), np.nan, dtype=np.float64)
    bldg_grid = np.zeros((nx, ny), dtype=bool)
    for ix in range(nx):
        px = float(xs_g[ix])
        for iy in range(ny):
            py = float(ys_g[iy])
            zh, is_b, _ = _sample_surface(px, py)
            if zh is not None:
                z_grid[ix, iy] = zh
                bldg_grid[ix, iy] = is_b

    r_far_x = max(2, int(math.ceil(1.20 / dx_g)))
    r_far_y = max(2, int(math.ceil(1.20 / dy_g)))
    r_near_x = max(1, int(math.ceil(0.35 / dx_g)))
    r_near_y = max(1, int(math.ceil(0.35 / dy_g)))

    def _dir_max_finite(arr: np.ndarray, radius: int, axis: int, direction: int) -> tuple[np.ndarray, np.ndarray]:
        """Compute `(max_val, any_valid)` strictly within `1..radius` cells along `axis` in `direction` (+1 or -1)."""
        out_max = np.full_like(arr, -np.inf)
        out_any = np.zeros(arr.shape, dtype=bool)
        fin = np.isfinite(arr)
        n_dim = arr.shape[axis]
        lim = min(radius, n_dim - 1)
        for k in range(1, lim + 1):
            if axis == 0:
                if direction > 0:
                    sl_dst = (slice(0, n_dim - k), slice(None))
                    sl_src = (slice(k, n_dim), slice(None))
                else:
                    sl_dst = (slice(k, n_dim), slice(None))
                    sl_src = (slice(0, n_dim - k), slice(None))
            else:
                if direction > 0:
                    sl_dst = (slice(None), slice(0, n_dim - k))
                    sl_src = (slice(None), slice(k, n_dim))
                else:
                    sl_dst = (slice(None), slice(k, n_dim))
                    sl_src = (slice(None), slice(0, n_dim - k))
            src_f = fin[sl_src]
            out_any[sl_dst] |= src_f
            src_v = np.where(src_f, arr[sl_src], -np.inf)
            out_max[sl_dst] = np.maximum(out_max[sl_dst], src_v)
        return out_max, out_any

    max_px_far, any_px_far = _dir_max_finite(z_grid, r_far_x, 0, +1)
    max_nx_far, any_nx_far = _dir_max_finite(z_grid, r_far_x, 0, -1)
    max_py_far, any_py_far = _dir_max_finite(z_grid, r_far_y, 1, +1)
    max_ny_far, any_ny_far = _dir_max_finite(z_grid, r_far_y, 1, -1)

    max_px_near, _ = _dir_max_finite(z_grid, r_near_x, 0, +1)
    max_nx_near, _ = _dir_max_finite(z_grid, r_near_x, 0, -1)
    max_py_near, _ = _dir_max_finite(z_grid, r_near_y, 1, +1)
    max_ny_near, _ = _dir_max_finite(z_grid, r_near_y, 1, -1)

    # Condition A: Enclosed void pit (NaN cell surrounded in all 4 cardinal directions within <= 1.2 m)
    void_mask = (~np.isfinite(z_grid)) & any_px_far & any_nx_far & any_py_far & any_ny_far

    # Condition B: Enclosed sunken pit (>= 45 mm below all 4 cardinal rims within <= 1.2 m,
    # and on narrow sides within <= 0.35 m; verify abrupt rim step so smooth ramps/curbs never false-hit!)
    valid_ext = np.isfinite(z_grid) & (~bldg_grid)
    thresh = z_grid + 0.045
    enclosed_4_far = (
        valid_ext
        & (max_px_far >= thresh)
        & (max_nx_far >= thresh)
        & (max_py_far >= thresh)
        & (max_ny_far >= thresh)
    )
    narrow_pair = (
        ((max_px_near >= thresh) & (max_nx_near >= thresh))
        | ((max_py_near >= thresh) & (max_ny_near >= thresh))
    )
    cand_sunken = enclosed_4_far & narrow_pair

    # Confirm abrupt rim transitions on candidate sunken cells (reject smooth bowls/ramps!)
    sunken_mask = np.zeros((nx, ny), dtype=bool)
    cand_coords = np.argwhere(cand_sunken)
    abrupt_span_x = max(2, int(math.ceil(0.18 / dx_g)))
    abrupt_span_y = max(2, int(math.ceil(0.18 / dy_g)))
    for ix_i, iy_i in cand_coords:
        ix, iy = int(ix_i), int(iy_i)
        z0 = float(z_grid[ix, iy])
        abrupt_dirs = 0
        for d_ax, d_sgn, r_lim, ab_span in (
            (0, +1, r_far_x, abrupt_span_x),
            (0, -1, r_far_x, abrupt_span_x),
            (1, +1, r_far_y, abrupt_span_y),
            (1, -1, r_far_y, abrupt_span_y),
        ):
            for k in range(1, r_lim + 1):
                jx = ix + (d_sgn * k if d_ax == 0 else 0)
                jy = iy + (d_sgn * k if d_ax == 1 else 0)
                if not (0 <= jx < nx and 0 <= jy < ny):
                    break
                zv = z_grid[jx, jy]
                if np.isfinite(zv) and zv >= z0 + 0.045:
                    # Check local jump across <= 0.18 m right before this rim
                    k_prev = max(0, k - ab_span)
                    px_i = ix + (d_sgn * k_prev if d_ax == 0 else 0)
                    py_i = iy + (d_sgn * k_prev if d_ax == 1 else 0)
                    zp = z_grid[px_i, py_i]
                    if np.isfinite(zp) and (zv - zp) >= 0.035:
                        abrupt_dirs += 1
                    break
        if abrupt_dirs >= 3:
            sunken_mask[ix, iy] = True

    # Mask out cells that sit directly on an already-reported Pass 1 narrow linear seam crack
    seam_mask = np.zeros((nx, ny), dtype=bool)
    for a, b in reported_x_seams:
        seam_mask[(xs_g >= a - dx_g) & (xs_g <= b + dx_g), :] = True
    for a, b in reported_y_seams:
        seam_mask[:, (ys_g >= a - dy_g) & (ys_g <= b + dy_g)] = True

    pit_mask = (void_mask | sunken_mask) & (~seam_mask)
    if np.any(pit_mask):
        visited = np.zeros((nx, ny), dtype=bool)
        pit_indices = np.argwhere(pit_mask)
        for ix_i, iy_i in pit_indices:
            ix0, iy0 = int(ix_i), int(iy_i)
            if visited[ix0, iy0]:
                continue
            stack = [(ix0, iy0)]
            visited[ix0, iy0] = True
            comp: list[tuple[int, int]] = []
            while stack:
                cx_i, cy_i = stack.pop()
                comp.append((cx_i, cy_i))
                for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx_i, ny_i = cx_i + ox, cy_i + oy
                    if 0 <= nx_i < nx and 0 <= ny_i < ny and pit_mask[nx_i, ny_i] and not visited[nx_i, ny_i]:
                        visited[nx_i, ny_i] = True
                        stack.append((nx_i, ny_i))
            # Filter single-cell numerical grazing noise (`>= 4` cells ~ >= 0.014 m^2, or >= 2 void cells)
            has_void_comp = any(void_mask[ci, cj] for ci, cj in comp)
            if len(comp) < (2 if has_void_comp else 4):
                continue
            cxs = [float(xs_g[ci]) for ci, _ in comp]
            cys = [float(ys_g[cj]) for _, cj in comp]
            px0, px1 = min(cxs) - 0.5 * dx_g, max(cxs) + 0.5 * dx_g
            py0, py1 = min(cys) - 0.5 * dy_g, max(cys) + 0.5 * dy_g
            pcx, pcy = 0.5 * (px0 + px1), 0.5 * (py0 + py1)
            if has_void_comp:
                detail_str = "open void pit"
            else:
                z_pit_min = min(float(z_grid[ci, cj]) for ci, cj in comp if np.isfinite(z_grid[ci, cj]))
                rim_max = max(
                    float(min(max_px_far[ci, cj], max_nx_far[ci, cj], max_py_far[ci, cj], max_ny_far[ci, cj]))
                    for ci, cj in comp
                )
                detail_str = f"drop={(rim_max - z_pit_min) * 1000.0:.0f} mm"
            violations.append(
                f"enclosed site pavement pit/hole near ({pcx:.2f}, {pcy:.2f}) "
                f"(X=[{px0:.2f}..{px1:.2f}], Y=[{py0:.2f}..{py1:.2f}], {detail_str})"
            )

    # ---- Pass 3: Non-Manifold Site Pavement Tear Check ----
    if pavement_nm_viols:
        violations.extend(pavement_nm_viols)

    return violations


def audit_plumbing_and_fixtures(objs) -> list[str]:
    """Universal Gooseneck Faucet vs. Recessed Sink Basin Audit (HARD QA ERROR).

    Detects counter-mounted gooseneck faucets (curved U-bend spouts rising from counter height `0.80..1.10 m`
    with height `0.22..0.46 m` and an overhanging spout tip) and verifies that an actual recessed sink basin
    cavity (`>= 7 cm` recessed below the counter deck) sits directly beneath the spout — preventing faucets
    mounted over flat solid countertops or behind countertop appliances with no sink!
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
        low = ob.name.lower()
        if not any(k in low for k in ("prep", "sink", "kitchen", "deli", "bar", "bath", "vanity", "counter", "plumb")):
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)
            if len(isls) < 2:
                continue

            # Build full-object BVH to raycast downward beneath candidate gooseneck faucet spouts
            bvh = BVHTree.FromBMesh(bm, epsilon=0.0)
            for isl in isls:
                d = isl["dims"]
                z0, z1 = float(isl["lo"].z), float(isl["hi"].z)
                h = float(d.z)
                horiz_max = max(float(d.x), float(d.y))
                horiz_min = min(float(d.x), float(d.y))
                # Characteristic gooseneck faucet island: sits at counter height (0.82..1.06m), tall arched U-tube
                # (h=0.22..0.48m, reach 0.14..0.34m, slender thickness <= 0.055m!)
                if not (0.80 <= z0 <= 1.08 and 0.22 <= h <= 0.48 and 0.13 <= horiz_max <= 0.36 and horiz_min <= 0.055):
                    continue
                iverts = [bm.verts[vi].co for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                if len(iverts) < 32:
                    continue
                # Find base cluster (lowest 15% verts) vs overhang spout end (furthest XY from base in mid-upper band)
                base_vs = [p for p in iverts if p.z <= z0 + 0.04]
                if not base_vs:
                    continue
                bx = sum(p.x for p in base_vs) / len(base_vs)
                by = sum(p.y for p in base_vs) / len(base_vs)
                mid_vs = [p for p in iverts if z0 + 0.12 <= p.z <= z1 - 0.05]
                if not mid_vs:
                    continue
                spout_pt = max(mid_vs, key=lambda p: math.hypot(p.x - bx, p.y - by))
                reach = math.hypot(spout_pt.x - bx, spout_pt.y - by)
                if reach < 0.11:
                    continue
                # Must actually turn downward at spout tip (verts exist below peak `z1 - 0.04` at overhang reach >= 0.11m!)
                peak_z = z1
                if spout_pt.z > peak_z - 0.045:
                    continue

                # Raycast strictly downward from just below the spout tip (`spout_pt.z - 0.025`) to check for a recessed basin!
                probe = Vector((spout_pt.x, spout_pt.y, spout_pt.z - 0.025))
                hit_loc, _hn, _ti, _dist = bvh.ray_cast(probe, Vector((0.0, 0.0, -1.0)), 0.65)
                if hit_loc is not None:
                    # A real sink basin floor sits at least 7 cm BELOW counter deck `z0` (`hit_loc.z <= z0 - 0.070`)!
                    if float(hit_loc.z) > z0 - 0.065:
                        violations.append(
                            f"{ob.name}: gooseneck faucet spout at ({spout_pt.x:.2f},{spout_pt.y:.2f}) has NO recessed sink basin "
                            f"beneath it (solid surface/appliance hit at Z={hit_loc.z:.3f}m vs counter Z={z0:.3f}m) — "
                            f"carve a real recessed sink basin (>= 14cm deep) beneath the spout and keep appliances clear!"
                        )
                        break
        finally:
            bm.free()

    return violations


def audit_arch_anti_voxel(
    objs,
    *,
    is_building_scene: bool = False,
    detail_tier: str = "standard",
    min_voxel_faces: int = 64,
    min_stair_corners: int = 10,
) -> list[str]:
    """ANTI-VOXELIZATION HARD QA GATE for buildings, curved facades & interior retail/hospitality fixtures.

    Activates ONLY when `is_building_scene=True` and `detail_tier` in `("standard", "high", "ultra")`.
    Pure no-op (`[]`) on weapons, UGC, standalone props, organic, retexture, and `low`/`off` tiers.

    Catches two voxel-cube failure modes caused by abusing `arch._emit_cell_grid_bmesh` to dodge QA:
      1. **Voxelized Interior Props / Furniture / Fixtures / Signage / Canopies (Mode A):**
         Non-structural props, furniture, displays, plaques, screens, acoustic panels, canopies,
         and decorative trims (excluding Tier-1 orthogonal wall/window/door/portal frames and glazing)
         built as dense 100% 90-deg orthogonal cell grids (`faces >= 64`, `ortho_faces >= 98%`,
         `bevel_or_curve_edges == 0`, dense coplanar cell-grid seams `e_coplanar >= 0.45 * faces`
         and `e_90 >= 0.25 * faces`).
      2. **Minecraft Stair-Stepped Angled/Curved Slabs, Facades & Parapets (Mode B):**
         Even on slabs/walls/parapets/canopies (`vf_arch_role` slabs/walls/parapets/canopies, excl.
         orthogonal frames/openings), detects quantized sawtooth stair-stepping (`faces >= 120`,
         `ortho_faces >= 98%`, `bevel_or_curve_edges == 0`, and `>= 10` alternating short convex +
         concave 90-deg step corners with step faces `<= 0.65 m` wide!).
    Legitimate rectangular architectural shells, window/door/portal frames, glazing, beveled 3D
    signage (`vf_is_3d_text=True`), and sculpted beveled/curved furniture pass with 0 false positives.
    """
    if not is_building_scene:
        return []
    tier_low = str(detail_tier or "standard").strip().lower()
    if tier_low in ("low", "off"):
        return []

    _ORTHO_STRUCT_EXEMPT_ROLES = {
        "wall_shell", "floor_slab", "ceiling_slab", "door_frame", "window", "window_frame",
        "curtain_wall", "portal_frame", "skylight", "skylight_frame", "wall_vent", "louver_vent",
        "plinth", "baseboard", "wainscot", "rooftop_hvac", "threshold", "pilaster", "column",
        "parapet_coping", "parapet_step", "fixture_glass",
    }
    _STAIR_EXEMPT_ROLES = {
        "door_frame", "window", "window_frame", "curtain_wall", "portal_frame",
        "skylight", "skylight_frame", "wall_vent", "louver_vent", "rooftop_hvac",
        "fixture_glass",
    }

    meshes = sorted(
        [
            o for o in (objs or [])
            if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
            and not _is_glass_or_neon_or_helper(o)
            and not _is_organic_or_deforming_surface(o)
            and not _is_cad_brep_mesh(o)
            and not bool(o.get("vf_is_3d_text"))
            and not bool(o.get("vf_font_text"))
            and not bool(o.get("vf_allow_orthogonal_grid"))
        ],
        key=lambda o: o.name,
    )
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    seen_protos: set[tuple] = set()

    for ob in meshes:
        role = _arch_role(ob)
        is_opening_or_frame = (
            bool(ob.get("vf_monolithic_frame"))
            or bool(ob.get("vf_door_frame"))
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_window_role"))
            or bool(ob.get("vf_bay_door"))
            or ob.get("vf_bay_door_id") is not None
        )
        if is_opening_or_frame or role in _STAIR_EXEMPT_ROLES:
            continue

        is_mode_a_exempt = (
            role in _ORTHO_STRUCT_EXEMPT_ROLES
            or _is_wall_shell_candidate(ob)
        )

        pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
            bool(is_mode_a_exempt),
        )
        if pkey in seen_protos:
            continue
        seen_protos.add(pkey)

        bm = _world_bmesh(ob, evaluated=False)
        try:
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            n_faces = len(bm.faces)
            if n_faces < int(min_voxel_faces):
                continue

            # Dominant local-orthogonal basis `(ax0, ax1, ax2)` so rotated voxelized fixtures are caught too!
            best_a = -1.0
            ax0 = Vector((1.0, 0.0, 0.0))
            for f in bm.faces:
                if f.normal.length > 1e-8:
                    fa = float(f.calc_area())
                    if fa > best_a:
                        best_a = fa
                        ax0 = f.normal.normalized()
            best_b = -1.0
            ax1 = None
            for f in bm.faces:
                if f.normal.length > 1e-8:
                    nn = f.normal.normalized()
                    if abs(float(nn.dot(ax0))) > 0.25:
                        continue
                    fa = float(f.calc_area())
                    if fa > best_b:
                        proj = nn - ax0 * float(nn.dot(ax0))
                        if proj.length > 1e-6:
                            best_b = fa
                            ax1 = proj.normalized()
            if ax1 is None:
                ref_v = Vector((0.0, 0.0, 1.0)) if abs(ax0.z) < 0.9 else Vector((1.0, 0.0, 0.0))
                ax1 = (ref_v - ax0 * float(ref_v.dot(ax0))).normalized()
            ax2 = ax0.cross(ax1).normalized()
            axes = (ax0, ax1, ax2)

            ortho_faces = 0
            for f in bm.faces:
                if f.normal.length > 1e-8:
                    nn = f.normal.normalized()
                    if max(abs(float(nn.dot(ax0))), abs(float(nn.dot(ax1))), abs(float(nn.dot(ax2)))) >= 0.996:
                        ortho_faces += 1
            ortho_pct = 100.0 * ortho_faces / max(1, n_faces)
            if ortho_pct < 98.0:
                continue

            coplanar_edges = 0
            bevel_edges = 0
            ortho_90_edges = 0
            manifold_edges = 0
            # Track per-axis short convex/concave 90-deg stair-step edges for Mode B
            step_conv = [0, 0, 0]
            step_conc = [0, 0, 0]

            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                manifold_edges += 1
                ang = _edge_dihedral_deg(e)
                if ang <= 5.0:
                    coplanar_edges += 1
                elif ang < 80.0:
                    bevel_edges += 1
                elif ang <= 100.0:
                    ortho_90_edges += 1
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    ev = e.verts[1].co - e.verts[0].co
                    elen = float(ev.length)
                    if elen > 1e-5:
                        edir = ev / elen
                        ax_i = max(range(3), key=lambda i: abs(float(edir.dot(axes[i]))))
                        # Run-widths of both incident faces perpendicular to this 90-deg edge
                        w0 = float(f0.calc_area()) / elen
                        w1 = float(f1.calc_area()) / elen
                        if w0 <= 0.65 and w1 <= 0.65:
                            c0 = f0.calc_center_median()
                            c1 = f1.calc_center_median()
                            n0 = f0.normal.normalized() if f0.normal.length > 1e-8 else Vector((0, 0, 1))
                            sgn = float((c1 - c0).dot(n0))
                            if sgn < -1e-5:
                                step_conv[ax_i] += 1
                            elif sgn > 1e-5:
                                step_conc[ax_i] += 1

            bevel_ratio = bevel_edges / max(1, manifold_edges)
            all_faces = list(bm.faces)
            z_id, z_lbl = dominant_zone_for_faces(ob, bm, all_faces)
            cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(all_faces)

            # Mode A: Voxelized interior prop / furniture / display / canopy / trim
            if (
                not is_mode_a_exempt
                and bevel_ratio < 0.005
                and coplanar_edges >= 0.45 * n_faces
                and ortho_90_edges >= 0.25 * n_faces
            ):
                violations.append(
                    f"VOXELIZED CELL-GRID PROP/FIXTURE on '{ob.name}': {n_faces} faces, "
                    f"{ortho_pct:.1f}% strictly 90-deg orthogonal with {bevel_edges} bevel/curve edges "
                    f"(coplanar_grid_edges={coplanar_edges}, ortho_90_edges={ortho_90_edges}) — "
                    f"NEVER use arch._emit_cell_grid_bmesh on interior furniture, displays, plaques, "
                    f"acoustic panels, or curved canopies/trims! Use sculpted vflib.quadflow / vflib.props / "
                    f"vflib.arch swept primitives with real bevels & curves."
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="arch-anti-voxel-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[z_id] if z_id > 0 else [],
                    count=n_faces,
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail=f"voxelized cell-grid fixture (faces={n_faces}, bevels={bevel_edges}, ortho={ortho_pct:.1f}%)",
                )
                continue

            # Mode B: Minecraft stair-stepped quantized angled/curved slab, wall, parapet, or canopy
            max_stair_pairs = max(min(step_conv[i], step_conc[i]) for i in range(3))
            if (
                n_faces >= 120
                and bevel_edges == 0
                and max_stair_pairs >= int(min_stair_corners)
            ):
                violations.append(
                    f"STAIR-STEPPED VOXELIZED SLAB/FACADE on '{ob.name}': {n_faces} faces, "
                    f"{ortho_pct:.1f}% orthogonal with 0 bevel/curve edges and {max_stair_pairs} alternating "
                    f"short convex/concave 90-deg step corners (<= 0.65 m teeth) — "
                    f"NEVER voxel-stair-step angled or curved slabs, walls, parapets, or canopies with "
                    f"_emit_cell_grid_bmesh! Use exact polygon/curved-sweep arch builders."
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="arch-anti-voxel-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[z_id] if z_id > 0 else [],
                    count=max_stair_pairs,
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail=f"stair-stepped voxelized slab/facade ({max_stair_pairs} step pairs, faces={n_faces})",
                )
        finally:
            bm.free()

    return violations


def _v32_seg2d_proper_cross(
    p0: tuple[float, float],
    p1: tuple[float, float],
    q0: tuple[float, float],
    q1: tuple[float, float],
    *,
    min_end_clear: float = 0.002,
    min_sin_ang: float = 0.004,
) -> tuple[float, float] | None:
    """Return 2D intersection `(ix, iy)` if segments `p0-p1` and `q0-q1` strictly X-cross away from endpoints."""
    # Fast 2D AABB reject
    if (
        max(p0[0], p1[0]) < min(q0[0], q1[0])
        or max(q0[0], q1[0]) < min(p0[0], p1[0])
        or max(p0[1], p1[1]) < min(q0[1], q1[1])
        or max(q0[1], q1[1]) < min(p0[1], p1[1])
    ):
        return None
    rx, ry = p1[0] - p0[0], p1[1] - p0[1]
    sx, sy = q1[0] - q0[0], q1[1] - q0[1]
    lp = math.hypot(rx, ry)
    lq = math.hypot(sx, sy)
    if lp < 1e-5 or lq < 1e-5:
        return None
    denom = rx * sy - ry * sx
    if abs(denom) < min_sin_ang * lp * lq:
        return None
    dx, dy = q0[0] - p0[0], q0[1] - p0[1]
    t = (dx * sy - dy * sx) / denom
    u = (dx * ry - dy * rx) / denom
    if not (0.03 < t < 0.97 and 0.03 < u < 0.97):
        return None
    # Require clearance from all 4 segment endpoints so shared welded seam vertices never false-hit
    if min(t * lp, (1.0 - t) * lp, u * lq, (1.0 - u) * lq) < min_end_clear:
        return None
    return (p0[0] + t * rx, p0[1] + t * ry)


def audit_concentric_floor_ring_seams(
    objs,
    *,
    z_coplanar_tol_m: float = 0.004,
    radial_overlap_tol_m: float = 0.002,
    min_ring_edges: int = 12,
    min_slit_gap_m: float = 0.00025,
    max_slit_gap_m: float = 0.025,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`floor-ring-seam-audit`): Generalized annular slab / floor / ceiling / soffit / canopy / stairwell-rim seam & hole audit (v3.3).

    Covers ALL horizontal concentric/annular architectural surfaces — BOTH upward (`+Z`) floors/decks/slabs
    AND downward (`-Z`) ceilings/soffits/canopies/stairwell rims — catching:
      1. Mismatched angular segment counts (`N_A != N_B`) or phase offsets where boundary chords cross in 2D (`>= 2`).
      2. Coplanar radial ring overlap bands (e.g. Ring A overlapping Ring B on the same horizontal plane).
      3. Crescent chordal holes / open annular slits (`0.25..25 mm` empty void) between adjacent concentric rings.
      4. Intra-patch unwelded open-boundary slits/cracks (`len(e.link_faces) == 1` opposing edges across an empty gap).
    Fix via `vflib.arch.add_concentric_ring_floor_bmesh(...)` on ONE shared angular grid with `weld_shared_radii=True`.
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    z_tol = max(0.001, float(z_coplanar_tol_m)) * sc
    r_tol = max(0.0005, float(radial_overlap_tol_m)) * sc
    slit_lo = max(0.00015, float(min_slit_gap_m)) * sc
    slit_hi = max(slit_lo + 0.002 * sc, float(max_slit_gap_m) * sc)
    min_span = 0.80 * sc
    min_patch_area = 0.20 * sc * sc

    slab_kw = (
        "floor", "slab", "terrazzo", "carpet", "divider", "ring",
        "landing", "mezzanine", "platform", "patio", "pavement", "walkway", "coaming",
        "ceiling", "ceil", "soffit", "canopy", "marquee", "stairwell", "fascia",
        "plenum", "roof", "balcony", "_deck", "deck_floor",
    )
    slab_roles = (
        "floor", "slab", "floor_slab", "site_pavement", "ceiling", "ceiling_slab",
        "soffit", "canopy", "stairwell", "roof", "bulkhead",
    )
    skip_kw = (
        "chair", "table", "stool", "sofa", "bench", "banquette", "bar", "counter",
        "turnstile", "speedgate", "kiosk", "desk", "cabinet", "shelf", "rack", "pedestal",
        "sill", "pilaster", "core", "wall", "column", "cutlery", "fork", "knife", "plate",
        "napkin", "glass", "lamp", "light", "bulb", "neon", "sign", "plaque", "botanical",
        "plant", "tree", "rail", "balustr", "beam", "mullion", "window", "door", "hvac",
        "trim", "cornice", "baseboard", "plinth", "dining", "tread", "riser",
    )

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_allow_floor_overlap"))
    ]
    if not meshes:
        return []

    def _closest_pt_on_seg2d(
        px: float, py: float, ax: float, ay: float, bx: float, by: float
    ) -> tuple[float, float, float]:
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 < 1e-12:
            return ax, ay, math.hypot(px - ax, py - ay)
        t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
        qx, qy = ax + t * dx, ay + t * dy
        return qx, qy, math.hypot(px - qx, py - qy)

    def _closest_on_segs2d(
        px: float, py: float, segs_l: list[tuple[tuple[float, float], tuple[float, float]]]
    ) -> tuple[float, float, float]:
        best_d = float("inf")
        best_x, best_y = px, py
        for (ax, ay), (bx, by) in segs_l:
            qx, qy, d = _closest_pt_on_seg2d(px, py, ax, ay, bx, by)
            if d < best_d:
                best_d = d
                best_x, best_y = qx, qy
        return best_x, best_y, best_d

    def _dist2d_pt_to_segs(px: float, py: float, segs_l: list[tuple[tuple[float, float], tuple[float, float]]]) -> float:
        return _closest_on_segs2d(px, py, segs_l)[2]

    violations: list[str] = []
    dn_v = Vector((0.0, 0.0, -1.0))

    # Collect coplanar horizontal upward (+1) AND downward (-1) patches grouped by `(ob.name, isl_id, mat_idx, z_bin, facing)`
    patches: list[dict] = []
    for ob in meshes:
        low = ob.name.lower()
        role = _arch_role(ob)
        is_explicit_slab = (role in slab_roles) or (
            any(k in low for k in slab_kw) and not any(k in low for k in skip_kw)
        )
        if not is_explicit_slab:
            continue
        is_ceil_hint = (role in ("ceiling", "ceiling_slab", "soffit", "canopy")) or any(
            k in low for k in ("ceiling", "ceil", "soffit", "canopy", "marquee", "coffer")
        )
        is_floor_hint = (role in ("floor", "floor_slab", "site_pavement")) or any(
            k in low for k in ("floor", "terrazzo", "carpet", "landing", "pavement", "walkway", "patio", "mezzanine", "platform")
        )
        allow_up = not (is_ceil_hint and not is_floor_hint)
        allow_dn = not (is_floor_hint and not is_ceil_hint)
        corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        span_xy = max(
            max(c.x for c in corners) - min(c.x for c in corners),
            max(c.y for c in corners) - min(c.y for c in corners),
        )
        if span_xy < min_span:
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            vert_isl, _ = _connected_islands_data(bm)

            # Group horizontal faces (upward `+Z` floors AND/OR downward `-Z` ceilings/soffits/canopies)
            groups: dict[tuple[int, int, int, int], list[bmesh.types.BMFace]] = {}
            for f in bm.faces:
                if f.normal.length < 0.5:
                    continue
                nz = float(f.normal.z)
                if nz >= 0.96 and allow_up:
                    facing = 1
                elif nz <= -0.96 and allow_dn:
                    facing = -1
                else:
                    continue
                if float(f.calc_area()) < 1e-5 * sc * sc:
                    continue
                zs = [float(v.co.z) for v in f.verts]
                if max(zs) - min(zs) > z_tol:
                    continue
                z_avg = sum(zs) / len(zs)
                z_key = int(round(z_avg / max(1e-5, z_tol)))
                gi = vert_isl[f.verts[0].index]
                groups.setdefault((gi, int(f.material_index), z_key, facing), []).append(f)

            for (gi, mi, _zk, facing), gfaces in groups.items():
                area_tot = sum(float(f.calc_area()) for f in gfaces)
                if area_tot < min_patch_area:
                    continue
                fset = {f.index for f in gfaces}
                bdy_segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
                open_bdy_segs: list[tuple[tuple[float, float], tuple[float, float], int, int]] = []
                xs: list[float] = []
                ys: list[float] = []
                zs_all: list[float] = []
                for f in gfaces:
                    for e in f.edges:
                        in_grp = sum(1 for lf in e.link_faces if lf.index in fset)
                        if in_grp == 1:
                            p0 = (float(e.verts[0].co.x), float(e.verts[0].co.y))
                            p1 = (float(e.verts[1].co.x), float(e.verts[1].co.y))
                            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) > 1e-4 * sc:
                                bdy_segs.append((p0, p1))
                                xs.extend((p0[0], p1[0]))
                                ys.extend((p0[1], p1[1]))
                                zs_all.extend((float(e.verts[0].co.z), float(e.verts[1].co.z)))
                                if len(e.link_faces) == 1:
                                    open_bdy_segs.append((p0, p1, e.verts[0].index, e.verts[1].index))
                if len(bdy_segs) < 4:
                    continue
                p_span = max(max(xs) - min(xs), max(ys) - min(ys))
                if p_span < min_span:
                    continue
                z_mean = sum(zs_all) / len(zs_all)
                z_id, z_lbl = dominant_zone_for_faces(ob, bm, gfaces)
                mat_nm = (
                    ob.material_slots[mi].material.name
                    if (0 <= mi < len(ob.material_slots) and ob.material_slots[mi].material is not None)
                    else f"slot_{mi}"
                )
                p_verts: list[Vector] = []
                p_tris: list[tuple[int, int, int]] = []
                p_vmap: dict[int, int] = {}
                for f in gfaces:
                    if len(f.verts) < 3:
                        continue
                    f_ids = []
                    for v in f.verts:
                        vi = p_vmap.get(v.index)
                        if vi is None:
                            vi = len(p_verts)
                            p_vmap[v.index] = vi
                            p_verts.append(Vector((float(v.co.x), float(v.co.y), z_mean)))
                        f_ids.append(vi)
                    for k in range(1, len(f_ids) - 1):
                        p_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                p_bvh = BVHTree.FromPolygons(p_verts, p_tris, epsilon=0.0) if p_tris else None

                # Intra-patch open-boundary hairline slit / crescent crack check (catches partially welded ceiling cracks!)
                if len(open_bdy_segs) >= 4 and p_bvh is not None:
                    slit_pts: list[Vector] = []
                    n_ob = len(open_bdy_segs)
                    step_ob = max(1, n_ob // 160)
                    for ia_e in range(0, n_ob, step_ob):
                        p0, p1, va0, va1 = open_bdy_segs[ia_e]
                        dax, day = p1[0] - p0[0], p1[1] - p0[1]
                        la = math.hypot(dax, day)
                        if la < 1e-4 * sc:
                            continue
                        mx, my = 0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1])
                        for ib_e in range(ia_e + 1, n_ob):
                            q0, q1, vb0, vb1 = open_bdy_segs[ib_e]
                            if va0 == vb0 or va0 == vb1 or va1 == vb0 or va1 == vb1:
                                continue
                            dbx, dby = q1[0] - q0[0], q1[1] - q0[1]
                            lb = math.hypot(dbx, dby)
                            if lb < 1e-4 * sc:
                                continue
                            if abs((dax * dbx + day * dby) / (la * lb)) < 0.85:
                                continue
                            qx, qy, d_slit = _closest_pt_on_seg2d(mx, my, q0[0], q0[1], q1[0], q1[1])
                            if slit_lo <= d_slit <= slit_hi:
                                gx, gy = 0.5 * (mx + qx), 0.5 * (my + qy)
                                hit_loc, _, _, _ = p_bvh.ray_cast(Vector((gx, gy, z_mean + 0.02 * sc)), dn_v, 0.05 * sc)
                                if hit_loc is None:
                                    slit_pts.append(Vector((gx, gy, z_mean)))
                                    break
                        if len(slit_pts) >= 16:
                            break
                    if len(slit_pts) >= 2:
                        cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(slit_pts)
                        surf_lbl = "CEILING/SOFFIT" if facing < 0 else "FLOOR/SLAB"
                        violations.append(
                            f"OPEN ANNULAR SLIT / CRESCENT HOLE on {surf_lbl} '{ob.name}'[{mat_nm}] at "
                            f"Z={z_mean / sc:.3f}m: {len(slit_pts)} unwelded open-boundary hairline crack/slit "
                            f"samples — rebuild concentric rings on ONE shared angular grid via "
                            f"vflib.arch.add_concentric_ring_floor_bmesh(weld_shared_radii=True)!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="floor-ring-seam-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=len(slit_pts),
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"open annular hairline slit ({len(slit_pts)} samples) on {surf_lbl} at Z={z_mean / sc:.3f}m",
                        )

                patches.append({
                    "ob": ob.name,
                    "isl_id": gi,
                    "mat_idx": mi,
                    "mat_name": mat_nm,
                    "facing": facing,
                    "z": z_mean,
                    "aabb2": (min(xs), min(ys), max(xs), max(ys)),
                    "segs": bdy_segs,
                    "bvh": p_bvh,
                    "zone_id": z_id,
                    "zone_lbl": z_lbl,
                })
        finally:
            bm.free()

    if len(patches) < 2:
        return violations

    reported_pairs: set[tuple[str, str, int, int]] = set()
    for ia in range(len(patches)):
        pa = patches[ia]
        xa0, ya0, xa1, ya1 = pa["aabb2"]
        for ib in range(ia + 1, len(patches)):
            pb = patches[ib]
            if pa["facing"] != pb["facing"]:
                continue
            if abs(pa["z"] - pb["z"]) > z_tol:
                continue
            xb0, yb0, xb1, yb1 = pb["aabb2"]
            pad_xy = max(r_tol, slit_hi)
            if xa1 < xb0 - pad_xy or xb1 < xa0 - pad_xy or ya1 < yb0 - pad_xy or yb1 < ya0 - pad_xy:
                continue
            if len(pa["segs"]) < int(min_ring_edges) and len(pb["segs"]) < int(min_ring_edges):
                continue

            cross_pts: list[Vector] = []
            z_mid = 0.5 * (pa["z"] + pb["z"])
            for s_a0, s_a1 in pa["segs"]:
                ax_lo, ax_hi = min(s_a0[0], s_a1[0]), max(s_a0[0], s_a1[0])
                ay_lo, ay_hi = min(s_a0[1], s_a1[1]), max(s_a0[1], s_a1[1])
                if ax_hi < xb0 or ax_lo > xb1 or ay_hi < yb0 or ay_lo > yb1:
                    continue
                for s_b0, s_b1 in pb["segs"]:
                    hit = _v32_seg2d_proper_cross(s_a0, s_a1, s_b0, s_b1, min_end_clear=r_tol)
                    if hit is not None:
                        cross_pts.append(Vector((hit[0], hit[1], z_mid)))
                        if len(cross_pts) >= 64:
                            break
                if len(cross_pts) >= 64:
                    break

            # Coplanar radial overlap bands (e.g. Ring A r_out=5.53 overlapping Ring B r_in=5.47)
            overlap_pts: list[Vector] = []
            if len(cross_pts) < 2 and pa["bvh"] is not None and pb["bvh"] is not None:
                for src_p, dst_p in ((pa, pb), (pb, pa)):
                    dx0, dy0, dx1, dy1 = dst_p["aabb2"]
                    step = max(1, len(src_p["segs"]) // 64)
                    for seg_i in range(0, len(src_p["segs"]), step):
                        p0, p1 = src_p["segs"][seg_i]
                        mx, my = 0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1])
                        if mx < dx0 or mx > dx1 or my < dy0 or my > dy1:
                            continue
                        hit_loc, _, _, _ = dst_p["bvh"].ray_cast(
                            Vector((mx, my, dst_p["z"] + 0.02 * sc)), dn_v, 0.05 * sc
                        )
                        if hit_loc is not None:
                            if _dist2d_pt_to_segs(mx, my, dst_p["segs"]) > r_tol:
                                overlap_pts.append(Vector((mx, my, z_mid)))
                                if len(overlap_pts) >= 24:
                                    break
                    if len(overlap_pts) >= 24:
                        break

            # Crescent chordal hole / unwelded concentric ring gap detector (`slit_lo <= d_2d <= slit_hi`, empty void!)
            crescent_pts: list[Vector] = []
            if len(cross_pts) < 2 and len(overlap_pts) < 2 and pa["bvh"] is not None and pb["bvh"] is not None:
                for src_p, dst_p in ((pa, pb), (pb, pa)):
                    dx0, dy0, dx1, dy1 = dst_p["aabb2"]
                    step = max(1, len(src_p["segs"]) // 72)
                    for seg_i in range(0, len(src_p["segs"]), step):
                        p0, p1 = src_p["segs"][seg_i]
                        mx, my = 0.5 * (p0[0] + p1[0]), 0.5 * (p0[1] + p1[1])
                        if mx < dx0 - slit_hi or mx > dx1 + slit_hi or my < dy0 - slit_hi or my > dy1 + slit_hi:
                            continue
                        qx, qy, d_gap = _closest_on_segs2d(mx, my, dst_p["segs"])
                        if slit_lo <= d_gap <= slit_hi:
                            gx, gy = 0.5 * (mx + qx), 0.5 * (my + qy)
                            hit_a = pa["bvh"].ray_cast(Vector((gx, gy, pa["z"] + 0.02 * sc)), dn_v, 0.05 * sc)[0]
                            hit_b = pb["bvh"].ray_cast(Vector((gx, gy, pb["z"] + 0.02 * sc)), dn_v, 0.05 * sc)[0]
                            if hit_a is None and hit_b is None:
                                crescent_pts.append(Vector((gx, gy, z_mid)))
                                if len(crescent_pts) >= 24:
                                    break
                    if len(crescent_pts) >= 24:
                        break

            defect_pts = (
                cross_pts if len(cross_pts) >= 2
                else (overlap_pts if len(overlap_pts) >= 2 else (crescent_pts if len(crescent_pts) >= 3 else []))
            )
            if defect_pts:
                pkey = (
                    min(pa["ob"], pb["ob"]),
                    max(pa["ob"], pb["ob"]),
                    int(round(z_mid / max(1e-4, z_tol))),
                    int(pa["facing"]),
                )
                if pkey in reported_pairs:
                    continue
                reported_pairs.add(pkey)
                cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(defect_pts)
                z_lbl = pa["zone_lbl"] if pa["zone_lbl"] != f"{pa['ob']}:untagged" else pb["zone_lbl"]
                z_ids = [z for z in (pa["zone_id"], pb["zone_id"]) if z > 0]
                pair_desc = (
                    f"{pa['ob']}[{pa['mat_name']}] <-> {pb['ob']}[{pb['mat_name']}]"
                    if pa["ob"] != pb["ob"]
                    else f"{pa['ob']}[{pa['mat_name']} <-> {pb['mat_name']}]"
                )
                surf_lbl = "CEILING/SOFFIT" if pa["facing"] < 0 else "FLOOR/SLAB"
                if len(cross_pts) >= 2:
                    kind_desc = f"{len(cross_pts)} proper 2D boundary edge crossings"
                elif len(overlap_pts) >= 2:
                    kind_desc = f"{len(overlap_pts)} coplanar radial ring overlap samples"
                else:
                    kind_desc = f"{len(crescent_pts)} crescent chordal hole / open annular slit samples"
                violations.append(
                    f"CONCENTRIC {surf_lbl} RING SEAM / HOLE DEFECT on {pair_desc} at Z={z_mid / sc:.3f}m: "
                    f"{kind_desc} (mismatched ring segment counts, chordal gap, or radial overlap!) — "
                    f"author concentric slabs/floors/ceilings on ONE shared angular grid via "
                    f"vflib.arch.add_concentric_ring_floor_bmesh(weld_shared_radii=True)!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="floor-ring-seam-audit",
                    severity="error",
                    obj_name=f"{pa['ob']}<->{pb['ob']}" if pa["ob"] != pb["ob"] else pa["ob"],
                    zone=z_lbl,
                    zone_ids=z_ids,
                    count=len(defect_pts),
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail=f"{kind_desc} on {surf_lbl} at Z={z_mid / sc:.3f}m",
                )

    return violations


# Canonical v3.3 alias covering ALL annular slabs, ceilings, soffits, canopies & floors
audit_annular_slab_ring_seams = audit_concentric_floor_ring_seams


def audit_floating_beam_ends(
    objs,
    *,
    min_length_m: float = 0.60,
    min_aspect: float = 4.0,
    max_end_air_gap_m: float = 0.005,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`beam-termination-audit`): Detect floating / unanchored radial & ceiling beam ends (v3.2).

    Verifies that BOTH longitudinal ends of every horizontal architectural ceiling beam, rib, fin, or
    rafter embed into or abut within `<= max_end_air_gap_m` (`5 mm`) of a vertical/angled structural wall,
    bulkhead, or header face (`|n . u_beam| >= 0.35`, NOT merely flat ceiling plaster!) or seat directly
    atop a supporting pier/column. Fix via `vflib.arch.add_anchored_radial_beam_bmesh(...)` (opt-out:
    `ob["vf_allow_cantilever"] = True`).
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    min_len = max(0.20, float(min_length_m)) * sc
    gap_tol = max(0.001, float(max_end_air_gap_m)) * sc

    beam_kw = ("beam", "rib", "rafter", "joist", "coffer", "baffle", "soffit_beam", "ceiling_rib", "pergola")
    container_kw = ("ceil", "soffit", "roof_struct", "canopy_struct")
    skip_kw = (
        "rail", "balustr", "handrail", "guard", "pipe", "lamp", "light", "bulb", "neon",
        "cable", "wire", "rod", "chair", "table", "stool", "bench", "sofa", "cutlery",
        "fork", "knife", "plate", "napkin", "shelf", "rack", "sign", "text", "plaque",
        "counter", "bar", "door", "window", "mullion", "plinth", "baseboard", "curb",
        "botanical", "plant", "tree", "road", "sidewalk", "pavement", "floor", "terrazzo",
    )

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
    ]
    if not meshes:
        return []

    # Build combined world-space structural BVH tagged by `(obj_idx, isl_id)` so each beam excludes ONLY itself!
    all_verts: list[Vector] = []
    all_tris: list[tuple[int, int, int]] = []
    tri_owner: list[tuple[int, int]] = []
    bm_records: list[tuple[int, bpy.types.Object, bmesh.types.BMesh, list[dict]]] = []
    scene_min_z = float("inf")

    try:
        for oi, ob in enumerate(meshes):
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            vert_isl, isls = _connected_islands_data(bm)
            bm_records.append((oi, ob, bm, isls))
            if bm.verts:
                min_oz = min(float(v.co.z) for v in bm.verts)
                if min_oz < scene_min_z:
                    scene_min_z = min_oz
            base = len(all_verts)
            for v in bm.verts:
                all_verts.append(v.co.copy())
            for f in bm.faces:
                if len(f.verts) >= 3:
                    gi = vert_isl[f.verts[0].index]
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        all_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                        tri_owner.append((oi, gi))

        if not all_tris:
            return []
        scene_bvh = BVHTree.FromPolygons(all_verts, all_tris, epsilon=0.0)

        def _ray_other_host(origin: Vector, direction: Vector, max_d: float, self_key: tuple[int, int]):
            """Cast ray skipping triangles belonging to `self_key`, returning `(loc, normal, dist)` or None."""
            cur_o = origin.copy()
            rem = float(max_d)
            for _ in range(16):
                if rem <= 1e-6:
                    return None
                loc, nrm, idx, dist = scene_bvh.ray_cast(cur_o, direction, rem)
                if loc is None or idx is None or dist is None:
                    return None
                if tri_owner[idx] != self_key:
                    return loc, nrm, float((loc - origin).length)
                step = float(dist) + 1e-4 * sc
                cur_o = cur_o + direction * step
                rem -= step
            return None

        violations: list[str] = []
        for oi, ob, bm, isls in bm_records:
            if bool(ob.get("vf_allow_cantilever")):
                continue
            low = ob.name.lower()
            role = _arch_role(ob)
            is_explicit_beam = role in ("beam", "ceiling_beam", "radial_beam", "rib", "rafter", "joist") or any(
                k in low for k in beam_kw
            )
            is_ceil_container = any(k in low for k in container_kw)
            if not is_explicit_beam and not is_ceil_container:
                continue
            if not is_explicit_beam and any(k in low for k in skip_kw):
                continue

            for isl in isls:
                pts = [bm.verts[vi].co for vi in isl["verts"]]
                if len(pts) < 8:
                    continue
                dims = isl["dims"]
                # Skip thin floor/ceiling slabs or curved annular rings (rings have both dx and dy huge)
                if float(dims.z) > 0.65 * sc or float(dims.z) < 0.025 * sc:
                    continue
                if not is_explicit_beam and float(isl["lo"].z) < scene_min_z + 1.20 * sc:
                    continue

                # Principal XY axis via 2D covariance
                u_long, u_lat = _principal_xy_axes(pts)
                c_pt = sum(pts, Vector((0.0, 0.0, 0.0))) / float(len(pts))
                s_vals = [float((p - c_pt).dot(u_long)) for p in pts]
                t_vals = [float((p - c_pt).dot(u_lat)) for p in pts]
                s_min, s_max = min(s_vals), max(s_vals)
                t_min, t_max = min(t_vals), max(t_vals)
                beam_L = s_max - s_min
                beam_W = t_max - t_min
                beam_H = float(dims.z)
                if beam_L < min_len:
                    continue
                if beam_W < 0.025 * sc or beam_W > 0.65 * sc:
                    continue
                if beam_L / max(beam_W, beam_H, 1e-5) < float(min_aspect):
                    continue
                # Ensure beam is truly elongated and NOT a thin curved ring (curved ring has empty interior around center)
                mid_pts = [p for p, sv in zip(pts, s_vals) if abs(sv - 0.5 * (s_min + s_max)) <= 0.15 * beam_L]
                if not mid_pts:
                    continue
                mid_t = [float((p - c_pt).dot(u_lat)) for p in mid_pts]
                if (max(mid_t) - min(mid_t)) > 1.35 * beam_W:
                    continue

                self_key = (oi, isl["id"])
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)

                for end_lbl, end_sgn, s_ext in (("start", -1.0, s_min), ("end", 1.0, s_max)):
                    d_out = u_long * end_sgn
                    end_band = max(0.03 * sc, 0.06 * beam_L)
                    end_pts = [p for p, sv in zip(pts, s_vals) if abs(sv - s_ext) <= end_band]
                    if not end_pts:
                        continue
                    p_end = sum(end_pts, Vector((0.0, 0.0, 0.0))) / float(len(end_pts))
                    # Project exact extreme point along u_long at beam mid-height/mid-width
                    p_tip = c_pt + u_long * s_ext + u_lat * (0.5 * (t_min + t_max))
                    p_tip.z = p_end.z

                    # Probe 1: Structural wall/header/bulkhead intersection (embedded OR abutting within <= gap_tol!)
                    # Start 0.04*sc inside the beam and shoot outward through tip up to tip + gap_tol;
                    # accept ONLY structural faces that are NOT purely horizontal ceiling plaster (`|n.z| < 0.94` or `|n.dot(d_out)| >= 0.35`)!
                    anchored = False
                    back_off = min(0.12 * beam_L, 0.06 * sc)
                    probe_zs = (
                        p_tip.z,
                        float(isl["lo"].z) + 0.25 * beam_H,
                        float(isl["hi"].z) - 0.25 * beam_H,
                    )
                    for pz in probe_zs:
                        p_org = Vector((p_tip.x, p_tip.y, pz)) - d_out * back_off
                        hit = _ray_other_host(p_org, d_out, back_off + gap_tol, self_key)
                        if hit is not None:
                            _hl, hn, _hd = hit
                            if hn is not None and (abs(float(hn.dot(d_out))) >= 0.35 or abs(float(hn.z)) < 0.92):
                                anchored = True
                                break
                        # Also check reverse ray from slightly outside tip inward (catches deeply embedded ends inside thin walls!)
                        p_ext_o = Vector((p_tip.x, p_tip.y, pz)) + d_out * (0.015 * sc)
                        hit_rev = _ray_other_host(p_ext_o, -d_out, back_off + 0.015 * sc, self_key)
                        if hit_rev is not None:
                            _hl, hn, _hd = hit_rev
                            if hn is not None and (abs(float(hn.dot(d_out))) >= 0.35 or abs(float(hn.z)) < 0.92):
                                anchored = True
                                break

                    # Probe 2: Resting cleanly atop a supporting pier/column/corbel directly under the beam end
                    if not anchored:
                        p_dn = Vector((p_tip.x, p_tip.y, float(isl["lo"].z) + 0.015 * sc)) - d_out * min(0.05 * sc, 0.10 * beam_L)
                        hit_dn = _ray_other_host(p_dn, Vector((0.0, 0.0, -1.0)), 0.015 * sc + gap_tol + 0.005 * sc, self_key)
                        if hit_dn is not None and hit_dn[1] is not None and float(hit_dn[1].z) >= 0.70:
                            anchored = True

                    if not anchored:
                        # Measure actual air gap to nearest structural host along d_out (for actionable error report!)
                        hit_far = _ray_other_host(p_tip - d_out * (0.002 * sc), d_out, 1.0 * sc, self_key)
                        gap_desc = (
                            f"{(hit_far[2] - 0.002 * sc) / sc * 1000.0:.1f}mm air gap to host wall"
                            if (hit_far is not None and hit_far[1] is not None and abs(float(hit_far[1].z)) < 0.92)
                            else "terminates in open air (no structural wall/header/column within 1.0m)"
                        )
                        cen_mm = world_pt_to_mm(p_tip)
                        _, bbox_mm = points_world_centroid_and_bbox_mm(end_pts)
                        violations.append(
                            f"FLOATING CEILING BEAM END on '{ob.name}' ({end_lbl} end at "
                            f"({p_tip.x / sc:.3f}, {p_tip.y / sc:.3f}, {p_tip.z / sc:.3f})m): {gap_desc} "
                            f"(max allowed {max_end_air_gap_m * 1000.0:.1f}mm) — anchor BOTH ends >= 15mm into host "
                            f"walls/headers via vflib.arch.add_anchored_radial_beam_bmesh!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="beam-termination-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=1,
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"floating beam {end_lbl} end ({gap_desc})",
                        )
                        break  # Report once per floating beam island to keep diagnostics focused
    finally:
        for _, _, bm, _ in bm_records:
            bm.free()

    return violations


def audit_arch_trim_alignment(
    objs,
    *,
    min_nub_overhang_m: float = 0.001,
    max_nub_overhang_m: float = 0.035,
    min_short_gap_m: float = 0.002,
    max_short_gap_m: float = 0.040,
    min_jamb_slit_m: float = 0.001,
    max_jamb_slit_m: float = 0.035,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`arch-trim-alignment-audit`): Catch protruding trim nubs, short baseboards/cornices & jamb-to-wall daylight slits (v3.3).

    Detects the 3 architectural trim/joinery misalignment defects:
      1. Protruding thin trim nubs/stubs sticking `1–35 mm` past pilasters/corners into open air with no host backing.
      2. Horizontal baseboard/cornice/molding strips stopping `2–40 mm` short of an adjacent vertical pilaster/wall/casing.
      3. Unsealed vertical jamb-to-wall daylight slits (`>= 1.0 mm`) between a door/window/portal frame jamb and adjacent wall/pilaster.
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)

    nub_lo = max(0.0005, float(min_nub_overhang_m)) * sc
    nub_hi = max(nub_lo + 0.002 * sc, float(max_nub_overhang_m) * sc)
    short_lo = max(0.001, float(min_short_gap_m)) * sc
    short_hi = max(short_lo + 0.002 * sc, float(max_short_gap_m) * sc)
    slit_lo = max(0.0008, float(min_jamb_slit_m)) * sc
    slit_hi = max(slit_lo + 0.002 * sc, float(max_jamb_slit_m) * sc)

    skip_obj_kw = (
        "chair", "table", "stool", "sofa", "bench", "banquette", "booth", "dining",
        "cutlery", "fork", "knife", "plate", "napkin", "glass", "lamp", "light", "bulb",
        "neon", "botanical", "plant", "tree", "vehicle", "car", "boat", "wheel", "weapon",
        "rifle", "pistol", "smg", "handguard", "receiver", "barrel", "stock", "magazine",
        "optic", "fish", "creature", "ugc", "hat", "cap", "helmet", "tableware", "barprops",
        "plaque", "sign", "signage", "poster", "screen", "text", "rail", "balustr", "handrail",
        "stair", "tread", "riser", "mullion", "sill", "convector", "grille", "louver",
        "counter", "bar", "turnstile", "speedgate", "kiosk", "desk", "cabinet", "shelf",
        "rack", "pedestal", "display",
    )
    trim_obj_kw = (
        "trim", "cornice", "baseboard", "skirting", "molding", "moulding", "plinth",
        "pilaster", "core", "wall", "wainscot", "dado", "fascia", "casing", "crown",
        "brass", "band", "belt", "frame", "door", "entry", "portal", "column",
    )
    jamb_obj_kw = (
        "jamb", "frame", "door", "portal", "casing", "entry", "opening", "core",
        "pilaster", "wall", "window", "pass", "alcove",
    )

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_ugc_type"))
    ]
    if not meshes:
        return []

    # Build combined structural BVH tracking owner `(oi, isl_id)` and island vertical height `dz`
    all_verts: list[Vector] = []
    all_tris: list[tuple[int, int, int]] = []
    tri_owner: list[tuple[int, int]] = []
    tri_is_leaf: list[bool] = []
    isl_heights: dict[tuple[int, int], float] = {}
    bm_records: list[tuple[int, bpy.types.Object, bmesh.types.BMesh, list[dict]]] = []

    try:
        for oi, ob in enumerate(meshes):
            low = ob.name.lower()
            is_leaf = bool(ob.get("vf_door_leaf")) or str(ob.get("vf_door_role") or "").strip().lower() == "leaf"
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            vert_isl, isls = _connected_islands_data(bm)
            bm_records.append((oi, ob, bm, isls))
            for isl in isls:
                isl_heights[(oi, isl["id"])] = float(isl["dims"].z)
            base = len(all_verts)
            for v in bm.verts:
                all_verts.append(v.co.copy())
            for f in bm.faces:
                if len(f.verts) >= 3:
                    gi = vert_isl[f.verts[0].index]
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        all_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                        tri_owner.append((oi, gi))
                        tri_is_leaf.append(is_leaf)

        if not all_tris:
            return []
        scene_bvh = BVHTree.FromPolygons(all_verts, all_tris, epsilon=0.0)

        def _ray_other(
            origin: Vector,
            direction: Vector,
            max_d: float,
            self_key: tuple[int, int],
            *,
            skip_leaves: bool = True,
            min_host_h: float = 0.0,
        ):
            cur_o = origin.copy()
            rem = float(max_d)
            for _ in range(16):
                if rem <= 1e-6:
                    return None
                loc, nrm, idx, dist = scene_bvh.ray_cast(cur_o, direction, rem)
                if loc is None or idx is None or dist is None:
                    return None
                owner = tri_owner[idx]
                ok_owner = owner != self_key
                if ok_owner and skip_leaves and tri_is_leaf[idx]:
                    ok_owner = False
                if ok_owner and min_host_h > 0.0 and isl_heights.get(owner, 0.0) < min_host_h:
                    ok_owner = False
                if ok_owner:
                    return loc, nrm, float((loc - origin).length), owner
                step = float(dist) + 1e-4 * sc
                cur_o = cur_o + direction * step
                rem -= step
            return None

        violations: list[str] = []
        reported_keys: set[tuple[str, int, int, int]] = set()

        for oi, ob, bm, isls in bm_records:
            if bool(ob.get("vf_allow_trim_overhang")) or bool(ob.get("vf_door_leaf")):
                continue
            low = ob.name.lower()
            role = _arch_role(ob)
            dcls = _infer_detail_class(ob)
            if dcls in ("furniture", "hero_prop", "botanical") and role not in (
                "trim_belt", "baseboard", "cornice", "plinth", "pilaster", "wall_shell",
                "door_frame", "window_frame", "portal_frame", "jamb", "casing",
            ):
                continue
            if any(k in low for k in skip_obj_kw) and role not in (
                "trim_belt", "baseboard", "cornice", "plinth", "pilaster", "wall_shell",
                "door_frame", "window_frame", "portal_frame", "jamb", "casing",
            ):
                continue

            is_trim_cand_ob = role in (
                "trim_belt", "baseboard", "cornice", "molding", "plinth", "pilaster", "wall_shell", "core",
            ) or any(k in low for k in trim_obj_kw)
            is_jamb_cand_ob = (
                bool(ob.get("vf_door_frame"))
                or bool(ob.get("vf_window_role"))
                or role in ("door_frame", "window_frame", "portal_frame", "jamb", "casing", "pilaster", "wall_shell")
                or any(k in low for k in jamb_obj_kw)
            )
            if not is_trim_cand_ob and not is_jamb_cand_ob:
                continue

            # ---- Checks 1 & 2: Horizontal Trim / Cornice / Baseboard End Alignment ----
            if is_trim_cand_ob:
                for isl in isls:
                    dims = isl["dims"]
                    dz = float(dims.z)
                    max_xy = max(float(dims.x), float(dims.y))
                    if not (0.004 * sc <= dz <= 0.16 * sc) or max_xy < 0.12 * sc:
                        continue
                    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                    if len(ifaces) < 6:
                        continue
                    self_key = (oi, isl["id"])
                    z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)

                    # Extract finite horizontal trim end-cap faces (vertical small faces pointing outward along trim!)
                    end_caps: list[tuple[Vector, Vector, float, bmesh.types.BMFace]] = []
                    seen_cap_bins: set[tuple[int, int, int, int]] = set()
                    for f in ifaces:
                        fn = f.normal
                        if fn.length < 0.5 or abs(float(fn.z)) > 0.22:
                            continue
                        d_xy = Vector((float(fn.x), float(fn.y), 0.0))
                        if d_xy.length < 0.5:
                            continue
                        d_xy.normalize()
                        u_lat = Vector((-d_xy.y, d_xy.x, 0.0))
                        fpts = [v.co for v in f.verts]
                        w_cap = max(float(p.dot(u_lat)) for p in fpts) - min(float(p.dot(u_lat)) for p in fpts)
                        h_cap = max(float(p.z) for p in fpts) - min(float(p.z) for p in fpts)
                        if not (0.002 * sc <= w_cap <= 0.14 * sc and 0.003 * sc <= h_cap <= 0.16 * sc):
                            continue
                        fc = f.calc_center_median()
                        # Verify this face is an actual END cap (trim extends >= 0.08m behind `-d_xy`, NOT forward!)
                        iv_pts = [bm.verts[vi].co for vi in isl["verts"]]
                        projs_d = [float((p - fc).dot(d_xy)) for p in iv_pts]
                        if max(projs_d) > 0.015 * sc or min(projs_d) > -0.08 * sc:
                            continue
                        cbin = (
                            int(round(fc.x / (0.02 * sc))),
                            int(round(fc.y / (0.02 * sc))),
                            int(round(fc.z / (0.02 * sc))),
                            int(round(math.atan2(d_xy.y, d_xy.x) * 4.0)),
                        )
                        if cbin in seen_cap_bins:
                            continue
                        seen_cap_bins.add(cbin)
                        end_caps.append((fc, d_xy, w_cap, f))

                    for p_tip, d_out, w_cap, cap_f in end_caps:
                        u_lat = Vector((-d_out.y, d_out.x, 0.0))
                        # Determine which lateral side (`u_in`) is backed by a tall wall/pilaster 4.5cm behind tip
                        back_dist = min(0.045 * sc, max(0.025 * sc, 0.25 * max_xy))
                        p_body = p_tip - d_out * back_dist
                        u_in = None
                        best_bd = float("inf")
                        for cand_u in (u_lat, -u_lat):
                            hit_b = _ray_other(
                                p_body - cand_u * (0.5 * w_cap),
                                cand_u,
                                w_cap + 0.045 * sc,
                                self_key,
                                min_host_h=0.40 * sc,
                            )
                            if hit_b is not None and hit_b[1] is not None and abs(float(hit_b[1].z)) < 0.35:
                                if hit_b[2] < best_bd:
                                    best_bd = hit_b[2]
                                    u_in = cand_u
                        if u_in is None:
                            continue

                        # Check 1: Protruding thin trim nub sticking `1..35mm` past pilaster/wall edge!
                        hit_ahead = _ray_other(p_tip + d_out * (0.0005 * sc), d_out, 0.012 * sc, self_key)
                        if hit_ahead is None:
                            # Test whether tip itself (`2mm` inside tip) still has wall/pilaster backing along `u_in`
                            p_near_tip = p_tip - d_out * (0.0008 * sc)
                            hit_tip_back = _ray_other(
                                p_near_tip - u_in * (0.5 * w_cap),
                                u_in,
                                w_cap + 0.045 * sc,
                                self_key,
                                min_host_h=0.40 * sc,
                            )
                            if hit_tip_back is None:
                                # Also verify no perpendicular return trim meets the tip on either lateral side
                                hit_ret_a = _ray_other(p_near_tip, u_lat, w_cap + 0.015 * sc, self_key)
                                hit_ret_b = _ray_other(p_near_tip, -u_lat, w_cap + 0.015 * sc, self_key)
                                if hit_ret_a is None and hit_ret_b is None:
                                    # March back along `-d_out` to find exact overhang length past host wall edge!
                                    d_ov = None
                                    step_m = 0.0015 * sc
                                    for k_s in range(1, int(math.ceil((nub_hi + 0.010 * sc) / step_m)) + 1):
                                        dk = k_s * step_m
                                        p_q = p_tip - d_out * dk
                                        h_q = _ray_other(
                                            p_q - u_in * (0.5 * w_cap),
                                            u_in,
                                            w_cap + 0.045 * sc,
                                            self_key,
                                            min_host_h=0.40 * sc,
                                        )
                                        if h_q is not None and h_q[1] is not None and abs(float(h_q[1].z)) < 0.35:
                                            d_ov = dk
                                            break
                                    if d_ov is not None and nub_lo <= d_ov <= nub_hi:
                                        rkey = (
                                            "nub",
                                            int(round(p_tip.x / (0.03 * sc))),
                                            int(round(p_tip.y / (0.03 * sc))),
                                            int(round(p_tip.z / (0.03 * sc))),
                                        )
                                        if rkey not in reported_keys:
                                            reported_keys.add(rkey)
                                            cen_mm = world_pt_to_mm(p_tip)
                                            _, bbox_mm = faces_world_centroid_and_bbox_mm([cap_f])
                                            violations.append(
                                                f"PROTRUDING TRIM NUB / OVERHANG on '{ob.name}': thin horizontal "
                                                f"trim sticks out {d_ov / sc * 1000.0:.1f}mm past adjacent pilaster/wall "
                                                f"edge into open air (limit <= {min_nub_overhang_m * 1000.0:.1f}mm) — "
                                                f"terminate trim flush or miter cleanly into pilaster corner!"
                                                + format_zone_tag(z_lbl, cen_mm)
                                            )
                                            emit_diagnostic(
                                                audit="arch-trim-alignment-audit",
                                                severity="error",
                                                obj_name=ob.name,
                                                zone=z_lbl,
                                                zone_ids=[z_id] if z_id > 0 else [],
                                                count=1,
                                                centroid_mm=cen_mm,
                                                bbox_mm=bbox_mm,
                                                detail=f"protruding trim nub {d_ov / sc * 1000.0:.1f}mm past pilaster/wall edge",
                                            )
                                            continue

                        # Check 2: Baseboard / cornice strip stopping short `2..40mm` from adjacent pilaster/wall!
                        hit_short = _ray_other(
                            p_tip + d_out * (0.0005 * sc),
                            d_out,
                            short_hi + 0.004 * sc,
                            self_key,
                            min_host_h=0.40 * sc,
                        )
                        if hit_short is not None and hit_short[1] is not None:
                            _hloc, hn, hdist, h_owner = hit_short
                            gap_m = hdist + 0.0005 * sc
                            if (
                                short_lo <= gap_m <= short_hi
                                and abs(float(hn.z)) < 0.35
                                and float(hn.dot(d_out)) <= -0.45
                            ):
                                rkey = (
                                    "short",
                                    int(round(p_tip.x / (0.03 * sc))),
                                    int(round(p_tip.y / (0.03 * sc))),
                                    int(round(p_tip.z / (0.03 * sc))),
                                )
                                if rkey not in reported_keys:
                                    reported_keys.add(rkey)
                                    cen_mm = world_pt_to_mm(p_tip)
                                    _, bbox_mm = faces_world_centroid_and_bbox_mm([cap_f])
                                    h_ob_nm = bm_records[h_owner[0]][1].name if 0 <= h_owner[0] < len(bm_records) else "wall"
                                    violations.append(
                                        f"SHORT BASEBOARD / CORNICE GAP on '{ob.name}': horizontal trim stops "
                                        f"{gap_m / sc * 1000.0:.1f}mm short of adjacent pilaster/wall '{h_ob_nm}' "
                                        f"(allowed <= {min_short_gap_m * 1000.0:.1f}mm) — extend & flush-join or "
                                        f"tuck cleanly into the pilaster/casing!"
                                        + format_zone_tag(z_lbl, cen_mm)
                                    )
                                    emit_diagnostic(
                                        audit="arch-trim-alignment-audit",
                                        severity="error",
                                        obj_name=ob.name,
                                        zone=z_lbl,
                                        zone_ids=[z_id] if z_id > 0 else [],
                                        count=1,
                                        centroid_mm=cen_mm,
                                        bbox_mm=bbox_mm,
                                        detail=f"trim stops {gap_m / sc * 1000.0:.1f}mm short of '{h_ob_nm}'",
                                    )

            # ---- Check 3: Vertical Jamb-to-Wall Unsealed Daylight Slit (`>= 1.0mm`) ----
            if is_jamb_cand_ob and not bool(ob.get("vf_allow_jamb_gap")):
                for isl in isls:
                    dims = isl["dims"]
                    dz = float(dims.z)
                    min_xy = min(float(dims.x), float(dims.y))
                    max_xy = max(float(dims.x), float(dims.y))
                    is_explicit_frame = bool(ob.get("vf_door_frame")) or role in (
                        "door_frame", "window_frame", "portal_frame", "jamb", "casing",
                    )
                    if dz < 0.70 * sc:
                        continue
                    if not is_explicit_frame and not (0.015 * sc <= min_xy <= 0.30 * sc and max_xy <= 0.45 * sc):
                        continue
                    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                    if len(ifaces) < 6:
                        continue
                    self_key = (oi, isl["id"])
                    z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)

                    # Group tall vertical faces by outward normal direction
                    side_groups: dict[int, list[bmesh.types.BMFace]] = {}
                    for f in ifaces:
                        fn = f.normal
                        if fn.length < 0.5 or abs(float(fn.z)) > 0.20:
                            continue
                        fzs = [float(v.co.z) for v in f.verts]
                        if (max(fzs) - min(fzs)) < 0.35 * sc:
                            continue
                        ang_bin = int(round(math.degrees(math.atan2(fn.y, fn.x)) / 5.0))
                        side_groups.setdefault(ang_bin, []).append(f)

                    for _abin, sfaces in side_groups.items():
                        n_avg = sum((f.normal for f in sfaces), Vector((0.0, 0.0, 0.0)))
                        n_lat = Vector((float(n_avg.x), float(n_avg.y), 0.0))
                        if n_lat.length < 0.5:
                            continue
                        n_lat.normalize()
                        t_thru = Vector((-n_lat.y, n_lat.x, 0.0))
                        s_pts = [v.co for f in sfaces for v in f.verts]
                        z_lo_f = min(float(p.z) for p in s_pts)
                        z_hi_f = max(float(p.z) for p in s_pts)
                        if (z_hi_f - z_lo_f) < 0.50 * sc:
                            continue
                        n_projs = [float(p.dot(n_lat)) for p in s_pts]
                        t_projs = [float(p.dot(t_thru)) for p in s_pts]
                        n_face = max(n_projs)
                        t_lo, t_hi = min(t_projs), max(t_projs)
                        jamb_depth = t_hi - t_lo
                        if jamb_depth < 0.012 * sc or jamb_depth > 0.55 * sc:
                            continue
                        t_mid = 0.5 * (t_lo + t_hi)

                        slit_samples: list[tuple[float, Vector, str]] = []
                        for frac_z in (0.20, 0.35, 0.50, 0.65, 0.80):
                            zq = z_lo_f + frac_z * (z_hi_f - z_lo_f)
                            p_side = n_lat * n_face + t_thru * t_mid + Vector((0.0, 0.0, zq))
                            hit_w = _ray_other(
                                p_side + n_lat * (0.0004 * sc),
                                n_lat,
                                slit_hi,
                                self_key,
                                min_host_h=0.70 * sc,
                            )
                            if hit_w is None or hit_w[1] is None:
                                continue
                            _hl, hnw, hdist, h_own = hit_w
                            d_gap = hdist + 0.0004 * sc
                            if not (slit_lo <= d_gap <= slit_hi):
                                continue
                            if abs(float(hnw.z)) > 0.25 or float(hnw.dot(n_lat)) > -0.70:
                                continue
                            # Check if daylight passes straight through the gap midpoint along `±t_thru`!
                            p_gap = p_side + n_lat * (0.5 * d_gap)
                            seal_dist = max(0.06 * sc, jamb_depth * 0.90)
                            hit_f = scene_bvh.ray_cast(p_gap, t_thru, seal_dist)[0]
                            hit_b = scene_bvh.ray_cast(p_gap, -t_thru, seal_dist)[0]
                            if hit_f is None and hit_b is None:
                                h_nm = bm_records[h_own[0]][1].name if 0 <= h_own[0] < len(bm_records) else "wall"
                                slit_samples.append((d_gap, p_gap, h_nm))

                        if len(slit_samples) >= 2:
                            avg_gap = sum(s[0] for s in slit_samples) / len(slit_samples)
                            mid_pt = slit_samples[len(slit_samples) // 2][1]
                            h_nm = slit_samples[0][2]
                            rkey = (
                                "jamb_slit",
                                int(round(mid_pt.x / (0.05 * sc))),
                                int(round(mid_pt.y / (0.05 * sc))),
                                int(round(mid_pt.z / (0.20 * sc))),
                            )
                            if rkey not in reported_keys:
                                reported_keys.add(rkey)
                                cen_mm, bbox_mm = points_world_centroid_and_bbox_mm([s[1] for s in slit_samples])
                                violations.append(
                                    f"JAMB-TO-WALL DAYLIGHT SLIT on '{ob.name}' <-> '{h_nm}': unsealed vertical "
                                    f"gap of {avg_gap / sc * 1000.0:.1f}mm ({len(slit_samples)}/5 height samples "
                                    f"pass daylight straight through — limit < {min_jamb_slit_m * 1000.0:.1f}mm) — "
                                    f"seat jamb/casing flush or embed >= 8mm into adjacent wall/pilaster!"
                                    + format_zone_tag(z_lbl, cen_mm)
                                )
                                emit_diagnostic(
                                    audit="arch-trim-alignment-audit",
                                    severity="error",
                                    obj_name=f"{ob.name}<->{h_nm}" if ob.name != h_nm else ob.name,
                                    zone=z_lbl,
                                    zone_ids=[z_id] if z_id > 0 else [],
                                    count=len(slit_samples),
                                    centroid_mm=cen_mm,
                                    bbox_mm=bbox_mm,
                                    detail=f"unsealed jamb-to-wall daylight slit {avg_gap / sc * 1000.0:.1f}mm",
                                )
    finally:
        for _, _, bm, _ in bm_records:
            bm.free()

    return violations
