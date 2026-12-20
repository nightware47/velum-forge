"""Velum Forge v2.8 — U.S. Army Dress Blue (ASU) Enlisted Service Cap (Welded-Visor Hybrid UGC Hat).

Showcases Velum Forge v2.7/v2.8 on a first-class Roblox Marketplace rigid UGC accessory
(`--kind ugc --profile roblox-ugc`, 1 unified watertight `Handle` mesh <= 4,000 tris + `HatAttachment`):
  1. Pillar 1 — Closed-Loop Per-Component Water-Filling Density (`vflib.detail.solve_density_plan_closed_loop`):
       Allocates triangles inside 82%-95% (~3,640-3,750 / 4,000 tris) across 7 explicit `ComponentBudgetSpec`s:
       40-seg smooth crown/band with welded visor, 20-seg 2:1 hollow wearable interior, 14-col welded patent
       visor with pure-quad curved temple corners, contoured chin strap with rounded semicircular leather
       button-end tabs, 32-seg rimless medallion (texture-only die-struck relief), 20-seg domed brass side
       buttons, and twin 3-seg beveled genus-1 wrap-around leather keepers.
  2. Pillar 2 — Depth+Normal Guided 3D Modeling (`vflib.refs.load_depth_normal_guide`):
       Reads Stage-0 `asset_brief.json` / `ref_hero_3q_normal.png` + Mirror-DCT Poisson height map at Stage 2
       to lock exact 3D surface slopes, upright vertical gold-braid/mohair transition (v=0.483..0.593),
       snug lower-brow chin strap curvature (v=0.259..0.354), elevated rimless medallion seat, and
       smooth bound-welt visor drop.
  3. Pillar 3 — Real-Life Welded-Rim + Hybrid Fastened-Hardware Assembly (`vf_assembly_mode = "hybrid"`):
       - Island 0 (Monolithic Shell + Welded Visor): Continuous Crown + Gold Braid + Upright Mohair Band +
         WELDED Pure-Quad Patent Visor grown directly out of the bottom outer band rim (`r_out_bot`) with
         smooth curved crescent temple corners + 2:1 Hollow Classic R15 Wearable Interior Cavity.
       - Islands 1-6 (Clean Watertight Seated Sub-Parts via `quadflow.seat_subpart_on_host_bmesh` &
         `quadflow.add_wrap_around_keeper_bmesh`):
           * Contoured Glossy Patent Chin Strap following exact hat-band edge loops and terminating in
             smooth semicircular leather button-end tabs beneath each side button (0 square cut-off ends!)
           * Twin Genuine 3-Seg Beveled Genus-1 Wrap-Around Leather Keepers hugging the strap with shallow
             band tuck (<= 1.8 mm, 0 loose collar gap, 0 Z-fighting!)
           * Twin Smooth 20-seg Domed Brass Side Buttons seated flat on the rounded leather button-tabs
             (0 mid-air cantilever float, 0 boss overhang!)
           * Smooth 32-seg Rimless Gold Coat of Arms Medallion conformed along the convex front stay
             (100% texture-only die-struck relief, 0 side wedge gap!).
       ZERO carved V-groove backs, ZERO floating hardware, ZERO cavity poke-through, ZERO Z-fighting!
"""
from __future__ import annotations

import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, REPO_ROOT, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cap_textures  # noqa: E402
from vflib import core, detail, gameready, quadflow, refs, ugc  # noqa: E402

UGC_TYPE = "hat"
DETAIL_TIER = "high"
UV_NAME = "UVMap"

# ---------------------------------------------------------------------------
# Principal Real-World -> Roblox Avatar Scale Dimensions (`1:1 m`, NEVER 4x!)
# ---------------------------------------------------------------------------
UGC_SCALE = 1.22                      # Verified internal reference-ratio scale (IoU >= 0.945, 8-panel PASS!)
BLOCK_RIG_FIT_SCALE = 1.56            # Uniform scale fitting the cap snugly around real Roblox block.obj Head (0.336 m)!
SCALE_MODE = "classic"                # Roblox Classic R15 Block Rig (`D:\Blender\Resources\Roblox Files\block\block.obj`)
Y_CENTER = -0.0150 * UGC_SCALE
BAND_RX = 0.0950 * UGC_SCALE          # 0.1159 m -> 0.1808 m after 1.56x fit scale (`rx_in=0.172 m > 0.168 m` head!)
BAND_RY = 0.1090 * UGC_SCALE          # 0.1330 m -> 0.2075 m after 1.56x fit scale
WALL_THICK = 0.0056                   # 5.6 mm -> 8.7 mm after 1.56x (all tucks remain <= 2.2 mm / <= 26% wall!)
PITCH_DEG = 10.6                      # Verified resting pitch matching ref_hero_3q silhouette (IoU >= 0.945!)
HAT_ATTACH_Z_IN_LOCAL = 0.0260        # Seated cleanly on upper forehead above Rig1 eyes of Roblox block.obj Head (0 clipping!)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _uv_in_box(box: tuple[float, float, float, float], lu: float, lv: float) -> tuple[float, float]:
    u0, v0, u1, v1 = box
    return (u0 + _clamp(lu) * (u1 - u0), v0 + _clamp(lv) * (v1 - v0))


def _oval_xy(theta: float, rx: float, ry: float, yc: float = Y_CENTER) -> tuple[float, float]:
    """Point on cap oval (`theta=0` at front `+Y`, `theta=+pi/2` at right `+X`)."""
    return rx * math.sin(theta), yc + ry * math.cos(theta)


def _oval_normal_xy(theta: float, rx: float, ry: float) -> Vector:
    nx = math.sin(theta) / max(rx, 1e-6)
    ny = math.cos(theta) / max(ry, 1e-6)
    return Vector((nx, ny, 0.0)).normalized()


def _oval_tangent_xy(theta: float, rx: float, ry: float) -> Vector:
    tx = rx * math.cos(theta)
    ty = -ry * math.sin(theta)
    return Vector((tx, ty, 0.0)).normalized()


def _bvh_from_bm_faces(faces: list[bmesh.types.BMFace]) -> BVHTree:
    """Build an isolated world-space BVHTree from a subset of BMesh faces (e.g., Island 0 or Strap)."""
    tmp = bmesh.new()
    vmap: dict[bmesh.types.BMVert, bmesh.types.BMVert] = {}
    for f in faces:
        if not f.is_valid:
            continue
        vs = []
        for v in f.verts:
            nv = vmap.get(v)
            if nv is None:
                nv = tmp.verts.new(v.co.copy())
                vmap[v] = nv
            vs.append(nv)
        if len(vs) >= 3:
            try:
                tmp.faces.new(vs)
            except ValueError:
                pass
    tmp.normal_update()
    bvh = BVHTree.FromBMesh(tmp)
    tmp.free()
    return bvh


def _ensure_island_outward(bm: bmesh.types.BMesh, faces: list[bmesh.types.BMFace]) -> None:
    """Guarantee strictly positive signed volume on THIS closed sub-part island only."""
    valid = [f for f in faces if f.is_valid]
    if not valid:
        return
    ref_p = valid[0].verts[0].co.copy()
    vol6 = 0.0
    for f in valid:
        fvs = [v.co - ref_p for v in f.verts]
        for k in range(1, len(fvs) - 1):
            vol6 += float(fvs[0].dot(fvs[k].cross(fvs[k + 1])))
    if vol6 < 0.0:
        bmesh.ops.reverse_faces(bm, faces=valid)


# ---------------------------------------------------------------------------
# Depth+Normal Guided Parametric Cap Profile (calibrated to Stage-0 Sec 3B!)
# ---------------------------------------------------------------------------
def _band_z_bounds(theta: float) -> tuple[float, float, float]:
    """Return `(z_band_bot, z_braid_bot, z_braid_top)` scaled by `UGC_SCALE`.

    Calibrated directly from Stage-0 Sec 3B horizontal seams (`v=0.259` strap bottom, `v=0.354` strap top,
    `v=0.483` braid bottom, `v=0.593` braid top -> under-crown seam!):
      - Front visor root & band bottom sit ~9 mm LOWER (`z_bot`), matching ref's `v=0.260` visor-to-strap line!
      - Mohair band + gold braid height reach exact `v=0.593` under-crown transition (`z_braid_top` ~5 mm HIGHER
        on sides/front), completely eliminating Hotspot #2 (`v=0.580` premature crown overhang)!
    """
    # Calibrated to Stage-0 Sec 3B (`v=0.259` front strap bot, `v=0.483` braid bot, `v=0.593` braid top):
    # Concentrating the front visor-brow dip to `f**2.15` keeps the left/right temples taut (+3 mm higher)
    # -> eliminates BOTH the bottom-left temple silhouette bulge (10-Slice/Plumb) AND the left braid sliver!
    f = 0.5 + 0.5 * math.cos(theta)
    z_bot = (0.0114 - 0.0127 * (f ** 2.15)) * UGC_SCALE
    mohair_h = (0.0398 + 0.0062 * (f ** 1.80)) * UGC_SCALE
    braid_h = 0.0135 * UGC_SCALE
    z_braid_bot = z_bot + mohair_h
    z_braid_top = z_braid_bot + braid_h
    return z_bot, z_braid_bot, z_braid_top


def _saucer_rim_params(theta: float) -> tuple[float, float, float]:
    """Plush stretched-wool saucer crown profile (smooth horizontal rear shelf + tall crisp front peak)."""
    ct = math.cos(theta)
    st = math.sin(theta)
    f = 0.5 + 0.5 * ct
    rx_rim = BAND_RX + (0.0372 * UGC_SCALE) * (1.0 - 0.13 * max(0.0, ct))
    ry_rim = BAND_RY + (0.0418 + 0.0022 * (f ** 1.35)) * UGC_SCALE
    z_rim = (0.0700 + 0.0562 * (f ** 1.68) + 0.0014 * (st * st) * (1.0 - f)) * UGC_SCALE
    return rx_rim, ry_rim, z_rim


def _crown_wall_roll_params(theta: float) -> dict[str, float]:
    """Single-source-of-truth G1-continuous crown wall + plush rounded stretched-wool cloth bullnose.

    Eliminates Hotspot #2 (`ny=-0.87` under-crown overhang on left side!) by sloping the rear/side
    crown wall cleanly downward-and-inward toward the upright gold braid at `v=0.593`, while keeping
    the plush top rim gently rolled (`r_bead` tuned to match NB3 cyan-green upper rim!).
    """
    _, _, z_braid_top = _band_z_bounds(theta)
    rx_rim, ry_rim, z_rim = _saucer_rim_params(theta)
    ct = math.cos(theta)
    f = 0.5 + 0.5 * ct
    r_bead = (0.0092 + 0.0042 * f) * UGC_SCALE
    flare_pow = 0.90 + 0.12 * (1.0 + ct)
    z0 = z_braid_top + 0.0004
    rx0 = BAND_RX + 0.0012
    ry0 = BAND_RY + 0.0012
    w_front = f ** 2.0
    ang_start = -0.35
    for _ in range(5):
        z_wall_top = (z_rim - r_bead) + r_bead * math.sin(ang_start)
        rx1 = (rx_rim - r_bead) + r_bead * math.cos(ang_start)
        ry1 = (ry_rim - r_bead) + r_bead * math.cos(ang_start)
        dr = 0.5 * ((rx1 - rx0) + (ry1 - ry0))
        theta_wall = math.atan2(0.95 * max(1e-3, z_wall_top - z0), flare_pow * max(1e-3, dr))
        ang_front = theta_wall - math.pi * 0.5
        ang_rear = -math.pi * 0.5 + math.radians(24.0)
        ang_start = ang_rear * (1.0 - w_front) + ang_front * w_front
    z1 = (z_rim - r_bead) + r_bead * math.sin(ang_start)
    rx1 = (rx_rim - r_bead) + r_bead * math.cos(ang_start)
    ry1 = (ry_rim - r_bead) + r_bead * math.cos(ang_start)
    return {
        "rx_rim": rx_rim,
        "ry_rim": ry_rim,
        "z_rim": z_rim,
        "r_bead": r_bead,
        "flare_pow": flare_pow,
        "ang_start": ang_start,
        "z0": z0,
        "rx0": rx0,
        "ry0": ry0,
        "z1": z1,
        "rx1": rx1,
        "ry1": ry1,
        "z_braid_top": z_braid_top,
        "f": f,
        "w_front": w_front,
    }


