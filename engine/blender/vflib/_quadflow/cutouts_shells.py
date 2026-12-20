"""2D cutout offsets, concentric bay grids, complex solidify & hollow shells (`vflib._quadflow.cutouts_shells`)."""
from __future__ import annotations

import math
from typing import Any, Sequence

from ._core import (
    BVHTree,
    Euler,
    Matrix,
    Vector,
    bmesh,
    bpy,
)
from .loop_cleanup import (
    dissolve_redundant_coplanar_loops,
    emit_local_density_transition,
    subdivide_elongated_coplanar_quads,
)


def offset_closed_poly_2d(
    poly: Sequence[tuple[float, float]],
    delta: float,
    *,
    miter_limit: float = 2.5,
) -> list[tuple[float, float]]:
    """Exact edge-normal mitered 2D polygon offset (pure-Python, uniform concentric bezel rings).

    Positive `delta` expands the polygon outward; negative `delta` shrinks it inward,
    independent of CCW/CW input winding. Output vertex count equals `len(poly)` 1:1 so
    concentric chamfer/bezel rings bridge cleanly without radial aspect distortion.
    """
    pts = [(float(p[0]), float(p[1])) for p in poly]
    n = len(pts)
    d = float(delta)
    if n < 3 or abs(d) < 1e-9:
        return pts

    area2 = 0.0
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        area2 += x0 * y1 - x1 * y0
    ccw = area2 >= 0.0

    # Compute outward unit normal for each directed edge i -> (i+1)%n
    edge_n: list[tuple[float, float] | None] = []
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln < 1e-12:
            edge_n.append(None)
        elif ccw:
            edge_n.append((dy / ln, -dx / ln))
        else:
            edge_n.append((-dy / ln, dx / ln))

    # Fill any degenerate zero-length edge normals from nearest valid neighbor
    if all(en is None for en in edge_n):
        return pts
    for i in range(n):
        if edge_n[i] is None:
            for step in range(1, n):
                cand = edge_n[(i - step) % n] or edge_n[(i + step) % n]
                if cand is not None:
                    edge_n[i] = cand
                    break

    mlim = max(1.0, float(miter_limit))
    max_len = abs(d) * mlim
    out: list[tuple[float, float]] = []
    for i in range(n):
        n_prev = edge_n[(i - 1) % n]
        n_next = edge_n[i]
        assert n_prev is not None and n_next is not None
        bx = n_prev[0] + n_next[0]
        by = n_prev[1] + n_next[1]
        bl = math.hypot(bx, by)
        if bl < 1e-8:
            ox, oy = n_prev[0] * d, n_prev[1] * d
        else:
            ux, uy = bx / bl, by / bl
            denom = ux * n_prev[0] + uy * n_prev[1]
            if denom < 1e-6:
                scale = math.copysign(max_len, d)
            else:
                scale = d / denom
                if abs(scale) > max_len:
                    scale = math.copysign(max_len, scale)
            ox, oy = ux * scale, uy * scale
        out.append((pts[i][0] + ox, pts[i][1] + oy))
    return out


def consistent_rounded_cutout_2d(
    u0: float,
    u1: float,
    v0: float,
    v1: float,
    radius: float,
    *,
    corner_segs: int | None = None,
    sharp_deg: float = 28.0,
    style: str = "rect_rounded",
    keymod_big_r: float = 0.0048,
    keymod_slot_w: float = 0.00594,
) -> list[tuple[float, float]]:
    """Build a pure-Python CCW 2D cutout contour with uniform fillet radii & smooth even arc steps.

    Supports:
      - `"rect_rounded"`: uniform-radius 4-corner rounded rectangle (ejection ports, pockets, hatches).
      - `"stadium"`: full 180-deg semicircular pill/stadium slot.
      - `"mlok"`: Magpul M-LOK slot (defaults to `R = 0.34 * min(du, dv)` when `radius <= 0`).
      - `"keymod"`: true VLTOR public-domain keyhole (`keymod_big_r` circle at rear `-u` joined cleanly
        to `keymod_slot_w` narrow channel terminated by a full 180-deg semicircle at front `+u`).

    When `corner_segs is None`, auto-computes `max(4, math.ceil(90.0 / max(10.0, sharp_deg - 4.0)))`
    so every interior fillet arc turn angle stays strictly below `sharp_deg` (zero faceted corners).
    """
    u_lo, u_hi = sorted((float(u0), float(u1)))
    v_lo, v_hi = sorted((float(v0), float(v1)))
    du = max(1e-6, u_hi - u_lo)
    dv = max(1e-6, v_hi - v_lo)
    cu = 0.5 * (u_lo + u_hi)
    cv = 0.5 * (v_lo + v_hi)

    if corner_segs is None:
        c_segs = max(4, int(math.ceil(90.0 / max(10.0, float(sharp_deg) - 4.0))))
    else:
        c_segs = max(2, int(corner_segs))

    st = str(style or "rect_rounded").strip().lower()

    if st == "keymod":
        # True VLTOR KeyMod keyhole: big circle at -u, narrow slot + full 180-deg semicircle at +u
        r_big = max(1e-5, float(keymod_big_r))
        r_small = max(1e-5, 0.5 * float(keymod_slot_w))
        if r_small >= r_big * 0.88:
            r_small = r_big * 0.62
        # Clamp cleanly to [u_lo, u_hi] x [v_lo, v_hi] while preserving authentic KeyMod proportions
        v_cap = 0.5 * dv
        if r_big > v_cap:
            sc_v = v_cap / r_big
            r_big *= sc_v
            r_small *= sc_v
        dx_junc = math.sqrt(max(1e-12, r_big * r_big - r_small * r_small))
        min_span = r_big + dx_junc + r_small
        if min_span > du * 0.96:
            sc_u = (du * 0.96) / max(1e-9, min_span)
            r_big *= sc_u
            r_small *= sc_u
            dx_junc = math.sqrt(max(1e-12, r_big * r_big - r_small * r_small))

        u_big = u_lo + r_big
        u_small = u_hi - r_small
        alpha = math.asin(max(0.05, min(0.95, r_small / r_big)))

        step_deg = 90.0 / float(c_segs)
        n_small = max(6, 2 * c_segs)
        if n_small % 2 == 1:
            n_small += 1
        big_sweep_deg = math.degrees(2.0 * math.pi - 2.0 * alpha)
        n_big = max(12, int(math.ceil(big_sweep_deg / max(5.0, step_deg))))
        if n_big % 2 == 1:
            n_big += 1

        pts: list[tuple[float, float]] = []
        # 1. Front narrow 180-deg semicircle CCW: -pi/2 -> +pi/2
        for s in range(n_small + 1):
            a = -0.5 * math.pi + math.pi * (s / float(n_small))
            pts.append((u_small + r_small * math.cos(a), cv + r_small * math.sin(a)))
        # 2. Rear big circular arc CCW: +alpha -> 2*pi - alpha (straight slot edges connect endpoints)
        a0_big = alpha
        a1_big = 2.0 * math.pi - alpha
        for s in range(n_big + 1):
            a = a0_big + (a1_big - a0_big) * (s / float(n_big))
            pt = (u_big + r_big * math.cos(a), cv + r_big * math.sin(a))
            if math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) > 1e-7:
                pts.append(pt)
        if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-7:
            pts.pop()
        return pts

    def _emit_stadium() -> list[tuple[float, float]]:
        n_semi = max(4, 2 * c_segs)
        pts_s: list[tuple[float, float]] = []
        if abs(du - dv) <= 1e-6 * max(du, dv):
            r_c = 0.5 * min(du, dv)
            n_c = 2 * n_semi
            for k in range(n_c):
                a = 2.0 * math.pi * (k / float(n_c))
                pts_s.append((cu + r_c * math.cos(a), cv + r_c * math.sin(a)))
            return pts_s
        if du >= dv:
            r_s = 0.5 * dv
            u_r = u_hi - r_s
            u_l = u_lo + r_s
            for s in range(n_semi + 1):
                a = -0.5 * math.pi + math.pi * (s / float(n_semi))
                pts_s.append((u_r + r_s * math.cos(a), cv + r_s * math.sin(a)))
            for s in range(n_semi + 1):
                a = 0.5 * math.pi + math.pi * (s / float(n_semi))
                pts_s.append((u_l + r_s * math.cos(a), cv + r_s * math.sin(a)))
        else:
            r_s = 0.5 * du
            v_t = v_hi - r_s
            v_b = v_lo + r_s
            for s in range(n_semi + 1):
                a = math.pi * (s / float(n_semi))
                pts_s.append((cu + r_s * math.cos(a), v_t + r_s * math.sin(a)))
            for s in range(n_semi + 1):
                a = math.pi + math.pi * (s / float(n_semi))
                pts_s.append((cu + r_s * math.cos(a), v_b + r_s * math.sin(a)))
        return pts_s

    if st == "stadium":
        return _emit_stadium()

    r_req = float(radius)
    if st == "mlok":
        if r_req <= 1e-6:
            r_req = 0.34 * min(du, dv)
        if r_req >= 0.485 * min(du, dv):
            return _emit_stadium()

    if r_req <= 1e-6:
        return [(u_hi, v_lo), (u_hi, v_hi), (u_lo, v_hi), (u_lo, v_lo)]

    if r_req >= 0.495 * min(du, dv):
        return _emit_stadium()

    r = min(r_req, 0.48 * du, 0.48 * dv)
    hx = 0.5 * du - r
    hy = 0.5 * dv - r
    corners = [
        (cu + hx, cv + hy, 0.0, 0.5 * math.pi),
        (cu - hx, cv + hy, 0.5 * math.pi, math.pi),
        (cu - hx, cv - hy, math.pi, 1.5 * math.pi),
        (cu + hx, cv - hy, 1.5 * math.pi, 2.0 * math.pi),
    ]
    pts_r: list[tuple[float, float]] = []
    for ox, oy, a0, a1 in corners:
        for s in range(c_segs + 1):
            a = a0 + (a1 - a0) * (s / float(c_segs))
            pts_r.append((ox + r * math.cos(a), oy + r * math.sin(a)))
    return pts_r


