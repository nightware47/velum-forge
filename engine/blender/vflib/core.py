"""Scene, collection, naming and metadata helpers shared by every Sun City asset.

Conventions (see tools/blender/README.md):
- Model in real-world meters. +Y = forward (bow / front), +X = right (starboard), +Z = up.
  The FBX export bakes `STUDS_PER_METER` into the vertices and the FBX axis conversion maps
  Blender +Y -> Roblox -Z, which is a Roblox part's LookVector.
- Every exported mesh carries `sc_part` (the MeshPart it is merged into).
- Empties named `SOCKET_<Name>` become Roblox Attachments; `SEAT_<Name>` become Seats.
"""

import math
import os

import bpy
from mathutils import Matrix, Vector

STUDS_PER_METER = 3.0  # 1.8 m human ~= 5.4 studs (non-architecture default)
ARCH_SCALE = 4.0  # 4x architectural scale factor matching Project Americas (1 BU = 1 stud)
ARCH_STUDS_PER_METER = 4.0  # 4.0 studs/m (~9.6 stud doors matching Project Americas9)
PROJECT_UNIT_SCALE = 0.1
PROJECT_LENGTH_UNIT = "CENTIMETERS"

LIB_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_BLENDER_DIR = os.path.dirname(LIB_DIR)
REPO_ROOT = os.path.dirname(os.path.dirname(TOOLS_BLENDER_DIR))
ASSET_ROOT = os.path.join(REPO_ROOT, "examples")
PROJECT_WORKSPACE_TEMPLATE = os.path.join(TOOLS_BLENDER_DIR, "templates", "americas_workspace.blend")


def _default_design_output_dir() -> str:
    env_dir = os.environ.get("VELUM_DESIGN_OUTPUT_DIR")
    if env_dir:
        return env_dir
    home = os.path.expanduser("~")
    onedrive_desk = os.path.join(home, "OneDrive", "Desktop", "Design Model Output")
    if os.path.isdir(os.path.join(home, "OneDrive", "Desktop")):
        return onedrive_desk
    return os.path.join(home, "Desktop", "Design Model Output")


DESIGN_OUTPUT_DIR = _default_design_output_dir()


def log(*args):
    print("[vflib]", *args)


def V(x=0.0, y=0.0, z=0.0):
    return Vector((x, y, z))


def ensure_object_mode():
    if bpy.context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass


# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------
_DATA_COLLECTIONS = ("meshes", "curves", "lights", "cameras")


def _free_data(data):
    if data is None or data.users:
        return
    for attr in _DATA_COLLECTIONS:
        coll = getattr(bpy.data, attr)
        try:
            if coll.get(data.name) == data:
                coll.remove(data)
                return
        except (TypeError, ReferenceError):
            continue


def clear_collection(col):
    """Delete every object (and child collection) inside `col`, freeing their data."""
    for child in list(col.children):
        clear_collection(child)
        bpy.data.collections.remove(child)
    for ob in list(col.objects):
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        _free_data(data)


def fresh_collection(name, parent=None):
    """Return an empty collection called `name` linked under `parent` (scene root by default).

    Re-running a build script therefore only touches its own collection.
    """
    ensure_object_mode()
    col = bpy.data.collections.get(name)
    if col is None:
        col = bpy.data.collections.new(name)
    else:
        clear_collection(col)
    parent = parent or bpy.context.scene.collection
    if parent.children.get(col.name) is None:
        parent.children.link(col)
    return col


def set_collection_visible(col, visible=True):
    col.hide_viewport = not visible
    col.hide_render = not visible
    lc = _find_layer_collection(bpy.context.view_layer.layer_collection, col.name)
    if lc:
        lc.exclude = False
        lc.hide_viewport = not visible


def set_collection_tree_visible(col, visible=True):
    """Recursively show or hide `col` and all descendant child collections."""
    set_collection_visible(col, visible=visible)
    for child in col.children:
        set_collection_tree_visible(child, visible=visible)


def _find_layer_collection(lc, name):
    if lc.collection.name == name:
        return lc
    for child in lc.children:
        found = _find_layer_collection(child, name)
        if found:
            return found
    return None


def objects_in(col, types=("MESH",), recursive=True):
    obs = col.all_objects if recursive else col.objects
    return [o for o in obs if types is None or o.type in types]


