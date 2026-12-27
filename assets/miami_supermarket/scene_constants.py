r"""Shared Multi-Datum Elevations, Architectural Grid, Toggle State, Clean Finalizers & CAD Import Helpers
for Sol Market — Miami Neighborhood Supermarket & Convenience Store (Velum Forge v1.3).

Coordinate System:
  - 1.0 unit = 1.0 meter
  - +X = East / Right (Produce, Deli/Bakery, Exterior Ice Merchandiser)
  - +Y = Front Storefront (+Y Forward, Street-Facing Entry, Canopy & Signage)
  - -Y = Rear Service & Loading Wall (Animated Sectional Bay Door, Steel Service Door, Louver Vents)
  - +Z = Up (Exterior walls, plinths, and ADA thresholds sit strictly flush at Z = 0.0000 m when include_roads=False)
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
from vflib import arch, core, detail, quadflow as qf  # noqa: E402

CAD_DIR = os.path.join(THIS_DIR, "cad")
TEX_SRC_DIR = os.path.join(THIS_DIR, "textures_src")

# ---------------------------------------------------------------------------
# Opt-In Toggle State & Active Detail Tier (ALL 4 Toggles Default = False)
# ---------------------------------------------------------------------------
INCLUDE_ROADS: bool = False
INCLUDE_BOTANICS: bool = False
DETAIL_TIER_NAME: str = "standard"

# ---------------------------------------------------------------------------
# Explicit Vertical Datums (Meters, flush Z = 0.0000 m when include_roads=False)
# ---------------------------------------------------------------------------
Z_BASE = 0.000
Z_SW = 0.000
Z_FLOOR_INT = 0.020
Z_PROP_FLOOR = 0.018    # Exact top surface of interior floor slabs -> 0.000 m flush contact for all interior fixtures!
Z_CEIL_RETAIL = 3.850
Z_CANOPY_BOT = 3.040
Z_CANOPY_TOP = 3.300
Z_ROOF_DECK = 4.650
Z_PARAPET_LOW = 5.550
Z_PARAPET_FRONT = 5.550
Z_SIGN_TOWER = 6.680

# Flush resting contact offset (0.0 for movable/instanced props!)
SEAT_EPS = 0.000

# ---------------------------------------------------------------------------
# Building Exterior & Interior Plan Bounds (22.0 m W x 15.0 m D)
# ---------------------------------------------------------------------------
BLDG_X0 = -11.00
BLDG_X1 = 11.00
BLDG_Y0 = -8.50
BLDG_Y1 = 6.50
WALL_T = 0.30

# Interior clear wall faces
INT_X0 = BLDG_X0 + WALL_T   # -10.70
INT_X1 = BLDG_X1 - WALL_T   # +10.70
INT_Y0 = BLDG_Y0 + WALL_T   # -8.20
INT_Y1 = BLDG_Y1 - WALL_T   # +6.20

# Stepped Front Parapet Return Split Y (East & West walls step up to Z_PARAPET_FRONT from Y >= PARAPET_STEP_Y)
PARAPET_STEP_Y = 3.20

# Interior Partition Wall separating Retail Sales Floor (Y > -3.18) & Rear Stockroom (Y < -3.42)
# Positioned cleanly ahead of Section 3 Bay Door interior audit camera (`Y = -3.85`) -> 100% unobstructed!
PART_Y_CENTER = -3.30
PART_WALL_T = 0.24
PART_Y_SOUTH = PART_Y_CENTER - 0.5 * PART_WALL_T  # -3.42 (stockroom north face)
PART_Y_NORTH = PART_Y_CENTER + 0.5 * PART_WALL_T  # -3.18 (retail back face)

# Front Storefront Openings (+Y Wall, Y = +6.50)
FRONT_ENTRY_X0 = -1.20
FRONT_ENTRY_X1 = 1.20
FRONT_ENTRY_H = 2.42

FRONT_WIN_W_X0 = -8.80
FRONT_WIN_W_X1 = -2.20
FRONT_WIN_E_X0 = 2.20
FRONT_WIN_E_X1 = 7.40
FRONT_WIN_Z0 = 0.74
FRONT_WIN_Z1 = 2.94

# East Side Deli High Clerestory Window (+X Wall, X = +11.00, cleanly North of range hood Y=-2.85..-1.15!)
EAST_WIN_Y0 = -0.75
EAST_WIN_Y1 = 1.75
EAST_WIN_Z0 = 2.25
EAST_WIN_Z1 = 3.15

# Rear Loading Bay Sectional Overhead Door (-Y Wall, Y = -8.50)
BAY_CENTER_X = -5.40
BAY_WIDTH = 3.20
BAY_HEIGHT = 3.15
BAY_OPEN_FRAC = 0.50
BAY_NAME = "Loading_Bay_Door"

# Rear Steel Personnel / Emergency Exit Door (-Y Wall, Y = -8.50)
REAR_DOOR_X = 2.80
REAR_DOOR_W = 1.08
REAR_DOOR_H = 2.24

# Rear Louver Ventilation Openings (-Y Wall, Y = -8.50)
REAR_VENT_XS = (6.10, 8.50)
REAR_VENT_W = 1.12
REAR_VENT_Z0 = 2.96
REAR_VENT_Z1 = 3.56

# Interior Double Swinging Stockroom Door (Partition Wall Y = -4.20)
STOCK_DOOR_X = -1.20
STOCK_DOOR_W = 1.80
STOCK_DOOR_H = 2.24

# Central Stepped Marquee Sign Tower Bounds (+Y Front)
TOWER_X0 = -4.40
TOWER_X1 = 4.40
WING_CROWN_X0 = -6.80
WING_CROWN_X1 = 6.80

# Front Cantilevered Canopy Bounds (+Y Front)
CANOPY_X0 = -10.85
CANOPY_X1 = 10.85
CANOPY_Y_FRONT = BLDG_Y1 + 1.85  # 8.35 m (6.1 ft overhang)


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
    """Update module-level toggles & detail tier cleanly."""
    global INCLUDE_ROADS, INCLUDE_BOTANICS, DETAIL_TIER_NAME
    INCLUDE_ROADS = bool(include_roads)
    INCLUDE_BOTANICS = bool(include_botanics)
    tier = detail.set_active_tier(detail_tier, high_poly=False)
    DETAIL_TIER_NAME = str(tier.name)
    return tier


def get_building_footprint(detail_tier: str | dict | None = None) -> arch.Footprint2D:
    """Canonical CCW exterior rectangular CBS footprint for Miami neighborhood supermarket."""
    tier_arg = detail_tier or DETAIL_TIER_NAME
    return arch.Footprint2D.from_corners(
        [
            (BLDG_X0, BLDG_Y0, 0.0, "rear"),
            (BLDG_X1, BLDG_Y0, 0.0, "east"),
            (BLDG_X1, BLDG_Y1, 0.0, "front"),
            (BLDG_X0, BLDG_Y1, 0.0, "west"),
        ],
        closed=True,
        detail_tier=tier_arg,
    )


# ---------------------------------------------------------------------------
# Clean BMesh & Mesh Finalizers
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
    qf.ensure_all_islands_outward(bm)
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
    qf.ensure_all_islands_outward(bm)
    pruned = _prune_unused_mats(bm, mats)
    return qf.finalize_part(
        bm, name, col, mats=pruned, smooth=smooth, sharp_angle=sharp_angle,
        auto_uv=auto_uv, preserve_uvs=preserve_uvs, triangulate=triangulate, weld_tol=0.0, asset_set=asset_set,
    )


# ---------------------------------------------------------------------------
# CAD Import Helper with `cad_bridge.apply_cad_shading_hygiene`
# ---------------------------------------------------------------------------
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
    glb_path = glb_filename if os.path.isabs(glb_filename) else os.path.join(CAD_DIR, glb_filename)
    if not os.path.isfile(glb_path):
        raise FileNotFoundError(f"CAD GLB missing: {glb_path}")

    before = set(bpy.data.objects)
    core.import_glb_meters(glb_path)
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