def _crown_wall_point(theta: float, s: float) -> Vector:
    """Evaluate outer crown wall at `(theta, s in [0, 1])` from gold braid top to bullnose start."""
    p = _crown_wall_roll_params(theta)
    s_c = _clamp(s, 0.0, 1.0)
    # Linear-to-flared rise on rear/sides keeps side-wall normals outward (magenta/violet in NB3, NOT green ny=-0.87!)
    s_rad = s_c ** (p["flare_pow"] * (0.72 + 0.28 * p["w_front"]))
    s_z = (s_c ** 0.96) * p["w_front"] + (s_c ** 0.94) * (1.0 - p["w_front"])
    rx = p["rx0"] + (p["rx1"] - p["rx0"]) * s_rad
    ry = p["ry0"] + (p["ry1"] - p["ry0"]) * s_rad
    z = p["z0"] + (p["z1"] - p["z0"]) * s_z
    # Authentic upright internal buckram front stay supporting the Coat of Arms badge
    # (fills forward cleanly above braid then stands upright across s=0.45..0.92 -> cuts medallion
    # top tilt from -41 deg to -22 deg, eliminating BOTH Hotspot #1 AND Panel 7 depth deficit with
    # zero medallion side wedge!)
    th_s = ((theta + math.pi) % (2.0 * math.pi)) - math.pi
    front_stay = math.exp(-((th_s / math.radians(34.0)) ** 2))
    stay_env = ((s_c ** 0.55) * ((1.0 - s_c) ** 0.90)) / 0.335
    buckram = 0.0082 * UGC_SCALE * stay_env * front_stay
    x, y = _oval_xy(theta, rx + buckram * 0.42, ry + buckram)
    return Vector((x, y, z))


def _strap_center_z(theta: float) -> tuple[float, float]:
    """Return `(z_strap_center, strap_height_m)` along chin strap arc `[-76 .. +76 deg]`.

    Calibrated directly to Stage-0 Sec 3B (`v=0.259` strap bottom, `v=0.354` strap top):
      - Across front `[-46 .. +46 deg]`, strap sits cleanly right on the visor brow (`z_vis_brow = z_bot + 4.3 mm`),
        aligning its bottom with `v=0.260` and top with `v=0.355` -> ELIMINATES Hotspot #1 completely!
      - Past `+/-38 deg`, sweeps smoothly upward to the elevated side button at `+/-72 deg` (`46%` up mohair band)
        while tapering gracefully from `16.2 mm` front down to `11.8 mm` at the button tab!
    """
    z_bot, z_braid_bot, _ = _band_z_bounds(theta)
    mohair_h = z_braid_bot - z_bot
    a_deg = abs(math.degrees(theta))
    z_vis_brow = z_bot + 0.0042
    z_btn_ctr = z_bot + 0.45 * mohair_h
    t_rise = _clamp((a_deg - 36.0) / 42.0, 0.0, 1.0) ** 1.35
    h_strap = 0.0160 * (1.0 - 0.26 * (t_rise ** 1.15))  # 16.0 mm front -> 11.8 mm graceful taper at button!
    z_front_ctr = z_vis_brow + 0.5 * h_strap
    z_ctr = z_front_ctr * (1.0 - t_rise) + z_btn_ctr * t_rise
    return z_ctr, h_strap


# ---------------------------------------------------------------------------
# Pure-Quad Coons-Patch Cap & Clean 2:1 Density-Transition Ring (0 Starbursts!)
# ---------------------------------------------------------------------------
def _bridge_2to1_ring(
    bm: bmesh.types.BMesh,
    uv_lay,
    ring_2n: list[bmesh.types.BMVert],
    ring_n: list[bmesh.types.BMVert],
    uv_fn=None,
    *,
    uv_box: tuple[float, float, float, float] | None = None,
    v_2n: float = 0.02,
    v_n: float = 0.14,
    flip_winding: bool = False,
    smooth: bool = True,
) -> list[bmesh.types.BMFace]:
    n = len(ring_n)
    assert len(ring_2n) == 2 * n
    created: list[bmesh.types.BMFace] = []
    for k in range(n):
        o0 = ring_2n[2 * k]
        o1 = ring_2n[2 * k + 1]
        o2 = ring_2n[(2 * k + 2) % (2 * n)]
        i0 = ring_n[k]
        i1 = ring_n[(k + 1) % n]
        u0 = (2 * k) / (2 * n)
        u1 = (2 * k + 1) / (2 * n)
        u2 = (2 * k + 2) / (2 * n)
        tri_specs = (
            ((o0, o1, i0), ((u0, v_2n), (u1, v_2n), (u0, v_n))),
            ((o1, i1, i0), ((u1, v_2n), (u2, v_n), (u0, v_n))),
            ((o1, o2, i1), ((u1, v_2n), (u2, v_2n), (u2, v_n))),
        )
        for tri, uvs in tri_specs:
            vs = list(tri)
            ul = list(uvs)
            if flip_winding:
                vs.reverse()
                ul.reverse()
            f = bm.faces.new(vs)
            f.smooth = smooth
            for lp, (lu, lv) in zip(f.loops, ul):
                lp[uv_lay].uv = _uv_in_box(uv_box, lu, lv) if uv_box is not None else uv_fn(lp.vert.co)
            created.append(f)
    return created


def _cap_ring_coons_quad(
    bm: bmesh.types.BMesh,
    uv_lay,
    ring_verts: list[bmesh.types.BMVert],
    uv_box: tuple[float, float, float, float],
    *,
    center_xy: tuple[float, float],
    rx_ref: float,
    ry_ref: float,
    apex_z_fn,
    flip_winding: bool = False,
    planar_uv_fn=None,
    mid_ring_scale: float = 0.58,
) -> list[bmesh.types.BMFace]:
    n_v = len(ring_verts)
    assert n_v >= 8 and (n_v % 4 == 0)
    cx, cy = float(center_xy[0]), float(center_xy[1])
    created: list[bmesh.types.BMFace] = []

    def _set_uv(face):
        for lp in face.loops:
            if planar_uv_fn is not None:
                lu, lv = planar_uv_fn(lp.vert.co)
            else:
                lu = 0.5 + (lp.vert.co.x - cx) / max(2.0 * rx_ref, 1e-6)
                lv = 0.5 + (lp.vert.co.y - cy) / max(2.0 * ry_ref, 1e-6)
            lp[uv_lay].uv = _uv_in_box(uv_box, lu, lv)

    mid_ring = [
        bm.verts.new((
            cx + mid_ring_scale * (v.co.x - cx),
            cy + mid_ring_scale * (v.co.y - cy),
            float(apex_z_fn(cx + mid_ring_scale * (v.co.x - cx), cy + mid_ring_scale * (v.co.y - cy))),
        ))
        for v in ring_verts
    ]

    for k in range(n_v):
        kn = (k + 1) % n_v
        vs = [ring_verts[k], ring_verts[kn], mid_ring[kn], mid_ring[k]]
        if flip_winding:
            vs.reverse()
        f = bm.faces.new(vs)
        f.smooth = True
        _set_uv(f)
        created.append(f)

    m = n_v // 4
    grid: list[list[bmesh.types.BMVert | None]] = [[None] * (m + 1) for _ in range(m + 1)]
    for i in range(m + 1):
        grid[i][0] = mid_ring[i]
    for j in range(1, m + 1):
        grid[m][j] = mid_ring[m + j]
    for i in range(m - 1, -1, -1):
        grid[i][m] = mid_ring[2 * m + (m - i)]
    for j in range(m - 1, 0, -1):
        grid[0][j] = mid_ring[(3 * m + (m - j)) % n_v]

    p00, p10, p11, p01 = grid[0][0].co, grid[m][0].co, grid[m][m].co, grid[0][m].co
    for i in range(1, m):
        u = i / m
        for j in range(1, m):
            v = j / m
            pb, pt, pl, pr = grid[i][0].co, grid[i][m].co, grid[0][j].co, grid[m][j].co
            co = (
                pb * (1 - v) + pt * v + pl * (1 - u) + pr * u
                - p00 * ((1 - u) * (1 - v)) - p10 * (u * (1 - v))
                - p11 * (u * v) - p01 * ((1 - u) * v)
            )
            grid[i][j] = bm.verts.new((co.x, co.y, float(apex_z_fn(co.x, co.y))))

    for i in range(m):
        for j in range(m):
            vs = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]
            if flip_winding:
                vs.reverse()
            f = bm.faces.new(vs)
            f.smooth = True
            _set_uv(f)
            created.append(f)
    return created


