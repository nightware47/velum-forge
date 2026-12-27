"""Detail-tier consistency, dynamic budget-density & sibling-class parity audits (`vflib._integrity.detail_density`)."""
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

from .materials_uv import audit_glass_material_separation


def _weighted_median(values, weights) -> float:
    import numpy as np

    vals = np.asarray(values, dtype=np.float64)
    wts = np.asarray(weights, dtype=np.float64)
    if len(vals) == 0:
        return 0.0
    order = np.argsort(vals)
    vals = vals[order]
    wts = wts[order]
    cum = np.cumsum(wts)
    cutoff = 0.5 * cum[-1]
    idx = int(np.searchsorted(cum, cutoff))
    return float(vals[min(idx, len(vals) - 1)])


def _is_hybrid_assembly_hint(ob, *, profile: str = "") -> bool:
    """Resolve whether `ob` is allowed hybrid seated sub-parts (delegates to `resolve_assembly_mode` if present)."""
    from .seating_and_topo import resolve_assembly_mode as resolver
    if callable(resolver):
        try:
            return str(resolver(ob, profile=profile)).strip().lower() == "hybrid"
        except TypeError:
            return str(resolver(ob)).strip().lower() == "hybrid"
    if ob is None:
        return False
    # Tier-1 monolithic lock fallback (matches resolve_assembly_mode precedence)
    if (
        ob.get("vf_arch_role")
        or ob.get("vf_monolithic_frame")
        or ob.get("vf_monolithic_shell")
        or ob.get("vf_door_leaf")
        or ob.get("vf_door_role")
        or ob.get("vf_bay_door")
        or ob.get("vf_bay_role")
        or ob.get("vf_continuous_seam_group")
        or _is_wall_shell_candidate(ob)
    ):
        return False
    mode = str(ob.get("vf_assembly_mode") or "").strip().lower()
    if mode == "hybrid":
        return True
    if mode == "monolithic":
        return False
    return bool(
        ob.get("vf_ugc_type")
        or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        or str(profile or "").strip().lower() == "roblox-ugc"
    )


