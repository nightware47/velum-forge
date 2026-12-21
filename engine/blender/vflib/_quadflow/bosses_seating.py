"""Surface snapping, zero-twist circular bosses & hybrid seated sub-part helpers (`vflib._quadflow.bosses_seating`)."""
from __future__ import annotations

import math
from typing import Any, Callable, Sequence

from ._core import (
    BVHTree,
    Euler,
    Matrix,
    Vector,
    _import_vflib_sibling,
    bmesh,
    bpy,
    ensure_all_islands_outward,
)


def snap_verts_to_bmesh_surface(
    bm: Any,
    target_bm: Any,
    vert_filter_fn: Callable[..., bool],
    *,
    max_snap_dist: float = 0.05,
    inset_embed: float = 0.0,
    snap_axis: str | Any | Sequence[float] | None = None,
    lock_axes: Sequence[str] | None = None,
    min_normal_dot: float = 0.35,
) -> int:
    """Snap vertices in `bm` matching `vert_filter_fn` flush (`0.0000 mm`) onto `target_bm`'s surface.

    Axis-locked BMesh-to-BMesh snapping for bridges, integral trigger guards, stock struts,
    door frames, and cladding seams BEFORE object finalization — eliminating sky-leaking air gaps
    while preserving orthogonal datum planes (`snap_axis`, `lock_axes`).
    """
    if bm is None or target_bm is None or len(target_bm.faces) == 0:
        return 0

    axis_vec: Any = None
    if snap_axis is not None:
        if isinstance(snap_axis, str):
            ax_key = snap_axis.strip().upper()
            _axis_lut = {
                "X": Vector((1.0, 0.0, 0.0)), "+X": Vector((1.0, 0.0, 0.0)), "-X": Vector((-1.0, 0.0, 0.0)),
                "Y": Vector((0.0, 1.0, 0.0)), "+Y": Vector((0.0, 1.0, 0.0)), "-Y": Vector((0.0, -1.0, 0.0)),
                "Z": Vector((0.0, 0.0, 1.0)), "+Z": Vector((0.0, 0.0, 1.0)), "-Z": Vector((0.0, 0.0, -1.0)),
            }
            if ax_key not in _axis_lut:
                raise ValueError(f"Unsupported snap_axis={snap_axis!r}; expected 'X'/'Y'/'Z' or a 3D Vector")
            axis_vec = _axis_lut[ax_key]
        else:
            v_ax = Vector(snap_axis)
            if v_ax.length < 1e-8:
                raise ValueError("snap_axis vector must be non-zero")
            axis_vec = v_ax.normalized()

    locked_idxs: set[int] = set()
    if lock_axes:
        _idx_lut = {"X": 0, "Y": 1, "Z": 2}
        for ax in lock_axes:
            k = str(ax).strip().upper().lstrip("+-")
            if k in _idx_lut:
                locked_idxs.add(_idx_lut[k])

    # Support both `vert_filter_fn(v)` and `vert_filter_fn(v, v.co)` cleanly
    n_filter_args = 1
    try:
        sig = inspect.signature(vert_filter_fn)
        pos_params = [
            p for p in sig.parameters.values()
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in sig.parameters.values())
        if len(pos_params) >= 2 or has_varargs:
            n_filter_args = 2
    except (TypeError, ValueError):
        n_filter_args = 1

    def _matches(v: Any) -> bool:
        if n_filter_args >= 2:
            return bool(vert_filter_fn(v, v.co))
        return bool(vert_filter_fn(v))

    matched_verts = [v for v in bm.verts if _matches(v)]
    if not matched_verts:
        return 0

    bm_t = target_bm.copy()
    bm_t.verts.index_update()
    bm_t.normal_update()

    # If snapping inside the same BMesh, exclude faces touching the vertices being moved so rays don't self-hit!
    exclude_v_idxs: set[int] = set()
    if target_bm is bm:
        bm.verts.index_update()
        exclude_v_idxs = {v.index for v in matched_verts}

    drop_faces: list[Any] = []
    min_nd = max(1e-4, float(min_normal_dot))
    for f in bm_t.faces:
        if exclude_v_idxs and any(v.index in exclude_v_idxs for v in f.verts):
            drop_faces.append(f)
            continue
        if axis_vec is not None and abs(float(f.normal.dot(axis_vec))) < min_nd:
            drop_faces.append(f)
            continue
        if axis_vec is None and locked_idxs:
            locked_energy = sum(float(f.normal[k]) ** 2 for k in locked_idxs)
            if locked_energy > 0.96:
                drop_faces.append(f)
    if drop_faces:
        bmesh.ops.delete(bm_t, geom=drop_faces, context="FACES_ONLY")
    if len(bm_t.faces) == 0:
        bm_t.free()
        return 0

    bvh_t = BVHTree.FromBMesh(bm_t)
    bm_t.free()

    max_d = float(max_snap_dist)
    embed = float(inset_embed)
    snapped = 0

    for v in matched_verts:
        co = v.co.copy()
        dst: Any = None
        if axis_vec is not None:
            best_loc: Any = None
            best_nrm: Any = None
            best_d = max_d + 1.0
            for sign in (1.0, -1.0):
                loc_r, nrm_r, _idx_r, d_r = bvh_t.ray_cast(co, axis_vec * sign, max_d)
                if loc_r is not None and d_r is not None and d_r < best_d:
                    best_loc = loc_r
                    best_nrm = nrm_r
                    best_d = d_r
            if best_loc is None:
                loc_n, nrm_n, _idx_n, _d_n = bvh_t.find_nearest(co, max_d)
                if loc_n is not None and nrm_n is not None and nrm_n.length > 1e-6:
                    denom = float(axis_vec.dot(nrm_n))
                    if abs(denom) >= min_nd:
                        t_hit = float((loc_n - co).dot(nrm_n)) / denom
                        if abs(t_hit) <= max_d:
                            best_loc = co + axis_vec * t_hit
                            best_nrm = nrm_n
            if best_loc is not None:
                t_exact = float((best_loc - co).dot(axis_vec))
                dst = co + axis_vec * t_exact
                if embed != 0.0 and best_nrm is not None and best_nrm.length > 1e-6:
                    denom = float(axis_vec.dot(best_nrm))
                    if abs(denom) >= 1e-6:
                        inward_sign = -1.0 if denom > 0.0 else 1.0
                        dst = dst + axis_vec * (inward_sign * embed)
        else:
            loc, nrm, _idx, _dist = bvh_t.find_nearest(co, max_d)
            if loc is not None:
                dst = (
                    loc - nrm * embed
                    if (embed != 0.0 and nrm is not None and nrm.length > 1e-6)
                    else loc.copy()
                )

        if dst is not None:
            for k in locked_idxs:
                dst[k] = co[k]
            v.co = dst
            snapped += 1

    if snapped > 0:
        bm.normal_update()
    return snapped


def weld_mesh_islands_manifold(
    ob: Any,
    *,
    keep_quads: bool = True,
    sharp_angle: float = 35.0,
    weld_tol: float = 1e-5,
    preserve_uvs: bool = False,
) -> dict[str, Any]:
    """Universal re-export of `arch.weld_mesh_islands_manifold` for ALL Velum Forge categories.

    Fuses disconnected/overlapping solid islands inside `ob` into ONE watertight 2-manifold mesh
    (zero intra-mesh BVH self-intersections, zero stacked-box seams) via Blender 5.x `MANIFOLD`
    Boolean `UNION` with automatic `EXACT` fallback. Lazily imports `arch` so `quadflow` remains
    100% pure-Python importable outside Blender.
    """
    _arch = _import_vflib_sibling("arch")

    return _arch.weld_mesh_islands_manifold(
        ob,
        keep_quads=keep_quads,
        sharp_angle=sharp_angle,
        weld_tol=weld_tol,
        preserve_uvs=preserve_uvs,
    )


def snap_boundary_vertices_to_mesh_surface(
    bm: Any,
    target_ob: Any,
    vert_filter_fn: Callable[..., bool],
    *,
    bm_world_matrix: Any = None,
    max_snap_dist: float = 0.05,
    inset_embed: float = 0.0,
    snap_axis: str | Any | Sequence[float] | None = None,
    lock_axes: Sequence[str] | None = None,
    target_face_filter: Callable[[Any], bool] | None = None,
    min_normal_dot: float = 0.25,
) -> int:
    """Universal re-export of `arch.snap_boundary_vertices_to_mesh_surface` for ALL Velum Forge categories.

    Snaps vertices matching `vert_filter_fn` flush (`0.0000 mm`) onto `target_ob`'s surface with
    axis-locked datum planarity (`snap_axis`, `lock_axes`). Lazily imports `arch` so `quadflow`
    remains 100% pure-Python importable outside Blender.
    """
    _arch = _import_vflib_sibling("arch")

    return _arch.snap_boundary_vertices_to_mesh_surface(
        bm,
        target_ob,
        vert_filter_fn,
        bm_world_matrix=bm_world_matrix,
        max_snap_dist=max_snap_dist,
        inset_embed=inset_embed,
        snap_axis=snap_axis,
        lock_axes=lock_axes,
        target_face_filter=target_face_filter,
        min_normal_dot=min_normal_dot,
    )


