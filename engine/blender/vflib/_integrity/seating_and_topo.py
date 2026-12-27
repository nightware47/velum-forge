"""Assembly mode locks, S0..S6-C hybrid seating, elongated faces, starbursts, rims & cylinder twist audits (`vflib._integrity.seating_and_topo`)."""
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


_TIER1_MONOLITHIC_ARCH_TOKENS = (
    "portalhood", "portal_hood", "portal_frame", "storefront", "threshold",
    "vestibule", "door_frame", "doorframe", "door_l", "door_r", "window_frame",
    "skylight", "wall_vent", "louver_vent", "mullion",
)


_TIER1_MONOLITHIC_WEAPON_TOKENS = (
    "receiver", "upperreceiver", "lowerreceiver", "handguard", "stockadapter",
    "stock_adapter", "buffertube", "buffer_tube", "optic_", "buis_", "foregrip",
    "pistolgrip", "pistol_grip", "suppressor", "flashhider", "flash_hider",
)


_TIER1_MONOLITHIC_GENERIC_TOKENS = ("canopy", "chassis", "housing", "enclosure")


def _is_tier1_hard_monolithic_object(ob) -> tuple[bool, str]:
    """Return `(True, reason)` iff `ob` is hard-locked to `"monolithic"` mode (NEVER overridable
    by `vf_assembly_mode='hybrid'`, protecting all architectural frames/walls/doors/windows/vents,
    weapon receivers/handguards/housings/`vf_monolithic_shell`, and continuous-seam parts).
    """
    if ob is None:
        return True, "none"
    if ob.get("vf_arch_role"):
        return True, f"vf_arch_role={ob.get('vf_arch_role')!r}"
    if bool(ob.get("vf_monolithic_frame")):
        return True, "vf_monolithic_frame=True"
    if bool(ob.get("vf_monolithic_shell")):
        return True, "vf_monolithic_shell=True"
    if (
        bool(ob.get("vf_door_leaf"))
        or bool(ob.get("vf_door_frame"))
        or bool(ob.get("vf_door_role"))
        or bool(ob.get("vf_door_id"))
        or bool(ob.get("vf_window_role"))
        or bool(ob.get("vf_window_id"))
        or bool(ob.get("vf_bay_door"))
        or ob.get("vf_bay_door_id") is not None
        or bool(ob.get("vf_bay_role"))
    ):
        return True, "arch_opening_or_door_tag"
    if str(ob.get("vf_continuous_seam_group") or "").strip():
        return True, f"vf_continuous_seam_group={ob.get('vf_continuous_seam_group')!r}"
    if _is_wall_shell_candidate(ob):
        return True, "wall_shell_candidate"

    low = str(getattr(ob, "name", "") or "").lower()
    if bool(ob.get("vf_is_3d_text")) or bool(ob.get("vf_font_text")):
        return False, ""
    is_ugc_handle = bool(ob.get("vf_ugc_type")) or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
    is_non_struct_prop = (
        str(ob.get("vf_detail_class") or "").strip().lower()
        in ("furniture", "secondary_prop", "merchandise", "decor")
    )

    for tok in _TIER1_MONOLITHIC_ARCH_TOKENS:
        if tok in low:
            return True, f"arch_token:{tok}"
    for tok in _TIER1_MONOLITHIC_WEAPON_TOKENS:
        if tok in low:
            return True, f"weapon_token:{tok}"
    if not is_ugc_handle and not is_non_struct_prop:
        for tok in _TIER1_MONOLITHIC_GENERIC_TOKENS:
            if tok in low:
                return True, f"structural_token:{tok}"
    return False, ""


def resolve_assembly_mode(ob, *, profile: str | None = None) -> str:
    """Single-source-of-truth assembly mode resolver (`"monolithic"` | `"hybrid"`).

    Un-overridable 3-tier precedence:
      1. **Tier 1 (Hard-Locked `"monolithic"`):** ALL architectural roles/frames/walls/doors/windows/
         bay-doors, weapon receivers/handguards/housings/`vf_monolithic_shell`, and
         `vf_continuous_seam_group` meshes ALWAYS resolve to `"monolithic"` even if a caller
         erroneously stamps `vf_assembly_mode="hybrid"`.
      2. **Tier 2 (`"hybrid"`):** Explicit `vf_assembly_mode="hybrid"` OR `vf_ugc_type` OR
         `vf_asset_set=="ugc_handle"` OR `profile=="roblox-ugc"` (unless explicitly set to `"monolithic"`).
      3. **Tier 3 (Safe Default):** Untagged meshes default strictly to `"monolithic"`
         (`cross_island_bvh == 0`, 100% backward-compatible).
    """
    if ob is None:
        return "monolithic"
    is_locked, _reason = _is_tier1_hard_monolithic_object(ob)
    if is_locked:
        return "monolithic"
    explicit = str(ob.get("vf_assembly_mode") or "").strip().lower()
    if explicit == "monolithic":
        return "monolithic"
    if explicit == "hybrid":
        return "hybrid"
    if (
        bool(ob.get("vf_ugc_type"))
        or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        or str(profile or "").strip().lower() == "roblox-ugc"
    ):
        return "hybrid"
    return "monolithic"


def audit_assembly_mode_conflicts(objs, *, profile: str | None = None) -> list[str]:
    """Emit QA warnings when a Tier-1 monolithic architectural/weapon object carries a contradictory
    `vf_assembly_mode='hybrid'` tag (which is strictly ignored by `resolve_assembly_mode`)."""
    warnings: list[str] = []
    for ob in (objs or ()):
        if ob is None or getattr(ob, "type", None) != "MESH":
            continue
        if str(ob.get("vf_assembly_mode") or "").strip().lower() != "hybrid":
            continue
        is_locked, reason = _is_tier1_hard_monolithic_object(ob)
        if is_locked:
            warnings.append(
                f"'{ob.name}': contradictory vf_assembly_mode='hybrid' ignored — object is Tier-1 "
                f"hard-locked 'monolithic' ({reason})"
            )
    return warnings


def classify_intra_mesh_island_seating(
    *,
    is_watertight_outward: bool,
    vol_sub: float,
    vol_host: float,
    min_dim_sub_m: float,
    f_ortho_sub: float,
    r_razor_sub: float,
    genus_sub: int,
    subpart_role_code: int,
    max_penetration_m: float,
    t_stack_local_m: float,
    t_sub_normal_m: float,
    out_components: int,
    buried_area_frac: float,
    max_wedge_gap_m: float,
    max_obj_dim_m: float = 0.35,
    max_wedge_gap_limit_m: float = 0.0008,
    max_direct_host_pen_m: float | None = None,
    max_back_cantilever_gap_m: float = 0.0,
    max_back_cantilever_limit_m: float = 0.0008,
    max_collar_gap_m: float = 0.0,
    max_collar_gap_limit_m: float = 0.0012,
) -> list[str]:
    """Pure-Python 6-gate seating classifier (S1-S6 + S6-B/C anti-floating) distinguishing CLEAN
    intentional hybrid assembly seating (`[]`) from BAD intra-mesh clipping, box-stacking,
    through-wall poke-through, buried junk, flared wedge gaps, or cantilevered floating hardware
    (non-empty list of violation reason tags).

    Gates:
      - S1: Watertight outward closed solids (`bd==0, nm==0, ngons==0, vol>0, 0 folded caps`).
      - S2: Anti-box-stacking role asymmetry (rejects equal-scale stacked planks/boxes even when beveled!).
      - S3: Shallow scale-aware penetration depth `<= min(d_cap, 0.48 * t_stack_local, 0.50 * t_sub_normal)`
            checked against BOTH combined host_stack AND direct primary host (prevents thin intermediate
            layers from masking deep wall stabbing!).
      - S4: Topological exterior-component theorem (`connected_components(V_sub^out) == 1` against
            `host_stack(sub)` — catches ANY through-wall inner-cavity poke-through while allowing
            genus-1 wrap-around keepers and 3-layer `band -> strap -> button` stacks!).
      - S5: Anti-swallowed-junk buried surface fraction (`<= 0.65`).
      - S6: Zero flared wedge air gap (`<= 0.80 mm`), zero cantilevered floating back-face gap
            (`S6-B <= 0.80 mm` across ALL exposed host-facing faces — catches buttons hovering off a
            band behind a narrow strap!), and tight wrap-around collar fit (`S6-C <= 1.20 mm`).
    """
    reasons: list[str] = []

    # S1: Both sub-part & host must be closed outward-normal manifolds
    if not is_watertight_outward:
        reasons.append("S1_not_watertight_outward")

    # S2: Anti-box-stacking & role asymmetry
    v_sub = max(0.0, float(vol_sub))
    v_host = max(1e-12, float(vol_host))
    vol_ratio = v_sub / v_host
    is_sharp_cube = (int(genus_sub) == 0 and float(f_ortho_sub) >= 0.95 and float(r_razor_sub) >= 0.85)
    d_cap = 0.0022 if float(max_obj_dim_m) <= 0.75 else 0.0030
    if is_sharp_cube:
        reasons.append("S2_sharp_box_stacking")
    else:
        small_ratio_ok = (vol_ratio <= 0.45)
        thin_wrap_ok = (
            float(min_dim_sub_m) <= 0.025
            and vol_ratio <= 0.55
            and (
                float(f_ortho_sub) < 0.80
                or int(genus_sub) >= 1
                or (int(subpart_role_code) in (1, 2, 3) and float(max_penetration_m) <= d_cap)
            )
        )
        if not (small_ratio_ok or thin_wrap_ok):
            reasons.append(f"S2_equal_scale_stacking(vol_ratio={vol_ratio:.2f}, f_ortho={float(f_ortho_sub):.2f})")

    # S3: Shallow scale-aware penetration depth against contiguous backed host stack AND direct primary host
    t_stack = max(0.0005, float(t_stack_local_m))
    t_sub_n = max(0.0005, float(t_sub_normal_m))
    eff_pen = max(float(max_penetration_m), float(max_direct_host_pen_m or 0.0))
    eff_pen_limit = min(d_cap, 0.42 * t_stack, 0.50 * t_sub_n)
    if eff_pen > eff_pen_limit + 1e-6:
        reasons.append(
            f"S3_deep_penetration({eff_pen * 1000.0:.2f}mm > {eff_pen_limit * 1000.0:.2f}mm "
            f"[stack={t_stack * 1000.0:.2f}mm, sub={t_sub_n * 1000.0:.2f}mm])"
        )

    # S4: Topological exterior-component theorem (0 cavity poke-through, not 100% swallowed)
    if int(out_components) == 0:
        reasons.append("S4_fully_buried_inside_host")
    elif int(out_components) != 1:
        reasons.append(f"S4_through_wall_poke_through(out_components={int(out_components)} != 1)")

    # S5: Anti-swallowed-junk buried area fraction
    if float(buried_area_frac) > 0.65:
        reasons.append(f"S5_excessive_buried_area({float(buried_area_frac) * 100.0:.0f}% > 65%)")

    # S6-A: Flared wedge air-gap along exposed host-facing seam faces
    if float(max_wedge_gap_m) > float(max_wedge_gap_limit_m):
        reasons.append(
            f"S6_flared_wedge_gap({float(max_wedge_gap_m) * 1000.0:.2f}mm > {float(max_wedge_gap_limit_m) * 1000.0:.2f}mm)"
        )

    # S6-B: Exposed host-facing floating/cantilever back-face gap (e.g. button hovering above band off a narrow strap!)
    if float(max_back_cantilever_gap_m) > float(max_back_cantilever_limit_m):
        reasons.append(
            f"S6_floating_cantilever_back_gap({float(max_back_cantilever_gap_m) * 1000.0:.2f}mm > "
            f"{float(max_back_cantilever_limit_m) * 1000.0:.2f}mm)"
        )

    # S6-C: Loose wrap-around collar/keeper air gap around wrapped strap/host
    if float(max_collar_gap_m) > float(max_collar_gap_limit_m):
        reasons.append(
            f"S6_loose_collar_gap({float(max_collar_gap_m) * 1000.0:.2f}mm > "
            f"{float(max_collar_gap_limit_m) * 1000.0:.2f}mm)"
        )

    return reasons


