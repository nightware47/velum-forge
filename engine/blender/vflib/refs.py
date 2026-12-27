"""Blender 3D Reference Loader (`vflib.refs`) — Perspective Matched Cameras + Ortho Blueprints.

Handles BOTH real-world reference workflows cleanly:
1. **Perspective Photos** (`projection == "perspective"` — Street View, 3/4 shots, close-ups, aerials):
   Spawns matched perspective Blender cameras (`VF_RefCam_XX_<view>`) with the exact focal length
   (`lens_mm`) and attaches the reference photo as the camera's background image overlay so artists
   and `qa_pipeline.py` can compare model vs. photo through the exact matching perspective lens!
2. **Orthographic Blueprints** (`projection == "ortho_blueprint"` — Side/Front/Top elevations ONLY):
   Places 1:1 m orthographic blueprint planes inside `VF_References_ref` and optionally creates a
   calibrated metric wireframe grid (`show_ortho_grid=True`) — never cluttering perspective photos!

Everything lives inside `VF_References_ref`, which `qa_pipeline.py` and game exporters ignore.
"""
from __future__ import annotations

import json
import math
import os
from typing import Any

try:
    import bmesh
    import bpy
    from mathutils import Quaternion, Vector
except ImportError:  # Pure-Python import path (e.g. unit testing `load_depth_normal_guide` outside Blender)
    bmesh = None  # type: ignore
    bpy = None  # type: ignore
    Quaternion = None  # type: ignore
    Vector = None  # type: ignore

if bpy is not None:
    from . import core
else:
    core = None  # type: ignore

ORTHO_VIEWS = {"ortho_side", "ortho_front", "ortho_back", "ortho_top", "side", "front", "back", "top"}


def _infer_projection(item: dict[str, Any]) -> str:
    proj = str(item.get("projection") or "").lower().strip()
    if proj in ("perspective", "ortho_blueprint"):
        return proj
    if proj == "ortho":
        return "ortho_blueprint"
    view = str(item.get("view") or "hero").lower().strip()
    return "ortho_blueprint" if view in ORTHO_VIEWS else "perspective"


def _create_metric_ortho_grid(
    col: bpy.types.Collection,
    name: str,
    width_m: float,
    height_m: float,
    step_m: float,
    location: tuple[float, float, float],
    rotation_euler: tuple[float, float, float],
) -> bpy.types.Object:
    """Create a lightweight non-rendering wireframe metric calibration grid (ortho blueprints only)."""
    bm = bmesh.new()
    step = max(0.05, float(step_m))
    hw = max(step, width_m * 0.5)
    hh = max(step, height_m * 0.5)

    nx = int(math.ceil(hw / step))
    ny = int(math.ceil(hh / step))
    for ix in range(-nx, nx + 1):
        x = ix * step
        if abs(x) <= hw + 1e-5:
            v0 = bm.verts.new((x, -hh, 0.0))
            v1 = bm.verts.new((x, hh, 0.0))
            bm.edges.new((v0, v1))
    for iy in range(-ny, ny + 1):
        y = iy * step
        if abs(y) <= hh + 1e-5:
            v0 = bm.verts.new((-hw, y, 0.0))
            v1 = bm.verts.new((hw, y, 0.0))
            bm.edges.new((v0, v1))

    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = location
    ob.rotation_euler = rotation_euler
    ob.display_type = "WIRE"
    ob.hide_render = True
    ob.color = (0.14, 0.82, 0.94, 0.55)
    col.objects.link(ob)
    return ob


def _is_helper_or_ref_object(ob: Any) -> bool:
    """True for non-export QA/dummy/reference/cage/guide objects that must NOT pollute camera framing."""
    if ob is None or getattr(ob, "type", "") != "MESH":
        return True
    name = str(getattr(ob, "name", "") or "")
    if name.startswith(("QA_", "SC_", "VF_", "UGC_Dummy_", "UGC_BoundsCage_")):
        return True
    if bool(ob.get("vf_no_export")) or bool(ob.get("vf_ignore_qa")) or bool(ob.get("vf_ugc_bounds_cage")):
        return True
    for col in (getattr(ob, "users_collection", None) or ()):
        cname = str(getattr(col, "name", "") or "")
        if cname.endswith("_ref") or bool(col.get("vf_no_export")) or bool(col.get("vf_ignore_qa")):
            return True
    return False


def add_perspective_ref_camera(
    name: str,
    image_path: str = "",
    *,
    location: tuple[float, float, float] | Vector,
    target: tuple[float, float, float] | Vector,
    lens_mm: float = 35.0,
    roll_deg: float = 0.0,
    view_label: str = "perspective",
    alpha: float = 0.35,
    col: bpy.types.Collection | None = None,
) -> bpy.types.Object:
    """Create a matched perspective reference camera (`VF_RefCam_*`) with optional photo overlay.

    `qa_pipeline.py` automatically discovers all `VF_RefCam_*` cameras in the scene and renders
    them for the multi-reference side-by-side comparison sheet (`ref_comparison.png`)!
    """
    target_col = col or bpy.data.collections.get("VF_References_ref") or core.fresh_collection("VF_References_ref")
    cam_name = name if name.startswith("VF_RefCam_") else f"VF_RefCam_{name}"
    cam_data = bpy.data.cameras.new(cam_name)
    cam_data.type = "PERSP"
    cam_data.lens = float(lens_mm)
    cam_data.clip_start = 0.005
    cam_data.clip_end = 500.0

    loc_v = Vector(location)
    tgt_v = Vector(target)
    direction = tgt_v - loc_v
    if direction.length < 1e-6:
        direction = Vector((0.0, 1.0, 0.0))

    rot_q = direction.to_track_quat("-Z", "Y")
    if abs(float(roll_deg)) > 1e-5 and Quaternion is not None:
        rot_q = rot_q @ Quaternion((0.0, 0.0, 1.0), math.radians(float(roll_deg)))

    cam_ob = bpy.data.objects.new(cam_name, cam_data)
    cam_ob.location = loc_v
    cam_ob.rotation_euler = rot_q.to_euler()
    cam_ob["vf_ref_projection"] = "perspective"
    cam_ob["vf_ref_view"] = view_label
    cam_ob["vf_ref_lens_mm"] = float(lens_mm)
    cam_ob["vf_ref_roll_deg"] = float(roll_deg)
    if image_path:
        cam_ob["vf_ref_image"] = os.path.abspath(image_path)
        if os.path.isfile(image_path):
            try:
                img = bpy.data.images.load(image_path, check_existing=True)
                cam_data.show_background_images = True
                bg = cam_data.background_images.new()
                bg.image = img
                bg.alpha = float(alpha)
                bg.display_depth = "FRONT"
                bg.frame_method = "FIT"
            except Exception:
                pass

    target_col.objects.link(cam_ob)
    return cam_ob


def place_camera_from_pose(
    cam_ob: bpy.types.Object,
    subject_objects: Any = None,
    *,
    lo: tuple[float, float, float] | Vector | None = None,
    hi: tuple[float, float, float] | Vector | None = None,
    lens_mm: float = 50.0,
    azimuth_deg: float = 35.0,
    elevation_deg: float = 16.0,
    roll_deg: float = 0.0,
    distance_scale: float = 1.15,
    res_x: int | None = None,
    res_y: int | None = None,
    target_override: tuple[float, float, float] | Vector | None = None,
    dist_override: float | None = None,
) -> dict[str, Any]:
    """Position & orient ANY Blender camera using Velum Forge's canonical `(az, el, roll, lens)` pose math.

    Matches `ref_audit.py`'s `_frame_pose_camera` bit-for-bit (`+Y` forward, `+X` right, `+Z` up,
    `+azimuth_deg` rotating camera from `+Y` toward `+X`, `+roll_deg` around local camera `+Z`),
    eliminating mirrored/un-rolled showcase cameras across builders and `bake_lod_variants.py`.
    """
    if lo is not None and hi is not None:
        lo_v, hi_v = Vector(lo), Vector(hi)
    else:
        if subject_objects is None:
            meshes = [o for o in bpy.context.scene.objects if not _is_helper_or_ref_object(o)]
        elif hasattr(subject_objects, "type"):
            meshes = [subject_objects]
        else:
            meshes = [o for o in subject_objects if o is not None and getattr(o, "type", "") == "MESH"]
        if meshes:
            lo_v, hi_v = core.world_bbox(meshes)
        else:
            lo_v, hi_v = Vector((-0.5, -0.5, 0.0)), Vector((0.5, 0.5, 1.0))

    ctr = Vector(target_override) if target_override is not None else (lo_v + hi_v) * 0.5
    radius = max((hi_v - lo_v).length * 0.5, 0.02)

    cam_ob.data.type = "PERSP"
    cam_ob.data.lens = float(lens_mm)
    cam_ob.data.sensor_width = 36.0

    sc = bpy.context.scene
    rx = int(res_x) if res_x else int(getattr(sc.render, "resolution_x", 1024) or 1024)
    ry = int(res_y) if res_y else int(getattr(sc.render, "resolution_y", 1024) or 1024)
    aspect = float(rx) / float(max(ry, 1))
    fov_h = 2.0 * math.atan(float(cam_ob.data.sensor_width) / (2.0 * max(float(lens_mm), 8.0)))
    fov_v = 2.0 * math.atan(math.tan(fov_h * 0.5) / max(aspect, 0.1))
    dist = (
        float(dist_override)
        if dist_override is not None
        else (radius / max(math.sin(min(fov_h, fov_v) * 0.5), 0.12)) * float(distance_scale)
    )

    az = math.radians(float(azimuth_deg))
    el = math.radians(float(elevation_deg))
    d_vec = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
    loc = ctr + d_vec * dist
    rot_q = (ctr - loc).normalized().to_track_quat("-Z", "Y")
    if abs(float(roll_deg)) > 1e-5 and Quaternion is not None:
        rot_q = rot_q @ Quaternion((0.0, 0.0, 1.0), math.radians(float(roll_deg)))

    cam_ob.location = loc
    cam_ob.rotation_euler = rot_q.to_euler()
    cam_ob.data.clip_start = max(0.002, min(0.01, dist / 500.0))
    cam_ob.data.clip_end = max(dist * 25.0, 200.0)
    return {
        "location": [round(loc.x, 5), round(loc.y, 5), round(loc.z, 5)],
        "target": [round(ctr.x, 5), round(ctr.y, 5), round(ctr.z, 5)],
        "distance_m": round(dist, 5),
        "lens_mm": float(lens_mm),
        "azimuth_deg": float(azimuth_deg),
        "elevation_deg": float(elevation_deg),
        "roll_deg": float(roll_deg),
    }


