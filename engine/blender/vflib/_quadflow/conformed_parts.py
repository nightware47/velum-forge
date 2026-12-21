"""QA-Safe-by-Construction Conformed Topology Primitives (`vflib._quadflow.conformed_parts`).

Universal pure-quad / zero-starburst / zero-Z-fighting BMesh primitives shared across ALL 8 Velum Forge
categories (building/arch, weapon, ugc, vehicle/boat, prop, cad, organic, retexture):
  1. `cap_ring_coons_quad`                — Generalized N-vertex pure-quad Coons dome/flat ring cap (0 poles!).
  2. `bridge_2to1_ring`                   — Phase-aligned 2N->N rigid/hidden transition ring (0 starbursts!).
  3. `extrude_welded_rim_flange_bmesh`    — Shared-vertex rim-welded pure-quad flange/visor/brim/fender/hood
                                            with smooth pure-quad curved/filleted end-corners & ZERO_UV=0.
  4. `add_conformed_domed_disc_bmesh`     — Pure-quad Coons domed hardware disc auto-conformed onto `host_bvh`
                                            (0 starbursts, 0 S6-B cantilever float, 0 Z-fighting, `pure_quad` option).
  5. `sample_host_loop_strap_stations`    — 1:1 host-loop station sampler (0.000 mm chordal sag).
  6. `add_conformed_strap_bmesh`          — Surface-conforming curved strap/trim/sling/molding with slim skived
                                            beveled rounded anchor tabs & non-sliver 2-quad beveled end caps.

Pure-Python importable outside Blender (guarded `bpy`/`bmesh`/`mathutils`).
"""
from __future__ import annotations

import math
from typing import Any, Callable, Mapping, Sequence

from ._core import (
    BVHTree,
    Matrix,
    Vector,
    _island_signed_volume,
    bmesh,
    bpy,
)
from .bosses_seating import (
    SUBPART_ROLE_CODES,
    seat_subpart_on_host_bmesh,
)
from .zones import (
    VF_ZONE_LAYER,
    tag_faces_zone,
)


# ---------------------------------------------------------------------------
# Internal helpers (Blender 5.2+ customdata-safe layer pre-allocation & math)
# ---------------------------------------------------------------------------

def _clamp(val: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _uv_in_box(
    uv_box: tuple[float, float, float, float],
    lu: float,
    lv: float,
) -> tuple[float, float]:
    u0, v0, u1, v1 = (float(uv_box[0]), float(uv_box[1]), float(uv_box[2]), float(uv_box[3]))
    u0 = _clamp(u0, 0.001, 0.998)
    v0 = _clamp(v0, 0.001, 0.998)
    u1 = _clamp(u1, u0 + 1e-4, 0.999)
    v1 = _clamp(v1, v0 + 1e-4, 0.999)
    return (u0 + _clamp(float(lu)) * (u1 - u0), v0 + _clamp(float(lv)) * (v1 - v0))


def _ensure_uv_layer(bm: Any, uv_lay: Any = None, uv_name: str = "UVMap") -> Any:
    if uv_lay is not None:
        return uv_lay
    return bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.new(uv_name)


def _prealloc_face_layers(
    bm: Any,
    *,
    need_role: bool = False,
    zone_name: str | None = None,
) -> tuple[Any, Any]:
    """Pre-allocate BMesh face int layers BEFORE `bm.faces.new` (Blender 5.2+ customdata safety)."""
    role_lay = None
    if need_role:
        role_lay = bm.faces.layers.int.get("vf_subpart_role") or bm.faces.layers.int.new("vf_subpart_role")
    zone_lay = bm.faces.layers.int.get(VF_ZONE_LAYER)
    if zone_lay is None and zone_name and str(zone_name).strip().lower() not in ("", "untagged"):
        zone_lay = bm.faces.layers.int.new(VF_ZONE_LAYER)
    return role_lay, zone_lay


def _resolve_role_code(subpart_role: str | int | None, default: int = 0) -> int:
    if subpart_role is None:
        return int(default)
    if isinstance(subpart_role, int):
        return max(0, min(3, int(subpart_role)))
    return SUBPART_ROLE_CODES.get(str(subpart_role).strip().lower(), int(default))


def _stamp_role_and_zone(
    bm: Any,
    faces: Sequence[Any],
    *,
    role_lay: Any = None,
    role_code: int = 0,
    zone_name: str | None = None,
    zone_meta: dict[str, Any] | Any | None = None,
) -> int:
    valid = [f for f in faces if f is not None and getattr(f, "is_valid", True)]
    if role_lay is not None:
        for f in valid:
            f[role_lay] = int(role_code)
    if zone_name and str(zone_name).strip().lower() not in ("", "untagged"):
        return tag_faces_zone(bm, valid, zone_name, zone_meta)
    return 0


def _ensure_faces_island_outward(bm: Any, faces: Sequence[Any]) -> None:
    """Guarantee strictly positive signed volume on THIS closed sub-part island only."""
    valid = [f for f in faces if f is not None and getattr(f, "is_valid", True)]
    if len(valid) < 4:
        return
    if any(len(e.link_faces) < 2 for f in valid for e in f.edges):
        return
    vol = _island_signed_volume(bm.verts, valid)
    if vol < -1e-11:
        bmesh.ops.reverse_faces(bm, faces=valid)


def _fit_ring_frame(ring_verts: Sequence[Any]) -> tuple[Any, Any, Any, Any]:
    """Fit orthonormal right-handed `(origin, eu, ev, en)` to an ordered closed 3D ring via Newell normal."""
    pts = [v.co for v in ring_verts]
    n = len(pts)
    origin = sum(pts, Vector((0.0, 0.0, 0.0))) / float(max(1, n))
    nx = ny = nz = 0.0
    for i in range(n):
        p0 = pts[i] - origin
        p1 = pts[(i + 1) % n] - origin
        nx += (p0.y - p1.y) * (p0.z + p1.z)
        ny += (p0.z - p1.z) * (p0.x + p1.x)
        nz += (p0.x - p1.x) * (p0.y + p1.y)
    en = Vector((nx, ny, nz))
    if en.length < 1e-10 and n >= 3:
        best_c = Vector((0.0, 0.0, 0.0))
        for i in range(1, n - 1):
            c = (pts[i] - pts[0]).cross(pts[i + 1] - pts[0])
            if c.length > best_c.length:
                best_c = c
        en = best_c
    if en.length < 1e-10:
        en = Vector((0.0, 0.0, 1.0))
    else:
        en.normalize()

    # Principal in-plane axis along farthest ring vertex projected onto plane
    eu = Vector((0.0, 0.0, 0.0))
    best_l2 = -1.0
    for p in pts:
        d = p - origin
        d_in = d - en * float(d.dot(en))
        l2 = float(d_in.length_squared)
        if l2 > best_l2:
            best_l2 = l2
            eu = d_in
    if eu.length < 1e-8:
        ref = Vector((1.0, 0.0, 0.0)) if abs(en.x) < 0.9 else Vector((0.0, 1.0, 0.0))
        eu = ref - en * float(ref.dot(en))
    eu.normalize()
    ev = en.cross(eu).normalized()
    return origin, eu, ev, en


def _dome_height_eval(rn: float, dome_h: float, profile: str = "parabolic") -> float:
    r = _clamp(float(rn), 0.0, 1.0)
    dh = float(dome_h)
    if abs(dh) < 1e-12:
        return 0.0
    p = str(profile or "parabolic").strip().lower()
    if p == "flat":
        return 0.0
    if p == "spherical":
        return dh * math.sqrt(max(0.0, 1.0 - r * r))
    if p == "beveled_flat":
        # Flat central plateau (r <= 0.72) transitioning smoothly over rim bevel
        if r <= 0.72:
            return dh
        t = (r - 0.72) / 0.28
        return dh * max(0.0, 1.0 - t * t)
    # Default: smooth parabolic dome
    return dh * max(0.0, 1.0 - r * r)


def _tri_min_angle_deg(a: Any, b: Any, c: Any) -> float:
    e0 = b - a
    e1 = c - b
    e2 = a - c
    l0, l1, l2 = float(e0.length), float(e1.length), float(e2.length)
    if l0 < 1e-9 or l1 < 1e-9 or l2 < 1e-9:
        return 0.0
    c0 = max(-1.0, min(1.0, float((-e2).dot(e0)) / (l2 * l0)))
    c1 = max(-1.0, min(1.0, float((-e0).dot(e1)) / (l0 * l1)))
    c2 = max(-1.0, min(1.0, float((-e1).dot(e2)) / (l1 * l2)))
    return min(math.degrees(math.acos(c0)), math.degrees(math.acos(c1)), math.degrees(math.acos(c2)))


def _tri_aspect_3d(a: Any, b: Any, c: Any) -> float:
    ab = b - a
    bc = c - b
    ca = a - c
    max_e = max(float(ab.length), float(bc.length), float(ca.length))
    area2 = float(ab.cross(c - a).length)
    if area2 < 1e-12:
        return 999.0
    h_min = area2 / max(max_e, 1e-9)
    return max_e / max(h_min, 1e-9)


def _quad_warp_deg(v0: Any, v1: Any, v2: Any, v3: Any) -> tuple[float, float, float]:
    """Return `(min_warp_deg, warp_diag_02_deg, warp_diag_13_deg)` for a 4-vert quad."""
    n1 = (v1 - v0).cross(v2 - v0)
    n2 = (v2 - v0).cross(v3 - v0)
    if n1.length > 1e-11 and n2.length > 1e-11:
        w02 = math.degrees(math.acos(max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))))
    else:
        w02 = 0.0
    n3 = (v2 - v1).cross(v3 - v1)
    n4 = (v3 - v1).cross(v0 - v1)
    if n3.length > 1e-11 and n4.length > 1e-11:
        w13 = math.degrees(math.acos(max(-1.0, min(1.0, float(n3.normalized().dot(n4.normalized()))))))
    else:
        w13 = 0.0
    return min(w02, w13), w02, w13


def _split_warped_quad_safe(
    bm: Any,
    face: Any,
    *,
    uv_lay: Any = None,
    max_quad_warp_deg: float = 22.0,
    min_tri_angle_deg: float = 15.0,
) -> list[Any]:
    """Split a warped quad along the diagonal maximizing `min_tri_angle_deg` iff both tris stay >= `min_tri_angle_deg`."""
    if not face.is_valid or len(face.verts) != 4:
        return [face]
    vs = list(face.verts)
    p0, p1, p2, p3 = (v.co for v in vs)
    min_w, _w02, _w13 = _quad_warp_deg(p0, p1, p2, p3)
    if min_w <= float(max_quad_warp_deg):
        return [face]

    ang_02 = min(_tri_min_angle_deg(p0, p1, p2), _tri_min_angle_deg(p0, p2, p3))
    ang_13 = min(_tri_min_angle_deg(p1, p2, p3), _tri_min_angle_deg(p1, p3, p0))
    best_ang = max(ang_02, ang_13)
    if best_ang < float(min_tri_angle_deg):
        return [face]

    use_02 = ang_02 >= ang_13
    mat_idx = face.material_index
    sm = face.smooth
    uvs = [lp[uv_lay].uv.copy() for lp in face.loops] if uv_lay is not None else None
    int_layers = list(bm.faces.layers.int)
    int_vals = {lay: face[lay] for lay in int_layers}

    bm.faces.remove(face)
    if use_02:
        tri_defs = (([vs[0], vs[1], vs[2]], (0, 1, 2)), ([vs[0], vs[2], vs[3]], (0, 2, 3)))
    else:
        tri_defs = (([vs[1], vs[2], vs[3]], (1, 2, 3)), ([vs[1], vs[3], vs[0]], (1, 3, 0)))

    out_faces: list[Any] = []
    for t_vs, idxs in tri_defs:
        try:
            nf = bm.faces.new(t_vs)
        except ValueError:
            continue
        nf.material_index = mat_idx
        nf.smooth = sm
        if uvs is not None and uv_lay is not None:
            for lp, idx_u in zip(nf.loops, idxs):
                lp[uv_lay].uv = uvs[idx_u]
        for lay, val in int_vals.items():
            nf[lay] = val
        out_faces.append(nf)
    return out_faces


