"""Monolithic frame integrity & 5-frame sectional bay door audits (`vflib._integrity.arch_frames_doors`)."""
from __future__ import annotations

import json
import math
import os
import sys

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


def _is_tiny_hardware_island(ob: bpy.types.Object, bm: bmesh.types.BMesh, isl: dict) -> bool:
    """Return True for optional tiny lockstrike / hardware plates (`< 0.03 m`) tagged hardware."""
    d = isl["dims"]
    if max(float(d.x), float(d.y), float(d.z)) >= 0.030:
        return False
    if _arch_role(ob) == "hardware":
        return True
    faces = isl.get("faces") or []
    if not faces:
        return False
    hw_kw = ("hardware", "strike", "latch", "lock", "hinge_pin")
    for fi in faces:
        mi = bm.faces[fi].material_index
        if 0 <= mi < len(ob.material_slots):
            mat = ob.material_slots[mi].material
            if mat is not None and any(k in mat.name.lower() for k in hw_kw):
                return True
    return False


def audit_frame_integrity(
    objs,
    wall_objs=None,
    *,
    allow_split_glass: bool = True,
) -> list[str]:
    """Audit monolithic hard-surface integrity of EVERY window, curtain wall, hinged door frame,
    monolithic portal frame, skylight frame, and architectural louver wall vent.

    Hard QA Error gates:
    A. Stacked-Box Frame & Watertight Manifold Check:
       - Non-glass structural frame geometry on every window, curtain wall, hinged door frame,
         portal frame, skylight, and louver wall vent MUST form 1 single monolithic welded island
         (excluding enclosed glass panes when `allow_split_glass=True`, separately hinged door
         leaves, and optional `< 30 mm` lockstrike plates tagged `vf_arch_role == "hardware"`).
       - Multi-opening untagged meshes (e.g. grouped `Skylights`) cluster spatially (`margin=0.20`)
         using glass islands as bridges so each skylight/opening enforces `<= 1` frame island.
       - Every targeted monolithic `door_frame`, `window`, `wall_vent`, `portal_frame`, and
         `skylight` object MUST have `non_manifold_edges == 0` (0 boundary tears).
       - Every `portal_frame` with vertical jamb legs sitting adjacent to a floor/ground slab MUST
         ground cleanly (`min_z <= z_floor + 2.0 mm`, zero floating portal jambs).
    B. Louver Vent Tunnel & Blade-to-Jamb / Wall-Seal Check:
       - Casts BOTH straight front-to-back normal rays (`5x5`+ grid) AND angled rays along
         `±blade_pitch` (`±25°`, `±32°`, `±40°`) through every louver vent clear opening:
         flags any see-through hollow vent lacking recessed acoustic/weather plenum backing!
       - Checks louver blade-to-jamb gaps (`> 2.5 mm`) and vent-to-wall perimeter gaps (`> 2.0 mm`).
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    def _is_bay_door(ob: bpy.types.Object) -> bool:
        b_role = str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "").strip().lower()
        low = ob.name.lower()
        return (
            b_role in ("frame", "glass", "track")
            or ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_bay_door"))
            or any(k in low for k in ("baydoor", "bay_door", "garage_door"))
        )

    def _is_door_leaf(ob: bpy.types.Object) -> bool:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        return (
            d_role in ("leaf", "leaf_glass")
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_door_leaf_glass"))
            or bool(ob.get("vf_door_hardware"))
        )

    non_win_excl = (
        "table", "desk", "counter", "display", "pedestal", "cabinet", "shelf",
        "lamp", "light", "bulb", "neon", "sign", "vehicle", "car", "lift",
        "chair", "stool", "banquette", "umbrella", "wheel", "brake", "hvac",
        "palm", "botanical", "hedge", "street", "road", "sidewalk",
        "awning", "canopy", "marquee",
    )

    door_frame_obs: list[bpy.types.Object] = []
    window_obs: list[bpy.types.Object] = []
    vent_obs: list[bpy.types.Object] = []
    portal_frame_obs: list[bpy.types.Object] = []
    portal_grounding_set: set[bpy.types.Object] = set()
    skylight_obs: list[bpy.types.Object] = []

    for ob in meshes:
        low = ob.name.lower()
        role = _arch_role(ob)
        is_portal_explicit = (
            role == "portal_frame"
            or any(k in low for k in ("portal_frame", "bay_portal"))
        )
        if (_is_bay_door(ob) and not is_portal_explicit) or _is_door_leaf(ob):
            continue
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        w_role = str(ob.get("vf_window_role") or "").strip().lower()
        w_id = str(ob.get("vf_window_id") or "").strip()
        d_id = str(ob.get("vf_door_id") or "").strip()
        cls = str(ob.get("vf_detail_class") or "").strip().lower()

        if role in ("wall_vent", "louver_vent") or (
            any(k in low for k in ("louvervent", "wallvent", "louver_vent", "wall_vent", "louvre_vent"))
            and not any(ex in low for ex in ("hvac", "wheel", "brake", "trench", "grate"))
        ):
            vent_obs.append(ob)
            continue

        if (
            d_role == "frame"
            or bool(ob.get("vf_door_frame"))
            or (d_id and "frame" in low)
            or ("door" in low and "frame" in low)
        ):
            door_frame_obs.append(ob)
            continue

        if role == "skylight" or w_role == "skylight" or (
            "skylight" in low and not any(ex in low for ex in non_win_excl if ex != "light")
        ):
            skylight_obs.append(ob)
            continue

        if is_portal_explicit:
            portal_frame_obs.append(ob)
            portal_grounding_set.add(ob)
            continue

        if w_id or w_role in ("window", "curtain_wall"):
            window_obs.append(ob)
            continue

        if not any(ex in low for ex in non_win_excl):
            if cls == "glazing" or any(k in low for k in ("glaz", "window", "curtain", "storefront", "transom")):
                window_obs.append(ob)
                continue

        if bool(ob.get("vf_monolithic_frame")):
            portal_frame_obs.append(ob)

    if not door_frame_obs and not window_obs and not vent_obs and not portal_frame_obs and not skylight_obs:
        return []

    target_set = set(door_frame_obs) | set(window_obs) | set(vent_obs) | set(portal_frame_obs) | set(skylight_obs)

    # Optional wall BVH for louver vent wall-perimeter seal checks
    wall_bvh = None
    if vent_obs:
        if wall_objs is not None:
            wall_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in target_set]
        else:
            wall_cands = [o for o in meshes if o not in target_set and _is_wall_shell_candidate(o)]
        w_verts: list[Vector] = []
        w_tris: list[tuple[int, int, int]] = []
        for wob in wall_cands:
            bm_w = _world_bmesh(wob, dg=dg, evaluated=True)
            try:
                base = len(w_verts)
                w_verts.extend(v.co.copy() for v in bm_w.verts)
                for f in bm_w.faces:
                    if len(f.verts) >= 3:
                        v0 = base + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            w_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
            finally:
                bm_w.free()
        if w_tris:
            wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0)

    # Optional floor / site slab BVH for portal_frame vertical jamb grounding checks
    floor_bvh = None
    floor_tri_owner: list[str] = []
    if portal_grounding_set:
        floor_excl = (
            "roof", "ceiling", "parapet", "canopy", "marquee", "awning", "plinth",
            "pilaster", "coping", "door", "window", "glaz", "curtain", "vent", "louver",
            "hvac", "sign", "lamp", "light", "pole", "bulb", "neon", "bollard", "hydrant",
            "palm", "tree", "hedge", "botanical", "plant", "chair", "table", "stool",
            "bench", "vehicle", "car", "lift", "wheel", "brake", "umbrella", "trash",
            "bin", "cabinet", "shelf", "counter", "desk", "rack", "chest", "portal",
            "skylight", "banquette",
        )
        floor_kw = (
            "floor", "slab", "sidewalk", "apron", "road", "pavement", "ground",
            "plaza", "interior", "shell", "building", "foundation", "shop", "deck",
        )
        fl_verts: list[Vector] = []
        fl_tris: list[tuple[int, int, int]] = []
        for fob in meshes:
            if fob in target_set or _is_bay_door(fob) or _is_door_leaf(fob):
                continue
            frole = _arch_role(fob)
            fcls = str(fob.get("vf_detail_class") or "").strip().lower()
            flow = fob.name.lower()
            is_floor_cand = (
                frole in ("site_ground", "floor", "floor_slab", "slab", "wall_shell")
                or fcls == "site_ground"
                or (not any(ex in flow for ex in floor_excl) and any(k in flow for k in floor_kw))
            )
            if not is_floor_cand:
                continue
            bm_fl = _world_bmesh(fob, dg=dg, evaluated=True)
            try:
                ngons = [f for f in bm_fl.faces if len(f.verts) > 4]
                if ngons:
                    bmesh.ops.triangulate(bm_fl, faces=ngons)
                    bm_fl.verts.ensure_lookup_table()
                    bm_fl.edges.ensure_lookup_table()
                    bm_fl.faces.ensure_lookup_table()
                    bm_fl.normal_update()
                _, fl_isls = _connected_islands_data(bm_fl)
                v_map: dict[int, int] = {}
                for isl in fl_isls:
                    d_fl = isl["dims"]
                    if float(d_fl.x) < 0.80 or float(d_fl.y) < 0.80:
                        continue
                    for fi in isl["faces"]:
                        f = bm_fl.faces[fi]
                        if len(f.verts) < 3 or f.normal.z <= 0.85:
                            continue
                        f_ids = []
                        for v in f.verts:
                            mapped = v_map.get(v.index)
                            if mapped is None:
                                mapped = len(fl_verts)
                                v_map[v.index] = mapped
                                fl_verts.append(v.co.copy())
                            f_ids.append(mapped)
                        for k in range(1, len(f_ids) - 1):
                            fl_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                            floor_tri_owner.append(fob.name)
            finally:
                bm_fl.free()
        if fl_tris:
            floor_bvh = BVHTree.FromPolygons(fl_verts, fl_tris, epsilon=0.0)

    def _cluster_by_proximity(isls: list[dict], margin: float = 0.25) -> list[list[dict]]:
        n = len(isls)
        if n <= 1:
            return [isls] if isls else []
        parent = list(range(n))

        def _find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(n):
            for j in range(i + 1, n):
                if _aabb_overlap(isls[i]["lo"], isls[i]["hi"], isls[j]["lo"], isls[j]["hi"], margin=margin):
                    ri, rj = _find(i), _find(j)
                    if ri != rj:
                        parent[ri] = rj
        groups: dict[int, list[dict]] = {}
        for i in range(n):
            groups.setdefault(_find(i), []).append(isls[i])
        return list(groups.values())

    # ---- A. Monolithic Frame, Manifold & Portal Grounding Checks ----
    all_targets = (
        [(ob, "door_frame", True) for ob in door_frame_obs]
        + [
            (
                ob,
                "window",
                bool(
                    str(ob.get("vf_window_id") or "").strip()
                    or str(ob.get("vf_window_role") or "").strip()
                    or ob.get("vf_monolithic_frame")
                ),
            )
            for ob in window_obs
        ]
        + [(ob, "wall_vent", True) for ob in vent_obs]
        + [
            (
                ob,
                "portal_frame",
                bool(
                    ob.get("vf_monolithic_frame")
                    or str(ob.get("vf_opening_id") or "").strip()
                    or _arch_role(ob) == "portal_frame"
                ),
            )
            for ob in portal_frame_obs
        ]
        + [
            (
                ob,
                "skylight",
                bool(ob.get("vf_monolithic_frame") or str(ob.get("vf_opening_id") or "").strip()),
            )
            for ob in skylight_obs
        ]
    )

    for ob, kind, single_assembly in all_targets:
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            _, isls = _connected_islands_data(bm)
            if not isls:
                continue

            glass_ids = {isl["id"] for isl in isls if _is_glass_island(ob, bm, isl)}
            if kind in ("door_frame", "portal_frame"):
                frame_isls = [isl for isl in isls if not _is_tiny_hardware_island(ob, bm, isl)]
            elif allow_split_glass:
                frame_isls = [
                    isl for isl in isls
                    if isl["id"] not in glass_ids and not _is_tiny_hardware_island(ob, bm, isl)
                ]
            else:
                frame_isls = [isl for isl in isls if not _is_tiny_hardware_island(ob, bm, isl)]

            # Pure glass-only objects (`sc_role='glass'` with 0 frame islands) have nothing to flag here
            if len(frame_isls) > 1:
                if single_assembly:
                    violations.append(
                        f"{ob.name}: unwelded stacked-box {kind} ({len(frame_isls)} disconnected islands "
                        f"instead of 1 monolithic hard-surface frame)"
                    )
                else:
                    # Multi-opening untagged mesh (e.g. grouped Skylights / glazing): cluster spatially
                    # (including glass islands as bridges so jambs/curbs of one opening stay in one cluster)
                    clusters = _cluster_by_proximity(isls, margin=0.20)
                    frame_ids = {isl["id"] for isl in frame_isls}
                    require_glass_bridge = (kind == "skylight" and bool(glass_ids))
                    for cl in clusters:
                        if require_glass_bridge and not any(isl["id"] in glass_ids for isl in cl):
                            continue
                        cl_frame = [isl for isl in cl if isl["id"] in frame_ids]
                        if len(cl_frame) > 1:
                            cx = sum(isl["center"].x for isl in cl_frame) / len(cl_frame)
                            cy = sum(isl["center"].y for isl in cl_frame) / len(cl_frame)
                            violations.append(
                                f"{ob.name}: unwelded stacked-box {kind} at ({cx:.2f}, {cy:.2f}) "
                                f"({len(cl_frame)} disconnected islands instead of 1 monolithic hard-surface frame)"
                            )

            # (A2) Non-manifold / boundary tear check on every targeted monolithic frame/skylight/vent
            nm_edges = [e for e in bm.edges if len(e.link_faces) != 2]
            if nm_edges:
                sample_mids: list[str] = []
                seen_mids: set[tuple[float, float, float]] = set()
                for e in nm_edges:
                    m = (e.verts[0].co + e.verts[1].co) * 0.5
                    mk = (round(float(m.x), 2), round(float(m.y), 2), round(float(m.z), 2))
                    if mk not in seen_mids:
                        seen_mids.add(mk)
                        sample_mids.append(f"({m.x:.2f}, {m.y:.2f}, {m.z:.2f})")
                        if len(sample_mids) >= 3:
                            break
                violations.append(
                    f"{ob.name}: non-manifold boundary tear(s) on {kind} "
                    f"({len(nm_edges)} non-manifold edges, e.g. {', '.join(sample_mids)}; expected 0)"
                )

            # (A3) Portal frame vertical jamb grounding check (`min_z <= z_floor + 2.0 mm`)
            if ob in portal_grounding_set and floor_bvh is not None and len(bm.verts) >= 8:
                pts_p = [v.co.copy() for v in bm.verts]
                zs_p = [float(p.z) for p in pts_p]
                min_z_p = min(zs_p)
                max_z_p = max(zs_p)
                h_p = max_z_p - min_z_p
                if h_p >= 1.0:
                    u_meta_p = _parse_vec3_prop(ob.get("vf_opening_u_axis"))
                    n_meta_p = _parse_vec3_prop(ob.get("vf_opening_normal"))
                    oc_meta_p = _parse_vec3_prop(ob.get("vf_opening_center"))
                    if u_meta_p is not None and u_meta_p.length > 0.5:
                        u_dir_p = Vector((u_meta_p.x, u_meta_p.y, 0.0)).normalized()
                        if n_meta_p is not None and n_meta_p.length > 0.5:
                            n_dir_p = Vector((n_meta_p.x, n_meta_p.y, 0.0)).normalized()
                        else:
                            n_dir_p = Vector((-u_dir_p.y, u_dir_p.x, 0.0)).normalized()
                    else:
                        u_dir_p, n_dir_p = _principal_xy_axes(pts_p)

                    us_p = [p.dot(u_dir_p) for p in pts_p]
                    ds_p = [p.dot(n_dir_p) for p in pts_p]
                    u0_p, u1_p = min(us_p), max(us_p)
                    d0_p, d1_p = min(ds_p), max(ds_p)
                    w_p = u1_p - u0_p
                    has_left_leg = any(p.dot(u_dir_p) <= u0_p + 0.25 * w_p and p.z <= min_z_p + 0.15 for p in pts_p)
                    has_right_leg = any(p.dot(u_dir_p) >= u1_p - 0.25 * w_p and p.z <= min_z_p + 0.15 for p in pts_p)
                    if w_p >= 0.40 and has_left_leg and has_right_leg:
                        if oc_meta_p is not None:
                            oc_xy = Vector((oc_meta_p.x, oc_meta_p.y, 0.0))
                        else:
                            oc_xy = u_dir_p * (0.5 * (u0_p + u1_p)) + n_dir_p * (0.5 * (d0_p + d1_p))
                        wt_p = float(ob.get("vf_wall_thickness") or 0.25)
                        z_probe_p = min_z_p + min(0.35, 0.30 * h_p)
                        probe_off = max(0.5 * wt_p + 0.15, 0.5 * (d1_p - d0_p) + 0.12)
                        floor_hits: list[tuple[float, str]] = []
                        for p_xy in (oc_xy, oc_xy + n_dir_p * probe_off, oc_xy - n_dir_p * probe_off):
                            loc_fl, hn_fl, ti_fl, _ = floor_bvh.ray_cast(
                                Vector((p_xy.x, p_xy.y, z_probe_p)),
                                Vector((0.0, 0.0, -1.0)),
                                0.85,
                            )
                            if loc_fl is not None and hn_fl is not None and hn_fl.z > 0.70:
                                z_fl = float(loc_fl.z)
                                if z_fl <= min_z_p + 0.15:
                                    f_owner = (
                                        floor_tri_owner[ti_fl]
                                        if (ti_fl is not None and 0 <= ti_fl < len(floor_tri_owner))
                                        else "floor"
                                    )
                                    floor_hits.append((z_fl, f_owner))
                        if floor_hits:
                            z_floor_p, fl_owner = max(floor_hits, key=lambda x: x[0])
                            gap_fl = min_z_p - z_floor_p
                            if 0.002 < gap_fl <= 0.50:
                                violations.append(
                                    f"{ob.name}: portal_frame vertical jamb floats {gap_fl * 1000.0:.1f} mm "
                                    f"above floor slab '{fl_owner}' at ({oc_xy.x:.2f}, {oc_xy.y:.2f}) "
                                    f"(min_z={min_z_p:.4f}m vs z_floor={z_floor_p:.4f}m, > 2.0 mm max)"
                                )

            # ---- B. Louver Vent Tunnel, Blade-to-Jamb & Perimeter Seal Checks ----
            if kind == "wall_vent" and len(bm.verts) >= 8 and len(bm.faces) > 0:
                pts = [v.co.copy() for v in bm.verts]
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
                depth = d1 - d0
                h = z1 - z0
                if w < 0.14 or h < 0.14 or depth < 0.02:
                    continue

                bvh_v = BVHTree.FromBMesh(bm)
                u_c = 0.5 * (u0 + u1)
                d_c = 0.5 * (d0 + d1)
                z_c = 0.5 * (z0 + z1)

                # Determine actual inner clear opening inset (strictly inside outer perimeter jamb/sill/head bars)
                u_inset = min(max(0.065, 0.10 * w), 0.30 * w)
                z_inset = min(max(0.065, 0.14 * h), 0.30 * h)
                cu0, cu1 = u0 + u_inset, u1 - u_inset
                cz0, cz1 = z0 + z_inset, z1 - z_inset

                # (B1) Straight normal 5x9 grid AND angled ±blade_pitch rays through clear opening!
                # A real louver vent with solid recessed acoustic/weather plenum blocks 100% of both!
                straight_pass = 0
                straight_total = 0
                z_up = Vector((0.0, 0.0, 1.0))
                ray_len = depth + 0.24
                for ui in range(5):
                    u_p = cu0 + (ui / 4.0) * (cu1 - cu0)
                    for zi in range(9):
                        z_p = cz0 + (zi / 8.0) * (cz1 - cz0)
                        straight_total += 1
                        p_start = u_dir * u_p + n_dir * (d1 + 0.12) + z_up * z_p
                        loc, _, _, _ = bvh_v.ray_cast(p_start, -n_dir, ray_len)
                        if loc is None:
                            straight_pass += 1

                angled_pass = 0
                angled_total = 0
                pitch_hint = ob.get("vf_vent_blade_pitch_deg")
                angles_deg = (
                    (float(pitch_hint), -float(pitch_hint), 32.0, -32.0)
                    if pitch_hint is not None
                    else (25.0, -25.0, 32.0, -32.0, 40.0, -40.0)
                )
                seen_ang = sorted({round(a, 1) for a in angles_deg})
                span_n = depth + 0.12
                for ang in seen_ang:
                    rad = math.radians(ang)
                    rdir = (-n_dir * math.cos(rad) + z_up * math.sin(rad)).normalized()
                    dz_travel = (span_n / max(math.cos(rad), 0.25)) * math.sin(rad)
                    for ui in range(5):
                        u_p = cu0 + (ui / 4.0) * (cu1 - cu0)
                        for zi in range(5):
                            z_mid_p = cz0 + (zi / 4.0) * (cz1 - cz0)
                            z_entry = z_mid_p - 0.5 * dz_travel
                            z_exit = z_mid_p + 0.5 * dz_travel
                            # Only test angled rays whose entry AND exit both stay strictly inside clear opening!
                            if not (cz0 <= z_entry <= cz1 and cz0 <= z_exit <= cz1):
                                continue
                            angled_total += 1
                            p_mid_ray = u_dir * u_p + n_dir * d_c + z_up * z_mid_p
                            p_s = p_mid_ray - rdir * (0.5 * span_n / max(math.cos(rad), 0.25))
                            loc, _, _, _ = bvh_v.ray_cast(p_s, rdir, span_n / max(math.cos(rad), 0.25) + 0.04)
                            if loc is None:
                                angled_pass += 1

                if straight_pass > 0 or angled_pass > 0:
                    violations.append(
                        f"{ob.name}: see-through hollow louver vent lacking acoustic/weather plenum backing "
                        f"({straight_pass}/{straight_total} straight normal rays and "
                        f"{angled_pass}/{angled_total} angled rays passed cleanly through air)"
                    )

                # (B2) Blade-to-jamb horizontal gap check (`> 2.5 mm`)
                # Measure inner clear jamb U coordinates by probing near the exterior/interior open throat
                inner_u0_cands = []
                inner_u1_cands = []
                for f in bm.faces:
                    if len(f.verts) < 3:
                        continue
                    fn = f.normal
                    if fn.length < 0.5 or abs(fn.z) > 0.25:
                        continue
                    du_n = fn.dot(u_dir)
                    if abs(du_n) < 0.85:
                        continue
                    fc = f.calc_center_median()
                    if not (cz0 - 0.02 <= fc.z <= cz1 + 0.02):
                        continue
                    fu = fc.dot(u_dir)
                    if du_n > 0.85 and (u0 + 0.015) < fu < (u_c - 0.04):
                        inner_u0_cands.append(fu)
                    elif du_n < -0.85 and (u_c + 0.04) < fu < (u1 - 0.015):
                        inner_u1_cands.append(fu)

                if inner_u0_cands and inner_u1_cands:
                    inner_u0 = max(inner_u0_cands)
                    inner_u1 = min(inner_u1_cands)
                    if inner_u1 > inner_u0 + 0.08:
                        # Collect slanted louver blade face U bounds inside `[cz0, cz1]`
                        blade_us = []
                        for f in bm.faces:
                            if len(f.verts) < 3:
                                continue
                            fn = f.normal
                            if fn.length < 0.5:
                                continue
                            # Slanted louver blades have pitched normals (`0.18 < |n.z| < 0.94`) & minimal U component
                            if 0.18 < abs(fn.z) < 0.94 and abs(fn.dot(u_dir)) < 0.25:
                                fc = f.calc_center_median()
                                if cz0 - 0.02 <= fc.z <= cz1 + 0.02 and inner_u0 - 0.04 <= fc.dot(u_dir) <= inner_u1 + 0.04:
                                    blade_us.extend(v.co.dot(u_dir) for v in f.verts)
                        if blade_us:
                            bu0, bu1 = min(blade_us), max(blade_us)
                            gap_bl = max(bu0 - inner_u0, inner_u1 - bu1)
                            if gap_bl > 0.0025:
                                violations.append(
                                    f"{ob.name}: louver blade-to-jamb gap of {gap_bl * 1000.0:.1f} mm (> 2.5 mm max; "
                                    f"blades_u=[{bu0:.3f},{bu1:.3f}] vs inner_jamb=[{inner_u0:.3f},{inner_u1:.3f}])"
                                )

                # (B3) Vent-to-wall perimeter cutout seal check (`<= 2.0 mm`)
                if wall_bvh is not None:
                    p_mid = u_dir * u_c + n_dir * d_c + z_up * z_c
                    max_r = max(w, h) * 1.2 + 0.4
                    for side_lbl, r_vec, bound_val, is_max in (
                        ("left", -u_dir, u0, False),
                        ("right", u_dir, u1, True),
                    ):
                        loc_w, hn_w, _, _ = wall_bvh.ray_cast(p_mid, r_vec, max_r)
                        if loc_w is not None and hn_w is not None and abs(hn_w.z) < 0.45 and abs(hn_w.dot(r_vec)) > 0.65:
                            wu = loc_w.dot(u_dir)
                            if abs(wu - bound_val) <= 0.20:
                                gap_w = (bound_val - wu) if not is_max else (wu - bound_val)
                                if gap_w > 0.002:
                                    violations.append(
                                        f"{ob.name}: louver vent {side_lbl} perimeter leaves {gap_w * 1000.0:.1f} mm "
                                        f"exposed wall cutout gap (> 2.0 mm max)"
                                    )
                    for side_lbl, r_vec, bound_val, is_max in (
                        ("sill", -z_up, z0, False),
                        ("head", z_up, z1, True),
                    ):
                        loc_w, hn_w, _, _ = wall_bvh.ray_cast(p_mid, r_vec, max_r)
                        if loc_w is not None and hn_w is not None and abs(hn_w.z) > 0.70:
                            wz = loc_w.z
                            if abs(wz - bound_val) <= 0.20:
                                gap_w = (bound_val - wz) if not is_max else (wz - bound_val)
                                if gap_w > 0.002:
                                    violations.append(
                                        f"{ob.name}: louver vent {side_lbl} perimeter leaves {gap_w * 1000.0:.1f} mm "
                                        f"exposed wall cutout gap (> 2.0 mm max)"
                                    )
        finally:
            bm.free()

    return violations


def audit_sectional_doors(
    armatures,
    wall_objs=None,
    floor_z: float = 0.0,
    all_objs=None,
) -> list[str]:
    """Audit animated bendable sectional bay door armatures via ACTUAL Blender depsgraph evaluation
    across `t = 0.0, 0.25, 0.50, 0.75, 1.0`.

    Hard QA Error gates:
    - Glass/Frame meshes must have an active `ARMATURE` modifier pointing to the door armature,
      matching deform bone vertex groups, and zero unweighted vertices.
    - Evaluated Glass panel vertices must stay within `<= 6 mm` of their corresponding evaluated
      Frame panel bounding box at ALL 5 frames (catches frozen/detached glass immediately!).
    - Adjacent evaluated Frame panel islands must stay within `<= 12 mm` minimum 3D distance at
      ALL 5 frames (catches exploded/floating panels immediately!).
    - Every panel must track within `<= 30 mm` of the track centerline (`vf_bay_track_points`
      polyline or track mesh BVH).
    - Zero floor/header daylight gap when closed (`t=0.0`), constant rigid panel chord, unbroken
      bone hinge continuity, and zero wall/truss clipping.
    """
    from mathutils import Vector

    arms = [a for a in (armatures or []) if a is not None and a.type == "ARMATURE" and a.data is not None]
    if not arms:
        return []

    scene_meshes = [
        o for o in (all_objs if all_objs is not None else bpy.context.scene.objects)
        if o is not None and o.type == "MESH" and o.data is not None
    ]

    sc = bpy.context.scene
    orig_frame = sc.frame_current
    orig_subframe = sc.frame_subframe
    violations: list[str] = []

    # Build optional wall BVH (caller-supplied architectural shells / trusses)
    wall_bvh = None
    if wall_objs:
        dg0 = bpy.context.evaluated_depsgraph_get()
        w_verts: list[Vector] = []
        w_tris: list[tuple[int, int, int]] = []
        for wob in wall_objs:
            if wob is None or wob.type != "MESH" or wob.data is None:
                continue
            low = wob.name.lower()
            if any(k in low for k in ("baydoor", "bay_door", "track", "opener")):
                continue
            bm_w = _world_bmesh(wob, dg=dg0, evaluated=True)
            try:
                base = len(w_verts)
                w_verts.extend(v.co.copy() for v in bm_w.verts)
                for f in bm_w.faces:
                    if len(f.verts) >= 3:
                        v0 = base + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            w_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
            finally:
                bm_w.free()
        if w_tris:
            wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0)

    try:
        for arm in arms:
            bid = _bay_door_id(arm)
            meta = _parse_meta_prop(arm.get("vf_bay_door_meta_json") or arm.get("vf_bay_door_meta"))
            if "z_floor" not in meta and arm.get("vf_z_floor") is not None:
                meta["z_floor"] = float(arm.get("vf_z_floor"))
            if "z_bay_top" not in meta and arm.get("vf_z_head") is not None:
                meta["z_bay_top"] = float(arm.get("vf_z_head"))
            if "panel_height" not in meta:
                ph_raw = arm.get("vf_bay_panel_height") or arm.get("vf_panel_height")
                if ph_raw is not None:
                    meta["panel_height"] = float(ph_raw)

            # Discover ALL associated bay-door meshes (both rigged via ARMATURE modifier AND
            # un-rigged/detached meshes matching `vf_bay_door_id` / name prefix so missing modifiers are caught!),
            # strictly skipping fixed masonry surrounds such as `vf_arch_role == "portal_frame"`.
            assoc_meshes: list[bpy.types.Object] = []
            seen_assoc: set[bpy.types.Object] = set()
            for o in scene_meshes:
                if _arch_role(o) in (
                    "portal_frame", "wall_shell", "plinth", "parapet_coping",
                    "parapet_step", "trim_belt", "wall_vent", "skylight", "canopy",
                ) and not str(o.get("vf_bay_role") or o.get("vf_bay_door_part") or "").strip():
                    continue
                has_arm_mod = any(md.type == "ARMATURE" and md.object == arm for md in o.modifiers)
                id_match = (bid and _bay_door_id(o) == bid)
                if has_arm_mod or id_match:
                    if o not in seen_assoc:
                        assoc_meshes.append(o)
                        seen_assoc.add(o)

            frame_obs: list[bpy.types.Object] = []
            glass_obs: list[bpy.types.Object] = []
            track_obs: list[bpy.types.Object] = []
            for o in assoc_meshes:
                r = _bay_role(o)
                if r == "glass":
                    glass_obs.append(o)
                elif r == "track":
                    track_obs.append(o)
                else:
                    frame_obs.append(o)

            skinned_targets = frame_obs + glass_obs
            if not skinned_targets:
                violations.append(f"{arm.name}: sectional door armature has 0 associated panel meshes")
                continue

            panel_bones = [
                b.name for b in arm.data.bones
                if b.use_deform and b.name.lower() != "root"
            ]
            # Sort panel bones bottom-to-top by rest head Z
            panel_bones.sort(key=lambda bn: (arm.matrix_world @ arm.data.bones[bn].head_local).z)
            if not panel_bones:
                violations.append(f"{arm.name}: sectional door armature has 0 deform panel bones")
                continue
            panel_bone_set = set(panel_bones)

            # Verify active ARMATURE modifier + matching vertex groups on BOTH Frame & Glass meshes
            for mob in skinned_targets:
                role_lbl = "glass" if mob in glass_obs else "frame"
                active_mod = next(
                    (
                        md for md in mob.modifiers
                        if md.type == "ARMATURE"
                        and md.object == arm
                        and getattr(md, "use_vertex_groups", True)
                        and (md.show_viewport or md.show_render)
                    ),
                    None,
                )
                if active_mod is None:
                    violations.append(
                        f"{mob.name}: sectional bay door {role_lbl} mesh lacks an active ARMATURE modifier "
                        f"bound to '{arm.name}' (causes frozen/detached {role_lbl})"
                    )
                vg_names = {g.name for g in mob.vertex_groups}
                matched_vgs = vg_names & panel_bone_set
                if not matched_vgs:
                    violations.append(
                        f"{mob.name}: sectional bay door {role_lbl} mesh has 0 vertex groups matching "
                        f"panel bones of '{arm.name}' (expected subset of {panel_bones})"
                    )
                else:
                    valid_gids = {mob.vertex_groups[bn].index for bn in matched_vgs}
                    unweighted = sum(
                        1 for v in mob.data.vertices
                        if not any(g.group in valid_gids and g.weight > 0.1 for g in v.groups)
                    )
                    if unweighted > 0:
                        violations.append(
                            f"{mob.name}: sectional bay door {role_lbl} mesh has {unweighted} unweighted "
                            f"vertices not bound to any panel bone of '{arm.name}'"
                        )

            # Build track centerline polyline (`vf_bay_track_points`) OR track mesh BVH fallback
            track_pts = _parse_points_prop(arm.get("vf_bay_track_points"))
            if not track_pts:
                for tob in track_obs:
                    track_pts = _parse_points_prop(tob.get("vf_bay_track_points"))
                    if track_pts:
                        break
            track_bvh = None
            if not track_pts and track_obs:
                dg_tr = bpy.context.evaluated_depsgraph_get()
                t_verts: list[Vector] = []
                t_tris: list[tuple[int, int, int]] = []
                for tob in track_obs:
                    bm_t = _world_bmesh(tob, dg=dg_tr, evaluated=True)
                    try:
                        base = len(t_verts)
                        t_verts.extend(v.co.copy() for v in bm_t.verts)
                        for f in bm_t.faces:
                            if len(f.verts) >= 3:
                                v0 = base + f.verts[0].index
                                for k in range(1, len(f.verts) - 1):
                                    t_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                    finally:
                        bm_t.free()
                if t_tris:
                    track_bvh = BVHTree.FromPolygons(t_verts, t_tris, epsilon=0.0)

            # Discover Open action (`vf_bay_open_action`, direct action, or NLA strip) — Blender 5.2/5.3 Slotted Actions safe
            ad = arm.animation_data
            open_act = None
            f_start, f_end = 1.0, 60.0
            pref_act_name = str(arm.get("vf_bay_open_action") or "").strip()
            if pref_act_name and pref_act_name in bpy.data.actions:
                open_act = bpy.data.actions[pref_act_name]
                fr = open_act.frame_range
                if fr[1] > fr[0]:
                    f_start, f_end = float(fr[0]), float(fr[1])
            if open_act is None and ad is not None:
                if ad.action is not None and "close" not in ad.action.name.lower():
                    open_act = ad.action
                    fr = open_act.frame_range
                    if fr[1] > fr[0]:
                        f_start, f_end = float(fr[0]), float(fr[1])
                if open_act is None and ad.nla_tracks:
                    for tr in ad.nla_tracks:
                        for st in tr.strips:
                            if st.action is None:
                                continue
                            if "open" in st.action.name.lower() or "open" in st.name.lower():
                                open_act = st.action
                                f_start = float(st.action_frame_start)
                                f_end = float(st.action_frame_end)
                                break
                        if open_act is not None:
                            break
                    if open_act is None:
                        for tr in ad.nla_tracks:
                            for st in tr.strips:
                                if st.action is not None:
                                    open_act = st.action
                                    f_start = float(st.action_frame_start)
                                    f_end = float(st.action_frame_end)
                                    break
                            if open_act is not None:
                                break

            saved_act = ad.action if ad else None
            saved_slot = getattr(ad, "action_slot", None) if ad else None
            saved_use_nla = ad.use_nla if ad else None
            saved_pose = {
                pb.name: (
                    pb.location.copy(),
                    pb.rotation_quaternion.copy(),
                    pb.rotation_euler.copy(),
                    pb.scale.copy(),
                )
                for pb in arm.pose.bones
            }

            try:
                if open_act is not None:
                    if ad is None:
                        ad = arm.animation_data_create()
                    ad.use_nla = False
                    ad.action = open_act
                    slots = getattr(open_act, "slots", None)
                    if slots is not None and hasattr(ad, "action_slot"):
                        for sl in slots:
                            if getattr(sl, "target_id_type", "") == "OBJECT":
                                try:
                                    ad.action_slot = sl
                                    break
                                except Exception:
                                    pass

                # Precompute rigid vertex-group membership per panel bone on each frame/glass mesh
                vg_verts: dict[tuple[str, str], list[int]] = {}
                for mob in skinned_targets:
                    for bn in panel_bones:
                        vg = mob.vertex_groups.get(bn)
                        if vg is None:
                            continue
                        gi = vg.index
                        vids = [
                            v.index for v in mob.data.vertices
                            if any(g.group == gi and g.weight > 0.5 for g in v.groups)
                        ]
                        if vids:
                            vg_verts[(mob.name, bn)] = vids

                base_panel_h: dict[str, float] = {}
                base_hinge_gaps: list[float] = []
                closed_min_z = None
                open_min_z = None
                # Track per-error dedup so we report worst violation cleanly across 5 frames
                reported_glass_drift: dict[str, tuple[float, float]] = {}
                reported_panel_sep: dict[str, tuple[float, float]] = {}
                reported_track_dev: dict[str, tuple[float, float]] = {}

                # Evaluate ALL 5 required keyframes across open travel!
                eval_fracs = (0.0, 0.25, 0.50, 0.75, 1.0) if open_act is not None else (0.0,)
                for frac in eval_fracs:
                    if open_act is not None:
                        frame_f = f_start + frac * (f_end - f_start)
                        sc.frame_set(int(math.floor(frame_f)), subframe=frame_f - math.floor(frame_f))
                    bpy.context.view_layer.update()
                    dg = bpy.context.evaluated_depsgraph_get()
                    eval_arm = arm.evaluated_get(dg)

                    # Read evaluated bone world endpoints
                    bone_heads: dict[str, Vector] = {}
                    bone_tails: dict[str, Vector] = {}
                    for bn in panel_bones:
                        pb = eval_arm.pose.bones.get(bn)
                        if pb is None:
                            continue
                        bone_heads[bn] = eval_arm.matrix_world @ pb.head
                        bone_tails[bn] = eval_arm.matrix_world @ pb.tail

                    # Measure evaluated mesh world vertices per panel for Frame & Glass separately
                    all_min_z = math.inf
                    all_max_z = -math.inf
                    panel_spans: dict[str, list[float]] = {bn: [] for bn in panel_bones}
                    frame_panel_pts: dict[str, list[Vector]] = {bn: [] for bn in panel_bones}
                    glass_panel_pts: dict[str, list[Vector]] = {bn: [] for bn in panel_bones}
                    unassigned_glass_pts: list[Vector] = []
                    clip_verts: list[Vector] = []
                    clip_tris: list[tuple[int, int, int]] = []

                    for mob in skinned_targets:
                        is_glass = mob in glass_obs
                        ev_m = mob.evaluated_get(dg)
                        me = ev_m.to_mesh()
                        try:
                            mw = mob.matrix_world
                            w_pts = [mw @ v.co for v in me.vertices]
                            if w_pts:
                                all_min_z = min(all_min_z, min(p.z for p in w_pts))
                                all_max_z = max(all_max_z, max(p.z for p in w_pts))
                            matched_any_bn = False
                            for bn in panel_bones:
                                vids = vg_verts.get((mob.name, bn))
                                if not vids:
                                    continue
                                matched_any_bn = True
                                pts_bn = [w_pts[vi] for vi in vids if vi < len(w_pts)]
                                if is_glass:
                                    glass_panel_pts[bn].extend(pts_bn)
                                else:
                                    frame_panel_pts[bn].extend(pts_bn)
                                if bn in bone_heads and pts_bn:
                                    axis = bone_tails[bn] - bone_heads[bn]
                                    if axis.length >= 1e-6:
                                        axis_n = axis.normalized()
                                        projs = [p.dot(axis_n) for p in pts_bn]
                                        panel_spans[bn].append(max(projs) - min(projs))
                            if is_glass and not matched_any_bn and w_pts:
                                unassigned_glass_pts.extend(w_pts)

                            if wall_bvh is not None and w_pts:
                                c_mob = sum(w_pts, Vector((0.0, 0.0, 0.0))) / len(w_pts)
                                base_v = len(clip_verts)
                                for p in w_pts:
                                    d_vec = p - c_mob
                                    d_len = d_vec.length
                                    if d_len > 0.025:
                                        clip_verts.append(p - d_vec * (0.020 / d_len))
                                    else:
                                        clip_verts.append(p)
                                for poly in me.polygons:
                                    vs = poly.vertices
                                    if len(vs) >= 3:
                                        for k in range(1, len(vs) - 1):
                                            clip_tris.append((base_v + vs[0], base_v + vs[k], base_v + vs[k + 1]))
                        finally:
                            ev_m.to_mesh_clear()

                    # Compute evaluated Frame panel bounding boxes
                    frame_panel_aabb: dict[str, tuple[Vector, Vector]] = {}
                    for bn in panel_bones:
                        fpts = frame_panel_pts[bn]
                        if fpts:
                            flo = Vector((min(p.x for p in fpts), min(p.y for p in fpts), min(p.z for p in fpts)))
                            fhi = Vector((max(p.x for p in fpts), max(p.y for p in fpts), max(p.z for p in fpts)))
                            frame_panel_aabb[bn] = (flo, fhi)

                    # CHECK 1: Evaluated Glass vertices vs corresponding evaluated Frame panel AABB (`<= 6 mm`)
                    for bn in panel_bones:
                        gpts = glass_panel_pts[bn]
                        if not gpts or bn not in frame_panel_aabb:
                            continue
                        flo, fhi = frame_panel_aabb[bn]
                        max_drift = max(_point_outside_aabb_dist(p, flo, fhi) for p in gpts)
                        if max_drift > 0.006:
                            prev = reported_glass_drift.get(bn)
                            if prev is None or max_drift > prev[0]:
                                reported_glass_drift[bn] = (max_drift, frac)

                    if unassigned_glass_pts and frame_panel_aabb:
                        # Glass mesh had no bone vgroups -> check against nearest frame panel AABB
                        aabbs = list(frame_panel_aabb.values())
                        max_u_drift = max(
                            min(_point_outside_aabb_dist(p, flo, fhi) for flo, fhi in aabbs)
                            for p in unassigned_glass_pts
                        )
                        if max_u_drift > 0.006:
                            prev = reported_glass_drift.get("__unweighted_glass__")
                            if prev is None or max_u_drift > prev[0]:
                                reported_glass_drift["__unweighted_glass__"] = (max_u_drift, frac)

                    # CHECK 2: Adjacent evaluated Frame panel island separation (`<= 12 mm`)
                    for idx in range(len(panel_bones) - 1):
                        b0, b1 = panel_bones[idx], panel_bones[idx + 1]
                        pts0 = frame_panel_pts.get(b0) or []
                        pts1 = frame_panel_pts.get(b1) or []
                        if pts0 and pts1:
                            min_sep = _min_point_cloud_dist(pts0, pts1)
                            if min_sep > 0.012:
                                pair_key = f"{b0}->{b1}"
                                prev = reported_panel_sep.get(pair_key)
                                if prev is None or min_sep > prev[0]:
                                    reported_panel_sep[pair_key] = (min_sep, frac)

                    # CHECK 3: Panel deviation from track centerline (`<= 30 mm`)
                    if track_pts or track_bvh is not None:
                        for bn in panel_bones:
                            fpts = frame_panel_pts.get(bn) or []
                            if not fpts:
                                continue
                            if track_pts:
                                # Compare panel centroid & head/tail against track centerline polyline
                                # Determine door horizontal span axis from panel width at rest/eval
                                flo, fhi = frame_panel_aabb[bn]
                                p_cen = (flo + fhi) * 0.5
                                # Project out lateral door-width axis if track_pts sits along door center X/Y
                                tr_c = sum(track_pts, Vector((0.0, 0.0, 0.0))) / len(track_pts)
                                # If track_pts is near panel center, use full 3D distance to polyline
                                dev = _dist_point_to_polyline(p_cen, track_pts)
                                if bn in bone_heads and bn in bone_tails:
                                    # Also check hinge endpoints (rollers sit at panel ends!)
                                    d_h = _dist_point_to_polyline(bone_heads[bn], track_pts)
                                    d_t = _dist_point_to_polyline(bone_tails[bn], track_pts)
                                    dev = min(dev, max(d_h, d_t))
                                if dev > 0.030:
                                    prev = reported_track_dev.get(bn)
                                    if prev is None or dev > prev[0]:
                                        reported_track_dev[bn] = (dev, frac)
                            elif track_bvh is not None:
                                # Check panel outermost side-edge points (where track rollers ride!) against track mesh BVH
                                flo, fhi = frame_panel_aabb[bn]
                                d_span = fhi - flo
                                if d_span.x >= d_span.y:
                                    # Door spans X; rollers are at min X and max X edges
                                    side_a = [p for p in fpts if p.x <= flo.x + 0.03]
                                    side_b = [p for p in fpts if p.x >= fhi.x - 0.03]
                                else:
                                    side_a = [p for p in fpts if p.y <= flo.y + 0.03]
                                    side_b = [p for p in fpts if p.y >= fhi.y - 0.03]
                                side_dists = []
                                for spts in (side_a, side_b):
                                    if not spts:
                                        continue
                                    # Closest vertex on this panel's roller edge to the track mesh
                                    best_s = math.inf
                                    step = max(1, len(spts) // 24)
                                    for sp in spts[::step]:
                                        _, _, _, d_tr = track_bvh.find_nearest(sp)
                                        if d_tr is not None and d_tr < best_s:
                                            best_s = d_tr
                                    if best_s < math.inf:
                                        side_dists.append(best_s)
                                # Roller stem/bracket width between panel outer stile and C-channel rail is typically 25-65mm,
                                # so flag clear derailment (`> 85mm` from raw track mesh BVH, or `> 30mm` from explicit track centerline)
                                if side_dists:
                                    dev_raw = max(side_dists)
                                    if dev_raw > 0.085:
                                        prev = reported_track_dev.get(bn)
                                        if prev is None or dev_raw > prev[0]:
                                            reported_track_dev[bn] = (dev_raw, frac)

                    if frac == 0.0:
                        closed_min_z = all_min_z
                        z_fl = float(meta.get("z_floor", floor_z))
                        if all_min_z > z_fl + 0.015:
                            violations.append(
                                f"{arm.name}: closed sectional door leaves {(all_min_z - z_fl) * 1000:.1f} mm "
                                f"floor daylight gap (min_z={all_min_z:.4f} vs floor_z={z_fl:.4f})"
                            )
                        elif all_min_z < z_fl - 0.025:
                            violations.append(
                                f"{arm.name}: closed sectional door penetrates floor by "
                                f"{(z_fl - all_min_z) * 1000:.1f} mm (min_z={all_min_z:.4f} vs floor_z={z_fl:.4f})"
                            )
                        if "z_bay_top" in meta and meta["z_bay_top"] is not None:
                            z_top = float(meta["z_bay_top"])
                            if all_max_z < z_top - 0.010:
                                violations.append(
                                    f"{arm.name}: closed sectional door leaves {(z_top - all_max_z) * 1000:.1f} mm "
                                    f"header daylight gap (max_z={all_max_z:.4f} vs z_bay_top={z_top:.4f})"
                                )
                        for bn in panel_bones:
                            if panel_spans[bn]:
                                base_panel_h[bn] = max(panel_spans[bn])
                                if meta.get("panel_height") is not None:
                                    exp_h = float(meta["panel_height"])
                                    if abs(base_panel_h[bn] - exp_h) > 0.025:
                                        violations.append(
                                            f"{arm.name} ({bn}): panel height {base_panel_h[bn]:.4f}m "
                                            f"mismatches track spec panel_height={exp_h:.4f}m"
                                        )
                        for idx in range(len(panel_bones) - 1):
                            b0, b1 = panel_bones[idx], panel_bones[idx + 1]
                            if b0 in bone_tails and b1 in bone_heads:
                                base_hinge_gaps.append((bone_tails[b0] - bone_heads[b1]).length)
                    else:
                        if frac == 1.0:
                            open_min_z = all_min_z
                        for bn in panel_bones:
                            if bn in base_panel_h and panel_spans[bn]:
                                cur_h = max(panel_spans[bn])
                                dh = abs(cur_h - base_panel_h[bn])
                                if dh > 0.008:
                                    violations.append(
                                        f"{arm.name} ({bn}): panel height deformed by {dh * 1000:.1f} mm "
                                        f"at t={frac:.2f} (base={base_panel_h[bn]:.4f}m, cur={cur_h:.4f}m)"
                                    )
                        for idx in range(len(panel_bones) - 1):
                            b0, b1 = panel_bones[idx], panel_bones[idx + 1]
                            if b0 in bone_tails and b1 in bone_heads and idx < len(base_hinge_gaps):
                                cur_gap = (bone_tails[b0] - bone_heads[b1]).length
                                if abs(cur_gap - base_hinge_gaps[idx]) > 0.010:
                                    violations.append(
                                        f"{arm.name} ({b0}->{b1}): bone hinge discontinuity of "
                                        f"{abs(cur_gap - base_hinge_gaps[idx]) * 1000:.1f} mm at t={frac:.2f}"
                                    )

                    if wall_bvh is not None and clip_tris:
                        door_bvh = BVHTree.FromPolygons(clip_verts, clip_tris, epsilon=0.0)
                        if door_bvh.overlap(wall_bvh):
                            violations.append(
                                f"{arm.name}: sectional door panels clip into masonry/truss at t={frac:.2f}"
                            )

                for bn, (drift, frac) in reported_glass_drift.items():
                    violations.append(
                        f"{arm.name} ({bn}): evaluated glass panel drifted {drift * 1000.0:.1f} mm outside "
                        f"evaluated frame panel bbox at t={frac:.2f} (> 6.0 mm max — frozen/detached glass)"
                    )
                for pair_key, (sep, frac) in reported_panel_sep.items():
                    violations.append(
                        f"{arm.name} ({pair_key}): adjacent evaluated frame panels separated by "
                        f"{sep * 1000.0:.1f} mm at t={frac:.2f} (> 12.0 mm max — exploded/floating panels)"
                    )
                for bn, (dev, frac) in reported_track_dev.items():
                    lim_mm = 30.0 if track_pts else 85.0
                    violations.append(
                        f"{arm.name} ({bn}): panel deviated {dev * 1000.0:.1f} mm from bay door track "
                        f"at t={frac:.2f} (> {lim_mm:.0f} mm max — off-track / exploded panel)"
                    )

                if open_act is not None and closed_min_z is not None and open_min_z is not None:
                    if (open_min_z - closed_min_z) < 0.20:
                        violations.append(
                            f"{arm.name}: Open action '{open_act.name}' produced only "
                            f"{(open_min_z - closed_min_z):.3f} m vertical travel (< 0.20 m)"
                        )
            finally:
                if ad is not None:
                    ad.action = saved_act
                    if hasattr(ad, "action_slot"):
                        try:
                            ad.action_slot = saved_slot
                        except Exception:
                            pass
                    if saved_use_nla is not None:
                        ad.use_nla = saved_use_nla
                for bname, (loc, q, eul, scl) in saved_pose.items():
                    pb = arm.pose.bones.get(bname)
                    if pb is not None:
                        pb.location = loc
                        pb.rotation_quaternion = q
                        pb.rotation_euler = eul
                        pb.scale = scl
    finally:
        sc.frame_set(orig_frame, subframe=orig_subframe)
        bpy.context.view_layer.update()

    return violations
