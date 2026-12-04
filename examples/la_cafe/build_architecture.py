"""Build La Cafe Corner Architecture, Pierced Breeze-Block Parapets, Storefront, Awnings & Sidewalk/Street Apron.

All geometry adheres to Velum Forge multi-datum grounding (`Z_ROAD = 0.000`, `Z_SW = 0.150`,
`Z_PATIO_DECK = 0.210`, `Z_FLOOR_INT = 0.230`) with `SEAT = 0.002 m` structural overlaps so
`qa_check.py` reports ZERO floating islands and ZERO back-to-back coplanar faces.
"""
from __future__ import annotations

import math
import os
import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

from vflib import core, quadflow as qf
import scene_config as cfg


def _post_fix_mesh_local(mesh: bpy.types.Mesh, weld_tol: float = 2e-5) -> None:
    """Guarantee ZERO duplicate verts and 100% outward local-centroid signed-volume normals."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_tol)
    for v in list(bm.verts):
        if not v.link_faces:
            bm.verts.remove(v)
    cfg.ensure_all_islands_outward_local(bm)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()


def _finalize_clean(bm, name, col, mats_list, *, asset_set, sc_role="solid", sharp_angle=35.0, smooth=True):
    used_mats = cfg.compact_bmesh_materials(bm, mats_list)
    ob = qf.finalize_part(
        bm, name, col, mats=used_mats, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=True, triangulate=True, weld_tol=2e-5, asset_set=asset_set,
    )
    _post_fix_mesh_local(ob.data, weld_tol=2e-5)
    return cfg.register_object_meta(ob, asset_set=asset_set, sc_part=name, sc_role=sc_role)


def _import_cad_clean(glb_path: str, name: str, col, mats_list, *, asset_set: str) -> bpy.types.Object:
    ob = qf.import_cad_to_bmesh(glb_path, name, col, mats=mats_list, asset_set=asset_set)
    _post_fix_mesh_local(ob.data, weld_tol=2e-5)
    return ob


def _add_graphic_quad_box(
    bm, center, size, rot_euler=(0.0, 0.0, 0.0), *,
    mat_front=0, mat_other=0, uv_rect=(0.0, 0.0, 1.0, 1.0), front_face="+Y",
):
    """Add an oriented manifold box with one face mapped cleanly to `GraphicUV` `uv_rect`."""
    sx, sy, sz = size
    hx, hy, hz = 0.5 * sx, 0.5 * sy, 0.5 * sz
    # Local corners
    pts = [
        (-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),  # 0..3 bottom
        (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz),      # 4..7 top
    ]
    m_rot = Euler(rot_euler, "XYZ").to_matrix()
    c = Vector(center)
    vs = [bm.verts.new((m_rot @ Vector(p)) + c) for p in pts]

    # Outward-wound 6 faces (ordered left-to-right, bottom-to-top when viewed from outside!)
    f_specs = {
        "-Z": ([0, 3, 2, 1], False),
        "+Z": ([6, 7, 4, 5], False),
        "-Y": ([0, 1, 5, 4], False),
        "+Y": ([2, 3, 7, 6], False),
        "-X": ([3, 0, 4, 7], False),
        "+X": ([1, 2, 6, 5], False),
    }
    u0, v0, u1, v1 = uv_rect
    uv_layer = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    guv_layer = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")
    corners = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]

    for key, (idxs, _) in f_specs.items():
        f = bm.faces.new([vs[i] for i in idxs])
        if key == front_face:
            f.material_index = mat_front
            for lp, (u, v) in zip(f.loops, corners):
                lp[uv_layer].uv = (u, v)
                lp[guv_layer].uv = (u, v)
        else:
            f.material_index = mat_other
            for lp in f.loops:
                lp[uv_layer].uv = (0.02, 0.02)
                lp[guv_layer].uv = (0.001, 0.001)
    return vs


def _add_mimo_breeze_panel(
    bm,
    p_start: Vector,
    p_end: Vector,
    z_bot: float,
    z_top: float,
    depth: float = 0.115,
    rows: int = 3,
    mat_idx: int = 0,
    facing_axis: str = "+Y",
):
    """Build a high-poly pierced Art Deco quatrefoil breeze-block parapet run between `p_start` & `p_end`.

    Uses `vflib.quadflow.add_breeze_block(..., style='quatrefoil', n_ring=24)` framed by recessed
    horizontal mortar course bars, vertical mullions, and micro-beveled concrete sill/coping rails
    (`bevel=0.008`) — strictly zero z-fighting, zero back-to-back faces, and zero floating islands!
    """
    delta = p_end - p_start
    length = delta.length
    if length < 0.25:
        return
    yaw = math.atan2(delta.y, delta.x)
    mid = (p_start + p_end) * 0.5
    rot = (0.0, 0.0, yaw)

    rail_h = 0.072
    coping_h = 0.078
    coping_d = depth + 0.052
    # Micro-beveled continuous bottom sill curb & overhanging Art Deco coping cap
    qf.add_box(bm, (mid.x, mid.y, z_bot + rail_h * 0.5), (length + 0.01, coping_d * 0.92, rail_h), mat_idx=mat_idx, rot_euler=rot, bevel=0.008, bevel_segments=2)
    qf.add_box(bm, (mid.x, mid.y, z_top - coping_h * 0.5), (length + 0.02, coping_d, coping_h), mat_idx=mat_idx, rot_euler=rot, bevel=0.010, bevel_segments=2)

    # Clear interior band between sill and coping
    z_in_bot = z_bot + rail_h - 0.004
    z_in_top = z_top - coping_h + 0.004
    band_h = z_in_top - z_in_bot
    cell_h = band_h / rows
    n_cols = max(1, int(round(length / max(cell_h * 1.04, 0.28))))
    cell_w = length / n_cols

    dir_x = Vector((math.cos(yaw), math.sin(yaw), 0.0))

    # Recessed continuous horizontal mortar course bars between rows (`depth - 0.012` -> ZERO coplanar faces with blocks!)
    web_t = 0.022
    for r in range(1, rows):
        zr = z_in_bot + r * cell_h
        qf.add_box(bm, (mid.x, mid.y, zr), (length, depth - 0.012, web_t), mat_idx=mat_idx, rot_euler=rot)

    # Recessed continuous vertical mortar mullions between columns (`depth - 0.018` -> ZERO coplanar faces with bars/blocks!)
    for c in range(n_cols + 1):
        u = -0.5 * length + c * cell_w
        pos = mid + dir_x * u
        w_mull = 0.036 if (c == 0 or c == n_cols) else 0.022
        qf.add_box(
            bm, (pos.x, pos.y, 0.5 * (z_in_bot + z_in_top)),
            (w_mull, depth - 0.018, band_h + 0.006), mat_idx=mat_idx, rot_euler=rot,
        )

    # Manifold 24-segment curved Art Deco Quatrefoil Breeze Blocks (`add_breeze_block(..., style="quatrefoil", n_ring=24)`)
    # Each block is `cell - 0.012 m` so adjacent blocks keep a clean 12 mm mortar reveal (ZERO back-to-back!)
    # while embedding 5 mm into the surrounding 22 mm mortar ribs (ZERO floating!)
    blk_w = max(0.10, cell_w - 0.012)
    blk_h = max(0.10, cell_h - 0.012)
    # Note: for `facing_axis` in ('+X', '-X'), `add_breeze_block` rotates local X (size) onto Z and local Y (height) onto Y!
    arg_size = blk_h if facing_axis in ("+X", "-X") else blk_w
    arg_height = blk_w if facing_axis in ("+X", "-X") else blk_h

    for r in range(rows):
        zc = z_in_bot + (r + 0.5) * cell_h
        for c in range(n_cols):
            u = -0.5 * length + (c + 0.5) * cell_w
            bc = Vector((mid.x + dir_x.x * u, mid.y + dir_x.y * u, zc))
            qf.add_breeze_block(
                bm, bc, size=arg_size, depth=depth, facing_axis=facing_axis,
                mat_idx=mat_idx, height=arg_height, style="quatrefoil", n_ring=24,
            )


def _add_jalousie_window(bm, center, width, height, facing="+Y", *, frame_mat=0, glass_mat=1, sill_mat=None, louver_count=6):
    """Build a realistic micro-beveled Miami MiMo horizontal-louver jalousie window + projecting concrete sill."""
    hw, hh = 0.5 * width, 0.5 * height
    ft = 0.045
    fd = 0.084
    c = Vector(center)

    if facing == "+Y":
        yaw = 0.0
    elif facing == "+X":
        yaw = -0.5 * math.pi
    elif facing == "-X":
        yaw = 0.5 * math.pi
    else:
        yaw = math.pi

    rot = (0.0, 0.0, yaw)
    dir_x = Vector((math.cos(yaw), math.sin(yaw), 0.0))
    dir_n = Vector((-math.sin(yaw), math.cos(yaw), 0.0))

    # Micro-beveled perimeter aluminum frame (side jambs inset from outer rails -> ZERO coplanar faces!)
    qf.add_box(bm, c + Vector((0, 0, hh - ft * 0.5)), (width, fd, ft), mat_idx=frame_mat, rot_euler=rot, bevel=0.005, bevel_segments=2)
    qf.add_box(bm, c + Vector((0, 0, -hh + ft * 0.5)), (width, fd, ft), mat_idx=frame_mat, rot_euler=rot, bevel=0.005, bevel_segments=2)
    qf.add_box(bm, c - dir_x * (hw - ft * 0.5 - 0.003), (ft - 0.006, fd - 0.016, height - 2 * ft + 0.018), mat_idx=frame_mat, rot_euler=rot, bevel=0.004, bevel_segments=2)
    qf.add_box(bm, c + dir_x * (hw - ft * 0.5 - 0.003), (ft - 0.006, fd - 0.016, height - 2 * ft + 0.018), mat_idx=frame_mat, rot_euler=rot, bevel=0.004, bevel_segments=2)

    # Projecting micro-beveled Art Deco concrete sill beneath window (width+0.035 cleanly clears adjacent pilasters!)
    if sill_mat is not None:
        qf.add_box(
            bm, c + Vector((0, 0, -hh - 0.028)) + dir_n * 0.022,
            (width + 0.035, fd + 0.055, 0.062),
            mat_idx=sill_mat, rot_euler=rot, bevel=0.008, bevel_segments=2,
        )

    if width > 1.25:
        n_panes = 3 if width > 2.2 else 2
        for k in range(1, n_panes):
            ux = -hw + width * k / n_panes
            qf.add_box(bm, c + dir_x * ux, (0.036, fd - 0.024, height - 2 * ft + 0.016), mat_idx=frame_mat, rot_euler=rot, bevel=0.004, bevel_segments=2)

    # Backing glass pane recessed cleanly inside frame (never coplanar with rails or wall!)
    qf.add_box(
        bm, c - dir_n * 0.006,
        (width - 2 * ft + 0.012, 0.012, height - 2 * ft + 0.010),
        mat_idx=glass_mat, rot_euler=rot,
    )
    usable_h = height - 2 * ft
    for i in range(louver_count):
        zf = -0.5 * usable_h + (i + 0.5) * usable_h / louver_count
        qf.add_box(
            bm, c + Vector((0, 0, zf)) + dir_n * 0.018,
            (width - 2 * ft + 0.008, 0.024, 0.012),
            mat_idx=frame_mat, rot_euler=(math.radians(-14.0), 0.0, yaw),
        )


def _add_scalloped_awning(
    bm,
    x0: float, x1: float,
    y0: float, y1: float,
    z_top: float, z_front: float,
    facing: str,
    *,
    mat_canvas: int,
    mat_graphic: int,
    mat_frame: int,
    has_graphic: bool = True,
):
    """Build a sloped canvas cafe awning with downward rain pitch, scalloped front valance & metal arms."""
    valance_h = 0.25
    thick = 0.026
    if facing == "+Y":
        w = x1 - x0
        proj = y1 - y0
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        slope_len = math.hypot(proj, z_top - z_front)
        pitch = math.atan2(z_top - z_front, proj)
        zc = 0.5 * (z_top + z_front)
        # Main sloped canopy roof
        qf.add_box(bm, (cx, cy, zc), (w, slope_len, thick), mat_idx=mat_canvas, rot_euler=(-pitch, 0.0, 0.0))
        # Triangular side gusset skirts (inset 18 mm from wall & ends -> ZERO coplanar faces!)
        for sx in (x0 + 0.024, x1 - 0.024):
            qf.add_box(bm, (sx, cy + 0.02, zc - 0.08), (0.022, proj - 0.08, (z_top - z_front) * 0.52), mat_idx=mat_canvas)
        # Front vertical valance band (crisp centered un-stretched graphic plate + flanking canvas!)
        if has_graphic:
            g_w = min(w - 0.08, 2.25)
            side_w = 0.5 * ((w - 0.02) - g_w)
            _add_graphic_quad_box(
                bm, (cx, y1 - 0.012, z_front - valance_h * 0.5 + 0.008),
                (g_w, 0.024, valance_h),
                mat_front=mat_graphic, mat_other=mat_canvas, front_face="+Y",
            )
            if side_w > 0.04:
                for sgn in (-1.0, 1.0):
                    qf.add_box(
                        bm, (cx + sgn * (0.5 * g_w + 0.5 * side_w + 0.006), y1 - 0.012, z_front - valance_h * 0.5 + 0.008),
                        (side_w - 0.008, 0.022, valance_h - 0.004), mat_idx=mat_canvas,
                    )
        else:
            qf.add_box(bm, (cx, y1 - 0.012, z_front - valance_h * 0.5 + 0.008), (w - 0.02, 0.024, valance_h), mat_idx=mat_canvas)
        # Scalloped lower hem beads along front valance (high-poly 18-seg arches)
        n_scal = max(6, int(round(w / 0.22)))
        sw = (w - 0.04) / n_scal
        for i in range(n_scal):
            sx = x0 + 0.02 + (i + 0.5) * sw
            qf.add_cylinder(
                bm, (sx, y1 - 0.020, z_front - valance_h + 0.014),
                (sx, y1 - 0.004, z_front - valance_h + 0.014),
                sw * 0.44, sw * 0.44, segs=18, mat_idx=mat_canvas,
            )
        # Structural bronze support arms & wall ledger bar (narrowed 3 cm & anchored cleanly into masonry!)
        qf.add_box(bm, (cx, y0 + 0.01, z_top - 0.02), (w - 0.04, 0.05, 0.05), mat_idx=mat_frame, bevel=0.005, bevel_segments=2)
        n_arms = max(2, int(round(w / 2.2)) + 1)
        for k in range(n_arms):
            ax = x0 + 0.16 + (w - 0.32) * k / max(1, n_arms - 1)
            qf.add_cylinder(bm, (ax, y0 - 0.03, z_front - 0.05), (ax, y1 - 0.03, z_front - 0.02), 0.016, 0.016, segs=14, mat_idx=mat_frame)
            qf.add_cylinder(bm, (ax, y0 - 0.03, z_front - 0.36), (ax, y0 + proj * 0.65, z_front - 0.03), 0.013, 0.013, segs=14, mat_idx=mat_frame)
    elif facing == "+X":
        w = y1 - y0
        proj = x1 - x0
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        slope_len = math.hypot(proj, z_top - z_front)
        pitch = math.atan2(z_top - z_front, proj)
        zc = 0.5 * (z_top + z_front)
        qf.add_box(bm, (cx, cy, zc), (slope_len, w, thick), mat_idx=mat_canvas, rot_euler=(0.0, pitch, 0.0))
        for sy in (y0 + 0.024, y1 - 0.024):
            qf.add_box(bm, (cx + 0.02, sy, zc - 0.08), (proj - 0.08, 0.022, (z_top - z_front) * 0.52), mat_idx=mat_canvas)
        if has_graphic:
            g_w = min(w - 0.08, 2.25)
            side_w = 0.5 * ((w - 0.02) - g_w)
            _add_graphic_quad_box(
                bm, (x1 - 0.012, cy, z_front - valance_h * 0.5 + 0.008),
                (0.024, g_w, valance_h),
                mat_front=mat_graphic, mat_other=mat_canvas, front_face="+X",
            )
            if side_w > 0.04:
                for sgn in (-1.0, 1.0):
                    qf.add_box(
                        bm, (x1 - 0.012, cy + sgn * (0.5 * g_w + 0.5 * side_w + 0.006), z_front - valance_h * 0.5 + 0.008),
                        (0.022, side_w - 0.008, valance_h - 0.004), mat_idx=mat_canvas,
                    )
        else:
            qf.add_box(bm, (x1 - 0.012, cy, z_front - valance_h * 0.5 + 0.008), (0.024, w - 0.02, valance_h), mat_idx=mat_canvas)
        n_scal = max(5, int(round(w / 0.22)))
        sw = (w - 0.04) / n_scal
        for i in range(n_scal):
            sy = y0 + 0.02 + (i + 0.5) * sw
            qf.add_cylinder(
                bm, (x1 - 0.020, sy, z_front - valance_h + 0.014),
                (x1 - 0.004, sy, z_front - valance_h + 0.014),
                sw * 0.44, sw * 0.44, segs=18, mat_idx=mat_canvas,
            )
        qf.add_box(bm, (x0 + 0.01, cy, z_top - 0.02), (0.05, w - 0.04, 0.05), mat_idx=mat_frame, bevel=0.005, bevel_segments=2)
        n_arms = max(2, int(round(w / 2.2)) + 1)
        for k in range(n_arms):
            ay = y0 + 0.16 + (w - 0.32) * k / max(1, n_arms - 1)
            qf.add_cylinder(bm, (x0 - 0.03, ay, z_front - 0.05), (x1 - 0.03, ay, z_front - 0.02), 0.016, 0.016, segs=14, mat_idx=mat_frame)
            qf.add_cylinder(bm, (x0 - 0.03, ay, z_front - 0.36), (x0 + proj * 0.65, ay, z_front - 0.03), 0.013, 0.013, segs=14, mat_idx=mat_frame)


def build_street_and_sidewalk(parent_col, M: dict, registry: cfg.ClearanceRegistry) -> list[bpy.types.Object]:
    """Build road datum base (`Z=0.000`), Ocean Dr concrete sidewalk, 8th St pink corner sidewalk, yellow curbs, tactile pad & CAD utilities."""
    col = qf.sub_collection("Streetscape", parent_col)
    created: list[bpy.types.Object] = []

    mat_list = [
        M["asphalt"],           # 0
        M["sidewalk_concrete"], # 1
        M["sidewalk_pink"],     # 2
        M["patio_terrazzo"],    # 3
        M["curb_yellow"],       # 4
        M["tactile_yellow"],    # 5
        M["curb_valet_graphic"],# 6
        M["cast_iron"],         # 7
        M["chrome"],            # 8
        M["stucco_white"],      # 9
    ]

    # 1. Asphalt Road Base (`Z = 0.000 .. 0.030`) -> grounds entire asset at exact Z = 0.0000 m!
    bm_road = bmesh.new()
    qf.add_box_bounds(bm_road, cfg.SITE_X_MIN, cfg.ROAD_X_MAX, cfg.SITE_Y_MIN, cfg.ROAD_Y_MAX, cfg.Z_ROAD, 0.030, mat_idx=0)
    # Subtle road lane stripe near Ocean Dr & 8th St outer edge
    qf.add_box_bounds(bm_road, cfg.SITE_X_MIN + 0.3, cfg.ROAD_X_MAX - 0.4, cfg.ROAD_Y_MAX - 0.32, cfg.ROAD_Y_MAX - 0.18, 0.028, 0.034, mat_idx=9)
    qf.add_box_bounds(bm_road, cfg.ROAD_X_MAX - 0.32, cfg.ROAD_X_MAX - 0.18, cfg.SITE_Y_MIN + 0.3, cfg.SITE_Y_MAX - 2.0, 0.028, 0.034, mat_idx=9)
    created.append(_finalize_clean(bm_road, "LaCafe_RoadBase", col, mat_list, asset_set="street_sidewalk"))

    # 2. Sidewalks, Rounded SE Corner Apron, Yellow Curbs, Tactile Pad & Raised Hedge Curb
    bm_sw = bmesh.new()
    z_bot = 0.024  # Seats 6 mm into asphalt -> zero back-to-back coplanar faces + guaranteed BVH contact!
    # Ocean Dr concrete sidewalk + building pad footprint (inset +6 mm from RoadBase -Y edge -> ZERO z-fight!)
    sw_ymin = cfg.SITE_Y_MIN + 0.006
    qf.add_box_bounds(bm_sw, cfg.SITE_X_MIN + 0.006, cfg.BLDG_X_MAX + 0.10, sw_ymin, cfg.SITE_Y_MAX - 0.22, z_bot, cfg.Z_SW, mat_idx=1)

    # 8th St terracotta-pink sidewalk + rounded SE corner apron (28-segment smooth curved arc!)
    cx_c = cfg.SITE_X_MAX - 0.22 - cfg.CORNER_CURB_R
    cy_c = cfg.SITE_Y_MAX - 0.22 - cfg.CORNER_CURB_R
    arc_n = 28
    pink_poly = [(cfg.BLDG_X_MAX + 0.105, sw_ymin), (cfg.SITE_X_MAX - 0.22, sw_ymin)]
    for i in range(arc_n + 1):
        ang = 0.0 + (0.5 * math.pi) * i / arc_n
        pink_poly.append((cx_c + cfg.CORNER_CURB_R * math.cos(ang), cy_c + cfg.CORNER_CURB_R * math.sin(ang)))
    pink_poly.append((cfg.BLDG_X_MAX + 0.105, cfg.SITE_Y_MAX - 0.22))

    bot_vs = [bm_sw.verts.new((px, py, z_bot)) for px, py in pink_poly]
    top_vs = [bm_sw.verts.new((px, py, cfg.Z_SW + 0.002)) for px, py in pink_poly]
    n_p = len(pink_poly)
    f_bot = bm_sw.faces.new(list(reversed(bot_vs)))
    f_top = bm_sw.faces.new(top_vs)
    f_bot.material_index = 2
    f_top.material_index = 2
    for i in range(n_p):
        inext = (i + 1) % n_p
        fs = bm_sw.faces.new([bot_vs[i], bot_vs[inext], top_vs[inext], top_vs[i]])
        fs.material_index = 2

    # Micro-beveled yellow bullnose curbs along Ocean Dr (+Y) & 8th St (+X)
    qf.add_box_bounds(
        bm_sw, cfg.SITE_X_MIN + 0.006, cx_c + 0.015,
        cfg.SITE_Y_MAX - 0.214, cfg.SITE_Y_MAX - 0.004,
        z_bot, cfg.Z_CURB_TOP, mat_idx=4, bevel=0.014, bevel_segments=2,
    )
    # Dual-UV "VALET ONLY" stencil plaque on Ocean Dr curb top
    _add_graphic_quad_box(
        bm_sw, (-1.80, cfg.SITE_Y_MAX - 0.11, cfg.Z_CURB_TOP + 0.002),
        (1.15, 0.17, 0.006), mat_front=6, mat_other=4, front_face="+Z",
    )
    # Slotted Cast-Iron Curb Storm Drain Grate & Throat (`X = -0.25`, Ocean Dr curb gutter matching Ref 4!)
    dg_x, dg_y = -0.25, cfg.SITE_Y_MAX + 0.16
    qf.add_box_bounds(bm_sw, dg_x - 0.44, dg_x + 0.44, cfg.SITE_Y_MAX - 0.02, dg_y + 0.22, 0.018, 0.044, mat_idx=7, bevel=0.004, bevel_segments=2)
    qf.add_box_bounds(bm_sw, dg_x - 0.40, dg_x + 0.40, cfg.SITE_Y_MAX - 0.05, cfg.SITE_Y_MAX + 0.012, 0.032, 0.120, mat_idx=7, bevel=0.004, bevel_segments=2)
    # 10 real 3D cast-iron grate bars spanning the storm drain opening
    for gi in range(10):
        gx = dg_x - 0.36 + gi * (0.72 / 9.0)
        qf.add_box_bounds(bm_sw, gx - 0.014, gx + 0.014, cfg.SITE_Y_MAX + 0.008, dg_y + 0.19, 0.036, 0.050, mat_idx=7, bevel=0.002, bevel_segments=1)

    qf.add_box_bounds(
        bm_sw, cfg.SITE_X_MAX - 0.214, cfg.SITE_X_MAX - 0.004,
        sw_ymin, cy_c + 0.015,
        z_bot, cfg.Z_CURB_TOP, mat_idx=4, bevel=0.014, bevel_segments=2,
    )

    # Curved 28-Segment Bullnose SE Corner Yellow Curb as ONE single continuous manifold swept prism!
    # 6-point cross-section (r_off, z) rounds the outer upper road lip cleanly (`r_bn = 0.026 m` bullnose!)
    curb_w = 0.22
    r_in = cfg.CORNER_CURB_R + 0.004
    r_out = cfg.CORNER_CURB_R + curb_w
    zt_c = cfg.Z_CURB_TOP
    profile_rz = [
        (r_in, z_bot),
        (r_out, z_bot),
        (r_out, zt_c - 0.026),
        (r_out - 0.008, zt_c - 0.009),
        (r_out - 0.024, zt_c),
        (r_in, zt_c),
    ]
    n_prof = len(profile_rz)
    arc_rings = []
    for i in range(arc_n + 1):
        ang = (0.5 * math.pi) * i / arc_n
        ca, sa = math.cos(ang), math.sin(ang)
        arc_rings.append([bm_sw.verts.new((cx_c + rp * ca, cy_c + rp * sa, zp)) for rp, zp in profile_rz])
    curb_faces = []
    for i in range(arc_n):
        r0, r1 = arc_rings[i], arc_rings[i + 1]
        for k in range(n_prof):
            kn = (k + 1) % n_prof
            curb_faces.append(bm_sw.faces.new([r0[k], r1[k], r1[kn], r0[kn]]))
    curb_faces.append(bm_sw.faces.new(list(reversed(arc_rings[0]))))
    curb_faces.append(bm_sw.faces.new(arc_rings[-1]))
    for ff in curb_faces:
        ff.material_index = 4

    # Yellow ADA Tactile Curb Ramp Pad with 3D Raised Truncated-Dome Grid on SE pink corner (Ref 5!)
    ada_c = Vector((8.95, 7.65, cfg.Z_SW + 0.006))
    ada_yaw = math.radians(-45.0)
    ada_rot = (0.0, 0.0, ada_yaw)
    qf.add_box(bm_sw, ada_c, (1.35, 0.70, 0.012), mat_idx=5, rot_euler=ada_rot, bevel=0.004, bevel_segments=2)
    m_ada = Euler(ada_rot, "XYZ").to_matrix()
    for ix in range(12):
        ux = -0.58 + ix * (1.16 / 11.0)
        for iy in range(6):
            vy = -0.26 + iy * (0.52 / 5.0)
            dp = ada_c + (m_ada @ Vector((ux, vy, 0.004)))
            qf.add_cylinder(bm_sw, dp, dp + Vector((0, 0, 0.0075)), 0.014, 0.009, segs=10, mat_idx=5)

    # Raised Covered Front Porch Terrace Slab under Ocean Dr L2 overhang (`Z_PATIO_DECK = 0.210`)
    qf.add_box_bounds(
        bm_sw, cfg.BLDG_X_MIN - 0.05, cfg.BLDG_X_MAX + 0.05,
        cfg.STORE_Y - 0.10, cfg.BALC_FRONT_Y + 0.14,
        cfg.Z_SW - 0.005, cfg.Z_PATIO_DECK, mat_idx=3, bevel=0.008, bevel_segments=2,
    )

    # Micro-beveled Raised Concrete Curb Border for the SE Corner Hedge Planter Bed (seen in Ref 4 & Ref 5!)
    hc_x0, hc_x1, hc_y0, hc_y1 = 4.65, 7.60, 6.65, 8.78
    hc_h = 0.16
    ct = 0.11
    qf.add_box_bounds(bm_sw, hc_x0, hc_x1, hc_y0, hc_y0 + ct, cfg.Z_SW - 0.004, cfg.Z_SW + hc_h, mat_idx=1, bevel=0.010, bevel_segments=2)
    qf.add_box_bounds(bm_sw, hc_x0, hc_x1, hc_y1 - ct, hc_y1, cfg.Z_SW - 0.004, cfg.Z_SW + hc_h, mat_idx=1, bevel=0.010, bevel_segments=2)
    qf.add_box_bounds(bm_sw, hc_x0, hc_x0 + ct, hc_y0 + ct - 0.003, hc_y1 - ct + 0.003, cfg.Z_SW - 0.004, cfg.Z_SW + hc_h, mat_idx=1, bevel=0.010, bevel_segments=2)
    qf.add_box_bounds(bm_sw, hc_x1 - ct, hc_x1, hc_y0 + ct - 0.003, hc_y1 - ct + 0.003, cfg.Z_SW - 0.004, cfg.Z_SW + hc_h, mat_idx=1, bevel=0.010, bevel_segments=2)
    registry.add(0.5 * (hc_x0 + hc_x1), 0.5 * (hc_y0 + hc_y1), 1.85, "corner_hedge_bed")

    # 8th St Architectural Streetlight Pole (high-poly 20-seg pole + Catmull-Rom arm + beveled pedestal!)
    pole_x, pole_y = 9.65, -3.50
    qf.add_box(bm_sw, (pole_x, pole_y, cfg.Z_SW + 0.22), (0.28, 0.28, 0.46), mat_idx=1, bevel=0.012, bevel_segments=2)
    qf.add_cylinder(bm_sw, (pole_x, pole_y, cfg.Z_SW + 0.44), (pole_x, pole_y, cfg.Z_SW + 6.40), 0.075, 0.052, segs=20, mat_idx=8)
    arm_pts = [
        (pole_x, pole_y, cfg.Z_SW + 6.32),
        (pole_x + 0.40, pole_y, cfg.Z_SW + 6.65),
        (pole_x + 1.05, pole_y, cfg.Z_SW + 6.72),
    ]
    qf.add_spline_tube(bm_sw, arm_pts, [0.042, 0.036, 0.030], segs=16, mat_idx=8, substeps=3)
    qf.add_box(bm_sw, (pole_x + 1.18, pole_y, cfg.Z_SW + 6.70), (0.42, 0.20, 0.09), mat_idx=8, bevel=0.008, bevel_segments=2)
    registry.add(pole_x, pole_y, 0.35, "streetlight_pole")

    created.append(_finalize_clean(bm_sw, "LaCafe_SidewalksAndCurbs", col, mat_list, asset_set="street_sidewalk"))

    # 3. Import B-Rep CAD Street Utilities (`cad_trash_bin.glb` & `cad_manhole_cover.glb`)
    bin_glb = os.path.join(cfg.CAD_DIR, "cad_trash_bin.glb")
    if os.path.isfile(bin_glb):
        ob_bin = _import_cad_clean(bin_glb, "LaCafe_CAD_TrashBin", col, [M["trash_green"]], asset_set="street_sidewalk")
        ob_bin.location = (8.85, 3.15, cfg.Z_SW - cfg.SEAT)
        cfg.register_object_meta(ob_bin, asset_set="street_sidewalk", sc_part="LaCafe_CAD_TrashBin")
        registry.add(8.85, 3.15, 0.42, "cad_trash_bin")
        created.append(ob_bin)

    mh_glb = os.path.join(cfg.CAD_DIR, "cad_manhole_cover.glb")
    if os.path.isfile(mh_glb):
        ob_mh = _import_cad_clean(mh_glb, "LaCafe_CAD_ManholeCover", col, [M["manhole_iron"]], asset_set="street_sidewalk")
        ob_mh.location = (-0.25, 8.20, cfg.Z_SW - 0.008)
        cfg.register_object_meta(ob_mh, asset_set="street_sidewalk", sc_part="LaCafe_CAD_ManholeCover")
        created.append(ob_mh)

    return created


def build_building_shell(parent_col, M: dict, registry: cfg.ClearanceRegistry) -> list[bpy.types.Object]:
    """Build 3-story MiMo corner cafe shell, floor eyebrows, recessed balconies, jalousie windows, storefront & breeze blocks."""
    col_arch = qf.sub_collection("Architecture", parent_col)
    created: list[bpy.types.Object] = []

    mat_shell = [
        M["stucco_cream"],      # 0
        M["stucco_white"],      # 1
        M["plinth_warm"],       # 2
        M["roof_membrane"],     # 3
        M["balc_divider"],      # 4
        M["bronze_frame"],      # 5
        M["aluminum_sash"],     # 6
        M["glass_upper"],       # 7
        M["glass_storefront"],  # 8
        M["int_floor_checker"], # 9
        M["int_wall_plaster"],  # 10
        M["int_wainscot_green"],# 11
        M["int_ceiling"],       # 12
        M["walnut_wood"],       # 13
        M["brass"],             # 14
        M["led_cove_warm"],     # 15
    ]

    # ------------------------------------------------------------------
    # A. Main 3-Story Structural Shell, Interior Walls, Eyebrows & Columns
    # ------------------------------------------------------------------
    bm = bmesh.new()
    wt = cfg.WALL_T
    z_base = cfg.Z_SW - cfg.SEAT

    # Interior Ground-Floor Cafe Checkered Floor (`Z_FLOOR_INT = 0.230`) tucked strictly inside STORE_Y + brass threshold!
    qf.add_box_bounds(
        bm, cfg.INT_X_MIN - 0.04, cfg.INT_X_MAX + 0.04,
        cfg.CAFE_BACK_Y - 0.04, cfg.STORE_Y - 0.02,
        cfg.Z_SW - 0.004, cfg.Z_FLOOR_INT, mat_idx=9,
    )
    # Beveled solid antique brass doorway threshold sill along Ocean Dr entrance (`X in [-1.24, +1.24]`)
    qf.add_box_bounds(
        bm, -1.24, 1.24, cfg.STORE_Y - 0.04, cfg.STORE_Y + 0.08,
        cfg.Z_PATIO_DECK - 0.004, cfg.Z_FLOOR_INT + 0.004, mat_idx=14, bevel=0.005, bevel_segments=2,
    )
    # Rear utility/hotel floor slab behind cafe back wall (`Y: -8.98 .. -5.62` -> ZERO z-fight with rear wall/cafe floor!)
    qf.add_box_bounds(
        bm, cfg.BLDG_X_MIN + 0.015, cfg.BLDG_X_MAX - 0.015,
        cfg.BLDG_Y_MIN + 0.015, cfg.CAFE_BACK_Y - 0.010,
        z_base + 0.004, cfg.Z_FLOOR_INT - 0.008, mat_idx=2,
    )
    # Ground-floor interior ceiling slab & recessed coffer walnut beams + warm LED coves
    qf.add_box_bounds(
        bm, cfg.BLDG_X_MIN + 0.02, cfg.BLDG_X_MAX - 0.02,
        cfg.BLDG_Y_MIN + 0.02, cfg.BALC_FRONT_Y - 0.02,
        cfg.Z_L1_CEIL, cfg.Z_L2_SLAB - 0.010, mat_idx=12,
    )
    # Micro-beveled coffered ceiling beams in interior cafe hall (embed 12 mm into ceiling, staggered 4 mm at cross joints!)
    for bx in (-3.20, 0.0, 3.20):
        qf.add_box_bounds(bm, bx - 0.11, bx + 0.11, cfg.CAFE_BACK_Y + 0.05, cfg.STORE_Y - 0.05, cfg.Z_L1_CEIL - 0.18, cfg.Z_L1_CEIL + 0.012, mat_idx=13, bevel=0.008, bevel_segments=2)
    for by in (-3.20, -0.50):
        qf.add_box_bounds(bm, cfg.INT_X_MIN + 0.05, cfg.INT_X_MAX - 0.05, by - 0.105, by + 0.105, cfg.Z_L1_CEIL - 0.174, cfg.Z_L1_CEIL + 0.016, mat_idx=13, bevel=0.008, bevel_segments=2)
    # Subtle warm perimeter LED cove strip (separated 15 mm from perpendicular strip -> ZERO z-fight!)
    qf.add_box_bounds(bm, cfg.INT_X_MIN + 0.25, cfg.INT_X_MAX - 0.18, cfg.CAFE_BACK_Y + 0.14, cfg.CAFE_BACK_Y + 0.22, cfg.Z_L1_CEIL - 0.06, cfg.Z_L1_CEIL + 0.008, mat_idx=15)
    qf.add_box_bounds(bm, cfg.INT_X_MIN + 0.14, cfg.INT_X_MIN + 0.22, cfg.CAFE_BACK_Y + 0.25, cfg.STORE_Y - 0.18, cfg.Z_L1_CEIL - 0.06, cfg.Z_L1_CEIL + 0.008, mat_idx=15)

    # Exterior Solid Walls (Ground Floor — 6 mm clean offsets avoid all coplanar wall seams!)
    # 1) North Exterior Wall (`X = -6.80 .. -6.52`, stops 10 mm inside rear wall)
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN, cfg.INT_X_MIN, cfg.BLDG_Y_MIN + 0.010, cfg.STORE_Y + 0.10, z_base, cfg.Z_L2_SLAB - 0.012, mat_idx=0)
    # Interior north wall plaster + dark emerald wainscoting + micro-beveled walnut chair rail (staggered X/Y/Z -> ZERO ZF!)
    qf.add_box_bounds(bm, cfg.INT_X_MIN - 0.006, cfg.INT_X_MIN + 0.030, cfg.CAFE_BACK_Y + 0.044, cfg.STORE_Y - 0.054, cfg.Z_FLOOR_INT - 0.003, 1.18, mat_idx=11, bevel=0.004, bevel_segments=2)
    qf.add_box_bounds(bm, cfg.INT_X_MIN - 0.012, cfg.INT_X_MIN + 0.048, cfg.CAFE_BACK_Y + 0.038, cfg.STORE_Y - 0.048, 1.170, 1.24, mat_idx=13, bevel=0.007, bevel_segments=2)
    qf.add_box_bounds(bm, cfg.INT_X_MIN - 0.016, cfg.INT_X_MIN + 0.020, cfg.CAFE_BACK_Y + 0.032, cfg.STORE_Y - 0.042, 1.230, cfg.Z_L1_CEIL + 0.010, mat_idx=10)

    # 2) West Rear Exterior Wall (`Y = -9.00 .. -8.72`)
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN + 0.010, cfg.BLDG_X_MAX - 0.010, cfg.BLDG_Y_MIN, cfg.BLDG_Y_MIN + wt, z_base, cfg.Z_ROOF_SLAB - 0.016, mat_idx=0)

    # 3) Interior Cafe Back Partition Wall (`Y = -5.88 .. -5.60`)
    qf.add_box_bounds(bm, cfg.INT_X_MIN - 0.015, cfg.INT_X_MAX + 0.015, cfg.CAFE_BACK_Y - 0.24, cfg.CAFE_BACK_Y, cfg.Z_FLOOR_INT - 0.006, cfg.Z_L1_CEIL + 0.010, mat_idx=10)
    # Wainscoting & micro-beveled walnut chair rail on cafe back wall (`Y = -5.60`, staggered X/Y/Z -> ZERO ZF!)
    qf.add_box_bounds(bm, cfg.INT_X_MIN + 0.046, cfg.INT_X_MAX - 0.046, cfg.CAFE_BACK_Y - 0.006, cfg.CAFE_BACK_Y + 0.030, cfg.Z_FLOOR_INT - 0.003, 1.18, mat_idx=11, bevel=0.004, bevel_segments=2)
    qf.add_box_bounds(bm, cfg.INT_X_MIN + 0.040, cfg.INT_X_MAX - 0.040, cfg.CAFE_BACK_Y - 0.012, cfg.CAFE_BACK_Y + 0.048, 1.170, 1.24, mat_idx=13, bevel=0.007, bevel_segments=2)

    # 4) South 8th St Ground-Floor Wall (`X = +6.52 .. +6.80`) — cleanly staggered Z bottoms -> ZERO ZF!
    for y0, y1 in (
        (cfg.BLDG_Y_MIN + 0.010, -8.05),
        (-6.85, -5.75),
        (-3.55, -3.25),
        (-2.35, -1.05),
        (2.05, cfg.STORE_Y + 0.15),
    ):
        qf.add_box_bounds(bm, cfg.INT_X_MAX, cfg.BLDG_X_MAX, y0, y1, cfg.Z_SW - 0.014, cfg.Z_L2_SLAB - 0.012, mat_idx=0)
    for y0, y1 in ((-5.75, -3.55), (-3.25, -2.35), (-1.05, 2.05)):
        qf.add_box_bounds(bm, cfg.INT_X_MAX + 0.006, cfg.BLDG_X_MAX - 0.006, y0 - 0.008, y1 + 0.008, cfg.Z_SW - 0.008, 0.88, mat_idx=2)
        qf.add_box_bounds(bm, cfg.INT_X_MAX + 0.006, cfg.BLDG_X_MAX - 0.006, y0 - 0.008, y1 + 0.008, 2.95, cfg.Z_L2_SLAB - 0.018, mat_idx=0)
    qf.add_box_bounds(bm, cfg.INT_X_MAX - 0.12, cfg.INT_X_MAX + 0.08, -8.06, -6.84, cfg.Z_SW - 0.008, 2.75, mat_idx=1)
    qf.add_box_bounds(bm, cfg.INT_X_MAX + 0.006, cfg.BLDG_X_MAX - 0.006, -8.06, -6.84, 2.74, cfg.Z_L2_SLAB - 0.018, mat_idx=0)
    qf.add_box_bounds(bm, cfg.BLDG_X_MAX - 0.012, cfg.BLDG_X_MAX + 0.026, cfg.BLDG_Y_MIN + 0.02, cfg.STORE_Y + 0.13, cfg.Z_SW - 0.011, 0.84, mat_idx=2)

    # 5) Ocean Dr Ground-Floor Structural Porch Columns & Transom Header (micro-beveled Art Deco piers!)
    for cx in (-6.56, -2.25, 2.25, 6.56):
        qf.add_box_bounds(bm, cx - 0.17, cx + 0.17, cfg.STORE_Y - 0.17, cfg.STORE_Y + 0.17, cfg.Z_PATIO_DECK - 0.006, cfg.Z_L2_SLAB - 0.016, mat_idx=1, bevel=0.010, bevel_segments=2)
        registry.add(cx, cfg.STORE_Y, 0.25, f"store_col_{cx:.1f}")
    for cx in (-6.56, 6.56):
        qf.add_box_bounds(bm, cx - 0.16, cx + 0.16, 3.62 - 0.16, 3.62 + 0.16, cfg.Z_PATIO_DECK - 0.006, cfg.Z_L2_SLAB - 0.016, mat_idx=1, bevel=0.010, bevel_segments=2)
        registry.add(cx, 3.62, 0.28, f"porch_col_{cx:.1f}")
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN + 0.05, cfg.BLDG_X_MAX - 0.05, cfg.STORE_Y - 0.13, cfg.STORE_Y + 0.13, 3.05, cfg.Z_L2_SLAB - 0.014, mat_idx=0)
    # Knee walls embedded 12 mm into structural columns -> ZERO back-to-back faces!
    for x0, x1 in ((-6.44, -2.38), (-2.12, -1.22), (1.22, 2.12), (2.38, 6.44)):
        qf.add_box_bounds(bm, x0, x1, cfg.STORE_Y - 0.11, cfg.STORE_Y + 0.11, cfg.Z_PATIO_DECK - 0.008, 0.62, mat_idx=2, bevel=0.006, bevel_segments=2)

    # ------------------------------------------------------------------
    # B. Upper Floors (L2 & L3) + Cantilevered Balconies + Roof + Eyebrows
    # ------------------------------------------------------------------
    # Solid structural core box for L2 & L3 (inset 6 mm from rear wall & slabs -> ZERO z-fight!)
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN + 0.006, cfg.BLDG_X_MAX - 0.006, cfg.BLDG_Y_MIN + 0.012, cfg.BALC_WALL_Y, cfg.Z_L2_SLAB - 0.008, cfg.Z_ROOF_SLAB - 0.010, mat_idx=0)

    # Roof membrane & low rear/north/8th St roof parapets (cleanly staggered X/Z -> ZERO coplanar ZF!)
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN + 0.08, cfg.BLDG_X_MAX - 0.08, cfg.BLDG_Y_MIN + 0.08, cfg.BALC_FRONT_Y - 0.12, cfg.Z_ROOF_SLAB - 0.006, cfg.Z_ROOF_SLAB + 0.05, mat_idx=3)
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN + 0.008, cfg.BLDG_X_MAX - 0.008, cfg.BLDG_Y_MIN + 0.008, cfg.BLDG_Y_MIN + 0.28, cfg.Z_ROOF_SLAB - 0.012, cfg.Z_ROOF_SLAB + 0.85, mat_idx=1, bevel=0.010, bevel_segments=2)
    qf.add_box_bounds(bm, cfg.BLDG_X_MIN + 0.014, cfg.BLDG_X_MIN + 0.274, cfg.BLDG_Y_MIN + 0.27, cfg.BALC_WALL_Y + 0.10, cfg.Z_ROOF_SLAB - 0.008, cfg.Z_ROOF_SLAB + 0.844, mat_idx=1, bevel=0.010, bevel_segments=2)
    qf.add_box_bounds(bm, cfg.BLDG_X_MAX - 0.274, cfg.BLDG_X_MAX - 0.014, cfg.BLDG_Y_MIN + 0.27, cfg.BALC_WALL_Y + 0.10, cfg.Z_ROOF_SLAB - 0.008, cfg.Z_ROOF_SLAB + 0.92, mat_idx=1, bevel=0.010, bevel_segments=2)

    # Iconic Micro-Beveled MiMo Horizontal White Concrete Floor Eyebrow Slabs (bevel=0.014 -> crisp sunlit chamfers!)
    for z_slab, slab_t in ((cfg.Z_L2_SLAB, 0.22), (cfg.Z_L3_SLAB, 0.22), (cfg.Z_ROOF_SLAB, 0.26)):
        qf.add_box_bounds(
            bm, cfg.BALC_X_MIN, cfg.BALC_X_MAX,
            cfg.BALC_WALL_Y - 0.08, cfg.BALC_FRONT_Y,
            z_slab - slab_t, z_slab, mat_idx=1, bevel=0.014, bevel_segments=2,
        )
        qf.add_box_bounds(
            bm, cfg.BLDG_X_MAX - 0.05, cfg.BLDG_X_MAX + 0.34,
            cfg.BLDG_Y_MIN - 0.05, cfg.BALC_WALL_Y - 0.05,
            z_slab - slab_t + 0.004, z_slab - 0.006, mat_idx=1, bevel=0.012, bevel_segments=2,
        )
        qf.add_box_bounds(
            bm, cfg.BLDG_X_MIN - 0.18, cfg.BLDG_X_MIN + 0.05,
            cfg.BLDG_Y_MIN - 0.04, cfg.BALC_WALL_Y - 0.05,
            z_slab - slab_t + 0.004, z_slab - 0.006, mat_idx=1, bevel=0.012, bevel_segments=2,
        )

    # Dark Forest-Green Slatted Balcony Privacy Wing Dividers (2 per floor on L2 & L3, micro-beveled slats!)
    for z_fl in (cfg.Z_L2_SLAB, cfg.Z_L3_SLAB):
        for dx in (-2.22, 2.22):
            qf.add_box_bounds(
                bm, dx - 0.09, dx + 0.09,
                cfg.BALC_WALL_Y - 0.03, cfg.BALC_FRONT_Y - 0.16,
                z_fl - 0.006, z_fl + 1.98, mat_idx=4, bevel=0.006, bevel_segments=2,
            )
            for sy in (2.40, 2.75, 3.10, 3.45):
                qf.add_box_bounds(bm, dx - 0.115, dx + 0.115, sy - 0.04, sy + 0.04, z_fl + 0.08, z_fl + 1.92, mat_idx=4, bevel=0.005, bevel_segments=2)

    # Micro-Beveled Vertical White MiMo Architectural Pilaster Bands along 8th St (+X) & North (-X) Side Facades
    pilaster_ys = (-8.80, -7.25, -5.90, -3.40, -1.95, -0.45, 2.02)
    for py in pilaster_ys:
        qf.add_box_bounds(
            bm, cfg.BLDG_X_MAX - 0.03, cfg.BLDG_X_MAX + 0.06,
            py - 0.18, py + 0.18,
            cfg.Z_L2_SLAB - 0.02, cfg.Z_ROOF_SLAB - 0.20, mat_idx=1, bevel=0.008, bevel_segments=2,
        )
    for py in (-8.5, -4.4, -0.8, 1.95):
        qf.add_box_bounds(
            bm, cfg.BLDG_X_MIN - 0.05, cfg.BLDG_X_MIN + 0.03,
            py - 0.18, py + 0.18,
            cfg.Z_L2_SLAB - 0.02, cfg.Z_ROOF_SLAB - 0.20, mat_idx=1, bevel=0.008, bevel_segments=2,
        )
    # Recessed decorative breeze-block frieze vent panels along 8th St roof parapet (depth staggered -> ZERO z-fight!)
    for fy in (-7.20, -4.55, -1.95, 0.70):
        qf.add_box_bounds(bm, cfg.BLDG_X_MAX - 0.04, cfg.BLDG_X_MAX + 0.026, fy - 0.45, fy + 0.45, cfg.Z_ROOF_SLAB + 0.22, cfg.Z_ROOF_SLAB + 0.64, mat_idx=5)
        for kx in range(4):
            vy = fy - 0.34 + kx * 0.225
            qf.add_box_bounds(bm, cfg.BLDG_X_MAX - 0.01, cfg.BLDG_X_MAX + 0.042, vy - 0.035, vy + 0.035, cfg.Z_ROOF_SLAB + 0.21, cfg.Z_ROOF_SLAB + 0.65, mat_idx=1, bevel=0.004, bevel_segments=2)
        qf.add_box_bounds(bm, cfg.BLDG_X_MAX - 0.018, cfg.BLDG_X_MAX + 0.050, fy - 0.46, fy + 0.46, cfg.Z_ROOF_SLAB + 0.40, cfg.Z_ROOF_SLAB + 0.46, mat_idx=1, bevel=0.004, bevel_segments=2)

    created.append(_finalize_clean(bm, "LaCafe_BuildingShell", col_arch, mat_shell, asset_set="arch_shell"))

    # ------------------------------------------------------------------
    # C. Windows, Jalousie Louvers & Openable Storefront Glass Frames (micro-beveled + projecting sills!)
    # ------------------------------------------------------------------
    bm_win = bmesh.new()
    # Upper L2 & L3 Ocean Dr Balcony Jalousie Windows (embedded 12 mm into BALC_WALL_Y -> ZERO BB!)
    for z_fl in (cfg.Z_L2_SLAB, cfg.Z_L3_SLAB):
        zc = z_fl + 1.48
        for bx in (-4.40, 0.0, 4.40):
            _add_jalousie_window(bm_win, (bx + 0.28, cfg.BALC_WALL_Y + 0.024, zc), 2.35, 1.55, facing="+Y", frame_mat=6, glass_mat=7, sill_mat=1, louver_count=6)
            _add_jalousie_window(bm_win, (bx - 1.38, cfg.BALC_WALL_Y + 0.024, z_fl + 1.15), 0.72, 2.15, facing="+Y", frame_mat=6, glass_mat=7, sill_mat=None, louver_count=8)

    # Upper L2 & L3 8th St (+X) Side Facade Windows (with projecting micro-beveled Art Deco concrete sills!)
    side_wins = [
        (-8.05, 0.76, 1.48, 5),
        (-6.58, 0.76, 1.48, 5),
        (-4.65, 2.02, 1.48, 6),
        (-2.68, 0.76, 1.48, 5),
        (-1.20, 0.76, 1.48, 5),
        (0.76, 1.98, 1.48, 6),
    ]
    for z_fl in (cfg.Z_L2_SLAB, cfg.Z_L3_SLAB):
        zc = z_fl + 1.52
        for wy, ww, wh, lc in side_wins:
            _add_jalousie_window(bm_win, (cfg.BLDG_X_MAX + 0.020, wy, zc), ww, wh, facing="+X", frame_mat=6, glass_mat=7, sill_mat=1, louver_count=lc)

    # North (-X) Upper Windows
    for z_fl in (cfg.Z_L2_SLAB, cfg.Z_L3_SLAB):
        zc = z_fl + 1.52
        for wy, ww in ((-6.0, 2.0), (-2.4, 2.0), (0.6, 1.8)):
            _add_jalousie_window(bm_win, (cfg.BLDG_X_MIN - 0.020, wy, zc), ww, 1.45, facing="-X", frame_mat=6, glass_mat=7, sill_mat=1, louver_count=5)

    # Ground-Floor Dark-Bronze Openable Storefront Frames (micro-beveled mullions & transoms!)
    front_win_bays = [(-6.38, -2.44), (-2.06, -1.26), (1.26, 2.06), (2.44, 6.38)]
    for x0, x1 in front_win_bays:
        w = x1 - x0
        cx = 0.5 * (x0 + x1)
        z0, z1 = 0.612, 3.062
        h = z1 - z0
        zc = 0.5 * (z0 + z1)
        qf.add_box(bm_win, (cx, cfg.STORE_Y, z0 + 0.03), (w + 0.012, 0.11, 0.06), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (cx, cfg.STORE_Y, z1 - 0.03), (w + 0.012, 0.11, 0.06), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (x0 + 0.03, cfg.STORE_Y, zc), (0.06, 0.095, h - 0.09), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (x1 - 0.03, cfg.STORE_Y, zc), (0.06, 0.095, h - 0.09), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (cx, cfg.STORE_Y, 2.48), (w - 0.08, 0.075, 0.045), mat_idx=5, bevel=0.004, bevel_segments=2)
        n_mull = 3 if w > 3.0 else 1
        for k in range(1, n_mull):
            mx = x0 + w * k / n_mull
            qf.add_box(bm_win, (mx, cfg.STORE_Y, zc), (0.045, 0.085, h - 0.09), mat_idx=5, bevel=0.004, bevel_segments=2)

    # Center Double French Cafe Entrance Doors (micro-beveled stiles + 16-seg brass pulls!)
    qf.add_box(bm_win, (0.0, cfg.STORE_Y, 3.02), (2.44, 0.115, 0.07), mat_idx=5, bevel=0.005, bevel_segments=2)
    qf.add_box(bm_win, (0.0, cfg.STORE_Y, 2.48), (2.44, 0.085, 0.05), mat_idx=5, bevel=0.004, bevel_segments=2)
    for side in (-1, 1):
        hinge_x = side * 1.20
        door_w = 1.12
        open_ang = side * math.radians(32.0)
        dx_d = -side * math.cos(open_ang) * (door_w * 0.5)
        dy_d = -math.sin(abs(open_ang)) * (door_w * 0.5)
        dc = Vector((hinge_x + dx_d, cfg.STORE_Y + dy_d, 1.35))
        drot = (0.0, 0.0, -open_ang)
        qf.add_box(bm_win, dc + Vector((0, 0, -1.04)), (door_w, 0.055, 0.18), mat_idx=5, rot_euler=drot, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, dc + Vector((0, 0, 1.07)), (door_w, 0.055, 0.10), mat_idx=5, rot_euler=drot, bevel=0.005, bevel_segments=2)
        for end_s in (-1, 1):
            ex = Vector((end_s * (door_w * 0.5 - 0.044), 0, 0))
            ex_w = Euler(drot, "XYZ").to_matrix() @ ex
            qf.add_box(bm_win, dc + ex_w, (0.072, 0.044, 2.12), mat_idx=5, rot_euler=drot, bevel=0.004, bevel_segments=2)
        p_off = Euler(drot, "XYZ").to_matrix() @ Vector((-side * (door_w * 0.36), 0.055, -0.05))
        qf.add_cylinder(bm_win, dc + p_off + Vector((0, 0, -0.26)), dc + p_off + Vector((0, 0, 0.26)), 0.014, 0.014, segs=16, mat_idx=14)
        for bz in (-0.22, 0.22):
            p_in = Euler(drot, "XYZ").to_matrix() @ Vector((-side * (door_w * 0.36), 0.015, bz - 0.05))
            qf.add_cylinder(bm_win, dc + p_in, dc + p_off + Vector((0, 0, bz)), 0.010, 0.010, segs=14, mat_idx=14)

    # 8th St Ground-Floor Multi-Pane Storefront Window Frames (micro-beveled!)
    for y0, y1 in ((-5.75, -3.55), (-3.25, -2.35), (-1.05, 2.05)):
        w = y1 - y0
        cy = 0.5 * (y0 + y1)
        z0, z1 = 0.872, 2.962
        h = z1 - z0
        zc = 0.5 * (z0 + z1)
        sx = cfg.BLDG_X_MAX - 0.12
        qf.add_box(bm_win, (sx, cy, z0 + 0.03), (0.11, w + 0.004, 0.06), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (sx, cy, z1 - 0.03), (0.11, w + 0.004, 0.06), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (sx, y0 + 0.034, zc), (0.095, 0.060, h - 0.09), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (sx, y1 - 0.034, zc), (0.095, 0.060, h - 0.09), mat_idx=5, bevel=0.005, bevel_segments=2)
        qf.add_box(bm_win, (sx, cy, 1.48), (0.075, w - 0.08, 0.045), mat_idx=5, bevel=0.004, bevel_segments=2)
        n_m = 4 if w > 2.6 else (2 if w > 1.5 else 1)
        for k in range(1, n_m):
            my = y0 + w * k / n_m
            qf.add_box(bm_win, (sx, my, zc), (0.085, 0.045, h - 0.09), mat_idx=5, bevel=0.004, bevel_segments=2)

    created.append(_finalize_clean(bm_win, "LaCafe_WindowsAndFrames", col_arch, mat_shell, asset_set="arch_shell"))

    # Separate Storefront Clear Transmissive Glass Object (role="glass" -> stays crystal clear even after baking!)
    bm_gl = bmesh.new()
    for x0, x1 in front_win_bays:
        qf.add_box_bounds(bm_gl, x0 + 0.055, x1 - 0.055, cfg.STORE_Y - 0.006, cfg.STORE_Y + 0.006, 0.665, 3.005, mat_idx=8)
    for y0, y1 in ((-5.75, -3.55), (-3.25, -2.35), (-1.05, 2.05)):
        qf.add_box_bounds(bm_gl, cfg.BLDG_X_MAX - 0.126, cfg.BLDG_X_MAX - 0.114, y0 + 0.055, y1 - 0.055, 0.925, 2.905, mat_idx=8)
    created.append(_finalize_clean(bm_gl, "LaCafe_StorefrontGlass", col_arch, mat_shell, asset_set="arch_glass", sc_role="glass"))

    # ------------------------------------------------------------------
    # D. Pierced White Art Deco Quatrefoil Breeze-Block Balcony & Roof Parapets (4 Clean Objects!)
    # ------------------------------------------------------------------
    breeze_mats = [M["breeze_white"]]
    tiers = [
        ("LaCafe_Breeze_L2", cfg.Z_L2_SLAB - 0.014, cfg.Z_L2_PARAPET, 3),
        ("LaCafe_Breeze_L3", cfg.Z_L3_SLAB - 0.014, cfg.Z_L3_PARAPET, 3),
        ("LaCafe_Breeze_Roof", cfg.Z_ROOF_SLAB - 0.014, cfg.Z_ROOF_PARAPET, 3),
    ]
    for obj_name, z0, z1, rows in tiers:
        bm_b = bmesh.new()
        # Inset 8 mm inside slab outer edge (`BALC_FRONT_Y - 0.088`) -> authentic slab drip ledge & ZERO coplanar ZF!
        y_line = cfg.BALC_FRONT_Y - 0.088
        x_lo = cfg.BALC_X_MIN + 0.088
        x_hi = cfg.BALC_X_MAX - 0.088
        # Micro-beveled corner vertical solid stucco piers tying front & side returns cleanly
        for cx in (x_lo, x_hi):
            qf.add_box(bm_b, (cx, y_line, 0.5 * (z0 + z1)), (0.17, 0.17, (z1 - z0) + 0.004), mat_idx=0, bevel=0.008, bevel_segments=2)
        # Main Ocean Dr front quatrefoil breeze-block parapet run
        _add_mimo_breeze_panel(
            bm_b, Vector((x_lo + 0.07, y_line, 0.0)), Vector((x_hi - 0.07, y_line, 0.0)),
            z0, z1, depth=0.115, rows=rows, mat_idx=0, facing_axis="+Y",
        )
        # South (+X, 8th St) & North (-X) balcony return quatrefoil breeze panels wrapping back to building wall!
        for cx, f_ax in ((x_lo, "-X"), (x_hi, "+X")):
            _add_mimo_breeze_panel(
                bm_b, Vector((cx, cfg.BALC_WALL_Y - 0.04, 0.0)), Vector((cx, y_line - 0.07, 0.0)),
                z0, z1, depth=0.115, rows=rows, mat_idx=0, facing_axis=f_ax,
            )
        created.append(_finalize_clean(bm_b, obj_name, col_arch, breeze_mats, asset_set="arch_breeze", sharp_angle=35.0))

    # Ground-Floor Right/North Low Pierced Quatrefoil Breeze-Block Patio Screen Wall (tucked cleanly into -6.56 porch column -> ZERO ZF!)
    bm_bp = bmesh.new()
    z_p0 = cfg.Z_PATIO_DECK - 0.003
    z_p1 = cfg.Z_PATIO_DECK + 1.12
    y_pw = 3.66
    qf.add_box(bm_bp, (-0.85, y_pw, 0.5 * (z_p0 + z_p1)), (0.18, 0.18, (z_p1 - z_p0) + 0.004), mat_idx=0, bevel=0.008, bevel_segments=2)
    _add_mimo_breeze_panel(
        bm_bp, Vector((-6.44, y_pw, 0.0)), Vector((-0.93, y_pw, 0.0)),
        z_p0, z_p1, depth=0.115, rows=3, mat_idx=0, facing_axis="+Y",
    )
    registry.add(-3.70, y_pw, 0.45, "breeze_patio_wall")
    created.append(_finalize_clean(bm_bp, "LaCafe_Breeze_PatioWall", col_arch, breeze_mats, asset_set="arch_breeze"))

    return created


def build_awnings_and_signage(parent_col, M: dict) -> list[bpy.types.Object]:
    """Build scalloped forest-green 'La Cafe' awnings, 'the hotel @ 800' awning, corner badge & CAD sconces."""
    col_sig = qf.sub_collection("Signage_Awnings", parent_col)
    created: list[bpy.types.Object] = []

    mat_sig = [
        M["awning_green"],          # 0
        M["awning_front_graphic"],  # 1
        M["awning_side_graphic"],   # 2
        M["awning_tan"],            # 3
        M["awning_hotel_graphic"],  # 4
        M["bronze_frame"],          # 5
        M["sign_ada_graphic"],      # 6
        M["sign_badge_graphic"],    # 7
        M["brass"],                 # 8
    ]

    bm_aw = bmesh.new()
    # 1. Ocean Dr Front Forest-Green "La Cafe" Awnings (2 expansive awnings matching Ref 4 & Ref 1!)
    # Right/North hero awning (`X in [-6.45, -0.35]`, projecting forward cleanly from storefront)
    _add_scalloped_awning(
        bm_aw, -6.45, -0.32, cfg.STORE_Y + 0.06, 4.18, 3.24, 2.74, "+Y",
        mat_canvas=0, mat_graphic=1, mat_frame=5, has_graphic=True,
    )
    # Left/South hero awning (`X in [+0.32, +6.45]`, wrapping toward 8th St corner!)
    _add_scalloped_awning(
        bm_aw, 0.32, 6.45, cfg.STORE_Y + 0.06, 4.18, 3.24, 2.74, "+Y",
        mat_canvas=0, mat_graphic=1, mat_frame=5, has_graphic=True,
    )
    # 2. 8th St (+X) Side Facade Awnings (exact 4-awning rhythm from Ref 3!)
    # Wide corner "La Cafe" awning over main storefront windows
    _add_scalloped_awning(
        bm_aw, cfg.BLDG_X_MAX - 0.02, cfg.BLDG_X_MAX + 1.32, -1.15, 2.15, 3.20, 2.74, "+X",
        mat_canvas=0, mat_graphic=2, mat_frame=5, has_graphic=True,
    )
    # Middle two green dining window awnings
    _add_scalloped_awning(
        bm_aw, cfg.BLDG_X_MAX - 0.02, cfg.BLDG_X_MAX + 1.18, -3.28, -2.32, 3.16, 2.74, "+X",
        mat_canvas=0, mat_graphic=0, mat_frame=5, has_graphic=False,
    )
    _add_scalloped_awning(
        bm_aw, cfg.BLDG_X_MAX - 0.02, cfg.BLDG_X_MAX + 1.18, -5.80, -3.50, 3.16, 2.74, "+X",
        mat_canvas=0, mat_graphic=0, mat_frame=5, has_graphic=False,
    )
    # West tan "the hotel @ 800" entrance awning
    _add_scalloped_awning(
        bm_aw, cfg.BLDG_X_MAX - 0.02, cfg.BLDG_X_MAX + 1.12, -8.15, -6.78, 3.14, 2.72, "+X",
        mat_canvas=3, mat_graphic=4, mat_frame=5, has_graphic=True,
    )
    created.append(_finalize_clean(bm_aw, "LaCafe_Awnings", col_sig, mat_sig, asset_set="signage_awnings"))

    # 3. Exterior Signs (Hanging Round Corner "La Cafe" Badge + Blue ADA Plaque on 8th St Corner)
    bm_pl = bmesh.new()
    # Hanging circular corner emblem bracket at SE corner column (`(6.68, 3.62, 2.78)`)
    bx, by, bz = 6.96, 3.86, 2.76
    qf.add_cylinder(bm_pl, (6.58, 3.62, bz + 0.24), (bx + 0.10, by + 0.10, bz + 0.24), 0.015, 0.015, segs=16, mat_idx=5)
    qf.add_cylinder(bm_pl, (6.58, 3.62, bz - 0.14), (bx, by, bz + 0.22), 0.012, 0.012, segs=16, mat_idx=5)
    qf.add_cylinder(bm_pl, (bx, by, bz + 0.24), (bx, by, bz + 0.15), 0.010, 0.010, segs=14, mat_idx=8)
    # Double-sided graphic sign disc frame
    _add_graphic_quad_box(
        bm_pl, (bx, by, bz - 0.06), (0.44, 0.036, 0.44),
        rot_euler=(0.0, 0.0, math.radians(-45.0)),
        mat_front=7, mat_other=8, front_face="+Y",
    )
    # Blue ADA Entrance plaque mounted cleanly into 8th St corner column (`X = 6.80`)
    _add_graphic_quad_box(
        bm_pl, (cfg.BLDG_X_MAX + 0.008, 2.25, 1.38), (0.022, 0.22, 0.30),
        mat_front=6, mat_other=5, front_face="+X",
    )
    created.append(_finalize_clean(bm_pl, "LaCafe_ExteriorSigns", col_sig, mat_sig, asset_set="signage_awnings"))

    # 4. Import CAD Exterior Art Deco Brass Wall Sconces (flanking front porch columns!)
    sconce_glb = os.path.join(cfg.CAD_DIR, "cad_wall_sconce.glb")
    if os.path.isfile(sconce_glb):
        proto = _import_cad_clean(sconce_glb, "__proto_sconce", col_sig, [M["brass"]], asset_set="int_lighting")
        sconce_mesh = proto.data
        bpy.data.objects.remove(proto, do_unlink=True)
        for idx, (sx, sy, sz, yaw) in enumerate([
            (-2.25, cfg.STORE_Y + 0.165, 2.02, 0.0),
            (2.25, cfg.STORE_Y + 0.165, 2.02, 0.0),
            (cfg.BLDG_X_MAX - 0.005, -1.70, 2.08, -0.5 * math.pi),
            (cfg.BLDG_X_MAX - 0.005, -6.30, 2.08, -0.5 * math.pi),
        ]):
            ob_s = qf.spawn_instance(
                f"LaCafe_ExtSconce_{idx+1:02d}", sconce_mesh, col_sig,
                loc=(sx, sy, sz), rot=(0.0, 0.0, yaw), asset_set="int_lighting", instanced=True,
            )
            cfg.register_object_meta(ob_s, asset_set="int_lighting", sc_part=ob_s.name, instanced=True)
            created.append(ob_s)

    return created
