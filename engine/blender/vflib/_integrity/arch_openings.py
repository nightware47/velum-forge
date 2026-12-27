"""Door, window, glazing & interior window-obstruction audits (`vflib._integrity.arch_openings`)."""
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


def audit_door_openings(objs, wall_objs=None, tol: float = 0.006) -> list[str]:
    """Audit hinged door assemblies & wall openings (front, side, AND rear):
    1. 3D Opening-Frame-Leaf alignment:
       - Frame center vs `vf_opening_center` metadata AND actual wall shell cutout void (probed at
         exterior, mid-wall, AND interior depth slices to catch both offsets and diagonal jamb skews)
         must agree within `<= 6 mm` horizontally and vertically.
       - Frame outer width must cover `>= 100%` of the wall cutout width (0 exposed bare stucco gaps).
       - Wall shell must not protrude inside the clear door jamb opening.
       - Door leaf clear gap to inner frame jamb must be `<= 10 mm` per side (`<= 6 mm` center gap for double doors).
    2. Raycasts through every tagged/separate door leaf verifying clear interior passage through walls
       (catches 'backdoors that go nowhere' pasted onto unbroken solid walls).
    3. Verifies hinge-edge Object Origin on usable door leaves.
    4. Also catches legacy unseparated door slabs pasted onto solid walls inside `wall_objs` and
       merged double-door stiles with `> tol` see-through center gaps inside glazing meshes.
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    door_excl = (
        "baydoor", "bay_door", "garage", "frame", "jamb", "trim", "track", "opener",
        "motor", "handle", "knob", "threshold", "stoop", "hood", "canopy", "mat",
        "sign", "light", "bulb", "glazing", "glass", "curtain", "mechanics",
    )

    door_objs: list[bpy.types.Object] = []
    frame_objs: list[bpy.types.Object] = []
    for ob in meshes:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        low = ob.name.lower()
        if (
            d_role == "leaf_glass"
            or bool(ob.get("vf_door_leaf_glass"))
            or bool(ob.get("vf_door_hardware"))
            or str(ob.get("sc_role") or "").strip().lower() == "glass"
        ):
            continue
        if d_role == "frame" or bool(ob.get("vf_door_frame")) or (
            "door" in low and "frame" in low and not any(k in low for k in ("baydoor", "bay_door", "garage"))
        ):
            frame_objs.append(ob)
            continue
        if d_role == "leaf" or bool(ob.get("vf_door_leaf")):
            door_objs.append(ob)
            continue
        if "door" in low and not any(k in low for k in door_excl):
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
            dx = max(c.x for c in corners) - min(c.x for c in corners)
            dy = max(c.y for c in corners) - min(c.y for c in corners)
            dz = max(c.z for c in corners) - min(c.z for c in corners)
            if 1.50 <= dz <= 3.20 and 0.45 <= max(dx, dy) <= 1.80 and min(dx, dy) <= 0.35:
                door_objs.append(ob)

    door_and_frame_set = set(door_objs) | set(frame_objs)
    if wall_objs is not None:
        wall_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in door_and_frame_set]
    else:
        wall_cands = [o for o in meshes if o not in door_and_frame_set and _is_wall_shell_candidate(o)]

    # Build combined world-space wall BVH (for door passage & 3-depth cutout raycasts)
    w_verts: list[Vector] = []
    w_tris: list[tuple[int, int, int]] = []
    w_tri_owner: list[str] = []
    wall_bms: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict]]] = {}

    for wob in wall_cands:
        bm = _world_bmesh(wob, dg=dg, evaluated=True)
        _, isls = _connected_islands_data(bm)
        wall_bms[wob] = (bm, isls)
        base = len(w_verts)
        w_verts.extend(v.co.copy() for v in bm.verts)
        for f in bm.faces:
            if len(f.verts) >= 3:
                v0 = base + f.verts[0].index
                for k in range(1, len(f.verts) - 1):
                    w_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                    w_tri_owner.append(wob.name)

    wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0) if w_tris else None

    # ---- 1. Audit tagged / separate door leaf objects ----
    leaf_records = []
    try:
        for ob in door_objs:
            bm_d = _world_bmesh(ob, dg=dg, evaluated=True)
            try:
                pts = [v.co.copy() for v in bm_d.verts]
            finally:
                bm_d.free()
            if len(pts) < 4:
                continue

            u_meta = _parse_vec3_prop(ob.get("vf_opening_u_axis"))
            n_meta = _parse_vec3_prop(ob.get("vf_opening_normal"))
            if u_meta is not None and u_meta.length > 0.5:
                u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                if n_meta is not None and n_meta.length > 0.5:
                    n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                else:
                    n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
            else:
                u_dir, n_dir = _principal_xy_axes(pts)
            us = [p.dot(u_dir) for p in pts]
            ds = [p.dot(n_dir) for p in pts]
            zs = [p.z for p in pts]
            u0, u1 = min(us), max(us)
            d0, d1 = min(ds), max(ds)
            z0, z1 = min(zs), max(zs)
            w = u1 - u0
            t = d1 - d0
            h = z1 - z0
            center = u_dir * (0.5 * (u0 + u1)) + n_dir * (0.5 * (d0 + d1)) + Vector((0.0, 0.0, 0.5 * (z0 + z1)))

            # (a) Hinge-edge origin verification
            orig = ob.matrix_world.translation
            u_orig = orig.dot(u_dir)
            d_orig = orig.dot(n_dir)
            edge_dist = min(abs(u_orig - u0), abs(u_orig - u1))
            plane_dist = abs(d_orig - 0.5 * (d0 + d1))
            z_ok = (z0 - 0.15) <= orig.z <= (z1 + 0.15)
            if edge_dist > max(0.08, 0.15 * w) or plane_dist > max(0.12, t + 0.06) or not z_ok:
                violations.append(
                    f"{ob.name}: usable door leaf origin is not at vertical hinge edge "
                    f"(edge_offset={edge_dist:.3f}m, plane_offset={plane_dist:.3f}m, "
                    f"origin={[round(c, 3) for c in orig]})"
                )

            # (b) Clear through-wall passage raycast (3x2 interior probe grid)
            if wall_bvh is not None and w > 0.2 and h > 0.5:
                blocked = 0
                blocking_wall = ""
                probe_total = 0
                for uf in (-0.25, 0.0, 0.25):
                    for zf in (0.35, 0.65):
                        probe_total += 1
                        p_mid = (
                            u_dir * (0.5 * (u0 + u1) + uf * w)
                            + n_dir * (0.5 * (d0 + d1))
                            + Vector((0.0, 0.0, z0 + zf * h))
                        )
                        ray_start = p_mid - n_dir * 0.65
                        rem = 1.30
                        hit_solid = False
                        cur = ray_start.copy()
                        for _ in range(8):
                            loc, hit_n, ti, dist = wall_bvh.ray_cast(cur, n_dir, rem)
                            if loc is None or ti is None:
                                break
                            if hit_n is not None and abs(hit_n.dot(n_dir)) > 0.65:
                                hit_solid = True
                                blocking_wall = w_tri_owner[ti]
                                break
                            step = dist + 1e-4
                            rem -= step
                            if rem <= 1e-4:
                                break
                            cur = loc + n_dir * 1e-4
                        if hit_solid:
                            blocked += 1
                if blocked >= max(3, probe_total // 2):
                    violations.append(
                        f"{ob.name}: solid wall '{blocking_wall}' blocks door passage "
                        f"('backdoor that goes nowhere' — {blocked}/{probe_total} center rays hit wall within +-0.65m)"
                    )

            leaf_records.append(
                {
                    "ob": ob,
                    "pts": pts,
                    "center": center,
                    "u_dir": u_dir,
                    "n_dir": n_dir,
                    "u0": u0,
                    "u1": u1,
                    "d0": d0,
                    "d1": d1,
                    "z0": z0,
                    "z1": z1,
                    "h": h,
                    "lo": Vector((min(p.x for p in pts), min(p.y for p in pts), z0)),
                    "hi": Vector((max(p.x for p in pts), max(p.y for p in pts), z1)),
                }
            )

        # (c) Double-door center meeting gap check (`<= tol`, default 6 mm)
        double_tol = min(float(tol), 0.006)
        for i in range(len(leaf_records)):
            ri = leaf_records[i]
            for j in range(i + 1, len(leaf_records)):
                rj = leaf_records[j]
                if abs(ri["n_dir"].dot(rj["n_dir"])) < 0.95:
                    continue
                if abs((rj["center"] - ri["center"]).dot(ri["n_dir"])) > 0.15:
                    continue
                z_ov = min(ri["z1"], rj["z1"]) - max(ri["z0"], rj["z0"])
                if z_ov < 0.70 * min(ri["h"], rj["h"]):
                    continue
                u_ref = ri["u_dir"]
                ua0 = min(p.dot(u_ref) for p in ri["pts"])
                ua1 = max(p.dot(u_ref) for p in ri["pts"])
                ub0 = min(p.dot(u_ref) for p in rj["pts"])
                ub1 = max(p.dot(u_ref) for p in rj["pts"])
                gap = max(ub0 - ua1, ua0 - ub1)
                if double_tol < gap < 0.25:
                    violations.append(
                        f"{ri['ob'].name} <-> {rj['ob'].name}: double-door center meeting gap is "
                        f"{gap * 1000.0:.1f} mm (> {double_tol * 1000.0:.1f} mm max)"
                    )

        # (d) 3D Door-Opening-Frame-Leaf Alignment Audit (ALL hinged doors: front, side, AND rear!)
        def _door_key(ob: bpy.types.Object) -> str:
            for k in ("vf_door_id", "vf_opening_id", "vf_opening_name"):
                v = str(ob.get(k) or "").strip()
                if v:
                    return v
            n = ob.name
            for suf in ("_Frame", "_Leaf_L", "_Leaf_R", "_Leaf"):
                if n.endswith(suf):
                    return n[:-len(suf)]
            return n

        frame_records: list[dict] = []
        for fob in frame_objs:
            bm_f = _world_bmesh(fob, dg=dg, evaluated=True)
            try:
                f_pts = [v.co.copy() for v in bm_f.verts]
                bvh_f = BVHTree.FromBMesh(bm_f) if len(bm_f.faces) > 0 else None
            finally:
                bm_f.free()
            if len(f_pts) < 8:
                continue

            fkey = _door_key(fob)
            f_lo = Vector((min(p.x for p in f_pts), min(p.y for p in f_pts), min(p.z for p in f_pts)))
            f_hi = Vector((max(p.x for p in f_pts), max(p.y for p in f_pts), max(p.z for p in f_pts)))

            matched_leaves = [
                lr for lr in leaf_records
                if _door_key(lr["ob"]) == fkey
                or _aabb_overlap(f_lo, f_hi, lr["lo"], lr["hi"], margin=0.25)
            ]

            u_meta = _parse_vec3_prop(fob.get("vf_opening_u_axis"))
            n_meta = _parse_vec3_prop(fob.get("vf_opening_normal"))
            if u_meta is None and matched_leaves:
                u_meta = _parse_vec3_prop(matched_leaves[0]["ob"].get("vf_opening_u_axis"))
                n_meta = _parse_vec3_prop(matched_leaves[0]["ob"].get("vf_opening_normal"))

            if u_meta is not None and u_meta.length > 0.5:
                u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                if n_meta is not None and n_meta.length > 0.5:
                    n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                else:
                    n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
            elif matched_leaves:
                u_dir = matched_leaves[0]["u_dir"]
                n_dir = matched_leaves[0]["n_dir"]
            else:
                u_dir, n_dir = _principal_xy_axes(f_pts)

            fus = [p.dot(u_dir) for p in f_pts]
            fns = [p.dot(n_dir) for p in f_pts]
            fzs = [p.z for p in f_pts]
            fu0, fu1 = min(fus), max(fus)
            fn0, fn1 = min(fns), max(fns)
            fz0, fz1 = min(fzs), max(fzs)
            fw = fu1 - fu0
            fd = fn1 - fn0
            fh = fz1 - fz0
            fu_c = 0.5 * (fu0 + fu1)
            fn_c = 0.5 * (fn0 + fn1)
            fz_c = 0.5 * (fz0 + fz1)
            frame_records.append(
                {
                    "ob": fob,
                    "u_dir": u_dir,
                    "n_dir": n_dir,
                    "fu0": fu0,
                    "fu1": fu1,
                    "fn0": fn0,
                    "fn1": fn1,
                    "fz0": fz0,
                    "fz1": fz1,
                }
            )

            # Inner clear jamb span via exact horizontal BVH raycasts on `frame_ob` at the leaf's depth plane!
            # Works on all frame meshes even when vertical jambs have no mid-height loop cuts.
            probe_d = (
                0.5 * (min(lr["d0"] for lr in matched_leaves) + max(lr["d1"] for lr in matched_leaves))
                if matched_leaves
                else fn_c
            )
            inner_u0 = None
            inner_u1 = None
            inner_z1 = None
            if bvh_f is not None:
                l_hits = []
                r_hits = []
                t_hits = []
                for zf in (0.35, 0.50, 0.65):
                    for d_try in (probe_d, fn_c):
                        org_f = u_dir * fu_c + n_dir * d_try + Vector((0.0, 0.0, fz0 + zf * fh))
                        loc_l, _, _, _ = bvh_f.ray_cast(org_f, -u_dir, fw)
                        loc_r, _, _, _ = bvh_f.ray_cast(org_f, u_dir, fw)
                        if loc_l is not None:
                            l_hits.append(loc_l.dot(u_dir))
                        if loc_r is not None:
                            r_hits.append(loc_r.dot(u_dir))
                if l_hits:
                    inner_u0 = max(l_hits)
                if r_hits:
                    inner_u1 = min(r_hits)
                for d_try in (probe_d, fn_c):
                    org_t = u_dir * fu_c + n_dir * d_try + Vector((0.0, 0.0, fz_c))
                    loc_t, _, _, _ = bvh_f.ray_cast(org_t, Vector((0.0, 0.0, 1.0)), fh)
                    if loc_t is not None:
                        t_hits.append(loc_t.z)
                if t_hits:
                    inner_z1 = min(t_hits)
            if inner_u0 is None or inner_u1 is None:
                mid_f_pts = [p for p in f_pts if (fz0 + 0.25 * fh) <= p.z <= (fz0 + 0.75 * fh)]
                left_jamb_us = [p.dot(u_dir) for p in mid_f_pts if p.dot(u_dir) < fu_c]
                right_jamb_us = [p.dot(u_dir) for p in mid_f_pts if p.dot(u_dir) > fu_c]
                inner_u0 = max(left_jamb_us) if left_jamb_us else fu0 + 0.05
                inner_u1 = min(right_jamb_us) if right_jamb_us else fu1 - 0.05

            # (d1) Check tagged OpeningRecord metadata if present
            oc_vec = _parse_vec3_prop(fob.get("vf_opening_center"))
            if oc_vec is None and matched_leaves:
                oc_vec = _parse_vec3_prop(matched_leaves[0]["ob"].get("vf_opening_center"))
            ow_raw = fob.get("vf_opening_width")
            if ow_raw is None and matched_leaves:
                ow_raw = matched_leaves[0]["ob"].get("vf_opening_width")
            oh_raw = fob.get("vf_opening_height")
            if oh_raw is None and matched_leaves:
                oh_raw = matched_leaves[0]["ob"].get("vf_opening_height")

            if oc_vec is not None:
                oc_u = oc_vec.dot(u_dir)
                du_meta = abs(fu_c - oc_u)
                if du_meta > 0.006:
                    violations.append(
                        f"{fob.name}: frame horizontal center offset from vf_opening_center by "
                        f"{du_meta * 1000.0:.1f} mm (> 6.0 mm max)"
                    )
                if oh_raw is not None:
                    # Expected opening vertical center vs frame vertical center
                    # (allow casing overhang at top only up to 45mm when checking center vs opening)
                    oh_f = float(oh_raw)
                    exp_z0 = oc_vec.z - 0.5 * oh_f
                    exp_z1 = oc_vec.z + 0.5 * oh_f
                    if fz0 > exp_z0 + 0.006:
                        violations.append(
                            f"{fob.name}: frame sill lifted {(fz0 - exp_z0) * 1000.0:.1f} mm above opening sill (> 6.0 mm max)"
                        )
                    if fz1 < exp_z1 - 0.002:
                        violations.append(
                            f"{fob.name}: frame header leaves {(exp_z1 - fz1) * 1000.0:.1f} mm exposed gap below opening top"
                        )
                else:
                    dz_meta = abs(fz_c - oc_vec.z)
                    if dz_meta > 0.060:
                        violations.append(
                            f"{fob.name}: frame vertical center offset from vf_opening_center by "
                            f"{dz_meta * 1000.0:.1f} mm"
                        )
            if ow_raw is not None:
                ow_f = float(ow_raw)
                if fw < ow_f - 0.001:
                    violations.append(
                        f"{fob.name}: frame outer width ({fw:.4f}m) < wall opening width ({ow_f:.4f}m) — "
                        f"leaves {(ow_f - fw) * 1000.0:.1f} mm exposed bare wall cutout gap"
                    )

            # (d2) Check ACTUAL wall cutout void via 3-depth-slice raycast (exterior, center, interior!)
            # Catches offset frames, undersized frames, AND diagonally skewed wall cutouts (screenshots #1,#4,#5,#6)!
            if wall_bvh is not None and fw > 0.40 and fh > 1.20:
                wt_raw = fob.get("vf_wall_thickness")
                if wt_raw is not None and float(wt_raw) > 0.05:
                    wt_half = 0.5 * float(wt_raw)
                    d_slices = [
                        ("face_neg", fn_c - max(wt_half - 0.025, 0.02)),
                        ("mid_wall", fn_c),
                        ("face_pos", fn_c + max(wt_half - 0.025, 0.02)),
                    ]
                else:
                    half_d = max(0.02, 0.5 * fd - 0.035)
                    d_slices = [
                        ("face_neg", fn_c - half_d),
                        ("mid_wall", fn_c),
                        ("face_pos", fn_c + half_d),
                    ]

                slice_cutouts: list[tuple[str, float, float]] = []
                max_center_err = 0.0
                worst_center_info = None
                max_exposed_gap = 0.0
                worst_exposed_info = None
                max_wall_intrusion = 0.0
                worst_intrusion_info = None

                probe_z = fz0 + 0.50 * fh
                max_ray = max(fw * 1.5, 2.2)

                def _cast_jamb(origin_pt, direction_vec):
                    cur = origin_pt.copy()
                    rem = max_ray
                    for _ in range(6):
                        loc, hit_n, ti, dist = wall_bvh.ray_cast(cur, direction_vec, rem)
                        if loc is None or ti is None:
                            return None
                        # Ignore horizontal floor/ceiling hits; keep vertical jamb hits
                        if hit_n is not None and abs(hit_n.z) < 0.45:
                            return loc.dot(u_dir)
                        step = dist + 1e-4
                        rem -= step
                        if rem <= 1e-4:
                            break
                        cur = loc + direction_vec * 1e-4
                    return None

                for sl_lbl, d_val in d_slices:
                    p_org = u_dir * fu_c + n_dir * d_val + Vector((0.0, 0.0, probe_z))
                    cu0 = _cast_jamb(p_org, -u_dir)
                    cu1 = _cast_jamb(p_org, u_dir)
                    if cu0 is None or cu1 is None:
                        continue
                    cw = cu1 - cu0
                    # Validate this is an actual wall cutout around this door (not a distant perpendicular room wall)
                    if not (0.55 * fw <= cw <= fw + 0.65):
                        continue
                    slice_cutouts.append((sl_lbl, cu0, cu1))
                    cut_uc = 0.5 * (cu0 + cu1)
                    c_err = abs(fu_c - cut_uc)
                    if c_err > max_center_err:
                        max_center_err = c_err
                        worst_center_info = (sl_lbl, cu0, cu1, cut_uc)
                    exp_gap = max(fu0 - cu0, cu1 - fu1)
                    if exp_gap > max_exposed_gap:
                        max_exposed_gap = exp_gap
                        worst_exposed_info = (sl_lbl, cu0, cu1)
                    intr = max(cu0 - inner_u0, inner_u1 - cu1)
                    if intr > max_wall_intrusion:
                        max_wall_intrusion = intr
                        worst_intrusion_info = (sl_lbl, cu0, cu1)

                if worst_center_info is not None and max_center_err > 0.006:
                    sl_lbl, cu0, cu1, cut_uc = worst_center_info
                    violations.append(
                        f"{fob.name}: door frame misaligned from wall cutout center by "
                        f"{max_center_err * 1000.0:.1f} mm at {sl_lbl} (> 6.0 mm max; "
                        f"frame_u=[{fu0:.3f},{fu1:.3f}] vs cutout=[{cu0:.3f},{cu1:.3f}])"
                    )
                if worst_exposed_info is not None and max_exposed_gap > 0.002:
                    sl_lbl, cu0, cu1 = worst_exposed_info
                    violations.append(
                        f"{fob.name}: exposed bare wall cutout gap beside door frame "
                        f"({max_exposed_gap * 1000.0:.1f} mm uncovered at {sl_lbl}; "
                        f"frame_u=[{fu0:.3f},{fu1:.3f}] must cover >= 100% of cutout [{cu0:.3f},{cu1:.3f}])"
                    )
                if worst_intrusion_info is not None and max_wall_intrusion > 0.008:
                    sl_lbl, cu0, cu1 = worst_intrusion_info
                    violations.append(
                        f"{fob.name}: solid wall shell intrudes {max_wall_intrusion * 1000.0:.1f} mm inside "
                        f"door jamb opening at {sl_lbl} (inner_jamb=[{inner_u0:.3f},{inner_u1:.3f}] vs cutout=[{cu0:.3f},{cu1:.3f}])"
                    )
                if len(slice_cutouts) >= 2:
                    skew_l = max(c[1] for c in slice_cutouts) - min(c[1] for c in slice_cutouts)
                    skew_r = max(c[2] for c in slice_cutouts) - min(c[2] for c in slice_cutouts)
                    skew = max(skew_l, skew_r)
                    if skew > 0.008:
                        violations.append(
                            f"{fob.name}: diagonally skewed wall cutout jambs across wall thickness "
                            f"(exterior vs interior offset={skew * 1000.0:.1f} mm > 8.0 mm max)"
                        )

            # (d3) Door Leaf clear gap to inner frame jamb (`<= 10 mm` per side!)
            if matched_leaves and inner_u1 > inner_u0 + 0.30:
                leaf_us_all = [p.dot(u_dir) for lr in matched_leaves for p in lr["pts"]]
                lu0, lu1 = min(leaf_us_all), max(leaf_us_all)
                gap_l = lu0 - inner_u0
                gap_r = inner_u1 - lu1
                max_jamb_gap = max(gap_l, gap_r)
                if max_jamb_gap > 0.010:
                    side_lbl = "left" if gap_l >= gap_r else "right"
                    violations.append(
                        f"{fob.name}: wide gap ({max_jamb_gap * 1000.0:.1f} mm > 10.0 mm max) between "
                        f"door leaf and {side_lbl} inner frame jamb "
                        f"(leaf_u=[{lu0:.3f},{lu1:.3f}] vs inner_jamb=[{inner_u0:.3f},{inner_u1:.3f}])"
                    )
                # Also verify top gap to inner header (`<= 14 mm`)
                if inner_z1 is None:
                    header_pts = [p.z for p in f_pts if p.z > fz1 - 0.14 and (inner_u0 + 0.05) <= p.dot(u_dir) <= (inner_u1 - 0.05)]
                    inner_z1 = min(header_pts) if header_pts else None
                if inner_z1 is not None:
                    leaf_z1 = max(lr["z1"] for lr in matched_leaves)
                    gap_top = inner_z1 - leaf_z1
                    if gap_top > 0.014:
                        violations.append(
                            f"{fob.name}: wide gap ({gap_top * 1000.0:.1f} mm > 14.0 mm max) between "
                            f"door leaf top and frame header"
                        )

        # ---- 2. Legacy merged door slabs pasted onto unbroken solid walls inside `wall_cands` ----
        # Collect large solid wall slab islands across wall_cands for backing checks
        big_wall_slabs = []
        for wob, (bm, isls) in wall_bms.items():
            for isl in isls:
                d = isl["dims"]
                if max(d.x, d.y) >= 2.0 and d.z >= 2.2:
                    bvh_i = _bvh_from_island(bm, isl["faces"])
                    if bvh_i is not None:
                        big_wall_slabs.append((wob, isl, bvh_i))

        reported_backdoors: list[tuple[str, float, float]] = []
        for wob, (bm, isls) in wall_bms.items():
            if len(isls) <= 1:
                continue
            wall_min_z = min(isl["lo"].z for isl in isls)
            for isl in isls:
                d = isl["dims"]
                w_span = max(d.x, d.y)
                t_span = min(d.x, d.y)
                if not (1.75 <= d.z <= 2.55 and 0.65 <= w_span <= 1.35 and 0.015 <= t_span <= 0.12):
                    continue
                if isl["lo"].z > wall_min_z + 0.65:
                    continue
                c = isl["center"]
                # Skip if already inside a separate tagged door object or already reported within 0.6m
                if any(_aabb_overlap(c, c, lr["lo"], lr["hi"], margin=0.05) for lr in leaf_records):
                    continue
                if any(rw == wob.name and math.hypot(c.x - rx, c.y - ry) < 0.60 for rw, rx, ry in reported_backdoors):
                    continue
                n_dir = Vector((1.0, 0.0, 0.0)) if d.x < d.y else Vector((0.0, 1.0, 0.0))
                u_dir = Vector((0.0, 1.0, 0.0)) if d.x < d.y else Vector((1.0, 0.0, 0.0))

                # Raycast through the door slab center along +-n_dir against large solid wall slabs
                hit_solid_wall = None
                for sw_ob, sw_isl, sw_bvh in big_wall_slabs:
                    if sw_ob == wob and sw_isl["id"] == isl["id"]:
                        continue
                    # Backing wall must span strictly past both width edges & above the door top
                    sw_u0 = min(sw_isl["lo"].dot(u_dir), sw_isl["hi"].dot(u_dir))
                    sw_u1 = max(sw_isl["lo"].dot(u_dir), sw_isl["hi"].dot(u_dir))
                    du0 = min(isl["lo"].dot(u_dir), isl["hi"].dot(u_dir))
                    du1 = max(isl["lo"].dot(u_dir), isl["hi"].dot(u_dir))
                    if sw_u0 > du0 - 0.25 or sw_u1 < du1 + 0.25 or sw_isl["hi"].z < isl["hi"].z + 0.20:
                        continue
                    hits = 0
                    for zf in (0.35, 0.50, 0.65):
                        probe = Vector((c.x, c.y, isl["lo"].z + zf * d.z))
                        for sign in (1.0, -1.0):
                            rd = n_dir * sign
                            loc, hit_n, _, dist = sw_bvh.ray_cast(probe - rd * 0.05, rd, 0.55)
                            if loc is not None and hit_n is not None and abs(hit_n.dot(n_dir)) > 0.80:
                                hits += 1
                                break
                    if hits >= 2:
                        hit_solid_wall = sw_ob.name
                        break
                if hit_solid_wall is not None:
                    reported_backdoors.append((wob.name, c.x, c.y))
                    violations.append(
                        f"{wob.name}: merged door slab at ({c.x:.2f}, {c.y:.2f}, {c.z:.2f}) "
                        f"({w_span:.2f}x{d.z:.2f}m) pasted onto unbroken solid wall '{hit_solid_wall}' "
                        f"('backdoor that goes nowhere' — cut opening via WallShellBuilder.add_opening "
                        f"and separate usable door leaf via vflib.doors)"
                    )

        # ---- 3. Legacy merged glazed double entry doors & >tol center gaps inside glazing meshes ----
        glazing_objs = [
            o for o in meshes
            if o not in door_and_frame_set
            and (
                str(o.get("vf_detail_class") or "").lower() == "glazing"
                or any(k in o.name.lower() for k in ("glaz", "storefront", "curtain"))
            )
        ]
        for gob in glazing_objs:
            bm_g = _world_bmesh(gob, dg=dg, evaluated=True)
            try:
                _, g_isls = _connected_islands_data(bm_g)
                if len(g_isls) < 2:
                    continue
                g_min_z = min(isl["lo"].z for isl in g_isls)
                stiles = [
                    isl for isl in g_isls
                    if 1.85 <= isl["dims"].z <= 2.75
                    and isl["lo"].z <= g_min_z + 0.35
                    and 0.025 <= isl["dims"].x <= 0.14
                    and 0.025 <= isl["dims"].y <= 0.14
                ]
                if len(stiles) < 2:
                    continue
                bvh_g = BVHTree.FromBMesh(bm_g)
                reported_gaps: set[tuple[int, int]] = set()
                for i in range(len(stiles)):
                    sa = stiles[i]
                    for j in range(i + 1, len(stiles)):
                        sb = stiles[j]
                        if abs(sa["lo"].z - sb["lo"].z) > 0.03 or abs(sa["hi"].z - sb["hi"].z) > 0.03:
                            continue
                        if abs(sa["dims"].x - sb["dims"].x) > 0.025 or abs(sa["dims"].y - sb["dims"].y) > 0.025:
                            continue
                        gap = None
                        gap_mid = None
                        if abs(sa["center"].y - sb["center"].y) < 0.025:
                            g_val = max(sb["lo"].x - sa["hi"].x, sa["lo"].x - sb["hi"].x)
                            if tol < g_val < 0.10:
                                gap = g_val
                                gx = 0.5 * (min(sa["hi"].x, sb["hi"].x) + max(sa["lo"].x, sb["lo"].x))
                                gap_mid = Vector((gx, 0.5 * (sa["center"].y + sb["center"].y), 0.5 * (sa["center"].z + sb["center"].z)))
                        elif abs(sa["center"].x - sb["center"].x) < 0.025:
                            g_val = max(sb["lo"].y - sa["hi"].y, sa["lo"].y - sb["hi"].y)
                            if tol < g_val < 0.10:
                                gap = g_val
                                gy = 0.5 * (min(sa["hi"].y, sb["hi"].y) + max(sa["lo"].y, sb["lo"].y))
                                gap_mid = Vector((0.5 * (sa["center"].x + sb["center"].x), gy, 0.5 * (sa["center"].z + sb["center"].z)))
                        if gap is None or gap_mid is None:
                            continue
                        if any(_aabb_overlap(gap_mid, gap_mid, lr["lo"], lr["hi"], margin=0.05) for lr in leaf_records):
                            continue
                        # Verify the center of the gap is truly open air (no glass/mullion bridging it)
                        loc, _, _, dist = bvh_g.find_nearest(gap_mid)
                        if loc is not None and dist is not None and dist < gap * 0.35:
                            continue
                        key = (int(round(gap_mid.x * 10)), int(round(gap_mid.y * 10)))
                        if key in reported_gaps:
                            continue
                        reported_gaps.add(key)
                        violations.append(
                            f"{gob.name}: merged unusable double-door stiles at "
                            f"({gap_mid.x:.2f}, {gap_mid.y:.2f}, {gap_mid.z:.2f}) leave a "
                            f"{gap * 1000.0:.1f} mm see-through center gap (> {tol * 1000.0:.1f} mm max) — "
                            f"separate usable door leaves via vflib.doors.build_hinged_door_assembly"
                        )
            finally:
                bm_g.free()
        # ---- 4. Interior wall cladding / wainscot / baseboard casing sliver gap audit ----
        if frame_records:
            violations.extend(
                _audit_cladding_casing_gaps(frame_records, meshes, dg, cached_bms=wall_bms)
            )
    finally:
        for bm, _ in wall_bms.values():
            bm.free()

    return violations


def _audit_cladding_casing_gaps(
    frame_records: list[dict],
    meshes: list[bpy.types.Object],
    dg=None,
    *,
    cached_bms: dict | None = None,
    min_gap: float = 0.0025,
    max_gap: float = 0.045,
) -> list[str]:
    """Audit interior wall cladding / wainscot / baseboard / accent-strip runs beside door & window casings.

    Flags a HARD QA ERROR if a wall-hugging cladding/wainscot/baseboard island stops `2.5 mm .. 45.0 mm`
    short of the door/window frame outer casing edge (`fu0`, `fu1`), leaving a bare vertical wall sliver!
    """
    if not frame_records or not meshes:
        return []
    if dg is None:
        dg = bpy.context.evaluated_depsgraph_get()

    frame_ob_set = {fr["ob"] for fr in frame_records}
    clad_objs: list[bpy.types.Object] = []
    plinth_objs: list[bpy.types.Object] = []
    for ob in meshes:
        if ob in frame_ob_set:
            continue
        role = _arch_role(ob)
        low = ob.name.lower()
        if str(ob.get("vf_door_role") or "") or bool(ob.get("vf_door_leaf")) or bool(ob.get("vf_door_frame")):
            continue
        if str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "") or bool(ob.get("vf_bay_door")):
            continue
        if role == "plinth" or "plinth" in low:
            plinth_objs.append(ob)
            continue
        if role in ("wall_lining", "wainscot", "baseboard", "cladding") or any(
            k in low for k in ("interior", "wainscot", "cladding", "baseboard", "lining", "wall_trim")
        ):
            clad_objs.append(ob)

    if not clad_objs and not plinth_objs:
        return []

    from mathutils import Vector

    violations: list[str] = []
    owned_bms: list[bmesh.types.BMesh] = []
    clad_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, list[dict]]] = []
    plinth_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, BVHTree | None, float, float]] = []
    try:
        for cob in clad_objs:
            if cached_bms is not None and cob in cached_bms:
                bm_c, c_isls = cached_bms[cob]
            else:
                bm_c = _world_bmesh(cob, dg=dg, evaluated=True)
                _, c_isls = _connected_islands_data(bm_c)
                owned_bms.append(bm_c)
            if c_isls:
                clad_entries.append((cob, bm_c, c_isls))

        for pob in plinth_objs:
            if cached_bms is not None and pob in cached_bms:
                bm_p, p_isls = cached_bms[pob]
            else:
                bm_p = _world_bmesh(pob, dg=dg, evaluated=True)
                _, p_isls = _connected_islands_data(bm_p)
                owned_bms.append(bm_p)
            if p_isls and len(bm_p.faces) > 0:
                pz0 = min(isl["lo"].z for isl in p_isls)
                pz1 = max(isl["hi"].z for isl in p_isls)
                plinth_entries.append((pob, bm_p, BVHTree.FromBMesh(bm_p), float(pz0), float(pz1)))

        for fr in frame_records:
            fob = fr["ob"]
            u_dir = fr["u_dir"]
            n_dir = fr["n_dir"]
            fu0, fu1 = float(fr["fu0"]), float(fr["fu1"])
            fn0, fn1 = float(fr["fn0"]), float(fr["fn1"])
            fz0, fz1 = float(fr["fz0"]), float(fr["fz1"])
            reported_side: set[tuple[str, str, int]] = set()

            for cob, bm_c, c_isls in clad_entries:
                for isl in c_isls:
                    dz = float(isl["dims"].z)
                    if not (0.025 <= dz <= 3.50):
                        continue
                    z0, z1 = float(isl["lo"].z), float(isl["hi"].z)
                    z_ov = min(z1, fz1) - max(z0, fz0)
                    if z_ov < min(0.020, 0.45 * dz):
                        continue
                    if _is_glass_island(cob, bm_c, isl):
                        continue
                    # Project island vertices along frame's wall tangent (`u_dir`) and normal (`n_dir`)
                    pts_i = [bm_c.verts[vi].co for vi in isl["verts"]]
                    if not pts_i:
                        continue
                    us = [p.dot(u_dir) for p in pts_i]
                    ns = [p.dot(n_dir) for p in pts_i]
                    du0, du1 = min(us), max(us)
                    dn0, dn1 = min(ns), max(ns)
                    t_n = dn1 - dn0
                    l_u = du1 - du0
                    # Must be a thin wall-hugging cladding/wainscot/baseboard run along THIS wall face
                    if t_n > 0.14 or l_u < 0.35:
                        continue
                    # Must lie flush on the same wall face as the door/window frame
                    if dn1 < fn0 - 0.055 or dn0 > fn1 + 0.055:
                        continue

                    gap_l = fu0 - du1
                    gap_r = du0 - fu1
                    if min_gap < gap_l <= max_gap:
                        rkey = (cob.name, "left", int(round(z0 * 5.0)))
                        if rkey not in reported_side:
                            reported_side.add(rkey)
                            violations.append(
                                f"{cob.name}: wall-to-casing cladding gap on left side of '{fob.name}' "
                                f"({gap_l * 1000.0:.1f} mm sliver in 2.5..45.0 mm at z=[{z0:.2f},{z1:.2f}]m — "
                                f"extend wainscot/baseboard/trim to embed under casing via add_interior_wainscot)"
                            )
                    if min_gap < gap_r <= max_gap:
                        rkey = (cob.name, "right", int(round(z0 * 5.0)))
                        if rkey not in reported_side:
                            reported_side.add(rkey)
                            violations.append(
                                f"{cob.name}: wall-to-casing cladding gap on right side of '{fob.name}' "
                                f"({gap_r * 1000.0:.1f} mm sliver in 2.5..45.0 mm at z=[{z0:.2f},{z1:.2f}]m — "
                                f"extend wainscot/baseboard/trim to embed under casing via add_interior_wainscot)"
                            )

            # Exterior plinth-to-casing sliver gap audit (works on BOTH single-wall & corner-wrapped monolithic plinths!)
            is_door_frame = (
                str(fob.get("vf_door_role") or "").strip().lower() == "frame"
                or bool(fob.get("vf_door_frame"))
                or ("door" in fob.name.lower() and "frame" in fob.name.lower())
            )
            if plinth_entries and is_door_frame:
                n_meta = _parse_vec3_prop(fob.get("vf_opening_normal"))
                # Determine candidate exterior normal side(s) along `n_dir`
                if n_meta is not None and n_meta.length > 0.5:
                    n_out_sign = 1.0 if n_meta.dot(n_dir) >= 0.0 else -1.0
                    ext_sides = [(n_out_sign, fn1 if n_out_sign > 0.0 else fn0)]
                else:
                    ext_sides = [(1.0, fn1), (-1.0, fn0)]

                for pob, bm_p, bvh_p, pz0, pz1 in plinth_entries:
                    if bvh_p is None:
                        continue
                    z_ov0 = max(pz0, fz0 - 0.04)
                    z_ov1 = min(pz1, fz1)
                    if z_ov1 - z_ov0 < 0.05:
                        continue
                    z_probes = [
                        z_ov0 + 0.30 * (z_ov1 - z_ov0),
                        z_ov0 + 0.50 * (z_ov1 - z_ov0),
                        z_ov0 + 0.70 * (z_ov1 - z_ov0),
                    ]
                    proj_hint = float(pob.get("vf_plinth_projection") or 0.055)
                    for side_lbl, edge_u, search_dir in (("left", fu0, -u_dir), ("right", fu1, u_dir)):
                        rkey = (pob.name, side_lbl, int(round(pz0 * 5.0)))
                        if rkey in reported_side:
                            continue
                        for n_sgn, fn_face in ext_sides:
                            # Probe depth band on the exterior wall face (from slightly behind casing face out to plinth face)
                            d_cands = [
                                fn_face + n_sgn * off
                                for off in (-0.014, -0.004, 0.006, 0.018, max(0.025, 0.55 * proj_hint))
                            ]
                            best_gap = math.inf
                            any_valid_hit = False
                            for zp in z_probes:
                                for d_val in d_cands:
                                    # Start 35 mm inside door casing so tucked plinths report gap <= 0 cleanly!
                                    p_start = u_dir * edge_u - search_dir * 0.035 + n_dir * d_val + Vector((0.0, 0.0, zp))
                                    loc, hit_n, _, dist = bvh_p.ray_cast(p_start, search_dir, 0.035 + max_gap + 0.015)
                                    if loc is None or dist is None:
                                        continue
                                    # Confirm we hit the plinth end-cap (or penetrated plinth interior), not a grazing side
                                    signed_gap = float(dist) - 0.035
                                    if signed_gap < best_gap:
                                        best_gap = signed_gap
                                        any_valid_hit = True
                            if any_valid_hit and min_gap < best_gap <= max_gap:
                                # Confirm a real plinth run exists immediately past the hit along `search_dir` (not a perpendicular wall tip)
                                p_confirm = (
                                    u_dir * edge_u
                                    + search_dir * (best_gap + 0.14)
                                    + n_dir * (fn_face + n_sgn * 0.25)
                                    + Vector((0.0, 0.0, z_probes[1]))
                                )
                                loc_c, _, _, _ = bvh_p.ray_cast(p_confirm, -n_dir * n_sgn, 0.35)
                                if loc_c is not None:
                                    reported_side.add(rkey)
                                    violations.append(
                                        f"{pob.name}: exterior plinth-to-door-casing gap on {side_lbl} side of '{fob.name}' "
                                        f"({best_gap * 1000.0:.1f} mm bare exterior wall sliver in 2.5..45.0 mm at z=[{pz0:.2f},{pz1:.2f}]m — "
                                        f"extend plinth flush into door casing edge)"
                                    )
                                    break
    finally:
        for bm in owned_bms:
            bm.free()

    return violations


def _extract_glass_end_caps(bm: bmesh.types.BMesh, isl: dict) -> list[dict]:
    """Extract vertical end-cap faces (left/right vertical perimeter edges) of any straight OR curved glass sheet."""
    from mathutils import Vector

    h = float(isl["dims"].z)
    if h < 0.20:
        return []
    raw_caps: list[dict] = []
    for fi in isl["faces"]:
        f = bm.faces[fi]
        if len(f.verts) < 3:
            continue
        fn = f.normal
        if fn.length < 0.5 or abs(fn.z) > 0.30:
            continue
        n_xy = Vector((fn.x, fn.y, 0.0))
        if n_xy.length < 0.5:
            continue
        n_xy.normalize()
        t_xy = Vector((-n_xy.y, n_xy.x, 0.0))
        fpts = [v.co for v in f.verts]
        fz0 = min(p.z for p in fpts)
        fz1 = max(p.z for p in fpts)
        fh = fz1 - fz0
        if fh < max(0.18, 0.25 * h):
            continue
        ts = [p.dot(t_xy) for p in fpts]
        fw = max(ts) - min(ts)
        # End-cap thickness of a glazing sheet is <= 60 mm
        if fw > 0.065:
            continue
        fc = f.calc_center_median()
        raw_caps.append(
            {
                "pos": fc.copy(),
                "n_cap": n_xy,
                "t_axis": t_xy,
                "z0": fz0,
                "z1": fz1,
                "thickness": fw,
            }
        )

    # Merge triangulated pairs belonging to the same physical end-cap edge
    merged: list[dict] = []
    for cap in raw_caps:
        matched = False
        for m in merged:
            if (
                m["n_cap"].dot(cap["n_cap"]) > 0.95
                and math.hypot(m["pos"].x - cap["pos"].x, m["pos"].y - cap["pos"].y) < 0.08
            ):
                m["pos"] = (m["pos"] + cap["pos"]) * 0.5
                m["z0"] = min(m["z0"], cap["z0"])
                m["z1"] = max(m["z1"], cap["z1"])
                m["thickness"] = max(m["thickness"], cap["thickness"])
                matched = True
                break
        if not matched:
            merged.append(cap)

    if merged:
        return merged

    # Fallback for 0-thickness open glass sheets (no solid end-cap faces): use extreme vertices along major XY axis
    pts = [bm.verts[vi].co for vi in isl["verts"]]
    if len(pts) < 4:
        return []
    u_dir, n_dir = _principal_xy_axes(pts)
    us = [p.dot(u_dir) for p in pts]
    u0, u1 = min(us), max(us)
    if (u1 - u0) < 0.20:
        return []
    ds = [p.dot(n_dir) for p in pts]
    d_mid = 0.5 * (min(ds) + max(ds))
    z0, z1 = float(isl["lo"].z), float(isl["hi"].z)
    z_mid = 0.5 * (z0 + z1)
    return [
        {
            "pos": u_dir * u0 + n_dir * d_mid + Vector((0.0, 0.0, z_mid)),
            "n_cap": -u_dir,
            "t_axis": n_dir,
            "z0": z0,
            "z1": z1,
            "thickness": max(ds) - min(ds),
        },
        {
            "pos": u_dir * u1 + n_dir * d_mid + Vector((0.0, 0.0, z_mid)),
            "n_cap": u_dir,
            "t_axis": n_dir,
            "z0": z0,
            "z1": z1,
            "thickness": max(ds) - min(ds),
        },
    ]


def audit_window_openings(objs, wall_objs=None, tol: float = 0.002) -> list[str]:
    """Audit ALL architectural windows, transoms, interior partition windows & curved curtain walls.

    Hard QA Error gates (both metadata-tagged `vf_window_*` AND untagged/legacy glazing meshes):
    1. Frame/mullion-to-masonry-wall jamb, sill, and head perimeter gap `<= tol` (default `2.0 mm`)
       probed across exterior/mid/interior slices against true raycasted wall-shell cutouts
       (catches straight & curved storefront curtain-wall gaps like 6.0 mm jamb reveals immediately!).
    2. Glazing glass pane perimeter containment: glass edges must sit seated inside/against a
       frame/mullion (`<= 2.0 mm`), with zero unbacked glass edges or glass poking past outer frame bounds.
    3. Interior partition viewing windows & transoms audited against partition masonry walls.
    4. Interior wall cladding / wainscot / baseboard sliver gaps beside window casings (`2.5..45.0 mm`).
    5. Exterior vertical jamb casing bottom to masonry/stone sill ledge gap (`2.0..25.0 mm`).
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    def _is_door_or_bay(ob: bpy.types.Object) -> bool:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        b_role = str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "").strip().lower()
        low = ob.name.lower()
        return (
            d_role in ("frame", "leaf", "leaf_glass")
            or bool(ob.get("vf_door_frame"))
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_door_leaf_glass"))
            or bool(ob.get("vf_door_hardware"))
            or b_role in ("frame", "glass", "track")
            or ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_bay_door"))
            or any(k in low for k in ("baydoor", "bay_door", "garage_door"))
        )

    non_win_excl = (
        "table", "desk", "counter", "display", "pedestal", "cabinet", "shelf",
        "lamp", "light", "bulb", "neon", "sign", "vehicle", "car", "lift",
        "chair", "stool", "banquette", "umbrella", "wheel", "brake", "hvac",
        "palm", "botanical", "hedge", "street", "road", "sidewalk",
        "awning", "canopy", "marquee", "cooler", "fridge", "freezer",
        "deli", "merchandiser", "vending",
    )

    door_leaf_aabbs: list[tuple[Vector, Vector]] = []
    for ob in meshes:
        if str(ob.get("vf_door_role") or "").strip().lower() == "leaf" or bool(ob.get("vf_door_leaf")):
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
            door_leaf_aabbs.append(
                (
                    Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners))),
                    Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners))),
                )
            )

    # Identify dedicated window/glazing objects & mixed interior architectural objects
    window_objs: list[bpy.types.Object] = []
    mixed_interior_objs: list[bpy.types.Object] = []
    for ob in meshes:
        if _is_door_or_bay(ob):
            continue
        low = ob.name.lower()
        w_id = str(ob.get("vf_window_id") or "").strip()
        w_role = str(ob.get("vf_window_role") or "").strip().lower()
        a_role = _arch_role(ob)
        cls = str(ob.get("vf_detail_class") or "").strip().lower()
        if a_role == "fixture_glass":
            continue
        if w_id or w_role in ("window", "curtain_wall"):
            window_objs.append(ob)
            continue
        if w_role == "glass" and str(ob.get("vf_parent_window") or "").strip():
            parent_w = str(ob.get("vf_parent_window") or "").lower()
            if not any(ex in parent_w for ex in non_win_excl) and "skylight" not in parent_w:
                window_objs.append(ob)
            continue
        if any(ex in low for ex in non_win_excl):
            continue
        if cls == "glazing" or any(k in low for k in ("glaz", "window", "curtain", "storefront", "transom")):
            window_objs.append(ob)
            continue
        if any(k in low for k in ("interior", "partition")):
            mixed_interior_objs.append(ob)

    window_set = set(window_objs)
    if wall_objs is not None:
        wall_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in window_set and not _is_door_or_bay(o)]
    else:
        wall_cands = [
            o for o in meshes
            if o not in window_set and not _is_door_or_bay(o) and _is_wall_shell_candidate(o)
        ]

    # Build combined structural wall BVH + combined window frame BVH
    w_verts: list[Vector] = []
    w_tris: list[tuple[int, int, int]] = []
    w_tri_owner: list[str] = []

    f_verts: list[Vector] = []
    f_tris: list[tuple[int, int, int]] = []

    bm_cache: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict]]] = {}

    def _get_bm(ob: bpy.types.Object):
        hit = bm_cache.get(ob)
        if hit is not None:
            return hit
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        _, isls = _connected_islands_data(bm)
        bm_cache[ob] = (bm, isls)
        return bm_cache[ob]

    def _append_bm_faces(bm: bmesh.types.BMesh, face_indices: list[int], dst_v: list, dst_t: list, owner_list=None, owner_name=""):
        v_map: dict[int, int] = {}
        for fi in face_indices:
            f = bm.faces[fi]
            if len(f.verts) < 3:
                continue
            f_ids = []
            for v in f.verts:
                mapped = v_map.get(v.index)
                if mapped is None:
                    mapped = len(dst_v)
                    v_map[v.index] = mapped
                    dst_v.append(v.co.copy())
                f_ids.append(mapped)
            for k in range(1, len(f_ids) - 1):
                dst_t.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                if owner_list is not None:
                    owner_list.append(owner_name)

    try:
        # 1. Populate wall_bvh (structural walls only; inside mixed interior meshes, separate masonry walls from window mullions/glass!)
        for wob in wall_cands:
            bm_w, w_isls = _get_bm(wob)
            low = wob.name.lower()
            is_mixed = ("interior" in low or "partition" in low)
            for isl in w_isls:
                if _is_glass_island(wob, bm_w, isl):
                    continue
                d = isl["dims"]
                if is_mixed:
                    # Only structural partition wall masonry enters wall_bvh; mullions/frames go to frame_bvh!
                    is_wall_isl = (min(d.x, d.y) >= 0.14 and d.z >= 0.60 and max(d.x, d.y) >= 0.80)
                    if is_wall_isl:
                        _append_bm_faces(bm_w, isl["faces"], w_verts, w_tris, w_tri_owner, wob.name)
                    else:
                        # Non-glass mullions / sill / head rails inside interior partition windows
                        if max(d.x, d.y, d.z) >= 0.30 and min(d.x, d.y, d.z) <= 0.40:
                            _append_bm_faces(bm_w, isl["faces"], f_verts, f_tris)
                else:
                    _append_bm_faces(bm_w, isl["faces"], w_verts, w_tris, w_tri_owner, wob.name)

        # 2. Populate frame_bvh from dedicated window/glazing objects (all non-glass faces)
        for gob in window_objs:
            bm_g, g_isls = _get_bm(gob)
            frame_faces = [f.index for f in bm_g.faces if not _is_glass_face(gob, f)]
            if frame_faces:
                _append_bm_faces(bm_g, frame_faces, f_verts, f_tris)

        if not w_tris and not f_tris:
            return []

        wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0) if w_tris else None
        frame_bvh = BVHTree.FromPolygons(f_verts, f_tris, epsilon=0.0) if f_tris else None

        # Build exterior sill-ledge / masonry / trim support BVH (walls + exterior trim/sills/plinths)
        # for catching floating vertical exterior casing legs sitting 2..25 mm above a sill ledge.
        sill_support_bvh = None
        sill_tri_owner: list[str] = []
        if any(
            str(ob.get("vf_window_id") or "").strip()
            or str(ob.get("vf_window_role") or "").strip().lower() in ("window", "curtain_wall")
            for ob in window_objs
        ):
            s_verts: list[Vector] = list(w_verts)
            s_tris: list[tuple[int, int, int]] = list(w_tris)
            sill_tri_owner = list(w_tri_owner)
            wall_cand_set = set(wall_cands)
            non_sill_extra = (
                "roof", "ceiling", "canopy", "marquee", "awning", "skylight",
                "vent", "louver", "portal", "bollard", "hydrant", "trash",
                "bin", "bench", "rack", "chest",
            )
            for ob in meshes:
                if ob in window_set or ob in wall_cand_set or _is_door_or_bay(ob):
                    continue
                low = ob.name.lower()
                if any(ex in low for ex in non_win_excl) or any(ex in low for ex in non_sill_extra):
                    continue
                bm_s, _ = _get_bm(ob)
                s_faces = [f.index for f in bm_s.faces if not _is_glass_face(ob, f)]
                if s_faces:
                    _append_bm_faces(bm_s, s_faces, s_verts, s_tris, sill_tri_owner, ob.name)
            if s_tris:
                sill_support_bvh = BVHTree.FromPolygons(s_verts, s_tris, epsilon=0.0)

        def _ray_wall_jamb(p_inside_opening: Vector, dir_to_wall: Vector, max_d: float = 0.60):
            """Cast from inside the opening toward the masonry jamb; return `(hit_pt, hit_n, owner)` or `(None, None, '')`."""
            if wall_bvh is None:
                return None, None, ""
            cur = p_inside_opening.copy()
            rem = max_d
            for _ in range(6):
                loc, hit_n, ti, dist = wall_bvh.ray_cast(cur, dir_to_wall, rem)
                if loc is None or ti is None:
                    return None, None, ""
                # True jamb face is roughly vertical and opposes `dir_to_wall` (or is roughly perpendicular to opening run)
                if hit_n is not None and abs(hit_n.z) < 0.45 and abs(hit_n.dot(dir_to_wall)) > 0.55:
                    return loc.copy(), hit_n.copy(), w_tri_owner[ti]
                step = dist + 1e-4
                rem -= step
                if rem <= 1e-4:
                    break
                cur = loc + dir_to_wall * 1e-4
            return None, None, ""

        def _measure_frame_jamb_gap(p_wall: Vector, t_in: Vector, n_wall: Vector, probe_zs: list[float], d_offsets=(0.0,)) -> tuple[float | None, bool]:
            """Measure signed gap `(u_frame_outer - u_wall)` from masonry jamb `p_wall` inward along `+t_in` to `frame_bvh`.
            Starts ray 0.14 m inside the masonry wall so frames embedded into the wall report negative/0 gap cleanly!
            Returns `(worst_gap_m, missing_frame)`."""
            if frame_bvh is None:
                return None, True
            worst_gap = -math.inf
            any_hit = False
            any_miss = False
            u_wall = p_wall.dot(t_in)
            for zp in probe_zs:
                slice_gaps = []
                for doff in d_offsets:
                    p_base = Vector((p_wall.x, p_wall.y, zp)) + n_wall * doff
                    p_start = p_base - t_in * 0.14
                    loc_f, _, _, _ = frame_bvh.ray_cast(p_start, t_in, 0.42)
                    if loc_f is not None:
                        slice_gaps.append(loc_f.dot(t_in) - u_wall)
                if slice_gaps:
                    any_hit = True
                    # Minimum gap across depth slices at this height (sealed if ANY full-depth receptor OR flange covers the seam)
                    # Wait: check mid-plane (glass plane, d_offsets[0]) primarily so a front-only trim doesn't hide an interior gap,
                    # while tolerating subtle edge bevels by checking `d_offsets[0]` (center of jamb)!
                    g_here = slice_gaps[0]
                    if g_here > worst_gap:
                        worst_gap = g_here
                else:
                    any_miss = True
            if not any_hit:
                return None, True
            if any_miss and worst_gap <= tol:
                return None, True
            return worst_gap, False

        def _is_point_embedded_in_frame(pt: Vector, out_dir: Vector) -> tuple[bool, float]:
            """Return `(is_seated_or_embedded, dist_to_frame)` for a glass edge point `pt` with outward normal `out_dir`."""
            if frame_bvh is None:
                return False, math.inf
            loc_n, _, _, d_near = frame_bvh.find_nearest(pt)
            if loc_n is not None and d_near is not None and d_near <= tol:
                return True, float(d_near)
            # Check if `pt` is strictly INSIDE a closed frame/mullion: ray outward hits inner surface of outer wall (`hit_n.dot(out_dir) > 0.35`)
            loc_out, hit_n, _, d_out = frame_bvh.ray_cast(pt, out_dir, 0.12)
            if loc_out is not None and hit_n is not None and hit_n.dot(out_dir) > 0.35:
                return True, 0.0
            # Also check perpendicular parity inside frame along `Z` / `out_dir`
            loc_in, hit_nin, _, _ = frame_bvh.ray_cast(pt, -out_dir, 0.12)
            if (
                loc_out is not None and loc_in is not None
                and hit_n is not None and hit_nin is not None
                and hit_n.dot(out_dir) > 0.20 and hit_nin.dot(-out_dir) > 0.20
            ):
                return True, 0.0
            return False, (float(d_near) if d_near is not None else math.inf)

        reported_seams: set[tuple[str, int, int, int]] = set()
        covered_aabbs: list[tuple[Vector, Vector]] = []
        window_frame_records: list[dict] = []

        def _report_seam(tag: str, pt: Vector, msg: str):
            key = (tag, int(round(pt.x * 4.0)), int(round(pt.y * 4.0)), int(round(pt.z * 2.0)))
            if key not in reported_seams:
                reported_seams.add(key)
                violations.append(msg)

        # ---- Path A: Metadata-tagged Windows & Curtain Walls (`vf_window_id` / `vf_window_role`) ----
        tagged_groups: dict[str, list[bpy.types.Object]] = {}
        for ob in window_objs:
            wid = str(ob.get("vf_window_id") or "").strip()
            wrole = str(ob.get("vf_window_role") or "").strip().lower()
            if wid or wrole in ("window", "curtain_wall"):
                gkey = wid or ob.name
                tagged_groups.setdefault(gkey, []).append(ob)

        for wid, grp in tagged_groups.items():
            primary = grp[0]
            all_pts = []
            for ob in grp:
                bm_o, _ = _get_bm(ob)
                all_pts.extend(v.co.copy() for v in bm_o.verts)
            if len(all_pts) < 4:
                continue
            glo = Vector((min(p.x for p in all_pts), min(p.y for p in all_pts), min(p.z for p in all_pts)))
            ghi = Vector((max(p.x for p in all_pts), max(p.y for p in all_pts), max(p.z for p in all_pts)))
            covered_aabbs.append((glo, ghi))

            oc_vec = _parse_vec3_prop(primary.get("vf_opening_center"))
            u_meta = _parse_vec3_prop(primary.get("vf_opening_u_axis"))
            n_meta = _parse_vec3_prop(primary.get("vf_opening_normal"))
            ow_raw = primary.get("vf_opening_width")
            oh_raw = primary.get("vf_opening_height")
            wt_raw = primary.get("vf_wall_thickness")
            arc_pts = _parse_points_2d_prop(primary.get("vf_window_arc_pts"))

            if oc_vec is not None and oh_raw is not None:
                z_sill = oc_vec.z - 0.5 * float(oh_raw)
                z_head = oc_vec.z + 0.5 * float(oh_raw)
            else:
                z_sill, z_head = glo.z, ghi.z
            h_win = max(z_head - z_sill, 0.15)
            probe_zs = [z_sill + 0.25 * h_win, z_sill + 0.50 * h_win, z_sill + 0.75 * h_win]
            wt_val = float(wt_raw) if (wt_raw is not None and float(wt_raw) > 0.05) else 0.20

            if len(arc_pts) >= 2:
                # Curved / multi-segment curtain wall
                p0 = Vector((arc_pts[0][0], arc_pts[0][1], 0.5 * (z_sill + z_head)))
                p1 = Vector((arc_pts[1][0], arc_pts[1][1], 0.5 * (z_sill + z_head)))
                pn = Vector((arc_pts[-1][0], arc_pts[-1][1], 0.5 * (z_sill + z_head)))
                pnm1 = Vector((arc_pts[-2][0], arc_pts[-2][1], 0.5 * (z_sill + z_head)))
                t_start = Vector((p1.x - p0.x, p1.y - p0.y, 0.0))
                t_end = Vector((pnm1.x - pn.x, pnm1.y - pn.y, 0.0))
                if t_start.length > 1e-6 and t_end.length > 1e-6:
                    t_start.normalize()
                    t_end.normalize()
                    for end_lbl, p_ref, t_in in (("start", p0, t_start), ("end", pn, t_end)):
                        n_loc = Vector((-t_in.y, t_in.x, 0.0)).normalized()
                        hit_w, _, w_owner = _ray_wall_jamb(p_ref + t_in * 0.25, -t_in, max_d=0.65)
                        p_jamb = hit_w if hit_w is not None else p_ref
                        gap_m, missing = _measure_frame_jamb_gap(p_jamb, t_in, n_loc, probe_zs, d_offsets=(0.0,))
                        if missing:
                            _report_seam(
                                "jamb",
                                p_jamb,
                                f"{primary.name} [{wid}]: curtain-wall {end_lbl} jamb lacks frame/mullion backing "
                                f"against wall opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f})",
                            )
                        elif gap_m is not None and gap_m > tol:
                            _report_seam(
                                "jamb",
                                p_jamb,
                                f"{primary.name} [{wid}]: curtain-wall {end_lbl} jamb leaves {gap_m * 1000.0:.1f} mm "
                                f"unsealed gap to masonry wall opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f}) "
                                f"(> {tol * 1000.0:.1f} mm max)",
                            )
                # Sill & head checks along midpoint of arc
                mid_xy = arc_pts[len(arc_pts) // 2]
                p_mid = Vector((mid_xy[0], mid_xy[1], 0.5 * (z_sill + z_head)))
                if wall_bvh is not None and frame_bvh is not None:
                    loc_s, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, -1.0)), h_win)
                    if loc_s is not None and abs(loc_s.z - z_sill) <= 0.25:
                        lf, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, loc_s.z - 0.12)), Vector((0.0, 0.0, 1.0)), 0.35)
                        if lf is None or (lf.z - loc_s.z) > tol:
                            g_s = ((lf.z - loc_s.z) * 1000.0) if lf is not None else 999.0
                            _report_seam(
                                "sill",
                                loc_s,
                                f"{primary.name} [{wid}]: curtain-wall sill leaves {g_s:.1f} mm unsealed gap "
                                f"above masonry sill (z={loc_s.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )
                    loc_h, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, 1.0)), h_win)
                    if loc_h is not None and abs(loc_h.z - z_head) <= 0.25:
                        lf, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, loc_h.z + 0.12)), Vector((0.0, 0.0, -1.0)), 0.35)
                        if lf is None or (loc_h.z - lf.z) > tol:
                            g_h = ((loc_h.z - lf.z) * 1000.0) if lf is not None else 999.0
                            _report_seam(
                                "head",
                                loc_h,
                                f"{primary.name} [{wid}]: curtain-wall header leaves {g_h:.1f} mm unsealed gap "
                                f"below masonry lintel (z={loc_h.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )
            else:
                # Straight tagged window opening
                if u_meta is not None and u_meta.length > 0.5:
                    u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                    if n_meta is not None and n_meta.length > 0.5:
                        n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                    else:
                        n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
                else:
                    u_dir, n_dir = _principal_xy_axes(all_pts)

                fus = [p.dot(u_dir) for p in all_pts]
                fns = [p.dot(n_dir) for p in all_pts]
                fu0, fu1 = min(fus), max(fus)
                fn0, fn1 = min(fns), max(fns)
                fu_c = oc_vec.dot(u_dir) if oc_vec is not None else 0.5 * (fu0 + fu1)
                fn_c = oc_vec.dot(n_dir) if oc_vec is not None else 0.5 * (fn0 + fn1)
                w_open = float(ow_raw) if (ow_raw is not None and float(ow_raw) > 0.1) else (fu1 - fu0)

                window_frame_records.append(
                    {
                        "ob": primary,
                        "u_dir": u_dir,
                        "n_dir": n_dir,
                        "fu0": fu0,
                        "fu1": fu1,
                        "fn0": fn0,
                        "fn1": fn1,
                        "fz0": glo.z,
                        "fz1": ghi.z,
                    }
                )

                # Probe left & right jambs across exterior/mid/interior slices
                d_half = max(0.0, min(0.5 * wt_val - 0.03, 0.5 * (fn1 - fn0) - 0.02))
                d_slices = (0.0, -d_half, d_half) if d_half > 0.015 else (0.0,)
                for side_lbl, sign_u in (("left", -1.0), ("right", 1.0)):
                    t_in = -u_dir * sign_u
                    exp_u = fu_c + sign_u * 0.5 * w_open
                    p_exp = u_dir * exp_u + n_dir * fn_c + Vector((0.0, 0.0, 0.5 * (z_sill + z_head)))
                    # Find true wall cutout jamb via raycast from center of opening
                    p_center = u_dir * fu_c + n_dir * fn_c + Vector((0.0, 0.0, 0.5 * (z_sill + z_head)))
                    hit_w, _, w_owner = _ray_wall_jamb(p_center, u_dir * sign_u, max_d=max(w_open * 0.85, 1.5))
                    if hit_w is not None and abs(hit_w.dot(u_dir) - exp_u) <= 0.35:
                        p_jamb = hit_w
                    else:
                        p_jamb = p_exp
                    gap_m, missing = _measure_frame_jamb_gap(p_jamb, t_in, n_dir, probe_zs, d_offsets=d_slices)
                    if missing:
                        _report_seam(
                            "jamb",
                            p_jamb,
                            f"{primary.name} [{wid}]: window {side_lbl} jamb lacks frame/mullion against "
                            f"masonry opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f})",
                        )
                    elif gap_m is not None and gap_m > tol:
                        _report_seam(
                            "jamb",
                            p_jamb,
                            f"{primary.name} [{wid}]: window {side_lbl} jamb frame leaves {gap_m * 1000.0:.1f} mm "
                            f"unsealed gap to masonry wall opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f}) "
                            f"(> {tol * 1000.0:.1f} mm max)",
                        )
                # Sill & head checks
                p_mid = u_dir * fu_c + n_dir * fn_c + Vector((0.0, 0.0, 0.5 * (z_sill + z_head)))
                if wall_bvh is not None and frame_bvh is not None:
                    loc_s, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, -1.0)), h_win)
                    z_s_ref = loc_s.z if (loc_s is not None and abs(loc_s.z - z_sill) <= 0.25) else z_sill
                    lf_s, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, z_s_ref - 0.12)), Vector((0.0, 0.0, 1.0)), 0.35)
                    if lf_s is None or (lf_s.z - z_s_ref) > tol:
                        g_s = ((lf_s.z - z_s_ref) * 1000.0) if lf_s is not None else 999.0
                        _report_seam(
                            "sill",
                            Vector((p_mid.x, p_mid.y, z_s_ref)),
                            f"{primary.name} [{wid}]: window sill leaves {g_s:.1f} mm unsealed gap "
                            f"above opening sill (z={z_s_ref:.3f}m > {tol * 1000.0:.1f} mm max)",
                        )
                    loc_h, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, 1.0)), h_win)
                    z_h_ref = loc_h.z if (loc_h is not None and abs(loc_h.z - z_head) <= 0.25) else z_head
                    lf_h, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, z_h_ref + 0.12)), Vector((0.0, 0.0, -1.0)), 0.35)
                    if lf_h is None or (z_h_ref - lf_h.z) > tol:
                        g_h = ((z_h_ref - lf_h.z) * 1000.0) if lf_h is not None else 999.0
                        _report_seam(
                            "head",
                            Vector((p_mid.x, p_mid.y, z_h_ref)),
                            f"{primary.name} [{wid}]: window header leaves {g_h:.1f} mm unsealed gap "
                            f"below opening lintel (z={z_h_ref:.3f}m > {tol * 1000.0:.1f} mm max)",
                        )

                # Exterior vertical jamb casing bottom to exterior sill ledge check (`2.0..25.0 mm`)
                if sill_support_bvh is not None and frame_bvh is not None and (fu1 - fu0) >= 0.06:
                    ext_sides: list[tuple[float, float]] = []
                    d_wall_pos = fn_c + 0.5 * wt_val
                    d_wall_neg = fn_c - 0.5 * wt_val
                    if n_meta is not None and n_meta.length > 0.5:
                        if fn1 > d_wall_pos + 0.003:
                            c_span = fn1 - d_wall_pos
                            ext_sides.append((0.5 * (d_wall_pos + fn1), fn1 - min(0.005, 0.35 * c_span)))
                    else:
                        if fn1 > d_wall_pos + 0.003:
                            c_span = fn1 - d_wall_pos
                            ext_sides.append((0.5 * (d_wall_pos + fn1), fn1 - min(0.005, 0.35 * c_span)))
                        if fn0 < d_wall_neg - 0.003:
                            c_span = d_wall_neg - fn0
                            ext_sides.append((0.5 * (d_wall_neg + fn0), fn0 + min(0.005, 0.35 * c_span)))

                    z_up_vec = Vector((0.0, 0.0, 1.0))
                    z_dn_vec = Vector((0.0, 0.0, -1.0))
                    z_up_span = (ghi.z - glo.z) + 0.25
                    for d_mid, d_front in ext_sides:
                        for side_lbl, u_outer in (("left", fu0 + 0.012), ("right", fu1 - 0.012)):
                            p_a = u_dir * u_outer + n_dir * d_mid + Vector((0.0, 0.0, glo.z - 0.10))
                            p_b = u_dir * u_outer + n_dir * d_front + Vector((0.0, 0.0, glo.z - 0.10))
                            loc_a, _, _, _ = frame_bvh.ray_cast(p_a, z_up_vec, z_up_span)
                            loc_b, _, _, _ = frame_bvh.ray_cast(p_b, z_up_vec, z_up_span)
                            va = loc_a if (loc_a is not None and abs(loc_a.z - z_sill) <= 0.15) else None
                            vb = loc_b if (loc_b is not None and abs(loc_b.z - z_sill) <= 0.15) else None
                            if va is not None and vb is not None:
                                if vb.z > va.z + 0.003:
                                    d_used, fz_casing_bot = d_front, float(vb.z)
                                else:
                                    d_used, fz_casing_bot = d_mid, float(va.z)
                            elif va is not None:
                                d_used, fz_casing_bot = d_mid, float(va.z)
                            elif vb is not None:
                                d_used, fz_casing_bot = d_front, float(vb.z)
                            else:
                                continue

                            p_probe = u_dir * u_outer + n_dir * d_used + Vector((0.0, 0.0, fz_casing_bot - 0.0005))
                            loc_sl, hit_nsl, ti_sl, _ = sill_support_bvh.ray_cast(p_probe, z_dn_vec, 0.025)
                            if loc_sl is not None and hit_nsl is not None and hit_nsl.z > 0.70:
                                gap_sill = fz_casing_bot - float(loc_sl.z)
                                if tol < gap_sill <= 0.025:
                                    s_owner = (
                                        sill_tri_owner[ti_sl]
                                        if (ti_sl is not None and 0 <= ti_sl < len(sill_tri_owner))
                                        else "sill"
                                    )
                                    _report_seam(
                                        "sill_casing",
                                        Vector((p_probe.x, p_probe.y, fz_casing_bot)),
                                        f"{primary.name} [{wid}]: exterior {side_lbl} vertical jamb casing bottom "
                                        f"(z={fz_casing_bot:.4f}m) leaves {gap_sill * 1000.0:.1f} mm exposed gap above "
                                        f"sill ledge '{s_owner}' (z={loc_sl.z:.4f}m > {tol * 1000.0:.1f} mm max)",
                                    )

        # ---- Path B: Universal Geometric Audit of ALL Glass Panes (Untagged/Legacy + Tagged Glass Containment!) ----
        scan_glass_objs = list(window_objs) + [o for o in mixed_interior_objs if o not in window_set]
        for gob in scan_glass_objs:
            bm_g, g_isls = _get_bm(gob)
            is_dedicated_win = gob in window_set
            for isl in g_isls:
                if not _is_glass_island(gob, bm_g, isl):
                    continue
                d = isl["dims"]
                # Skip horizontal tabletops or tiny glass details
                if d.z < 0.25 or max(d.x, d.y) < 0.25:
                    continue
                # Skip glass sitting inside hinged door leaves
                if any(_aabb_overlap(isl["lo"], isl["hi"], dla, dlb, margin=0.02) for dla, dlb in door_leaf_aabbs):
                    continue

                caps = _extract_glass_end_caps(bm_g, isl)
                if not caps:
                    continue

                z0_g, z1_g = float(isl["lo"].z), float(isl["hi"].z)
                h_g = max(z1_g - z0_g, 0.20)
                probe_zs = [z0_g + 0.25 * h_g, z0_g + 0.50 * h_g, z0_g + 0.75 * h_g]

                # Check every vertical end-cap of this glass sheet (handles straight, curved, L-shaped, AND partition windows!)
                has_wall_neighbor = False
                for cap in caps:
                    p_cap = cap["pos"]
                    n_cap = cap["n_cap"]  # outward along glass run toward masonry wall jamb
                    t_in = -n_cap         # inward from wall jamb into window opening
                    n_wall = cap["t_axis"]

                    # 1) Raycast from 0.22 m inside the glass pane along +n_cap to find true masonry wall jamb!
                    hit_w, _, w_owner = _ray_wall_jamb(p_cap - n_cap * 0.22, n_cap, max_d=0.58)
                    if hit_w is not None:
                        has_wall_neighbor = True
                        # Check frame/mullion gap to wall jamb at 3 heights
                        gap_m, missing = _measure_frame_jamb_gap(hit_w, t_in, n_wall, probe_zs, d_offsets=(0.0,))
                        if missing:
                            _report_seam(
                                "jamb",
                                hit_w,
                                f"{gob.name}: window/curtain-wall jamb at ({hit_w.x:.3f}, {hit_w.y:.3f}) lacks "
                                f"vertical frame/mullion against masonry wall opening '{w_owner}'",
                            )
                        elif gap_m is not None and gap_m > tol:
                            _report_seam(
                                "jamb",
                                hit_w,
                                f"{gob.name}: window/curtain-wall vertical mullion leaves {gap_m * 1000.0:.1f} mm "
                                f"unsealed gap to masonry wall jamb '{w_owner}' at ({hit_w.x:.3f}, {hit_w.y:.3f}) "
                                f"(> {tol * 1000.0:.1f} mm max)",
                            )

                    # 2) Glass edge containment check: glass end-cap MUST be seated/embedded inside a frame/mullion (<= 2.0 mm)!
                    if frame_bvh is not None and (is_dedicated_win or has_wall_neighbor):
                        p_edge_mid = Vector((p_cap.x, p_cap.y, 0.5 * (z0_g + z1_g)))
                        seated, d_edge = _is_point_embedded_in_frame(p_edge_mid, n_cap)
                        if not seated and d_edge > tol:
                            # Confirm it's near a window frame (within 0.35 m) so frameless interior railings don't false-hit
                            if is_dedicated_win or d_edge <= 0.35:
                                _report_seam(
                                    "glass_edge",
                                    p_edge_mid,
                                    f"{gob.name}: glazing glass pane edge at ({p_edge_mid.x:.3f}, {p_edge_mid.y:.3f}, "
                                    f"z=[{z0_g:.2f},{z1_g:.2f}]) is unbacked / pokes {d_edge * 1000.0:.1f} mm past "
                                    f"frame/mullion bounds (> {tol * 1000.0:.1f} mm max)",
                                )

                # 3) Sill & Head checks on untagged glazing islands bounded by masonry wall cutouts
                if wall_bvh is not None and frame_bvh is not None:
                    # Pick an interior sample point along the glass pane (offset 0.25m inward from first end-cap)
                    c0 = caps[0]
                    p_samp = c0["pos"] - c0["n_cap"] * min(0.30, 0.25 * max(d.x, d.y))
                    p_samp.z = 0.5 * (z0_g + z1_g)
                    loc_s, hit_ns, _, _ = wall_bvh.ray_cast(p_samp, Vector((0.0, 0.0, -1.0)), h_g * 0.75 + 0.35)
                    if loc_s is not None and hit_ns is not None and hit_ns.z > 0.75 and abs(loc_s.z - z0_g) <= 0.22:
                        lf_s, _, _, _ = frame_bvh.ray_cast(Vector((p_samp.x, p_samp.y, loc_s.z - 0.12)), Vector((0.0, 0.0, 1.0)), 0.35)
                        if lf_s is None or (lf_s.z - loc_s.z) > tol:
                            g_s = ((lf_s.z - loc_s.z) * 1000.0) if lf_s is not None else 999.0
                            _report_seam(
                                "sill",
                                loc_s,
                                f"{gob.name}: window sill frame leaves {g_s:.1f} mm unsealed gap above masonry sill "
                                f"at ({loc_s.x:.2f}, {loc_s.y:.2f}, z={loc_s.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )
                    loc_h, hit_nh, _, _ = wall_bvh.ray_cast(p_samp, Vector((0.0, 0.0, 1.0)), h_g * 0.75 + 0.35)
                    if loc_h is not None and hit_nh is not None and hit_nh.z < -0.75 and abs(loc_h.z - z1_g) <= 0.22:
                        lf_h, _, _, _ = frame_bvh.ray_cast(Vector((p_samp.x, p_samp.y, loc_h.z + 0.12)), Vector((0.0, 0.0, -1.0)), 0.35)
                        if lf_h is None or (loc_h.z - lf_h.z) > tol:
                            g_h = ((loc_h.z - lf_h.z) * 1000.0) if lf_h is not None else 999.0
                            _report_seam(
                                "head",
                                loc_h,
                                f"{gob.name}: window head frame leaves {g_h:.1f} mm unsealed gap below masonry lintel "
                                f"at ({loc_h.x:.2f}, {loc_h.y:.2f}, z={loc_h.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )

        # ---- Check interior cladding / wainscot sliver gaps beside tagged straight window casings ----
        if window_frame_records:
            violations.extend(
                _audit_cladding_casing_gaps(window_frame_records, meshes, dg, cached_bms=bm_cache)
            )
    finally:
        for bm, _ in bm_cache.values():
            bm.free()

    return violations


def audit_interior_window_obstructions(objs) -> list[str]:
    """Universal Interior Fixture vs. Architectural Window Clearance Audit (HARD QA ERROR).

    Detects solid interior wall-mounted appliances, range hoods, cabinets, racks, or counters
    that overlap the glazed interior daylight aperture of an architectural window or clerestory
    within `0.38 m` of the interior window face (blocking `>= 12 cm` in both tangent & Z and
    `>= 10%` of the window aperture area). Cleanly ignores intentional storefront window posters/neon!
    """
    violations: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    def _obj_world_aabb(o: bpy.types.Object) -> tuple[Vector, Vector]:
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        return (
            Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))),
        )

    # Locate architectural windows (excluding skylights, doors, coolers & glass furniture)
    windows: list[dict] = []
    wall_centers: list[Vector] = []
    for ob in meshes:
        if _is_wall_shell_candidate(ob):
            lo, hi = _obj_world_aabb(ob)
            wall_centers.append(0.5 * (lo + hi))
        wrole = str(ob.get("vf_window_role") or "").strip().lower()
        arole = _arch_role(ob)
        low = ob.name.lower()
        if wrole in ("window", "curtain_wall") or arole == "window":
            if "skylight" in low or arole == "skylight" or "transom" in low:
                continue
            lo, hi = _obj_world_aabb(ob)
            dims = hi - lo
            if dims.z < 0.35 or max(dims.x, dims.y) < 0.45:
                continue
            # Identify thin wall normal axis (X if dx < dy else Y)
            if dims.x < dims.y:
                axis = "X"
                u0, u1 = float(lo.y) + 0.06, float(hi.y) - 0.06
                n_lo, n_hi = float(lo.x), float(hi.x)
            else:
                axis = "Y"
                u0, u1 = float(lo.x) + 0.06, float(hi.x) - 0.06
                n_lo, n_hi = float(lo.y), float(hi.y)
            z0, z1 = float(lo.z) + 0.06, float(hi.z) - 0.06
            if u1 <= u0 + 0.15 or z1 <= z0 + 0.15:
                continue
            windows.append(
                {
                    "ob": ob,
                    "axis": axis,
                    "u0": u0,
                    "u1": u1,
                    "z0": z0,
                    "z1": z1,
                    "n_lo": n_lo,
                    "n_hi": n_hi,
                    "center": 0.5 * (lo + hi),
                }
            )

    if not windows:
        return []

    bldg_center = (
        sum(wall_centers, Vector((0.0, 0.0, 0.0))) / len(wall_centers)
        if wall_centers
        else sum((w["center"] for w in windows), Vector((0.0, 0.0, 0.0))) / len(windows)
    )

    # Determine interior-facing half-space for each window
    for w in windows:
        if w["axis"] == "X":
            w["in_sign"] = -1.0 if w["center"].x >= bldg_center.x else 1.0
            w["in_face"] = w["n_lo"] if w["in_sign"] < 0 else w["n_hi"]
        else:
            w["in_sign"] = -1.0 if w["center"].y >= bldg_center.y else 1.0
            w["in_face"] = w["n_lo"] if w["in_sign"] < 0 else w["n_hi"]

    skip_kw = (
        "shell", "wall", "plinth", "pilaster", "parapet", "coping", "canopy", "sign", "marquee",
        "awning", "poster", "neon", "bulb", "light", "lamp", "window", "glaz", "glass", "curtain", "storefront",
        "door", "transom", "skylight", "vent", "louver", "hvac", "roof", "site", "road", "sidewalk",
        "palm", "tree", "hedge", "botanical", "blind", "shade", "interior_arch", "floor", "ceiling",
        "trim", "conduit", "utilities",
    )
    fixture_objs: list[bpy.types.Object] = []
    for ob in meshes:
        if bool(ob.get("vf_window_decor")) or bool(ob.get("vf_is_bulb")):
            continue
        if _is_wall_shell_candidate(ob) or str(ob.get("vf_window_role") or ""):
            continue
        if str(ob.get("sc_role") or "").lower() in ("neon", "glass"):
            continue
        if str(ob.get("vf_asset_set") or "").lower() in ("signage", "lighting", "neon_bulbs", "hero", "bay_doors", "rooftop_hvac"):
            continue
        low = ob.name.lower()
        if any(k in low for k in skip_kw):
            continue
        fixture_objs.append(ob)

    for fob in fixture_objs:
        flo, fhi = _obj_world_aabb(fob)
        # Fast AABB pre-filter against each window
        cand_wins = []
        for w in windows:
            if fhi.z < w["z0"] + 0.10 or flo.z > w["z1"] - 0.10:
                continue
            if w["axis"] == "X":
                if fhi.y < w["u0"] + 0.10 or flo.y > w["u1"] - 0.10:
                    continue
                if w["in_sign"] < 0:
                    if flo.x > w["in_face"] + 0.06 or fhi.x < w["in_face"] - 0.38:
                        continue
                else:
                    if fhi.x < w["in_face"] - 0.06 or flo.x > w["in_face"] + 0.38:
                        continue
            else:
                if fhi.x < w["u0"] + 0.10 or flo.x > w["u1"] - 0.10:
                    continue
                if w["in_sign"] < 0:
                    if flo.y > w["in_face"] + 0.06 or fhi.y < w["in_face"] - 0.38:
                        continue
                else:
                    if fhi.y < w["in_face"] - 0.06 or flo.y > w["in_face"] + 0.38:
                        continue
            cand_wins.append(w)

        if not cand_wins:
            continue

        # Check individual solid islands of `fob` so unrelated islands (e.g. hanging ceiling rods) don't false-hit!
        bm = _world_bmesh(fob, dg=dg, evaluated=True)
        try:
            _, isls = _connected_islands_data(bm)
        finally:
            bm.free()

        for w in cand_wins:
            win_u_span = w["u1"] - w["u0"]
            win_z_span = w["z1"] - w["z0"]
            win_area = max(1e-6, win_u_span * win_z_span)
            for isl in isls:
                ilo, ihi = isl["lo"], isl["hi"]
                idims = isl["dims"]
                # Skip thin rods/wires/slender hangers (< 5 cm in two axes)
                if sorted((float(idims.x), float(idims.y), float(idims.z)))[1] < 0.055:
                    continue
                if w["axis"] == "X":
                    # Must sit on the INTERIOR side within 0.38 m of the window plane
                    if w["in_sign"] < 0:
                        if float(ilo.x) > w["in_face"] + 0.04 or float(ihi.x) < w["in_face"] - 0.38:
                            continue
                    else:
                        if float(ihi.x) < w["in_face"] - 0.04 or float(ilo.x) > w["in_face"] + 0.38:
                            continue
                    ov_u = min(float(ihi.y), w["u1"]) - max(float(ilo.y), w["u0"])
                else:
                    if w["in_sign"] < 0:
                        if float(ilo.y) > w["in_face"] + 0.04 or float(ihi.y) < w["in_face"] - 0.38:
                            continue
                    else:
                        if float(ihi.y) < w["in_face"] - 0.04 or float(ilo.y) > w["in_face"] + 0.38:
                            continue
                    ov_u = min(float(ihi.x), w["u1"]) - max(float(ilo.x), w["u0"])
                ov_z = min(float(ihi.z), w["z1"]) - max(float(ilo.z), w["z0"])
                if ov_u >= 0.14 and ov_z >= 0.14 and (ov_u * ov_z) / win_area >= 0.08:
                    violations.append(
                        f"{fob.name}: interior fixture overlaps glazed aperture of window {w['ob'].name} "
                        f"by {ov_u:.2f}m x {ov_z:.2f}m ({100.0 * (ov_u * ov_z) / win_area:.0f}% of window area — "
                        f"relocate window opening or shift fixture cleanly clear of glazing!)"
                    )
                    break

    return violations