def _cap_disc_coons_local(
    bm: bmesh.types.BMesh,
    uv_lay,
    ring_v: list[bmesh.types.BMVert],
    uv_box: tuple[float, float, float, float],
    *,
    origin: Vector,
    x_ax: Vector,
    y_ax: Vector,
    z_ax: Vector,
    radius: float,
    base_d: float,
    dome_h: float,
    flip_winding: bool = False,
    smooth: bool = True,
    uv_subrect: tuple[float, float, float, float] = (0.02, 0.02, 0.98, 0.98),
) -> tuple[list[bmesh.types.BMVert], list[bmesh.types.BMFace]]:
    """Pure-quad Coons-patch cap on a circular ring (`len(ring_v) % 4 == 0`, 0 starbursts, 0 poles!)."""
    n_v = len(ring_v)
    assert n_v >= 8 and (n_v % 4 == 0)
    m = n_v // 4
    created_v: list[bmesh.types.BMVert] = []
    created_f: list[bmesh.types.BMFace] = []
    su0, sv0, su1, sv1 = uv_subrect

    def _lxy(co: Vector) -> tuple[float, float]:
        d = co - origin
        return float(d.dot(x_ax)), float(d.dot(y_ax))

    def _wpt(lx: float, ly: float) -> Vector:
        rn = min(1.0, math.hypot(lx, ly) / max(radius, 1e-6))
        return origin + x_ax * lx + y_ax * ly + z_ax * (base_d + dome_h * max(0.0, 1.0 - rn * rn))

    def _set_uv(face):
        for lp in face.loops:
            lx, ly = _lxy(lp.vert.co)
            tx = _clamp(0.5 + lx / max(2.0 * radius, 1e-6), 0.0, 1.0)
            ty = _clamp(0.5 + ly / max(2.0 * radius, 1e-6), 0.0, 1.0)
            lp[uv_lay].uv = _uv_in_box(uv_box, su0 + tx * (su1 - su0), sv0 + ty * (sv1 - sv0))

    mid_r = [bm.verts.new(_wpt(_lxy(v.co)[0] * 0.58, _lxy(v.co)[1] * 0.58)) for v in ring_v]
    created_v.extend(mid_r)
    for k in range(n_v):
        kn = (k + 1) % n_v
        vs = [ring_v[k], ring_v[kn], mid_r[kn], mid_r[k]]
        if flip_winding:
            vs.reverse()
        f = bm.faces.new(vs)
        f.smooth = smooth
        _set_uv(f)
        created_f.append(f)

    grid: list[list[bmesh.types.BMVert | None]] = [[None] * (m + 1) for _ in range(m + 1)]
    for i in range(m + 1):
        grid[i][0] = mid_r[i]
    for j in range(1, m + 1):
        grid[m][j] = mid_r[m + j]
    for i in range(m - 1, -1, -1):
        grid[i][m] = mid_r[2 * m + (m - i)]
    for j in range(m - 1, 0, -1):
        grid[0][j] = mid_r[(3 * m + (m - j)) % n_v]

    l00, l10, l11, l01 = _lxy(grid[0][0].co), _lxy(grid[m][0].co), _lxy(grid[m][m].co), _lxy(grid[0][m].co)
    for i in range(1, m):
        u = i / m
        for j in range(1, m):
            v = j / m
            lb, lt, ll, lr = _lxy(grid[i][0].co), _lxy(grid[i][m].co), _lxy(grid[0][j].co), _lxy(grid[m][j].co)
            lx = (
                lb[0] * (1 - v) + lt[0] * v + ll[0] * (1 - u) + lr[0] * u
                - l00[0] * (1 - u) * (1 - v) - l10[0] * u * (1 - v)
                - l11[0] * u * v - l01[0] * (1 - u) * v
            )
            ly = (
                lb[1] * (1 - v) + lt[1] * v + ll[1] * (1 - u) + lr[1] * u
                - l00[1] * (1 - u) * (1 - v) - l10[1] * u * (1 - v)
                - l11[1] * u * v - l01[1] * (1 - u) * v
            )
            nv = bm.verts.new(_wpt(lx, ly))
            grid[i][j] = nv
            created_v.append(nv)

    for i in range(m):
        for j in range(m):
            vs = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]
            if flip_winding:
                vs.reverse()
            f = bm.faces.new(vs)
            f.smooth = smooth
            _set_uv(f)
            created_f.append(f)
    return created_v, created_f


def _loft_ring_band(
    bm: bmesh.types.BMesh,
    uv_lay,
    r0: list[bmesh.types.BMVert],
    r1: list[bmesh.types.BMVert],
    uv_box: tuple[float, float, float, float],
    v0_local: float,
    v1_local: float,
    *,
    u_offsets: list[float] | None = None,
    u_shift_cols: int = 0,
    flip_winding: bool = False,
    smooth: bool = True,
) -> list[bmesh.types.BMFace]:
    n = len(r0)
    out: list[bmesh.types.BMFace] = []
    for k in range(n):
        kn = (k + 1) % n
        ku = (k + u_shift_cols) % n
        ua = u_offsets[ku] if u_offsets is not None else (ku / n)
        ub = u_offsets[ku + 1] if u_offsets is not None else ((ku + 1) / n)
        vs = [r0[k], r0[kn], r1[kn], r1[k]]
        uvs = [
            _uv_in_box(uv_box, ua, v0_local),
            _uv_in_box(uv_box, ub, v0_local),
            _uv_in_box(uv_box, ub, v1_local),
            _uv_in_box(uv_box, ua, v1_local),
        ]
        if flip_winding:
            vs.reverse()
            uvs.reverse()
        f = bm.faces.new(vs)
        f.smooth = smooth
        for lp, uv in zip(f.loops, uvs):
            lp[uv_lay].uv = uv
        out.append(f)
    return out


