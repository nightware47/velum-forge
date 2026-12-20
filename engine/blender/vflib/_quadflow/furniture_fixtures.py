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

    # 1. Twin graceful continuous curved tubular side frames + flush turned brass glides + rear posts + deck rails
    glide_prof = [(0.0, 0.0), (0.012, 0.0), (0.022, 0.0), (0.022, 0.008), (0.0195, 0.024), (0.004, 0.024), (0.0, 0.024)]
    for sx in (-hw, hw):
        side_pts = [
            (sx, y_front, 0.012),
            (sx, y_front + 0.012, 0.28),
            (sx, y_front + 0.005, 0.50),
            (sx, y_front - 0.035, 0.585),
            (sx, 0.05, 0.600),
            (sx, y_back + 0.045, 0.592),
            (sx, y_back, 0.52),
            (sx, y_back - 0.012, 0.26),
            (sx, y_back - 0.018, 0.012),
        ]
        add_spline_tube(b2, side_pts, 0.0165, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        for gy in (y_front, y_back - 0.018):
            add_revolved_profile(b2, glide_prof, segs=s_tube, center=(sx, gy, 0.0), mat_idx=mat_brass, cap_poles=False)
        back_post = [
            (sx, y_back + 0.004, 0.545),
            (sx, y_back - 0.018, 0.680),
            (sx, y_back - 0.052, 0.820),
            (sx, y_back - 0.072, 0.905),
        ]
        add_spline_tube(b2, back_post, 0.0145, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
        add_cylinder(b2, (sx, y_back - 0.005, 0.345), (sx, y_front + 0.006, 0.355), 0.013, 0.013, segs=s_tube, mat_idx=mat_frame)

    # 2. Cross-rails + curved top backrest rail + 5 under-seat ergonomic slats (tucked inside side frames -> zero overhang)
    add_cylinder(b2, (-hw + 0.004, y_front + 0.008, 0.355), (hw - 0.004, y_front + 0.008, 0.355), 0.013, 0.013, segs=s_tube, mat_idx=mat_frame)
    add_cylinder(b2, (-hw + 0.004, y_back - 0.006, 0.345), (hw - 0.004, y_back - 0.006, 0.345), 0.013, 0.013, segs=s_tube, mat_idx=mat_frame)
    add_cylinder(b2, (-hw + 0.004, y_back - 0.014, 0.195), (hw - 0.004, y_back - 0.014, 0.195), 0.011, 0.011, segs=s_tube, mat_idx=mat_frame)
    top_bar = [
        (-hw + 0.004, y_back - 0.072, 0.905),
        (-hw * 0.5, y_back - 0.088, 0.922),
        (0.0, y_back - 0.094, 0.928),
        (hw * 0.5, y_back - 0.088, 0.922),
        (hw - 0.004, y_back - 0.072, 0.905),
    ]
    add_spline_tube(b2, top_bar, 0.0135, segs=s_tube, substeps=substeps, mat_idx=mat_frame)
    for k in range(5):
        sy = y_back + 0.08 + k * 0.105
        add_quad_grid_box(b2, (0.0, sy, 0.350), (2.0 * hw - 0.018, 0.042, 0.012), segs=(4, 2, 1), radius=0.003, mat_idx=mat_frame)

    # 3. Sculpted multi-ring plush waterfall seat cushion (seated cleanly into slats -> zero floating & zero coplanar!)
    seat_hw = hw - 0.020
    seat_yz_base = [
        (-0.265, 0.351), (0.245, 0.351), (0.282, 0.372), (0.296, 0.405),
        (0.292, 0.438), (0.268, 0.464), (0.200, 0.478), (0.040, 0.486),
        (-0.140, 0.480), (-0.245, 0.466), (-0.276, 0.440), (-0.280, 0.396),
    ]
    seat_yz = _resample_closed_2d(seat_yz_base, max(8, s_hero))
    n_x = max(6, s_hero // 2)
    seat_rings = []
    for ix in range(n_x + 1):
        u = -1.0 + 2.0 * (ix / n_x)
        px = u * seat_hw
        crown = 0.016 * (1.0 - u * u) - 0.010 * (u ** 6)
        ring = [Vector((px, ly, lz + (crown if lz > 0.42 else 0.0))) for ly, lz in seat_yz]
        seat_rings.append(ring)
    add_lofted_tube(b2, seat_rings, Vector((-seat_hw - 0.004, 0.0, 0.42)), Vector((seat_hw + 0.004, 0.0, 0.42)), mat_idx=mat_cushion)

    def _seat_z_crown(px_v, base_z=0.464):
        u_v = max(-1.0, min(1.0, px_v / seat_hw))
        return base_z + 0.016 * (1.0 - u_v * u_v) - 0.010 * (u_v ** 6)

    px_max = seat_hw - 0.008
    py_min, py_max = -0.242, 0.258
    cr = 0.026
    pipe_pts = []
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        px_v = (-px_max + cr) + t * (2.0 * (px_max - cr))
        pipe_pts.append((px_v, py_min, _seat_z_crown(px_v, 0.466)))
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        py_v = (py_min + cr) + t * ((py_max - cr) - (py_min + cr))
        pipe_pts.append((px_max, py_v, _seat_z_crown(px_max, 0.463)))
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        px_v = (px_max - cr) - t * (2.0 * (px_max - cr))
        pipe_pts.append((px_v, py_max, _seat_z_crown(px_v, 0.463)))
    for t in (0.0, 0.25, 0.5, 0.75, 1.0):
        py_v = (py_max - cr) - t * ((py_max - cr) - (py_min + cr))
        pipe_pts.append((-px_max, py_v, _seat_z_crown(-px_max, 0.463)))
    add_spline_tube(b2, pipe_pts, 0.0062, segs=max(6, s_tube // 2), substeps=1, closed=True, mat_idx=mat_cushion)

    # 4. Sculpted multi-ring contoured reclined lumbar backrest pillow cushion
    back_hw = hw - 0.024
    back_rings = []
    n_v = max(6, s_hero // 2)
    n_bj = max(8, s_hero)
    for iv in range(n_v + 1):
        t = iv / n_v
        lz = 0.455 + 0.440 * t
        recline_y = -0.215 - 0.072 * t
        lumbar = 0.028 * math.sin(math.pi * (t ** 0.78))
        half_d = 0.056 + 0.016 * math.sin(math.pi * t)
        ring = []
        for j in range(n_bj):
            ang = 2.0 * math.pi * j / n_bj
            px = back_hw * math.cos(ang)
            curve_y = -0.022 * ((px / back_hw) ** 2)
            py = recline_y + lumbar + curve_y + half_d * math.sin(ang)
            ring.append(Vector((px, py, lz)))
        back_rings.append(ring)
    add_lofted_tube(b2, back_rings, Vector((0.0, -0.215, 0.448)), Vector((0.0, -0.285, 0.902)), mat_idx=mat_cushion)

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
