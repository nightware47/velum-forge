"""Pure-Quad Firearms & Modular Weapons Geometry Library (`vflib.weapons`).

Encodes Velum Forge v2.2 production lessons for modular firearms, submachine guns, rifles,
pistols, shotguns, optics, suppressors, and tactical attachments:
- 100% pure-quad topological construction (ZERO Booleans, ZERO Delaunay Steiner poles,
  ZERO needle slivers, ZERO smooth-shading diagonal kinks).
- Automatic mid-lug MIL-STD-1913 Picatinny slot phase alignment (`compute_midlug_y`) so
  rail clamps never suffer rail-end Z-fighting or floating air gaps.
- Perforated monolithic octagonal M-LOK handguard with optional 45-deg front chin cutback.
- Pure-quad curved box magazines and anatomical elliptical ergonomic grips (`superellipse_p=2.0`) with concentric strip caps.
- Rounded/sculpted pure-quad helpers (`rounded_profile_ring_2d`, `rounded_rect_ring_2d`, `add_quad_loft_rings`,
  `add_quad_arch_loft_y`, `add_quad_beveled_strut_yz`, `add_quad_revolve_axis`, `add_quad_cup_revolve`,
  `add_quad_buttpad_fluted`) plus per-material sharp-edge presets (`MATERIAL_SHARP_DEG`) so detailed builds
  have smooth molded/machined curvature instead of flat slabs or 1-segment 45-deg hard breaks.
- Smooth revolved hollow barrels, flash hiders, suppressors, conical adapters, and optic tubes.
- Canonical Roblox/Unreal modular attachment socket naming contract (`WEAPON_SOCKET_CONTRACT`).

Pure-Python math helpers (`WEAPON_SOCKET_CONTRACT`, `MATERIAL_SHARP_DEG`, `resolve_sharp_deg`,
`rounded_profile_ring_2d`, `rounded_rect_ring_2d`, `compute_midlug_y`, `picatinny_lug_spans`)
import cleanly without `bpy`; Blender geometry builders import `bpy`/`bmesh` lazily.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

MATERIAL_SHARP_DEG: dict[str, float] = {
    "cnc_billet": 30.0,       # Machined aluminum upper/handguard/Picatinny rails (2-seg fillets stay smooth!)
    "forged_cast": 38.0,      # Forged/cast lower receivers, magwells, clamps, stock adapters
    "turned_cylinder": 42.0,  # Revolved barrels, suppressors, flash hiders, optic tubes, conical collars
    "polymer_molded": 48.0,   # Injection-molded pistol grips, foregrips, stocks, optic flip-up caps
    "rubber_pad": 55.0,       # Curved/fluted rubber buttpads and cheek pads
}


def resolve_sharp_deg(
    material_class: str | None = None,
    sharp_deg: float | None = None,
    *,
    default: float = 34.0,
) -> float:
    """Resolve crease sharp-edge angle threshold from explicit `sharp_deg` or `MATERIAL_SHARP_DEG` preset."""
    if sharp_deg is not None:
        return float(sharp_deg)
    if material_class:
        key = str(material_class).strip().lower()
        if key not in MATERIAL_SHARP_DEG:
            raise ValueError(
                f"Unknown material_class {material_class!r}; expected one of {sorted(MATERIAL_SHARP_DEG)}"
            )
        return float(MATERIAL_SHARP_DEG[key])
    return float(default)


def rounded_rect_ring_2d(
    cx: float,
    cy: float,
    wx: float,
    wy: float,
    radius: float,
    *,
    corner_segs: int = 3,
) -> list[tuple[float, float]]:
    """Return an even-vertex symmetric CCW rounded rectangle (`4 * (corner_segs + 1)` vertices)."""
    c_segs = max(1, int(corner_segs))
    r = min(max(1e-5, float(radius)), float(wx) * 0.46, float(wy) * 0.46)
    hx = float(wx) * 0.5 - r
    hy = float(wy) * 0.5 - r
    pts: list[tuple[float, float]] = []
    corners = [
        (float(cx) + hx, float(cy) + hy, 0.0, math.pi * 0.5),
        (float(cx) - hx, float(cy) + hy, math.pi * 0.5, math.pi),
        (float(cx) - hx, float(cy) - hy, math.pi, math.pi * 1.5),
        (float(cx) + hx, float(cy) - hy, math.pi * 1.5, math.pi * 2.0),
    ]
    for ox, oy, a0, a1 in corners:
        for s in range(c_segs + 1):
            a = a0 + (a1 - a0) * (s / float(c_segs))
            pts.append((ox + r * math.cos(a), oy + r * math.sin(a)))
    return pts


def rounded_profile_ring_2d(
    pts_2d: Sequence[tuple[float, float]],
    radius: float = 0.0020,
    *,
    segs_per_corner: int = 2,
    ensure_even: bool = True,
) -> list[tuple[float, float]]:
    """Replace sharp 2D polygon corners with smooth circular fillet arcs (pure-Python, pure-quad friendly).

    Turns coarse polygonal cross-sections (e.g. receiver hulls, magwells, stock gussets) into smooth
    multi-segment profiles whose adjacent dihedral angles stay below `sharp_deg` so `WeightedNormal`
    wraps specular highlights instead of breaking into flat hard facets.
    """
    pts = [(float(x), float(y)) for x, y in pts_2d]
    n = len(pts)
    c_segs = max(1, int(segs_per_corner))
    if n < 3 or radius <= 1e-6:
        out = list(pts)
    else:
        out = []
        for i in range(n):
            px, py = pts[(i - 1) % n]
            cx, cy = pts[i]
            nx, ny = pts[(i + 1) % n]
            v1x, v1y = px - cx, py - cy
            v2x, v2y = nx - cx, ny - cy
            l1 = math.hypot(v1x, v1y)
            l2 = math.hypot(v2x, v2y)
            if l1 < 1e-7 or l2 < 1e-7:
                out.append((cx, cy))
                continue
            u1x, u1y = v1x / l1, v1y / l1
            u2x, u2y = v2x / l2, v2y / l2
            dot = max(-0.9995, min(0.9995, u1x * u2x + u1y * u2y))
            ang = math.acos(dot)
            if ang > math.radians(174.0) or ang < math.radians(6.0):
                out.append((cx, cy))
                continue
            tan_half = math.tan(ang * 0.5)
            d_req = float(radius) / max(tan_half, 1e-4)
            d_cap = min(d_req, l1 * 0.38, l2 * 0.38)
            r_eff = d_cap * tan_half
            if r_eff < 6e-5:
                out.append((cx, cy))
                continue
            t1x, t1y = cx + u1x * d_cap, cy + u1y * d_cap
            t2x, t2y = cx + u2x * d_cap, cy + u2y * d_cap
            bx, by = u1x + u2x, u1y + u2y
            bl = math.hypot(bx, by)
            if bl < 1e-7:
                out.append((cx, cy))
                continue
            bx, by = bx / bl, by / bl
            c_dist = r_eff / max(math.sin(ang * 0.5), 1e-4)
            ox, oy = cx + bx * c_dist, cy + by * c_dist
            a1 = math.atan2(t1y - oy, t1x - ox)
            a2 = math.atan2(t2y - oy, t2x - ox)
            da = (a2 - a1 + math.pi) % (2.0 * math.pi) - math.pi
            for s in range(c_segs + 1):
                a = a1 + da * (s / float(c_segs))
                pt = (ox + r_eff * math.cos(a), oy + r_eff * math.sin(a))
                if not out or math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > 1e-7:
                    out.append(pt)
        if len(out) >= 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-7:
            out.pop()
    if ensure_even and len(out) >= 3 and (len(out) % 2 == 1):
        best_i = max(
            range(len(out)),
            key=lambda idx: math.hypot(
                out[(idx + 1) % len(out)][0] - out[idx][0],
                out[(idx + 1) % len(out)][1] - out[idx][1],
            ),
        )
        a = out[best_i]
        b = out[(best_i + 1) % len(out)]
        out.insert(best_i + 1, (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])))
    return out

WEAPON_SOCKET_CONTRACT: dict[str, dict[str, str]] = {
    "SOCKET_Optic": {"mount": "top_1913_rail", "axis": "+Y forward, +Z up", "description": "Primary red-dot / holographic / LPVO scope mount"},
    "SOCKET_FrontSight": {"mount": "top_1913_rail_front", "axis": "+Y forward, +Z up", "description": "Front flip-up / fixed iron sight"},
    "SOCKET_RearSight": {"mount": "top_1913_rail_rear", "axis": "+Y forward, +Z up", "description": "Rear flip-up / aperture iron sight"},
    "SOCKET_Muzzle": {"mount": "barrel_crown_thread", "axis": "+Y forward", "description": "Flash hider / muzzle brake / compensator / suppressor"},
    "SOCKET_Barrel": {"mount": "upper_trunnion", "axis": "+Y forward", "description": "Modular barrel trunnion interface"},
    "SOCKET_Handguard": {"mount": "upper_front_collar", "axis": "+Y forward", "description": "Interchangeable Standard / K-compact handguard"},
    "SOCKET_Underbarrel": {"mount": "bottom_rail_mlok", "axis": "+Y forward, -Z down", "description": "Vertical / angled foregrip / bipod / underbarrel rail"},
    "SOCKET_SideRail_L": {"mount": "left_mlok_9oclock", "axis": "-X left", "description": "Left-side laser / weapon light / sling QD"},
    "SOCKET_SideRail_R": {"mount": "right_mlok_3oclock", "axis": "+X right", "description": "Right-side laser / weapon light / pressure pad"},
    "SOCKET_Stock": {"mount": "rear_1913_or_buffer", "axis": "-Y rear", "description": "Folding / telescoping / PDW buttstock or brace"},
    "SOCKET_Magazine": {"mount": "lower_magwell", "axis": "-Z insertion", "description": "Detachable standard / extended / drum magazine"},
    "SOCKET_Grip": {"mount": "lower_grip_tang", "axis": "-Z down", "description": "Ergonomic interchangeable pistol grip"},
    "SOCKET_ChargingHandle": {"mount": "upper_charging_slot", "axis": "-Y pull", "description": "Reciprocating or non-reciprocating charging handle"},
    "SOCKET_Bolt": {"mount": "upper_ejection_port", "axis": "-Y blowback", "description": "Bolt carrier group for animated blowback / lock-back"},
    "SOCKET_Trigger": {"mount": "lower_trigger_pin", "axis": "+X pivot", "description": "Pivoting trigger shoe"},
    "SOCKET_Selector": {"mount": "lower_selector_bore", "axis": "+X pivot", "description": "Ambidextrous fire selector lever"},
}


def picatinny_lug_spans(
    y0: float,
    y1: float,
    *,
    pitch: float = 0.010,
    lug_len: float = 0.00475,
) -> list[tuple[float, float]]:
    """Return exact `(lug_y_start, lug_y_end)` intervals along `[y0, y1]` for MIL-STD-1913 lugs."""
    span = float(y1) - float(y0)
    if span <= 1e-6 or pitch <= 1e-6:
        return []
    n_lugs = max(1, int(math.floor((span + (pitch - lug_len)) / pitch)))
    total_used = (n_lugs - 1) * pitch + lug_len
    start = float(y0) + 0.5 * (span - total_used)
    out: list[tuple[float, float]] = []
    for i in range(n_lugs):
        a = start + i * pitch
        b = a + lug_len
        if b <= float(y1) + 1e-6 and a >= float(y0) - 1e-6:
            out.append((round(a, 6), round(b, 6)))
    return out


def compute_midlug_y(
    rail_y0: float,
    rail_y1: float,
    target_y: float,
    *,
    pitch: float = 0.010,
    lug_len: float = 0.00475,
    snap_to_valley: bool = True,
) -> float:
    """Snap a desired Y coordinate cleanly to the center of the nearest Picatinny slot valley (or lug).

    Prevents optic/foregrip/BUIS clamp recoil lugs from intersecting Picatinny teeth or causing
    coplanar Z-fighting at rail ends (`0.000 mm` slot alignment).
    """
    lugs = picatinny_lug_spans(rail_y0, rail_y1, pitch=pitch, lug_len=lug_len)
    if not lugs:
        return float(target_y)
    if snap_to_valley and len(lugs) >= 2:
        centers = [0.5 * (lugs[i][1] + lugs[i + 1][0]) for i in range(len(lugs) - 1)]
    else:
        centers = [0.5 * (a + b) for a, b in lugs]
    best = min(centers, key=lambda c: abs(c - float(target_y)))
    return round(float(best), 6)


def _require_blender():
    import bpy  # type: ignore
    import bmesh  # type: ignore
    from mathutils import Vector  # type: ignore

    return bpy, bmesh, Vector


def _strip_cap_quads(bm: Any, ring: list[Any], flip: bool = False) -> None:
    """Close an even-length vertex ring with clean parallel quad strips (ZERO center starburst pole!)."""
    n = len(ring)
    if n < 4:
        if n == 3:
            vs = list(reversed(ring)) if flip else list(ring)
            try:
                bm.faces.new(vs)
            except ValueError:
                pass
        return
    if n == 4:
        vs = list(reversed(ring)) if flip else list(ring)
        try:
            bm.faces.new(vs)
        except ValueError:
            pass
        return
    # Pair ring[i]..ring[i+1] against ring[n-1-i]..ring[n-2-i] (strictly quads, 0 Steiner poles!)
    half = n // 2
    for i in range(half - 1):
        a = ring[i]
        b = ring[i + 1]
        c = ring[n - 2 - i]
        d = ring[n - 1 - i]
        if len({a, b, c, d}) < 3:
            continue
        quad = [a, b, c, d] if not flip else [d, c, b, a]
        if quad[0] == quad[-1]:
            quad = quad[:-1]
        if len(set(quad)) >= 3:
            try:
                bm.faces.new(quad)
            except ValueError:
                pass
    if n % 2 == 1:
        # Close final odd apex triangle cleanly if caller gave odd ring count
        tri = [ring[half - 1], ring[half], ring[half + 1]]
        if flip:
            tri.reverse()
        if len(set(tri)) == 3:
            try:
                bm.faces.new(tri)
            except ValueError:
                pass


def _bridge_rings_quad(bm: Any, ring_a: list[Any], ring_b: list[Any], closed: bool = True) -> None:
    n = len(ring_a)
    if n != len(ring_b) or n < 2:
        raise ValueError(f"Ring length mismatch: {len(ring_a)} vs {len(ring_b)}")
    count = n if closed else (n - 1)
    for i in range(count):
        j = (i + 1) % n
        quad = [ring_a[i], ring_a[j], ring_b[j], ring_b[i]]
        if len(set(quad)) == 4:
            try:
                bm.faces.new(quad)
            except ValueError:
                pass


def add_quad_box_bm(
    bm: Any,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    *,
    bevel: float = 0.0,
    bevel_segs: int = 2,
) -> list[Any]:
    """Emit a watertight pure-quad box (defaults to `bevel_segs=2` rounded fillets when `bevel > 0`)."""
    _, bmesh, _ = _require_blender()
    x_lo, x_hi = (min(float(x0), float(x1)), max(float(x0), float(x1)))
    y_lo, y_hi = (min(float(y0), float(y1)), max(float(y0), float(y1)))
    z_lo, z_hi = (min(float(z0), float(z1)), max(float(z0), float(z1)))
    v000 = bm.verts.new((x_lo, y_lo, z_lo))
    v100 = bm.verts.new((x_hi, y_lo, z_lo))
    v110 = bm.verts.new((x_hi, y_hi, z_lo))
    v010 = bm.verts.new((x_lo, y_hi, z_lo))
    v001 = bm.verts.new((x_lo, y_lo, z_hi))
    v101 = bm.verts.new((x_hi, y_lo, z_hi))
    v111 = bm.verts.new((x_hi, y_hi, z_hi))
    v011 = bm.verts.new((x_lo, y_hi, z_hi))
    faces = [
        bm.faces.new((v000, v010, v110, v100)),
        bm.faces.new((v001, v101, v111, v011)),
        bm.faces.new((v000, v100, v101, v001)),
        bm.faces.new((v100, v110, v111, v101)),
        bm.faces.new((v110, v010, v011, v111)),
        bm.faces.new((v010, v000, v001, v011)),
    ]
    verts = [v000, v100, v110, v010, v001, v101, v111, v011]
    min_dim = min(x_hi - x_lo, y_hi - y_lo, z_hi - z_lo)
    bv = min(float(bevel), min_dim * 0.42)
    if bv > 1e-5:
        edges = list({e for f in faces for e in f.edges})
        bmesh.ops.bevel(
            bm,
            geom=edges,
            offset=bv,
            offset_type="OFFSET",
            segments=max(1, int(bevel_segs)),
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )
    return verts


def add_quad_loft_rings(
    bm: Any,
    rings_pts: Sequence[Sequence[tuple[float, float, float]]],
    *,
    cap_start: bool = True,
    cap_end: bool = True,
    closed_loop: bool = False,
    flip_caps: bool = False,
) -> list[list[Any]]:
    """Loft a 100% pure-quad manifold solid through aligned rings of equal vertex count."""
    if len(rings_pts) < 2:
        return []
    rings = [[bm.verts.new(p) for p in rp] for rp in rings_pts]
    n_r = len(rings)
    n_bridge = n_r if closed_loop else (n_r - 1)
    for i in range(n_bridge):
        _bridge_rings_quad(bm, rings[i], rings[(i + 1) % n_r], closed=True)
    if not closed_loop:
        if cap_start:
            _strip_cap_quads(bm, rings[0], flip=(not flip_caps))
        if cap_end:
            _strip_cap_quads(bm, rings[-1], flip=flip_caps)
    return rings


def add_quad_arch_loft_y(
    bm: Any,
    stations_y_scale_zoff: Sequence[tuple[float, float, float]],
    half_profile_xz: Sequence[tuple[float, float]],
    *,
    cap_start: bool = True,
    cap_end: bool = True,
    flip_caps: bool = False,
) -> list[list[Any]]:
    """Loft a bilaterally X-symmetric multi-point curved arch along `+Y` (cheek rests, contoured receivers).

    `half_profile_xz` supplies `(x >= 0, z)` points along the right (`+X`) half-contour from top to bottom
    (use `>= 8–10` points for smooth molded cheek rests instead of coarse 5-point flat trapezoids).
    Each entry in `stations_y_scale_zoff` is `(y_val, x_scale, z_offset)`.
    """
    pts_h = [(max(1e-4, abs(float(x))), float(z)) for x, z in half_profile_xz]
    if len(pts_h) < 2 or len(stations_y_scale_zoff) < 2:
        return []
    rings_pts: list[list[tuple[float, float, float]]] = []
    for yv, xs, zoff in stations_y_scale_zoff:
        yf = float(yv)
        sf = max(1e-3, float(xs))
        zf = float(zoff)
        right = [(x * sf, yf, z + zf) for x, z in pts_h]
        left = [(-x * sf, yf, z + zf) for x, z in reversed(pts_h)]
        rings_pts.append(right + left)
    return add_quad_loft_rings(bm, rings_pts, cap_start=cap_start, cap_end=cap_end, flip_caps=flip_caps)


def add_quad_beveled_strut_yz(
    bm: Any,
    path_yz: Sequence[tuple[float, float]],
    *,
    half_x: float,
    half_thick: float,
    chamfer_x: float = 0.0020,
    chamfer_t: float = 0.0020,
    corner_segs: int = 2,
    closed: bool = False,
) -> list[list[Any]]:
    """Sweep a mitered pure-quad rounded-chamfer strut along a `(y, z)` spine (A-frames, trigger guards, braces).

    Defaults to `corner_segs=2` smooth rounded corner fillets so struts never break into flat sharp facets.
    """
    _, _, Vector = _require_blender()
    n = len(path_yz)
    if n < 2:
        return []
    hx = max(1e-4, float(half_x))
    ht = max(1e-4, float(half_thick))
    cx = min(max(1e-5, float(chamfer_x)), hx * 0.48)
    ct = min(max(1e-5, float(chamfer_t)), ht * 0.48)
    c_segs = max(1, int(corner_segs))

    # Build smooth CCW cross-section in local (lx, lt) using circular corner arcs (`c_segs=1` -> crisp 45-deg chamfer!)
    local_2d: list[tuple[float, float]] = []
    corners = [
        (+(hx - cx), +(ht - ct), 0.0, math.pi * 0.5),
        (-(hx - cx), +(ht - ct), math.pi * 0.5, math.pi),
        (-(hx - cx), -(ht - ct), math.pi, math.pi * 1.5),
        (+(hx - cx), -(ht - ct), math.pi * 1.5, math.pi * 2.0),
    ]
    for ox, ot, a0, a1 in corners:
        for s in range(c_segs + 1):
            a = a0 + (a1 - a0) * (s / float(c_segs))
            local_2d.append((ox + cx * math.cos(a), ot + ct * math.sin(a)))

    rings_pts: list[list[tuple[float, float, float]]] = []
    for i in range(n):
        p = Vector((0.0, float(path_yz[i][0]), float(path_yz[i][1])))
        if closed:
            p_prev = Vector((0.0, float(path_yz[(i - 1) % n][0]), float(path_yz[(i - 1) % n][1])))
            p_next = Vector((0.0, float(path_yz[(i + 1) % n][0]), float(path_yz[(i + 1) % n][1])))
            t1 = p - p_prev
            t2 = p_next - p
            t1 = t1.normalized() if t1.length > 1e-6 else Vector((0.0, 1.0, 0.0))
            t2 = t2.normalized() if t2.length > 1e-6 else Vector((0.0, 1.0, 0.0))
            tang = t1 + t2
            tang = tang.normalized() if tang.length > 1e-6 else t1
            n1 = Vector((0.0, -t1.z, t1.y))
            n_avg = Vector((0.0, -tang.z, tang.y))
            miter_scale = min(1.8, 1.0 / max(0.45, abs(n1.dot(n_avg))))
        else:
            if i == 0:
                tang = Vector((0.0, float(path_yz[1][0] - path_yz[0][0]), float(path_yz[1][1] - path_yz[0][1])))
                miter_scale = 1.0
            elif i == n - 1:
                tang = Vector((0.0, float(path_yz[-1][0] - path_yz[-2][0]), float(path_yz[-1][1] - path_yz[-2][1])))
                miter_scale = 1.0
            else:
                t1 = Vector((0.0, float(path_yz[i][0] - path_yz[i - 1][0]), float(path_yz[i][1] - path_yz[i - 1][1])))
                t2 = Vector((0.0, float(path_yz[i + 1][0] - path_yz[i][0]), float(path_yz[i + 1][1] - path_yz[i][1])))
                t1 = t1.normalized() if t1.length > 1e-6 else Vector((0.0, 1.0, 0.0))
                t2 = t2.normalized() if t2.length > 1e-6 else Vector((0.0, 1.0, 0.0))
                tang = t1 + t2
                tang = tang.normalized() if tang.length > 1e-6 else t1
                n1 = Vector((0.0, -t1.z, t1.y))
                n_avg = Vector((0.0, -tang.z, tang.y))
                miter_scale = min(1.65, 1.0 / max(0.5, abs(n1.dot(n_avg))))
            tang = tang.normalized() if tang.length > 1e-6 else Vector((0.0, 1.0, 0.0))

        nv = Vector((0.0, -tang.z, tang.y)) * miter_scale
        ring = []
        for lx, lt in local_2d:
            wp = p + nv * lt + Vector((lx, 0.0, 0.0))
            ring.append((wp.x, wp.y, wp.z))
        rings_pts.append(ring)

    return add_quad_loft_rings(bm, rings_pts, cap_start=not closed, cap_end=not closed, closed_loop=closed)


def add_quad_revolve_axis(
    bm: Any,
    profile_ar: Sequence[tuple[float, float]],
    *,
    axis: str = "Y",
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    segs: int = 24,
    cap_start: bool = True,
    cap_end: bool = True,
    hollow_bore_r: float | None = None,
    closed_profile: bool = False,
) -> list[list[Any]]:
    """Pure-quad surface of revolution around `"X"`, `"Y"`, or `"Z"` (conical adapters, turrets, pins, barrels).

    Supports closed hollow toroidal profiles (`closed_profile=True` or `hollow_bore_r`) with ZERO Steiner poles.
    """
    n_seg = max(8, int(segs) + (int(segs) % 2))
    ax = str(axis).strip().upper()
    if ax not in ("X", "Y", "Z"):
        raise ValueError(f"axis must be 'X', 'Y', or 'Z'; got {axis!r}")
    pts = [(float(a), max(1e-5, float(r))) for a, r in profile_ar]
    if len(pts) < 2:
        return []
    is_closed = bool(closed_profile)
    if hollow_bore_r is not None and float(hollow_bore_r) > 1e-5 and not is_closed:
        br = float(hollow_bore_r)
        raw = pts + [(pts[-1][0], br), (pts[0][0], br)]
        dedup: list[tuple[float, float]] = []
        for p in raw:
            if not dedup or math.hypot(p[0] - dedup[-1][0], p[1] - dedup[-1][1]) > 1e-5:
                dedup.append(p)
        if len(dedup) >= 2 and math.hypot(dedup[0][0] - dedup[-1][0], dedup[0][1] - dedup[-1][1]) <= 1e-5:
            dedup.pop()
        pts = dedup
        is_closed = True

    cx, cy, cz = (float(center[0]), float(center[1]), float(center[2]))
    rings_pts: list[list[tuple[float, float, float]]] = []
    for av, rv in pts:
        ring: list[tuple[float, float, float]] = []
        for k in range(n_seg):
            ang = 2.0 * math.pi * k / float(n_seg)
            ca, sa = rv * math.cos(ang), rv * math.sin(ang)
            if ax == "Y":
                ring.append((cx + ca, av, cz + sa))
            elif ax == "X":
                ring.append((av, cy + ca, cz + sa))
            else:
                ring.append((cx + ca, cy + sa, av))
        rings_pts.append(ring)
    return add_quad_loft_rings(
        bm,
        rings_pts,
        cap_start=(cap_start and not is_closed),
        cap_end=(cap_end and not is_closed),
        closed_loop=is_closed,
    )


def add_quad_cup_revolve(
    bm: Any,
    center: tuple[float, float, float],
    axis_u: tuple[float, float, float],
    axis_v: tuple[float, float, float],
    axis_n: tuple[float, float, float],
    profile_rd: Sequence[tuple[float, float]],
    *,
    segs: int = 24,
    oval_v_scale: float = 1.0,
    closed_profile: bool = False,
) -> list[list[Any]]:
    """Build a watertight tilted pure-quad revolved cup/dome (open flip-up optic lens covers, sling sockets).

    `profile_rd` is a sequence of `(radius, depth_along_axis_n)` stations tracing outer dome -> rim -> inner concave dish.
    Eliminates flat 4-station puck caps and non-manifold open rims.
    """
    _, _, Vector = _require_blender()
    n_seg = max(8, int(segs) + (int(segs) % 2))
    if len(profile_rd) < 2:
        return []
    c = Vector(center)
    eu = Vector(axis_u).normalized()
    ev = Vector(axis_v).normalized()
    en = Vector(axis_n).normalized()
    v_sc = float(oval_v_scale)
    rings_pts: list[list[tuple[float, float, float]]] = []
    for rad, depth in profile_rd:
        r = max(1e-5, float(rad))
        d = float(depth)
        ring = []
        for k in range(n_seg):
            ang = 2.0 * math.pi * k / float(n_seg)
            pt = c + eu * (r * math.cos(ang)) + ev * (r * v_sc * math.sin(ang)) + en * d
            ring.append((pt.x, pt.y, pt.z))
        rings_pts.append(ring)
    return add_quad_loft_rings(
        bm,
        rings_pts,
        cap_start=not closed_profile,
        cap_end=not closed_profile,
        closed_loop=closed_profile,
    )


def add_quad_buttpad_fluted(
    bm: Any,
    spine_yz: Sequence[tuple[float, float]],
    *,
    width_x: float = 0.036,
    depth_y: float = 0.015,
    n_flutes: int = 7,
    flute_depth: float = 0.0018,
    corner_r: float = 0.0045,
    corner_segs: int = 3,
) -> list[list[Any]]:
    """Build a monolithic rounded rubber buttpad with shoulder flutes lofted directly into the quad mesh.

    Eliminates sticking `segments=1` rectangular tread boxes onto curved stock buttpads!
    `spine_yz` traces the buttpad centerline from top heel to bottom toe in `(y, z)`.
    """
    if len(spine_yz) < 2:
        return []
    pts = [(float(y), float(z)) for y, z in spine_yz]
    # Cumulative arc length along spine for uniform flute spacing
    cum = [0.0]
    for i in range(1, len(pts)):
        cum.append(cum[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))
    total_len = cum[-1]
    if total_len < 1e-4:
        return []

    def _sample_spine(s: float) -> tuple[float, float, float, float]:
        sq = max(0.0, min(total_len, s))
        idx = 0
        for i in range(len(cum) - 1):
            if cum[i] <= sq <= cum[i + 1]:
                idx = i
                break
        seg_l = max(1e-7, cum[idx + 1] - cum[idx])
        u = (sq - cum[idx]) / seg_l
        y0, z0 = pts[idx]
        y1, z1 = pts[idx + 1]
        yp = y0 + u * (y1 - y0)
        zp = z0 + u * (z1 - z0)
        dy, dz = (y1 - y0) / seg_l, (z1 - z0) / seg_l
        # Outward rear (-Y) normal perpendicular to downward spine tangent (dz < 0)
        ny, nz = dz, -dy
        if ny > 0.0:
            ny, nz = -ny, -nz
        return yp, zp, ny, nz

    # Build ordered (s_norm, flute_indent_frac, x_scale, d_scale) stations: rounded top cap -> N flutes -> rounded bottom cap
    st_spec: list[tuple[float, float, float, float]] = [
        (0.000, 0.0, 0.72, 0.68),
        (0.018, 0.0, 0.90, 0.88),
        (0.045, 0.0, 0.98, 0.97),
    ]
    nf = max(1, int(n_flutes))
    s_lo, s_hi = 0.08, 0.92
    pitch = (s_hi - s_lo) / float(nf)
    for k in range(nf):
        s_a = s_lo + k * pitch
        st_spec.append((s_a + pitch * 0.12, 0.0, 1.00, 1.00))
        st_spec.append((s_a + pitch * 0.36, 1.0, 0.985, 1.00))
        st_spec.append((s_a + pitch * 0.64, 1.0, 0.985, 1.00))
        st_spec.append((s_a + pitch * 0.88, 0.0, 1.00, 1.00))
    st_spec.extend([
        (0.955, 0.0, 0.96, 0.96),
        (0.982, 0.0, 0.86, 0.86),
        (1.000, 0.0, 0.68, 0.65),
    ])

    half_d = float(depth_y) * 0.5
    rings_pts: list[list[tuple[float, float, float]]] = []
    for s_norm, grv, x_sc, d_sc in st_spec:
        yp, zp, ny, nz = _sample_spine(s_norm * total_len)
        wx = float(width_x) * x_sc
        dy = float(depth_y) * d_sc
        sec = rounded_rect_ring_2d(0.0, 0.0, wx, dy, corner_r * min(x_sc, d_sc), corner_segs=corner_segs)
        ring: list[tuple[float, float, float]] = []
        for lx, lt in sec:
            # lt > 0 points along rear normal (ny, nz) toward shooter shoulder; indent smoothly inside flute troughs!
            lt_eff = lt
            if grv > 0.0 and lt > 0.0:
                rear_w = min(1.0, lt / max(1e-5, half_d * d_sc)) ** 1.35
                lt_eff = lt - float(flute_depth) * grv * rear_w
            ring.append((lx, yp + ny * lt_eff, zp + nz * lt_eff))
        rings_pts.append(ring)

    return add_quad_loft_rings(bm, rings_pts, cap_start=True, cap_end=True)


def add_quad_picatinny_rail_y(
    bm: Any,
    y0: float,
    y1: float,
    z_base: float,
    *,
    pitch: float = 0.010,
    lug_len: float = 0.00475,
    w_neck: float = 0.0156,
    w_top: float = 0.0212,
    h_neck: float = 0.0022,
    h_total: float = 0.0056,
    upside_down: bool = False,
) -> list[tuple[float, float]]:
    """Build a 100% pure-quad MIL-STD-1913 Picatinny rail along +Y (top or inverted bottom rail).

    Returns the list of `(lug_y0, lug_y1)` spans so clamps/attachments can phase-lock cleanly.
    """
    sgn = -1.0 if upside_down else 1.0
    z_mid = z_base + sgn * h_neck
    z_peak = z_base + sgn * (h_neck + 0.5 * (h_total - h_neck))
    z_top = z_base + sgn * h_total
    hw_n = 0.5 * w_neck
    hw_t = 0.5 * w_top
    hw_cap = 0.5 * (w_top - 0.0024)

    # Continuous dovetail base spine (pure quad loft)
    def _rail_ring(y_val: float, with_lug: bool) -> list[Any]:
        if with_lug:
            pts = [
                (-hw_n, y_val, z_base),
                (hw_n, y_val, z_base),
                (hw_n, y_val, z_mid),
                (hw_t, y_val, z_peak),
                (hw_cap, y_val, z_top),
                (-hw_cap, y_val, z_top),
                (-hw_t, y_val, z_peak),
                (-hw_n, y_val, z_mid),
            ]
        else:
            pts = [
                (-hw_n, y_val, z_base),
                (hw_n, y_val, z_base),
                (hw_n, y_val, z_mid),
                (hw_n, y_val, z_mid + sgn * 0.0005),
                (-hw_n, y_val, z_mid + sgn * 0.0005),
                (-hw_n, y_val, z_mid),
            ]
        return [bm.verts.new(p) for p in pts]

    # Spine core spanning `[y0, y1]`
    s_a = _rail_ring(y0, with_lug=False)
    s_b = _rail_ring(y1, with_lug=False)
    _bridge_rings_quad(bm, s_a, s_b, closed=True)
    _strip_cap_quads(bm, s_a, flip=not upside_down)
    _strip_cap_quads(bm, s_b, flip=upside_down)

    # Individual pure-quad dovetail lugs inset cleanly above spine (0 coplanar Z-fighting!)
    lugs = picatinny_lug_spans(y0, y1, pitch=pitch, lug_len=lug_len)
    z_lug_base = z_mid + sgn * 0.00035
    for ly0, ly1 in lugs:
        pts_a = [
            (-hw_n, ly0, z_lug_base),
            (hw_n, ly0, z_lug_base),
            (hw_t, ly0, z_peak),
            (hw_cap, ly0, z_top),
            (-hw_cap, ly0, z_top),
            (-hw_t, ly0, z_peak),
        ]
        pts_b = [(x, ly1, z) for (x, _y, z) in pts_a]
        ra = [bm.verts.new(p) for p in pts_a]
        rb = [bm.verts.new(p) for p in pts_b]
        _bridge_rings_quad(bm, ra, rb, closed=True)
        _strip_cap_quads(bm, ra, flip=not upside_down)
        _strip_cap_quads(bm, rb, flip=upside_down)
    return lugs


def add_quad_rear_1913_rail_z(
    bm: Any,
    y_face: float,
    z0: float,
    z1: float,
    *,
    pitch: float = 0.010,
    lug_len: float = 0.00475,
    w_neck: float = 0.0156,
    w_top: float = 0.0212,
    depth: float = 0.0056,
) -> list[tuple[float, float]]:
    """Build a vertical MIL-STD-1913 stock-mount rail facing `-Y` at `y = y_face`."""
    hw_n = 0.5 * w_neck
    hw_t = 0.5 * w_top
    hw_cap = 0.5 * (w_top - 0.0024)
    y_neck = y_face - depth * 0.42
    y_peak = y_face - depth * 0.72
    y_tip = y_face - depth

    # Vertical neck spine
    add_quad_box_bm(bm, -hw_n, hw_n, y_neck, y_face + 0.0005, z0, z1)

    lugs = picatinny_lug_spans(z0, z1, pitch=pitch, lug_len=lug_len)
    for lz0, lz1 in lugs:
        pts_a = [
            (-hw_n, y_neck + 0.0002, lz0),
            (hw_n, y_neck + 0.0002, lz0),
            (hw_t, y_peak, lz0),
            (hw_cap, y_tip, lz0),
            (-hw_cap, y_tip, lz0),
            (-hw_t, y_peak, lz0),
        ]
        pts_b = [(x, y, lz1) for (x, y, _z) in pts_a]
        ra = [bm.verts.new(p) for p in pts_a]
        rb = [bm.verts.new(p) for p in pts_b]
        _bridge_rings_quad(bm, ra, rb, closed=True)
        _strip_cap_quads(bm, ra, flip=True)
        _strip_cap_quads(bm, rb, flip=False)
    return lugs


def add_quad_picatinny_clamp(
    bm: Any,
    y0: float,
    y1: float,
    z_rail_top: float,
    *,
    clamp_h: float = 0.0095,
    w_outer: float = 0.0270,
    recoil_lug_y: float | None = None,
    recoil_lug_len: float = 0.0042,
    upside_down: bool = False,
    bevel: float = 0.0009,
    bevel_segs: int = 2,
) -> None:
    """Build a watertight pure-quad Picatinny rail clamp base with smooth fillets & optional recoil cross-lug."""
    sgn = -1.0 if upside_down else 1.0
    z_a = z_rail_top - sgn * 0.0032
    z_b = z_rail_top + sgn * clamp_h
    z_lo, z_hi = (min(z_a, z_b), max(z_a, z_b))
    hw = 0.5 * w_outer
    add_quad_box_bm(bm, -hw, hw, y0, y1, z_lo, z_hi, bevel=bevel, bevel_segs=bevel_segs)
    if recoil_lug_y is not None:
        hl = 0.5 * recoil_lug_len
        z_la = z_rail_top - sgn * 0.0046
        z_lb = z_rail_top - sgn * 0.0012
        add_quad_box_bm(bm, -0.0076, 0.0076, recoil_lug_y - hl, recoil_lug_y + hl, min(z_la, z_lb), max(z_la, z_lb))


def add_quad_revolve_y(
    bm: Any,
    profile_yr: Sequence[tuple[float, float]],
    *,
    segs: int = 24,
    x_center: float = 0.0,
    z_center: float = 0.0,
    cap_front: bool = False,
    cap_rear: bool = False,
    bore_r: float | None = None,
    bore_depth_front: float = 0.035,
) -> None:
    """Build a smooth pure-quad surface of revolution around the `+Y` bore axis.

    Uses even `segs` + concentric strip-grid end caps or hollow bore-through returns so there are
    ZERO center starburst poles (`valence >= 9`) and ZERO pinched needle triangles!
    """
    n_seg = max(8, int(segs) + (int(segs) % 2))
    pts = [(float(y), max(1e-5, float(r))) for y, r in profile_yr]
    if len(pts) < 2:
        return

    # Optional hollow recessed muzzle bore along the front end
    full_profile = list(pts)
    if bore_r is not None and bore_r > 1e-4 and bore_r < full_profile[-1][1] - 0.0004:
        y_tip = full_profile[-1][0]
        y_back = max(full_profile[0][0] + 0.002, y_tip - float(bore_depth_front))
        full_profile.append((y_tip, float(bore_r)))
        full_profile.append((y_back, float(bore_r)))
        cap_front = True

    rings: list[list[Any]] = []
    for y_val, rad in full_profile:
        ring = []
        for k in range(n_seg):
            ang = 2.0 * math.pi * k / float(n_seg)
            vx = x_center + rad * math.cos(ang)
            vz = z_center + rad * math.sin(ang)
            ring.append(bm.verts.new((vx, y_val, vz)))
        rings.append(ring)

    for r_a, r_b in zip(rings[:-1], rings[1:]):
        _bridge_rings_quad(bm, r_a, r_b, closed=True)

    if cap_rear:
        _strip_cap_quads(bm, rings[0], flip=True)
    if cap_front:
        _strip_cap_quads(bm, rings[-1], flip=False)


def add_quad_curved_magazine(
    bm: Any,
    stations: Sequence[tuple[float, float, float, float]],
    *,
    x_half: float = 0.0112,
    corner_bevel: float = 0.0022,
    cap_top: bool = True,
    cap_bottom: bool = True,
) -> None:
    """Loft a 100% pure-quad curved box magazine from `(y_rear, y_front, z_rear, z_front)` stations.

    Zero center poles on top/bottom floorplate caps (`_strip_cap_quads`).
    """
    if len(stations) < 2:
        return
    cb = min(float(corner_bevel), float(x_half) * 0.45)
    rings: list[list[Any]] = []
    for y_r, y_f, z_r, z_f in stations:
        dy = float(y_f) - float(y_r)
        dz = float(z_f) - float(z_r)
        seg_len = max(math.hypot(dy, dz), 1e-5)
        uy, uz = dy / seg_len, dz / seg_len
        t = min(cb, seg_len * 0.25)
        # 8-point chamfered rectangle around magazine body (even count -> clean strip caps!)
        pts = [
            (-x_half + cb, y_r, z_r),
            (x_half - cb, y_r, z_r),
            (x_half, y_r + uy * t, z_r + uz * t),
            (x_half, y_f - uy * t, z_f - uz * t),
            (x_half - cb, y_f, z_f),
            (-x_half + cb, y_f, z_f),
            (-x_half, y_f - uy * t, z_f - uz * t),
            (-x_half, y_r + uy * t, z_r + uz * t),
        ]
        rings.append([bm.verts.new(p) for p in pts])

    for r_a, r_b in zip(rings[:-1], rings[1:]):
        _bridge_rings_quad(bm, r_a, r_b, closed=True)
    if cap_top:
        _strip_cap_quads(bm, rings[0], flip=False)
    if cap_bottom:
        _strip_cap_quads(bm, rings[-1], flip=True)


def add_quad_ergonomic_grip(
    bm: Any,
    rings_spec: Sequence[tuple[float, float, float, float, float]],
    *,
    segs: int = 24,
    superellipse_p: float = 2.0,
    front_pinch: float = 1.0,
    rear_swell: float = 1.0,
    cap_top: bool = True,
    cap_bottom: bool = True,
) -> None:
    """Loft a smooth pure-quad ergonomic pistol grip or vertical foregrip from elliptical/superellipse stations.

    Defaults to `superellipse_p=2.0` (`segs=24`) for true rounded anatomical curvature (avoiding boxy
    `p=2.6` squircle flanks). Each station in `rings_spec` is
    `(y_center, z_level, half_width_x, half_depth_y, pitch_rad)`.
    Produces 100% aligned quad rings + concentric strip caps (ZERO Delaunay spiderwebs!).
    """
    n_seg = max(8, int(segs) + (int(segs) % 2))
    p_exp = max(1.5, float(superellipse_p))
    inv_p = 2.0 / p_exp
    fp = float(front_pinch)
    rs = float(rear_swell)

    rings: list[list[Any]] = []
    for yc, zc, hx, hy, pitch in rings_spec:
        cp = math.cos(float(pitch))
        sp = math.sin(float(pitch))
        ring = []
        for k in range(n_seg):
            ang = 2.0 * math.pi * k / float(n_seg)
            ca, sa = math.cos(ang), math.sin(ang)
            sx = math.copysign(abs(ca) ** inv_p, ca)
            sy = math.copysign(abs(sa) ** inv_p, sa)
            t_y = 0.5 * (1.0 + sy)
            w_scale = rs + (fp - rs) * t_y
            lx = sx * float(hx) * w_scale
            ly = sy * float(hy)
            wy = float(yc) + ly * cp
            wz = float(zc) + ly * sp
            ring.append(bm.verts.new((lx, wy, wz)))
        rings.append(ring)

    for r_a, r_b in zip(rings[:-1], rings[1:]):
        _bridge_rings_quad(bm, r_a, r_b, closed=True)
    if cap_top:
        _strip_cap_quads(bm, rings[0], flip=False)
    if cap_bottom:
        _strip_cap_quads(bm, rings[-1], flip=True)


def add_perforated_octagonal_handguard(
    bm: Any,
    y0: float,
    y1: float,
    z_center: float,
    *,
    w_half: float = 0.0205,
    h_half: float = 0.0235,
    chamfer: float = 0.0085,
    lower_chamfer: float | None = None,
    wall_t: float = 0.0032,
    n_slots: int = 4,
    slot_len: float = 0.024,
    slot_countersink: float = 0.0,
    front_chin_cutback: float = 0.0,
) -> None:
    """Build a watertight pure-quad monolithic octagonal handguard with real M-LOK side slots & optional 45-deg chin bevel.

    Supports asymmetric upper (`chamfer`) vs lower (`lower_chamfer`) bevels AND optional `slot_countersink`
    45-deg beveled slot lips (ZERO Booleans!).
    """
    y0_f, y1_f = float(y0), float(y1)
    span = y1_f - y0_f
    if span <= 0.01:
        return
    ch_lo_req = float(chamfer) if lower_chamfer is None else float(lower_chamfer)
    cs_req = max(0.0, min(float(slot_countersink), float(wall_t) * 0.55))

    def _oct_ring(
        y_top: float,
        y_bot: float,
        r_inset: float = 0.0,
        cs_active: bool = False,
    ) -> list[tuple[float, float, float]]:
        wh = max(0.004, w_half - r_inset)
        hh = max(0.004, h_half - r_inset)
        ch_hi = min(float(chamfer), wh * 0.72, hh * 0.72)
        ch_lo = min(ch_lo_req, wh * 0.78, hh * 0.78)
        if cs_req <= 1e-5:
            # Classic 8-vertex CCW octagon around +Y
            return [
                (-wh + ch_hi, y_top, z_center + hh),
                (wh - ch_hi, y_top, z_center + hh),
                (wh, y_top, z_center + hh - ch_hi),
                (wh, y_bot, z_center - hh + ch_lo),
                (wh - ch_lo, y_bot, z_center - hh),
                (-wh + ch_lo, y_bot, z_center - hh),
                (-wh, y_bot, z_center - hh + ch_lo),
                (-wh, y_top, z_center + hh - ch_hi),
            ]
        # 12-vertex ring with 45-deg countersunk bevel shoulders above & below left/right slot flats!
        z_hi_flat = z_center + hh - ch_hi
        z_lo_flat = z_center - hh + ch_lo
        z_mid = 0.5 * (z_hi_flat + z_lo_flat)
        slot_hh = max(0.0020, 0.5 * (z_hi_flat - z_lo_flat) - cs_req)
        w_slot = wh - (cs_req if (cs_active and r_inset == 0.0) else 0.0)
        return [
            (-wh + ch_hi, y_top, z_center + hh),       # 0
            (wh - ch_hi, y_top, z_center + hh),        # 1
            (wh, y_top, z_hi_flat),                    # 2: right upper shoulder
            (w_slot, y_top, z_mid + slot_hh),          # 3: right slot upper lip
            (w_slot, y_bot, z_mid - slot_hh),          # 4: right slot lower lip
            (wh, y_bot, z_lo_flat),                    # 5: right lower shoulder
            (wh - ch_lo, y_bot, z_center - hh),        # 6
            (-wh + ch_lo, y_bot, z_center - hh),       # 7
            (-wh, y_bot, z_lo_flat),                   # 8: left lower shoulder
            (-w_slot, y_bot, z_mid - slot_hh),         # 9: left slot lower lip
            (-w_slot, y_top, z_mid + slot_hh),         # 10: left slot upper lip
            (-wh, y_top, z_hi_flat),                   # 11: left upper shoulder
        ]

    # Build Y stations along handguard incorporating slot bays and rear/front collars
    cutback = max(0.0, min(float(front_chin_cutback), span * 0.35))
    usable_y1 = y1_f - cutback - 0.012
    usable_y0 = y0_f + 0.012
    stations_y: list[tuple[float, float, bool, bool]] = []  # (y_top, y_bot, is_slot_open, cs_active)
    if n_slots > 0 and (usable_y1 - usable_y0) > n_slots * 0.008:
        eff_slot = min(float(slot_len), (usable_y1 - usable_y0) / float(n_slots) * 0.68)
        bridge_len = ((usable_y1 - usable_y0) - n_slots * eff_slot) / float(n_slots + 1)
        stations_y.append((y0_f, y0_f, False, False))
        cur = usable_y0 + bridge_len
        cs_pad = min(cs_req * 0.85, bridge_len * 0.25) if cs_req > 1e-5 else 0.0
        for _ in range(n_slots):
            if cs_pad > 1e-5:
                stations_y.append((cur - cs_pad, cur - cs_pad, False, False))
            stations_y.append((cur, cur, True, cs_req > 1e-5))
            cur += eff_slot
            stations_y.append((cur, cur, False, cs_req > 1e-5))
            if cs_pad > 1e-5:
                stations_y.append((cur + cs_pad, cur + cs_pad, False, False))
            cur += bridge_len
        stations_y.append((y1_f, y1_f - cutback, False, False))
    else:
        stations_y = [(y0_f, y0_f, False, False), (y1_f, y1_f - cutback, False, False)]

    outer_rings = [[bm.verts.new(p) for p in _oct_ring(yt, yb, 0.0, cs_a)] for yt, yb, _, cs_a in stations_y]
    inner_rings = [[bm.verts.new(p) for p in _oct_ring(yt, yb, wall_t, False)] for yt, yb, _, _ in stations_y]

    n_ring = len(outer_rings[0])
    slot_edges = {2, 6} if n_ring == 8 else {3, 9}

    for idx in range(len(stations_y) - 1):
        is_open = stations_y[idx][2]
        oa, ob = outer_rings[idx], outer_rings[idx + 1]
        ia, ib = inner_rings[idx], inner_rings[idx + 1]
        for k in range(n_ring):
            kn = (k + 1) % n_ring
            if is_open and k in slot_edges:
                bm.faces.new((oa[k], ob[k], ib[k], ia[k]))
                bm.faces.new((ob[kn], oa[kn], ia[kn], ib[kn]))
                bm.faces.new((oa[k], ia[k], ia[kn], oa[kn]))
                bm.faces.new((ob[kn], ib[kn], ib[k], ob[k]))
            else:
                bm.faces.new((oa[k], oa[kn], ob[kn], ob[k]))
                bm.faces.new((ia[kn], ia[k], ib[k], ib[kn]))

    for k in range(n_ring):
        kn = (k + 1) % n_ring
        bm.faces.new((outer_rings[0][kn], outer_rings[0][k], inner_rings[0][k], inner_rings[0][kn]))
        bm.faces.new((outer_rings[-1][k], outer_rings[-1][kn], inner_rings[-1][kn], inner_rings[-1][k]))


def finalize_quad_weapon_part(
    bm: Any,
    name: str,
    col: Any,
    mat: Any | None = None,
    *,
    sharp_deg: float | None = None,
    material_class: str | None = None,
    weighted_normal: bool = True,
    weld_dist: float = 1e-5,
    asset_set: str = "",
) -> Any:
    """Finalize a pure-quad weapon BMesh into a watertight, outward-normal, weighted-normal Blender object.

    Pass `material_class` (`"cnc_billet"`, `"forged_cast"`, `"turned_cylinder"`, `"polymer_molded"`,
    or `"rubber_pad"`) to apply calibrated crease thresholds instead of one global angle across metal & polymer.
    """
    bpy, bmesh, _ = _require_blender()
    eff_sharp_deg = resolve_sharp_deg(material_class=material_class, sharp_deg=sharp_deg, default=34.0)

    if weld_dist > 0.0:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=float(weld_dist))
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    # Enforce positive signed volume per connected closed island (zero inverted lofts!)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    visited: set[int] = set()
    for f0 in bm.faces:
        if f0.index in visited:
            continue
        island_faces = []
        stack = [f0]
        visited.add(f0.index)
        while stack:
            cf = stack.pop()
            island_faces.append(cf)
            for e in cf.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        vol6 = 0.0
        for cf in island_faces:
            vs = [v.co for v in cf.verts]
            v0 = vs[0]
            for i in range(1, len(vs) - 1):
                vol6 += float(v0.dot(vs[i].cross(vs[i + 1])))
        if vol6 < 0.0:
            bmesh.ops.reverse_faces(bm, faces=island_faces)

    bm.normal_update()
    thresh = math.radians(eff_sharp_deg)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        if len(e.link_faces) == 2:
            e.smooth = float(e.calc_face_angle(0.0)) < thresh
        else:
            e.smooth = False
    for f in bm.faces:
        if all(not e.smooth for e in f.edges):
            f.smooth = False

    me = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(me)
    bm.free()
    me.update()

    ob = bpy.data.objects.new(name, me)
    if col is not None:
        col.objects.link(ob)
    else:
        bpy.context.scene.collection.objects.link(ob)
    if mat is not None:
        me.materials.append(mat)
    if asset_set:
        ob["vf_asset_set"] = str(asset_set)
    ob["vf_quad_flow_required"] = True
    ob["vf_cad_sharp_angle_deg"] = float(eff_sharp_deg)
    if material_class:
        ob["vf_material_class"] = str(material_class).strip().lower()

    if weighted_normal:
        try:
            wn = ob.modifiers.new("VF_WeightedNormal", "WEIGHTED_NORMAL")
            wn.mode = "FACE_AREA_WITH_ANGLE"
            wn.keep_sharp = True
            wn.weight = 50
            bpy.context.view_layer.objects.active = ob
            ob.select_set(True)
            bpy.ops.object.modifier_apply(modifier=wn.name)
            ob.select_set(False)
            ob["vf_cad_weighted_normals"] = True
        except Exception:
            pass
    return ob


def spawn_weapon_socket(
    name: str,
    location: tuple[float, float, float],
    *,
    parent: Any | None = None,
    col: Any | None = None,
    rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    display_size: float = 0.025,
) -> Any:
    """Spawn a canonical Roblox/Unreal modular attachment Empty (`SOCKET_*`)."""
    bpy, _, _ = _require_blender()
    emp = bpy.data.objects.new(name, None)
    emp.empty_display_type = "ARROWS"
    emp.empty_display_size = float(display_size)
    emp.location = tuple(float(v) for v in location)
    emp.rotation_euler = tuple(float(v) for v in rotation_euler)
    emp["vf_socket"] = True
    if parent is not None:
        emp.parent = parent
    if col is not None:
        col.objects.link(emp)
    else:
        bpy.context.scene.collection.objects.link(emp)
    return emp
