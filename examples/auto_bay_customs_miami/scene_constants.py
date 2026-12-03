r"""Shared Multi-Datum Elevations, Architectural Grid, Toggle State, Clean Finalizers & CAD Import Helpers
for Auto Bay Customs — Miami (Velum Forge v1.3 Universal Engine).

Coordinate System:
  - 1.0 unit = 1.0 meter
  - +X = East / Right (Showroom & NW 28th St Cross-Street Corner)
  - +Y = South-Facing Street Frontage (NE 2nd Ave Boulevard & Drive-In Bays)
  - +Z = Up (Exact site plinth bottom at Z = 0.0000 m when include_roads=True,
             or exterior building walls flush at Z = 0.0000 m when include_roads=False)
"""
from __future__ import annotations

import json
import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
ENGINE_CAD = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "cad"))
for _p in (ENGINE_BLENDER, ENGINE_CAD):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cad_bridge  # noqa: E402
from vflib import arch, detail, quadflow as qf  # noqa: E402

CAD_DIR = os.path.join(THIS_DIR, "cad")
TEX_SRC_DIR = os.path.join(THIS_DIR, "textures_src")

# ---------------------------------------------------------------------------
# Explicit Multi-Datum Elevations (Meters) — Updated Dynamically by `configure_site_mode`
# ---------------------------------------------------------------------------
INCLUDE_ROADS: bool = True
INCLUDE_BOTANICS: bool = True
DETAIL_TIER_NAME: str = "high"

Z_BASE = 0.000
Z_ROAD = 0.300
Z_SW = 0.452
Z_SHIFT = 0.000  # 0.0 when include_roads=True, -0.452 when include_roads=False

Z_FLOOR_SHOP = 0.472
Z_FLOOR_SHOWROOM = 0.472

Z_BAY_TOP = Z_FLOOR_SHOP + 3.650        # 4.122 (or 3.670 when include_roads=False)
Z_CANOPY_WALL = Z_FLOOR_SHOP + 4.240    # 4.712
Z_CANOPY_FRONT = Z_FLOOR_SHOP + 4.060   # 4.532
Z_SHOWROOM_CEIL = Z_SW + 4.198          # 4.650
Z_TRUSS_BOT = Z_SW + 4.728              # 5.180
Z_ROOF_DECK = Z_SW + 5.428              # 5.880
Z_PARAPET_SHOP = Z_SW + 6.268           # 6.720
Z_PARAPET_SHOWROOM = Z_SW + 6.648       # 7.100
Z_PARAPET_TOWER = Z_SW + 8.028          # 8.480

# Flush floor seating offset (0.0 for movable/instanced objects thanks to qa_check flush-ground refinement!)
SEAT_EPS = 0.000

# ---------------------------------------------------------------------------
# Building & Site Plan Coordinates (Meters)
# ---------------------------------------------------------------------------
SITE_X0, SITE_X1 = -18.0, 18.0
SITE_Y0, SITE_Y1 = -14.0, 14.0

ROAD_FRONT_Y = 8.50
ROAD_SIDE_X = 13.50
CURB_CORNER_R = 2.40

BLDG_X0 = -14.00
BLDG_X1 = 11.20
BLDG_Y0 = -10.50
BLDG_Y1 = 3.50
WALL_T = 0.34

SHOWROOM_SPLIT_X = 3.60
CORNER_RAD = 2.00

# 3 Custom Auto Service Bays (front wall Y = BLDG_Y1 = 3.50)
# Index 0 -> Bay 03 (West, X=-10.4, HALF-OPEN 0.50), Index 1 -> Bay 02 (Center, X=-5.2, OPEN 1.0), Index 2 -> Bay 01 (East, X=0.0, OPEN 1.0)
BAY_CENTERS = (-10.40, -5.20, 0.00)
BAY_WIDTH = 4.20
BAY_HEIGHT = 3.65
BAY_OPEN_FRACTIONS = (0.50, 1.00, 1.00)
BAY_NAMES = ("BayDoor_03", "BayDoor_02", "BayDoor_01")

# Rear service door X centers (aligned cleanly with interior walkable corridors!)
REAR_SHOP_DOOR_X = -8.10
REAR_SHOWROOM_DOOR_X = 9.95
REAR_DOOR_W = 1.08
REAR_DOOR_H = 2.24

# Front showroom double entry door X bounds
FRONT_ENTRY_X0 = 4.08
FRONT_ENTRY_X1 = 6.12
FRONT_ENTRY_H = 2.48

# Showroom Interior Bounds
SH_X0 = SHOWROOM_SPLIT_X + 0.14   # 3.74
SH_X1 = BLDG_X1 - WALL_T          # 10.86
SH_Y0 = BLDG_Y0 + WALL_T          # -10.16
SH_Y1 = BLDG_Y1 - WALL_T          # 3.16

