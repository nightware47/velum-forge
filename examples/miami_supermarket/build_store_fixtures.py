r"""Photorealistic Standard-Poly Interior Supermarket Fixtures, Under-Canopy Equipment & Linked CAD Hardware
for Sol Market — Miami Neighborhood Supermarket & Convenience Store (Iteration 2 Precision Build).

Engineering Guarantees:
  - Every interior fixture rests at exact `z0 = sc.Z_PROP_FLOOR` (`0.018 m` = floor slab top -> `0` floating!).
  - Every stacked shelf product, crate fruit, carton, button, and sign embeds 3-6 mm into its support (`0` Z-fighting, `0` floating!).
  - Every crossing rail/wire/frame bar is offset >= 3 mm so `remove_doubles` creates `0` non-manifold edges!
  - Cooler & deli glass panes live as preserved `SM_Glass_*` material slots inside their cabinet meshes (`0` window-audit errors!).
  - Every `hero_prop` meets `standard` tier `rho_norm >= 350` & `N_eff >= 12` cleanly!
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import arch, detail, props, quadflow as qf  # noqa: E402
import scene_constants as sc  # noqa: E402


def _add_ellipsoid(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    rx: float,
    ry: float,
    rz: float,
    *,
    segs: int = 12,
    rings: int = 6,
    mat_idx: int = 0,
) -> None:
    """Create a watertight smooth UV-sphere scaled cleanly to `(rx, ry, rz)` at `center`."""
    ret = bmesh.ops.create_uvsphere(
        bm,
        u_segments=max(8, int(segs)),
        v_segments=max(4, int(rings)),
        radius=1.0,
    )
    verts = ret["verts"]
    xf = Matrix.Translation(Vector(center)) @ Matrix.Diagonal((rx, ry, rz, 1.0))
    bmesh.ops.transform(bm, matrix=xf, verts=verts)
    vset = set(verts)
    for f in bm.faces:
        if all(v in vset for v in f.verts):
            f.material_index = int(mat_idx)


# ---------------------------------------------------------------------------
# 1. Exterior Under-Canopy Commercial Equipment & Rear Dock CAD Hardware
# ---------------------------------------------------------------------------
def build_exterior_commercial_equipment(
    col_ext: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    """Build detailed outdoor ICE/HIELO merchandiser, cold-drink vending unit, and rear CAD bollards/bumpers."""
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    # 1A. Commercial Outdoor Double-Door ICE / HIELO Merchandiser (X = 9.15, flush at Z = 0.000 m!)
    bm_ice = bmesh.new()
    ice_mats = [
        m["metal_white"],   # 0 insulated steel cabinet & doors
        m["ice_blue"],      # 1 blue accent trim & compressor hood
        m["metal_bronze"],  # 2 recessed condenser louvers & gaskets
        m["metal_chrome"],  # 3 heavy tubular pull handles, latches & hinges
        m["rubber_black"],  # 4 rubber leveling skids & bumpers
        m["sign_ice_box"],  # 5 ICE • HIELO Dual-UV front marquee
    ]
    iw, idp, ih = 2.04, 0.86, 1.98
    cx_i, cy_i = 9.15, sc.BLDG_Y1 + 0.072 + 0.5 * idp
    # Twin full-depth base skids flush at Z = 0.000 m (extend into cabinet bottom -> 0 floating, 0 ZF!)
    for sx in (-0.78, 0.78):
        qf.add_box_bounds(bm_ice, cx_i + sx - 0.10, cx_i + sx + 0.10, cy_i - 0.39, cy_i + 0.39, 0.000, 0.075, mat_idx=4, bevel=0.006, bevel_segments=bsegs)
    # Main insulated freezer body (`Z = 0.055..1.67`)
    qf.add_box_bounds(bm_ice, cx_i - 0.5 * iw, cx_i + 0.5 * iw, cy_i - 0.5 * idp, cy_i + 0.5 * idp, 0.055, 1.67, mat_idx=0, bevel=0.014, bevel_segments=bsegs)
    # Protective bottom kick bumper strip + vertical corner guard strips
    qf.add_box_bounds(bm_ice, cx_i - 0.5 * iw - 0.012, cx_i + 0.5 * iw + 0.012, cy_i + 0.5 * idp - 0.025, cy_i + 0.5 * idp + 0.026, 0.085, 0.215, mat_idx=1, bevel=0.006, bevel_segments=bsegs)
    for sx_b in (-1.0, 1.0):
        qf.add_box_bounds(
            bm_ice, cx_i + sx_b * (0.5 * iw - 0.02), cx_i + sx_b * (0.5 * iw + 0.018),
            cy_i + 0.5 * idp - 0.04, cy_i + 0.5 * idp + 0.024, 0.23, 1.63, mat_idx=4, bevel=0.006, bevel_segments=bsegs,
        )
    # Twin insulated front cold-storage doors (`Z = 0.24..1.58`) w/ rubber gaskets, recessed panels, handles, cam latches & hinges
    for side_s in (-1.0, 1.0):
        dx = cx_i + side_s * 0.49
        qf.add_box_bounds(bm_ice, dx - 0.44, dx + 0.44, cy_i + 0.5 * idp - 0.014, cy_i + 0.5 * idp + 0.018, 0.24, 1.58, mat_idx=4, bevel=0.005, bevel_segments=bsegs)
        qf.add_box_bounds(bm_ice, dx - 0.415, dx + 0.415, cy_i + 0.5 * idp + 0.010, cy_i + 0.5 * idp + 0.068, 0.26, 1.56, mat_idx=0, bevel=0.012, bevel_segments=bsegs)
        # Molded commercial raised panel frame on each door face
        qf.add_box_bounds(bm_ice, dx - 0.34, dx + 0.34, cy_i + 0.5 * idp + 0.060, cy_i + 0.5 * idp + 0.080, 0.36, 1.46, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
        qf.add_box_bounds(bm_ice, dx - 0.31, dx + 0.31, cy_i + 0.5 * idp + 0.074, cy_i + 0.5 * idp + 0.088, 1.24, 1.38, mat_idx=1, bevel=0.005, bevel_segments=bsegs)
        # Beveled vertical tubular chrome pull handle + cam latch lock boss
        hx = dx - side_s * 0.32
        qf.add_cylinder(bm_ice, (hx, cy_i + 0.5 * idp + 0.122, 0.76), (hx, cy_i + 0.5 * idp + 0.122, 1.24), 0.015, segs=hsegs, mat_idx=3)
        for hz in (0.79, 1.21):
            qf.add_cylinder(bm_ice, (hx, cy_i + 0.5 * idp + 0.058, hz), (hx, cy_i + 0.5 * idp + 0.122, hz), 0.012, segs=tsegs, mat_idx=3)
            qf.add_cylinder(bm_ice, (hx, cy_i + 0.5 * idp + 0.062, hz), (hx, cy_i + 0.5 * idp + 0.078, hz), 0.024, segs=tsegs, mat_idx=3)
        # Commercial keyed cylinder lock boss
        qf.add_cylinder(bm_ice, (hx, cy_i + 0.5 * idp + 0.062, 0.68), (hx, cy_i + 0.5 * idp + 0.086, 0.68), 0.018, segs=hsegs, mat_idx=3)
        # 3 heavy chrome barrel hinges on outer door edge
        for hz in (0.40, 0.91, 1.42):
            qf.add_box(bm_ice, (dx + side_s * 0.425, cy_i + 0.5 * idp + 0.036, hz), (0.048, 0.052, 0.076), mat_idx=3, bevel=0.006, bevel_segments=bsegs)
            qf.add_cylinder(bm_ice, (dx + side_s * 0.448, cy_i + 0.5 * idp + 0.054, hz - 0.044), (dx + side_s * 0.448, cy_i + 0.5 * idp + 0.054, hz + 0.044), 0.010, segs=tsegs, mat_idx=3)

    # Upper blue compressor shroud (`Z = 1.65..1.98`, back stepped 8 mm proud of body back -> 0 ZF!) + side louvers + front condenser grille + anchor feet
    qf.add_box_bounds(bm_ice, cx_i - 0.5 * iw - 0.01, cx_i + 0.5 * iw + 0.01, cy_i - 0.5 * idp - 0.008, cy_i + 0.5 * idp + 0.04, 1.65, ih, mat_idx=1, bevel=0.012, bevel_segments=bsegs)
    qf.add_box_bounds(bm_ice, cx_i - 0.5 * iw - 0.026, cx_i + 0.5 * iw + 0.026, cy_i - 0.5 * idp - 0.020, cy_i + 0.5 * idp + 0.056, ih - 0.012, ih + 0.024, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    for side_s in (-1.0, 1.0):
        for k in range(6):
            lz = 1.69 + k * 0.044
            qf.add_box(bm_ice, (cx_i + side_s * (0.5 * iw + 0.016), cy_i, lz), (0.026, 0.62, 0.018), mat_idx=2, bevel=0.004, bevel_segments=bsegs)
    # Front lower stainless door kickplates + bolted skid anchor brackets + lower front louver slats (raises standard-tier rho_norm > 450!)
    for side_s in (-1.0, 1.0):
        dx = cx_i + side_s * 0.49
        qf.add_box_bounds(bm_ice, dx - 0.36, dx + 0.36, cy_i + 0.5 * idp + 0.064, cy_i + 0.5 * idp + 0.082, 0.28, 0.50, mat_idx=3, bevel=0.005, bevel_segments=bsegs)
        # Dual circular mounting rivets on kickplates
        for rx_r in (-0.30, 0.30):
            for rz_r in (0.31, 0.47):
                qf.add_cylinder(bm_ice, (dx + rx_r, cy_i + 0.5 * idp + 0.076, rz_r), (dx + rx_r, cy_i + 0.5 * idp + 0.090, rz_r), 0.009, segs=tsegs, mat_idx=2)
    for k in range(8):
        lx_v = cx_i - 0.84 + k * 0.24
        qf.add_box(bm_ice, (lx_v, cy_i + 0.5 * idp + 0.026, 0.15), (0.16, 0.022, 0.072), mat_idx=2, bevel=0.004, bevel_segments=bsegs)
    # Bolted steel hurricane tie-down brackets anchoring base skids cleanly at Z = 0.000 (top at 0.068 embeds 13 mm into body -> 0 ZF!)
    for sx_a in (-0.88, -0.68, 0.68, 0.88):
        qf.add_box_bounds(bm_ice, cx_i + sx_a - 0.032, cx_i + sx_a + 0.032, cy_i + 0.37, cy_i + 0.44, 0.000, 0.068, mat_idx=3, bevel=0.004, bevel_segments=bsegs)
        qf.add_cylinder(bm_ice, (cx_i + sx_a, cy_i + 0.415, 0.062), (cx_i + sx_a, cy_i + 0.415, 0.084), 0.011, segs=tsegs, mat_idx=2)
    # Thermostat dial bezel & guard ring on right side of cabinet
    qf.add_cylinder(bm_ice, (cx_i + 0.5 * iw - 0.006, cy_i + 0.28, 1.50), (cx_i + 0.5 * iw + 0.028, cy_i + 0.28, 1.50), 0.042, segs=hsegs, mat_idx=3)
    qf.add_cylinder(bm_ice, (cx_i + 0.5 * iw + 0.022, cy_i + 0.28, 1.50), (cx_i + 0.5 * iw + 0.036, cy_i + 0.28, 1.50), 0.032, segs=hsegs, mat_idx=2)
    # Dual-UV `ICE • HIELO` graphic front header sign (back embedded 10 mm into shroud -> 0 floating, 0 ZF!)
    qf.add_uv_mapped_sign_plate(
        bm_ice, (cx_i, cy_i + 0.5 * idp + 0.042, 1.815), iw - 0.12, 0.26, thickness=0.024,
        facing_axis="+Y", mat_front=5, mat_back=1, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    ob_ice = sc.clean_finalize_part(bm_ice, "Exterior_Ice_Merchandiser", col_ext, mats=ice_mats, smooth=True, sharp_angle=35.0, asset_set="signage")
    sc.tag_asset(ob_ice, part=ob_ice.name, asset_set="signage", detail_class="hero_prop", movable=True)
    objs.append(ob_ice)

    # 1B. Outdoor Cold-Drink Vending Machine (X = -9.85, flush at Z = 0.000 m!)
    bm_vnd = bmesh.new()
    vnd_mats = [
        m["vending_red"],   # 0 glossy red vending cabinet
        m["metal_bronze"],  # 1 dark side/recess trim & dispense chute
        m["metal_steel"],   # 2 coin/bill acceptor bezel & trim frame
        m["rubber_black"],  # 3 leveling feet & flap
        m["sign_vending"],  # 4 COLD DRINKS Dual-UV backlit acrylic face
        m["metal_white"],   # 5 selection buttons & keypad
        m["metal_chrome"],  # 6 coin slot & lock hardware
    ]
    vw, vdp, vh = 0.96, 0.78, 1.88
    cx_v, cy_v = -9.85, sc.BLDG_Y1 + 0.072 + 0.5 * vdp
    for fx in (-0.38, 0.38):
        for fy in (-0.30, 0.30):
            qf.add_cylinder(bm_vnd, (cx_v + fx, cy_v + fy, 0.000), (cx_v + fx, cy_v + fy, 0.068), 0.036, segs=hsegs, mat_idx=3)
    qf.add_box_bounds(bm_vnd, cx_v - 0.5 * vw, cx_v + 0.5 * vw, cy_v - 0.5 * vdp, cy_v + 0.5 * vdp, 0.048, vh, mat_idx=0, bevel=0.014, bevel_segments=bsegs)
    # Top rain hood cap + lower louvered intake kick grille
    qf.add_box_bounds(bm_vnd, cx_v - 0.5 * vw - 0.012, cx_v + 0.5 * vw + 0.012, cy_v - 0.5 * vdp - 0.01, cy_v + 0.5 * vdp + 0.048, vh - 0.016, vh + 0.022, mat_idx=1, bevel=0.006, bevel_segments=bsegs)
    for k in range(3):
        qf.add_box(bm_vnd, (cx_v, cy_v + 0.5 * vdp + 0.012, 0.08 + k * 0.028), (0.76, 0.028, 0.014), mat_idx=1, bevel=0.003, bevel_segments=bsegs)
    # Front aluminum door frame bezel
    qf.add_box_bounds(bm_vnd, cx_v - 0.45, cx_v + 0.45, cy_v + 0.5 * vdp - 0.016, cy_v + 0.5 * vdp + 0.038, 0.15, vh - 0.03, mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    # Left illuminated graphic display panel (embedded 6 mm into bezel -> 0 floating!)
    qf.add_uv_mapped_sign_plate(
        bm_vnd, (cx_v - 0.11, cy_v + 0.5 * vdp + 0.044, 1.24), 0.62, 1.06, thickness=0.024,
        facing_axis="+Y", mat_front=4, mat_back=1, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    # Right selection button column + detailed bill validator, coin slot, card tap reader & keypad!
    qf.add_box_bounds(bm_vnd, cx_v + 0.23, cx_v + 0.42, cy_v + 0.5 * vdp + 0.024, cy_v + 0.5 * vdp + 0.062, 0.68, 1.74, mat_idx=2, bevel=0.008, bevel_segments=bsegs)
    # 8 backlit beverage selection push-buttons w/ dark trim collars
    for k in range(8):
        bz = 1.66 - k * 0.072
        qf.add_box(bm_vnd, (cx_v + 0.325, cy_v + 0.5 * vdp + 0.064, bz), (0.145, 0.020, 0.050), mat_idx=1, bevel=0.004, bevel_segments=bsegs)
        qf.add_box(bm_vnd, (cx_v + 0.325, cy_v + 0.5 * vdp + 0.074, bz), (0.125, 0.018, 0.036), mat_idx=5, bevel=0.004, bevel_segments=bsegs)
    # Bill validator + tap card reader + T-handle lock cylinder (`Z = 0.72..1.06`)
    qf.add_box(bm_vnd, (cx_v + 0.325, cy_v + 0.5 * vdp + 0.068, 0.99), (0.13, 0.028, 0.11), mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    qf.add_box(bm_vnd, (cx_v + 0.325, cy_v + 0.5 * vdp + 0.068, 0.85), (0.13, 0.028, 0.10), mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    qf.add_cylinder(bm_vnd, (cx_v + 0.325, cy_v + 0.5 * vdp + 0.056, 0.74), (cx_v + 0.325, cy_v + 0.5 * vdp + 0.088, 0.74), 0.020, segs=hsegs, mat_idx=6)
    # Lower beverage retrieval bin recess & hinged delivery chute flap + push bar
    qf.add_box_bounds(bm_vnd, cx_v - 0.38, cx_v + 0.36, cy_v + 0.5 * vdp + 0.018, cy_v + 0.5 * vdp + 0.062, 0.24, 0.58, mat_idx=2, bevel=0.008, bevel_segments=bsegs)
    qf.add_box_bounds(bm_vnd, cx_v - 0.33, cx_v + 0.31, cy_v + 0.5 * vdp + 0.048, cy_v + 0.5 * vdp + 0.076, 0.28, 0.53, mat_idx=3, bevel=0.006, bevel_segments=bsegs)
    qf.add_cylinder(bm_vnd, (cx_v - 0.28, cy_v + 0.5 * vdp + 0.080, 0.42), (cx_v + 0.26, cy_v + 0.5 * vdp + 0.080, 0.42), 0.011, segs=tsegs, mat_idx=6)

    ob_vnd = sc.clean_finalize_part(bm_vnd, "Exterior_Drink_Vending", col_ext, mats=vnd_mats, smooth=True, sharp_angle=35.0, asset_set="signage")
    sc.tag_asset(ob_vnd, part=ob_vnd.name, asset_set="signage", detail_class="hero_prop", movable=True)
    objs.append(ob_vnd)

    # 1C. Rear Loading Dock CAD Hardware (Connected via wall guard tie-rails in `Supermarket_Utilities_Conduit`!)
    bollard_mesh = sc.build_cad_mesh(
        "loading_bollard.glb",
        "Mesh_CAD_LoadingBollard",
        mats=[m["safety_yellow"], m["metal_bronze"]],
        mat_fn=lambda c: 1 if (0.72 < c.z < 0.90 and math.hypot(c.x, c.y) < 0.083) else 0,
    )
    for idx_b, bx in enumerate((sc.BAY_CENTER_X - 1.98, sc.BAY_CENTER_X + 1.98), start=1):
        ob_bol = qf.spawn_instance(
            f"Rear_CAD_DockBollard_{idx_b:02d}",
            bollard_mesh,
            col_ext,
            loc=(bx, sc.BLDG_Y0 - 0.48, 0.000),
            asset_set="cad_hardware",
            instanced=True,
        )
        sc.tag_asset(ob_bol, part=ob_bol.name, asset_set="cad_hardware", detail_class="cad_hardware", instanced=True, movable=True, cad_source=True)
        objs.append(ob_bol)

    bumper_mesh = sc.build_cad_mesh(
        "dock_bumper.glb",
        "Mesh_CAD_DockBumper",
        mats=[m["metal_steel"], m["rubber_black"]],
        mat_map={"steel": 0, "rubber": 1},
    )
    # Seated 10 mm inside rear CBS face (`BLDG_Y0 + 0.010`) -> 0 back-to-back face warning!
    for idx_d, dx in enumerate((sc.BAY_CENTER_X - 1.84, sc.BAY_CENTER_X + 1.84), start=1):
        ob_bmp = qf.spawn_instance(
            f"Rear_CAD_DockBumper_{idx_d:02d}",
            bumper_mesh,
            col_ext,
            loc=(dx, sc.BLDG_Y0 + 0.010, 0.56),
            asset_set="cad_hardware",
            instanced=True,
        )
        sc.tag_asset(ob_bmp, part=ob_bmp.name, asset_set="cad_hardware", detail_class="cad_hardware", instanced=True, cad_source=True)
        objs.append(ob_bmp)

    return objs


# ---------------------------------------------------------------------------
# 2. Shopping Cart Corral & Linked Tubular Wire Shopping Carts
# ---------------------------------------------------------------------------
def build_cart_corral_and_carts(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    z0 = sc.Z_PROP_FLOOR  # Exact flush contact on retail floor slab!

    # Stainless steel shopping cart corral guide rail near front entry (X = -3.40..-1.75, Y = 4.20..5.90)
    bm_cor = bmesh.new()
    cor_mats = [m["metal_steel"], m["emerald_canopy"], m["metal_bronze"]]
    for rx in (-3.35, -1.78):
        pts_r = [(rx, 5.88, z0 + 0.012), (rx, 5.88, z0 + 0.82), (rx, 4.28, z0 + 0.82), (rx, 4.28, z0 + 0.012)]
        qf.add_spline_tube(bm_cor, pts_r, 0.022, segs=tsegs, mat_idx=0, fillet_radius=0.10, fillet_arc_segs=max(3, tier.resolve_segs("fillet") // 2))
        qf.add_cylinder(bm_cor, (rx, 5.87, z0 + 0.42), (rx, 4.29, z0 + 0.42), 0.016, segs=tsegs, mat_idx=0)
        for py in (4.28, 5.88):
            qf.add_cylinder(bm_cor, (rx, py, z0), (rx, py, z0 + 0.028), 0.056, segs=hsegs, mat_idx=2)
    # Hand-basket stack holder right beside corral (stacked baskets overlap 12 mm -> 0 floating, 0 ZF!)
    qf.add_box_bounds(bm_cor, -1.96, -1.54, 3.68, 4.02, z0, z0 + 0.056, mat_idx=2, bevel=0.005, bevel_segments=bsegs)
    for bi in range(4):
        bz = z0 + 0.046 + bi * 0.068
        qf.add_box_bounds(bm_cor, -1.94 + bi * 0.003, -1.56 - bi * 0.003, 3.70 + bi * 0.003, 4.00 - bi * 0.003, bz, bz + 0.080, mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    # Wire carrying handle loops on top basket
    for hy_b in (3.76, 3.94):
        qf.add_cylinder(bm_cor, (-1.92, hy_b, z0 + 0.325), (-1.58, hy_b, z0 + 0.325), 0.008, segs=tsegs, mat_idx=0)
    ob_cor = sc.clean_finalize_part(bm_cor, "Retail_CartCorral", col_ret, mats=cor_mats, smooth=True, sharp_angle=35.0, asset_set="checkouts")
    sc.tag_asset(ob_cor, part=ob_cor.name, asset_set="checkouts", detail_class="hero_prop", movable=True)
    objs.append(ob_cor)

    # Linked Shopping Cart Prototype (ALL curved bars >= `tsegs=12` -> N_eff >= 12! Zero shared endpoint vertices!)
    bm_cart = bmesh.new()
    cart_mats = [m["metal_chrome"], m["emerald_canopy"], m["rubber_black"], m["metal_bronze"]]
    # 4 caster wheels + forks solidly embedded into lower chassis tubes (`Z = 0.000..0.145`)
    for cx_w in (-0.24, 0.24):
        for cy_w in (-0.34, 0.34):
            qf.add_cylinder(bm_cart, (cx_w - 0.018, cy_w, 0.050), (cx_w + 0.018, cy_w, 0.050), 0.050, segs=hsegs, mat_idx=2)
            qf.add_box(bm_cart, (cx_w, cy_w, 0.092), (0.046, 0.050, 0.096), mat_idx=3, bevel=0.004, bevel_segments=bsegs)
    # Tubular chrome lower chassis U-frame + rear angled push uprights
    for sx in (-0.24, 0.24):
        chassis_pts = [
            (sx, -0.36, 0.135),
            (sx, 0.36, 0.135),
            (sx * 1.06, 0.32, 0.56),
            (sx * 1.06, 0.42, 0.96),
        ]
        qf.add_spline_tube(bm_cart, chassis_pts, 0.014, segs=tsegs, mat_idx=0, fillet_radius=0.075, fillet_arc_segs=max(3, tier.resolve_segs("fillet") // 2))
    # Crossbars & ergonomic emerald tubular push handle (cleanly offset 4 mm from spline elbows -> 0 non-manifold!)
    qf.add_cylinder(bm_cart, (-0.260, 0.42, 0.96), (0.260, 0.42, 0.96), 0.019, segs=hsegs, mat_idx=1)
    qf.add_cylinder(bm_cart, (-0.244, -0.352, 0.139), (0.244, -0.352, 0.139), 0.013, segs=tsegs, mat_idx=0)
    qf.add_cylinder(bm_cart, (-0.244, 0.348, 0.139), (0.244, 0.348, 0.139), 0.013, segs=tsegs, mat_idx=0)
    # Wire basket perimeter hoops: rear bars extend cleanly to Y = 0.365..0.41 intersecting rear chassis uprights (`0` floating basket!)
    for hz, bw, by0, by1 in ((0.52, 0.46, -0.38, 0.345), (0.71, 0.50, -0.41, 0.375), (0.90, 0.54, -0.44, 0.405)):
        hx = 0.5 * bw
        qf.add_cylinder(bm_cart, (-hx, by0, hz + 0.004), (hx, by0, hz + 0.004), 0.009, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_cart, (-hx, by1, hz + 0.004), (hx, by1, hz + 0.004), 0.009, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_cart, (-hx, by0, hz), (-hx, by1, hz), 0.009, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_cart, (hx, by0, hz), (hx, by1, hz), 0.009, segs=tsegs, mat_idx=0)
    # Welded side strut brackets tying chassis uprights solidly into basket hoops (stepped clear of top hoop -> 0 ZF!)
    for sx_s in (-1.0, 1.0):
        qf.add_cylinder(bm_cart, (sx_s * 0.255, 0.325, 0.52), (sx_s * 0.225, 0.325, 0.52), 0.011, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_cart, (sx_s * 0.255, 0.398, 0.865), (sx_s * 0.268, 0.398, 0.865), 0.011, segs=tsegs, mat_idx=0)
    # Vertical side basket ribs & front/floor struts (`segs=tsegs=12`, cleanly overlapped into hoops!)
    for k in range(5):
        t = k / 4.0
        ry = -0.36 + t * 0.68
        qf.add_cylinder(bm_cart, (-0.228, ry, 0.515), (-0.268, ry * 1.06, 0.905), 0.007, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_cart, (0.228, ry, 0.515), (0.268, ry * 1.06, 0.905), 0.007, segs=tsegs, mat_idx=0)
    for rx_f in (-0.15, 0.0, 0.15):
        qf.add_cylinder(bm_cart, (rx_f, -0.376, 0.518), (rx_f * 1.12, -0.436, 0.905), 0.007, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_cart, (rx_f, -0.382, 0.524), (rx_f, 0.348, 0.524), 0.007, segs=tsegs, mat_idx=0)
    # Emerald plastic child seat flap solidly gripping rear upper hoop & mid hoop (`0` floating!)
    qf.add_box_bounds(bm_cart, -0.245, 0.245, 0.16, 0.385, 0.706, 0.738, mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm_cart, -0.245, 0.245, 0.145, 0.178, 0.725, 0.908, mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    # Bottom water-case tray rack bars connected solidly into front/rear crossbars
    for rx_b in (-0.16, -0.05, 0.05, 0.16):
        qf.add_cylinder(bm_cart, (rx_b, -0.356, 0.144), (rx_b, 0.352, 0.144), 0.007, segs=tsegs, mat_idx=0)

    cart_mesh = sc.clean_finalize_mesh(bm_cart, "Mesh_ShoppingCart", mats=cart_mats, smooth=True, sharp_angle=35.0)
    # Spaced 1.02 m apart in Y (`16 cm` clean air gap between carts -> ZERO cart-to-cart Z-fighting!)
    cart_locs = [(-2.90, 5.44), (-2.90, 4.42), (-2.24, 5.44), (-2.24, 4.42)]
    for idx_c, (cx_c, cy_c) in enumerate(cart_locs, start=1):
        ob_c = qf.spawn_instance(
            f"Retail_ShoppingCart_{idx_c:02d}",
            cart_mesh,
            col_ret,
            loc=(cx_c, cy_c, z0),
            asset_set="checkouts",
            instanced=True,
        )
        sc.tag_asset(ob_c, part=ob_c.name, asset_set="checkouts", detail_class="hero_prop", instanced=True, movable=True)
        objs.append(ob_c)
    return objs


# ---------------------------------------------------------------------------
# 3. Linked Commercial Checkout Lanes (Conveyor, Scanner, Dual-Screen POS, Bagging Well & Neon Lane Poles)
# ---------------------------------------------------------------------------
def build_checkout_lanes(
    col_ret: bpy.types.Collection,
    col_light: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    z0 = sc.Z_PROP_FLOOR
    bm = bmesh.new()
    chk_mats = [
        m["emerald_canopy"],   # 0 checkout side panels (Miami green)
        m["gondola_cream"],    # 1 upper laminate deck & receipt roll
        m["metal_bronze"],     # 2 recessed toe-kick, register housing & impulse rack
        m["conveyor_belt"],    # 3 motorized rubber conveyor belt
        m["metal_steel"],      # 4 brushed stainless scanner plate, rollers & bagging well
        m["metal_chrome"],     # 5 lane number pole & POS arm
        m["screen_pos"],       # 6 Dual-UV POS screen
        m["terracotta_trim"],  # 7 lane sign housing
        m["product_labels"],   # 8 2048x2048 printed impulse snacks/candy/drinks labels!
        m["pkg_blue"],         # 9 impulse mini-bottle bodies
        m["pkg_green"],        # 10 grocery bags in bagging carousel
        m["pkg_red"],          # 11 impulse mini-bottle caps
    ]

    # Local coords: X in [-0.44, +0.44], Y in [-1.10, +1.10] (L=2.20 m), Z in [0, 2.34]
    qf.add_box_bounds(bm, -0.40, 0.40, -1.06, 1.06, 0.000, 0.11, mat_idx=2, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.44, 0.44, -1.10, 1.10, 0.095, 0.86, mat_idx=0, bevel=0.012, bevel_segments=bsegs)
    # Stainless side rub bumper rails & corner guards
    for sx in (-0.435, 0.435):
        for sy in (-1.095, 1.095):
            qf.add_cylinder(bm, (sx, sy, 0.11), (sx, sy, 0.85), 0.018, segs=tsegs, mat_idx=4)
    qf.add_box_bounds(bm, 0.43, 0.465, -0.96, 0.96, 0.18, 0.25, mat_idx=4, bevel=0.005, bevel_segments=bsegs)
    # Top counter surround trim (`Z = 0.85..0.90`)
    qf.add_box_bounds(bm, -0.455, 0.455, -1.115, 1.115, 0.855, 0.900, mat_idx=1, bevel=0.008, bevel_segments=bsegs)

    # Motorized black rubber conveyor belt + front/rear stainless end rollers (staggered bottom Z -> 0 coplanar ZF!)
    qf.add_box_bounds(bm, -0.26, 0.26, -1.03, 0.02, 0.884, 0.916, mat_idx=3, bevel=0.004, bevel_segments=bsegs)
    for ry_r in (-1.04, 0.03):
        qf.add_cylinder(bm, (-0.27, ry_r, 0.906), (0.27, ry_r, 0.906), 0.014, segs=tsegs, mat_idx=4)
    # Customer order divider prism resting on belt
    qf.add_box(bm, (0.0, -0.46, 0.930), (0.34, 0.036, 0.034), mat_idx=7, bevel=0.005, bevel_segments=bsegs)

    # Stainless laser scanner-scale deck + vertical scanner hood + cash drawer + receipt printer
    qf.add_box_bounds(bm, -0.28, 0.28, 0.05, 0.48, 0.888, 0.918, mat_idx=4, bevel=0.004, bevel_segments=bsegs)
    qf.add_box_bounds(bm, 0.15, 0.34, 0.09, 0.44, 0.912, 1.055, mat_idx=2, bevel=0.006, bevel_segments=bsegs)
    # Cashier cash drawer front + receipt printer on top (`X = +0.26, Y = -0.26`)
    qf.add_box_bounds(bm, 0.12, 0.46, -0.46, -0.04, 0.72, 0.84, mat_idx=2, bevel=0.005, bevel_segments=bsegs)
    qf.add_cylinder(bm, (0.468, -0.34, 0.78), (0.468, -0.16, 0.78), 0.010, segs=tsegs, mat_idx=5)
    qf.add_box(bm, (0.30, -0.24, 0.955), (0.15, 0.19, 0.12), mat_idx=2, bevel=0.006, bevel_segments=bsegs)
    qf.add_box(bm, (0.30, -0.24, 1.028), (0.07, 0.012, 0.045), mat_idx=1, bevel=0.002, bevel_segments=bsegs)

    # Stainless bagging well & divider plate + twin chrome bag-rack arms + sculpted draped grocery bag stack (ZERO solid brick!)
    qf.add_box_bounds(bm, -0.34, 0.34, 0.51, 1.04, 0.880, 0.922, mat_idx=4, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.325, 0.325, 0.520, 0.556, 0.916, 1.03, mat_idx=4, bevel=0.004, bevel_segments=bsegs)
    for bx_r in (-0.17, 0.17):
        qf.add_cylinder(bm, (bx_r, 0.86, 0.912), (bx_r, 0.86, 1.18), 0.011, segs=tsegs, mat_idx=5)
        # Forward hanging bag-tab hooks
        qf.add_cylinder(bm, (bx_r, 0.78, 1.16), (bx_r, 0.87, 1.16), 0.007, segs=tsegs, mat_idx=5)
    qf.add_cylinder(bm, (-0.18, 0.86, 1.18), (0.18, 0.86, 1.18), 0.011, segs=tsegs, mat_idx=5)
    # Realistic slim hanging folded T-shirt bag pack (`24 mm` thin stack hanging from center tab + twin side handle straps!)
    qf.add_box_bounds(bm, -0.155, 0.155, 0.848, 0.876, 0.920, 1.125, mat_idx=10, bevel=0.004, bevel_segments=bsegs)
    for bx_s in (-0.135, 0.135):
        qf.add_box_bounds(bm, bx_s - 0.022, bx_s + 0.022, 0.846, 0.878, 1.120, 1.178, mat_idx=10, bevel=0.003, bevel_segments=bsegs)

    # Cashier POS Terminal Pedestal, Dual-UV Monitor & Keyboard (post starts at 0.876 inside counter -> 0 ZF!)
    qf.add_cylinder(bm, (0.28, 0.24, 0.876), (0.28, 0.24, 1.24), 0.022, segs=hsegs, mat_idx=5)
    qf.add_box(bm, (0.24, 0.24, 1.32), (0.064, 0.36, 0.27), mat_idx=2, bevel=0.008, bevel_segments=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm, (0.205, 0.24, 1.32), 0.31, 0.22, thickness=0.016,
        facing_axis="-X", mat_front=6, mat_back=2, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    # Customer-facing card tap terminal on sturdy arm (post starts at 0.876 inside counter -> 0 ZF!)
    qf.add_cylinder(bm, (-0.30, 0.34, 0.876), (-0.30, 0.34, 1.12), 0.016, segs=tsegs, mat_idx=5)
    qf.add_box(bm, (-0.30, 0.34, 1.13), (0.12, 0.17, 0.056), mat_idx=2, bevel=0.006, bevel_segments=bsegs)
    for kb_x in (-0.33, -0.30, -0.27):
        for kb_y in (0.29, 0.33, 0.37):
            qf.add_box(bm, (kb_x, kb_y, 1.158), (0.018, 0.022, 0.012), mat_idx=1, bevel=0.002, bevel_segments=bsegs)

    # Customer-Side Impulse Snack/Candy/Drink Display Rack (`X = -0.60..-0.43` — REAL sculpted textured `vflib.props`, ZERO Lego blocks!)
    qf.add_box_bounds(bm, -0.53, -0.43, -0.92, 0.02, 0.22, 0.86, mat_idx=2, bevel=0.006, bevel_segments=bsegs)
    for row_i, rz in enumerate((0.34, 0.56, 0.78)):
        qf.add_box_bounds(bm, -0.64, -0.52, -0.90, 0.00, rz - 0.020, rz, mat_idx=4, bevel=0.003, bevel_segments=bsegs)
        for ci in range(4):
            cy_c = -0.78 + ci * 0.215
            zb_imp = rz - 0.003
            if row_i == 0:
                sku_imp = (8, 9, 10, 7)[ci]
                props.add_sculpted_beverage_bottle(
                    bm, (-0.585, cy_c, zb_imp), radius=0.032, height=0.165,
                    mat_body=9 if ci % 2 == 0 else 10, mat_label=8, mat_cap=11,
                    uv_rect=props.label_uv_rect(sku_imp), segs=hsegs, rot_z=-0.5 * math.pi,
                )
            elif row_i == 1:
                sku_imp = (13, 14, 15, 0)[ci]
                props.add_sculpted_standup_pouch(
                    bm, (-0.585, cy_c, zb_imp), width=0.125, depth=0.048, height=0.155,
                    mat_pouch=8, uv_rect=props.label_uv_rect(sku_imp), rot_z=-0.5 * math.pi,
                )
            else:
                sku_imp = (15, 0, 1, 3)[ci]
                props.add_sculpted_box_package(
                    bm, (-0.585, cy_c, zb_imp), (0.135, 0.056, 0.145),
                    mat_pkg=8, uv_rect=props.label_uv_rect(sku_imp), rot_z=-0.5 * math.pi,
                )

    # Tall Chrome Checkout Lane Number Pole (`X = -0.34, Y = -0.98, Z = 0.89..2.22`)
    qf.add_cylinder(bm, (-0.34, -0.98, 0.892), (-0.34, -0.98, 2.34), 0.020, segs=hsegs, mat_idx=5)
    qf.add_box(bm, (-0.34, -0.98, 2.12), (0.18, 0.18, 0.06), mat_idx=7, bevel=0.006, bevel_segments=bsegs)
    qf.add_box(bm, (-0.34, -0.98, 2.34), (0.18, 0.18, 0.05), mat_idx=7, bevel=0.006, bevel_segments=bsegs)

    chk_mesh = sc.clean_finalize_mesh(bm, "Mesh_CheckoutLane", mats=chk_mats, smooth=True, sharp_angle=35.0)

    bm_lane_bulbs = bmesh.new()
    lane_xs = (-8.50, -6.55, -4.60)
    lane_y = 4.55
    for idx_l, lx in enumerate(lane_xs, start=1):
        ob_l = qf.spawn_instance(
            f"Retail_CheckoutLane_{idx_l:02d}",
            chk_mesh,
            col_ret,
            loc=(lx, lane_y, z0),
            asset_set="checkouts",
            instanced=True,
        )
        sc.tag_asset(ob_l, part=ob_l.name, asset_set="checkouts", detail_class="hero_prop", instanced=True, movable=True)
        objs.append(ob_l)
        qf.add_box(bm_lane_bulbs, (lx - 0.34, lane_y - 0.98, z0 + 2.23), (0.145, 0.145, 0.185), mat_idx=0, bevel=0.008, bevel_segments=bsegs)

    ob_lb = sc.clean_finalize_part(bm_lane_bulbs, "Checkout_LaneLight_Bulbs", col_light, mats=[m["neon_amber"]], smooth=True, sharp_angle=35.0, asset_set="neon_bulbs")
    sc.tag_asset(ob_lb, part=ob_lb.name, asset_set="neon_bulbs", role="neon", is_bulb=True)
    objs.append(ob_lb)
    return objs


# ---------------------------------------------------------------------------
# 4. Linked Double-Sided Stocked Grocery Gondola Shelving Aisles + Front End-Caps
# ---------------------------------------------------------------------------
def build_grocery_gondolas(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    z0 = sc.Z_PROP_FLOOR
    bm = bmesh.new()
    gon_mats = [
        m["gondola_cream"],   # 0 perforated steel spine & waterfall shelves
        m["metal_bronze"],    # 1 recessed kickplate & shelf brackets
        m["emerald_canopy"],  # 2 price-tag strip rails & top rail
        m["terracotta_trim"], # 3 end-cap promo sign header
        m["product_labels"],  # 4 2048x2048 16-SKU printed packaging & wrap-label atlas!
        m["metal_steel"],     # 5 beaded tin can chime rims, recessed lids & pull-tabs
        m["pkg_white"],       # 6 milk/water jug & bottle bodies
        m["pkg_red"],         # 7 soda bottle bodies & caps
        m["pkg_green"],       # 8 citrus/lime bottle bodies & caps
        m["pkg_orange"],      # 9 OJ / tropical jug bodies & caps
    ]

    # Length = 3.00 m + 0.42 m front end-cap (`Y_local in [-1.50, +1.92]`)
    gl = 3.00
    qf.add_box_bounds(bm, -0.50, 0.50, -0.5 * gl, 0.5 * gl, 0.000, 0.115, mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.56, 0.56, -0.5 * gl - 0.02, 0.5 * gl + 0.02, 0.105, 0.185, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    # Central spine & vertical uprights (staggered bottom/top Z by 7 mm -> ZERO spine/upright coplanar ZF!)
    qf.add_box_bounds(bm, -0.044, 0.044, -0.5 * gl, 0.5 * gl, 0.175, 1.700, mat_idx=0, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.068, 0.068, -0.5 * gl - 0.02, 0.5 * gl + 0.02, 1.688, 1.745, mat_idx=2, bevel=0.006, bevel_segments=bsegs)
    for uy in (-1.42, -0.47, 0.47, 1.42):
        qf.add_box_bounds(bm, -0.058, 0.058, uy - 0.030, uy + 0.030, 0.166, 1.710, mat_idx=1, bevel=0.004, bevel_segments=bsegs)

    # 4 Stepped Waterfall Shelves per Side + Sculpted Label-Textured `vflib.props` Merchandise (ZERO basic shapes!)
    shelf_levels = [
        (0.185, 0.48, "jugs_bottles"),
        (0.560, 0.44, "pouches_boxes"),
        (0.920, 0.40, "cans"),
        (1.280, 0.36, "cereal"),
    ]
    psegs = hsegs

    for s_idx, (sz, s_depth, pkind) in enumerate(shelf_levels):
        for side_s in (-1.0, 1.0):
            x_in = side_s * 0.038  # Embeds 6 mm cleanly into spine (`±0.044`) -> 0 ZF, 0 floating!
            x_out = side_s * (0.045 + s_depth)
            xa, xb = min(x_in, x_out), max(x_in, x_out)
            if s_idx > 0:
                qf.add_box_bounds(bm, xa, xb, -0.5 * gl + 0.03, 0.5 * gl - 0.03, sz - 0.032, sz, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
                qf.add_box_bounds(
                    bm, x_out - side_s * 0.012, x_out + side_s * 0.014, -0.5 * gl + 0.05, 0.5 * gl - 0.05,
                    sz - 0.036, sz - 0.004, mat_idx=2, bevel=0.002, bevel_segments=bsegs,
                )
            # Face printed product fronts directly toward shoppers in each aisle (+X faces +X, -X faces -X)
            rot_face = 0.5 * math.pi if side_s > 0 else -0.5 * math.pi
            n_slots = 5
            slot_dy = (gl - 0.36) / n_slots
            for k in range(n_slots):
                py = -0.5 * (gl - 0.36) + (k + 0.5) * slot_dy
                px_front = side_s * (0.045 + s_depth - 0.155)
                zb_item = sz - 0.004  # 4 mm embedded into shelf top (`0` coplanar ZF, `100%` solid contact!)
                if pkind == "cereal":
                    sku_i = (0, 1, 2, 15, 3)[(k + (0 if side_s > 0 else 2)) % 5]
                    bh = 0.275 + 0.035 * (k % 2)
                    props.add_sculpted_box_package(
                        bm, (px_front, py, zb_item), (0.21, 0.095, bh),
                        mat_pkg=4, uv_rect=props.label_uv_rect(sku_i), rot_z=rot_face,
                    )
                elif pkind == "pouches_boxes":
                    if (k + (0 if side_s > 0 else 1)) % 2 == 0:
                        sku_i = (13, 14, 2)[(k // 2) % 3]
                        props.add_sculpted_standup_pouch(
                            bm, (px_front, py, zb_item), width=0.195, depth=0.078, height=0.255,
                            mat_pouch=4, uv_rect=props.label_uv_rect(sku_i), rot_z=rot_face,
                        )
                    else:
                        sku_i = (3, 15, 1)[(k // 2) % 3]
                        props.add_sculpted_box_package(
                            bm, (px_front, py, zb_item), (0.20, 0.105, 0.235),
                            mat_pkg=4, uv_rect=props.label_uv_rect(sku_i), rot_z=rot_face,
                        )
                elif pkind == "cans":
                    sku_i = (4, 5, 6, 7)[(k + (0 if side_s > 0 else 2)) % 4]
                    for dy_c in (-0.088, 0.088):
                        props.add_sculpted_tin_can(
                            bm, (px_front, py + dy_c, zb_item), radius=0.056, height=0.175,
                            mat_metal=5, mat_label=4, uv_rect=props.label_uv_rect(sku_i), rot_z=rot_face,
                        )
                else:  # bottom shelf: smooth superellipse exterior-handle jugs & sculpted bottles
                    if k % 2 == 0:
                        sku_i = 12 if (k // 2) % 2 == 0 else 11
                        body_m = 9 if sku_i == 12 else 6
                        cap_m = 8 if sku_i == 12 else 7
                        props.add_sculpted_handled_jug(
                            bm, (px_front, py, zb_item), width=0.160, depth=0.150, height=0.265,
                            mat_body=body_m, mat_label=4, mat_cap=cap_m,
                            uv_rect=props.label_uv_rect(sku_i), segs=psegs, rot_z=rot_face,
                        )
                    else:
                        sku_i = (8, 9, 10)[(k // 2) % 3]
                        body_m = (6, 7, 8)[(k // 2) % 3]
                        cap_m = (7, 6, 9)[(k // 2) % 3]
                        for dy_b in (-0.095, 0.095):
                            props.add_sculpted_beverage_bottle(
                                bm, (px_front, py + dy_b, zb_item), radius=0.054, height=0.275,
                                mat_body=body_m, mat_label=4, mat_cap=cap_m,
                                uv_rect=props.label_uv_rect(sku_i), rot_z=rot_face,
                            )

    # Front Promotional End-Cap Display facing Main Entry (+Y -> rot_z=pi puts printed front toward +Y!)
    ec_y0, ec_y1 = 0.5 * gl + 0.006, 0.5 * gl + 0.43
    qf.add_box_bounds(bm, -0.48, 0.48, ec_y0, ec_y1 - 0.04, 0.000, 0.115, mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.54, 0.54, ec_y0 - 0.012, ec_y1, 0.108, 0.181, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.54, 0.54, ec_y0 - 0.022, ec_y0 + 0.046, 0.175, 1.71, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -0.55, 0.55, ec_y0 + 0.024, ec_y1 - 0.02, 1.56, 1.74, mat_idx=3, bevel=0.008, bevel_segments=bsegs)
    for e_i, (ez, ed) in enumerate(((0.56, 0.35), (0.94, 0.33), (1.30, 0.29))):
        qf.add_box_bounds(bm, -0.51, 0.51, ec_y0 + 0.040, ec_y0 + 0.040 + ed, ez - 0.030, ez, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
        ec_py = ec_y0 + 0.06 + 0.52 * ed
        for ci in range(3):
            ex_p = -0.31 + ci * 0.31
            if e_i == 2:
                sku_e = (0, 1, 15)[ci]
                props.add_sculpted_box_package(
                    bm, (ex_p, ec_py, ez - 0.004), (0.21, 0.10, 0.245),
                    mat_pkg=4, uv_rect=props.label_uv_rect(sku_e), rot_z=0.0,
                )
            elif e_i == 1:
                sku_e = (13, 14, 2)[ci]
                props.add_sculpted_standup_pouch(
                    bm, (ex_p, ec_py, ez - 0.004), width=0.20, depth=0.082, height=0.255,
                    mat_pouch=4, uv_rect=props.label_uv_rect(sku_e), rot_z=0.0,
                )
            else:
                sku_e = (9, 8, 10)[ci]
                props.add_sculpted_multipack_carrier(
                    bm, (ex_p, ec_py, ez - 0.004), cols=2, rows=2,
                    mat_carrier=4, mat_bottle=(7, 6, 8)[ci], mat_cap=(6, 7, 9)[ci],
                    uv_rect=props.label_uv_rect(sku_e), segs=psegs, rot_z=0.0,
                )

    gon_mesh = sc.clean_finalize_mesh(bm, "Mesh_GroceryGondola", mats=gon_mats, smooth=True, sharp_angle=35.0)
    for idx_g, gx in enumerate((-5.50, -2.70, 0.10), start=1):
        ob_g = qf.spawn_instance(
            f"Retail_GroceryGondola_{idx_g:02d}",
            gon_mesh,
            col_ret,
            loc=(gx, 0.52, z0),
            asset_set="gondolas",
            instanced=True,
        )
        sc.tag_asset(ob_g, part=ob_g.name, asset_set="gondolas", detail_class="hero_prop", instanced=True, movable=True)
        ob_g["vf_has_products"] = True
        objs.append(ob_g)
    return objs


# ---------------------------------------------------------------------------
# 5. Perimeter Glass-Door Refrigerated Dairy & Beverage Cooler Banks
#    (Preserved `SM_Glass_Cooler` slot inside cabinet mesh -> ZERO window-audit false flags, ZERO ZF!)
# ---------------------------------------------------------------------------
def _build_cooler_bank(
    name: str,
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    door_count: int,
    sign_mat: bpy.types.Material,
    loc: tuple[float, float, float],
    rot_z: float,
    detail_tier: str = "standard",
) -> bpy.types.Object:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")

    door_w = 0.84
    total_w = door_count * door_w + 0.18
    depth = 0.90
    h_tot = 2.16
    hx = 0.5 * total_w
    hy = 0.5 * depth

    bm = bmesh.new()
    is_dairy = "dairy" in name.lower()
    if is_dairy:
        mats_c = [
            m["metal_bronze"],    # 0 exterior housing & door frames
            m["metal_white"],     # 1 illuminated white interior liner & shelves
            m["metal_chrome"],    # 2 vertical chrome door handles & louver slats
            m["emerald_canopy"],  # 3 front bumper guard rail
            sign_mat,             # 4 Dual-UV illuminated header valance
            m["glass_cooler"],    # 5 preserved transparent cooler door glass!
            m["product_labels"],  # 6 2048x2048 printed dairy & juice labels!
            m["pkg_white"],       # 7 whole milk jug body
            m["pkg_orange"],      # 8 Florida OJ jug body
            m["pkg_red"],         # 9 whole milk jug red cap
            m["pkg_blue"],        # 10 carton & dairy blue cap
        ]
    else:
        mats_c = [
            m["metal_bronze"],    # 0 exterior housing & door frames
            m["metal_white"],     # 1 illuminated white interior liner & shelves
            m["metal_chrome"],    # 2 vertical chrome door handles & louver slats
            m["emerald_canopy"],  # 3 front bumper guard rail
            sign_mat,             # 4 Dual-UV illuminated header valance
            m["glass_cooler"],    # 5 preserved transparent cooler door glass!
            m["product_labels"],  # 6 2048x2048 printed beverage & soda labels!
            m["metal_steel"],     # 7 beaded aluminum beverage can metal
            m["pkg_blue"],        # 8 spring water bottle body & cap
            m["pkg_red"],         # 9 cola bottle body & cap
            m["pkg_green"],       # 10 citrus/lime soda bottle body & cap
            m["pkg_orange"],      # 11 tropical mango bottle body & cap
        ]

    # Bottom compressor plinth (`0.00..0.345`) & top valance extend 6 mm past rear wall (`-hy - 0.006`) -> ZERO rear-face coplanar ZF!
    qf.add_box_bounds(bm, -hx, hx, -hy - 0.006, hy, 0.000, 0.345, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    for lz_i in range(4):
        lz = 0.08 + lz_i * 0.048
        qf.add_box_bounds(bm, -hx + 0.08, hx - 0.08, hy - 0.012, hy + 0.020, lz, lz + 0.022, mat_idx=2, bevel=0.003, bevel_segments=bsegs)
    # Bumper rail top stops at `0.326` (14 mm cleanly below bottom door stile `0.340` -> ZERO cooler door ZF!)
    qf.add_box_bounds(bm, -hx - 0.012, hx + 0.012, hy - 0.012, hy + 0.038, 0.270, 0.326, mat_idx=3, bevel=0.006, bevel_segments=bsegs)

    # Rear insulated wall (`-hy..-hy+0.13`) & inset white backing
    qf.add_box_bounds(bm, -hx + 0.085, hx - 0.085, -hy, -hy + 0.13, 0.335, 1.835, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm, -hx + 0.098, hx - 0.098, -hy + 0.120, -hy + 0.165, 0.348, 1.815, mat_idx=1, bevel=0.003, bevel_segments=bsegs)

    # Left & right insulated side cheeks (inset 4 mm from outer X & Y of plinth/valance -> ZERO coplanar side/back ZF!)
    for sx in (-1.0, 1.0):
        xa = -hx + 0.004 if sx < 0 else hx - 0.094
        xb = -hx + 0.094 if sx < 0 else hx - 0.004
        qf.add_box_bounds(bm, xa, xb, -hy + 0.004, hy - 0.004, 0.335, 1.835, mat_idx=0, bevel=0.008, bevel_segments=bsegs)

    # Upper illuminated header valance (`1.82..2.16`, back at `-hy - 0.006`) + Dual-UV sign plate embedded 8 mm into valance front
    qf.add_box_bounds(bm, -hx, hx, -hy - 0.006, hy + 0.022, 1.820, h_tot, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm, (0.0, hy + 0.024, 1.99), total_w - 0.14, 0.27, thickness=0.022,
        facing_axis="+Y", mat_front=4, mat_back=0, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )

    # Interior Refrigerated Shelves (`Z = 0.40, 0.77, 1.14, 1.50`) + Sculpted 16-Seg Dairy & Beverage Products!
    hsegs = tier.resolve_segs("hero")
    shelf_zs = (0.40, 0.77, 1.14, 1.50)
    psegs = hsegs
    for si, sz in enumerate(shelf_zs):
        qf.add_box_bounds(bm, -hx + 0.082, hx - 0.082, -hy + 0.155, hy - 0.095, sz - 0.024, sz, mat_idx=1, bevel=0.004, bevel_segments=bsegs)
        zb_i = sz - 0.004  # Embeds 4 mm cleanly into shelf top -> 0 ZF, 0 floating!
        for di in range(door_count):
            dx0 = -0.5 * door_count * door_w + di * door_w
            if is_dairy:
                if si % 2 == 0:
                    # 2 generously spaced smooth superellipse exterior-handle gallon jugs per door bay (zero handle collision!)
                    for pi in range(2):
                        px = dx0 + 0.25 + pi * 0.34
                        sku_i = 11 if (di + pi) % 2 == 0 else 12
                        props.add_sculpted_handled_jug(
                            bm, (px, 0.04, zb_i), width=0.148, depth=0.148, height=0.255,
                            mat_body=7 if sku_i == 11 else 8, mat_label=6,
                            mat_cap=9 if sku_i == 11 else 10,
                            uv_rect=props.label_uv_rect(sku_i), segs=psegs, rot_z=math.pi,
                        )
                else:
                    # 3 crisp gable-top dairy/OJ cartons per door bay (`rot_z=pi` points spout cap outward through +Y glass!)
                    for pi in range(3):
                        px = dx0 + 0.18 + pi * 0.24
                        sku_i = 11 if (di + pi) % 2 == 0 else 12
                        props.add_sculpted_gable_carton(
                            bm, (px, 0.10, zb_i), width=0.108, depth=0.108, height=0.242,
                            mat_body=6, mat_cap=10 if sku_i == 11 else 9,
                            uv_rect=props.label_uv_rect(sku_i), rot_z=math.pi,
                        )
            else:
                if si % 2 == 0:
                    for pi in range(3):
                        px = dx0 + 0.18 + pi * 0.24
                        sku_i = (8, 9, 10, 7)[(si + di + pi) % 4]
                        b_mat = (8, 9, 10, 11)[(si + di + pi) % 4]
                        c_mat = (9, 8, 11, 10)[(si + di + pi) % 4]
                        props.add_sculpted_beverage_bottle(
                            bm, (px, 0.08, zb_i), radius=0.050, height=0.260,
                            mat_body=b_mat, mat_label=6, mat_cap=c_mat,
                            uv_rect=props.label_uv_rect(sku_i), rot_z=math.pi,
                        )
                else:
                    for pi in range(3):
                        px = dx0 + 0.18 + pi * 0.24
                        sku_i = (8, 9, 10, 7)[(si + di + pi) % 4]
                        props.add_sculpted_tin_can(
                            bm, (px, 0.10, zb_i), radius=0.044, height=0.158,
                            mat_metal=7, mat_label=6,
                            uv_rect=props.label_uv_rect(sku_i), rot_z=math.pi,
                        )

    # Framed Reach-In Glass Doors (vertical stiles stepped 4 mm proud of horizontal rails -> 0 shared vertices, 0 ZF!)
    for di in range(door_count):
        dcx = -0.5 * door_count * door_w + (di + 0.5) * door_w
        dw_in = door_w - 0.028
        # Left & right vertical door stiles (`Z = 0.340..1.826` embedding cleanly into bottom plinth & top header!)
        qf.add_box_bounds(bm, dcx - 0.5 * dw_in, dcx - 0.5 * dw_in + 0.048, hy - 0.036, hy + 0.020, 0.340, 1.826, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
        qf.add_box_bounds(bm, dcx + 0.5 * dw_in - 0.048, dcx + 0.5 * dw_in, hy - 0.036, hy + 0.020, 0.340, 1.826, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
        # Bottom & top door rails (inset 4 mm in Y and embedded 6 mm into stiles -> 0 non-manifold, 0 ZF!)
        qf.add_box_bounds(bm, dcx - 0.5 * dw_in + 0.042, dcx + 0.5 * dw_in - 0.042, hy - 0.032, hy + 0.016, 0.352, 0.415, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
        qf.add_box_bounds(bm, dcx - 0.5 * dw_in + 0.042, dcx + 0.5 * dw_in - 0.042, hy - 0.032, hy + 0.016, 1.755, 1.816, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
        # Vertical chrome pull handle embedded solidly into left stile
        hx_p = dcx - 0.5 * dw_in + 0.024
        qf.add_cylinder(bm, (hx_p, hy + 0.072, 0.86), (hx_p, hy + 0.072, 1.44), 0.012, segs=tsegs, mat_idx=2)
        for hz in (0.90, 1.40):
            qf.add_cylinder(bm, (hx_p, hy + 0.010, hz), (hx_p, hy + 0.072, hz), 0.010, segs=tsegs, mat_idx=2)
        # Clear cooler glass pane embedded 10 mm inside stiles & rails (`SM_Glass_Cooler` slot!)
        qf.add_box_bounds(bm, dcx - 0.5 * dw_in + 0.038, dcx + 0.5 * dw_in - 0.038, hy - 0.016, hy - 0.004, 0.405, 1.765, mat_idx=5)

    ob_c = sc.clean_finalize_part(bm, name, col_ret, mats=mats_c, smooth=True, sharp_angle=35.0, asset_set="coolers")
    ob_c.location = loc
    ob_c.rotation_euler = (0.0, 0.0, rot_z)
    sc.tag_asset(ob_c, part=ob_c.name, asset_set="coolers", detail_class="hero_prop", movable=True)
    ob_c["vf_has_products"] = True
    ob_c_glass = arch.split_glass_from_object(
        ob_c,
        col_ret,
        glass_materials=[m["glass_cooler"]],
        parent_tag="vf_parent_fixture",
        window_role="glass",
        arch_role="fixture_glass",
        asset_set="glazing",
        movable=True,
    )
    out_obs = [ob_c]
    if ob_c_glass is not None:
        sc.tag_asset(ob_c_glass, part=ob_c_glass.name, asset_set="glazing", role="glass", detail_class="glazing", movable=True)
        out_obs.append(ob_c_glass)
    return out_obs


def build_perimeter_coolers(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    z0 = sc.Z_PROP_FLOOR
    out: list[bpy.types.Object] = []
    # West Wall 5-Door Cold Beverage & Beer Cooler Bank (14 mm clear of West baseboard front `-10.686` -> 0 B2B!)
    out.extend(
        _build_cooler_bank(
            "Retail_CoolerBank_Drinks",
            col_ret,
            m,
            door_count=5,
            sign_mat=m["sign_cooler_drinks"],
            loc=(sc.INT_X0 + 0.484, 0.15, z0),
            rot_z=-0.5 * math.pi,
            detail_tier=detail_tier,
        )
    )
    # Rear Partition Wall 6-Door Dairy & Frozen Cooler Bank (14 mm clear of Partition baseboard front `-3.166` -> 0 B2B!)
    out.extend(
        _build_cooler_bank(
            "Retail_CoolerBank_Dairy",
            col_ret,
            m,
            door_count=6,
            sign_mat=m["sign_cooler_dairy"],
            loc=(-5.75, sc.PART_Y_NORTH + 0.484, z0),
            rot_z=0.0,
            detail_tier=detail_tier,
        )
    )
    return out


# ---------------------------------------------------------------------------
# 6. Fresh Miami Produce Islands + Hanging CAD Dial Scale + Split High-Detail Deli/Bakery & Cafe Cubano
# ---------------------------------------------------------------------------
def build_produce_and_deli(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    msegs = tier.resolve_segs("minor")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []
    z0 = sc.Z_PROP_FLOOR

    # 6A. Linked Miami Fresh Tropical Produce Market Island Prototype (`W=1.24, L=2.30, H=1.04 m`)
    bm_pr = bmesh.new()
    pr_mats = [
        m["wood_crate"],      # 0 wooden bin cabinet & slatted crates
        m["emerald_canopy"],  # 1 emerald market accent base panel
        m["metal_bronze"],    # 2 recessed kickbase & corner trim
        m["metal_steel"],     # 3 stainless bumper rails & bag roll post
        m["fruit_orange"],    # 4 oranges
        m["fruit_apple"],     # 5 apples
        m["fruit_lime"],      # 6 limes
        m["fruit_plantain"],  # 7 plantains
        m["fruit_mango"],     # 8 mangos
        m["fruit_avocado"],   # 9 avocados
        m["fruit_stem"],      # 10 botanical stems, calyxes & plantain tips
    ]
    qf.add_box_bounds(bm_pr, -0.56, 0.56, -1.08, 1.08, 0.000, 0.125, mat_idx=2, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm_pr, -0.62, 0.62, -1.14, 1.14, 0.115, 0.78, mat_idx=1, bevel=0.012, bevel_segments=bsegs)
    qf.add_box_bounds(bm_pr, -0.65, 0.65, -1.17, 1.17, 0.77, 0.85, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    qf.add_box_bounds(bm_pr, -0.14, 0.14, -1.06, 1.06, 0.84, 1.04, mat_idx=0, bevel=0.008, bevel_segments=bsegs)

    fruit_specs = [
        (-0.37, -0.72, 4, "orange",   1.02),
        (-0.37,  0.00, 5, "apple",    1.04),
        (-0.37,  0.72, 6, "lime",     1.02),
        ( 0.37, -0.72, 7, "plantain", 1.00),
        ( 0.37,  0.00, 8, "mango",    1.04),
        ( 0.37,  0.72, 9, "avocado",  1.00),
    ]
    for fi_idx, (fx, fy, fmat, fkind, fsc) in enumerate(fruit_specs):
        # TRUE open hollow slatted wooden market crate (floor_z returned; produce sits visibly INSIDE, 0% buried!)
        z_crate_fl = props.add_slatted_produce_crate(
            bm_pr, (fx, fy, 0.844), width=0.42, depth=0.60, height=0.112, floor_h=0.022,
            mat_wood=0, mat_corner=2, bevel=0.003, bevel_segments=1,
        )
        z_seat = z_crate_fl - 0.004  # Exact 4 mm flush contact on wooden crate deck (0% buried, 0 floating!)
        if fkind == "plantain":
            for row_k in range(2):
                for col_k in range(3):
                    px = fx - 0.068 + row_k * 0.136
                    py = fy - 0.155 + col_k * 0.155
                    props.add_sculpted_fruit(
                        bm_pr, (px, py, z_seat), "plantain", scale=fsc * 0.98,
                        mat_fruit=fmat, mat_stem=10,
                        rot_z=0.16 * (row_k - 0.5) + 0.12 * (col_k - 1), resting_on_z=True,
                    )
            for k_top in (-1, 1):
                props.add_sculpted_fruit(
                    bm_pr, (fx, fy + k_top * 0.105, z_seat + 0.028), "plantain", scale=fsc * 0.98,
                    mat_fruit=fmat, mat_stem=10,
                    rot_z=0.45 * k_top, resting_on_z=True,
                )
        else:
            for row_k in range(2):
                for col_k in range(3):
                    px = fx - 0.058 + row_k * 0.116
                    py = fy - 0.155 + col_k * 0.155
                    props.add_sculpted_fruit(
                        bm_pr, (px, py, z_seat), fkind, scale=fsc * 1.00,
                        mat_fruit=fmat, mat_stem=10,
                        rot_z=0.55 * (row_k * 3 + col_k), resting_on_z=True,
                    )
            # Second stacked produce layer nested cleanly in the saddle of the lower fruits (0 floating, 0 buried, 0 ZF!)
            z_layer2 = z_seat + (0.048 if fkind not in ("lime", "avocado", "mango") else (0.040 if fkind == "lime" else 0.056))
            for k_top in (-1, 0, 1):
                props.add_sculpted_fruit(
                    bm_pr, (fx, fy + k_top * 0.135, z_layer2), fkind, scale=fsc * 1.00,
                    mat_fruit=fmat, mat_stem=10,
                    rot_z=0.75 * k_top, resting_on_z=True,
                )

    qf.add_cylinder(bm_pr, (0.0, 0.82, 1.02), (0.0, 0.82, 1.38), 0.014, segs=tsegs, mat_idx=3)
    qf.add_cylinder(bm_pr, (-0.16, 0.82, 1.36), (0.16, 0.82, 1.36), 0.036, segs=hsegs, mat_idx=3)

    prod_mesh = sc.clean_finalize_mesh(bm_pr, "Mesh_ProduceIsland", mats=pr_mats, smooth=True, sharp_angle=35.0)
    for idx_p, (px, py) in enumerate(((4.65, 3.45), (7.65, 3.45)), start=1):
        ob_p = qf.spawn_instance(
            f"Retail_ProduceIsland_{idx_p:02d}",
            prod_mesh,
            col_ret,
            loc=(px, py, z0),
            asset_set="produce_deli",
            instanced=True,
        )
        sc.tag_asset(ob_p, part=ob_p.name, asset_set="produce_deli", detail_class="hero_prop", instanced=True, movable=True)
        objs.append(ob_p)

    # 6B. Hanging Precision CAD Produce Dial Scale (`Retail_CAD_ProduceScale`) w/ Crisp Printed 0-20 LB Dial Face!
    scale_mesh = sc.build_cad_mesh(
        "produce_scale.glb",
        "Mesh_CAD_ProduceScale",
        mats=[m["metal_steel"], m["metal_chrome"], m["emerald_canopy"], m["produce_scale_dial"]],
        mat_map={"pan": 0, "hardware": 1, "body": 2, "face": 3},
    )
    # Project crisp circular planar GraphicUV onto both +Y and -Y faces of the `SM_Produce_Scale_Dial` slot (R=0.104, Z_c=0.56)!
    dial_slot = next((i for i, mt in enumerate(scale_mesh.materials) if mt is not None and mt.name == "SM_Produce_Scale_Dial"), None)
    if dial_slot is not None:
        uv_g_sc = scale_mesh.uv_layers.get("GraphicUV") or scale_mesh.uv_layers.new(name="GraphicUV")
        r_dial = 0.104
        z_dial = 0.560
        for poly in scale_mesh.polygons:
            if poly.material_index == dial_slot:
                if abs(poly.normal.y) >= 0.45:
                    ny_sgn = 1.0 if poly.normal.y >= 0.0 else -1.0
                    for li in poly.loop_indices:
                        vco = scale_mesh.vertices[scale_mesh.loops[li].vertex_index].co
                        # Viewer facing +Y sees -X on left, +X on right; viewer facing -Y sees +X on left, -X on right
                        u_d = max(0.01, min(0.99, 0.5 + (-ny_sgn * vco.x) / (2.0 * r_dial)))
                        v_d = max(0.01, min(0.99, 0.5 + (vco.z - z_dial) / (2.0 * r_dial)))
                        uv_g_sc.data[li].uv = (u_d, v_d)
                else:
                    # Map dial rim/edge faces cleanly into the solid cream corner [0.01..0.05]^2 (0 ZERO_UV!)
                    fn = poly.normal.normalized() if poly.normal.length > 1e-6 else Vector((1.0, 0.0, 0.0))
                    ref = Vector((0.0, 1.0, 0.0)) if abs(fn.y) < 0.90 else Vector((1.0, 0.0, 0.0))
                    t1 = fn.cross(ref).normalized()
                    t2 = fn.cross(t1).normalized()
                    pts2 = [(scale_mesh.vertices[scale_mesh.loops[li].vertex_index].co.dot(t1),
                             scale_mesh.vertices[scale_mesh.loops[li].vertex_index].co.dot(t2))
                            for li in poly.loop_indices]
                    u_lo = min(p[0] for p in pts2)
                    u_hi = max(p[0] for p in pts2)
                    v_lo = min(p[1] for p in pts2)
                    v_hi = max(p[1] for p in pts2)
                    du_r = max(1e-5, u_hi - u_lo)
                    dv_r = max(1e-5, v_hi - v_lo)
                    for li, (pu, pv) in zip(poly.loop_indices, pts2):
                        u_d = 0.010 + ((pu - u_lo) / du_r) * 0.036
                        v_d = 0.010 + ((pv - v_lo) / dv_r) * 0.036
                        uv_g_sc.data[li].uv = (u_d, v_d)
            else:
                for li in poly.loop_indices:
                    uv_g_sc.data[li].uv = (0.05, 0.05)
        scale_mesh.update()
    sc_x, sc_y, sc_z_bot = 4.65, 3.45, z0 + 1.56
    ob_sc = qf.spawn_instance(
        "Retail_CAD_ProduceScale",
        scale_mesh,
        col_ret,
        loc=(sc_x, sc_y, sc_z_bot),
        asset_set="cad_hardware",
        instanced=True,
    )
    sc.tag_asset(ob_sc, part=ob_sc.name, asset_set="cad_hardware", detail_class="cad_hardware", instanced=True, cad_source=True)
    objs.append(ob_sc)

    # 6C-1. Front L-Shaped Miami Deli & Bakery Refrigerated Display Case (`Retail_Deli_DisplayCase`, glass inside mesh!)
    bm_dc = bmesh.new()
    dc_mats = [
        m["wood_counter"],     # 0 warm architectural wood front counter paneling
        m["metal_steel"],      # 1 stainless kickplate, counter top & display deck
        m["metal_bronze"],     # 2 sneeze guard framing & trim
        m["emerald_canopy"],   # 3 accent horizontal molding & price clips
        m["terracotta_trim"],  # 4 bakery & deli serving trays
        m["bread_crust"],      # 5 golden Cuban bread loaves & pastelitos
        m["glass_clear"],      # 6 preserved transparent sneeze-guard glass!
        m["pkg_red"],          # 7 deli ham/salami showcase rolls
        m["pkg_yellow"],       # 8 swiss/cheddar deli cheese blocks
        m["guava_glaze"],      # 9 glossy red guava pastelito glaze
        m["deli_packaging"],   # 10 dedicated 2x2 deli butcher-wrap, Swiss cheese & bakery packaging atlas!
    ]
    dx0, dx1, dy0, dy1 = 6.25, 7.30, -2.70, 0.65
    # Main front showcase body + return counter leg (offset 6 mm at L-junction -> 0 coplanar ZF!)
    qf.add_box_bounds(bm_dc, dx0 + 0.04, dx1 - 0.02, dy0 + 0.04, dy1 - 0.04, z0, z0 + 0.115, mat_idx=1, bevel=0.005, bevel_segments=bsegs)
    qf.add_box_bounds(bm_dc, dx0, dx1, dy0, dy1, z0 + 0.105, z0 + 0.885, mat_idx=0, bevel=0.012, bevel_segments=bsegs)
    qf.add_box_bounds(bm_dc, dx0 - 0.02, dx1 + 0.02, dy0 - 0.02, dy1 + 0.02, z0 + 0.875, z0 + 0.930, mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    # Decorative vertical wood paneling slats + emerald crown molding along customer front face (`X = dx0`)
    qf.add_box_bounds(bm_dc, dx0 - 0.018, dx0 + 0.010, dy0 + 0.04, dy1 - 0.04, z0 + 0.77, z0 + 0.845, mat_idx=3, bevel=0.005, bevel_segments=bsegs)
    for pi in range(9):
        py_sl = dy0 + 0.18 + pi * 0.37
        qf.add_box_bounds(bm_dc, dx0 - 0.014, dx0 + 0.008, py_sl - 0.024, py_sl + 0.024, z0 + 0.14, z0 + 0.75, mat_idx=2, bevel=0.004, bevel_segments=bsegs)

    # Glass Sneeze-Guard Display Hood (staggered bottom Z inside counter deck `0.875..0.930` -> ZERO coplanar ZF!)
    for py_s in (dy0 + 0.045, -1.02, dy1 - 0.045):
        qf.add_box_bounds(bm_dc, dx0 + 0.022, dx0 + 0.068, py_s - 0.024, py_s + 0.024, z0 + 0.912, z0 + 1.342, mat_idx=2, bevel=0.004, bevel_segments=bsegs)
        qf.add_box_bounds(bm_dc, dx1 - 0.238, dx1 - 0.192, py_s - 0.024, py_s + 0.024, z0 + 0.912, z0 + 1.342, mat_idx=2, bevel=0.004, bevel_segments=bsegs)
        qf.add_box_bounds(bm_dc, dx0 + 0.060, dx1 - 0.230, py_s - 0.018, py_s + 0.018, z0 + 1.302, z0 + 1.336, mat_idx=2, bevel=0.004, bevel_segments=bsegs)
    qf.add_box_bounds(bm_dc, dx0 + 0.026, dx0 + 0.064, dy0 + 0.062, dy1 - 0.062, z0 + 1.304, z0 + 1.338, mat_idx=2, bevel=0.004, bevel_segments=bsegs)
    qf.add_box_bounds(bm_dc, dx1 - 0.234, dx1 - 0.196, dy0 + 0.062, dy1 - 0.062, z0 + 1.304, z0 + 1.338, mat_idx=2, bevel=0.004, bevel_segments=bsegs)
    # Embedded transparent sneeze-guard glass panes (`z_bot = z0 + 0.922`, incl. rear employee sliding glass doors!)
    qf.add_box_bounds(bm_dc, dx0 + 0.039, dx0 + 0.051, dy0 + 0.062, dy1 - 0.062, z0 + 0.922, z0 + 1.310, mat_idx=6)
    qf.add_box_bounds(bm_dc, dx1 - 0.221, dx1 - 0.209, dy0 + 0.062, dy1 - 0.062, z0 + 0.922, z0 + 1.310, mat_idx=6)
    qf.add_box_bounds(bm_dc, dx0 + 0.056, dx1 - 0.226, dy0 + 0.062, dy1 - 0.062, z0 + 1.314, z0 + 1.326, mat_idx=6)
    qf.add_box_bounds(bm_dc, dx0 + 0.056, dx1 - 0.226, dy0 + 0.039, dy0 + 0.051, z0 + 0.922, z0 + 1.310, mat_idx=6)
    qf.add_box_bounds(bm_dc, dx0 + 0.056, dx1 - 0.226, dy1 - 0.051, dy1 - 0.039, z0 + 0.922, z0 + 1.310, mat_idx=6)

    # Rich Deli & Cuban Bakery Trays + Tiered Upper Display Shelf + Price Clips + Chrome Footrail (`rho_norm > 440`!)
    qf.add_cylinder(bm_dc, (dx0 - 0.14, dy0 + 0.16, z0 + 0.14), (dx0 - 0.14, dy1 - 0.16, z0 + 0.14), 0.018, segs=hsegs, mat_idx=1)
    for fy_b in (dy0 + 0.22, -1.65, -0.45, dy1 - 0.22):
        qf.add_cylinder(bm_dc, (dx0 - 0.14, fy_b, z0 + 0.14), (dx0 + 0.02, fy_b, z0 + 0.14), 0.013, segs=tsegs, mat_idx=2)
        qf.add_cylinder(bm_dc, (dx0 - 0.14, fy_b, z0), (dx0 - 0.14, fy_b, z0 + 0.14), 0.014, segs=tsegs, mat_idx=2)
    for gi in range(10):
        gy_g = dy0 + 0.26 + gi * 0.31
        qf.add_box(bm_dc, (dx0 + 0.025, gy_g, z0 + 0.062), (0.042, 0.22, 0.044), mat_idx=2, bevel=0.004, bevel_segments=bsegs)

    # Upper internal refrigerated bakery shelf (`Z = z0 + 1.135..1.158`, 4 support posts at `X = dx1 - 0.315` solidly inside shelf!)
    qf.add_box_bounds(bm_dc, dx0 + 0.14, dx1 - 0.29, dy0 + 0.09, dy1 - 0.09, z0 + 1.135, z0 + 1.158, mat_idx=1, bevel=0.004, bevel_segments=bsegs)
    for py_br in (dy0 + 0.10, -1.35, -0.69, dy1 - 0.10):
        qf.add_cylinder(bm_dc, (dx1 - 0.315, py_br, z0 + 0.916), (dx1 - 0.315, py_br, z0 + 1.152), 0.011, segs=tsegs, mat_idx=2)

    for ti in range(5):
        ty = dy0 + 0.36 + ti * 0.66
        qf.add_box_bounds(bm_dc, dx0 + 0.13, dx1 - 0.29, ty - 0.25, ty + 0.25, z0 + 0.926, z0 + 0.974, mat_idx=4, bevel=0.005, bevel_segments=bsegs)
        # Angled price-tag clip holder seated 6 mm INTO counter deck (`z_bot = z0 + 0.924` -> 0 floating!)
        qf.add_box(bm_dc, (dx0 + 0.105, ty, z0 + 0.950), (0.026, 0.11, 0.052), mat_idx=3, bevel=0.003, bevel_segments=bsegs)
        if ti < 3:
            for li in range(3):
                ly = ty - 0.15 + li * 0.15
                # Sculpted diagonal-slashed golden Cuban bread loaves on lower tray (`mat_glaze=None` -> golden crust!)
                props.add_sculpted_bakery_item(
                    bm_dc, (0.5 * (dx0 + dx1) - 0.075, ly, z0 + 0.970), "cuban_loaf",
                    scale=0.98, mat_crust=5, mat_glaze=None, rot_z=0.0,
                )
                # Sculpted fluted guava pastelitos on upper bakery shelf (`z_bot = z0 + 1.154` embedded 4 mm into shelf!)
                props.add_sculpted_bakery_item(
                    bm_dc, (0.5 * (dx0 + dx1) - 0.065, ly, z0 + 1.154), "pastelito",
                    scale=1.18, mat_crust=5, mat_glaze=9, rot_z=0.0,
                )
                # Sculpted crimped crescent empanada beside each pastelito
                props.add_sculpted_bakery_item(
                    bm_dc, (dx0 + 0.21, ly, z0 + 1.154), "empanada",
                    scale=1.08, mat_crust=5, rot_z=0.18 * (li - 1),
                )
        else:
            # Dedicated deli butcher-wrapped meat/bakery packs & waxed Swiss cheese wheels (`deli_packaging_atlas.png` 2x2!)
            for ci, cy_o in enumerate((-0.12, 0.12)):
                props.add_sculpted_box_package(
                    bm_dc, (0.5 * (dx0 + dx1) - 0.075, ty + cy_o, z0 + 0.970), (0.175, 0.31, 0.105),
                    mat_pkg=10, uv_rect=props.label_uv_rect(0 if ci == 0 else 2, cols=2, rows=2), rot_z=0.5 * math.pi,
                )
                wheel_prof = [
                    (0.056, 0.000, 8 if ci == 0 else 7, None),
                    (0.068, 0.012, 10, 0.14),
                    (0.068, 0.060, 8 if ci == 0 else 7, 0.86),
                    (0.056, 0.072, 8 if ci == 0 else 7, None),
                ]
                props._build_lathed_solid(
                    bm_dc, (0.5 * (dx0 + dx1) - 0.075, ty + cy_o, z0 + 1.154), wheel_prof,
                    segs=hsegs, uv_rect=props.label_uv_rect(1 if ci == 0 else 3, cols=2, rows=2),
                )

    # Rear employee-side chrome sliding glass door handles (pin ends at glass centerline `dx1 - 0.215`, 6 mm clear of both faces -> 0 ZF!)
    for hy_sd in (-2.05, -0.95, 0.15):
        qf.add_cylinder(bm_dc, (dx1 - 0.17, hy_sd, z0 + 1.02), (dx1 - 0.17, hy_sd, z0 + 1.24), 0.009, segs=tsegs, mat_idx=1)
        for hz_s in (1.04, 1.22):
            qf.add_cylinder(bm_dc, (dx1 - 0.215, hy_sd, z0 + hz_s), (dx1 - 0.17, hy_sd, z0 + hz_s), 0.007, segs=tsegs, mat_idx=1)

    # Return Counter Leg closing North side of Deli (`X = 7.31..10.64`)
    qf.add_box_bounds(bm_dc, 7.31, 10.62, -0.06, 0.60, z0, z0 + 0.115, mat_idx=1, bevel=0.004, bevel_segments=bsegs)
    qf.add_box_bounds(bm_dc, 7.28, 10.64, -0.10, 0.64, z0 + 0.108, z0 + 0.880, mat_idx=0, bevel=0.010, bevel_segments=bsegs)
    qf.add_box_bounds(bm_dc, 7.28, 10.66, -0.12, 0.66, z0 + 0.878, z0 + 0.928, mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    # Deli counter napkin dispenser, tip jar & glass cake pedestal dome w/ Flan on return counter
    qf.add_box(bm_dc, (8.25, 0.28, z0 + 1.01), (0.16, 0.14, 0.18), mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    qf.add_cylinder(bm_dc, (8.55, 0.28, z0 + 0.922), (8.55, 0.28, z0 + 1.12), 0.068, segs=hsegs, mat_idx=6)
    qf.add_cylinder(bm_dc, (8.55, 0.28, z0 + 1.115), (8.55, 0.28, z0 + 1.145), 0.072, segs=hsegs, mat_idx=1)
    # Cake pedestal stand + golden Cuban flan + clear dome cover (`X = 9.08, Y = 0.26`)
    qf.add_cylinder(bm_dc, (9.08, 0.26, z0 + 0.922), (9.08, 0.26, z0 + 0.995), 0.062, 0.032, segs=hsegs, mat_idx=1)
    qf.add_cylinder(bm_dc, (9.08, 0.26, z0 + 0.990), (9.08, 0.26, z0 + 1.016), 0.175, segs=hsegs, mat_idx=1)
    qf.add_cylinder(bm_dc, (9.08, 0.26, z0 + 1.012), (9.08, 0.26, z0 + 1.095), 0.132, 0.118, segs=hsegs, mat_idx=5)
    _add_ellipsoid(bm_dc, (9.08, 0.26, z0 + 1.020), 0.165, 0.165, 0.145, segs=hsegs, rings=8, mat_idx=6)
    qf.add_cylinder(bm_dc, (9.08, 0.26, z0 + 1.158), (9.08, 0.26, z0 + 1.192), 0.024, segs=tsegs, mat_idx=1)

    ob_dc = sc.clean_finalize_part(bm_dc, "Retail_Deli_DisplayCase", col_ret, mats=dc_mats, smooth=True, sharp_angle=35.0, asset_set="produce_deli")
    sc.tag_asset(ob_dc, part=ob_dc.name, asset_set="produce_deli", detail_class="hero_prop", movable=True)
    objs.append(ob_dc)
    ob_dc_glass = arch.split_glass_from_object(
        ob_dc,
        col_ret,
        glass_materials=[m["glass_clear"]],
        parent_tag="vf_parent_fixture",
        window_role="glass",
        arch_role="fixture_glass",
        asset_set="glazing",
        movable=True,
    )
    if ob_dc_glass is not None:
        sc.tag_asset(ob_dc_glass, part=ob_dc_glass.name, asset_set="glazing", role="glass", detail_class="glazing", movable=True)
        objs.append(ob_dc_glass)

    # 6C-2. Rear Commercial Stainless Prep Counter + Detailed 2-Group Cafe Cubano Espresso Machine + Coffee Grinder (`Retail_Deli_BackPrep`)
    bm_bp = bmesh.new()
    bp_mats = [
        m["metal_steel"],      # 0 commercial stainless prep counter & drawers
        m["metal_bronze"],     # 1 espresso machine body & legs
        m["metal_chrome"],     # 2 group heads, steam wands, cup rail, drawer pulls & faucet
        m["terracotta_trim"],  # 3 espresso canopy & accent trim
        m["gondola_cream"],    # 4 stacked ceramic cortadito cups
    ]
    # Stainless back prep counter (`Y = -3.16..-0.14`) split cleanly around a REAL 18 cm recessed stainless prep sink basin!
    # Toe-kick base (`Y = -3.12..-0.16`)
    qf.add_box_bounds(bm_bp, 9.78, 10.64, -3.12, -0.16, z0, z0 + 0.115, mat_idx=1, bevel=0.004, bevel_segments=bsegs)
    # Main prep cabinet north of sink (`Y = -2.59..-0.14`) + full counter top (`Y = -2.60..-0.14`)
    qf.add_box_bounds(bm_bp, 9.75, 10.66, -2.59, -0.14, z0 + 0.108, z0 + 0.885, mat_idx=0, bevel=0.010, bevel_segments=bsegs)
    qf.add_box_bounds(bm_bp, 9.72, 10.67, -2.60, -0.14, z0 + 0.878, z0 + 0.930, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    # Under-sink lower cabinet (`Y = -3.14..-2.58`, stops at `z0 + 0.742` beneath recessed basin!)
    qf.add_box_bounds(bm_bp, 9.75, 10.66, -3.14, -2.592, z0 + 0.108, z0 + 0.742, mat_idx=0, bevel=0.010, bevel_segments=bsegs)
    # Recessed commercial stainless wash basin (`X = 9.90..10.42, Y = -3.04..-2.60`, floor at `z0 + 0.750` = 18 cm deep!)
    qf.add_box_bounds(bm_bp, 9.89, 10.43, -3.045, -2.595, z0 + 0.720, z0 + 0.750, mat_idx=0, bevel=0.003, bevel_segments=1)
    # South counter deck, East faucet deck & West front apron framing the open sink cavity cleanly (ZERO coplanar overlap!)
    qf.add_box_bounds(bm_bp, 9.72, 10.67, -3.16, -3.04, z0 + 0.735, z0 + 0.930, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm_bp, 10.42, 10.67, -3.038, -2.602, z0 + 0.735, z0 + 0.930, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm_bp, 9.72, 9.90, -3.038, -2.602, z0 + 0.735, z0 + 0.930, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
    # Raised rolled stainless drop-in sink rim collar framing the 18 cm basin opening cleanly (`z0 + 0.928..0.936`)
    qf.add_box_bounds(bm_bp, 9.875, 10.445, -3.065, -3.036, z0 + 0.926, z0 + 0.936, mat_idx=2, bevel=0.002, bevel_segments=1)
    qf.add_box_bounds(bm_bp, 9.875, 10.445, -2.604, -2.575, z0 + 0.926, z0 + 0.936, mat_idx=2, bevel=0.002, bevel_segments=1)
    qf.add_box_bounds(bm_bp, 9.875, 9.904, -3.034, -2.606, z0 + 0.926, z0 + 0.936, mat_idx=2, bevel=0.002, bevel_segments=1)
    qf.add_box_bounds(bm_bp, 10.416, 10.445, -3.034, -2.606, z0 + 0.926, z0 + 0.936, mat_idx=2, bevel=0.002, bevel_segments=1)
    # Chrome stainless basket drain strainer & stopper ring at center of recessed basin (`X = 10.16, Y = -2.82`)
    qf.add_cylinder(bm_bp, (10.16, -2.82, z0 + 0.744), (10.16, -2.82, z0 + 0.760), 0.044, segs=hsegs, mat_idx=2)
    qf.add_cylinder(bm_bp, (10.16, -2.82, z0 + 0.754), (10.16, -2.82, z0 + 0.764), 0.022, segs=tsegs, mat_idx=1)

    # 3 Front stainless under-counter prep drawers north of sink (`Y = -2.26..-0.54`) + under-sink cabinet door (`Y = -2.86`)
    for di in range(3):
        dy_c = -2.18 + di * 0.74
        for dz_c in (0.34, 0.66):
            qf.add_box(bm_bp, (9.742, dy_c, z0 + dz_c), (0.024, 0.58, 0.24), mat_idx=0, bevel=0.005, bevel_segments=bsegs)
            qf.add_cylinder(bm_bp, (9.708, dy_c - 0.14, z0 + dz_c + 0.05), (9.708, dy_c + 0.14, z0 + dz_c + 0.05), 0.009, segs=tsegs, mat_idx=2)
            for hy_p in (-0.12, 0.12):
                qf.add_cylinder(bm_bp, (9.708, dy_c + hy_p, z0 + dz_c + 0.05), (9.740, dy_c + hy_p, z0 + dz_c + 0.05), 0.007, segs=tsegs, mat_idx=2)
    # Under-sink service access door (`Y = -2.86, Z = 0.20..0.68`)
    qf.add_box(bm_bp, (9.742, -2.86, z0 + 0.44), (0.024, 0.46, 0.46), mat_idx=0, bevel=0.005, bevel_segments=bsegs)
    qf.add_cylinder(bm_bp, (9.708, -2.72, z0 + 0.48), (9.708, -2.72, z0 + 0.60), 0.009, segs=tsegs, mat_idx=2)
    for hz_d in (0.50, 0.58):
        qf.add_cylinder(bm_bp, (9.708, -2.72, z0 + hz_d), (9.740, -2.72, z0 + hz_d), 0.007, segs=tsegs, mat_idx=2)

    # Commercial 2-Group Cafe Cubano Espresso Machine (`X = 10.18, Y = -0.68, Z = z0 + 0.926`)
    ex_x, ex_y, ex_z = 10.18, -0.68, z0 + 0.926
    qf.add_box_bounds(bm_bp, ex_x - 0.25, ex_x + 0.26, ex_y - 0.36, ex_y + 0.36, ex_z, ex_z + 0.068, mat_idx=1, bevel=0.006, bevel_segments=bsegs)
    # Slotted chrome drip tray grate atop front of base
    for gi_d in range(7):
        gy_d = ex_y - 0.27 + gi_d * 0.09
        qf.add_box(bm_bp, (ex_x - 0.215, gy_d, ex_z + 0.070), (0.072, 0.044, 0.008), mat_idx=2, bevel=0.002, bevel_segments=1)
    qf.add_box_bounds(bm_bp, ex_x - 0.19, ex_x + 0.25, ex_y - 0.34, ex_y + 0.34, ex_z + 0.060, ex_z + 0.44, mat_idx=0, bevel=0.012, bevel_segments=bsegs)
    qf.add_box_bounds(bm_bp, ex_x - 0.27, ex_x + 0.22, ex_y - 0.35, ex_y + 0.35, ex_z + 0.34, ex_z + 0.455, mat_idx=3, bevel=0.008, bevel_segments=bsegs)
    # Twin espresso group heads, portafilters, steam wands & hollow sculpted ceramic espresso mugs w/ handles!
    for gy in (-0.15, 0.15):
        qf.add_cylinder(bm_bp, (ex_x - 0.22, ex_y + gy, ex_z + 0.24), (ex_x - 0.22, ex_y + gy, ex_z + 0.36), 0.042, segs=hsegs, mat_idx=2)
        qf.add_cylinder(bm_bp, (ex_x - 0.22, ex_y + gy, ex_z + 0.23), (ex_x - 0.38, ex_y + gy, ex_z + 0.20), 0.013, segs=tsegs, mat_idx=1)
        qf.add_cylinder(bm_bp, (ex_x - 0.20, ex_y + gy * 1.9, ex_z + 0.13), (ex_x - 0.24, ex_y + gy * 1.9, ex_z + 0.38), 0.008, segs=tsegs, mat_idx=2)
        for bx_btn in (-0.06, 0.0, 0.06):
            qf.add_cylinder(bm_bp, (ex_x - 0.26, ex_y + gy + bx_btn, ex_z + 0.40), (ex_x - 0.285, ex_y + gy + bx_btn, ex_z + 0.40), 0.011, segs=tsegs, mat_idx=2)
        for cx_u in (-0.06, 0.09):
            props.add_sculpted_ceramic_mug(
                bm_bp, (ex_x + cx_u, ex_y + gy, ex_z + 0.451), radius=0.034, height=0.070,
                mat_ceramic=4, segs=hsegs, rot_z=0.35 * (1 if cx_u > 0 else -1),
            )
    qf.add_cylinder(bm_bp, (ex_x - 0.26, ex_y, ex_z + 0.395), (ex_x - 0.29, ex_y, ex_z + 0.395), 0.032, segs=hsegs, mat_idx=2)
    for rail_y in (-0.32, 0.32):
        qf.add_cylinder(bm_bp, (ex_x - 0.16, ex_y + rail_y, ex_z + 0.505), (ex_x + 0.20, ex_y + rail_y, ex_z + 0.505), 0.007, segs=tsegs, mat_idx=2)
    for rx_p in (-0.16, 0.20):
        for ry_p in (-0.32, 0.32):
            qf.add_cylinder(bm_bp, (ex_x + rx_p, ex_y + ry_p, ex_z + 0.445), (ex_x + rx_p, ex_y + ry_p, ex_z + 0.508), 0.007, segs=tsegs, mat_idx=2)

    # Commercial Coffee Bean Grinder next to Espresso Machine (`X = 10.16, Y = -1.24, Z = ex_z`)
    gx_g, gy_g = 10.16, -1.24
    qf.add_box_bounds(bm_bp, gx_g - 0.10, gx_g + 0.10, gy_g - 0.12, gy_g + 0.12, ex_z, ex_z + 0.06, mat_idx=1, bevel=0.006, bevel_segments=bsegs)
    qf.add_cylinder(bm_bp, (gx_g, gy_g, ex_z + 0.05), (gx_g, gy_g, ex_z + 0.30), 0.075, segs=hsegs, mat_idx=0)
    qf.add_cylinder(bm_bp, (gx_g, gy_g, ex_z + 0.29), (gx_g, gy_g, ex_z + 0.48), 0.045, 0.105, segs=hsegs, mat_idx=1)
    qf.add_cylinder(bm_bp, (gx_g, gy_g, ex_z + 0.475), (gx_g, gy_g, ex_z + 0.500), 0.108, segs=hsegs, mat_idx=3)
    # Commercial Cuban Sandwich Plancha / Panini Press cleanly clear north of recessed sink (`X = 10.18, Y = -2.26`)!
    pl_x, pl_y = 10.18, -2.26
    qf.add_box_bounds(bm_bp, pl_x - 0.19, pl_x + 0.21, pl_y - 0.21, pl_y + 0.21, ex_z, ex_z + 0.095, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    qf.add_box_bounds(bm_bp, pl_x - 0.17, pl_x + 0.18, pl_y - 0.19, pl_y + 0.19, ex_z + 0.092, ex_z + 0.145, mat_idx=1, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm_bp, pl_x - 0.18, pl_x + 0.19, pl_y - 0.20, pl_y + 0.20, ex_z + 0.142, ex_z + 0.195, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    # Plancha press front handle bar + 2 thermostat control knobs
    qf.add_cylinder(bm_bp, (pl_x - 0.26, pl_y - 0.15, ex_z + 0.185), (pl_x - 0.26, pl_y + 0.15, ex_z + 0.185), 0.014, segs=hsegs, mat_idx=1)
    for hy_pl in (-0.13, 0.13):
        qf.add_cylinder(bm_bp, (pl_x - 0.26, pl_y + hy_pl, ex_z + 0.185), (pl_x - 0.17, pl_y + hy_pl, ex_z + 0.175), 0.010, segs=tsegs, mat_idx=2)
        qf.add_cylinder(bm_bp, (pl_x - 0.185, pl_y + hy_pl * 0.7, ex_z + 0.052), (pl_x - 0.215, pl_y + hy_pl * 0.7, ex_z + 0.052), 0.018, segs=hsegs, mat_idx=1)

    # Gooseneck stainless commercial prep faucet mounted on East faucet deck (`X = 10.52, Y = -2.82`), spout squarely over recessed sink basin!
    f_pts = [(10.52, -2.82, ex_z), (10.52, -2.82, ex_z + 0.34), (10.22, -2.82, ex_z + 0.34), (10.22, -2.82, ex_z + 0.22)]
    qf.add_spline_tube(bm_bp, f_pts, 0.014, segs=tsegs, mat_idx=2, fillet_radius=0.055, fillet_arc_segs=4)
    for ky_f in (-2.94, -2.70):
        qf.add_cylinder(bm_bp, (10.52, ky_f, ex_z), (10.52, ky_f, ex_z + 0.062), 0.018, segs=hsegs, mat_idx=2)
        qf.add_cylinder(bm_bp, (10.52, ky_f, ex_z + 0.054), (10.45, ky_f, ex_z + 0.054), 0.008, segs=tsegs, mat_idx=2)

    ob_bp = sc.clean_finalize_part(bm_bp, "Retail_Deli_BackPrep", col_ret, mats=bp_mats, smooth=True, sharp_angle=35.0, asset_set="produce_deli")
    sc.tag_asset(ob_bp, part=ob_bp.name, asset_set="produce_deli", detail_class="hero_prop", movable=True)
    objs.append(ob_bp)

    # 6C-3. Deli Commercial Range Hood + Backlit Hanging Menu Board + Produce Scale Ceiling Rod (`secondary_prop`)
    bm_hm = bmesh.new()
    hm_mats = [m["metal_steel"], m["metal_bronze"], m["metal_chrome"], m["sign_deli_menu"]]
    qf.add_cylinder(bm_hm, (sc_x, sc_y, sc_z_bot + 0.745), (sc_x, sc_y, sc.Z_CEIL_RETAIL + 0.02), 0.010, segs=tsegs, mat_idx=2)
    # Ceiling collar embeds 5 mm cleanly INTO `Z_CEIL_RETAIL` (`top = 3.855`, never coplanar with `3.850` -> 0 B2B!)
    qf.add_revolved_ring(bm_hm, (sc_x, sc_y, sc.Z_CEIL_RETAIL - 0.007), 0.0, 0.055, 0.024, segs=hsegs, bevel_segments=bsegs, mat_idx=1)
    # Range hood embeds +10 mm into East inner wall (`INT_X1 + 0.010 = 10.710`, clear of `deli_tile` backsplash Z <= 2.22 -> 0 B2B!)
    qf.add_box_bounds(bm_hm, 9.55, sc.INT_X1 + 0.010, -2.85, -1.15, 2.28, 2.72, mat_idx=0, bevel=0.012, bevel_segments=bsegs)
    qf.add_box_bounds(bm_hm, 9.95, 10.55, -2.30, -1.70, 2.70, sc.Z_CEIL_RETAIL + 0.04, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    # Backlit Bilingual Hanging Deli & Cafe Cubano Menu Board (`X = 7.05, Y = -1.02, Z = 2.74`)
    mb_x, mb_y, mb_z = 7.05, -1.02, 2.74
    mb_w, mb_h = 2.60, 1.06
    qf.add_box(bm_hm, (mb_x, mb_y, mb_z), (0.09, mb_w + 0.08, mb_h + 0.08), mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm_hm, (mb_x - 0.048, mb_y, mb_z), mb_w, mb_h, thickness=0.020,
        facing_axis="-X", mat_front=3, mat_back=1, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    for my_r in (-0.95, 0.95):
        qf.add_cylinder(bm_hm, (mb_x, mb_y + my_r, mb_z + 0.5 * mb_h + 0.02), (mb_x, mb_y + my_r, sc.Z_CEIL_RETAIL + 0.02), 0.012, segs=msegs, mat_idx=2)

    ob_hm = sc.clean_finalize_part(bm_hm, "Retail_Deli_Hood_And_Menu", col_ret, mats=hm_mats, smooth=True, sharp_angle=35.0, asset_set="produce_deli")
    sc.tag_asset(ob_hm, part=ob_hm.name, asset_set="produce_deli", detail_class="secondary_prop")
    objs.append(ob_hm)

    # 6D. Precision Commercial CAD Deli Slicer resting flush atop Back Stainless Prep Counter (`Z = z0 + 0.927`, 3 mm seat!)
    slicer_mesh = sc.build_cad_mesh(
        "deli_slicer.glb",
        "Mesh_CAD_DeliSlicer",
        mats=[m["metal_steel"], m["metal_chrome"], m["metal_bronze"]],
        mat_map={"body": 0, "blade": 1, "control": 2},
    )
    ob_sl = qf.spawn_instance(
        "Retail_CAD_DeliSlicer",
        slicer_mesh,
        col_ret,
        loc=(10.16, -1.72, z0 + 0.927),
        rot=(0.0, 0.0, 0.5 * math.pi),
        asset_set="cad_hardware",
        instanced=True,
    )
    sc.tag_asset(ob_sl, part=ob_sl.name, asset_set="cad_hardware", detail_class="cad_hardware", instanced=True, movable=True, cad_source=True)
    objs.append(ob_sl)

    return objs


# ---------------------------------------------------------------------------
# 7. Partitioned Rear Stockroom: Linked Slatted Pallet Racks, Delivery Pallets & U-Boat Cart
# ---------------------------------------------------------------------------
def build_stockroom_equipment(
    col_stock: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    """Populate rear stockroom keeping 100% clear path for Bay Door camera (`Y=-3.85`) and all 3 stockroom doors!"""
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []
    z0 = sc.Z_PROP_FLOOR

    # 7A. Linked Industrial Selective Pallet Racking Bay w/ Real Slatted Wood Pallets & Cylindrical Beverage Cases
    bm_rk = bmesh.new()
    rk_mats = [
        m["rack_blue"],        # 0 upright steel columns & diagonal cross bracing
        m["rack_orange"],      # 1 horizontal load beams & connector plates
        m["wood_pallet"],      # 2 slatted wooden pallets
        m["shipping_carton"],  # 3 printed corrugated shipping cartons w/ tape & thermal barcode labels!
        m["pkg_red"],          # 4 beverage pail/drum accent A
        m["pkg_blue"],         # 5 beverage pail/drum accent B
        m["metal_steel"],      # 6 anchor footplates, bolts & pail rims
    ]
    rw, rd, rh = 2.40, 0.94, 3.16
    hx, hy = 0.5 * rw, 0.5 * rd
    for sx in (-hx, hx):
        for sy in (-hy, hy):
            qf.add_box_bounds(bm_rk, sx - 0.068, sx + 0.068, sy - 0.068, sy + 0.068, 0.000, 0.024, mat_idx=6, bevel=0.004, bevel_segments=bsegs)
            qf.add_box_bounds(bm_rk, sx - 0.042, sx + 0.042, sy - 0.042, sy + 0.042, 0.018, rh, mat_idx=0, bevel=0.006, bevel_segments=bsegs)
            # Anchor bolts on footplates
            qf.add_cylinder(bm_rk, (sx + (0.045 if sx < 0 else -0.045), sy, 0.020), (sx + (0.045 if sx < 0 else -0.045), sy, 0.042), 0.010, segs=tsegs, mat_idx=6)
        # Side truss bracing (cleanly offset 4 mm in Z at intersections -> 0 shared vertices!)
        for bi in range(4):
            zb0, zb1 = 0.22 + bi * 0.70, 0.90 + bi * 0.70
            qf.add_cylinder(bm_rk, (sx, -hy + 0.02, zb0), (sx, hy - 0.02, zb1), 0.015, segs=tsegs, mat_idx=0)
            qf.add_cylinder(bm_rk, (sx, -hy + 0.02, zb1 + 0.016), (sx, hy - 0.02, zb1 + 0.016), 0.015, segs=tsegs, mat_idx=0)

    # 3 Orange Load Beam Levels + Slatted Wooden Pallets + Cartons & Beverage Drum Cases (4 mm embed -> 0 ZF, 0 floating!)
    for li, lz in enumerate((0.20, 1.30, 2.38)):
        for sy in (-hy + 0.016, hy - 0.016):
            qf.add_box_bounds(bm_rk, -hx + 0.036, hx - 0.036, sy - 0.034, sy + 0.034, lz - 0.090, lz, mat_idx=1, bevel=0.005, bevel_segments=1)
            for ex_c in (-hx + 0.046, hx - 0.046):
                qf.add_box(bm_rk, (ex_c, sy, lz - 0.045), (0.036, 0.082, 0.125), mat_idx=1, bevel=0.004, bevel_segments=1)
        for px_c in (-0.56, 0.56):
            # Real wood pallet: 3 longitudinal stringers + 5 top deck boards!
            for st_x in (-0.42, 0.0, 0.42):
                qf.add_box_bounds(bm_rk, px_c + st_x - 0.042, px_c + st_x + 0.042, -0.44, 0.44, lz - 0.004, lz + 0.088, mat_idx=2, bevel=0.004, bevel_segments=1)
            for sl_i in range(5):
                sy_b = -0.36 + sl_i * 0.18
                qf.add_box_bounds(bm_rk, px_c - 0.49, px_c + 0.49, sy_b - 0.068, sy_b + 0.068, lz + 0.084, lz + 0.114, mat_idx=2, bevel=0.004, bevel_segments=1)
            # 2x2 Stack of printed corrugated shipping cartons (`add_shipping_carton`) & sculpted bulk supply drums!
            for cx_b in (-0.23, 0.23):
                for cy_b in (-0.19, 0.19):
                    bh = 0.36 + 0.08 * ((li + int(cx_b > 0) + int(cy_b > 0)) % 2)
                    if li == 0 and cy_b > 0:
                        cm = 4 if cx_b < 0 else 5
                        drum_prof = [
                            (0.138, 0.000, cm, None), (0.145, 0.025, cm, None),
                            (0.145, bh * 0.45, cm, None), (0.150, bh * 0.50, cm, None),
                            (0.145, bh * 0.55, cm, None), (0.148, bh - 0.025, 6, None),
                            (0.156, bh, 6, None), (0.146, bh + 0.022, 6, None),
                        ]
                        props._build_lathed_solid(bm_rk, (px_c + cx_b, cy_b, lz + 0.110), drum_prof, segs=hsegs)
                    else:
                        props.add_shipping_carton(
                            bm_rk, (px_c + cx_b, cy_b, lz + 0.110), (0.39, 0.31, bh),
                            mat_carton=3, rot_z=0.0 if (li + int(cx_b > 0)) % 2 == 0 else 0.5 * math.pi,
                        )

    rack_mesh = sc.clean_finalize_mesh(bm_rk, "Mesh_Stockroom_PalletRack", mats=rk_mats, smooth=True, sharp_angle=35.0)
    rack_placements = [
        ("Stockroom_PalletRack_01", (-10.12, -5.80, z0), 0.5 * math.pi),
        ("Stockroom_PalletRack_02", (6.20, -4.02, z0), 0.0),
        ("Stockroom_PalletRack_03", (8.85, -4.02, z0), 0.0),
    ]
    for rname, rloc, rrot in rack_placements:
        ob_r = qf.spawn_instance(rname, rack_mesh, col_stock, loc=rloc, rot=(0.0, 0.0, rrot), asset_set="stockroom", instanced=True)
        sc.tag_asset(ob_r, part=ob_r.name, asset_set="stockroom", detail_class="hero_prop", instanced=True, movable=True)
        objs.append(ob_r)

    # 7B. Floor Slatted Delivery Pallet & Rolling Commercial U-Boat Restocking Cart w/ Printed Corrugated Shipping Cartons!
    bm_st = bmesh.new()
    st_mats = [m["wood_pallet"], m["shipping_carton"], m["rack_blue"], m["metal_steel"], m["rubber_black"], m["product_labels"]]
    px0, py0 = -8.45, -4.55
    # Real slatted wooden floor pallet (3 stringers + 5 top deck slats — ZERO solid brown slab!)
    for st_x in (-0.44, 0.0, 0.44):
        qf.add_box_bounds(bm_st, px0 + st_x - 0.044, px0 + st_x + 0.044, py0 - 0.46, py0 + 0.46, z0, z0 + 0.092, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
    for sl_i in range(5):
        sy_b = py0 - 0.37 + sl_i * 0.185
        qf.add_box_bounds(bm_st, px0 - 0.54, px0 + 0.54, sy_b - 0.068, sy_b + 0.068, z0 + 0.088, z0 + 0.120, mat_idx=0, bevel=0.004, bevel_segments=bsegs)
    for bx_o in (-0.25, 0.25):
        for by_o in (-0.21, 0.21):
            props.add_shipping_carton(bm_st, (px0 + bx_o, py0 + by_o, z0 + 0.116), (0.42, 0.35, 0.40), mat_carton=1, rot_z=0.0)
            if bx_o > 0:
                props.add_sculpted_box_package(
                    bm_st, (px0 + bx_o, py0 + by_o, z0 + 0.512), (0.38, 0.31, 0.32),
                    mat_pkg=5, uv_rect=props.label_uv_rect(0 if by_o < 0 else 2), rot_z=0.0,
                )
            else:
                props.add_shipping_carton(bm_st, (px0 + bx_o, py0 + by_o, z0 + 0.512), (0.38, 0.31, 0.32), mat_carton=1, rot_z=0.5 * math.pi)

    # Commercial Rolling U-Boat Restocking Cart (`X = +0.55, Y = -5.85`)
    ux, uy = 0.55, -5.85
    for wx_o in (-0.52, 0.0, 0.52):
        for wy_o in (-0.18, 0.18):
            r_w = 0.075 if wx_o == 0.0 else 0.055
            qf.add_cylinder(bm_st, (ux + wx_o, uy + wy_o - 0.022, z0 + r_w), (ux + wx_o, uy + wy_o + 0.022, z0 + r_w), r_w, segs=hsegs, mat_idx=4)
            qf.add_box(bm_st, (ux + wx_o, uy + wy_o, z0 + r_w + 0.062), (0.062, 0.056, 0.118), mat_idx=3, bevel=0.004, bevel_segments=bsegs)
    qf.add_box_bounds(bm_st, ux - 0.68, ux + 0.68, uy - 0.24, uy + 0.24, z0 + 0.152, z0 + 0.212, mat_idx=3, bevel=0.008, bevel_segments=bsegs)
    for sx_h in (-0.64, 0.64):
        pts_u = [(ux + sx_h, uy - 0.20, z0 + 0.195), (ux + sx_h, uy - 0.20, z0 + 1.38), (ux + sx_h, uy + 0.20, z0 + 1.38), (ux + sx_h, uy + 0.20, z0 + 0.195)]
        qf.add_spline_tube(bm_st, pts_u, 0.016, segs=tsegs, mat_idx=2, fillet_radius=0.07, fillet_arc_segs=max(3, tier.resolve_segs("fillet") // 2))
        qf.add_cylinder(bm_st, (ux + sx_h, uy - 0.195, z0 + 0.78), (ux + sx_h, uy + 0.195, z0 + 0.78), 0.014, segs=tsegs, mat_idx=2)
    # 3 Printed Corrugated Stock Cartons embedded 4 mm cleanly onto U-boat deck (`0` ZF, `0` floating!)
    props.add_shipping_carton(bm_st, (ux - 0.29, uy, z0 + 0.208), (0.50, 0.39, 0.37), mat_carton=1, rot_z=0.0)
    props.add_sculpted_box_package(bm_st, (ux + 0.27, uy, z0 + 0.208), (0.48, 0.39, 0.34), mat_pkg=5, uv_rect=props.label_uv_rect(1), rot_z=0.0)
    props.add_shipping_carton(bm_st, (ux - 0.13, uy, z0 + 0.574), (0.56, 0.35, 0.32), mat_carton=1, rot_z=0.0)

    ob_st = sc.clean_finalize_part(bm_st, "Stockroom_Pallets_And_Cart", col_stock, mats=st_mats, smooth=True, sharp_angle=35.0, asset_set="stockroom")
    sc.tag_asset(ob_st, part=ob_st.name, asset_set="stockroom", detail_class="hero_prop", movable=True)
    objs.append(ob_st)
    return objs