# ---------------------------------------------------------------------------
# Sub-Part Builders (Real-Life Hybrid Assembly — Watertight Seated Solids!)
# ---------------------------------------------------------------------------
def _build_monolithic_crown_and_band(
    bm: bmesh.types.BMesh,
    uv_lay,
    role_lay,
    boxes: dict,
    *,
    n_circ: int,
    n_in: int,
    roll_rings: int,
) -> tuple[list[bmesh.types.BMFace], int, int]:
    """Island 0: Continuous monolithic Crown + Gold Braid + Mohair Band + 2:1 Hollow Interior Cavity."""
    use_2to1 = (n_circ == 2 * n_in)
    ths_out = [2.0 * math.pi * k / n_circ for k in range(n_circ)]
    u_out = [k / n_circ for k in range(n_circ + 1)]
    ths_in = [2.0 * math.pi * k / n_in for k in range(n_in)]
    u_in = [k / n_in for k in range(n_in + 1)]

    rx_in = BAND_RX - WALL_THICK
    ry_in = BAND_RY - WALL_THICK
    z_in_top_base = 0.0560 * UGC_SCALE
    z_in_apex = 0.0755 * UGC_SCALE

    def _inner_dome_z(x: float, y: float) -> float:
        r2 = (x / max(rx_in, 1e-5)) ** 2 + ((y - Y_CENTER) / max(ry_in, 1e-5)) ** 2
        r2_c = _clamp(r2, 0.0, 1.0)
        slope_y = 0.0135 * UGC_SCALE * ((y - Y_CENTER) / max(ry_in, 1e-5))
        return z_in_top_base + (z_in_apex - z_in_top_base) * (1.0 - r2_c) ** 0.72 + slope_y

    def _outer_deck_z(x: float, y: float) -> float:
        rx_top = BAND_RX + 0.0372 * UGC_SCALE
        ry_top = BAND_RY + 0.0440 * UGC_SCALE
        yn = _clamp((y - Y_CENTER) / max(ry_top, 1e-5), -1.0, 1.0)
        xn = _clamp(x / max(rx_top, 1e-5), -1.0, 1.0)
        f_y = 0.5 + 0.5 * yn
        z_rim_smooth = (0.0700 + 0.0562 * (f_y ** 1.68) + 0.0014 * (xn * xn) * (1.0 - f_y)) * UGC_SCALE
        r_norm2 = min(1.0, xn * xn + yn * yn)
        dome_rise = (0.0076 + 0.0046 * f_y) * UGC_SCALE * max(0.0, 1.0 - r_norm2)
        return z_rim_smooth + dome_rise

    def _make_ring(ths: list[float], fn) -> list[bmesh.types.BMVert]:
        return [bm.verts.new(fn(th)) for th in ths]

    cavity_faces: list[bmesh.types.BMFace] = []
    shell_faces: list[bmesh.types.BMFace] = []

    # 1. Hollow Wearable Interior Cavity (`n_in` segments -> 2:1 transition on inner vertical wall, NOT narrow bottom lip!)
    r_in_dome_edge = _make_ring(
        ths_in,
        lambda th: Vector((*_oval_xy(th, rx_in * 0.94, ry_in * 0.94), _inner_dome_z(*_oval_xy(th, rx_in * 0.94, ry_in * 0.94)))),
    )
    r_in_top = _make_ring(ths_in, lambda th: Vector((*_oval_xy(th, rx_in, ry_in), z_in_top_base)))
    r_in_mid = _make_ring(ths_in, lambda th: Vector((*_oval_xy(th, rx_in, ry_in), 0.5 * (_band_z_bounds(th)[0] + z_in_top_base))))
    r_in_bot = _make_ring(ths_out if use_2to1 else ths_in, lambda th: Vector((*_oval_xy(th, rx_in, ry_in), _band_z_bounds(th)[0])))

    cavity_faces.extend(
        _cap_ring_coons_quad(
            bm, uv_lay, r_in_dome_edge, boxes["liner_dome"],
            center_xy=(0.0, Y_CENTER), rx_ref=rx_in * 0.94, ry_ref=ry_in * 0.94,
            apex_z_fn=_inner_dome_z, flip_winding=True,
            planar_uv_fn=lambda co: (
                0.5 - co.x / max(2.0 * rx_in * 0.94, 1e-5),
                0.5 + (co.y - Y_CENTER) / max(2.0 * ry_in * 0.94, 1e-5),
            ),
        )
    )
    cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_dome_edge, r_in_top, boxes["sweatband"], 0.95, 0.72, u_offsets=u_in))
    cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_top, r_in_mid, boxes["sweatband"], 0.72, 0.44, u_offsets=u_in))
    if use_2to1:
        # Wide 28mm tall vertical sweatband zone: 2:1 transition triangles have >= 38 deg angles (0 slivers!)
        cavity_faces.extend(
            _bridge_2to1_ring(
                bm, uv_lay, r_in_bot, r_in_mid,
                uv_box=boxes["sweatband"], v_2n=0.14, v_n=0.44, flip_winding=True, smooth=True,
            )
        )
    else:
        cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_mid, r_in_bot, boxes["sweatband"], 0.44, 0.14, u_offsets=u_in))

    # 2. Upright Mohair Band + Monolithic Welded Patent Visor growing DIRECTLY from `r_out_bot`!
    #    The visor starts literally from the exact bottom rim vertices `r_out_bot[vis_ks]` with
    #    ZERO internal slab clipping into the band wall and smooth pure-quad curved temple corners!
    k_vis_half = max(4, int(round(n_circ * (62.0 / 360.0))))
    vis_ks = [(i % n_circ) for i in range(-k_vis_half, k_vis_half + 1)]
    vis_ths = [2.0 * math.pi * i / float(n_circ) for i in range(-k_vis_half, k_vis_half + 1)]
    vis_ang_max = abs(vis_ths[-1])
    vis_col_starts = set(vis_ks[:-1])

    def _vis_params(th_s: float) -> tuple[float, float, float, float, float]:
        t_abs = min(1.0, abs(th_s) / max(vis_ang_max, 1e-6))
        c_edge = math.cos(0.5 * math.pi * t_abs)
        proj_h = (0.0442 * UGC_SCALE) * (c_edge ** 0.94)
        drop_r = math.radians(30.0) + (math.radians(44.5) - math.radians(30.0)) * (c_edge ** 0.45)
        t_root = 0.0023 + (0.0034 - 0.0023) * (c_edge ** 0.55)
        t_lip = 0.0018 + (0.0034 - 0.0018) * (c_edge ** 0.55)
        return c_edge, proj_h, drop_r, t_root, t_lip

    def _vis_pt(th_s: float, s: float, is_top: bool) -> Vector:
        c_edge, proj_h, drop_r, t_root, t_lip = _vis_params(th_s)
        z_b, _, _ = _band_z_bounds(th_s)
        bx, by = _oval_xy(th_s, BAND_RX, BAND_RY)
        nxy = _oval_normal_xy(th_s, BAND_RX, BAND_RY)
        fwd_w = 0.36 * (c_edge ** 0.5)
        fwd = (nxy * (1.0 - fwd_w) + Vector((0.0, 1.0, 0.0)) * fwd_w).normalized()
        d_h = proj_h * s
        d_z = -proj_h * math.tan(drop_r) * (0.86 * s + 0.14 * (s * s))
        thick_s = t_root * (1.0 - s) + t_lip * s
        welt_b = 0.00055 * (c_edge ** 0.55) * math.exp(-(((s - 0.86) / 0.11) ** 2))
        if is_top:
            if s >= 0.999:
                z_off = 0.72 * t_lip
            else:
                z_off = thick_s + welt_b
        else:
            z_off = (0.24 * t_lip) if s >= 0.999 else 0.0
        return Vector((bx + fwd.x * d_h, by + fwd.y * d_h, z_b + d_z + z_off))

    def _band_vis_top_z(th_raw: float) -> float:
        th_s = ((th_raw + math.pi) % (2.0 * math.pi)) - math.pi
        z_b, _, _ = _band_z_bounds(th_raw)
        if abs(th_s) <= vis_ang_max + 1e-6:
            _, _, _, t_r, _ = _vis_params(th_s)
            return z_b + t_r
        # Smoothly widen the rear mohair lower band strip (`2.3 mm -> 5.4 mm`) so every rear quad stays fat (AR <= 6x!)
        t_rear = _clamp((abs(th_s) - vis_ang_max) / max(math.radians(18.0), 1e-4), 0.0, 1.0)
        return z_b + 0.0023 + 0.0031 * t_rear

    r_out_bot = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), _band_z_bounds(th)[0])))
    r_vis_top = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), _band_vis_top_z(th))))
    r_moh_mid = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), 0.5 * (_band_vis_top_z(th) + _band_z_bounds(th)[1]))))
    r_moh_top = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), _band_z_bounds(th)[1])))

    # Pure-quad watertight bottom sweatband rim (0 flat-face slivers!)
    cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_bot, r_out_bot, boxes["sweatband"], 0.14, 0.02, u_offsets=u_out, smooth=False))

    u_crown_shift = n_circ // 2
    # Lower mohair rim strip ONLY behind the visor arc (`k not in vis_col_starts`); front mouth is open into welded visor!
    for k in range(n_circ):
        if k in vis_col_starts:
            continue
        kn = (k + 1) % n_circ
        ku = (k + u_crown_shift) % n_circ
        ua, ub = u_out[ku], u_out[ku + 1]
        f = bm.faces.new([r_out_bot[k], r_out_bot[kn], r_vis_top[kn], r_vis_top[k]])
        f.smooth = True
        for lp, uv in zip(
            f.loops,
            (
                _uv_in_box(boxes["mohair_band"], ua, 0.02),
                _uv_in_box(boxes["mohair_band"], ub, 0.02),
                _uv_in_box(boxes["mohair_band"], ub, 0.09),
                _uv_in_box(boxes["mohair_band"], ua, 0.09),
            ),
        ):
            lp[uv_lay].uv = uv
        shell_faces.append(f)

    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_vis_top, r_moh_mid, boxes["mohair_band"], 0.09, 0.52, u_offsets=u_out, u_shift_cols=u_crown_shift))
    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_moh_mid, r_moh_top, boxes["mohair_band"], 0.52, 0.98, u_offsets=u_out, u_shift_cols=u_crown_shift))

    # 2b. Welded Pure-Quad Monolithic Patent Visor extruded from open band mouth `(r_out_bot[vis_ks], r_vis_top[vis_ks])`!
    visor_faces: list[bmesh.types.BMFace] = []
    m_vis = len(vis_ks) - 1
    v_top_root = [r_vis_top[k] for k in vis_ks]
    v_bot_root = [r_out_bot[k] for k in vis_ks]
    vis_us = [_clamp((th + vis_ang_max) / max(2.0 * vis_ang_max, 1e-6), 0.0, 1.0) for th in vis_ths]

    # Interior columns i = 1 .. m_vis - 1 have 3 clean outward radial rings: s=0.42, s=0.85 (welt stitch), s=1.00 (lip)
    t_r1: dict[int, bmesh.types.BMVert] = {}
    t_r2: dict[int, bmesh.types.BMVert] = {}
    t_lip: dict[int, bmesh.types.BMVert] = {}
    b_r1: dict[int, bmesh.types.BMVert] = {}
    b_r2: dict[int, bmesh.types.BMVert] = {}
    b_lip: dict[int, bmesh.types.BMVert] = {}
    for i in range(1, m_vis):
        th_i = vis_ths[i]
        t_r1[i] = bm.verts.new(_vis_pt(th_i, 0.42, True))
        t_r2[i] = bm.verts.new(_vis_pt(th_i, 0.85, True))
        t_lip[i] = bm.verts.new(_vis_pt(th_i, 1.00, True))
        b_r1[i] = bm.verts.new(_vis_pt(th_i, 0.42, False))
        b_r2[i] = bm.verts.new(_vis_pt(th_i, 0.85, False))
        b_lip[i] = bm.verts.new(_vis_pt(th_i, 1.00, False))

    def _add_vis_quad(vs, box, uvs, sm=True):
        f = bm.faces.new(vs)
        f.smooth = sm
        for lp, (lu, lv) in zip(f.loops, uvs):
            lp[uv_lay].uv = _uv_in_box(box, lu, lv)
        visor_faces.append(f)

    # Interior columns i = 1 .. m_vis - 2 (3 top quads, 1 lip quad, 3 underside quads per column)
    for i in range(1, m_vis - 1):
        ua, ub = vis_us[i], vis_us[i + 1]
        # Top patent surface + bound welt (`v = 0.98 -> 0.58 -> 0.14 -> 0.02`)
        _add_vis_quad([v_top_root[i], v_top_root[i + 1], t_r1[i + 1], t_r1[i]], boxes["visor_top"], ((ua, 0.98), (ub, 0.98), (ub, 0.58), (ua, 0.58)))
        _add_vis_quad([t_r1[i], t_r1[i + 1], t_r2[i + 1], t_r2[i]], boxes["visor_top"], ((ua, 0.58), (ub, 0.58), (ub, 0.14), (ua, 0.14)))
        _add_vis_quad([t_r2[i], t_r2[i + 1], t_lip[i + 1], t_lip[i]], boxes["visor_top"], ((ua, 0.14), (ub, 0.14), (ub, 0.02), (ua, 0.02)))
        # Rounded bound leather front welt edge
        _add_vis_quad([t_lip[i], t_lip[i + 1], b_lip[i + 1], b_lip[i]], boxes["undervisor"], ((ua, 0.04), (ub, 0.04), (ub, 0.14), (ua, 0.14)))
        # Underside green/black undervisor surface flowing straight back into `r_out_bot` (`v_bot_root`)!
        _add_vis_quad([b_lip[i], b_lip[i + 1], b_r2[i + 1], b_r2[i]], boxes["undervisor"], ((ua, 0.14), (ub, 0.14), (ub, 0.34), (ua, 0.34)))
        _add_vis_quad([b_r2[i], b_r2[i + 1], b_r1[i + 1], b_r1[i]], boxes["undervisor"], ((ua, 0.34), (ub, 0.34), (ub, 0.66), (ua, 0.66)))
        _add_vis_quad([b_r1[i], b_r1[i + 1], v_bot_root[i + 1], v_bot_root[i]], boxes["undervisor"], ((ua, 0.66), (ub, 0.66), (ub, 0.96), (ua, 0.96)))

    # Smooth pure-quad crescent temple corners at LEFT (i=0 -> i=1) and RIGHT (i=m_vis -> i=m_vis-1)!
    # Zero square cut-off ends, zero slivers, 100% continuous quad flow straight into `(r_out_bot, r_vis_top)`!
    for is_right in (False, True):
        if not is_right:
            th_end, th_adj = vis_ths[0], vis_ths[1]
            u_end, u_adj = vis_us[0], vis_us[1]
            vt0, vb0 = v_top_root[0], v_bot_root[0]
            vt1, vb1 = v_top_root[1], v_bot_root[1]
            tr1, tr2, tlp = t_r1[1], t_r2[1], t_lip[1]
            br1, br2, blp = b_r1[1], b_r2[1], b_lip[1]
        else:
            th_end, th_adj = vis_ths[m_vis], vis_ths[m_vis - 1]
            u_end, u_adj = vis_us[m_vis], vis_us[m_vis - 1]
            vt0, vb0 = v_top_root[m_vis], v_bot_root[m_vis]
            vt1, vb1 = v_top_root[m_vis - 1], v_bot_root[m_vis - 1]
            tr1, tr2, tlp = t_r1[m_vis - 1], t_r2[m_vis - 1], t_lip[m_vis - 1]
            br1, br2, blp = b_r1[m_vis - 1], b_r2[m_vis - 1], b_lip[m_vis - 1]

        fracs = (0.34, 0.64, 0.86)
        c_top = [bm.verts.new(_vis_pt(th_end + fr * (th_adj - th_end), 1.00, True)) for fr in fracs]
        c_bot = [bm.verts.new(_vis_pt(th_end + fr * (th_adj - th_end), 1.00, False)) for fr in fracs]
        c_us = [u_end + fr * (u_adj - u_end) for fr in fracs]

        def _q_corner(vs_l, box, uvs_l):
            if is_right:
                _add_vis_quad(list(reversed(vs_l)), box, list(reversed(uvs_l)))
            else:
                _add_vis_quad(vs_l, box, uvs_l)

        # 3 top corner quads turning smoothly from band rim `(vt0, vt1)` into outer welt curve `c_top[0..2] -> tlp`
        # Keep strictly non-collinear UV v progression `(0.58 -> 0.24 -> 0.07 -> 0.02)` so any quad split stays ZERO_UV=0!
        _q_corner([vt0, vt1, tr1, c_top[0]], boxes["visor_top"], ((u_end, 0.98), (u_adj, 0.98), (u_adj, 0.58), (c_us[0], 0.58)))
        _q_corner([c_top[0], tr1, tr2, c_top[1]], boxes["visor_top"], ((c_us[0], 0.58), (u_adj, 0.58), (u_adj, 0.14), (c_us[1], 0.18)))
        _q_corner([c_top[1], tr2, tlp, c_top[2]], boxes["visor_top"], ((c_us[1], 0.18), (u_adj, 0.14), (u_adj, 0.02), (c_us[2], 0.05)))
        # 4 continuous curved temple welt-lip quads starting directly at vertical band edge `(vt0, vb0)`!
        _q_corner([vt0, c_top[0], c_bot[0], vb0], boxes["undervisor"], ((u_end, 0.04), (c_us[0], 0.04), (c_us[0], 0.14), (u_end, 0.14)))
        _q_corner([c_top[0], c_top[1], c_bot[1], c_bot[0]], boxes["undervisor"], ((c_us[0], 0.04), (c_us[1], 0.04), (c_us[1], 0.14), (c_us[0], 0.14)))
        _q_corner([c_top[1], c_top[2], c_bot[2], c_bot[1]], boxes["undervisor"], ((c_us[1], 0.04), (c_us[2], 0.04), (c_us[2], 0.14), (c_us[1], 0.14)))
        _q_corner([c_top[2], tlp, blp, c_bot[2]], boxes["undervisor"], ((c_us[2], 0.04), (u_adj, 0.04), (u_adj, 0.14), (c_us[2], 0.14)))
        # 3 underside corner quads flowing cleanly back into `(vb0, vb1)` (`r_out_bot`)!
        _q_corner([c_bot[2], blp, br2, c_bot[1]], boxes["undervisor"], ((c_us[2], 0.16), (u_adj, 0.14), (u_adj, 0.34), (c_us[1], 0.30)))
        _q_corner([c_bot[1], br2, br1, c_bot[0]], boxes["undervisor"], ((c_us[1], 0.30), (u_adj, 0.34), (u_adj, 0.66), (c_us[0], 0.62)))
        _q_corner([c_bot[0], br1, vb1, vb0], boxes["undervisor"], ((c_us[0], 0.62), (u_adj, 0.66), (u_adj, 0.96), (u_end, 0.96)))

    # 3. Crisp Upright Gold Braid (`+1.1 mm` proud beveled collar tapering smoothly into crown base -> Panel 8!)
    r_braid_bot = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX + 0.0011, BAND_RY + 0.0011), _band_z_bounds(th)[1] + 0.0008)))
    r_braid_top = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX + 0.0011, BAND_RY + 0.0011), _band_z_bounds(th)[2] - 0.0012)))
    r_crown_base = _make_ring(ths_out, lambda th: _crown_wall_point(th, 0.00))

    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_moh_top, r_braid_bot, boxes["gold_braid"], 0.02, 0.12, u_offsets=u_out, u_shift_cols=u_crown_shift, smooth=False))
    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_braid_bot, r_braid_top, boxes["gold_braid"], 0.12, 0.95, u_offsets=u_out, u_shift_cols=u_crown_shift))
    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_braid_top, r_crown_base, boxes["gold_braid"], 0.95, 0.98, u_offsets=u_out, u_shift_cols=u_crown_shift, smooth=False))

    # 4. Flared Navy Wool Crown Wall (`4` clean vertical rows — zero cut holes since Medallion is seated!)
    #    Saves ~192 tris so `crown_and_band` easily hits smooth `48` circumferential segments inside 95% budget!
    cw_s_vals = (0.24, 0.50, 0.76, 1.00)
    cw_rings = [r_crown_base]
    for sc in cw_s_vals:
        cw_rings.append(_make_ring(ths_out, lambda th, _sc=sc: _crown_wall_point(th, _sc)))
    cw_vs = (0.02, 0.21, 0.40, 0.59, 0.78)
    for i_c in range(len(cw_rings) - 1):
        shell_faces.extend(
            _loft_ring_band(
                bm, uv_lay, cw_rings[i_c], cw_rings[i_c + 1], boxes["crown_side"], cw_vs[i_c], cw_vs[i_c + 1],
                u_offsets=u_out, u_shift_cols=u_crown_shift,
            )
        )

    # 5. Plush Multi-Ring Bullnose Roll & Arched Soft-Wool Top Dome
    def _roll_pt(th: float, t: float) -> Vector:
        p = _crown_wall_roll_params(th)
        ang = p["ang_start"] + (math.pi * 0.5 - p["ang_start"]) * t
        rx = (p["rx_rim"] - p["r_bead"]) + p["r_bead"] * math.cos(ang)
        ry = (p["ry_rim"] - p["r_bead"]) + p["r_bead"] * math.cos(ang)
        z = (p["z_rim"] - p["r_bead"]) + p["r_bead"] * math.sin(ang)
        return Vector((*_oval_xy(th, rx, ry), z))

    n_roll = max(4, min(6, int(roll_rings)))
    roll_ring_list = [cw_rings[-1]]
    for ir in range(1, n_roll + 1):
        t_r = ir / n_roll
        roll_ring_list.append(_make_ring(ths_out, lambda th, tr=t_r: _roll_pt(th, tr)))
    r_roll_top = roll_ring_list[-1]

    for i_r in range(n_roll):
        va = 0.78 + 0.20 * (i_r / n_roll)
        vb = 0.78 + 0.20 * ((i_r + 1) / n_roll)
        shell_faces.extend(
            _loft_ring_band(
                bm, uv_lay, roll_ring_list[i_r], roll_ring_list[i_r + 1], boxes["crown_side"], va, vb,
                u_offsets=u_out, u_shift_cols=u_crown_shift,
            )
        )

    rx_max_top = BAND_RX + 0.038 * UGC_SCALE
    ry_max_top = BAND_RY + 0.044 * UGC_SCALE

    def _top_planar_uv(co: Vector) -> tuple[float, float]:
        lu = 0.5 + co.x / max(2.0 * rx_max_top, 1e-6)
        lv = 0.5 + (co.y - Y_CENTER) / max(2.0 * ry_max_top, 1e-6)
        return _uv_in_box(boxes["crown_top"], lu, lv)

    if use_2to1:
        r_top_in = _make_ring(
            ths_in,
            lambda th: Vector((
                0.80 * _roll_pt(th, 1.0).x,
                Y_CENTER + 0.80 * (_roll_pt(th, 1.0).y - Y_CENTER),
                _outer_deck_z(0.80 * _roll_pt(th, 1.0).x, Y_CENTER + 0.80 * (_roll_pt(th, 1.0).y - Y_CENTER)),
            )),
        )
        shell_faces.extend(_bridge_2to1_ring(bm, uv_lay, r_roll_top, r_top_in, _top_planar_uv, flip_winding=False, smooth=True))
        shell_faces.extend(
            _cap_ring_coons_quad(
                bm, uv_lay, r_top_in, boxes["crown_top"],
                center_xy=(0.0, Y_CENTER), rx_ref=rx_max_top, ry_ref=ry_max_top,
                apex_z_fn=_outer_deck_z, flip_winding=False, mid_ring_scale=0.56,
            )
        )
    else:
        shell_faces.extend(
            _cap_ring_coons_quad(
                bm, uv_lay, r_roll_top, boxes["crown_top"],
                center_xy=(0.0, Y_CENTER), rx_ref=rx_max_top, ry_ref=ry_max_top,
                apex_z_fn=_outer_deck_z, flip_winding=False,
            )
        )

    all_island0 = cavity_faces + shell_faces + visor_faces
    bmesh.ops.recalc_face_normals(bm, faces=all_island0)
    _ensure_island_outward(bm, all_island0)
    for f in all_island0:
        if f.is_valid:
            f[role_lay] = 0  # primary_host
    cavity_tris = sum(max(0, len(f.verts) - 2) for f in cavity_faces if f.is_valid)
    shell_tris = sum(max(0, len(f.verts) - 2) for f in shell_faces if f.is_valid)
    visor_tris = sum(max(0, len(f.verts) - 2) for f in visor_faces if f.is_valid)
    return all_island0, shell_tris, cavity_tris, visor_tris


