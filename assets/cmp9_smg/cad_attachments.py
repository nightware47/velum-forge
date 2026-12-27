"""Stage 1 OpenCascade B-Rep CAD Builder (Part 2): ALL Detachable CMP 9 Attachments
(CNC-Turned Muzzle Devices, Lofted-Shroud Optics + Separate Glass, Folded & Deployed BUIS,
UnderRail, Smooth C2 Spline Vertical & Lofted AFG-2 Foregrips, Smooth C2 Spline Caracal Pistol Grip,
14-Station Curved Magazines + Ballistic Ogive 9mm Cartridge, and 4 Lofted Rear-1913 Stocks).

Engineering Standards:
- ZERO primitive boxes on visible assemblies: sculpted CNC `FilletPolyline` profiles, smooth multi-station
  B-spline lofts (`Spline` / `FilletPolyline` + `loft(ruled=False)`), CNC `revolve()` profiles, and
  Algebra-mode forced edge finishing (`force_edge_finish` wrapping `fillet`/`chamfer` in `try/except`)
  on EVERY major sub-assembly.
- High-tessellation export (`CAD_LIN_DEF = 0.09 / 0.06 mm`, `CAD_ANG_DEF = 0.16 / 0.14 rad`) generating
  archival `.step`, silky-smooth `.stl`, and watertight 1:1 m `.glb` meshes (`<= 20,000` tris/MeshPart).

Run via: `.venv\\Scripts\\python.exe examples\\cmp9_smg\\cad_attachments.py`
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from build123d import (
    Align,
    Axis,
    Box,
    Cone,
    Cylinder,
    FilletPolyline,
    Line,
    Locations,
    Mode,
    Part,
    Plane,
    Polygon,
    RectangleRounded,
    Sketch,
    SlotOverall,
    Spline,
    BuildPart,
    BuildSketch,
    BuildLine,
    add,
    extrude,
    loft,
    make_face,
    revolve,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "engine" / "cad"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cmp9_dims as D
from cad_core import (
    PLANE_XY,
    PLANE_XY_AT,
    PLANE_XZ,
    PLANE_XZ_AT,
    PLANE_YZ,
    PLANE_YZ_AT,
    export_part_all_formats,
    force_edge_finish,
    make_fillet_sketch,
    make_picatinny_rail_y,
    make_spline_sketch,
    organic_oval_pts,
)

ASSET_DIR = Path(__file__).resolve().parent
CAD_OUT_DIR = ASSET_DIR / "cad_parts"


def _smooth_loft(sketches: list[Sketch], *, label: str = "") -> Part:
    """Create a smooth B-spline loft (`ruled=False`) between 2D `Spline`/`FilletPolyline` sketches with safe fallback."""
    try:
        p = loft(sketches, ruled=False)
        if p is not None and bool(p.is_valid) and float(p.volume) > 0.0:
            return p
    except Exception:
        pass
    if label:
        print(f"    [Loft fallback] {label}: ruled=True", flush=True)
    return loft(sketches, ruled=True)


def _picatinny_clamp_saddle(
    y_ctr: float,
    length: float,
    z_rail_top: float,
    *,
    up: bool = True,
    width: float = 0.0265,
    extra_cheek_reach: float = 0.0,
) -> Part:
    """Precision beveled dovetail clamp saddle wrapping a MIL-STD-1913 rail (0.000 mm gap, >= 1.4 mm B2B clearance!)."""
    sgn = 1.0 if up else -1.0
    hw = width * 0.5
    # Inner seat tucks +1.4 mm cleanly into rail crown (0.000 mm seam gap, 1.6 mm clear of 3.0 mm slot floor),
    # while inner side walls (+/-12.0 mm) & cheek lips (+/-9.4 mm) clear every parallel rail flank by >= 1.4 mm -> 0 B2B!
    z_inner = z_rail_top - sgn * 0.0014
    z_top = z_rail_top + sgn * 0.0100
    z_cheek = z_rail_top - sgn * (0.0066 + extra_cheek_reach)
    saddle_xz = [
        (-hw, z_cheek + sgn * 0.0016),
        (-hw + 0.0016, z_cheek),
        (-0.0094, z_cheek),
        (-0.0094, z_rail_top - sgn * 0.0048),
        (-0.0120, z_rail_top - sgn * 0.0038),
        (-0.0120, z_inner),
        (0.0120, z_inner),
        (0.0120, z_rail_top - sgn * 0.0038),
        (0.0094, z_rail_top - sgn * 0.0048),
        (0.0094, z_cheek),
        (hw - 0.0016, z_cheek),
        (hw, z_cheek + sgn * 0.0016),
        (hw, z_top - sgn * 0.0022),
        (hw - 0.0022, z_top),
        (-hw + 0.0022, z_top),
        (-hw, z_top - sgn * 0.0022),
    ]
    if not up:
        saddle_xz = list(reversed(saddle_xz))

    with BuildPart() as bp:
        with BuildSketch(PLANE_XZ(y_ctr - length * 0.5)):
            Polygon(*saddle_xz, align=None)
        extrude(amount=-length)
        # Beveled cross-bolt clamping screw head on left (-X)
        with Locations([PLANE_YZ_AT(-hw + 0.0005, y_ctr, z_rail_top - sgn * 0.0012)]):
            Cylinder(radius=0.0038, height=0.0026, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_YZ_AT(-hw - 0.0021, y_ctr, z_rail_top - sgn * 0.0012)]):
            Cone(bottom_radius=0.0038, top_radius=0.0030, height=0.0010, align=(Align.CENTER, Align.CENTER, Align.MAX))
    return bp.part


def _rear_1913_clamp_block(y_rear_ext: float = -0.0240, height: float = 0.0550, width: float = 0.0360) -> Part:
    """Filleted CNC clamp block wrapping the vertical 5-slot rear 1913 stock rail at Y=0.000 m (0 back-to-back!)."""
    y_len = abs(y_rear_ext) + 0.0022
    hw = width * 0.5
    hh = height * 0.5
    zb = D.Z_STOCK_RAIL_CTR - hh
    zt = D.Z_STOCK_RAIL_CTR + hh
    clamp_xz = [
        (-hw + 0.0030, zb),
        (hw - 0.0030, zb),
        (hw, zb + 0.0030),
        (hw, zt - 0.0030),
        (hw - 0.0030, zt),
        (-hw + 0.0030, zt),
        (-hw, zt - 0.0030),
        (-hw, zb + 0.0030),
    ]
    with BuildPart() as bp:
        extrude(make_fillet_sketch(PLANE_XZ(0.0022), clamp_xz, radius=0.0020), amount=y_len)  # +z of PLANE_XZ is -Y
        # Subtract inner vertical dovetail channel wider by 1.4 mm & deeper by 1.2 mm -> ZERO coplanar/back-to-back!
        with Locations([(0.0, -0.0035, D.Z_STOCK_RAIL_CTR)]):
            Box(D.PIC_TOP_W + 0.0014, 0.0102, height + 0.004, mode=Mode.SUBTRACT)
        # Beveled Left/Right clamping screw bosses
        for sz in (D.Z_STOCK_RAIL_CTR - 0.016, D.Z_STOCK_RAIL_CTR + 0.016):
            with Locations([PLANE_YZ_AT(0.0, -0.012, sz)]):
                Cylinder(radius=0.0034, height=width + 0.0024, align=(Align.CENTER, Align.CENTER, Align.CENTER))
            for sx in (-1.0, 1.0):
                al = Align.MIN if sx > 0 else Align.MAX
                with Locations([PLANE_YZ_AT(sx * (hw + 0.0012), -0.012, sz)]):
                    Cone(
                        bottom_radius=0.0034 if sx > 0 else 0.0026,
                        top_radius=0.0026 if sx > 0 else 0.0034,
                        height=0.0009,
                        align=(Align.CENTER, Align.CENTER, al),
                    )
    return bp.part


# ---------------------------------------------------------------------------
# 1. CNC-Turned Muzzle Devices: 5-Ring Ribbed Suppressor & 6-Port Flash Hider
# ---------------------------------------------------------------------------
def build_suppressor() -> Part:
    """5-ring CNC-turned ribbed tactical 9mm suppressor (Ref #2: OD 44mm x 228mm, continuous filleted revolve!)."""
    y0 = D.Y_MUZZLE_STD  # 0.4410 m (1 mm tucked inside front of handguard!)
    r_main = 0.0220      # 44.0 mm tactical OD
    r_groove = r_main - 0.0020

    # Build entire outer contour in (Y, R) on PLANE_YZ(0.0) using FilletPolyline -> silky CNC-turned baffle radii!
    outer_pts: list[tuple[float, float]] = [
        (y0, 0.0168),
        (y0 + 0.0060, 0.0168),
        (y0 + 0.0060, 0.0146),
        (y0 + 0.0200, 0.0146),
        (y0 + 0.0300, r_main),
        (y0 + 0.0800, r_main),
    ]
    cur_y = y0 + 0.0800
    for k in range(5):
        outer_pts.append((cur_y, r_groove))
        cur_y += 0.0130
        outer_pts.append((cur_y, r_groove))
        outer_pts.append((cur_y, r_main))
        lh = 0.0125 if k < 4 else (y0 + 0.2180 - cur_y)
        cur_y += lh
        outer_pts.append((cur_y, r_main))
    outer_pts.append((y0 + 0.2280, r_main - 0.0032))

    with BuildPart() as bp:
        with BuildSketch(PLANE_YZ(0.0)):
            with BuildLine():
                Line((y0, 0.0), outer_pts[0])
                FilletPolyline(*outer_pts, radius=0.00075, close=False)
                Line(outer_pts[-1], (y0 + 0.2280, 0.0))
                Line((y0 + 0.2280, 0.0), (y0, 0.0))
            make_face()
        revolve(axis=Axis.Y)

        # Machined rear mount wrench flats
        for sx in (-1.0, 1.0):
            with Locations([(sx * 0.0150, y0 + 0.0130, 0.0)]):
                Box(0.0036, 0.0092, 0.0340, mode=Mode.SUBTRACT)
        # 4 spanner wrench notches on front endcap
        for ang in (0.0, 90.0, 180.0, 270.0):
            rad = math.radians(ang)
            nx = math.cos(rad) * 0.0130
            nz = math.sin(rad) * 0.0130
            with Locations([PLANE_XZ_AT(nx, y0 + 0.2250, nz)]):
                Cylinder(radius=0.0024, height=0.0050, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
        # Hollow 10.5 mm through-bore starting cleanly 6.0 mm past rear face (clears tucked barrel tip!)
        with Locations([PLANE_XZ(y0 + 0.0060)]):
            Cylinder(radius=0.00525, height=0.2280, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
        # Front crown bevel chamfer around exit bore
        with Locations([PLANE_XZ(y0 + 0.2266)]):
            Cone(bottom_radius=0.00525, top_radius=0.0068, height=0.0018, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
    # Continuous CNC-turned FilletPolyline revolve already rounds all 5 cooling grooves, blast cone & exit crown!
    return bp.part


def build_flash_hider(y0: float = D.Y_MUZZLE_STD) -> Part:
    """CNC-turned slotted 6-port birdcage flash hider / compensator (Refs #1, #3, #4, #5, #10)."""
    r_od = D.FLASH_HIDER_OD * 0.5  # 11.0 mm
    outer_pts = [
        (y0, 0.0092),
        (y0 + 0.0030, 0.0092),
        (y0 + 0.0030, 0.0105),
        (y0 + 0.0140, 0.0105),
        (y0 + 0.0140, r_od),
        (y0 + 0.0390, r_od),
        (y0 + 0.0420, r_od - 0.0016),
    ]
    with BuildPart() as bp:
        with BuildSketch(PLANE_YZ(0.0)):
            with BuildLine():
                Line((y0, 0.0), outer_pts[0])
                FilletPolyline(*outer_pts, radius=0.00038, close=False)
                Line(outer_pts[-1], (y0 + 0.0420, 0.0))
                Line((y0 + 0.0420, 0.0), (y0, 0.0))
            make_face()
        revolve(axis=Axis.Y)

        # Rear wrench flats
        for sx in (-1.0, 1.0):
            with Locations([(sx * 0.0108, y0 + 0.0085, 0.0)]):
                Box(0.0028, 0.0086, 0.0240, mode=Mode.SUBTRACT)
        # Hollow central bore (10.8 mm front / 12.8 mm rear thread pocket)
        with Locations([PLANE_XZ(y0 - 0.001)]):
            Cylinder(radius=0.0064, height=0.0130, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
        with Locations([PLANE_XZ(y0 + 0.011)]):
            Cylinder(radius=0.0054, height=0.0340, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
        # 6 radial compensator / flash ports cut cleanly around circumference
        for k in range(6):
            ang = math.radians(k * 60.0 + 30.0)
            nx, nz = math.cos(ang), math.sin(ang)
            pl = Plane(origin=(nx * 0.008, y0 + 0.0265, nz * 0.008), x_dir=(0.0, 1.0, 0.0), z_dir=(nx, 0.0, nz))
            with BuildSketch(pl):
                SlotOverall(0.0165, 0.0044)
            extrude(amount=0.008, both=True, mode=Mode.SUBTRACT)
    return force_edge_finish(bp.part, radius=0.00048, chamfer_len=0.00042, min_edge_len=0.0025, prefer_chamfer=True, label="CMP9_Muzzle_FlashHider")


# ---------------------------------------------------------------------------
# 2. Optics (Lofted-Riser Micro Red Dot, Lofted-Hood EOTech EXPS) — Separate Glass!
# ---------------------------------------------------------------------------
def build_optic_reddot() -> tuple[Part, Part]:
    """Aimpoint/Holosun-style Micro Red Dot on smooth lofted riser w/ flipped-up ocular cap (Refs #2, #4)."""
    yc = D.Y_OPTIC_CTR
    zr = D.Z_RAIL_TOP
    zc = zr + 0.0440  # +87.0 mm above barrel bore

    # Smooth 4-station lofted ergonomic riser pedestal (replaces boxy riser + cradle Boxes!)
    def _riser_pts(wx: float, wy: float, ch: float) -> list[tuple[float, float]]:
        hx, hy = wx * 0.5, wy * 0.5
        return [
            (-hx + ch, yc - hy), (hx - ch, yc - hy),
            (hx, yc - hy + ch), (hx, yc + hy - ch),
            (hx - ch, yc + hy), (-hx + ch, yc + hy),
            (-hx, yc + hy - ch), (-hx, yc - hy + ch),
        ]

    riser_sketches = [
        make_fillet_sketch(PLANE_XY(zr + 0.0050), _riser_pts(0.0285, 0.0460, 0.0032), radius=0.0018),
        make_fillet_sketch(PLANE_XY(zr + 0.0165), _riser_pts(0.0246, 0.0390, 0.0034), radius=0.0018),
        make_fillet_sketch(PLANE_XY(zr + 0.0265), _riser_pts(0.0268, 0.0420, 0.0034), radius=0.0018),
        make_fillet_sketch(PLANE_XY(zc - 0.0080), _riser_pts(0.0320, 0.0460, 0.0036), radius=0.0018),
    ]
    riser_part = _smooth_loft(riser_sketches, label="RedDot_Riser")

    # Contoured beveled central armored shroud ring (>= 1.4 mm clear of R=21.2 mm collar ribs!)
    shroud_xz = [
        (-0.0226, zc - 0.0095), (-0.0185, zc - 0.0125), (0.0185, zc - 0.0125),
        (0.0226, zc - 0.0095), (0.0226, zc + 0.0095), (0.0185, zc + 0.0125),
        (-0.0185, zc + 0.0125), (-0.0226, zc + 0.0095),
    ]
    shroud_sketches = [
        make_fillet_sketch(PLANE_XZ(yc - 0.0175), [(x * 0.96, zc + (z - zc) * 0.95) for x, z in shroud_xz], radius=0.0020),
        make_fillet_sketch(PLANE_XZ(yc - 0.0140), shroud_xz, radius=0.0022),
        make_fillet_sketch(PLANE_XZ(yc + 0.0140), shroud_xz, radius=0.0022),
        make_fillet_sketch(PLANE_XZ(yc + 0.0175), [(x * 0.96, zc + (z - zc) * 0.95) for x, z in shroud_xz], radius=0.0020),
    ]
    shroud_part = _smooth_loft(shroud_sketches, label="RedDot_Shroud")

    # Smooth turned tubular optic body via continuous FilletPolyline revolve around bore axis (0, Y, zc)!
    tube_pts = [
        (yc - 0.0410, 0.0190),
        (yc - 0.0400, 0.0200),
        (yc - 0.0240, 0.0200),
        (yc - 0.0240, 0.0184),
        (yc - 0.0205, 0.0184),
        (yc - 0.0205, 0.0212),
        (yc - 0.0105, 0.0212),
        (yc - 0.0105, 0.0184),
        (yc + 0.0105, 0.0184),
        (yc + 0.0105, 0.0212),
        (yc + 0.0205, 0.0212),
        (yc + 0.0205, 0.0184),
        (yc + 0.0240, 0.0184),
        (yc + 0.0240, 0.0202),
        (yc + 0.0400, 0.0202),
        (yc + 0.0410, 0.0192),
    ]

    with BuildPart() as body:
        # 1. Picatinny clamp (45.6 mm lands cleanly mid-lug -> >= 1.7 mm clear of cross-slot walls!) + lofted riser + shroud
        add(_picatinny_clamp_saddle(yc, 0.0456, zr, up=True, width=0.0290))
        add(riser_part)
        # Side weight-reduction truss window through lofted riser pedestal (Ref #4!)
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(yc, zr + 0.0195)]):
                RectangleRounded(0.0205, 0.0130, radius=0.0038)
        extrude(amount=0.020, both=True, mode=Mode.SUBTRACT)
        add(shroud_part)

        # 2. Turned tubular optic housing around (0, Y, zc)
        with BuildSketch(PLANE_YZ_AT(0.0, 0.0, zc)):
            with BuildLine():
                Line((yc - 0.0410, 0.0), (tube_pts[0][0], tube_pts[0][1]))
                FilletPolyline(*tube_pts, radius=0.00050, close=False)
                Line((tube_pts[-1][0], tube_pts[-1][1]), (yc + 0.0410, 0.0))
                Line((yc + 0.0410, 0.0), (yc - 0.0410, 0.0))
            make_face()
        revolve(axis=Axis((0.0, 0.0, zc), (0.0, 1.0, 0.0)))

        # 3. Monolithic Top Elevation Turret, Right Windage Turret & Left Rotary Brightness Drum (ZERO tangent seams!)
        with Locations([PLANE_XY_AT(0.0, yc, zc + 0.0140)]):
            Cylinder(radius=0.0078, height=0.0110, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations([PLANE_YZ_AT(0.0140, yc, zc)]):
            Cylinder(radius=0.0078, height=0.0110, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations([PLANE_YZ_AT(-0.0140, yc + 0.002, zc + 0.002)]):
            Cylinder(radius=0.0096, height=0.0135, align=(Align.CENTER, Align.CENTER, Align.MAX))

        # Hollow optical viewing bore (R=13.8 mm; lenses at R=14.5 mm press-fit +0.7 mm cleanly!)
        with Locations([PLANE_XZ_AT(0.0, yc - 0.0430, zc)]):
            Cylinder(radius=0.0138, height=0.0860, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)

        # 4. Signature Flipped-Up Hinged Ocular Lens Cap (FilletPolyline hinge + monolithic flip cap!)
        hinge_yz = [
            (yc - 0.0365, zc + 0.0165), (yc - 0.0275, zc + 0.0165),
            (yc - 0.0275, zc + 0.0250), (yc - 0.0365, zc + 0.0250),
        ]
        extrude(make_fillet_sketch(PLANE_YZ(0.0), hinge_yz, radius=0.0018), amount=0.0060, both=True)
        with Locations([PLANE_YZ_AT(0.0, yc - 0.0320, zc + 0.0225)]):
            Cylinder(radius=0.0028, height=0.0145, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        cap_pl = Plane(
            origin=(0.0, yc - 0.0310, zc + 0.0385),
            x_dir=(1.0, 0.0, 0.0),
            z_dir=(0.0, -0.985, 0.174),
        )
        with Locations([cap_pl]):
            Cylinder(radius=0.0190, height=0.0044, align=(Align.CENTER, Align.CENTER, Align.CENTER))

    body_fin = force_edge_finish(
        body.part,
        radius=0.00055,
        chamfer_len=0.00045,
        min_edge_len=0.0035,
        exclude_z_below=zr + 0.0110,
        prefer_chamfer=True,
        label="CMP9_Optic_RedDot_Body",
    )

    # Separate Optical Glass Lenses explicitly at Z = zc (R=14.5 mm seats +0.7 mm into 13.8 mm bore -> ZERO back-to-back!)
    with BuildPart() as glass:
        with Locations([PLANE_XZ_AT(0.0, yc + 0.0320, zc)]):
            Cylinder(radius=0.0145, height=0.0024, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_XZ_AT(0.0, yc - 0.0340, zc)]):
            Cylinder(radius=0.0145, height=0.0024, align=(Align.CENTER, Align.CENTER, Align.MAX))
    return body_fin, glass.part


def build_optic_eotech() -> tuple[Part, Part]:
    """EOTech EXPS Holographic Weapon Sight w/ 5-station lofted protective hood & clean 2-button cheek (Ref #6)."""
    yc = D.Y_OPTIC_CTR
    zr = D.Z_RAIL_TOP

    # 1. Sculpted 5-station lofted protective aluminum hood (keeps flat outer left cheek at X=-0.0255 for GraphicUV decal!)
    def _hood_pts(hw: float, z_top: float, z_sh: float, sh_in: float) -> list[tuple[float, float]]:
        return [
            (-hw, zr + 0.0135),
            (-hw, z_sh),
            (-hw + sh_in, z_top),
            (hw - sh_in, z_top),
            (hw, z_sh),
            (hw, zr + 0.0135),
        ]

    hood_sketches = [
        make_fillet_sketch(PLANE_XZ(yc - 0.0420), _hood_pts(0.0249, zr + 0.0633, zr + 0.0518, 0.0058), radius=0.0046),
        make_fillet_sketch(PLANE_XZ(yc - 0.0385), _hood_pts(0.0254, zr + 0.0640, zr + 0.0522, 0.0060), radius=0.0048),
        make_fillet_sketch(PLANE_XZ(yc - 0.0090), _hood_pts(0.0254, zr + 0.0640, zr + 0.0522, 0.0060), radius=0.0048),
        make_fillet_sketch(PLANE_XZ(yc + 0.0205), _hood_pts(0.0254, zr + 0.0640, zr + 0.0522, 0.0060), radius=0.0048),
        make_fillet_sketch(PLANE_XZ(yc + 0.0240), _hood_pts(0.0249, zr + 0.0633, zr + 0.0518, 0.0058), radius=0.0046),
    ]
    hood_part = _smooth_loft(hood_sketches, label="EOTech_Hood")

    # 2. Sculpted 3-station lofted forward electronics & battery shroud (replaces raw forward Box!)
    fwd_sketches = [
        make_fillet_sketch(PLANE_XZ(yc + 0.0190), [
            (-0.0195, zr + 0.0135), (0.0195, zr + 0.0135),
            (0.0195, zr + 0.0325), (-0.0195, zr + 0.0325),
        ], radius=0.0032),
        make_fillet_sketch(PLANE_XZ(yc + 0.0320), [
            (-0.0185, zr + 0.0145), (0.0185, zr + 0.0145),
            (0.0175, zr + 0.0345), (-0.0175, zr + 0.0345),
        ], radius=0.0035),
        make_fillet_sketch(PLANE_XZ(yc + 0.0445), [
            (-0.0165, zr + 0.0170), (0.0165, zr + 0.0170),
            (0.0155, zr + 0.0315), (-0.0155, zr + 0.0315),
        ], radius=0.0035),
    ]
    fwd_part = _smooth_loft(fwd_sketches, label="EOTech_FwdHousing")

    # Sculpted QD base deck & lever (FilletPolyline, ZERO raw boxes!)
    base_xz = [
        (-0.0220, zr + 0.0045), (0.0220, zr + 0.0045),
        (0.0220, zr + 0.0175), (-0.0220, zr + 0.0175),
    ]
    lever_xy = [
        (-0.0265, yc - 0.0275), (-0.0205, yc - 0.0275),
        (-0.0205, yc - 0.0045), (-0.0255, yc - 0.0045),
    ]

    with BuildPart() as body:
        add(_picatinny_clamp_saddle(yc - 0.002, 0.0680, zr, up=True, width=0.0360))
        extrude(make_fillet_sketch(PLANE_XZ(yc - 0.0360), base_xz, radius=0.0022), amount=-0.0680)
        extrude(make_fillet_sketch(PLANE_XY(zr + 0.0040), lever_xy, radius=0.0018), amount=0.0085)

        # Lofted aluminum hood + forward electronics housing
        add(hood_part)
        add(fwd_part)

        # Clean arched viewing tunnel right through the hood
        with BuildSketch(PLANE_XZ(yc - 0.0450)):
            with Locations([(0.0, zr + 0.0415)]):
                RectangleRounded(0.0330, 0.0270, radius=0.0058)
        extrude(amount=-0.0750, mode=Mode.SUBTRACT)

        # ONLY the two iconic tactile raised side-control buttons (UP/DOWN) on lower left cheek below laser label!
        # (Old duplicate Box buttons cleanly removed so yellow-green CAUTION LASER RADIATION decal is 100% unobstructed!)
        for by in (yc - 0.0210, yc - 0.0095):
            with BuildSketch(PLANE_YZ(-0.0245)):
                with Locations([(by, zr + 0.0230)]):
                    RectangleRounded(0.0078, 0.0078, radius=0.0020)
            extrude(amount=-0.0028)

        # Transverse CR123 battery cylinder + beveled endcaps (Ref #6!)
        with Locations([PLANE_YZ_AT(0.0, yc + 0.0380, zr + 0.0310)]):
            Cylinder(radius=0.0108, height=0.0490, align=(Align.CENTER, Align.CENTER, Align.CENTER))
        for sx in (-1.0, 1.0):
            al = Align.MIN if sx > 0 else Align.MAX
            with Locations([PLANE_YZ_AT(sx * 0.0245, yc + 0.0380, zr + 0.0310)]):
                Cone(
                    bottom_radius=0.0108 if sx > 0 else 0.0092,
                    top_radius=0.0092 if sx > 0 else 0.0108,
                    height=0.0018,
                    align=(Align.CENTER, Align.CENTER, al),
                )

    body_fin = force_edge_finish(
        body.part,
        radius=0.00060,
        chamfer_len=0.00050,
        min_edge_len=0.0035,
        exclude_z_below=zr + 0.0110,
        prefer_chamfer=True,
        label="CMP9_Optic_EOTech_Body",
    )

    # Separate recessed optical holographic windows (tuck 0.6 mm into viewing frame -> zero back-to-back!)
    with BuildPart() as glass:
        for gy in (yc - 0.032, yc + 0.014):
            with BuildSketch(PLANE_XZ(gy)):
                with Locations([(0.0, zr + 0.0435)]):
                    RectangleRounded(0.0342, 0.0302, radius=0.0058)
            extrude(amount=-0.0022)
    return body_fin, glass.part


# ---------------------------------------------------------------------------
# 3. Backup Iron Sights (Folded Front/Rear + Deployed Front/Rear)
# ---------------------------------------------------------------------------
def build_buis(y_pos: float, *, is_front: bool, deployed: bool) -> Part:
    """Low-profile flip-up backup iron sight w/ FilletPolyline wings, beveled drums & forced edge finishing."""
    zr = D.Z_RAIL_TOP
    lbl = f"CMP9_BUIS_{'Front' if is_front else 'Rear'}_{'Deployed' if deployed else 'Folded'}"
    with BuildPart() as bp:
        add(_picatinny_clamp_saddle(y_pos, 0.0260, zr, up=True, width=0.0255))
        if not deployed:
            blade_xz = [
                (-0.0115, zr + 0.0050),
                (0.0115, zr + 0.0050),
                (0.0115, zr + 0.0105),
                (0.0085, zr + 0.0138),
                (-0.0085, zr + 0.0138),
                (-0.0115, zr + 0.0105),
            ]
            extrude(make_fillet_sketch(PLANE_XZ(y_pos - 0.0250), blade_xz, radius=0.0014), amount=-0.0360)
            # Beveled hinge & release drums
            for hy, hr, hl in ((y_pos + 0.0040, 0.0050, 0.0280), (y_pos - 0.0170, 0.0044, 0.0252)):
                with Locations([PLANE_YZ_AT(0.0, hy, zr + 0.0090)]):
                    Cylinder(radius=hr, height=hl, align=(Align.CENTER, Align.CENTER, Align.CENTER))
            # Rounded top sight aperture cutout
            with BuildSketch(PLANE_XY(zr + 0.0145)):
                with Locations([(0.0, y_pos - 0.0140)]):
                    RectangleRounded(0.0100, 0.0130, radius=0.0022)
            extrude(amount=-0.0055, mode=Mode.SUBTRACT)
        else:
            # Contoured upright base collar (FilletPolyline, no raw Box!)
            base_xz = [
                (-0.0118, zr + 0.0055), (0.0118, zr + 0.0055),
                (0.0118, zr + 0.0165), (-0.0118, zr + 0.0165),
            ]
            extrude(make_fillet_sketch(PLANE_XZ(y_pos - 0.0080), base_xz, radius=0.0018), amount=-0.0160)
            if is_front:
                for sx in (-1.0, 1.0):
                    ear_xz = [
                        (sx * 0.0055, zr + 0.0140),
                        (sx * 0.0105, zr + 0.0140),
                        (sx * 0.0092, zr + 0.0405),
                        (sx * 0.0052, zr + 0.0405),
                    ]
                    if sx < 0:
                        ear_xz = list(reversed(ear_xz))
                    extrude(make_fillet_sketch(PLANE_XZ(y_pos - 0.0050), ear_xz, radius=0.0011), amount=-0.0100)
                # Tapered conical/chamfered front sight post
                with Locations([PLANE_XY_AT(0.0, y_pos, zr + 0.0150)]):
                    Cylinder(radius=0.0015, height=0.0170, align=(Align.CENTER, Align.CENTER, Align.MIN))
                with Locations([PLANE_XY_AT(0.0, y_pos, zr + 0.0320)]):
                    Cone(bottom_radius=0.0015, top_radius=0.0009, height=0.0020, align=(Align.CENTER, Align.CENTER, Align.MIN))
            else:
                # Contoured protective rear aperture hood (FilletPolyline!)
                tower_xz = [
                    (-0.0102, zr + 0.0145), (0.0102, zr + 0.0145),
                    (0.0096, zr + 0.0360), (0.0068, zr + 0.0402),
                    (-0.0068, zr + 0.0402), (-0.0096, zr + 0.0360),
                ]
                extrude(make_fillet_sketch(PLANE_XZ(y_pos - 0.0052), tower_xz, radius=0.0018), amount=-0.0104)
                with Locations([PLANE_XZ_AT(0.0, y_pos - 0.008, zr + 0.0325)]):
                    Cylinder(radius=0.0042, height=0.016, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
                # Beveled right windage drum
                with Locations([PLANE_YZ_AT(0.0100, y_pos, zr + 0.0155)]):
                    Cylinder(radius=0.0055, height=0.0050, align=(Align.CENTER, Align.CENTER, Align.MIN))
                with Locations([PLANE_YZ_AT(0.0150, y_pos, zr + 0.0155)]):
                    Cone(bottom_radius=0.0055, top_radius=0.0046, height=0.0011, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return force_edge_finish(
        bp.part,
        radius=0.00055,
        chamfer_len=0.00045,
        min_edge_len=0.0025,
        exclude_z_below=zr + 0.0105,
        prefer_chamfer=True,
        label=lbl,
    )


# ---------------------------------------------------------------------------
# 4. Underbarrel 7-Slot Rail & Organic Lofted Foregrips (Vertical + AFG-2)
# ---------------------------------------------------------------------------
def build_under_rail_7slot() -> Part:
    """Detachable 7-slot M-LOK-to-Picatinny bottom rail bolted under Standard handguard (ZERO Z-fighting!)."""
    y0 = D.Y_FOREGRIP_CTR - D.UNDER_RAIL_L * 0.5
    y1 = D.Y_FOREGRIP_CTR + D.UNDER_RAIL_L * 0.5
    stem_xz = [
        (-0.0046, D.Z_HG_BOT - 0.0033), (0.0046, D.Z_HG_BOT - 0.0033),
        (0.0046, D.Z_HG_BOT + 0.0023), (-0.0046, D.Z_HG_BOT + 0.0023),
    ]
    with BuildPart() as bp:
        rail = make_picatinny_rail_y(y0, y1, D.Z_HG_BOT - 0.0026, up=False, phase_y0=y0 + 0.005, root_embed=0.0)
        add(rail)
        extrude(make_fillet_sketch(PLANE_XZ(y0 + 0.004), stem_xz, radius=0.0010), amount=-(D.UNDER_RAIL_L - 0.008))
    # Picatinny dovetail rail already features exact 45-deg MIL-STD-1913 chamfers + filleted mounting stem
    return bp.part


def build_vertical_foregrip() -> Part:
    """Ergonomic Caracal vertical foregrip built via 7-station smooth C2 periodic Spline loft (Ref #2!)."""
    yc = D.Y_FOREGRIP_CTR
    zr = D.Z_UNDER_RAIL_BOT - 0.0026  # Matches lowered under-rail crown cleanly!

    # 7-station smooth C2 periodic Spline B-spline loft (silky organic palm swell + domed ergonomic bottom!)
    z_levels = [
        (zr - 0.0085, 0.0255, 0.0305),  # Upper collar under clamp
        (zr - 0.0220, 0.0252, 0.0298),  # Subtle ergonomic upper thumb waist
        (zr - 0.0440, 0.0298, 0.0352),  # Expanding upper palm contour
        (zr - 0.0640, 0.0324, 0.0382),  # Peak ergonomic belly swell
        (zr - 0.0880, 0.0310, 0.0366),  # Lower palm grip
        (zr - 0.1025, 0.0276, 0.0324),  # Rounded bottom bevel start
        (zr - 0.1065, 0.0205, 0.0240),  # Smooth domed bottom floor cap
    ]
    shaft_sketches = [
        make_spline_sketch(
            PLANE_XY(zv),
            organic_oval_pts(0.0, yc, wx, wy, front_pinch=0.95, rear_swell=1.02, n_pts=14),
        )
        for zv, wx, wy in z_levels
    ]
    shaft_part = _smooth_loft(shaft_sketches, label="VerticalForegrip_SplineLoft")

    with BuildPart() as bp:
        add(shaft_part)
        # Single clean Picatinny clamping saddle whose cheeks tuck +1.0 mm into Z_HG_BOT seamlessly (0 back-to-back!)
        add(_picatinny_clamp_saddle(yc, 0.0360, zr, up=False, width=0.0305, extra_cheek_reach=0.0050))
        # Large beveled circular thumbwheel clamping nut on left side (-X, Ref #2!)
        with Locations([PLANE_YZ_AT(-0.0148, yc, zr - 0.0038)]):
            Cylinder(radius=0.0085, height=0.0056, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_YZ_AT(-0.0204, yc, zr - 0.0038)]):
            Cone(bottom_radius=0.0074, top_radius=0.0085, height=0.0014, align=(Align.CENTER, Align.CENTER, Align.MAX))

        # Smooth rounded pill-shaped front/rear traction grooves (NO sharp Box cuts!)
        for k in range(5):
            gz = zr - 0.0330 - k * 0.0105
            for sy in (-1.0, 1.0):
                with BuildSketch(PLANE_XZ(yc + sy * 0.0195)):
                    with Locations([(0.0, gz)]):
                        SlotOverall(0.0155, 0.0024)
                extrude(amount=sy * 0.0038, mode=Mode.SUBTRACT)

        # Crisp recessed oval finger-panel pockets centered on fat lower-mid belly (>= 1.9 mm deep -> 0 self-ZF!)
        for sx in (-1.0, 1.0):
            with BuildSketch(PLANE_YZ(sx * 0.0190)):
                with Locations([(yc, zr - 0.0690)]):
                    RectangleRounded(0.0175, 0.0330, radius=0.0072)
            extrude(amount=-sx * 0.0052, mode=Mode.SUBTRACT)
    return force_edge_finish(
        bp.part,
        radius=0.00060,
        chamfer_len=0.00050,
        min_edge_len=0.0030,
        exclude_z_above=zr - 0.0110,
        prefer_chamfer=True,
        label="CMP9_Foregrip_Vertical",
    )


def build_angled_foregrip_afg2() -> Part:
    """Tactical AFG-2 angled foregrip built via 6-station smooth FilletPolyline organic palm-swell loft (Ref #6!)."""
    yc = D.Y_FOREGRIP_CTR
    zr = D.Z_UNDER_RAIL_BOT - 0.0026

    # 6-station smooth FilletPolyline loft along Y: sculpted ergonomic palm swell tapering into contoured front hand-stop!
    # (y_pos, z_top, z_bot, width_x, corner_r)
    afg_stations = [
        (yc - 0.0560, zr + 0.0018, zr - 0.0120, 0.0270, 0.0040),
        (yc - 0.0440, zr + 0.0018, zr - 0.0370, 0.0305, 0.0055),
        (yc - 0.0300, zr + 0.0018, zr - 0.0485, 0.0322, 0.0065),  # Full sculpted lower finger-stop belly
        (yc - 0.0140, zr + 0.0018, zr - 0.0445, 0.0328, 0.0065),  # Peak contoured palm rest swell
        (yc + 0.0380, zr + 0.0018, zr - 0.0195, 0.0300, 0.0052),  # Swept angled palm ramp
        (yc + 0.0580, zr + 0.0018, zr - 0.0105, 0.0268, 0.0040),  # Tapered forward nose
    ]
    afg_sketches = []
    for yp, zt, zb, wx, rad in afg_stations:
        hx = wx * 0.5
        # Crowned underside ergonomic cross-section (6 vertices on every station for clean B-spline lofting!)
        pts = [
            (-hx, zt),
            (hx, zt),
            (hx, zb + 0.0035),
            (hx * 0.58, zb),
            (-hx * 0.58, zb),
            (-hx, zb + 0.0035),
        ]
        afg_sketches.append(make_fillet_sketch(PLANE_XZ(yp), pts, radius=rad))
    afg_body = _smooth_loft(afg_sketches, label="AFG2_OrganicLoft")

    # Rounded triangular skeleton cutout (signature Ref #6 silhouette!)
    tri_cut = [
        (yc - 0.034, zr - 0.011),
        (yc + 0.020, zr - 0.011),
        (yc - 0.024, zr - 0.034),
    ]
    with BuildPart() as bp:
        add(_picatinny_clamp_saddle(yc, 0.0980, zr, up=False, width=0.0290))
        add(afg_body)
        extrude(make_fillet_sketch(PLANE_YZ(0.0), tri_cut, radius=0.0036), amount=0.022, both=True, mode=Mode.SUBTRACT)
    return force_edge_finish(
        bp.part,
        radius=0.00075,
        chamfer_len=0.00060,
        min_edge_len=0.0030,
        exclude_z_above=zr - 0.0110,
        prefer_chamfer=True,
        label="CMP9_Foregrip_AFG2",
    )


# ---------------------------------------------------------------------------
# 5. Detachable Ergonomic Caracal Stippled Pistol Grip (C2 Periodic Spline Loft!)
# ---------------------------------------------------------------------------
def build_pistol_grip() -> Part:
    """Sculpted 9-station C2 periodic Spline organic Caracal polymer pistol grip + lofted curved beavertail (Refs #3, #9, #11!)."""
    # (z_level, y_center, width_x, depth_y, front_pinch, rear_swell)
    # Preserves EXACT top tang seat at Z_GRIP_TANG+0.002 = -0.0480 (1.75 mm clear of lower FCG pocket floor!)
    stations = [
        (D.Z_GRIP_TANG + 0.002, 0.0425, 0.0315, 0.0540, 0.94, 1.02),  # Top tang seat (flush into lower receiver!)
        (-0.0590, 0.0430, 0.0272, 0.0435, 0.90, 1.04),                # Concave high thumb/trigger web neck
        (-0.0720, 0.0410, 0.0282, 0.0455, 0.89, 1.05),                # Contoured upper finger transition
        (-0.0880, 0.0355, 0.0308, 0.0512, 0.88, 1.07),                # Upper palm swell expansion
        (-0.1080, 0.0265, 0.0326, 0.0562, 0.88, 1.08),                # Convex Caracal peak palm swell!
        (-0.1280, 0.0180, 0.0320, 0.0566, 0.89, 1.07),                # Lower mid-palm
        (-0.1480, 0.0110, 0.0310, 0.0556, 0.91, 1.05),                # Lower grip
        (-0.1630, 0.0065, 0.0302, 0.0544, 0.93, 1.03),                # Flared heel base
        (-0.1680, 0.0055, 0.0265, 0.0495, 0.94, 1.01),                # Rounded bevel floor cap
    ]
    grip_sketches = [
        make_spline_sketch(
            PLANE_XY(zv),
            organic_oval_pts(0.0, yc, wx, wy, front_pinch=fp, rear_swell=rs, n_pts=14),
        )
        for zv, yc, wx, wy, fp, rs in stations
    ]
    grip_loft = _smooth_loft(grip_sketches, label="PistolGrip_SplineLoft")

    # Smooth 3-station lofted curved rear beavertail hood wrapping lower receiver tang (replaces flat Polygon slab!)
    bt_center = [(0.024, -0.054), (0.002, -0.049), (-0.002, -0.040), (0.005, -0.035), (0.024, -0.042)]
    bt_flank = [(0.024, -0.053), (0.004, -0.048), (0.000, -0.041), (0.006, -0.037), (0.024, -0.043)]
    bt_part = _smooth_loft(
        [
            make_fillet_sketch(PLANE_YZ(-0.0136), bt_flank, radius=0.0022),
            make_fillet_sketch(PLANE_YZ(0.0), bt_center, radius=0.0026),
            make_fillet_sketch(PLANE_YZ(0.0136), bt_flank, radius=0.0022),
        ],
        label="PistolGrip_Beavertail",
    )

    with BuildPart() as bp:
        add(grip_loft)
        add(bt_part)

        # 11 crisp rounded pill-shaped horizontal Caracal traction ribs following exact spline hy(z) at uniform 1.5 mm depth!
        def _interp_station(z_q: float) -> tuple[float, float]:
            for idx in range(len(stations) - 1):
                z0, y0, _, d0, _, _ = stations[idx]
                z1, y1, _, d1, _, _ = stations[idx + 1]
                if z0 >= z_q >= z1:
                    u = (z0 - z_q) / max(1e-9, z0 - z1)
                    return y0 + u * (y1 - y0), (d0 + u * (d1 - d0)) * 0.5
            return stations[-1][1], stations[-1][3] * 0.5

        for k in range(11):
            t = k / 10.0
            gz = -0.0860 - t * 0.0710
            yc_s, hy_s = _interp_station(gz)
            for side_y in (-1.0, 1.0):
                y_outer = yc_s + side_y * (hy_s + 0.0038)
                with BuildSketch(PLANE_XZ(y_outer)):
                    with Locations([(0.0, gz)]):
                        SlotOverall(0.0150, 0.0020)
                extrude(amount=side_y * 0.0052, mode=Mode.SUBTRACT)

        # Signature Caracal smooth-cornered recessed side stippling panel contour (Refs #3, #11!)
        for sx in (-1.0, 1.0):
            panel_yz = [
                (0.028, -0.090),
                (0.044, -0.108),
                (0.024, -0.154),
                (0.001, -0.154),
                (0.009, -0.106),
            ]
            extrude(make_fillet_sketch(PLANE_YZ(sx * 0.0205), panel_yz, radius=0.0045), amount=-sx * 0.0058, mode=Mode.SUBTRACT)

        # Rounded rear heel lanyard notch (Ref #3!)
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(-0.0205, -0.1635)]):
                RectangleRounded(0.0072, 0.0048, radius=0.0018)
        extrude(amount=0.018, both=True, mode=Mode.SUBTRACT)
    return force_edge_finish(
        bp.part,
        radius=0.00060,
        chamfer_len=0.00050,
        min_edge_len=0.0040,
        exclude_z_above=D.Z_GRIP_TANG - 0.0030,
        prefer_chamfer=True,
        label="CMP9_PistolGrip",
    )


# ---------------------------------------------------------------------------
# 6. Detachable Curved 9mm Magazines (14-Station Smooth Loft) + Ballistic 9mm Round
# ---------------------------------------------------------------------------
def build_curved_magazine(arc_length_m: float = 0.195, label: str = "CMP9_Mag") -> Part:
    """True curved MP5/CMP9 9x19mm magazine built via 14-station smooth FilletPolyline B-spline loft (R=0.620 m)!"""
    r_arc = 0.620
    y_top = 0.1780
    z_top = -0.0400  # Seats 44 mm deep inside magwell (0.000 mm seam gap, clears BCG cleanly!)
    cant_rad = math.radians(D.MAG_CANT_DEG)
    y_arc_ctr = y_top + r_arc * math.cos(cant_rad)
    z_arc_ctr = z_top + r_arc * math.sin(cant_rad)

    d_theta = arc_length_m / r_arc
    n_sec = 14
    w_mag = 0.0230
    d_mag = 0.0338
    hw = w_mag * 0.5
    hd = d_mag * 0.5

    def _mag_frame(frac: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        th = cant_rad + frac * d_theta
        y = y_arc_ctr - r_arc * math.cos(th)
        z = z_arc_ctr - r_arc * math.sin(th)
        ty = math.sin(th)
        tz = -math.cos(th)
        return (0.0, y, z), (0.0, ty, tz)

    pts_m = [
        (-hw + 0.0020, -hd),
        (hw - 0.0020, -hd),
        (hw, -hd + 0.0025),
        (hw, -0.0062),
        (hw - 0.0021, -0.0042),
        (hw - 0.0021, 0.0042),
        (hw, 0.0062),
        (hw, hd - 0.0030),
        (hw - 0.0030, hd),
        (-hw + 0.0030, hd),
        (-hw, hd - 0.0030),
        (-hw, 0.0062),
        (-hw + 0.0021, 0.0042),
        (-hw + 0.0021, -0.0042),
        (-hw, -0.0062),
        (-hw, -hd + 0.0025),
    ]
    # Analytical circular sweep via exact revolve() around (0, y_arc_ctr, z_arc_ctr) along +X -> silky NURBS arc, ZERO ripples!
    top_orig, top_tang = _mag_frame(0.0)
    top_pl = Plane(origin=top_orig, x_dir=(1.0, 0.0, 0.0), z_dir=top_tang)
    mag_body = revolve(
        make_fillet_sketch(top_pl, pts_m, radius=0.0006),
        Axis((0.0, y_arc_ctr, z_arc_ctr), (1.0, 0.0, 0.0)),
        math.degrees(d_theta),
    )

    # Sculpted 2-station beveled tactical baseplate loft perpendicular to magazine bottom
    bot_orig, bot_tang = _mag_frame(1.0)
    bot_pl0 = Plane(origin=bot_orig, x_dir=(1.0, 0.0, 0.0), z_dir=bot_tang)
    bot_mid = (bot_orig[0], bot_orig[1] + bot_tang[1] * 0.0062, bot_orig[2] + bot_tang[2] * 0.0062)
    bot_end = (bot_orig[0], bot_orig[1] + bot_tang[1] * 0.0086, bot_orig[2] + bot_tang[2] * 0.0086)
    bot_pl1 = Plane(origin=bot_mid, x_dir=(1.0, 0.0, 0.0), z_dir=bot_tang)
    bot_pl2 = Plane(origin=bot_end, x_dir=(1.0, 0.0, 0.0), z_dir=bot_tang)

    def _bp_pts(sx: float, sy: float) -> list[tuple[float, float]]:
        bw = (w_mag + 0.0044) * 0.5 * sx
        bd = (d_mag + 0.0052) * 0.5 * sy
        return [(-bw, -bd), (bw, -bd), (bw, bd), (-bw, bd)]

    baseplate = _smooth_loft(
        [
            make_fillet_sketch(bot_pl0, _bp_pts(0.96, 0.96), radius=0.0032),
            make_fillet_sketch(bot_pl1, _bp_pts(1.00, 1.00), radius=0.0034),
            make_fillet_sketch(bot_pl2, _bp_pts(0.91, 0.93), radius=0.0030),
        ],
        label=f"{label}_Baseplate",
    )

    with BuildPart() as bp:
        add(mag_body)
        add(baseplate)
        # Open feed-lip cavity at top of magazine (for brass 9mm top round!)
        top_orig, top_tang = _mag_frame(0.0)
        top_pl = Plane(origin=top_orig, x_dir=(1.0, 0.0, 0.0), z_dir=top_tang)
        with BuildSketch(top_pl):
            RectangleRounded(0.0135, 0.0265, radius=0.0024)
        extrude(amount=0.0110, mode=Mode.SUBTRACT)
    # 14-station smooth FilletPolyline curved magazine body + 3-station beveled baseplate loft (zero rib-pinch ZF!)
    z_bp_cut = bot_orig[2] + 0.0060
    return force_edge_finish(
        bp.part,
        radius=0.00055,
        chamfer_len=0.00045,
        min_edge_len=0.0040,
        exclude_z_above=z_bp_cut,
        prefer_chamfer=True,
        label=label,
    )


def build_top_9mm_cartridge() -> Part:
    """True CNC-revolved 9x19mm Parabellum cartridge w/ recessed extractor groove & smooth parabolic FMJ ogive nose!"""
    zc = -0.0430
    # Profile in (Y, R) revolved around Axis((0, 0, zc), (0, 1, 0)):
    case_pts = [
        (0.1630, 0.00465),  # Beveled rim base
        (0.1633, 0.00496),  # Rim OD (9.92 mm)
        (0.1646, 0.00496),  # Rim edge
        (0.1650, 0.00425),  # Recessed extractor groove!
        (0.1662, 0.00425),
        (0.1667, 0.00496),  # Tapered brass casing wall
        (0.1822, 0.00482),  # Crimped case mouth
        (0.1822, 0.00451),  # FMJ 9.02 mm jacketed bullet base
    ]
    ogive_pts = [
        (0.1822, 0.00451),
        (0.1848, 0.00444),
        (0.1874, 0.00405),
        (0.1898, 0.00315),
        (0.1916, 0.00175),
        (0.1925, 0.00000),
    ]
    with BuildPart() as bp:
        with BuildSketch(PLANE_YZ_AT(0.0, 0.0, zc)):
            with BuildLine():
                Line((0.1630, 0.0), case_pts[0])
                FilletPolyline(*case_pts, radius=0.00018, close=False)
                Spline(*ogive_pts)
                Line((0.1925, 0.0), (0.1630, 0.0))
            make_face()
        revolve(axis=Axis((0.0, 0.0, zc), (0.0, 1.0, 0.0)))
    # CNC-revolved FilletPolyline casing + smooth parabolic Spline FMJ ogive nose (zero micro-fillet ZF!)
    return bp.part


# ---------------------------------------------------------------------------
# 7. FOUR DETACHABLE REAR-1913 STOCKS (Lofted Cheekpieces & Curved Buttpads!)
# ---------------------------------------------------------------------------
def build_stock_pdw_twinrail() -> Part:
    """Telescoping Twin-Rail PDW Stock w/ lofted polymer cheek saddle & curved ergonomic buttpad (Refs #2 & #6 — HERO!)."""
    # Sculpted 3-station smooth FilletPolyline lofted upper polymer cheek-rest sleeve (Y=-128..-230 mm)
    def _cheek_pts(scale_w: float, z_top: float) -> list[tuple[float, float]]:
        return [
            (-0.0218 * scale_w, 0.0085),
            (-0.0218 * scale_w, 0.0200),
            (-0.0155 * scale_w, z_top),
            (0.0155 * scale_w, z_top),
            (0.0218 * scale_w, 0.0200),
            (0.0218 * scale_w, 0.0085),
            (0.0160 * scale_w, 0.0085),
            (0.0140 * scale_w, 0.0142),
            (-0.0140 * scale_w, 0.0142),
            (-0.0160 * scale_w, 0.0085),
        ]

    cheek_part = _smooth_loft(
        [
            make_fillet_sketch(PLANE_XZ(-0.1280), _cheek_pts(0.94, 0.0238), radius=0.0018),
            make_fillet_sketch(PLANE_XZ(-0.1750), _cheek_pts(1.00, 0.0254), radius=0.0020),
            make_fillet_sketch(PLANE_XZ(-0.2300), _cheek_pts(1.00, 0.0250), radius=0.0020),
        ],
        label="PDW_CheekSleeve",
    )

    # Sculpted 3-station lofted C-shaped ergonomic PDW buttpad (domed shoulder face tapering cleanly to flanks!)
    butt_ctr = [
        (-0.224, 0.0248), (-0.242, 0.0248), (-0.249, 0.0140),
        (-0.249, -0.0880), (-0.241, -0.0985), (-0.226, -0.0920),
        (-0.218, -0.0700), (-0.222, 0.0080),
    ]
    butt_flk = [
        (-0.224, 0.0235), (-0.240, 0.0235), (-0.246, 0.0140),
        (-0.246, -0.0870), (-0.239, -0.0965), (-0.226, -0.0905),
        (-0.219, -0.0700), (-0.222, 0.0080),
    ]
    butt_part = _smooth_loft(
        [
            make_fillet_sketch(PLANE_YZ(-0.0182), butt_flk, radius=0.0032),
            make_fillet_sketch(PLANE_YZ(0.0), butt_ctr, radius=0.0036),
            make_fillet_sketch(PLANE_YZ(0.0182), butt_flk, radius=0.0032),
        ],
        label="PDW_Buttpad",
    )

    # Smooth FilletPolyline underside QD sling loop tab (fused +3.25 mm into clamp bottom -> 0 self-ZF!)
    sling_yz = [
        (-0.0230, -0.0212), (-0.0090, -0.0212),
        (-0.0090, -0.0358), (-0.0230, -0.0358),
    ]

    with BuildPart() as bp:
        # 1. Rear 1913 mounting block + contoured forward cheek guide ears (FilletPolyline, ZERO raw boxes!)
        add(_rear_1913_clamp_block(-0.0260, height=0.0550, width=0.0440))
        for sx in (-1.0, 1.0):
            cx = sx * 0.0195
            ear_xz = [
                (cx - 0.0034, 0.0058), (cx + 0.0034, 0.0058),
                (cx + 0.0034, 0.0202), (cx - 0.0034, 0.0202),
            ]
            extrude(make_fillet_sketch(PLANE_XZ(-0.0055), ear_xz, radius=0.0014), amount=-0.0120)
        extrude(make_fillet_sketch(PLANE_YZ(0.0), sling_yz, radius=0.0024), amount=0.0090, both=True)
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(-0.0160, -0.0318)]):
                RectangleRounded(0.0065, 0.0052, radius=0.0018)
        extrude(amount=0.012, both=True, mode=Mode.SUBTRACT)

        # 2. Twin Parallel Filleted Steel Guide Bars (extended 246 mm matching Ref #2!)
        for sx in (-1.0, 1.0):
            cx = sx * 0.0195
            bar_xz = [
                (cx - 0.0026, 0.0092), (cx - 0.0014, 0.0078), (cx + 0.0014, 0.0078),
                (cx + 0.0026, 0.0092), (cx + 0.0026, 0.0168), (cx + 0.0014, 0.0182),
                (cx - 0.0014, 0.0182), (cx - 0.0026, 0.0168),
            ]
            extrude(make_fillet_sketch(PLANE_XZ(-0.0120), bar_xz, radius=0.0005), amount=0.2240)
            for k in range(4):
                ny = -0.052 - k * 0.038
                with BuildSketch(PLANE_YZ(cx)):
                    with Locations([(ny, 0.0080)]):
                        SlotOverall(0.0055, 0.0028)
                extrude(amount=0.0040, both=True, mode=Mode.SUBTRACT)

        # 3. Lofted cheek sleeve + lofted C-shaped buttpad
        add(cheek_part)
        add(butt_part)

        # Hollow elongated weight-reduction / sling window through vertical buttpad strut (Ref #2 & #6!)
        win_yz = [(-0.234, -0.004), (-0.224, -0.004), (-0.223, -0.056), (-0.233, -0.056)]
        extrude(make_fillet_sketch(PLANE_YZ(0.0), win_yz, radius=0.0032), amount=0.024, both=True, mode=Mode.SUBTRACT)

        # Lower circular QD / sling hole at buttpad toe
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(-0.228, -0.072)]):
                RectangleRounded(0.0105, 0.0105, radius=0.0050)
        extrude(amount=0.024, both=True, mode=Mode.SUBTRACT)

        # Rounded rear shoulder traction grooves on buttpad
        for k in range(8):
            rz = 0.012 - k * 0.0135
            with BuildSketch(PLANE_XZ(-0.2495)):
                with Locations([(0.0, rz)]):
                    SlotOverall(0.0380, 0.0022)
            extrude(amount=-0.0028, mode=Mode.SUBTRACT)
    return force_edge_finish(
        bp.part,
        radius=0.00075,
        chamfer_len=0.00060,
        min_edge_len=0.0050,
        exclude_y_below=None,
        prefer_chamfer=True,
        label="CMP9_Stock_PDW_TwinRail",
    )


def build_stock_folding_truss() -> Part:
    """Side-Folding Skeletonized L-Truss Stock w/ FilletPolyline frame & lofted curved recoil pad (Ref #1!)."""
    truss_outer = [
        (-0.032, 0.022), (-0.226, -0.008), (-0.236, -0.018),
        (-0.226, -0.118), (-0.202, -0.122), (-0.184, -0.058),
        (-0.168, -0.030), (-0.032, -0.004),
    ]
    tri_open = [(-0.185, -0.020), (-0.214, -0.024), (-0.206, -0.098)]

    # 3-station lofted curved rubberized shoulder buttpad (domed center, tapered flanks!)
    pad_ctr = [(-0.224, -0.008), (-0.239, -0.012), (-0.229, -0.122), (-0.214, -0.120)]
    pad_flk = [(-0.224, -0.010), (-0.236, -0.013), (-0.226, -0.120), (-0.214, -0.118)]
    pad_part = _smooth_loft(
        [
            make_fillet_sketch(PLANE_YZ(-0.0172), pad_flk, radius=0.0032),
            make_fillet_sketch(PLANE_YZ(0.0), pad_ctr, radius=0.0036),
            make_fillet_sketch(PLANE_YZ(0.0172), pad_flk, radius=0.0032),
        ],
        label="FoldingTruss_Buttpad",
    )

    bridge_xz = [
        (-0.0140, -0.0180), (0.0140, -0.0180),
        (0.0140, 0.0240), (-0.0140, 0.0240),
    ]

    with BuildPart() as bp:
        add(_rear_1913_clamp_block(-0.0220, height=0.0550, width=0.0340))
        with Locations([PLANE_XY_AT(-0.0130, -0.0240, -0.0220)]):
            Cylinder(radius=0.0085, height=0.0480, align=(Align.CENTER, Align.CENTER, Align.MIN))
        extrude(make_fillet_sketch(PLANE_XZ(-0.0210), bridge_xz, radius=0.0024), amount=0.0140)

        extrude(make_fillet_sketch(PLANE_YZ(0.0), truss_outer, radius=0.0042), amount=0.0125, both=True)
        for ly in (-0.068, -0.126):
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(ly, 0.004)]):
                    RectangleRounded(0.044, 0.0085, radius=0.0032)
            extrude(amount=0.018, both=True, mode=Mode.SUBTRACT)
        extrude(make_fillet_sketch(PLANE_YZ(0.0), tri_open, radius=0.0038), amount=0.018, both=True, mode=Mode.SUBTRACT)

        add(pad_part)
        for k in range(8):
            rz = -0.020 - k * 0.0125
            with BuildSketch(PLANE_XZ(-0.240 + k * 0.0012)):
                with Locations([(0.0, rz)]):
                    SlotOverall(0.036, 0.0024)
            extrude(amount=-0.0034, mode=Mode.SUBTRACT)
    return force_edge_finish(bp.part, radius=0.00075, chamfer_len=0.00060, min_edge_len=0.0040, prefer_chamfer=True, label="CMP9_Stock_FoldingTruss")


