r"""Shared Datums, Exact Locked ZAP Exterior Footprint, World Anchor Metadata & Clean Finalizers
for ZAP Flagship Store (Project Americas / Vice City — Collins Ave & 7th Street).

Coordinate System (Canonical 1:1 m Velum Forge Build Space):
  - 1.0 unit = 1.0 real meter (scaled 4.0x via core.ARCH_SCALE for Project Americas `.blend`)
  - Exact ZAP Origin in `Project Americas10.blend` (`Vice City` scene):
      WORLD_ORIGIN_BU = (3731.5461, -5207.1875, 3.6819)  @ 4.0 BU / meter!
  - +Y = North (7th Street Storefront Elevation)
  - -X = West (Collins Avenue Storefront Elevation & Curved Corner Sail)
  - +X = East (Feature Mural Wall & Stepped NE Wing)
  - -Y = South (Rear Alley facing Delbia Media — Service Exit, Louver Vents & Mezzanine)
  - +Z = Up (Exterior walls & plinths strictly flush at Z = 0.0000 m, matching Sidewalk_077!)
"""
from __future__ import annotations

import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
if ENGINE_BLENDER not in sys.path:
    sys.path.insert(0, ENGINE_BLENDER)

from vflib import arch, core, detail, quadflow as qf  # noqa: E402

TEX_SRC_DIR = os.path.join(THIS_DIR, "textures_src")
REF_DIR = os.path.join(THIS_DIR, "references")

# Exact anchor of `ZAP` collection in `D:\Blender\Blender Saves\Project Americas10.blend` (4.0 BU = 1.0 m)
PA_WORLD_ORIGIN_BU = (3731.5461, -5207.1875, 3.6819)
PA_SCALE_BU_PER_M = 4.0
PA_ROBLOX_PACKAGE_ID = "111045887477739"

# ---------------------------------------------------------------------------
# Opt-In Toggles (ALL 4 OFF by default per user choice & Velum Forge Rule 1)
# ---------------------------------------------------------------------------
INCLUDE_ROADS: bool = False
INCLUDE_BOTANICS: bool = False
DETAIL_TIER_NAME: str = "standard"

# ---------------------------------------------------------------------------
# Explicit Vertical Datums (Meters, locked to original ZAP blockout heights!)
# ---------------------------------------------------------------------------
Z_BASE = 0.000             # Exact sidewalk datum (3.6819 BU in Vice City)
Z_FLOOR_INT = 0.020        # Finished polished-concrete retail floor top
Z_MEZZ_BOT = 2.700         # Ground-floor ceiling under mezzanine (Stockroom / Studio / Fitting Rooms)
Z_MEZZ_FLOOR = 2.920       # Finished mezzanine & Executive Office floor top (220 mm structural slab)
Z_CANOPY_BOT = 3.858       # Exact original `Roof_ZP` Collins Ave canopy soffit (19.114 BU)
Z_CANOPY_TOP = 4.120       # Exact original `Roof_ZP` Collins Ave canopy top (20.164 BU)
Z_TRACK_LIGHT = 4.520      # Suspended white architectural lighting track grid height
Z_HVAC_DUCT = 4.920        # Centerline of exposed galvanized spiral HVAC main ducts
Z_JOIST_BOT = 5.200        # Bottom chord of exposed dark-steel open-web ceiling bar-joists
Z_OFFICE_CEIL = 5.420      # Drop ceiling inside Executive Office (100 mm plenum below Z_ROOF_SLAB_BOT)
Z_ROOF_SLAB_BOT = 5.520    # Underside of main roof slab
Z_ROOF_DECK = 5.666        # Exact original `Floor_ZP` roof deck top (26.344 BU)
Z_PARAPET_LOW = 6.266      # Main uniform roof parapet height (+0.60 m curb above roof deck)
Z_PARAPET_COLLINS = 7.111  # Exact original `Walls_ZP` West Collins Ave 3-bay parapet top (32.127 BU)
Z_PARAPET_NORTH = 8.656    # Exact original `Decoration_Walls_ZP` North 7th St parapet frame top (38.308 BU)
Z_SAIL_PEAK = 9.087        # Exact original `LordKnowsWhatreTheseShapes_ZP` curved corner sail peak (40.030 BU)