def frame_macro_part_camera(
    cam_ob: bpy.types.Object,
    subject_objects: Any = None,
    *,
    lo: tuple[float, float, float] | Vector | None = None,
    hi: tuple[float, float, float] | Vector | None = None,
    macro_part: str = "",
    lens_mm: float = 85.0,
    azimuth_deg: float = 35.0,
    elevation_deg: float = 20.0,
    roll_deg: float = 0.0,
    distance_scale: float = 1.15,
    clip_start: float = 0.002,
    interior_elevation: bool = False,
    res_x: int | None = None,
    res_y: int | None = None,
) -> dict[str, Any]:
    """Frame a Blender camera tightly (`1.15x`, `clip_start=0.002 m`) onto a single part or `vf_zone_id` sub-mesh bbox.

    When `macro_part` is provided and `lo`/`hi` are omitted, searches `subject_objects` for faces whose
    `vf_zone_id` / `vf_zone_names` attribute matches `macro_part` (falling back to objects matching
    `vf_part_role` or object name substring), computing an exact world AABB for ONLY those faces.
    When `interior_elevation=True`, clamps `clip_start` tightly and optionally pulls camera inside room
    envelope so outer walls/domes do not occlude interior elevation shots.
    """
    if lo is not None and hi is not None:
        lo_v, hi_v = Vector(lo), Vector(hi)
    else:
        if subject_objects is None:
            meshes = [o for o in bpy.context.scene.objects if not _is_helper_or_ref_object(o)]
        elif hasattr(subject_objects, "type"):
            meshes = [subject_objects]
        else:
            meshes = [o for o in subject_objects if o is not None and getattr(o, "type", "") == "MESH"]

        zone_pts: list[Vector] = []
        mp_low = str(macro_part or "").strip().lower()
        if mp_low and meshes:
            for ob in meshes:
                me = getattr(ob, "data", None)
                if me is None:
                    continue
                znames_raw = ob.get("vf_zone_names")
                znames: list[str] = []
                if isinstance(znames_raw, str):
                    try:
                        parsed_z = json.loads(znames_raw)
                        if isinstance(parsed_z, dict):
                            znames = [str(v) for v in parsed_z.values()]
                        elif isinstance(parsed_z, list):
                            znames = [str(v) for v in parsed_z]
                    except Exception:
                        znames = [s.strip() for s in znames_raw.split(",") if s.strip()]
                elif isinstance(znames_raw, (list, tuple)):
                    znames = [str(v) for v in znames_raw]

                zid_attr = me.attributes.get("vf_zone_id") if hasattr(me, "attributes") else None
                matching_ids: set[int] = set()
                if isinstance(znames_raw, str) and znames_raw.strip().startswith("{"):
                    try:
                        zmap = json.loads(znames_raw)
                        for k_z, v_z in zmap.items():
                            if mp_low in str(v_z).lower() or mp_low in str(k_z).lower():
                                try:
                                    matching_ids.add(int(k_z))
                                except (TypeError, ValueError):
                                    pass
                    except Exception:
                        pass
                else:
                    for idx_z, zn in enumerate(znames):
                        if mp_low in str(zn).lower():
                            matching_ids.add(idx_z)

                if zid_attr is not None and matching_ids:
                    mw = ob.matrix_world
                    for poly in me.polygons:
                        if poly.index < len(zid_attr.data) and int(zid_attr.data[poly.index].value) in matching_ids:
                            for vi in poly.vertices:
                                zone_pts.append(mw @ me.vertices[vi].co)
                elif mp_low in str(ob.get("vf_part_role") or "").lower() or mp_low in ob.name.lower():
                    mw = ob.matrix_world
                    for corner in ob.bound_box:
                        zone_pts.append(mw @ Vector(corner))

        if zone_pts:
            lo_v = Vector((min(p.x for p in zone_pts), min(p.y for p in zone_pts), min(p.z for p in zone_pts)))
            hi_v = Vector((max(p.x for p in zone_pts), max(p.y for p in zone_pts), max(p.z for p in zone_pts)))
        elif meshes:
            lo_v, hi_v = core.world_bbox(meshes)
        else:
            lo_v, hi_v = Vector((-0.2, -0.2, 0.0)), Vector((0.2, 0.2, 0.4))

    eff_lens = float(lens_mm)
    eff_dist_scale = float(distance_scale)
    if interior_elevation:
        eff_lens = min(eff_lens, 35.0)
        eff_dist_scale = min(eff_dist_scale, 0.92)

    info = place_camera_from_pose(
        cam_ob,
        lo=lo_v,
        hi=hi_v,
        lens_mm=eff_lens,
        azimuth_deg=azimuth_deg,
        elevation_deg=elevation_deg,
        roll_deg=roll_deg,
        distance_scale=eff_dist_scale,
        res_x=res_x,
        res_y=res_y,
    )
    cam_ob.data.clip_start = max(0.001, float(clip_start))
    if interior_elevation:
        # Keep near clip safely inside room so back shell wall behind camera is clipped away cleanly
        cam_ob.data.clip_start = max(0.02, min(0.25, float(info["distance_m"]) * 0.08))
    info["bbox_min"] = [round(lo_v.x, 5), round(lo_v.y, 5), round(lo_v.z, 5)]
    info["bbox_max"] = [round(hi_v.x, 5), round(hi_v.y, 5), round(hi_v.z, 5)]
    info["macro_part"] = macro_part
    info["interior_elevation"] = bool(interior_elevation)
    return info


def _compute_auto_perspective_camera(
    center: Vector,
    radius: float,
    cam_cfg: dict[str, Any],
) -> tuple[Vector, Vector, float]:
    """Compute `(location, target, lens_mm)` from explicit coords or azimuth/elevation/eye_height."""
    lens_mm = float(cam_cfg.get("lens_mm") or 35.0)
    if "location" in cam_cfg and "target" in cam_cfg:
        return Vector(cam_cfg["location"]), Vector(cam_cfg["target"]), lens_mm

    az = math.radians(float(cam_cfg.get("azimuth_deg", 38.0)))
    el = math.radians(float(cam_cfg.get("elevation_deg", 16.0)))
    dist_scale = float(cam_cfg.get("distance_scale", 1.18))

    # Sensor width 36mm standard full-frame Blender camera
    fov_h = 2.0 * math.atan(36.0 / (2.0 * max(lens_mm, 8.0)))
    fov_v = 2.0 * math.atan(math.tan(fov_h * 0.5) / (4.0 / 3.0))
    dist = max(float(radius), 0.02) / max(math.sin(min(fov_h, fov_v) * 0.5), 0.08) * dist_scale

    # +Y forward, +X right, +Z up
    dx = math.sin(az) * math.cos(el)
    dy = math.cos(az) * math.cos(el)
    dz = math.sin(el)
    loc = center + Vector((dx, dy, dz)) * dist

    if cam_cfg.get("eye_height_m") is not None:
        loc.z = float(cam_cfg["eye_height_m"])

    tgt = Vector(cam_cfg["target"]) if "target" in cam_cfg else center.copy()
    return loc, tgt, lens_mm