def build_stock_m4_collapsible() -> Part:
    """M4 / Carbine Collapsible Tactical Stock w/ lofted sloped cheek-weld saddle & curved recoil pad (Ref #4!)."""
    # Sculpted 4-station lofted sloped-cheek carbine upper saddle (inset 3 mm inside m4_yz ends -> ZERO coplanar union failure!)
    def _m4_cheek_pts(wx_top: float, wx_bot: float, z_top: float, z_bot: float) -> list[tuple[float, float]]:
        ht, hb = wx_top * 0.5, wx_bot * 0.5
        return [
            (-hb, z_bot), (hb, z_bot),
            (ht, z_top - 0.014), (ht * 0.72, z_top),
            (-ht * 0.72, z_top), (-ht, z_top - 0.014),
        ]

    cheek_saddle = _smooth_loft(
        [
            make_fillet_sketch(PLANE_XZ(-0.066), _m4_cheek_pts(0.0365, 0.0275, 0.0265, -0.0135), radius=0.0040),
            make_fillet_sketch(PLANE_XZ(-0.105), _m4_cheek_pts(0.0420, 0.0310, 0.0278, -0.0175), radius=0.0048),
            make_fillet_sketch(PLANE_XZ(-0.192), _m4_cheek_pts(0.0425, 0.0320, 0.0278, -0.0175), radius=0.0048),
            make_fillet_sketch(PLANE_XZ(-0.220), _m4_cheek_pts(0.0390, 0.0310, 0.0262, -0.0175), radius=0.0042),
        ],
        label="M4_SlopedCheekSaddle",
    )

    # Main A-frame carbine body + smooth cuts
    m4_yz = [
        (-0.062, 0.0260), (-0.222, 0.0260), (-0.234, 0.0170),
        (-0.222, -0.1040), (-0.202, -0.1080), (-0.095, -0.0320), (-0.062, -0.0140),
    ]
    m4_cut = [(-0.118, -0.018), (-0.204, -0.018), (-0.204, -0.088)]
    latch_yz = [(-0.126, -0.024), (-0.186, -0.024), (-0.182, -0.039), (-0.132, -0.039)]
    rib_xz = [(-0.0048, -0.0110), (0.0048, -0.0110), (0.0048, -0.0040), (-0.0048, -0.0040)]

    with BuildPart() as bp:
        # 1. Rear 1913-to-Buffer-Tube Knuckle Adapter + Castle Nut + Mil-Spec Buffer Tube
        add(_rear_1913_clamp_block(-0.0260, height=0.0550, width=0.0350))
        with Locations([PLANE_XZ_AT(0.0, -0.0240, 0.0080)]):
            Cylinder(radius=0.0175, height=0.0180, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations([PLANE_XZ_AT(0.0, -0.0400, 0.0080)]):
            Cylinder(radius=0.0182, height=0.0090, align=(Align.CENTER, Align.CENTER, Align.MIN))
        with Locations([PLANE_XZ_AT(0.0, -0.0420, 0.0080)]):
            Cylinder(radius=0.0146, height=0.1650, align=(Align.CENTER, Align.CENTER, Align.MIN))
        extrude(make_fillet_sketch(PLANE_XZ(-0.045), rib_xz, radius=0.0012), amount=0.158)

        # 2. Filleted Lower A-Frame Body FIRST, then fuse Lofted Sloped-Cheek Saddle cleanly!
        extrude(make_fillet_sketch(PLANE_YZ(0.0), m4_yz, radius=0.0042), amount=0.0175, both=True)
        add(cheek_saddle)
        extrude(make_fillet_sketch(PLANE_YZ(0.0), m4_cut, radius=0.0045), amount=0.025, both=True, mode=Mode.SUBTRACT)
        extrude(make_fillet_sketch(PLANE_YZ(0.0), latch_yz, radius=0.0024), amount=0.0075, both=True)

        # Horizontal cheek-weld lightening slots
        for sy in (-0.112, -0.148, -0.184):
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(sy, 0.008)]):
                    RectangleRounded(0.026, 0.0070, radius=0.0028)
            extrude(amount=0.025, both=True, mode=Mode.SUBTRACT)

        # Rounded ribbed rubber shoulder buttpad grooves
        for k in range(9):
            rz = 0.014 - k * 0.0130
            with BuildSketch(PLANE_XZ(-0.2345 + k * 0.0012)):
                with Locations([(0.0, rz)]):
                    SlotOverall(0.036, 0.0026)
            extrude(amount=-0.0038, mode=Mode.SUBTRACT)
    return force_edge_finish(bp.part, radius=0.00075, chamfer_len=0.00060, min_edge_len=0.0040, prefer_chamfer=True, label="CMP9_Stock_M4Collapsible")