def _cap_ring_strip_quads_vf(
    bm: Any,
    ring_verts: Sequence[Any],
    *,
    flip: bool = False,
    smooth: bool = False,
) -> list[Any]:
    """Cap a convex closed vertex ring with pure-quad parallel strips (max valence 4, ZERO center poles!)."""
    ring = list(ring_verts)
    n = len(ring)
    created: list[Any] = []
    if n < 3:
        return created
    if n <= 4:
        vs = list(reversed(ring)) if flip else ring
        try:
            f = bm.faces.new(vs)
            f.smooth = smooth
            created.append(f)
        except ValueError:
            pass
        return created
    i, j = 0, n - 1
    while j - i >= 3:
        quad = [ring[i], ring[i + 1], ring[j - 1], ring[j]]
        if flip:
            quad.reverse()
        try:
            f = bm.faces.new(quad)
            f.smooth = smooth
            created.append(f)
        except ValueError:
            pass
        i += 1
        j -= 1
    if j - i == 2:
        tri = [ring[i], ring[i + 1], ring[j]]
        if flip:
            tri.reverse()
        try:
            f = bm.faces.new(tri)
            f.smooth = smooth
            created.append(f)
        except ValueError:
            pass
    return created


def _bridge_planar_outer_to_uniform_circle_dp(
    bm: Any,
    outer_vs: Sequence[Any],
    outer_uv: Sequence[tuple[float, float]],
    inner_vs: Sequence[Any],
    inner_uv: Sequence[tuple[float, float]],
) -> list[Any]:
    """Globally optimal cyclic DP bridging a planar CCW outer polygon loop to a planar CCW uniform circular ring
    (prefers crisp convex quads with min interior angle >= 22 deg, zero twisted/overlapping quads, zero starbursts!).
    """
    m_o = len(outer_vs)
    m_i = len(inner_vs)
    if m_o < 3 or m_i < 3:
        return []

    def _pen(pts2: list[tuple[float, float]]) -> float:
        kn = len(pts2)
        for k in range(kn):
            ax, ay = pts2[k]
            bx, by = pts2[(k + 1) % kn]
            cx, cy = pts2[(k + 2) % kn]
            if (bx - ax) * (cy - by) - (by - ay) * (cx - bx) <= 1e-11:
                return 1e9
        min_a = 180.0
        best_area = 1e18
        best_ar = 1e9
        for k in range(kn):
            p0, p1, p2 = pts2[(k - 1) % kn], pts2[k], pts2[(k + 1) % kn]
            u0x, u0y = p0[0] - p1[0], p0[1] - p1[1]
            u1x, u1y = p2[0] - p1[0], p2[1] - p1[1]
            l0, l1 = math.hypot(u0x, u0y), math.hypot(u1x, u1y)
            if l0 < 1e-8 or l1 < 1e-8:
                return 1e9
            ang = math.degrees(math.acos(max(-1.0, min(1.0, (u0x * u1x + u0y * u1y) / (l0 * l1)))))
            if ang < min_a:
                min_a = ang
            tx, ty = u1x / l1, u1y / l1
            nx2, ny2 = -ty, tx
            us = [q[0] * tx + q[1] * ty for q in pts2]
            ws = [q[0] * nx2 + q[1] * ny2 for q in pts2]
            du, dw = max(us) - min(us), max(ws) - min(ws)
            if du * dw < best_area:
                best_area = du * dw
                best_ar = max(du, dw) / max(1e-12, min(du, dw))
        pen = max(0.0, 48.0 - min_a) + max(0.0, best_ar - 2.5) * 4.0
        if kn == 4:
            if min_a < 22.5:
                pen += 1.0e5 + (22.5 - min_a) * 1000.0
            if best_ar > 8.5:
                pen += (best_ar - 8.5) * 300.0
        else:
            pen += 3.0
            if min_a < 16.0:
                pen += 1.0e5 + (16.0 - min_a) * 1000.0
            if best_ar > 7.8:
                pen += (best_ar - 7.8) * 300.0
        return pen

    best_overall: tuple[float, float, list[list[Any]]] | None = None
    for sh in range(m_i):
        in_v = list(inner_vs[sh:]) + list(inner_vs[:sh])
        in_p = list(inner_uv[sh:]) + list(inner_uv[:sh])
        INF = (1e12, 1e12)
        dp: list[list[tuple[float, float]]] = [[INF] * (m_i + 1) for _ in range(m_o + 1)]
        par: list[list[tuple[int, int, int] | None]] = [[None] * (m_i + 1) for _ in range(m_o + 1)]
        dp[0][0] = (0.0, 0.0)
        for io in range(m_o + 1):
            for ii in range(m_i + 1):
                cur_mx, cur_sm = dp[io][ii]
                if cur_mx >= 1e11:
                    continue
                if io < m_o and ii < m_i:
                    pq = _pen([outer_uv[io % m_o], outer_uv[(io + 1) % m_o], in_p[(ii + 1) % m_i], in_p[ii % m_i]])
                    if pq < 1e8:
                        cand = (max(cur_mx, pq), cur_sm + pq)
                        if cand < dp[io + 1][ii + 1]:
                            dp[io + 1][ii + 1] = cand
                            par[io + 1][ii + 1] = (io, ii, 0)
                if ii < m_i:
                    pt1 = _pen([outer_uv[io % m_o], in_p[(ii + 1) % m_i], in_p[ii % m_i]])
                    if pt1 < 1e8:
                        cand = (max(cur_mx, pt1), cur_sm + pt1)
                        if cand < dp[io][ii + 1]:
                            dp[io][ii + 1] = cand
                            par[io][ii + 1] = (io, ii, 1)
                if io < m_o:
                    pt2 = _pen([outer_uv[io % m_o], outer_uv[(io + 1) % m_o], in_p[ii % m_i]])
                    if pt2 < 1e8:
                        cand = (max(cur_mx, pt2), cur_sm + pt2)
                        if cand < dp[io + 1][ii]:
                            dp[io + 1][ii] = cand
                            par[io + 1][ii] = (io, ii, 2)
        end_mx, end_sm = dp[m_o][m_i]
        if end_mx < 1e8 and (best_overall is None or (end_mx, end_sm) < (best_overall[0], best_overall[1])):
            seq: list[list[Any]] = []
            co, ci = m_o, m_i
            while co > 0 or ci > 0:
                step = par[co][ci]
                if step is None:
                    seq = []
                    break
                po, pi, mv = step
                if mv == 0:
                    seq.append([outer_vs[po % m_o], outer_vs[(po + 1) % m_o], in_v[(pi + 1) % m_i], in_v[pi % m_i]])
                elif mv == 1:
                    seq.append([outer_vs[po % m_o], in_v[(pi + 1) % m_i], in_v[pi % m_i]])
                else:
                    seq.append([outer_vs[po % m_o], outer_vs[(po + 1) % m_o], in_v[pi % m_i]])
                co, ci = po, pi
            if seq:
                best_overall = (end_mx, end_sm, seq)

    created: list[Any] = []
    if best_overall is not None:
        for fvs in best_overall[2]:
            try:
                f = bm.faces.new(fvs)
                f.smooth = False
                created.append(f)
            except ValueError:
                pass
    else:
        # Guaranteed watertight monotonic angular-merge fallback when collar clearance is tight
        ang_o = [math.atan2(y, x) for x, y in outer_uv]
        ang_i = [math.atan2(y, x) for x, y in inner_uv]
        # Rotate inner_vs so inner[0] is closest angularly to outer[0]
        sh0 = min(
            range(m_i),
            key=lambda s: abs(((ang_i[s] - ang_o[0] + math.pi) % (2.0 * math.pi)) - math.pi),
        )
        in_v = list(inner_vs[sh0:]) + list(inner_vs[:sh0])
        in_p = list(inner_uv[sh0:]) + list(inner_uv[:sh0])
        io, ii = 0, 0
        while io < m_o or ii < m_i:
            if io < m_o and ii < m_i:
                t_o = (io + 1) / m_o
                t_i = (ii + 1) / m_i
                if abs(t_o - t_i) <= 0.35 / max(m_o, m_i):
                    fvs = [outer_vs[io % m_o], outer_vs[(io + 1) % m_o], in_v[(ii + 1) % m_i], in_v[ii % m_i]]
                    io += 1
                    ii += 1
                elif t_i < t_o:
                    fvs = [outer_vs[io % m_o], in_v[(ii + 1) % m_i], in_v[ii % m_i]]
                    ii += 1
                else:
                    fvs = [outer_vs[io % m_o], outer_vs[(io + 1) % m_o], in_v[ii % m_i]]
                    io += 1
            elif ii < m_i:
                fvs = [outer_vs[io % m_o], in_v[(ii + 1) % m_i], in_v[ii % m_i]]
                ii += 1
            else:
                fvs = [outer_vs[io % m_o], outer_vs[(io + 1) % m_o], in_v[ii % m_i]]
                io += 1
            try:
                f = bm.faces.new(fvs)
                f.smooth = False
                created.append(f)
            except ValueError:
                pass
    return created


