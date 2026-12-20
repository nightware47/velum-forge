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
    from mathutils import Vector
except ImportError:  # Pure-Python import path (e.g. unit testing `load_depth_normal_guide` outside Blender)
    bmesh = None  # type: ignore
    bpy = None  # type: ignore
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


def add_perspective_ref_camera(
    name: str,
    image_path: str = "",
    *,
    location: tuple[float, float, float] | Vector,
    target: tuple[float, float, float] | Vector,
    lens_mm: float = 35.0,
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
    cam_data.clip_start = 0.02
    cam_data.clip_end = 500.0

    loc_v = Vector(location)
    tgt_v = Vector(target)
    direction = tgt_v - loc_v
    if direction.length < 1e-6:
        direction = Vector((0.0, 1.0, 0.0))

    cam_ob = bpy.data.objects.new(cam_name, cam_data)
    cam_ob.location = loc_v
    cam_ob.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    cam_ob["vf_ref_projection"] = "perspective"
    cam_ob["vf_ref_view"] = view_label
    cam_ob["vf_ref_lens_mm"] = float(lens_mm)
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
    dist = max(radius, 0.25) / max(math.sin(min(fov_h, fov_v) * 0.5), 0.12) * dist_scale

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

    # Determine bounding box for smart perspective camera auto-framing
    meshes = subject_objects or [
        o for o in bpy.context.scene.objects
        if o.type == "MESH" and not o.name.startswith(("QA_", "SC_", "VF_"))
    ]
    if meshes:
        lo, hi = core.world_bbox(meshes)
        center = (lo + hi) * 0.5
        radius = max((hi - lo).length * 0.5, target_len * 0.5)
    else:
        center = Vector((0.0, 0.0, target_len * 0.25))
        radius = max(target_len * 0.5, 0.35)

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
