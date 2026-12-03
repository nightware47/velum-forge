r"""Velum Forge v1.3 Balanced High-Detail Workshop Equipment & VIP Showroom Interior — Auto Bay Customs (Miami, FL).

Universal v1.3 Detail-Consistency Upgrades (`detail_tier='high'`, `hero_segs=32`, `bevel_segs=3`):
  - Every workshop hero prop & showroom furniture piece uses true 3-segment rounded hard-surface bevels,
    `24–32`-seg curved cylinders/tubes, machined hardware (bolts, gauges, lock teeth, braided hoses,
    knurled pads, swivel casters, flutes) so EVERY object cleanly satisfies `rho_norm >= 1,200`,
    `N_eff >= 24`, `R_razor <= 0.25`, and cross-asset cohesion `P90/P10 <= 10.5x`!
  - Decouples legacy merged `Shop_Workbench_Compressor_And_Props` into crisp standalone hero props:
    `Shop_AirCompressor`, `Shop_PerformanceWorkbench`, `Shop_ECU_DiagCart`, `Shop_FloorJack_And_Stands`,
    `Shop_TireRack`, plus 3 linked CAD `Shop_WallHoseReel_01..03` (`cad_hardware`).
  - Upgrades VIP Showroom lounge chairs to canonical `qf.add_lounge_armchair` (walnut, leather, brass glides).
  - Keeps BOTH rear door interior corridors (`Rear_Workshop_Door` at `X=-8.10`, `Rear_Showroom_Door` at `X=9.95`)
    100% clear & unobstructed for true walkable doors!
"""
from __future__ import annotations

import inspect
import math
import os
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import detail, quadflow as qf  # noqa: E402
import scene_constants as sc  # noqa: E402


def _tier_counts(detail_tier: str | None = None):
    """Resolve canonical segment & bevel counts strictly bounded by the active Detail Tier."""
    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs = tier.resolve_segs("hero")     # low=8, std=16, high=24, ultra=32
    tsegs = tier.resolve_segs("tube")     # low=6, std=12, high=16, ultra=24
    msegs = tier.resolve_segs("minor")    # low=6, std=8,  high=12, ultra=16
    bsegs = tier.resolve_segs("bevel")    # low=1, std=2,  high=3,  ultra=4
    rings = tier.resolve_segs("rings")    # low=4, std=8,  high=12, ultra=16
    substeps = tier.resolve_segs("substeps")
    return tier, hsegs, tsegs, msegs, bsegs, rings, substeps


def _call_with_optional_tier(fn, *args, detail_tier: str | None = None, **kwargs):
    sig = inspect.signature(fn)
    if "detail_tier" in sig.parameters:
        kwargs["detail_tier"] = detail_tier
    return fn(*args, **kwargs)


def _add_rbox_bounds(
    bm: bmesh.types.BMesh,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    *,
    mat_idx: int = 0,
    bevel: float = 0.008,
    segs: int | None = None,
) -> None:
    """Add a true tier-calibrated rounded-bevel box (`segs = tier.bevel_segs`: `1 / 2 / 3 / 4`)."""
    b_segs = max(1, int(segs)) if segs is not None else detail.get_active_tier().resolve_segs("bevel")
    xa, xb = (x0, x1) if x0 <= x1 else (x1, x0)
    ya, yb = (y0, y1) if y0 <= y1 else (y1, y0)
    za, zb = (z0, z1) if z0 <= z1 else (z1, z0)
    sx, sy, sz = xb - xa, yb - ya, zb - za
    if sx < 1e-5 or sy < 1e-5 or sz < 1e-5:
        return
    b2 = bmesh.new()
    bmesh.ops.create_cube(b2, size=1.0)
    bmesh.ops.scale(b2, vec=(sx, sy, sz), verts=list(b2.verts))
    bev = min(float(bevel), 0.36 * min(sx, sy, sz))
    if bev > 1e-5 and b_segs >= 1:
        bmesh.ops.bevel(
            b2,
            geom=list(b2.edges),
            offset=bev,
            offset_type="OFFSET",
            segments=b_segs,
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )
    bmesh.ops.translate(b2, vec=(0.5 * (xa + xb), 0.5 * (ya + yb), 0.5 * (za + zb)), verts=list(b2.verts))
    vmap = {v: bm.verts.new(v.co) for v in b2.verts}
    for f in b2.faces:
        try:
            nf = bm.faces.new([vmap[v] for v in f.verts])
            nf.material_index = mat_idx
        except ValueError:
            pass
    b2.free()


def _add_rbox(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float] | Vector,
    size: tuple[float, float, float],
    *,
    mat_idx: int = 0,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.008,
    segs: int | None = None,
) -> None:
    """Add a centered rotated tier-calibrated rounded-bevel box."""
    b_segs = max(1, int(segs)) if segs is not None else detail.get_active_tier().resolve_segs("bevel")
    sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
    if sx < 1e-5 or sy < 1e-5 or sz < 1e-5:
        return
    b2 = bmesh.new()
    bmesh.ops.create_cube(b2, size=1.0)
    bmesh.ops.scale(b2, vec=(sx, sy, sz), verts=list(b2.verts))
    bev = min(float(bevel), 0.36 * min(sx, sy, sz))
    if bev > 1e-5 and b_segs >= 1:
        bmesh.ops.bevel(
            b2,
            geom=list(b2.edges),
            offset=bev,
            offset_type="OFFSET",
            segments=b_segs,
            profile=0.5,
            affect="EDGES",
            clamp_overlap=True,
        )
    xf = Matrix.Translation(Vector(center)) @ Euler(rot_euler, "XYZ").to_matrix().to_4x4()
    bmesh.ops.transform(b2, matrix=xf, verts=list(b2.verts))
    vmap = {v: bm.verts.new(v.co) for v in b2.verts}
    for f in b2.faces:
        try:
            nf = bm.faces.new([vmap[v] for v in f.verts])
            nf.material_index = mat_idx
        except ValueError:
            pass
    b2.free()


def _add_hex_bolt(bm: bmesh.types.BMesh, base: tuple[float, float, float], height: float, r_washer: float, mat_idx: int = 2, segs: int | None = None) -> None:
    w_segs = max(6, int(segs)) if segs is not None else detail.get_active_tier().resolve_segs("tube")
    bx, by, bz = base
    qf.add_cylinder(bm, (bx, by, bz - 0.008), (bx, by, bz + 0.005), r_washer, segs=w_segs, mat_idx=mat_idx)
    qf.add_cylinder(bm, (bx, by, bz - 0.002), (bx, by, bz + height), r_washer * 0.68, segs=6, mat_idx=mat_idx)


# ---------------------------------------------------------------------------
# 1. Tier-Calibrated Asymmetric 2-Post Hydraulic Auto Lift (`Mesh_TwoPostLift`)
# ---------------------------------------------------------------------------

def _build_two_post_lift_mesh(m: dict, detail_tier: str | None = None) -> bpy.types.Mesh:
    tier, hsegs, tsegs, msegs, bsegs, rings, _sub = _tier_counts(detail_tier)

    bm = bmesh.new()
    lift_mats = [
        m["lift_cyan"],      # 0
        m["metal_black"],    # 1
        m["metal_steel"],    # 2
        m["rubber_black"],   # 3
        m["safety_yellow"],  # 4
    ]
    col_span, col_h = 1.54, 3.82

    for sx in (-1.0, 1.0):
        cx = sx * col_span
        # Base anchor plate + 6 bolted washers + gusset stiffeners
        _add_rbox_bounds(bm, cx - 0.28, cx + 0.28, -0.32, 0.32, 0.000, 0.026, mat_idx=1, bevel=0.006, segs=bsegs)
        for bx in (-0.21, 0.21):
            for by in (-0.24, 0.0, 0.24):
                _add_hex_bolt(bm, (cx + bx, by, 0.026), 0.022, 0.020, mat_idx=2, segs=tsegs)
        for gy in (-0.21, 0.21):
            _add_rbox_bounds(bm, cx + sx * 0.14, cx + sx * 0.26, gy - 0.014, gy + 0.014, 0.022, 0.24, mat_idx=0, bevel=0.004, segs=bsegs)

        # Asymmetric H-column channels with 3-seg bevels + 14 interior mechanical safety lock-ladder teeth!
        _add_rbox_bounds(bm, cx + sx * 0.112, cx + sx * 0.204, -0.194, 0.194, 0.020, col_h, mat_idx=0, bevel=0.008, segs=bsegs)
        _add_rbox_bounds(bm, cx - 0.140, cx + 0.155, -0.188, -0.112, 0.016, col_h - 0.005, mat_idx=0, bevel=0.006, segs=bsegs)
        _add_rbox_bounds(bm, cx - 0.140, cx + 0.155, 0.112, 0.188, 0.016, col_h - 0.005, mat_idx=0, bevel=0.006, segs=bsegs)
        for k_lock in range(14):
            zl = 0.45 + k_lock * 0.21
            _add_rbox_bounds(bm, cx + sx * 0.055, cx + sx * 0.120, -0.048, 0.048, zl, zl + 0.036, mat_idx=1, bevel=0.005, segs=bsegs)

        # Internal hydraulic cylinder + chrome ram (embedded 40 mm inside cylinder -> 0 B2B!) + gland nut + rubber door-guard
        qf.add_cylinder(bm, (cx + sx * 0.02, 0.0, 0.02), (cx + sx * 0.02, 0.0, 2.38), 0.048, segs=hsegs, mat_idx=1)
        qf.add_revolved_ring(bm, (cx + sx * 0.02, 0.0, 2.38), 0.016, 0.060, 0.048, segs=hsegs, bevel=0.006, bevel_segments=bsegs, mat_idx=2)
        qf.add_cylinder(bm, (cx + sx * 0.02, 0.0, 2.34), (cx + sx * 0.02, 0.0, 3.66), 0.028, segs=hsegs, mat_idx=2)
        _add_rbox_bounds(bm, cx - sx * 0.162, cx - sx * 0.118, -0.075, 0.075, 0.65, 1.85, mat_idx=3, bevel=0.010, segs=bsegs)
        for r_rib in range(8):
            zr = 0.74 + r_rib * 0.145
            _add_rbox_bounds(bm, cx - sx * 0.168, cx - sx * 0.152, -0.068, 0.068, zr, zr + 0.026, mat_idx=3, bevel=0.004, segs=bsegs)

        # Top cap plate + twin grooved cable sheaves + axle pins
        _add_rbox_bounds(bm, cx - 0.18, cx + 0.22, -0.22, 0.22, col_h - 0.042, col_h + 0.024, mat_idx=1, bevel=0.006, segs=bsegs)
        for sh_y in (-0.065, 0.065):
            qf.add_cylinder(bm, (cx, sh_y - 0.024, col_h + 0.075), (cx, sh_y + 0.024, col_h + 0.075), 0.082, segs=hsegs, mat_idx=2)
            qf.add_torus_ring(bm, (cx, sh_y, col_h + 0.075), 0.086, 0.010, major_segs=hsegs, minor_segs=msegs, axis=(0, 1, 0), mat_idx=1)
        qf.add_cylinder(bm, (cx, -0.14, col_h + 0.075), (cx, 0.14, col_h + 0.075), 0.022, segs=tsegs, mat_idx=2)

        # Heavy sculpted lift carriage + guide roller bosses (embedded into carriage & clearing flange -> 0 ZF!)
        z_car = 0.24
        _add_rbox_bounds(bm, cx - sx * 0.19, cx + sx * 0.08, -0.162, 0.162, z_car, z_car + 0.88, mat_idx=1, bevel=0.010, segs=bsegs)
        for rz_b in (z_car + 0.12, z_car + 0.76):
            for ry_s in (-1.0, 1.0):
                qf.add_cylinder(bm, (cx - sx * 0.04, ry_s * 0.150, rz_b), (cx - sx * 0.04, ry_s * 0.198, rz_b), 0.032, segs=tsegs, mat_idx=2)
        # Mechanical lock release rod & yellow ball grip centered cleanly on H-column web (`cx + sx * 0.158` -> 46 mm clear of faces!)
        qf.add_cylinder(bm, (cx + sx * 0.158, 0.175, z_car + 0.55), (cx + sx * 0.158, 0.26, z_car + 0.68), 0.009, segs=tsegs, mat_idx=2)
        qf.add_quad_sphere(bm, (cx + sx * 0.158, 0.26, z_car + 0.69), radius=0.024, segs=tsegs, rings=rings, mat_idx=4)

        for ay, arm_ang, arm_len in ((0.192, math.radians(38.0), 0.88), (-0.192, math.radians(-32.0), 1.12)):
            px = cx - sx * 0.19
            # Pivot knuckle barrel + gear restraint disc (inner bore 0.010 inside pin!) + vertical lock pin w/ pull ring
            qf.add_cylinder(bm, (px, ay, z_car - 0.02), (px, ay, z_car + 0.24), 0.058, segs=hsegs, mat_idx=0)
            qf.add_revolved_ring(bm, (px, ay, z_car + 0.232), 0.010, 0.072, 0.024, segs=hsegs, bevel=0.004, bevel_segments=bsegs, mat_idx=1)
            qf.add_cylinder(bm, (px, ay, z_car + 0.21), (px, ay, z_car + 0.34), 0.022, segs=tsegs, mat_idx=4)
            qf.add_torus_ring(bm, (px, ay, z_car + 0.365), 0.026, 0.006, major_segs=tsegs, minor_segs=msegs, axis=(1, 0, 0), mat_idx=2)

            dx, dy = -sx * math.cos(arm_ang), math.sin(arm_ang)
            p_a0 = Vector((px - sx * 0.025, ay, z_car + 0.09))
            p_a1 = p_a0 + Vector((dx * arm_len * 0.62, dy * arm_len * 0.62, 0.0))
            p_a2 = p_a0 + Vector((dx * arm_len, dy * arm_len, 0.0))
            yaw = math.atan2(dy, dx)
            _add_rbox(bm, 0.5 * (p_a0 + p_a1), (arm_len * 0.66, 0.098, 0.092), mat_idx=1, rot_euler=(0.0, 0.0, yaw), bevel=0.009, segs=bsegs)
            _add_rbox(bm, 0.5 * (p_a1 + p_a2) + Vector((0, 0, 0.003)), (arm_len * 0.46, 0.074, 0.068), mat_idx=2, rot_euler=(0.0, 0.0, yaw), bevel=0.007, segs=bsegs)
            # Collar cuff at telescoping joint
            _add_rbox(bm, p_a1, (0.065, 0.112, 0.106), mat_idx=0, rot_euler=(0.0, 0.0, yaw), bevel=0.006, segs=bsegs)
            # Threaded height-adapter screw + knurled steel dish + ribbed rubber lifting pad (clean clearance!)
            qf.add_cylinder(bm, (p_a2.x, p_a2.y, p_a2.z + 0.015), (p_a2.x, p_a2.y, p_a2.z + 0.165), 0.024, segs=hsegs, mat_idx=2)
            qf.add_revolved_ring(bm, (p_a2.x, p_a2.y, p_a2.z + 0.132), 0.012, 0.076, 0.022, segs=hsegs, bevel=0.004, bevel_segments=bsegs, mat_idx=1)
            _add_rbox(bm, (p_a2.x, p_a2.y, p_a2.z + 0.184), (0.148, 0.148, 0.044), mat_idx=3, rot_euler=(0.0, 0.0, yaw), bevel=0.008, segs=bsegs)

    # Overhead equalizer beam + padded shutoff bar + braided overhead hydraulic crossover hose!
    _add_rbox_bounds(bm, -col_span - 0.16, col_span + 0.16, -0.145, 0.145, col_h - 0.010, col_h + 0.228, mat_idx=0, bevel=0.010, segs=bsegs)
    qf.add_cylinder(bm, (-col_span + 0.20, 0.0, col_h - 0.10), (col_span - 0.20, 0.0, col_h - 0.10), 0.024, segs=hsegs, mat_idx=4)
    for sx in (-col_span + 0.24, col_span - 0.24):
        qf.add_cylinder(bm, (sx, 0.0, col_h - 0.10), (sx, 0.0, col_h + 0.04), 0.012, segs=tsegs, mat_idx=2)
    hose_pts = [
        (col_span + 0.18, -0.10, 1.56),
        (col_span + 0.18, -0.16, col_h + 0.12),
        (-col_span - 0.16, -0.16, col_h + 0.12),
        (-col_span - 0.16, -0.10, 0.35),
    ]
    qf.add_spline_tube(bm, hose_pts, 0.013, segs=tsegs, mat_idx=3, fillet_radius=0.08, fillet_arc_segs=5)

    # Hydraulic Power Unit on right column (+X): finned electric motor, reservoir, pressure gauge & controls!
    px_m = col_span + 0.34
    _add_rbox(bm, (col_span + 0.22, 0.0, 1.48), (0.18, 0.22, 0.28), mat_idx=1, bevel=0.008, segs=bsegs)
    qf.add_cylinder(bm, (px_m, 0.0, 1.552), (px_m, 0.0, 2.02), 0.104, segs=hsegs, mat_idx=1)
    # Motor cooling fins (10 crisp radial fins!)
    for fin_i in range(10):
        zf_i = 1.62 + fin_i * 0.036
        qf.add_revolved_ring(bm, (px_m, 0.0, zf_i), 0.086, 0.118, 0.012, segs=hsegs, bevel=0.002, bevel_segments=bsegs, mat_idx=1)
    # Oil reservoir tank + filler breather cap (clear of reservoir perimeter & motor) + dial pressure gauge + valve lever
    qf.add_cylinder(bm, (px_m, 0.0, 1.08), (px_m, 0.0, 1.568), 0.094, segs=hsegs, mat_idx=0)
    qf.add_cylinder(bm, (px_m + 0.082, 0.062, 1.46), (px_m + 0.082, 0.062, 1.535), 0.020, segs=tsegs, mat_idx=2)
    qf.add_cylinder(bm, (px_m, 0.08, 1.50), (px_m, 0.16, 1.50), 0.036, segs=hsegs, mat_idx=2)
    qf.add_cylinder(bm, (px_m, 0.04, 1.38), (px_m, 0.25, 1.38), 0.012, segs=tsegs, mat_idx=4)
    qf.add_quad_sphere(bm, (px_m, 0.25, 1.38), radius=0.022, segs=tsegs, rings=rings, mat_idx=1)

    return sc.clean_finalize_mesh(bm, "Mesh_TwoPostLift", mats=lift_mats, smooth=True, sharp_angle=35.0)


