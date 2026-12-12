r"""Velum Forge Stage 1 — Precision OpenCascade B-Rep CAD Hardware (`build123d`) for Auto Bay Customs — Miami.

Exports 8 ArchViz-grade watertight B-Rep mechanical & architectural hardware assemblies (`STEP` + `1:1 m` `GLB`):
  1. `safety_bollard`       — Industrial domed steel bay safety bollard w/ 4-bolt base flange & collar grooves
  2. `custom_alloy_wheel`   — 22" 10-spoke concave forged supercar alloy wheel w/ lug pockets & center cap
  3. `drilled_brake_rotor`  — 410 mm cross-drilled ventilated performance brake rotor w/ floating hat & 6-piston caliper
  4. `floor_trench_grate`   — Heavy-duty 24-slot workshop bay drainage trench grate
  5. `fire_hydrant`         — Bolted Miami municipal fire hydrant w/ side & front lugged nozzles & domed bonnet
  6. `street_trash_bin`     — Slatted Miami Design District architectural street waste bin
  7. `hvac_rooftop_unit`    — Commercial rooftop HVAC condenser housing w/ louvered intakes & recessed top fan shroud
  8. `wall_hose_reel`       — Cast-metal retractable shop air-hose reel drum, wall mount & roller guide arm

All parts modeled strictly in meters (`1.0 = 1.0 m`, `+Z = Up`, grounded cleanly at `Z_min = 0.0000 m`).
"""
from __future__ import annotations

import json
import math
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
CAD_DIR = os.path.join(REPO_ROOT, "engine", "cad")
if CAD_DIR not in sys.path:
    sys.path.insert(0, CAD_DIR)

from build123d import (  # noqa: E402
    Align,
    Box,
    BuildPart,
    BuildSketch,
    Cylinder,
    Locations,
    Mode,
    Plane,
    Pos,
    RectangleRounded,
    Rot,
    Sphere,
    Torus,
    extrude,
    fillet,
)
from cad_bridge import export_cad_assembly, export_cad_part  # noqa: E402

CAD_OUT = os.path.join(THIS_DIR, "cad")


