"""Quad-flow proof, topology hygiene, redundant loops, corner fillets, bosses & weapon rig audits (`vflib._integrity.hard_surface`)."""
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


def verify_quad_flow(ob, angle_limit_deg=45.0, min_quad_ratio=0.75):
    """Measure clean `Alt+J` quad recovery, SubD readiness, and `UNSUBDIV` safety on `ob`.

    On rigid hard-surface meshes, clean flat-face transition triangles (`min_angle >= 15 deg`,
    `aspect <= 8.0`, planar or `>= 60 deg` crease neighbors) count toward `effective_quad_ratio`;
    organic/deforming/SubD meshes require strict raw `quad_ratio >= min_quad_ratio`.
    """
    import bmesh
    import math
    if ob is None or ob.type != "MESH" or ob.data is None:
        return {"ok": False, "error": "invalid mesh object"}

    is_rigid = not _is_organic_or_deforming_surface(ob)
    tmp = ob.copy()
    tmp.data = ob.data.copy()
    bpy.context.scene.collection.objects.link(tmp)
    try:
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        tmp.select_set(True)
        bpy.context.view_layer.objects.active = tmp
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.tris_convert_to_quads(
            face_threshold=math.radians(angle_limit_deg),
            shape_threshold=math.radians(angle_limit_deg),
        )
        bpy.ops.object.mode_set(mode="OBJECT")

        bm = bmesh.new()
        bm.from_mesh(tmp.data)
        bm.normal_update()
        total = len(bm.faces)
        quads = sum(1 for f in bm.faces if len(f.verts) == 4)
        tris = sum(1 for f in bm.faces if len(f.verts) == 3)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        clean_planar_tris = 0
        if is_rigid and tris > 0:
            for f in bm.faces:
                if len(f.verts) != 3:
                    continue
                min_ang, _max_ang, aspect, adj_dihs, _area = _tri_metrics_bm(f)
                if classify_planar_transition_tri(
                    min_ang, aspect, adj_dihs, is_rigid_hard_surface=True
                ):
                    clean_planar_tris += 1
        bm.free()

        sub = tmp.modifiers.new("VF_TestSubD", "SUBSURF")
        sub.levels = 1
        sub.render_levels = 1
        unsub = tmp.modifiers.new("VF_TestUnsub", "DECIMATE")
        unsub.decimate_type = "UNSUBDIV"
        unsub.iterations = 2

        deps = bpy.context.evaluated_depsgraph_get()
        eval_ob = tmp.evaluated_get(deps)
        me_eval = eval_ob.to_mesh()
        eval_polys = len(me_eval.polygons)
        eval_ob.to_mesh_clear()

        ratio = (quads / total) if total else 0.0
        eff_ratio = ((quads + clean_planar_tris) / total) if total else 0.0
        check_ratio = eff_ratio if is_rigid else ratio
        return {
            "ok": check_ratio >= min_quad_ratio and eval_polys > 0,
            "object": ob.name,
            "total_faces": total,
            "quads": quads,
            "tris": tris,
            "clean_planar_tris": clean_planar_tris,
            "ngons": ngons,
            "quad_ratio": round(ratio, 4),
            "effective_quad_ratio": round(eff_ratio, 4),
            "is_rigid_hard_surface": is_rigid,
            "subd_unsubdiv_faces": eval_polys,
        }
    finally:
        me = tmp.data
        bpy.data.objects.remove(tmp, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


def render_quad_flow_proof(objs, out_path, cam_loc=(1.6, -1.8, 1.3), target=(0.0, 0.0, 0.55),
                           res=(1024, 1024)):
    """Render a true quad-topology proof using a `WIREFRAME` modifier (never `ShaderNodeWireframe`)."""
    import math
    from mathutils import Vector
    bake = _import_vflib_sibling("bake")
    overlays = []
    cam_ob = None
    light_ob = None
    try:
        mat_wire = bpy.data.materials.new("VF_QuadProofWire")
        mat_wire.use_nodes = True
        bsdf = mat_wire.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.04, 0.05, 0.06, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.85

        for src in objs:
            if src is None or src.type != "MESH":
                continue
            ov = src.copy()
            ov.data = src.data.copy()
            bpy.context.scene.collection.objects.link(ov)
            core.ensure_object_mode()
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            ov.select_set(True)
            bpy.context.view_layer.objects.active = ov
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.tris_convert_to_quads(
                face_threshold=math.radians(45.0),
                shape_threshold=math.radians(45.0),
            )
            bpy.ops.object.mode_set(mode="OBJECT")
            wf = ov.modifiers.new("VF_ProofWire", "WIREFRAME")
            wf.thickness = 0.0022
            wf.offset = 0.0008
            wf.use_replace = False
            ov.data.materials.append(mat_wire)
            wf.material_offset = len(ov.data.materials) - 1
            overlays.append((ov, ov.data))

        cam_data = bpy.data.cameras.new("VF_QuadProofCam")
        cam_ob = bpy.data.objects.new("VF_QuadProofCam", cam_data)
        bpy.context.scene.collection.objects.link(cam_ob)
        cam_ob.location = Vector(cam_loc)
        cam_ob.rotation_euler = (Vector(target) - Vector(cam_loc)).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.camera = cam_ob

        ld = bpy.data.lights.new("VF_QuadProofKey", "SUN")
        ld.energy = 3.0
        light_ob = bpy.data.objects.new("VF_QuadProofKey", ld)
        bpy.context.scene.collection.objects.link(light_ob)
        light_ob.rotation_euler = (0.6, 0.2, 0.7)

        sc = bpy.context.scene
        sc.render.resolution_x, sc.render.resolution_y = res
        sc.cycles.samples = 32
        bake.render_still_safe(sc, out_path)
        return out_path
    finally:
        for ov, me in overlays:
            bpy.data.objects.remove(ov, do_unlink=True)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        for o in (cam_ob, light_ob):
            if o is not None:
                bpy.data.objects.remove(o, do_unlink=True)


def classify_planar_transition_tri(
    min_angle_deg: float,
    aspect: float,
    adj_dihedrals_deg,
    *,
    is_rigid_hard_surface: bool = True,
    coplanar_deg: float = 2.0,
    crease_deg: float = 60.0,
    min_clean_angle_deg: float = 15.0,
    max_clean_aspect: float = 8.0,
) -> bool:
    """Pure-Python classifier distinguishing clean flat-face hard-surface transition triangles
    (e.g. `3->2` / `2->1` local loop terminations on rigid billet/architectural faces) from
    curved/organic triangles and needle slivers.

    Returns ``True`` iff ``is_rigid_hard_surface`` is True, ``min_angle_deg >= min_clean_angle_deg``
    (default 15 deg), ``aspect <= max_clean_aspect`` (default 8.0), and every adjacent edge dihedral
    lies on a flat plane (``<= coplanar_deg``) or crisp hard crease (``>= crease_deg``).
    Organic/deforming/SubD meshes (``is_rigid_hard_surface=False``) ALWAYS return ``False``.
    """
    if not is_rigid_hard_surface:
        return False
    if float(min_angle_deg) < float(min_clean_angle_deg):
        return False
    if float(aspect) > float(max_clean_aspect):
        return False
    c_deg = float(coplanar_deg)
    h_deg = float(crease_deg)
    for d in adj_dihedrals_deg:
        df = float(d)
        if c_deg < df < h_deg:
            return False
    return True


def audit_mesh_topology_hygiene(
    objs,
    *,
    starburst_valence: int = 9,
    max_starburst_curved: int = 2,
    max_starburst_hard: int = 6,
    min_sliver_angle_deg: float = 4.5,
    max_sliver_aspect: float = 15.0,
    max_sliver_tris: int = 22,
    max_sliver_pct: float = 3.0,
    smooth_kink_deg: float = 38.0,
    max_smooth_kinks: int = 6,
) -> dict:
    """Universal hard mesh topology & shading-warp audit (catches Delaunay Steiner poles,
    sliver fan clusters, diagonal smooth-shading kinks, and broken quad-flow).

    Runs in both `qa_check.py` and `vforge verify-export` (`.blend` audit) so warped
    OpenCascade Delaunay meshes can NEVER pass QA unnoticed.
    """
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    errors: list[str] = []
    warnings: list[str] = []
    per_object: dict[str, dict] = {}
    if not meshes:
        return {"errors": errors, "warnings": warnings, "per_object": per_object}

    kink_rad = math.radians(float(smooth_kink_deg))
    cos_flat = math.cos(math.radians(5.0))
    proto_cache: dict[tuple, dict] = {}

    for ob in meshes:
        low = ob.name.lower()
        sc_role = str(ob.get("sc_role") or "").strip().lower()
        if sc_role in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue

        is_3d_text = bool(ob.get("vf_is_3d_text")) or bool(ob.get("vf_font_text"))
        is_organic_surf = _is_organic_or_deforming_surface(ob)
        is_rigid_surf = not is_organic_surf
        pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
            bool(is_organic_surf),
            bool(is_3d_text),
            bool(ob.get("vf_quad_flow_required")),
        )
        cached_stats = proto_cache.get(pkey)
        if cached_stats is not None:
            per_object[ob.name] = dict(cached_stats)
            continue

        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        n_faces = len(bm.faces)
        if n_faces == 0:
            bm.free()
            continue

        n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
        n_tris = sum(1 for f in bm.faces if len(f.verts) == 3)
        quad_pct = 100.0 * n_quads / max(1, n_faces)

        # 1. Non-planar high-valence starburst / Steiner poles (ignores flat cylinder cap centers!)
        starburst_poles = 0
        max_valence = 0
        for v in bm.verts:
            val = len(v.link_edges)
            if val > max_valence:
                max_valence = val
            if val < starburst_valence:
                continue
            lfaces = [f for f in v.link_faces if f.normal.length > 0.5]
            if len(lfaces) < starburst_valence - 1:
                continue
            ref_n = lfaces[0].normal
            min_dot = min(float(ref_n.dot(f.normal)) for f in lfaces[1:])
            if min_dot >= cos_flat:
                continue
            starburst_poles += 1

        # 2. Needle / sliver fan triangles on curved/Delaunay regions + rigid flat-face transition
        #    triangle classification (`clean_planar_transition_tri` vs bad flat slivers `< 15 deg / aspect > 8`)!
        sliver_tris = 0
        n_clean_planar_tris = 0
        bad_flat_slivers = 0
        for f in bm.faces:
            if len(f.verts) != 3:
                continue
            min_ang, max_ang, aspect, adj_dihs, area = _tri_metrics_bm(f)
            if classify_planar_transition_tri(
                min_ang, aspect, adj_dihs, is_rigid_hard_surface=is_rigid_surf
            ):
                n_clean_planar_tris += 1
                continue
            if area < 1e-8:
                continue
            # Check bad flat-face slivers on quad-authored rigid meshes (never flagging 90 deg right-tri
            # diagonals on already-triangulated flat planks!)
            is_flat_tri = all((d <= 2.0 or d >= 60.0) for d in adj_dihs)
            if is_rigid_surf and is_flat_tri and quad_pct >= 20.0:
                if (min_ang < 15.0 or aspect > 8.0) and not (87.0 <= max_ang <= 93.0 and min_ang >= 10.0):
                    bad_flat_slivers += 1
            if aspect <= max_sliver_aspect:
                continue
            # Exclude clean flat rectangular quads/strips (all edges coplanar <1.5deg or crisp >=60deg AND normal valence<=6)
            has_high_val = any(len(v.link_edges) >= 7 for v in f.verts)
            has_curved_adj = any(
                len(e.link_faces) == 2 and (0.026 < float(e.calc_face_angle(0.0)) < 1.05)
                for e in f.edges
            )
            if not (has_high_val or has_curved_adj):
                continue
            if min_ang < min_sliver_angle_deg:
                sliver_tris += 1

        # 3. Smooth-shading diagonal kinks (smooth edge bridging faces with dihedral > 38 deg)
        # v3.3: Respect active angle-based EDGE_SPLIT modifiers (cleanly splits edges >= split_angle at render/export!)
        es_split_rad = None
        for _md in ob.modifiers:
            if _md.type == "EDGE_SPLIT" and getattr(_md, "show_viewport", True) and getattr(_md, "use_edge_angle", False):
                sa = float(getattr(_md, "split_angle", math.radians(35.0)))
                es_split_rad = sa if es_split_rad is None else min(es_split_rad, sa)
        smooth_kinks = 0
        for e in bm.edges:
            if len(e.link_faces) != 2 or not e.smooth:
                continue
            f0, f1 = e.link_faces[0], e.link_faces[1]
            if not (f0.smooth and f1.smooth):
                continue
            ang_e = float(e.calc_face_angle(0.0))
            if es_split_rad is not None and ang_e >= es_split_rad - 1e-4:
                continue
            if ang_e > kink_rad:
                smooth_kinks += 1

        bm.free()

        effective_clean_quad_pct = 100.0 * (n_quads + n_clean_planar_tris) / max(1, n_faces)
        sliver_pct = 100.0 * sliver_tris / max(1, n_tris if n_tris > 0 else n_faces)
        is_organic_or_quad = bool(ob.get("vf_quad_flow_required")) or is_organic_surf or any(
            tok in low for tok in ("grip", "foregrip", "stock", "buttpad", "charginghandle", "trigger", "cheek", "shroud", "handle")
        )
        pole_limit = max_starburst_curved if is_organic_or_quad else max_starburst_hard

        stats_rec = {
            "faces": n_faces,
            "quad_pct": round(quad_pct, 1),
            "clean_planar_tris": n_clean_planar_tris,
            "effective_clean_quad_pct": round(effective_clean_quad_pct, 1),
            "is_rigid_hard_surface": is_rigid_surf,
            "starburst_poles": starburst_poles,
            "max_valence": max_valence,
            "sliver_tris": sliver_tris,
            "bad_flat_slivers": bad_flat_slivers,
            "sliver_pct": round(sliver_pct, 2),
            "smooth_kink_edges": smooth_kinks,
        }
        proto_cache[pkey] = stats_rec
        per_object[ob.name] = dict(stats_rec)

        if starburst_poles > pole_limit and not is_3d_text:
            errors.append(
                f"{ob.name}: {starburst_poles} curved starburst Steiner pole(s) (valence>={starburst_valence}, limit {pole_limit}) "
                f"— replace Delaunay CAD loft/boolean soup with aligned quad-flow topology!"
            )
        if sliver_tris >= max_sliver_tris and sliver_pct > max_sliver_pct and not is_3d_text:
            errors.append(
                f"{ob.name}: {sliver_tris} needle sliver fan triangles ({sliver_pct:.1f}%, min_angle<{min_sliver_angle_deg}deg, aspect>{max_sliver_aspect}) "
                f"— eliminate Delaunay micro-sliver fans with clean quad bevels/rings!"
            )
        if bad_flat_slivers >= 6 and not is_3d_text:
            errors.append(
                f"{ob.name}: {bad_flat_slivers} bad flat-face transition sliver triangle(s) (min_angle<15deg or aspect>8.0) "
                f"— replace sloppy planar fan tris with clean 3->1/4->2/3->2/2->1 local transitions!"
            )
        if smooth_kinks >= max_smooth_kinks and not is_3d_text:
            errors.append(
                f"{ob.name}: {smooth_kinks} smooth-shading diagonal kink edge(s) (dihedral>{smooth_kink_deg:.0f}deg across smooth tris) "
                f"— causes warped clay shading; rebuild with clean aligned quad loops or mark hard creases!"
            )
        if bool(ob.get("vf_quad_flow_required")):
            if is_rigid_surf:
                if effective_clean_quad_pct < 70.0:
                    errors.append(
                        f"{ob.name}: vf_quad_flow_required=True (rigid hard-surface) but effective_clean_quad_pct="
                        f"{effective_clean_quad_pct:.1f}% (quads={quad_pct:.1f}%, clean_planar_tris={n_clean_planar_tris}) < 70.0% "
                        f"— author clean quad loops & >=15deg/aspect<=8 flat-face transitions!"
                    )
            else:
                if quad_pct < 70.0:
                    errors.append(
                        f"{ob.name}: vf_quad_flow_required=True (organic/deforming/SubD) but quad_pct={quad_pct:.1f}% < 70.0% "
                        f"— author as clean aligned all-quad bmesh!"
                    )

    return {"errors": errors, "warnings": warnings, "per_object": per_object}