WALL_T = 0.2625            # Exact 1.05 BU Project Americas structural wall thickness!

# ---------------------------------------------------------------------------
# Exact Locked ZAP Outer Perimeter Corners (CCW in XY, meters relative to ZAP origin)
# Extracted verbatim from `Walls_ZP` in `Project Americas10.blend` — ZERO resizing or moving!
# ---------------------------------------------------------------------------
ZAP_OUTER_CORNERS_CCW: list[tuple[float, float, float, str]] = [
    # Start at NW corner of 7th Street main frontage, walking Counter-Clockwise (outward normals!)
    (-2.995,  9.022, 0.0, "nw_entry_north"),    # -> (-4.763,  5.790) L=3.684m  [MAIN DOUBLE ENTRANCE]
    (-4.763,  5.790, 0.0, "nw_entry_corner"),   # -> (-6.893,  4.695) L=2.395m  [CORNER SHOWCASE WINDOW]
    (-6.893,  4.695, 0.0, "nw_recess_0"),       # -> (-6.716,  3.990) L=0.727m  [curved recess behind pillar]
    (-6.716,  3.990, 0.0, "nw_recess_1"),       # -> (-6.492,  3.222) L=0.800m
    (-6.492,  3.222, 0.0, "nw_recess_2"),       # -> (-6.227,  2.382) L=0.881m
    (-6.227,  2.382, 0.0, "nw_recess_3"),       # -> (-6.019,  1.747) L=0.668m
    (-6.019,  1.747, 0.0, "collins_step"),      # -> (-7.248,  1.386) L=1.281m
    (-7.248,  1.386, 0.0, "collins_north_bay"), # -> (-6.156, -1.779) L=3.348m  [COLLINS NORTH WINDOW]
    (-6.156, -1.779, 0.0, "collins_main"),      # -> (-6.854,-11.341) L=9.588m  [COLLINS AVE 3-BAY WINDOWS]
    (-6.854,-11.341, 0.0, "south_alley"),       # -> (10.938,-11.341) L=17.792m [REAR ALLEY / SERVICE DOOR]
    (10.938,-11.341, 0.0, "se_chamfer"),        # -> (11.736,-10.358) L=1.266m
    (11.736,-10.358, 0.0, "east_mural_wall"),   # -> (11.736,  0.145) L=10.503m [FULL-HEIGHT MURAL WALL]
    (11.736,  0.145, 0.0, "east_step_in"),      # -> (11.025,  0.145) L=0.711m
    (11.025,  0.145, 0.0, "east_recess"),       # -> (10.261,  3.145) L=3.096m
    (10.261,  3.145, 0.0, "east_step_out"),     # -> (11.461,  3.145) L=1.200m
    (11.461,  3.145, 0.0, "east_north_bay"),    # -> (10.906,  7.420) L=4.311m  [EAST SHOWCASE WINDOW]
    (10.906,  7.420, 0.0, "north_step_e"),      # -> ( 9.172,  7.420) L=1.734m
    ( 9.172,  7.420, 0.0, "north_jog_e"),       # -> ( 8.900,  8.489) L=1.103m
    ( 8.900,  8.489, 0.0, "north_mid_bay"),     # -> ( 6.084,  8.489) L=2.816m  [7TH ST EAST WINDOW]
    ( 6.084,  8.489, 0.0, "north_jog_w"),       # -> ( 5.992,  9.022) L=0.541m
    ( 5.992,  9.022, 0.0, "north_main_7th"),    # -> (-2.995,  9.022) L=8.987m  [7TH ST TWIN CURTAIN WALLS]
]

# Interior South-Wing Partition Datums (Stockroom / Studio / Fitting Rooms + Mezzanine Office)
PART_Y_FRONT = -5.40       # North face of South-wing enclosed zone (Studio Portal + Mezzanine front edge)
PART_WALL_T = 0.20
STOCK_STUDIO_X = -2.40     # Partition separating SW Stockroom (X < -2.40) & Recording Studio (-2.40 < X < +4.20)
VOCAL_CONTROL_X = 0.40     # Glass acoustic partition inside Studio (Vocal Booth < 0.40 < Control Room)
STUDIO_FITTING_X = 4.20    # Partition separating Recording Studio & SE Fitting Rooms (X > +4.20)
MEZZ_OFFICE_X0 = 1.40      # West wall of Mezzanine Executive Office (Open lounge/landing X < 1.40, Office X > 1.40)