def _set_planar_uv_on_faces(
    faces: Sequence[Any],
    uv_lay: Any,
    uv_box: tuple[float, float, float, float],
    *,
    origin: Any,
    eu: Any,
    ev: Any,
    rx_ref: float,
    ry_ref: float,
    planar_uv_fn: Callable[[Any], tuple[float, float]] | None = None,
) -> None:
    inv_dx = 1.0 / max(2.0 * float(rx_ref), 1e-6)
    inv_dy = 1.0 / max(2.0 * float(ry_ref), 1e-6)
    for f in faces:
        if not f.is_valid:
            continue
        for lp in f.loops:
            if planar_uv_fn is not None:
                lu, lv = planar_uv_fn(lp.vert.co)
            else:
                d = lp.vert.co - origin
                lu = 0.5 + float(d.dot(eu)) * inv_dx
                lv = 0.5 + float(d.dot(ev)) * inv_dy
            lp[uv_lay].uv = _uv_in_box(uv_box, lu, lv)


# ---------------------------------------------------------------------------
# 1. Universal Pure-Quad Coons-Patch Ring Cap (0 Starbursts, 0 Poles!)
# ---------------------------------------------------------------------------

def cap_ring_coons_quad(
    bm: Any,
    ring_verts: Sequence[Any],
    *,
    frame: tuple[Any, Any, Any, Any] | None = None,
    height_fn: Callable[[float, float], float] | None = None,
    dome_h: float = 0.0,
    dome_profile: str = "parabolic",
    mid_ring_scale: float | None = 0.58,
    relax_iters: int = 3,
    flip_winding: bool = False,
    uv_lay: Any = None,
    uv_box: tuple[float, float, float, float] = (0.02, 0.02, 0.98, 0.98),
    planar_uv_fn: Callable[[Any], tuple[float, float]] | None = None,
    mat_idx: int = 0,
    smooth: bool = True,
    zone_name: str | None = None,
    zone_meta: dict[str, Any] | Any | None = None,
) -> dict[str, Any]:
    """Close ANY closed vertex ring (`n >= 3`) with a smooth, pole-free pure-quad Coons patch.

    Supports any even ring `n >= 4` (`n % 4 == 0` -> square `m x m` grid; `n % 4 == 2` -> rectangular
    `na x (na + 1)` grid) with an optional concentric holding ring (`mid_ring_scale`, auto-applied
    when `n >= 12` or `dome_h != 0`), guaranteeing:
      - `max_valence <= 4`, `0` starburst poles (`starburst-fan-audit == 0`),
      - strictly non-collinear planar UVs inside `uv_box` (`ZERO_UV == 0`),
      - arbitrary 3D orientation via `frame=(origin, eu, ev, en)` or automatic Newell/PCA fit.
    Odd rings (`n >= 5`, `n % 2 == 1`) safely split one ring edge into an even-ring Coons grid
    (or emit a single triangle for `n == 3`) rather than crashing.
    """
    ring = [v for v in ring_verts if v is not None and getattr(v, "is_valid", True)]
    n_v = len(ring)
    if n_v < 3:
        return {"verts": [], "faces": [], "tris": 0, "zone_id": 0}

    uv_l = _ensure_uv_layer(bm, uv_lay)
    _prealloc_face_layers(bm, need_role=False, zone_name=zone_name)

    if frame is not None:
        origin = Vector(frame[0])
        eu = Vector(frame[1]).normalized()
        ev = Vector(frame[2]).normalized()
        en = Vector(frame[3]).normalized()
        if float(eu.cross(ev).dot(en)) < 0.0:
            ev = -ev
    else:
        origin, eu, ev, en = _fit_ring_frame(ring)

    # Ensure local 2D projection is CCW in `(eu, ev)` so outward winding matches `+en`
    lxy_raw = [(float((v.co - origin).dot(eu)), float((v.co - origin).dot(ev))) for v in ring]
    sa = sum(
        lxy_raw[k][0] * lxy_raw[(k + 1) % n_v][1] - lxy_raw[(k + 1) % n_v][0] * lxy_raw[k][1]
        for k in range(n_v)
    )
    ring_ordered = list(ring)
    if sa < 0.0:
        ring_ordered.reverse()
        lxy_raw.reverse()
        # Flipping ring_ordered reverses its winding relative to caller expectation; invert flip_winding
        flip_eff = not bool(flip_winding)
    else:
        flip_eff = bool(flip_winding)

    rx_ref = max(max((abs(x) for x, _y in lxy_raw), default=1e-4), 1e-5)
    ry_ref = max(max((abs(y) for _x, y in lxy_raw), default=1e-4), 1e-5)

    created_v: list[Any] = []
    created_f: list[Any] = []

    def _eval_3d(lx: float, ly: float, base_d: float) -> Any:
        if height_fn is not None:
            h_val = float(height_fn(lx, ly))
            return origin + eu * lx + ev * ly + en * h_val
        rn = min(1.0, math.hypot(lx / rx_ref, ly / ry_ref))
        return origin + eu * lx + ev * ly + en * (base_d + _dome_height_eval(rn, dome_h, dome_profile))

    def _add_face(vs: Sequence[Any]) -> None:
        verts_f = list(reversed(vs)) if flip_eff else list(vs)
        try:
            f = bm.faces.new(verts_f)
        except ValueError:
            return
        f.material_index = int(mat_idx)
        f.smooth = bool(smooth)
        created_f.append(f)

    # Base heights on ring for smooth bilinear base_d interpolation
    ring_ds = [float((v.co - origin).dot(en)) for v in ring_ordered]
    mean_d = sum(ring_ds) / float(n_v)

    if n_v == 3 or n_v == 4:
        _add_face(ring_ordered)
        _set_planar_uv_on_faces(
            created_f, uv_l, uv_box,
            origin=origin, eu=eu, ev=ev, rx_ref=rx_ref, ry_ref=ry_ref,
            planar_uv_fn=planar_uv_fn,
        )
        zid = _stamp_role_and_zone(bm, created_f, zone_name=zone_name, zone_meta=zone_meta)
        return {
            "verts": created_v,
            "faces": created_f,
            "tris": sum(max(0, len(f.verts) - 2) for f in created_f if f.is_valid),
            "zone_id": zid,
        }

    # Handle odd rings >= 5 cleanly without asserting or creating a starburst pole:
    # insert a concentric inset ring of `n_v - 1` (even) vertices, bridging 1 edge with a single balanced tri
    # and the remaining `n_v - 2` edges with clean quads, then Coons-patch the even inner ring!
    work_ring = ring_ordered
    work_lxy = lxy_raw
    work_ds = ring_ds
    n_work = n_v
    inserted_mid_already = False

    if n_v % 2 == 1:
        sc_o = float(mid_ring_scale) if (mid_ring_scale is not None and 0.20 <= float(mid_ring_scale) <= 0.85) else 0.58
        n_even = n_v - 1
        in_ring: list[Any] = []
        in_lxy: list[tuple[float, float]] = []
        in_ds: list[float] = []
        for k in range(n_even):
            if k == 0:
                lx = 0.5 * (lxy_raw[0][0] + lxy_raw[1][0]) * sc_o
                ly = 0.5 * (lxy_raw[0][1] + lxy_raw[1][1]) * sc_o
                bd = 0.5 * (ring_ds[0] + ring_ds[1])
            else:
                lx = lxy_raw[k + 1][0] * sc_o
                ly = lxy_raw[k + 1][1] * sc_o
                bd = ring_ds[k + 1]
            nv = bm.verts.new(_eval_3d(lx, ly, bd))
            created_v.append(nv)
            in_ring.append(nv)
            in_lxy.append((lx, ly))
            in_ds.append(bd)
        # Edge 0 -> 1 collapses to in_ring[0] as ONE clean triangle; all other edges form quads
        _add_face((ring_ordered[0], ring_ordered[1], in_ring[0]))
        for k in range(1, n_even):
            _add_face((ring_ordered[k], ring_ordered[k + 1], in_ring[k], in_ring[k - 1]))
        _add_face((ring_ordered[n_v - 1], ring_ordered[0], in_ring[0], in_ring[n_even - 1]))
        work_ring = in_ring
        work_lxy = in_lxy
        work_ds = in_ds
        n_work = n_even
        inserted_mid_already = True

    # Insert concentric mid-ring when `n_work >= 12` or curved dome (keeps quad angles >= 60 deg!)
    use_mid = (
        not inserted_mid_already
        and mid_ring_scale is not None
        and (n_work >= 12 or abs(float(dome_h)) > 1e-6 or height_fn is not None)
        and 0.15 <= float(mid_ring_scale) <= 0.88
    )
    if use_mid:
        sc = float(mid_ring_scale)
        mid_ring: list[Any] = []
        mid_lxy: list[tuple[float, float]] = []
        mid_ds: list[float] = []
        for (lx, ly), bd in zip(work_lxy, work_ds):
            mx, my = lx * sc, ly * sc
            nv = bm.verts.new(_eval_3d(mx, my, bd))
            created_v.append(nv)
            mid_ring.append(nv)
            mid_lxy.append((mx, my))
            mid_ds.append(bd)
        for k in range(n_work):
            kn = (k + 1) % n_work
            _add_face((work_ring[k], work_ring[kn], mid_ring[kn], mid_ring[k]))
        grid_ring = mid_ring
        grid_lxy = mid_lxy
        grid_ds = mid_ds
    else:
        grid_ring = work_ring
        grid_lxy = work_lxy
        grid_ds = work_ds

    # Coons-patch bilinear quad grid (`na x nb`, where `2*(na + nb) == n_work`)
    half = n_work // 2
    na = max(1, n_work // 4)
    nb = max(1, half - na)
    grid: list[list[Any]] = [[None] * (nb + 1) for _ in range(na + 1)]
    grid_xy: list[list[tuple[float, float]]] = [[(0.0, 0.0)] * (nb + 1) for _ in range(na + 1)]
    grid_d: list[list[float]] = [[mean_d] * (nb + 1) for _ in range(na + 1)]

    for i in range(na + 1):
        idx = i
        grid[i][0] = grid_ring[idx]
        grid_xy[i][0] = grid_lxy[idx]
        grid_d[i][0] = grid_ds[idx]
    for j in range(1, nb + 1):
        idx = na + j
        grid[na][j] = grid_ring[idx]
        grid_xy[na][j] = grid_lxy[idx]
        grid_d[na][j] = grid_ds[idx]
    for i in range(na - 1, -1, -1):
        idx = na + nb + (na - i)
        grid[i][nb] = grid_ring[idx]
        grid_xy[i][nb] = grid_lxy[idx]
        grid_d[i][nb] = grid_ds[idx]
    for j in range(nb - 1, 0, -1):
        idx = (2 * na + nb + (nb - j)) % n_work
        grid[0][j] = grid_ring[idx]
        grid_xy[0][j] = grid_lxy[idx]
        grid_d[0][j] = grid_ds[idx]

    c00, c10, c11, c01 = grid_xy[0][0], grid_xy[na][0], grid_xy[na][nb], grid_xy[0][nb]
    d00, d10, d11, d01 = grid_d[0][0], grid_d[na][0], grid_d[na][nb], grid_d[0][nb]

    for i in range(1, na):
        u = i / float(na)
        mu = 1.0 - u
        for j in range(1, nb):
            v = j / float(nb)
            mv = 1.0 - v
            lb, lt, ll, lr = grid_xy[i][0], grid_xy[i][nb], grid_xy[0][j], grid_xy[na][j]
            lx = (
                lb[0] * mv + lt[0] * v + ll[0] * mu + lr[0] * u
                - c00[0] * mu * mv - c10[0] * u * mv - c11[0] * u * v - c01[0] * mu * v
            )
            ly = (
                lb[1] * mv + lt[1] * v + ll[1] * mu + lr[1] * u
                - c00[1] * mu * mv - c10[1] * u * mv - c11[1] * u * v - c01[1] * mu * v
            )
            bd = (
                grid_d[i][0] * mv + grid_d[i][nb] * v + grid_d[0][j] * mu + grid_d[na][j] * u
                - d00 * mu * mv - d10 * u * mv - d11 * u * v - d01 * mu * v
            )
            grid_xy[i][j] = (lx, ly)
            grid_d[i][j] = bd

    # Tangential 2D Laplacian relaxation on interior grid nodes keeps oval/high-seg corner quads
    # well-proportioned (aspect << 8x, min_angle >= 24 deg -> NEVER trips elongated-face-audit!)
    # while keeping the boundary ring 100% fixed and re-evaluating the exact dome/height_fn surface.
    # For high-segment rings (`na >= 8`), automatically scale iterations up so relaxation diffuses cleanly
    # to the 4 Coons corners `(1, 1)`, `(na-1, 1)`, `(na-1, nb-1)`, `(1, nb-1)`!
    eff_relax = int(relax_iters)
    if eff_relax > 0 and max(na, nb) >= 6:
        eff_relax = max(eff_relax, int(max(na, nb)))
    if na >= 2 and nb >= 2 and eff_relax > 0:
        for _ in range(eff_relax):
            nxt_xy = [row[:] for row in grid_xy]
            nxt_d = [row[:] for row in grid_d]
            for i in range(1, na):
                for j in range(1, nb):
                    ax = 0.25 * (
                        grid_xy[i - 1][j][0] + grid_xy[i + 1][j][0]
                        + grid_xy[i][j - 1][0] + grid_xy[i][j + 1][0]
                    )
                    ay = 0.25 * (
                        grid_xy[i - 1][j][1] + grid_xy[i + 1][j][1]
                        + grid_xy[i][j - 1][1] + grid_xy[i][j + 1][1]
                    )
                    ad = 0.25 * (
                        grid_d[i - 1][j] + grid_d[i + 1][j]
                        + grid_d[i][j - 1] + grid_d[i][j + 1]
                    )
                    nxt_xy[i][j] = (0.35 * grid_xy[i][j][0] + 0.65 * ax, 0.35 * grid_xy[i][j][1] + 0.65 * ay)
                    nxt_d[i][j] = 0.35 * grid_d[i][j] + 0.65 * ad
            grid_xy, grid_d = nxt_xy, nxt_d

    for i in range(1, na):
        for j in range(1, nb):
            lx, ly = grid_xy[i][j]
            nv = bm.verts.new(_eval_3d(lx, ly, grid_d[i][j]))
            grid[i][j] = nv
            created_v.append(nv)

    for i in range(na):
        for j in range(nb):
            _add_face((grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]))

    _set_planar_uv_on_faces(
        created_f, uv_l, uv_box,
        origin=origin, eu=eu, ev=ev, rx_ref=rx_ref, ry_ref=ry_ref,
        planar_uv_fn=planar_uv_fn,
    )
    zid = _stamp_role_and_zone(bm, created_f, zone_name=zone_name, zone_meta=zone_meta)
    return {
        "verts": created_v,
        "faces": created_f,
        "tris": sum(max(0, len(f.verts) - 2) for f in created_f if f.is_valid),
        "zone_id": zid,
    }


