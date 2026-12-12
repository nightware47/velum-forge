r"""Velum Forge Stage 1 — Tier-Calibrated OpenCascade B-Rep CAD Hardware (`build123d`)
for Sol Market — Miami Neighborhood Supermarket & Convenience Store.

Exports 4 watertight B-Rep commercial supermarket hardware assemblies (`STEP` + `1:1 m` `GLB`)
calibrated strictly to `--detail-tier standard` (`cad_max_tris_per_prop <= 6000`, `cad_rho_max <= 6000`):
  1. `loading_bollard`   — Commercial safety-yellow dock guard bollard w/ 4-bolt base flange & domed cap
  2. `dock_bumper`       — Bolted heavy-duty laminated rubber loading-dock bumper w/ steel angle brackets
  3. `produce_scale`     — Hanging commercial analog dial produce scale head, yoke & weigh pan assembly
  4. `deli_slicer`       — Commercial stainless-steel meat & cheese slicer w/ rotary blade guard & carriage

All parts modeled strictly in meters (`1.0 = 1.0 m`, `+Z = Up`, grounded cleanly at `Z_min = 0.0000 m`).
"""
from __future__ import annotations

import argparse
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
)
from cad_bridge import export_cad_assembly, export_cad_part  # noqa: E402

CAD_OUT = os.path.join(THIS_DIR, "cad")