def _island_seating_metrics(bm, isl: dict, role_lay=None) -> dict:
    """Compute closedness, signed volume, Euler genus, OBB boxiness, razor ratio, and face subpart role."""
    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
    if not ifaces:
        return {
            "closed": False, "vol": 0.0, "genus": 0, "f_ortho": 0.0,
            "r_razor": 0.0, "role_code": 0, "area": 0.0,
        }
    edge_set = {}
    is_closed = True
    has_ngon = False
    area_tot = 0.0
    for f in ifaces:
        if len(f.verts) > 4:
            has_ngon = True
        area_tot += max(0.0, float(f.calc_area()))
        for e in f.edges:
            edge_set[e.index] = e
            if len(e.link_faces) != 2:
                is_closed = False

    ref_p = ifaces[0].verts[0].co
    vol = 0.0
    for f in ifaces:
        vs = [v.co - ref_p for v in f.verts]
        v0 = vs[0]
        for k in range(1, len(vs) - 1):
            vol += float(v0.dot(vs[k].cross(vs[k + 1]))) / 6.0

    n_v = len(isl["verts"])
    n_e = len(edge_set)
    n_f = len(ifaces)
    euler_chi = n_v - n_e + n_f
    genus = max(0, (2 - euler_chi) // 2) if is_closed else 0

    # Orthogonal area fraction (f_ortho) & razor-edge ratio (r_razor)
    valid_fs = [f for f in ifaces if f.normal.length > 0.5]
    f_ortho = 0.0
    if valid_fs and area_tot > 1e-10:
        areas = [max(0.0, float(f.calc_area())) for f in valid_fs]
        best_f = max(range(len(valid_fs)), key=lambda k: areas[k])
        e1 = valid_fs[best_f].normal.normalized()
        cos3 = math.cos(math.radians(3.0))
        perp = [valid_fs[k].normal.normalized() for k in range(len(valid_fs)) if abs(float(valid_fs[k].normal.dot(e1))) < 0.25]
        if perp:
            e2 = (perp[0] - e1 * float(perp[0].dot(e1))).normalized()
            e3 = e1.cross(e2).normalized()
            ortho_a = sum(
                areas[k] for k in range(len(valid_fs))
                if max(abs(float(valid_fs[k].normal.dot(e1))), abs(float(valid_fs[k].normal.dot(e2))), abs(float(valid_fs[k].normal.dot(e3)))) >= cos3
            )
        else:
            ortho_a = sum(areas[k] for k in range(len(valid_fs)) if abs(float(valid_fs[k].normal.dot(e1))) >= cos3)
        f_ortho = ortho_a / area_tot

    len_gt1 = 0.0
    len_gt65 = 0.0
    for e in edge_set.values():
        if len(e.link_faces) != 2:
            continue
        th = _edge_dihedral_deg(e)
        el = float(e.calc_length())
        if th > 1.0:
            len_gt1 += el
        if th > 65.0:
            len_gt65 += el
    r_razor = (len_gt65 / len_gt1) if len_gt1 > 1e-9 else 0.0

    role_code = 0
    if role_lay is not None:
        role_counts: dict[int, int] = {}
        for f in ifaces:
            rc = int(f[role_lay])
            if rc > 0:
                role_counts[rc] = role_counts.get(rc, 0) + 1
        if role_counts:
            role_code = max(role_counts.items(), key=lambda kv: kv[1])[0]

    return {
        "closed": bool(is_closed and not has_ngon and vol > 1e-12),
        "vol": float(vol),
        "genus": int(genus),
        "f_ortho": float(f_ortho),
        "r_razor": float(r_razor),
        "role_code": int(role_code),
        "area": float(area_tot),
    }


def _evaluate_hybrid_island_seating(
    bm,
    isls: list[dict],
    cross_pairs: set[tuple[int, int]],
    max_obj_dim: float,
    *,
    ob=None,
) -> list[str]:
    """Evaluate all overlapping cross-island pairs in a `'hybrid'` assembly object against Gates S1-S6.

    Supports 3-layer stacked assemblies (`band -> strap -> button` / `keeper`):
    - Groups overlapping islands into directed `sub -> host_stack(sub)` relationships (smaller volume
      seated onto union of overlapping larger islands + contiguous backed host layers within `<= 0.5 mm`).
    - Runs S1..S6 via `classify_intra_mesh_island_seating`, returning violation strings for any failing sub-part.
    """
    role_lay = bm.faces.layers.int.get("vf_subpart_role")
    n_isl = len(isls)
    meta = [_island_seating_metrics(bm, isl, role_lay=role_lay) for isl in isls]
    isl_bvhs = [_bvh_from_island(bm, isl["faces"]) for isl in isls]

    # Build adjacency of overlapping island pairs
    ov_adj: dict[int, set[int]] = {i: set() for i in range(n_isl)}
    for ia, ib in cross_pairs:
        ov_adj[ia].add(ib)
        ov_adj[ib].add(ia)

    # Identify each sub-part island: smaller volume than at least one overlapping sibling
    # (For equal-volume pairs `vol_a == vol_b`, treat higher index as sub so S2 catches equal-scale box-stacking!)
    sub_to_hosts: dict[int, set[int]] = {}
    for ia, ib in sorted(cross_pairs):
        va, vb = meta[ia]["vol"], meta[ib]["vol"]
        if va < vb or (abs(va - vb) <= 1e-12 and ia > ib):
            sub_i, host_i = ia, ib
        else:
            sub_i, host_i = ib, ia
        sub_to_hosts.setdefault(sub_i, set()).add(host_i)

    def _expand_host_stack(sub_i: int, direct_hosts: set[int]) -> set[int]:
        """Include direct larger hosts PLUS any larger contiguous backing islands within <= 0.5 mm
        (handles 3-layer `band -> strap -> button` stacks!)."""
        stack_ids = set(direct_hosts)
        queue = list(direct_hosts)
        while queue:
            hi = queue.pop()
            h_isl = isls[hi]
            h_bvh = isl_bvhs[hi]
            if h_bvh is None:
                continue
            for cand in range(n_isl):
                if cand == sub_i or cand in stack_ids:
                    continue
                if meta[cand]["vol"] <= meta[sub_i]["vol"]:
                    continue
                c_isl = isls[cand]
                if not _aabb_overlap(h_isl["lo"], h_isl["hi"], c_isl["lo"], c_isl["hi"], margin=0.0006):
                    continue
                c_bvh = isl_bvhs[cand]
                if c_bvh is None:
                    continue
                if h_bvh.overlap(c_bvh):
                    stack_ids.add(cand)
                    queue.append(cand)
                else:
                    # Check <= 0.5 mm surface backing
                    h_pts = [bm.verts[vi].co for vi in h_isl["verts"]]
                    step_h = max(1, len(h_pts) // 40)
                    for hp in h_pts[::step_h]:
                        _loc, _nrm, _idx, d_c = c_bvh.find_nearest(hp, 0.00055)
                        if d_c is not None and d_c <= 0.0005:
                            stack_ids.add(cand)
                            queue.append(cand)
                            break
        return stack_ids

    seating_issues: list[str] = []
    for sub_i, direct_hosts in sorted(sub_to_hosts.items()):
        host_ids = _expand_host_stack(sub_i, direct_hosts)
        sub_isl = isls[sub_i]
        sub_m = meta[sub_i]
        # Primary host volume = sum of host_stack volumes; max single direct host volume for ratio
        host_vol_sum = sum(meta[hi]["vol"] for hi in host_ids)
        all_watertight = sub_m["closed"] and all(meta[hi]["closed"] for hi in host_ids)

        host_bvhs = [(hi, isl_bvhs[hi]) for hi in host_ids if isl_bvhs[hi] is not None]
        if not host_bvhs:
            continue

        def _inside_host_stack(pt: Vector) -> bool:
            for hi, hb in host_bvhs:
                h_lo, h_hi = isls[hi]["lo"], isls[hi]["hi"]
                if (
                    h_lo.x - 1e-4 <= pt.x <= h_hi.x + 1e-4
                    and h_lo.y - 1e-4 <= pt.y <= h_hi.y + 1e-4
                    and h_lo.z - 1e-4 <= pt.z <= h_hi.z + 1e-4
                ):
                    if _is_point_strictly_inside_bvh(pt, hb):
                        return True
            return False

        def _min_dist_host_stack(pt: Vector) -> tuple[float | None, Vector | None]:
            best_d = None
            best_n = None
            for _hi, hb in host_bvhs:
                loc, nrm, _idx, d = hb.find_nearest(pt)
                if d is not None and (best_d is None or d < best_d):
                    best_d = float(d)
                    best_n = nrm.copy() if nrm is not None else None
            return best_d, best_n

        # Build union BVH of host_stack for ray-casting local contiguous thickness & wedge gaps
        stack_faces = [fi for hi in host_ids for fi in isls[hi]["faces"]]
        bvh_stack = _bvh_from_island(bm, stack_faces)
        if bvh_stack is None:
            continue

        # Sample verts, edge midpoints, and face centers of sub_i for S3 (penetration) & S4 (exterior components)
        sub_vset = set(sub_isl["verts"])
        sub_faces = [bm.faces[fi] for fi in sub_isl["faces"] if 0 <= fi < len(bm.faces)]

        v_out_ids: set[int] = set()
        inside_pts: list[tuple[Vector, float, Vector | None]] = []
        for vi in sub_isl["verts"]:
            co = bm.verts[vi].co
            if _inside_host_stack(co):
                d_s, n_s = _min_dist_host_stack(co)
                if d_s is not None:
                    inside_pts.append((co, d_s, n_s))
            else:
                d_s, _ = _min_dist_host_stack(co)
                if d_s is None or d_s > 0.00015:
                    v_out_ids.add(vi)

        # Also sample face centers and edge midpoints for penetration accuracy
        seen_e_s: set[int] = set()
        for f in sub_faces:
            fc = f.calc_center_median()
            if _inside_host_stack(fc):
                d_s, n_s = _min_dist_host_stack(fc)
                if d_s is not None:
                    inside_pts.append((fc, d_s, n_s))
            for e in f.edges:
                if e.index in seen_e_s:
                    continue
                seen_e_s.add(e.index)
                em = 0.5 * (e.verts[0].co + e.verts[1].co)
                if _inside_host_stack(em):
                    d_s, n_s = _min_dist_host_stack(em)
                    if d_s is not None:
                        inside_pts.append((em, d_s, n_s))

        # S4: Connected components of induced subgraph V_sub^out, severing any edge that pierces through host_stack
        #     (guarantees 100% poke-through detection even for coarse 1-segment pins with zero interior vertices!)
        def _edge_pierces_host_stack(p0: Vector, p1: Vector) -> bool:
            dv = p1 - p0
            elen = float(dv.length)
            if elen <= 2e-4:
                return False
            if _inside_host_stack(0.5 * (p0 + p1)):
                return True
            ed = dv / elen
            for _hi, hbvh in host_bvhs:
                loc_h, _nh, _ih, dh = hbvh.ray_cast(p0 + ed * 1e-4, ed, elen - 2e-4)
                if loc_h is not None and dh is not None and dh < elen - 2e-4:
                    probe = loc_h + ed * min(2e-4, 0.5 * max(0.0, elen - dh))
                    if _inside_host_stack(probe):
                        return True
            return False

        if not v_out_ids:
            out_components = 0
        else:
            seen_out: set[int] = set()
            out_components = 0
            for sv_i in v_out_ids:
                if sv_i in seen_out:
                    continue
                out_components += 1
                st = [sv_i]
                seen_out.add(sv_i)
                while st:
                    cur_i = st.pop()
                    cur_v = bm.verts[cur_i]
                    for e in cur_v.link_edges:
                        ov_v = e.other_vert(cur_v)
                        ov_i = ov_v.index
                        if ov_i in v_out_ids and ov_i not in seen_out:
                            if not _edge_pierces_host_stack(cur_v.co, ov_v.co):
                                seen_out.add(ov_i)
                                st.append(ov_i)

        # S3: Max penetration depth, local contiguous stack thickness t_stack_local, and t_sub_normal.
        #     Compute PER-POINT local outward surface normal `_ray_dir` (handles curved 150-deg straps &
        #     genus-1 wrap-around keepers!) while checking BOTH entry and exit along `_ray_dir` so ANY
        #     penetration past 50% of a thin hollow wall (51%..99.9% where undirected `find_nearest` flips
        #     to the inner cavity wall!) is accurately measured from the true outer entry face!
        out_centroid = (
            sum((bm.verts[vi].co for vi in v_out_ids), Vector((0.0, 0.0, 0.0))) / float(len(v_out_ids))
            if v_out_ids
            else sub_isl["center"]
        )
        in_centroid = (
            sum((p[0] for p in inside_pts), Vector((0.0, 0.0, 0.0))) / float(len(inside_pts))
            if inside_pts
            else sub_isl["center"]
        )
        dv_out = out_centroid - in_centroid
        n_seat = dv_out.normalized() if dv_out.length > 1e-6 else None
        if n_seat is None:
            h_ctr = sum((isls[hi]["center"] for hi in direct_hosts), Vector((0.0, 0.0, 0.0))) / max(1, len(direct_hosts))
            dv_c = sub_isl["center"] - h_ctr
            n_seat = dv_c.normalized() if dv_c.length > 1e-6 else Vector((0.0, 1.0, 0.0))

        # Per-point local outward direction `out_dir(qp)` from `qp` toward the NEAREST exterior vertex of sub_i!
        # Works identically for planar medallions, 150-deg curved straps, and genus-1 wrap-around keepers.
        out_v_cos = [bm.verts[vi].co for vi in v_out_ids]
        sub_projs = [float(bm.verts[vi].co.dot(n_seat)) for vi in sub_isl["verts"]]
        t_sub_normal = max(0.0005, max(sub_projs) - min(sub_projs)) if sub_projs else 0.005

        max_pen = max((d_in for _pt, d_in, _n in inside_pts), default=0.0)
        t_stack_samples: list[float] = []
        t_sub_local_samples: list[float] = []
        probe_items: list[tuple[Vector, float, Vector | None]] = []
        if inside_pts:
            deepest_along_n = min(inside_pts, key=lambda item: float(item[0].dot(n_seat)))
            deepest_undir = max(inside_pts, key=lambda item: item[1])
            probe_items.append(deepest_along_n)
            if (deepest_undir[0] - deepest_along_n[0]).length > 1e-5:
                probe_items.append(deepest_undir)
            if len(inside_pts) > 2:
                stride_p = max(1, len(inside_pts) // 24)
                probe_items.extend(inside_pts[::stride_p][:24])

        for qp, d_undir, n_nearest in probe_items:
            if qp is None:
                continue
            # Local direction pointing strictly OUTWARD toward the nearest exposed part of sub_i
            local_out_dir = n_seat
            if out_v_cos:
                near_out = min(out_v_cos, key=lambda oc: (oc - qp).length_squared)
                dv_loc = near_out - qp
                if dv_loc.length > 1e-6:
                    local_out_dir = dv_loc.normalized()
            # Choose the local wall normal `_ray_dir` (parallel to `n_nearest`, oriented toward `local_out_dir`!):
            # - Shallow (<50% wall): `n_nearest` is already the OUTER entry wall (`n_nearest . local_out_dir > 0`)
            #   -> true entry depth IS `d_undir` (NEVER ray-cast sideways along a top/bottom cap face into a 65mm wall!).
            # - Deep (>50% wall): `n_nearest` is the INNER cavity wall (`n_nearest . local_out_dir < 0`),
            #   so flipping `-n_nearest` shoots straight across the thin wall back to the OUTER entry face!
            if n_nearest is not None and n_nearest.length > 0.5:
                n_near_u = n_nearest.normalized()
                if float(n_near_u.dot(local_out_dir)) < -0.25:
                    _ray_dir = -n_near_u
                    is_flipped_deep = True
                else:
                    _ray_dir = n_near_u
                    is_flipped_deep = False
            else:
                _ray_dir = local_out_dir
                is_flipped_deep = False

            # Find the host wall boundary IMMEDIATELY ahead of `qp` along `+_ray_dir` and behind along `-_ray_dir`
            loc_up, n_up, _iu, d_up = bvh_stack.ray_cast(qp + _ray_dir * 1e-5, _ray_dir, 0.25)
            loc_dn, n_dn, _id, d_dn = bvh_stack.ray_cast(qp - _ray_dir * 1e-5, -_ray_dir, 0.25)

            if loc_up is not None and d_up is not None:
                wall_entry_d = float(d_up)
                wall_exit_d = float(d_dn) if (loc_dn is not None and d_dn is not None) else 0.0
                if loc_dn is not None and d_dn is not None:
                    # Bridge contiguous backed solid layers behind `qp` (<= 0.5 mm gap, e.g. strap backed by band)
                    cur_dn = loc_dn - _ray_dir * 1e-4
                    for _ in range(6):
                        loc_g, _, _, d_g = bvh_stack.ray_cast(cur_dn, -_ray_dir, 0.00055)
                        if loc_g is None or d_g is None or d_g > 0.0005:
                            break
                        loc_x2, _, _, d_x2 = bvh_stack.ray_cast(loc_g - _ray_dir * 1e-4, -_ray_dir, 0.25)
                        if loc_x2 is None:
                            break
                        wall_exit_d = float((qp - loc_x2).dot(_ray_dir))
                        cur_dn = loc_x2 - _ray_dir * 1e-4
                t_s = wall_entry_d + wall_exit_d
                # Only accept `t_s` and directional penetration when the entry face genuinely matches `+_ray_dir`
                # (prevents sideways cap normals from shooting 65mm down a cylinder height!)
                if t_s > 0.0004 and n_up is not None and float(n_up.dot(_ray_dir)) > 0.35:
                    # If `qp` is shallow (`not is_flipped_deep`), `wall_entry_d` must stay close to `d_undir`
                    # (if `wall_entry_d` is wildly larger than `d_undir`, `qp` was actually near a side cap!)
                    if is_flipped_deep:
                        t_stack_samples.append(t_s)
                        if wall_entry_d > max_pen:
                            max_pen = wall_entry_d
                    elif wall_entry_d <= d_undir * 1.35 + 0.0005:
                        t_stack_samples.append(t_s)
                        if wall_entry_d > max_pen:
                            max_pen = wall_entry_d
                    # Local sub-part thickness along `_ray_dir`
                    sp_loc = [float(bm.verts[vi].co.dot(_ray_dir)) for vi in sub_isl["verts"]]
                    if sp_loc:
                        t_sub_local_samples.append(max(0.0005, max(sp_loc) - min(sp_loc)))

        if t_sub_local_samples:
            t_sub_normal = min(t_sub_normal, min(t_sub_local_samples))

        if t_stack_samples:
            t_stack_local = max(t_stack_samples)
        else:
            # Conservative fallback: smallest host dimension along n_seat
            h_dims = [isls[hi]["dims"] for hi in host_ids]
            t_stack_local = max(0.001, max(min(d.x, d.y, d.z) for d in h_dims))

        # Fix S3 multi-layer depth masking: ALSO measure direct penetration into each direct host
        # individually (so an intermediate strap's back wall NEVER masks a 4 mm keeper stabbing into the band!).
        max_direct_host_pen = 0.0
        for hi in direct_hosts:
            hb_dir = isl_bvhs[hi]
            if hb_dir is None:
                continue
            for pt_in, _d_in_s, _n_in_s in inside_pts:
                if _is_point_strictly_inside_bvh(pt_in, hb_dir):
                    _lh_d, _nh_d, _ih_d, d_dir = hb_dir.find_nearest(pt_in)
                    if d_dir is not None and float(d_dir) > max_direct_host_pen:
                        max_direct_host_pen = float(d_dir)

        # S5: Buried surface area fraction of sub_i inside host_stack
        buried_area = 0.0
        total_sub_area = max(1e-12, sub_m["area"])
        for f in sub_faces:
            fa = max(0.0, float(f.calc_area()))
            if fa <= 1e-12:
                continue
            if _inside_host_stack(f.calc_center_median()):
                buried_area += fa
        buried_area_frac = buried_area / total_sub_area

        # S6-A: Flared wedge air-gap along exposed host-facing seam faces of sub_i
        # S6-B: Island-wide cantilevered/floating back-face gap (catches buttons hovering 2-7 mm off a band
        #       behind a narrower strap even when 0 single faces touch both surfaces!)
        # S6-C: Wrap-around collar/keeper inner fit check (catches loose 2-5 mm floating keeper loops!)
        max_wedge_gap = 0.0
        max_back_cantilever_gap = 0.0
        max_collar_gap = 0.0
        wedge_floor = 0.0008
        wedge_ceil = 0.015
        touch_eps = 0.00025
        if sub_m["genus"] == 0 and sub_m["role_code"] != 2:
            cantilever_hits: list[tuple[float, float]] = []
            for f in sub_faces:
                fa_f = float(f.calc_area())
                if f.normal.length < 0.5 or fa_f < 1e-8:
                    continue
                fc = f.calc_center_median()
                if _inside_host_stack(fc):
                    continue
                fn = f.normal.normalized()
                # S6-B: Check if this exposed host-facing back face hovers > 0.80 mm directly opposite host_stack
                if fa_f >= 1e-7:
                    loc_near, _nn_near, _in_near, d_near = bvh_stack.find_nearest(fc, wedge_ceil + 0.002)
                    if loc_near is not None and d_near is not None and d_near > wedge_floor:
                        to_host = loc_near - fc
                        if to_host.length > 1e-6:
                            to_host_u = to_host.normalized()
                            if float(fn.dot(-n_seat)) > 0.30 or float(fn.dot(to_host_u)) > 0.55:
                                loc_c, n_c, _ic, d_c = bvh_stack.ray_cast(fc + fn * 1e-4, fn, wedge_ceil)
                                if (
                                    loc_c is not None
                                    and n_c is not None
                                    and d_c is not None
                                    and wedge_floor < float(d_c) <= wedge_ceil
                                    and float(n_c.dot(fn)) < -0.55
                                ):
                                    cantilever_hits.append((float(d_c), fa_f))

                f_pts = [v.co for v in f.verts]
                touch_locs: list[Vector] = []
                gap_cands: list[Vector] = []
                for p in f_pts:
                    if _inside_host_stack(p):
                        loc_t, _, _, _ = bvh_stack.find_nearest(p)
                        if loc_t is not None:
                            touch_locs.append(loc_t)
                        continue
                    loc_n, _nn, _in, d_n = bvh_stack.find_nearest(p, wedge_ceil + 0.002)
                    if loc_n is None or d_n is None:
                        continue
                    if d_n <= touch_eps:
                        touch_locs.append(loc_n)
                    elif wedge_floor < d_n <= wedge_ceil:
                        gap_cands.append(p)
                if not (touch_locs and gap_cands):
                    continue
                for p in gap_cands:
                    loc_r, n_hit, _ir, d_ray = bvh_stack.ray_cast(p + fn * 1e-4, fn, wedge_ceil)
                    if loc_r is not None and n_hit is not None and d_ray is not None:
                        if wedge_floor < d_ray <= wedge_ceil and float(n_hit.dot(fn)) < -0.90:
                            if any(abs(float((loc_r - tl).dot(n_hit))) <= 0.0008 for tl in touch_locs):
                                if d_ray > max_wedge_gap:
                                    max_wedge_gap = float(d_ray)
            if cantilever_hits:
                cant_area = sum(a for _d, a in cantilever_hits)
                if len(cantilever_hits) >= 2 or cant_area >= 0.015 * total_sub_area:
                    max_back_cantilever_gap = max(d for d, _a in cantilever_hits)
        else:
            # S6-C: Genus >= 1 / wrapped_collar inner-ring tightness check against wrapped host_stack
            collar_hits: list[tuple[float, float]] = []
            for f in sub_faces:
                fa_f = float(f.calc_area())
                if f.normal.length < 0.5 or fa_f < 1e-7:
                    continue
                fc = f.calc_center_median()
                if _inside_host_stack(fc):
                    continue
                fn = f.normal.normalized()
                loc_near, _nn_near, _in_near, d_near = bvh_stack.find_nearest(fc, wedge_ceil + 0.002)
                if loc_near is not None and d_near is not None and d_near > 0.0012:
                    to_host = loc_near - fc
                    if to_host.length > 1e-6 and float(fn.dot(to_host.normalized())) > 0.65:
                        loc_c, n_c, _ic, d_c = bvh_stack.ray_cast(fc + fn * 1e-4, fn, wedge_ceil)
                        if (
                            loc_c is not None
                            and n_c is not None
                            and d_c is not None
                            and 0.0012 < float(d_c) <= wedge_ceil
                            and float(n_c.dot(fn)) < -0.65
                        ):
                            collar_hits.append((float(d_c), fa_f))
            if collar_hits and (len(collar_hits) >= 3 or sum(a for _d, a in collar_hits) >= 0.03 * total_sub_area):
                max_collar_gap = max(d for d, _a in collar_hits)

        sd = sub_isl["dims"]
        min_dim_sub = min(float(sd.x), float(sd.y), float(sd.z))
        fail_reasons = classify_intra_mesh_island_seating(
            is_watertight_outward=all_watertight,
            vol_sub=sub_m["vol"],
            vol_host=host_vol_sum,
            min_dim_sub_m=min_dim_sub,
            f_ortho_sub=sub_m["f_ortho"],
            r_razor_sub=sub_m["r_razor"],
            genus_sub=sub_m["genus"],
            subpart_role_code=sub_m["role_code"],
            max_penetration_m=max_pen,
            t_stack_local_m=t_stack_local,
            t_sub_normal_m=t_sub_normal,
            out_components=out_components,
            buried_area_frac=buried_area_frac,
            max_wedge_gap_m=max_wedge_gap,
            max_obj_dim_m=max_obj_dim,
            max_direct_host_pen_m=max_direct_host_pen,
            max_back_cantilever_gap_m=max_back_cantilever_gap,
            max_collar_gap_m=max_collar_gap,
        )
        if fail_reasons:
            sub_faces = [bm.faces[fi] for fi in sub_isl["faces"] if 0 <= fi < len(bm.faces)]
            host_faces = [
                bm.faces[fi]
                for hi in sorted(host_ids)
                for fi in isls[hi]["faces"]
                if 0 <= fi < len(bm.faces)
            ]
            sz_id, sz_lbl = dominant_zone_for_faces(ob, bm, sub_faces)
            hz_id, hz_lbl = dominant_zone_for_faces(ob, bm, host_faces)
            z_pair = f"{sz_lbl}->{hz_lbl}" if sz_lbl != hz_lbl else sz_lbl
            cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(sub_faces)
            detail_txt = (
                f"hybrid seated sub-part isl {sub_i} -> host {sorted(host_ids)} failed "
                + ", ".join(fail_reasons)
            )
            seating_issues.append(detail_txt + format_zone_tag(z_pair, cen_mm))
            emit_diagnostic(
                audit="intra-mesh-clipping-audit",
                severity="error",
                obj_name=str(getattr(ob, "name", "") or "Mesh"),
                zone=z_pair,
                zone_ids=[z for z in (sz_id, hz_id) if z > 0],
                count=1,
                centroid_mm=cen_mm,
                bbox_mm=bbox_mm,
                detail=detail_txt,
            )

    # S0: Also catch completely disconnected / floating secondary islands (`0` overlaps!) inside a hybrid mesh!
    prim_i = max(range(n_isl), key=lambda k: meta[k]["vol"])
    for sub_i in range(n_isl):
        if sub_i == prim_i or sub_i in sub_to_hosts:
            continue
        sub_isl = isls[sub_i]
        sub_m = meta[sub_i]
        larger_ids = [k for k in range(n_isl) if k != sub_i and meta[k]["vol"] > sub_m["vol"] and isl_bvhs[k] is not None]
        if not larger_ids:
            continue
        d_min_sep = float("inf")
        for vi in sub_isl["verts"]:
            p = bm.verts[vi].co
            for li in larger_ids:
                _loc, _nrm, _idx, d_l = isl_bvhs[li].find_nearest(p)
                if d_l is not None and float(d_l) < d_min_sep:
                    d_min_sep = float(d_l)
        if d_min_sep > 0.00025:
            sub_faces = [bm.faces[fi] for fi in sub_isl["faces"] if 0 <= fi < len(bm.faces)]
            sz_id, sz_lbl = dominant_zone_for_faces(ob, bm, sub_faces)
            cen_mm, bbox_mm = faces_world_centroid_and_bbox_mm(sub_faces)
            detail_txt = (
                f"hybrid disconnected sub-part isl {sub_i} failed S0_floating_disconnected_island({d_min_sep * 1000.0:.2f}mm > 0.25mm)"
            )
            seating_issues.append(detail_txt + format_zone_tag(sz_lbl, cen_mm))
            emit_diagnostic(
                audit="intra-mesh-clipping-audit",
                severity="error",
                obj_name=str(getattr(ob, "name", "") or "Mesh"),
                zone=sz_lbl,
                zone_ids=[sz_id] if sz_id > 0 else [],
                count=1,
                centroid_mm=cen_mm,
                bbox_mm=bbox_mm,
                detail=detail_txt,
            )
    return seating_issues


def audit_intra_mesh_clipping(
    objs,
    *,
    max_bvh_overlaps: int = 0,
    check_open_boundaries: bool = True,
    check_folded_caps: bool = True,
    profile: str | None = None,
    is_building_scene: bool = False,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL non-glass/non-organic meshes, ALL genres, ALL scales)
    rejecting:
      (a) SAME-ISLAND non-adjacent BVH self-intersections (`0` tolerance across ALL genres & modes!),
      (b) CROSS-ISLAND overlaps:
          - On `'monolithic'` objects (ALL arch/buildings/frames/doors/windows/vents, weapon receivers/
            handguards/housings/`vf_monolithic_shell`, and untagged standalone meshes): `0` tolerance (HARD ERROR!).
          - On `'hybrid'` assembly objects (`vf_assembly_mode='hybrid'` or `vf_ugc_type` / `roblox-ugc`
            without Tier-1 monolithic locks): clean watertight seated sub-parts MUST pass ALL 6
            mathematical seating gates S1-S6 (`classify_intra_mesh_island_seating`, including S4
            zero inner-cavity poke-through & S6 zero flared wedge gap!).
          - When `is_building_scene=True` on non-Tier-1 composite building interior props/furniture/fixtures
            (NOT walls/frames/doors/windows/plinths/monolithic shells), cross-island sub-part tuck between
            distinct closed islands is allowed while same-island overlaps, folded caps, holes, non-manifold
            edges, and n-gons remain 100% HARD ERRORS!
      (c) adjacent folded inverted-normal cap faces (dihedral >= 175 deg + 2D overlap),
      (d) open boundary holes (`boundary_edges > 0` unless `vf_open_shell=True`), non-manifold
          edges (`>2` faces or wire edges), and n-gons (`>4` verts).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_exempt_organic_nature_or_cloth(o)
        and not bool(o.get("vf_allow_intra_clip"))
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    cos_175 = math.cos(math.radians(175.0))
    violations: list[str] = []
    seen_clip_protos: set[tuple] = set()

    for ob in meshes:
        assembly_mode = resolve_assembly_mode(ob, profile=profile)
        is_tier1_locked, _ = _is_tier1_hard_monolithic_object(ob)
        is_explicit_mono = str(ob.get("vf_assembly_mode") or "").strip().lower() == "monolithic"
        is_ugc_obj = bool(ob.get("vf_ugc_type")) or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        allow_composite_prop_tuck = bool(
            is_building_scene
            and not is_tier1_locked
            and not is_explicit_mono
            and not is_ugc_obj
            and assembly_mode != "hybrid"
        )
        clip_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
            assembly_mode,
            allow_composite_prop_tuck,
            bool(ob.get("vf_open_shell")),
        )
        if clip_pkey in seen_clip_protos:
            continue
        seen_clip_protos.add(clip_pkey)
        bm = _world_bmesh(ob, evaluated=False)
        try:
            if len(bm.faces) == 0:
                continue

            vert_isl, isls = _connected_islands_data(bm)
            face_isl = [vert_isl[f.verts[0].index] if f.verts else 0 for f in bm.faces]
            xs = [v.co.x for v in bm.verts]
            ys = [v.co.y for v in bm.verts]
            zs = [v.co.z for v in bm.verts]
            max_obj_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) if xs else 0.35

            # (a) Non-adjacent intra-mesh BVH intersections, split into same-island vs cross-island
            bvh = BVHTree.FromBMesh(bm)
            same_isl_bvh: set[tuple[int, int]] = set()
            cross_isl_bvh: set[tuple[int, int]] = set()
            cross_isl_pairs: set[tuple[int, int]] = set()
            for i, j in bvh.overlap(bvh):
                if i >= j:
                    continue
                pair = (i, j)
                if pair in same_isl_bvh or pair in cross_isl_bvh:
                    continue
                fa, fb = bm.faces[i], bm.faces[j]
                va = {v.index for v in fa.verts}
                if any(v.index in va for v in fb.verts):
                    continue
                gi, gj = face_isl[i], face_isl[j]
                if gi == gj:
                    same_isl_bvh.add(pair)
                else:
                    cross_isl_bvh.add(pair)
                    cross_isl_pairs.add((gi, gj) if gi < gj else (gj, gi))

            same_hits = len(same_isl_bvh)
            cross_hits = len(cross_isl_bvh)
            seating_issues: list[str] = []
            if assembly_mode == "hybrid" and len(isls) >= 2:
                seating_issues = _evaluate_hybrid_island_seating(bm, isls, cross_isl_pairs, max_obj_dim, ob=ob)

            # (b) Adjacent folded inverted-normal cap faces (dihedral >= 175 deg + 2D overlap)
            folded_pairs: set[tuple[int, int]] = set()
            if check_folded_caps:
                for e in bm.edges:
                    if len(e.link_faces) != 2:
                        continue
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    if f0.normal.length < 0.5 or f1.normal.length < 0.5:
                        continue
                    if float(f0.normal.dot(f1.normal)) > cos_175:
                        continue
                    key = (f0.index, f1.index) if f0.index < f1.index else (f1.index, f0.index)
                    if key in folded_pairs:
                        continue
                    if _faces_2d_overlap_ratio(f0, f1) >= 0.02:
                        folded_pairs.add(key)

            # (c) Open boundary holes, non-manifold edges, and n-gons
            nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
            bd = sum(1 for e in bm.edges if e.is_boundary)
            ngons = sum(1 for f in bm.faces if len(f.verts) > 4)

            # Lazy provenance for non-hybrid BVH self-intersections (zero work when clean!)
            same_isl_tag = ""
            cross_isl_tag = ""
            if same_hits > int(max_bvh_overlaps):
                sf = [bm.faces[fi] for pair in same_isl_bvh for fi in pair if 0 <= fi < len(bm.faces)]
                sz_id, sz_lbl = dominant_zone_for_faces(ob, bm, sf)
                s_cen, s_bbox = faces_world_centroid_and_bbox_mm(sf)
                same_isl_tag = format_zone_tag(sz_lbl, s_cen)
                # Surface top-3 distinct offending face pairs `(zone_a<->zone_b @ (x,y,z)mm)` directly in QA output!
                pair_snips: list[str] = []
                for idx_p, (fi_a, fi_b) in enumerate(sorted(same_isl_bvh)[:3], start=1):
                    if 0 <= fi_a < len(bm.faces) and 0 <= fi_b < len(bm.faces):
                        fa_p, fb_p = bm.faces[fi_a], bm.faces[fi_b]
                        _za_id, za_lbl = dominant_zone_for_faces(ob, bm, [fa_p])
                        _zb_id, zb_lbl = dominant_zone_for_faces(ob, bm, [fb_p])
                        p_cen, _ = faces_world_centroid_and_bbox_mm([fa_p, fb_p])
                        zp_str = f"{za_lbl}<->{zb_lbl}" if za_lbl != zb_lbl else za_lbl
                        pair_snips.append(
                            f"#{idx_p} {zp_str} @ ({p_cen[0]:.1f},{p_cen[1]:.1f},{p_cen[2]:.1f})mm"
                        )
                if pair_snips:
                    same_isl_tag += " top=[" + "; ".join(pair_snips) + "]"
                emit_diagnostic(
                    audit="intra-mesh-clipping-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=sz_lbl,
                    zone_ids=[sz_id] if sz_id > 0 else [],
                    count=same_hits,
                    centroid_mm=s_cen,
                    bbox_mm=s_bbox,
                    detail=f"{same_hits} same-island BVH self-intersection(s)" + (f" ({'; '.join(pair_snips)})" if pair_snips else ""),
                )
            if cross_hits > int(max_bvh_overlaps) and assembly_mode != "hybrid" and not allow_composite_prop_tuck:
                cf = [bm.faces[fi] for pair in cross_isl_bvh for fi in pair if 0 <= fi < len(bm.faces)]
                cz_id, cz_lbl = dominant_zone_for_faces(ob, bm, cf)
                c_cen, c_bbox = faces_world_centroid_and_bbox_mm(cf)
                cross_isl_tag = format_zone_tag(cz_lbl, c_cen)
                emit_diagnostic(
                    audit="intra-mesh-clipping-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=cz_lbl,
                    zone_ids=[cz_id] if cz_id > 0 else [],
                    count=cross_hits,
                    centroid_mm=c_cen,
                    bbox_mm=c_bbox,
                    detail=f"{cross_hits} cross-island BVH self-intersection(s) in monolithic mode",
                )
        finally:
            bm.free()

        issues: list[str] = []
        if same_hits > int(max_bvh_overlaps):
            issues.append(
                f"{same_hits} same-island non-adjacent BVH self-intersection(s)" + same_isl_tag
            )
        if cross_hits > int(max_bvh_overlaps):
            if assembly_mode != "hybrid":
                if not allow_composite_prop_tuck:
                    issues.append(
                        f"{cross_hits} non-adjacent intra-mesh BVH self-intersection(s) (clipping loose islands/rails/lugs/stacked boxes)" + cross_isl_tag
                    )
            elif seating_issues:
                issues.extend(seating_issues)
        elif assembly_mode == "hybrid" and seating_issues:
            issues.extend(seating_issues)
        if folded_pairs:
            issues.append(
                f"{len(folded_pairs)} folded inverted-normal cap face pair(s) (dihedral >= 175 deg with 2D overlap — concave cap triangulation bug!)"
            )
        if check_open_boundaries and bd > 0 and not bool(ob.get("vf_open_shell")):
            issues.append(f"{bd} open boundary edge(s) (watertight hole; tag vf_open_shell=True only if intentionally open)")
        if nm > 0:
            issues.append(f"{nm} non-manifold/wire edge(s)")
        if ngons > 0:
            issues.append(f"{ngons} n-gon face(s) (>4 verts)")

        if issues:
            hint = (
                " — seat closed watertight sub-parts cleanly via vflib.quadflow.seat_subpart_on_host_bmesh "
                "(0.4-1.5 mm shallow tuck, 0 cavity poke-through, 0 wedge gaps) or weld monolithic shells!"
                if assembly_mode == "hybrid"
                else " — weld into clean shared-vertex manifolds (vflib.quadflow.weld_mesh_islands_manifold / "
                "cap_concave_rail_profile_2quads / add_welded_picatinny_rail_on_shell_y)!"
            )
            violations.append(
                f"INTRA-MESH CLIPPING / MANIFOLD FAILURE on '{ob.name}': " + "; ".join(issues) + hint
            )

    return violations


def classify_elongated_flat_face(
    obb_aspect: float,
    min_angle_deg: float,
    n_verts: int,
    has_coplanar_long_edge: bool,
    *,
    is_bevel_strip: bool = False,
    max_flat_aspect: float = 10.0,
    min_quad_angle_deg: float = 22.0,
    min_tri_angle_deg: float = 15.0,
) -> bool:
    """Pure-Python classifier identifying elongated/skewed wrapped flat-panel faces
    (e.g. `150:1-800:1` cascade needle quads or acute skewed flat panels) while cleanly
    exempting bevel strips and standalone thin trim planks (`has_coplanar_long_edge=False`).
    """
    if not has_coplanar_long_edge or is_bevel_strip:
        return False
    asp = float(obb_aspect)
    ang = float(min_angle_deg)
    nv = int(n_verts)
    if asp > float(max_flat_aspect):
        return True
    if nv == 4 and ang < float(min_quad_angle_deg):
        return True
    if nv == 3 and ang < float(min_tri_angle_deg):
        return True
    return False


def _face_2d_obb_and_min_angle(f) -> tuple[float, float, float, float]:
    """Return `(obb_aspect, min_angle_deg, obb_long, obb_short)` for a 3- or 4-vert BMesh face."""
    n = f.normal
    nv = len(f.verts)
    if n.length < 1e-8 or nv < 3:
        return 1.0, 90.0, 0.0, 0.0
    u_h, v_h = _ortho_basis_for_plane(n.normalized())
    pts3 = [v.co for v in f.verts]
    pts2 = [(float(p.dot(u_h)), float(p.dot(v_h))) for p in pts3]

    min_ang = 180.0
    for i in range(nv):
        a = pts3[(i - 1) % nv] - pts3[i]
        b = pts3[(i + 1) % nv] - pts3[i]
        la, lb = a.length, b.length
        if la > 1e-9 and lb > 1e-9:
            cval = max(-1.0, min(1.0, float(a.dot(b)) / (la * lb)))
            ang = math.degrees(math.acos(cval))
            if ang < min_ang:
                min_ang = ang
        else:
            min_ang = 0.0

    best_area = float("inf")
    best_long = 0.0
    best_short = 0.0
    for i in range(nv):
        x0, y0 = pts2[i]
        x1, y1 = pts2[(i + 1) % nv]
        dx, dy = x1 - x0, y1 - y0
        el = math.hypot(dx, dy)
        if el < 1e-12:
            continue
        ex, ey = dx / el, dy / el
        us = [px * ex + py * ey for px, py in pts2]
        vs = [-px * ey + py * ex for px, py in pts2]
        su = max(us) - min(us)
        sv = max(vs) - min(vs)
        ar = su * sv
        if ar < best_area:
            best_area = ar
            best_long = max(su, sv)
            best_short = min(su, sv)

    if best_long <= 1e-12:
        return 1.0, min_ang, 0.0, 0.0
    if best_short <= 1e-12:
        return 1e9, min_ang, best_long, 0.0
    return best_long / best_short, min_ang, best_long, best_short


def audit_elongated_wrapped_faces(
    objs,
    *,
    max_flat_aspect: float = 10.0,
    min_quad_angle_deg: float = 22.0,
    min_tri_angle_deg: float = 15.0,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL rigid hard-surface meshes, ALL genres) rejecting
    long wrapped needle quads/tris (`obb_aspect > 10.0`) and acute skewed flat panels
    (`< 22 deg` quads / `< 15 deg` tris) sharing a coplanar long edge (`dihedral <= 2.5 deg`),
    while exempting bevel strips, standalone thin trim planks, CAD B-Rep, and organic meshes.
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not _is_cad_brep_mesh(o)
        and not bool(o.get("vf_allow_elongated_faces"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_font_text"))
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    seen_el_protos: set[tuple] = set()

    for ob in meshes:
        el_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
        )
        if el_pkey in seen_el_protos:
            continue
        seen_el_protos.add(el_pkey)
        bm = _world_bmesh(ob, evaluated=False)
        bad_count = 0
        bad_faces = []
        bad_face_records: list[tuple[float, float, Any]] = []
        worst_asp = 0.0
        worst_ang = 180.0
        el_tag = ""
        try:
            n_faces_total = len(bm.faces)
            n_quads_total = sum(1 for f in bm.faces if len(f.verts) == 4)
            quad_pct = 100.0 * n_quads_total / max(1, n_faces_total)
            is_pre_triangulated = quad_pct < 20.0

            for f in bm.faces:
                nv = len(f.verts)
                if nv not in (3, 4) or f.normal.length < 0.5 or f.calc_area() < 1e-10:
                    continue
                obb_asp, min_ang, _l_long, _w_short = _face_2d_obb_and_min_angle(f)
                # Fast pre-reject for healthy faces
                if obb_asp <= float(max_flat_aspect) and (
                    (nv == 4 and min_ang >= float(min_quad_angle_deg))
                    or (nv == 3 and min_ang >= float(min_tri_angle_deg))
                ):
                    continue

                e_lens = [float(e.calc_length()) for e in f.edges]
                max_el = max(e_lens) if e_lens else 0.0
                if max_el < 1e-9:
                    continue

                has_coplanar_long = False
                smooth_curved_long = False
                smooth_coplanar_long = False
                coplanar_edges = []
                coplanar_long_edges = []
                crease_edges = []
                for e, el in zip(f.edges, e_lens):
                    if len(e.link_faces) != 2:
                        continue
                    dih = _edge_dihedral_deg(e)
                    if dih <= 2.5:
                        coplanar_edges.append((e, el))
                        if el >= 0.35 * max_el:
                            coplanar_long_edges.append((e, el))
                            has_coplanar_long = True
                            if e.smooth and f.smooth:
                                smooth_coplanar_long = True
                    else:
                        crease_edges.append((e, el, dih))
                        if el >= 0.35 * max_el and 2.5 < dih < 55.0 and e.smooth and f.smooth:
                            smooth_curved_long = True

                # Exempt triangulated standalone thin rim/plank strips (e.g. a narrow 4x58 mm rim
                # rectangle split diagonally into 2 twin triangles whose combined outer long edges
                # are ALL creases > 2.5 deg, never coplanar with any surrounding flat panel!)
                if has_coplanar_long and nv == 3 and len(coplanar_long_edges) == 1:
                    e_diag = coplanar_long_edges[0][0]
                    f_twin = e_diag.link_faces[0] if e_diag.link_faces[1] is f else e_diag.link_faces[1]
                    if len(f_twin.verts) == 3:
                        outer_edges = [oe for oe in f.edges if oe is not e_diag] + [
                            oe for oe in f_twin.edges if oe is not e_diag
                        ]
                        outer_max = max((float(oe.calc_length()) for oe in outer_edges), default=0.0)
                        if outer_max > 1e-9 and not any(
                            float(oe.calc_length()) >= 0.35 * outer_max
                            and len(oe.link_faces) == 2
                            and _edge_dihedral_deg(oe) <= 2.5
                            for oe in outer_edges
                        ):
                            has_coplanar_long = False

                # On already-triangulated meshes (`quad_pct < 20%`, e.g. `finalize_part` UGC domes
                # or exported GLB/FBX), single-diagonal splits of clean circular cap/dome quads create
                # moderate-aspect triangles (~4-15x); only flag true multi-edge wrapped needle strips!
                if is_pre_triangulated and nv == 3 and obb_asp <= max(float(max_flat_aspect) * 2.0, 20.0):
                    continue

                # Exempt clean circular-cap outer chord quads (`_cap_ring_quads`: 1 straight chord
                # + 3 equal-length arc edges on a >= 20 deg cylindrical rim crease) and circular cap fans
                is_circ_cap_face = False
                if nv == 3 and any(_is_circular_cap_center(v) for v in f.verts):
                    is_circ_cap_face = True
                elif nv == 4 and len(coplanar_edges) == 1 and len(crease_edges) == 3:
                    arc_lens = [el for _e, el, dih in crease_edges if dih >= 20.0]
                    if len(arc_lens) == 3 and max(arc_lens) > 1e-9 and (min(arc_lens) / max(arc_lens)) >= 0.75:
                        is_circ_cap_face = True

                # High-segment tangent fillet arc strip transitioning smoothly into a flat wall
                is_bevel_strip = bool(
                    is_circ_cap_face
                    or (
                        nv == 4
                        and min_ang >= 72.0
                        and smooth_curved_long
                        and smooth_coplanar_long
                    )
                )

                if classify_elongated_flat_face(
                    obb_asp,
                    min_ang,
                    nv,
                    has_coplanar_long,
                    is_bevel_strip=is_bevel_strip,
                    max_flat_aspect=max_flat_aspect,
                    min_quad_angle_deg=min_quad_angle_deg,
                    min_tri_angle_deg=min_tri_angle_deg,
                ):
                    bad_count += 1
                    bad_faces.append(f)
                    bad_face_records.append((float(obb_asp), float(min_ang), f))
                    if obb_asp > worst_asp:
                        worst_asp = obb_asp
                    if min_ang < worst_ang:
                        worst_ang = min_ang
            if bad_count > 0:
                ez_id, ez_lbl = dominant_zone_for_faces(ob, bm, bad_faces)
                e_cen, e_bbox = faces_world_centroid_and_bbox_mm(bad_faces)
                el_tag = format_zone_tag(ez_lbl, e_cen)
                # Include top-5 exact offending faces `(zone, aspect, min_ang, xyz_mm)` directly in QA output!
                bad_face_records.sort(key=lambda r: (-r[0], r[1]))
                top_snips: list[str] = []
                for rank_i, (r_asp, r_ang, r_f) in enumerate(bad_face_records[:5], start=1):
                    _fz_id, fz_lbl = dominant_zone_for_faces(ob, bm, [r_f])
                    f_cen, _ = faces_world_centroid_and_bbox_mm([r_f])
                    top_snips.append(
                        f"#{rank_i} {fz_lbl} asp={r_asp:.1f}x ang={r_ang:.1f}deg @ "
                        f"({f_cen[0]:.1f},{f_cen[1]:.1f},{f_cen[2]:.1f})mm"
                    )
                if top_snips:
                    el_tag += " top=[" + "; ".join(top_snips) + "]"
                emit_diagnostic(
                    audit="elongated-face-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=ez_lbl,
                    zone_ids=[ez_id] if ez_id > 0 else [],
                    count=bad_count,
                    centroid_mm=e_cen,
                    bbox_mm=e_bbox,
                    detail=(
                        f"{bad_count} elongated/skewed flat face(s) "
                        f"(worst_aspect={worst_asp:.1f}x, min_angle={worst_ang:.1f} deg)"
                        + (f" top=[{'; '.join(top_snips)}]" if top_snips else "")
                    ),
                )
        finally:
            bm.free()

        if bad_count > 0:
            violations.append(
                f"ELONGATED / SKEWED FLAT FACE FAILURE on '{ob.name}': {bad_count} wrapped/skewed coplanar "
                f"flat face(s) (worst_obb_aspect={worst_asp:.1f}x > {max_flat_aspect:.1f}x, "
                f"min_angle={worst_ang:.1f} deg) — preserve structural bay-boundary supporting loops "
                f"(`preserve_bay_boundaries=True`, `max_quad_aspect=8.0`) instead of crushing margins into needle strips!"
                + el_tag
            )

    return violations


def classify_starburst_vertex(
    valence: int,
    incident_tris: int,
    is_circular_cap_center: bool = False,
    *,
    is_cutout_perimeter: bool = False,
    min_starburst_valence: int = 7,
    min_starburst_tris: int = 4,
    max_cutout_perimeter_valence: int = 7,
) -> bool:
    """Pure-Python classifier identifying radial flat-face starburst/cutout corner poles
    (e.g. KeyMod/M-LOK slot bay corner valence-8..11 fans) while exempting circular cap centers.
    """
    if is_circular_cap_center:
        return False
    val = int(valence)
    nt = int(incident_tris)
    if val >= int(min_starburst_valence) and nt >= int(min_starburst_tris):
        return True
    if is_cutout_perimeter and val > int(max_cutout_perimeter_valence):
        return True
    return False


def _is_circular_cap_center(v) -> bool:
    """True iff `v` is the radial center pole of a uniform circular/polygonal triangle fan cap."""
    val = len(v.link_edges)
    lfaces = list(v.link_faces)
    if val < 6 or len(lfaces) != val:
        return False
    if any(len(f.verts) != 3 or f.normal.length < 0.5 for f in lfaces):
        return False
    nbrs = [e.other_vert(v).co for e in v.link_edges]
    radii = [(p - v.co).length for p in nbrs]
    r_min, r_max = min(radii), max(radii)
    if r_max < 1e-8 or (r_min / r_max) < 0.80:
        return False
    ref_n = Vector((0.0, 0.0, 0.0))
    for f in lfaces:
        ref_n += f.normal
    if ref_n.length < 0.5 * len(lfaces):
        return False
    ref_n.normalize()
    u_h, v_h = _ortho_basis_for_plane(ref_n)
    angles: list[float] = []
    cx = cy = 0.0
    r_mean = sum(radii) / len(radii)
    for p in nbrs:
        d = p - v.co
        du = float(d.dot(u_h))
        dv = float(d.dot(v_h))
        cx += du
        cy += dv
        angles.append(math.atan2(dv, du))
    cx /= len(nbrs)
    cy /= len(nbrs)
    if math.hypot(cx, cy) > 0.20 * r_mean:
        return False
    angles.sort()
    max_gap = 0.0
    for k in range(len(angles)):
        a0 = angles[k]
        a1 = angles[(k + 1) % len(angles)]
        gap = (a1 - a0) if k + 1 < len(angles) else (a1 + 2.0 * math.pi - a0)
        if gap > max_gap:
            max_gap = gap
    return max_gap <= math.radians(75.0)


def _is_flat_cutout_perimeter_pole(v, cos_flat: float) -> bool:
    """True iff `v` sits on a flat panel cutout/bay perimeter with >= 5 coplanar faces
    fanning from `v` on the same plane and touching (or 1-hop adjacent to) a crease/cutout edge."""
    lfaces = [f for f in v.link_faces if f.normal.length > 0.5]
    if len(lfaces) < 5:
        return False
    best_cluster = 0
    for f in lfaces:
        ni = f.normal
        cnt = sum(1 for g in lfaces if float(ni.dot(g.normal)) >= cos_flat)
        if cnt > best_cluster:
            best_cluster = cnt
    if best_cluster < 5:
        return False
    for e in v.link_edges:
        if e.is_boundary or _edge_dihedral_deg(e) >= 20.0:
            return True
    for e in v.link_edges:
        ov = e.other_vert(v)
        for oe in ov.link_edges:
            if oe.is_boundary or _edge_dihedral_deg(oe) >= 20.0:
                return True
    return False


def audit_flat_starburst_fans(
    objs,
    *,
    min_starburst_valence: int = 7,
    min_starburst_tris: int = 4,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL rigid hard-surface meshes, ALL genres) rejecting
    flat-face cutout starburst poles (`valence >= 7` with `>= 4` incident tris, OR flat cutout/bay
    perimeter vertices with `valence >= 8`), while exempting uniform circular cap centers!
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not _is_cad_brep_mesh(o)
        and not bool(o.get("vf_allow_starburst_fans"))
        and not bool(o.get("vf_is_3d_text"))
        and not bool(o.get("vf_font_text"))
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    cos_flat = math.cos(math.radians(5.0))
    violations: list[str] = []
    seen_sb_protos: set[tuple] = set()

    for ob in meshes:
        sb_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
        )
        if sb_pkey in seen_sb_protos:
            continue
        seen_sb_protos.add(sb_pkey)
        bm = _world_bmesh(ob, evaluated=False)
        hits: list[tuple[int, int, int, bool]] = []
        hit_verts = []
        sb_tag = ""
        try:
            for v in bm.verts:
                val = len(v.link_edges)
                if val < int(min_starburst_valence):
                    continue
                n_inc_tris = sum(1 for f in v.link_faces if len(f.verts) == 3)
                is_circ = _is_circular_cap_center(v)
                is_cut_perim = (not is_circ) and (val > 7) and _is_flat_cutout_perimeter_pole(v, cos_flat)
                if classify_starburst_vertex(
                    val,
                    n_inc_tris,
                    is_circ,
                    is_cutout_perimeter=is_cut_perim,
                    min_starburst_valence=min_starburst_valence,
                    min_starburst_tris=min_starburst_tris,
                    max_cutout_perimeter_valence=7,
                ):
                    hits.append((v.index, val, n_inc_tris, is_cut_perim))
                    hit_verts.append(v)
            if hits:
                sb_faces = [f for v in hit_verts for f in v.link_faces]
                sz_id, sz_lbl = dominant_zone_for_faces(ob, bm, sb_faces)
                s_cen, s_bbox = points_world_centroid_and_bbox_mm([v.co for v in hit_verts])
                sb_tag = format_zone_tag(sz_lbl, s_cen)
                emit_diagnostic(
                    audit="starburst-fan-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=sz_lbl,
                    zone_ids=[sz_id] if sz_id > 0 else [],
                    count=len(hits),
                    centroid_mm=s_cen,
                    bbox_mm=s_bbox,
                    detail=f"{len(hits)} radial starburst pole(s) (max_valence={max(h[1] for h in hits)})",
                )
        finally:
            bm.free()

        if hits:
            max_v = max(h[1] for h in hits)
            max_t = max(h[2] for h in hits)
            violations.append(
                f"FLAT STARBURST FAN FAILURE on '{ob.name}': {len(hits)} radial starburst pole(s) "
                f"(max_valence={max_v}, max_incident_tris={max_t}) — replace radial bay-corner fan dumps "
                f"with vflib.quadflow.emit_cutout_concentric_bay_grid (1 concentric quad holding loop + "
                f"orthogonal quad bridges + full-height vertical bay dividers, max valence <= 5)!"
                + sb_tag
            )

    return violations


def classify_shell_rim_alignment(
    rim_normal_tilt_deg: float,
    wall_thickness_ratio: float,
    solidify_mode: str | None = None,
    *,
    has_angled_corners: bool = True,
    max_rim_tilt_deg: float = 6.0,
    max_wall_ratio: float = 1.65,
) -> list[str]:
    """Pure-Python classifier flagging `SIMPLE` Solidify modifiers on angled/open shells,
    skewed hollow-shell end rims (`rim_normal_tilt_deg > max_rim_tilt_deg`), and uneven
    cross-section wall thickness (`wall_thickness_ratio > max_wall_ratio`).
    """
    tags: list[str] = []
    if solidify_mode is not None:
        sm = str(solidify_mode).strip().upper()
        if sm in ("SIMPLE", "EXTRUDE") and has_angled_corners:
            tags.append("simple_solidify")
    if float(rim_normal_tilt_deg) > float(max_rim_tilt_deg):
        tags.append("rim_tilt")
    if float(wall_thickness_ratio) > float(max_wall_ratio):
        tags.append("wall_thickness_ratio")
    return tags


def audit_shell_rim_alignment_and_solidify(
    objs,
    *,
    max_rim_tilt_deg: float = 6.0,
    max_wall_ratio: float = 1.65,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL non-organic meshes, ALL genres) rejecting:
      1. Active `SIMPLE` `SOLIDIFY` modifiers on angled/chamfered/open shells (must use Complex
         Solidify `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT` via `vflib.quadflow.add_complex_solidify`!).
      2. Hollow shell end-rim rings tilted `> max_rim_tilt_deg` (default `6 deg`) off their
         outer rim cut plane (supports both single-plane and multi-plane stepped/cutback rims!)
         OR exhibiting uneven cross-section wall thickness (`wall_thickness_ratio > max_wall_ratio`,
         default `1.65`).

    Exempts `vf_beveled_rim=True` (for rim tilt) and `vf_variable_wall_shell=True` (for wall ratio).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_exempt_organic_nature_or_cloth(o)
        and not _is_cad_brep_mesh(o)
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    seen_rim_protos: set[tuple] = set()

    for ob in meshes:
        obj_issues: list[str] = []

        # 1. Active SOLIDIFY modifier mode check
        solid_mods = [
            md for md in (ob.modifiers or ())
            if md.type == "SOLIDIFY" and (md.show_viewport or md.show_render)
        ]
        rim_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
            tuple((md.name, str(getattr(md, "solidify_mode", ""))) for md in solid_mods),
            bool(ob.get("vf_beveled_rim")),
            bool(ob.get("vf_variable_wall_shell")),
        )
        if rim_pkey in seen_rim_protos:
            continue
        seen_rim_protos.add(rim_pkey)
        if solid_mods:
            bm_base = _world_bmesh(ob, evaluated=False)
            try:
                has_angled = any(e.is_boundary for e in bm_base.edges) or any(
                    len(e.link_faces) == 2 and (10.0 < _edge_dihedral_deg(e) < 170.0)
                    for e in bm_base.edges
                )
            finally:
                bm_base.free()
            for md in solid_mods:
                s_mode = str(getattr(md, "solidify_mode", "EXTRUDE") or "EXTRUDE").upper()
                tags = classify_shell_rim_alignment(
                    0.0,
                    1.0,
                    solidify_mode=s_mode,
                    has_angled_corners=has_angled,
                    max_rim_tilt_deg=max_rim_tilt_deg,
                    max_wall_ratio=max_wall_ratio,
                )
                if "simple_solidify" in tags:
                    obj_issues.append(
                        f"SOLIDIFY modifier '{md.name}' uses SIMPLE/EXTRUDE mode on angled/open shell "
                        f"(use Complex Solidify NON_MANIFOLD + CONSTRAINTS + FLAT via vflib.quadflow.add_complex_solidify)"
                    )

        # 2. Hollow shell end-rim alignment & cross-section wall-thickness uniformity check
        exempt_tilt = bool(ob.get("vf_beveled_rim"))
        exempt_ratio = bool(ob.get("vf_variable_wall_shell"))
        if exempt_tilt and exempt_ratio:
            if obj_issues:
                violations.append(f"SHELL RIM / SOLIDIFY FAILURE on '{ob.name}': " + "; ".join(obj_issues))
            continue

        bm = _world_bmesh(ob, evaluated=True)
        try:
            # Find candidate rim-bridge quads connecting anti-parallel outer & inner shell walls
            # Map face_index -> (ea, eb, fa, fb, spoke_e1, spoke_e2)
            bridge_info: dict[int, tuple] = {}
            spoke_to_faces: dict[int, list[int]] = {}
            for f in bm.faces:
                if len(f.verts) != 4 or f.normal.length < 0.5 or f.calc_area() < 1e-10:
                    continue
                edges_cyc = [lp.edge for lp in f.loops]
                for idx_a, idx_b, s1_i, s2_i in ((0, 2, 1, 3), (1, 3, 0, 2)):
                    ea, eb = edges_cyc[idx_a], edges_cyc[idx_b]
                    if len(ea.link_faces) != 2 or len(eb.link_faces) != 2:
                        continue
                    fa = ea.link_faces[0] if ea.link_faces[1] is f else ea.link_faces[1]
                    fb = eb.link_faces[0] if eb.link_faces[1] is f else eb.link_faces[1]
                    if fa.normal.length < 0.5 or fb.normal.length < 0.5:
                        continue
                    if float(fa.normal.dot(fb.normal)) > -0.55:
                        continue
                    if abs(float(fa.normal.dot(f.normal))) >= 0.90 or abs(float(fb.normal.dot(f.normal))) >= 0.90:
                        continue
                    ma = 0.5 * (ea.verts[0].co + ea.verts[1].co)
                    mb = 0.5 * (eb.verts[0].co + eb.verts[1].co)
                    d_ab = ma - mb
                    if float(d_ab.dot(fa.normal)) <= 0.0 or float((-d_ab).dot(fb.normal)) <= 0.0:
                        continue
                    sp1, sp2 = edges_cyc[s1_i], edges_cyc[s2_i]
                    bridge_info[f.index] = (ea, eb, fa, fb, sp1, sp2)
                    spoke_to_faces.setdefault(sp1.index, []).append(f.index)
                    spoke_to_faces.setdefault(sp2.index, []).append(f.index)
                    break

            # Connected rim-bridge rings via shared radial spoke edges
            visited_f: set[int] = set()
            worst_tilt_overall = 0.0
            worst_ratio_overall = 1.0
            worst_wall_mm = (0.0, 0.0)
            worst_tilt_fis: list[int] = []
            worst_ratio_fis: list[int] = []

            for start_fi in bridge_info:
                if start_fi in visited_f:
                    continue
                ring_fis: list[int] = []
                stack = [start_fi]
                visited_f.add(start_fi)
                while stack:
                    cur = stack.pop()
                    ring_fis.append(cur)
                    cur_f = bm.faces[cur]
                    sp1, sp2 = bridge_info[cur][4], bridge_info[cur][5]
                    for sp in (sp1, sp2):
                        for nbr in spoke_to_faces.get(sp.index, ()):
                            if nbr in visited_f:
                                continue
                            if float(cur_f.normal.dot(bm.faces[nbr].normal)) > 0.15:
                                visited_f.add(nbr)
                                stack.append(nbr)

                if len(ring_fis) < 5:
                    continue

                # Distinguish true hollow-shell end rims (`||mean(n_rim)|| >= 0.50`) from through-hole window/slot tunnels (~0)
                mean_n = Vector((0.0, 0.0, 0.0))
                for fi in ring_fis:
                    mean_n += bm.faces[fi].normal
                mean_n /= float(len(ring_fis))
                if mean_n.length < 0.50:
                    continue
                n_axis = mean_n.normalized()

                # Classify each bridge face's outer edge vs inner cavity edge around ring centroid
                ring_mids = []
                for fi in ring_fis:
                    ea, eb, _, _, _, _ = bridge_info[fi]
                    ring_mids.append(0.5 * (ea.verts[0].co + ea.verts[1].co))
                    ring_mids.append(0.5 * (eb.verts[0].co + eb.verts[1].co))
                ring_ctr = sum(ring_mids, Vector((0.0, 0.0, 0.0))) / max(1, len(ring_mids))

                classified: list[tuple[int, object, object, object, object]] = []
                for fi in ring_fis:
                    ea, eb, fa, fb, _, _ = bridge_info[fi]
                    ma = 0.5 * (ea.verts[0].co + ea.verts[1].co)
                    mb = 0.5 * (eb.verts[0].co + eb.verts[1].co)
                    sa = float((ma - ring_ctr).dot(fa.normal))
                    sb = float((mb - ring_ctr).dot(fb.normal))
                    if sa > 0.0 and sb < 0.0:
                        classified.append((fi, ea, eb, fa, fb))
                    elif sb > 0.0 and sa < 0.0:
                        classified.append((fi, eb, ea, fb, fa))

                if len(classified) < max(5, int(0.75 * len(ring_fis))):
                    continue

                # Require >= 170 deg angular wrap around ring centroid perpendicular to n_axis
                # (covers both 360 deg closed hollow tubes/handguards AND ~210-270 deg open U-hoods!)
                u_ax, v_ax = _ortho_basis_for_plane(n_axis)
                ang_list = []
                for _fi, e_out, _e_in, _f_out, _f_in in classified:
                    m_out = 0.5 * (e_out.verts[0].co + e_out.verts[1].co) - ring_ctr
                    ang_list.append(math.atan2(float(m_out.dot(v_ax)), float(m_out.dot(u_ax))))
                ang_list.sort()
                max_ang_gap = 0.0
                for k in range(len(ang_list)):
                    a0 = ang_list[k]
                    a1 = ang_list[(k + 1) % len(ang_list)]
                    gap = (a1 - a0) if k + 1 < len(ang_list) else (a1 + 2.0 * math.pi - a0)
                    if gap > max_ang_gap:
                        max_ang_gap = gap
                if (2.0 * math.pi - max_ang_gap) < math.radians(170.0):
                    continue

                # Collect unique outer rim vertices and reject curved wall/molding strips masquerading
                # as hollow-shell end rims (e.g. solid parapet coping / plinth / baseboard with a 45-deg
                # top bevel swept around a curved corner: its vertical front face bridges bottom (-Z) and
                # top-bevel faces, so `out_pts` all lie flat in z=z_bot with Newell plane normal ~90 deg
                # orthogonal to horizontal `n_axis` and 1D collinear projection in `(u_ax, v_ax)`!).
                out_v_seen: set[int] = set()
                out_pts: list[Vector] = []
                for _fi, e_out, _e_in, _f_out, _f_in in classified:
                    for v in e_out.verts:
                        if v.index not in out_v_seen:
                            out_v_seen.add(v.index)
                            out_pts.append(v.co.copy())
                if len(out_pts) < 4:
                    continue

                out_pts_ord = sorted(
                    out_pts,
                    key=lambda p: math.atan2(float((p - ring_ctr).dot(v_ax)), float((p - ring_ctr).dot(u_ax))),
                )
                p_ctr, n_p_all = _fit_plane_newell(out_pts_ord, n_axis)
                if abs(float(n_p_all.dot(n_axis))) < 0.45:
                    continue

                # Also reject strictly 1D strips in `(u_ax, v_ax)` (straight or shallow-curved moldings
                # whose outer edge sits on one side of `ring_ctr` rather than enclosing a 2D opening).
                uv_pts = [
                    (float((p - ring_ctr).dot(u_ax)), float((p - ring_ctr).dot(v_ax)))
                    for p in out_pts
                ]
                u_mean = sum(pt[0] for pt in uv_pts) / len(uv_pts)
                v_mean = sum(pt[1] for pt in uv_pts) / len(uv_pts)
                cxx = sum((pt[0] - u_mean) ** 2 for pt in uv_pts) / len(uv_pts)
                cyy = sum((pt[1] - v_mean) ** 2 for pt in uv_pts) / len(uv_pts)
                cxy = sum((pt[0] - u_mean) * (pt[1] - v_mean) for pt in uv_pts) / len(uv_pts)
                tr_2d = cxx + cyy
                det_2d = max(0.0, cxx * cyy - cxy * cxy)
                disc_2d = math.sqrt(max(0.0, tr_2d * tr_2d - 4.0 * det_2d))
                lam_max = 0.5 * (tr_2d + disc_2d)
                lam_min = max(0.0, 0.5 * (tr_2d - disc_2d))
                if lam_max <= 1e-10 or math.sqrt(lam_min) < 0.0003 or math.sqrt(lam_min / lam_max) < 0.005:
                    continue

                # Measure cross-section perpendicular wall thickness around this hollow rim ring
                t_vals: list[float] = []
                for _fi, e_out, e_in, f_out, _f_in in classified:
                    if e_out.calc_length() < 0.0005:
                        continue
                    m_out = 0.5 * (e_out.verts[0].co + e_out.verts[1].co)
                    m_in = 0.5 * (e_in.verts[0].co + e_in.verts[1].co)
                    t_perp = abs(float((m_out - m_in).dot(f_out.normal)))
                    if t_perp > 1e-5:
                        t_vals.append(t_perp)
                ring_ratio = 1.0
                if not exempt_ratio and len(t_vals) >= 4:
                    t_min, t_max = min(t_vals), max(t_vals)
                    if t_min > 1e-5:
                        ring_ratio = t_max / t_min
                        if ring_ratio > worst_ratio_overall:
                            worst_ratio_overall = ring_ratio
                            worst_wall_mm = (t_min * 1000.0, t_max * 1000.0)
                            worst_ratio_fis = list(ring_fis)

                # Measure rim normal tilt off outer-rim plane (supports both 1-plane and multi-plane cutback rims!)
                ring_tilt = 0.0
                if not exempt_tilt:
                    max_out_dev = max(abs(float((p - p_ctr).dot(n_p_all))) for p in out_pts_ord)

                    if max_out_dev <= 0.00025:
                        # Single-plane rim: every rim bridge face normal must match outer rim plane normal
                        for fi, _eo, _ei, _fo, _fi_ in classified:
                            fn = bm.faces[fi].normal
                            dot_p = max(-1.0, min(1.0, float(fn.dot(n_p_all))))
                            ang_d = math.degrees(math.acos(dot_p))
                            if ang_d > ring_tilt:
                                ring_tilt = ang_d
                    else:
                        # Multi-plane rim (e.g. upper vertical plane + lower 45-deg chin cutback):
                        # Fit local plane ONLY when BOTH endpoints of `e_out` and `nbr_eo` lie on the
                        # same supported outer plane (>= 4 outer vertices within 0.25 mm); for fold-crossing
                        # transition faces, measure radial inward/outward funnel tilt against `f_out.normal`!
                        cls_map = {fi: (e_out, f_out) for fi, e_out, _ei, f_out, _fi_ in classified}
                        for fi, e_out, _ei, f_out, _fi_ in classified:
                            sp1, sp2 = bridge_info[fi][4], bridge_info[fi][5]
                            o0, o1 = e_out.verts[0], e_out.verts[1]
                            local_planes: list[Vector] = []
                            for sp in (sp1, sp2):
                                for nbr_fi in spoke_to_faces.get(sp.index, ()):
                                    if nbr_fi == fi or nbr_fi not in cls_map:
                                        continue
                                    nbr_eo = cls_map[nbr_fi][0]
                                    shared = set(e_out.verts) & set(nbr_eo.verts)
                                    if len(shared) != 1:
                                        continue
                                    vs = next(iter(shared))
                                    va = o1 if o0 is vs else o0
                                    vb = nbr_eo.verts[1] if nbr_eo.verts[0] is vs else nbr_eo.verts[0]
                                    d1 = va.co - vs.co
                                    d2 = vb.co - vs.co
                                    cr = d1.cross(d2)
                                    if cr.length <= 1e-8 * max(d1.length * d2.length, 1e-8):
                                        continue
                                    if cr.length / max(d1.length * d2.length, 1e-12) < 0.15:
                                        continue  # nearly collinear outer edges -> plane underdetermined
                                    n_loc = cr.normalized()
                                    if float(n_loc.dot(n_axis)) < 0.0:
                                        n_loc = -n_loc
                                    # Verify plane is supported by >= 4 outer vertices AND contains both edges cleanly
                                    n_sup = sum(
                                        1 for p in out_pts if abs(float((p - vs.co).dot(n_loc))) <= 0.00025
                                    )
                                    if n_sup >= 4:
                                        local_planes.append(n_loc)
                            fn = bm.faces[fi].normal
                            if local_planes:
                                # Pick best-matching supported outer rim plane for this face
                                best_ang = min(
                                    math.degrees(math.acos(max(-1.0, min(1.0, float(fn.dot(nl))))))
                                    for nl in local_planes
                                )
                                if best_ang > ring_tilt:
                                    ring_tilt = best_ang
                            elif abs(float(f_out.normal.dot(n_axis))) < 0.25:
                                # Fold-crossing transition rim face: verify zero radial funnel tilt (`fn . f_out == 0`)
                                rad_tilt = math.degrees(math.asin(min(1.0, abs(float(fn.dot(f_out.normal))))))
                                if rad_tilt > ring_tilt:
                                    ring_tilt = rad_tilt

                    if ring_tilt > worst_tilt_overall:
                        worst_tilt_overall = ring_tilt
                        worst_tilt_fis = list(ring_fis)

            tags = classify_shell_rim_alignment(
                0.0 if exempt_tilt else worst_tilt_overall,
                1.0 if exempt_ratio else worst_ratio_overall,
                solidify_mode=None,
                max_rim_tilt_deg=max_rim_tilt_deg,
                max_wall_ratio=max_wall_ratio,
            )
            if "rim_tilt" in tags:
                t_fcs = [bm.faces[fi] for fi in worst_tilt_fis if 0 <= fi < len(bm.faces)]
                tz_id, tz_lbl = dominant_zone_for_faces(ob, bm, t_fcs) if t_fcs else (0, "")
                t_cen, t_bbox = faces_world_centroid_and_bbox_mm(t_fcs) if t_fcs else ([0.0, 0.0, 0.0], None)
                t_tag = format_zone_tag(tz_lbl, t_cen) if t_fcs else ""
                if t_fcs:
                    emit_diagnostic(
                        audit="shell-rim-alignment-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=tz_lbl,
                        zone_ids=[tz_id] if tz_id > 0 else [],
                        count=len(t_fcs),
                        centroid_mm=t_cen,
                        bbox_mm=t_bbox,
                        detail=f"skewed hollow shell end rim (max_rim_tilt={worst_tilt_overall:.1f} deg)",
                    )
                obj_issues.append(
                    f"skewed hollow shell end rim (max_rim_tilt={worst_tilt_overall:.1f} deg > {max_rim_tilt_deg:.1f} deg — "
                    f"project outer & inner rims coplanar via vflib.quadflow.project_rim_ring_coplanar or Complex Solidify boundary='FLAT'!)"
                    + t_tag
                )
            if "wall_thickness_ratio" in tags:
                r_fcs = [bm.faces[fi] for fi in worst_ratio_fis if 0 <= fi < len(bm.faces)]
                rz_id, rz_lbl = dominant_zone_for_faces(ob, bm, r_fcs) if r_fcs else (0, "")
                r_cen, r_bbox = faces_world_centroid_and_bbox_mm(r_fcs) if r_fcs else ([0.0, 0.0, 0.0], None)
                r_tag = format_zone_tag(rz_lbl, r_cen) if r_fcs else ""
                if r_fcs:
                    emit_diagnostic(
                        audit="shell-rim-alignment-audit",
                        severity="error",
                        obj_name=ob.name,
                        zone=rz_lbl,
                        zone_ids=[rz_id] if rz_id > 0 else [],
                        count=len(r_fcs),
                        centroid_mm=r_cen,
                        bbox_mm=r_bbox,
                        detail=f"uneven hollow shell wall thickness ({worst_wall_mm[0]:.2f}..{worst_wall_mm[1]:.2f} mm, ratio={worst_ratio_overall:.2f}x)",
                    )
                obj_issues.append(
                    f"uneven hollow shell wall thickness ({worst_wall_mm[0]:.2f}..{worst_wall_mm[1]:.2f} mm, "
                    f"ratio={worst_ratio_overall:.2f}x > {max_wall_ratio:.2f}x — compute exact perpendicular inner profile "
                    f"via vflib.quadflow.build_even_thickness_hollow_shell_profile!)"
                    + r_tag
                )
        finally:
            bm.free()

        if obj_issues:
            violations.append(
                f"SHELL RIM / SOLIDIFY FAILURE on '{ob.name}': " + "; ".join(obj_issues)
            )

    return violations