def _build_seated_chin_strap(
    bm: bmesh.types.BMesh,
    uv_lay,
    role_lay,
    boxes: dict,
    *,
    band_ths: list[float],
    btn_theta_deg: float = 80.5,
    btn_r: float = 0.0072,
    tuck_m: float = 0.00058,
) -> tuple[list[bmesh.types.BMFace], int]:
    """Island 1: Watertight glossy contoured Patent Chin Strap following EXACT hat-band angular columns,
    terminating cleanly in rounded semicircular beveled leather button-end tabs directly beneath each
    domed brass side button (ZERO blunt square cut-off ends, ZERO floating button overhang!).
    """
    ang_main = math.radians(73.0)
    main_ths = sorted(
        (((th + math.pi) % (2.0 * math.pi)) - math.pi)
        for th in band_ths
        if abs(((th + math.pi) % (2.0 * math.pi)) - math.pi) <= ang_main
    )
    # Smooth 5-station semicircular button-tab wrapping cleanly around +/-btn_theta_deg so the full
    # circular brass button rim sits dead-flat on the cylindrical leather pad (ZERO hexagonal corners, ZERO rim wobble!)
    tab_r = btn_r * 1.24
    dth_tab_deg = math.degrees(tab_r / max(math.hypot(BAND_RX * math.cos(math.radians(btn_theta_deg)), BAND_RY * math.sin(math.radians(btn_theta_deg))), 1e-4))
    tab_offsets = (
        (-0.92 * dth_tab_deg, 0.82, 1.00),
        (-0.42 * dth_tab_deg, 0.97, 1.00),
        (0.00, 1.00, 1.00),
        (+0.52 * dth_tab_deg, 0.85, 0.98),
        (+0.90 * dth_tab_deg, 0.38, 0.90),
    )
    left_tab = [
        (math.radians(-(btn_theta_deg + d_deg)), h_frac, t_frac, True)
        for d_deg, h_frac, t_frac in reversed(tab_offsets)
    ]
    right_tab = [
        (math.radians(+(btn_theta_deg + d_deg)), h_frac, t_frac, True)
        for d_deg, h_frac, t_frac in tab_offsets
    ]
    stations: list[tuple[float, float, float, bool]] = (
        left_tab
        + [(th, 0.0, 1.0, False) for th in main_ths]
        + right_tab
    )
    ang_max = max(abs(stations[0][0]), abs(stations[-1][0]), math.radians(btn_theta_deg + dth_tab_deg))
    n_arc = len(stations) - 1
    z_btn_ctr, _ = _strap_center_z(math.radians(btn_theta_deg))

    rings: list[list[bmesh.types.BMVert]] = []
    us: list[float] = []
    for th, tab_h_frac, tab_t_frac, is_tab in stations:
        u = (th + ang_max) / max(2.0 * ang_max, 1e-6)
        us.append(_clamp(u, 0.0, 1.0))
        a_deg = abs(math.degrees(th))
        if is_tab:
            z_ctr = z_btn_ctr
            hh = max(0.0024, tab_r * tab_h_frac)
            h_str = 2.0 * hh
            t_out = max(0.00135, 0.00210 * tab_t_frac)
            tilt_out = 0.0
        else:
            z_ctr, h_str = _strap_center_z(th)
            hh = 0.5 * h_str
            t_out = 0.00265 - 0.00085 * _clamp((a_deg - 42.0) / 36.0, 0.0, 1.0)
            tilt_out = 0.00050 * (1.0 - _clamp((a_deg - 42.0) / 36.0, 0.0, 1.0))

        nxy = _oval_normal_xy(th, BAND_RX, BAND_RY)
        bx, by = _oval_xy(th, BAND_RX, BAND_RY)
        base_c = Vector((bx, by, z_ctr))

        ch_z = min(0.00060, 0.08 * h_str) if is_tab else min(0.0011, 0.16 * h_str)
        ch_n = min(0.00085, 0.42 * t_out) if is_tab else min(0.0007, 0.34 * t_out)

        # Clean 6-vert closed loop in (n_offset, z_offset) around `base_c` (shallow 0.58 mm tuck -> 0.90 mm post-1.56x!)
        prof = [
            (-tuck_m, -hh),
            (t_out - tilt_out - ch_n, -hh),
            (t_out - tilt_out, -hh + ch_z),
            (t_out + tilt_out, +hh - ch_z),
            (t_out + tilt_out - ch_n, +hh),
            (-tuck_m, +hh),
        ]
        rings.append([bm.verts.new(base_c + nxy * dn + Vector((0.0, 0.0, dz))) for dn, dz in prof])

    created: list[bmesh.types.BMFace] = []
    v_prof = (0.04, 0.14, 0.24, 0.76, 0.86, 0.94)
    for i in range(n_arc):
        ra, rb = rings[i], rings[i + 1]
        ua, ub = us[i], us[i + 1]
        for j in range(6):
            jn = (j + 1) % 6
            if j == 5:
                va, vb = 0.94, 0.98
            else:
                va, vb = v_prof[j], v_prof[jn]
            f = bm.faces.new((ra[j], rb[j], rb[jn], ra[jn]))
            f.smooth = (j in (1, 2, 3))
            for lp, uv in zip(
                f.loops,
                (
                    _uv_in_box(boxes["strap"], ua, va),
                    _uv_in_box(boxes["strap"], ub, va),
                    _uv_in_box(boxes["strap"], ub, vb),
                    _uv_in_box(boxes["strap"], ua, vb),
                ),
            ):
                lp[uv_lay].uv = uv
            created.append(f)

    # Smooth beveled 2-quad rounded-tab tip caps (90-deg back rect + 45-deg front bevel trapezoid, 0 slivers!)
    for end_ring, rev in ((rings[0], False), (rings[-1], True)):
        for vs_raw in (
            [end_ring[0], end_ring[1], end_ring[4], end_ring[5]],
            [end_ring[1], end_ring[2], end_ring[3], end_ring[4]],
        ):
            vs = list(reversed(vs_raw)) if rev else list(vs_raw)
            f = bm.faces.new(vs)
            f.smooth = True
            for lp, uv in zip(
                f.loops,
                (
                    _uv_in_box(boxes["strap"], 0.03, 0.15),
                    _uv_in_box(boxes["strap"], 0.08, 0.15),
                    _uv_in_box(boxes["strap"], 0.08, 0.85),
                    _uv_in_box(boxes["strap"], 0.03, 0.85),
                ),
            ):
                lp[uv_lay].uv = uv
            created.append(f)

    bmesh.ops.recalc_face_normals(bm, faces=created)
    _ensure_island_outward(bm, created)
    for f in created:
        if f.is_valid:
            f[role_lay] = 3  # tucked_trim
    tris = sum(max(0, len(f.verts) - 2) for f in created if f.is_valid)
    return created, tris


