"""Headless Blender 5.2+ visual QA and multi-angle render pipeline for Velum Forge.

Usage:
    blender -b [scene.blend] --python-exit-code 1 -P tools/blender/qa_pipeline.py -- \
        [--input <asset.py|mesh>] --out-dir <dir> [--collection Name] [--objects A B] \
        [--profile roblox|game|render|print] [--renderer auto|cycles|workbench] [--fast]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import runpy
import sys
from collections import defaultdict

import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(THIS_DIR))
QA_SKILLS_SCRIPTS = THIS_DIR

for p in (THIS_DIR, QA_SKILLS_SCRIPTS):
    if p not in sys.path:
        sys.path.insert(0, p)

import qa_check  # noqa: E402

STUDIO_COLLECTIONS = {"SC_Studio", "PreviewStudio", "QA_Studio"}
MATERIAL_VIEWS = [
    ("hero", "HERO 3/4", "PERSP", (0.85, -1.0, 0.45)),
    ("front", "FRONT (ORTHO)", "ORTHO", (0.0, -1.0, 0.0)),
    ("side", "SIDE (ORTHO)", "ORTHO", (1.0, 0.0, 0.0)),
    ("back", "BACK (ORTHO)", "ORTHO", (0.0, 1.0, 0.0)),
    ("top", "TOP (ORTHO)", "ORTHO", (0.0, -0.001, 1.0)),
    ("rear_34", "REAR 3/4", "PERSP", (-0.85, 1.0, 0.45)),
]


def _argv() -> list[str]:
    return sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []


def _ensure_object_mode() -> None:
    ob = bpy.context.view_layer.objects.active
    if ob and ob.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except RuntimeError:
            pass


def _clear_default_scene() -> None:
    _ensure_object_mode()
    for ob in list(bpy.data.objects):
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data is not None and data.users == 0:
            for coll in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras):
                try:
                    if coll.get(data.name) == data:
                        coll.remove(data)
                        break
                except (TypeError, ReferenceError):
                    pass


def _import_asset(path: str) -> None:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"):
        _clear_default_scene()
        _sc = bpy.context.scene
        _prev_sl = float(_sc.unit_settings.scale_length)
        _sc.unit_settings.scale_length = 1.0
        try:
            bpy.ops.import_scene.gltf(filepath=path)
        finally:
            _sc.unit_settings.scale_length = _prev_sl
    elif ext == ".fbx":
        _clear_default_scene()
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext == ".obj":
        _clear_default_scene()
        bpy.ops.wm.obj_import(filepath=path)
    elif ext == ".stl":
        _clear_default_scene()
        bpy.ops.wm.stl_import(filepath=path)
    elif ext == ".py":
        script_dir = os.path.dirname(os.path.abspath(path))
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        try:
            runpy.run_path(path, run_name="__main__")
        except SystemExit as exc:
            if exc.code not in (0, None):
                raise RuntimeError(f"Build script exited with code {exc.code}: {path}") from exc
    else:
        raise ValueError(f"Unsupported --input extension: {ext}")


def _collection_is_excluded(col: bpy.types.Collection, include_hidden: bool = False) -> bool:
    name = col.name
    return (
        bool(col.get("vf_ignore_qa"))
        or bool(col.get("vf_no_export"))
        or name in STUDIO_COLLECTIONS
        or name.endswith("_ref")
        or name.startswith("EXPORT_")
        or name.endswith(("_LOD1", "_LOD2", "_LOD3"))
        or (not include_hidden and bool(col.hide_render))
    )


def _obj_is_qa_ignored(ob: bpy.types.Object) -> bool:
    return bool(ob.get("vf_ignore_qa")) or bool(ob.get("vf_no_export"))


def _select_targets(
    collection_name: str | None,
    object_names: list[str] | None,
    *,
    include_hidden: bool = False,
) -> list[bpy.types.Object]:
    if object_names:
        missing = [n for n in object_names if n not in bpy.data.objects]
        if missing:
            raise KeyError(f"Requested objects not found: {missing}")
        return [
            bpy.data.objects[n]
            for n in object_names
            if bpy.data.objects[n].type == "MESH" and not _obj_is_qa_ignored(bpy.data.objects[n])
        ]

    if collection_name:
        col = bpy.data.collections.get(collection_name)
        if col is None:
            raise KeyError(f"Collection not found: {collection_name}")
        return [o for o in col.all_objects if o.type == "MESH" and not _obj_is_qa_ignored(o)]

    # Default: gather visible/renderable MESH objects outside studio/ref collections.
    # When `include_hidden=True`, include hidden modular alternate meshes too (still excluding studio/ref/LOD/VF_/vf_ignore_qa).
    excluded_objs: set[bpy.types.Object] = set()
    for col in bpy.data.collections:
        if _collection_is_excluded(col, include_hidden=include_hidden):
            excluded_objs.update(col.all_objects)

    candidates = [
        o
        for o in bpy.context.scene.objects
        if o.type == "MESH"
        and o not in excluded_objs
        and not _obj_is_qa_ignored(o)
        and not o.name.startswith("VF_")
        and not o.name.startswith("Ref_")
        and (include_hidden or not o.hide_render)
    ]
    if not candidates:
        candidates = [
            o
            for o in bpy.context.scene.objects
            if o.type == "MESH" and o not in excluded_objs and not _obj_is_qa_ignored(o)
        ]
    # Ignore leftover starter Cube when other meshes exist
    non_cube = [o for o in candidates if o.name != "Cube"]
    return non_cube or candidates


def _world_bbox(obs: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    lo = Vector((1e18, 1e18, 1e18))
    hi = Vector((-1e18, -1e18, -1e18))
    found = False
    for ob in obs:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        try:
            mw = ob.matrix_world
            for v in me.vertices:
                w = mw @ v.co
                lo.x = min(lo.x, w.x)
                lo.y = min(lo.y, w.y)
                lo.z = min(lo.z, w.z)
                hi.x = max(hi.x, w.x)
                hi.y = max(hi.y, w.y)
                hi.z = max(hi.z, w.z)
                found = True
        finally:
            eo.to_mesh_clear()
    if not found:
        return Vector((0, 0, 0)), Vector((1, 1, 1))
    return lo, hi


def _bbox_corners(lo: Vector, hi: Vector) -> list[Vector]:
    return [
        Vector((x, y, z))
        for x in (lo.x, hi.x)
        for y in (lo.y, hi.y)
        for z in (lo.z, hi.z)
    ]


def _frame_camera(
    cam: bpy.types.Object,
    lo: Vector,
    hi: Vector,
    direction: tuple[float, float, float],
    proj_type: str,
    res_x: int,
    res_y: int,
) -> None:
    center = (lo + hi) * 0.5
    radius = max((hi - lo).length * 0.5, 1e-3)
    d = Vector(direction).normalized()
    rot_q = (-d).to_track_quat("-Z", "Y")
    cam.rotation_euler = rot_q.to_euler()
    aspect = res_x / max(res_y, 1)

    if proj_type == "ORTHO":
        cam.data.type = "ORTHO"
        right = rot_q @ Vector((1.0, 0.0, 0.0))
        up = rot_q @ Vector((0.0, 1.0, 0.0))
        corners = _bbox_corners(lo, hi)
        xs = [(c - center).dot(right) for c in corners]
        ys = [(c - center).dot(up) for c in corners]
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
        cam.data.ortho_scale = max(span_x, span_y * aspect, 1e-3) * 1.15
        dist = radius * 4.0 + 1.0
        cam.location = center + d * dist
    else:
        cam.data.type = "PERSP"
        cam.data.lens = 50.0
        fov_h = 2.0 * math.atan(cam.data.sensor_width / (2.0 * cam.data.lens))
        fov_v = 2.0 * math.atan(math.tan(fov_h * 0.5) / aspect)
        dist = radius / math.sin(min(fov_h, fov_v) * 0.5) * 1.12
        cam.location = center + d * dist

    cam.data.clip_start = max(0.005, dist / 500.0)
    cam.data.clip_end = max(dist * 20.0, 100.0)


def _configure_cycles_gpu(scene: bpy.types.Scene, samples: int) -> str:
    try:
        from vflib import bake as _vf_bake

        dev = _vf_bake.enable_cycles_gpu(scene, use_denoising=True)
        scene.cycles.samples = samples
        return dev
    except Exception:
        pass

    scene.render.engine = "CYCLES"
    scene.cycles.samples = samples
    cpus = os.cpu_count() or 8
    env_t = os.environ.get("VELUM_BLENDER_THREADS", "").strip()
    safe_threads = int(env_t) if env_t.isdigit() and int(env_t) > 0 else min(8, max(2, cpus // 2))
    env_ts = os.environ.get("VELUM_CYCLES_TILE_SIZE", "").strip()
    safe_tile = int(env_ts) if env_ts.isdigit() and int(env_ts) >= 64 else 512
    try:
        scene.render.threads_mode = "FIXED"
        scene.render.threads = safe_threads
        scene.cycles.use_auto_tile = True
        scene.cycles.tile_size = safe_tile
    except Exception:
        pass

    device_used = "CPU"
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for dev_type in ("OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"):
            try:
                prefs.compute_device_type = dev_type
                prefs.get_devices()
                devs = [d for d in prefs.devices if d.type == dev_type]
                if devs:
                    for d in prefs.devices:
                        d.use = (d.type == dev_type)
                    scene.cycles.device = "GPU"
                    device_used = dev_type
                    break
            except Exception:
                continue
    except Exception:
        pass
    if device_used == "CPU":
        scene.cycles.device = "CPU"

    scene.cycles.use_denoising = True
    if device_used == "OPTIX":
        try:
            scene.cycles.denoising_use_gpu = True
        except Exception:
            pass
        try:
            scene.cycles.denoiser = "OPTIX"
        except Exception:
            pass
    elif device_used != "CPU":
        try:
            scene.cycles.denoiser = "OPENIMAGEDENOISE"
            scene.cycles.denoising_use_gpu = True
        except Exception:
            pass
    return device_used


def _render_still(scene: bpy.types.Scene, out_png: str) -> str:
    """Render via `vflib.bake.render_still_safe` (atomic fsync + GPU-only guard + cooldown)."""
    try:
        from vflib import bake as _vf_bake

        return _vf_bake.render_still_safe(scene, out_png)
    except Exception:
        pass
    import shutil
    import tempfile
    import time

    abs_dst = os.path.abspath(out_png)
    dst_dir = os.path.dirname(abs_dst)
    os.makedirs(dst_dir, exist_ok=True)
    tmp_p = os.path.join(tempfile.gettempdir(), f"__vf_qa_{os.getpid()}_{os.path.basename(abs_dst)}")
    staged = os.path.join(dst_dir, f".__vf_stage_{os.getpid()}_{os.path.basename(abs_dst)}")
    scene.render.filepath = tmp_p
    bpy.ops.render.render(write_still=True)
    try:
        shutil.copy2(tmp_p, staged)
        try:
            with open(staged, "rb+") as fh:
                fh.flush()
                os.fsync(fh.fileno())
        except OSError:
            pass
        for attempt in range(6):
            try:
                os.replace(staged, abs_dst)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.4)
    finally:
        for p in (tmp_p, staged):
            if os.path.exists(p):
                try:
                    os.remove(p)
                except OSError:
                    pass
    return out_png


def _build_studio(lo: Vector, hi: Vector) -> tuple[bpy.types.Collection, bpy.types.World]:
    col = bpy.data.collections.new("QA_Studio")
    bpy.context.scene.collection.children.link(col)
    center = (lo + hi) * 0.5
    radius = max((hi - lo).length * 0.5, 0.25)

    def add_area(name: str, offset: tuple[float, float, float], size: float, energy: float, color=(1, 1, 1)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.size = size
        ld.energy = energy
        ld.color = color
        ob = bpy.data.objects.new(name, ld)
        col.objects.link(ob)
        loc = center + Vector(offset) * radius
        ob.location = loc
        ob.rotation_euler = (center - loc).to_track_quat("-Z", "Y").to_euler()
        return ob

    scale_e = radius * radius
    add_area("QA_Key", (1.8, -1.6, 2.6), radius * 1.8, 115.0 * scale_e)
    add_area("QA_Fill", (-2.2, -1.2, 1.1), radius * 2.2, 52.0 * scale_e, (0.90, 0.95, 1.0))
    add_area("QA_BowFill", (1.3, 2.2, 1.5), radius * 2.0, 82.0 * scale_e, (0.98, 0.98, 1.0))
    add_area("QA_Rim", (-1.1, 2.3, 1.9), radius * 1.6, 65.0 * scale_e)

    world = bpy.data.worlds.new("QA_StudioWorld")
    try:
        world.use_nodes = True
    except (AttributeError, TypeError):
        pass
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    lp = nt.nodes.new("ShaderNodeLightPath")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.36
    ramp.color_ramp.elements[0].color = (0.50, 0.54, 0.60, 1.0)
    ramp.color_ramp.elements[1].position = 0.56
    ramp.color_ramp.elements[1].color = (0.94, 0.96, 0.99, 1.0)
    env_bg = nt.nodes.new("ShaderNodeBackground")
    env_bg.inputs["Strength"].default_value = 0.95
    cam_bg = nt.nodes.new("ShaderNodeBackground")
    cam_bg.inputs["Color"].default_value = (0.82, 0.85, 0.89, 1.0)
    cam_bg.inputs["Strength"].default_value = 1.0
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], env_bg.inputs["Color"])
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(env_bg.outputs["Background"], mix.inputs[1])
    nt.links.new(cam_bg.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return col, world


def _build_backface_material() -> bpy.types.Material:
    mat = bpy.data.materials.new("QA_BackfaceMat")
    try:
        mat.use_nodes = True
    except (AttributeError, TypeError):
        pass
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    geom = nt.nodes.new("ShaderNodeNewGeometry")
    front = nt.nodes.new("ShaderNodeBsdfDiffuse")
    front.inputs["Color"].default_value = (0.14, 0.44, 0.88, 1.0)
    back = nt.nodes.new("ShaderNodeEmission")
    back.inputs["Color"].default_value = (1.0, 0.06, 0.06, 1.0)
    back.inputs["Strength"].default_value = 2.0
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(geom.outputs["Backfacing"], mix.inputs["Fac"])
    nt.links.new(front.outputs["BSDF"], mix.inputs[1])
    nt.links.new(back.outputs["Emission"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    return mat


def _set_workbench(scene: bpy.types.Scene, color_type: str, cavity: bool = True) -> None:
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = color_type
    sh.show_cavity = cavity
    sh.show_object_outline = True
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.86, 0.89, 0.93)


def _compute_suncity_metrics(targets: list[bpy.types.Object], profile: str, qa: dict) -> dict:
    lo, hi = _world_bbox(targets)
    size = hi - lo
    sc_part_tris: dict[str, int] = defaultdict(int)
    total_tris = 0
    for ob in targets:
        t = int(qa.get("objects", {}).get(ob.name, {}).get("tris", 0))
        total_tris += t
        part_name = ob.get("sc_part", ob.name)
        sc_part_tris[str(part_name)] += t

    if profile == "roblox":
        for part_name, t in sc_part_tris.items():
            if t > 20000:
                msg = (
                    f"sc_part '{part_name}': combined {t} tris > Roblox 20,000 limit "
                    "(split joined repeated/separable objects—e.g. 2+ stools or chairs—into separate linked instances or sub-parts before reducing detail)"
                )
                if msg not in qa["errors"]:
                    qa["errors"].append(msg)
                    qa["pass"] = False

    sockets = sorted(o.name for o in bpy.context.scene.objects if o.name.startswith("SOCKET_"))
    seats = sorted(o.name for o in bpy.context.scene.objects if o.name.startswith("SEAT_"))
    return {
        "object_count": len(targets),
        "total_tris": total_tris,
        "sc_part_tris": dict(sorted(sc_part_tris.items(), key=lambda kv: -kv[1])),
        "bbox_min_m": [round(lo.x, 4), round(lo.y, 4), round(lo.z, 4)],
        "bbox_max_m": [round(hi.x, 4), round(hi.y, 4), round(hi.z, 4)],
        "size_m": [round(size.x, 4), round(size.y, 4), round(size.z, 4)],
        "size_studs_sclib": [round(size.x * 3.0, 2), round(size.y * 3.0, 2), round(size.z * 3.0, 2)],
        "size_studs_metric": [round(size.x / 0.28, 2), round(size.y / 0.28, 2), round(size.z / 0.28, 2)],
        "x_symmetry_offset_m": round(abs(lo.x + hi.x), 4),
        "sockets": sockets,
        "seats": seats,
    }


def _oriented_dir(direction: tuple[float, float, float], forward_axis: str, is_top: bool = False) -> tuple[float, float, float]:
    if forward_axis == "+Y" and not is_top:
        return (-direction[0], -direction[1], direction[2])
    return direction


def _load_asset_spec(args: argparse.Namespace) -> dict:
    candidates: list[str] = []
    if getattr(args, "spec", ""):
        candidates.append(os.path.abspath(args.spec))
    if args.input:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(args.input)), "asset_spec.json"))
    if bpy.data.filepath:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(bpy.data.filepath)), "asset_spec.json"))
    for c in candidates:
        if c and os.path.isfile(c):
            try:
                with open(c, "r", encoding="utf-8-sig") as fh:
                    return json.load(fh)
            except Exception:
                return {}
    return {}


def _load_asset_brief(args: argparse.Namespace) -> dict:
    candidates: list[str] = []
    if getattr(args, "spec", ""):
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(args.spec)), "asset_brief.json"))
    if args.input:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(args.input)), "asset_brief.json"))
    if bpy.data.filepath:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(bpy.data.filepath)), "asset_brief.json"))
    for c in candidates:
        if c and os.path.isfile(c):
            try:
                with open(c, "r", encoding="utf-8-sig") as fh:
                    return json.load(fh)
            except Exception:
                return {}
    return {}


def _extract_brief_and_actual_ratios(brief: dict, size_m: list[float]) -> tuple[dict[str, float] | None, dict[str, float] | None]:
    if not isinstance(brief, dict) or not brief:
        return None, None
    props = brief.get("measured_proportions") or brief.get("proportion_ratios") or {}
    if not isinstance(props, dict):
        return None, None
    brief_ratios: dict[str, float] = {}
    for k, v in props.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            brief_ratios[str(k)] = float(v)
    if not brief_ratios or not size_m or len(size_m) < 3:
        return None, None
    sx, sy, sz = max(float(size_m[0]), 1e-4), max(float(size_m[1]), 1e-4), max(float(size_m[2]), 1e-4)
    actual = {
        "w_over_h": sx / sz,
        "h_over_w": sz / sx,
        "w_over_d": sx / sy,
        "d_over_w": sy / sx,
        "h_over_d": sz / sy,
        "d_over_h": sy / sz,
        "width_m": sx,
        "depth_m": sy,
        "height_m": sz,
    }
    return brief_ratios, actual


def _composite_rgba_over_bg(rgba_png: str, out_rgb_png: str, bg_rgb: tuple[int, int, int]) -> None:
    import numpy as np
    from vflib import ref_audit as _vf_ref

    arr = _vf_ref._load_image_rgba(rgba_png)
    a = arr[..., 3:4].astype(np.float32) / 255.0
    bg = np.array(bg_rgb, dtype=np.float32)[None, None, :]
    comp = np.clip(arr[..., :3].astype(np.float32) * a + bg * (1.0 - a) + 0.5, 0.0, 255.0).astype(np.uint8)
    _vf_ref._save_png_rgba(comp, out_rgb_png)


def _render_ugc_and_surface_tiles(
    sc: bpy.types.Scene,
    cam: bpy.types.Object,
    studio_col: bpy.types.Collection,
    targets: list[bpy.types.Object],
    lo: Vector,
    hi: Vector,
    out_dir: str,
    forward_axis: str,
    tiles: dict[str, dict],
    is_ugc: bool,
    ugc_type: str,
    res_x: int,
    res_y: int,
) -> tuple[list[dict], list[dict]]:
    """Render UGC avatar-fit/bounds/cavity tiles and Top/Bottom/Rear close-ups for non-arch assets."""
    ugc_tiles: list[dict] = []
    surface_tiles: list[dict] = []

    center = (lo + hi) * 0.5
    size = hi - lo
    radius = max(size.length * 0.5, 0.05)

    fill_ld = bpy.data.lights.new("QA_SurfIntFill", "POINT")
    fill_ld.energy = max(8.0, 45.0 * radius * radius)
    fill_ld.shadow_soft_size = max(0.05, radius * 0.5)
    fill_ob = bpy.data.objects.new("QA_SurfIntFill", fill_ld)
    studio_col.objects.link(fill_ob)
    fill_ob.hide_render = True

    orig_rx, orig_ry = sc.render.resolution_x, sc.render.resolution_y
    macro_rx, macro_ry = max(res_x, 640), max(res_y, 480)
    sc.render.resolution_x = macro_rx
    sc.render.resolution_y = macro_ry

    def _snap_dir(key: str, label: str, section: str, direction: tuple[float, float, float], proj: str = "PERSP", dist_mul: float = 0.85, int_light: bool = False) -> dict:
        d = Vector(_oriented_dir(direction, forward_axis, is_top=(abs(direction[2]) > 0.9))).normalized()
        if proj == "ORTHO":
            _frame_camera(cam, lo, hi, tuple(d), "ORTHO", macro_rx, macro_ry)
            cam.data.ortho_scale = cam.data.ortho_scale * 0.92
        else:
            cam.data.type = "PERSP"
            cam.data.lens = 52.0
            fov_h = 2.0 * math.atan(cam.data.sensor_width / (2.0 * cam.data.lens))
            dist = (radius / max(math.sin(fov_h * 0.5), 0.12)) * dist_mul
            cam.location = center + d * dist
            cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
            cam.data.clip_start = max(0.002, dist / 300.0)
            cam.data.clip_end = max(dist * 25.0, 100.0)
        fill_ob.hide_render = not int_light
        if int_light:
            fill_ob.location = cam.location.copy()
        out_p = os.path.join(out_dir, f"tile_{key}.png")
        _render_still(sc, out_p)
        fill_ob.hide_render = True
        return {"section": section, "key": key, "label": label, "path": out_p, "projection": proj}

    try:
        # Mandatory Top (+Z), Bottom/Underside (-Z), Rear, and Hero Macro close-ups
        surface_tiles.append(_snap_dir("surf_top", "TOP (+Z) CLOSE-UP", "surface_closeups", (0.0, -0.001, 1.0), "ORTHO", int_light=False))
        surface_tiles.append(_snap_dir("surf_bottom", "BOTTOM / UNDERSIDE (-Z) CLOSE-UP", "surface_closeups", (0.0, -0.001, -1.0), "ORTHO", int_light=True))
        surface_tiles.append(_snap_dir("surf_rear", "REAR CLOSE-UP", "surface_closeups", (0.0, 1.0, 0.18), "PERSP", dist_mul=0.92, int_light=False))
        surface_tiles.append(_snap_dir("surf_macro", "HERO DETAIL MACRO", "surface_closeups", (0.62, -0.82, 0.34), "PERSP", dist_mul=0.68, int_light=False))

        if is_ugc:
            for k_iso, lbl_iso in (
                ("hero", "HERO 3/4"),
                ("front", "FRONT (ORTHO)"),
                ("side", "SIDE (ORTHO)"),
                ("back", "BACK (ORTHO)"),
                ("top", "TOP (ORTHO)"),
                ("diag_bottom", "UNDERSIDE / BOTTOM"),
            ):
                if k_iso in tiles and tiles[k_iso].get("path"):
                    ugc_tiles.append({
                        "section": "isolated",
                        "key": f"ugc_{k_iso}",
                        "label": lbl_iso,
                        "path": tiles[k_iso]["path"],
                        "projection": tiles[k_iso].get("projection", "PERSP"),
                    })

            # Underside / inner cavity & 15 cm detail macro
            ugc_tiles.append({
                "section": "avatar_fit",
                "key": "ugc_underside",
                "label": "UNDERSIDE / INNER CAVITY",
                "path": surface_tiles[1]["path"],
                "projection": "ORTHO",
            })
            # 15 cm hero detail macro
            macro_tgt = center + Vector((0.0, -size.y * 0.25 if forward_axis == "-Y" else size.y * 0.25, 0.0))
            macro_d = Vector(_oriented_dir((0.35, -0.92, 0.22), forward_axis)).normalized()
            cam.data.type = "PERSP"
            cam.data.lens = 65.0
            m_dist = max(0.28, min(0.55, radius * 1.45))
            cam.location = macro_tgt + macro_d * m_dist
            cam.rotation_euler = (macro_tgt - cam.location).to_track_quat("-Z", "Y").to_euler()
            cam.data.clip_start = 0.002
            cam.data.clip_end = 50.0
            m_png = os.path.join(out_dir, "tile_ugc_macro_15cm.png")
            _render_still(sc, m_png)
            ugc_tiles.append({
                "section": "avatar_fit",
                "key": "ugc_macro_15cm",
                "label": "15 CM DETAIL MACRO",
                "path": m_png,
                "projection": "PERSP",
            })

            # Mount on R15 Classic, Rthro Normal & Legal Bounds Cage (if vflib.ugc is available)
            try:
                from vflib import core as _vf_core
                from vflib import ugc as _vf_ugc

                def _render_with_dummy(dummy_col_name: str, builder_fn, out_key: str, out_lbl: str, wire_cage: bool = False) -> None:
                    res_d = builder_fn()
                    if isinstance(res_d, dict):
                        dcol = res_d.get("collection") or bpy.data.collections.get(dummy_col_name)
                        dummy_obs = [o for o in (res_d.get("objects") or []) if getattr(o, "type", "") == "MESH"]
                    elif isinstance(res_d, bpy.types.Object):
                        dcol = bpy.data.collections.get(dummy_col_name)
                        dummy_obs = [res_d] if res_d.type == "MESH" else []
                    elif isinstance(res_d, bpy.types.Collection):
                        dcol = res_d
                        dummy_obs = [o for o in dcol.all_objects if o.type == "MESH"]
                    else:
                        dcol = bpy.data.collections.get(dummy_col_name)
                        dummy_obs = [o for o in dcol.all_objects if o.type == "MESH"] if dcol is not None else []
                    cage_wfs = []
                    try:
                        for dob in dummy_obs:
                            dob.hide_render = False
                            if wire_cage:
                                wf = dob.modifiers.new("QA_UGC_CageWire", "WIREFRAME")
                                wf.thickness = 0.004
                                wf.use_replace = True
                                cage_wfs.append((dob, wf))
                        dlo, dhi = _world_bbox(targets + dummy_obs)
                        d_center = (dlo + dhi) * 0.5
                        d_rad = max((dhi - dlo).length * 0.5, 0.15)
                        d_vec = Vector(_oriented_dir((0.82, -1.0, 0.38), forward_axis)).normalized()
                        cam.data.type = "PERSP"
                        cam.data.lens = 50.0
                        fov_h = 2.0 * math.atan(cam.data.sensor_width / (2.0 * cam.data.lens))
                        dist_d = d_rad / max(math.sin(fov_h * 0.5), 0.12) * 1.10
                        cam.location = d_center + d_vec * dist_d
                        cam.rotation_euler = (d_center - cam.location).to_track_quat("-Z", "Y").to_euler()
                        cam.data.clip_start = 0.005
                        cam.data.clip_end = 100.0
                        out_d_png = os.path.join(out_dir, f"tile_{out_key}.png")
                        _render_still(sc, out_d_png)
                        ugc_tiles.append({
                            "section": "avatar_fit",
                            "key": out_key,
                            "label": out_lbl,
                            "path": out_d_png,
                            "projection": "PERSP",
                        })
                    finally:
                        for dob, wf in cage_wfs:
                            if wf.name in dob.modifiers:
                                dob.modifiers.remove(wf)
                        if dcol is not None and dcol.name in bpy.data.collections:
                            _vf_core.clear_collection(dcol)
                            bpy.data.collections.remove(dcol)

                # Locate canonical asset UGC attachment empty (skipping dummy/no-export empties!)
                ugc_spec = _vf_ugc.get_ugc_spec(ugc_type or "hat")
                att_ob = _vf_ugc._find_ugc_attachment(targets, spec=ugc_spec)
                att_name = (
                    str(att_ob.get("vf_ugc_attachment_name") or att_ob.get("sc_socket") or att_ob.name)
                    if att_ob is not None
                    else ugc_spec.get("default_attachment")
                )
                att_loc = tuple(float(v) for v in att_ob.matrix_world.translation) if att_ob is not None else (0.0, 0.0, 0.0)

                _render_with_dummy(
                    "VF_QA_UGC_Classic_ref",
                    lambda: _vf_ugc.spawn_r15_reference_dummy(
                        scale="classic",
                        collection_name="VF_QA_UGC_Classic_ref",
                        mount_attachment_name=att_name,
                        mount_attachment_loc=att_loc,
                    ),
                    "ugc_r15_classic",
                    "R15 CLASSIC DUMMY FIT",
                )
                _render_with_dummy(
                    "VF_QA_UGC_Normal_ref",
                    lambda: _vf_ugc.spawn_r15_reference_dummy(
                        scale="normal",
                        collection_name="VF_QA_UGC_Normal_ref",
                        mount_attachment_name=att_name,
                        mount_attachment_loc=att_loc,
                    ),
                    "ugc_rthro_normal",
                    "RTHRO NORMAL DUMMY FIT",
                )
                _render_with_dummy(
                    "VF_QA_UGC_Cage_ref",
                    lambda: _vf_ugc.spawn_ugc_bounds_cage(
                        ugc_type or "hat",
                        scale="normal",
                        collection_name="VF_QA_UGC_Cage_ref",
                        attachment_loc=att_loc,
                        attachment_name=att_name,
                    ),
                    "ugc_bounds_cage",
                    f"LEGAL BOUNDS CAGE ({ugc_type.upper()})",
                    wire_cage=True,
                )
            except Exception as exc:
                print(f"[qa_pipeline] UGC dummy/cage render skipped: {exc}", flush=True)
    finally:
        sc.render.resolution_x = orig_rx
        sc.render.resolution_y = orig_ry
        fill_ob.hide_render = True
        if fill_ob.name in bpy.data.objects:
            bpy.data.objects.remove(fill_ob, do_unlink=True)
        if fill_ld.name in bpy.data.lights:
            bpy.data.lights.remove(fill_ld)

    return ugc_tiles, surface_tiles


def _discover_ref_cameras() -> list[bpy.types.Object]:
    cams = [
        o for o in bpy.data.objects
        if o.type == "CAMERA" and (o.name.startswith("VF_RefCam_") or o.get("vf_ref_image"))
    ]
    cams.sort(key=lambda o: o.name)
    return cams


def _frame_perspective_spec(
    cam: bpy.types.Object,
    lo: Vector,
    hi: Vector,
    cam_cfg: dict,
    res_x: int,
    res_y: int,
) -> None:
    center = (lo + hi) * 0.5
    radius = max((hi - lo).length * 0.5, 0.25)
    lens_mm = float(cam_cfg.get("lens_mm") or 35.0)
    cam.data.type = "PERSP"
    cam.data.lens = lens_mm
    aspect = res_x / max(res_y, 1)

    if "location" in cam_cfg and "target" in cam_cfg:
        loc = Vector(cam_cfg["location"])
        tgt = Vector(cam_cfg["target"])
    else:
        az = math.radians(float(cam_cfg.get("azimuth_deg", 38.0)))
        el = math.radians(float(cam_cfg.get("elevation_deg", 16.0)))
        dist_scale = float(cam_cfg.get("distance_scale", 1.18))
        fov_h = 2.0 * math.atan(cam.data.sensor_width / (2.0 * max(lens_mm, 8.0)))
        fov_v = 2.0 * math.atan(math.tan(fov_h * 0.5) / aspect)
        dist = radius / max(math.sin(min(fov_h, fov_v) * 0.5), 0.12) * dist_scale
        d = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
        loc = center + d * dist
        if cam_cfg.get("eye_height_m") is not None:
            loc.z = float(cam_cfg["eye_height_m"])
        tgt = Vector(cam_cfg["target"]) if "target" in cam_cfg else center

    direction = tgt - loc
    if direction.length < 1e-6:
        direction = Vector((0.0, 1.0, 0.0))
    from mathutils import Quaternion

    cam.location = loc
    rot_q = direction.to_track_quat("-Z", "Y")
    roll_deg = float(cam_cfg.get("roll_deg") or 0.0)
    if abs(roll_deg) > 1e-5:
        rot_q = rot_q @ Quaternion((0.0, 0.0, 1.0), math.radians(roll_deg))
    cam.rotation_euler = rot_q.to_euler()
    dist_eff = max(direction.length, 0.5)
    cam.data.clip_start = max(0.01, dist_eff / 500.0)
    cam.data.clip_end = max(dist_eff * 25.0, 200.0)


def _diagnostic_centroid_for_audit(qa: dict[str, Any], audit_prefixes: tuple[str, ...]) -> Vector | None:
    """Return the first `(x, y, z)` meter centroid from `qa['diagnostics']` matching any audit prefix."""
    diags = qa.get("diagnostics") if isinstance(qa, dict) else None
    if not isinstance(diags, list):
        return None
    for d in diags:
        if not isinstance(d, dict):
            continue
        aid = str(d.get("audit") or d.get("audit_id") or d.get("code") or "").strip().lower()
        msg = str(d.get("message") or "").strip().lower()
        if not any(p in aid or p in msg for p in audit_prefixes):
            continue
        pos_m = d.get("pos_m") or d.get("center_m") or d.get("centroid_m")
        if isinstance(pos_m, (list, tuple)) and len(pos_m) >= 3:
            try:
                return Vector((float(pos_m[0]), float(pos_m[1]), float(pos_m[2])))
            except (TypeError, ValueError):
                pass
        pos_mm = d.get("pos_mm") or d.get("center_mm") or d.get("centroid_mm")
        if isinstance(pos_mm, (list, tuple)) and len(pos_mm) >= 3:
            try:
                return Vector((float(pos_mm[0]) * 0.001, float(pos_mm[1]) * 0.001, float(pos_mm[2]) * 0.001))
            except (TypeError, ValueError):
                pass
    return None


def _should_render_seam_macros(
    targets: list[bpy.types.Object],
    lo: Vector,
    hi: Vector,
    spec: dict[str, Any] | None = None,
) -> bool:
    """True for building/arch/interior/furniture scenes that require `contact_sheet_seam_macros.png`."""
    spec_kind = str((spec or {}).get("kind") or "").strip().lower()
    spec_sub = str((spec or {}).get("subcategory") or "").strip().lower()
    if spec_kind in ("building", "arch", "interior"):
        return True
    if any(k in spec_sub for k in ("interior", "furniture", "hospitality", "dining", "retail", "balustrade")):
        return True
    if _is_architectural_scene(targets, lo, hi):
        return True
    for ob in targets:
        nm = ob.name.lower()
        if any(k in nm for k in ("chair", "table", "dining", "stool", "balustrade", "handrail", "stair", "sill", "beam", "floor", "ceiling", "soffit", "fascia", "bulkhead", "pilaster", "cornice", "plaque", "place_setting")):
            return True
    return False


def _render_seam_macro_tiles(
    sc: bpy.types.Scene,
    cam: bpy.types.Object,
    studio_col: bpy.types.Collection,
    targets: list[bpy.types.Object],
    lo: Vector,
    hi: Vector,
    qa: dict[str, Any],
    out_dir: str,
    forward_axis: str,
) -> list[dict[str, Any]]:
    """Render Velum Forge v3.3 mandatory 12-slot Wireframe & Clay Seam Macro Audit tiles (`960x720`).

    Targets exact critical joinery spots (prioritizing any diagnostic centroid emitted by the v3.2/v3.3
    HARD ERROR audits!):
      1.  `balustrade_cap`    — handrail-to-post cap junction (0.28 m cube, Clay + Wireframe)
      2.  `stair_arrival`     — stair-to-landing arrival & post junction (0.90 m cube, Clay + Wireframe)
      3.  `floor_ring_wire`   — concentric floor ring / carpet-to-track seam (1.20 m downward, Clay + Cyan Wireframe)
      4.  `chair_underside`   — chair/stool leg-to-apron underside (-25 deg elev upward, Clay + Wireframe)
      5.  `beam_ends`         — ceiling radial/linear beam inner/outer termination (0.95 m upward, Clay + Wireframe)
      6.  `tableware_macro`   — tabletop place setting / cutlery / linen macro (Shaded Material + Clay/Wireframe)
      7.  `sill_mullion`      — perimeter sill deck + louver slot + mullion base (0.75 m grazing, Clay + Wireframe)
      8.  `plaque_mount`      — sill-mounted plaque + rear pedestals + foreground handrail (0.75 m side grazing)
      9.  `ceiling_ring_wire` — ceiling/soffit/canopy concentric ring seams (1.20 m upward, Clay + Cyan Wireframe)
      10. `stairwell_fascia`  — stairwell opening fascia & bulkhead coplanar/hole check (1.10 m, Clay + Wireframe)
      11. `pilaster_trim_jamb`— core pilaster, cornice, baseboard & jamb corner alignment (0.85 m, Clay + Wireframe)
      12. `hero_prop_shading` — hero prop/furniture curved smooth shading & bevel macro (0.65 m, Material + Wire)
    """
    seam_tiles: list[dict[str, Any]] = []
    mesh_targets = [
        o for o in targets
        if o.type == "MESH" and o.data and len(o.data.polygons) > 0
        and str(o.get("sc_role") or "").lower() != "neon"
    ]
    if not mesh_targets:
        return seam_tiles

    orig_rx = sc.render.resolution_x
    orig_ry = sc.render.resolution_y
    orig_clip_start = cam.data.clip_start
    orig_colors = {o: tuple(o.color) for o in mesh_targets}
    macro_rx = max(960, int(orig_rx))
    macro_ry = max(720, int(orig_ry))

    center = (lo + hi) * 0.5
    size = hi - lo

    def _find_obs(*keywords: str, roles: tuple[str, ...] = ()) -> list[bpy.types.Object]:
        out: list[bpy.types.Object] = []
        for o in mesh_targets:
            nm = o.name.lower()
            rl = str(o.get("vf_arch_role") or o.get("vf_part_role") or "").lower()
            if (roles and rl in roles) or any(k in nm for k in keywords):
                out.append(o)
        return out

    def _first_center(obs: list[bpy.types.Object], *, z_frac: float = 0.5) -> Vector | None:
        if not obs:
            return None
        olo, ohi = _world_bbox([obs[0]])
        return Vector((0.5 * (olo.x + ohi.x), 0.5 * (olo.y + ohi.y), olo.z + z_frac * (ohi.z - olo.z)))

    bal_obs = _find_obs("balustrade", "handrail", "railing", "stanchion", "guardrail", roles=("balustrade",))
    stair_obs = _find_obs("stair", "landing", "tread", "riser", roles=("stair",))
    floor_obs = _find_obs("floor", "carpet", "deck", "slab", "terrazzo", "track", roles=("floor", "slab"))
    chair_obs = _find_obs("chair", "diningset", "dining", "stool", "seat", "bench", "sofa", roles=("furniture", "seating"))
    beam_obs = _find_obs("beam", "ceiling", "rib", "rafter", "truss", "fin", "coffer", roles=("ceiling", "beam"))
    tableware_obs = _find_obs("place_setting", "tableware", "cutlery", "plate", "napkin", "diningset", "dining", "table", "barprops")
    sill_obs = _find_obs("sill", "mullion", "convector", "window", "glaz", "pier", roles=("sill", "window", "mullion"))
    plaque_obs = _find_obs("plaque", "panorama", "sign", "lectern", "info_board", "display_card", roles=("plaque", "signage"))
    ceil_obs = _find_obs("ceiling", "ceil", "soffit", "canopy", "coffer", roles=("ceiling", "ceiling_slab", "soffit"))
    fascia_obs = _find_obs("stairwell", "fascia", "bulkhead", "well", "apron", "stair", roles=("fascia", "bulkhead", "stairwell"))
    trim_jamb_obs = _find_obs("pilaster", "cornice", "baseboard", "jamb", "casing", "trim", "core", "molding", roles=("pilaster", "cornice", "baseboard", "door_frame", "window_frame", "trim"))
    hero_shading_obs = chair_obs or tableware_obs or _find_obs("counter", "bar", "lamp", "pedestal", "cabinet", "prop", "furniture", roles=("furniture", "hero_prop"))

    # Discover 12 slot targets (always lock onto QA diagnostic centroid first when available!)
    p_bal = (
        _diagnostic_centroid_for_audit(qa, ("balustrade-joint-audit",))
        or _first_center(bal_obs, z_frac=0.88)
        or Vector((center.x + 0.15 * size.x, center.y, lo.z + min(1.05, 0.45 * size.z)))
    )
    p_stair = (
        _diagnostic_centroid_for_audit(qa, ("balustrade-joint-audit", "stair"))
        or _first_center(stair_obs, z_frac=0.85)
        or _first_center(bal_obs, z_frac=0.50)
        or Vector((center.x - 0.15 * size.x, center.y, lo.z + min(0.95, 0.40 * size.z)))
    )
    p_floor = (
        _diagnostic_centroid_for_audit(qa, ("floor-ring-seam-audit",))
        or _first_center(floor_obs, z_frac=0.98)
        or Vector((center.x, center.y, lo.z + 0.02))
    )
    p_chair = (
        _diagnostic_centroid_for_audit(qa, ("furniture-joint-audit", "boss-overhang-audit"))
        or _first_center(chair_obs, z_frac=0.42)
        or Vector((center.x + 0.10 * size.x, center.y + 0.10 * size.y, lo.z + min(0.42, 0.25 * size.z)))
    )
    p_beam = (
        _diagnostic_centroid_for_audit(qa, ("beam-termination-audit",))
        or _first_center(beam_obs, z_frac=0.15)
        or Vector((center.x, center.y, hi.z - min(0.25, 0.12 * size.z)))
    )
    p_tableware = (
        _diagnostic_centroid_for_audit(qa, ("micro-prop-craft-audit", "prop-craft-audit"))
        or _first_center(tableware_obs, z_frac=0.82)
        or Vector((center.x, center.y - 0.10 * size.y, lo.z + min(0.78, 0.35 * size.z)))
    )
    p_sill = (
        _diagnostic_centroid_for_audit(qa, ("plaque-and-sill-audit", "sill", "mullion"))
        or _first_center(sill_obs, z_frac=0.30)
        or Vector((hi.x - 0.10 * size.x, center.y, lo.z + min(0.90, 0.38 * size.z)))
    )
    p_plaque = (
        _diagnostic_centroid_for_audit(qa, ("plaque-and-sill-audit", "plaque"))
        or _first_center(plaque_obs, z_frac=0.45)
        or _first_center(sill_obs, z_frac=0.55)
        or Vector((lo.x + 0.10 * size.x, center.y, lo.z + min(1.05, 0.44 * size.z)))
    )
    p_ceiling = (
        _diagnostic_centroid_for_audit(qa, ("floor-ring-seam-audit", "ceiling"))
        or _first_center(ceil_obs, z_frac=0.10)
        or _first_center(beam_obs, z_frac=0.65)
        or Vector((center.x, center.y, hi.z - min(0.15, 0.08 * size.z)))
    )
    p_fascia = (
        _diagnostic_centroid_for_audit(qa, ("coplanar-zfighting-and-hole-audit", "zfighting"))
        or _first_center(fascia_obs, z_frac=0.55)
        or _first_center(stair_obs, z_frac=0.92)
        or Vector((center.x - 0.12 * size.x, center.y + 0.12 * size.y, hi.z - min(0.35, 0.18 * size.z)))
    )
    p_trim_jamb = (
        _diagnostic_centroid_for_audit(qa, ("arch-trim-alignment-audit", "wall-continuity", "trim-clearance-audit"))
        or _first_center(trim_jamb_obs, z_frac=0.75)
        or Vector((center.x - 0.18 * size.x, center.y - 0.10 * size.y, lo.z + min(2.10, 0.65 * size.z)))
    )
    p_hero_shade = (
        _diagnostic_centroid_for_audit(qa, ("shading-modifier-hygiene-audit", "first-try-craft-realism-audit"))
        or _first_center(hero_shading_obs, z_frac=0.62)
        or Vector((center.x + 0.10 * size.x, center.y - 0.10 * size.y, lo.z + min(0.75, 0.35 * size.z)))
    )

    slot_specs: list[tuple[str, str, Vector, float, tuple[float, float, float], tuple[float, float, float, float], list[bpy.types.Object], bool]] = [
        ("balustrade_cap", "1. BALUSTRADE POST CAP & HANDRAIL JOINT (CLAY + WIRE)", p_bal, 0.28, (0.76, -0.58, 0.34), (0.06, 0.08, 0.10, 1.0), bal_obs, False),
        ("stair_arrival", "2. STAIR-TO-LANDING ARRIVAL & POSTS (CLAY + WIRE)", p_stair, 0.90, (0.62, -0.58, 0.56), (0.06, 0.08, 0.10, 1.0), stair_obs or bal_obs, False),
        ("floor_ring_wire", "3. CONCENTRIC FLOOR RING SEAMS (WIREFRAME OVERLAY)", p_floor, 1.20, (0.35, -0.45, 0.82), (0.05, 0.86, 0.96, 1.0), floor_obs, False),
        ("chair_underside", "4. CHAIR / FURNITURE LEG-TO-APRON UNDERSIDE (CLAY + WIRE)", p_chair, 0.35, (0.68, -0.58, -0.42), (0.06, 0.08, 0.10, 1.0), chair_obs, False),
        ("beam_ends", "5. CEILING BEAM INNER/OUTER TERMINATIONS (CLAY + WIRE)", p_beam, 0.95, (0.72, -0.60, -0.34), (0.06, 0.08, 0.10, 1.0), beam_obs, False),
        ("tableware_macro", "6. TABLEWARE / CUTLERY / LINEN MACRO (MATERIAL + WIRE)", p_tableware, 0.55, (0.50, -0.56, 0.66), (0.06, 0.08, 0.10, 1.0), tableware_obs, True),
        ("sill_mullion", "7. PERIMETER SILL & MULLION BASE JUNCTION (CLAY + WIRE)", p_sill, 0.75, (0.78, -0.46, 0.42), (0.06, 0.08, 0.10, 1.0), sill_obs, False),
        ("plaque_mount", "8. PLAQUE MOUNT & FOREGROUND HANDRAIL (CLAY + WIRE)", p_plaque, 0.75, (0.86, -0.38, 0.34), (0.06, 0.08, 0.10, 1.0), plaque_obs or sill_obs, False),
        ("ceiling_ring_wire", "9. CEILING / SOFFIT RING SEAMS (UPWARD WIREFRAME)", p_ceiling, 1.20, (0.35, -0.45, -0.82), (0.05, 0.86, 0.96, 1.0), ceil_obs or beam_obs, False),
        ("stairwell_fascia", "10. STAIRWELL FASCIA & BULKHEAD HOLES (CLAY + WIRE)", p_fascia, 1.10, (0.62, -0.58, -0.45), (0.06, 0.08, 0.10, 1.0), fascia_obs or stair_obs or ceil_obs, False),
        ("pilaster_trim_jamb", "11. PILASTER, CORNICE, BASEBOARD & JAMB (CLAY + WIRE)", p_trim_jamb, 0.85, (0.74, -0.54, 0.30), (0.06, 0.08, 0.10, 1.0), trim_jamb_obs, False),
        ("hero_prop_shading", "12. HERO PROP SMOOTH SHADING & BEVEL MACRO (MAT + WIRE)", p_hero_shade, 0.65, (0.64, -0.60, 0.44), (0.06, 0.08, 0.10, 1.0), hero_shading_obs, True),
    ]

    wire_temps: list[bpy.types.Object] = []
    try:
        sc.render.resolution_x = macro_rx
        sc.render.resolution_y = macro_ry

        for slot_id, label, tgt_pt, cube_span, raw_dir, wire_col, focus_obs, use_material_tint in slot_specs:
            # Select local objects overlapping the macro cube (or focus_obs) for crisp wireframe overlay
            half_s = max(0.08, float(cube_span) * 0.5)
            m_lo = tgt_pt - Vector((half_s, half_s, half_s))
            m_hi = tgt_pt + Vector((half_s, half_s, half_s))

            if use_material_tint:
                _set_workbench(sc, "MATERIAL", cavity=True)
            else:
                _set_workbench(sc, "OBJECT", cavity=True)
                for ob in mesh_targets:
                    ob.color = (0.80, 0.82, 0.86, 1.0)

            near_obs: list[bpy.types.Object] = []
            pad_v = Vector((half_s * 1.35, half_s * 1.35, half_s * 1.35))
            for ob in (focus_obs or mesh_targets):
                olo, ohi = _world_bbox([ob])
                if (
                    ohi.x >= m_lo.x - pad_v.x and olo.x <= m_hi.x + pad_v.x
                    and ohi.y >= m_lo.y - pad_v.y and olo.y <= m_hi.y + pad_v.y
                    and ohi.z >= m_lo.z - pad_v.z and olo.z <= m_hi.z + pad_v.z
                ):
                    near_obs.append(ob)
            if not near_obs:
                near_obs = (focus_obs or mesh_targets)[:4]

            slot_wires: list[bpy.types.Object] = []
            wire_t = max(half_s * 0.0045, 0.00022)
            for wob in near_obs[:8]:
                if len(wob.data.polygons) > 120000:
                    continue
                w = wob.copy()
                w.data = wob.data
                for _smd in [m for m in w.modifiers if m.type in ("EDGE_SPLIT", "WEIGHTED_NORMAL")]:
                    w.modifiers.remove(_smd)
                w.color = wire_col
                wf = w.modifiers.new("QA_SeamMacroWire", "WIREFRAME")
                wf.thickness = wire_t
                wf.use_even_offset = False
                wf.use_relative_offset = False
                wf.use_replace = True
                studio_col.objects.link(w)
                w.hide_render = False
                slot_wires.append(w)
                wire_temps.append(w)

            v_dir = _oriented_dir(raw_dir, forward_axis)
            _frame_camera(cam, m_lo, m_hi, v_dir, "PERSP", macro_rx, macro_ry)
            cam.data.clip_start = 0.002

            tile_png = os.path.join(out_dir, f"tile_seam_macro_{slot_id}.png")
            _render_still(sc, tile_png)
            seam_tiles.append(
                {
                    "slot": slot_id,
                    "key": f"seam_{slot_id}",
                    "label": label,
                    "path": tile_png,
                    "projection": "PERSP",
                    "target_m": [round(tgt_pt.x, 4), round(tgt_pt.y, 4), round(tgt_pt.z, 4)],
                    "cube_span_m": round(cube_span, 3),
                }
            )

            for w in slot_wires:
                if w.name in bpy.data.objects:
                    bpy.data.objects.remove(w, do_unlink=True)
                if w in wire_temps:
                    wire_temps.remove(w)
    finally:
        for w in list(wire_temps):
            try:
                if w and w.name in bpy.data.objects:
                    bpy.data.objects.remove(w, do_unlink=True)
            except ReferenceError:
                pass
        for ob, col_v in orig_colors.items():
            try:
                if ob and ob.name in bpy.data.objects:
                    ob.color = col_v
            except ReferenceError:
                pass
        sc.render.resolution_x = orig_rx
        sc.render.resolution_y = orig_ry
        cam.data.clip_start = orig_clip_start

    return seam_tiles


def _is_architectural_scene(targets: list[bpy.types.Object], lo: Vector, hi: Vector) -> bool:
    """Return True if the scene represents an architectural building/facade asset."""
    size = hi - lo
    if max(size.x, size.y, size.z) >= 4.0:
        return True
    for ob in targets:
        if (
            ob.get("vf_arch_role")
            or ob.get("vf_door_role")
            or ob.get("vf_door_leaf")
            or ob.get("vf_door_frame")
            or ob.get("vf_bay_door_id")
            or ob.get("vf_bay_role")
            or ob.get("vf_bay_door")
            or str(ob.get("vf_detail_class") or "").lower() == "arch_shell"
        ):
            return True
        low = ob.name.lower()
        if any(k in low for k in ("wall", "shell", "door", "baydoor", "bay_door", "facade", "parapet", "building")):
            return True
    return False


def _building_only_bbox(targets: list[bpy.types.Object], fallback_lo: Vector, fallback_hi: Vector) -> tuple[Vector, Vector]:
    """Compute tight building bounds excluding wide roads/sidewalks & outer botanicals for crisp elevation framing."""
    bldg_obs = []
    for ob in targets:
        cls = str(ob.get("vf_detail_class") or "").lower()
        low = ob.name.lower()
        if cls in ("site_ground", "botanicals"):
            continue
        if any(k in low for k in ("street_", "road", "sidewalk", "palm", "hedge", "botanical", "bougainvillea", "trashbin", "hydrant", "miamilamp", "pylon", "street_sign")):
            continue
        bldg_obs.append(ob)
    if not bldg_obs:
        return fallback_lo, fallback_hi
    return _world_bbox(bldg_obs)


def _aim_persp_cam(
    cam: bpy.types.Object,
    loc: Vector,
    target: Vector,
    lens_mm: float = 45.0,
    clip_start: float = 0.05,
) -> None:
    cam.data.type = "PERSP"
    cam.data.lens = lens_mm
    cam.location = loc
    direction = target - loc
    if direction.length < 1e-6:
        direction = Vector((0.0, 1.0, 0.0))
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam.data.clip_start = clip_start
    cam.data.clip_end = max(direction.length * 25.0, 200.0)


def _frame_tight_elevation(
    cam: bpy.types.Object,
    lo: Vector,
    hi: Vector,
    direction: tuple[float, float, float],
    res_x: int,
    res_y: int,
) -> None:
    """Frame a tight full-frame ORTHO elevation clipped just outside the facade (avoiding distant street trees)."""
    center = (lo + hi) * 0.5
    d = Vector(direction).normalized()
    rot_q = (-d).to_track_quat("-Z", "Y")
    cam.rotation_euler = rot_q.to_euler()
    aspect = res_x / max(res_y, 1)

    cam.data.type = "ORTHO"
    right = rot_q @ Vector((1.0, 0.0, 0.0))
    up = rot_q @ Vector((0.0, 1.0, 0.0))
    corners = _bbox_corners(lo, hi)
    xs = [(c - center).dot(right) for c in corners]
    ys = [(c - center).dot(up) for c in corners]
    ds = [(c - center).dot(d) for c in corners]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    half_d = max(ds)
    cam.data.ortho_scale = max(span_x, span_y * aspect, 1e-3) * 1.08
    standoff = 3.8
    cam.location = center + d * (half_d + standoff)
    cam.data.clip_start = 0.15
    cam.data.clip_end = max((hi - lo).length * 4.0 + standoff + 20.0, 120.0)


def _render_arch_audit_tiles(
    sc: bpy.types.Scene,
    cam: bpy.types.Object,
    studio_col: bpy.types.Collection,
    targets: list[bpy.types.Object],
    lo: Vector,
    hi: Vector,
    out_dir: str,
    forward_axis: str,
    fast: bool,
) -> list[dict]:
    """Render all tiles for the mandatory All-Sides, Back-Side & Architectural Macro Audit Sheet."""
    import bmesh as _bm
    from vflib import integrity as _vfi

    arch_tiles: list[dict] = []
    bldg_lo, bldg_hi = _building_only_bbox(targets, lo, hi)
    bldg_center = (bldg_lo + bldg_hi) * 0.5
    bldg_size = bldg_hi - bldg_lo

    # Include a subtle slice of sidewalk/ground beneath the plinth
    elev_lo = Vector((bldg_lo.x - 0.5, bldg_lo.y - 0.5, min(bldg_lo.z, lo.z + 0.15) - 0.15))
    elev_hi = Vector((bldg_hi.x + 0.5, bldg_hi.y + 0.5, bldg_hi.z + 0.45))

    orig_rx, orig_ry = sc.render.resolution_x, sc.render.resolution_y
    elev_rx, elev_ry = (840, 560) if fast else (1080, 720)
    macro_rx, macro_ry = (640, 480) if fast else (820, 615)

    # Create a gentle camera-mounted interior fill light (toggled ON only for interior close-ups!)
    fill_ld = bpy.data.lights.new("QA_ArchIntFill", "POINT")
    fill_ld.energy = 180.0
    fill_ld.shadow_soft_size = 0.65
    fill_ob = bpy.data.objects.new("QA_ArchIntFill", fill_ld)
    studio_col.objects.link(fill_ob)
    fill_ob.hide_render = True

    def _render_tile(
        section: str,
        key: str,
        label: str,
        proj: str,
        rx: int,
        ry: int,
        interior_light: bool = False,
        hide_botanicals: bool = False,
    ) -> None:
        sc.render.resolution_x = rx
        sc.render.resolution_y = ry
        fill_ob.hide_render = not interior_light
        if interior_light:
            fill_ob.location = cam.location.copy()
        hidden_bots = []
        if hide_botanicals:
            for o in targets:
                if (
                    str(o.get("vf_detail_class") or "").lower() == "botanicals"
                    or any(k in o.name.lower() for k in ("palm", "botanical", "hedge", "bougainvillea", "tree", "foliage"))
                ) and not o.hide_render:
                    o.hide_render = True
                    hidden_bots.append(o)
        try:
            out_png = os.path.join(out_dir, f"tile_arch_{key}.png")
            _render_still(sc, out_png)
        finally:
            for o in hidden_bots:
                o.hide_render = False
        arch_tiles.append({
            "section": section,
            "key": key,
            "label": label,
            "path": out_png,
            "projection": proj,
        })

    try:
        # ---- 1. ALL 4 FULL-FRAME EXTERIOR ELEVATIONS (Front, Back [MANDATORY], Left, Right) ----
        if forward_axis == "+Y":
            elev_specs = [
                ("elev_front", "FRONT (+Y) ELEVATION", (0.0, 1.0, 0.0)),
                ("elev_back", "BACK (-Y) ELEVATION [MANDATORY]", (0.0, -1.0, 0.0)),
                ("elev_left", "LEFT (-X) ELEVATION", (-1.0, 0.0, 0.0)),
                ("elev_right", "RIGHT (+X) ELEVATION", (1.0, 0.0, 0.0)),
            ]
            back_dir = Vector((0.0, -1.0, 0.0))
        else:
            elev_specs = [
                ("elev_front", "FRONT (-Y) ELEVATION", (0.0, -1.0, 0.0)),
                ("elev_back", "BACK (+Y) ELEVATION [MANDATORY]", (0.0, 1.0, 0.0)),
                ("elev_left", "LEFT (-X) ELEVATION", (-1.0, 0.0, 0.0)),
                ("elev_right", "RIGHT (+X) ELEVATION", (1.0, 0.0, 0.0)),
            ]
            back_dir = Vector((0.0, 1.0, 0.0))

        for ek, elbl, edir in elev_specs:
            _frame_tight_elevation(cam, elev_lo, elev_hi, edir, elev_rx, elev_ry)
            _render_tile("elevations", ek, elbl, "ORTHO", elev_rx, elev_ry, interior_light=False)

        # ---- 2. EVERY HINGED DOOR CLOSE-UP (EXTERIOR & INTERIOR — EXPLICITLY INCLUDING REAR DOORS!) ----
        door_groups: dict[str, list[bpy.types.Object]] = defaultdict(list)
        for ob in targets:
            d_role = str(ob.get("vf_door_role") or "").strip().lower()
            low = ob.name.lower()
            is_hinged = (
                d_role in ("frame", "leaf")
                or bool(ob.get("vf_door_frame"))
                or bool(ob.get("vf_door_leaf"))
                or (
                    "door" in low
                    and ("frame" in low or "leaf" in low)
                    and not any(ex in low for ex in ("baydoor", "bay_door", "garage", "track", "opener"))
                )
            )
            if not is_hinged:
                continue
            did = (
                str(ob.get("vf_door_id") or "").strip()
                or str(ob.get("vf_opening_id") or "").strip()
                or str(ob.get("vf_opening_name") or "").strip()
            )
            if not did:
                did = ob.name
                for suf in ("_Frame", "_Leaf_L", "_Leaf_R", "_Leaf"):
                    if did.endswith(suf):
                        did = did[:-len(suf)]
                        break
            door_groups[did].append(ob)

        # Prioritize rear doors first, then other doors (up to 6 doors = 12 panels)
        sorted_doors = sorted(
            door_groups.items(),
            key=lambda kv: (0 if "rear" in kv[0].lower() or "back" in kv[0].lower() else 1, kv[0]),
        )[:6]

        for d_idx, (did, dobjs) in enumerate(sorted_doors):
            dlo, dhi = _world_bbox(dobjs)
            dc = (dlo + dhi) * 0.5
            dd = dhi - dlo
            # Determine outward normal from metadata or building centroid
            out_n = None
            for dob in dobjs:
                nm = _vfi._parse_vec3_prop(dob.get("vf_opening_normal"))
                if nm is not None and nm.length > 0.5:
                    out_n = Vector((nm.x, nm.y, 0.0)).normalized()
                    break
            if out_n is None:
                if dd.x >= dd.y:
                    out_n = Vector((0.0, 1.0 if dc.y >= bldg_center.y else -1.0, 0.0))
                else:
                    out_n = Vector((1.0 if dc.x >= bldg_center.x else -1.0, 0.0, 0.0))
            # Make sure out_n truly points away from building center
            if (dc - bldg_center).dot(out_n) < 0:
                out_n = -out_n

            dw = max(dd.x, dd.y, 0.9)
            dh = max(dd.z, 2.0)
            is_rear = ("rear" in did.lower()) or ("back" in did.lower()) or (out_n.dot(back_dir) > 0.7)
            rear_tag = " [REAR]" if is_rear else ""
            safe_id = f"door_{d_idx:02d}"

            # Exterior close-up (slightly angled? Straight-on shows horizontal misalignment & gaps best!)
            ext_dist = max(dw, dh) * 1.38
            _aim_persp_cam(
                cam,
                dc + out_n * ext_dist + Vector((0.0, 0.0, 0.06)),
                dc + Vector((0.0, 0.0, 0.04)),
                lens_mm=45.0,
                clip_start=0.10,
            )
            _render_tile("doors", f"{safe_id}_ext", f"DOOR{rear_tag}: {did} (EXTERIOR)", "PERSP", macro_rx, macro_ry, interior_light=False)

            # Interior close-up (wider 34mm lens so interior jambs/stucco gaps & panic bars fit cleanly)
            int_dist = min(2.35, max(dw, dh) * 1.05)
            _aim_persp_cam(
                cam,
                dc - out_n * int_dist + Vector((0.0, 0.0, 0.06)),
                dc + Vector((0.0, 0.0, 0.04)),
                lens_mm=34.0,
                clip_start=0.05,
            )
            _render_tile("doors", f"{safe_id}_int", f"DOOR{rear_tag}: {did} (INTERIOR)", "PERSP", macro_rx, macro_ry, interior_light=True)

        # ---- 3. SECTIONAL BAY DOOR ANIMATION STRIP (t=0.0 Closed, t=0.5 Mid-Bend, t=1.0 Open) ----
        target_bay_ids = {_vfi._bay_door_id(o) for o in targets}
        bay_arms = [
            a for a in bpy.context.scene.objects
            if a.type == "ARMATURE"
            and (
                str(a.get("vf_bay_role") or "").strip().lower() == "armature"
                or a.get("vf_bay_door_id") is not None
                or bool(a.get("vf_bay_door"))
                or a.get("vf_bay_door_meta_json") is not None
                or any(k in a.name.lower() for k in ("baydoor", "bay_door", "sectional"))
            )
            and (
                any(any(md.type == "ARMATURE" and md.object == a for md in mob.modifiers) for mob in targets)
                or _vfi._bay_door_id(a) in target_bay_ids
            )
        ]
        bay_arms.sort(key=lambda a: a.name)
        if bay_arms:
            orig_frame = sc.frame_current
            orig_sub = sc.frame_subframe
            saved_arm_states = []
            try:
                # Bind Open action on all bay doors so they animate cleanly together
                arm_actions = []
                for arm in bay_arms:
                    ad = arm.animation_data
                    open_act = None
                    f0, f1 = 1.0, 60.0
                    pref = str(arm.get("vf_bay_open_action") or "").strip()
                    if pref and pref in bpy.data.actions:
                        open_act = bpy.data.actions[pref]
                        fr = open_act.frame_range
                        if fr[1] > fr[0]:
                            f0, f1 = float(fr[0]), float(fr[1])
                    if open_act is None and ad is not None:
                        if ad.action is not None and "close" not in ad.action.name.lower():
                            open_act = ad.action
                            fr = open_act.frame_range
                            if fr[1] > fr[0]:
                                f0, f1 = float(fr[0]), float(fr[1])
                        elif ad.nla_tracks:
                            for tr in ad.nla_tracks:
                                for st in tr.strips:
                                    if st.action and ("open" in st.action.name.lower() or "open" in st.name.lower()):
                                        open_act = st.action
                                        f0, f1 = float(st.action_frame_start), float(st.action_frame_end)
                                        break
                                if open_act is not None:
                                    break
                    saved_arm_states.append((
                        arm,
                        ad.action if ad else None,
                        getattr(ad, "action_slot", None) if ad else None,
                        ad.use_nla if ad else None,
                        {pb.name: (pb.location.copy(), pb.rotation_quaternion.copy(), pb.rotation_euler.copy(), pb.scale.copy()) for pb in arm.pose.bones},
                    ))
                    if open_act is not None:
                        if ad is None:
                            ad = arm.animation_data_create()
                        ad.use_nla = False
                        ad.action = open_act
                        slots = getattr(open_act, "slots", None)
                        if slots is not None and hasattr(ad, "action_slot"):
                            for sl in slots:
                                if getattr(sl, "target_id_type", "") == "OBJECT":
                                    try:
                                        ad.action_slot = sl
                                        break
                                    except Exception:
                                        pass
                        arm_actions.append((arm, open_act, f0, f1))

                # Frame primary bay door at t=0.0 from an interior 3/4 view showing opening + track elbow + ceiling track
                hero_arm = bay_arms[0]
                hero_bid = _vfi._bay_door_id(hero_arm)
                hero_bay_obs = [
                    o for o in targets
                    if _vfi._bay_door_id(o) == hero_bid
                    or any(md.type == "ARMATURE" and md.object == hero_arm for md in o.modifiers)
                ]
                if arm_actions:
                    f0_h = arm_actions[0][2]
                    sc.frame_set(int(math.floor(f0_h)), subframe=f0_h - math.floor(f0_h))
                    bpy.context.view_layer.update()
                bay_frame_obs = [o for o in hero_bay_obs if _vfi._bay_role(o) != "track"] or hero_bay_obs
                b_lo, b_hi = _world_bbox(bay_frame_obs)
                bc = (b_lo + b_hi) * 0.5
                bd = b_hi - b_lo
                if bd.x >= bd.y:
                    bay_out = Vector((0.0, 1.0 if bc.y >= bldg_center.y else -1.0, 0.0))
                    bay_u = Vector((1.0, 0.0, 0.0))
                else:
                    bay_out = Vector((1.0 if bc.x >= bldg_center.x else -1.0, 0.0, 0.0))
                    bay_u = Vector((0.0, 1.0, 0.0))
                bw = max(bd.x, bd.y, 3.0)
                bh = max(bd.z, 3.0)

                # Interior 3/4 view inside the bay looking out at the door + curved elbow + overhead track
                cam_bay_loc = bc - bay_out * max(bh * 1.25, 4.4) + bay_u * max(bw * 0.62, 2.2) + Vector((0.0, 0.0, -bh * 0.08))
                cam_bay_tgt = bc - bay_out * 0.95 + Vector((0.0, 0.0, bh * 0.22))
                _aim_persp_cam(cam, cam_bay_loc, cam_bay_tgt, lens_mm=28.0, clip_start=0.05)

                for t_val, t_key, t_lbl in (
                    (0.0, "bay_t00", f"BAY DOOR {hero_bid}: t=0.0 CLOSED (INT 3/4)"),
                    (0.5, "bay_t05", f"BAY DOOR {hero_bid}: t=0.5 MID-BEND (INT 3/4)"),
                    (1.0, "bay_t10", f"BAY DOOR {hero_bid}: t=1.0 OPEN (INT 3/4)"),
                ):
                    if arm_actions:
                        f0_h, f1_h = arm_actions[0][2], arm_actions[0][3]
                        ff = f0_h + t_val * (f1_h - f0_h)
                        sc.frame_set(int(math.floor(ff)), subframe=ff - math.floor(ff))
                        bpy.context.view_layer.update()
                    _render_tile("bay_doors", t_key, t_lbl, "PERSP", macro_rx, macro_ry, interior_light=True)
            finally:
                for arm, s_act, s_slot, s_nla, s_pose in saved_arm_states:
                    ad = arm.animation_data
                    if ad is not None:
                        ad.action = s_act
                        if hasattr(ad, "action_slot"):
                            try:
                                ad.action_slot = s_slot
                            except Exception:
                                pass
                        if s_nla is not None:
                            ad.use_nla = s_nla
                    for bname, (loc, q, eul, scl) in s_pose.items():
                        pb = arm.pose.bones.get(bname)
                        if pb is not None:
                            pb.location = loc
                            pb.rotation_quaternion = q
                            pb.rotation_euler = eul
                            pb.scale = scl
                sc.frame_set(orig_frame, subframe=orig_sub)
                bpy.context.view_layer.update()

        # ---- 4. AUTO-FRAMED ARCHITECTURAL DETAIL MACROS ----
        # (4a) Back/Side Vents & Belt Course Macro
        vent_obs = [
            o for o in targets
            if _vfi._arch_role(o) == "wall_vent"
            or (any(k in o.name.lower() for k in ("vent", "louver", "louvre")) and "hvac" not in o.name.lower())
        ]
        vent_tgt = None
        vent_out = back_dir.copy()
        if vent_obs:
            vlo, vhi = _world_bbox([vent_obs[0]])
            vent_tgt = (vlo + vhi) * 0.5
            vd = vhi - vlo
            if vd.x >= vd.y:
                vent_out = Vector((0.0, 1.0 if vent_tgt.y >= bldg_center.y else -1.0, 0.0))
            else:
                vent_out = Vector((1.0 if vent_tgt.x >= bldg_center.x else -1.0, 0.0, 0.0))
        else:
            # Fallback: search for rear louver vent cluster inside Facade_Trim, or frame upper rear wall center
            trim_ob = next((o for o in targets if "facade_trim" in o.name.lower() or "trim" in o.name.lower()), None)
            if trim_ob is not None:
                bm_tr = _bm.new()
                bm_tr.from_mesh(trim_ob.data)
                bm_tr.transform(trim_ob.matrix_world)
                bm_tr.verts.ensure_lookup_table()
                _, isls = _vfi._connected_islands_data(bm_tr)
                bm_tr.free()
                rear_slats = [
                    isl for isl in isls
                    if 0.015 <= isl["dims"].z <= 0.12
                    and 0.35 <= max(isl["dims"].x, isl["dims"].y) <= 2.40
                    and (isl["center"] - bldg_center).dot(back_dir) > 0.35 * min(bldg_size.x, bldg_size.y)
                ]
                if rear_slats:
                    vent_tgt = rear_slats[len(rear_slats) // 2]["center"]
                    vent_out = back_dir.copy()
            if vent_tgt is None:
                vent_tgt = bldg_center + back_dir * (0.5 * (bldg_size.y if abs(back_dir.y) > 0.5 else bldg_size.x))
                vent_tgt.z = bldg_lo.z + 0.58 * bldg_size.z
                vent_out = back_dir.copy()

        _aim_persp_cam(
            cam,
            vent_tgt + vent_out * 2.8 + Vector((0.45, 0.0, -0.15)),
            vent_tgt,
            lens_mm=45.0,
            clip_start=0.10,
        )
        _render_tile("macros", "macro_vents_belt", "MACRO: REAR VENTS & BELT COURSE", "PERSP", macro_rx, macro_ry, hide_botanicals=True)

        # (4b) Rooftop HVAC Macro (if present)
        hvac_obs = [o for o in targets if _vfi._arch_role(o) == "rooftop_hvac" or "hvac" in o.name.lower()]
        if hvac_obs:
            hlo, hhi = _world_bbox([hvac_obs[0]])
            hc = (hlo + hhi) * 0.5
            hr = max((hhi - hlo).length * 0.5, 0.5)
            _aim_persp_cam(
                cam,
                hc + Vector((hr * 1.45, -hr * 1.55, hr * 1.45)),
                hc + Vector((0.0, 0.0, (hhi.z - hlo.z) * 0.25)),
                lens_mm=50.0,
                clip_start=0.05,
            )
            _render_tile("macros", "macro_hvac", "MACRO: ROOFTOP HVAC SHROUD & HUB", "PERSP", macro_rx, macro_ry)

        # Helper for unobstructed line-of-sight verification on architectural macros
        def _is_botanical_ob(o: bpy.types.Object | None) -> bool:
            if o is None:
                return False
            if str(o.get("vf_detail_class") or "").lower() == "botanicals":
                return True
            low_n = o.name.lower()
            return any(k in low_n for k in ("palm", "botanical", "hedge", "bougainvillea", "tree", "foliage"))

        def _check_macro_los(cam_loc: Vector, tgt_pt: Vector, tol: float = 0.40) -> tuple[bool, bool]:
            """Return `(clear_all, clear_non_botanical)` along ray `cam_loc -> tgt_pt`."""
            vec = tgt_pt - cam_loc
            dist = vec.length
            if dist < 1e-4:
                return False, False
            ray_dir = vec / dist
            dg = bpy.context.evaluated_depsgraph_get()
            hit, hit_loc, _hn, _hi, hit_ob, _hm = sc.ray_cast(dg, cam_loc, ray_dir, distance=dist)
            if not hit:
                return True, True
            hit_dist = (hit_loc - cam_loc).length
            if hit_dist >= max(0.0, dist - tol):
                return True, True
            if _is_botanical_ob(hit_ob):
                probe_start = hit_loc + ray_dir * 0.08
                rem = max(0.0, dist - hit_dist - 0.08)
                if rem <= tol:
                    return False, True
                hit2, hit_loc2, _hn2, _hi2, hit_ob2, _hm2 = sc.ray_cast(dg, probe_start, ray_dir, distance=rem)
                if not hit2 or (hit_loc2 - cam_loc).length >= max(0.0, dist - tol) or _is_botanical_ob(hit_ob2):
                    return False, True
                return False, False
            return False, False

        def _outward_facade_normal(pt: Vector, dims_xy: tuple[float, float] | None = None) -> Vector:
            """Compute outward horizontal unit normal pointing away from building center & perpendicular to facade."""
            rad_xy = Vector((pt.x - bldg_center.x, pt.y - bldg_center.y, 0.0))
            d_faces = [
                (abs(pt.x - bldg_hi.x), Vector((1.0, 0.0, 0.0))),
                (abs(pt.x - bldg_lo.x), Vector((-1.0, 0.0, 0.0))),
                (abs(pt.y - bldg_hi.y), Vector((0.0, 1.0, 0.0))),
                (abs(pt.y - bldg_lo.y), Vector((0.0, -1.0, 0.0))),
            ]
            d_faces.sort(key=lambda t: t[0])
            if dims_xy is not None:
                dx_i, dy_i = dims_xy
                if dx_i > 1e-4 and dy_i > 1e-4 and (min(dx_i, dy_i) / max(dx_i, dy_i)) < 0.78:
                    # Thin axis of a facade-mounted pilaster/element is perpendicular to its host wall
                    if dx_i < dy_i:
                        out_v = Vector((1.0 if pt.x >= bldg_center.x else -1.0, 0.0, 0.0))
                    else:
                        out_v = Vector((0.0, 1.0 if pt.y >= bldg_center.y else -1.0, 0.0))
                    if rad_xy.dot(out_v) < -0.05 and d_faces[0][0] <= 0.75:
                        out_v = d_faces[0][1].copy()
                    return out_v.normalized()
            if d_faces[0][0] <= 0.75:
                out_v = d_faces[0][1].copy()
            else:
                nx_r = abs(rad_xy.x) / max(bldg_size.x * 0.5, 0.1)
                ny_r = abs(rad_xy.y) / max(bldg_size.y * 0.5, 0.1)
                if nx_r >= ny_r:
                    out_v = Vector((1.0 if rad_xy.x >= 0.0 else -1.0, 0.0, 0.0))
                else:
                    out_v = Vector((0.0, 1.0 if rad_xy.y >= 0.0 else -1.0, 0.0))
            if rad_xy.length > 1e-4 and rad_xy.dot(out_v) < 0.0:
                out_v = -out_v
            return out_v.normalized()

        # (4c) Stepped Parapet & Coping Junction Macro
        step_obs = [
            o for o in targets
            if _vfi._arch_role(o) in ("parapet_coping", "parapet_step")
            or any(k in o.name.lower() for k in ("parapet", "coping"))
        ]
        # Prefer explicitly tagged `parapet_coping` objects first
        step_obs.sort(key=lambda o: (0 if _vfi._arch_role(o) == "parapet_coping" else 1, o.name))

        step_candidates: list[tuple[Vector, float]] = []
        for sob in step_obs:
            raw_steps = sob.get("vf_parapet_steps_json")
            if not raw_steps:
                continue
            try:
                parsed_steps = json.loads(str(raw_steps))
            except Exception:
                parsed_steps = None
            if not isinstance(parsed_steps, list):
                continue
            for st in parsed_steps:
                if not isinstance(st, dict):
                    continue
                p_xy = st.get("p_out") or st.get("pos") or st.get("point")
                if isinstance(p_xy, (list, tuple)) and len(p_xy) >= 2:
                    sx, sy = float(p_xy[0]), float(p_xy[1])
                elif "x" in st and "y" in st:
                    sx, sy = float(st["x"]), float(st["y"])
                else:
                    continue
                z_lo_s = st.get("z_low")
                z_hi_s = st.get("z_high")
                if z_lo_s is not None and z_hi_s is not None:
                    z_lo_f, z_hi_f = float(z_lo_s), float(z_hi_s)
                    z_mid = float(st.get("z_mid", 0.5 * (z_lo_f + z_hi_f)))
                    dz_s = abs(z_hi_f - z_lo_f)
                elif st.get("z_mid") is not None:
                    z_mid = float(st["z_mid"])
                    dz_s = 0.55
                elif isinstance(p_xy, (list, tuple)) and len(p_xy) >= 3:
                    z_mid = float(p_xy[2])
                    dz_s = 0.55
                else:
                    continue
                wp = sob.matrix_world @ Vector((sx, sy, z_mid))
                step_candidates.append((wp, dz_s))

        pc = None
        par_cam_loc = None
        if step_candidates:
            # Prefer real height steps; test elevated 3/4 exterior camera ~1.8-2.4 m away outside/above
            best_par = None  # (score, cam_loc, target_pt)
            for idx_s, (wp, dz_s) in enumerate(step_candidates):
                face_n = _outward_facade_normal(wp)
                face_tan = Vector((-face_n.y, face_n.x, 0.0)).normalized()
                horiz_d = max(1.65, min(2.05, 1.55 + 0.35 * dz_s))
                elev_z = max(0.82, min(1.12, 0.50 * dz_s + 0.55))
                for side_sign in (1.0, -1.0):
                    # Elevated 3/4 view strictly outside the parapet face (total dist ~2.0-2.3 m)
                    dir_xy = (0.78 * face_n + 0.625 * side_sign * face_tan).normalized()
                    cand_loc = wp + dir_xy * horiz_d + Vector((0.0, 0.0, elev_z))
                    clear_all, clear_non_bot = _check_macro_los(cand_loc, wp, tol=0.35)
                    score = (
                        2 if clear_all else (1 if clear_non_bot else 0),
                        1 if dz_s >= 0.15 else 0,
                        -idx_s,
                    )
                    if best_par is None or score > best_par[0]:
                        best_par = (score, cand_loc, wp)
                    if clear_all and dz_s >= 0.15 and idx_s == 0:
                        break
                if best_par is not None and best_par[0][0] == 2 and best_par[0][1] == 1:
                    break
            if best_par is not None:
                par_cam_loc, pc = best_par[1], best_par[2]

        if pc is None:
            # Fallback when no `vf_parapet_steps_json` exists: search coping/shell perimeter for a height step,
            # or fall back to an exterior parapet roofline corner (NEVER bbox center over the roof/skylight!)
            probe_obs = list(step_obs)
            shell_ob = next((o for o in targets if _vfi._is_wall_shell_candidate(o) and "interior" not in o.name.lower()), None)
            if shell_ob is not None and shell_ob not in probe_obs:
                probe_obs.append(shell_ob)
            for pob in probe_obs:
                bm_sh = _bm.new()
                bm_sh.from_mesh(pob.data)
                bm_sh.transform(pob.matrix_world)
                top_vs = [v.co.copy() for v in bm_sh.verts if v.co.z > bldg_lo.z + 0.72 * bldg_size.z]
                bm_sh.free()
                if top_vs:
                    z_levels = sorted({round(v.z, 1) for v in top_vs})
                    if len(z_levels) >= 2:
                        z_mid_lvl = z_levels[-2]
                        step_vs = [v for v in top_vs if abs(v.z - z_mid_lvl) < 0.25]
                        hi_vs = [v for v in top_vs if v.z > z_mid_lvl + 0.25]
                        if step_vs and hi_vs:
                            best_v = min(step_vs, key=lambda sv: min((sv - hv).length for hv in hi_vs))
                            pc = best_v + Vector((0.0, 0.0, 0.15))
                            break
            if pc is None:
                # Sensible exterior parapet-corner fallback
                pc = Vector((bldg_hi.x - 0.15, bldg_hi.y - 0.15, bldg_hi.z - 0.25))

        if par_cam_loc is None:
            par_out = Vector((pc.x - bldg_center.x, pc.y - bldg_center.y, 0.0))
            if par_out.length < 1e-4:
                par_out = Vector((1.0, 1.0, 0.0))
            par_out.normalize()
            par_cam_loc = pc + par_out * 1.95 + Vector((0.0, 0.0, 0.95))

        _aim_persp_cam(
            cam,
            par_cam_loc,
            pc,
            lens_mm=50.0,
            clip_start=0.05,
        )
        _render_tile("macros", "macro_parapet", "MACRO: STEPPED PARAPET & COPING", "PERSP", macro_rx, macro_ry, hide_botanicals=True)

        # (4d) Plinth & Pilaster Base Junction Macro (low exterior 3/4 grazing angle exposing plinth-to-ground & pilaster-to-plinth junction!)
        pilaster_obs = [
            o for o in targets
            if _vfi._arch_role(o) == "pilaster"
            or ("pilaster" in o.name.lower() and _vfi._arch_role(o) != "plinth")
        ]
        plinth_obs = [
            o for o in targets
            if _vfi._arch_role(o) == "plinth"
            or ("plinth" in o.name.lower() and _vfi._arch_role(o) != "pilaster")
        ]

        # Determine authoritative plinth ground & top Z
        plinth_ground_z = bldg_lo.z
        plinth_top_z = bldg_lo.z + 0.30
        if plinth_obs:
            p0 = plinth_obs[0]
            if p0.get("vf_ground_z") is not None:
                plinth_ground_z = float(p0["vf_ground_z"])
            if p0.get("vf_plinth_top_z") is not None:
                plinth_top_z = float(p0["vf_plinth_top_z"])
            else:
                pl_lo, pl_hi = _world_bbox([p0])
                plinth_ground_z = float(p0.get("vf_ground_z", pl_lo.z))
                plinth_top_z = pl_hi.z
        elif pilaster_obs and pilaster_obs[0].get("vf_ground_z") is not None:
            plinth_ground_z = float(pilaster_obs[0]["vf_ground_z"])
            plinth_top_z = plinth_ground_z + 0.30

        # Frame the plinth-to-ground & pilaster-to-plinth junction at z = plinth_top_z * 0.6
        # (with elevated-datum safety if ground_z > 0.25 m)
        z_plinth_tgt = (
            plinth_top_z * 0.6
            if plinth_ground_z <= 0.25
            else (plinth_ground_z + max(plinth_top_z - plinth_ground_z, 0.20) * 0.6)
        )

        # Gather individual exterior pilaster base candidates (splitting merged multi-pilaster meshes into islands!)
        pil_candidates: list[dict] = []
        for pob in pilaster_obs:
            bm_p = _bm.new()
            bm_p.from_mesh(pob.data)
            bm_p.transform(pob.matrix_world)
            bm_p.verts.ensure_lookup_table()
            _, p_isls = _vfi._connected_islands_data(bm_p)
            bm_p.free()
            tall_isls = [
                isl for isl in p_isls
                if isl["dims"].z >= 1.0 and max(isl["dims"].x, isl["dims"].y) <= 1.25
            ]
            use_isls = tall_isls if tall_isls else p_isls
            for isl in use_isls:
                pil_candidates.append({
                    "pt": Vector((isl["center"].x, isl["center"].y, z_plinth_tgt)),
                    "dims_xy": (float(isl["dims"].x), float(isl["dims"].y)),
                    "height": float(isl["dims"].z),
                    "source": "pilaster",
                })

        # Fallback 1: extract exterior perimeter segments from `vf_arch_role == "plinth"` (NEVER interior bbox center!)
        if not pil_candidates and plinth_obs:
            for pob in plinth_obs:
                bm_p = _bm.new()
                bm_p.from_mesh(pob.data)
                bm_p.transform(pob.matrix_world)
                bm_p.verts.ensure_lookup_table()
                _, p_isls = _vfi._connected_islands_data(bm_p)
                bm_p.free()
                for isl in p_isls:
                    dx_i, dy_i = float(isl["dims"].x), float(isl["dims"].y)
                    # Only use thin single-wall plinth runs (skip full-perimeter merged rings whose center is indoors)
                    if min(dx_i, dy_i) <= 0.45 and max(dx_i, dy_i) >= 0.40:
                        pil_candidates.append({
                            "pt": Vector((isl["center"].x, isl["center"].y, z_plinth_tgt)),
                            "dims_xy": (dx_i, dy_i),
                            "height": float(isl["dims"].z),
                            "source": "plinth",
                        })
            if not pil_candidates:
                # Sample exterior mid-face points along building perimeter for continuous wrapped plinths
                for pt_s, d_xy in (
                    (Vector((bldg_hi.x, bldg_center.y, z_plinth_tgt)), (0.08, 1.0)),
                    (Vector((bldg_lo.x, bldg_center.y, z_plinth_tgt)), (0.08, 1.0)),
                    (Vector((bldg_center.x, bldg_hi.y, z_plinth_tgt)), (1.0, 0.08)),
                    (Vector((bldg_center.x, bldg_lo.y, z_plinth_tgt)), (1.0, 0.08)),
                ):
                    pil_candidates.append({"pt": pt_s, "dims_xy": d_xy, "height": 0.30, "source": "plinth"})

        # Fallback 2: untagged legacy `Facade_Trim` pilaster islands
        if not pil_candidates:
            trim_ob = next((o for o in targets if "facade_trim" in o.name.lower() or "trim" in o.name.lower()), None)
            if trim_ob is not None:
                bm_tr = _bm.new()
                bm_tr.from_mesh(trim_ob.data)
                bm_tr.transform(trim_ob.matrix_world)
                bm_tr.verts.ensure_lookup_table()
                _, isls = _vfi._connected_islands_data(bm_tr)
                bm_tr.free()
                for isl in isls:
                    if (
                        isl["dims"].z >= 2.20
                        and 0.06 <= min(isl["dims"].x, isl["dims"].y) <= 0.35
                        and 0.10 <= max(isl["dims"].x, isl["dims"].y) <= 0.55
                        and (bldg_lo.z + 0.15) <= isl["lo"].z <= (bldg_lo.z + 0.65)
                    ):
                        pil_candidates.append({
                            "pt": Vector((isl["center"].x, isl["center"].y, z_plinth_tgt)),
                            "dims_xy": (float(isl["dims"].x), float(isl["dims"].y)),
                            "height": float(isl["dims"].z),
                            "source": "trim",
                        })

        if not pil_candidates:
            pil_candidates.append({
                "pt": Vector((bldg_hi.x, bldg_lo.y + 0.25 * bldg_size.y, z_plinth_tgt)),
                "dims_xy": (0.10, 0.30),
                "height": 2.0,
                "source": "fallback",
            })

        # Order candidates preferring middle pilasters on an exterior perimeter run (not extremes)
        pil_candidates.sort(key=lambda c: (-round(c["height"], 1), c["pt"].x, c["pt"].y))
        n_cands = len(pil_candidates)
        mid_idx = n_cands // 2
        ordered_cands = sorted(
            enumerate(pil_candidates),
            key=lambda iv: (abs(iv[0] - mid_idx), iv[0]),
        )

        best_pil = None  # (score, cam_loc, tgt_pt)
        for _rank, (_orig_i, cand) in enumerate(ordered_cands):
            pt_p = cand["pt"]
            p_out = _outward_facade_normal(pt_p, dims_xy=cand["dims_xy"])
            p_tan = Vector((-p_out.y, p_out.x, 0.0)).normalized()
            for side_sign in (1.0, -1.0):
                # Strictly exterior low 3/4 grazing camera (~1.85 m away) framing ground + plinth + pilaster base
                cand_cam = pt_p + p_out * 1.45 + p_tan * (side_sign * 1.12) + Vector((0.0, 0.0, 0.34))
                # Confirm camera lies outside building footprint along p_out
                is_outside = (
                    cand_cam.x < bldg_lo.x - 0.15
                    or cand_cam.x > bldg_hi.x + 0.15
                    or cand_cam.y < bldg_lo.y - 0.15
                    or cand_cam.y > bldg_hi.y + 0.15
                )
                clear_all, clear_non_bot = _check_macro_los(cand_cam, pt_p, tol=0.35)
                score = (
                    1 if is_outside else 0,
                    2 if clear_all else (1 if clear_non_bot else 0),
                    round(cand["height"], 2),
                    -_rank,
                )
                if best_pil is None or score > best_pil[0]:
                    best_pil = (score, cand_cam, pt_p)
                if is_outside and clear_all:
                    break
            if best_pil is not None and best_pil[0][0] == 1 and best_pil[0][1] == 2:
                break

        pil_cam_loc, bc_p = best_pil[1], best_pil[2]
        _aim_persp_cam(
            cam,
            pil_cam_loc,
            bc_p,
            lens_mm=50.0,
            clip_start=0.05,
        )
        _render_tile("macros", "macro_plinth_pilaster", "MACRO: PLINTH & PILASTER BASE", "PERSP", macro_rx, macro_ry, hide_botanicals=True)

        # (4e) Window-Wall Jamb Seams Closeup Macro (exposes any >= 2 mm jamb/mullion-to-masonry gap!)
        win_obs = [
            o for o in targets
            if (
                o.get("vf_window_id") is not None
                or str(o.get("vf_window_role") or "").strip().lower() in ("window", "curtain_wall")
                or str(o.get("vf_detail_class") or "").strip().lower() == "glazing"
                or any(k in o.name.lower() for k in ("glaz", "window", "curtain", "storefront", "transom"))
            )
            and not any(ex in o.name.lower() for ex in ("baydoor", "bay_door", "garage", "door_leaf", "door_frame", "table", "display"))
            and str(o.get("vf_bay_role") or o.get("vf_bay_door_part") or "") == ""
        ]
        win_jamb_cands: list[tuple[Vector, Vector, Vector]] = []  # (seam_pt, out_n, tan_in)
        for wob in win_obs:
            arc_pts = _vfi._parse_points_2d_prop(wob.get("vf_window_arc_pts"))
            oc_w = _vfi._parse_vec3_prop(wob.get("vf_opening_center"))
            oh_w = wob.get("vf_opening_height")
            wlo, whi = _world_bbox([wob])
            z_top_w = (oc_w.z + 0.5 * float(oh_w)) if (oc_w is not None and oh_w is not None) else whi.z
            z_bot_w = (oc_w.z - 0.5 * float(oh_w)) if (oc_w is not None and oh_w is not None) else wlo.z
            z_foc = z_top_w - min(0.24, max(0.10, 0.14 * (z_top_w - z_bot_w)))
            if len(arc_pts) >= 2:
                p0_w = Vector((arc_pts[0][0], arc_pts[0][1], z_foc))
                p1_w = Vector((arc_pts[1][0], arc_pts[1][1], z_foc))
                pn_w = Vector((arc_pts[-1][0], arc_pts[-1][1], z_foc))
                pnm1_w = Vector((arc_pts[-2][0], arc_pts[-2][1], z_foc))
                for p_end, p_adj in ((p0_w, p1_w), (pn_w, pnm1_w)):
                    t_in = Vector((p_adj.x - p_end.x, p_adj.y - p_end.y, 0.0))
                    if t_in.length > 1e-5:
                        t_in.normalize()
                        win_jamb_cands.append((p_end, _outward_facade_normal(p_end), t_in))
            elif oc_w is not None and wob.get("vf_opening_width") is not None:
                u_w = _vfi._parse_vec3_prop(wob.get("vf_opening_u_axis"))
                n_w = _vfi._parse_vec3_prop(wob.get("vf_opening_normal"))
                if u_w is not None and u_w.length > 0.5:
                    u_w = Vector((u_w.x, u_w.y, 0.0)).normalized()
                    out_w = (
                        Vector((n_w.x, n_w.y, 0.0)).normalized()
                        if (n_w is not None and n_w.length > 0.5)
                        else _outward_facade_normal(oc_w)
                    )
                    if (oc_w - bldg_center).dot(out_w) < 0:
                        out_w = -out_w
                    hw = 0.5 * float(wob.get("vf_opening_width"))
                    for sgn in (-1.0, 1.0):
                        p_j = Vector((oc_w.x + sgn * hw * u_w.x, oc_w.y + sgn * hw * u_w.y, z_foc))
                        win_jamb_cands.append((p_j, out_w, -u_w * sgn))
            else:
                bm_w = _vfi._world_bmesh(wob, evaluated=True)
                try:
                    _, g_isls = _vfi._connected_islands_data(bm_w)
                    for isl in g_isls:
                        if not _vfi._is_glass_island(wob, bm_w, isl):
                            continue
                        if isl["dims"].z < 0.35 or max(isl["dims"].x, isl["dims"].y) < 0.35:
                            continue
                        for cap in _vfi._extract_glass_end_caps(bm_w, isl):
                            z_fc = cap["z1"] - min(0.24, max(0.10, 0.14 * (cap["z1"] - cap["z0"])))
                            p_j = Vector((cap["pos"].x, cap["pos"].y, z_fc))
                            out_w = _outward_facade_normal(p_j)
                            win_jamb_cands.append((p_j, out_w, -cap["n_cap"]))
                finally:
                    bm_w.free()

        if win_jamb_cands:
            best_wj = None  # (score, cam_loc, tgt_pt)
            for idx_w, (p_j, out_w, t_in) in enumerate(win_jamb_cands):
                # Prefer exterior facade jambs (near building perimeter)
                dist_perim = min(
                    abs(p_j.x - bldg_lo.x), abs(p_j.x - bldg_hi.x),
                    abs(p_j.y - bldg_lo.y), abs(p_j.y - bldg_hi.y),
                )
                is_ext_jamb = dist_perim <= 0.65
                for ang_s in (0.04, -0.04, 0.16, -0.16):
                    cand_cam = p_j + out_w * 1.45 + t_in * (ang_s * 1.0) + Vector((0.0, 0.0, -0.04))
                    clear_all, clear_non_bot = _check_macro_los(cand_cam, p_j, tol=0.25)
                    score = (
                        1 if is_ext_jamb else 0,
                        2 if clear_all else (1 if clear_non_bot else 0),
                        -idx_w,
                    )
                    if best_wj is None or score > best_wj[0]:
                        best_wj = (score, cand_cam, p_j)
                    if is_ext_jamb and clear_all:
                        break
                if best_wj is not None and best_wj[0][0] == 1 and best_wj[0][1] == 2:
                    break
            if best_wj is not None:
                _aim_persp_cam(cam, best_wj[1], best_wj[2], lens_mm=52.0, clip_start=0.04)
                _render_tile(
                    "macros",
                    "macro_window_jamb",
                    "MACRO: WINDOW-WALL JAMB SEAMS",
                    "PERSP",
                    macro_rx,
                    macro_ry,
                    hide_botanicals=True,
                )

        # (4f) Stepped Parapet & Bulkhead T-Junction Closeup Macro (exposes step straddling / unwelded T-junctions!)
        shell_cands_t = [
            o for o in targets
            if _vfi._is_wall_shell_candidate(o)
            and "interior" not in o.name.lower()
            and _vfi._arch_role(o) not in ("plinth", "pilaster", "parapet_coping", "parapet_step", "trim_belt", "wall_vent", "canopy")
        ]
        tj_cands: list[tuple[Vector, Vector, Vector, int]] = []  # (tgt, n_low, inward_t, priority)
        if shell_cands_t:
            from mathutils.bvhtree import BVHTree as _BVHTree

            sh_bms = []
            sv_all: list[Vector] = []
            st_all: list[tuple[int, int, int]] = []
            try:
                for sob in shell_cands_t:
                    bm_s = _vfi._world_bmesh(sob, evaluated=True)
                    _, s_isls = _vfi._connected_islands_data(bm_s)
                    sh_bms.append((sob, bm_s, s_isls))
                    base_s = len(sv_all)
                    sv_all.extend(v.co.copy() for v in bm_s.verts)
                    for f in bm_s.faces:
                        if len(f.verts) >= 3:
                            v0 = base_s + f.verts[0].index
                            for k in range(1, len(f.verts) - 1):
                                st_all.append((v0, base_s + f.verts[k].index, base_s + f.verts[k + 1].index))
                if st_all:
                    sh_bvh = _BVHTree.FromPolygons(sv_all, st_all, epsilon=0.0)
                    geom_steps = _vfi._detect_parapet_steps_geom(
                        sh_bms, sh_bvh, bldg_lo.z, bldg_size.z, bldg_center.x, bldg_center.y
                    )
                    for st in geom_steps:
                        p_st = st["pos"].copy()
                        n_low = st["n_low"]
                        in_t = st["inward_t"]
                        z_top_st = st["z_high"]
                        # Check if a roof bulkhead/cross-wall joins behind this parapet step
                        p_bh_probe = n_low * p_st.dot(n_low) + in_t * (st["t_inner"] + 0.45) + Vector((0.0, 0.0, z_top_st + 0.25))
                        loc_bh, _, _, _ = sh_bvh.ray_cast(p_bh_probe, Vector((0.0, 0.0, -1.0)), 0.80)
                        has_bh = loc_bh is not None and loc_bh.z > st["z_low"] + 0.05
                        # Target the exact top T-junction corner slightly inward from the step riser
                        tgt_tj = Vector((p_st.x, p_st.y, 0.5 * (st["z_low"] + z_top_st) + 0.05)) + in_t * 0.14
                        tj_cands.append((tgt_tj, n_low, in_t, 2 if has_bh else 1))
            finally:
                for _, bm_s, _ in sh_bms:
                    bm_s.free()

        if tj_cands:
            tj_cands.sort(key=lambda t: (-t[3], t[0].y))
            best_tj = None  # (score, cam_loc, tgt_pt)
            for idx_t, (tgt_tj, n_low, in_t, prio) in enumerate(tj_cands):
                # Prefer elevated oblique roof-side 3/4 view (directly reveals bulkhead T-junction & step notch!)
                for side_w, side_label_bonus in ((1.0, 1), (-1.0, 0)):
                    cand_cam = tgt_tj + n_low * 1.15 + in_t * (side_w * 1.15) + Vector((0.0, 0.0, 1.05))
                    clear_all, clear_non_bot = _check_macro_los(cand_cam, tgt_tj, tol=0.25)
                    score = (
                        prio,
                        2 if clear_all else (1 if clear_non_bot else 0),
                        side_label_bonus,
                        -idx_t,
                    )
                    if best_tj is None or score > best_tj[0]:
                        best_tj = (score, cand_cam, tgt_tj)
                    if clear_all and prio == 2 and side_label_bonus == 1:
                        break
                if best_tj is not None and best_tj[0][0] == 2 and best_tj[0][1] == 2:
                    break
            if best_tj is not None:
                _aim_persp_cam(cam, best_tj[1], best_tj[2], lens_mm=55.0, clip_start=0.04)
                _render_tile(
                    "macros",
                    "macro_parapet_t_junction",
                    "MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION",
                    "PERSP",
                    macro_rx,
                    macro_ry,
                    hide_botanicals=True,
                )

        # (4g) Optional bonus CAD hardware macro (Forged Wheel / Brake Rotor hub shading)
        cad_disp = [
            o for o in targets
            if any(k in o.name.lower() for k in ("forgedwheel", "displaywheel", "drilledbrake", "displaybrake"))
        ]
        if cad_disp:
            clo, chi = _world_bbox([cad_disp[0]])
            cc = (clo + chi) * 0.5
            cd = chi - clo
            c_out = Vector((0.0, 1.0, 0.0)) if cd.y < cd.x else Vector((1.0, 0.0, 0.0))
            if (bldg_center - cc).dot(c_out) < 0:
                c_out = -c_out
            _aim_persp_cam(
                cam,
                cc + c_out * max(cd.length * 1.45, 0.85),
                cc,
                lens_mm=55.0,
                clip_start=0.02,
            )
            _render_tile("macros", "macro_cad_hardware", f"MACRO: CAD HARDWARE ({cad_disp[0].name})", "PERSP", macro_rx, macro_ry, interior_light=True)

        # ---- 5. HERO PROP & PRODUCT CLOSE-UP MACROS [MANDATORY 10/10 VISUAL PROOF] ----
        # Automatically pick up to 6 diverse interior/exterior hero prop & merchandise fixtures
        # (products, produce, deli, checkouts, CAD hardware, vending/ice) and render tight close-ups!
        prop_cands: list[tuple[int, str, bpy.types.Object]] = []
        seen_prop_data: set[int] = set()
        for o in targets:
            if o.type != "MESH" or o.data is None:
                continue
            ptr = o.data.as_pointer()
            if ptr in seen_prop_data:
                continue
            low = o.name.lower()
            if any(ex in low for ex in ("shell", "plinth", "pilaster", "parapet", "coping", "window", "storefront", "transom", "skylight", "door_", "bay_door", "interior_arch", "lighting", "bulb", "neon", "conduit", "duct", "louver", "vent")):
                continue
            prio = None
            if any(k in low for k in ("ice_merch", "vending", "shoppingcart", "pallet")):
                prio = 5
            elif any(k in low for k in ("gondola", "shelf", "product")) or (bool(o.get("vf_has_products")) and "cooler" not in low):
                prio = 0
            elif any(k in low for k in ("produce", "fruit", "bakery")):
                prio = 1
            elif any(k in low for k in ("deli_backprep", "deli_display", "espresso", "kitchen", "counter", "bar")):
                prio = 2
            elif any(k in low for k in ("checkout", "register")):
                prio = 3
            elif bool(o.get("vf_cad_source")) or "cad_" in low:
                prio = 4
            elif "cooler" in low or bool(o.get("vf_has_products")):
                prio = 0
            if prio is not None:
                seen_prop_data.add(ptr)
                prop_cands.append((prio, o.name, o))

        prop_cands.sort(key=lambda t: (t[0], t[1]))
        # Choose up to 6 diverse props across categories (prefer 1 per bucket first, then fill up to 2/bucket)
        selected_props: list[bpy.types.Object] = []
        bucket_cnt: dict[int, int] = defaultdict(int)
        for max_per_bucket in (1, 2):
            for prio, _nm, pob in prop_cands:
                if len(selected_props) >= 6:
                    break
                if pob in selected_props or bucket_cnt[prio] >= max_per_bucket:
                    continue
                bucket_cnt[prio] += 1
                selected_props.append(pob)

        for p_idx, pob in enumerate(selected_props):
            plo, phi = _world_bbox([pob])
            pc_o = (plo + phi) * 0.5
            pd_o = phi - plo
            low_p = pob.name.lower()
            is_counter_top = any(k in low_p for k in ("prep", "sink", "deli", "produce", "checkout", "counter", "table", "bar"))
            # Focus tight on the upper/product display zone (`68%` for counters/prep sinks, `58%` for tall shelves)
            tgt_p = Vector((pc_o.x, pc_o.y, plo.z + (0.66 if is_counter_top else 0.58) * pd_o.z))
            span = max(0.35, min(1.55, max(pd_o.x, pd_o.y, pd_o.z) * 0.62))
            dist_p = max(0.68, min(1.75, span * 1.40))
            is_ext_p = (
                pc_o.x < bldg_lo.x + 0.15 or pc_o.x > bldg_hi.x - 0.15
                or pc_o.y < bldg_lo.y + 0.15 or pc_o.y > bldg_hi.y - 0.15
            )
            # Prioritize viewing FROM the room interior (toward bldg_center) for interior props, with elevated top-front angle for counters/prep sinks!
            z_el = 0.44 if is_counter_top else 0.24
            inward = Vector((bldg_center.x - pc_o.x, bldg_center.y - pc_o.y, 0.0))
            inward = inward.normalized() if inward.length > 0.2 else Vector((0.0, 1.0, 0.0))
            perp = Vector((-inward.y, inward.x, 0.0))
            cand_dirs = [
                (inward * 0.85 + perp * 0.52 + Vector((0.0, 0.0, z_el))),
                (inward * 0.85 - perp * 0.52 + Vector((0.0, 0.0, z_el))),
                (inward + Vector((0.0, 0.0, z_el))),
                Vector((0.75, 0.66, z_el)), Vector((-0.75, 0.66, z_el)),
                Vector((0.75, -0.66, z_el)), Vector((-0.75, -0.66, z_el)),
                Vector((-0.96, 0.0, z_el)), Vector((0.96, 0.0, z_el)),
                Vector((0.0, 0.96, z_el)), Vector((0.0, -0.96, z_el)),
            ]
            best_p = None
            for di_p, vdir in enumerate(cand_dirs):
                vdir_n = vdir.normalized()
                cand_c = tgt_p + vdir_n * dist_p
                inside_ok = True
                if not is_ext_p:
                    inside_ok = (
                        bldg_lo.x + 0.35 <= cand_c.x <= bldg_hi.x - 0.35
                        and bldg_lo.y + 0.35 <= cand_c.y <= bldg_hi.y - 0.35
                        and cand_c.z <= bldg_hi.z - 0.35
                    )
                clear_all, clear_nb = _check_macro_los(cand_c, tgt_p, tol=max(0.18, 0.35 * min(pd_o.x, pd_o.y)))
                sc_p = (1 if inside_ok else 0, 2 if clear_all else (1 if clear_nb else 0), -di_p)
                if best_p is None or sc_p > best_p[0]:
                    best_p = (sc_p, cand_c)
                if inside_ok and clear_all:
                    break
            cam_p_loc = best_p[1] if best_p is not None else (tgt_p + cand_dirs[0].normalized() * dist_p)
            _aim_persp_cam(cam, cam_p_loc, tgt_p, lens_mm=50.0, clip_start=0.02)
            _render_tile(
                "prop_macros",
                f"prop_macro_{p_idx:02d}",
                f"PROP MACRO: {pob.name}",
                "PERSP",
                macro_rx,
                macro_ry,
                interior_light=(not is_ext_p),
            )
    finally:
        sc.render.resolution_x = orig_rx
        sc.render.resolution_y = orig_ry
        if fill_ob.name in bpy.data.objects:
            bpy.data.objects.remove(fill_ob, do_unlink=True)
        if fill_ld.name in bpy.data.lights:
            bpy.data.lights.remove(fill_ld)

    return arch_tiles


def run_pipeline(args: argparse.Namespace) -> dict:
    # Seed active detail tier + detail_overrides BEFORE importing/executing any builder script so vflib primitives match CLI/spec
    pre_spec = _load_asset_spec(args)
    pre_overrides = pre_spec.get("detail_overrides") if isinstance(pre_spec.get("detail_overrides"), dict) else None
    raw_pre_tier = str(getattr(args, "detail_tier", "auto") or "auto").strip().lower()
    if raw_pre_tier in ("low", "standard", "high", "ultra", "off"):
        os.environ["VELUM_DETAIL_TIER"] = raw_pre_tier
        try:
            from vflib import detail as _vf_detail

            _vf_detail.set_active_tier(raw_pre_tier, overrides=pre_overrides)
        except Exception:
            try:
                from vflib import detail as _vf_detail

                _vf_detail.set_active_tier(raw_pre_tier)
            except Exception:
                pass
    elif pre_spec.get("detail_tier"):
        spec_t = str(pre_spec["detail_tier"]).strip().lower()
        if spec_t in ("low", "standard", "high", "ultra", "off"):
            os.environ.setdefault("VELUM_DETAIL_TIER", spec_t)
            try:
                from vflib import detail as _vf_detail

                _vf_detail.set_active_tier(spec_t, overrides=pre_overrides)
            except Exception:
                try:
                    from vflib import detail as _vf_detail

                    _vf_detail.set_active_tier(spec_t)
                except Exception:
                    pass
    # Keep workflow_commands.qa synchronized with asset_spec.json['detail_tier'] if drifted
    try:
        spec_cands = []
        if getattr(args, "spec", ""):
            spec_cands.append(os.path.abspath(args.spec))
        if args.input:
            spec_cands.append(os.path.join(os.path.dirname(os.path.abspath(args.input)), "asset_spec.json"))
        spec_f = next((c for c in spec_cands if c and os.path.isfile(c)), "")
        if spec_f and pre_spec.get("detail_tier") and isinstance(pre_spec.get("workflow_commands"), dict):
            import re as _re_t

            st = str(pre_spec["detail_tier"]).strip().lower()
            qa_c = str(pre_spec["workflow_commands"].get("qa") or "")
            if st in ("low", "standard", "high", "ultra") and qa_c and f"--detail-tier {st}" not in qa_c:
                new_qa = _re_t.sub(r"--detail-tier\s+\S+", f"--detail-tier {st}", qa_c)
                if new_qa != qa_c:
                    pre_spec["workflow_commands"]["qa"] = new_qa
                    if pre_spec["workflow_commands"].get("qa_fast"):
                        pre_spec["workflow_commands"]["qa_fast"] = _re_t.sub(
                            r"--detail-tier\s+\S+", f"--detail-tier {st}", str(pre_spec["workflow_commands"]["qa_fast"])
                        )
                    with open(spec_f, "w", encoding="utf-8") as _fh_s:
                        json.dump(pre_spec, _fh_s, indent=2)
    except Exception:
        pass

    if args.input:
        _import_asset(os.path.abspath(args.input))

    _ensure_object_mode()
    raw_blend_scale = 1.0
    try:
        from vflib import core as _vf_core

        raw_blend_scale = float(_vf_core.get_scene_scale(bpy.context.scene))
        if abs(raw_blend_scale - 1.0) > 1e-3:
            _vf_core.scale_scene_uniform(1.0 / raw_blend_scale, scene=bpy.context.scene)
    except Exception:
        raw_blend_scale = float(bpy.context.scene.get("vf_scene_scale", 1.0) or 1.0)

    targets = _select_targets(args.collection, args.objects)
    if not targets:
        raise RuntimeError("No target MESH objects found to inspect and render.")

    os.makedirs(args.out_dir, exist_ok=True)
    spec = _load_asset_spec(args)
    is_high_poly = bool(getattr(args, "high_poly", False) or spec.get("high_poly_uncapped", False))
    spec_kind = str(spec.get("kind") or "").strip().lower()
    spec_sub = str(spec.get("subcategory") or spec.get("ugc_type") or "").strip().lower() or None
    if args.profile == "auto":
        default_prof = "roblox-ugc" if spec_kind == "ugc" else ("game" if is_high_poly else "roblox")
        resolved_profile = str(spec.get("qa_profile") or default_prof)
        if is_high_poly and resolved_profile == "roblox":
            resolved_profile = "game"
    else:
        resolved_profile = args.profile

    if args.max_tris is not None and args.max_tris >= 0:
        resolved_max_tris = int(args.max_tris)
    elif is_high_poly:
        resolved_max_tris = 0
    elif spec.get("qa_max_tris") is not None:
        resolved_max_tris = int(spec["qa_max_tris"])
    elif resolved_profile == "roblox-ugc":
        resolved_max_tris = 4000
    else:
        resolved_max_tris = 300000

    asset_name = args.asset_name or spec.get("title") or (
        os.path.splitext(os.path.basename(args.input))[0]
        if args.input
        else args.collection
        or (os.path.splitext(os.path.basename(bpy.data.filepath))[0] if bpy.data.filepath else "SceneAsset")
    )

    raw_tier_arg = str(getattr(args, "detail_tier", "auto") or "auto").strip().lower()
    if raw_tier_arg == "auto":
        spec_tier = str(spec.get("detail_tier") or os.environ.get("VELUM_DETAIL_TIER") or "").strip().lower()
        resolved_detail_tier = spec_tier if spec_tier in ("low", "standard", "high", "ultra", "off") else "standard"
    else:
        resolved_detail_tier = raw_tier_arg
    raw_overrides = spec.get("detail_overrides")
    resolved_detail_overrides = dict(raw_overrides) if isinstance(raw_overrides, dict) and raw_overrides else None

    inc_hidden = bool(getattr(args, "include_hidden", False))
    qa_targets = _select_targets(args.collection, args.objects, include_hidden=True) if inc_hidden else targets
    qa_asset_dir = (
        os.path.dirname(os.path.abspath(args.input))
        if args.input
        else (os.path.dirname(bpy.data.filepath) if bpy.data.filepath else None)
    )
    qa = qa_check.run(
        objects=[o.name for o in qa_targets],
        profile=resolved_profile,
        max_tris=resolved_max_tris,
        detail_tier=resolved_detail_tier,
        detail_overrides=resolved_detail_overrides,
        siblings=bool(getattr(args, "siblings", False)),
        asset_kind=spec_kind or None,
        subcategory=spec_sub,
        include_hidden=inc_hidden,
        asset_dir=qa_asset_dir,
    )
    metrics = _compute_suncity_metrics(targets, resolved_profile, qa)
    qa.update(metrics)
    qa["asset_name"] = asset_name
    qa["profile"] = resolved_profile
    qa["blend_scene_scale"] = round(raw_blend_scale, 4)
    qa["max_tris"] = resolved_max_tris
    qa["high_poly_uncapped"] = is_high_poly
    qa["detail_tier"] = qa.get("detail_tier") or resolved_detail_tier
    qa.setdefault("detail_consistency", {})
    if getattr(args, "siblings", False) and qa.get("sibling_parity") is not None:
        qa.setdefault("siblings", list(qa["sibling_parity"]))

    # ---- FAST HEADLESS QA MODE: all qa_check audits + sibling summary in <15s, ZERO Cycles rendering! ----
    if args.fast:
        siblings: list[dict] = list(qa.get("sibling_parity") or [])
        if not siblings:
            try:
                from vflib import integrity as _vf_int

                if hasattr(_vf_int, "audit_sibling_class_parity"):
                    siblings = list(_vf_int.audit_sibling_class_parity(targets))
            except Exception:
                siblings = []
        if not siblings:
            for ob in targets:
                om = (qa.get("objects") or {}).get(ob.name, {})
                siblings.append({
                    "name": ob.name,
                    "tris": int(om.get("tris", 0)),
                    "islands": int(om.get("islands", 0)),
                    "nm_edges": int(om.get("non_manifold_edges", 0)),
                    "ngons": int(om.get("ngons", 0)),
                    "min_z": om.get("min_z"),
                })
        qa["siblings"] = siblings
        qa["fast_mode"] = True
        qa["renderer"] = "Headless Fast (No Render)"

        print(f"[vforge-qa --fast] Sibling Class Parity ({len(siblings)} objects):", flush=True)
        for s_row in siblings[:40]:
            print(
                f"  - {s_row.get('name', '?'):30s} tris={int(s_row.get('tris', 0)):6d} "
                f"isl={int(s_row.get('islands', 0)):3d} nm={int(s_row.get('nm_edges', 0)):3d} "
                f"ngons={int(s_row.get('ngons', 0)):3d} min_z={s_row.get('min_z')}",
                flush=True,
            )

        qa_path = os.path.join(args.out_dir, "qa_report.json")
        with open(qa_path, "w", encoding="utf-8") as fh:
            json.dump(qa, fh, indent=2)
        man_path = os.path.join(args.out_dir, "render_manifest.json")
        with open(man_path, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "asset_name": asset_name,
                    "fast": True,
                    "ortho_grid": False,
                    "size_m": metrics["size_m"],
                    "tiles": {},
                    "ref_pairs": [],
                    "arch_audit_tiles": [],
                    "ugc_audit_tiles": [],
                    "surface_audit_tiles": [],
                },
                fh,
                indent=2,
            )
        print(
            f"@@QA_DONE@@ {json.dumps({'pass': qa['pass'], 'fast': True, 'tris': qa['total_tris'], 'errors': len(qa.get('errors', [])), 'warnings': len(qa.get('warnings', [])), 'qa_json': qa_path, 'manifest': man_path})}",
            flush=True,
        )
        return qa

    res_x = args.res_x
    res_y = args.res_y
    use_workbench_material = args.renderer == "workbench"

    sc = bpy.context.scene
    saved = {
        "engine": sc.render.engine,
        "rx": sc.render.resolution_x,
        "ry": sc.render.resolution_y,
        "pct": sc.render.resolution_percentage,
        "fp": sc.render.filepath,
        "fmt": sc.render.image_settings.file_format,
        "cm": sc.render.image_settings.color_mode,
        "transp": sc.render.film_transparent,
        "cam": sc.camera,
        "world": sc.world,
        "vt": sc.view_settings.view_transform,
        "mat_override": bpy.context.view_layer.material_override,
        "bg_type": sc.display.shading.background_type,
        "bg_color": tuple(sc.display.shading.background_color),
        "obj_colors": {o: tuple(o.color) for o in targets},
        "hide_render": {o: o.hide_render for o in sc.objects},
    }

    lo, hi = _world_bbox(targets)
    radius = max((hi - lo).length * 0.5, 0.25)
    studio_col = None
    studio_world = None
    backface_mat = None
    temp_obs: list[bpy.types.Object] = []
    tiles: dict[str, dict] = {}
    ref_pairs: list[dict] = []

    try:
        for o in sc.objects:
            o.hide_render = o not in targets

        studio_col, studio_world = _build_studio(lo, hi)
        sc.world = studio_world

        cam_data = bpy.data.cameras.new("QA_RenderCam")
        cam = bpy.data.objects.new("QA_RenderCam", cam_data)
        studio_col.objects.link(cam)
        sc.camera = cam

        sc.render.resolution_x = res_x
        sc.render.resolution_y = res_y
        sc.render.resolution_percentage = 100
        sc.render.image_settings.media_type = "IMAGE"
        sc.render.image_settings.file_format = "PNG"

        if use_workbench_material:
            _set_workbench(sc, "MATERIAL", cavity=True)
            renderer_label = "Workbench"
        else:
            dev = _configure_cycles_gpu(sc, samples=24)
            try:
                sc.view_settings.view_transform = "AgX"
            except TypeError:
                try:
                    sc.view_settings.view_transform = "Standard"
                except TypeError:
                    pass
            renderer_label = f"Cycles {dev}"

        qa["renderer"] = renderer_label

        # 1) 6-view Material sheet + 4th Diagnostic tile (Underbody / Bottom)
        for key, label, proj, direction in MATERIAL_VIEWS:
            d = _oriented_dir(direction, args.forward_axis, is_top=(key == "top"))
            _frame_camera(cam, lo, hi, d, proj, res_x, res_y)
            out_png = os.path.join(args.out_dir, f"tile_{key}.png")
            _render_still(sc, out_png)
            tile_meta = {"path": out_png, "label": label, "projection": proj}
            if proj == "ORTHO":
                tile_meta["ortho_scale_m"] = round(float(cam.data.ortho_scale), 4)
            tiles[key] = tile_meta

        # 1b) Matched Perspective Reference Cameras (`VF_RefCam_*` in scene OR perspective refs in asset_spec.json)
        # Render transparent-alpha (`film_transparent=True`) model silhouettes & compute quantitative `reference_audit`!
        import numpy as np  # local alias for studio background composite
        from vflib import ref_audit as _vf_ref_audit

        brief_data = _load_asset_brief(args)
        brief_ratios, actual_ratios = _extract_brief_and_actual_ratios(brief_data, metrics["size_m"])
        ref_audit_per_ref: list[dict] = []

        target_len_mm = float(spec.get("target_length_m") or 0.0) * 1000.0
        ref_len_mm = target_len_mm if target_len_mm > 1.0 else None

        def _render_ref_alpha_and_metrics(
            cam_obj: bpy.types.Object,
            ref_img_p: str,
            out_rgb_p: str,
            out_alpha_p: str,
            view_tag: str,
            *,
            ref_role: str = "",
            facing_right: bool | None = None,
            loadout_len_mm: float | None = None,
        ) -> dict:
            prev_eng = sc.render.engine
            prev_transp = sc.render.film_transparent
            prev_cm = sc.render.image_settings.color_mode
            prev_cam = sc.camera
            try:
                sc.camera = cam_obj
                if use_workbench_material:
                    _configure_cycles_gpu(sc, samples=12)
                sc.render.film_transparent = True
                sc.render.image_settings.color_mode = "RGBA"
                _render_still(sc, out_alpha_p)
                m_res = _vf_ref_audit.compute_pixel_verification_metrics(
                    ref_img_p,
                    out_alpha_p,
                    brief_ratios=brief_ratios,
                    actual_ratios=actual_ratios,
                    ref_length_mm=loadout_len_mm or ref_len_mm,
                    facing_right=facing_right,
                    ref_role=ref_role,
                )
                m_res["view"] = view_tag
                m_res["ref_path"] = os.path.abspath(ref_img_p)
                bg_c = (255, 255, 255) if m_res.get("segmentation_mode") == "studio_backdrop" else (210, 217, 227)
                _composite_rgba_over_bg(out_alpha_p, out_rgb_p, bg_c)

                # 3D Asset Camera-Space Normal + Linear Z-Depth + Semantic Per-Zone 3D Deltas (v2.7 / v3.0)
                ref_nrm_p = _vf_ref_audit.find_reference_normal_map(ref_img_p)
                ref_dep_p, ref_dep_src = _vf_ref_audit.find_reference_depth_map(ref_img_p, allow_integrated=True)
                if ref_nrm_p is not None and ref_nrm_p.is_file():
                    out_nrm_p = out_alpha_p.replace("_alpha.png", "_normal.png")
                    _vf_ref_audit.render_model_camera_normal_map(sc, cam_obj, out_nrm_p, samples=4, engine="eevee")
                    out_dep_p = out_alpha_p.replace("_alpha.png", "_depth.png")
                    depth_meta: dict = {}
                    try:
                        _vf_ref_audit.render_model_camera_depth_map(
                            sc, cam_obj, out_dep_p, targets=targets, samples=4, engine="eevee", out_meta=depth_meta
                        )
                    except Exception:
                        out_dep_p = ""
                    c_shift = tuple(m_res.get("core_shift_px") or (0, 0))
                    n_aud = _vf_ref_audit.compute_normal_verification_metrics(
                        str(ref_nrm_p),
                        out_nrm_p,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        kind=str(spec.get("kind") or "prop"),
                        facing_right=facing_right,
                        return_arrays=True,
                    )
                    n_arrs = n_aud.pop("_arrays", None) if isinstance(n_aud, dict) else None
                    m_res["normal_audit"] = n_aud
                    m_res["ref_normal_path"] = str(ref_nrm_p.resolve())
                    m_res["model_normal_path"] = os.path.abspath(out_nrm_p)
                    if out_dep_p and os.path.isfile(out_dep_p):
                        m_res["model_depth_path"] = os.path.abspath(out_dep_p)
                    # Depth / relief audit: independent NB3/ONNX depth vs camera Z-depth, OR integrated Poisson height pair
                    if ref_dep_src in ("nanobanana", "local_onnx") and ref_dep_p is not None and ref_dep_p.is_file() and out_dep_p and os.path.isfile(out_dep_p):
                        d_aud = _vf_ref_audit.compute_depth_verification_metrics(
                            str(ref_dep_p),
                            out_dep_p,
                            core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                            depth_source=ref_dep_src,
                            return_arrays=True,
                        )
                        d_ref_sheet, d_mod_sheet, d_src_sheet = str(ref_dep_p), out_dep_p, ref_dep_src
                    else:
                        d_aud = _vf_ref_audit.compute_depth_verification_metrics(
                            str(ref_nrm_p),
                            out_nrm_p,
                            core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                            depth_source="integrated_from_nanobanana_normal",
                            return_arrays=True,
                        )
                        d_ref_sheet, d_mod_sheet, d_src_sheet = str(ref_nrm_p), out_nrm_p, "integrated_from_nanobanana_normal"
                    d_arrs = d_aud.pop("_arrays", None) if isinstance(d_aud, dict) else None
                    m_res["depth_audit"] = d_aud
                    if ref_dep_p is not None and ref_dep_p.is_file():
                        m_res["ref_depth_path"] = str(ref_dep_p.resolve())
                    # Semantic Per-Zone 3D Millimeter & Degree Delta Attribution (enriches Panel 3 badges!)
                    try:
                        out_zone_p = out_alpha_p.replace("_alpha.png", "_zone_id.png")
                        z_res = _vf_ref_audit.render_model_zone_id_map(sc, cam_obj, targets, out_zone_p, engine="eevee")
                        ref_arr_q = _vf_ref_audit._load_image_rgba(ref_img_p)
                        r_mask_q, r_bbox_raw, _ = _vf_ref_audit.segment_ref_foreground(ref_img_p)
                        r_bbox_q = tuple(int(v) for v in r_bbox_raw)
                        mod_arr_q = _vf_ref_audit._load_image_rgba(out_alpha_p)
                        _, m_mask_q = _vf_ref_audit.place_tight_bbox_on_canvas(
                            mod_arr_q, (ref_arr_q.shape[1], ref_arr_q.shape[0]), r_bbox_q
                        )
                        if int(c_shift[0]) != 0 or int(c_shift[1]) != 0:
                            _, m_mask_q = _vf_ref_audit._shift_canvas_and_mask(
                                np.zeros((ref_arr_q.shape[0], ref_arr_q.shape[1], 3), dtype=np.uint8),
                                m_mask_q,
                                int(c_shift[0]),
                                int(c_shift[1]),
                            )
                        sz_deltas = _vf_ref_audit.compute_semantic_zone_3d_deltas(
                            r_mask_q,
                            m_mask_q,
                            ref_bbox=r_bbox_q,
                            core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                            zone_id_rgba=out_zone_p if (z_res and z_res.get("ok")) else None,
                            zone_lookup=(z_res.get("zone_lookup") if isinstance(z_res, dict) else None),
                            normal_arrays=n_arrs,
                            depth_arrays=d_arrs,
                            camera_meta=depth_meta or {"scene_scale": _vf_ref_audit._get_scene_scale_safe(sc)},
                            ref_length_mm=loadout_len_mm or ref_len_mm,
                            kind=str(spec.get("kind") or "prop"),
                            facing_right=facing_right,
                            top_hotspots=(n_aud.get("top_hotspots") if isinstance(n_aud, dict) else None),
                        )
                        m_res["semantic_zone_deltas"] = sz_deltas
                        if z_res and z_res.get("ok"):
                            m_res["model_zone_id_path"] = os.path.abspath(out_zone_p)
                    except Exception:
                        pass
                    if n_aud.get("available"):
                        diff_nrm_p = out_alpha_p.replace("_alpha.png", "_normal_diff.png")
                        _vf_ref_audit._compose_normal_4panel_via_venv_or_local(
                            str(ref_nrm_p),
                            out_nrm_p,
                            n_aud,
                            diff_nrm_p,
                            core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                            title=f"3D ASSET NORMAL & DEPTH AUDIT — {os.path.basename(ref_img_p)} [{view_tag.upper()}]",
                            ref_depth_path=d_ref_sheet,
                            model_depth_rgba_path=d_mod_sheet,
                            depth_metrics=d_aud,
                            depth_source=d_src_sheet,
                        )
                        m_res["normal_diff_path"] = os.path.abspath(diff_nrm_p)
                return m_res
            finally:
                sc.camera = prev_cam
                sc.render.film_transparent = prev_transp
                sc.render.image_settings.color_mode = prev_cm
                if use_workbench_material and prev_eng == "BLENDER_WORKBENCH":
                    _set_workbench(sc, "MATERIAL", cavity=True)

        matched_ref_paths: set[str] = set()
        scene_ref_cams = _discover_ref_cameras()
        for r_idx, rcam in enumerate(scene_ref_cams[:8]):
            out_png = os.path.join(args.out_dir, f"tile_refcam_{r_idx:02d}.png")
            alpha_png = os.path.join(args.out_dir, f"tile_refcam_{r_idx:02d}_alpha.png")
            ref_img = str(rcam.get("vf_ref_image") or "")
            vw = str(rcam.get("vf_ref_view") or rcam.name)
            lens_mm = round(float(rcam.data.lens), 1)
            lbl = f"MATCHED CAM: {vw.upper()} (PERSP {lens_mm:g}mm)"
            if ref_img and os.path.isfile(ref_img):
                m_ref = _render_ref_alpha_and_metrics(rcam, ref_img, out_png, alpha_png, vw)
                ref_audit_per_ref.append(m_ref)
                matched_ref_paths.add(os.path.normcase(os.path.abspath(ref_img)))
                ref_pairs.append({
                    "ref_path": os.path.abspath(ref_img),
                    "ref_label": f"REFERENCE ({os.path.basename(ref_img)}) [{vw.upper()}]",
                    "model_path": out_png,
                    "model_alpha_path": alpha_png,
                    "model_label": f"MODEL — {lbl}",
                    "projection": "PERSP",
                    "lens_mm": lens_mm,
                    "ref_metrics": m_ref,
                })
            else:
                sc.camera = rcam
                _render_still(sc, out_png)
            tiles[f"refcam_{r_idx:02d}"] = {"path": out_png, "label": lbl, "projection": "PERSP", "lens_mm": lens_mm}
        sc.camera = cam

        # Fallback: pair any remaining spec references (perspective cameras or ortho blueprints)
        ortho_key_map = {
            "ortho_front": "front",
            "front": "front",
            "ortho_back": "back",
            "back": "back",
            "ortho_top": "top",
            "top": "top",
            "ortho_side": "side",
            "side": "side",
        }
        persp_fallback_idx = len(scene_ref_cams)
        spec_base_dir = os.path.dirname(os.path.abspath(args.spec or args.input)) if (getattr(args, "spec", "") or args.input) else ""
        for s_ref in (spec.get("references") or [])[:8]:
            raw_rp = str(s_ref.get("path") or s_ref.get("filename") or "")
            rp = raw_rp
            if rp and not os.path.isabs(rp) and spec_base_dir:
                rp = os.path.join(spec_base_dir, rp)
            if (not rp or not os.path.isfile(rp)) and raw_rp and spec_base_dir:
                cand_rp = os.path.join(spec_base_dir, "references", os.path.basename(raw_rp))
                if os.path.isfile(cand_rp):
                    rp = cand_rp
            if not rp or not os.path.isfile(rp):
                continue
            norm_rp = os.path.normcase(os.path.abspath(rp))
            if norm_rp in matched_ref_paths:
                continue
            matched_ref_paths.add(norm_rp)
            vw = str(s_ref.get("view") or "hero").lower()
            proj = str(s_ref.get("projection") or ("ortho_blueprint" if vw in ortho_key_map else "perspective")).lower()
            if proj == "ortho_blueprint":
                tk = ortho_key_map.get(vw, "side")
                tile_info = tiles.get(tk) or tiles.get("side")
                if tile_info:
                    dir_lookup = {d_k: d_v for d_k, _l, _p, d_v in MATERIAL_VIEWS}
                    o_dir = _oriented_dir(dir_lookup.get(tk, (1.0, 0.0, 0.0)), args.forward_axis, is_top=(tk == "top"))
                    _frame_camera(cam, lo, hi, o_dir, "ORTHO", res_x, res_y)
                    alpha_o_png = os.path.join(args.out_dir, f"tile_ortho_{tk}_alpha.png")
                    m_ref = _render_ref_alpha_and_metrics(cam, rp, tile_info["path"], alpha_o_png, vw)
                    ref_audit_per_ref.append(m_ref)
                    ref_pairs.append({
                        "ref_path": os.path.abspath(rp),
                        "ref_label": f"BLUEPRINT ({os.path.basename(rp)}) [{tk.upper()} ORTHO]",
                        "model_path": tile_info["path"],
                        "model_alpha_path": alpha_o_png,
                        "model_label": f"MODEL — {tile_info['label']}",
                        "projection": "ORTHO",
                        "ortho_scale_m": tile_info.get("ortho_scale_m"),
                        "ref_metrics": m_ref,
                    })
            else:
                cam_cfg = dict(s_ref.get("camera") or {})
                ref_role = str(s_ref.get("role") or "")
                loadout_names = s_ref.get("loadout_parts") or []
                part_offsets = s_ref.get("part_offsets") or {}
                saved_hr_ref: dict[Any, bool] = {}
                saved_loc_ref: dict[Any, Any] = {}
                try:
                    ref_targets = targets
                    if loadout_names:
                        lset = set(str(n) for n in loadout_names)
                        all_scene_meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.name in bpy.context.scene.objects]
                        for o in all_scene_meshes:
                            saved_hr_ref[o] = o.hide_render
                            o.hide_render = (o.name not in lset)
                        for oname, delta in part_offsets.items():
                            ob_o = bpy.data.objects.get(str(oname))
                            if ob_o is not None and isinstance(delta, (list, tuple)) and len(delta) == 3:
                                saved_loc_ref[ob_o] = ob_o.location.copy()
                                ob_o.location = ob_o.location + Vector((float(delta[0]), float(delta[1]), float(delta[2])))
                        bpy.context.view_layer.update()
                        ref_targets = [o for o in all_scene_meshes if o.name in lset]
                    r_lo, r_hi = _world_bbox(ref_targets) if ref_targets else (lo, hi)
                    r_span_mm = max(float(r_hi.x - r_lo.x), float(r_hi.y - r_lo.y)) * 1000.0
                    _frame_perspective_spec(cam, r_lo, r_hi, cam_cfg, res_x, res_y)
                    out_png = os.path.join(args.out_dir, f"tile_refcam_{persp_fallback_idx:02d}.png")
                    alpha_png = os.path.join(args.out_dir, f"tile_refcam_{persp_fallback_idx:02d}_alpha.png")
                    az_deg = float(cam_cfg.get("azimuth_deg", 0.0))
                    facing_r = True if (45.0 <= (az_deg % 360.0) <= 135.0) else (False if (225.0 <= (az_deg % 360.0) <= 315.0) else None)
                    m_ref = _render_ref_alpha_and_metrics(
                        cam,
                        rp,
                        out_png,
                        alpha_png,
                        vw,
                        ref_role=ref_role,
                        facing_right=facing_r,
                        loadout_len_mm=r_span_mm if r_span_mm > 1.0 else ref_len_mm,
                    )
                    if loadout_names:
                        m_ref["has_custom_loadout"] = True
                finally:
                    for ob_o, old_loc in saved_loc_ref.items():
                        ob_o.location = old_loc
                    for ob_o, old_hr in saved_hr_ref.items():
                        ob_o.hide_render = old_hr
                    if saved_hr_ref or saved_loc_ref:
                        bpy.context.view_layer.update()
                ref_audit_per_ref.append(m_ref)
                lens_mm = round(float(cam.data.lens), 1)
                lbl = f"MATCHED CAM: {vw.upper()} (PERSP {lens_mm:g}mm)"
                tiles[f"refcam_{persp_fallback_idx:02d}"] = {"path": out_png, "label": lbl, "projection": "PERSP", "lens_mm": lens_mm}
                ref_pairs.append({
                    "ref_path": os.path.abspath(rp),
                    "ref_label": f"REFERENCE ({os.path.basename(rp)}) [{vw.upper()}]",
                    "model_path": out_png,
                    "model_alpha_path": alpha_png,
                    "model_label": f"MODEL — {lbl}",
                    "projection": "PERSP",
                    "lens_mm": lens_mm,
                    "ref_metrics": m_ref,
                })
                persp_fallback_idx += 1

        if ref_audit_per_ref:
            b_errs = [r["brief_ratio_err_pct"] for r in ref_audit_per_ref if r.get("brief_ratio_err_pct") is not None]
            ious = [float(r["silhouette_iou"]) for r in ref_audit_per_ref]
            core_ious = [float(r.get("core_locked_iou", r["silhouette_iou"])) for r in ref_audit_per_ref]
            sec_roles = {"hero_perspective", "alternate_variant", "oblique_detail"}
            canon_refs = [
                r for r in ref_audit_per_ref
                if str(r.get("role") or "") == "canonical_studio"
                or (
                    str(r.get("role") or "") not in sec_roles
                    and str(r.get("segmentation_mode") or "") in ("alpha", "studio_backdrop", "explicit_mask")
                )
            ]
            qa["reference_audit"] = {
                "count": len(ref_audit_per_ref),
                "canonical_count": len(canon_refs),
                "variant_ref_count": len(ref_audit_per_ref) - len(canon_refs),
                "min_iou": round(min(ious), 4),
                "mean_iou": round(float(np.mean(ious)), 4),
                "median_iou": round(float(np.median(ious)), 4),
                "max_iou": round(max(ious), 4),
                "min_core_locked_iou": round(min(core_ious), 4),
                "best_core_locked_iou": round(max(core_ious), 4),
                "canonical_min_iou": round(min(float(r["silhouette_iou"]) for r in canon_refs), 4) if canon_refs else None,
                "canonical_median_core_iou": round(float(np.median([float(r.get("core_locked_iou", r["silhouette_iou"])) for r in canon_refs])), 4) if canon_refs else None,
                "canonical_max_slice_10_err_pct": round(max(float(r["slice_10_width_err_pct"]) for r in canon_refs), 3) if canon_refs else None,
                "max_aspect_err_pct": round(max(float(r["aspect_ratio_err_pct"]) for r in ref_audit_per_ref), 3),
                "max_slice_10_err_pct": round(max(float(r["slice_10_width_err_pct"]) for r in ref_audit_per_ref), 3),
                "max_plumb_err_pct": round(max(float(r["plumb_line_overhang_err_pct"]) for r in ref_audit_per_ref), 3),
                "brief_ratio_err_pct": round(max(float(v) for v in b_errs), 3) if b_errs else None,
                "per_ref": ref_audit_per_ref,
            }

            # Aggregate 3D Asset Normal & Depth Surface Audit (role-separated canonical vs secondary) & compose `contact_sheet_normal_audit.png`
            nrm_entries = [
                r for r in ref_audit_per_ref
                if isinstance(r.get("normal_audit"), dict) and r["normal_audit"].get("available")
            ]
            if nrm_entries:
                nrm_sheet_p = os.path.join(args.out_dir, "contact_sheet_normal_audit.png")
                diff_imgs = [r["normal_diff_path"] for r in nrm_entries if r.get("normal_diff_path") and os.path.isfile(r["normal_diff_path"])]
                if len(diff_imgs) == 1:
                    import shutil as _sh_n
                    _sh_n.copy2(diff_imgs[0], nrm_sheet_p)
                elif len(diff_imgs) > 1:
                    arrs_s = [_vf_ref_audit._load_image_rgba(p)[..., :3] for p in diff_imgs]
                    max_w_s = max(a.shape[1] for a in arrs_s)
                    tot_h_s = sum(a.shape[0] for a in arrs_s) + 10 * (len(arrs_s) - 1)
                    stacked = np.full((tot_h_s, max_w_s, 3), (14, 19, 30), dtype=np.uint8)
                    cy_s = 0
                    for a in arrs_s:
                        stacked[cy_s : cy_s + a.shape[0], : a.shape[1]] = a
                        cy_s += a.shape[0] + 10
                    _vf_ref_audit._save_png_rgba(stacked, nrm_sheet_p)

                def _agg_nrm_subset(sub: list[dict]) -> dict:
                    if not sub:
                        return {"count": 0}
                    s_errs = [float(r["normal_audit"]["normal_mean_angular_err_deg"]) for r in sub]
                    s_meds = [float(r["normal_audit"].get("normal_median_angular_err_deg", r["normal_audit"]["normal_mean_angular_err_deg"])) for r in sub]
                    s_coss = [float(r["normal_audit"]["normal_cosine_sim"]) for r in sub]
                    s_crats = [float(r["normal_audit"]["curved_coverage_ratio"]) for r in sub]
                    s_mt_mean = [float(r["normal_audit"]["macro_tol_mean_deg"]) for r in sub if r["normal_audit"].get("macro_tol_mean_deg") is not None]
                    s_mt_med = [float(r["normal_audit"]["macro_tol_med_deg"]) for r in sub if r["normal_audit"].get("macro_tol_med_deg") is not None]
                    s_mt_p90 = [float(r["normal_audit"]["macro_tol_p90_deg"]) for r in sub if r["normal_audit"].get("macro_tol_p90_deg") is not None]
                    s_mt_cos = [float(r["normal_audit"]["macro_tol_cos"]) for r in sub if r["normal_audit"].get("macro_tol_cos") is not None]
                    s_mt_gt45 = [float(r["normal_audit"]["macro_tol_severe_gt45_pct"]) for r in sub if r["normal_audit"].get("macro_tol_severe_gt45_pct") is not None]
                    s_blob = [float(r["normal_audit"]["max_severe_cluster_pct"]) for r in sub if r["normal_audit"].get("max_severe_cluster_pct") is not None]
                    s_wt_gt45 = [float(r["normal_audit"]["worst_tile_macro_tol_gt45_pct"]) for r in sub if r["normal_audit"].get("worst_tile_macro_tol_gt45_pct") is not None]
                    s_wt_mean = [float(r["normal_audit"]["worst_tile_macro_tol_mean_deg"]) for r in sub if r["normal_audit"].get("worst_tile_macro_tol_mean_deg") is not None]
                    s_pflip = [float(r["normal_audit"]["pitch_sign_flip_pct"]) for r in sub if r["normal_audit"].get("pitch_sign_flip_pct") is not None]
                    s_cf1 = [
                        float(r["normal_audit"]["interior_crease_f1"])
                        for r in sub
                        if r["normal_audit"].get("interior_crease_applicable") and r["normal_audit"].get("interior_crease_f1") is not None
                    ]
                    d_sub = [r["depth_audit"] for r in sub if isinstance(r.get("depth_audit"), dict) and r["depth_audit"].get("available")]
                    d_indep = [d for d in d_sub if bool(d.get("is_independent_depth"))]
                    d_eff = d_indep if d_indep else d_sub
                    d_corrs = [float(d["depth_detrended_corr"]) for d in d_eff if d.get("depth_detrended_corr") is not None]
                    d_p90s = [float(d["depth_detrended_p90_err"]) for d in d_eff if d.get("depth_detrended_p90_err") is not None]
                    d_scales = [float(d["depth_protrusion_scale_ratio"]) for d in d_eff if d.get("depth_protrusion_scale_ratio") is not None]
                    return {
                        "count": len(sub),
                        "mean_angular_err_deg": round(float(np.mean(s_errs)), 2),
                        "median_angular_err_deg": round(float(np.mean(s_meds)), 2),
                        "max_angular_err_deg": round(max(s_errs), 2),
                        "mean_cosine_sim": round(float(np.mean(s_coss)), 4),
                        "min_curved_coverage_ratio": round(min(s_crats), 3),
                        "macro_tol_mean_deg": round(float(np.mean(s_mt_mean)), 2) if s_mt_mean else None,
                        "macro_tol_med_deg": round(float(np.mean(s_mt_med)), 2) if s_mt_med else None,
                        "macro_tol_p90_deg": round(max(s_mt_p90), 2) if s_mt_p90 else None,
                        "macro_tol_cos": round(float(np.mean(s_mt_cos)), 4) if s_mt_cos else None,
                        "macro_tol_severe_gt45_pct": round(max(s_mt_gt45), 2) if s_mt_gt45 else None,
                        "max_severe_cluster_pct": round(max(s_blob), 2) if s_blob else None,
                        "worst_tile_macro_tol_gt45_pct": round(max(s_wt_gt45), 1) if s_wt_gt45 else None,
                        "worst_tile_macro_tol_mean_deg": round(max(s_wt_mean), 2) if s_wt_mean else None,
                        "pitch_sign_flip_pct": round(max(s_pflip), 2) if s_pflip else None,
                        "interior_crease_f1": round(min(s_cf1), 3) if s_cf1 else None,
                        "depth_is_independent": bool(d_indep),
                        "depth_detrended_corr": round(min(d_corrs), 4) if d_corrs else None,
                        "depth_detrended_p90_err": round(max(d_p90s), 4) if d_p90s else None,
                        "depth_protrusion_scale_ratio": round(float(np.mean(d_scales)), 3) if d_scales else None,
                        "any_flat_box_defect": any(bool(r["normal_audit"].get("flat_box_defect")) for r in sub),
                        "any_localized_3d_defect": any(bool(r["normal_audit"].get("localized_3d_defect")) for r in sub),
                        "pass_all_3d_form": all(bool(r["normal_audit"].get("pass_3d_form")) for r in sub),
                    }

                canon_nrm_entries = [r for r in nrm_entries if r in canon_refs]
                sec_nrm_entries = [r for r in nrm_entries if r not in canon_refs]
                all_agg = _agg_nrm_subset(nrm_entries)
                canon_agg = _agg_nrm_subset(canon_nrm_entries)
                sec_agg = _agg_nrm_subset(sec_nrm_entries)

                # Prefer canonical stats at top-level when canonical studio refs exist so secondary outdoor/variant refs never false-trigger!
                eff_agg = canon_agg if canon_nrm_entries else all_agg
                all_hints: list[str] = []
                for r in (canon_nrm_entries or nrm_entries):
                    all_hints.extend(list(r["normal_audit"].get("mismatch_hints") or []))
                nsa_blk = dict(eff_agg)
                nsa_blk["count"] = len(nrm_entries)
                nsa_blk["canonical_count"] = len(canon_nrm_entries)
                nsa_blk["secondary_count"] = len(sec_nrm_entries)
                nsa_blk["canonical"] = canon_agg
                nsa_blk["secondary"] = sec_agg
                nsa_blk["all_refs"] = all_agg
                nsa_blk["normal_audit_sheet"] = os.path.abspath(nrm_sheet_p) if os.path.isfile(nrm_sheet_p) else None
                nsa_blk["mismatch_hints"] = all_hints[:12]
                qa["reference_audit"]["normal_surface_audit"] = nsa_blk

                # Non-deadlocking QA warning on canonical 3D normal/depth form failures (skipped on outdoor arch buildings!)
                has_ortho_spec = any(
                    isinstance(sr, dict)
                    and (str(sr.get("projection") or "").lower() == "ortho_blueprint" or str(sr.get("view") or "").startswith("ortho_"))
                    for sr in (spec.get("references") or [])
                )
                is_monument_spec = (spec_sub == "civic_monument") or any(k in asset_name.lower() for k in ("monument", "cairn", "statue"))
                is_outdoor_arch_qa = (spec_kind in ("building", "arch") and not is_monument_spec and not has_ortho_spec) or all(
                    str(r.get("segmentation_mode") or "") == "outdoor_perspective" for r in ref_audit_per_ref
                )
                if not is_outdoor_arch_qa and canon_nrm_entries and (
                    canon_agg.get("any_flat_box_defect") or not canon_agg.get("pass_all_3d_form", True)
                ):
                    top_h_txt = "; ".join(all_hints[:2]) if all_hints else "inspect qa_contact_normal_audit.png"
                    warn_msg = (
                        f"normal-3d-form-audit: canonical 3D normal/depth form FAIL "
                        f"(macro_tol_mean={canon_agg.get('macro_tol_mean_deg')}deg, "
                        f"max_blob={canon_agg.get('max_severe_cluster_pct')}%, "
                        f"worst_tile={canon_agg.get('worst_tile_macro_tol_gt45_pct')}%, "
                        f"crease_F1={canon_agg.get('interior_crease_f1')}, "
                        f"depth_corr={canon_agg.get('depth_detrended_corr')}) — {top_h_txt}"
                    )
                    if warn_msg not in qa["warnings"]:
                        qa["warnings"].append(warn_msg)

        # Underbody / Bottom in same material look
        bottom_dir = _oriented_dir((0.35, -0.35, -0.92), args.forward_axis)
        _frame_camera(cam, lo, hi, bottom_dir, "PERSP", res_x, res_y)
        bottom_png = os.path.join(args.out_dir, "tile_diag_bottom.png")
        _render_still(sc, bottom_png)
        tiles["diag_bottom"] = {"path": bottom_png, "label": "UNDERBODY / BOTTOM", "projection": "PERSP"}

        # 1c) Mandatory All-Sides, Back-Side & Architectural Macro Audit Tiles (`contact_sheet_arch_audit.png`),
        # OR Roblox UGC (`contact_sheet_ugc_audit.png`) + Non-Arch Top/Bottom/Rear Surface Audit (`contact_sheet_surface_audit.png`)
        arch_audit_tiles: list[dict] = []
        arch_audit_sheet_path = ""
        ugc_audit_tiles: list[dict] = []
        ugc_audit_sheet_path = ""
        surface_audit_tiles: list[dict] = []
        surface_audit_sheet_path = ""

        is_ugc_asset = (resolved_profile == "roblox-ugc") or (str(spec.get("kind") or "").lower() == "ugc")
        ugc_type = str(spec.get("ugc_type") or spec.get("subcategory") or "hat").lower()

        if _is_architectural_scene(targets, lo, hi) and not is_ugc_asset:
            arch_audit_tiles = _render_arch_audit_tiles(
                sc=sc,
                cam=cam,
                studio_col=studio_col,
                targets=targets,
                lo=lo,
                hi=hi,
                out_dir=args.out_dir,
                forward_axis=args.forward_axis,
                fast=False,
            )
            if arch_audit_tiles:
                arch_audit_sheet_path = os.path.abspath(os.path.join(args.out_dir, "contact_sheet_arch_audit.png"))
                qa["arch_audit_sheet"] = arch_audit_sheet_path
        else:
            ugc_audit_tiles, surface_audit_tiles = _render_ugc_and_surface_tiles(
                sc=sc,
                cam=cam,
                studio_col=studio_col,
                targets=targets,
                lo=lo,
                hi=hi,
                out_dir=args.out_dir,
                forward_axis=args.forward_axis,
                tiles=tiles,
                is_ugc=is_ugc_asset,
                ugc_type=ugc_type,
                res_x=res_x,
                res_y=res_y,
            )
            if ugc_audit_tiles:
                ugc_audit_sheet_path = os.path.abspath(os.path.join(args.out_dir, "contact_sheet_ugc_audit.png"))
                qa["ugc_audit_sheet"] = ugc_audit_sheet_path
            if surface_audit_tiles:
                surface_audit_sheet_path = os.path.abspath(os.path.join(args.out_dir, "contact_sheet_surface_audit.png"))
                qa["surface_audit_sheet"] = surface_audit_sheet_path

        # 2) Diagnostic 1: Wireframe (Hero 3/4)
        hero_dir = _oriented_dir((0.85, -1.0, 0.45), args.forward_axis)
        _frame_camera(cam, lo, hi, hero_dir, "PERSP", res_x, res_y)
        _set_workbench(sc, "OBJECT", cavity=True)
        wire_t = max(radius * 0.0035, 0.0005)
        for ob in targets:
            ob.color = (0.82, 0.84, 0.87, 1.0)
            w = ob.copy()
            w.data = ob.data
            w.color = (0.04, 0.05, 0.07, 1.0)
            wf = w.modifiers.new("QA_Wire", "WIREFRAME")
            wf.thickness = wire_t
            wf.use_even_offset = False
            wf.use_relative_offset = False
            wf.use_replace = True
            studio_col.objects.link(w)
            w.hide_render = False
            temp_obs.append(w)

        wire_png = os.path.join(args.out_dir, "tile_diag_wire.png")
        _render_still(sc, wire_png)
        tiles["diag_wire"] = {"path": wire_png, "label": "WIREFRAME (HERO 3/4)", "projection": "PERSP"}
        if is_ugc_asset:
            ugc_audit_tiles.append({
                "section": "isolated",
                "key": "ugc_wireframe",
                "label": "WIREFRAME (HERO 3/4)",
                "path": wire_png,
                "projection": "PERSP",
            })

        for w in temp_obs:
            bpy.data.objects.remove(w, do_unlink=True)
        temp_obs.clear()

        # 2b) Mandatory Light-Gray Clay + Wireframe Close-Up Topology Macro Sheet (`contact_sheet_topology.png`)
        # Dark anodized/black materials hide warped normals & Delaunay spiderwebs — clay + wireframe exposes every flaw!
        topology_audit_tiles: list[dict] = []
        topology_audit_sheet_path = ""
        try:
            _set_workbench(sc, "OBJECT", cavity=True)
            for ob in targets:
                ob.color = (0.80, 0.82, 0.86, 1.0)
            clay_hero_png = os.path.join(args.out_dir, "tile_topo_clay_hero.png")
            _frame_camera(cam, lo, hi, hero_dir, "PERSP", res_x, res_y)
            _render_still(sc, clay_hero_png)
            topology_audit_tiles.append({"label": "HERO 3/4 — LIGHT-GRAY CLAY (SHADING CHECK)", "path": clay_hero_png, "projection": "PERSP"})
            topology_audit_tiles.append({"label": "HERO 3/4 — WIREFRAME ON CLAY", "path": wire_png, "projection": "PERSP"})

            # Select up to 6 most geometrically critical sub-parts via category buckets so wireframe+clay
            # macros ALWAYS capture: (1) receiver/upper/chassis, (2) handguard/slots, (3) ergonomic grip/stock,
            # (4) stock adapter/boss junction, (5) lower/trigger/safety/controls, plus top high-poly hero parts.
            topo_pool = [
                o for o in targets
                if o.type == "MESH" and o.data and len(o.data.polygons) >= 40
                and str(o.get("sc_role") or "").lower() != "glass"
            ]

            def _topo_priority(o):
                nm = o.name.lower()
                is_hero_crit = any(
                    k in nm for k in (
                        "upper", "receiver", "chassis", "handguard", "grip", "foregrip",
                        "stock", "adapter", "lower", "trigger", "safety", "selector",
                        "controls", "charging", "optic", "butt", "mag", "suppressor",
                    )
                )
                return (1 if is_hero_crit else 0, len(o.data.polygons) if o.data else 0)

            _TOPO_BUCKETS = (
                ("upper", "receiver", "chassis", "hull", "body", "facade"),
                ("handguard", "shroud", "fender", "hood"),
                ("pistolgrip", "grip", "foregrip", "stock", "butt", "seat", "chair"),
                ("adapter", "buffer", "collar", "boss", "mount", "flange", "hub"),
                ("lower", "trigger", "safety", "selector", "controls", "boltcatch"),
            )
            topo_picks: list[bpy.types.Object] = []
            picked_names: set[str] = set()
            for bucket_keys in _TOPO_BUCKETS:
                cands = [
                    o for o in topo_pool
                    if o.name not in picked_names
                    and any(bk in o.name.lower() for bk in bucket_keys)
                ]
                if cands:
                    # Prefer specific primary bucket matches (e.g. upper over lower in bucket 1, grip over butt in bucket 3)
                    cands.sort(
                        key=lambda o: (
                            next((len(bucket_keys) - bi for bi, bk in enumerate(bucket_keys) if bk in o.name.lower()), 0),
                            len(o.data.polygons),
                        ),
                        reverse=True,
                    )
                    topo_picks.append(cands[0])
                    picked_names.add(cands[0].name)
            for o in sorted(topo_pool, key=_topo_priority, reverse=True):
                if len(topo_picks) >= 6:
                    break
                if o.name not in picked_names:
                    topo_picks.append(o)
                    picked_names.add(o.name)
            topo_picks = topo_picks[:6]
            macro_dir = _oriented_dir((0.68, -0.78, 0.36), args.forward_axis)
            for ti_idx, pob in enumerate(topo_picks):
                plo, phi = _world_bbox([pob])
                psize = phi - plo
                prad = max(psize.length * 0.5, 0.01)
                _frame_camera(cam, plo, phi, macro_dir, "PERSP", res_x, res_y)
                # Close-up Clay tile (isolated part visible so nothing occludes it!)
                prev_hr = {o: o.hide_render for o in targets}
                for o in targets:
                    o.hide_render = (o != pob)
                c_png = os.path.join(args.out_dir, f"tile_topo_clay_{ti_idx:02d}.png")
                _render_still(sc, c_png)
                # Close-up Wireframe-on-Clay tile
                pw = pob.copy()
                pw.data = pob.data
                pw.color = (0.05, 0.06, 0.08, 1.0)
                pwf = pw.modifiers.new("QA_TopoWire", "WIREFRAME")
                pwf.thickness = max(prad * 0.0042, 0.00018)
                pwf.use_even_offset = False
                pwf.use_relative_offset = False
                pwf.use_replace = True
                studio_col.objects.link(pw)
                pw.hide_render = False
                w_png = os.path.join(args.out_dir, f"tile_topo_wire_{ti_idx:02d}.png")
                _render_still(sc, w_png)
                bpy.data.objects.remove(pw, do_unlink=True)
                for o, hval in prev_hr.items():
                    o.hide_render = hval
                nq = sum(1 for p in pob.data.polygons if len(p.vertices) == 4)
                nf = max(1, len(pob.data.polygons))
                q_str = f"{100.0 * nq / nf:.0f}%Q"
                topology_audit_tiles.append({"label": f"CLAY MACRO: {pob.name} ({nf}f, {q_str})", "path": c_png, "projection": "PERSP"})
                topology_audit_tiles.append({"label": f"WIRE MACRO: {pob.name} ({nf}f, {q_str})", "path": w_png, "projection": "PERSP"})

            # 2c) Assembled Light-Gray Clay Mating-Seam Junction Macros (ALL parts visible together!)
            # Isolated part renders hide flush-step jumps, broken continuous rails, and grip/stock/jamb seams;
            # zooming onto assembled junctions in solid light-gray clay catches viewport defects on Iteration 1!
            seam_pairs: list[tuple[int, bpy.types.Object, bpy.types.Object, Vector, float]] = []
            mesh_targets = [
                o for o in targets
                if o.type == "MESH" and o.data and len(o.data.polygons) >= 20
                and str(o.get("sc_role") or "").lower() not in ("glass", "neon")
            ]
            bboxes_t = {o.name: _world_bbox([o]) for o in mesh_targets}
            for idx_a in range(len(mesh_targets)):
                oa = mesh_targets[idx_a]
                loa, hia = bboxes_t[oa.name]
                for idx_b in range(idx_a + 1, len(mesh_targets)):
                    ob_ = mesh_targets[idx_b]
                    lob, hib = bboxes_t[ob_.name]
                    # Require touching or near-touching AABBs (<= 6 mm gap)
                    gap_x = max(0.0, loa.x - hib.x, lob.x - hia.x)
                    gap_y = max(0.0, loa.y - hib.y, lob.y - hia.y)
                    gap_z = max(0.0, loa.z - hib.z, lob.z - hia.z)
                    if max(gap_x, gap_y, gap_z) > 0.006:
                        continue
                    # Compute 3D junction centroid from overlapping/adjacent bbox zone
                    jx = 0.5 * (max(loa.x, lob.x) + min(hia.x, hib.x)) if gap_x == 0.0 else 0.5 * (min(hia.x, hib.x) + max(loa.x, lob.x))
                    jy = 0.5 * (max(loa.y, lob.y) + min(hia.y, hib.y)) if gap_y == 0.0 else 0.5 * (min(hia.y, hib.y) + max(loa.y, lob.y))
                    jz = 0.5 * (max(loa.z, lob.z) + min(hia.z, hib.z)) if gap_z == 0.0 else 0.5 * (min(hia.z, hib.z) + max(loa.z, lob.z))
                    j_ctr = Vector((jx, jy, jz))
                    same_grp = bool(
                        str(oa.get("vf_continuous_seam_group") or "").strip()
                        and str(oa.get("vf_continuous_seam_group") or "").strip() == str(ob_.get("vf_continuous_seam_group") or "").strip()
                    )
                    nm_pair = (oa.name + " " + ob_.name).lower()
                    prio = 100 if same_grp else 0
                    if any(k in nm_pair for k in ("upper", "handguard")) and ("upper" in nm_pair and "handguard" in nm_pair):
                        prio += 80
                    if ("lower" in nm_pair or "receiver" in nm_pair) and any(k in nm_pair for k in ("grip", "stock", "adapter", "buffer", "trigger", "safety", "selector", "controls")):
                        prio += 65
                    if "adapter" in nm_pair and any(k in nm_pair for k in ("buffer", "stock", "upper", "lower", "receiver")):
                        prio += 60
                    if any(k in nm_pair for k in ("door", "window", "frame", "fender", "hood")):
                        prio += 40
                    if prio <= 0:
                        continue
                    j_span = max(0.032, min(0.14, 0.22 * min((hia - loa).length, (hib - lob).length)))
                    seam_pairs.append((prio, oa, ob_, j_ctr, j_span))

            seam_pairs.sort(key=lambda it: it[0], reverse=True)
            chosen_seams: list[tuple[bpy.types.Object, bpy.types.Object, Vector, float]] = []
            for _pr, oa, ob_, j_ctr, j_span in seam_pairs:
                # Avoid duplicate cameras on the exact same seam location
                if any((j_ctr - prev[2]).length < 0.045 for prev in chosen_seams):
                    continue
                chosen_seams.append((oa, ob_, j_ctr, j_span))
                if len(chosen_seams) >= 4:
                    break

            seam_dir = _oriented_dir((-0.78, -0.58, 0.34), args.forward_axis)
            underside_seam_dir = _oriented_dir((-0.74, -0.56, -0.38), args.forward_axis)
            ortho_side_dir = _oriented_dir((-1.0, 0.0, 0.0), args.forward_axis)
            for si_idx, (oa, ob_, j_ctr, j_span) in enumerate(chosen_seams):
                j_lo = j_ctr - Vector((j_span, j_span, j_span * 0.75))
                j_hi = j_ctr + Vector((j_span, j_span, j_span * 0.75))
                _frame_camera(cam, j_lo, j_hi, seam_dir, "PERSP", res_x, res_y)
                s_png = os.path.join(args.out_dir, f"tile_topo_seam_{si_idx:02d}.png")
                _render_still(sc, s_png)
                topology_audit_tiles.append({
                    "label": f"SEAM CLAY MACRO: {oa.name} <-> {ob_.name}",
                    "path": s_png,
                    "projection": "PERSP",
                })
                # For the primary continuous/mating seam, ALSO render BOTH:
                #   1. A dead-on Orthographic Backlit Side Macro against pure black (catches >=0.2 mm slits/T-holes), AND
                #   2. An Underside 3/4 Seam Clay Macro (catches lower-bevel/skirt contour mismatches hidden from above!)
                if si_idx == 0:
                    o_lo = j_ctr - Vector((j_span * 0.65, j_span * 0.65, j_span * 0.75))
                    o_hi = j_ctr + Vector((j_span * 0.65, j_span * 0.65, j_span * 0.75))
                    _frame_camera(cam, o_lo, o_hi, ortho_side_dir, "ORTHO", res_x, res_y)
                    so_png = os.path.join(args.out_dir, f"tile_topo_seam_ortho_{si_idx:02d}.png")
                    _render_still(sc, so_png)
                    topology_audit_tiles.append({
                        "label": f"ORTHO BACKLIT SEAM AUDIT: {oa.name} <-> {ob_.name}",
                        "path": so_png,
                        "projection": "ORTHO",
                    })
                    u_ctr = j_ctr - Vector((0.0, 0.0, j_span * 0.22))
                    u_lo = u_ctr - Vector((j_span * 0.85, j_span * 0.85, j_span * 0.65))
                    u_hi = u_ctr + Vector((j_span * 0.85, j_span * 0.85, j_span * 0.65))
                    _frame_camera(cam, u_lo, u_hi, underside_seam_dir, "PERSP", res_x, res_y)
                    su_png = os.path.join(args.out_dir, f"tile_topo_seam_under_{si_idx:02d}.png")
                    _render_still(sc, su_png)
                    topology_audit_tiles.append({
                        "label": f"UNDERSIDE SEAM CLAY MACRO: {oa.name} <-> {ob_.name}",
                        "path": su_png,
                        "projection": "PERSP",
                    })

            # 2d) Dedicated Assembled Lower-Receiver + Trigger + Trigger-Guard + Safety/Controls Macro
            #     Renders BOTH Light-Gray Clay AND Wireframe-on-Clay with ALL surrounding parts visible together!
            lower_obs_t = [o for o in mesh_targets if "lower" in o.name.lower() and "receiver" in o.name.lower()]
            if not lower_obs_t:
                lower_obs_t = [o for o in mesh_targets if "lower" in o.name.lower()]
            ctrl_obs_t = [
                o for o in mesh_targets
                if bool(o.get("vf_weapon_control"))
                or any(k in o.name.lower() for k in ("trigger", "safety", "selector", "controls", "boltcatch", "magrelease", "pistolgrip", "grip"))
            ]
            if lower_obs_t and ctrl_obs_t:
                l_lo, l_hi = _world_bbox(lower_obs_t)
                c_lo, c_hi = _world_bbox(ctrl_obs_t)
                # Focus tightly around the lower-receiver trigger-guard / controls / grip-tang junction
                f_lo = Vector((
                    min(l_lo.x, c_lo.x) - 0.015,
                    max(l_lo.y - 0.010, min(l_lo.y, c_lo.y) - 0.010),
                    min(l_lo.z, c_lo.z) - 0.012,
                ))
                f_hi = Vector((
                    max(l_hi.x, c_hi.x) + 0.015,
                    min(l_hi.y + 0.010, max(l_hi.y, c_hi.y) + 0.010),
                    l_hi.z + 0.015,
                ))
                ctrl_dir = _oriented_dir((0.84, -0.46, -0.18), args.forward_axis)
                _frame_camera(cam, f_lo, f_hi, ctrl_dir, "PERSP", res_x, res_y)
                lc_png = os.path.join(args.out_dir, "tile_topo_lower_controls_clay.png")
                _render_still(sc, lc_png)
                topology_audit_tiles.append({
                    "label": "SEAM CLAY MACRO: Lower + Trigger/Guard + Controls Assembly",
                    "path": lc_png,
                    "projection": "PERSP",
                })
                # Assembled wireframe-on-clay overlay for lower + controls + grip
                ctrl_wire_obs = []
                asm_focus = list(dict.fromkeys(lower_obs_t + ctrl_obs_t))
                f_rad = max((f_hi - f_lo).length * 0.5, 0.02)
                for wob in asm_focus:
                    ww = wob.copy()
                    ww.data = wob.data
                    ww.color = (0.05, 0.06, 0.08, 1.0)
                    wwf = ww.modifiers.new("QA_LowerCtrlWire", "WIREFRAME")
                    wwf.thickness = max(f_rad * 0.0038, 0.00018)
                    wwf.use_even_offset = False
                    wwf.use_relative_offset = False
                    wwf.use_replace = True
                    studio_col.objects.link(ww)
                    ww.hide_render = False
                    ctrl_wire_obs.append(ww)
                lw_png = os.path.join(args.out_dir, "tile_topo_lower_controls_wire.png")
                _render_still(sc, lw_png)
                for ww in ctrl_wire_obs:
                    bpy.data.objects.remove(ww, do_unlink=True)
                topology_audit_tiles.append({
                    "label": "WIRE MACRO: Lower + Trigger/Guard + Controls Assembly",
                    "path": lw_png,
                    "projection": "PERSP",
                })

            # 2e) Single-Mesh Hybrid Sub-Part & Rim-Junction Close-Up Macros (for unified UGC / prop Handles!)
            #     Zooms straight onto small fastened hardware (buttons/keepers/emblems) AND the bottom rim/brim
            #     junction in solid Light-Gray Clay + Wireframe so floating hardware or ugly brim corners are
            #     IMMEDIATELY visible on Iteration 1!
            if len(mesh_targets) == 1:
                from vflib import integrity as _vf_int_h
                ob_u = mesh_targets[0]
                bm_u = _vf_int_h._world_bmesh(ob_u, evaluated=False)
                try:
                    _vi_u, isls_u = _vf_int_h._connected_islands_data(bm_u)
                finally:
                    bm_u.free()
                if len(isls_u) >= 2:
                    _ctr_h = (lo + hi) * 0.5
                    # Sort sub-islands by bounding-box diagonal (smallest hardware first, de-duping X mirrors)
                    prim_u = max(range(len(isls_u)), key=lambda idx: len(isls_u[idx]["faces"]))
                    picked_isls: list[tuple[str, dict, Vector]] = []
                    seen_sym: list[tuple[float, float]] = []
                    for idx_i, it_i in sorted(
                        [(k, v) for k, v in enumerate(isls_u) if k != prim_u],
                        key=lambda kv: (kv[1]["dims"].length, kv[0]),
                    ):
                        c_i = it_i["center"]
                        # Prefer +X side for left/right mirror pairs so we show distinct part types
                        if c_i.x < -0.015:
                            continue
                        if any(abs(abs(c_i.x) - sx) < 0.02 and abs(c_i.y - sy) < 0.02 for sx, sy in seen_sym):
                            continue
                        seen_sym.append((abs(c_i.x), c_i.y))
                        # Tangent grazing camera angle perpendicular to radial vector exposes floating gaps immediately!
                        rad_xy = Vector((c_i.x - _ctr_h.x, c_i.y - _ctr_h.y, 0.0))
                        if rad_xy.length > 0.015:
                            rad_u = rad_xy.normalized()
                            tan_u = Vector((-rad_u.y, rad_u.x, 0.0)).normalized()
                            v_dir = (tan_u * 0.85 + rad_u * 0.45 + Vector((0.0, 0.0, 0.18))).normalized()
                        else:
                            v_dir = _oriented_dir((0.88, 0.35, 0.12), args.forward_axis)
                        picked_isls.append((f"ISLAND {idx_i} SEAM", it_i, v_dir))
                        if len(picked_isls) >= 3:
                            break

                    # Wireframe overlay copy for the whole handle so seam topology reads crystal-clearly
                    hw_u = ob_u.copy()
                    hw_u.data = ob_u.data
                    hw_u.color = (0.05, 0.06, 0.08, 1.0)
                    hw_mod = hw_u.modifiers.new("QA_HybridSeamWire", "WIREFRAME")
                    hw_mod.use_even_offset = False
                    hw_mod.use_relative_offset = False
                    hw_mod.use_replace = True
                    studio_col.objects.link(hw_u)
                    hw_u.hide_render = True
                    try:
                        for mi_idx, (m_lbl, m_isl, m_dir) in enumerate(picked_isls):
                            m_pad = max(m_isl["dims"].length * 0.65, 0.018)
                            m_lo = m_isl["center"] - Vector((m_pad, m_pad, m_pad))
                            m_hi = m_isl["center"] + Vector((m_pad, m_pad, m_pad))
                            _frame_camera(cam, m_lo, m_hi, m_dir, "PERSP", res_x, res_y)
                            cam.data.clip_start = 0.001
                            mc_png = os.path.join(args.out_dir, f"tile_topo_hybrid_clay_{mi_idx:02d}.png")
                            _render_still(sc, mc_png)
                            hw_mod.thickness = max(m_pad * 0.006, 0.00018)
                            hw_u.hide_render = False
                            mw_png = os.path.join(args.out_dir, f"tile_topo_hybrid_wire_{mi_idx:02d}.png")
                            _render_still(sc, mw_png)
                            hw_u.hide_render = True
                            topology_audit_tiles.append({"label": f"HYBRID CLAY: {m_lbl}", "path": mc_png, "projection": "PERSP"})
                            topology_audit_tiles.append({"label": f"HYBRID WIRE: {m_lbl}", "path": mw_png, "projection": "PERSP"})

                        # Also render an underside bottom-rim wireframe macro (exposes visor/brim rim connection!)
                        u_span = max((hi - lo).length * 0.34, 0.06)
                        u_tgt = Vector((_ctr_h.x + (hi.x - lo.x) * 0.14, hi.y - (hi.y - lo.y) * 0.32, lo.z + (hi.z - lo.z) * 0.18))
                        u_lo = u_tgt - Vector((u_span, u_span, u_span * 0.6))
                        u_hi = u_tgt + Vector((u_span, u_span, u_span * 0.6))
                        _frame_camera(cam, u_lo, u_hi, Vector((0.35, -0.35, -0.86)).normalized(), "PERSP", res_x, res_y)
                        cam.data.clip_start = 0.001
                        hw_mod.thickness = max(u_span * 0.0045, 0.00025)
                        hw_u.hide_render = False
                        ur_png = os.path.join(args.out_dir, "tile_topo_hybrid_underside_rim_wire.png")
                        _render_still(sc, ur_png)
                        hw_u.hide_render = True
                        topology_audit_tiles.append({"label": "UNDERSIDE RIM WIRE MACRO (BRIM/EDGE FLOW)", "path": ur_png, "projection": "PERSP"})
                    finally:
                        bpy.data.objects.remove(hw_u, do_unlink=True)

            if topology_audit_tiles:
                topology_audit_sheet_path = os.path.abspath(os.path.join(args.out_dir, "contact_sheet_topology.png"))
                qa["topology_sheet"] = topology_audit_sheet_path
        except Exception as _topo_exc:
            print(f"[vforge-qa] topology macro sheet warning: {_topo_exc}", flush=True)

        # 2f) Velum Forge v3.2 Mandatory 8-Slot Wireframe/Clay Seam Macro Sheet (`contact_sheet_seam_macros.png`)
        seam_macro_tiles: list[dict] = []
        seam_macros_sheet_path = ""
        if _should_render_seam_macros(targets, lo, hi, spec=spec):
            try:
                seam_macro_tiles = _render_seam_macro_tiles(
                    sc,
                    cam,
                    studio_col,
                    targets,
                    lo,
                    hi,
                    qa,
                    args.out_dir,
                    args.forward_axis,
                )
                if seam_macro_tiles:
                    seam_macros_sheet_path = os.path.abspath(
                        os.path.join(args.out_dir, "contact_sheet_seam_macros.png")
                    )
                    qa["seam_macros_sheet"] = seam_macros_sheet_path
                    qa["seam_macro_sheet"] = seam_macros_sheet_path
                    qa["seam_macro_count"] = len(seam_macro_tiles)
            except Exception as _seam_exc:
                print(f"[vforge-qa] seam macros sheet warning: {_seam_exc}", flush=True)

        # Restore full-asset Hero 3/4 framing before Diagnostic Part Colors & Face Orientation!
        _frame_camera(cam, lo, hi, hero_dir, "PERSP", res_x, res_y)

        # 3) Diagnostic 2: Part Colors (Hero 3/4)
        _set_workbench(sc, "RANDOM", cavity=True)
        parts_png = os.path.join(args.out_dir, "tile_diag_parts.png")
        _render_still(sc, parts_png)
        tiles["diag_parts"] = {"path": parts_png, "label": "PART COLORS (HERO 3/4)", "projection": "PERSP"}

        # 4) Diagnostic 3: Face Orientation (Blue=Outward / Red=Flipped)
        _configure_cycles_gpu(sc, samples=16)
        backface_mat = _build_backface_material()
        bpy.context.view_layer.material_override = backface_mat
        normals_png = os.path.join(args.out_dir, "tile_diag_normals.png")
        _render_still(sc, normals_png)
        tiles["diag_normals"] = {
            "path": normals_png,
            "label": "FACE ORIENTATION (BLUE=OUT / RED=FLIPPED)",
            "projection": "PERSP",
        }

        qa_path = os.path.join(args.out_dir, "qa_report.json")
        with open(qa_path, "w", encoding="utf-8") as fh:
            json.dump(qa, fh, indent=2)

        man_path = os.path.join(args.out_dir, "render_manifest.json")
        with open(man_path, "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "asset_name": asset_name,
                    "fast": False,
                    "ortho_grid": bool(getattr(args, "ortho_grid", False) or spec.get("ortho_blueprint_grid", False)),
                    "size_m": metrics["size_m"],
                    "tiles": tiles,
                    "ref_pairs": ref_pairs,
                    "arch_audit_tiles": arch_audit_tiles,
                    "arch_audit_sheet": arch_audit_sheet_path,
                    "ugc_audit_tiles": ugc_audit_tiles,
                    "ugc_audit_sheet": ugc_audit_sheet_path,
                    "surface_audit_tiles": surface_audit_tiles,
                    "surface_audit_sheet": surface_audit_sheet_path,
                    "topology_audit_tiles": topology_audit_tiles,
                    "topology_audit_sheet": topology_audit_sheet_path,
                    "seam_macro_tiles": seam_macro_tiles,
                    "seam_macros_sheet": seam_macros_sheet_path,
                    "seam_macro_sheet": seam_macros_sheet_path,
                },
                fh,
                indent=2,
            )

        print(f"@@QA_DONE@@ {json.dumps({'pass': qa['pass'], 'tris': qa['total_tris'], 'detail_tier': qa.get('detail_tier', 'standard'), 'qa_json': qa_path, 'manifest': man_path, 'ref_pairs': len(ref_pairs), 'arch_audit_tiles': len(arch_audit_tiles), 'arch_audit_sheet': arch_audit_sheet_path})}", flush=True)
        return qa

    finally:
        for w in temp_obs:
            try:
                if w and w.name in bpy.data.objects:
                    bpy.data.objects.remove(w, do_unlink=True)
            except ReferenceError:
                pass
        bpy.context.view_layer.material_override = saved["mat_override"]
        if backface_mat is not None:
            try:
                if backface_mat.name in bpy.data.materials:
                    bpy.data.materials.remove(backface_mat)
            except ReferenceError:
                pass
        for o, h in saved["hide_render"].items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = h
            except ReferenceError:
                pass
        for o, c in saved["obj_colors"].items():
            try:
                if o and o.name in bpy.data.objects:
                    o.color = c
            except ReferenceError:
                pass
        sc.camera = saved["cam"]
        sc.world = saved["world"]
        sc.render.engine = saved["engine"]
        sc.render.resolution_x = saved["rx"]
        sc.render.resolution_y = saved["ry"]
        sc.render.resolution_percentage = saved["pct"]
        sc.render.filepath = saved["fp"]
        sc.render.image_settings.file_format = saved["fmt"]
        sc.render.image_settings.color_mode = saved["cm"]
        sc.render.film_transparent = saved["transp"]
        try:
            sc.view_settings.view_transform = saved["vt"]
        except TypeError:
            pass
        sc.display.shading.background_type = saved["bg_type"]
        sc.display.shading.background_color = saved["bg_color"]
        if studio_col is not None and studio_col.name in bpy.data.collections:
            for ob in list(studio_col.objects):
                data = ob.data
                bpy.data.objects.remove(ob, do_unlink=True)
                if data is not None and data.users == 0:
                    for coll in (bpy.data.lights, bpy.data.cameras):
                        try:
                            if coll.get(data.name) == data:
                                coll.remove(data)
                                break
                        except (TypeError, ReferenceError):
                            pass
            bpy.data.collections.remove(studio_col)
        if studio_world is not None and studio_world.name in bpy.data.worlds:
            bpy.data.worlds.remove(studio_world)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Velum Forge Blender visual QA pipeline.")
    parser.add_argument("--input", default="", help="Asset file (.py, .glb, .gltf, .fbx, .obj, .stl)")
    parser.add_argument("--out-dir", required=True, help="Output directory")
    parser.add_argument("--collection", default="", help="Target collection name")
    parser.add_argument("--objects", nargs="*", default=None, help="Target object names")
    parser.add_argument("--profile", default="roblox", choices=["auto", "roblox", "roblox-ugc", "game", "render", "print"])
    parser.add_argument("--detail-tier", default="auto", choices=["auto", "low", "standard", "high", "ultra", "off"], help="Detail tier consistency check (auto = read asset_spec.json, fallback standard)")
    parser.add_argument("--max-tris", type=int, default=-1, help="BVH check tri threshold (-1 = auto from spec/300000, 0 = unlimited)")
    parser.add_argument("--high-poly", action="store_true", help="Opt-in High-Poly Uncapped Mode (no 300k BVH cap / no 20k part cap)")
    parser.add_argument("--renderer", default="auto", choices=["auto", "cycles", "workbench"])
    parser.add_argument("--fast", action="store_true", help="Fast headless QA (all qa_check audits + sibling summary in <15s, zero Cycles rendering)")
    parser.add_argument("--siblings", action="store_true", help="Print compact sibling-class forensic parity table")
    parser.add_argument("--res-x", type=int, default=640)
    parser.add_argument("--res-y", type=int, default=480)
    parser.add_argument("--asset-name", default="")
    parser.add_argument("--forward-axis", default="-Y", choices=["-Y", "+Y"])
    parser.add_argument("--spec", default="", help="Optional path to asset_spec.json")
    parser.add_argument("--ortho-grid", action="store_true", help="Enable optional metric blueprint grid on ORTHO views only")
    parser.add_argument("--include-hidden", action="store_true", help="Include hidden modular alternate objects in qa_check audits")
    return parser


def main() -> int:
    parser = build_arg_parser()
    args = parser.parse_args(_argv())

    run_pipeline(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