# Workshop Interior Bounds
WP_X0 = BLDG_X0 + WALL_T          # -13.66
WP_X1 = SHOWROOM_SPLIT_X - 0.14   # 3.46
WP_Y0 = BLDG_Y0 + WALL_T          # -10.16
WP_Y1 = BLDG_Y1 - WALL_T          # 3.16


def load_spec_defaults() -> dict:
    """Load default toggles & detail tier from sibling `asset_spec.json`."""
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
    include_roads: bool = True,
    include_botanics: bool = True,
    detail_tier: str = "high",
) -> detail.DetailTierSpec:
    """Update module-level datums cleanly for `include_roads=True` (diorama) vs `False` (flush Z=0 walls)."""
    global INCLUDE_ROADS, INCLUDE_BOTANICS, DETAIL_TIER_NAME
    global Z_BASE, Z_ROAD, Z_SW, Z_SHIFT, Z_FLOOR_SHOP, Z_FLOOR_SHOWROOM
    global Z_BAY_TOP, Z_CANOPY_WALL, Z_CANOPY_FRONT, Z_SHOWROOM_CEIL
    global Z_TRUSS_BOT, Z_ROOF_DECK, Z_PARAPET_SHOP, Z_PARAPET_SHOWROOM, Z_PARAPET_TOWER

    INCLUDE_ROADS = bool(include_roads)
    INCLUDE_BOTANICS = bool(include_botanics)
    tier = detail.resolve_detail_tier(detail_tier, high_poly=True)
    DETAIL_TIER_NAME = str(tier.name)

    Z_BASE = 0.000
    if INCLUDE_ROADS:
        Z_ROAD = 0.300
        Z_SW = 0.452
        Z_SHIFT = 0.000
    else:
        Z_ROAD = 0.000
        Z_SW = 0.000
        Z_SHIFT = -0.452

    Z_FLOOR_SHOP = Z_SW + 0.020
    Z_FLOOR_SHOWROOM = Z_SW + 0.020
    Z_BAY_TOP = Z_FLOOR_SHOP + BAY_HEIGHT
    Z_CANOPY_WALL = Z_FLOOR_SHOP + 4.240
    Z_CANOPY_FRONT = Z_FLOOR_SHOP + 4.060
    Z_SHOWROOM_CEIL = Z_SW + 4.198
    Z_TRUSS_BOT = Z_SW + 4.728
    Z_ROOF_DECK = Z_SW + 5.428
    Z_PARAPET_SHOP = Z_SW + 6.268
    Z_PARAPET_SHOWROOM = Z_SW + 6.648
    Z_PARAPET_TOWER = Z_SW + 8.028
    return tier


def z_abs(z_with_roads: float) -> float:
    """Translate a legacy road-mode absolute Z elevation cleanly into the active site datum."""
    return float(z_with_roads) + Z_SHIFT


def get_building_footprint(detail_tier: str | dict | None = None) -> arch.Footprint2D:
    """Canonical CCW exterior building footprint with exact G1 tangent-filleted SE corner."""
    tier_arg = detail_tier or DETAIL_TIER_NAME
    return arch.Footprint2D.from_corners(
        [
            (BLDG_X0, BLDG_Y0, 0.0, "rear"),
            (BLDG_X1, BLDG_Y0, 0.0, "east"),
            (BLDG_X1, BLDG_Y1, CORNER_RAD, "front"),
            (BLDG_X0, BLDG_Y1, 0.0, "west"),
        ],
        closed=True,
        detail_tier=tier_arg,
    )


def get_showroom_inner_footprint(detail_tier: str | dict | None = None, *, embed: float = 0.04) -> arch.Footprint2D:
    """Curved-clipped showroom interior footprint (strictly inside exterior shell — zero SE poke-through!)."""
    tier_arg = detail_tier or DETAIL_TIER_NAME
    r_inner = max(0.25, CORNER_RAD - WALL_T + embed)
    return arch.Footprint2D.from_corners(
        [
            (SHOWROOM_SPLIT_X + 0.02, BLDG_Y0 + WALL_T - embed, 0.0),
            (BLDG_X1 - WALL_T + embed, BLDG_Y0 + WALL_T - embed, 0.0),
            (BLDG_X1 - WALL_T + embed, BLDG_Y1 - WALL_T + embed, r_inner),
            (SHOWROOM_SPLIT_X + 0.02, BLDG_Y1 - WALL_T + embed, 0.0),
        ],
        closed=True,
        detail_tier=tier_arg,
    )


# ---------------------------------------------------------------------------
# Clean Finalizers (Zero duplicate verts, zero degenerate faces, zero unused slots!)
# ---------------------------------------------------------------------------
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


