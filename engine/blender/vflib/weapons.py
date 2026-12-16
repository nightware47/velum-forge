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


_QUADFLOW_MOD_CACHE: Any = None


def _import_quadflow():
    """Import sibling `vflib.quadflow` cleanly in both Blender and standalone pure-Python test contexts."""
    global _QUADFLOW_MOD_CACHE
    if _QUADFLOW_MOD_CACHE is not None:
        return _QUADFLOW_MOD_CACHE
    try:
        from . import quadflow as _qf  # type: ignore
        _QUADFLOW_MOD_CACHE = _qf
        return _qf
    except Exception:
        import importlib.util
        import os

        qf_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quadflow.py")
        spec = importlib.util.spec_from_file_location("_vflib_quadflow_pure", qf_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not locate vflib/quadflow.py at {qf_path}")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _QUADFLOW_MOD_CACHE = mod
        return mod


def _append_bmesh_into(dst_bm: Any, src_bm: Any) -> list[Any]:
    """Copy all vertices, faces, smooth/seam/material flags & UVs from `src_bm` into `dst_bm` and free `src_bm`."""
    src_bm.verts.ensure_lookup_table()
    vmap = {v: dst_bm.verts.new(v.co.copy()) for v in src_bm.verts}
    src_uvs = list(src_bm.loops.layers.uv)
    dst_uvs = [dst_bm.loops.layers.uv.get(l.name) or dst_bm.loops.layers.uv.new(l.name) for l in src_uvs]
    for f in src_bm.faces:
        try:
            nf = dst_bm.faces.new([vmap[v] for v in f.verts])
        except ValueError:
            continue
        nf.material_index = f.material_index
        nf.smooth = f.smooth
        if src_uvs:
            for slp, dlp in zip(f.loops, nf.loops):
                for su, du in zip(src_uvs, dst_uvs):
                    dlp[du].uv = slp[su].uv.copy()
    for e in src_bm.edges:
        de = dst_bm.edges.get((vmap[e.verts[0]], vmap[e.verts[1]]))
        if de is not None:
            de.smooth = e.smooth
            de.seam = e.seam
    created_verts = list(vmap.values())
    src_bm.free()
    return created_verts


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


def _build_monolithic_picatinny_rail_y(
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
    two_quad_end_caps: bool = True,
    open_bottom: bool = False,
    mat_index: int = 0,
    extra_y_stations: Sequence[float] = (),
) -> tuple[list[tuple[float, float]], list[float], list[Any], list[Any]]:
    """Internal monolithic 1-island Picatinny rail builder along +Y.

    Extrudes every MIL-STD-1913 recoil lug directly from its matched spine-top quad (0 loose lug
    islands, 0 internal spine-top faces) and caps all concave 6-gon ends with exact 2-quad convex
    caps (`quadflow.cap_concave_rail_profile_2quads`). Returns `(lugs, y_stations, bot_l_verts, bot_r_verts)`.
    """
    qf = _import_quadflow()
    y0_f, y1_f = sorted((float(y0), float(y1)))
    span_y = y1_f - y0_f
    if span_y < 1e-4:
        return ([], [], [], [])

    sgn = -1.0 if upside_down else 1.0
    h_tot = max(0.0036, float(h_total))
    h_nk = min(float(h_neck), 0.33 * h_tot)
    h_sl = min(h_tot - 0.0016, max(h_nk + 0.00185, 0.66 * h_tot))
    z_mid = float(z_base) + sgn * h_nk
    z_slot = float(z_base) + sgn * h_sl
    z_peak = float(z_base) + sgn * (h_sl + 0.50 * (h_tot - h_sl))
    z_top = float(z_base) + sgn * h_tot

    hw_n = 0.5 * float(w_neck)
    hw_t = 0.5 * float(w_top)
    hw_cap = 0.5 * max(float(w_neck), float(w_top) - 0.0024)
    # Flared dovetail slot-floor shoulder (authentic MIL-STD-1913 concave neck -> 2-quad convex cap with AR <= 9.8!)
    hw_slot = min(hw_t - 0.0005, max(hw_n + 0.0006, hw_n + 0.32 * (hw_t - hw_n)))

    ch_s = max(0.0, min(float(end_parting_chamfer[0]), span_y * 0.12))
    ch_e = max(0.0, min(float(end_parting_chamfer[1]), span_y * 0.12))
    rc_s = max(0.0, min(float(recessed_seam_caps[0]), span_y * 0.20))
    rc_e = max(0.0, min(float(recessed_seam_caps[1]), span_y * 0.20))

    # Reserve tiny clearance at parting chamfers so lugs sit cleanly on full-width spine sections
    eff_margin = max(float(end_margin), ch_s + (0.0004 if ch_s > 1e-5 else 0.0), ch_e + (0.0004 if ch_e > 1e-5 else 0.0))
    raw_lugs = picatinny_lug_spans(
        y0_f,
        y1_f,
        pitch=pitch,
        lug_len=lug_len,
        phase_origin_y=phase_origin_y,
        end_margin=eff_margin,
    )
    # Clamp lugs cleanly inside (y0_f, y1_f) with >= 0.35 mm separation from end stations (prevents zero-len quads)
    min_end_pad = 0.00035
    lugs: list[tuple[float, float]] = []
    for la, lb in raw_lugs:
        la_c = max(y0_f + (ch_s + min_end_pad if ch_s > 1e-5 else min_end_pad), float(la))
        lb_c = min(y1_f - (ch_e + min_end_pad if ch_e > 1e-5 else min_end_pad), float(lb))
        if lb_c - la_c >= 0.0010:
            lugs.append((la_c, lb_c))

    # Build sorted Y-stations along the rail spine
    raw_ys: list[float] = [y0_f, y1_f]
    if ch_s > 1e-5:
        raw_ys.append(y0_f + ch_s)
    if ch_e > 1e-5:
        raw_ys.append(y1_f - ch_e)
    for la, lb in lugs:
        raw_ys.append(la)
        raw_ys.append(lb)
    for ey in extra_y_stations:
        ef = float(ey)
        if y0_f + 0.0003 < ef < y1_f - 0.0003:
            # Skip extra station if it falls strictly inside a lug (avoid splitting lug faces unnecessarily)
            if not any(la - 0.00025 < ef < lb + 0.00025 for la, lb in lugs):
                raw_ys.append(ef)

    raw_ys.sort()
    y_stations: list[float] = [raw_ys[0]]
    for yv in raw_ys[1:]:
        if yv - y_stations[-1] >= 1.5e-4:
            y_stations.append(yv)
        elif abs(yv - y1_f) < 1e-7:
            y_stations[-1] = y1_f

    mi = int(mat_index)

    def _f(vs: Sequence[Any], *, flip_face: bool = False) -> None:
        ordered = list(reversed(vs)) if (flip_face ^ bool(upside_down)) else list(vs)
        if len(set(ordered)) < 3:
            return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mi
            f.smooth = False
        except ValueError:
            pass

    def _spine_ring(yv: float, inset: float = 0.0) -> list[Any]:
        ins = max(0.0, min(float(inset), hw_n * 0.22, float(h_neck) * 0.40))
        hn = hw_n - ins
        hs = max(hn + 0.0003, hw_slot - ins)
        zm = z_mid - sgn * ins * 0.35
        zs = z_slot - sgn * ins * 0.35
        # Symmetric 6-gon ordered CW in (X, Z) with reflex neck vertices at indices (1, 4)!
        pts = [
            (-hn, yv, float(z_base)),  # 0: bottom-left (flush at z_base!)
            (-hn, yv, zm),             # 1: reflex neck-left
            (-hs, yv, zs),             # 2: slot-floor shoulder-left
            ( hs, yv, zs),             # 3: slot-floor shoulder-right
            ( hn, yv, zm),             # 4: reflex neck-right
            ( hn, yv, float(z_base)),  # 5: bottom-right (flush at z_base!)
        ]
        return [bm.verts.new(p) for p in pts]

    rings: list[list[Any]] = []
    for idx_y, yv in enumerate(y_stations):
        ins_y = 0.0
        if idx_y == 0 and ch_s > 1e-5:
            ins_y = ch_s
        elif idx_y == len(y_stations) - 1 and ch_e > 1e-5:
            ins_y = ch_e
        rings.append(_spine_ring(yv, inset=ins_y))

    def _is_lug_interval(ya: float, yb: float) -> bool:
        ym = 0.5 * (ya + yb)
        return any(la - 5e-5 <= ym <= lb + 5e-5 for la, lb in lugs)

    # Emit continuous spine walls + directly extruded monolithic lugs (0 loose islands, 0 internal faces!)
    for i in range(len(y_stations) - 1):
        ra = rings[i]
        rb = rings[i + 1]
        # 4 side walls of the spine: left neck (0->1), left dovetail (1->2), right dovetail (3->4), right neck (4->5)
        for k in (0, 1, 3, 4):
            kn = (k + 1) % 6
            _f((ra[k], ra[kn], rb[kn], rb[k]))
        # Bottom spine face (5->0): omitted ONLY when welding directly onto a host shell top flat (`open_bottom=True`)!
        if not open_bottom:
            _f((ra[5], ra[0], rb[0], rb[5]))

        if _is_lug_interval(y_stations[i], y_stations[i + 1]):
            ya, yb = y_stations[i], y_stations[i + 1]
            # Extrude MIL-STD-1913 lug directly from shared spine-top verts (ra[2], ra[3]) -> (rb[2], rb[3])!
            la_pl = bm.verts.new((-hw_t, ya, z_peak))
            la_cl = bm.verts.new((-hw_cap, ya, z_top))
            la_cr = bm.verts.new((+hw_cap, ya, z_top))
            la_pr = bm.verts.new((+hw_t, ya, z_peak))

            lb_pl = bm.verts.new((-hw_t, yb, z_peak))
            lb_cl = bm.verts.new((-hw_cap, yb, z_top))
            lb_cr = bm.verts.new((+hw_cap, yb, z_top))
            lb_pr = bm.verts.new((+hw_t, yb, z_peak))

            # 5 longitudinal lug quads
            _f((ra[2], la_pl, lb_pl, rb[2]))
            _f((la_pl, la_cl, lb_cl, lb_pl))
            _f((la_cl, la_cr, lb_cr, lb_cl))
            _f((la_cr, la_pr, lb_pr, lb_cr))
            _f((la_pr, ra[3], rb[3], lb_pr))

            # Rear & front convex lug end caps: 1 center rectangle + 2 clean 45-deg ear tris
            # (ZERO coplanar long edges -> AR <= 8.0 instead of 16:1 horizontal slit!)
            _f((ra[2], la_pl, la_cl), flip_face=True)
            _f((ra[2], la_cl, la_cr, ra[3]), flip_face=True)
            _f((la_cr, la_pr, ra[3]), flip_face=True)
            _f((rb[2], lb_pl, lb_cl), flip_face=False)
            _f((rb[2], lb_cl, lb_cr, rb[3]), flip_face=False)
            _f((lb_cr, lb_pr, rb[3]), flip_face=False)
        else:
            # Flat recoil-slot valley top quad (2->3)
            _f((ra[2], ra[3], rb[3], rb[2]))

    # Cap both rail spine ends with exact 2-quad strictly convex coplanar caps!
    def _cap_rail_end(r_end: list[Any], *, is_start: bool, rc_m: float) -> None:
        cap_flip = (not upside_down) if is_start else bool(upside_down)
        if rc_m > 1e-5 and not open_bottom:
            cx = sum(float(v.co.x) for v in r_end) / 6.0
            cz = sum(float(v.co.z) for v in r_end) / 6.0
            y_in = (y0_f + rc_m) if is_start else (y1_f - rc_m)
            r_in = [
                bm.verts.new((cx + (float(v.co.x) - cx) * 0.55, y_in, cz + (float(v.co.z) - cz) * 0.55))
                for v in r_end
            ]
            for k in range(6):
                kn = (k + 1) % 6
                if is_start:
                    _f((r_in[k], r_in[kn], r_end[kn], r_end[k]))
                else:
                    _f((r_end[k], r_end[kn], r_in[kn], r_in[k]))
            target_r = r_in
        else:
            target_r = r_end

        if two_quad_end_caps:
            qf.cap_concave_rail_profile_2quads(
                bm, target_r, neck_indices=(1, 4), flip=cap_flip, mat_index=mi, smooth=False
            )
        else:
            _strip_cap_quads(bm, target_r, flip=cap_flip)

    _cap_rail_end(rings[0], is_start=True, rc_m=rc_s)
    _cap_rail_end(rings[-1], is_start=False, rc_m=rc_e)

    bot_l = [r[0] for r in rings]
    bot_r = [r[5] for r in rings]
    return (lugs, y_stations, bot_l, bot_r)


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
    monolithic_lugs: bool = True,
    two_quad_end_caps: bool = True,
    mat_index: int = 0,
) -> list[tuple[float, float]]:
    """Build a 100% pure-quad monolithic MIL-STD-1913 Picatinny rail along +Y (top or inverted bottom rail).

    Upgraded v2.5 monolithic architecture (`monolithic_lugs=True`, `two_quad_end_caps=True`):
    - **1 single watertight manifold island** (each recoil lug extruded directly from its matched
      spine-top quad — 0 loose lug islands, 0 internal hidden faces, 0 BVH self-intersections!).
    - **Exact 2-quad strictly convex coplanar end caps** via `quadflow.cap_concave_rail_profile_2quads`
      (0 outside-poking edges, 0 inverted `BEAUTY` triangles!).
    - Flush rail seat at `z == z_base` (0 submerged/clipping vertices below host top flat!).
    """
    if monolithic_lugs:
        lugs, _ys, _bl, _br = _build_monolithic_picatinny_rail_y(
            bm,
            y0,
            y1,
            z_base,
            pitch=pitch,
            lug_len=lug_len,
            w_neck=w_neck,
            w_top=w_top,
            h_neck=h_neck,
            h_total=h_total,
            upside_down=upside_down,
            phase_origin_y=phase_origin_y,
            end_margin=end_margin,
            end_parting_chamfer=end_parting_chamfer,
            recessed_seam_caps=recessed_seam_caps,
            two_quad_end_caps=two_quad_end_caps,
            open_bottom=False,
            mat_index=mat_index,
        )
        return lugs

    # Explicit legacy opt-out (`monolithic_lugs=False`): still uses clean 2-quad convex caps when enabled
    qf = _import_quadflow()
    sgn = -1.0 if upside_down else 1.0
    z_mid = z_base + sgn * h_neck
    z_peak = z_base + sgn * (h_neck + 0.5 * (h_total - h_neck))
    z_top = z_base + sgn * h_total
    hw_n = 0.5 * w_neck
    hw_t = 0.5 * w_top
    hw_cap = 0.5 * (w_top - 0.0024)
    hw_slot = min(hw_t - 0.0005, max(hw_n + 0.0008, hw_n + 0.45 * (hw_t - hw_n)))

    def _rail_ring(y_val: float, inset: float = 0.0) -> list[Any]:
        ins = max(0.0, min(float(inset), hw_n * 0.25, h_neck * 0.45))
        hn = hw_n - ins
        hs = max(hn + 0.0003, hw_slot - ins)
        zm = z_mid - sgn * ins * 0.5
        zt_s = z_mid + sgn * (0.0005 - ins * 0.5)
        pts = [
            (-hn, y_val, z_base),
            (-hn, y_val, zm),
            (-hs, y_val, zt_s),
            ( hs, y_val, zt_s),
            ( hn, y_val, zm),
            ( hn, y_val, z_base),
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

    for r_a, r_b in zip(spine_rings[:-1], spine_rings[1:]):
        for k in range(6):
            kn = (k + 1) % 6
            q = [r_a[k], r_a[kn], r_b[kn], r_b[k]]
            if upside_down:
                q.reverse()
            bm.faces.new(q)
    if two_quad_end_caps:
        qf.cap_concave_rail_profile_2quads(bm, spine_rings[0], neck_indices=(1, 4), flip=not upside_down, mat_index=mat_index)
        qf.cap_concave_rail_profile_2quads(bm, spine_rings[-1], neck_indices=(1, 4), flip=upside_down, mat_index=mat_index)
    else:
        _strip_cap_quads(bm, spine_rings[0], flip=not upside_down)
        _strip_cap_quads(bm, spine_rings[-1], flip=upside_down)

    lugs = picatinny_lug_spans(
        y0,
        y1,
        pitch=pitch,
        lug_len=lug_len,
        phase_origin_y=phase_origin_y,
        end_margin=max(float(end_margin), ch_s, ch_e),
    )
    z_lug_base = z_mid + sgn * 0.0005
    for ly0, ly1 in lugs:
        pts_a = [
            (-hw_slot, ly0, z_lug_base),
            (-hw_t, ly0, z_peak),
            (-hw_cap, ly0, z_top),
            ( hw_cap, ly0, z_top),
            ( hw_t, ly0, z_peak),
            ( hw_slot, ly0, z_lug_base),
        ]
        pts_b = [(x, ly1, z) for (x, _y, z) in pts_a]
        ra = [bm.verts.new(p) for p in pts_a]
        rb = [bm.verts.new(p) for p in pts_b]
        for k in range(6):
            kn = (k + 1) % 6
            q = [ra[k], ra[kn], rb[kn], rb[k]]
            if upside_down:
                q.reverse()
            bm.faces.new(q)
        qf.cap_concave_rail_profile_2quads(bm, ra, neck_indices=(1, 4), flip=not upside_down, mat_index=mat_index)
        qf.cap_concave_rail_profile_2quads(bm, rb, neck_indices=(1, 4), flip=upside_down, mat_index=mat_index)
    return lugs


def add_welded_picatinny_rail_on_shell_y(
    bm: Any,
    y0: float,
    y1: float,
    z_base: float,
    *,
    host_top_faces: Sequence[Any] | None = None,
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
    z_tol: float = 0.0005,
    mat_index: int = 0,
) -> list[tuple[float, float]]:
    """Weld a monolithic 1-island MIL-STD-1913 Picatinny rail FLUSH (`0.0000 mm`) onto a host shell top/bottom deck!

    Splits the host deck at `x = ±w_neck/2`, removes covered interior deck quads, welds the rail
    neck directly at `z == z_base` (ZERO rail vertices hanging below the top flat!), performs
    `mk116`-style 2-stage local density step-down across the deck shoulder & upper chamfer so
    every face stays `AR <= 8.0` with ZERO starbursts, and caps both rail ends with exact 2-quad
    convex flat caps (`cap_concave_rail_profile_2quads`). Guarantees `islands == 1`, `NM == 0`,
    `BD == 0`, and `0` intra-mesh BVH self-intersections!
    """
    _, bmesh, _ = _require_blender()
    qf = _import_quadflow()

    y0_req, y1_req = sorted((float(y0), float(y1)))
    zb = float(z_base)
    sgn = -1.0 if upside_down else 1.0
    hw_n = 0.5 * float(w_neck)
    mi = int(mat_index)
    zt = max(1e-5, float(z_tol))

    bm.normal_update()

    # 1. Identify host deck faces lying flush at `z == z_base` with outward normal `(0, 0, sgn)`
    if host_top_faces is not None:
        deck_faces = [f for f in host_top_faces if f is not None and f.is_valid]
    else:
        deck_faces = []
        for f in bm.faces:
            if not f.is_valid or f.normal.length < 1e-8:
                continue
            if float(f.normal.z) * sgn < 0.992:
                continue
            if not all(abs(float(v.co.z) - zb) <= zt for v in f.verts):
                continue
            xs_f = [float(v.co.x) for v in f.verts]
            ys_f = [float(v.co.y) for v in f.verts]
            if max(xs_f) < -hw_n - 1e-4 or min(xs_f) > hw_n + 1e-4:
                continue
            if max(ys_f) < y0_req - 1e-4 or min(ys_f) > y1_req + 1e-4:
                continue
            deck_faces.append(f)

    if not deck_faces:
        return add_quad_picatinny_rail_y(
            bm,
            y0_req,
            y1_req,
            zb,
            pitch=pitch,
            lug_len=lug_len,
            w_neck=w_neck,
            w_top=w_top,
            h_neck=h_neck,
            h_total=h_total,
            upside_down=upside_down,
            phase_origin_y=phase_origin_y,
            end_margin=end_margin,
            end_parting_chamfer=end_parting_chamfer,
            recessed_seam_caps=recessed_seam_caps,
            monolithic_lugs=True,
            two_quad_end_caps=True,
            mat_index=mi,
        )

    deck_set = set(deck_faces)
    deck_mat = deck_faces[0].material_index
    deck_verts = {v for f in deck_faces for v in f.verts}
    x_deck_l = min(float(v.co.x) for v in deck_verts)
    x_deck_r = max(float(v.co.x) for v in deck_verts)
    y_deck_0 = min(float(v.co.y) for v in deck_verts)
    y_deck_1 = max(float(v.co.y) for v in deck_verts)

    # Check if host deck is wide enough to host the rail neck cleanly
    if x_deck_l > -hw_n + 2e-4 or x_deck_r < hw_n - 2e-4:
        return add_quad_picatinny_rail_y(
            bm,
            y0_req,
            y1_req,
            zb,
            pitch=pitch,
            lug_len=lug_len,
            w_neck=w_neck,
            w_top=w_top,
            h_neck=h_neck,
            h_total=h_total,
            upside_down=upside_down,
            phase_origin_y=phase_origin_y,
            end_margin=end_margin,
            end_parting_chamfer=end_parting_chamfer,
            recessed_seam_caps=recessed_seam_caps,
            monolithic_lugs=True,
            two_quad_end_caps=True,
            mat_index=mi,
        )

    # Snap nearly-flush rail ends directly to deck ends so zero micro-sliver gaps form
    y0_r = y_deck_0 if abs(y0_req - y_deck_0) <= 3e-4 else max(y_deck_0, y0_req)
    y1_r = y_deck_1 if abs(y1_req - y_deck_1) <= 3e-4 else min(y_deck_1, y1_req)
    flush_start = abs(y0_r - y_deck_0) <= 3e-4
    flush_end = abs(y1_r - y_deck_1) <= 3e-4

    # Extract ordered outer boundary chains of `deck_faces` BEFORE deleting `deck_faces`
    L_host = sorted([v for v in deck_verts if abs(float(v.co.x) - x_deck_l) <= 2e-4], key=lambda v: float(v.co.y))
    R_host = sorted([v for v in deck_verts if abs(float(v.co.x) - x_deck_r) <= 2e-4], key=lambda v: float(v.co.y))
    rear_vs = sorted([v for v in deck_verts if abs(float(v.co.y) - y_deck_0) <= 2e-4], key=lambda v: float(v.co.x))
    front_vs = sorted([v for v in deck_verts if abs(float(v.co.y) - y_deck_1) <= 2e-4], key=lambda v: float(v.co.x))

    if len(L_host) < 2 or len(R_host) < 2:
        return add_quad_picatinny_rail_y(
            bm, y0_r, y1_r, zb, pitch=pitch, lug_len=lug_len, w_neck=w_neck, w_top=w_top,
            h_neck=h_neck, h_total=h_total, upside_down=upside_down, phase_origin_y=phase_origin_y,
            end_margin=end_margin, end_parting_chamfer=end_parting_chamfer,
            recessed_seam_caps=recessed_seam_caps, monolithic_lugs=True, two_quad_end_caps=True, mat_index=mi,
        )

    # Identify strictly interior deck edges/verts so we clean them out after removing deck_faces
    int_edges = [
        e
        for e in {ee for f in deck_faces for ee in f.edges}
        if all(lf in deck_set for lf in e.link_faces)
    ]
    int_verts = [
        v for v in deck_verts if all(lf in deck_set for lf in v.link_faces)
    ]
    bmesh.ops.delete(bm, geom=deck_faces, context="FACES_ONLY")
    for ie in int_edges:
        if ie.is_valid and not ie.link_faces:
            bm.edges.remove(ie)
    for iv in int_verts:
        if iv.is_valid and not iv.link_faces and not iv.link_edges:
            bm.verts.remove(iv)

    # 2. Emit the monolithic 1-island Picatinny rail with `open_bottom=True` flush at `z == zb`!
    #    Do NOT inject arbitrary host pocket-bay Y ticks into recoil slot valleys (where a tick 0.44 mm
    #    from a lug edge slices a 17.4 mm valley into a 39.6x sliver!); `_bridge_shoulder` bridges
    #    any host deck stations cleanly onto the rail's exact lug/valley stations!
    lugs, y_stations, bot_l, bot_r = _build_monolithic_picatinny_rail_y(
        bm,
        y0_r,
        y1_r,
        zb,
        pitch=pitch,
        lug_len=lug_len,
        w_neck=w_neck,
        w_top=w_top,
        h_neck=h_neck,
        h_total=h_total,
        upside_down=upside_down,
        phase_origin_y=phase_origin_y,
        end_margin=end_margin,
        end_parting_chamfer=end_parting_chamfer,
        recessed_seam_caps=recessed_seam_caps,
        two_quad_end_caps=True,
        open_bottom=True,
        mat_index=mi,
        extra_y_stations=(),
    )

    def _emit_deck_face(vs: Sequence[Any], *, flip_f: bool = False, mat_i: int = deck_mat) -> None:
        ordered = list(reversed(vs)) if (flip_f ^ bool(upside_down)) else list(vs)
        if len(set(ordered)) < 3:
            return
        try:
            f = bm.faces.new(ordered)
            f.material_index = mat_i
            f.smooth = False
        except ValueError:
            pass

    def _split_adj_edge_chain(
        host_chain: list[Any],
        x_edge: float,
        shoulder_w: float,
    ) -> list[Any]:
        """Insert rail start/end AND aspect-safe `~3:1` intermediate stations on `host_chain` by
        re-bridging ONLY the single adjacent planar chamfer/side quad (`f_adj`) — ZERO T-junctions!
        """
        # For narrow deck shoulders (<= 4 mm), lock host splits near ~1 Picatinny pitch (~10 mm) at
        # valley midpoints so every shoulder transition is a clean <= 3:1 pure-quad row (AR <= 7.0)!
        if shoulder_w <= 0.0042:
            max_host_span = max(0.0085, min(0.0115, 3.6 * max(0.0015, shoulder_w)))
        else:
            max_host_span = max(0.012, min(0.022, 5.5 * max(0.0015, shoulder_w)))
        valley_mids = (
            [0.5 * (lugs[i][1] + lugs[i + 1][0]) for i in range(len(lugs) - 1)]
            if len(lugs) >= 2
            else list(y_stations)
        )
        out_chain: list[Any] = [host_chain[0]]

        for idx_h in range(len(host_chain) - 1):
            va = host_chain[idx_h]
            vb = host_chain[idx_h + 1]
            ya, yb = float(va.co.y), float(vb.co.y)
            e_ab = bm.edges.get((va, vb))
            f_adj = e_ab.link_faces[0] if (e_ab is not None and len(e_ab.link_faces) == 1) else None

            # Collect required split Y coordinates strictly inside (ya, yb)
            req_splits: list[float] = []
            if (not flush_start) and (ya + 3e-4 < y0_r < yb - 3e-4):
                req_splits.append(y0_r)
            if (not flush_end) and (ya + 3e-4 < y1_r < yb - 3e-4):
                req_splits.append(y1_r)

            # Check if f_adj is a wide planar quad (`width >= 3.5 mm`) supporting clean 3:1 reduction
            adj_quad_info: tuple[Any, Any, bool, int, bool] | None = None
            if f_adj is not None and len(f_adj.verts) == 4:
                fvs = list(f_adj.verts)
                ia = fvs.index(va)
                if fvs[(ia + 1) % 4] == vb:
                    opp_b, opp_a = fvs[(ia + 2) % 4], fvs[(ia + 3) % 4]
                    f_flip = False
                elif fvs[(ia - 1) % 4] == vb:
                    opp_a, opp_b = fvs[(ia + 1) % 4], fvs[(ia + 2) % 4]
                    f_flip = True
                else:
                    opp_a = opp_b = None
                    f_flip = False
                if opp_a is not None and opp_b is not None:
                    adj_w = 0.5 * (float((opp_a.co - va.co).length) + float((opp_b.co - vb.co).length))
                    if adj_w >= 0.0035:
                        adj_quad_info = (opp_a, opp_b, f_flip, f_adj.material_index, f_adj.smooth)

            # Subdivide long rail-covered spans on `host_chain` at valley midpoints (~10 mm -> clean 3:1!)
            if adj_quad_info is not None:
                cov_a = max(ya, y0_r)
                cov_b = min(yb, y1_r)
                if cov_b - cov_a > max_host_span:
                    inner_rail_ys = [ys for ys in valley_mids if cov_a + 0.0032 < ys < cov_b - 0.0032]
                    last_y = cov_a
                    for ry in inner_rail_ys:
                        if (ry - last_y) >= max_host_span * 0.72 and (cov_b - ry) >= max_host_span * 0.55:
                            req_splits.append(ry)
                            last_y = ry

            # Deduplicate split Y coordinates
            req_splits.sort()
            clean_splits: list[float] = []
            for sy in req_splits:
                if not clean_splits or (sy - clean_splits[-1]) >= 4e-4:
                    clean_splits.append(sy)

            if not clean_splits:
                out_chain.append(vb)
                continue

            if adj_quad_info is not None and f_adj is not None and f_adj.is_valid:
                opp_a, opp_b, f_flip, f_mat, f_sm = adj_quad_info
                mid_vs = [bm.verts.new((x_edge, sy, zb)) for sy in clean_splits]
                bmesh.ops.delete(bm, geom=[f_adj], context="FACES_ONLY")
                if e_ab is not None and e_ab.is_valid and not e_ab.link_faces:
                    bm.edges.remove(e_ab)
                sub_chain = [va] + mid_vs + [vb]
                new_fs = qf.emit_local_density_transition(
                    bm, sub_chain, [opp_a, opp_b],
                    pure_quad=True, flip=f_flip, mat_idx=f_mat, max_aspect=8.0, max_corner_valence=6,
                )
                for nf in new_fs:
                    nf.smooth = f_sm
                out_chain.extend(mid_vs)
                out_chain.append(vb)
            elif f_adj is not None and f_adj.is_valid:
                # Non-quad or narrow adjacent face: split edge directly & locally retriangulate ONLY f_adj
                mid_vs = [bm.verts.new((x_edge, sy, zb)) for sy in clean_splits]
                fvs = list(f_adj.verts)
                f_mat, f_sm = f_adj.material_index, f_adj.smooth
                ia = fvs.index(va)
                if fvs[(ia + 1) % len(fvs)] == vb:
                    new_loop = fvs[: ia + 1] + mid_vs + fvs[ia + 1 :]
                else:
                    ib = fvs.index(vb)
                    new_loop = fvs[: ib + 1] + list(reversed(mid_vs)) + fvs[ib + 1 :]
                bmesh.ops.delete(bm, geom=[f_adj], context="FACES_ONLY")
                if e_ab is not None and e_ab.is_valid and not e_ab.link_faces:
                    bm.edges.remove(e_ab)
                try:
                    f_ng = bm.faces.new(new_loop)
                    f_ng.material_index = f_mat
                    f_ng.smooth = f_sm
                    if len(new_loop) > 4:
                        res_t = bmesh.ops.triangulate(bm, faces=[f_ng], quad_method="BEAUTY", ngon_method="BEAUTY")
                        for tf in res_t.get("faces", []):
                            tf.material_index = f_mat
                            tf.smooth = f_sm
                except ValueError:
                    pass
                out_chain.extend(mid_vs)
                out_chain.append(vb)
            else:
                out_chain.append(vb)

        return out_chain

    sh_l = abs(-hw_n - x_deck_l)
    sh_r = abs(x_deck_r - hw_n)

    if sh_l <= 4e-4 and sh_r <= 4e-4:
        # Deck width == rail neck width: snap rail bottom directly onto deck creases!
        for v in bot_l:
            v.co.x = x_deck_l
        for v in bot_r:
            v.co.x = x_deck_r
        L_ext = _split_adj_edge_chain(L_host, x_deck_l, 0.0040)
        R_ext = _split_adj_edge_chain(R_host, x_deck_r, 0.0040)
        # Re-weld rail bottom to L_ext / R_ext cleanly
        bmesh.ops.remove_doubles(bm, verts=list(set(bot_l + bot_r + L_ext + R_ext)), dist=2e-4)
    else:
        L_ext = _split_adj_edge_chain(L_host, x_deck_l, sh_l)
        R_ext = _split_adj_edge_chain(R_host, x_deck_r, sh_r)

        def _bridge_shoulder(host_ext: list[Any], rail_bot: list[Any], *, is_left: bool) -> None:
            # Filter host_ext vertices inside [y0_r, y1_r]
            h_cov = [v for v in host_ext if y0_r - 3e-4 <= float(v.co.y) <= y1_r + 3e-4]
            if len(h_cov) < 2:
                return
            r_ys = [float(v.co.y) for v in rail_bot]
            flip_sh = bool(upside_down) if is_left else (not upside_down)
            # Group monotonic (host_slice, rail_slice) intervals cleanly even when host_ext has dense
            # pocket-bay ticks inside a single Picatinny lug/valley interval!
            n_r = len(rail_bot)
            n_h = len(h_cov)
            r_idxs: list[int] = [0]
            for hv in h_cov[1:-1]:
                hy = float(hv.co.y)
                best_i = min(range(n_r), key=lambda k: abs(r_ys[k] - hy))
                best_i = max(r_idxs[-1], min(n_r - 1, best_i))
                r_idxs.append(best_i)
            r_idxs.append(n_r - 1)

            k = 0
            while k < n_h - 1:
                ia = r_idxs[k]
                k_end = k + 1
                while k_end < n_h - 1 and r_idxs[k_end] == ia:
                    k_end += 1
                ib = r_idxs[k_end]
                if ib == ia and k_end == n_h - 1:
                    ib = n_r - 1
                d_slice = rail_bot[ia : ib + 1]
                h_slice = h_cov[k : k_end + 1]
                if len(d_slice) == 2 and len(h_slice) == 2:
                    _emit_deck_face((d_slice[0], d_slice[1], h_slice[1], h_slice[0]), flip_f=(not is_left))
                elif len(d_slice) >= len(h_slice):
                    qf.emit_local_density_transition(
                        bm, d_slice, h_slice, pure_quad=False, flip=flip_sh,
                        mat_idx=deck_mat, max_aspect=8.0, max_corner_valence=6,
                    )
                else:
                    qf.emit_local_density_transition(
                        bm, h_slice, d_slice, pure_quad=False, flip=(not flip_sh),
                        mat_idx=deck_mat, max_aspect=8.0, max_corner_valence=6,
                    )
                k = k_end

        _bridge_shoulder(L_ext, bot_l, is_left=True)
        _bridge_shoulder(R_ext, bot_r, is_left=False)

        # 3. Close rear & front ends cleanly (either uncovered deck quads OR flush end-cap split!)
        def _split_flush_end_cap(v_l: Any, v_r: Any, rb_l: Any, rb_r: Any) -> None:
            e_end = bm.edges.get((v_l, v_r))
            if e_end is None or len(e_end.link_faces) != 1:
                return
            f_cap = e_end.link_faces[0]
            f_mat, f_sm = f_cap.material_index, f_cap.smooth
            fvs = list(f_cap.verts)
            n_fv = len(fvs)
            il = fvs.index(v_l)
            fwd = (fvs[(il + 1) % n_fv] == v_r)
            if n_fv == 4:
                if fwd:
                    opp_r, opp_l = fvs[(il + 2) % 4], fvs[(il + 3) % 4]
                else:
                    opp_l, opp_r = fvs[(il + 1) % 4], fvs[(il + 2) % 4]
                bmesh.ops.delete(bm, geom=[f_cap], context="FACES_ONLY")
                if e_end.is_valid and not e_end.link_faces:
                    bm.edges.remove(e_end)
                h_rim = 0.5 * (float((opp_l.co - v_l.co).length) + float((opp_r.co - v_r.co).length))
                w_mid = float((rb_r.co - rb_l.co).length)
                if h_rim > 1e-6 and (w_mid / h_rim) > 3.4:
                    # Full-height center quad + 2 crisp side tris avoids halving thin 2-3.5 mm end rims!
                    new_fs = []
                    for vs_c in ((v_l, rb_l, opp_l), (rb_l, rb_r, opp_r, opp_l), (rb_r, v_r, opp_r)):
                        ord_c = list(vs_c) if fwd else list(reversed(vs_c))
                        if len(set(ord_c)) >= 3:
                            try:
                                nf = bm.faces.new(ord_c)
                                nf.material_index = f_mat
                                nf.smooth = f_sm
                                new_fs.append(nf)
                            except ValueError:
                                pass
                else:
                    # Pure-quad 3->1 bridge (`4` quads, ZERO extra triangles dumped onto `opp_l`/`opp_r`!)
                    new_fs = qf.emit_local_density_transition(
                        bm,
                        [v_l, rb_l, rb_r, v_r],
                        [opp_l, opp_r],
                        pure_quad=True,
                        flip=(not fwd),
                        mat_idx=f_mat,
                    )
                    for nf in new_fs:
                        nf.smooth = f_sm
            else:
                if fwd:
                    new_lp = fvs[: il + 1] + [rb_l, rb_r] + fvs[il + 1 :]
                else:
                    ir = fvs.index(v_r)
                    new_lp = fvs[: ir + 1] + [rb_r, rb_l] + fvs[ir + 1 :]
                bmesh.ops.delete(bm, geom=[f_cap], context="FACES_ONLY")
                if e_end.is_valid and not e_end.link_faces:
                    bm.edges.remove(e_end)
                try:
                    f_ng = bm.faces.new(new_lp)
                    f_ng.material_index = f_mat
                    f_ng.smooth = f_sm
                    res_t = bmesh.ops.triangulate(bm, faces=[f_ng], quad_method="BEAUTY", ngon_method="BEAUTY")
                    for tf in res_t.get("faces", []):
                        tf.material_index = f_mat
                        tf.smooth = f_sm
                except ValueError:
                    pass

        def _close_uncovered_end(
            host_l_pre: list[Any],
            host_r_pre: list[Any],
            end_vs: list[Any],
            rb_l: Any,
            rb_r: Any,
            *,
            is_rear: bool,
        ) -> None:
            # host_l_pre / host_r_pre run from deck end -> rail end (len >= 2)
            # Bridge any blank quads strictly outside the final span adjacent to rail end
            n_seg = min(len(host_l_pre), len(host_r_pre)) - 1
            for k in range(n_seg - 1):
                if is_rear:
                    _emit_deck_face((host_l_pre[k], host_r_pre[k], host_r_pre[k + 1], host_l_pre[k + 1]))
                else:
                    _emit_deck_face((host_r_pre[k], host_l_pre[k], host_l_pre[k + 1], host_r_pre[k + 1]))
            # Final span touching rail end: bridge [vl_end, rb_l, rb_r, vr_end] -> back edge!
            vl_at = host_l_pre[-1]
            vr_at = host_r_pre[-1]
            back_chain = end_vs if (n_seg == 1 and len(end_vs) >= 2) else [host_l_pre[-2], host_r_pre[-2]]
            rail_chain = [vl_at, rb_l, rb_r, vr_at]
            span_end = abs(float(vl_at.co.y) - float(back_chain[0].co.y))
            if len(back_chain) == 2 and span_end < 0.0025:
                # Crisp 1-trapezoid + 2-corner-tri bridge on thin <2.5 mm end collar
                bl0, br0 = back_chain[0], back_chain[1]
                if is_rear:
                    _emit_deck_face((bl0, rb_l, vl_at))
                    _emit_deck_face((bl0, br0, rb_r, rb_l))
                    _emit_deck_face((br0, vr_at, rb_r))
                else:
                    _emit_deck_face((bl0, vl_at, rb_l))
                    _emit_deck_face((br0, bl0, rb_l, rb_r))
                    _emit_deck_face((br0, rb_r, vr_at))
            else:
                # Rear: back_chain at -Y, rail_chain at +Y -> (rail -> back) moves -Y -> (+X) x (-Y) = -Z (flip=not upside_down)
                # Front: back_chain at +Y, rail_chain at -Y -> (rail -> back) moves +Y -> (+X) x (+Y) = +Z (flip=upside_down)
                qf.emit_local_density_transition(
                    bm,
                    rail_chain,
                    back_chain,
                    flip=(not upside_down) if is_rear else bool(upside_down),
                    mat_idx=deck_mat,
                    max_aspect=8.0,
                    max_corner_valence=6,
                )

        if flush_start:
            _split_flush_end_cap(L_ext[0], R_ext[0], bot_l[0], bot_r[0])
        else:
            l_pre = [v for v in L_ext if float(v.co.y) <= y0_r + 3e-4]
            r_pre = [v for v in R_ext if float(v.co.y) <= y0_r + 3e-4]
            if len(l_pre) >= 2 and len(r_pre) >= 2:
                _close_uncovered_end(l_pre, r_pre, rear_vs, bot_l[0], bot_r[0], is_rear=True)

        if flush_end:
            _split_flush_end_cap(L_ext[-1], R_ext[-1], bot_l[-1], bot_r[-1])
        else:
            l_post = list(reversed([v for v in L_ext if float(v.co.y) >= y1_r - 3e-4]))
            r_post = list(reversed([v for v in R_ext if float(v.co.y) >= y1_r - 3e-4]))
            if len(l_post) >= 2 and len(r_post) >= 2:
                _close_uncovered_end(l_post, r_post, front_vs, bot_l[-1], bot_r[-1], is_rear=False)

    bm.normal_update()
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
    monolithic_lugs: bool = True,
    two_quad_end_caps: bool = True,
    mat_index: int = 0,
) -> list[tuple[float, float]]:
    """Build a vertical MIL-STD-1913 stock-mount rail facing `-Y` at `y = y_face`.

    Upgraded v2.5 monolithic architecture (`monolithic_lugs=True`, `two_quad_end_caps=True`):
    1 single watertight manifold island (every lug extruded directly from its matched spine quad,
    0 loose lug islands, 0 internal faces) + exact 2-quad strictly convex top/bottom caps!
    """
    qf = _import_quadflow()
    z0_f, z1_f = sorted((float(z0), float(z1)))
    if z1_f - z0_f < 1e-4:
        return []

    hw_n = 0.5 * float(w_neck)
    hw_t = 0.5 * float(w_top)
    hw_cap = 0.5 * max(float(w_neck), float(w_top) - 0.0024)
    hw_slot = min(hw_t - 0.0005, max(hw_n + 0.0006, hw_n + 0.32 * (hw_t - hw_n)))

    d_tot = max(0.0036, float(depth))
    y_base = float(y_face)
    y_neck = y_base - d_tot * 0.33
    y_slot = y_base - d_tot * 0.67
    y_peak = y_base - d_tot * 0.84
    y_tip = y_base - d_tot
    mi = int(mat_index)

    raw_lugs = picatinny_lug_spans(z0_f, z1_f, pitch=pitch, lug_len=lug_len)
    lugs: list[tuple[float, float]] = []
    for la, lb in raw_lugs:
        la_c = max(z0_f + 0.00035, float(la))
        lb_c = min(z1_f - 0.00035, float(lb))
        if lb_c - la_c >= 0.0010:
            lugs.append((la_c, lb_c))

    if not monolithic_lugs:
        add_quad_box_bm(bm, -hw_n, hw_n, y_neck, y_base, z0_f, z1_f)
        for lz0, lz1 in lugs:
            pts_a = [
                (-hw_slot, y_slot, lz0),
                (-hw_t, y_peak, lz0),
                (-hw_cap, y_tip, lz0),
                ( hw_cap, y_tip, lz0),
                ( hw_t, y_peak, lz0),
                ( hw_slot, y_slot, lz0),
            ]
            pts_b = [(x, y, lz1) for (x, y, _z) in pts_a]
            ra = [bm.verts.new(p) for p in pts_a]
            rb = [bm.verts.new(p) for p in pts_b]
            _bridge_rings_quad(bm, ra, rb, closed=True)
            qf.cap_concave_rail_profile_2quads(bm, ra, neck_indices=(1, 4), flip=False, mat_index=mi)
            qf.cap_concave_rail_profile_2quads(bm, rb, neck_indices=(1, 4), flip=True, mat_index=mi)
        return lugs

    raw_zs: list[float] = [z0_f, z1_f]
    for la, lb in lugs:
        raw_zs.append(la)
        raw_zs.append(lb)
    raw_zs.sort()
    z_stations: list[float] = [raw_zs[0]]
    for zv in raw_zs[1:]:
        if zv - z_stations[-1] >= 1.5e-4:
            z_stations.append(zv)
        elif abs(zv - z1_f) < 1e-7:
            z_stations[-1] = z1_f

    def _f(vs: Sequence[Any]) -> None:
        if len(set(vs)) < 3:
            return
        try:
            f = bm.faces.new(vs)
            f.material_index = mi
            f.smooth = False
        except ValueError:
            pass

    # Symmetric 6-gon in (X, Y) ordered CW looking from +Z so (edge) x (+Z) points strictly OUTWARD!
    # Check: (-hn, y_base) -> (-hn, y_neck) moves -Y -> (-Y) x (+Z) = -X (OUTWARD LEFT!).
    # (-hs, y_slot) -> (+hs, y_slot) moves +X -> (+X) x (+Z) = -Y (OUTWARD REAR!).
    # (+hn, y_neck) -> (+hn, y_base) moves +Y -> (+Y) x (+Z) = +X (OUTWARD RIGHT!).
    # (+hn, y_base) -> (-hn, y_base) moves -X -> (-X) x (+Z) = +Y (OUTWARD FRONT!).
    rings = [
        [
            bm.verts.new((-hw_n,    y_base, zv)),  # 0: base-left
            bm.verts.new((-hw_n,    y_neck, zv)),  # 1: reflex neck-left
            bm.verts.new((-hw_slot, y_slot, zv)),  # 2: slot-shoulder-left
            bm.verts.new(( hw_slot, y_slot, zv)),  # 3: slot-shoulder-right
            bm.verts.new(( hw_n,    y_neck, zv)),  # 4: reflex neck-right
            bm.verts.new(( hw_n,    y_base, zv)),  # 5: base-right
        ]
        for zv in z_stations
    ]

    def _is_lug_z(za: float, zb_v: float) -> bool:
        zm = 0.5 * (za + zb_v)
        return any(la - 5e-5 <= zm <= lb + 5e-5 for la, lb in lugs)

    for i in range(len(z_stations) - 1):
        ra, rb = rings[i], rings[i + 1]
        for k in (0, 1, 3, 4, 5):
            kn = (k + 1) % 6
            _f((ra[k], ra[kn], rb[kn], rb[k]))
        if _is_lug_z(z_stations[i], z_stations[i + 1]):
            za, zb_v = z_stations[i], z_stations[i + 1]
            la_pl = bm.verts.new((-hw_t, y_peak, za))
            la_cl = bm.verts.new((-hw_cap, y_tip, za))
            la_cr = bm.verts.new((+hw_cap, y_tip, za))
            la_pr = bm.verts.new((+hw_t, y_peak, za))

            lb_pl = bm.verts.new((-hw_t, y_peak, zb_v))
            lb_cl = bm.verts.new((-hw_cap, y_tip, zb_v))
            lb_cr = bm.verts.new((+hw_cap, y_tip, zb_v))
            lb_pr = bm.verts.new((+hw_t, y_peak, zb_v))

            _f((ra[2], la_pl, lb_pl, rb[2]))
            _f((la_pl, la_cl, lb_cl, lb_pl))
            _f((la_cl, la_cr, lb_cr, lb_cl))
            _f((la_cr, la_pr, lb_pr, lb_cr))
            _f((la_pr, ra[3], rb[3], lb_pr))

            # Bottom & top convex lug caps: 1 center quad + 2 crisp 45-deg ear tris (0 coplanar long edges!)
            _f((la_cl, la_pl, ra[2]))
            _f((ra[3], la_cr, la_cl, ra[2]))
            _f((ra[3], la_pr, la_cr))
            _f((rb[2], lb_pl, lb_cl))
            _f((rb[2], lb_cl, lb_cr, rb[3]))
            _f((lb_cr, lb_pr, rb[3]))
        else:
            _f((ra[2], ra[3], rb[3], rb[2]))

    if two_quad_end_caps:
        qf.cap_concave_rail_profile_2quads(bm, rings[0], neck_indices=(1, 4), flip=True, mat_index=mi)
        qf.cap_concave_rail_profile_2quads(bm, rings[-1], neck_indices=(1, 4), flip=False, mat_index=mi)
    else:
        _strip_cap_quads(bm, rings[0], flip=True)
        _strip_cap_quads(bm, rings[-1], flip=False)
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
    side_dent_depth: float = 0.0026,
    side_dent_z_frac: tuple[float, float] = (0.10, 0.38),
    side_dent_y_center: float = 0.12,
    side_dent_y_sigma: float = 0.48,
    palm_swell_depth: float = 0.0014,
    palm_swell_z_frac: tuple[float, float] = (0.42, 0.84),
) -> None:
    """Loft a smooth pure-quad ergonomic pistol grip or vertical foregrip from elliptical/superellipse stations.

    Defaults to `superellipse_p=2.0` (`segs=24`) for true rounded anatomical curvature (avoiding boxy
    `p=2.6` squircle flanks), with bilateral `-X`/`+X` concave thumb/trigger-finger side dents
    (`side_dent_depth=2.6 mm` across upper neck `side_dent_z_frac=(0.10, 0.38)`) and ergonomic lower
    palm swell (`palm_swell_depth=1.4 mm` across `palm_swell_z_frac=(0.42, 0.84)`).
    Each station in `rings_spec` is `(y_center, z_level, half_width_x, half_depth_y, pitch_rad)`.
    Produces 100% aligned quad rings + concentric strip caps (ZERO Delaunay spiderwebs!).
    """
    if len(rings_spec) < 2:
        return
    n_seg = max(8, int(segs) + (int(segs) % 2))
    p_exp = max(1.5, float(superellipse_p))
    inv_p = 2.0 / p_exp
    fp = float(front_pinch)
    rs = float(rear_swell)

    dent_d = max(0.0, float(side_dent_depth))
    z_d0, z_d1 = sorted((float(side_dent_z_frac[0]), float(side_dent_z_frac[1])))
    dent_yc = float(side_dent_y_center)
    dent_sig = max(0.08, float(side_dent_y_sigma))

    palm_d = max(0.0, float(palm_swell_depth))
    z_p0, z_p1 = sorted((float(palm_swell_z_frac[0]), float(palm_swell_z_frac[1])))

    z_vals = [float(r[1]) for r in rings_spec]
    z_top = max(z_vals)
    z_bot = min(z_vals)
    z_span = max(1e-5, z_top - z_bot)

    rings: list[list[Any]] = []
    for yc, zc, hx, hy, pitch in rings_spec:
        zc_f = float(zc)
        hx_f = float(hx)
        hy_f = float(hy)
        f_z = (z_top - zc_f) / z_span  # 0.0 at upper tang -> 1.0 at grip base

        # Smooth C^1 raised-cosine vertical envelope for bilateral upper-neck concave thumb/index dents
        if dent_d > 1e-7 and z_d0 < f_z < z_d1 and (z_d1 - z_d0) > 1e-5:
            u_z = (f_z - z_d0) / (z_d1 - z_d0)
            w_z_dent = 0.5 * (1.0 - math.cos(2.0 * math.pi * u_z))
        else:
            w_z_dent = 0.0

        # Smooth C^1 vertical envelope for ergonomic mid-lower palm swell
        if palm_d > 1e-7 and z_p0 < f_z < z_p1 and (z_p1 - z_p0) > 1e-5:
            u_p = (f_z - z_p0) / (z_p1 - z_p0)
            w_z_palm = 0.5 * (1.0 - math.cos(2.0 * math.pi * u_p))
        else:
            w_z_palm = 0.0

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
            abs_lx = abs(sx) * hx_f * w_scale

            if w_z_dent > 1e-6 and abs(sx) > 1e-6:
                # True lateral XY+XZ concave saddle on both -X and +X flanks around sy = dent_yc
                w_y_dent = math.exp(-1.8 * ((sy - dent_yc) / dent_sig) ** 2)
                abs_lx -= dent_d * w_z_dent * (abs(sx) ** 1.15) * w_y_dent
            if w_z_palm > 1e-6 and abs(sx) > 1e-6:
                w_y_palm = math.exp(-0.5 * ((sy + 0.18) / 0.65) ** 2)
                abs_lx += palm_d * w_z_palm * (abs(sx) ** 1.10) * w_y_palm

            abs_lx = max(abs(sx) * hx_f * 0.35, abs_lx)
            lx = math.copysign(abs_lx, sx) if abs(sx) > 1e-8 else 0.0
            ly = sy * hy_f
            wy = float(yc) + ly * cp
            wz = zc_f + ly * sp
            ring.append(bm.verts.new((lx, wy, wz)))
        rings.append(ring)

    for r_a, r_b in zip(rings[:-1], rings[1:]):
        _bridge_rings_quad(bm, r_a, r_b, closed=True)
    if cap_top:
        _strip_cap_quads(bm, rings[0], flip=False)
    if cap_bottom:
        _strip_cap_quads(bm, rings[-1], flip=True)
    # Enforce outward winding regardless of whether caller ordered rings_spec top-to-bottom or bottom-to-top
    if len(rings_spec) >= 2 and float(rings_spec[0][1]) > float(rings_spec[-1][1]):
        _, bmesh, _ = _require_blender()
        grip_vset = {v for rg in rings for v in rg}
        grip_faces = [f for f in bm.faces if all(v in grip_vset for v in f.verts)]
        if grip_faces:
            bmesh.ops.reverse_faces(bm, faces=grip_faces)