def load_references(
    asset_dir: str,
    *,
    subject_objects: list[bpy.types.Object] | None = None,
    show_ortho_grid: bool | None = None,
) -> bpy.types.Collection | None:
    """Load references from `<asset_dir>/asset_spec.json` or `<asset_dir>/references/`.

    - Perspective photos -> Matched Blender `VF_RefCam_*` perspective cameras with background overlay.
    - Ortho blueprints -> 1:1 m orthographic reference planes + optional metric calibration grid.
    """
    spec_path = os.path.join(asset_dir, "asset_spec.json")
    target_len = 1.20
    refs: list[dict[str, Any]] = []
    spec_ortho_grid = False

    if os.path.isfile(spec_path):
        try:
            with open(spec_path, "r", encoding="utf-8-sig") as fh:
                spec = json.load(fh)
            target_len = float(spec.get("target_length_m", 1.20))
            refs = list(spec.get("references") or [])
            spec_ortho_grid = bool(spec.get("ortho_blueprint_grid", False))
        except Exception:
            pass

    if not refs:
        ref_dir = os.path.join(asset_dir, "references")
        if os.path.isdir(ref_dir):
            for fn in sorted(os.listdir(ref_dir)):
                if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    low = fn.lower()
                    is_ortho = any(k in low for k in ("ortho", "blueprint", "elevation", "side", "front", "top"))
                    vw = (
                        "ortho_front" if "front" in low else
                        "ortho_top" if "top" in low else
                        "ortho_side" if is_ortho else
                        "street_view" if "street" in low else "hero"
                    )
                    refs.append({
                        "path": os.path.join(ref_dir, fn),
                        "view": vw,
                        "projection": "ortho_blueprint" if is_ortho else "perspective",
                    })

    if not refs:
        return None

    use_ortho_grid = spec_ortho_grid if show_ortho_grid is None else bool(show_ortho_grid)

    # Determine tight subject bounding box (explicitly excluding `vf_no_export` / `vf_ignore_qa` / `*_ref` rigs & cages!)
    meshes = (
        [o for o in subject_objects if o is not None and getattr(o, "type", "") == "MESH"]
        if subject_objects
        else [o for o in bpy.context.scene.objects if not _is_helper_or_ref_object(o)]
    )
    if meshes:
        lo, hi = core.world_bbox(meshes)
        center = (lo + hi) * 0.5
        radius = max((hi - lo).length * 0.5, 0.02)
    else:
        center = Vector((0.0, 0.0, target_len * 0.25))
        radius = max(target_len * 0.5, 0.15)

    # Suffix `_ref` ensures `qa_pipeline.py` automatically excludes reference objects from mesh QA!
    ref_col = core.fresh_collection("VF_References_ref")
    grid_step = 1.0 if target_len >= 4.0 else (0.25 if target_len >= 1.0 else 0.05)

    for idx, item in enumerate(refs[:8]):
        raw_p = str(item.get("path") or item.get("filename") or "")
        img_p = raw_p
        if img_p and not os.path.isabs(img_p):
            img_p = os.path.join(asset_dir, img_p)
        if not img_p or not os.path.isfile(img_p):
            cand = os.path.join(asset_dir, "references", os.path.basename(raw_p))
            if raw_p and os.path.isfile(cand):
                img_p = cand
        if not img_p or not os.path.isfile(img_p):
            continue

        proj = _infer_projection(item)
        view = str(item.get("view") or ("ortho_side" if proj == "ortho_blueprint" else "hero"))

        if proj == "perspective":
            cam_cfg = dict(item.get("camera") or {})
            # Spread multiple auto perspective cameras slightly in azimuth if user didn't give exact coords
            if "location" not in cam_cfg and "azimuth_deg" not in cam_cfg:
                default_azimuths = [35.0, -35.0, 145.0, -145.0, 15.0, -15.0, 75.0, -75.0]
                cam_cfg["azimuth_deg"] = default_azimuths[idx % len(default_azimuths)]
            loc, tgt, lens_mm = _compute_auto_perspective_camera(center, radius, cam_cfg)
            add_perspective_ref_camera(
                f"VF_RefCam_{idx:02d}_{view}",
                img_p,
                location=loc,
                target=tgt,
                lens_mm=lens_mm,
                roll_deg=float(cam_cfg.get("roll_deg", 0.0)),
                view_label=view,
                col=ref_col,
            )
            continue

        # Orthographic blueprint plane (strictly for `ortho_blueprint` references!)
        try:
            img = bpy.data.images.load(img_p, check_existing=True)
        except Exception:
            continue

        emp = bpy.data.objects.new(f"RefPlane_{view}_{idx:02d}", None)
        emp.empty_display_type = "IMAGE"
        emp.data = img
        emp.empty_display_size = target_len
        emp.use_empty_image_alpha = True
        emp.color = (1.0, 1.0, 1.0, 0.42)
        emp["vf_ref_projection"] = "ortho_blueprint"
        emp["vf_ref_view"] = view
        emp["vf_ref_image"] = os.path.abspath(img_p)

        if view in ("front", "ortho_front"):
            loc = (0.0, -target_len * 0.75, target_len * 0.25)
            rot = (math.radians(90.0), 0.0, 0.0)
        elif view in ("back", "ortho_back"):
            loc = (0.0, target_len * 0.75, target_len * 0.25)
            rot = (math.radians(90.0), 0.0, math.radians(180.0))
        elif view in ("top", "ortho_top"):
            loc = (0.0, 0.0, -0.02)
            rot = (0.0, 0.0, math.radians(90.0))
        else:
            loc = (-target_len * 0.45, 0.0, target_len * 0.22)
            rot = (math.radians(90.0), 0.0, math.radians(90.0))

        emp.location = loc
        emp.rotation_euler = rot
        emp.hide_render = True
        ref_col.objects.link(emp)

        if use_ortho_grid:
            _create_metric_ortho_grid(
                ref_col,
                f"VF_OrthoGrid_{view}_{idx:02d}",
                width_m=target_len * 1.1,
                height_m=target_len * 0.75,
                step_m=grid_step,
                location=loc,
                rotation_euler=rot,
            )

    return ref_col


# Backward-compatible alias for all existing Velum Forge scripts
load_reference_planes = load_references


# ---------------------------------------------------------------------------
# Velum Forge v2.7 — Stage 0 Depth + Normal 3D Geometry Guide Loader
# ---------------------------------------------------------------------------

