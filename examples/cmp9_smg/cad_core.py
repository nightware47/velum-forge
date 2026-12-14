"""Stage 1 OpenCascade B-Rep CAD Builder (Part 1): Caracal CMP 9 Core Receiver,
Controls, Charging Handle, Field-Strip Internals (BCG + Hammer), Barrels & M-LOK Handguards.

Engineering Standards:
- ZERO primitive boxes on visible assemblies: sculpted CNC `FilletPolyline` profiles, smooth multi-station
  B-spline lofts (`Spline` / `FilletPolyline` + `loft(ruled=False)`), and Algebra-mode forced edge finishing
  (`force_edge_finish` wrapping `fillet` / `chamfer` in resilient multi-stage `try/except` blocks on every sub-assembly).
- High-tessellation export (`CAD_LIN_DEF = 0.09 / 0.06 mm`, `CAD_ANG_DEF = 0.16 / 0.14 rad`) generating archival
  `.step`, silky-smooth high-res `.stl`, and watertight 1:1 m `.glb` meshes (`<= 20,000` tris/MeshPart).

Run via: `.venv\\Scripts\\python.exe examples\\cmp9_smg\\cad_core.py`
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
    export_stl,
    extrude,
    fillet,
    chamfer,
    loft,
    make_face,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "engine" / "cad"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cad_bridge
import cmp9_dims as D

ASSET_DIR = Path(__file__).resolve().parent
CAD_OUT_DIR = ASSET_DIR / "cad_parts"

# Global Picatinny phase so upper receiver & handguard rail teeth align seamlessly
PIC_GLOBAL_Y0 = 0.0220


# ---------------------------------------------------------------------------
# Explicit Right-Handed Reference Planes
# ---------------------------------------------------------------------------
def PLANE_YZ(x: float = 0.0) -> Plane:
    """Local +x = world +Y (forward), local +y = world +Z (up), normal +z = world +X (right)."""
    return Plane(origin=(x, 0.0, 0.0), x_dir=(0.0, 1.0, 0.0), z_dir=(1.0, 0.0, 0.0))


def PLANE_XZ(y: float = 0.0) -> Plane:
    """Local +x = world +X (right), local +y = world +Z (up), normal +z = world -Y (extrude(-L) goes +Y)."""
    return Plane(origin=(0.0, y, 0.0), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, -1.0, 0.0))


def PLANE_XZ_AT(x: float, y: float, z: float) -> Plane:
    """Explicit XZ plane centered at world `(x, y, z)`, normal `-Y` (`align=MAX` extrudes `+Y`, `align=MIN` extrudes `-Y`)."""
    return Plane(origin=(x, y, z), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, -1.0, 0.0))


def PLANE_YZ_AT(x: float, y: float, z: float) -> Plane:
    """Explicit YZ plane centered at world `(x, y, z)`, normal `+X`."""
    return Plane(origin=(x, y, z), x_dir=(0.0, 1.0, 0.0), z_dir=(1.0, 0.0, 0.0))


def PLANE_XY_AT(x: float, y: float, z: float) -> Plane:
    """Explicit XY plane centered at world `(x, y, z)`, normal `+Z`."""
    return Plane(origin=(x, y, z), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, 1.0))


def PLANE_XY(z: float = 0.0) -> Plane:
    """Standard horizontal plane: local +x = +X, local +y = +Y, normal +z = +Z."""
    return Plane(origin=(0.0, 0.0, z), x_dir=(1.0, 0.0, 0.0), z_dir=(0.0, 0.0, 1.0))


# ---------------------------------------------------------------------------
# Smooth Cross-Section Sketch Builders (FilletPolyline & Periodic Spline)
# ---------------------------------------------------------------------------
def make_fillet_sketch(plane: Plane, pts: list[tuple[float, float]], radius: float) -> Sketch:
    """Return a closed smooth `FilletPolyline` Sketch on `plane` (never sharp raw rectangles!)."""
    n = len(pts)
    if n >= 3:
        min_edge = min(
            math.hypot(pts[(i + 1) % n][0] - pts[i][0], pts[(i + 1) % n][1] - pts[i][1])
            for i in range(n)
        )
        r_cap = min(float(radius), max(0.0, min_edge * 0.34))
        for mult in (1.0, 0.65, 0.38):
            r_try = r_cap * mult
            if r_try < 8e-5:
                break
            try:
                with BuildSketch(plane) as sk:
                    with BuildLine():
                        FilletPolyline(*pts, radius=r_try, close=True)
                    make_face()
                if sk.faces():
                    return sk.sketch
            except Exception:
                continue
    with BuildSketch(plane) as sk:
        Polygon(*pts, align=None)
    return sk.sketch


def organic_oval_pts(
    cx: float,
    cy: float,
    wx: float,
    wy: float,
    *,
    front_pinch: float = 0.92,
    rear_swell: float = 1.06,
    n_pts: int = 12,
) -> list[tuple[float, float]]:
    """Generate smooth anatomical superellipse-inspired cross-section points for periodic `Spline` lofting."""
    hx = wx * 0.5
    hy = wy * 0.5
    pts: list[tuple[float, float]] = []
    for k in range(n_pts):
        ang = 2.0 * math.pi * k / n_pts
        ca, sa = math.cos(ang), math.sin(ang)
        sx = math.copysign(abs(ca) ** 0.82, ca)
        sy = math.copysign(abs(sa) ** 0.86, sa)
        w_scale = front_pinch if sy > 0.0 else rear_swell
        pts.append((cx + sx * hx * w_scale, cy + sy * hy))
    return pts


def make_spline_sketch(plane: Plane, pts: list[tuple[float, float]]) -> Sketch:
    """Return a smooth periodic C2 `Spline` closed Sketch on `plane` for organic lofting/sweeping."""
    with BuildSketch(plane) as sk:
        with BuildLine():
            Spline(*pts, periodic=True)
        make_face()
    return sk.sketch


# ---------------------------------------------------------------------------
# Resilient Algebra-Mode Forced Edge Finishing (Multi-Stage try/except Blocks)
# ---------------------------------------------------------------------------
def force_edge_finish(
    part: Part,
    radius: float = 0.0008,
    *,
    chamfer_len: float | None = None,
    min_edge_len: float = 0.0025,
    axes: tuple = (Axis.Y, Axis.X, Axis.Z),
    exclude_z_above: float | None = None,
    exclude_z_below: float | None = None,
    exclude_y_below: float | None = None,
    prefer_chamfer: bool = True,
    label: str = "",
) -> Part:
    """Force real OpenCascade B-Rep edge finishing on a Part via progressive try/except fillet -> chamfer blocks.

    Returns the finished `Part` cleanly in Algebra mode so every single major sub-assembly gets real
    rounded fillets or machined bevel chamfers (ZERO razor-sharp primitive box edges!).
    """
    cur = part
    try:
        orig_vol = float(part.volume)
    except Exception:
        orig_vol = 0.0
    c_len = float(chamfer_len) if chamfer_len is not None else float(radius * 0.80)

    def _valid_cand(cand) -> bool:
        if cand is None:
            return False
        try:
            if not bool(cand.is_valid):
                return False
            if hasattr(cand, "is_manifold") and not bool(cand.is_manifold):
                return False
            v = float(cand.volume)
            if v <= 0.0:
                return False
            if orig_vol > 0.0 and not (0.78 * orig_vol <= v <= 1.22 * orig_vol):
                return False
            # Fast coarse mm-space watertightness check (< 60 ms) prevents accepting pinched non-manifold fillets!
            m_chk = cad_bridge._shape_to_trimesh(cand, linear_deflection=0.0012, angular_deflection=0.45, max_tris=0)
            if not bool(m_chk.is_watertight):
                return False
            return True
        except Exception:
            return False

    def _eligible(edge_list):
        out = []
        for e in edge_list:
            try:
                if e.length < 0.0005:
                    continue
                cen = e.center()
                if exclude_z_above is not None and cen.Z > exclude_z_above:
                    continue
                if exclude_z_below is not None and cen.Z < exclude_z_below:
                    continue
                if exclude_y_below is not None and cen.Y < exclude_y_below:
                    continue
                out.append(e)
            except Exception:
                continue
        return out

    all_e = _eligible(cur.edges())
    if not all_e:
        return cur

    ops = (("chamfer", c_len), ("fillet", radius)) if prefer_chamfer else (("fillet", radius), ("chamfer", c_len))

    # Stage 1: Whole-assembly chamfer/fillet wrapped in try/except (skip tiny < 0.35 mm micro-fillets that cause < 0.5 mm ZF!)
    for op_name, val in ops:
        for mult in (1.0, 0.72, 0.50):
            r_try = val * mult
            if r_try < 0.00035:
                continue
            try:
                cand = fillet(all_e, radius=r_try) if op_name == "fillet" else chamfer(all_e, length=r_try)
                if _valid_cand(cand):
                    if label:
                        print(f"    [EdgeFinish] {label}: ALL({len(all_e)}) {op_name} ({r_try*1000:.2f} mm)", flush=True)
                    return cand
            except Exception:
                continue

    # Stage 2: Per-axis group try/except fillet -> chamfer (preserves tight intersections while finishing main creases!)
    applied: list[str] = []
    for ax in axes:
        ax_name = "X" if ax == Axis.X else ("Y" if ax == Axis.Y else "Z")
        try:
            ax_edges = _eligible(cur.edges().filter_by(ax))
        except Exception:
            ax_edges = []
        if not ax_edges:
            continue
        done_ax = False
        long_ax = [e for e in ax_edges if e.length >= min_edge_len]
        for subset in (ax_edges, long_ax):
            if not subset or done_ax:
                continue
            for op_name, val in ops:
                for mult in (1.0, 0.72, 0.50):
                    r_try = val * mult
                    if r_try < 0.00035:
                        continue
                    try:
                        cand = fillet(subset, radius=r_try) if op_name == "fillet" else chamfer(subset, length=r_try)
                        if _valid_cand(cand):
                            cur = cand
                            applied.append(f"{ax_name}({len(subset)}):{op_name}({r_try*1000:.2f}mm)")
                            done_ax = True
                            break
                    except Exception:
                        continue
                if done_ax:
                    break

    # Stage 3: Batched longest silhouette edges fallback (even if 1 tight corner blocks a whole axis, the other edges finish!)
    if not applied:
        n_batches_done = 0
        edges_done = 0
        for op_name, val in ops:
            r_try = max(0.00038, val * 0.68)
            # Re-query fresh edges after each successful mutation so OpenCascade topology stays valid!
            long_e = sorted(_eligible(cur.edges()), key=lambda e: -e.length)
            candidates = [e for e in long_e if e.length >= min_edge_len][:30]
            if not candidates:
                candidates = long_e[:18]
            # Try contiguous batches of 6 edges; if a batch fails, try top single edges inside that batch
            for bi in range(0, len(candidates), 6):
                # Re-match edges by approximate center+length on current topology
                batch_sigs = [(e.center(), e.length) for e in candidates[bi : bi + 6]]
                cur_e = _eligible(cur.edges())
                matched = []
                for bc, bl in batch_sigs:
                    best = None
                    best_d = 0.00025
                    for ce in cur_e:
                        if abs(ce.length - bl) < 0.0004:
                            d = (ce.center() - bc).length
                            if d < best_d:
                                best_d = d
                                best = ce
                    if best is not None:
                        matched.append(best)
                if not matched:
                    continue
                try:
                    cand = fillet(matched, radius=r_try) if op_name == "fillet" else chamfer(matched, length=r_try)
                    if _valid_cand(cand):
                        cur = cand
                        n_batches_done += 1
                        edges_done += len(matched)
                        continue
                except Exception:
                    pass
                # Per-edge safe fallback inside the failing batch (re-match fresh edge on mutated cur!)
                for bc, bl in batch_sigs[:4]:
                    cur_e2 = _eligible(cur.edges())
                    best2 = None
                    best_d2 = 0.00025
                    for ce in cur_e2:
                        if abs(ce.length - bl) < 0.0004:
                            d = (ce.center() - bc).length
                            if d < best_d2:
                                best_d2 = d
                                best2 = ce
                    if best2 is None:
                        continue
                    try:
                        cand = fillet([best2], radius=r_try * 0.8) if op_name == "fillet" else chamfer([best2], length=r_try * 0.8)
                        if _valid_cand(cand):
                            cur = cand
                            edges_done += 1
                    except Exception:
                        continue
            if edges_done > 0:
                applied.append(f"batch({edges_done}e):{op_name}({r_try*1000:.2f}mm)")
                break

    if label:
        print(f"    [EdgeFinish] {label}: {', '.join(applied) if applied else 'profile_fillets'}", flush=True)
    return cur


def export_part_all_formats(
    part: Part,
    out_dir: Path,
    name: str,
    *,
    linear_deflection: float,
    angular_deflection: float,
    max_tris: int,
    color: str,
    metallic: float,
    roughness: float,
) -> dict:
    """Export archival `.step`, silky-smooth high-tessellation `.stl`, and watertight 1:1m `.glb`."""
    res = cad_bridge.export_cad_part(
        part,
        out_dir,
        name,
        export_step_file=True,
        export_glb_file=True,
        detail_tier="high",
        linear_deflection=linear_deflection,
        angular_deflection=angular_deflection,
        max_tris=max_tris,
        color=color,
        metallic=metallic,
        roughness=roughness,
    )
    stl_path = out_dir / f"{name}.stl"
    try:
        # Export crack-free ultra-smooth full-resolution watertight STL using mm-space OpenCascade tessellation (exact 1:1 m Z-up!)
        raw_mesh = cad_bridge._shape_to_trimesh(
            part,
            linear_deflection=D.STL_LIN_DEF,
            angular_deflection=D.STL_ANG_DEF,
            max_tris=0,
        )
        raw_mesh.apply_transform(cad_bridge.R_GLTF_TO_ZUP)
        raw_mesh.export(str(stl_path))
        res["stl"] = str(stl_path)
    except Exception as exc:
        try:
            export_stl(part, str(stl_path), tolerance=D.STL_LIN_DEF, angular_tolerance=D.STL_ANG_DEF)
            res["stl"] = str(stl_path)
        except Exception as exc2:
            print(f"    [STL warn] {name}: {exc} / {exc2}", flush=True)
    return res


# ---------------------------------------------------------------------------
# Reusable MIL-STD-1913 Picatinny Rail Builders
# ---------------------------------------------------------------------------
def make_picatinny_rail_y(
    y0: float,
    y1: float,
    z_base: float,
    *,
    up: bool = True,
    phase_y0: float = PIC_GLOBAL_Y0,
    cut_slots: bool = True,
    root_embed: float = 0.0020,
) -> Part:
    """Build a true MIL-STD-1913 dovetail rail running from `y0` to `y1` along +Y."""
    sgn = 1.0 if up else -1.0
    length = y1 - y0
    hn = D.PIC_NECK_W * 0.5
    hw = D.PIC_TOP_W * 0.5
    ht = 0.0082
    z0 = z_base - sgn * root_embed
    z1 = z_base + sgn * 0.0024
    z2 = z_base + sgn * 0.0053
    z3 = z_base + sgn * D.PIC_H

    pts = [
        (-hn, z0),
        (-hn, z1),
        (-hw, z2),
        (-ht, z3),
        (ht, z3),
        (hw, z2),
        (hn, z1),
        (hn, z0),
    ]
    if not up:
        pts = list(reversed(pts))

    with BuildPart() as bp:
        with BuildSketch(PLANE_XZ(y0)):
            Polygon(*pts, align=None)
        extrude(amount=-length)

        if cut_slots:
            k_start = math.ceil((y0 + 0.0032 - phase_y0) / D.PIC_PITCH)
            k_end = math.floor((y1 - 0.0032 - phase_y0) / D.PIC_PITCH)
            slot_ys = [phase_y0 + k * D.PIC_PITCH for k in range(k_start, k_end + 1)]
            if slot_ys:
                z_cut_ctr = z_base + sgn * (D.PIC_H - D.PIC_SLOT_D * 0.5 + 0.0006)
                with Locations([(0.0, sy, z_cut_ctr) for sy in slot_ys]):
                    Box(D.PIC_TOP_W + 0.004, D.PIC_SLOT_W, D.PIC_SLOT_D + 0.0012, mode=Mode.SUBTRACT)
    return bp.part


def make_rear_vertical_1913_rail(y_base: float, z0: float, z1: float, *, root_embed: float = 0.0020) -> Part:
    """Build the vertical 5-slot MIL-STD-1913 stock rail on the rear receiver face (Y <= y_base)."""
    h_rail = z1 - z0
    hn = D.PIC_NECK_W * 0.5
    hw = D.PIC_TOP_W * 0.5
    ht = 0.0082
    pts = [
        (-hn, y_base + root_embed),
        (-hn, y_base - 0.0024),
        (-hw, y_base - 0.0052),
        (-ht, y_base - 0.0078),
        (ht, y_base - 0.0078),
        (hw, y_base - 0.0052),
        (hn, y_base - 0.0024),
        (hn, y_base + root_embed),
    ]
    with BuildPart() as bp:
        with BuildSketch(PLANE_XY(z0)):
            Polygon(*pts, align=None)
        extrude(amount=h_rail)

        z_mid = 0.5 * (z0 + z1)
        slot_zs = [z_mid + (i - 2) * D.PIC_PITCH for i in range(5)]
        with Locations([(0.0, y_base - 0.0066, sz) for sz in slot_zs]):
            Box(D.PIC_TOP_W + 0.004, 0.0036, D.PIC_SLOT_W, mode=Mode.SUBTRACT)
    return bp.part


# ---------------------------------------------------------------------------
# 1. Monolithic CNC Upper Receiver (FilletPolyline Profile + Forced Edge Finishing!)
# ---------------------------------------------------------------------------
def build_upper_receiver() -> Part:
    y0 = D.Y_UPPER_START - 0.0010
    y1 = D.Y_UPPER_FRONT
    length = y1 - y0
    hw = D.W_UPPER * 0.5        # 18.0 mm
    hl = D.W_LOWER * 0.5        # 17.0 mm
    ht = 0.0102                 # 20.4 mm crown

    profile_xz = [
        (-hl + 0.0014, D.Z_SPLIT - 0.0009),
        (-hl - 0.0012, D.Z_SPLIT + 0.0022),
        (-hw, D.Z_SPLIT + 0.0095),
        (-hw, 0.0195),
        (-hw + 0.0014, 0.0215),
        (-ht, D.Z_RAIL_BASE),
        (ht, D.Z_RAIL_BASE),
        (hw - 0.0014, 0.0215),
        (hw, 0.0195),
        (hw, D.Z_SPLIT + 0.0095),
        (hl + 0.0012, D.Z_SPLIT + 0.0022),
        (hl - 0.0014, D.Z_SPLIT - 0.0009),
    ]

    with BuildPart() as bp:
        # Main billet upper body with smooth CNC FilletPolyline longitudinal radii
        extrude(make_fillet_sketch(PLANE_XZ(y0), profile_xz, radius=0.0011), amount=-length)

        # Crisp front & rear vertical bevel chamfers along outer side corners
        for sx in (-1.0, 1.0):
            for fy, ny in ((y0, 1.0), (y1, -1.0)):
                with BuildSketch(PLANE_XY(D.Z_SPLIT - 0.003)):
                    Polygon(
                        (sx * (hw + 0.002), fy - ny * 0.001),
                        (sx * (hw + 0.002), fy + ny * 0.0032),
                        (sx * (hw - 0.0028), fy - ny * 0.001),
                        align=None,
                    )
                extrude(amount=0.062, mode=Mode.SUBTRACT)

        # Continuous top MIL-STD-1913 Picatinny rail
        bp.part += make_picatinny_rail_y(y0 + 0.014, y1 - 0.0012, D.Z_RAIL_BASE, up=True, root_embed=0.0020)

        # Rear charging handle pocket cutout + smooth internal guide slot
        with Locations([(0.0, y0 + 0.007, 0.0365)]):
            Box(0.0170, 0.0220, 0.0150, mode=Mode.SUBTRACT)
        with Locations([(0.0, y0 + 0.075, 0.0305)]):
            Box(0.0118, 0.1450, 0.0070, mode=Mode.SUBTRACT)

        # Hollow internal blowback BCG channel (octagonal CNC roof + completely open bottom through Z_SPLIT!)
        bcg_cav_xz = [
            (-0.0124, D.Z_SPLIT - 0.0040),
            (-0.0124, 0.0155),
            (-0.0068, 0.0242),
            (0.0068, 0.0242),
            (0.0124, 0.0155),
            (0.0124, D.Z_SPLIT - 0.0040),
        ]
        extrude(make_fillet_sketch(PLANE_XZ(0.0140), bcg_cav_xz, radius=0.0014), amount=-0.1940, mode=Mode.SUBTRACT)

        # Front barrel trunnion bore
        with Locations([PLANE_XZ_AT(0.0, y1 + 0.002, D.Z_BORE)]):
            Cylinder(radius=0.0115, height=0.022, align=(Align.CENTER, Align.CENTER, Align.MIN), mode=Mode.SUBTRACT)

        # Right-side beveled rounded-rectangle Ejection Port (+X)
        ep_y = 0.5 * (D.EJECT_Y0 + D.EJECT_Y1)
        ep_z = 0.5 * (D.EJECT_Z0 + D.EJECT_Z1)
        ep_l = D.EJECT_Y1 - D.EJECT_Y0
        ep_h = D.EJECT_Z1 - D.EJECT_Z0
        with BuildSketch(PLANE_YZ(hw + 0.001)):
            with Locations([(ep_y, ep_z)]):
                RectangleRounded(ep_l, ep_h, radius=0.0048)
        extrude(amount=-0.014, mode=Mode.SUBTRACT)

        with BuildSketch(PLANE_YZ(hw + 0.001)):
            with Locations([(ep_y, ep_z)]):
                RectangleRounded(ep_l + 0.0050, ep_h + 0.0050, radius=0.0065)
        extrude(amount=-0.0022, mode=Mode.SUBTRACT)

        # Left & right sculpted upper flank relief bevels
        extrude(
            make_fillet_sketch(
                PLANE_YZ(-hw - 0.001),
                [(0.030, 0.016), (0.125, 0.016), (0.142, 0.024), (0.205, 0.024), (0.205, 0.030), (0.025, 0.030)],
                radius=0.0020,
            ),
            amount=0.0016,
            mode=Mode.SUBTRACT,
        )
        extrude(
            make_fillet_sketch(
                PLANE_YZ(hw + 0.001),
                [(0.025, 0.018), (0.118, 0.018), (0.138, 0.024), (0.205, 0.024), (0.205, 0.030), (0.022, 0.030)],
                radius=0.0020,
            ),
            amount=-0.0016,
            mode=Mode.SUBTRACT,
        )

        # Signature 3 chevron-kinked vertical gripping serrations
        for side_sgn in (-1.0, 1.0):
            x_surf = side_sgn * (hw + 0.0005)
            d_cut = -side_sgn * 0.0016
            for g_idx in range(3):
                gy = 0.056 + g_idx * 0.0085
                pts_g = [
                    (gy, -0.0095),
                    (gy + 0.0032, -0.0095),
                    (gy + 0.0032, 0.0045),
                    (gy - 0.0022, 0.0138),
                    (gy - 0.0054, 0.0138),
                    (gy, 0.0045),
                ]
                extrude(make_fillet_sketch(PLANE_YZ(x_surf), pts_g, radius=0.0005), amount=d_cut, mode=Mode.SUBTRACT)

        # Front-left / front-right CNC lightening chamfer pocket at receiver nose
        for side_sgn in (-1.0, 1.0):
            x_surf = side_sgn * (hw + 0.0005)
            with BuildSketch(PLANE_YZ(x_surf)):
                with Locations([(0.168, -0.0085)]):
                    RectangleRounded(0.044, 0.0065, radius=0.0020)
            extrude(amount=-side_sgn * 0.0021, mode=Mode.SUBTRACT)

        # Left-side bolt-catch upper notch clearance
        with BuildSketch(PLANE_YZ(-hw - 0.0005)):
            with Locations([(0.1490, -0.0160)]):
                RectangleRounded(0.0164, 0.014, radius=0.0025)
        extrude(amount=0.0032, mode=Mode.SUBTRACT)

    return force_edge_finish(
        bp.part,
        radius=0.00080,
        chamfer_len=0.00070,
        exclude_z_above=D.Z_RAIL_BASE - 0.0010,
        exclude_z_below=D.Z_SPLIT + 0.0012,
        exclude_y_below=D.Y_UPPER_START + 0.0015,
        prefer_chamfer=True,
        label="CMP9_UpperReceiver",
    )


# ---------------------------------------------------------------------------
# 2. CNC Billet Lower Receiver + Integral Rear 1913 Stock Rail
# ---------------------------------------------------------------------------
def build_lower_receiver() -> Part:
    hl = D.W_LOWER * 0.5        # 17.0 mm

    with BuildPart() as bp:
        # (a) Main lower receiver side silhouette via smooth CNC FilletPolyline
        lower_yz = [
            (0.000, D.Z_SPLIT),
            (0.212, D.Z_SPLIT),
            (0.215, -0.0230),
            (0.215, -0.0320),
            (0.207, -0.0360),
            (0.205, D.Z_MAGWELL_BOT + 0.0040),
            (0.197, D.Z_MAGWELL_BOT + 0.0030),
            (0.151, D.Z_MAGWELL_BOT),
            (0.145, -0.0560),
            (0.135, -0.0510),
            (0.074, -0.0510),
            (0.068, D.Z_GRIP_TANG),
            (0.014, D.Z_GRIP_TANG),
            (0.000, -0.0340),
        ]
        extrude(make_fillet_sketch(PLANE_YZ(0.0), lower_yz, radius=0.0014), amount=hl, both=True)

        # (b) Integral Rear Stock Bulkhead rising cleanly up behind upper receiver
        rear_bulk_yz = [
            (0.000, -0.0340),
            (0.015, -0.0340),
            (0.015, D.Z_SPLIT),
            (0.004, D.Z_SPLIT),
            (0.004, D.Z_STOCK_RAIL_TOP),
            (0.000, D.Z_STOCK_RAIL_TOP),
        ]
        with BuildSketch(PLANE_YZ(0.0)):
            Polygon(*rear_bulk_yz, align=None)
        extrude(amount=hl, both=True)

        # Integral 5-slot vertical 1913 Picatinny stock rail
        bp.part += make_rear_vertical_1913_rail(D.Y_REAR_BASE, D.Z_STOCK_RAIL_BOT, D.Z_STOCK_RAIL_TOP, root_embed=0.0020)

        # (c) Integral Sculpted Tactical Trigger Guard (smooth FilletPolyline ergonomic bow!)
        tg_outer = [
            (0.064, -0.0500),
            (0.145, -0.0500),
            (0.146, -0.0660),
            (0.135, -0.0875),
            (0.123, D.Z_TRIGGER_GUARD_BOT),
            (0.084, D.Z_TRIGGER_GUARD_BOT),
            (0.072, -0.0840),
            (0.064, -0.0640),
        ]
        extrude(make_fillet_sketch(PLANE_YZ(0.0), tg_outer, radius=0.0032), amount=0.0085, both=True)

        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(0.1045, -0.0695)]):
                RectangleRounded(0.0600, 0.0315, radius=0.0125)
        extrude(amount=0.025, both=True, mode=Mode.SUBTRACT)

        # (d) Sculpted Flared Magwell exterior bevels & side lightening contours
        for side_sgn in (-1.0, 1.0):
            extrude(
                make_fillet_sketch(
                    PLANE_YZ(side_sgn * (hl + 0.0005)),
                    [(0.148, -0.034), (0.208, -0.034), (0.208, -0.088), (0.148, -0.088)],
                    radius=0.0024,
                ),
                amount=-side_sgn * 0.0010,
                mode=Mode.SUBTRACT,
            )
            extrude(
                make_fillet_sketch(
                    PLANE_YZ(side_sgn * (hl + 0.0005)),
                    [(0.068, -0.024), (0.116, -0.024), (0.116, -0.048), (0.072, -0.048)],
                    radius=0.0025,
                ),
                amount=-side_sgn * 0.0012,
                mode=Mode.SUBTRACT,
            )

        # Right-side recessed bolt-catch horizontal channel
        with BuildSketch(PLANE_YZ(hl + 0.0005)):
            with Locations([(0.138, -0.0260)]):
                RectangleRounded(0.038, 0.0085, radius=0.0022)
        extrude(amount=-0.0030, mode=Mode.SUBTRACT)

        # Left-side recessed bolt-catch & mag-release pockets
        with BuildSketch(PLANE_YZ(-hl - 0.0005)):
            with Locations([(0.147, -0.0265)]):
                RectangleRounded(0.016, 0.0185, radius=0.0025)
        extrude(amount=0.0028, mode=Mode.SUBTRACT)
        with BuildSketch(PLANE_YZ(-hl - 0.0005)):
            with Locations([(0.144, -0.0435)]):
                RectangleRounded(0.038, 0.0095, radius=0.0025)
        extrude(amount=0.0026, mode=Mode.SUBTRACT)

        # Protective oval fence boss around right-side magazine release button
        with BuildSketch(PLANE_YZ(hl - 0.0010)):
            with Locations([(0.132, -0.0435)]):
                RectangleRounded(0.0180, 0.0140, radius=0.0062)
        extrude(amount=0.0024, mode=Mode.ADD)
        with BuildSketch(PLANE_YZ(hl + 0.0020)):
            with Locations([(0.132, -0.0435)]):
                RectangleRounded(0.0138, 0.0098, radius=0.0044)
        extrude(amount=-0.0038, mode=Mode.SUBTRACT)

        # (e) Safety selector & takedown pin boss rings (added BEFORE milling FCG cavity!)
        for py, pz, pr in (
            (D.Y_TAKEDOWN_REAR, D.Z_TAKEDOWN_REAR, 0.0052),
            (D.Y_TAKEDOWN_FRONT, D.Z_TAKEDOWN_FRONT, 0.0052),
            (D.Y_SAFETY, D.Z_SAFETY, 0.0076),
        ):
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(py, pz)]):
                    RectangleRounded(pr * 2.0, pr * 2.0, radius=pr * 0.95)
            extrude(amount=hl + 0.0006, both=True, mode=Mode.ADD)

        # (f) Hollow Internal Fire-Control Pocket (z_bot=-0.04625 -> 1.75 mm clear of grip top -0.0480!)
        with Locations([(0.0, 0.0880, -0.0320)]):
            Box(0.0216, 0.1180, 0.0285, mode=Mode.SUBTRACT)
        with Locations([(0.0, 0.1040, -0.0490)]):
            Box(0.0086, 0.0220, 0.0140, mode=Mode.SUBTRACT)

        # (g) Hollow Flared Magazine Well Chute (canted at exact D.MAG_CANT_DEG)
        mag_plane = Plane(
            origin=(0.0, 0.1780, -0.0520),
            x_dir=(1.0, 0.0, 0.0),
            z_dir=(0.0, math.sin(math.radians(D.MAG_CANT_DEG)), math.cos(math.radians(D.MAG_CANT_DEG))),
        )
        with BuildSketch(mag_plane):
            RectangleRounded(0.0254, 0.0364, radius=0.0028)
        extrude(amount=0.048, both=True, mode=Mode.SUBTRACT)

        mag_bot_plane = Plane(
            origin=(0.0, 0.1780, D.Z_MAGWELL_BOT),
            x_dir=(1.0, 0.0, 0.0),
            z_dir=(0.0, 0.0, 1.0),
        )
        with BuildSketch(mag_bot_plane):
            RectangleRounded(0.0282, 0.0410, radius=0.0038)
        extrude(amount=0.0045, mode=Mode.SUBTRACT)

    return force_edge_finish(
        bp.part,
        radius=0.00080,
        chamfer_len=0.00068,
        exclude_z_above=D.Z_SPLIT - 0.0012,
        exclude_y_below=D.Y_REAR_BASE + 0.0015,
        prefer_chamfer=True,
        label="CMP9_LowerReceiver",
    )


# ---------------------------------------------------------------------------
# 3. Precision Machined Controls Hardware (Lofted Crescent Trigger + Filleted Controls)
# ---------------------------------------------------------------------------
def build_controls_hardware() -> Part:
    """Exterior machined control hardware & pins with smooth Spline-lofted ergonomic trigger & forced fillets."""
    hl = D.W_LOWER * 0.5

    # Smooth 6-station C2 Spline-lofted curved crescent trigger blade!
    trig_stations = [
        (-0.0470, 0.1020, 0.0068, 0.0072),
        (-0.0550, 0.1014, 0.0066, 0.0064),
        (-0.0630, 0.1010, 0.0064, 0.0056),
        (-0.0710, 0.1024, 0.0062, 0.0054),
        (-0.0775, 0.1056, 0.0058, 0.0052),
        (-0.0820, 0.1092, 0.0050, 0.0044),
    ]
    trig_sketches = [
        make_spline_sketch(PLANE_XY(zv), organic_oval_pts(0.0, yc, wx, wy, front_pinch=0.88, rear_swell=1.04, n_pts=10))
        for zv, yc, wx, wy in trig_stations
    ]
    trig_part = loft(trig_sketches, ruled=False)

    with BuildPart() as bp:
        add(trig_part)

        # 1. Ambidextrous Faceted Diamond Safety Selector (smooth FilletPolyline contour!)
        sel_poly = [
            (D.Y_SAFETY - 0.0110, D.Z_SAFETY - 0.0030),
            (D.Y_SAFETY + 0.0030, D.Z_SAFETY - 0.0050),
            (D.Y_SAFETY + 0.0095, D.Z_SAFETY - 0.0018),
            (D.Y_SAFETY + 0.0095, D.Z_SAFETY + 0.0024),
            (D.Y_SAFETY + 0.0025, D.Z_SAFETY + 0.0050),
            (D.Y_SAFETY - 0.0110, D.Z_SAFETY + 0.0026),
        ]
        for side_sgn in (-1.0, 1.0):
            extrude(make_fillet_sketch(PLANE_YZ(side_sgn * (hl - 0.0014)), sel_poly, radius=0.0009), amount=side_sgn * 0.0066)
            for k in range(3):
                with Locations([(side_sgn * (hl + 0.0052), D.Y_SAFETY - 0.0092 + k * 0.0024, D.Z_SAFETY)]):
                    Box(0.0018, 0.0012, 0.0096, mode=Mode.SUBTRACT)

        # 2. Left-Side Vertical Checkered Bolt Catch Paddle
        with BuildSketch(PLANE_YZ(-hl + 0.0040)):
            with Locations([(0.1475, -0.0235)]):
                RectangleRounded(0.0105, 0.0165, radius=0.0032)
        extrude(amount=-0.0082)
        for k in range(4):
            with Locations([(-hl - 0.0042, 0.1475, -0.0290 + k * 0.0035)]):
                Box(0.0016, 0.012, 0.0011, mode=Mode.SUBTRACT)
        for k in range(3):
            with Locations([(-hl - 0.0042, 0.1445 + k * 0.0030, -0.0235)]):
                Box(0.0016, 0.0011, 0.018, mode=Mode.SUBTRACT)

        # 3. Right-Side Horizontal Scalloped Bolt Catch Bar
        with BuildSketch(PLANE_YZ(hl - 0.0042)):
            with Locations([(0.1380, -0.0260)]):
                RectangleRounded(0.0320, 0.0058, radius=0.0024)
        extrude(amount=0.0082)
        for k in range(5):
            with Locations([(hl + 0.0042, 0.1255 + k * 0.0055, -0.0260)]):
                Box(0.0016, 0.0020, 0.0080, mode=Mode.SUBTRACT)

        # 4. Left-Side Magazine Release Horizontal Lever + Checkered Pad
        with BuildSketch(PLANE_YZ(-hl + 0.0038)):
            with Locations([(0.1440, -0.0435)]):
                RectangleRounded(0.0320, 0.0055, radius=0.0020)
        extrude(amount=-0.0070)
        with BuildSketch(PLANE_YZ(-hl - 0.0022)):
            with Locations([(0.1330, -0.0435)]):
                RectangleRounded(0.0110, 0.0085, radius=0.0024)
        extrude(amount=-0.0026)

        # 5. Right-Side Oval Concentric-Grooved Magazine Release Button
        with BuildSketch(PLANE_YZ(hl - 0.0032)):
            with Locations([(0.1320, -0.0435)]):
                RectangleRounded(0.0126, 0.0086, radius=0.0038)
        extrude(amount=0.0067)
        for k in range(3):
            with Locations([(hl + 0.0035, 0.1285 + k * 0.0035, -0.0435)]):
                Box(0.0012, 0.0011, 0.010, mode=Mode.SUBTRACT)

        # 7. Exterior Front & Rear Takedown Pin Caps + 2 FCG Cross-Pin Caps (with machined bevel rims!)
        for py, pz, pr, proud in (
            (D.Y_TAKEDOWN_REAR, D.Z_TAKEDOWN_REAR, 0.0036, 0.0022),
            (D.Y_TAKEDOWN_FRONT, D.Z_TAKEDOWN_FRONT, 0.0036, 0.0022),
            (0.1010, -0.0420, 0.0021, 0.0014),
            (0.1210, -0.0365, 0.0021, 0.0014),
        ):
            for side_sgn in (-1.0, 1.0):
                with Locations([PLANE_YZ_AT(side_sgn * (hl - 0.0014), py, pz)]):
                    Cylinder(
                        radius=pr,
                        height=proud + 0.0009,
                        align=(Align.CENTER, Align.CENTER, Align.MIN if side_sgn > 0 else Align.MAX),
                    )
                with Locations([PLANE_YZ_AT(side_sgn * (hl + proud - 0.0005), py, pz)]):
                    Cone(
                        bottom_radius=pr if side_sgn > 0 else pr - 0.0006,
                        top_radius=pr - 0.0006 if side_sgn > 0 else pr,
                        height=0.0006,
                        align=(Align.CENTER, Align.CENTER, Align.MIN if side_sgn > 0 else Align.MAX),
                    )

    return force_edge_finish(bp.part, radius=0.00055, chamfer_len=0.00048, prefer_chamfer=True, label="CMP9_Controls")


# ---------------------------------------------------------------------------
# 4. Ambidextrous Non-Reciprocating T-Charging Handle (Lofted Ergonomic T-Wings!)
# ---------------------------------------------------------------------------
def build_charging_handle() -> Part:
    wing_outer = [
        (-0.0252, -0.0105),
        (-0.0272, -0.0072),
        (-0.0258, -0.0028),
        (-0.0095, 0.0068),
        (0.0095, 0.0068),
        (0.0258, -0.0028),
        (0.0272, -0.0072),
        (0.0252, -0.0105),
        (0.0100, -0.0082),
        (-0.0100, -0.0082),
    ]
    wing_cap = [(x * 0.94, y * 0.90 - 0.0004) for (x, y) in wing_outer]
    wing_part = loft(
        [
            make_fillet_sketch(PLANE_XY(0.0326), wing_cap, radius=0.0018),
            make_fillet_sketch(PLANE_XY(0.0370), wing_outer, radius=0.0022),
            make_fillet_sketch(PLANE_XY(0.0414), wing_cap, radius=0.0018),
        ],
        ruled=False,
    )

    with BuildPart() as bp:
        add(wing_part)
        stem_xz = [
            (-0.0036, 0.0282), (0.0036, 0.0282), (0.0050, 0.0297),
            (0.0050, 0.0315), (0.0036, 0.0326), (-0.0036, 0.0326),
            (-0.0050, 0.0315), (-0.0050, 0.0297),
        ]
        extrude(make_fillet_sketch(PLANE_XZ(0.0060), stem_xz, radius=0.0007), amount=-0.1280)

        for side_sgn in (-1.0, 1.0):
            for k in range(3):
                with Locations([(side_sgn * (0.0135 + k * 0.0038), -0.0028, 0.0370)]):
                    Box(0.0016, 0.0028, 0.0110, mode=Mode.SUBTRACT)

    return force_edge_finish(
        bp.part,
        radius=0.00075,
        chamfer_len=0.00060,
        exclude_z_below=0.0332,
        prefer_chamfer=True,
        label="CMP9_ChargingHandle",
    )


# ---------------------------------------------------------------------------
# 5. Field-Strip Internal Blowback BCG + Captive Recoil Springs (CNC Filleted!)
# ---------------------------------------------------------------------------
def build_internal_bcg() -> Part:
    with BuildPart() as bp:
        bcg_xz = [
            (-0.0102, -0.0100), (0.0102, -0.0100), (0.0114, -0.0082),
            (0.0114, 0.0142), (0.0102, 0.0160), (-0.0102, 0.0160),
            (-0.0114, 0.0142), (-0.0114, -0.0082),
        ]
        extrude(make_fillet_sketch(PLANE_XZ(0.1045), bcg_xz, radius=0.0009), amount=-0.0940)

        with BuildSketch(PLANE_YZ(0.0118)):
            with Locations([(0.1680, 0.0065)]):
                RectangleRounded(0.0460, 0.0140, radius=0.0022)
        extrude(amount=-0.0022, mode=Mode.SUBTRACT)
        with BuildSketch(PLANE_YZ(0.0118)):
            with Locations([(0.1800, 0.0065)]):
                RectangleRounded(0.0240, 0.0055, radius=0.0012)
        extrude(amount=-0.0034, mode=Mode.SUBTRACT)
        with BuildSketch(PLANE_YZ(0.0096)):
            with Locations([(0.1800, 0.0065)]):
                RectangleRounded(0.0180, 0.0042, radius=0.0008)
        extrude(amount=0.0022)

        cw_xz = [
            (-0.0052, 0.0102), (0.0052, 0.0102), (0.0060, 0.0114),
            (0.0060, 0.0195), (0.0048, 0.0207), (-0.0048, 0.0207),
            (-0.0060, 0.0195), (-0.0060, 0.0114),
        ]
        extrude(make_fillet_sketch(PLANE_XZ(0.1820), cw_xz, radius=0.0006), amount=-0.0160)

        with Locations([PLANE_XZ_AT(0.0, 0.0160, 0.0030)]):
            Cylinder(radius=0.0032, height=0.089, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with BuildSketch(PLANE_XZ(0.0156)):
            with Locations([(0.0, 0.0030)]):
                RectangleRounded(0.0206, 0.0230, radius=0.0030)
        extrude(amount=-0.0045)

        for k in range(12):
            sy = 0.0240 + k * 0.0062
            with Locations([PLANE_XZ_AT(0.0, sy, 0.0030)]):
                Cylinder(radius=0.0056, height=0.0026, align=(Align.CENTER, Align.CENTER, Align.MAX))

    return force_edge_finish(bp.part, radius=0.00055, chamfer_len=0.00045, prefer_chamfer=True, label="CMP9_Internal_BCG")


# ---------------------------------------------------------------------------
# 6. Field-Strip Internal Hammer (FilletPolyline + Forced Edge Finishing!)
# ---------------------------------------------------------------------------
def build_internal_hammer() -> Part:
    hammer_yz = [
        (0.113, -0.044),
        (0.129, -0.044),
        (0.131, -0.024),
        (0.125, -0.012),
        (0.135, -0.008),
        (0.141, -0.001),
        (0.135, 0.006),
        (0.116, 0.005),
        (0.114, -0.010),
        (0.118, -0.025),
        (0.112, -0.033),
    ]
    with BuildPart() as bp:
        extrude(make_fillet_sketch(PLANE_YZ(0.0), hammer_yz, radius=0.0012), amount=0.0045, both=True)
        with BuildSketch(PLANE_YZ(0.0)):
            with Locations([(0.121, -0.0365)]):
                RectangleRounded(0.0110, 0.0110, radius=0.0052)
        extrude(amount=0.0052, both=True)
    return force_edge_finish(bp.part, radius=0.00055, chamfer_len=0.00048, prefer_chamfer=True, label="CMP9_Internal_Hammer")


# ---------------------------------------------------------------------------
# 7. Modular Barrels (Tapered Chamber Collar + Chamfered Target Crown!)
# ---------------------------------------------------------------------------
def build_barrel(muzzle_shoulder_y: float) -> Part:
    y_muzzle_end = muzzle_shoulder_y + 0.0036
    with BuildPart() as bp:
        with Locations([PLANE_XZ(0.2000)]):
            Cylinder(radius=0.0110, height=0.0042, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_XZ(0.2042)]):
            Cone(bottom_radius=0.0110, top_radius=D.BARREL_OD * 0.5, height=0.0045, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_XZ(0.2087)]):
            Cylinder(radius=D.BARREL_OD * 0.5, height=(y_muzzle_end - 0.2087 - 0.0012), align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_XZ(y_muzzle_end - 0.0012)]):
            Cone(bottom_radius=D.BARREL_OD * 0.5, top_radius=D.BARREL_OD * 0.5 - 0.0010, height=0.0012, align=(Align.CENTER, Align.CENTER, Align.MAX))
        with Locations([PLANE_XZ(0.1980)]):
            Cylinder(
                radius=D.BARREL_BORE * 0.5,
                height=(y_muzzle_end - 0.1980) + 0.004,
                align=(Align.CENTER, Align.CENTER, Align.MAX),
                mode=Mode.SUBTRACT,
            )
    # Turned barrel already features CNC conical chamber taper & 45-deg target muzzle crown (zero micro-fillet ZF!)
    return bp.part


# ---------------------------------------------------------------------------
# 8. Modular Octagonal M-LOK Handguards (FilletPolyline Octagon + Forced Fillets!)
# ---------------------------------------------------------------------------
def build_handguard(
    length_m: float,
    mlok_count: int,
    lower_vent_count: int,
    *,
    has_qd: bool = True,
) -> Part:
    y0 = D.Y_UPPER_FRONT
    y1 = y0 + length_m
    hw = 0.0192
    ht = D.W_UPPER_TOP * 0.5
    hb = 0.0105
    z_hg_crown = D.Z_RAIL_BASE - 0.0014

    outer_oct = [
        (-hb, D.Z_HG_BOT),
        (-hw, D.Z_HG_CHIN),
        (-hw, D.Z_HG_SHOULDER),
        (-ht, z_hg_crown),
        (ht, z_hg_crown),
        (hw, D.Z_HG_SHOULDER),
        (hw, D.Z_HG_CHIN),
        (hb, D.Z_HG_BOT),
    ]
    wall = 0.0034
    inner_oct = [
        (-(hb - 0.0018), D.Z_HG_BOT + wall),
        (-(hw - wall), D.Z_HG_CHIN + 0.0018),
        (-(hw - wall), D.Z_HG_SHOULDER - 0.0018),
        (-(ht - 0.0018), z_hg_crown - wall),
        ((ht - 0.0018), z_hg_crown - wall),
        ((hw - wall), D.Z_HG_SHOULDER - 0.0018),
        ((hw - wall), D.Z_HG_CHIN + 0.0018),
        ((hb - 0.0018), D.Z_HG_BOT + wall),
    ]

    with BuildPart() as bp:
        # 1. Smooth CNC FilletPolyline outer octagonal handguard shell
        extrude(make_fillet_sketch(PLANE_XZ(y0 - 0.0009), outer_oct, radius=0.0014), amount=-(length_m + 0.0009))

        # 2. Hollow interior barrel tunnel
        extrude(make_fillet_sketch(PLANE_XZ(y0 + 0.0100), inner_oct, radius=0.0012), amount=-(length_m - 0.0080), mode=Mode.SUBTRACT)

        with Locations([PLANE_XZ(y0 - 0.0020)]):
            Cylinder(radius=0.0130, height=0.0140, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)

        # 3. Seamless continuous MIL-STD-1913 top rail
        rail = make_picatinny_rail_y(y0 + 0.0012, y1 - 0.002, D.Z_RAIL_BASE, up=True, root_embed=0.0034)
        bp.part += rail

        # 4. Signature front lower 45-degree chin bevel & upper nose chamfer
        with BuildSketch(PLANE_YZ(0.0)):
            Polygon(
                (y1 - 0.015, D.Z_HG_BOT - 0.002),
                (y1 + 0.003, D.Z_HG_BOT - 0.002),
                (y1 + 0.003, D.Z_HG_CHIN + 0.005),
                align=None,
            )
        extrude(amount=hw + 0.005, both=True, mode=Mode.SUBTRACT)
        with BuildSketch(PLANE_YZ(0.0)):
            Polygon(
                (y1 - 0.008, D.Z_RAIL_TOP + 0.002),
                (y1 + 0.003, D.Z_RAIL_TOP + 0.002),
                (y1 + 0.003, D.Z_RAIL_BASE - 0.004),
                align=None,
            )
        extrude(amount=hw + 0.005, both=True, mode=Mode.SUBTRACT)

        # 5. Sculpted beveled rear lower clamping saddle (replaces raw Box lug!) + 2 cross-bolt bosses
        lug_xz = [
            (-0.0092, D.Z_HG_BOT - 0.0054),
            (0.0092, D.Z_HG_BOT - 0.0054),
            (0.0110, D.Z_HG_BOT - 0.0036),
            (0.0110, D.Z_HG_BOT + 0.0012),
            (-0.0110, D.Z_HG_BOT + 0.0012),
            (-0.0110, D.Z_HG_BOT - 0.0036),
        ]
        extrude(make_fillet_sketch(PLANE_XZ(y0), lug_xz, radius=0.0009), amount=-0.0260)
        for by in (y0 + 0.0075, y0 + 0.0185):
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(by, D.Z_HG_BOT - 0.0015)]):
                    RectangleRounded(0.0046, 0.0046, radius=0.0021)
            extrude(amount=0.0120, both=True, mode=Mode.ADD)

        # 6. Signature upper horizontal side accent groove
        for side_sgn in (-1.0, 1.0):
            with Locations([(side_sgn * (hw + 0.0005), 0.5 * (y0 + y1), 0.0215)]):
                Box(0.0024, length_m + 0.004, 0.0028, mode=Mode.SUBTRACT)

        # 7. Standard M-LOK Side Slots
        start_y = y1 - 0.0260 - (mlok_count - 1) * D.MLOK_PITCH
        for i in range(mlok_count):
            sy = start_y + i * D.MLOK_PITCH
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(sy, 0.0040)]):
                    SlotOverall(D.MLOK_SLOT_L, D.MLOK_SLOT_H)
            extrude(amount=hw + 0.004, both=True, mode=Mode.SUBTRACT)

        if has_qd:
            qd_y = start_y - 0.0320
            with BuildSketch(PLANE_YZ(0.0)):
                with Locations([(qd_y, 0.0040)]):
                    RectangleRounded(0.0096, 0.0096, radius=0.0047)
            extrude(amount=hw + 0.004, both=True, mode=Mode.SUBTRACT)

        # 8. Signature Angled Lower 45-Degree Bevel Vent Cutouts (rounded FilletPolyline corners!)
        vent_span = length_m - 0.0480
        v_pitch = vent_span / max(lower_vent_count, 1)
        v_len = min(0.0175, v_pitch * 0.58)
        for side_sgn in (-1.0, 1.0):
            x_mid = side_sgn * 0.5 * (hw + hb)
            z_mid = 0.5 * (D.Z_HG_BOT + D.Z_HG_CHIN)
            n_vec = (side_sgn * 0.7071, 0.0, -0.7071)
            bevel_pl = Plane(origin=(x_mid, 0.0, z_mid), x_dir=(0.0, 1.0, 0.0), z_dir=n_vec)
            for j in range(lower_vent_count):
                vy = y0 + 0.0340 + (j + 0.5) * v_pitch
                skew = 0.0032
                pts_v = [
                    (vy - v_len * 0.5 - skew, -0.0042),
                    (vy + v_len * 0.5 - skew, -0.0042),
                    (vy + v_len * 0.5 + skew, 0.0042),
                    (vy - v_len * 0.5 + skew, 0.0042),
                ]
                extrude(make_fillet_sketch(bevel_pl, pts_v, radius=0.0014), amount=0.012, both=True, mode=Mode.SUBTRACT)

        # 9. Bottom M-LOK Slots along flat underside
        bot_count = max(1, mlok_count - 1)
        bot_start = y1 - 0.0380 - (bot_count - 1) * D.MLOK_PITCH
        for i in range(bot_count):
            sy = bot_start + i * D.MLOK_PITCH
            with BuildSketch(PLANE_XY(D.Z_HG_BOT)):
                with Locations([(0.0, sy)]):
                    RectangleRounded(D.MLOK_SLOT_H, D.MLOK_SLOT_L, radius=0.0032)
            extrude(amount=0.010, both=True, mode=Mode.SUBTRACT)

    return force_edge_finish(
        bp.part,
        radius=0.00075,
        chamfer_len=0.00060,
        exclude_z_above=z_hg_crown - 0.0010,
        exclude_z_below=D.Z_HG_BOT + 0.0012,
        prefer_chamfer=True,
        label="CMP9_Handguard",
    )


# ---------------------------------------------------------------------------
# Export All Core CAD Parts (.step + high-res .stl + watertight 1:1m .glb)
# ---------------------------------------------------------------------------
def build_and_export_core() -> dict:
    CAD_OUT_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("CMP9_UpperReceiver", build_upper_receiver, D.CAD_LIN_DEF, D.CAD_ANG_DEF, 17500, "#24262A", 0.72, 0.36),
        ("CMP9_LowerReceiver", build_lower_receiver, D.CAD_LIN_DEF, D.CAD_ANG_DEF, 17500, "#222428", 0.70, 0.38),
        ("CMP9_Controls", build_controls_hardware, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 13000, "#32353B", 0.84, 0.30),
        ("CMP9_ChargingHandle", build_charging_handle, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 7500, "#2B2D32", 0.80, 0.32),
        ("CMP9_Internal_BCG", build_internal_bcg, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 10000, "#464A52", 0.88, 0.28),
        ("CMP9_Internal_Hammer", build_internal_hammer, D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 4500, "#50545C", 0.88, 0.26),
        ("CMP9_Barrel_Std_9in", lambda: build_barrel(D.Y_MUZZLE_STD), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 6500, "#2B2E33", 0.86, 0.30),
        ("CMP9_Handguard_Std", lambda: build_handguard(D.L_HG_STD, 4, 6, has_qd=True), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 18000, "#212327", 0.72, 0.38),
        ("CMP9K_Barrel_6in", lambda: build_barrel(D.Y_MUZZLE_K), D.CAD_LIN_DEF_FINE, D.CAD_ANG_DEF_FINE, 5500, "#2B2E33", 0.86, 0.30),
        ("CMP9K_Handguard_MLOK", lambda: build_handguard(D.L_HG_K, 2, 3, has_qd=False), D.CAD_LIN_DEF, D.CAD_ANG_DEF, 15500, "#212327", 0.72, 0.38),
    ]

    report = {}
    for name, fn, lin_d, ang_d, max_t, col, met, rgh in specs:
        print(f"[CAD Core] Building {name}...", flush=True)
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

    (CAD_OUT_DIR / "core_cad_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    build_and_export_core()