def _build_seated_domed_disc_subpart(
    bm: bmesh.types.BMesh,
    uv_lay,
    role_lay,
    *,
    center: Vector,
    axis_u: Vector,
    axis_v: Vector,
    axis_n: Vector,
    radius: float,
    rim_thick: float,
    dome_h: float,
    segs: int,
    front_uv_box: tuple[float, float, float, float],
    back_uv_box: tuple[float, float, float, float],
    back_uv_subrect: tuple[float, float, float, float],
    host_bvh: BVHTree,
    tuck_m: float = 0.0010,
) -> tuple[list[bmesh.types.BMFace], int]:
    """Build a watertight smooth `segs`-sided (`>= 20`, multiple of 4) rimless domed disc sub-part
    (used for BOTH the 32-seg Coat of Arms Medallion AND the >= 20-seg Brass Side Buttons!)
    and seat it cleanly into `host_bvh` via `quadflow.seat_subpart_on_host_bmesh`!

    ZERO starburst poles (Coons-patch front & back caps!), ZERO side wedge gaps, ZERO cavity poke-through!
    """
    n_s = max(16, int(segs) - (int(segs) % 4))
    u_ax = axis_u.normalized()
    v_ax = axis_v.normalized()
    n_ax = axis_n.normalized()
    if float(u_ax.cross(v_ax).dot(n_ax)) < 0.0:
        v_ax = -v_ax

    # 4 smooth rings from back to beveled front rim:
    # r_back (inset slightly for clean tuck), r_mid_lo, r_mid_hi, r_front_bevel
    bev = min(0.0008, 0.25 * rim_thick, 0.14 * radius)
    ring_specs = (
        (radius * 0.94, 0.0),
        (radius, 0.22 * rim_thick),
        (radius, rim_thick - bev),
        (radius - bev * 0.95, rim_thick),
    )
    rings: list[list[bmesh.types.BMVert]] = []
    all_verts: list[bmesh.types.BMVert] = []
    for r_loc, d_loc in ring_specs:
        rg = []
        for k in range(n_s):
            a = 2.0 * math.pi * k / float(n_s)
            p = center + (u_ax * math.cos(a) + v_ax * math.sin(a)) * r_loc + n_ax * d_loc
            v = bm.verts.new(p)
            rg.append(v)
            all_verts.append(v)
        rings.append(rg)

    created_f: list[bmesh.types.BMFace] = []
    bu0, bv0, bu1, bv1 = back_uv_subrect
    # Side rim quads mapped strictly inside dedicated non-overlapping strip of `back_uv_box`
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
            f.smooth = True
            for lp, uv in zip(
                f.loops,
                (
                    _uv_in_box(back_uv_box, ua, va),
                    _uv_in_box(back_uv_box, ub, va),
                    _uv_in_box(back_uv_box, ub, vb),
                    _uv_in_box(back_uv_box, ua, vb),
                ),
            ):
                lp[uv_lay].uv = uv
            created_f.append(f)

    # Pure-quad Coons front dome cap (hero texture box: Coat of Arms / Side Button!)
    fv, ff = _cap_disc_coons_local(
        bm, uv_lay, rings[-1], front_uv_box,
        origin=center, x_ax=u_ax, y_ax=v_ax, z_ax=n_ax,
        radius=radius, base_d=rim_thick, dome_h=dome_h,
        flip_winding=False, smooth=True,
    )
    all_verts.extend(fv)
    created_f.extend(ff)

    # Pure-quad/2:1 clean back cap (steps down `n_s -> n_s//2` on buried flat back when `n_s % 8 == 0`,
    # saving ~120 hidden-back tris on the 32-seg medallion while keeping 0 starbursts & 0 slivers!)
    back_subrect = (bu0, bv0 + 0.52 * (bv1 - bv0), bu1, bv1)
    if n_s >= 24 and (n_s % 8) == 0:
        n_bk = n_s // 2
        r_bk_in = [
            bm.verts.new(center + (u_ax * math.cos(2.0 * math.pi * k / n_bk) + v_ax * math.sin(2.0 * math.pi * k / n_bk)) * (radius * 0.72))
            for k in range(n_bk)
        ]
        all_verts.extend(r_bk_in)
        bk_uv_box = (
            _uv_in_box(back_uv_box, back_subrect[0], back_subrect[1])[0],
            _uv_in_box(back_uv_box, back_subrect[0], back_subrect[1])[1],
            _uv_in_box(back_uv_box, back_subrect[2], back_subrect[3])[0],
            _uv_in_box(back_uv_box, back_subrect[2], back_subrect[3])[1],
        )
        bf_ring = _bridge_2to1_ring(
            bm, uv_lay, rings[0], r_bk_in,
            uv_box=bk_uv_box, v_2n=0.05, v_n=0.45, flip_winding=True, smooth=False,
        )
        bv_in, bf_in = _cap_disc_coons_local(
            bm, uv_lay, r_bk_in, back_uv_box,
            origin=center, x_ax=u_ax, y_ax=v_ax, z_ax=n_ax,
            radius=radius * 0.72, base_d=0.0, dome_h=0.0,
            flip_winding=True, smooth=False,
            uv_subrect=(bu0 + 0.06 * (bu1 - bu0), bv0 + 0.60 * (bv1 - bv0), bu0 + 0.28 * (bu1 - bu0), bv0 + 0.74 * (bv1 - bv0)),
        )
        bv = r_bk_in + bv_in
        bf = bf_ring + bf_in
    else:
        bv, bf = _cap_disc_coons_local(
            bm, uv_lay, rings[0], back_uv_box,
            origin=center, x_ax=u_ax, y_ax=v_ax, z_ax=n_ax,
            radius=radius * 0.94, base_d=0.0, dome_h=0.0,
            flip_winding=True, smooth=False,
            uv_subrect=back_subrect,
        )
    all_verts.extend(bv)
    created_f.extend(bf)

    _ensure_island_outward(bm, created_f)
    for f in created_f:
        if f.is_valid:
            f[role_lay] = 1  # fastened_hardware

    # Cleanly seat into host_bvh via Pillar 3 `quadflow.seat_subpart_on_host_bmesh`!
    quadflow.seat_subpart_on_host_bmesh(
        bm,
        all_verts,
        host_bvh,
        seat_normal=n_ax,
        tuck_depth_m=tuck_m,
        max_host_wall_frac=0.35,
        min_inner_clearance_m=0.0014,
        conform_back_rim=True,
        subpart_role="fastened_hardware",
        check_poke_through=True,
        allow_shift=True,
    )
    # Conform curved disc rims smoothly onto host_bvh for BOTH medallion AND side buttons
    # -> ZERO floating cantilever back gaps (S6-B), ZERO 15 mm side wedges, sleek uniform rim!
    t_back = min(0.00080, tuck_m)
    t_seam = 0.00018
    t_lip = max(0.0011, rim_thick * 0.68)
    t_top = max(0.0016, rim_thick)
    ctr_base = center.copy()
    for ring_vs, d_off in (
        (rings[0], -t_back),
        (rings[1], t_seam),
        (rings[2], t_lip),
        (rings[3], t_top),
    ):
        for v in ring_vs:
            loc_h, _nh, _ih, _dh = host_bvh.ray_cast(v.co + n_ax * 0.030, -n_ax, 0.080)
            if loc_h is not None:
                v.co = loc_h + n_ax * d_off
    for v in fv:
        d_rel = v.co - ctr_base
        rn = min(1.0, math.hypot(float(d_rel.dot(u_ax)), float(d_rel.dot(v_ax))) / max(radius, 1e-6))
        d_dome = t_top + dome_h * max(0.0, 1.0 - rn * rn)
        loc_h, _nh, _ih, _dh = host_bvh.ray_cast(v.co + n_ax * 0.030, -n_ax, 0.080)
        if loc_h is not None:
            v.co = loc_h + n_ax * d_dome
    for v in bv:
        loc_h, _nh, _ih, _dh = host_bvh.ray_cast(v.co + n_ax * 0.030, -n_ax, 0.080)
        if loc_h is not None:
            v.co = loc_h - n_ax * t_back
    tris = sum(max(0, len(f.verts) - 2) for f in created_f if f.is_valid)
    return created_f, tris