class DepthNormalGuide:
    """Query interface over Stage 0 calibrated Depth+Normal 3D relief guide (`asset_brief.json` / `ref_analysis.json`).

    Allows Stage 2 geometry builders to read millimeter seam elevations, cross-section slope curves,
    protrusion/recess dimensions, and continuous `(u, v)` surface normals & heights BEFORE writing BMesh code.
    """

    def __init__(
        self,
        ref_entry: dict[str, Any] | None = None,
        *,
        asset_dir: str = "",
        ref_index: int = 0,
    ) -> None:
        self.asset_dir = str(asset_dir or "")
        self.ref_index = int(ref_index)
        self.raw_ref: dict[str, Any] = dict(ref_entry or {})
        self.guide: dict[str, Any] = dict(self.raw_ref.get("relief_3d_guide") or self.raw_ref.get("relief_guide") or {})
        self.profile_table: dict[str, Any] = dict(self.raw_ref.get("profile_table") or {})
        self.part_breakdown: list[dict[str, Any]] = list(self.raw_ref.get("part_breakdown") or [])
        self.available: bool = bool(self.guide.get("available"))
        self.depth_source: str = str(self.guide.get("depth_source") or self.raw_ref.get("depth_source") or "")
        self.normal_source: str = str(self.guide.get("normal_source") or self.raw_ref.get("normal_source") or "")
        self.width_mm: float | None = self._opt_float(self.guide.get("width_mm") or self.profile_table.get("width_mm"))
        self.height_mm: float | None = self._opt_float(self.guide.get("height_mm") or self.profile_table.get("height_mm"))
        self.px_per_mm: float | None = self._opt_float(self.guide.get("px_per_mm") or self.profile_table.get("px_per_mm"))
        self.height_span_mm: float | None = self._opt_float(self.guide.get("height_span_mm") or self.raw_ref.get("height_span_mm"))
        self.overall_curved_frac: float = float(self.guide.get("overall_curved_frac") or self.raw_ref.get("overall_curved_frac") or 0.0)
        self.bbox: tuple[int, int, int, int] = tuple(int(v) for v in (self.raw_ref.get("bbox") or (0, 0, 1, 1)))  # type: ignore[assignment]
        self._normal_arr = None
        self._depth_arr = None

    @staticmethod
    def _opt_float(val: Any) -> float | None:
        if val is None:
            return None
        try:
            return float(val)
        except (TypeError, ValueError):
            return None

    def seams(self, axis: str | None = None) -> list[dict[str, Any]]:
        """Return auto-detected interior 3D structural seams (`axis='horizontal'`, `'vertical'`, or `None` for all)."""
        all_seams = list(self.guide.get("structural_seams") or [])
        if axis is None:
            return all_seams
        ax = str(axis).strip().lower()
        return [s for s in all_seams if str(s.get("axis") or "").lower() == ax]

    def vertical_profile(self, u: float = 0.50) -> list[dict[str, Any]]:
        """Return nearest calibrated vertical cross-section (`u=0.25, 0.50, 0.75`) sorted bottom-to-top."""
        vsecs = self.guide.get("vertical_cross_sections") or {}
        if not vsecs:
            return []
        target = int(round(float(u) * 100.0))
        best_k = min(
            vsecs.keys(),
            key=lambda k: abs(int(k.split("_")[-1]) - target) if k.split("_")[-1].isdigit() else 999,
        )
        return list(vsecs.get(best_k) or [])

    def horizontal_profile(self, v: float = 0.45) -> list[dict[str, Any]]:
        """Return nearest calibrated horizontal cross-section (`v=0.20, 0.45, 0.70`) sorted left-to-right."""
        hsecs = self.guide.get("horizontal_cross_sections") or {}
        if not hsecs:
            return []
        target = int(round(float(v) * 100.0))
        best_k = min(
            hsecs.keys(),
            key=lambda k: abs(int(k.split("_")[-1]) - target) if k.split("_")[-1].isdigit() else 999,
        )
        return list(hsecs.get(best_k) or [])

    def protrusions(self, *, min_mm: float = 2.0, kind: str | None = None) -> list[dict[str, Any]]:
        """Return detected 3D protrusions/recesses (`kind='protrusion'|'recess'|None`) with `|peak_step_mm| >= min_mm`."""
        feats = list(self.guide.get("protrusion_and_recess_features") or [])
        out: list[dict[str, Any]] = []
        for f in feats:
            if kind is not None and str(f.get("kind") or "").lower() != str(kind).lower():
                continue
            step_mm = self._opt_float(f.get("peak_step_mm"))
            if step_mm is not None and abs(step_mm) < float(min_mm):
                continue
            out.append(f)
        return out

    def part_geometry(self, part_id: str) -> dict[str, Any] | None:
        """Return Stage 0 decoded normal_geometry + bounds_mm for a specific `part_id`."""
        pid_l = str(part_id).strip().lower()
        for p in self.part_breakdown:
            if str(p.get("part_id") or p.get("id") or "").strip().lower() == pid_l:
                return dict(p)
        return None

    def _ensure_maps_loaded(self) -> None:
        if self._normal_arr is not None or self._depth_arr is not None:
            return
        import numpy as np

        def _load_rgba(p: str) -> np.ndarray:
            try:
                from . import ref_audit as _ra
                return _ra._load_image_rgba(p)
            except Exception:
                from PIL import Image
                return np.asarray(Image.open(p).convert("RGBA"), dtype=np.uint8)

        n_path = str(self.raw_ref.get("normal_path") or "")
        d_path = str(self.raw_ref.get("depth_path") or "")
        if n_path and os.path.isfile(n_path):
            try:
                self._normal_arr = _load_rgba(n_path)[..., :3]
            except Exception:
                self._normal_arr = None
        if d_path and os.path.isfile(d_path):
            try:
                self._depth_arr = _load_rgba(d_path)[..., 0].astype(np.float32) / 255.0
            except Exception:
                self._depth_arr = None

    def sample(self, u: float, v: float) -> dict[str, Any]:
        """Sample continuous normalized bbox coordinates `u in [0,1]` (L->R), `v in [0,1]` (bottom->top).

        Returns `{nx, ny, nz, pitch_deg, yaw_deg, depth_norm, rel_height_mm}` directly from the registered
        Stage 0 normal & depth maps (falling back to nearest vertical cross-section if image maps are absent).
        """
        u_c = max(0.0, min(1.0, float(u)))
        v_c = max(0.0, min(1.0, float(v)))
        self._ensure_maps_loaded()
        if self._normal_arr is not None:
            h, w = self._normal_arr.shape[:2]
            x0, y0, x1, y1 = self.bbox
            if x1 <= x0 or y1 <= y0 or x1 > w or y1 > h:
                x0, y0, x1, y1 = 0, 0, w, h
            facing_r = bool(self.guide.get("facing_right", True))
            u_eff = u_c if facing_r else (1.0 - u_c)
            px = max(0, min(w - 1, int(round(x0 + u_eff * max(1, x1 - x0 - 1)))))
            py = max(0, min(h - 1, int(round(y0 + (1.0 - v_c) * max(1, y1 - y0 - 1)))))
            rgb = self._normal_arr[py, px].astype(float) / 127.5 - 1.0
            nx, ny, nz = float(rgb[0]), float(rgb[1]), float(rgb[2])
            if not facing_r:
                nx = -nx
            nl = max(math.sqrt(nx * nx + ny * ny + nz * nz), 1e-6)
            nx, ny, nz = nx / nl, ny / nl, nz / nl
            d_norm = float(self._depth_arr[py, px]) if self._depth_arr is not None else 0.5
            rel_mm = (d_norm - 0.5) * self.height_span_mm if self.height_span_mm is not None else None
            return {
                "u_norm": round(u_c, 4),
                "v_norm": round(v_c, 4),
                "nx": round(nx, 3),
                "ny": round(ny, 3),
                "nz": round(nz, 3),
                "pitch_deg": round(math.degrees(math.atan2(ny, max(nz, 0.05))), 1),
                "yaw_deg": round(math.degrees(math.atan2(nx, max(nz, 0.05))), 1),
                "depth_norm": round(d_norm, 4),
                "rel_height_mm": round(rel_mm, 2) if rel_mm is not None else None,
            }

        # Fallback: interpolate nearest station from vertical_profile
        prof = self.vertical_profile(u_c)
        if prof:
            best = min(prof, key=lambda p: abs(float(p.get("v_norm", 0.5)) - v_c))
            return dict(best)
        return {
            "u_norm": round(u_c, 4),
            "v_norm": round(v_c, 4),
            "nx": 0.0,
            "ny": 0.0,
            "nz": 1.0,
            "pitch_deg": 0.0,
            "yaw_deg": 0.0,
            "depth_norm": 0.5,
            "rel_height_mm": None,
        }


def load_depth_normal_guide(asset_dir: str, ref_index: int = 0) -> DepthNormalGuide:
    """Load the Stage 0 calibrated Depth + Normal 3D Geometry Guide for Stage 2 builders.

    Reads `<asset_dir>/references/ref_analysis.json` (or `<asset_dir>/asset_brief.json` fallback)
    and returns a `DepthNormalGuide` object (`guide.available == False` cleanly if Stage 0 wasn't run).
    """
    ad = os.path.abspath(str(asset_dir))
    ref_list: list[dict[str, Any]] = []
    for cand in (
        os.path.join(ad, "references", "ref_analysis.json"),
        os.path.join(ad, "asset_brief.json"),
    ):
        if not os.path.isfile(cand):
            continue
        try:
            with open(cand, "r", encoding="utf-8-sig") as fh:
                data = json.load(fh)
            if isinstance(data.get("references"), list) and data["references"]:
                ref_list = list(data["references"])
                break
            ra_blk = data.get("reference_analysis")
            if isinstance(ra_blk, dict) and isinstance(ra_blk.get("references"), list) and ra_blk["references"]:
                ref_list = list(ra_blk["references"])
                break
        except Exception:
            continue

    if not ref_list:
        return DepthNormalGuide(None, asset_dir=ad, ref_index=ref_index)
    idx = max(0, min(len(ref_list) - 1, int(ref_index)))
    return DepthNormalGuide(ref_list[idx], asset_dir=ad, ref_index=idx)


# ---------------------------------------------------------------------------
# Velum Forge v3.0 — Back-Projected 3D Guide Cage & Multi-View Visual Hull
# ---------------------------------------------------------------------------

def _get_active_scene_scale() -> float:
    """Return active scene `vf_scene_scale` (`4.0` on saved ARCH_SCALE buildings, `1.0` otherwise)."""
    if core is not None and hasattr(core, "get_scene_scale"):
        try:
            s = float(core.get_scene_scale(bpy.context.scene) or 1.0)
            if s > 1e-6:
                return s
        except Exception:
            pass
    if bpy is not None and getattr(bpy.context, "scene", None) is not None:
        try:
            s = float(bpy.context.scene.get("vf_scene_scale", 1.0) or 1.0)
            if s > 1e-6:
                return s
        except (TypeError, ValueError):
            pass
    return 1.0


def _camera_basis_from_pose(
    center_m: tuple[float, float, float],
    span_m: float,
    cam_cfg: dict[str, Any],
    img_w: int,
    img_h: int,
    bbox: tuple[int, int, int, int],
) -> dict[str, Any]:
    """Compute exact pure-NumPy Blender camera frame `(origin, right, up, forward, lens_mm, d_eff)` in 1:1 m.

    Uses Blender's `sensor_fit='AUTO'` full-frame 36 mm sensor convention so unprojected rays
    match `VF_RefCam_*` / `_frame_pose_camera` bit-for-bit both inside and outside Blender.
    """
    import numpy as np

    cx, cy, cz = float(center_m[0]), float(center_m[1]), float(center_m[2])
    lens_mm = max(8.0, float(cam_cfg.get("lens_mm") or 50.0))
    sensor_w = 36.0
    s_max = float(max(img_w, img_h, 1))
    rx0, ry0, rx1, ry1 = [int(v) for v in bbox]
    bw = max(1.0, float(rx1 - rx0))
    bh = max(1.0, float(ry1 - ry0))
    # Angular half-span of tight subject bbox along longest bbox axis
    tan_half = 0.5 * (max(bw, bh) / s_max) * (sensor_w / lens_mm)
    d_from_bbox = (0.5 * max(float(span_m), 0.05)) / max(tan_half, 0.04)

    if "location" in cam_cfg and "target" in cam_cfg:
        orig = np.array(cam_cfg["location"][:3], dtype=np.float64)
        tgt = np.array(cam_cfg["target"][:3], dtype=np.float64)
        fwd = tgt - orig
        d_eff = float(np.linalg.norm(fwd))
        if d_eff < 1e-5:
            fwd = np.array([0.0, 1.0, 0.0], dtype=np.float64)
            d_eff = d_from_bbox
        else:
            fwd = fwd / d_eff
    else:
        az = math.radians(float(cam_cfg.get("azimuth_deg", 35.0)))
        el = math.radians(float(cam_cfg.get("elevation_deg", 16.0)))
        dist_s = float(cam_cfg.get("distance_scale", 1.08))
        # Blend bbox-calibrated distance with explicit distance_scale framing
        d_eff = d_from_bbox * max(0.75, min(1.35, dist_s / 1.08))
        d_vec = np.array(
            [math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)],
            dtype=np.float64,
        )
        tgt = np.array([cx, cy, cz], dtype=np.float64)
        orig = tgt + d_vec * d_eff
        fwd = -d_vec

    # Build orthonormal camera basis matching Blender's `direction.to_track_quat("-Z", "Y")` + roll
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(fwd, world_up)
    r_len = float(np.linalg.norm(right))
    if r_len < 1e-6:
        right = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        right /= r_len
    up = np.cross(right, fwd)
    up /= max(float(np.linalg.norm(up)), 1e-8)

    roll_deg = float(cam_cfg.get("roll_deg", 0.0))
    if abs(roll_deg) > 1e-5:
        rad = math.radians(roll_deg)
        cr, sr = math.cos(rad), math.sin(rad)
        r_new = cr * right + sr * up
        u_new = -sr * right + cr * up
        right, up = r_new, u_new

    return {
        "origin": orig,
        "target": tgt,
        "right": right,
        "up": up,
        "forward": fwd,
        "lens_mm": lens_mm,
        "sensor_w": sensor_w,
        "img_w": int(img_w),
        "img_h": int(img_h),
        "d_eff": float(d_eff),
        "azimuth_deg": float(cam_cfg.get("azimuth_deg", 35.0)),
        "elevation_deg": float(cam_cfg.get("elevation_deg", 16.0)),
        "roll_deg": roll_deg,
    }


