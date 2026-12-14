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
    "cnc_billet": 28.0,       # Machined aluminum upper/handguard/Picatinny rails (crisp CNC flats + smooth 2-seg fillets!)
    "forged_cast": 33.0,      # Forged/cast lower receivers, magwells, clamps, stock adapters
    "turned_cylinder": 36.0,  # Revolved barrels, suppressors, flash hiders, optic tubes (smooth 15-22.5deg rings, crisp end-caps!)
    "polymer_molded": 37.0,   # Injection-molded grips, foregrips, stocks, flip caps (< 38deg smooth-kink limit!)
    "rubber_pad": 37.5,       # Curved/fluted rubber buttpads & cheek pads (< 38deg smooth-kink limit!)
}

# First-try anti-Z-fighting & mechanical clearance contract (meters).
# Empirically calibrated above `qa_check` `zf_eps = 1.0 mm` and `anti_eps = 0.5 mm`.
CLEARANCE_CONTRACT_M: dict[str, float] = {
    "same_facing_min_m": 0.0012,    # >= 1.2 mm co-directional outer skins/roofs/skirts/BCG
    "anti_parallel_min_m": 0.0007,  # >= 0.7 mm opposite-facing internal overlap seams
    "pocket_reveal_min_m": 0.0012,  # >= 1.2 mm perimeter reveal for recessed controls
    "pictogram_margin_m": 0.0040,   # >= 4.0 mm flat margin around Safe/Semi/Auto icons & rollmarks
    "optic_hinge_gap_m": 0.0012,    # >= 1.2 mm flip-cap hinge / rail clamp gap from tube
    "trigger_fcg_gap_m": 0.0020,    # >= 2.0 mm internal trigger / hammer / BCG wall clearance
}


def _resolve_active_detail_tier(tier_name: str | None = None) -> dict[str, Any]:
    """Read active Velum Forge Detail Tier safely in both Blender and pure-Python contexts."""
    try:
        from . import detail as _vf_detail  # type: ignore

        if tier_name is not None:
            return dict(_vf_detail.resolve_detail_tier(tier_name))
        return dict(_vf_detail.get_active_tier())
    except Exception:
        fallback = {
            "low": {"hero_segs": 8, "min_n_eff": 6},
            "standard": {"hero_segs": 16, "min_n_eff": 12},
            "high": {"hero_segs": 24, "min_n_eff": 16},
            "ultra": {"hero_segs": 32, "min_n_eff": 24},
        }
        return fallback.get(str(tier_name or "standard").strip().lower(), fallback["standard"])


def tier_segs(
    requested: int | None = None,
    *,
    tier_name: str | None = None,
    min_segs: int | None = None,
) -> int:
    """Return an even radial segment count bounded by the active Velum Forge Detail Tier.

    Prevents Iteration-1 `detail-consistency` failures from hardcoding `segs=28` on `high` tier
    (`hero_segs=24`) or too-coarse rings below `min_n_eff`.
    """
    t = _resolve_active_detail_tier(tier_name)
    hero = max(8, int(t.get("hero_segs", 16)))
    floor = max(6, int(min_segs if min_segs is not None else t.get("min_n_eff", 12)))
    if floor > hero:
        floor = hero
    val = hero if requested is None else int(requested)
    val = max(floor, min(hero, val))
    if val % 2 == 1:
        val = val + 1 if val + 1 <= hero else val - 1
    return max(6, val)


def tier_corner_segs(
    requested: int | None = None,
    *,
    tier_name: str | None = None,
) -> int:
    """Return `corner_segs` for 4-corner rounded rings (`4 * (c + 1)` verts) matched to the active tier.

    Yields exact `hero_segs` ring vertex counts (`low=1` -> 8v, `standard=3` -> 16v, `high=5` -> 24v,
    `ultra=7` -> 32v) so fluted buttpads and rounded caps always pass `min_n_eff` on Iteration 1.
    """
    t = _resolve_active_detail_tier(tier_name)
    hero = max(8, int(t.get("hero_segs", 16)))
    max_c = max(1, hero // 4 - 1)
    if requested is None:
        return max_c
    min_c = max(1, int(t.get("min_n_eff", 12)) // 4 - 1)
    if min_c > max_c:
        min_c = max_c
    return max(min_c, min(max_c, int(requested)))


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
    phase_origin_y: float | None = None,
    end_margin: float = 0.0,
) -> list[tuple[float, float]]:
    """Return exact `(lug_y_start, lug_y_end)` intervals along `[y0, y1]` for MIL-STD-1913 lugs.

    When `phase_origin_y` is supplied, lugs are placed strictly on the global lattice
    `phase_origin_y + k * pitch` clipped inside `[y0 + end_margin, y1 - end_margin]` — guaranteeing
    exact cross-seam phase-locked pitch continuity across split modular rails (e.g. Upper + Handguard)
    with ZERO gap or spacing drift!
    """
    span = float(y1) - float(y0)
    if span <= 1e-6 or pitch <= 1e-6:
        return []
    lo = float(y0) + max(0.0, float(end_margin))
    hi = float(y1) - max(0.0, float(end_margin))
    if hi - lo < float(lug_len) - 1e-6:
        return []

    if phase_origin_y is not None:
        orig = float(phase_origin_y)
        k_start = int(math.floor((lo - orig) / float(pitch))) - 1
        k_end = int(math.ceil((hi - orig) / float(pitch))) + 1
        out: list[tuple[float, float]] = []
        for k in range(k_start, k_end + 1):
            a = orig + k * float(pitch)
            b = a + float(lug_len)
            if a >= lo - 1e-6 and b <= hi + 1e-6:
                out.append((round(a, 6), round(b, 6)))
        return out

    n_lugs = max(1, int(math.floor((span + (pitch - lug_len)) / pitch)))
    total_used = (n_lugs - 1) * pitch + lug_len
    start = float(y0) + 0.5 * (span - total_used)
    out = []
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
    phase_origin_y: float | None = None,
) -> float:
    """Snap a desired Y coordinate cleanly to the center of the nearest Picatinny slot valley (or lug).

    Prevents optic/foregrip/BUIS clamp recoil lugs from intersecting Picatinny teeth or causing
    coplanar Z-fighting at rail ends (`0.000 mm` slot alignment).
    """
    lugs = picatinny_lug_spans(
        rail_y0,
        rail_y1,
        pitch=pitch,
        lug_len=lug_len,
        phase_origin_y=phase_origin_y,
    )
    if not lugs:
        return float(target_y)
    if snap_to_valley and len(lugs) >= 2:
        centers = [0.5 * (lugs[i][1] + lugs[i + 1][0]) for i in range(len(lugs) - 1)]
    else:
        centers = [0.5 * (a + b) for a, b in lugs]
    best = min(centers, key=lambda c: abs(c - float(target_y)))
    return round(float(best), 6)