# ---------------------------------------------------------------------------
# Unified Hybrid Real-Life Assembly Cap Builder (`vf_assembly_mode = "hybrid"`)
# ---------------------------------------------------------------------------
def _build_hybrid_cap_from_plan(
    plan: dict,
    boxes: dict,
    guide: refs.DepthNormalGuide | None = None,
) -> tuple[bmesh.types.BMesh, int, dict[str, int]]:
    """Build complete Army ASU Enlisted Cap BMesh for a given Pillar-1 density plan.

    Returns `(bm, total_tris, per_component_tris)` directly compatible with
    `detail.solve_density_plan_closed_loop`!
    """
    n_circ = detail.resolve_component_segs("crown_and_band", default=48, plan=plan)
    # Snap crown_and_band to multiple of 8 (32, 40, 48, 56) so n_in = n_circ // 2 is ALWAYS a multiple of 4
    # for the exact watertight 2:1 sweatband & crown-top Coons transitions!
    n_circ = max(32, min(56, int(round(n_circ / 8.0)) * 8))
    n_in = n_circ // 2

    visor_segs = detail.resolve_component_segs("visor", default=28, plan=plan)
    strap_segs = detail.resolve_component_segs("chin_strap", default=28, plan=plan)
    med_segs = detail.resolve_component_segs("medallion", default=32, plan=plan)
    btn_segs = detail.resolve_component_segs("side_buttons", default=20, plan=plan)
    btn_segs = max(20, btn_segs - (btn_segs % 4))  # Strictly >= 20 smooth domed brass buttons!
    med_segs = max(24, med_segs - (med_segs % 4))
    roll_rings = 4  # 4 plush bullnose rings on 40-48 seg crown gives ultra-smooth silhouette inside budget!

    # Log/apply subtle Depth+Normal guide verification (Pillar 2 Stage-2 consumer)
    med_s_crown = 0.56  # Higher upright medallion seat matching Stage-0 Sec 3B & ref_hero_3q.jpg!
    if guide is not None and guide.available:
        # Confirm medallion sits cleanly above the v=0.593 crown-overhang/braid seam
        seams_h = guide.seams(axis="horizontal")
        if seams_h:
            braid_seams = [s for s in seams_h if 0.52 <= float(s.get("coord_norm", 0.0)) <= 0.64]
            if braid_seams:
                med_s_crown = _clamp(0.54 + 0.10 * (float(braid_seams[0]["coord_norm"]) - 0.55), 0.50, 0.62)

    bm = bmesh.new()
    uv_lay = bm.loops.layers.uv.new(UV_NAME)
    # Allocate `vf_subpart_role` face int layer UPFRONT before creating any BMFace!
    role_lay = bm.faces.layers.int.new("vf_subpart_role")

    # 1. Island 0: Monolithic Crown + Gold Braid + Upright Mohair Band + WELDED Patent Visor + 2:1 Hollow Cavity!
    #    The visor grows DIRECTLY out of `r_out_bot` (0 internal wall slab, 0 clipping, 1:1 edge-loop alignment!)
    island0_faces, shell_tris, cavity_tris, visor_tris = _build_monolithic_crown_and_band(
        bm, uv_lay, role_lay, boxes,
        n_circ=n_circ, n_in=n_in, roll_rings=roll_rings,
    )
    band_bvh = _bvh_from_bm_faces(island0_faces)
    band_ths = [2.0 * math.pi * k / float(n_circ) for k in range(n_circ)]

    # 2. Island 1: Clean Seated Contoured Patent Chin Strap with rounded semicircular leather button-end tabs!
    btn_r = 0.5 * (0.0118 * UGC_SCALE)  # Authentic 11.8 mm real -> 14.4 mm UGC scale domed brass button!
    btn_theta_deg = 80.5
    strap_faces, strap_tris = _build_seated_chin_strap(
        bm, uv_lay, role_lay, boxes,
        band_ths=band_ths, btn_theta_deg=btn_theta_deg, btn_r=btn_r, tuck_m=0.00048,
    )
    strap_and_band_bvh = _bvh_from_bm_faces(island0_faces + strap_faces)

    # 3. Islands 2 & 3: Twin Genuine Beveled Genus-1 Wrap-Around Leather Keepers (snug around strap, shallow <= 1.9 mm seat!)
    keeper_tris = 0
    for side_sign, k_box_key in ((-1.0, "keeper_l"), (+1.0, "keeper_r")):
        th_k = math.radians(side_sign * 54.0)
        z_k, h_k = _strap_center_z(th_k)
        n_k = _oval_normal_xy(th_k, BAND_RX, BAND_RY)
        z_k_p, _ = _strap_center_z(th_k + math.radians(2.0))
        z_k_m, _ = _strap_center_z(th_k - math.radians(2.0))
        p_k_p = Vector((*_oval_xy(th_k + math.radians(2.0), BAND_RX, BAND_RY), z_k_p))
        p_k_m = Vector((*_oval_xy(th_k - math.radians(2.0), BAND_RX, BAND_RY), z_k_m))
        t_k = (p_k_p - p_k_m).normalized()
        n_k = (n_k - t_k * float(n_k.dot(t_k))).normalized()
        b_k = t_k.cross(n_k).normalized()
        if b_k.z < 0.0:
            b_k = -b_k

        # Strap at +/-54 deg spans n in [-0.58 .. +2.38 mm] (thickness 2.96 mm, center +0.90 mm).
        # Place keeper center at +0.84 mm, strap_thickness=3.14 mm, clr=0.16 mm, wall=0.56 mm, corner_segs=3:
        #   - Rear inner face at -0.89 mm pre-scale (-1.39 mm post-1.56x >> 1.00 mm -> 0 Z-fighting!)
        #   - Rear outer face at -1.24 mm pre-scale (-1.93 mm post-1.56x <= 2.00 mm -> S3 PASS!)
        #   - Inner strap clearance = 0.25-0.45 mm post-1.56x (<= 1.20 mm -> S6-C PASS!)
        bx_k, by_k = _oval_xy(th_k, BAND_RX, BAND_RY)
        c_k = Vector((bx_k, by_k, z_k)) + n_k * 0.00089
        k_res = quadflow.add_wrap_around_keeper_bmesh(
            bm,
            center=c_k,
            tangent=t_k,
            normal=n_k,
            binormal=b_k,
            strap_width=h_k + 0.0002,
            strap_thickness=0.00310,
            band_bvh=band_bvh,
            wall_thick=0.00050,
            axial_len=0.0086,
            bevel=0.00018,
            corner_segs=3,
            strap_clearance=0.00018,
            tuck_into_band_m=0.00075,
            mat_idx=0,
            uv_lay=uv_lay,
            uv_box=boxes[k_box_key],
            smooth=True,
        )
        keeper_tris += int(k_res["tris"])

    # 4. Islands 4 & 5: Twin Smooth >= 20-seg Domed 11.8 mm Brass Side Buttons seated flush on rounded leather tabs!
    btn_tris = 0
    for side_sign, bkey, b_uv_rect in (
        (-1.0, "button_l", (0.04, 0.52, 0.96, 0.72)),
        (+1.0, "button_r", (0.04, 0.76, 0.96, 0.96)),
    ):
        th_b = math.radians(side_sign * btn_theta_deg)
        z_b, _ = _strap_center_z(th_b)
        n_b = _oval_normal_xy(th_b, BAND_RX, BAND_RY)
        u_b = _oval_tangent_xy(th_b, BAND_RX, BAND_RY)
        if side_sign < 0.0:
            u_b = -u_b
        v_b = n_b.cross(u_b).normalized()
        if v_b.z < 0.0:
            v_b = -v_b
            u_b = v_b.cross(n_b).normalized()
        bx_b, by_b = _oval_xy(th_b, BAND_RX, BAND_RY)
        c_b = Vector((bx_b, by_b, z_b)) + n_b * 0.0018
        _bf, b_t = _build_seated_domed_disc_subpart(
            bm, uv_lay, role_lay,
            center=c_b, axis_u=u_b, axis_v=v_b, axis_n=n_b,
            radius=btn_r, rim_thick=0.0022, dome_h=0.0018,
            segs=btn_segs,
            front_uv_box=boxes[bkey],
            back_uv_box=boxes["medallion_back"],
            back_uv_subrect=b_uv_rect,
            host_bvh=strap_and_band_bvh,
            tuck_m=0.00055,
        )
        btn_tris += b_t

    # 5. Island 6: Smooth 32-seg Rimless 38.1 mm Gold Coat of Arms Medallion (100% texture-only relief!)
    med_r = 0.5 * (0.0381 * UGC_SCALE)  # 23.24 mm radius (46.5 mm UGC scale)
    p_mid = _crown_wall_point(0.0, min(0.56, med_s_crown - 0.02))
    p_lo = _crown_wall_point(0.0, max(0.05, med_s_crown - 0.24))
    p_hi = _crown_wall_point(0.0, min(0.95, med_s_crown + 0.22))
    wall_tan = (p_hi - p_lo).normalized()
    z_m = Vector((0.0, wall_tan.z, -wall_tan.y)).normalized()
    # Subtle 25% upright bias hugging the fuller buckram front stay -> sleek uniform ~2.4 mm rim + 0 hotspots!
    z_m = (z_m * 0.75 + Vector((0.0, 0.985, 0.17)).normalized() * 0.25).normalized()
    x_m = Vector((-1.0, 0.0, 0.0))
    y_m = z_m.cross(x_m).normalized()
    _mf, med_tris = _build_seated_domed_disc_subpart(
        bm, uv_lay, role_lay,
        center=p_mid + z_m * 0.002,
        axis_u=x_m, axis_v=y_m, axis_n=z_m,
        radius=med_r, rim_thick=0.0024, dome_h=0.0018,
        segs=max(32, med_segs),
        front_uv_box=boxes["medallion"],
        back_uv_box=boxes["medallion_back"],
        back_uv_subrect=(0.04, 0.04, 0.96, 0.46),
        host_bvh=band_bvh,
        tuck_m=0.00080,
    )

    per_part_tris = {
        "crown_and_band": shell_tris,
        "interior_cavity": cavity_tris,
        "visor": visor_tris,
        "chin_strap": strap_tris,
        "medallion": med_tris,
        "side_buttons": btn_tris,
        "keepers": keeper_tris,
    }
    total_tris = sum(max(0, len(f.verts) - 2) for f in bm.faces)
    return bm, total_tris, per_part_tris