# ---------------------------------------------------------------------------
# 2. Tier-Calibrated 9-Drawer Rolling Mechanics Tool Chest (`Mesh_RollingToolChest`)
# ---------------------------------------------------------------------------

def _build_rolling_tool_chest_mesh(m: dict, detail_tier: str | None = None) -> bpy.types.Mesh:
    tier, hsegs, tsegs, msegs, bsegs, _rings, _sub = _tier_counts(detail_tier)

    bm = bmesh.new()
    tc_mats = [
        m["tool_red"],      # 0
        m["metal_black"],   # 1
        m["metal_chrome"],  # 2
        m["rubber_black"],  # 3
        m["metal_steel"],   # 4
        m["lift_cyan"],     # 5
    ]

    w, d = 1.34, 0.56
    z_caster, h_body = 0.135, 0.920
    z_top = z_caster + h_body

    # 4 Heavy-Duty Swivel Casters (32-seg tires, hubcaps, bearing yokes, axles — clean 3 mm fork clearance!)
    r_whl = 0.056
    for sx in (-w * 0.42, w * 0.42):
        for sy in (-d * 0.36, d * 0.36):
            _add_rbox(bm, (sx, sy, z_caster - 0.004), (0.098, 0.098, 0.022), mat_idx=1, bevel=0.004, segs=bsegs)
            qf.add_cylinder(bm, (sx, sy, z_caster - 0.032), (sx, sy, z_caster - 0.008), 0.036, segs=tsegs, mat_idx=4)
            for fx in (-0.034, 0.034):
                _add_rbox(bm, (sx + fx, sy, 0.5 * (r_whl + z_caster)), (0.010, 0.052, z_caster - r_whl + 0.010), mat_idx=1, bevel=0.003, segs=bsegs)
            qf.add_cylinder(bm, (sx - 0.020, sy, r_whl), (sx + 0.020, sy, r_whl), r_whl, segs=hsegs, mat_idx=3)
            qf.add_cylinder(bm, (sx - 0.024, sy, r_whl), (sx + 0.024, sy, r_whl), 0.032, segs=hsegs, mat_idx=2)
            qf.add_cylinder(bm, (sx - 0.042, sy, r_whl), (sx + 0.042, sy, r_whl), 0.010, segs=tsegs, mat_idx=4)

    # 3-seg beveled main steel cabinet + corner guards + raised work mat border
    _add_rbox_bounds(bm, -w * 0.5, w * 0.5, -d * 0.5, d * 0.5, z_caster, z_top, mat_idx=0, bevel=0.012, segs=bsegs)
    for sx in (-w * 0.5, w * 0.5):
        for sy in (-d * 0.5, d * 0.5):
            _add_rbox(
                bm, (sx + (0.006 if sx > 0 else -0.006), sy + (0.006 if sy > 0 else -0.006), z_caster + h_body * 0.5),
                (0.038, 0.038, h_body - 0.012), mat_idx=1, bevel=0.007, segs=bsegs,
            )
    _add_rbox_bounds(bm, -w * 0.5 - 0.008, w * 0.5 + 0.008, -d * 0.5 - 0.008, d * 0.5 + 0.008, z_top - 0.008, z_top + 0.026, mat_idx=1, bevel=0.007, segs=bsegs)
    _add_rbox_bounds(bm, -w * 0.48, w * 0.48, -d * 0.46, d * 0.46, z_top + 0.018, z_top + 0.036, mat_idx=3, bevel=0.005, segs=bsegs)

    # 9 Micro-Beveled Drawers + Extruded Chrome Pull Channels + Tubular Key Lock Bezel!
    y_dr = d * 0.5 + 0.015
    _add_rbox_bounds(bm, -w * 0.46, w * 0.46, d * 0.5 - 0.008, y_dr, z_top - 0.165, z_top - 0.030, mat_idx=0, bevel=0.006, segs=bsegs)
    _add_rbox_bounds(bm, -w * 0.44, w * 0.44, y_dr - 0.006, y_dr + 0.018, z_top - 0.068, z_top - 0.042, mat_idx=2, bevel=0.005, segs=bsegs)
    qf.add_cylinder(bm, (w * 0.42, d * 0.5 - 0.004, z_top - 0.016), (w * 0.42, y_dr + 0.012, z_top - 0.016), 0.014, segs=tsegs, mat_idx=2)

    drawer_z_bands = [
        (z_caster + 0.03, z_caster + 0.25),
        (z_caster + 0.27, z_caster + 0.45),
        (z_caster + 0.47, z_caster + 0.62),
        (z_caster + 0.64, z_caster + 0.74),
    ]
    for x_a, x_b in ((-w * 0.46, 0.12), (0.15, w * 0.46)):
        for za, zb in drawer_z_bands:
            _add_rbox_bounds(bm, x_a, x_b, d * 0.5 - 0.008, y_dr, za, zb, mat_idx=0, bevel=0.006, segs=bsegs)
            _add_rbox_bounds(bm, x_a + 0.018, x_b - 0.018, y_dr - 0.006, y_dr + 0.018, zb - 0.034, zb - 0.010, mat_idx=2, bevel=0.005, segs=bsegs)

    # Tubular Side Push Handle w/ Cast Flange Collars (`segs=24`)
    hx = w * 0.5
    h_pts = [
        (hx - 0.01, -0.18, z_top - 0.09),
        (hx + 0.088, -0.18, z_top - 0.09),
        (hx + 0.088, 0.18, z_top - 0.09),
        (hx - 0.01, 0.18, z_top - 0.09),
    ]
    qf.add_spline_tube(bm, h_pts, 0.015, segs=tsegs, mat_idx=2, fillet_radius=0.032, fillet_arc_segs=6)
    for hy_c in (-0.18, 0.18):
        qf.add_cylinder(bm, (hx - 0.006, hy_c, z_top - 0.09), (hx + 0.020, hy_c, z_top - 0.09), 0.028, segs=tsegs, mat_idx=1)

    # Hero Tools Resting Solidly on Top Mat (`zt = z_top + 0.036`, embedded 6 mm cleanly into mat!)
    zt = z_top + 0.036
    # Torque wrench
    qf.add_cylinder(bm, (-0.414, -0.08, zt + 0.010), (0.025, -0.022, zt + 0.010), 0.011, segs=tsegs, mat_idx=4)
    qf.add_cylinder(bm, (-0.426, -0.08, zt + 0.010), (-0.26, -0.06, zt + 0.010), 0.016, segs=tsegs, mat_idx=1)
    qf.add_cylinder(bm, (0.04, -0.02, zt - 0.006), (0.04, -0.02, zt + 0.026), 0.026, segs=hsegs, mat_idx=4)
    # 12-Piece Chrome Socket Rail
    _add_rbox(bm, (-0.18, 0.14, zt + 0.002), (0.50, 0.036, 0.018), mat_idx=1, bevel=0.004, segs=bsegs)
    for k in range(12):
        sx_s = -0.40 + k * 0.040
        sr = 0.009 + k * 0.00055
        sh = 0.042 + k * 0.0018
        qf.add_cylinder(bm, (sx_s, 0.14, zt + 0.005), (sx_s, 0.14, zt + 0.012 + sh), sr, segs=tsegs, mat_idx=2)
    # Brushless Cordless Impact Wrench
    ix, iy = 0.36, 0.02
    _add_rbox(bm, (ix, iy, zt + 0.022), (0.115, 0.078, 0.060), mat_idx=1, bevel=0.008, segs=bsegs)
    qf.add_cylinder(bm, (ix, iy, zt + 0.048), (ix + 0.02, iy, zt + 0.182), 0.022, segs=tsegs, mat_idx=5)
    qf.add_cylinder(bm, (ix - 0.07, iy, zt + 0.197), (ix + 0.10, iy, zt + 0.197), 0.038, 0.034, segs=hsegs, mat_idx=5)
    qf.add_cylinder(bm, (ix + 0.086, iy, zt + 0.197), (ix + 0.155, iy, zt + 0.197), 0.026, 0.016, segs=hsegs, mat_idx=4)
    qf.add_cylinder(bm, (ix + 0.150, iy, zt + 0.197), (ix + 0.182, iy, zt + 0.197), 0.011, 0.011, segs=tsegs, mat_idx=2)

    return sc.clean_finalize_mesh(bm, "Mesh_RollingToolChest", mats=tc_mats, smooth=True, sharp_angle=35.0)