def _unproject_depth_grid_to_points_m(
    mask: Any,
    depth_u8_or_f: Any,
    cam_frame: dict[str, Any],
    bbox: tuple[int, int, int, int],
    *,
    grid_res: int = 64,
    depth_scale_m: float | None = None,
    height_span_mm: float | None = None,
    target_span_m: float = 0.35,
) -> tuple[Any, list[tuple[int, int, int, int]]]:
    """Unproject a Stage-0 mask + height/depth map through `cam_frame` into 1:1 m `(verts_Nx3, quads)`."""
    import numpy as np

    m = np.asarray(mask, dtype=bool)
    h, w = m.shape[:2]
    dep = np.asarray(depth_u8_or_f, dtype=np.float32)
    if dep.shape != (h, w):
        dep = np.resize(dep, (h, w))

    rx0, ry0, rx1, ry1 = [int(v) for v in bbox]
    rx0 = max(0, min(w - 1, rx0))
    ry0 = max(0, min(h - 1, ry0))
    rx1 = max(rx0 + 1, min(w, rx1))
    ry1 = max(ry0 + 1, min(h, ry1))

    gres = max(8, min(128, int(grid_res)))
    us = np.linspace(rx0, rx1 - 1, gres)
    vs = np.linspace(ry0, ry1 - 1, gres)
    ui = np.clip(np.rint(us).astype(np.int32), 0, w - 1)
    vi = np.clip(np.rint(vs).astype(np.int32), 0, h - 1)

    grid_m = m[vi[:, None], ui[None, :]]
    grid_d = dep[vi[:, None], ui[None, :]]
    if not bool(np.any(grid_m)):
        return np.zeros((0, 3), dtype=np.float32), []

    fg_d = grid_d[grid_m]
    d_med = float(np.median(fg_d))
    d_p05 = float(np.percentile(fg_d, 5))
    d_p95 = float(np.percentile(fg_d, 95))
    d_span = max(d_p95 - d_p05, 1e-4)

    if depth_scale_m is not None and float(depth_scale_m) > 1e-5:
        relief_m = float(depth_scale_m)
    elif height_span_mm is not None and float(height_span_mm) > 0.5:
        relief_m = float(height_span_mm) / 1000.0
    else:
        relief_m = max(0.02, float(target_span_m) * 0.28)

    d_eff = float(cam_frame["d_eff"])
    max_dz = 0.45 * d_eff
    # Brighter depth = closer to camera -> smaller travel distance along `forward`
    dz_grid = np.clip(((grid_d - d_med) / d_span) * relief_m, -max_dz, max_dz)
    depth_along_fwd = d_eff - dz_grid

    s_max = float(max(cam_frame["img_w"], cam_frame["img_h"], 1))
    f_scale = float(cam_frame["sensor_w"]) / float(cam_frame["lens_mm"])
    x_cam = ((us[None, :] + 0.5 - 0.5 * cam_frame["img_w"]) / s_max) * f_scale
    y_cam = ((0.5 * cam_frame["img_h"] - (vs[:, None] + 0.5)) / s_max) * f_scale

    orig = cam_frame["origin"]
    right = cam_frame["right"]
    up = cam_frame["up"]
    fwd = cam_frame["forward"]

    pts = (
        orig[None, None, :]
        + (x_cam * depth_along_fwd)[..., None] * right[None, None, :]
        + (y_cam * depth_along_fwd)[..., None] * up[None, None, :]
        + depth_along_fwd[..., None] * fwd[None, None, :]
    )

    idx_grid = np.full((gres, gres), -1, dtype=np.int32)
    valid_ys, valid_xs = np.where(grid_m)
    verts_arr = pts[valid_ys, valid_xs].astype(np.float32)
    idx_grid[valid_ys, valid_xs] = np.arange(len(verts_arr), dtype=np.int32)

    cliff_m = max(0.015, 0.12 * float(target_span_m))
    quads: list[tuple[int, int, int, int]] = []
    for r in range(gres - 1):
        for c in range(gres - 1):
            i00 = int(idx_grid[r, c])
            i01 = int(idx_grid[r, c + 1])
            i11 = int(idx_grid[r + 1, c + 1])
            i10 = int(idx_grid[r + 1, c])
            if i00 < 0 or i01 < 0 or i11 < 0 or i10 < 0:
                continue
            d_vals = (
                float(depth_along_fwd[r, c]),
                float(depth_along_fwd[r, c + 1]),
                float(depth_along_fwd[r + 1, c + 1]),
                float(depth_along_fwd[r + 1, c]),
            )
            if (max(d_vals) - min(d_vals)) > cliff_m:
                continue
            quads.append((i00, i01, i11, i10))
    return verts_arr, quads


def compute_multiview_visual_hull_voxels(
    view_masks_and_cams: list[dict[str, Any]],
    *,
    center_m: tuple[float, float, float],
    half_extents_m: tuple[float, float, float],
    voxel_res: int = 48,
) -> dict[str, Any]:
    """Vectorized pure-NumPy multi-view silhouette intersection (Visual Hull) in 1:1 m space.

    Callers MUST filter `view_masks_and_cams` so only views with identical `loadout_parts`
    and non-`outdoor_perspective` masks are intersected (preventing mismatched weapon variants
    from carving each other away).
    """
    import numpy as np

    if len(view_masks_and_cams) < 2:
        return {"available": False, "reason": "Need >= 2 compatible views for visual hull."}

    res = max(12, min(64, int(voxel_res)))
    cx, cy, cz = [float(v) for v in center_m]
    hx, hy, hz = [max(0.02, float(v)) for v in half_extents_m]

    xs = np.linspace(cx - hx, cx + hx, res, dtype=np.float32)
    ys = np.linspace(cy - hy, cy + hy, res, dtype=np.float32)
    zs = np.linspace(cz - hz, cz + hz, res, dtype=np.float32)
    gx, gy, gz = np.meshgrid(xs, ys, zs, indexing="ij")
    pts = np.stack([gx.ravel(), gy.ravel(), gz.ravel()], axis=1).astype(np.float64)

    occ = np.ones(pts.shape[0], dtype=bool)
    for vw in view_masks_and_cams:
        cam = vw["cam_frame"]
        mask = np.asarray(vw["mask"], dtype=bool)
        h, w = mask.shape[:2]
        rel = pts - cam["origin"][None, :]
        z_cam = rel @ cam["forward"]
        in_front = z_cam > 1e-4
        x_cam = rel @ cam["right"]
        y_cam = rel @ cam["up"]
        s_max = float(max(w, h, 1))
        focal_px = (float(cam["lens_mm"]) / float(cam["sensor_w"])) * s_max
        u_px = np.rint((x_cam / np.maximum(z_cam, 1e-4)) * focal_px + 0.5 * w - 0.5).astype(np.int32)
        v_px = np.rint(0.5 * h - (y_cam / np.maximum(z_cam, 1e-4)) * focal_px - 0.5).astype(np.int32)
        in_bounds = in_front & (u_px >= 0) & (u_px < w) & (v_px >= 0) & (v_px < h)
        hit = np.zeros(pts.shape[0], dtype=bool)
        if bool(np.any(in_bounds)):
            hit[in_bounds] = mask[v_px[in_bounds], u_px[in_bounds]]
        occ &= hit

    grid = occ.reshape((res, res, res))
    n_occ = int(grid.sum())
    if n_occ < 4:
        return {"available": False, "occupied_voxels": n_occ, "reason": "Visual hull intersection empty."}

    # Extract boundary voxels (occupied voxels with >= 1 empty 6-neighbor)
    pad = np.pad(grid, 1, mode="constant", constant_values=False)
    interior = (
        pad[1:-1, 1:-1, 1:-1]
        & pad[:-2, 1:-1, 1:-1]
        & pad[2:, 1:-1, 1:-1]
        & pad[1:-1, :-2, 1:-1]
        & pad[1:-1, 2:, 1:-1]
        & pad[1:-1, 1:-1, :-2]
        & pad[1:-1, 1:-1, 2:]
    )
    boundary = grid & ~interior
    bi, bj, bk = np.where(boundary)
    surf_pts = np.stack([xs[bi], ys[bj], zs[bk]], axis=1).astype(np.float32)

    # Emit exposed voxel boundary quads (watertight envelope)
    dx = (2.0 * hx) / max(res - 1, 1)
    dy = (2.0 * hy) / max(res - 1, 1)
    dz = (2.0 * hz) / max(res - 1, 1)
    lo_m = surf_pts.min(axis=0)
    hi_m = surf_pts.max(axis=0)
    return {
        "available": True,
        "voxel_res": res,
        "occupied_voxels": n_occ,
        "boundary_points_m": surf_pts,
        "grid_occ": grid,
        "axes_m": (xs, ys, zs),
        "voxel_step_m": (dx, dy, dz),
        "bbox_min_m": [round(float(lo_m[0]), 4), round(float(lo_m[1]), 4), round(float(lo_m[2]), 4)],
        "bbox_max_m": [round(float(hi_m[0]), 4), round(float(hi_m[1]), 4), round(float(hi_m[2]), 4)],
    }