def _split_ccw_contour_into_4_sides(
    pts_uv: Sequence[tuple[float, float]],
) -> tuple[int, int, int, int]:
    """Return strict cyclic CCW corner split indices `(i_bl, i_br, i_tr, i_tl)` for a closed 2D loop.

    Uses exact vertex outward normals (dominant) + normalized position tiebreaker so 45/135/225/315 deg
    arc midpoints are always selected identically regardless of rectangle aspect ratio (1:1 to 100:1).
    """
    k = len(pts_uv)
    if k < 4:
        return (0, 0, 0, 0)
    us = [float(p[0]) for p in pts_uv]
    vs = [float(p[1]) for p in pts_uv]
    cu = 0.5 * (min(us) + max(us))
    cv = 0.5 * (min(vs) + max(vs))
    hu = max(1e-6, 0.5 * (max(us) - min(us)))
    hv = max(1e-6, 0.5 * (max(vs) - min(vs)))
    nu = [(u - cu) / hu for u in us]
    nv = [(v - cv) / hv for v in vs]

    # Compute outward unit normal per edge & per vertex for CCW loop
    edge_n: list[tuple[float, float]] = []
    for i in range(k):
        dx = us[(i + 1) % k] - us[i]
        dy = vs[(i + 1) % k] - vs[i]
        ln = math.hypot(dx, dy)
        edge_n.append((dy / ln, -dx / ln) if ln > 1e-12 else (0.0, 0.0))
    vnx: list[float] = []
    vny: list[float] = []
    for i in range(k):
        nx = edge_n[(i - 1) % k][0] + edge_n[i][0]
        ny = edge_n[(i - 1) % k][1] + edge_n[i][1]
        nl = math.hypot(nx, ny)
        if nl > 1e-9:
            vnx.append(nx / nl)
            vny.append(ny / nl)
        else:
            vnx.append(nu[i])
            vny.append(nv[i])

    def _sc(idx: int, su: float, sv: float) -> float:
        return (su * vnx[idx] + sv * vny[idx]) + 0.15 * (su * nu[idx] + sv * nv[idx])

    i_bl = max(range(k), key=lambda idx: _sc(idx, -1.0, -1.0))
    s_br = [_sc((i_bl + o) % k, +1.0, -1.0) for o in range(k)]
    s_tr = [_sc((i_bl + o) % k, +1.0, +1.0) for o in range(k)]
    s_tl = [_sc((i_bl + o) % k, -1.0, +1.0) for o in range(k)]

    best_o1_up_to = [1] * k
    cur_b1 = 1
    for o in range(1, k):
        if s_br[o] > s_br[cur_b1]:
            cur_b1 = o
        best_o1_up_to[o] = cur_b1

    best_o3_from = [k - 1] * k
    cur_b3 = k - 1
    for o in range(k - 1, 0, -1):
        if s_tl[o] > s_tl[cur_b3]:
            cur_b3 = o
        best_o3_from[o] = cur_b3

    best_score = -1e18
    best_trip = (1, 2, 3)
    for o2 in range(2, k - 1):
        o1 = best_o1_up_to[o2 - 1]
        o3 = best_o3_from[o2 + 1]
        sc = s_br[o1] + s_tr[o2] + s_tl[o3]
        if sc > best_score:
            best_score = sc
            best_trip = (o1, o2, o3)

    return (
        i_bl,
        (i_bl + best_trip[0]) % k,
        (i_bl + best_trip[1]) % k,
        (i_bl + best_trip[2]) % k,
    )


def _extract_cyclic_chain(seq: Sequence[Any], i_start: int, i_end: int) -> list[Any]:
    """Return inclusive CCW slice from `i_start` to `i_end` wrapping around `seq`."""
    n = len(seq)
    out = [seq[i_start]]
    idx = i_start
    for _ in range(n):
        if idx == i_end:
            break
        idx = (idx + 1) % n
        out.append(seq[idx])
    return out


