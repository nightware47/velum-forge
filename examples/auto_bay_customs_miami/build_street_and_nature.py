r"""Velum Forge v1.3 Streetscape, Flush Welded Breeze Wall, Zero-Clip Streetlight, Separated CAD Hardware & Botanicals
for Auto Bay Customs — Miami.

Universal v1.3 Upgrades:
  - Replaces checkerboard breeze-block teeth with `vflib.arch.add_breeze_block_screen` (single flush welded manifold
    quatrefoil masonry screens — ZERO uneven depth staggers!).
  - Replaces clipping streetlight with `vflib.arch.build_streetlight_fixture` (Wang 2008 RMF curved arm + cast pole
    collar + rear slip-fitter strictly clear of separate `sc_role='neon'` LED diffuser — ZERO pole/lens clipping!).
  - Decouples CAD hardware into dedicated objects (`Street_FireHydrant`, linked `Street_TrashBin_01..02`, linked
    `Bay_SafetyBollard_01..06`) instead of merging CAD into low-poly sign posts (eliminates 843x intra-mesh mixing!).
  - Upgrades Patio Umbrellas into high-detail linked sculpted vented-canopy umbrellas (`detail_tier='high'`) with
    32-seg bases, crank-lift housings, brass ferrules, and curved scalloped canopies (`rho_norm >= 1,400`, `N_eff >= 24`).
  - Honors `include_roads` and `include_botanics` toggles cleanly via caller (`build_auto_bay_customs_miami.py`).
"""
from __future__ import annotations

import inspect
import math
import os
import random
import sys

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector
from mathutils.bvhtree import BVHTree

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import arch, detail, quadflow as qf  # noqa: E402
import scene_constants as sc  # noqa: E402


def _call_with_optional_tier(fn, *args, detail_tier: str = "high", **kwargs):
    """Pass `detail_tier` if the `vflib.quadflow` helper supports it (forward/backward safe)."""
    sig = inspect.signature(fn)
    if "detail_tier" in sig.parameters:
        kwargs["detail_tier"] = detail_tier
    return fn(*args, **kwargs)


def _add_uv_quad_top(
    bm: bmesh.types.BMesh,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    mat_top: int,
    mat_side: int,
    uv_rect=(0.0, 0.0, 1.0, 1.0),
) -> None:
    vb = [bm.verts.new((x0, y0, z0)), bm.verts.new((x1, y0, z0)), bm.verts.new((x1, y1, z0)), bm.verts.new((x0, y1, z0))]
    vt = [bm.verts.new((x0, y0, z1)), bm.verts.new((x1, y0, z1)), bm.verts.new((x1, y1, z1)), bm.verts.new((x0, y1, z1))]
    f_top = bm.faces.new(vt)
    f_top.material_index = mat_top
    f_bot = bm.faces.new(list(reversed(vb)))
    f_bot.material_index = mat_side
    sides = []
    for k in range(4):
        kn = (k + 1) % 4
        sf = bm.faces.new((vb[k], vb[kn], vt[kn], vt[k]))
        sf.material_index = mat_side
        sides.append(sf)

    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    guv_layer = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")
    u0, v0, u1, v1 = uv_rect
    corners = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    for lp, (u, v) in zip(f_top.loops, corners):
        lp[uv_layer].uv = (u, v)
        lp[guv_layer].uv = (u, v)
    for sf in [f_bot] + sides:
        for lp in sf.loops:
            lp[uv_layer].uv = (0.02, 0.02)
            lp[guv_layer].uv = (0.02, 0.02)


