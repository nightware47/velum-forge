"""Stage 1: Precision OpenCascade B-Rep CAD Hardware (`build123d` -> STEP + 1:1 m Watertight GLB).

Run via Velum Forge .venv Python:
    .venv\\Scripts\\python.exe examples\\la_cafe\\build_hardware_cad.py
"""
from __future__ import annotations

import json
import math
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
CAD_ENGINE = os.path.join(REPO_ROOT, "engine", "cad")
if CAD_ENGINE not in sys.path:
    sys.path.insert(0, CAD_ENGINE)

from build123d import Align, Axis, Box, Compound, Cylinder, Location, Sphere, Torus  # noqa: E402
import cad_bridge  # noqa: E402

OUT_CAD_DIR = os.path.join(THIS_DIR, "cad")


def build_corner_trash_bin():
    """Slotted green Miami Beach corner metal trash bin (Z_min = 0.000, H = 0.94 m)."""
    # Stepped cast base plinth + tapered drum body + 18 vertical structural ribs + hooded rim
    base_ring = Cylinder(radius=0.255, height=0.05, align=(Align.CENTER, Align.CENTER, Align.MIN))
    body = Cylinder(radius=0.235, height=0.78, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0, 0.045)))
    top_collar = Cylinder(radius=0.260, height=0.065, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0, 0.79)))
    inner_bore = Cylinder(radius=0.175, height=0.12, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0, 0.78)))
    shell = (base_ring + body + top_collar) - inner_bore

    # 18 vertical cast-metal exterior flutes around body
    rib_parts = []
    n_ribs = 18
    for i in range(n_ribs):
        ang = 2.0 * math.pi * i / n_ribs
        rx = 0.236 * math.cos(ang)
        ry = 0.236 * math.sin(ang)
        rib = Box(0.022, 0.024, 0.72, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
            Location((rx, ry, 0.06), (0, 0, math.degrees(ang)))
        )
        rib_parts.append(rib)
    # Domed top lip ring
    lip = Torus(major_radius=0.242, minor_radius=0.024).move(Location((0, 0, 0.855)))
    part = shell + lip
    for r in rib_parts:
        part = part + r
    return part


def build_espresso_machine():
    """Commercial Italian 2-group brass/chrome espresso machine (Z_min = 0.000, W=0.68 m, D=0.50 m, H=0.52 m)."""
    # Recessed lower drip tray base + main boiler chassis + upper cup warmer deck
    base = Box(0.68, 0.50, 0.085, align=(Align.CENTER, Align.CENTER, Align.MIN))
    # Rubber feet seated at Z=0
    feet = []
    for sx in (-0.29, 0.29):
        for sy in (-0.20, 0.20):
            feet.append(Cylinder(0.024, 0.025, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((sx, sy, 0.0))))
    body_rear = Box(0.66, 0.34, 0.41, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0.0, -0.075, 0.075)))
    head_overhang = Box(0.64, 0.16, 0.16, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0.0, 0.14, 0.31)))
    cup_rail_back = Box(0.64, 0.016, 0.055, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0.0, -0.235, 0.48)))
    cup_rail_l = Box(0.016, 0.34, 0.055, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((-0.312, -0.07, 0.48)))
    cup_rail_r = Box(0.016, 0.34, 0.055, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0.312, -0.07, 0.48)))

    part = base + body_rear + head_overhang + cup_rail_back + cup_rail_l + cup_rail_r
    for ft in feet:
        part = part + ft

    # Dual machined E61 groupheads + portafilter spouts + forward ergonomic handles
    for gx in (-0.165, 0.165):
        grp = Cylinder(0.044, 0.095, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((gx, 0.165, 0.235)))
        pf_cup = Cylinder(0.036, 0.042, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((gx, 0.165, 0.195)))
        pf_handle = Cylinder(0.014, 0.135, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
            Location((gx, 0.185, 0.214), (-82, 0, 0))
        )
        part = part + grp + pf_cup + pf_handle

    # Twin pressure gauge bezels on front face
    for px in (-0.06, 0.06):
        gauge = Cylinder(0.028, 0.022, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
            Location((px, 0.215, 0.405), (-90, 0, 0))
        )
        part = part + gauge

    # Left & right angled steam wands + knurled valve knobs
    for side in (-1, 1):
        knob = Cylinder(0.024, 0.038, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
            Location((side * 0.275, 0.205, 0.395), (-90, 0, 0))
        )
        wand = Cylinder(0.006, 0.19, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
            Location((side * 0.275, 0.195, 0.345), (158, side * 12, 0))
        )
        part = part + knob + wand

    return part