# ---------------------------------------------------------------------------
# Objects & metadata
# ---------------------------------------------------------------------------
def link(ob, col, parent=None):
    col.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    return ob


def tag(ob, part=None, role=None, **props):
    """Attach Sun City export metadata to an object (stored as custom properties)."""
    if part is not None:
        ob["sc_part"] = part
    if role is not None:
        ob["sc_role"] = role
    for k, v in props.items():
        ob["sc_" + k] = v
    return ob


def empty(name, col, location=(0, 0, 0), rotation=(0, 0, 0), size=0.1, display="PLAIN_AXES", parent=None):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_type = display
    ob.empty_display_size = size
    ob.location = location
    ob.rotation_euler = rotation
    return link(ob, col, parent)


def socket(name, col, location, rotation=(0, 0, 0), parent_part=None, **props):
    """Create a `SOCKET_<name>` empty. Exported as a Roblox Attachment named `name`.

    Local axes: +Y = look (forward), +Z = up, and +Z is also the hinge axis when the socket
    drives a HingeConstraint. `parent_part` names the MeshPart that should own the attachment
    (defaults to the PrimaryPart).
    """
    ob = empty("SOCKET_" + name, col, location, rotation, size=0.12, display="ARROWS")
    ob["sc_socket"] = name
    if parent_part:
        ob["sc_parent_part"] = parent_part
    for k, v in props.items():
        ob["sc_" + k] = v
    return ob


def seat(name, col, location, yaw_deg=0.0, driver=False, size=(2.0, 1.0, 2.0)):
    """Create a `SEAT_<name>` empty. Exported as VehicleSeat (driver) or Seat. Faces local +Y."""
    ob = empty("SEAT_" + name, col, location, (0, 0, math.radians(yaw_deg)), size=0.25, display="CUBE")
    ob["sc_seat"] = name
    ob["sc_driver"] = bool(driver)
    ob["sc_size_studs"] = list(size)
    return ob


def world_bbox(objs):
    """Axis-aligned world bounding box (min, max) of evaluated mesh objects."""
    lo = Vector((1e18, 1e18, 1e18))
    hi = Vector((-1e18, -1e18, -1e18))
    any_pts = False
    for ob in objs:
        if ob.type != "MESH":
            continue
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, w))
            hi = Vector(map(max, hi, w))
            any_pts = True
    if not any_pts:
        return Vector(), Vector()
    return lo, hi


def axis_matrix(location, axis):
    """Matrix whose local +Z points along `axis`, translated to `location`."""
    axis = Vector(axis).normalized()
    rot = axis.to_track_quat("Z", "Y").to_matrix().to_4x4()
    return Matrix.Translation(Vector(location)) @ rot


# ---------------------------------------------------------------------------
# Project Americas Unit System, Workspaces & 4x Architecture Scaling Helpers
# ---------------------------------------------------------------------------
_BAY_META_SCALAR_KEYS = (
    "z_floor",
    "z_bay_top",
    "z_overhead",
    "r_elbow",
    "panel_height",
    "door_height",
    "door_width",
    "d_max",
    "L_vert",
    "L_total",
)
_BAY_META_VECTOR_KEYS = ("track_origin_blender",)
_BAY_META_POINT_LIST_KEYS = ("track_points_local", "track_points_world")


def apply_project_units(scene=None):
    """Apply Project Americas scene units (`Metric`, `0.1`, `Centimeters`, `Separate Units = False`)."""
    sc = scene or bpy.context.scene
    u = sc.unit_settings
    u.system = "METRIC"
    u.scale_length = PROJECT_UNIT_SCALE
    u.length_unit = PROJECT_LENGTH_UNIT
    u.use_separate = False
    u.system_rotation = "DEGREES"
    u.mass_unit = "KILOGRAMS"
    u.time_unit = "SECONDS"
    u.temperature_unit = "CELSIUS"
    try:
        sc.view_settings.view_transform = "Khronos PBR Neutral"
        sc.view_settings.look = "None"
    except Exception:
        pass
    return sc


def get_scene_scale(scene=None) -> float:
    """Return applied scene spatial multiplier (`1.0` canonical meters, `4.0` for 4x architecture)."""
    sc = scene or bpy.context.scene
    try:
        val = float(sc.get("vf_scene_scale", 1.0) or 1.0)
        return val if val > 1e-6 else 1.0
    except (TypeError, ValueError):
        return 1.0