def clamp_boss_radius_to_host_face(
    host_w: float,
    host_h: float,
    requested_r: float,
    *,
    edge_margin_m: float = 0.0006,
    offset_u: float = 0.0,
    offset_v: float = 0.0,
) -> float:
    """Clamp a circular boss/flange radius so it stays strictly inside its host flat face (pure-Python).

    Enforces `2 * r <= host_span - 2 * abs(offset) - 2 * edge_margin_m` on both host axes so
    cylindrical collars, buffer bosses, pipe flanges, and sensor mounts never overhang past their
    planar mounting face.
    """
    margin = max(0.0, float(edge_margin_m))
    max_r_u = 0.5 * abs(float(host_w)) - abs(float(offset_u)) - margin
    max_r_v = 0.5 * abs(float(host_h)) - abs(float(offset_v)) - margin
    max_r = max(1e-5, min(max_r_u, max_r_v))
    return round(min(max(1e-5, float(requested_r)), max_r), 6)


def build_even_thickness_hollow_shell_profile(
    outer_poly_2d: Sequence[tuple[float, float]],
    wall_thickness: float,
    *,
    miter_limit: float = 2.5,
) -> list[tuple[float, float]]:
    """Compute an exact uniform-perpendicular-thickness inner 2D profile for a hollow shell (pure-Python).

    Uses exact edge-normal mitered offsetting (`offset_closed_poly_2d`) so straight walls AND
    angled/45-deg chamfered faces receive identical perpendicular wall thickness with zero
    `sqrt(2)` corner pinch or ad-hoc coordinate shift. Preserves vertex count and input winding.
    """
    pts = [(float(p[0]), float(p[1])) for p in outer_poly_2d]
    n = len(pts)
    wt = abs(float(wall_thickness))
    if n < 3 or wt < 1e-9:
        return pts

    def _area2(poly: Sequence[tuple[float, float]]) -> float:
        a2 = 0.0
        m = len(poly)
        for i in range(m):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % m]
            a2 += x0 * y1 - x1 * y0
        return a2

    outer_a2 = _area2(pts)
    if abs(outer_a2) < 1e-14:
        return pts

    eff_wt = wt
    for _ in range(8):
        cand = offset_closed_poly_2d(pts, -eff_wt, miter_limit=miter_limit)
        cand_a2 = _area2(cand)
        if cand_a2 * outer_a2 > 0.0 and abs(cand_a2) < abs(outer_a2):
            # Also verify no edge reversed direction vs its corresponding outer edge
            flipped = False
            for i in range(n):
                ox = pts[(i + 1) % n][0] - pts[i][0]
                oy = pts[(i + 1) % n][1] - pts[i][1]
                ix = cand[(i + 1) % n][0] - cand[i][0]
                iy = cand[(i + 1) % n][1] - cand[i][1]
                if (ox * ox + oy * oy) > 1e-14 and (ox * ix + oy * iy) <= 0.0:
                    flipped = True
                    break
            if not flipped:
                return cand
        eff_wt *= 0.75
    return offset_closed_poly_2d(pts, -eff_wt, miter_limit=miter_limit)


def project_rim_ring_coplanar(
    outer_pts: Sequence[Sequence[float]],
    inner_pts: Sequence[Sequence[float]],
    plane_origin: Sequence[float] | None,
    plane_normal: Sequence[float] | None,
    *,
    ray_dir: Sequence[float] | None = None,
) -> list[tuple[float, float, float]]:
    """Project 3D `inner_pts` onto exact rim plane `(plane_origin, plane_normal)` (pure-Python).

    Ensures hollow shell outer & inner end-rims are `0.0000 mm` flush `FLAT` even across angled
    muzzle/chin cutbacks. When `ray_dir` is provided (e.g. `(0.0, 1.0, 0.0)` along a shell's
    longitudinal axis), intersects each vertex ray along `ray_dir` with the plane so the inner
    cross-section stays invariant while landing bit-exact on the plane; otherwise projects
    perpendicularly along `plane_normal`.
    """
    in_pts = [(float(p[0]), float(p[1]), float(p[2])) for p in inner_pts]
    if not in_pts:
        return []
    out_pts = [(float(p[0]), float(p[1]), float(p[2])) for p in outer_pts] if outer_pts else []

    if plane_origin is not None:
        ox, oy, oz = float(plane_origin[0]), float(plane_origin[1]), float(plane_origin[2])
    elif out_pts:
        inv_n = 1.0 / float(len(out_pts))
        ox = sum(p[0] for p in out_pts) * inv_n
        oy = sum(p[1] for p in out_pts) * inv_n
        oz = sum(p[2] for p in out_pts) * inv_n
    else:
        inv_n = 1.0 / float(len(in_pts))
        ox = sum(p[0] for p in in_pts) * inv_n
        oy = sum(p[1] for p in in_pts) * inv_n
        oz = sum(p[2] for p in in_pts) * inv_n

    if plane_normal is not None:
        nx, ny, nz = float(plane_normal[0]), float(plane_normal[1]), float(plane_normal[2])
    elif len(out_pts) >= 3:
        # Newell's method plane normal from outer rim loop
        nx = ny = nz = 0.0
        m = len(out_pts)
        for i in range(m):
            p0 = out_pts[i]
            p1 = out_pts[(i + 1) % m]
            nx += (p0[1] - p1[1]) * (p0[2] + p1[2])
            ny += (p0[2] - p1[2]) * (p0[0] + p1[0])
            nz += (p0[0] - p1[0]) * (p0[1] + p1[1])
    else:
        return in_pts

    nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
    if nlen < 1e-12:
        return in_pts
    nx, ny, nz = nx / nlen, ny / nlen, nz / nlen

    dx = dy = dz = 0.0
    use_ray = False
    denom = 0.0
    if ray_dir is not None:
        rx, ry, rz = float(ray_dir[0]), float(ray_dir[1]), float(ray_dir[2])
        rlen = math.sqrt(rx * rx + ry * ry + rz * rz)
        if rlen > 1e-12:
            dx, dy, dz = rx / rlen, ry / rlen, rz / rlen
            denom = dx * nx + dy * ny + dz * nz
            if abs(denom) >= 0.15:
                use_ray = True

    projected: list[tuple[float, float, float]] = []
    for px, py, pz in in_pts:
        signed_d = (px - ox) * nx + (py - oy) * ny + (pz - oz) * nz
        if use_ray:
            t = -signed_d / denom
            projected.append((px + t * dx, py + t * dy, pz + t * dz))
        else:
            projected.append((px - signed_d * nx, py - signed_d * ny, pz - signed_d * nz))
    return projected