def _align_contour_side_parity(
    polys: list[list[tuple[float, float]]],
    bay_side_counts: tuple[int, int, int, int],
) -> tuple[list[list[tuple[float, float]]], tuple[int, int, int, int]]:
    """Optionally split ONE flat straight edge on any odd-parity side so surrounding strips stay 100% pure-quad.

    NEVER touches circular corner fillet arc chords (only splits straight edges >= 1.8x min side chord length).
    """
    if not polys or len(polys[0]) < 4:
        return polys, (0, 0, 0, 0)
    work = [list(p) for p in polys]
    corners = _split_ccw_contour_into_4_sides(work[0])
    # Collect straight-edge midpoint insertions (at most 1 per side) on the outer reference polygon
    insert_after_indices: list[int] = []
    n = len(work[0])
    side_pairs = [
        (corners[0], corners[1]),
        (corners[1], corners[2]),
        (corners[2], corners[3]),
        (corners[3], corners[0]),
    ]
    for s_idx, (ia, ib) in enumerate(side_pairs):
        chain_idxs: list[int] = [ia]
        cur = ia
        while cur != ib:
            cur = (cur + 1) % n
            chain_idxs.append(cur)
        n_edges = len(chain_idxs) - 1
        m_edges = bay_side_counts[s_idx]
        if n_edges >= 1 and ((n_edges - m_edges) % 2 == 1):
            edge_lens = [
                math.hypot(
                    work[0][chain_idxs[k + 1]][0] - work[0][chain_idxs[k]][0],
                    work[0][chain_idxs[k + 1]][1] - work[0][chain_idxs[k]][1],
                )
                for k in range(n_edges)
            ]
            max_l = max(edge_lens)
            min_l = max(1e-9, min(edge_lens))
            if n_edges == 1 or max_l >= 1.65 * min_l:
                best_k = max(range(n_edges), key=lambda k: edge_lens[k])
                insert_after_indices.append(chain_idxs[best_k])

    if insert_after_indices:
        # Insert midpoints in descending index order so earlier indices stay valid across all concentric rings!
        for ins_i in sorted(set(insert_after_indices), reverse=True):
            for p_ring in work:
                ln = len(p_ring)
                a = p_ring[ins_i]
                b = p_ring[(ins_i + 1) % ln]
                p_ring.insert(ins_i + 1, (0.5 * (a[0] + b[0]), 0.5 * (a[1] + b[1])))
        corners = _split_ccw_contour_into_4_sides(work[0])
    return work, corners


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
    slot_corner_radius: float = 0.0,
    slot_corner_segs: int = 3,
    slot_style: str = "rect_rounded",
    dissolve_flat_loops: bool = True,
    use_concentric_bay_grid: bool = True,
    even_wall_offset: bool = True,
    coplanar_end_rims: bool = True,
) -> None:
    """Build a watertight octagonal handguard with `mk116`-grade filleted M-LOK / KeyMod / rounded-rect slots.

    Upgraded v2.5 universal topology:
    - `even_wall_offset=True`: exact perpendicular mitered inner wall via
      `quadflow.build_even_thickness_hollow_shell_profile` (1.000 uniform wall thickness across
      straight walls AND 45-deg chamfers, zero `sqrt(2)` pinch!).
    - `coplanar_end_rims=True`: projects outer & inner front/rear end-rims onto exact rim planes
      via `quadflow.project_rim_ring_coplanar` (`0.0000 mm` flush `FLAT` rims even on angled cutbacks!).
    - `use_concentric_bay_grid=True`: emits `mk116`-scaled cutout panels via
      `quadflow.emit_cutout_concentric_bay_grid` (1 concentric quad holding loop, `v4` cutout rims,
      4 `v5` offset poles, orthogonal horizontal bridges, ZERO starburst fans!) wrapped cleanly by
      continuous full-wrap vertical bay-divider rings around the octagon.
    """
    _, bmesh, _ = _require_blender()
    qf = _import_quadflow()

    y0_f, y1_f = sorted((float(y0), float(y1)))
    span = y1_f - y0_f
    if span <= 0.01:
        return

    wh = max(0.005, float(w_half))
    hh = max(0.005, float(h_half))
    wt = max(0.0008, min(float(wall_t), wh * 0.44, hh * 0.44))
    ch_hi = min(float(chamfer), wh * 0.72, hh * 0.72)
    ch_lo_req = float(chamfer) if lower_chamfer is None else float(lower_chamfer)
    ch_lo = min(ch_lo_req, wh * 0.78, hh * 0.78)
    cs_req = max(0.0, min(float(slot_countersink), wt * 0.55))
    cutback = max(0.0, min(float(front_chin_cutback), span * 0.35))
    zc = float(z_center)

    # 8-vertex CW-in-(X,Z) octagon cross-section: (edge_k) x (+Y) points strictly OUTWARD!
    z_hi_out = zc + hh - ch_hi
    z_lo_out = zc - hh + ch_lo
    outer_xz: list[tuple[float, float]] = [
        (-wh + ch_hi, zc + hh),   # 0: Top-Left
        ( wh - ch_hi, zc + hh),   # 1: Top-Right
        ( wh,         z_hi_out),  # 2: Right-Top
        ( wh,         z_lo_out),  # 3: Right-Bot
        ( wh - ch_lo, zc - hh),   # 4: Bot-Right
        (-wh + ch_lo, zc - hh),   # 5: Bot-Left
        (-wh,         z_lo_out),  # 6: Left-Bot
        (-wh,         z_hi_out),  # 7: Left-Top
    ]

    if even_wall_offset:
        inner_xz = qf.build_even_thickness_hollow_shell_profile(outer_xz, wt, miter_limit=2.5)
        wh_in = abs(inner_xz[2][0])
        z_hi_in = inner_xz[2][1]
        z_lo_in = inner_xz[3][1]
    else:
        wh_in = max(0.003, wh - wt)
        hh_in = max(0.003, hh - wt)
        ch_hi_in = min(ch_hi, wh_in * 0.72, hh_in * 0.72)
        ch_lo_in = min(ch_lo, wh_in * 0.78, hh_in * 0.78)
        z_hi_in = zc + hh_in - ch_hi_in
        z_lo_in = zc - hh_in + ch_lo_in
        inner_xz = [
            (-wh_in + ch_hi_in, zc + hh_in),
            ( wh_in - ch_hi_in, zc + hh_in),
            ( wh_in,            z_hi_in),
            ( wh_in,            z_lo_in),
            ( wh_in - ch_lo_in, zc - hh_in),
            (-wh_in + ch_lo_in, zc - hh_in),
            (-wh_in,            z_lo_in),
            (-wh_in,            z_hi_in),
        ]

    # Exact coplanar front & rear rim 3D coordinates (fixes angled cutback inner/outer skew!)
    o_rear_pts = [(x, y0_f, z) for x, z in outer_xz]
    i_rear_raw = [(x, y0_f, z) for x, z in inner_xz]
    if coplanar_end_rims:
        i_rear_pts = qf.project_rim_ring_coplanar(
            o_rear_pts, i_rear_raw, (0.0, y0_f, zc), (0.0, -1.0, 0.0), ray_dir=(0.0, 1.0, 0.0)
        )
    else:
        i_rear_pts = i_rear_raw

    if cutback > 1e-5:
        if coplanar_end_rims:
            plane_o_f = (0.0, y1_f, zc + hh)
            plane_n_f = (0.0, 2.0 * hh, -cutback)
            o_front_pts = qf.project_rim_ring_coplanar(
                [], [(x, y1_f, z) for x, z in outer_xz], plane_o_f, plane_n_f, ray_dir=(0.0, 1.0, 0.0)
            )
            i_front_pts = qf.project_rim_ring_coplanar(
                o_front_pts, [(x, y1_f, z) for x, z in inner_xz], plane_o_f, plane_n_f, ray_dir=(0.0, 1.0, 0.0)
            )
        else:
            y_top_f, y_bot_f = y1_f, y1_f - cutback
            o_front_pts = [
                (outer_xz[k][0], y_top_f if k in (0, 1, 2, 7) else y_bot_f, outer_xz[k][1])
                for k in range(8)
            ]
            i_front_pts = [
                (inner_xz[k][0], y_top_f if k in (0, 1, 2, 7) else y_bot_f, inner_xz[k][1])
                for k in range(8)
            ]
    else:
        o_front_pts = [(x, y1_f, z) for x, z in outer_xz]
        i_front_raw = [(x, y1_f, z) for x, z in inner_xz]
        if coplanar_end_rims:
            i_front_pts = qf.project_rim_ring_coplanar(
                o_front_pts, i_front_raw, (0.0, y1_f, zc), (0.0, 1.0, 0.0), ray_dir=(0.0, 1.0, 0.0)
            )
        else:
            i_front_pts = i_front_raw

    bm_hg = bmesh.new()

    def _f(vs: Sequence[Any]) -> None:
        if len(set(vs)) < 3:
            return
        try:
            bm_hg.faces.new(vs)
        except ValueError:
            pass

    z_com_lo = max(z_lo_out, z_lo_in)
    z_com_hi = min(z_hi_out, z_hi_in)
    usable_z = z_com_hi - z_com_lo
    y_front_safe = min(o_front_pts[3][1], i_front_pts[3][1], o_front_pts[2][1], i_front_pts[2][1])
    usable_y0 = y0_f + 0.010
    usable_y1 = y_front_safe - 0.010

    st_low = str(slot_style or "rect_rounded").strip().lower()
    can_slot = (int(n_slots) > 0) and (usable_y1 - usable_y0 > int(n_slots) * 0.008) and (usable_z > 0.006)

    if not can_slot:
        o_rear = [bm_hg.verts.new(p) for p in o_rear_pts]
        o_front = [bm_hg.verts.new(p) for p in o_front_pts]
        i_rear = [bm_hg.verts.new(p) for p in i_rear_pts]
        i_front = [bm_hg.verts.new(p) for p in i_front_pts]
        for k in range(8):
            kn = (k + 1) % 8
            _f((o_rear[k], o_rear[kn], o_front[kn], o_front[k]))
            _f((i_rear[kn], i_rear[k], i_front[k], i_front[kn]))
            _f((o_rear[kn], o_rear[k], i_rear[k], i_rear[kn]))
            _f((o_front[k], o_front[kn], i_front[kn], i_front[k]))
    elif use_concentric_bay_grid:
        ns = int(n_slots)
        eff_slot_len = min(float(slot_len), (usable_y1 - usable_y0) / float(ns) * 0.72)
        bridge_len = ((usable_y1 - usable_y0) - ns * eff_slot_len) / float(ns + 1)
        z_mid = 0.5 * (z_com_lo + z_com_hi)
        if st_low == "keymod":
            slot_h = min(0.0096, max(0.0040, usable_z - 2.0 * cs_req - 0.0040))
        elif st_low in ("mlok", "stadium"):
            slot_h = min(0.0070, max(0.0036, usable_z - 2.0 * cs_req - 0.0040))
        else:
            slot_h = min(0.0080, max(0.0036, usable_z * 0.52), usable_z - 2.0 * cs_req - 0.0036)
        slot_v0 = z_mid - 0.5 * slot_h
        slot_v1 = z_mid + 0.5 * slot_h

        c_segs_eff = max(2, int(slot_corner_segs))
        r_req = float(slot_corner_radius)
        if st_low == "mlok" and r_req <= 1e-6:
            r_req = 0.34 * slot_h

        # Compute clean slot intervals & shared bay-divider midpoints so full-wrap rings stay lean (<= 4 for ns<=5!)
        y_strip_0 = y0_f
        has_front_wedge = cutback > 1e-5
        y_strip_1 = (y_front_safe - 0.0048) if has_front_wedge else y1_f
        if y_strip_1 <= usable_y1 + 0.002:
            y_strip_1 = y_front_safe
            has_front_wedge = False

        slot_spans: list[tuple[float, float]] = []
        cur_u = usable_y0 + bridge_len
        for _ in range(ns):
            slot_spans.append((cur_u, cur_u + eff_slot_len))
            cur_u += eff_slot_len + bridge_len

        bay_divs: list[float] = [y_strip_0]
        for idx_s in range(ns - 1):
            bay_divs.append(0.5 * (slot_spans[idx_s][1] + slot_spans[idx_s + 1][0]))
        bay_divs.append(y_strip_1)

        cutout_specs_r = [
            {
                "u0": su0,
                "u1": su1,
                "v0": slot_v0,
                "v1": slot_v1,
                "radius": r_req,
                "style": st_low,
                "corner_segs": c_segs_eff,
                "chamfer_m": cs_req,
                "bay_u0": (bay_divs[idx_s] if idx_s > 0 else None),
                "bay_u1": (bay_divs[idx_s + 1] if idx_s < ns - 1 else None),
            }
            for idx_s, (su0, su1) in enumerate(slot_spans)
        ]

        # Flip v around z_out_sum on Left (-X) wall so du=(+Y), dv=(-Z) => du x dv = -X (OUTWARD LEFT)
        # while keeping u = +Y rear->front identical (preserving KeyMod orientation on both flanks!).
        z_out_sum = z_lo_out + z_hi_out
        cutout_specs_l = [
            {
                "u0": su0,
                "u1": su1,
                "v0": z_out_sum - slot_v1,
                "v1": z_out_sum - slot_v0,
                "radius": r_req,
                "style": st_low,
                "corner_segs": c_segs_eff,
                "chamfer_m": cs_req,
                "bay_u0": (bay_divs[idx_s] if idx_s > 0 else None),
                "bay_u1": (bay_divs[idx_s + 1] if idx_s < ns - 1 else None),
            }
            for idx_s, (su0, su1) in enumerate(slot_spans)
        ]
        iv_l_bounds = (z_out_sum - z_hi_in, z_out_sum - z_lo_in)

        res_r = qf.emit_cutout_concentric_bay_grid(
            bm_hg,
            (y_strip_0, y_strip_1),
            (z_lo_out, z_hi_out),
            cutout_specs_r,
            plane_fn=lambda u, v: (wh, u, v),
            inner_plane_fn=lambda u, v: (wh_in, u, v),
            inner_v_bounds=(z_lo_in, z_hi_in),
            wall_thickness=wt,
            emit_inner=True,
            collapse_tb_to_bay_bounds=False,
        )
        res_l = qf.emit_cutout_concentric_bay_grid(
            bm_hg,
            (y_strip_0, y_strip_1),
            (z_lo_out, z_hi_out),
            cutout_specs_l,
            plane_fn=lambda u, v: (-wh, u, z_out_sum - v),
            inner_plane_fn=lambda u, v: (-wh_in, u, z_out_sum - v),
            inner_v_bounds=iv_l_bounds,
            wall_thickness=wt,
            emit_inner=True,
            collapse_tb_to_bay_bounds=False,
        )

        # Ordered top/bot perimeter vertex chains along the slotted side walls (rear -> front!)
        o_rt_chain = res_r["outer_top_verts"]
        o_rb_chain = res_r["outer_bot_verts"]
        i_rt_chain = res_r["inner_top_verts"]
        i_rb_chain = res_r["inner_bot_verts"]

        o_lt_chain = res_l["outer_bot_verts"]  # v_lo -> z_hi_out!
        o_lb_chain = res_l["outer_top_verts"]  # v_hi -> z_lo_out!
        i_lt_chain = res_l["inner_bot_verts"]
        i_lb_chain = res_l["inner_top_verts"]

        strip_ys = [float(v.co.y) for v in o_rt_chain]
        n_st = len(strip_ys)

        # Pick continuous full-wrap bay-divider rings around the octagon so every 45-deg chamfer
        # interval transitions cleanly in <= 3:1 (1 single row, AR <= 8.0, ZERO cascades!).
        # Top/bottom spans cross 3 facets (UL-T-UR and LL-B-LR, < 4 edges) so they never trigger
        # full-span redundant loop counts!
        if (n_st - 1) <= 6:
            wrap_idxs = list(range(n_st))
        else:
            n_spans_w = max(4, int(math.ceil((n_st - 1) / 3.0)))
            step_w = (n_st - 1) / float(n_spans_w)
            wrap_idxs = sorted({0, n_st - 1} | {int(round(step_w * q)) for q in range(1, n_spans_w)})
        wrap_ys = [strip_ys[idx] for idx in wrap_idxs]

        # Build the 4 non-side vertices (0=TL, 1=TR, 4=BR, 5=BL) along `wrap_ys` for outer & inner shells
        o_tl = [bm_hg.verts.new((outer_xz[0][0], yv, outer_xz[0][1])) for yv in wrap_ys]
        o_tr = [bm_hg.verts.new((outer_xz[1][0], yv, outer_xz[1][1])) for yv in wrap_ys]
        o_br = [bm_hg.verts.new((outer_xz[4][0], yv, outer_xz[4][1])) for yv in wrap_ys]
        o_bl = [bm_hg.verts.new((outer_xz[5][0], yv, outer_xz[5][1])) for yv in wrap_ys]

        i_tl = [bm_hg.verts.new((inner_xz[0][0], yv, inner_xz[0][1])) for yv in wrap_ys]
        i_tr = [bm_hg.verts.new((inner_xz[1][0], yv, inner_xz[1][1])) for yv in wrap_ys]
        i_br = [bm_hg.verts.new((inner_xz[4][0], yv, inner_xz[4][1])) for yv in wrap_ys]
        i_bl = [bm_hg.verts.new((inner_xz[5][0], yv, inner_xz[5][1])) for yv in wrap_ys]

        # Emit Top (0->1) and Bottom (4->5) panels across `wrap_ys`
        for j in range(len(wrap_ys) - 1):
            _f((o_tl[j], o_tr[j], o_tr[j + 1], o_tl[j + 1]))
            _f((i_tr[j], i_tl[j], i_tl[j + 1], i_tr[j + 1]))
            _f((o_br[j], o_bl[j], o_bl[j + 1], o_br[j + 1]))
            _f((i_bl[j], i_br[j], i_br[j + 1], i_bl[j + 1]))

        # Emit all 4x 45-deg chamfers bridging each wrap interval 1:1 (or clean 2:1 when ns > 5)
        for j in range(len(wrap_idxs) - 1):
            ia, ib = wrap_idxs[j], wrap_idxs[j + 1]
            # Upper-Right chamfer (1 -> 2): o_tr -> o_rt_chain
            qf.emit_local_density_transition(bm_hg, o_rt_chain[ia : ib + 1], [o_tr[j], o_tr[j + 1]], flip=True)
            qf.emit_local_density_transition(bm_hg, i_rt_chain[ia : ib + 1], [i_tr[j], i_tr[j + 1]], flip=False)
            # Lower-Right chamfer (3 -> 4): o_rb_chain -> o_br
            qf.emit_local_density_transition(bm_hg, o_rb_chain[ia : ib + 1], [o_br[j], o_br[j + 1]], flip=False)
            qf.emit_local_density_transition(bm_hg, i_rb_chain[ia : ib + 1], [i_br[j], i_br[j + 1]], flip=True)
            # Lower-Left chamfer (5 -> 6): o_bl -> o_lb_chain
            qf.emit_local_density_transition(bm_hg, o_lb_chain[ia : ib + 1], [o_bl[j], o_bl[j + 1]], flip=True)
            qf.emit_local_density_transition(bm_hg, i_lb_chain[ia : ib + 1], [i_bl[j], i_bl[j + 1]], flip=False)
            # Upper-Left chamfer (7 -> 0): o_lt_chain -> o_tl
            qf.emit_local_density_transition(bm_hg, o_lt_chain[ia : ib + 1], [o_tl[j], o_tl[j + 1]], flip=False)
            qf.emit_local_density_transition(bm_hg, i_lt_chain[ia : ib + 1], [i_tl[j], i_tl[j + 1]], flip=True)

        # Rear end-cap ring at y0_f (exact 0.0000 mm coplanar!)
        # 6 non-side end quads + 1:1 vertical-chain bridge on Right & Left side walls!
        o_r_ring8 = [o_tl[0], o_tr[0], o_rt_chain[0], o_rb_chain[0], o_br[0], o_bl[0], o_lb_chain[0], o_lt_chain[0]]
        i_r_ring8 = [i_tl[0], i_tr[0], i_rt_chain[0], i_rb_chain[0], i_br[0], i_bl[0], i_lb_chain[0], i_lt_chain[0]]
        for k in (0, 1, 3, 4, 5, 7):
            kn = (k + 1) % 8
            _f((o_r_ring8[kn], o_r_ring8[k], i_r_ring8[k], i_r_ring8[kn]))
        # Right rear vertical rim (bot -> top)
        or_l_v = res_r["outer_left_verts"]
        ir_l_v = res_r["inner_left_verts"]
        for k in range(len(or_l_v) - 1):
            _f((or_l_v[k], or_l_v[k + 1], ir_l_v[k + 1], ir_l_v[k]))
        # Left rear vertical rim (v_lo=top -> v_hi=bot)
        ol_l_v = res_l["outer_left_verts"]
        il_l_v = res_l["inner_left_verts"]
        for k in range(len(ol_l_v) - 1):
            _f((ol_l_v[k], ol_l_v[k + 1], il_l_v[k + 1], il_l_v[k]))

        # Front end-cap ring (either direct 0.0000 mm flat rim OR angled front cutback wedge!)
        if has_front_wedge:
            o_f8 = [bm_hg.verts.new(p) for p in o_front_pts]
            i_f8 = [bm_hg.verts.new(p) for p in i_front_pts]
            o_s_ring8 = [o_tl[-1], o_tr[-1], o_rt_chain[-1], o_rb_chain[-1], o_br[-1], o_bl[-1], o_lb_chain[-1], o_lt_chain[-1]]
            i_s_ring8 = [i_tl[-1], i_tr[-1], i_rt_chain[-1], i_rb_chain[-1], i_br[-1], i_bl[-1], i_lb_chain[-1], i_lt_chain[-1]]
            for k in (0, 1, 3, 4, 5, 7):
                kn = (k + 1) % 8
                _f((o_s_ring8[k], o_s_ring8[kn], o_f8[kn], o_f8[k]))
                _f((i_s_ring8[kn], i_s_ring8[k], i_f8[k], i_f8[kn]))
            # Bridge side-wall front chains to angled front vertical edges cleanly
            qf.emit_local_density_transition(bm_hg, res_r["outer_right_verts"], [o_f8[3], o_f8[2]], flip=True)
            qf.emit_local_density_transition(bm_hg, res_r["inner_right_verts"], [i_f8[3], i_f8[2]], flip=False)
            qf.emit_local_density_transition(bm_hg, res_l["outer_right_verts"], [o_f8[7], o_f8[6]], flip=True)
            qf.emit_local_density_transition(bm_hg, res_l["inner_right_verts"], [i_f8[7], i_f8[6]], flip=False)
            # Coplanar front rim ring (8 quads, 0.0000 mm tilt!)
            for k in range(8):
                kn = (k + 1) % 8
                _f((o_f8[k], o_f8[kn], i_f8[kn], i_f8[k]))
        else:
            o_f_ring8 = [o_tl[-1], o_tr[-1], o_rt_chain[-1], o_rb_chain[-1], o_br[-1], o_bl[-1], o_lb_chain[-1], o_lt_chain[-1]]
            i_f_ring8 = [i_tl[-1], i_tr[-1], i_rt_chain[-1], i_rb_chain[-1], i_br[-1], i_bl[-1], i_lb_chain[-1], i_lt_chain[-1]]
            for k in (0, 1, 3, 4, 5, 7):
                kn = (k + 1) % 8
                _f((o_f_ring8[k], o_f_ring8[kn], i_f_ring8[kn], i_f_ring8[k]))
            or_r_v = res_r["outer_right_verts"]
            ir_r_v = res_r["inner_right_verts"]
            for k in range(len(or_r_v) - 1):
                _f((or_r_v[k + 1], or_r_v[k], ir_r_v[k], ir_r_v[k + 1]))
            ol_r_v = res_l["outer_right_verts"]
            il_r_v = res_l["inner_right_verts"]
            for k in range(len(ol_r_v) - 1):
                _f((ol_r_v[k + 1], ol_r_v[k], il_r_v[k], il_r_v[k + 1]))
    else:
        # Explicit legacy opt-out (`use_concentric_bay_grid=False`)
        o_rear = [bm_hg.verts.new(p) for p in o_rear_pts]
        o_front = [bm_hg.verts.new(p) for p in o_front_pts]
        i_rear = [bm_hg.verts.new(p) for p in i_rear_pts]
        i_front = [bm_hg.verts.new(p) for p in i_front_pts]
        for k in (0, 1, 3, 4, 5, 7):
            kn = (k + 1) % 8
            _f((o_rear[k], o_rear[kn], o_front[kn], o_front[k]))
            _f((i_rear[kn], i_rear[k], i_front[k], i_front[kn]))
        for k in range(8):
            kn = (k + 1) % 8
            _f((o_rear[kn], o_rear[k], i_rear[k], i_rear[kn]))
            _f((o_front[k], o_front[kn], i_front[kn], i_front[k]))

        ns = int(n_slots)
        eff_slot_len = min(float(slot_len), (usable_y1 - usable_y0) / float(ns) * 0.72)
        bridge_len = ((usable_y1 - usable_y0) - ns * eff_slot_len) / float(ns + 1)
        z_mid = 0.5 * (z_com_lo + z_com_hi)
        if st_low == "keymod":
            slot_h = min(0.0096, max(0.0040, usable_z - 2.0 * cs_req - 0.0040))
        elif st_low in ("mlok", "stadium"):
            slot_h = min(0.0070, max(0.0036, usable_z - 2.0 * cs_req - 0.0040))
        else:
            slot_h = min(0.0080, max(0.0036, usable_z * 0.52), usable_z - 2.0 * cs_req - 0.0036)
        slot_v0 = z_mid - 0.5 * slot_h
        slot_v1 = z_mid + 0.5 * slot_h

        bay_pad_z = min(0.0032, max(0.0010, 0.35 * (usable_z - slot_h - 2.0 * cs_req)))
        z_bay_lo = max(z_com_lo + 0.0010, slot_v0 - cs_req - bay_pad_z)
        z_bay_hi = min(z_com_hi - 0.0010, slot_v1 + cs_req + bay_pad_z)
        bay_pad_u = min(0.0024, max(0.0007, 0.40 * bridge_len))
        slot_specs: list[tuple[float, float, float, float]] = []
        cur_u = usable_y0 + bridge_len
        for _ in range(ns):
            su0 = cur_u
            su1 = cur_u + eff_slot_len
            bu0 = max(y0_f + 0.0020, su0 - cs_req - bay_pad_u)
            bu1 = min(y_front_safe - 0.0020, su1 + cs_req + bay_pad_u)
            slot_specs.append((su0, su1, bu0, bu1))
            cur_u = su1 + bridge_len
        strip_us: list[float] = []
        bay_col_ranges: list[tuple[int, int, float, float]] = []
        for su0, su1, bu0, bu1 in slot_specs:
            if not strip_us or bu0 > strip_us[-1] + 1e-4:
                ia = len(strip_us)
                strip_us.append(bu0)
            else:
                ia = len(strip_us) - 1
            ib = len(strip_us)
            strip_us.append(bu1)
            bay_col_ranges.append((ia, ib, su0, su1))
        c_segs_eff = max(2, int(slot_corner_segs))
        r_req = float(slot_corner_radius)
        if st_low == "mlok" and r_req <= 1e-6:
            r_req = 0.34 * slot_h

        for side_sgn, (o_rt, o_rb, o_ft, o_fb, i_rt, i_rb, i_ft, i_fb) in (
            (+1.0, (o_rear[2], o_rear[3], o_front[2], o_front[3], i_rear[2], i_rear[3], i_front[2], i_front[3])),
            (-1.0, (o_rear[7], o_rear[6], o_front[7], o_front[6], i_rear[7], i_rear[6], i_front[7], i_front[6])),
        ):
            xo = side_sgn * wh
            xi = side_sgn * wh_in
            flip_outer_trans = (side_sgn > 0.0)
            flip_inner_trans = (side_sgn < 0.0)
            flip_ring_bridge = (side_sgn < 0.0)
            o_bot = [bm_hg.verts.new((xo, u, z_bay_lo)) for u in strip_us]
            o_top = [bm_hg.verts.new((xo, u, z_bay_hi)) for u in strip_us]
            i_bot = [bm_hg.verts.new((xi, u, z_bay_lo)) for u in strip_us]
            i_top = [bm_hg.verts.new((xi, u, z_bay_hi)) for u in strip_us]
            qf.emit_local_density_transition(bm_hg, o_top, [o_rt, o_ft], flip=(side_sgn < 0.0))
            qf.emit_local_density_transition(bm_hg, i_top, [i_rt, i_ft], flip=(side_sgn > 0.0))
            qf.emit_local_density_transition(bm_hg, o_bot, [o_rb, o_fb], flip=(side_sgn > 0.0))
            qf.emit_local_density_transition(bm_hg, i_bot, [i_rb, i_fb], flip=(side_sgn < 0.0))
            if side_sgn > 0.0:
                _f((o_rb, o_bot[0], o_top[0], o_rt))
                _f((o_bot[-1], o_fb, o_ft, o_top[-1]))
                _f((i_rt, i_top[0], i_bot[0], i_rb))
                _f((i_top[-1], i_ft, i_fb, i_bot[-1]))
            else:
                _f((o_rt, o_top[0], o_bot[0], o_rb))
                _f((o_top[-1], o_ft, o_fb, o_bot[-1]))
                _f((i_rb, i_bot[0], i_top[0], i_rt))
                _f((i_bot[-1], i_fb, i_ft, i_top[-1]))
            slot_col_set = {ia for ia, _ib, _, _ in bay_col_ranges}
            for col_i in range(len(strip_us) - 1):
                if col_i in slot_col_set:
                    continue
                if side_sgn > 0.0:
                    _f((o_bot[col_i], o_bot[col_i + 1], o_top[col_i + 1], o_top[col_i]))
                    _f((i_top[col_i], i_top[col_i + 1], i_bot[col_i + 1], i_bot[col_i]))
                else:
                    _f((o_top[col_i], o_top[col_i + 1], o_bot[col_i + 1], o_bot[col_i]))
                    _f((i_bot[col_i], i_bot[col_i + 1], i_top[col_i + 1], i_top[col_i]))
            for ia, ib, su0, su1 in bay_col_ranges:
                poly_inner = qf.consistent_rounded_cutout_2d(
                    su0, su1, slot_v0, slot_v1, r_req, corner_segs=c_segs_eff, style=st_low,
                )
                if cs_req > 1e-5:
                    poly_outer = qf.offset_closed_poly_2d(poly_inner, cs_req)
                    aligned_rings, corners = _align_contour_side_parity([poly_outer, poly_inner], (1, 1, 1, 1))
                    poly_outer, poly_inner = aligned_rings[0], aligned_rings[1]
                else:
                    aligned_rings, corners = _align_contour_side_parity([poly_inner], (1, 1, 1, 1))
                    poly_inner = aligned_rings[0]
                    poly_outer = poly_inner
                i_bl, i_br, i_tr, i_tl = corners
                r_in_back = [bm_hg.verts.new((xi, u, v)) for u, v in poly_inner]
                if cs_req > 1e-5:
                    r_out_lip = [bm_hg.verts.new((xo, u, v)) for u, v in poly_outer]
                    r_in_step = [bm_hg.verts.new((xo - side_sgn * cs_req, u, v)) for u, v in poly_inner]
                    for k in range(len(r_out_lip)):
                        kn = (k + 1) % len(r_out_lip)
                        q1 = [r_out_lip[k], r_out_lip[kn], r_in_step[kn], r_in_step[k]]
                        q2 = [r_in_step[k], r_in_step[kn], r_in_back[kn], r_in_back[k]]
                        _f(list(reversed(q1)) if flip_ring_bridge else q1)
                        _f(list(reversed(q2)) if flip_ring_bridge else q2)
                    r_outer_for_bay = r_out_lip
                else:
                    r_out_front = [bm_hg.verts.new((xo, u, v)) for u, v in poly_inner]
                    for k in range(len(r_out_front)):
                        kn = (k + 1) % len(r_out_front)
                        q = [r_out_front[k], r_out_front[kn], r_in_back[kn], r_in_back[k]]
                        _f(list(reversed(q)) if flip_ring_bridge else q)
                    r_outer_for_bay = r_out_front
                bay_sides_o = [[o_bot[ia], o_bot[ib]], [o_bot[ib], o_top[ib]], [o_top[ib], o_top[ia]], [o_top[ia], o_bot[ia]]]
                bay_sides_i = [[i_bot[ia], i_bot[ib]], [i_bot[ib], i_top[ib]], [i_top[ib], i_top[ia]], [i_top[ia], i_bot[ia]]]
                for s_idx, (c0, c1) in enumerate(((i_bl, i_br), (i_br, i_tr), (i_tr, i_tl), (i_tl, i_bl))):
                    qf.emit_local_density_transition(bm_hg, _extract_cyclic_chain(r_outer_for_bay, c0, c1), bay_sides_o[s_idx], flip=flip_outer_trans)
                    qf.emit_local_density_transition(bm_hg, _extract_cyclic_chain(r_in_back, c0, c1), bay_sides_i[s_idx], flip=flip_inner_trans)

    bmesh.ops.remove_doubles(bm_hg, verts=bm_hg.verts, dist=1e-5)
    bmesh.ops.recalc_face_normals(bm_hg, faces=bm_hg.faces)
    if dissolve_flat_loops:
        qf.dissolve_redundant_coplanar_loops(bm_hg, preserve_bay_boundaries=True, max_quad_aspect=8.0)
    _append_bmesh_into(bm, bm_hg)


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
    """Exact edge-normal mitered 2D polygon offset delegating to `quadflow.offset_closed_poly_2d`."""
    return _import_quadflow().offset_closed_poly_2d(poly, delta)