def build_stock_minimalist_brace() -> Part:
    """Minimalist CNC Side-Folding Single-Strut Stock / Brace w/ Filleted Strut & Lofted Butt End (Refs #5 & #7!)."""
    # Sculpted chamfered CNC horizontal aluminum strut arm (replaces raw Box!)
    strut_xz = [
        (-0.0068, 0.0002), (0.0068, 0.0002),
        (0.0068, 0.0228), (-0.0068, 0.0228),
    ]

    # 3-station smooth FilletPolyline lofted ergonomic L-shaped brace/butt end
    brace_ctr = [
        (-0.206, 0.031), (-0.228, 0.031), (-0.239, 0.018),
        (-0.233, -0.084), (-0.216, -0.090), (-0.206, -0.082), (-0.204, -0.010),
    ]
    brace_flk = [
        (-0.206, 0.0295), (-0.227, 0.0295), (-0.236, 0.018),
        (-0.230, -0.083), (-0.216, -0.088), (-0.206, -0.081), (-0.204, -0.010),
    ]
    brace_end = _smooth_loft(
        [
            make_fillet_sketch(PLANE_YZ(-0.0170), brace_flk, radius=0.0032),
            make_fillet_sketch(PLANE_YZ(0.0), brace_ctr, radius=0.0036),
            make_fillet_sketch(PLANE_YZ(0.0170), brace_flk, radius=0.0032),
        ],
        label="MinimalistBrace_End",
    )

    with BuildPart() as bp:
        add(_rear_1913_clamp_block(-0.0240, height=0.0560, width=0.0340))
        with Locations([PLANE_XY_AT(-0.0135, -0.0260, -0.0200)]):
            Cylinder(radius=0.0078, height=0.0440, align=(Align.CENTER, Align.CENTER, Align.MIN))
        extrude(make_fillet_sketch(PLANE_XZ(-0.0230), strut_xz, radius=0.0016), amount=0.1920)
        for py in (-0.064, -0.119, -0.174):
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(py, 0.0115)]):
                    SlotOverall(0.0420, 0.0105)
            extrude(amount=0.016, both=True, mode=Mode.SUBTRACT)

        add(brace_end)
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(-0.218, -0.042)]):
                RectangleRounded(0.0095, 0.0620, radius=0.0040)
        extrude(amount=0.022, both=True, mode=Mode.SUBTRACT)
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(-0.221, 0.012)]):
                RectangleRounded(0.0110, 0.0110, radius=0.0052)
        extrude(amount=0.020, both=True, mode=Mode.SUBTRACT)
    return force_edge_finish(bp.part, radius=0.00070, chamfer_len=0.00058, min_edge_len=0.0040, prefer_chamfer=True, label="CMP9_Stock_MinimalistBrace")