def _compute_mesh_detail_metrics(
    bm: bmesh.types.BMesh,
    *,
    is_hybrid_assembly: bool = False,
    is_cnc_billet: bool = False,
    is_faceted_prism: bool = False,
    max_allowed_ring_segs: int | None = None,
) -> dict:
    """Compute triangulation-invariant & rotation-invariant detail metrics for a world-space BMesh."""
    import numpy as np

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()

    n_faces = len(bm.faces)
    if n_faces == 0:
        return {
            "tris": 0,
            "area_m2": 0.0,
            "tris_per_m2": 0.0,
            "rho_norm": 0.0,
            "r_razor": 0.0,
            "n_eff": None,
            "max_ring_segs": None,
            "min_exterior_ring_segs": None,
            "exterior_rings_summary": [],
            "starved_boxy_subparts": 0,
            "f_ortho_obb": 0.0,
            "islands": 0,
            "intra_mesh_spread": 1.0,
        }

    # Mesh world diagonal for scale-aware minimum exterior ring diameter
    if bm.verts:
        xs_m = [v.co.x for v in bm.verts]
        ys_m = [v.co.y for v in bm.verts]
        zs_m = [v.co.z for v in bm.verts]
        mesh_diag = math.sqrt((max(xs_m) - min(xs_m)) ** 2 + (max(ys_m) - min(ys_m)) ** 2 + (max(zs_m) - min(zs_m)) ** 2)
    else:
        mesh_diag = 0.0

    # Per-face area, tri count & normals
    tris = 0
    normals = np.empty((n_faces, 3), dtype=np.float64)
    areas = np.empty(n_faces, dtype=np.float64)
    for i, f in enumerate(bm.faces):
        nv = len(f.verts)
        tris += max(0, nv - 2)
        n = f.normal
        normals[i, 0] = n.x
        normals[i, 1] = n.y
        normals[i, 2] = n.z
        areas[i] = max(0.0, float(f.calc_area()))

    area_m2 = float(areas.sum())
    safe_area = max(area_m2, 1e-6)
    tris_per_m2 = float(tris) / safe_area
    rho_norm = float(tris) / (safe_area ** 0.75)

    # Length-weighted razor-edge ratio R_razor & smooth curved-chain effective segment count N_eff
    len_gt1 = 0.0
    len_gt65 = 0.0
    # Pre-scan equal-area curved candidate edges & coplanar quad-diagonal partners so 1-seg 45-deg
    # box chamfers and isolated 2-seg edge bevels NEVER contaminate true curved-loop N_eff!
    cand_edges: dict[int, tuple[float, float, int, int]] = {}  # e.index -> (theta, area_wt, f0, f1)
    face_cand_edges: dict[int, list[int]] = {}
    face_coplanar_partner: dict[int, list[int]] = {}

    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        f0, f1 = e.link_faces[0], e.link_faces[1]
        n0, n1 = f0.normal, f1.normal
        if n0.length < 1e-8 or n1.length < 1e-8:
            continue
        dot = max(-1.0, min(1.0, float(n0.dot(n1))))
        theta = math.degrees(math.acos(dot))
        elen = float(e.calc_length())
        if elen < 1e-7:
            continue
        if theta > 1.0:
            len_gt1 += elen
        else:
            # Coplanar triangulation diagonal connecting two triangles of the same logical quad
            face_coplanar_partner.setdefault(f0.index, []).append(f1.index)
            face_coplanar_partner.setdefault(f1.index, []).append(f0.index)
        if theta > 65.0:
            len_gt65 += elen
        if 5.0 < theta < 55.0:
            a0 = areas[f0.index]
            a1 = areas[f1.index]
            mn_a = min(a0, a1)
            mx_a = max(a0, a1)
            if mn_a > 1e-9 and (mx_a / mn_a) < 1.85:
                cand_edges[e.index] = (theta, float(a0 + a1), f0.index, f1.index)
                face_cand_edges.setdefault(f0.index, []).append(e.index)
                face_cand_edges.setdefault(f1.index, []).append(e.index)

    r_razor = (len_gt65 / len_gt1) if len_gt1 > 1e-9 else 0.0

    # Keep only curved edges that belong to a true multi-step curved chain (BOTH incident faces
    # continue the curve across equal-area smooth steps -> eliminates 1-seg 45-deg building corner
    # chamfers & 2-seg edge bevels while detecting 100% of closed cylinders, arches & curved shells!)
    curved_thetas: list[float] = []
    curved_wts: list[float] = []
    curved_faces: set[int] = set()
    for ei, (theta, awt, f0_i, f1_i) in cand_edges.items():
        # Gather candidate curved edges on f0 (and its coplanar quad partner) and f1 (and its partner)
        def _has_chain_neighbor(fi: int) -> bool:
            nbr_faces = [fi] + face_coplanar_partner.get(fi, [])
            for nf in nbr_faces:
                for oe in face_cand_edges.get(nf, ()):
                    if oe != ei and abs(cand_edges[oe][0] - theta) < 18.0:
                        return True
            return False

        if _has_chain_neighbor(f0_i) and _has_chain_neighbor(f1_i):
            curved_thetas.append(theta)
            curved_wts.append(awt)
            curved_faces.add(f0_i)
            curved_faces.add(f1_i)

    # Effective curved-loop segment count N_eff (area-weighted median so visually dominant curved
    # silhouettes govern rather than tiny secondary struts/bolts!)
    curved_area_sum = float(sum(areas[fi] for fi in curved_faces)) if curved_faces else 0.0
    n_eff = None
    if len(curved_thetas) >= 8 and area_m2 > 1e-6 and (curved_area_sum / area_m2) >= 0.08:
        med_theta = _weighted_median(curved_thetas, curved_wts)
        if med_theta > 1e-3:
            n_eff = round(360.0 / med_theta, 2)

    # Exact closed 360-deg circular/revolved radial ring segment counts (`max_ring_segs` + v2.7 `min_exterior_ring_segs`).
    # Walks logical quad strips across smooth dihedral creases (3.5..65 deg -> detects up to 96-seg rings!)
    # and classifies each closed ring as exterior convex vs interior concave + smooth-circular vs flat hex/octagon prism.
    max_ring_segs = None
    min_exterior_ring_segs = None
    exterior_rings_summary: list[dict] = []
    isl_max_ring: dict[int, int] = {}
    vert_isl_pre, isls = _connected_islands_data(bm)
    face_isl = [vert_isl_pre[f.verts[0].index] if f.verts else 0 for f in bm.faces]
    ring_cand: dict[int, tuple[float, float, int, int, tuple[int, int]]] = {}
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        f0, f1 = e.link_faces[0], e.link_faces[1]
        n0, n1 = f0.normal, f1.normal
        if n0.length < 1e-8 or n1.length < 1e-8:
            continue
        dot = max(-1.0, min(1.0, float(n0.dot(n1))))
        th = math.degrees(math.acos(dot))
        elen = float(e.calc_length())
        if elen < 1e-7 or not (3.5 < th < 65.0):
            continue
        a0, a1 = areas[f0.index], areas[f1.index]
        mn_a, mx_a = min(a0, a1), max(a0, a1)
        if mn_a > 1e-9 and (mx_a / mn_a) < 2.0:
            ring_cand[e.index] = (th, elen, f0.index, f1.index, (e.verts[0].index, e.verts[1].index))

    if ring_cand:
        lf_of: dict[int, int] = {}
        lf_norm: dict[int, Vector] = {}
        lf_faces: dict[int, list[int]] = {}
        for fi in range(n_faces):
            if fi in lf_of:
                continue
            grp = [fi]
            partners = face_coplanar_partner.get(fi)
            if partners and len(partners) == 1:
                p_idx = partners[0]
                if len(face_coplanar_partner.get(p_idx, ())) == 1:
                    grp.append(p_idx)
            lid = min(grp)
            nsum = Vector((float(normals[grp[0], 0]), float(normals[grp[0], 1]), float(normals[grp[0], 2])))
            for g in grp[1:]:
                nsum += Vector((float(normals[g, 0]), float(normals[g, 1]), float(normals[g, 2])))
            if nsum.length > 1e-8:
                nsum.normalize()
            for g in grp:
                lf_of[g] = lid
            lf_norm[lid] = nsum
            lf_faces[lid] = grp

        lf_edges: dict[int, list[tuple[int, int, float, float, tuple[int, int]]]] = {}
        edge_info: dict[int, tuple[int, int, float, float, tuple[int, int]]] = {}
        for ei, (th, elen, f0_i, f1_i, vpair) in ring_cand.items():
            l0, l1 = lf_of[f0_i], lf_of[f1_i]
            if l0 == l1:
                continue
            edge_info[ei] = (l0, l1, th, elen, vpair)
            lf_edges.setdefault(l0, []).append((ei, l1, th, elen, vpair))
            lf_edges.setdefault(l1, []).append((ei, l0, th, elen, vpair))

        min_ext_diam = max(0.006, 0.02 * mesh_diag)
        used_ring_edges: set[int] = set()
        found_rings: list[int] = []
        ext_ring_segs: list[int] = []
        for ei, (l0, l1, th0, elen0, vp0) in edge_info.items():
            if ei in used_ring_edges:
                continue
            ax_prev = lf_norm[l0].cross(lf_norm[l1])
            if ax_prev.length < 1e-6:
                continue
            ax_prev.normalize()
            path_edges = [ei]
            path_lfs = [l0, l1]
            visited_lf = {l0, l1}
            cur_lf = l1
            prev_vp = vp0
            prev_th = th0
            prev_len = elen0
            tot_th = th0
            closed_ring = False
            for _step in range(96):
                best = None
                best_score = 1e9
                for nei, nlf, nth, nlen, nvp in lf_edges.get(cur_lf, ()):
                    if nei == path_edges[-1]:
                        continue
                    if nvp[0] in prev_vp or nvp[1] in prev_vp:
                        continue
                    if abs(nth - prev_th) > 8.0 or abs(nth - th0) > 14.0:
                        continue
                    if max(nlen, prev_len) / max(min(nlen, prev_len), 1e-9) > 1.35:
                        continue
                    ax_nxt = lf_norm[cur_lf].cross(lf_norm[nlf])
                    if ax_nxt.length < 1e-6:
                        continue
                    ax_nxt.normalize()
                    align = float(ax_nxt.dot(ax_prev))
                    if align < 0.70:
                        continue
                    score = abs(nth - prev_th) + (1.0 - align) * 10.0
                    if score < best_score:
                        best_score = score
                        best = (nei, nlf, nth, nlen, nvp, ax_nxt)
                if best is None:
                    break
                nei, nlf, nth, nlen, nvp, ax_nxt = best
                path_edges.append(nei)
                tot_th += nth
                if nlf == l0:
                    closed_ring = True
                    break
                if nlf in visited_lf:
                    break
                visited_lf.add(nlf)
                path_lfs.append(nlf)
                cur_lf = nlf
                prev_vp = nvp
                prev_th = nth
                prev_len = nlen
                ax_prev = ax_nxt
            if closed_ring and 6 <= len(path_edges) <= 96 and 335.0 <= tot_th <= 385.0:
                r_segs = len(path_edges)
                found_rings.append(r_segs)
                used_ring_edges.update(path_edges)

                # Track max ring segs per island & classify smooth circular exterior vs concave/prism rings
                ring_f_idxs = [fi for lid in path_lfs for fi in lf_faces.get(lid, ())]
                if ring_f_idxs:
                    r_isl = face_isl[ring_f_idxs[0]]
                    isl_max_ring[r_isl] = max(isl_max_ring.get(r_isl, 0), r_segs)
                    path_edge_set = set(path_edges)
                    r_fset = set(ring_f_idxs)
                    bm_ring_fs = [bm.faces[fi] for fi in ring_f_idxs]
                    f_ctrs = [f.calc_center_median() for f in bm_ring_fs]
                    ring_ctr = sum(f_ctrs, Vector((0.0, 0.0, 0.0))) / float(len(f_ctrs))

                    # Convex exterior check: outward normals point away from ring axis center
                    out_dots = [float((fc - ring_ctr).dot(f.normal)) for fc, f in zip(f_ctrs, bm_ring_fs)]
                    mean_out = sum(out_dots) / max(len(out_dots), 1)
                    is_convex_ext = mean_out > 0.0

                    # Circularity & diameter in plane perpendicular to ring axis
                    # Estimate ring axis from mean cross product of adjacent ring normals
                    ax_acc = Vector((0.0, 0.0, 0.0))
                    for ii in range(len(path_lfs)):
                        na = lf_norm[path_lfs[ii]]
                        nb = lf_norm[path_lfs[(ii + 1) % len(path_lfs)]]
                        cr = na.cross(nb)
                        if cr.length > 1e-6:
                            if ax_acc.length > 1e-6 and float(cr.dot(ax_acc)) < 0.0:
                                cr = -cr
                            ax_acc += cr
                    r_axis = ax_acc.normalized() if ax_acc.length > 1e-6 else Vector((0.0, 0.0, 1.0))

                    # Measure radial distances of ring edge midpoints and face centers perpendicular to r_axis
                    edge_mids = []
                    for re_idx in path_edges:
                        re = bm.edges[re_idx]
                        em = 0.5 * (re.verts[0].co + re.verts[1].co)
                        d_v = em - ring_ctr
                        d_p = d_v - r_axis * float(d_v.dot(r_axis))
                        edge_mids.append(d_p.length)
                    face_rads = []
                    for fc in f_ctrs:
                        d_v = fc - ring_ctr
                        d_p = d_v - r_axis * float(d_v.dot(r_axis))
                        face_rads.append(d_p.length)
                    r_max = max(edge_mids) if edge_mids else 0.0
                    r_min = min(edge_mids) if edge_mids else 0.0
                    mid_r = (sum(face_rads) / len(face_rads)) if face_rads else 0.0
                    diam = 2.0 * r_max
                    is_circular = (
                        r_min > 1e-6
                        and (r_max / r_min) <= 1.15
                        and (mid_r / max(r_max, 1e-6)) >= 0.84
                    )

                    # Smooth-shading + hex-nut / octagonal cnc_billet prism exemption (v2.7 #103 A.1 + #106)
                    smooth_face_frac = sum(1 for f in bm_ring_fs if f.smooth) / float(len(bm_ring_fs))
                    radial_smooth_frac = sum(1 for re_idx in path_edges if bm.edges[re_idx].smooth) / float(len(path_edges))
                    axial_total = 0
                    axial_smooth = 0
                    for f in bm_ring_fs:
                        for fe in f.edges:
                            if fe.index in path_edge_set:
                                continue
                            if len(fe.link_faces) == 2:
                                of = fe.link_faces[0] if fe.link_faces[1].index in r_fset else fe.link_faces[1]
                                if of.index not in r_fset:
                                    axial_total += 1
                                    a_dot = max(-1.0, min(1.0, float(fe.link_faces[0].normal.dot(fe.link_faces[1].normal))))
                                    a_deg = math.degrees(math.acos(a_dot))
                                    if fe.smooth or a_deg < 35.0:
                                        axial_smooth += 1
                    axial_smooth_frac = (axial_smooth / float(axial_total)) if axial_total > 0 else 0.0

                    # Exempt flat-capped 6/8-gon hex nuts & cnc_billet octagonal handguards while catching
                    # smooth-shaded domed 8-seg brass buttons (even after set_sharp_from_angle(35 deg)!)
                    is_faceted_hex_or_oct = (
                        is_faceted_prism
                        or (
                            r_segs in (6, 8)
                            and radial_smooth_frac < 0.50
                            and (is_cnc_billet or axial_smooth_frac < 0.50)
                        )
                    )

                    if is_convex_ext and is_circular and diam >= min_ext_diam and smooth_face_frac >= 0.75 and not is_faceted_hex_or_oct:
                        ext_ring_segs.append(r_segs)
                        if len(exterior_rings_summary) < 16:
                            exterior_rings_summary.append(
                                {
                                    "segs": int(r_segs),
                                    "diam_mm": round(diam * 1000.0, 2),
                                    "island_id": int(r_isl),
                                }
                            )
        if found_rings:
            max_ring_segs = int(max(found_rings))
        if ext_ring_segs:
            min_exterior_ring_segs = int(min(ext_ring_segs))

    # Rotation-invariant PCA / Dominant-Normal OBB boxiness f_ortho_obb
    cos_3deg = math.cos(math.radians(3.0))
    valid_mask = areas > 1e-10
    if area_m2 > 1e-9 and np.any(valid_mask):
        N_v = normals[valid_mask]
        A_v = areas[valid_mask]
        total_a = float(A_v.sum())

        def _ortho_frac(basis_3x3: np.ndarray) -> float:
            dots = np.abs(N_v @ basis_3x3)
            aligned = np.any(dots >= cos_3deg, axis=1)
            return float(A_v[aligned].sum()) / total_a

        best_ortho = 0.0
        # 1) Dominant-normal orthogonal frame (exact even for rotated symmetric cubes!)
        # Sample top-area unique normal directions (up to 16 candidates by face area)
        top_idx = np.argsort(A_v)[::-1][: min(24, len(A_v))]
        cand_e1 = []
        for ti in top_idx:
            nv = N_v[ti]
            nl = float(np.linalg.norm(nv))
            if nl < 0.5:
                continue
            nv = nv / nl
            if not any(abs(float(np.dot(nv, prev))) > 0.99 for prev in cand_e1):
                cand_e1.append(nv)
                if len(cand_e1) >= 4:
                    break
        best_e1 = None
        best_e1_area = -1.0
        for c1 in cand_e1:
            a_sum = float(A_v[np.abs(N_v @ c1) >= cos_3deg].sum())
            if a_sum > best_e1_area:
                best_e1_area = a_sum
                best_e1 = c1
        if best_e1 is not None:
            # Refine e1 as area-weighted signed mean of aligned normals
            m1 = np.abs(N_v @ best_e1) >= cos_3deg
            signs1 = np.where((N_v[m1] @ best_e1) >= 0.0, 1.0, -1.0)[:, None]
            e1 = (N_v[m1] * signs1 * A_v[m1, None]).sum(axis=0)
            e1_len = float(np.linalg.norm(e1))
            e1 = (e1 / e1_len) if e1_len > 1e-8 else best_e1

            # Pick e2 orthogonal to e1 maximizing area
            perp_mask = np.abs(N_v @ e1) < 0.26  # within ~15 deg of perpendicular
            if np.any(perp_mask):
                N_p = N_v[perp_mask]
                A_p = A_v[perp_mask]
                p_top = np.argsort(A_p)[::-1][: min(16, len(A_p))]
                cand_e2 = []
                for pi in p_top:
                    v2 = N_p[pi] - float(np.dot(N_p[pi], e1)) * e1
                    l2 = float(np.linalg.norm(v2))
                    if l2 < 0.5:
                        continue
                    v2 = v2 / l2
                    if not any(abs(float(np.dot(v2, prev))) > 0.99 for prev in cand_e2):
                        cand_e2.append(v2)
                        if len(cand_e2) >= 4:
                            break
                best_e2 = None
                best_e2_area = -1.0
                for c2 in cand_e2:
                    a2 = float(A_p[np.abs(N_p @ c2) >= cos_3deg].sum())
                    if a2 > best_e2_area:
                        best_e2_area = a2
                        best_e2 = c2
                if best_e2 is not None:
                    e2 = best_e2
                    e3 = np.cross(e1, e2)
                    e3 /= max(float(np.linalg.norm(e3)), 1e-12)
                    best_ortho = max(best_ortho, _ortho_frac(np.column_stack((e1, e2, e3))))
            else:
                # Planar mesh: e1 alone accounts for orthogonal faces
                best_ortho = max(best_ortho, float(A_v[m1].sum()) / total_a)

        # 2) Vertex PCA basis (handles elongated boxes with bevels where flat faces are smaller)
        if len(bm.verts) >= 4:
            v_arr = np.array([(v.co.x, v.co.y, v.co.z) for v in bm.verts], dtype=np.float64)
            vc = v_arr - v_arr.mean(axis=0)
            _, eigvecs = np.linalg.eigh((vc.T @ vc) / len(v_arr))
            best_ortho = max(best_ortho, _ortho_frac(eigvecs))

        f_ortho_obb = best_ortho
    else:
        f_ortho_obb = 0.0

    # Intra-mesh island density spread (catches CAD props merged with crude primitive props!)
    # v2.7: In explicit hybrid assemblies (`resolve_assembly_mode(ob) == "hybrid"`), exempt small smooth
    # seated sub-parts (e.g. 20-seg buttons, wrapped keepers, tucked medallions) from inflating spread,
    # while detecting starved unbeveled boxy hardware islands (`i_tris <= 48`, `f_ortho > 0.90`, `r_razor > 0.50`).
    n_isl = len(isls)
    intra_spread = 1.0
    starved_boxy_subparts = 0
    subpart_role_lay = bm.faces.layers.int.get("vf_subpart_role")
    if n_isl >= 2:
        subst_rhos = []
        max_isl_tris = 0
        for isl in isls:
            if not isl["faces"]:
                continue
            i_faces = isl["faces"]
            i_tris = sum(max(0, len(bm.faces[fi].verts) - 2) for fi in i_faces)
            i_area = float(sum(areas[fi] for fi in i_faces))
            i_id = int(isl["id"])
            i_role = 0
            if subpart_role_lay is not None:
                i_role = max((int(bm.faces[fi][subpart_role_lay]) for fi in i_faces), default=0)

            # Starved boxy sub-part detector (small crisp unbeveled brick hardware inside hybrid assemblies)
            if is_hybrid_assembly and not is_cnc_billet and 6 <= i_tris <= 48 and i_area > 1e-6 and i_area < 0.05 * safe_area:
                i_fset = set(i_faces)
                i_len_gt1 = 0.0
                i_len_gt65 = 0.0
                seen_ie: set[int] = set()
                for fi in i_faces:
                    for fe in bm.faces[fi].edges:
                        if fe.index in seen_ie or len(fe.link_faces) != 2:
                            continue
                        seen_ie.add(fe.index)
                        if fe.link_faces[0].index in i_fset and fe.link_faces[1].index in i_fset:
                            n0, n1 = fe.link_faces[0].normal, fe.link_faces[1].normal
                            if n0.length > 1e-8 and n1.length > 1e-8:
                                th_i = math.degrees(math.acos(max(-1.0, min(1.0, float(n0.dot(n1))))))
                                el_i = float(fe.calc_length())
                                if th_i > 1.0:
                                    i_len_gt1 += el_i
                                if th_i > 65.0:
                                    i_len_gt65 += el_i
                i_razor = (i_len_gt65 / i_len_gt1) if i_len_gt1 > 1e-9 else 0.0
                if i_razor > 0.50:
                    # Quick local dominant-normal OBB boxiness on island faces
                    i_n = normals[i_faces]
                    i_a = areas[i_faces]
                    i_tot = float(i_a.sum())
                    if i_tot > 1e-9:
                        top_i = int(np.argmax(i_a))
                        e1_i = i_n[top_i]
                        l1_i = float(np.linalg.norm(e1_i))
                        if l1_i > 0.5:
                            e1_i = e1_i / l1_i
                            perp_i = np.abs(i_n @ e1_i) < 0.26
                            if np.any(perp_i):
                                np_i = i_n[perp_i]
                                ap_i = i_a[perp_i]
                                e2_raw = np_i[int(np.argmax(ap_i))]
                                e2_raw = e2_raw - float(np.dot(e2_raw, e1_i)) * e1_i
                                l2_i = float(np.linalg.norm(e2_raw))
                                if l2_i > 0.5:
                                    e2_i = e2_raw / l2_i
                                    e3_i = np.cross(e1_i, e2_i)
                                    e3_i /= max(float(np.linalg.norm(e3_i)), 1e-12)
                                    b3 = np.column_stack((e1_i, e2_i, e3_i))
                                    i_ortho = float(i_a[np.any(np.abs(i_n @ b3) >= cos_3deg, axis=1)].sum()) / i_tot
                                    if i_ortho > 0.90:
                                        starved_boxy_subparts += 1

            is_exempt_seated_subpart = False
            if is_hybrid_assembly:
                i_ring_ok = (max_allowed_ring_segs is None) or (isl_max_ring.get(i_id, 0) <= int(max_allowed_ring_segs))
                if (i_role in (1, 2, 3) and i_tris <= 800) or (i_area < 0.04 * safe_area and i_tris <= 800 and i_ring_ok):
                    is_exempt_seated_subpart = True

            if i_area >= 0.08 and not is_exempt_seated_subpart:
                subst_rhos.append(float(i_tris) / (i_area ** 0.75))
                max_isl_tris = max(max_isl_tris, i_tris)
        if len(subst_rhos) >= 2 and max_isl_tris >= 500:
            p10_i = float(np.percentile(subst_rhos, 10))
            p90_i = float(np.percentile(subst_rhos, 90))
            intra_spread = p90_i / max(p10_i, 1e-6)

    return {
        "tris": int(tris),
        "area_m2": round(area_m2, 4),
        "tris_per_m2": round(tris_per_m2, 2),
        "rho_norm": round(rho_norm, 2),
        "r_razor": round(r_razor, 4),
        "n_eff": n_eff,
        "max_ring_segs": max_ring_segs,
        "min_exterior_ring_segs": min_exterior_ring_segs,
        "exterior_rings_summary": exterior_rings_summary,
        "starved_boxy_subparts": int(starved_boxy_subparts),
        "f_ortho_obb": round(f_ortho_obb, 4),
        "islands": int(n_isl),
        "intra_mesh_spread": round(intra_spread, 2),
    }