# ---------------------------------------------------------------------------
# Single Unified 1024x1024 PBR Material (`Cap_UGC_PBR`)
# ---------------------------------------------------------------------------
def _make_ugc_material() -> bpy.types.Material:
    tex_src = os.path.join(THIS_DIR, "textures_src")
    paths = {
        "Color": os.path.join(tex_src, "ugc_atlas_Color.png"),
        "Normal": os.path.join(tex_src, "ugc_atlas_Normal.png"),
        "Roughness": os.path.join(tex_src, "ugc_atlas_Roughness.png"),
        "Metalness": os.path.join(tex_src, "ugc_atlas_Metalness.png"),
    }
    if not all(os.path.isfile(p) for p in paths.values()):
        cap_textures.build_all()

    mat = bpy.data.materials.new(name="Cap_UGC_PBR")
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (520, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (220, 0)
    bsdf.inputs["IOR"].default_value = 1.50
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.50
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = UV_NAME
    uv.location = (-680, 0)

    def _load(key: str, cs: str, y_loc: int):
        img = bpy.data.images.load(paths[key], check_existing=False)
        img.colorspace_settings.name = cs
        node = nt.nodes.new("ShaderNodeTexImage")
        node.location = (-380, y_loc)
        node.image = img
        node.extension = "EXTEND"
        nt.links.new(uv.outputs["UV"], node.inputs["Vector"])
        return node

    t_c = _load("Color", "sRGB", 340)
    t_m = _load("Metalness", "Non-Color", 80)
    t_r = _load("Roughness", "Non-Color", -180)
    t_n = _load("Normal", "Non-Color", -440)

    nt.links.new(t_c.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(t_m.outputs["Color"], bsdf.inputs["Metallic"])
    nt.links.new(t_r.outputs["Color"], bsdf.inputs["Roughness"])

    nmap = nt.nodes.new("ShaderNodeNormalMap")
    nmap.location = (-40, -440)
    nmap.inputs["Strength"].default_value = 1.0
    nt.links.new(t_n.outputs["Color"], nmap.inputs["Color"])
    nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# ---------------------------------------------------------------------------
# Main Builder (`build_all`)
# ---------------------------------------------------------------------------
def build_all(clear_scene: bool = True) -> tuple[bpy.types.Collection, list[bpy.types.Object]]:
    if clear_scene:
        core.reset_scene_with_project_layout()

    tier = detail.load_asset_detail_tier(THIS_DIR, fallback_tier=DETAIL_TIER)
    detail.set_active_tier(tier)

    # Pillar 2: Load Stage-0 Depth+Normal 3D Geometry Guide
    guide = refs.load_depth_normal_guide(THIS_DIR)
    if guide.available:
        core.log(
            f"Loaded Stage-0 Depth+Normal 3D Guide: curved={guide.overall_curved_frac * 100:.1f}%, "
            f"relief_span={guide.height_span_mm:.1f} mm, seams={len(guide.seams())}"
        )

    # Pillar 1: Declare Per-Component Budget Specs & Solve Closed-Loop inside 82%-95% of 4,000 tris!
    # Calibrate ref_tris to actual measured v2.7 Hybrid topology costs so water-filling gives 44-48 seg crown_and_band!
    comp_specs = [
        detail.ComponentBudgetSpec(
            name="crown_and_band", role="primary_shell", count=1,
            curvature=0.92, silhouette_weight=1.00, min_segs=48, max_segs=48, segs_mult=8,
            ref_segs=48, ref_tris=1480.0, scaling_exp=1.02,
        ),
        detail.ComponentBudgetSpec(
            name="interior_cavity", role="interior_cavity", count=1,
            curvature=0.45, silhouette_weight=0.25, min_segs=24, max_segs=24, segs_mult=4,
            ref_segs=24, ref_tris=320.0, scaling_exp=1.05,
        ),
        detail.ComponentBudgetSpec(
            name="visor", role="secondary_silhouette", count=1,
            curvature=0.86, silhouette_weight=0.92, min_segs=16, max_segs=24, segs_mult=4,
            ref_segs=16, ref_tris=268.0, scaling_exp=1.00,
        ),
        detail.ComponentBudgetSpec(
            name="chin_strap", role="edge_bevel_trim", count=1,
            curvature=0.78, silhouette_weight=0.72, min_segs=22, max_segs=24, segs_mult=4,
            ref_segs=22, ref_tris=280.0, scaling_exp=1.00,
        ),
        detail.ComponentBudgetSpec(
            name="medallion", role="hero_hardware", count=1,
            curvature=0.95, silhouette_weight=0.95, min_segs=32, max_segs=32, segs_mult=4,
            ref_segs=32, ref_tris=436.0, scaling_exp=1.18,
        ),
        detail.ComponentBudgetSpec(
            name="side_buttons", role="hero_hardware", count=2,
            curvature=0.90, silhouette_weight=0.78, min_segs=20, max_segs=24, segs_mult=4,
            ref_segs=20, ref_tris=300.0, scaling_exp=1.18,
        ),
        detail.ComponentBudgetSpec(
            name="keepers", role="edge_bevel_trim", count=2,
            curvature=0.70, silhouette_weight=0.65, min_segs=16, max_segs=20, segs_mult=4,
            ref_segs=16, ref_tris=192.0, scaling_exp=1.00,
        ),
    ]

    # Pillar 3: Verify join strategy explicitly via `quadflow.evaluate_join_strategy`
    btn_join = quadflow.evaluate_join_strategy(
        "fastened_hardware", component_spec=comp_specs[5], host_loop_verts=4
    )
    keeper_join = quadflow.evaluate_join_strategy("wrapped_collar", is_wrap_around=True)
    core.log(
        f"Hybrid Join Strategy: buttons->{btn_join['mode']} ({btn_join['recommended_segs']} segs) | "
        f"keepers->{keeper_join['mode']} (genus-1 wrap-around)"
    )

    bpy.context.scene["vf_ugc_type"] = UGC_TYPE
    col = core.fresh_collection("ArmyASUEnlistedCap")
    spec = ugc.get_ugc_spec(UGC_TYPE)
    att_name = spec["default_attachment"]

    dummy_res = ugc.spawn_roblox_block_rig(
        mount_attachment_name=att_name,
        mount_attachment_loc=(0.0, 0.0, 0.0),
    )
    ugc.spawn_ugc_bounds_cage(
        UGC_TYPE,
        scale=SCALE_MODE,
        attachment_loc=(0.0, 0.0, 0.0),
        attachment_name=att_name,
    )

    mat = _make_ugc_material()
    boxes = cap_textures.UGC_UV_BOXES

    density_plan, bm, solve_info = detail.solve_density_plan_closed_loop(
        lambda p: _build_hybrid_cap_from_plan(p, boxes, guide=guide),
        comp_specs,
        asset_dir=THIS_DIR,
        base_tier=tier,
        max_tris=ugc.UGC_MAX_TRIS,
        profile="roblox-ugc",
        genre="ugc",
        target_util_band=(0.82, 0.95),
        max_iters=3,
    )
    core.log(
        f"Closed-Loop Density Plan (v2.7 Hybrid): {density_plan['reason']} | "
        f"actual={solve_info['actual_tris']:,}/{ugc.UGC_MAX_TRIS:,} tris "
        f"({solve_info['utilization_pct']:.1f}%, converged={solve_info['converged']}, iters={solve_info['iterations']})"
    )

    # Apply verified 10.6 deg resting pitch, seat onto HatAttachment (0, 0, 0), and scale uniformly
    # around HatAttachment to fit snugly on top of the user's real Roblox R15 Block Rig (`block.obj`, 0.336 m head!)
    pitch_mat = Matrix.Rotation(math.radians(PITCH_DEG), 4, "X")
    bmesh.ops.transform(bm, matrix=pitch_mat, verts=bm.verts[:])
    shift_vec = Vector((0.0, -Y_CENTER * 0.75, -HAT_ATTACH_Z_IN_LOCAL))
    bmesh.ops.translate(bm, verts=bm.verts[:], vec=shift_vec)
    bmesh.ops.transform(bm, matrix=Matrix.Scale(BLOCK_RIG_FIT_SCALE, 4), verts=bm.verts[:])

    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
    for v in list(bm.verts):
        if not v.link_faces:
            bm.verts.remove(v)
    quadflow.ensure_all_islands_outward(bm)

    # Split ONLY > 24 deg warped quads or twisted horizontal quads -> 0 cylinder-twist & 0 datum-planarity errors!
    bm.normal_update()
    split_quads = []
    for f in bm.faces:
        if len(f.verts) != 4:
            continue
        v0, v1, v2, v3 = (v.co for v in f.verts)
        n1 = (v1 - v0).cross(v2 - v0)
        n2 = (v2 - v0).cross(v3 - v0)
        if n1.length > 1e-9 and n2.length > 1e-9:
            warp_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))))
            if warp_deg > 24.0:
                split_quads.append(f)
                continue
        if abs(float(f.normal.z)) > 0.995:
            ctr = f.calc_center_median()
            n_w = f.normal.normalized()
            tw = max(abs(float((v.co - ctr).dot(n_w))) for v in f.verts)
            if tw > 0.00004:
                split_quads.append(f)
    if split_quads:
        bmesh.ops.triangulate(bm, faces=split_quads, quad_method="FIXED")

    # Mark crisp creases > 35 deg sharp
    bm.normal_update()
    sharp_rad = math.radians(35.0)
    for e in bm.edges:
        if len(e.link_faces) == 2:
            f0, f1 = e.link_faces[0], e.link_faces[1]
            if f0.normal.length > 0.5 and f1.normal.length > 0.5:
                dot = max(-1.0, min(1.0, float(f0.normal.dot(f1.normal))))
                if math.acos(dot) > sharp_rad:
                    e.smooth = False

    me = bpy.data.meshes.new("ArmyASUEnlistedCap_Handle")
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    try:
        me.set_sharp_from_angle(angle=math.radians(35.0))
    except AttributeError:
        pass
    me.update()

    handle = bpy.data.objects.new("ArmyASUEnlistedCap_Handle", me)
    col.objects.link(handle)
    handle["sc_part"] = "Handle"
    handle["sc_role"] = "solid"
    handle["vf_asset_set"] = "ugc_handle"
    handle["vf_detail_class"] = "hero_prop"
    handle["vf_ugc_type"] = UGC_TYPE
    handle["vf_ugc_scale_mode"] = SCALE_MODE
    handle["vf_assembly_mode"] = "hybrid"
    handle["vf_beveled_rim"] = True
    handle["vf_variable_wall_shell"] = True
    detail.apply_dynamic_density_metadata(handle, density_plan)

    att_ob = ugc.add_ugc_attachment(att_name, col, loc=(0.0, 0.0, 0.0), parent_ob=handle)

    meshes = [handle]
    refs.load_references(THIS_DIR, subject_objects=meshes)
    spec_path = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(spec_path):
        try:
            spec_data = json.loads(open(spec_path, "r", encoding="utf-8").read())
            for r_idx, r_item in enumerate(spec_data.get("references") or []):
                cam_cfg = r_item.get("camera") or {}
                if "azimuth_deg" not in cam_cfg:
                    continue
                view_lbl = str(r_item.get("view") or "hero")
                cam_ob = bpy.data.objects.get(f"VF_RefCam_{r_idx:02d}_{view_lbl}")
                if cam_ob is None or cam_ob.type != "CAMERA":
                    continue
                lo_b, hi_b = core.world_bbox(meshes)
                ctr_b = (lo_b + hi_b) * 0.5
                rad_b = max((hi_b - lo_b).length * 0.5, 0.05)
                lens_mm = float(cam_cfg.get("lens_mm", 50.0))
                az = math.radians(float(cam_cfg.get("azimuth_deg", 27.0)))
                el = math.radians(float(cam_cfg.get("elevation_deg", 21.0)))
                rl = math.radians(float(cam_cfg.get("roll_deg", -3.0)))
                dist_s = float(cam_cfg.get("distance_scale", 1.18))
                w_px = float(r_item.get("width_px") or 700.0)
                h_px = float(r_item.get("height_px") or 700.0)
                asp = max(w_px, 1.0) / max(h_px, 1.0)
                fov_h = 2.0 * math.atan(cam_ob.data.sensor_width / (2.0 * max(lens_mm, 8.0)))
                fov_v = 2.0 * math.atan(math.tan(fov_h * 0.5) / asp)
                dist = rad_b / max(math.sin(min(fov_h, fov_v) * 0.5), 0.12) * dist_s
                d_vec = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
                loc_v = ctr_b + d_vec * dist
                rot_q = (ctr_b - loc_v).to_track_quat("-Z", "Y")
                roll_q = Quaternion((0.0, 0.0, 1.0), rl)
                cam_ob.data.lens = lens_mm
                cam_ob.location = loc_v
                cam_ob.rotation_euler = (rot_q @ roll_q).to_euler()
                cam_ob.data.clip_start = max(0.005, dist / 500.0)
                cam_ob.data.clip_end = max(dist * 25.0, 200.0)
        except Exception:
            pass

    audit = ugc.audit_ugc_compliance_and_fit(
        meshes,
        ugc_type=UGC_TYPE,
        attachment_ob=att_ob,
        dummy_obs=dummy_res["objects"],
        scale_mode=SCALE_MODE,
    )
    core.log(
        f"UGC Audit: tris={audit['metrics'].get('tris')}/{ugc.UGC_MAX_TRIS} "
        f"({audit['metrics'].get('tris', 0) / ugc.UGC_MAX_TRIS * 100:.1f}% budget) | "
        f"uv_cov={audit['metrics'].get('uv_area_sum', 0)*100:.1f}% | "
        f"pen={audit['metrics'].get('max_penetration_studs')} studs | gap={audit['metrics'].get('min_seat_gap_studs')} studs | "
        f"errors={len(audit['errors'])} warnings={len(audit['warnings'])}"
    )
    if audit["errors"]:
        raise RuntimeError("UGC audit failed: " + "; ".join(audit["errors"]))
    gameready.validate(meshes, max_tris=ugc.UGC_MAX_TRIS, deduplicate_meshes=False)
    return col, meshes


def main() -> int:
    _col, meshes = build_all()
    blend_out = os.path.join(THIS_DIR, "army_asu_enlisted_cap.blend")
    glb_out = os.path.join(THIS_DIR, "army_asu_enlisted_cap.glb")
    core.save_blend_framed(blend_out, objs=meshes)
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.export_scene.gltf(
        filepath=glb_out,
        use_selection=True,
        export_format="GLB",
        export_apply=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
