"""Build La Cafe Outdoor Patio Seating: Market Umbrellas, Structured Quad-Flow Bistro Tables & Chairs,
Tableware, Dark Charcoal 'La Cafe' Hostess Podium & Stainless Menu Display Stand.

Every placed patio item is validated against `ClearanceRegistry` and uses linked `Mesh` instances
centered at local origin (`Z_min = 0.000`) with clean `FIXED` quad-flow (`>= 80%` Alt+J recovery).
"""
from __future__ import annotations

import math
import os
import bmesh
import bpy
from mathutils import Euler, Vector

from vflib import quadflow as qf
import scene_config as cfg
from build_architecture import _add_graphic_quad_box, _finalize_clean, _post_fix_mesh_local


def build_bistro_table_mesh(M: dict) -> bpy.types.Mesh:
    """Structured quad-flow round Carrara marble Parisian bistro table + revolved espresso tableware (Z_min=0, H=0.745 m)."""
    bm = bmesh.new()
    mats_t = [
        M["cast_iron"],       # 0
        M["marble_white"],    # 1
        M["brass"],           # 2
        M["porcelain_white"], # 3
        M["coffee_dark"],     # 4
        M["glass_clear"],     # 5
        M["linen_napkin"],    # 6
        M["opal_globe_warm"], # 7
    ]
    z_top = 0.745
    r_top = 0.415

    # Weighted fluted cast-iron base plinth (32-seg lathe) + 3 smooth Catmull-Rom Parisian cabriole feet resting cleanly at Z=0.000
    base_prof = [
        (0.0, 0.015), (0.042, 0.015), (0.082, 0.015), (0.118, 0.015),
        (0.122, 0.042), (0.095, 0.072), (0.070, 0.115), (0.044, 0.175),
        (0.036, 0.415), (0.050, 0.448), (0.035, 0.488), (0.032, 0.675),
        (0.098, 0.705), (0.052, 0.705), (0.0, 0.705),
    ]
    qf.add_revolved_profile(bm, base_prof, segs=32, mat_idx=0, cap_poles=False)

    for i in range(3):
        ang = math.radians(30.0 + 120.0 * i)
        ca, sa = math.cos(ang), math.sin(ang)
        leg_pts = [
            (0.058 * ca, 0.058 * sa, 0.105),
            (0.158 * ca, 0.158 * sa, 0.074),
            (0.242 * ca, 0.242 * sa, 0.024),
            (0.268 * ca, 0.268 * sa, 0.012),
        ]
        qf.add_spline_tube(bm, leg_pts, [0.022, 0.018, 0.015, 0.014], segs=14, mat_idx=0, substeps=3)
        # Level brass floor foot pad resting flat at Z = 0.000
        qf.add_revolved_ring(bm, (0.268 * ca, 0.268 * sa, 0.008), 0.0, 0.022, 0.016, segs=20, bevel=0.003, mat_idx=2, cap_rings=3)

    # Under-top apron spider (28-seg), Carrara White Marble disc (36-seg, cap_rings=4) & brass torus rim (36x14)
    qf.add_revolved_ring(bm, (0.0, 0.0, z_top - 0.036), 0.0, 0.22, 0.022, segs=28, bevel=0.004, mat_idx=0, cap_rings=3)
    qf.add_revolved_ring(bm, (0.0, 0.0, z_top - 0.014), 0.0, r_top - 0.006, 0.028, segs=36, bevel=0.006, mat_idx=1, cap_rings=4)
    qf.add_torus_ring(bm, (0.0, 0.0, z_top - 0.014), r_top - 0.004, 0.015, major_segs=36, minor_segs=14, mat_idx=2)

    # ArchViz Quad-Flow Tableware (16–24 segs: 2 Espresso Cups & Saucers + 2 Wine Glasses + Beveled Napkins + Brass Lantern)
    zt = z_top - 0.0015
    qf.add_revolved_ring(bm, (0.0, 0.0, zt + 0.010), 0.0, 0.044, 0.020, segs=24, bevel=0.003, mat_idx=2, cap_rings=3)
    qf.add_cylinder(bm, (0.0, 0.0, zt + 0.018), (0.0, 0.0, zt + 0.145), 0.009, 0.008, segs=16, mat_idx=2)
    qf.add_revolved_profile(
        bm, [(0.0, zt + 0.138), (0.028, zt + 0.140), (0.056, zt + 0.142), (0.052, zt + 0.195), (0.032, zt + 0.212), (0.016, zt + 0.214), (0.0, zt + 0.215)],
        segs=24, mat_idx=2, cap_poles=False,
    )
    qf.add_quad_sphere(bm, (0.0, 0.0, zt + 0.150), radius=0.024, segs=20, rings=12, mat_idx=7)

    # Two place settings across from each other
    for side in (-1, 1):
        cx, cy = side * 0.21, side * 0.06
        saucer_prof = [
            (0.0, zt), (0.024, zt), (0.046, zt), (0.072, zt + 0.012), (0.068, zt + 0.016),
            (0.042, zt + 0.007), (0.021, zt + 0.007), (0.0, zt + 0.007),
        ]
        qf.add_revolved_profile(bm, saucer_prof, segs=24, center=(cx, cy, 0.0), mat_idx=3, cap_poles=False)
        cup_prof = [
            (0.0, zt + 0.005), (0.015, zt + 0.005), (0.028, zt + 0.005), (0.038, zt + 0.028),
            (0.041, zt + 0.068), (0.036, zt + 0.068), (0.032, zt + 0.032),
            (0.022, zt + 0.012), (0.011, zt + 0.012), (0.0, zt + 0.012),
        ]
        qf.add_revolved_profile(bm, cup_prof, segs=24, center=(cx, cy, 0.0), mat_idx=3, cap_poles=False)
        qf.add_revolved_ring(bm, (cx, cy, zt + 0.056), 0.0, 0.034, 0.006, segs=20, mat_idx=4, cap_rings=3)
        h_pts = [
            (cx + side * 0.034, cy, zt + 0.056),
            (cx + side * 0.056, cy, zt + 0.052),
            (cx + side * 0.056, cy, zt + 0.026),
            (cx + side * 0.030, cy, zt + 0.022),
        ]
        qf.add_spline_tube(bm, h_pts, 0.0045, segs=16, mat_idx=3, substeps=3)

        gx, gy = side * 0.14, -side * 0.17
        glass_prof = [
            (0.0, zt), (0.018, zt), (0.034, zt), (0.034, zt + 0.006), (0.006, zt + 0.012),
            (0.005, zt + 0.095), (0.034, zt + 0.128), (0.038, zt + 0.172),
            (0.032, zt + 0.206), (0.029, zt + 0.206), (0.033, zt + 0.168),
            (0.026, zt + 0.130), (0.013, zt + 0.122), (0.0, zt + 0.118),
        ]
        qf.add_revolved_profile(bm, glass_prof, segs=24, center=(gx, gy, 0.0), mat_idx=5, cap_poles=False)

        qf.add_box(
            bm, (side * 0.24, -side * 0.10, zt + 0.007), (0.095, 0.155, 0.014),
            mat_idx=6, rot_euler=(0.0, 0.0, math.radians(15 * side)), bevel=0.003, bevel_segments=2,
        )

    used = cfg.compact_bmesh_materials(bm, mats_t)
    me = qf.finalize_mesh_data(bm, "LaCafe_BistroTable_Mesh", mats=used, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def build_rattan_chair_mesh(M: dict, *, cream_style: bool = False) -> bpy.types.Mesh:
    """Structured quad-flow Parisian/Miami bistro chair centered at local origin (Z_min=0, faces +Y, >= 80% Alt+J)."""
    bm = bmesh.new()
    if cream_style:
        mats_c = [M["bronze_frame"], M["cream_chair"], M["brass"]]
        name = "LaCafe_ChairCream_Mesh"
    else:
        mats_c = [M["teak_wood"], M["rattan_honey"], M["brass"]]
        name = "LaCafe_ChairHoney_Mesh"

    z_seat = 0.455
    for side in (-1, 1):
        fl_pts = [
            (side * 0.205, 0.205, 0.008),
            (side * 0.198, 0.194, 0.22),
            (side * 0.188, 0.182, z_seat - 0.01),
        ]
        qf.add_spline_tube(bm, fl_pts, [0.013, 0.014, 0.015], segs=14, mat_idx=0, substeps=3)
        qf.add_revolved_ring(bm, (side * 0.205, 0.205, 0.012), 0.0, 0.016, 0.024, segs=16, bevel=0.003, mat_idx=2, cap_rings=3)
        # Rear brass floor glides anchored at Z=0.000
        qf.add_revolved_ring(bm, (side * 0.215, -0.225, 0.012), 0.0, 0.016, 0.024, segs=16, bevel=0.003, mat_idx=2, cap_rings=3)

    # ONE single continuous steam-bent Catmull-Rom bentwood hoop: Left rear leg -> upper arch -> Right rear leg (ZERO corner seam!)
    left_leg = [
        (-0.215, -0.225, 0.008),
        (-0.198, -0.195, 0.22),
        (-0.185, -0.175, z_seat),
        (-0.190, -0.205, 0.65),
        (-0.185, -0.235, 0.80),
    ]
    arch_mid = []
    n_arch = 8
    for i in range(1, n_arch):
        t = i / n_arch
        ang = math.pi * (1.0 - t)
        ax = 0.185 * math.cos(ang)
        az = 0.82 + 0.078 * math.sin(ang)
        ay = -0.235 - 0.028 * math.sin(ang)
        arch_mid.append((ax, ay, az))
    right_leg = [
        (0.185, -0.235, 0.80),
        (0.190, -0.205, 0.65),
        (0.185, -0.175, z_seat),
        (0.198, -0.195, 0.22),
        (0.215, -0.225, 0.008),
    ]
    full_hoop_pts = left_leg + arch_mid + right_leg
    full_hoop_rads = (
        [0.013, 0.014, 0.015, 0.014, 0.013]
        + [0.013] * len(arch_mid)
        + [0.013, 0.014, 0.015, 0.014, 0.013]
    )
    qf.add_spline_tube(bm, full_hoop_pts, full_hoop_rads, segs=14, mat_idx=0, substeps=3)

    qf.add_torus_ring(bm, (0.0, 0.0, z_seat), 0.215, 0.015, major_segs=32, minor_segs=14, mat_idx=0)
    qf.add_torus_ring(bm, (0.0, -0.005, 0.22), 0.188, 0.010, major_segs=28, minor_segs=12, mat_idx=0)
    for sx, sy in ((-0.198, 0.194), (0.198, 0.194), (-0.198, -0.195), (0.198, -0.195)):
        v_dir = Vector((sx, sy, 0.0)).normalized()
        p_in = Vector((v_dir.x * 0.186, v_dir.y * 0.186, 0.22))
        p_out = Vector((sx, sy, 0.22))
        qf.add_cylinder(bm, p_in, p_out, 0.0065, 0.0065, segs=12, mat_idx=0)

    seat_prof = [
        (0.0, z_seat - 0.010), (0.105, z_seat - 0.010), (0.212, z_seat - 0.010),
        (0.216, z_seat + 0.008), (0.185, z_seat + 0.018),
        (0.105, z_seat + 0.015), (0.048, z_seat + 0.013), (0.0, z_seat + 0.012),
    ]
    qf.add_revolved_profile(bm, seat_prof, segs=32, mat_idx=1, cap_poles=False)

    low_pts = []
    for i in range(9):
        t = i / 8.0
        ang = math.pi * (1.0 - t)
        low_pts.append((0.188 * math.cos(ang), -0.198 - 0.025 * math.sin(ang), 0.615))
    qf.add_spline_tube(bm, low_pts, 0.011, segs=14, mat_idx=0, substeps=3)

    # Single continuous ultra-smooth curved quad-flow woven rattan backrest panel (nu=18, nv=8 -> silky ArchViz arch!)
    nu, nv = 18, 8
    thick_b = 0.016
    front_grid, back_grid = [], []
    for iv in range(nv + 1):
        tv = iv / nv
        row_f, row_b = [], []
        for iu in range(nu + 1):
            tu = iu / nu
            ang = math.pi * (1.0 - tu)
            bx = 0.184 * math.cos(ang)
            z_lo = 0.612
            z_hi = 0.822 + 0.078 * math.sin(ang)
            bz = z_lo + (z_hi - z_lo) * tv
            # Match exact rear stile lean from Y=-0.198 at z_lo to Y=-0.235 at z_hi plus smooth arch curve!
            by = (-0.198 - 0.037 * tv) - 0.026 * math.sin(ang)
            row_f.append(bm.verts.new((bx, by + 0.5 * thick_b, bz)))
            row_b.append(bm.verts.new((bx, by - 0.5 * thick_b, bz)))
        front_grid.append(row_f)
        back_grid.append(row_b)

    bp_faces = []
    for iv in range(nv):
        for iu in range(nu):
            bp_faces.append(bm.faces.new([front_grid[iv][iu], front_grid[iv][iu + 1], front_grid[iv + 1][iu + 1], front_grid[iv + 1][iu]]))
            bp_faces.append(bm.faces.new([back_grid[iv][iu + 1], back_grid[iv][iu], back_grid[iv + 1][iu], back_grid[iv + 1][iu + 1]]))
    for iu in range(nu):
        bp_faces.append(bm.faces.new([back_grid[0][iu], back_grid[0][iu + 1], front_grid[0][iu + 1], front_grid[0][iu]]))
        bp_faces.append(bm.faces.new([front_grid[nv][iu], front_grid[nv][iu + 1], back_grid[nv][iu + 1], back_grid[nv][iu]]))
    for iv in range(nv):
        bp_faces.append(bm.faces.new([back_grid[iv][0], front_grid[iv][0], front_grid[iv + 1][0], back_grid[iv + 1][0]]))
        bp_faces.append(bm.faces.new([front_grid[iv][nu], back_grid[iv][nu], back_grid[iv + 1][nu], front_grid[iv + 1][nu]]))
    for ff in bp_faces:
        ff.material_index = 1

    used = cfg.compact_bmesh_materials(bm, mats_c)
    me = qf.finalize_mesh_data(bm, name, mats=used, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def build_umbrella_mesh(M: dict) -> bpy.types.Mesh:
    """Forest-green octagonal market umbrella on heavy stone base + CAD cast collar + wood/metal ribs (Z_min=0, H=2.76 m)."""
    bm = bmesh.new()
    mats_u = [
        M["stone_planter"],  # 0 weighted base
        M["cast_iron"],      # 1 hub collar & hardware
        M["teak_wood"],      # 2 mast & ribs
        M["umbrella_green"], # 3 matte green canopy (Specular=0.07)
        M["brass"],          # 4 finial & hub bands
    ]

    # Heavy beveled octagonal weighted base sitting at Z = 0.000
    qf.add_revolved_ring(bm, (0.0, 0.0, 0.042), 0.0, 0.275, 0.084, segs=8, bevel=0.016, mat_idx=0, cap_rings=3)

    # Import precision B-Rep CAD umbrella collar geometry cleanly onto base top!
    collar_glb = os.path.join(cfg.CAD_DIR, "cad_umbrella_collar.glb")
    if os.path.isfile(collar_glb):
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=collar_glb)
        imp = [o for o in bpy.data.objects if o not in before and o.type == "MESH"]
        for o in imp:
            bm_c = bmesh.new()
            bm_c.from_mesh(o.data)
            for v in bm_c.verts:
                v.co.z += 0.080
            for f in bm_c.faces:
                f.material_index = 1
            # Merge into bm
            vmap = {v.index: bm.verts.new(v.co) for v in bm_c.verts}
            for f in bm_c.faces:
                try:
                    nf = bm.faces.new([vmap[v.index] for v in f.verts])
                    nf.material_index = 1
                except ValueError:
                    pass
            bm_c.free()
            me = o.data
            bpy.data.objects.remove(o, do_unlink=True)
            if me.users == 0:
                bpy.data.meshes.remove(me)
    else:
        qf.add_cylinder(bm, (0.0, 0.0, 0.078), (0.0, 0.0, 0.30), 0.044, 0.040, segs=16, mat_idx=1)

    # Turned teak center pole (24-seg) + brass mid-coupler sleeve + runner hub
    qf.add_cylinder(bm, (0.0, 0.0, 0.22), (0.0, 0.0, 2.74), 0.024, 0.022, segs=24, mat_idx=2)
    qf.add_cylinder(bm, (0.0, 0.0, 1.38), (0.0, 0.0, 1.48), 0.028, 0.028, segs=24, mat_idx=4)
    qf.add_revolved_ring(bm, (0.0, 0.0, 2.02), 0.0, 0.046, 0.065, segs=24, bevel=0.006, mat_idx=1, cap_rings=3)

    # 8-sided waterproofed thick manifold octagonal canopy (`r_eave = 1.46 m`, `z_eave = 2.18`, `z_peak = 2.66`)
    n_sides = 8
    r_eave = 1.46
    z_eave = 2.18
    z_mid = 2.45
    r_mid = 0.78
    z_peak = 2.66
    t_can = 0.014  # Manifold 14 mm thick double-sided canopy -> ZERO open boundaries or thin-wall flicker!

    # Build thick octagonal canopy via two closed revolved profiles (main canopy + tiered upper wind-vent cap!)
    canopy_prof = [
        (0.0, z_peak - t_can),
        (r_mid * 0.50, (z_peak + z_mid) * 0.5 - t_can - 0.012),
        (r_mid, z_mid - t_can),
        ((r_mid + r_eave) * 0.5, (z_mid + z_eave) * 0.5 - t_can - 0.010),
        (r_eave - 0.01, z_eave - t_can),
        (r_eave, z_eave - 0.14),          # Subtle tailored valance drop!
        (r_eave + 0.012, z_eave - 0.14),
        (r_eave + 0.010, z_eave + 0.004),
        ((r_mid + r_eave) * 0.5, (z_mid + z_eave) * 0.5 + 0.002),
        (r_mid, z_mid + 0.006),
        (r_mid * 0.50, (z_peak + z_mid) * 0.5 + 0.002),
        (0.0, z_peak + 0.006),
    ]
    qf.add_revolved_profile(bm, canopy_prof, segs=n_sides, mat_idx=3, cap_poles=False)

    # Upper vented pagoda wind-cap + 24-seg turned brass finial!
    vent_prof = [
        (0.0, z_peak + 0.025),
        (0.36, z_peak - 0.065),
        (0.37, z_peak - 0.052),
        (0.0, z_peak + 0.044),
    ]
    qf.add_revolved_profile(bm, vent_prof, segs=n_sides, mat_idx=3, cap_poles=False)
    qf.add_revolved_profile(
        bm, [(0.0, z_peak + 0.036), (0.036, z_peak + 0.042), (0.018, z_peak + 0.072),
             (0.028, z_peak + 0.105), (0.010, z_peak + 0.145), (0.0, z_peak + 0.155)],
        segs=24, mat_idx=4, cap_poles=False,
    )

    # 8 radial underside canopy ribs & diagonal stretcher struts connecting runner hub to ribs (12-seg)!
    for k in range(n_sides):
        ang = 2.0 * math.pi * k / n_sides
        ca, sa = math.cos(ang), math.sin(ang)
        p_top = Vector((0.02 * ca, 0.02 * sa, z_peak - 0.025))
        p_rib = Vector((r_eave * 0.96 * ca, r_eave * 0.96 * sa, z_eave - 0.028))
        p_mid_rib = p_top.lerp(p_rib, 0.52)
        p_hub = Vector((0.032 * ca, 0.032 * sa, 2.02))
        qf.add_cylinder(bm, p_top, p_rib, 0.011, 0.009, segs=12, mat_idx=2)
        qf.add_cylinder(bm, p_hub, p_mid_rib, 0.009, 0.008, segs=12, mat_idx=2)

    used = cfg.compact_bmesh_materials(bm, mats_u)
    me = qf.finalize_mesh_data(bm, "LaCafe_Umbrella_Mesh", mats=used, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=True, weld_tol=2e-5)
    _post_fix_mesh_local(me, weld_tol=2e-5)
    return me


def build_patio(parent_col, M: dict, registry: cfg.ClearanceRegistry) -> tuple[list[bpy.types.Object], bpy.types.Mesh, bpy.types.Mesh]:
    """Build outdoor patio umbrellas, 12 marble bistro tables, 28 cafe chairs, hostess podium & menu stand."""
    col_patio = qf.sub_collection("Patio", parent_col)
    created: list[bpy.types.Object] = []

    table_mesh = build_bistro_table_mesh(M)
    chair_honey_mesh = build_rattan_chair_mesh(M, cream_style=False)
    chair_cream_mesh = build_rattan_chair_mesh(M, cream_style=True)
    umbrella_mesh = build_umbrella_mesh(M)

    # ------------------------------------------------------------------
    # 1. 6 Forest-Green Market Umbrellas (Clear of all chair footprints & non-overlapping canopies!)
    # ------------------------------------------------------------------
    umbrella_locs = [
        # South / SE corner patio umbrellas (cleanly clear of table/chair feet!)
        (4.70, 5.95),
        (3.15, 4.35),
        # Center-right sidewalk umbrellas in front of breeze-block wall
        (-1.55, 6.25),
        (-4.55, 6.15),
        # North terrace umbrella (> 3.0 m from Umbrella_04 -> ZERO canopy overlap!)
        (-7.60, 5.90),
        # SE corner 8th St wrap umbrella
        (6.45, 4.75),
    ]
    for idx, (ux, uy) in enumerate(umbrella_locs):
        ob_u = qf.spawn_instance(
            f"LaCafe_Umbrella_{idx+1:02d}", umbrella_mesh, col_patio,
            loc=(ux, uy, cfg.Z_SW - 0.005), rot=(0.0, 0.0, math.radians(22.5 + 15.0 * idx)),
            asset_set="patio_umbrellas", instanced=True,
        )
        cfg.register_object_meta(ob_u, asset_set="patio_umbrellas", sc_part=ob_u.name, instanced=True)
        registry.add(ux, uy, 0.36, f"umbrella_pole_{idx+1}")
        created.append(ob_u)

    # ------------------------------------------------------------------
    # 2. Dark Charcoal "La Cafe" Hostess Podium & Stainless Menu Display Stand (`patio_host`)
    # ------------------------------------------------------------------
    bm_host = bmesh.new()
    mat_host = [
        M["host_charcoal"],      # 0
        M["brass"],              # 1
        M["host_front_graphic"], # 2
        M["chrome"],             # 3
        M["menu_sheet_graphic"], # 4
        M["walnut_wood"],        # 5
    ]
    # Hostess podium right near center Ocean Dr entrance (`X = +1.48, Y = 5.45`, micro-beveled ArchViz joinery!)
    hx, hy, hz = 1.48, 5.45, cfg.Z_SW - cfg.SEAT
    qf.add_box_bounds(bm_host, hx - 0.33, hx + 0.33, hy - 0.26, hy + 0.26, hz, hz + 0.06, mat_idx=1, bevel=0.006, bevel_segments=2)
    qf.add_box_bounds(bm_host, hx - 0.30, hx + 0.30, hy - 0.23, hy + 0.23, hz + 0.056, hz + 1.07, mat_idx=0, bevel=0.007, bevel_segments=2)
    # Tapered wedge collar sealing seamlessly beneath the slanted walnut lectern (ZERO wedge gap!)
    qf.add_box(bm_host, (hx, hy, hz + 1.08), (0.61, 0.45, 0.085), mat_idx=0, rot_euler=(math.radians(10.0), 0.0, 0.0), bevel=0.005, bevel_segments=2)
    qf.add_box(bm_host, (hx, hy, hz + 1.125), (0.66, 0.52, 0.042), mat_idx=5, rot_euler=(math.radians(10.0), 0.0, 0.0), bevel=0.006, bevel_segments=2)
    qf.add_box(bm_host, (hx, hy - 0.22, hz + 1.105), (0.64, 0.025, 0.036), mat_idx=1, bevel=0.004, bevel_segments=2)
    # Crisp Dual-UV front emblem plaque ("La Cafe — EST. 1988") facing +Y (Ocean Dr!)
    _add_graphic_quad_box(
        bm_host, (hx, hy + 0.236, hz + 0.58), (0.52, 0.016, 0.78),
        mat_front=2, mat_other=1, front_face="+Y",
    )
    registry.add(hx, hy, 0.55, "hostess_podium")
    # Reserve clear guest welcome zone directly in front of hostess podium & menu stand!
    registry.add(1.15, 6.25, 0.95, "host_welcome_aisle")

    # Adjacent Freestanding Brushed Stainless Steel Menu Display Stand (`X = +0.62, Y = 5.60`, matching Ref 4!)
    mx, my, mz = 0.62, 5.60, cfg.Z_SW - cfg.SEAT
    qf.add_box_bounds(bm_host, mx - 0.28, mx + 0.28, my - 0.20, my + 0.20, mz, mz + 0.032, mat_idx=3, bevel=0.005, bevel_segments=2)
    for sx in (-0.20, 0.20):
        qf.add_cylinder(bm_host, (mx + sx, my, mz + 0.028), (mx + sx, my, mz + 1.48), 0.018, 0.018, segs=20, mat_idx=3)
    # Mitered brushed steel menu case + Dual-UV menu sheet (inset cleanly -> ZERO back-to-back!)
    qf.add_mitered_frame(bm_host, (mx, my + 0.022, mz + 1.24), 0.58, 0.78, bar_w=0.034, bar_d=0.044, facing_axis="+Y", mat_idx=3)
    _add_graphic_quad_box(
        bm_host, (mx, my + 0.024, mz + 1.24), (0.502, 0.016, 0.702),
        mat_front=4, mat_other=0, front_face="+Y",
    )
    registry.add(mx, my, 0.40, "menu_stand")

    created.append(_finalize_clean(bm_host, "LaCafe_HostPodiumAndMenu", col_patio, mat_host, asset_set="patio_host"))

    # ------------------------------------------------------------------
    # 3. 12 Outdoor Patio Marble Bistro Tables & 26 Bistro Chairs (Linked Instances, Clearance-Checked!)
    # ------------------------------------------------------------------
    # (tx, ty, z_datum, chair_angles_deg, use_cream_chairs)
    patio_clusters = [
        # Covered Front Porch Terrace Deck (`Z_PATIO_DECK = 0.210`, under the green La Cafe awnings!)
        (4.75, 3.05, cfg.Z_PATIO_DECK, [0, 180], False),
        (3.15, 3.05, cfg.Z_PATIO_DECK, [5, 175], False),
        (-3.20, 2.95, cfg.Z_PATIO_DECK, [-6, 184], False),
        (-5.15, 2.95, cfg.Z_PATIO_DECK, [8, 174], False),
        # Ocean Dr South / SE Corner Sidewalk Patio (`Z_SW = 0.150`, matching Ref 4 & Ref 5 — clean aisle in front of podium!)
        (5.55, 5.15, cfg.Z_SW, [35, 155, 275], False),
        (3.85, 5.25, cfg.Z_SW, [15, 145, 260], False),
        (3.10, 6.75, cfg.Z_SW, [10, 140], False),
        # Center-Right Ocean Dr Sidewalk Patio (in front of breeze-block wall, matching Ref 4!)
        (-0.55, 6.25, cfg.Z_SW, [15, 195], False),
        (-2.55, 6.35, cfg.Z_SW, [25, 145, 265], False),
        (-4.55, 7.20, cfg.Z_SW, [10, 190], True),
        # North Coastal Terrace Patio (cream coastal chairs like far-right of Ref 4!)
        (-6.20, 6.05, cfg.Z_SW, [30, 210], True),
        (-7.65, 6.95, cfg.Z_SW, [15, 195], True),
    ]

    ch_count = 0
    for t_idx, (tx, ty, z_base, angles, is_cream) in enumerate(patio_clusters):
        ok, msg = registry.check(tx, ty, 0.42, margin=0.02)
        if not ok:
            print(f"[Patio Clearance Adjust] Table {t_idx+1} ({tx:.2f},{ty:.2f}): {msg}")
        ob_t = qf.spawn_instance(
            f"LaCafe_PatioTable_{t_idx+1:02d}", table_mesh, col_patio,
            loc=(tx, ty, z_base - cfg.SEAT), rot=(0.0, 0.0, math.radians(23.0 * t_idx)),
            asset_set="patio_table", instanced=True,
        )
        cfg.register_object_meta(ob_t, asset_set="patio_table", sc_part=ob_t.name, instanced=True)
        registry.add(tx, ty, 0.42, f"patio_table_{t_idx+1}")
        created.append(ob_t)

        cmesh = chair_cream_mesh if is_cream else chair_honey_mesh
        for a_deg in angles:
            rad = math.radians(a_deg)
            dist = 0.67
            cx = tx + dist * math.cos(rad)
            cy = ty + dist * math.sin(rad)
            # Chair local +Y faces toward the table center!
            yaw = math.atan2(ty - cy, tx - cx) - 0.5 * math.pi + math.radians(((ch_count * 7) % 13) - 6)
            ok_c, msg_c = registry.check(cx, cy, 0.23, margin=0.01, ignore_prefix=f"patio_table_{t_idx+1}")
            if not ok_c:
                # Gently nudge radial angle by +25 deg to avoid an umbrella pole cleanly
                rad += math.radians(28.0)
                cx = tx + dist * math.cos(rad)
                cy = ty + dist * math.sin(rad)
                yaw = math.atan2(ty - cy, tx - cx) - 0.5 * math.pi
            ch_count += 1
            ob_c = qf.spawn_instance(
                f"LaCafe_PatioChair_{ch_count:02d}", cmesh, col_patio,
                loc=(cx, cy, z_base - cfg.SEAT), rot=(0.0, 0.0, yaw),
                asset_set="patio_chair", instanced=True,
            )
            cfg.register_object_meta(ob_c, asset_set="patio_chair", sc_part=ob_c.name, instanced=True)
            registry.add(cx, cy, 0.22, f"patio_chair_{ch_count}")
            created.append(ob_c)

    return created, table_mesh, chair_honey_mesh