# ---------------------------------------------------------------------------
# 2. Universal Phase-Aligned 2:1 Rigid/Hidden Transition Ring (0 Starbursts!)
# ---------------------------------------------------------------------------

def bridge_2to1_ring(
    bm: Any,
    ring_2n: Sequence[Any],
    ring_n: Sequence[Any],
    *,
    auto_align_phase: bool = True,
    flip_winding: bool = False,
    uv_lay: Any = None,
    uv_box: tuple[float, float, float, float] = (0.02, 0.02, 0.98, 0.98),
    uv_fn: Callable[[Any], tuple[float, float]] | None = None,
    v_2n: float = 0.04,
    v_n: float = 0.96,
    mat_idx: int = 0,
    smooth: bool = True,
    zone_name: str | None = None,
    zone_meta: dict[str, Any] | Any | None = None,
) -> dict[str, Any]:
    """Bridge a `2N`-vertex ring cleanly down to an `N`-vertex ring (`N >= 4`) via 3N symmetric tris.

    Scope: **rigid / hidden hard-surface transitions only** (sweatband interiors, buried hardware backs,
    recessed barrel bores, hidden wheel wells — NEVER on deforming organic meshes).

    Invariants:
      - Auto-aligns cyclic phase & winding via minimum squared chord distance (`0` corkscrew twist).
      - Max vertex valence `<= 5 < 7`, max incident tris `<= 3 < 4` (`starburst-fan-audit == 0`).
      - Enforces `abs(v_n - v_2n) >= 0.05` so every triangle has non-zero UV area (`ZERO_UV == 0`).
    """
    r2n = list(ring_2n)
    rn = list(ring_n)
    n = len(rn)
    if n < 4 or len(r2n) != 2 * n:
        raise ValueError(f"bridge_2to1_ring requires len(ring_2n) == 2 * len(ring_n) with n >= 4 (got {len(r2n)} vs {n})")

    uv_l = _ensure_uv_layer(bm, uv_lay)
    _prealloc_face_layers(bm, need_role=False, zone_name=zone_name)

    if auto_align_phase:
        best_cost = float("inf")
        best_rn = rn
        for cand_base in (rn, list(reversed(rn))):
            for sh in range(n):
                shifted = cand_base[sh:] + cand_base[:sh]
                cost = sum((r2n[2 * k].co - shifted[k].co).length_squared for k in range(n))
                if cost < best_cost:
                    best_cost = cost
                    best_rn = shifted
        rn = best_rn

    va_v = _clamp(float(v_2n), 0.01, 0.99)
    vb_v = _clamp(float(v_n), 0.01, 0.99)
    if abs(vb_v - va_v) < 0.05:
        if va_v <= 0.5:
            vb_v = min(0.98, va_v + 0.12)
        else:
            vb_v = max(0.02, va_v - 0.12)

    created_f: list[Any] = []
    min_ang = 180.0
    max_asp = 1.0
    for k in range(n):
        o0 = r2n[2 * k]
        o1 = r2n[2 * k + 1]
        o2 = r2n[(2 * k + 2) % (2 * n)]
        i0 = rn[k]
        i1 = rn[(k + 1) % n]
        u0 = (2 * k) / float(2 * n)
        u1 = (2 * k + 1) / float(2 * n)
        u2 = (2 * k + 2) / float(2 * n)
        tri_specs = (
            ((o0, o1, i0), ((u0, va_v), (u1, va_v), (u0, vb_v))),
            ((o1, i1, i0), ((u1, va_v), (u2, vb_v), (u0, vb_v))),
            ((o1, o2, i1), ((u1, va_v), (u2, va_v), (u2, vb_v))),
        )
        for tri, uvs in tri_specs:
            vs = list(tri)
            ul = list(uvs)
            if flip_winding:
                vs.reverse()
                ul.reverse()
            try:
                f = bm.faces.new(vs)
            except ValueError:
                continue
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth)
            for lp, (lu, lv) in zip(f.loops, ul):
                lp[uv_l].uv = uv_fn(lp.vert.co) if uv_fn is not None else _uv_in_box(uv_box, lu, lv)
            created_f.append(f)
            a_deg = _tri_min_angle_deg(vs[0].co, vs[1].co, vs[2].co)
            asp = _tri_aspect_3d(vs[0].co, vs[1].co, vs[2].co)
            if a_deg < min_ang:
                min_ang = a_deg
            if asp > max_asp:
                max_asp = asp

    zid = _stamp_role_and_zone(bm, created_f, zone_name=zone_name, zone_meta=zone_meta)
    return {
        "verts": [],
        "faces": created_f,
        "tris": len(created_f),
        "min_angle_deg": round(min_ang, 2),
        "max_aspect": round(max_asp, 2),
        "zone_id": zid,
    }


# ---------------------------------------------------------------------------
# 3. Welded Pure-Quad Rim Flange Extruder (Visors, Brims, Fenders, Hoods, Magwells)
# ---------------------------------------------------------------------------