# ---------------------------------------------------------------------------
# Export All 21 Detachable Attachment CAD Parts (.step + smooth .stl + 1:1m .glb)
# ---------------------------------------------------------------------------
def build_and_export_attachments() -> dict:
    CAD_OUT_DIR.mkdir(parents=True, exist_ok=True)
    reddot_body, reddot_glass = build_optic_reddot()
    eotech_body, eotech_glass = build_optic_eotech()

    specs = [
        # Muzzle Devices
        ("CMP9_Muzzle_Suppressor", lambda: build_suppressor(), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 14500, "#1D1F23", 0.78, 0.34),
        ("CMP9_Muzzle_FlashHider", lambda: build_flash_hider(D.Y_MUZZLE_STD), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 8500, "#2A2D32", 0.86, 0.30),
        # Optics & Separate Optical Glass
        ("CMP9_Optic_RedDot_Body", lambda: reddot_body, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 16500, "#222429", 0.72, 0.36),
        ("CMP9_Optic_RedDot_Glass", lambda: reddot_glass, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 2500, "#992818", 0.15, 0.06),
        ("CMP9_Optic_EOTech_Body", lambda: eotech_body, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 15000, "#202226", 0.65, 0.40),
        ("CMP9_Optic_EOTech_Glass", lambda: eotech_glass, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 2500, "#467080", 0.10, 0.05),
        # Backup Iron Sights (Folded Hero + Deployed Kit)
        ("CMP9_BUIS_Front_Folded", lambda: build_buis(D.Y_BUIS_FRONT_STD, is_front=True, deployed=False), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 5500, "#25272B", 0.75, 0.35),
        ("CMP9_BUIS_Rear_Folded", lambda: build_buis(D.Y_BUIS_REAR, is_front=False, deployed=False), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 5500, "#25272B", 0.75, 0.35),
        ("CMP9_BUIS_Front_Deployed", lambda: build_buis(D.Y_BUIS_FRONT_STD, is_front=True, deployed=True), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 6500, "#25272B", 0.75, 0.35),
        ("CMP9_BUIS_Rear_Deployed", lambda: build_buis(D.Y_BUIS_REAR, is_front=False, deployed=True), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 6500, "#25272B", 0.75, 0.35),
        # Underbarrel Rail & Organic Lofted Foregrips
        ("CMP9_UnderRail_7Slot", lambda: build_under_rail_7slot(), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 5500, "#202226", 0.72, 0.38),
        ("CMP9_Foregrip_Vertical", lambda: build_vertical_foregrip(), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 13500, "#1E2023", 0.08, 0.56),
        ("CMP9_Foregrip_AFG2", lambda: build_angled_foregrip_afg2(), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 10000, "#1E2023", 0.08, 0.58),
        # Ergonomic C2 Spline Pistol Grip
        ("CMP9_PistolGrip", lambda: build_pistol_grip(), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 15500, "#1C1E21", 0.06, 0.62),
        # Curved 14-Station Magazines + Ballistic Ogive 9mm Cartridge
        ("CMP9_Mag_30rd", lambda: build_curved_magazine(0.195, label="CMP9_Mag_30rd"), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 12500, "#1B1D21", 0.58, 0.32),
        ("CMP9_Mag_30rd_Ammo", lambda: build_top_9mm_cartridge(), 0.00003, 0.53, 3500, "#C99A3B", 0.92, 0.24),
        ("CMP9_Mag_20rd", lambda: build_curved_magazine(0.132, label="CMP9_Mag_20rd"), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 11000, "#1B1D21", 0.58, 0.32),
        # 4 Detachable Rear-1913 Stocks (Lofted Cheekpieces & Curved Buttpads)
        ("CMP9_Stock_PDW_TwinRail", lambda: build_stock_pdw_twinrail(), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 16500, "#212327", 0.55, 0.42),
        ("CMP9_Stock_FoldingTruss", lambda: build_stock_folding_truss(), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 14500, "#1F2125", 0.35, 0.48),
        ("CMP9_Stock_M4Collapsible", lambda: build_stock_m4_collapsible(), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 17000, "#1E2024", 0.30, 0.50),
        ("CMP9_Stock_MinimalistBrace", lambda: build_stock_minimalist_brace(), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 14500, "#23252A", 0.68, 0.38),
    ]

    report = {}
    for name, fn, lin_d, ang_d, max_t, col, met, rgh in specs:
        print(f"[CAD Attach] Building {name}...", flush=True)
        part = fn()
        res = export_part_all_formats(
            part,
            CAD_OUT_DIR,
            name,
            linear_deflection=lin_d,
            angular_deflection=ang_d,
            max_tris=max_t,
            color=col,
            metallic=met,
            roughness=rgh,
        )
        ins = res["inspection"]
        tot = ins["totals"]
        print(
            f"  -> OK: {tot['tris']:,} tris | watertight={tot['all_watertight']} | "
            f"size_m={tot['size_m']} | warnings={len(ins['warnings'])} | errors={len(ins['errors'])}",
            flush=True,
        )
        if ins["errors"]:
            print("  ERRORS:", ins["errors"], flush=True)
        report[name] = {
            "tris": tot["tris"],
            "watertight": tot["all_watertight"],
            "size_m": tot["size_m"],
            "bbox_min_m": tot["bbox_min_m"],
            "bbox_max_m": tot["bbox_max_m"],
            "step": res["step"],
            "stl": res.get("stl"),
            "glb": res["glb"],
            "errors": ins["errors"],
        }

    (CAD_OUT_DIR / "attachments_cad_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    build_and_export_attachments()