def compute_split_rail_phase_origin(
    split_y: float,
    *,
    pitch: float = 0.010,
    lug_len: float = 0.00475,
) -> float:
    """Compute a global `phase_origin_y` placing `split_y` at the EXACT midpoint of a recoil-slot valley.

    Guarantees that split assemblies meeting at `split_y` (e.g. Upper Receiver -> Handguard) maintain
    an exact uninterrupted `10.000 mm` MIL-STD-1913 lug pitch across the parting seam with zero broken
    lug or gap!
    """
    half_valley = 0.5 * (float(pitch) - float(lug_len))
    first_front_lug = float(split_y) + half_valley
    k_ref = round(first_front_lug / float(pitch))
    return round(first_front_lug - k_ref * float(pitch), 6)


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
    corner_segs: int = 5,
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
    phase_origin_y: float | None = None,
    end_margin: float = 0.0,
    end_parting_chamfer: tuple[float, float] = (0.0, 0.0),
    recessed_seam_caps: tuple[float, float] = (0.0, 0.0),
) -> list[tuple[float, float]]:
    """Build a 100% pure-quad MIL-STD-1913 Picatinny rail along +Y (top or inverted bottom rail).

    Pass `phase_origin_y` (from `compute_split_rail_phase_origin`) so split Upper + Handguard rails
    maintain exact `10.000 mm` lug-to-lug continuity across the mating plane with zero drift or gap!
    Pass `recessed_seam_caps=(rc_start, rc_end)` (e.g. `(0.0018, 0.0)` on Handguard and `(0.0, 0.0018)` on Upper)
    so flush `0.0000 mm` meeting rail ends recess their internal end-caps inward -> ZERO daylight slit, ZERO B2B, ZERO ZF!
    Returns the list of `(lug_y0, lug_y1)` spans so clamps/attachments can phase-lock cleanly.
    """
    sgn = -1.0 if upside_down else 1.0
    z_mid = z_base + sgn * h_neck
    z_peak = z_base + sgn * (h_neck + 0.5 * (h_total - h_neck))
    z_top = z_base + sgn * h_total
    hw_n = 0.5 * w_neck
    hw_t = 0.5 * w_top
    hw_cap = 0.5 * (w_top - 0.0024)

    # Continuous dovetail base spine (pure quad loft with optional machined parting bevel on split ends)
    def _rail_ring(y_val: float, inset: float = 0.0) -> list[Any]:
        ins = max(0.0, min(float(inset), hw_n * 0.25, h_neck * 0.45))
        hn = hw_n - ins
        zm = z_mid - sgn * ins * 0.5
        zt_s = z_mid + sgn * (0.0005 - ins * 0.5)
        pts = [
            (-hn, y_val, z_base),
            (hn, y_val, z_base),
            (hn, y_val, zm),
            (hn, y_val, zt_s),
            (-hn, y_val, zt_s),
            (-hn, y_val, zm),
        ]
        return [bm.verts.new(p) for p in pts]

    ch_s = max(0.0, min(float(end_parting_chamfer[0]), (float(y1) - float(y0)) * 0.15))
    ch_e = max(0.0, min(float(end_parting_chamfer[1]), (float(y1) - float(y0)) * 0.15))
    spine_rings: list[list[Any]] = []
    if ch_s > 1e-5:
        spine_rings.append(_rail_ring(y0, inset=ch_s))
        spine_rings.append(_rail_ring(y0 + ch_s, inset=0.0))
    else:
        spine_rings.append(_rail_ring(y0, inset=0.0))
    if ch_e > 1e-5:
        spine_rings.append(_rail_ring(y1 - ch_e, inset=0.0))
        spine_rings.append(_rail_ring(y1, inset=ch_e))
    else:
        spine_rings.append(_rail_ring(y1, inset=0.0))

    rc_s = max(0.0, min(float(recessed_seam_caps[0]), (float(y1) - float(y0)) * 0.25))
    rc_e = max(0.0, min(float(recessed_seam_caps[1]), (float(y1) - float(y0)) * 0.25))
    for r_a, r_b in zip(spine_rings[:-1], spine_rings[1:]):
        _bridge_rings_quad(bm, r_a, r_b, closed=True)
    if rc_s > 1e-5:
        r0 = spine_rings[0]
        cx0 = sum(v.co.x for v in r0) / len(r0)
        cz0 = sum(v.co.z for v in r0) / len(r0)
        r0_in = [bm.verts.new((cx0 + (v.co.x - cx0) * 0.55, y0 + rc_s, cz0 + (v.co.z - cz0) * 0.55)) for v in r0]
        _bridge_rings_quad(bm, r0_in, r0, closed=True)
        _strip_cap_quads(bm, r0_in, flip=not upside_down)
    else:
        _strip_cap_quads(bm, spine_rings[0], flip=not upside_down)
    if rc_e > 1e-5:
        rn = spine_rings[-1]
        cxn = sum(v.co.x for v in rn) / len(rn)
        czn = sum(v.co.z for v in rn) / len(rn)
        rn_in = [bm.verts.new((cxn + (v.co.x - cxn) * 0.55, y1 - rc_e, czn + (v.co.z - czn) * 0.55)) for v in rn]
        _bridge_rings_quad(bm, rn, rn_in, closed=True)
        _strip_cap_quads(bm, rn_in, flip=upside_down)
    else:
        _strip_cap_quads(bm, spine_rings[-1], flip=upside_down)

    # Individual pure-quad dovetail lugs inset cleanly above spine (0 coplanar Z-fighting!)
    lugs = picatinny_lug_spans(
        y0,
        y1,
        pitch=pitch,
        lug_len=lug_len,
        phase_origin_y=phase_origin_y,
        end_margin=max(float(end_margin), ch_s, ch_e),
    )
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


# ---------------------------------------------------------------------------
# Pure-Quad CNC Billet Milling Primitives (ZERO Booleans, ZERO Poles, ZERO Slivers!)
# ---------------------------------------------------------------------------
def _ray_intersect_closed_poly_2d(
    origin: tuple[float, float],
    target: tuple[float, float],
    poly: Sequence[tuple[float, float]],
) -> tuple[float, float]:
    """Intersect ray `origin -> target` against closed 2D polygon `poly` (pure-Python)."""
    ox, oy = float(origin[0]), float(origin[1])
    dx, dy = float(target[0]) - ox, float(target[1]) - oy
    best_t: float | None = None
    n = len(poly)
    for i in range(n):
        ax, ay = float(poly[i][0]), float(poly[i][1])
        bx, by = float(poly[(i + 1) % n][0]), float(poly[(i + 1) % n][1])
        ex, ey = bx - ax, by - ay
        denom = dx * ey - dy * ex
        if abs(denom) < 1e-12:
            continue
        qpx, qpy = ax - ox, ay - oy
        t = (qpx * ey - qpy * ex) / denom
        u = (qpx * dy - qpy * dx) / denom
        if t > 1e-9 and -1e-6 <= u <= 1.0 + 1e-6:
            if best_t is None or t < best_t:
                best_t = t
    if best_t is None:
        return (float(target[0]), float(target[1]))
    return (ox + dx * best_t, oy + dy * best_t)


def _offset_closed_poly_2d(
    poly: Sequence[tuple[float, float]],
    delta: float,
) -> list[tuple[float, float]]:
    """Offset a star-shaped closed 2D CCW polygon radially from its centroid by `delta` (+ expand, - shrink)."""
    if abs(delta) < 1e-7 or len(poly) < 3:
        return [(float(p[0]), float(p[1])) for p in poly]
    cu = sum(float(p[0]) for p in poly) / len(poly)
    cv = sum(float(p[1]) for p in poly) / len(poly)
    out: list[tuple[float, float]] = []
    for x, y in poly:
        vx, vy = float(x) - cu, float(y) - cv
        vl = math.hypot(vx, vy)
        if vl < 1e-7:
            out.append((float(x), float(y)))
        else:
            s = max(0.15, (vl + float(delta)) / vl)
            out.append((cu + vx * s, cv + vy * s))
    return out


def _pocket_contour_2d(spec: dict[str, Any]) -> tuple[list[tuple[float, float]], tuple[float, float], tuple[float, float, float, float]]:
    """Return `(ccw_poly_uv, centroid_uv, (u_min, u_max, v_min, v_max))` for a CNC pocket spec."""
    kind = str(spec.get("kind", "rect_rounded")).strip().lower()
    c_segs = max(2, int(spec.get("corner_segs", 4)))
    if kind == "polygon":
        raw = [(float(p[0]), float(p[1])) for p in spec["pts_uv"]]
        r = float(spec.get("radius", 0.0015))
        poly = rounded_profile_ring_2d(raw, radius=r, segs_per_corner=c_segs, ensure_even=True)
    else:
        u0, u1 = sorted((float(spec["u0"]), float(spec["u1"])))
        v0, v1 = sorted((float(spec["v0"]), float(spec["v1"])))
        r = float(spec.get("radius", min(u1 - u0, v1 - v0) * 0.25))
        poly = rounded_rect_ring_2d(0.5 * (u0 + u1), 0.5 * (v0 + v1), u1 - u0, v1 - v0, r, corner_segs=c_segs)
    # Ensure strictly CCW winding in (u, v)
    area2 = 0.0
    for i in range(len(poly)):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % len(poly)]
        area2 += x0 * y1 - x1 * y0
    if area2 < 0.0:
        poly = list(reversed(poly))
    us = [p[0] for p in poly]
    vs = [p[1] for p in poly]
    umin, umax = min(us), max(us)
    vmin, vmax = min(vs), max(vs)
    cu = float(spec.get("center_u", 0.5 * (umin + umax)))
    cv = float(spec.get("center_v", 0.5 * (vmin + vmax)))
    return poly, (cu, cv), (umin, umax, vmin, vmax)