def extrude_welded_rim_flange_bmesh(
    bm: Any,
    top_root_verts: Sequence[Any],
    bot_root_verts: Sequence[Any],
    eval_flange_pt_fn: Callable[[float, float, bool], Sequence[float]],
    *,
    u_coords: Sequence[float] | None = None,
    s_stations: Sequence[float] = (0.42, 0.85, 1.00),
    corner_mode: str = "crescent_quad",
    corner_fracs: Sequence[float] = (0.28, 0.56, 0.80),
    delete_mouth_faces: bool = True,
    split_warped_quads: bool = True,
    max_quad_warp_deg: float = 22.0,
    min_split_tri_angle_deg: float = 15.0,
    top_uv_box: tuple[float, float, float, float] = (0.02, 0.02, 0.98, 0.98),
    under_uv_box: tuple[float, float, float, float] | None = None,
    lip_uv_v_span: tuple[float, float] = (0.04, 0.14),
    mat_top: int = 0,
    mat_under: int | None = None,
    mat_lip: int | None = None,
    uv_lay: Any = None,
    smooth_top: bool = True,
    smooth_under: bool = True,
    smooth_lip: bool = True,
    subpart_role: str | int = "primary_host",
    zone_name: str | None = None,
    zone_meta: dict[str, Any] | Any | None = None,
) -> dict[str, Any]:
    """Extrude a watertight shared-vertex pure-quad rim flange directly from host loops `(top_root_verts, bot_root_verts)`.

    Universal across ALL categories: cap visors/brims, window eyebrow hoods, wheel-arch fender flares,
    boat gunwales/coamings, flared magwell skirts, helmet bills, and organic fin-root flares.

    Guarantees:
      - Zero internal clipping slab (100% monolithic rim-welded into host loop, `vf_subpart_role = 0`).
      - Smooth pure-quad curved/filleted end corners (`corner_mode="crescent_quad" | "fillet_quad"`,
        max corner valence <= 4, `starburst-fan-audit == 0`), closed loops (`"closed_loop"`), or
        clean quad-capped ends (`"square_cap"`).
      - Strictly non-collinear corner UVs (`ZERO_UV == 0` under both `FIXED` and `SHORT_EDGE` splits).
      - Optional warp guard (`split_warped_quads=True`, `min_split_tri_angle_deg=15.0`, set `False` for
        pure-quad organic/SubD meshes).
    """
    v_top_root = list(top_root_verts)
    v_bot_root = list(bot_root_verts)
    n_root = len(v_top_root)
    if n_root != len(v_bot_root) or n_root < 2:
        raise ValueError(f"top_root_verts and bot_root_verts must match with len >= 2 (got {n_root} vs {len(v_bot_root)})")

    cmode = str(corner_mode or "crescent_quad").strip().lower()
    is_closed = (cmode == "closed_loop")
    if is_closed and n_root < 3:
        raise ValueError("closed_loop corner_mode requires at least 3 root vertices")
    if cmode in ("crescent_quad", "fillet_quad") and n_root < 3:
        cmode = "square_cap"

    # Normalize strictly monotonic s_stations ending at 1.0
    s_raw = sorted(set(float(s) for s in s_stations if 0.02 < float(s) <= 1.0))
    if not s_raw or abs(s_raw[-1] - 1.0) > 1e-4:
        s_raw.append(1.0)
    s_list: list[float] = []
    for sv in s_raw:
        if not s_list or (sv - s_list[-1]) >= 0.08 or sv >= 0.999:
            if s_list and sv >= 0.999 and (sv - s_list[-1]) < 0.08:
                s_list[-1] = 1.0
            else:
                s_list.append(min(1.0, sv))
    if not s_list:
        s_list = [0.5, 1.0]
    k_s = len(s_list)

    if u_coords is not None:
        if len(u_coords) != n_root:
            raise ValueError(f"u_coords length ({len(u_coords)}) must match root verts ({n_root})")
        u_vals = [float(u) for u in u_coords]
    else:
        denom = float(n_root if is_closed else max(1, n_root - 1))
        u_vals = [i / denom for i in range(n_root)]

    u_min, u_max = min(u_vals), max(u_vals)
    u_span = max(u_max - u_min, 1e-6)
    uv_us = [_clamp((u - u_min) / u_span) for u in u_vals]

    uv_l = _ensure_uv_layer(bm, uv_lay)
    role_lay, _zone_lay = _prealloc_face_layers(bm, need_role=True, zone_name=zone_name)
    role_code = _resolve_role_code(subpart_role, default=0)

    u_box = under_uv_box if under_uv_box is not None else top_uv_box
    m_top = int(mat_top)
    m_under = m_top if mat_under is None else int(mat_under)
    m_lip = m_under if mat_lip is None else int(mat_lip)

    # Delete existing host mouth quads spanning `(top_root[i..i+1], bot_root[i..i+1])` so extrusion is 2-manifold
    if delete_mouth_faces:
        n_spans = n_root if is_closed else (n_root - 1)
        mouth_quads: set[Any] = set()
        for i in range(n_spans):
            inext = (i + 1) % n_root
            span_vset = {v_top_root[i], v_top_root[inext], v_bot_root[i], v_bot_root[inext]}
            for f in v_top_root[i].link_faces:
                if f.is_valid and len(f.verts) == 4 and set(f.verts) == span_vset:
                    mouth_quads.add(f)
        if mouth_quads:
            bmesh.ops.delete(bm, geom=list(mouth_quads), context="FACES_ONLY")
            # Remove orphaned vertical interior rung edges (`(v_top_root[i], v_bot_root[i])`) left as wire
            # edges after deleting consecutive mouth quads (keep end vertical edges `0` and `n_root-1`!).
            r_lo = 0 if is_closed else 1
            r_hi = n_root if is_closed else (n_root - 1)
            wire_rungs: list[Any] = []
            for i in range(r_lo, r_hi):
                e_rung = bm.edges.get((v_top_root[i], v_bot_root[i]))
                if e_rung is not None and e_rung.is_valid and not e_rung.link_faces:
                    wire_rungs.append(e_rung)
            if wire_rungs:
                bmesh.ops.delete(bm, geom=wire_rungs, context="EDGES")

    # UV v progressions along s_list: top goes 0.98 -> 0.02; lip spans lip_uv_v_span; under goes lip_hi -> 0.96
    lip_v0 = _clamp(float(lip_uv_v_span[0]), 0.02, 0.30)
    lip_v1 = _clamp(float(lip_uv_v_span[1]), lip_v0 + 0.05, 0.45)
    top_vs = [0.98] + [0.98 - 0.96 * s for s in s_list]
    under_vs = [0.96] + [0.96 - (0.96 - lip_v1) * s for s in s_list]

    created_v: list[Any] = []
    created_f: list[Any] = []

    def _emit_quad(vs: Sequence[Any], box: tuple[float, float, float, float], uvs: Sequence[tuple[float, float]], mat_i: int, sm: bool) -> None:
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        f.material_index = mat_i
        f.smooth = bool(sm)
        for lp, (lu, lv) in zip(f.loops, uvs):
            lp[uv_l].uv = _uv_in_box(box, lu, lv)
        created_f.append(f)

    # Which root column indices get full extruded stations:
    # - closed_loop / square_cap: ALL 0 .. n_root - 1
    # - crescent_quad / fillet_quad: interior 1 .. n_root - 2 (ends 0 and n_root - 1 curve smoothly into lip!)
    curved_ends = cmode in ("crescent_quad", "fillet_quad")
    i_start = 1 if curved_ends else 0
    i_end_excl = (n_root - 1) if curved_ends else n_root

    top_rows: list[dict[int, Any]] = [{} for _ in range(k_s)]
    bot_rows: list[dict[int, Any]] = [{} for _ in range(k_s)]
    for i in range(i_start, i_end_excl):
        u_i = u_vals[i]
        for r_idx, s_val in enumerate(s_list):
            p_t = Vector(eval_flange_pt_fn(u_i, s_val, True))
            p_b = Vector(eval_flange_pt_fn(u_i, s_val, False))
            # Enforce minimum 0.25 mm lip thickness so lip quads never collapse
            if r_idx == k_s - 1 and (p_t - p_b).length < 0.00025:
                d_ref = (v_top_root[i].co - v_bot_root[i].co)
                up_d = d_ref.normalized() if d_ref.length > 1e-6 else Vector((0.0, 0.0, 1.0))
                mid = 0.5 * (p_t + p_b)
                p_t = mid + up_d * 0.00015
                p_b = mid - up_d * 0.00015
            vt = bm.verts.new(p_t)
            vb = bm.verts.new(p_b)
            top_rows[r_idx][i] = vt
            bot_rows[r_idx][i] = vb
            created_v.extend((vt, vb))

    # Emit main body spans
    span_indices = (
        list(range(n_root))
        if is_closed
        else list(range(i_start, i_end_excl - 1))
    )
    for i in span_indices:
        inext = (i + 1) % n_root
        ua = uv_us[i]
        ub = 1.0 if (is_closed and i == n_root - 1) else uv_us[inext]
        if abs(ub - ua) < 1e-4:
            ub = min(1.0, ua + 1.0 / float(max(n_root, 2)))
        # Top surface strips (root -> s[0] -> ... -> s[-1])
        prev_t = (v_top_root[i], v_top_root[inext])
        for r_idx in range(k_s):
            cur_t = (top_rows[r_idx][i], top_rows[r_idx][inext])
            _emit_quad(
                (prev_t[0], prev_t[1], cur_t[1], cur_t[0]),
                top_uv_box,
                ((ua, top_vs[r_idx]), (ub, top_vs[r_idx]), (ub, top_vs[r_idx + 1]), (ua, top_vs[r_idx + 1])),
                m_top,
                smooth_top,
            )
            prev_t = cur_t
        # Outer lip quad
        _emit_quad(
            (top_rows[-1][i], top_rows[-1][inext], bot_rows[-1][inext], bot_rows[-1][i]),
            u_box,
            ((ua, lip_v0), (ub, lip_v0), (ub, lip_v1), (ua, lip_v1)),
            m_lip,
            smooth_lip,
        )
        # Underside strips (lip -> ... -> s[0] -> bot_root)
        for r_idx in range(k_s - 1, -1, -1):
            cur_b = (bot_rows[r_idx][i], bot_rows[r_idx][inext])
            nxt_b = (bot_rows[r_idx - 1][i], bot_rows[r_idx - 1][inext]) if r_idx > 0 else (v_bot_root[i], v_bot_root[inext])
            _emit_quad(
                (cur_b[0], cur_b[1], nxt_b[1], nxt_b[0]),
                u_box,
                ((ua, under_vs[r_idx + 1]), (ub, under_vs[r_idx + 1]), (ub, under_vs[r_idx]), (ua, under_vs[r_idx])),
                m_under,
                smooth_under,
            )

    # End termination: smooth pure-quad curved corners OR square pure-quad end caps
    if curved_ends:
        # Build k_s corner stations along outer lip curve (`corner_fracs` matched to k_s)
        raw_fr = [float(fr) for fr in corner_fracs if 0.05 < float(fr) < 0.98]
        if len(raw_fr) == k_s:
            c_fracs = sorted(raw_fr)
        else:
            c_fracs = [(r + 1.0) / (k_s + 0.35) for r in range(k_s)]

        for is_right in (False, True):
            if not is_right:
                i_end, i_adj = 0, 1
            else:
                i_end, i_adj = n_root - 1, n_root - 2
            u_end, u_adj = u_vals[i_end], u_vals[i_adj]
            uv_end, uv_adj = uv_us[i_end], uv_us[i_adj]
            vt0, vb0 = v_top_root[i_end], v_bot_root[i_end]
            vt1, vb1 = v_top_root[i_adj], v_bot_root[i_adj]

            c_top: list[Any] = []
            c_bot: list[Any] = []
            c_uvs: list[float] = []
            for r_idx, fr in enumerate(c_fracs):
                u_c = u_end + fr * (u_adj - u_end)
                # For fillet_quad, blend radial s slightly inward along a quarter-circle curve.
                # For crescent_quad, evaluate along the smooth crescent arc while ensuring the
                # first corner vertex `r_idx == 0` stays clearly offset from the root chord
                # `(vt0, vt1)` (prevents acute < 15 deg tapered temple corner slivers!).
                s_c = 1.0 if cmode == "crescent_quad" else min(1.0, math.sin(0.5 * math.pi * (r_idx + 1.0) / float(k_s + 0.25)))
                pt_t = Vector(eval_flange_pt_fn(u_c, s_c, True))
                pt_b = Vector(eval_flange_pt_fn(u_c, s_c, False))
                if r_idx == 0:
                    # Ensure BOTH corner ends (`vt0 -> pt_t` vs `vt0 -> vt1` AND `vt1 -> top_rows[0][i_adj]`
                    # vs `pt_t -> top_rows[0][i_adj]`) stay >= 24 deg so the first corner quad never collapses
                    # into an acute < 22 deg trapezoid on high-segment tapering crescent visors!
                    chord_v = vt1.co - vt0.co
                    chord_l = float(chord_v.length)
                    out_ref = top_rows[0][i_adj].co - vt1.co
                    out_l = float(out_ref.length)
                    if chord_l > 1e-6 and out_l > 1e-6:
                        chord_u = chord_v / chord_l
                        out_perp = out_ref - chord_u * float(out_ref.dot(chord_u))
                        if out_perp.length > 1e-6:
                            out_dir = out_perp.normalized()
                            to_ct = pt_t - vt0.co
                            cur_out = float(to_ct.dot(out_dir))
                            cur_along = float(to_ct.dot(chord_u))
                            # Keep outward offset >= max(0.55 * out_perp, 0.48 * cur_along) AND
                            # keep `pt_t` clearly separated from `vt1` along `chord_u` (`<= 0.55 * chord_l`)
                            want_out = max(0.58 * float(out_perp.length), 0.48 * max(0.0, cur_along))
                            shift_v = Vector((0.0, 0.0, 0.0))
                            if cur_out < want_out:
                                shift_v = shift_v + out_dir * (want_out - cur_out)
                            if cur_along > 0.55 * chord_l:
                                shift_v = shift_v - chord_u * (cur_along - 0.55 * chord_l)
                            if shift_v.length > 1e-7:
                                pt_t = pt_t + shift_v
                                pt_b = pt_b + shift_v
                if (pt_t - pt_b).length < 0.00025:
                    d_ref = vt0.co - vb0.co
                    up_d = d_ref.normalized() if d_ref.length > 1e-6 else Vector((0.0, 0.0, 1.0))
                    mid = 0.5 * (pt_t + pt_b)
                    pt_t = mid + up_d * 0.00015
                    pt_b = mid - up_d * 0.00015
                ctv = bm.verts.new(pt_t)
                cbv = bm.verts.new(pt_b)
                c_top.append(ctv)
                c_bot.append(cbv)
                c_uvs.append(uv_end + fr * (uv_adj - uv_end))
                created_v.extend((ctv, cbv))

            def _q_c(vs_l: Sequence[Any], box: tuple[float, float, float, float], uvs_l: Sequence[tuple[float, float]], mat_i: int, sm: bool) -> None:
                if is_right:
                    _emit_quad(list(reversed(vs_l)), box, list(reversed(uvs_l)), mat_i, sm)
                else:
                    _emit_quad(vs_l, box, uvs_l, mat_i, sm)

            # k_s top corner quads with strictly non-collinear staggered corner v coordinates (ZERO_UV=0!)
            t_adj_chain = [vt1] + [top_rows[r][i_adj] for r in range(k_s)]
            b_adj_chain = [vb1] + [bot_rows[r][i_adj] for r in range(k_s)]

            for r_idx in range(k_s):
                # Stagger outer curve v slightly away from interior ring v so neither diagonal is collinear!
                va_in = top_vs[r_idx]
                vb_in = top_vs[r_idx + 1]
                va_out = 0.98 if r_idx == 0 else _clamp(top_vs[r_idx] + 0.03, 0.03, 0.97)
                vb_out = _clamp(top_vs[r_idx + 1] + (0.03 if r_idx > 0 else 0.0), 0.03, 0.97)
                if r_idx == 0:
                    _q_c(
                        (vt0, vt1, t_adj_chain[1], c_top[0]),
                        top_uv_box,
                        ((uv_end, 0.98), (uv_adj, 0.98), (uv_adj, vb_in), (c_uvs[0], vb_in)),
                        m_top,
                        smooth_top,
                    )
                else:
                    _q_c(
                        (c_top[r_idx - 1], t_adj_chain[r_idx], t_adj_chain[r_idx + 1], c_top[r_idx]),
                        top_uv_box,
                        ((c_uvs[r_idx - 1], va_out), (uv_adj, va_in), (uv_adj, vb_in), (c_uvs[r_idx], vb_out)),
                        m_top,
                        smooth_top,
                    )

            # k_s + 1 continuous outer lip quads starting directly at vertical host edge `(vt0, vb0)`
            lip_top_seq = [vt0] + c_top + [top_rows[-1][i_adj]]
            lip_bot_seq = [vb0] + c_bot + [bot_rows[-1][i_adj]]
            lip_u_seq = [uv_end] + c_uvs + [uv_adj]
            for r_idx in range(k_s + 1):
                _q_c(
                    (lip_top_seq[r_idx], lip_top_seq[r_idx + 1], lip_bot_seq[r_idx + 1], lip_bot_seq[r_idx]),
                    u_box,
                    ((lip_u_seq[r_idx], lip_v0), (lip_u_seq[r_idx + 1], lip_v0), (lip_u_seq[r_idx + 1], lip_v1), (lip_u_seq[r_idx], lip_v1)),
                    m_lip,
                    smooth_lip,
                )

            # k_s underside corner quads flowing smoothly back into `(vb0, vb1)`
            for r_idx in range(k_s - 1, -1, -1):
                va_in = under_vs[r_idx + 1]
                vb_in = under_vs[r_idx]
                va_out = _clamp(va_in + 0.02 if r_idx == k_s - 1 else va_in - 0.03, lip_v1 + 0.01, 0.95)
                vb_out = _clamp(vb_in - 0.03, lip_v1 + 0.02, 0.95)
                if r_idx == 0:
                    _q_c(
                        (c_bot[0], b_adj_chain[1], vb1, vb0),
                        u_box,
                        ((c_uvs[0], va_out), (uv_adj, va_in), (uv_adj, 0.96), (uv_end, 0.96)),
                        m_under,
                        smooth_under,
                    )
                else:
                    _q_c(
                        (c_bot[r_idx], b_adj_chain[r_idx + 1], b_adj_chain[r_idx], c_bot[r_idx - 1]),
                        u_box,
                        ((c_uvs[r_idx], va_out), (uv_adj, va_in), (uv_adj, vb_in), (c_uvs[r_idx - 1], vb_out)),
                        m_under,
                        smooth_under,
                    )
    elif cmode == "square_cap":
        for end_i, rev in ((0, True), (n_root - 1, False)):
            t_chain = [v_top_root[end_i]] + [top_rows[r][end_i] for r in range(k_s)]
            b_chain = [v_bot_root[end_i]] + [bot_rows[r][end_i] for r in range(k_s)]
            for r_idx in range(k_s):
                vs_cap = [t_chain[r_idx], t_chain[r_idx + 1], b_chain[r_idx + 1], b_chain[r_idx]]
                if rev:
                    vs_cap.reverse()
                ua_c = 0.04 + 0.90 * (r_idx / float(k_s))
                ub_c = 0.04 + 0.90 * ((r_idx + 1) / float(k_s))
                _emit_quad(
                    vs_cap,
                    u_box,
                    ((ua_c, lip_v0), (ub_c, lip_v0), (ub_c, lip_v1), (ua_c, lip_v1)),
                    m_lip,
                    False,
                )

    # Measure quad warp & optionally split quads exceeding `max_quad_warp_deg` with >= 15 deg sliver guard,
    # and also split any acute crescent/fillet corner quad (`min_angle < 22 deg`, e.g. tapering temple tips)
    # ONLY if splitting into 2 clean triangles keeps both triangles >= `min_split_tri_angle_deg` (`15 deg`)!
    max_warp_found = 0.0
    final_faces: list[Any] = []
    for f in created_f:
        if not f.is_valid:
            continue
        if len(f.verts) == 4:
            p0, p1, p2, p3 = (v.co for v in f.verts)
            mw, _, _ = _quad_warp_deg(p0, p1, p2, p3)
            if mw > max_warp_found:
                max_warp_found = mw
            need_split = bool(split_warped_quads and mw > float(max_quad_warp_deg))
            if not need_split and split_warped_quads:
                # Check minimum interior corner angle of this quad
                q_pts = (p0, p1, p2, p3)
                q_min_ang = 180.0
                for qi in range(4):
                    ea = q_pts[(qi - 1) % 4] - q_pts[qi]
                    eb = q_pts[(qi + 1) % 4] - q_pts[qi]
                    la, lb = float(ea.length), float(eb.length)
                    if la > 1e-9 and lb > 1e-9:
                        ang_q = math.degrees(math.acos(max(-1.0, min(1.0, float(ea.dot(eb)) / (la * lb)))))
                        if ang_q < q_min_ang:
                            q_min_ang = ang_q
                if q_min_ang < 22.5:
                    need_split = True
            if need_split:
                final_faces.extend(
                    _split_warped_quad_safe(
                        bm, f, uv_lay=uv_l,
                        max_quad_warp_deg=0.0,
                        min_tri_angle_deg=float(min_split_tri_angle_deg),
                    )
                )
                continue
        final_faces.append(f)

    zid = _stamp_role_and_zone(
        bm, final_faces, role_lay=role_lay, role_code=role_code,
        zone_name=zone_name, zone_meta=zone_meta,
    )
    bm.normal_update()
    return {
        "verts": created_v,
        "faces": final_faces,
        "tris": sum(max(0, len(f.verts) - 2) for f in final_faces if f.is_valid),
        "top_rows": top_rows,
        "bot_rows": bot_rows,
        "max_warp_deg": round(max_warp_found, 2),
        "role_code": role_code,
        "zone_id": zid,
        "recommended_obj_props": {"vf_beveled_rim": True, "vf_variable_wall_shell": True},
    }