# White Powder-Coated Open-Riser Spiral Staircase Center (acs_04 right of mural!)
STAIR_CX = 8.95
STAIR_CY = -3.65
STAIR_R_OUT = 1.32
STAIR_R_IN = 0.14


def load_spec_defaults() -> dict:
    spec_path = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(spec_path):
        try:
            with open(spec_path, encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            pass
    return {}


def configure_site_mode(
    *,
    include_roads: bool = False,
    include_botanics: bool = False,
    detail_tier: str = "standard",
) -> detail.DetailTierSpec:
    global INCLUDE_ROADS, INCLUDE_BOTANICS, DETAIL_TIER_NAME
    INCLUDE_ROADS = bool(include_roads)
    INCLUDE_BOTANICS = bool(include_botanics)
    tier = detail.set_active_tier(detail_tier, high_poly=False)
    DETAIL_TIER_NAME = str(tier.name)
    return tier


def get_building_footprint(detail_tier: str | dict | None = None) -> arch.Footprint2D:
    """Return ZAP's exact locked CCW exterior footprint (zero resizing or shifting)."""
    tier_arg = detail_tier or DETAIL_TIER_NAME
    return arch.Footprint2D.from_corners(
        ZAP_OUTER_CORNERS_CCW,
        closed=True,
        detail_tier=tier_arg,
    )


def _prune_unused_mats(bm: bmesh.types.BMesh, mats: list | None) -> list | None:
    if not mats:
        return mats
    used = sorted({f.material_index for f in bm.faces if 0 <= f.material_index < len(mats)})
    if len(used) == len(mats):
        return mats
    remap = {old_i: new_i for new_i, old_i in enumerate(used)}
    for f in bm.faces:
        f.material_index = remap.get(f.material_index, 0)
    return [mats[i] for i in used]


def _sanitize_bmesh(bm: bmesh.types.BMesh, weld_tol: float = 2e-5, dissolve_degen: bool = True) -> None:
    if weld_tol > 0.0:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=weld_tol)
    if dissolve_degen:
        bmesh.ops.dissolve_degenerate(bm, dist=1.5e-5, edges=list(bm.edges))
    bad_faces = [f for f in bm.faces if f.calc_area() < 1e-9]
    if bad_faces:
        bmesh.ops.delete(bm, geom=bad_faces, context="FACES")
    for v in list(bm.verts):
        if not v.link_faces:
            bm.verts.remove(v)