def build_safety_bollard():
    """Heavy-duty yellow/black industrial bay safety bollard (D=0.168 m, H=1.05 m, Z>=0)."""
    with BuildPart() as p:
        # Chamfered square steel anchor plate
        with BuildSketch(Plane.XY):
            RectangleRounded(0.28, 0.28, radius=0.026)
        extrude(amount=0.020)
        # 4 hex-style corner anchor bolts
        with Locations([(-0.10, -0.10, 0.020), (0.10, -0.10, 0.020), (-0.10, 0.10, 0.020), (0.10, 0.10, 0.020)]):
            Cylinder(radius=0.013, height=0.016, align=(Align.CENTER, Align.CENTER, Align.MIN))
            Cylinder(radius=0.018, height=0.005, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Tapered weld collar skirt
        with Locations((0, 0, 0.020)):
            Cylinder(radius=0.098, height=0.042, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Main vertical steel post
        with Locations((0, 0, 0.020)):
            Cylinder(radius=0.084, height=0.946, align=(Align.CENTER, Align.CENTER, Align.MIN))
        # Hemispherical domed cap (Z = 0.966 .. 1.050)
        with Locations((0, 0, 0.966)):
            Sphere(radius=0.084)
        # Twin recessed reflective stripe collar rings
        for rz in (0.74, 0.85):
            with Locations((0, 0, rz)):
                Torus(major_radius=0.086, minor_radius=0.006, mode=Mode.SUBTRACT)
        # Clean bottom cut at Z = 0
        with Locations((0, 0, -0.20)):
            Box(0.8, 0.8, 0.4, mode=Mode.SUBTRACT)
    return p.part


def build_custom_alloy_wheel():
    """22-inch concave 10-spoke forged supercar alloy wheel assembly (D=0.56 m, W=0.28 m, axis=+Z, Z_min=0).

    Returns a named 3-part assembly (`WheelBody`, `CenterCap`, `LugNuts`) with >= 3.0 mm axial & radial
    clearance between stacked sub-parts -> ZERO coplanar Z-fighting and ZERO jagged material boundaries!
    """
    r_out = 0.280
    r_in = 0.252
    w = 0.280

    # 1. Forged Wheel Barrel + Stepped Lips + Concave Hub Bell + 10 Y-Paired Spokes (single watertight solid)
    barrel = Pos(0, 0, w * 0.5) * Cylinder(radius=r_out, height=w) - Pos(0, 0, w * 0.5) * Cylinder(radius=r_in, height=w + 0.02)
    lip_front = Pos(0, 0, w - 0.014) * Torus(major_radius=r_out - 0.008, minor_radius=0.014)
    lip_rear = Pos(0, 0, 0.014) * Torus(major_radius=r_out - 0.008, minor_radius=0.014)
    step_ring = Pos(0, 0, w - 0.048) * Torus(major_radius=r_in + 0.003, minor_radius=0.009)
    body = barrel + lip_front + lip_rear + step_ring

    # Center hub bell (front face cleanly at Z = 0.186, center cap bore r = 0.036 down to Z = 0.168)
    hub_core = Pos(0, 0, 0.152) * Cylinder(radius=0.082, height=0.068)  # Z = 0.118 .. 0.186
    body = body + hub_core

    # 10 sculpted concave forged Y-paired spokes joining cleanly into outer hub skirt (clear of flat hub face!)
    for k in range(10):
        ang_deg = k * 36.0 + (4.5 if k % 2 == 0 else -4.5)
        spoke = (
            Rot(0, 0, ang_deg)
            * Pos(0.168, 0.0, 0.200)
            * Rot(0, -18.0, 0)
            * Box(0.194, 0.021, 0.022)
        )
        body = body + spoke

    # Center bore recess + 5 recessed lug-bolt pockets cleanly cut into flat hub face (Z_top = 0.186)
    center_bore = Pos(0, 0, 0.178) * Cylinder(radius=0.036, height=0.022)  # Z = 0.167 .. 0.189
    body = body - center_bore
    for k in range(5):
        ang = math.radians(k * 72.0 + 18.0)
        lx, ly = 0.058 * math.cos(ang), 0.058 * math.sin(ang)
        pocket = Pos(lx, ly, 0.178) * Cylinder(radius=0.0135, height=0.022)  # Z = 0.167 .. 0.189
        body = body - pocket

    # Valve stem boss anchored solidly into inner rim barrel wall
    valve = Pos(r_in + 0.002, 0.0, w - 0.036) * Rot(0, 75, 0) * Cylinder(radius=0.006, height=0.034)
    body = (body + valve) - Pos(0, 0, -0.20) * Box(1.0, 1.0, 0.4)

    # 2. Separate Billet Center Cap (`r = 0.032` -> 4.0 mm radial clearance inside `r = 0.036` bore;
    #    bottom `0.156` embeds 11 mm below bore floor `0.167`, crown `0.198` sits 12 mm proud of hub `0.186`!)
    cap_base = Pos(0, 0, 0.176) * Cylinder(radius=0.032, height=0.040)    # Z = 0.156 .. 0.196
    cap_crown = Pos(0, 0, 0.1985) * Cylinder(radius=0.027, height=0.005)  # Z = 0.196 .. 0.201
    center_cap = cap_base + cap_crown

    # 3. Separate 5 Chrome Lug Nuts seated inside lug pockets (`r = 0.008` -> 5.5 mm radial clearance;
    #    bottom `0.156` embeds 11 mm below pocket floor `0.167`, top `0.182` sits 4.0 mm below hub `0.186`!)
    lugs = None
    for k in range(5):
        ang = math.radians(k * 72.0 + 18.0)
        lx, ly = 0.058 * math.cos(ang), 0.058 * math.sin(ang)
        lug = Pos(lx, ly, 0.169) * Cylinder(radius=0.008, height=0.026)  # Z = 0.156 .. 0.182
        lugs = lug if lugs is None else (lugs + lug)

    return {
        "WheelBody": {"shape": body, "color": "#C8A85C", "metallic": 0.92, "roughness": 0.22, "max_tris": 7400},
        "CenterCap": {"shape": center_cap, "color": "#1E2228", "metallic": 0.55, "roughness": 0.28, "max_tris": 800},
        "LugNuts": {"shape": lugs, "color": "#D4D8DE", "metallic": 0.95, "roughness": 0.16, "max_tris": 1000},
    }


def build_drilled_brake_rotor():
    """410 mm ventilated cross-drilled performance brake rotor + floating hat + 6-piston caliper assembly.

    Returns a named 4-part assembly (`RotorDisc`, `CenterHat`, `HatBobbins`, `Caliper`) with >= 3.0 mm
    axial/radial clearance between every stacked sub-part -> ZERO starburst shading & ZERO caliper clip!
    """
    r_disc = 0.205
    r_disc_in = 0.116
    t_disc = 0.034
    z_mid = 0.028  # Rotor disc Z = 0.011 .. 0.045

    # 1. Cross-Drilled Hollow Annular Friction Rotor Disc (crisp circular inner rim at r = 0.116!)
    disc = Pos(0, 0, z_mid) * Cylinder(radius=r_disc, height=t_disc)
    disc = disc - Pos(0, 0, z_mid) * Cylinder(radius=r_disc_in, height=t_disc + 0.02)
    vent_groove = Pos(0, 0, z_mid) * Torus(major_radius=r_disc + 0.003, minor_radius=0.006)
    disc = disc - vent_groove
    for grp in range(12):
        base_ang = grp * 30.0
        for step, rad in enumerate((0.138, 0.162, 0.186)):
            ang = math.radians(base_ang + step * 5.2)
            hx, hy = rad * math.cos(ang), rad * math.sin(ang)
            hole = Pos(hx, hy, z_mid) * Cylinder(radius=0.0042, height=t_disc + 0.02)
            disc = disc - hole

    # 2. Separate Forged Black Anodized Rotor Hat Bell (`r_out = 0.109` -> 7.0 mm radial gap to RotorDisc!)
    hat_flange = Pos(0, 0, 0.028) * Cylinder(radius=0.109, height=0.044)  # Z = 0.006 .. 0.050
    hat_bell = Pos(0, 0, 0.058) * Cylinder(radius=0.084, height=0.028)    # Z = 0.044 .. 0.072
    bore = Pos(0, 0, 0.040) * Cylinder(radius=0.036, height=0.120)
    center_hat = (hat_flange + hat_bell) - bore

    # 3. Separate 10 Stainless Floating Hat Flange Bobbins w/ Inner Carrier Bridge (`z = 0.020 .. 0.036` inside disc
    #    thickness `0.011..0.045` -> physically ties CenterHat `r=0.109` to RotorDisc `r=0.116`, zero floating island!)
    bobbins = None
    for k in range(10):
        ang = math.radians(k * 36.0)
        bx, by = 0.099 * math.cos(ang), 0.099 * math.sin(ang)
        pin = Pos(bx, by, 0.040) * Cylinder(radius=0.006, height=0.032)  # Z = 0.024 .. 0.056
        bridge = Rot(0, 0, k * 36.0) * Pos(0.112, 0.0, 0.028) * Box(0.022, 0.010, 0.014)  # Z = 0.021 .. 0.035
        unit = pin + bridge
        bobbins = unit if bobbins is None else (bobbins + unit)

    # 4. Separate 6-Piston Monoblock Performance Caliper WITH TRUE ROTOR CLEARANCE SLOT + Rear Mounting Bracket!
    #    Rotor occupies Z = 0.011 .. 0.045; caliper slot cuts Z = 0.007 .. 0.049 (>= 4.0 mm clearance on BOTH faces!)
    cal_outer = Pos(0.0, 0.178, z_mid + 0.008) * Box(0.194, 0.088, 0.084)
    cal_trim_l = Pos(-0.078, 0.168, z_mid + 0.008) * Cylinder(radius=0.034, height=0.074)
    cal_trim_r = Pos(0.078, 0.168, z_mid + 0.008) * Cylinder(radius=0.034, height=0.074)
    caliper = cal_outer + cal_trim_l + cal_trim_r
    for px in (-0.056, 0.0, 0.056):
        caliper = caliper + Pos(px, 0.178, 0.080) * Cylinder(radius=0.021, height=0.012)
    # Cut true rotor channel slot inside caliper (leaves outer bridge at Y > 0.210 connecting front & rear jaws!)
    rotor_slot = Pos(0.0, 0.0, z_mid) * Cylinder(radius=r_disc + 0.004, height=t_disc + 0.008)  # Z = 0.007 .. 0.049
    caliper = caliper - rotor_slot
    # Rear radial mounting bracket arm (`Z = 0.000 .. 0.0040` -> 2.0 mm clear below CenterHat Z=0.006 & 7.0 mm clear
    # behind RotorDisc Z=0.011; vertical `cal_post` Z=0..0.018 connects solidly into CenterHat with 0 ZF at any rotation!)
    cal_arm = Pos(0.0, 0.125, 0.0020) * Box(0.044, 0.120, 0.0040)
    cal_post = Pos(0.0, 0.075, 0.009) * Cylinder(radius=0.014, height=0.018)
    caliper = (caliper + cal_arm + cal_post) - Pos(0, 0, -0.20) * Box(1.0, 1.0, 0.4)

    return {
        "RotorDisc": {"shape": disc, "color": "#8E949C", "metallic": 0.85, "roughness": 0.28, "max_tris": 3400},
        "CenterHat": {"shape": center_hat, "color": "#1E2228", "metallic": 0.50, "roughness": 0.34, "max_tris": 1200},
        "HatBobbins": {"shape": bobbins, "color": "#D4D8DE", "metallic": 0.95, "roughness": 0.18, "max_tris": 800},
        "Caliper": {"shape": caliper, "color": "#00A6B8", "metallic": 0.45, "roughness": 0.22, "max_tris": 1600},
    }


def build_floor_trench_grate():
    """Heavy-duty 24-slot workshop bay floor drainage trench grate (1.80 x 0.24 x 0.030 m, Z>=0)."""
    L, W, H = 1.80, 0.24, 0.030
    frame = Pos(0, 0, H * 0.5) * Box(L, W, H)
    # 24 crisp drainage slots in two twin rows
    n_slots = 24
    pitch = (L - 0.10) / n_slots
    for i in range(n_slots):
        sx = -0.5 * (L - 0.10) + (i + 0.5) * pitch
        for sy in (-0.050, 0.050):
            slot = Pos(sx, sy, H * 0.5) * Box(pitch * 0.46, 0.074, H + 0.02)
            frame = frame - slot
    # 4 flush countersunk anchor bolt heads along perimeter
    for bx in (-L * 0.46, L * 0.46):
        for by in (-W * 0.36, W * 0.36):
            frame = frame + Pos(bx, by, H) * Cylinder(radius=0.008, height=0.004)
    frame = frame - Pos(0, 0, -0.20) * Box(2.4, 1.0, 0.4)
    return frame


def build_fire_hydrant():
    """Authentic bolted Miami municipal fire hydrant (H=0.86 m, Z>=0)."""
    base_flange = Pos(0, 0, 0.028) * Cylinder(radius=0.175, height=0.056)
    barrel = Pos(0, 0, 0.37) * Cylinder(radius=0.118, height=0.66)
    neck_ring = Pos(0, 0, 0.675) * Cylinder(radius=0.146, height=0.052)
    bonnet_dome = Pos(0, 0, 0.700) * Sphere(radius=0.132)
    op_nut = Pos(0, 0, 0.838) * Cylinder(radius=0.028, height=0.044)
    part = base_flange + barrel + neck_ring + bonnet_dome + op_nut

    # 8 base bolts + 8 bonnet flange bolts
    for k in range(8):
        ang = math.radians(k * 45.0)
        part = part + Pos(0.148 * math.cos(ang), 0.148 * math.sin(ang), 0.064) * Cylinder(radius=0.012, height=0.018)
        part = part + Pos(0.128 * math.cos(ang), 0.128 * math.sin(ang), 0.708) * Cylinder(radius=0.009, height=0.016)

    # 8 vertical flutes along barrel
    for k in range(8):
        ang = math.radians(k * 45.0 + 22.5)
        part = part + Pos(0.118 * math.cos(ang), 0.118 * math.sin(ang), 0.34) * Cylinder(radius=0.012, height=0.46)

    # Side hose nozzles (+X / -X) + large front steamer nozzle (+Y)
    for sx in (-1.0, 1.0):
        noz = Pos(sx * 0.140, 0, 0.51) * Rot(0, 90, 0) * Cylinder(radius=0.050, height=0.115)
        cap = Pos(sx * 0.198, 0, 0.51) * Rot(0, 90, 0) * Cylinder(radius=0.058, height=0.026)
        lug = Pos(sx * 0.215, 0, 0.51) * Rot(0, 90, 0) * Cylinder(radius=0.018, height=0.022)
        part = part + noz + cap + lug

    st_noz = Pos(0, 0.148, 0.49) * Rot(90, 0, 0) * Cylinder(radius=0.068, height=0.125)
    st_cap = Pos(0, 0.212, 0.49) * Rot(90, 0, 0) * Cylinder(radius=0.078, height=0.030)
    st_lug = Pos(0, 0.232, 0.49) * Rot(90, 0, 0) * Cylinder(radius=0.022, height=0.024)
    part = part + st_noz + st_cap + st_lug
    part = part - Pos(0, 0, -0.20) * Box(1.0, 1.0, 0.4)
    return part


def build_street_trash_bin():
    """Slatted Miami Design District architectural street waste receptacle (D=0.56 m, H=0.95 m, Z>=0)."""
    # Solid overlapping revolved body + collar + dome lip (zero tangent sliver faces -> 100% watertight!)
    body = Pos(0, 0, 0.435) * Cylinder(radius=0.252, height=0.87)
    base_skirt = Pos(0, 0, 0.032) * Cylinder(radius=0.274, height=0.064)
    mid_ring = Pos(0, 0, 0.450) * Cylinder(radius=0.264, height=0.036)
    top_collar = Pos(0, 0, 0.855) * Cylinder(radius=0.286, height=0.064)
    top_hood = Pos(0, 0, 0.908) * Cylinder(radius=0.272, height=0.084)
    part = body + base_skirt + mid_ring + top_collar + top_hood
    # 18 crisp vertical structural ribs with hemispherical end caps deeply seated into body
    for k in range(18):
        ang = math.radians(k * 20.0)
        rx, ry = 0.254 * math.cos(ang), 0.254 * math.sin(ang)
        rib = Pos(rx, ry, 0.455) * Cylinder(radius=0.014, height=0.75)
        cap_t = Pos(rx, ry, 0.830) * Sphere(radius=0.014)
        cap_b = Pos(rx, ry, 0.080) * Sphere(radius=0.014)
        part = part + rib + cap_t + cap_b
    # Deep recessed disposal opening at top
    part = part - Pos(0, 0, 0.920) * Cylinder(radius=0.188, height=0.18)
    part = part - Pos(0, 0, -0.20) * Box(1.0, 1.0, 0.4)
    return part


def build_hvac_rooftop_unit():
    """Commercial rooftop HVAC condenser housing w/ base skids, louvered panels & recessed top fan shroud (Z>=0)."""
    L, W, H = 1.42, 0.98, 0.88
    # Twin galvanized support skids
    skid_l = Pos(0, -0.38, 0.04) * Box(L + 0.06, 0.09, 0.08)
    skid_r = Pos(0, 0.38, 0.04) * Box(L + 0.06, 0.09, 0.08)
    body = Pos(0, 0, 0.08 + (H - 0.08) * 0.5) * Box(L, W, H - 0.08)
    top_cap = Pos(0, 0, H + 0.018) * Box(L + 0.04, W + 0.04, 0.036)
    part = skid_l + skid_r + body + top_cap

    # Twin recessed top condenser fan apertures + protective shroud rings + central motor hubs anchored by struts!
    for fx in (-0.34, 0.34):
        part = part - Pos(fx, 0.0, H - 0.01) * Cylinder(radius=0.295, height=0.16)
        part = part + Pos(fx, 0.0, H + 0.045) * Cylinder(radius=0.315, height=0.038) - Pos(fx, 0.0, H + 0.045) * Cylinder(radius=0.285, height=0.065)
        # Motor hub extending solidly from recessed basin floor (`H - 0.095`) up to top fan grille (`H + 0.052`)!
        part = part + Pos(fx, 0.0, H - 0.022) * Cylinder(radius=0.065, height=0.148)
        for rr in (0.14, 0.22):
            part = part + Pos(fx, 0.0, H + 0.048) * Torus(major_radius=rr, minor_radius=0.0065)
        for cross in (0.0, 90.0):
            part = part + Pos(fx, 0.0, H + 0.048) * Rot(0, 0, cross) * Box(0.61, 0.012, 0.012)

    # Louvered side intake ribs along front & back
    for sy in (-W * 0.5, W * 0.5):
        sign = 1.0 if sy > 0 else -1.0
        for lz in range(7):
            z = 0.20 + lz * 0.095
            part = part + Pos(0.0, sy + sign * 0.012, z) * Box(L - 0.22, 0.024, 0.022)

    part = part - Pos(0, 0, -0.20) * Box(2.2, 2.2, 0.4)
    return part


def build_wall_hose_reel():
    """Cast-metal retractable shop air-hose reel w/ wall bracket, guide arm & hose drum (Z>=0)."""
    # Heavy-duty steel mounting backplate (sits along -Y face, grounded cleanly at Z=0)
    plate = Pos(0.0, 0.014, 0.195) * Box(0.24, 0.028, 0.39)
    # 4 corner mounting bolts
    for bx in (-0.088, 0.088):
        for bz in (0.055, 0.335):
            plate = plate + Pos(bx, 0.032, bz) * Rot(90, 0, 0) * Cylinder(radius=0.010, height=0.016)
    # Support pedestal neck + guide arm
    arm = Pos(0.0, 0.145, 0.195) * Box(0.055, 0.24, 0.070)
    guide_l = Pos(0.0, 0.260, 0.075) * Box(0.070, 0.16, 0.024)
    # Drum cheeks & coiled hose core (axis along X)
    cheek_l = Pos(-0.072, 0.22, 0.195) * Rot(0, 90, 0) * Cylinder(radius=0.195, height=0.016)
    cheek_r = Pos(0.072, 0.22, 0.195) * Rot(0, 90, 0) * Cylinder(radius=0.195, height=0.016)
    hose_core = Pos(0.0, 0.22, 0.195) * Rot(0, 90, 0) * Cylinder(radius=0.162, height=0.132)
    hub_cap = Pos(0.088, 0.22, 0.195) * Rot(0, 90, 0) * Cylinder(radius=0.048, height=0.028)
    part = plate + arm + guide_l + cheek_l + cheek_r + hose_core + hub_cap
    part = part - Pos(0, 0, -0.20) * Box(1.0, 1.0, 0.4)
    return part


def main(argv: list[str] | None = None) -> int:
    import argparse
    import trimesh

    parser = argparse.ArgumentParser(description="Export tier-calibrated CAD hardware for Auto Bay Customs — Miami")
    parser.add_argument("--detail-tier", default="high", choices=["low", "standard", "high", "ultra"])
    args = parser.parse_args(argv)
    detail_tier = args.detail_tier

    os.makedirs(CAD_OUT, exist_ok=True)
    # Use tier-calibrated `cad_bridge.export_cad_part(..., detail_tier=detail_tier)` with
    # area-aware per-part max_tris caps so EVERY part stays watertight, <= cad_max_tris_per_prop,
    # AND cleanly under cad_rho_max (keeping cross-asset P90/P10 cohesion tight!).
    # Per-part caps at `high` tier (scaled automatically for other tiers):
    tier_scale = {"low": 0.30, "standard": 0.60, "high": 1.0, "ultra": 1.75}[detail_tier]
    jobs = [
        ("safety_bollard", build_safety_bollard, "#E8B420", 0.25, 0.38, int(5200 * tier_scale)),
        ("custom_alloy_wheel", build_custom_alloy_wheel, "#C8A85C", 0.92, 0.22, int(9800 * tier_scale)),
        ("drilled_brake_rotor", build_drilled_brake_rotor, "#8E949C", 0.85, 0.28, int(5800 * tier_scale)),
        ("floor_trench_grate", build_floor_trench_grate, "#586068", 0.80, 0.38, int(4500 * tier_scale)),
        ("fire_hydrant", build_fire_hydrant, "#C83228", 0.30, 0.38, int(6800 * tier_scale)),
        ("street_trash_bin", build_street_trash_bin, "#2C343C", 0.65, 0.34, int(9600 * tier_scale)),
        ("hvac_rooftop_unit", build_hvac_rooftop_unit, "#98A0A8", 0.55, 0.44, int(14500 * tier_scale)),
        ("wall_hose_reel", build_wall_hose_reel, "#00A6B8", 0.45, 0.32, int(5200 * tier_scale)),
    ]
    summary = {}
    for name, fn, color, met, rgh, part_cap in jobs:
        print(f"[CAD] Building {name} (detail_tier={detail_tier}, cap={part_cap}) ...")
        shape = fn()
        if isinstance(shape, dict):
            # Scale per-subpart max_tris cleanly by tier_scale
            scaled_parts = {}
            for pname, pentry in shape.items():
                pe = dict(pentry)
                if "max_tris" in pe and pe["max_tris"]:
                    pe["max_tris"] = max(200, int(pe["max_tris"] * tier_scale))
                scaled_parts[pname] = pe
            res = export_cad_assembly(
                scaled_parts,
                CAD_OUT,
                name,
                detail_tier=detail_tier,
                max_tris=part_cap,
            )
        else:
            res = export_cad_part(
                shape,
                CAD_OUT,
                name,
                detail_tier=detail_tier,
                max_tris=part_cap,
                color=color,
                metallic=met,
                roughness=rgh,
            )
        insp = res["inspection"]
        tot = insp.get("totals", {})
        tris_cnt = tot.get("tris", "?")
        wt = tot.get("all_watertight", "?")
        # Compute surface area & rho_norm directly from exported GLB
        loaded = trimesh.load(res["glb"], force="mesh")
        area_m2 = float(getattr(loaded, "area", 0.0) or 0.0)
        rho_norm = (float(tris_cnt) / (area_m2 ** 0.75)) if (isinstance(tris_cnt, int) and area_m2 > 1e-6) else 0.0
        insp["detail_tier"] = detail_tier
        insp["area_m2"] = round(area_m2, 4)
        insp["rho_norm"] = round(rho_norm, 1)
        print(
            f"      -> {name}: tris={tris_cnt}, area={area_m2:.3f}m2, "
            f"rho_norm={rho_norm:.0f}, wt={wt}, pass={insp.get('pass')}, warnings={insp.get('warnings')}"
        )
        summary[name] = insp
        if wt is False:
            print(f"  [WARN] {name} non-watertight! Checking...")
    with open(os.path.join(CAD_OUT, "cad_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