def add_complex_solidify(
    ob: Any,
    thickness: float,
    *,
    thickness_mode: str = "CONSTRAINTS",
    boundary: str = "FLAT",
    offset: float = -1.0,
    use_rim: bool = True,
    use_only_rim: bool = False,
    thickness_clamp: float = 0.0,
) -> Any:
    """Attach a Blender Complex (`NON_MANIFOLD`) Solidify modifier (`CONSTRAINTS` + `FLAT` rims).

    Prevents `SIMPLE` solidify corner spikes, inverted normals, and flared end rims on open,
    chamfered, or multi-branched hard-surface shells across ALL Velum Forge categories.
    """
    m = ob.modifiers.new("Solidify", "SOLIDIFY")
    m.thickness = float(thickness)
    m.offset = float(offset)
    m.use_rim = bool(use_rim)
    m.use_rim_only = bool(use_only_rim)
    if hasattr(m, "thickness_clamp"):
        m.thickness_clamp = max(0.0, float(thickness_clamp))
    if hasattr(m, "solidify_mode"):
        m.solidify_mode = "NON_MANIFOLD"
    if hasattr(m, "nonmanifold_thickness_mode"):
        m.nonmanifold_thickness_mode = str(thickness_mode or "CONSTRAINTS").strip().upper()
    if hasattr(m, "nonmanifold_boundary_mode"):
        m.nonmanifold_boundary_mode = str(boundary or "FLAT").strip().upper()
    return m


def cap_concave_rail_profile_2quads(
    bm: Any,
    ring_verts: Sequence[Any],
    *,
    neck_indices: tuple[int, int] = (1, 4),
    flip: bool = False,
    mat_index: int = 0,
    smooth: bool = False,
) -> list[Any]:
    """Cap a symmetric 6-gon concave Picatinny rail end across its horizontal neck chord into
    EXACTLY 2 strictly convex coplanar quads (zero outside-poking edges, zero inverted BEAUTY tris!).

    Automatically validates strict convexity and consistent normal orientation of both quads across
    `neck_indices` (default `(1, 4)`), falling back to whichever opposite chord `(k, k+3)` yields
    2 strictly convex same-orientation quads if the caller rotated the 6-gon ring indexing.
    """
    ring = list(ring_verts)
    n = len(ring)
    created: list[Any] = []
    mi = int(mat_index)
    sm = bool(smooth)

    def _emit_face(vs: Sequence[Any]) -> None:
        ordered = list(reversed(vs)) if flip else list(vs)
        if len(set(ordered)) < 3:
            return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mi
            f.smooth = sm
            created.append(f)
        except ValueError:
            pass

    if n < 3:
        return created
    if n in (3, 4):
        _emit_face(ring)
        return created

    def _quad_strictly_convex(vs4: Sequence[Any]) -> tuple[bool, Any]:
        p0, p1, p2, p3 = (v.co for v in vs4)
        c0 = (p1 - p0).cross(p2 - p1)
        c1 = (p2 - p1).cross(p3 - p2)
        c2 = (p3 - p2).cross(p0 - p3)
        c3 = (p0 - p3).cross(p1 - p0)
        cs = (c0, c1, c2, c3)
        lens = [float(c.length) for c in cs]
        if min(lens) < 1e-12:
            return (False, None)
        n0 = cs[0] / lens[0]
        for c, ln in zip(cs[1:], lens[1:]):
            if float((c / ln).dot(n0)) < 0.95:
                return (False, None)
        return (True, n0)

    if n == 6:
        ia_req = int(neck_indices[0]) % 6
        ib_req = int(neck_indices[1]) % 6
        candidates: list[tuple[int, int]] = []
        if (ib_req - ia_req) % 6 == 3:
            candidates.append((ia_req, ib_req))
        for k in (1, 2, 0):
            pair = (k, (k + 3) % 6)
            if pair not in candidates:
                candidates.append(pair)

        chosen_pair: tuple[list[Any], list[Any]] | None = None
        for ia, ib in candidates:
            q1 = [ring[ia], ring[(ia + 1) % 6], ring[(ia + 2) % 6], ring[ib]]
            q2 = [ring[ib], ring[(ib + 1) % 6], ring[(ib + 2) % 6], ring[ia]]
            ok1, n1 = _quad_strictly_convex(q1)
            ok2, n2 = _quad_strictly_convex(q2)
            if ok1 and ok2 and n1 is not None and n2 is not None and float(n1.dot(n2)) > 0.95:
                chosen_pair = (q1, q2)
                break
        if chosen_pair is None:
            ia, ib = candidates[0]
            chosen_pair = (
                [ring[ia], ring[(ia + 1) % 6], ring[(ia + 2) % 6], ring[ib]],
                [ring[ib], ring[(ib + 1) % 6], ring[(ib + 2) % 6], ring[ia]],
            )
        _emit_face(chosen_pair[0])
        _emit_face(chosen_pair[1])
        return created

    # General symmetric even-ring fallback (e.g. 8-gon chamfered rail profile -> parallel convex quads)
    if n % 2 == 0:
        half = n // 2
        ia_s = int(neck_indices[0]) % n if neck_indices else 0
        rot = ring[ia_s:] + ring[:ia_s]
        for k in range(half - 1):
            _emit_face((rot[k], rot[k + 1], rot[n - 2 - k], rot[n - 1 - k]))
        return created

    _emit_face(ring)
    return created