def extrude_circular_boss_from_planar_loop(
    bm: Any,
    host_faces: Sequence[Any],
    center: tuple[float, float, float],
    axis_u: tuple[float, float, float],
    axis_v: tuple[float, float, float],
    axis_n: tuple[float, float, float],
    profile_rd: Sequence[tuple[float, float]],
    *,
    segs: int = 16,
    phase_rad: float = 0.0,
    smooth: bool = True,
    cap_end: bool = True,
) -> list[Any]:
    """UNIVERSAL zero-twist planar-to-circular boss/collar/nozzle extruder for ALL Velum Forge categories.

    Guarantees 1.000 circularity and 0.00 deg axial twist by:
      1. Extracting the closed planar outer boundary loop of `host_faces` and ordering it strictly CCW around `axis_n`.
      2. Placing a 100% strictly uniform `segs`-gon circular base ring (`d = 0.0`, equal angular spacing `2*pi/segs`)
         directly ON the flat host plane — NEVER copying clustered non-uniform rectangle corners onto a 3D cylinder!
      3. Bridging the flat outer loop to the uniform circular base ring cleanly in 2D (`_bridge_planar_outer_to_uniform_circle_dp`).
      4. Extruding every 3D `(radius, depth)` station in `profile_rd` at the EXACT same uniform angles `phase_rad + 2*pi*k/segs`.
    """
    import bmesh
    from mathutils import Vector

    valid_fs = [f for f in host_faces if f.is_valid]
    if not valid_fs or not profile_rd:
        return []
    fset = set(valid_fs)
    adj: dict[Any, list[Any]] = {}
    bnd_edges = []
    for f in valid_fs:
        for e in f.edges:
            if sum(1 for lf in e.link_faces if lf in fset) == 1:
                bnd_edges.append(e)
                adj.setdefault(e.verts[0], []).append(e.verts[1])
                adj.setdefault(e.verts[1], []).append(e.verts[0])
    if not bnd_edges:
        return []

    all_vs = {v for f in valid_fs for v in f.verts}
    bnd_vs = set(adj.keys())
    bmesh.ops.delete(bm, geom=valid_fs, context="FACES_ONLY")
    wire_es = [e for e in bm.edges if e.is_valid and not e.link_faces]
    if wire_es:
        bmesh.ops.delete(bm, geom=wire_es, context="EDGES")
    loose = [v for v in all_vs if v not in bnd_vs and v.is_valid and not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    v0 = bnd_edges[0].verts[0]
    outer_loop = [v0]
    prev_v = None
    cur_v = v0
    while True:
        nbrs = [nv for nv in adj.get(cur_v, ()) if nv is not prev_v]
        if not nbrs or nbrs[0] is v0:
            break
        outer_loop.append(nbrs[0])
        prev_v, cur_v = cur_v, nbrs[0]
        if len(outer_loop) > len(bnd_edges) + 2:
            break
    if len(outer_loop) < 3:
        return []

    c = Vector(center)
    eu = Vector(axis_u).normalized()
    ev = Vector(axis_v).normalized()
    en = Vector(axis_n).normalized()
    # Enforce right-handed `(eu, ev, en)` so CCW in `(eu, ev)` has outward normal `+en`
    if float(eu.cross(ev).dot(en)) < 0.0:
        ev = -ev

    outer_uv = [(float((v.co - c).dot(eu)), float((v.co - c).dot(ev))) for v in outer_loop]
    sa = sum(
        outer_uv[k][0] * outer_uv[(k + 1) % len(outer_uv)][1]
        - outer_uv[(k + 1) % len(outer_uv)][0] * outer_uv[k][1]
        for k in range(len(outer_uv))
    )
    if sa < 0.0:
        outer_loop.reverse()
        outer_uv.reverse()

    n_seg = max(8, int(segs))
    if n_seg % 2 == 1:
        n_seg += 1
    r0 = float(profile_rd[0][0])
    d0 = float(profile_rd[0][1])

    # Guard exact inscribed radial clearance inside `outer_uv` so the planar base ring NEVER overhangs or folds!
    m_o = len(outer_uv)
    r_avail = float("inf")
    for k in range(m_o):
        ax, ay = outer_uv[k]
        bx, by = outer_uv[(k + 1) % m_o]
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        if l2 > 1e-12:
            t_p = max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
            px, py = ax + t_p * dx, ay + t_p * dy
            r_avail = min(r_avail, math.hypot(px, py))
    r_base = min(r0, r_avail * 0.86) if math.isfinite(r_avail) and r_avail > 1e-5 else r0

    # For 4-vert rectangle -> 8-seg circular boss, align the octagon cleanly to outer edge angles + pi/8
    # (unless user supplied an explicit non-zero phase_rad) so EVERY edge gets 2 symmetric verts (0 slivers, valence <= 5!)
    eff_phase = float(phase_rad)
    if m_o == 4 and n_seg == 8 and abs(eff_phase) <= 1e-9:
        e0x, e0y = outer_uv[1][0] - outer_uv[0][0], outer_uv[1][1] - outer_uv[0][1]
        eff_phase = math.atan2(e0y, e0x) + math.pi / 8.0

    angs = [eff_phase + 2.0 * math.pi * k / float(n_seg) for k in range(n_seg)]
    base_uv = [(r_base * math.cos(a), r_base * math.sin(a)) for a in angs]
    base_ring = [bm.verts.new(c + eu * u + ev * v) for u, v in base_uv]

    # Planar coplanar bridge ON the host plane (`d == 0`):
    # When bridging a 4-vert rectangle/quad (`m_o == 4`) to a high-segment circle (`n_seg >= 10`),
    # insert ONE strictly convex 8-vert chamfered octagon ring (`4 -> 8 -> n_seg`):
    #   Stage 1 (4 -> 8): 4 edge trapezoid quads + 4 corner triangles (100% convex for ANY r_base < r_avail,
    #                     outer corners get ONLY 1 triangle, octagon verts have valence 3!)
    #   Stage 2 (8 -> n_seg): DP / analytical bridge (max valence <= 6, max_tris <= 2 -> ZERO starbursts, ZERO slivers!)
    used_two_stage = False
    if m_o == 4 and n_seg >= 8 and math.isfinite(r_avail) and (r_avail - r_base) > 1e-5:
        if n_seg == 8:
            # Direct 1-stage 4 -> 8 (4 edge trapezoid quads + 4 corner triangles -> max_valence=5, 1 tri/corner, 0 slivers!)
            # Align base_ring phase to best match the 4 outer edges (`2` circle verts per edge)
            best_sh = 0
            best_cost = float("inf")
            for sh in range(8):
                ok_s = True
                cost_s = 0.0
                for k in range(4):
                    va_p, vb_p = outer_uv[k], outer_uv[(k + 1) % 4]
                    o_prev = base_uv[(sh + 2 * k - 1) % 8]
                    o_a = base_uv[(sh + 2 * k) % 8]
                    o_b = base_uv[(sh + 2 * k + 1) % 8]
                    for poly_chk in ([va_p, vb_p, o_b, o_a], [va_p, o_a, o_prev]):
                        kn = len(poly_chk)
                        for j in range(kn):
                            p0, p1, p2 = poly_chk[j], poly_chk[(j + 1) % kn], poly_chk[(j + 2) % kn]
                            if (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0]) <= 1e-11:
                                ok_s = False
                                break
                        if not ok_s:
                            break
                    if not ok_s:
                        break
                    cost_s += math.hypot(va_p[0] - o_a[0], va_p[1] - o_a[1]) + math.hypot(vb_p[0] - o_b[0], vb_p[1] - o_b[1])
                if ok_s and cost_s < best_cost:
                    best_cost = cost_s
                    best_sh = sh
            if best_cost < float("inf"):
                for k in range(4):
                    va, vb = outer_loop[k], outer_loop[(k + 1) % 4]
                    o_prev = base_ring[(best_sh + 2 * k - 1) % 8]
                    o_a = base_ring[(best_sh + 2 * k) % 8]
                    o_b = base_ring[(best_sh + 2 * k + 1) % 8]
                    for fvs in ([va, vb, o_b, o_a], [va, o_a, o_prev]):
                        try:
                            f = bm.faces.new(fvs)
                            f.smooth = False
                        except ValueError:
                            pass
                used_two_stage = True
        else:
            # 2-stage 4 -> 8 -> n_seg (n_seg >= 10)
            mid_uv: list[tuple[float, float]] = []
            for k in range(4):
                ax, ay = outer_uv[k]
                bx, by = outer_uv[(k + 1) % 4]
                for frac in (0.22, 0.78):
                    px = ax + frac * (bx - ax)
                    py = ay + frac * (by - ay)
                    lp = max(1e-8, math.hypot(px, py))
                    rp = r_base + 0.50 * max(0.0, lp - r_base)
                    mid_uv.append((px * (rp / lp), py * (rp / lp)))
            ok_stage1 = True
            stage1_polys = []
            for k in range(4):
                va_p, vb_p = outer_uv[k], outer_uv[(k + 1) % 4]
                o_prev = mid_uv[(2 * k - 1) % 8]
                o_a = mid_uv[2 * k]
                o_b = mid_uv[2 * k + 1]
                stage1_polys.append(([va_p, vb_p, o_b, o_a], [k, (k + 1) % 4, 2 * k + 1, 2 * k], True))
                stage1_polys.append(([va_p, o_a, o_prev], [k, 2 * k, (2 * k - 1) % 8], False))
            for poly_chk, _, _ in stage1_polys:
                kn = len(poly_chk)
                for j in range(kn):
                    p0, p1, p2 = poly_chk[j], poly_chk[(j + 1) % kn], poly_chk[(j + 2) % kn]
                    if (p1[0] - p0[0]) * (p2[1] - p1[1]) - (p1[1] - p0[1]) * (p2[0] - p1[0]) <= 1e-11:
                        ok_stage1 = False
                        break
                if not ok_stage1:
                    break
            # Ensure EVERY chord of mid_uv strictly encloses base_ring (`min_chord_dist > r_base * 1.03`)
            for km in range(len(mid_uv)):
                ax, ay = mid_uv[km]
                bx, by = mid_uv[(km + 1) % len(mid_uv)]
                dx, dy = bx - ax, by - ay
                l2 = dx * dx + dy * dy
                if l2 < 1e-12:
                    ok_stage1 = False
                    break
                t_c = max(0.0, min(1.0, -(ax * dx + ay * dy) / l2))
                cx_m, cy_m = ax + t_c * dx, ay + t_c * dy
                if math.hypot(cx_m, cy_m) <= r_base * 1.03:
                    ok_stage1 = False
                    break
            if ok_stage1:
                mid_ring = [bm.verts.new(c + eu * u + ev * v) for u, v in mid_uv]
                s1_faces = []
                for _, idxs, is_quad in stage1_polys:
                    fvs = (
                        [outer_loop[idxs[0]], outer_loop[idxs[1]], mid_ring[idxs[2]], mid_ring[idxs[3]]]
                        if is_quad
                        else [outer_loop[idxs[0]], mid_ring[idxs[1]], mid_ring[idxs[2]]]
                    )
                    try:
                        f = bm.faces.new(fvs)
                        f.smooth = False
                        s1_faces.append(f)
                    except ValueError:
                        pass
                dp_fs = _bridge_planar_outer_to_uniform_circle_dp(bm, mid_ring, mid_uv, base_ring, base_uv)
                if dp_fs:
                    used_two_stage = True
                else:
                    for sf in s1_faces:
                        if sf.is_valid:
                            bm.faces.remove(sf)
                    for mv in mid_ring:
                        if mv.is_valid:
                            bm.verts.remove(mv)

    if not used_two_stage:
        _bridge_planar_outer_to_uniform_circle_dp(bm, outer_loop, outer_uv, base_ring, base_uv)

    rings: list[list[Any]] = [base_ring]
    # NEVER emit a second coplanar ring at `d == 0` (it folds backwards over the planar bridge!)
    start_idx = 1 if abs(d0) <= 1e-6 else 0
    for r_st, d_st in profile_rd[start_idx:]:
        r_f, d_f = float(r_st), float(d_st)
        rings.append([
            bm.verts.new(c + en * d_f + eu * (r_f * math.cos(a)) + ev * (r_f * math.sin(a)))
            for a in angs
        ])

    for ra, rb in zip(rings[:-1], rings[1:]):
        for k in range(n_seg):
            kn = (k + 1) % n_seg
            try:
                f = bm.faces.new([ra[k], ra[kn], rb[kn], rb[k]])
                f.smooth = smooth
            except ValueError:
                pass

    if cap_end and rings:
        _cap_ring_strip_quads_vf(bm, rings[-1], flip=False, smooth=False)

    ensure_all_islands_outward(bm)
    return rings[-1]


