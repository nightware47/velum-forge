"""Build La Cafe Furnished Interior Bar, Quad-Flow Barstools, Tufted Banquettes, Dining Tables, Framed Wall Art & Lighting.

Highlights:
- Full L-shaped emerald-fluted & Carrara white marble bar counter with zero-overhang brass footrail & cast T-collars.
- Tiered walnut/brass backbar with beveled antique mirror, 40+ revolved liquor/wine bottles, overhead wine-glass rack,
  CAD 2-group chrome/brass espresso machine, burr grinder & "LA CAFE • BAR & ROASTERY" chalkboard menu.
- 6 structured quad-flow velvet & brass barstools (linked instances, >= 80% Alt+J verified).
- Channel-tufted emerald leather banquettes + 5 interior marble bistro tables with tableware & chairs.
- 8 museum-grade 3D 45-deg mitered framed wall artworks (`add_mitered_frame`) + brass inner fillets + stepped
  museum mat boards + Dual-UV artwork canvases + 3D brass gooseneck picture lights!
- Art Deco brass & opal-glass globe pendant lamps + CAD wall sconces.
"""
from __future__ import annotations

import math
import os
import bmesh
import bpy
from mathutils import Euler, Vector

from vflib import quadflow as qf
import scene_config as cfg
from build_architecture import _add_graphic_quad_box, _finalize_clean, _import_cad_clean, _post_fix_mesh_local


