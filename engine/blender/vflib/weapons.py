"""Pure-Quad Firearms & Modular Weapons Geometry Library (`vflib.weapons`).

Encodes Velum Forge v2.2 production lessons for modular firearms, submachine guns, rifles,
pistols, shotguns, optics, suppressors, and tactical attachments:
- 100% pure-quad topological construction (ZERO Booleans, ZERO Delaunay Steiner poles,
  ZERO needle slivers, ZERO smooth-shading diagonal kinks).
- Automatic mid-lug MIL-STD-1913 Picatinny slot phase alignment (`compute_midlug_y`) so
  rail clamps never suffer rail-end Z-fighting or floating air gaps.
- Perforated monolithic octagonal M-LOK handguard with optional 45-deg front chin cutback.
- Pure-quad curved box magazines and superellipse ergonomic grips with concentric strip caps.
- Smooth revolved hollow barrels, flash hiders, suppressors, and optic tubes.
- Canonical Roblox/Unreal modular attachment socket naming contract (`WEAPON_SOCKET_CONTRACT`).

Pure-Python math helpers (`WEAPON_SOCKET_CONTRACT`, `compute_midlug_y`, `picatinny_lug_spans`)
import cleanly without `bpy`; Blender geometry builders import `bpy`/`bmesh` lazily.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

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
    bevel_segs: int = 1,
) -> list[Any]:
    """Emit a watertight pure-quad box (optionally micro-beveled cleanly with zero ngons)."""
    _, bmesh, _ = _require_blender()
    v000 = bm.verts.new((x0, y0, z0))
    v100 = bm.verts.new((x1, y0, z0))
    v110 = bm.verts.new((x1, y1, z0))
    v010 = bm.verts.new((x0, y1, z0))
    v001 = bm.verts.new((x0, y0, z1))
    v101 = bm.verts.new((x1, y0, z1))
    v111 = bm.verts.new((x1, y1, z1))
    v011 = bm.verts.new((x0, y1, z1))
    faces = [
        bm.faces.new((v000, v010, v110, v100)),
        bm.faces.new((v001, v101, v111, v011)),
        bm.faces.new((v000, v100, v101, v001)),
        bm.faces.new((v100, v110, v111, v101)),
        bm.faces.new((v110, v010, v011, v111)),
        bm.faces.new((v010, v000, v001, v011)),
    ]
    verts = [v000, v100, v110, v010, v001, v101, v111, v011]
    if bevel > 1e-5:
        edges = list({e for f in faces for e in f.edges})
        bmesh.ops.bevel(
            bm,
            geom=edges,
            offset=float(bevel),
            offset_type="OFFSET",
            segments=max(1, int(bevel_segs)),
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )
    return verts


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
) -> None:
    """Build a watertight pure-quad Picatinny rail clamp base with optional recoil cross-lug."""
    sgn = -1.0 if upside_down else 1.0
    z_a = z_rail_top - sgn * 0.0032
    z_b = z_rail_top + sgn * clamp_h
    z_lo, z_hi = (min(z_a, z_b), max(z_a, z_b))
    hw = 0.5 * w_outer
    add_quad_box_bm(bm, -hw, hw, y0, y1, z_lo, z_hi, bevel=0.0008, bevel_segs=1)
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
    segs: int = 20,
    superellipse_p: float = 2.6,
    cap_top: bool = True,
    cap_bottom: bool = True,
) -> None:
    """Loft a smooth pure-quad ergonomic pistol grip or vertical foregrip from superellipse stations.

    Each station in `rings_spec` is `(y_center, z_level, half_width_x, half_depth_y, pitch_rad)`.
    Produces 100% aligned quad rings + concentric strip caps (ZERO Delaunay spiderwebs!).
    """
    n_seg = max(8, int(segs) + (int(segs) % 2))
    p_exp = max(1.5, float(superellipse_p))
    inv_p = 2.0 / p_exp

    rings: list[list[Any]] = []
    for yc, zc, hx, hy, pitch in rings_spec:
        cp = math.cos(float(pitch))
        sp = math.sin(float(pitch))
        ring = []
        for k in range(n_seg):
            ang = 2.0 * math.pi * k / float(n_seg)
            ca, sa = math.cos(ang), math.sin(ang)
            lx = math.copysign(abs(ca) ** inv_p, ca) * float(hx)
            ly = math.copysign(abs(sa) ** inv_p, sa) * float(hy)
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
    wall_t: float = 0.0032,
    n_slots: int = 4,
    slot_len: float = 0.024,
    front_chin_cutback: float = 0.0,
) -> None:
    """Build a watertight pure-quad monolithic octagonal handguard with real M-LOK side slots & optional 45-deg chin bevel.

    Constructed directly via bridged inner/outer octagons with segmented side bridges (ZERO Booleans!).
    """
    y0_f, y1_f = float(y0), float(y1)
    span = y1_f - y0_f
    if span <= 0.01:
        return

    def _oct_ring(y_top: float, y_bot: float, r_inset: float = 0.0) -> list[tuple[float, float, float]]:
        wh = max(0.004, w_half - r_inset)
        hh = max(0.004, h_half - r_inset)
        ch = min(chamfer, wh * 0.7, hh * 0.7)
        # 8 vertices CCW around +Y: top-L, top-R, side-R-hi, side-R-lo, bot-R, bot-L, side-L-lo, side-L-hi
        return [
            (-wh + ch, y_top, z_center + hh),
            (wh - ch, y_top, z_center + hh),
            (wh, y_top, z_center + hh - ch),
            (wh, y_bot, z_center - hh + ch),
            (wh - ch, y_bot, z_center - hh),
            (-wh + ch, y_bot, z_center - hh),
            (-wh, y_bot, z_center - hh + ch),
            (-wh, y_top, z_center + hh - ch),
        ]

    # Build Y stations along handguard incorporating slot bays and rear/front collars
    cutback = max(0.0, min(float(front_chin_cutback), span * 0.35))
    usable_y1 = y1_f - cutback - 0.012
    usable_y0 = y0_f + 0.012
    stations_y: list[tuple[float, float, bool]] = []  # (y_top, y_bot, is_slot_open)
    if n_slots > 0 and (usable_y1 - usable_y0) > n_slots * 0.008:
        eff_slot = min(float(slot_len), (usable_y1 - usable_y0) / float(n_slots) * 0.68)
        bridge_len = ((usable_y1 - usable_y0) - n_slots * eff_slot) / float(n_slots + 1)
        cur = y0_f
        stations_y.append((y0_f, y0_f, False))
        cur = usable_y0 + bridge_len
        for _ in range(n_slots):
            stations_y.append((cur, cur, True))
            cur += eff_slot
            stations_y.append((cur, cur, False))
            cur += bridge_len
        stations_y.append((y1_f, y1_f - cutback, False))
    else:
        stations_y = [(y0_f, y0_f, False), (y1_f, y1_f - cutback, False)]

    outer_rings = [[bm.verts.new(p) for p in _oct_ring(yt, yb, 0.0)] for yt, yb, _ in stations_y]
    inner_rings = [[bm.verts.new(p) for p in _oct_ring(yt, yb, wall_t)] for yt, yb, _ in stations_y]

    # Side-window face indices on our 8-vert octagon: right flat = edge (2->3), left flat = edge (6->7)
    slot_edges = {2, 6}

    for idx in range(len(stations_y) - 1):
        is_open = stations_y[idx][2]
        oa, ob = outer_rings[idx], outer_rings[idx + 1]
        ia, ib = inner_rings[idx], inner_rings[idx + 1]
        for k in range(8):
            kn = (k + 1) % 8
            if is_open and k in slot_edges:
                # Perforate side slot cleanly by bridging outer-to-inner around the slot perimeter!
                # Top & bottom lips of the slot window
                bm.faces.new((oa[k], ob[k], ib[k], ia[k]))
                bm.faces.new((ob[kn], oa[kn], ia[kn], ib[kn]))
                # Rear & front vertical jambs of the slot window
                bm.faces.new((oa[k], ia[k], ia[kn], oa[kn]))
                bm.faces.new((ob[kn], ib[kn], ib[k], ob[k]))
            else:
                bm.faces.new((oa[k], oa[kn], ob[kn], ob[k]))
                bm.faces.new((ia[kn], ia[k], ib[k], ib[kn]))

    # Close rear and front annular wall faces cleanly (100% pure quads!)
    for k in range(8):
        kn = (k + 1) % 8
        bm.faces.new((outer_rings[0][kn], outer_rings[0][k], inner_rings[0][k], inner_rings[0][kn]))
        bm.faces.new((outer_rings[-1][k], outer_rings[-1][kn], inner_rings[-1][kn], inner_rings[-1][k]))


def finalize_quad_weapon_part(
    bm: Any,
    name: str,
    col: Any,
    mat: Any | None = None,
    *,
    sharp_deg: float = 34.0,
    weighted_normal: bool = True,
    weld_dist: float = 1e-5,
    asset_set: str = "",
) -> Any:
    """Finalize a pure-quad weapon BMesh into a watertight, outward-normal, weighted-normal Blender object."""
    bpy, bmesh, _ = _require_blender()
    if weld_dist > 0.0:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=float(weld_dist))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)

    me = bpy.data.meshes.new(f"{name}_Mesh")
    bm.to_mesh(me)
    bm.free()

    # Smooth shade faces and mark sharp creases above `sharp_deg` (zero faceted stripes on curved grips/tubes!)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    if hasattr(me, "edges"):
        bm_s = bmesh.new()
        bm_s.from_mesh(me)
        bm_s.edges.ensure_lookup_table()
        thresh = math.radians(float(sharp_deg))
        for e in bm_s.edges:
            if len(e.link_faces) == 2:
                ang = e.calc_face_angle(0.0)
                e.smooth = ang < thresh
            else:
                e.smooth = False
        bm_s.to_mesh(me)
        bm_s.free()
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

    if weighted_normal:
        try:
            wn = ob.modifiers.new("VF_WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = True
            wn.weight = 50
            bpy.context.view_layer.objects.active = ob
            ob.select_set(True)
            bpy.ops.object.modifier_apply(modifier=wn.name)
            ob.select_set(False)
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