def _build_radial_envelope_lookup(
    host_obs: list[bpy.types.Object],
    *,
    center_xy: tuple[float, float] = (0.0, 0.0),
    z_step: float = 0.25,
    angle_samples: int = 360,
    z_band: tuple[float, float] | None = None,
) -> tuple[list[float], list[float], float, float]:
    """Sample combined `r_out_min(z)` profile across `host_obs` via radial raycasting."""
    cx, cy = float(center_xy[0]), float(center_xy[1])
    dg = bpy.context.evaluated_depsgraph_get()
    all_verts: list[Vector] = []
    all_tris: list[tuple[int, int, int]] = []
    z_lo_all = float("inf")
    z_hi_all = float("-inf")
    r_max_all = 1.0

    for hob in host_obs:
        if hob is None or hob.type != "MESH" or hob.data is None:
            continue
        bm = _world_bmesh(hob, dg=dg, evaluated=True)
        try:
            if len(bm.faces) == 0:
                continue
            base = len(all_verts)
            for v in bm.verts:
                co = v.co.copy()
                all_verts.append(co)
                if co.z < z_lo_all:
                    z_lo_all = float(co.z)
                if co.z > z_hi_all:
                    z_hi_all = float(co.z)
                rr = math.hypot(float(co.x) - cx, float(co.y) - cy)
                if rr > r_max_all:
                    r_max_all = rr
            for f in bm.faces:
                if len(f.verts) >= 3:
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        all_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
        finally:
            bm.free()

    if not all_tris or z_lo_all >= z_hi_all:
        return [], [], 0.0, 0.0

    bvh = BVHTree.FromPolygons(all_verts, all_tris, epsilon=0.0)
    z0 = max(z_lo_all, float(z_band[0])) if z_band is not None else z_lo_all
    z1 = min(z_hi_all, float(z_band[1])) if z_band is not None else z_hi_all
    if z1 <= z0 + 1e-5:
        return [], [], z0, z1

    step = max(0.05, float(z_step))
    n_ang = max(72, int(angle_samples))
    max_probe = r_max_all + 2.0
    ang_vecs = [Vector((math.cos(math.tau * i / n_ang), math.sin(math.tau * i / n_ang), 0.0)) for i in range(n_ang)]

    zs: list[float] = []
    r_outs: list[float] = []
    cur_z = z0
    z_grid: list[float] = []
    while cur_z < z1 - 1e-6:
        z_grid.append(cur_z)
        cur_z += step
    if not z_grid or abs(z_grid[-1] - z1) > 1e-4:
        z_grid.append(z1)

    for zp in z_grid:
        slice_r_out: list[float] = []
        for dv in ang_vecs:
            cur_r = 0.05
            last_r = None
            for _ in range(24):
                orig = Vector((cx + dv.x * cur_r, cy + dv.y * cur_r, zp))
                loc, _nrm, _idx, dist = bvh.ray_cast(orig, dv, max_probe - cur_r)
                if loc is None or dist is None:
                    break
                last_r = cur_r + float(dist)
                cur_r = last_r + 1e-4
                if cur_r >= max_probe:
                    break
            if last_r is not None:
                slice_r_out.append(last_r)
        if slice_r_out:
            zs.append(float(zp))
            r_outs.append(float(min(slice_r_out)))
    return zs, r_outs, z0, z1