def import_glb_meters(filepath: str, **kwargs):
    """Import a 1:1m glTF/GLB at exact meter Blender Units regardless of `scene.unit_settings.scale_length`."""
    sc = bpy.context.scene
    prev_sl = float(sc.unit_settings.scale_length)
    sc.unit_settings.scale_length = 1.0
    try:
        return bpy.ops.import_scene.gltf(filepath=str(filepath), **kwargs)
    finally:
        sc.unit_settings.scale_length = prev_sl


def frame_all_viewports(scene=None, *, objs=None, dist_mult: float = 2.35):
    """Center every 3D viewport across all workspaces onto the scene's mesh bounding box.

    Prevents small 1:1 m assets (weapons, props, UGC) from opening off-screen when using the
    city-scale Project Americas 11-workspace template (whose default Modeling/Shading cameras sit
    ~398 m away at Z = +246 m).
    """
    from mathutils import Euler  # local import to keep module header minimal

    sc = scene or bpy.context.scene
    if objs is None:
        objs = [
            o for o in sc.objects
            if o.type == "MESH"
            and not o.hide_viewport
            and not o.name.startswith(("VF_", "Floor", "Backdrop", "Studio"))
        ]
    lo, hi = world_bbox(objs) if objs else (Vector(), Vector())
    span = hi - lo
    if span.length > 1e-4:
        ctr = 0.5 * (lo + hi)
        rad = max(0.08, span.length * 0.5)
    else:
        ctr = Vector((0.0, 0.0, 0.25))
        rad = 0.65

    q_hero = Euler((math.radians(76.0), 0.0, math.radians(-125.0)), "XYZ").to_quaternion()
    dist = max(0.25, rad * float(dist_mult))
    clip_s = min(0.01, max(0.001, rad * 0.01))
    clip_e = max(1000.0, rad * 500.0)

    for ws in bpy.data.workspaces:
        for scr in ws.screens:
            for ar in scr.areas:
                if ar.type != "VIEW_3D":
                    continue
                sp = ar.spaces.active
                r3d = getattr(sp, "region_3d", None)
                if r3d is None:
                    continue
                r3d.view_location = ctr
                r3d.view_distance = dist
                r3d.view_rotation = q_hero
                r3d.view_perspective = "PERSP"
                sp.clip_start = clip_s
                sp.clip_end = clip_e
    return ctr, dist


def save_blend_framed(
    filepath: str,
    scene=None,
    *,
    objs=None,
    dist_mult: float = 2.35,
    compress: bool = False,
):
    """Frame all 3D viewports cleanly onto the scene meshes and save the `.blend` file.

    Guarantees small `1:1 m` assets (weapons, props, UGC) never open off-screen in the
    city-scale Project Americas 11-workspace layout.
    """
    sc = scene or bpy.context.scene
    ctr, dist = frame_all_viewports(sc, objs=objs, dist_mult=dist_mult)
    out_path = os.path.abspath(str(filepath))
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=bool(compress))
    return out_path, ctr, dist


def reset_scene_with_project_layout(*, clear_objects=True, scene_scale=1.0, template_path=None):
    """Reset the Blender scene to the Project Americas 11-workspace layout + `0.1/cm` units."""
    ensure_object_mode()
    tpl = template_path or PROJECT_WORKSPACE_TEMPLATE
    if clear_objects and os.path.isfile(tpl):
        bpy.ops.wm.open_mainfile(filepath=tpl)
    elif clear_objects:
        for ob in list(bpy.data.objects):
            d = ob.data
            bpy.data.objects.remove(ob, do_unlink=True)
            _free_data(d)
        for col in list(bpy.data.collections):
            bpy.data.collections.remove(col)
    sc = apply_project_units(bpy.context.scene)
    sc["vf_scene_scale"] = float(scene_scale)
    frame_all_viewports(sc)
    wm = getattr(bpy.context, "window_manager", None)
    if wm and getattr(wm, "windows", None) and "Layout" in bpy.data.workspaces:
        wm.windows[0].workspace = bpy.data.workspaces["Layout"]
    return sc