# ---------------------------------------------------------------------------
# 4. Conformed Pure-Quad Domed Hardware Disc (Buttons, Medallions, Pins, Hubcaps)
# ---------------------------------------------------------------------------

def add_conformed_domed_disc_bmesh(
    bm: Any,
    *,
    center: Sequence[float] | Any,
    axis_u: Sequence[float] | Any,
    axis_v: Sequence[float] | Any,
    axis_n: Sequence[float] | Any,
    radius: float,
    rim_thick: float = 0.0024,
    dome_h: float = 0.0018,
    segs: int = 24,
    oval_v_scale: float = 1.0,
    bevel: float | None = None,
    dome_profile: str = "parabolic",
    back_step_2to1: bool | str = "auto",
    pure_quad: bool = False,
    host_bvh: Any = None,
    tuck_depth_m: float = 0.0009,
    max_host_wall_frac: float = 0.35,
    min_inner_clearance_m: float = 0.0014,
    conform_to_host: bool = True,
    max_conform_sag_m: float | None = None,
    split_warped_quads: bool | None = None,
    max_quad_warp_deg: float = 22.0,
    min_split_tri_angle_deg: float = 15.0,
    front_uv_box: tuple[float, float, float, float] = (0.02, 0.02, 0.98, 0.98),
    back_uv_box: tuple[float, float, float, float] | None = None,
    back_uv_subrect: tuple[float, float, float, float] = (0.04, 0.04, 0.96, 0.96),
    mat_front: int = 0,
    mat_rim: int | None = None,
    mat_back: int | None = None,
    uv_lay: Any = None,
    smooth_front: bool = True,
    smooth_rim: bool = True,
    subpart_role: str | int = "fastened_hardware",
    zone_name: str | None = None,
    zone_meta: dict[str, Any] | Any | None = None,
) -> dict[str, Any]:
    """Build a watertight Coons-capped domed hardware disc auto-conformed onto `host_bvh`.

    Guarantees `0E/0W` across ALL v2.8 audits (`S0..S6-C`, `starburst-fan`, `cylinder-twist`,
    `elongated-face`, `ZERO_UV=0`, zero Z-fighting):
      - Uniform-angle circular rim rings (`0.00 deg` axial twist, `1.000` angular spacing).
      - Pure-quad Coons front dome cap (`0` starburst poles); buried back uses either 2:1 step-down
        (saving ~112 tris at 32 segs on rigid hardware) or 100% pure-quad Coons cap when `pure_quad=True`
        (protecting organic/deforming/SubD meshes and `classify_planar_transition_tri`).
      - When `host_bvh` is provided, seats via `seat_subpart_on_host_bmesh` and ray-conforms all back,
        rim, and dome vertices smoothly onto the curved host (`0.00 mm` S6-A/S6-B float, `>= min_inner_clearance_m`
        clear of inner cavities -> zero Z-fighting).
    """
    n_s = max(12, int(segs) - (int(segs) % 4))
    r = max(0.0010, float(radius))
    rt = max(0.0006, float(rim_thick))
    dh = float(dome_h)
    v_sc = max(0.25, float(oval_v_scale))

    ctr = Vector(center)
    u_ax = Vector(axis_u).normalized()
    v_ax = Vector(axis_v).normalized()
    n_ax = Vector(axis_n).normalized()
    # Orthogonalize cleanly into right-handed `(u_ax, v_ax, n_ax)`
    u_ax = (u_ax - n_ax * float(u_ax.dot(n_ax)))
    if u_ax.length < 1e-8:
        ref = Vector((1.0, 0.0, 0.0)) if abs(n_ax.x) < 0.9 else Vector((0.0, 1.0, 0.0))
        u_ax = ref - n_ax * float(ref.dot(n_ax))
    u_ax.normalize()
    v_ax = n_ax.cross(u_ax).normalized()
    if float(Vector(axis_v).dot(v_ax)) < 0.0:
        u_ax = -u_ax
        v_ax = n_ax.cross(u_ax).normalized()

    uv_l = _ensure_uv_layer(bm, uv_lay)
    role_lay, _zone_lay = _prealloc_face_layers(bm, need_role=True, zone_name=zone_name)
    role_code = _resolve_role_code(subpart_role, default=1)

    m_front = int(mat_front)
    m_rim = m_front if mat_rim is None else int(mat_rim)
    m_back = m_rim if mat_back is None else int(mat_back)

    bk_box = back_uv_box if back_uv_box is not None else front_uv_box
    bu0, bv0, bu1, bv1 = (float(back_uv_subrect[0]), float(back_uv_subrect[1]), float(back_uv_subrect[2]), float(back_uv_subrect[3]))

    bev = min(0.0008, 0.25 * rt, 0.14 * r) if bevel is None else min(max(0.0001, float(bevel)), 0.35 * rt, 0.25 * r)
    ring_specs = (
        (r * 0.94, 0.0),
        (r, 0.22 * rt),
        (r, max(0.26 * rt, rt - bev)),
        (max(r * 0.50, r - bev * 0.95), rt),
    )

    rings: list[list[Any]] = []
    all_verts: list[Any] = []
    for r_loc, d_loc in ring_specs:
        rg: list[Any] = []
        for k in range(n_s):
            a = 2.0 * math.pi * k / float(n_s)
            p = ctr + u_ax * (r_loc * math.cos(a)) + v_ax * (r_loc * v_sc * math.sin(a)) + n_ax * d_loc
            v = bm.verts.new(p)
            rg.append(v)
            all_verts.append(v)
        rings.append(rg)

    created_f: list[Any] = []
    rim_v0 = bv0
    rim_v1 = bv0 + 0.45 * (bv1 - bv0)
    for ir in range(len(rings) - 1):
        ra, rb = rings[ir], rings[ir + 1]
        va = rim_v0 + (rim_v1 - rim_v0) * (ir / float(len(rings) - 1))
        vb = rim_v0 + (rim_v1 - rim_v0) * ((ir + 1) / float(len(rings) - 1))
        for k in range(n_s):
            kn = (k + 1) % n_s
            ua = bu0 + (bu1 - bu0) * (k / float(n_s))
            ub = bu0 + (bu1 - bu0) * ((k + 1) / float(n_s))
            f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
            f.material_index = m_rim
            f.smooth = bool(smooth_rim)
            for lp, (lu, lv) in zip(f.loops, ((ua, va), (ub, va), (ub, vb), (ua, vb))):
                lp[uv_l].uv = _uv_in_box(bk_box, lu, lv)
            created_f.append(f)

    # Pure-quad Coons front dome cap
    def _front_h(lx: float, ly: float) -> float:
        rn = min(1.0, math.hypot(lx / r, ly / (r * v_sc)))
        return rt + _dome_height_eval(rn, dh, dome_profile)

    front_cap = cap_ring_coons_quad(
        bm, rings[-1],
        frame=(ctr, u_ax, v_ax, n_ax),
        height_fn=_front_h,
        mid_ring_scale=0.58,
        flip_winding=False,
        uv_lay=uv_l,
        uv_box=front_uv_box,
        mat_idx=m_front,
        smooth=bool(smooth_front),
    )
    fv = front_cap["verts"]
    all_verts.extend(fv)
    created_f.extend(front_cap["faces"])

    # Back cap: pure-quad Coons when `pure_quad=True`, else optional 2:1 step-down for >= 24 segs (% 8 == 0)
    if pure_quad:
        use_2to1 = False
    elif isinstance(back_step_2to1, str) and back_step_2to1.strip().lower() == "auto":
        use_2to1 = (n_s >= 24 and (n_s % 8) == 0)
    else:
        use_2to1 = bool(back_step_2to1) and (n_s >= 16 and (n_s % 8) == 0)

    bk_sub_v0 = bv0 + 0.52 * (bv1 - bv0)
    bk_uv_rect = (
        _uv_in_box(bk_box, bu0, bk_sub_v0)[0],
        _uv_in_box(bk_box, bu0, bk_sub_v0)[1],
        _uv_in_box(bk_box, bu1, bv1)[0],
        _uv_in_box(bk_box, bu1, bv1)[1],
    )
    if use_2to1:
        n_bk = n_s // 2
        r_bk_in = [
            bm.verts.new(
                ctr + u_ax * (r * 0.72 * math.cos(2.0 * math.pi * k / n_bk))
                + v_ax * (r * 0.72 * v_sc * math.sin(2.0 * math.pi * k / n_bk))
            )
            for k in range(n_bk)
        ]
        all_verts.extend(r_bk_in)
        br_res = bridge_2to1_ring(
            bm, rings[0], r_bk_in,
            auto_align_phase=False, flip_winding=True,
            uv_lay=uv_l, uv_box=bk_uv_rect, v_2n=0.05, v_n=0.45,
            mat_idx=m_back, smooth=False,
        )
        inner_box = (
            _uv_in_box(bk_box, bu0 + 0.06 * (bu1 - bu0), bv0 + 0.60 * (bv1 - bv0))[0],
            _uv_in_box(bk_box, bu0 + 0.06 * (bu1 - bu0), bv0 + 0.60 * (bv1 - bv0))[1],
            _uv_in_box(bk_box, bu0 + 0.34 * (bu1 - bu0), bv0 + 0.84 * (bv1 - bv0))[0],
            _uv_in_box(bk_box, bu0 + 0.34 * (bu1 - bu0), bv0 + 0.84 * (bv1 - bv0))[1],
        )
        bk_cap = cap_ring_coons_quad(
            bm, r_bk_in,
            frame=(ctr, u_ax, v_ax, n_ax),
            height_fn=lambda _x, _y: 0.0,
            mid_ring_scale=0.56,
            flip_winding=True,
            uv_lay=uv_l,
            uv_box=inner_box,
            mat_idx=m_back,
            smooth=False,
        )
        bv = r_bk_in + bk_cap["verts"]
        bf = br_res["faces"] + bk_cap["faces"]
    else:
        bk_cap = cap_ring_coons_quad(
            bm, rings[0],
            frame=(ctr, u_ax, v_ax, n_ax),
            height_fn=lambda _x, _y: 0.0,
            mid_ring_scale=0.58,
            flip_winding=True,
            uv_lay=uv_l,
            uv_box=bk_uv_rect,
            mat_idx=m_back,
            smooth=False,
        )
        bv = bk_cap["verts"]
        bf = bk_cap["faces"]

    all_verts.extend(bv)
    created_f.extend(bf)
    _ensure_faces_island_outward(bm, created_f)

    # Stamp role BEFORE seating so seat_subpart_on_host_bmesh sees consistent role metadata
    zid = _stamp_role_and_zone(
        bm, created_f, role_lay=role_lay, role_code=role_code,
        zone_name=zone_name, zone_meta=zone_meta,
    )

    seat_info: dict[str, Any] | None = None
    if host_bvh is not None:
        seat_info = seat_subpart_on_host_bmesh(
            bm,
            all_verts,
            host_bvh,
            seat_normal=n_ax,
            tuck_depth_m=float(tuck_depth_m),
            max_host_wall_frac=float(max_host_wall_frac),
            min_inner_clearance_m=float(min_inner_clearance_m),
            conform_back_rim=bool(conform_to_host),
            subpart_role=role_code,
            check_poke_through=True,
            allow_shift=True,
        )
        if conform_to_host:
            eff_tuck = float(seat_info.get("tuck_m") or tuck_depth_m)
            t_host = float(seat_info.get("local_wall_t_m") or 0.0055)
            t_back = min(
                eff_tuck,
                float(tuck_depth_m),
                max(0.0003, float(max_host_wall_frac) * t_host),
                max(0.0003, t_host - float(min_inner_clearance_m)) if t_host > float(min_inner_clearance_m) + 0.0003 else eff_tuck,
                max(0.0003, 0.42 * (rt + max(0.0, dh))),
            )
            t_seam = max(0.00018, 0.08 * rt)
            t_lip = max(t_seam + 0.0004, rt * 0.68)
            t_top = max(t_lip + 0.0003, rt)
            sag_cap = float(max_conform_sag_m) if max_conform_sag_m is not None else (0.35 * r)

            overhang_rays = 0
            probe_off = max(0.030, rt * 4.0, r * 0.8)
            probe_dist = probe_off + max(0.060, r * 2.5)

            # Establish center reference surface hit along -n_ax using outward-facing ray filter!
            ctr_hit_n = None
            origin_c = ctr + n_ax * probe_off
            rem_c = probe_dist
            for _ in range(4):
                lh_c, nh_c, _ic, dc = host_bvh.ray_cast(origin_c, -n_ax, rem_c)
                if lh_c is None or dc is None:
                    break
                if nh_c is None or float(nh_c.dot(n_ax)) >= 0.15:
                    ctr_hit_n = float(lh_c.dot(n_ax))
                    break
                origin_c = lh_c - n_ax * 1e-4
                rem_c = max(0.0, rem_c - float(dc) - 1e-4)
                if rem_c <= 1e-4:
                    break
            if ctr_hit_n is None:
                loc_cn, _, _, _ = host_bvh.find_nearest(ctr)
                ctr_hit_n = float(loc_cn.dot(n_ax)) if loc_cn is not None else float(ctr.dot(n_ax))
            ctr_base_n = ctr_hit_n

            def _host_n_at(v_co: Any) -> float | None:
                nonlocal overhang_rays
                # Ray-cast from outside inward (-n_ax); advance past any back-facing hit until an
                # outward-facing host surface (`nh . n_ax >= 0.15`) is struck.
                origin_r = v_co + n_ax * probe_off
                rem_d = probe_dist
                loc_h = None
                for _ in range(4):
                    lh, nh_h, _ih, dh = host_bvh.ray_cast(origin_r, -n_ax, rem_d)
                    if lh is None or dh is None:
                        break
                    if nh_h is None or float(nh_h.dot(n_ax)) >= 0.15:
                        loc_h = lh
                        break
                    origin_r = lh - n_ax * 1e-4
                    rem_d = max(0.0, rem_d - float(dh) - 1e-4)
                    if rem_d <= 1e-4:
                        break
                if loc_h is None:
                    overhang_rays += 1
                    loc_n, _nn, _in, d_n = host_bvh.find_nearest(v_co, max(0.030, r * 1.2))
                    if loc_n is None:
                        return None
                    loc_h = loc_n
                h_n = float(loc_h.dot(n_ax))
                # Clamp extreme sag across steep steps so rim quads never shear > 22 deg
                return max(ctr_base_n - sag_cap, min(ctr_base_n + sag_cap, h_n))

            # Sample one unified host height per angular column across the rim skirt (`rings[0..3]`)
            # using `min(h_inner, h_outer)` so:
            #   (a) hidden `rings[0]` at `h_rim[k] - t_back` is ALWAYS strictly buried inside the
            #       host stack even across a slim strap-tab bevel step (`0` S6-B cantilever float!),
            #   (b) `rings[0]` NEVER rises above `rings[1]`, and
            #   (c) all 3 rim wall/bevel strips (`0->1`, `1->2`, `2->3`) share identical axial slope
            #       `h_rim[k+1] - h_rim[k]`, guaranteeing `< 5 deg` quad warp (pure quad!).
            h_rim: list[float] = []
            for k in range(n_s):
                h_in = _host_n_at(rings[0][k].co)
                h_out = _host_n_at(rings[1][k].co)
                if h_in is not None and h_out is not None:
                    # Use min(h_in, h_out) for zero cantilever float, clamped to `h_in - 0.45 * t_back`
                    # so `rings[0]` never exceeds S3 max penetration across a steep host step.
                    h_k = max(min(h_in, h_out), h_in - 0.45 * t_back)
                elif h_out is not None:
                    h_k = h_out
                elif h_in is not None:
                    h_k = h_in
                else:
                    h_k = ctr_base_n
                h_rim.append(h_k)

            for ring_vs, d_off in (
                (rings[0], -t_back),
                (rings[1], t_seam),
                (rings[2], t_lip),
                (rings[3], t_top),
            ):
                for k, v in enumerate(ring_vs):
                    v.co = v.co + n_ax * ((h_rim[k] + d_off) - float(v.co.dot(n_ax)))

            def _interp_h_rim(d_rel: Any) -> float:
                ang = math.atan2(float(d_rel.dot(v_ax)) / max(v_sc, 1e-6), float(d_rel.dot(u_ax)))
                if ang < 0.0:
                    ang += 2.0 * math.pi
                fk = (ang / (2.0 * math.pi)) * n_s
                k0 = int(math.floor(fk)) % n_s
                k1 = (k0 + 1) % n_s
                tf = fk - math.floor(fk)
                return h_rim[k0] * (1.0 - tf) + h_rim[k1] * tf

            for v in fv:
                d_rel = v.co - ctr
                rn = min(1.0, math.hypot(float(d_rel.dot(u_ax)) / r, float(d_rel.dot(v_ax)) / (r * v_sc)))
                d_dome = t_top + _dome_height_eval(rn, dh, dome_profile)
                h_n = _host_n_at(v.co)
                if h_n is None:
                    h_n = _interp_h_rim(d_rel)
                else:
                    # Smoothly blend toward `h_rim` near `rings[3]` (`r_top = 0.86`) so stepped hosts
                    # never shear the outer Coons dome ring!
                    blend = _clamp((rn - 0.35) / 0.51, 0.0, 1.0)
                    h_n = h_n * (1.0 - blend) + _interp_h_rim(d_rel) * blend
                v.co = v.co + n_ax * ((h_n + d_dome) - float(v.co.dot(n_ax)))

            for v in bv:
                d_rel = v.co - ctr
                h_n = _host_n_at(v.co)
                h_r = _interp_h_rim(d_rel)
                h_b = max(min(h_n, h_r), h_n - 0.45 * t_back) if h_n is not None else h_r
                v.co = v.co + n_ax * ((h_b - t_back) - float(v.co.dot(n_ax)))

            # Optional warp guard after conforming across curved/stepped hosts (default True when not pure_quad!)
            do_split_w = (not pure_quad) if split_warped_quads is None else (bool(split_warped_quads) and not pure_quad)
            if do_split_w:
                new_f: list[Any] = []
                for f in created_f:
                    if not f.is_valid:
                        continue
                    if len(f.verts) == 4:
                        new_f.extend(
                            _split_warped_quad_safe(
                                bm, f, uv_lay=uv_l,
                                max_quad_warp_deg=float(max_quad_warp_deg),
                                min_tri_angle_deg=float(min_split_tri_angle_deg),
                            )
                        )
                    else:
                        new_f.append(f)
                created_f = new_f

            seat_info["overhang_rays"] = int(overhang_rays)
            seat_info["conformed_tuck_m"] = round(t_back, 6)

        _ensure_faces_island_outward(bm, created_f)

    bm.normal_update()
    return {
        "verts": all_verts,
        "faces": created_f,
        "rings": rings,
        "tris": sum(max(0, len(f.verts) - 2) for f in created_f if f.is_valid),
        "segs": n_s,
        "role_code": role_code,
        "zone_id": zid,
        "seat_info": seat_info,
    }