def add_quad_milled_wall_yz(
    bm: Any,
    u_bounds: tuple[float, float],
    v_bounds: tuple[float, float],
    x_out: float,
    x_in: float,
    *,
    pockets: Sequence[dict[str, Any]] = (),
    u_extra: Sequence[float] = (),
    v_extra: Sequence[float] = (),
    keep_cell_fn=None,
    emit_perimeter_caps: tuple[bool, bool, bool, bool] = (True, True, True, True),
    return_grid_axes: bool = False,
) -> tuple[list[float], list[float]] | None:
    """Build a monolithic 100% pure-quad billet wall on the YZ plane (`u=Y`, `v=Z`) with real milled CNC pockets!

    Supports arbitrary non-overlapping blind rounded pockets, trapezoidal lightening pockets, stepped-bezel
    through-cutouts (e.g. Caracal CMP 9 rounded ejection port + `2.2 mm` outer bezel!), and rounded trigger-guard
    or control recesses — with ZERO Booleans, ZERO T-junctions, ZERO Steiner poles, and ZERO slivers!

    Works symmetrically for both right (`x_out > x_in`, `+X` face) and left (`x_out < x_in`, `-X` face) walls.
    """
    u_lo, u_hi = sorted((float(u_bounds[0]), float(u_bounds[1])))
    v_lo, v_hi = sorted((float(v_bounds[0]), float(v_bounds[1])))
    xo = float(x_out)
    xi = float(x_in)
    if abs(xo - xi) < 1e-5 or (u_hi - u_lo) < 1e-4 or (v_hi - v_lo) < 1e-4:
        return
    sgn = 1.0 if xo > xi else -1.0  # +1 for +X right wall, -1 for -X left wall
    wall_t = abs(xo - xi)

    # 1. Precompute contours, bounding bays, and smooth corner-arc grid subdivisions
    raw_u: list[float] = [u_lo, u_hi] + [float(x) for x in u_extra if u_lo < float(x) < u_hi]
    raw_v: list[float] = [v_lo, v_hi] + [float(y) for y in v_extra if v_lo < float(y) < v_hi]
    prepared: list[dict[str, Any]] = []

    for spec in pockets:
        kind_l = str(spec.get("kind", "rect_rounded")).strip().lower()
        if kind_l == "chevron_band":
            ycs = sorted(float(c) for c in spec["y_centers"])
            gw = float(spec.get("groove_w", 0.0032))
            hw_g = gw * 0.5
            d_c = min(wall_t - 0.0005, max(0.0002, float(spec.get("depth", 0.0016))))
            lc_c = min(d_c * 0.35, gw * 0.22, max(0.0, float(spec.get("lip_chamfer", 0.00035))))
            kink_dy = float(spec.get("kink_dy", -0.0052))
            zb = float(spec["z_bot"])
            zk = float(spec["z_kink"])
            zt = float(spec["z_top"])
            bay = spec.get("bay")
            if bay is not None:
                bu0, bu1, bv0, bv1 = (float(bay[0]), float(bay[1]), float(bay[2]), float(bay[3]))
            else:
                bu0 = max(u_lo, min(ycs[0], ycs[0] + kink_dy) - hw_g - 0.0030)
                bu1 = min(u_hi, max(ycs[-1], ycs[-1] + kink_dy) + hw_g + 0.0030)
                bv0 = max(v_lo, zb - 0.0025)
                bv1 = min(v_hi, zt + 0.0025)
            raw_u.extend([bu0, bu1])
            for yc in ycs:
                for gu in (yc - hw_g - lc_c, yc - hw_g + lc_c, yc + hw_g - lc_c, yc + hw_g + lc_c):
                    if bu0 + 0.0003 < gu < bu1 - 0.0003:
                        raw_u.append(gu)
            for gv in (bv0, zb - lc_c, zb + lc_c * 0.5, zk, zt - lc_c * 0.5, zt + lc_c, bv1):
                if v_lo <= gv <= v_hi:
                    raw_v.append(gv)
            prepared.append(
                {
                    "spec": spec,
                    "kind": "chevron_band",
                    "bay": (bu0, bu1, bv0, bv1),
                    "through": False,
                    "depth": d_c,
                    "y_centers": ycs,
                    "groove_w": gw,
                    "lip_chamfer": lc_c,
                    "kink_dy": kink_dy,
                    "z_bot": zb,
                    "z_kink": zk,
                    "z_top": zt,
                }
            )
            continue

        poly, (cu, cv), (p_u0, p_u1, p_v0, p_v1) = _pocket_contour_2d(spec)
        bezel = spec.get("bezel_step")
        exp_m = float(bezel[0]) if bezel else 0.0
        eff_u0, eff_u1 = p_u0 - exp_m, p_u1 + exp_m
        eff_v0, eff_v1 = p_v0 - exp_m, p_v1 + exp_m
        margin = float(spec.get("bay_margin", 0.0014))
        bay = spec.get("bay")
        if bay is not None:
            bu0, bu1, bv0, bv1 = (float(bay[0]), float(bay[1]), float(bay[2]), float(bay[3]))
        else:
            bu0 = max(u_lo, eff_u0 - margin)
            bu1 = min(u_hi, eff_u1 + margin)
            bv0 = max(v_lo, eff_v0 - margin)
            bv1 = min(v_hi, eff_v1 + margin)
        # Ensure bay strictly contains outer contour (even if clamped close to wall edge)
        bu0 = max(u_lo, min(bu0, eff_u0 - 0.0004))
        bu1 = min(u_hi, max(bu1, eff_u1 + 0.0004))
        bv0 = max(v_lo, min(bv0, eff_v0 - 0.0004))
        bv1 = min(v_hi, max(bv1, eff_v1 + 0.0004))
        if bu1 - bu0 < 0.001 or bv1 - bv0 < 0.001:
            continue

        r_hint = float(spec.get("radius", min(p_u1 - p_u0, p_v1 - p_v0) * 0.25))
        r_hint = max(0.0008, min(r_hint, 0.42 * (p_u1 - p_u0), 0.42 * (p_v1 - p_v0)))
        u_guides = [
            bu0,
            eff_u0 + 0.35 * r_hint,
            eff_u0 + r_hint,
            0.5 * (eff_u0 + eff_u1),
            eff_u1 - r_hint,
            eff_u1 - 0.35 * r_hint,
            bu1,
        ]
        v_guides = [
            bv0,
            eff_v0 + 0.35 * r_hint,
            eff_v0 + r_hint,
            0.5 * (eff_v0 + eff_v1),
            eff_v1 - r_hint,
            eff_v1 - 0.35 * r_hint,
            bv1,
        ]
        for gu in u_guides:
            if u_lo <= gu <= u_hi:
                raw_u.append(gu)
        for gv in v_guides:
            if v_lo <= gv <= v_hi:
                raw_v.append(gv)

        bezel_poly = _offset_closed_poly_2d(poly, exp_m) if exp_m > 1e-5 else None
        prepared.append(
            {
                "spec": spec,
                "poly": poly,
                "bezel_poly": bezel_poly,
                "centroid": (cu, cv),
                "bay": (bu0, bu1, bv0, bv1),
                "through": bool(spec.get("through", False)),
                "depth": min(wall_t - 0.0004, max(0.0002, float(spec.get("depth", 0.0014)))),
                "bezel_step": bezel,
                "lip_chamfer": spec.get("lip_chamfer", (0.00035, 0.00035)),
            }
        )

    def _merge_sorted(vals: list[float], tol: float = 0.00018) -> list[float]:
        s = sorted(vals)
        out_m = [s[0]]
        for x in s[1:]:
            if x - out_m[-1] >= tol:
                out_m.append(x)
            else:
                # Keep exact end boundary if close
                if abs(x - s[-1]) < 1e-7:
                    out_m[-1] = x
        return out_m

    us = _merge_sorted(raw_u)
    vs = _merge_sorted(raw_v)
    nu, nv = len(us) - 1, len(vs) - 1
    if nu < 1 or nv < 1:
        return

    # 2. Classify solid cells & map each pocket to exact grid index rectangle [ia..ib] x [ja..jb]
    solid = [[True] * nv for _ in range(nu)]
    if keep_cell_fn is not None:
        for iu in range(nu):
            uc = 0.5 * (us[iu] + us[iu + 1])
            for iv in range(nv):
                vc = 0.5 * (vs[iv] + vs[iv + 1])
                solid[iu][iv] = bool(keep_cell_fn(uc, vc))

    def _nearest_idx(arr: list[float], val: float) -> int:
        return min(range(len(arr)), key=lambda idx: abs(arr[idx] - val))

    pocket_cell_owner: list[list[int]] = [[-1] * nv for _ in range(nu)]
    active_pockets: list[dict[str, Any]] = []
    for p_info in prepared:
        bu0, bu1, bv0, bv1 = p_info["bay"]
        ia = _nearest_idx(us, bu0)
        ib = _nearest_idx(us, bu1)
        ja = _nearest_idx(vs, bv0)
        jb = _nearest_idx(vs, bv1)
        if ib <= ia or jb <= ja:
            continue
        # Verify bay cells are solid and unclaimed
        ok = True
        for iu in range(ia, ib):
            for iv in range(ja, jb):
                if not solid[iu][iv] or pocket_cell_owner[iu][iv] != -1:
                    ok = False
                    break
            if not ok:
                break
        if not ok:
            continue
        pid = len(active_pockets)
        for iu in range(ia, ib):
            for iv in range(ja, jb):
                pocket_cell_owner[iu][iv] = pid
        p_info["idx_rect"] = (ia, ib, ja, jb)
        active_pockets.append(p_info)

    # 3. Vertex cache for flat outer (layer=1 -> xo) and inner (layer=0 -> xi) surfaces
    v_cache: dict[tuple[int, int, int], Any] = {}

    def _gv(iu: int, iv: int, layer: int):
        key = (iu, iv, layer)
        v = v_cache.get(key)
        if v is None:
            v = bm.verts.new((xo if layer == 1 else xi, us[iu], vs[iv]))
            v_cache[key] = v
        return v

    def _add_face(verts: list[Any]) -> None:
        if len(set(verts)) < 3:
            return
        try:
            bm.faces.new(verts)
        except ValueError:
            pass

    def _emit_quad_oriented(v0, v1, v2, v3, outward_plus_x: bool) -> None:
        if outward_plus_x:
            _add_face([v0, v1, v2, v3])
        else:
            _add_face([v3, v2, v1, v0])

    # 4. Emit flat grid cells & perimeter boundary walls
    for iu in range(nu):
        for iv in range(nv):
            if not solid[iu][iv]:
                continue
            pid = pocket_cell_owner[iu][iv]
            is_through = (pid >= 0 and active_pockets[pid]["through"])
            # Outer face (skip inside any pocket bay — pocket bridge emits it cleanly!)
            if pid < 0:
                _emit_quad_oriented(
                    _gv(iu, iv, 1), _gv(iu + 1, iv, 1), _gv(iu + 1, iv + 1, 1), _gv(iu, iv + 1, 1),
                    outward_plus_x=(sgn > 0),
                )
            # Inner face (skip ONLY inside through-cutout bays — blind pockets keep solid back wall!)
            if not is_through:
                _emit_quad_oriented(
                    _gv(iu, iv, 0), _gv(iu + 1, iv, 0), _gv(iu + 1, iv + 1, 0), _gv(iu, iv + 1, 0),
                    outward_plus_x=(sgn < 0),
                )
            cap_ny, cap_py, cap_nz, cap_pz = emit_perimeter_caps
            # Perimeter side walls along boundaries between solid and empty cells
            if (iu == 0 and cap_ny) or (iu > 0 and not solid[iu - 1][iv]):
                # -Y facing wall
                verts = [_gv(iu, iv, 0), _gv(iu, iv, 1), _gv(iu, iv + 1, 1), _gv(iu, iv + 1, 0)]
                _add_face(verts if sgn > 0 else list(reversed(verts)))
            if (iu == nu - 1 and cap_py) or (iu < nu - 1 and not solid[iu + 1][iv]):
                # +Y facing wall
                verts = [_gv(iu + 1, iv, 1), _gv(iu + 1, iv, 0), _gv(iu + 1, iv + 1, 0), _gv(iu + 1, iv + 1, 1)]
                _add_face(verts if sgn > 0 else list(reversed(verts)))
            if (iv == 0 and cap_nz) or (iv > 0 and not solid[iu][iv - 1]):
                # -Z facing wall
                verts = [_gv(iu, iv, 1), _gv(iu, iv, 0), _gv(iu + 1, iv, 0), _gv(iu + 1, iv, 1)]
                _add_face(verts if sgn > 0 else list(reversed(verts)))
            if (iv == nv - 1 and cap_pz) or (iv < nv - 1 and not solid[iu][iv + 1]):
                # +Z facing wall
                verts = [_gv(iu, iv + 1, 0), _gv(iu, iv + 1, 1), _gv(iu + 1, iv + 1, 1), _gv(iu + 1, iv + 1, 0)]
                _add_face(verts if sgn > 0 else list(reversed(verts)))

    # 5. Emit each pure-quad milled CNC pocket or stepped-bezel through-cutout!
    def _bridge_uv_rings(r_outer: list[Any], r_inner: list[Any], *, flip_normal: bool = False) -> None:
        m = len(r_outer)
        for k in range(m):
            kn = (k + 1) % m
            q = [r_outer[k], r_outer[kn], r_inner[kn], r_inner[k]]
            _add_face(list(reversed(q)) if flip_normal else q)

    def _emit_planar_quad(v0, v1, v2, v3, *, flip: bool = False) -> None:
        """Emit a quad if planar (`tri_dot >= 0.88`), else split cleanly into 2 planar triangles (0 twisted quads!)."""
        vs = [v3, v2, v1, v0] if flip else [v0, v1, v2, v3]
        if len(set(vs)) < 3:
            return
        if len(set(vs)) == 3:
            _add_face(list(dict.fromkeys(vs)))
            return
        p0, p1, p2, p3 = vs[0].co, vs[1].co, vs[2].co, vs[3].co
        n1 = (p1 - p0).cross(p2 - p0)
        n2 = (p2 - p0).cross(p3 - p0)
        if n1.length > 1e-12 and n2.length > 1e-12 and n1.normalized().dot(n2.normalized()) >= 0.88:
            _add_face(vs)
        else:
            _add_face([vs[0], vs[1], vs[2]])
            _add_face([vs[0], vs[2], vs[3]])

    for p_info in active_pockets:
        ia, ib, ja, jb = p_info["idx_rect"]
        flip_dir = (sgn < 0)
        if p_info.get("kind") == "chevron_band":
            # Emit monolithic recessed angled chevron grooves seamlessly inside grid bay [ia..ib] x [ja..jb]!
            ycs = p_info["y_centers"]
            hw_g = p_info["groove_w"] * 0.5
            lc_c = p_info["lip_chamfer"]
            d_c = p_info["depth"]
            kink_dy = p_info["kink_dy"]
            zb, zk, zt = p_info["z_bot"], p_info["z_kink"], p_info["z_top"]
            u_min_b, u_max_b = us[ia], us[ib]

            def _groove_frac(uy: float) -> float:
                best = 0.0
                for yc in ycs:
                    dist = abs(uy - yc)
                    if dist <= hw_g - lc_c:
                        return 1.0
                    if dist < hw_g + lc_c:
                        f = (hw_g + lc_c - dist) / max(1e-7, 2.0 * lc_c)
                        if f > best:
                            best = f
                return best

            def _rec_and_kink(zv: float) -> tuple[float, float]:
                if zv <= zb - lc_c:
                    return 0.0, 0.0
                if zv < zb + lc_c * 0.5:
                    t = (zv - (zb - lc_c)) / max(1e-7, 1.5 * lc_c)
                    return max(0.0, min(1.0, t)), 0.0
                if zv <= zk:
                    return 1.0, 0.0
                if zv <= zt - lc_c * 0.5:
                    kt = (zv - zk) / max(1e-7, (zt - lc_c * 0.5) - zk)
                    return 1.0, max(0.0, min(1.0, kt))
                if zv < zt + lc_c:
                    t = 1.0 - (zv - (zt - lc_c * 0.5)) / max(1e-7, 1.5 * lc_c)
                    return max(0.0, min(1.0, t)), 1.0
                return 0.0, 1.0

            chev_v: dict[tuple[int, int], Any] = {}
            for iu in range(ia, ib + 1):
                for iv in range(ja, jb + 1):
                    if iu in (ia, ib) or iv in (ja, jb):
                        chev_v[(iu, iv)] = _gv(iu, iv, 1)
                    else:
                        uy = us[iu]
                        zv = vs[iv]
                        gf = _groove_frac(uy)
                        rs, ks = _rec_and_kink(zv)
                        py = max(u_min_b + 0.0004, min(u_max_b - 0.0004, uy + kink_dy * ks))
                        px = xo - sgn * (d_c * gf * rs)
                        chev_v[(iu, iv)] = bm.verts.new((px, py, zv))
            for iu in range(ia, ib):
                for iv in range(ja, jb):
                    _emit_planar_quad(
                        chev_v[(iu, iv)],
                        chev_v[(iu + 1, iv)],
                        chev_v[(iu + 1, iv + 1)],
                        chev_v[(iu, iv + 1)],
                        flip=flip_dir,
                    )
            continue

        # Collect bay perimeter vertices in strict CCW order in (u, v)
        bay_coords: list[tuple[int, int]] = []
        for iu in range(ia, ib):
            bay_coords.append((iu, ja))
        for iv in range(ja, jb):
            bay_coords.append((ib, iv))
        for iu in range(ib, ia, -1):
            bay_coords.append((iu, jb))
        for iv in range(jb, ja, -1):
            bay_coords.append((ia, iv))

        bay_outer = [_gv(iu, iv, 1) for iu, iv in bay_coords]
        bay_uv = [(us[iu], vs[iv]) for iu, iv in bay_coords]
        centroid = p_info["centroid"]
        poly = p_info["poly"]
        bezel = p_info["bezel_step"]
        bezel_poly = p_info["bezel_poly"]

        # Ray-project every bay perimeter vertex cleanly onto inner contour (and optional bezel outer contour)
        proj_inner_uv = [_ray_intersect_closed_poly_2d(centroid, pt, poly) for pt in bay_uv]

        if p_info["through"]:
            bay_inner = [_gv(iu, iv, 0) for iu, iv in bay_coords]
            if bezel and bezel_poly is not None:
                bz_depth = min(wall_t * 0.65, max(0.0003, float(bezel[1])))
                proj_bz_uv = [_ray_intersect_closed_poly_2d(centroid, pt, bezel_poly) for pt in bay_uv]
                r_bz_out = [bm.verts.new((xo, u, v)) for u, v in proj_bz_uv]
                r_bz_in = [bm.verts.new((xo - sgn * bz_depth, u, v)) for u, v in proj_bz_uv]
                r_port_step = [bm.verts.new((xo - sgn * bz_depth, u, v)) for u, v in proj_inner_uv]
                r_port_back = [bm.verts.new((xi, u, v)) for u, v in proj_inner_uv]
                # Flat outer wall surround -> outer bezel wall -> stepped CNC bezel shelf -> inner port wall -> back surround!
                _bridge_uv_rings(bay_outer, r_bz_out, flip_normal=flip_dir)
                _bridge_uv_rings(r_bz_out, r_bz_in, flip_normal=flip_dir)
                _bridge_uv_rings(r_bz_in, r_port_step, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_step, r_port_back, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_back, bay_inner, flip_normal=flip_dir)
            else:
                r_port_front = [bm.verts.new((xo, u, v)) for u, v in proj_inner_uv]
                r_port_back = [bm.verts.new((xi, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_port_front, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_front, r_port_back, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_back, bay_inner, flip_normal=flip_dir)
        else:
            depth = p_info["depth"]
            lip = p_info["lip_chamfer"]
            lip_in = float(lip[0]) if lip else 0.0
            lip_d = min(depth * 0.45, float(lip[1])) if lip else 0.0
            if lip_in > 1e-5 and lip_d > 1e-5:
                lip_poly = _offset_closed_poly_2d(poly, lip_in)
                proj_lip_uv = [_ray_intersect_closed_poly_2d(centroid, pt, lip_poly) for pt in bay_uv]
                r_lip = [bm.verts.new((xo, u, v)) for u, v in proj_lip_uv]
                r_top = [bm.verts.new((xo - sgn * lip_d, u, v)) for u, v in proj_inner_uv]
                r_floor = [bm.verts.new((xo - sgn * depth, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_lip, flip_normal=flip_dir)
                _bridge_uv_rings(r_lip, r_top, flip_normal=flip_dir)
                _bridge_uv_rings(r_top, r_floor, flip_normal=flip_dir)
            else:
                r_top = [bm.verts.new((xo, u, v)) for u, v in proj_inner_uv]
                r_floor = [bm.verts.new((xo - sgn * depth, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_top, flip_normal=flip_dir)
                _bridge_uv_rings(r_top, r_floor, flip_normal=flip_dir)
            _strip_cap_quads(bm, r_floor, flip=flip_dir)

    if return_grid_axes:
        return (list(us), list(vs))
    return None


def add_quad_sculpted_milled_shell_y(
    bm: Any,
    y_bounds: tuple[float, float],
    *,
    upper_crown_xz: Sequence[tuple[float, float]],
    side_z_bounds: tuple[float, float],
    lower_skirt_xz: Sequence[tuple[float, float]],
    x_inner: float,
    inner_crown_xz: Sequence[tuple[float, float]] | None = None,
    left_pockets: Sequence[dict[str, Any]] = (),
    right_pockets: Sequence[dict[str, Any]] = (),
    u_extra: Sequence[float] = (),
    v_extra: Sequence[float] = (),
    close_rear: bool = True,
    close_front: bool = True,
    front_parting_chamfer: float = 0.0,
    recessed_front_cap_m: float = 0.0,
    recessed_rear_cap_m: float = 0.0,
) -> tuple[list[float], list[float]]:
    """Build ONE monolithic, watertight, 100% pure-quad sculpted continuous chamfered billet shell along +Y
    with REAL integrated CNC milled side pockets, recessed chevrons, and stepped-bezel through-cutouts!

    Solves the classic stacked-slab anti-pattern: instead of stacking disconnected roof + flat milled wall
    + lower skirt prisms (which create hard specular seam lines and Z-fighting), `upper_crown_xz`, the left/right
    milled side walls, `lower_skirt_xz`, and the hollow inner ceiling share EVERY SINGLE EDGE VERTEX along `Y`
    so `WeightedNormal` flows continuously across the entire sculpted cross-section in ONE watertight island!

    Geometry contract:
    - `upper_crown_xz`: ordered `(x >= 0, z)` right-half stations starting at top deck `(x_top, z_top)` and
      ending at the side wall's top shoulder `(hw_wall, side_z_bounds[1])`.
    - `side_z_bounds`: `(z_wall_lo, z_wall_hi)` vertical span of the CNC milled flanks at `x = ±hw_wall`.
    - `lower_skirt_xz`: ordered `(x >= 0, z)` right-half stations starting at `(hw_wall, side_z_bounds[0])`
      and ending at the lower waist bevel lip `(x_inner, z_skirt_bot)` (`z_skirt_bot <= side_z_bounds[0]`).
    - `x_inner`: half-width of the hollow internal cavity (`0 < x_inner < hw_wall - 0.0015`).
    """
    _, bmesh, _ = _require_blender()
    y0, y1 = sorted((float(y_bounds[0]), float(y_bounds[1])))
    z_lo, z_hi = sorted((float(side_z_bounds[0]), float(side_z_bounds[1])))
    xi = abs(float(x_inner))
    crown = [(abs(float(x)), float(z)) for x, z in upper_crown_xz]
    skirt = [(abs(float(x)), float(z)) for x, z in lower_skirt_xz]
    if len(crown) < 2 or len(skirt) < 2:
        raise ValueError("upper_crown_xz and lower_skirt_xz must each have >= 2 (x, z) stations.")
    hw = crown[-1][0]
    if hw <= xi + 0.0010:
        raise ValueError(f"Outer wall half-width {hw:.4f} must exceed x_inner {xi:.4f} by >= 1.0 mm.")

    # Ensure exact endpoint anchoring to (hw, z_hi) and (hw, z_lo)
    crown[-1] = (hw, z_hi)
    skirt[0] = (hw, z_lo)
    if abs(skirt[-1][0] - xi) > 1e-6:
        skirt.append((xi, skirt[-1][1]))
    z_skirt_bot = skirt[-1][1]

    # Collect union of all Y breakpoints from BOTH left & right pockets so left/right/crown/skirt share exact Y grid!
    def _collect_pocket_axes(p_list: Sequence[dict[str, Any]]) -> tuple[list[float], list[float]]:
        ru: list[float] = [y0, y1]
        rv: list[float] = [z_lo, z_hi]
        for spec in p_list:
            kl = str(spec.get("kind", "rect_rounded")).strip().lower()
            if kl == "chevron_band":
                ycs = sorted(float(c) for c in spec["y_centers"])
                gw = float(spec.get("groove_w", 0.0032))
                hw_g = gw * 0.5
                d_c = min((hw - xi) - 0.0005, max(0.0002, float(spec.get("depth", 0.0016))))
                lc_c = min(d_c * 0.35, gw * 0.22, max(0.0, float(spec.get("lip_chamfer", 0.00035))))
                kink_dy = float(spec.get("kink_dy", -0.0052))
                zb, zk, zt = float(spec["z_bot"]), float(spec["z_kink"]), float(spec["z_top"])
                bay = spec.get("bay")
                if bay is not None:
                    bu0, bu1, bv0, bv1 = [float(v) for v in bay]
                else:
                    bu0 = max(y0, min(ycs[0], ycs[0] + kink_dy) - hw_g - 0.0030)
                    bu1 = min(y1, max(ycs[-1], ycs[-1] + kink_dy) + hw_g + 0.0030)
                    bv0 = max(z_lo, zb - 0.0025)
                    bv1 = min(z_hi, zt + 0.0025)
                ru.extend([bu0, bu1])
                for yc in ycs:
                    for gu in (yc - hw_g - lc_c, yc - hw_g + lc_c, yc + hw_g - lc_c, yc + hw_g + lc_c):
                        if bu0 + 0.0003 < gu < bu1 - 0.0003:
                            ru.append(gu)
                for gv in (bv0, zb - lc_c, zb + lc_c * 0.5, zk, zt - lc_c * 0.5, zt + lc_c, bv1):
                    if z_lo <= gv <= z_hi:
                        rv.append(gv)
            else:
                _poly, (_cu, _cv), (p_u0, p_u1, p_v0, p_v1) = _pocket_contour_2d(spec)
                bezel = spec.get("bezel_step")
                exp_m = float(bezel[0]) if bezel else 0.0
                eff_u0, eff_u1 = p_u0 - exp_m, p_u1 + exp_m
                eff_v0, eff_v1 = p_v0 - exp_m, p_v1 + exp_m
                margin = float(spec.get("bay_margin", 0.0014))
                bay = spec.get("bay")
                if bay is not None:
                    bu0, bu1, bv0, bv1 = [float(v) for v in bay]
                else:
                    bu0, bu1 = max(y0, eff_u0 - margin), min(y1, eff_u1 + margin)
                    bv0, bv1 = max(z_lo, eff_v0 - margin), min(z_hi, eff_v1 + margin)
                bu0, bu1 = max(y0, min(bu0, eff_u0 - 0.0004)), min(y1, max(bu1, eff_u1 + 0.0004))
                bv0, bv1 = max(z_lo, min(bv0, eff_v0 - 0.0004)), min(z_hi, max(bv1, eff_v1 + 0.0004))
                rh = max(0.0008, min(float(spec.get("radius", min(p_u1 - p_u0, p_v1 - p_v0) * 0.25)), 0.42 * (p_u1 - p_u0), 0.42 * (p_v1 - p_v0)))
                for gu in (bu0, eff_u0 + 0.35 * rh, eff_u0 + rh, 0.5 * (eff_u0 + eff_u1), eff_u1 - rh, eff_u1 - 0.35 * rh, bu1):
                    if y0 <= gu <= y1:
                        ru.append(gu)
                for gv in (bv0, eff_v0 + 0.35 * rh, eff_v0 + rh, 0.5 * (eff_v0 + eff_v1), eff_v1 - rh, eff_v1 - 0.35 * rh, bv1):
                    if z_lo <= gv <= z_hi:
                        rv.append(gv)
        return ru, rv

    ru_l, rv_l = _collect_pocket_axes(left_pockets)
    ru_r, rv_r = _collect_pocket_axes(right_pockets)
    ch_f = max(0.0, min(float(front_parting_chamfer), (y1 - y0) * 0.05))
    u_all_extra = list(u_extra) + ru_l + ru_r + ([y1 - ch_f] if ch_f > 1e-5 else [])
    v_all_extra = list(v_extra) + rv_l + rv_r

    # 1. Emit Right (+X) and Left (-X) monolithic milled side walls WITHOUT perimeter caps (they weld directly to crown & skirt!)
    ax_r = add_quad_milled_wall_yz(
        bm, (y0, y1), (z_lo, z_hi), +hw, +xi,
        pockets=right_pockets,
        u_extra=u_all_extra,
        v_extra=v_all_extra,
        emit_perimeter_caps=(close_rear, close_front, False, False),
        return_grid_axes=True,
    )
    ax_l = add_quad_milled_wall_yz(
        bm, (y0, y1), (z_lo, z_hi), -hw, -xi,
        pockets=left_pockets,
        u_extra=u_all_extra,
        v_extra=v_all_extra,
        emit_perimeter_caps=(close_rear, close_front, False, False),
        return_grid_axes=True,
    )
    us = ax_r[0] if ax_r else [y0, y1]
    vs = ax_r[1] if ax_r else [z_lo, z_hi]

    # 2. Build continuous bilaterally symmetric Upper Crown outer shell welded 1:1 to (-hw, us[i], z_hi) .. (+hw, us[i], z_hi)
    # Full open cross-section from Left top shoulder (-hw, z_hi) -> Left crown -> Top flat -> Right crown -> (+hw, z_hi)
    crown_full: list[tuple[float, float]] = [(-x, z) for x, z in reversed(crown)] + list(crown)
    # Deduplicate center point if crown[0][0] == 0
    crown_clean: list[tuple[float, float]] = []
    for px, pz in crown_full:
        if not crown_clean or math.hypot(px - crown_clean[-1][0], pz - crown_clean[-1][1]) > 1e-6:
            crown_clean.append((px, pz))

    crown_rings: list[list[Any]] = []
    for yv in us:
        crown_rings.append([bm.verts.new((px, yv, pz)) for px, pz in crown_clean])
    for r_a, r_b in zip(crown_rings[:-1], crown_rings[1:]):
        # Outer crown normals point upward (+Z / outward)
        for k in range(len(r_a) - 1):
            bm.faces.new((r_a[k], r_b[k], r_b[k + 1], r_a[k + 1]))

    # 3. Inner ceiling bridging (-xi, us[i], z_hi) -> (+xi, us[i], z_hi) (flat or vaulted hollow inner arch!)
    inner_rings: list[list[Any]] | None = None
    ceil_l: list[Any] = []
    ceil_r: list[Any] = []
    if inner_crown_xz is not None and len(inner_crown_xz) >= 2:
        ic_right = [(abs(float(x)), float(z)) for x, z in inner_crown_xz]
        ic_right[-1] = (xi, z_hi)
        ic_full: list[tuple[float, float]] = [(-x, z) for x, z in reversed(ic_right)] + list(ic_right)
        ic_clean: list[tuple[float, float]] = []
        for px, pz in ic_full:
            if not ic_clean or math.hypot(px - ic_clean[-1][0], pz - ic_clean[-1][1]) > 1e-6:
                ic_clean.append((px, pz))
        if len(ic_clean) == len(crown_clean):
            inner_rings = [[bm.verts.new((px, yv, pz)) for px, pz in ic_clean] for yv in us]
            for r_a, r_b in zip(inner_rings[:-1], inner_rings[1:]):
                for k in range(len(r_a) - 1):
                    # Normal points inward (-Z / into hollow cavity)
                    bm.faces.new((r_a[k + 1], r_b[k + 1], r_b[k], r_a[k]))
        else:
            # Fallback if vertex counts differ: still build vaulted inner rings & strip-cap ends
            inner_rings = [[bm.verts.new((px, yv, pz)) for px, pz in ic_clean] for yv in us]
            for r_a, r_b in zip(inner_rings[:-1], inner_rings[1:]):
                for k in range(len(r_a) - 1):
                    bm.faces.new((r_a[k + 1], r_b[k + 1], r_b[k], r_a[k]))
    if inner_rings is None:
        ceil_l = [bm.verts.new((-xi, yv, z_hi)) for yv in us]
        ceil_r = [bm.verts.new((+xi, yv, z_hi)) for yv in us]
        for i in range(len(us) - 1):
            bm.faces.new((ceil_l[i], ceil_r[i], ceil_r[i + 1], ceil_l[i + 1]))

    # 4. Left & Right Lower Skirts: closed U-bevel from outer (±hw, z_lo) around waist bevel -> (±xi, z_skirt_bot) -> (±xi, z_lo)
    # Closed profile around right skirt (CCW looking from +Y? Check normal: outward on bevel, inward on inner lip!)
    r_skirt_prof = list(skirt)
    if abs(z_skirt_bot - z_lo) > 1e-6:
        r_skirt_prof.append((xi, z_lo))
    l_skirt_prof = [(-x, z) for x, z in r_skirt_prof]

    r_sk_rings = [[bm.verts.new((px, yv, pz)) for px, pz in r_skirt_prof] for yv in us]
    l_sk_rings = [[bm.verts.new((px, yv, pz)) for px, pz in l_skirt_prof] for yv in us]
    for i in range(len(us) - 1):
        for k in range(len(r_skirt_prof) - 1):
            bm.faces.new((r_sk_rings[i][k], r_sk_rings[i + 1][k], r_sk_rings[i + 1][k + 1], r_sk_rings[i][k + 1]))
            bm.faces.new((l_sk_rings[i][k + 1], l_sk_rings[i + 1][k + 1], l_sk_rings[i + 1][k], l_sk_rings[i][k]))

    # 5. Watertight horizontal-strip end caps for the Upper Crown arch & Lower Skirt wedges at y0 (rear) and y1 (front)!
    def _cap_arch_end(c_ring: list[Any], v_ceil_l: Any, v_ceil_r: Any, flip: bool) -> None:
        nc = len(c_ring)
        def _emit(vs: list[Any]) -> None:
            if len(set(vs)) < 3:
                return
            try:
                bm.faces.new(list(reversed(vs)) if flip else vs)
            except ValueError:
                pass
        if nc < 3:
            return
        if nc == 3:
            _emit([c_ring[0], c_ring[1], v_ceil_l])
            _emit([v_ceil_l, c_ring[1], v_ceil_r])
            _emit([v_ceil_r, c_ring[1], c_ring[2]])
            return
        _emit([c_ring[0], c_ring[1], v_ceil_l])
        _emit([v_ceil_l, c_ring[1], c_ring[-2], v_ceil_r])
        _emit([v_ceil_r, c_ring[-2], c_ring[-1]])
        lo_i = 1
        hi_i = nc - 2
        while hi_i - lo_i >= 3:
            _emit([c_ring[lo_i], c_ring[lo_i + 1], c_ring[hi_i - 1], c_ring[hi_i]])
            lo_i += 1
            hi_i -= 1
        if hi_i - lo_i == 2:
            _emit([c_ring[lo_i], c_ring[lo_i + 1], c_ring[hi_i]])

    def _cap_hollow_arch_end(c_ring: list[Any], i_ring: list[Any], flip: bool) -> None:
        if len(c_ring) == len(i_ring):
            for k in range(len(c_ring) - 1):
                vs = [c_ring[k], c_ring[k + 1], i_ring[k + 1], i_ring[k]]
                if flip:
                    vs.reverse()
                try:
                    bm.faces.new(vs)
                except ValueError:
                    pass
        else:
            loop = list(c_ring) + list(reversed(i_ring))
            if flip:
                loop.reverse()
            try:
                f = bm.faces.new(loop)
                bmesh.ops.triangulate(bm, faces=[f], quad_method="BEAUTY", ngon_method="BEAUTY")
            except ValueError:
                pass

    def _cap_skirt_end(sk_ring: list[Any], flip: bool) -> None:
        _strip_cap_quads(bm, list(sk_ring), flip=flip)

    if close_rear:
        if inner_rings is not None:
            _cap_hollow_arch_end(crown_rings[0], inner_rings[0], flip=True)
        else:
            _cap_arch_end(crown_rings[0], ceil_l[0], ceil_r[0], flip=False)
        _cap_skirt_end(r_sk_rings[0], flip=False)
        _cap_skirt_end(l_sk_rings[0], flip=True)
    if close_front:
        if inner_rings is not None:
            _cap_hollow_arch_end(crown_rings[-1], inner_rings[-1], flip=False)
        else:
            _cap_arch_end(crown_rings[-1], ceil_l[-1], ceil_r[-1], flip=True)
        _cap_skirt_end(r_sk_rings[-1], flip=True)
        _cap_skirt_end(l_sk_rings[-1], flip=False)

    # 6. Weld all shared boundary vertices along z_hi / z_lo / crown / skirt into ONE monolithic continuous watertight shell!
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)

    # Optional zero-daylight recessed conical end-caps: keeps outer hull rim at EXACT y0/y1 (`0.0000 mm` contact!)
    # while sloping inner-cavity rim vertices cleanly inward by `recessed_*_cap_m` -> ZERO B2B, ZERO ZF, ZERO holes!
    rc_front = max(0.0, float(recessed_front_cap_m))
    if rc_front > 1e-5 and len(us) >= 2:
        max_safe_f = max(0.0, 0.45 * (us[-1] - us[-2]))
        rc_f = min(rc_front, max_safe_f)
        if rc_f > 1e-5:
            # Shift ONLY inner-cavity perimeter verts at y == y1 (strictly inward of outer crown/wall/skirt!)
            top_x_outer = min(p[0] for p in crown)
            top_z_outer = crown[0][1]
            for v in bm.verts:
                if abs(v.co.y - y1) <= 1.5e-5:
                    is_inner_wall = abs(v.co.x) <= xi + 0.0004 and v.co.z <= z_hi + 0.0004
                    is_inner_arch = (inner_rings is not None) and (v.co.z < top_z_outer - 0.0015 and abs(v.co.x) <= xi + 0.0004)
                    if is_inner_wall or is_inner_arch:
                        v.co.y -= rc_f

    rc_rear = max(0.0, float(recessed_rear_cap_m))
    if rc_rear > 1e-5 and len(us) >= 2:
        max_safe_r = max(0.0, 0.45 * (us[1] - us[0]))
        rc_r = min(rc_rear, max_safe_r)
        if rc_r > 1e-5:
            top_z_outer = crown[0][1]
            for v in bm.verts:
                if abs(v.co.y - y0) <= 1.5e-5:
                    is_inner_wall = abs(v.co.x) <= xi + 0.0004 and v.co.z <= z_hi + 0.0004
                    is_inner_arch = (inner_rings is not None) and (v.co.z < top_z_outer - 0.0015 and abs(v.co.x) <= xi + 0.0004)
                    if is_inner_wall or is_inner_arch:
                        v.co.y += rc_r

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return (us, vs)


def add_quad_recessed_chevron_grooves_yz(
    bm: Any,
    y_centers: Sequence[float],
    z_bot: float,
    z_kink: float,
    z_top: float,
    x_out: float,
    x_in: float,
    *,
    groove_w: float = 0.0032,
    depth: float = 0.0016,
    kink_dy: float = -0.0052,
    lip_chamfer: float = 0.00035,
    y_span: tuple[float, float] | None = None,
    z_span: tuple[float, float] | None = None,
) -> None:
    """Build a monolithic 100% pure-quad wall panel with REAL RECESSED angled CNC chevron grooves!

    Replaces glued-on raised vertical boxes with genuine Caracal/tactical milled chevron serrations
    recessed `depth` inward from `x_out` with crisp beveled groove lips (`ZERO` poles, `ZERO` slivers!).
    """
    xo, xi = float(x_out), float(x_in)
    if abs(xo - xi) < 1e-5 or not y_centers:
        return
    sgn = 1.0 if xo > xi else -1.0
    wall_t = abs(xo - xi)
    d_eff = min(wall_t - 0.0005, max(0.0002, float(depth)))
    lc = min(d_eff * 0.35, float(groove_w) * 0.22, max(0.0, float(lip_chamfer)))
    hw = float(groove_w) * 0.5
    ycs = sorted(float(c) for c in y_centers)

    y_min_req = min(ycs[0] - hw - 0.0040, ycs[0] + float(kink_dy) - hw - 0.0040)
    y_max_req = max(ycs[-1] + hw + 0.0040, ycs[-1] + float(kink_dy) + hw + 0.0040)
    if y_span is not None:
        y_lo, y_hi = sorted((float(y_span[0]), float(y_span[1])))
    else:
        y_lo, y_hi = y_min_req, y_max_req

    zb, zk, zt = float(z_bot), float(z_kink), float(z_top)
    if z_span is not None:
        z_lo, z_hi = sorted((float(z_span[0]), float(z_span[1])))
    else:
        z_lo, z_hi = zb - 0.0025, zt + 0.0025

    # Build ordered (u_base_y, x_offset_inside_groove) profile along Y for the chevron band
    # Every groove transitions smoothly: flush -> lip_outer -> groove_floor_a -> groove_floor_b -> lip_outer -> flush!
    u_cols: list[tuple[float, float]] = [(y_lo, 0.0)]
    for yc in ycs:
        u_a = yc - hw - lc
        u_b = yc - hw + lc
        u_c = yc + hw - lc
        u_d = yc + hw + lc
        pts_g = [(u_a, 0.0), (u_b, d_eff), (u_c, d_eff), (u_d, 0.0)]
        for py, dx in pts_g:
            if y_lo + 0.0003 < py < y_hi - 0.0003:
                if py > u_cols[-1][0] + 0.00015:
                    u_cols.append((py, dx))
    u_cols.append((y_hi, 0.0))

    # Build ordered Z rows: [z_lo (flush), zb-lc (flush), zb (recessed), zk (recessed), zt (recessed+kink), zt+lc (flush), z_hi (flush)]
    # Notice outer wall endpoints y_lo & y_hi NEVER shear, so the panel perimeter stays strictly rectangular!
    z_rows: list[tuple[float, float, float]] = []  # (z, recess_scale, kink_scale)
    if z_lo < zb - lc - 0.0002:
        z_rows.append((z_lo, 0.0, 0.0))
    z_rows.append((zb - lc, 0.0, 0.0))
    z_rows.append((zb + lc * 0.5, 1.0, 0.0))
    z_rows.append((zk, 1.0, 0.0))
    z_rows.append((zt - lc * 0.5, 1.0, 1.0))
    z_rows.append((zt + lc, 0.0, 1.0))
    if z_hi > zt + lc + 0.0002:
        z_rows.append((z_hi, 0.0, 1.0))

    nc = len(u_cols)
    nr = len(z_rows)
    out_grid: list[list[Any]] = []
    in_grid: list[list[Any]] = []
    for ir, (zv, rec_s, kink_s) in enumerate(z_rows):
        o_row: list[Any] = []
        i_row: list[Any] = []
        for ic, (uy, dx_g) in enumerate(u_cols):
            is_end = (ic == 0 or ic == nc - 1)
            py = uy if is_end else max(y_lo + 0.0004, min(y_hi - 0.0004, uy + float(kink_dy) * kink_s))
            px_out = xo - sgn * (dx_g * rec_s)
            o_row.append(bm.verts.new((px_out, py, zv)))
            i_row.append(bm.verts.new((xi, py, zv)))
        out_grid.append(o_row)
        in_grid.append(i_row)

    def _f(vs: list[Any]) -> None:
        try:
            bm.faces.new(vs)
        except ValueError:
            pass

    def _f_planar(vs: list[Any]) -> None:
        if len(set(vs)) < 3:
            return
        p0, p1, p2, p3 = vs[0].co, vs[1].co, vs[2].co, vs[3].co
        n1 = (p1 - p0).cross(p2 - p0)
        n2 = (p2 - p0).cross(p3 - p0)
        if n1.length > 1e-12 and n2.length > 1e-12 and n1.normalized().dot(n2.normalized()) >= 0.88:
            _f(vs)
        else:
            _f([vs[0], vs[1], vs[2]])
            _f([vs[0], vs[2], vs[3]])

    for ir in range(nr - 1):
        for ic in range(nc - 1):
            q_o = [out_grid[ir][ic], out_grid[ir][ic + 1], out_grid[ir + 1][ic + 1], out_grid[ir + 1][ic]]
            q_i = [in_grid[ir][ic], in_grid[ir + 1][ic], in_grid[ir + 1][ic + 1], in_grid[ir][ic + 1]]
            _f_planar(q_o if sgn > 0 else list(reversed(q_o)))
            _f(q_i if sgn > 0 else list(reversed(q_i)))

    # Close all 4 rectangular perimeter edges watertight
    for ic in range(nc - 1):
        q_b = [out_grid[0][ic], in_grid[0][ic], in_grid[0][ic + 1], out_grid[0][ic + 1]]
        q_t = [in_grid[-1][ic], out_grid[-1][ic], out_grid[-1][ic + 1], in_grid[-1][ic + 1]]
        _f(q_b if sgn > 0 else list(reversed(q_b)))
        _f(q_t if sgn > 0 else list(reversed(q_t)))
    for ir in range(nr - 1):
        q_l = [in_grid[ir][0], out_grid[ir][0], out_grid[ir + 1][0], in_grid[ir + 1][0]]
        q_r = [out_grid[ir][-1], in_grid[ir][-1], in_grid[ir + 1][-1], out_grid[ir + 1][-1]]
        _f(q_l if sgn > 0 else list(reversed(q_l)))
        _f(q_r if sgn > 0 else list(reversed(q_r)))


def add_quad_stadium_collar_yz(
    bm: Any,
    y_ctr: float,
    z_ctr: float,
    len_y: float,
    len_z: float,
    r_out: float,
    *,
    x_base: float,
    height_x: float,
    wall_t: float = 0.0021,
    bevel_top: float = 0.0005,
    corner_segs: int = 4,
) -> None:
    """Build a 100% pure-quad monolithic hollowed oval/stadium protective collar (e.g. mag-release fence)."""
    xb = float(x_base)
    hx = float(height_x)
    if abs(hx) < 1e-5:
        return
    sgn = 1.0 if hx > 0.0 else -1.0
    xt = xb + hx
    wt = min(float(wall_t), min(float(len_y), float(len_z)) * 0.34)
    bt = min(abs(hx) * 0.38, wt * 0.38, max(0.0, float(bevel_top)))
    c_segs = max(2, int(corner_segs))

    out_2d = rounded_rect_ring_2d(y_ctr, z_ctr, len_y, len_z, r_out, corner_segs=c_segs)
    in_y = max(0.0020, float(len_y) - 2.0 * wt)
    in_z = max(0.0020, float(len_z) - 2.0 * wt)
    in_r = max(0.0006, float(r_out) - wt)
    in_2d = rounded_rect_ring_2d(y_ctr, z_ctr, in_y, in_z, in_r, corner_segs=c_segs)

    # Closed toroidal profile around collar: base_out -> top_shoulder_out -> top_rim_out -> top_rim_in -> top_shoulder_in -> base_in!
    out_bevel = rounded_rect_ring_2d(y_ctr, z_ctr, len_y - 2.0 * bt, len_z - 2.0 * bt, max(0.0005, r_out - bt), corner_segs=c_segs)
    in_bevel = rounded_rect_ring_2d(y_ctr, z_ctr, in_y + 2.0 * bt, in_z + 2.0 * bt, max(0.0005, in_r + bt), corner_segs=c_segs)

    stations: list[tuple[float, list[tuple[float, float]]]] = [(xb, out_2d)]
    if bt > 1e-5:
        stations.append((xt - sgn * bt, out_2d))
        stations.append((xt, out_bevel))
        stations.append((xt, in_bevel))
        stations.append((xt - sgn * bt, in_2d))
    else:
        stations.append((xt, out_2d))
        stations.append((xt, in_2d))
    stations.append((xb, in_2d))

    rings_pts = [[(xv, py, pz) for py, pz in ring_2d] for xv, ring_2d in stations]
    add_quad_loft_rings(bm, rings_pts, cap_start=False, cap_end=False, closed_loop=True)


def add_quad_milled_pad_yz(
    bm: Any,
    y_ctr: float,
    z_ctr: float,
    len_y: float,
    len_z: float,
    r_corner: float,
    x_base: float,
    x_top: float,
    *,
    grooves_u: Sequence[float] = (),
    grooves_v: Sequence[float] = (),
    groove_w: float = 0.0011,
    groove_d: float = 0.0010,
    bevel_edge: float = 0.00045,
) -> None:
    """Build a pure-quad rounded control pad with REAL MILLED NEGATIVE CHECKERING / SCALLOP GROOVES!

    Replaces gluing loose tiny cubes onto control boxes (bolt-catch paddle, scalloped bar, selector).
    `grooves_u` / `grooves_v` are local offsets from `(y_ctr, z_ctr)` along Y and Z.
    """
    xb, xt = float(x_base), float(x_top)
    if abs(xt - xb) < 1e-5:
        return
    sgn = 1.0 if xt > xb else -1.0
    th = abs(xt - xb)
    gd = min(th * 0.45, max(0.0002, float(groove_d)))
    gw = max(0.0003, float(groove_w))
    hy, hz = float(len_y) * 0.5, float(len_z) * 0.5
    rc = min(max(0.0004, float(r_corner)), hy * 0.72, hz * 0.72)
    bv = min(th * 0.25, rc * 0.35, max(0.0, float(bevel_edge)))

    def _build_axis_breaks(half_span: float, centers: Sequence[float]) -> list[tuple[float, bool]]:
        # Returns sorted (coord, is_groove_floor) with crisp chamfered transitions
        pts: list[float] = [-half_span, -half_span + rc * 0.45, half_span - rc * 0.45, half_span]
        h_g = gw * 0.5
        ch = min(h_g * 0.35, 0.00022)
        intervals: list[tuple[float, float]] = []
        for c in sorted(float(v) for v in centers):
            a, b = c - h_g, c + h_g
            if b <= -half_span + 0.0004 or a >= half_span - 0.0004:
                continue
            intervals.append((max(-half_span + 0.0004, a), min(half_span - 0.0004, b)))
            pts.extend([a - ch, a + ch, b - ch, b + ch])
        pts = sorted(x for x in pts if -half_span - 1e-6 <= x <= half_span + 1e-6)
        merged = [pts[0]]
        for x in pts[1:]:
            if x - merged[-1] >= 0.00012:
                merged.append(x)
            elif abs(x - pts[-1]) < 1e-7:
                merged[-1] = x
        out_b: list[tuple[float, bool]] = []
        for x in merged:
            in_g = any((a + ch * 0.2 <= x <= b - ch * 0.2) for a, b in intervals)
            out_b.append((x, in_g))
        return out_b

    u_b = _build_axis_breaks(hy, grooves_u)
    v_b = _build_axis_breaks(hz, grooves_v)
    nu = len(u_b)
    nv = len(v_b)

    def _round_corner_clamp(lu: float, lv: float) -> tuple[float, float]:
        # Smooth bijective square -> rounded-rectangle diffeomorphism (ZERO collapsed corners, 100% pure quads!)
        su = lu / max(hy, 1e-7)
        sv = lv / max(hz, 1e-7)
        d_norm = math.hypot(su, sv)
        m_norm = max(abs(su), abs(sv))
        if d_norm > 1e-9 and m_norm > 1e-9:
            r_blend = min(0.85, rc / max(min(hy, hz), 1e-6))
            k = 1.0 - r_blend * (1.0 - m_norm / d_norm)
            return su * k * hy, sv * k * hz
        return lu, lv

    top_grid: list[list[Any]] = []
    bot_grid: list[list[Any]] = []
    for iu, (lu, ug) in enumerate(u_b):
        t_row: list[Any] = []
        b_row: list[Any] = []
        for iv, (lv, vg) in enumerate(v_b):
            cu, cv = _round_corner_clamp(lu, lv)
            is_border = (iu == 0 or iu == nu - 1 or iv == 0 or iv == nv - 1)
            recess = (gd if (ug or vg) else 0.0)
            if is_border:
                px_t = xt - sgn * max(bv, recess * 0.65)
            else:
                px_t = xt - sgn * recess
            t_row.append(bm.verts.new((px_t, y_ctr + cu, z_ctr + cv)))
            b_row.append(bm.verts.new((xb, y_ctr + cu, z_ctr + cv)))
        top_grid.append(t_row)
        bot_grid.append(b_row)

    def _f(vs: list[Any]) -> None:
        try:
            bm.faces.new(vs)
        except ValueError:
            pass

    def _f_planar(vs: list[Any]) -> None:
        if len(set(vs)) < 3:
            return
        p0, p1, p2, p3 = vs[0].co, vs[1].co, vs[2].co, vs[3].co
        n1 = (p1 - p0).cross(p2 - p0)
        n2 = (p2 - p0).cross(p3 - p0)
        if n1.length > 1e-12 and n2.length > 1e-12 and n1.normalized().dot(n2.normalized()) >= 0.88:
            _f(vs)
        else:
            _f([vs[0], vs[1], vs[2]])
            _f([vs[0], vs[2], vs[3]])

    for iu in range(nu - 1):
        for iv in range(nv - 1):
            qt = [top_grid[iu][iv], top_grid[iu + 1][iv], top_grid[iu + 1][iv + 1], top_grid[iu][iv + 1]]
            qb = [bot_grid[iu][iv], bot_grid[iu][iv + 1], bot_grid[iu + 1][iv + 1], bot_grid[iu + 1][iv]]
            _f_planar(qt if sgn > 0 else list(reversed(qt)))
            _f(qb if sgn > 0 else list(reversed(qb)))

    for iu in range(nu - 1):
        q0 = [top_grid[iu][0], bot_grid[iu][0], bot_grid[iu + 1][0], top_grid[iu + 1][0]]
        q1 = [bot_grid[iu][-1], top_grid[iu][-1], top_grid[iu + 1][-1], bot_grid[iu + 1][-1]]
        _f(q0 if sgn > 0 else list(reversed(q0)))
        _f(q1 if sgn > 0 else list(reversed(q1)))
    for iv in range(nv - 1):
        q0 = [bot_grid[0][iv], top_grid[0][iv], top_grid[0][iv + 1], bot_grid[0][iv + 1]]
        q1 = [top_grid[-1][iv], bot_grid[-1][iv], bot_grid[-1][iv + 1], top_grid[-1][iv + 1]]
        _f(q0 if sgn > 0 else list(reversed(q0)))
        _f(q1 if sgn > 0 else list(reversed(q1)))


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