def build_road_and_sidewalks(col_street: bpy.types.Collection, m: dict) -> list[bpy.types.Object]:
    """Build 100% watertight multi-region roads, curbs, driveway ramp, forecourt & curved SE showroom sidewalk.

    Uses `vflib.arch.build_watertight_pavement_regions` + `vflib.arch.add_site_pavement_slab` so every XY cell
    inside site bounds shares exact vertices with ZERO linear seam cracks, ZERO enclosed pits, and ZERO Z-fighting!
    """
    objs: list[bpy.types.Object] = []

    ccx = sc.ROAD_SIDE_X - sc.CURB_CORNER_R   # 11.10
    ccy = sc.ROAD_FRONT_Y - sc.CURB_CORNER_R  # 6.10

    # 1. Monolithic Shared-Vertex Asphalt Roadbed + Continuous Welded Curbs + Sloped Driveway Ramp
    bm_rd = bmesh.new()
    rd_mats = [
        m["road_blvd"],      # 0 front boulevard (AB_Road_Blvd)
        m["road_side"],      # 1 east side street (AB_Road_Side)
        m["plinth_dark"],    # 2 sub-base / curved-corner road apron / skirt
        m["curb_grey"],      # 3 concrete grey street curbs
        m["curb_yellow"],    # 4 Miami yellow no-parking corner curb
        m["concrete_apron"], # 5 sloped concrete driveway apron ramp
    ]
    # Full site roadbed from Z_BASE=0.000 to Z_ROAD=0.300 (one unbroken watertight plinth base!)
    arch.build_watertight_pavement_regions(
        None,
        regions=[
            {"bounds": (sc.SITE_X0, 0.0, sc.ROAD_FRONT_Y, sc.SITE_Y1), "z_top": sc.Z_ROAD, "mat_top": 0, "mat_side": 2, "mat_bot": 2},
            {"bounds": (0.0, sc.SITE_X1, sc.ROAD_FRONT_Y, sc.SITE_Y1), "z_top": sc.Z_ROAD, "mat_top": 0, "mat_side": 2, "mat_bot": 2},
            {"bounds": (sc.ROAD_SIDE_X, sc.SITE_X1, 1.00, sc.ROAD_FRONT_Y), "z_top": sc.Z_ROAD, "mat_top": 1, "mat_side": 2, "mat_bot": 2},
            {"bounds": (sc.ROAD_SIDE_X, sc.SITE_X1, sc.SITE_Y0, 1.00), "z_top": sc.Z_ROAD, "mat_top": 1, "mat_side": 2, "mat_bot": 2},
            {"bounds": (sc.SITE_X0, sc.ROAD_SIDE_X, sc.SITE_Y0, sc.ROAD_FRONT_Y), "z_top": sc.Z_ROAD, "mat_top": 2, "mat_side": 2, "mat_bot": 2},
            # Sloped Concrete Driveway Apron Ramp embedded 14 mm into flanking sidewalks/curbs & 12 mm into forecourt (0 gap, 0 ZF!)
            {
                "bounds": (-13.214, 2.614, 7.408, 8.54),
                "slope_axis": "y",
                "z_start": sc.Z_SW - 0.001,
                "z_end": sc.Z_ROAD + 0.010,
                "z_bot": sc.Z_ROAD - 0.04,
                "mat_top": 5,
                "mat_side": 5,
                "mat_bot": 5,
            },
        ],
        base_z_top=sc.Z_ROAD,
        base_z_bot=sc.Z_BASE,
        bm=bm_rd,
    )

    # Assign continuous loop-level GraphicUV & UVMap onto road asphalt top quads (zero mesh split at X=0 / Y=1!)
    uv_layer = bm_rd.loops.layers.uv.get("UVMap") or bm_rd.loops.layers.uv.new("UVMap")
    guv_layer = bm_rd.loops.layers.uv.get("GraphicUV") or bm_rd.loops.layers.uv.new("GraphicUV")
    for f in bm_rd.faces:
        c = f.calc_center_median()
        if f.normal.z > 0.9 and f.material_index == 0:
            x_base = sc.SITE_X0 if c.x < 0.0 else 0.0
            for lp in f.loops:
                u = max(0.0, min(1.0, (lp.vert.co.x - x_base) / 18.0))
                v = max(0.0, min(1.0, (lp.vert.co.y - sc.ROAD_FRONT_Y) / (sc.SITE_Y1 - sc.ROAD_FRONT_Y)))
                lp[uv_layer].uv = (u, v)
                lp[guv_layer].uv = (u, v)
        elif f.normal.z > 0.9 and f.material_index == 1:
            for lp in f.loops:
                u = max(0.0, min(1.0, (lp.vert.co.x - sc.ROAD_SIDE_X) / (sc.SITE_X1 - sc.ROAD_SIDE_X)))
                if c.y >= 1.0:
                    v = max(0.0, min(1.0, (lp.vert.co.y - 1.0) / (sc.ROAD_FRONT_Y - 1.0)))
                else:
                    t_y = max(0.0, min(1.0, (lp.vert.co.y - sc.SITE_Y0) / (1.0 - sc.SITE_Y0)))
                    v = 0.45 + t_y * (0.98 - 0.45)
                lp[uv_layer].uv = (u, v)
                lp[guv_layer].uv = (u, v)
        else:
            for lp in f.loops:
                lp[guv_layer].uv = (0.02, 0.02)

    # Concrete Street Curbs: West grey curb + ONE continuous welded East->SE-Corner->Front curb (0 gap at Y=0.50!)
    # End caps stepped >= 4 mm from sidewalk ends & embedded >= 20 mm into ramp -> 0 coplanar Z-fighting!
    qf.add_box_bounds(
        bm_rd, sc.SITE_X0 + 0.008, -13.192, sc.ROAD_FRONT_Y - 0.24, sc.ROAD_FRONT_Y + 0.016,
        sc.Z_ROAD - 0.04, sc.Z_SW + 0.008, mat_idx=3, bevel=0.016,
    )
    fp_curb = arch.Footprint2D.from_corners(
        [
            (sc.ROAD_SIDE_X, sc.SITE_Y0 + 0.008, 0.0),
            (sc.ROAD_SIDE_X, 0.50, 0.0),
            (sc.ROAD_SIDE_X, sc.ROAD_FRONT_Y, sc.CURB_CORNER_R),
            (2.592, sc.ROAD_FRONT_Y, 0.0),
        ],
        closed=False,
        detail_tier="high",
    )
    curb_prof = [
        (-0.24, sc.Z_ROAD - 0.04),
        (0.016, sc.Z_ROAD - 0.04),
        (0.016, sc.Z_SW - 0.008),
        (0.000, sc.Z_SW + 0.008),
        (-0.224, sc.Z_SW + 0.008),
        (-0.24, sc.Z_SW - 0.008),
    ]
    n_faces_pre_curb = len(bm_rd.faces)
    arch.sweep_profile_along_path(bm_rd, fp_curb, curb_prof, closed_path=False, up_lock="+Z", mat_idx=4, z_base=0.0)
    bm_rd.faces.ensure_lookup_table()
    for f in bm_rd.faces[n_faces_pre_curb:]:
        if f.calc_center_median().y < 0.50:
            f.material_index = 3
        for lp in f.loops:
            lp[guv_layer].uv = (0.02, 0.02)

    ob_rd = sc.clean_finalize_part(
        bm_rd, "Street_RoadAndCurbs", col_street, mats=rd_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="street",
    )
    ob_rd["vf_arch_role"] = "site_ground"
    sc.tag_asset(ob_rd, part="Street_RoadAndCurbs", asset_set="street", detail_class="site_ground")
    objs.append(ob_rd)

    # 2. Monolithic Watertight Forecourt + West/East/Curved-SE Sidewalk (`build_watertight_pavement_regions` +
    #    welded SE quarter-circle `add_site_pavement_slab` -> 0 seam cracks, 0 enclosed pits at (2.88, 7.87)!)
    #    Seated at z_sw_bot = Z_ROAD - 0.025 (15 mm above curb/ramp z_bot, 275 mm above Z_BASE) & inset 4 mm at
    #    outer site edge (-17.996, -13.996) -> ZERO coplanar Z-fighting with Street_RoadAndCurbs!
    bm_sw = bmesh.new()
    sw_mats = [m["concrete_apron"], m["sidewalk_pink"], m["epoxy_stripe_cyan"], m["epoxy_stripe_yellow"]]
    z_sw_bot = sc.Z_ROAD - 0.025
    x_sw_west = sc.SITE_X0 + 0.004
    y_sw_south = sc.SITE_Y0 + 0.004
    curb_tuck = 0.18  # Tucks 60 mm cleanly inside the 240 mm wide raised curbs -> 0 seam crack, 0 ZF!
    y_sw_front = sc.ROAD_FRONT_Y - curb_tuck  # 8.32
    x_sw_east = sc.ROAD_SIDE_X - curb_tuck    # 13.32
    r_sw = sc.CURB_CORNER_R - curb_tuck       # 2.22

    arch.build_watertight_pavement_regions(
        None,
        regions=[
            {"bounds": (x_sw_west, 3.20, y_sw_south, 7.42), "z_top": sc.Z_SW, "mat_top": 0, "mat_side": 0, "mat_bot": 0},
            {"bounds": (x_sw_west, -13.20, 7.42, y_sw_front), "z_top": sc.Z_SW, "mat_top": 1, "mat_side": 1, "mat_bot": 1},
            {"bounds": (2.60, 3.20, 7.42, y_sw_front), "z_top": sc.Z_SW, "mat_top": 1, "mat_side": 1, "mat_bot": 1},
            {"bounds": (3.20, ccx, y_sw_south, y_sw_front), "z_top": sc.Z_SW, "mat_top": 1, "mat_side": 1, "mat_bot": 1},
            {"bounds": (ccx, x_sw_east, y_sw_south, ccy), "z_top": sc.Z_SW, "mat_top": 1, "mat_side": 1, "mat_bot": 1},
        ],
        base_z_top=sc.Z_SW,
        base_z_bot=z_sw_bot,
        bm=bm_sw,
    )

    # Welded SE curved quarter-circle corner slab meeting the rectangular grid flush along X=ccx & Y=ccy!
    n_arc = 18
    corner_pts = [(ccx, ccy)]
    for k in range(n_arc + 1):
        a = (0.5 * math.pi) * (k / n_arc)
        corner_pts.append((ccx + r_sw * math.cos(a), ccy + r_sw * math.sin(a)))
    corner_pts.append((ccx, 7.42))
    fp_sw_corner = arch.Footprint2D(corner_pts, closed=True, is_ccw=True)
    arch.add_site_pavement_slab(bm_sw, fp_sw_corner, sc.Z_SW, z_bot=z_sw_bot, mat_top=1, mat_bot=1, mat_side=1)

    # Remove the internal opposing vertical seam faces along (X=ccx, Y in [ccy, y_sw_front]) and
    # (Y=ccy, X in [ccx, x_sw_east]) and weld T-junctions -> ONE monolithic 0-non-manifold sidewalk slab!
    bm_sw.normal_update()
    internal_seam_faces = []
    for f in bm_sw.faces:
        if abs(f.normal.z) > 0.2:
            continue
        c = f.calc_center_median()
        if abs(c.x - ccx) < 1e-3 and (ccy + 0.01) < c.y < (y_sw_front - 0.01):
            internal_seam_faces.append(f)
        elif abs(c.y - ccy) < 1e-3 and (ccx + 0.01) < c.x < (x_sw_east - 0.01):
            internal_seam_faces.append(f)
    if internal_seam_faces:
        bmesh.ops.delete(bm_sw, geom=internal_seam_faces, context="FACES")
    bmesh.ops.remove_doubles(bm_sw, verts=list(bm_sw.verts), dist=1e-4)
    arch.weld_t_junctions_bmesh(bm_sw, tol=1e-4)

    for bx in sc.BAY_CENTERS:
        qf.add_box_bounds(bm_sw, bx - 1.98, bx - 1.88, 3.70, 7.20, sc.Z_SW - 0.003, sc.Z_SW + 0.0035, mat_idx=2)
        qf.add_box_bounds(bm_sw, bx + 1.88, bx + 1.98, 3.70, 7.20, sc.Z_SW - 0.003, sc.Z_SW + 0.0035, mat_idx=2)
    qf.add_box_bounds(bm_sw, 12.10, 12.95, 5.10, 5.85, sc.Z_SW - 0.003, sc.Z_SW + 0.006, mat_idx=3, bevel=0.002)

    ob_sw = sc.clean_finalize_part(
        bm_sw, "Street_SidewalksAndApron", col_street, mats=sw_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="street", weld_tol=0.0,
    )
    ob_sw["vf_arch_role"] = "site_ground"
    sc.tag_asset(ob_sw, part="Street_SidewalksAndApron", asset_set="street", detail_class="site_ground")
    objs.append(ob_sw)

    return objs