def _interp_radial_envelope(zs: list[float], r_vals: list[float], z: float) -> float | None:
    if not zs:
        return None
    if z <= zs[0]:
        return r_vals[0]
    if z >= zs[-1]:
        return r_vals[-1]
    lo, hi = 0, len(zs) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if zs[mid] <= z:
            lo = mid
        else:
            hi = mid
    dz = zs[hi] - zs[lo]
    if dz <= 1e-9:
        return min(r_vals[lo], r_vals[hi])
    t = (z - zs[lo]) / dz
    return r_vals[lo] + t * (r_vals[hi] - r_vals[lo])


def audit_interior_shell_containment(
    interior_objs,
    host_shell_obs,
    *,
    radial_margin_m: float = 0.015,
    center_xy: tuple[float, float] = (0.0, 0.0),
    z_band: tuple[float, float] | None = None,
    exclude_names=(),
    z_step: float = 0.25,
    angle_samples: int = 360,
) -> list[str]:
    """Audit interior objects against a cylindrical/conical/curved host shell's outer envelope `r_out_min(z)`.

    Flags ANY interior object vertex whose world radial distance from `center_xy` exceeds
    `r_out_min(z) - radial_margin_m`, reporting exact object name, offending vertex count,
    maximum overshoot in mm, and Z height — catching exterior shell poke-throughs automatically!
    """
    bpy.context.view_layer.update()
    host_list = (
        [host_shell_obs]
        if (host_shell_obs is not None and not isinstance(host_shell_obs, (list, tuple, set)))
        else list(host_shell_obs or ())
    )
    host_meshes = [o for o in host_list if o is not None and o.type == "MESH" and o.data is not None]
    if not host_meshes:
        return []

    int_list = (
        [interior_objs]
        if (interior_objs is not None and not isinstance(interior_objs, (list, tuple, set)))
        else list(interior_objs or ())
    )
    excl_set = {str(n) for n in (exclude_names or ())}
    host_set = set(host_meshes)
    int_meshes = [
        o for o in int_list
        if o is not None
        and o.type == "MESH"
        and o.data is not None
        and o not in host_set
        and o.name not in excl_set
        and not bool(o.get("vf_ignore_qa"))
    ]
    if not int_meshes:
        return []

    zs, r_out_mins, env_z0, env_z1 = _build_radial_envelope_lookup(
        host_meshes,
        center_xy=center_xy,
        z_step=z_step,
        angle_samples=angle_samples,
        z_band=z_band,
    )
    if not zs:
        return []

    cx, cy = float(center_xy[0]), float(center_xy[1])
    margin = max(0.0, float(radial_margin_m))
    dg = bpy.context.evaluated_depsgraph_get()
    violations: list[str] = []

    for ob in sorted(int_meshes, key=lambda o: o.name):
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            poke_cnt = 0
            max_over = 0.0
            worst_z = 0.0
            worst_r = 0.0
            worst_lim = 0.0
            for v in bm.verts:
                vz = float(v.co.z)
                if z_band is not None and (vz < float(z_band[0]) - 1e-4 or vz > float(z_band[1]) + 1e-4):
                    continue
                if vz < env_z0 - 1e-4 or vz > env_z1 + 1e-4:
                    continue
                r_env = _interp_radial_envelope(zs, r_out_mins, vz)
                if r_env is None:
                    continue
                r_lim = r_env - margin
                r_v = math.hypot(float(v.co.x) - cx, float(v.co.y) - cy)
                over = r_v - r_lim
                if over > 1e-4:
                    poke_cnt += 1
                    if over > max_over:
                        max_over = over
                        worst_z = vz
                        worst_r = r_v
                        worst_lim = r_lim
            if poke_cnt > 0:
                violations.append(
                    f"{ob.name}: exterior shell containment breach — {poke_cnt} vertex/vertices exceed "
                    f"host outer envelope r_out_min(z) - {margin * 1000.0:.1f}mm by up to "
                    f"{max_over * 1000.0:.1f}mm at Z={worst_z:.3f}m "
                    f"(r={worst_r:.4f}m > safe_limit={worst_lim:.4f}m)"
                )
        finally:
            bm.free()

    return violations