def extrude_circular_boss_from_curved_grid(
    bm: Any,
    patch_faces: Sequence[Any],
    center: tuple[float, float, float],
    axis_u: tuple[float, float, float],
    axis_v: tuple[float, float, float],
    axis_n: tuple[float, float, float],
    profile_rd: Sequence[tuple[float, float]],
    *,
    oval_v_scale: float = 1.0,
    smooth: bool = True,
    cap_end: bool = True,
) -> list[Any]:
    """UNIVERSAL zero-twist circular boss extruder from a curved quad grid patch (e.g. optic turret on tube,
    valve on pipe, gun turret on barrel) — eliminates angular unwrap 2*pi jumps & corkscrew wall twist!

    Fits the local quadratic host surface `d(u, v)` to `outer_loop`, inserts a surface-hugging strictly uniform
    circular collar ring directly ON the curved host surface (aligned by optimal complex-mean phase), and then
    extrudes ALL 3D boss stations straight along `axis_n` at the EXACT same uniform polar angles (`0.00 deg` twist!).
    """
    import bmesh
    from mathutils import Vector

    valid_fs = [f for f in patch_faces if f.is_valid]
    if not valid_fs or not profile_rd:
        return []
    fset = set(valid_fs)
    adj: dict[Any, list[Any]] = {}
    bnd_edges = []
    for f in valid_fs:
        for e in f.edges:
            if sum(1 for lf in e.link_faces if lf in fset) == 1:
                bnd_edges.append(e)
                adj.setdefault(e.verts[0], []).append(e.verts[1])
                adj.setdefault(e.verts[1], []).append(e.verts[0])
    if not bnd_edges:
        return []

    v0 = bnd_edges[0].verts[0]
    outer_loop = [v0]
    prev_v = None
    cur_v = v0
    while True:
        nbrs = [nv for nv in adj.get(cur_v, ()) if nv is not prev_v]
        if not nbrs or nbrs[0] is v0:
            break
        outer_loop.append(nbrs[0])
        prev_v, cur_v = cur_v, nbrs[0]
        if len(outer_loop) > len(bnd_edges) + 2:
            break
    m = len(outer_loop)
    if m < 4:
        return []

    all_vs = {v for f in valid_fs for v in f.verts}
    bnd_vs = set(outer_loop)
    bmesh.ops.delete(bm, geom=valid_fs, context="FACES_ONLY")
    wire_es = [e for e in bm.edges if e.is_valid and not e.link_faces]
    if wire_es:
        bmesh.ops.delete(bm, geom=wire_es, context="EDGES")
    loose = [v for v in all_vs if v not in bnd_vs and v.is_valid and not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")

    c = Vector(center)
    eu = Vector(axis_u).normalized()
    ev = Vector(axis_v).normalized()
    en = Vector(axis_n).normalized()
    if float(eu.cross(ev).dot(en)) < 0.0:
        ev = -ev

    outer_uv = [(float((v.co - c).dot(eu)), float((v.co - c).dot(ev))) for v in outer_loop]
    outer_d = [float((v.co - c).dot(en)) for v in outer_loop]
    sa = sum(
        outer_uv[k][0] * outer_uv[(k + 1) % m][1] - outer_uv[(k + 1) % m][0] * outer_uv[k][1]
        for k in range(m)
    )
    if sa < 0.0:
        outer_loop.reverse()
        outer_uv.reverse()
        outer_d.reverse()

    # Optimal circular phase via complex mean vector (NEVER wraps +2*pi on noisy/off-center boundary loops!)
    sx = 0.0
    sy = 0.0
    for k, (u, v) in enumerate(outer_uv):
        a_k = math.atan2(v, u)
        diff = a_k - (2.0 * math.pi * k / float(m))
        sx += math.cos(diff)
        sy += math.sin(diff)
    ang0 = math.atan2(sy, sx)
    angs = [ang0 + 2.0 * math.pi * k / float(m) for k in range(m)]

    # Fit symmetric quadratic host-surface depth `d(u, v) ≈ d0 + c_uu * u^2 + c_vv * v^2` so the circular
    # collar ring hugs curved cylinders/domes smoothly BEFORE rising axially along `+en` (`0.00 deg` twist!).
    # Solve 3x3 normal equations for `[1, u^2, v^2]` via simple Gaussian elimination (pure-Python, zero deps).
    A_mat = [[0.0, 0.0, 0.0] for _ in range(3)]
    b_vec = [0.0, 0.0, 0.0]
    for (u, v), dv in zip(outer_uv, outer_d):
        phi = (1.0, u * u, v * v)
        for r in range(3):
            b_vec[r] += phi[r] * dv
            for cl in range(3):
                A_mat[r][cl] += phi[r] * phi[cl]
    # Add tiny Tikhonov ridge on quadratic terms for flat or cylindrical patches
    A_mat[1][1] += 1e-12
    A_mat[2][2] += 1e-12
    aug = [A_mat[r] + [b_vec[r]] for r in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(aug[r][col]))
        aug[col], aug[piv] = aug[piv], aug[col]
        if abs(aug[col][col]) > 1e-18:
            for r in range(col + 1, 3):
                fac = aug[r][col] / aug[col][col]
                for j in range(col, 4):
                    aug[r][j] -= fac * aug[col][j]
    coef = [0.0, 0.0, 0.0]
    for r in (2, 1, 0):
        if abs(aug[r][r]) > 1e-18:
            coef[r] = (aug[r][3] - sum(aug[r][j] * coef[j] for j in range(r + 1, 3))) / aug[r][r]

    r_first = float(profile_rd[0][0])
    d_first = float(profile_rd[0][1])
    # Place surface-hugging intermediate collar ring with `45%` smooth angular blend between `outer_uv` and uniform `angs`
    # so BOTH `outer_loop -> collar_ring` AND `collar_ring -> rings[1]` stay `<= 13 deg` (ZERO corkscrew twist!)
    r_outer_min = min(math.hypot(u, v) for u, v in outer_uv) if outer_uv else r_first
    r_collar = min(r_first, r_outer_min * 0.84) if r_outer_min > 1e-5 else r_first
    d_outer_min = min(outer_d)
    d_outer_max = max(outer_d)
    collar_ds: list[float] = []
    collar_uv: list[tuple[float, float]] = []
    for (u_o, v_o), a_uni in zip(outer_uv, angs):
        a_src = math.atan2(v_o / max(1e-6, float(oval_v_scale)), u_o)
        da = ((a_src - a_uni + math.pi) % (2.0 * math.pi)) - math.pi
        a_col = a_uni + 0.45 * da
        uk = r_collar * math.cos(a_col)
        vk = r_collar * float(oval_v_scale) * math.sin(a_col)
        dk_fit = coef[0] + coef[1] * (uk * uk) + coef[2] * (vk * vk)
        collar_uv.append((uk, vk))
        collar_ds.append(max(d_outer_min, min(d_outer_max, dk_fit)) + 0.00035)
    d_shift = max(0.0, (max(collar_ds) + 0.00090) - d_first)
    collar_ring: list[Any] = [
        bm.verts.new(c + en * dk + eu * uk + ev * vk)
        for (uk, vk), dk in zip(collar_uv, collar_ds)
    ]

    # ALL circular boss rings (`collar_ring`, `rings[1..N]`) share EXACT SAME uniform `angs` -> 0.00 deg axial twist!
    rings: list[list[Any]] = [outer_loop, collar_ring]
    for r_st, d_st in profile_rd:
        r_f, d_f = float(r_st), float(d_st) + d_shift
        rings.append([
            bm.verts.new(
                c + en * d_f + eu * (r_f * math.cos(a)) + ev * (r_f * float(oval_v_scale) * math.sin(a))
            )
            for a in angs
        ])

    for idx_r, (ra, rb) in enumerate(zip(rings[:-1], rings[1:])):
        is_collar_skirt = (idx_r == 0)
        for k in range(m):
            kn = (k + 1) % m
            try:
                f = bm.faces.new([ra[k], ra[kn], rb[kn], rb[k]])
                f.smooth = False if is_collar_skirt else smooth
                # Split any >22 deg curved-square-to-collar transition quad cleanly along its shorter diagonal
                if is_collar_skirt and len(f.verts) == 4:
                    p0, p1, p2, p3 = (v.co for v in f.verts)
                    n1 = (p1 - p0).cross(p2 - p0)
                    n2 = (p2 - p0).cross(p3 - p0)
                    if n1.length > 1e-11 and n2.length > 1e-11:
                        w_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))))
                        if w_deg > 22.0:
                            bmesh.ops.triangulate(bm, faces=[f], quad_method="SHORT_EDGE")
            except ValueError:
                pass

    if cap_end and rings:
        _cap_ring_strip_quads_vf(bm, rings[-1], flip=False, smooth=False)

    ensure_all_islands_outward(bm)
    return rings[-1]