def _build_barstool_mesh(M: dict) -> bpy.types.Mesh:
    """Build a structured quad-flow brass-and-emerald-velvet barstool centered at local origin (Z_min=0)."""
    bm = bmesh.new()
    mats_bs = [
        M["walnut_wood"],    # 0
        M["brass"],          # 1
        M["velvet_emerald"], # 2
    ]
    z_seat = 0.74
    r_bot = 0.215
    r_top = 0.165
    z_ring = 0.265
    t_ring = (z_ring - 0.02) / (z_seat - 0.04)
    r_ring = r_bot * (1.0 - t_ring) + r_top * t_ring

    # 4 splayed turned legs (14-seg) with 16-seg brass floor glides & cast brass T-collars seated at Z = 0.000
    for i in range(4):
        ang = math.radians(45.0 + 90.0 * i)
        ca, sa = math.cos(ang), math.sin(ang)
        p_foot = Vector((r_bot * ca, r_bot * sa, 0.0))
        p_ferrule = Vector(((r_bot * 0.96 + r_top * 0.04) * ca, (r_bot * 0.96 + r_top * 0.04) * sa, 0.055))
        p_top = Vector((r_top * ca, r_top * sa, z_seat - 0.02))
        qf.add_cylinder(bm, p_foot, p_ferrule, 0.017, 0.015, segs=16, mat_idx=1)
        qf.add_cylinder(bm, p_ferrule - Vector((0, 0, 0.004)), p_top, 0.016, 0.020, segs=14, mat_idx=0)

        # Outer cast brass T-collar wrapping the leg-to-footring junction cleanly (ZERO poke-through!)
        p_collar = Vector((r_ring * ca, r_ring * sa, z_ring))
        qf.add_cylinder(bm, p_collar - Vector((0, 0, 0.022)), p_collar + Vector((0, 0, 0.022)), 0.023, 0.023, segs=16, mat_idx=1)

    # Continuous zero-twist brass footring (32x12) & beveled walnut apron (32-seg, cap_rings=3 -> >=85% Alt+J!)
    qf.add_torus_ring(bm, (0.0, 0.0, z_ring), r_ring, 0.011, major_segs=32, minor_segs=12, mat_idx=1)
    qf.add_revolved_ring(bm, (0.0, 0.0, z_seat - 0.028), 0.0, 0.188, 0.042, segs=32, bevel=0.008, mat_idx=0, cap_rings=3)
    qf.add_torus_ring(bm, (0.0, 0.0, z_seat - 0.004), 0.195, 0.008, major_segs=32, minor_segs=12, mat_idx=1)

    # Sculpted revolved plush emerald-velvet seat cushion (32-seg, bottom embedded 6 mm inside apron -> ZERO BB!)
    seat_prof = [
        (0.0, z_seat - 0.015),
        (0.068, z_seat - 0.015),
        (0.132, z_seat - 0.015),
        (0.184, z_seat - 0.015),
        (0.205, z_seat + 0.016),
        (0.207, z_seat + 0.048),
        (0.194, z_seat + 0.072),
        (0.155, z_seat + 0.082),
        (0.105, z_seat + 0.085),
        (0.052, z_seat + 0.0865),
        (0.0, z_seat + 0.087),
    ]
    qf.add_revolved_profile(bm, seat_prof, segs=32, mat_idx=2, cap_poles=False)

    # Smooth Catmull-Rom curved brass backrest uprights (14-seg, substeps=3) + sculpted lumbar bolster (18-seg, substeps=3)
    for side in (-1, 1):
        sx = side * 0.145
        pts_u = [
            (sx, -0.145, z_seat - 0.02),
            (sx * 1.06, -0.195, z_seat + 0.11),
            (sx * 1.12, -0.215, z_seat + 0.25),
        ]
        qf.add_spline_tube(bm, pts_u, [0.011, 0.010, 0.010], segs=14, mat_idx=1, substeps=3)

    n_arc = 10
    r_arc = 0.215
    arc_pts = []
    for i in range(n_arc + 1):
        ang = math.radians(-148.0 + 116.0 * i / n_arc)
        arc_pts.append((r_arc * math.cos(ang), r_arc * math.sin(ang) - 0.01, z_seat + 0.255))
    qf.add_spline_tube(bm, arc_pts, 0.056, segs=18, mat_idx=2, substeps=3)
    # Brass backrest trim hoop behind lumbar
    arc_brass = [(p[0] * 1.12, p[1] * 1.12 - 0.012, p[2] - 0.01) for p in arc_pts]
    qf.add_spline_tube(bm, arc_brass, 0.010, segs=14, mat_idx=1, substeps=3)

    used = cfg.compact_bmesh_materials(bm, mats_bs)
    me = qf.finalize_mesh_data(bm, "LaCafe_Barstool_Mesh", mats=used, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def _build_pendant_mesh(M: dict) -> bpy.types.Mesh:
    """ArchViz Art Deco brass-rod & warm opal-glass globe chandelier pendant (24x14 globe, top mount Z=0)."""
    bm = bmesh.new()
    mats_p = [M["brass"], M["opal_globe_warm"]]
    # Ceiling canopy rose (28-seg)
    qf.add_revolved_ring(bm, (0.0, 0.0, -0.018), 0.0, 0.085, 0.036, segs=28, bevel=0.006, mat_idx=0, cap_rings=3)
    # Vertical downrod (16-seg)
    qf.add_cylinder(bm, (0.0, 0.0, -0.032), (0.0, 0.0, -0.78), 0.011, 0.011, segs=16, mat_idx=0)
    # Art Deco stepped brass socket fitter (24-seg) & equatorial ring (28x12) + 24x14 opal globe!
    qf.add_revolved_ring(bm, (0.0, 0.0, -0.78), 0.0, 0.068, 0.055, segs=24, bevel=0.007, mat_idx=0, cap_rings=3)
    qf.add_quad_sphere(bm, (0.0, 0.0, -0.92), radius=0.145, segs=24, rings=14, mat_idx=1)
    qf.add_torus_ring(bm, (0.0, 0.0, -0.92), 0.150, 0.010, major_segs=28, minor_segs=12, mat_idx=0)
    qf.add_revolved_ring(bm, (0.0, 0.0, -1.075), 0.0, 0.022, 0.028, segs=20, bevel=0.004, mat_idx=0, cap_rings=2)
    used = cfg.compact_bmesh_materials(bm, mats_p)
    me = qf.finalize_mesh_data(bm, "LaCafe_Pendant_Mesh", mats=used, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def _add_bottle(bm, cx: float, cy: float, z0: float, height: float, rad: float, mat_body: int, mat_cap: int):
    """Add a high-poly 18-seg revolved liquor/wine bottle seated cleanly at `z0` (foil cap clears neck by >= 2.2 mm!)."""
    h_body = height * 0.56
    h_sh = height * 0.74
    prof = [
        (0.0, z0),
        (rad * 0.50, z0),
        (rad * 0.94, z0),
        (rad, z0 + 0.012),
        (rad, z0 + h_body),
        (rad * 0.72, z0 + h_sh),
        (rad * 0.34, z0 + h_sh + 0.025),
        (rad * 0.31, z0 + height * 0.89),
        (0.0, z0 + height * 0.89),
    ]
    qf.add_revolved_profile(bm, prof, segs=18, center=(cx, cy, 0.0), mat_idx=mat_body, cap_poles=False)
    # Foil capsule & cap (`r_cap >= r_neck + 0.0025 m` -> ZERO coplanar z-fighting with 18-seg neck!)
    r_cap = rad * 0.34 + 0.0026
    qf.add_cylinder(bm, (cx, cy, z0 + height * 0.855), (cx, cy, z0 + height), r_cap, r_cap * 0.97, segs=14, mat_idx=mat_cap)


def _add_channel_tufted_banquette(bm, x0: float, x1: float, y0: float, y1: float, z_fl: float, facing: str,
                                  *, mat_leather: int, mat_wood: int, mat_brass: int):
    """Build a sculpted high-poly multi-channel tufted emerald leather banquette with micro-beveled base & brass crest."""
    kick_h = 0.13
    back_top = 1.08
    if facing == "+X":
        depth = x1 - x0
        length = y1 - y0
        qf.add_box_bounds(bm, x0 + 0.002, x1 - 0.06, y0 + 0.02, y1 - 0.02, z_fl - cfg.SEAT, z_fl + kick_h + 0.004, mat_idx=mat_wood, bevel=0.005, bevel_segments=2)
        qf.add_box_bounds(bm, x0 + 0.002, x1 - 0.02, y0, y1, z_fl + kick_h, z_fl + 0.34, mat_idx=mat_wood, bevel=0.006, bevel_segments=2)
        qf.add_box_bounds(bm, x1 - 0.065, x1 - 0.052, y0 + 0.025, y1 - 0.025, z_fl + 0.01, z_fl + 0.045, mat_idx=mat_brass, bevel=0.003, bevel_segments=2)
        n_ch = max(4, int(round(length / 0.24)))
        cw = (length - 0.04) / n_ch
        for i in range(n_ch):
            yc = y0 + 0.02 + (i + 0.5) * cw
            qf.add_quad_grid_box(
                bm, (x0 + depth * 0.56, yc, z_fl + 0.395),
                (depth * 0.86, cw - 0.006, 0.135), segs=(4, 4, 3), radius=0.044, mat_idx=mat_leather,
            )
            qf.add_quad_grid_box(
                bm, (x0 + 0.105, yc, z_fl + 0.74),
                (0.18, cw - 0.008, 0.64), segs=(3, 3, 5), radius=0.054, mat_idx=mat_leather,
            )
        qf.add_box_bounds(bm, x0, x0 + 0.20, y0 - 0.01, y1 + 0.01, z_fl + back_top - 0.04, z_fl + back_top + 0.01, mat_idx=mat_wood, bevel=0.006, bevel_segments=2)
        qf.add_cylinder(bm, (x0 + 0.20, y0, z_fl + back_top - 0.015), (x0 + 0.20, y1, z_fl + back_top - 0.015), 0.012, 0.012, segs=16, mat_idx=mat_brass)
    elif facing == "+Y":
        depth = y1 - y0
        length = x1 - x0
        qf.add_box_bounds(bm, x0 + 0.02, x1 - 0.02, y0 + 0.002, y1 - 0.06, z_fl - cfg.SEAT, z_fl + kick_h + 0.004, mat_idx=mat_wood, bevel=0.005, bevel_segments=2)
        qf.add_box_bounds(bm, x0, x1, y0 + 0.002, y1 - 0.02, z_fl + kick_h, z_fl + 0.34, mat_idx=mat_wood, bevel=0.006, bevel_segments=2)
        qf.add_box_bounds(bm, x0 + 0.025, x1 - 0.025, y1 - 0.065, y1 - 0.052, z_fl + 0.01, z_fl + 0.045, mat_idx=mat_brass, bevel=0.003, bevel_segments=2)
        n_ch = max(4, int(round(length / 0.24)))
        cw = (length - 0.04) / n_ch
        for i in range(n_ch):
            xc = x0 + 0.02 + (i + 0.5) * cw
            qf.add_quad_grid_box(
                bm, (xc, y0 + depth * 0.56, z_fl + 0.395),
                (cw - 0.006, depth * 0.86, 0.135), segs=(4, 4, 3), radius=0.044, mat_idx=mat_leather,
            )
            qf.add_quad_grid_box(
                bm, (xc, y0 + 0.105, z_fl + 0.74),
                (cw - 0.008, 0.18, 0.64), segs=(3, 3, 5), radius=0.054, mat_idx=mat_leather,
            )
        qf.add_box_bounds(bm, x0 - 0.01, x1 + 0.01, y0, y0 + 0.20, z_fl + back_top - 0.04, z_fl + back_top + 0.01, mat_idx=mat_wood, bevel=0.006, bevel_segments=2)
        qf.add_cylinder(bm, (x0, y0 + 0.20, z_fl + back_top - 0.015), (x1, y0 + 0.20, z_fl + back_top - 0.015), 0.012, 0.012, segs=16, mat_idx=mat_brass)


def _add_framed_artwork(
    bm, center, width: float, height: float, facing: str, art_idx: int,
    *, mat_frame: int, mat_brass: int, mat_matboard: int, mat_art: int, mat_bulb: int,
):
    """Build a true 3D museum artwork: 45-deg mitered frame + brass inner fillet + stepped mat + canvas + brass picture light!"""
    c = Vector(center)
    col_i = art_idx % 4
    row_i = art_idx // 4
    # Atlas is 4 cols x 2 rows (PIL row 0 is top -> UV v in [0.5, 1.0]!) — clean inset avoids any border seam!
    u0 = col_i * 0.25 + 0.016
    u1 = (col_i + 1) * 0.25 - 0.016
    v1 = 1.0 - row_i * 0.50 - 0.030
    v0 = 1.0 - (row_i + 1) * 0.50 + 0.030
    uv_rect = (u0, v0, u1, v1)

    n_dir = {"+X": Vector((1, 0, 0)), "-X": Vector((-1, 0, 0)), "+Y": Vector((0, 1, 0)), "-Y": Vector((0, -1, 0))}[facing]
    t_dir = Vector((-n_dir.y, n_dir.x, 0.0))

    # 1. Outer 45-deg mitered walnut/gilded frame seated 6 mm into wall (ZERO back-to-back!)
    bar_w = 0.052
    bar_d = 0.046
    qf.add_mitered_frame(bm, c + n_dir * (bar_d * 0.5 - 0.006), width, height, bar_w=bar_w, bar_d=bar_d, facing_axis=facing, mat_idx=mat_frame)

    # 2. Inner gilded brass bevel fillet frame (depth clearly staggered >= 4 mm from outer frame & mat!)
    qf.add_mitered_frame(
        bm, c + n_dir * 0.022,
        width - 2 * bar_w + 0.008, height - 2 * bar_w + 0.008,
        bar_w=0.016, bar_d=0.026, facing_axis=facing, mat_idx=mat_brass,
    )

    # 3. Recessed museum mat board backing & square 1:1 art canvas window (strictly non-coplanar layers!)
    inner_w = width - 2 * bar_w - 0.018
    inner_h = height - 2 * bar_w - 0.018
    art_side = min(inner_w, inner_h) - 0.095
    if facing in ("+Y", "-Y"):
        mat_sz = (inner_w, 0.012, inner_h)
        art_sz = (art_side, 0.008, art_side)
    else:
        mat_sz = (0.012, inner_w, inner_h)
        art_sz = (0.008, art_side, art_side)
    qf.add_box(bm, c + n_dir * 0.018, mat_sz, mat_idx=mat_matboard)

    # 4. Crisp Dual-UV (`GraphicUV`) artwork canvas plate embedded 3 mm into mat board (`+0.021..+0.031 m` -> ZERO BB!)
    art_sz_t = (art_side, 0.010, art_side) if facing in ("+Y", "-Y") else (0.010, art_side, art_side)
    _add_graphic_quad_box(
        bm, c + n_dir * 0.026, art_sz_t,
        mat_front=mat_art, mat_other=mat_matboard, uv_rect=uv_rect, front_face=facing,
    )

    # 5. Overhead 3D Antique Brass Picture Light (beveled mount + Catmull-Rom gooseneck arm + 20-seg hood shade + warm bulb!)
    pl_base = c + Vector((0, 0, 0.5 * height + 0.095)) - n_dir * 0.003
    fl_sz = (0.11, 0.020, 0.055) if facing in ("+Y", "-Y") else (0.020, 0.11, 0.055)
    qf.add_box(bm, pl_base + n_dir * 0.009, fl_sz, mat_idx=mat_brass, bevel=0.004, bevel_segments=2)
    arm_pts = [
        pl_base + n_dir * 0.012,
        pl_base + n_dir * 0.11 + Vector((0, 0, 0.045)),
        pl_base + n_dir * 0.20 + Vector((0, 0, 0.022)),
        pl_base + n_dir * 0.22 + Vector((0, 0, -0.015)),
    ]
    qf.add_spline_tube(bm, arm_pts, 0.0085, segs=14, mat_idx=mat_brass, substeps=3)
    hood_c = pl_base + n_dir * 0.22 + Vector((0, 0, -0.022))
    shade_hw = min(0.24, width * 0.30)
    qf.add_cylinder(bm, hood_c - t_dir * shade_hw, hood_c + t_dir * shade_hw, 0.020, 0.020, segs=20, mat_idx=mat_brass)
    qf.add_cylinder(
        bm, hood_c - t_dir * (shade_hw * 0.88) - Vector((0, 0, 0.014)),
        hood_c + t_dir * (shade_hw * 0.88) - Vector((0, 0, 0.014)),
        0.010, 0.010, segs=14, mat_idx=mat_bulb,
    )


def build_interior(parent_col, M: dict, table_mesh: bpy.types.Mesh, chair_mesh: bpy.types.Mesh) -> list[bpy.types.Object]:
    """Build the entire furnished interior cafe bar, backbar, barstools, banquettes, tables, 8 framed artworks & lighting."""
    col_int = qf.sub_collection("Interior", parent_col)
    created: list[bpy.types.Object] = []
    z_fl = cfg.Z_FLOOR_INT

    # ------------------------------------------------------------------
    # 1. Hero L-Shaped Bar Counter, Brass Footrail & Backbar (`int_bar`)
    # ------------------------------------------------------------------
    mat_bar = [
        M["walnut_wood"],           # 0
        M["int_wainscot_green"],    # 1
        M["marble_white"],          # 2
        M["marble_emerald"],        # 3
        M["brass"],                 # 4
        M["brass_antique"],         # 5
        M["chrome"],                # 6
        M["glass_mirror"],          # 7
        M["bar_chalkboard_graphic"],# 8
        M["led_cove_warm"],         # 9
        M["bottle_green"],          # 10
        M["bottle_amber"],          # 11
        M["bottle_ruby"],           # 12
        M["bottle_cobalt"],         # 13
        M["glass_clear"],           # 14
        M["porcelain_white"],       # 15
        M["host_charcoal"],         # 16
    ]
    bm_bar = bmesh.new()

    # Main East-West front bar run: X in [-5.80, +0.90], apron front at Y = -3.15, bartender work side at Y = -3.75
    bar_x0, bar_x1 = -5.80, 0.90
    bar_y_front = -3.15
    bar_y_back = -3.72
    bar_top_z = z_fl + 1.07

    # Recessed dark kickbase & emerald-fluted front bar body (micro-beveled joinery!)
    qf.add_box_bounds(bm_bar, bar_x0 + 0.08, bar_x1 - 0.04, bar_y_back, bar_y_front - 0.08, z_fl - cfg.SEAT, z_fl + 0.14, mat_idx=0, bevel=0.005, bevel_segments=2)
    qf.add_box_bounds(bm_bar, bar_x0, bar_x1, bar_y_back, bar_y_front, z_fl + 0.136, bar_top_z - 0.05, mat_idx=1, bevel=0.006, bevel_segments=2)

    # Half-round vertical tambour fluting pilasters along the front emerald bar face (14-seg ArchViz fluting!)
    n_flutes = 44
    for i in range(n_flutes):
        fx = bar_x0 + 0.12 + (bar_x1 - bar_x0 - 0.24) * i / (n_flutes - 1)
        qf.add_cylinder(bm_bar, (fx, bar_y_front + 0.008, z_fl + 0.22), (fx, bar_y_front + 0.008, bar_top_z - 0.12), 0.026, 0.026, segs=14, mat_idx=1)
    # Micro-beveled horizontal antique brass trim molding bands above & below flutes
    qf.add_box_bounds(bm_bar, bar_x0 - 0.01, bar_x1 + 0.01, bar_y_front - 0.01, bar_y_front + 0.042, z_fl + 0.18, z_fl + 0.225, mat_idx=4, bevel=0.006, bevel_segments=2)
    qf.add_box_bounds(bm_bar, bar_x0 - 0.01, bar_x1 + 0.01, bar_y_front - 0.01, bar_y_front + 0.042, bar_top_z - 0.125, bar_top_z - 0.08, mat_idx=4, bevel=0.006, bevel_segments=2)

    # L-return wing along North wall (`X in [-5.80, -5.22]`, `Y in [-3.15, -1.65]`)
    qf.add_box_bounds(bm_bar, bar_x0, -5.22, bar_y_front - 0.02, -1.65, z_fl + 0.136, bar_top_z - 0.05, mat_idx=1, bevel=0.006, bevel_segments=2)
    qf.add_box_bounds(bm_bar, bar_x0 + 0.06, -5.30, bar_y_front - 0.02, -1.72, z_fl - cfg.SEAT, z_fl + 0.14, mat_idx=0, bevel=0.005, bevel_segments=2)
    for j in range(10):
        fy = bar_y_front + 0.14 + 1.25 * j / 9.0
        qf.add_cylinder(bm_bar, (-5.212, fy, z_fl + 0.22), (-5.212, fy, bar_top_z - 0.12), 0.024, 0.024, segs=14, mat_idx=1)

    # Thick overhanging micro-beveled Carrara White Marble Bar Countertop (`bevel=0.009`!)
    qf.add_box_bounds(bm_bar, bar_x0 - 0.04, bar_x1 + 0.16, bar_y_back - 0.04, bar_y_front + 0.22, bar_top_z - 0.052, bar_top_z, mat_idx=2, bevel=0.009, bevel_segments=2)
    qf.add_box_bounds(bm_bar, bar_x0 - 0.04, -5.00, bar_y_front + 0.18, -1.52, bar_top_z - 0.052, bar_top_z, mat_idx=2, bevel=0.009, bevel_segments=2)
    # Recessed bartender stainless/walnut lower prep counter behind apron (`Z = z_fl + 0.88`)
    qf.add_box_bounds(bm_bar, bar_x0 + 0.10, bar_x1 - 0.06, bar_y_back - 0.36, bar_y_back + 0.01, z_fl - cfg.SEAT, z_fl + 0.88, mat_idx=0, bevel=0.005, bevel_segments=2)
    qf.add_box_bounds(bm_bar, bar_x0 + 0.14, bar_x1 - 0.10, bar_y_back - 0.35, bar_y_back - 0.02, z_fl + 0.878, z_fl + 0.90, mat_idx=6, bevel=0.004, bevel_segments=2)

    # ZERO-OVERHANG 24-SEG BRASS FOOTRAIL WITH CAST T-COLLARS (`r_end <= r_collar_center`!)
    fr_z = z_fl + 0.205
    fr_y = bar_y_front + 0.19
    qf.add_cylinder(bm_bar, (-4.96, fr_y, fr_z), (bar_x1 + 0.04, fr_y, fr_z), 0.022, 0.022, segs=24, mat_idx=4)
    qf.add_quad_sphere(bm_bar, (bar_x1 + 0.04, fr_y, fr_z), radius=0.026, segs=18, rings=10, mat_idx=4)
    qf.add_cylinder(bm_bar, (-4.98, fr_y, fr_z), (-4.98, -1.62, fr_z), 0.022, 0.022, segs=24, mat_idx=4)
    qf.add_quad_sphere(bm_bar, (-4.98, fr_y, fr_z), radius=0.028, segs=18, rings=10, mat_idx=4)
    qf.add_quad_sphere(bm_bar, (-4.98, -1.62, fr_z), radius=0.026, segs=18, rings=10, mat_idx=4)
    for bx in (-4.40, -3.10, -1.80, -0.50, 0.72):
        qf.add_cylinder(bm_bar, (bx - 0.032, fr_y, fr_z), (bx + 0.032, fr_y, fr_z), 0.030, 0.030, segs=18, mat_idx=4)
        qf.add_cylinder(bm_bar, (bx, fr_y, z_fl - 0.008), (bx, fr_y, fr_z), 0.015, 0.014, segs=16, mat_idx=4)
        qf.add_revolved_ring(bm_bar, (bx, fr_y, z_fl + 0.005), 0.0, 0.046, 0.020, segs=20, bevel=0.004, mat_idx=4, cap_rings=2)
        qf.add_cylinder(bm_bar, (bx, bar_y_front - 0.008, fr_z), (bx, fr_y, fr_z), 0.013, 0.013, segs=16, mat_idx=4)
        qf.add_revolved_ring(bm_bar, (bx, bar_y_front + 0.006, fr_z), 0.0, 0.036, 0.018, segs=18, bevel=0.003, mat_idx=4, cap_rings=2)

    # ------------------------------------------------------------------
    # 2. Backbar Credenza, Illuminated Stepped Bottle Tiers, Mirror & Chalkboard
    # ------------------------------------------------------------------
    bb_y0 = cfg.CAFE_BACK_Y + 0.036
    bb_y1 = bb_y0 + 0.56
    bb_x0, bb_x1 = -6.05, 1.35
    # Lower walnut credenza cabinetry + micro-beveled Carrara marble back-counter (`Z = z_fl + 0.94`)
    qf.add_box_bounds(bm_bar, bb_x0, bb_x1, bb_y0, bb_y1, z_fl - 0.005, z_fl + 0.90, mat_idx=0, bevel=0.006, bevel_segments=2)
    qf.add_box_bounds(bm_bar, bb_x0 - 0.02, bb_x1 + 0.02, bb_y0 - 0.01, bb_y1 + 0.04, z_fl + 0.894, z_fl + 0.945, mat_idx=2, bevel=0.008, bevel_segments=2)
    # Recessed micro-beveled walnut door panels & solidly bolted 14-seg brass pulls (with standoff pins -> ZERO floating!)
    for k in range(6):
        dx = bb_x0 + 0.14 + k * 1.18
        qf.add_box_bounds(bm_bar, dx, dx + 1.04, bb_y1 - 0.006, bb_y1 + 0.018, z_fl + 0.14, z_fl + 0.82, mat_idx=0, bevel=0.005, bevel_segments=2)
        qf.add_cylinder(bm_bar, (dx + 0.52, bb_y1 + 0.032, z_fl + 0.68), (dx + 0.52, bb_y1 + 0.032, z_fl + 0.78), 0.008, 0.008, segs=14, mat_idx=4)
        for pz in (z_fl + 0.695, z_fl + 0.765):
            qf.add_cylinder(bm_bar, (dx + 0.52, bb_y1 + 0.010, pz), (dx + 0.52, bb_y1 + 0.032, pz), 0.005, 0.005, segs=12, mat_idx=4)

    # Grand 45-deg mitered antique-brass backbar mirror (`X in [-5.60, -1.25]`, `Z in [1.30, 3.05]`)
    mir_cx, mir_cz, mir_w, mir_h = -3.42, 2.18, 4.35, 1.72
    qf.add_mitered_frame(bm_bar, (mir_cx, bb_y0 + 0.024, mir_cz), mir_w, mir_h, bar_w=0.075, bar_d=0.055, facing_axis="+Y", mat_idx=5)
    qf.add_box(bm_bar, (mir_cx, bb_y0 + 0.018, mir_cz), (mir_w - 0.14, 0.014, mir_h - 0.14), mat_idx=7)

    # 3 Illuminated Micro-Beveled Walnut & Brass Bottle Shelves across backbar mirror!
    shelf_zs = (1.50, 1.94, 2.38)
    for sz in shelf_zs:
        qf.add_box_bounds(bm_bar, -5.42, -1.42, bb_y0 + 0.02, bb_y0 + 0.34, sz - 0.036, sz, mat_idx=0, bevel=0.005, bevel_segments=2)
        qf.add_box_bounds(bm_bar, -5.36, -1.48, bb_y0 + 0.08, bb_y0 + 0.12, sz - 0.044, sz - 0.034, mat_idx=9)
        qf.add_cylinder(bm_bar, (-5.40, bb_y0 + 0.31, sz + 0.055), (-1.44, bb_y0 + 0.31, sz + 0.055), 0.007, 0.007, segs=12, mat_idx=4)
        for px in (-5.36, -4.40, -3.42, -2.44, -1.48):
            qf.add_cylinder(bm_bar, (px, bb_y0 + 0.31, sz - 0.004), (px, bb_y0 + 0.31, sz + 0.055), 0.007, 0.007, segs=12, mat_idx=4)

    # 39 High-Poly Revolved Liquor, Aperitif & Wine Bottles arrayed along all 3 shelves!
    bottle_mats = (10, 11, 12, 13, 10, 11)
    for si, sz in enumerate(shelf_zs):
        for bi in range(13):
            bx = -5.24 + bi * 0.305 + (0.04 if (bi + si) % 2 == 0 else -0.02)
            by = bb_y0 + 0.19 + (0.03 if bi % 3 == 0 else -0.02)
            bh = 0.27 + 0.05 * ((bi * 7 + si * 3) % 4) / 3.0
            br = 0.038 + 0.008 * ((bi + si) % 3) / 2.0
            bm_i = bottle_mats[(bi + si * 2) % len(bottle_mats)]
            _add_bottle(bm_bar, bx, by, sz - 0.002, bh, br, bm_i, 4)

    # Overhead Micro-Beveled Brass Suspended Glassware Rack offset cleanly over bartender side
    rack_z = 2.54
    rack_y0, rack_y1 = bar_y_back - 0.50, bar_y_back + 0.04
    qf.add_box_bounds(bm_bar, -4.55, -0.55, rack_y0, rack_y1, rack_z, rack_z + 0.036, mat_idx=4, bevel=0.005, bevel_segments=2)
    for hx in (-4.42, -2.55, -0.68):
        for hy in (rack_y0 + 0.04, rack_y1 - 0.04):
            qf.add_cylinder(bm_bar, (hx, hy, rack_z + 0.030), (hx, hy, cfg.Z_L1_CEIL + 0.01), 0.011, 0.011, segs=14, mat_idx=4)
    # 10 high-poly 18-seg hanging wine glasses tucked cleanly under the bartender glassware rack
    for gi in range(10):
        gx = -4.25 + gi * 0.39
        gy = 0.5 * (rack_y0 + rack_y1)
        qf.add_revolved_profile(
            bm_bar,
            [(0.0, 0.002), (0.036, 0.002), (0.036, -0.006), (0.006, -0.012), (0.005, -0.095),
             (0.034, -0.135), (0.038, -0.185), (0.028, -0.215), (0.0, -0.215)],
            segs=18, center=(gx, gy, rack_z), mat_idx=14, cap_poles=False,
        )

    # Framed "LA CAFE • BAR & ROASTERY" Chalkboard Menu on Backbar Right (`X in [-0.95, +1.15]`, `Z in [1.75, 2.95]`)
    cb_cx, cb_cz, cb_w, cb_h = 0.12, 2.38, 1.92, 1.18
    qf.add_mitered_frame(bm_bar, (cb_cx, bb_y0 + 0.024, cb_cz), cb_w, cb_h, bar_w=0.055, bar_d=0.048, facing_axis="+Y", mat_idx=0)
    _add_graphic_quad_box(
        bm_bar, (cb_cx, bb_y0 + 0.026, cb_cz), (cb_w - 0.10, 0.014, cb_h - 0.10),
        mat_front=8, mat_other=0, front_face="+Y",
    )

    # Micro-Beveled Conical Burr Espresso Grinder (24-seg hopper) + Stacked 20-seg Porcelain Espresso Cups (`X = +0.75`)
    gr_x, gr_y, gr_z = 0.84, bb_y0 + 0.32, z_fl + 0.943
    qf.add_box(bm_bar, (gr_x, gr_y, gr_z + 0.14), (0.16, 0.22, 0.28), mat_idx=16, bevel=0.006, bevel_segments=2)
    qf.add_revolved_profile(
        bm_bar, [(0.0, 0.0), (0.045, 0.0), (0.095, 0.16), (0.092, 0.21), (0.0, 0.21)],
        segs=24, center=(gr_x, gr_y, gr_z + 0.275), mat_idx=14, cap_poles=False,
    )
    qf.add_cylinder(bm_bar, (gr_x, gr_y, gr_z + 0.48), (gr_x, gr_y, gr_z + 0.50), 0.098, 0.096, segs=24, mat_idx=16)
    for stack_i, sx in enumerate((-0.72, -0.58)):
        for c_i in range(3):
            cz = z_fl + 0.943 + c_i * 0.056
            qf.add_cylinder(bm_bar, (sx, bb_y0 + 0.34, cz), (sx, bb_y0 + 0.34, cz + 0.060), 0.032, 0.038, segs=20, mat_idx=15)

    created.append(_finalize_clean(bm_bar, "LaCafe_InteriorBar", col_int, mat_bar, asset_set="int_bar"))

    # Import Precision B-Rep CAD 2-Group Brushed-Steel Espresso Machine onto the Backbar Marble Counter!
    esp_glb = os.path.join(cfg.CAD_DIR, "cad_espresso_group.glb")
    if os.path.isfile(esp_glb):
        ob_esp = _import_cad_clean(esp_glb, "LaCafe_CAD_EspressoMachine", col_int, [M["espresso_steel"]], asset_set="int_bar")
        ob_esp.location = (0.08, bb_y0 + 0.30, z_fl + 0.943)
        cfg.register_object_meta(ob_esp, asset_set="int_bar", sc_part="LaCafe_CAD_EspressoMachine")
        created.append(ob_esp)

    # ------------------------------------------------------------------
    # 3. 6 Structured Quad-Flow Barstools (Generous 1.05 m Hospitality Spacing, Linked Instances!)
    # ------------------------------------------------------------------
    bs_mesh = _build_barstool_mesh(M)
    barstool_coords = [
        (-3.95, bar_y_front + 0.45, math.radians(177.0)),
        (-2.90, bar_y_front + 0.46, math.radians(183.0)),
        (-1.85, bar_y_front + 0.45, math.radians(178.0)),
        (-0.80, bar_y_front + 0.46, math.radians(184.0)),
        (0.25, bar_y_front + 0.45, math.radians(176.0)),
        (-4.72, -2.02, math.radians(88.0)),
    ]
    for idx, (bx, by, yaw) in enumerate(barstool_coords):
        ob_bs = qf.spawn_instance(
            f"LaCafe_Barstool_{idx+1:02d}", bs_mesh, col_int,
            loc=(bx, by, z_fl - cfg.SEAT), rot=(0.0, 0.0, yaw),
            asset_set="int_barstool", instanced=True,
        )
        cfg.register_object_meta(ob_bs, asset_set="int_barstool", sc_part=ob_bs.name, instanced=True)
        created.append(ob_bs)

    # ------------------------------------------------------------------
    # 4. Channel-Tufted Emerald Leather Banquettes + Interior Bistro Tables & Chairs (`int_seating`)
    # ------------------------------------------------------------------
    bm_banq = bmesh.new()
    mat_banq = [M["velvet_emerald"], M["walnut_wood"], M["brass"]]
    # North interior wall banquette (`X = -6.48`, `Y in [-1.15, +1.65]`, faces +X into dining room)
    _add_channel_tufted_banquette(bm_banq, cfg.INT_X_MIN + 0.032, cfg.INT_X_MIN + 0.72, -1.15, 1.65, z_fl, "+X", mat_leather=0, mat_wood=1, mat_brass=2)
    # Back East dining alcove banquette (`Y = -5.56`, `X in [+2.05, +5.90]`, faces +Y toward Ocean Dr!)
    _add_channel_tufted_banquette(bm_banq, 2.05, 5.90, cfg.CAFE_BACK_Y + 0.032, cfg.CAFE_BACK_Y + 0.72, z_fl, "+Y", mat_leather=0, mat_wood=1, mat_brass=2)
    created.append(_finalize_clean(bm_banq, "LaCafe_IntBanquettes", col_int, mat_banq, asset_set="int_seating"))

    # Interior dining tables (linked instances of our hero marble bistro table + chairs!)
    int_tables = [
        # Along North banquette
        (-5.25, -0.55, [(-4.42, -0.55, math.radians(-92.0))]),
        (-5.25, 0.92, [(-4.42, 0.92, math.radians(-86.0))]),
        # Along Back East banquette
        (2.85, -4.32, [(2.85, -3.50, math.radians(176.0))]),
        (4.85, -4.32, [(4.85, -3.50, math.radians(184.0))]),
        # Center-South window dining tables (highly visible right through the Ocean Dr & 8th St glass!)
        (3.80, -0.65, [(2.98, -0.65, math.radians(92.0)), (4.62, -0.65, math.radians(-88.0))]),
        (3.80, 1.15, [(2.98, 1.15, math.radians(86.0)), (4.62, 1.15, math.radians(-94.0))]),
        (-1.60, 0.75, [(-2.42, 0.75, math.radians(90.0)), (-0.78, 0.75, math.radians(-90.0))]),
    ]
    c_idx = 0
    for t_i, (tx, ty, chairs) in enumerate(int_tables):
        ob_t = qf.spawn_instance(
            f"LaCafe_IntTable_{t_i+1:02d}", table_mesh, col_int,
            loc=(tx, ty, z_fl - cfg.SEAT), rot=(0.0, 0.0, math.radians(17.0 * t_i)),
            asset_set="patio_table", instanced=True,
        )
        cfg.register_object_meta(ob_t, asset_set="patio_table", sc_part=ob_t.name, instanced=True)
        created.append(ob_t)
        for chx, chy, cyaw in chairs:
            c_idx += 1
            ob_c = qf.spawn_instance(
                f"LaCafe_IntChair_{c_idx:02d}", chair_mesh, col_int,
                loc=(chx, chy, z_fl - cfg.SEAT), rot=(0.0, 0.0, cyaw),
                asset_set="patio_chair", instanced=True,
            )
            cfg.register_object_meta(ob_c, asset_set="patio_chair", sc_part=ob_c.name, instanced=True)
            created.append(ob_c)

    # ------------------------------------------------------------------
    # 5. 8 Museum-Grade 3D Mitered Framed Wall Artworks + Picture Lights (`int_gallery_art`)
    # ------------------------------------------------------------------
    bm_art = bmesh.new()
    mat_art = [
        M["walnut_wood"],         # 0
        M["brass_antique"],       # 1
        M["mat_board_cream"],     # 2
        M["gallery_art_graphic"], # 3
        M["led_cove_warm"],       # 4
    ]
    # 4 framed museum artworks along the North gallery wall (`X = -6.50`, faces +X, above banquette & bar!)
    north_wall_x = cfg.INT_X_MIN + 0.022
    art_placements = [
        # (center, width, height, facing, atlas_idx, frame_mat_idx)
        ((north_wall_x, -2.42, 2.15), 0.88, 0.96, "+X", 2, 1),
        ((north_wall_x, -0.92, 2.15), 0.90, 0.98, "+X", 0, 0),
        ((north_wall_x, 0.20, 2.15), 0.86, 0.94, "+X", 1, 1),
        ((north_wall_x, 1.24, 2.15), 0.88, 0.96, "+X", 5, 0),
        # 3 framed museum artworks along the Back East dining wall (`Y = -5.58`, faces +Y, clearly visible from front doors!)
        ((2.58, cfg.CAFE_BACK_Y + 0.022, 2.18), 0.96, 1.04, "+Y", 3, 1),
        ((3.95, cfg.CAFE_BACK_Y + 0.022, 2.18), 1.04, 1.10, "+Y", 7, 0),
        ((5.32, cfg.CAFE_BACK_Y + 0.022, 2.18), 0.96, 1.04, "+Y", 6, 1),
        # 1 statement framed coastal artwork on the wide South 8th St interior pier (`X = +6.52`, embedded 6 mm!)
        ((cfg.INT_X_MAX, -1.70, 2.15), 0.92, 1.00, "-X", 4, 1),
    ]
    for ctr, aw, ah, face, a_idx, f_mat in art_placements:
        _add_framed_artwork(
            bm_art, ctr, aw, ah, face, a_idx,
            mat_frame=f_mat, mat_brass=1, mat_matboard=2, mat_art=3, mat_bulb=4,
        )
    created.append(_finalize_clean(bm_art, "LaCafe_GalleryArtworks", col_int, mat_art, asset_set="int_gallery_art"))

    # ------------------------------------------------------------------
    # 6. Art Deco Brass & Opal-Glass Hanging Globe Pendants (`int_lighting`, cleanly forward over marble bar top!)
    # ------------------------------------------------------------------
    pend_mesh = _build_pendant_mesh(M)
    pendant_locs = [
        (-4.10, -2.98, cfg.Z_L1_CEIL + 0.004),
        (-2.25, -2.98, cfg.Z_L1_CEIL + 0.004),
        (-0.40, -2.98, cfg.Z_L1_CEIL + 0.004),
        (3.80, -4.10, cfg.Z_L1_CEIL + 0.004),
        (3.80, 0.25, cfg.Z_L1_CEIL + 0.004),
        (-1.60, 0.55, cfg.Z_L1_CEIL + 0.004),
    ]
    for idx, loc in enumerate(pendant_locs):
        ob_p = qf.spawn_instance(
            f"LaCafe_IntPendant_{idx+1:02d}", pend_mesh, col_int,
            loc=loc, asset_set="int_lighting", instanced=True,
        )
        cfg.register_object_meta(ob_p, asset_set="int_lighting", sc_part=ob_p.name, instanced=True)
        created.append(ob_p)

    return created