def _pocket_contour_2d(spec: dict[str, Any]) -> tuple[list[tuple[float, float]], tuple[float, float], tuple[float, float, float, float]]:
    """Return `(ccw_poly_uv, centroid_uv, (u_min, u_max, v_min, v_max))` for a CNC pocket spec."""
    qf = _import_quadflow()
    kind = str(spec.get("kind", "rect_rounded")).strip().lower()
    if kind == "polygon":
        c_segs = max(2, int(spec.get("corner_segs", 4)))
        raw = [(float(p[0]), float(p[1])) for p in spec["pts_uv"]]
        r = float(spec.get("radius", 0.0015))
        poly = rounded_profile_ring_2d(raw, radius=r, segs_per_corner=c_segs, ensure_even=True)
    else:
        u0, u1 = sorted((float(spec["u0"]), float(spec["u1"])))
        v0, v1 = sorted((float(spec["v0"]), float(spec["v1"])))
        r = float(spec.get("radius", min(u1 - u0, v1 - v0) * 0.25))
        c_segs_arg = spec.get("corner_segs", None)
        poly = qf.consistent_rounded_cutout_2d(
            u0,
            u1,
            v0,
            v1,
            r,
            corner_segs=(int(c_segs_arg) if c_segs_arg is not None else None),
            sharp_deg=float(spec.get("sharp_deg", 28.0)),
            style=kind,
            keymod_big_r=float(spec.get("keymod_big_r", 0.0048)),
            keymod_slot_w=float(spec.get("keymod_slot_w", 0.00594)),
        )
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
    local_loop_termination: bool = True,
    dissolve_flat_loops: bool = True,
    preserve_bay_loops: bool = True,
    max_quad_aspect: float = 8.0,
    _inner_u_bounds: tuple[float, float] | None = None,
    _outer_tb_u: Sequence[float] | None = None,
    _inner_tb_u: Sequence[float] | None = None,
) -> tuple[list[float], list[float]] | None:
    """Build a monolithic pure-quad billet wall on the YZ plane (`u=Y`, `v=Z`) with real milled CNC pockets!

    Supports arbitrary non-overlapping blind rounded pockets, trapezoidal lightening pockets, stepped-bezel
    through-cutouts (e.g. Caracal CMP9 rounded ejection port + concentric `1.8–2.0 mm` outer bezel),
    M-LOK / KeyMod slots, and recessed chevron bands — with ZERO Booleans, ZERO T-junctions, ZERO Steiner
    poles, ZERO ray-cast corner chopping, and bay-preserving local edge-density termination (`preserve_bay_loops=True`,
    `max_quad_aspect=8.0` — keeping clean full-height structural bay columns with ZERO thin-margin needle ribbons!).

    Works symmetrically for both right (`x_out > x_in`, `+X` face) and left (`x_out < x_in`, `-X` face) walls.
    """
    _, bmesh, _ = _require_blender()
    qf = _import_quadflow()

    u_lo, u_hi = sorted((float(u_bounds[0]), float(u_bounds[1])))
    v_lo, v_hi = sorted((float(v_bounds[0]), float(v_bounds[1])))
    xo = float(x_out)
    xi = float(x_in)
    if abs(xo - xi) < 1e-5 or (u_hi - u_lo) < 1e-4 or (v_hi - v_lo) < 1e-4:
        return None
    sgn = 1.0 if xo > xi else -1.0  # +1 for +X right wall, -1 for -X left wall
    wall_t = abs(xo - xi)
    max_q_asp = max(2.0, float(max_quad_aspect))

    # Isolate construction in a scratch BMesh when dissolving so pre-existing islands in `bm` stay untouched
    use_scratch = bool(dissolve_flat_loops)
    bm_work = bmesh.new() if use_scratch else bm

    # 1. Precompute contours and bounding bays (only coarse bay bounds enter global grid when local_loop_termination=True!)
    raw_u: list[float] = [u_lo, u_hi] + [float(x) for x in u_extra if u_lo < float(x) < u_hi]
    raw_v: list[float] = [v_lo, v_hi] + [float(y) for y in v_extra if v_lo < float(y) < v_hi]
    if _inner_u_bounds is not None:
        for iu_b in _inner_u_bounds:
            if u_lo < float(iu_b) < u_hi:
                raw_u.append(float(iu_b))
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
        lip_cfg = spec.get("lip_chamfer", (0.00055, 0.00045))
        lip_in = float(lip_cfg[0]) if (not bool(spec.get("through", False)) and lip_cfg) else 0.0
        eff_exp = max(exp_m, lip_in)
        eff_u0, eff_u1 = p_u0 - eff_exp, p_u1 + eff_exp
        eff_v0, eff_v1 = p_v0 - eff_exp, p_v1 + eff_exp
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

        bezel_poly = qf.offset_closed_poly_2d(poly, exp_m) if exp_m > 1e-5 else None
        prepared.append(
            {
                "spec": spec,
                "poly": poly,
                "bezel_poly": bezel_poly,
                "centroid": (cu, cv),
                "bay": (bu0, bu1, bv0, bv1),
                "eff_bounds": (eff_u0, eff_u1, eff_v0, eff_v1),
                "through": bool(spec.get("through", False)),
                "depth": min(wall_t - 0.0004, max(0.0002, float(spec.get("depth", 0.0014)))),
                "bezel_step": bezel,
                "lip_chamfer": lip_cfg,
            }
        )

    # When `preserve_bay_loops=True`, absorb overly-thin outer top/bottom margin strips (`bay_w / margin > max_quad_aspect`)
    # OR cramped inner pocket-to-bay clearances (`eff_v0 - bv0 < 1.2 mm`) directly into the pocket bay
    # (`bv0 -> v_lo`, `bv1 -> v_hi`) so ZERO `0.2–2.4 mm` full-length needle ribbons form!
    if preserve_bay_loops and prepared:
        for idx_p, p_info in enumerate(prepared):
            bu0, bu1, bv0, bv1 = p_info["bay"]
            bay_w = max(1e-6, bu1 - bu0)
            has_below = any(
                (j != idx_p)
                and not (prepared[j]["bay"][1] <= bu0 + 1e-5 or prepared[j]["bay"][0] >= bu1 - 1e-5)
                and prepared[j]["bay"][3] <= bv0 + 1e-5
                for j in range(len(prepared))
            )
            has_above = any(
                (j != idx_p)
                and not (prepared[j]["bay"][1] <= bu0 + 1e-5 or prepared[j]["bay"][0] >= bu1 - 1e-5)
                and prepared[j]["bay"][2] >= bv1 - 1e-5
                for j in range(len(prepared))
            )
            eff_b = p_info.get("eff_bounds")
            tight_lo = (eff_b is not None) and ((eff_b[2] - bv0) < 0.0012)
            tight_hi = (eff_b is not None) and ((bv1 - eff_b[3]) < 0.0012)
            if (not has_below) and (bv0 > v_lo + 1e-5):
                if tight_lo or (_outer_tb_u is None and (bay_w / max(1e-6, bv0 - v_lo)) > max_q_asp):
                    bv0 = v_lo
            if (not has_above) and (bv1 < v_hi - 1e-5):
                if tight_hi or (_outer_tb_u is None and (bay_w / max(1e-6, v_hi - bv1)) > max_q_asp):
                    bv1 = v_hi
            p_info["bay"] = (bu0, bu1, bv0, bv1)

        # Subdivide wide thin-clearance pocket bays internally along U (ONLY U — NEVER inject
        # pocket V-subdivisions into the global `raw_v` grid where they would shoot 1 mm horizontal
        # strips across blank 58 mm wall spans!) so top/bottom pocket margins stay <= max_quad_aspect!
        if _outer_tb_u is None:
            for p_info in prepared:
                bu0, bu1, bv0, bv1 = p_info["bay"]
                bay_w = max(1e-6, bu1 - bu0)
                eff_b = p_info.get("eff_bounds")
                if eff_b is not None:
                    h_clear = min(max(0.0008, eff_b[2] - bv0), max(0.0008, bv1 - eff_b[3]))
                    n_poly = len(p_info.get("poly") or ())
                    n_sub_u_deg = max(1, int(math.ceil(max(2, round(n_poly / 4.0)) / 3.0)))
                elif p_info.get("kind") == "chevron_band":
                    lc_c = p_info["lip_chamfer"]
                    h_clear = min(max(0.0008, (p_info["z_bot"] - lc_c) - bv0), max(0.0008, bv1 - (p_info["z_top"] + lc_c)))
                    n_sub_u_deg = max(2, min(8, len(p_info["y_centers"]) * 2))
                else:
                    h_clear = 0.010
                    n_sub_u_deg = 1
                n_sub_u_asp = int(math.ceil(bay_w / max(0.001, 3.2 * h_clear))) if (bay_w / h_clear) > 3.6 else 1
                n_sub_u = min(10, max(n_sub_u_asp, n_sub_u_deg))
                if n_sub_u > 1:
                    for s_i in range(1, n_sub_u):
                        u_cand = bu0 + bay_w * (s_i / float(n_sub_u))
                        if all(abs(u_cand - ru) >= 0.0022 for ru in raw_u):
                            raw_u.append(u_cand)

    for p_info in prepared:
        bu0, bu1, bv0, bv1 = p_info["bay"]
        raw_u.extend([bu0, bu1])
        raw_v.extend([bv0, bv1])
        # When a pocket bay has narrow left/right clearance (`bay_h / w_clr > 2.8`),
        # add balanced vertical ticks so left/right transitions keep `w / h <= 3.0` (`minA >= 24 deg`, `AR <= 6.0`)!
        if bool(local_loop_termination) and bool(preserve_bay_loops):
            eff_b = p_info.get("eff_bounds")
            bay_h_p = bv1 - bv0
            if eff_b is not None and bay_h_p >= 0.009:
                w_clr_p = min(max(0.0008, eff_b[0] - bu0), max(0.0008, bu1 - eff_b[1]))
                ratio_hv = bay_h_p / w_clr_p
                if ratio_hv > 2.8:
                    n_sv = min(8, max(2, int(math.ceil(bay_h_p / max(0.0040, 2.5 * w_clr_p)))))
                    min_v_sep = 0.0032
                    for sv_i in range(1, n_sv):
                        v_mid_p = bv0 + bay_h_p * (sv_i / float(n_sv))
                        if all(abs(v_mid_p - rv) >= min_v_sep for rv in raw_v):
                            raw_v.append(v_mid_p)
        if not local_loop_termination:
            if p_info.get("kind") == "chevron_band":
                ycs = p_info["y_centers"]
                hw_g = p_info["groove_w"] * 0.5
                lc_c = p_info["lip_chamfer"]
                zb, zk, zt = p_info["z_bot"], p_info["z_kink"], p_info["z_top"]
                for yc in ycs:
                    for gu in (yc - hw_g - lc_c, yc - hw_g + lc_c, yc + hw_g - lc_c, yc + hw_g + lc_c):
                        if bu0 + 0.0003 < gu < bu1 - 0.0003:
                            raw_u.append(gu)
                for gv in (zb - lc_c, zb + lc_c * 0.5, zk, zt - lc_c * 0.5, zt + lc_c):
                    if v_lo <= gv <= v_hi:
                        raw_v.append(gv)
            else:
                spec = p_info["spec"]
                eff_u0, eff_u1, eff_v0, eff_v1 = p_info["eff_bounds"]
                r_hint = float(spec.get("radius", min(eff_u1 - eff_u0, eff_v1 - eff_v0) * 0.25))
                r_hint = max(0.0008, min(r_hint, 0.42 * (eff_u1 - eff_u0), 0.42 * (eff_v1 - eff_v0)))
                for gu in (eff_u0 + 0.35 * r_hint, eff_u0 + r_hint, 0.5 * (eff_u0 + eff_u1), eff_u1 - r_hint, eff_u1 - 0.35 * r_hint):
                    if u_lo <= gu <= u_hi:
                        raw_u.append(gu)
                for gv in (eff_v0 + 0.35 * r_hint, eff_v0 + r_hint, 0.5 * (eff_v0 + eff_v1), eff_v1 - r_hint, eff_v1 - 0.35 * r_hint):
                    if v_lo <= gv <= v_hi:
                        raw_v.append(gv)

    def _merge_sorted(vals: list[float], tol: float = 0.00018) -> list[float]:
        s = sorted(vals)
        out_m = [s[0]]
        for x in s[1:]:
            if x - out_m[-1] >= tol:
                out_m.append(x)
            else:
                if abs(x - s[-1]) < 1e-7:
                    out_m[-1] = x
        return out_m

    merge_tol = 0.00038 if local_loop_termination else 0.00018
    us = _merge_sorted(raw_u, tol=merge_tol)
    vs = _merge_sorted(raw_v, tol=merge_tol)
    nu, nv = len(us) - 1, len(vs) - 1
    if nu < 1 or nv < 1:
        if use_scratch:
            bm_work.free()
        return None

    # When outer top/bottom step-down is active, ensure `nu = len(us) - 1` has the SAME parity as
    # `len(_outer_tb_u) - 1` (by subdividing the widest non-pocket gap once if needed!) so `emit_local_density_transition`
    # executes 100% zero-triangle `{1, 3}` pure-quad step-down with ZERO narrow margin sliver triangles!
    if bool(local_loop_termination) and (not preserve_bay_loops) and _outer_tb_u is not None and len(_outer_tb_u) >= 2:
        if ((nu - (len(_outer_tb_u) - 1)) % 2 != 0):
            # Find widest U column with no pocket bays
            best_u_mid = None
            best_span = -1.0
            for iu in range(nu):
                ua, ub = us[iu], us[iu + 1]
                has_p = any(
                    not (ub <= p_info["bay"][0] + 1e-5 or ua >= p_info["bay"][1] - 1e-5)
                    for p_info in prepared
                )
                if (not has_p) and (ub - ua) > best_span:
                    best_span = ub - ua
                    best_u_mid = 0.5 * (ua + ub)
            if best_u_mid is not None and best_span > 0.002:
                us = _merge_sorted(list(us) + [best_u_mid], tol=merge_tol)
                nu = len(us) - 1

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
            v = bm_work.verts.new((xo if layer == 1 else xi, us[iu], vs[iv]))
            v_cache[key] = v
        return v

    def _add_face(verts: list[Any]) -> None:
        if len(set(verts)) < 3:
            return
        try:
            bm_work.faces.new(verts)
        except ValueError:
            pass

    def _emit_quad_oriented(v0, v1, v2, v3, outward_plus_x: bool) -> None:
        if outward_plus_x:
            _add_face([v0, v1, v2, v3])
        else:
            _add_face([v3, v2, v1, v0])

    # 4. Emit flat grid cells & perimeter boundary walls
    in_u_lo = float(_inner_u_bounds[0]) if _inner_u_bounds is not None else (u_lo - 1.0)
    in_u_hi = float(_inner_u_bounds[1]) if _inner_u_bounds is not None else (u_hi + 1.0)
    cap_ny, cap_py, cap_nz, cap_pz = emit_perimeter_caps
    has_through_pocket = any(p["through"] for p in active_pockets)

    # Mode A (Sculpted shell side wall): terminate pocket U-loops inside flat outer/inner top & bottom
    # margins ONLY when those margins are wide enough (`span / margin <= max_quad_aspect`) when
    # `preserve_bay_loops=True` (ZERO thin-margin needle cascades!).
    _outer_tb_aspect_ok = True
    if preserve_bay_loops and _outer_tb_u is not None and len(_outer_tb_u) >= 2 and nv >= 3:
        _h_bot_m = max(1e-6, vs[1] - vs[0])
        _h_top_m = max(1e-6, vs[nv] - vs[nv - 1])
        _tb_s = sorted(float(u) for u in _outer_tb_u)
        _max_tb_span = max((_tb_s[k + 1] - _tb_s[k] for k in range(len(_tb_s) - 1)), default=(u_hi - u_lo))
        if (_max_tb_span / min(_h_bot_m, _h_top_m)) > max_q_asp:
            _outer_tb_aspect_ok = False

    use_outer_tb_stepdown = (
        bool(local_loop_termination)
        and _outer_tb_u is not None
        and len(_outer_tb_u) >= 2
        and nv >= 3
        and _outer_tb_aspect_ok
        and all(solid[iu][0] and pocket_cell_owner[iu][0] < 0 for iu in range(nu))
        and all(solid[iu][nv - 1] and pocket_cell_owner[iu][nv - 1] < 0 for iu in range(nu))
    )
    use_inner_tb_stepdown = (
        bool(local_loop_termination)
        and _inner_tb_u is not None
        and len(_inner_tb_u) >= 2
        and nv >= 3
        and all(solid[iu][0] and pocket_cell_owner[iu][0] < 0 for iu in range(nu))
        and all(solid[iu][nv - 1] and pocket_cell_owner[iu][nv - 1] < 0 for iu in range(nu))
    )

    # Mode B (Standalone billet wall without through-pockets): keep blank inner wall & perimeter rims
    # on coarse structural outline (`coarse_u`, `coarse_v`). When `preserve_bay_loops=True`, include
    # structural pocket bay bounds in `coarse_u` if coarse spans would create `> max_quad_aspect` rim strips!
    coarse_u_idxs: list[int] | None = None
    coarse_v_idxs: list[int] | None = None
    use_coarse_inner_and_rims = False
    outer_border_stepdown_edges: set[tuple[str, int, int]] = set()
    skip_outer_cells: set[tuple[int, int]] = set()
    if (
        bool(local_loop_termination)
        and (not use_outer_tb_stepdown)
        and (not has_through_pocket)
        and any(emit_perimeter_caps)
        and _inner_u_bounds is None
    ):
        c_u_raw = [u_lo, u_hi] + [float(x) for x in u_extra if u_lo < float(x) < u_hi]
        c_v_raw = [v_lo, v_hi] + [float(y) for y in v_extra if v_lo < float(y) < v_hi]
        if preserve_bay_loops:
            # Preserve structural vertical bay-boundary columns so thin borders/rims NEVER stretch > max_quad_aspect!
            for p_info in prepared:
                bu0_p, bu1_p, _bv0_p, _bv1_p = p_info["bay"]
                if u_lo < bu0_p < u_hi:
                    c_u_raw.append(bu0_p)
                if u_lo < bu1_p < u_hi:
                    c_u_raw.append(bu1_p)
            # When top/bottom margins cannot collapse to coarse U, also promote intermediate `us` ticks
            # inside wide spans (`span > 5.5 * wall_t`) so 4 mm perimeter rims stay AR <= 6.0!
            _max_rim_span = max(0.012, 5.5 * wall_t)
            _c_sorted = _merge_sorted(c_u_raw, tol=merge_tol)
            for k_c in range(len(_c_sorted) - 1):
                ua_c, ub_c = _c_sorted[k_c], _c_sorted[k_c + 1]
                if (ub_c - ua_c) > _max_rim_span:
                    cands = [u for u in us if ua_c + 0.001 < u < ub_c - 0.001]
                    last_u = ua_c
                    for u_c in cands:
                        if (u_c - last_u) >= _max_rim_span * 0.55 and (ub_c - u_c) >= _max_rim_span * 0.45:
                            c_u_raw.append(u_c)
                            last_u = u_c
        cu_vals = _merge_sorted(c_u_raw, tol=merge_tol)
        cv_vals = _merge_sorted(c_v_raw, tol=merge_tol)
        if len(cu_vals) < len(us) or len(cv_vals) < len(vs):
            cu_i = sorted(set(_nearest_idx(us, x) for x in cu_vals))
            cv_i = sorted(set(_nearest_idx(vs, y) for y in cv_vals))
            if cu_i[0] == 0 and cu_i[-1] == nu and cv_i[0] == 0 and cv_i[-1] == nv:
                uniform_ok = True
                for a in range(len(cu_i) - 1):
                    for b in range(len(cv_i) - 1):
                        s0 = solid[cu_i[a]][cv_i[b]]
                        for iu in range(cu_i[a], cu_i[a + 1]):
                            for iv in range(cv_i[b], cv_i[b + 1]):
                                if solid[iu][iv] != s0:
                                    uniform_ok = False
                                    break
                            if not uniform_ok:
                                break
                        if not uniform_ok:
                            break
                    if not uniform_ok:
                        break
                if uniform_ok:
                    coarse_u_idxs = cu_i
                    coarse_v_idxs = cv_i
                    use_coarse_inner_and_rims = True

    collapse_blank_inner_z = (
        bool(local_loop_termination)
        and (not use_coarse_inner_and_rims)
        and (keep_cell_fn is None)
        and (not has_through_pocket)
        and (not cap_ny)
        and (not cap_py)
    )

    skip_outer_cells: set[tuple[int, int]] = set()
    skip_inner_cells: set[tuple[int, int]] = set()
    outer_ends_v_collapsed = False
    inner_ends_v_collapsed = False

    if use_outer_tb_stepdown:
        tb_u_list = [float(u) for u in _outer_tb_u]  # type: ignore[union-attr]
        sparse_top_o = [
            _gv(0, nv, 1) if abs(u - u_lo) < 1e-6 else (_gv(nu, nv, 1) if abs(u - u_hi) < 1e-6 else bm_work.verts.new((xo, u, vs[nv])))
            for u in tb_u_list
        ]
        sparse_bot_o = [
            _gv(0, 0, 1) if abs(u - u_lo) < 1e-6 else (_gv(nu, 0, 1) if abs(u - u_hi) < 1e-6 else bm_work.verts.new((xo, u, vs[0])))
            for u in tb_u_list
        ]
        # Collapse pocket-free rear (`iu=0`) & front (`iu=nu-1`) end columns to `[z_lo, z_hi]` BEFORE reaching
        # 90-deg front/rear bulkheads so pocket Z-ticks never wrap across bulkheads as full-span loops!
        outer_ends_v_collapsed = (
            nv >= 3
            and nu >= 3
            and (not cap_ny)
            and (not cap_py)
            and len(tb_u_list) == 2
            and all(pocket_cell_owner[0][iv] < 0 for iv in range(nv))
            and all(pocket_cell_owner[nu - 1][iv] < 0 for iv in range(nv))
        )
        if outer_ends_v_collapsed:
            for iv_s in range(nv):
                skip_outer_cells.add((0, iv_s))
                skip_outer_cells.add((nu - 1, iv_s))
            dense_top_o = [_gv(iu, nv - 1, 1) for iu in range(1, nu)]
            dense_bot_o = [_gv(iu, 1, 1) for iu in range(1, nu)]
            qf.emit_local_density_transition(bm_work, dense_top_o, sparse_top_o, flip=(sgn < 0))
            qf.emit_local_density_transition(bm_work, dense_bot_o, sparse_bot_o, flip=(sgn > 0))
            qf.emit_local_density_transition(
                bm_work, [_gv(1, iv, 1) for iv in range(1, nv)], [_gv(0, 0, 1), _gv(0, nv, 1)], flip=(sgn > 0)
            )
            qf.emit_local_density_transition(
                bm_work, [_gv(nu - 1, iv, 1) for iv in range(1, nv)], [_gv(nu, 0, 1), _gv(nu, nv, 1)], flip=(sgn < 0)
            )
        else:
            dense_top_o = [_gv(iu, nv - 1, 1) for iu in range(nu + 1)]
            dense_bot_o = [_gv(iu, 1, 1) for iu in range(nu + 1)]
            _tb_idxs = [_nearest_idx(us, u) for u in tb_u_list]
            if (
                len(tb_u_list) >= 3
                and all(abs(us[_tb_idxs[k]] - tb_u_list[k]) <= merge_tol * 1.5 for k in range(len(tb_u_list)))
                and all(_tb_idxs[k] < _tb_idxs[k + 1] for k in range(len(_tb_idxs) - 1))
            ):
                for k in range(len(_tb_idxs) - 1):
                    ia_k, ib_k = _tb_idxs[k], _tb_idxs[k + 1]
                    qf.emit_local_density_transition(bm_work, dense_top_o[ia_k : ib_k + 1], sparse_top_o[k : k + 2], flip=(sgn < 0))
                    qf.emit_local_density_transition(bm_work, dense_bot_o[ia_k : ib_k + 1], sparse_bot_o[k : k + 2], flip=(sgn > 0))
            else:
                qf.emit_local_density_transition(bm_work, dense_top_o, sparse_top_o, flip=(sgn < 0))
                qf.emit_local_density_transition(bm_work, dense_bot_o, sparse_bot_o, flip=(sgn > 0))

    if use_inner_tb_stepdown:
        in_tb_list = [float(u) for u in _inner_tb_u]  # type: ignore[union-attr]
        iu_in0 = _nearest_idx(us, in_tb_list[0])
        iu_in1 = _nearest_idx(us, in_tb_list[-1])
        if collapse_blank_inner_z:
            # Blank inner side wall: split tall walls (> 25 mm) into 3 equal horizontal bands so
            # front/rear bored bulkheads match symmetric <= 13 mm side segments (0 acute tris, 0 starbursts!)
            if (vs[nv] - vs[0]) > 0.025:
                in_zs = [
                    vs[0],
                    vs[0] + (vs[nv] - vs[0]) / 3.0,
                    vs[0] + 2.0 * (vs[nv] - vs[0]) / 3.0,
                    vs[nv],
                ]
            else:
                in_zs = [vs[0], vs[nv]]
            in_rows: list[list[Any]] = []
            for iz_r, zv_r in enumerate(in_zs):
                if iz_r == 0:
                    in_rows.append([_gv(iu_in0, 0, 0) if i == 0 else (_gv(iu_in1, 0, 0) if i == len(in_tb_list) - 1 else bm_work.verts.new((xi, u, zv_r))) for i, u in enumerate(in_tb_list)])
                elif iz_r == len(in_zs) - 1:
                    in_rows.append([_gv(iu_in0, nv, 0) if i == 0 else (_gv(iu_in1, nv, 0) if i == len(in_tb_list) - 1 else bm_work.verts.new((xi, u, zv_r))) for i, u in enumerate(in_tb_list)])
                else:
                    in_rows.append([bm_work.verts.new((xi, u, zv_r)) for u in in_tb_list])
            for iz_r in range(len(in_rows) - 1):
                for k in range(len(in_tb_list) - 1):
                    _emit_quad_oriented(
                        in_rows[iz_r][k], in_rows[iz_r][k + 1],
                        in_rows[iz_r + 1][k + 1], in_rows[iz_r + 1][k],
                        outward_plus_x=(sgn < 0),
                    )
        else:
            sparse_top_i = [
                _gv(iu_in0, nv, 0) if i == 0 else (_gv(iu_in1, nv, 0) if i == len(in_tb_list) - 1 else bm_work.verts.new((xi, u, vs[nv])))
                for i, u in enumerate(in_tb_list)
            ]
            sparse_bot_i = [
                _gv(iu_in0, 0, 0) if i == 0 else (_gv(iu_in1, 0, 0) if i == len(in_tb_list) - 1 else bm_work.verts.new((xi, u, vs[0])))
                for i, u in enumerate(in_tb_list)
            ]
            inner_ends_v_collapsed = (
                nv >= 3
                and (iu_in1 - iu_in0) >= 3
                and len(in_tb_list) == 2
                and all(pocket_cell_owner[iu_in0][iv] < 0 for iv in range(nv))
                and all(pocket_cell_owner[iu_in1 - 1][iv] < 0 for iv in range(nv))
            )
            if inner_ends_v_collapsed:
                for iv_s in range(nv):
                    skip_inner_cells.add((iu_in0, iv_s))
                    skip_inner_cells.add((iu_in1 - 1, iv_s))
                dense_top_i = [_gv(iu, nv - 1, 0) for iu in range(iu_in0 + 1, iu_in1)]
                dense_bot_i = [_gv(iu, 1, 0) for iu in range(iu_in0 + 1, iu_in1)]
                qf.emit_local_density_transition(bm_work, dense_top_i, sparse_top_i, flip=(sgn > 0))
                qf.emit_local_density_transition(bm_work, dense_bot_i, sparse_bot_i, flip=(sgn < 0))
                qf.emit_local_density_transition(
                    bm_work, [_gv(iu_in0 + 1, iv, 0) for iv in range(1, nv)], [_gv(iu_in0, 0, 0), _gv(iu_in0, nv, 0)], flip=(sgn < 0)
                )
                qf.emit_local_density_transition(
                    bm_work, [_gv(iu_in1 - 1, iv, 0) for iv in range(1, nv)], [_gv(iu_in1, 0, 0), _gv(iu_in1, nv, 0)], flip=(sgn > 0)
                )
            else:
                dense_top_i = [_gv(iu, nv - 1, 0) for iu in range(iu_in0, iu_in1 + 1)]
                dense_bot_i = [_gv(iu, 1, 0) for iu in range(iu_in0, iu_in1 + 1)]
                _in_idxs = [_nearest_idx(us, u) - iu_in0 for u in in_tb_list]
                if (
                    len(in_tb_list) >= 3
                    and all(abs(us[_in_idxs[k] + iu_in0] - in_tb_list[k]) <= merge_tol * 1.5 for k in range(len(in_tb_list)))
                    and all(_in_idxs[k] < _in_idxs[k + 1] for k in range(len(_in_idxs) - 1))
                ):
                    for k in range(len(_in_idxs) - 1):
                        ia_k, ib_k = _in_idxs[k], _in_idxs[k + 1]
                        qf.emit_local_density_transition(bm_work, dense_top_i[ia_k : ib_k + 1], sparse_top_i[k : k + 2], flip=(sgn > 0))
                        qf.emit_local_density_transition(bm_work, dense_bot_i[ia_k : ib_k + 1], sparse_bot_i[k : k + 2], flip=(sgn < 0))
                else:
                    qf.emit_local_density_transition(bm_work, dense_top_i, sparse_top_i, flip=(sgn > 0))
                    qf.emit_local_density_transition(bm_work, dense_bot_i, sparse_bot_i, flip=(sgn < 0))

    if use_coarse_inner_and_rims and coarse_u_idxs is not None and coarse_v_idxs is not None:
        nc_u = len(coarse_u_idxs) - 1
        nc_v = len(coarse_v_idxs) - 1
        c_solid = [
            [solid[coarse_u_idxs[a]][coarse_v_idxs[b]] for b in range(nc_v)]
            for a in range(nc_u)
        ]

        # Step down outer flat wall border strips BEFORE reaching the 90-deg perimeter crease edges!
        # Only collapse a border side if its adjacent coarse cell actually has extra internal pocket ticks
        # AND (when `preserve_bay_loops=True`) the border strip stays within `max_quad_aspect`!
        _max_cu_span = max((us[coarse_u_idxs[a + 1]] - us[coarse_u_idxs[a]] for a in range(nc_u)), default=0.0)
        _max_cv_span = max((vs[coarse_v_idxs[b + 1]] - vs[coarse_v_idxs[b]] for b in range(nc_v)), default=0.0)
        _h_top_b = max(1e-6, vs[nv] - vs[nv - 1])
        _h_bot_b = max(1e-6, vs[1] - vs[0])
        _w_ny_b = max(1e-6, us[1] - us[0])
        _w_py_b = max(1e-6, us[nu] - us[nu - 1])

        can_collapse_top = (nv >= 3) and (coarse_v_idxs[-2] < nv - 1) and all(
            (not solid[iu][nv - 1]) or (pocket_cell_owner[iu][nv - 1] < 0) for iu in range(nu)
        ) and ((not preserve_bay_loops) or ((_max_cu_span / _h_top_b) <= max_q_asp))
        can_collapse_bot = (nv >= 3) and (coarse_v_idxs[1] > 1) and all(
            (not solid[iu][0]) or (pocket_cell_owner[iu][0] < 0) for iu in range(nu)
        ) and ((not preserve_bay_loops) or ((_max_cu_span / _h_bot_b) <= max_q_asp))
        can_collapse_ny = (nu >= 3) and (coarse_u_idxs[1] > 1) and all(
            (not solid[0][iv]) or (pocket_cell_owner[0][iv] < 0) for iv in range(nv)
        ) and ((not preserve_bay_loops) or ((_max_cv_span / _w_ny_b) <= max_q_asp))
        can_collapse_py = (nu >= 3) and (coarse_u_idxs[-2] < nu - 1) and all(
            (not solid[nu - 1][iv]) or (pocket_cell_owner[nu - 1][iv] < 0) for iv in range(nv)
        ) and ((not preserve_bay_loops) or ((_max_cv_span / _w_py_b) <= max_q_asp))
        iu_core0 = 1 if can_collapse_ny else 0
        iu_core1 = (nu - 1) if can_collapse_py else nu
        iv_core0 = 1 if can_collapse_bot else 0
        iv_core1 = (nv - 1) if can_collapse_top else nv
        # Check if pocket-free outer-end coarse columns (`a == 0` / `a == nc_u - 1`) will collapse V -> coarse_v
        col0_v_collapse = (
            (not can_collapse_ny)
            and (nc_u >= 2)
            and all(
                (not c_solid[0][b]) or all(
                    pocket_cell_owner[iu][iv] < 0
                    for iu in range(coarse_u_idxs[0], coarse_u_idxs[1])
                    for iv in range(coarse_v_idxs[b], coarse_v_idxs[b + 1])
                )
                for b in range(nc_v)
            )
            and any(c_solid[0][b] and (coarse_v_idxs[b + 1] - coarse_v_idxs[b] > 1) for b in range(nc_v))
        )
        colN_v_collapse = (
            (not can_collapse_py)
            and (nc_u >= 2)
            and all(
                (not c_solid[nc_u - 1][b]) or all(
                    pocket_cell_owner[iu][iv] < 0
                    for iu in range(coarse_u_idxs[nc_u - 1], coarse_u_idxs[nc_u])
                    for iv in range(coarse_v_idxs[b], coarse_v_idxs[b + 1])
                )
                for b in range(nc_v)
            )
            and any(c_solid[nc_u - 1][b] and (coarse_v_idxs[b + 1] - coarse_v_idxs[b] > 1) for b in range(nc_v))
        )

        if (
            iu_core1 > iu_core0
            and iv_core1 > iv_core0
            and all(idx == 0 or idx == nu or (iu_core0 <= idx <= iu_core1) for idx in coarse_u_idxs)
            and all(idx == 0 or idx == nv or (iv_core0 <= idx <= iv_core1) for idx in coarse_v_idxs)
        ):
            for iu in range(nu):
                for iv in range(nv):
                    if not solid[iu][iv]:
                        continue
                    if (
                        (can_collapse_bot and iv == 0 and not (col0_v_collapse and iu < coarse_u_idxs[1]) and not (colN_v_collapse and iu >= coarse_u_idxs[-2]))
                        or (can_collapse_top and iv == nv - 1 and not (col0_v_collapse and iu < coarse_u_idxs[1]) and not (colN_v_collapse and iu >= coarse_u_idxs[-2]))
                        or (can_collapse_ny and iu == 0)
                        or (can_collapse_py and iu == nu - 1)
                    ):
                        skip_outer_cells.add((iu, iv))

            # Divide the 4 border bands cleanly using diagonal corner edges (when adjacent borders both collapse)!
            # Each coarse boundary run (a or b) transitions dense inner row -> 2-vert coarse outer edge!
            if can_collapse_top:
                for a in range(nc_u):
                    if not c_solid[a][nc_v - 1]:
                        continue
                    if (a == 0 and col0_v_collapse) or (a == nc_u - 1 and colN_v_collapse):
                        continue
                    ia0, ia1 = coarse_u_idxs[a], coarse_u_idxs[a + 1]
                    d0 = max(ia0, iu_core0) if (a == 0 and can_collapse_ny) else ia0
                    d1 = min(ia1, iu_core1) if (a == nc_u - 1 and can_collapse_py) else ia1
                    d_row = [_gv(iu, nv - 1, 1) for iu in range(d0, d1 + 1)]
                    s_row = [_gv(ia0, nv, 1), _gv(ia1, nv, 1)]
                    qf.emit_local_density_transition(bm_work, d_row, s_row, flip=(sgn < 0))
                    outer_border_stepdown_edges.add(("pz", a, nc_v - 1))
            if can_collapse_bot:
                for a in range(nc_u):
                    if not c_solid[a][0]:
                        continue
                    if (a == 0 and col0_v_collapse) or (a == nc_u - 1 and colN_v_collapse):
                        continue
                    ia0, ia1 = coarse_u_idxs[a], coarse_u_idxs[a + 1]
                    d0 = max(ia0, iu_core0) if (a == 0 and can_collapse_ny) else ia0
                    d1 = min(ia1, iu_core1) if (a == nc_u - 1 and can_collapse_py) else ia1
                    d_row = [_gv(iu, 1, 1) for iu in range(d0, d1 + 1)]
                    s_row = [_gv(ia0, 0, 1), _gv(ia1, 0, 1)]
                    qf.emit_local_density_transition(bm_work, d_row, s_row, flip=(sgn > 0))
                    outer_border_stepdown_edges.add(("nz", a, 0))
            if can_collapse_ny:
                for b in range(nc_v):
                    if not c_solid[0][b]:
                        continue
                    iv0, iv1 = coarse_v_idxs[b], coarse_v_idxs[b + 1]
                    d0 = max(iv0, iv_core0) if (b == 0 and can_collapse_bot) else iv0
                    d1 = min(iv1, iv_core1) if (b == nc_v - 1 and can_collapse_top) else iv1
                    d_row = [_gv(1, iv, 1) for iv in range(d0, d1 + 1)]
                    s_row = [_gv(0, iv0, 1), _gv(0, iv1, 1)]
                    qf.emit_local_density_transition(bm_work, d_row, s_row, flip=(sgn > 0))
                    outer_border_stepdown_edges.add(("ny", 0, b))
            if can_collapse_py:
                for b in range(nc_v):
                    if not c_solid[nc_u - 1][b]:
                        continue
                    iv0, iv1 = coarse_v_idxs[b], coarse_v_idxs[b + 1]
                    d0 = max(iv0, iv_core0) if (b == 0 and can_collapse_bot) else iv0
                    d1 = min(iv1, iv_core1) if (b == nc_v - 1 and can_collapse_top) else iv1
                    d_row = [_gv(nu - 1, iv, 1) for iv in range(d0, d1 + 1)]
                    s_row = [_gv(nu, iv0, 1), _gv(nu, iv1, 1)]
                    qf.emit_local_density_transition(bm_work, d_row, s_row, flip=(sgn < 0))
                    outer_border_stepdown_edges.add(("py", nc_u - 1, b))

            # Collapse pocket-free outer-end coarse columns (`a == 0` / `a == nc_u - 1`) cleanly across FULL `[iv0..iv1]`
            # so top/bottom/end boundaries match 100% watertightly with ZERO open edges & ZERO horizontal rim loops!
            if col0_v_collapse:
                ia0, ia1 = coarse_u_idxs[0], coarse_u_idxs[1]
                for b in range(nc_v):
                    if not c_solid[0][b]:
                        continue
                    iv0, iv1 = coarse_v_idxs[b], coarse_v_idxs[b + 1]
                    for iu in range(ia0, ia1):
                        for iv in range(iv0, iv1):
                            skip_outer_cells.add((iu, iv))
                    d_row = [_gv(ia1, iv, 1) for iv in range(iv0, iv1 + 1)]
                    s_row = [_gv(ia0, iv0, 1), _gv(ia0, iv1, 1)]
                    qf.emit_local_density_transition(bm_work, d_row, s_row, pure_quad=True, flip=(sgn > 0))
                    outer_border_stepdown_edges.add(("ny", 0, b))
                    if b == nc_v - 1:
                        outer_border_stepdown_edges.add(("pz", 0, b))
                    if b == 0:
                        outer_border_stepdown_edges.add(("nz", 0, b))
            if colN_v_collapse:
                ia0, ia1 = coarse_u_idxs[nc_u - 1], coarse_u_idxs[nc_u]
                for b in range(nc_v):
                    if not c_solid[nc_u - 1][b]:
                        continue
                    iv0, iv1 = coarse_v_idxs[b], coarse_v_idxs[b + 1]
                    for iu in range(ia0, ia1):
                        for iv in range(iv0, iv1):
                            skip_outer_cells.add((iu, iv))
                    d_row = [_gv(ia0, iv, 1) for iv in range(iv0, iv1 + 1)]
                    s_row = [_gv(ia1, iv0, 1), _gv(ia1, iv1, 1)]
                    qf.emit_local_density_transition(bm_work, d_row, s_row, pure_quad=True, flip=(sgn < 0))
                    outer_border_stepdown_edges.add(("py", nc_u - 1, b))
                    if b == nc_v - 1:
                        outer_border_stepdown_edges.add(("pz", nc_u - 1, b))
                    if b == 0:
                        outer_border_stepdown_edges.add(("nz", nc_u - 1, b))

        # Blank inner face strictly on coarse grid (0 pocket loops!) + clean perimeter rims!
        # When `cap_nz` or `cap_pz` is active and a column has `ia1 - ia0 >= 2`, keep U aligned 1:1 across
        # all cells in that column so thin 3 mm top/bottom rims stay exact 90-deg rectangles (0 21x rim cascades!)
        for a in range(nc_u):
            ia0, ia1 = coarse_u_idxs[a], coarse_u_idxs[a + 1]
            keep_u_col = (ia1 - ia0 >= 2) and (cap_nz or cap_pz)
            for b in range(nc_v):
                if not c_solid[a][b]:
                    continue
                iv0, iv1 = coarse_v_idxs[b], coarse_v_idxs[b + 1]
                if keep_u_col:
                    for iu_i in range(ia0, ia1):
                        _emit_quad_oriented(
                            _gv(iu_i, iv0, 0), _gv(iu_i + 1, iv0, 0), _gv(iu_i + 1, iv1, 0), _gv(iu_i, iv1, 0),
                            outward_plus_x=(sgn < 0),
                        )
                else:
                    _emit_quad_oriented(
                        _gv(ia0, iv0, 0), _gv(ia1, iv0, 0), _gv(ia1, iv1, 0), _gv(ia0, iv1, 0),
                        outward_plus_x=(sgn < 0),
                    )
                if (a == 0 and cap_ny) or (a > 0 and not c_solid[a - 1][b]):
                    if ("ny", a, b) in outer_border_stepdown_edges:
                        verts = [_gv(ia0, iv0, 0), _gv(ia0, iv0, 1), _gv(ia0, iv1, 1), _gv(ia0, iv1, 0)]
                        _add_face(verts if sgn > 0 else list(reversed(verts)))
                    else:
                        d_out = [_gv(ia0, iv, 1) for iv in range(iv0, iv1 + 1)]
                        s_in = [_gv(ia0, iv0, 0), _gv(ia0, iv1, 0)]
                        qf.emit_local_density_transition(bm_work, d_out, s_in, pure_quad=False, flip=(sgn < 0))
                if (a == nc_u - 1 and cap_py) or (a < nc_u - 1 and not c_solid[a + 1][b]):
                    if ("py", a, b) in outer_border_stepdown_edges:
                        verts = [_gv(ia1, iv0, 1), _gv(ia1, iv0, 0), _gv(ia1, iv1, 0), _gv(ia1, iv1, 1)]
                        _add_face(verts if sgn > 0 else list(reversed(verts)))
                    else:
                        d_out = [_gv(ia1, iv, 1) for iv in range(iv0, iv1 + 1)]
                        s_in = [_gv(ia1, iv0, 0), _gv(ia1, iv1, 0)]
                        qf.emit_local_density_transition(bm_work, d_out, s_in, pure_quad=False, flip=(sgn > 0))
                if (b == 0 and cap_nz) or (b > 0 and not c_solid[a][b - 1]):
                    if ("nz", a, b) in outer_border_stepdown_edges:
                        verts = [_gv(ia0, iv0, 1), _gv(ia0, iv0, 0), _gv(ia1, iv0, 0), _gv(ia1, iv0, 1)]
                        _add_face(verts if sgn > 0 else list(reversed(verts)))
                    elif keep_u_col:
                        for iu_i in range(ia0, ia1):
                            verts = [_gv(iu_i, iv0, 1), _gv(iu_i, iv0, 0), _gv(iu_i + 1, iv0, 0), _gv(iu_i + 1, iv0, 1)]
                            _add_face(verts if sgn > 0 else list(reversed(verts)))
                    else:
                        d_out = [_gv(iu, iv0, 1) for iu in range(ia0, ia1 + 1)]
                        s_in = [_gv(ia0, iv0, 0), _gv(ia1, iv0, 0)]
                        qf.emit_local_density_transition(bm_work, d_out, s_in, pure_quad=False, flip=(sgn > 0))
                if (b == nc_v - 1 and cap_pz) or (b < nc_v - 1 and not c_solid[a][b + 1]):
                    if ("pz", a, b) in outer_border_stepdown_edges:
                        verts = [_gv(ia0, iv1, 0), _gv(ia0, iv1, 1), _gv(ia1, iv1, 1), _gv(ia1, iv1, 0)]
                        _add_face(verts if sgn > 0 else list(reversed(verts)))
                    elif keep_u_col:
                        for iu_i in range(ia0, ia1):
                            verts = [_gv(iu_i, iv1, 0), _gv(iu_i, iv1, 1), _gv(iu_i + 1, iv1, 1), _gv(iu_i + 1, iv1, 0)]
                            _add_face(verts if sgn > 0 else list(reversed(verts)))
                    else:
                        d_out = [_gv(iu, iv1, 1) for iu in range(ia0, ia1 + 1)]
                        s_in = [_gv(ia0, iv1, 0), _gv(ia1, iv1, 0)]
                        qf.emit_local_density_transition(bm_work, d_out, s_in, pure_quad=False, flip=(sgn < 0))

    # When `_outer_tb_u` is supplied and `use_outer_tb_stepdown` is False (full-height bay mode),
    # skip internal bulkhead-only U-ticks (`_inner_u_bounds`) on the OUTER wall so outer visible
    # panels match `_outer_tb_u` 1:1 without `3–4 mm` bulkhead thickness rings!
    outer_skip_bh_cols: dict[int, int] = {}
    if (
        (not use_outer_tb_stepdown)
        and (_outer_tb_u is not None)
        and (_inner_u_bounds is not None)
    ):
        outer_u_set = [float(u) for u in _outer_tb_u]
        for idx_bh, bh_u in enumerate(_inner_u_bounds):
            if idx_bh == 0 and cap_ny:
                continue
            if idx_bh == 1 and cap_py:
                continue
            bh_f = float(bh_u)
            if any(abs(bh_f - ou) <= merge_tol * 1.5 for ou in outer_u_set):
                continue
            ibh = _nearest_idx(us, bh_f)
            if 0 < ibh < nu and abs(us[ibh] - bh_f) <= merge_tol * 1.5:
                if (
                    all(solid[ibh - 1][iv] and solid[ibh][iv] and pocket_cell_owner[ibh - 1][iv] < 0 and pocket_cell_owner[ibh][iv] < 0 for iv in range(nv))
                    and (ibh - 1) not in outer_skip_bh_cols
                    and ibh not in outer_skip_bh_cols
                ):
                    outer_skip_bh_cols[ibh - 1] = ibh + 1
                    for iv in range(nv):
                        skip_outer_cells.add((ibh - 1, iv))
                        skip_outer_cells.add((ibh, iv))

    for iu_start, iu_end in outer_skip_bh_cols.items():
        for iv in range(nv):
            _emit_quad_oriented(
                _gv(iu_start, iv, 1), _gv(iu_end, iv, 1), _gv(iu_end, iv + 1, 1), _gv(iu_start, iv + 1, 1),
                outward_plus_x=(sgn > 0),
            )

    _blank_in_zs = (
        [vs[0], vs[0] + (vs[nv] - vs[0]) / 3.0, vs[0] + 2.0 * (vs[nv] - vs[0]) / 3.0, vs[nv]]
        if (vs[nv] - vs[0]) > 0.025
        else [vs[0], vs[nv]]
    )
    _blank_in_v: dict[tuple[int, int], Any] = {}

    def _g_blank_in(iu_idx: int, iz_idx: int) -> Any:
        if iz_idx == 0:
            return _gv(iu_idx, 0, 0)
        if iz_idx == len(_blank_in_zs) - 1:
            return _gv(iu_idx, nv, 0)
        key = (iu_idx, iz_idx)
        v = _blank_in_v.get(key)
        if v is None:
            v = bm_work.verts.new((xi, us[iu_idx], _blank_in_zs[iz_idx]))
            _blank_in_v[key] = v
        return v

    for iu in range(nu):
        uc_cell = 0.5 * (us[iu] + us[iu + 1])
        emit_inner_col = (in_u_lo <= uc_cell <= in_u_hi)
        if collapse_blank_inner_z and (not use_inner_tb_stepdown) and emit_inner_col:
            for iz_r in range(len(_blank_in_zs) - 1):
                _emit_quad_oriented(
                    _g_blank_in(iu, iz_r), _g_blank_in(iu + 1, iz_r),
                    _g_blank_in(iu + 1, iz_r + 1), _g_blank_in(iu, iz_r + 1),
                    outward_plus_x=(sgn < 0),
                )
        for iv in range(nv):
            if not solid[iu][iv]:
                continue
            pid = pocket_cell_owner[iu][iv]
            is_through = (pid >= 0 and active_pockets[pid]["through"])
            if pid < 0 and (iu, iv) not in skip_outer_cells and not (use_outer_tb_stepdown and (iv == 0 or iv == nv - 1)):
                _emit_quad_oriented(
                    _gv(iu, iv, 1), _gv(iu + 1, iv, 1), _gv(iu + 1, iv + 1, 1), _gv(iu, iv + 1, 1),
                    outward_plus_x=(sgn > 0),
                )
            if (
                (not is_through)
                and emit_inner_col
                and (not collapse_blank_inner_z)
                and (not use_coarse_inner_and_rims)
                and ((iu, iv) not in skip_inner_cells)
                and not (use_inner_tb_stepdown and (iv == 0 or iv == nv - 1))
            ):
                _emit_quad_oriented(
                    _gv(iu, iv, 0), _gv(iu + 1, iv, 0), _gv(iu + 1, iv + 1, 0), _gv(iu, iv + 1, 0),
                    outward_plus_x=(sgn < 0),
                )
            if not use_coarse_inner_and_rims:
                if (iu == 0 and cap_ny) or (iu > 0 and not solid[iu - 1][iv]):
                    verts = [_gv(iu, iv, 0), _gv(iu, iv, 1), _gv(iu, iv + 1, 1), _gv(iu, iv + 1, 0)]
                    _add_face(verts if sgn > 0 else list(reversed(verts)))
                if (iu == nu - 1 and cap_py) or (iu < nu - 1 and not solid[iu + 1][iv]):
                    verts = [_gv(iu + 1, iv, 1), _gv(iu + 1, iv, 0), _gv(iu + 1, iv + 1, 0), _gv(iu + 1, iv + 1, 1)]
                    _add_face(verts if sgn > 0 else list(reversed(verts)))
                if (iv == 0 and cap_nz) or (iv > 0 and not solid[iu][iv - 1]):
                    verts = [_gv(iu, iv, 1), _gv(iu, iv, 0), _gv(iu + 1, iv, 0), _gv(iu + 1, iv, 1)]
                    _add_face(verts if sgn > 0 else list(reversed(verts)))
                if (iv == nv - 1 and cap_pz) or (iv < nv - 1 and not solid[iu][iv + 1]):
                    verts = [_gv(iu, iv + 1, 0), _gv(iu, iv + 1, 1), _gv(iu + 1, iv + 1, 1), _gv(iu + 1, iv + 1, 0)]
                    _add_face(verts if sgn > 0 else list(reversed(verts)))

    # 5. Emit each milled CNC pocket / chevron band / stepped-bezel through-cutout!
    def _bridge_uv_rings(r_outer: list[Any], r_inner: list[Any], *, flip_normal: bool = False) -> None:
        m = len(r_outer)
        for k in range(m):
            kn = (k + 1) % m
            q = [r_outer[k], r_outer[kn], r_inner[kn], r_inner[k]]
            _add_face(list(reversed(q)) if flip_normal else q)

    def _emit_planar_quad(v0, v1, v2, v3, *, flip: bool = False) -> None:
        """Emit a quad if planar (`tri_dot >= 0.88`), else split cleanly into 2 planar triangles (0 twisted quads!)."""
        vs_q = [v3, v2, v1, v0] if flip else [v0, v1, v2, v3]
        if len(set(vs_q)) < 3:
            return
        if len(set(vs_q)) == 3:
            _add_face(list(dict.fromkeys(vs_q)))
            return
        p0, p1, p2, p3 = vs_q[0].co, vs_q[1].co, vs_q[2].co, vs_q[3].co
        n1 = (p1 - p0).cross(p2 - p0)
        n2 = (p2 - p0).cross(p3 - p0)
        if n1.length > 1e-12 and n2.length > 1e-12 and n1.normalized().dot(n2.normalized()) >= 0.88:
            _add_face(vs_q)
        else:
            _add_face([vs_q[0], vs_q[1], vs_q[2]])
            _add_face([vs_q[0], vs_q[2], vs_q[3]])

    for p_info in active_pockets:
        ia, ib, ja, jb = p_info["idx_rect"]
        flip_dir = (sgn < 0)
        flip_trans_outer = (sgn > 0)
        flip_trans_inner = (sgn < 0)

        bay_bot_o = [_gv(iu, ja, 1) for iu in range(ia, ib + 1)]
        bay_right_o = [_gv(ib, iv, 1) for iv in range(ja, jb + 1)]
        bay_top_o = [_gv(iu, jb, 1) for iu in range(ib, ia - 1, -1)]
        bay_left_o = [_gv(ia, iv, 1) for iv in range(jb, ja - 1, -1)]

        if p_info.get("kind") == "chevron_band":
            ycs = p_info["y_centers"]
            hw_g = p_info["groove_w"] * 0.5
            lc_c = p_info["lip_chamfer"]
            d_c = p_info["depth"]
            kink_dy = p_info["kink_dy"]
            zb, zk, zt = p_info["z_bot"], p_info["z_kink"], p_info["z_top"]
            u_min_b, u_max_b = us[ia], us[ib]
            v_min_b, v_max_b = vs[ja], vs[jb]

            def _groove_frac(uy: float) -> float:
                best = 0.0
                for yc in ycs:
                    dist = abs(uy - yc)
                    if dist <= hw_g - lc_c:
                        return 1.0
                    if dist < hw_g + lc_c:
                        f_v = (hw_g + lc_c - dist) / max(1e-7, 2.0 * lc_c)
                        if f_v > best:
                            best = f_v
                return best

            def _rec_and_kink(zv: float) -> tuple[float, float]:
                if zv <= zb - lc_c:
                    return 0.0, 0.0
                if zv < zb + lc_c * 0.5:
                    t_v = (zv - (zb - lc_c)) / max(1e-7, 1.5 * lc_c)
                    return max(0.0, min(1.0, t_v)), 0.0
                if zv <= zk:
                    return 1.0, 0.0
                if zv <= zt - lc_c * 0.5:
                    kt = (zv - zk) / max(1e-7, (zt - lc_c * 0.5) - zk)
                    return 1.0, max(0.0, min(1.0, kt))
                if zv < zt + lc_c:
                    t_v = 1.0 - (zv - (zt - lc_c * 0.5)) / max(1e-7, 1.5 * lc_c)
                    return max(0.0, min(1.0, t_v)), 1.0
                return 0.0, 1.0

            if local_loop_termination:
                # Build chevron grooves on a PRIVATE local sub-grid tightly fitted around the ACTUAL
                # groove bounds (leaving generous flat transition margins instead of `0.7 mm` needle strips!)
                if preserve_bay_loops:
                    chev_u_lo = min(ycs[0], ycs[0] + kink_dy) - hw_g - lc_c
                    chev_u_hi = max(ycs[-1], ycs[-1] + kink_dy) + hw_g + lc_c
                    chev_v_lo = zb - lc_c
                    chev_v_hi = zt + lc_c
                    # Buffer left/right borders evenly (`~1.8 mm`) while keeping `cv0/cv1` exact at outer groove lips
                    # (eliminates redundant 1.0-1.4 mm top/bottom flat strips -> ZERO 8-14 deg chevron corner slivers!)
                    u_pad_g = min(0.0020, 0.35 * max(0.0, chev_u_lo - u_min_b))
                    u_pad_r = min(0.0016, 0.32 * max(0.0, u_max_b - chev_u_hi))
                    cu0 = max(u_min_b + 0.0016, chev_u_lo - u_pad_g)
                    cu1 = min(u_max_b - 0.0016, chev_u_hi + u_pad_r)
                    cv0 = max(v_min_b + 0.0014, chev_v_lo)
                    cv1 = min(v_max_b - 0.0014, chev_v_hi)
                else:
                    pad_u = min(0.0018, 0.06 * (u_max_b - u_min_b))
                    pad_v = min(0.0007, 0.04 * (v_max_b - v_min_b))
                    cu0 = u_min_b + pad_u
                    cu1 = u_max_b - pad_u
                    cv0 = v_min_b + pad_v
                    cv1 = v_max_b - pad_v

                loc_raw_u: list[float] = [cu0, cu1]
                for yc in ycs:
                    for gu in (yc - hw_g - lc_c, yc - hw_g + lc_c, yc + hw_g - lc_c, yc + hw_g + lc_c):
                        if cu0 + 0.00025 < gu < cu1 - 0.00025:
                            loc_raw_u.append(gu)
                loc_raw_v: list[float] = [cv0, cv1]
                for gv in (zb - lc_c, zb + lc_c * 0.5, zk, zt - lc_c * 0.5, zt + lc_c):
                    if cv0 + 0.00015 < gv < cv1 - 0.00015:
                        loc_raw_v.append(gv)

                loc_us = _merge_sorted(loc_raw_u, tol=0.00015)
                loc_vs = _merge_sorted(loc_raw_v, tol=0.00015)

                # Match parity of local U/V segment counts against coarse bay edge counts so margins are 100% pure-quad!
                m_u = ib - ia
                if ((len(loc_us) - 1) - m_u) % 2 == 1 and len(loc_us) >= 2:
                    flat_gaps = [
                        (loc_us[k + 1] - loc_us[k], k)
                        for k in range(len(loc_us) - 1)
                        if _groove_frac(0.5 * (loc_us[k] + loc_us[k + 1])) < 0.01
                    ]
                    if flat_gaps:
                        _, best_k = max(flat_gaps)
                        loc_us.insert(best_k + 1, 0.5 * (loc_us[best_k] + loc_us[best_k + 1]))
                m_v = jb - ja
                if ((len(loc_vs) - 1) - m_v) % 2 == 1 and len(loc_vs) >= 2:
                    best_k = max(range(len(loc_vs) - 1), key=lambda k: loc_vs[k + 1] - loc_vs[k])
                    loc_vs.insert(best_k + 1, 0.5 * (loc_vs[best_k] + loc_vs[best_k + 1]))

                n_lu, n_lv = len(loc_us), len(loc_vs)
                chev_v_loc: dict[tuple[int, int], Any] = {}
                for iu_l, uy in enumerate(loc_us):
                    for iv_l, zv in enumerate(loc_vs):
                        is_lr_border = (iu_l == 0 or iu_l == n_lu - 1)
                        is_tb_border = (iv_l == 0 or iv_l == n_lv - 1)
                        if is_lr_border:
                            chev_v_loc[(iu_l, iv_l)] = bm_work.verts.new((xo, uy, zv))
                        else:
                            gf = _groove_frac(uy)
                            rs_v, ks_v = _rec_and_kink(zv)
                            # Keep kink shift aligned along top flat border with >= 1.0 mm clearance from cu0/cu1
                            # so chamfer lips stay 100% unsheared and border edges never pinch to 0.3 mm!
                            py = max(cu0 + 0.0010, min(cu1 - 0.0010, uy + kink_dy * ks_v))
                            px = xo if is_tb_border else (xo - sgn * (d_c * gf * rs_v))
                            chev_v_loc[(iu_l, iv_l)] = bm_work.verts.new((px, py, zv))

                for iu_l in range(n_lu - 1):
                    for iv_l in range(n_lv - 1):
                        _emit_planar_quad(
                            chev_v_loc[(iu_l, iv_l)],
                            chev_v_loc[(iu_l + 1, iv_l)],
                            chev_v_loc[(iu_l + 1, iv_l + 1)],
                            chev_v_loc[(iu_l, iv_l + 1)],
                            flip=flip_dir,
                        )

                # Step down all 4 chevron perimeter chains locally to the coarse bay perimeter!
                # On tall top/bottom margins (`> 4.0 mm`), insert 1 mid-step row at `t = 0.34` so narrow
                # `1.2-1.5 mm` chevron lip edges terminate locally at `>= 30 deg` instead of stretching across `6-9 mm`!
                c_bot = [chev_v_loc[(i, 0)] for i in range(n_lu)]
                c_right = [chev_v_loc[(n_lu - 1, j)] for j in range(n_lv)]
                c_top = [chev_v_loc[(i, n_lv - 1)] for i in range(n_lu - 1, -1, -1)]
                c_left = [chev_v_loc[(0, j)] for j in range(n_lv - 1, -1, -1)]

                def _bridge_chev_edge(c_edge: list[Any], b_edge: list[Any], margin_d: float) -> None:
                    if (len(c_edge) >= 9 and margin_d > 0.0040) or (len(c_edge) >= 5 and len(b_edge) == 2 and margin_d > 0.0022):
                        k_m = max(len(b_edge), min(len(c_edge) - 2, (len(c_edge) + len(b_edge)) // 2))
                        if k_m >= 4:
                            p_a = c_edge[0].co.lerp(b_edge[0].co, 0.44)
                            p_b = c_edge[-1].co.lerp(b_edge[-1].co, 0.44)
                            mid_in = [
                                bm_work.verts.new(p_a.lerp(p_b, j / float(k_m - 1)))
                                for j in range(1, k_m - 1)
                            ]
                            qf.emit_local_density_transition(bm_work, [c_edge[0], c_edge[1]], [b_edge[0], mid_in[0]], pure_quad=False, flip=flip_trans_outer, max_aspect=max_q_asp, max_corner_valence=6)
                            qf.emit_local_density_transition(bm_work, [c_edge[-2], c_edge[-1]], [mid_in[-1], b_edge[-1]], pure_quad=False, flip=flip_trans_outer, max_aspect=max_q_asp, max_corner_valence=6)
                            qf.emit_local_density_transition(bm_work, c_edge[1:-1], mid_in, pure_quad=False, flip=flip_trans_outer, max_aspect=max_q_asp, max_corner_valence=6)
                            qf.emit_local_density_transition(bm_work, mid_in, b_edge, pure_quad=False, flip=flip_trans_outer, max_aspect=max_q_asp, max_corner_valence=6)
                            return
                    qf.emit_local_density_transition(bm_work, c_edge, b_edge, pure_quad=False, flip=flip_trans_outer, max_aspect=max_q_asp, max_corner_valence=6)

                _bridge_chev_edge(c_bot, bay_bot_o, max(0.0, cv0 - v_min_b))
                _bridge_chev_edge(c_right, bay_right_o, max(0.0, u_max_b - cu1))
                _bridge_chev_edge(c_top, bay_top_o, max(0.0, v_max_b - cv1))
                _bridge_chev_edge(c_left, bay_left_o, max(0.0, cu0 - u_min_b))
            else:
                chev_v: dict[tuple[int, int], Any] = {}
                for iu in range(ia, ib + 1):
                    for iv in range(ja, jb + 1):
                        if iu in (ia, ib) or iv in (ja, jb):
                            chev_v[(iu, iv)] = _gv(iu, iv, 1)
                        else:
                            uy = us[iu]
                            zv = vs[iv]
                            gf = _groove_frac(uy)
                            rs_v, ks_v = _rec_and_kink(zv)
                            py = max(u_min_b + 0.0004, min(u_max_b - 0.0004, uy + kink_dy * ks_v))
                            px = xo - sgn * (d_c * gf * rs_v)
                            chev_v[(iu, iv)] = bm_work.verts.new((px, py, zv))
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

        poly = p_info["poly"]
        bezel = p_info["bezel_step"]
        bezel_poly = p_info["bezel_poly"]

        if local_loop_termination:
            # EXACT mk116 4-corner-quad concentric bay framing + pure-quad pocket floor + aspect-safe contour edges
            # (ZERO ray-cast corner chopping, ZERO 4-deg corner darts, ZERO starbursts, ZERO >10x bevel slivers!)
            bay_counts = (ib - ia, jb - ja, ib - ia, jb - ja)
            bay_sides_o = [bay_bot_o, bay_right_o, bay_top_o, bay_left_o]

            def _subdiv_long_ring_edges(
                rings_in: list[list[tuple[float, float]]],
                max_seg: float,
            ) -> list[list[tuple[float, float]]]:
                if max_seg <= 1e-6 or not rings_in:
                    return rings_in
                ref_r = rings_in[0]
                m_r = len(ref_r)
                out_rs: list[list[tuple[float, float]]] = [[] for _ in rings_in]
                for k in range(m_r):
                    kn = (k + 1) % m_r
                    el = math.hypot(ref_r[kn][0] - ref_r[k][0], ref_r[kn][1] - ref_r[k][1])
                    n_s = max(1, int(math.ceil(el / max_seg)))
                    for r_i, r in enumerate(rings_in):
                        pa, pb = r[k], r[kn]
                        out_rs[r_i].append(pa)
                        for s_k in range(1, n_s):
                            t = s_k / float(n_s)
                            out_rs[r_i].append((pa[0] + (pb[0] - pa[0]) * t, pa[1] + (pb[1] - pa[1]) * t))
                return out_rs

            def _cyc_idxs(m_n: int, c_a: int, c_b: int) -> list[int]:
                out_i = [c_a]
                cur = c_a
                for _ in range(m_n):
                    if cur == c_b:
                        break
                    cur = (cur + 1) % m_n
                    out_i.append(cur)
                return out_i

            def _mono_rect_ticks(vals: Sequence[float], lo: float, hi: float) -> list[float]:
                k_n = len(vals)
                if k_n == 0:
                    return []
                span = max(1e-6, hi - lo)
                min_edge_pad = min(0.00035, 0.14 * span)
                a_lo, a_hi = lo + min_edge_pad, hi - min_edge_pad
                if a_hi <= a_lo + 1e-6:
                    a_lo, a_hi = lo + 0.14 * span, hi - 0.14 * span
                if k_n == 1:
                    return [max(a_lo, min(a_hi, float(vals[0])))]
                # Anchor endpoints directly to corner-vertex coordinates `vals[0], vals[-1]` so ALL 4
                # mk116 corner quads are exact 90-deg rectangles and EVERY rounded-corner quad stays
                # strictly convex (`0` twisted/boomerang quads!)
                v0_c = max(a_lo, min(a_hi - 1e-5, float(vals[0])))
                v1_c = max(v0_c + 1e-5, min(a_hi, float(vals[-1])))
                if k_n == 2:
                    return [v0_c, v1_c]
                even_t = [v0_c + (v1_c - v0_c) * (j / float(k_n - 1)) for j in range(k_n)]
                # Balanced 38% even + 62% projected interior ticks avoids BOTH 16.7-deg holding-loop shear
                # AND 11.7-deg bunched small-radius corner triangles!
                res_t = [v0_c] + [
                    max(v0_c, min(v1_c, 0.38 * even_t[j] + 0.62 * float(vals[j])))
                    for j in range(1, k_n - 1)
                ] + [v1_c]
                min_step = min(0.65 * (v1_c - v0_c) / float(k_n - 1), max(0.00038, 0.45 * (v1_c - v0_c) / float(k_n - 1)))
                for j in range(1, k_n):
                    if res_t[j] < res_t[j - 1] + min_step:
                        res_t[j] = res_t[j - 1] + min_step
                if res_t[-1] > v1_c:
                    res_t[-1] = v1_c
                    for j in range(k_n - 2, -1, -1):
                        if res_t[j] > res_t[j + 1] - min_step:
                            res_t[j] = res_t[j + 1] - min_step
                if res_t[0] < v0_c - 1e-7 or any(res_t[j + 1] <= res_t[j] + 1e-8 for j in range(k_n - 1)):
                    return even_t
                return res_t

            def _bridge_ring_to_bay_mk116(
                r_join: list[Any],
                uv_join: Sequence[tuple[float, float]],
                c_quad: tuple[int, int, int, int],
                b_sides: list[list[Any]],
                x_pl: float,
                out_plus_x: bool,
                flip_tr: bool,
            ) -> None:
                """Bridge a rounded pocket ring `r_join` to rectangular `b_sides` via 1 exact 4-corner-quad
                concentric mk116 holding frame + straight-to-straight pure-quad density transitions!
                """
                m_j = len(r_join)
                c_bl, c_br, c_tr, c_tl = c_quad
                idx_bot = _cyc_idxs(m_j, c_bl, c_br)
                idx_rgt = _cyc_idxs(m_j, c_br, c_tr)
                idx_top = list(reversed(_cyc_idxs(m_j, c_tr, c_tl)))
                idx_lft = list(reversed(_cyc_idxs(m_j, c_tl, c_bl)))

                u_b0, u_b1 = float(b_sides[0][0].co.y), float(b_sides[0][-1].co.y)
                v_b0, v_b1 = float(b_sides[1][0].co.z), float(b_sides[1][-1].co.z)
                u_p0 = min(p[0] for p in uv_join)
                u_p1 = max(p[0] for p in uv_join)
                v_p0 = min(p[1] for p in uv_join)
                v_p1 = max(p[1] for p in uv_join)

                m_l = max(1e-5, u_p0 - u_b0)
                m_r = max(1e-5, u_b1 - u_p1)
                m_b = max(1e-5, v_p0 - v_b0)
                m_t = max(1e-5, v_b1 - v_p1)

                du_l = min(0.0014, 0.36 * m_l)
                du_r = min(0.0014, 0.36 * m_r)
                dv_b = min(0.0014, 0.36 * m_b)
                dv_t = min(0.0014, 0.36 * m_t)
                um0, um1 = u_p0 - du_l, u_p1 + du_r
                vm0, vm1 = v_p0 - dv_b, v_p1 + dv_t

                def _balanced_side_ticks(idxs: list[int], axis: int, lo_v: float, hi_v: float, b_segs: int) -> list[float]:
                    k_s = len(idxs) - 1
                    raw_vals = [uv_join[k][axis] for k in idxs]
                    if k_s + 2 <= 3 * max(1, b_segs):
                        return _mono_rect_ticks(raw_vals, lo_v, hi_v)
                    # Cap concentric frame side to `<= 3 * b_segs - 2` inner segs so Stage 2 (`rect -> bay`)
                    # NEVER triggers a multi-level pyramid cascade inside a thin 0.7 mm margin (ZERO 0.04 mm strips!)
                    k_mid = max(1, min(k_s, 3 * max(1, b_segs) - 2))
                    if k_mid == 1:
                        samp = [raw_vals[0], raw_vals[-1]]
                    else:
                        samp = [raw_vals[int(round(j * k_s / float(k_mid)))] for j in range(k_mid + 1)]
                    return _mono_rect_ticks(samp, lo_v, hi_v)

                u_bt = _balanced_side_ticks(idx_bot, 0, um0, um1, len(b_sides[0]) - 1)
                v_rt = _balanced_side_ticks(idx_rgt, 1, vm0, vm1, len(b_sides[1]) - 1)
                u_tt = _balanced_side_ticks(idx_top, 0, um0, um1, len(b_sides[2]) - 1)
                v_lt = _balanced_side_ticks(idx_lft, 1, vm0, vm1, len(b_sides[3]) - 1)

                rc_bl = bm_work.verts.new((x_pl, um0, vm0))
                rc_br = bm_work.verts.new((x_pl, um1, vm0))
                rc_tr = bm_work.verts.new((x_pl, um1, vm1))
                rc_tl = bm_work.verts.new((x_pl, um0, vm1))

                row_b = [rc_bl] + [bm_work.verts.new((x_pl, uu, vm0)) for uu in u_bt] + [rc_br]
                col_r = [rc_br] + [bm_work.verts.new((x_pl, um1, vv)) for vv in v_rt] + [rc_tr]
                row_t = [rc_tl] + [bm_work.verts.new((x_pl, uu, vm1)) for uu in u_tt] + [rc_tr]
                col_l = [rc_bl] + [bm_work.verts.new((x_pl, um0, vv)) for vv in v_lt] + [rc_tl]

                # 4 exact 90-deg mk116 corner quads (pushes v5 poles cleanly onto rounded pocket corners!)
                _emit_quad_oriented(rc_bl, row_b[1], r_join[c_bl], col_l[1], out_plus_x)
                _emit_quad_oriented(row_b[-2], rc_br, col_r[1], r_join[c_br], out_plus_x)
                _emit_quad_oriented(r_join[c_tr], col_r[-2], rc_tr, row_t[-2], out_plus_x)
                _emit_quad_oriented(col_l[-2], r_join[c_tl], row_t[1], rc_tl, out_plus_x)

                # 4 orthogonal side-framing strips bridging r_join -> concentric rect (1:1 OR angle-safe Stage 1 reduction!)
                if len(row_b) - 2 == len(idx_bot):
                    for k in range(len(idx_bot) - 1):
                        _emit_quad_oriented(row_b[k + 1], row_b[k + 2], r_join[idx_bot[k + 1]], r_join[idx_bot[k]], out_plus_x)
                else:
                    qf.emit_local_density_transition(
                        bm_work, [r_join[k] for k in idx_bot], row_b[1:-1],
                        pure_quad=False, flip=out_plus_x, max_aspect=max_q_asp, max_corner_valence=6,
                    )
                if len(col_r) - 2 == len(idx_rgt):
                    for k in range(len(idx_rgt) - 1):
                        _emit_quad_oriented(r_join[idx_rgt[k]], col_r[k + 1], col_r[k + 2], r_join[idx_rgt[k + 1]], out_plus_x)
                else:
                    qf.emit_local_density_transition(
                        bm_work, [r_join[k] for k in idx_rgt], col_r[1:-1],
                        pure_quad=False, flip=out_plus_x, max_aspect=max_q_asp, max_corner_valence=6,
                    )
                if len(row_t) - 2 == len(idx_top):
                    for k in range(len(idx_top) - 1):
                        _emit_quad_oriented(r_join[idx_top[k]], r_join[idx_top[k + 1]], row_t[k + 2], row_t[k + 1], out_plus_x)
                else:
                    qf.emit_local_density_transition(
                        bm_work, [r_join[k] for k in idx_top], row_t[1:-1],
                        pure_quad=False, flip=(not out_plus_x), max_aspect=max_q_asp, max_corner_valence=6,
                    )
                if len(col_l) - 2 == len(idx_lft):
                    for k in range(len(idx_lft) - 1):
                        _emit_quad_oriented(col_l[k + 1], r_join[idx_lft[k]], r_join[idx_lft[k + 1]], col_l[k + 2], out_plus_x)
                else:
                    qf.emit_local_density_transition(
                        bm_work, [r_join[k] for k in idx_lft], col_l[1:-1],
                        pure_quad=False, flip=(not out_plus_x), max_aspect=max_q_asp, max_corner_valence=6,
                    )

                # Bridge all 4 strictly straight parallel rect sides -> bay sides (prefers pure quads,
                # upgrades thin rigid margins cleanly to full-height center-quad + 2 fat side tris -> 0 <22-deg darts!)
                rect_sides = [row_b, col_r, list(reversed(row_t)), list(reversed(col_l))]
                for s_i in range(4):
                    rs_c = rect_sides[s_i]
                    bs_c = b_sides[s_i]
                    if len(rs_c) >= len(bs_c):
                        qf.emit_local_density_transition(
                            bm_work, rs_c, bs_c, pure_quad=False, flip=flip_tr,
                            max_aspect=max_q_asp, max_corner_valence=6,
                        )
                    else:
                        qf.emit_local_density_transition(
                            bm_work, bs_c, rs_c, pure_quad=False, flip=(not flip_tr),
                            max_aspect=max_q_asp, max_corner_valence=6,
                        )

            if p_info["through"]:
                bay_sides_i = [
                    [_gv(iu, ja, 0) for iu in range(ia, ib + 1)],
                    [_gv(ib, iv, 0) for iv in range(ja, jb + 1)],
                    [_gv(iu, jb, 0) for iu in range(ib, ia - 1, -1)],
                    [_gv(ia, iv, 0) for iv in range(jb, ja - 1, -1)],
                ]
                if bezel and bezel_poly is not None:
                    bz_depth = min(wall_t * 0.65, max(0.0003, float(bezel[1])))
                    min_bz_w = min(float(bezel[0]), bz_depth, max(0.0006, wall_t - bz_depth))
                    max_seg_bz = max(0.0040, min(0.0090, 6.2 * min_bz_w))
                    bz_sub, poly_sub = _subdiv_long_ring_edges([bezel_poly, poly], max_seg_bz)
                    aligned, corners = _align_contour_side_parity([bz_sub, poly_sub], bay_counts)
                    bz_uv, in_uv = aligned[0], aligned[1]
                    r_bz_out = [bm_work.verts.new((xo, u, v)) for u, v in bz_uv]
                    r_bz_in = [bm_work.verts.new((xo - sgn * bz_depth, u, v)) for u, v in bz_uv]
                    r_port_step = [bm_work.verts.new((xo - sgn * bz_depth, u, v)) for u, v in in_uv]
                    r_port_back = [bm_work.verts.new((xi, u, v)) for u, v in in_uv]
                    _bridge_uv_rings(r_bz_out, r_bz_in, flip_normal=flip_dir)
                    _bridge_uv_rings(r_bz_in, r_port_step, flip_normal=flip_dir)
                    _bridge_uv_rings(r_port_step, r_port_back, flip_normal=flip_dir)
                    _bridge_ring_to_bay_mk116(r_bz_out, bz_uv, corners, bay_sides_o, xo, (sgn > 0), flip_trans_outer)
                    _bridge_ring_to_bay_mk116(r_port_back, in_uv, corners, bay_sides_i, xi, (sgn < 0), flip_trans_inner)
                else:
                    max_seg_th = max(0.0045, min(0.0095, 6.2 * wall_t))
                    (poly_sub,) = _subdiv_long_ring_edges([poly], max_seg_th)
                    aligned, corners = _align_contour_side_parity([poly_sub], bay_counts)
                    in_uv = aligned[0]
                    r_port_front = [bm_work.verts.new((xo, u, v)) for u, v in in_uv]
                    r_port_back = [bm_work.verts.new((xi, u, v)) for u, v in in_uv]
                    _bridge_uv_rings(r_port_front, r_port_back, flip_normal=flip_dir)
                    _bridge_ring_to_bay_mk116(r_port_front, in_uv, corners, bay_sides_o, xo, (sgn > 0), flip_trans_outer)
                    _bridge_ring_to_bay_mk116(r_port_back, in_uv, corners, bay_sides_i, xi, (sgn < 0), flip_trans_inner)
            else:
                depth = p_info["depth"]
                lip = p_info["lip_chamfer"]
                lip_in = float(lip[0]) if lip else 0.0
                lip_d = min(depth * 0.45, float(lip[1])) if lip else 0.0
                if lip_in > 1e-5 and lip_d > 1e-5:
                    lip_poly = qf.offset_closed_poly_2d(poly, lip_in)
                    min_ring_w = min(math.hypot(lip_in, lip_d), max(0.0005, depth - lip_d))
                    max_seg_bl = max(0.0036, min(0.0085, 6.2 * min_ring_w))
                    lip_sub, poly_sub = _subdiv_long_ring_edges([lip_poly, poly], max_seg_bl)
                    aligned, corners = _align_contour_side_parity([lip_sub, poly_sub], bay_counts)
                    lip_uv, in_uv = aligned[0], aligned[1]
                    r_lip = [bm_work.verts.new((xo, u, v)) for u, v in lip_uv]
                    r_top = [bm_work.verts.new((xo - sgn * lip_d, u, v)) for u, v in in_uv]
                    r_floor = [bm_work.verts.new((xo - sgn * depth, u, v)) for u, v in in_uv]
                    _bridge_uv_rings(r_lip, r_top, flip_normal=flip_dir)
                    _bridge_uv_rings(r_top, r_floor, flip_normal=flip_dir)
                    r_out_join, uv_out_join = r_lip, lip_uv
                else:
                    max_seg_bl = max(0.0040, min(0.0085, 6.2 * depth))
                    (poly_sub,) = _subdiv_long_ring_edges([poly], max_seg_bl)
                    aligned, corners = _align_contour_side_parity([poly_sub], bay_counts)
                    in_uv = aligned[0]
                    r_top = [bm_work.verts.new((xo, u, v)) for u, v in in_uv]
                    r_floor = [bm_work.verts.new((xo - sgn * depth, u, v)) for u, v in in_uv]
                    _bridge_uv_rings(r_top, r_floor, flip_normal=flip_dir)
                    r_out_join, uv_out_join = r_top, in_uv

                def _cap_pocket_floor_clean(in_uv_pts: Sequence[tuple[float, float]], floor_vs: list[Any], x_fl: float) -> None:
                    """Cap blind rounded pocket floor with 100% pure-quad 4-corner-quad inner grid (0 tris, 0 darts!)."""
                    m_fl = len(floor_vs)
                    if m_fl < 8:
                        _strip_cap_quads(bm_work, floor_vs, flip=flip_dir)
                        return
                    c_bl_f, c_br_f, c_tr_f, c_tl_f = corners
                    ib_f = _cyc_idxs(m_fl, c_bl_f, c_br_f)
                    ir_f = _cyc_idxs(m_fl, c_br_f, c_tr_f)
                    it_f = list(reversed(_cyc_idxs(m_fl, c_tr_f, c_tl_f)))
                    il_f = list(reversed(_cyc_idxs(m_fl, c_tl_f, c_bl_f)))
                    mu_f = len(ib_f) - 1
                    mv_f = len(ir_f) - 1
                    if mu_f != (len(it_f) - 1) or mv_f != (len(il_f) - 1) or mu_f < 2 or mv_f < 2:
                        _strip_cap_quads(bm_work, floor_vs, flip=flip_dir)
                        return
                    us_f = [p[0] for p in in_uv_pts]
                    vs_f = [p[1] for p in in_uv_pts]
                    u0_f, u1_f = min(us_f), max(us_f)
                    v0_f, v1_f = min(vs_f), max(vs_f)
                    span_u_f, span_v_f = u1_f - u0_f, v1_f - v0_f
                    r_ins_u = min(0.28 * span_u_f, max(0.0014, float(p_info["spec"].get("radius", 0.0015)) * 1.05))
                    r_ins_v = min(0.28 * span_v_f, max(0.0014, float(p_info["spec"].get("radius", 0.0015)) * 1.05))
                    iu0_f, iu1_f = u0_f + r_ins_u, u1_f - r_ins_u
                    iv0_f, iv1_f = v0_f + r_ins_v, v1_f - r_ins_v
                    # Uniformly spaced interior grid vertices aligned 1:1 with `ib_f[1:-1]` & `ir_f[1:-1]`
                    # (ZERO bunched 0.26 mm corner-arc projection needle strips!)
                    nu_in = mu_f - 1
                    nv_in = mv_f - 1
                    if nu_in == 1:
                        u_grid = [0.5 * (u0_f + u1_f)]
                    else:
                        even_ug = [iu0_f + (iu1_f - iu0_f) * (k / float(nu_in - 1)) for k in range(nu_in)]
                        raw_ug = [0.5 * (in_uv_pts[ib_f[k + 1]][0] + in_uv_pts[it_f[k + 1]][0]) for k in range(nu_in)]
                        u_grid = [
                            max(iu0_f, min(iu1_f, 0.22 * even_ug[k] + 0.78 * raw_ug[k]))
                            for k in range(nu_in)
                        ]
                        min_ug = 0.35 * (iu1_f - iu0_f) / float(nu_in - 1)
                        for k in range(1, nu_in):
                            if u_grid[k] < u_grid[k - 1] + min_ug:
                                u_grid[k] = u_grid[k - 1] + min_ug
                        if u_grid[-1] > iu1_f:
                            u_grid[-1] = iu1_f
                            for k in range(nu_in - 2, -1, -1):
                                if u_grid[k] > u_grid[k + 1] - min_ug:
                                    u_grid[k] = u_grid[k + 1] - min_ug
                        if any(u_grid[k + 1] <= u_grid[k] + 1e-7 for k in range(nu_in - 1)):
                            u_grid = even_ug
                    if nv_in == 1:
                        v_grid = [0.5 * (v0_f + v1_f)]
                    else:
                        v_grid = [iv0_f + (iv1_f - iv0_f) * (k / float(nv_in - 1)) for k in range(nv_in)]

                    grid_fl = [
                        [bm_work.verts.new((x_fl, uu, vv)) for vv in v_grid]
                        for uu in u_grid
                    ]
                    out_px = (sgn > 0)
                    # 4 fat convex corner kites bridging rounded corners cleanly onto inner grid corners!
                    _emit_quad_oriented(floor_vs[c_bl_f], floor_vs[ib_f[1]], grid_fl[0][0], floor_vs[il_f[1]], out_px)
                    _emit_quad_oriented(floor_vs[ib_f[-2]], floor_vs[c_br_f], floor_vs[ir_f[1]], grid_fl[-1][0], out_px)
                    _emit_quad_oriented(grid_fl[-1][-1], floor_vs[ir_f[-2]], floor_vs[c_tr_f], floor_vs[it_f[-2]], out_px)
                    _emit_quad_oriented(floor_vs[il_f[-2]], grid_fl[0][-1], floor_vs[it_f[1]], floor_vs[c_tl_f], out_px)
                    # 4 orthogonal perimeter strips (100% pure quads!)
                    for k in range(1, mu_f - 1):
                        _emit_quad_oriented(floor_vs[ib_f[k]], floor_vs[ib_f[k + 1]], grid_fl[k][0], grid_fl[k - 1][0], out_px)
                        _emit_quad_oriented(grid_fl[k - 1][-1], grid_fl[k][-1], floor_vs[it_f[k + 1]], floor_vs[it_f[k]], out_px)
                    for k in range(1, mv_f - 1):
                        _emit_quad_oriented(grid_fl[-1][k - 1], floor_vs[ir_f[k]], floor_vs[ir_f[k + 1]], grid_fl[-1][k], out_px)
                        _emit_quad_oriented(floor_vs[il_f[k]], grid_fl[0][k - 1], grid_fl[0][k], floor_vs[il_f[k + 1]], out_px)
                    # Interior pure-quad grid
                    for kc in range(nu_in - 1):
                        for kr in range(nv_in - 1):
                            _emit_quad_oriented(
                                grid_fl[kc][kr], grid_fl[kc + 1][kr], grid_fl[kc + 1][kr + 1], grid_fl[kc][kr + 1],
                                out_px,
                            )

                _cap_pocket_floor_clean(in_uv, r_floor, xo - sgn * depth)
                _bridge_ring_to_bay_mk116(r_out_join, uv_out_join, corners, bay_sides_o, xo, (sgn > 0), flip_trans_outer)
            continue

        # Legacy global-grid ray-cast mode (only when local_loop_termination=False)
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
        proj_inner_uv = [_ray_intersect_closed_poly_2d(centroid, pt, poly) for pt in bay_uv]

        if p_info["through"]:
            bay_inner = [_gv(iu, iv, 0) for iu, iv in bay_coords]
            if bezel and bezel_poly is not None:
                bz_depth = min(wall_t * 0.65, max(0.0003, float(bezel[1])))
                proj_bz_uv = [_ray_intersect_closed_poly_2d(centroid, pt, bezel_poly) for pt in bay_uv]
                r_bz_out = [bm_work.verts.new((xo, u, v)) for u, v in proj_bz_uv]
                r_bz_in = [bm_work.verts.new((xo - sgn * bz_depth, u, v)) for u, v in proj_bz_uv]
                r_port_step = [bm_work.verts.new((xo - sgn * bz_depth, u, v)) for u, v in proj_inner_uv]
                r_port_back = [bm_work.verts.new((xi, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_bz_out, flip_normal=flip_dir)
                _bridge_uv_rings(r_bz_out, r_bz_in, flip_normal=flip_dir)
                _bridge_uv_rings(r_bz_in, r_port_step, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_step, r_port_back, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_back, bay_inner, flip_normal=flip_dir)
            else:
                r_port_front = [bm_work.verts.new((xo, u, v)) for u, v in proj_inner_uv]
                r_port_back = [bm_work.verts.new((xi, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_port_front, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_front, r_port_back, flip_normal=flip_dir)
                _bridge_uv_rings(r_port_back, bay_inner, flip_normal=flip_dir)
        else:
            depth = p_info["depth"]
            lip = p_info["lip_chamfer"]
            lip_in = float(lip[0]) if lip else 0.0
            lip_d = min(depth * 0.45, float(lip[1])) if lip else 0.0
            if lip_in > 1e-5 and lip_d > 1e-5:
                lip_poly = qf.offset_closed_poly_2d(poly, lip_in)
                proj_lip_uv = [_ray_intersect_closed_poly_2d(centroid, pt, lip_poly) for pt in bay_uv]
                r_lip = [bm_work.verts.new((xo, u, v)) for u, v in proj_lip_uv]
                r_top = [bm_work.verts.new((xo - sgn * lip_d, u, v)) for u, v in proj_inner_uv]
                r_floor = [bm_work.verts.new((xo - sgn * depth, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_lip, flip_normal=flip_dir)
                _bridge_uv_rings(r_lip, r_top, flip_normal=flip_dir)
                _bridge_uv_rings(r_top, r_floor, flip_normal=flip_dir)
            else:
                r_top = [bm_work.verts.new((xo, u, v)) for u, v in proj_inner_uv]
                r_floor = [bm_work.verts.new((xo - sgn * depth, u, v)) for u, v in proj_inner_uv]
                _bridge_uv_rings(bay_outer, r_top, flip_normal=flip_dir)
                _bridge_uv_rings(r_top, r_floor, flip_normal=flip_dir)
            _strip_cap_quads(bm_work, r_floor, flip=flip_dir)

    if use_scratch:
        bmesh.ops.remove_doubles(bm_work, verts=bm_work.verts, dist=1e-5)
        bmesh.ops.recalc_face_normals(bm_work, faces=bm_work.faces)
        qf.dissolve_redundant_coplanar_loops(
            bm_work,
            preserve_bay_boundaries=preserve_bay_loops,
            max_quad_aspect=max_q_asp,
        )
        _append_bmesh_into(bm, bm_work)

    if return_grid_axes:
        out_vs = [vs[0], vs[-1]] if (outer_ends_v_collapsed and (collapse_blank_inner_z or inner_ends_v_collapsed)) else list(vs)
        return (list(us), out_vs)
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
    local_loop_termination: bool = True,
    dissolve_flat_loops: bool = True,
    preserve_bay_loops: bool = True,
    max_quad_aspect: float = 8.0,
    seal_front_bulkhead: bool = False,
    seal_rear_bulkhead: bool = False,
    front_bore_r: float = 0.0,
) -> tuple[list[float], list[float]]:
    """Build ONE monolithic, watertight, pure-quad sculpted continuous chamfered billet shell along +Y
    with REAL integrated CNC milled side pockets, recessed chevrons, and stepped-bezel through-cutouts!

    Upgraded v2.5 capabilities:
    - `local_loop_termination=True`: Only coarse bay bounds enter the global shell Y grid — chevron
      groove ticks and pocket corner guides NEVER bleed across bevels, crown roof, or opposite flanks!
    - `dissolve_flat_loops=True`: Collapses remaining redundant coplanar loops on crown, bevels, and
      flat walls with rollback-safe quality guards (`quadflow.dissolve_redundant_coplanar_loops`).
    - `seal_front_bulkhead` / `seal_rear_bulkhead` + `front_bore_r`: Integrally welds monolithic solid
      front/rear receiver bulkheads (optionally pierced by a smooth circular barrel bore `front_bore_r`)
      directly into the 1-island shell so zero hollow end-cavities remain open front-to-back!
    """
    _, bmesh, _ = _require_blender()
    qf = _import_quadflow()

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

    crown[-1] = (hw, z_hi)
    skirt[0] = (hw, z_lo)
    if abs(skirt[-1][0] - xi) > 1e-6:
        skirt.append((xi, skirt[-1][1]))
    z_skirt_bot = skirt[-1][1]

    # Collect coarse bay bounds (or full legacy ticks when local_loop_termination=False)
    def _collect_pocket_axes(p_list: Sequence[dict[str, Any]]) -> tuple[list[float], list[float], list[tuple[float, float]]]:
        ru: list[float] = [y0, y1]
        rv: list[float] = [z_lo, z_hi]
        u_spans: list[tuple[float, float]] = []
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
                rv.extend([bv0, bv1])
                u_spans.append((bu0, bu1))
                if not local_loop_termination:
                    for yc in ycs:
                        for gu in (yc - hw_g - lc_c, yc - hw_g + lc_c, yc + hw_g - lc_c, yc + hw_g + lc_c):
                            if bu0 + 0.0003 < gu < bu1 - 0.0003:
                                ru.append(gu)
                    for gv in (zb - lc_c, zb + lc_c * 0.5, zk, zt - lc_c * 0.5, zt + lc_c):
                        if z_lo <= gv <= z_hi:
                            rv.append(gv)
            else:
                _poly, (_cu, _cv), (p_u0, p_u1, p_v0, p_v1) = _pocket_contour_2d(spec)
                bezel = spec.get("bezel_step")
                exp_m = float(bezel[0]) if bezel else 0.0
                lip_cfg = spec.get("lip_chamfer", (0.00035, 0.00035))
                lip_in = float(lip_cfg[0]) if (not bool(spec.get("through", False)) and lip_cfg) else 0.0
                eff_exp = max(exp_m, lip_in)
                eff_u0, eff_u1 = p_u0 - eff_exp, p_u1 + eff_exp
                eff_v0, eff_v1 = p_v0 - eff_exp, p_v1 + eff_exp
                margin = float(spec.get("bay_margin", 0.0014))
                bay = spec.get("bay")
                if bay is not None:
                    bu0, bu1, bv0, bv1 = [float(v) for v in bay]
                else:
                    bu0, bu1 = max(y0, eff_u0 - margin), min(y1, eff_u1 + margin)
                    bv0, bv1 = max(z_lo, eff_v0 - margin), min(z_hi, eff_v1 + margin)
                bu0, bu1 = max(y0, min(bu0, eff_u0 - 0.0004)), min(y1, max(bu1, eff_u1 + 0.0004))
                bv0, bv1 = max(z_lo, min(bv0, eff_v0 - 0.0004)), min(z_hi, max(bv1, eff_v1 + 0.0004))
                ru.extend([bu0, bu1])
                rv.extend([bv0, bv1])
                u_spans.append((bu0, bu1))
                if not local_loop_termination:
                    rh = max(0.0008, min(float(spec.get("radius", min(p_u1 - p_u0, p_v1 - p_v0) * 0.25)), 0.42 * (p_u1 - p_u0), 0.42 * (p_v1 - p_v0)))
                    for gu in (eff_u0 + 0.35 * rh, eff_u0 + rh, 0.5 * (eff_u0 + eff_u1), eff_u1 - rh, eff_u1 - 0.35 * rh):
                        if y0 <= gu <= y1:
                            ru.append(gu)
                    for gv in (eff_v0 + 0.35 * rh, eff_v0 + rh, 0.5 * (eff_v0 + eff_v1), eff_v1 - rh, eff_v1 - 0.35 * rh):
                        if z_lo <= gv <= z_hi:
                            rv.append(gv)
        return ru, rv, u_spans

    ru_l, rv_l, spans_l = _collect_pocket_axes(left_pockets)
    ru_r, rv_r, spans_r = _collect_pocket_axes(right_pockets)
    all_u_spans = spans_l + spans_r
    min_pocket_u = min((a for a, _ in all_u_spans), default=0.5 * (y0 + y1))
    max_pocket_u = max((b for _, b in all_u_spans), default=0.5 * (y0 + y1))

    # Bulkhead inner station placement (strictly clear of pocket bays!)
    y_bh_r = y0
    if seal_rear_bulkhead:
        rear_clear = max(0.0014, min_pocket_u - y0)
        bh_r = min(0.0040, max(0.0012, 0.45 * rear_clear))
        y_bh_r = y0 + bh_r

    y_bh_f = y1
    if seal_front_bulkhead:
        front_clear = max(0.0014, y1 - max_pocket_u)
        bh_f = min(0.0040, max(0.0012, 0.45 * front_clear))
        y_bh_f = y1 - bh_f

    ch_f = max(0.0, min(float(front_parting_chamfer), (y1 - y0) * 0.05))
    u_all_extra = (
        list(u_extra)
        + ru_l
        + ru_r
        + ([y1 - ch_f] if ch_f > 1e-5 else [])
        + ([y_bh_r] if seal_rear_bulkhead else [])
        + ([y_bh_f] if seal_front_bulkhead else [])
    )
    # Keep left and right vertical pocket ticks decoupled when local_loop_termination=True!
    v_l_extra = list(v_extra) + rv_l if local_loop_termination else (list(v_extra) + rv_l + rv_r)
    v_r_extra = list(v_extra) + rv_r if local_loop_termination else (list(v_extra) + rv_l + rv_r)

    bm_s = bmesh.new()
    inner_u_b = (y_bh_r, y_bh_f) if (seal_rear_bulkhead or seal_front_bulkhead) else None

    # Check if side-wall pockets should preserve full-height structural bay-boundary Y-loops on the
    # outer shell (`preserve_bay_loops=True`, Image 3 blue lines!) instead of crushing bays across
    # thin `1.6–2.4 mm` margins into `[y0, y1]`!
    max_q_asp = max(2.0, float(max_quad_aspect))

    def _merge_u_ticks(vals: Sequence[float], tol: float = 0.00045) -> list[float]:
        s = sorted(float(x) for x in vals)
        if not s:
            return []
        out_u = [s[0]]
        for x in s[1:]:
            if x - out_u[-1] >= tol:
                out_u.append(x)
            elif abs(x - s[-1]) < 1e-7:
                out_u[-1] = x
        return out_u

    _all_p_v = [v for v in (rv_l + rv_r) if z_lo + 1e-5 < v < z_hi - 1e-5]
    _shell_u_extra = [float(u) for u in u_extra if y0 + 0.0005 < float(u) < y1 - 0.0005]
    _bay_u_ticks = [
        float(u)
        for u in (ru_l + ru_r)
        if y0 + 0.0005 < float(u) < y1 - 0.0005
    ]

    if preserve_bay_loops and local_loop_termination:
        # Snap thin pocket outer vertical margins (`bay_w / margin > max_quad_aspect`) cleanly to
        # `(z_lo, z_hi)` so both walls meet `us_outer_shell` at full bay height (ZERO `1.6 mm` ribbons!)
        def _snap_thin_pocket_margins(p_list: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
            out_p: list[dict[str, Any]] = []
            for spec in p_list:
                sp = dict(spec)
                bay = sp.get("bay")
                if bay is not None:
                    bu0_s, bu1_s, bv0_s, bv1_s = (float(bay[0]), float(bay[1]), float(bay[2]), float(bay[3]))
                    bw_s = max(1e-6, bu1_s - bu0_s)
                    # Check both outer margin aspect AND tight inner pocket-to-bay clearance (< 1.5 mm)
                    if sp.get("kind") == "chevron_band":
                        lc_s = float(sp.get("lip_chamfer", 0.00035))
                        p_v0_s = float(sp["z_bot"]) - lc_s
                        p_v1_s = float(sp["z_top"]) + lc_s
                    else:
                        p_v0_s = float(sp.get("v0", bv0_s + 0.002))
                        p_v1_s = float(sp.get("v1", bv1_s - 0.002))
                    if bv0_s > z_lo + 1e-5 and ((bw_s / max(1e-6, bv0_s - z_lo)) > max_q_asp or (p_v0_s - bv0_s) < 0.0015):
                        bv0_s = z_lo
                    if bv1_s < z_hi - 1e-5 and ((bw_s / max(1e-6, z_hi - bv1_s)) > max_q_asp or (bv1_s - p_v1_s) < 0.0015):
                        bv1_s = z_hi
                    sp["bay"] = (bu0_s, bu1_s, bv0_s, bv1_s)
                out_p.append(sp)
            return out_p

        right_pockets_eff = _snap_thin_pocket_margins(right_pockets)
        left_pockets_eff = _snap_thin_pocket_margins(left_pockets)

        # Promote intermediate U-subdivisions for wide thin-clearance pocket bays onto `us_outer_shell`
        # so EVERY pocket side transition is <= 3:1 (1 clean row, ZERO 0.5 mm needle cascades or val>=8 corners!)
        _wide_bay_sub_u: list[float] = []
        for sp in list(right_pockets_eff) + list(left_pockets_eff):
            bay = sp.get("bay")
            if bay is None:
                continue
            bu0_s, bu1_s, bv0_s, bv1_s = (float(bay[0]), float(bay[1]), float(bay[2]), float(bay[3]))
            bw_s = bu1_s - bu0_s
            if bw_s < 0.004:
                continue
            if sp.get("kind") == "chevron_band":
                lc_s = float(sp.get("lip_chamfer", 0.00035))
                h_clr = min(max(0.0010, (float(sp["z_bot"]) - lc_s) - bv0_s), max(0.0010, bv1_s - (float(sp["z_top"]) + lc_s)))
                n_deg = max(3, min(8, len(sp.get("y_centers", ())) * 2))
            else:
                poly_s, _, (_pu0, _pu1, _pv0, _pv1) = _pocket_contour_2d(sp)
                bz_s = sp.get("bezel_step")
                lp_s = sp.get("lip_chamfer", (0.00035, 0.00035))
                exp_s = max(float(bz_s[0]) if bz_s else 0.0, float(lp_s[0]) if (not bool(sp.get("through", False)) and lp_s) else 0.0)
                h_clr = min(max(0.0010, (_pv0 - exp_s) - bv0_s), max(0.0010, bv1_s - (_pv1 + exp_s)))
                n_deg = max(2, int(math.ceil(max(2, round(len(poly_s) / 4.0)) / 3.0)))
            n_asp = int(math.ceil(bw_s / max(0.001, 3.6 * h_clr))) if (bw_s / h_clr) > 4.0 else 1
            n_sub = min(10, max(n_asp, n_deg))
            if n_sub > 1:
                for si_u in range(1, n_sub):
                    cand_u = bu0_s + bw_s * (si_u / float(n_sub))
                    if y0 + 0.0006 < cand_u < y1 - 0.0006:
                        _wide_bay_sub_u.append(cand_u)

        # Drop any `_wide_bay_sub_u` tick sitting too close (< 4.5 mm) to an existing structural bay
        # boundary so cross-flank sub-ticks NEVER create 1–2 mm vertical sliver ribbons across inner crown/walls!
        _struct_u = _merge_u_ticks(
            [y0, y1] + _shell_u_extra + _bay_u_ticks + ([y1 - ch_f] if ch_f > 1e-5 else []),
            tol=0.0008,
        )
        _clean_sub_u: list[float] = []
        for su in sorted(_wide_bay_sub_u):
            if all(abs(su - tu) >= 0.0045 for tu in _struct_u) and all(abs(su - pu) >= 0.0045 for pu in _clean_sub_u):
                _clean_sub_u.append(su)
        # Promote structural bay-boundary Y-ticks + wide-bay subdivisions onto `us_outer_shell` (Image 3 blue lines!)
        # while decoupling internal bulkhead thickness rings (`y_bh_r`, `y_bh_f`) onto `us_inner_shell`!
        us_outer_shell = _merge_u_ticks(_struct_u + _clean_sub_u, tol=0.0008)
        us_inner_shell = (
            _merge_u_ticks(
                [y_bh_r, y_bh_f] + [u for u in us_outer_shell if y_bh_r + 0.0006 < u < y_bh_f - 0.0006],
                tol=0.0008,
            )
            if (seal_rear_bulkhead or seal_front_bulkhead)
            else list(us_outer_shell)
        )
        can_decouple_shell_u = True
        us_sk_in = _merge_u_ticks(us_outer_shell + us_inner_shell, tol=0.0006)
        # Share the exact promoted `us_outer_shell` bay ticks across both flanks so crown/skirt weld 1:1,
        # and do NOT re-inject unsnapped `rv_r`/`rv_l` into `v_r_extra`/`v_l_extra`!
        u_r_extra = list(us_outer_shell) + ([y_bh_r] if seal_rear_bulkhead else []) + ([y_bh_f] if seal_front_bulkhead else [])
        u_l_extra = list(us_outer_shell) + ([y_bh_r] if seal_rear_bulkhead else []) + ([y_bh_f] if seal_front_bulkhead else [])
        v_r_extra = list(v_extra)
        v_l_extra = list(v_extra)
    else:
        right_pockets_eff = list(right_pockets)
        left_pockets_eff = list(left_pockets)
        can_decouple_shell_u = (
            bool(local_loop_termination)
            and (len(_all_p_v) >= 2)
            and (min(_all_p_v) > z_lo + 0.0005)
            and (max(_all_p_v) < z_hi - 0.0005)
        )
        us_outer_shell = sorted(set([y0, y1] + _shell_u_extra + ([y1 - ch_f] if ch_f > 1e-5 else [])))
        us_inner_shell = (
            sorted(set([y_bh_r, y_bh_f] + [u for u in _shell_u_extra if y_bh_r + 0.0005 < u < y_bh_f - 0.0005]))
            if (seal_rear_bulkhead or seal_front_bulkhead)
            else list(us_outer_shell)
        )
        us_sk_in = sorted(set(us_outer_shell + us_inner_shell))
        u_r_extra = (
            list(u_extra) + ru_r + ([y1 - ch_f] if ch_f > 1e-5 else [])
            + ([y_bh_r] if seal_rear_bulkhead else []) + ([y_bh_f] if seal_front_bulkhead else [])
        ) if can_decouple_shell_u else u_all_extra
        u_l_extra = (
            list(u_extra) + ru_l + ([y1 - ch_f] if ch_f > 1e-5 else [])
            + ([y_bh_r] if seal_rear_bulkhead else []) + ([y_bh_f] if seal_front_bulkhead else [])
        ) if can_decouple_shell_u else u_all_extra

    ax_r = add_quad_milled_wall_yz(
        bm_s, (y0, y1), (z_lo, z_hi), +hw, +xi,
        pockets=right_pockets_eff,
        u_extra=u_r_extra,
        v_extra=v_r_extra,
        emit_perimeter_caps=(close_rear and not seal_rear_bulkhead, close_front and not seal_front_bulkhead, False, False),
        return_grid_axes=True,
        local_loop_termination=local_loop_termination,
        dissolve_flat_loops=False,
        preserve_bay_loops=preserve_bay_loops,
        max_quad_aspect=max_q_asp,
        _inner_u_bounds=inner_u_b,
        _outer_tb_u=(us_outer_shell if can_decouple_shell_u else None),
        _inner_tb_u=(us_inner_shell if can_decouple_shell_u else None),
    )
    ax_l = add_quad_milled_wall_yz(
        bm_s, (y0, y1), (z_lo, z_hi), -hw, -xi,
        pockets=left_pockets_eff,
        u_extra=u_l_extra,
        v_extra=v_l_extra,
        emit_perimeter_caps=(close_rear and not seal_rear_bulkhead, close_front and not seal_front_bulkhead, False, False),
        return_grid_axes=True,
        local_loop_termination=local_loop_termination,
        dissolve_flat_loops=False,
        preserve_bay_loops=preserve_bay_loops,
        max_quad_aspect=max_q_asp,
        _inner_u_bounds=inner_u_b,
        _outer_tb_u=(us_outer_shell if can_decouple_shell_u else None),
        _inner_tb_u=(us_inner_shell if can_decouple_shell_u else None),
    )
    us = us_outer_shell if can_decouple_shell_u else (ax_r[0] if ax_r else [y0, y1])
    vs_r = ax_r[1] if ax_r else [z_lo, z_hi]
    vs_l = ax_l[1] if ax_l else [z_lo, z_hi]
    vs = sorted(set(vs_r) | set(vs_l))

    def _idx_nearest(arr: Sequence[float], val: float) -> int:
        return min(range(len(arr)), key=lambda idx: abs(arr[idx] - val))

    # 2. Build continuous bilaterally symmetric Upper Crown outer shell welded 1:1 to (-hw, us[i], z_hi) .. (+hw, us[i], z_hi)
    crown_full: list[tuple[float, float]] = [(-x, z) for x, z in reversed(crown)] + list(crown)
    crown_clean: list[tuple[float, float]] = []
    for px, pz in crown_full:
        if not crown_clean or math.hypot(px - crown_clean[-1][0], pz - crown_clean[-1][1]) > 1e-6:
            crown_clean.append((px, pz))

    crown_rings: list[list[Any]] = [[bm_s.verts.new((px, yv, pz)) for px, pz in crown_clean] for yv in us]
    for r_a, r_b in zip(crown_rings[:-1], crown_rings[1:]):
        for k in range(len(r_a) - 1):
            bm_s.faces.new((r_a[k], r_b[k], r_b[k + 1], r_a[k + 1]))

    # 3. Inner ceiling bridging (-xi, yv, z_hi) -> (+xi, yv, z_hi) strictly across hollow cavity
    inner_rings: list[list[Any]] | None = None
    ic_clean: list[tuple[float, float]] = []
    ceil_l: list[Any] = []
    ceil_r: list[Any] = []
    if can_decouple_shell_u:
        us_cav = list(us_inner_shell)
    else:
        i_cav_start = _idx_nearest(us, y_bh_r) if seal_rear_bulkhead else 0
        i_cav_end = _idx_nearest(us, y_bh_f) if seal_front_bulkhead else (len(us) - 1)
        us_cav = us[i_cav_start : i_cav_end + 1]
    if inner_crown_xz is not None and len(inner_crown_xz) >= 2:
        ic_right = [(abs(float(x)), float(z)) for x, z in inner_crown_xz]
        ic_right[-1] = (xi, z_hi)
        ic_full: list[tuple[float, float]] = [(-x, z) for x, z in reversed(ic_right)] + list(ic_right)
        for px, pz in ic_full:
            if not ic_clean or math.hypot(px - ic_clean[-1][0], pz - ic_clean[-1][1]) > 1e-6:
                ic_clean.append((px, pz))
        inner_rings = [[bm_s.verts.new((px, yv, pz)) for px, pz in ic_clean] for yv in us_cav]
        for r_a, r_b in zip(inner_rings[:-1], inner_rings[1:]):
            for k in range(len(r_a) - 1):
                bm_s.faces.new((r_a[k + 1], r_b[k + 1], r_b[k], r_a[k]))
    if inner_rings is None:
        ic_clean = [(-xi, z_hi), (+xi, z_hi)]
        ceil_l = [bm_s.verts.new((-xi, yv, z_hi)) for yv in us_cav]
        ceil_r = [bm_s.verts.new((+xi, yv, z_hi)) for yv in us_cav]
        for i in range(len(us_cav) - 1):
            bm_s.faces.new((ceil_l[i], ceil_r[i], ceil_r[i + 1], ceil_l[i + 1]))

    # 4. Left & Right Lower Skirts:
    #    When `can_decouple_shell_u`, outer bevel segments run on `us_outer_shell` (0 intermediate Y-loops!),
    #    bottom hidden lip transitions cleanly onto `us_sk_in` ([y0, y_bh_r, y_bh_f, y1]), and inner return runs on `us_cav`!
    r_skirt_outer = list(skirt)  # (hw, z_lo) -> ... -> (xi, z_skirt_bot)
    has_skirt_return = abs(z_skirt_bot - z_lo) > 1e-6
    r_skirt_prof = list(r_skirt_outer) + ([(xi, z_lo)] if has_skirt_return else [])
    l_skirt_prof = [(-x, z) for x, z in r_skirt_prof]
    n_outer_sk_edges = len(r_skirt_outer) - 1

    if can_decouple_shell_u:
        # Outer visible bevel bands k = 0 .. n_outer_sk_edges - 2 strictly on `us` (`[y0, y1]`)
        r_sk_out_vs = [[bm_s.verts.new((px, yv, pz)) for px, pz in r_skirt_outer[:-1]] for yv in us]
        l_sk_out_vs = [[bm_s.verts.new((-px, yv, pz)) for px, pz in r_skirt_outer[:-1]] for yv in us]
        for i in range(len(us) - 1):
            for k in range(n_outer_sk_edges - 1):
                bm_s.faces.new((r_sk_out_vs[i][k], r_sk_out_vs[i + 1][k], r_sk_out_vs[i + 1][k + 1], r_sk_out_vs[i][k + 1]))
                bm_s.faces.new((l_sk_out_vs[i][k + 1], l_sk_out_vs[i + 1][k + 1], l_sk_out_vs[i + 1][k], l_sk_out_vs[i][k]))
        # Bottom-most underside skirt band: match `us` 1:1 on `r_sk_bot_in`/`l_sk_bot_in` so the 3 mm
        # lower skirt bevel is 100% pure 90-deg orthogonal quads (ZERO 4.8-deg cascade slivers!),
        # stepping to `us_cav` only on the inner cavity return when bulkheads are inset!
        r_sk_bot_in = [bm_s.verts.new((+xi, yv, z_skirt_bot)) for yv in us_sk_in]
        l_sk_bot_in = [bm_s.verts.new((-xi, yv, z_skirt_bot)) for yv in us_sk_in]
        r_sk_penult = [r_sk_out_vs[i][-1] for i in range(len(us))]
        l_sk_penult = [l_sk_out_vs[i][-1] for i in range(len(us))]
        # Pair every outer `us[i]` cleanly with its exact or nearest `us_sk_in` index (diff <= 2 bulkhead ticks!)
        if len(us_sk_in) == len(us):
            for i in range(len(us) - 1):
                bm_s.faces.new((r_sk_penult[i], r_sk_penult[i + 1], r_sk_bot_in[i + 1], r_sk_bot_in[i]))
                bm_s.faces.new((l_sk_bot_in[i], l_sk_bot_in[i + 1], l_sk_penult[i + 1], l_sk_penult[i]))
        else:
            sk_map = [_idx_nearest(us_sk_in, yv) for yv in us]
            for i in range(len(us) - 1):
                ia_s, ib_s = sk_map[i], sk_map[i + 1]
                if ib_s == ia_s + 1:
                    bm_s.faces.new((r_sk_penult[i], r_sk_penult[i + 1], r_sk_bot_in[ib_s], r_sk_bot_in[ia_s]))
                    bm_s.faces.new((l_sk_bot_in[ia_s], l_sk_bot_in[ib_s], l_sk_penult[i + 1], l_sk_penult[i]))
                elif ib_s > ia_s + 1:
                    qf.emit_local_density_transition(
                        bm_s, r_sk_bot_in[ia_s : ib_s + 1], [r_sk_penult[i], r_sk_penult[i + 1]],
                        pure_quad=True, flip=True,
                    )
                    qf.emit_local_density_transition(
                        bm_s, l_sk_bot_in[ia_s : ib_s + 1], [l_sk_penult[i], l_sk_penult[i + 1]],
                        pure_quad=True, flip=False,
                    )
        # Bulkhead solid soffits (outside cavity) + inner skirt return (strictly along `us_cav`)
        i_sk_start = _idx_nearest(us_sk_in, y_bh_r) if seal_rear_bulkhead else 0
        i_sk_end = _idx_nearest(us_sk_in, y_bh_f) if seal_front_bulkhead else (len(us_sk_in) - 1)
        for i in range(len(us_sk_in) - 1):
            if not (i_sk_start <= i < i_sk_end):
                bm_s.faces.new((l_sk_bot_in[i], l_sk_bot_in[i + 1], r_sk_bot_in[i + 1], r_sk_bot_in[i]))
        if has_skirt_return:
            r_sk_top_in = [bm_s.verts.new((+xi, yv, z_lo)) for yv in us_cav]
            l_sk_top_in = [bm_s.verts.new((-xi, yv, z_lo)) for yv in us_cav]
            r_sk_bot_cav = r_sk_bot_in[i_sk_start : i_sk_end + 1]
            l_sk_bot_cav = l_sk_bot_in[i_sk_start : i_sk_end + 1]
            for i in range(len(us_cav) - 1):
                bm_s.faces.new((r_sk_bot_cav[i], r_sk_bot_cav[i + 1], r_sk_top_in[i + 1], r_sk_top_in[i]))
                bm_s.faces.new((l_sk_top_in[i], l_sk_top_in[i + 1], l_sk_bot_cav[i + 1], l_sk_bot_cav[i]))
        # Build r_sk_rings/l_sk_rings end references for legacy hollow cap_rear/cap_front paths
        r_sk_rings = [
            r_sk_out_vs[0] + [r_sk_bot_in[0]] + ([bm_s.verts.new((+xi, y0, z_lo))] if (has_skirt_return and not seal_rear_bulkhead) else []),
            r_sk_out_vs[-1] + [r_sk_bot_in[-1]] + ([bm_s.verts.new((+xi, y1, z_lo))] if (has_skirt_return and not seal_front_bulkhead) else []),
        ]
        l_sk_rings = [
            l_sk_out_vs[0] + [l_sk_bot_in[0]] + ([bm_s.verts.new((-xi, y0, z_lo))] if (has_skirt_return and not seal_rear_bulkhead) else []),
            l_sk_out_vs[-1] + [l_sk_bot_in[-1]] + ([bm_s.verts.new((-xi, y1, z_lo))] if (has_skirt_return and not seal_front_bulkhead) else []),
        ]
    else:
        i_cav_start = _idx_nearest(us, y_bh_r) if seal_rear_bulkhead else 0
        i_cav_end = _idx_nearest(us, y_bh_f) if seal_front_bulkhead else (len(us) - 1)
        r_sk_rings = [[bm_s.verts.new((px, yv, pz)) for px, pz in r_skirt_prof] for yv in us]
        l_sk_rings = [[bm_s.verts.new((px, yv, pz)) for px, pz in l_skirt_prof] for yv in us]
        for i in range(len(us) - 1):
            in_cavity = (i_cav_start <= i < i_cav_end)
            k_max = (len(r_skirt_prof) - 1) if in_cavity else n_outer_sk_edges
            for k in range(k_max):
                bm_s.faces.new((r_sk_rings[i][k], r_sk_rings[i + 1][k], r_sk_rings[i + 1][k + 1], r_sk_rings[i][k + 1]))
                bm_s.faces.new((l_sk_rings[i][k + 1], l_sk_rings[i + 1][k + 1], l_sk_rings[i + 1][k], l_sk_rings[i][k]))
            if not in_cavity:
                v_lb0 = l_sk_rings[i][n_outer_sk_edges]
                v_lb1 = l_sk_rings[i + 1][n_outer_sk_edges]
                v_rb0 = r_sk_rings[i][n_outer_sk_edges]
                v_rb1 = r_sk_rings[i + 1][n_outer_sk_edges]
                bm_s.faces.new((v_lb0, v_lb1, v_rb1, v_rb0))

    # 5. Watertight end caps — either hollow wall-rim caps OR monolithic sealed bulkheads (+ optional circular bore)!
    def _cap_arch_end(c_ring: list[Any], v_ceil_l: Any, v_ceil_r: Any, flip: bool) -> None:
        nc = len(c_ring)

        def _emit(vs_l_: list[Any]) -> None:
            if len(set(vs_l_)) < 3:
                return
            try:
                bm_s.faces.new(list(reversed(vs_l_)) if flip else vs_l_)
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
                vs_c = [c_ring[k], c_ring[k + 1], i_ring[k + 1], i_ring[k]]
                if flip:
                    vs_c.reverse()
                try:
                    bm_s.faces.new(vs_c)
                except ValueError:
                    pass
        else:
            loop = list(c_ring) + list(reversed(i_ring))
            if flip:
                loop.reverse()
            try:
                f_h = bm_s.faces.new(loop)
                bmesh.ops.triangulate(bm_s, faces=[f_h], quad_method="BEAUTY", ngon_method="BEAUTY")
            except ValueError:
                pass

    def _cap_skirt_end(sk_ring: list[Any], flip: bool) -> None:
        _strip_cap_quads(bm_s, list(sk_ring), flip=flip)

    def _dedup_xz_pts(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for x, z in pts:
            if not out or math.hypot(x - out[-1][0], z - out[-1][1]) > 1e-6:
                out.append((x, z))
        if len(out) >= 2 and math.hypot(out[0][0] - out[-1][0], out[0][1] - out[-1][1]) <= 1e-6:
            out.pop()
        return out

    def _build_outer_bulkhead_loop_xz() -> list[tuple[float, float]]:
        # Strictly CCW in (x, z): (-xi, z_skirt_bot) -> (+xi, z_skirt_bot) -> R skirt -> R wall -> crown -> L wall -> L skirt
        pts: list[tuple[float, float]] = []
        for x, z in reversed(r_skirt_outer):
            pts.append((x, z))
        for zv in vs_r[1:]:
            pts.append((+hw, zv))
        for x, z in reversed(crown_clean):
            pts.append((x, z))
        for zv in reversed(vs_l[:-1]):
            pts.append((-hw, zv))
        for x, z in r_skirt_outer[1:]:
            pts.append((-x, z))
        return _dedup_xz_pts(pts)

    def _build_inner_bulkhead_loop_xz() -> list[tuple[float, float]]:
        # Strictly CCW in (x, z) matching inner cavity perimeter (respecting blank-inner Z collapse!)
        r_has_thru = any(bool(p.get("through", False)) for p in right_pockets)
        l_has_thru = any(bool(p.get("through", False)) for p in left_pockets)
        blank_in_zs = (
            [z_lo, z_lo + (z_hi - z_lo) / 3.0, z_lo + 2.0 * (z_hi - z_lo) / 3.0, z_hi]
            if (z_hi - z_lo) > 0.025
            else [z_lo, z_hi]
        )
        use_r_vs = vs_r if (r_has_thru or not local_loop_termination or (close_rear and not seal_rear_bulkhead) or (close_front and not seal_front_bulkhead)) else blank_in_zs
        use_l_vs = vs_l if (l_has_thru or not local_loop_termination or (close_rear and not seal_rear_bulkhead) or (close_front and not seal_front_bulkhead)) else blank_in_zs
        pts: list[tuple[float, float]] = [(-xi, z_skirt_bot), (+xi, z_skirt_bot)]
        for zv in use_r_vs:
            pts.append((+xi, zv))
        for x, z in reversed(ic_clean):
            pts.append((x, z))
        for zv in reversed(use_l_vs):
            pts.append((-xi, zv))
        return _dedup_xz_pts(pts)

    def _emit_solid_bulkhead_cap(loop_xz: list[tuple[float, float]], y_val: float, *, face_plus_y: bool) -> None:
        """Clean planar bulkhead cap handling both convex and slightly notched lower-skirt loops (0 folded ZF!)."""
        ring_vs = [bm_s.verts.new((x, y_val, z)) for x, z in loop_xz]
        n_lp = len(loop_xz)
        # Check if left/right chains are strictly monotonic in Z; if a lower skirt rises inward (e.g. +1.4 mm
        # B2B-free clearance lip), triangulate + join_triangles cleanly so bottom quads NEVER fold back over themselves!
        i_br = next((i for i in range(n_lp) if loop_xz[(i - 1) % n_lp][0] < -1e-6 and loop_xz[i][0] > 1e-6), None)
        i_tl = next((i for i in range(n_lp) if loop_xz[(i - 1) % n_lp][0] > 1e-6 and loop_xz[i][0] < -1e-6), None)
        if i_br is not None and i_tl is not None and all(abs(x) > 1e-6 for x, _ in loop_xz):
            i_bl = (i_br - 1) % n_lp
            i_tr = (i_tl - 1) % n_lp
            r_chain = _extract_cyclic_chain(ring_vs, i_br, i_tr)
            l_chain = list(reversed(_extract_cyclic_chain(ring_vs, i_tl, i_bl)))
            r_mono = all(r_chain[k + 1].co.z >= r_chain[k].co.z - 1e-6 for k in range(len(r_chain) - 1))
            l_mono = all(l_chain[k + 1].co.z >= l_chain[k].co.z - 1e-6 for k in range(len(l_chain) - 1))
            if r_mono and l_mono:
                # Peel Z-matched symmetric top & bottom quads first so unequal left/right middle
                # chains NEVER skew a horizontal crown/floor trapezoid into an <15-deg diagonal tri!
                lc_rem = list(l_chain)
                rc_rem = list(r_chain)
                while len(lc_rem) >= 2 and len(rc_rem) >= 2 and abs(lc_rem[1].co.z - rc_rem[1].co.z) <= 1e-4:
                    q = [lc_rem[0], rc_rem[0], rc_rem[1], lc_rem[1]]
                    bm_s.faces.new(list(reversed(q)) if face_plus_y else q)
                    lc_rem.pop(0)
                    rc_rem.pop(0)
                while len(lc_rem) >= 2 and len(rc_rem) >= 2 and abs(lc_rem[-2].co.z - rc_rem[-2].co.z) <= 1e-4:
                    q = [lc_rem[-2], rc_rem[-2], rc_rem[-1], lc_rem[-1]]
                    bm_s.faces.new(list(reversed(q)) if face_plus_y else q)
                    lc_rem.pop()
                    rc_rem.pop()
                if len(lc_rem) >= 2 and len(rc_rem) >= 2:
                    if len(lc_rem) == len(rc_rem):
                        for k in range(len(rc_rem) - 1):
                            q = [lc_rem[k], rc_rem[k], rc_rem[k + 1], lc_rem[k + 1]]
                            bm_s.faces.new(list(reversed(q)) if face_plus_y else q)
                    elif len(lc_rem) >= len(rc_rem):
                        qf.emit_local_density_transition(bm_s, lc_rem, rc_rem, pure_quad=False, flip=(not face_plus_y))
                    else:
                        qf.emit_local_density_transition(bm_s, rc_rem, lc_rem, pure_quad=False, flip=face_plus_y)
                return
            # Slightly notched lower skirt (`r_chain[1].z < r_chain[0].z` & `l_chain[1].z < l_chain[0].z`):
            # cap the 2 outer corner ears cleanly (2 fat triangles!) & quad-strip the entire monotonic core above!
            if (
                len(r_chain) >= 3
                and len(l_chain) >= 3
                and all(r_chain[k + 1].co.z >= r_chain[k].co.z - 1e-6 for k in range(1, len(r_chain) - 1))
                and all(l_chain[k + 1].co.z >= l_chain[k].co.z - 1e-6 for k in range(1, len(l_chain) - 1))
            ):
                # 2 corner ear triangles: (r0, r1, r2) and (l0, l2, l1) — strictly positive, angle >= 25 deg, 0 fold!
                e_r = [r_chain[0], r_chain[1], r_chain[2]]
                e_l = [l_chain[0], l_chain[2], l_chain[1]]
                bm_s.faces.new(list(reversed(e_r)) if face_plus_y else e_r)
                bm_s.faces.new(list(reversed(e_l)) if face_plus_y else e_l)
                r_sub = [r_chain[0]] + r_chain[2:]
                l_sub = [l_chain[0]] + l_chain[2:]
                if len(r_sub) == len(l_sub):
                    for k in range(len(r_sub) - 1):
                        q = [l_sub[k], r_sub[k], r_sub[k + 1], l_sub[k + 1]]
                        bm_s.faces.new(list(reversed(q)) if face_plus_y else q)
                    return
                qf.emit_local_density_transition(bm_s, l_sub, r_sub, pure_quad=True, flip=(not face_plus_y))
                return
        # Non-monotonic / concave skirt notch: exact planar BEAUTY triangulation + coplanar quad join (0 folded faces!)
        bm_cap = bmesh.new()
        try:
            ordered_vs = list(reversed(ring_vs)) if face_plus_y else list(ring_vs)
            tvs = [bm_cap.verts.new(v.co.copy()) for v in ordered_vs]
            omap = {tv: ov for tv, ov in zip(tvs, ordered_vs)}
            f_ng = bm_cap.faces.new(tvs)
            bm_cap.normal_update()
            bmesh.ops.triangulate(bm_cap, faces=[f_ng], quad_method="BEAUTY", ngon_method="BEAUTY")
            bmesh.ops.join_triangles(
                bm_cap,
                faces=list(bm_cap.faces),
                cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
                angle_face_threshold=math.radians(1.0), angle_shape_threshold=math.radians(95.0),
            )
            for tf in bm_cap.faces:
                bm_s.faces.new([omap[tv] for tv in tf.verts])
        finally:
            bm_cap.free()

    def _emit_bored_bulkhead_cap(
        loop_xz: list[tuple[float, float]],
        y_outer: float,
        y_bore: float,
        bore_xz: list[tuple[float, float]],
        *,
        face_plus_y: bool,
        recess_chamfer_m: float = 0.0,
    ) -> list[Any]:
        """Bridge CCW bulkhead loop cleanly to circular `bore_xz` via optional 45-deg CNC mating chamfer,
        concentric 2:1 bore collar (`minA >= 34 deg`), and globally optimal minimax-angle radial DP
        (prefers clean radial quads, caps notched lower cheek ears cleanly -> ZERO <15-deg slivers!).
        """
        ring_vs = [bm_s.verts.new((x, y_outer, z)) for x, z in loop_xz]
        bore_vs = [bm_s.verts.new((x, y_bore, z)) for x, z in bore_xz]
        n_o = len(loop_xz)
        n_b = len(bore_xz)
        if n_o < 3 or n_b < 3:
            return bore_vs

        def _emit_cap_f(vs_ccw_xz: list[Any]) -> None:
            if len(set(vs_ccw_xz)) < 3:
                return
            try:
                bm_s.faces.new(list(reversed(vs_ccw_xz)) if face_plus_y else vs_ccw_xz)
            except ValueError:
                pass

        # Optional 45-deg machined inward mating chamfer (`y_outer -> y_face`) keeping the ENTIRE outer
        # perimeter flush at `y_outer` (`0.0000 mm` daylight seal!) while recessing the full flat bulkhead
        # interior cleanly behind `y_outer` (`0` wedge gaps, `0` B2B warnings!).
        o_pts = list(loop_xz)
        o_vs = list(ring_vs)
        rc_ch = max(0.0, float(recess_chamfer_m))
        cx_b = sum(p[0] for p in bore_xz) / float(n_b)
        cz_b = sum(p[1] for p in bore_xz) / float(n_b)
        r_b_est = sum(math.hypot(p[0] - cx_b, p[1] - cz_b) for p in bore_xz) / float(n_b)
        if rc_ch > 1e-5:
            cham_pts = qf.offset_closed_poly_2d(loop_xz, -rc_ch, miter_limit=2.0)
            if (
                len(cham_pts) == n_o
                and all(math.hypot(px - cx_b, pz - cz_b) >= r_b_est + 0.0012 for px, pz in cham_pts)
            ):
                y_face = y_outer - rc_ch if face_plus_y else y_outer + rc_ch
                cham_vs = [bm_s.verts.new((px, y_face, pz)) for px, pz in cham_pts]
                for k_c in range(n_o):
                    kn_c = (k_c + 1) % n_o
                    _emit_cap_f([cham_vs[k_c], ring_vs[k_c], ring_vs[kn_c], cham_vs[kn_c]])
                o_pts = list(cham_pts)
                o_vs = list(cham_vs)

        # Cap symmetric notched lower-skirt cheek ears first so the remaining annular ring `o_vs` is
        # strictly star-shaped convex around the bore (`0` concave starbursts!).
        if len(o_pts) >= 6:
            r_notch = (o_pts[1][1] < o_pts[0][1] - 1e-5) and (o_pts[1][1] < o_pts[2][1] - 1e-5)
            l_notch = (o_pts[-2][1] < o_pts[-1][1] - 1e-5) and (o_pts[-2][1] < o_pts[-3][1] - 1e-5)
            if r_notch and l_notch:
                _emit_cap_f([o_vs[0], o_vs[1], o_vs[2]])
                _emit_cap_f([o_vs[-3], o_vs[-2], o_vs[-1]])
                o_pts = [o_pts[0]] + o_pts[2:-2] + [o_pts[-1]]
                o_vs = [o_vs[0]] + o_vs[2:-2] + [o_vs[-1]]

        # Insert 1 concentric pure-quad holding collar around dense circular bores (`n_b >= 12` div by 4)
        # whenever annular clearance >= 2.2 mm:
        # - When `len(o_pts) >= 10` (sculpted multi-chamfer receiver crown), keep `m_mid = n_b` (1:1 concentric
        #   quad holding ring -> `m_b >= m_o` so ZERO inner verts pile 4+ outer tris into a val>=8 starburst!).
        # - When `len(o_pts) < 10` (simple 6-8 vert polygon), step `n_b -> n_b//2` in pure 4->2 quads!
        inner_pts = list(bore_xz)
        inner_vs = list(bore_vs)
        if n_b >= 12 and (n_b % 4 == 0):
            # Minimum distance from bore center to any segment of `o_pts`
            d_min_o = 1e9
            for k_e in range(len(o_pts)):
                ax, az = o_pts[k_e]
                bx, bz = o_pts[(k_e + 1) % len(o_pts)]
                ex, ez = bx - ax, bz - az
                el2 = ex * ex + ez * ez
                if el2 < 1e-16:
                    d_e = math.hypot(cx_b - ax, cz_b - az)
                else:
                    t_p = max(0.0, min(1.0, ((cx_b - ax) * ex + (cz_b - az) * ez) / el2))
                    d_e = math.hypot(cx_b - (ax + ex * t_p), cz_b - (az + ez * t_p))
                if d_e < d_min_o:
                    d_min_o = d_e
            max_o_edge = max(
                math.hypot(o_pts[(k_e + 1) % len(o_pts)][0] - o_pts[k_e][0], o_pts[(k_e + 1) % len(o_pts)][1] - o_pts[k_e][1])
                for k_e in range(len(o_pts))
            )
            if d_min_o - r_b_est >= 0.0022:
                # Always emit 1:1 `n_b`-vert pure-quad concentric holding collar around dense circular bores
                # (`0` inner triangles -> `max_val <= 6`, `0` val>=7 starbursts, `minA >= 22 deg` on BOTH outer & inner bulkheads!)
                r_mid = r_b_est + 0.295 * (d_min_o - r_b_est)
                mid_pts = []
                mid_vs = []
                for k_m in range(n_b):
                    bx_0, bz_0 = bore_xz[k_m]
                    ang_m = math.atan2(bz_0 - cz_b, bx_0 - cx_b)
                    mx, mz = cx_b + r_mid * math.cos(ang_m), cz_b + r_mid * math.sin(ang_m)
                    mid_pts.append((mx, mz))
                    mid_vs.append(bm_s.verts.new((mx, y_bore, mz)))
                for k_m in range(n_b):
                    kn_m = (k_m + 1) % n_b
                    _emit_cap_f([bore_vs[k_m], mid_vs[k_m], mid_vs[kn_m], bore_vs[kn_m]])
                inner_pts = mid_pts
                inner_vs = mid_vs

        m_o = len(o_vs)
        m_b = len(inner_vs)

        def _face_penalty(pts2: list[tuple[float, float]]) -> float:
            k_n = len(pts2)
            # Check strict CCW convexity in 2D XZ
            for k in range(k_n):
                ax, az = pts2[k]
                bx, bz = pts2[(k + 1) % k_n]
                cx, cz = pts2[(k + 2) % k_n]
                cr = (bx - ax) * (cz - bz) - (bz - az) * (cx - bx)
                if cr <= 1e-11:
                    return 1e9
            # Compute min interior angle (deg) and simple 2D OBB aspect ratio
            min_a = 180.0
            best_area = 1e18
            best_ar = 1e9
            for k in range(k_n):
                p0, p1, p2 = pts2[(k - 1) % k_n], pts2[k], pts2[(k + 1) % k_n]
                u0x, u0z = p0[0] - p1[0], p0[1] - p1[1]
                u1x, u1z = p2[0] - p1[0], p2[1] - p1[1]
                l0, l1 = math.hypot(u0x, u0z), math.hypot(u1x, u1z)
                if l0 < 1e-8 or l1 < 1e-8:
                    return 1e9
                ang = math.degrees(math.acos(max(-1.0, min(1.0, (u0x * u1x + u0z * u1z) / (l0 * l1)))))
                if ang < min_a:
                    min_a = ang
                ex, ez = p2[0] - p1[0], p2[1] - p1[1]
                el = l1
                tx, tz = ex / el, ez / el
                nx2, nz2 = -tz, tx
                us_p = [q[0] * tx + q[1] * tz for q in pts2]
                ws_p = [q[0] * nx2 + q[1] * nz2 for q in pts2]
                du, dw = max(us_p) - min(us_p), max(ws_p) - min(ws_p)
                if du * dw < best_area:
                    best_area = du * dw
                    best_ar = max(du, dw) / max(1e-12, min(du, dw))
            # Prefer quads (`k_n == 4`, min_a >= 24, AR <= 6), strictly penalize <22-deg quads / <17-deg tris / AR > 8
            pen = max(0.0, 50.0 - min_a) + max(0.0, best_ar - 2.5) * 4.0
            if k_n == 4:
                if min_a < 22.5:
                    pen += 1.0e5 + (22.5 - min_a) * 1000.0
                if best_ar > 8.5:
                    pen += (best_ar - 8.5) * 300.0
            else:
                pen += 3.5  # Mild preference for quads over triangles
                if min_a < 15.8:
                    pen += 1.0e5 + (15.8 - min_a) * 1000.0
                if best_ar > 7.8:
                    pen += (best_ar - 7.8) * 300.0
            return pen

        # Global cyclic DP over starting alignment `sh in range(m_o)` minimizing `(max_face_pen, total_pen)`!
        best_overall: tuple[float, float, list[list[Any]]] | None = None
        for sh in range(m_o):
            o_rot_v = o_vs[sh:] + o_vs[:sh]
            o_rot_p = o_pts[sh:] + o_pts[:sh]
            INF = (1e12, 1e12)
            dp: list[list[tuple[float, float]]] = [[INF] * (m_b + 1) for _ in range(m_o + 1)]
            par: list[list[tuple[int, int, int] | None]] = [[None] * (m_b + 1) for _ in range(m_o + 1)]
            dp[0][0] = (0.0, 0.0)
            for io in range(m_o + 1):
                for ib in range(m_b + 1):
                    cur_mx, cur_sm = dp[io][ib]
                    if cur_mx >= 1e11:
                        continue
                    # Move 0: Quad (io->io+1, ib->ib+1)
                    if io < m_o and ib < m_b:
                        p_q = _face_penalty([inner_pts[ib % m_b], o_rot_p[io % m_o], o_rot_p[(io + 1) % m_o], inner_pts[(ib + 1) % m_b]])
                        if p_q < 1e8:
                            cand = (max(cur_mx, p_q), cur_sm + p_q)
                            if cand < dp[io + 1][ib + 1]:
                                dp[io + 1][ib + 1] = cand
                                par[io + 1][ib + 1] = (io, ib, 0)
                    # Move 1: Tri advancing inner (ib->ib+1)
                    if ib < m_b:
                        p_t1 = _face_penalty([inner_pts[ib % m_b], o_rot_p[io % m_o], inner_pts[(ib + 1) % m_b]])
                        if p_t1 < 1e8:
                            cand = (max(cur_mx, p_t1), cur_sm + p_t1)
                            if cand < dp[io][ib + 1]:
                                dp[io][ib + 1] = cand
                                par[io][ib + 1] = (io, ib, 1)
                    # Move 2: Tri advancing outer (io->io+1)
                    if io < m_o:
                        p_t2 = _face_penalty([inner_pts[ib % m_b], o_rot_p[io % m_o], o_rot_p[(io + 1) % m_o]])
                        if p_t2 < 1e8:
                            cand = (max(cur_mx, p_t2), cur_sm + p_t2)
                            if cand < dp[io + 1][ib]:
                                dp[io + 1][ib] = cand
                                par[io + 1][ib] = (io, ib, 2)
            end_mx, end_sm = dp[m_o][m_b]
            if end_mx < 1e8 and (best_overall is None or (end_mx, end_sm) < (best_overall[0], best_overall[1])):
                faces_seq: list[list[Any]] = []
                ci, cb = m_o, m_b
                while ci > 0 or cb > 0:
                    step = par[ci][cb]
                    if step is None:
                        faces_seq = []
                        break
                    pi, pb, mv = step
                    if mv == 0:
                        faces_seq.append([inner_vs[pb % m_b], o_rot_v[pi % m_o], o_rot_v[(pi + 1) % m_o], inner_vs[(pb + 1) % m_b]])
                    elif mv == 1:
                        faces_seq.append([inner_vs[pb % m_b], o_rot_v[pi % m_o], inner_vs[(pb + 1) % m_b]])
                    else:
                        faces_seq.append([inner_vs[pb % m_b], o_rot_v[pi % m_o], o_rot_v[(pi + 1) % m_o]])
                    ci, cb = pi, pb
                if faces_seq:
                    best_overall = (end_mx, end_sm, faces_seq)

        if best_overall is not None:
            for f_vs in best_overall[2]:
                _emit_cap_f(f_vs)
            return bore_vs

        # Fallback (only for non-star-shaped custom polygons): 2-half planar BEAUTY triangulation
        ib_top = max(range(n_b), key=lambda i: (bore_xz[i][1], -abs(bore_xz[i][0])))
        ib_bot = min(range(n_b), key=lambda i: (bore_xz[i][1], abs(bore_xz[i][0])))
        bt_x, bt_z = bore_xz[ib_top]
        bb_x, bb_z = bore_xz[ib_bot]
        top_cands = [i for i in range(n_o) if loop_xz[i][1] > bt_z + 1e-4]
        bot_cands = [i for i in range(n_o) if loop_xz[i][1] < bb_z - 1e-4]
        io_top = min(top_cands, key=lambda i: (round(abs(loop_xz[i][0] - bt_x), 5), -loop_xz[i][0], -loop_xz[i][1])) if top_cands else max(range(n_o), key=lambda i: loop_xz[i][1])
        io_bot = min(bot_cands, key=lambda i: (round(abs(loop_xz[i][0] - bb_x), 5), -loop_xz[i][0], loop_xz[i][1])) if bot_cands else min(range(n_o), key=lambda i: loop_xz[i][1])
        if io_top == io_bot or ib_top == ib_bot:
            return bore_vs
        out_r = _extract_cyclic_chain(ring_vs, io_bot, io_top)
        bore_r = list(reversed(_extract_cyclic_chain(bore_vs, ib_bot, ib_top)))
        out_l = _extract_cyclic_chain(ring_vs, io_top, io_bot)
        bore_l = list(reversed(_extract_cyclic_chain(bore_vs, ib_top, ib_bot)))
        bm_h = bmesh.new()
        try:
            v_to_t: dict[Any, Any] = {}
            t_to_v: dict[Any, Any] = {}

            def _tv(v_orig: Any) -> Any:
                tv = v_to_t.get(v_orig)
                if tv is None:
                    tv = bm_h.verts.new((v_orig.co.x, y_outer, v_orig.co.z))
                    v_to_t[v_orig] = tv
                    t_to_v[tv] = v_orig
                return tv

            half_fs: list[Any] = []
            for poly_vs in (out_r + bore_r, out_l + bore_l):
                if len(poly_vs) >= 3:
                    ordered = list(reversed(poly_vs)) if face_plus_y else list(poly_vs)
                    try:
                        half_fs.append(bm_h.faces.new([_tv(v) for v in ordered]))
                    except ValueError:
                        pass
            if half_fs:
                bm_h.normal_update()
                bmesh.ops.triangulate(bm_h, faces=half_fs, quad_method="BEAUTY", ngon_method="BEAUTY")
                bmesh.ops.join_triangles(
                    bm_h, faces=list(bm_h.faces),
                    cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False, cmp_materials=False,
                    angle_face_threshold=math.radians(1.0), angle_shape_threshold=math.radians(135.0),
                )
                for tf in bm_h.faces:
                    vs_out = [t_to_v[tv] for tv in tf.verts]
                    if len(set(vs_out)) >= 3:
                        try:
                            bm_s.faces.new(vs_out)
                        except ValueError:
                            pass
        finally:
            bm_h.free()

        return bore_vs

    rc_front = max(0.0, float(recessed_front_cap_m))
    rc_rear = max(0.0, float(recessed_rear_cap_m))

    if seal_rear_bulkhead:
        _emit_solid_bulkhead_cap(_build_outer_bulkhead_loop_xz(), y0, face_plus_y=False)
        _emit_solid_bulkhead_cap(_build_inner_bulkhead_loop_xz(), y_bh_r, face_plus_y=True)
    elif close_rear:
        if inner_rings is not None:
            _cap_hollow_arch_end(crown_rings[0], inner_rings[0], flip=True)
        else:
            _cap_arch_end(crown_rings[0], ceil_l[0], ceil_r[0], flip=False)
        _cap_skirt_end(r_sk_rings[0], flip=False)
        _cap_skirt_end(l_sk_rings[0], flip=True)

    if seal_front_bulkhead:
        o_loop_f = _build_outer_bulkhead_loop_xz()
        i_loop_f = _build_inner_bulkhead_loop_xz()
        z_in_top = max(z for _, z in ic_clean)
        bore_r_req = float(front_bore_r)
        if bore_r_req > 1e-4:
            max_bore_r = min(xi - 0.0010, 0.44 * (z_in_top - z_skirt_bot))
            r_b = max(0.0010, min(bore_r_req, max_bore_r))
            z_b = max(z_skirt_bot + r_b + 0.0010, min(z_in_top - r_b - 0.0010, 0.0))
            n_bore = tier_segs(16)
            bore_xz = [
                (r_b * math.cos(2.0 * math.pi * k / float(n_bore)), z_b + r_b * math.sin(2.0 * math.pi * k / float(n_bore)))
                for k in range(n_bore)
            ]
            rc_ch = min(rc_front, 0.48 * max(0.0010, y1 - y_bh_f)) if rc_front > 1e-5 else 0.0
            y_bore_out = y1 - rc_ch
            b_out_vs = _emit_bored_bulkhead_cap(o_loop_f, y1, y_bore_out, bore_xz, face_plus_y=True, recess_chamfer_m=rc_ch)
            b_in_vs = _emit_bored_bulkhead_cap(i_loop_f, y_bh_f, y_bh_f, bore_xz, face_plus_y=False, recess_chamfer_m=0.0)
            # Cylindrical bore wall facing inward toward bore axis:
            # b_in -> b_out moves +Y; CCW bore tangent moves +theta -> (+theta) x (+Y) points INWARD toward axis!
            for k in range(n_bore):
                kn = (k + 1) % n_bore
                bm_s.faces.new((b_in_vs[k], b_in_vs[kn], b_out_vs[kn], b_out_vs[k]))
        else:
            _emit_solid_bulkhead_cap(o_loop_f, y1, face_plus_y=True)
            _emit_solid_bulkhead_cap(i_loop_f, y_bh_f, face_plus_y=False)
    elif close_front:
        if inner_rings is not None:
            _cap_hollow_arch_end(crown_rings[-1], inner_rings[-1], flip=False)
        else:
            _cap_arch_end(crown_rings[-1], ceil_l[-1], ceil_r[-1], flip=True)
        _cap_skirt_end(r_sk_rings[-1], flip=True)
        _cap_skirt_end(l_sk_rings[-1], flip=False)

    # 6. Weld all shared boundary vertices into ONE monolithic continuous watertight shell & prune unused verts!
    bmesh.ops.remove_doubles(bm_s, verts=bm_s.verts, dist=1e-5)
    loose_vs = [v for v in bm_s.verts if not v.link_faces]
    if loose_vs:
        bmesh.ops.delete(bm_s, geom=loose_vs, context="VERTS")

    # Optional zero-daylight recessed conical end-caps on hollow (non-bulkhead) ends
    if (not seal_front_bulkhead) and rc_front > 1e-5 and len(us) >= 2:
        max_safe_f = max(0.0, 0.45 * (us[-1] - us[-2]))
        rc_f = min(rc_front, max_safe_f)
        if rc_f > 1e-5:
            top_z_outer = crown[0][1]
            for v in bm_s.verts:
                if abs(v.co.y - y1) <= 1.5e-5:
                    is_inner_wall = abs(v.co.x) <= xi + 0.0004 and v.co.z <= z_hi + 0.0004
                    is_inner_arch = (inner_rings is not None) and (v.co.z < top_z_outer - 0.0015 and abs(v.co.x) <= xi + 0.0004)
                    if is_inner_wall or is_inner_arch:
                        v.co.y -= rc_f

    if (not seal_rear_bulkhead) and rc_rear > 1e-5 and len(us) >= 2:
        max_safe_r = max(0.0, 0.45 * (us[1] - us[0]))
        rc_r = min(rc_rear, max_safe_r)
        if rc_r > 1e-5:
            top_z_outer = crown[0][1]
            for v in bm_s.verts:
                if abs(v.co.y - y0) <= 1.5e-5:
                    is_inner_wall = abs(v.co.x) <= xi + 0.0004 and v.co.z <= z_hi + 0.0004
                    is_inner_arch = (inner_rings is not None) and (v.co.z < top_z_outer - 0.0015 and abs(v.co.x) <= xi + 0.0004)
                    if is_inner_wall or is_inner_arch:
                        v.co.y += rc_r

    bmesh.ops.recalc_face_normals(bm_s, faces=bm_s.faces)
    if dissolve_flat_loops:
        qf.dissolve_redundant_coplanar_loops(
            bm_s,
            preserve_bay_boundaries=preserve_bay_loops,
            max_quad_aspect=max_q_asp,
            max_passes=6,
        )
    _append_bmesh_into(bm, bm_s)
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

    def _build_axis_breaks(half_span: float, centers: Sequence[float], other_span: float) -> list[tuple[float, bool]]:
        # Returns sorted (coord, is_groove_floor) with aspect-safe rounded corners & groove chamfers
        # (prevents 0.20 mm chamfer strips running across 4-5 mm pad heights -> AR > 10!)
        min_step = max(0.00028, min(rc * 0.48, th / 7.2))
        if rc >= min_step * 2.2:
            pts: list[float] = [
                -half_span,
                -half_span + rc * 0.45,
                -half_span + rc * 0.95,
                half_span - rc * 0.95,
                half_span - rc * 0.45,
                half_span,
            ]
        else:
            pts = [
                -half_span,
                -half_span + max(min_step, rc * 0.85),
                half_span - max(min_step, rc * 0.85),
                half_span,
            ]
        h_g = gw * 0.5
        # Keep groove wall chamfer >= other_span / 7.5 (or clean 45 deg crisp groove step) so ZERO
        # 0.20 x 4.2 mm (AR=20.8x) strips appear on small control paddles!
        ch = min(h_g * 0.48, max(0.00038, (other_span * 2.0) / 8.5))
        intervals: list[tuple[float, float]] = []
        for c in sorted(float(v) for v in centers):
            a, b = c - h_g, c + h_g
            if b <= -half_span + 0.0004 or a >= half_span - 0.0004:
                continue
            intervals.append((max(-half_span + 0.0004, a), min(half_span - 0.0004, b)))
            if (b - a) > 2.4 * ch:
                pts.extend([a - ch * 0.5, a + ch * 0.5, b - ch * 0.5, b + ch * 0.5])
            else:
                # Narrow groove (< 1.2 mm): clean V/trapezoid trough (3 ticks, width >= 0.45 mm -> AR <= 7.5!)
                pts.extend([a, 0.5 * (a + b), b])
        pts = sorted(x for x in pts if -half_span - 1e-6 <= x <= half_span + 1e-6)
        merged = [pts[0]]
        min_gap = max(0.00032, (other_span * 2.0) / 14.0)
        for x in pts[1:]:
            if x - merged[-1] >= min_gap:
                merged.append(x)
            elif abs(x - pts[-1]) < 1e-7:
                merged[-1] = x
        out_b: list[tuple[float, bool]] = []
        for x in merged:
            in_g = any((a - 1e-5 <= x <= b + 1e-5) for a, b in intervals) if any((b - a) <= 2.4 * ch for a, b in intervals) else any((a + ch * 0.1 <= x <= b - ch * 0.1) for a, b in intervals)
            # Only interior groove floor vertices drop to groove depth (groove edges stay flush)
            if in_g and any((abs(x - a) < 1e-5 or abs(x - b) < 1e-5) for a, b in intervals):
                in_g = False
            out_b.append((x, in_g))
        return out_b

    u_b = _build_axis_breaks(hy, grooves_u, hz)
    v_b = _build_axis_breaks(hz, grooves_v, hy)
    nu = len(u_b)
    nv = len(v_b)
    # Add 1 midpoint cut on un-grooved axis if span / min_grooved_step > 7.8 so every face stays AR <= 7.8!
    min_du_raw = min((u_b[i + 1][0] - u_b[i][0] for i in range(nu - 1)), default=hy)
    min_dv_raw = min((v_b[j + 1][0] - v_b[j][0] for j in range(nv - 1)), default=hz)
    if not grooves_v and nv >= 2:
        max_dv = max(v_b[j + 1][0] - v_b[j][0] for j in range(nv - 1))
        if max_dv / max(1e-5, min_du_raw) > 7.5:
            new_v: list[tuple[float, bool]] = [v_b[0]]
            for j in range(nv - 1):
                dv_j = v_b[j + 1][0] - v_b[j][0]
                if dv_j / max(1e-5, min_du_raw) > 7.5:
                    n_sp = min(4, int(math.ceil(dv_j / (7.0 * min_du_raw))))
                    for k_sp in range(1, n_sp):
                        new_v.append((v_b[j][0] + dv_j * (k_sp / float(n_sp)), False))
                new_v.append(v_b[j + 1])
            v_b = new_v
            nv = len(v_b)
    if not grooves_u and nu >= 2:
        max_du = max(u_b[i + 1][0] - u_b[i][0] for i in range(nu - 1))
        if max_du / max(1e-5, min_dv_raw) > 7.5:
            new_u: list[tuple[float, bool]] = [u_b[0]]
            for i in range(nu - 1):
                du_i = u_b[i + 1][0] - u_b[i][0]
                if du_i / max(1e-5, min_dv_raw) > 7.5:
                    n_sp = min(4, int(math.ceil(du_i / (7.0 * min_dv_raw))))
                    for k_sp in range(1, n_sp):
                        new_u.append((u_b[i][0] + du_i * (k_sp / float(n_sp)), False))
                new_u.append(u_b[i + 1])
            u_b = new_u
            nu = len(u_b)

    # Determine if side-wall extrusion depth needs an intermediate X-ring so side facets stay AR <= 8.0
    min_du = min((u_b[i + 1][0] - u_b[i][0] for i in range(nu - 1)), default=th)
    min_dv = min((v_b[j + 1][0] - v_b[j][0] for j in range(nv - 1)), default=th)
    min_perim_step = max(1e-5, min(min_du, min_dv))
    n_x_layers = max(1, min(4, int(math.ceil(th / max(0.0004, 7.2 * min_perim_step)))))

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

    # Build CCW perimeter rings from top_grid -> bot_grid with `n_x_layers` spans so side quads stay AR <= 7.5!
    perim_top = (
        [top_grid[iu][0] for iu in range(nu - 1)]
        + [top_grid[nu - 1][iv] for iv in range(nv - 1)]
        + [top_grid[iu][nv - 1] for iu in range(nu - 1, 0, -1)]
        + [top_grid[0][iv] for iv in range(nv - 1, 0, -1)]
    )
    perim_bot = (
        [bot_grid[iu][0] for iu in range(nu - 1)]
        + [bot_grid[nu - 1][iv] for iv in range(nv - 1)]
        + [bot_grid[iu][nv - 1] for iu in range(nu - 1, 0, -1)]
        + [bot_grid[0][iv] for iv in range(nv - 1, 0, -1)]
    )
    rings_x: list[list[Any]] = [perim_top]
    for lx in range(1, n_x_layers):
        t_x = lx / float(n_x_layers)
        rings_x.append([bm.verts.new(vt.co.lerp(vb.co, t_x)) for vt, vb in zip(perim_top, perim_bot)])
    rings_x.append(perim_bot)
    m_p = len(perim_top)
    for lx in range(n_x_layers):
        ra, rb = rings_x[lx], rings_x[lx + 1]
        for k in range(m_p):
            kn = (k + 1) % m_p
            q_s = [ra[k], rb[k], rb[kn], ra[kn]]
            _f(q_s if sgn > 0 else list(reversed(q_s)))


def add_quad_curved_trigger(
    bm: Any,
    *,
    drop_z: float = 0.0335,
    pad_width_x: float = 0.0061,
    rear_width_x: float = 0.0047,
    front_crown_r: float = 0.0060,
    front_edge_bevel: float = 0.0009,
    rear_edge_bevel: float = 0.0007,
    arc_radius: float = 0.0205,
    hub_radius: float = 0.0042,
    hub_width_x: float | None = None,
    blade_depth_top: float = 0.0062,
    blade_depth_mid: float = 0.0046,
    blade_depth_tip: float = 0.0038,
    spine_segs: int = 12,
    pivot_offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> list[list[Any]]:
    """Build a pivot-centered pure-quad Mil-Spec / Geissele SSA chamfered D-blade curved trigger shoe.

    Centered strictly at local mechanical pivot `(0.0, 0.0, 0.0)` (trigger pin axis `+X`: `0 deg` rest
    -> `-12 deg` pulled rearward) so the trigger can be finalized as a separate riggable object via
    `finalize_quad_weapon_part(..., pivot_world=(0.0, Y_TRIG_PIN, Z_TRIG_PIN))`.

    Features:
    - Monolithic internal pivot hub boss (`R = 4.2 mm`, width `6.10 mm`) centered on `(0, 0, 0)`.
    - Authentic chamfered trapezoidal **D-blade** cross-section (`6.10 mm` crowned front finger pad
      `R = 6.0 mm` w/ `0.9 mm` comfort bevels, flat parallel `±X` machined cheeks over mid ~55% depth,
      and `4.7 mm` tapered rear spine w/ `0.7 mm` bevels — NEVER a round sausage ellipse!).
    - Smooth crescent swept arc (`R = 20.5 mm`, `33.5 mm` pivot-to-toe drop) tapering from `6.2 mm`
      at upper receiver slot exit -> `4.6 mm` mid-bow -> `3.8 mm` rounded toe tip (`R_tip = 1.6 mm`).
    """
    _, _, Vector = _require_blender()
    ox, oy, oz = (float(pivot_offset[0]), float(pivot_offset[1]), float(pivot_offset[2]))
    dz = max(0.015, float(drop_z))
    s_z = dz / 0.0335
    s_arc = max(0.55, min(1.65, (float(arc_radius) / 0.0205))) * s_z

    hw_f = 0.5 * max(0.0020, float(pad_width_x))
    hw_r = 0.5 * max(0.0016, min(float(rear_width_x), float(pad_width_x) * 0.96))
    hw_hub = 0.5 * (float(hub_width_x) if hub_width_x is not None else float(pad_width_x))
    r_hub = max(0.0018, float(hub_radius))

    # Control polyline from hub top through exact USGI/Geissele crescent stations down to rounded toe tip
    # Format: (y_rel, z_rel, depth_y, width_scale, is_hub_blend)
    ctrl_blade: list[tuple[float, float, float, float]] = [
        (-0.0040 * s_arc, -0.0075 * s_z, float(blade_depth_top), 1.00),
        (-0.0078 * s_arc, -0.0135 * s_z, 0.55 * float(blade_depth_top) + 0.45 * float(blade_depth_mid), 1.00),
        (-0.0105 * s_arc, -0.0210 * s_z, float(blade_depth_mid), 1.00),
        (-0.0078 * s_arc, -0.0283 * s_z, 0.55 * float(blade_depth_mid) + 0.45 * float(blade_depth_tip), 0.98),
        (-0.0038 * s_arc, -0.0324 * s_z, float(blade_depth_tip), 0.94),
    ]

    def _catmull_sample(pts: Sequence[tuple[float, float, float, float]], n_steps: int) -> list[tuple[float, float, float, float]]:
        m = len(pts)
        if m < 2 or n_steps <= 1:
            return list(pts)
        out_s: list[tuple[float, float, float, float]] = []
        for s_i in range(n_steps + 1):
            u_g = (s_i / float(n_steps)) * (m - 1)
            seg = min(m - 2, int(math.floor(u_g)))
            t = u_g - seg
            p0 = pts[max(0, seg - 1)]
            p1 = pts[seg]
            p2 = pts[seg + 1]
            p3 = pts[min(m - 1, seg + 2)]
            t2 = t * t
            t3 = t2 * t
            vals = []
            for c_idx in range(4):
                v = 0.5 * (
                    (2.0 * p1[c_idx])
                    + (-p0[c_idx] + p2[c_idx]) * t
                    + (2.0 * p0[c_idx] - 5.0 * p1[c_idx] + 4.0 * p2[c_idx] - p3[c_idx]) * t2
                    + (-p0[c_idx] + 3.0 * p1[c_idx] - 3.0 * p2[c_idx] + p3[c_idx]) * t3
                )
                vals.append(v)
            out_s.append((vals[0], vals[1], vals[2], vals[3]))
        return out_s

    blade_pts = _catmull_sample(ctrl_blade, max(6, int(spine_segs)))

    # Assemble full monolithic station list: rounded internal pivot hub -> upper slot neck -> crescent blade -> rounded toe!
    # Entry: (y, z, depth_y, hw_front_eff, hw_rear_eff, crown_frac, tip_scale)
    stations: list[tuple[float, float, float, float, float, float, float]] = [
        # Internal pivot hub dome enclosing (0, 0, 0) smoothly
        (0.0000, +r_hub * 0.96, r_hub * 1.15, hw_hub * 0.78, hw_hub * 0.78, 0.25, 1.0),
        (0.0000, +r_hub * 0.55, r_hub * 1.85, hw_hub * 0.96, hw_hub * 0.96, 0.20, 1.0),
        (0.0000,  0.0000,       r_hub * 2.00, hw_hub,        hw_hub,        0.15, 1.0),
        (-0.0012 * s_arc, -r_hub * 0.65, max(float(blade_depth_top), r_hub * 1.72), hw_hub, 0.5 * (hw_hub + hw_r), 0.45, 1.0),
        (-0.0026 * s_arc, -r_hub * 1.25, float(blade_depth_top) * 1.04, hw_f, hw_r, 0.80, 1.0),
    ]
    for yb, zb, db, ws in blade_pts:
        stations.append((yb, zb, db, hw_f * ws, hw_r * ws, 1.0, 1.0))

    # Rounded toe tip (`R_tip ≈ 1.6 mm` smoothly closing to z = -drop_z)
    y_end, z_end, d_end, ws_end = blade_pts[-1]
    stations.extend([
        (y_end + 0.0005 * s_arc, -dz + 0.00055 * s_z, d_end * 0.82, hw_f * ws_end * 0.84, hw_r * ws_end * 0.84, 1.0, 0.85),
        (y_end + 0.0008 * s_arc, -dz,                 d_end * 0.52, hw_f * ws_end * 0.56, hw_r * ws_end * 0.56, 1.0, 0.60),
    ])

    def _d_blade_16(hf: float, hr: float, depth_y: float, crown_f: float) -> list[tuple[float, float]]:
        """Return 16-vertex CCW chamfered D-blade in `(lx, ld)` (`+ld` = crowned front pad, `±lx` = flat machined cheeks)."""
        hd = max(0.0006, 0.5 * depth_y)
        bf = min(float(front_edge_bevel), hf * 0.36, hd * 0.36)
        br = min(float(rear_edge_bevel), hr * 0.36, hd * 0.36)
        pad_span = max(1e-4, hf - bf)
        cr_h = crown_f * min(0.00075, (pad_span * pad_span) / max(2.0 * float(front_crown_r), 0.002))
        y_cheek_rear = -hd * 0.16  # Flat parallel machined side cheeks across mid ~55% of blade depth!
        return [
            # Front crowned finger pad (+ld, 3 verts)
            (0.0,               +hd),
            (+pad_span,         +hd - cr_h),
            # Right front comfort bevel (2-seg smooth radius)
            (+hf - 0.32 * bf,   +hd - cr_h - 0.32 * bf),
            (+hf,               +hd - bf),
            # Right flat parallel machined cheek -> tapered rear cheek
            (+hf,               y_cheek_rear),
            (+hr,               -hd + br),
            # Right rear bevel (2-seg)
            (+hr - 0.32 * br,   -hd + 0.32 * br),
            (+max(1e-4, hr - br), -hd),
            # Rear spine apex (-ld)
            (0.0,               -hd - 0.00012 * crown_f),
            # Left rear bevel (mirror)
            (-max(1e-4, hr - br), -hd),
            (-hr + 0.32 * br,   -hd + 0.32 * br),
            (-hr,               -hd + br),
            # Left flat parallel machined cheek
            (-hf,               y_cheek_rear),
            (-hf,               +hd - bf),
            # Left front comfort bevel
            (-hf + 0.32 * bf,   +hd - cr_h - 0.32 * bf),
            (-pad_span,         +hd - cr_h),
        ]

    n_st = len(stations)
    rings_pts: list[list[tuple[float, float, float]]] = []
    for i, (sy, sz, sd, hf, hr, cf, _ts) in enumerate(stations):
        if i <= 2:
            # Pivot hub uses pure vertical tangent so +ld points straight forward (+Y)
            n_fwd = Vector((0.0, 1.0, 0.0))
        else:
            p_prev = Vector((0.0, stations[max(0, i - 1)][0], stations[max(0, i - 1)][1]))
            p_next = Vector((0.0, stations[min(n_st - 1, i + 1)][0], stations[min(n_st - 1, i + 1)][1]))
            tang = p_next - p_prev
            if tang.length < 1e-7:
                n_fwd = Vector((0.0, 1.0, 0.0))
            else:
                tang.normalize()
                # Spine runs downward (tang.z < 0) -> forward normal (+Y) is (-tang.z, +tang.y) in (y, z)
                n_fwd = Vector((0.0, -tang.z, tang.y))
                if n_fwd.y < 0.0:
                    n_fwd = -n_fwd
                n_fwd.normalize()

        sec = _d_blade_16(hf, hr, sd, cf)
        ring: list[tuple[float, float, float]] = []
        for lx, ld in sec:
            wy = oy + sy + float(n_fwd.y) * ld
            wz = oz + sz + float(n_fwd.z) * ld
            ring.append((ox + lx, wy, wz))
        rings_pts.append(ring)

    rings_out = add_quad_loft_rings(bm, rings_pts, cap_start=False, cap_end=False)

    # Cap 16-vert D-blade top & bottom rings with clean concentric grid fill (4x4 -> 4x4 grid quads,
    # ZERO thin `_strip_cap_quads` AR>10 bevel-chord strips!). Corners are indices (2, 6, 10, 14).
    def _cap_dblade_16_grid(ring_vs: list[Any], flip_cap: bool) -> None:
        if len(ring_vs) != 16:
            _strip_cap_quads(bm, ring_vs, flip=flip_cap)
            return
        # 4 CCW perimeter chains of 4 segments (5 verts each):
        # top (+ld): [14, 15, 0, 1, 2], right (+lx): [2, 3, 4, 5, 6],
        # bot (-ld): [6, 7, 8, 9, 10],  left (-lx):  [10, 11, 12, 13, 14]
        top_c = [ring_vs[14], ring_vs[15], ring_vs[0], ring_vs[1], ring_vs[2]]
        rgt_c = [ring_vs[2], ring_vs[3], ring_vs[4], ring_vs[5], ring_vs[6]]
        bot_c = [ring_vs[10], ring_vs[9], ring_vs[8], ring_vs[7], ring_vs[6]]  # left -> right
        lft_c = [ring_vs[14], ring_vs[13], ring_vs[12], ring_vs[11], ring_vs[10]]  # top -> bot
        # Coons patch 5x5 vertex grid (16 pure convex quads, every quad AR <= 3.5!)
        grid_v: list[list[Any]] = [[None] * 5 for _ in range(5)]
        for i in range(5):
            grid_v[0][i] = top_c[i]
            grid_v[4][i] = bot_c[i]
            grid_v[i][0] = lft_c[i]
            grid_v[i][4] = rgt_c[i]
        p00, p04, p40, p44 = top_c[0].co, top_c[4].co, bot_c[0].co, bot_c[4].co
        for r in range(1, 4):
            v = r / 4.0
            for c in range(1, 4):
                u = c / 4.0
                pt = (
                    (1.0 - v) * top_c[c].co
                    + v * bot_c[c].co
                    + (1.0 - u) * lft_c[r].co
                    + u * rgt_c[r].co
                    - (
                        (1.0 - u) * (1.0 - v) * p00
                        + u * (1.0 - v) * p04
                        + (1.0 - u) * v * p40
                        + u * v * p44
                    )
                )
                grid_v[r][c] = bm.verts.new(pt)
        for r in range(4):
            for c in range(4):
                q = [grid_v[r][c], grid_v[r][c + 1], grid_v[r + 1][c + 1], grid_v[r + 1][c]]
                if flip_cap:
                    q.reverse()
                try:
                    bm.faces.new(q)
                except ValueError:
                    pass

    if rings_out:
        _cap_dblade_16_grid(rings_out[0], flip_cap=True)
        _cap_dblade_16_grid(rings_out[-1], flip_cap=False)
    return rings_out


def add_quad_safety_selector(
    bm: Any,
    *,
    host_half_w: float = 0.0170,
    shaft_radius: float = 0.00475,
    flange_radius: float = 0.0067,
    flange_thick: float = 0.0016,
    wall_clearance: float = 0.0005,
    fwd_pointer_len: float = 0.0080,
    rear_paddle_len: float = 0.0135,
    right_paddle_len: float | None = None,
    wing_protrusion: float = 0.0055,
    n_serrations: int = 4,
    shaft_segs: int = 16,
    pivot_offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> None:
    """Build a pivot-centered pure-quad ambidextrous tactical safety selector (`0 deg` SAFE / `90 deg` FIRE).

    Centered strictly at local mechanical pivot `(0.0, 0.0, 0.0)` (rotation axis `X`) so it can be
    finalized as a separate riggable object via `finalize_quad_weapon_part(..., pivot_world=(0, Y_SAFETY, Z_SAFETY))`.

    Features (per Mil-Spec AR-15 / Caracal CMP9 specs):
    - Revolved `Ø 9.50 mm` (`R = 4.75 mm`) internal cross-shaft welded cleanly to twin `Ø 13.4 mm`
      (`R = 6.7 mm`, `1.6 mm` thick, `0.4 mm` bevel) circular base flanges.
    - Ambidextrous (`-X` & `+X`) faceted diamond tactical lever wings with `+8.0 mm` chamfered
      forward pointer nose and `-13.5 mm` lofted-serration rear thumb paddle (optional compact
      `right_paddle_len`), clearing receiver outer flanks `±host_half_w` by `0.5 mm` across full throw!
    """
    _, bmesh, Vector = _require_blender()
    bm_sel = bmesh.new()

    hw = max(0.006, float(host_half_w))
    r_sh = max(0.0018, min(float(shaft_radius), 0.0034))
    r_fl = max(r_sh + 0.0005, min(float(flange_radius), 0.0042))
    t_fl = max(0.0008, min(float(flange_thick), 0.0010))
    clr = max(0.0004, float(wall_clearance))
    p_fwd = max(0.0035, float(fwd_pointer_len))
    p_rear_l = max(0.0060, float(rear_paddle_len))
    p_rear_r = max(0.0050, float(right_paddle_len)) if right_paddle_len is not None else p_rear_l
    prot = max(0.0028, float(wing_protrusion))
    fl_bev = min(0.00025, t_fl * 0.25, (r_fl - r_sh) * 0.45)

    # 1. Monolithic revolved internal cross-shaft + twin circular flanges STRICTLY outside ±hw
    #    (x_fl_in = hw + clr >= hw + 0.4 mm -> ZERO coplanar B2B or ZF with receiver wall ±hw!
    #    r_sh <= 3.4 mm & r_fl <= 4.2 mm sit strictly inside wing back flat height 8.96 mm -> ZERO boss overhang!)
    x_fl_in = hw + clr
    x_fl_out = x_fl_in + t_fl
    x_sh_step = x_fl_in - 0.00015
    shaft_prof_xr = [
        (-x_fl_out,             r_fl - fl_bev),
        (-(x_fl_out - fl_bev),  r_fl),
        (-x_fl_in,              r_fl),
        (-x_sh_step,            r_sh),
        (+x_sh_step,            r_sh),
        (+x_fl_in,              r_fl),
        (+(x_fl_out - fl_bev),  r_fl),
        (+x_fl_out,             r_fl - fl_bev),
    ]
    add_quad_revolve_axis(
        bm_sel,
        shaft_prof_xr,
        axis="X",
        center=(0.0, 0.0, 0.0),
        segs=tier_segs(shaft_segs),
        cap_start=True,
        cap_end=True,
    )

    # 2. Faceted diamond ambidextrous wings on BOTH -X and +X flanks, seated cleanly past flange outer face
    #    (x_back = x_fl_out + 0.0006 -> ZERO intra-mesh coplanar ZF with flange or receiver wall!)
    for sgn, p_rear in ((-1.0, p_rear_l), (+1.0, p_rear_r)):
        x_back = x_fl_out + 0.0006
        x_hub_top = max(x_back + 0.0032, hw + prot)
        x_ptr_top = max(x_back + 0.0016, hw + min(prot * 0.58, max(0.0028, clr + 0.0022)))
        x_pad_top = x_hub_top

        # Build ordered Y stations from rear serrated thumb paddle (-p_rear) -> diamond hub (0) -> forward pointer (+p_fwd)
        # Station tuple: (y, half_z, x_outer_peak) — constant chamfer proportion prevents twisted diamond side quads!
        st_y: list[tuple[float, float, float]] = []

        # Rear tip chamfered nose
        st_y.append((-p_rear,          0.0020, x_back + 0.0014))
        st_y.append((-p_rear + 0.0010, 0.0029, x_pad_top - 0.0005))

        # Lofted transverse thumb serration grooves across rear paddle [-p_rear + 1.6 mm .. -5.2 mm]
        n_ser = max(0, int(n_serrations))
        ser_y0 = -p_rear + 0.0018
        ser_y1 = -0.0056
        grv_d = min(0.00055, 0.22 * (x_pad_top - x_back))
        if n_ser > 0 and (ser_y1 - ser_y0) > n_ser * 0.0012:
            pitch_s = (ser_y1 - ser_y0) / float(n_ser)
            for k in range(n_ser):
                ya = ser_y0 + k * pitch_s
                st_y.append((ya + pitch_s * 0.12, 0.0031, x_pad_top))
                st_y.append((ya + pitch_s * 0.36, 0.0031, x_pad_top - grv_d))
                st_y.append((ya + pitch_s * 0.64, 0.0031, x_pad_top - grv_d))
                st_y.append((ya + pitch_s * 0.88, 0.0031, x_pad_top))
        else:
            st_y.append((-0.5 * (p_rear + 0.0056), 0.0031, x_pad_top))

        # Central faceted hexagonal/diamond hub dome (flat back height 2*0.82*5.6 = 9.18 mm > 8.4 mm flange OD -> 0 overhang!)
        st_y.extend([
            (-0.0052, 0.0038, x_hub_top - 0.0003),
            (-0.0026, 0.0056, x_hub_top),
            (+0.0026, 0.0056, x_hub_top),
            (+0.0052, 0.0036, x_hub_top - 0.0005),
            # Forward chamfered indicator pointer (+8.0 mm)
            (p_fwd - 0.0012, 0.0018, x_ptr_top),
            (p_fwd,          0.0012, x_back + 0.0010),
        ])

        # 12-vertex strictly planar chamfered cross-section in (x_abs, z) for each Y station
        # (subdivides back & outer flats along Z so transverse serration rings stay AR <= 5.0, 0 twisted quads!)
        wing_rings: list[list[tuple[float, float, float]]] = []
        for yv, hz, x_pk in st_y:
            dx_tot = max(0.0008, x_pk - x_back)
            x_mid_bk = x_back + dx_tot * 0.14
            x_sh_w = x_back + dx_tot * 0.64
            hz_top = max(0.00045, hz * 0.56)
            sec_xz = [
                (x_back,   -hz * 0.82),
                (x_mid_bk, -hz),
                (x_sh_w,   -hz),
                (x_pk,     -hz_top),
                (x_pk,     -hz_top * 0.33),
                (x_pk,     +hz_top * 0.33),
                (x_pk,     +hz_top),
                (x_sh_w,   +hz),
                (x_mid_bk, +hz),
                (x_back,   +hz * 0.82),
                (x_back,   +hz * 0.27),
                (x_back,   -hz * 0.27),
            ]
            ring = [(sgn * xa, yv, zv) for xa, zv in sec_xz]
            if sgn < 0.0:
                ring.reverse()
            wing_rings.append(ring)

        add_quad_loft_rings(bm_sel, wing_rings, cap_start=True, cap_end=True)

        # Flush neck bridge strictly embedded inside flange & wing (0 coplanar caps, 0 floating gap, R=3.0 mm!)
        r_neck = min(r_fl - 0.0009, 0.0030)
        add_quad_revolve_axis(
            bm_sel,
            [(sgn * (x_fl_in + 0.0003), r_neck), (sgn * (x_back + 0.0010), r_neck * 0.94)],
            axis="X",
            center=(0.0, 0.0, 0.0),
            segs=12,
            cap_start=True,
            cap_end=True,
        )

    ox, oy, oz = (float(pivot_offset[0]), float(pivot_offset[1]), float(pivot_offset[2]))
    if abs(ox) > 1e-9 or abs(oy) > 1e-9 or abs(oz) > 1e-9:
        delta_v = Vector((ox, oy, oz))
        for v in bm_sel.verts:
            v.co += delta_v

    bmesh.ops.recalc_face_normals(bm_sel, faces=bm_sel.faces)
    _append_bmesh_into(bm, bm_sel)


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
    surface_type: str = "auto",
    pivot_world: Sequence[float] | None = None,
) -> Any:
    """Finalize a pure-quad weapon BMesh into a watertight, outward-normal, weighted-normal Blender object.

    Pass `material_class` (`"cnc_billet"`, `"forged_cast"`, `"turned_cylinder"`, `"polymer_molded"`,
    or `"rubber_pad"`) to apply calibrated crease thresholds instead of one global angle across metal & polymer.
    Pass `surface_type` (`"auto"`, `"organic"`, or `"rigid_hard_surface"`) to stamp `ob["vf_surface_type"]`
    so QA distinguishes strict all-quad organic/ergonomic surfaces from rigid hard-surface billet parts.
    Pass `pivot_world=(x, y, z)` on riggable mechanical controls (`Trigger`, `SafetySelector`, `BoltCatch`,
    `MagRelease`) to set `ob.location = pivot_world` and stamp `ob["vf_has_mechanical_pivot"] = True`.
    """
    bpy, bmesh, _ = _require_blender()
    eff_sharp_deg = resolve_sharp_deg(material_class=material_class, sharp_deg=sharp_deg, default=34.0)

    st_in = str(surface_type or "auto").strip().lower()
    mat_low = str(material_class).strip().lower() if material_class else ""
    name_low = str(name).lower()
    if st_in in ("organic", "rigid_hard_surface"):
        resolved_surface_type = st_in
    else:
        organic_name_hits = any(tok in name_low for tok in ("grip", "buttpad", "foregrip", "cheek", "pad", "sling", "strap"))
        rigid_name_hits = any(tok in name_low for tok in ("stock", "mag", "rail", "guard", "sight", "optic", "receiver", "adapter", "barrel", "trigger", "selector", "bolt", "catch", "release", "pin"))
        if mat_low == "rubber_pad" or organic_name_hits:
            resolved_surface_type = "organic"
        elif mat_low == "polymer_molded" and not rigid_name_hits:
            resolved_surface_type = "organic"
        else:
            resolved_surface_type = "rigid_hard_surface"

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
    ob["vf_surface_type"] = resolved_surface_type
    ob["vf_quad_flow_required"] = (resolved_surface_type == "organic")
    ob["vf_cad_sharp_angle_deg"] = float(eff_sharp_deg)
    if material_class:
        ob["vf_material_class"] = mat_low
    if pivot_world is not None:
        ob.location = (float(pivot_world[0]), float(pivot_world[1]), float(pivot_world[2]))
        ob["vf_has_mechanical_pivot"] = True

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