def audit_detail_consistency(
    objs,
    detail_tier: str = "standard",
    detail_overrides: dict | None = None,
    *,
    high_poly: bool = False,
    max_tris: int | None = None,
    profile: str = "game",
    ref_curved_frac: float | None = None,
    asset_dir: str | None = None,
) -> dict:
    """Audit asset/scene detail consistency against `vflib.detail` tier thresholds.

    Computes per-object `area_m2`, scale-normalized density `rho_norm = tris / (area_m2 ** 0.75)`,
    length-weighted razor-edge ratio `R_razor` (`theta > 65 deg`), effective curved-loop segment
    count `N_eff`, rotation-invariant PCA/OBB boxiness `f_ortho_obb`, cross-asset cohesion spread
    (`P90 / P10`), intra-mesh island density mixing (`> 15x`), and v2.7 `min_exterior_ring_segs`.

    Velum Forge v2.7 Dynamic Budget-Aware Density (Strict Arch/Weapon Non-Regression):
      - Architectural scenes (`has_arch == True`) keep 100% strict `--detail-tier` `max_ring_segs`,
        `P90/P10`, `intra_mesh_spread`, and CAD caps untouched.
      - Non-arch assets (`not has_arch`) dynamically lift `max_ring_segs` ONLY when within budget
        and carrying explicit `vf_dynamic_hero_segs > 0` (up to `56` UGC / `64` hero) or untagged
        within-budget `roblox-ugc` single handles (fallback `48`).
      - Small smooth seated sub-parts inside `hybrid` assemblies (`vf_subpart_role in (1,2,3)` or
        `i_area < 4%` & `i_tris <= 800`) and explicitly tagged small fasteners/controls (`<= 800` tris)
        are exempt from `intra_mesh_spread` and `P90/P10` ratio distortion.
    """
    import numpy as np
    vf_detail = _import_vflib_sibling("detail")

    spec = vf_detail.resolve_detail_tier(detail_tier, overrides=detail_overrides, high_poly=high_poly)
    ref_sig = vf_detail.read_reference_curvature_signal(asset_dir) if asset_dir else {}
    eff_ref_curved = (
        float(ref_curved_frac)
        if ref_curved_frac is not None
        else (float(ref_sig["ref_curved_frac"]) if ref_sig.get("ref_curved_frac") is not None else 0.0)
    )
    eff_profile = str(profile or ref_sig.get("profile") or "game").strip().lower()
    eff_max_tris = (
        int(max_tris)
        if (max_tris is not None and int(max_tris) > 0)
        else (int(ref_sig["max_tris"]) if ref_sig.get("max_tris") else (4000 if eff_profile == "roblox-ugc" else 0))
    )
    if not spec.enabled:
        return {
            "enabled": False,
            "tier": spec.name,
            "label": spec.label,
            "errors": [],
            "warnings": [],
            "spread_p90_p10": None,
            "max_spread_ratio": spec.max_spread_ratio,
            "p10_rho_norm": None,
            "p90_rho_norm": None,
            "pool_count": 0,
            "class_counts": {},
            "objects": {},
        }

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return {
            "enabled": True,
            "tier": spec.name,
            "label": spec.label,
            "errors": [],
            "warnings": [],
            "spread_p90_p10": None,
            "max_spread_ratio": spec.max_spread_ratio,
            "p10_rho_norm": None,
            "p90_rho_norm": None,
            "pool_count": 0,
            "class_counts": {},
            "objects": {},
        }

    # Classify every mesh object (explicit `vf_detail_class` or smart inference)
    obj_class: dict[str, str] = {}
    has_explicit_class = False
    class_counts: dict[str, int] = {}
    for ob in meshes:
        if ob.get("vf_detail_class"):
            has_explicit_class = True
        cls = _infer_detail_class(ob)
        obj_class[ob.name] = cls
        class_counts[cls] = class_counts.get(cls, 0) + 1

    # Determine whether this is an architectural / multi-prop scene vs a small standalone single asset
    has_arch = any(c in ("arch_shell", "site_ground", "glazing") for c in obj_class.values())
    cohesion_classes = ("hero_prop", "furniture", "cad_hardware")
    prop_obj_count = sum(1 for c in obj_class.values() if c in cohesion_classes)
    enforce_per_object = bool(has_arch or prop_obj_count >= 3 or has_explicit_class)

    # Cache metrics by `(mesh_ptr, rounded_scale, hybrid_flag, billet_flag, prism_flag)` so linked instances stay fast!
    proto_cache: dict[tuple, dict] = {}
    per_obj: dict[str, dict] = {}
    errors: list[str] = []
    warnings: list[str] = []

    # Track unique prototypes for cross-asset cohesion P90/P10 spread so 20 linked chairs
    # don't drown out an outlier CAD bollard!
    cohesion_pool: list[tuple[str, float]] = []
    seen_cohesion_proto: set[tuple] = set()
    reported_proto_errs: set[tuple] = set()

    _EXEMPT_P90_ROLES = {"fastened_hardware", "wrapped_collar", "tucked_trim", "control", "fastener", "hardware", "keeper", "emblem", "trim"}

    for ob in meshes:
        cls = obj_class[ob.name]
        is_hybrid_ob = (not has_arch) and _is_hybrid_assembly_hint(ob, profile=eff_profile)
        is_billet_ob = str(ob.get("vf_material_class") or "").strip().lower() == "cnc_billet"
        is_prism_ob = bool(ob.get("vf_faceted_prism"))
        ob_dyn_segs_pre = int(ob.get("vf_dynamic_hero_segs") or 0)
        hard_cap_pre = 56 if eff_profile == "roblox-ugc" else 64
        max_ring_hint = min(hard_cap_pre, max(int(spec.hero_segs), ob_dyn_segs_pre)) if (not has_arch and ob_dyn_segs_pre > 0) else (48 if (not has_arch and eff_profile == "roblox-ugc") else int(spec.hero_segs))

        me_ptr = ob.data.as_pointer() if ob.data is not None else 0
        s = ob.scale
        pkey = (
            (me_ptr, round(float(s.x), 4), round(float(s.y), 4), round(float(s.z), 4), is_hybrid_ob, is_billet_ob, is_prism_ob)
            if (me_ptr and not ob.modifiers)
            else None
        )

        cached = proto_cache.get(pkey) if pkey is not None else None
        if cached is not None:
            metrics = dict(cached)
        else:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            try:
                metrics = _compute_mesh_detail_metrics(
                    bm,
                    is_hybrid_assembly=is_hybrid_ob,
                    is_cnc_billet=is_billet_ob,
                    is_faceted_prism=is_prism_ob,
                    max_allowed_ring_segs=max_ring_hint,
                )
            finally:
                bm.free()
            if pkey is not None:
                proto_cache[pkey] = dict(metrics)

        metrics["detail_class"] = cls
        per_obj[ob.name] = metrics

        if metrics["tris"] == 0 or metrics["area_m2"] < 1e-5:
            continue

        # Effective per-class threshold overrides
        ov = spec.category_override(cls)
        eff_hero_rho_min = float(spec.hero_rho_min)
        eff_cad_rho_max = float(spec.cad_rho_max)
        eff_cad_max_tris = int(spec.cad_max_tris_per_prop)
        eff_min_n_eff = int(spec.min_n_eff)
        eff_max_ring_segs = int(spec.hero_segs)
        eff_max_razor = float(spec.max_razor_ratio)
        eff_max_box = float(spec.max_boxiness_ortho)

        if isinstance(ov, (int, float)) and ov > 0:
            # Category override supplied as segment count (e.g. `{"hero_prop": 24}`)
            ratio = float(ov) / max(float(spec.hero_segs), 1.0)
            eff_min_n_eff = max(6, int(round(spec.min_n_eff * ratio)))
            eff_max_ring_segs = max(6, int(round(ov)))
            eff_hero_rho_min = float(spec.hero_rho_min) * (ratio ** 1.15)
        elif isinstance(ov, dict):
            eff_hero_rho_min = float(ov.get("hero_rho_min", eff_hero_rho_min))
            eff_cad_rho_max = float(ov.get("cad_rho_max", eff_cad_rho_max))
            eff_cad_max_tris = int(ov.get("cad_max_tris_per_prop", eff_cad_max_tris))
            eff_min_n_eff = int(ov.get("min_n_eff", eff_min_n_eff))
            eff_max_ring_segs = int(ov.get("max_ring_segs", ov.get("hero_segs", eff_max_ring_segs)))
            eff_max_razor = float(ov.get("max_razor_ratio", eff_max_razor))
            eff_max_box = float(ov.get("max_boxiness_ortho", eff_max_box))

        # Deduplicate error spam across identical linked instances (report once per mesh prototype)
        err_key_base = pkey if pkey is not None else ob.name

        # Collect into cross-asset cohesion pool (unique prototypes in hero_prop/furniture/cad_hardware).
        # v2.7 (#103 A.2): On non-arch assemblies, exempt explicitly tagged small fasteners/controls (`<= 800` tris)
        # so high-rho small hardware (triggers, pins, buttons, keepers) does not distort P90/P10.
        ob_asm_role = str(ob.get("vf_assembly_role") or "").strip().lower()
        is_exempt_small_hw_obj = (
            (not has_arch)
            and int(metrics["tris"]) <= 800
            and (
                ob_asm_role in _EXEMPT_P90_ROLES
                or bool(ob.get("vf_weapon_control"))
                or bool(ob.get("vf_through_axle"))
                or bool(ob.get("vf_fastener"))
            )
        )
        if cls in cohesion_classes and not is_exempt_small_hw_obj:
            cp_key = (cls, err_key_base)
            if cp_key not in seen_cohesion_proto:
                seen_cohesion_proto.add(cp_key)
                cohesion_pool.append((ob.name, float(metrics["rho_norm"])))

        # Per-object enforcement (always enforced on multi-prop/arch scenes or explicitly tagged objects)
        obj_enforced = enforce_per_object or bool(ob.get("vf_detail_class"))
        if obj_enforced:
            # (a) hero_prop / furniture floor, boxiness+razor, and curved N_eff
            if cls in ("hero_prop", "furniture"):
                if metrics["rho_norm"] < eff_hero_rho_min:
                    ek = ("rho_min", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [{cls}]: scale-normalized detail density rho_norm={metrics['rho_norm']:.0f} "
                            f"< tier '{spec.name}' floor {eff_hero_rho_min:.0f} "
                            f"(tris={metrics['tris']:,}, area={metrics['area_m2']:.2f} m2)"
                        )
                if metrics["f_ortho_obb"] > eff_max_box and metrics["r_razor"] > eff_max_razor:
                    ek = ("boxy_razor", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [{cls}]: blocky unbeveled primitive geometry "
                            f"(f_ortho_obb={metrics['f_ortho_obb']:.2f} > {eff_max_box:.2f} AND "
                            f"R_razor={metrics['r_razor'] * 100.0:.1f}% > {eff_max_razor * 100.0:.0f}%)"
                        )
                if metrics["n_eff"] is not None and metrics["n_eff"] < eff_min_n_eff:
                    ek = ("n_eff", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [{cls}]: faceted curved silhouette "
                            f"(N_eff={metrics['n_eff']:.1f} < tier '{spec.name}' min {eff_min_n_eff})"
                        )

            # (b) cad_hardware upper density & tri-count ceilings
            elif cls == "cad_hardware":
                if metrics["rho_norm"] > eff_cad_rho_max:
                    ek = ("cad_rho", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [cad_hardware]: hyper-dense CAD tessellation "
                            f"rho_norm={metrics['rho_norm']:.0f} > tier '{spec.name}' ceiling {eff_cad_rho_max:.0f} "
                            f"(re-export via cad_bridge with detail_tier='{spec.name}')"
                        )
                if metrics["tris"] > eff_cad_max_tris:
                    ek = ("cad_tris", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [cad_hardware]: {metrics['tris']:,} tris > tier '{spec.name}' CAD cap "
                            f"{eff_cad_max_tris:,} tris/prop (re-export via cad_bridge with detail_tier='{spec.name}')"
                        )

            # Curved architectural shell corners must also respect tier smoothness floor
            elif cls == "arch_shell":
                if metrics["n_eff"] is not None and metrics["n_eff"] < eff_min_n_eff:
                    ek = ("arch_neff", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [arch_shell]: faceted curved wall/corner "
                            f"(N_eff={metrics['n_eff']:.1f} < tier '{spec.name}' min {eff_min_n_eff})"
                        )

            # (c0) Universal closed-360-deg circular loop upper bound (v2.7 calibrated):
            #      - `has_arch == True`: 100% strict tier bound (`eff_max_ring_segs`).
            #      - `not has_arch` with explicit `vf_dynamic_hero_segs > 0` & within budget:
            #        unlocks `min(hard_cap, max(eff_max_ring_segs, ob_dyn_segs))` (56 UGC / 64 hero;
            #        no `len(meshes) <= 4` cliff so multi-part weapons/props can opt in cleanly!).
            #      - Untagged `profile == "roblox-ugc"` within-budget single handle: fallback ceiling 48.
            #      - Untagged `roblox`/`game` meshes (`ob_dyn_segs == 0`): strictly tier-bound (`weapons.tier_segs()` safe!).
            max_ring = metrics.get("max_ring_segs")
            dyn_ring_ceiling = eff_max_ring_segs
            ob_dyn_segs = int(ob.get("vf_dynamic_hero_segs") or 0)
            ob_budget_cap = int(ob.get("vf_budget_max_tris") or 0)
            part_budget = (
                4000
                if eff_profile == "roblox-ugc"
                else (20000 if eff_profile == "roblox" else (ob_budget_cap or eff_max_tris))
            )
            within_budget = (part_budget <= 0) or (int(metrics["tris"]) <= part_budget)
            if (not has_arch) and within_budget:
                hard_cap = 56 if eff_profile == "roblox-ugc" else 64
                if ob_dyn_segs > 0:
                    dyn_ring_ceiling = min(hard_cap, max(eff_max_ring_segs, ob_dyn_segs))
                elif eff_profile == "roblox-ugc" and len(meshes) <= 2:
                    dyn_ring_ceiling = min(48, max(eff_max_ring_segs, 48))
            if cls != "cad_hardware" and max_ring is not None and int(max_ring) > dyn_ring_ceiling:
                ek = ("max_ring_segs", err_key_base)
                if ek not in reported_proto_errs:
                    reported_proto_errs.add(ek)
                    errors.append(
                        f"{ob.name} [{cls}]: over-segmented closed circular loop "
                        f"(max_ring_segs={int(max_ring)} > tier '{spec.name}' ceiling {dyn_ring_ceiling} — "
                        f"remove hardcoded radial segment counts and bind to active Detail Tier or detail.compute_dynamic_density_plan)"
                    )

        # (d) Intra-mesh island density mixing (> 15x on prop/furniture/hardware/secondary meshes)
        if cls in ("hero_prop", "furniture", "cad_hardware", "secondary_prop"):
            if metrics["intra_mesh_spread"] > float(spec.max_intra_mesh_spread):
                ek = ("intra_mix", err_key_base)
                if ek not in reported_proto_errs:
                    reported_proto_errs.add(ek)
                    errors.append(
                        f"{ob.name} [{cls}]: single mesh mixes hyper-dense CAD & crude islands "
                        f"(intra-mesh density spread={metrics['intra_mesh_spread']:.1f}x > "
                        f"{spec.max_intra_mesh_spread:.1f}x max — split & match detail tier '{spec.name}')"
                    )

    # (c) Cross-asset cohesion spread (`P90 / P10` across >= 3 prop/furniture/hardware objects)
    spread_p90_p10 = None
    p10_val = None
    p90_val = None
    if len(cohesion_pool) >= 3:
        rhos = [r for _, r in cohesion_pool]
        p10_val = round(float(np.percentile(rhos, 10)), 2)
        p90_val = round(float(np.percentile(rhos, 90)), 2)
        spread_p90_p10 = round(p90_val / max(p10_val, 1e-6), 2)
        if spread_p90_p10 > float(spec.max_spread_ratio):
            lo_ob, lo_r = min(cohesion_pool, key=lambda kv: kv[1])
            hi_ob, hi_r = max(cohesion_pool, key=lambda kv: kv[1])
            errors.append(
                f"detail cohesion spread P90/P10 = {spread_p90_p10:.1f}x > tier '{spec.name}' max "
                f"{spec.max_spread_ratio:.1f}x (P10={p10_val:.0f}, P90={p90_val:.0f}; "
                f"sparsest={lo_ob}:{lo_r:.0f}, densest={hi_ob}:{hi_r:.0f})"
            )

    return {
        "enabled": True,
        "tier": spec.name,
        "label": spec.label,
        "errors": errors,
        "warnings": warnings,
        "spread_p90_p10": spread_p90_p10,
        "max_spread_ratio": float(spec.max_spread_ratio),
        "p10_rho_norm": p10_val,
        "p90_rho_norm": p90_val,
        "pool_count": len(cohesion_pool),
        "class_counts": class_counts,
        "objects": per_obj,
    }