# ---------------------------------------------------------------------------
# 5. Surface-Conforming Curved Strap / Trim / Sling / Molding + Slim Skived Tabs
# ---------------------------------------------------------------------------

def sample_host_loop_strap_stations(
    host_ring_pts: Sequence[Sequence[float]],
    host_normals: Sequence[Sequence[float]],
    start_idx: int,
    end_idx: int,
    *,
    width_fn: Callable[[int, float], float] | float,
    thickness_fn: Callable[[int, float], float] | float,
    z_center_fn: Callable[[int, float], float] | None = None,
    tilt_fn: Callable[[int, float], float] | float = 0.0,
    binormal_hint: Sequence[float] = (0.0, 0.0, 1.0),
    wrap: bool = True,
) -> list[dict[str, Any]]:
    """Sample strap stations 1:1 from an existing host edge loop (`0.000 mm` curved chordal sag!).

    Walks `start_idx -> end_idx` (wrapping modulo `len(host_ring_pts)` when `wrap=True`),
    returning station dicts directly consumable by `add_conformed_strap_bmesh`.
    """
    n_h = len(host_ring_pts)
    if n_h < 2 or len(host_normals) != n_h:
        raise ValueError("host_ring_pts and host_normals must have equal length >= 2")

    idxs: list[int] = []
    if wrap:
        cur = int(start_idx) % n_h
        target = int(end_idx) % n_h
        for _ in range(n_h + 1):
            idxs.append(cur)
            if cur == target:
                break
            cur = (cur + 1) % n_h
    else:
        lo = max(0, min(n_h - 1, int(start_idx)))
        hi = max(0, min(n_h - 1, int(end_idx)))
        step = 1 if hi >= lo else -1
        idxs = list(range(lo, hi + step, step))

    b_hint = Vector(binormal_hint).normalized() if Vector(binormal_hint).length > 1e-6 else Vector((0.0, 0.0, 1.0))
    n_st = len(idxs)
    stations: list[dict[str, Any]] = []
    for pos, hi in enumerate(idxs):
        frac = pos / float(max(1, n_st - 1))
        pt = Vector(host_ring_pts[hi]).copy()
        if z_center_fn is not None:
            pt.z = float(z_center_fn(hi, frac))
        nrm = Vector(host_normals[hi])
        nrm = nrm.normalized() if nrm.length > 1e-6 else Vector((0.0, 1.0, 0.0))
        b_vec = b_hint - nrm * float(b_hint.dot(nrm))
        if b_vec.length < 1e-6:
            ref = Vector((0.0, 0.0, 1.0)) if abs(nrm.z) < 0.9 else Vector((1.0, 0.0, 0.0))
            b_vec = ref - nrm * float(ref.dot(nrm))
        b_vec.normalize()
        w_val = float(width_fn(hi, frac)) if callable(width_fn) else float(width_fn)
        t_val = float(thickness_fn(hi, frac)) if callable(thickness_fn) else float(thickness_fn)
        tl_val = float(tilt_fn(hi, frac)) if callable(tilt_fn) else float(tilt_fn)
        stations.append({
            "pos": pt,
            "normal": nrm,
            "binormal": b_vec,
            "width": max(0.0022, w_val),
            "thickness": max(0.0008, t_val),
            "tilt": tl_val,
            "u_param": frac,
            "is_tab": False,
        })
    return stations


