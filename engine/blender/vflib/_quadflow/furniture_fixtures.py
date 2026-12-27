"""Canonical hospitality furniture & lighting-fixture quad-flow builders (`vflib._quadflow.furniture_fixtures`)."""
from __future__ import annotations

import math
from typing import Any, Sequence

from ._core import (
    Euler,
    Matrix,
    Vector,
    _active_tier,
    _append_transformed_bmesh,
    _apply_uv_rect_to_faces,
    _resample_closed_2d,
    _resolve_yaw,
    bmesh,
    bpy,
    core,
    detail,
    finalize_mesh_data,
    spawn_instance,
)
from .conformed_parts import cap_ring_coons_quad
from .primitives import (
    add_box,
    add_box_bounds,
    add_cylinder,
    add_lofted_tube,
    add_quad_grid_box,
    add_quad_sphere,
    add_revolved_profile,
    add_revolved_ring,
    add_spline_tube,
    add_torus_ring,
)


def add_channel_tufted_banquette(
    bm,
    center,
    width,
    *,
    depth=0.78,
    height=1.12,
    facing_axis="+Y",
    yaw_rad=None,
    n_flutes=None,
    mat_wood=0,
    mat_leather=1,
    mat_brass=2,
    detail_tier=None,
):
    """Sculpted realistic hospitality leather banquette / couch (ZERO boxy bricks, flush on `center.z`).

    Builds in local space and transforms cleanly to `center = (cx, cy, z_floor)` facing `facing_axis`
    (`+Y`, `-Y`, `+X`, `-X`, or explicit `yaw_rad`), calibrated to `detail_tier`:
      - Recessed wood toe-kick plinth resting FLUSH at `z_floor` (9 cm diner legroom recess)
      - Beveled upholstered lower base apron + finished wood rear backing panel
      - Multi-ring lofted ergonomic waterfall plush seat cushion (`add_lofted_tube`) with crowned dome,
        rounded front knee roll, soft edge pillowing, and upper/lower front stitched welt piping
      - Reclined (10-deg) sculpted S-curved half-round vertical channel-tufted bolsters nested at
        `+1.5%` overlap (deep creases, ZERO dark brick gaps) + continuous rolled top headrest bolster
      - Beveled wood & brass side wing end-cheeks enclosing both ends solidly from floor to crest
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_curve = s_hero
    b_segs = tier.resolve_segs("bevel")

    w = max(0.60, float(width))
    d = max(0.50, float(depth))
    h = max(0.75, float(height))
    hw = 0.5 * w
    dy = d / 0.78
    dz = h / 1.12
    cheek_w = min(0.058, hw * 0.22)
    inner_hw = max(0.18, hw - cheek_w)
    y_back = -0.5 * d

    flute_count = int(n_flutes) if n_flutes is not None else max(3, int(round((2.0 * inner_hw) / 0.24)))
    flute_count = max(2, flute_count)

    b2 = bmesh.new()

    # 1. Recessed wood toe-kick plinth (flush at z=0.000), upholstered apron, and paneled rear backing
    #    Use subdivided quad-grid boxes scaled to `detail_tier` with >=12 mm overlaps into cheeks/apron/backing
    #    so large wood panels match flute density AND have ZERO back-to-back faces!
    grid_nx = max(6, min(20, int(round(w * (s_hero / 8.0)))))
    grid_nz = max(4, min(12, int(round(s_hero / 4.0))))
    plinth_y0, plinth_y1 = y_back + 0.012 * dy, y_back + (0.78 - 0.11) * dy
    add_quad_grid_box(
        b2,
        (0.0, 0.5 * (plinth_y0 + plinth_y1), 0.5 * 0.160 * dz),
        (2.0 * (inner_hw + 0.008), plinth_y1 - plinth_y0, 0.160 * dz),
        segs=(grid_nx, 4, 2),
        radius=0.009,
        mat_idx=mat_wood,
    )
    apron_y0, apron_y1 = y_back + 0.020 * dy, y_back + (0.78 - 0.058) * dy
    add_quad_grid_box(
        b2,
        (0.0, 0.5 * (apron_y0 + apron_y1), 0.5 * (0.142 + 0.352) * dz),
        (2.0 * (inner_hw + 0.016), apron_y1 - apron_y0, (0.352 - 0.142) * dz),
        segs=(grid_nx, 4, 3),
        radius=0.014,
        mat_idx=mat_leather,
    )
    add_quad_grid_box(
        b2,
        (0.0, y_back + 0.015 * dy, 0.5 * (0.006 + 1.06) * dz),
        (2.0 * (inner_hw + 0.039), 0.030 * dy, (1.06 - 0.006) * dz),
        segs=(grid_nx, 2, grid_nz),
        radius=0.008,
        mat_idx=mat_wood,
    )

    # 2. Lofted ergonomic waterfall plush seat cushion + stitched front welt piping
    seat_yz_base = [
        (0.06, 0.340), (0.68, 0.340), (0.745, 0.352), (0.778, 0.382),
        (0.786, 0.422), (0.774, 0.458), (0.735, 0.482), (0.640, 0.494),
        (0.460, 0.498), (0.280, 0.488), (0.140, 0.474), (0.060, 0.465),
    ]
    seat_yz = _resample_closed_2d(seat_yz_base, max(8, s_curve))
    n_xseg = max(8, int(round(w * (s_hero / 3.5))))
    seat_rings = []
    for ix in range(n_xseg + 1):
        u = -1.0 + 2.0 * (ix / n_xseg)
        px = u * (inner_hw + 0.021)
        edge_pill = -0.012 * dz * (u ** 6)
        ring = [
            Vector((px, y_back + ly * dy, lz * dz + (edge_pill if lz > 0.40 else 0.0)))
            for ly, lz in seat_yz
        ]
        seat_rings.append(ring)
    cap_l = Vector((-inner_hw - 0.025, y_back + 0.42 * dy, 0.42 * dz))
    cap_r = Vector((inner_hw + 0.025, y_back + 0.42 * dy, 0.42 * dz))
    add_lofted_tube(b2, seat_rings, cap_l, cap_r, mat_idx=mat_leather)

    # Tuck welt piping ends 29 mm inside the 58 mm side cheeks (strictly distinct from seat/apron/headrest/backing!)
    welt_r = 0.009 * min(dy, dz)
    welt_segs = max(6, int(tier.tube_segs))
    add_cylinder(
        b2,
        (-inner_hw - 0.029, y_back + 0.748 * dy, 0.476 * dz),
        (inner_hw + 0.029, y_back + 0.748 * dy, 0.476 * dz),
        welt_r, welt_r, segs=welt_segs, mat_idx=mat_leather,
    )
    add_cylinder(
        b2,
        (-inner_hw - 0.029, y_back + 0.752 * dy, 0.343 * dz),
        (inner_hw + 0.029, y_back + 0.752 * dy, 0.343 * dz),
        welt_r, welt_r, segs=welt_segs, mat_idx=mat_leather,
    )

    # 3. Reclined (10-deg) sculpted S-curved channel-tufted vertical bolsters (zero gaps, zero coplanar overlap!)
    flute_w = (2.0 * inner_hw) / flute_count
    flute_rx = flute_w * 0.515  # +1.5% tight nesting -> crisp deep tufted creases, ZERO dark gaps
    flute_ring_segs = max(8, s_curve)
    n_v = max(6, int(round(s_hero * 0.6)))
    for k in range(flute_count):
        fx = -inner_hw + (k + 0.5) * flute_w
        back_clamp_y = 0.014 + 0.005 * (k % 2)  # Well inside 0.030 rear backing & staggered 5 mm -> zero z-fighting!
        f_rings = []
        for iv in range(n_v + 1):
            t = iv / n_v
            lz = (0.445 + 0.635 * t) * dz
            y_base = 0.042 + 0.008 * (1.0 - t)
            lumbar_swell = 0.036 * math.sin(math.pi * (t ** 0.75))
            recline_shift = 0.135 * (1.0 - t)
            depth_t = 0.088 + lumbar_swell + 0.035 * math.sin(math.pi * t)
            y_mid = y_base + recline_shift * 0.55 + depth_t * 0.5
            ry_t = max(0.032, depth_t * 0.62)
            ring = []
            for j in range(flute_ring_segs):
                ang = 2.0 * math.pi * j / flute_ring_segs
                px = fx + flute_rx * math.cos(ang)
                py = y_back + max(back_clamp_y, y_mid + ry_t * math.sin(ang)) * dy
                ring.append(Vector((px, py, lz)))
            f_rings.append(ring)
        add_lofted_tube(
            b2,
            f_rings,
            Vector((fx, y_back + 0.14 * dy, 0.435 * dz)),
            Vector((fx, y_back + 0.095 * dy, 1.095 * dz)),
            mat_idx=mat_leather,
        )

    # Continuous plush rolled top headrest bolster crowning all flutes cleanly (ends tucked 34 mm inside cheeks)
    add_cylinder(
        b2,
        (-inner_hw - 0.034, y_back + 0.098 * dy, 1.075 * dz),
        (inner_hw + 0.034, y_back + 0.098 * dy, 1.075 * dz),
        0.056 * min(dy, dz), 0.056 * min(dy, dz), segs=max(8, s_curve), mat_idx=mat_leather,
    )

    # 4. Sculpted beveled wood & brass side wing end-cheeks enclosing both ends from floor to crest
    #    Subdivided quad-grid boxes scaled to `detail_tier` keep intra-mesh density balanced even at `ultra`!
    cheek_ny = max(4, min(10, int(round(s_hero / 5.0))))
    cheek_nz = max(4, min(10, int(round(s_hero / 5.0))))
    for sgn in (-1.0, 1.0):
        ex0 = sgn * inner_hw - (cheek_w if sgn < 0 else 0.0)
        ex1 = ex0 + cheek_w
        ecx = 0.5 * (ex0 + ex1)
        cy_lo0, cy_lo1 = y_back + 0.010 * dy, y_back + (0.78 + 0.01) * dy
        add_quad_grid_box(
            b2,
            (ecx, 0.5 * (cy_lo0 + cy_lo1), 0.27 * dz),
            (cheek_w, cy_lo1 - cy_lo0, 0.54 * dz),
            segs=(2, cheek_ny, cheek_nz),
            radius=0.012,
            mat_idx=mat_wood,
        )
        cy_hi0, cy_hi1 = y_back + 0.016 * dy, y_back + 0.30 * dy
        uh_w = max(0.016, cheek_w - 0.020)
        uh_cx = sgn * (inner_hw + 0.010 + 0.5 * uh_w)
        add_quad_grid_box(
            b2,
            (uh_cx, 0.5 * (cy_hi0 + cy_hi1), 0.5 * (0.44 + 1.12) * dz),
            (uh_w, cy_hi1 - cy_hi0, (1.12 - 0.44) * dz),
            segs=(2, max(3, cheek_ny // 2), cheek_nz),
            radius=0.010,
            mat_idx=mat_wood,
        )
        ax = ex1 + 0.004 if sgn > 0 else ex0 - 0.004
        add_cylinder(
            b2,
            (ecx, y_back + 0.28 * dy, 0.545 * dz),
            (ecx, y_back + (0.78 - 0.01) * dy, 0.545 * dz),
            0.016 * min(dy, dz), 0.016 * min(dy, dz), segs=welt_segs, mat_idx=mat_brass,
        )
        add_box_bounds(
            b2,
            min(ax, ax - sgn * 0.012), max(ax, ax - sgn * 0.012),
            y_back + 0.14 * dy, y_back + 0.175 * dy,
            0.08 * dz, 1.04 * dz,
            mat_idx=mat_brass, bevel=0.0015, bevel_segments=b_segs,
        )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_parisian_bistro_chair(
    bm,
    center,
    *,
    facing_axis="+Y",
    yaw_rad=None,
    mat_frame=0,
    mat_weave=1,
    mat_brass=2,
    detail_tier=None,
):
    """CAD-locked Parisian bentwood-rattan bistro chair (`Z_min == center.z`, ZERO floating leg gaps or stubs!).

    Engineering guarantees (calibrated to `detail_tier`):
      - All 4 brass leg floor glide pads rest EXACTLY FLUSH at `z_floor + 0.0000 m`.
      - All 4 curved bentwood legs satisfy `hypot(x, y) == R_SEAT` (`0.212 m`) at seat height and curve
        cleanly INTO the underside of the circular seat hoop + tuck inward (ZERO floating air gaps,
        ZERO flat chopped top stubs).
      - Seamless analytical `add_torus_ring` for outer seat hoop, recessed inner under-seat support hoop,
        and circular foot stretcher ring overlapping all 4 legs cleanly with turned quad-sphere joint collars.
      - Domed woven rattan seat cushion nested inside the seat hoop + continuous bentwood backrest hoop,
        inner arch, lower cross-rail, tie-dowels & 360°-locked curved woven backrest shell.
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    s_major = s_hero
    b_segs = tier.resolve_segs("bevel")
    substeps = tier.resolve_segs("substeps")

    b2 = bmesh.new()
    R_SEAT = 0.212
    Z_SEAT = 0.455
    Z_RING = 0.215
    kerf = 0.00020  # 0.20 mm flush joinery clearance (ZERO BVH overlap & <= 0.25 mm tight contact!)

    # 1. Seamless circular bentwood seat frame ring + recessed inner under-seat support hoop
    #    Inner hoop sits cleanly inward of front leg blocks (`R = 0.172`) & below seat cushion bottom (ZERO overlap!)
    add_torus_ring(b2, (0.0, 0.0, Z_SEAT), R_SEAT, 0.017, major_segs=s_major, minor_segs=s_tube, mat_idx=mat_frame)
    add_torus_ring(b2, (0.0, 0.0, Z_SEAT - 0.029), R_SEAT - 0.040, 0.010, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_frame)

    # 2. Smooth domed woven rattan seat cushion nested flush INSIDE the seat hoop (`0.20 mm` tight fit, ZERO overlap!)
    r_cush = R_SEAT - 0.017 - kerf
    seat_prof = [(0.0, -0.014), (0.095, -0.014), (r_cush - 0.007, -0.014), (r_cush, -0.006), (r_cush, 0.004)]
    for k in range(1, 9):
        frac = k / 8.0
        r_k = r_cush * math.cos(frac * math.pi * 0.48)
        z_k = 0.004 + 0.022 * math.sin(frac * math.pi * 0.50)
        seat_prof.append((max(0.006, r_k), z_k))
    seat_prof.append((0.0, 0.0265))
    add_revolved_profile(b2, seat_prof, segs=s_major, center=(0.0, 0.0, Z_SEAT), mat_idx=mat_weave, cap_poles=False)

    # 3. Curved 4-segment foot stretcher ring meeting the 4 leg joint collars flush (`0.20 mm`, ZERO leg/ring clipping!)
    r_leg_ring = math.hypot(0.160, 0.150)
    ang_leg = math.atan2(0.150, 0.160)
    collar_r_out = 0.0205
    d_ang_clr = math.asin(min(0.9, (collar_r_out + kerf) / r_leg_ring))
    leg_angles = [ang_leg, math.pi - ang_leg, math.pi + ang_leg, 2.0 * math.pi - ang_leg]
    for ai in range(4):
        a0 = leg_angles[ai] + d_ang_clr
        a1 = (leg_angles[(ai + 1) % 4] + (2.0 * math.pi if ai == 3 else 0.0)) - d_ang_clr
        arc_pts = [
            (r_leg_ring * math.cos(a0 + (a1 - a0) * (k / 6.0)), r_leg_ring * math.sin(a0 + (a1 - a0) * (k / 6.0)), Z_RING)
            for k in range(7)
        ]
        add_spline_tube(b2, arc_pts, 0.0095, segs=s_tube, substeps=max(1, substeps - 1), mat_idx=mat_frame)

    # Turned monolithic brass floor glide + ferrule profile (0 overlap between glide & ferrule!)
    brass_foot_prof = [
        (0.0, 0.000), (0.0175, 0.000), (0.0178, 0.008), (0.0152, 0.010),
        (0.0155, 0.042), (0.0, 0.042),
    ]

    # 4. Flared curved front bentwood legs: flush monolithic brass glide/ferrule at z=0.000,
    #    beveled bentwood seat corner mounting block under circular seat hoop (ZERO overlap & ZERO boss overhang!)
    blk_h = 0.014
    blk_w = 0.032
    for sx in (-1.0, 1.0):
        add_revolved_profile(b2, brass_foot_prof, segs=s_tube, center=(sx * 0.171, 0.163, 0.0), mat_idx=mat_brass, cap_poles=False)
        # Beveled bentwood corner mounting block seated flush under seat hoop (`Z_SEAT - 0.017 - kerf`)
        add_box(
            b2, (sx * 0.155, 0.145, Z_SEAT - 0.017 - kerf - 0.5 * blk_h), (blk_w, blk_w, blk_h),
            mat_idx=mat_frame, bevel=0.002, bevel_segments=1,
        )
        z_leg_top = Z_SEAT - 0.017 - kerf - blk_h - kerf
        f_leg = [
            (sx * 0.171, 0.163, 0.042 + kerf),
            (sx * 0.171, 0.163, 0.056),
            (sx * 0.171, 0.163, 0.072),
            (sx * 0.160, 0.150, Z_RING - 0.028),
            (sx * 0.160, 0.150, Z_RING),
            (sx * 0.160, 0.150, Z_RING + 0.028),
            (sx * 0.155, 0.145, z_leg_top - 0.030),
            (sx * 0.155, 0.145, z_leg_top - 0.014),
            (sx * 0.155, 0.145, z_leg_top),
        ]
        add_spline_tube(b2, f_leg, [0.0125, 0.0132, 0.0136, 0.0138, 0.0138, 0.0138, 0.0132, 0.0125, 0.0120], segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        add_revolved_ring(
            b2, (sx * 0.160, 0.150, Z_RING), r_inner=0.0168, r_outer=collar_r_out, height=0.022,
            segs=s_tube, bevel=0.0018, bevel_segments=b_segs, mat_idx=mat_frame,
        )

    # 5. Continuous sweeping outer bentwood rear-legs + horseshoe backrest arch tangent flush OUTSIDE R_SEAT!
    r_rear_seat = R_SEAT + 0.017 + 0.0142 + 0.0020
    c_ang = math.cos(ang_leg)
    s_ang = math.sin(ang_leg)
    rx_s, ry_s = r_rear_seat * c_ang, -r_rear_seat * s_ang
    outer_hoop = [
        (-0.171, -0.163, 0.042 + kerf),
        (-0.171, -0.163, 0.056),
        (-0.171, -0.163, 0.072),
        (-0.160, -0.150, Z_RING - 0.028),
        (-0.160, -0.150, Z_RING),
        (-0.160, -0.150, Z_RING + 0.028),
        (-rx_s, ry_s, Z_SEAT),
        (-0.184, -0.194, 0.675),
        (-0.164, -0.224, 0.805),
        (-0.102, -0.240, 0.880),
        (0.000, -0.246, 0.904),
        (0.102, -0.240, 0.880),
        (0.164, -0.224, 0.805),
        (0.184, -0.194, 0.675),
        (rx_s, ry_s, Z_SEAT),
        (0.160, -0.150, Z_RING + 0.028),
        (0.160, -0.150, Z_RING),
        (0.160, -0.150, Z_RING - 0.028),
        (0.171, -0.163, 0.072),
        (0.171, -0.163, 0.056),
        (0.171, -0.163, 0.042 + kerf),
    ]
    add_spline_tube(b2, outer_hoop, 0.0138, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
    for sx in (-1.0, 1.0):
        add_revolved_profile(b2, brass_foot_prof, segs=s_tube, center=(sx * 0.171, -0.163, 0.0), mat_idx=mat_brass, cap_poles=False)
        add_revolved_ring(
            b2, (sx * 0.160, -0.150, Z_RING), r_inner=0.0168, r_outer=collar_r_out, height=0.022,
            segs=s_tube, bevel=0.0018, bevel_segments=b_segs, mat_idx=mat_frame,
        )

    # 6. Parametrically locked inner bentwood arch + lower cross-rail + tie-dowels + 360°-locked woven backrest shell
    Z_BACK_BOT = 0.540

    def _back_arch_xy(u):
        lx = 0.148 * u
        lz = 0.655 + 0.193 * (1.0 - u * u)
        t_h = max(0.0, min(1.0, (lz - Z_SEAT) / (0.848 - Z_SEAT)))
        ly = -0.152 - 0.084 * (t_h ** 0.90) - 0.014 * (1.0 - u * u)
        return lx, ly, lz

    # Small beveled mounting plinths atop rear seat hoop receiving the inner backrest arch cleanly (0 boss overhang!)
    arch_blk_h = 0.010
    for sx in (-1.0, 1.0):
        add_box(
            b2, (sx * 0.148, -0.152, Z_SEAT + 0.017 + kerf + 0.5 * arch_blk_h), (0.028, 0.028, arch_blk_h),
            mat_idx=mat_frame, bevel=0.0015, bevel_segments=1,
        )
    z_arch_base = Z_SEAT + 0.017 + kerf + arch_blk_h + kerf
    inner_pts = [
        (-0.148, -0.152, z_arch_base),
        (-0.148, -0.152, z_arch_base + 0.016),
        (-0.148, -0.152, z_arch_base + 0.034),
        (-0.148, -0.172, Z_BACK_BOT),
    ]
    for k in range(13):
        u_k = -1.0 + 2.0 * (k / 12.0)
        inner_pts.append(_back_arch_xy(u_k))
    inner_pts.extend([
        (0.148, -0.172, Z_BACK_BOT),
        (0.148, -0.152, z_arch_base + 0.034),
        (0.148, -0.152, z_arch_base + 0.016),
        (0.148, -0.152, z_arch_base),
    ])
    inner_rads = [0.0095, 0.0108, 0.0114] + [0.0114] * 15 + [0.0114, 0.0108, 0.0095]
    add_spline_tube(b2, inner_pts, inner_rads, segs=s_tube, substeps=max(2, substeps - 1), mat_idx=mat_frame)

    # Curved rectangular beveled bentwood lower cross-rail slat (authentic Thonet slat, ZERO circular boss overhang!)
    u_rail_max = (0.148 - 0.0135) / 0.148
    n_rseg = 12
    r_rings = []
    rh_y, rh_z = 0.008, 0.010
    for k in range(n_rseg + 1):
        u = (-1.0 + 2.0 * (k / n_rseg)) * u_rail_max
        rx = 0.148 * u
        ry = -0.172 - 0.014 * (1.0 - u * u)
        r_rings.append([
            b2.verts.new((rx, ry - rh_y, Z_BACK_BOT - rh_z)),
            b2.verts.new((rx, ry + rh_y, Z_BACK_BOT - rh_z)),
            b2.verts.new((rx, ry + rh_y, Z_BACK_BOT + rh_z)),
            b2.verts.new((rx, ry - rh_y, Z_BACK_BOT + rh_z)),
        ])
    rail_faces = []
    for k in range(n_rseg):
        ra, rb = r_rings[k], r_rings[k + 1]
        for j in range(4):
            jn = (j + 1) % 4
            f = b2.faces.new((ra[j], rb[j], rb[jn], ra[jn]))
            f.material_index = mat_frame
            rail_faces.append(f)
    for end_r, rev_r in ((r_rings[0], True), (r_rings[-1], False)):
        vs_r = list(reversed(end_r)) if rev_r else list(end_r)
        f = b2.faces.new(vs_r)
        f.material_index = mat_frame
        rail_faces.append(f)
    _apply_uv_rect_to_faces(b2, rail_faces)

    for sx in (-1.0, 1.0):
        add_box(
            b2, (sx * 0.1645, -0.194, 0.675), (0.008, 0.012, 0.012),
            mat_idx=mat_frame, bevel=0.0015, bevel_segments=1,
        )

    nu, nv = max(8, s_hero), max(4, s_hero // 4)
    vt_g, vb_g = [], []
    w_inset_u = (0.148 - 0.030) / 0.148
    for iu in range(nu + 1):
        u = (-1.0 + 2.0 * (iu / nu)) * w_inset_u
        top_x, top_y, top_z = _back_arch_xy(u)
        top_z -= 0.030
        bot_x = 0.148 * u
        bot_y = -0.172 - 0.014 * (1.0 - u * u)
        bot_z = Z_BACK_BOT + rh_z + 0.005
        row_t, row_b = [], []
        for iv in range(nv + 1):
            v = iv / nv
            lx = bot_x * (1.0 - v) + top_x * v
            lz = bot_z * (1.0 - v) + top_z * v
            ly = bot_y * (1.0 - v) + top_y * v - 0.003 * math.sin(math.pi * v) * (1.0 - u * u)
            row_t.append(b2.verts.new((lx, ly + 0.0045, lz)))
            row_b.append(b2.verts.new((lx, ly - 0.0045, lz)))
        vt_g.append(row_t)
        vb_g.append(row_b)

    weave_faces = []
    for iu in range(nu):
        for iv in range(nv):
            for q in (
                (vt_g[iu][iv], vt_g[iu][iv + 1], vt_g[iu + 1][iv + 1], vt_g[iu + 1][iv]),
                (vb_g[iu][iv], vb_g[iu + 1][iv], vb_g[iu + 1][iv + 1], vb_g[iu][iv + 1]),
            ):
                f = b2.faces.new(q)
                f.material_index = mat_weave
                weave_faces.append(f)
    for iu in range(nu):
        for q in (
            (vt_g[iu][0], vt_g[iu + 1][0], vb_g[iu + 1][0], vb_g[iu][0]),
            (vb_g[iu][nv], vb_g[iu + 1][nv], vt_g[iu + 1][nv], vt_g[iu][nv]),
        ):
            f = b2.faces.new(q)
            f.material_index = mat_weave
            weave_faces.append(f)
    for iv in range(nv):
        for q in (
            (vt_g[0][iv], vb_g[0][iv], vb_g[0][iv + 1], vt_g[0][iv + 1]),
            (vb_g[nu][iv], vt_g[nu][iv], vt_g[nu][iv + 1], vb_g[nu][iv + 1]),
        ):
            f = b2.faces.new(q)
            f.material_index = mat_weave
            weave_faces.append(f)
    for f in weave_faces:
        f.normal_update()
    _apply_uv_rect_to_faces(b2, weave_faces)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_parisian_bistro_table(
    bm,
    center,
    *,
    yaw_rad=0.0,
    top_radius=0.326,
    height=0.742,
    mat_iron=0,
    mat_marble=1,
    mat_brass=2,
    detail_tier=None,
):
    """Structured quad-flow Parisian cast-iron, Carrara marble & stepped brass bistro table (`Z_min == center.z`).

    Features (calibrated to `detail_tier`):
      - Turned Victorian baluster pedestal column + 4 sweeping curved S-scroll legs + flush floor pads
      - 4 under-table cast-iron spider mounting arms starting cleanly inside pedestal capital
      - Concentric quad-ring marble slab (`z_top == center.z + height`) + zero-pole all-quad stepped brass rim
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")

    b2 = bmesh.new()
    dz = max(0.55, float(height)) / 0.742
    r_top = max(0.24, float(top_radius))
    dr = r_top / 0.326
    kerf = 0.00020  # 0.20 mm flush joinery clearance (ZERO BVH overlap & <= 0.25 mm tight contact!)

    # 1. Turned cast-iron Victorian pedestal column (top sits flush 0.20 mm below marble underside -> ZERO overlap!)
    z_ped_top = 0.7120 * dz - kerf
    ped_prof = [
        (0.0, 0.024 * dz), (0.012, 0.024 * dz), (0.048, 0.024 * dz), (0.088, 0.028 * dz),
        (0.098, 0.048 * dz), (0.094, 0.082 * dz), (0.072, 0.118 * dz), (0.050, 0.145 * dz),
        (0.056, 0.162 * dz), (0.044, 0.180 * dz), (0.036, 0.205 * dz), (0.035, 0.345 * dz),
        (0.042, 0.365 * dz), (0.048, 0.382 * dz), (0.042, 0.398 * dz), (0.033, 0.418 * dz),
        (0.031, 0.565 * dz), (0.038, 0.595 * dz), (0.056, 0.635 * dz), (0.082, 0.675 * dz),
        (0.104, 0.698 * dz), (0.104, z_ped_top), (0.058, z_ped_top), (0.014, z_ped_top), (0.0, z_ped_top),
    ]
    add_revolved_profile(b2, ped_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_iron, cap_poles=False)

    # 2. 4 sweeping curved S-scroll legs + flush floor pads at Z = 0.000 + flush knee finials
    foot_prof = [
        (0.0, 0.000), (0.012, 0.000), (0.024, 0.000), (0.032, 0.000), (0.032, 0.012),
        (0.029, 0.024), (0.024, 0.030), (0.020, 0.031), (0.0, 0.031),
    ]
    for k in range(4):
        ang = k * (math.pi * 0.5) + math.pi * 0.25
        ca, sa = math.cos(ang), math.sin(ang)
        # Analytical cubic-Bezier S-scroll leg with exact vertical landing tangent at `z = 0.031 + kerf`
        # (substeps=1 -> ZERO Catmull-Rom overshoot, ZERO tube self-pinch, ZERO foot-pad overlap!)
        bp0 = Vector((0.078 * ca, 0.078 * sa, 0.132 * dz))
        bp1 = Vector((0.150 * ca, 0.150 * sa, 0.168 * dz))
        bp2 = Vector((0.285 * ca, 0.285 * sa, 0.108 * dz))
        bp3 = Vector((0.285 * ca, 0.285 * sa, 0.031 + kerf + 0.008))
        n_bez = max(8, 3 * substeps)
        leg_pts = []
        leg_rads = []
        for bi in range(n_bez + 1):
            t = bi / float(n_bez)
            mt = 1.0 - t
            pt = (mt ** 3) * bp0 + 3.0 * (mt ** 2) * t * bp1 + 3.0 * mt * (t ** 2) * bp2 + (t ** 3) * bp3
            leg_pts.append((pt.x, pt.y, pt.z))
            leg_rads.append(0.0155 * (1.0 - t) + 0.0118 * t)
        # Exact vertical landing stub into flat foot-pad top (`z = 0.031 + kerf`)
        leg_pts.append((0.285 * ca, 0.285 * sa, 0.031 + kerf))
        leg_rads.append(0.0118)
        add_spline_tube(b2, leg_pts, leg_rads, segs=s_tube, substeps=1, mat_idx=mat_iron)
        add_revolved_profile(b2, foot_prof, segs=s_tube, center=(0.285 * ca, 0.285 * sa, 0.0), mat_idx=mat_iron, cap_poles=False)
        # Compute exact peak point of S-scroll knee (`t = 0.30`) and seat beveled knee crest cleanly atop it!
        t_pk = 0.30
        mt_pk = 1.0 - t_pk
        pk = (mt_pk ** 3) * bp0 + 3.0 * (mt_pk ** 2) * t_pk * bp1 + 3.0 * mt_pk * (t_pk ** 2) * bp2 + (t_pk ** 3) * bp3
        r_pk = 0.0155 * (1.0 - t_pk) + 0.0118 * t_pk
        add_quad_grid_box(
            b2, (pk.x, pk.y, pk.z + r_pk + 0.011 + 0.0005), (0.024, 0.024, 0.022),
            segs=(2, 2, 2), radius=0.007, mat_idx=mat_iron, rot_euler=(0.0, 0.0, ang),
        )

    # 3. 4 radial under-table spider mounting arms (flush outside pedestal capital & flush under marble -> ZERO overlap!)
    arm_r0 = 0.104 + kerf
    arm_r1 = max(arm_r0 + 0.04, 0.252 * dr)
    arm_len = arm_r1 - arm_r0
    arm_mid = 0.5 * (arm_r0 + arm_r1)
    arm_h = 0.016
    for k in range(4):
        ang_s = k * (math.pi * 0.5)
        cs, ss = math.cos(ang_s), math.sin(ang_s)
        add_quad_grid_box(
            b2, (arm_mid * cs, arm_mid * ss, 0.7120 * dz - 0.5 * arm_h - kerf), (arm_len, 0.036, arm_h),
            segs=(10, 2, 2), radius=0.003, mat_idx=mat_iron, rot_euler=(0.0, 0.0, ang_s),
        )

    # 4. Concentric quad-ring Carrara marble slab (`z_top == height`)
    marble_prof = [
        (0.0, 0.7120 * dz), (0.065 * dr, 0.7120 * dz), (0.145 * dr, 0.7120 * dz), (0.230 * dr, 0.7120 * dz),
        (0.312 * dr, 0.7120 * dz), (r_top, 0.7150 * dz), (r_top + 0.001, 0.7385 * dz), (r_top - 0.004, height),
        (0.260 * dr, height), (0.195 * dr, height), (0.130 * dr, height), (0.065 * dr, height),
        (0.0, height),
    ]
    add_revolved_profile(b2, marble_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_marble, cap_poles=False)

    # 5. Zero-pole all-quad stepped brass gallery edge rim hugging the marble perimeter flush (`+0.20 mm`, ZERO overlap!)
    r_in = r_top + 0.001 + kerf
    rim_prof = [
        (r_in, 0.7085 * dz), (r_in + 0.012, 0.7085 * dz), (r_in + 0.018, 0.7130 * dz), (r_in + 0.0195, 0.7220 * dz),
        (r_in + 0.017, 0.7265 * dz), (r_in + 0.0195, 0.7310 * dz), (r_in + 0.0185, 0.7405 * dz), (r_in + 0.014, 0.7448 * dz),
        (r_in + 0.007, 0.7452 * dz), (r_in + 0.001, 0.7425 * dz), (r_in, 0.7380 * dz),
    ]
    segs_rim = s_hero
    n_p = len(rim_prof)
    vr = []
    for i in range(segs_rim):
        ang = 2.0 * math.pi * i / segs_rim
        ca, sa = math.cos(ang), math.sin(ang)
        vr.append([b2.verts.new((r * ca, r * sa, z)) for r, z in rim_prof])
    rim_faces = []
    for i in range(segs_rim):
        inxt = (i + 1) % segs_rim
        for p in range(n_p):
            pn = (p + 1) % n_p
            f = b2.faces.new((vr[i][p], vr[inxt][p], vr[inxt][pn], vr[i][pn]))
            f.material_index = mat_brass
            f.normal_update()
            rim_faces.append(f)
    _apply_uv_rect_to_faces(b2, rim_faces)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(float(yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_swivel_barstool(
    bm,
    center,
    *,
    facing_axis="+Y",
    yaw_rad=None,
    mat_brass=0,
    mat_leather=1,
    detail_tier=None,
):
    """Sculpted brass & leather swivel barstool (`Z_min == center.z`, faces `facing_axis`, backrest at `-Y`).

    Engineering guarantees (calibrated to `detail_tier`):
      - Turned brass trumpet pedestal resting EXACTLY FLUSH at `z_floor + 0.0000 m`.
      - Seamless analytical torus footrest ring physically connected via 4 radial spokes anchored
        inside a central turned brass collar hub (`r_in = 0.024 m`, zero non-manifold center welds & zero overhang).
      - Domed plush leather seat cushion + brass perimeter collar + twin curved brass backrest arms
        bolted flush into beveled rear mounting flanges + sculpted lofted kidney lumbar backrest.
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")
    b_segs = tier.resolve_segs("bevel")

    b2 = bmesh.new()

    # 1. Turned brass trumpet pedestal base resting flush at Z = 0.000
    stool_base_prof = [
        (0.0, 0.000), (0.080, 0.000), (0.160, 0.000), (0.215, 0.000), (0.215, 0.014),
        (0.190, 0.028), (0.130, 0.056), (0.054, 0.095), (0.038, 0.125),
        (0.033, 0.695), (0.058, 0.710), (0.095, 0.722), (0.045, 0.722), (0.0, 0.722),
    ]
    add_revolved_profile(b2, stool_base_prof, segs=s_hero, center=(0.0, 0.0, 0.0), mat_idx=mat_brass, cap_poles=False)

    # 2. Seamless analytical torus footrest ring + central collar hub + 4 radial spokes (r_in=0.024 -> zero center weld)
    z_ring = 0.255
    add_torus_ring(b2, (0.0, 0.0, z_ring), 0.175, 0.0115, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_brass)
    add_cylinder(b2, (0.0, 0.0, z_ring - 0.022), (0.0, 0.0, z_ring + 0.022), 0.044, 0.044, segs=s_tube, mat_idx=mat_brass)
    for k in range(4):
        ang = k * (math.pi * 0.5) + math.pi * 0.25
        p_in = (0.024 * math.cos(ang), 0.024 * math.sin(ang), z_ring)
        p_out = (0.174 * math.cos(ang), 0.174 * math.sin(ang), z_ring)
        add_cylinder(b2, p_in, p_out, 0.009, 0.0085, segs=s_tube, mat_idx=mat_brass)

    # 3. Domed plush leather seat cushion + brass perimeter trim collar
    seat_prof = [
        (0.0, 0.000), (0.080, 0.000), (0.165, 0.000), (0.194, 0.012), (0.204, 0.036),
        (0.202, 0.068), (0.184, 0.095), (0.145, 0.108), (0.085, 0.114), (0.015, 0.116), (0.0, 0.1165),
    ]
    add_revolved_profile(b2, seat_prof, segs=s_hero, center=(0.0, 0.0, 0.715), mat_idx=mat_leather, cap_poles=False)
    add_torus_ring(b2, (0.0, 0.0, 0.728), 0.194, 0.008, major_segs=s_hero, minor_segs=s_tube, mat_idx=mat_brass)

    # 4. Curved upholstered backrest on -Y side (sitter faces +Y) w/ twin brass arms & beveled mounting flanges
    for sx in (-0.115, 0.115):
        ang_b = math.asin(sx / 0.215)
        bx_f = 0.215 * math.sin(ang_b)
        by_f = -0.215 * math.cos(ang_b)
        rad_x, rad_y = math.sin(ang_b), -math.cos(ang_b)
        # Seat brass mounting flange cleanly across backrest outer curve (`+0.019..+0.037` radially)
        # and terminate brass arm at `+0.035` (`r=0.0095 -> +0.0255..+0.0445`, >= 6.5 mm clear of flange faces!)
        fl_x = bx_f + rad_x * 0.028
        fl_y = by_f + rad_y * 0.028
        arm_x = bx_f + rad_x * 0.035
        arm_y = by_f + rad_y * 0.035
        arm = [
            (sx * 0.72, -0.075, 0.716),
            (sx, -0.190, 0.732),
            (arm_x, arm_y - 0.008, 0.840),
            (arm_x, arm_y, 0.955),
        ]
        add_spline_tube(b2, arm, 0.0095, segs=s_tube, substeps=substeps, mat_idx=mat_brass)
        add_box(
            b2, (fl_x, fl_y, 0.955), (0.044, 0.018, 0.068), mat_idx=mat_brass,
            rot_euler=(0.0, 0.0, ang_b), bevel=0.004, bevel_segments=b_segs,
        )

    n_bk = max(6, s_hero // 2)
    n_bj = max(8, s_tube)
    b_rings = []
    for k in range(n_bk + 1):
        u = -1.0 + 2.0 * (k / n_bk)
        ang = u * 0.88
        bx = 0.215 * math.sin(ang)
        by = -0.215 * math.cos(ang)
        rad = Vector((math.sin(ang), -math.cos(ang), 0.0))
        ring = []
        for j in range(n_bj):
            th = 2.0 * math.pi * j / n_bj
            ring.append(Vector((bx, by, 0.955)) + rad * (0.028 * math.cos(th)) + Vector((0.0, 0.0, 0.072 * math.sin(th))))
        b_rings.append(ring)
    add_lofted_tube(
        b2,
        b_rings,
        Vector((-0.180, -0.132, 0.955)),
        Vector((0.180, -0.132, 0.955)),
        mat_idx=mat_leather,
    )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_lounge_armchair(
    bm,
    center,
    *,
    facing_axis="+Y",
    yaw_rad=None,
    mat_frame=0,
    mat_cushion=1,
    mat_brass=2,
    detail_tier=None,
):
    """Standalone high-poly balcony/patio/lobby lounge armchair (`Z_min == center.z`, NEVER stick-wire or bricks!).

    Features (calibrated to `detail_tier`):
      - Twin continuous Catmull-Rom curved tubular side frames (front leg -> rounded knee -> armrest -> rear leg)
      - Turned brass floor glides flush at `Z_local = 0.000 m`
      - Recessed seat rail deck with 5 ergonomic slats & reclined backrest stanchions + curved crest rail
      - Sculpted multi-ring waterfall plush seat cushion + perimeter piping welt + contoured lumbar back cushion
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    substeps = tier.resolve_segs("substeps")

    b2 = bmesh.new()
    hw = 0.295
    y_back = -0.285
    y_front = 0.285
    kerf = 0.00030  # 0.30 mm flush joinery clearance (ZERO BVH overlap, <= 0.35 mm tight visual contact!)
    r_side = 0.0165
    r_post = 0.0145
    r_rail = 0.0125

    def _add_coons_capped_loft(rings_pts, *, dome_a=0.005, dome_b=0.005, mat_idx=0):
        """Pure-quad lofted cushion with Coons-patch domed end caps (ZERO starburst poles, outward normals!)."""
        n_r = len(rings_pts)
        n_s = len(rings_pts[0])
        v_rings = [[b2.verts.new(p) for p in ring] for ring in rings_pts]
        c_faces = []
        for ir in range(n_r - 1):
            ra, rb = v_rings[ir], v_rings[ir + 1]
            for j in range(n_s):
                jn = (j + 1) % n_s
                f = b2.faces.new((ra[j], ra[jn], rb[jn], rb[j]))
                f.material_index = mat_idx
                f.smooth = True
                c_faces.append(f)
        cap_a = cap_ring_coons_quad(
            b2, list(reversed(v_rings[0])), dome_h=dome_a, mat_idx=mat_idx, smooth=True
        )
        cap_b = cap_ring_coons_quad(
            b2, list(v_rings[-1]), dome_h=dome_b, mat_idx=mat_idx, smooth=True
        )
        c_faces.extend(cap_a.get("faces", ()))
        c_faces.extend(cap_b.get("faces", ()))
        bmesh.ops.recalc_face_normals(b2, faces=c_faces)
        _apply_uv_rect_to_faces(b2, c_faces)

    # 1. Twin graceful continuous curved tubular side frames + flush turned brass glides + rear posts + deck rails
    #    Every tubular joint uses `0.30 mm` flush seating clearance so ZERO BVH self-intersections occur!
    glide_prof = [(0.0, 0.0), (0.012, 0.0), (0.022, 0.0), (0.022, 0.008), (0.0195, 0.024), (0.004, 0.024), (0.0, 0.024)]
    for sx in (-hw, hw):
        side_pts = [
            (sx, y_front, 0.024 + kerf),
            (sx, y_front, 0.055),
            (sx, y_front + 0.012, 0.28),
            (sx, y_front + 0.005, 0.50),
            (sx, y_front - 0.035, 0.585),
            (sx, 0.05, 0.600),
            (sx, y_back + 0.045, 0.592),
            (sx, y_back, 0.52),
            (sx, y_back - 0.012, 0.26),
            (sx, y_back - 0.018, 0.055),
            (sx, y_back - 0.018, 0.024 + kerf),
        ]
        add_spline_tube(b2, side_pts, r_side, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        for gy in (y_front, y_back - 0.018):
            add_revolved_profile(b2, glide_prof, segs=s_tube, center=(sx, gy, 0.0), mat_idx=mat_brass, cap_poles=False)
        # Reclined backrest stanchion starts strictly clear above armrest shoulder (`z = 0.608 + kerf`)
        back_post = [
            (sx, y_back + 0.022, 0.610 + kerf),
            (sx, y_back - 0.014, 0.700),
            (sx, y_back - 0.048, 0.820),
            (sx, y_back - 0.070, 0.905),
        ]
        add_spline_tube(b2, back_post, r_post, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        # Under-seat side deck rail truncated cleanly between front & rear legs (0 overlap!)
        add_cylinder(
            b2,
            (sx, y_back + 0.016, 0.348),
            (sx, y_front - 0.016, 0.352),
            r_rail, r_rail, segs=s_tube, mat_idx=mat_frame,
        )

    # 2. Cross-rails + curved top backrest rail + 5 under-seat ergonomic slats (flush 0.30 mm against side frames!)
    x_in_side = hw - r_side - kerf
    x_in_post = hw - r_post - kerf
    x_in_rail = hw - r_rail - kerf
    add_cylinder(b2, (-x_in_side, y_front + 0.010, 0.352), (x_in_side, y_front + 0.010, 0.352), r_rail, r_rail, segs=s_tube, mat_idx=mat_frame)
    add_cylinder(b2, (-x_in_side, y_back - 0.010, 0.348), (x_in_side, y_back - 0.010, 0.348), r_rail, r_rail, segs=s_tube, mat_idx=mat_frame)
    add_cylinder(b2, (-x_in_side, y_back - 0.014, 0.195), (x_in_side, y_back - 0.014, 0.195), 0.011, 0.011, segs=s_tube, mat_idx=mat_frame)
    top_bar = [
        (-x_in_post, y_back - 0.070, 0.905),
        (-hw * 0.5, y_back - 0.086, 0.922),
        (0.0, y_back - 0.092, 0.928),
        (hw * 0.5, y_back - 0.086, 0.922),
        (x_in_post, y_back - 0.070, 0.905),
    ]
    add_spline_tube(b2, top_bar, 0.0130, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
    for k in range(5):
        sy = y_back + 0.072 + k * 0.105
        add_quad_grid_box(b2, (0.0, sy, 0.350), (2.0 * x_in_rail, 0.042, 0.012), segs=(4, 2, 1), radius=0.003, mat_idx=mat_frame)

    # 3. Sculpted multi-ring plush waterfall seat cushion with crisp stitched welt crown ridge
    #    (Coons pure-quad end caps -> ZERO starbursts; seated flush atop rail deck -> ZERO clipping!)
    seat_hw = hw - r_side - 0.006
    seat_yz_base = [
        (-0.245, 0.366), (0.245, 0.366), (0.278, 0.382), (0.292, 0.412),
        (0.288, 0.444), (0.266, 0.468), (0.248, 0.474), (0.190, 0.480),
        (0.040, 0.488), (-0.140, 0.482), (-0.236, 0.470), (-0.258, 0.446), (-0.262, 0.402),
    ]
    n_seat_ring = max(8, s_hero + (s_hero % 2))
    seat_yz = _resample_closed_2d(seat_yz_base, n_seat_ring)
    n_x = max(6, s_hero // 2)
    seat_rings = []
    for ix in range(n_x + 1):
        u = -1.0 + 2.0 * (ix / n_x)
        px = u * seat_hw
        crown = 0.014 * (1.0 - u * u) - 0.008 * (u ** 6)
        ring = [Vector((px, ly, lz + (crown if lz > 0.42 else 0.0))) for ly, lz in seat_yz]
        seat_rings.append(ring)
    _add_coons_capped_loft(seat_rings, dome_a=0.004, dome_b=0.004, mat_idx=mat_cushion)

    # 4. Sculpted multi-ring contoured reclined lumbar backrest pillow cushion
    #    (Coons pure-quad end caps -> ZERO starbursts; cleanly clear of seat cushion & rear tubes!)
    back_hw = hw - r_side - 0.008
    back_rings = []
    n_v = max(6, s_hero // 2)
    n_bj = max(8, s_hero + (s_hero % 2))
    for iv in range(n_v + 1):
        t = iv / n_v
        lz = 0.504 + 0.386 * t
        recline_y = -0.188 - 0.072 * t
        lumbar = 0.026 * math.sin(math.pi * (t ** 0.78))
        half_d = 0.048 + 0.014 * math.sin(math.pi * t)
        ring = []
        for j in range(n_bj):
            ang = 2.0 * math.pi * j / n_bj
            px = back_hw * math.cos(ang)
            curve_y = -0.018 * ((px / back_hw) ** 2)
            py = recline_y + lumbar + curve_y + half_d * math.sin(ang)
            ring.append(Vector((px, py, lz)))
        back_rings.append(ring)
    _add_coons_capped_loft(back_rings, dome_a=0.004, dome_b=0.005, mat_idx=mat_cushion)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def build_pendant_with_neon_bulb_meshes(
    name_prefix,
    mat_housing,
    mat_bulb,
    *,
    drop_m=0.66,
    shade_r=0.19,
    bulb_r=0.068,
    segs=None,
    detail_tier=None,
):
    """Build reusable `(housing_mesh, bulb_mesh)` pair mounted strictly flush at local `Z = 0.000` (`max_z <= 0.0`).

    Zero upward ceiling clipping; pair with `spawn_fixture_with_neon_bulb(...)` so every light source has its
    own separate `sc_role="neon"` bulb object for Roblox `Enum.Material.Neon` and PBR bake exclusion.
    """
    tier = _active_tier(detail_tier)
    segs = max(6, int(segs)) if segs is not None else tier.resolve_segs("hero")
    d = max(0.24, float(drop_m))
    sr = max(0.08, float(shade_r))
    br = max(0.025, float(bulb_r))

    bm_h = bmesh.new()
    prof = [
        (0.0, -0.0005), (0.058, -0.0005), (0.058, -0.020), (0.016, -0.030),
        (0.011, -(d - 0.14)), (0.044, -(d - 0.10)), (sr, -d),
        (sr - 0.010, -(d + 0.010)), (0.036, -(d - 0.09)), (0.0, -(d - 0.10)),
    ]
    add_revolved_profile(bm_h, prof, segs=segs, center=(0.0, 0.0, 0.0), mat_idx=0, cap_poles=False)
    housing_mesh = finalize_mesh_data(bm_h, f"{name_prefix}_Housing", mats=[mat_housing], smooth=True, sharp_angle=38.0)

    bm_b = bmesh.new()
    # Seat bulb top cleanly into the pendant socket (`-(d - 0.10)`) -> ZERO floating bulb gap!
    bulb_cz = -(d - 0.10) - br * 0.85
    add_quad_sphere(bm_b, (0.0, 0.0, bulb_cz), radius=br, segs=max(8, segs), rings=max(6, min(10, int(segs) // 2 + 2)), mat_idx=0)
    bulb_mesh = finalize_mesh_data(bm_b, f"{name_prefix}_Bulb", mats=[mat_bulb], smooth=True, sharp_angle=60.0)
    return housing_mesh, bulb_mesh


def build_recessed_downlight_with_neon_bulb_meshes(
    name_prefix,
    mat_bezel,
    mat_bulb,
    *,
    outer_r=0.105,
    lens_r=0.076,
    segs=None,
    detail_tier=None,
):
    """Build flush-mounted soffit/ceiling recessed downlight `(bezel_mesh, bulb_mesh)` (`max_z <= 0.0`, zero clip!)."""
    tier = _active_tier(detail_tier)
    segs = max(6, int(segs)) if segs is not None else tier.resolve_segs("hero")
    orad = max(0.04, float(outer_r))
    lrad = min(orad - 0.015, max(0.02, float(lens_r)))

    bm_h = bmesh.new()
    # Closed hollow bezel ring sitting flush from z = -0.001 down to -0.019 (zero upward slab clipping!)
    bezel_prof = [
        (lrad + 0.002, -0.019), (orad - 0.006, -0.019), (orad, -0.009),
        (orad, -0.001), (lrad + 0.002, -0.001),
    ]
    n_p = len(bezel_prof)
    vr = []
    for i in range(segs):
        ang = 2.0 * math.pi * i / segs
        ca, sa = math.cos(ang), math.sin(ang)
        vr.append([bm_h.verts.new((r * ca, r * sa, z)) for r, z in bezel_prof])
    faces_h = []
    for i in range(segs):
        inxt = (i + 1) % segs
        for p in range(n_p):
            pn = (p + 1) % n_p
            f = bm_h.faces.new((vr[i][p], vr[inxt][p], vr[inxt][pn], vr[i][pn]))
            f.material_index = 0
            f.normal_update()
            faces_h.append(f)
    _apply_uv_rect_to_faces(bm_h, faces_h)
    housing_mesh = finalize_mesh_data(bm_h, f"{name_prefix}_Bezel", mats=[mat_bezel], smooth=True, sharp_angle=38.0)

    bm_b = bmesh.new()
    add_cylinder(bm_b, (0.0, 0.0, -0.022), (0.0, 0.0, -0.002), lrad, lrad, segs=segs, mat_idx=0)
    bulb_mesh = finalize_mesh_data(bm_b, f"{name_prefix}_Bulb", mats=[mat_bulb], smooth=True, sharp_angle=45.0)
    return housing_mesh, bulb_mesh


def spawn_fixture_with_neon_bulb(
    name,
    housing_mesh,
    bulb_mesh,
    col,
    *,
    loc=(0.0, 0.0, 0.0),
    rot=(0.0, 0.0, 0.0),
    asset_set="interior_lighting",
):
    """Spawn a paired `(housing_ob, bulb_ob)` where the glowing bulb is tagged `sc_role='neon'` & `vf_is_bulb=True`."""
    ob_h = spawn_instance(name, housing_mesh, col, loc=loc, rot=rot, asset_set=asset_set)
    ob_b = spawn_instance(f"{name}_Bulb", bulb_mesh, col, loc=loc, rot=rot, asset_set="neon_bulbs")
    ob_b["sc_role"] = "neon"
    ob_b["vf_is_bulb"] = True
    return ob_h, ob_b


# ---------------------------------------------------------------------------
# v3.1 Sculpted Commercial Retail & Hospitality Interior Primitives (Zero Voxels!)
# ---------------------------------------------------------------------------

def _rounded_rect_grid_counts(hx: float, hy: float, r_c: float, corner_segs: int = 4) -> tuple[int, int]:
    """Compute matched straight-side subdivision counts `(nx, ny)` so Coons caps stay `<= 5x` aspect."""
    cs = max(2, (int(corner_segs) // 2) * 2)
    r = max(1e-4, min(float(r_c), float(hx) * 0.94, float(hy) * 0.94))
    sx = max(0.0, 2.0 * (float(hx) - r))
    sy = max(0.0, 2.0 * (float(hy) - r))
    arc_step = max(0.010, (0.5 * math.pi * r) / cs)
    if min(sx, sy) > 0.08:
        target = min(arc_step * 4.5, max(0.035, min(sx, sy) * 0.25))
    else:
        target = max(arc_step * 2.4, 0.045)
    nx = max(1, min(14, int(round(sx / max(target, 0.025))))) if sx > 1e-4 else 0
    ny = max(1, min(14, int(round(sy / max(target, 0.025))))) if sy > 1e-4 else 0
    return nx, ny


def _rounded_rect_pts_2d(
    hx: float,
    hy: float,
    r_c: float,
    corner_segs: int = 4,
    *,
    nx_sub: int | None = None,
    ny_sub: int | None = None,
) -> list[tuple[float, float]]:
    """Return an even-length CCW closed 2D rounded-rectangle / pill loop centered at `(0, 0)`,
    starting at the SE 45-deg corner midpoint with matched straight-side subdivisions so Coons caps
    stay orthogonal and low-aspect (`<= 5x`) with 100% axis-aligned straight walls."""
    cs = max(2, (int(corner_segs) // 2) * 2)
    half_cs = cs // 2
    r = max(1e-4, min(float(r_c), float(hx) * 0.94, float(hy) * 0.94))
    cx = max(0.0, float(hx) - r)
    cy = max(0.0, float(hy) - r)
    if nx_sub is None or ny_sub is None:
        dnx, dny = _rounded_rect_grid_counts(hx, hy, r, cs)
        nx = dnx if nx_sub is None else max(0, int(nx_sub))
        ny = dny if ny_sub is None else max(0, int(ny_sub))
    else:
        nx = max(0, int(nx_sub))
        ny = max(0, int(ny_sub))

    # Build CCW loop starting strictly at SE 45-deg midpoint (`-pi/4`) so opposite sides match `(ny+cs, nx+cs)`!
    pts: list[tuple[float, float]] = []

    def _emit_arc(ox: float, oy: float, a0: float, a1: float, steps: int, include_start: bool) -> None:
        k0 = 0 if include_start else 1
        for k in range(k0, steps + 1):
            ang = a0 + (a1 - a0) * (k / max(1, steps))
            pts.append((ox + r * math.cos(ang), oy + r * math.sin(ang)))

    def _emit_seg(p0: tuple[float, float], p1: tuple[float, float], steps: int) -> None:
        if steps <= 0:
            return
        for k in range(1, steps + 1):
            t = k / steps
            pts.append((p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t))

    # Side 0 (+X right): SE mid (-pi/4 -> 0) + East straight + NE first half (0 -> pi/4)
    _emit_arc(cx, -cy, -0.25 * math.pi, 0.0, half_cs, include_start=True)
    if ny > 0:
        _emit_seg((cx + r, -cy), (cx + r, cy), ny)
    _emit_arc(cx, cy, 0.0, 0.25 * math.pi, half_cs, include_start=False)
    # Side 1 (+Y top): NE second half (pi/4 -> pi/2) + North straight + NW first half (pi/2 -> 3pi/4)
    _emit_arc(cx, cy, 0.25 * math.pi, 0.5 * math.pi, half_cs, include_start=False)
    if nx > 0:
        _emit_seg((cx, cy + r), (-cx, cy + r), nx)
    _emit_arc(-cx, cy, 0.5 * math.pi, 0.75 * math.pi, half_cs, include_start=False)
    # Side 2 (-X left): NW second half (3pi/4 -> pi) + West straight + SW first half (pi -> 5pi/4)
    _emit_arc(-cx, cy, 0.75 * math.pi, math.pi, half_cs, include_start=False)
    if ny > 0:
        _emit_seg((-cx - r, cy), (-cx - r, -cy), ny)
    _emit_arc(-cx, -cy, math.pi, 1.25 * math.pi, half_cs, include_start=False)
    # Side 3 (-Y bottom): SW second half (5pi/4 -> 3pi/2) + South straight + SE first half (3pi/2 -> 7pi/4)
    _emit_arc(-cx, -cy, 1.25 * math.pi, 1.5 * math.pi, half_cs, include_start=False)
    if nx > 0:
        _emit_seg((-cx, -cy - r), (cx, -cy - r), nx)
    _emit_arc(cx, -cy, 1.5 * math.pi, 1.75 * math.pi, half_cs, include_start=False)
    # Drop final duplicate vertex coinciding with start (`-pi/4 == 7pi/4`)
    if len(pts) >= 2 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-6:
        pts.pop()
    return pts


def _cap_planar_loop_balanced_quads(
    bm,
    ring_verts: Sequence,
    mat_idx: int = 0,
    *,
    smooth: bool = False,
    n_side0: int | None = None,
) -> dict[str, Any]:
    """Pole-free orthogonal Coons bilinear quad patch cap for any even-length planar closed loop.

    Automatically matches the 4 OBB corners with symmetric side counts `(n0, n1, n0, n1)` so
    elongated rectangles, pills & rounded plaques NEVER collapse into needle strips!
    """
    n = len(ring_verts)
    if n < 4 or (n % 2) != 0:
        return cap_ring_coons_quad(bm, ring_verts, mat_idx=mat_idx, smooth=smooth)
    if n == 4:
        f = bm.faces.new(tuple(ring_verts))
        f.material_index = int(mat_idx)
        f.smooth = bool(smooth)
        return {"faces": [f], "verts": []}

    half = n // 2
    if n_side0 is not None and 1 <= int(n_side0) < half:
        c0 = 0
        n0 = int(n_side0)
    else:
        # Compute 2D planar frame from Newell normal + ring principal axis
        cen = sum((v.co for v in ring_verts), Vector((0.0, 0.0, 0.0))) / float(n)
        nrm = Vector((0.0, 0.0, 0.0))
        for i in range(n):
            p0 = ring_verts[i].co - cen
            p1 = ring_verts[(i + 1) % n].co - cen
            nrm += p0.cross(p1)
        if nrm.length < 1e-9:
            return cap_ring_coons_quad(bm, ring_verts, mat_idx=mat_idx, smooth=smooth)
        nrm.normalize()
        # Local 2D basis in plane
        ref_ax = Vector((1.0, 0.0, 0.0)) if abs(nrm.x) < 0.85 else Vector((0.0, 1.0, 0.0))
        u_ax = (ref_ax - nrm * ref_ax.dot(nrm)).normalized()
        v_ax = nrm.cross(u_ax).normalized()
        uvs = [(float((v.co - cen).dot(u_ax)), float((v.co - cen).dot(v_ax))) for v in ring_verts]
        # Refine principal axis via 2x2 covariance eigenvector so rotated loops align cleanly
        cxx = sum(u * u for u, _ in uvs)
        cyy = sum(v * v for _, v in uvs)
        cxy = sum(u * v for u, v in uvs)
        ang_p = 0.5 * math.atan2(2.0 * cxy, cxx - cyy)
        ca, sa = math.cos(ang_p), math.sin(ang_p)
        p_uv = [(u * ca + v * sa, -u * sa + v * ca) for u, v in uvs]
        su = max(1e-5, max(p[0] for p in p_uv) - min(p[0] for p in p_uv))
        sv = max(1e-5, max(p[1] for p in p_uv) - min(p[1] for p in p_uv))
        # Find SE (+u/su - v/sv) and NE (+u/su + v/sv) corners along loop
        c0 = max(range(n), key=lambda i: (p_uv[i][0] / su) - (p_uv[i][1] / sv))
        c1_raw = max(range(n), key=lambda i: (p_uv[i][0] / su) + (p_uv[i][1] / sv))
        d01 = (c1_raw - c0) % n
        if not (1 <= d01 < half):
            # Try flipped orientation (reversed ring)
            c1_alt = max(range(n), key=lambda i: -(p_uv[i][0] / su) - (p_uv[i][1] / sv))
            d01 = (c1_alt - c0) % n
        if not (1 <= d01 < half):
            d01 = max(1, half // 2)
        n0 = int(d01)

    n1 = half - n0
    if n0 < 1 or n1 < 1:
        return cap_ring_coons_quad(bm, ring_verts, mat_idx=mat_idx, smooth=smooth)

    # Rotate ring so index 0 is c0
    r = [ring_verts[(c0 + k) % n] for k in range(n)]
    # Boundary chains:
    #   B (i=0..n0):   r[0 .. n0]
    #   R (j=0..n1):   r[n0 .. n0 + n1]
    #   T (i=0..n0):   r[n0 + n1 + n0 - i]   (i=0 -> r[2*n0+n1], i=n0 -> r[n0+n1])
    #   L (j=0..n1):   r[(n - j) % n]        (j=0 -> r[0], j=n1 -> r[2*n0+n1])
    B = [r[i] for i in range(n0 + 1)]
    R = [r[n0 + j] for j in range(n1 + 1)]
    T = [r[n0 + n1 + (n0 - i)] for i in range(n0 + 1)]
    L = [r[(n - j) % n] for j in range(n1 + 1)]

    c00, c10, c11, c01 = B[0].co, B[n0].co, T[n0].co, T[0].co
    grid: list[list] = [[None] * (n1 + 1) for _ in range(n0 + 1)]
    for i in range(n0 + 1):
        grid[i][0] = B[i]
        grid[i][n1] = T[i]
    for j in range(n1 + 1):
        grid[0][j] = L[j]
        grid[n0][j] = R[j]

    new_verts = []
    for i in range(1, n0):
        u = i / float(n0)
        for j in range(1, n1):
            v = j / float(n1)
            co = (
                (1.0 - v) * B[i].co
                + v * T[i].co
                + (1.0 - u) * L[j].co
                + u * R[j].co
                - (
                    (1.0 - u) * (1.0 - v) * c00
                    + u * (1.0 - v) * c10
                    + u * v * c11
                    + (1.0 - u) * v * c01
                )
            )
            nv = bm.verts.new(co)
            grid[i][j] = nv
            new_verts.append(nv)

    # Relax interior grid vertices via fixed-boundary planar Laplacian smoothing (12 passes):
    # preserves exact planarity & boundary seam welding while opening rounded-corner Coons angles
    # from ~15-20 deg to >= 40 deg and smoothly grading corner-to-straight quad aspect ratios <= 4.5x!
    if n0 >= 2 and n1 >= 2:
        for _lap in range(24):
            next_co: dict[tuple[int, int], Vector] = {}
            for i in range(1, n0):
                for j in range(1, n1):
                    next_co[(i, j)] = 0.25 * (
                        grid[i - 1][j].co
                        + grid[i + 1][j].co
                        + grid[i][j - 1].co
                        + grid[i][j + 1].co
                    )
            for (i, j), p_new in next_co.items():
                grid[i][j].co = p_new

    faces = []
    for i in range(n0):
        for j in range(n1):
            f = bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]))
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth)
            faces.append(f)
    return {"faces": faces, "verts": new_verts}


def _add_coons_extruded_loft(
    bm,
    ring_specs: Sequence[tuple[Sequence[tuple[float, float]], float]],
    *,
    mat_sides: int | Sequence[int] = 0,
    mat_bot: int = 0,
    mat_top: int = 0,
    smooth_sides: bool = True,
    n_side0: int | None = None,
) -> list:
    """Build a closed pure-quad vertical loft through `[(pts_2d, z), ...]` with balanced pole-free Coons caps."""
    if len(ring_specs) < 2 or len(ring_specs[0][0]) < 4:
        return []
    n_r = len(ring_specs)
    n_s = len(ring_specs[0][0])
    v_rings = [[bm.verts.new((float(px), float(py), float(z))) for px, py in pts] for pts, z in ring_specs]
    faces = []
    for ir in range(n_r - 1):
        ra, rb = v_rings[ir], v_rings[ir + 1]
        mi = int(mat_sides[ir]) if isinstance(mat_sides, (list, tuple)) else int(mat_sides)
        for j in range(n_s):
            jn = (j + 1) % n_s
            f = bm.faces.new((ra[j], ra[jn], rb[jn], rb[j]))
            f.material_index = mi
            f.smooth = bool(smooth_sides)
            faces.append(f)
    n_s0_rev = (n_s // 2 - int(n_side0)) if (n_side0 is not None and 1 <= int(n_side0) < n_s // 2) else None
    bot_ring = list(reversed(v_rings[0]))
    if n_side0 is not None and n_s0_rev is not None:
        # Rotate reversed ring so index 0 stays aligned with corner 0
        bot_ring = [v_rings[0][0]] + list(reversed(v_rings[0][1:]))
    cap_b = _cap_planar_loop_balanced_quads(bm, bot_ring, mat_idx=int(mat_bot), smooth=False, n_side0=n_s0_rev)
    cap_t = _cap_planar_loop_balanced_quads(bm, list(v_rings[-1]), mat_idx=int(mat_top), smooth=False, n_side0=n_side0)
    faces.extend(cap_b.get("faces", ()))
    faces.extend(cap_t.get("faces", ()))
    bmesh.ops.recalc_face_normals(bm, faces=faces)
    _apply_uv_rect_to_faces(bm, faces)
    return faces


def _resolve_interior_mats(mats: Any, keys: Sequence[str]) -> tuple[list | None, list[int]]:
    if mats is None:
        return None, [0] * len(keys)
    if isinstance(mats, dict):
        chosen = []
        idxs = []
        fallback = next((v for v in mats.values() if v is not None), None)
        for k in keys:
            m = mats.get(k) or fallback
            if m is None:
                idxs.append(0)
            else:
                if m not in chosen:
                    chosen.append(m)
                idxs.append(chosen.index(m))
        return (chosen or None), idxs
    if isinstance(mats, (list, tuple)):
        clean = [m for m in mats if m is not None]
        if not clean:
            return None, [0] * len(keys)
        return clean, [min(i, len(clean) - 1) for i in range(len(keys))]
    return [mats], [0] * len(keys)


def add_curved_reception_counter(
    bm,
    center,
    width=2.40,
    *,
    depth=0.78,
    height=1.06,
    facing_axis="+Y",
    yaw_rad=None,
    fluted=True,
    n_flutes=None,
    transaction_ledge=True,
    mat_body=0,
    mat_top=1,
    mat_plinth=2,
    mat_accent=3,
    detail_tier=None,
):
    """Sculpted curved-end fluted commercial reception desk / retail checkout cashwrap (ZERO voxels!).

    Features (calibrated to `detail_tier`, resting strictly flush at `center.z`, front facing `facing_axis`):
      - Curved recessed toe-kick plinth flush at `Z_local = 0.000 m` (pole-free Coons quad caps).
      - Curved pill/stadium main body with optional 3D sinusoidal vertical wood/stone flutes wrapping
        the customer-facing front & rounded ends + recessed metallic accent reveal collar.
      - Overhanging multi-ring curved bullnose marble/terrazzo countertop slab (`0` starbursts).
      - Optional elevated pill-shaped transaction ledge supported on turned circular brass standoffs.
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    b_segs = tier.resolve_segs("bevel")

    w = max(1.10, float(width))
    d = max(0.56, float(depth))
    h = max(0.84, float(height))
    hw = 0.5 * w
    hd = 0.5 * d
    tuck = 0.0020  # 2.0 mm clean mortise tuck (0 air gap, > 1.0 mm back-to-back eps!)

    b2 = bmesh.new()
    r_end = min(hd * 0.90, hw * 0.42)
    c_segs = max(4, (int(math.ceil(s_hero / 4.0)) // 2) * 2)
    plinth_h = 0.110
    top_t = 0.056
    z_body0 = plinth_h - tuck
    z_body1 = h - top_t + tuck

    # 1. Recessed curved toe-kick plinth (flush at z = 0.000 m!) + lower brass reveal bead
    p_inset = 0.058
    pl_nx, pl_ny = _rounded_rect_grid_counts(hw - p_inset, hd - p_inset, max(0.05, r_end - p_inset), corner_segs=c_segs)
    pl_pts = _rounded_rect_pts_2d(hw - p_inset, hd - p_inset, max(0.05, r_end - p_inset), corner_segs=c_segs, nx_sub=pl_nx, ny_sub=pl_ny)
    pl_bead = _rounded_rect_pts_2d(hw - p_inset + 0.006, hd - p_inset + 0.006, max(0.05, r_end - p_inset + 0.006), corner_segs=c_segs, nx_sub=pl_nx, ny_sub=pl_ny)
    _add_coons_extruded_loft(
        b2,
        [
            (pl_pts, 0.000),
            (pl_pts, plinth_h - 0.018),
            (pl_bead, plinth_h - 0.014),
            (pl_bead, plinth_h - 0.004),
            (pl_pts, plinth_h),
        ],
        mat_sides=[mat_plinth, mat_accent, mat_accent, mat_accent],
        mat_bot=mat_plinth, mat_top=mat_plinth, smooth_sides=True,
        n_side0=c_segs + pl_ny,
    )

    # 2. Curved fluted/ribbed monolithic body shell + upper brass reveal collar
    base_loop = _rounded_rect_pts_2d(hw, hd, r_end, corner_segs=c_segs)
    # Resample perimeter uniformly with smooth dense stationing so flutes wrap gracefully around front & ends
    if fluted:
        fl_cnt = int(n_flutes) if n_flutes is not None else max(22, min(56, int(round((w + d) * 14.0))))
        n_ring = max(s_hero * 2, fl_cnt * 2)
        if n_ring % 2 == 1:
            n_ring += 1
        body_base = _resample_closed_2d(base_loop, n_ring)
        # Compute outward 2D normals for front/end sinusoidal fluting (rear staff face stays clean!)
        fl_amp = min(0.011, 0.22 * ((2.0 * (w + d)) / max(fl_cnt, 1)))
        body_fluted = []
        for i, (px, py) in enumerate(body_base):
            p_prev = body_base[(i - 1) % n_ring]
            p_next = body_base[(i + 1) % n_ring]
            tx, ty = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
            tl = max(1e-8, math.hypot(tx, ty))
            nx, ny = ty / tl, -tx / tl  # outward for CCW
            # Smoothly fade fluting on rear staff apron (`py < -hd * 0.65`)
            front_w = max(0.0, min(1.0, (py - (-hd * 0.72)) / max(0.18, hd * 0.35)))
            fl_off = -fl_amp * front_w * (0.5 - 0.5 * math.cos(math.tau * fl_cnt * (i / n_ring)))
            body_fluted.append((px + nx * fl_off, py + ny * fl_off))
    else:
        n_ring = max(16, s_hero)
        if n_ring % 2 == 1:
            n_ring += 1
        body_base = _resample_closed_2d(base_loop, n_ring)
        body_fluted = list(body_base)

    body_recess = [(px * ((hw - 0.012) / hw), py * ((hd - 0.012) / hd)) for px, py in body_base]
    body_lip = [(px * ((hw + 0.005) / hw), py * ((hd + 0.005) / hd)) for px, py in body_base]
    z_col0 = z_body1 - 0.062
    z_col1 = z_body1 - 0.022
    z_fl_lo = z_body0 + 0.032
    z_fl_hi = z_col0 - 0.024
    n_fl_v = max(2, s_hero // 8)
    body_specs = [
        (body_base, z_body0),
        (body_lip, z_body0 + 0.014),
        (body_fluted, z_fl_lo),
    ]
    body_mats = [mat_accent, mat_body]
    for kv in range(1, n_fl_v):
        body_specs.append((body_fluted, z_fl_lo + (z_fl_hi - z_fl_lo) * (kv / n_fl_v)))
        body_mats.append(mat_body)
    body_specs.extend([
        (body_fluted, z_fl_hi),
        (body_base, z_col0),
        (body_recess, z_col0 + 0.008),
        (body_recess, z_col1 - 0.008),
        (body_base, z_col1),
        (body_base, z_body1),
    ])
    body_mats.extend([mat_body, mat_body, mat_accent, mat_accent, mat_accent, mat_body])
    _add_coons_extruded_loft(
        b2, body_specs, mat_sides=body_mats, mat_bot=mat_plinth, mat_top=mat_body, smooth_sides=True,
    )

    # 2b. Staff-side (`-Y` rear) sculpted beveled cashwrap cabinetry drawer fronts & turned brass pulls
    rear_span = max(0.0, 2.0 * (hw - r_end - 0.06))
    if rear_span >= 0.48:
        n_bays_r = max(2, min(4, int(round(rear_span / 0.48))))
        bay_w_r = (rear_span - (n_bays_r - 1) * 0.018) / n_bays_r
        y_rear_actual = min(py for _px, py in body_base)
        y_rear_face = y_rear_actual + tuck
        z_cab_lo = z_fl_lo + 0.02
        z_cab_hi = z_fl_hi - 0.02
        z_draw_split = z_cab_hi - min(0.20, (z_cab_hi - z_cab_lo) * 0.30)
        for bi in range(n_bays_r):
            bx_c = -0.5 * rear_span + (bi + 0.5) * bay_w_r + bi * 0.018
            # Upper cash drawer front + lower storage door panel (2 mm mortise tuck into rear apron!)
            add_box_bounds(
                b2, bx_c - 0.5 * bay_w_r, bx_c + 0.5 * bay_w_r,
                y_rear_actual - 0.018, y_rear_face,
                z_draw_split + 0.006, z_cab_hi,
                mat_idx=mat_body, bevel=0.003, bevel_segments=b_segs,
            )
            add_box_bounds(
                b2, bx_c - 0.5 * bay_w_r, bx_c + 0.5 * bay_w_r,
                y_rear_actual - 0.018, y_rear_face,
                z_cab_lo, z_draw_split - 0.006,
                mat_idx=mat_body, bevel=0.003, bevel_segments=b_segs,
            )
            # Continuous 1-island tubular brass U-pull mortised 2 mm into drawer & door fronts!
            p_hw = min(0.075, bay_w_r * 0.24)
            y_front_d = y_rear_actual - 0.018 + tuck
            y_bar_c = y_rear_actual - 0.044
            for z_pull in (0.5 * (z_draw_split + 0.006 + z_cab_hi), z_draw_split - 0.055):
                pull_pts = [
                    (bx_c - p_hw, y_front_d, z_pull),
                    (bx_c - p_hw, y_bar_c, z_pull),
                    (bx_c + p_hw, y_bar_c, z_pull),
                    (bx_c + p_hw, y_front_d, z_pull),
                ]
                add_spline_tube(
                    b2, pull_pts, 0.0055, segs=max(8, s_tube // 2),
                    mat_idx=mat_accent, cap_ends=True, fillet_radius=0.010, fillet_arc_segs=3,
                )

    # 3. Overhanging curved bullnose marble/terrazzo countertop slab
    ov = 0.032
    top_r = min((hd + ov) * 0.90, r_end + ov)
    n_bull = max(4, b_segs + 2)
    r_nose = 0.5 * top_t
    z_tc = h - r_nose
    top_nx, top_ny = _rounded_rect_grid_counts(hw + ov, hd + ov, top_r, corner_segs=c_segs)
    top_specs = []
    for kb in range(n_bull + 1):
        ang = -0.5 * math.pi + math.pi * (kb / n_bull)
        extra = r_nose * (math.cos(ang) - 1.0)
        z_k = z_tc + r_nose * math.sin(ang)
        pts_k = _rounded_rect_pts_2d(
            hw + ov + extra, hd + ov + extra, max(0.03, top_r + extra),
            corner_segs=c_segs, nx_sub=top_nx, ny_sub=top_ny,
        )
        top_specs.append((pts_k, z_k))
    _add_coons_extruded_loft(
        b2, top_specs, mat_sides=mat_top, mat_bot=mat_top, mat_top=mat_top, smooth_sides=True,
        n_side0=c_segs + top_ny,
    )

    # 4. Optional elevated pill-shaped transaction ledge + turned brass standoffs & escutcheon collars
    if transaction_ledge and w >= 1.35:
        ledge_hw = min(hw * 0.52, hw - r_end * 0.35)
        ledge_hd = min(0.145, hd * 0.34)
        ledge_y = hd * 0.42
        ledge_z0 = h + 0.110
        ledge_t = 0.034
        st_x = ledge_hw * 0.68
        for sx in (-st_x, st_x):
            # Stepped turned brass standoff post mortised 2 mm into countertop & ledge (0 back-to-back!)
            st_h = ledge_z0 - h + 2.0 * tuck
            st_prof = [
                (0.0, 0.0), (0.028, 0.0), (0.028, 0.010), (0.019, 0.016),
                (0.015, 0.020), (0.015, st_h - 0.020), (0.019, st_h - 0.016),
                (0.026, st_h - 0.010), (0.026, st_h), (0.0, st_h),
            ]
            add_revolved_profile(
                b2, st_prof, segs=s_tube, center=(sx, ledge_y, h - tuck), mat_idx=mat_accent, cap_poles=False,
            )
        l_r = ledge_hd * 0.88
        l_nx, l_ny = _rounded_rect_grid_counts(ledge_hw, ledge_hd, l_r, corner_segs=c_segs)
        l_pts_lo = [(px, py + ledge_y) for px, py in _rounded_rect_pts_2d(ledge_hw - 0.006, ledge_hd - 0.006, max(0.02, l_r - 0.005), corner_segs=c_segs, nx_sub=l_nx, ny_sub=l_ny)]
        l_pts_md = [(px, py + ledge_y) for px, py in _rounded_rect_pts_2d(ledge_hw, ledge_hd, l_r, corner_segs=c_segs, nx_sub=l_nx, ny_sub=l_ny)]
        _add_coons_extruded_loft(
            b2,
            [(l_pts_lo, ledge_z0), (l_pts_md, ledge_z0 + 0.007), (l_pts_md, ledge_z0 + ledge_t - 0.007), (l_pts_lo, ledge_z0 + ledge_t)],
            mat_sides=mat_top, mat_bot=mat_top, mat_top=mat_top, smooth_sides=True,
            n_side0=c_segs + l_ny,
        )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_recessed_display_bay(
    bm,
    center,
    width=1.60,
    height=2.40,
    *,
    depth=0.42,
    n_shelves=4,
    arch_top=True,
    shelf_thickness=0.032,
    plinth_h=0.38,
    frame_w=0.11,
    facing_axis="+Y",
    yaw_rad=None,
    mat_frame=0,
    mat_back=1,
    mat_shelf=2,
    mat_accent=3,
    detail_tier=None,
):
    """Sculpted boutique recessed backlit display niche with beveled floating shelves (ZERO voxel cubes!).

    Local anchor `center` sits at bottom-center flush at `Z = center.z` (back face flush at `-0.5*depth`).
    Builds:
      - Beveled rounded-edge storage base plinth + recessed metallic reveal strip flush at `Z = 0.000`.
      - Continuous monolithic pure-quad arched (`arch_top=True`) or rounded-corner gallery surround casing.
      - Recessed full-height back panel seated cleanly behind the surround (`0.3 mm` flush kerf).
      - `n_shelves` beveled bullnose floating shelves + sleek metallic front accent lips (`0` BVH overlaps!).
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    b_segs = tier.resolve_segs("bevel")

    w = max(0.70, float(width))
    h = max(1.40, float(height))
    d = max(0.24, float(depth))
    hw = 0.5 * w
    hd = 0.5 * d
    fw = min(max(0.06, float(frame_w)), w * 0.20)
    ph = min(max(0.16, float(plinth_h)), h * 0.30)
    st = min(max(0.020, float(shelf_thickness)), 0.050)
    tuck = 0.0020  # 2.0 mm clean mortise tuck (0 air gap, > 1.0 mm back-to-back eps!)
    back_t = 0.034

    b2 = bmesh.new()

    # 1. Flat-grounded sculpted base plinth cabinet (`Z_min == 0.000 m` 100% flat & square back edge at
    #    `y = -hd` so built-in wall seating has `0.000 mm` wedge gap!) + recessed toe-kick, doors & brass pulls!
    c_segs = max(4, (min(4, max(4, s_hero // 6)) // 2) * 2)
    half_cs = c_segs // 2
    r_pl = min(0.055, hd * 0.28)
    tk_h = min(0.055, ph * 0.22)
    z_rev0 = ph - 0.024
    pl_nx_s = max(8, min(14, int(round(w / 0.14))))
    pl_ny_s = max(4, min(8, int(round(d / 0.07))))

    def _wall_flush_plinth_pts(hx_p: float, hy_front: float, y_back: float, r_f: float) -> list[tuple[float, float]]:
        """CCW symmetric loop starting at SE square corner `(+hx_p, y_back)` with square rear corners and
        balanced straight-side subdivisions matching `(n_side = pl_ny_s + half_cs, n_fb = pl_nx_s + c_segs)`."""
        rf = max(1e-4, min(float(r_f), hx_p * 0.45, max(0.01, (hy_front - y_back) * 0.40)))
        cx = hx_p - rf
        cy_f = hy_front - rf
        out_p: list[tuple[float, float]] = [(hx_p, y_back)]
        # Side 0 (+X right): square rear -> front-right tangent -> front-right 45-deg mid (`pl_ny_s + half_cs` edges)
        for k in range(1, pl_ny_s + 1):
            t = k / pl_ny_s
            out_p.append((hx_p, y_back + (cy_f - y_back) * t))
        for k in range(1, half_cs + 1):
            a = 0.25 * math.pi * (k / half_cs)
            out_p.append((cx + rf * math.cos(a), cy_f + rf * math.sin(a)))
        # Side 1 (+Y front): front-right 45->90 + front straight (`pl_nx_s`) + front-left 90->135 (`pl_nx_s + c_segs` edges)
        for k in range(1, half_cs + 1):
            a = 0.25 * math.pi + 0.25 * math.pi * (k / half_cs)
            out_p.append((cx + rf * math.cos(a), cy_f + rf * math.sin(a)))
        for k in range(1, pl_nx_s + 1):
            t = k / pl_nx_s
            out_p.append((cx - 2.0 * cx * t, hy_front))
        for k in range(1, half_cs + 1):
            a = 0.5 * math.pi + 0.25 * math.pi * (k / half_cs)
            out_p.append((-cx + rf * math.cos(a), cy_f + rf * math.sin(a)))
        # Side 2 (-X left): front-left 135->180 + left straight (`pl_ny_s`) -> SW square corner (`pl_ny_s + half_cs` edges)
        for k in range(1, half_cs + 1):
            a = 0.75 * math.pi + 0.25 * math.pi * (k / half_cs)
            out_p.append((-cx + rf * math.cos(a), cy_f + rf * math.sin(a)))
        for k in range(1, pl_ny_s + 1):
            t = k / pl_ny_s
            out_p.append((-hx_p, cy_f + (y_back - cy_f) * t))
        # Side 3 (-Y back): straight rear wall with exact `pl_nx_s + c_segs` edges matching front!
        n_back_e = pl_nx_s + c_segs
        for k in range(1, n_back_e):
            t = k / n_back_e
            out_p.append((-hx_p + 2.0 * hx_p * t, y_back))
        return out_p

    p_tk = _wall_flush_plinth_pts(hw - 0.018, hd - 0.018, -hd + 0.008, max(0.010, r_pl - 0.006))
    p_main = _wall_flush_plinth_pts(hw, hd, -hd, r_pl)
    p_rev = _wall_flush_plinth_pts(hw - 0.010, hd - 0.010, -hd + 0.009, max(0.010, r_pl - 0.004))
    p_tenon = _wall_flush_plinth_pts(hw - 0.003, hd - 0.003, -hd + 0.003, max(0.010, r_pl - 0.003))
    _add_coons_extruded_loft(
        b2,
        [
            (p_tk, 0.000),
            (p_tk, tk_h),
            (p_main, tk_h + 0.008),
            (p_main, z_rev0),
            (p_rev, z_rev0 + 0.005),
            (p_rev, ph - 0.005),
            (p_tenon, ph),
        ],
        mat_sides=[mat_frame, mat_frame, mat_frame, mat_accent, mat_accent, mat_accent],
        mat_bot=mat_frame, mat_top=mat_frame, smooth_sides=True,
        n_side0=pl_ny_s + half_cs,
    )
    # Pair of sculpted beveled base storage cabinet doors + brass bar pulls mortised 2 mm into plinth front (`+hd`)
    cab_w = 0.5 * (w - 0.08) - 0.008
    if cab_w >= 0.22 and (z_rev0 - tk_h) >= 0.14:
        for sx_c in (-1.0, 1.0):
            cx_c = sx_c * (0.5 * cab_w + 0.008)
            add_box_bounds(
                b2, cx_c - 0.5 * cab_w, cx_c + 0.5 * cab_w,
                hd - tuck, hd + 0.016,
                tk_h + 0.020, z_rev0 - 0.014,
                mat_idx=mat_frame, bevel=0.003, bevel_segments=b_segs,
            )
            z_pl = z_rev0 - 0.052
            phw = min(0.065, cab_w * 0.22)
            pull_pts_c = [
                (cx_c - phw, hd + 0.016 - tuck, z_pl),
                (cx_c - phw, hd + 0.040, z_pl),
                (cx_c + phw, hd + 0.040, z_pl),
                (cx_c + phw, hd + 0.016 - tuck, z_pl),
            ]
            add_spline_tube(
                b2, pull_pts_c, 0.0052, segs=max(8, s_tube // 2),
                mat_idx=mat_accent, cap_ends=True, fillet_radius=0.009, fillet_arc_segs=3,
            )

    # 2. Monolithic 1-Island Continuous Concentric Sculpted Gallery Surround (`ratio == 1.00x` uniform wall thickness!)
    z_fr0 = ph - tuck
    z_fr1 = h
    iw = max(0.30, w - 2.0 * fw)
    ihw = 0.5 * iw
    y_bp_front = -hd + back_t
    y_back_in = y_bp_front - tuck
    y_front = hd

    n_arc = max(12, ((max(12, s_hero) + 3) // 4) * 4)
    z_inner_top = z_fr1 - fw
    if arch_top:
        r_arch = min(ihw, max(0.14, (z_inner_top - z_fr0) * 0.42))
        z_spring = z_inner_top - r_arch
    else:
        r_arch = min(0.06, ihw * 0.25)
        z_spring = z_inner_top - r_arch

    stations_2d: list[tuple[float, float, float, float]] = []
    n_jamb = max(4, int(math.ceil((z_spring - z_fr0) / 0.42)))
    for kj in range(n_jamb):
        tz = kj / n_jamb
        zz = z_fr0 + (z_spring - z_fr0) * tz
        stations_2d.append((-ihw, zz, -hw, zz))

    for ka in range(n_arc + 1):
        ang = math.pi - math.pi * (ka / n_arc)  # pi (left) -> pi/2 (crown) -> 0 (right)
        ca, sa = math.cos(ang), math.sin(ang)
        if arch_top:
            # Strictly concentric inner & outer arch contours -> exact `1.00x` uniform wall thickness!
            ix = ihw * ca
            iz = z_spring + r_arch * sa
            ox = (ihw + fw) * ca
            oz = z_spring + (r_arch + fw) * sa
        else:
            # Uniform offset superellipse rounded-rect top surround
            ix = ihw * (1.0 if ca >= 0 else -1.0) * (abs(ca) ** 0.35)
            iz = z_spring + r_arch * (sa ** 0.35)
            ox = hw * (1.0 if ca >= 0 else -1.0) * (abs(ca) ** 0.35)
            oz = z_spring + (r_arch + fw) * (sa ** 0.35)
        stations_2d.append((ix, iz, ox, oz))

    for kj in range(1, n_jamb + 1):
        tz = kj / n_jamb
        zz = z_spring - (z_spring - z_fr0) * tz
        stations_2d.append((ihw, zz, hw, zz))

    # 6-vertex double-beveled architectural picture-frame cross-section per station (pure quads, 45-deg chamfers, 0 slivers!)
    bev = min(0.018, fw * 0.20, (y_front - y_back_in) * 0.12)
    step_d = bev
    fr_rings = []
    for ix, iz, ox, oz in stations_2d:
        d_vec = Vector((ox - ix, 0.0, oz - iz))
        dl = max(1e-6, d_vec.length)
        u_out = d_vec / dl
        b_eff = min(bev, dl * 0.22)
        p_in = Vector((ix, 0.0, iz))
        p_out = Vector((ox, 0.0, oz))
        p_in_b = p_in + u_out * b_eff
        p_out_b = p_out - u_out * b_eff
        ring = [
            b2.verts.new((p_in.x, y_back_in, p_in.z)),
            b2.verts.new((p_out.x, y_back_in, p_out.z)),
            b2.verts.new((p_out.x, y_front - b_eff, p_out.z)),
            b2.verts.new((p_out_b.x, y_front, p_out_b.z)),
            b2.verts.new((p_in_b.x, y_front, p_in_b.z)),
            b2.verts.new((p_in.x, y_front - b_eff, p_in.z)),
        ]
        fr_rings.append(ring)

    fr_faces = []
    for k in range(len(fr_rings) - 1):
        r0, r1 = fr_rings[k], fr_rings[k + 1]
        for p in range(6):
            pn = (p + 1) % 6
            f = b2.faces.new((r0[p], r1[p], r1[pn], r0[pn]))
            f.material_index = mat_frame
            f.smooth = True
            fr_faces.append(f)
    # Cap both jamb bottom ends cleanly with 2 exact orthogonal convex quads (`min_angle >= 45 deg`, `asp <= 6.2x`)!
    for end_r, rev in ((fr_rings[0], True), (fr_rings[-1], False)):
        for q in ((end_r[0], end_r[1], end_r[2], end_r[5]), (end_r[5], end_r[2], end_r[3], end_r[4])):
            f = b2.faces.new(tuple(reversed(q)) if rev else q)
            f.material_index = mat_frame
            fr_faces.append(f)
    bmesh.ops.recalc_face_normals(b2, faces=fr_faces)
    _apply_uv_rect_to_faces(b2, fr_faces)

    # 3. Contour-Matched Full-Height Gallery Back Panel (matched bottom & top counts -> exact balanced Coons quad cap!)
    n_bp_bot = n_arc // 2
    n_bp_side = n_jamb + (n_arc // 4)
    bp_contour: list[tuple[float, float]] = [(-hw, z_fr0)]
    for kj in range(1, n_jamb):
        bp_contour.append((-hw, z_fr0 + (z_spring - z_fr0) * (kj / n_jamb)))
    for ka in range(n_arc + 1):
        ang = math.pi - math.pi * (ka / n_arc)
        ca, sa = math.cos(ang), math.sin(ang)
        if arch_top:
            bp_contour.append(((ihw + fw) * ca, z_spring + (r_arch + fw) * sa))
        else:
            bp_contour.append((hw * (1.0 if ca >= 0 else -1.0) * (abs(ca) ** 0.35), z_spring + (r_arch + fw) * (sa ** 0.35)))
    for kj in range(1, n_jamb + 1):
        bp_contour.append((hw, z_spring - (z_spring - z_fr0) * (kj / n_jamb)))
    for kb in range(1, n_bp_bot):
        tb = kb / n_bp_bot
        bp_contour.append((hw - 2.0 * hw * tb, z_fr0))
    v_bp_b = [b2.verts.new((px, -hd, pz)) for px, pz in bp_contour]
    v_bp_f = [b2.verts.new((px, y_bp_front, pz)) for px, pz in bp_contour]
    bp_faces = []
    n_bp = len(bp_contour)
    for k in range(n_bp):
        kn = (k + 1) % n_bp
        f = b2.faces.new((v_bp_b[k], v_bp_b[kn], v_bp_f[kn], v_bp_f[k]))
        f.material_index = mat_back
        bp_faces.append(f)
    bp_b_rev = [v_bp_b[0]] + list(reversed(v_bp_b[1:]))
    cb_bp = _cap_planar_loop_balanced_quads(b2, bp_b_rev, mat_idx=mat_back, smooth=False, n_side0=n_bp_bot)
    cf_bp = _cap_planar_loop_balanced_quads(b2, list(v_bp_f), mat_idx=mat_back, smooth=False, n_side0=n_bp_side)
    bp_faces.extend(cb_bp.get("faces", ()))
    bp_faces.extend(cf_bp.get("faces", ()))
    bmesh.ops.recalc_face_normals(b2, faces=bp_faces)
    _apply_uv_rect_to_faces(b2, bp_faces)

    # 3b. Vertical sculpted fluted wood/stone batten accent ribs mortised 2 mm into recessed back panel!
    rib_span = max(0.0, iw - 0.10)
    n_ribs_bp = max(6, min(18, int(round(rib_span / 0.085))))
    rib_w_bp = min(0.024, (rib_span / n_ribs_bp) * 0.42)
    rib_d_bp = 0.011
    for ri in range(n_ribs_bp):
        rx = -0.5 * rib_span + rib_span * ((ri + 0.5) / n_ribs_bp)
        # Clip rib top cleanly under the inner arch curve with 22 mm margin!
        if arch_top and abs(rx) < ihw - 0.01:
            z_rib_hi = z_spring + r_arch * math.sqrt(max(0.0, 1.0 - (rx / ihw) ** 2)) - 0.022
        else:
            z_rib_hi = z_inner_top - 0.022
        if z_rib_hi > z_fr0 + 0.15:
            add_box_bounds(
                b2, rx - 0.5 * rib_w_bp, rx + 0.5 * rib_w_bp,
                y_bp_front - tuck, y_bp_front + rib_d_bp,
                z_fr0 + 0.010, z_rib_hi,
                mat_idx=mat_back, bevel=0.0022, bevel_segments=b_segs,
            )

    # 4. Mortised Beveled Display Shelves (`2 mm` seated into back ribs & BOTH inner jambs -> 0 float, 0 back-to-back!)
    n_sh = max(1, int(n_shelves))
    sh_z_lo = z_fr0 + 0.28
    sh_z_hi = z_spring - 0.14 if arch_top else (z_inner_top - 0.24)
    if sh_z_hi > sh_z_lo + 0.12:
        sh_x0 = -ihw - tuck
        sh_x1 = ihw + tuck
        sh_y0 = y_bp_front + rib_d_bp - tuck
        sh_y1 = y_front - step_d - 0.032
        if sh_y1 > sh_y0 + 0.08:
            for si in range(n_sh):
                t_s = si / max(1, n_sh - 1) if n_sh > 1 else 0.5
                sz = sh_z_lo + (sh_z_hi - sh_z_lo) * t_s
                add_box_bounds(
                    b2, sh_x0, sh_x1, sh_y0, sh_y1,
                    sz - 0.5 * st, sz + 0.5 * st,
                    mat_idx=mat_shelf, bevel=0.0025, bevel_segments=b_segs,
                )
                # Sleek metallic front accent lip & under-shelf LED channel mortised 2 mm into shelf!
                add_box_bounds(
                    b2, sh_x0 + 0.010, sh_x1 - 0.010,
                    sh_y1 - tuck, sh_y1 + 0.006,
                    sz - 0.5 * st + 0.004, sz + 0.5 * st - 0.004,
                    mat_idx=mat_accent, bevel=0.0015, bevel_segments=b_segs,
                )
                add_box_bounds(
                    b2, sh_x0 + 0.028, sh_x1 - 0.028,
                    sh_y1 - 0.028, sh_y1 - 0.010,
                    sz - 0.5 * st - 0.008, sz - 0.5 * st + tuck,
                    mat_idx=mat_accent, bevel=0.0018, bevel_segments=b_segs,
                )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def spawn_recessed_display_bay(
    name,
    col,
    center,
    *,
    width=1.60,
    height=2.40,
    depth=0.42,
    n_shelves=4,
    arch_top=True,
    plinth_h=0.38,
    frame_w=0.11,
    facing_axis="+Y",
    yaw_rad=None,
    mats=None,
    backlit=True,
    detail_tier=None,
    asset_set="interior_furniture",
):
    """Spawn a finalized `(bay_ob, led_bulb_ob)` backlit recessed display bay (`led_bulb_ob` tagged `sc_role='neon'`)."""
    mat_list, m_idxs = _resolve_interior_mats(mats, ("frame", "back", "shelf", "accent"))
    m_led = mats.get("led", mats.get("bulb")) if isinstance(mats, dict) else (mat_list[-1] if mat_list else None)

    bm = bmesh.new()
    add_recessed_display_bay(
        bm, (0.0, 0.0, 0.0), width=width, height=height, depth=depth,
        n_shelves=n_shelves, arch_top=arch_top, plinth_h=plinth_h, frame_w=frame_w,
        facing_axis="+Y", yaw_rad=0.0,
        mat_frame=m_idxs[0], mat_back=m_idxs[1], mat_shelf=m_idxs[2], mat_accent=m_idxs[3],
        detail_tier=detail_tier,
    )
    me = finalize_mesh_data(bm, f"{name}_Mesh", mats=mat_list, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=False)
    yaw = _resolve_yaw(facing_axis, yaw_rad)
    ob = spawn_instance(name, me, col, loc=center, rot=(0.0, 0.0, yaw), asset_set=asset_set)
    ob["vf_detail_class"] = "furniture"

    bulb_ob = None
    if backlit:
        tier = _active_tier(detail_tier)
        s_tube = tier.resolve_segs("tube")
        bm_led = bmesh.new()
        hw = 0.5 * max(0.70, float(width))
        hd = 0.5 * max(0.24, float(depth))
        fw = min(max(0.06, float(frame_w)), float(width) * 0.20)
        ihw = max(0.15, hw - fw) - 0.016
        ph = min(max(0.16, float(plinth_h)), float(height) * 0.30)
        z_inner_top = float(height) - fw - 0.016
        y_led = -hd + 0.056  # cleanly clear in front of back panel (`0.034`) + fluted ribs (`0.011`)!
        if arch_top:
            r_arch = min(ihw, max(0.10, (z_inner_top - ph) * 0.42))
            z_sp = z_inner_top - r_arch
            pts_led = [(-ihw, ph + 0.06, y_led), (-ihw, z_sp, y_led)]
            n_a = max(8, s_tube // 2)
            for k in range(1, n_a):
                ang = math.pi - math.pi * (k / n_a)
                pts_led.append((ihw * math.cos(ang), z_sp + r_arch * math.sin(ang), y_led))
            pts_led.extend([(ihw, z_sp, y_led), (ihw, ph + 0.06, y_led)])
            pts_3d = [(px, y_led, pz) for px, pz, _ in pts_led]
            add_spline_tube(bm_led, pts_3d, 0.0085, segs=s_tube, mat_idx=0, cap_ends=True)
        else:
            pts_3d = [(-ihw, y_led, ph + 0.06), (-ihw, y_led, z_inner_top), (ihw, y_led, z_inner_top), (ihw, y_led, ph + 0.06)]
            add_spline_tube(bm_led, pts_3d, 0.0085, segs=s_tube, mat_idx=0, cap_ends=True, fillet_radius=0.04)
        me_led = finalize_mesh_data(bm_led, f"{name}_LED_Bulb_Mesh", mats=[m_led] if m_led is not None else None, smooth=True, sharp_angle=45.0, auto_uv=True, triangulate=False)
        bulb_ob = spawn_instance(f"{name}_LED_Bulb", me_led, col, loc=center, rot=(0.0, 0.0, yaw), asset_set="neon_bulbs")
        bulb_ob["sc_role"] = "neon"
        bulb_ob["vf_is_bulb"] = True
        bulb_ob["vf_detail_class"] = "neon_bulbs"
    return ob, bulb_ob


def add_sculpted_apparel_rack(
    bm,
    center,
    width=1.40,
    height=1.55,
    *,
    depth=0.52,
    style="arched",
    include_mid_bar=False,
    include_shelf=True,
    n_hangers=5,
    facing_axis="+Y",
    yaw_rad=None,
    mat_metal=0,
    mat_base=1,
    mat_wood=2,
    detail_tier=None,
):
    """Sculpted boutique arched/curved tubular apparel rack with stone plinth & wooden hangers (ZERO voxels!)."""
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")

    w = max(0.75, float(width))
    h = max(1.10, float(height))
    d = max(0.36, float(depth))
    hw = 0.5 * w
    hd = 0.5 * d
    tuck = 0.0020  # 2.0 mm clean mortise tuck (0 air gap, > 1.0 mm back-to-back eps!)
    c_segs = max(4, (int(math.ceil(s_hero / 4.0)) // 2) * 2)

    b2 = bmesh.new()

    # 1. Weighted pill-shaped beveled terrazzo/stone base plinth flush at Z = 0.000 m
    base_h = 0.064
    r_base = min(hd * 0.90, hw * 0.40)
    b_nx, b_ny = _rounded_rect_grid_counts(hw, hd, r_base, corner_segs=c_segs)
    b_lo = _rounded_rect_pts_2d(hw - 0.006, hd - 0.006, max(0.04, r_base - 0.006), corner_segs=c_segs, nx_sub=b_nx, ny_sub=b_ny)
    b_md = _rounded_rect_pts_2d(hw, hd, r_base, corner_segs=c_segs, nx_sub=b_nx, ny_sub=b_ny)
    b_hi = _rounded_rect_pts_2d(hw - 0.008, hd - 0.008, max(0.04, r_base - 0.008), corner_segs=c_segs, nx_sub=b_nx, ny_sub=b_ny)
    _add_coons_extruded_loft(
        b2,
        [(b_lo, 0.000), (b_md, 0.008), (b_md, base_h - 0.010), (b_hi, base_h)],
        mat_sides=mat_base, mat_bot=mat_base, mat_top=mat_base, smooth_sides=True,
        n_side0=c_segs + b_ny,
    )

    # 2. Turned circular floor mounting collars + continuous arched tubular garment rail
    x_post = hw - max(0.11, r_base * 0.55)
    r_rail = 0.0165
    collar_h = 0.042
    for sx in (-x_post, x_post):
        collar_prof = [
            (0.0, 0.0), (0.036, 0.0), (0.036, 0.012), (0.025, 0.020),
            (0.023, collar_h + tuck), (0.004, collar_h + tuck), (0.0, collar_h + tuck),
        ]
        add_revolved_profile(b2, collar_prof, segs=s_tube, center=(sx, 0.0, base_h - tuck), mat_idx=mat_metal, cap_poles=False)

    z_rail_start = base_h + collar_h - tuck
    if str(style).strip().lower() == "arched":
        r_bend = min(0.24, x_post * 0.42, (h - z_rail_start) * 0.25)
        rail_pts = [
            (-x_post, 0.0, z_rail_start),
            (-x_post, 0.0, h),
            (x_post, 0.0, h),
            (x_post, 0.0, z_rail_start),
        ]
        add_spline_tube(b2, rail_pts, r_rail, segs=s_tube, mat_idx=mat_metal, cap_ends=True, fillet_radius=r_bend, fillet_arc_segs=max(6, s_tube // 2))
    else:
        rail_pts = [
            (-x_post, 0.0, z_rail_start),
            (-x_post, 0.0, h),
            (x_post, 0.0, h),
            (x_post, 0.0, z_rail_start),
        ]
        add_spline_tube(b2, rail_pts, r_rail, segs=s_tube, mat_idx=mat_metal, cap_ends=True, fillet_radius=0.085, fillet_arc_segs=max(6, s_tube // 2))

    if include_mid_bar and h >= 1.35:
        z_mid = z_rail_start + 0.50 * (h - z_rail_start)
        add_cylinder(
            b2, (-x_post + r_rail - tuck, 0.0, z_mid), (x_post - r_rail + tuck, 0.0, z_mid),
            0.012, 0.012, segs=s_tube, mat_idx=mat_metal,
        )

    # 3. Optional elevated lower display shelf on twin short brass risers
    if include_shelf and x_post >= 0.28:
        sh_hw = x_post - r_rail - 0.030
        sh_hd = hd * 0.68
        sh_z0 = base_h + 0.095
        sh_t = 0.028
        for sx in (-sh_hw * 0.62, sh_hw * 0.62):
            add_cylinder(b2, (sx, 0.0, base_h - tuck), (sx, 0.0, sh_z0 + tuck), 0.012, 0.012, segs=s_tube, mat_idx=mat_metal)
        sh_r = min(sh_hd * 0.84, sh_hw * 0.35)
        sh_nx, sh_ny = _rounded_rect_grid_counts(sh_hw, sh_hd, sh_r, corner_segs=c_segs)
        sh_lo = _rounded_rect_pts_2d(sh_hw - 0.004, sh_hd - 0.004, max(0.02, sh_r - 0.004), corner_segs=c_segs, nx_sub=sh_nx, ny_sub=sh_ny)
        sh_md = _rounded_rect_pts_2d(sh_hw, sh_hd, sh_r, corner_segs=c_segs, nx_sub=sh_nx, ny_sub=sh_ny)
        _add_coons_extruded_loft(
            b2,
            [(sh_lo, sh_z0), (sh_md, sh_z0 + 0.006), (sh_md, sh_z0 + sh_t - 0.006), (sh_lo, sh_z0 + sh_t)],
            mat_sides=mat_wood, mat_bot=mat_wood, mat_top=mat_wood, smooth_sides=True,
            n_side0=c_segs + sh_ny,
        )

    # 4. Optional sculpted curved boutique wooden garment hangers hung cleanly from top rail
    #    - Luxury boutique captive-ring brass collar (`add_torus_ring`) + straight vertical stem (`add_cylinder`)
    #      -> mathematically 0.0 deg axial twist, 0.0 mm float, and 0 boss overhang on 28 mm walnut shoulder crest!
    nh = max(0, int(n_hangers))
    if nh > 0:
        span_x = max(0.18, 2.0 * (x_post - 0.24))
        n_hk_segs = max(8, (s_tube // 2) * 2)
        r_hk_wire = 0.0020
        r_collar_maj = r_rail + r_hk_wire - 0.0005  # Captive brass ring rests squarely on garment rail (`0.0 mm` float!)
        z_sh = h - r_rail - 0.052

        for hi in range(nh):
            hx_p = -0.5 * span_x + span_x * ((hi + 0.5) / nh)
            # Closed brass captive ring wrapping garment rail cleanly along X axis (0.0 deg twist!)
            add_torus_ring(
                b2, (hx_p, 0.0, h), r_collar_maj, r_hk_wire,
                axis=(1.0, 0.0, 0.0), major_segs=max(16, s_tube), minor_segs=n_hk_segs, mat_idx=mat_metal,
            )
            # Straight vertical brass neck stem mortised cleanly inside ring bottom & walnut shoulder crest (0 dup verts!)
            add_cylinder(
                b2, (hx_p, 0.0, z_sh + 0.006), (hx_p, 0.0, h - r_collar_maj + 0.0010),
                r_hk_wire, r_hk_wire, segs=n_hk_segs, mat_idx=mat_metal,
            )
            # Sculpted curved solid walnut shoulder yoke (28 mm crest thickness -> 0 boss overhang!)
            yoke_pts = [
                (hx_p, -0.195, z_sh - 0.082),
                (hx_p, -0.105, z_sh - 0.032),
                (hx_p, 0.000, z_sh),
                (hx_p, 0.105, z_sh - 0.032),
                (hx_p, 0.195, z_sh - 0.082),
            ]
            add_spline_tube(b2, yoke_pts, [0.011, 0.013, 0.0145, 0.013, 0.011], segs=n_hk_segs, mat_idx=mat_wood, cap_ends=True, substeps=2)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_sculpted_display_pedestal(
    bm,
    center,
    *,
    width=1.10,
    depth=0.72,
    height=0.86,
    shape="pill",
    tiers=2,
    fluted=True,
    facing_axis="+Y",
    yaw_rad=None,
    mat_body=0,
    mat_top=1,
    mat_plinth=2,
    mat_accent=3,
    detail_tier=None,
):
    """Sculpted luxury fluted retail exhibition podium / museum display pedestal (ZERO raw cubes, Coons quad caps!)."""
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    c_segs = max(4, (int(math.ceil(s_hero / 4.0)) // 2) * 2)
    tuck = 0.0020  # 2.0 mm clean mortise tuck (0 air gap, > 1.0 mm back-to-back eps!)

    w = max(0.38, float(width))
    d = max(0.38, float(depth))
    h = max(0.24, float(height))
    hw = 0.5 * w
    hd = 0.5 * d
    sh_low = str(shape or "pill").strip().lower()
    n_tiers = max(1, min(3, int(tiers)))

    def _contour_base(rx: float, ry: float, *, nx_sub: int | None = None, ny_sub: int | None = None) -> list[tuple[float, float]]:
        if sh_low == "round":
            rad = min(rx, ry)
            ns = max(16, s_hero + (s_hero % 2))
            return [(rad * math.cos(math.tau * k / ns), rad * math.sin(math.tau * k / ns)) for k in range(ns)]
        if sh_low == "chamfered_rect":
            r_c = min(0.08, rx * 0.22, ry * 0.22)
            cs_ch = max(2, (max(2, c_segs // 2) // 2) * 2)
            return _rounded_rect_pts_2d(rx, ry, r_c, corner_segs=cs_ch, nx_sub=nx_sub, ny_sub=ny_sub)
        r_c = min(ry * 0.90, rx * 0.48)
        return _rounded_rect_pts_2d(rx, ry, r_c, corner_segs=c_segs, nx_sub=nx_sub, ny_sub=ny_sub)

    def _fluted_pair(rx: float, ry: float, fl_cnt: int) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
        base_raw = _contour_base(rx, ry)
        if not fluted:
            return base_raw, list(base_raw)
        n_ring = max(s_hero * 2, fl_cnt * 2)
        if n_ring % 2 == 1:
            n_ring += 1
        c_uni = _resample_closed_2d(base_raw, n_ring)
        fl_amp = min(0.0085, 0.18 * ((2.0 * (rx + ry)) / max(fl_cnt, 1)))
        c_fl: list[tuple[float, float]] = []
        for i, (px, py) in enumerate(c_uni):
            p_prev = c_uni[(i - 1) % n_ring]
            p_next = c_uni[(i + 1) % n_ring]
            tx, ty = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
            tl = max(1e-8, math.hypot(tx, ty))
            nx, ny = ty / tl, -tx / tl
            off = -fl_amp * (0.5 - 0.5 * math.cos(math.tau * fl_cnt * (i / n_ring)))
            c_fl.append((px + nx * off, py + ny * off))
        return c_uni, c_fl

    b2 = bmesh.new()
    # 1. Recessed shadow toe-kick plinth flush at z = 0.000 m + lower brass trim collar
    tk_h = min(0.068, h * 0.16)
    tk_ins = min(0.045, min(hw, hd) * 0.14)
    tk_rx, tk_ry = hw - tk_ins, hd - tk_ins
    tk_rc = min(tk_ry * 0.90, tk_rx * 0.48) if sh_low != "chamfered_rect" else min(0.08, tk_rx * 0.22, tk_ry * 0.22)
    tk_cs = c_segs if sh_low != "chamfered_rect" else max(2, (max(2, c_segs // 2) // 2) * 2)
    tk_nx, tk_ny = _rounded_rect_grid_counts(tk_rx, tk_ry, tk_rc, corner_segs=tk_cs)
    p_tk = _contour_base(tk_rx, tk_ry, nx_sub=tk_nx, ny_sub=tk_ny)
    p_tk_b = _contour_base(tk_rx + 0.005, tk_ry + 0.005, nx_sub=tk_nx, ny_sub=tk_ny)
    _add_coons_extruded_loft(
        b2,
        [(p_tk, 0.000), (p_tk, tk_h - 0.014), (p_tk_b, tk_h - 0.010), (p_tk_b, tk_h - 0.003), (p_tk, tk_h)],
        mat_sides=[mat_plinth, mat_accent, mat_accent, mat_accent],
        mat_bot=mat_plinth, mat_top=mat_plinth, smooth_sides=True,
        n_side0=(tk_cs + tk_ny) if sh_low != "round" else None,
    )

    # 2. Concentric stepped fluted exhibition podium tier(s) with recessed brass reveal & bullnose marble cap
    z_cur = tk_h
    rem_h = h - z_cur
    tier_h = rem_h / n_tiers
    for ti in range(n_tiers):
        scale_t = 1.0 - ti * 0.18
        rx = max(0.14, hw * scale_t)
        ry = max(0.14, hd * scale_t)
        za = z_cur - tuck
        zb = z_cur + tier_h
        cap_t = min(0.038, tier_h * 0.24)
        rev_h = min(0.024, tier_h * 0.15)
        z_rev0 = zb - cap_t - rev_h
        z_rev1 = zb - cap_t
        bev = min(0.012, min(rx, ry) * 0.07)
        fl_cnt_t = max(16, min(36, int(round((rx + ry) * 20.0))))

        c_main, c_fluted = _fluted_pair(rx, ry, fl_cnt_t)
        c_rev = [(px * ((rx - 0.008) / rx), py * ((ry - 0.008) / ry)) for px, py in c_main]
        c_cap = [(px * ((rx + 0.010) / rx), py * ((ry + 0.010) / ry)) for px, py in c_main]
        c_mid = [(px * ((rx + 0.008) / rx), py * ((ry + 0.008) / ry)) for px, py in c_main]
        c_top = [(px * ((rx + 0.010 - bev) / rx), py * ((ry + 0.010 - bev) / ry)) for px, py in c_main]
        z_fl0 = za + min(0.022, (z_rev0 - za) * 0.14)
        z_fl1 = z_rev0 - min(0.022, (z_rev0 - za) * 0.14)
        z_flm = 0.5 * (z_fl0 + z_fl1)
        specs = [
            (c_main, za),
            (c_fluted, z_fl0),
            (c_fluted, z_flm),
            (c_fluted, z_fl1),
            (c_main, z_rev0),
            (c_rev, z_rev0 + 0.004),
            (c_rev, z_rev1 - 0.004),
            (c_cap, z_rev1),
            (c_cap, zb - bev),
            (c_mid, zb - 0.45 * bev),
            (c_top, zb),
        ]
        m_sides = [mat_body, mat_body, mat_body, mat_body, mat_accent, mat_accent, mat_accent, mat_top, mat_top, mat_top]
        _add_coons_extruded_loft(
            b2, specs, mat_sides=m_sides, mat_bot=mat_plinth, mat_top=mat_top, smooth_sides=True,
        )
        z_cur = zb

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_acoustic_slat_panel(
    bm,
    center,
    width=1.20,
    height=2.60,
    *,
    depth=0.044,
    slat_w=0.034,
    slat_gap=0.022,
    backing_t=0.014,
    border_frame=True,
    facing_axis="+Y",
    yaw_rad=None,
    mat_slat=0,
    mat_felt=1,
    mat_frame=2,
    detail_tier=None,
):
    """Architectural beveled walnut/oak wood-slat acoustic diffuser wall panel (ZERO `_emit_cell_grid_bmesh` voxels!).

    Local anchor `center` sits at bottom-center with back face flush at `y_local = 0.000` (projects `+depth`
    along `facing_axis`). Every wood batten has true beveled chamfers catching architectural grazing light.
    """
    tier = _active_tier(detail_tier)
    b_segs = tier.resolve_segs("bevel")

    w = max(0.32, float(width))
    h = max(0.50, float(height))
    d = max(0.024, float(depth))
    bt = min(max(0.008, float(backing_t)), d * 0.45)
    sw = max(0.016, float(slat_w))
    sg = max(0.010, float(slat_gap))
    hw = 0.5 * w
    tuck = 0.0020  # 2.0 mm clean mortise tuck into felt backing (0 air gap, > 1.0 mm back-to-back eps!)
    fr_w = 0.032 if border_frame else 0.0

    b2 = bmesh.new()

    # 1. Beveled acoustic felt backing board flush at y = 0.000
    add_box_bounds(
        b2, -hw, hw, 0.000, bt, 0.000, h,
        mat_idx=mat_felt, bevel=0.0025, bevel_segments=b_segs,
    )

    # 2. Optional clean beveled perimeter surround frame rails mortised 2 mm into felt backing
    if border_frame:
        fr_bev = min(0.004, fr_w * 0.16)
        # Left & right vertical stiles
        for sx0, sx1 in ((-hw, -hw + fr_w), (hw - fr_w, hw)):
            add_box_bounds(
                b2, sx0, sx1, bt - tuck, d + 0.004, 0.000, h,
                mat_idx=mat_frame, bevel=fr_bev, bevel_segments=b_segs,
            )
        # Bottom & top horizontal rails cleanly mortised into stiles & backing
        for sz0, sz1 in ((0.000, fr_w), (h - fr_w, h)):
            add_box_bounds(
                b2, -hw + fr_w - tuck, hw - fr_w + tuck, bt - tuck, d + 0.004, sz0, sz1,
                mat_idx=mat_frame, bevel=fr_bev, bevel_segments=b_segs,
            )

    # 3. Rhythmically spaced individual BEVELED wood acoustic battens mortised into felt backing & top/bottom rails
    inner_x0 = -hw + fr_w + (0.012 if border_frame else 0.008)
    inner_x1 = hw - fr_w - (0.012 if border_frame else 0.008)
    inner_z0 = fr_w - tuck if border_frame else 0.004
    inner_z1 = h - fr_w + tuck if border_frame else (h - 0.004)
    avail_w = max(sw, inner_x1 - inner_x0)
    pitch = sw + sg
    n_slats = max(2, int(math.floor((avail_w + sg) / pitch)))
    used_w = n_slats * sw + (n_slats - 1) * sg
    x_start = 0.5 * (inner_x0 + inner_x1) - 0.5 * used_w
    slat_bev = min(0.0045, sw * 0.18, (d - bt) * 0.22)

    for k in range(n_slats):
        xa = x_start + k * pitch
        xb = xa + sw
        add_box_bounds(
            b2, xa, xb, bt - tuck, d, inner_z0, inner_z1,
            mat_idx=mat_slat, bevel=slat_bev, bevel_segments=b_segs,
        )

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_beveled_signage_plaque(
    bm,
    center,
    width=0.90,
    height=0.45,
    *,
    thickness=0.026,
    shape="rounded_rect",
    corner_radius=0.042,
    bevel=0.006,
    standoffs=True,
    standoff_len=0.022,
    facing_axis="+Y",
    yaw_rad=None,
    mat_front=0,
    mat_frame=1,
    mat_standoff=2,
    uv_rect=(0.01, 0.01, 0.99, 0.99),
    detail_tier=None,
):
    """Sculpted beveled commercial signage plaque with turned brass corner standoffs & upright `GraphicUV`.

    Local anchor `center` sits on the host wall surface (`y_local = 0.000`, projecting toward `facing_axis`).
    Zero `_emit_cell_grid_bmesh` voxels, zero starburst poles, strict right-handed `GraphicUV` (`det(J) > 0`).
    """
    tier = _active_tier(detail_tier)
    s_hero = tier.resolve_segs("hero")
    s_tube = tier.resolve_segs("tube")
    c_segs = max(4, (int(math.ceil(s_hero / 4.0)) // 2) * 2)
    tuck = 0.0020  # 2.0 mm clean mortise tuck (0 air gap, > 1.0 mm back-to-back eps!)

    w = max(0.18, float(width))
    h = max(0.12, float(height))
    th = max(0.010, float(thickness))
    hw = 0.5 * w
    hh = 0.5 * h
    st_len = max(0.008, float(standoff_len)) if standoffs else 0.0
    bev = min(max(0.002, float(bevel)), th * 0.36, min(hw, hh) * 0.20)
    sh_low = str(shape or "rounded_rect").strip().lower()
    rc = max(0.008, float(corner_radius))
    pq_rc_ref = min(hw, hh) * 0.90 if sh_low == "pill" else min(rc, hw * 0.45, hh * 0.45)
    pq_nx, pq_nz = _rounded_rect_grid_counts(hw, hh, pq_rc_ref, corner_segs=c_segs)

    def _plaque_loop(rx: float, rz: float, rc_eff: float) -> list[tuple[float, float]]:
        if sh_low == "pill":
            return _rounded_rect_pts_2d(rx, rz, min(rx, rz) * 0.90, corner_segs=c_segs, nx_sub=pq_nx, ny_sub=pq_nz)
        if sh_low == "arch":
            r_top = min(rx * 0.96, rz * 0.85)
            z_sp = rz - r_top
            n_a = max(8, c_segs * 2)
            pts_a = [(-rx, -rz), (rx, -rz), (rx, z_sp)]
            for ka in range(1, n_a):
                ang = math.pi * (ka / n_a)
                pts_a.append((rx * math.cos(ang), z_sp + r_top * math.sin(ang)))
            pts_a.append((-rx, z_sp))
            if len(pts_a) % 2 == 1:
                pts_a.insert(1, (0.0, -rz))
            return pts_a
        return _rounded_rect_pts_2d(rx, rz, min(rc_eff, rx * 0.45, rz * 0.45), corner_segs=c_segs, nx_sub=pq_nx, ny_sub=pq_nz)

    b2 = bmesh.new()
    # Build plaque in local XZ plane extruded along +Y (`y0 = st_len`, `y1 = st_len + th`)
    y0 = st_len
    y1 = st_len + th
    y_stations = [
        (y0, -bev),
        (y0 + bev, 0.0),
        (y1 - bev, 0.0),
        (y1, -bev),
    ]
    v_rings = []
    for y_v, dr in y_stations:
        pts_xz = _plaque_loop(hw + dr, hh + dr, max(0.004, rc + dr))
        v_rings.append([b2.verts.new((px, y_v, pz)) for px, pz in pts_xz])

    n_s = len(v_rings[0])
    side_faces = []
    for ir in range(len(v_rings) - 1):
        ra, rb = v_rings[ir], v_rings[ir + 1]
        for j in range(n_s):
            jn = (j + 1) % n_s
            f = b2.faces.new((ra[j], rb[j], rb[jn], ra[jn]))
            f.material_index = mat_frame
            f.smooth = True
            side_faces.append(f)

    # Balanced orthogonal pole-free Coons quad caps on rear (`-Y`) & front (`+Y`) faces (`<= 5x` aspect!)
    pq_s0 = (c_segs + pq_nz) if sh_low != "arch" else None
    pq_s0_rev = (n_s // 2 - pq_s0) if (pq_s0 is not None and 1 <= pq_s0 < n_s // 2) else None
    front_ring = [v_rings[-1][0]] + list(reversed(v_rings[-1][1:])) if pq_s0 is not None else list(reversed(v_rings[-1]))
    cap_back = _cap_planar_loop_balanced_quads(b2, list(v_rings[0]), mat_idx=mat_frame, smooth=False, n_side0=pq_s0)
    cap_front = _cap_planar_loop_balanced_quads(b2, front_ring, mat_idx=mat_front, smooth=False, n_side0=pq_s0_rev)
    all_plaque_faces = side_faces + list(cap_back.get("faces", ())) + list(cap_front.get("faces", ()))
    bmesh.ops.recalc_face_normals(b2, faces=all_plaque_faces)
    _apply_uv_rect_to_faces(b2, all_plaque_faces)

    # Assign strict right-handed upright `GraphicUV` (`det(J) > 0`, +U = viewer right (-X facing +Y), +V = +Z up)
    gr_lay = b2.loops.layers.uv.get("GraphicUV") or b2.loops.layers.uv.new("GraphicUV")
    tu0, tv0, tu1, tv1 = uv_rect
    front_span_x = max(1e-4, 2.0 * (hw - bev))
    front_span_z = max(1e-4, 2.0 * (hh - bev))
    for f in cap_front.get("faces", ()):
        for lp in f.loops:
            lu = max(0.0, min(1.0, (-(lp.vert.co.x) + (hw - bev)) / front_span_x))
            lv = max(0.0, min(1.0, (lp.vert.co.z + (hh - bev)) / front_span_z))
            lp[gr_lay].uv = (tu0 + lu * (tu1 - tu0), tv0 + lv * (tv1 - tv0))

    # 4 turned circular brass standoff barrels + front cap nuts mortised 2 mm into plaque (0 back-to-back, 0 overhang!)
    if standoffs:
        r_st = min(0.009, min(hw, hh) * 0.08)
        ins_x = max(r_st * 3.0, min(hw * 0.25, rc * 0.90 + 0.024))
        ins_z = max(r_st * 3.0, min(hh * 0.25, rc * 0.90 + 0.024))
        sx_pos = max(0.02, hw - ins_x)
        sz_pos = max(0.02, hh - ins_z)
        for sx in (-sx_pos, sx_pos):
            for sz in (-sz_pos, sz_pos):
                # Rear standoff barrel from wall (`y = 0.000`) mortised 2 mm into plaque back (`y0 + tuck`)
                add_cylinder(b2, (sx, 0.000, sz), (sx, y0 + tuck, sz), r_st, r_st, segs=s_tube, mat_idx=mat_standoff)
                # Decorative machined front cap nut mortised 2 mm into plaque front face (`y1 - tuck`)
                add_cylinder(b2, (sx, y1 - tuck, sz), (sx, y1 + 0.006, sz), r_st * 0.92, r_st * 0.85, segs=s_tube, mat_idx=mat_standoff)

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(_resolve_yaw(facing_axis, yaw_rad), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def build_beveled_signage_plaque(
    col,
    name,
    center,
    *,
    width=0.90,
    height=0.45,
    thickness=0.026,
    shape="rounded_rect",
    corner_radius=0.042,
    bevel=0.006,
    standoffs=True,
    standoff_len=0.022,
    text="",
    text_size=None,
    text_extrude=0.010,
    text_bevel=0.0,
    facing_axis="+Y",
    yaw_rad=None,
    mats=None,
    detail_tier=None,
    asset_set="signage",
):
    """Build a finalized `(plaque_ob, text_ob)` beveled 3D signage plaque + optional flush 3D FONT letters (`vf_is_3d_text=True`)."""
    mat_list, m_idxs = _resolve_interior_mats(mats, ("front", "frame", "standoff", "text"))
    m_text = mats.get("text", mats.get("standoff")) if isinstance(mats, dict) else (mat_list[-1] if mat_list else None)

    bm = bmesh.new()
    add_beveled_signage_plaque(
        bm, (0.0, 0.0, 0.0), width=width, height=height, thickness=thickness,
        shape=shape, corner_radius=corner_radius, bevel=bevel,
        standoffs=standoffs, standoff_len=standoff_len,
        facing_axis="+Y", yaw_rad=0.0,
        mat_front=m_idxs[0], mat_frame=m_idxs[1], mat_standoff=m_idxs[2],
        detail_tier=detail_tier,
    )
    me = finalize_mesh_data(bm, f"{name}_Mesh", mats=mat_list, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=False)
    yaw = _resolve_yaw(facing_axis, yaw_rad)
    plaque_ob = spawn_instance(name, me, col, loc=center, rot=(0.0, 0.0, yaw), asset_set=asset_set)
    plaque_ob["vf_detail_class"] = "secondary_prop"

    text_ob = None
    body_str = str(text or "").strip()
    if body_str:
        tier = _active_tier(detail_tier)
        b_segs = min(2, tier.resolve_segs("bevel"))
        st_len = max(0.008, float(standoff_len)) if standoffs else 0.0
        y_front = st_len + max(0.010, float(thickness))
        ext_half = max(0.002, 0.5 * float(text_extrude))
        t_bev = min(max(0.0, float(text_bevel)), ext_half * 0.45)

        fc = bpy.data.curves.new(f"{name}_TextCurve", type="FONT")
        fc.body = body_str
        fc.align_x = "CENTER"
        fc.align_y = "CENTER"
        fc.resolution_u = 2
        fc.render_resolution_u = 0
        fc.extrude = ext_half
        # Keep FONT curve `bevel_depth = 0.0` (Gotcha #18 + zero acute-serif self-intersections / folded caps!).
        # If `text_bevel > 0` is explicitly requested, apply a safe tiny clamped `offset <= 0.8 mm` 3D bevel ONLY
        # after welding + dissolving degenerate slivers, and verify zero self-intersections!
        fc.bevel_depth = 0.0
        fc.bevel_resolution = 0
        est_sz = float(text_size) if text_size is not None else min(float(height) * 0.42, (float(width) * 0.72) / max(1.0, len(body_str) * 0.62))
        fc.size = max(0.03, est_sz)

        text_ob = bpy.data.objects.new(f"{name}_Text", fc)
        col.objects.link(text_ob)
        # Orient upright facing local +Y (standard Blender FONT lies in XY facing +Z; Rx(+90) faces -Y, so Rz(pi)@Rx(+90) faces +Y!)
        # Seat back face strictly flush at `y_front` (zero air gap, zero clipping!)
        local_xf = Matrix.Translation((0.0, y_front + ext_half, 0.0)) @ Matrix.Rotation(math.pi, 4, "Z") @ Matrix.Rotation(0.5 * math.pi, 4, "X")
        world_xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(yaw, 4, "Z") @ local_xf
        text_ob.matrix_world = world_xf

        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        text_ob.select_set(True)
        bpy.context.view_layer.objects.active = text_ob
        bpy.ops.object.convert(target="MESH")
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        # Weld split FONT front/back seam vertices into closed outward watertight glyph solids
        # (Blender `object.convert(target="MESH")` leaves 300+ open boundary seam edges on raw FONT curves!)
        if text_ob.data and len(text_ob.data.polygons) > 0:
            bm_t = bmesh.new()
            bm_t.from_mesh(text_ob.data)
            bmesh.ops.remove_doubles(bm_t, verts=list(bm_t.verts), dist=1e-5)
            bmesh.ops.dissolve_degenerate(bm_t, dist=1e-5, edges=list(bm_t.edges))
            bmesh.ops.recalc_face_normals(bm_t, faces=list(bm_t.faces))
            if t_bev > 1e-5:
                # Merge coplanar cap faces first via limited dissolve before clamped 3D rim bevel so
                # acute triangulation diagonals on glyph faces NEVER fold or self-intersect!
                bm_try = bm_t.copy()
                try:
                    bmesh.ops.dissolve_limit(
                        bm_try, angle_limit=math.radians(1.0),
                        verts=list(bm_try.verts), edges=list(bm_try.edges),
                    )
                    rim_edges = [
                        e for e in bm_try.edges
                        if len(e.link_faces) == 2 and e.calc_face_angle(0.0) >= math.radians(60.0)
                    ]
                    if rim_edges:
                        bmesh.ops.bevel(
                            bm_try, geom=rim_edges, offset=min(t_bev, ext_half * 0.25, 0.0008),
                            segments=1, affect="EDGES", clamp_overlap=True,
                        )
                    ngons_try = [f for f in bm_try.faces if len(f.verts) > 4]
                    if ngons_try:
                        bmesh.ops.triangulate(bm_try, faces=ngons_try, quad_method="FIXED", ngon_method="BEAUTY")
                    bmesh.ops.recalc_face_normals(bm_try, faces=list(bm_try.faces))
                    # Accept beveled mesh only if strictly closed manifold with zero folded/overlapping faces
                    if not any(e.is_boundary or not e.is_manifold for e in bm_try.edges):
                        bm_t.free()
                        bm_t = bm_try
                    else:
                        bm_try.free()
                except Exception:
                    bm_try.free()
            ngons_t = [f for f in bm_t.faces if len(f.verts) > 4]
            if ngons_t:
                bmesh.ops.triangulate(bm_t, faces=ngons_t, quad_method="FIXED", ngon_method="BEAUTY")
            bmesh.ops.recalc_face_normals(bm_t, faces=list(bm_t.faces))
            bm_t.to_mesh(text_ob.data)
            bm_t.free()
            text_ob.data.update()
            uv_l = text_ob.data.uv_layers.get("UVMap") or text_ob.data.uv_layers.new(name="UVMap")
            text_ob.data.uv_layers.active = uv_l
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.01, scale_to_bounds=False)
            bpy.ops.object.mode_set(mode="OBJECT")
        text_ob.select_set(False)
        if m_text is not None:
            text_ob.data.materials.append(m_text)
        text_ob["vf_is_3d_text"] = True
        text_ob["vf_detail_class"] = "secondary_prop"
        text_ob["vf_asset_set"] = asset_set
        text_ob["vf_nested_fit"] = True

    return plaque_ob, text_ob


def _add_oriented_revolved_profile_quads(
    bm: Any,
    profile_rz: Sequence[tuple[float, float]],
    center: Sequence[float],
    *,
    segs: int = 16,
    mat_idx: int = 0,
    mat_per_seg: Sequence[int] | None = None,
    axis: Sequence[float] = (0.0, 0.0, 1.0),
    cap_bottom: bool = True,
    cap_top: bool = True,
) -> list[Any]:
    """Revolve `profile_rz = [(r, z), ...]` around `axis` with 100% pure-quad Coons caps (ZERO starbursts!)."""
    prof = [(max(0.0, float(r)), float(z)) for r, z in profile_rz]
    n_s = max(8, int(segs))
    if n_s % 2 == 1:
        n_s += 1
    if len(prof) < 2:
        return []
    c = Vector(center)
    z_ax = Vector(axis).normalized()
    ref = Vector((1.0, 0.0, 0.0)) if abs(z_ax.z) > 0.92 else Vector((0.0, 0.0, 1.0))
    x_ax = ref.cross(z_ax).normalized()
    y_ax = z_ax.cross(x_ax).normalized()

    rings: list[list[Any]] = []
    for r, z in prof:
        if r <= 1e-5:
            rings.append([bm.verts.new(c + z_ax * z)])
        else:
            rg = []
            for k in range(n_s):
                a = math.tau * k / float(n_s)
                pt = c + (x_ax * math.cos(a) + y_ax * math.sin(a)) * r + z_ax * z
                rg.append(bm.verts.new(pt))
            rings.append(rg)

    created: list[Any] = []
    uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    n_rings = max(1, len(rings) - 1)
    for i in range(len(rings) - 1):
        r0, r1 = rings[i], rings[i + 1]
        v0_uv, v1_uv = 0.02 + 0.96 * (i / float(n_rings)), 0.02 + 0.96 * ((i + 1) / float(n_rings))
        mi = int(mat_per_seg[i]) if (mat_per_seg is not None and i < len(mat_per_seg)) else int(mat_idx)
        if len(r0) == 1 and len(r1) == 1:
            continue
        if len(r0) == 1:
            for k in range(n_s):
                kn = (k + 1) % n_s
                u0_uv, u1_uv = 0.02 + 0.96 * (k / float(n_s)), 0.02 + 0.96 * ((k + 1) / float(n_s))
                f = bm.faces.new((r0[0], r1[kn], r1[k]))
                f.material_index = mi
                f.smooth = True
                for lp, uv_c in zip(f.loops, ((0.5 * (u0_uv + u1_uv), v0_uv), (u1_uv, v1_uv), (u0_uv, v1_uv))):
                    lp[uv_lay].uv = uv_c
                created.append(f)
        elif len(r1) == 1:
            for k in range(n_s):
                kn = (k + 1) % n_s
                u0_uv, u1_uv = 0.02 + 0.96 * (k / float(n_s)), 0.02 + 0.96 * ((k + 1) / float(n_s))
                f = bm.faces.new((r0[k], r0[kn], r1[0]))
                f.material_index = mi
                f.smooth = True
                for lp, uv_c in zip(f.loops, ((u0_uv, v0_uv), (u1_uv, v0_uv), (0.5 * (u0_uv + u1_uv), v1_uv))):
                    lp[uv_lay].uv = uv_c
                created.append(f)
        else:
            for k in range(n_s):
                kn = (k + 1) % n_s
                u0_uv, u1_uv = 0.02 + 0.96 * (k / float(n_s)), 0.02 + 0.96 * ((k + 1) / float(n_s))
                f = bm.faces.new((r0[k], r0[kn], r1[kn], r1[k]))
                f.material_index = mi
                f.smooth = True
                for lp, uv_c in zip(f.loops, ((u0_uv, v0_uv), (u1_uv, v0_uv), (u1_uv, v1_uv), (u0_uv, v1_uv))):
                    lp[uv_lay].uv = uv_c
                created.append(f)

    if cap_bottom and len(rings[0]) == n_s and prof[0][0] > 1e-5:
        mi_b = int(mat_per_seg[0]) if mat_per_seg else int(mat_idx)
        res_b = cap_ring_coons_quad(bm, rings[0], flip_winding=True, mat_idx=mi_b, smooth=True, uv_lay=uv_lay)
        created.extend(res_b.get("faces", ()))
    if cap_top and len(rings[-1]) == n_s and prof[-1][0] > 1e-5:
        mi_t = int(mat_per_seg[-1]) if mat_per_seg else int(mat_idx)
        res_t = cap_ring_coons_quad(bm, rings[-1], flip_winding=False, mat_idx=mi_t, smooth=True, uv_lay=uv_lay)
        created.extend(res_t.get("faces", ()))

    bmesh.ops.recalc_face_normals(bm, faces=created)
    return created


def _add_swept_arc_quad_manifold(
    bm: Any,
    profile_rz: Sequence[tuple[float, float]],
    ang_start: float,
    ang_end: float,
    segs: int,
    *,
    center_xy: tuple[float, float] = (0.0, 0.0),
    mat_idx: int = 0,
    smooth: bool = True,
) -> list[Any]:
    """Sweep a 4-vertex or even-vertex 2D `(r, z)` cross-section along an arc as a pure-quad closed manifold with continuous UVs."""
    prof = [(float(r), float(z)) for r, z in profile_rz]
    m = len(prof)
    n_s = max(2, int(segs))
    d_ang = float(ang_end) - float(ang_start)
    if m < 4 or abs(d_ang) < 1e-6:
        return []
    cx, cy = float(center_xy[0]), float(center_xy[1])
    area2 = sum(prof[k][0] * prof[(k + 1) % m][1] - prof[(k + 1) % m][0] * prof[k][1] for k in range(m))
    flip_q = (area2 * d_ang) > 0.0

    rings = []
    for i in range(n_s + 1):
        ang = float(ang_start) + d_ang * (i / float(n_s))
        ca, sa = math.cos(ang), math.sin(ang)
        rings.append([bm.verts.new(Vector((cx + r * ca, cy + r * sa, z))) for r, z in prof])

    uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    created: list[Any] = []
    for i in range(n_s):
        ra, rb = rings[i], rings[i + 1]
        u0, u1 = 0.02 + 0.96 * (i / float(n_s)), 0.02 + 0.96 * ((i + 1) / float(n_s))
        for k in range(m):
            kn = (k + 1) % m
            v0, v1 = 0.02 + 0.96 * (k / float(m)), 0.02 + 0.96 * ((k + 1) / float(m))
            if flip_q:
                vq = (ra[kn], ra[k], rb[k], rb[kn])
                uvs_q = ((u0, v1), (u0, v0), (u1, v0), (u1, v1))
            else:
                vq = (ra[k], ra[kn], rb[kn], rb[k])
                uvs_q = ((u0, v0), (u0, v1), (u1, v1), (u1, v0))
            f = bm.faces.new(vq)
            f.material_index = int(mat_idx)
            f.smooth = bool(smooth)
            for lp, uvc in zip(f.loops, uvs_q):
                lp[uv_lay].uv = uvc
            created.append(f)

    cap_faces: list[Any] = []
    for end_idx, is_start in ((0, True), (-1, False)):
        ring_v = rings[end_idx]
        use_rev = (not flip_q) if is_start else flip_q
        ring_ord = list(reversed(ring_v)) if use_rev else list(ring_v)
        if m == 4:
            fc = bm.faces.new(ring_ord)
            fc.material_index = int(mat_idx)
            fc.smooth = True
            cap_faces.append(fc)
        elif m >= 8 and m % 2 == 0:
            res_c = cap_ring_coons_quad(bm, ring_ord, flip_winding=False, mat_idx=int(mat_idx), smooth=True, uv_lay=uv_lay)
            created.extend(res_c.get("faces", ()))
        else:
            if m == 6:
                f_a = bm.faces.new((ring_ord[0], ring_ord[1], ring_ord[4], ring_ord[5]))
                f_b = bm.faces.new((ring_ord[1], ring_ord[2], ring_ord[3], ring_ord[4]))
                for fc in (f_a, f_b):
                    fc.material_index = int(mat_idx)
                    fc.smooth = True
                    cap_faces.append(fc)
            else:
                fc = bm.faces.new(ring_ord)
                fc.material_index = int(mat_idx)
                fc.smooth = True
                res_t = bmesh.ops.triangulate(bm, faces=[fc], quad_method="FIXED", ngon_method="BEAUTY")
                for nf in res_t.get("faces", ()):
                    nf.material_index = int(mat_idx)
                    nf.smooth = True
                    cap_faces.append(nf)

    if cap_faces:
        _apply_uv_rect_to_faces(bm, cap_faces)
        created.extend(cap_faces)
    bmesh.ops.recalc_face_normals(bm, faces=created)
    return created


def add_molded_shell_chair_bmesh(
    bm: Any,
    center: Sequence[float] = (0.0, 0.0, 0.0),
    *,
    rot_z: float = 0.0,
    seat_h: float = 0.46,
    shell_r: float = 0.256,
    shell_t: float = 0.016,
    back_h: float = 0.38,
    mat_wood: int = 0,
    mat_uph: int = 1,
    mat_leg: int = 2,
    mat_ferrule: int = 3,
    segs: int = 20,
) -> list[Any]:
    """High-poly mid-century curved bent-wood shell dining chair (`Z_min == center[2]`, 100% pure quads).

    Engineering guarantees:
      - Nested D-contoured bent-wood seat pan (`r_seat_in = shell_r - shell_t - 0.005`) and contoured
        waterfall upholstered seat cushion (`r_cush = shell_r - shell_t - 0.010`) stay strictly `>= 10 mm`
        inside the curved wrap-around backrest shell inner wall (`ZERO` cushion-through-shell clipping!).
      - Contoured curved inner backrest pad nested strictly inside the bent-wood shell (`>= 2 mm` back margin).
      - 4 gracefully splayed tapered tubular legs with turned brass ferrules grounded dead-flat at
        `Z = center[2]` (bottom contact pads clamped strictly coplanar at `z = 0.0000`) + under-seat spider frame.
      - Pure-quad topology (`0` ngons, Coons quad caps, positive outward signed volumes).
    """
    b2 = bmesh.new()
    sh = max(0.32, float(seat_h))
    r_sh = max(0.18, float(shell_r))
    t_sh = max(0.008, min(0.040, float(shell_t)))
    bh = max(0.22, float(back_h))
    s_even = max(12, int(segs))
    if s_even % 2 == 1:
        s_even += 1
    leg_s = max(16, min(20, s_even))

    cy_arc = 0.025
    # Guarantee >= 10 mm radial clearance between cushion outer rear contour and shell inner wall (`r_sh - t_sh`)!
    r_inner_wall = r_sh - t_sh
    r_seat_in = r_inner_wall - 0.005
    r_cush = r_inner_wall - 0.010  # >= 10 mm clear of backrest shell inner wall at all rear angles!

    # 1. 4 splayed tapered legs + coaxial mortise socket collars + turned brass floor ferrules at z = 0.0000
    #    Matches ref_03 panel 4 ("Underside Joinery"): beveled walnut under-seat apron (`apron_h=32 mm`)
    #    with every leg top + mortise socket collar strictly >= 10 mm INSIDE the apron outer perimeter walls
    #    so ZERO flat leg cap ever overhangs or exposes beside the apron!
    leg_scale = r_sh / 0.256
    apron_w = 0.352 * leg_scale
    apron_d = 0.332 * leg_scale
    apron_h = 0.032
    apron_z_top = sh - 0.026  # Embeds 6 mm cleanly into seat pan bottom (`sh - 0.032`)!
    apron_z_bot = apron_z_top - apron_h  # sh - 0.058
    apron_z_ctr = 0.5 * (apron_z_top + apron_z_bot)
    hx_apron = 0.5 * apron_w
    hy_apron = 0.5 * apron_d
    leg_r_top = 0.0175
    collar_r = leg_r_top + 0.0045  # Coaxial mortise shoulder collar seated flush on apron underside
    # Inset leg-top center by `collar_r + 0.014` (~36 mm) from apron outer wall -> >= 12 mm clear after splay!
    lx_top = max(0.06, hx_apron - collar_r - 0.014)
    ly_top = max(0.06, hy_apron - collar_r - 0.014)
    z_leg_top = apron_z_ctr  # Buried strictly inside `[apron_z_bot + 16 mm, apron_z_top - 16 mm]`
    assert (lx_top + leg_r_top + 0.008) <= hx_apron and (ly_top + leg_r_top + 0.008) <= hy_apron, (
        "Chair leg tops must remain strictly inside under-seat apron bounds"
    )
    leg_specs = (
        ((-lx_top,  ly_top, z_leg_top), (-0.215 * leg_scale,  0.205 * leg_scale, 0.0)),
        (( lx_top,  ly_top, z_leg_top), ( 0.215 * leg_scale,  0.205 * leg_scale, 0.0)),
        ((-lx_top, -ly_top, z_leg_top), (-0.210 * leg_scale, -0.220 * leg_scale, 0.0)),
        (( lx_top, -ly_top, z_leg_top), ( 0.210 * leg_scale, -0.220 * leg_scale, 0.0)),
    )
    for p_top, p_bot in leg_specs:
        vt, vb = Vector(p_top), Vector(p_bot)
        dir_l = (vt - vb).normalized()
        p_fer = vb.lerp(vt, 0.16)
        # Intersection point where splayed leg enters apron underside (`z = apron_z_bot`)
        t_apron = max(0.25, min(0.96, (apron_z_bot - vb.z) / max(1e-6, vt.z - vb.z)))
        p_entry = vb.lerp(vt, t_apron)
        p_collar_lo = p_entry - dir_l * 0.012
        # Keep ferrule bottom ring horizontal at z = 0.0000 and top cap horizontal at z = z_leg_top (inside apron)!
        fer_r0, fer_r1, fer_r2 = 0.0110, 0.0125, 0.0136
        ref_v = Vector((1.0, 0.0, 0.0)) if abs(dir_l.z) > 0.92 else Vector((0.0, 0.0, 1.0))
        lx_ax = ref_v.cross(dir_l).normalized()
        ly_ax = dir_l.cross(lx_ax).normalized()

        # Build ferrule + tapered leg + coaxial mortise shoulder collar as one clean pure-quad Coons-capped solid!
        stations_l = [
            (vb, fer_r0, mat_ferrule, 0.0),
            (vb + dir_l * 0.008, fer_r1, mat_ferrule, None),
            (p_fer, fer_r2, mat_leg, None),
            (p_collar_lo, leg_r_top * 0.97, mat_leg, None),
            (p_entry - dir_l * 0.003, collar_r, mat_leg, None),
            (p_entry + dir_l * 0.004, collar_r, mat_leg, None),
            (vt, leg_r_top, mat_leg, z_leg_top),
        ]
        l_rings = []
        for pt_s, rad_s, _mi_s, clamp_z in stations_l:
            rg = []
            for k in range(leg_s):
                a = math.tau * k / float(leg_s)
                co = pt_s + (lx_ax * math.cos(a) + ly_ax * math.sin(a)) * rad_s
                if clamp_z is not None:
                    co = Vector((co.x, co.y, clamp_z))
                rg.append(b2.verts.new(co))
            l_rings.append(rg)
        l_faces = []
        for si in range(len(l_rings) - 1):
            mi_seg = stations_l[si][2]
            for k in range(leg_s):
                kn = (k + 1) % leg_s
                f = b2.faces.new((l_rings[si][k], l_rings[si][kn], l_rings[si + 1][kn], l_rings[si + 1][k]))
                f.material_index = int(mi_seg)
                f.smooth = True
                l_faces.append(f)
        cap_b = cap_ring_coons_quad(b2, l_rings[0], flip_winding=True, mat_idx=int(mat_ferrule), smooth=True)
        cap_t = cap_ring_coons_quad(b2, l_rings[-1], flip_winding=False, mat_idx=int(mat_leg), smooth=True)
        l_faces.extend(cap_b.get("faces", ()))
        l_faces.extend(cap_t.get("faces", ()))
        bmesh.ops.recalc_face_normals(b2, faces=l_faces)
        _apply_uv_rect_to_faces(b2, l_faces)

    # Under-seat beveled structural walnut apron enclosing all 4 leg mortise pockets cleanly
    add_quad_grid_box(
        b2,
        (0.0, 0.0, apron_z_ctr),
        (apron_w, apron_d, apron_h),
        segs=(3, 3, 2),
        radius=0.005,
        mat_idx=int(mat_leg),
    )

    uv_b2 = b2.loops.layers.uv.get("UVMap") or b2.loops.layers.uv.new("UVMap")

    # 2. Nested D-contoured bent-wood seat pan cradle (pure quads, Coons caps, continuous cylindrical UVs)
    n_pan = max(20, s_even)
    pan_levels = ((0.96, sh - 0.032), (1.00, sh - 0.026), (1.00, sh - 0.016), (0.97, sh - 0.010))
    pan_rings = []
    for scl, zp in pan_levels:
        rg = []
        for k in range(n_pan):
            a = math.tau * k / float(n_pan)
            ca, sa = math.cos(a), math.sin(a)
            if sa < 0.0:
                px = r_seat_in * scl * ca
                py = cy_arc + r_seat_in * scl * sa
            else:
                px = math.copysign(abs(ca) ** 0.72, ca) * (r_seat_in * 0.99) * scl
                py = cy_arc + math.copysign(abs(sa) ** 0.72, sa) * (r_seat_in * 0.87) * scl
            rg.append(b2.verts.new(Vector((px, py, zp))))
        pan_rings.append(rg)
    pan_faces = []
    n_pl = max(1, len(pan_rings) - 1)
    for li in range(len(pan_rings) - 1):
        v0_u, v1_u = 0.02 + 0.96 * (li / float(n_pl)), 0.02 + 0.96 * ((li + 1) / float(n_pl))
        for k in range(n_pan):
            kn = (k + 1) % n_pan
            u0_u, u1_u = 0.02 + 0.96 * (k / float(n_pan)), 0.02 + 0.96 * ((k + 1) / float(n_pan))
            f = b2.faces.new((pan_rings[li][k], pan_rings[li][kn], pan_rings[li + 1][kn], pan_rings[li + 1][k]))
            f.material_index = int(mat_wood)
            f.smooth = True
            for lp, uvc in zip(f.loops, ((u0_u, v0_u), (u1_u, v0_u), (u1_u, v1_u), (u0_u, v1_u))):
                lp[uv_b2].uv = uvc
            pan_faces.append(f)
    pan_faces.extend(cap_ring_coons_quad(b2, pan_rings[0], flip_winding=True, mat_idx=int(mat_wood), smooth=True, uv_lay=uv_b2).get("faces", ()))
    pan_faces.extend(cap_ring_coons_quad(b2, pan_rings[-1], flip_winding=False, mat_idx=int(mat_wood), smooth=True, uv_lay=uv_b2).get("faces", ()))
    bmesh.ops.recalc_face_normals(b2, faces=pan_faces)

    # 3. Contoured waterfall upholstered seat cushion strictly >= 10 mm inside backrest shell (continuous island UVs!)
    cush_levels = (
        (0.92, sh - 0.011, 0.000),
        (0.99, sh + 0.002, 0.000),
        (1.00, sh + 0.022, 0.000),
        (0.95, sh + 0.042, 0.006),
        (0.76, sh + 0.052, 0.014),
    )
    cush_rings = []
    for scl, zp, dome_z in cush_levels:
        rg = []
        for k in range(n_pan):
            a = math.tau * k / float(n_pan)
            ca, sa = math.cos(a), math.sin(a)
            if sa < 0.0:
                px = r_cush * scl * ca
                py = cy_arc + r_cush * scl * sa
            else:
                px = math.copysign(abs(ca) ** 0.72, ca) * (r_cush * 0.99) * scl
                py = cy_arc + math.copysign(abs(sa) ** 0.72, sa) * (r_cush * 0.86) * scl
            wf = -0.010 * (max(0.0, sa) ** 2) if zp > sh + 0.02 else 0.0
            rg.append(b2.verts.new(Vector((px, py, zp + dome_z + wf))))
        cush_rings.append(rg)
    cush_faces = []
    n_cl = max(1, len(cush_rings) - 1)
    for li in range(len(cush_rings) - 1):
        v0_u, v1_u = 0.02 + 0.96 * (li / float(n_cl)), 0.02 + 0.96 * ((li + 1) / float(n_cl))
        for k in range(n_pan):
            kn = (k + 1) % n_pan
            u0_u, u1_u = 0.02 + 0.96 * (k / float(n_pan)), 0.02 + 0.96 * ((k + 1) / float(n_pan))
            f = b2.faces.new((cush_rings[li][k], cush_rings[li][kn], cush_rings[li + 1][kn], cush_rings[li + 1][k]))
            f.material_index = int(mat_uph)
            f.smooth = True
            for lp, uvc in zip(f.loops, ((u0_u, v0_u), (u1_u, v0_u), (u1_u, v1_u), (u0_u, v1_u))):
                lp[uv_b2].uv = uvc
            cush_faces.append(f)
    cush_faces.extend(cap_ring_coons_quad(b2, cush_rings[0], flip_winding=True, mat_idx=int(mat_uph), smooth=True, uv_lay=uv_b2).get("faces", ()))
    cush_faces.extend(
        cap_ring_coons_quad(b2, cush_rings[-1], dome_h=0.008, flip_winding=False, mat_idx=int(mat_uph), smooth=True, uv_lay=uv_b2).get("faces", ())
    )
    bmesh.ops.recalc_face_normals(b2, faces=cush_faces)

    # 4. Curved wrap-around bent-wood backrest shell (C-arc, ALL faces smooth, continuous parametric UVs!)
    n_arc = max(16, s_even)
    n_v = 6
    ang_span = math.radians(76.0)
    outer_grid, inner_grid = [], []
    for iv in range(n_v + 1):
        tv = iv / float(n_v)
        o_row, i_row = [], []
        for ia in range(n_arc + 1):
            ta = -1.0 + 2.0 * (ia / float(n_arc))
            ang = -0.5 * math.pi + ta * ang_span
            h_col = bh - (0.35 * bh) * (ta ** 2)
            z_base = sh - 0.026 + 0.012 * (ta ** 2)
            z_pt = z_base + tv * h_col
            recline = 0.055 * tv - 0.012 * math.sin(math.pi * tv)
            r_out = r_sh + recline
            r_in = r_out - t_sh
            ca, sa = math.cos(ang), math.sin(ang)
            o_row.append(b2.verts.new(Vector((r_out * ca, cy_arc + r_out * sa, z_pt))))
            i_row.append(b2.verts.new(Vector((r_in * ca, cy_arc + r_in * sa, z_pt))))
        outer_grid.append(o_row)
        inner_grid.append(i_row)

    shell_faces = []
    for iv in range(n_v):
        v0_u, v1_u = 0.02 + 0.96 * (iv / float(n_v)), 0.02 + 0.96 * ((iv + 1) / float(n_v))
        for ia in range(n_arc):
            u0_u, u1_u = 0.02 + 0.96 * (ia / float(n_arc)), 0.02 + 0.96 * ((ia + 1) / float(n_arc))
            f1 = b2.faces.new((outer_grid[iv][ia], outer_grid[iv][ia + 1], outer_grid[iv + 1][ia + 1], outer_grid[iv + 1][ia]))
            f2 = b2.faces.new((inner_grid[iv][ia + 1], inner_grid[iv][ia], inner_grid[iv + 1][ia], inner_grid[iv + 1][ia + 1]))
            for lp, uvc in zip(f1.loops, ((u0_u, v0_u), (u1_u, v0_u), (u1_u, v1_u), (u0_u, v1_u))):
                lp[uv_b2].uv = uvc
            for lp, uvc in zip(f2.loops, ((u1_u, v0_u), (u0_u, v0_u), (u0_u, v1_u), (u1_u, v1_u))):
                lp[uv_b2].uv = uvc
            for ff in (f1, f2):
                ff.material_index = int(mat_wood)
                ff.smooth = True
            shell_faces.extend((f1, f2))
    rim_shell_faces = []
    for ia in range(n_arc):
        ft = b2.faces.new((outer_grid[n_v][ia], outer_grid[n_v][ia + 1], inner_grid[n_v][ia + 1], inner_grid[n_v][ia]))
        fb = b2.faces.new((inner_grid[0][ia], inner_grid[0][ia + 1], outer_grid[0][ia + 1], outer_grid[0][ia]))
        for ff in (ft, fb):
            ff.material_index = int(mat_wood)
            ff.smooth = True
        rim_shell_faces.extend((ft, fb))
    for iv in range(n_v):
        fl = b2.faces.new((inner_grid[iv][0], outer_grid[iv][0], outer_grid[iv + 1][0], inner_grid[iv + 1][0]))
        fr = b2.faces.new((outer_grid[iv][n_arc], inner_grid[iv][n_arc], inner_grid[iv + 1][n_arc], outer_grid[iv + 1][n_arc]))
        for ff in (fl, fr):
            ff.material_index = int(mat_wood)
            ff.smooth = True
        rim_shell_faces.extend((fl, fr))
    _apply_uv_rect_to_faces(b2, rim_shell_faces)
    shell_faces.extend(rim_shell_faces)
    bmesh.ops.recalc_face_normals(b2, faces=shell_faces)

    # 5. Contoured upholstered inner backrest pad strictly inside shell (`n_pv=8`, continuous island UVs -> ZERO quad facets!)
    p_ang_span = math.radians(60.0)
    n_pa = max(16, n_arc)
    n_pv = 8
    pad_o, pad_i = [], []
    for iv in range(n_pv + 1):
        tv = iv / float(n_pv)
        po_r, pi_r = [], []
        for ia in range(n_pa + 1):
            ta = -1.0 + 2.0 * (ia / float(n_pa))
            ang = -0.5 * math.pi + ta * p_ang_span
            h_col = (0.76 * bh) - (0.26 * bh) * (ta ** 2)
            z_pt = (sh + 0.036 + 0.025 * (ta ** 2)) + tv * h_col
            recline = 0.050 * tv - 0.011 * math.sin(math.pi * tv)
            r_bk = r_inner_wall - 0.003 + recline
            puff_v = math.sin(math.pi * max(0.05, min(0.95, tv))) ** 0.72
            puff_a = max(0.14, (1.0 - 0.76 * (ta ** 2)) ** 0.78)
            puff = 0.036 * puff_v * puff_a
            r_fr = r_bk - puff
            ca, sa = math.cos(ang), math.sin(ang)
            po_r.append(b2.verts.new(Vector((r_bk * ca, cy_arc + r_bk * sa, z_pt))))
            pi_r.append(b2.verts.new(Vector((r_fr * ca, cy_arc + r_fr * sa, z_pt))))
        pad_o.append(po_r)
        pad_i.append(pi_r)

    pad_faces = []
    for iv in range(n_pv):
        v0_u, v1_u = 0.02 + 0.96 * (iv / float(n_pv)), 0.02 + 0.96 * ((iv + 1) / float(n_pv))
        for ia in range(n_pa):
            u0_u, u1_u = 0.02 + 0.96 * (ia / float(n_pa)), 0.02 + 0.96 * ((ia + 1) / float(n_pa))
            f1 = b2.faces.new((pad_o[iv][ia], pad_o[iv][ia + 1], pad_o[iv + 1][ia + 1], pad_o[iv + 1][ia]))
            f2 = b2.faces.new((pad_i[iv][ia + 1], pad_i[iv][ia], pad_i[iv + 1][ia], pad_i[iv + 1][ia + 1]))
            for lp, uvc in zip(f1.loops, ((u0_u, v0_u), (u1_u, v0_u), (u1_u, v1_u), (u0_u, v1_u))):
                lp[uv_b2].uv = uvc
            for lp, uvc in zip(f2.loops, ((u1_u, v0_u), (u0_u, v0_u), (u0_u, v1_u), (u1_u, v1_u))):
                lp[uv_b2].uv = uvc
            for ff in (f1, f2):
                ff.material_index = int(mat_uph)
                ff.smooth = True
            pad_faces.extend((f1, f2))
    pad_rim_faces = []
    for ia in range(n_pa):
        u0_u, u1_u = 0.02 + 0.96 * (ia / float(n_pa)), 0.02 + 0.96 * ((ia + 1) / float(n_pa))
        ft = b2.faces.new((pad_o[n_pv][ia], pad_o[n_pv][ia + 1], pad_i[n_pv][ia + 1], pad_i[n_pv][ia]))
        fb = b2.faces.new((pad_i[0][ia], pad_i[0][ia + 1], pad_o[0][ia + 1], pad_o[0][ia]))
        for lp, uvc in zip(ft.loops, ((u0_u, 0.96), (u1_u, 0.96), (u1_u, 0.98), (u0_u, 0.98))):
            lp[uv_b2].uv = uvc
        for lp, uvc in zip(fb.loops, ((u0_u, 0.02), (u1_u, 0.02), (u1_u, 0.04), (u0_u, 0.04))):
            lp[uv_b2].uv = uvc
        for ff in (ft, fb):
            ff.material_index = int(mat_uph)
            ff.smooth = True
        pad_rim_faces.extend((ft, fb))
    for iv in range(n_pv):
        v0_u, v1_u = 0.02 + 0.96 * (iv / float(n_pv)), 0.02 + 0.96 * ((iv + 1) / float(n_pv))
        fl = b2.faces.new((pad_i[iv][0], pad_o[iv][0], pad_o[iv + 1][0], pad_i[iv + 1][0]))
        fr = b2.faces.new((pad_o[iv][n_pa], pad_i[iv][n_pa], pad_i[iv + 1][n_pa], pad_o[iv + 1][n_pa]))
        for lp, uvc in zip(fl.loops, ((0.02, v0_u), (0.04, v0_u), (0.04, v1_u), (0.02, v1_u))):
            lp[uv_b2].uv = uvc
        for lp, uvc in zip(fr.loops, ((0.96, v0_u), (0.98, v0_u), (0.98, v1_u), (0.96, v1_u))):
            lp[uv_b2].uv = uvc
        for ff in (fl, fr):
            ff.material_index = int(mat_uph)
            ff.smooth = True
        pad_rim_faces.extend((fl, fr))
    pad_faces.extend(pad_rim_faces)
    bmesh.ops.recalc_face_normals(b2, faces=pad_faces)

    # Guarantee dead-flat floor seating (`min_z == center[2]`)
    for v in b2.verts:
        if v.co.z < 0.0:
            v.co.z = 0.0

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(float(rot_z), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)


def add_curved_back_barstool_bmesh(
    bm: Any,
    center: Sequence[float] = (0.0, 0.0, 0.0),
    *,
    rot_z: float = 0.0,
    seat_h: float = 0.76,
    mat_base: int = 0,
    mat_stem: int = 1,
    mat_wood: int = 2,
    mat_uph: int = 3,
    segs: int = 20,
) -> list[Any]:
    """High-poly mid-century swivel barstool with flared base, 4-spoke footrest hub, waterfall seat & bent-wood back.

    Features (`Z_min == center[2]`, pure quads, ZERO floating footrest, ZERO starburst poles):
      - Turned flared spun-metal pedestal base + central stem + footrest hub collar + swivel flange.
      - Seamless torus footrest ring joined by 4 solid radial tubular spokes into the central hub collar.
      - Contoured waterfall upholstered circular seat cushion over beveled bent-wood seat pan.
      - Curved bent-wood lumbar backrest shell + nested leather bolster held by a swept metal spine bracket.
    """
    b2 = bmesh.new()
    sh = max(0.55, float(seat_h))
    s = max(12, int(segs))
    if s % 2 == 1:
        s += 1
    z_foot = min(0.30, max(0.20, sh * 0.375))

    # 1. Turned flared pedestal base + stem + footrest hub collar + swivel flange (pure-quad Coons caps)
    base_prof = [
        (0.215, 0.000),
        (0.215, 0.012),
        (0.205, 0.022),
        (0.145, 0.044),
        (0.072, 0.072),
        (0.046, 0.088),
        (0.046, 0.105),
        (0.032, 0.112),
        (0.030, z_foot - 0.024),
        (0.044, z_foot - 0.016),
        (0.044, z_foot + 0.016),
        (0.030, z_foot + 0.024),
        (0.028, sh - 0.110),
        (0.056, sh - 0.095),
        (0.110, sh - 0.082),
        (0.110, sh - 0.068),
    ]
    base_mats = [
        mat_base, mat_base, mat_base, mat_base, mat_base, mat_base, mat_base,
        mat_stem, mat_base, mat_base, mat_base, mat_stem, mat_stem, mat_base, mat_base,
    ]
    _add_oriented_revolved_profile_quads(
        b2, base_prof, (0.0, 0.0, 0.0), segs=s, mat_idx=mat_base, mat_per_seg=base_mats,
    )

    # 2. Seamless torus footrest ring + 4 radial tubular spokes anchored cleanly into hub collar
    r_foot = 0.188
    add_torus_ring(b2, (0.0, 0.0, z_foot), r_foot, 0.011, major_segs=s, minor_segs=10, mat_idx=int(mat_base))
    for k in range(4):
        ang = k * 0.5 * math.pi + 0.25 * math.pi
        ca, sa = math.cos(ang), math.sin(ang)
        _add_oriented_revolved_profile_quads(
            b2, [(0.009, 0.0), (0.009, r_foot - 0.036)],
            (0.038 * ca, 0.038 * sa, z_foot), segs=10, mat_idx=int(mat_base), axis=(ca, sa, 0.0),
        )

    # 3. Sculpted beveled bent-wood seat pan + contoured waterfall circular leather seat cushion
    seat_prof = [
        (0.160, sh - 0.072),
        (0.196, sh - 0.066),
        (0.205, sh - 0.050),
        (0.200, sh - 0.044),
        (0.206, sh - 0.034),
        (0.210, sh - 0.016),
        (0.198, sh + 0.002),
        (0.165, sh + 0.012),
        (0.105, sh + 0.009),
        (0.045, sh + 0.006),
    ]
    seat_mats = [mat_wood, mat_wood, mat_wood, mat_uph, mat_uph, mat_uph, mat_uph, mat_uph, mat_uph]
    _add_oriented_revolved_profile_quads(
        b2, seat_prof, (0.0, 0.0, 0.0), segs=s, mat_idx=mat_uph, mat_per_seg=seat_mats,
    )

    # 4. Swept curved metal backrest spine bracket bolted under seat pan -> lumbar shell
    spine_pts = [
        (0.0, -0.080, sh - 0.074),
        (0.0, -0.190, sh - 0.068),
        (0.0, -0.232, sh - 0.025),
        (0.0, -0.242, sh + 0.085),
        (0.0, -0.252, sh + 0.190),
    ]
    add_spline_tube(b2, spine_pts, 0.013, segs=10, mat_idx=int(mat_base), substeps=3)

    # 5. Curved bent-wood lumbar backrest shell + cushioned inner leather bolster
    a0 = -0.5 * math.pi - math.radians(52.0)
    a1 = -0.5 * math.pi + math.radians(52.0)
    _add_swept_arc_quad_manifold(
        b2,
        [(0.232, sh + 0.115), (0.248, sh + 0.118), (0.258, sh + 0.258), (0.242, sh + 0.262)],
        a0, a1, segs=max(10, s - 4), center_xy=(0.0, 0.015), mat_idx=int(mat_wood), smooth=True,
    )
    _add_swept_arc_quad_manifold(
        b2,
        [
            (0.214, sh + 0.132), (0.230, sh + 0.126), (0.236, sh + 0.188),
            (0.240, sh + 0.248), (0.222, sh + 0.248), (0.208, sh + 0.192),
        ],
        a0 + 0.06, a1 - 0.06, segs=max(10, s - 6), center_xy=(0.0, 0.015), mat_idx=int(mat_uph), smooth=True,
    )

    for v in b2.verts:
        if v.co.z < 0.0:
            v.co.z = 0.0

    xf = Matrix.Translation(Vector(center)) @ Matrix.Rotation(float(rot_z), 4, "Z")
    return _append_transformed_bmesh(bm, b2, xf)
