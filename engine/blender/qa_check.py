"""Mesh/asset QA: z-fighting, detached parts, normals, topology, transforms, UVs, weights, materials
(faces on empty slots, unused slots, missing texture files, data maps set to sRGB),
detail-tier consistency (hard error), and architectural wall/door/lamp integrity audits.

Pass the objects of ONE asset (they are checked together: islands far from all others = floating).
Usage:
  blender -b f.blend -P qa_check.py -- [--objects A B] [--profile game|render|print|roblox]
      [--detail-tier low|standard|high|ultra|off] [--eps 0.001] [--tol 0.002] [--no-modifiers]
      [--max-tris 300000]
  MCP: import qa_check; print(qa_check.run(objects=["Chair"], profile="game", detail_tier="standard"))
Returns {"pass": bool, "errors": [...], "warnings": [...], "detail_tier": str,
         "detail_consistency": {...}, "arch_audits": {...}, "objects": {name: metrics}}.
"""
import json
import math
import os
import sys
from collections import Counter, defaultdict

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

sys.path.insert(0, os.path.dirname(__file__))
import _bpyx as bx  # noqa: E402
from vflib import integrity as vf_integrity  # noqa: E402

# check -> severity per profile ("e" error, "w" warning, None skip)
# Detail disparity (`det`) and architectural integrity (`arch`) are ALWAYS hard QA errors!
PROFILES = {
    #               zfight floating inverted inconsist nonmanif boundary degen dupes ngons scale uv  weights materials detail arch ugc
    "game":       dict(zf="e", fl="e", inv="e", inc="e", nm="w", bd=None, dg="e", dup="w", ng="w", sc="e", uv="e", wt="e", mt="e", det="e", arch="e", ugc=None),
    "render":     dict(zf="e", fl="e", inv="w", inc="w", nm=None, bd=None, dg="w", dup="w", ng=None, sc="w", uv="w", wt="w", mt="e", det="e", arch="e", ugc=None),
    "print":      dict(zf="e", fl="e", inv="e", inc="e", nm="e", bd="e", dg="e", dup="e", ng=None, sc="w", uv=None, wt=None, mt=None, det="e", arch="e", ugc=None),
    "roblox":     dict(zf="e", fl="e", inv="e", inc="e", nm="w", bd="w", dg="e", dup="w", ng="e", sc="e", uv="e", wt="e", mt="e", det="e", arch="e", ugc=None),
    "roblox-ugc": dict(zf="e", fl="e", inv="e", inc="e", nm="e", bd="e", dg="e", dup="w", ng="e", sc="e", uv="e", wt="e", mt="e", det="e", arch="e", ugc="e"),
}
TRI_LIMIT = {"roblox": 20000, "roblox-ugc": 4000}


DATA_INPUTS = {"Roughness", "Metallic", "Normal", "Alpha", "Specular IOR Level", "Coat Weight", "Coat Roughness",
               "Transmission Weight", "Subsurface Weight", "Anisotropic", "Sheen Weight", "IOR"}
DATA_NODES = {"NORMAL_MAP", "BUMP", "DISPLACEMENT", "VECTOR_DISPLACEMENT"}


def _feeds(sock, depth=4):
    """(node type, input name) pairs a socket reaches through up to `depth` nodes."""
    out = set()
    for lk in sock.links:
        n = lk.to_node
        out.add((n.type, lk.to_socket.name))
        if depth and n.type not in DATA_NODES and n.type != "BSDF_PRINCIPLED":
            for o in n.outputs:
                out |= _feeds(o, depth - 1)
    return out


def _material_issues(ob):
    """[(severity_is_error, message)] for slots, faces and image textures."""
    me, slots, out = ob.data, ob.material_slots, []
    idx = [0] * len(me.polygons)
    me.polygons.foreach_get("material_index", idx)
    used = set(idx)
    bad = sorted(i for i in used if i >= len(slots) or slots[i].material is None)
    if bad or not slots:
        out.append((True, f"{ob.name}: faces use empty/missing material slot(s) {bad or [0]} (grey in engines)"))
    unused = [s.name or str(i) for i, s in enumerate(slots) if i not in used]
    if unused:
        out.append((False, f"{ob.name}: unused material slot(s) {unused} (extra draw calls in some exporters)"))
    for i in sorted(used):
        mat = slots[i].material if i < len(slots) else None
        if mat is None or not mat.node_tree:
            continue
        for n in mat.node_tree.nodes:
            if n.type != "TEX_IMAGE":
                continue
            img = n.image
            if img is None:
                if n.outputs["Color"].is_linked or n.outputs["Alpha"].is_linked:
                    out.append((False, f"{mat.name}: image node {n.name!r} has no image"))
                continue
            if img.source == "FILE" and not img.packed_file and not os.path.exists(bpy.path.abspath(img.filepath)):
                out.append((True, f"{mat.name}: missing texture file {img.filepath!r}"))
            reach = _feeds(n.outputs["Color"])
            data_use = sorted({s for t, s in reach if t == "BSDF_PRINCIPLED" and s in DATA_INPUTS}
                              | {t.lower() for t, _s in reach if t in DATA_NODES})
            if data_use and not img.colorspace_settings.is_data:
                out.append((True, f"{mat.name}: {img.name} feeds {data_use} but is {img.colorspace_settings.name} "
                                  "(must be Non-Color)"))
            if img.colorspace_settings.is_data and ("BSDF_PRINCIPLED", "Base Color") in reach:
                out.append((False, f"{mat.name}: {img.name} is Non-Color but drives Base Color (looks washed out)"))
    return out


_SHADING_ONLY_MOD_TYPES = {"EDGE_SPLIT", "WEIGHTED_NORMAL"}


def _mesh_world(ob, use_mods):
    """bmesh of the (evaluated) object in world space, triangulated copy kept separately.

    v3.3: Shading-only modifiers (`EDGE_SPLIT`, `WEIGHTED_NORMAL`) are excluded from
    topological evaluation so non-destructive `EDGE_SPLIT` never produces false
    `boundary_edges`, `duplicate_verts`, or fragmented islands during QA!
    """
    bm = bmesh.new()
    if use_mods:
        active_mods = [md for md in ob.modifiers if getattr(md, "show_viewport", True)]
        topo_mods = [md for md in active_mods if md.type not in _SHADING_ONLY_MOD_TYPES]
        if not topo_mods:
            bm.from_mesh(ob.data)
        else:
            split_mods = [md for md in active_mods if md.type == "EDGE_SPLIT"]
            try:
                for sm in split_mods:
                    sm.show_viewport = False
                if split_mods:
                    bpy.context.view_layer.update()
                dg = bpy.context.evaluated_depsgraph_get()
                bm.from_object(ob, dg)
            except (RuntimeError, ValueError):
                bm.from_mesh(ob.data)
            finally:
                for sm in split_mods:
                    sm.show_viewport = True
                if split_mods:
                    bpy.context.view_layer.update()
    else:
        bm.from_mesh(ob.data)
    bm.transform(ob.matrix_world)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return bm