def _build_patio_umbrella_mesh(m: dict, detail_tier: str | None = None) -> bpy.types.Mesh:
    """Tier-calibrated Architectural Vented Miami-Teal Patio Umbrella (Z_min=0.000, revolved base, crank-lift & scalloped canopy)."""
    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs = tier.resolve_segs("hero")
    rsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")
    bm = bmesh.new()
    um_mats = [m["metal_black"], m["wood_walnut"], m["umbrella_teal"], m["metal_brass"]]

    # 1. Turned cast-iron weighted base w/ concentric step rings + clamp collar & brass thumbscrew
    base_prof = [
        (0.0, 0.000), (0.285, 0.000), (0.285, 0.018), (0.272, 0.032),
        (0.245, 0.038), (0.235, 0.052), (0.185, 0.062), (0.140, 0.072),
        (0.062, 0.088), (0.056, 0.145), (0.048, 0.310), (0.054, 0.325),
        (0.054, 0.348), (0.036, 0.354), (0.0, 0.354),
    ]
    qf.add_revolved_profile(bm, base_prof, segs=hsegs, center=(0.0, 0.0, 0.0), mat_idx=0, cap_poles=False)
    # 8 radial decorative base ribs + brass lock knob
    for k in range(8):
        a = k * math.tau / 8.0
        qf.add_cylinder(bm, (0.065 * math.cos(a), 0.065 * math.sin(a), 0.070), (0.255 * math.cos(a), 0.255 * math.sin(a), 0.036), 0.011, 0.008, segs=rsegs, mat_idx=0)
    qf.add_cylinder(bm, (0.045, 0.0, 0.28), (0.095, 0.0, 0.28), 0.010, 0.010, segs=rsegs, mat_idx=3)
    qf.add_cylinder(bm, (0.090, 0.0, 0.28), (0.114, 0.0, 0.28), 0.022, 0.020, segs=hsegs, mat_idx=3)

    # 2. Turned hardwood pole + cast crank-lift gearbox + crank arm + upper & lower brass runner hubs + turned finial
    qf.add_cylinder(bm, (0.0, 0.0, 0.33), (0.0, 0.0, 2.76), 0.027, 0.025, segs=hsegs, mat_idx=1)
    # Crank-lift housing at Z=1.18 m
    qf.add_cylinder(bm, (0.0, 0.0, 1.09), (0.0, 0.0, 1.27), 0.038, 0.038, segs=hsegs, mat_idx=0)
    qf.add_box(bm, (0.046, 0.0, 1.18), (0.062, 0.052, 0.135), mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    crank_pts = [(0.070, 0.0, 1.18), (0.115, 0.0, 1.18), (0.115, 0.095, 1.14), (0.165, 0.095, 1.14)]
    qf.add_spline_tube(bm, crank_pts, 0.008, segs=rsegs, mat_idx=3, fillet_radius=0.018, fillet_arc_segs=4)
    qf.add_cylinder(bm, (0.135, 0.095, 1.14), (0.195, 0.095, 1.14), 0.013, 0.012, segs=rsegs, mat_idx=0)
    # Brass pole mid-coupler, runner hub, crown notch & turned top finial (inner bore 0.012 strictly inside pole!)
    for z_ring, r_o, h_r in ((1.62, 0.034, 0.045), (2.06, 0.052, 0.110), (2.58, 0.050, 0.070)):
        qf.add_revolved_ring(bm, (0.0, 0.0, z_ring), 0.012, r_o, h_r, segs=hsegs, bevel=0.005, bevel_segments=bsegs, mat_idx=3)
    finial_prof = [
        (0.0, 2.72), (0.044, 2.72), (0.048, 2.745), (0.024, 2.775),
        (0.046, 2.815), (0.034, 2.850), (0.012, 2.885), (0.0, 2.900),
    ]
    qf.add_revolved_profile(bm, finial_prof, segs=hsegs, center=(0.0, 0.0, 0.0), mat_idx=3, cap_poles=False)

    # 3. 8 Hardwood Ribs, Stretchers & Brass End Ferrules (strictly 28 mm below scalloped canopy underside -> 0 ZF!)
    r_can, z_peak, z_rim = 1.32, 2.66, 2.26
    for k in range(8):
        a = k * math.tau / 8.0
        ca, sa = math.cos(a), math.sin(a)
        px0, py0 = 0.024 * ca, 0.024 * sa
        rx, ry = r_can * ca, r_can * sa
        mx, my = 0.56 * rx, 0.56 * ry
        qf.add_cylinder(bm, (px0, py0, 2.06), (mx, my, z_rim + 0.12), 0.011, 0.010, segs=rsegs, mat_idx=1)
        qf.add_cylinder(bm, (px0, py0, z_peak - 0.095), (rx, ry, z_rim - 0.044), 0.011, 0.009, segs=rsegs, mat_idx=1)
        # Vertical brass fabric-clip pin anchoring each rib solidly into the lower canopy pocket (0 enclosed/floating!)
        qf.add_cylinder(bm, (0.62 * rx, 0.62 * ry, z_rim + 0.09), (0.62 * rx, 0.62 * ry, z_rim + 0.20), 0.009, segs=rsegs, mat_idx=3)
        # Brass ferrule tip at each rib end
        qf.add_cylinder(bm, (rx * 0.96, ry * 0.96, z_rim - 0.028), (rx * 1.015, ry * 1.015, z_rim - 0.050), 0.013, 0.011, segs=rsegs, mat_idx=3)

    # 4. Sculpted Thick Curved Double-Tier Vented Octagonal Canopy (multiple of 8 bounded by tier.hero_segs!)
    n_circ = max(8, (hsegs // 8) * 8)
    n_rad = max(4, hsegs // 4)
    thick = 0.016

    def _add_canopy_tier(r0: float, r1: float, z_top_t: float, z_bot_t: float, add_valance: bool):
        rings_t = []
        rings_b = []
        for ir in range(n_rad + 1):
            t = ir / n_rad
            rr_base = r0 + (r1 - r0) * t
            z_base = z_top_t + (z_bot_t - z_top_t) * (t ** 1.18) - 0.026 * math.sin(math.pi * t)
            rt_l, rb_l = [], []
            for ic in range(n_circ):
                a = ic * math.tau / n_circ
                sub_ang = (a % (math.tau / 8.0)) / (math.tau / 8.0)
                scallop = math.sin(math.pi * sub_ang)
                r_eff = rr_base * (1.0 - 0.024 * scallop * t)
                z_eff = z_base - 0.022 * scallop * (t ** 0.9)
                rt_l.append(bm.verts.new((r_eff * math.cos(a), r_eff * math.sin(a), z_eff + thick * 0.5)))
                rb_l.append(bm.verts.new((r_eff * math.cos(a), r_eff * math.sin(a), z_eff - thick * 0.5)))
            rings_t.append(rt_l)
            rings_b.append(rb_l)
        for ir in range(n_rad):
            for ic in range(n_circ):
                icn = (ic + 1) % n_circ
                bm.faces.new((rings_t[ir][ic], rings_t[ir + 1][ic], rings_t[ir + 1][icn], rings_t[ir][icn])).material_index = 2
                bm.faces.new((rings_b[ir][icn], rings_b[ir + 1][icn], rings_b[ir + 1][ic], rings_b[ir][ic])).material_index = 2
        for ic in range(n_circ):
            icn = (ic + 1) % n_circ
            bm.faces.new((rings_t[0][icn], rings_b[0][icn], rings_b[0][ic], rings_t[0][ic])).material_index = 2
        if add_valance:
            val_t, val_b = [], []
            for ic in range(n_circ):
                a = ic * math.tau / n_circ
                sub_ang = (a % (math.tau / 8.0)) / (math.tau / 8.0)
                drop = 0.145 + 0.028 * math.sin(math.pi * sub_ang)
                p_rim_t = rings_t[-1][ic].co
                p_rim_b = rings_b[-1][ic].co
                val_t.append(bm.verts.new((p_rim_t.x * 1.005, p_rim_t.y * 1.005, p_rim_t.z - drop)))
                val_b.append(bm.verts.new((p_rim_b.x * 0.995, p_rim_b.y * 0.995, p_rim_b.z - drop)))
            for ic in range(n_circ):
                icn = (ic + 1) % n_circ
                bm.faces.new((rings_t[-1][ic], val_t[ic], val_t[icn], rings_t[-1][icn])).material_index = 2
                bm.faces.new((rings_b[-1][icn], val_b[icn], val_b[ic], rings_b[-1][ic])).material_index = 2
                bm.faces.new((val_t[ic], val_b[ic], val_b[icn], val_t[icn])).material_index = 2
        else:
            for ic in range(n_circ):
                icn = (ic + 1) % n_circ
                bm.faces.new((rings_t[-1][ic], rings_b[-1][ic], rings_b[-1][icn], rings_t[-1][icn])).material_index = 2

    # Main lower octagonal canopy + cleanly separated raised Miami wind-vent upper cap tier (anchored onto pole!)
    _add_canopy_tier(0.24, r_can, z_peak - 0.03, z_rim, add_valance=True)
    _add_canopy_tier(0.018, 0.44, z_peak + 0.09, z_peak + 0.005, add_valance=False)

    return sc.clean_finalize_mesh(bm, "Mesh_MiamiPatioUmbrella", mats=um_mats, smooth=True, sharp_angle=38.0)


def build_patio_breeze_and_furniture(
    col_patio: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "high",
) -> tuple[list[bpy.types.Object], bpy.types.Mesh, list[tuple[float, float, float]]]:
    objs: list[bpy.types.Object] = []
    obstacles: list[tuple[float, float, float]] = []
    zsw = sc.Z_SW
    z_embed = zsw - 0.004  # Structural masonry base seated 4 mm into sidewalk -> 0 back-to-back!

    # 1. FLUSH WELDED White Miami Quatrefoil Breeze-Block Screen Wall (`vflib.arch.add_breeze_block_screen`!)
    #    ZERO checkerboard depth staggers, ZERO stepped teeth, edges embedded 14 mm into posts/curb/coping -> 0 ZF, 0 b2b!
    bm_bb = bmesh.new()
    bb_mats = [m["breeze_block"], m["stucco_trim"], m["concrete_base"]]
    z_b0 = zsw + 0.24
    row_h = 0.295
    scr_h = 3 * row_h

    # Front screen run (`X = 4.86 .. 9.64`, 16 cols x 3 rows, exact flush thickness `0.115 m`!)
    qf.add_box_bounds(bm_bb, 4.72, 9.78, 7.365, 7.575, z_embed - 0.006, z_b0 + 0.014, mat_idx=2, bevel=0.008)
    qf.add_box_bounds(bm_bb, 4.60, 4.876, 7.340, 7.600, z_embed - 0.010, z_b0 + scr_h + 0.020, mat_idx=1, bevel=0.008)
    qf.add_box_bounds(bm_bb, 9.624, 9.90, 7.340, 7.600, z_embed - 0.010, z_b0 + scr_h + 0.020, mat_idx=1, bevel=0.008)
    arch.add_breeze_block_screen(
        bm_bb,
        origin=(7.25, 7.47, z_b0),
        cols=16,
        rows=3,
        block_size=4.78 / 16.0,
        height=row_h,
        depth=0.115,
        facing_axis="+Y",
        style="quatrefoil",
        mat_idx=0,
        n_ring=24,
        anchor="bottom_center",
    )
    qf.add_box_bounds(bm_bb, 4.58, 9.92, 7.315, 7.625, z_b0 + scr_h - 0.014, z_b0 + scr_h + 0.088, mat_idx=1, bevel=0.010)

    # Right return wing (`Y = 5.545 .. 7.365`, 6 cols x 3 rows, ends embedded 15 mm into both piers!)
    qf.add_box_bounds(bm_bb, 9.655, 9.865, 5.44, 7.38, z_embed - 0.002, z_b0 + 0.010, mat_idx=2, bevel=0.008)
    qf.add_box_bounds(bm_bb, 9.635, 9.885, 5.31, 5.565, z_embed - 0.010, z_b0 + scr_h + 0.020, mat_idx=1, bevel=0.008)
    arch.add_breeze_block_screen(
        bm_bb,
        origin=(9.76, 6.455, z_b0),
        cols=6,
        rows=3,
        block_size=1.82 / 6.0,
        height=row_h,
        depth=0.115,
        facing_axis="+X",
        style="quatrefoil",
        mat_idx=0,
        n_ring=24,
        anchor="bottom_center",
    )
    qf.add_box_bounds(bm_bb, 9.615, 9.905, 5.29, 7.36, z_b0 + scr_h - 0.010, z_b0 + scr_h + 0.080, mat_idx=1, bevel=0.010)

    ob_bb = sc.clean_finalize_part(
        bm_bb, "Patio_QuatrefoilBreezeWall", col_patio, mats=bb_mats, smooth=True, sharp_angle=35.0, asset_set="breeze_wall"
    )
    sc.tag_asset(ob_bb, part="Patio_QuatrefoilBreezeWall", asset_set="breeze_wall", detail_class="arch_shell")
    objs.append(ob_bb)

    # 2. Linked Parisian/Miami Bistro Chairs & Marble Tables (resting FLUSH at `zsw`!)
    bm_ch = bmesh.new()
    _call_with_optional_tier(
        qf.add_parisian_bistro_chair, bm_ch, (0.0, 0.0, 0.0),
        facing_axis="+Y", mat_frame=0, mat_weave=1, mat_brass=2, detail_tier=detail_tier,
    )
    shared_chair_mesh = sc.clean_finalize_mesh(
        bm_ch, "Mesh_MiamiPatioChair", mats=[m["wood_rattan"], m["weave_cream"], m["metal_brass"]], smooth=True, sharp_angle=38.0,
    )

    bm_tb = bmesh.new()
    _call_with_optional_tier(
        qf.add_parisian_bistro_table, bm_tb, (0.0, 0.0, 0.0),
        top_radius=0.36, height=0.745, mat_iron=0, mat_marble=1, mat_brass=2, detail_tier=detail_tier,
    )
    tier_p = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs_p = tier_p.resolve_segs("hero")
    for cx_e, cy_e in ((-0.14, 0.08), (0.14, -0.09)):
        qf.add_cylinder(bm_tb, (cx_e, cy_e, 0.743), (cx_e, cy_e, 0.753), 0.064, 0.052, segs=hsegs_p, mat_idx=1)
        qf.add_cylinder(bm_tb, (cx_e, cy_e, 0.750), (cx_e, cy_e, 0.812), 0.028, 0.036, segs=hsegs_p, mat_idx=1)
    table_mesh = sc.clean_finalize_mesh(
        bm_tb, "Mesh_MiamiPatioTable", mats=[m["metal_black"], m["marble_white"], m["metal_brass"]], smooth=True, sharp_angle=38.0,
    )

    patio_tables = [(6.25, 5.90), (8.35, 5.90)]
    c_idx = 0
    for t_i, (tx, ty) in enumerate(patio_tables):
        ob_t = qf.spawn_instance(
            f"Patio_BistroTable_{t_i + 1:02d}", table_mesh, col_patio,
            loc=(tx, ty, zsw), asset_set="patio_table", instanced=True,
        )
        sc.tag_asset(ob_t, part=ob_t.name, asset_set="patio_table", detail_class="furniture", instanced=True, movable=True)
        objs.append(ob_t)
        obstacles.append((tx, ty, 0.42))

        for ang_deg in (35.0, 215.0):
            c_idx += 1
            a = math.radians(ang_deg)
            cx, cy = tx + 0.68 * math.cos(a), ty + 0.68 * math.sin(a)
            yaw = math.atan2(ty - cy, tx - cx) - 0.5 * math.pi
            ob_c = qf.spawn_instance(
                f"Patio_BistroChair_{c_idx:02d}", shared_chair_mesh, col_patio,
                loc=(cx, cy, zsw), rot=(0.0, 0.0, yaw), asset_set="patio_chair", instanced=True,
            )
            sc.tag_asset(ob_c, part=ob_c.name, asset_set="patio_chair", detail_class="furniture", instanced=True, movable=True)
            objs.append(ob_c)

    # 3. 2 Linked High-Detail Vented Miami-Teal Patio Umbrellas (flush at `zsw`!)
    um_mesh = _build_patio_umbrella_mesh(m, detail_tier=detail_tier)
    for u_i, (ux, uy) in enumerate(((7.30, 6.65), (12.15, -1.35)), start=1):
        obstacles.append((ux, uy, 0.34))
        ob_um = qf.spawn_instance(
            f"Patio_Umbrella_{u_i:02d}", um_mesh, col_patio,
            loc=(ux, uy, zsw), asset_set="patio_umbrellas", instanced=True,
        )
        sc.tag_asset(ob_um, part=ob_um.name, asset_set="patio_umbrellas", detail_class="furniture", instanced=True, movable=True)
        objs.append(ob_um)

    return objs, shared_chair_mesh, obstacles


def build_monument_and_street_hardware(
    col_street: bpy.types.Collection,
    m: dict,
    obstacles: list[tuple[float, float, float]],
    *,
    detail_tier: str | None = None,
) -> list[bpy.types.Object]:
    tier_st = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs_st = tier_st.resolve_segs("hero")
    tsegs_st = tier_st.resolve_segs("tube")
    objs: list[bpy.types.Object] = []
    zsw = sc.Z_SW
    z_embed = zsw - 0.004

    # 1. Freestanding Miami Art Deco Monument Pylon Sign (UNOBSTRUCTED at SE Corner Plaza!)
    bm_py = bmesh.new()
    py_mats = [m["stucco_trim"], m["metal_black"], m["metal_steel"], m["sign_pylon"], m["concrete_base"]]
    bm_py_neon = bmesh.new()

    qf.add_box_bounds(bm_py, -0.92, 0.92, -0.34, 0.34, 0.0, 0.365, mat_idx=4, bevel=0.012)
    qf.add_box_bounds(bm_py, -0.82, 0.82, -0.26, 0.26, 0.355, 0.646, mat_idx=0, bevel=0.010)
    qf.add_box_bounds(bm_py, -0.68, 0.68, -0.18, 0.18, 0.638, 3.388, mat_idx=1, bevel=0.012)
    for sx in (-0.78, 0.78):
        qf.add_box_bounds(bm_py, sx - 0.112, sx + 0.112, -0.222, 0.222, 0.630, 3.55, mat_idx=0, bevel=0.010)
        qf.add_box_bounds(bm_py, sx - 0.16, sx + 0.16, -0.158, 0.158, 0.624, 3.10, mat_idx=2, bevel=0.008)
    qf.add_box_bounds(bm_py, -0.62, 0.62, -0.20, 0.20, 3.378, 3.686, mat_idx=0, bevel=0.010)
    qf.add_box_bounds(bm_py, -0.36, 0.36, -0.16, 0.16, 3.678, 3.92, mat_idx=2, bevel=0.008)
    qf.add_uv_mapped_sign_plate(bm_py, (0.0, 0.184, 2.02), 1.24, 2.52, thickness=0.022, facing_axis="+Y", mat_front=3, mat_back=1)
    qf.add_uv_mapped_sign_plate(bm_py, (0.0, -0.184, 2.02), 1.24, 2.52, thickness=0.022, facing_axis="-Y", mat_front=3, mat_back=1)
    for sx in (-0.78, 0.78):
        for sy in (-0.232, 0.232):
            qf.add_cylinder(bm_py_neon, (sx, sy, 0.76), (sx, sy, 3.44), 0.018, segs=tsegs_st, mat_idx=0)

    py_mesh = sc.clean_finalize_mesh(bm_py, "Mesh_MonumentPylonSign", mats=py_mats, smooth=True, sharp_angle=35.0)
    py_neon_mesh = sc.clean_finalize_mesh(bm_py_neon, "Mesh_MonumentPylonNeon", mats=[m["neon_cyan"]], smooth=True, sharp_angle=35.0)
    py_loc = (11.35, 5.85, z_embed)
    py_rot = (0.0, 0.0, math.radians(-38.0))
    ob_py = qf.spawn_instance("Street_MonumentPylonSign", py_mesh, col_street, loc=py_loc, rot=py_rot, asset_set="signage", instanced=False)
    sc.tag_asset(ob_py, part="Street_MonumentPylonSign", asset_set="signage", detail_class="secondary_prop")
    ob_pyn = qf.spawn_instance("Street_MonumentPylonNeon_Bulbs", py_neon_mesh, col_street, loc=py_loc, rot=py_rot, asset_set="neon_bulbs", instanced=False)
    sc.tag_asset(ob_pyn, part="Street_MonumentPylonNeon_Bulbs", asset_set="neon_bulbs", role="neon", is_bulb=True)
    objs.extend([ob_py, ob_pyn])
    obstacles.append((py_loc[0], py_loc[1], 1.10))

    # 2. 6 Linked CAD Safety Bollards Flanking Every Bay Jamb (flush at `zsw`!, B-Rep shading hygiene!)
    bol_mats = [m["safety_yellow"], m["metal_black"], m["metal_steel"]]
    bol_mesh = sc.build_cad_mesh(
        "safety_bollard.glb",
        "Mesh_SafetyBollard",
        mats=bol_mats,
        mat_fn=lambda p: 1 if (p.z < 0.022 or 0.72 < p.z < 0.76 or 0.83 < p.z < 0.87) else (2 if (p.z < 0.046 and math.hypot(p.x, p.y) > 0.11) else 0),
        sharp_angle_deg=30.0,
        planar_crease_deg=8.0,
    )
    for idx, bx in enumerate((-12.78, -8.02, -7.58, -2.82, -2.38, 2.38)):
        ob_b = qf.spawn_instance(
            f"Bay_SafetyBollard_{idx + 1:02d}", bol_mesh, col_street,
            loc=(bx, 3.88, zsw), asset_set="street_hardware", instanced=True,
        )
        sc.tag_asset(ob_b, part=ob_b.name, asset_set="street_hardware", detail_class="cad_hardware", instanced=True, movable=True, cad_source=True)
        objs.append(ob_b)
        obstacles.append((bx, 3.88, 0.22))

    # 3. Separate CAD Fire Hydrant (`Street_FireHydrant`, cad_hardware — B-Rep shading hygiene!)
    hy_mesh = sc.build_cad_mesh(
        "fire_hydrant.glb",
        "Mesh_CAD_FireHydrant",
        mats=[m["hydrant_red"], m["metal_steel"]],
        mat_fn=lambda p: 1 if (p.z > 0.81 or abs(p.x) > 0.195 or p.y > 0.21) else 0,
        sharp_angle_deg=30.0,
        planar_crease_deg=8.0,
    )
    ob_hy = qf.spawn_instance(
        "Street_FireHydrant", hy_mesh, col_street,
        loc=(12.72, 2.40, zsw), rot=(0.0, 0.0, math.radians(-90.0)),
        asset_set="street_hardware", instanced=False,
    )
    sc.tag_asset(ob_hy, part="Street_FireHydrant", asset_set="street_hardware", detail_class="cad_hardware", movable=True, cad_source=True)
    objs.append(ob_hy)
    obstacles.append((12.72, 2.40, 0.35))

    # 4. Separate Linked CAD Street Trash Bins (`Street_TrashBin_01..02`, cad_hardware — B-Rep shading hygiene!)
    tb_mesh = sc.build_cad_mesh(
        "street_trash_bin.glb",
        "Mesh_CAD_TrashBin",
        mats=[m["metal_black"], m["metal_steel"]],
        mat_fn=lambda p: 1 if (0.09 < p.z < 0.82 and math.hypot(p.x, p.y) > 0.246) else 0,
        sharp_angle_deg=30.0,
        planar_crease_deg=8.0,
    )
    for tb_i, (tbx, tby) in enumerate(((4.05, 7.20), (12.55, -4.60)), start=1):
        ob_tb = qf.spawn_instance(
            f"Street_TrashBin_{tb_i:02d}", tb_mesh, col_street,
            loc=(tbx, tby, zsw), asset_set="street_hardware", instanced=True,
        )
        sc.tag_asset(ob_tb, part=ob_tb.name, asset_set="street_hardware", detail_class="cad_hardware", instanced=True, movable=True, cad_source=True)
        objs.append(ob_tb)
        obstacles.append((tbx, tby, 0.38))

    # 5. Zero-Clipping Municipal Miami Streetlight (`vflib.arch.build_streetlight_fixture`!)
    #    Smooth RMF arm + cast pole collar + rear slip-fitter strictly outside separate LED lens!
    lx, ly = 12.68, -2.80
    obstacles.append((lx, ly, 0.30))
    ob_lamp, ob_lamp_lens = arch.build_streetlight_fixture(
        col_street,
        "Street_MiamiLamp",
        (lx, ly, zsw),
        pole_h=6.80,
        arm_reach=2.65,
        arm_rise=0.90,
        arm_yaw=0.0,
        mat_pole=m["metal_black"],
        mat_lens=m["neon_cool_led"],
        detail_tier=detail_tier,
        asset_set="street_hardware",
    )
    sc.tag_asset(ob_lamp, part="Street_MiamiLamp", asset_set="street_hardware", detail_class="hero_prop", movable=True)
    sc.tag_asset(ob_lamp_lens, part="Street_MiamiLamp_LED_Lens", asset_set="neon_bulbs", role="neon", is_bulb=True)
    objs.extend([ob_lamp, ob_lamp_lens])

    # 6. Dedicated Street Signs Object (`Street_Signs`, secondary_prop — ZERO CAD mixing!)
    bm_sg = bmesh.new()
    sg_mats = [m["metal_steel"], m["sign_ne2nd"], m["sign_28th"], m["sign_oneway"], m["sign_vip_park"], m["metal_black"]]
    sx, sy = 12.72, 4.10
    obstacles.append((sx, sy, 0.22))
    qf.add_cylinder(bm_sg, (sx, sy, z_embed), (sx, sy, zsw + 0.04), 0.095, segs=hsegs_st, mat_idx=5)
    qf.add_cylinder(bm_sg, (sx, sy, zsw + 0.02), (sx, sy, zsw + 3.48), 0.036, segs=hsegs_st, mat_idx=0)
    qf.add_uv_mapped_sign_plate(bm_sg, (sx, sy, zsw + 3.22), 0.96, 0.24, thickness=0.014, facing_axis="+Y", mat_front=1, mat_back=1)
    qf.add_uv_mapped_sign_plate(bm_sg, (sx, sy, zsw + 3.44), 0.96, 0.24, thickness=0.014, facing_axis="+X", mat_front=2, mat_back=2)
    qf.add_uv_mapped_sign_plate(bm_sg, (sx, sy + 0.032, zsw + 2.52), 0.78, 0.29, thickness=0.014, facing_axis="+Y", mat_front=3, mat_back=0)

    px_s, py_s = -14.85, 7.75
    obstacles.append((px_s, py_s, 0.22))
    qf.add_cylinder(bm_sg, (px_s, py_s, z_embed), (px_s, py_s, zsw + 0.04), 0.085, segs=hsegs_st, mat_idx=5)
    qf.add_cylinder(bm_sg, (px_s, py_s, zsw + 0.02), (px_s, py_s, zsw + 2.48), 0.030, segs=hsegs_st, mat_idx=0)
    qf.add_uv_mapped_sign_plate(bm_sg, (px_s, py_s + 0.026, zsw + 2.15), 0.52, 0.68, thickness=0.014, facing_axis="+Y", mat_front=4, mat_back=0)

    ob_sg = sc.clean_finalize_part(bm_sg, "Street_Signs", col_street, mats=sg_mats, smooth=True, sharp_angle=35.0, asset_set="signage")
    sc.tag_asset(ob_sg, part="Street_Signs", asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_sg)

    return objs


# ---------------------------------------------------------------------------
# High-Poly 3D Miami Botanicals (Opt-In via `include_botanics=True`)
# ---------------------------------------------------------------------------

def _add_anchored_bougainvillea(
    bm: bmesh.types.BMesh,
    center: Vector,
    radius: float,
    bract_mat_idx: int,
    stamen_mat_idx: int,
    rot_euler: tuple[float, float, float],
    blades_out: list | None = None,
) -> None:
    m = Euler(rot_euler, "XYZ").to_matrix()
    c = Vector(center)
    for k in range(3):
        ang = k * math.tau / 3.0
        local_dir = Vector((math.cos(ang), math.sin(ang), 0.32 + 0.16 * k)).normalized()
        world_dir = (m @ local_dir).normalized()
        world_up = (m @ Vector((-0.42 * math.sin(ang), 0.42 * math.cos(ang), 1.0))).normalized()
        b_orig = c + world_dir * 0.008 + Vector((0.0, 0.0, 0.003 * k))
        v0 = len(bm.verts)
        qf.add_curved_leaf(
            bm, b_orig, world_dir, up_hint=world_up, length=radius * 1.15,
            width=radius * 0.60, droop=radius * 0.18, segs=3, mat_idx=bract_mat_idx, thickness=0.0024,
        )
        if blades_out is not None:
            bm.verts.ensure_lookup_table()
            blades_out.append((c.copy(), list(bm.verts[v0:])))
    stamen_dir = (m @ Vector((0.22, -0.17, 1.0))).normalized()
    v0s = len(bm.verts)
    qf.add_cylinder(bm, c + stamen_dir * 0.004, c + stamen_dir * (radius * 0.28), radius * 0.055, radius * 0.11, segs=5, mat_idx=stamen_mat_idx)
    if blades_out is not None:
        bm.verts.ensure_lookup_table()
        blades_out.append((c.copy(), list(bm.verts[v0s:])))


def _assign_grid_uvs_to_palm_fronds(ob: bpy.types.Object) -> None:
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")

    visited = set()
    islands = []
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        visited.add(f.index)
        comp = []
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        islands.append(comp)

    patches = []
    for comp in islands:
        pts = [v.co for f in comp for v in f.verts]
        mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        ext = mx - mn
        axes = sorted([(ext.x, 0), (ext.y, 1), (ext.z, 2)], reverse=True)
        ax_u, ax_v, ax_n = axes[0][1], axes[1][1], axes[2][1]
        pos_f, neg_f = [], []
        for f in comp:
            if f.normal[ax_n] >= 0.0:
                pos_f.append(f)
            else:
                neg_f.append(f)
        if pos_f:
            patches.append((pos_f, ax_u, ax_v, mn, ext))
        if neg_f:
            patches.append((neg_f, ax_u, ax_v, mn, ext))

    n = max(1, len(patches))
    grid = int(math.ceil(math.sqrt(n)))
    cell = 1.0 / grid
    pad = cell * 0.14
    span = max(1e-4, cell - 2.0 * pad)

    for idx, (flist, ax_u, ax_v, mn, ext) in enumerate(patches):
        r, c = divmod(idx, grid)
        u0 = c * cell + pad
        v0 = r * cell + pad
        du = max(1e-4, ext[ax_u])
        dv = max(1e-4, ext[ax_v])
        for f in flist:
            for lp in f.loops:
                p = lp.vert.co
                lu = (p[ax_u] - mn[ax_u]) / du
                lv = (p[ax_v] - mn[ax_v]) / dv
                lp[uv_layer].uv = (u0 + lu * span, v0 + lv * span)
    qf._clamp_then_nudge_uvs(bm, margin=0.001)
    bm.to_mesh(ob.data)
    bm.free()
    ob.data.update()


def _add_coconut_palm(
    bm_tr: bmesh.types.BMesh,
    bm_fr: bmesh.types.BMesh,
    base_xyz: tuple[float, float, float],
    *,
    height: float = 7.8,
    lean_xy: tuple[float, float] = (0.45, 0.55),
    seed: int = 1,
    mat_trunk: int = 0,
    mat_crown: int = 1,
    mat_coco: int = 2,
    mat_frond: int = 0,
    detail_tier: str | None = None,
) -> None:
    tier_p = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs_p = tier_p.resolve_segs("hero")
    msegs_p = tier_p.resolve_segs("minor")
    rng = random.Random(seed)
    bx, by, bz = base_xyz
    lx, ly = lean_xy

    n_rings, segs_t = max(14, hsegs_p), hsegs_p
    rings, centers = [], []
    for i in range(n_rings + 1):
        t = i / n_rings
        curve = math.sin(t * math.pi * 0.72)
        px = bx + lx * (t ** 1.35) + 0.14 * lx * curve
        py = by + ly * (t ** 1.35) + 0.14 * ly * curve
        pz = bz + height * t
        centers.append(Vector((px, py, pz)))
        r_base = 0.255 * ((1.0 - t) ** 1.8) + 0.118 * (1.0 - 0.16 * t)
        scar = 1.0 + (0.048 if (i % 2 == 1 and 2 <= i <= n_rings - 2) else -0.020)
        r = r_base * scar
        rings.append([bm_tr.verts.new((px + r * math.cos(k * math.tau / segs_t), py + r * math.sin(k * math.tau / segs_t), pz)) for k in range(segs_t)])

    for i in range(n_rings):
        for k in range(segs_t):
            kn = (k + 1) % segs_t
            bm_tr.faces.new((rings[i][k], rings[i][kn], rings[i + 1][kn], rings[i + 1][k])).material_index = mat_trunk
    v_bot, v_top = bm_tr.verts.new(centers[0]), bm_tr.verts.new(centers[-1])
    for k in range(segs_t):
        kn = (k + 1) % segs_t
        bm_tr.faces.new((v_bot, rings[0][kn], rings[0][k])).material_index = mat_trunk
        bm_tr.faces.new((v_top, rings[-1][k], rings[-1][kn])).material_index = mat_trunk

    apex = centers[-1]
    crown_top = apex + Vector((lx * 0.04, ly * 0.04, 0.78))
    qf.add_cylinder(bm_tr, apex - Vector((0, 0, 0.10)), crown_top, 0.135, 0.110, segs=hsegs_p, mat_idx=mat_crown)
    for k in range(6):
        a = k * math.tau / 6.0 + rng.uniform(-0.04, 0.04)
        z_c = -0.04 if (k % 2 == 0) else 0.07
        c_pos = apex + Vector((0.165 * math.cos(a), 0.165 * math.sin(a), z_c))
        qf.add_quad_sphere(bm_tr, c_pos, radius=0.068, segs=msegs_p, rings=max(4, msegs_p // 2), scale=(1.0, 1.0, 1.16), mat_idx=mat_coco)

    n_fronds = 20
    for fi in range(n_fronds):
        tier = fi % 3
        az = (fi / n_fronds) * math.tau + 0.08 * tier + rng.uniform(-0.04, 0.04)
        elev = {0: 0.12, 1: 0.48, 2: 0.88}[tier] + 0.018 * ((fi // 3) % 3 - 1) + rng.uniform(-0.03, 0.03)
        f_len = {0: 2.75, 1: 2.95, 2: 2.40}[tier] + rng.uniform(-0.12, 0.12)
        droop_h = {0: 1.58, 1: 1.15, 2: 0.64}[tier]

        dir_xy = Vector((math.cos(az), math.sin(az), 0.0))
        side_xy = Vector((-math.sin(az), math.cos(az), 0.0))
        origin = crown_top + Vector((0.0, 0.0, -0.36 + 0.24 * (fi / max(1, n_fronds - 1))))

        r_pts = []
        n_r = 9
        for s in range(n_r + 1):
            t = s / n_r
            dist = f_len * t
            z_off = math.sin(elev) * dist - droop_h * (t ** 1.92)
            r_pts.append(origin + dir_xy * (math.cos(elev) * dist) + Vector((0.0, 0.0, z_off)))
        qf.add_spline_tube(bm_fr, r_pts, 0.017, segs=6, mat_idx=mat_frond, substeps=1)

        n_pairs = 14
        for pi in range(1, n_pairs + 1):
            u = 0.11 + 0.86 * (pi / n_pairs)
            idx_f = min(n_r - 1, int(u * n_r))
            frac = u * n_r - idx_f
            p_stem = r_pts[idx_f].lerp(r_pts[idx_f + 1], frac)
            tang = (r_pts[idx_f + 1] - r_pts[idx_f]).normalized()
            env = math.sin(math.pi * max(0.06, min(0.95, u)))
            l_len = 0.64 * env + 0.16
            l_w = 0.044 * env + 0.016
            for sgn in (-1.0, 1.0):
                l_dir = (side_xy * sgn * 0.84 + tang * 0.42 + Vector((0.0, 0.0, -0.16 + 0.12 * tier))).normalized()
                l_orig = p_stem + side_xy * (sgn * 0.006) + Vector((0.0, 0.0, 0.002 * sgn))
                qf.add_curved_leaf(
                    bm_fr, l_orig, l_dir, up_hint=(0, 0, 1),
                    length=l_len, width=l_w, droop=l_len * 0.32, segs=3, mat_idx=mat_frond, thickness=0.0026,
                )


def build_tropical_botanicals(
    col_bot: bpy.types.Collection,
    m: dict,
    obstacles: list[tuple[float, float, float]],
    *,
    detail_tier: str | None = None,
) -> list[bpy.types.Object]:
    tier_b = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs_b = tier_b.resolve_segs("hero")
    bsegs_b = tier_b.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []
    zsw = sc.Z_SW
    z_embed = (zsw - 0.014) if sc.INCLUDE_ROADS else 0.000

    bm_tr = bmesh.new()
    tr_mats = [m["palm_trunk"], m["palm_crownshaft"], m["coconut"], m["planter_stone"], m["soil_dark"]]
    fr_mats = [m["palm_frond"]]

    palm_specs = [
        ((-15.80, 6.20, zsw + 0.28), 7.6, (0.65, 0.55), 11),
        ((-15.90, -2.50, zsw + 0.28), 8.2, (-0.55, 0.35), 22),
        ((12.35, -7.80, zsw + 0.28), 7.8, (0.45, -0.50), 37),
        ((12.30, -11.60, zsw + 0.28), 8.4, (0.60, 0.25), 44),
        ((3.20, -12.20, zsw + 0.28), 7.9, (-0.40, -0.55), 55),
    ]
    for idx_p, (p_xyz, p_h, p_lean, p_seed) in enumerate(palm_specs):
        px, py = p_xyz[0], p_xyz[1]
        obstacles.append((px, py, 0.65))
        qf.add_revolved_ring(bm_tr, (px, py, z_embed), 0.52, 0.68, 0.425, segs=hsegs_b, bevel=0.012, bevel_segments=bsegs_b, mat_idx=3)
        qf.add_cylinder(bm_tr, (px, py, z_embed), (px, py, zsw + 0.35), 0.528, segs=hsegs_b, mat_idx=4)
        bm_fr = bmesh.new()
        _add_coconut_palm(bm_tr, bm_fr, p_xyz, height=p_h, lean_xy=p_lean, seed=p_seed, detail_tier=tier_b.name)
        ob_fr = sc.clean_finalize_part(
            bm_fr, f"Botanicals_PalmFronds_{idx_p + 1:02d}", col_bot, mats=fr_mats,
            smooth=True, sharp_angle=38.0, auto_uv=False, asset_set="nature",
            weld_tol=0.0, dissolve_degen=False,
        )
        _assign_grid_uvs_to_palm_fronds(ob_fr)
        sc.tag_asset(ob_fr, part=ob_fr.name, asset_set="nature", detail_class="botanicals")
        objs.append(ob_fr)

    planter_boxes = [
        (3.65, 6.20, 0.72, 1.50, 0.56),
        (10.45, 7.10, 0.85, 0.85, 0.56),
        (12.20, 0.60, 0.76, 2.20, 0.54),
        (-15.20, 3.40, 1.10, 2.40, 0.56),
    ]
    for px, py, pw, pd, ph in planter_boxes:
        obstacles.append((px, py, 0.5 * max(pw, pd) + 0.1))
        wt_p = 0.085
        qf.add_box_bounds(bm_tr, px - pw * 0.5, px + pw * 0.5, py - pd * 0.5, py - pd * 0.5 + wt_p, z_embed, zsw + ph, mat_idx=3, bevel=0.008)
        qf.add_box_bounds(bm_tr, px - pw * 0.5, px + pw * 0.5, py + pd * 0.5 - wt_p, py + pd * 0.5, z_embed, zsw + ph, mat_idx=3, bevel=0.008)
        qf.add_box_bounds(bm_tr, px - pw * 0.5, px - pw * 0.5 + wt_p, py - pd * 0.5 + wt_p - 0.004, py + pd * 0.5 - wt_p + 0.004, z_embed + 0.004, zsw + ph - 0.004, mat_idx=3, bevel=0.006)
        qf.add_box_bounds(bm_tr, px + pw * 0.5 - wt_p, px + pw * 0.5, py - pd * 0.5 + wt_p - 0.004, py + pd * 0.5 - wt_p + 0.004, z_embed + 0.004, zsw + ph - 0.004, mat_idx=3, bevel=0.006)
        qf.add_box_bounds(bm_tr, px - pw * 0.5 + wt_p - 0.005, px + pw * 0.5 - wt_p + 0.005, py - pd * 0.5 + wt_p - 0.005, py + pd * 0.5 - wt_p + 0.005, z_embed, zsw + ph - 0.075, mat_idx=4)

    ob_tr = sc.clean_finalize_part(
        bm_tr, "Botanicals_PalmsTrunks_And_Planters", col_bot, mats=tr_mats, smooth=True, sharp_angle=35.0, asset_set="nature"
    )
    sc.tag_asset(ob_tr, part="Botanicals_PalmsTrunks_And_Planters", asset_set="nature", detail_class="botanicals")
    objs.append(ob_tr)

    bm_fl = bmesh.new()
    fl_mats = [m["hedge_leaf"], m["boug_magenta"], m["boug_stamen"], m["palm_trunk"]]
    rng = random.Random(337)
    foliage_blades: list[tuple[Vector, list[bmesh.types.BMVert]]] = []

    def _rec_blade(pivot: Vector, start_v: int) -> None:
        bm_fl.verts.ensure_lookup_table()
        foliage_blades.append((Vector(pivot), list(bm_fl.verts[start_v:])))

    for p_idx, (px, py, pw, pd, ph) in enumerate(planter_boxes):
        z_soil = zsw + ph - 0.114
        nx_c = max(1, int(round(pw / 0.54)))
        ny_c = max(1, int(round(pd / 0.54)))
        ci = 0
        for gx in range(nx_c):
            for gy in range(ny_c):
                u_x = (gx + 0.5) / nx_c - 0.5
                u_y = (gy + 0.5) / ny_c - 0.5
                ox = px + u_x * (pw - 0.36) + rng.uniform(-0.03, 0.03)
                oy = py + u_y * (pd - 0.36) + rng.uniform(-0.03, 0.03)
                for li in range(8):
                    az = (li / 8.0) * math.tau + 0.43 * ci + 0.29 * p_idx + rng.uniform(-0.06, 0.06)
                    elev = 0.42 + 0.14 * (li % 4) + 0.06 * ((ci + li) % 3) + rng.uniform(-0.02, 0.02)
                    ldir = Vector((math.cos(az) * math.cos(elev), math.sin(az) * math.cos(elev), math.sin(elev)))
                    tilt = 0.25 * (((li + ci) % 3) - 1)
                    up_h = Vector((tilt * math.sin(az), -tilt * math.cos(az), 1.0)).normalized()
                    root_pt = Vector((ox + 0.045 * math.cos(az), oy + 0.045 * math.sin(az), z_soil + 0.005 * (li % 4) + 0.004 * (ci % 3)))
                    v0_i = len(bm_fl.verts)
                    qf.add_curved_leaf(
                        bm_fl, root_pt, ldir,
                        up_hint=up_h, length=rng.uniform(0.46, 0.72), width=rng.uniform(0.068, 0.102),
                        droop=0.11 + 0.04 * (li % 3) + rng.uniform(-0.01, 0.01), segs=4, mat_idx=0, thickness=0.0026,
                    )
                    _rec_blade(root_pt, v0_i)
                ci += 1

    if sc.INCLUDE_ROADS:
        vine_anchors = [
            (9.84, 7.54, zsw + 1.32, (0.14, 0.24)),
            (9.35, 7.56, zsw + 1.34, (0.00, 0.26)),
            (8.90, 7.56, zsw + 1.33, (0.00, 0.26)),
            (9.84, 6.90, zsw + 1.32, (0.26, 0.00)),
            (9.84, 6.35, zsw + 1.32, (0.26, 0.00)),
            (4.85, 7.56, zsw + 1.32, (0.00, 0.26)),
            (5.30, 7.56, zsw + 1.33, (0.00, 0.26)),
        ]
        for v_idx, (vx, vy, vz, (out_x, out_y)) in enumerate(vine_anchors):
            for branch_i in range(2):
                dx_b = out_x + rng.uniform(-0.10, 0.10) + (0.09 if branch_i else -0.09)
                dy_b = out_y + rng.uniform(-0.06, 0.10) + (0.04 if branch_i else -0.04)
                bx_off = 0.10 * (1 if branch_i else -1) * (0.0 if out_x > 0.2 else 1.0)
                by_off = 0.10 * (1 if branch_i else -1) * (1.0 if out_x > 0.2 else 0.0)
                stem_pts = [
                    Vector((vx + bx_off, vy + by_off, z_embed)),
                    Vector((vx + bx_off + dx_b * 0.35, vy + by_off + dy_b * 0.35, zsw + 0.68 + 0.04 * branch_i)),
                    Vector((vx + bx_off * 0.65 + dx_b * 0.65, vy + by_off * 0.65 + dy_b * 0.65, zsw + 1.12 + 0.07 * branch_i)),
                    Vector((vx + bx_off * 0.50 + dx_b * 0.90, vy + by_off * 0.50 + dy_b * 0.90, vz + 0.05 + 0.10 * branch_i)),
                    Vector((vx + bx_off * 0.45 + dx_b * 1.12, vy + by_off * 0.45 + dy_b * 1.12, vz - rng.uniform(0.14, 0.26) + 0.08 * branch_i)),
                ]
                qf.add_spline_tube(bm_fl, stem_pts, 0.015, segs=7, mat_idx=3, substeps=1)
                for seg_i in (2, 3):
                    p_a, p_b = stem_pts[seg_i], stem_pts[seg_i + 1]
                    stem_tan = (p_b - p_a).normalized()
                    perp = stem_tan.cross(Vector((0.0, 0.0, 1.0)))
                    if perp.length < 0.1:
                        perp = Vector((1.0, 0.0, 0.0))
                    perp.normalize()
                    for step_k in range(4):
                        t_leaf = (step_k + 0.24) / 4.0
                        p_leaf = p_a.lerp(p_b, t_leaf)
                        sgn_l = 1.0 if (step_k % 2 == 0) else -1.0
                        az_l = (step_k * 2.1 + seg_i * 1.3 + branch_i * 1.7 + v_idx * 0.5) % math.tau
                        ldir = (perp * (sgn_l * 0.78) + Vector((0.0, 0.45 + 0.12 * rng.uniform(-1, 1), 0.24 + 0.22 * branch_i + 0.14 * rng.uniform(-1, 1)))).normalized()
                        up_v = Vector((0.26 * sgn_l + rng.uniform(-0.15, 0.15), 0.16 * (step_k % 2) + rng.uniform(-0.15, 0.15), 1.0)).normalized()
                        v0_i = len(bm_fl.verts)
                        qf.add_curved_leaf(bm_fl, p_leaf - ldir * 0.003, ldir, up_hint=up_v, length=0.140, width=0.050, droop=0.034 + 0.010 * (step_k % 2), segs=3, mat_idx=0, thickness=0.0024)
                        _rec_blade(p_leaf, v0_i)
                        if (seg_i == 2 and step_k in (1, 3)) or (seg_i == 3 and step_k in (0, 2)):
                            t_bl = (step_k + 0.72) / 4.0
                            p_bl = p_a.lerp(p_b, t_bl)
                            _add_anchored_bougainvillea(
                                bm_fl, p_bl, radius=rng.uniform(0.050, 0.064),
                                bract_mat_idx=1, stamen_mat_idx=2,
                                rot_euler=(0.55 * (step_k - 1.4) + rng.uniform(-0.2, 0.2), 0.42 * (seg_i - 2.3) + rng.uniform(-0.2, 0.2), az_l + 1.15),
                                blades_out=foliage_blades,
                            )

    # Root-pivoted botanical coplanar deconfliction
    vert_to_blade: dict[bmesh.types.BMVert, int] = {}
    for bi, (_piv, bvs) in enumerate(foliage_blades):
        for bv in bvs:
            vert_to_blade[bv] = bi
    for _pass in range(10):
        bm_fl.verts.index_update()
        bm_fl.faces.index_update()
        bm_fl.normal_update()
        v_coords = [v.co.copy() for v in bm_fl.verts]
        tris_l, norms_l, b_ids = [], [], []
        for f in bm_fl.faces:
            if len(f.verts) >= 3:
                bid = vert_to_blade.get(f.verts[0], -1)
                for k in range(1, len(f.verts) - 1):
                    tris_l.append((f.verts[0].index, f.verts[k].index, f.verts[k + 1].index))
                    norms_l.append(f.normal.copy())
                    b_ids.append(bid)
        bvh_f = BVHTree.FromPolygons(v_coords, tris_l, epsilon=0.0018)
        nudge_set: set[int] = set()
        for ia, ib in bvh_f.overlap(bvh_f):
            if ia >= ib:
                continue
            ba, bb = b_ids[ia], b_ids[ib]
            if ba == bb or (ba < 0 and bb < 0):
                continue
            if abs(norms_l[ia].dot(norms_l[ib])) > 0.96:
                ta, tb = tris_l[ia], tris_l[ib]
                ca = (v_coords[ta[0]] + v_coords[ta[1]] + v_coords[ta[2]]) / 3.0
                if abs((ca - v_coords[tb[0]]).dot(norms_l[ib])) <= 0.0018:
                    nudge_set.add(max(ba, bb))
        if not nudge_set:
            break
        for bi in nudge_set:
            piv, bvs = foliage_blades[bi]
            ang_p = 0.16 * (1 if (bi % 2) == 0 else -1)
            rm = Matrix.Rotation(ang_p, 3, "X") @ Matrix.Rotation(ang_p * 0.7, 3, "Y")
            for bv in bvs:
                bv.co = piv + rm @ (bv.co - piv)

    ob_fl = sc.clean_finalize_part(
        bm_fl, "Botanicals_Hedges_And_Bougainvillea", col_bot, mats=fl_mats,
        smooth=True, sharp_angle=38.0, asset_set="nature", weld_tol=0.0, dissolve_degen=False,
    )
    sc.tag_asset(ob_fl, part="Botanicals_Hedges_And_Bougainvillea", asset_set="nature", detail_class="botanicals")
    objs.append(ob_fl)

    return objs