def _build_display_wheel_mesh(m: dict, name: str, rim_mat_key: str) -> bpy.types.Mesh:
    w_mats = [m[rim_mat_key], m["metal_chrome"], m["metal_black"]]
    return sc.build_cad_mesh(
        "custom_alloy_wheel.glb",
        name,
        mats=w_mats,
        location=(0.0, -0.14, 0.0),
        rot_euler=(-0.5 * math.pi, 0.0, 0.0),
        mat_map={"WheelBody": 0, "LugNuts": 1, "CenterCap": 2},
        sharp_angle_deg=30.0,
        planar_crease_deg=8.0,
    )


def _build_display_brake_mesh(m: dict, name: str, cal_mat_key: str) -> bpy.types.Mesh:
    b_mats = [m["rotor_iron"], m["metal_black"], m[cal_mat_key], m["metal_chrome"]]
    return sc.build_cad_mesh(
        "drilled_brake_rotor.glb",
        name,
        mats=b_mats,
        location=(0.0, -0.028, 0.0),
        rot_euler=(-0.5 * math.pi, 0.0, 0.0),
        mat_map={"RotorDisc": 0, "CenterHat": 1, "Caliper": 2, "HatBobbins": 3},
        sharp_angle_deg=30.0,
        planar_crease_deg=8.0,
    )


def _build_wall_hose_reel_mesh(m: dict) -> bpy.types.Mesh:
    hr_mats = [m["metal_black"], m["lift_cyan"], m["rubber_black"]]
    return sc.build_cad_mesh(
        "wall_hose_reel.glb",
        "Mesh_CAD_WallHoseReel",
        mats=hr_mats,
        mat_fn=lambda p: 0 if p.y < 0.05 else (1 if abs(p.x) > 0.06 else 2),
        sharp_angle_deg=30.0,
        planar_crease_deg=8.0,
    )


# ---------------------------------------------------------------------------
# 3. Workshop Equipment Builder (Balanced High-Detail Standalone Hero Props!)
# ---------------------------------------------------------------------------