def _angle_in_deg_window(deg: float, start_deg: float, end_deg: float) -> bool:
    """Return True if angle `deg` lies inside circular CCW arc `[start_deg, end_deg]` (handles wrap-around)."""
    d = float(deg) % 360.0
    a0 = float(start_deg) % 360.0
    a1 = float(end_deg) % 360.0
    if a0 <= a1:
        return a0 <= d <= a1
    # Wrap-around window (e.g. [340, 20] or [-20, +20])
    return d >= a0 or d <= a1


def audit_shaft_enclosure_clearances(
    core_objs,
    shaft_obs,
    *,
    z_min: float | None = None,
    z_max: float | None = None,
    alcove_angle_range_deg: tuple[float, float] | None = None,
    min_clearance_m: float = 0.01,
    center_xy: tuple[float, float] = (0.0, 0.0),
) -> list[str]:
    """Verify curved/cylindrical interior core drums completely enclose rectangular structural shafts.

    Compares the structural shaft's outer vertices/edges (`r_shaft`) inside `[z_min, z_max]` against
    the enclosing core drum mesh(es) (`r_core`) at the same azimuth & Z height outside any explicit
    `alcove_angle_range_deg = (deg_start, deg_end)` doorway window — automatically catching grey
    rectangular elevator/stair shaft corners poking through circular core walls!
    """
    bpy.context.view_layer.update()
    core_list = (
        [core_objs]
        if (core_objs is not None and not isinstance(core_objs, (list, tuple, set)))
        else list(core_objs or ())
    )
    shaft_list = (
        [shaft_obs]
        if (shaft_obs is not None and not isinstance(shaft_obs, (list, tuple, set)))
        else list(shaft_obs or ())
    )
    core_meshes = [o for o in core_list if o is not None and o.type == "MESH" and o.data is not None]
    shaft_meshes = [o for o in shaft_list if o is not None and o.type == "MESH" and o.data is not None]
    if not shaft_meshes:
        return []

    cx, cy = float(center_xy[0]), float(center_xy[1])
    min_clr = max(0.0, float(min_clearance_m))
    dg = bpy.context.evaluated_depsgraph_get()

    # Build combined world-space BVH of all enclosing core drum objects
    c_verts: list[Vector] = []
    c_tris: list[tuple[int, int, int]] = []
    core_z_lo = float("inf")
    core_z_hi = float("-inf")
    core_r_max = 1.0
    for cob in core_meshes:
        bm_c = _world_bmesh(cob, dg=dg, evaluated=True)
        try:
            if len(bm_c.faces) == 0:
                continue
            base = len(c_verts)
            for v in bm_c.verts:
                co = v.co.copy()
                c_verts.append(co)
                core_z_lo = min(core_z_lo, float(co.z))
                core_z_hi = max(core_z_hi, float(co.z))
                core_r_max = max(core_r_max, math.hypot(float(co.x) - cx, float(co.y) - cy))
            for f in bm_c.faces:
                if len(f.verts) >= 3:
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        c_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
        finally:
            bm_c.free()

    if not c_tris:
        return ["audit_shaft_enclosure_clearances: core_objs contains no enclosing mesh geometry to wrap shaft_obs"]

    core_bvh = BVHTree.FromPolygons(c_verts, c_tris, epsilon=0.0)
    z0_eff = float(z_min) if z_min is not None else core_z_lo
    z1_eff = float(z_max) if z_max is not None else core_z_hi
    if z1_eff <= z0_eff + 1e-5:
        return []

    # Probe Z heights inside the overlap band (avoids grazing exact floor/ceiling cap boundary edges)
    z_inset = min(0.08, 0.15 * (z1_eff - z0_eff))
    n_z = max(3, min(12, int(round((z1_eff - z0_eff) / 0.5)) + 1))
    probe_zs = [
        (z0_eff + z_inset) + ((z1_eff - z_inset) - (z0_eff + z_inset)) * (k / float(max(1, n_z - 1)))
        for k in range(n_z)
    ]

    def _core_outer_radius_at(deg: float, z_val: float, r_probe_max: float) -> float | None:
        rad = math.radians(deg)
        dv = Vector((math.cos(rad), math.sin(rad), 0.0))
        cur_r = 0.05
        last_r = None
        for _ in range(24):
            orig = Vector((cx + dv.x * cur_r, cy + dv.y * cur_r, z_val))
            loc, _nrm, _idx, dist = core_bvh.ray_cast(orig, dv, r_probe_max - cur_r)
            if loc is None or dist is None:
                break
            last_r = cur_r + float(dist)
            cur_r = last_r + 1e-4
            if cur_r >= r_probe_max:
                break
        return last_r

    violations: list[str] = []
    for sob in sorted(shaft_meshes, key=lambda o: o.name):
        bm_s = _world_bmesh(sob, dg=dg, evaluated=True)
        try:
            # Sample vertices & edge crossings inside [z0_eff, z1_eff] to capture shaft corners cleanly
            sample_pts: list[tuple[float, float, float]] = []  # (r, deg, z)
            for v in bm_s.verts:
                vz = float(v.co.z)
                if z0_eff - 1e-3 <= vz <= z1_eff + 1e-3:
                    r_v = math.hypot(float(v.co.x) - cx, float(v.co.y) - cy)
                    if r_v > 0.05:
                        deg_v = math.degrees(math.atan2(float(v.co.y) - cy, float(v.co.x) - cx)) % 360.0
                        # Clamp Z slightly inside [z0_eff, z1_eff] so boundary verts still test enclosing core wall
                        z_test = max(z0_eff + z_inset, min(z1_eff - z_inset, vz))
                        sample_pts.append((r_v, deg_v, z_test))
            for zp in probe_zs:
                for e in bm_s.edges:
                    v0, v1 = e.verts[0].co, e.verts[1].co
                    if (v0.z <= zp <= v1.z or v1.z <= zp <= v0.z) and abs(v1.z - v0.z) > 1e-6:
                        t = (zp - v0.z) / (v1.z - v0.z)
                        p = v0.lerp(v1, t)
                        r_p = math.hypot(float(p.x) - cx, float(p.y) - cy)
                        if r_p > 0.05:
                            deg_p = math.degrees(math.atan2(float(p.y) - cy, float(p.x) - cx)) % 360.0
                            sample_pts.append((r_p, deg_p, zp))

            if not sample_pts:
                continue

            # Deduplicate near-identical (angle, z) corner probes keeping the outermost radius `r_shaft`
            buckets: dict[tuple[int, int], tuple[float, float, float]] = {}
            for r_p, deg_p, zp in sample_pts:
                if alcove_angle_range_deg is not None and _angle_in_deg_window(
                    deg_p, alcove_angle_range_deg[0], alcove_angle_range_deg[1]
                ):
                    continue
                bk = (int(round(deg_p * 2.0)) % 720, int(round(zp * 4.0)))
                prev = buckets.get(bk)
                if prev is None or r_p > prev[0]:
                    buckets[bk] = (r_p, deg_p, zp)

            breach_cnt = 0
            worst_shortfall = 0.0
            worst_info = None
            probe_lim = max(core_r_max, max(p[0] for p in sample_pts)) + 2.0

            for r_sh, deg_sh, zp in buckets.values():
                r_core = _core_outer_radius_at(deg_sh, zp, probe_lim)
                if r_core is None:
                    shortfall = r_sh + min_clr
                    breach_cnt += 1
                    if shortfall > worst_shortfall:
                        worst_shortfall = shortfall
                        worst_info = (r_sh, 0.0, deg_sh, zp, True)
                else:
                    clearance = r_core - r_sh
                    if clearance < min_clr - 1e-4:
                        shortfall = min_clr - clearance
                        breach_cnt += 1
                        if shortfall > worst_shortfall:
                            worst_shortfall = shortfall
                            worst_info = (r_sh, r_core, deg_sh, zp, False)

            if breach_cnt > 0 and worst_info is not None:
                r_sh, r_core, deg_sh, zp, is_uncovered = worst_info
                if is_uncovered:
                    violations.append(
                        f"{sob.name}: structural shaft corner exposed outside core drum enclosure "
                        f"({breach_cnt} sample(s); worst uncovered at deg={deg_sh:.1f}, Z={zp:.3f}m, "
                        f"r_shaft={r_sh:.4f}m — core drum must enclose outside alcove window!)"
                    )
                else:
                    actual_clr_mm = (r_core - r_sh) * 1000.0
                    violations.append(
                        f"{sob.name}: shaft corner pokes through or violates core enclosure clearance "
                        f"({breach_cnt} sample(s); worst at deg={deg_sh:.1f}, Z={zp:.3f}m: "
                        f"r_core={r_core:.4f}m vs r_shaft={r_sh:.4f}m -> clearance={actual_clr_mm:.1f}mm "
                        f"< required {min_clr * 1000.0:.1f}mm)"
                    )
        finally:
            bm_s.free()

    return violations


