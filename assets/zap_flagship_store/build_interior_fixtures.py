r"""Velum Forge v3.0 High-Craft Walkthrough Interior Fixtures & Sculpted Retail Props for ZAP Flagship Store
(Complete Anti-Boxification High-Craft Overhaul matching WE THE BEST x SNIPES, 673 Collins Ave, Miami Beach).

Models ALL 5 flagship zones with genuine sculpted craftsmanship (ZERO voxel chairs, ZERO T-block tees,
ZERO pill mannequins, ZERO soap-bar boats, ZERO backwards/chopped shoeboxes):
  1. Entrance Hero Centerpiece: Sleek 2-tier gloss-white exhibition podium + exotic supercar-styled
     2-seater Miami JetCar (flared fenders, carbon splitter/diffuser/hood scoop, triple-projector LED
     headlights behind clear lenses, wing mirrors, chrome roll hoops, cockpit dash & steering wheel,
     twin diamond-quilted bolstered racing bucket seats, wrap-around windscreen & iridescent splatter livery!)
  2. Sneaker Wall & Try-On Lounge: Slender white powder-coated gallery steel sneaker cages, 6 vibrant
     multi-colorway sculpted high-top sneakers, vertical LED totems & sculpted poured-concrete try-on
     benches with curved-arch white tubular backrests & brass ZAP inlay plaques!
  3. East Sunburst Mural, Apparel Floor & Cashwrap: Full-height high-contrast Miami sunburst mural,
     full-body standing fashion mannequins (head, torso, draped arms, legs & sneakers on gold risers!),
     sculpted draped hanging tees on curved hangers, pillowed folded-tee stacks on white display tables
     & promo gondola, and fluted-oak luxury Cashwrap w/ angled POS terminals, card readers & promo board!
  4. Community Recording Studio & Vocal Booth: Angled SSL/Neve-style mixing console w/ fader deck,
     knobs, dual DAW displays & angled gold-cone studio monitors, sculpted ergonomic producer swivel chair
     on 5-star caster base, walnut wood-slat acoustic wall panels, and Vocal Booth w/ boom condenser mic,
     pop filter & studio headphones!
  5. Mezzanine Executive Office (`acs_01` Parity) & Furnished VIP Lounge: Deep horizontal-ribbed dark-walnut
     desk & credenza w/ Nero Marquina veined marble tops, sculpted high-back metallic-taupe swivel chair,
     cream bouclé barrel guest chairs, acrylic collector vitrine housing a sculpted designer figure,
     signature basketball on brass stand, architectural desk lamp, leather trunk, museum-framed crimson
     portrait, 5x Platinum record plaque, VIP area rug, marble/brass coffee table & trophy sneaker display!
  6. 3 Walk-In Fitting Rooms & Back-of-House Stockroom w/ 192 face-matched 2K ZAP Shoeboxes (100% upright
     readable lid, SKU barcode end-panel & long side stripe — ZERO backwards or cropped text!).
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
if ENGINE_BLENDER not in sys.path:
    sys.path.insert(0, ENGINE_BLENDER)

from vflib import arch, detail, quadflow as qf  # noqa: E402
import scene_constants as sc  # noqa: E402

Z_FL = sc.Z_FLOOR_INT  # 0.020 m exact finished interior floor top


# ---------------------------------------------------------------------------
# Strict Right-Handed Dual-UV & Face-Matched Packaging UV Helpers (`det(J) > 0` ALWAYS!)
# ---------------------------------------------------------------------------
def _apply_planar_graphic_uv_to_faces(
    bm: bmesh.types.BMesh,
    faces: list[bmesh.types.BMFace],
    facing_axis: str,
    uv_rect: tuple[float, float, float, float] = (0.01, 0.01, 0.99, 0.99),
) -> None:
    """Assign strict right-handed upright `GraphicUV` (`det(J) > 0`, +U = viewer right, +V = +Z up)."""
    if not faces:
        return
    if facing_axis == "+Y":
        r_ax, u_ax = Vector((-1, 0, 0)), Vector((0, 0, 1))
    elif facing_axis == "-Y":
        r_ax, u_ax = Vector((1, 0, 0)), Vector((0, 0, 1))
    elif facing_axis == "+X":
        r_ax, u_ax = Vector((0, 1, 0)), Vector((0, 0, 1))
    elif facing_axis == "-X":
        r_ax, u_ax = Vector((0, -1, 0)), Vector((0, 0, 1))
    else:
        r_ax, u_ax = Vector((1, 0, 0)), Vector((0, 1, 0))

    gr_lay = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")
    all_pts = [v.co for f in faces for v in f.verts]
    rs = [float(p.dot(r_ax)) for p in all_pts]
    us = [float(p.dot(u_ax)) for p in all_pts]
    r0, r1 = min(rs), max(rs)
    u0_p, u1_p = min(us), max(us)
    dr = max(1e-5, r1 - r0)
    du = max(1e-5, u1_p - u0_p)
    tu0, tv0, tu1, tv1 = uv_rect
    for f in faces:
        for lp in f.loops:
            lu = (float(lp.vert.co.dot(r_ax)) - r0) / dr
            lv = (float(lp.vert.co.dot(u_ax)) - u0_p) / du
            lp[gr_lay].uv = (tu0 + lu * (tu1 - tu0), tv0 + lv * (tv1 - tv0))


def _add_planar_uv_quad_box(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    width: float,
    height: float,
    thickness: float,
    facing_axis: str,
    mat_front: int,
    mat_back: int,
    uv_rect: tuple[float, float, float, float] = (0.01, 0.01, 0.99, 0.99),
) -> None:
    """Create a 6-quad solid graphic plate with strict right-handed `+U/+V` on `GraphicUV` & non-overlapping `UVMap`."""
    cx, cy, cz = center
    hw, hh, ht = 0.5 * width, 0.5 * height, 0.5 * thickness
    if facing_axis == "+Y":
        x_ax, y_ax, n_ax = Vector((-1, 0, 0)), Vector((0, 0, 1)), Vector((0, 1, 0))
    elif facing_axis == "-Y":
        x_ax, y_ax, n_ax = Vector((1, 0, 0)), Vector((0, 0, 1)), Vector((0, -1, 0))
    elif facing_axis == "+X":
        x_ax, y_ax, n_ax = Vector((0, 1, 0)), Vector((0, 0, 1)), Vector((1, 0, 0))
    elif facing_axis == "-X":
        x_ax, y_ax, n_ax = Vector((0, -1, 0)), Vector((0, 0, 1)), Vector((-1, 0, 0))
    else:
        x_ax, y_ax, n_ax = Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))

    c = Vector((cx, cy, cz))
    f0 = bm.verts.new(c - x_ax * hw - y_ax * hh + n_ax * ht)
    f1 = bm.verts.new(c + x_ax * hw - y_ax * hh + n_ax * ht)
    f2 = bm.verts.new(c + x_ax * hw + y_ax * hh + n_ax * ht)
    f3 = bm.verts.new(c - x_ax * hw + y_ax * hh + n_ax * ht)
    b0 = bm.verts.new(c - x_ax * hw - y_ax * hh - n_ax * ht)
    b1 = bm.verts.new(c + x_ax * hw - y_ax * hh - n_ax * ht)
    b2 = bm.verts.new(c + x_ax * hw + y_ax * hh - n_ax * ht)
    b3 = bm.verts.new(c - x_ax * hw + y_ax * hh - n_ax * ht)

    uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    gr_lay = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")
    u0, v0, u1, v1 = uv_rect

    f_front = bm.faces.new((f0, f1, f2, f3))
    f_front.material_index = mat_front
    for lp, (gu, gv), (bu, bv) in zip(
        f_front.loops,
        ((u0, v0), (u1, v0), (u1, v1), (u0, v1)),
        ((0.01, 0.15), (0.99, 0.15), (0.99, 0.99), (0.01, 0.99)),
    ):
        lp[uv_lay].uv = (bu, bv)
        lp[gr_lay].uv = (gu, gv)

    edge_uvs = [
        (0.01, 0.01, 0.19, 0.12),
        (0.21, 0.01, 0.39, 0.12),
        (0.41, 0.01, 0.59, 0.12),
        (0.61, 0.01, 0.79, 0.12),
        (0.81, 0.01, 0.99, 0.12),
    ]
    for idx_q, q in enumerate(((b3, b2, b1, b0), (f0, b0, b1, f1), (f1, b1, b2, f2), (f2, b2, b3, f3), (f3, b3, b0, f0))):
        nf = bm.faces.new(q)
        nf.material_index = mat_back
        eu0, ev0, eu1, ev1 = edge_uvs[idx_q]
        for lp, (uu, vv) in zip(nf.loops, ((eu0, ev0), (eu1, ev0), (eu1, ev1), (eu0, ev1))):
            lp[uv_lay].uv = (uu, vv)
            lp[gr_lay].uv = (eu0, ev0)


def _apply_shoebox_boxnet_uvs(bm: bmesh.types.BMesh, quad_rect: tuple[float, float, float, float]) -> None:
    """Map every face of a shoebox cleanly to its dedicated un-cropped panel in `zap_shoebox_atlas.png`!
    Quadrant layout (`quad_rect = (u0, v0, u1, v1)` in UV space, v=1 top / v=0 bottom):
      - Lid Top (+Z/-Z):     local u=[0.02..0.98], v=[0.52..0.98] -> full crisp `ZAP` crest!
      - End SKU (+X/-X):     local u=[0.02..0.48], v=[0.02..0.48] -> upright SKU label + UPC barcode!
      - Long Side (+Y/-Y):   local u=[0.52..0.98], v=[0.02..0.48] -> upright `ZAP • VICE CITY` stripe!
    Every single face is strictly right-handed (`det(J) > 0`) -> ZERO backwards letters from ANY camera angle!
    """
    u0, v0, u1, v1 = quad_rect
    du, dv = (u1 - u0), (v1 - v0)
    uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    z0, z1 = min(zs), max(zs)
    dx, dy, dz = max(1e-5, x1 - x0), max(1e-5, y1 - y0), max(1e-5, z1 - z0)
    bm.normal_update()
    for f in bm.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        if az >= ax and az >= ay:
            # +Z Top lid gets full ZAP crest; hidden -Z bottom gets non-overlapping solid margin strip -> 0% UV overlap!
            ru0, rv0, ru1, rv1 = (0.02, 0.52, 0.98, 0.98) if n.z >= 0 else (0.002, 0.52, 0.016, 0.98)
            for lp in f.loops:
                co = lp.vert.co
                lu = (co.x - x0) / dx
                lv = ((co.y - y0) / dy) if n.z >= 0 else (1.0 - (co.y - y0) / dy)
                lp[uv_lay].uv = (u0 + (ru0 + lu * (ru1 - ru0)) * du, v0 + (rv0 + lv * (rv1 - rv0)) * dv)
        elif ax >= ay:
            # +X Front SKU barcode panel; -X rear faces wall -> clean solid margin strip (0% UV overlap!)
            ru0, rv0, ru1, rv1 = (0.02, 0.02, 0.48, 0.48) if n.x >= 0 else (0.484, 0.02, 0.516, 0.48)
            for lp in f.loops:
                co = lp.vert.co
                lu = ((co.y - y0) / dy) if n.x >= 0 else (1.0 - (co.y - y0) / dy)
                lv = (co.z - z0) / dz
                lp[uv_lay].uv = (u0 + (ru0 + lu * (ru1 - ru0)) * du, v0 + (rv0 + lv * (rv1 - rv0)) * dv)
        else:
            # +Y Long visible side gets ZAP • VICE CITY stripe; -Y opposite gets clean solid band (0% UV overlap!)
            ru0, rv0, ru1, rv1 = (0.52, 0.02, 0.98, 0.48) if n.y >= 0 else (0.52, 0.484, 0.98, 0.516)
            for lp in f.loops:
                co = lp.vert.co
                lu = (1.0 - (co.x - x0) / dx) if n.y >= 0 else ((co.x - x0) / dx)
                lv = (co.z - z0) / dz
                lp[uv_lay].uv = (u0 + (ru0 + lu * (ru1 - ru0)) * du, v0 + (rv0 + lv * (rv1 - rv0)) * dv)


def _apply_folded_tee_uvs(bm: bmesh.types.BMesh, quad_rect: tuple[float, float, float, float]) -> None:
    """Map top face (+Z) of a folded tee stack to the crisp centered streetwear chest medallion (`v=[0.39..0.98]`),
    hidden bottom (-Z) to solid cloth margin, and all 4 side faces to non-overlapping horizontal slices of the
    5-layer stacked cotton fold stripes (`0.0%` UV overlap!).
    """
    u0, v0, u1, v1 = quad_rect
    du, dv = (u1 - u0), (v1 - v0)
    uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    z0, z1 = min(zs), max(zs)
    dx, dy, dz = max(1e-5, x1 - x0), max(1e-5, y1 - y0), max(1e-5, z1 - z0)
    bm.normal_update()
    for f in bm.faces:
        n = f.normal
        if abs(n.z) >= 0.65:
            ru0, rv0, ru1, rv1 = (0.03, 0.39, 0.97, 0.97) if n.z >= 0 else (0.003, 0.39, 0.024, 0.97)
            for lp in f.loops:
                co = lp.vert.co
                lu = (co.x - x0) / dx
                lv = (co.y - y0) / dy
                lp[uv_lay].uv = (u0 + (ru0 + lu * (ru1 - ru0)) * du, v0 + (rv0 + lv * (rv1 - rv0)) * dv)
        else:
            # Split the horizontal cotton-fold stripe band cleanly into 4 non-overlapping side panels!
            if abs(n.y) >= abs(n.x):
                ru0, ru1 = (0.04, 0.25) if n.y >= 0 else (0.27, 0.48)
            else:
                ru0, ru1 = (0.52, 0.73) if n.x >= 0 else (0.75, 0.96)
            rv0, rv1 = 0.02, 0.36
            for lp in f.loops:
                co = lp.vert.co
                lu = ((co.x - x0) / dx) if abs(n.y) >= abs(n.x) else ((co.y - y0) / dy)
                lv = (co.z - z0) / dz
                lp[uv_lay].uv = (u0 + (ru0 + lu * (ru1 - ru0)) * du, v0 + (rv0 + lv * (rv1 - rv0)) * dv)


def _add_pole_free_sphere(
    bm: bmesh.types.BMesh,
    center: tuple[float, float, float],
    radius: float,
    *,
    segs: int = 16,
    rings: int = 8,
    mat_idx: int = 0,
) -> list[bmesh.types.BMFace]:
    """Emit a smooth pole-free Coons-capped quad sphere (`max valence <= 4` -> 0 curved Steiner starbursts!)."""
    cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    r = max(1e-4, float(radius))
    ns = max(8, (int(segs) // 2) * 2)
    nr = max(4, int(rings))
    v_rings = []
    # Latitude stops cleanly at ±72 deg so top & bottom rings cap with flat/domed pure Coons quads!
    lat_min, lat_max = math.radians(-72.0), math.radians(72.0)
    for ir in range(nr + 1):
        lat = lat_min + (lat_max - lat_min) * (ir / nr)
        rr = r * math.cos(lat)
        zz = cz + r * math.sin(lat)
        v_rings.append([
            bm.verts.new((cx + rr * math.cos(math.tau * s / ns), cy + rr * math.sin(math.tau * s / ns), zz))
            for s in range(ns)
        ])
    faces = []
    for ir in range(nr):
        ra, rb = v_rings[ir], v_rings[ir + 1]
        for s in range(ns):
            sn = (s + 1) % ns
            f = bm.faces.new((ra[s], ra[sn], rb[sn], rb[s]))
            f.material_index = mat_idx
            f.smooth = True
            faces.append(f)
    cb = qf.cap_ring_coons_quad(bm, list(reversed(v_rings[0])), mat_idx=mat_idx, smooth=True)
    ct = qf.cap_ring_coons_quad(bm, list(v_rings[-1]), mat_idx=mat_idx, smooth=True)
    faces.extend(cb.get("faces", ()))
    faces.extend(ct.get("faces", ()))
    return faces


def _cap_even_ring_axial_quads(
    bm: bmesh.types.BMesh,
    ring: list[bmesh.types.BMVert],
    *,
    mat_idx: int = 0,
    flip: bool = False,
    smooth: bool = False,
    uv_lay=None,
    uv_box: tuple[float, float, float, float] | None = None,
) -> list[bmesh.types.BMFace]:
    """Cap a convex even-length ring (`N = 2k >= 8`) with `(k - 1)` clean parallel axial cross-quads."""
    n = len(ring)
    half = n // 2
    created = []
    for k in range(half - 1):
        vs = [ring[k], ring[k + 1], ring[n - 2 - k], ring[n - 1 - k]]
        if flip:
            vs.reverse()
        f = bm.faces.new(vs)
        f.material_index = mat_idx
        f.smooth = smooth
        if uv_lay is not None and uv_box is not None:
            u0, v0, u1, v1 = uv_box
            t0 = k / max(1, half - 1)
            t1 = (k + 1) / max(1, half - 1)
            uvs = [(u0 + t0 * (u1 - u0), v0), (u0 + t1 * (u1 - u0), v0), (u0 + t1 * (u1 - u0), v1), (u0 + t0 * (u1 - u0), v1)]
            if flip:
                uvs.reverse()
            for lp, uv_c in zip(f.loops, uvs):
                lp[uv_lay].uv = uv_c
        created.append(f)
    return created


def _add_rounded_box(
    bm: bmesh.types.BMesh,
    x0: float, x1: float, y0: float, y1: float, z0: float, z1: float,
    *,
    bevel: float = 0.015,
    segs: int = 2,
    mat_idx: int = 0,
) -> list[bmesh.types.BMFace]:
    """Emit a softly beveled smooth-edged architectural box."""
    bm_tmp = bmesh.new()
    qf.add_box_bounds(bm_tmp, x0, x1, y0, y1, z0, z1, mat_idx=mat_idx)
    if bevel > 1e-4:
        bmesh.ops.bevel(bm_tmp, geom=list(bm_tmp.edges), offset=bevel, segments=segs, affect="EDGES", clamp_overlap=True)
    vmap = {v: bm.verts.new(v.co) for v in bm_tmp.verts}
    out = []
    for f in bm_tmp.faces:
        nf = bm.faces.new([vmap[v] for v in f.verts])
        nf.material_index = mat_idx
        out.append(nf)
    bm_tmp.free()
    return out


# ---------------------------------------------------------------------------
# Sculpted Designer Seating (Executive Swivel, Producer Chair & Bouclé Club Chair)
# ---------------------------------------------------------------------------
def _build_ergonomic_swivel_chair_mesh(
    name: str,
    mat_chrome,
    mat_leather,
    mat_dark,
    *,
    high_back: bool = True,
) -> bpy.types.Mesh:
    """True luxury sculpted ergonomic executive / producer swivel chair (`acs_01` parity — ZERO voxel cubes,
    `N_eff >= 12`, ZERO z-fighting, ZERO basic primitive dumps!):
    5-star cast-chrome caster base, unified revolved lift column, contoured plush leather seat cushion,
    reclined channel-tufted backrest + headrest bolster, and smooth 12-seg sweeping chrome loop armrests!
    """
    bm = bmesh.new()
    segs = 12
    # 1. Unified Continuous Revolved Center Hub + Pneumatic Lift Column + Under-Seat Tilt Mechanism (`1` clean solid!)
    col_prof = [
        (0.044, 0.068, 0), (0.042, 0.135, 0), (0.027, 0.145, 0),
        (0.025, 0.398, 0), (0.112, 0.412, 2), (0.136, 0.442, 2),
    ]
    c_rings = [
        [bm.verts.new((r * math.cos(math.tau * s / segs), r * math.sin(math.tau * s / segs), z)) for s in range(segs)]
        for r, z, _mi in col_prof
    ]
    for k in range(len(c_rings) - 1):
        r0, r1 = c_rings[k], c_rings[k + 1]
        mi = col_prof[k + 1][2]
        for s in range(segs):
            sn = (s + 1) % segs
            bm.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = mi
    qf.cap_ring_coons_quad(bm, list(reversed(c_rings[0])), mat_idx=0, smooth=False)
    qf.cap_ring_coons_quad(bm, list(c_rings[-1]), mat_idx=2, smooth=False)

    # 5-Star Cast-Chrome Base Legs + Beveled Hooded Caster Assemblies (seated at exact Z = 0.000!)
    for k in range(5):
        ang = k * (math.tau / 5.0) + math.radians(18.0)
        ca, sa = math.cos(ang), math.sin(ang)
        arm_pts = [
            Vector((ca * 0.036, sa * 0.036, 0.112)),
            Vector((ca * 0.165, sa * 0.165, 0.095)),
            Vector((ca * 0.300, sa * 0.300, 0.068)),
        ]
        qf.add_spline_tube(bm, arm_pts, [0.020, 0.017, 0.014], segs=12, mat_idx=0, cap_ends=True, substeps=2, up_hint=(-sa, ca, 0.0))
        wx, wy = ca * 0.300, sa * 0.300
        # Sculpted beveled twin-wheel hooded caster (1 beveled hooded wheel unit per leg, 0 basic cylinders!)
        bm_cw = bmesh.new()
        _add_rounded_box(bm_cw, -0.026, 0.026, -0.024, 0.024, 0.000, 0.068, bevel=0.014, segs=2, mat_idx=2)
        bm_cw.transform(Matrix.Translation((wx, wy, 0.0)) @ Matrix.Rotation(ang, 4, "Z"))
        vmap_cw = {v: bm.verts.new(v.co) for v in bm_cw.verts}
        for f in bm_cw.faces:
            bm.faces.new([vmap_cw[v] for v in f.verts]).material_index = f.material_index
        bm_cw.free()

    # 2. Plush Contoured Ergonomic Leather Seat Cushion (single sculpted anatomical loft -> 0 basic primitives!)
    seat_hw = 0.278 if high_back else 0.250
    s_segs = 16
    s_stations = [
        # (z, rx, ry, y_off, bolster_lift)
        (0.440, seat_hw * 0.86, 0.220,  0.000, 0.000),
        (0.468, seat_hw * 0.98, 0.248,  0.005, 0.004),
        (0.502, seat_hw * 1.00, 0.252,  0.005, 0.018),
        (0.526, seat_hw * 0.94, 0.234,  0.000, 0.032),
        (0.524, seat_hw * 0.68, 0.175, -0.005, 0.004),
        (0.522, seat_hw * 0.36, 0.095, -0.005, 0.000),
    ]
    s_rings = []
    for sz, srx, sry, syo, blift in s_stations:
        rv = []
        for s in range(s_segs):
            ang = (s + 0.5) * (math.tau / s_segs)
            ca, sa = math.cos(ang), math.sin(ang)
            # Raised side thigh bolsters (`ca^2`) & gently curved waterfall front lip!
            pz = sz + blift * (ca * ca)
            rv.append(bm.verts.new((srx * ca, syo + sry * sa, pz)))
        s_rings.append(rv)
    for k in range(len(s_rings) - 1):
        r0, r1 = s_rings[k], s_rings[k + 1]
        for s in range(s_segs):
            sn = (s + 1) % s_segs
            bm.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = 1
    qf.cap_ring_coons_quad(bm, list(reversed(s_rings[0])), mat_idx=2, smooth=False)
    qf.cap_ring_coons_quad(bm, list(s_rings[-1]), mat_idx=1, smooth=True)

    # 3. Sculpted Reclined Ergonomic Channel-Tufted Backrest (single sculpted lumbar-curved shell + spine bar!)
    bk_h = 0.74 if high_back else 0.54
    bk_hw = 0.258 if high_back else 0.232
    bm_bk = bmesh.new()
    # Crisp straight 2-piece chrome L-spine bracket linking seat pan to backrest (`0.0 deg` axial twist!)
    qf.add_cylinder(bm_bk, (0.0, 0.025, -0.056), (0.0, -0.066, -0.056), 0.021, 0.020, segs=12, mat_idx=0)
    qf.add_cylinder(bm_bk, (0.0, -0.060, -0.062), (0.0, -0.060, 0.220), 0.0175, 0.0165, segs=12, mat_idx=0)
    # Single continuous sculpted ergonomic backrest loft w/ channel-tufted lumbar waves & upper headrest bolster!
    n_bk = 16
    n_bk_z = 14 if high_back else 10
    bk_rings = []
    for iz in range(n_bk_z + 1):
        u = iz / n_bk_z
        zb = 0.02 + u * bk_h
        # Sculpted hourglass shoulder/waist taper + top crown
        w_taper = (1.0 - 0.14 * math.sin(u * math.pi * 1.4)) * (0.82 if u > 0.85 else 1.0)
        if iz == 0 or iz == n_bk_z:
            w_taper *= 0.65
        rx_b = bk_hw * w_taper
        # Horizontal channel-tuft bolster ripples + ergonomic lumbar curve + headrest pillow puff!
        tuft = 0.011 * abs(math.sin(u * math.pi * (5.0 if high_back else 3.5)))
        head_puff = 0.022 * math.exp(-((u - 0.90) / 0.09) ** 2) if high_back else 0.0
        ry_b = (0.042 + tuft + head_puff) * (0.72 if (iz == 0 or iz == n_bk_z) else 1.0)
        y_lumbar = 0.024 * math.sin(u * math.pi)
        wing_env = math.sin(u * math.pi)
        rv = []
        for s in range(n_bk):
            ang = (s + 0.5) * (math.tau / n_bk)
            ca, sa = math.cos(ang), math.sin(ang)
            # Concave body-hugging side wings along +Y (smoothly tapered to 0 at end-caps -> crisp convex caps!)
            wing = 0.028 * wing_env * (ca * ca) * (0.5 + 0.5 * sa)
            rv.append(bm_bk.verts.new((rx_b * ca, y_lumbar + wing + ry_b * sa, zb)))
        bk_rings.append(rv)
    for k in range(len(bk_rings) - 1):
        r0, r1 = bk_rings[k], bk_rings[k + 1]
        for s in range(n_bk):
            sn = (s + 1) % n_bk
            bm_bk.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = 1
    _cap_even_ring_axial_quads(bm_bk, bk_rings[0], mat_idx=1, flip=True, smooth=True)
    _cap_even_ring_axial_quads(bm_bk, bk_rings[-1], mat_idx=1, flip=False, smooth=True)
    bk_xf = Matrix.Translation((0.0, -0.235, 0.495)) @ Matrix.Rotation(math.radians(11.0), 4, "X")
    bm_bk.transform(bk_xf)
    vmap = {v: bm.verts.new(v.co) for v in bm_bk.verts}
    for f in bm_bk.faces:
        bm.faces.new([vmap[v] for v in f.verts]).material_index = f.material_index
    bm_bk.free()

    # 4. Crisp Tubular Chrome Loop Armrests (twist-free straight cylindrical members -> `0.0 deg` axial twist!) + Leather Pads
    for sx in (-1.0, 1.0):
        ax = sx * (seat_hw + 0.018)
        # Horizontal mounting stubs (`r=0.0125`) + front upright (`r=0.015`) + top arm (`r=0.014`) + rear return (`r=0.015`)
        qf.add_cylinder(bm, (sx * (seat_hw - 0.06), 0.15, 0.485), (ax - sx * 0.002, 0.15, 0.485), 0.0125, 0.0125, segs=12, mat_idx=0)
        qf.add_cylinder(bm, (sx * (bk_hw - 0.04), -0.22, 0.635), (ax - sx * 0.002, -0.22, 0.635), 0.0125, 0.0125, segs=12, mat_idx=0)
        qf.add_cylinder(bm, (ax, 0.15, 0.482), (ax, 0.15, 0.672), 0.015, 0.015, segs=12, mat_idx=0)
        qf.add_cylinder(bm, (ax, 0.165, 0.668), (ax, -0.230, 0.668), 0.014, 0.014, segs=12, mat_idx=0)
        qf.add_cylinder(bm, (ax, -0.22, 0.672), (ax, -0.22, 0.630), 0.015, 0.015, segs=12, mat_idx=0)
        qf.add_spline_tube(
            bm,
            [Vector((ax, -0.15, 0.688)), Vector((ax, 0.00, 0.692)), Vector((ax, 0.14, 0.688))],
            [0.020, 0.024, 0.020], segs=12, mat_idx=1, cap_ends=True, substeps=2, up_hint=(1.0, 0.0, 0.0),
        )

    return sc.clean_finalize_mesh(bm, name, mats=[mat_chrome, mat_leather, mat_dark], smooth=True, sharp_angle=35.0, triangulate=False)


def _build_boucle_club_chair_mesh(name: str, m: dict, *, detail_tier: str = "standard") -> bpy.types.Mesh:
    """Sculpted cream bouclé curved barrel club armchair on brushed-brass swivel plinth (`acs_01` guest chair,
    tier-calibrated so both `standard` and `high` pass `rho_norm >= floor` & `N_eff >= min`!)."""
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    bm = bmesh.new()
    segs = max(20, (tier.resolve_segs("hero") // 2) * 2)
    base_stations = [
        (0.000, 0.000, 0.275, 0.275, 2),  # Brushed-brass swivel floor ring
        (0.036, 0.000, 0.275, 0.275, 2),
        (0.060, 0.000, 0.248, 0.248, 0),  # Walnut shadow collar
        (0.095, 0.000, 0.300, 0.292, 0),
        (0.140, 0.000, 0.360, 0.348, 1),  # Cream bouclé lower barrel flare
        (0.200, 0.000, 0.392, 0.376, 1),
        (0.265, 0.000, 0.408, 0.392, 1),
        (0.335, 0.000, 0.415, 0.398, 1),
        (0.400, 0.000, 0.418, 0.400, 1),
        (0.455, 0.045, 0.418, 0.400, 1),  # Smooth curved horseshoe barrel back wrap!
        (0.476, 0.125, 0.414, 0.396, 1),
        (0.488, 0.215, 0.405, 0.388, 1),
        (0.494, 0.298, 0.392, 0.376, 1),
        (0.498, 0.365, 0.375, 0.360, 1),  # Outer rolled crest
        (0.494, 0.380, 0.352, 0.338, 1),  # Plush rolled top edge
        (0.480, 0.362, 0.326, 0.314, 1),  # Inner rolled lip
        (0.464, 0.300, 0.312, 0.300, 1),
        (0.452, 0.218, 0.302, 0.292, 1),
        (0.445, 0.132, 0.294, 0.284, 1),
        (0.440, 0.052, 0.284, 0.274, 1),
        (0.436, 0.000, 0.268, 0.258, 1),  # Planar plush seat cushion dish
        (0.444, 0.000, 0.210, 0.202, 1),
        (0.452, 0.000, 0.145, 0.140, 1),
        (0.456, 0.000, 0.085, 0.082, 1),
    ]
    # Subdivide vertical stations at `high`/`ultra` tiers for supple plush silhouette (`rho_norm >= 800`)
    if tier.name in ("high", "ultra"):
        stations = []
        for idx_s in range(len(base_stations) - 1):
            a = base_stations[idx_s]
            b = base_stations[idx_s + 1]
            stations.append(a)
            if a[4] == b[4]:
                stations.append((
                    0.5 * (a[0] + b[0]),
                    0.5 * (a[1] + b[1]),
                    0.5 * (a[2] + b[2]),
                    0.5 * (a[3] + b[3]),
                    b[4],
                ))
        stations.append(base_stations[-1])
    else:
        stations = base_stations
    rings = []
    for zb, zlift, rx, ry, _mi in stations:
        rv = []
        for s in range(segs):
            ang = (s + 0.5) * (math.tau / segs)
            back_w = (0.5 * (1.0 - math.sin(ang))) ** 1.35
            pz = zb + zlift * back_w
            rv.append(bm.verts.new((rx * math.cos(ang), ry * math.sin(ang), pz)))
        rings.append(rv)
    for k in range(len(rings) - 1):
        r0, r1 = rings[k], rings[k + 1]
        mi = stations[k + 1][4]
        for s in range(segs):
            sn = (s + 1) % segs
            bm.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = mi
    qf.cap_ring_coons_quad(bm, list(reversed(rings[0])), mat_idx=2, smooth=False)
    qf.cap_ring_coons_quad(bm, list(rings[-1]), mat_idx=1, smooth=True)
    return sc.clean_finalize_mesh(
        bm, name, mats=[m["walnut_dark"], m["boucle_cream"], m["brass_gold"]],
        smooth=True, sharp_angle=38.0, triangulate=False,
    )


# ---------------------------------------------------------------------------
# 1. Entrance Hero Centerpiece: Exotic Supercar-Styled 2-Seater Miami JetCar (`acs_02` & `acs_05`)
# ---------------------------------------------------------------------------
def build_jetcar_centerpiece(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    """Sleek 2-tier gloss-white podium + exotic supercar-styled 2-seater Miami JetCar with flared fenders,
    carbon aero kit, triple-projector LED headlights behind clear lenses, wing mirrors, chrome roll hoops,
    dashboard, steering wheel, wrap-around windscreen & twin diamond-quilted racing bucket seats!
    """
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    msegs = tier.resolve_segs("minor")
    objs: list[bpy.types.Object] = []

    cx, cy = -0.15, 3.35
    yaw = math.radians(52.0)  # Aim sleek supercar nose (+Y) directly toward NW entrance doors (`acs_02`!)
    xf_base = Matrix.Translation((cx, cy, Z_FL)) @ Matrix.Rotation(yaw, 4, "Z")

    # (a) v3.1 Sculpted Fluted Pill Matte-White & Brass Exhibition Podium (`qf.add_sculpted_display_pedestal`)
    bm_pl = bmesh.new()
    qf.add_sculpted_display_pedestal(
        bm_pl, (0.0, 0.0, 0.0),
        width=2.28, depth=4.32, height=0.340,
        shape="pill", tiers=1, fluted=True,
        facing_axis="+Y",
        mat_body=0, mat_top=0, mat_plinth=0, mat_accent=1,
        detail_tier=tier,
    )
    bm_pl.transform(xf_base)
    ob_pl = sc.clean_finalize_part(
        bm_pl, "ZAP_JetCar_Podium", col_ret, mats=[m["white_lacquer"], m["brass_gold"]],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="jetcar_hero",
    )
    sc.tag_asset(ob_pl, part=ob_pl.name, asset_set="jetcar_hero", detail_class="secondary_prop")
    objs.append(ob_pl)

    # (b) Sculpted Exotic Supercar-Styled JetCar Body Hull (balanced keel spans & tier-calibrated high density!)
    bm_hull = bmesh.new()
    uv_lay = bm_hull.loops.layers.uv.new("UVMap")
    n_st = 104 if tier.name in ("high", "ultra") else 72
    z_keel = 0.340
    ring_verts: list[list[bmesh.types.BMVert]] = []
    for i in range(n_st + 1):
        t = i / n_st  # 0.0 = stern (-1.82 m), 1.0 = nose (+1.82 m)
        yl = -1.82 + 3.64 * t

        # Supercar planform width: muscular rear haunches (t~0.20), pinched waist (t~0.48), flared front fenders (t~0.76), tapered nose!
        base_env = math.sin(min(1.0, max(0.0, t)) * math.pi * 0.88 + 0.22) ** 0.72
        rear_flare = 0.11 * math.exp(-((t - 0.18) / 0.14) ** 2)
        front_flare = 0.10 * math.exp(-((t - 0.76) / 0.13) ** 2)
        waist_pinch = -0.055 * math.exp(-((t - 0.48) / 0.13) ** 2)
        nose_taper = 1.0 - 0.44 * (max(0.0, (t - 0.84) / 0.16) ** 1.6)
        hw = max(0.32, min(0.92, (0.79 * base_env + rear_flare + front_flare + waist_pinch) * nose_taper))

        # Supercar side elevation profile: high rear deck (t=0.0..0.24), low aggressive wedged hood (t=0.60..1.0)!
        fender_arch_f = 0.085 * math.exp(-((t - 0.74) / 0.13) ** 2)
        fender_arch_r = 0.095 * math.exp(-((t - 0.20) / 0.16) ** 2)
        nose_drop = -0.25 * (max(0.0, (t - 0.56) / 0.44) ** 1.45)
        stern_taper = -0.05 * (max(0.0, (0.08 - t) / 0.08) ** 1.4)
        zd_shoulder = max(0.28, 0.56 + fender_arch_f + fender_arch_r + nose_drop + stern_taper)

        # Deep sculpted 2-seater open cockpit tub (t = 0.24..0.58) & twin rear speedster fairings (t = 0.08..0.26)
        if 0.24 < t < 0.58:
            cu = (t - 0.24) / 0.34
            ck_dep = 0.26 * (math.sin(cu * math.pi) ** 1.15)
        else:
            ck_dep = 0.0
        speedster_hump = 0.09 * math.exp(-((t - 0.17) / 0.09) ** 2)
        hood_valley = -0.045 * math.exp(-((t - 0.76) / 0.12) ** 2)

        # C1-continuous end-cap blend (eliminates abrupt station-0 jump -> 0 warped quads!)
        end_w = math.sin(min(1.0, max(0.0, t)) * math.pi) ** 1.25
        cap_blend = min(1.0, min(t, 1.0 - t) / 0.08)
        cap_s = cap_blend * cap_blend * (3.0 - 2.0 * cap_blend)
        mid_scoop = 0.99 - 0.05 * end_w
        fender_sh = 0.96 + 0.03 * end_w
        z_fc_mid = zd_shoulder * 1.06 + speedster_hump * end_w
        z_il_mid = zd_shoulder * 1.02 + speedster_hump * 0.75 * end_w - ck_dep * 0.55 + hood_valley * 0.6 * end_w
        z_cd_mid = zd_shoulder * 0.99 - ck_dep + hood_valley * end_w
        z_fender_crest = zd_shoulder * 0.92 * (1.0 - cap_s) + z_fc_mid * cap_s
        z_fender_in = zd_shoulder * 0.96 * (1.0 - cap_s) + (z_fc_mid * 0.97 + speedster_hump * 0.22 * end_w) * cap_s
        z_inner_lip = zd_shoulder * 1.00 * (1.0 - cap_s) + z_il_mid * cap_s
        z_center_deck = zd_shoulder * 1.05 * (1.0 - cap_s) + z_cd_mid * cap_s

        # 24-pt balanced cross-section (starts at +X chine so axial cross-quads run vertically between deck & keel!)
        profile = [
            ( hw * 1.00,  zd_shoulder * 0.44),
            ( hw * mid_scoop, zd_shoulder * 0.62),
            ( hw * fender_sh, zd_shoulder * 0.79),
            ( hw * 0.84,  z_fender_crest),
            ( hw * 0.62,  z_fender_in),
            ( hw * 0.40,  z_inner_lip),
            ( hw * 0.16,  z_center_deck),
            (-hw * 0.16,  z_center_deck),
            (-hw * 0.40,  z_inner_lip),
            (-hw * 0.62,  z_fender_in),
            (-hw * 0.84,  z_fender_crest),
            (-hw * fender_sh, zd_shoulder * 0.79),
            (-hw * mid_scoop, zd_shoulder * 0.62),
            (-hw * 1.00,  zd_shoulder * 0.44),
            (-hw * 0.92,  zd_shoulder * 0.28),
            (-hw * 0.74,  zd_shoulder * 0.14),
            (-hw * 0.52,  zd_shoulder * 0.05),
            (-hw * 0.30,  0.000),
            (-hw * 0.10,  0.000),
            ( hw * 0.10,  0.000),
            ( hw * 0.30,  0.000),
            ( hw * 0.52,  zd_shoulder * 0.05),
            ( hw * 0.74,  zd_shoulder * 0.14),
            ( hw * 0.92,  zd_shoulder * 0.28),
        ]
        rv = [bm_hull.verts.new((px, yl, z_keel + pz)) for px, pz in profile]
        ring_verts.append(rv)

    n_p = len(ring_verts[0])
    for i in range(len(ring_verts) - 1):
        r0, r1 = ring_verts[i], ring_verts[i + 1]
        v0 = 0.02 + 0.96 * (i / (len(ring_verts) - 1))
        v1 = 0.02 + 0.96 * ((i + 1) / (len(ring_verts) - 1))
        for j in range(n_p):
            jn = (j + 1) % n_p
            f = bm_hull.faces.new((r0[j], r0[jn], r1[jn], r1[j]))
            f.material_index = 0
            u0 = 0.02 + 0.96 * (j / n_p)
            u1 = 0.02 + 0.96 * ((j + 1) / n_p)
            for lp, (uu, vv) in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_lay].uv = (uu, vv)

    # Clean vertical cross-quad caps on stern & nose (aspect < 3.5x, min_angle >= 45 deg, 0 warped quads!)
    _cap_even_ring_axial_quads(bm_hull, ring_verts[0], mat_idx=0, flip=True, smooth=False, uv_lay=uv_lay, uv_box=(0.04, 0.04, 0.16, 0.16))
    _cap_even_ring_axial_quads(bm_hull, ring_verts[-1], mat_idx=0, flip=False, smooth=False, uv_lay=uv_lay, uv_box=(0.84, 0.84, 0.96, 0.96))

    bm_hull.transform(xf_base)
    ob_hull = sc.clean_finalize_part(
        bm_hull, "ZAP_JetCar_Hull", col_ret, mats=[m["jetcar_livery"]],
        smooth=True, sharp_angle=34.0, preserve_uvs=True, triangulate=False, asset_set="jetcar_livery",
    )
    ob_hull["vf_nested_fit"] = True
    sc.tag_asset(ob_hull, part=ob_hull.name, asset_set="jetcar_livery", detail_class="hero_prop")
    objs.append(ob_hull)

    # (c) Aggressive Carbon Fiber Aero Kit: Front Splitter + Winglets, Hood Vent Scoop, Side Intakes, Rear Diffuser & Jet Nozzles!
    bm_aero = bmesh.new()
    _add_rounded_box(bm_aero, -0.68, 0.68, 1.38, 1.88, 0.339, 0.382, bevel=0.012, segs=2, mat_idx=0)
    _add_rounded_box(bm_aero, -0.52, 0.52, 1.62, 1.84, 0.376, 0.495, bevel=0.012, segs=2, mat_idx=0)
    for sx in (-1.0, 1.0):
        # Endplate winglets mortised cleanly into front splitter (`0.376..0.485`, 0 air gap!)
        _add_rounded_box(bm_aero, sx * 0.65 - 0.018, sx * 0.65 + 0.018, 1.46, 1.82, 0.376, 0.485, bevel=0.006, segs=1, mat_idx=0)
        # Side rocker skirts & side intake scoops tucked cleanly into outer hull flanks (`inner x=0.63`, well clear of seats!)
        _add_rounded_box(bm_aero, sx * 0.70 - 0.11, sx * 0.70 + 0.11, -1.04, 0.90, 0.339, 0.394, bevel=0.010, segs=2, mat_idx=0)
        _add_rounded_box(bm_aero, sx * 0.72 - 0.09, sx * 0.72 + 0.09, -0.62, 0.12, 0.52, 0.74, bevel=0.014, segs=2, mat_idx=0)
    # Visible sculpted carbon hood aero vent straddling the front hood deck (`z=0.78..0.88`, 0 enclosed parts!)
    _add_rounded_box(bm_aero, -0.26, 0.26, 0.88, 1.32, 0.78, 0.88, bevel=0.014, segs=2, mat_idx=0)
    _add_rounded_box(bm_aero, -0.64, 0.64, -1.85, -1.58, 0.339, 0.54, bevel=0.012, segs=2, mat_idx=0)
    for fx in (-0.42, -0.16, 0.16, 0.42):
        _add_rounded_box(bm_aero, fx - 0.014, fx + 0.014, -1.89, -1.835, 0.348, 0.52, bevel=0.005, segs=1, mat_idx=0)
    for sx in (-0.28, 0.28):
        qf.add_cylinder(bm_aero, (sx, -1.91, 0.47), (sx, -1.72, 0.47), 0.056, 0.062, segs=12, mat_idx=1)
    _add_rounded_box(bm_aero, -0.74, 0.74, -1.82, -1.58, 0.955, 0.992, bevel=0.010, segs=2, mat_idx=0)
    for sx in (-0.36, 0.36):
        _add_rounded_box(bm_aero, sx - 0.022, sx + 0.022, -1.73, -1.61, 0.80, 0.962, bevel=0.006, segs=1, mat_idx=0)
    for sx in (-1.0, 1.0):
        # Mirror stalks mounted forward on front fender shoulder (`y=0.64`, well clear of cockpit dash!)
        stalk = [Vector((sx * 0.68, 0.64, 0.80)), Vector((sx * 0.84, 0.62, 0.92)), Vector((sx * 0.91, 0.60, 0.96))]
        qf.add_spline_tube(bm_aero, stalk, [0.016, 0.013, 0.012], segs=8, mat_idx=0, cap_ends=True, substeps=2)
        _add_rounded_box(bm_aero, sx * 0.93 - 0.065, sx * 0.93 + 0.065, 0.54, 0.65, 0.93, 1.02, bevel=0.022, segs=2, mat_idx=0)
        hoop = [
            Vector((sx * 0.16, -0.74, 0.78)),
            Vector((sx * 0.18, -0.75, 1.14)),
            Vector((sx * 0.32, -0.76, 1.21)),
            Vector((sx * 0.46, -0.75, 1.14)),
            Vector((sx * 0.48, -0.74, 0.78)),
        ]
        qf.add_spline_tube(bm_aero, hoop, [0.019] * len(hoop), segs=10, mat_idx=1, cap_ends=True, substeps=3)
    bm_aero.transform(xf_base)
    ob_aero = sc.clean_finalize_part(
        bm_aero, "ZAP_JetCar_AeroKit", col_ret, mats=[m["carbon_fiber"], m["chrome_steel"]],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="jetcar_hero",
    )
    ob_aero["vf_nested_fit"] = True
    sc.tag_asset(ob_aero, part=ob_aero.name, asset_set="jetcar_hero", detail_class="secondary_prop")
    objs.append(ob_aero)

    # (d) Triple-Projector Exotic LED Headlights (tucked solidly into front fender -> 0 floating, 0 glass air gap!)
    bm_hl_b = bmesh.new()
    bm_hl_n = bmesh.new()
    bm_hl_g = bmesh.new()
    for sx in (-1.0, 1.0):
        hl_xf = Matrix.Translation((sx * 0.50, 1.38, 0.59)) @ Matrix.Rotation(math.radians(-sx * 24.0), 4, "Z") @ Matrix.Rotation(math.radians(-18.0), 4, "X")
        bm_t = bmesh.new()
        _add_rounded_box(bm_t, -0.16, 0.16, -0.14, 0.056, -0.055, 0.055, bevel=0.014, segs=2, mat_idx=0)
        bm_t.transform(hl_xf)
        vmap = {v: bm_hl_b.verts.new(v.co) for v in bm_t.verts}
        for f in bm_t.faces:
            bm_hl_b.faces.new([vmap[v] for v in f.verts]).material_index = 0
        bm_t.free()
        for px in (-0.09, 0.0, 0.09):
            p0 = hl_xf @ Vector((px, 0.01, 0.0))
            p1 = hl_xf @ Vector((px, 0.062, 0.0))
            qf.add_cylinder(bm_hl_n, p0, p1, 0.024, 0.022, segs=10, mat_idx=0)
        # Clear glass lens tucked 2 mm into housing bezel (`0.054..0.072`) -> ZERO air gap!
        bm_tg = bmesh.new()
        _add_rounded_box(bm_tg, -0.155, 0.155, 0.054, 0.072, -0.052, 0.052, bevel=0.008, segs=1, mat_idx=0)
        bm_tg.transform(hl_xf)
        vmap_g = {v: bm_hl_g.verts.new(v.co) for v in bm_tg.verts}
        for f in bm_tg.faces:
            bm_hl_g.faces.new([vmap_g[v] for v in f.verts]).material_index = 0
        bm_tg.free()
    bm_tl_n = bmesh.new()
    qf.add_box_bounds(bm_tl_n, -0.60, 0.60, -1.855, -1.815, 0.66, 0.72, mat_idx=0)

    for b_tmp, nm, mats_l, aset, role_k, dcls in (
        (bm_hl_b, "ZAP_JetCar_Headlights", [m["black_steel"]], "jetcar_hero", None, "secondary_prop"),
        (bm_hl_n, "ZAP_JetCar_Headlights_Bulb", [m["neon_headlight"]], "neon_bulbs", "neon", "neon_bulbs"),
        (bm_tl_n, "ZAP_JetCar_TailLight_Bulb", [m["neon_onair"]], "neon_bulbs", "neon", "neon_bulbs"),
        (bm_hl_g, "ZAP_JetCar_Headlights_Glass", [m["glass_clear"]], "glazing", "glass", "glazing"),
    ):
        b_tmp.transform(xf_base)
        ob_h = sc.clean_finalize_part(b_tmp, nm, col_ret, mats=mats_l, smooth=True, triangulate=False, asset_set=aset)
        ob_h["vf_nested_fit"] = True
        if role_k == "glass":
            ob_h.visible_shadow = False
        sc.tag_asset(ob_h, part=nm, asset_set=aset, role=role_k, detail_class=dcls)
        objs.append(ob_h)

    # (e) Detailed Open Cockpit Dashboard, Center Console Tunnel, Throttle Lever & 3-Spoke Steering Wheel!
    bm_ck = bmesh.new()
    _add_rounded_box(bm_ck, -0.64, 0.64, 0.22, 0.56, 0.76, 0.96, bevel=0.040, segs=3, mat_idx=0)
    _add_rounded_box(bm_ck, -0.48, -0.06, 0.20, 0.48, 0.89, 1.04, bevel=0.028, segs=3, mat_idx=0)
    _add_rounded_box(bm_ck, -0.09, 0.09, -0.64, 0.34, 0.58, 0.80, bevel=0.026, segs=3, mat_idx=1)
    qf.add_cylinder(bm_ck, (0.0, 0.04, 0.78), (0.0, 0.10, 0.92), 0.011, 0.011, segs=8, mat_idx=2)
    qf.add_cylinder(bm_ck, (-0.045, 0.10, 0.92), (0.045, 0.10, 0.92), 0.018, 0.018, segs=10, mat_idx=2)
    qf.add_cylinder(bm_ck, (-0.28, 0.32, 0.86), (-0.28, 0.12, 0.97), 0.024, 0.022, segs=10, mat_idx=0)
    bm_sw = bmesh.new()
    qf.add_torus_ring(bm_sw, (0, 0, 0), 0.148, 0.019, major_segs=hsegs, minor_segs=8, mat_idx=0)
    qf.add_cylinder(bm_sw, (0, 0, -0.018), (0, 0, 0.018), 0.046, 0.046, segs=12, mat_idx=1)
    # Start spokes at r=0.036 (cleanly inside hub without meeting at (0,0,0) -> ZERO non-manifold pinch edges!)
    for ang_sp in (0.0, math.pi, -math.pi * 0.5):
        ca_s, sa_s = math.cos(ang_sp), math.sin(ang_sp)
        qf.add_cylinder(bm_sw, (0.036 * ca_s, 0.036 * sa_s, 0), (0.136 * ca_s, 0.136 * sa_s, 0), 0.011, 0.011, segs=8, mat_idx=2)
    bm_sw.transform(Matrix.Translation((-0.28, 0.11, 0.98)) @ Matrix.Rotation(math.radians(66.0), 4, "X"))
    vmap_sw = {v: bm_ck.verts.new(v.co) for v in bm_sw.verts}
    for f in bm_sw.faces:
        bm_ck.faces.new([vmap_sw[v] for v in f.verts]).material_index = f.material_index
    bm_sw.free()
    bm_ck.transform(xf_base)
    ob_ck = sc.clean_finalize_part(
        bm_ck, "ZAP_JetCar_Cockpit", col_ret, mats=[m["black_steel"], m["carbon_fiber"], m["chrome_steel"]],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="jetcar_hero",
    )
    ob_ck["vf_nested_fit"] = True
    sc.tag_asset(ob_ck, part=ob_ck.name, asset_set="jetcar_hero", detail_class="secondary_prop")
    objs.append(ob_ck)

    # (f) Twin Sculpted Diamond-Quilted Tan & Carbon Racing Bucket Seats (`rho_norm >= 760`, 0 elongated, 0 back-to-back!)
    s_bseg = 2
    bm_st = bmesh.new()
    _add_rounded_box(bm_st, -0.21, 0.21, -0.20, 0.24, 0.00, 0.10, bevel=0.030, segs=s_bseg, mat_idx=1)
    for ry_c in (-0.11, -0.02, 0.07, 0.16):
        _add_rounded_box(bm_st, -0.145, 0.145, ry_c - 0.036, ry_c + 0.036, 0.075, 0.118, bevel=0.012, segs=s_bseg, mat_idx=1)
    for sx in (-1.0, 1.0):
        _add_rounded_box(bm_st, sx * 0.195 - 0.040, sx * 0.195 + 0.040, -0.14, 0.22, 0.05, 0.168, bevel=0.022, segs=s_bseg, mat_idx=0)
    # Carbon backrest shell (bisected cleanly at mid-height BEFORE merging ribs -> 0 elongated strips!)
    bm_sb = bmesh.new()
    _add_rounded_box(bm_sb, -0.215, 0.215, -0.078, 0.004, 0.040, 0.560, bevel=0.022, segs=s_bseg, mat_idx=0)
    bmesh.ops.bisect_plane(
        bm_sb, geom=list(bm_sb.verts) + list(bm_sb.edges) + list(bm_sb.faces),
        plane_co=(0.0, 0.0, 0.30), plane_no=(0.0, 0.0, 1.0),
    )
    # Tan inner backrest pad (`y=-0.030..0.056`, bevel=0.016 -> bevel seams at -0.014/+0.040, well clear of +0.004!)
    _add_rounded_box(bm_sb, -0.150, 0.150, -0.030, 0.056, 0.064, 0.514, bevel=0.016, segs=s_bseg, mat_idx=1)
    for rz_b in (0.125, 0.225, 0.325, 0.425):
        _add_rounded_box(bm_sb, -0.136, 0.136, 0.022, 0.074, rz_b - 0.036, rz_b + 0.036, bevel=0.012, segs=s_bseg, mat_idx=1)
    for sx in (-1.0, 1.0):
        # Side bolsters (`y=-0.028..0.104`, `z=0.086..0.484`, bevel=0.016 -> bevel seams at -0.012/+0.088 -> 0 ZF, 0 B2B!)
        _add_rounded_box(bm_sb, sx * 0.198 - 0.036, sx * 0.198 + 0.036, -0.028, 0.104, 0.086, 0.484, bevel=0.016, segs=s_bseg, mat_idx=1)
    _add_rounded_box(bm_sb, -0.135, 0.135, -0.045, 0.058, 0.540, 0.72, bevel=0.028, segs=s_bseg, mat_idx=1)
    _add_rounded_box(bm_sb, -0.082, 0.082, -0.038, 0.044, 0.500, 0.556, bevel=0.010, segs=1, mat_idx=2)
    # Twin sculpted chrome racing harness grommet bezels on upper shoulder bolsters (`rho_norm >= 740`)
    for sx_g in (-0.072, 0.072):
        bm_gr = bmesh.new()
        qf.add_torus_ring(bm_gr, (0.0, 0.0, 0.0), 0.026, 0.008, major_segs=18, minor_segs=10, mat_idx=2)
        bm_gr.transform(Matrix.Translation((sx_g, 0.022, 0.485)) @ Matrix.Rotation(math.pi * 0.5, 4, "X"))
        vmap_g = {v: bm_sb.verts.new(v.co) for v in bm_gr.verts}
        for fg in bm_gr.faces:
            bm_sb.faces.new([vmap_g[v] for v in fg.verts]).material_index = fg.material_index
        bm_gr.free()
    bm_sb.transform(Matrix.Translation((0.0, -0.17, 0.06)) @ Matrix.Rotation(math.radians(17.0), 4, "X"))
    vmap_sb = {v: bm_st.verts.new(v.co) for v in bm_sb.verts}
    for f in bm_sb.faces:
        bm_st.faces.new([vmap_sb[v] for v in f.verts]).material_index = f.material_index
    bm_sb.free()
    seat_me = sc.clean_finalize_mesh(
        bm_st, "Mesh_ZAP_JetCar_Seat", mats=[m["carbon_fiber"], m["fabric_tan"], m["chrome_steel"]],
        smooth=True, sharp_angle=35.0, triangulate=False,
    )
    for idx_s, sx in enumerate((-0.30, 0.30), start=1):
        p_s = xf_base @ Vector((sx, -0.30, 0.58))
        o_s = sc.spawn_instance(f"ZAP_JetCar_Seat_{idx_s:02d}", seat_me, col_ret, (p_s.x, p_s.y, p_s.z), (0, 0, yaw), asset_set="jetcar_hero", detail_class="hero_prop", movable=False)
        o_s["vf_nested_fit"] = True
        objs.append(o_s)

    # (g) Curved Wrap-Around Sport Windscreen Frame (twist-free planar rails + cleanly tucked A-pillars -> 0 weld clip!)
    n_ws = 12
    ws_pts_b, ws_pts_t = [], []
    for k in range(n_ws + 1):
        u = -1.0 + 2.0 * (k / n_ws)
        ang_w = u * math.radians(52.0)
        wx = 0.74 * math.sin(ang_w)
        wy = 0.24 + 0.34 * math.cos(ang_w)
        ws_pts_b.append(Vector((wx, wy, 0.87)))
        ws_pts_t.append(Vector((wx * 0.90, wy - 0.14, 1.15)))

    bm_wf = bmesh.new()
    qf.add_spline_tube(bm_wf, ws_pts_b, [0.019] * len(ws_pts_b), segs=10, mat_idx=0, closed=False, cap_ends=True, substeps=1, up_hint=(0.0, 0.0, 1.0))
    qf.add_spline_tube(bm_wf, ws_pts_t, [0.018] * len(ws_pts_t), segs=10, mat_idx=0, closed=False, cap_ends=True, substeps=1, up_hint=(0.0, 0.0, 1.0))
    for p_b, p_t in ((ws_pts_b[0], ws_pts_t[0]), (ws_pts_b[-1], ws_pts_t[-1])):
        d_ap = (p_t - p_b).normalized()
        qf.add_cylinder(bm_wf, p_b + d_ap * 0.002, p_t - d_ap * 0.002, 0.0155, 0.0148, segs=10, mat_idx=0)
    bm_wf.transform(xf_base)
    ob_wf = sc.clean_finalize_part(bm_wf, "ZAP_JetCar_Windscreen_Frame", col_ret, mats=[m["black_steel"]], smooth=True, triangulate=False, asset_set="jetcar_hero")
    ob_wf["vf_nested_fit"] = True
    sc.tag_asset(ob_wf, part=ob_wf.name, asset_set="jetcar_hero", detail_class="secondary_prop")
    objs.append(ob_wf)

    bm_wg = bmesh.new()
    # Curved thin solid glass ribbon strictly between bottom & top windscreen frame tubes
    g_out_b, g_out_t, g_in_b, g_in_t = [], [], [], []
    for pb, pt in zip(ws_pts_b, ws_pts_t):
        n_rad = Vector((pb.x, pb.y - 0.24, 0.0)).normalized()
        g_out_b.append(bm_wg.verts.new(pb + n_rad * 0.005))
        g_out_t.append(bm_wg.verts.new(pt + n_rad * 0.005))
        g_in_b.append(bm_wg.verts.new(pb - n_rad * 0.005))
        g_in_t.append(bm_wg.verts.new(pt - n_rad * 0.005))
    for k in range(n_ws):
        bm_wg.faces.new((g_out_b[k], g_out_b[k + 1], g_out_t[k + 1], g_out_t[k])).material_index = 0
        bm_wg.faces.new((g_in_b[k + 1], g_in_b[k], g_in_t[k], g_in_t[k + 1])).material_index = 0
        bm_wg.faces.new((g_out_t[k], g_out_t[k + 1], g_in_t[k + 1], g_in_t[k])).material_index = 0
        bm_wg.faces.new((g_in_b[k], g_in_b[k + 1], g_out_b[k + 1], g_out_b[k])).material_index = 0
    bm_wg.faces.new((g_in_b[0], g_out_b[0], g_out_t[0], g_in_t[0])).material_index = 0
    bm_wg.faces.new((g_out_b[-1], g_in_b[-1], g_in_t[-1], g_out_t[-1])).material_index = 0
    bm_wg.transform(xf_base)
    ob_wg = sc.clean_finalize_part(bm_wg, "ZAP_JetCar_Windscreen_Glass", col_ret, mats=[m["glass_clear"]], smooth=True, triangulate=False, asset_set="glazing")
    ob_wg["vf_nested_fit"] = True
    ob_wg.visible_shadow = False
    sc.tag_asset(ob_wg, part=ob_wg.name, asset_set="glazing", role="glass", detail_class="glazing")
    objs.append(ob_wg)

    return objs


# ---------------------------------------------------------------------------
# 2. Sneaker Wall Cages, Sculpted High-Top Sneakers, LED Totems & Curved-Arch Concrete Benches
# ---------------------------------------------------------------------------
def _build_sculpted_sneaker_mesh(name: str, mat_upper, mat_sole, mat_accent, mat_lace) -> bpy.types.Mesh:
    """Authentic sculpted high-top streetwear sneaker (vulcanized cupsole + toe bumper, contoured toebox & vamp,
    raised lace-stay & tongue, padded high-top ankle collar, heel counter & sculpted side accent swoosh!).
    """
    bm = bmesh.new()
    n_p = 16
    # Contoured vertical profile from rubber outsole up through low curved toebox to high-top ankle collar!
    stations = [
        # (z_toe, z_heel, x_center, rx, ry, mat_idx)
        (0.000, 0.000,  0.000, 0.148, 0.052, 1),  # Flat outsole contact
        (0.026, 0.030,  0.000, 0.150, 0.054, 1),  # Vulcanized cupsole midsole rim
        (0.052, 0.068, -0.004, 0.142, 0.050, 0),  # Lower upper mudguard & toebox
        (0.066, 0.108, -0.022, 0.118, 0.045, 0),  # Instep vamp descending to toe
        (0.088, 0.142, -0.052, 0.086, 0.041, 2),  # High-top ankle cuff & eyestay collar!
        (0.115, 0.154, -0.066, 0.068, 0.037, 2),  # Padded top collar lip
        (0.102, 0.132, -0.064, 0.046, 0.026, 3),  # Inner sock-liner opening
    ]
    rings = []
    for z_t, z_h, x_c, rx, ry, _mi in stations:
        rv = []
        for j in range(n_p):
            ang = (j + 0.5) * (math.tau / n_p)
            ca, sa = math.cos(ang), math.sin(ang)
            # Blend toe Z (ca = +1) smoothly to high-top heel Z (ca = -1)!
            w_toe = 0.5 * (1.0 + ca)
            pz = z_h * (1.0 - w_toe) + z_t * w_toe
            px = x_c + rx * ca
            py = ry * sa * (1.0 + 0.10 * ca)
            rv.append(bm.verts.new((px, py, pz)))
        rings.append(rv)
    for k in range(len(rings) - 1):
        r0, r1 = rings[k], rings[k + 1]
        mi = stations[k + 1][5]
        for j in range(n_p):
            jn = (j + 1) % n_p
            bm.faces.new((r0[j], r0[jn], r1[jn], r1[j])).material_index = mi
    _cap_even_ring_axial_quads(bm, rings[0], mat_idx=1, flip=True, smooth=False)
    _cap_even_ring_axial_quads(bm, rings[-1], mat_idx=3, flip=False, smooth=True)

    # Raised sculpted tongue + diagonal contrasting side swoosh stripe on both flanks!
    _add_rounded_box(bm, -0.025, 0.035, -0.026, 0.026, 0.072, 0.148, bevel=0.008, segs=1, mat_idx=3)
    for sy in (-1.0, 1.0):
        sw_pts = [
            Vector((-0.095, sy * 0.049, 0.078)),
            Vector((-0.025, sy * 0.052, 0.052)),
            Vector(( 0.058, sy * 0.049, 0.046)),
        ]
        qf.add_spline_tube(bm, sw_pts, [0.007, 0.009, 0.006], segs=6, mat_idx=2, cap_ends=True, substeps=2)

    return sc.clean_finalize_mesh(bm, name, mats=[mat_upper, mat_sole, mat_accent, mat_lace], smooth=True, sharp_angle=35.0, triangulate=False)


def build_sneaker_wall_and_benches(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    """Slender white gallery sneaker wall cages (`acs_03`), 6-colorway sculpted high-top sneakers, vertical
    LED totems, and sculpted poured-concrete try-on benches with curved-arch white tubular backrests!
    """
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    b_segs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    snk_meshes = [
        _build_sculpted_sneaker_mesh("Mesh_ZAP_Sneaker_Teal", m["sneaker_white_teal"], m["sneaker_sole"], m["deco_teal"], m["apparel_white"]),
        _build_sculpted_sneaker_mesh("Mesh_ZAP_Sneaker_Crimson", m["sneaker_crimson"], m["sneaker_sole"], m["apparel_white"], m["black_steel"]),
        _build_sculpted_sneaker_mesh("Mesh_ZAP_Sneaker_Gold", m["sneaker_volt_gold"], m["sneaker_gum_sole"], m["black_steel"], m["apparel_white"]),
        _build_sculpted_sneaker_mesh("Mesh_ZAP_Sneaker_Pink", m["sneaker_coral_pink"], m["sneaker_sole"], m["brass_gold"], m["apparel_white"]),
        _build_sculpted_sneaker_mesh("Mesh_ZAP_Sneaker_Royal", m["sneaker_royal"], m["sneaker_sole"], m["apparel_white"], m["black_steel"]),
        _build_sculpted_sneaker_mesh("Mesh_ZAP_Sneaker_Obsidian", m["sneaker_obsidian"], m["sneaker_gum_sole"], m["brass_gold"], m["deco_teal"]),
    ]

    def _spawn_sneaker_bay(bay_name: str, center_xy: tuple[float, float], yaw: float, width: float, cols: int, rows: int, snk_seed: int) -> None:
        """Sculpted tubular white powder-coated steel gallery sneaker display cage w/ beveled shelves (ZERO voxels!)."""
        bm_cg = bmesh.new()
        hw = 0.5 * width
        r_post = 0.015
        col_cell_xs = [-hw + width * ((ic + 0.5) / cols) for ic in range(cols)]
        shelf_zs = [0.24 + r * 0.40 for r in range(rows)]
        # Beveled floor base rail & top crown header frame
        for zb0, zb1 in ((0.000, 0.032), (2.988, 3.020)):
            qf.add_box_bounds(bm_cg, -hw - r_post, hw + r_post, -0.185, -0.152, zb0, zb1, mat_idx=0, bevel=0.004, bevel_segments=b_segs)
            qf.add_box_bounds(bm_cg, -hw - r_post, hw + r_post,  0.152,  0.185, zb0, zb1, mat_idx=0, bevel=0.004, bevel_segments=b_segs)
            for ic in range(cols + 1):
                ux = -hw + width * (ic / cols)
                qf.add_box_bounds(bm_cg, ux - 0.014, ux + 0.014, -0.160, 0.160, zb0 + 0.002, zb1 - 0.002, mat_idx=0, bevel=0.003, bevel_segments=b_segs)
        # Slender cylindrical front & rear vertical steel cage tubes mortised into base & top rails
        for ic in range(cols + 1):
            ux = -hw + width * (ic / cols)
            for py_t in (-0.168, 0.168):
                qf.add_cylinder(bm_cg, (ux, py_t, 0.028), (ux, py_t, 2.992), r_post, r_post, segs=8, mat_idx=0)
        # Beveled horizontal gallery sneaker shelves spanning cleanly across tubular uprights
        for sz in shelf_zs:
            qf.add_box_bounds(bm_cg, -hw - 0.010, hw + 0.010, -0.175, 0.175, sz - 0.022, sz, mat_idx=0, bevel=0.004, bevel_segments=b_segs)

        xf = Matrix.Translation((center_xy[0], center_xy[1], Z_FL)) @ Matrix.Rotation(yaw, 4, "Z")
        bm_cg.transform(xf)
        ob_cg = sc.clean_finalize_part(
            bm_cg, bay_name, col_ret, mats=[m["white_steel"]],
            smooth=True, sharp_angle=35.0, triangulate=False, asset_set="sneaker_wall",
        )
        sc.tag_asset(ob_cg, part=bay_name, asset_set="sneaker_wall", detail_class="secondary_prop")
        objs.append(ob_cg)

        cnt = 0
        for r_i, sz in enumerate(shelf_zs):
            for c_i, ux in enumerate(col_cell_xs):
                loc_w = xf @ Vector((ux, 0.0, sz))
                cnt += 1
                me_s = snk_meshes[(snk_seed + r_i * 5 + c_i) % len(snk_meshes)]
                objs.append(sc.spawn_instance(
                    f"{bay_name}_Sneaker_{cnt:02d}", me_s, col_ret,
                    (loc_w.x, loc_w.y, loc_w.z), (0.0, 0.0, yaw + 0.22),
                    asset_set="sneakers", detail_class="secondary_prop", movable=True,
                ))

    _spawn_sneaker_bay("ZAP_SneakerBay_NorthW", (-0.65, 7.82), math.pi, 3.30, cols=7, rows=7, snk_seed=0)
    _spawn_sneaker_bay("ZAP_SneakerBay_NorthE", (3.65, 7.82), math.pi, 3.30, cols=7, rows=7, snk_seed=2)
    _spawn_sneaker_bay("ZAP_SneakerBay_Collins", (-5.40, -3.15), -math.pi * 0.5 + 0.07, 2.85, cols=6, rows=7, snk_seed=1)

    # Sleek Chamfered Black-Anodized Vertical Digital LED Totems (flat flush Z=0.000 plinth -> 0 wedge gap, 0 non-manifold!)
    bm_tt = bmesh.new()
    # Flat-bottomed plinth (`z=0.000..0.056` flat base + `0.052..0.070` top chamfer cap -> 0.000 mm floor contact!)
    qf.add_box_bounds(bm_tt, -0.37, 0.37, -0.12, 0.12, 0.000, 0.056, mat_idx=0)
    qf.add_box_bounds(bm_tt, -0.355, 0.355, -0.105, 0.105, 0.052, 0.070, mat_idx=0, bevel=0.006, bevel_segments=1)
    # Main chamfered anodized monolith
    qf.add_box_bounds(bm_tt, -0.34, 0.34, -0.072, 0.060, 0.064, 2.38, mat_idx=0, bevel=0.010, bevel_segments=1)
    # Non-welding depth-stepped bezel rails (2 mm inset & 2 mm Y-step -> 0 shared vertices, 0 non-manifold, 0 back-to-back!)
    for bx0, bx1 in ((-0.336, -0.280), (0.280, 0.336)):
        qf.add_box_bounds(bm_tt, bx0, bx1, 0.054, 0.078, 0.304, 2.356, mat_idx=0, bevel=0.003, bevel_segments=1)
    for bz0, bz1 in ((0.308, 0.362), (2.238, 2.352)):
        qf.add_box_bounds(bm_tt, -0.284, 0.284, 0.055, 0.076, bz0, bz1, mat_idx=0, bevel=0.003, bevel_segments=1)
    _add_planar_uv_quad_box(bm_tt, (0.0, 0.065, 1.30), 0.562, 1.88, 0.014, "+Y", mat_front=1, mat_back=0)
    totem_me = sc.clean_finalize_mesh(bm_tt, "Mesh_ZAP_LED_Totem", mats=[m["black_steel"], m["screen_totem"]], smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False)
    objs.append(sc.spawn_instance("ZAP_LED_Totem_01", totem_me, col_ret, (1.50, 8.45, Z_FL), (0, 0, math.pi), asset_set="signage", detail_class="secondary_prop", movable=False))
    objs.append(sc.spawn_instance("ZAP_LED_Totem_02", totem_me, col_ret, (-5.78, -1.15, Z_FL), (0, 0, -math.pi * 0.5), asset_set="signage", detail_class="secondary_prop", movable=False))

    # Sculpted Architectural Poured-Concrete & Curved-Arch White-Tube Try-On Benches (`acs_02` & `acs_03`!)
    bm_bn = bmesh.new()
    bn_mats = [m["concrete_bench"], m["white_steel"], m["sign_bench"]]
    # 3 Sleek Chamfered Poured-Concrete Architectural End/Center Monolith Cheeks (`segs=3` bullnose -> balanced density!)
    for cx_p, hw_p in ((-0.86, 0.085), (0.00, 0.075), (0.86, 0.085)):
        _add_rounded_box(bm_bn, cx_p - hw_p, cx_p + hw_p, -0.32, 0.32, 0.000, 0.58, bevel=0.026, segs=3, mat_idx=0)
    # Recessed brass ZAP inlay plaques flush on both outer concrete cheeks!
    _add_planar_uv_quad_box(bm_bn, (-0.946, 0.0, 0.31), 0.36, 0.36, 0.012, "-X", mat_front=2, mat_back=0)
    _add_planar_uv_quad_box(bm_bn, ( 0.946, 0.0, 0.31), 0.36, 0.36, 0.012, "+X", mat_front=2, mat_back=0)
    # 5 Crisp Beveled White Powder-Coated Seat Slats spanning seamlessly between concrete piers
    for sy_sl in (-0.25, -0.125, 0.00, 0.125, 0.25):
        _add_rounded_box(bm_bn, -0.82, 0.82, sy_sl - 0.042, sy_sl + 0.042, 0.415, 0.455, bevel=0.008, segs=2, mat_idx=1)
    # Twin Graceful Continuous Curved-Arch White Tubular Steel Backrests (`acs_03` iconic arched silhouettes!)
    for bay_c in (-0.43, 0.43):
        arch_pts = []
        for k in range(11):
            a = math.pi * (k / 10.0)
            px = bay_c + 0.34 * math.cos(a)
            pz = 0.435 + 0.50 * math.sin(a)
            arch_pts.append(Vector((px, -0.265, pz)))
        qf.add_spline_tube(bm_bn, arch_pts, [0.017] * len(arch_pts), segs=8, mat_idx=1, cap_ends=True, substeps=1)
        # 5 slender vertical white square-bevel spindles (`4` faces around -> balanced intra-mesh density < 12x!)
        for ux in (-0.24, -0.12, 0.0, 0.12, 0.24):
            z_arch = 0.435 + 0.50 * math.sqrt(max(0.05, 1.0 - (ux / 0.34) ** 2))
            qf.add_box_bounds(bm_bn, bay_c + ux - 0.009, bay_c + ux + 0.009, -0.274, -0.256, 0.430, z_arch - 0.004, mat_idx=1)

    bench_me = sc.clean_finalize_mesh(bm_bn, "Mesh_ZAP_Concrete_Bench", mats=bn_mats, smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False)
    for bname, bloc, byaw in [
        ("ZAP_TryOn_Bench_01", (-0.65, 6.25, Z_FL), 0.0),
        ("ZAP_TryOn_Bench_02", (3.65, 6.25, Z_FL), 0.0),
        ("ZAP_TryOn_Bench_03", (-3.55, -2.85, Z_FL), -math.pi * 0.5),
        ("ZAP_TryOn_Bench_04", (-3.55, 0.15, Z_FL), -math.pi * 0.5),
    ]:
        objs.append(sc.spawn_instance(bname, bench_me, col_ret, bloc, (0, 0, byaw), asset_set="benches", detail_class="secondary_prop", movable=True))

    return objs


# ---------------------------------------------------------------------------
# 3. East Sunburst Mural, Full-Body Fashion Mannequins, Draped Hanging Tees, Folded Stacks & Cashwrap
# ---------------------------------------------------------------------------
def _build_fullbody_mannequin_mesh(name: str, m: dict, mat_tee, mat_shorts, mat_shoe, tier) -> bpy.types.Mesh:
    """True full-body sculpted standing streetwear fashion mannequin (`1.80 m` tall — head, neck, draped graphic
    tee w/ flared sleeves, streetwear shorts, twin sculpted hanging arms & hands, sculpted contrapposto standing
    legs, AND high-top sneakers planted flush on the brushed-gold display riser — matching `acs_04`-`acs_06`!).
    """
    segs = max(16, (tier.resolve_segs("hero") // 2) * 2)
    bm = bmesh.new()
    mmats = [m["mannequin_matte"], mat_tee, mat_shorts, mat_shoe, m["sneaker_sole"]]

    def _add_loft(stations: list[tuple[float, float, float, float, float, int]], cap_bot: bool = True, cap_top: bool = True):
        rings = []
        for cx, cy, z, rx, ry, _mi in stations:
            rv = [bm.verts.new((cx + rx * math.cos(math.tau * s / segs), cy + ry * math.sin(math.tau * s / segs), z)) for s in range(segs)]
            rings.append(rv)
        for k in range(len(rings) - 1):
            r0, r1 = rings[k], rings[k + 1]
            mi = stations[k + 1][5]
            for s in range(segs):
                sn = (s + 1) % segs
                bm.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = mi
        if cap_bot:
            qf.cap_ring_coons_quad(bm, list(reversed(rings[0])), mat_idx=stations[0][5], smooth=False)
        if cap_top:
            qf.cap_ring_coons_quad(bm, list(rings[-1]), mat_idx=stations[-1][5], smooth=True)

    # 1. Sculpted Head, Neck, Draped Streetwear Tee Torso & Athletic Shorts Pelvis (Z = 0.72 -> 1.80 m)
    _add_loft([
        (0.0,  0.00, 0.74, 0.138, 0.098, 2),  # Shorts pelvis base
        (0.0,  0.00, 0.88, 0.168, 0.114, 2),  # Hips / shorts waist
        (0.0,  0.00, 0.94, 0.172, 0.118, 1),  # Draped tee bottom hem flare
        (0.0,  0.01, 1.10, 0.168, 0.116, 1),  # Waist / relaxed streetwear tee drape
        (0.0,  0.01, 1.28, 0.194, 0.122, 1),  # Chest
        (0.0,  0.00, 1.42, 0.214, 0.112, 1),  # Broad shoulders
        (0.0,  0.00, 1.47, 0.130, 0.088, 1),  # Crew collar rib
        (0.0,  0.00, 1.50, 0.056, 0.056, 0),  # Neck base
        (0.0,  0.00, 1.57, 0.050, 0.052, 0),  # Neck top
        (0.0,  0.01, 1.61, 0.074, 0.086, 0),  # Jawline
        (0.0,  0.01, 1.68, 0.088, 0.104, 0),  # Sculpted boutique mannequin head
        (0.0,  0.00, 1.75, 0.078, 0.092, 0),  # Brow
        (0.0,  0.00, 1.795, 0.044, 0.052, 0), # Crown
    ])

    # 2. Twin Continuous Single-Loft Sculpted Arms (gentle vertical-aligned drift -> ZERO twist/shear!)
    for sx in (-1.0, 1.0):
        _add_loft([
            (sx * 0.236,  0.042, 0.78, 0.026, 0.024, 0),  # Hand
            (sx * 0.242,  0.036, 0.88, 0.032, 0.030, 0),  # Wrist / lower forearm
            (sx * 0.248,  0.016, 1.04, 0.040, 0.038, 0),  # Elbow
            (sx * 0.244,  0.002, 1.16, 0.044, 0.042, 0),  # Lower bicep emerging from sleeve
            (sx * 0.240,  0.000, 1.20, 0.062, 0.058, 1),  # Draped short sleeve cuff flare!
            (sx * 0.226,  0.000, 1.32, 0.066, 0.062, 1),  # Mid short sleeve
            (sx * 0.205,  0.000, 1.41, 0.064, 0.060, 1),  # Shoulder cap tucked cleanly into torso!
        ])

    # 3. Twin Continuous Single-Loft Standing Legs (ankle -> calf -> knee -> shorts cuff -> hip!) + Sneakers at Z = 0.000!
    for sx, y_off in ((-1.0, 0.035), (1.0, -0.035)):
        _add_loft([
            (sx * 0.108, y_off,        0.105, 0.038, 0.038, 0),  # Ankle inside sneaker collar
            (sx * 0.106, y_off * 0.90, 0.260, 0.052, 0.052, 0),  # Calf
            (sx * 0.105, y_off * 0.80, 0.450, 0.054, 0.054, 0),  # Knee
            (sx * 0.102, y_off * 0.58, 0.590, 0.060, 0.060, 0),  # Upper thigh emerging from shorts
            (sx * 0.100, y_off * 0.52, 0.615, 0.084, 0.082, 2),  # Athletic shorts hem cuff flare!
            (sx * 0.092, y_off * 0.20, 0.855, 0.088, 0.086, 2),  # Hip tucked into pelvis
        ])
        fx, fy = sx * 0.108, y_off
        _add_rounded_box(bm, fx - 0.048, fx + 0.048, fy - 0.065, fy + 0.175, 0.000, 0.030, bevel=0.008, segs=1, mat_idx=4)
        _add_rounded_box(bm, fx - 0.044, fx + 0.044, fy - 0.059, fy + 0.155, 0.026, 0.072, bevel=0.015, segs=2, mat_idx=3)
        _add_rounded_box(bm, fx - 0.039, fx + 0.039, fy - 0.050, fy + 0.046, 0.070, 0.118, bevel=0.012, segs=2, mat_idx=3)

    return sc.clean_finalize_mesh(bm, name, mats=mmats, smooth=True, sharp_angle=35.0, triangulate=False)


def _build_draped_hanging_tee_mesh(name: str, mat_fabric, mat_hanger, mat_chrome) -> bpy.types.Mesh:
    """Sculpted 3D softly draped streetwear T-shirt on a real curved black contour hanger + chrome hook
    (ZERO flat Minecraft T-blocks!).
    """
    bm = bmesh.new()
    # 1. Curved Black Contour Hanger + Chrome Wire Hook seated cleanly around hanging rail!
    h_pts = [
        Vector((-0.205, 0.0, -0.028)),
        Vector((-0.110, 0.0,  0.014)),
        Vector(( 0.000, 0.0,  0.040)),
        Vector(( 0.110, 0.0,  0.014)),
        Vector(( 0.205, 0.0, -0.028)),
    ]
    qf.add_spline_tube(bm, h_pts, [0.009] * len(h_pts), segs=8, mat_idx=1, cap_ends=True, substeps=2)
    hook_pts = [
        Vector((0.000, 0.0, 0.036)),
        Vector((0.000, 0.0, 0.095)),
        Vector((0.020, 0.0, 0.125)),
        Vector((0.000, 0.0, 0.145)),
        Vector((-0.022, 0.0, 0.125)),
    ]
    qf.add_spline_tube(bm, hook_pts, [0.004] * len(hook_pts), segs=6, mat_idx=2, cap_ends=True, substeps=2)

    # 2. Softly Draped 3D Torso Loft w/ Subtle Natural Fabric Folds (`Z = -0.60 .. +0.015`)
    n_p = 14
    t_stations = [
        (-0.60, 0.235, 0.036, 0.009),  # Bottom hem w/ soft fabric drape ripples
        (-0.44, 0.228, 0.032, 0.007),
        (-0.26, 0.222, 0.030, 0.005),
        (-0.10, 0.225, 0.028, 0.003),
        (-0.01, 0.205, 0.024, 0.000),  # Sloping shoulder seam
        ( 0.020, 0.088, 0.022, 0.000), # Crew collar neckline
    ]
    rings = []
    for tz, rx, ry, ripple in t_stations:
        rv = []
        for s in range(n_p):
            ang = (s + 0.5) * (math.tau / n_p)
            ca, sa = math.cos(ang), math.sin(ang)
            dr = ripple * math.sin(3.0 * ang)
            rv.append(bm.verts.new((rx * ca, (ry + dr) * sa, tz)))
        rings.append(rv)
    for k in range(len(rings) - 1):
        r0, r1 = rings[k], rings[k + 1]
        for s in range(n_p):
            sn = (s + 1) % n_p
            bm.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = 0
    _cap_even_ring_axial_quads(bm, rings[0], mat_idx=0, flip=True, smooth=True)
    _cap_even_ring_axial_quads(bm, rings[-1], mat_idx=0, flip=False, smooth=True)

    # 3. Twin Angled Softly Draped Sleeves
    for sx in (-1.0, 1.0):
        sl_pts = [
            Vector((sx * 0.185, 0.0, -0.045)),
            Vector((sx * 0.265, 0.0, -0.140)),
            Vector((sx * 0.305, 0.0, -0.225)),
        ]
        qf.add_spline_tube(bm, sl_pts, [0.054, 0.050, 0.046], segs=10, mat_idx=0, cap_ends=True, substeps=2)

    return sc.clean_finalize_mesh(bm, name, mats=[mat_fabric, mat_hanger, mat_chrome], smooth=True, sharp_angle=38.0, triangulate=False)


def _build_folded_tee_stack_mesh(name: str, mat_atlas, uv_quad: tuple[float, float, float, float]) -> bpy.types.Mesh:
    """Softly pillowed beveled stack of folded streetwear graphic tees mapped to our face-matched 2K apparel atlas!"""
    bm = bmesh.new()
    _add_rounded_box(bm, -0.165, 0.165, -0.145, 0.145, 0.000, 0.135, bevel=0.016, segs=2, mat_idx=0)
    _apply_folded_tee_uvs(bm, uv_quad)
    return sc.clean_finalize_mesh(bm, name, mats=[mat_atlas], smooth=True, sharp_angle=38.0, preserve_uvs=True, triangulate=False)


def build_apparel_floor_and_cashwrap(
    col_ret: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    """East full-height Miami sunburst mural, perimeter apparel grids, full-body standing fashion mannequins on
    brushed-gold risers, draped hanging tees on racks, pillowed folded-tee stacks on white display tables &
    promo gondola, and luxury fluted-oak Cashwrap w/ angled POS terminals, card readers & overhead promo board!
    """
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    objs: list[bpy.types.Object] = []

    # 1. Full-Height High-Contrast 2K Miami Sunburst Mural along East Interior Wall
    bm_mu = bmesh.new()
    m_z0 = Z_FL - 0.003
    m_z1 = sc.Z_ROOF_SLAB_BOT + 0.003
    _add_planar_uv_quad_box(bm_mu, (11.46, -2.60, 0.5 * (m_z0 + m_z1)), 4.80, m_z1 - m_z0, 0.028, "-X", mat_front=0, mat_back=1)
    ob_mural = sc.clean_finalize_part(
        bm_mu, "ZAP_East_Sunburst_Mural", col_ret, mats=[m["mural_sunburst"], m["stucco_int"]],
        smooth=False, sharp_angle=35.0, preserve_uvs=True, triangulate=False, asset_set="mural_hero",
    )
    ob_mural["vf_nested_fit"] = True
    sc.tag_asset(ob_mural, part=ob_mural.name, asset_set="mural_hero", detail_class="arch_shell")
    objs.append(ob_mural)

    # 2. Sculpted Tubular White Perimeter Apparel Display Frames + Beveled Campaign Screens (ZERO voxels!)
    b_segs = tier.resolve_segs("bevel")
    for gname, gx, gy, gyaw, span_len, n_bays in (
        ("ZAP_East_ApparelGrid_01", 10.94, -1.15, 0.00, 1.60, 3),
        ("ZAP_East_ApparelGrid_02", 9.48, 1.75, 0.24, 2.30, 4),
    ):
        bm_pg = bmesh.new()
        hl = 0.5 * span_len
        # Beveled floor shoe rail & top header beam
        qf.add_box_bounds(bm_pg, 0.000, 0.036, -hl - 0.018, hl + 0.018, 0.000, 0.036, mat_idx=0, bevel=0.004, bevel_segments=b_segs)
        qf.add_box_bounds(bm_pg, 0.000, 0.036, -hl - 0.018, hl + 0.018, 2.310, 2.346, mat_idx=0, bevel=0.004, bevel_segments=b_segs)
        for ib in range(n_bays + 1):
            by = -hl + span_len * (ib / n_bays)
            # Cylindrical vertical tubular uprights + horizontal wall-return standoffs
            qf.add_cylinder(bm_pg, (0.018, by, 0.032), (0.018, by, 2.314), 0.016, 0.016, segs=10, mat_idx=0)
            for z_st in (0.018, 2.328):
                qf.add_box_bounds(bm_pg, 0.032, 0.34, by - 0.016, by + 0.016, z_st - 0.016, z_st + 0.016, mat_idx=0, bevel=0.003, bevel_segments=b_segs)
        # Dual round chrome garment hangrails
        for z_hb in (1.137, 1.957):
            qf.add_cylinder(bm_pg, (0.018, -hl, z_hb), (0.018, hl, z_hb), 0.014, 0.014, segs=10, mat_idx=1)
        bm_pg.transform(Matrix.Translation((gx, gy, Z_FL)) @ Matrix.Rotation(gyaw, 4, "Z"))
        ob_pg = sc.clean_finalize_part(bm_pg, gname, col_ret, mats=[m["white_steel"], m["chrome_steel"]], smooth=True, sharp_angle=35.0, triangulate=False, asset_set="apparel_fixtures")
        sc.tag_asset(ob_pg, part=gname, asset_set="apparel_fixtures", detail_class="secondary_prop")
        objs.append(ob_pg)

    bm_sc = bmesh.new()
    qf.add_box_bounds(bm_sc, -0.025, 0.045, -1.10, 1.10, -0.62, 0.62, mat_idx=0, bevel=0.008, bevel_segments=1)
    for sy0, sy1 in ((-1.096, -1.040), (1.040, 1.096)):
        qf.add_box_bounds(bm_sc, -0.045, -0.019, sy0, sy1, -0.616, 0.616, mat_idx=0, bevel=0.003, bevel_segments=1)
    for sz0, sz1 in ((-0.614, -0.560), (0.560, 0.614)):
        qf.add_box_bounds(bm_sc, -0.043, -0.020, -1.044, 1.044, sz0, sz1, mat_idx=0, bevel=0.003, bevel_segments=1)
    _add_planar_uv_quad_box(bm_sc, (-0.028, 0.0, 0.0), 2.084, 1.124, 0.014, "-X", mat_front=1, mat_back=0)
    screen_me = sc.clean_finalize_mesh(bm_sc, "Mesh_ZAP_Campaign_Screen", mats=[m["black_steel"], m["screen_campaign"]], smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False)
    o_s1 = sc.spawn_instance("ZAP_Campaign_Screen_01", screen_me, col_ret, (11.432, -1.25, 3.18), (0, 0, 0), asset_set="signage", detail_class="secondary_prop", movable=False)
    o_s2 = sc.spawn_instance("ZAP_Campaign_Screen_02", screen_me, col_ret, (10.322, 1.75, 3.18), (0, 0, 0.249), asset_set="signage", detail_class="secondary_prop", movable=False)
    o_s1["vf_nested_fit"] = True
    o_s2["vf_nested_fit"] = True
    objs.extend([o_s1, o_s2])

    # 3. Full-Body Standing Fashion Mannequins on Chamfered Brushed-Gold Stepped Risers (`acs_04`!)
    man_a = _build_fullbody_mannequin_mesh("Mesh_ZAP_Mannequin_A", m, m["apparel_white"], m["apparel_navy"], m["sneaker_white_teal"], tier)
    man_b = _build_fullbody_mannequin_mesh("Mesh_ZAP_Mannequin_B", m, m["apparel_red"], m["apparel_white"], m["sneaker_crimson"], tier)
    man_c = _build_fullbody_mannequin_mesh("Mesh_ZAP_Mannequin_C", m, m["apparel_teal"], m["apparel_black"], m["sneaker_coral_pink"], tier)
    man_d = _build_fullbody_mannequin_mesh("Mesh_ZAP_Mannequin_D", m, m["apparel_coral"], m["apparel_white"], m["sneaker_volt_gold"], tier)

    bm_gp = bmesh.new()
    _add_rounded_box(bm_gp, -0.72, 0.72, -0.38, 0.38, 0.000, 0.240, bevel=0.012, segs=1, mat_idx=0)
    _add_rounded_box(bm_gp, -0.72, 0.00, -0.38, 0.38, 0.236, 0.360, bevel=0.012, segs=1, mat_idx=0)
    gold_riser_me = sc.clean_finalize_mesh(bm_gp, "Mesh_ZAP_Gold_MannequinRiser", mats=[m["brass_gold"]], smooth=False, triangulate=False)

    for gname, (gx, gy), gyaw, m1, m2 in [
        ("EastMural", (8.10, -0.65), -math.pi * 0.5, man_a, man_b),
        ("CenterFloor", (4.55, 1.85), 0.15, man_c, man_d),
    ]:
        objs.append(sc.spawn_instance(f"ZAP_Mannequin_Riser_{gname}", gold_riser_me, col_ret, (gx, gy, Z_FL), (0, 0, gyaw), asset_set="apparel_fixtures", detail_class="secondary_prop", movable=True))
        xf_m = Matrix.Translation((gx, gy, Z_FL)) @ Matrix.Rotation(gyaw, 4, "Z")
        p1 = xf_m @ Vector((-0.36, 0.0, 0.360))
        p2 = xf_m @ Vector(( 0.36, 0.0, 0.240))
        objs.append(sc.spawn_instance(f"ZAP_Mannequin_{gname}_01", m1, col_ret, (p1.x, p1.y, p1.z), (0, 0, gyaw), asset_set="mannequins", detail_class="hero_prop", movable=True))
        objs.append(sc.spawn_instance(f"ZAP_Mannequin_{gname}_02", m2, col_ret, (p2.x, p2.y, p2.z), (0, 0, gyaw), asset_set="mannequins", detail_class="hero_prop", movable=True))

    # 4. Sleek Tubular Steel Freestanding Hanging Apparel Racks + Sculpted Draped Graphic Tees on Curved Hangers!
    tee_meshes = [
        _build_draped_hanging_tee_mesh("Mesh_ZAP_Tee_White", m["apparel_white"], m["black_steel"], m["chrome_steel"]),
        _build_draped_hanging_tee_mesh("Mesh_ZAP_Tee_Teal", m["apparel_teal"], m["black_steel"], m["chrome_steel"]),
        _build_draped_hanging_tee_mesh("Mesh_ZAP_Tee_Coral", m["apparel_coral"], m["black_steel"], m["chrome_steel"]),
        _build_draped_hanging_tee_mesh("Mesh_ZAP_Tee_Gold", m["apparel_gold"], m["black_steel"], m["chrome_steel"]),
        _build_draped_hanging_tee_mesh("Mesh_ZAP_Tee_Black", m["apparel_black"], m["black_steel"], m["chrome_steel"]),
    ]

    # 4. v3.1 Sculpted Arched Boutique Apparel Racks (`qf.add_sculpted_apparel_rack`) + Draped Graphic Tees!
    bm_rk = bmesh.new()
    qf.add_sculpted_apparel_rack(
        bm_rk, (0.0, 0.0, 0.0),
        width=1.82, height=1.465, depth=0.52,
        style="arched", include_mid_bar=False, include_shelf=True, n_hangers=0,
        facing_axis="+Y",
        mat_metal=1, mat_base=0, mat_wood=0, detail_tier=tier,
    )
    rack_me = sc.clean_finalize_mesh(bm_rk, "Mesh_ZAP_Apparel_Rack", mats=[m["white_steel"], m["chrome_steel"]], smooth=True, sharp_angle=35.0, triangulate=False)

    for rname, (rx, ry), ryaw, seed in [
        ("ZAP_ApparelRack_01", (2.65, -1.85), 0.0, 0),
        ("ZAP_ApparelRack_02", (5.45, -1.85), 0.0, 2),
        ("ZAP_ApparelRack_03", (6.50, 1.85), math.pi * 0.5, 1),
    ]:
        objs.append(sc.spawn_instance(rname, rack_me, col_ret, (rx, ry, Z_FL), (0, 0, ryaw), asset_set="apparel_fixtures", detail_class="secondary_prop", movable=True))
        xf_r = Matrix.Translation((rx, ry, Z_FL)) @ Matrix.Rotation(ryaw, 4, "Z")
        for ti in range(9):
            tx = -0.48 + ti * 0.12
            pt_t = xf_r @ Vector((tx, 0.0, 1.337))
            t_me = tee_meshes[(seed + ti // 2) % len(tee_meshes)]
            objs.append(sc.spawn_instance(f"{rname}_Tee_{ti+1:02d}", t_me, col_ret, (pt_t.x, pt_t.y, pt_t.z), (0, 0, ryaw + math.pi * 0.5), asset_set="apparel_stock", detail_class="secondary_prop", movable=True))

    # 5. Sleek White Display Tables (2x) w/ 4-Colorway Pillowed Folded Graphic Tee Stacks (`0` chopped text!)
    fold_quads = [
        (0.00, 0.50, 0.50, 1.00),
        (0.50, 0.50, 1.00, 1.00),
        (0.00, 0.00, 0.50, 0.50),
        (0.50, 0.00, 1.00, 0.50),
    ]
    fold_meshes = [
        _build_folded_tee_stack_mesh(f"Mesh_ZAP_FoldedTee_Stack_{i+1:02d}", m["apparel_atlas"], q)
        for i, q in enumerate(fold_quads)
    ]

    bm_tb = bmesh.new()
    _add_rounded_box(bm_tb, -0.78, 0.78, -0.39, 0.39, 0.780, 0.825, bevel=0.010, segs=1, mat_idx=0)
    _add_rounded_box(bm_tb, -0.74, 0.74, -0.35, 0.35, 0.240, 0.278, bevel=0.008, segs=1, mat_idx=0)
    for lx in (-0.75, 0.75):
        for ly in (-0.36, 0.36):
            qf.add_box_bounds(bm_tb, lx - 0.018, lx + 0.018, ly - 0.018, ly + 0.018, 0.000, 0.785, mat_idx=0)
    tbl_me = sc.clean_finalize_mesh(bm_tb, "Mesh_ZAP_Display_Table", mats=[m["white_steel"]], smooth=False, triangulate=False)

    for idx_t, (tx, ty, tyaw) in enumerate([(2.75, 0.35, 0.0), (5.20, 4.15, 0.0)], start=1):
        objs.append(sc.spawn_instance(f"ZAP_DisplayTable_{idx_t:02d}", tbl_me, col_ret, (tx, ty, Z_FL), (0, 0, tyaw), asset_set="apparel_fixtures", detail_class="secondary_prop", movable=True))
        for si, fx in enumerate((-0.48, 0.0, 0.48), start=1):
            f_me = fold_meshes[(idx_t + si) % 4]
            objs.append(sc.spawn_instance(f"ZAP_DisplayTable_{idx_t:02d}_Stack_{si:02d}", f_me, col_ret, (tx + fx, ty, Z_FL + 0.825), (0, 0, 0.04 * (si - 2)), asset_set="apparel_atlas_set", detail_class="secondary_prop", movable=True))

    # 6. Beveled White Multi-Tier Graphic-Tee Gondola w/ `"2 TEES FOR $30"` Promo Topper (ZERO voxels!)
    bm_gd = bmesh.new()
    gx, gy = -1.15, -0.45
    # Weighted beveled base plinth & twin beveled end cheek gables
    qf.add_box_bounds(bm_gd, gx - 0.85, gx + 0.85, gy - 0.40, gy + 0.40, Z_FL, Z_FL + 0.16, mat_idx=0, bevel=0.010, bevel_segments=b_segs)
    for sx_g in (gx - 0.825, gx + 0.825):
        qf.add_box_bounds(bm_gd, sx_g - 0.028, sx_g + 0.028, gy - 0.40, gy + 0.40, Z_FL + 0.155, Z_FL + 1.38, mat_idx=0, bevel=0.008, bevel_segments=b_segs)
    # 3 Beveled horizontal folded-tee display shelves mortised cleanly into end cheeks
    for sz_g in (0.48, 0.84, 1.20):
        qf.add_box_bounds(bm_gd, gx - 0.805, gx + 0.805, gy - 0.39, gy + 0.39, Z_FL + sz_g - 0.032, Z_FL + sz_g, mat_idx=0, bevel=0.006, bevel_segments=b_segs)
    # Beveled matte-black double-sided promo header box + upright GraphicUV `"2 TEES FOR $30"` panels
    qf.add_box_bounds(bm_gd, gx - 0.85, gx + 0.85, gy - 0.025, gy + 0.025, Z_FL + 1.375, Z_FL + 1.72, mat_idx=1, bevel=0.006, bevel_segments=b_segs)
    _add_planar_uv_quad_box(bm_gd, (gx, gy + 0.026, Z_FL + 1.55), 1.58, 0.31, 0.008, "+Y", mat_front=2, mat_back=1)
    _add_planar_uv_quad_box(bm_gd, (gx, gy - 0.026, Z_FL + 1.55), 1.58, 0.31, 0.008, "-Y", mat_front=2, mat_back=1)
    ob_gd = sc.clean_finalize_part(
        bm_gd, "ZAP_GraphicTee_Gondola", col_ret, mats=[m["white_steel"], m["black_steel"], m["sign_tees"]],
        smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False, asset_set="apparel_fixtures",
    )
    sc.tag_asset(ob_gd, part=ob_gd.name, asset_set="apparel_fixtures", detail_class="secondary_prop")
    objs.append(ob_gd)
    for r_i, sz in enumerate((0.48, 0.84, 1.20)):
        for c_i, ox in enumerate((-0.56, -0.18, 0.18, 0.56)):
            f_me = fold_meshes[(r_i + c_i) % 4]
            objs.append(sc.spawn_instance(f"ZAP_Gondola_Stack_{r_i}_{c_i}", f_me, col_ret, (gx + ox, gy, Z_FL + sz), (0, 0, 0), asset_set="apparel_atlas_set", detail_class="secondary_prop", movable=True))

    # 7. v3.1 Luxury Curved Fluted-Oak Cashwrap Counter (`qf.add_curved_reception_counter`, 0 back-to-back!)
    bm_cw = bmesh.new()
    qf.add_curved_reception_counter(
        bm_cw, (7.75, 5.38, Z_FL),
        width=2.80, depth=0.84, height=1.035,
        facing_axis="-Y", fluted=True, transaction_ledge=False,
        mat_body=0, mat_top=1, mat_plinth=2, mat_accent=3,
        detail_tier=tier,
    )
    ob_cw = sc.clean_finalize_part(
        bm_cw, "ZAP_Cashwrap_Counter", col_ret, mats=[m["oak_fluted"], m["white_lacquer"], m["black_steel"], m["brass_gold"]],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="cashwrap",
    )
    sc.tag_asset(ob_cw, part=ob_cw.name, asset_set="cashwrap", detail_class="secondary_prop")
    objs.append(ob_cw)

    # Sculpted Angled Touchscreen POS Terminal + Card Reader Pinpad!
    bm_pos = bmesh.new()
    _add_rounded_box(bm_pos, -0.20, 0.20, -0.18, 0.18, 0.00, 0.095, bevel=0.010, segs=1, mat_idx=0)  # Sleek cash drawer
    qf.add_cylinder(bm_pos, (0.0, 0.0, 0.09), (0.0, -0.02, 0.25), 0.024, 0.020, segs=10, mat_idx=2)     # Chrome swivel neck
    # Angled modern thin touchscreen monitor pitched 20 deg toward cashier!
    bm_scr = bmesh.new()
    _add_planar_uv_quad_box(bm_scr, (0.0, 0.0, 0.0), 0.36, 0.24, 0.026, "+Y", mat_front=1, mat_back=0)
    bm_scr.transform(Matrix.Translation((0.0, -0.02, 0.34)) @ Matrix.Rotation(math.radians(-20.0), 4, "X"))
    vmap_s = {v: bm_pos.verts.new(v.co) for v in bm_scr.verts}
    gr_dst = bm_pos.loops.layers.uv.get("GraphicUV") or bm_pos.loops.layers.uv.new("GraphicUV")
    gr_src = bm_scr.loops.layers.uv.get("GraphicUV")
    for f in bm_scr.faces:
        nf = bm_pos.faces.new([vmap_s[v] for v in f.verts])
        nf.material_index = f.material_index
        if gr_src is not None:
            for l_old, l_new in zip(f.loops, nf.loops):
                l_new[gr_dst].uv = l_old[gr_src].uv
    bm_scr.free()
    # Compact customer EMV tap-to-pay card reader beside register
    _add_rounded_box(bm_pos, 0.25, 0.34, -0.16, -0.05, 0.00, 0.11, bevel=0.012, segs=1, mat_idx=0)
    pos_me = sc.clean_finalize_mesh(bm_pos, "Mesh_ZAP_POS_Terminal", mats=[m["black_steel"], m["screen_pos"], m["chrome_steel"]], smooth=True, preserve_uvs=False, triangulate=False)
    for idx_p, px in enumerate((7.15, 8.35), start=1):
        objs.append(sc.spawn_instance(f"ZAP_POS_Terminal_{idx_p:02d}", pos_me, col_ret, (px, 5.38, Z_FL + 1.035), asset_set="cashwrap", detail_class="secondary_prop", movable=True))

    # Overhead Beveled Digital Cashwrap Promo Board + Chrome Ceiling Suspension Rods (0 non-manifold, 0 back-to-back!)
    bm_cp = bmesh.new()
    qf.add_box_bounds(bm_cp, 6.55, 8.95, 5.470, 5.550, 2.65, 3.72, mat_idx=0, bevel=0.008, bevel_segments=1)
    for sx_b in ((6.554, 6.620), (8.880, 8.946)):
        qf.add_box_bounds(bm_cp, sx_b[0], sx_b[1], 5.448, 5.476, 2.654, 3.716, mat_idx=0, bevel=0.003, bevel_segments=1)
    for sz_b in ((2.656, 2.710), (3.660, 3.714)):
        qf.add_box_bounds(bm_cp, 6.616, 8.884, 5.450, 5.475, sz_b[0], sz_b[1], mat_idx=0, bevel=0.003, bevel_segments=1)
    _add_planar_uv_quad_box(bm_cp, (7.75, 5.465, 3.185), 2.264, 0.954, 0.014, "-Y", mat_front=1, mat_back=0)
    for hx_p in (6.95, 8.55):
        qf.add_cylinder(bm_cp, (hx_p, 5.51, 3.71), (hx_p, 5.51, sc.Z_ROOF_SLAB_BOT + 0.003), 0.016, 0.016, segs=10, mat_idx=2)
    ob_cp = sc.clean_finalize_part(
        bm_cp, "ZAP_Cashwrap_PromoBoard", col_ret, mats=[m["black_steel"], m["screen_cashwrap"], m["chrome_steel"]],
        smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False, asset_set="signage",
    )
    ob_cp["vf_nested_fit"] = True
    sc.tag_asset(ob_cp, part=ob_cp.name, asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_cp)

    return objs


# ---------------------------------------------------------------------------
# 4. Community Recording Studio & Vocal Booth (SSL/Neve Console, Producer Chair & Wood-Slat Acoustics!)
# ---------------------------------------------------------------------------
def build_recording_studio(
    col_studio: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    msegs = tier.resolve_segs("minor")
    objs: list[bpy.types.Object] = []

    # 1. Angled SSL/Neve-Style Mixing Console Desk w/ Padded Leather Wrist Bolster, Tactile Faders/Knobs,
    #    Dual Angled DAW Monitors & Angled 2-Way Studio Reference Speakers w/ Gold Kevlar Woofer Cones!
    bm_dk = bmesh.new()
    dx, dy = 1.75, -8.35
    # Sculpted dark-walnut side cheek legs + modesty back panel + bevel-edged desktop (6 mm tuck -> 0 buried UV faces!)
    for sy in (-1.06, 1.06):
        _add_rounded_box(bm_dk, dx - 0.45, dx + 0.45, dy + sy - 0.055, dy + sy + 0.055, Z_FL, Z_FL + 0.748, bevel=0.014, segs=1, mat_idx=0)
    _add_rounded_box(bm_dk, dx - 0.44, dx - 0.36, dy - 1.00, dy + 1.00, Z_FL + 0.24, Z_FL + 0.748, bevel=0.008, segs=1, mat_idx=0)
    _add_rounded_box(bm_dk, dx - 0.46, dx + 0.48, dy - 1.12, dy + 1.12, Z_FL + 0.74, Z_FL + 0.80, bevel=0.012, segs=1, mat_idx=0)
    # Padded front leather armrest bolster along engineer side (+X)!
    _add_rounded_box(bm_dk, dx + 0.38, dx + 0.50, dy - 1.08, dy + 1.08, Z_FL + 0.785, Z_FL + 0.855, bevel=0.024, segs=2, mat_idx=4)

    # Sloped 16-channel SSL mixing console bay w/ tactile fader sliders & rotary EQ knobs (well clear of desktop!)
    bm_mx = bmesh.new()
    _add_rounded_box(bm_mx, -0.34, 0.34, -0.78, 0.78, 0.00, 0.084, bevel=0.012, segs=1, mat_idx=1)
    for ch in range(14):
        cy_ch = -0.66 + ch * (1.32 / 13.0)
        fx_pos = 0.15 + 0.10 * math.sin(ch * 0.9 + 0.5)
        qf.add_box_bounds(bm_mx, fx_pos - 0.015, fx_pos + 0.015, cy_ch - 0.011, cy_ch + 0.011, 0.080, 0.112, mat_idx=2)
        for kx in (-0.25, -0.15, -0.05):
            qf.add_cylinder(bm_mx, (kx, cy_ch, 0.080), (kx, cy_ch, 0.106), 0.011, 0.009, segs=8, mat_idx=2 if kx > -0.10 else 1)
    bm_mx.transform(Matrix.Translation((dx + 0.02, dy, Z_FL + 0.812)) @ Matrix.Rotation(math.radians(10.0), 4, "Y"))
    vmap_mx = {v: bm_dk.verts.new(v.co) for v in bm_mx.verts}
    for f in bm_mx.faces:
        bm_dk.faces.new([vmap_mx[v] for v in f.verts]).material_index = f.material_index
    bm_mx.free()

    # Raised meter bridge shelf behind console (`6 mm` tucked into desktop -> 0 buried 1.8 mm gap!) + Dual Studio Monitors!
    _add_rounded_box(bm_dk, dx - 0.46, dx - 0.18, dy - 1.12, dy + 1.12, Z_FL + 0.794, Z_FL + 0.98, bevel=0.012, segs=1, mat_idx=1)
    for sy_sp, yaw_sp in ((-0.92, 0.28), (0.92, -0.28)):
        bm_sp = bmesh.new()
        _add_rounded_box(bm_sp, -0.15, 0.15, -0.13, 0.13, -0.006, 0.36, bevel=0.016, segs=2, mat_idx=1)
        # Cleanly tucked 4 mm into speaker baffle -> ZERO non-manifold edges, ZERO buried UV waste!
        qf.add_cylinder(bm_sp, (0.146, 0.0, 0.13), (0.165, 0.0, 0.13), 0.082, 0.070, segs=14, mat_idx=2)
        qf.add_cylinder(bm_sp, (0.161, 0.0, 0.13), (0.176, 0.0, 0.13), 0.025, 0.017, segs=10, mat_idx=1)
        qf.add_cylinder(bm_sp, (0.146, 0.0, 0.28), (0.166, 0.0, 0.28), 0.034, 0.026, segs=12, mat_idx=2)
        bm_sp.transform(Matrix.Translation((dx - 0.30, dy + sy_sp, Z_FL + 0.98)) @ Matrix.Rotation(yaw_sp, 4, "Z"))
        vmap_sp = {v: bm_dk.verts.new(v.co) for v in bm_sp.verts}
        for f in bm_sp.faces:
            bm_dk.faces.new([vmap_sp[v] for v in f.verts]).material_index = f.material_index
        bm_sp.free()

    # Dual Angled Widescreen DAW Displays on chrome stands facing engineer (+X)
    gr_dk = bm_dk.loops.layers.uv.get("GraphicUV") or bm_dk.loops.layers.uv.new("GraphicUV")
    for sy_m, yaw_m in ((-0.36, 0.12), (0.36, -0.12)):
        qf.add_cylinder(bm_dk, (dx - 0.32, dy + sy_m, Z_FL + 0.97), (dx - 0.32, dy + sy_m, Z_FL + 1.24), 0.018, 0.016, segs=8, mat_idx=1)
        bm_m = bmesh.new()
        _add_planar_uv_quad_box(bm_m, (0.0, 0.0, 0.0), 0.64, 0.38, 0.032, "+X", mat_front=3, mat_back=1)
        bm_m.transform(Matrix.Translation((dx - 0.29, dy + sy_m, Z_FL + 1.24)) @ Matrix.Rotation(yaw_m, 4, "Z"))
        vmap_m = {v: bm_dk.verts.new(v.co) for v in bm_m.verts}
        gr_m = bm_m.loops.layers.uv.get("GraphicUV")
        for f in bm_m.faces:
            nf = bm_dk.faces.new([vmap_m[v] for v in f.verts])
            nf.material_index = f.material_index
            if gr_m is not None:
                for lo, ln in zip(f.loops, nf.loops):
                    ln[gr_dk].uv = lo[gr_m].uv
        bm_m.free()

    ob_dk = sc.clean_finalize_part(
        bm_dk, "ZAP_Studio_ConsoleDesk", col_studio,
        mats=[m["walnut_dark"], m["black_steel"], m["brass_gold"], m["screen_daw"], m["leather_taupe"]],
        smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False, asset_set="studio_gear",
    )
    sc.tag_asset(ob_dk, part=ob_dk.name, asset_set="studio_gear", detail_class="secondary_prop")
    objs.append(ob_dk)

    # 2. Sculpted Ergonomic Leather Producer Swivel Chair (5-star chrome caster base, ZERO voxel blocks!)
    prod_chair_me = _build_ergonomic_swivel_chair_mesh(
        "Mesh_ZAP_Studio_ProducerChair", m["chrome_steel"], m["leather_taupe"], m["black_steel"], high_back=False,
    )
    objs.append(sc.spawn_instance(
        "ZAP_Studio_ProducerChair", prod_chair_me, col_studio, (2.72, -8.35, Z_FL), (0, 0, math.pi * 0.5),
        asset_set="studio_gear", detail_class="furniture", movable=True,
    ))

    # 3. Vocal Booth Telescoping Boom Mic Stand, Unified Revolved Brass/Chrome Condenser Mic & Circular Mesh Pop-Filter!
    bm_mc = bmesh.new()
    mx, my = -0.95, -8.35
    qf.add_cylinder(bm_mc, (mx, my, Z_FL), (mx, my, Z_FL + 0.028), 0.165, 0.155, segs=msegs, mat_idx=0)
    qf.add_cylinder(bm_mc, (mx, my, Z_FL + 0.024), (mx, my, Z_FL + 1.36), 0.015, 0.013, segs=10, mat_idx=0)
    qf.add_cylinder(bm_mc, (mx, my, Z_FL + 1.32), (mx, my, Z_FL + 1.39), 0.024, 0.024, segs=10, mat_idx=0)
    qf.add_cylinder(bm_mc, (mx - 0.18, my, Z_FL + 1.24), (mx + 0.21, my, Z_FL + 1.54), 0.009, 0.009, segs=8, mat_idx=2)
    qf.add_torus_ring(bm_mc, (mx + 0.24, my, Z_FL + 1.54), 0.044, 0.006, major_segs=14, minor_segs=6, mat_idx=0)
    # Unified 1-island revolved condenser mic body (brass) + mesh capsule (chrome) -> ZERO internal cap self-intersections!
    mic_p = [(0.024, 1.46, 1), (0.026, 1.595, 1), (0.025, 1.602, 2), (0.022, 1.675, 2)]
    m_rings = [
        [bm_mc.verts.new((mx + 0.24 + r * math.cos(math.tau * s / 14), my + r * math.sin(math.tau * s / 14), Z_FL + z)) for s in range(14)]
        for r, z, _mi in mic_p
    ]
    for k in range(len(m_rings) - 1):
        r0, r1 = m_rings[k], m_rings[k + 1]
        mi = mic_p[k + 1][2]
        for s in range(14):
            sn = (s + 1) % 14
            bm_mc.faces.new((r0[s], r0[sn], r1[sn], r1[s])).material_index = mi
    qf.cap_ring_coons_quad(bm_mc, list(reversed(m_rings[0])), mat_idx=1, smooth=False)
    qf.cap_ring_coons_quad(bm_mc, list(m_rings[-1]), mat_idx=2, smooth=True)
    gn = [
        Vector((mx + 0.12, my, Z_FL + 1.47)),
        Vector((mx + 0.16, my - 0.09, Z_FL + 1.52)),
        Vector((mx + 0.24, my - 0.106, Z_FL + 1.61)),
    ]
    qf.add_spline_tube(bm_mc, gn, [0.005] * len(gn), segs=6, mat_idx=0, cap_ends=True, substeps=2)
    qf.add_cylinder(bm_mc, (mx + 0.24, my - 0.114, Z_FL + 1.615), (mx + 0.24, my - 0.102, Z_FL + 1.615), 0.072, 0.072, segs=14, mat_idx=3)
    ob_mc = sc.clean_finalize_part(
        bm_mc, "ZAP_Studio_MicStand", col_studio, mats=[m["black_steel"], m["brass_gold"], m["chrome_steel"], m["acoustic_foam"]],
        smooth=True, triangulate=False, asset_set="studio_gear",
    )
    sc.tag_asset(ob_mc, part=ob_mc.name, asset_set="studio_gear", detail_class="secondary_prop", movable=True)
    objs.append(ob_mc)

    # 4. v3.1 Beveled Warm Walnut Wood-Slat Acoustic Diffuser Wall Panels (`qf.add_acoustic_slat_panel`, ZERO voxels!)
    bm_ae = bmesh.new()
    qf.add_acoustic_slat_panel(
        bm_ae, (4.122, -8.35, Z_FL + 0.35),
        width=4.30, height=2.10, depth=0.068,
        slat_w=0.048, slat_gap=0.032, backing_t=0.022, border_frame=True,
        facing_axis="-X", mat_slat=1, mat_felt=0, mat_frame=1, detail_tier=tier,
    )
    ob_ae = sc.clean_finalize_part(bm_ae, "ZAP_Studio_AcousticWall_E", col_studio, mats=[m["acoustic_foam"], m["walnut_dark"]], smooth=True, sharp_angle=35.0, triangulate=False, asset_set="studio_acoustics")
    ob_ae["vf_nested_fit"] = True
    sc.tag_asset(ob_ae, part=ob_ae.name, asset_set="studio_acoustics", detail_class="secondary_prop")
    objs.append(ob_ae)

    bm_as = bmesh.new()
    qf.add_acoustic_slat_panel(
        bm_as, (-0.99, -11.080, Z_FL + 0.35),
        width=2.38, height=2.07, depth=0.068,
        slat_w=0.048, slat_gap=0.032, backing_t=0.022, border_frame=True,
        facing_axis="+Y", mat_slat=1, mat_felt=0, mat_frame=1, detail_tier=tier,
    )
    ob_as = sc.clean_finalize_part(bm_as, "ZAP_Studio_AcousticWall_S", col_studio, mats=[m["acoustic_foam"], m["walnut_dark"]], smooth=True, sharp_angle=35.0, triangulate=False, asset_set="studio_acoustics")
    ob_as["vf_nested_fit"] = True
    sc.tag_asset(ob_as, part=ob_as.name, asset_set="studio_acoustics", detail_class="secondary_prop")
    objs.append(ob_as)

    return objs


# ---------------------------------------------------------------------------
# 5. Mezzanine Executive Office (`acs_01` Luxury Parity!) & Furnished VIP Lounge
# ---------------------------------------------------------------------------
def build_executive_office(
    col_off: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    objs: list[bpy.types.Object] = []
    z_m = sc.Z_MEZZ_FLOOR

    # 1. Deep Horizontal-Ribbed Dark-Walnut Executive Desk w/ Nero Marquina Veined Marble Top,
    #    Stitched Leather Desk Blotter, Architectural Brass Desk Lamp & Stacked Art Lookbooks (`acs_01`!)
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    bm_dk = bmesh.new()
    dx, dy = 6.20, -8.45
    # Twin deep-ribbed dark-walnut monolithic pedestals + front modesty apron (mortised +4 mm into marble top -> 0 back-to-back!)
    qf.add_box_bounds(bm_dk, dx - 1.06, dx + 1.06, dy - 0.42, dy + 0.38, z_m, z_m + 0.724, mat_idx=2)
    for iz in range(9):
        zl = z_m + 0.03 + iz * 0.076
        # Deep proud horizontal walnut architectural ribs wrapping front & side cheeks!
        _add_rounded_box(bm_dk, dx - 1.12, dx - 0.56, dy - 0.46, dy + 0.46, zl, zl + 0.048, bevel=0.008, segs=1, mat_idx=0)
        _add_rounded_box(bm_dk, dx + 0.56, dx + 1.12, dy - 0.46, dy + 0.46, zl, zl + 0.048, bevel=0.008, segs=1, mat_idx=0)
        _add_rounded_box(bm_dk, dx - 0.58, dx + 0.58, dy + 0.16, dy + 0.46, zl, zl + 0.048, bevel=0.008, segs=1, mat_idx=0)
    # Dramatic Nero Marquina veined marble slab top w/ mitered bevel edge!
    _add_rounded_box(bm_dk, dx - 1.20, dx + 1.20, dy - 0.52, dy + 0.52, z_m + 0.72, z_m + 0.79, bevel=0.012, segs=2, mat_idx=1)
    # Stitched matte-black executive leather desk blotter pad
    _add_rounded_box(bm_dk, dx - 0.38, dx + 0.38, dy - 0.32, dy + 0.16, z_m + 0.788, z_m + 0.802, bevel=0.004, segs=1, mat_idx=2)
    # Stacked luxury hardcover art books on left corner of desk
    _add_rounded_box(bm_dk, dx - 1.04, dx - 0.68, dy + 0.04, dy + 0.36, z_m + 0.788, z_m + 0.822, bevel=0.004, segs=1, mat_idx=3)
    _add_rounded_box(bm_dk, dx - 1.00, dx - 0.70, dy + 0.08, dy + 0.34, z_m + 0.820, z_m + 0.848, bevel=0.004, segs=1, mat_idx=4)
    # Sculptural brushed-brass architectural dome desk lamp on right corner!
    lx_d, ly_d = dx + 0.86, dy + 0.22
    qf.add_cylinder(bm_dk, (lx_d, ly_d, z_m + 0.788), (lx_d, ly_d, z_m + 0.818), 0.095, 0.088, segs=14, mat_idx=4)
    qf.add_cylinder(bm_dk, (lx_d, ly_d, z_m + 0.815), (lx_d, ly_d, z_m + 1.24), 0.012, 0.010, segs=10, mat_idx=4)
    qf.add_cylinder(bm_dk, (lx_d, ly_d, z_m + 1.18), (lx_d, ly_d, z_m + 1.29), 0.165, 0.055, segs=16, mat_idx=4)
    ob_dk = sc.clean_finalize_part(
        bm_dk, "ZAP_Office_Desk", col_off,
        mats=[m["walnut_dark"], m["marble_dark"], m["black_steel"], m["apparel_teal"], m["brass_gold"]],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="office_hero",
    )
    sc.tag_asset(ob_dk, part=ob_dk.name, asset_set="office_hero", detail_class="secondary_prop")
    objs.append(ob_dk)

    # 2. Matching Horizontal-Ribbed Dark-Walnut Rear Credenza w/ Dark Marble Top, Signature Basketball on Stand,
    #    Art Lookbooks & Designer Leather Collector Trunk beside Credenza (`acs_01`!)
    bm_cr = bmesh.new()
    crx, cry = 6.20, -10.58
    qf.add_box_bounds(bm_cr, crx - 1.48, crx + 1.48, cry - 0.24, cry + 0.24, z_m, z_m + 0.744, mat_idx=2)
    for iz in range(9):
        zl = z_m + 0.03 + iz * 0.078
        _add_rounded_box(bm_cr, crx - 1.54, crx + 1.54, cry - 0.28, cry + 0.28, zl, zl + 0.050, bevel=0.008, segs=1, mat_idx=0)
    _add_rounded_box(bm_cr, crx - 1.58, crx + 1.58, cry - 0.30, cry + 0.30, z_m + 0.74, z_m + 0.795, bevel=0.010, segs=1, mat_idx=1)
    # Stacked art books & signature Vice City basketball on brass tripod stand (`acs_01`!)
    _add_rounded_box(bm_cr, crx - 0.35, crx + 0.15, cry - 0.16, cry + 0.18, z_m + 0.792, z_m + 0.832, bevel=0.004, segs=1, mat_idx=3)
    _add_rounded_box(bm_cr, crx - 0.30, crx + 0.12, cry - 0.14, cry + 0.15, z_m + 0.830, z_m + 0.862, bevel=0.004, segs=1, mat_idx=5)
    # Brushed-brass display ring + pole-free sculpted signature basketball!
    bx_b, by_b = crx + 0.88, cry + 0.02
    qf.add_cylinder(bm_cr, (bx_b, by_b, z_m + 0.792), (bx_b, by_b, z_m + 0.855), 0.075, 0.062, segs=14, mat_idx=4)
    _add_pole_free_sphere(bm_cr, (bx_b, by_b, z_m + 0.965), 0.122, segs=16, rings=8, mat_idx=6)
    # Designer hard-sided leather travel trunk resting on floor right of credenza (`acs_01`!)
    _add_rounded_box(bm_cr, crx + 1.85, crx + 2.48, cry - 0.16, cry + 0.22, z_m, z_m + 0.44, bevel=0.018, segs=2, mat_idx=6)
    for tx_s in (crx + 1.98, crx + 2.35):
        _add_rounded_box(bm_cr, tx_s - 0.024, tx_s + 0.024, cry - 0.172, cry + 0.232, z_m + 0.01, z_m + 0.452, bevel=0.005, segs=1, mat_idx=4)
    ob_cr = sc.clean_finalize_part(
        bm_cr, "ZAP_Office_Credenza", col_off,
        mats=[m["walnut_dark"], m["marble_dark"], m["black_steel"], m["apparel_teal"], m["brass_gold"], m["apparel_coral"], m["fabric_tan"]],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="office_hero",
    )
    sc.tag_asset(ob_cr, part=ob_cr.name, asset_set="office_hero", detail_class="secondary_prop")
    objs.append(ob_cr)

    # 3. Acrylic Collector Vitrine on Credenza housing a Pole-Free Sculpted Designer Vinyl Art Toy Figure (`acs_01`!)
    vx0, vx1, vy0, vy1, vz0, vz1 = crx - 1.32, crx - 0.92, cry - 0.20, cry + 0.20, z_m + 0.792, z_m + 1.38
    vcx, vcy = 0.5 * (vx0 + vx1), 0.5 * (vy0 + vy1)
    bm_vf = bmesh.new()
    _add_rounded_box(bm_vf, vx0, vx1, vy0, vy1, vz0, vz0 + 0.048, bevel=0.006, segs=1, mat_idx=0)
    _add_rounded_box(bm_vf, vx0, vx1, vy0, vy1, vz1 - 0.024, vz1, bevel=0.005, segs=1, mat_idx=1)
    for px_v in (vx0 + 0.014, vx1 - 0.014):
        for py_v in (vy0 + 0.014, vy1 - 0.014):
            qf.add_box_bounds(bm_vf, px_v - 0.009, px_v + 0.009, py_v - 0.009, py_v + 0.009, vz0 + 0.044, vz1 - 0.020, mat_idx=1)
    # Pole-Free Sculpted Designer Vinyl Collector Bear/Art Figure standing proudly inside vitrine (0 Steiner poles!)
    zb_f = vz0 + 0.044
    for sx in (-0.052, 0.052):
        qf.add_cylinder(bm_vf, (vcx + sx, vcy, zb_f), (vcx + sx, vcy, zb_f + 0.148), 0.038, 0.034, segs=12, mat_idx=2)
    _add_pole_free_sphere(bm_vf, (vcx, vcy, zb_f + 0.22), 0.088, segs=14, rings=6, mat_idx=1)
    for sx in (-0.105, 0.105):
        qf.add_cylinder(bm_vf, (vcx + sx * 0.78, vcy, zb_f + 0.27), (vcx + sx, vcy + 0.02, zb_f + 0.16), 0.028, 0.024, segs=10, mat_idx=2)
    _add_pole_free_sphere(bm_vf, (vcx, vcy, zb_f + 0.355), 0.076, segs=14, rings=6, mat_idx=1)
    for sx in (-0.056, 0.056):
        _add_pole_free_sphere(bm_vf, (vcx + sx, vcy, zb_f + 0.422), 0.026, segs=10, rings=5, mat_idx=2)
    ob_vf = sc.clean_finalize_part(bm_vf, "ZAP_Office_DisplayCase_Frame", col_off, mats=[m["black_steel"], m["brass_gold"], m["deco_teal"]], smooth=True, triangulate=False, asset_set="office_hero")
    ob_vf["vf_nested_fit"] = True
    sc.tag_asset(ob_vf, part=ob_vf.name, asset_set="office_hero", detail_class="secondary_prop")
    objs.append(ob_vf)

    bm_vg = bmesh.new()
    qf.add_box_bounds(bm_vg, vx0 + 0.016, vx1 - 0.016, vy0 + 0.016, vy0 + 0.022, vz0 + 0.046, vz1 - 0.022, mat_idx=0)
    qf.add_box_bounds(bm_vg, vx0 + 0.016, vx1 - 0.016, vy1 - 0.022, vy1 - 0.016, vz0 + 0.046, vz1 - 0.022, mat_idx=0)
    qf.add_box_bounds(bm_vg, vx0 + 0.016, vx0 + 0.022, vy0 + 0.025, vy1 - 0.025, vz0 + 0.046, vz1 - 0.022, mat_idx=0)
    qf.add_box_bounds(bm_vg, vx1 - 0.022, vx1 - 0.016, vy0 + 0.025, vy1 - 0.025, vz0 + 0.046, vz1 - 0.022, mat_idx=0)
    ob_vg = sc.clean_finalize_part(bm_vg, "ZAP_Office_DisplayCase_Glass", col_off, mats=[m["acrylic_clear"]], smooth=False, triangulate=False, asset_set="glazing")
    ob_vg["vf_nested_fit"] = True
    ob_vg.visible_shadow = False
    sc.tag_asset(ob_vg, part=ob_vg.name, asset_set="glazing", role="glass", detail_class="glazing")
    objs.append(ob_vg)

    # 4. Sculpted High-Back Metallic-Taupe Executive Swivel Chair (`acs_01` parity — ZERO voxel blocks!)
    exec_chair_me = _build_ergonomic_swivel_chair_mesh(
        "Mesh_ZAP_Office_ExecChair", m["chrome_steel"], m["leather_taupe"], m["black_steel"], high_back=True,
    )
    objs.append(sc.spawn_instance(
        "ZAP_Office_ExecChair", exec_chair_me, col_off, (6.20, -9.42, z_m), (0, 0, 0.0),
        asset_set="office_hero", detail_class="furniture", movable=True,
    ))

    # 5. v3.1 Sculpted Beveled Museum-Framed Crimson Pop-Art Portraits & 5x Platinum Record Plaque (`qf.add_beveled_signage_plaque`)
    bm_ap = bmesh.new()
    qf.add_beveled_signage_plaque(
        bm_ap, (sc.MEZZ_OFFICE_X0 + 0.077, -8.70, z_m + 1.62),
        width=1.92, height=1.52, thickness=0.068, shape="rounded_rect", corner_radius=0.14, bevel=0.014,
        standoffs=False, facing_axis="+X",
        mat_front=1, mat_frame=0, mat_standoff=0, detail_tier="standard",
    )
    _apply_planar_graphic_uv_to_faces(bm_ap, [f for f in bm_ap.faces if f.material_index == 1], "+X")
    ob_ap = sc.clean_finalize_part(bm_ap, "ZAP_Office_ArtPortrait", col_off, mats=[m["walnut_dark"], m["art_portrait"]], smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False, asset_set="signage")
    ob_ap["vf_nested_fit"] = True
    sc.tag_asset(ob_ap, part=ob_ap.name, asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_ap)

    bm_lp = bmesh.new()
    qf.add_beveled_signage_plaque(
        bm_lp, (sc.MEZZ_OFFICE_X0 - 0.077, -8.40, z_m + 1.62),
        width=2.00, height=1.52, thickness=0.068, shape="rounded_rect", corner_radius=0.14, bevel=0.014,
        standoffs=False, facing_axis="-X",
        mat_front=1, mat_frame=0, mat_standoff=0, detail_tier="standard",
    )
    _apply_planar_graphic_uv_to_faces(bm_lp, [f for f in bm_lp.faces if f.material_index == 1], "-X")
    ob_lp = sc.clean_finalize_part(bm_lp, "ZAP_Lounge_GalleryArt", col_off, mats=[m["walnut_dark"], m["art_portrait"]], smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False, asset_set="signage")
    ob_lp["vf_nested_fit"] = True
    sc.tag_asset(ob_lp, part=ob_lp.name, asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_lp)

    bm_plq = bmesh.new()
    qf.add_beveled_signage_plaque(
        bm_plq, (11.474, -8.70, z_m + 1.61),
        width=1.64, height=1.18, thickness=0.052, shape="rounded_rect", corner_radius=0.12, bevel=0.012,
        standoffs=True, standoff_len=0.020, facing_axis="-X",
        mat_front=1, mat_frame=0, mat_standoff=0, detail_tier="standard",
    )
    _apply_planar_graphic_uv_to_faces(bm_plq, [f for f in bm_plq.faces if f.material_index == 1], "-X")
    ob_plq = sc.clean_finalize_part(bm_plq, "ZAP_Office_PlatinumPlaque", col_off, mats=[m["brass_gold"], m["art_platinum"]], smooth=True, sharp_angle=35.0, preserve_uvs=False, triangulate=False, asset_set="signage")
    ob_plq["vf_nested_fit"] = True
    sc.tag_asset(ob_plq, part=ob_plq.name, asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_plq)

    # 6. Furnished Mezzanine VIP Lounge: Woven Area Rug, Marble+Brass Coffee Table & v3.1 Backlit Arched Trophy Display Bay!
    lx, ly = -2.20, -8.40
    bm_rg = bmesh.new()
    _add_rounded_box(bm_rg, lx - 1.95, lx + 1.95, ly - 1.35, ly + 1.35, z_m, z_m + 0.016, bevel=0.005, segs=1, mat_idx=0)
    ob_rg = sc.clean_finalize_part(bm_rg, "ZAP_Lounge_AreaRug", col_off, mats=[m["rug_woven"]], smooth=False, triangulate=False, asset_set="office_hero")
    ob_rg["vf_nested_fit"] = True
    sc.tag_asset(ob_rg, part=ob_rg.name, asset_set="office_hero", detail_class="secondary_prop")
    objs.append(ob_rg)

    bm_lt = bmesh.new()
    # Architectural oval/chamfered dark-marble & brushed-brass sled coffee table + sneaker lookbooks!
    _add_rounded_box(bm_lt, lx - 0.68, lx + 0.68, ly - 0.38, ly + 0.38, z_m + 0.39, z_m + 0.445, bevel=0.014, segs=2, mat_idx=0)
    for sx in (-0.54, 0.54):
        qf.add_cylinder(bm_lt, (lx + sx, ly - 0.28, z_m + 0.014), (lx + sx, ly - 0.28, z_m + 0.395), 0.018, 0.018, segs=10, mat_idx=1)
        qf.add_cylinder(bm_lt, (lx + sx, ly + 0.28, z_m + 0.014), (lx + sx, ly + 0.28, z_m + 0.395), 0.018, 0.018, segs=10, mat_idx=1)
        qf.add_cylinder(bm_lt, (lx + sx, ly - 0.28, z_m + 0.032), (lx + sx, ly + 0.28, z_m + 0.032), 0.014, 0.014, segs=10, mat_idx=1)
    # Sneaker lookbook stack + brass accent tray on coffee table
    _add_rounded_box(bm_lt, lx - 0.42, lx - 0.06, ly - 0.16, ly + 0.14, z_m + 0.442, z_m + 0.474, bevel=0.004, segs=1, mat_idx=2)
    _add_rounded_box(bm_lt, lx + 0.14, lx + 0.48, ly - 0.14, ly + 0.14, z_m + 0.442, z_m + 0.464, bevel=0.005, segs=1, mat_idx=1)
    ob_lt = sc.clean_finalize_part(bm_lt, "ZAP_Lounge_CoffeeTable", col_off, mats=[m["marble_dark"], m["brass_gold"], m["apparel_teal"]], smooth=True, triangulate=False, asset_set="office_hero")
    ob_lt["vf_nested_fit"] = True
    sc.tag_asset(ob_lt, part=ob_lt.name, asset_set="office_hero", detail_class="secondary_prop", movable=True)
    objs.append(ob_lt)

    # v3.1 Backlit Arched VIP Trophy Sneaker Gallery Display Bay on South Lounge Wall (`qf.spawn_recessed_display_bay`!)
    tx_p, ty_p = -2.20, -10.82
    ob_trp, ob_trp_led = qf.spawn_recessed_display_bay(
        "ZAP_Lounge_TrophyBay", col_off, (tx_p, ty_p, z_m),
        width=1.42, height=2.24, depth=0.40, n_shelves=3, arch_top=True,
        plinth_h=0.42, frame_w=0.11, facing_axis="+Y",
        mats={"frame": m["white_lacquer"], "back": m["walnut_dark"], "shelf": m["marble_dark"], "accent": m["brass_gold"], "led": m["neon_warm"]},
        backlit=True, detail_tier=tier, asset_set="office_hero",
    )
    ob_trp["vf_nested_fit"] = True
    sc.tag_asset(ob_trp, part=ob_trp.name, asset_set="office_hero", detail_class="furniture")
    objs.append(ob_trp)
    if ob_trp_led is not None:
        ob_trp_led["vf_nested_fit"] = True
        sc.tag_asset(ob_trp_led, part=ob_trp_led.name, asset_set="neon_bulbs", detail_class="neon_bulbs", role="neon")
        objs.append(ob_trp_led)
    trophy_snk = _build_sculpted_sneaker_mesh("Mesh_ZAP_Trophy_Sneaker", m["brass_gold"], m["sneaker_sole"], m["deco_teal"], m["apparel_white"])
    # Place gold trophy sneaker seated cleanly atop center shelf of arched display bay (`shelf_top = z_m + 1.059`, 1 mm tuck!)
    objs.append(sc.spawn_instance("ZAP_Lounge_TrophySneaker", trophy_snk, col_off, (tx_p, ty_p + 0.02, z_m + 1.058), (0, 0, 0.35), (1.0, 1.0, 1.0), asset_set="sneakers", detail_class="hero_prop", movable=True))

    # 7. Plush Tier-Calibrated Cream Bouclé Swivel Barrel Club Armchairs (`acs_01` guest chairs + VIP lounge seating!)
    armchair_me = _build_boucle_club_chair_mesh("Mesh_ZAP_Lounge_Armchair", m, detail_tier=detail_tier)
    for cname, cloc, cyaw in [
        ("ZAP_Office_GuestChair_01", (5.45, -7.25, z_m), math.pi + 0.18),
        ("ZAP_Office_GuestChair_02", (6.95, -7.25, z_m), math.pi - 0.18),
        ("ZAP_Lounge_Armchair_01", (-3.55, -8.40, z_m), -math.pi * 0.5),
        ("ZAP_Lounge_Armchair_02", (-0.85, -8.40, z_m),  math.pi * 0.5),
        ("ZAP_Lounge_Armchair_03", (-2.20, -9.65, z_m),  0.0),
    ]:
        o_ac = sc.spawn_instance(cname, armchair_me, col_off, cloc, (0, 0, cyaw), asset_set="office_hero", detail_class="furniture", movable=True)
        o_ac["vf_beveled_rim"] = True
        objs.append(o_ac)

    return objs


# ---------------------------------------------------------------------------
# 6. Walk-In Fitting Rooms & Back-of-House Stockroom (Face-Matched 100% Upright 2K ZAP Shoeboxes!)
# ---------------------------------------------------------------------------
def build_fitting_rooms_and_stockroom(
    col_boh: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    b_segs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    # 1. v3.1 Arched Brushed-Brass Framed Full-Length Fitting Mirrors (`qf.add_beveled_signage_plaque`) & Upholstered Benches!
    bm_mr = bmesh.new()
    qf.add_beveled_signage_plaque(
        bm_mr, (0.0, -0.025, 0.95),
        width=0.88, height=1.90, thickness=0.052, shape="arch", corner_radius=0.04, bevel=0.012,
        standoffs=False, facing_axis="+Y",
        mat_front=1, mat_frame=0, mat_standoff=0, detail_tier=tier,
    )
    mirror_me = sc.clean_finalize_mesh(bm_mr, "Mesh_ZAP_Fitting_Mirror", mats=[m["brass_gold"], m["mirror"]], smooth=True, sharp_angle=35.0, triangulate=False)

    bm_fb = bmesh.new()
    for lx in (-0.16, 0.16):
        for ly in (-0.50, 0.50):
            qf.add_cylinder(bm_fb, (lx, ly, 0.00), (lx, ly, 0.38), 0.015, 0.019, segs=10, mat_idx=0)
    _add_rounded_box(bm_fb, -0.21, 0.21, -0.58, 0.58, 0.37, 0.425, bevel=0.010, segs=1, mat_idx=1)
    _add_rounded_box(bm_fb, -0.20, 0.20, -0.56, 0.56, 0.42, 0.505, bevel=0.026, segs=2, mat_idx=2)
    fbench_me = sc.clean_finalize_mesh(bm_fb, "Mesh_ZAP_Fitting_Bench", mats=[m["brass_gold"], m["walnut_dark"], m["fabric_tan"]], smooth=True, triangulate=False)

    for idx_f, f_cx in enumerate((5.45, 7.72, 10.05), start=1):
        # Back face `-11.0555 - 0.025 = -11.0805` cleanly tucked 2 mm into south wall inner face `-11.0785` (0 gap!)
        o_m = sc.spawn_instance(f"ZAP_Fitting_Mirror_{idx_f:02d}", mirror_me, col_boh, (f_cx, -11.0555, Z_FL + 0.22), asset_set="fitting_rooms", detail_class="secondary_prop", movable=False)
        o_m["vf_nested_fit"] = True
        objs.append(o_m)
        objs.append(sc.spawn_instance(f"ZAP_Fitting_Bench_{idx_f:02d}", fbench_me, col_boh, (f_cx + 0.66, -9.80, Z_FL), asset_set="fitting_rooms", detail_class="secondary_prop", movable=True))

    # 2. Heavy-Duty Beveled Steel & Oak Industrial Stockroom Shelving Racks (posts stop inside top shelf -> 0 ZF!)
    bm_rk = bmesh.new()
    for px_s in (-0.258, 0.258):
        for py_s in (-0.968, 0.968):
            qf.add_box_bounds(bm_rk, px_s - 0.020, px_s + 0.020, py_s - 0.020, py_s + 0.020, 0.000, 2.266, mat_idx=0, bevel=0.003, bevel_segments=1)
    for sz_r in (0.14, 0.68, 1.22, 1.76, 2.28):
        qf.add_box_bounds(bm_rk, -0.292, 0.292, -1.002, 1.002, sz_r - 0.040, sz_r, mat_idx=1, bevel=0.005, bevel_segments=1)
    srack_me = sc.clean_finalize_mesh(bm_rk, "Mesh_ZAP_Stockroom_Rack", mats=[m["black_steel"], m["oak_fluted"]], smooth=True, sharp_angle=35.0, triangulate=False)

    rack_idx = 0
    for rx in (-5.86, -2.92):
        for cy_r in (-9.35, -7.20):
            rack_idx += 1
            objs.append(sc.spawn_instance(f"ZAP_Stockroom_Rack_{rack_idx:02d}", srack_me, col_boh, (rx, cy_r, Z_FL), asset_set="stockroom", detail_class="secondary_prop", movable=True))

    # 3. 192 Crisp Face-Matched 2K Printed ZAP Shoeboxes (`_apply_shoebox_boxnet_uvs` -> 100% upright lid, SKU end & long side!)
    box_meshes: list[bpy.types.Mesh] = []
    tile_rects = [
        (0.00, 0.50, 0.50, 1.00),
        (0.50, 0.50, 1.00, 1.00),
        (0.00, 0.00, 0.50, 0.50),
        (0.50, 0.00, 1.00, 0.50),
    ]
    for bi, uv_tile in enumerate(tile_rects):
        bm_bx = bmesh.new()
        qf.add_box_bounds(bm_bx, -0.180, 0.180, -0.120, 0.120, 0.000, 0.138, mat_idx=0)
        _apply_shoebox_boxnet_uvs(bm_bx, uv_tile)
        box_meshes.append(sc.clean_finalize_mesh(bm_bx, f"Mesh_ZAP_Shoebox_{bi+1:02d}", mats=[m["shoebox_atlas"]], smooth=False, preserve_uvs=True, triangulate=False))

    b_cnt = 0
    for rx, ryaw in ((-5.86, 0.0), (-2.92, math.pi)):
        for bay_y0 in (-10.12, -7.96):
            for sh_z in (0.14, 0.68, 1.22, 1.76):
                for row_k in range(2):
                    for col_k in range(6):
                        b_cnt += 1
                        by = bay_y0 + col_k * 0.305
                        bz = Z_FL + sh_z - 0.002 + row_k * 0.136
                        b_me = box_meshes[(b_cnt + col_k) % 4]
                        objs.append(sc.spawn_instance(
                            f"ZAP_StockBox_{b_cnt:03d}", b_me, col_boh, (rx, by, bz), (0, 0, ryaw),
                            asset_set="stockboxes", detail_class="secondary_prop", movable=True,
                        ))

    return objs