def audit_budget_density_vs_reference(
    objs,
    *,
    detail_result: dict | None = None,
    max_tris: int | None = None,
    profile: str = "game",
    ref_curved_frac: float | None = None,
    asset_dir: str | None = None,
) -> dict:
    """Velum Forge v2.7 HARD QA gate catching visibly faceted curved silhouettes AND starved sub-parts
    (e.g., 8-seg octagonal buttons or 1-quad boxy keepers) that leave polygon budget unused while
    references show smooth curved 3D surfaces.

    Strict Non-Regression Scope:
      - Disabled on architectural scenes (`arch_shell` / `site_ground` / `glazing`).
      - On `len(meshes) <= 6`: runs on finite budgets `<= 25,000` tris (e.g. `roblox-ugc` `4,000`).
      - On `len(meshes) > 6`: runs ONLY when an explicit whole-asset budget (`vf_budget_max_tris <= 60,000`
        with `vf_budget_scope == "whole_asset"`) is stamped — NEVER compares a multi-part Roblox weapon
        against the `20,000` per-MeshPart limit!
    """
    vf_detail = _import_vflib_sibling("detail")

    disabled_res = {
        "enabled": False,
        "errors": [],
        "warnings": [],
        "underbudget_faceted": False,
        "starved_subpart_faceted": False,
    }
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return disabled_res

    det_objs = (detail_result or {}).get("objects") or {}
    class_counts = (detail_result or {}).get("class_counts") or {}
    if any(class_counts.get(k, 0) > 0 for k in ("arch_shell", "site_ground", "glazing")):
        return disabled_res

    ref_sig = vf_detail.read_reference_curvature_signal(asset_dir) if asset_dir else {}
    eff_profile = str(profile or ref_sig.get("profile") or "game").strip().lower()

    explicit_whole_budgets = [
        int(o.get("vf_budget_max_tris") or 0)
        for o in meshes
        if int(o.get("vf_budget_max_tris") or 0) > 0
        and str(o.get("vf_budget_scope") or "").strip().lower() == "whole_asset"
    ]

    if len(meshes) > 6:
        if not explicit_whole_budgets:
            return disabled_res
        eff_max_tris = max(explicit_whole_budgets)
        if eff_max_tris > 60000:
            return disabled_res
    else:
        if explicit_whole_budgets and eff_profile != "roblox-ugc":
            eff_max_tris = max(explicit_whole_budgets)
        elif max_tris is not None and int(max_tris) > 0:
            eff_max_tris = int(max_tris)
        elif ref_sig.get("max_tris") is not None and int(ref_sig["max_tris"]) > 0:
            eff_max_tris = int(ref_sig["max_tris"])
        elif eff_profile == "roblox-ugc":
            eff_max_tris = 4000
        else:
            return disabled_res
        # Skip 300k full-scene caps unless explicit whole-asset cap <= 60k
        if eff_max_tris > (60000 if explicit_whole_budgets else 25000):
            return disabled_res

    ob_curved = max((float(o.get("vf_ref_curved_frac") or 0.0) for o in meshes), default=0.0)
    eff_curved = (
        float(ref_curved_frac)
        if ref_curved_frac is not None
        else max(float(ref_sig.get("ref_curved_frac") or 0.0), ob_curved)
    )
    total_tris = sum(int((det_objs.get(o.name) or {}).get("tris") or 0) for o in meshes)
    if total_tris <= 0:
        total_tris = sum(sum(max(0, len(p.vertices) - 2) for p in o.data.polygons) for o in meshes)

    ring_vals = [
        int(m["max_ring_segs"])
        for m in det_objs.values()
        if isinstance(m, dict) and m.get("max_ring_segs") is not None
    ]
    ext_ring_vals = [
        int(m["min_exterior_ring_segs"])
        for m in det_objs.values()
        if isinstance(m, dict) and m.get("min_exterior_ring_segs") is not None
    ]
    neff_vals = [
        float(m["n_eff"])
        for m in det_objs.values()
        if isinstance(m, dict) and m.get("n_eff") is not None
    ]
    starved_boxy_count = sum(
        int(m.get("starved_boxy_subparts") or 0)
        for m in det_objs.values()
        if isinstance(m, dict)
    )
    max_ring = max(ring_vals) if ring_vals else None
    min_ext_ring = min(ext_ring_vals) if ext_ring_vals else None
    min_neff = min(neff_vals) if neff_vals else None

    tier_name = str((detail_result or {}).get("tier") or ref_sig.get("detail_tier") or "standard").strip().lower()
    is_low_tier = tier_name == "low"
    utilization = float(total_tris) / max(float(eff_max_tris), 1.0)
    unused_tris = max(0, int(eff_max_tris) - int(total_tris))
    plan = vf_detail.compute_dynamic_density_plan(
        asset_dir=asset_dir,
        base_tier=(detail_result or {}).get("tier"),
        max_tris=eff_max_tris,
        base_tris=total_tris,
        ref_curved_frac=eff_curved if eff_curved > 0.0 else None,
        profile=eff_profile,
        current_hero_segs=max_ring,
        current_min_ring_segs=min_ext_ring,
    )

    errors: list[str] = []
    warnings: list[str] = []
    underbudget_faceted = False
    starved_subpart_faceted = False
    is_coarse = ((max_ring is not None and max_ring <= 28) or (min_neff is not None and min_neff < 28.0))
    is_ugc_budget = (eff_profile == "roblox-ugc") or (eff_max_tris <= 4500)

    # Gate 1 (existing v2.6): Global coarse silhouette leaving large unused polygon budget
    if eff_curved >= 0.45 and is_coarse and not is_low_tier:
        if utilization < 0.58:
            underbudget_faceted = True
            errors.append(
                f"UNDER-BUDGET FACETED SILHOUETTE: asset uses only {total_tris:,}/{eff_max_tris:,} tris "
                f"({utilization * 100.0:.1f}% of budget, {unused_tris:,} tris unused) while reference normal "
                f"analysis shows {eff_curved * 100.0:.0f}% curved surfaces and mesh silhouette is coarse "
                f"(max_ring_segs={max_ring}, N_eff={round(min_neff, 1) if min_neff else 'n/a'}) — "
                f"call vflib.detail.compute_dynamic_density_plan(...) to escalate to hero_segs={plan['hero_segs']}, "
                f"roll_rings={plan['roll_rings']}, arc_segs={plan['arc_segs']} (~{plan['target_tris_range'][0]:,}-{plan['target_tris_range'][1]:,} tris)!"
            )
        elif utilization < 0.72:
            warnings.append(
                f"UNDER-UTILIZED CURVED BUDGET: asset uses {total_tris:,}/{eff_max_tris:,} tris "
                f"({utilization * 100.0:.1f}%, {unused_tris:,} tris unused) with ref_curved={eff_curved * 100.0:.0f}% "
                f"and max_ring_segs={max_ring} — consider escalating via vflib.detail.compute_dynamic_density_plan(...) "
                f"to hero_segs={plan['hero_segs']} for smoother silhouette curves."
            )

    # Gate 2 (v2.7): Starved small curved sub-part / blocky hardware while significant budget sits unused
    unused_gate_min = max(300, int(round(0.10 * eff_max_tris)))
    if eff_curved >= 0.40 and unused_tris >= unused_gate_min and not is_low_tier:
        if min_ext_ring is not None and min_ext_ring < 12:
            starved_subpart_faceted = True
            errors.append(
                f"STARVED SUB-PART FACETED SILHOUETTE: smallest smooth exterior circular hardware has only "
                f"min_exterior_ring_segs={min_ext_ring} (< 12 min) while {unused_tris:,}/{eff_max_tris:,} tris "
                f"({100.0 - utilization * 100.0:.1f}%) remain unused (ref_curved={eff_curved * 100.0:.0f}%) — "
                f"reallocate via vflib.detail.allocate_component_budgets / solve_density_plan_closed_loop "
                f"(and clean seated sub-part fallback if host grid caps boss segs) so hero hardware reaches >= 16-20 segs!"
            )
        elif min_ext_ring is not None and min_ext_ring < 16 and utilization < 0.80:
            warnings.append(
                f"UNDER-SEGMENTED HARDWARE SUB-PART: min_exterior_ring_segs={min_ext_ring} (< 16) with "
                f"{unused_tris:,}/{eff_max_tris:,} tris unused ({utilization * 100.0:.1f}% used) — "
                f"upgrade circular hardware via vflib.detail.allocate_component_budgets to >= 16-20 segs."
            )

        if starved_boxy_count > 0 and unused_tris >= int(round(0.15 * eff_max_tris)):
            if utilization < 0.75 and eff_curved >= 0.50:
                starved_subpart_faceted = True
                errors.append(
                    f"STARVED BOXY HARDWARE SUB-PART: found {starved_boxy_count} crisp unbeveled boxy hardware "
                    f"sub-part(s) (<=48 tris, ortho>90%, razor>50%) while {unused_tris:,}/{eff_max_tris:,} tris remain "
                    f"unused on a curved asset (ref_curved={eff_curved * 100.0:.0f}%) — bevel/round strap keepers, "
                    f"buckles, and hardware using unused polygon budget!"
                )
            else:
                warnings.append(
                    f"BOXY HARDWARE SUB-PART HEADROOM: found {starved_boxy_count} unbeveled boxy hardware sub-part(s) "
                    f"with {unused_tris:,} unused tris — consider adding smooth bevels/rounded profiles."
                )

    # Gate 3 (v2.7): Smart under-utilized budget warning ONLY when tangible quality headroom exists
    util_warn_thr = 0.78 if is_ugc_budget else 0.72
    norm_p90_err = ref_sig.get("normal_p90_angular_err_deg")
    has_quality_headroom = (
        (max_ring is not None and max_ring < 44)
        or (min_ext_ring is not None and min_ext_ring < 20)
        or (min_neff is not None and min_neff < 36.0)
        or (starved_boxy_count > 0)
        or (norm_p90_err is not None and float(norm_p90_err) > 35.0)
    )
    if (
        not errors
        and not warnings
        and not is_low_tier
        and eff_curved >= 0.45
        and utilization < util_warn_thr
        and unused_tris >= unused_gate_min
        and has_quality_headroom
    ):
        warnings.append(
            f"UNDER-UTILIZED CURVED BUDGET WITH QUALITY HEADROOM: asset uses {total_tris:,}/{eff_max_tris:,} tris "
            f"({utilization * 100.0:.1f}%, {unused_tris:,} tris unused; max_ring={max_ring}, "
            f"min_ext_ring={min_ext_ring}, N_eff={round(min_neff, 1) if min_neff else 'n/a'}) — "
            f"use vflib.detail.solve_density_plan_closed_loop to invest remaining budget in smoother hardware/curves."
        )

    return {
        "enabled": True,
        "profile": eff_profile,
        "total_tris": int(total_tris),
        "max_tris": int(eff_max_tris),
        "utilization_pct": round(utilization * 100.0, 1),
        "unused_tris": int(unused_tris),
        "ref_curved_frac": round(eff_curved, 4),
        "max_ring_segs": max_ring,
        "min_exterior_ring_segs": min_ext_ring,
        "starved_boxy_subparts": int(starved_boxy_count),
        "min_n_eff": round(min_neff, 2) if min_neff is not None else None,
        "underbudget_faceted": underbudget_faceted,
        "starved_subpart_faceted": starved_subpart_faceted,
        "recommended_plan": plan,
        "errors": errors,
        "warnings": warnings,
    }