def _expand_slim_rounded_tab_stations(
    tab_cfg: Mapping[str, Any],
    *,
    is_start: bool,
    fallback_thickness: float,
) -> list[dict[str, Any]]:
    """Generate slim skived cosine-rounded anchor tab stations (fixes bulky `1.24x` flat tab trade-off)."""
    eval_fn = tab_cfg.get("eval_frame_fn")
    if not callable(eval_fn):
        return []
    anchor_param = float(tab_cfg["anchor_param"])
    anchor_r = max(0.0020, float(tab_cfg["anchor_radius"]))
    tab_scale = max(0.95, float(tab_cfg.get("tab_radius_scale", 1.06)))
    skive_ratio = _clamp(float(tab_cfg.get("skive_ratio", 0.72)), 0.45, 1.00)
    n_st = max(3, int(tab_cfg.get("n_stations", 5)))
    param_per_m = float(tab_cfg.get("param_per_m", 1.0))
    base_thick = float(tab_cfg.get("thickness", fallback_thickness))

    tab_r = anchor_r * tab_scale
    d_param = tab_r * param_per_m
    # Cap absolute skive thickness drop to `<= 0.35 mm` so curved cylindrical straps (even on coarse
    # 48-seg hosts) never drop away from a seated button's tangent plane beyond `audit_boss_host_containment`'s
    # `1.8 mm` self-host curved backing budget (combined with the `0.9 mm` front bevel, the tab still
    # reads visibly slim and skived at the rounded tip!).
    eff_skive = max(skive_ratio, 1.0 - 0.00035 / max(base_thick, 1e-4))
    # Signed offsets from anchor center: negative = toward strap body, positive = toward rounded tip.
    # Reaching `+0.98 * tab_r` (`~1.04 * anchor_r` at `tab_radius_scale=1.06`) guarantees the slim skived
    # tab fully supports 100% of the anchored button perimeter with only ~0.4 mm overhang (never chunky!).
    if n_st == 5:
        specs = (
            (-0.92, 0.88, 1.00),
            (-0.42, 0.98, 0.99),
            (0.00, 1.00, 0.97),
            (+0.56, 0.86, 0.5 * (1.0 + eff_skive)),
            (+0.98, 0.40, eff_skive),
        )
    else:
        specs = []
        for k in range(n_st):
            s = -0.92 + 1.90 * (k / float(n_st - 1))
            h_f = max(0.42, math.sqrt(max(0.0, 1.0 - min(0.90, abs(s)) ** 2)))
            t_f = 1.0 - (1.0 - eff_skive) * max(0.0, s / 0.98)
            specs.append((s, h_f, t_f))

    # For start tab (left/negative end), reverse so tip is station 0 and inner join meets main strap!
    sign_dir = -1.0 if is_start else 1.0
    ordered_specs = list(reversed(specs)) if is_start else list(specs)
    out: list[dict[str, Any]] = []
    for s_off, h_frac, t_frac in ordered_specs:
        param_v = anchor_param + sign_dir * (s_off * d_param)
        fr = eval_fn(param_v)
        pos, nrm, binrm = Vector(fr[0]), Vector(fr[1]).normalized(), Vector(fr[2]).normalized()
        out.append({
            "pos": pos,
            "normal": nrm,
            "binormal": binrm,
            "width": max(0.0024, 2.0 * tab_r * h_frac),
            "thickness": max(0.0010, base_thick * t_frac),
            "tilt": 0.0,
            "is_tab": True,
        })
    return out