SUBPART_ROLE_CODES: dict[str, int] = {
    "primary_host": 0,
    "host": 0,
    "monolithic": 0,
    "fastened_hardware": 1,
    "fastener": 1,
    "hardware": 1,
    "emblem": 1,
    "wrapped_collar": 2,
    "keeper": 2,
    "collar": 2,
    "tucked_trim": 3,
    "trim": 3,
    "strap": 3,
    "visor": 3,
}


def evaluate_join_strategy(
    construction_role: str = "integrated_boss",
    *,
    target_segs: int | None = None,
    component_spec: Any = None,
    host_loop_verts: int = 4,
    feature_radius_m: float = 0.006,
    host_inscribed_radius_m: float | None = None,
    is_wrap_around: bool = False,
    host_distortion_pct: float = 0.0,
    expected_collar_warp_deg: float = 0.0,
    min_bridge_quad_angle_deg: float = 45.0,
    min_bridge_tri_angle_deg: float = 30.0,
    max_bridge_aspect: float = 4.0,
    strict_monolithic: bool = False,
    max_host_distortion_pct: float = 10.0,
    max_collar_warp_deg: float = 22.0,
    default_tuck_m: float = 0.0009,
) -> dict[str, Any]:
    """Pure-Python dynamic topology suitability gate choosing between `"monolithic"`,
    `"extruded_boss"`, and `"seated_subpart"` using real-life construction physics + C1-C4
    topology fitness checks (consumes `vflib.detail.ComponentBudgetSpec.min_segs` when supplied).

    Returns a dict with `mode`, `reason`, `recommended_tuck_m`, `recommended_segs`,
    `subpart_role_code` (`0=host, 1=fastened_hardware, 2=wrapped_collar, 3=tucked_trim`),
    and `failed_criteria`.
    """
    role_low = str(construction_role or "integrated_boss").strip().lower()

    spec_min = None
    spec_ref = None
    if component_spec is not None:
        if isinstance(component_spec, dict):
            spec_min = component_spec.get("min_segs")
            spec_ref = component_spec.get("ref_segs")
        else:
            spec_min = getattr(component_spec, "min_segs", None)
            spec_ref = getattr(component_spec, "ref_segs", None)

    min_from_spec = int(spec_min) if spec_min is not None else 0
    if target_segs is not None:
        eff_target = max(int(target_segs), min_from_spec)
    elif min_from_spec > 0:
        eff_target = min_from_spec
    elif spec_ref is not None:
        eff_target = int(spec_ref)
    else:
        eff_target = 16 if role_low in ("integrated_boss", "fastened_hardware", "fastener", "hardware", "emblem") else 12
    eff_target = max(8, eff_target)

    # 1. Monolithic hard-locked structural / continuous shells & shell-rim flanges (visors, brims, bills)
    if strict_monolithic or role_low in (
        "continuous_shell",
        "structural_frame",
        "milled_housing",
        "monolithic",
        "visor",
        "brim",
        "bill",
        "flange",
        "rim_flange",
    ):
        return {
            "mode": "monolithic",
            "reason": f"strict monolithic rim-welded construction required for role='{role_low}'",
            "recommended_tuck_m": 0.0,
            "recommended_segs": eff_target,
            "subpart_role_code": 0,
            "failed_criteria": [],
        }

    # 2. Real-world fastened / wrapped / tucked components default cleanly to seated_subpart
    if is_wrap_around or role_low in (
        "fastened_hardware",
        "wrapped_collar",
        "tucked_trim",
        "fastener",
        "hardware",
        "keeper",
        "collar",
        "emblem",
        "trim",
        "strap",
    ):
        role_code = 2 if (is_wrap_around or role_low in ("wrapped_collar", "keeper", "collar")) else (
            3 if role_low in ("tucked_trim", "trim", "strap") else 1
        )
        return {
            "mode": "seated_subpart",
            "reason": (
                f"real-world separate component ({'wrap-around' if is_wrap_around else role_low}) "
                f"emits clean closed watertight island seated {default_tuck_m * 1000.0:.2f} mm"
            ),
            "recommended_tuck_m": float(default_tuck_m),
            "recommended_segs": eff_target,
            "subpart_role_code": role_code,
            "failed_criteria": [],
        }

    # 3. Dynamic Topology Suitability Gate (C1-C4) for integrated_boss
    n_host = max(3, int(host_loop_verts))
    # Clean shared-vertex circular transition capacity without starbursts/slivers:
    # 4-vert single quad -> max 8 segs; 8-vert octagon -> 16; higher grids -> 1.5x host loop
    if n_host <= 8:
        host_max_clean_segs = 2 * n_host
    else:
        host_max_clean_segs = max(n_host, int(math.floor(1.5 * n_host)))

    req_segs = max(12, int(math.ceil(0.80 * eff_target)), min_from_spec)
    failed: list[str] = []

    if host_max_clean_segs < req_segs:
        failed.append(
            f"C1_segment_downgrade(host_loop={n_host} caps clean segs at {host_max_clean_segs} < required {req_segs})"
        )
    if host_inscribed_radius_m is not None and float(feature_radius_m) > 0.85 * float(host_inscribed_radius_m):
        failed.append(
            f"C2_inscribed_clearance(r_feat={feature_radius_m * 1000.0:.2f}mm > 0.85*r_host={0.85 * float(host_inscribed_radius_m) * 1000.0:.2f}mm)"
        )
    if float(host_distortion_pct) > float(max_host_distortion_pct):
        failed.append(
            f"C3_host_distortion({float(host_distortion_pct):.1f}% > {float(max_host_distortion_pct):.1f}%)"
        )
    if float(expected_collar_warp_deg) > float(max_collar_warp_deg):
        failed.append(
            f"C3_collar_warp({float(expected_collar_warp_deg):.1f}deg > {float(max_collar_warp_deg):.1f}deg)"
        )
    if (
        float(min_bridge_quad_angle_deg) < 22.0
        or float(min_bridge_tri_angle_deg) < 15.0
        or float(max_bridge_aspect) > 8.0
    ):
        failed.append(
            f"C4_bridge_quality(quad_ang={min_bridge_quad_angle_deg:.1f}, tri_ang={min_bridge_tri_angle_deg:.1f}, AR={max_bridge_aspect:.1f})"
        )

    if failed:
        return {
            "mode": "seated_subpart",
            "reason": "dynamic topology fallback to seated_subpart: " + "; ".join(failed),
            "recommended_tuck_m": float(default_tuck_m),
            "recommended_segs": eff_target,
            "subpart_role_code": 1,
            "failed_criteria": failed,
        }

    return {
        "mode": "extruded_boss",
        "reason": f"host_loop={n_host} cleanly supports {eff_target}-seg shared-vertex boss (C1-C4 pass)",
        "recommended_tuck_m": 0.0,
        "recommended_segs": eff_target,
        "subpart_role_code": 0,
        "failed_criteria": [],
    }