def audit_sibling_class_parity(objs) -> list[dict]:
    """Fast (< 5 s) structured per-object forensic table for sibling sweeps.

    Returns a list of dicts with keys:
      `name, tris, islands, nm_edges, ngons, max_ring_segs, min_z, neg_vol_islands, zero_uv_faces, mixed_glass`.
    """
    rows: list[dict] = []
    if bpy is None:
        return rows
    dg = bpy.context.evaluated_depsgraph_get()
    proto_cache: dict[int, dict] = {}
    mixed_glass_names = {msg.split(":", 1)[0].strip() for msg in audit_glass_material_separation(objs)}

    for ob in (objs or []):
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        me = ob.data
        ptr = me.as_pointer()
        s = ob.scale
        unmod = (len(ob.modifiers) == 0) and (s.x > 0 and s.y > 0 and s.z > 0) and (
            abs(s.x - 1.0) < 1e-4 and abs(s.y - 1.0) < 1e-4 and abs(s.z - 1.0) < 1e-4
        )
        if unmod and ptr in proto_cache:
            base = dict(proto_cache[ptr])
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box] if ob.bound_box else []
            base["name"] = ob.name
            base["min_z"] = round(min((float(c.z) for c in corners), default=0.0), 4)
            base["mixed_glass"] = ob.name in mixed_glass_names
            rows.append(base)
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            tris = sum(max(0, len(f.verts) - 2) for f in bm.faces)
            ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
            nm_edges = sum(1 for e in bm.edges if len(e.link_faces) > 2)
            min_z = round(min((float(v.co.z) for v in bm.verts), default=0.0), 4)

            _, isls = _connected_islands_data(bm)
            neg_vol = 0
            for isl in isls:
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                if len(ifaces) < 4:
                    continue
                if not all(len(e.link_faces) == 2 for f in ifaces for e in f.edges):
                    continue
                ref_p = ifaces[0].verts[0].co
                vol = 0.0
                for cf in ifaces:
                    vs = [v.co - ref_p for v in cf.verts]
                    v0 = vs[0]
                    for i in range(1, len(vs) - 1):
                        vol += float(v0.dot(vs[i].cross(vs[i + 1]))) / 6.0
                if vol < -1e-8:
                    neg_vol += 1

            uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
            zero_uv = 0
            if uv_lay is not None:
                for f in bm.faces:
                    uvs = [lp[uv_lay].uv for lp in f.loops]
                    if len(uvs) < 3:
                        continue
                    ua = 0.0
                    for i in range(1, len(uvs) - 1):
                        ua += 0.5 * abs(
                            (uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y)
                            - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y)
                        )
                    if ua < 1e-9:
                        zero_uv += 1

            dm = _compute_mesh_detail_metrics(bm)
            row = {
                "name": ob.name,
                "tris": int(tris),
                "islands": int(len(isls)),
                "nm_edges": int(nm_edges),
                "ngons": int(ngons),
                "max_ring_segs": int(dm.get("max_ring_segs") or 0),
                "min_z": float(min_z),
                "neg_vol_islands": int(neg_vol),
                "zero_uv_faces": int(zero_uv),
                "mixed_glass": ob.name in mixed_glass_names,
            }
            if unmod:
                proto_cache[ptr] = dict(row)
            rows.append(row)
        finally:
            bm.free()

    return rows