def _scale_meta_record(meta: dict, factor: float) -> dict:
    out = dict(meta)
    for k in _BAY_META_SCALAR_KEYS:
        if k in out and out[k] is not None:
            out[k] = round(float(out[k]) * factor, 6)
    if "hinge_zs" in out and isinstance(out["hinge_zs"], (list, tuple)):
        out["hinge_zs"] = [round(float(z) * factor, 6) for z in out["hinge_zs"]]
    for k in _BAY_META_VECTOR_KEYS:
        if k in out and isinstance(out[k], (list, tuple)):
            out[k] = [round(float(v) * factor, 6) for v in out[k]]
    for k in _BAY_META_POINT_LIST_KEYS:
        if k in out and isinstance(out[k], list):
            out[k] = [[round(float(v) * factor, 6) for v in pt] for pt in out[k]]
    return out


def _scale_action_fcurves(actions, factor: float) -> None:
    seen_acts = set()
    for act in actions:
        if act is None or act.as_pointer() in seen_acts:
            continue
        seen_acts.add(act.as_pointer())
        fcurves = []
        if hasattr(act, "layers") and act.layers:
            for layer in act.layers:
                for strip in layer.strips:
                    for slot in getattr(act, "slots", ()):
                        cb = strip.channelbag(slot)
                        if cb:
                            fcurves.extend(list(cb.fcurves))
        elif hasattr(act, "fcurves"):
            fcurves.extend(list(act.fcurves))
        for fc in fcurves:
            if fc.data_path == "location" or fc.data_path.endswith(".location"):
                for kp in fc.keyframe_points:
                    kp.co.y *= factor
                    kp.handle_left.y *= factor
                    kp.handle_right.y *= factor
                fc.update()


def _scale_object_modifiers(ob, factor: float) -> None:
    for mod in getattr(ob, "modifiers", ()):
        mtype = getattr(mod, "type", "")
        if mtype == "BEVEL" and hasattr(mod, "width"):
            mod.width *= factor
        elif mtype == "SOLIDIFY" and hasattr(mod, "thickness"):
            mod.thickness *= factor
        elif mtype == "WIREFRAME" and hasattr(mod, "thickness"):
            mod.thickness *= factor
        elif mtype == "ARRAY" and getattr(mod, "use_constant_offset", False):
            mod.constant_offset_displace = Vector(mod.constant_offset_displace) * factor


def _scale_armature_object(arm_ob, factor: float, seen_arm_ptrs: set[int]) -> None:
    arm_data = arm_ob.data
    if arm_data is not None and arm_data.as_pointer() not in seen_arm_ptrs:
        seen_arm_ptrs.add(arm_data.as_pointer())
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        was_hidden = arm_ob.hide_viewport
        if was_hidden:
            arm_ob.hide_viewport = False
        arm_ob.select_set(True)
        bpy.context.view_layer.objects.active = arm_ob
        bpy.ops.object.mode_set(mode="EDIT")
        # Snapshot (head, tail) before mutating so connected bones (`use_connect=True`) are never double-scaled!
        orig_ht = [(eb, Vector(eb.head), Vector(eb.tail)) for eb in arm_data.edit_bones]
        for eb, h0, t0 in orig_ht:
            eb.head = h0 * factor
            eb.tail = t0 * factor
        bpy.ops.object.mode_set(mode="OBJECT")
        arm_ob.select_set(False)
        if was_hidden:
            arm_ob.hide_viewport = True
    if arm_ob.pose:
        for pb in arm_ob.pose.bones:
            pb.location = Vector(pb.location) * factor


def _scale_bay_armature_props(ob, factor: float) -> None:
    import json

    raw_meta = ob.get("vf_bay_door_meta_json")
    if raw_meta:
        try:
            ob["vf_bay_door_meta_json"] = json.dumps(_scale_meta_record(json.loads(str(raw_meta)), factor))
        except Exception:
            pass
    for skey in ("vf_bay_panel_height", "vf_panel_height", "vf_r_elbow", "vf_z_floor", "vf_z_head"):
        if skey in ob and ob[skey] is not None:
            try:
                ob[skey] = float(ob[skey]) * factor
            except (TypeError, ValueError):
                pass
    raw_tp = ob.get("vf_bay_track_points")
    if raw_tp:
        try:
            pts = json.loads(str(raw_tp))
            if isinstance(pts, list):
                ob["vf_bay_track_points"] = json.dumps([[round(float(v) * factor, 6) for v in pt] for pt in pts])
        except Exception:
            pass