def build_loading_bollard():
    """Safety-yellow commercial loading-dock steel guard bollard (D=0.168 m, H=1.06 m, Z>=0)."""
    with BuildPart() as p:
        with BuildSketch(Plane.XY):
            RectangleRounded(0.28, 0.28, radius=0.024)
        extrude(amount=0.020)
        with Locations([(-0.10, -0.10, 0.020), (0.10, -0.10, 0.020), (-0.10, 0.10, 0.020), (0.10, 0.10, 0.020)]):
            Cylinder(radius=0.013, height=0.016, align=(Align.CENTER, Align.CENTER, Align.MIN))
            Cylinder(radius=0.018, height=0.005, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0, 0, 0.020)):
            Cylinder(radius=0.098, height=0.040, align=(Align.CENTER, Align.CENTER, Align.MIN))
            Cylinder(radius=0.084, height=0.956, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations((0, 0, 0.976)):
            Sphere(radius=0.084)
        for rz in (0.76, 0.87):
            with Locations((0, 0, rz)):
                Torus(major_radius=0.086, minor_radius=0.0055, mode=Mode.SUBTRACT)
        with Locations((0, 0, -0.20)):
            Box(0.8, 0.8, 0.4, mode=Mode.SUBTRACT)
    return p.part


def build_dock_bumper():
    """Heavy-duty laminated rubber commercial loading-dock bumper w/ bolted steel end angles (W=0.30, D=0.12, H=0.52 m).

    Local coords: back mounting plate lies on `Y = 0` facing `-Y` (projects into `-Y` outward), centered in X, `Z in [0, 0.52]`.
    """
    # Twin galvanized steel side-mounting angle brackets (X = -0.15..-0.115 and +0.115..+0.15)
    bracket_l = Pos(-0.135, -0.010, 0.26) * Box(0.055, 0.020, 0.52) + Pos(-0.108, -0.056, 0.26) * Box(0.012, 0.104, 0.50)
    bracket_r = Pos(0.135, -0.010, 0.26) * Box(0.055, 0.020, 0.52) + Pos(0.108, -0.056, 0.26) * Box(0.012, 0.104, 0.50)
    steel = bracket_l + bracket_r
    for sx in (-0.138, 0.138):
        for bz in (0.08, 0.26, 0.44):
            steel = steel + Pos(sx, -0.026, bz) * Rot(90, 0, 0) * Cylinder(radius=0.011, height=0.018)
    # Two horizontal tie-rods piercing the rubber laminations
    for tz in (0.14, 0.38):
        steel = steel + Pos(0.0, -0.062, tz) * Rot(0, 90, 0) * Cylinder(radius=0.010, height=0.25)

    # Heavy laminated rubber bumper core (`>= 3 mm` clearance inside side flanges)
    rubber = Pos(0.0, -0.066, 0.26) * Box(0.200, 0.116, 0.48)
    for k in range(7):
        gz = 0.06 + k * 0.066
        rubber = rubber - Pos(0.0, -0.122, gz) * Box(0.206, 0.014, 0.010)
    rubber = rubber - Pos(0.0, 0.05, 0.26) * Box(0.5, 0.1, 0.7)

    return {
        "SteelBrackets": {"shape": steel, "color": "#8E969E", "metallic": 0.88, "roughness": 0.34, "max_tris": 1100},
        "RubberCore": {"shape": rubber, "color": "#1E2024", "metallic": 0.05, "roughness": 0.80, "max_tris": 900},
    }


def build_produce_scale():
    """Hanging commercial produce dial scale head, suspension ring & stainless weigh pan (H=0.78 m, Z>=0).

    Origin at pan underside `Z = 0.000`, top suspension ring at `Z = 0.78 m`.
    """
    # Lower curved stainless steel produce weigh scoop pan (Z = 0.00 .. 0.075)
    pan_base = Pos(0, 0, 0.014) * Cylinder(radius=0.165, height=0.028)
    pan_rim = Pos(0, 0, 0.048) * Cylinder(radius=0.175, height=0.056) - Pos(0, 0, 0.060) * Cylinder(radius=0.158, height=0.052)
    pan = (pan_base + pan_rim) - Pos(0, 0, -0.10) * Box(0.6, 0.6, 0.2)

    # 3 suspension rods + top yoke connecting pan to dial body (Z = 0.05 .. 0.44)
    hw = Pos(0, 0, 0.38) * Cylinder(radius=0.014, height=0.11)
    for k in range(3):
        ang = math.radians(k * 120.0 + 30.0)
        rx0, ry0 = 0.158 * math.cos(ang), 0.158 * math.sin(ang)
        rx1, ry1 = 0.010 * math.cos(ang), 0.010 * math.sin(ang)
        mid = ((rx0 + rx1) * 0.5, (ry0 + ry1) * 0.5, 0.215)
        vec = (rx1 - rx0, ry1 - ry0, 0.31)
        length = math.sqrt(vec[0] ** 2 + vec[1] ** 2 + vec[2] ** 2)
        pitch = math.degrees(math.acos(vec[2] / length))
        yaw = math.degrees(math.atan2(vec[1], vec[0]))
        rod = Pos(*mid) * Rot(0, 0, yaw) * Rot(0, pitch, 0) * Cylinder(radius=0.0045, height=length)
        hw = hw + rod
    # Top hanging shackle & ring (Z = 0.68 .. 0.78)
    hw = hw + Pos(0, 0, 0.705) * Cylinder(radius=0.014, height=0.060)
    hw = hw + Pos(0, 0, 0.752) * Rot(90, 0, 0) * Torus(major_radius=0.028, minor_radius=0.007)

    # Circular double-sided dial scale body (center at Z = 0.56, R = 0.125, thickness Y = 0.084)
    dial_body = Pos(0, 0, 0.56) * Rot(90, 0, 0) * Cylinder(radius=0.128, height=0.082)
    dial_rim_f = Pos(0, 0.042, 0.56) * Rot(90, 0, 0) * Torus(major_radius=0.122, minor_radius=0.011)
    dial_rim_b = Pos(0, -0.042, 0.56) * Rot(90, 0, 0) * Torus(major_radius=0.122, minor_radius=0.011)
    body = dial_body + dial_rim_f + dial_rim_b

    # Crisp white stepped dial faces on both sides (+Y and -Y, embedded 4 mm into body & 7 mm proud -> >= 4 mm clearance, 0 ZF!)
    face_f = Pos(0, 0.0425, 0.56) * Rot(90, 0, 0) * Cylinder(radius=0.104, height=0.011)  # Y = 0.037..0.048 (body face at 0.041)
    face_b = Pos(0, -0.0425, 0.56) * Rot(90, 0, 0) * Cylinder(radius=0.104, height=0.011)
    faces = face_f + face_b

    return {
        "ScalePan": {"shape": pan, "color": "#CFD6DC", "metallic": 0.92, "roughness": 0.22, "max_tris": 700},
        "ScaleHardware": {"shape": hw, "color": "#AEB6BE", "metallic": 0.90, "roughness": 0.26, "max_tris": 700},
        "DialBody": {"shape": body, "color": "#0E6E58", "metallic": 0.35, "roughness": 0.28, "max_tris": 800},
        "DialFace": {"shape": faces, "color": "#F2EFE8", "metallic": 0.05, "roughness": 0.35, "max_tris": 300},
    }


def build_deli_slicer():
    """Commercial stainless-steel supermarket deli meat & cheese slicer (W=0.52, D=0.46, H=0.42 m, Z>=0)."""
    # Cast aluminum base housing + 4 rubber non-slip feet (Z = 0.00 .. 0.125, feet embed 14 mm into base -> 100% connected!)
    feet = None
    for fx in (-0.19, 0.19):
        for fy in (-0.16, 0.16):
            ft = Pos(fx, fy, 0.022) * Cylinder(radius=0.024, height=0.044)
            feet = ft if feet is None else (feet + ft)

    base = Pos(0.0, 0.0, 0.078) * Box(0.46, 0.38, 0.096)
    motor_cyl = Pos(-0.10, -0.01, 0.185) * Rot(0, 72, 0) * Cylinder(radius=0.068, height=0.20)
    neck = Pos(0.04, 0.01, 0.175) * Box(0.14, 0.12, 0.12)
    # Gauge plate seated solidly onto `neck` + connecting support rib -> 1 single solid body!
    gauge_plate = Pos(0.092, 0.038, 0.235) * Rot(0, -32, 0) * Box(0.020, 0.18, 0.18)
    gauge_rib = Pos(0.078, 0.032, 0.195) * Box(0.065, 0.09, 0.08)
    # Angled product carriage tray & sturdy slide arm welding base solidly to tilted tray (`1` single watertight SlicerBody!)
    slide_arm = Pos(-0.03, 0.125, 0.185) * Box(0.095, 0.095, 0.215)
    tray_local = Box(0.22, 0.16, 0.018) + Pos(-0.10, 0.0, 0.042) * Box(0.018, 0.16, 0.095)
    tray_assy = Pos(-0.04, 0.14, 0.275) * Rot(0, -35, 0) * tray_local
    body = (base + motor_cyl + neck + gauge_plate + gauge_rib + slide_arm + tray_assy) - Pos(0, 0, -0.10) * Box(1.0, 1.0, 0.2)

    # Circular rotary slicing blade + central drive hub (hub shaft extends solidly into `neck` -> 0 detached islands!)
    blade = Pos(0.03, -0.102, 0.262) * Rot(0, -32, 0) * Rot(90, 0, 0) * Cylinder(radius=0.138, height=0.008)
    blade_hub = Pos(0.03, -0.045, 0.262) * Rot(0, -32, 0) * Rot(90, 0, 0) * Cylinder(radius=0.036, height=0.132)
    blade_grp = blade + blade_hub

    # Red/Black ergonomic thickness dial, push-grip handle (seated solidly on `tray_back` center `(-0.04, 0.14, 0.275)`!) & feet
    dial_knob = Pos(0.195, 0.165, 0.092) * Rot(90, 0, 0) * Cylinder(radius=0.030, height=0.090)
    grip_post = Pos(-0.04, 0.175, 0.275) * Rot(90, 0, 0) * Cylinder(radius=0.016, height=0.155)
    grip_knob = Pos(-0.04, 0.252, 0.275) * Sphere(radius=0.025)
    accents = feet + dial_knob + grip_post + grip_knob

    return {
        "SlicerBody": {"shape": body, "color": "#C4CCD4", "metallic": 0.90, "roughness": 0.24, "max_tris": 1600},
        "SlicerBlade": {"shape": blade_grp, "color": "#E2E6EA", "metallic": 0.96, "roughness": 0.14, "max_tris": 700},
        "SlicerControls": {"shape": accents, "color": "#1C2026", "metallic": 0.12, "roughness": 0.55, "max_tris": 600},
    }


def main(argv: list[str] | None = None) -> int:
    import trimesh

    parser = argparse.ArgumentParser(description="Export tier-calibrated CAD hardware for Miami Supermarket")
    parser.add_argument("--detail-tier", default="standard", choices=["low", "standard", "high", "ultra"])
    args = parser.parse_args(argv)
    detail_tier = args.detail_tier

    os.makedirs(CAD_OUT, exist_ok=True)
    tier_scale = {"low": 0.55, "standard": 1.0, "high": 1.6, "ultra": 2.4}[detail_tier]
    jobs = [
        ("loading_bollard", build_loading_bollard, "#E8B420", 0.25, 0.36, int(2400 * tier_scale)),
        ("dock_bumper", build_dock_bumper, "#22262C", 0.45, 0.55, int(2000 * tier_scale)),
        ("produce_scale", build_produce_scale, "#0E6E58", 0.65, 0.28, int(2500 * tier_scale)),
        ("deli_slicer", build_deli_slicer, "#C4CCD4", 0.90, 0.24, int(2900 * tier_scale)),
    ]
    summary = {}
    for name, fn, color, met, rgh, part_cap in jobs:
        print(f"[CAD] Building {name} (detail_tier={detail_tier}, cap={part_cap}) ...")
        shape = fn()
        if isinstance(shape, dict):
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
    with open(os.path.join(CAD_OUT, "cad_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