class GuideCage3D:
    """Pure-Python / Blender query handle over back-projected 3D Stage-0 reference guide cages (1:1 m)."""

    def __init__(
        self,
        *,
        points_m: Any,
        per_ref: list[dict[str, Any]],
        hull_info: dict[str, Any] | None = None,
        scene_scale: float = 1.0,
    ) -> None:
        import numpy as np

        self.points_m = np.asarray(points_m, dtype=np.float32).reshape(-1, 3) if points_m is not None else np.zeros((0, 3), dtype=np.float32)
        self.per_ref = list(per_ref or [])
        self.hull_info = dict(hull_info or {})
        self.scene_scale = float(scene_scale or 1.0)
        self.available = bool(self.points_m.shape[0] > 0)

    def nearest_surface(self, pt_world: tuple[float, float, float] | Any) -> dict[str, Any]:
        """Return nearest point on the 3D guide cage in `1:1 m` (`point_m`, `distance_m`, `distance_mm`)."""
        import numpy as np

        if self.points_m.shape[0] == 0:
            return {"available": False, "point_m": None, "distance_m": None, "distance_mm": None}
        p = np.array([float(pt_world[0]), float(pt_world[1]), float(pt_world[2])], dtype=np.float32)
        d2 = np.sum((self.points_m - p[None, :]) ** 2, axis=1)
        idx = int(np.argmin(d2))
        dist = float(math.sqrt(max(0.0, float(d2[idx]))))
        pt = self.points_m[idx]
        return {
            "available": True,
            "point_m": [round(float(pt[0]), 5), round(float(pt[1]), 5), round(float(pt[2]), 5)],
            "distance_m": round(dist, 5),
            "distance_mm": round(dist * 1000.0, 2),
        }

    def slice_profile_z(self, z_m: float, n_angles: int = 36, band_half_m: float = 0.015) -> list[dict[str, Any]]:
        """Sample radial XY cross-section envelope around `z = z_m` across `n_angles` bins."""
        import numpy as np

        if self.points_m.shape[0] == 0:
            return []
        sel = np.abs(self.points_m[:, 2] - float(z_m)) <= max(0.002, float(band_half_m))
        sub = self.points_m[sel]
        if sub.shape[0] == 0:
            return []
        cx = float(np.mean(sub[:, 0]))
        cy = float(np.mean(sub[:, 1]))
        ang = np.arctan2(sub[:, 1] - cy, sub[:, 0] - cx)
        rad = np.hypot(sub[:, 0] - cx, sub[:, 1] - cy)
        nb = max(8, int(n_angles))
        out: list[dict[str, Any]] = []
        for k in range(nb):
            a0 = -math.pi + (2.0 * math.pi * k) / nb
            a1 = -math.pi + (2.0 * math.pi * (k + 1)) / nb
            in_b = (ang >= a0) & (ang < a1)
            if not bool(np.any(in_b)):
                continue
            r_max = float(np.max(rad[in_b]))
            a_mid = 0.5 * (a0 + a1)
            out.append({
                "angle_deg": round(math.degrees(a_mid), 1),
                "radius_m": round(r_max, 5),
                "x_m": round(cx + r_max * math.cos(a_mid), 5),
                "y_m": round(cy + r_max * math.sin(a_mid), 5),
                "z_m": round(float(z_m), 5),
            })
        return out

    def silhouette_ray_bounds(self, ref_index: int = 0) -> dict[str, Any]:
        """Return 1:1 m world-space bounding box & camera ray info for reference `ref_index`."""
        for item in self.per_ref:
            if int(item.get("ref_index", -1)) == int(ref_index):
                return dict(item)
        return dict(self.per_ref[0]) if self.per_ref else {"available": False}


def _tag_guide_object(ob: Any, col: Any, *, wireframe_only: bool = True, color=(0.14, 0.88, 0.96, 0.45)) -> Any:
    """Tag guide object unconditionally so QA, ref_audit, and exporters NEVER touch it."""
    ob["vf_ignore_qa"] = True
    ob["vf_no_export"] = True
    ob["vf_guide_cage"] = True
    ob.hide_render = True
    if wireframe_only:
        ob.display_type = "WIRE"
    ob.color = color
    if ob.name not in col.objects:
        col.objects.link(ob)
    return ob


def _create_blender_guide_mesh(
    name: str,
    verts_m: Any,
    quads: list[tuple[int, int, int, int]],
    col: Any,
    *,
    scene_scale: float = 1.0,
    mirror_x: bool = False,
    wireframe_only: bool = True,
) -> Any:
    """Create a Blender mesh object in `col` scaled by `scene_scale`, tagged `vf_ignore_qa`/`vf_no_export`."""
    if bpy is None or bmesh is None or len(verts_m) == 0:
        return None
    s = float(scene_scale or 1.0)
    bm = bmesh.new()
    bm_verts = []
    for p in verts_m:
        vx = (-float(p[0]) if mirror_x else float(p[0])) * s
        vy = float(p[1]) * s
        vz = float(p[2]) * s
        bm_verts.append(bm.verts.new((vx, vy, vz)))
    bm.verts.ensure_lookup_table()
    for q in quads:
        try:
            vs = [bm_verts[q[0]], bm_verts[q[3]], bm_verts[q[2]], bm_verts[q[1]]] if mirror_x else [bm_verts[q[0]], bm_verts[q[1]], bm_verts[q[2]], bm_verts[q[3]]]
            bm.faces.new(vs)
        except ValueError:
            pass
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    return _tag_guide_object(ob, col, wireframe_only=wireframe_only)