def _assign_fast_box_uvs(bm: bmesh.types.BMesh) -> None:
    """Instant pure-BMesh chart-based right-handed box UV packer (zero EDIT-mode stalls, 0 zero-area UVs,
    0 OOB, strict `det(J) > 0` on all 6 axes, and 0.0% UV overlap even on concave shells & revolved domes!).
    Full atlas smart_project + pack_islands still runs cleanly per atlas set inside `bake_and_sync.py`.
    """
    if not bm.faces:
        return
    bm.normal_update()
    uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    bm.faces.ensure_lookup_table()

    # Classify each face by dominant 6-axis normal direction
    face_key: list[str] = []
    for f in bm.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        if az >= ax and az >= ay:
            face_key.append("+Z" if n.z >= 0.0 else "-Z")
        elif ay >= ax:
            face_key.append("+Y" if n.y >= 0.0 else "-Y")
        else:
            face_key.append("+X" if n.x >= 0.0 else "-X")

    # Right-handed orthonormal (u_axis, v_axis, depth_axis) per 6-axis direction (`u x v == +normal` -> det(J) > 0!)
    axis_map = {
        "+X": (Vector((0.0,  1.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector(( 1.0, 0.0, 0.0))),
        "-X": (Vector((0.0, -1.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector((-1.0, 0.0, 0.0))),
        "+Y": (Vector((-1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector(( 0.0, 1.0, 0.0))),
        "-Y": (Vector(( 1.0, 0.0, 0.0)), Vector((0.0, 0.0, 1.0)), Vector(( 0.0,-1.0, 0.0))),
        "+Z": (Vector(( 1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector(( 0.0, 0.0, 1.0))),
        "-Z": (Vector((-1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector(( 0.0, 0.0,-1.0))),
    }

    # Partition into edge-connected charts sharing dominant axis & consistent outward normal (no foldbacks!)
    visited: set[int] = set()
    charts: list[tuple[str, list[bmesh.types.BMFace]]] = []
    for f0 in bm.faces:
        if f0.index in visited:
            continue
        k0 = face_key[f0.index]
        stack = [f0]
        visited.add(f0.index)
        chart: list[bmesh.types.BMFace] = []
        while stack:
            cur = stack.pop()
            chart.append(cur)
            cn = cur.normal
            for e in cur.edges:
                if len(e.link_faces) != 2:
                    continue
                nf = e.link_faces[0] if e.link_faces[1] is cur else e.link_faces[1]
                if nf.index in visited or face_key[nf.index] != k0:
                    continue
                if cn.dot(nf.normal) < 0.65:
                    continue
                visited.add(nf.index)
                stack.append(nf)
        charts.append((k0, chart))

    # Measure 2D projected bounding box of every chart in world-meter scale
    chart_boxes: list[tuple[float, float, float, float, float, float, str, list[bmesh.types.BMFace]]] = []
    total_area_2d = 0.0
    for k0, ch_faces in charts:
        u_ax, v_ax, _n_ax = axis_map[k0]
        vs = {v for f in ch_faces for v in f.verts}
        us = [float(v.co.dot(u_ax)) for v in vs]
        ws = [float(v.co.dot(v_ax)) for v in vs]
        u0, u1 = min(us), max(us)
        v0, v1 = min(ws), max(ws)
        du = max(1e-4, u1 - u0)
        dv = max(1e-4, v1 - v0)
        chart_boxes.append((du, dv, u0, v0, du, dv, k0, ch_faces))
        total_area_2d += du * dv

    # Shelf-pack charts sorted by height descending (guaranteed non-overlapping rects in [0.005, 0.995]^2!)
    chart_boxes.sort(key=lambda c: (-c[1], -c[0]))
    pad_m = max(1e-4, 0.006 * math.sqrt(max(total_area_2d, 1e-6)))
    target_w = max(
        max((c[0] + pad_m for c in chart_boxes), default=1.0),
        1.15 * math.sqrt(max(total_area_2d + len(chart_boxes) * (pad_m * pad_m * 16.0), 1e-6)),
    )
    placed: list[tuple[float, float, float, float, float, float, str, list[bmesh.types.BMFace]]] = []
    cur_x = 0.0
    cur_y = 0.0
    row_h = 0.0
    max_x = 0.0
    for du, dv, u0, v0, _du2, _dv2, k0, ch_faces in chart_boxes:
        if cur_x > 0.0 and cur_x + du + pad_m > target_w:
            cur_x = 0.0
            cur_y += row_h + pad_m
            row_h = 0.0
        placed.append((cur_x, cur_y, u0, v0, du, dv, k0, ch_faces))
        cur_x += du + pad_m
        max_x = max(max_x, cur_x)
        row_h = max(row_h, dv)
    total_w = max(1e-4, max_x)
    total_h = max(1e-4, cur_y + row_h)
    scale = 0.980 / max(total_w, total_h)
    off_u = 0.010
    off_v = 0.010

    for px, py, u0, v0, du, dv, k0, ch_faces in placed:
        u_ax, v_ax, _n_ax = axis_map[k0]
        for f in ch_faces:
            for lp in f.loops:
                lu = float(lp.vert.co.dot(u_ax)) - u0
                lv = float(lp.vert.co.dot(v_ax)) - v0
                uu = max(0.002, min(0.998, off_u + (px + lu) * scale))
                vv = max(0.002, min(0.998, off_v + (py + lv) * scale))
                lp[uv_lay].uv = (uu, vv)


def clean_finalize_mesh(
    bm: bmesh.types.BMesh,
    name: str,
    mats: list | None = None,
    *,
    smooth: bool = True,
    sharp_angle: float = 35.0,
    auto_uv: bool = True,
    preserve_uvs: bool = False,
    triangulate: bool = False,
    weld_tol: float = 2e-5,
    dissolve_degen: bool = True,
) -> bpy.types.Mesh:
    _sanitize_bmesh(bm, weld_tol=weld_tol, dissolve_degen=dissolve_degen)
    if not triangulate:
        ngons = [f for f in bm.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
    qf.ensure_all_islands_outward(bm)
    pruned = _prune_unused_mats(bm, mats)
    if auto_uv and not preserve_uvs:
        _assign_fast_box_uvs(bm)
        return qf.finalize_mesh_data(
            bm, name, mats=pruned, smooth=smooth, sharp_angle=sharp_angle,
            auto_uv=False, preserve_uvs=True, triangulate=triangulate, weld_tol=0.0,
        )
    return qf.finalize_mesh_data(
        bm, name, mats=pruned, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=auto_uv, preserve_uvs=preserve_uvs, triangulate=triangulate, weld_tol=0.0,
    )


def clean_finalize_part(
    bm: bmesh.types.BMesh,
    name: str,
    col: bpy.types.Collection,
    mats: list | None = None,
    *,
    smooth: bool = True,
    sharp_angle: float = 35.0,
    auto_uv: bool = True,
    preserve_uvs: bool = False,
    triangulate: bool = False,
    asset_set: str | None = None,
    weld_tol: float = 2e-5,
    dissolve_degen: bool = True,
) -> bpy.types.Object:
    _sanitize_bmesh(bm, weld_tol=weld_tol, dissolve_degen=dissolve_degen)
    if not triangulate:
        ngons = [f for f in bm.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
    qf.ensure_all_islands_outward(bm)
    pruned = _prune_unused_mats(bm, mats)
    if auto_uv and not preserve_uvs:
        _assign_fast_box_uvs(bm)
        return qf.finalize_part(
            bm, name, col, mats=pruned, smooth=smooth, sharp_angle=sharp_angle,
            auto_uv=False, preserve_uvs=True, triangulate=triangulate, weld_tol=0.0, asset_set=asset_set,
        )
    return qf.finalize_part(
        bm, name, col, mats=pruned, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=auto_uv, preserve_uvs=preserve_uvs, triangulate=triangulate, weld_tol=0.0, asset_set=asset_set,
    )


def tag_asset(
    ob: bpy.types.Object,
    *,
    part: str | None = None,
    asset_set: str | None = None,
    detail_class: str = "secondary_prop",
    movable: bool = False,
    instanced: bool = False,
    role: str | None = None,
    arch_role: str | None = None,
) -> bpy.types.Object:
    if part:
        ob["vf_part"] = str(part)
    if asset_set:
        ob["vf_asset_set"] = str(asset_set)
    ob["vf_detail_class"] = str(detail_class)
    if movable:
        ob["vf_movable"] = True
    if instanced:
        ob["vf_instanced"] = True
    if role:
        ob["sc_role"] = str(role)
        if role == "neon":
            ob["vf_is_bulb"] = True
            ob["vf_asset_set"] = "neon_bulbs"
    if arch_role:
        ob["vf_arch_role"] = str(arch_role)
    return ob


def spawn_instance(
    name: str,
    mesh_data: bpy.types.Mesh,
    col: bpy.types.Collection,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    *,
    asset_set: str | None = None,
    detail_class: str = "secondary_prop",
    movable: bool = True,
    role: str | None = None,
) -> bpy.types.Object:
    ob = bpy.data.objects.new(name, mesh_data)
    col.objects.link(ob)
    ob.location = location
    ob.rotation_euler = rot_euler
    ob.scale = scale
    tag_asset(
        ob,
        part=name,
        asset_set=asset_set,
        detail_class=detail_class,
        movable=movable,
        instanced=True,
        role=role,
    )
    return ob
