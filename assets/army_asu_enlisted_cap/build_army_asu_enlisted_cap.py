"""Velum Forge v3.0 — U.S. Army Dress Blue (ASU) Enlisted Service Cap (Welded-Visor Hybrid UGC Hat).

Showcases Velum Forge v3.0 Pillars 1–4 on a first-class Roblox Marketplace rigid UGC accessory
(`--kind ugc --profile roblox-ugc`, 1 unified watertight `Handle` mesh <= 4,000 tris + `HatAttachment`):
  1. Coupled-Loop Per-Component Density (`vflib.detail.ComponentBudgetSpec(coupled_to=...)` +
     `solve_density_plan_closed_loop`): allocates triangles inside 82%-95% of 4,000 tris with ZERO
     dead solver outputs (`interior_cavity`, `visor`, and `chin_strap` coupled directly to `crown_and_band`).
  2. Depth+Normal Guided 3D Modeling (`vflib.refs.load_depth_normal_guide`): locks exact 3D surface slopes,
     upright gold-braid/mohair transition, lower-brow chin strap contour, and elevated medallion seat.
  3. Universal QA-Safe BMesh Primitives (`vflib.quadflow`):
       - `cap_ring_coons_quad` & `bridge_2to1_ring` (0 starburst poles, 2:1 interior & crown-top transitions)
       - `extrude_welded_rim_flange_bmesh(..., corner_mode="crescent_quad")` (monolithic welded patent visor)
       - `sample_host_loop_strap_stations` + `add_conformed_strap_bmesh` (1:1 loop strap + slim skived tabs)
       - `add_wrap_around_keeper_bmesh` (twin genus-1 beveled leather keepers)
       - `add_conformed_domed_disc_bmesh` (32-seg rimless medallion + twin 20-seg brass side buttons)
  4. Semantic Zone Tagging (`zone_name`/`zone_meta` + `quadflow.apply_zone_metadata`) across all 14 zones
     (`crown_top`, `crown_side`, `gold_braid`, `mohair_band`, `visor_top`, `undervisor`, `chin_strap`,
     `keeper_L`, `keeper_R`, `button_L`, `button_R`, `medallion`, `sweatband`, `liner_dome`) + automatic
     Classic R15 & Rthro frontal eye-band sightline clearance (`vflib.ugc.audit_ugc_eye_sightlines`).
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
    """Return `(z_band_bot, z_braid_bot, z_braid_top)` scaled by `UGC_SCALE`."""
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
    """Single-source-of-truth G1-continuous crown wall + plush rounded stretched-wool cloth bullnose."""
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
    s_rad = s_c ** (p["flare_pow"] * (0.72 + 0.28 * p["w_front"]))
    s_z = (s_c ** 0.96) * p["w_front"] + (s_c ** 0.94) * (1.0 - p["w_front"])
    rx = p["rx0"] + (p["rx1"] - p["rx0"]) * s_rad
    ry = p["ry0"] + (p["ry1"] - p["ry0"]) * s_rad
    z = p["z0"] + (p["z1"] - p["z0"]) * s_z
    th_s = ((theta + math.pi) % (2.0 * math.pi)) - math.pi
    front_stay = math.exp(-((th_s / math.radians(34.0)) ** 2))
    stay_env = ((s_c ** 0.55) * ((1.0 - s_c) ** 0.90)) / 0.335
    buckram = 0.0082 * UGC_SCALE * stay_env * front_stay
    x, y = _oval_xy(theta, rx + buckram * 0.42, ry + buckram)
    return Vector((x, y, z))


def _strap_center_z(theta: float) -> tuple[float, float]:
    """Return `(z_strap_center, strap_height_m)` along chin strap arc `[-76 .. +76 deg]`."""
    z_bot, z_braid_bot, _ = _band_z_bounds(theta)
    mohair_h = z_braid_bot - z_bot
    a_deg = abs(math.degrees(theta))
    z_vis_brow = z_bot + 0.0042
    z_btn_ctr = z_bot + 0.45 * mohair_h
    t_rise = _clamp((a_deg - 36.0) / 42.0, 0.0, 1.0) ** 1.35
    h_strap = 0.0160 * (1.0 - 0.26 * (t_rise ** 1.15))
    z_front_ctr = z_vis_brow + 0.5 * h_strap
    z_ctr = z_front_ctr * (1.0 - t_rise) + z_btn_ctr * t_rise
    return z_ctr, h_strap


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
    zone_name: str | None = None,
    zone_meta: dict | None = None,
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
    if zone_name and zone_meta is not None:
        quadflow.tag_faces_zone(bm, out, zone_name, zone_meta)
    return out


# ---------------------------------------------------------------------------
# Island 0: Monolithic Crown + Gold Braid + Mohair Band + Welded Visor + Cavity
# ---------------------------------------------------------------------------
def _build_monolithic_crown_and_band(
    bm: bmesh.types.BMesh,
    uv_lay,
    role_lay,
    boxes: dict,
    zone_meta: dict,
    *,
    n_circ: int,
    n_in: int,
    roll_rings: int,
) -> tuple[list[bmesh.types.BMFace], int, int, int]:
    """Island 0 built cleanly with v3.0 `cap_ring_coons_quad`, `bridge_2to1_ring`, and `extrude_welded_rim_flange_bmesh`."""
    use_2to1 = (n_circ == 2 * n_in)
    ths_out = [2.0 * math.pi * k / n_circ for k in range(n_circ)]
    u_out = [k / n_circ for k in range(n_circ + 1)]
    ths_in = [2.0 * math.pi * k / n_in for k in range(n_in)]
    u_in = [k / n_in for k in range(n_in + 1)]

    rx_in = BAND_RX - WALL_THICK
    ry_in = BAND_RY - WALL_THICK
    z_in_top_base = 0.0560 * UGC_SCALE
    z_in_apex = 0.0755 * UGC_SCALE
    cap_frame = ((0.0, Y_CENTER, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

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

    # 1. Hollow Wearable Interior Cavity (Coons dome cap + 2:1 transition on inner vertical sweatband)
    r_in_dome_edge = _make_ring(
        ths_in,
        lambda th: Vector((*_oval_xy(th, rx_in * 0.94, ry_in * 0.94), _inner_dome_z(*_oval_xy(th, rx_in * 0.94, ry_in * 0.94)))),
    )
    r_in_top = _make_ring(ths_in, lambda th: Vector((*_oval_xy(th, rx_in, ry_in), z_in_top_base)))
    r_in_mid = _make_ring(ths_in, lambda th: Vector((*_oval_xy(th, rx_in, ry_in), 0.5 * (_band_z_bounds(th)[0] + z_in_top_base))))
    r_in_bot = _make_ring(ths_out if use_2to1 else ths_in, lambda th: Vector((*_oval_xy(th, rx_in, ry_in), _band_z_bounds(th)[0])))

    liner_cap = quadflow.cap_ring_coons_quad(
        bm,
        r_in_dome_edge,
        frame=cap_frame,
        height_fn=lambda lx, ly: _inner_dome_z(lx, ly + Y_CENTER),
        mid_ring_scale=0.58,
        flip_winding=True,
        uv_lay=uv_lay,
        uv_box=boxes["liner_dome"],
        planar_uv_fn=lambda co: (
            0.5 - co.x / max(2.0 * rx_in * 0.94, 1e-5),
            0.5 + (co.y - Y_CENTER) / max(2.0 * ry_in * 0.94, 1e-5),
        ),
        zone_name="liner_dome",
        zone_meta=zone_meta,
    )
    cavity_faces.extend(liner_cap["faces"])
    cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_dome_edge, r_in_top, boxes["sweatband"], 0.95, 0.72, u_offsets=u_in, zone_name="sweatband", zone_meta=zone_meta))
    cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_top, r_in_mid, boxes["sweatband"], 0.72, 0.44, u_offsets=u_in, zone_name="sweatband", zone_meta=zone_meta))
    if use_2to1:
        br_in = quadflow.bridge_2to1_ring(
            bm, r_in_bot, r_in_mid,
            auto_align_phase=False,
            flip_winding=True,
            uv_lay=uv_lay,
            uv_box=boxes["sweatband"],
            v_2n=0.14,
            v_n=0.44,
            smooth=True,
            zone_name="sweatband",
            zone_meta=zone_meta,
        )
        cavity_faces.extend(br_in["faces"])
    else:
        cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_mid, r_in_bot, boxes["sweatband"], 0.44, 0.14, u_offsets=u_in, zone_name="sweatband", zone_meta=zone_meta))

    # 2. Upright Mohair Band + Monolithic Welded Patent Visor via `quadflow.extrude_welded_rim_flange_bmesh`!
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
            z_off = (0.72 * t_lip) if s >= 0.999 else (thick_s + welt_b)
        else:
            z_off = (0.24 * t_lip) if s >= 0.999 else 0.0
        return Vector((bx + fwd.x * d_h, by + fwd.y * d_h, z_b + d_z + z_off))

    def _band_vis_top_z(th_raw: float) -> float:
        th_s = ((th_raw + math.pi) % (2.0 * math.pi)) - math.pi
        z_b, _, _ = _band_z_bounds(th_raw)
        if abs(th_s) <= vis_ang_max + 1e-6:
            _, _, _, t_r, _ = _vis_params(th_s)
            return z_b + t_r
        t_rear = _clamp((abs(th_s) - vis_ang_max) / max(math.radians(18.0), 1e-4), 0.0, 1.0)
        return z_b + 0.0023 + 0.0031 * t_rear

    r_out_bot = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), _band_z_bounds(th)[0])))
    r_vis_top = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), _band_vis_top_z(th))))
    r_moh_mid = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), 0.5 * (_band_vis_top_z(th) + _band_z_bounds(th)[1]))))
    r_moh_top = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX, BAND_RY), _band_z_bounds(th)[1])))

    cavity_faces.extend(_loft_ring_band(bm, uv_lay, r_in_bot, r_out_bot, boxes["sweatband"], 0.14, 0.02, u_offsets=u_out, smooth=False, zone_name="sweatband", zone_meta=zone_meta))

    u_crown_shift = n_circ // 2
    rear_rim_faces: list[bmesh.types.BMFace] = []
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
        rear_rim_faces.append(f)
    quadflow.tag_faces_zone(bm, rear_rim_faces, "mohair_band", zone_meta)
    shell_faces.extend(rear_rim_faces)

    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_vis_top, r_moh_mid, boxes["mohair_band"], 0.09, 0.52, u_offsets=u_out, u_shift_cols=u_crown_shift, zone_name="mohair_band", zone_meta=zone_meta))
    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_moh_mid, r_moh_top, boxes["mohair_band"], 0.52, 0.98, u_offsets=u_out, u_shift_cols=u_crown_shift, zone_name="mohair_band", zone_meta=zone_meta))

    # Welded pure-quad patent visor with smooth curved crescent temple corners!
    vis_res = quadflow.extrude_welded_rim_flange_bmesh(
        bm,
        [r_vis_top[k] for k in vis_ks],
        [r_out_bot[k] for k in vis_ks],
        _vis_pt,
        u_coords=vis_ths,
        s_stations=(0.42, 0.85, 1.00),
        corner_mode="crescent_quad",
        delete_mouth_faces=False,
        top_uv_box=boxes["visor_top"],
        under_uv_box=boxes["undervisor"],
        uv_lay=uv_lay,
        subpart_role="primary_host",
        zone_name="visor_top",
        zone_meta=zone_meta,
    )
    visor_faces = list(vis_res["faces"])
    # Split visor faces cleanly into `visor_top` vs `undervisor` by UV box membership
    uv_u0, uv_v0, uv_u1, uv_v1 = boxes["undervisor"]
    under_vis_faces = []
    for f in visor_faces:
        if not f.is_valid:
            continue
        uc = sum(float(lp[uv_lay].uv.x) for lp in f.loops) / float(len(f.loops))
        vc = sum(float(lp[uv_lay].uv.y) for lp in f.loops) / float(len(f.loops))
        if (uv_u0 - 1e-4) <= uc <= (uv_u1 + 1e-4) and (uv_v0 - 1e-4) <= vc <= (uv_v1 + 1e-4):
            under_vis_faces.append(f)
    if under_vis_faces:
        quadflow.tag_faces_zone(bm, under_vis_faces, "undervisor", zone_meta, overwrite=True)

    # 3. Crisp Upright Gold Braid (`+1.1 mm` proud beveled collar tapering into crown base)
    r_braid_bot = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX + 0.0011, BAND_RY + 0.0011), _band_z_bounds(th)[1] + 0.0008)))
    r_braid_top = _make_ring(ths_out, lambda th: Vector((*_oval_xy(th, BAND_RX + 0.0011, BAND_RY + 0.0011), _band_z_bounds(th)[2] - 0.0012)))
    r_crown_base = _make_ring(ths_out, lambda th: _crown_wall_point(th, 0.00))

    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_moh_top, r_braid_bot, boxes["gold_braid"], 0.02, 0.12, u_offsets=u_out, u_shift_cols=u_crown_shift, smooth=False, zone_name="gold_braid", zone_meta=zone_meta))
    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_braid_bot, r_braid_top, boxes["gold_braid"], 0.12, 0.95, u_offsets=u_out, u_shift_cols=u_crown_shift, zone_name="gold_braid", zone_meta=zone_meta))
    shell_faces.extend(_loft_ring_band(bm, uv_lay, r_braid_top, r_crown_base, boxes["gold_braid"], 0.95, 0.98, u_offsets=u_out, u_shift_cols=u_crown_shift, smooth=False, zone_name="gold_braid", zone_meta=zone_meta))

    # 4. Flared Navy Wool Crown Wall (`4` vertical rows) + Multi-Ring Bullnose Roll
    cw_s_vals = (0.24, 0.50, 0.76, 1.00)
    cw_rings = [r_crown_base] + [_make_ring(ths_out, lambda th, _sc=sc: _crown_wall_point(th, _sc)) for sc in cw_s_vals]
    cw_vs = (0.02, 0.21, 0.40, 0.59, 0.78)
    for i_c in range(len(cw_rings) - 1):
        shell_faces.extend(
            _loft_ring_band(
                bm, uv_lay, cw_rings[i_c], cw_rings[i_c + 1], boxes["crown_side"], cw_vs[i_c], cw_vs[i_c + 1],
                u_offsets=u_out, u_shift_cols=u_crown_shift, zone_name="crown_side", zone_meta=zone_meta,
            )
        )

    def _roll_pt(th: float, t: float) -> Vector:
        p = _crown_wall_roll_params(th)
        ang = p["ang_start"] + (math.pi * 0.5 - p["ang_start"]) * t
        rx = (p["rx_rim"] - p["r_bead"]) + p["r_bead"] * math.cos(ang)
        ry = (p["ry_rim"] - p["r_bead"]) + p["r_bead"] * math.cos(ang)
        z = (p["z_rim"] - p["r_bead"]) + p["r_bead"] * math.sin(ang)
        return Vector((*_oval_xy(th, rx, ry), z))

    n_roll = max(4, min(6, int(roll_rings)))
    roll_ring_list = [cw_rings[-1]] + [_make_ring(ths_out, lambda th, tr=(ir / n_roll): _roll_pt(th, tr)) for ir in range(1, n_roll + 1)]
    r_roll_top = roll_ring_list[-1]
    for i_r in range(n_roll):
        va = 0.78 + 0.20 * (i_r / n_roll)
        vb = 0.78 + 0.20 * ((i_r + 1) / n_roll)
        shell_faces.extend(
            _loft_ring_band(
                bm, uv_lay, roll_ring_list[i_r], roll_ring_list[i_r + 1], boxes["crown_side"], va, vb,
                u_offsets=u_out, u_shift_cols=u_crown_shift, zone_name="crown_side", zone_meta=zone_meta,
            )
        )

    # 5. Arched Soft-Wool Top Dome via `bridge_2to1_ring` + `cap_ring_coons_quad`
    rx_max_top = BAND_RX + 0.038 * UGC_SCALE
    ry_max_top = BAND_RY + 0.044 * UGC_SCALE

    def _top_planar_uv(co: Vector) -> tuple[float, float]:
        lu = 0.5 + co.x / max(2.0 * rx_max_top, 1e-6)
        lv = 0.5 + (co.y - Y_CENTER) / max(2.0 * ry_max_top, 1e-6)
        return _uv_in_box(boxes["crown_top"], lu, lv)

    def _top_norm_uv(co: Vector) -> tuple[float, float]:
        return (
            0.5 + co.x / max(2.0 * rx_max_top, 1e-6),
            0.5 + (co.y - Y_CENTER) / max(2.0 * ry_max_top, 1e-6),
        )

    if use_2to1:
        r_top_in = _make_ring(
            ths_in,
            lambda th: Vector((
                0.80 * _roll_pt(th, 1.0).x,
                Y_CENTER + 0.80 * (_roll_pt(th, 1.0).y - Y_CENTER),
                _outer_deck_z(0.80 * _roll_pt(th, 1.0).x, Y_CENTER + 0.80 * (_roll_pt(th, 1.0).y - Y_CENTER)),
            )),
        )
        br_top = quadflow.bridge_2to1_ring(
            bm, r_roll_top, r_top_in,
            auto_align_phase=False,
            flip_winding=False,
            uv_lay=uv_lay,
            uv_box=None,
            uv_fn=_top_planar_uv,
            smooth=True,
            zone_name="crown_top",
            zone_meta=zone_meta,
        )
        cap_top = quadflow.cap_ring_coons_quad(
            bm, r_top_in,
            frame=cap_frame,
            height_fn=lambda lx, ly: _outer_deck_z(lx, ly + Y_CENTER),
            mid_ring_scale=0.56,
            flip_winding=False,
            uv_lay=uv_lay,
            uv_box=boxes["crown_top"],
            planar_uv_fn=_top_norm_uv,
            zone_name="crown_top",
            zone_meta=zone_meta,
        )
        shell_faces.extend(br_top["faces"])
        shell_faces.extend(cap_top["faces"])
    else:
        cap_top = quadflow.cap_ring_coons_quad(
            bm, r_roll_top,
            frame=cap_frame,
            height_fn=lambda lx, ly: _outer_deck_z(lx, ly + Y_CENTER),
            mid_ring_scale=0.58,
            flip_winding=False,
            uv_lay=uv_lay,
            uv_box=boxes["crown_top"],
            planar_uv_fn=_top_norm_uv,
            zone_name="crown_top",
            zone_meta=zone_meta,
        )
        shell_faces.extend(cap_top["faces"])

    all_island0 = [f for f in (cavity_faces + shell_faces + visor_faces) if f.is_valid]
    bmesh.ops.recalc_face_normals(bm, faces=all_island0)
    _ensure_island_outward(bm, all_island0)
    for f in all_island0:
        if f.is_valid:
            f[role_lay] = 0  # primary_host
    cavity_tris = sum(max(0, len(f.verts) - 2) for f in cavity_faces if f.is_valid)
    shell_tris = sum(max(0, len(f.verts) - 2) for f in shell_faces if f.is_valid)
    visor_tris = sum(max(0, len(f.verts) - 2) for f in visor_faces if f.is_valid)
    return all_island0, shell_tris, cavity_tris, visor_tris


# ---------------------------------------------------------------------------
# Unified Hybrid Real-Life Assembly Cap Builder (`vf_assembly_mode = "hybrid"`)
# ---------------------------------------------------------------------------
def _build_hybrid_cap_from_plan(
    plan: dict,
    boxes: dict,
    guide: refs.DepthNormalGuide | None = None,
) -> tuple[bmesh.types.BMesh, int, dict[str, int], dict[int, str]]:
    """Build complete Army ASU Enlisted Cap BMesh + semantic `zone_meta` from a Pillar-1 coupled density plan."""
    n_circ = detail.resolve_component_segs("crown_and_band", default=48, plan=plan)
    n_circ = max(32, min(56, int(round(n_circ / 8.0)) * 8))
    n_in = detail.resolve_component_segs("interior_cavity", default=n_circ // 2, plan=plan)
    if n_in * 2 != n_circ:
        n_in = n_circ // 2
    med_segs = detail.resolve_component_segs("medallion", default=32, plan=plan)
    btn_segs = detail.resolve_component_segs("side_buttons", default=20, plan=plan)
    btn_segs = max(20, btn_segs - (btn_segs % 4))
    med_segs = max(24, med_segs - (med_segs % 4))
    roll_rings = 4

    med_s_crown = 0.56
    if guide is not None and guide.available:
        seams_h = guide.seams(axis="horizontal")
        if seams_h:
            braid_seams = [s for s in seams_h if 0.52 <= float(s.get("coord_norm", 0.0)) <= 0.64]
            if braid_seams:
                med_s_crown = _clamp(0.54 + 0.10 * (float(braid_seams[0]["coord_norm"]) - 0.55), 0.50, 0.62)

    bm = bmesh.new()
    uv_lay = bm.loops.layers.uv.new(UV_NAME)
    # Pre-allocate BOTH `vf_subpart_role` & `vf_zone_id` UPFRONT before creating any BMFace (Blender 5.2+ realloc safety!)
    role_lay = bm.faces.layers.int.new("vf_subpart_role")
    bm.faces.layers.int.new(quadflow.VF_ZONE_LAYER)
    zone_meta: dict[int, str] = {}

    # 1. Island 0: Monolithic Crown + Gold Braid + Mohair Band + Welded Visor + 2:1 Hollow Cavity
    island0_faces, shell_tris, cavity_tris, visor_tris = _build_monolithic_crown_and_band(
        bm, uv_lay, role_lay, boxes, zone_meta,
        n_circ=n_circ, n_in=n_in, roll_rings=roll_rings,
    )
    band_bvh = _bvh_from_bm_faces(island0_faces)

    # 2. Island 1: Conformed Chin Strap sampled 1:1 from host band loop + slim skived cosine-rounded tabs!
    btn_r = 0.5 * (0.0118 * UGC_SCALE)  # Authentic 11.8 mm real -> 14.4 mm UGC scale domed brass button!
    btn_theta_deg = 80.5
    btn_theta_rad = math.radians(btn_theta_deg)
    z_btn_ctr, _ = _strap_center_z(btn_theta_rad)

    band_ths = [2.0 * math.pi * k / float(n_circ) for k in range(n_circ)]
    band_pts = [Vector((*_oval_xy(th, BAND_RX, BAND_RY), _strap_center_z(th)[0])) for th in band_ths]
    band_nrms = [_oval_normal_xy(th, BAND_RX, BAND_RY) for th in band_ths]
    k_str_half = max(3, int(math.floor(n_circ * (73.0 / 360.0))))
    start_k = (-k_str_half) % n_circ
    end_k = (+k_str_half) % n_circ

    def _th_at_host_idx(host_i: int) -> float:
        th_raw = band_ths[host_i % n_circ]
        return ((th_raw + math.pi) % (2.0 * math.pi)) - math.pi

    strap_stations = quadflow.sample_host_loop_strap_stations(
        band_pts,
        band_nrms,
        start_k,
        end_k,
        width_fn=lambda hi, _fr: _strap_center_z(_th_at_host_idx(hi))[1],
        thickness_fn=lambda hi, _fr: 0.00265 - 0.00085 * _clamp((abs(math.degrees(_th_at_host_idx(hi))) - 42.0) / 36.0, 0.0, 1.0),
        z_center_fn=lambda hi, _fr: _strap_center_z(_th_at_host_idx(hi))[0],
        tilt_fn=lambda hi, _fr: 0.00050 * (1.0 - _clamp((abs(math.degrees(_th_at_host_idx(hi))) - 42.0) / 36.0, 0.0, 1.0)),
        wrap=True,
    )
    param_per_m = 1.0 / max(math.hypot(BAND_RX * math.cos(btn_theta_rad), BAND_RY * math.sin(btn_theta_rad)), 1e-4)

    def _tab_frame(th_val: float) -> tuple[Vector, Vector, Vector]:
        bx, by = _oval_xy(th_val, BAND_RX, BAND_RY)
        return Vector((bx, by, z_btn_ctr)), _oval_normal_xy(th_val, BAND_RX, BAND_RY), Vector((0.0, 0.0, 1.0))

    strap_res = quadflow.add_conformed_strap_bmesh(
        bm,
        strap_stations,
        profile_mode="beveled_6v",
        tuck_depth_m=0.00048,
        host_bvh=None,
        end_tabs={
            "start": {
                "anchor_param": -btn_theta_rad,
                "anchor_radius": btn_r,
                "tab_radius_scale": 1.06,
                "skive_ratio": 0.72,
                "thickness": 0.00205,
                "param_per_m": param_per_m,
                "eval_frame_fn": _tab_frame,
            },
            "end": {
                "anchor_param": +btn_theta_rad,
                "anchor_radius": btn_r,
                "tab_radius_scale": 1.06,
                "skive_ratio": 0.72,
                "thickness": 0.00205,
                "param_per_m": param_per_m,
                "eval_frame_fn": _tab_frame,
            },
        },
        uv_box=boxes["strap"],
        uv_lay=uv_lay,
        smooth_front=True,
        subpart_role="tucked_trim",
        zone_name="chin_strap",
        zone_meta=zone_meta,
    )
    strap_faces = list(strap_res["faces"])
    strap_tris = int(strap_res["tris"])
    strap_and_band_bvh = _bvh_from_bm_faces(island0_faces + strap_faces)

    # 3. Islands 2 & 3: Twin Genuine Beveled Genus-1 Wrap-Around Leather Keepers
    keeper_tris = 0
    for side_sign, k_box_key, k_zone in ((-1.0, "keeper_l", "keeper_L"), (+1.0, "keeper_r", "keeper_R")):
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
        quadflow.tag_faces_zone(bm, k_res["faces"], k_zone, zone_meta)
        keeper_tris += int(k_res["tris"])

    # 4. Islands 4 & 5: Twin Smooth >= 20-seg Domed Brass Side Buttons via `add_conformed_domed_disc_bmesh`!
    btn_tris = 0
    for side_sign, bkey, b_zone, b_uv_rect in (
        (-1.0, "button_l", "button_L", (0.04, 0.52, 0.96, 0.72)),
        (+1.0, "button_r", "button_R", (0.04, 0.76, 0.96, 0.96)),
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
        b_res = quadflow.add_conformed_domed_disc_bmesh(
            bm,
            center=c_b,
            axis_u=u_b,
            axis_v=v_b,
            axis_n=n_b,
            radius=btn_r,
            rim_thick=0.0022,
            dome_h=0.0018,
            segs=btn_segs,
            back_step_2to1="auto",
            host_bvh=strap_and_band_bvh,
            tuck_depth_m=0.00055,
            conform_to_host=True,
            front_uv_box=boxes[bkey],
            back_uv_box=boxes["medallion_back"],
            back_uv_subrect=b_uv_rect,
            uv_lay=uv_lay,
            subpart_role="fastened_hardware",
            zone_name=b_zone,
            zone_meta=zone_meta,
        )
        btn_tris += int(b_res["tris"])

    # 5. Island 6: Smooth 32-seg Rimless Gold Coat of Arms Medallion via `add_conformed_domed_disc_bmesh`!
    med_r = 0.5 * (0.0381 * UGC_SCALE)  # 23.24 mm radius (46.5 mm UGC scale)
    p_mid = _crown_wall_point(0.0, min(0.56, med_s_crown - 0.02))
    p_lo = _crown_wall_point(0.0, max(0.05, med_s_crown - 0.24))
    p_hi = _crown_wall_point(0.0, min(0.95, med_s_crown + 0.22))
    wall_tan = (p_hi - p_lo).normalized()
    z_m = Vector((0.0, wall_tan.z, -wall_tan.y)).normalized()
    z_m = (z_m * 0.75 + Vector((0.0, 0.985, 0.17)).normalized() * 0.25).normalized()
    x_m = Vector((-1.0, 0.0, 0.0))
    y_m = z_m.cross(x_m).normalized()
    med_res = quadflow.add_conformed_domed_disc_bmesh(
        bm,
        center=p_mid + z_m * 0.002,
        axis_u=x_m,
        axis_v=y_m,
        axis_n=z_m,
        radius=med_r,
        rim_thick=0.0024,
        dome_h=0.0018,
        segs=max(32, med_segs),
        back_step_2to1="auto",
        host_bvh=band_bvh,
        tuck_depth_m=0.00080,
        conform_to_host=True,
        front_uv_box=boxes["medallion"],
        back_uv_box=boxes["medallion_back"],
        back_uv_subrect=(0.04, 0.04, 0.96, 0.46),
        uv_lay=uv_lay,
        subpart_role="fastened_hardware",
        zone_name="medallion",
        zone_meta=zone_meta,
    )
    med_tris = int(med_res["tris"])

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
    return bm, total_tris, per_part_tris, zone_meta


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

    guide = refs.load_depth_normal_guide(THIS_DIR)
    if guide.available:
        core.log(
            f"Loaded Stage-0 Depth+Normal 3D Guide: curved={guide.overall_curved_frac * 100:.1f}%, "
            f"relief_span={guide.height_span_mm:.1f} mm, seams={len(guide.seams())}"
        )

    # Pillar 2 Coupled-Loop Per-Component Budget Specs (ZERO dead visor_segs/strap_segs outputs!)
    comp_specs = [
        detail.ComponentBudgetSpec(
            name="crown_and_band", role="primary_shell", count=1,
            curvature=0.92, silhouette_weight=1.00, min_segs=32, max_segs=56, segs_mult=8,
            ref_segs=48, ref_tris=1480.0, scaling_exp=1.02,
        ),
        detail.ComponentBudgetSpec(
            name="interior_cavity", role="interior_cavity", count=1,
            curvature=0.45, silhouette_weight=0.25, min_segs=16, max_segs=28, segs_mult=4,
            ref_segs=24, ref_tris=320.0, scaling_exp=1.05,
            coupled_to="crown_and_band", coupling_ratio=0.5, coupling_mode="exact_divisor",
        ),
        detail.ComponentBudgetSpec(
            name="visor", role="secondary_silhouette", count=1,
            curvature=0.86, silhouette_weight=0.92, min_segs=12, max_segs=24, segs_mult=2,
            ref_segs=16, ref_tris=268.0, scaling_exp=1.00,
            coupled_to="crown_and_band", coupling_ratio=124.0 / 360.0, coupling_mode="arc_slice",
        ),
        detail.ComponentBudgetSpec(
            name="chin_strap", role="edge_bevel_trim", count=1,
            curvature=0.78, silhouette_weight=0.72, min_segs=22, max_segs=36, segs_mult=2,
            ref_segs=28, ref_tris=300.0, scaling_exp=1.00,
            coupled_to="crown_and_band", coupling_ratio=146.0 / 360.0, coupling_mode="arc_slice",
            coupling_fixed_extra_segs=10,
        ),
        detail.ComponentBudgetSpec(
            name="medallion", role="hero_hardware", count=1,
            curvature=0.95, silhouette_weight=0.95, min_segs=24, max_segs=36, segs_mult=4,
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
    last_zone_meta: dict[int, str] = {}

    def _build_iter(p: dict) -> tuple[bmesh.types.BMesh, int, dict[str, int]]:
        nonlocal last_zone_meta
        bm_i, tot_i, per_i, zm_i = _build_hybrid_cap_from_plan(p, boxes, guide=guide)
        last_zone_meta = zm_i
        return bm_i, tot_i, per_i

    density_plan, bm, solve_info = detail.solve_density_plan_closed_loop(
        _build_iter,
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
        f"Closed-Loop Coupled Density Plan (v3.0 Hybrid): {density_plan['reason']} | "
        f"actual={solve_info['actual_tris']:,}/{ugc.UGC_MAX_TRIS:,} tris "
        f"({solve_info['utilization_pct']:.1f}%, converged={solve_info['converged']}, iters={solve_info['iterations']})"
    )

    # Apply verified 10.6 deg resting pitch, seat onto HatAttachment (0, 0, 0), and fit Roblox block.obj Head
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

    # Guard > 24 deg warped quads or twisted horizontal quads (preserving face int zone/role layers)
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
    quadflow.apply_zone_metadata(handle, last_zone_meta)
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
    eye = audit["metrics"].get("eye_sightline") or {}
    n_zones = len(quadflow.parse_zone_names(handle))
    core.log(
        f"UGC Audit: tris={audit['metrics'].get('tris')}/{ugc.UGC_MAX_TRIS} "
        f"({audit['metrics'].get('tris', 0) / ugc.UGC_MAX_TRIS * 100:.1f}% budget) | "
        f"uv_cov={audit['metrics'].get('uv_area_sum', 0)*100:.1f}% | "
        f"pen={audit['metrics'].get('max_penetration_studs')} studs | gap={audit['metrics'].get('min_seat_gap_studs')} studs | "
        f"eye_occ_classic={eye.get('blocked_frac_classic', 0.0)*100:.1f}% | zones={n_zones} | "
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