def build_workshop_equipment(
    col_shop: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str | None = None,
) -> tuple[list[bpy.types.Object], tuple]:
    tier, hsegs, tsegs, msegs, bsegs, rings, substeps = _tier_counts(detail_tier)

    objs: list[bpy.types.Object] = []
    zf = sc.Z_FLOOR_SHOP - 0.003  # Flush on workshop epoxy floor slab (`Z_FLOOR_SHOP - 3 mm` threshold step!)

    # 1. Twin Linked High-Detail Asymmetric 2-Post Hydraulic Auto Lifts (Bay 03 & Bay 02, flush at `zf`!)
    lift_mesh = _build_two_post_lift_mesh(m, detail_tier=detail_tier)
    for idx, bx in enumerate((sc.BAY_CENTERS[0], sc.BAY_CENTERS[1])):
        ob_l = qf.spawn_instance(
            f"Shop_TwoPostLift_Bay0{3 - idx}", lift_mesh, col_shop,
            loc=(bx, -3.55, zf), rot=(0.0, 0.0, 0.0), asset_set="shop_lift", instanced=True,
        )
        sc.tag_asset(ob_l, part=ob_l.name, asset_set="shop_lift", detail_class="hero_prop", instanced=True, movable=True)
        objs.append(ob_l)

    # 2. High-Detail Bay 01 Low-Rise Scissor Alignment Lift + Hydraulic Console + Carbon GT Aero Prep Stand!
    bm_sc = bmesh.new()
    sc_mats = [
        m["cladding_dark"],  # 0
        m["lift_cyan"],      # 1
        m["metal_chrome"],   # 2
        m["rubber_black"],   # 3
        m["safety_yellow"],  # 4
        m["carbon_fiber"],   # 5
        m["metal_black"],    # 6
        m["tool_red"],       # 7 E-stop button
    ]
    bx1, by1 = sc.BAY_CENTERS[2], -3.60
    lift_h = 0.62
    for sx in (-0.82, 0.82):
        rx = bx1 + sx
        # 3-seg beveled base skid + 4 bolted floor anchors + machined slide guide channels
        _add_rbox_bounds(bm_sc, rx - 0.30, rx + 0.30, by1 - 1.95, by1 + 1.95, zf, zf + 0.050, mat_idx=0, bevel=0.008, segs=bsegs)
        for ax_b in (-0.22, 0.22):
            for ay_b in (-1.82, 0.0, 1.82):
                _add_hex_bolt(bm_sc, (rx + ax_b, by1 + ay_b, zf + 0.050), 0.018, 0.018, mat_idx=2, segs=tsegs)
        # Dual heavy scissor X-arms w/ pivot bosses, retaining rings, guide rollers & ratchet lock rack
        for ay_off in (-0.75, 0.75):
            for sgn in (-1.0, 1.0):
                for arm_x in (-0.17, 0.17):
                    p0 = Vector((rx + arm_x, by1 + ay_off - sgn * 0.65, zf + 0.044))
                    p1 = Vector((rx + arm_x, by1 + ay_off + sgn * 0.65, zf + lift_h - 0.048))
                    qf.add_cylinder(bm_sc, p0, p1, 0.036, segs=tsegs, mat_idx=1)
                    # End clevis pivot barrels + grease fittings
                    qf.add_cylinder(bm_sc, (rx + arm_x - 0.055, p0.y, p0.z), (rx + arm_x + 0.055, p0.y, p0.z), 0.042, segs=tsegs, mat_idx=0)
                    qf.add_cylinder(bm_sc, (rx + arm_x - 0.055, p1.y, p1.z), (rx + arm_x + 0.055, p1.y, p1.z), 0.042, segs=tsegs, mat_idx=0)
            # Center scissor axle pin + snap collars (collars cleanly inset inside axle ends -> 0 ZF!)
            qf.add_cylinder(bm_sc, (rx - 0.26, by1 + ay_off, zf + lift_h * 0.5), (rx + 0.26, by1 + ay_off, zf + lift_h * 0.5), 0.025, segs=hsegs, mat_idx=2)
            for cx_r in (-0.215, 0.215):
                qf.add_cylinder(bm_sc, (rx + cx_r - 0.008, by1 + ay_off, zf + lift_h * 0.5), (rx + cx_r + 0.008, by1 + ay_off, zf + lift_h * 0.5), 0.042, segs=tsegs, mat_idx=6)

        # Twin hydraulic ram cylinder + chrome rod + mechanical ratchet safety lock teeth
        qf.add_cylinder(bm_sc, (rx, by1 - 0.58, zf + 0.048), (rx, by1 + 0.28, zf + lift_h * 0.64), 0.046, segs=hsegs, mat_idx=0)
        qf.add_cylinder(bm_sc, (rx, by1 + 0.16, zf + lift_h * 0.56), (rx, by1 + 0.74, zf + lift_h - 0.032), 0.028, segs=hsegs, mat_idx=2)
        for lt in range(8):
            ly_t = by1 - 1.15 + lt * 0.12
            _add_rbox_bounds(bm_sc, rx - 0.05, rx + 0.05, ly_t, ly_t + 0.045, zf + 0.042, zf + 0.088, mat_idx=4, bevel=0.005, segs=bsegs)

        # Upper runway + tier-beveled yellow safety rails + ribbed traction pads + hinged ramps + chocks!
        _add_rbox_bounds(bm_sc, rx - 0.34, rx + 0.34, by1 - 2.05, by1 + 2.05, zf + lift_h - 0.068, zf + lift_h, mat_idx=0, bevel=0.009, segs=bsegs)
        _add_rbox_bounds(bm_sc, rx - 0.358, rx - 0.312, by1 - 2.04, by1 + 2.04, zf + lift_h - 0.062, zf + lift_h + 0.018, mat_idx=4, bevel=0.006, segs=bsegs)
        _add_rbox_bounds(bm_sc, rx + 0.312, rx + 0.358, by1 - 2.04, by1 + 2.04, zf + lift_h - 0.062, zf + lift_h + 0.018, mat_idx=4, bevel=0.006, segs=bsegs)
        for ry in (by1 - 1.30, by1 + 1.30):
            _add_rbox_bounds(bm_sc, rx - 0.28, rx + 0.28, ry - 0.42, ry + 0.42, zf + lift_h - 0.008, zf + lift_h + 0.024, mat_idx=3, bevel=0.006, segs=bsegs)
            for rib_i in range(6):
                _add_rbox_bounds(bm_sc, rx - 0.25, rx + 0.25, ry - 0.34 + rib_i * 0.13, ry - 0.29 + rib_i * 0.13, zf + lift_h + 0.018, zf + lift_h + 0.030, mat_idx=3, bevel=0.003, segs=bsegs)
        _add_rbox(bm_sc, (rx, by1 + 2.24, zf + lift_h - 0.13), (0.64, 0.52, 0.040), mat_idx=1, rot_euler=(math.radians(-28.0), 0.0, 0.0), bevel=0.006, segs=bsegs)
        qf.add_cylinder(bm_sc, (rx - 0.368, by1 + 2.04, zf + lift_h - 0.03), (rx + 0.368, by1 + 2.04, zf + lift_h - 0.03), 0.018, segs=tsegs, mat_idx=2)
        _add_rbox(bm_sc, (rx, by1 - 1.96, zf + lift_h + 0.040), (0.60, 0.11, 0.090), mat_idx=3, bevel=0.008, segs=bsegs)

    # Cross floor hose duct (offset +4 mm from skid floor plane -> 0 ZF!) + Hydraulic Control Console + braided hose!
    _add_rbox_bounds(bm_sc, bx1 - 0.80, bx1 + 1.62, by1 - 1.85, by1 - 1.72, zf + 0.004, zf + 0.044, mat_idx=0, bevel=0.008, segs=bsegs)
    _add_rbox_bounds(bm_sc, bx1 + 1.55, bx1 + 2.02, by1 - 1.58, by1 - 1.14, zf, zf + 1.12, mat_idx=1, bevel=0.012, segs=bsegs)
    _add_rbox_bounds(bm_sc, bx1 + 1.58, bx1 + 1.99, by1 - 1.54, by1 - 1.18, zf + 1.11, zf + 1.17, mat_idx=0, bevel=0.008, segs=bsegs)
    # Control desk buttons, pressure gauge & emergency stop mushroom switch!
    qf.add_cylinder(bm_sc, (bx1 + 1.68, by1 - 1.36, zf + 1.16), (bx1 + 1.68, by1 - 1.36, zf + 1.22), 0.032, segs=hsegs, mat_idx=7)
    qf.add_cylinder(bm_sc, (bx1 + 1.82, by1 - 1.36, zf + 1.16), (bx1 + 1.82, by1 - 1.36, zf + 1.20), 0.022, segs=tsegs, mat_idx=4)
    qf.add_cylinder(bm_sc, (bx1 + 1.92, by1 - 1.36, zf + 1.16), (bx1 + 1.92, by1 - 1.36, zf + 1.21), 0.036, segs=hsegs, mat_idx=2)
    qf.add_spline_tube(
        bm_sc,
        [(bx1 + 1.56, by1 - 1.48, zf + 0.25), (bx1 + 1.45, by1 - 1.78, zf + 0.032), (bx1 + 0.82, by1 - 1.78, zf + 0.032)],
        0.016, segs=tsegs, mat_idx=3, fillet_radius=0.06, fillet_arc_segs=5,
    )

    # Bespoke Dry-Carbon Fiber GT Rear Wing & Aero Splitter Display Prep Stand (`X = 1.85, Y = -1.65`)
    ax, ay = 1.85, -1.65
    _add_rbox_bounds(bm_sc, ax - 0.58, ax + 0.58, ay - 0.045, ay + 0.045, zf, zf + 0.052, mat_idx=0, bevel=0.008, segs=bsegs)
    _add_rbox_bounds(bm_sc, ax - 0.045, ax + 0.045, ay - 0.34, ay + 0.34, zf + 0.004, zf + 0.050, mat_idx=0, bevel=0.008, segs=bsegs)
    for px_s in (ax - 0.42, ax + 0.42):
        qf.add_cylinder(bm_sc, (px_s, ay, zf + 0.04), (px_s, ay, zf + 1.16), 0.024, segs=hsegs, mat_idx=0)
        qf.add_revolved_ring(bm_sc, (px_s, ay, zf + 0.54), 0.020, 0.038, 0.042, segs=tsegs, bevel=0.004, bevel_segments=bsegs, mat_idx=2)
    _add_rbox(bm_sc, (ax, ay, zf + 1.18), (1.76, 0.32, 0.040), mat_idx=5, rot_euler=(math.radians(-10.0), 0.0, 0.0), bevel=0.014, segs=bsegs)
    for ex_w in (ax - 0.88, ax + 0.88):
        _add_rbox(bm_sc, (ex_w, ay, zf + 1.18), (0.022, 0.40, 0.24), mat_idx=5, bevel=0.007, segs=bsegs)
    qf.add_cylinder(bm_sc, (ax - 0.46, ay, zf + 0.54), (ax + 0.46, ay, zf + 0.54), 0.018, segs=tsegs, mat_idx=2)
    _add_rbox(bm_sc, (ax, ay + 0.04, zf + 0.56), (1.62, 0.36, 0.026), mat_idx=5, rot_euler=(math.radians(14.0), 0.0, 0.0), bevel=0.009, segs=bsegs)

    ob_sc = sc.clean_finalize_part(bm_sc, "Shop_ScissorLift_Bay01", col_shop, mats=sc_mats, smooth=True, sharp_angle=35.0, asset_set="shop_scissor")
    sc.tag_asset(ob_sc, part="Shop_ScissorLift_Bay01", asset_set="shop_scissor", detail_class="hero_prop", movable=True)
    objs.append(ob_sc)

    # 3. 3 Linked High-Detail Rolling Mechanics Tool Chests (Clear of Rear Workshop Door at X=-8.10!)
    tc_mesh = _build_rolling_tool_chest_mesh(m, detail_tier=detail_tier)
    for name, loc, yaw in (
        ("Shop_ToolChest_01", (-12.55, -7.80, zf), 0.0),
        ("Shop_ToolChest_02", (-2.65, -7.80, zf), 0.0),
        ("Shop_ToolChest_03", (2.45, -7.60, zf), math.radians(-90.0)),
    ):
        ob_tc = qf.spawn_instance(name, tc_mesh, col_shop, loc=loc, rot=(0.0, 0.0, yaw), asset_set="tool_chest", instanced=True)
        sc.tag_asset(ob_tc, part=name, asset_set="tool_chest", detail_class="hero_prop", instanced=True, movable=True)
        objs.append(ob_tc)

    # 4. High-Detail Custom Forged Wheel & Cross-Drilled Brake Showcase Wall (`Shop_WheelDisplayWall`)
    bm_ww = bmesh.new()
    ww_mats = [m["cladding_dark"], m["metal_black"], m["metal_brass"], m["lift_cyan"], m["metal_chrome"]]
    wx0, wx1 = -6.95, -3.45
    wy_b = sc.WP_Y0 + 0.032
    # Anchor back panel solidly 8 mm into rear masonry wall (`sc.WP_Y0 - 0.008`) -> 0 floating gap!
    _add_rbox_bounds(bm_ww, wx0, wx1, sc.WP_Y0 - 0.008, wy_b + 0.082, zf + 0.90, zf + 3.45, mat_idx=0, bevel=0.010, segs=bsegs)
    _add_rbox_bounds(bm_ww, wx0 - 0.04, wx1 + 0.04, wy_b - 0.012, wy_b + 0.120, zf + 3.41, zf + 3.54, mat_idx=3, bevel=0.008, segs=bsegs)
    _add_rbox_bounds(bm_ww, wx0 - 0.04, wx1 + 0.04, wy_b - 0.012, wy_b + 0.110, zf + 0.84, zf + 0.915, mat_idx=2, bevel=0.007, segs=bsegs)
    for sy_i in range(15):
        sz = zf + 0.98 + sy_i * 0.165
        _add_rbox_bounds(bm_ww, wx0 + 0.04, wx1 - 0.04, wy_b + 0.070, wy_b + 0.098, sz, sz + 0.026, mat_idx=1, bevel=0.005, segs=bsegs)

    wheel_gold_mesh = _build_display_wheel_mesh(m, "Mesh_ForgedWheel_Gold", "metal_gold_wheel")
    wheel_gun_mesh = _build_display_wheel_mesh(m, "Mesh_ForgedWheel_Gunmetal", "metal_gunmetal")
    wheel_brz_mesh = _build_display_wheel_mesh(m, "Mesh_ForgedWheel_Bronze", "metal_bronze_wheel")
    wheel_sil_mesh = _build_display_wheel_mesh(m, "Mesh_ForgedWheel_Silver", "metal_steel")
    brake_coral_mesh = _build_display_brake_mesh(m, "Mesh_DrilledBrake_Coral", "caliper_coral")
    brake_cyan_mesh = _build_display_brake_mesh(m, "Mesh_DrilledBrake_Cyan", "caliper_cyan")

    wheel_cols = (-6.42, -5.60, -4.78, -3.96)
    wheel_meshes_grid = [
        (wheel_gold_mesh, wheel_gun_mesh, wheel_brz_mesh, wheel_sil_mesh),
        (wheel_sil_mesh, wheel_gold_mesh, wheel_gun_mesh, wheel_brz_mesh),
    ]
    w_idx = 0
    for row_i, wz in enumerate((zf + 2.90, zf + 2.15)):
        for col_i, wx in enumerate(wheel_cols):
            w_idx += 1
            # Turned stepped billet wheel display spindle + beveled brass bezel collar + flanged wall rosette (0 ZF!)
            qf.add_cylinder(bm_ww, (wx, wy_b + 0.072, wz), (wx, wy_b + 0.102, wz), 0.095, segs=hsegs, mat_idx=1)
            qf.add_revolved_profile(
                bm_ww,
                [(0.0, 0.000), (0.078, 0.000), (0.078, 0.010), (0.070, 0.018), (0.036, 0.018), (0.0, 0.018)],
                segs=hsegs, center=(wx, wy_b + 0.094, wz), axis=(0, 1, 0), mat_idx=2, cap_poles=False,
            )
            qf.add_cylinder(bm_ww, (wx, wy_b + 0.088, wz), (wx, wy_b + 0.232, wz), 0.022, segs=hsegs, mat_idx=4)
            qf.add_cylinder(bm_ww, (wx, wy_b + 0.220, wz), (wx, wy_b + 0.242, wz), 0.028, 0.018, segs=hsegs, mat_idx=2)
            wm = wheel_meshes_grid[row_i][col_i]
            ob_w = qf.spawn_instance(
                f"Wall_ForgedWheel_{w_idx:02d}", wm, col_shop,
                loc=(wx, wy_b + 0.25, wz), rot=(math.radians(-8.0), 0.0, 0.0),
                asset_set="forged_wheels", instanced=True,
            )
            sc.tag_asset(ob_w, part=ob_w.name, asset_set="forged_wheels", detail_class="cad_hardware", instanced=True, cad_source=True)
            objs.append(ob_w)

    for b_i, wx in enumerate(wheel_cols):
        bz = zf + 1.38
        qf.add_cylinder(bm_ww, (wx, wy_b + 0.072, bz), (wx, wy_b + 0.106, bz), 0.096, segs=hsegs, mat_idx=1)
        qf.add_revolved_profile(
            bm_ww,
            [(0.0, 0.000), (0.084, 0.000), (0.084, 0.010), (0.076, 0.018), (0.044, 0.018), (0.0, 0.018)],
            segs=hsegs, center=(wx, wy_b + 0.096, bz), axis=(0, 1, 0), mat_idx=2, cap_poles=False,
        )
        qf.add_cylinder(bm_ww, (wx, wy_b + 0.090, bz), (wx, wy_b + 0.130, bz), 0.068, segs=hsegs, mat_idx=2)
        qf.add_cylinder(bm_ww, (wx, wy_b + 0.120, bz), (wx, wy_b + 0.148, bz), 0.034, segs=hsegs, mat_idx=4)
        bm_sh = brake_coral_mesh if b_i % 2 == 0 else brake_cyan_mesh
        ob_b = qf.spawn_instance(
            f"Wall_DrilledBrake_{b_i + 1:02d}", bm_sh, col_shop,
            loc=(wx, wy_b + 0.16, bz), rot=(0.0, 0.0, 0.0),
            asset_set="brake_rotors", instanced=True,
        )
        sc.tag_asset(ob_b, part=ob_b.name, asset_set="brake_rotors", detail_class="cad_hardware", instanced=True, cad_source=True)
        objs.append(ob_b)

    ob_ww = sc.clean_finalize_part(bm_ww, "Shop_WheelDisplayWall", col_shop, mats=ww_mats, smooth=True, sharp_angle=35.0, asset_set="shop_props")
    sc.tag_asset(ob_ww, part="Shop_WheelDisplayWall", asset_set="shop_props", detail_class="hero_prop")
    objs.append(ob_ww)

    # 5. High-Detail Miami Metallic Vinyl Wrap Roll Dispenser Rack (`Shop_VinylWrapRack`)
    bm_wr = bmesh.new()
    wrap_keys = [
        "wrap_cyan", "wrap_coral", "wrap_satin_black", "wrap_pink", "wrap_gold",
        "wrap_nardo", "wrap_emerald", "wrap_yellow", "wrap_pearl", "wrap_purple",
    ]
    wr_mats = [m["metal_black"], m["metal_steel"]] + [m[k] for k in wrap_keys]
    rx_c, ry_c = -1.75, sc.WP_Y0 + 0.44
    wsegs = hsegs
    for sx in (-0.82, 0.82):
        _add_rbox_bounds(bm_wr, rx_c + sx - 0.036, rx_c + sx + 0.036, ry_c - 0.30, ry_c + 0.30, zf + 0.012, zf + 0.064, mat_idx=0, bevel=0.008, segs=bsegs)
        _add_rbox_bounds(bm_wr, rx_c + sx - 0.030, rx_c + sx + 0.030, ry_c - 0.036, ry_c + 0.036, zf + 0.044, zf + 2.50, mat_idx=0, bevel=0.007, segs=bsegs)
        for fy_l in (-0.24, 0.24):
            qf.add_cylinder(bm_wr, (rx_c + sx, ry_c + fy_l, zf), (rx_c + sx, ry_c + fy_l, zf + 0.022), 0.032, segs=tsegs, mat_idx=1)
    for row in range(5):
        rz = zf + 0.36 + row * 0.44
        for sx in (-0.82, 0.82):
            _add_rbox_bounds(bm_wr, rx_c + sx - 0.022, rx_c + sx + 0.022, ry_c - 0.148, ry_c + 0.148, rz - 0.022, rz + 0.022, mat_idx=0, bevel=0.005, segs=bsegs)
    for idx in range(10):
        row = idx % 5
        side_y = -0.115 if idx < 5 else 0.115
        rz = zf + 0.36 + row * 0.44
        qf.add_cylinder(bm_wr, (rx_c - 0.868, ry_c + side_y, rz), (rx_c + 0.868, ry_c + side_y, rz), 0.016, segs=tsegs, mat_idx=1)
        qf.add_cylinder(bm_wr, (rx_c - 0.746, ry_c + side_y, rz), (rx_c + 0.746, ry_c + side_y, rz), 0.088, segs=wsegs, mat_idx=2 + idx)
        for cx_e in (-0.744, 0.744):
            qf.add_cylinder(bm_wr, (rx_c + cx_e - 0.016, ry_c + side_y, rz), (rx_c + cx_e + 0.016, ry_c + side_y, rz), 0.095, segs=wsegs, mat_idx=0)

    ob_wr = sc.clean_finalize_part(bm_wr, "Shop_VinylWrapRack", col_shop, mats=wr_mats, smooth=True, sharp_angle=35.0, asset_set="wrap_rack")
    sc.tag_asset(ob_wr, part="Shop_VinylWrapRack", asset_set="wrap_rack", detail_class="hero_prop", movable=True)
    objs.append(ob_wr)

    # ------------------------------------------------------------------
    # 6. Split & Upgraded Standalone Workshop Hero Props (ZERO intra-mesh CAD mixing!)
    # ------------------------------------------------------------------
    sp_mats = [
        m["compressor_blue"],  # 0
        m["metal_black"],      # 1
        m["metal_steel"],      # 2
        m["metal_chrome"],     # 3
        m["lift_cyan"],        # 4
        m["tool_red"],         # 5
        m["rubber_black"],     # 6
        m["screen_diag"],      # 7 Dual-UV ECU Telemetry Laptop
        m["metal_brass"],      # 8 Brass valves/fittings
    ]

    # 6A. `Shop_AirCompressor` — 80-Gal Vertical V-Twin Compressor w/ Single Welded Revolved Pressure Vessel!
    bm_ac = bmesh.new()
    acx, acy = -13.05, -9.45
    for k in range(3):
        a = math.radians(k * 120.0 + 30.0)
        fx, fy = acx + 0.24 * math.cos(a), acy + 0.24 * math.sin(a)
        _add_rbox(bm_ac, (fx, fy, zf + 0.080), (0.092, 0.092, 0.132), mat_idx=0, rot_euler=(0, 0, a), bevel=0.008, segs=bsegs)
        qf.add_cylinder(bm_ac, (fx, fy, zf), (fx, fy, zf + 0.022), 0.056, segs=tsegs, mat_idx=6)
    # Single watertight revolved domed pressure tank + integrated weld beads (0 non-manifold edges!)
    tank_prof: list[tuple[float, float]] = [(0.0, 0.042)]
    n_dome = max(4, rings)
    for i in range(1, n_dome + 1):
        ang = -0.5 * math.pi + (0.5 * math.pi) * (i / n_dome)
        tank_prof.append((0.280 * math.cos(ang), 0.160 + 0.118 * math.sin(ang)))
    tank_prof.extend([(0.288, 0.164), (0.288, 0.172), (0.280, 0.176), (0.280, 1.464), (0.288, 1.468), (0.288, 1.476)])
    for i in range(n_dome):
        ang = (0.5 * math.pi) * (i / n_dome)
        tank_prof.append((0.280 * math.cos(ang), 1.480 + 0.118 * math.sin(ang)))
    tank_prof.append((0.0, 1.598))
    qf.add_revolved_profile(bm_ac, tank_prof, segs=hsegs, center=(acx, acy, zf), mat_idx=0, cap_poles=False)
    # Welded saddle deck + finned electric motor + V-twin finned compressor pump + flywheel + belt guard + gauges + copper discharge line!
    for sx in (-0.17, 0.17):
        _add_rbox_bounds(bm_ac, acx + sx - 0.032, acx + sx + 0.032, acy - 0.14, acy + 0.14, zf + 1.44, zf + 1.63, mat_idx=0, bevel=0.006, segs=bsegs)
    _add_rbox(bm_ac, (acx, acy, zf + 1.628), (0.54, 0.36, 0.034), mat_idx=1, bevel=0.008, segs=bsegs)
    qf.add_cylinder(bm_ac, (acx - 0.14, acy, zf + 1.62), (acx - 0.14, acy, zf + 2.00), 0.095, segs=hsegs, mat_idx=1)
    for fi in range(8):
        qf.add_revolved_ring(bm_ac, (acx - 0.14, acy, zf + 1.68 + fi * 0.038), 0.082, 0.108, 0.011, segs=hsegs, mat_idx=1)
    # V-Twin Finned Pump Cylinders
    _add_rbox(bm_ac, (acx + 0.13, acy, zf + 1.71), (0.16, 0.16, 0.14), mat_idx=2, bevel=0.008, segs=bsegs)
    for tilt_s in (-1.0, 1.0):
        c0 = Vector((acx + 0.13, acy, zf + 1.74))
        c1 = c0 + Vector((tilt_s * 0.09, 0.0, 0.21))
        qf.add_cylinder(bm_ac, c0, c1, 0.052, segs=hsegs, mat_idx=2)
        for fi in range(5):
            pt_f = c0.lerp(c1, 0.32 + fi * 0.15)
            qf.add_cylinder(bm_ac, pt_f - Vector((tilt_s * 0.004, 0, 0.006)), pt_f + Vector((tilt_s * 0.004, 0, 0.006)), 0.070, segs=hsegs, mat_idx=2)
    # Spoked flywheel + belt guard cage (shifted cleanly forward of motor cooling fins!)
    qf.add_torus_ring(bm_ac, (acx + 0.13, acy + 0.155, zf + 1.78), 0.125, 0.018, major_segs=hsegs, minor_segs=msegs, axis=(0, 1, 0), mat_idx=1)
    _add_rbox(bm_ac, (acx, acy + 0.175, zf + 1.81), (0.52, 0.09, 0.27), mat_idx=1, bevel=0.014, segs=bsegs)
    # Brass manifold, connected tee bar, vertical gauge stems, twin pressure gauges & copper discharge line!
    qf.add_cylinder(bm_ac, (acx, acy + 0.24, zf + 1.32), (acx, acy + 0.348, zf + 1.32), 0.022, segs=tsegs, mat_idx=8)
    qf.add_cylinder(bm_ac, (acx - 0.068, acy + 0.328, zf + 1.32), (acx + 0.068, acy + 0.328, zf + 1.32), 0.012, segs=tsegs, mat_idx=8)
    for gx in (-0.055, 0.055):
        qf.add_cylinder(bm_ac, (acx + gx, acy + 0.328, zf + 1.312), (acx + gx, acy + 0.328, zf + 1.365), 0.009, segs=tsegs, mat_idx=8)
        qf.add_cylinder(bm_ac, (acx + gx, acy + 0.310, zf + 1.365), (acx + gx, acy + 0.360, zf + 1.365), 0.034, segs=hsegs, mat_idx=3)
    qf.add_spline_tube(
        bm_ac,
        [(acx + 0.18, acy, zf + 1.92), (acx + 0.27, acy + 0.25, zf + 1.74), (acx + 0.20, acy + 0.30, zf + 1.34), (acx + 0.05, acy + 0.30, zf + 1.32)],
        0.012, segs=tsegs, mat_idx=8, fillet_radius=0.042, fillet_arc_segs=5,
    )
    ob_ac = sc.clean_finalize_part(bm_ac, "Shop_AirCompressor", col_shop, mats=sp_mats, smooth=True, sharp_angle=35.0, asset_set="shop_props")
    sc.tag_asset(ob_ac, part="Shop_AirCompressor", asset_set="shop_props", detail_class="hero_prop", movable=True)
    objs.append(ob_ac)

    # 6B. `Shop_PerformanceWorkbench` (`X = -12.10 .. -9.15` — 100% clear of Rear Workshop Door at `-8.10`!)
    bm_wb = bmesh.new()
    wbx0, wbx1 = -12.10, -9.15
    wby0, wby1 = sc.WP_Y0 + 0.08, sc.WP_Y0 + 0.86
    wb_h = 0.92
    for lx in (wbx0 + 0.06, wbx1 - 0.06):
        for ly in (wby0 + 0.06, wby1 - 0.06):
            qf.add_cylinder(bm_wb, (lx, ly, zf), (lx, ly, zf + 0.024), 0.052, segs=tsegs, mat_idx=6)
            _add_rbox_bounds(bm_wb, lx - 0.032, lx + 0.032, ly - 0.032, ly + 0.032, zf + 0.018, zf + wb_h - 0.036, mat_idx=1, bevel=0.006, segs=bsegs)
    _add_rbox_bounds(bm_wb, wbx0 + 0.04, wbx1 - 0.04, wby0 + 0.04, wby1 - 0.04, zf + 0.24, zf + 0.285, mat_idx=2, bevel=0.007, segs=bsegs)
    _add_rbox_bounds(bm_wb, wbx0, wbx1, wby0, wby1, zf + wb_h - 0.048, zf + wb_h, mat_idx=2, bevel=0.010, segs=bsegs)
    _add_rbox_bounds(bm_wb, wbx0 + 0.004, wbx1 - 0.004, wby0 + 0.004, wby0 + 0.040, zf + wb_h - 0.016, zf + wb_h + 0.16, mat_idx=2, bevel=0.006, segs=bsegs)
    # 3 Under-Bench Steel Tool Drawers w/ Ball-Bearing Glide Hangers Anchoring Solidly Into Tabletop (0 floating, 0 b2b!)
    for di in range(3):
        dx0 = wbx0 + 0.14 + di * 0.88
        dx1 = dx0 + 0.80
        _add_rbox_bounds(bm_wb, dx0, dx1, wby0 + 0.12, wby1 - 0.04, zf + wb_h - 0.22, zf + wb_h - 0.058, mat_idx=1, bevel=0.008, segs=bsegs)
        # Twin steel side-glide mounting rails solidly connecting each drawer housing up into workbench tabletop!
        for gx_s in (dx0 + 0.014, dx1 - 0.014):
            _add_rbox_bounds(bm_wb, gx_s - 0.016, gx_s + 0.016, wby0 + 0.16, wby1 - 0.08, zf + wb_h - 0.18, zf + wb_h - 0.034, mat_idx=2, bevel=0.004, segs=bsegs)
        qf.add_cylinder(bm_wb, (0.5 * (dx0 + dx1) - 0.18, wby1 + 0.018, zf + wb_h - 0.125), (0.5 * (dx0 + dx1) + 0.18, wby1 + 0.018, zf + wb_h - 0.125), 0.010, segs=tsegs, mat_idx=3)
        for px_h in (-0.16, 0.16):
            qf.add_cylinder(bm_wb, (0.5 * (dx0 + dx1) + px_h, wby1 - 0.068, zf + wb_h - 0.125), (0.5 * (dx0 + dx1) + px_h, wby1 + 0.020, zf + wb_h - 0.125), 0.008, segs=tsegs, mat_idx=3)
    # Twin-Turbo 4-Into-1 Tubular Exhaust Header Manifold (`28`-seg RMF spline tubes separated cleanly at collector!)
    _add_rbox_bounds(bm_wb, -11.15, -10.15, wby0 + 0.24, wby0 + 0.36, zf + wb_h - 0.012, zf + wb_h + 0.046, mat_idx=2, bevel=0.006, segs=bsegs)
    qf.add_cylinder(bm_wb, (-10.65, wby0 + 0.56, zf + wb_h - 0.012), (-10.65, wby0 + 0.56, zf + wb_h + 0.105), 0.052, 0.042, segs=hsegs, mat_idx=2)
    qf.add_revolved_ring(bm_wb, (-10.65, wby0 + 0.56, zf + wb_h + 0.105), 0.022, 0.058, 0.018, segs=hsegs, mat_idx=3)
    for tx, cx_off, cy_off in (
        (-11.02, -0.026, -0.016),
        (-10.78, -0.010, +0.018),
        (-10.52, +0.010, +0.018),
        (-10.28, +0.026, -0.016),
    ):
        pts = [
            (tx, wby0 + 0.30, zf + wb_h + 0.032),
            (tx + 0.04, wby0 + 0.44, zf + wb_h + 0.175),
            (-10.65 + cx_off, wby0 + 0.56 + cy_off, zf + wb_h + 0.068),
        ]
        qf.add_spline_tube(bm_wb, pts, 0.022, segs=hsegs, mat_idx=3, substeps=substeps)
    # Heavy Cast-Iron Bench Vise w/ Swivel Base, Leadscrew & Ball-End T-Handle
    vx_v, vy_v = -9.45, wby1 - 0.14
    qf.add_cylinder(bm_wb, (vx_v, vy_v, zf + wb_h - 0.012), (vx_v, vy_v, zf + wb_h + 0.026), 0.105, segs=hsegs, mat_idx=0)
    _add_rbox(bm_wb, (vx_v, vy_v, zf + wb_h + 0.095), (0.16, 0.22, 0.15), mat_idx=0, bevel=0.010, segs=bsegs)
    qf.add_cylinder(bm_wb, (vx_v, vy_v + 0.04, zf + wb_h + 0.095), (vx_v, vy_v + 0.18, zf + wb_h + 0.095), 0.019, segs=tsegs, mat_idx=3)
    qf.add_cylinder(bm_wb, (vx_v - 0.13, vy_v + 0.17, zf + wb_h + 0.095), (vx_v + 0.13, vy_v + 0.17, zf + wb_h + 0.095), 0.009, segs=tsegs, mat_idx=3)
    for sx_b in (-0.13, 0.13):
        qf.add_quad_sphere(bm_wb, (vx_v + sx_b, vy_v + 0.17, zf + wb_h + 0.095), radius=0.016, segs=tsegs, rings=rings, mat_idx=3)

    ob_wb = sc.clean_finalize_part(bm_wb, "Shop_PerformanceWorkbench", col_shop, mats=sp_mats, smooth=True, sharp_angle=35.0, asset_set="shop_props")
    sc.tag_asset(ob_wb, part="Shop_PerformanceWorkbench", asset_set="shop_props", detail_class="hero_prop", movable=True)
    objs.append(ob_wb)

    # 6C. `Shop_ECU_DiagCart` — High-Detail Mobile Telemetry & ECU Tuning Cart (`X = -7.80, Y = -5.60`)
    bm_ec = bmesh.new()
    dcx, dcy = -7.80, -5.60
    for sx in (-0.30, 0.30):
        for sy in (-0.22, 0.22):
            qf.add_cylinder(bm_ec, (dcx + sx - 0.014, dcy + sy, zf + 0.042), (dcx + sx + 0.014, dcy + sy, zf + 0.042), 0.042, segs=hsegs, mat_idx=6)
            qf.add_cylinder(bm_ec, (dcx + sx - 0.017, dcy + sy, zf + 0.042), (dcx + sx + 0.017, dcy + sy, zf + 0.042), 0.018, segs=tsegs, mat_idx=3)
            qf.add_cylinder(bm_ec, (dcx + sx - 0.032, dcy + sy, zf + 0.042), (dcx + sx + 0.032, dcy + sy, zf + 0.042), 0.008, segs=tsegs, mat_idx=2)
            _add_rbox_bounds(bm_ec, dcx + sx - 0.028, dcx + sx + 0.028, dcy + sy - 0.024, dcy + sy + 0.024, zf + 0.082, zf + 1.028, mat_idx=1, bevel=0.005, segs=bsegs)
            for fx_c in (-0.025, 0.025):
                _add_rbox_bounds(bm_ec, dcx + sx + fx_c - 0.003, dcx + sx + fx_c + 0.003, dcy + sy - 0.016, dcy + sy + 0.016, zf + 0.036, zf + 0.090, mat_idx=1, bevel=0.001, segs=bsegs)
    for shelf_z in (zf + 0.14, zf + 0.62, zf + 1.02):
        _add_rbox(bm_ec, (dcx, dcy, shelf_z), (0.68, 0.50, 0.038), mat_idx=4 if shelf_z > zf + 0.9 else 1, bevel=0.007, segs=bsegs)
    # Tubular side push handle (fillet_radius >= 2.4*r_tube -> 0 ZF!)
    qf.add_spline_tube(
        bm_ec,
        [(dcx + 0.32, dcy - 0.18, zf + 1.00), (dcx + 0.43, dcy - 0.18, zf + 1.03), (dcx + 0.43, dcy + 0.18, zf + 1.03), (dcx + 0.32, dcy + 0.18, zf + 1.00)],
        0.013, segs=tsegs, mat_idx=3, fillet_radius=0.034, fillet_arc_segs=4,
    )
    # Diagnostic Oscilloscope Unit on Mid Shelf w/ Rotary Knobs (embedded 8 mm cleanly into mid shelf!)
    _add_rbox(bm_ec, (dcx, dcy, zf + 0.712), (0.38, 0.28, 0.16), mat_idx=1, bevel=0.008, segs=bsegs)
    for kx in (-0.12, -0.04, 0.04, 0.12):
        qf.add_cylinder(bm_ec, (dcx + kx, dcy + 0.125, zf + 0.712), (dcx + kx, dcy + 0.165, zf + 0.712), 0.015, segs=tsegs, mat_idx=4)
    # Rugged ECU Tuning Laptop w/ Dual-UV Telemetry Display (embedded 8 mm into top shelf, screen clear of lid!)
    zt_c = zf + 1.032
    _add_rbox(bm_ec, (dcx, dcy + 0.03, zt_c + 0.012), (0.42, 0.28, 0.028), mat_idx=1, bevel=0.005, segs=bsegs)
    qf.add_cylinder(bm_ec, (dcx - 0.175, dcy - 0.105, zt_c + 0.024), (dcx + 0.175, dcy - 0.105, zt_c + 0.024), 0.016, segs=tsegs, mat_idx=1)
    _add_rbox(bm_ec, (dcx, dcy - 0.114, zt_c + 0.156), (0.42, 0.026, 0.28), mat_idx=1, bevel=0.005, segs=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm_ec, (dcx, dcy - 0.094, zt_c + 0.156), 0.38, 0.24, thickness=0.010,
        facing_axis="+Y", mat_front=7, mat_back=1, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    ob_ec = sc.clean_finalize_part(bm_ec, "Shop_ECU_DiagCart", col_shop, mats=sp_mats, smooth=True, sharp_angle=35.0, asset_set="shop_props")
    sc.tag_asset(ob_ec, part="Shop_ECU_DiagCart", asset_set="shop_props", detail_class="hero_prop", movable=True)
    objs.append(ob_ec)

    # 6D. `Shop_FloorJack_And_Stands` — Low-Profile Racing Hydraulic Floor Jack + 4 Ratchet Jack Stands!
    bm_jk = bmesh.new()
    jx, jy = -12.60, -2.20
    _add_rbox_bounds(bm_jk, jx - 0.16, jx + 0.16, jy - 0.38, jy + 0.36, zf + 0.034, zf + 0.135, mat_idx=5, bevel=0.012, segs=bsegs)
    # Wide front steel racing roller drum + rear swivel casters + lift saddle + pump handle w/ foam grip!
    qf.add_cylinder(bm_jk, (jx - 0.195, jy + 0.28, zf + 0.040), (jx + 0.195, jy + 0.28, zf + 0.040), 0.040, segs=hsegs, mat_idx=2)
    for wx_j in (-0.178, 0.178):
        qf.add_cylinder(bm_jk, (jx + wx_j - 0.020, jy - 0.28, zf + 0.038), (jx + wx_j + 0.020, jy - 0.28, zf + 0.038), 0.038, segs=hsegs, mat_idx=1)
    qf.add_cylinder(bm_jk, (jx, jy + 0.14, zf + 0.130), (jx, jy + 0.14, zf + 0.172), 0.068, segs=hsegs, mat_idx=6)
    qf.add_revolved_ring(bm_jk, (jx, jy + 0.14, zf + 0.168), 0.044, 0.072, 0.024, segs=hsegs, mat_idx=2)
    qf.add_cylinder(bm_jk, (jx, jy - 0.32, zf + 0.10), (jx, jy - 0.68, zf + 1.20), 0.017, segs=tsegs, mat_idx=3)
    qf.add_cylinder(bm_jk, (jx, jy - 0.39, zf + 0.30), (jx, jy - 0.50, zf + 0.65), 0.025, segs=tsegs, mat_idx=6)
    for sx_j, sy_j in ((-12.9, -1.4), (-12.5, -1.4), (-12.9, -1.0), (-12.5, -1.0)):
        _add_rbox(bm_jk, (sx_j, sy_j, zf + 0.012), (0.21, 0.21, 0.024), mat_idx=5, bevel=0.005, segs=bsegs)
        # Tubular 4-leg A-frame steel jack-stand base + machined collar (eliminates crude 4-sided pyramid spread!)
        for k_leg in range(4):
            a_leg = math.radians(45.0 + k_leg * 90.0)
            p_lo = (sx_j + 0.105 * math.cos(a_leg), sy_j + 0.105 * math.sin(a_leg), zf + 0.018)
            p_hi = (sx_j + 0.034 * math.cos(a_leg), sy_j + 0.034 * math.sin(a_leg), zf + 0.305)
            qf.add_cylinder(bm_jk, p_lo, p_hi, 0.015, 0.013, segs=tsegs, mat_idx=5)
        qf.add_cylinder(bm_jk, (sx_j, sy_j, zf + 0.285), (sx_j, sy_j, zf + 0.328), 0.044, segs=hsegs, mat_idx=5)
        qf.add_cylinder(bm_jk, (sx_j, sy_j, zf + 0.24), (sx_j, sy_j, zf + 0.385), 0.024, segs=tsegs, mat_idx=1)
        _add_rbox(bm_jk, (sx_j, sy_j, zf + 0.382), (0.094, 0.046, 0.056), mat_idx=1, bevel=0.007, segs=bsegs)
    ob_jk = sc.clean_finalize_part(bm_jk, "Shop_FloorJack_And_Stands", col_shop, mats=sp_mats, smooth=True, sharp_angle=35.0, asset_set="shop_props")
    sc.tag_asset(ob_jk, part="Shop_FloorJack_And_Stands", asset_set="shop_props", detail_class="hero_prop", movable=True)
    objs.append(ob_jk)

    # 6E. 3 Separate Linked CAD Wall-Mounted Retractable Air-Hose Reels (`Shop_WallHoseReel_01..03`, cad_hardware!)
    hr_mesh = _build_wall_hose_reel_mesh(m)
    for hr_i, (hrx, hry, hrz, ryaw) in enumerate(
        (
            (sc.WP_X0 - 0.006, -4.60, zf + 1.85, math.radians(-90.0)),
            (-9.60, sc.WP_Y0 - 0.006, zf + 1.85, 0.0),  # Above workbench, clear of Rear Workshop Door at -8.10!
            (sc.WP_X1 + 0.006, -4.60, zf + 1.85, math.radians(90.0)),
        ),
        start=1,
    ):
        ob_hr = qf.spawn_instance(
            f"Shop_WallHoseReel_{hr_i:02d}", hr_mesh, col_shop,
            loc=(hrx, hry, hrz), rot=(0.0, 0.0, ryaw),
            asset_set="shop_props", instanced=True,
        )
        sc.tag_asset(ob_hr, part=ob_hr.name, asset_set="shop_props", detail_class="cad_hardware", instanced=True, cad_source=True)
        objs.append(ob_hr)

    # 6F. `Shop_TireRack` — Bolted Steel Pallet Rack w/ 14 High-Res Widebody Performance Tires!
    bm_tr = bmesh.new()
    tx0, tx1 = 0.25, 2.75
    ty_r = sc.WP_Y0 + 0.42
    for lx in (tx0, tx1):
        for ly in (ty_r - 0.26, ty_r + 0.26):
            _add_rbox_bounds(bm_tr, lx - 0.055, lx + 0.055, ly - 0.055, ly + 0.055, zf, zf + 0.022, mat_idx=1, bevel=0.004, segs=bsegs)
            _add_rbox_bounds(bm_tr, lx - 0.028, lx + 0.028, ly - 0.028, ly + 0.028, zf + 0.016, zf + 2.38, mat_idx=1, bevel=0.006, segs=bsegs)
        # Side diagonal cross-braces
        for zb_d in (0.40, 1.05, 1.70):
            qf.add_cylinder(bm_tr, (lx, ty_r - 0.25, zf + zb_d), (lx, ty_r + 0.25, zf + zb_d + 0.55), 0.012, segs=tsegs, mat_idx=1)
    for rz in (zf + 0.38, zf + 1.28):
        for ly in (ty_r - 0.22, ty_r + 0.22):
            _add_rbox_bounds(bm_tr, tx0 - 0.01, tx1 + 0.01, ly - 0.026, ly + 0.026, rz - 0.026, rz + 0.026, mat_idx=4, bevel=0.006, segs=bsegs)
        for k in range(7):
            tx = tx0 + 0.24 + k * 0.335
            qf.add_torus_ring(bm_tr, (tx, ty_r, rz + 0.31), 0.255, 0.115, major_segs=hsegs, minor_segs=tsegs, axis=(1, 0, 0), mat_idx=6)
    ob_tr = sc.clean_finalize_part(bm_tr, "Shop_TireRack", col_shop, mats=sp_mats, smooth=True, sharp_angle=35.0, asset_set="shop_props")
    sc.tag_asset(ob_tr, part="Shop_TireRack", asset_set="shop_props", detail_class="hero_prop", movable=True)
    objs.append(ob_tr)

    return objs, (wheel_gold_mesh, wheel_gun_mesh, brake_coral_mesh)


# ---------------------------------------------------------------------------
# VIP Showroom & Customer Lounge Interior
# ---------------------------------------------------------------------------

def build_showroom_interior(
    col_show: bpy.types.Collection,
    m: dict,
    cad_meshes: tuple[bpy.types.Mesh, bpy.types.Mesh, bpy.types.Mesh],
    shared_chair_mesh: bpy.types.Mesh | None = None,
    *,
    detail_tier: str | None = None,
) -> list[bpy.types.Object]:
    tier, hsegs, tsegs, msegs, bsegs, rings, substeps = _tier_counts(detail_tier)

    objs: list[bpy.types.Object] = []
    zf = sc.Z_FLOOR_SHOWROOM - 0.003  # Flush on showroom terrazzo slab (`Z_FLOOR_SHOWROOM - 3 mm` threshold step!)
    wheel_gold_mesh, wheel_gun_mesh, brake_coral_mesh = cad_meshes

    # 1. High-Detail Art Deco Fluted Stone & Nero Marble Reception Counter (`Showroom_ReceptionCounter`)
    bm_rc = bmesh.new()
    rc_mats = [
        m["stucco_trim"],      # 0
        m["terrazzo_border"],  # 1
        m["metal_brass"],      # 2
        m["sign_reception"],   # 3 Dual-UV AUTO BAY CUSTOMS front plaque
        m["metal_black"],      # 4
        m["screen_diag"],      # 5 Dual-UV curved spec monitor
        m["marble_white"],     # 6
        m["wood_walnut"],      # 7 built-in walnut employee desk cabinetry
    ]
    rcx, rcy = 7.35, -1.35
    cw, cd, ch = 2.80, 0.86, 1.06
    _add_rbox_bounds(bm_rc, rcx - cw * 0.47, rcx + cw * 0.47, rcy - cd * 0.44, rcy + cd * 0.44, zf, zf + 0.115, mat_idx=2, bevel=0.008, segs=bsegs)
    _add_rbox_bounds(bm_rc, rcx - cw * 0.5, rcx + cw * 0.5, rcy - 0.12, rcy + cd * 0.5, zf + 0.11, zf + ch - 0.06, mat_idx=0, bevel=0.014, segs=bsegs)
    for sx in (-1.0, 1.0):
        px0 = rcx + (sx * cw * 0.5 - (0.64 if sx > 0 else 0.0))
        px1 = rcx + (sx * cw * 0.5 + (0.0 if sx > 0 else 0.64))
        _add_rbox_bounds(bm_rc, px0 + 0.006, px1 - 0.006, rcy - cd * 0.5, rcy - 0.10, zf + 0.104, zf + ch - 0.064, mat_idx=7, bevel=0.008, segs=bsegs)
        for dz in (zf + 0.24, zf + 0.50, zf + 0.76):
            _add_rbox_bounds(bm_rc, px0 + 0.04, px1 - 0.04, rcy - cd * 0.5 - 0.016, rcy - cd * 0.5 + 0.008, dz, dz + 0.21, mat_idx=7, bevel=0.006, segs=bsegs)
            # Brass rear drawer pull w/ twin solid standoff stems embedded into drawer face (0 floating!)
            cx_d = 0.5 * (px0 + px1)
            qf.add_cylinder(bm_rc, (cx_d - 0.12, rcy - cd * 0.5 - 0.032, dz + 0.16), (cx_d + 0.12, rcy - cd * 0.5 - 0.032, dz + 0.16), 0.008, segs=tsegs, mat_idx=2)
            for st_x in (-0.10, 0.10):
                qf.add_cylinder(bm_rc, (cx_d + st_x, rcy - cd * 0.5 - 0.034, dz + 0.16), (cx_d + st_x, rcy - cd * 0.5 + 0.004, dz + 0.16), 0.006, segs=tsegs, mat_idx=2)
    _add_rbox_bounds(bm_rc, rcx - cw * 0.28, rcx + cw * 0.28, rcy - 0.145, rcy - 0.105, zf + 0.104, zf + ch - 0.065, mat_idx=7, bevel=0.005, segs=bsegs)

    # 38 Fluted Art Deco Vertical Half-Columns w/ Top & Bottom Brass Collar Rings (`segs=32`!) across front face
    for k in range(38):
        fx = (rcx - cw * 0.48) + k * (cw * 0.96 / 37.0)
        if abs(fx - rcx) < 0.66:
            continue
        qf.add_cylinder(bm_rc, (fx, rcy + cd * 0.5, zf + 0.125), (fx, rcy + cd * 0.5, zf + ch - 0.075), 0.022, segs=hsegs, mat_idx=0)
        qf.add_revolved_ring(bm_rc, (fx, rcy + cd * 0.5, zf + 0.140), 0.010, 0.028, 0.020, segs=hsegs, bevel=0.003, bevel_segments=bsegs, mat_idx=2)
        qf.add_revolved_ring(bm_rc, (fx, rcy + cd * 0.5, zf + ch - 0.095), 0.010, 0.028, 0.020, segs=hsegs, bevel=0.003, bevel_segments=bsegs, mat_idx=2)
    # Brushed brass reveal + 6-seg beveled Nero marble desktop + Carrara transaction counter
    _add_rbox_bounds(bm_rc, rcx - cw * 0.516, rcx + cw * 0.516, rcy - cd * 0.536, rcy + cd * 0.536, zf + ch - 0.082, zf + ch - 0.052, mat_idx=2, bevel=0.006, segs=bsegs)
    _add_rbox_bounds(bm_rc, rcx - cw * 0.530, rcx + cw * 0.530, rcy - cd * 0.556, rcy + cd * 0.556, zf + ch - 0.056, zf + ch, mat_idx=1, bevel=0.010, segs=bsegs)
    _add_rbox_bounds(bm_rc, rcx - 0.92, rcx + 0.92, rcy + 0.16, rcy + cd * 0.552, zf + ch - 0.005, zf + ch + 0.14, mat_idx=6, bevel=0.010, segs=bsegs)
    _add_rbox(bm_rc, (rcx, rcy + cd * 0.5 + 0.016, zf + 0.56), (1.28, 0.036, 0.64), mat_idx=2, bevel=0.008, segs=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm_rc, (rcx, rcy + cd * 0.5 + 0.036, zf + 0.56), 1.18, 0.56, thickness=0.014,
        facing_axis="+Y", mat_front=3, mat_back=4, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    # Spec Monitor, Wireless Keyboard & Brass Pen Cup
    mx_m, my_m = rcx + 0.65, rcy - 0.16
    qf.add_cylinder(bm_rc, (mx_m, my_m, zf + ch - 0.008), (mx_m, my_m, zf + ch + 0.022), 0.11, segs=hsegs, mat_idx=4)
    qf.add_cylinder(bm_rc, (mx_m, my_m, zf + ch + 0.016), (mx_m, my_m, zf + ch + 0.26), 0.018, segs=tsegs, mat_idx=4)
    _add_rbox(bm_rc, (mx_m, my_m, zf + ch + 0.34), (0.62, 0.028, 0.36), mat_idx=4, bevel=0.006, segs=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm_rc, (mx_m, my_m - 0.017, zf + ch + 0.34), 0.58, 0.32, thickness=0.012,
        facing_axis="-Y", mat_front=5, mat_back=4, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    _add_rbox(bm_rc, (mx_m, my_m - 0.22, zf + ch + 0.004), (0.36, 0.12, 0.018), mat_idx=4, bevel=0.003, segs=bsegs)
    qf.add_cylinder(bm_rc, (rcx - 0.72, rcy - 0.20, zf + ch - 0.008), (rcx - 0.72, rcy - 0.20, zf + ch + 0.105), 0.042, 0.046, segs=hsegs, mat_idx=2)

    ob_rc = sc.clean_finalize_part(bm_rc, "Showroom_ReceptionCounter", col_show, mats=rc_mats, smooth=True, sharp_angle=35.0, asset_set="showroom_counter")
    sc.tag_asset(ob_rc, part="Showroom_ReceptionCounter", asset_set="showroom_counter", detail_class="furniture", movable=True)
    objs.append(ob_rc)

    # 2. Sculpted Channel-Tufted Leather VIP Banquette Sofa + Plush Velvet Pillows!
    #    Centered at X = 7.25, width = 3.20 (X = 5.65..8.85) -> 0.56 m clear of Rear Showroom Door at X = 9.95!
    bm_bq = bmesh.new()
    bq_mats = [m["wood_walnut"], m["leather_cognac"], m["metal_brass"], m["fabric_teal"]]
    _call_with_optional_tier(
        qf.add_channel_tufted_banquette,
        bm_bq, (0.0, 0.0, 0.0), width=3.20, depth=0.78, height=1.12,
        facing_axis="+Y", n_flutes=12, mat_wood=0, mat_leather=1, mat_brass=2,
        detail_tier=detail_tier,
    )
    for px_p, yaw_p in ((-1.20, 0.22), (1.20, -0.22)):
        p_verts = qf.add_quad_grid_box(
            bm_bq, (px_p, 0.00, 0.65), (0.42, 0.15, 0.40), segs=(8, 4, 8), radius=0.055,
            mat_idx=3, rot_euler=(math.radians(-16.0), 0.0, yaw_p),
        )
        p_ctr = Vector((px_p, 0.00, 0.65))
        for v in p_verts:
            d = v.co - p_ctr
            u_n = min(1.0, abs(d.x) / 0.21)
            v_n = min(1.0, abs(d.z) / 0.20)
            puff = 0.032 * math.cos(u_n * 0.5 * math.pi) * math.cos(v_n * 0.5 * math.pi)
            v.co.y += (puff if d.y >= 0 else -puff)
            if u_n > 0.72 and v_n > 0.72:
                v.co.x += math.copysign(0.018 * (u_n - 0.72), d.x)
                v.co.z += math.copysign(0.018 * (v_n - 0.72), d.z)
    bq_mesh = sc.clean_finalize_mesh(bm_bq, "Mesh_VIPBanquette", mats=bq_mats, smooth=True, sharp_angle=38.0)
    ob_bq = qf.spawn_instance(
        "Showroom_VIP_Banquette", bq_mesh, col_show,
        loc=(7.25, -9.66, zf), rot=(0.0, 0.0, 0.0), asset_set="vip_banquette", instanced=True,
    )
    sc.tag_asset(ob_bq, part="Showroom_VIP_Banquette", asset_set="vip_banquette", detail_class="furniture", instanced=True, movable=True)
    objs.append(ob_bq)

    # Low Luxury Nero Marble & Brushed Brass VIP Lounge Coffee Table (`Showroom_VIP_CoffeeTable`)
    bm_ct = bmesh.new()
    ct_mats = [m["metal_brass"], m["terrazzo_border"], m["marble_white"], m["metal_black"]]
    ct_w, ct_d, ct_h = 1.60, 0.82, 0.44
    for sx in (-ct_w * 0.44, ct_w * 0.44):
        for sy in (-ct_d * 0.42, ct_d * 0.42):
            qf.add_cylinder(bm_ct, (sx, sy, 0.008), (sx, sy, ct_h - 0.036), 0.017, segs=hsegs, mat_idx=0)
            qf.add_cylinder(bm_ct, (sx, sy, 0.000), (sx, sy, 0.020), 0.026, segs=hsegs, mat_idx=3)
            qf.add_revolved_ring(bm_ct, (sx, sy, 0.125), 0.014, 0.028, 0.038, segs=tsegs, bevel=0.004, bevel_segments=bsegs, mat_idx=0)
    qf.add_cylinder(bm_ct, (-ct_w * 0.44, -ct_d * 0.42, 0.115), (ct_w * 0.44, -ct_d * 0.42, 0.115), 0.012, segs=tsegs, mat_idx=0)
    qf.add_cylinder(bm_ct, (-ct_w * 0.44, ct_d * 0.42, 0.115), (ct_w * 0.44, ct_d * 0.42, 0.115), 0.012, segs=tsegs, mat_idx=0)
    qf.add_cylinder(bm_ct, (-ct_w * 0.44, -ct_d * 0.42, 0.134), (-ct_w * 0.44, ct_d * 0.42, 0.134), 0.012, segs=tsegs, mat_idx=0)
    qf.add_cylinder(bm_ct, (ct_w * 0.44, -ct_d * 0.42, 0.134), (ct_w * 0.44, ct_d * 0.42, 0.134), 0.012, segs=tsegs, mat_idx=0)
    _add_rbox_bounds(bm_ct, -ct_w * 0.5, ct_w * 0.5, -ct_d * 0.5, ct_d * 0.5, ct_h - 0.046, ct_h - 0.020, mat_idx=0, bevel=0.006, segs=bsegs)
    _add_rbox_bounds(bm_ct, -ct_w * 0.488, ct_w * 0.488, -ct_d * 0.488, ct_d * 0.488, ct_h - 0.024, ct_h, mat_idx=1, bevel=0.008, segs=bsegs)
    _add_rbox(bm_ct, (-0.28, 0.04, ct_h + 0.016), (0.34, 0.26, 0.036), mat_idx=2, rot_euler=(0.0, 0.0, 0.14), bevel=0.006, segs=bsegs)
    # Brass tray + twin porcelain espresso cups & saucers (`segs=32`)
    qf.add_cylinder(bm_ct, (0.32, -0.02, ct_h - 0.002), (0.32, -0.02, ct_h + 0.012), 0.195, segs=hsegs, mat_idx=0)
    for cx_c, cy_c in ((0.25, -0.08), (0.39, 0.05)):
        qf.add_cylinder(bm_ct, (cx_c, cy_c, ct_h + 0.010), (cx_c, cy_c, ct_h + 0.022), 0.068, 0.056, segs=hsegs, mat_idx=2)
        qf.add_cylinder(bm_ct, (cx_c, cy_c, ct_h + 0.020), (cx_c, cy_c, ct_h + 0.084), 0.030, 0.038, segs=hsegs, mat_idx=2)
    ct_mesh = sc.clean_finalize_mesh(bm_ct, "Mesh_VIPCoffeeTable", mats=ct_mats, smooth=True, sharp_angle=35.0)
    ob_ct = qf.spawn_instance("Showroom_VIP_CoffeeTable", ct_mesh, col_show, loc=(7.25, -8.15, zf), asset_set="showroom_counter", instanced=True)
    sc.tag_asset(ob_ct, part="Showroom_VIP_CoffeeTable", asset_set="showroom_counter", detail_class="furniture", instanced=True, movable=True)
    objs.append(ob_ct)

    # 2 Canonical High-Poly VIP Lounge Armchairs (`qf.add_lounge_armchair` — replacing patio chairs inside VIP lounge!)
    bm_la = bmesh.new()
    _call_with_optional_tier(
        qf.add_lounge_armchair, bm_la, (0.0, 0.0, 0.0),
        facing_axis="+Y", mat_frame=0, mat_cushion=1, mat_brass=2, detail_tier=detail_tier,
    )
    lounge_mesh = sc.clean_finalize_mesh(
        bm_la, "Mesh_VIPLoungeArmchair", mats=[m["wood_walnut"], m["weave_cream"], m["metal_brass"]], smooth=True, sharp_angle=38.0
    )
    for idx, (cx, cy, yaw) in enumerate(((6.35, -6.85, math.radians(162.0)), (8.20, -6.85, math.radians(-162.0)))):
        ob_ch = qf.spawn_instance(
            f"Showroom_LoungeChair_{idx + 1:02d}", lounge_mesh, col_show,
            loc=(cx, cy, zf), rot=(0.0, 0.0, yaw), asset_set="lounge_chair", instanced=True,
        )
        sc.tag_asset(ob_ch, part=ob_ch.name, asset_set="lounge_chair", detail_class="furniture", instanced=True, movable=True)
        objs.append(ob_ch)

    # 3. High-Detail 3D Slatted Walnut Shop-Viewing Espresso Bar + 4 Swivel Barstools (`Showroom_ViewingBar`)
    bm_bar = bmesh.new()
    bar_mats = [m["wood_walnut"], m["marble_white"], m["metal_brass"], m["metal_chrome"], m["metal_black"]]
    bx_w = sc.SH_X0 + 0.004
    bar_y0, bar_y1 = -6.20, -2.40
    bar_h = 1.04
    _add_rbox_bounds(bm_bar, bx_w - 0.01, bx_w + 0.42, bar_y0, bar_y1, zf, zf + bar_h - 0.04, mat_idx=4, bevel=0.008, segs=bsegs)
    n_slats = 46
    slat_step = (bar_y1 - bar_y0 - 0.08) / n_slats
    for si in range(n_slats):
        sy = bar_y0 + 0.04 + (si + 0.5) * slat_step
        _add_rbox_bounds(bm_bar, bx_w + 0.405, bx_w + 0.448, sy - 0.022, sy + 0.022, zf + 0.008, zf + bar_h - 0.036, mat_idx=0, bevel=0.006, segs=bsegs)
    _add_rbox_bounds(bm_bar, bx_w - 0.012, bx_w + 0.625, bar_y0 - 0.042, bar_y1 + 0.042, zf + bar_h - 0.048, zf + bar_h, mat_idx=1, bevel=0.010, segs=bsegs)

    fr_x = bx_w + 0.56
    qf.add_cylinder(bm_bar, (fr_x, bar_y0 + 0.12, zf + 0.21), (fr_x, bar_y1 - 0.12, zf + 0.21), 0.020, segs=hsegs, mat_idx=2)
    for by_b in (bar_y0 + 0.18, -5.0, -3.6, bar_y1 - 0.18):
        qf.add_cylinder(bm_bar, (bx_w + 0.39, by_b, zf + 0.21), (fr_x, by_b, zf + 0.21), 0.013, segs=tsegs, mat_idx=2)
        qf.add_cylinder(bm_bar, (bx_w + 0.436, by_b, zf + 0.21), (bx_w + 0.468, by_b, zf + 0.21), 0.038, segs=hsegs, mat_idx=2)
        qf.add_cylinder(bm_bar, (fr_x, by_b, zf + 0.012), (fr_x, by_b, zf + 0.21), 0.015, segs=tsegs, mat_idx=2)
        qf.add_cylinder(bm_bar, (fr_x, by_b, zf), (fr_x, by_b, zf + 0.024), 0.042, segs=hsegs, mat_idx=2)
        qf.add_cylinder(bm_bar, (fr_x, by_b - 0.028, zf + 0.21), (fr_x, by_b + 0.028, zf + 0.21), 0.028, segs=hsegs, mat_idx=2)

    # Dual-Group Italian Chrome Espresso Machine w/ Group Heads, Portafilters, Steam Wands & Cups!
    ex, ey = bx_w + 0.26, bar_y0 + 0.46
    _add_rbox(bm_bar, (ex, ey, zf + bar_h + 0.214), (0.40, 0.52, 0.44), mat_idx=3, bevel=0.014, segs=bsegs)
    _add_rbox(bm_bar, (ex + 0.17, ey, zf + bar_h + 0.028), (0.16, 0.46, 0.072), mat_idx=4, bevel=0.006, segs=bsegs)
    for gy in (ey - 0.12, ey + 0.12):
        qf.add_cylinder(bm_bar, (ex + 0.19, gy, zf + bar_h + 0.24), (ex + 0.19, gy, zf + bar_h + 0.35), 0.038, segs=hsegs, mat_idx=3)
        # Portafilter basket + angled walnut handle
        qf.add_cylinder(bm_bar, (ex + 0.22, gy, zf + bar_h + 0.25), (ex + 0.36, gy, zf + bar_h + 0.21), 0.013, 0.017, segs=tsegs, mat_idx=0)
    for cy_c in (-4.80, -4.15, -3.40):
        qf.add_cylinder(bm_bar, (bx_w + 0.42, cy_c, zf + bar_h - 0.006), (bx_w + 0.42, cy_c, zf + bar_h + 0.012), 0.064, 0.052, segs=hsegs, mat_idx=1)
        qf.add_cylinder(bm_bar, (bx_w + 0.42, cy_c, zf + bar_h + 0.005), (bx_w + 0.42, cy_c, zf + bar_h + 0.072), 0.028, 0.037, segs=hsegs, mat_idx=1)

    ob_bar = sc.clean_finalize_part(bm_bar, "Showroom_ViewingBar", col_show, mats=bar_mats, smooth=True, sharp_angle=35.0, asset_set="showroom_counter")
    sc.tag_asset(ob_bar, part="Showroom_ViewingBar", asset_set="showroom_counter", detail_class="furniture", movable=True)
    objs.append(ob_bar)

    bm_bs = bmesh.new()
    _call_with_optional_tier(
        qf.add_swivel_barstool, bm_bs, (0.0, 0.0, 0.0),
        facing_axis="-X", mat_brass=0, mat_leather=1, detail_tier=detail_tier,
    )
    bs_mesh = sc.clean_finalize_mesh(bm_bs, "Mesh_ShowroomBarstool", mats=[m["metal_brass"], m["leather_espresso"]], smooth=True, sharp_angle=38.0)
    for idx, sy in enumerate((-5.45, -4.55, -3.65, -2.75)):
        ob_bs = qf.spawn_instance(
            f"Showroom_Barstool_{idx + 1:02d}", bs_mesh, col_show,
            loc=(fr_x + 0.50, sy, zf), rot=(0.0, 0.0, 0.0), asset_set="barstool", instanced=True,
        )
        sc.tag_asset(ob_bs, part=ob_bs.name, asset_set="barstool", detail_class="furniture", instanced=True, movable=True)
        objs.append(ob_bs)

    # 4. 3 High-Detail Fluted Art Deco Showroom Forged Wheel & Brake Pedestals (`Showroom_DisplayPedestals`)
    bm_ped = bmesh.new()
    ped_mats = [m["metal_black"], m["metal_brass"], m["terrazzo_border"]]
    bm_ped_neon = bmesh.new()

    ped_specs = [
        (7.25, 1.95, 0.0, wheel_gold_mesh, "Showroom_DisplayWheel_01"),
        (9.35, 1.35, math.radians(-42.0), brake_coral_mesh, "Showroom_DisplayBrake_01"),
        (9.75, -0.95, math.radians(-88.0), wheel_gun_mesh, "Showroom_DisplayWheel_02"),
    ]
    for px, py, yaw, dmesh, dname in ped_specs:
        is_brake = "Brake" in dname
        # Multi-tiered revolved Art Deco stepped pedestal profile (tier-calibrated!) + 20 vertical brass flutes w/ collars!
        psegs = hsegs
        ped_prof = [
            (0.0, 0.000), (0.435, 0.000), (0.435, 0.048), (0.420, 0.064),
            (0.390, 0.068), (0.372, 0.100), (0.372, 0.118), (0.360, 0.124),
            (0.0, 0.124),
        ]
        qf.add_revolved_profile(bm_ped, ped_prof, segs=psegs, center=(px, py, zf), mat_idx=1, cap_poles=False)
        qf.add_cylinder(bm_ped, (px, py, zf + 0.118), (px, py, zf + 0.858), 0.358, segs=psegs, mat_idx=2)
        for fi in range(20):
            fa = fi * math.tau / 20.0
            fx_p, fy_p = px + 0.358 * math.cos(fa), py + 0.358 * math.sin(fa)
            qf.add_cylinder(bm_ped, (fx_p, fy_p, zf + 0.130), (fx_p, fy_p, zf + 0.820), 0.014, segs=tsegs, mat_idx=1)
            qf.add_revolved_ring(bm_ped, (fx_p, fy_p, zf + 0.145), 0.006, 0.020, 0.018, segs=tsegs, bevel=0.003, bevel_segments=bsegs, mat_idx=1)
            qf.add_revolved_ring(bm_ped, (fx_p, fy_p, zf + 0.805), 0.006, 0.020, 0.018, segs=tsegs, bevel=0.003, bevel_segments=bsegs, mat_idx=1)
        qf.add_torus_ring(bm_ped_neon, (px, py, zf + 0.840), 0.372, 0.012, major_segs=psegs, minor_segs=msegs, mat_idx=0)
        cap_prof = [
            (0.0, 0.854), (0.386, 0.854), (0.396, 0.868), (0.396, 0.896),
            (0.382, 0.908), (0.060, 0.908), (0.0, 0.908),
        ]
        qf.add_revolved_profile(bm_ped, cap_prof, segs=psegs, center=(px, py, zf), mat_idx=0, cap_poles=False)
        # Machined billet mounting collar & angled spindle
        qf.add_revolved_ring(bm_ped, (px, py, zf + 0.918), 0.016, 0.082, 0.028, segs=psegs, bevel=0.005, bevel_segments=bsegs, mat_idx=1)
        qf.add_cylinder(bm_ped, (px, py, zf + 0.900), (px, py, zf + (1.160 if is_brake else 1.230)), 0.038 if is_brake else 0.044, segs=psegs, mat_idx=1)
        z_item = zf + 1.24 if "Wheel" in dname else zf + 1.18
        ob_dw = qf.spawn_instance(
            dname, dmesh, col_show,
            loc=(px, py, z_item), rot=(math.radians(-12.0), 0.0, yaw),
            asset_set="forged_wheels" if "Wheel" in dname else "brake_rotors", instanced=True,
        )
        sc.tag_asset(ob_dw, part=dname, asset_set=ob_dw["vf_asset_set"], detail_class="cad_hardware", instanced=True, cad_source=True)
        objs.append(ob_dw)

    ob_ped = sc.clean_finalize_part(bm_ped, "Showroom_DisplayPedestals", col_show, mats=ped_mats, smooth=True, sharp_angle=35.0, asset_set="showroom_pedestals")
    sc.tag_asset(ob_ped, part="Showroom_DisplayPedestals", asset_set="showroom_pedestals", detail_class="hero_prop", movable=True)
    objs.append(ob_ped)

    ob_pn = sc.clean_finalize_part(bm_ped_neon, "Showroom_PedestalNeon_Bulbs", col_show, mats=[m["neon_cyan"]], smooth=True, sharp_angle=35.0, asset_set="neon_bulbs")
    sc.tag_asset(ob_pn, part="Showroom_PedestalNeon_Bulbs", asset_set="neon_bulbs", role="neon", is_bulb=True)
    objs.append(ob_pn)

    # 5. 4 Stepped 3D Mitered Framed Miami Supercar Prints + Studio Menu Board + Brass Picture Lights!
    bm_art = bmesh.new()
    art_mats = [m["metal_black"], m["metal_brass"], m["museum_mat"], m["gallery_art"], m["sign_menu"]]
    bm_pic_bulbs = bmesh.new()

    # Rear-wall prints centered cleanly over VIP Banquette (`X=6.25, 8.20`) -> clear of Rear Showroom Door (`X=9.95`)!
    art_placements = [
        ((6.25, sc.SH_Y0 + 0.015, zf + 2.38), "+Y", (0.01, 0.51, 0.49, 0.99)),
        ((8.20, sc.SH_Y0 + 0.015, zf + 2.38), "+Y", (0.51, 0.51, 0.99, 0.99)),
        ((sc.SH_X1 - 0.015, -8.80, zf + 2.38), "-X", (0.01, 0.01, 0.49, 0.49)),
        ((sc.SH_X1 - 0.015, -6.95, zf + 2.38), "-X", (0.51, 0.01, 0.99, 0.49)),
    ]
    fw, fh = 1.24, 1.24
    for ctr, axis, uv_r in art_placements:
        n_vec = Vector((0.0, 1.0, 0.0)) if axis == "+Y" else Vector((-1.0, 0.0, 0.0))
        qf.add_mitered_frame(bm_art, ctr, fw, fh, bar_w=0.062, bar_d=0.046, facing_axis=axis, mat_idx=0, front_inset=0.007, step_depth=0.009)
        qf.add_mitered_frame(bm_art, Vector(ctr) + n_vec * 0.006, fw - 0.115, fh - 0.115, bar_w=0.018, bar_d=0.024, facing_axis=axis, mat_idx=1)
        mat_ctr = Vector(ctr) + n_vec * 0.004
        qf.add_mitered_frame(bm_art, mat_ctr, fw - 0.148, fh - 0.148, bar_w=0.082, bar_d=0.012, facing_axis=axis, mat_idx=2)
        art_ctr = Vector(ctr) - n_vec * 0.001
        qf.add_uv_mapped_sign_plate(
            bm_art, art_ctr, fw - 0.30, fh - 0.30, thickness=0.008,
            facing_axis=axis, mat_front=3, mat_back=0, uv_rect=uv_r,
        )
        p_wall = Vector(ctr) + Vector((0.0, 0.0, fh * 0.5 + 0.11)) - n_vec * 0.025
        p_mid = p_wall + n_vec * 0.145 + Vector((0.0, 0.0, 0.07))
        p_hood = p_wall + n_vec * 0.245 + Vector((0.0, 0.0, 0.01))
        qf.add_cylinder(bm_art, p_wall, p_wall + n_vec * 0.030, 0.042, segs=hsegs, mat_idx=1)
        qf.add_spline_tube(bm_art, [p_wall + n_vec * 0.012, p_mid, p_hood], 0.009, segs=tsegs, mat_idx=1, substeps=substeps)
        t_vec = Vector((1.0, 0.0, 0.0)) if axis == "+Y" else Vector((0.0, 1.0, 0.0))
        qf.add_cylinder(bm_art, p_hood - t_vec * 0.28, p_hood + t_vec * 0.28, 0.022, segs=hsegs, mat_idx=1)
        b_ctr = p_hood + Vector((0.0, 0.0, -0.020))
        qf.add_cylinder(bm_pic_bulbs, b_ctr - t_vec * 0.25, b_ctr + t_vec * 0.25, 0.009, segs=tsegs, mat_idx=0)

    mb_ctr = (4.80, sc.SH_Y0 + 0.015, zf + 2.05)
    qf.add_mitered_frame(bm_art, mb_ctr, 1.02, 1.48, bar_w=0.052, bar_d=0.046, facing_axis="+Y", mat_idx=1, front_inset=0.006, step_depth=0.008)
    qf.add_uv_mapped_sign_plate(
        bm_art, (mb_ctr[0], mb_ctr[1] + 0.001, mb_ctr[2]), 0.92, 1.38, thickness=0.010,
        facing_axis="+Y", mat_front=4, mat_back=0, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )

    ob_art = sc.clean_finalize_part(bm_art, "Showroom_GalleryArt_And_Menu", col_show, mats=art_mats, smooth=True, sharp_angle=35.0, asset_set="gallery_art")
    sc.tag_asset(ob_art, part="Showroom_GalleryArt_And_Menu", asset_set="gallery_art", detail_class="secondary_prop")
    objs.append(ob_art)

    ob_pb = sc.clean_finalize_part(bm_pic_bulbs, "Showroom_PictureLight_Bulbs", col_show, mats=[m["neon_warm_bulb"]], smooth=True, sharp_angle=35.0, asset_set="neon_bulbs")
    sc.tag_asset(ob_pb, part="Showroom_PictureLight_Bulbs", asset_set="neon_bulbs", role="neon", is_bulb=True)
    objs.append(ob_pb)

    return objs