def scale_scene_uniform(
    factor: float = ARCH_SCALE,
    *,
    objects=None,
    update_metadata: bool = True,
    scene=None,
) -> float:
    """Uniformly scale geometry, armatures, animations, lights, and door metadata while keeping `scale=(1,1,1)`."""
    import json

    s = float(factor)
    sc = scene or bpy.context.scene
    if abs(s - 1.0) <= 1e-6:
        return get_scene_scale(sc)

    ensure_object_mode()
    target_objs = list(bpy.data.objects) if objects is None else [o for o in objects if o is not None]
    mat_s = Matrix.Scale(s, 4)

    seen_mesh_ptrs: set[int] = set()
    seen_curve_ptrs: set[int] = set()
    seen_arm_ptrs: set[int] = set()
    seen_light_ptrs: set[int] = set()
    actions_to_scale = []

    for ob in target_objs:
        ad = getattr(ob, "animation_data", None)
        if ad is not None:
            if ad.action is not None:
                actions_to_scale.append(ad.action)
            for tr in getattr(ad, "nla_tracks", ()):
                for st in getattr(tr, "strips", ()):
                    if st.action is not None:
                        actions_to_scale.append(st.action)

        if ob.type == "MESH" and ob.data is not None:
            ptr = ob.data.as_pointer()
            if ptr not in seen_mesh_ptrs:
                seen_mesh_ptrs.add(ptr)
                ob.data.transform(mat_s)
                ob.data.update()
            _scale_object_modifiers(ob, s)
        elif ob.type in ("CURVE", "FONT", "SURFACE") and ob.data is not None:
            ptr = ob.data.as_pointer()
            if ptr not in seen_curve_ptrs and hasattr(ob.data, "transform"):
                seen_curve_ptrs.add(ptr)
                ob.data.transform(mat_s)
                if hasattr(ob.data, "bevel_depth"):
                    ob.data.bevel_depth *= s
        elif ob.type == "ARMATURE":
            _scale_armature_object(ob, s, seen_arm_ptrs)
        elif ob.type == "LIGHT" and ob.data is not None:
            ptr = ob.data.as_pointer()
            if ptr not in seen_light_ptrs:
                seen_light_ptrs.add(ptr)
                if hasattr(ob.data, "energy"):
                    ob.data.energy *= (s * s)
                if hasattr(ob.data, "size"):
                    ob.data.size *= s
                elif hasattr(ob.data, "shadow_soft_size"):
                    ob.data.shadow_soft_size *= s
        elif ob.type == "CAMERA" and ob.data is not None:
            if getattr(ob.data, "type", "") == "ORTHO" and hasattr(ob.data, "ortho_scale"):
                ob.data.ortho_scale *= s
            ob.data.clip_end = max(float(ob.data.clip_end), float(ob.data.clip_end) * s)
        elif ob.type == "EMPTY":
            ob.empty_display_size *= s

        if ob.location.length > 1e-9:
            locks = tuple(ob.lock_location)
            if any(locks):
                ob.lock_location = (False, False, False)
            ob.location = Vector(ob.location) * s
            if any(locks):
                ob.lock_location = locks

        if ob.parent is not None and ob.matrix_parent_inverse.translation.length > 1e-9:
            mpi = ob.matrix_parent_inverse.copy()
            mpi[0][3] *= s
            mpi[1][3] *= s
            mpi[2][3] *= s
            ob.matrix_parent_inverse = mpi

        if update_metadata:
            _scale_bay_armature_props(ob, s)

    _scale_action_fcurves(bpy.data.actions if objects is None else actions_to_scale, s)

    if update_metadata:
        raw_bays = sc.get("vf_bay_doors_json")
        if raw_bays:
            try:
                bay_list = json.loads(str(raw_bays))
                if isinstance(bay_list, list):
                    sc["vf_bay_doors_json"] = json.dumps(
                        [_scale_meta_record(d, s) if isinstance(d, dict) else d for d in bay_list]
                    )
            except Exception:
                pass
        raw_hinges = sc.get("vf_door_hinges_json")
        if raw_hinges:
            try:
                h_list = json.loads(str(raw_hinges))
                if isinstance(h_list, list):
                    for h in h_list:
                        if isinstance(h, dict):
                            for vk in ("location", "pivot", "pivot_blender", "opening_size"):
                                if vk in h and isinstance(h[vk], (list, tuple)):
                                    h[vk] = [round(float(v) * s, 6) for v in h[vk]]
                    sc["vf_door_hinges_json"] = json.dumps(h_list)
            except Exception:
                pass

    new_scale = get_scene_scale(sc) * s
    sc["vf_scene_scale"] = round(new_scale, 6)
    bpy.context.view_layer.update()
    return float(sc["vf_scene_scale"])