def audit_redundant_coplanar_loops(
    objs,
    *,
    coplanar_deg: float = 1.0,
    max_redundant_edge_ratio: float = 0.28,
    min_redundant_edges: int = 24,
    min_faces_to_check: int = 40,
    max_full_span_coplanar_loops: int = 4,
    warn_redundant_edge_ratio: float = 0.18,
    warn_min_redundant_edges: int = 16,
) -> dict:
    """UNIVERSAL HARD QA ERROR gate rejecting redundant flat-face coplanar loop spam across
    rigid hard-surface meshes (e.g. tensor-product grid loops shooting across flat roofs,
    walls, chamfers, or opposite flanks from local pockets/chevrons/slots).

    Counts interior coplanar quad edges (`dihedral <= 1.0 deg`, same mat, continuous UV, non-seam)
    whose endpoints are strictly interior-coplanar or collinear along straight ridges, plus
    `full_span_coplanar_loops` (`>= 4` consecutive redundant quad-strip edges wrapping across
    `>= 2` distinct planar normals).

    HARD ERROR if `(redundant_edges >= 24 and ratio > 0.28)` or `full_span_coplanar_loops > 4`;
    WARN if `ratio > 0.18 and redundant_edges >= 16`.
    Skips ONLY `vf_cad_brep == True` (NEVER `vf_cad_source`!), organic/deforming/SubD,
    glass/neon/helpers, and `quad_pct < 20%`.
    """
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    errors: list[str] = []
    warnings: list[str] = []
    per_object: dict[str, dict] = {}
    if not meshes:
        return {"errors": errors, "warnings": warnings, "per_object": per_object}

    bpy.context.view_layer.update()
    cos_coplanar = math.cos(math.radians(float(coplanar_deg)))
    cos_collinear = math.cos(math.radians(2.0))
    cos_distinct_norm = math.cos(math.radians(10.0))
    seen_rc_protos: set[tuple] = set()

    for ob in meshes:
        if (
            _is_glass_or_neon_or_helper(ob)
            or _is_cad_brep_mesh(ob)
            or _is_organic_or_deforming_surface(ob)
            or bool(ob.get("vf_allow_coplanar_loops"))
            or bool(ob.get("vf_is_3d_text"))
            or bool(ob.get("vf_font_text"))
        ):
            continue
        rc_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
        )
        if rc_pkey in seen_rc_protos:
            continue
        seen_rc_protos.add(rc_pkey)

        bm = _world_bmesh(ob, evaluated=False)
        try:
            n_faces = len(bm.faces)
            if n_faces < int(min_faces_to_check):
                continue
            n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
            quad_pct = 100.0 * n_quads / max(1, n_faces)
            if quad_pct < 20.0:
                continue

            uv_layer = bm.loops.layers.uv.active
            edge_dih = {e.index: _edge_dihedral_deg(e) for e in bm.edges}
            edge_uv_ok = {e.index: _edge_uv_continuous(e, uv_layer) for e in bm.edges}

            def _is_structural_edge(e) -> bool:
                if len(e.link_faces) != 2 or e.seam:
                    return True
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if f0.material_index != f1.material_index:
                    return True
                if edge_dih[e.index] > float(coplanar_deg):
                    return True
                if not edge_uv_ok[e.index]:
                    return True
                return False

            vert_ok: dict[int, bool] = {}
            for v in bm.verts:
                lfaces = [f for f in v.link_faces if f.normal.length > 1e-6]
                if not lfaces:
                    vert_ok[v.index] = False
                    continue
                if not any(e.is_boundary for e in v.link_edges):
                    n0 = lfaces[0].normal
                    if all(float(n0.dot(f.normal)) >= cos_coplanar for f in lfaces[1:]):
                        # Interior coplanar vertex (still check UV/seam/mat split)
                        if not any(_is_structural_edge(e) for e in v.link_edges):
                            vert_ok[v.index] = True
                            continue
                # Straight ridge / collinear crease vertex: exactly 2 structural edges aligned opposite
                s_edges = [e for e in v.link_edges if _is_structural_edge(e)]
                if len(s_edges) == 2:
                    d0 = s_edges[0].other_vert(v).co - v.co
                    d1 = s_edges[1].other_vert(v).co - v.co
                    if d0.length > 1e-9 and d1.length > 1e-9:
                        d0.normalize()
                        d1.normalize()
                        if float(d0.dot(d1)) <= -cos_collinear:
                            vert_ok[v.index] = True
                            continue
                vert_ok[v.index] = False

            # Identify essential cutout/recess reflex-perimeter vertices (flat-plane sector > 185 deg
            # around a >15 deg cutout/recess crease — e.g. mk116 KeyMod/M-LOK slot rims & milled pockets;
            # strictly 0 on plain subdivided cubes where outer corners have sector 90 deg!) plus their
            # 1-ring concentric holding loop vertices/faces so essential holding topology is never penalized!
            cutout_rim_verts: set[int] = set()
            for v in bm.verts:
                s_crease = [e for e in v.link_edges if len(e.link_faces) == 2 and edge_dih[e.index] > 15.0]
                if len(s_crease) < 2:
                    continue
                lfaces = [f for f in v.link_faces if f.normal.length > 1e-6]
                if len(lfaces) < 2:
                    continue
                # Group incident faces by coplanar normal cluster; a cutout rim vertex sits on a
                # flat panel whose incident coplanar sector wraps > 185 deg around the opening!
                best_ang_sum = 0.0
                for fi_ref in lfaces:
                    n_ref = fi_ref.normal
                    ang_sum = 0.0
                    for fg in lfaces:
                        if float(n_ref.dot(fg.normal)) >= cos_coplanar:
                            for lp in fg.loops:
                                if lp.vert is v:
                                    va = lp.link_loop_prev.vert.co - v.co
                                    vb = lp.link_loop_next.vert.co - v.co
                                    la, lb = va.length, vb.length
                                    if la > 1e-9 and lb > 1e-9:
                                        ang_sum += math.degrees(math.acos(max(-1.0, min(1.0, float(va.dot(vb)) / (la * lb)))))
                                    break
                    if ang_sum > best_ang_sum:
                        best_ang_sum = ang_sum
                if best_ang_sum > 185.0:
                    cutout_rim_verts.add(v.index)

            # 1-ring concentric holding faces directly touching cutout rim vertices + their outer ring verts
            holding_verts: set[int] = set(cutout_rim_verts)
            holding_faces: set[int] = set()
            for vi in cutout_rim_verts:
                v_cr = bm.verts[vi]
                for f in v_cr.link_faces:
                    holding_faces.add(f.index)
                    for fv in f.verts:
                        holding_verts.add(fv.index)
            # 2nd-hop bay-bridge verts touching v5 holding-ring corners (mk116 orthogonal bridges)
            bay_anchor_verts: set[int] = set(holding_verts)
            for vi in holding_verts:
                v_h = bm.verts[vi]
                if len(v_h.link_edges) >= 5:
                    for e_h in v_h.link_edges:
                        bay_anchor_verts.add(e_h.other_vert(v_h).index)

            def _merge_would_violate_quad_quality(e, f0, f1) -> bool:
                """Return True iff dissolving `e` between coplanar quads `f0, f1` would create a
                non-quad, concave, acute (<22 deg), or elongated (OBB aspect > 8.0) merged face!"""
                e_vs = set(e.verts)
                # Walk ordered perimeter of f0 U f1 excluding shared edge e
                l0 = list(f0.verts)
                l1 = list(f1.verts)
                # Find shared edge in l0
                i0 = next((k for k in range(len(l0)) if l0[k] in e_vs and l0[(k + 1) % len(l0)] in e_vs), -1)
                i1 = next((k for k in range(len(l1)) if l1[k] in e_vs and l1[(k + 1) % len(l1)] in e_vs), -1)
                if i0 < 0 or i1 < 0:
                    return True
                # Build merged cycle
                u_a, u_b = l0[i0], l0[(i0 + 1) % len(l0)]
                seq0 = [l0[(i0 + 1 + k) % len(l0)] for k in range(len(l0) - 1)]  # starts u_b .. ends u_a
                if l1[i1] == u_a and l1[(i1 + 1) % len(l1)] == u_b:
                    seq1 = [l1[(i1 + 1 + k) % len(l1)] for k in range(1, len(l1) - 1)]
                else:
                    seq1 = [l1[(i1 + 1 + k) % len(l1)] for k in range(1, len(l1) - 1)]
                    seq1.reverse()
                raw_ring = seq0 + seq1
                # Drop collinear mid-vertices along straight merged sides
                pts3 = [v.co for v in raw_ring]
                clean_pts: list[Vector] = []
                nr = len(pts3)
                for k in range(nr):
                    pa = pts3[(k - 1) % nr]
                    pb = pts3[k]
                    pc = pts3[(k + 1) % nr]
                    d1 = pa - pb
                    d2 = pc - pb
                    if d1.length > 1e-9 and d2.length > 1e-9:
                        if float(d1.normalized().dot(d2.normalized())) <= -cos_collinear:
                            continue
                    clean_pts.append(pb)
                if len(clean_pts) != 4:
                    return True
                nrm = f0.normal
                if nrm.length < 1e-8:
                    return True
                u_h, v_h = _ortho_basis_for_plane(nrm.normalized())
                pts2 = [(float(p.dot(u_h)), float(p.dot(v_h))) for p in clean_pts]
                # Check corner angles (22..158 deg) & strict convexity
                signs = []
                for k in range(4):
                    a = clean_pts[(k - 1) % 4] - clean_pts[k]
                    b = clean_pts[(k + 1) % 4] - clean_pts[k]
                    la, lb = a.length, b.length
                    if la <= 1e-9 or lb <= 1e-9:
                        return True
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, float(a.dot(b)) / (la * lb)))))
                    if ang < 22.0 or ang > 158.0:
                        return True
                    x0, y0 = pts2[(k - 1) % 4]
                    x1, y1 = pts2[k]
                    x2, y2 = pts2[(k + 1) % 4]
                    cr = (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)
                    signs.append(cr)
                if not (all(s > 0 for s in signs) or all(s < 0 for s in signs)):
                    return True
                # 2D OBB aspect ratio check (must stay <= 8.0!)
                best_area = float("inf")
                best_l = 0.0
                best_s = 0.0
                for k in range(4):
                    dx = pts2[(k + 1) % 4][0] - pts2[k][0]
                    dy = pts2[(k + 1) % 4][1] - pts2[k][1]
                    el = math.hypot(dx, dy)
                    if el < 1e-12:
                        continue
                    ex, ey = dx / el, dy / el
                    us_p = [px * ex + py * ey for px, py in pts2]
                    vs_p = [-px * ey + py * ex for px, py in pts2]
                    su = max(us_p) - min(us_p)
                    sv = max(vs_p) - min(vs_p)
                    if su * sv < best_area:
                        best_area = su * sv
                        best_l = max(su, sv)
                        best_s = min(su, sv)
                if best_s <= 1e-12 or (best_l / best_s) > 8.0:
                    return True
                return False

            redundant_edges: set[int] = set()
            for e in bm.edges:
                if len(e.link_faces) != 2 or e.seam:
                    continue
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if len(f0.verts) != 4 or len(f1.verts) != 4:
                    continue
                if f0.material_index != f1.material_index:
                    continue
                if edge_dih[e.index] > float(coplanar_deg):
                    continue
                if not edge_uv_ok[e.index]:
                    continue
                if not (vert_ok.get(e.verts[0].index) and vert_ok.get(e.verts[1].index)):
                    continue
                # Protect mk116 cutout concentric holding loops & orthogonal bay-bridge anchors
                if f0.index in holding_faces or f1.index in holding_faces:
                    continue
                if e.verts[0].index in bay_anchor_verts or e.verts[1].index in bay_anchor_verts:
                    continue
                # Protect structural bay-boundary supporting edges whose removal would violate AR <= 8.0!
                if _merge_would_violate_quad_quality(e, f0, f1):
                    continue
                redundant_edges.add(e.index)

            # Walk topological quad-strip loops formed by `redundant_edges`
            visited_e: set[int] = set()
            full_span_loops = 0
            for ei in sorted(redundant_edges):
                if ei in visited_e:
                    continue
                e_start = bm.edges[ei]
                loop_e = [ei]
                visited_e.add(ei)

                def _walk_dir(cur_e, cur_v):
                    while True:
                        cur_fset = set(cur_e.link_faces)
                        cands = [
                            ne for ne in cur_v.link_edges
                            if ne.index in redundant_edges
                            and ne.index not in visited_e
                            and cur_fset.isdisjoint(ne.link_faces)
                        ]
                        if not cands:
                            break
                        if len(cands) == 1:
                            nxt = cands[0]
                        else:
                            # Prefer edge continuing opposite in 3D or crossing onto a distinct face normal
                            prev_dir = (cur_v.co - cur_e.other_vert(cur_v).co)
                            if prev_dir.length > 1e-9:
                                prev_dir.normalize()
                            nxt = max(
                                cands,
                                key=lambda ce: (
                                    float(((ce.other_vert(cur_v).co - cur_v.co).normalized()).dot(prev_dir))
                                    if (ce.other_vert(cur_v).co - cur_v.co).length > 1e-9
                                    else -1.0
                                ),
                            )
                        visited_e.add(nxt.index)
                        loop_e.append(nxt.index)
                        cur_v = nxt.other_vert(cur_v)
                        cur_e = nxt

                _walk_dir(e_start, e_start.verts[0])
                _walk_dir(e_start, e_start.verts[1])

                if len(loop_e) >= 4:
                    distinct_norms: list[Vector] = []
                    for lei in loop_e:
                        le = bm.edges[lei]
                        if not le.link_faces:
                            continue
                        fn = le.link_faces[0].normal
                        if fn.length < 1e-6:
                            continue
                        if not any(float(fn.dot(dn)) >= cos_distinct_norm for dn in distinct_norms):
                            distinct_norms.append(fn.copy())
                    if len(distinct_norms) >= 2:
                        full_span_loops += 1

            total_edges = max(1, len(bm.edges))
            n_red = len(redundant_edges)
            ratio = n_red / float(total_edges)
        finally:
            bm.free()

        per_object[ob.name] = {
            "faces": n_faces,
            "quad_pct": round(quad_pct, 1),
            "redundant_edges": n_red,
            "total_edges": total_edges,
            "redundant_ratio": round(ratio, 4),
            "full_span_coplanar_loops": full_span_loops,
        }

        if (n_red >= int(min_redundant_edges) and ratio > float(max_redundant_edge_ratio)) or (
            full_span_loops > int(max_full_span_coplanar_loops)
        ):
            errors.append(
                f"REDUNDANT COPLANAR LOOPS on '{ob.name}': {n_red}/{total_edges} ({ratio * 100.0:.1f}%) "
                f"redundant coplanar interior edges (limit {max_redundant_edge_ratio * 100.0:.0f}%), "
                f"{full_span_loops} full-span coplanar loops (limit {max_full_span_coplanar_loops}) — "
                f"terminate feature loops locally via vflib.quadflow.emit_local_density_transition & "
                f"dissolve_redundant_coplanar_loops!"
            )
        elif n_red >= int(warn_min_redundant_edges) and ratio > float(warn_redundant_edge_ratio):
            warnings.append(
                f"redundant coplanar edges on '{ob.name}': {n_red}/{total_edges} ({ratio * 100.0:.1f}%) "
                f"— consider running vflib.quadflow.dissolve_redundant_coplanar_loops"
            )

    return {"errors": errors, "warnings": warnings, "per_object": per_object}