def audit_balustrade_continuity_and_duplicate_posts(
    objs,
    *,
    max_rail_post_lateral_offset_m: float = 0.003,
    min_post_spacing_m: float = 0.180,
    max_base_flange_overhang_m: float = 0.002,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`balustrade-joint-audit`): Catch duplicate posts, off-center rails & overhanging flanges (v3.2).

    Audits ALL balustrade / stair-rail / mezzanine-guard meshes TOGETHER (catching cross-object bugs!):
      1. Duplicate/crowded vertical posts spaced `< min_post_spacing_m` (`180 mm`) in XY at overlapping Z.
      2. Handrail centerline laterally eccentric `> max_rail_post_lateral_offset_m` (`3 mm`) from a post axis.
      3. Post base escutcheon/flange overhanging a floor/curb/coaming edge by `> max_base_flange_overhang_m` (`2 mm`).
    Fix via `vflib.arch.add_continuous_balustrade_bmesh(...)`.
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    lat_tol = max(0.001, float(max_rail_post_lateral_offset_m)) * sc
    min_sp = max(0.05, float(min_post_spacing_m)) * sc
    flange_tol = max(0.0005, float(max_base_flange_overhang_m)) * sc

    rail_kw = ("balustr", "handrail", "guardrail", "stair_rail", "mezz_rail", "railing", "banister", "newel")
    support_kw = ("floor", "deck", "slab", "stair", "tread", "landing", "coaming", "curb", "mezzanine", "terrazzo", "plinth")

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
    ]
    if not meshes:
        return []

    bal_obs = [
        o for o in meshes
        if _arch_role(o) in ("balustrade", "railing", "handrail")
        or any(k in o.name.lower() for k in rail_kw)
    ]
    if not bal_obs:
        return []

    bal_set = set(bal_obs)
    support_obs = [
        o for o in meshes
        if o not in bal_set
        and (
            _arch_role(o) in ("floor", "slab", "plinth", "site_pavement")
            or any(k in o.name.lower() for k in support_kw)
        )
    ]

    # Build combined support BVH for post base-flange curb overhang checks
    sup_verts: list[Vector] = []
    sup_tris: list[tuple[int, int, int]] = []
    for sob in support_obs:
        bm_s = _world_bmesh(sob, dg=dg, evaluated=True)
        try:
            base = len(sup_verts)
            for v in bm_s.verts:
                sup_verts.append(v.co.copy())
            for f in bm_s.faces:
                if len(f.verts) >= 3:
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        sup_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
        finally:
            bm_s.free()
    support_bvh = BVHTree.FromPolygons(sup_verts, sup_tris, epsilon=0.0) if sup_tris else None

    posts: list[dict] = []
    rail_sample_pts: list[Vector] = []
    bm_list: list[tuple[bpy.types.Object, bmesh.types.BMesh]] = []
    violations: list[str] = []

    try:
        for bob in bal_obs:
            bm = _world_bmesh(bob, dg=dg, evaluated=True)
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            bm_list.append((bob, bm))
            _, isls = _connected_islands_data(bm)

            for isl in isls:
                d = isl["dims"]
                iverts = [bm.verts[vi].co for vi in isl["verts"]]
                if len(iverts) < 8:
                    continue
                z_lo, z_hi = float(isl["lo"].z), float(isl["hi"].z)
                dz = float(d.z)
                d_xy = max(float(d.x), float(d.y))

                # Classify vertical post vs handrail run
                if 0.40 * sc <= dz <= 1.80 * sc and 0.016 * sc <= d_xy <= 0.22 * sc and (dz / max(d_xy, 1e-5)) >= 3.0:
                    bot_pts = [p for p in iverts if p.z <= z_lo + 0.06 * dz]
                    top_pts = [p for p in iverts if p.z >= z_hi - 0.06 * dz]
                    mid_pts = [p for p in iverts if z_lo + 0.25 * dz <= p.z <= z_lo + 0.75 * dz]
                    if len(bot_pts) >= 4 and len(top_pts) >= 4:
                        c_b = sum(bot_pts, Vector((0.0, 0.0, 0.0))) / float(len(bot_pts))
                        c_t = sum(top_pts, Vector((0.0, 0.0, 0.0))) / float(len(top_pts))
                        ax = c_t - c_b
                        if ax.length >= 0.35 * sc and abs(float(ax.normalized().z)) >= 0.94:
                            c_m = (
                                sum(mid_pts, Vector((0.0, 0.0, 0.0))) / float(len(mid_pts))
                                if mid_pts
                                else 0.5 * (c_b + c_t)
                            )
                            base_ring = [p for p in iverts if p.z <= z_lo + 0.004 * sc]
                            if len(base_ring) < 4:
                                base_ring = bot_pts
                            ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                            z_id, z_lbl = dominant_zone_for_faces(bob, bm, ifaces)
                            posts.append({
                                "ob": bob.name,
                                "cx": float(c_m.x),
                                "cy": float(c_m.y),
                                "z_bot": z_lo,
                                "z_top": z_hi,
                                "base_pts": base_ring,
                                "top_pt": Vector((c_m.x, c_m.y, z_hi)),
                                "zone_id": z_id,
                                "zone_lbl": z_lbl,
                            })
                            continue

                # Handrail run: horizontal/sloped elongated tube/bar (`max_xy >= 0.35 m`, slender cross-section)
                if d_xy >= 0.35 * sc:
                    # Sample edges densely (every <= 30 mm) so even coarse 0.35 m chord tubes have exact points above posts!
                    ifaces_r = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                    seen_re: set[int] = set()
                    for f_r in ifaces_r:
                        for e_r in f_r.edges:
                            if e_r.index in seen_re:
                                continue
                            seen_re.add(e_r.index)
                            va_co, vb_co = e_r.verts[0].co, e_r.verts[1].co
                            elen = float((vb_co - va_co).length)
                            if elen <= 0.030 * sc:
                                rail_sample_pts.append(va_co)
                            else:
                                n_sub = min(24, max(2, int(math.ceil(elen / (0.025 * sc)))))
                                for ks in range(n_sub + 1):
                                    rail_sample_pts.append(va_co.lerp(vb_co, ks / float(n_sub)))

        # ---- Check 1: Cross-object & intra-object Duplicate / Crowded Vertical Posts ----
        for i in range(len(posts)):
            pa = posts[i]
            for j in range(i + 1, len(posts)):
                pb = posts[j]
                if min(pa["z_top"], pb["z_top"]) <= max(pa["z_bot"], pb["z_bot"]) + 0.20 * sc:
                    continue
                d_xy = math.hypot(pa["cx"] - pb["cx"], pa["cy"] - pb["cy"])
                if d_xy < min_sp:
                    mid_pt = Vector((
                        0.5 * (pa["cx"] + pb["cx"]),
                        0.5 * (pa["cy"] + pb["cy"]),
                        0.5 * (pa["z_bot"] + pa["z_top"]),
                    ))
                    cen_mm = world_pt_to_mm(mid_pt)
                    _, bbox_mm = points_world_centroid_and_bbox_mm([pa["top_pt"], pb["top_pt"]])
                    obj_lbl = f"{pa['ob']}<->{pb['ob']}" if pa["ob"] != pb["ob"] else pa["ob"]
                    violations.append(
                        f"DUPLICATE / CROWDED BALUSTRADE POSTS on {obj_lbl}: posts separated by only "
                        f"{d_xy / sc * 1000.0:.1f}mm in XY (< {min_post_spacing_m * 1000.0:.0f}mm min) — "
                        f"merge stair/mezzanine transition into ONE shared corner newel post via "
                        f"vflib.arch.add_continuous_balustrade_bmesh!"
                        + format_zone_tag(pa["zone_lbl"], cen_mm)
                    )
                    emit_diagnostic(
                        audit="balustrade-joint-audit",
                        severity="error",
                        obj_name=obj_lbl,
                        zone=pa["zone_lbl"],
                        zone_ids=[pa["zone_id"]] if pa["zone_id"] > 0 else [],
                        count=2,
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"duplicate balustrade posts spaced {d_xy / sc * 1000.0:.1f}mm apart",
                    )

        # ---- Check 2: Handrail-to-Post Lateral Eccentricity (> 3 mm) ----
        if rail_sample_pts:
            win_xy = 0.14 * sc
            slice_half = 0.045 * sc
            for p in posts:
                px, py, zt = p["cx"], p["cy"], p["z_top"]
                near = [
                    q for q in rail_sample_pts
                    if abs(float(q.x) - px) <= win_xy
                    and abs(float(q.y) - py) <= win_xy
                    and (zt - 0.02 * sc) <= float(q.z) <= (zt + 0.14 * sc)
                ]
                if len(near) < 12:
                    continue
                # Fit local horizontal rail tangent `u_tan` and transverse normal `u_lat` via 2D PCA
                u_tan, u_lat = _principal_xy_axes(near)
                # Restrict to the tight cross-section band directly over `(px, py)` along `u_tan`
                p2 = Vector((px, py, 0.0))
                band = [q for q in near if abs(float((Vector((q.x, q.y, 0.0)) - p2).dot(u_tan))) <= slice_half]
                if len(band) < 8:
                    continue
                # Symmetric circular rail tube's mean transverse coordinate IS its exact centerline!
                lat_vals = [float((Vector((q.x, q.y, 0.0)) - p2).dot(u_lat)) for q in band]
                lat_span = max(lat_vals) - min(lat_vals)
                if not (0.015 * sc <= lat_span <= 0.12 * sc):
                    continue
                lat_offset = abs(0.5 * (min(lat_vals) + max(lat_vals)))
                if lat_offset > lat_tol:
                    cen_mm = world_pt_to_mm(p["top_pt"])
                    _, bbox_mm = points_world_centroid_and_bbox_mm(band)
                    violations.append(
                        f"OFF-CENTER HANDRAIL-TO-POST JOINT on '{p['ob']}': handrail centerline is laterally "
                        f"offset {lat_offset / sc * 1000.0:.1f}mm from post axis (> {max_rail_post_lateral_offset_m * 1000.0:.1f}mm max) — "
                        f"snap post XY onto rail centerline with centered saddle-neck stem via "
                        f"vflib.arch.add_continuous_balustrade_bmesh!"
                        + format_zone_tag(p["zone_lbl"], cen_mm)
                    )
                    emit_diagnostic(
                        audit="balustrade-joint-audit",
                        severity="error",
                        obj_name=p["ob"],
                        zone=p["zone_lbl"],
                        zone_ids=[p["zone_id"]] if p["zone_id"] > 0 else [],
                        count=1,
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"handrail laterally offset {lat_offset / sc * 1000.0:.1f}mm from post centerline",
                    )

        # ---- Check 3: Post Base Flange / Escutcheon Curb Overhang (> 2 mm) ----
        if support_bvh is not None:
            dn_v = Vector((0.0, 0.0, -1.0))
            for p in posts:
                bpts = p["base_pts"]
                if len(bpts) < 4:
                    continue
                c_b = Vector((p["cx"], p["cy"], p["z_bot"]))
                sup_pts: list[Vector] = []
                unsup_pts: list[Vector] = []
                for bp in bpts:
                    dv = Vector((bp.x - c_b.x, bp.y - c_b.y, 0.0))
                    if dv.length < 0.005 * sc:
                        continue
                    pt_in = bp - dv.normalized() * min(0.0005 * sc, 0.05 * dv.length)
                    loc, _nrm, _idx, _dist = support_bvh.ray_cast(
                        Vector((pt_in.x, pt_in.y, p["z_bot"] + 0.020 * sc)), dn_v, 0.055 * sc
                    )
                    if loc is not None:
                        sup_pts.append(bp)
                    else:
                        unsup_pts.append(bp)

                if sup_pts and unsup_pts:
                    max_ov = max(
                        min(math.hypot(float(pu.x - ps.x), float(pu.y - ps.y)) for ps in sup_pts)
                        for pu in unsup_pts
                    )
                    if max_ov > flange_tol:
                        cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(unsup_pts)
                        violations.append(
                            f"OVERHANGING BALUSTRADE POST BASE FLANGE on '{p['ob']}': base escutcheon overhangs "
                            f"floor/coaming edge by {max_ov / sc * 1000.0:.1f}mm (> {max_base_flange_overhang_m * 1000.0:.1f}mm max) — "
                            f"seat post flange 100% inside curb bounds via vflib.arch.add_continuous_balustrade_bmesh!"
                            + format_zone_tag(p["zone_lbl"], cen_mm)
                        )
                        emit_diagnostic(
                            audit="balustrade-joint-audit",
                            severity="error",
                            obj_name=p["ob"],
                            zone=p["zone_lbl"],
                            zone_ids=[p["zone_id"]] if p["zone_id"] > 0 else [],
                            count=len(unsup_pts),
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"post base flange overhangs curb by {max_ov / sc * 1000.0:.1f}mm",
                        )
    finally:
        for _, bm in bm_list:
            bm.free()

    return violations