def build_umbrella_collar():
    """Heavy cast-iron umbrella base socket flange + vertical hub sleeve + locking thumbscrew."""
    flange = Cylinder(0.115, 0.024, align=(Align.CENTER, Align.CENTER, Align.MIN))
    neck = Cylinder(0.048, 0.22, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0, 0.02)))
    ring_top = Torus(0.049, 0.011).move(Location((0, 0, 0.235)))
    bolt_boss = Cylinder(0.015, 0.045, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
        Location((0.042, 0, 0.175), (0, 90, 0))
    )
    t_knob = Cylinder(0.007, 0.065, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
        Location((0.082, 0, 0.175), (90, 0, 0))
    )
    part = flange + neck + ring_top + bolt_boss + t_knob
    # 4 perimeter cast bolt bosses on base flange
    for i in range(4):
        ang = math.radians(45 + 90 * i)
        bx, by = 0.088 * math.cos(ang), 0.088 * math.sin(ang)
        bolt = Cylinder(0.011, 0.016, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((bx, by, 0.022)))
        part = part + bolt
    return part


def build_wall_sconce():
    """Art Deco exterior/interior flanged brass sconce bracket & ribbed lantern housing (back at Y=0, extends +Y)."""
    # Vertical stepped Art Deco backplate mounted flush against wall (Y=0..0.028)
    backplate = Box(0.11, 0.028, 0.26, align=(Align.CENTER, Align.MIN, Align.MIN))
    arm = Cylinder(0.016, 0.13, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
        Location((0, 0.020, 0.13), (-90, 0, 0))
    )
    collar = Cylinder(0.052, 0.036, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0.145, 0.06)))
    cap = Cylinder(0.056, 0.030, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0.145, 0.215)))
    globe = Cylinder(0.046, 0.14, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(Location((0, 0.145, 0.085)))
    finial = Sphere(0.022).move(Location((0, 0.145, 0.250)))
    return backplate + arm + collar + cap + globe + finial


def build_manhole_cover():
    """Circular cast-iron Ocean Dr storm utility manhole rim & ribbed cover lid (Z_min = 0.000, R = 0.36 m)."""
    rim = Cylinder(0.365, 0.022, align=(Align.CENTER, Align.CENTER, Align.MIN))
    lid = Cylinder(0.325, 0.028, align=(Align.CENTER, Align.CENTER, Align.MIN))
    part = rim + lid
    for r_ring in (0.12, 0.22, 0.30):
        part = part + Torus(r_ring, 0.006).move(Location((0, 0, 0.028)))
    for i in range(8):
        ang = math.degrees(2.0 * math.pi * i / 8.0)
        spoke = Box(0.28, 0.014, 0.008, align=(Align.CENTER, Align.CENTER, Align.MIN)).move(
            Location((0, 0, 0.025), (0, 0, ang))
        )
        part = part + spoke
    return part


def main() -> int:
    os.makedirs(OUT_CAD_DIR, exist_ok=True)
    specs = [
        ("cad_trash_bin", build_corner_trash_bin, "#134D34", 0.35, 0.50, 0.006, 0.55),
        ("cad_espresso_group", build_espresso_machine, "#C8CDD2", 0.92, 0.18, 0.004, 0.45),
        ("cad_umbrella_collar", build_umbrella_collar, "#2B2F33", 0.80, 0.45, 0.009, 0.65),
        ("cad_wall_sconce", build_wall_sconce, "#C9A14A", 0.88, 0.26, 0.005, 0.55),
        ("cad_manhole_cover", build_manhole_cover, "#3E4145", 0.72, 0.62, 0.010, 0.65),
    ]
    summary = {}
    for name, fn, color, met, rgh, lin_d, ang_d in specs:
        shape = fn()
        res = cad_bridge.export_cad_part(
            shape,
            OUT_CAD_DIR,
            name,
            export_step_file=True,
            export_glb_file=True,
            linear_deflection=lin_d,
            angular_deflection=ang_d,
            color=color,
            metallic=met,
            roughness=rgh,
        )
        insp = res["inspection"]
        tot = insp["totals"]
        print(
            f"[CAD] {name:20s} | tris={tot['tris']:5d} | watertight={tot['all_watertight']} | "
            f"size_m={tot['size_m']} | ground_z={tot['ground_z_m']} | pass={insp['pass']}"
        )
        if not insp["pass"] or not tot["all_watertight"]:
            print("  ERRORS/WARNINGS:", insp["errors"], insp["warnings"])
        summary[name] = tot
    with open(os.path.join(OUT_CAD_DIR, "cad_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