def audit_corner_fillet_consistency(
    objs,
    *,
    max_corner_step_deg: float = 34.0,
    max_step_angle_ratio: float = 2.4,
    max_arc_radius_cv: float = 0.35,
    min_fillet_arc_segs: int = 3,
    min_faces_to_check: int = 24,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching chopped, uneven, asymmetric, or crease-split
    cutout/pocket corner fillets across hard-surface meshes (e.g. ejection ports, M-LOK/KeyMod
    slots, milled pockets, rounded architectural portals).

    Extracts closed planar cutout rim loops (`40 deg <= dihedral <= 135 deg`), segments straight
    runs vs ~90 deg corner turns, and rejects rounded corners with `segs < 3`, `max_step > 34 deg`,
    `max_step/min_step > 2.4`, 4-corner radius `CV > 0.35` (respecting bilateral/keyhole symmetry),
    or smooth interior fillet edges (`turn <= 32 deg`) marked sharp (`not e.smooth`).

    Exempts crisp 90 deg corners, equal 45 deg chamfers, organic/deforming/SubD,
    `vf_cad_brep == True` (NEVER `vf_cad_source`!), glass/neon, `quad_pct < 20%`, and `< 24` faces.
    """
    from collections import deque

    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    seen_cf_protos: set[tuple] = set()

    for ob in meshes:
        if (
            _is_glass_or_neon_or_helper(ob)
            or _is_cad_brep_mesh(ob)
            or _is_organic_or_deforming_surface(ob)
            or bool(ob.get("vf_allow_uneven_fillets"))
            or bool(ob.get("vf_is_3d_text"))
            or bool(ob.get("vf_font_text"))
        ):
            continue
        cf_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
        )
        if cf_pkey in seen_cf_protos:
            continue
        seen_cf_protos.add(cf_pkey)
        role_cf = str(ob.get("vf_arch_role", "") or "").strip().lower()
        is_arch_perimeter_shell = (
            role_cf in (
                "wall_shell", "plinth", "parapet_coping", "parapet_facade",
                "trim_belt", "baseboard", "wainscot",
            )
            or bool(ob.get("vf_is_wall_shell"))
        )

        bm = _world_bmesh(ob, evaluated=False)
        obj_issues: list[str] = []
        try:
            n_faces = len(bm.faces)
            if n_faces < int(min_faces_to_check):
                continue
            n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
            quad_pct = 100.0 * n_quads / max(1, n_faces)
            if quad_pct < 20.0:
                continue

            # 1. Partition faces into coplanar planar patches (dihedral <= 2.0 deg)
            face_patch = [-1] * n_faces
            patches: list[list[int]] = []
            for f in bm.faces:
                if face_patch[f.index] != -1 or f.normal.length < 0.5:
                    continue
                pid = len(patches)
                q = deque([f])
                face_patch[f.index] = pid
                pfaces = [f.index]
                while q:
                    cf = q.popleft()
                    for e in cf.edges:
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == cf else e.link_faces[1]
                        if face_patch[nf.index] != -1 or nf.normal.length < 0.5:
                            continue
                        if _edge_dihedral_deg(e) <= 2.0:
                            face_patch[nf.index] = pid
                            pfaces.append(nf.index)
                            q.append(nf)
                patches.append(pfaces)

            # 2. Extract closed planar feature boundary loops (40 <= dihedral <= 135 deg) per patch
            for pid, pfaces in enumerate(patches):
                n_sum = Vector((0.0, 0.0, 0.0))
                c_ref = None
                for fi in pfaces:
                    ff = bm.faces[fi]
                    a = max(float(ff.calc_area()), 1e-9)
                    n_sum += ff.normal * a
                    if c_ref is None and ff.verts:
                        c_ref = ff.verts[0].co.copy()
                if n_sum.length < 1e-9 or c_ref is None:
                    continue
                n_p = n_sum.normalized()
                # Skip horizontal annular building-footprint plan rings on wall shells / perimeter moldings
                # (their inner loop is the entire interior room perimeter, NOT a rounded cutout slot —
                # keep vertical wall opening cutouts 100% audited!)
                if is_arch_perimeter_shell and abs(float(n_p.z)) > 0.90:
                    continue
                u_ax, v_ax = _ortho_basis_for_plane(n_p)

                # Directed half-edges bordering this patch at 40..135 deg
                out_edges: dict[int, list[tuple[int, int]]] = {}
                for fi in pfaces:
                    ff = bm.faces[fi]
                    for lp in ff.loops:
                        e = lp.edge
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == ff else e.link_faces[1]
                        if face_patch[nf.index] == pid:
                            continue
                        dih = _edge_dihedral_deg(e)
                        if 40.0 <= dih <= 135.0:
                            v0i = lp.vert.index
                            v1i = lp.link_loop_next.vert.index
                            out_edges.setdefault(v0i, []).append((v1i, e.index))

                if len(out_edges) < 5:
                    continue

                used_he: set[tuple[int, int]] = set()
                loops_found: list[tuple[list[int], set[int]]] = []
                for start_v, nbrs in out_edges.items():
                    for nxt_v, ei in nbrs:
                        if (start_v, nxt_v) in used_he:
                            continue
                        chain_v = [start_v]
                        chain_e = {ei}
                        used_he.add((start_v, nxt_v))
                        prev_v, cur_v = start_v, nxt_v
                        closed = False
                        for _ in range(len(out_edges) + 2):
                            if cur_v == start_v:
                                closed = True
                                break
                            chain_v.append(cur_v)
                            cands = [
                                (nv, nei) for nv, nei in out_edges.get(cur_v, ())
                                if (cur_v, nv) not in used_he
                            ]
                            if not cands:
                                break
                            if len(cands) == 1:
                                chosen = cands[0]
                            else:
                                # Pick minimum-turn continuation in 2D patch plane
                                p_prev = bm.verts[prev_v].co
                                p_cur = bm.verts[cur_v].co
                                d_in = Vector(((p_cur - p_prev).dot(u_ax), (p_cur - p_prev).dot(v_ax)))
                                if d_in.length > 1e-9:
                                    d_in.normalize()
                                chosen = max(
                                    cands,
                                    key=lambda item: float(
                                        d_in.dot(
                                            Vector((
                                                (bm.verts[item[0]].co - p_cur).dot(u_ax),
                                                (bm.verts[item[0]].co - p_cur).dot(v_ax),
                                            )).normalized()
                                        )
                                    )
                                    if (bm.verts[item[0]].co - p_cur).length > 1e-9
                                    else -2.0,
                                )
                            used_he.add((cur_v, chosen[0]))
                            chain_e.add(chosen[1])
                            prev_v, cur_v = cur_v, chosen[0]
                        if closed and len(chain_v) >= 5:
                            loops_found.append((chain_v, chain_e))

                # 3. Classify loops on this planar patch: inspect ONLY true inner cutout/hole rim loops
                #    AND concave recessed pocket-floor loops (skipping convex outer silhouettes of curved
                #    solid bodies like banana magazines, tapered BCGs, or ergonomic stock flanks!).
                def _shoelace_area_2d(pts_l) -> float:
                    acc = 0.0
                    nl = len(pts_l)
                    for k in range(nl):
                        x0, y0 = pts_l[k]
                        x1, y1 = pts_l[(k + 1) % nl]
                        acc += x0 * y1 - x1 * y0
                    return 0.5 * acc

                loop_meta: list[tuple[list[int], set[int], list[tuple[float, float]], float]] = []
                for chain_v, chain_e_set in loops_found:
                    max_plane_dev = max(abs(float((bm.verts[vi].co - c_ref).dot(n_p))) for vi in chain_v)
                    if max_plane_dev > 0.0004:
                        continue
                    pts2d = [
                        (float((bm.verts[vi].co - c_ref).dot(u_ax)), float((bm.verts[vi].co - c_ref).dot(v_ax)))
                        for vi in chain_v
                    ]
                    loop_meta.append((chain_v, chain_e_set, pts2d, _shoelace_area_2d(pts2d)))

                if not loop_meta:
                    continue
                outer_idx = max(range(len(loop_meta)), key=lambda k: abs(loop_meta[k][3]))
                outer_sign = 1.0 if loop_meta[outer_idx][3] >= 0.0 else -1.0

                for l_idx, (chain_v, chain_e_set, pts2d, l_area) in enumerate(loop_meta):
                    is_inner_cutout = (len(loop_meta) >= 2 and l_idx != outer_idx and (l_area * outer_sign) < 0.0)
                    if not is_inner_cutout:
                        # Check whether this outer loop borders a concave recessed pocket floor
                        # (adjacent wall faces rise UP toward +n_p instead of dropping away toward -n_p)
                        concave_votes = 0
                        convex_votes = 0
                        for ei in chain_e_set:
                            ed = bm.edges[ei]
                            if len(ed.link_faces) != 2:
                                continue
                            f_in = ed.link_faces[0] if face_patch[ed.link_faces[0].index] == pid else ed.link_faces[1]
                            f_out = ed.link_faces[1] if f_in == ed.link_faces[0] else ed.link_faces[0]
                            dz_out = float((f_out.calc_center_median() - f_in.calc_center_median()).dot(n_p))
                            if dz_out > 0.0001:
                                concave_votes += 1
                            elif dz_out < -0.0001:
                                convex_votes += 1
                        if concave_votes <= convex_votes:
                            continue

                    # Remove zero-length consecutive duplicates
                    clean_v: list[int] = []
                    clean_p: list[tuple[float, float]] = []
                    for vi, pt in zip(chain_v, pts2d):
                        if not clean_p or math.hypot(pt[0] - clean_p[-1][0], pt[1] - clean_p[-1][1]) > 1e-6:
                            clean_v.append(vi)
                            clean_p.append(pt)
                    if len(clean_p) >= 2 and math.hypot(clean_p[0][0] - clean_p[-1][0], clean_p[0][1] - clean_p[-1][1]) <= 1e-6:
                        clean_v.pop()
                        clean_p.pop()
                    if len(clean_p) < 5:
                        continue

                    # Collapse strictly collinear intermediate vertices (|turn| <= 1.5 deg)
                    def _turn_deg(p_a, p_b, p_c) -> float:
                        dx1, dy1 = p_b[0] - p_a[0], p_b[1] - p_a[1]
                        dx2, dy2 = p_c[0] - p_b[0], p_c[1] - p_b[1]
                        l1 = math.hypot(dx1, dy1)
                        l2 = math.hypot(dx2, dy2)
                        if l1 < 1e-9 or l2 < 1e-9:
                            return 0.0
                        ux1, uy1 = dx1 / l1, dy1 / l1
                        ux2, uy2 = dx2 / l2, dy2 / l2
                        cross = ux1 * uy2 - uy1 * ux2
                        dot = max(-1.0, min(1.0, ux1 * ux2 + uy1 * uy2))
                        return math.degrees(math.atan2(cross, dot))

                    simp_v: list[int] = []
                    simp_p: list[tuple[float, float]] = []
                    m_raw = len(clean_p)
                    for i in range(m_raw):
                        t = _turn_deg(clean_p[(i - 1) % m_raw], clean_p[i], clean_p[(i + 1) % m_raw])
                        if abs(t) > 1.5:
                            simp_v.append(clean_v[i])
                            simp_p.append(clean_p[i])
                    m = len(simp_p)
                    if m < 4:
                        continue

                    us = [p[0] for p in simp_p]
                    vs = [p[1] for p in simp_p]
                    loop_w = max(us) - min(us)
                    loop_h = max(vs) - min(vs)
                    seg_lens = [
                        math.hypot(simp_p[(i + 1) % m][0] - simp_p[i][0], simp_p[(i + 1) % m][1] - simp_p[i][1])
                        for i in range(m)
                    ]
                    perim = sum(seg_lens)
                    if perim < 0.008 or max(loop_w, loop_h) < 0.003:
                        continue

                    turns = [
                        _turn_deg(simp_p[(i - 1) % m], simp_p[i], simp_p[(i + 1) % m])
                        for i in range(m)
                    ]
                    # Skip pure uniform circles/ovals (no straight runs)
                    min_seg = max(min(seg_lens), 1e-7)
                    max_seg = max(seg_lens)
                    all_same_sign = all(t > 0 for t in turns) or all(t < 0 for t in turns)
                    if m >= 8 and all_same_sign and (max_seg / min_seg) < 1.65 and max(abs(t) for t in turns) < 38.0:
                        continue

                    # Identify straight-run separator edges
                    max_span = max(loop_w, loop_h)
                    min_span = min(loop_w, loop_h)
                    is_straight = []
                    for i in range(m):
                        sl = seg_lens[i]
                        adj_min = min(seg_lens[(i - 1) % m], seg_lens[(i + 1) % m])
                        cond_long = sl >= max(0.0020, 0.12 * max_span)
                        cond_rel = (sl >= 0.0014) and (sl >= 2.1 * max(adj_min, 1e-7)) and (sl >= 0.05 * max(min_span, 1e-6))
                        is_straight.append(cond_long or cond_rel)

                    straight_idxs = [i for i, flag in enumerate(is_straight) if flag]
                    if not straight_idxs:
                        continue

                    # Segment vertices between consecutive straight runs into corner turn groups
                    first_s = straight_idxs[0]
                    order = [(first_s + 1 + k) % m for k in range(m)]
                    raw_groups: list[list[int]] = []
                    cur_g: list[int] = []
                    for idx_v in order:
                        cur_g.append(idx_v)
                        if is_straight[idx_v]:
                            raw_groups.append(cur_g)
                            cur_g = []
                    if cur_g:
                        raw_groups.append(cur_g)

                    # Split any group on turn-sign reversal
                    corner_groups: list[dict] = []
                    for rg in raw_groups:
                        sub: list[int] = []
                        for idx_v in rg:
                            if sub and (turns[idx_v] * turns[sub[-1]] < 0.0):
                                corner_groups.append({"idxs": sub})
                                sub = [idx_v]
                            else:
                                sub.append(idx_v)
                        if sub:
                            corner_groups.append({"idxs": sub})

                    corners_90: list[dict] = []
                    for cg in corner_groups:
                        idxs = cg["idxs"]
                        g_turns = [abs(turns[k]) for k in idxs]
                        sum_t = sum(g_turns)
                        arc_len = sum(seg_lens[idxs[k]] for k in range(len(idxs) - 1)) if len(idxs) >= 2 else 0.0
                        cg["turns"] = g_turns
                        cg["sum_turn"] = sum_t
                        cg["verts"] = [simp_v[k] for k in idxs]
                        cg["segs"] = max(0, len(idxs) - 1)
                        cg["est_radius"] = (arc_len / math.radians(max(sum_t, 1.0))) if arc_len > 1e-7 else 0.0
                        if 60.0 <= sum_t <= 120.0:
                            corners_90.append(cg)
                        elif 150.0 <= sum_t <= 210.0 and len(idxs) >= 3:
                            # Also validate semicircular stadium/KeyMod end smoothness
                            mx_t = max(g_turns)
                            int_t = g_turns[1:-1] if len(g_turns) >= 4 else g_turns
                            ratio_t = max(
                                mx_t / max(min(g_turns), 1e-3),
                                max(int_t) / max(min(int_t), 1e-3),
                            )
                            if mx_t > float(max_corner_step_deg) or ratio_t > float(max_step_angle_ratio):
                                obj_issues.append(
                                    f"chopped 180-deg slot arc (segs={cg['segs']}, max_step={mx_t:.1f}deg, ratio={ratio_t:.2f}x)"
                                )

                    if not corners_90:
                        continue

                    def _is_crisp_90(cg) -> bool:
                        return len(cg["verts"]) == 1 and 75.0 <= cg["turns"][0] <= 105.0

                    def _is_equal_45_chamfer(cg) -> bool:
                        return (
                            len(cg["verts"]) == 2
                            and 41.0 <= cg["turns"][0] <= 49.0
                            and 41.0 <= cg["turns"][1] <= 49.0
                        )

                    def _is_self_rounded(cg, *, has_multi_vert_sibling: bool = False) -> bool:
                        if len(cg["verts"]) >= 3:
                            return True
                        if len(cg["verts"]) == 2:
                            mx_t = max(cg["turns"])
                            mn_t = max(min(cg["turns"]), 1e-3)
                            skew_lim = 1.35 if has_multi_vert_sibling else 1.85
                            return (mx_t / mn_t) > skew_lim
                        return False

                    has_multi_vert = any(len(cg["verts"]) >= 3 for cg in corners_90)
                    any_rounded = any(_is_self_rounded(cg, has_multi_vert_sibling=has_multi_vert) for cg in corners_90)
                    if not any_rounded:
                        continue

                    # Symmetric D-shape / arched sill exemption (2 crisp 90-deg + 2 rounded corners)
                    n_crisp = sum(1 for cg in corners_90 if _is_crisp_90(cg))
                    n_self_rnd = sum(1 for cg in corners_90 if _is_self_rounded(cg, has_multi_vert_sibling=has_multi_vert))
                    is_symmetric_d_arch = (len(corners_90) == 4 and n_crisp == 2 and n_self_rnd == 2)

                    checked_rounded: list[dict] = []
                    for cg in corners_90:
                        if is_symmetric_d_arch and _is_crisp_90(cg):
                            continue
                        if _is_equal_45_chamfer(cg) and n_self_rnd == 0:
                            continue
                        checked_rounded.append(cg)
                        g_turns = cg["turns"]
                        segs = cg["segs"]
                        mx_t = max(g_turns)
                        mn_t = max(min(g_turns), 1e-3)
                        raw_ratio = mx_t / mn_t
                        int_t = g_turns[1:-1] if len(g_turns) >= 4 else g_turns
                        int_ratio = max(int_t) / max(min(int_t), 1e-3)
                        eff_ratio = max(raw_ratio, int_ratio)

                        if segs < int(min_fillet_arc_segs):
                            obj_issues.append(
                                f"chopped rounded cutout corner (segs={segs} < {min_fillet_arc_segs}, turns={[round(x, 1) for x in g_turns]})"
                            )
                        elif mx_t > float(max_corner_step_deg):
                            obj_issues.append(
                                f"coarse rounded cutout corner (max_step={mx_t:.1f}deg > {max_corner_step_deg:.0f}deg, segs={segs})"
                            )
                        elif eff_ratio > float(max_step_angle_ratio):
                            obj_issues.append(
                                f"uneven rounded cutout corner steps (max/min={eff_ratio:.2f}x > {max_step_angle_ratio:.1f}x, turns={[round(x, 1) for x in g_turns]})"
                            )

                        # Check smooth interior fillet wall edges marked sharp (`not e.smooth`)
                        if len(cg["verts"]) >= 3:
                            for k_in in range(1, len(cg["verts"]) - 1):
                                if g_turns[k_in] > 32.0:
                                    continue
                                bm_v = bm.verts[cg["verts"][k_in]]
                                for we in bm_v.link_edges:
                                    if we.index in chain_e_set or len(we.link_faces) != 2:
                                        continue
                                    f0, f1 = we.link_faces[0], we.link_faces[1]
                                    if face_patch[f0.index] == pid or face_patch[f1.index] == pid:
                                        continue
                                    wdih = _edge_dihedral_deg(we)
                                    if 4.0 <= wdih <= 32.0 and not we.smooth:
                                        obj_issues.append(
                                            f"hard sharp crease inside smooth interior corner fillet (dihedral={wdih:.1f}deg <= 32deg, e.smooth=False)"
                                        )
                                        break

                    # 4-corner radius CV check (respecting bilateral / keyhole pair symmetry)
                    if len(checked_rounded) == 4 and all(c["est_radius"] > 1e-5 for c in checked_rounded):
                        radii = [c["est_radius"] for c in checked_rounded]
                        mean_r = sum(radii) / 4.0
                        std_r = math.sqrt(sum((r - mean_r) ** 2 for r in radii) / 4.0)
                        cv = std_r / max(mean_r, 1e-9)
                        if cv > float(max_arc_radius_cv):
                            is_bilateral_sym = any(
                                (abs(radii[a] - radii[b]) / max(0.5 * (radii[a] + radii[b]), 1e-7) <= 0.25)
                                and (abs(radii[c] - radii[d]) / max(0.5 * (radii[c] + radii[d]), 1e-7) <= 0.25)
                                for (a, b), (c, d) in (((0, 1), (2, 3)), ((1, 2), (3, 0)), ((0, 2), (1, 3)))
                            )
                            if not is_bilateral_sym:
                                obj_issues.append(
                                    f"inconsistent 4-corner fillet radii CV={cv:.2f} > {max_arc_radius_cv:.2f} "
                                    f"(R_mm={[round(r * 1000.0, 2) for r in radii]})"
                                )
        finally:
            bm.free()

        if obj_issues:
            # Deduplicate summary while reporting total count cleanly
            uniq = list(dict.fromkeys(obj_issues))
            sample = "; ".join(uniq[:3])
            more = f" (+{len(obj_issues) - min(3, len(uniq))} more)" if len(obj_issues) > 3 else ""
            violations.append(
                f"CORNER FILLET CONSISTENCY FAILURE on '{ob.name}': {sample}{more} — "
                f"author uniform rounded cutouts via vflib.quadflow.consistent_rounded_cutout_2d + offset_closed_poly_2d!"
            )

    return violations


def audit_boss_host_containment(
    objs,
    *,
    max_overhang_m: float = 0.0005,
    min_boss_segs: int = 10,
    max_boss_to_host_ratio: float = 1.55,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching cylindrical/revolved bosses AND mounted gusset ribs
    that overhang their planar mounting host block face by `> max_overhang_m` (default `0.5 mm`).

    Detects:
      1. Circular cylindrical/revolved bosses (`>= 10`-vert ring, `R >= 2 mm`, radial dev `< 1.5%`)
         intra-object and inter-object against planar host faces (`|n_host . A| >= 0.96`,
         boss center inside host 2D bounds, `boss_diam <= 1.55 * host_min_span`).
      2. Overhanging flat gusset ribs/blocks mounted on narrower host web faces into open air.

    Exempts intentional wide heads on narrow stems (`> 1.55x`, e.g. tables, lamps, suppressors),
    circular/cylindrical hosts, organic/glass/neon, and `vf_allow_boss_overhang=True`.
    """
    from collections import deque

    eligible = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not bool(o.get("vf_allow_boss_overhang"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_font_text"))
    ]
    if not eligible:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    obj_by_name: dict[str, object] = {o.name: o for o in eligible}
    bms: dict[str, bmesh.types.BMesh] = {}
    islands_map: dict[str, list[dict]] = {}
    obj_aabb: dict[str, tuple[Vector, Vector]] = {}
    host_patches_by_ob: dict[str, list[dict]] = {}
    boss_rings: list[dict] = []
    seen_boss_protos: set[tuple] = set()

    try:
        for ob in eligible:
            # Skip duplicate linked-mesh instances when checking self/local bosses if another identical prototype
            # is already parsed, unless it has a distinct world position against neighboring objects.
            # For ultra-high-poly CAD decorative meshes (> 25k faces, e.g. alloy wheels / brake rotors), skip
            # slow per-edge ring/patch crawling (CAD meshes are already validated by cad-sharp-crease & topology audits).
            if _is_cad_brep_mesh(ob) and len(ob.data.polygons) > 6000:
                continue
            bm = _world_bmesh(ob, evaluated=False)
            bms[ob.name] = bm
            vert_isl, isls = _connected_islands_data(bm)
            islands_map[ob.name] = isls
            if isls:
                obj_aabb[ob.name] = (
                    Vector((
                        min(it["lo"].x for it in isls),
                        min(it["lo"].y for it in isls),
                        min(it["lo"].z for it in isls),
                    )),
                    Vector((
                        max(it["hi"].x for it in isls),
                        max(it["hi"].y for it in isls),
                        max(it["hi"].z for it in isls),
                    )),
                )
            else:
                obj_aabb[ob.name] = (Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.0, 0.0)))
            ob_hps: list[dict] = []
            host_patches_by_ob[ob.name] = ob_hps

            # Skip heavy planar-patch/ring crawling on ultra-dense single-mesh decorative CAD sculptures
            if len(bm.faces) > 25000:
                continue

            # 1) Extract planar host patches per island
            n_faces = len(bm.faces)
            face_patch = [-1] * n_faces
            for f in bm.faces:
                if face_patch[f.index] != -1 or f.normal.length < 0.5:
                    continue
                gi = vert_isl[f.verts[0].index]
                pid = f.index
                q = deque([f])
                face_patch[f.index] = pid
                pfaces = [f]
                while q:
                    cf = q.popleft()
                    for e in cf.edges:
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == cf else e.link_faces[1]
                        if face_patch[nf.index] != -1 or nf.normal.length < 0.5:
                            continue
                        if vert_isl[nf.verts[0].index] != gi:
                            continue
                        if _edge_dihedral_deg(e) <= 2.0:
                            face_patch[nf.index] = pid
                            pfaces.append(nf)
                            q.append(nf)

                area_sum = sum(max(float(pf.calc_area()), 0.0) for pf in pfaces)
                if area_sum < 2e-5:
                    continue
                n_sum = Vector((0.0, 0.0, 0.0))
                pvert_ids: set[int] = set()
                for pf in pfaces:
                    n_sum += pf.normal * max(float(pf.calc_area()), 1e-9)
                    for v in pf.verts:
                        pvert_ids.add(v.index)
                if n_sum.length < 1e-9 or len(pvert_ids) < 3:
                    continue
                n_h = n_sum.normalized()
                u_h, v_h = _ortho_basis_for_plane(n_h)
                pts3 = [bm.verts[vi].co for vi in pvert_ids]
                c_h = sum(pts3, Vector((0.0, 0.0, 0.0))) / float(len(pts3))
                us = [float((p - c_h).dot(u_h)) for p in pts3]
                vs = [float((p - c_h).dot(v_h)) for p in pts3]
                u_min, u_max = min(us), max(us)
                v_min, v_max = min(vs), max(vs)
                host_w = u_max - u_min
                host_h = v_max - v_min
                if min(host_w, host_h) < 0.004:
                    continue

                # Check if host patch itself is circular (e.g. round barrel end or cylinder cap)
                is_circular_host = False
                if len(pvert_ids) >= int(min_boss_segs):
                    # Check outer boundary vertices of patch
                    p_set = {pf.index for pf in pfaces}
                    b_verts: set[int] = set()
                    for pf in pfaces:
                        for e in pf.edges:
                            if len(e.link_faces) != 2 or any(lf.index not in p_set for lf in e.link_faces):
                                b_verts.add(e.verts[0].index)
                                b_verts.add(e.verts[1].index)
                    if len(b_verts) >= int(min_boss_segs):
                        b_u = [float((bm.verts[vi].co - c_h).dot(u_h)) for vi in b_verts]
                        b_v = [float((bm.verts[vi].co - c_h).dot(v_h)) for vi in b_verts]
                        cu0 = 0.5 * (min(b_u) + max(b_u))
                        cv0 = 0.5 * (min(b_v) + max(b_v))
                        rs = [math.hypot(bu - cu0, bv - cv0) for bu, bv in zip(b_u, b_v)]
                        rmean = sum(rs) / len(rs)
                        if rmean >= 0.002 and (max(abs(r - rmean) for r in rs) / rmean) < 0.03:
                            is_circular_host = True

                if not is_circular_host:
                    hp_lo = Vector((
                        min(p.x for p in pts3),
                        min(p.y for p in pts3),
                        min(p.z for p in pts3),
                    ))
                    hp_hi = Vector((
                        max(p.x for p in pts3),
                        max(p.y for p in pts3),
                        max(p.z for p in pts3),
                    ))
                    ob_hps.append({
                        "ob": ob.name,
                        "isl_id": gi,
                        "c_h": c_h,
                        "n_h": n_h,
                        "u_h": u_h,
                        "v_h": v_h,
                        "u_min": u_min,
                        "u_max": u_max,
                        "v_min": v_min,
                        "v_max": v_max,
                        "host_w": host_w,
                        "host_h": host_h,
                        "host_min_span": min(host_w, host_h),
                        "is_circular": False,
                        "area": area_sum,
                        "pts3": pts3,
                        "lo": hp_lo,
                        "hi": hp_hi,
                    })

            # 2) Extract circular cylindrical/revolved boss rings (`>= 10` verts, `R >= 2 mm`, radial dev < 1.5%)
            # Candidate ring edges: crease/cap rim edges (dihedral >= 20 deg) OR smooth cylinder-cross edges
            # perpendicular to smooth curved cylinder sides (4..40 deg).
            # Precompute edge dihedral angles once (avoids redundant acos/vector ops inside loops).
            edge_dihs: dict[int, float] = {}
            cyl_side_verts: set[int] = set()
            for e in bm.edges:
                if len(e.link_faces) == 2:
                    d = _edge_dihedral_deg(e)
                    edge_dihs[e.index] = d
                    if 4.0 <= d <= 40.0:
                        cyl_side_verts.add(e.verts[0].index)
                        cyl_side_verts.add(e.verts[1].index)

            ring_adj: dict[int, list[int]] = {}
            for e in bm.edges:
                d = edge_dihs.get(e.index)
                if d is None:
                    continue
                v0i, v1i = e.verts[0].index, e.verts[1].index
                if d >= 20.0 or (v0i in cyl_side_verts and v1i in cyl_side_verts and d < 4.0):
                    ring_adj.setdefault(v0i, []).append(v1i)
                    ring_adj.setdefault(v1i, []).append(v0i)

            # Extract closed simple cycles from ring chains (forbidding >=60-deg turns so longitudinal
            # cylinder edges never hijack circumferential rings!). Bound visited/failed-edge exploration
            # cleanly so high-poly CAD meshes (>50k curved crease edges) stay strictly O(E)!
            visited_ring_edges: set[tuple[int, int]] = set()
            tried_starts: set[tuple[int, int]] = set()
            seen_ring_sigs: set[tuple] = set()
            for start_v, nbrs in ring_adj.items():
                for nxt_v in nbrs:
                    ek = (min(start_v, nxt_v), max(start_v, nxt_v))
                    if ek in visited_ring_edges or ek in tried_starts:
                        continue
                    tried_starts.add(ek)
                    path = [start_v, nxt_v]
                    path_edges = {ek}
                    closed = False
                    for _ in range(96):
                        cur = path[-1]
                        prev = path[-2]
                        d_in = bm.verts[cur].co - bm.verts[prev].co
                        if d_in.length < 1e-9:
                            break
                        d_in.normalize()
                        if len(path) >= 3:
                            p0, p1, p2 = bm.verts[path[0]].co, bm.verts[path[1]].co, bm.verts[path[2]].co
                            pl_n = (p1 - p0).cross(p2 - p1)
                            pl_n = pl_n.normalized() if pl_n.length > 1e-9 else None
                        else:
                            pl_n = None

                        cands = []
                        can_close = False
                        for nv in ring_adj.get(cur, ()):
                            if nv == prev:
                                continue
                            d_out = bm.verts[nv].co - bm.verts[cur].co
                            if d_out.length < 1e-9:
                                continue
                            d_out_n = d_out.normalized()
                            dot_turn = float(d_in.dot(d_out_n))
                            if dot_turn < 0.50:  # Reject >60 deg turns (prevents axial->ring jumps)
                                continue
                            if nv == start_v:
                                if len(path) >= int(min_boss_segs):
                                    can_close = True
                                continue
                            nek = (min(cur, nv), max(cur, nv))
                            if nek in visited_ring_edges or nek in path_edges:
                                continue
                            sc = dot_turn
                            if pl_n is not None:
                                sc -= 5.0 * abs(float(d_out_n.dot(pl_n)))
                            cands.append((sc, nv, nek))

                        if can_close:
                            closed = True
                            break
                        if not cands:
                            break
                        cands.sort(key=lambda it: it[0], reverse=True)
                        _best_sc, pick, pick_ek = cands[0]
                        path_edges.add(pick_ek)
                        path.append(pick)

                    if not closed or len(path) < int(min_boss_segs):
                        continue
                    visited_ring_edges.update(path_edges)
                    pts = [bm.verts[vi].co for vi in path]
                    c_r = sum(pts, Vector((0.0, 0.0, 0.0))) / float(len(pts))
                    # Fit plane normal via Newell's method
                    ax = Vector((0.0, 0.0, 0.0))
                    np_r = len(pts)
                    for k in range(np_r):
                        a_v = pts[k] - c_r
                        b_v = pts[(k + 1) % np_r] - c_r
                        ax += a_v.cross(b_v)
                    if ax.length < 1e-10:
                        continue
                    ax.normalize()
                    # Check planarity <= 0.4 mm
                    if max(abs(float((p - c_r).dot(ax))) for p in pts) > 0.0004:
                        continue
                    # Radial uniformity < 1.5% and R >= 2 mm
                    rs = [((p - c_r) - ax * float((p - c_r).dot(ax))).length for p in pts]
                    r_mean = sum(rs) / len(rs)
                    if r_mean < 0.002:
                        continue
                    if (max(abs(r - r_mean) for r in rs) / r_mean) >= 0.015:
                        continue
                    # Verify full 360-deg coverage (>= 300 deg)
                    u_r, v_r = _ortho_basis_for_plane(ax)
                    angs = sorted(math.atan2(float((p - c_r).dot(v_r)), float((p - c_r).dot(u_r))) for p in pts)
                    max_gap = max(
                        [(angs[(k + 1) % len(angs)] - angs[k]) % (2.0 * math.pi) for k in range(len(angs))]
                    )
                    if (2.0 * math.pi - max_gap) < math.radians(300.0):
                        continue

                    gi = vert_isl[path[0]]
                    sig = (
                        ob.name, gi,
                        round(c_r.x, 4), round(c_r.y, 4), round(c_r.z, 4),
                        round(r_mean, 4),
                    )
                    if sig in seen_ring_sigs:
                        continue
                    seen_ring_sigs.add(sig)
                    boss_rings.append({
                        "ob": ob.name,
                        "isl_id": gi,
                        "c": c_r,
                        "axis": ax,
                        "r": r_mean,
                        "n_verts": len(path),
                        "vert_ids": list(path),
                    })

        # 3) Precompute per-object AABB neighbor lists so boss-ring matching runs in O(N) spatial time
        #    instead of O(len(boss_rings) * len(host_patches)) all-pairs across an entire building!
        ob_names = list(bms.keys())
        neighbor_obs: dict[str, list[str]] = {nm: [nm] for nm in ob_names}
        pad_ob = 0.020
        for idx_a in range(len(ob_names)):
            na = ob_names[idx_a]
            loa, hia = obj_aabb[na]
            for idx_b in range(idx_a + 1, len(ob_names)):
                nb = ob_names[idx_b]
                lob, hib = obj_aabb[nb]
                if (
                    loa.x - pad_ob <= hib.x and hia.x + pad_ob >= lob.x
                    and loa.y - pad_ob <= hib.y and hia.y + pad_ob >= lob.y
                    and loa.z - pad_ob <= hib.z and hia.z + pad_ob >= lob.z
                ):
                    neighbor_obs[na].append(nb)
                    neighbor_obs[nb].append(na)

        isl_pts_cache: dict[tuple[str, int], list[Vector]] = {}
        isl_bvh_cache: dict[tuple[str, int], Any] = {}

        def _get_isl_v_pts(o_nm: str, isl_i: int) -> list[Vector]:
            ck = (o_nm, isl_i)
            hit = isl_pts_cache.get(ck)
            if hit is not None:
                return hit
            bm_loc = bms[o_nm]
            pts_loc = [bm_loc.verts[vi].co for vi in islands_map[o_nm][isl_i]["verts"]]
            isl_pts_cache[ck] = pts_loc
            return pts_loc

        def _get_isl_bvh(o_nm: str, isl_i: int):
            ck = (o_nm, isl_i)
            if ck in isl_bvh_cache:
                return isl_bvh_cache[ck]
            bvh_loc = _bvh_from_island(bms[o_nm], islands_map[o_nm][isl_i]["faces"])
            isl_bvh_cache[ck] = bvh_loc
            return bvh_loc

        # Match each detected circular boss ring ONLY against spatially overlapping planar host patches
        reported_boss_keys: set[tuple[str, str, int]] = set()
        for ring in boss_rings:
            b_ob = ring["ob"]
            b_isl = ring["isl_id"]
            c_r = ring["c"]
            ax = ring["axis"]
            r_b = ring["r"]
            diam_b = 2.0 * r_b
            bm_b = bms[b_ob]
            r_pad = r_b + 0.016
            rx_lo, rx_hi = c_r.x - r_pad, c_r.x + r_pad
            ry_lo, ry_hi = c_r.y - r_pad, c_r.y + r_pad
            rz_lo, rz_hi = c_r.z - r_pad, c_r.z + r_pad

            # Build compact spatial grid over `ob_hps_h` per host object so high-patch objects run in O(1) per ring
            for h_ob in neighbor_obs.get(b_ob, (b_ob,)):
                ob_hps_h = host_patches_by_ob.get(h_ob)
                if not ob_hps_h:
                    continue
                for hp in ob_hps_h:
                    hp_lo, hp_hi = hp["lo"], hp["hi"]
                    if (
                        rx_hi < hp_lo.x or hp_hi.x < rx_lo
                        or ry_hi < hp_lo.y or hp_hi.y < ry_lo
                        or rz_hi < hp_lo.z or hp_hi.z < rz_lo
                    ):
                        continue
                    h_isl = hp["isl_id"]
                    n_h = hp["n_h"]
                    if abs(float(n_h.dot(ax))) < 0.96:
                        continue
                    c_h = hp["c_h"]
                    u_h, v_h = hp["u_h"], hp["v_h"]

                    # Same-island guard: skip if host patch IS the boss's own cap or lies entirely inside boss cylinder
                    if h_ob == b_ob and h_isl == b_isl:
                        if all(
                            ((p - c_r) - n_h * float((p - c_r).dot(n_h))).length <= r_b * 1.06
                            for p in hp["pts3"]
                        ):
                            continue

                    # Check axial proximity: boss ring or boss island base sits within [-4 mm, +2 mm] of host plane
                    # and protrudes outward along +n_h
                    ring_t = float((c_r - c_h).dot(n_h))
                    if not (-0.004 <= ring_t <= 0.012):
                        continue
                    if h_ob == b_ob and h_isl == b_isl:
                        # Welded boss on same island: ring itself must sit right at base plane [-4, +2] mm
                        if not (-0.004 <= ring_t <= 0.002):
                            continue
                        # Concave cutout/bore guard: a real protruding boss has cylindrical wall faces pointing
                        # OUTWARD radially away from `c_r` AND extending outward along `+n_h` (>= 0.8 mm), whereas
                        # a circular hole/barrel bore has wall normals pointing INWARD toward `c_r`!
                        r_vids = set(ring.get("vert_ids") or ())
                        rad_dots: list[float] = []
                        max_out_n = -1e9
                        for vi in r_vids:
                            bv = bm_b.verts[vi]
                            for le in bv.link_edges:
                                ov = le.other_vert(bv)
                                if ov.index in r_vids:
                                    continue
                                dn = float((ov.co - bv.co).dot(n_h))
                                if dn > max_out_n:
                                    max_out_n = dn
                            for lf in bv.link_faces:
                                if lf.normal.length < 1e-8 or abs(float(lf.normal.dot(ax))) > 0.45:
                                    continue
                                fc = lf.calc_center_median()
                                rad = (fc - c_r) - ax * float((fc - c_r).dot(ax))
                                if rad.length > 1e-6:
                                    rad_dots.append(float(lf.normal.dot(rad.normalized())))
                        if max_out_n < 0.0008:
                            continue
                        if rad_dots and (sum(rad_dots) / len(rad_dots)) < -0.25:
                            continue
                    else:
                        isl_v_pts = _get_isl_v_pts(b_ob, b_isl)
                        t_vals = [float((p - c_h).dot(n_h)) for p in isl_v_pts]
                        t_min, t_max = min(t_vals), max(t_vals)
                        # Boss must protrude in +n_h by >= 1 mm and base must seat within [-4, +2] mm of host plane
                        if t_max < 0.001 or not (-0.004 <= t_min <= 0.002):
                            continue

                    # Boss center must lie inside host 2D bounds
                    cu = float((c_r - c_h).dot(u_h))
                    cv = float((c_r - c_h).dot(v_h))
                    if not (hp["u_min"] <= cu <= hp["u_max"] and hp["v_min"] <= cv <= hp["v_max"]):
                        continue

                    # Occluded internal-bulkhead guard: if another outward-facing host patch on the SAME object
                    # lies STRICTLY IN FRONT of `hp` along +n_h (between `hp` and the boss tip) and covers `c_r`,
                    # then `hp` is a buried internal wall (e.g. receiver rear seal block behind outer cheek) — skip!
                    if h_ob == b_ob and h_isl != b_isl:
                        occluded_by_outer = False
                        for hp2 in ob_hps_h:
                            if hp2 is hp or hp2["isl_id"] == b_isl:
                                continue
                            if float(hp2["n_h"].dot(n_h)) < 0.96:
                                continue
                            dn_front = float((hp2["c_h"] - c_h).dot(n_h))
                            if not (0.0004 <= dn_front <= 0.0045):
                                continue
                            cu2 = float((c_r - hp2["c_h"]).dot(hp2["u_h"]))
                            cv2 = float((c_r - hp2["c_h"]).dot(hp2["v_h"]))
                            if hp2["u_min"] <= cu2 <= hp2["u_max"] and hp2["v_min"] <= cv2 <= hp2["v_max"]:
                                occluded_by_outer = True
                                break
                        if occluded_by_outer:
                            continue

                    # Wide-head-on-narrow-stem exemption (> 1.55x)
                    host_min = hp["host_min_span"]
                    if host_min <= 1e-6 or diam_b > float(max_boss_to_host_ratio) * host_min:
                        continue

                    ov_u = max(0.0, hp["u_min"] - (cu - r_b), (cu + r_b) - hp["u_max"])
                    ov_v = max(0.0, hp["v_min"] - (cv - r_b), (cv + r_b) - hp["v_max"])
                    overhang = max(ov_u, ov_v)
                    if overhang > float(max_overhang_m):
                        overhang_pts = []
                        for vi_r in (ring.get("vert_ids") or ()):
                            pr = bm_b.verts[vi_r].co
                            pu = float((pr - c_h).dot(u_h))
                            pv = float((pr - c_h).dot(v_h))
                            if (
                                pu < hp["u_min"] - float(max_overhang_m)
                                or pu > hp["u_max"] + float(max_overhang_m)
                                or pv < hp["v_min"] - float(max_overhang_m)
                                or pv > hp["v_max"] + float(max_overhang_m)
                            ):
                                overhang_pts.append(pr)
                        if overhang_pts:
                            backed_all = True
                            cand_bvhs = []
                            host_self_bvh = _get_isl_bvh(h_ob, h_isl)
                            if host_self_bvh is not None:
                                cand_bvhs.append((True, host_self_bvh))
                            for _o_nm in neighbor_obs.get(b_ob, (b_ob,)):
                                for _k_isl, _k_dat in enumerate(islands_map[_o_nm]):
                                    if (_o_nm == b_ob and _k_isl == b_isl) or (_o_nm == h_ob and _k_isl == h_isl):
                                        continue
                                    if (
                                        c_r.x + r_b + 0.006 < _k_dat["lo"].x or _k_dat["hi"].x + 0.006 < c_r.x - r_b
                                        or c_r.y + r_b + 0.006 < _k_dat["lo"].y or _k_dat["hi"].y + 0.006 < c_r.y - r_b
                                        or c_r.z + r_b + 0.006 < _k_dat["lo"].z or _k_dat["hi"].z + 0.006 < c_r.z - r_b
                                    ):
                                        continue
                                    _kb = _get_isl_bvh(_o_nm, _k_isl)
                                    if _kb is not None:
                                        cand_bvhs.append((False, _kb))
                            if cand_bvhs:
                                for op in overhang_pts:
                                    op_plane = op - n_h * float((op - c_h).dot(n_h))
                                    pt_backed = False
                                    for is_self_host, cb in cand_bvhs:
                                        max_back_d = 0.0018 if is_self_host else 0.0015
                                        loc_bk, _nbk, _ibk, d_bk = cb.ray_cast(op_plane + n_h * 0.0005, -n_h, max_back_d)
                                        if loc_bk is not None and d_bk is not None and d_bk <= max_back_d:
                                            pt_backed = True
                                            break
                                        if _is_point_strictly_inside_bvh(op_plane - n_h * 0.0005, cb):
                                            pt_backed = True
                                            break
                                    if not pt_backed:
                                        backed_all = False
                                        break
                            else:
                                backed_all = False
                            if backed_all:
                                continue

                        rkey = (b_ob, h_ob, b_isl)
                        if rkey in reported_boss_keys:
                            continue
                        reported_boss_keys.add(rkey)
                        pair_label = f"'{b_ob}' (isl {b_isl}) on '{h_ob}'" if b_ob != h_ob else f"'{b_ob}' (boss isl {b_isl} on host isl {h_isl})"
                        ob_b_obj = obj_by_name.get(b_ob)
                        ob_h_obj = obj_by_name.get(h_ob)
                        b_isl_faces = [bms[b_ob].faces[fi] for fi in islands_map[b_ob][b_isl]["faces"] if 0 <= fi < len(bms[b_ob].faces)]
                        h_isl_faces = [bms[h_ob].faces[fi] for fi in islands_map[h_ob][h_isl]["faces"] if 0 <= fi < len(bms[h_ob].faces)]
                        bz_id, bz_lbl = dominant_zone_for_faces(ob_b_obj, bms[b_ob], b_isl_faces)
                        hz_id, hz_lbl = dominant_zone_for_faces(ob_h_obj, bms[h_ob], h_isl_faces)
                        z_pair = f"{bz_lbl}->{hz_lbl}" if bz_lbl != hz_lbl else bz_lbl
                        tip_cen_mm, tip_bbox_mm = (
                            points_world_centroid_and_bbox_mm(overhang_pts)
                            if overhang_pts
                            else (world_pt_to_mm(c_r), None)
                        )
                        violations.append(
                            f"BOSS OVERHANG FAILURE: circular boss on {pair_label} "
                            f"(R={r_b * 1000.0:.2f} mm / OD={diam_b * 1000.0:.2f} mm) overhangs planar host face "
                            f"({hp['host_w'] * 1000.0:.1f}x{hp['host_h'] * 1000.0:.1f} mm) by +{overhang * 1000.0:.2f} mm "
                            f"(limit {max_overhang_m * 1000.0:.2f} mm) — clamp via vflib.quadflow.clamp_boss_radius_to_host_face!"
                            + format_zone_tag(z_pair, tip_cen_mm)
                        )
                        emit_diagnostic(
                            audit="boss-overhang-audit",
                            severity="error",
                            obj_name=b_ob,
                            zone=z_pair,
                            zone_ids=[z for z in (bz_id, hz_id) if z > 0],
                            count=1,
                            centroid_mm=tip_cen_mm,
                            bbox_mm=tip_bbox_mm,
                            detail=f"circular boss overhangs host by +{overhang * 1000.0:.2f} mm",
                        )

        # 4) Overhanging flat gusset ribs / mounted blocks on narrower web faces (intra-object, prototype-deduplicated!)
        boss_isl_keys = {(r["ob"], r["isl_id"]) for r in boss_rings}
        seen_rib_protos: set[tuple] = set()
        for ob in eligible:
            if ob.name not in bms or bool(ob.get("vf_arch_role")):
                continue
            rib_pkey = (
                ob.data.as_pointer(),
                round(abs(float(ob.scale.x)), 4),
                round(abs(float(ob.scale.y)), 4),
                round(abs(float(ob.scale.z)), 4),
            )
            if rib_pkey in seen_rib_protos:
                continue
            seen_rib_protos.add(rib_pkey)
            isls = islands_map[ob.name]
            if len(isls) < 2:
                continue
            bm = bms[ob.name]
            # Fast AABB pre-filter + lazy BVH construction (avoids building 100s of BVHs on multi-part racks!)
            cand_ribs: list[tuple[int, dict, list]] = []
            for i_idx, rib in enumerate(isls):
                if (ob.name, i_idx) in boss_isl_keys:
                    continue
                if len(rib["verts"]) > 128 or len(rib["verts"]) < 8:
                    continue
                rd = rib["dims"]
                if min(rd.x, rd.y, rd.z) > 0.015 or max(rd.x, rd.y, rd.z) > 0.12:
                    continue
                r_faces = [bm.faces[fi] for fi in rib["faces"] if 0 <= fi < len(bm.faces)]
                r_edge_ids = {e.index for f in r_faces for e in f.edges}
                euler_chi = len(rib["verts"]) - len(r_edge_ids) + len(r_faces)
                if euler_chi <= 0:
                    continue
                cand_ribs.append((i_idx, rib, r_faces))
            if not cand_ribs:
                continue
            for i_idx, rib, r_faces in cand_ribs:
                rd = rib["dims"]
                aabb_nbrs = [
                    j_idx for j_idx, host in enumerate(isls)
                    if j_idx != i_idx
                    and not (
                        rib["hi"].x + 0.002 < host["lo"].x or host["hi"].x + 0.002 < rib["lo"].x
                        or rib["hi"].y + 0.002 < host["lo"].y or host["hi"].y + 0.002 < rib["lo"].y
                        or rib["hi"].z + 0.002 < host["lo"].z or host["hi"].z + 0.002 < rib["lo"].z
                    )
                ]
                if not aabb_nbrs:
                    continue
                bvh_r = _get_isl_bvh(ob.name, i_idx)
                if bvh_r is None:
                    continue
                touching = []
                for j_idx in aabb_nbrs:
                    bvh_h = _get_isl_bvh(ob.name, j_idx)
                    if bvh_h is not None and bvh_r.overlap(bvh_h):
                        touching.append(j_idx)
                # Evaluate ribs/gusset blocks against the combined envelope of ALL sibling islands they contact
                # (catches ribs overhanging a narrower web even when their overhanging tips brush cheek rails!)
                if not touching:
                    continue
                if all((ob.name, hi_idx) in boss_isl_keys for hi_idx in touching):
                    continue
                rib_vol = max(rd.x * rd.y * rd.z, 1e-12)
                host_vols = sum(
                    max(isls[hi_idx]["dims"].x * isls[hi_idx]["dims"].y * isls[hi_idx]["dims"].z, 1e-12)
                    for hi_idx in touching
                )
                if rib_vol >= 0.65 * host_vols:
                    continue
                u_lo = Vector((
                    min(isls[hi_idx]["lo"].x for hi_idx in touching),
                    min(isls[hi_idx]["lo"].y for hi_idx in touching),
                    min(isls[hi_idx]["lo"].z for hi_idx in touching),
                ))
                u_hi = Vector((
                    max(isls[hi_idx]["hi"].x for hi_idx in touching),
                    max(isls[hi_idx]["hi"].y for hi_idx in touching),
                    max(isls[hi_idx]["hi"].z for hi_idx in touching),
                ))
                u_dims = u_hi - u_lo
                # Check if rib is strictly narrower/shorter than touching host union on BOTH other axes
                # and overhangs along the 3rd width axis `ax` into open air past ALL touching structure
                for ax in (0, 1, 2):
                    o1, o2 = (k for k in (0, 1, 2) if k != ax)
                    r_span = rib["hi"][ax] - rib["lo"][ax]
                    h_span = u_hi[ax] - u_lo[ax]
                    if h_span < 0.006 or r_span <= h_span + float(max_overhang_m):
                        continue
                    if r_span > float(max_boss_to_host_ratio) * h_span:
                        continue
                    if rib["dims"][o1] > u_dims[o1] + 0.001 or rib["dims"][o2] > u_dims[o2] + 0.001:
                        continue
                    # Exempt small through-pins / roll pins (<= 5 mm square/circular cross-section protruding axially!)
                    d_o1, d_o2 = rib["dims"][o1], rib["dims"][o2]
                    if max(d_o1, d_o2) <= 0.0055 and (min(d_o1, d_o2) / max(d_o1, d_o2, 1e-6)) >= 0.75:
                        continue
                    # Rib must sit WITHIN host bounds on BOTH mounting axes (exempts end-mounted T-handles / latches / end-caps!)
                    if (
                        rib["lo"][o1] < u_lo[o1] - 0.0015 or rib["hi"][o1] > u_hi[o1] + 0.0015
                        or rib["lo"][o2] < u_lo[o2] - 0.0015 or rib["hi"][o2] > u_hi[o2] + 0.0015
                    ):
                        continue
                    ov1 = min(rib["hi"][o1], u_hi[o1]) - max(rib["lo"][o1], u_lo[o1])
                    ov2 = min(rib["hi"][o2], u_hi[o2]) - max(rib["lo"][o2], u_lo[o2])
                    if ov1 < 0.35 * max(rib["dims"][o1], 1e-6) or ov2 < 0.35 * max(rib["dims"][o2], 1e-6):
                        continue
                    rc_ax = rib["center"][ax]
                    if not (u_lo[ax] <= rc_ax <= u_hi[ax]):
                        continue
                    ov_lo = max(0.0, u_lo[ax] - rib["lo"][ax])
                    ov_hi = max(0.0, rib["hi"][ax] - u_hi[ax])
                    ov_max = max(ov_lo, ov_hi)
                    if ov_max > max(float(max_overhang_m), 0.0010):
                        rkey = (ob.name, ob.name, i_idx)
                        if rkey in reported_boss_keys:
                            break
                        reported_boss_keys.add(rkey)
                        ax_nm = ("X", "Y", "Z")[ax]
                        rz_id, rz_lbl = dominant_zone_for_faces(ob, bm, r_faces)
                        h_faces_all = [
                            bm.faces[fi]
                            for hi_idx in touching
                            for fi in isls[hi_idx]["faces"]
                            if 0 <= fi < len(bm.faces)
                        ]
                        hz_id, hz_lbl = dominant_zone_for_faces(ob, bm, h_faces_all)
                        z_pair = f"{rz_lbl}->{hz_lbl}" if rz_lbl != hz_lbl else rz_lbl
                        cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(r_faces)
                        violations.append(
                            f"RIB/BLOCK OVERHANG FAILURE on '{ob.name}': mounted rib/gusset island {i_idx} "
                            f"({ax_nm}-span={r_span * 1000.0:.2f} mm) overhangs host envelope "
                            f"({ax_nm}-span={h_span * 1000.0:.2f} mm) by +{ov_max * 1000.0:.2f} mm into open air "
                            f"(limit {max_overhang_m * 1000.0:.2f} mm) — clamp rib width strictly inside host face!"
                            + format_zone_tag(z_pair, cen_mm)
                        )
                        emit_diagnostic(
                            audit="boss-overhang-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_pair,
                            zone_ids=[z for z in (rz_id, hz_id) if z > 0],
                            count=1,
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"rib/gusset island {i_idx} overhangs host by +{ov_max * 1000.0:.2f} mm",
                        )
                        break
    finally:
        for bm in bms.values():
            bm.free()

    return violations