def emit_cutout_concentric_bay_grid(
    bm: Any,
    u_bounds: tuple[float, float],
    v_bounds: tuple[float, float],
    cutouts: Sequence[dict[str, Any]],
    *,
    plane_fn: Callable[[float, float], Sequence[float]],
    wall_thickness: float = 0.0,
    ring_width: float | None = None,
    mat_index: int = 0,
    smooth: bool = False,
    emit_inner: bool = True,
    inner_plane_fn: Callable[[float, float], Sequence[float]] | None = None,
    inner_v_bounds: tuple[float, float] | None = None,
    collapse_tb_to_bay_bounds: bool = False,
) -> dict[str, Any]:
    """Emit `mk116`-scaled game-ready cutout/slot panel topology in pure quads (ZERO starbursts!).

    Topology architecture per cutout:
    - **Cutout Rim (`R_in`):** 100% valence-4 vertices (0 tris, 0 poles on cutout edge).
    - **Concentric Holding Loop (`R_hold`):** 1 clean quad ring via `offset_closed_poly_2d` pushing
      exactly 4 valence-5 corner poles 1 ring outward onto the flat panel.
    - **4 Exact Corner Quads + Continuous Full-Height Vertical Bay-Divider Columns:** frames each
      cutout cleanly inside its orthogonal rectangular bay `[bu0, bu1] x [v_lo, v_hi]`.
    - **Orthogonal Horizontal Quad Bridges:** connects consecutive bays 1:1 with matched edge counts
      (100% quads, 0 valence-6+ starbursts, bulk OBB `AR <= 8.0`).
    - **Optional Through-Slot Tunnel + Inner Wall:** when `emit_inner=True` and (`inner_plane_fn`
      is provided or `wall_thickness > 0`), mirrors the exact topology on the inner surface and
      bridges each cutout bore 1:1 (with optional 45-deg countersink chamfer `"chamfer_m"`).

    Returns a dict with created faces and ordered perimeter vertex chains (`outer_top_verts`,
    `outer_bot_verts`, `outer_left_verts`, `outer_right_verts`, `inner_*`, `bay_divider_us`).
    """
    u_lo, u_hi = sorted((float(u_bounds[0]), float(u_bounds[1])))
    v_lo, v_hi = sorted((float(v_bounds[0]), float(v_bounds[1])))
    du_panel = u_hi - u_lo
    dv_panel = v_hi - v_lo
    mi = int(mat_index)
    sm = bool(smooth)
    wt = max(0.0, float(wall_thickness))

    if inner_v_bounds is not None:
        iv_lo, iv_hi = sorted((float(inner_v_bounds[0]), float(inner_v_bounds[1])))
    else:
        iv_lo, iv_hi = v_lo, v_hi

    def _p3(fn: Callable[[float, float], Sequence[float]], u: float, v: float) -> Any:
        c = fn(float(u), float(v))
        return Vector((float(c[0]), float(c[1]), float(c[2])))

    p00 = _p3(plane_fn, u_lo, v_lo)
    p10 = _p3(plane_fn, u_hi, v_lo)
    p01 = _p3(plane_fn, u_lo, v_hi)
    n_out = (p10 - p00).cross(p01 - p00)
    if n_out.length > 1e-12:
        n_out.normalize()
    else:
        n_out = Vector((1.0, 0.0, 0.0))

    do_inner = bool(emit_inner) and (inner_plane_fn is not None or wt > 1e-6)
    if do_inner and inner_plane_fn is None:
        def _default_inner_plane(u: float, v: float) -> tuple[float, float, float]:
            pt = _p3(plane_fn, u, v) - n_out * wt
            return (float(pt.x), float(pt.y), float(pt.z))
        in_fn: Callable[[float, float], Sequence[float]] | None = _default_inner_plane
    else:
        in_fn = inner_plane_fn if do_inner else None

    outer_faces: list[Any] = []
    inner_faces: list[Any] = []
    bore_faces: list[Any] = []

    def _emit_face(vs: Sequence[Any], bucket: list[Any], *, rev: bool = False) -> None:
        ordered = list(reversed(vs)) if rev else list(vs)
        if len(set(ordered)) < 3:
            return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mi
            f.smooth = sm
            bucket.append(f)
        except ValueError:
            pass

    if du_panel < 1e-5 or dv_panel < 1e-5:
        return {
            "outer_faces": outer_faces,
            "inner_faces": inner_faces,
            "bore_faces": bore_faces,
            "outer_top_verts": [],
            "outer_bot_verts": [],
            "outer_left_verts": [],
            "outer_right_verts": [],
            "inner_top_verts": [],
            "inner_bot_verts": [],
            "inner_left_verts": [],
            "inner_right_verts": [],
            "bay_divider_us": [u_lo, u_hi],
            "cutout_count": 0,
        }

    # --- Parse cutout contours into CCW 2D polygons ---
    def _poly_area2(poly: Sequence[tuple[float, float]]) -> float:
        a2 = 0.0
        m = len(poly)
        for i in range(m):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % m]
            a2 += x0 * y1 - x1 * y0
        return a2

    def _dedup_2d_ring(pts: Sequence[tuple[float, float]], eps: float = 1e-6) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for x, y in pts:
            fx, fy = float(x), float(y)
            if not out or math.hypot(fx - out[-1][0], fy - out[-1][1]) > eps:
                out.append((fx, fy))
        if len(out) >= 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= eps:
            out.pop()
        return out

    def _rounded_parallelogram(su0: float, su1: float, sv0: float, sv1: float, radius: float, segs: int, slant_deg: float) -> list[tuple[float, float]]:
        dv_s = sv1 - sv0
        sh = min(0.28 * (su1 - su0), 0.5 * dv_s * math.tan(math.radians(float(slant_deg))))
        raw = [
            (su0, sv0),
            (su1 - 2.0 * sh, sv0),
            (su1, sv1),
            (su0 + 2.0 * sh, sv1),
        ]
        # Round all 4 corners uniformly
        pts_v = [(float(p[0]), float(p[1])) for p in raw]
        r_eff_req = max(0.0, min(float(radius), 0.38 * dv_s, 0.38 * (su1 - su0)))
        if r_eff_req < 1e-6:
            return pts_v
        out_r: list[tuple[float, float]] = []
        m = len(pts_v)
        for i in range(m):
            p_prev = pts_v[(i - 1) % m]
            p_cur = pts_v[i]
            p_next = pts_v[(i + 1) % m]
            d1x, d1y = p_prev[0] - p_cur[0], p_prev[1] - p_cur[1]
            d2x, d2y = p_next[0] - p_cur[0], p_next[1] - p_cur[1]
            l1, l2 = math.hypot(d1x, d1y), math.hypot(d2x, d2y)
            if l1 < 1e-9 or l2 < 1e-9:
                out_r.append(p_cur)
                continue
            u1x, u1y = d1x / l1, d1y / l1
            u2x, u2y = d2x / l2, d2y / l2
            ang = math.acos(max(-1.0, min(1.0, u1x * u2x + u1y * u2y)))
            if ang < 1e-3 or abs(ang - math.pi) < 1e-3:
                out_r.append(p_cur)
                continue
            dist = min(r_eff_req / math.tan(0.5 * ang), 0.45 * l1, 0.45 * l2)
            r_loc = dist * math.tan(0.5 * ang)
            ax, ay = p_cur[0] + u1x * dist, p_cur[1] + u1y * dist
            bx, by = p_cur[0] + u2x * dist, p_cur[1] + u2y * dist
            bsx, bsy = u1x + u2x, u1y + u2y
            bsl = math.hypot(bsx, bsy)
            if bsl < 1e-9:
                out_r.append(p_cur)
                continue
            cx = p_cur[0] + (bsx / bsl) * (r_loc / math.sin(0.5 * ang))
            cy = p_cur[1] + (bsy / bsl) * (r_loc / math.sin(0.5 * ang))
            a0 = math.atan2(ay - cy, ax - cx)
            delta = math.atan2(by - cy, bx - cx) - a0
            while delta > math.pi:
                delta -= 2.0 * math.pi
            while delta < -math.pi:
                delta += 2.0 * math.pi
            for s in range(segs + 1):
                t = a0 + delta * (s / float(segs))
                out_r.append((cx + r_loc * math.cos(t), cy + r_loc * math.sin(t)))
        return _dedup_2d_ring(out_r)

    parsed: list[dict[str, Any]] = []
    v_lo_com = max(v_lo, iv_lo)
    v_hi_com = min(v_hi, iv_hi)

    for spec in cutouts or ():
        if "poly" in spec and spec["poly"] is not None:
            poly_bore = _dedup_2d_ring([(float(p[0]), float(p[1])) for p in spec["poly"]])
        else:
            su0, su1 = sorted((float(spec["u0"]), float(spec["u1"])))
            sv0, sv1 = sorted((float(spec["v0"]), float(spec["v1"])))
            style_s = str(spec.get("style", "rect_rounded")).strip().lower()
            c_segs = max(2, int(spec.get("corner_segs", 2 if style_s in ("mlok", "stadium", "keymod") else 3)))
            r_val = float(spec.get("radius", 0.0020))
            if style_s == "slanted_vent":
                poly_bore = _rounded_parallelogram(
                    su0, su1, sv0, sv1, r_val, c_segs, float(spec.get("slant_deg", 16.0))
                )
            else:
                poly_bore = consistent_rounded_cutout_2d(
                    su0,
                    su1,
                    sv0,
                    sv1,
                    r_val,
                    corner_segs=c_segs,
                    style=style_s,
                    keymod_big_r=float(spec.get("keymod_big_r", 0.0048)),
                    keymod_slot_w=float(spec.get("keymod_slot_w", 0.00594)),
                )
        if len(poly_bore) < 4:
            continue
        if _poly_area2(poly_bore) < 0.0:
            poly_bore = list(reversed(poly_bore))
        ch_m = max(0.0, float(spec.get("chamfer_m", 0.0)))
        if ch_m > 1e-5 and wt > 1e-5:
            ch_m = min(ch_m, wt * 0.55)
        poly_rim = offset_closed_poly_2d(poly_bore, ch_m, miter_limit=2.0) if ch_m > 1e-5 else list(poly_bore)
        us_r = [p[0] for p in poly_rim]
        vs_r = [p[1] for p in poly_rim]
        ru0, ru1, rv0, rv1 = min(us_r), max(us_r), min(vs_r), max(vs_r)
        if ru0 <= u_lo + 1e-4 or ru1 >= u_hi - 1e-4 or rv0 <= v_lo_com + 1e-4 or rv1 >= v_hi_com - 1e-4:
            continue
        parsed.append(
            {
                "poly_bore": poly_bore,
                "poly_rim": poly_rim,
                "chamfer_m": ch_m,
                "bbox": (ru0, ru1, rv0, rv1),
                "bay_u0_req": spec.get("bay_u0"),
                "bay_u1_req": spec.get("bay_u1"),
            }
        )

    parsed.sort(key=lambda item: 0.5 * (item["bbox"][0] + item["bbox"][1]))

    if not parsed:
        # Solid unperforated panel (1 clean quad outer + optional inner)
        vo00 = bm.verts.new(_p3(plane_fn, u_lo, v_lo))
        vo10 = bm.verts.new(_p3(plane_fn, u_hi, v_lo))
        vo11 = bm.verts.new(_p3(plane_fn, u_hi, v_hi))
        vo01 = bm.verts.new(_p3(plane_fn, u_lo, v_hi))
        _emit_face((vo00, vo10, vo11, vo01), outer_faces, rev=False)
        it_v: list[Any] = []
        ib_v: list[Any] = []
        il_v: list[Any] = []
        ir_v: list[Any] = []
        if in_fn is not None:
            vi00 = bm.verts.new(_p3(in_fn, u_lo, iv_lo))
            vi10 = bm.verts.new(_p3(in_fn, u_hi, iv_lo))
            vi11 = bm.verts.new(_p3(in_fn, u_hi, iv_hi))
            vi01 = bm.verts.new(_p3(in_fn, u_lo, iv_hi))
            _emit_face((vi00, vi10, vi11, vi01), inner_faces, rev=True)
            it_v = [vi01, vi11]
            ib_v = [vi00, vi10]
            il_v = [vi00, vi01]
            ir_v = [vi10, vi11]
        return {
            "outer_faces": outer_faces,
            "inner_faces": inner_faces,
            "bore_faces": bore_faces,
            "outer_top_verts": [vo01, vo11],
            "outer_bot_verts": [vo00, vo10],
            "outer_left_verts": [vo00, vo01],
            "outer_right_verts": [vo10, vo11],
            "inner_top_verts": it_v,
            "inner_bot_verts": ib_v,
            "inner_left_verts": il_v,
            "inner_right_verts": ir_v,
            "bay_divider_us": [u_lo, u_hi],
            "cutout_count": 0,
        }

    # --- Compute safe concentric holding-loop width `rw` & rectangular bay bounds ---
    min_v_clr = min(min(p["bbox"][2] - v_lo_com, v_hi_com - p["bbox"][3]) for p in parsed)
    gaps_u = [parsed[i + 1]["bbox"][0] - parsed[i]["bbox"][1] for i in range(len(parsed) - 1)]
    min_u_clr = min([parsed[0]["bbox"][0] - u_lo, u_hi - parsed[-1]["bbox"][1]] + [0.5 * g for g in gaps_u if g > 0.0])
    min_slot_h = min(p["bbox"][3] - p["bbox"][2] for p in parsed)
    max_safe_rw = max(0.00025, min(0.42 * min_v_clr, 0.42 * min_u_clr))
    if ring_width is not None:
        rw_base = max(0.00025, min(float(ring_width), max_safe_rw))
    else:
        rw_base = max(0.00025, min(0.0018, 0.34 * min_v_clr, 0.34 * min_u_clr, 0.28 * min_slot_h))

    def _ring_quads_positive(p_in: Sequence[tuple[float, float]], p_out: Sequence[tuple[float, float]]) -> bool:
        # CCW outer-ring quad is `(p_in[kn], p_in[k], p_out[k], p_out[kn])` (exact match to `_emit_face`!)
        m = len(p_in)
        for k in range(m):
            kn = (k + 1) % m
            a, b, c, d = p_in[kn], p_in[k], p_out[k], p_out[kn]
            s1 = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
            s2 = (c[0] - a[0]) * (d[1] - a[1]) - (c[1] - a[1]) * (d[0] - a[0])
            s3 = (c[0] - b[0]) * (d[1] - b[1]) - (c[1] - b[1]) * (d[0] - b[0])
            s4 = (d[0] - b[0]) * (a[1] - b[1]) - (d[1] - b[1]) * (a[0] - b[0])
            if min(s1, s2, s3, s4) <= 1e-13:
                return False
        return True

    for item in parsed:
        rw_i = rw_base
        poly_hold = offset_closed_poly_2d(item["poly_rim"], rw_i, miter_limit=2.0)
        for _ in range(5):
            uh = [p[0] for p in poly_hold]
            vh = [p[1] for p in poly_hold]
            if (
                min(uh) > u_lo + 1e-4
                and max(uh) < u_hi - 1e-4
                and min(vh) > v_lo_com + 1e-4
                and max(vh) < v_hi_com - 1e-4
                and _ring_quads_positive(item["poly_rim"], poly_hold)
            ):
                break
            rw_i *= 0.65
            poly_hold = offset_closed_poly_2d(item["poly_rim"], rw_i, miter_limit=2.0)
        item["poly_hold"] = poly_hold
        item["rw"] = rw_i
        uh = [p[0] for p in poly_hold]
        vh = [p[1] for p in poly_hold]
        item["hold_bbox"] = (min(uh), max(uh), min(vh), max(vh))

    # --- Helper: split each CCW cutout ring into 4 monotonic sides + unify opposite counts ---
    def _find_4_corners(poly: Sequence[tuple[float, float]]) -> tuple[int, int, int, int]:
        n_p = len(poly)
        us_p = [p[0] for p in poly]
        vs_p = [p[1] for p in poly]
        u0_p, u1_p = min(us_p), max(us_p)
        v0_p, v1_p = min(vs_p), max(vs_p)
        du_p = max(1e-9, u1_p - u0_p)
        dv_p = max(1e-9, v1_p - v0_p)
        norms = [((p[0] - u0_p) / du_p, (p[1] - v0_p) / dv_p) for p in poly]
        i_bl = min(range(n_p), key=lambda k: norms[k][0] + norms[k][1])
        i_br = max(range(n_p), key=lambda k: norms[k][0] - norms[k][1])
        i_tr = max(range(n_p), key=lambda k: norms[k][0] + norms[k][1])
        i_tl = min(range(n_p), key=lambda k: norms[k][0] - norms[k][1])
        # Verify strictly distinct cyclic CCW order i_bl -> i_br -> i_tr -> i_tl
        d_br = (i_br - i_bl) % n_p
        d_tr = (i_tr - i_bl) % n_p
        d_tl = (i_tl - i_bl) % n_p
        if len({i_bl, i_br, i_tr, i_tl}) == 4 and (0 < d_br < d_tr < d_tl < n_p):
            return (i_bl, i_br, i_tr, i_tl)
        q = max(1, n_p // 4)
        return (0, q, 2 * q, 3 * q)

    def _cyclic_indices(n_p: int, a: int, b: int) -> list[int]:
        out = [a]
        cur = a
        for _ in range(n_p):
            if cur == b:
                break
            cur = (cur + 1) % n_p
            out.append(cur)
        return out

    def _subdivide_side(
        rings: list[list[tuple[float, float]]],
        c_idxs: list[int],
        side_slot: int,
        target_segs: int,
    ) -> tuple[list[list[tuple[float, float]]], list[int]]:
        """Subdivide the longest edge(s) along `side_slot` (0=bot,1=right,2=top,3=left) in all rings 1:1."""
        rings_out = [list(r) for r in rings]
        cs = list(c_idxs)
        while True:
            n_p = len(rings_out[0])
            a = cs[side_slot]
            b = cs[(side_slot + 1) % 4]
            idxs = _cyclic_indices(n_p, a, b)
            cur_segs = len(idxs) - 1
            if cur_segs >= target_segs:
                break
            # Pick longest segment on outer holding ring (rings_out[-1])
            ref_r = rings_out[-1]
            best_pos = max(
                range(cur_segs),
                key=lambda k: math.hypot(
                    ref_r[idxs[k + 1]][0] - ref_r[idxs[k]][0],
                    ref_r[idxs[k + 1]][1] - ref_r[idxs[k]][1],
                ),
            )
            ins_after = idxs[best_pos]
            ins_next = idxs[best_pos + 1]
            ins_at = ins_after + 1
            for r in rings_out:
                pa, pb = r[ins_after], r[ins_next]
                r.insert(ins_at, (0.5 * (pa[0] + pb[0]), 0.5 * (pa[1] + pb[1])))
            cs = [ci + (1 if ci >= ins_at else 0) for ci in cs]
        return rings_out, cs

    def _prune_collinear_on_rings(
        rings: list[list[tuple[float, float]]],
        c_idxs: list[int],
    ) -> tuple[list[list[tuple[float, float]]], list[int]]:
        ref = rings[0]
        n_p = len(ref)
        c_set = set(c_idxs)
        keep: list[int] = []
        for k in range(n_p):
            if k in c_set:
                keep.append(k)
                continue
            pa, pb, pc = ref[(k - 1) % n_p], ref[k], ref[(k + 1) % n_p]
            dx1, dy1 = pb[0] - pa[0], pb[1] - pa[1]
            dx2, dy2 = pc[0] - pb[0], pc[1] - pb[1]
            l1, l2 = math.hypot(dx1, dy1), math.hypot(dx2, dy2)
            if l1 > 1e-9 and l2 > 1e-9 and ((dx1 * dx2 + dy1 * dy2) / (l1 * l2)) > 0.9998:
                continue
            keep.append(k)
        imap = {old_i: new_i for new_i, old_i in enumerate(keep)}
        return ([[r[i] for i in keep] for r in rings], [imap[ci] for ci in c_idxs])

    def _split_long_edges_on_rings(
        rings: list[list[tuple[float, float]]],
        c_idxs: list[int],
        max_edge_len: float,
    ) -> tuple[list[list[tuple[float, float]]], list[int]]:
        """Uniformly split any holding-ring edge longer than `max_edge_len` across all 3 rings 1:1 (symmetric!)."""
        if max_edge_len <= 1e-6:
            return rings, c_idxs
        ref_r = rings[-1]
        n_p = len(ref_r)
        new_rings: list[list[tuple[float, float]]] = [[] for _ in rings]
        old_to_new: list[int] = [0] * n_p
        for k in range(n_p):
            kn = (k + 1) % n_p
            old_to_new[k] = len(new_rings[0])
            el = math.hypot(ref_r[kn][0] - ref_r[k][0], ref_r[kn][1] - ref_r[k][1])
            n_sub = max(1, int(math.ceil(el / max_edge_len)))
            for r_idx, r in enumerate(rings):
                pa, pb = r[k], r[kn]
                new_rings[r_idx].append(pa)
                for s in range(1, n_sub):
                    t = s / float(n_sub)
                    new_rings[r_idx].append((pa[0] + (pb[0] - pa[0]) * t, pa[1] + (pb[1] - pa[1]) * t))
        return new_rings, [old_to_new[ci] for ci in c_idxs]

    # First pass: align each slot's own bot==top and left==right, and discover max_mv across the row
    max_mv = 1
    for item in parsed:
        rings_3 = [item["poly_bore"], item["poly_rim"], item["poly_hold"]]
        cs = list(_find_4_corners(item["poly_hold"]))
        rings_3, cs = _prune_collinear_on_rings(rings_3, cs)
        # Uniformly split long straight edges so concentric holding-loop quads stay AR <= 6.0 & 100% symmetric!
        rw_item = max(0.0004, float(item.get("rw", rw_base)))
        rings_3, cs = _split_long_edges_on_rings(rings_3, cs, max(0.0020, 5.8 * rw_item))
        n_p = len(rings_3[0])
        m_b = len(_cyclic_indices(n_p, cs[0], cs[1])) - 1
        m_r = len(_cyclic_indices(n_p, cs[1], cs[2])) - 1
        m_t = len(_cyclic_indices(n_p, cs[2], cs[3])) - 1
        m_l = len(_cyclic_indices(n_p, cs[3], cs[0])) - 1
        mu_t = max(1, m_b, m_t)
        if collapse_tb_to_bay_bounds and (mu_t % 2 == 0):
            mu_t += 1  # Odd M_u -> M_u+2 is odd -> 100% pure-quad 3->1 / 5->1 transition!
        mv_t = max(1, m_r, m_l)
        rings_3, cs = _subdivide_side(rings_3, cs, 0, mu_t)
        rings_3, cs = _subdivide_side(rings_3, cs, 2, mu_t)
        rings_3, cs = _subdivide_side(rings_3, cs, 1, mv_t)
        rings_3, cs = _subdivide_side(rings_3, cs, 3, mv_t)
        item["poly_bore"], item["poly_rim"], item["poly_hold"] = rings_3
        item["corners"] = cs
        item["mu"] = mu_t
        item["mv"] = mv_t
        if mv_t > max_mv:
            max_mv = mv_t

    # Second pass: unify `mv == max_mv` across ALL slots so inter-slot bridges are 1:1 orthogonal quads!
    for item in parsed:
        if item["mv"] < max_mv:
            rings_3 = [item["poly_bore"], item["poly_rim"], item["poly_hold"]]
            cs = list(item["corners"])
            rings_3, cs = _subdivide_side(rings_3, cs, 1, max_mv)
            rings_3, cs = _subdivide_side(rings_3, cs, 3, max_mv)
            item["poly_bore"], item["poly_rim"], item["poly_hold"] = rings_3
            item["corners"] = cs
            item["mv"] = max_mv

    # --- Partition U into clean bay columns + inter-slot bridge columns ---
    n_slots = len(parsed)
    bay_u_bounds: list[tuple[float, float]] = []
    for i in range(n_slots):
        hu0, hu1, _hv0, _hv1 = parsed[i]["hold_bbox"]
        if i == 0:
            gap_l = hu0 - u_lo
            if parsed[i]["bay_u0_req"] is not None:
                bu0 = max(u_lo, min(float(parsed[i]["bay_u0_req"]), hu0 - 0.0003))
            elif gap_l >= 0.0028:
                bu0 = max(u_lo + 0.0010, hu0 - min(0.0020, 0.42 * gap_l))
            else:
                bu0 = u_lo
        else:
            prev_hu1 = parsed[i - 1]["hold_bbox"][1]
            gap_mid = hu0 - prev_hu1
            if parsed[i]["bay_u0_req"] is not None:
                bu0 = max(bay_u_bounds[i - 1][1], min(float(parsed[i]["bay_u0_req"]), hu0 - 0.0003))
            elif gap_mid >= 0.0024:
                bu0 = hu0 - 0.30 * gap_mid
            else:
                bu0 = 0.5 * (prev_hu1 + hu0)

        if i == n_slots - 1:
            gap_r = u_hi - hu1
            if parsed[i]["bay_u1_req"] is not None:
                bu1 = min(u_hi, max(float(parsed[i]["bay_u1_req"]), hu1 + 0.0003))
            elif gap_r >= 0.0028:
                bu1 = min(u_hi - 0.0010, hu1 + min(0.0020, 0.42 * gap_r))
            else:
                bu1 = u_hi
        else:
            next_hu0 = parsed[i + 1]["hold_bbox"][0]
            gap_mid = next_hu0 - hu1
            if parsed[i]["bay_u1_req"] is not None:
                bu1 = min(next_hu0 - 0.0003, max(float(parsed[i]["bay_u1_req"]), hu1 + 0.0003))
            elif gap_mid >= 0.0024:
                bu1 = hu1 + 0.30 * gap_mid
            else:
                bu1 = 0.5 * (hu1 + next_hu0)

        bay_u_bounds.append((bu0, bu1))

    def _strict_monotone_ticks(
        vals: Sequence[float],
        lo: float,
        hi: float,
        *,
        uniform_blend: float = 0.0,
    ) -> list[float]:
        """Clamp/project `vals` strictly inside `(lo, hi)` with strictly increasing order."""
        k_n = len(vals)
        if k_n == 0:
            return []
        span = max(1e-6, hi - lo)
        pad = min(0.00035, span * 0.08)
        a_lo = lo + pad
        a_hi = hi - pad
        if a_hi <= a_lo + 1e-7:
            a_lo, a_hi = lo + 0.1 * span, hi - 0.1 * span
        # Optional relaxation toward uniform spacing prevents <1 mm corner-arc clumps on bay dividers!
        ub = max(0.0, min(1.0, float(uniform_blend)))
        raw_v = [float(x) for x in vals]
        if ub > 1e-6:
            unif = [lo + span * ((j + 1) / float(k_n + 1)) for j in range(k_n)]
            raw_v = [raw_v[j] * (1.0 - ub) + unif[j] * ub for j in range(k_n)]
        # Start from clamped target coordinates, then enforce strict forward & backward spacing
        min_step = min(0.00015, (a_hi - a_lo) / float(max(2, 2 * k_n)))
        res = [max(a_lo, min(a_hi, x)) for x in raw_v]
        for j in range(1, k_n):
            if res[j] < res[j - 1] + min_step:
                res[j] = res[j - 1] + min_step
        if res[-1] > a_hi:
            res[-1] = a_hi
            for j in range(k_n - 2, -1, -1):
                if res[j] > res[j + 1] - min_step:
                    res[j] = res[j + 1] - min_step
        # Final fallback to uniform spacing if extreme clamping occurred
        if res[0] < a_lo - 1e-7 or any(res[j + 1] <= res[j] + 1e-8 for j in range(k_n - 1)):
            res = [a_lo + (a_hi - a_lo) * (j / float(max(1, k_n - 1))) for j in range(k_n)]
        return res

    # Decide ONCE across outer & inner layers whether `collapse_tb_to_bay_bounds` runs so both
    # layers ALWAYS share identical perimeter vertex counts (`len(outer_left_verts) == len(inner_left_verts)` etc.)!
    shared_can_collapse_tb = False
    shared_v_bay_lo = v_lo_com
    shared_v_bay_hi = v_hi_com
    if collapse_tb_to_bay_bounds:
        min_hv0 = min(item["hold_bbox"][2] for item in parsed)
        max_hv1 = max(item["hold_bbox"][3] for item in parsed)
        max_bay_w = max(bu1 - bu0 for bu0, bu1 in bay_u_bounds)
        pad_bay_v = min(0.0014, 0.30 * min(min_hv0 - v_lo_com, v_hi_com - max_hv1))
        cand_lo = min_hv0 - max(0.0005, pad_bay_v)
        cand_hi = max_hv1 + max(0.0005, pad_bay_v)
        m_bot_com = cand_lo - v_lo_com
        m_top_com = v_hi_com - cand_hi
        if m_bot_com >= max(0.0018, 0.14 * max_bay_w) and m_top_com >= max(0.0018, 0.14 * max_bay_w):
            shared_can_collapse_tb = True
            shared_v_bay_lo = cand_lo
            shared_v_bay_hi = cand_hi

    # Precompute shared horizontal split counts for solid end columns & inter-slot bridges so
    # wide solid zones NEVER stretch past `AR <= 7.5` (and outer/inner layers stay 100% matched!)
    _v_lo_ref = shared_v_bay_lo if shared_can_collapse_tb else v_lo_com
    _v_hi_ref = shared_v_bay_hi if shared_can_collapse_tb else v_hi_com
    _dv_est_min = max(0.0008, (_v_hi_ref - _v_lo_ref) / float(max(2, max_mv + 2)) * 0.65)
    _max_col_w = max(0.005, 5.8 * _dv_est_min)
    n_sub_left = (
        max(1, int(math.ceil((bay_u_bounds[0][0] - u_lo) / _max_col_w)))
        if bay_u_bounds[0][0] > u_lo + 1e-6
        else 0
    )
    n_sub_right = (
        max(1, int(math.ceil((u_hi - bay_u_bounds[-1][1]) / _max_col_w)))
        if bay_u_bounds[-1][1] < u_hi - 1e-6
        else 0
    )
    n_sub_bridges: list[int] = [
        max(1, int(math.ceil((bay_u_bounds[i + 1][0] - bay_u_bounds[i][1]) / _max_col_w)))
        if (bay_u_bounds[i + 1][0] - bay_u_bounds[i][1]) > 1e-6
        else 0
        for i in range(n_slots - 1)
    ]

    # --- Emit a single layer (outer or inner) using exact mk116 Option 2 concentric bay topology ---
    def _emit_layer(
        layer_fn: Callable[[float, float], Sequence[float]],
        v_lo_l: float,
        v_hi_l: float,
        *,
        is_inner: bool,
    ) -> dict[str, Any]:
        bucket = inner_faces if is_inner else outer_faces
        rev = bool(is_inner)

        can_collapse_tb = shared_can_collapse_tb
        v_bay_lo = shared_v_bay_lo if can_collapse_tb else v_lo_l
        v_bay_hi = shared_v_bay_hi if can_collapse_tb else v_hi_l

        # Build per-bay boundary vertex columns & rings
        bay_left_cols: list[list[Any]] = []    # ordered bottom->top along u = bu0_i (len = max_mv + 3)
        bay_right_cols: list[list[Any]] = []   # ordered bottom->top along u = bu1_i (len = max_mv + 3)
        bay_left_vs: list[list[float]] = []    # matching v coordinates along u = bu0_i
        bay_right_vs: list[list[float]] = []   # matching v coordinates along u = bu1_i
        bay_top_chains: list[list[Any]] = []   # ordered left->right along v = v_bay_hi (len = mu_i + 3)
        bay_bot_chains: list[list[Any]] = []   # ordered left->right along v = v_bay_lo (len = mu_i + 3)
        rim_rings_layer: list[list[Any]] = []  # R_in (outer: poly_rim, inner: poly_bore)

        for i, item in enumerate(parsed):
            bu0, bu1 = bay_u_bounds[i]
            poly_hold = item["poly_hold"]
            poly_in = item["poly_bore"] if is_inner else item["poly_rim"]
            n_p = len(poly_hold)
            c_bl, c_br, c_tr, c_tl = item["corners"]

            idx_bot = _cyclic_indices(n_p, c_bl, c_br)                # left -> right
            idx_right = _cyclic_indices(n_p, c_br, c_tr)              # bot -> top
            idx_top = list(reversed(_cyclic_indices(n_p, c_tr, c_tl)))# left -> right
            idx_left = list(reversed(_cyclic_indices(n_p, c_tl, c_bl)))# bot -> top

            # 1. Create cutout rim (`R_in`) and concentric holding loop (`R_hold`)
            r_in = [bm.verts.new(_p3(layer_fn, u, v)) for u, v in poly_in]
            r_hold = [bm.verts.new(_p3(layer_fn, u, v)) for u, v in poly_hold]
            rim_rings_layer.append(r_in)

            # Bridge R_in -> R_hold (100% quads, 100% valence-4 on R_in!)
            for k in range(n_p):
                kn = (k + 1) % n_p
                _emit_face((r_in[kn], r_in[k], r_hold[k], r_hold[kn]), bucket, rev=rev)

            # 2. Compute strictly monotonic bay perimeter ticks aligned to R_hold's 4 sides
            u_bot_t = _strict_monotone_ticks([poly_hold[k][0] for k in idx_bot], bu0, bu1)
            u_top_t = _strict_monotone_ticks([poly_hold[k][0] for k in idx_top], bu0, bu1)
            v_right_t = _strict_monotone_ticks([poly_hold[k][1] for k in idx_right], v_bay_lo, v_bay_hi, uniform_blend=0.45)
            v_left_t = _strict_monotone_ticks([poly_hold[k][1] for k in idx_left], v_bay_lo, v_bay_hi, uniform_blend=0.45)

            # Reuse previous bay's right column directly if this bay shares its left divider (`bu0 == prev_bu1`)!
            if i > 0 and abs(bu0 - bay_u_bounds[i - 1][1]) < 1e-6:
                col_l = bay_right_cols[i - 1]
                col_l_vs = bay_right_vs[i - 1]
            else:
                col_l_vs = [v_bay_lo] + list(v_left_t) + [v_bay_hi]
                col_l = [bm.verts.new(_p3(layer_fn, bu0, vv)) for vv in col_l_vs]

            col_r_vs = [v_bay_lo] + list(v_right_t) + [v_bay_hi]
            col_r = [bm.verts.new(_p3(layer_fn, bu1, vv)) for vv in col_r_vs]
            row_b = [col_l[0]] + [bm.verts.new(_p3(layer_fn, uu, v_bay_lo)) for uu in u_bot_t] + [col_r[0]]
            row_t = [col_l[-1]] + [bm.verts.new(_p3(layer_fn, uu, v_bay_hi)) for uu in u_top_t] + [col_r[-1]]

            bay_left_cols.append(col_l)
            bay_right_cols.append(col_r)
            bay_left_vs.append(col_l_vs)
            bay_right_vs.append(col_r_vs)
            bay_bot_chains.append(row_b)
            bay_top_chains.append(row_t)

            # 3. Emit the 4 exact orthogonal corner quads (pushes the 4 v5 poles onto R_hold!)
            _emit_face((col_l[0], row_b[1], r_hold[c_bl], col_l[1]), bucket, rev=rev)
            _emit_face((row_b[-2], col_r[0], col_r[1], r_hold[c_br]), bucket, rev=rev)
            _emit_face((r_hold[c_tr], col_r[-2], col_r[-1], row_t[-2]), bucket, rev=rev)
            _emit_face((col_l[-2], r_hold[c_tl], row_t[1], col_l[-1]), bucket, rev=rev)

            # 4. Emit the 4 orthogonal side-framing quad strips bridging R_hold -> bay perimeter!
            for k in range(len(idx_bot) - 1):
                _emit_face((row_b[k + 1], row_b[k + 2], r_hold[idx_bot[k + 1]], r_hold[idx_bot[k]]), bucket, rev=rev)
            for k in range(len(idx_right) - 1):
                _emit_face((r_hold[idx_right[k]], col_r[k + 1], col_r[k + 2], r_hold[idx_right[k + 1]]), bucket, rev=rev)
            for k in range(len(idx_top) - 1):
                _emit_face((r_hold[idx_top[k]], r_hold[idx_top[k + 1]], row_t[k + 2], row_t[k + 1]), bucket, rev=rev)
            for k in range(len(idx_left) - 1):
                _emit_face((col_l[k + 1], r_hold[idx_left[k]], r_hold[idx_left[k + 1]], col_l[k + 2]), bucket, rev=rev)

        def _emit_subdivided_strip(
            u_a: float,
            u_b: float,
            col_a: list[Any],
            vs_a: list[float],
            col_b: list[Any],
            vs_b: list[float],
            n_sub: int,
        ) -> tuple[list[float], list[list[Any]]]:
            """Bridge `col_a` -> `col_b` with `n_sub` vertical pure-quad columns (AR <= 7.5!)."""
            cols_seq: list[list[Any]] = [col_a]
            us_mid: list[float] = []
            for s_k in range(1, n_sub):
                t_s = s_k / float(n_sub)
                u_s = u_a + (u_b - u_a) * t_s
                us_mid.append(u_s)
                c_mid = [
                    bm.verts.new(_p3(layer_fn, u_s, vs_a[j] * (1.0 - t_s) + vs_b[j] * t_s))
                    for j in range(len(col_a))
                ]
                cols_seq.append(c_mid)
            cols_seq.append(col_b)
            for s_k in range(len(cols_seq) - 1):
                ca_k, cb_k = cols_seq[s_k], cols_seq[s_k + 1]
                for j in range(len(ca_k) - 1):
                    _emit_face((ca_k[j], cb_k[j], cb_k[j + 1], ca_k[j + 1]), bucket, rev=rev)
            return us_mid, cols_seq

        # 5. Emit orthogonal horizontal quad bridges between consecutive bays (subdivided if wide!)
        bridge_cols_all: list[tuple[list[float], list[list[Any]]]] = []
        for i in range(n_slots - 1):
            if n_sub_bridges[i] <= 0:
                bridge_cols_all.append(([], []))
                continue
            us_m, cols_m = _emit_subdivided_strip(
                bay_u_bounds[i][1],
                bay_u_bounds[i + 1][0],
                bay_right_cols[i],
                bay_right_vs[i],
                bay_left_cols[i + 1],
                bay_left_vs[i + 1],
                n_sub_bridges[i],
            )
            bridge_cols_all.append((us_m, cols_m))

        # 6. Emit left (`u_lo -> bu0_0`) and right (`bu1_{-1} -> u_hi`) solid end columns!
        left_us_mid: list[float] = []
        left_cols_seq: list[list[Any]] = []
        if n_sub_left > 0:
            v_first = list(bay_left_vs[0])
            col_start = [bm.verts.new(_p3(layer_fn, u_lo, vv)) for vv in v_first]
            left_us_mid, left_cols_seq = _emit_subdivided_strip(
                u_lo, bay_u_bounds[0][0], col_start, v_first, bay_left_cols[0], bay_left_vs[0], n_sub_left
            )
        else:
            col_start = bay_left_cols[0]

        right_us_mid: list[float] = []
        right_cols_seq: list[list[Any]] = []
        if n_sub_right > 0:
            v_last = list(bay_right_vs[-1])
            col_end = [bm.verts.new(_p3(layer_fn, u_hi, vv)) for vv in v_last]
            right_us_mid, right_cols_seq = _emit_subdivided_strip(
                bay_u_bounds[-1][1], u_hi, bay_right_cols[-1], bay_right_vs[-1], col_end, v_last, n_sub_right
            )
        else:
            col_end = bay_right_cols[-1]

        # 7. Optional clean per-bay top/bottom collapse onto bay-divider outer boundary `[u_lo, ..., u_hi]`
        if can_collapse_tb:
            div_us_ordered: list[float] = [u_lo]
            for uu_m in left_us_mid:
                if uu_m > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(uu_m)
            for i, (bu0, bu1) in enumerate(bay_u_bounds):
                if bu0 > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(bu0)
                if bu1 > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(bu1)
                if i < n_slots - 1:
                    for uu_m in bridge_cols_all[i][0]:
                        if uu_m > div_us_ordered[-1] + 1e-6:
                            div_us_ordered.append(uu_m)
            for uu_m in right_us_mid:
                if uu_m > div_us_ordered[-1] + 1e-6:
                    div_us_ordered.append(uu_m)
            if u_hi > div_us_ordered[-1] + 1e-6:
                div_us_ordered.append(u_hi)

            outer_top_v = [bm.verts.new(_p3(layer_fn, uu, v_hi_l)) for uu in div_us_ordered]
            outer_bot_v = [bm.verts.new(_p3(layer_fn, uu, v_lo_l)) for uu in div_us_ordered]

            def _u_idx(u_val: float) -> int:
                return min(range(len(div_us_ordered)), key=lambda idx: abs(div_us_ordered[idx] - u_val))

            # Collapse each slot bay top & bottom chain -> 2-vert bay span
            for i in range(n_slots):
                bu0, bu1 = bay_u_bounds[i]
                ia, ib = _u_idx(bu0), _u_idx(bu1)
                new_t = emit_local_density_transition(
                    bm, bay_top_chains[i], [outer_top_v[ia], outer_top_v[ib]],
                    pure_quad=True, flip=rev, mat_idx=mi, max_aspect=8.0, max_corner_valence=6,
                )
                new_b = emit_local_density_transition(
                    bm, bay_bot_chains[i], [outer_bot_v[ia], outer_bot_v[ib]],
                    pure_quad=True, flip=(not rev), mat_idx=mi, max_aspect=8.0, max_corner_valence=6,
                )
                for f in new_t + new_b:
                    f.smooth = sm
                    bucket.append(f)

            # Bridge solid gap / end bands above v_bay_hi and below v_bay_lo with 1 pure quad per sub-col!
            def _bridge_solid_tb(cols_seq: list[list[Any]], u_a: float, u_b: float, us_m: list[float]) -> None:
                u_seq = [u_a] + list(us_m) + [u_b]
                for s_k in range(len(cols_seq) - 1):
                    ia_k = _u_idx(u_seq[s_k])
                    ib_k = _u_idx(u_seq[s_k + 1])
                    _emit_face((cols_seq[s_k][-1], cols_seq[s_k + 1][-1], outer_top_v[ib_k], outer_top_v[ia_k]), bucket, rev=rev)
                    _emit_face((outer_bot_v[ia_k], outer_bot_v[ib_k], cols_seq[s_k + 1][0], cols_seq[s_k][0]), bucket, rev=rev)

            if n_sub_left > 0:
                _bridge_solid_tb(left_cols_seq, u_lo, bay_u_bounds[0][0], left_us_mid)
            for i in range(n_slots - 1):
                if n_sub_bridges[i] > 0:
                    _bridge_solid_tb(bridge_cols_all[i][1], bay_u_bounds[i][1], bay_u_bounds[i + 1][0], bridge_cols_all[i][0])
            if n_sub_right > 0:
                _bridge_solid_tb(right_cols_seq, bay_u_bounds[-1][1], u_hi, right_us_mid)

            left_perim = [outer_bot_v[0]] + list(col_start) + [outer_top_v[0]]
            right_perim = [outer_bot_v[-1]] + list(col_end) + [outer_top_v[-1]]
            top_perim = outer_top_v
            bot_perim = outer_bot_v
        else:
            # Assemble ordered perimeter chains without duplicate corner verts
            top_perim = []
            bot_perim = []
            if n_sub_left > 0:
                for col_s in left_cols_seq[:-1]:
                    top_perim.append(col_s[-1])
                    bot_perim.append(col_s[0])
            for i in range(n_slots):
                for v in bay_top_chains[i]:
                    if not top_perim or top_perim[-1] != v:
                        top_perim.append(v)
                for v in bay_bot_chains[i]:
                    if not bot_perim or bot_perim[-1] != v:
                        bot_perim.append(v)
                if i < n_slots - 1 and n_sub_bridges[i] > 1:
                    for col_s in bridge_cols_all[i][1][1:-1]:
                        top_perim.append(col_s[-1])
                        bot_perim.append(col_s[0])
            if n_sub_right > 0:
                for col_s in right_cols_seq[1:]:
                    top_perim.append(col_s[-1])
                    bot_perim.append(col_s[0])
            left_perim = list(col_start)
            right_perim = list(col_end)

        return {
            "top": top_perim,
            "bot": bot_perim,
            "left": left_perim,
            "right": right_perim,
            "rims": rim_rings_layer,
        }

    out_res = _emit_layer(plane_fn, v_lo, v_hi, is_inner=False)
    in_res: dict[str, Any] | None = None
    if in_fn is not None:
        in_res = _emit_layer(in_fn, iv_lo, iv_hi, is_inner=True)
        # Bridge through-slot bore tunnels (and optional 45-deg countersink chamfer lips) 1:1!
        for i, item in enumerate(parsed):
            r_out = out_res["rims"][i]
            r_in = in_res["rims"][i]
            ch_m = item["chamfer_m"]
            m_r = len(r_out)
            if ch_m > 1e-5:
                r_step = [bm.verts.new(_p3(plane_fn, u, v) - n_out * ch_m) for u, v in item["poly_bore"]]
                for k in range(m_r):
                    kn = (k + 1) % m_r
                    _emit_face((r_out[k], r_out[kn], r_step[kn], r_step[k]), bore_faces, rev=False)
                    _emit_face((r_step[k], r_step[kn], r_in[kn], r_in[k]), bore_faces, rev=False)
            else:
                for k in range(m_r):
                    kn = (k + 1) % m_r
                    _emit_face((r_out[k], r_out[kn], r_in[kn], r_in[k]), bore_faces, rev=False)

    div_us: list[float] = [u_lo]
    for bu0, bu1 in bay_u_bounds:
        if bu0 > div_us[-1] + 1e-6:
            div_us.append(bu0)
        if bu1 > div_us[-1] + 1e-6:
            div_us.append(bu1)
    if u_hi > div_us[-1] + 1e-6:
        div_us.append(u_hi)

    return {
        "outer_faces": outer_faces,
        "inner_faces": inner_faces,
        "bore_faces": bore_faces,
        "outer_top_verts": out_res["top"],
        "outer_bot_verts": out_res["bot"],
        "outer_left_verts": out_res["left"],
        "outer_right_verts": out_res["right"],
        "inner_top_verts": in_res["top"] if in_res is not None else [],
        "inner_bot_verts": in_res["bot"] if in_res is not None else [],
        "inner_left_verts": in_res["left"] if in_res is not None else [],
        "inner_right_verts": in_res["right"] if in_res is not None else [],
        "bay_divider_us": div_us,
        "cutout_count": len(parsed),
    }