def spawn_3d_guide_cage_from_depth_normal(
    asset_dir: str | os.PathLike[str],
    *,
    ref_indices: list[int] | None = None,
    target_bbox: tuple[Any, Any] | None = None,
    target_center: tuple[float, float, float] | Any | None = None,
    target_span_m: float | None = None,
    grid_res: int = 64,
    depth_scale_m: float | None = None,
    build_visual_hull: bool = True,
    hull_voxel_res: int = 48,
    symmetry_x: bool | None = None,
    collection_name: str = "VF_GuideCage_ref",
    wireframe_only: bool = True,
    allow_retexture: bool = False,
) -> dict[str, Any]:
    """Back-project Stage-0 silhouette + Poisson height/depth maps into a 1:1 metric 3D guide cage.

    - Normalizes explicitly by `vf_scene_scale` (`4.0x` on saved buildings, `1.0` otherwise).
    - Single-view clean refs emit a relief shell (+ optional X-mirrored ghost shell for symmetric genres).
    - Multi-view clean refs (`>= 2` views with `>= 20 deg` angular separation & matching `loadout_parts`)
      intersect a vectorized `48^3` Visual Hull (`VF_GuideCage_VisualHull`) without ever mixing incompatible
      modular weapon variants.
    - Outdoor perspective buildings spawn a clean 3D datum box (never carving noisy Street-View visual hulls).
    - NEVER auto-spawns into `kind == "retexture"` source `.blend` files unless `allow_retexture=True`.
    - Works in pure-Python tests (returning `GuideCage3D` without Blender objects) AND live Blender.
    """
    import numpy as np

    ad = os.path.abspath(str(asset_dir))
    spec: dict[str, Any] = {}
    brief_doc: dict[str, Any] = {}
    an_doc: dict[str, Any] = {}
    for fname, dest in (
        (os.path.join(ad, "asset_spec.json"), spec),
        (os.path.join(ad, "asset_brief.json"), brief_doc),
        (os.path.join(ad, "references", "ref_analysis.json"), an_doc),
    ):
        if os.path.isfile(fname):
            try:
                with open(fname, "r", encoding="utf-8-sig") as fh:
                    dest.update(json.load(fh))
            except Exception:
                pass

    kind = str(spec.get("kind") or brief_doc.get("category") or an_doc.get("kind") or "prop").strip().lower()
    if kind in ("retexture", "texture", "engrave", "uv_texture", "resurface") and not allow_retexture:
        return {
            "available": False,
            "skipped_reason": "retexture_source_blend_protected",
            "collection": None,
            "objects": [],
            "hull_object": None,
            "seam_objects": [],
            "guide_cage": GuideCage3D(points_m=None, per_ref=[]),
            "per_ref": [],
        }

    scene_scale = _get_active_scene_scale()
    span_m = float(
        target_span_m
        or spec.get("target_length_m")
        or (brief_doc.get("real_world_specs") or {}).get("target_length_m")
        or 0.35
    )

    if target_bbox is not None:
        lo_b = tuple(float(v) / scene_scale for v in target_bbox[0][:3])
        hi_b = tuple(float(v) / scene_scale for v in target_bbox[1][:3])
        ctr_m = (0.5 * (lo_b[0] + hi_b[0]), 0.5 * (lo_b[1] + hi_b[1]), 0.5 * (lo_b[2] + hi_b[2]))
        span_m = max(span_m, hi_b[0] - lo_b[0], hi_b[1] - lo_b[1], hi_b[2] - lo_b[2])
    elif target_center is not None:
        ctr_m = (float(target_center[0]) / scene_scale, float(target_center[1]) / scene_scale, float(target_center[2]) / scene_scale)
    else:
        ctr_m = (0.0, 0.0, 0.5 * span_m * (0.45 if kind in ("building", "arch") else 0.35))

    spec_refs = list(spec.get("references") or [])
    an_refs = list(an_doc.get("references") or (brief_doc.get("reference_analysis") or {}).get("references") or [])
    if not an_refs and not spec_refs:
        return {
            "available": False,
            "skipped_reason": "no_references",
            "collection": None,
            "objects": [],
            "hull_object": None,
            "seam_objects": [],
            "guide_cage": GuideCage3D(points_m=None, per_ref=[]),
            "per_ref": [],
        }

    # Index `an_refs` by basename for reliable join with `spec_refs`
    an_by_name = {os.path.basename(str(r.get("source") or "")).lower(): r for r in an_refs if r.get("source")}
    combined_refs: list[tuple[int, dict[str, Any], dict[str, Any]]] = []
    if spec_refs:
        for i, sr in enumerate(spec_refs):
            bn = os.path.basename(str(sr.get("path") or sr.get("filename") or "")).lower()
            ar = an_by_name.get(bn) or (an_refs[i] if i < len(an_refs) else {})
            combined_refs.append((i, sr, ar))
    else:
        for i, ar in enumerate(an_refs):
            combined_refs.append((i, {}, ar))

    if ref_indices is not None:
        keep_set = {int(i) for i in ref_indices}
        combined_refs = [t for t in combined_refs if t[0] in keep_set]

    guide_col = None
    if bpy is not None and core is not None:
        col_name = collection_name if collection_name.endswith("_ref") else f"{collection_name}_ref"
        guide_col = core.fresh_collection(col_name)
        guide_col["vf_no_export"] = True
        guide_col["vf_ignore_qa"] = True

    def _load_rgba_any(path_s: str):
        try:
            from . import ref_audit as _ra
            return _ra._load_image_rgba(path_s)
        except Exception:
            from PIL import Image
            return np.asarray(Image.open(path_s).convert("RGBA"), dtype=np.uint8)

    all_pts_m: list[Any] = []
    per_ref_out: list[dict[str, Any]] = []
    created_objs: list[Any] = []
    seam_objs: list[Any] = []
    hull_candidates: list[dict[str, Any]] = []
    default_azimuths = [35.0, -35.0, 90.0, -90.0, 145.0, -145.0, 0.0, 180.0]

    is_building = kind in ("building", "arch")
    all_outdoor = all(
        str(ar.get("segmentation_mode") or sr.get("segmentation_mode") or "") == "outdoor_perspective"
        for _, sr, ar in combined_refs
    )

    # Outdoor perspective building datum box (NEVER carve noisy visual hulls from unmasked street photos!)
    if is_building and all_outdoor:
        mp = brief_doc.get("measured_proportions") or {}
        w_m = float(mp.get("frontage_width_m") or span_m)
        d_m = float(mp.get("depth_m") or (span_m * 0.65))
        h_m = float(mp.get("parapet_height_m") or mp.get("total_height_m") or (span_m * 0.42))
        corners_m = np.array([
            [-0.5 * w_m, -0.5 * d_m, 0.0],
            [0.5 * w_m, -0.5 * d_m, 0.0],
            [0.5 * w_m, 0.5 * d_m, 0.0],
            [-0.5 * w_m, 0.5 * d_m, 0.0],
            [-0.5 * w_m, -0.5 * d_m, h_m],
            [0.5 * w_m, -0.5 * d_m, h_m],
            [0.5 * w_m, 0.5 * d_m, h_m],
            [-0.5 * w_m, 0.5 * d_m, h_m],
        ], dtype=np.float32)
        box_quads = [(0, 1, 2, 3), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
        if guide_col is not None:
            ob_box = _create_blender_guide_mesh(
                "VF_GuideCage_OutdoorDatumBox",
                corners_m,
                box_quads,
                guide_col,
                scene_scale=scene_scale,
                wireframe_only=wireframe_only,
            )
            if ob_box is not None:
                created_objs.append(ob_box)
        per_ref_out.append({
            "ref_index": 0,
            "mode": "outdoor_datum_box",
            "dimensions_m": [round(w_m, 3), round(d_m, 3), round(h_m, 3)],
            "scene_scale": scene_scale,
        })
        return {
            "available": True,
            "mode": "outdoor_datum_box",
            "collection": guide_col,
            "objects": created_objs,
            "hull_object": None,
            "seam_objects": [],
            "guide_cage": GuideCage3D(points_m=corners_m, per_ref=per_ref_out, scene_scale=scene_scale),
            "per_ref": per_ref_out,
        }

    for r_i, sr, ar in combined_refs:
        seg_mode = str(ar.get("segmentation_mode") or sr.get("segmentation_mode") or "")
        if seg_mode == "outdoor_perspective":
            continue
        depth_p = str(ar.get("depth_path") or sr.get("depth_path") or "")
        src_p = str(ar.get("source") or sr.get("path") or "")
        if src_p and not os.path.isabs(src_p):
            src_p = os.path.join(ad, src_p)
        if depth_p and not os.path.isabs(depth_p):
            depth_p = os.path.join(ad, depth_p)

        mask_arr = None
        dep_arr = None
        img_w = int(sr.get("width_px") or 0)
        img_h = int(sr.get("height_px") or 0)

        if depth_p and os.path.isfile(depth_p):
            d_rgba = _load_rgba_any(depth_p)
            img_h, img_w = d_rgba.shape[:2]
            dep_arr = d_rgba[..., 0].astype(np.float32)
            mask_arr = dep_arr > 8.0
        elif src_p and os.path.isfile(src_p):
            try:
                from . import ref_audit as _ra
                mask_arr, _, _ = _ra.segment_ref_foreground(src_p)
                img_h, img_w = mask_arr.shape[:2]
                dep_arr = np.where(mask_arr, 128.0, 0.0).astype(np.float32)
            except Exception:
                continue
        else:
            continue

        if mask_arr is None or not bool(np.any(mask_arr)):
            continue
        ys_m, xs_m = np.where(mask_arr)
        raw_bb = ar.get("bbox") or sr.get("foreground_bbox")
        if isinstance(raw_bb, (list, tuple)) and len(raw_bb) == 4:
            bbox = (int(raw_bb[0]), int(raw_bb[1]), int(raw_bb[2]), int(raw_bb[3]))
        else:
            bbox = (int(xs_m.min()), int(ys_m.min()), int(xs_m.max()) + 1, int(ys_m.max()) + 1)

        cam_cfg = dict(sr.get("camera") or {})
        if "azimuth_deg" not in cam_cfg and "location" not in cam_cfg:
            cam_cfg["azimuth_deg"] = default_azimuths[r_i % len(default_azimuths)]
        cam_frame = _camera_basis_from_pose(ctr_m, span_m, cam_cfg, img_w, img_h, bbox)
        h_span_mm = ar.get("height_span_mm") or (ar.get("relief_3d_guide") or {}).get("height_span_mm")

        verts_m, quads = _unproject_depth_grid_to_points_m(
            mask_arr,
            dep_arr,
            cam_frame,
            bbox,
            grid_res=grid_res,
            depth_scale_m=depth_scale_m,
            height_span_mm=float(h_span_mm) if h_span_mm is not None else None,
            target_span_m=span_m,
        )
        if verts_m.shape[0] == 0:
            continue
        all_pts_m.append(verts_m)

        if guide_col is not None:
            ob_shell = _create_blender_guide_mesh(
                f"VF_GuideCage_Ref{r_i:02d}",
                verts_m,
                quads,
                guide_col,
                scene_scale=scene_scale,
                wireframe_only=wireframe_only,
            )
            if ob_shell is not None:
                created_objs.append(ob_shell)

            # Unproject Stage-0 structural seams as 3D wireframe polylines
            seams_list = list((ar.get("relief_3d_guide") or {}).get("structural_seams") or [])
            if seams_list and bmesh is not None:
                bm_s = bmesh.new()
                rx0, ry0, rx1, ry1 = bbox
                bw_i = max(1, rx1 - rx0)
                bh_i = max(1, ry1 - ry0)
                s_max = float(max(img_w, img_h, 1))
                f_scale = float(cam_frame["sensor_w"]) / float(cam_frame["lens_mm"])
                for s_ent in seams_list[:10]:
                    ax = str(s_ent.get("axis") or "")
                    pos = float(s_ent.get("pos_norm", 0.5))
                    line_vs = []
                    for step_k in range(17):
                        t_k = step_k / 16.0
                        if ax == "horizontal":
                            u_p = rx0 + t_k * (bw_i - 1)
                            v_p = ry0 + (1.0 - pos) * (bh_i - 1)
                        else:
                            u_p = rx0 + pos * (bw_i - 1)
                            v_p = ry0 + t_k * (bh_i - 1)
                        ui_p = max(0, min(img_w - 1, int(round(u_p))))
                        vi_p = max(0, min(img_h - 1, int(round(v_p))))
                        if not mask_arr[vi_p, ui_p]:
                            continue
                        xc = ((u_p + 0.5 - 0.5 * img_w) / s_max) * f_scale
                        yc = ((0.5 * img_h - (v_p + 0.5)) / s_max) * f_scale
                        p3 = (
                            cam_frame["origin"]
                            + xc * cam_frame["d_eff"] * cam_frame["right"]
                            + yc * cam_frame["d_eff"] * cam_frame["up"]
                            + cam_frame["d_eff"] * cam_frame["forward"]
                        ) * scene_scale
                        line_vs.append(bm_s.verts.new((float(p3[0]), float(p3[1]), float(p3[2]))))
                    for a_v, b_v in zip(line_vs, line_vs[1:]):
                        try:
                            bm_s.edges.new((a_v, b_v))
                        except ValueError:
                            pass
                if len(bm_s.edges) > 0:
                    me_s = bpy.data.meshes.new(f"VF_GuideSeam_Ref{r_i:02d}")
                    bm_s.to_mesh(me_s)
                    ob_s = bpy.data.objects.new(f"VF_GuideSeam_Ref{r_i:02d}", me_s)
                    _tag_guide_object(ob_s, guide_col, wireframe_only=True, color=(0.98, 0.78, 0.14, 0.75))
                    seam_objs.append(ob_s)
                bm_s.free()

        loadout_sig = tuple(sorted(str(p) for p in (sr.get("loadout_parts") or [])))
        hull_candidates.append({
            "ref_index": r_i,
            "mask": mask_arr,
            "cam_frame": cam_frame,
            "loadout_sig": loadout_sig,
            "role": str(sr.get("role") or ar.get("suggested_role") or ""),
        })
        lo_v = verts_m.min(axis=0)
        hi_v = verts_m.max(axis=0)
        per_ref_out.append({
            "ref_index": r_i,
            "source": src_p,
            "verts_count": int(verts_m.shape[0]),
            "quads_count": len(quads),
            "bbox_min_m": [round(float(lo_v[0]), 4), round(float(lo_v[1]), 4), round(float(lo_v[2]), 4)],
            "bbox_max_m": [round(float(hi_v[0]), 4), round(float(hi_v[1]), 4), round(float(hi_v[2]), 4)],
            "azimuth_deg": cam_frame["azimuth_deg"],
            "elevation_deg": cam_frame["elevation_deg"],
            "lens_mm": cam_frame["lens_mm"],
            "loadout_sig_count": len(loadout_sig),
        })

    # Single-view X-symmetry ghost shell (auto ON for symmetric genres when only 1 ref exists)
    do_sym = (
        bool(symmetry_x)
        if symmetry_x is not None
        else (len(per_ref_out) == 1 and kind in ("ugc", "organic", "vehicle", "boat", "prop", "fish"))
    )
    if do_sym and len(all_pts_m) == 1:
        mir_pts = all_pts_m[0].copy()
        mir_pts[:, 0] = -mir_pts[:, 0]
        all_pts_m.append(mir_pts)
        if guide_col is not None and created_objs:
            # Mirror copy of first shell
            src_me = created_objs[0].data
            bm_m = bmesh.new()
            bm_m.from_mesh(src_me)
            for v in bm_m.verts:
                v.co.x = -v.co.x
            bmesh.ops.reverse_faces(bm_m, faces=bm_m.faces[:])
            me_m = bpy.data.meshes.new("VF_GuideCage_Ref00_MirrorX")
            bm_m.to_mesh(me_m)
            bm_m.free()
            ob_m = bpy.data.objects.new("VF_GuideCage_Ref00_MirrorX", me_m)
            _tag_guide_object(ob_m, guide_col, wireframe_only=wireframe_only, color=(0.55, 0.80, 0.98, 0.35))
            created_objs.append(ob_m)

    # Multi-view Visual Hull ONLY across views sharing IDENTICAL `loadout_parts` & angular separation >= 20 deg!
    hull_info: dict[str, Any] = {"available": False, "skipped": True}
    hull_ob = None
    if build_visual_hull and len(hull_candidates) >= 2:
        by_loadout: dict[tuple[str, ...], list[dict[str, Any]]] = {}
        for hc in hull_candidates:
            by_loadout.setdefault(hc["loadout_sig"], []).append(hc)
        # Pick largest compatible group (prefer canonical_studio group if tied)
        best_grp = max(
            by_loadout.values(),
            key=lambda g: (len(g), sum(1 for x in g if x["role"] == "canonical_studio")),
        )
        # Verify >= 20 deg angular separation between at least one pair of camera forward rays
        max_sep_deg = 0.0
        for i_a in range(len(best_grp)):
            fa = best_grp[i_a]["cam_frame"]["forward"]
            for i_b in range(i_a + 1, len(best_grp)):
                fb = best_grp[i_b]["cam_frame"]["forward"]
                ang = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(fa, fb))))))
                if ang > max_sep_deg:
                    max_sep_deg = ang
        if len(best_grp) >= 2 and max_sep_deg >= 20.0:
            half_e = (span_m * 0.65, span_m * 0.65, span_m * 0.65)
            hull_info = compute_multiview_visual_hull_voxels(
                best_grp,
                center_m=ctr_m,
                half_extents_m=half_e,
                voxel_res=hull_voxel_res,
            )
            hull_info["views_used"] = [x["ref_index"] for x in best_grp]
            hull_info["max_angular_sep_deg"] = round(max_sep_deg, 1)
            hull_info["loadout_groups_detected"] = len(by_loadout)
            if hull_info.get("available"):
                all_pts_m.append(hull_info["boundary_points_m"])
                if guide_col is not None and bmesh is not None:
                    grid_o = hull_info["grid_occ"]
                    xs_h, ys_h, zs_h = hull_info["axes_m"]
                    dx_h, dy_h, dz_h = hull_info["voxel_step_m"]
                    hx_s, hy_s, hz_s = 0.5 * dx_h, 0.5 * dy_h, 0.5 * dz_h
                    r_h = grid_o.shape[0]
                    bm_h = bmesh.new()
                    bi, bj, bk = np.where(grid_o)
                    for ii, jj, kk in zip(bi.tolist(), bj.tolist(), bk.tolist()):
                        px, py, pz = float(xs_h[ii]), float(ys_h[jj]), float(zs_h[kk])
                        for di, dj, dk, corners_rel in (
                            (1, 0, 0, ((hx_s, -hy_s, -hz_s), (hx_s, hy_s, -hz_s), (hx_s, hy_s, hz_s), (hx_s, -hy_s, hz_s))),
                            (-1, 0, 0, ((-hx_s, -hy_s, -hz_s), (-hx_s, -hy_s, hz_s), (-hx_s, hy_s, hz_s), (-hx_s, hy_s, -hz_s))),
                            (0, 1, 0, ((-hx_s, hy_s, -hz_s), (-hx_s, hy_s, hz_s), (hx_s, hy_s, hz_s), (hx_s, hy_s, -hz_s))),
                            (0, -1, 0, ((-hx_s, -hy_s, -hz_s), (hx_s, -hy_s, -hz_s), (hx_s, -hy_s, hz_s), (-hx_s, -hy_s, hz_s))),
                            (0, 0, 1, ((-hx_s, -hy_s, hz_s), (hx_s, -hy_s, hz_s), (hx_s, hy_s, hz_s), (-hx_s, hy_s, hz_s))),
                            (0, 0, -1, ((-hx_s, -hy_s, -hz_s), (-hx_s, hy_s, -hz_s), (hx_s, hy_s, -hz_s), (hx_s, -hy_s, -hz_s))),
                        ):
                            ni, nj, nk = ii + di, jj + dj, kk + dk
                            if 0 <= ni < r_h and 0 <= nj < r_h and 0 <= nk < r_h and grid_o[ni, nj, nk]:
                                continue
                            fvs = [bm_h.verts.new(((px + rx) * scene_scale, (py + ry) * scene_scale, (pz + rz) * scene_scale)) for rx, ry, rz in corners_rel]
                            try:
                                bm_h.faces.new(fvs)
                            except ValueError:
                                pass
                    bmesh.ops.remove_doubles(bm_h, verts=bm_h.verts[:], dist=1e-5 * scene_scale)
                    me_h = bpy.data.meshes.new("VF_GuideCage_VisualHull")
                    bm_h.to_mesh(me_h)
                    bm_h.free()
                    hull_ob = bpy.data.objects.new("VF_GuideCage_VisualHull", me_h)
                    _tag_guide_object(hull_ob, guide_col, wireframe_only=wireframe_only, color=(0.20, 0.96, 0.55, 0.55))
                    created_objs.append(hull_ob)
        else:
            hull_info = {
                "available": False,
                "reason": (
                    f"Incompatible loadouts ({len(by_loadout)} groups) or low angular separation ({max_sep_deg:.1f}deg < 20deg)"
                ),
                "loadout_groups_detected": len(by_loadout),
                "max_angular_sep_deg": round(max_sep_deg, 1),
            }

    merged_pts = np.concatenate(all_pts_m, axis=0) if all_pts_m else np.zeros((0, 3), dtype=np.float32)
    cage = GuideCage3D(points_m=merged_pts, per_ref=per_ref_out, hull_info=hull_info, scene_scale=scene_scale)
    return {
        "available": cage.available,
        "scene_scale": scene_scale,
        "collection": guide_col,
        "objects": created_objs,
        "hull_object": hull_ob,
        "seam_objects": seam_objs,
        "hull_info": {k: v for k, v in hull_info.items() if k not in ("boundary_points_m", "grid_occ", "axes_m")},
        "guide_cage": cage,
        "per_ref": per_ref_out,
    }