def clean_finalize_mesh(
    bm: bmesh.types.BMesh,
    name: str,
    mats: list | None = None,
    *,
    smooth: bool = True,
    sharp_angle: float = 35.0,
    auto_uv: bool = True,
    preserve_uvs: bool = False,
    triangulate: bool = True,
    weld_tol: float = 2e-5,
    dissolve_degen: bool = True,
) -> bpy.types.Mesh:
    _sanitize_bmesh(bm, weld_tol=weld_tol, dissolve_degen=dissolve_degen)
    if not triangulate:
        ngons = [f for f in bm.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
    pruned = _prune_unused_mats(bm, mats)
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
    triangulate: bool = True,
    asset_set: str | None = None,
    weld_tol: float = 2e-5,
    dissolve_degen: bool = True,
) -> bpy.types.Object:
    _sanitize_bmesh(bm, weld_tol=weld_tol, dissolve_degen=dissolve_degen)
    if not triangulate:
        ngons = [f for f in bm.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
    pruned = _prune_unused_mats(bm, mats)
    return qf.finalize_part(
        bm, name, col, mats=pruned, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=auto_uv, preserve_uvs=preserve_uvs, triangulate=triangulate, weld_tol=0.0, asset_set=asset_set,
    )


# ---------------------------------------------------------------------------
# CAD Import Helper (Preserves ob.matrix_world + supports local mat_fn zoning)
# ---------------------------------------------------------------------------
def import_cad_into_bmesh(
    bm: bmesh.types.BMesh,
    glb_filename: str,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    *,
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    mat_idx: int = 0,
    mat_fn=None,
) -> list[bmesh.types.BMFace]:
    """Import a `cad_bridge.py` 1:1m watertight GLB directly into `bm` with full Euler placement & mat_fn."""
    glb_path = glb_filename if os.path.isabs(glb_filename) else os.path.join(CAD_DIR, glb_filename)
    if not os.path.isfile(glb_path):
        raise FileNotFoundError(f"CAD GLB missing: {glb_path}")

    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=glb_path)
    new_obs = [o for o in bpy.data.objects if o not in before]

    rot_m = (
        Matrix.Rotation(rot_euler[2], 4, "Z")
        @ Matrix.Rotation(rot_euler[1], 4, "Y")
        @ Matrix.Rotation(rot_euler[0], 4, "X")
    )
    xf_world = Matrix.Translation(Vector(location)) @ rot_m @ Matrix.Scale(scale, 4)

    added_faces: list[bmesh.types.BMFace] = []
    for ob in new_obs:
        if ob.type == "MESH" and ob.data is not None:
            bm_tmp = bmesh.new()
            bm_tmp.from_mesh(ob.data)
            bm_tmp.transform(ob.matrix_world)
            vmap = {}
            local_cos = {}
            for v in bm_tmp.verts:
                local_cos[v.index] = v.co.copy()
                vmap[v.index] = bm.verts.new(xf_world @ v.co)
            for f in bm_tmp.faces:
                try:
                    nf = bm.faces.new([vmap[v.index] for v in f.verts])
                    if mat_fn is not None:
                        c_loc = sum((local_cos[v.index] for v in f.verts), Vector()) / len(f.verts)
                        nf.material_index = int(mat_fn(c_loc))
                    else:
                        nf.material_index = int(mat_idx)
                    added_faces.append(nf)
                except ValueError:
                    pass
            bm_tmp.free()

    for ob in new_obs:
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data is not None and data.users == 0 and isinstance(data, bpy.types.Mesh):
            bpy.data.meshes.remove(data)
    return added_faces