def classify_cylinder_twist_and_warp(
    max_quad_warp_deg: float,
    max_axial_twist_deg: float,
    max_ring_angle_ratio: float,
    *,
    max_allowed_quad_warp_deg: float = 28.0,
    max_allowed_axial_twist_deg: float = 22.0,
    max_allowed_angle_ratio: float = 2.4,
) -> list[str]:
    """Pure-Python classifier for `audit_cylinder_twist_and_circularity` (testable without Blender)."""
    tags: list[str] = []
    if float(max_quad_warp_deg) > float(max_allowed_quad_warp_deg):
        tags.append("warped_quad")
    if float(max_axial_twist_deg) > float(max_allowed_axial_twist_deg):
        tags.append("cylinder_axial_twist")
    if float(max_ring_angle_ratio) > float(max_allowed_angle_ratio):
        tags.append("clustered_ring_angles")
    return tags


def audit_cylinder_twist_and_circularity(
    objs,
    *,
    max_quad_warp_deg: float = 28.0,
    max_axial_twist_deg: float = 22.0,
    max_ring_angle_ratio: float = 2.4,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching warped/sheared hard-surface quads and corkscrew-twisted or
    lopsided cylindrical bosses/tubes across ALL Velum Forge categories (weapons, vehicles, CAD, arch, props, UGC).

    Flags:
      1. Non-planar warped quads (`dihedral warp > max_quad_warp_deg`) on rigid hard-surface meshes (catches
         twisted transitions, sheared boss bases, and mismatched ring alignments!).
      2. Corkscrew-twisted cylindrical/boss side quads (`axial circumferential shear > max_axial_twist_deg`
         between consecutive rings of a smooth-shaded cylindrical loft!).
      3. Severely clustered angular spacing (`max_dtheta / min_dtheta > max_ring_angle_ratio`) on closed
         smooth-shaded circular rings (`>= 8` verts, radial uniformity `< 15%` — catches mapping non-uniform
         rectangular boundary corners directly onto a 3D circular cylinder!).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
    ]
    if not meshes:
        return []

    violations: list[str] = []
    seen_tw_protos: set[tuple] = set()
    for ob in meshes:
        if (
            bool(ob.get("vf_exempt_cylinder_twist"))
            or bool(ob.get("vf_is_3d_text"))
            or bool(ob.get("vf_font_text"))
        ):
            continue
        is_organic = _is_organic_or_deforming_surface(ob)
        tw_pkey = (
            ob.data.as_pointer(),
            round(abs(float(ob.scale.x)), 4),
            round(abs(float(ob.scale.y)), 4),
            round(abs(float(ob.scale.z)), 4),
            bool(is_organic),
        )
        if tw_pkey in seen_tw_protos:
            continue
        seen_tw_protos.add(tw_pkey)
        bm = _world_bmesh(ob)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            bm.normal_update()

            worst_warp = 0.0
            warped_count = 0
            warped_faces = []
            # 1. Non-planar warped quad check on rigid hard-surface meshes
            if not is_organic:
                for f in bm.faces:
                    if len(f.verts) != 4 or f.calc_area() < 1e-7:
                        continue
                    p0, p1, p2, p3 = (v.co for v in f.verts)
                    e_min = min((p1 - p0).length, (p2 - p1).length, (p3 - p2).length, (p0 - p3).length)
                    if e_min < 0.0005:
                        continue
                    n1 = (p1 - p0).cross(p2 - p0)
                    n2 = (p2 - p0).cross(p3 - p0)
                    if n1.length < 1e-10 or n2.length < 1e-10:
                        continue
                    dot_a = max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))
                    warp_a = math.degrees(math.acos(dot_a))
                    # Check alternate diagonal as well (take min dihedral of the two triangulations)
                    n3 = (p2 - p1).cross(p3 - p1)
                    n4 = (p3 - p1).cross(p0 - p1)
                    if n3.length > 1e-10 and n4.length > 1e-10:
                        dot_b = max(-1.0, min(1.0, float(n3.normalized().dot(n4.normalized()))))
                        warp_b = math.degrees(math.acos(dot_b))
                        warp = min(warp_a, warp_b)
                    else:
                        warp = warp_a
                    if warp > float(max_quad_warp_deg):
                        warped_count += 1
                        warped_faces.append(f)
                        if warp > worst_warp:
                            worst_warp = warp

            # 2. Smooth-shaded cylindrical ring uniformity & axial corkscrew twist check
            #    Identify smooth-shaded ring edges (both adjacent faces smooth & dihedral < 48 deg)
            #    and closed planar loops of >= 8 vertices with near-constant radius!
            worst_twist = 0.0
            worst_ang_ratio = 1.0
            worst_ring_ctr = None
            worst_ring_faces = []
            # Group smooth-shaded edges into planar rings sharing an axial coordinate (X, Y, or Z)
            # or general plane normal across smooth quad strips
            cand_rings: list[tuple[list[Any], Vector, Vector]] = []
            visited_ring_edges: set[int] = set()
            for e0 in bm.edges:
                if e0.index in visited_ring_edges or len(e0.link_faces) != 2:
                    continue
                f0, f1 = e0.link_faces[0], e0.link_faces[1]
                if not (f0.smooth or f1.smooth):
                    continue
                # Skip flat cap interior chords (both adjacent faces coplanar & flat-shaded)
                if not f0.smooth and not f1.smooth:
                    continue
                if f0.normal.length > 0.5 and f1.normal.length > 0.5:
                    if float(f0.normal.dot(f1.normal)) > 0.9995 and not (f0.smooth and f1.smooth):
                        continue
                # Must be a quad-strip ring edge (not a flat cap chord inside a non-smooth cap)
                if len(f0.verts) != 4 and len(f1.verts) != 4:
                    continue
                # Walk TRUE topological quad-strip ring: at each vertex, step ONLY to an edge
                # that shares NO face with `prev_e` (topologically impossible to turn onto an axial spoke,
                # bevel diagonal, or flat cap chord!).
                v_a, v_b = e0.verts[0], e0.verts[1]
                loop_vs = [v_a, v_b]
                loop_es = [e0]
                cur_v = v_b
                prev_v = v_a
                ok_loop = False
                for _ in range(96):
                    d_prev = cur_v.co - prev_v.co
                    if d_prev.length < 1e-7:
                        break
                    d_prev_u = d_prev.normalized()
                    prev_e = loop_es[-1]
                    prev_faces = set(prev_e.link_faces)
                    best_e = None
                    best_dot = math.cos(math.radians(60.0))
                    for ne in cur_v.link_edges:
                        if ne is prev_e or len(ne.link_faces) != 2:
                            continue
                        nf0, nf1 = ne.link_faces[0], ne.link_faces[1]
                        if not (nf0.smooth or nf1.smooth):
                            continue
                        # Topological quad-loop rule: next ring edge MUST NOT share a face with `prev_e`!
                        if (nf0 in prev_faces) or (nf1 in prev_faces):
                            continue
                        nv = ne.other_vert(cur_v)
                        dv = nv.co - cur_v.co
                        if dv.length < 1e-7:
                            continue
                        dp = float(dv.normalized().dot(d_prev_u))
                        if dp > best_dot:
                            best_dot = dp
                            best_e = ne
                    if best_e is None:
                        break
                    nxt_v = best_e.other_vert(cur_v)
                    loop_es.append(best_e)
                    if nxt_v is v_a:
                        ok_loop = True
                        break
                    if nxt_v in loop_vs:
                        break
                    loop_vs.append(nxt_v)
                    prev_v, cur_v = cur_v, nxt_v

                for le in loop_es:
                    visited_ring_edges.add(le.index)
                if not ok_loop or len(loop_vs) < 8:
                    continue

                # Compute best-fit ring plane via Newell normal & check strict ring planarity
                pts = [v.co for v in loop_vs]
                n_ring = Vector((0.0, 0.0, 0.0))
                nl = len(pts)
                for k in range(nl):
                    pa, pb = pts[k], pts[(k + 1) % nl]
                    n_ring.x += (pa.y - pb.y) * (pa.z + pb.z)
                    n_ring.y += (pa.z - pb.z) * (pa.x + pb.x)
                    n_ring.z += (pa.x - pb.x) * (pa.y + pb.y)
                if n_ring.length < 1e-9:
                    continue
                n_ring.normalize()
                ctr = sum(pts, Vector((0.0, 0.0, 0.0))) / float(nl)
                max_oop = max(abs(float((p - ctr).dot(n_ring))) for p in pts)
                if max_oop > 0.00035:
                    continue
                # Verify every ring edge actually lies on a lateral cylinder/boss ring (at least one adjacent
                # face is smooth AND roughly perpendicular to `n_ring`, i.e., |f.normal . n_ring| < 0.75!)
                if not all(
                    any(lf.smooth and abs(float(lf.normal.dot(n_ring))) < 0.78 for lf in le.link_faces)
                    for le in loop_es
                ):
                    continue
                # Check if ring is truly circular (both vertices AND edge midpoints lie on the circle!
                # A rectangle's 4 corners share one circumradius, but its edge midpoints dip to `W/L << 0.80`!)
                radii = [((p - ctr) - n_ring * float((p - ctr).dot(n_ring))).length for p in pts]
                r_min, r_max = min(radii), max(radii)
                if r_min < 0.0010 or (r_max / max(r_min, 1e-9)) > 1.12:
                    continue
                mid_radii = [
                    (((0.5 * (pts[k] + pts[(k + 1) % nl])) - ctr) - n_ring * float(((0.5 * (pts[k] + pts[(k + 1) % nl])) - ctr).dot(n_ring))).length
                    for k in range(nl)
                ]
                if min(mid_radii) / max(r_max, 1e-9) < 0.84:
                    continue
                # Verify angular spacing uniformity around the circular ring (skip if non-monotonic cap chord!)
                ref_u = Vector((1.0, 0.0, 0.0)) if abs(n_ring.x) < 0.9 else Vector((0.0, 1.0, 0.0))
                eu = n_ring.cross(ref_u).normalized()
                ev = n_ring.cross(eu).normalized()
                angs = [math.atan2(float((p - ctr).dot(ev)), float((p - ctr).dot(eu))) for p in pts]
                signed_dths = [(angs[(k + 1) % nl] - angs[k] + math.pi) % (2.0 * math.pi) - math.pi for k in range(nl)]
                # Only evaluate strictly monotone closed rings (total winding == ±2*pi)
                if abs(abs(sum(signed_dths)) - 2.0 * math.pi) > 0.25:
                    continue
                dths = [abs(da) for da in signed_dths]
                # Skip flat-sided chamfered rectangular/square bars (e.g. a hammer arm with collinear flat sides
                # `turn < 2.5 deg` meeting at tiny 45-deg corner chamfers), NOT warped circular bosses!
                pts2 = [(float((p - ctr).dot(eu)), float((p - ctr).dot(ev))) for p in pts]
                flat_collinear_verts = 0
                for k in range(nl):
                    p_prev, p_cur, p_next = pts2[(k - 1) % nl], pts2[k], pts2[(k + 1) % nl]
                    v1x, v1y = p_cur[0] - p_prev[0], p_cur[1] - p_prev[1]
                    v2x, v2y = p_next[0] - p_cur[0], p_next[1] - p_cur[1]
                    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
                    if l1 > 1e-8 and l2 > 1e-8:
                        cd = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
                        if math.degrees(math.acos(cd)) < 2.5:
                            flat_collinear_verts += 1
                if flat_collinear_verts >= 2 and min(dths) < math.radians(12.0) and max(dths) > math.radians(34.0):
                    continue
                min_dt, max_dt = min(dths), max(dths)
                if min_dt > 1e-5:
                    ratio_dt = max_dt / min_dt
                    if ratio_dt > worst_ang_ratio:
                        worst_ang_ratio = ratio_dt
                        if ratio_dt > float(max_ring_angle_ratio):
                            worst_ring_ctr = ctr.copy()
                            worst_ring_faces = list({f for le in loop_es for f in le.link_faces})

                # Check axial corkscrew twist on adjacent smooth quads stepping smoothly off this circular ring
                # (skip faces separated across a sharp >= 38 deg machined base-collar crease where `not le.smooth`,
                # e.g., a square-to-circle mounting pad beneath a cylindrical boss or column plinth!).
                # Measure each adjacent ring's azimuth relative to its OWN centerline `ctr_out` per side (`+n_ring` / `-n_ring`)
                # so smooth curved pipe/duct elbows (where the centerline translates sideways) have ~0 deg twist while
                # genuine corkscrew-twisted cylinders or curved pipes are caught accurately!
                ring_vset = set(loop_vs)
                side_quads: dict[int, list[Any]] = {1: [], -1: []}
                for f_adj in {f for le in loop_es if le.smooth for f in le.link_faces}:
                    if not f_adj.smooth or len(f_adj.verts) != 4:
                        continue
                    in_r = [v for v in f_adj.verts if v in ring_vset]
                    out_r = [v for v in f_adj.verts if v not in ring_vset]
                    if len(in_r) != 2 or len(out_r) != 2:
                        continue
                    s_dot = float((f_adj.calc_center_median() - ctr).dot(n_ring))
                    side_quads[1 if s_dot >= 0.0 else -1].append((f_adj, in_r, out_r))

                for _side_sgn, q_list in side_quads.items():
                    if not q_list:
                        continue
                    side_out_vs = list({v for _, _, _or in q_list for v in _or})
                    # Only shift to adjacent ring centerline `ctr_out` when the smooth quad strip wraps the FULL 360-deg ring
                    # (e.g. a smooth bent pipe/duct elbow); partial/interrupted side strips are asymmetric so keep `ctr`!
                    ctr_out = (
                        sum((v.co for v in side_out_vs), Vector((0.0, 0.0, 0.0))) / float(len(side_out_vs))
                        if len(side_out_vs) == nl
                        else ctr
                    )
                    for f_adj, in_r, out_r in q_list:
                        # For each axial spoke connecting `v_in -> v_out`, measure circumferential angular twist
                        for v_in in in_r:
                            for fe in f_adj.edges:
                                if v_in in fe.verts:
                                    ov = fe.other_vert(v_in)
                                    if ov in out_r:
                                        d_ax = ov.co - v_in.co
                                        d_len = d_ax.length
                                        ax_h = abs(float(d_ax.dot(n_ring)))
                                        # Require genuine axial cylinder wall spoke (skip flat radial steps AND >=63 deg
                                        # perpendicular side-branch T-junctions such as pipe branches or flip-cap stems!)
                                        if ax_h < 0.0004 or d_len < 1e-6 or (ax_h / d_len) < 0.45:
                                            continue
                                        p_in_2 = (v_in.co - ctr) - n_ring * float((v_in.co - ctr).dot(n_ring))
                                        p_ou_2 = (ov.co - ctr_out) - n_ring * float((ov.co - ctr_out).dot(n_ring))
                                        if p_in_2.length > 0.0008 and p_ou_2.length > 0.0008:
                                            c_dot = max(-1.0, min(1.0, float(p_in_2.normalized().dot(p_ou_2.normalized()))))
                                            tw_deg = math.degrees(math.acos(c_dot))
                                            # Only flag genuine circumferential skew (not a tiny 1-seg transition)
                                            if tw_deg > worst_twist:
                                                worst_twist = tw_deg
                                                if tw_deg > float(max_axial_twist_deg):
                                                    worst_ring_ctr = ctr.copy()
                                                    worst_ring_faces = [f_adj] + list({f for le in loop_es for f in le.link_faces})

            tags = classify_cylinder_twist_and_warp(
                worst_warp,
                worst_twist,
                worst_ang_ratio,
                max_allowed_quad_warp_deg=max_quad_warp_deg,
                max_allowed_axial_twist_deg=max_axial_twist_deg,
                max_allowed_angle_ratio=max_ring_angle_ratio,
            )
            if tags:
                parts_msg = []
                if "warped_quad" in tags:
                    parts_msg.append(
                        f"{warped_count} non-planar warped quad(s) (max_warp={worst_warp:.1f} deg > {max_quad_warp_deg:.1f} deg)"
                    )
                if "cylinder_axial_twist" in tags:
                    parts_msg.append(
                        f"corkscrew-twisted circular boss/tube wall (axial_twist={worst_twist:.1f} deg > {max_axial_twist_deg:.1f} deg)"
                    )
                if "clustered_ring_angles" in tags:
                    parts_msg.append(
                        f"non-uniform clustered circular ring (max/min dtheta={worst_ang_ratio:.2f}x > {max_ring_angle_ratio:.2f}x)"
                    )
                diag_faces = worst_ring_faces if worst_ring_faces else warped_faces
                cz_id, cz_lbl = dominant_zone_for_faces(ob, bm, diag_faces)
                if worst_ring_ctr is not None:
                    c_cen = world_pt_to_mm(worst_ring_ctr)
                    _, c_bbox = faces_world_centroid_and_bbox_mm(diag_faces)
                else:
                    c_cen, c_bbox = faces_world_centroid_and_bbox_mm(diag_faces)
                violations.append(
                    f"CYLINDER TWIST / WARPED BOSS FAILURE on '{ob.name}': "
                    + "; ".join(parts_msg)
                    + " — extrude circular bosses with vflib.quadflow.extrude_circular_boss_from_planar_loop / extrude_circular_boss_from_curved_grid!"
                    + format_zone_tag(cz_lbl, c_cen)
                )
                emit_diagnostic(
                    audit="cylinder-twist-audit",
                    severity="error",
                    obj_name=ob.name,
                    zone=cz_lbl,
                    zone_ids=[cz_id] if cz_id > 0 else [],
                    count=max(1, warped_count),
                    centroid_mm=c_cen,
                    bbox_mm=c_bbox,
                    detail="; ".join(parts_msg),
                )
        finally:
            bm.free()

    return violations