def audit_control_housing_clipping_and_stray_islands(
    objs,
    *,
    max_control_wall_penetration_m: float = 0.0045,
    max_inner_cavity_protrusion_m: float = 0.0015,
    max_stray_cube_verts: int = 32,
    max_floating_island_gap_m: float = 0.00025,
    check_open_receiver_ends: bool = True,
) -> list[str]:
    """UNIVERSAL 3-in-1 HARD QA ERROR gate catching:
      - (D1) Control/hardware objects piercing through hollow housing walls into internal cavities
             (`> 1.5 mm` past inner wall or `> 4.5 mm` solid penetration) or Trigger intersecting
             trigger guard / outer flank (exempts cylindrical axles `r <= 4.5 mm` or `vf_through_axle=True`).
      - (D2) Untagged sharp stray cubes (`<= 32v`, `f_ortho_obb >= 0.98`, `r_razor >= 0.90`) poking/embedded
             `> 25%` in a housing wall, OR untagged loose islands floating `> 0.25 mm` inside same mesh
             (`vf_allow_floating_island=True` opt-out).
      - (D3) Open receiver ends (`boundary_edges > 0` OR `>= 3` unobstructed `+Y` core rays on a `9x9`
             grid passing front-to-back, exempting `r <= 6.5 mm` bore/buffer axis & FCG trigger slot).
    """
    _CONTROL_TOKENS = (
        "trigger", "safety", "selector", "boltcatch", "bolt_catch", "magrelease", "mag_release",
        "controls", "control", "latch", "lever", "button", "paddle", "charginghandle", "charging_handle",
    )
    _HOUSING_TOKENS = (
        "receiver", "upper", "lower", "housing", "chassis", "handguard", "shroud",
    )
    _RECEIVER_TOKENS = ("receiver", "upperreceiver", "upper_receiver", "lowerreceiver", "lower_receiver")
    _MULTI_PIECE_EXEMPT_TOKENS = {
        "bolt", "bolts", "screw", "screws", "pin", "pins", "rivet", "rivets",
        "fastener", "fasteners", "ammo", "cartridge", "round", "rounds",
        "buis", "sight", "sights", "letter", "letters", "text", "sign", "plaque",
        "decal", "button", "buttons", "knob", "knobs", "hinge", "hinges",
        "window", "door", "louver", "vent", "breeze", "slat", "railing", "fence",
        "baluster", "shelf", "crate", "tile", "brick", "chair", "table", "stool",
        "lamp", "light", "fixture", "cabinet", "controls", "adapterbolts", "takedownpins",
    }

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    def _is_arch_obj(o) -> bool:
        low = o.name.lower()
        return bool(o.get("vf_arch_role")) or bool(o.get("vf_bay_door")) or bool(o.get("vf_door_leaf")) or any(
            k in low for k in ("wall_shell", "window", "door", "portal", "skylight", "storefront", "curtain", "plinth")
        )

    def _is_housing(o) -> bool:
        if _is_arch_obj(o) or _is_organic_or_deforming_surface(o):
            return False
        low = o.name.lower()
        if any(k in low for k in ("optic", "sight", "buis", "rail_", "underrail", "glass")):
            return False
        return any(k in low for k in _HOUSING_TOKENS)

    def _is_control(o) -> bool:
        if _is_arch_obj(o):
            return False
        if bool(o.get("vf_weapon_control")):
            return True
        low = o.name.lower()
        if "guard" in low or "receiver" in low or "handguard" in low:
            return False
        return any(k in low for k in _CONTROL_TOKENS)

    def _is_receiver(o) -> bool:
        if _is_arch_obj(o) or _is_organic_or_deforming_surface(o) or bool(o.get("vf_allow_open_receiver")):
            return False
        low = o.name.lower()
        if any(k in low for k in ("optic", "sight", "glass", "rail", "adapter")):
            return False
        return any(k in low for k in _RECEIVER_TOKENS)

    bms: dict[str, bmesh.types.BMesh] = {}
    isls_map: dict[str, list[dict]] = {}
    bvhs_map: dict[str, BVHTree] = {}
    aabb_map: dict[str, tuple[Vector, Vector]] = {}

    try:
        for ob in meshes:
            bm = _world_bmesh(ob, evaluated=False)
            bms[ob.name] = bm
            _vi, isls = _connected_islands_data(bm)
            isls_map[ob.name] = isls
            bvhs_map[ob.name] = BVHTree.FromBMesh(bm)
            if bm.verts:
                xs = [v.co.x for v in bm.verts]
                ys = [v.co.y for v in bm.verts]
                zs = [v.co.z for v in bm.verts]
                aabb_map[ob.name] = (Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))
            else:
                aabb_map[ob.name] = (Vector((0, 0, 0)), Vector((0, 0, 0)))

        housing_obs = [o for o in meshes if _is_housing(o)]
        control_obs = [o for o in meshes if _is_control(o)]

        # ---- (D1) Control/hardware vs hollow housing wall pierce-through & Trigger clipping ----
        def _is_cylindrical_axle(bm_c, isl_c) -> bool:
            if len(isl_c["verts"]) < 16:
                return False
            dims = isl_c["dims"]
            spans = [(dims.x, 0), (dims.y, 1), (dims.z, 2)]
            spans.sort(reverse=True)
            long_len, long_ax = spans[0]
            r1 = 0.5 * spans[1][0]
            r2 = 0.5 * spans[2][0]
            if max(r1, r2) > 0.0045 or max(r1, r2) < 1e-4:
                return False
            if long_len < 1.3 * max(r1, r2) * 2.0:
                return False
            if min(r1, r2) / max(r1, r2) < 0.85:
                return False
            o1, o2 = spans[1][1], spans[2][1]
            c1, c2 = isl_c["center"][o1], isl_c["center"][o2]
            rs = [math.hypot(bm_c.verts[vi].co[o1] - c1, bm_c.verts[vi].co[o2] - c2) for vi in isl_c["verts"]]
            rm = sum(rs) / len(rs)
            return rm > 1e-4 and (max(abs(r - rm) for r in rs) / rm) < 0.12

        for ctrl_ob in control_obs:
            if bool(ctrl_ob.get("vf_through_axle")) or bool(ctrl_ob.get("vf_nested_fit")):
                continue
            c_low = ctrl_ob.name.lower()
            is_trigger = (
                str(ctrl_ob.get("vf_weapon_control") or "").strip().lower() == "trigger"
                or ("trigger" in c_low and "guard" not in c_low and "controls" not in c_low)
            )
            bm_c = bms[ctrl_ob.name]
            c_isls = isls_map[ctrl_ob.name]
            c_lo, c_hi = aabb_map[ctrl_ob.name]

            for h_ob in housing_obs:
                if h_ob == ctrl_ob:
                    continue
                h_lo, h_hi = aabb_map[h_ob.name]
                if (
                    c_hi.x < h_lo.x or h_hi.x < c_lo.x
                    or c_hi.y < h_lo.y or h_hi.y < c_lo.y
                    or c_hi.z < h_lo.z or h_hi.z < c_lo.z
                ):
                    continue
                bvh_h = bvhs_map[h_ob.name]
                if not bvhs_map[ctrl_ob.name].overlap(bvh_h):
                    continue

                worst_msg = None
                for ci_idx, c_isl in enumerate(c_isls):
                    if _is_cylindrical_axle(bm_c, c_isl):
                        continue
                    ilo, ihi = c_isl["lo"], c_isl["hi"]
                    if (
                        ihi.x < h_lo.x or h_hi.x < ilo.x
                        or ihi.y < h_lo.y or h_hi.y < ilo.y
                        or ihi.z < h_lo.z or h_hi.z < ilo.z
                    ):
                        continue

                    # Trigger clipping test: reject solid penetration > 1.2 mm into trigger guard / outer flank
                    if is_trigger:
                        max_pen = 0.0
                        pts = [bm_c.verts[vi].co for vi in c_isl["verts"]]
                        pts.extend(bm_c.faces[fi].calc_center_median() for fi in c_isl["faces"])
                        for p in pts:
                            if not (h_lo.x <= p.x <= h_hi.x and h_lo.y <= p.y <= h_hi.y and h_lo.z <= p.z <= h_hi.z):
                                continue
                            _, _, _, d_s = bvh_h.find_nearest(p)
                            if d_s is not None and d_s > 0.0012 and _is_point_strictly_inside_bvh(p, bvh_h):
                                if d_s > max_pen:
                                    max_pen = d_s
                        if max_pen > 0.0012:
                            worst_msg = (
                                f"CONTROL CLIPPING (D1): Trigger '{ctrl_ob.name}' intersects solid housing/guard "
                                f"'{h_ob.name}' by {max_pen * 1000.0:.2f} mm (> 1.20 mm) — clear trigger slot & guard!"
                            )
                            break
                        continue

                    # Non-trigger control: (a) pierces BOTH outer & inner wall into hollow cavity (> 1.5 mm past inner wall)
                    h_cx = 0.5 * (h_lo.x + h_hi.x)
                    ov_y0, ov_y1 = max(ilo.y, h_lo.y), min(ihi.y, h_hi.y)
                    ov_z0, ov_z1 = max(ilo.z, h_lo.z), min(ihi.z, h_hi.z)
                    pierced_mm = 0.0
                    if ov_y1 > ov_y0 and ov_z1 > ov_z0:
                        y_samps = [ov_y0 + (ov_y1 - ov_y0) * t for t in (0.25, 0.5, 0.75)]
                        z_samps = [ov_z0 + (ov_z1 - ov_z0) * t for t in (0.25, 0.5, 0.75)]
                        for side_sign in (-1.0, 1.0):
                            # Does island extend outside this flank?
                            if side_sign < 0 and ilo.x >= h_cx:
                                continue
                            if side_sign > 0 and ihi.x <= h_cx:
                                continue
                            rd = Vector((-side_sign, 0.0, 0.0))  # cast inward from outside flank
                            x_start = (h_lo.x - 0.05) if side_sign < 0 else (h_hi.x + 0.05)
                            for yq in y_samps:
                                for zq in z_samps:
                                    # Collect up to 2 inward wall hits (outer skin, inner skin)
                                    hits_x = []
                                    cur = Vector((x_start, yq, zq))
                                    for _ in range(4):
                                        loc, _nrm, _ti, _d = bvh_h.ray_cast(cur, rd, 0.25)
                                        if loc is None:
                                            break
                                        hits_x.append(float(loc.x))
                                        cur = loc + rd * 1e-4
                                    if len(hits_x) >= 2:
                                        x_out, x_in = hits_x[0], hits_x[1]
                                        wall_t = abs(x_in - x_out)
                                        if 0.0005 <= wall_t <= 0.012:
                                            if side_sign < 0:
                                                if ilo.x < x_out - 0.0004 and ihi.x > x_in + float(max_inner_cavity_protrusion_m):
                                                    pierced_mm = max(pierced_mm, (ihi.x - x_in) * 1000.0)
                                            else:
                                                if ihi.x > x_out + 0.0004 and ilo.x < x_in - float(max_inner_cavity_protrusion_m):
                                                    pierced_mm = max(pierced_mm, (x_in - ilo.x) * 1000.0)
                    if pierced_mm > float(max_inner_cavity_protrusion_m) * 1000.0:
                        worst_msg = (
                            f"CONTROL WALL PIERCE-THROUGH (D1): '{ctrl_ob.name}' (isl {ci_idx}) pierces BOTH outer & inner "
                            f"walls of hollow housing '{h_ob.name}' by {pierced_mm:.2f} mm past inner wall "
                            f"(limit {max_inner_cavity_protrusion_m * 1000.0:.2f} mm) — seat controls flush on outer wall or use cylindrical axles!"
                        )
                        break

                    # (b) Solid penetration > max_control_wall_penetration_m (4.5 mm)
                    max_pen = 0.0
                    pts = [bm_c.verts[vi].co for vi in c_isl["verts"]]
                    stride = max(1, len(pts) // 250)
                    for p in pts[::stride]:
                        if not (h_lo.x <= p.x <= h_hi.x and h_lo.y <= p.y <= h_hi.y and h_lo.z <= p.z <= h_hi.z):
                            continue
                        _, _, _, d_s = bvh_h.find_nearest(p)
                        if d_s is not None and d_s > float(max_control_wall_penetration_m) and _is_point_strictly_inside_bvh(p, bvh_h):
                            if d_s > max_pen:
                                max_pen = d_s
                    if max_pen > float(max_control_wall_penetration_m):
                        worst_msg = (
                            f"CONTROL SOLID PENETRATION (D1): '{ctrl_ob.name}' (isl {ci_idx}) penetrates solid wall of "
                            f"'{h_ob.name}' by {max_pen * 1000.0:.2f} mm (limit {max_control_wall_penetration_m * 1000.0:.2f} mm)!"
                        )
                        break

                if worst_msg:
                    violations.append(worst_msg)

        # ---- (D2) Stray untagged sharp cubes & detached internal floating islands (> 0.25 mm) ----
        def _island_ortho_and_razor(bm_o, isl_o) -> tuple[float, float]:
            fs = [bm_o.faces[fi] for fi in isl_o["faces"] if bm_o.faces[fi].normal.length > 0.5]
            if not fs:
                return 0.0, 0.0
            areas = [max(float(f.calc_area()), 0.0) for f in fs]
            tot_a = sum(areas)
            if tot_a <= 1e-10:
                return 0.0, 0.0
            # Dominant face normal -> orthogonal triple
            best_f = max(range(len(fs)), key=lambda k: areas[k])
            e1 = fs[best_f].normal.normalized()
            cos3 = math.cos(math.radians(3.0))
            perp = [fs[k].normal.normalized() for k in range(len(fs)) if abs(float(fs[k].normal.dot(e1))) < 0.25]
            if perp:
                e2 = (perp[0] - e1 * float(perp[0].dot(e1))).normalized()
                e3 = e1.cross(e2).normalized()
                ortho_a = sum(
                    areas[k] for k in range(len(fs))
                    if max(abs(float(fs[k].normal.dot(e1))), abs(float(fs[k].normal.dot(e2))), abs(float(fs[k].normal.dot(e3)))) >= cos3
                )
            else:
                ortho_a = sum(areas[k] for k in range(len(fs)) if abs(float(fs[k].normal.dot(e1))) >= cos3)
            f_ortho = ortho_a / tot_a
            f_set = {f.index for f in fs}
            len_gt1 = 0.0
            len_gt65 = 0.0
            seen_e: set[int] = set()
            for f in fs:
                for e in f.edges:
                    if e.index in seen_e or len(e.link_faces) != 2:
                        continue
                    seen_e.add(e.index)
                    if e.link_faces[0].index not in f_set or e.link_faces[1].index not in f_set:
                        continue
                    th = _edge_dihedral_deg(e)
                    el = float(e.calc_length())
                    if th > 1.0:
                        len_gt1 += el
                    if th > 65.0:
                        len_gt65 += el
            r_raz = (len_gt65 / len_gt1) if len_gt1 > 1e-9 else 0.0
            return f_ortho, r_raz

        for ob in meshes:
            if _is_arch_obj(ob) or _is_organic_or_deforming_surface(ob):
                continue
            isls = isls_map[ob.name]
            if len(isls) < 2:
                continue
            bm = bms[ob.name]
            low = ob.name.lower()
            isl_bvhs = [_bvh_from_island(bm, it["faces"]) for it in isls]
            main_idx = max(range(len(isls)), key=lambda k: len(isls[k]["faces"]))
            main_isl = isls[main_idx]
            main_bvh = isl_bvhs[main_idx]

            # D2a: Sharp untagged stray cube poking/embedded > 25% in a housing wall
            if (
                (_is_housing(ob) or bool(ob.get("vf_monolithic_shell")))
                and main_bvh is not None
                and not any(bool(ob.get(k)) for k in ("vf_internal_interlock", "vf_recoil_lug", "vf_fastener", "vf_allow_floating_island"))
            ):
                # Detect periodic Picatinny lug clusters by matching rounded dimensions
                dim_counts: dict[tuple[int, int, int], int] = {}
                for it in isls:
                    dk = (int(round(it["dims"].x * 500)), int(round(it["dims"].y * 500)), int(round(it["dims"].z * 500)))
                    dim_counts[dk] = dim_counts.get(dk, 0) + 1

                stray_hits = []
                for idx_i, isl in enumerate(isls):
                    if idx_i == main_idx or len(isl["verts"]) > int(max_stray_cube_verts):
                        continue
                    dk = (int(round(isl["dims"].x * 500)), int(round(isl["dims"].y * 500)), int(round(isl["dims"].z * 500)))
                    if dim_counts.get(dk, 0) >= 4:
                        continue  # Periodic rail lugs
                    f_ortho, r_raz = _island_ortho_and_razor(bm, isl)
                    is_sharp_cube = (f_ortho >= 0.98 and r_raz >= 0.90)
                    # Also detect untagged beveled bar/key cubes (<= 24v, f_ortho >= 0.80) poking past receiver/housing front/rear end!
                    b_i = isl_bvhs[idx_i]
                    overlaps_any_housing = bool(
                        b_i is not None and any(
                            j != idx_i and isl_bvhs[j] is not None and b_i.overlap(isl_bvhs[j])
                            for j in range(len(isls))
                        )
                    )
                    pokes_end = (
                        overlaps_any_housing
                        and len(isl["verts"]) <= 24
                        and f_ortho >= 0.80
                        and (isl["hi"].y > main_isl["hi"].y + 0.002 or isl["lo"].y < main_isl["lo"].y - 0.002)
                    )
                    if not (is_sharp_cube or pokes_end):
                        continue
                    # Mirror twin exemption across X=0 (only if clearly off-center)
                    c_i = isl["center"]
                    if abs(c_i.x) > 0.002 and any(
                        j != idx_i
                        and abs(isls[j]["center"].x + c_i.x) < 0.001
                        and abs(isls[j]["center"].y - c_i.y) < 0.001
                        and abs(isls[j]["center"].z - c_i.z) < 0.001
                        for j in range(len(isls))
                    ):
                        continue
                    # Sample 27 AABB interior grid points + vertices to measure embedding / poking
                    s_pts = [bm.verts[vi].co for vi in isl["verts"]]
                    for fx in (0.2, 0.5, 0.8):
                        for fy in (0.2, 0.5, 0.8):
                            for fz in (0.2, 0.5, 0.8):
                                s_pts.append(Vector((
                                    isl["lo"].x + fx * isl["dims"].x,
                                    isl["lo"].y + fy * isl["dims"].y,
                                    isl["lo"].z + fz * isl["dims"].z,
                                )))
                    n_in = sum(1 for p in s_pts if _is_point_strictly_inside_bvh(p, main_bvh))
                    emb_frac = n_in / float(max(1, len(s_pts)))
                    if (is_sharp_cube and emb_frac > 0.25) or pokes_end:
                        stray_hits.append((idx_i, len(isl["verts"]), emb_frac, pokes_end))

                if stray_hits:
                    sample_s = ", ".join(
                        f"isl {i} ({nv}v, embedded={ef * 100:.0f}%{', pokes-end' if pk else ''})"
                        for i, nv, ef, pk in stray_hits[:3]
                    )
                    violations.append(
                        f"STRAY CUBE / INTERNAL ARTIFACT (D2) on '{ob.name}': {len(stray_hits)} sharp untagged cube(s) "
                        f"embedded/poking in housing wall ({sample_s}) — delete stray bars/keys or weld cleanly!"
                    )

            # D2b: Detached floating internal island (> 0.25 mm air gap inside same mesh)
            ob_toks = _split_identifier_tokens(ob.name)
            is_exempt_multipiece = (
                bool(ob.get("vf_allow_floating_island"))
                or bool(ob.get("vf_fastener"))
                or bool(ob.get("vf_through_axle"))
                or bool(ob_toks & _MULTI_PIECE_EXEMPT_TOKENS)
            )
            if not is_exempt_multipiece:
                float_hits = []
                for idx_i, isl in enumerate(isls):
                    if idx_i == main_idx or isl_bvhs[idx_i] is None:
                        continue
                    b_i = isl_bvhs[idx_i]
                    # Check overlap against ANY other island in the same mesh
                    touches_sibling = False
                    for idx_j, other in enumerate(isls):
                        if idx_j == idx_i or isl_bvhs[idx_j] is None:
                            continue
                        if (
                            isl["hi"].x + 0.001 < other["lo"].x or other["hi"].x + 0.001 < isl["lo"].x
                            or isl["hi"].y + 0.001 < other["lo"].y or other["hi"].y + 0.001 < isl["lo"].y
                            or isl["hi"].z + 0.001 < other["lo"].z or other["hi"].z + 0.001 < isl["lo"].z
                        ):
                            continue
                        if b_i.overlap(isl_bvhs[idx_j]):
                            touches_sibling = True
                            break
                    if touches_sibling:
                        continue

                    # Measure exact minimum surface distance to all other islands of the same mesh
                    d_min = float("inf")
                    v_pts = [bm.verts[vi].co for vi in isl["verts"]]
                    stride = max(1, len(v_pts) // 200)
                    for idx_j, other in enumerate(isls):
                        if idx_j == idx_i or isl_bvhs[idx_j] is None:
                            continue
                        b_j = isl_bvhs[idx_j]
                        for p in v_pts[::stride]:
                            _, _, _, d = b_j.find_nearest(p)
                            if d is not None and d < d_min:
                                d_min = d
                    if d_min > float(max_floating_island_gap_m) and d_min < float("inf"):
                        float_hits.append((idx_i, len(isl["verts"]), d_min))

                if float_hits:
                    sample_f = ", ".join(
                        f"isl {i} ({nv}v, gap={dm * 1000.0:.2f} mm)"
                        for i, nv, dm in float_hits[:3]
                    )
                    violations.append(
                        f"FLOATING INTERNAL ISLAND (D2) in '{ob.name}': {len(float_hits)} detached loose island(s) "
                        f"floating > {max_floating_island_gap_m * 1000.0:.2f} mm ({sample_f}) — "
                        f"weld flush (0.000 mm) to primary body or remove!"
                    )

        # ---- (D3) Open receiver ends (boundary edges OR >= 3 unobstructed +Y core rays on 9x9 grid) ----
        if check_open_receiver_ends:
            for ob in meshes:
                if not _is_receiver(ob):
                    continue
                bm = bms[ob.name]
                b_edges = sum(1 for e in bm.edges if len(e.link_faces) == 1)
                if b_edges > 0:
                    violations.append(
                        f"OPEN RECEIVER SHELL (D3) on '{ob.name}': {b_edges} open boundary edge(s) — "
                        f"seal front & rear receiver bulkheads watertight!"
                    )
                    continue

                lo, hi = aabb_map[ob.name]
                dx, dy, dz = hi.x - lo.x, hi.y - lo.y, hi.z - lo.z
                if dx < 0.010 or dy < 0.030 or dz < 0.010:
                    continue
                bvh_ob = bvhs_map[ob.name]
                x_mid = 0.5 * (lo.x + hi.x)
                y_mid = 0.5 * (lo.y + hi.y)
                z_mid = 0.5 * (lo.z + hi.z)
                is_lower = "lower" in ob.name.lower()
                unobstructed = 0
                tested_core = 0
                for ix in range(9):
                    xq = (lo.x + 0.18 * dx) + (0.64 * dx) * (ix / 8.0)
                    for iz in range(9):
                        zq = (lo.z + 0.18 * dz) + (0.64 * dz) * (iz / 8.0)
                        # Exempt r <= 6.5 mm central barrel bore / buffer axis
                        if math.hypot(xq - x_mid, zq - z_mid) <= 0.0065:
                            continue
                        # Exempt lower-receiver bottom FCG trigger slot strip
                        if is_lower and abs(xq - x_mid) <= 0.0050 and zq < lo.z + 0.35 * dz:
                            continue
                        # Confirm (xq, y_mid, zq) is inside the enclosed receiver core (walls on -X AND +X, plus +Z or -Z)
                        p_mid = Vector((xq, y_mid, zq))
                        hit_nx = bvh_ob.ray_cast(p_mid, Vector((-1.0, 0.0, 0.0)), dx)[0] is not None
                        hit_px = bvh_ob.ray_cast(p_mid, Vector((1.0, 0.0, 0.0)), dx)[0] is not None
                        if not (hit_nx and hit_px):
                            continue
                        hit_pz = bvh_ob.ray_cast(p_mid, Vector((0.0, 0.0, 1.0)), dz)[0] is not None
                        hit_nz = bvh_ob.ray_cast(p_mid, Vector((0.0, 0.0, -1.0)), dz)[0] is not None
                        if not (hit_pz or hit_nz):
                            continue
                        tested_core += 1
                        loc_y, _ny, _iy, _dy = bvh_ob.ray_cast(
                            Vector((xq, lo.y - 0.05, zq)), Vector((0.0, 1.0, 0.0)), dy + 0.10
                        )
                        if loc_y is None:
                            unobstructed += 1

                if unobstructed >= 3:
                    violations.append(
                        f"OPEN RECEIVER ENDS (D3) on '{ob.name}': {unobstructed}/{tested_core} core +Y rays pass "
                        f"straight front-to-back unobstructed (limit < 3) — seal front & rear bulkheads completely!"
                    )
    finally:
        for bm in bms.values():
            bm.free()

    return violations


def audit_weapon_riggable_control_separation(
    objs,
    *,
    asset_kind: str | None = None,
    subcategory: str | None = None,
    max_pivot_offset_m: float = 0.015,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate for firearm rigging readiness.

    Activates ONLY when `asset_kind == "weapon"` (excluding `melee_blade`) OR `>= 2` firearm
    part categories are detected among `objs`. Pure no-op (`[]`) on buildings, architecture,
    props, vehicles, organic, UGC, CAD single parts, and `melee_blade`.

    HARD ERROR if:
      1. A merged `*Controls*` blob with `>= 3` loose islands exists.
      2. No separate `Trigger` mesh exists (`vf_weapon_control == "trigger"` or `"trigger"` excl. `"guard"`).
      3. No separate `Safety`/`Selector` mesh exists (`vf_weapon_control == "selector"` or `"safety"`/`"selector"`).
      4. Any separate `Trigger`, `SafetySelector`, `BoltCatch`, or `MagRelease` has world pivot `ob.location`
         `> max_pivot_offset_m` (default `15 mm`) outside its own world AABB (catches forgotten `(0,0,0)` origin!).
      5. Any separate `Trigger` pivot lies below the upper 55% of the trigger's world Z span (`piv.z < z_min + 0.45 * z_span`).
    """
    kind_low = str(asset_kind or "").strip().lower()
    sub_low = str(subcategory or "").strip().lower()
    if sub_low in ("melee_blade", "melee", "sword", "knife", "blade"):
        return []
    if kind_low and kind_low != "weapon":
        return []

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
    ]
    if not meshes:
        return []

    # Auto-detect firearm scenes when `asset_kind` was not explicitly provided
    if kind_low != "weapon":
        _FIREARM_CATS = (
            ("receiver", ("receiver", "upperreceiver", "upper_receiver", "lowerreceiver", "lower_receiver")),
            ("handguard", ("handguard",)),
            ("barrel", ("barrel",)),
            ("muzzle", ("muzzle", "suppressor", "flashhider", "flash_hider")),
            ("mag", ("magazine", "_mag_", "mag_")),
            ("grip", ("pistolgrip", "pistol_grip")),
            ("charging", ("charginghandle", "charging_handle")),
            ("bcg", ("_bcg", "boltcarrier", "bolt_carrier")),
            ("buffer", ("buffertube", "buffer_tube", "stockadapter", "stock_adapter")),
        )
        matched_cats: set[str] = set()
        for o in meshes:
            if bool(o.get("vf_arch_role")):
                continue
            low = o.name.lower()
            for cat, toks in _FIREARM_CATS:
                if any(t in low for t in toks):
                    matched_cats.add(cat)
        if len(matched_cats) < 2:
            return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    def _world_aabb_of(o) -> tuple[Vector, Vector] | None:
        mw = o.matrix_world
        if not o.data.vertices:
            return None
        pts = [mw @ v.co for v in o.data.vertices]
        return (
            Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))),
        )

    # 1. Reject merged `*Controls*` blobs (>= 3 loose islands)
    for o in meshes:
        low = o.name.lower()
        if "controls" in low or "control_group" in low or "controlset" in low:
            bm = _world_bmesh(o, evaluated=False)
            try:
                _vi, isls = _connected_islands_data(bm)
                n_isl = len(isls)
            finally:
                bm.free()
            if n_isl >= 3:
                violations.append(
                    f"MERGED CONTROLS BLOB: '{o.name}' merges {n_isl} loose control islands into one static mesh "
                    f"— split into separate riggable Trigger, SafetySelector, BoltCatch, MagRelease & TakedownPins!"
                )

    # 2 & 3. Require separate Trigger and separate Safety/Selector meshes
    triggers = []
    selectors = []
    pivoted_controls = []
    for o in meshes:
        low = o.name.lower()
        ctrl_tag = str(o.get("vf_weapon_control") or "").strip().lower()
        is_trig = (
            ctrl_tag == "trigger"
            or ("trigger" in low and "guard" not in low and "receiver" not in low and "controls" not in low)
        )
        is_sel = (
            ctrl_tag in ("selector", "safety", "safety_selector")
            or (("safety" in low or "selector" in low) and "receiver" not in low and "controls" not in low)
        )
        is_bc = (
            ctrl_tag in ("bolt_catch", "boltcatch")
            or (("boltcatch" in low or "bolt_catch" in low) and "receiver" not in low and "controls" not in low)
        )
        is_mr = (
            ctrl_tag in ("mag_release", "magrelease")
            or (("magrelease" in low or "mag_release" in low) and "receiver" not in low and "controls" not in low)
        )
        if is_trig:
            triggers.append(o)
        if is_sel:
            selectors.append(o)
        if is_trig or is_sel or is_bc or is_mr:
            pivoted_controls.append((o, is_trig))

    if not triggers:
        violations.append(
            "MISSING SEPARATE RIGGABLE TRIGGER: no dedicated Trigger mesh found "
            "(name containing 'Trigger' excl. 'Guard' or vf_weapon_control='trigger') — "
            "build via vflib.weapons.add_quad_curved_trigger with pivot at trigger pin!"
        )
    if not selectors:
        violations.append(
            "MISSING SEPARATE RIGGABLE SAFETY/SELECTOR: no dedicated Safety/Selector mesh found "
            "(name containing 'Safety'/'Selector' or vf_weapon_control='selector') — "
            "build via vflib.weapons.add_quad_safety_selector with pivot at selector bore!"
        )

    # 4 & 5. Verify real mechanical pivot origins on Trigger, SafetySelector, BoltCatch, MagRelease
    for o, is_trig in pivoted_controls:
        aabb = _world_aabb_of(o)
        if aabb is None:
            continue
        lo, hi = aabb
        piv = o.matrix_world.translation
        out_dist = _point_outside_aabb_dist(piv, lo, hi)
        if out_dist > float(max_pivot_offset_m):
            violations.append(
                f"INVALID CONTROL PIVOT ORIGIN on '{o.name}': world pivot ({piv.x:.4f}, {piv.y:.4f}, {piv.z:.4f}) "
                f"lies {out_dist * 1000.0:.1f} mm outside its AABB (limit {max_pivot_offset_m * 1000.0:.1f} mm — "
                f"forgotten (0,0,0) origin!) — set ob.location to exact mechanical pivot axis!"
            )
        if is_trig:
            z_span = hi.z - lo.z
            upper_55_floor = lo.z + 0.45 * z_span
            if z_span > 1e-4 and piv.z < upper_55_floor:
                frac_pct = 100.0 * (piv.z - lo.z) / z_span
                violations.append(
                    f"INVALID TRIGGER PIVOT HEIGHT on '{o.name}': pivot Z={piv.z:.4f} m sits at {frac_pct:.1f}% "
                    f"of trigger Z span [{lo.z:.4f}..{hi.z:.4f}] (must lie in upper 55%, >= {upper_55_floor:.4f} m, "
                    f"at the upper trigger pin axis)!"
                )

    return violations


def _dominant_ortho_basis_from_bm(bm) -> tuple[Vector, Vector, Vector]:
    """Compute an orthonormal 3-axis basis `(ax0, ax1, ax2)` aligned to the mesh's dominant planar faces."""
    best_a = -1.0
    ax0 = Vector((1.0, 0.0, 0.0))
    for f in bm.faces:
        n = f.normal
        if n.length < 1e-8:
            continue
        a = float(f.calc_area())
        if a > best_a:
            best_a = a
            ax0 = n.normalized()

    best_b = -1.0
    ax1 = None
    for f in bm.faces:
        n = f.normal
        if n.length < 1e-8:
            continue
        nn = n.normalized()
        if abs(float(nn.dot(ax0))) > 0.25:
            continue
        a = float(f.calc_area())
        if a > best_b:
            best_b = a
            proj = nn - ax0 * float(nn.dot(ax0))
            if proj.length > 1e-6:
                ax1 = proj.normalized()
    if ax1 is None:
        ref_v = Vector((0.0, 0.0, 1.0)) if abs(ax0.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        ax1 = (ref_v - ax0 * float(ref_v.dot(ax0))).normalized()
    ax2 = ax0.cross(ax1).normalized()
    return ax0, ax1, ax2


def audit_weapon_craft_detail(
    objs,
    *,
    asset_kind: str | None = None,
    subcategory: str | None = None,
    detail_tier: str = "standard",
    min_receiver_faces: int = 220,
    min_handguard_faces: int = 220,
) -> dict[str, list[str]]:
    """ANTI-DETAIL-STRIPPING HARD QA GATE for firearm primary receivers & handguards.

    Activates ONLY at `detail_tier` in `("standard", "high", "ultra")` on firearm scenes
    (`asset_kind == "weapon"` excluding `melee_blade`, OR `>= 2` firearm part categories detected).
    Pure no-op (`{"errors": [], "warnings": []}`) on buildings, UGC, props, vehicles, organic,
    retexture, `melee_blade`, and `low`/`off` tiers.

    Catches stripped-down featureless flat-slab / blank-brick primary receiver & handguard hulls
    (e.g., a 112-face blank extruded rectangle with zero bevels, zero lightening pockets, zero
    chevrons, or zero slots/vents — built to dodge topology checks instead of using the v3.1
    quad-flow weapon primitives!).
    """
    errors: list[str] = []
    warnings: list[str] = []

    tier_low = str(detail_tier or "standard").strip().lower()
    if tier_low in ("low", "off"):
        return {"errors": errors, "warnings": warnings}

    kind_low = str(asset_kind or "").strip().lower()
    sub_low = str(subcategory or "").strip().lower()
    if sub_low in ("melee_blade", "melee", "sword", "knife", "blade"):
        return {"errors": errors, "warnings": warnings}
    if kind_low and kind_low != "weapon":
        return {"errors": errors, "warnings": warnings}

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_allow_simple_hull"))
        and not bool(o.get("vf_arch_role"))
    ]
    if not meshes:
        return {"errors": errors, "warnings": warnings}

    if kind_low != "weapon":
        _FIREARM_CATS = (
            ("receiver", ("receiver", "upperreceiver", "upper_receiver", "lowerreceiver", "lower_receiver")),
            ("handguard", ("handguard",)),
            ("barrel", ("barrel",)),
            ("muzzle", ("muzzle", "suppressor", "flashhider", "flash_hider")),
            ("mag", ("magazine", "_mag_", "mag_")),
            ("grip", ("pistolgrip", "pistol_grip")),
            ("charging", ("charginghandle", "charging_handle")),
            ("bcg", ("_bcg", "boltcarrier", "bolt_carrier")),
            ("buffer", ("buffertube", "buffer_tube", "stockadapter", "stock_adapter")),
        )
        matched_cats: set[str] = set()
        for o in meshes:
            low = o.name.lower()
            for cat, toks in _FIREARM_CATS:
                if any(t in low for t in toks):
                    matched_cats.add(cat)
        if len(matched_cats) < 2:
            return {"errors": errors, "warnings": warnings}

    _RECV_EXCL = (
        "pin", "plate", "endplate", "extension", "rail", "latch", "guard", "fence",
        "bolt", "cover", "port", "tower", "spring", "insert", "lug", "block", "collar",
        "screw", "nut", "adapter", "button", "catch", "release", "selector", "safety",
        "trigger", "hammer", "glass", "lens", "knob", "cap",
    )
    _HG_EXCL = (
        "cap", "ring", "collar", "nut", "bolt", "screw", "panel", "cover", "stop",
        "rail", "mount", "sling", "qd", "pin", "lug", "clamp",
    )

    bpy.context.view_layer.update()
    seen_protos: set[tuple] = set()

    for ob in sorted(meshes, key=lambda o: o.name):
        low = ob.name.lower()
        w_role = str(ob.get("vf_weapon_role") or "").strip().lower()
        is_receiver = (
            w_role in ("upper_receiver", "lower_receiver", "receiver")
            or (
                any(k in low for k in ("receiver", "upperreceiver", "lowerreceiver"))
                and not any(ex in low for ex in _RECV_EXCL)
            )
        )
        is_handguard = (not is_receiver) and (
            w_role in ("handguard", "forend")
            or (
                any(k in low for k in ("handguard", "forend"))
                and not any(ex in low for ex in _HG_EXCL)
            )
        )
        if not (is_receiver or is_handguard):
            continue

        pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
            is_receiver,
            is_handguard,
        )
        if pkey in seen_protos:
            continue
        seen_protos.add(pkey)

        bm = _world_bmesh(ob, evaluated=False)
        try:
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            n_faces = len(bm.faces)
            if n_faces == 0 or not bm.verts:
                continue
            xs = [v.co.x for v in bm.verts]
            ys = [v.co.y for v in bm.verts]
            zs = [v.co.z for v in bm.verts]
            dims = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
            max_dim = max(dims)
            if max_dim < 0.085:
                continue

            ax0, ax1, ax2 = _dominant_ortho_basis_from_bm(bm)
            ortho_faces = 0
            for f in bm.faces:
                n = f.normal
                if n.length < 1e-8:
                    continue
                nn = n.normalized()
                if max(abs(float(nn.dot(ax0))), abs(float(nn.dot(ax1))), abs(float(nn.dot(ax2)))) >= 0.996:
                    ortho_faces += 1
            ortho_face_pct = 100.0 * ortho_faces / max(1, n_faces)

            bevel_edges = 0
            for e in bm.edges:
                if len(e.link_faces) == 2:
                    ang = _edge_dihedral_deg(e)
                    if 5.0 < ang < 80.0:
                        bevel_edges += 1

            # Check lateral flank relief (recessed lightening pockets, stepped cheeks, chevrons, flared magwell)
            # Pick thinnest world axis (usually X on +Y-forward weapons) as lateral flank normal
            lat_idx = min(range(3), key=lambda i: dims[i])
            lat_ax = Vector((1.0 if lat_idx == 0 else 0.0, 1.0 if lat_idx == 1 else 0.0, 1.0 if lat_idx == 2 else 0.0))
            pos_depths: list[tuple[float, float]] = []
            neg_depths: list[tuple[float, float]] = []
            for f in bm.faces:
                n = f.normal
                if n.length < 1e-8:
                    continue
                dn = float(n.normalized().dot(lat_ax))
                if abs(dn) < 0.85:
                    continue
                fa = float(f.calc_area())
                if fa < 1e-7:
                    continue
                dc = float(f.calc_center_median().dot(lat_ax))
                if dn > 0:
                    pos_depths.append((dc, fa))
                else:
                    neg_depths.append((dc, fa))

            def _side_step_span(pairs: list[tuple[float, float]]) -> float:
                if len(pairs) < 2:
                    return 0.0
                tot_a = sum(a for _, a in pairs)
                sig = [d for d, a in pairs if a >= tot_a * 0.004]
                if len(sig) < 2:
                    return 0.0
                return float(max(sig) - min(sig))

            side_relief_m = max(_side_step_span(pos_depths), _side_step_span(neg_depths))

            all_faces = list(bm.faces)
            z_id, z_lbl = dominant_zone_for_faces(ob, bm, all_faces)
            cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(all_faces)

            if is_receiver:
                lim_f = int(min_receiver_faces)
                is_blank_brick = (
                    n_faces < lim_f
                    or (bevel_edges == 0 and ortho_face_pct >= 98.0)
                    or (n_faces < lim_f + 100 and bevel_edges < 12 and side_relief_m < 0.0006)
                )
                if is_blank_brick:
                    msg = (
                        f"STRIPPED / BLANK-BRICK RECEIVER on '{ob.name}' (tier={tier_low}): "
                        f"faces={n_faces} (min {lim_f}), bevel_edges={bevel_edges}, "
                        f"ortho_faces={ortho_face_pct:.1f}%, side_relief={side_relief_m * 1000.0:.2f} mm — "
                        f"DO NOT strip 3D billet pockets, bevels, chevrons, or flared magwell detail to dodge QA! "
                        f"Build with vflib.weapons.add_quad_sculpted_milled_shell_y / add_quad_monolithic_lower_chassis."
                        + format_zone_tag(z_lbl, cen_mm)
                    )
                    errors.append(msg)
                    emit_diagnostic(
                        audit="weapon-craft-detail-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=z_lbl,
                        zone_ids=[z_id] if z_id > 0 else [],
                        count=n_faces,
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"blank-brick receiver (faces={n_faces}, bevels={bevel_edges}, relief={side_relief_m * 1000.0:.2f}mm)",
                    )
                elif ortho_face_pct >= 92.0 and bevel_edges < 24 and side_relief_m < 0.0006:
                    msg = (
                        f"FLAT UNRELIEVED RECEIVER FLANKS on '{ob.name}' (tier={tier_low}): "
                        f"ortho_faces={ortho_face_pct:.1f}%, bevel_edges={bevel_edges}, "
                        f"side_relief={side_relief_m * 1000.0:.2f} mm — add machined side pockets, chamfered cheeks, "
                        f"or chevron serrations instead of flat planar slabs!"
                        + format_zone_tag(z_lbl, cen_mm)
                    )
                    warnings.append(msg)
                    emit_diagnostic(
                        audit="weapon-craft-detail-audit",
                        severity="warning",
                        obj_name=ob.name,
                        zone=z_lbl,
                        zone_ids=[z_id] if z_id > 0 else [],
                        count=n_faces,
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"flat unrelieved receiver flanks (bevels={bevel_edges}, relief={side_relief_m * 1000.0:.2f}mm)",
                    )
            elif is_handguard:
                lim_h = int(min_handguard_faces)
                if n_faces < lim_h or (bevel_edges == 0 and ortho_face_pct >= 98.0):
                    msg = (
                        f"STRIPPED / SOLID-BOX HANDGUARD on '{ob.name}' (tier={tier_low}): "
                        f"faces={n_faces} (min {lim_h}), bevel_edges={bevel_edges}, ortho_faces={ortho_face_pct:.1f}% — "
                        f"DO NOT strip octagonal chamfers, KeyMod/M-LOK slots, lower cooling vents, or chin cutbacks! "
                        f"Build with vflib.weapons.add_perforated_octagonal_handguard."
                        + format_zone_tag(z_lbl, cen_mm)
                    )
                    errors.append(msg)
                    emit_diagnostic(
                        audit="weapon-craft-detail-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=z_lbl,
                        zone_ids=[z_id] if z_id > 0 else [],
                        count=n_faces,
                        centroid_mm=cen_mm,
                        bbox_mm=bbox_mm,
                        detail=f"stripped handguard (faces={n_faces}, bevels={bevel_edges}, ortho={ortho_face_pct:.1f}%)",
                    )
        finally:
            bm.free()

    return {"errors": errors, "warnings": warnings}


def audit_furniture_joint_overhangs(
    objs,
    *,
    max_overhang_m: float = 0.002,
    max_splay_deg: float = 35.0,
    scene_scale: float | None = None,
) -> list[str]:
    """HARD QA ERROR (`furniture-joint-audit`): Detect chair/table legs & balustrade post caps overhanging hosts (v3.2).

    Catches TWO real close-up defects missed by strictly planar/orthogonal boss checks:
      1. Splayed or vertical furniture legs (chairs, stools, tables, benches) whose cylindrical/tapered
         top cap protrudes `> max_overhang_m` (`2 mm`) outside its under-seat apron/frame or tabletop!
      2. Balustrade/railing vertical posts whose flat top cap is exposed laterally (`> 2 mm`) beside an
         off-center handrail instead of seating coaxially via a centered saddle-neck stem!
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    sc = float(scene_scale) if scene_scale is not None else float(get_scene_scale_factor())
    sc = max(1e-4, sc)
    ov_tol = max(0.0005, float(max_overhang_m)) * sc
    cos_splay = math.cos(math.radians(max(5.0, min(60.0, float(max_splay_deg)))))

    target_kw = (
        "chair", "stool", "table", "bench", "desk", "sofa", "couch", "seating", "dining",
        "furniture", "balustr", "rail", "handrail", "guard", "banister", "counter", "bar", "booth",
        "rack", "stand", "pedestal", "display",
    )
    skip_kw = (
        "wall", "shell", "roof", "floor", "ceiling", "road", "sidewalk", "pavement",
        "botanical", "plant", "tree", "palm", "hedge", "weapon", "rifle", "pistol",
        "gun", "ugc", "hat", "helmet", "window", "door", "skylight", "hvac", "sign",
    )

    eligible = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not bool(o.get("vf_allow_boss_overhang"))
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_font_text"))
    ]
    if not eligible:
        return []

    target_obs = []
    for o in eligible:
        low = o.name.lower()
        aset = str(o.get("vf_asset_set") or "").lower()
        role = _arch_role(o)
        is_tgt = (
            role in ("balustrade", "railing", "furniture", "seating")
            or any(k in low or k in aset for k in target_kw)
        )
        if not is_tgt:
            continue
        if any(ex in low for ex in skip_kw) and role not in ("balustrade", "railing", "furniture", "seating"):
            continue
        target_obs.append(o)

    if not target_obs:
        return []

    bm_cache: dict[str, tuple[bpy.types.Object, bmesh.types.BMesh, list[dict], tuple[Vector, Vector]]] = {}
    violations: list[str] = []

    try:
        # Load target objects + any overlapping opaque neighbor objects (for cross-object post->rail checks)
        target_aabbs: list[tuple[Vector, Vector]] = []
        for ob in target_obs:
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
            lo = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
            hi = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
            target_aabbs.append((lo, hi))

        load_obs = list(target_obs)
        loaded_names = {o.name for o in load_obs}
        for o in eligible:
            if o.name in loaded_names:
                continue
            corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
            lo = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
            hi = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
            if any(_aabb_overlap(lo, hi, tlo, thi, margin=0.06 * sc) for tlo, thi in target_aabbs):
                load_obs.append(o)
                loaded_names.add(o.name)

        for ob in load_obs:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)
            if isls:
                olo = Vector((min(i["lo"].x for i in isls), min(i["lo"].y for i in isls), min(i["lo"].z for i in isls)))
                ohi = Vector((max(i["hi"].x for i in isls), max(i["hi"].y for i in isls), max(i["hi"].z for i in isls)))
            else:
                olo, ohi = Vector(), Vector()
            bm_cache[ob.name] = (ob, bm, isls, (olo, ohi))

        for ob in target_obs:
            _, bm, isls, (olo, ohi) = bm_cache[ob.name]
            if not isls:
                continue
            nbr_entries: list[tuple[str, bmesh.types.BMesh, dict]] = []
            for o_nm, (_, n_bm, n_isls, (nlo, nhi)) in bm_cache.items():
                if not _aabb_overlap(olo, ohi, nlo, nhi, margin=0.05 * sc):
                    continue
                for n_isl in n_isls:
                    nbr_entries.append((o_nm, n_bm, n_isl))

            reported_in_ob = 0
            for isl in isls:
                if reported_in_ob >= 6:
                    break
                d = isl["dims"]
                dz = float(d.z)
                if dz < 0.16 * sc or dz > 1.80 * sc:
                    continue
                iverts = [bm.verts[vi].co for vi in isl["verts"]]
                if len(iverts) < 12:
                    continue

                z_lo, z_hi = float(isl["lo"].z), float(isl["hi"].z)
                # Furniture legs & balustrade posts stand near the object's lower base (not floating 2 m up in an arch!)
                if z_lo > float(olo.z) + 0.35 * sc:
                    continue
                bot_pts = [p for p in iverts if p.z <= z_lo + 0.15 * dz]
                top_band = max(0.008 * sc, 0.04 * dz)
                top_pts = [p for p in iverts if p.z >= z_hi - top_band]
                mid_pts = [p for p in iverts if z_lo + 0.35 * dz <= p.z <= z_lo + 0.65 * dz]
                if len(bot_pts) < 4 or len(top_pts) < 4:
                    continue

                c_bot = sum(bot_pts, Vector((0.0, 0.0, 0.0))) / float(len(bot_pts))
                c_top = sum(top_pts, Vector((0.0, 0.0, 0.0))) / float(len(top_pts))
                axis = c_top - c_bot
                if axis.length < 0.15 * sc:
                    continue
                axis_n = axis.normalized()
                if abs(float(axis_n.z)) < cos_splay:
                    continue

                chk_pts = mid_pts if len(mid_pts) >= 4 else iverts
                rad_mid = []
                for p in chk_pts:
                    v_rel = p - c_bot
                    perp = v_rel - axis_n * float(v_rel.dot(axis_n))
                    rad_mid.append(float(perp.length))
                d_mid = 2.0 * max(rad_mid) if rad_mid else 0.0
                if not (0.012 * sc <= d_mid <= 0.14 * sc):
                    continue
                if axis.length / max(d_mid, 1e-5) < 3.0:
                    continue

                # Confirm island has an actual top-end cap (`normal.z >= 0.70`) rather than a sloped arch voussoir!
                ifaces_isl = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                has_top_cap = any(
                    f.normal.length > 0.5
                    and float(f.normal.z) >= 0.70
                    and float(f.calc_center_median().z) >= z_hi - 0.015 * sc
                    for f in ifaces_isl
                )
                if not has_top_cap:
                    continue

                cap_pts = [p for p in iverts if p.z >= z_hi - 0.003 * sc]
                if len(cap_pts) < 4:
                    cap_pts = top_pts
                c_cap = sum(cap_pts, Vector((0.0, 0.0, 0.0))) / float(len(cap_pts))
                r_cap = max(math.hypot(float(p.x - c_cap.x), float(p.y - c_cap.y)) for p in cap_pts)
                if r_cap < 0.005 * sc:
                    continue
                # Skip wide flared pedestal plates / bistro table bases welded to slender columns (`r_cap > 0.075 m`
                # or `r_cap > 2.2 * (0.5 * d_mid)`) — those are mounting flanges, NOT protruding leg/post caps!
                if r_cap > 0.075 * sc or r_cap > 2.2 * max(0.006 * sc, 0.5 * d_mid):
                    continue

                cap_lo = Vector((c_cap.x - r_cap - 0.03 * sc, c_cap.y - r_cap - 0.03 * sc, z_hi - 0.045 * sc))
                cap_hi = Vector((c_cap.x + r_cap + 0.03 * sc, c_cap.y + r_cap + 0.03 * sc, z_hi + 0.055 * sc))
                host_bvhs: list[BVHTree] = []
                for h_nm, h_bm, h_isl in nbr_entries:
                    if h_nm == ob.name and h_isl["id"] == isl["id"]:
                        continue
                    if not _aabb_overlap(cap_lo, cap_hi, h_isl["lo"], h_isl["hi"], margin=0.0):
                        continue
                    hb = _bvh_from_island(h_bm, h_isl["faces"])
                    if hb is not None:
                        host_bvhs.append(hb)
                if not host_bvhs:
                    continue

                covered_pts: list[Vector] = []
                uncovered_pts: list[Vector] = []
                up_v = Vector((0.0, 0.0, 1.0))
                dn_v = Vector((0.0, 0.0, -1.0))

                for p in cap_pts:
                    dv_xy = Vector((p.x - c_cap.x, p.y - c_cap.y, 0.0))
                    if dv_xy.length < 0.50 * r_cap:
                        continue
                    p_test = p - dv_xy.normalized() * min(0.0004 * sc, 0.05 * dv_xy.length)
                    is_cov = False
                    for hb in host_bvhs:
                        # Case 1: Directly seated under host underside/rail/saddle (`<= 12 mm` above cap)
                        loc_u, _nu, _iu, _du = hb.ray_cast(
                            Vector((p_test.x, p_test.y, p_test.z - 0.002 * sc)), up_v, 0.014 * sc
                        )
                        if loc_u is not None:
                            is_cov = True
                            break
                        # Case 2: Buried strictly INSIDE immediate enclosing apron/frame host
                        loc_top, _nt, _it, _dt = hb.ray_cast(
                            Vector((p_test.x, p_test.y, p_test.z + 0.0003 * sc)), up_v, 0.045 * sc
                        )
                        if loc_top is not None:
                            loc_bot, _nb, _ib, _db = hb.ray_cast(
                                Vector((p_test.x, p_test.y, p_test.z - 0.0003 * sc)), dn_v, 0.045 * sc
                            )
                            if loc_bot is not None:
                                is_cov = True
                                break
                    if is_cov:
                        covered_pts.append(p)
                    else:
                        uncovered_pts.append(p)

                if covered_pts and uncovered_pts:
                    max_ov = 0.0
                    for pu in uncovered_pts:
                        d_min = min(math.hypot(float(pu.x - pc.x), float(pu.y - pc.y)) for pc in covered_pts)
                        if d_min > max_ov:
                            max_ov = d_min
                    if max_ov > ov_tol:
                        reported_in_ob += 1
                        ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                        z_id, z_lbl = dominant_zone_for_faces(ob, bm, ifaces)
                        cen_mm, bbox_mm = points_world_centroid_and_bbox_mm(uncovered_pts)
                        violations.append(
                            f"EXPOSED LEG / POST JOINT OVERHANG on '{ob.name}': top cap (r={r_cap / sc * 1000.0:.1f}mm) "
                            f"protrudes {max_ov / sc * 1000.0:.1f}mm outside its mounting apron/saddle/rail host "
                            f"({len(uncovered_pts)}/{len(covered_pts) + len(uncovered_pts)} rim verts exposed; "
                            f"max allowed {max_overhang_m * 1000.0:.1f}mm) — inset splayed leg tops >= 10mm inside apron "
                            f"or align balustrade post coaxially under handrail with centered saddle-neck stem!"
                            + format_zone_tag(z_lbl, cen_mm)
                        )
                        emit_diagnostic(
                            audit="furniture-joint-audit",
                            severity="error",
                            obj_name=ob.name,
                            zone=z_lbl,
                            zone_ids=[z_id] if z_id > 0 else [],
                            count=len(uncovered_pts),
                            centroid_mm=cen_mm,
                            bbox_mm=bbox_mm,
                            detail=f"leg/post top cap overhangs host by {max_ov / sc * 1000.0:.1f}mm",
                        )
    finally:
        for _, bm, _, _ in bm_cache.values():
            bm.free()

    return violations


def audit_shading_modifier_hygiene(
    objs,
    *,
    require_modifiers: bool = True,
    check_order: bool = True,
) -> list[str]:
    """HARD QA ERROR (`shading-modifier-hygiene-audit`): Enforce smooth rounded shading + `EDGE_SPLIT` -> `WEIGHTED_NORMAL` with ZERO stamped `sharp_edge` marks (v3.3).

    Checks every non-baked, non-CAD-B-Rep, non-exempt mesh:
      1. ZERO stamped `sharp_edge` attributes / hard-edge marks (unless explicitly exempt via `vf_cad_brep=True` or `vf_allow_sharp_edges=True`).
      2. Modifier stack order strictly `EDGE_SPLIT` BEFORE `WEIGHTED_NORMAL` (reverse order smears flat normals `2.6° -> 45.4°`!), with `EDGE_SPLIT.use_edge_sharp == False`.
      3. When `require_modifiers=True`: enforces `Shade Smooth` (`use_smooth=True` on polygons) AND live `EDGE_SPLIT` + `WEIGHTED_NORMAL` modifiers on non-baked source meshes (opt-out: `vf_is_baked=True` or `vf_allow_no_shading_modifiers=True`).
    Fix via `vflib.geo.apply_smooth_rounded_shading(ob, split_angle_deg=35.0|45.0)` (or `copy_shading_modifiers` for linked instances).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_no_export"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_is_baked"))
        and not _is_cad_brep_mesh(o)
        and not (bool(o.get("vf_cad_source")) and bool(o.get("vf_cad_weighted_normals")) and len(o.modifiers) == 0)
    ]
    if not meshes:
        return []

    violations: list[str] = []
    seen_sharp_meshes: set[int] = set()

    for ob in meshes:
        me = ob.data
        allow_sharp = bool(ob.get("vf_allow_sharp_edges"))
        allow_no_mods = bool(ob.get("vf_allow_no_shading_modifiers"))
        me_ptr = me.as_pointer() if me is not None else 0

        # World centroid for semantic zone diagnostic
        corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
        cen = sum(corners, Vector((0.0, 0.0, 0.0))) / float(max(1, len(corners)))
        cen_mm = world_pt_to_mm(cen)
        z_lbl = f"{ob.name}:shading"

        # 1. Stamped `sharp_edge` check (deduplicated per Mesh datablock)
        if not allow_sharp and me_ptr not in seen_sharp_meshes:
            seen_sharp_meshes.add(me_ptr)
            sharp_cnt = 0
            sharp_attr = me.attributes.get("sharp_edge")
            if sharp_attr is not None and len(sharp_attr.data) > 0:
                vals = [False] * len(sharp_attr.data)
                sharp_attr.data.foreach_get("value", vals)
                sharp_cnt = sum(1 for v in vals if v)
            elif len(me.edges) > 0 and hasattr(me.edges[0], "use_edge_sharp"):
                vals = [False] * len(me.edges)
                me.edges.foreach_get("use_edge_sharp", vals)
                sharp_cnt = sum(1 for v in vals if v)
            if sharp_cnt > 0:
                violations.append(
                    f"STAMPED SHARP EDGES on '{ob.name}': {sharp_cnt} sharp_edge mark(s) found — "
                    f"strip all sharp_edge marks and apply Shade Smooth + EDGE_SPLIT -> WEIGHTED_NORMAL "
                    f"via vflib.geo.apply_smooth_rounded_shading()!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="shading-modifier-hygiene-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[],
                    count=sharp_cnt,
                    centroid_mm=cen_mm,
                    detail=f"{sharp_cnt} stamped sharp_edge mark(s)",
                )

        # 2. Modifier stack inspection (per-object — modifiers live on Object, NOT Mesh!)
        es_idx = None
        es_mod = None
        wn_idx = None
        wn_mod = None
        for idx_m, md in enumerate(ob.modifiers):
            if not getattr(md, "show_viewport", True):
                continue
            if md.type == "EDGE_SPLIT" and es_idx is None:
                es_idx, es_mod = idx_m, md
            elif md.type == "WEIGHTED_NORMAL" and wn_idx is None:
                wn_idx, wn_mod = idx_m, md

        if check_order and es_idx is not None and wn_idx is not None and wn_idx < es_idx:
            violations.append(
                f"REVERSED SHADING MODIFIER ORDER on '{ob.name}': WEIGHTED_NORMAL (idx={wn_idx}) appears "
                f"BEFORE EDGE_SPLIT (idx={es_idx}) — smears flat normals up to 45°! Place EDGE_SPLIT strictly "
                f"BEFORE WEIGHTED_NORMAL via vflib.geo.apply_smooth_rounded_shading()!"
                + format_zone_tag(z_lbl, cen_mm)
            )
            emit_diagnostic(
                audit="shading-modifier-hygiene-audit",
                severity="error",
                obj_name=ob.name,
                zone=z_lbl,
                zone_ids=[],
                count=1,
                centroid_mm=cen_mm,
                detail=f"WEIGHTED_NORMAL (idx {wn_idx}) placed before EDGE_SPLIT (idx {es_idx})",
            )

        if es_mod is not None and bool(getattr(es_mod, "use_edge_sharp", False)) and not allow_sharp:
            violations.append(
                f"EDGE_SPLIT USES SHARP MARKS on '{ob.name}': set use_edge_sharp=False & use_edge_angle=True "
                f"via vflib.geo.apply_smooth_rounded_shading()!"
                + format_zone_tag(z_lbl, cen_mm)
            )
            emit_diagnostic(
                audit="shading-modifier-hygiene-audit",
                severity="error",
                obj_name=ob.name,
                zone=z_lbl,
                zone_ids=[],
                count=1,
                centroid_mm=cen_mm,
                detail="EDGE_SPLIT modifier has use_edge_sharp=True",
            )

        # 3. Shade Smooth + EDGE_SPLIT + WEIGHTED_NORMAL presence check
        if require_modifiers and not allow_no_mods and len(me.polygons) >= 4:
            smooth_flags = [False] * len(me.polygons)
            me.polygons.foreach_get("use_smooth", smooth_flags)
            flat_cnt = sum(1 for s in smooth_flags if not s)
            # Purely flat-authored structural horizontal slabs (`floor_slab`/`roof_slab`/`site_ground`) with 0 sharp marks
            role_sh = _arch_role(ob)
            if (
                flat_cnt == len(me.polygons)
                and role_sh in ("floor", "floor_slab", "slab", "roof", "roof_slab", "site_ground", "site_pavement")
                and es_mod is None
                and wn_mod is None
            ):
                continue
            missing_parts: list[str] = []
            if flat_cnt > 0:
                missing_parts.append(f"{flat_cnt}/{len(me.polygons)} flat-shaded polygon(s)")
            if es_mod is None:
                missing_parts.append("missing EDGE_SPLIT modifier")
            if wn_mod is None:
                missing_parts.append("missing WEIGHTED_NORMAL modifier")
            if missing_parts:
                violations.append(
                    f"MISSING SMOOTH ROUNDED SHADING STACK on '{ob.name}': {', '.join(missing_parts)} — "
                    f"apply Shade Smooth + EDGE_SPLIT -> WEIGHTED_NORMAL via "
                    f"vflib.geo.apply_smooth_rounded_shading(ob) (and copy_shading_modifiers on linked instances)!"
                    + format_zone_tag(z_lbl, cen_mm)
                )
                emit_diagnostic(
                    audit="shading-modifier-hygiene-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=z_lbl,
                    zone_ids=[],
                    count=len(missing_parts),
                    centroid_mm=cen_mm,
                    detail=", ".join(missing_parts),
                )

    return violations