def build_cad_mesh(
    glb_filename: str,
    mesh_name: str,
    mats: list | None = None,
    *,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: float = 1.0,
    mat_idx: int = 0,
    mat_map: dict[str, int] | None = None,
    mat_fn=None,
    sharp_angle_deg: float = 30.0,
    planar_crease_deg: float = 8.0,
) -> bpy.types.Mesh:
    """Import a single- or multi-part CAD GLB into a clean Blender Mesh with `cad_bridge.apply_cad_shading_hygiene`.

    Supports exact per-subpart material assignment (`mat_map`, eliminating jagged Delaunay material boundaries)
    and bakes crisp flat-vs-curved B-Rep normals (`WEIGHTED_NORMAL` + planar patch boundaries -> 0 star shading!).
    """
    glb_path = glb_filename if os.path.isabs(glb_filename) else os.path.join(CAD_DIR, glb_filename)
    if not os.path.isfile(glb_path):
        raise FileNotFoundError(f"CAD GLB missing: {glb_path}")

    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=glb_path)
    bpy.context.view_layer.update()
    new_obs = [o for o in bpy.data.objects if o not in before]

    rot_m = (
        Matrix.Rotation(rot_euler[2], 4, "Z")
        @ Matrix.Rotation(rot_euler[1], 4, "Y")
        @ Matrix.Rotation(rot_euler[0], 4, "X")
    )
    xf_world = Matrix.Translation(Vector(location)) @ rot_m @ Matrix.Scale(scale, 4)

    bm = bmesh.new()
    for ob in new_obs:
        if ob.type != "MESH" or ob.data is None:
            continue
        ob_mat_idx = int(mat_idx)
        if mat_map:
            low_name = ob.name.lower()
            for key, m_i in mat_map.items():
                if key.lower() in low_name:
                    ob_mat_idx = int(m_i)
                    break
        bm_tmp = bmesh.new()
        bm_tmp.from_mesh(ob.data)
        bm_tmp.transform(ob.matrix_world)
        vmap = {}
        local_cos = {}
        for v in bm_tmp.verts:
            local_cos[v.index] = v.co.copy()
            vmap[v.index] = bm.verts.new(xf_world @ v.co)
        for f in bm_tmp.faces:
            try:
                nf = bm.faces.new([vmap[v.index] for v in f.verts])
                if mat_fn is not None:
                    c_loc = sum((local_cos[v.index] for v in f.verts), Vector()) / len(f.verts)
                    nf.material_index = int(mat_fn(c_loc))
                else:
                    nf.material_index = ob_mat_idx
            except ValueError:
                pass
        bm_tmp.free()

    for ob in new_obs:
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data is not None and data.users == 0 and isinstance(data, bpy.types.Mesh):
            bpy.data.meshes.remove(data)

    _sanitize_bmesh(bm, weld_tol=1e-5, dissolve_degen=True)
    pruned = _prune_unused_mats(bm, mats)
    if any(len(f.verts) > 3 for f in bm.faces):
        bmesh.ops.triangulate(bm, faces=list(bm.faces), quad_method="FIXED", ngon_method="BEAUTY")
    qf.ensure_all_islands_outward(bm)

    old_me = bpy.data.meshes.get(mesh_name)
    if old_me is not None and old_me.users == 0:
        bpy.data.meshes.remove(old_me)
    me = bpy.data.meshes.new(mesh_name)
    bm.to_mesh(me)
    bm.free()
    if pruned:
        for mt in pruned:
            if mt is not None:
                me.materials.append(mt)

    # Unwrap & clamp UVs BEFORE applying B-Rep planar split-normal hygiene
    tmp_ob = bpy.data.objects.new(f"__vf_cad_tmp_{mesh_name}", me)
    bpy.context.scene.collection.objects.link(tmp_ob)
    try:
        if len(me.polygons) > 0:
            uv_l = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
            me.uv_layers.active = uv_l
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            tmp_ob.select_set(True)
            bpy.context.view_layer.objects.active = tmp_ob
            try:
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.015, scale_to_bounds=False)
                bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.012)
                bpy.ops.object.mode_set(mode="OBJECT")
            finally:
                if bpy.context.mode != "OBJECT":
                    bpy.ops.object.mode_set(mode="OBJECT")
                tmp_ob.select_set(False)
            for uvd in uv_l.data:
                uvd.uv.x = min(0.999, max(0.001, float(uvd.uv.x)))
                uvd.uv.y = min(0.999, max(0.001, float(uvd.uv.y)))
        cad_bridge.apply_cad_shading_hygiene(
            tmp_ob,
            sharp_angle_deg=sharp_angle_deg,
            planar_crease_deg=planar_crease_deg,
            use_weighted_normals=True,
        )
        final_me = tmp_ob.data
        final_me.name = mesh_name
    finally:
        bpy.data.objects.remove(tmp_ob, do_unlink=True)
    return final_me


def tag_asset(
    ob: bpy.types.Object,
    *,
    part: str | None = None,
    asset_set: str = "hero",
    role: str = "solid",
    detail_class: str | None = None,
    instanced: bool = False,
    movable: bool = False,
    is_bulb: bool = False,
    cad_source: bool = False,
) -> bpy.types.Object:
    """Apply consistent Velum Forge v1.3 & Sun City metadata tags to a mesh object."""
    ob["sc_part"] = part or ob.name
    ob["sc_role"] = role
    ob["vf_asset_set"] = asset_set
    if detail_class:
        ob["vf_detail_class"] = str(detail_class)
    if instanced:
        ob["vf_instanced"] = True
    if movable:
        ob["vf_movable"] = True
    if cad_source:
        ob["vf_cad_source"] = True
    if is_bulb:
        ob["vf_is_bulb"] = True
        ob["sc_role"] = "neon"
        ob["vf_asset_set"] = "neon_bulbs"
        ob["vf_detail_class"] = "neon_bulbs"
    return ob
