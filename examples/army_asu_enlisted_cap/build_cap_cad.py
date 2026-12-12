"""Stage 1 OpenCascade B-Rep CAD hardware for the U.S. Army ASU Enlisted Service Cap (`build123d`).

Exports three watertight, tier-calibrated (`detail_tier="standard"`) components in 1:1 meters (+Z up,
centered at X=0, Y=0, resting on Z_min=0.0000 m) to `examples/army_asu_enlisted_cap/cad/`:
  - `coat_of_arms_disk.glb` / `.step`: Pure, smooth, rimless, gently domed 38.1 mm (1.5 in)
    mirror-polished brass disk (ZERO 3D eagle geometry, ZERO raised outer coin lip — Coat of Arms
    relief & shading driven 100% by texture maps) + rear mounting post stub (~384-512 tris).
  - `side_button.glb` / `.step`: 11.8 mm convex circular U.S. Army gold side strap button (~3.8 mm
    convex dome + chamfered rim + 2.4 mm rear shank post; <= 350 tris).
  - `chinstrap_keeper.glb` / `.step`: Rounded/filleted patent-leather sliding strap keeper collar loop
    (~16.0 mm tall x 11.5 mm wide along strap x 6.2 mm thick, bore 13.2 x 3.6 mm) to fit the 12.7 mm
    AR 670-1 chin strap cleanly at 1.0x scale (<= 350 tris).

Run via Velum Forge .venv Python:
    D:\\Blender\\Projects\\velum-forge-main\\.venv\\Scripts\\python.exe examples\\army_asu_enlisted_cap\\build_cap_cad.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

THIS_DIR = Path(__file__).resolve().parent
REPO_ROOT = THIS_DIR.parents[1]
CAD_ENGINE_DIR = REPO_ROOT / "engine" / "cad"
if str(CAD_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(CAD_ENGINE_DIR))

from build123d import (  # noqa: E402
    Axis,
    BuildLine,
    BuildPart,
    BuildSketch,
    Line,
    Mode,
    Plane,
    Polyline,
    RectangleRounded,
    ThreePointArc,
    extrude,
    fillet,
    make_face,
    revolve,
)
import cad_bridge  # noqa: E402


def build_coat_of_arms_disk():
    """Pure, smooth, rimless 38.1 mm (1.5 in) gently domed mirror-gold disk (texture-driven Coat of Arms).

    Local coordinates (meters, +Z front):
      - Centered at X=0.0, Y=0.0
      - Z_min = 0.0000 m (rear mounting post tip)
      - Rear mounting post: Z = 0.0000..0.0030 m (R = 2.4 mm stem)
      - Disk rear face: Z = 0.0030 m (with subtle 0.4 mm rear perimeter chamfer)
      - Smooth rimless outer edge: R = 19.05 mm (38.10 mm OD, ZERO raised outer coin lip)
      - Gentle convex mirror dome: Z = 0.0044 m at perimeter rising smoothly to Z = 0.0062 m at center.
    """
    with BuildPart() as bp:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline(
                    (0.0, 0.0000),
                    (0.0024, 0.0000),
                    (0.0024, 0.0030),
                    (0.01865, 0.0030),
                    (0.01905, 0.0034),
                    (0.01905, 0.0042),
                    (0.01875, 0.0045),
                )
                ThreePointArc(
                    (0.01875, 0.0045),
                    (0.00950, 0.00565),
                    (0.0, 0.00620),
                )
                Line((0.0, 0.00620), (0.0, 0.0000))
            make_face()
        revolve(axis=Axis.Z)
    return bp.part


def build_side_button():
    """11.8 mm convex circular U.S. Army gold side strap button with chamfered rim and rear shank post.

    Local coordinates (meters, +Z front):
      - Centered at X=0.0, Y=0.0
      - Z_min = 0.0000 m (rear shank post tip)
      - Rear shank post: Z = 0.0000..0.0024 m (R = 1.3 mm shank)
      - Button rear face: Z = 0.0024 m
      - Chamfered rim: R = 5.90 mm (11.80 mm OD)
      - Convex dome: Z = 0.0040..0.0062 m (3.8 mm dome head thickness)
    """
    with BuildPart() as bp:
        with BuildSketch(Plane.XZ):
            with BuildLine():
                Polyline(
                    (0.0, 0.0000),
                    (0.0013, 0.0000),
                    (0.0013, 0.0024),
                    (0.0053, 0.0024),
                    (0.0059, 0.0030),
                    (0.0059, 0.0035),
                    (0.0054, 0.0040),
                )
                ThreePointArc(
                    (0.0054, 0.0040),
                    (0.0028, 0.0056),
                    (0.0, 0.0062),
                )
                Line((0.0, 0.0062), (0.0, 0.0000))
            make_face()
        revolve(axis=Axis.Z)
    return bp.part


def build_chinstrap_keeper():
    """Rounded/filleted patent-leather sliding strap keeper collar loop (~16.0 x 11.5 x 6.2 mm).

    Local coordinates (meters, Z_min = 0.0000 m):
      - Centered at X=0.0, Y=0.0
      - Outer profile: 16.0 mm tall along X (across 12.7 mm AR 670-1 chin strap), 11.5 mm wide along Y
        (sleeve length along strap), 6.2 mm radial thickness along Z (Z = 0.0000..0.0062 m), with smooth
        2.6 mm stadium corner radius around strap edges + 0.50 mm filleted Y-end rims
      - Through-bore along Y: 13.2 mm (X) x 3.6 mm (Z) centered at Z = 0.0031 m (1.4 mm/1.3 mm walls)
        to fit the thicker double-layer 12.7 mm (1/2 in) chin strap cleanly at 1.0x scale.
    """
    sleeve_len_y = 0.0115
    outer_w_x = 0.0160
    outer_h_z = 0.0062
    bore_w_x = 0.0132
    bore_h_z = 0.0036

    loop_plane = Plane(
        origin=(0.0, -sleeve_len_y * 0.5, outer_h_z * 0.5),
        x_dir=(1.0, 0.0, 0.0),
        z_dir=(0.0, 1.0, 0.0),
    )
    with BuildPart() as bp_clean:
        with BuildSketch(loop_plane):
            RectangleRounded(outer_w_x, outer_h_z, radius=0.0026)
            RectangleRounded(bore_w_x, bore_h_z, radius=0.0012, mode=Mode.SUBTRACT)
        extrude(amount=sleeve_len_y)

        # Fillet the outer perimeter edges at Y = -5.75 mm and Y = +5.75 mm for smooth specular wrap
        outer_y_edges = bp_clean.edges().filter_by(
            lambda e: abs(abs(e.center().Y) - sleeve_len_y * 0.5) < 1e-4
            and (abs(e.center().Z - outer_h_z * 0.5) > bore_h_z * 0.52 or abs(e.center().X) > bore_w_x * 0.52)
        )
        if outer_y_edges:
            fillet(outer_y_edges, radius=0.00050)

    return bp_clean.part


def build_and_export(out_dir: Path, detail_tier: str = "standard") -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        {
            "name": "coat_of_arms_disk",
            "builder": build_coat_of_arms_disk,
            "color": "#F3DF9E",
            "metallic": 0.98,
            "roughness": 0.06,
            "linear_deflection": 0.022,
            "angular_deflection": 0.2618,
            "max_tris": 512,
        },
        {
            "name": "side_button",
            "builder": build_side_button,
            "color": "#E8D08B",
            "metallic": 0.96,
            "roughness": 0.16,
            "linear_deflection": 0.022,
            "angular_deflection": 0.36,
            "max_tris": 350,
        },
        {
            "name": "chinstrap_keeper",
            "builder": build_chinstrap_keeper,
            "color": "#111216",
            "metallic": 0.04,
            "roughness": 0.08,
            "linear_deflection": 0.014,
            "angular_deflection": 0.52,
            "max_tris": 350,
        },
    ]

    results: dict = {}
    for spec in specs:
        shape = spec["builder"]()
        res = cad_bridge.export_cad_part(
            shape,
            out_dir,
            spec["name"],
            export_step_file=True,
            export_glb_file=True,
            detail_tier=detail_tier,
            linear_deflection=spec["linear_deflection"],
            angular_deflection=spec["angular_deflection"],
            max_tris=spec["max_tris"],
            color=spec["color"],
            metallic=spec["metallic"],
            roughness=spec["roughness"],
        )
        insp = cad_bridge.inspect_mesh_file(res["glb"], max_tris_per_part=spec["max_tris"])
        res["inspection"] = insp
        tot = insp["totals"]
        p0 = insp["parts"][0]
        print(
            f"[CAD] {spec['name']:18s} | tris={tot['tris']:4d} | wt={tot['all_watertight']} | "
            f"wc={p0['winding_consistent']} | euler={p0['euler_number']} | "
            f"degen={p0['degenerate_tris']} | size_mm={[round(x * 1000, 2) for x in tot['size_m']]} | "
            f"z_min={tot['ground_z_m']:.5f}m | pass={insp['pass']}"
        )
        if insp["errors"] or insp["warnings"]:
            print("  ERRORS:", insp["errors"])
            print("  WARNINGS:", insp["warnings"])
        if not insp["pass"] or not tot["all_watertight"] or p0["degenerate_tris"] > 0:
            raise RuntimeError(f"CAD inspection failed for {spec['name']}: {insp}")
        results[spec["name"]] = res

    summary_path = out_dir / "cad_summary.json"
    with summary_path.open("w", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Build U.S. Army ASU Enlisted Cap B-Rep CAD hardware.")
    parser.add_argument("--out-dir", default=str(THIS_DIR / "cad"))
    parser.add_argument("--detail-tier", default="standard", choices=["low", "standard", "high", "ultra"])
    args = parser.parse_args()
    build_and_export(Path(args.out_dir), detail_tier=args.detail_tier)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