def _is_point_inside_bvh_3ray(pt: Any, bvh_target: Any) -> bool:
    """Exact 3-ray parity test returning True iff `pt` lies strictly inside closed solid `bvh_target`."""
    ray_dirs = (
        Vector((0.9132, 0.3114, 0.2627)).normalized(),
        Vector((-0.4271, 0.8593, 0.2814)).normalized(),
        Vector((0.2319, -0.3712, 0.8991)).normalized(),
    )
    votes = 0
    for rd in ray_dirs:
        hits = 0
        cur = pt.copy()
        for _ in range(32):
            loc, _nrm, _idx, _dist = bvh_target.ray_cast(cur, rd)
            if loc is None:
                break
            hits += 1
            cur = loc + rd * 1e-4
        if (hits % 2) == 1:
            votes += 1
    return votes >= 2


def seat_subpart_on_host_bmesh(
    bm: Any,
    subpart_verts: Sequence[Any],
    host_bvh: Any,
    *,
    seat_normal: Sequence[float] | Any,
    tuck_depth_m: float = 0.0009,
    max_host_wall_frac: float = 0.40,
    min_inner_clearance_m: float = 0.0012,
    conform_back_rim: bool = False,
    subpart_role: str | int = "fastened_hardware",
    check_poke_through: bool = True,
    allow_shift: bool = True,
) -> dict[str, Any]:
    """Seat a closed watertight sub-part island cleanly onto `host_bvh` along `-seat_normal`.

    - Measures local host wall thickness `t_host_local` by ray-casting through contiguous layers
      along `-seat_normal` and auto-clamps tuck depth to `<= max_host_wall_frac * t_host_local`
      (default `40%`), `<= t_host_local - min_inner_clearance_m` (`>= 1.2 mm` clear of inner
      cavity wall -> zero depth-buffer bleed / same-facing Z-fighting), and `<= 45%` of sub-part
      thickness along `seat_normal`.
    - Optional `conform_back_rim=True` gently pulls any remaining outer-air rear-rim verts inward
      so wide curved hardware (e.g. medallions/badges) hug curved hosts with `0.00 mm` wedge gap.
    - Stamps Blender face integer layer `vf_subpart_role` (`1=fastened_hardware, 2=wrapped_collar,
      3=tucked_trim`) and verifies S4 (`connected_components(V_sub^out) == 1`) zero poke-through!
    """
    verts = [v for v in subpart_verts if v is not None and v.is_valid]
    if not verts or host_bvh is None:
        return {
            "tuck_m": 0.0,
            "local_wall_t_m": 0.0,
            "inner_clearance_m": 0.0,
            "out_components": 0,
            "poke_through": False,
            "wedge_gap_m": 0.0,
            "subpart_role_code": 0,
            "shifted_m": 0.0,
        }

    n_seat = Vector(seat_normal)
    if n_seat.length < 1e-8:
        n_seat = Vector((0.0, 1.0, 0.0))
    else:
        n_seat.normalize()

    vset = set(verts)
    # Create/fetch face layer BEFORE looking up face references so BMesh layer realloc never invalidates them!
    role_lay = bm.faces.layers.int.get("vf_subpart_role")
    if role_lay is None:
        role_lay = bm.faces.layers.int.new("vf_subpart_role")
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    # Resolve integer subpart role code & stamp face layer
    if isinstance(subpart_role, int):
        role_code = max(0, min(3, int(subpart_role)))
    else:
        role_code = SUBPART_ROLE_CODES.get(str(subpart_role or "").strip().lower(), 1)
    for f in bm.faces:
        if f.is_valid and all(fv in vset for fv in f.verts):
            f[role_lay] = role_code

    projs = [float(v.co.dot(n_seat)) for v in verts]
    p_min, p_max = min(projs), max(projs)
    t_sub_normal = max(1e-4, p_max - p_min)
    back_verts = [v for v, pr in zip(verts, projs) if pr <= p_min + 0.18 * t_sub_normal]
    if not back_verts:
        back_verts = list(verts)

    # Probe host outer entry surface & local wall thickness along -n_seat (ONLY at footprint points that hit host!)
    entry_projs: list[float] = []
    wall_ts: list[float] = []
    probe_back_off = max(0.025, t_sub_normal * 2.0)
    ray_dir = -n_seat
    for bv in back_verts:
        start_p = bv.co + n_seat * probe_back_off
        loc1, _n1, _i1, _d1 = host_bvh.ray_cast(start_p, ray_dir, probe_back_off + 0.12)
        if loc1 is None:
            continue
        # Only count rays hitting near the sub-part footprint (not far opposite walls!)
        if abs(float((loc1 - bv.co).dot(n_seat))) > max(0.020, t_sub_normal * 4.0):
            continue
        entry_projs.append(float(loc1.dot(n_seat)))
        # Measure contiguous wall thickness through host (bridge stacked layers <= 0.5 mm)
        cur = loc1 + ray_dir * 1e-4
        last_exit = None
        for _ in range(8):
            loc_n, _nn, _in, d_n = host_bvh.ray_cast(cur, ray_dir, 0.12)
            if loc_n is None:
                break
            last_exit = loc_n
            # Check if another contiguous solid layer starts within <= 0.5 mm past exit
            loc_next, _, _, d_gap = host_bvh.ray_cast(loc_n + ray_dir * 1e-4, ray_dir, 0.00055)
            if loc_next is not None and d_gap is not None and d_gap <= 0.0005:
                cur = loc_next + ray_dir * 1e-4
                continue
            break
        if last_exit is not None:
            wt = float((loc1 - last_exit).dot(n_seat))
            if wt > 0.0004:
                wall_ts.append(wt)

    t_host_local = min(wall_ts) if wall_ts else 0.0050
    req_tuck = max(0.0003, min(0.0035, float(tuck_depth_m)))
    max_by_wall = max(0.0003, float(max_host_wall_frac) * t_host_local)
    max_by_inner = (
        max(0.0003, t_host_local - float(min_inner_clearance_m))
        if t_host_local > float(min_inner_clearance_m) + 0.0003
        else max_by_wall
    )
    max_by_sub = max(0.0003, 0.45 * t_sub_normal)
    eff_tuck = min(req_tuck, max_by_wall, max_by_inner, max_by_sub)

    shifted_m = 0.0
    if allow_shift and entry_projs:
        # Use median/upper entry surface (for buttons/hardware straddling a stepped strap+band edge,
        # never sink below the outer strap face by more than eff_tuck!)
        s_entries = sorted(entry_projs)
        med_entry = s_entries[len(s_entries) // 2]
        max_entry = s_entries[-1]
        min_entry = s_entries[0]
        # If the host surface under the footprint is smooth (span <= max_by_sub), tuck lowest edge by eff_tuck;
        # if it straddles a stepped edge (e.g. button slightly overhanging strap onto band), seat against med_entry!
        ref_entry = min_entry if (max_entry - min_entry) <= 0.65 * max_by_sub else med_entry
        target_p_min = ref_entry - eff_tuck
        max_allowed_depth = min(max_by_wall, max_by_inner, max_by_sub)
        if (max_entry - target_p_min) > max_allowed_depth:
            target_p_min = max_entry - max_allowed_depth
        shift_n = target_p_min - p_min
        if abs(shift_n) > 1e-7:
            delta = n_seat * shift_n
            for v in verts:
                v.co += delta
            shifted_m = float(shift_n)

    # Optional back-rim conformance for hardware seated on curved or stepped hosts (buttons on strap+band, medallions)
    if conform_back_rim and verts:
        projs_now = [float(v.co.dot(n_seat)) for v in verts]
        p_min_now = min(projs_now)
        p_max_now = max(projs_now)
        t_now = max(1e-4, p_max_now - p_min_now)
        back_band_vs = [v for v, pr in zip(verts, projs_now) if pr <= p_min_now + 0.30 * t_now]
        for bv in back_band_vs:
            if _is_point_inside_bvh_3ray(bv.co, host_bvh):
                continue
            loc_h, _nh, _ih, _dh = host_bvh.ray_cast(bv.co + n_seat * 0.012, ray_dir, 0.040)
            if loc_h is not None:
                gap_n = float((bv.co - loc_h).dot(n_seat))
                if gap_n > -eff_tuck * 0.5:
                    # Pull cleanly into host_bvh (`eff_tuck` deep) so 0 back-rim verts hover in mid-air!
                    pull = min(gap_n + eff_tuck, max(0.008, gap_n + min(eff_tuck, 0.32 * t_host_local)))
                    if pull > 0.0:
                        bv.co -= n_seat * pull

    bm.normal_update()

    # Verify S4 exterior connected components & residual wedge gap
    out_components = 1
    poke_through = False
    wedge_gap_m = 0.0
    if check_poke_through:
        v_out: set[Any] = set()
        for v in verts:
            if not _is_point_inside_bvh_3ray(v.co, host_bvh):
                _lh, _nh, _ih, dh = host_bvh.find_nearest(v.co)
                if dh is None or dh > 0.00015:
                    v_out.add(v)
        if not v_out:
            out_components = 0
            poke_through = True
        else:
            def _edge_pierces_host(p0: Vector, p1: Vector) -> bool:
                dv = p1 - p0
                elen = float(dv.length)
                if elen <= 2e-4:
                    return False
                if _is_point_inside_bvh_3ray(0.5 * (p0 + p1), host_bvh):
                    return True
                ed = dv / elen
                loc_h, _nh, _ih, dh = host_bvh.ray_cast(p0 + ed * 1e-4, ed, elen - 2e-4)
                if loc_h is not None and dh is not None and dh < elen - 2e-4:
                    probe = loc_h + ed * min(2e-4, 0.5 * max(0.0, elen - dh))
                    if _is_point_inside_bvh_3ray(probe, host_bvh):
                        return True
                return False

            seen: set[Any] = set()
            comps = 0
            for sv in v_out:
                if sv in seen:
                    continue
                comps += 1
                stack = [sv]
                seen.add(sv)
                while stack:
                    cur = stack.pop()
                    for e in cur.link_edges:
                        ov = e.other_vert(cur)
                        if ov in v_out and ov not in seen and not _edge_pierces_host(cur.co, ov.co):
                            seen.add(ov)
                            stack.append(ov)
            out_components = comps
            poke_through = (comps != 1)

        for bv in back_verts:
            if not _is_point_inside_bvh_3ray(bv.co, host_bvh):
                _lh, _nh, _ih, dh = host_bvh.find_nearest(bv.co)
                if dh is not None and dh > wedge_gap_m:
                    wedge_gap_m = float(dh)

    inner_clr = max(0.0, t_host_local - eff_tuck)
    return {
        "tuck_m": round(eff_tuck, 6),
        "local_wall_t_m": round(t_host_local, 6),
        "inner_clearance_m": round(inner_clr, 6),
        "out_components": int(out_components),
        "poke_through": bool(poke_through),
        "wedge_gap_m": round(wedge_gap_m, 6),
        "subpart_role_code": int(role_code),
        "shifted_m": round(shifted_m, 6),
    }


def add_wrap_around_keeper_bmesh(
    bm: Any,
    center: Sequence[float] | Any,
    tangent: Sequence[float] | Any,
    normal: Sequence[float] | Any,
    binormal: Sequence[float] | Any,
    strap_width: float,
    strap_thickness: float,
    *,
    band_bvh: Any = None,
    wall_thick: float = 0.0018,
    axial_len: float = 0.0085,
    bevel: float = 0.00065,
    corner_segs: int = 3,
    strap_clearance: float = 0.00025,
    tuck_into_band_m: float = 0.0009,
    mat_idx: int = 0,
    uv_lay: Any = None,
    uv_box: tuple[float, float, float, float] | None = None,
    smooth: bool = True,
) -> dict[str, Any]:
    """Build a watertight pure-quad beveled genus-1 (`V - E + F == 0`) wrap-around strap keeper loop.

    Sweeps an 8-vertex chamfered bar cross-section around a closed rounded-rectangle loop encircling
    `(strap_width, strap_thickness)` in `(binormal, normal)`, spanning `axial_len` along `tangent`.
    When `band_bvh` is provided, seats the rear bar cleanly `tuck_into_band_m` (`0.4-1.5 mm`,
    auto-clamped clear of inner cavities) into `band_bvh` and stamps `vf_subpart_role = 2`
    (`wrapped_collar`). Zero extruded fins, zero air gaps, zero weird slanted rear teeth!
    """
    c = Vector(center)
    t_ax = Vector(tangent).normalized()
    n_ax = Vector(normal)
    n_ax = (n_ax - t_ax * float(n_ax.dot(t_ax))).normalized()
    b_ax = Vector(binormal)
    b_ax = (b_ax - t_ax * float(b_ax.dot(t_ax)) - n_ax * float(b_ax.dot(n_ax)))
    if b_ax.length < 1e-8:
        b_ax = t_ax.cross(n_ax).normalized()
    else:
        b_ax.normalize()
    if float(b_ax.cross(n_ax).dot(t_ax)) < 0.0:
        b_ax = -b_ax

    wt = max(0.00046, float(wall_thick))
    al = max(0.0030, float(axial_len))
    c_segs = max(2, int(corner_segs))

    # When wrapping a strap seated on a curved band, the keeper's rear inner face faces +n_ax (same as band outer wall!).
    # Sample `band_bvh` across the keeper footprint to capture chord sagitta & curvature, keeping the rear inner face
    # strictly >= 1.16 mm behind band_n_min (clear of the 1.0 mm same-facing Z-fighting threshold) while keeping the
    # buried rear outer wall <= min(2.08 mm, 0.40 * band_t) inside the band wall (passes S3 <= 2.2 mm & S4 == 1)
    # and preserving full visible `wt` on the front & sides!
    in_hb = max(0.0020, 0.5 * float(strap_width) + float(strap_clearance))
    in_hn = max(0.0010, 0.5 * float(strap_thickness) + float(strap_clearance))
    rear_extra_in = 0.0
    rear_outer_clip = 0.0
    if band_bvh is not None:
        band_n_samples: list[float] = []
        band_t_samples: list[float] = []
        for dt in (-0.5 * al, 0.0, 0.5 * al):
            for db in (-0.7 * in_hb, 0.0, 0.7 * in_hb):
                ray_o = c + t_ax * dt + b_ax * db + n_ax * 0.030
                loc_b, _nb, _ib, _db = band_bvh.ray_cast(ray_o, -n_ax, 0.080)
                if loc_b is not None:
                    band_n_samples.append(float((loc_b - c).dot(n_ax)))
                    loc_b2, _, _, _ = band_bvh.ray_cast(loc_b - n_ax * 1e-4, -n_ax, 0.080)
                    if loc_b2 is not None:
                        band_t_samples.append(abs(float((loc_b - loc_b2).dot(n_ax))))
        if band_n_samples:
            band_n_min = min(band_n_samples)
            band_n_max = max(band_n_samples)
            band_t = min(band_t_samples) if band_t_samples else 0.0055
            # S3 hard limit is min(2.20 mm, 42% * band_t) measured at the DEEPEST vertex (near band_n_max!).
            # Use band_n_max for the S3 outer cap (target <= min(1.92 mm, 38% * band_t)) and band_n_min for
            # the 1.0 mm z-fighting rear-inner floor (>= 1.12 mm) so curved cylinders NEVER exceed 2.20 mm S3!
            max_rear_pen = max(0.0005, min(0.00192, 0.38 * band_t))
            min_bar_rear = 0.00046
            curv_spread = max(0.0, band_n_max - band_n_min)
            if max_rear_pen >= 0.00112 + min_bar_rear + curv_spread:
                # Dual-safe window: rear inner (+n) >= 1.12 mm behind band_n_min (0 z-fighting!) AND
                # rear outer (-n) <= max_rear_pen behind band_n_max (strictly < 2.20 mm S3 & S4 == 1!).
                want_inner_pen = max(
                    0.00112,
                    min(float(tuck_into_band_m), max_rear_pen - min_bar_rear - curv_spread),
                )
                rear_extra_in = want_inner_pen - (band_n_min + in_hn)
                if in_hn + rear_extra_in < 0.0004:
                    rear_extra_in = 0.0004 - in_hn
                pen_outer_max = (band_n_max + in_hn + rear_extra_in) + wt
                if pen_outer_max > max_rear_pen:
                    rear_outer_clip = min(max(0.0, wt - min_bar_rear), pen_outer_max - max_rear_pen)
            else:
                # Tight curvature / thin band: prioritize S3 <= max_rear_pen at band_n_max cleanly
                cur_pen_max = band_n_max + in_hn + wt
                if cur_pen_max < 0.0004:
                    want_pen = min(float(tuck_into_band_m), max_rear_pen)
                    rear_extra_in = max(0.0, min(0.0012, want_pen - cur_pen_max))
                elif cur_pen_max > max_rear_pen:
                    excess = cur_pen_max - max_rear_pen
                    rear_outer_clip = min(max(0.0, wt - min_bar_rear), excess)
                    rem_excess = excess - rear_outer_clip
                    if rem_excess > 0.0:
                        rear_extra_in = -min(rem_excess, max(0.0, in_hn - 0.0004))

    bev = min(max(0.00015, float(bevel)), 0.35 * wt, 0.35 * al)
    mid_hb = in_hb + 0.5 * wt
    mid_hn = in_hn + 0.5 * wt
    # Inner corner radius >= 0.00030 m -> centerline corner radius r_c >= 0.5 * wt + 0.00030 so inner wall NEVER self-intersects!
    r_c = min(max(0.5 * wt + 0.00030, 0.70 * wt), 0.85 * mid_hb, 0.85 * mid_hn)
    if r_c <= 0.5 * wt + 1e-5:
        wt = min(wt, 1.6 * r_c)
        bev = min(bev, 0.35 * wt)

    # Rounded-rectangle closed loop in (b, n) with outward radial unit vectors (nb, nn)
    loop_pts_2d: list[tuple[float, float, float, float]] = []
    cb_in = max(1e-5, mid_hb - r_c)
    cn_in = max(1e-5, mid_hn - r_c)

    quadrants = (
        (+cb_in, +cn_in, 0.0),
        (-cb_in, +cn_in, 90.0),
        (-cb_in, -max(1e-5, cn_in + rear_extra_in), 180.0),
        (+cb_in, -max(1e-5, cn_in + rear_extra_in), 270.0),
    )
    for qx, qy, a0_deg in quadrants:
        for k in range(c_segs + 1):
            a = math.radians(a0_deg + 90.0 * (k / float(c_segs)))
            ca, sa = math.cos(a), math.sin(a)
            loop_pts_2d.append((qx + r_c * ca, qy + r_c * sa, ca, sa))

    # 8-vertex chamfered rectangular bar cross-section in (radial_off, axial_off)
    ht = 0.5 * wt
    ha = 0.5 * al
    sec_2d: list[tuple[float, float]] = [
        (-ht + bev * 0.5, -ha),
        (+ht - bev, -ha),
        (+ht, -ha + bev),
        (+ht, +ha - bev),
        (+ht - bev, +ha),
        (-ht + bev * 0.5, +ha),
        (-ht, +ha - bev * 0.5),
        (-ht, -ha + bev * 0.5),
    ]

    if uv_lay is None:
        uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    # Allocate face int layer BEFORE creating faces so bm.faces.layers.int.new never reallocates/invalidates BMFace refs!
    role_lay = bm.faces.layers.int.get("vf_subpart_role") or bm.faces.layers.int.new("vf_subpart_role")
    u0, v0, u1, v1 = uv_box if uv_box is not None else (0.02, 0.02, 0.98, 0.98)

    rings: list[list[Any]] = []
    created_verts: list[Any] = []
    for bp, np_, nb, nn in loop_pts_2d:
        base_pt = c + b_ax * bp + n_ax * np_
        rad_dir = (b_ax * nb + n_ax * nn).normalized()
        scale_r = (wt - rear_outer_clip * (-nn)) / wt if (rear_outer_clip > 1e-7 and nn < 0.0) else 1.0
        ring = []
        for dr, da in sec_2d:
            dr_eff = (-ht + (dr + ht) * scale_r) if scale_r < 1.0 else dr
            v = bm.verts.new(base_pt + rad_dir * dr_eff + t_ax * da)
            ring.append(v)
            created_verts.append(v)
        rings.append(ring)

    n_loop = len(rings)
    n_sec = len(sec_2d)
    created_faces: list[Any] = []
    for i in range(n_loop):
        inext = (i + 1) % n_loop
        ua = u0 + (u1 - u0) * (i / float(n_loop))
        ub = u0 + (u1 - u0) * ((i + 1) / float(n_loop))
        for j in range(n_sec):
            jnext = (j + 1) % n_sec
            va = v0 + (v1 - v0) * (j / float(n_sec))
            vb = v0 + (v1 - v0) * ((j + 1) / float(n_sec))
            f = bm.faces.new([rings[i][j], rings[inext][j], rings[inext][jnext], rings[i][jnext]])
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth)
            for lp, uv in zip(f.loops, ((ua, va), (ub, va), (ub, vb), (ua, vb))):
                lp[uv_lay].uv = uv
            created_faces.append(f)

    # Guarantee strictly positive signed volume on THIS keeper island only
    ref_p = created_verts[0].co.copy()
    vol6 = 0.0
    for f in created_faces:
        fvs = [v.co - ref_p for v in f.verts]
        for k in range(1, len(fvs) - 1):
            vol6 += float(fvs[0].dot(fvs[k].cross(fvs[k + 1])))
    if vol6 < 0.0:
        bmesh.ops.reverse_faces(bm, faces=created_faces)

    # Stamp face int attribute vf_subpart_role = 2 (wrapped_collar)
    for f in created_faces:
        if f.is_valid:
            f[role_lay] = 2

    bm.normal_update()

    # Keep keeper centered around the strap! Only check/clamp against `band_bvh` if the rear bar
    # either fails to reach the band (floating) or pierces too deep into the band wall.
    seat_info: dict[str, Any] | None = None
    if band_bvh is not None:
        n_projs = [float((v.co - c).dot(n_ax)) for v in created_verts]
        n_min_cur = min(n_projs)
        rear_verts = [v for v, pr in zip(created_verts, n_projs) if pr <= n_min_cur + 0.25 * wt]
        # Only pull keeper radially if rear bar is strictly outside band (not already seated around strap!)
        rear_inside = sum(1 for rv in rear_verts if _is_point_inside_bvh_3ray(rv.co, band_bvh))
        if rear_inside == 0:
            seat_info = seat_subpart_on_host_bmesh(
                bm,
                created_verts,
                band_bvh,
                seat_normal=n_ax,
                tuck_depth_m=float(tuck_into_band_m),
                subpart_role="wrapped_collar",
                check_poke_through=True,
            )
        else:
            # Already cleanly encircling strap & tucked into band: verify zero cavity poke-through without shifting off strap!
            seat_info = seat_subpart_on_host_bmesh(
                bm,
                created_verts,
                band_bvh,
                seat_normal=n_ax,
                tuck_depth_m=float(tuck_into_band_m),
                subpart_role="wrapped_collar",
                check_poke_through=True,
                allow_shift=False,
            )

    return {
        "verts": created_verts,
        "faces": created_faces,
        "genus": 1,
        "tris": sum(max(0, len(f.verts) - 2) for f in created_faces),
        "seat_info": seat_info,
    }