def audit_cantilevered_plaques_and_sill_gaps(
    objs,
    *,
    max_plaque_overhang_m: float = 0.008,
    max_plaque_hover_m: float = 0.025,
    max_sill_mullion_gap_m: float = 0.003,
    max_unbaffled_sill_slot_m: float = 0.025,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`plaque-and-sill-audit`): Catch cantilevered sill plaques, sloped mullion gaps & unbaffled trenches (v3.2).

    Detects:
      1. Sill/ledge-mounted orientation plaques overhanging host sill edge `> 8 mm` or hovering `> 25 mm` above sill.
      2. Inclined structural mullions/piers whose bottom end-cap leaves an oblique triangular air gap `> 3 mm`
         above a horizontal sill instead of seating on a horizontal mitered plinth shoe.
      3. Open unbaffled sill ventilation trenches deeper & wider than `25 mm` lacking shallow plenum baffles/louvers.
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    ov_tol = max(0.002, float(max_plaque_overhang_m)) * sc
    hover_tol = max(0.005, float(max_plaque_hover_m)) * sc
    mul_gap_tol = max(0.001, float(max_sill_mullion_gap_m)) * sc
    slot_tol = max(0.010, float(max_unbaffled_sill_slot_m)) * sc

    plaque_kw = ("plaque", "info_board", "panorama_board", "orientation_board", "reading_panel", "placard", "sill_sign")
    sill_kw = ("sill", "ledge", "convector", "window_sill", "parapet_sill", "trench", "grille")
    mullion_kw = ("mullion", "pier", "window_frame", "facade_rib", "window_strut", "dome_rib")

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
    ]
    if not meshes:
        return []

    plaque_obs = [
        o for o in meshes
        if not bool(o.get("vf_allow_cantilever"))
        and (_arch_role(o) == "sill_plaque" or any(k in o.name.lower() for k in plaque_kw))
    ]
    sill_obs = [
        o for o in meshes
        if _arch_role(o) in ("sill", "window_sill", "floor")
        or any(k in o.name.lower() for k in sill_kw)
    ]
    mullion_obs = [
        o for o in meshes
        if _arch_role(o) in ("mullion", "curtain_wall")
        or any(k in o.name.lower() for k in mullion_kw)
    ]
    if not plaque_obs and not sill_obs and not mullion_obs:
        return []

    # Build combined sill-support BVH (sills + floors + ledges + counters; excluding plaques themselves)
    # Use ONLY upward-facing sill/support triangles (`normal.z >= 0.45`) so raycasting downward NEVER
    # gets blocked by a louver bar's side face or underside face!
    plaque_set = set(plaque_obs)
    sup_cand_obs = list(sill_obs)
    for o in meshes:
        if o in plaque_set or o in sup_cand_obs:
            continue
        low = o.name.lower()
        if any(k in low for k in ("counter", "desk", "bench", "parapet", "curb", "deck")):
            sup_cand_obs.append(o)

    sup_verts: list[Vector] = []
    sup_tris: list[tuple[int, int, int]] = []
    bm_sill_cache: list[tuple[bpy.types.Object, bmesh.types.BMesh]] = []
    sill_set = set(sill_obs)
    violations: list[str] = []

    try:
        for sob in sup_cand_obs:
            bm_s = _world_bmesh(sob, dg=dg, evaluated=True)
            bm_s.verts.ensure_lookup_table()
            bm_s.faces.ensure_lookup_table()
            bm_s.normal_update()
            if sob in sill_set:
                bm_sill_cache.append((sob, bm_s))
            base = len(sup_verts)
            for v in bm_s.verts:
                sup_verts.append(v.co.copy())
            for f in bm_s.faces:
                if len(f.verts) >= 3 and f.normal.length > 0.5 and float(f.normal.z) >= 0.45:
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        sup_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
            if sob not in sill_set:
                bm_s.free()

        sup_bvh = BVHTree.FromPolygons(sup_verts, sup_tris, epsilon=0.0) if sup_tris else None
        dn_v = Vector((0.0, 0.0, -1.0))
        up_v = Vector((0.0, 0.0, 1.0))

        # ---- Check A: Cantilevered / Hovering Sill Plaques ----
        if sup_bvh is not None:
            for pob in plaque_obs:
                bm_p = _world_bmesh(pob, dg=dg, evaluated=True)
                try:
                    bm_p.verts.ensure_lookup_table()
                    bm_p.faces.ensure_lookup_table()
                    _, isls = _connected_islands_data(bm_p)
                    for isl in isls:
                        d = isl["dims"]
                        if max(float(d.x), float(d.y)) < 0.10 * sc or float(d.z) > 0.50 * sc:
                            continue
                        # Skip slender pedestal stems (`max_xy < 0.08 m`)
                        if min(float(d.x), float(d.y)) < 0.04 * sc and max(float(d.x), float(d.y)) < 0.08 * sc:
                            continue
                        ifaces = [bm_p.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm_p.faces)]
                        # Ignore strictly vertical wall-mounted signs (no angled/horizontal face area)
                        non_vert_a = sum(float(f.calc_area()) for f in ifaces if abs(float(f.normal.z)) >= 0.20)
                        tot_a = max(1e-8, sum(float(f.calc_area()) for f in ifaces))
                        if (non_vert_a / tot_a) < 0.15:
                            continue

                        iverts = [bm_p.verts[vi].co for vi in isl["verts"]]
                        sup_pts: list[Vector] = []
                        unsup_pts: list[Vector] = []
                        min_hover_gap = float("inf")
                        for vco in iverts:
                            loc, nrm, _idx, dist = sup_bvh.ray_cast(
                                Vector((vco.x, vco.y, vco.z + 0.015 * sc)), dn_v, 0.30 * sc
                            )
                            if loc is not None and nrm is not None and float(nrm.z) >= 0.50:
                                sup_pts.append(vco)
                                gap_z = float(vco.z - loc.z)
                                if gap_z < min_hover_gap:
                                    min_hover_gap = gap_z
                            else:
                                unsup_pts.append(vco)

                        if not sup_pts:
                            continue
                        z_id, z_lbl = dominant_zone_for_faces(pob, bm_p, ifaces)
                        if unsup_pts:
                            max_ov = max(
                                min(math.hypot(float(pu.x - ps.x), float(pu.y - ps.y)) for ps in sup_pts)
                                for pu in unsup_pts
                            )
                            if max_ov > ov_tol:
                                cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(unsup_pts)
                                violations.append(
                                    f"CANTILEVERED SILL PLAQUE OVERHANG on '{pob.name}': plaque overhangs host sill "
                                    f"by {max_ov / sc * 1000.0:.1f}mm (> {max_plaque_overhang_m * 1000.0:.1f}mm max) — "
                                    f"author sill-contained plaques via vflib.arch.add_flush_mounted_plaque_bmesh!"
                                    + format_zone_tag(z_lbl, cen_mm)
                                )
                                emit_diagnostic(
                                    audit="plaque-and-sill-audit",
                                    severity="error",
                                    obj_name=pob.name,
                                    zone=z_lbl,
                                    zone_ids=[z_id] if z_id > 0 else [],
                                    count=len(unsup_pts),
                                    centroid_mm=cen_mm,
                                    bbox_mm=bbox_mm,
                                    detail=f"plaque cantilevers {max_ov / sc * 1000.0:.1f}mm past sill edge",
                                )
                                continue
                        if min_hover_gap > hover_tol and min_hover_gap < 0.25 * sc:
                            cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(ifaces)
                            violations.append(
                                f"HOVERING SILL PLAQUE on '{pob.name}': lowest edge floats "
                                f"{min_hover_gap / sc * 1000.0:.1f}mm above host sill (> {max_plaque_hover_m * 1000.0:.1f}mm max) — "
                                f"seat flush via vflib.arch.add_flush_mounted_plaque_bmesh!"
                                + format_zone_tag(z_lbl, cen_mm)
                            )
                            emit_diagnostic(
                                audit="plaque-and-sill-audit",
                                severity="error",
                                obj_name=pob.name,
                                zone=z_lbl,
                                zone_ids=[z_id] if z_id > 0 else [],
                                count=1,
                                centroid_mm=cen_mm,
                                bbox_mm=bbox_mm,
                                detail=f"plaque hovers {min_hover_gap / sc * 1000.0:.1f}mm above sill",
                            )
                finally:
                    bm_p.free()

        # ---- Check B: Tilted Window Mullion Oblique Base Wedge Gap Above Sill ----
        if sup_bvh is not None:
            for mob in mullion_obs:
                if mob in sill_set:
                    continue
                bm_m = _world_bmesh(mob, dg=dg, evaluated=True)
                try:
                    bm_m.verts.ensure_lookup_table()
                    bm_m.faces.ensure_lookup_table()
                    _, isls = _connected_islands_data(bm_m)
                    for isl in isls:
                        if float(isl["dims"].z) < 0.40 * sc:
                            continue
                        z_lo = float(isl["lo"].z)
                        ifaces = [bm_m.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm_m.faces)]
                        # Collect bottom end-cap vertices (`n.z < -0.50` in lowest 10 cm of mullion)
                        bot_cap_pts: list[Vector] = []
                        for f in ifaces:
                            if float(f.normal.z) < -0.50 and float(f.calc_center_median().z) <= z_lo + 0.10 * sc:
                                for v in f.verts:
                                    bot_cap_pts.append(v.co)
                        if len(bot_cap_pts) < 3:
                            continue
                        gaps: list[tuple[float, Vector]] = []
                        for bp in bot_cap_pts:
                            loc, nrm, _idx, _dist = sup_bvh.ray_cast(
                                Vector((bp.x, bp.y, bp.z + 0.04 * sc)), dn_v, 0.14 * sc
                            )
                            if loc is not None and nrm is not None and float(nrm.z) >= 0.70:
                                gaps.append((float(bp.z - loc.z), bp))
                        if len(gaps) < 3:
                            continue
                        min_g = min(g for g, _ in gaps)
                        max_g = max(g for g, _ in gaps)
                        # Tilted un-mitered mullion: one side touches/embeds sill (<= 3 mm), opposite lifts > mul_gap_tol!
                        if min_g <= 0.003 * sc and max_g > mul_gap_tol and (max_g - min_g) > mul_gap_tol:
                            high_pts = [pt for g, pt in gaps if g > mul_gap_tol]
                            z_id, z_lbl = dominant_zone_for_faces(mob, bm_m, ifaces)
                            cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(high_pts)
                            violations.append(
                                f"SLOPED MULLION SILL WEDGE GAP on '{mob.name}': bottom end-cap leaves "
                                f"{max_g / sc * 1000.0:.1f}mm oblique air gap above sill (> {max_sill_mullion_gap_m * 1000.0:.1f}mm max) — "
                                f"seat tilted mullions on a horizontal mitered plinth shoe via "
                                f"vflib.arch.add_sloped_mullion_plinth_bmesh!"
                                + format_zone_tag(z_lbl, cen_mm)
                            )
                            emit_diagnostic(
                                audit="plaque-and-sill-audit",
                                severity="error",
                                obj_name=mob.name,
                                zone=z_lbl,
                                zone_ids=[z_id] if z_id > 0 else [],
                                count=len(high_pts),
                                centroid_mm=cen_mm,
                                bbox_mm=bbox_mm,
                                detail=f"sloped mullion leaves {max_g / sc * 1000.0:.1f}mm wedge gap above sill",
                            )
                            break
                finally:
                    bm_m.free()

        # ---- Check C: Deep Unbaffled Sill Ventilation Trenches (> 25 mm wide & deep) ----
        for sob, bm_s in bm_sill_cache:
            if bool(sob.get("vf_vent_backed")):
                continue
            up_faces = [f for f in bm_s.faces if f.normal.length > 0.5 and float(f.normal.z) >= 0.92 and float(f.calc_area()) >= 1e-4 * sc * sc]
            if len(up_faces) < 2:
                continue
            # Identify primary top sill deck elevation (highest Z cluster with significant area)
            z_hi_s = max(float(f.calc_center_median().z) for f in up_faces)
            z_lo_s = min(float(f.calc_center_median().z) for f in up_faces)
            if (z_hi_s - z_lo_s) <= slot_tol:
                continue
            # Build BVH of this sill to check if deep recessed upward-facing trough floors have louver slats overhead
            s_bvh = BVHTree.FromBMesh(bm_s, epsilon=0.0)
            deep_open_pts: list[Vector] = []
            max_depth_seen = 0.0
            for f in up_faces:
                fc = f.calc_center_median()
                depth = z_hi_s - float(fc.z)
                if depth <= slot_tol:
                    continue
                # Must have minimum lateral span > slot_tol (skip thin chamfer bevels)
                xs = [float(v.co.x) for v in f.verts]
                ys = [float(v.co.y) for v in f.verts]
                f_area = float(f.calc_area())
                f_span = max(max(xs) - min(xs), max(ys) - min(ys), 1e-5)
                f_width = f_area / f_span
                if f_width <= slot_tol:
                    continue
                # Confirm it sits inside a recessed trough (not an unrelated exterior step-down):
                # check if a louver/baffle sits above `fc` within `[z_hi_s - slot_tol, z_hi_s + 0.01*sc]`
                hit_top, _, _, _ = s_bvh.ray_cast(
                    Vector((fc.x, fc.y, float(fc.z) + 0.002 * sc)), up_v, depth + 0.015 * sc
                )
                if hit_top is None:
                    # Also verify vertical trench side wall exists nearby horizontally (within 0.25*sc)
                    side_hits = 0
                    for d_xy in (Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0)), Vector((0, -1, 0))):
                        hl, _, _, _ = s_bvh.ray_cast(
                            Vector((fc.x, fc.y, float(fc.z) + 0.5 * depth)), d_xy, 0.25 * sc
                        )
                        if hl is not None:
                            side_hits += 1
                    if side_hits >= 2:
                        deep_open_pts.append(fc)
                        if depth > max_depth_seen:
                            max_depth_seen = depth
            if deep_open_pts:
                z_id, z_lbl = dominant_zone_for_faces(sob, bm_s, up_faces)
                cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(deep_open_pts)
                violations.append(
                    f"UNBAFFLED DEEP SILL TRENCH on '{sob.name}': open recessed slot {max_depth_seen / sc * 1000.0:.1f}mm "
                    f"deep with > {max_unbaffled_sill_slot_m * 1000.0:.0f}mm unslatted opening — close with shallow "
                    f"<= 22mm recessed plenum baffle + flush louver bars via vflib.arch.add_sloped_mullion_plinth_bmesh!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="plaque-and-sill-audit",
                    severity="error",
                    obj_name=sob.name,
                    zone=z_lbl,
                    zone_ids=[z_id] if z_id > 0 else [],
                    count=len(deep_open_pts),
                    centroid_mm=cen_mm,
                    bbox_mm=bbox_mm,
                    detail=f"unbaffled sill trench {max_depth_seen / sc * 1000.0:.1f}mm deep",
                )
    finally:
        for _, bm_s in bm_sill_cache:
            bm_s.free()

    return violations