def _islands(bm):
    parent = list(range(len(bm.verts)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for e in bm.edges:
        a, b = find(e.verts[0].index), find(e.verts[1].index)
        if a != b:
            parent[a] = b
    roots = [find(i) for i in range(len(bm.verts))]
    remap = {r: n for n, r in enumerate(dict.fromkeys(roots))}
    return [remap[r] for r in roots]


def _point_in_tri(p, a, b, c, n):
    for u, v in ((a, b), (b, c), (c, a)):
        if (v - u).cross(p - u).dot(n) < -1e-9:
            return False
    return True


def _poly_area_2d(poly):
    n = len(poly)
    if n < 3:
        return 0.0
    a2 = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a2 += x0 * y1 - x1 * y0
    return 0.5 * abs(a2)


def _clip_poly_2d(subject, clip):
    """Sutherland-Hodgman 2D convex polygon clipping (`clip` must be CCW)."""
    out = list(subject)
    nc = len(clip)
    for i in range(nc):
        if not out:
            return []
        ax, ay = clip[i]
        bx, by = clip[(i + 1) % nc]
        ex, ey = bx - ax, by - ay
        inp = out
        out = []
        sx, sy = inp[-1]
        s_in = (ex * (sy - ay) - ey * (sx - ax)) >= -1e-12
        for px, py in inp:
            p_in = (ex * (py - ay) - ey * (px - ax)) >= -1e-12
            if p_in:
                if not s_in:
                    dx, dy = px - sx, py - sy
                    denom = ex * dy - ey * dx
                    if abs(denom) > 1e-15:
                        t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                        out.append((sx + t * dx, sy + t * dy))
                out.append((px, py))
            elif s_in:
                dx, dy = px - sx, py - sy
                denom = ex * dy - ey * dx
                if abs(denom) > 1e-15:
                    t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                    out.append((sx + t * dx, sy + t * dy))
            sx, sy, s_in = px, py, p_in
    return out


def _tri_2d_overlap_ratio(a1, b1, c1, n1, a2, b2, c2):
    """Return `overlap_area / min(area1, area2)` of two 3D triangles projected onto `n1`'s plane."""
    u = n1.orthogonal()
    if u.length < 1e-8:
        return 0.0
    u.normalize()
    v = n1.cross(u)
    if v.length < 1e-8:
        return 0.0
    v.normalize()

    p1 = [(a1.dot(u), a1.dot(v)), (b1.dot(u), b1.dot(v)), (c1.dot(u), c1.dot(v))]
    p2 = [(a2.dot(u), a2.dot(v)), (b2.dot(u), b2.dot(v)), (c2.dot(u), c2.dot(v))]

    # Fast 2D AABB pre-reject
    if (
        max(p1[0][0], p1[1][0], p1[2][0]) < min(p2[0][0], p2[1][0], p2[2][0]) - 1e-9
        or max(p2[0][0], p2[1][0], p2[2][0]) < min(p1[0][0], p1[1][0], p1[2][0]) - 1e-9
        or max(p1[0][1], p1[1][1], p1[2][1]) < min(p2[0][1], p2[1][1], p2[2][1]) - 1e-9
        or max(p2[0][1], p2[1][1], p2[2][1]) < min(p1[0][1], p1[1][1], p1[2][1]) - 1e-9
    ):
        return 0.0

    # Ensure CCW winding for clipping
    s1 = (p1[1][0] - p1[0][0]) * (p1[2][1] - p1[0][1]) - (p1[1][1] - p1[0][1]) * (p1[2][0] - p1[0][0])
    s2 = (p2[1][0] - p2[0][0]) * (p2[2][1] - p2[0][1]) - (p2[1][1] - p2[0][1]) * (p2[2][0] - p2[0][0])
    area1 = 0.5 * abs(s1)
    area2 = 0.5 * abs(s2)
    min_area = min(area1, area2)
    if min_area < 1e-10:
        return 0.0
    if s1 < 0.0:
        p1 = [p1[0], p1[2], p1[1]]
    if s2 < 0.0:
        p2 = [p2[0], p2[2], p2[1]]

    clipped = _clip_poly_2d(p1, p2)
    if len(clipped) < 3:
        return 0.0
    return _poly_area_2d(clipped) / min_area


def _run_fast_zfighting_check(obs, verts, tris, tri_meta, obj_aabb, obj_proto_key, eps=0.0010, *, profile=None, island_closed=None):
    """Fast prototype-deduplicated intra-mesh + AABB-filtered inter-mesh curved/planar Z-fighting check.

    Detects BOTH concentric cylindrical overlap (e.g. HVAC fan shroud/motor sawtooth z-fighting)
    AND planar coplanar overlap (e.g. forged wheel hub / stairwell fascia overlapping ceiling/floor slabs):
    - Centroid/plane distance `<= max(eps, 1.0 mm * sc)` (same-facing) or `<= 0.5 mm * sc` (opposite-facing coplanar)
    - v3.3: For large architectural panels (both tris `>= 0.01 m^2 * sc^2`, parallel within `4 deg`, 2D overlap
      area `>= 0.0025 m^2 * sc^2`), catches same-facing coplanar overlaps up to `2.5 mm * sc` (like stairwell
      fascia overlapping slab rims) while preserving `1.5–2.0 mm` small-part mechanical clearances & reveals!
    - 2D projected triangle footprints overlap by `>= 10%`
    Cleanly exempts flush anti-parallel mating between distinct closed islands inside a `"hybrid"` assembly
    object (`vf_assembly_mode="hybrid"` / `roblox-ugc` Handle) while keeping same-facing & same-island
    Z-fighting 100% strict!
    """
    sc = (
        float(vf_integrity.get_scene_scale_factor())
        if hasattr(vf_integrity, "get_scene_scale_factor")
        else 1.0
    )
    sc = max(1e-4, sc)
    zf_eps = max(float(eps), 0.0010 * sc)
    arch_panel_eps = max(zf_eps, 0.0025 * sc)
    anti_eps = 0.0005 * sc
    large_tri_area = 0.01 * sc * sc
    large_ov_area = 0.0025 * sc * sc
    large_edge_sq = (0.50 * sc) ** 2
    cos_8deg = math.cos(math.radians(8.0))
    cos_4deg = math.cos(math.radians(4.0))
    n_obs = len(obs)
    obj_is_hybrid = [
        (
            vf_integrity.resolve_assembly_mode(o, profile=profile) == "hybrid"
            if hasattr(vf_integrity, "resolve_assembly_mode")
            else (
                str(o.get("vf_assembly_mode") or "").strip().lower() == "hybrid"
                or bool(o.get("vf_ugc_type"))
                or str(o.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
                or str(profile or "").strip().lower() == "roblox-ugc"
            )
        )
        for o in obs
    ]
    isl_closed_map = island_closed or {}

    # Group global triangle indices per object
    obj_tri_indices = [[] for _ in range(n_obs)]
    for ti, (oi, _, _) in enumerate(tri_meta):
        obj_tri_indices[oi].append(ti)

    # Identify unique prototypes for intra-mesh dedup
    seen_proto = set()
    dup_proto_obj = [False] * n_obs
    for oi, pkey in enumerate(obj_proto_key):
        if pkey is not None:
            if pkey in seen_proto:
                dup_proto_obj[oi] = True
            else:
                seen_proto.add(pkey)

    # Find AABB-overlapping object pairs (padded by arch_panel_eps for large coplanar arch panels)
    overlap_pairs = []
    has_neighbor = [False] * n_obs
    for i in range(n_obs):
        if not obj_tri_indices[i]:
            continue
        lo_i, hi_i = obj_aabb[i]
        for j in range(i + 1, n_obs):
            if not obj_tri_indices[j]:
                continue
            if _is_mutually_exclusive_modular_pair(obs[i], obs[j]):
                continue
            lo_j, hi_j = obj_aabb[j]
            if (
                lo_i.x - arch_panel_eps <= hi_j.x and hi_i.x + arch_panel_eps >= lo_j.x
                and lo_i.y - arch_panel_eps <= hi_j.y and hi_i.y + arch_panel_eps >= lo_j.y
                and lo_i.z - arch_panel_eps <= hi_j.z and hi_i.z + arch_panel_eps >= lo_j.z
            ):
                overlap_pairs.append((i, j))
                has_neighbor[i] = True
                has_neighbor[j] = True

    # Build per-object BVH lazily (only for objects that need intra-mesh or inter-mesh checks)
    obj_bvh_cache = {}

    def _get_obj_bvh(oi):
        hit = obj_bvh_cache.get(oi)
        if hit is not None:
            return hit
        gtis = obj_tri_indices[oi]
        if not gtis:
            obj_bvh_cache[oi] = (None, gtis)
            return None, gtis
        local_tris = [tris[ti] for ti in gtis]
        bvh_o = BVHTree.FromPolygons(verts, local_tris, epsilon=0.0)
        obj_bvh_cache[oi] = (bvh_o, gtis)
        return bvh_o, gtis

    zf_pairs = set()
    contact_pairs = set()

    def _test_pair(ti, tj):
        if ti == tj:
            return
        t1 = tris[ti]
        t2 = tris[tj]
        # Skip triangles sharing any vertex
        if (
            t1[0] == t2[0] or t1[0] == t2[1] or t1[0] == t2[2]
            or t1[1] == t2[0] or t1[1] == t2[1] or t1[1] == t2[2]
            or t1[2] == t2[0] or t1[2] == t2[1] or t1[2] == t2[2]
        ):
            return
        n1 = tri_meta[ti][2]
        n2 = tri_meta[tj][2]
        d = n1.dot(n2)
        if abs(d) < cos_8deg:
            return
        a1, b1, c1 = verts[t1[0]], verts[t1[1]], verts[t1[2]]
        a2, b2, c2 = verts[t2[0]], verts[t2[1]], verts[t2[2]]
        area1 = 0.5 * (b1 - a1).cross(c1 - a1).length
        area2 = 0.5 * (b2 - a2).cross(c2 - a2).length
        is_large_same = (d >= cos_4deg and area1 >= large_tri_area and area2 >= large_tri_area)
        eff_eps = arch_panel_eps if is_large_same else zf_eps
        cen1 = (a1 + b1 + c1) / 3.0
        cen2 = (a2 + b2 + c2) / 3.0
        pd1 = abs((cen1 - a2).dot(n2))
        if pd1 > eff_eps:
            return
        pd2 = abs((cen2 - a1).dot(n1))
        if pd2 > eff_eps:
            return
        ov_ratio = _tri_2d_overlap_ratio(a1, b1, c1, n1, a2, b2, c2)
        if ov_ratio < 0.10:
            return
        if is_large_same and max(pd1, pd2) > zf_eps:
            # For >1mm..<=2.5mm arch panel overlap, require meaningful 2D overlap area
            if ov_ratio * min(area1, area2) < large_ov_area:
                return

        pair = (ti, tj) if ti < tj else (tj, ti)
        oi, oj = tri_meta[ti][0], tri_meta[tj][0]
        if d > 0.0:
            # Parallel same-facing overlapping faces -> ALWAYS z-fighting!
            zf_pairs.add(pair)
        else:
            # Anti-parallel opposite-facing faces: ignore legitimate >= 0.5 mm thin solid sheets (back-to-back outer skins)
            s_off = (cen2 - cen1).dot(n1)
            if s_off < -anti_eps:
                return
            if _is_flush_floor_rest_contact(obs, oi, n1, oj, n2):
                return
            gid_i, gid_j = tri_meta[ti][1], tri_meta[tj][1]
            if oi == oj and gid_i == gid_j and abs(s_off) <= anti_eps:
                # Zero-thickness doubled/collapsed sheet inside the SAME connected island
                zf_pairs.add(pair)
            elif abs(s_off) <= anti_eps:
                # Distinct closed watertight islands meeting flush back-to-back inside a hybrid assembly object
                # (e.g. seated UGC sub-parts) -> exempt from spurious hidden-face warnings, matching modular parity!
                if (
                    oi == oj
                    and gid_i != gid_j
                    and obj_is_hybrid[oi]
                    and float(d) <= -0.985
                    and isl_closed_map.get(gid_i, True)
                    and isl_closed_map.get(gid_j, True)
                ):
                    return
                contact_pairs.add(pair)

    # Phase A: Intra-mesh Z-fighting (prototype-deduplicated!)
    for oi in range(n_obs):
        if dup_proto_obj[oi]:
            continue
        gtis = obj_tri_indices[oi]
        if len(gtis) < 2:
            continue
        bvh_o, _ = _get_obj_bvh(oi)
        if bvh_o is None:
            continue
        # Cap probes per single mega-mesh at 45,000 evenly-strided tris to guarantee < 10s on 1.2M-tri scenes
        step = max(1, len(gtis) // 45000)
        for loc_i in range(0, len(gtis), step):
            ti = gtis[loc_i]
            n1 = tri_meta[ti][2]
            if n1.length < 0.5:
                continue
            a1, b1, c1 = verts[tris[ti][0]], verts[tris[ti][1]], verts[tris[ti][2]]
            is_large_t = (0.5 * (b1 - a1).cross(c1 - a1).length) >= large_tri_area
            probe_eps = arch_panel_eps if is_large_t else zf_eps
            cen = (a1 + b1 + c1) / 3.0
            hits = bvh_o.find_nearest_range(cen, probe_eps)
            for _, _, loc_j, _ in hits:
                if loc_j is None or loc_j == loc_i:
                    continue
                _test_pair(ti, gtis[loc_j])
            # For large architectural triangles (> 0.50m edge), also probe mid-lerp & edge midpoints
            if (b1 - a1).length_squared > large_edge_sq or (c1 - a1).length_squared > large_edge_sq:
                for p_sub in (
                    cen.lerp(a1, 0.55), cen.lerp(b1, 0.55), cen.lerp(c1, 0.55),
                    (a1 + b1) * 0.5, (b1 + c1) * 0.5, (c1 + a1) * 0.5,
                ):
                    for _, _, loc_j, _ in bvh_o.find_nearest_range(p_sub, probe_eps):
                        if loc_j is None or loc_j == loc_i:
                            continue
                        _test_pair(ti, gtis[loc_j])

    # Phase B: Inter-mesh Z-fighting (strictly on AABB-overlapping object pairs & intersection-box triangles!)
    for oi, oj in overlap_pairs:
        lo_i, hi_i = obj_aabb[oi]
        lo_j, hi_j = obj_aabb[oj]
        ov_lo_x = max(lo_i.x, lo_j.x) - arch_panel_eps
        ov_hi_x = min(hi_i.x, hi_j.x) + arch_panel_eps
        ov_lo_y = max(lo_i.y, lo_j.y) - arch_panel_eps
        ov_hi_y = min(hi_i.y, hi_j.y) + arch_panel_eps
        ov_lo_z = max(lo_i.z, lo_j.z) - arch_panel_eps
        ov_hi_z = min(hi_i.z, hi_j.z) + arch_panel_eps

        # Iterate triangles of the smaller mesh inside the overlap box, query BVH of the larger mesh
        if len(obj_tri_indices[oi]) <= len(obj_tri_indices[oj]):
            src_o, dst_o = oi, oj
        else:
            src_o, dst_o = oj, oi
        bvh_dst, dst_gtis = _get_obj_bvh(dst_o)
        if bvh_dst is None:
            continue
        src_gtis = obj_tri_indices[src_o]
        step_b = max(1, len(src_gtis) // 30000)
        do_sub = len(src_gtis) <= 15000
        for s_idx in range(0, len(src_gtis), step_b):
            ti = src_gtis[s_idx]
            n1 = tri_meta[ti][2]
            if n1.length < 0.5:
                continue
            t = tris[ti]
            a1, b1, c1 = verts[t[0]], verts[t[1]], verts[t[2]]
            if (
                max(a1.x, b1.x, c1.x) < ov_lo_x or min(a1.x, b1.x, c1.x) > ov_hi_x
                or max(a1.y, b1.y, c1.y) < ov_lo_y or min(a1.y, b1.y, c1.y) > ov_hi_y
                or max(a1.z, b1.z, c1.z) < ov_lo_z or min(a1.z, b1.z, c1.z) > ov_hi_z
            ):
                continue
            is_large_t = (0.5 * (b1 - a1).cross(c1 - a1).length) >= large_tri_area
            probe_eps = arch_panel_eps if is_large_t else zf_eps
            cen = (a1 + b1 + c1) / 3.0
            for _, _, loc_j, _ in bvh_dst.find_nearest_range(cen, probe_eps):
                if loc_j is not None:
                    _test_pair(ti, dst_gtis[loc_j])
            if do_sub and ((b1 - a1).length_squared > large_edge_sq or (c1 - a1).length_squared > large_edge_sq):
                for p_sub in (
                    cen.lerp(a1, 0.55), cen.lerp(b1, 0.55), cen.lerp(c1, 0.55),
                    (a1 + b1) * 0.5, (b1 + c1) * 0.5, (c1 + a1) * 0.5,
                ):
                    for _, _, loc_j, _ in bvh_dst.find_nearest_range(p_sub, probe_eps):
                        if loc_j is not None:
                            _test_pair(ti, dst_gtis[loc_j])

    return zf_pairs, contact_pairs


def _uv_stats(ob, bm_local):
    me = ob.data
    if not me.uv_layers:
        return {"uv_maps": 0}
    uv = bm_local.loops.layers.uv.active
    zlay = bm_local.faces.layers.int.get("vf_zone_id")
    rlay = bm_local.faces.layers.int.get("vf_subpart_role")
    oob = total = zero = 0
    zero_zone_counts: Counter = Counter()
    zero_zone_sum = defaultdict(lambda: Vector((0.0, 0.0, 0.0)))
    zero_zone_n: Counter = Counter()
    n = 128
    # coarse raster: a cell is used when its centre lies in a face, overlapped when in 2+ faces.
    # Fixed-size arrays: memory does not grow with faces stacked on the same cells.
    owner = np.full((n, n), -1, dtype=np.int64)
    over = np.zeros((n, n), dtype=bool)
    step = max(1, len(bm_local.faces) // 30000)  # sample huge meshes
    for f in list(bm_local.faces)[::step]:
        pts = [l[uv].uv.copy() for l in f.loops]
        for p in pts:
            total += 1
            if p.x < -1e-4 or p.y < -1e-4 or p.x > 1.0001 or p.y > 1.0001:
                oob += 1
        a2 = sum(pts[i].x * pts[(i + 1) % len(pts)].y - pts[(i + 1) % len(pts)].x * pts[i].y
                 for i in range(len(pts)))
        if abs(a2) < 1e-12:
            zero += 1
            zid = int(f[zlay]) if zlay is not None else 0
            rcode = int(f[rlay]) if rlay is not None else 0
            zkey = (zid, rcode, int(f.material_index))
            zero_zone_counts[zkey] += 1
            zero_zone_sum[zkey] += f.calc_center_median()
            zero_zone_n[zkey] += 1
            continue
        xs, ys = [p.x for p in pts], [p.y for p in pts]
        x0, x1 = max(0, int(min(xs) * n)), min(n, int(max(xs) * n) + 1)
        y0, y1 = max(0, int(min(ys) * n)), min(n, int(max(ys) * n) + 1)
        if x0 >= x1 or y0 >= y1:
            continue
        cx, cy = np.meshgrid((np.arange(x0, x1) + .5) / n, (np.arange(y0, y1) + .5) / n, indexing="ij")
        inside = np.zeros(cx.shape, dtype=bool)
        for i in range(1, len(pts) - 1):   # fan triangles
            t = (pts[0], pts[i], pts[i + 1])
            d = [(t[(k + 1) % 3].x - t[k].x) * (cy - t[k].y) - (t[(k + 1) % 3].y - t[k].y) * (cx - t[k].x)
                 for k in range(3)]
            inside |= ((d[0] >= 0) & (d[1] >= 0) & (d[2] >= 0)) | ((d[0] <= 0) & (d[1] <= 0) & (d[2] <= 0))
        win, ov = owner[x0:x1, y0:y1], over[x0:x1, y0:y1]   # views
        ov |= inside & (win >= 0) & (win != f.index)
        win[inside & (win < 0)] = f.index
    used = int((owner >= 0).sum())
    overlap = int(over.sum())
    res = {"uv_maps": len(me.uv_layers), "uv_oob_pct": round(100 * oob / max(total, 1), 2),
           "uv_zero_area_faces": zero, "uv_overlap_pct": round(100 * overlap / max(used, 1), 2),
           "uv_coverage_pct": round(100 * used / n / n, 1)}
    if zero > 0:
        zmap = vf_integrity.parse_obj_zone_names(ob) if hasattr(vf_integrity, "parse_obj_zone_names") else {}
        z_rows = []
        for (zid, rcode, mat_i), cnt in zero_zone_counts.most_common(6):
            zname = (
                vf_integrity.resolve_zone_label(ob, zid, zmap, subpart_role_code=rcode, mat_index=mat_i)
                if hasattr(vf_integrity, "resolve_zone_label")
                else f"{ob.name}:untagged"
            )
            loc_c = zero_zone_sum[(zid, rcode, mat_i)] / max(1, zero_zone_n[(zid, rcode, mat_i)])
            z_rows.append({
                "zone": zname,
                "zone_id": zid,
                "faces": int(cnt),
                "loc_centroid": [float(loc_c.x), float(loc_c.y), float(loc_c.z)],
            })
        res["uv_zero_area_zones"] = z_rows
    return res


def _is_flush_floor_rest_contact(obs, oi, n_i, oj, n_j):
    """Allow exact 0.000 m flush anti-parallel mating contact between distinct watertight objects:
    1. Movable/instanced objects resting flush on floors/slabs/surfaces (`n=(0,0,-1)` vs `n2=(0,0,+1)`), OR
    2. Distinct watertight modular/detachable parts meeting flush at a shared `vf_continuous_seam_group` or
       mechanical/weapon/CAD mating interface (so each detachable part stays 100% closed & watertight without
       forcing recessed fake bulkheads or X-poked rail caps!).
    Still strictly flags intra-mesh (`oi == oj`) zero-thickness double sheets AND same-facing Z-fighting!
    """
    if oi == oj:
        return False
    # Normals must be strictly anti-parallel (pointing INTO each other at a flush mating plane)
    if float(n_i.dot(n_j)) > -0.985:
        return False
    oa, ob_ = obs[oi], obs[oj]
    # 1. Shared continuous seam group (e.g. UpperReceiver <-> Handguard, LowerReceiver <-> Handguard)
    ga = str(oa.get("vf_continuous_seam_group") or "").strip()
    gb = str(ob_.get("vf_continuous_seam_group") or "").strip()
    if ga and ga == gb:
        return True
    # 2. Distinct detachable / weapon / CAD assembly parts meeting flush back-to-back
    def _is_modular_assembly_part(o):
        role = str(o.get("role") or o.get("vf_role") or "").strip().lower()
        return (
            bool(o.get("vf_movable"))
            or bool(o.get("vf_detachable"))
            or bool(o.get("vf_monolithic_shell"))
            or bool(o.get("vf_quad_flow_required"))
            or role in ("weapon_core", "weapon_attachment")
            or o.get("vf_asset_set") is not None
        )
    if _is_modular_assembly_part(oa) and _is_modular_assembly_part(ob_):
        return True
    # 3. Classic horizontal floor-resting contact
    if abs(n_i.z) < 0.995 or abs(n_j.z) < 0.995:
        return False
    top_ob = oa if n_i.z < 0.0 else ob_
    bot_ob = ob_ if n_i.z < 0.0 else oa
    top_movable = bool(top_ob.get("vf_movable") or top_ob.get("vf_instanced") or top_ob.get("vf_door_leaf"))
    if not top_movable:
        return False
    bot_cls = str(bot_ob.get("vf_detail_class") or "").lower()
    bot_low = bot_ob.name.lower()
    return (
        bot_cls in ("arch_shell", "site_ground", "furniture", "hero_prop")
        or not bool(bot_ob.get("vf_movable"))
        or any(
            k in bot_low
            for k in (
                "floor", "slab", "ground", "sidewalk", "road", "apron", "interior",
                "shell", "deck", "patio", "plinth", "pedestal", "table", "counter",
                "bar", "shelf", "roof",
            )
        )
    )


def _print_sibling_table(rows):
    if not rows:
        print("[qa_check] Sibling class table: (0 mesh objects)", flush=True)
        return
    hdr = f"{'Object':34s} {'Tris':>7s} {'Isl':>4s} {'NM':>4s} {'Ngon':>5s} {'Segs':>5s} {'MinZ':>8s} {'NegV':>4s} {'0UV':>5s} {'MixG':>5s}"
    print("[qa_check] Sibling Class Parity Table:", flush=True)
    print(hdr, flush=True)
    print("-" * len(hdr), flush=True)
    for r in rows:
        print(
            f"{str(r['name'])[:34]:34s} {int(r['tris']):7d} {int(r['islands']):4d} {int(r['nm_edges']):4d} "
            f"{int(r['ngons']):5d} {int(r['max_ring_segs']):5d} {float(r['min_z']):8.4f} "
            f"{int(r['neg_vol_islands']):4d} {int(r['zero_uv_faces']):5d} {str(bool(r['mixed_glass'])):>5s}",
            flush=True,
        )


def _is_mutually_exclusive_modular_pair(oa, ob_) -> bool:
    """Return True when two objects are mutually exclusive modular alternates (at least one hidden
    for render via `hide_render`, and not both active hero parts), so `--include-hidden` audits
    every hidden alternate's own topology without false inter-slot collisions."""
    if not (oa.hide_render or ob_.hide_render):
        return False
    slot_a = str(oa.get("vf_modular_slot") or "").strip()
    slot_b = str(ob_.get("vf_modular_slot") or "").strip()
    if slot_a and slot_b:
        return not (slot_a == "hero" and slot_b == "hero")
    return bool(oa.hide_render and ob_.hide_render)


def _modular_alt_ignore_pairs(obs):
    ign = set()
    n = len(obs)
    for i in range(n):
        for j in range(i + 1, n):
            if _is_mutually_exclusive_modular_pair(obs[i], obs[j]):
                ign.add((obs[i].name, obs[j].name))
    return ign


def _pairwise_clip_ignore_pairs(obs):
    """Build exact exemption pairs for `audit_pairwise_inter_object_clipping` in `qa_check.run`:
    exempts `vf_nested_fit=True`, `vf_through_axle=True`, glass/neon/bulbs, intentional nested
    weapon barrel/BCG/hammer/mag/buffer pairs, and architectural wall-embedded opening casings,
    while keeping real structural collisions (Upper<->Lower, Adapter<->Receiver, Grip<->Lower,
    Handguard<->Lower, Controls<->Housing, prop/vehicle clipping) as HARD ERRORS!
    """
    _WALL_ROLES = {"wall_shell", "floor_slab", "ceiling_slab", "site_ground"}
    _EMBED_ARCH_ROLES = {
        "window_frame", "door_frame", "skylight", "wall_vent", "portal_frame",
        "plinth", "pilaster", "parapet_coping", "baseboard", "wainscot",
        "threshold", "rooftop_hvac",
    }

    def _is_always_nested(o) -> bool:
        sc_role = str(o.get("sc_role") or "").strip().lower()
        return (
            bool(o.get("vf_nested_fit"))
            or bool(o.get("vf_through_axle"))
            or bool(o.get("vf_is_bulb"))
            or sc_role in ("glass", "neon")
        )

    def _is_nested_weapon_pair(oa, ob_) -> bool:
        la, lb = oa.name.lower(), ob_.name.lower()
        for a, b in ((la, lb), (lb, la)):
            # Barrel nested inside receiver / handguard / muzzle device
            if "barrel" in a and any(k in b for k in ("receiver", "upper", "handguard", "muzzle", "flash", "suppressor")):
                return True
            # Internal BCG / Hammer nested inside receiver
            if any(k in a for k in ("_bcg", "bcg_", "boltcarrier", "bolt_carrier", "hammer", "internal_")) and any(
                k in b for k in ("receiver", "upper", "lower")
            ):
                return True
            # Magazine / Ammo nested inside magwell or magazine body
            if any(k in a for k in ("_mag", "mag_", "magazine", "ammo", "cartridge")) and any(
                k in b for k in ("lower", "receiver", "_mag", "mag_", "magazine")
            ):
                return True
            # Buffer tube telescoping inside stock / threaded into stock adapter
            if any(k in a for k in ("buffertube", "buffer_tube", "buffer")) and any(
                k in b for k in ("stock", "adapter", "buttpad")
            ):
                return True
        return False

    def _is_arch_embed_pair(oa, ob_) -> bool:
        ra = str(oa.get("vf_arch_role") or "").strip().lower()
        rb = str(ob_.get("vf_arch_role") or "").strip().lower()
        a_wall = ra in _WALL_ROLES or bool(oa.get("vf_is_wall_shell")) or vf_integrity._is_wall_shell_candidate(oa)
        b_wall = rb in _WALL_ROLES or bool(ob_.get("vf_is_wall_shell")) or vf_integrity._is_wall_shell_candidate(ob_)
        a_emb = (
            ra in _EMBED_ARCH_ROLES
            or bool(oa.get("vf_door_leaf"))
            or bool(oa.get("vf_door_frame"))
            or bool(oa.get("vf_window_role"))
            or bool(oa.get("vf_bay_door"))
        )
        b_emb = (
            rb in _EMBED_ARCH_ROLES
            or bool(ob_.get("vf_door_leaf"))
            or bool(ob_.get("vf_door_frame"))
            or bool(ob_.get("vf_window_role"))
            or bool(ob_.get("vf_bay_door"))
        )
        if (a_wall and b_emb) or (b_wall and a_emb):
            return True
        # Door hardware (hinges/handles/kickplates) seated cleanly on its parent door leaf / frame
        if bool(oa.get("vf_door_hardware")) and (
            bool(ob_.get("vf_door_leaf")) or bool(ob_.get("vf_door_frame"))
        ):
            return True
        if bool(ob_.get("vf_door_hardware")) and (
            bool(oa.get("vf_door_leaf")) or bool(oa.get("vf_door_frame"))
        ):
            return True
        return False

    ign = set()
    n = len(obs)
    for i in range(n):
        oa = obs[i]
        a_always = _is_always_nested(oa)
        slot_a = str(oa.get("vf_modular_slot") or "").strip()
        for j in range(i + 1, n):
            ob_ = obs[j]
            slot_b = str(ob_.get("vf_modular_slot") or "").strip()
            if (
                a_always
                or _is_always_nested(ob_)
                or _is_nested_weapon_pair(oa, ob_)
                or _is_arch_embed_pair(oa, ob_)
                or (
                    slot_a and slot_b
                    and (oa.hide_render or ob_.hide_render)
                    and not (slot_a == "hero" and slot_b == "hero")
                )
            ):
                ign.add((oa.name, ob_.name))
    return ign


def run(objects=None, profile="game", eps=0.001, tol=0.002, no_modifiers=False, max_tris=300000,
        uv=True, detail_tier="standard", detail_overrides=None, ugc_type=None, siblings=False,
        asset_kind=None, subcategory=None, include_hidden: bool = False, asset_dir=None, **_):
    bx.object_mode()
    sev = PROFILES[profile]
    def _qa_ignored(ob) -> bool:
        return bool(ob.get("vf_ignore_qa")) or bool(ob.get("vf_no_export"))

    _ignored_col_objs = set()
    for _col in bpy.data.collections:
        if bool(_col.get("vf_ignore_qa")) or bool(_col.get("vf_no_export")):
            _ignored_col_objs.update(_col.all_objects)

    if objects:
        obs = [o for o in bx.objects(objects) if o.type == "MESH" and not _qa_ignored(o) and o not in _ignored_col_objs]
    elif include_hidden:
        _excl_cols = set(_ignored_col_objs)
        for _col in bpy.data.collections:
            _cn = _col.name
            if (
                _cn in ("SC_Studio", "PreviewStudio", "QA_Studio")
                or _cn.endswith("_ref")
                or _cn.startswith("EXPORT_")
                or _cn.endswith(("_LOD1", "_LOD2", "_LOD3"))
            ):
                _excl_cols.update(_col.all_objects)
        obs = [
            o for o in bpy.context.scene.objects
            if o.type == "MESH"
            and o not in _excl_cols
            and not _qa_ignored(o)
            and not o.name.startswith("VF_")
            and not o.name.startswith("Ref_")
        ]
    else:
        obs = [o for o in bx.objects(objects) if o.type == "MESH" and not _qa_ignored(o) and o not in _ignored_col_objs]
    if not obs:
        raise ValueError("no mesh objects to check")
    has_visible_hero = any(not o.hide_render for o in obs)
    if isinstance(detail_overrides, str):
        detail_overrides = json.loads(detail_overrides) if detail_overrides.strip() else None
    errors, warnings, per = [], [], {}
    diagnostics: list[dict] = []
    _prev_diag_sink = (
        vf_integrity.begin_diagnostics_collection(diagnostics)
        if hasattr(vf_integrity, "begin_diagnostics_collection")
        else None
    )

    def flag(key, msg):
        s = sev.get(key)
        if s == "e":
            errors.append(msg)
        elif s == "w":
            warnings.append(msg)

    try:
        return _run_body(
            obs=obs, profile=profile, sev=sev, eps=eps, tol=tol, no_modifiers=no_modifiers,
            max_tris=max_tris, uv=uv, detail_tier=detail_tier, detail_overrides=detail_overrides,
            ugc_type=ugc_type, siblings=siblings, asset_kind=asset_kind, subcategory=subcategory,
            include_hidden=include_hidden, asset_dir=asset_dir, has_visible_hero=has_visible_hero,
            errors=errors, warnings=warnings, per=per, diagnostics=diagnostics, flag=flag,
        )
    finally:
        if hasattr(vf_integrity, "end_diagnostics_collection"):
            vf_integrity.end_diagnostics_collection(_prev_diag_sink)


def _run_body(
    *, obs, profile, sev, eps, tol, no_modifiers, max_tris, uv, detail_tier, detail_overrides,
    ugc_type, siblings, asset_kind, subcategory, include_hidden, asset_dir, has_visible_hero,
    errors, warnings, per, diagnostics, flag,
):
    # ---- gather world-space triangles of all objects --------------------------------
    verts, tris, tri_meta = [], [], []      # tri_meta: (obj_i, island_gid, normal)
    tri_zone_info = []                       # parallel (zone_id, subpart_role_code, mat_index) — O(1) int tuple per tri
    island_info = {}                         # gid -> dict(ob, verts, tris, bbox)
    mesh_topo_cache = {}                     # ob.data.as_pointer() -> mesh-local counts & uv stats
    obj_aabb = []                            # per-object world AABB (lo, hi)
    obj_proto_key = []                       # non-zero key when mesh+scale can skip duplicate intra-object BVH probes
    min_z = math.inf
    for oi, ob in enumerate(obs):
        gid_base = len(island_info)
        bm = _mesh_world(ob, not no_modifiers)
        m = {}
        isl = _islands(bm)
        n_isl = max(isl) + 1 if isl else 0
        base_v = len(verts)
        verts.extend(v.co.copy() for v in bm.verts)
        if bm.verts:
            xs = [v.co.x for v in bm.verts]
            ys = [v.co.y for v in bm.verts]
            zs = [v.co.z for v in bm.verts]
            if not (include_hidden and has_visible_hero and ob.hide_render):
                min_z = min(min_z, min(zs))
            obj_aabb.append((Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs)))))
        else:
            obj_aabb.append((Vector((0.0, 0.0, 0.0)), Vector((0.0, 0.0, 0.0))))

        m["verts"], m["faces"] = len(bm.verts), len(bm.faces)
        m["tris"] = sum(len(f.verts) - 2 for f in bm.faces)
        m["islands"] = n_isl

        me_ptr = ob.data.as_pointer() if ob.data is not None else 0
        is_unmod = bool(
            no_modifiers
            or not any(
                getattr(md, "show_viewport", True) and md.type not in _SHADING_ONLY_MOD_TYPES
                for md in ob.modifiers
            )
        )
        s = ob.scale
        obj_proto_key.append(
            (me_ptr, round(s.x, 4), round(s.y, 4), round(s.z, 4))
            if (is_unmod and me_ptr and s.x > 0 and s.y > 0 and s.z > 0)
            else None
        )
        cached = mesh_topo_cache.get(me_ptr) if (is_unmod and me_ptr) else None
        if cached is not None:
            m.update(cached)
        else:
            ecount = Counter(len(e.link_faces) for e in bm.edges)
            topo = {
                "ngons": sum(1 for f in bm.faces if len(f.verts) > 4),
                "boundary_edges": ecount.get(1, 0),
                "nonmanifold_edges": sum(c for k, c in ecount.items() if k > 2),
                "wire_edges": ecount.get(0, 0),
                "loose_verts": sum(1 for v in bm.verts if not v.link_edges),
                "degenerate_faces": sum(1 for f in bm.faces if f.calc_area() < 1e-10),
                "zero_length_edges": sum(1 for e in bm.edges if e.calc_length() < 1e-7),
            }
            directed = Counter((l.vert.index, l.link_loop_next.vert.index) for f in bm.faces for l in f.loops)
            topo["inconsistent_normals_edges"] = sum(1 for k, c in directed.items() if c > 1)
            kd = KDTree(len(bm.verts))
            for v in bm.verts:
                kd.insert(v.co, v.index)
            kd.balance()
            topo["duplicate_verts"] = sum(1 for v in bm.verts
                                          if len(kd.find_range(v.co, 1e-5)) > 1) // 2
            m.update(topo)

        # per-island volume sign + bbox (closed islands only for inversion test)
        vol, closed = defaultdict(float), defaultdict(lambda: True)
        for e in bm.edges:
            if len(e.link_faces) != 2:
                closed[isl[e.verts[0].index]] = False
        bm_t = bm.copy()
        bmesh.ops.triangulate(bm_t, faces=bm_t.faces[:])
        bm_t.verts.ensure_lookup_table()
        zlay_t = bm_t.faces.layers.int.get("vf_zone_id")
        rlay_t = bm_t.faces.layers.int.get("vf_subpart_role")
        # signed volume about a point of the island itself: about the world origin, float32
        # cancellation turns small parts far from it (3 mm parts 2 m out) "inside out"
        ref = {}
        for v in bm.verts:
            ref.setdefault(isl[v.index], v.co.copy())
        for f in bm_t.faces:
            g = isl[f.verts[0].index]
            o = ref[g]
            a, b, c = (v.co - o for v in f.verts)
            vol[g] += a.dot(b.cross(c)) / 6.0
            tris.append(tuple(base_v + v.index for v in f.verts))
            tri_meta.append((oi, gid_base + g, f.normal.copy()))
            tri_zone_info.append((
                int(f[zlay_t]) if zlay_t is not None else 0,
                int(f[rlay_t]) if rlay_t is not None else 0,
                int(f.material_index),
            ))
        bm_t.free()
        m["inside_out_islands"] = sum(1 for g in range(n_isl) if closed[g] and vol[g] < -1e-9)
        if cached is None and me_ptr:
            mesh_topo_cache[me_ptr] = {
                k: m[k] for k in (
                    "ngons", "boundary_edges", "nonmanifold_edges", "wire_edges",
                    "loose_verts", "degenerate_faces", "zero_length_edges",
                    "inconsistent_normals_edges", "duplicate_verts", "inside_out_islands",
                )
            }
        groups = defaultdict(list)
        for i, g in enumerate(isl):
            groups[g].append(i)
        for g, idx in groups.items():
            pts = [bm.verts[i].co for i in idx]
            lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
            hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
            island_info[gid_base + g] = {"ob": ob.name, "verts": [base_v + i for i in idx],
                                         "center": (lo + hi) / 2, "size": (hi - lo).length,
                                         "min_z": lo.z, "closed": closed[g], "tris": []}
        gid_base += n_isl
        # transforms
        s = ob.scale
        m["scale"] = bx.r(tuple(s), 3)
        if any(abs(x - 1) > 1e-4 for x in s):
            flag("sc", f"{ob.name}: unapplied scale {m['scale']}")
        if s.x * s.y * s.z < 0:
            errors.append(f"{ob.name}: negative scale (flips normals on export)")
        # materials
        m["materials"] = len(ob.material_slots)
        for is_err, msg in _material_issues(ob):
            if is_err:
                flag("mt", msg)
            else:
                warnings.append(msg)
        # weights
        arm_mod = next((md for md in ob.modifiers if md.type == "ARMATURE" and md.object), None)
        if arm_mod and ob.vertex_groups:
            deform = {b.name for b in arm_mod.object.data.bones if b.use_deform}
            gidx = {g.index for g in ob.vertex_groups if g.name in deform}
            unweighted = over4 = 0
            for v in ob.data.vertices:
                ws = [g for g in v.groups if g.group in gidx and g.weight > 1e-4]
                unweighted += not ws
                over4 += len(ws) > 4
            m["unweighted_verts"], m["verts_over_4_influences"] = unweighted, over4
            if unweighted:
                flag("wt", f"{ob.name}: {unweighted} verts with no deform weights")
            if over4:
                flag("wt", f"{ob.name}: {over4} verts with >4 bone influences")
        # uv
        if uv:
            uv_cached = mesh_topo_cache.get((me_ptr, "uv")) if me_ptr else None
            if uv_cached is not None:
                m.update(uv_cached)
            else:
                bm_l = bmesh.new()
                bm_l.from_mesh(ob.data)
                uv_stats = _uv_stats(ob, bm_l)
                bm_l.free()
                m.update(uv_stats)
                if me_ptr:
                    mesh_topo_cache[(me_ptr, "uv")] = uv_stats
            if m["uv_maps"] == 0:
                flag("uv", f"{ob.name}: no UV map")
            else:
                if m["uv_zero_area_faces"]:
                    raw_z_rows = m.get("uv_zero_area_zones") or []
                    z_rows = []
                    mw_ob = ob.matrix_world
                    for zr in raw_z_rows:
                        loc_c = zr.get("loc_centroid")
                        if loc_c is not None:
                            w_c = mw_ob @ Vector(loc_c)
                            cen_mm = (
                                vf_integrity.world_pt_to_mm(w_c)
                                if hasattr(vf_integrity, "world_pt_to_mm")
                                else [round(w_c.x * 1000.0, 2), round(w_c.y * 1000.0, 2), round(w_c.z * 1000.0, 2)]
                            )
                        else:
                            cen_mm = zr.get("centroid_mm")
                        z_rows.append({
                            "zone": zr["zone"],
                            "zone_id": zr["zone_id"],
                            "faces": zr["faces"],
                            "centroid_mm": cen_mm,
                        })
                    if z_rows:
                        m["uv_zero_area_zones"] = z_rows
                    z_sfx = ""
                    if z_rows:
                        top_z = z_rows[0]
                        z_sfx = (
                            vf_integrity.format_zone_tag(top_z["zone"], top_z.get("centroid_mm"))
                            if hasattr(vf_integrity, "format_zone_tag")
                            else f" [zone={top_z['zone']}]"
                        )
                        if hasattr(vf_integrity, "emit_diagnostic"):
                            for zr in z_rows:
                                vf_integrity.emit_diagnostic(
                                    audit="uv-zero-area",
                                    severity="error" if sev.get("uv") == "e" else "warning",
                                    obj_name=ob.name,
                                    zone=zr["zone"],
                                    zone_ids=[zr["zone_id"]] if zr.get("zone_id", 0) > 0 else [],
                                    count=zr["faces"],
                                    centroid_mm=zr.get("centroid_mm"),
                                    detail=f"{zr['faces']} zero-area UV face(s)",
                                )
                    flag("uv", f"{ob.name}: {m['uv_zero_area_faces']} zero-area UV faces" + z_sfx)
                if m["uv_oob_pct"] > 0 and profile in ("roblox", "roblox-ugc"):
                    flag("uv", f"{ob.name}: {m['uv_oob_pct']}% UVs outside 0-1")
                if m["uv_overlap_pct"] > 5:
                    warnings.append(f"{ob.name}: ~{m['uv_overlap_pct']}% UV overlap "
                                    "(ok only if mirrored/stacked on purpose; bakes break)")
        bm.free()
        # flags
        if m["inside_out_islands"]:
            flag("inv", f"{ob.name}: {m['inside_out_islands']} closed parts with normals pointing inward")
        if m["inconsistent_normals_edges"]:
            flag("inc", f"{ob.name}: {m['inconsistent_normals_edges']} edges with inconsistent face winding")
        if m["nonmanifold_edges"] or m["wire_edges"]:
            flag("nm", f"{ob.name}: non-manifold edges={m['nonmanifold_edges']} wire={m['wire_edges']}")
        if m["boundary_edges"]:
            flag("bd", f"{ob.name}: {m['boundary_edges']} open boundary edges (not watertight)")
        if m["degenerate_faces"] or m["zero_length_edges"]:
            flag("dg", f"{ob.name}: degenerate faces={m['degenerate_faces']} zero-len edges={m['zero_length_edges']}")
        if m["duplicate_verts"] or m["loose_verts"]:
            flag("dup", f"{ob.name}: duplicate verts={m['duplicate_verts']} loose verts={m['loose_verts']}")
        if m["ngons"]:
            flag("ng", f"{ob.name}: {m['ngons']} n-gons")
        lim = TRI_LIMIT.get(profile)
        if lim and m["tris"] > lim:
            errors.append(
                f"{ob.name}: {m['tris']} tris > {profile} limit {lim} "
                "(split joined repeated/separable objects—e.g. 2+ stools or chairs—into separate linked instances or sub-parts before reducing detail)"
            )
        per[ob.name] = m

    # ---- detail consistency & dynamic budget-density vs reference audits ----
    eff_budget_cap = TRI_LIMIT.get(profile) or (int(max_tris) if max_tris and int(max_tris) > 0 else None)
    det_res = vf_integrity.audit_detail_consistency(
        obs,
        detail_tier=detail_tier,
        detail_overrides=detail_overrides,
        max_tris=eff_budget_cap,
        profile=profile,
        asset_dir=asset_dir,
    )
    resolved_tier = str(det_res.get("tier") or detail_tier or "standard")
    for ob_name, d_metrics in (det_res.get("objects") or {}).items():
        if ob_name in per:
            for k in ("detail_class", "area_m2", "tris_per_m2", "rho_norm", "r_razor", "n_eff", "max_ring_segs", "f_ortho_obb", "intra_mesh_spread"):
                if k in d_metrics:
                    per[ob_name][k] = d_metrics[k]
    for msg in det_res.get("errors") or []:
        flag("det", f"detail-consistency: {msg}")
    for msg in det_res.get("warnings") or []:
        warnings.append(f"detail-consistency: {msg}")

    budget_density_res = vf_integrity.audit_budget_density_vs_reference(
        obs,
        detail_result=det_res,
        max_tris=eff_budget_cap,
        profile=profile,
        asset_dir=asset_dir,
    )
    for msg in budget_density_res.get("errors") or []:
        flag("det", f"budget-density-audit: {msg}")
    for msg in budget_density_res.get("warnings") or []:
        warnings.append(f"budget-density-audit: {msg}")

    door_viols = vf_integrity.audit_door_openings(obs)
    for msg in door_viols:
        flag("arch", f"door-audit: {msg}")

    window_viols = vf_integrity.audit_window_openings(obs)
    for msg in window_viols:
        flag("arch", f"window-audit: {msg}")

    frame_viols = vf_integrity.audit_frame_integrity(obs)
    for msg in frame_viols:
        flag("arch", f"frame-audit: {msg}")

    is_explicit_non_building = (
        str(asset_kind or "").strip().lower() in ("weapon", "ugc", "vehicle", "organic", "prop", "retexture", "cad")
        or str(profile or "").strip().lower() == "roblox-ugc"
        or any(bool(o.get("vf_ugc_type")) for o in obs)
    )
    is_building_scene = (not is_explicit_non_building) and (
        str(asset_kind or "").strip().lower() in ("building", "arch", "architecture", "environment")
        or any(
            str(o.get("vf_arch_role") or "").strip().lower() in (
                "wall_shell", "plinth", "parapet_coping", "parapet_step", "floor_slab", "ceiling_slab",
            )
            or str(o.get("vf_detail_class") or "").strip().lower() == "arch_shell"
            or bool(o.get("vf_door_frame"))
            or bool(o.get("vf_window_role"))
            or bool(o.get("vf_bay_door"))
            for o in obs
        )
    )
    if is_building_scene:
        tier1_arch_obs = [
            o for o in obs
            if vf_integrity._is_tier1_hard_monolithic_object(o)[0]
            or str(o.get("vf_detail_class") or "").strip().lower() == "arch_shell"
            or bool(o.get("vf_quad_flow_required"))
        ]
        tier1_arch_set = set(tier1_arch_obs)
        interior_prop_obs = [o for o in obs if o not in tier1_arch_set]
    else:
        tier1_arch_obs = obs
        interior_prop_obs = []

    weld_viols = vf_integrity.audit_monolithic_welding(obs)
    for msg in weld_viols:
        flag("arch", f"monolithic-weld-audit: {msg}")

    intra_clip_viols = vf_integrity.audit_intra_mesh_clipping(
        obs, profile=profile, is_building_scene=is_building_scene
    )
    for msg in intra_clip_viols:
        flag("arch", f"intra-mesh-clipping-audit: {msg}")
    if hasattr(vf_integrity, "audit_assembly_mode_conflicts"):
        for msg in vf_integrity.audit_assembly_mode_conflicts(obs, profile=profile):
            warnings.append(f"assembly-mode-audit: {msg}")

    elongated_viols = vf_integrity.audit_elongated_wrapped_faces(tier1_arch_obs)
    for msg in elongated_viols:
        flag("arch", f"elongated-face-audit: {msg}")
    if interior_prop_obs:
        for msg in vf_integrity.audit_elongated_wrapped_faces(interior_prop_obs):
            warnings.append(f"elongated-face-audit (interior prop): {msg}")

    starburst_viols = vf_integrity.audit_flat_starburst_fans(tier1_arch_obs)
    for msg in starburst_viols:
        flag("arch", f"starburst-fan-audit: {msg}")
    if interior_prop_obs:
        for msg in vf_integrity.audit_flat_starburst_fans(interior_prop_obs):
            warnings.append(f"starburst-fan-audit (interior prop): {msg}")

    shell_rim_viols = vf_integrity.audit_shell_rim_alignment_and_solidify(obs)
    for msg in shell_rim_viols:
        flag("arch", f"shell-rim-alignment-audit: {msg}")

    cyl_twist_viols = vf_integrity.audit_cylinder_twist_and_circularity(tier1_arch_obs)
    for msg in cyl_twist_viols:
        flag("arch", f"cylinder-twist-audit: {msg}")
    if interior_prop_obs:
        for msg in vf_integrity.audit_cylinder_twist_and_circularity(interior_prop_obs):
            warnings.append(f"cylinder-twist-audit (interior prop): {msg}")

    mod_ignore = _modular_alt_ignore_pairs(obs) if include_hidden else None
    seam_gap_viols = vf_integrity.audit_assembly_seam_gaps(obs, ignore_pairs=mod_ignore)
    for msg in seam_gap_viols:
        flag("arch", f"seam-gap-audit: {msg}")

    mating_cont_viols = vf_integrity.audit_mating_profile_continuity(obs)
    for msg in mating_cont_viols:
        flag("arch", f"mating-profile-continuity: {msg}")

    leak_obs = [o for o in obs if not o.hide_render] if (include_hidden and has_visible_hero) else obs
    light_leak_viols = vf_integrity.audit_through_seam_light_leaks(leak_obs)
    for msg in light_leak_viols:
        flag("arch", f"seam-light-leak-audit: {msg}")

    datum_planarity_viols = vf_integrity.audit_datum_planarity_and_coplanar_seams(tier1_arch_obs)
    for msg in datum_planarity_viols:
        flag("arch", f"datum-planarity-audit: {msg}")
    if interior_prop_obs:
        for msg in vf_integrity.audit_datum_planarity_and_coplanar_seams(interior_prop_obs):
            warnings.append(f"datum-planarity-audit (interior prop): {msg}")

    trim_viols = vf_integrity.audit_trim_and_opening_clearances(obs)
    for msg in trim_viols:
        flag("arch", f"trim-clearance-audit: {msg}")

    lamp_viols = vf_integrity.audit_pipe_and_lamp_joints(obs)
    for msg in lamp_viols:
        flag("arch", f"lamp-joint-audit: {msg}")

    arch_wall_obs = [
        o for o in obs
        if vf_integrity._is_wall_shell_candidate(o)
        or str(o.get("vf_arch_role") or "").strip().lower() in (
            "wall_shell", "plinth", "pilaster", "parapet_coping", "parapet_step",
        )
        or any(k in o.name.lower() for k in ("glaz", "curtain", "storefront", "interior", "floor_slab", "ceiling_slab", "plinth", "pilaster", "parapet", "coping"))
    ]
    wall_viols = vf_integrity.audit_wall_continuity(arch_wall_obs, all_objs=obs) if (arch_wall_obs or obs) else []
    for msg in wall_viols:
        flag("arch", f"wall-continuity: {msg}")

    site_ground_viols = vf_integrity.audit_site_ground_continuity(obs, wall_objs=arch_wall_obs)
    for msg in site_ground_viols:
        flag("arch", f"site-ground-audit: {msg}")

    cad_crease_viols = vf_integrity.audit_cad_sharp_creases(obs)
    for msg in cad_crease_viols:
        flag("arch", f"cad-sharp-crease: {msg}")

    shader_map_viols = vf_integrity.audit_shader_mappings(obs)
    for msg in shader_map_viols:
        flag("arch", f"shader-mapping-audit: {msg}")

    win_obs_viols = vf_integrity.audit_interior_window_obstructions(obs)
    for msg in win_obs_viols:
        flag("arch", f"window-obstruction-audit: {msg}")

    prop_qual_res = vf_integrity.audit_prop_and_texture_quality(obs)
    prop_craft_viols = list(prop_qual_res.get("errors") or [])
    for msg in prop_craft_viols:
        flag("arch", f"prop-craft-audit: {msg}")
    for msg in prop_qual_res.get("warnings") or []:
        warnings.append(f"prop-craft-audit: {msg}")

    island_norm_uv_viols = vf_integrity.audit_per_island_normals_and_uvs(obs)
    for msg in island_norm_uv_viols:
        flag("arch", f"island-normal-uv-audit: {msg}")

    topo_hygiene_res = vf_integrity.audit_mesh_topology_hygiene(tier1_arch_obs)
    topo_hygiene_viols = list(topo_hygiene_res.get("errors") or [])
    for msg in topo_hygiene_viols:
        flag("arch", f"topology-hygiene-audit: {msg}")
    for msg in topo_hygiene_res.get("warnings") or []:
        warnings.append(f"topology-hygiene-audit: {msg}")
    if interior_prop_obs:
        topo_prop_res = vf_integrity.audit_mesh_topology_hygiene(interior_prop_obs)
        for msg in (topo_prop_res.get("errors") or []) + (topo_prop_res.get("warnings") or []):
            warnings.append(f"topology-hygiene-audit (interior prop): {msg}")

    redundant_loop_res = vf_integrity.audit_redundant_coplanar_loops(tier1_arch_obs)
    redundant_loop_viols = list(redundant_loop_res.get("errors") or [])
    for msg in redundant_loop_viols:
        flag("arch", f"redundant-loop-audit: {msg}")
    for msg in redundant_loop_res.get("warnings") or []:
        warnings.append(f"redundant-loop-audit: {msg}")
    if interior_prop_obs:
        rl_prop_res = vf_integrity.audit_redundant_coplanar_loops(interior_prop_obs)
        for msg in (rl_prop_res.get("errors") or []) + (rl_prop_res.get("warnings") or []):
            warnings.append(f"redundant-loop-audit (interior prop): {msg}")

    corner_fillet_viols = vf_integrity.audit_corner_fillet_consistency(tier1_arch_obs)
    for msg in corner_fillet_viols:
        flag("arch", f"corner-fillet-audit: {msg}")
    if interior_prop_obs:
        for msg in vf_integrity.audit_corner_fillet_consistency(interior_prop_obs):
            warnings.append(f"corner-fillet-audit (interior prop): {msg}")

    boss_overhang_viols = vf_integrity.audit_boss_host_containment(tier1_arch_obs)
    if interior_prop_obs:
        boss_overhang_viols = list(boss_overhang_viols) + list(
            vf_integrity.audit_boss_host_containment(interior_prop_obs)
        )
    for msg in boss_overhang_viols:
        flag("arch", f"boss-overhang-audit: {msg}")

    furniture_joint_viols = vf_integrity.audit_furniture_joint_overhangs(obs)
    for msg in furniture_joint_viols:
        flag("arch", f"furniture-joint-audit: {msg}")

    floor_ring_seam_viols = vf_integrity.audit_concentric_floor_ring_seams(obs)
    for msg in floor_ring_seam_viols:
        flag("arch", f"floor-ring-seam-audit: {msg}")

    beam_term_viols = vf_integrity.audit_floating_beam_ends(obs)
    for msg in beam_term_viols:
        flag("arch", f"beam-termination-audit: {msg}")

    balustrade_joint_viols = vf_integrity.audit_balustrade_continuity_and_duplicate_posts(obs)
    for msg in balustrade_joint_viols:
        flag("arch", f"balustrade-joint-audit: {msg}")

    plaque_sill_viols = vf_integrity.audit_cantilevered_plaques_and_sill_gaps(obs)
    for msg in plaque_sill_viols:
        flag("arch", f"plaque-and-sill-audit: {msg}")

    micro_prop_viols = vf_integrity.audit_micro_prop_realism(obs)
    for msg in micro_prop_viols:
        flag("arch", f"micro-prop-craft-audit: {msg}")

    shading_hygiene_viols = vf_integrity.audit_shading_modifier_hygiene(
        obs, require_modifiers=(str(resolved_tier).lower() != "off")
    )
    for msg in shading_hygiene_viols:
        flag("arch", f"shading-modifier-hygiene-audit: {msg}")

    coplanar_hole_viols = vf_integrity.audit_coplanar_zfighting_and_holes(obs)
    for msg in coplanar_hole_viols:
        flag("arch", f"coplanar-zfighting-and-hole-audit: {msg}")

    trim_align_viols = vf_integrity.audit_arch_trim_alignment(obs)
    for msg in trim_align_viols:
        flag("arch", f"arch-trim-alignment-audit: {msg}")

    first_try_craft_viols = vf_integrity.audit_first_try_craft_realism(
        obs, detail_tier=resolved_tier, asset_kind=asset_kind, asset_dir=asset_dir
    )
    for msg in first_try_craft_viols:
        flag("arch", f"first-try-craft-realism-audit: {msg}")

    control_clip_viols = vf_integrity.audit_control_housing_clipping_and_stray_islands(tier1_arch_obs)
    for msg in control_clip_viols:
        flag("arch", f"control-clipping-audit: {msg}")

    weapon_rig_viols = vf_integrity.audit_weapon_riggable_control_separation(
        obs, asset_kind=asset_kind, subcategory=subcategory
    )
    for msg in weapon_rig_viols:
        flag("arch", f"weapon-rig-separation-audit: {msg}")

    weapon_craft_res = vf_integrity.audit_weapon_craft_detail(
        obs, asset_kind=asset_kind, subcategory=subcategory, detail_tier=resolved_tier
    )
    weapon_craft_viols = list(weapon_craft_res.get("errors") or [])
    for msg in weapon_craft_viols:
        flag("arch", f"weapon-craft-detail-audit: {msg}")
    for msg in weapon_craft_res.get("warnings") or []:
        warnings.append(f"weapon-craft-detail-audit: {msg}")

    arch_voxel_viols = vf_integrity.audit_arch_anti_voxel(
        obs, is_building_scene=is_building_scene, detail_tier=resolved_tier
    )
    for msg in arch_voxel_viols:
        flag("arch", f"arch-anti-voxel-audit: {msg}")

    pairwise_clip_viols = vf_integrity.audit_pairwise_inter_object_clipping(
        obs, ignore_pairs=_pairwise_clip_ignore_pairs(obs)
    )
    for msg in pairwise_clip_viols:
        flag("arch", f"pairwise-clipping: {msg}")

    plumbing_viols = vf_integrity.audit_plumbing_and_fixtures(obs)
    for msg in plumbing_viols:
        flag("arch", f"plumbing-fixture-audit: {msg}")

    glass_sep_viols = vf_integrity.audit_glass_material_separation(obs)
    for msg in glass_sep_viols:
        flag("arch", f"glass-separation-audit: {msg}")

    single_mat_viols = vf_integrity.audit_single_material_per_object(obs, baked_only=False)
    for msg in single_mat_viols:
        flag("mt", f"single-material-audit: {msg}")

    uv_budget_res = vf_integrity.audit_uv_atlas_budget_and_orientation(obs) if uv else {"errors": [], "warnings": []}
    uv_budget_viols = list(uv_budget_res.get("errors") or [])
    for msg in uv_budget_viols:
        flag("uv", f"uv-budget-audit: {msg}")
    for msg in uv_budget_res.get("warnings") or []:
        warnings.append(f"uv-budget-audit: {msg}")

    texel_res = vf_integrity.audit_atlas_texel_density(obs) if uv else {"errors": [], "warnings": []}
    for msg in texel_res.get("errors") or []:
        flag("uv", f"texel-density-audit: {msg}")
    for msg in texel_res.get("warnings") or []:
        warnings.append(f"texel-density-audit: {msg}")

    ugc_audit_res = {}
    if profile == "roblox-ugc":
        from vflib import ugc as vf_ugc  # lazy import so roblox-ugc stays decoupled

        eff_ugc_type = str(ugc_type or bpy.context.scene.get("vf_ugc_type") or "").strip()
        if not eff_ugc_type:
            eff_ugc_type = next((str(o.get("vf_ugc_type") or "").strip() for o in obs if o.get("vf_ugc_type")), "") or "hat"
        dummy_col = bpy.data.collections.get("VF_UGC_Dummy_ref")
        dummy_obs = (
            [
                o for o in dummy_col.all_objects
                if o.type == "MESH"
                and o.get("vf_ugc_dummy_part")
                and not o.get("vf_ugc_bounds_cage")
                and "boundscage" not in o.name.lower()
            ]
            if dummy_col
            else None
        ) or None
        eff_ugc_scale = (
            next((str(o.get("vf_ugc_scale_mode")) for o in obs if o.get("vf_ugc_scale_mode")), None)
            or (str(dummy_col.get("vf_ugc_dummy_scale")) if dummy_col and dummy_col.get("vf_ugc_dummy_scale") else None)
            or "normal"
        )
        ugc_audit_res = vf_ugc.audit_ugc_compliance_and_fit(
            obs, ugc_type=eff_ugc_type, attachment_ob=None, dummy_obs=dummy_obs, scale_mode=eff_ugc_scale
        )
        for msg in ugc_audit_res.get("errors") or []:
            flag("ugc", f"ugc-audit: {msg}")
        for msg in ugc_audit_res.get("warnings") or []:
            warnings.append(f"ugc-audit: {msg}")

    sibling_rows = vf_integrity.audit_sibling_class_parity(obs) if siblings else None
    if sibling_rows is not None:
        _print_sibling_table(sibling_rows)

    # Discover ALL sectional bay door armatures (even if their Frame/Glass lost its ARMATURE modifier!)
    obs_set = set(obs)
    obs_bay_ids = {vf_integrity._bay_door_id(o) for o in obs if o.type == "MESH"}
    sect_arms = [
        a for a in bpy.context.scene.objects
        if a.type == "ARMATURE"
        and (
            str(a.get("vf_bay_role") or "").strip().lower() == "armature"
            or a.get("vf_bay_door_id") is not None
            or bool(a.get("vf_bay_door"))
            or a.get("vf_bay_door_meta_json") is not None
            or a.get("vf_bay_door_meta") is not None
            or any(k in a.name.lower() for k in ("baydoor", "bay_door", "sectional"))
        )
        and (
            any(any(md.type == "ARMATURE" and md.object == a for md in mob.modifiers) for mob in obs)
            or vf_integrity._bay_door_id(a) in obs_bay_ids
        )
    ]
    sect_viols = (
        vf_integrity.audit_sectional_doors(
            sect_arms,
            wall_objs=[o for o in arch_wall_obs if vf_integrity._is_wall_shell_candidate(o)],
            floor_z=0.0 if min_z == math.inf else float(min_z),
            all_objs=obs,
        )
        if sect_arms
        else []
    )
    for msg in sect_viols:
        flag("arch", f"sectional-door-audit: {msg}")

    detail_summary = {
        "enabled": bool(det_res.get("enabled", True)),
        "tier": resolved_tier,
        "label": det_res.get("label", resolved_tier),
        "spread_p90_p10": det_res.get("spread_p90_p10"),
        "max_spread_ratio": det_res.get("max_spread_ratio"),
        "p10_rho_norm": det_res.get("p10_rho_norm"),
        "p90_rho_norm": det_res.get("p90_rho_norm"),
        "pool_count": det_res.get("pool_count", 0),
        "class_counts": det_res.get("class_counts", {}),
        "errors_count": len(det_res.get("errors") or []),
        "warnings_count": len(det_res.get("warnings") or []),
    }
    arch_audits = {
        "door_openings": door_viols,
        "window_openings": window_viols,
        "frame_integrity": frame_viols,
        "monolithic_welding": weld_viols,
        "intra_mesh_clipping": intra_clip_viols,
        "elongated_faces": elongated_viols,
        "starburst_fans": starburst_viols,
        "shell_rim_alignment": shell_rim_viols,
        "cylinder_twist": cyl_twist_viols,
        "assembly_seam_gaps": seam_gap_viols,
        "datum_planarity": datum_planarity_viols,
        "sectional_doors": sect_viols,
        "trim_and_openings": trim_viols,
        "pipe_and_lamp_joints": lamp_viols,
        "wall_continuity": wall_viols,
        "site_ground_continuity": site_ground_viols,
        "cad_sharp_creases": cad_crease_viols,
        "shader_mappings": shader_map_viols,
        "window_obstructions": win_obs_viols,
        "prop_craft": prop_craft_viols,
        "island_normals_and_uvs": island_norm_uv_viols,
        "topology_hygiene": topo_hygiene_viols,
        "redundant_coplanar_loops": redundant_loop_viols,
        "corner_fillet_consistency": corner_fillet_viols,
        "boss_host_containment": boss_overhang_viols,
        "furniture_joint_overhangs": furniture_joint_viols,
        "concentric_floor_ring_seams": floor_ring_seam_viols,
        "floating_beam_ends": beam_term_viols,
        "balustrade_continuity": balustrade_joint_viols,
        "cantilevered_plaques_and_sills": plaque_sill_viols,
        "micro_prop_realism": micro_prop_viols,
        "shading_modifier_hygiene": shading_hygiene_viols,
        "coplanar_zfighting_and_holes": coplanar_hole_viols,
        "arch_trim_alignment": trim_align_viols,
        "first_try_craft_realism": first_try_craft_viols,
        "control_housing_clipping": control_clip_viols,
        "weapon_rig_separation": weapon_rig_viols,
        "weapon_craft_detail": weapon_craft_viols,
        "arch_anti_voxel": arch_voxel_viols,
        "pairwise_clipping": pairwise_clip_viols,
        "mating_profile_continuity": mating_cont_viols,
        "seam_light_leaks": light_leak_viols,
        "plumbing_and_fixtures": plumbing_viols,
        "glass_separation": glass_sep_viols,
        "single_material": single_mat_viols,
        "uv_budget": uv_budget_viols,
    }

    # ---- ALWAYS run fast curved/planar Z-fighting check (prototype-dedup + AABB-filtered -> < 10s even at 1.2M tris!) ----
    island_closed_map = {gid: bool(info.get("closed", True)) for gid, info in island_info.items()}
    zf_pairs, contact_pairs = _run_fast_zfighting_check(
        obs, verts, tris, tri_meta, obj_aabb, obj_proto_key,
        eps=max(float(eps), 0.0010), profile=profile, island_closed=island_closed_map,
    )

    _obj_zmaps_cache: dict[int, dict[int, str]] = {}

    def _tri_zone_label(ti: int) -> tuple[int, str]:
        oi = tri_meta[ti][0]
        zid, rcode, mat_i = tri_zone_info[ti]
        zmap = _obj_zmaps_cache.get(oi)
        if zmap is None:
            zmap = vf_integrity.parse_obj_zone_names(obs[oi]) if hasattr(vf_integrity, "parse_obj_zone_names") else {}
            _obj_zmaps_cache[oi] = zmap
        zname = (
            vf_integrity.resolve_zone_label(obs[oi], zid, zmap, subpart_role_code=rcode, mat_index=mat_i)
            if hasattr(vf_integrity, "resolve_zone_label")
            else f"{obs[oi].name}:untagged"
        )
        return zid, zname

    def _describe(pairs, *, emit_audit: str | None = None, severity: str = "error"):
        if not pairs:
            return []
        out = Counter()
        per_where_zones = defaultdict(Counter)
        per_where_zsums = defaultdict(lambda: defaultdict(lambda: Vector((0.0, 0.0, 0.0))))
        per_where_zids = defaultdict(lambda: defaultdict(set))
        for i, j in pairs:
            oa, ob_ = obs[tri_meta[i][0]].name, obs[tri_meta[j][0]].name
            wkey = f"{oa}<->{ob_}" if oa != ob_ else oa
            out[wkey] += 1
            zi_id, zi_nm = _tri_zone_label(i)
            zj_id, zj_nm = _tri_zone_label(j)
            zpair = f"{zi_nm}<->{zj_nm}" if zi_nm <= zj_nm else f"{zj_nm}<->{zi_nm}"
            if zi_nm == zj_nm:
                zpair = zi_nm
            per_where_zones[wkey][zpair] += 1
            t1, t2 = tris[i], tris[j]
            mid = (
                verts[t1[0]] + verts[t1[1]] + verts[t1[2]]
                + verts[t2[0]] + verts[t2[1]] + verts[t2[2]]
            ) / 6.0
            per_where_zsums[wkey][zpair] += mid
            if zi_id > 0:
                per_where_zids[wkey][zpair].add(zi_id)
            if zj_id > 0:
                per_where_zids[wkey][zpair].add(zj_id)

        rows = []
        for k, v in out.most_common(20):
            z_entries = []
            for zp, zcnt in per_where_zones[k].most_common(5):
                avg_pt = per_where_zsums[k][zp] / max(1, zcnt)
                cen_mm = (
                    vf_integrity.world_pt_to_mm(avg_pt)
                    if hasattr(vf_integrity, "world_pt_to_mm")
                    else [round(avg_pt.x * 1000.0, 2), round(avg_pt.y * 1000.0, 2), round(avg_pt.z * 1000.0, 2)]
                )
                z_entries.append({"pair": zp, "tri_pairs": int(zcnt), "centroid_mm": cen_mm})
                if emit_audit and hasattr(vf_integrity, "emit_diagnostic"):
                    vf_integrity.emit_diagnostic(
                        audit=emit_audit,
                        severity=severity,
                        obj_name=k,
                        zone=zp,
                        zone_ids=sorted(per_where_zids[k][zp]),
                        count=int(zcnt),
                        centroid_mm=cen_mm,
                        detail=f"{zcnt} overlapping tri pair(s)",
                    )
            rows.append({"where": k, "tri_pairs": v, "zones": z_entries})
        return rows

    zf = _describe(zf_pairs, emit_audit="zfighting", severity="error" if sev.get("zf") == "e" else "warning")
    for z in zf:
        z_sfx = ""
        if z.get("zones"):
            top_zp = z["zones"][0]
            z_sfx = (
                vf_integrity.format_zone_tag(top_zp["pair"], top_zp.get("centroid_mm"))
                if hasattr(vf_integrity, "format_zone_tag")
                else f" [zone={top_zp['pair']}]"
            )
        flag("zf", f"z-fighting: {z['where']} ({z['tri_pairs']} overlapping coplanar/cylindrical tri pairs)" + z_sfx)
    contact = _describe(contact_pairs, emit_audit="back-to-back", severity="warning")
    for z in contact:
        z_sfx = ""
        if z.get("zones"):
            top_zp = z["zones"][0]
            z_sfx = (
                vf_integrity.format_zone_tag(top_zp["pair"], top_zp.get("centroid_mm"))
                if hasattr(vf_integrity, "format_zone_tag")
                else f" [zone={top_zp['pair']}]"
            )
        warnings.append(f"hidden back-to-back faces: {z['where']} ({z['tri_pairs']} pairs) - delete to save tris" + z_sfx)

    if max_tris and max_tris > 0 and len(tris) > max_tris:
        warnings.append(f"{len(tris)} tris > max_tris {max_tris}: floating-island connectivity check skipped")
        return _result(
            errors, warnings, per, min_z, tol, zf, [], contact, (),
            skipped_zf=False, detail_tier=resolved_tier,
            detail_consistency=detail_summary, arch_audits=arch_audits,
            ugc_audit=ugc_audit_res, sibling_parity=sibling_rows, profile=profile,
            budget_density=budget_density_res, diagnostics=diagnostics,
        )

    bvh = BVHTree.FromPolygons(verts, tris, epsilon=0.0)
    for ti, (_, g, _) in enumerate(tri_meta):
        island_info[g]["tris"].append(ti)

    # ---- floating / detached islands & multi-island floating clusters ----------------------
    floating, enclosed = [], []
    if len(island_info) > 1:
        tri_island = [m_[1] for m_ in tri_meta]
        n_isl_total = len(island_info)
        uf_parent = list(range(n_isl_total))

        def _uf_find(a):
            while uf_parent[a] != a:
                uf_parent[a] = uf_parent[uf_parent[a]]
                a = uf_parent[a]
            return a

        def _uf_union(a, b):
            ra, rb = _uf_find(a), _uf_find(b)
            if ra != rb:
                uf_parent[ra] = rb

        # Pass 1: fast vertex-proximity contact graph between all distinct islands
        for g, info in island_info.items():
            vs = info["verts"]
            step = max(1, len(vs) // 400)
            for vi in vs[::step]:
                for _, _, tj, _ in bvh.find_nearest_range(verts[vi], tol):
                    if tj is not None:
                        g2 = tri_island[tj]
                        if g2 != g:
                            _uf_union(g, g2)

        biggest = max(island_info, key=lambda g: island_info[g]["size"])

        # Pass 2: verify any disconnected component via exact triangle-triangle BVH overlap
        # (catches crossed beams/tubes whose vertices are > tol apart without slowing connected meshes!)
        for _ in range(3):
            comps_map = defaultdict(list)
            for g in island_info:
                comps_map[_uf_find(g)].append(g)
            anchor_root = _uf_find(biggest)
            merged_any = False
            for root, comp in comps_map.items():
                if root == anchor_root:
                    continue
                comp_set = set(comp)
                comp_tris = [tris[t] for g in comp for t in island_info[g]["tris"]]
                if not comp_tris:
                    continue
                sub = BVHTree.FromPolygons(verts, comp_tris, epsilon=0.0)
                for _, j in sub.overlap(bvh):
                    g2 = tri_island[j]
                    if g2 not in comp_set:
                        _uf_union(root, g2)
                        merged_any = True
                        break
            if not merged_any:
                break

        comps_final = defaultdict(list)
        for g in island_info:
            comps_final[_uf_find(g)].append(g)
        anchor_root = _uf_find(biggest)
        ground_eps = max(tol, 0.004)

        for root, comp in comps_final.items():
            if root == anchor_root:
                continue
            comp_set = set(comp)
            comp_min_z = min(island_info[g]["min_z"] for g in comp)
            # Multi-island freestanding assemblies resting flush on ground plane (e.g. separate props
            # in a no-floor scene) are not floating; hovering multi-island clusters (e.g. levitating
            # chair seat hoop + seat disc disconnected from legs) ARE floating errors!
            if len(comp) > 1 and min_z != math.inf and comp_min_z <= min_z + ground_eps:
                continue

            rep = max(comp, key=lambda g: len(island_info[g]["verts"]))
            rep_info = island_info[rep]
            total_v = sum(len(island_info[g]["verts"]) for g in comp)
            # Inside another closed island/component? (eyes/iris inside a head, internals) -> parity ray test
            org, hits, d = rep_info["center"], 0, Vector((0.137, 0.271, 0.953)).normalized()
            p = org.copy()
            for _ in range(64):
                loc, _, tj, _ = bvh.ray_cast(p, d)
                if loc is None:
                    break
                if tri_island[tj] not in comp_set:
                    hits += 1
                p = loc + d * 1e-5
            rec = {
                "object": rep_info["ob"],
                "island_verts": total_v,
                "islands": len(comp),
                "center": bx.r(tuple(rep_info["center"]), 3),
            }
            (enclosed if hits % 2 == 1 else floating).append(rec)
    for f in floating:
        isl_note = f"{f['islands']} islands, " if f.get("islands", 1) > 1 else ""
        flag("fl", f"floating/detached part in {f['object']} ({isl_note}{f['island_verts']} verts at {f['center']})")
    if enclosed:
        warnings.append(f"{len(enclosed)} parts fully enclosed, not touching (eyes/internals?): "
                        f"{[e['object'] for e in enclosed][:5]}")
    return _result(
        errors, warnings, per, min_z, tol, zf, floating, contact, enclosed,
        detail_tier=resolved_tier, detail_consistency=detail_summary, arch_audits=arch_audits,
        ugc_audit=ugc_audit_res, sibling_parity=sibling_rows, profile=profile,
        budget_density=budget_density_res, diagnostics=diagnostics,
    )


def _result(errors, warnings, per, min_z, tol, zf, floating, contact, enclosed=(), skipped_zf=False,
            detail_tier="standard", detail_consistency=None, arch_audits=None,
            ugc_audit=None, sibling_parity=None, profile="game", budget_density=None,
            diagnostics=None):
    ground = None if min_z == math.inf else round(min_z, 4)
    if ground is not None and abs(ground) > max(tol, 1e-3) and profile != "roblox-ugc":
        warnings.append(f"asset lowest point z={ground} (not resting on ground plane z=0)")
    res = {"ok": True, "pass": not errors, "errors": errors, "warnings": warnings,
           "ground_z": ground, "detail_tier": detail_tier,
           "detail_consistency": detail_consistency or {},
           "arch_audits": arch_audits or {},
           "zfighting": zf, "floating": floating,
           "zfight_floating_skipped": bool(skipped_zf),
           "back_to_back": contact, "enclosed": list(enclosed), "objects": per,
           "diagnostics": list(diagnostics or ())}
    if budget_density and budget_density.get("enabled"):
        res["budget_density"] = budget_density
    if ugc_audit:
        res["ugc_audit"] = ugc_audit
    if sibling_parity is not None:
        res["sibling_parity"] = sibling_parity
    return res


if __name__ == "__main__":
    p = bx.add_common(bx.parser(__doc__), save=False)
    p.add_argument("--profile", default="game", choices=list(PROFILES))
    p.add_argument("--detail-tier", default="standard", choices=["low", "standard", "high", "ultra", "off"],
                   help="asset detail tier consistency gate (low|standard|high|ultra|off)")
    p.add_argument("--detail-overrides", default=None,
                   help="optional JSON dict of per-category/threshold detail overrides")
    p.add_argument("--ugc-type", default=None, help="optional Roblox UGC accessory subcategory (hat|hair|face|neck|shoulder|front|back|waist)")
    p.add_argument("--asset-kind", default=None, help="optional asset kind (weapon|building|prop|vehicle|organic|ugc|cad|retexture)")
    p.add_argument("--subcategory", default=None, help="optional asset subcategory (e.g. smg_pdw|rifle_carbine|melee_blade)")
    p.add_argument("--siblings", action="store_true", help="print compact sibling-class forensic parity table")
    p.add_argument("--eps", type=float, default=0.001, help="z-fight plane distance (m)")
    p.add_argument("--tol", type=float, default=0.002, help="contact tolerance for detached parts (m)")
    p.add_argument("--no-modifiers", action="store_true")
    p.add_argument("--max-tris", type=int, default=300000)
    p.add_argument("--no-uv", dest="uv", action="store_false")
    p.add_argument("--include-hidden", action="store_true", help="include hidden modular alternate objects in QA audit")
    bx.cli(run, p)