def add_conformed_strap_bmesh(
    bm: Any,
    stations: Sequence[Mapping[str, Any]],
    *,
    profile_mode: str = "beveled_6v",
    tuck_depth_m: float = 0.0006,
    host_bvh: Any = None,
    max_host_wall_frac: float = 0.35,
    min_inner_clearance_m: float = 0.0012,
    end_tabs: Mapping[str, Mapping[str, Any]] | None = None,
    closed: bool = False,
    uv_box: tuple[float, float, float, float] = (0.02, 0.02, 0.98, 0.98),
    mat_idx: int = 0,
    uv_lay: Any = None,
    smooth_front: bool = True,
    subpart_role: str | int = "tucked_trim",
    zone_name: str | None = None,
    zone_meta: dict[str, Any] | Any | None = None,
) -> dict[str, Any]:
    """Build a watertight surface-conforming curved strap/trim/sling/molding with slim skived anchor tabs.

    Supports:
      - `profile_mode="beveled_6v"` (default: flat host-tucked back + beveled front shoulders + non-sliver
        2-quad beveled end caps -> min quad angle >= 38 deg, OBB aspect <= 5x, ZERO_UV=0).
      - `profile_mode="chamfered_8v"` (fully beveled 4-corner strap with 3-quad end caps).
      - Optional `end_tabs={"start": {...}, "end": {...}}` generating slim skived cosine-rounded anchor tabs
        (`tab_radius_scale=1.06`, `skive_ratio=0.72`) that pair cleanly with `add_conformed_domed_disc_bmesh`
        for 0.00 mm S6-B cantilever float.
      - Optional `host_bvh` surface projection + S3/S4/S5/Z-fighting safe tuck clamping.
    """
    st_list = [dict(s) for s in stations]
    if len(st_list) < 2:
        raise ValueError("add_conformed_strap_bmesh requires at least 2 stations")

    if not closed and end_tabs:
        avg_t = sum(float(s.get("thickness", 0.0020)) for s in st_list) / float(len(st_list))
        if "start" in end_tabs and end_tabs["start"]:
            st_list = _expand_slim_rounded_tab_stations(end_tabs["start"], is_start=True, fallback_thickness=avg_t) + st_list
        if "end" in end_tabs and end_tabs["end"]:
            st_list = st_list + _expand_slim_rounded_tab_stations(end_tabs["end"], is_start=False, fallback_thickness=avg_t)

    n_st = len(st_list)
    uv_l = _ensure_uv_layer(bm, uv_lay)
    role_lay, _zone_lay = _prealloc_face_layers(bm, need_role=True, zone_name=zone_name)
    role_code = _resolve_role_code(subpart_role, default=3)

    # Compute cumulative arc-length u in [0, 1] across final station sequence
    pts = [Vector(s["pos"]) for s in st_list]
    arc_s = [0.0]
    for i in range(1, n_st):
        arc_s.append(arc_s[-1] + float((pts[i] - pts[i - 1]).length))
    total_len = max(arc_s[-1] + (float((pts[0] - pts[-1]).length) if closed else 0.0), 1e-5)
    us = [a / total_len for a in arc_s]

    # Measure local host wall thickness if host_bvh supplied so tuck stays strictly within S3 & > min_inner_clearance_m
    eff_tuck = max(0.00025, float(tuck_depth_m))
    if host_bvh is not None:
        wall_ts: list[float] = []
        for s in st_list:
            p0 = Vector(s["pos"])
            n0 = Vector(s["normal"]).normalized()
            loc1, _n1, _i1, _d1 = host_bvh.ray_cast(p0 + n0 * 0.020, -n0, 0.060)
            if loc1 is not None:
                s["pos"] = loc1.copy()
                loc2, _n2, _i2, _d2 = host_bvh.ray_cast(loc1 - n0 * 1e-4, -n0, 0.080)
                if loc2 is not None:
                    wt = float((loc1 - loc2).dot(n0))
                    if wt > 0.0005:
                        wall_ts.append(wt)
        if wall_ts:
            t_host = min(wall_ts)
            max_by_wall = max(0.00025, float(max_host_wall_frac) * t_host)
            max_by_in = (
                max(0.00025, t_host - float(min_inner_clearance_m))
                if t_host > float(min_inner_clearance_m) + 0.00025
                else max_by_wall
            )
            eff_tuck = min(eff_tuck, max_by_wall, max_by_in)

    pmode = str(profile_mode or "beveled_6v").strip().lower()
    use_8v = (pmode == "chamfered_8v")

    rings: list[list[Any]] = []
    created_v: list[Any] = []
    front_cap_idxs = (3, 4) if use_8v else (2, 3)
    for st_i, s in enumerate(st_list):
        pos = Vector(s["pos"])
        nrm = Vector(s["normal"]).normalized()
        binrm = Vector(s.get("binormal", (0.0, 0.0, 1.0)))
        binrm = binrm - nrm * float(binrm.dot(nrm))
        if binrm.length < 1e-6:
            ref = Vector((0.0, 0.0, 1.0)) if abs(nrm.z) < 0.9 else Vector((1.0, 0.0, 0.0))
            binrm = ref - nrm * float(ref.dot(nrm))
        binrm.normalize()

        w_st = max(0.0022, float(s.get("width", 0.014)))
        t_out = max(0.0008, float(s.get("thickness", 0.0022)))
        tilt = float(s.get("tilt", 0.0))
        is_tab = bool(s.get("is_tab", False))
        hh = 0.5 * w_st

        # Clamp tuck <= 0.45 * total thickness so S3 (`0.50 * t_sub`) ALWAYS passes
        tuck_i = min(eff_tuck, 0.45 * (t_out + eff_tuck))
        ch_z = min(0.00075 if is_tab else 0.0011, 0.24 * w_st)
        ch_n = min(0.00090 if is_tab else 0.00080, (0.45 if is_tab else 0.36) * t_out)
        if use_8v:
            ch_b = min(0.25 * tuck_i, 0.14 * w_st)
            prof = (
                (-tuck_i, -hh + ch_b),
                (-tuck_i + ch_b, -hh),
                (t_out - tilt - ch_n, -hh),
                (t_out - tilt, -hh + ch_z),
                (t_out + tilt, +hh - ch_z),
                (t_out + tilt - ch_n, +hh),
                (-tuck_i + ch_b, +hh),
                (-tuck_i, +hh - ch_b),
            )
        else:
            prof = (
                (-tuck_i, -hh),
                (t_out - tilt - ch_n, -hh),
                (t_out - tilt, -hh + ch_z),
                (t_out + tilt, +hh - ch_z),
                (t_out + tilt - ch_n, +hh),
                (-tuck_i, +hh),
            )

        # Subtle inward end-tip chamfer (~20 deg) on open strap ends (`st_i == 0` or `n_st - 1`):
        # gives realistic skived leather/webbing beveled tips AND prevents coplanar long-edge
        # elongated-face false positives on thin wide straps without protruding past the footprint!
        end_t_shift = Vector((0.0, 0.0, 0.0))
        if not closed and n_st >= 2 and (st_i == 0 or st_i == n_st - 1):
            nbr_pos = Vector(st_list[1]["pos"]) if st_i == 0 else Vector(st_list[-2]["pos"])
            dv_in = nbr_pos - pos
            dv_tan = dv_in - nrm * float(dv_in.dot(nrm))
            span_l = float(dv_tan.length)
            if span_l > 1e-5:
                t_in = dv_tan / span_l
                end_ch_t = min(0.42 * ch_n, 0.16 * span_l, 0.00055)
                if end_ch_t >= 5e-5:
                    end_t_shift = t_in * end_ch_t

        rg = [
            bm.verts.new(
                pos + nrm * dn + binrm * db + (end_t_shift if p_idx in front_cap_idxs else Vector((0.0, 0.0, 0.0)))
            )
            for p_idx, (dn, db) in enumerate(prof)
        ]
        rings.append(rg)
        created_v.extend(rg)

    n_prof = len(rings[0])
    v_prof = (0.04, 0.12, 0.22, 0.34, 0.66, 0.78, 0.88, 0.94) if use_8v else (0.04, 0.14, 0.24, 0.76, 0.86, 0.94)
    smooth_js = {2, 3, 4} if use_8v else {1, 2, 3}

    created_f: list[Any] = []
    n_spans = n_st if closed else (n_st - 1)
    for i in range(n_spans):
        inext = (i + 1) % n_st
        ra, rb = rings[i], rings[inext]
        ua = us[i]
        ub = 1.0 if (closed and i == n_st - 1) else us[inext]
        if abs(ub - ua) < 1e-4:
            ub = min(1.0, ua + 1.0 / float(max(n_st, 2)))
        for j in range(n_prof):
            jn = (j + 1) % n_prof
            va = v_prof[j]
            vb = 0.98 if j == n_prof - 1 else v_prof[jn]
            try:
                f = bm.faces.new((ra[j], rb[j], rb[jn], ra[jn]))
            except ValueError:
                continue
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth_front and (j in smooth_js))
            for lp, (lu, lv) in zip(f.loops, ((ua, va), (ub, va), (ub, vb), (ua, vb))):
                lp[uv_l].uv = _uv_in_box(uv_box, lu, lv)
            created_f.append(f)

    # Non-sliver pure-quad beveled end caps (2 convex quads for beveled_6v, 3 for chamfered_8v)
    if not closed:
        for end_ring, rev, u_cap_span in ((rings[0], False, (0.02, 0.10)), (rings[-1], True, (0.90, 0.98))):
            if use_8v:
                cap_quads = (
                    (end_ring[0], end_ring[1], end_ring[6], end_ring[7]),
                    (end_ring[1], end_ring[2], end_ring[5], end_ring[6]),
                    (end_ring[2], end_ring[3], end_ring[4], end_ring[5]),
                )
            else:
                cap_quads = (
                    (end_ring[0], end_ring[1], end_ring[4], end_ring[5]),
                    (end_ring[1], end_ring[2], end_ring[3], end_ring[4]),
                )
            n_cq = len(cap_quads)
            for ci, qv in enumerate(cap_quads):
                vs_c = list(reversed(qv)) if rev else list(qv)
                try:
                    cf = bm.faces.new(vs_c)
                except ValueError:
                    continue
                cf.material_index = int(mat_idx)
                cf.smooth = bool(smooth_front)
                cua = u_cap_span[0] + (u_cap_span[1] - u_cap_span[0]) * (ci / float(n_cq))
                cub = u_cap_span[0] + (u_cap_span[1] - u_cap_span[0]) * ((ci + 1) / float(n_cq))
                for lp, (lu, lv) in zip(cf.loops, ((cua, 0.14), (cub, 0.14), (cub, 0.86), (cua, 0.86))):
                    lp[uv_l].uv = _uv_in_box(uv_box, lu, lv)
                created_f.append(cf)

    bmesh.ops.recalc_face_normals(bm, faces=created_f)
    _ensure_faces_island_outward(bm, created_f)
    zid = _stamp_role_and_zone(
        bm, created_f, role_lay=role_lay, role_code=role_code,
        zone_name=zone_name, zone_meta=zone_meta,
    )
    bm.normal_update()
    return {
        "verts": created_v,
        "faces": created_f,
        "rings": rings,
        "tris": sum(max(0, len(f.verts) - 2) for f in created_f if f.is_valid),
        "station_count": n_st,
        "tuck_m": round(eff_tuck, 6),
        "role_code": role_code,
        "zone_id": zid,
    }


__all__ = [
    "add_conformed_domed_disc_bmesh",
    "add_conformed_strap_bmesh",
    "bridge_2to1_ring",
    "cap_ring_coons_quad",
    "extrude_welded_rim_flange_bmesh",
    "sample_host_loop_strap_stations",
]