def migrate_blend_to_project_layout(
    blend_path: str,
    *,
    out_path: str | None = None,
    target_scene_scale: float | None = None,
    template_path: str | None = None,
) -> dict:
    """Inject Project Americas workspaces + `0.1/cm` units (and optional scale target) cleanly into an existing `.blend`."""
    import shutil
    import tempfile

    tpl = template_path or PROJECT_WORKSPACE_TEMPLATE
    if not os.path.isfile(tpl):
        raise FileNotFoundError(f"Workspace template not found: {tpl}")
    src_abs = os.path.abspath(blend_path)
    dst_abs = os.path.abspath(out_path or blend_path)
    os.makedirs(os.path.dirname(dst_abs), exist_ok=True)

    # Read source scale metadata before switching to workspace template
    bpy.ops.wm.open_mainfile(filepath=src_abs)
    pre_scale = get_scene_scale(bpy.context.scene)

    fd_in, tmp_src = tempfile.mkstemp(prefix="__vf_src_", suffix=".blend", dir=os.path.dirname(src_abs))
    os.close(fd_in)
    fd_out, tmp_dst = tempfile.mkstemp(prefix="__vf_out_", suffix=".blend", dir=os.path.dirname(dst_abs))
    os.close(fd_out)

    try:
        shutil.copy2(src_abs, tmp_src)
        bpy.ops.wm.open_mainfile(filepath=tpl)
        with bpy.data.libraries.load(tmp_src, link=False) as (df, dt):
            dt.collections = list(df.collections)
            dt.scenes = list(df.scenes[:1]) if df.scenes else []

        sc = bpy.context.scene
        appended_sc = next((s for s in bpy.data.scenes if s != sc), None)
        if appended_sc is not None:
            for child_col in list(appended_sc.collection.children):
                if child_col.name not in sc.collection.children:
                    sc.collection.children.link(child_col)
            for root_ob in list(appended_sc.collection.objects):
                if root_ob.name not in sc.collection.objects:
                    sc.collection.objects.link(root_ob)
            for k in list(appended_sc.keys()):
                sc[k] = appended_sc[k]
            if appended_sc.world is not None:
                sc.world = appended_sc.world
            if appended_sc.camera is not None:
                sc.camera = appended_sc.camera
            sc.frame_start = appended_sc.frame_start
            sc.frame_end = appended_sc.frame_end
            sc.frame_current = appended_sc.frame_current
            bpy.data.scenes.remove(appended_sc, do_unlink=True)
        else:
            for col in list(bpy.data.collections):
                if col != sc.collection and col.name not in sc.collection.children:
                    is_child = any(col.name in other.children for other in bpy.data.collections if other != col)
                    if not is_child:
                        sc.collection.children.link(col)

        for lib in list(bpy.data.libraries):
            try:
                if lib.users == 0:
                    bpy.data.libraries.remove(lib)
            except Exception:
                pass

        apply_project_units(sc)
        sc["vf_scene_scale"] = pre_scale
        if target_scene_scale is not None and abs(float(target_scene_scale) - pre_scale) > 1e-4:
            scale_scene_uniform(float(target_scene_scale) / pre_scale, scene=sc)
        frame_all_viewports(sc)

        wm = getattr(bpy.context, "window_manager", None)
        if wm and getattr(wm, "windows", None) and "Layout" in bpy.data.workspaces:
            wm.windows[0].workspace = bpy.data.workspaces["Layout"]

        bpy.ops.wm.save_as_mainfile(filepath=tmp_dst)
        final_scale = get_scene_scale(sc)
        obj_count = len(bpy.data.objects)
        ws_names = [w.name for w in bpy.data.workspaces]
        # Release tmp_dst handle in Blender before atomic replace on Windows
        bpy.ops.wm.read_factory_settings(use_empty=True)
        shutil.move(tmp_dst, dst_abs)
    finally:
        for p_tmp in (tmp_src, tmp_dst):
            if os.path.isfile(p_tmp):
                try:
                    os.remove(p_tmp)
                except OSError:
                    pass

    return {
        "blend": dst_abs,
        "pre_scale": pre_scale,
        "final_scale": final_scale,
        "objects": obj_count,
        "workspaces": ws_names,
    }

