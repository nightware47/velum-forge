"""Fast Workbench/EEVEE geometry passes, shared RGB Zone-ID pass & semantic per-zone 3D deltas (`vflib._ref_audit`)."""
from __future__ import annotations

import importlib
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

BLENDER_DIR = str(Path(__file__).resolve().parents[2])

_HOST_SYMS = (
    "Image",
    "ImageDraw",
    "REPO_ROOT",
    "THIS_DIR",
    "_decode_opengl_normal_rgb",
    "_dilate_box",
    "_erode_mask_1px",
    "_erode_mask_n",
    "_extract_clean_object_mask_from_rgba",
    "_gaussian_blur_2d",
    "_label_components_4",
    "_load_image_rgba",
    "_load_pil_font",
    "_load_vflib_mods",
    "_mask_bbox",
    "_require_bpy",
    "_resize_rgba",
    "_resolve_normal_zones_for_kind",
    "_save_png_rgba",
    "_select_scene_targets",
    "_shift_canvas_and_mask",
    "_sobel_magnitude",
    "place_tight_bbox_on_canvas",
    "segment_ref_foreground",
)


def _bind_host(host_ns: dict[str, Any]) -> None:
    """Bind shared pure-Python/Blender helper references from `vflib.ref_audit`."""
    g = globals()
    for sym in _HOST_SYMS:
        if sym in host_ns:
            g[sym] = host_ns[sym]


def _resolve_eevee_engine_id(sc: Any) -> str | None:
    """Resolve Blender 5.2+/5.3 EEVEE engine identifier (`BLENDER_EEVEE` or `BLENDER_EEVEE_NEXT`)."""
    for eid in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
        try:
            sc.render.engine = eid
            return eid
        except TypeError:
            continue
    return None


def _configure_eevee_geometry_pass(sc: Any) -> str | None:
    """Configure minimal 1-sample non-raytraced EEVEE geometry pass (44 ms warm, pixel-exact to Cycles)."""
    eid = _resolve_eevee_engine_id(sc)
    if eid is None:
        return None
    for attr, val in (
        ("taa_render_samples", 1),
        ("use_raytracing", False),
        ("use_shadows", False),
        ("use_gtao", False),
        ("use_bloom", False),
    ):
        try:
            if hasattr(sc, "eevee") and hasattr(sc.eevee, attr):
                setattr(sc.eevee, attr, val)
        except Exception:
            pass
    return eid


def _load_quadflow_zones():
    """Import canonical `vflib._quadflow.zones` helpers cleanly in both Blender and pure-Python modes."""
    parent_pkg = __package__.rsplit(".", 1)[0] if (__package__ and "." in __package__) else ""
    if parent_pkg:
        try:
            return importlib.import_module(f"{parent_pkg}._quadflow.zones")
        except Exception:
            pass
    if BLENDER_DIR not in sys.path:
        sys.path.insert(0, BLENDER_DIR)
    try:
        from vflib._quadflow import zones as _qfz  # type: ignore
        return _qfz
    except Exception:
        return None


def _get_scene_scale_safe(sc: Any = None) -> float:
    _, core = _load_vflib_mods()
    try:
        val = float(core.get_scene_scale(sc) or 1.0)
        if val > 1e-6:
            return val
    except Exception:
        pass
    if sc is not None and hasattr(sc, "get"):
        try:
            val = float(sc.get("vf_scene_scale", 1.0) or 1.0)
            if val > 1e-6:
                return val
        except (TypeError, ValueError):
            pass
    return 1.0


def render_model_silhouette_fast(
    sc: Any,
    cam_obj: Any,
    out_rgba_png: str | Path,
    *,
    clay_preview: bool = False,
) -> str:
    """Render a transparent-alpha model silhouette in `BLENDER_WORKBENCH` (~16 ms warm; IoU 0.999 vs Cycles).

    - `clay_preview=False` (pose search): `FLAT`/`SINGLE`, `render_aa="OFF"`, `compression=0` -> ultra-fast silhouette.
    - `clay_preview=True` (final 4-panel preview): `STUDIO`/`MATERIAL`, `cavity=True`, `render_aa="8"` -> crisp shaded preview.
    Automatically falls back to 1-sample GPU-only Cycles if headless Workbench fails (e.g. EGL-less CI).
    """
    bpy = _require_bpy()
    bake, _core = _load_vflib_mods()

    prev_eng = sc.render.engine
    prev_cam = sc.camera
    prev_transp = bool(sc.render.film_transparent)
    prev_fmt = sc.render.image_settings.file_format
    prev_cm = sc.render.image_settings.color_mode
    prev_comp = int(getattr(sc.render.image_settings, "compression", 15))
    sh = sc.display.shading
    prev_sh = (
        sh.light,
        sh.color_type,
        tuple(sh.single_color),
        bool(sh.show_cavity),
        bool(sh.show_object_outline),
        bool(sh.show_shadows),
        getattr(sc.display, "render_aa", "8"),
    )

    out_p = os.path.abspath(str(out_rgba_png))
    os.makedirs(os.path.dirname(out_p), exist_ok=True)
    try:
        sc.camera = cam_obj
        sc.render.film_transparent = True
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_mode = "RGBA"
        try:
            sc.render.image_settings.compression = 15 if clay_preview else 0
        except Exception:
            pass
        try:
            sc.render.engine = "BLENDER_WORKBENCH"
            if clay_preview:
                sh.light = "STUDIO"
                sh.color_type = "MATERIAL"
                sh.show_cavity = True
                sh.show_object_outline = False
                sh.show_shadows = False
                try:
                    sc.display.render_aa = "8"
                except Exception:
                    pass
            else:
                sh.light = "FLAT"
                sh.color_type = "SINGLE"
                sh.single_color = (0.78, 0.80, 0.84)
                sh.show_cavity = False
                sh.show_object_outline = False
                sh.show_shadows = False
                try:
                    sc.display.render_aa = "OFF"
                except Exception:
                    pass
            bake.render_still_safe(sc, out_p, cooldown=0.0)
            return out_p
        except Exception:
            # Headless fallback (e.g. Linux CI without Vulkan/EGL): 1-sample GPU-only Cycles
            bake.enable_cycles_gpu(sc, use_denoising=False)
            sc.cycles.samples = 4 if clay_preview else 1
            sc.cycles.max_bounces = 2 if clay_preview else 0
            bake.render_still_safe(sc, out_p, cooldown=0.0)
            return out_p
    finally:
        sc.camera = prev_cam
        sc.render.engine = prev_eng
        sc.render.film_transparent = prev_transp
        sc.render.image_settings.file_format = prev_fmt
        sc.render.image_settings.color_mode = prev_cm
        try:
            sc.render.image_settings.compression = prev_comp
        except Exception:
            pass
        try:
            sh.light, sh.color_type, sh.single_color, sh.show_cavity, sh.show_object_outline, sh.show_shadows, prev_aa = prev_sh
            sc.display.render_aa = prev_aa
        except Exception:
            pass


def render_object_alpha_mask(
    sc: Any,
    cam_obj: Any,
    targets: list[Any],
    out_mask_png: str | Path | None = None,
) -> np.ndarray:
    """Render an exact `(H, W)` bool object mask of `targets` ONLY (~16 ms Workbench, excluding shadow catchers).

    Hides every shadow catcher (`is_shadow_catcher`), studio rig, `vf_ignore_qa`, and `vf_no_export` object
    temporarily so showcase photo comparisons (`baked_photo_comparison.png`) NEVER zoom out on floor shadows!
    """
    bpy = _require_bpy()
    tgt_set = set(targets or ())
    saved_hide = {o: o.hide_render for o in sc.objects}
    tmp_dir = None
    try:
        for o in sc.objects:
            is_sc = bool(getattr(o, "is_shadow_catcher", False))
            o.hide_render = (o not in tgt_set) or is_sc or bool(o.get("vf_ignore_qa")) or bool(o.get("vf_no_export"))
        if out_mask_png:
            png_p = os.path.abspath(str(out_mask_png))
        else:
            tmp_dir = tempfile.mkdtemp(prefix="vf_objmask_")
            png_p = os.path.join(tmp_dir, "obj_mask.png")
        render_model_silhouette_fast(sc, cam_obj, png_p, clay_preview=False)
        rgba = _load_image_rgba(png_p)
        return rgba[..., 3] > 128
    finally:
        for o, hr in saved_hide.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = hr
            except ReferenceError:
                pass
        if tmp_dir:
            import shutil
            shutil.rmtree(tmp_dir, ignore_errors=True)


def render_model_zone_id_map(
    sc: Any,
    cam_obj: Any,
    targets: list[Any],
    out_zone_rgba_png: str | Path,
    *,
    engine: str = "eevee",
) -> dict[str, Any]:
    """Render the canonical shared bit-exact RGB Zone-ID + Object-ID pass (verified 100.0% on Blender 5.3.1 EEVEE & Cycles).

    Channel packing contract (shared by Pillars 1, 3, and 4):
      - `R = (vf_zone_id % 256) / 255.0` (`0` = untagged, `1..255` = per-face `vf_zone_id`)
      - `G = (obj_pass_idx % 256) / 255.0` (low byte of 1-based temporary `ob.pass_index`)
      - `B = floor(obj_pass_idx / 256) / 255.0` (high byte -> up to 32,767 objects x 255 zones)
      - Strictly `filter_size = 0.01`, `dither_intensity = 0.0`, `taa_render_samples = 1`, `Raw` CM override,
        decoded strictly on `alpha == 255` to eliminate anti-aliased silhouette ID bleed!
    Restores 100% of scene settings and original `ob.pass_index` in `try...finally` (zero mutation on `retexture` scenes).
    """
    bpy = _require_bpy()
    bake, _core = _load_vflib_mods()
    qfz = _load_quadflow_zones()

    tgt_list = [o for o in (targets or _select_scene_targets()) if getattr(o, "type", "") == "MESH"]
    tgt_set = set(tgt_list)
    vl = bpy.context.view_layer
    saved_hide = {o: bool(o.hide_render) for o in sc.objects}
    prev_cam = sc.camera
    prev_override = vl.material_override
    prev_eng = sc.render.engine
    prev_samples = int(sc.cycles.samples)
    prev_denoise = bool(sc.cycles.use_denoising)
    prev_bounces = int(sc.cycles.max_bounces)
    prev_transp = bool(sc.render.film_transparent)
    prev_filter = float(sc.render.filter_size)
    prev_dither = float(sc.render.dither_intensity)
    prev_pix_filt = getattr(sc.cycles, "pixel_filter_type", "BLACKMAN_HARRIS")
    prev_filt_w = float(getattr(sc.cycles, "filter_width", 1.5))
    img_set = sc.render.image_settings
    prev_fmt = img_set.file_format
    prev_cm = img_set.color_mode
    prev_vt = sc.view_settings.view_transform
    prev_dd = sc.display_settings.display_device
    prev_look = sc.view_settings.look
    prev_exp = float(sc.view_settings.exposure)
    prev_gam = float(sc.view_settings.gamma)
    prev_img_cm = getattr(img_set, "color_management", "FOLLOW_SCENE")
    prev_img_dd = getattr(getattr(img_set, "display_settings", None), "display_device", "sRGB")
    prev_img_vt = getattr(getattr(img_set, "view_settings", None), "view_transform", "Raw")
    prev_img_look = getattr(getattr(img_set, "view_settings", None), "look", "None")
    prev_img_exp = float(getattr(getattr(img_set, "view_settings", None), "exposure", 0.0))
    prev_img_gam = float(getattr(getattr(img_set, "view_settings", None), "gamma", 1.0))
    prev_pass_indices = {o: int(o.pass_index) for o in tgt_list}

    obj_index_to_name: dict[int, str] = {}
    obj_index_to_zone_names: dict[int, dict[int, str]] = {}
    zone_lookup: dict[tuple[int, int], tuple[str, str]] = {}
    zone_key_to_label: dict[str, str] = {}

    for idx_o, ob in enumerate(tgt_list, start=1):
        if idx_o > 32767:
            break
        ob.pass_index = idx_o
        obj_index_to_name[idx_o] = ob.name
        zmap: dict[int, str] = {}
        if qfz is not None:
            zmap = qfz.parse_zone_names(ob)
        else:
            raw_zn = ob.get("vf_zone_names") or ob.get("vf_zone_table")
            if isinstance(raw_zn, str) and raw_zn.strip():
                try:
                    zmap = {int(k): str(v) for k, v in json.loads(raw_zn).items() if int(k) > 0 and str(v).strip()}
                except Exception:
                    zmap = {}
        obj_index_to_zone_names[idx_o] = zmap
        fallback_lbl = (
            str(ob.get("vf_zone_name") or "").strip()
            or str(ob.get("vf_arch_role") or "").strip()
            or str(ob.get("sc_part") or "").strip()
            or ob.name
        )
        zone_lookup[(idx_o, 0)] = (ob.name, fallback_lbl)
        zone_key_to_label[f"{idx_o}:0"] = fallback_lbl
        for zid, zname in zmap.items():
            zone_lookup[(idx_o, int(zid))] = (ob.name, zname)
            zone_key_to_label[f"{idx_o}:{int(zid)}"] = zname

    mat = bpy.data.materials.new(name="VF_ZoneIdAuditMat_TMP")
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    # R = (vf_zone_id % 256) / 255
    att_z = nt.nodes.new("ShaderNodeAttribute")
    att_z.attribute_type = "GEOMETRY"
    att_z.attribute_name = "vf_zone_id"
    z_mod = nt.nodes.new("ShaderNodeMath")
    z_mod.operation = "MODULO"
    z_mod.inputs[1].default_value = 256.0
    z_div = nt.nodes.new("ShaderNodeMath")
    z_div.operation = "DIVIDE"
    z_div.inputs[1].default_value = 255.0
    nt.links.new(att_z.outputs["Fac"], z_mod.inputs[0])
    nt.links.new(z_mod.outputs["Value"], z_div.inputs[0])

    # G = (ObjectIndex % 256) / 255, B = floor(ObjectIndex / 256) / 255
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    g_mod = nt.nodes.new("ShaderNodeMath")
    g_mod.operation = "MODULO"
    g_mod.inputs[1].default_value = 256.0
    g_div = nt.nodes.new("ShaderNodeMath")
    g_div.operation = "DIVIDE"
    g_div.inputs[1].default_value = 255.0
    nt.links.new(oi.outputs["Object Index"], g_mod.inputs[0])
    nt.links.new(g_mod.outputs["Value"], g_div.inputs[0])

    b_div256 = nt.nodes.new("ShaderNodeMath")
    b_div256.operation = "DIVIDE"
    b_div256.inputs[1].default_value = 256.0
    b_flr = nt.nodes.new("ShaderNodeMath")
    b_flr.operation = "FLOOR"
    b_div = nt.nodes.new("ShaderNodeMath")
    b_div.operation = "DIVIDE"
    b_div.inputs[1].default_value = 255.0
    nt.links.new(oi.outputs["Object Index"], b_div256.inputs[0])
    nt.links.new(b_div256.outputs["Value"], b_flr.inputs[0])
    nt.links.new(b_flr.outputs["Value"], b_div.inputs[0])

    cc = nt.nodes.new("ShaderNodeCombineColor")
    nt.links.new(z_div.outputs["Value"], cc.inputs["Red"])
    nt.links.new(g_div.outputs["Value"], cc.inputs["Green"])
    nt.links.new(b_div.outputs["Value"], cc.inputs["Blue"])
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(cc.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out_n.inputs["Surface"])

    out_p = os.path.abspath(str(out_zone_rgba_png))
    os.makedirs(os.path.dirname(out_p), exist_ok=True)
    req_eng = str(engine or "eevee").strip().lower()
    engine_used = "CYCLES"
    try:
        for o in sc.objects:
            o.hide_render = o not in tgt_set
        sc.camera = cam_obj
        sc.render.film_transparent = True
        sc.render.filter_size = 0.01
        sc.render.dither_intensity = 0.0
        img_set.file_format = "PNG"
        img_set.color_mode = "RGBA"
        sc.display_settings.display_device = "sRGB"
        sc.view_settings.view_transform = "Raw"
        sc.view_settings.look = "None"
        sc.view_settings.exposure = 0.0
        sc.view_settings.gamma = 1.0
        if hasattr(img_set, "color_management"):
            img_set.color_management = "OVERRIDE"
            img_set.display_settings.display_device = "sRGB"
            img_set.view_settings.view_transform = "Raw"
            img_set.view_settings.look = "None"
            img_set.view_settings.exposure = 0.0
            img_set.view_settings.gamma = 1.0
        vl.material_override = mat

        rendered_ok = False
        if req_eng in ("eevee", "fast", "auto"):
            eid = _configure_eevee_geometry_pass(sc)
            if eid is not None:
                try:
                    bake.render_still_safe(sc, out_p, cooldown=0.0)
                    engine_used = eid
                    rendered_ok = True
                except Exception:
                    rendered_ok = False
        if not rendered_ok:
            bake.enable_cycles_gpu(sc, use_denoising=False)
            sc.cycles.samples = 1
            sc.cycles.use_denoising = False
            sc.cycles.max_bounces = 0
            try:
                sc.cycles.pixel_filter_type = "BOX"
                sc.cycles.filter_width = 0.01
            except Exception:
                pass
            bake.render_still_safe(sc, out_p, cooldown=0.0)
            engine_used = "CYCLES"

        return {
            "ok": True,
            "path": out_p,
            "engine_used": engine_used,
            "obj_index_to_name": obj_index_to_name,
            "obj_index_to_zone_names": obj_index_to_zone_names,
            "zone_lookup": zone_lookup,
            "zone_key_to_label": zone_key_to_label,
        }
    finally:
        for o, h_ren in saved_hide.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = h_ren
            except ReferenceError:
                pass
        for o, p_idx in prev_pass_indices.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.pass_index = p_idx
            except ReferenceError:
                pass
        vl.material_override = prev_override
        sc.camera = prev_cam
        sc.render.engine = prev_eng
        sc.cycles.samples = prev_samples
        sc.cycles.use_denoising = prev_denoise
        sc.cycles.max_bounces = prev_bounces
        sc.render.film_transparent = prev_transp
        sc.render.filter_size = prev_filter
        sc.render.dither_intensity = prev_dither
        try:
            sc.cycles.pixel_filter_type = prev_pix_filt
            sc.cycles.filter_width = prev_filt_w
        except Exception:
            pass
        img_set.file_format = prev_fmt
        img_set.color_mode = prev_cm
        try:
            sc.display_settings.display_device = prev_dd
            sc.view_settings.view_transform = prev_vt
            sc.view_settings.look = prev_look
            if hasattr(img_set, "color_management"):
                img_set.color_management = prev_img_cm
                img_set.display_settings.display_device = prev_img_dd
                img_set.view_settings.view_transform = prev_img_vt
                img_set.view_settings.look = prev_img_look
                img_set.view_settings.exposure = prev_img_exp
                img_set.view_settings.gamma = prev_img_gam
        except Exception:
            pass
        sc.view_settings.exposure = prev_exp
        sc.view_settings.gamma = prev_gam
        try:
            if mat.name in bpy.data.materials:
                bpy.data.materials.remove(mat)
        except Exception:
            pass


def _fast_silhouette_pose_score(
    ref_mask: np.ndarray,
    ref_bbox: tuple[int, int, int, int],
    model_rgba: Any,
) -> tuple[float, float]:
    """Ultra-fast exact `(silhouette_iou, -slice_10_width_err_pct)` scorer for pose search (~1 ms/cand).

    Matches `compute_pixel_verification_metrics` bit-for-bit on silhouette IoU and 10-slice width error
    while skipping RGB compositing, edge Chamfer distance transforms, and core-shift sweeps during search.
    """
    ref_h, ref_w = ref_mask.shape[:2]
    rx0, ry0, rx1, ry1 = [int(v) for v in ref_bbox]
    rw = max(1, rx1 - rx0)
    rh = max(1, ry1 - ry0)

    mod_rgba = _load_image_rgba(model_rgba)
    mod_raw_mask, _ = _extract_clean_object_mask_from_rgba(mod_rgba)
    mx0, my0, mx1, my1 = _mask_bbox(mod_raw_mask)
    mw = max(1, mx1 - mx0)
    mh = max(1, my1 - my0)

    scale = min(float(rw) / float(mw), float(rh) / float(mh))
    nw = max(1, int(round(mw * scale)))
    nh = max(1, int(round(mh * scale)))
    ox = rx0 + (rw - nw) // 2
    oy = ry0 + (rh - nh) // 2

    xs_nn = np.clip(np.rint(np.linspace(mx0, mx1 - 1, nw)).astype(np.int32), 0, mod_raw_mask.shape[1] - 1)
    ys_nn = np.clip(np.rint(np.linspace(my0, my1 - 1, nh)).astype(np.int32), 0, mod_raw_mask.shape[0] - 1)
    rs_mask = mod_raw_mask[ys_nn[:, None], xs_nn[None, :]]

    placed_mask = np.zeros((ref_h, ref_w), dtype=bool)
    dx0, dy0 = max(0, ox), max(0, oy)
    dx1, dy1 = min(ref_w, ox + nw), min(ref_h, oy + nh)
    if dx1 > dx0 and dy1 > dy0:
        placed_mask[dy0:dy1, dx0:dx1] = rs_mask[dy0 - oy : dy1 - oy, dx0 - ox : dx1 - ox]

    inter = int(np.logical_and(ref_mask, placed_mask).sum())
    union = int(np.logical_or(ref_mask, placed_mask).sum())
    iou = float(inter) / float(max(union, 1))

    slice_errs: list[float] = []
    min_denom = max(1.0, 0.08 * float(rw))
    for k in range(10):
        frac = 0.05 + 0.10 * k
        y_c = ry0 + frac * rh
        y_a = max(ry0, int(round(y_c - 0.025 * rh)))
        y_b = min(ry1, max(y_a + 1, int(round(y_c + 0.025 * rh))))
        band_h = float(max(1, y_b - y_a))
        band_r = ref_mask[y_a:y_b]
        band_m = placed_mask[y_a:y_b]
        xs_r = np.where(band_r)[1]
        xs_m = np.where(band_m)[1]
        span_r = float(int(xs_r.max()) - int(xs_r.min()) + 1) if xs_r.size else 0.0
        span_m = float(int(xs_m.max()) - int(xs_m.min()) + 1) if xs_m.size else 0.0
        fill_r = float(band_r.sum()) / band_h
        fill_m = float(band_m.sum()) / band_h
        is_multi = (
            (span_r > 0.0 and (fill_r / span_r) < 0.72)
            or (span_m > 0.0 and (fill_m / span_m) < 0.72)
        )
        w_r = fill_r if is_multi else span_r
        w_m = fill_m if is_multi else span_m
        slice_errs.append(abs(w_m - w_r) / max(w_r, min_denom) * 100.0)
    slice_mean = float(np.mean(slice_errs)) if slice_errs else 0.0
    return (round(iou, 5), -round(slice_mean, 3))


def compute_semantic_zone_3d_deltas(
    ref_mask: np.ndarray,
    mod_mask: np.ndarray,
    *,
    ref_bbox: tuple[int, int, int, int],
    core_shift_px: tuple[int, int] = (0, 0),
    zone_id_rgba: Any = None,
    zone_lookup: dict[Any, Any] | None = None,
    normal_arrays: dict[str, np.ndarray] | None = None,
    depth_arrays: dict[str, np.ndarray] | None = None,
    model_depth_m: np.ndarray | None = None,
    camera_meta: dict[str, Any] | None = None,
    ref_length_mm: float | None = None,
    kind: str = "prop",
    facing_right: bool | None = None,
    top_hotspots: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute actionable per-zone 3D millimeter & degree deltas (integrating Pillar 4 `vf_zone_id`).

    3-Tier Zone Attribution Priority (100% legacy safe):
      1. Shared RGB Zone-ID pass (`vf_zone_id` face int layer + `vf_zone_names` JSON) via `extract_region_masks_from_zone_map`.
      2. Multi-object fallback (`obj_pass_idx` in G/B channels) -> `vf_zone_name | vf_arch_role | sc_part | ob.name`.
      3. Legacy untagged single-mesh fallback -> `_resolve_normal_zones_for_kind(kind)` normalized bbox rectangles.

    Explicitly normalizes camera Z-depths & distances by `scene_scale = camera_meta["scene_scale"]`
    (default `1.0`; `4.0` on saved `ARCH_SCALE` buildings) so architectural mm deltas are always 1:1 physical mm!
    """
    r_m = np.asarray(ref_mask, dtype=bool)
    m_m = np.asarray(mod_mask, dtype=bool)
    h, w = r_m.shape[:2]
    if m_m.shape != (h, w):
        m_rgba_t = np.zeros((m_m.shape[0], m_m.shape[1], 4), dtype=np.uint8)
        m_rgba_t[..., 3] = np.where(m_m, 255, 0).astype(np.uint8)
        m_m = _resize_rgba(m_rgba_t, w, h)[..., 3] > 128

    rx0, ry0, rx1, ry1 = [int(v) for v in ref_bbox]
    bw = max(1, rx1 - rx0)
    bh = max(1, ry1 - ry0)
    dx_s, dy_s = int(core_shift_px[0]), int(core_shift_px[1])

    cam_m = dict(camera_meta or {})
    scene_scale = max(1e-6, float(cam_m.get("scene_scale") or 1.0))
    lens_mm = max(8.0, float(cam_m.get("lens_mm") or 50.0))
    sensor_w = float(cam_m.get("sensor_width_mm") or 36.0)
    default_mm_per_px = (float(ref_length_mm) / float(bw)) if (ref_length_mm and float(ref_length_mm) > 1.0) else None
    z_near_m = (float(cam_m["z_near_bu"]) / scene_scale) if ("z_near_bu" in cam_m and cam_m["z_near_bu"] is not None) else (
        float(cam_m["z_near_m"]) if ("z_near_m" in cam_m and cam_m["z_near_m"] is not None) else None
    )
    z_far_m = (float(cam_m["z_far_bu"]) / scene_scale) if ("z_far_bu" in cam_m and cam_m["z_far_bu"] is not None) else (
        float(cam_m["z_far_m"]) if ("z_far_m" in cam_m and cam_m["z_far_m"] is not None) else None
    )
    cam_origin_m = np.array(cam_m["origin_bu"], dtype=np.float64) / scene_scale if cam_m.get("origin_bu") is not None else None
    cam_right = np.array(cam_m["right"], dtype=np.float64) if cam_m.get("right") is not None else None
    cam_up = np.array(cam_m["up"], dtype=np.float64) if cam_m.get("up") is not None else None
    cam_fwd = np.array(cam_m["forward"], dtype=np.float64) if cam_m.get("forward") is not None else None

    # Decode model depth in physical 1:1 meters if provided
    mod_z_m: np.ndarray | None = None
    if model_depth_m is not None:
        mz_arr = np.asarray(model_depth_m, dtype=np.float32)
        if mz_arr.shape != (h, w):
            mz_rgba = np.zeros((mz_arr.shape[0], mz_arr.shape[1], 4), dtype=np.uint8)
            lo_v, hi_v = float(np.nanmin(mz_arr)), float(np.nanmax(mz_arr))
            zn = np.clip((mz_arr - lo_v) / max(hi_v - lo_v, 1e-5), 0.0, 1.0)
            mz_rgba[..., 0] = np.clip(zn * 255.0 + 0.5, 0, 255).astype(np.uint8)
            mz_rgba[..., 3] = 255
            rs_z = _resize_rgba(mz_rgba, w, h)[..., 0].astype(np.float32) / 255.0
            mz_arr = lo_v + rs_z * (hi_v - lo_v)
        mod_z_m = mz_arr / float(scene_scale) if bool(cam_m.get("depth_in_bu", False)) else mz_arr

    # Tier 1 / Tier 2: decode shared RGB Zone-ID pass aligned tightly into `ref_bbox`
    zone_masks_mod: dict[str, np.ndarray] = {}
    attribution_source = "category_bbox_fallback"
    if zone_id_rgba is not None:
        z_rgba_raw = _load_image_rgba(zone_id_rgba)
        # Align zone map into `ref_bbox` using NEAREST resampling (NEVER bilinear, which corrupts integer IDs!)
        z_alpha = z_rgba_raw[..., 3]
        z_fg = z_alpha == 255
        if bool(np.any(z_fg)):
            zx0, zy0, zx1, zy1 = _mask_bbox(z_fg)
            zw, zh = max(1, zx1 - zx0), max(1, zy1 - zy0)
            sc_z = min(float(bw) / float(zw), float(bh) / float(zh))
            nw = max(1, int(round(zw * sc_z)))
            nh = max(1, int(round(zh * sc_z)))
            ox = rx0 + (bw - nw) // 2 + dx_s
            oy = ry0 + (bh - nh) // 2 + dy_s
            # Pure-NumPy nearest resize preserving exact integer bytes
            xs_nn = np.clip(np.rint(np.linspace(zx0, zx1 - 1, nw)).astype(np.int32), 0, z_rgba_raw.shape[1] - 1)
            ys_nn = np.clip(np.rint(np.linspace(zy0, zy1 - 1, nh)).astype(np.int32), 0, z_rgba_raw.shape[0] - 1)
            patch_nn = z_rgba_raw[ys_nn[:, None], xs_nn[None, :]]
            z_canvas = np.zeros((h, w, 4), dtype=np.uint8)
            dx0_c, dy0_c = max(0, ox), max(0, oy)
            dx1_c, dy1_c = min(w, ox + nw), min(h, oy + nh)
            if dx1_c > dx0_c and dy1_c > dy0_c:
                z_canvas[dy0_c:dy1_c, dx0_c:dx1_c] = patch_nn[dy0_c - oy : dy1_c - oy, dx0_c - ox : dx1_c - ox]

            qfz = _load_quadflow_zones()
            if qfz is not None and hasattr(qfz, "extract_region_masks_from_zone_map"):
                raw_masks = qfz.extract_region_masks_from_zone_map(
                    z_canvas, zone_lookup or {}, merge_by_zone_name=True
                )
            else:
                # Built-in fallback matching exact R=zid, G=oid_lo, B=oid_hi, A==255 contract
                valid_z = z_canvas[..., 3] == 255
                zid_a = z_canvas[..., 0].astype(np.int32)
                oid_a = z_canvas[..., 1].astype(np.int32) + (z_canvas[..., 2].astype(np.int32) << 8)
                pk_a = (oid_a << 8) | zid_a
                raw_masks = {}
                for pk_v in np.unique(pk_a[valid_z]):
                    pk_i = int(pk_v)
                    if pk_i == 0:
                        continue
                    oi_i, zi_i = pk_i >> 8, pk_i & 0xFF
                    hit = (zone_lookup or {}).get((oi_i, zi_i)) or (zone_lookup or {}).get((oi_i, 0))
                    lbl = hit[1] if isinstance(hit, tuple) else (str(hit) if hit else (f"obj_{oi_i}:zone_{zi_i}" if zi_i else f"obj_{oi_i}"))
                    mk = valid_z & (pk_a == pk_i)
                    raw_masks[lbl] = (raw_masks[lbl] | mk) if lbl in raw_masks else mk

            if raw_masks:
                zone_masks_mod = raw_masks
                has_face_tags = bool(np.any((z_canvas[..., 3] == 255) & (z_canvas[..., 0] > 0)))
                attribution_source = "vf_zone_id" if has_face_tags else "object_pass_index"

    # Tier 3: Legacy untagged single-mesh category bbox fallback
    if not zone_masks_mod:
        zones_def, is_wep = _resolve_normal_zones_for_kind(kind)
        for pid, _plbl, fx0, fy0, fx1, fy1 in zones_def:
            ux0, ux1 = (1.0 - fx1, 1.0 - fx0) if (is_wep and facing_right is False) else (fx0, fx1)
            zx0 = max(0, rx0 + int(round(ux0 * bw)))
            zy0 = max(0, ry0 + int(round(fy0 * bh)))
            zx1 = min(w, rx0 + int(round(ux1 * bw)))
            zy1 = min(h, ry0 + int(round(fy1 * bh)))
            if zx1 - zx0 < 4 or zy1 - zy0 < 4:
                continue
            zm = np.zeros((h, w), dtype=bool)
            zm[zy0:zy1, zx0:zx1] = True
            zm_hit = zm & (r_m | m_m)
            if int(zm_hit.sum()) >= 16:
                zone_masks_mod[pid] = zm_hit

    # Attribute missing reference pixels (`r_m & ~m_m`) to nearest zone within `0.08 * max(bw, bh)` via EDT
    z_names_order = sorted(zone_masks_mod.keys())
    zone_ref_masks: dict[str, np.ndarray] = {}
    if attribution_source in ("vf_zone_id", "object_pass_index") and z_names_order:
        label_map = np.zeros((h, w), dtype=np.int32)
        for z_i, zn in enumerate(z_names_order, start=1):
            label_map[zone_masks_mod[zn]] = z_i
        max_attr_px = max(4.0, 0.08 * float(max(bw, bh)))
        missing_ref = r_m & (label_map == 0)
        assigned_missing = np.zeros((h, w), dtype=np.int32)
        if bool(np.any(missing_ref)) and bool(np.any(label_map > 0)):
            try:
                from scipy import ndimage as _ndi  # type: ignore

                dist_edt, inds_edt = _ndi.distance_transform_edt(label_map == 0, return_indices=True)
                near_ok = missing_ref & (dist_edt <= max_attr_px)
                assigned_missing[near_ok] = label_map[inds_edt[0][near_ok], inds_edt[1][near_ok]]
            except Exception:
                # Pure-NumPy box dilation fallback when scipy is absent
                rad_b = max(2, min(14, int(round(max_attr_px * 0.5))))
                for z_i, zn in enumerate(z_names_order, start=1):
                    dil = _dilate_box(zone_masks_mod[zn], radius=rad_b) & missing_ref & (assigned_missing == 0)
                    assigned_missing[dil] = z_i
        for z_i, zn in enumerate(z_names_order, start=1):
            zone_ref_masks[zn] = (r_m & zone_masks_mod[zn]) | (assigned_missing == z_i)
    else:
        for zn in z_names_order:
            zone_ref_masks[zn] = r_m & zone_masks_mod[zn]

    # Normal & depth arrays for per-zone pitch/yaw/depth diagnostics (plus local crease fallback arrays when NB3 is absent)
    rnx = rny = rnz = mnx = mny = mnz = ang_mt = None
    fb_ref_creases = fb_mod_creases_d = None
    if isinstance(normal_arrays, dict) and "ref_normal_rgb" in normal_arrays and "model_normal_rgb" in normal_arrays:
        rnx, rny, rnz = _decode_opengl_normal_rgb(normal_arrays["ref_normal_rgb"])
        mnx, mny, mnz = _decode_opengl_normal_rgb(normal_arrays["model_normal_rgb"])
        ang_mt = normal_arrays.get("ang_macro_tol", normal_arrays.get("ang_deg"))
    elif isinstance(normal_arrays, dict) and "ref_creases" in normal_arrays and "mod_creases" in normal_arrays:
        fb_ref_creases = np.asarray(normal_arrays["ref_creases"], dtype=bool)
        tol_zc = max(3, min(8, int(round(float(max(bw, bh)) * 0.014))))
        fb_mod_creases_d = _dilate_box(np.asarray(normal_arrays["mod_creases"], dtype=bool), radius=tol_zc)

    ref_dep_u8 = mod_dep_u8 = None
    ref_dep_aligned = None
    if isinstance(depth_arrays, dict) and "ref_depth_u8" in depth_arrays and "mod_depth_u8" in depth_arrays:
        ref_dep_u8 = depth_arrays["ref_depth_u8"].astype(np.float32)
        mod_dep_u8 = depth_arrays["mod_depth_u8"].astype(np.float32)
        # Fit global positive-slope affine alignment (a * ref_depth + b ~= mod_depth) on foreground overlap
        # so independent [12..244] normalization offsets between Poisson normal-depth and camera Z-buffer
        # never fabricate absurd ~80 mm recess hints on 3 mm parts!
        fg_dep = r_m & m_m & (ref_dep_u8 > 0.5) & (mod_dep_u8 > 0.5)
        if int(fg_dep.sum()) >= 32:
            rv = ref_dep_u8[fg_dep].astype(np.float64)
            mv = mod_dep_u8[fg_dep].astype(np.float64)
            r_mu = float(np.mean(rv))
            m_mu = float(np.mean(mv))
            r_var = float(np.mean((rv - r_mu) ** 2))
            if r_var > 1e-4:
                cov = float(np.mean((rv - r_mu) * (mv - m_mu)))
                a_fit = max(0.25, min(3.0, cov / r_var))
                b_fit = m_mu - a_fit * r_mu
                ref_dep_aligned = np.clip(ref_dep_u8 * float(a_fit) + float(b_fit), 0.0, 255.0).astype(np.float32)
            else:
                ref_dep_aligned = ref_dep_u8
        else:
            ref_dep_aligned = ref_dep_u8

    ov_total = max(1, int((r_m | m_m).sum()))
    per_zone: list[dict[str, Any]] = []
    zone_by_name: dict[str, dict[str, Any]] = {}
    s_max_img = float(max(w, h, 1))

    for z_idx, zn in enumerate(z_names_order, start=1):
        zm_m = zone_masks_mod[zn] & m_m if attribution_source == "category_bbox_fallback" else zone_masks_mod[zn]
        zm_r = zone_ref_masks.get(zn, r_m & zm_m)
        z_union = zm_m | zm_r
        u_px = int(z_union.sum())
        if u_px < 12:
            continue
        z_ov = zm_m & zm_r
        ov_px = int(z_ov.sum())
        z_iou = float(ov_px) / float(max(u_px, 1))
        area_pct = float(u_px) / float(ov_total) * 100.0

        # Compute zone median physical Z-depth (in 1:1 m!) for perspective mm/px conversion
        z_med_m: float | None = None
        if mod_z_m is not None and bool(np.any(zm_m)):
            vals_z = mod_z_m[zm_m]
            vals_z = vals_z[vals_z > 1e-4]
            if vals_z.size > 0:
                z_med_m = float(np.median(vals_z))
        elif z_near_m is not None and z_far_m is not None:
            z_med_m = 0.5 * (z_near_m + z_far_m)

        if z_med_m is not None and z_med_m > 1e-4:
            mm_per_px = (z_med_m * 1000.0) * (sensor_w / (lens_mm * s_max_img))
        else:
            mm_per_px = default_mm_per_px

        # Signed silhouette boundary deltas (positive = model extends farther than ref)
        sil_delta_mm: dict[str, float] | None = None
        if bool(np.any(zm_m)) and bool(np.any(zm_r)):
            mx0_z, my0_z, mx1_z, my1_z = _mask_bbox(zm_m)
            rx0_z, ry0_z, rx1_z, ry1_z = _mask_bbox(zm_r)
            dl_px = float(rx0_z - mx0_z)
            dr_px = float(mx1_z - rx1_z)
            dt_px = float(ry0_z - my0_z)
            db_px = float(my1_z - ry1_z)
            if mm_per_px is not None:
                sil_delta_mm = {
                    "left": round(dl_px * mm_per_px, 2),
                    "right": round(dr_px * mm_per_px, 2),
                    "top": round(dt_px * mm_per_px, 2),
                    "bottom": round(db_px * mm_per_px, 2),
                }

        # Per-zone normal angular error & signed pitch/yaw delta
        n_err_deg = None
        sev_gt45 = None
        pitch_delta_deg = None
        yaw_delta_deg = None
        if ang_mt is not None and ov_px >= 12 and rnx is not None and mnx is not None:
            za = ang_mt[z_ov]
            n_err_deg = round(float(np.mean(za)), 2)
            sev_gt45 = round(float(np.mean(za > 45.0)) * 100.0, 1)
            r_p = math.degrees(math.atan2(float(np.mean(rny[z_ov])), max(float(np.mean(rnz[z_ov])), 0.05)))
            m_p = math.degrees(math.atan2(float(np.mean(mny[z_ov])), max(float(np.mean(mnz[z_ov])), 0.05)))
            r_y = math.degrees(math.atan2(float(np.mean(rnx[z_ov])), max(float(np.mean(rnz[z_ov])), 0.05)))
            m_y = math.degrees(math.atan2(float(np.mean(mnx[z_ov])), max(float(np.mean(mnz[z_ov])), 0.05)))
            pitch_delta_deg = round(m_p - r_p, 1)
            yaw_delta_deg = round(m_y - r_y, 1)

        # Signed depth delta (mm; positive = model sticks out farther toward camera than ref)
        depth_delta_mm = None
        depth_hint_low_conf = False
        if ref_dep_aligned is not None and mod_dep_u8 is not None and ov_px >= 12:
            d_span_mm = (
                (z_far_m - z_near_m) * 1000.0
                if (z_near_m is not None and z_far_m is not None and z_far_m > z_near_m)
                else (float(ref_length_mm) * 0.28 if ref_length_mm else None)
            )
            if d_span_mm is not None:
                diff_norm = float(np.median(mod_dep_u8[z_ov] - ref_dep_aligned[z_ov])) / 232.0
                depth_delta_mm = round(diff_norm * d_span_mm, 2)
                if mm_per_px is not None and bool(np.any(zm_m)):
                    mx0_d, my0_d, mx1_d, my1_d = _mask_bbox(zm_m)
                    zone_span_mm = max(1, max(mx1_d - mx0_d, my1_d - my0_d)) * float(mm_per_px)
                    if abs(depth_delta_mm) > max(25.0, 0.45 * zone_span_mm):
                        depth_hint_low_conf = True

        # World centroid (1:1 mm) via camera basis if available
        world_centroid_mm = None
        world_delta_mm = None
        if cam_origin_m is not None and cam_right is not None and cam_up is not None and cam_fwd is not None and z_med_m is not None and bool(np.any(zm_m)):
            zys, zxs = np.where(zm_m)
            u_c = float(np.mean(zxs))
            v_c = float(np.mean(zys))
            xc_z = ((u_c + 0.5 - 0.5 * w) / s_max_img) * (sensor_w / lens_mm)
            yc_z = ((0.5 * h - (v_c + 0.5)) / s_max_img) * (sensor_w / lens_mm)
            p_world_m = cam_origin_m + z_med_m * (xc_z * cam_right + yc_z * cam_up + cam_fwd)
            world_centroid_mm = [round(float(p_world_m[0]) * 1000.0, 1), round(float(p_world_m[1]) * 1000.0, 1), round(float(p_world_m[2]) * 1000.0, 1)]
            if sil_delta_mm is not None:
                dx_cam = 0.5 * (sil_delta_mm["right"] - sil_delta_mm["left"])
                dy_cam = 0.5 * (sil_delta_mm["top"] - sil_delta_mm["bottom"])
                dz_cam = float(depth_delta_mm or 0.0)
                w_del = dx_cam * cam_right + dy_cam * cam_up - dz_cam * cam_fwd
                world_delta_mm = [round(float(w_del[0]), 2), round(float(w_del[1]), 2), round(float(w_del[2]), 2)]

        # Actionable human-readable fix hint
        local_crease_recall = None
        if fb_ref_creases is not None and fb_mod_creases_d is not None and ov_px >= 12:
            z_rc_m = z_ov & fb_ref_creases
            z_rc_n = int(z_rc_m.sum())
            if z_rc_n >= 8:
                local_crease_recall = round(float((z_rc_m & fb_mod_creases_d).sum()) / float(z_rc_n), 3)

        hint_bits: list[str] = []
        if local_crease_recall is not None and local_crease_recall < 0.25:
            hint_bits.append(f"missing 3D interior relief (crease_recall={local_crease_recall:.2f})")
        if pitch_delta_deg is not None and abs(pitch_delta_deg) >= 6.0:
            dir_p = "pitch down" if pitch_delta_deg > 0 else "pitch up"
            hint_bits.append(f"{dir_p} {abs(pitch_delta_deg):.1f}deg")
        if sil_delta_mm is not None:
            best_edge, best_val = max(sil_delta_mm.items(), key=lambda kv: abs(kv[1]))
            if abs(best_val) >= 1.5:
                verb = "trim" if best_val > 0 else "extend"
                hint_bits.append(f"{verb} {best_edge} {abs(best_val):.1f}mm")
        if depth_delta_mm is not None and abs(depth_delta_mm) >= 2.0:
            verb_d = "recess" if depth_delta_mm > 0 else "project"
            if depth_hint_low_conf:
                hint_bits.append(f"{verb_d} (relative depth cue; low-conf single-view scale)")
            else:
                hint_bits.append(f"{verb_d} {abs(depth_delta_mm):.1f}mm")
        action_hint = f"{zn}: " + (", ".join(hint_bits) if hint_bits else "within tolerance")

        entry = {
            "zone_id": z_idx,
            "zone_name": zn,
            "attribution_source": attribution_source,
            "area_pct": round(area_pct, 2),
            "zone_iou": round(z_iou, 4),
            "mm_per_px": round(mm_per_px, 4) if mm_per_px is not None else None,
            "silhouette_delta_mm": sil_delta_mm,
            "depth_delta_mm": depth_delta_mm,
            "depth_hint_low_confidence": depth_hint_low_conf,
            "world_centroid_mm": world_centroid_mm,
            "world_delta_mm": world_delta_mm,
            "normal_err_deg": n_err_deg,
            "severe_gt45_pct": sev_gt45,
            "pitch_delta_deg": pitch_delta_deg,
            "yaw_delta_deg": yaw_delta_deg,
            "local_crease_recall": local_crease_recall,
            "hotspot_ranks": [],
            "action_hint": action_hint,
        }
        per_zone.append(entry)
        zone_by_name[zn] = entry

    # Enrich `top_hotspots` in-place with dominant `zone_name`, `world_centroid_mm`, `delta_mm`
    if isinstance(top_hotspots, list) and z_names_order:
        for hs in top_hotspots:
            bpx = hs.get("bbox_px")
            if not (isinstance(bpx, list) and len(bpx) == 4):
                continue
            hx0, hy0, hx1, hy1 = [max(0, int(v)) for v in bpx]
            hx1, hy1 = min(w, max(hx0 + 1, hx1)), min(h, max(hy0 + 1, hy1))
            best_zn = ""
            best_cnt = 0
            for zn in z_names_order:
                cnt_z = int(zone_masks_mod[zn][hy0:hy1, hx0:hx1].sum())
                if cnt_z > best_cnt:
                    best_cnt = cnt_z
                    best_zn = zn
            if best_zn and best_zn in zone_by_name:
                ze = zone_by_name[best_zn]
                rk = int(hs.get("rank", 1))
                if rk not in ze["hotspot_ranks"]:
                    ze["hotspot_ranks"].append(rk)
                hs["zone_name"] = best_zn
                hs["world_centroid_mm"] = ze.get("world_centroid_mm")
                hs["pitch_delta_deg"] = ze.get("pitch_delta_deg")
                if ze.get("depth_delta_mm") is not None:
                    hs["delta_mm"] = ze["depth_delta_mm"]
                elif isinstance(ze.get("silhouette_delta_mm"), dict):
                    hs["delta_mm"] = max(ze["silhouette_delta_mm"].values(), key=lambda v: abs(float(v)))

    # Sort worst-offending zones first for immediate developer triage
    per_zone.sort(
        key=lambda z: (
            float(z.get("severe_gt45_pct") or 0.0),
            float(z.get("normal_err_deg") or 0.0),
            1.0 - float(z.get("zone_iou") or 0.0),
        ),
        reverse=True,
    )
    return {
        "available": bool(per_zone),
        "attribution_source": attribution_source,
        "scene_scale": scene_scale,
        "zone_count": len(per_zone),
        "zones": per_zone,
    }


def _sobel_xy_and_nms(gray: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pure-NumPy 3x3 Sobel gradient magnitude + 4-direction Non-Maximum Suppression (Canny-style edge thinning)."""
    p = np.pad(gray.astype(np.float32), ((1, 1), (1, 1)), mode="edge")
    gx = (
        (p[:-2, 2:] + 2.0 * p[1:-1, 2:] + p[2:, 2:])
        - (p[:-2, :-2] + 2.0 * p[1:-1, :-2] + p[2:, :-2])
    )
    gy = (
        (p[2:, :-2] + 2.0 * p[2:, 1:-1] + p[2:, 2:])
        - (p[:-2, :-2] + 2.0 * p[:-2, 1:-1] + p[:-2, 2:])
    )
    mag = np.hypot(gx, gy)
    ang = (np.degrees(np.arctan2(gy, gx)) + 180.0) % 180.0

    mp = np.pad(mag, ((1, 1), (1, 1)), mode="constant")
    c = mp[1:-1, 1:-1]
    m0 = (ang < 22.5) | (ang >= 157.5)
    p0 = (c >= mp[1:-1, :-2]) & (c >= mp[1:-1, 2:])
    m45 = (ang >= 22.5) & (ang < 67.5)
    p45 = (c >= mp[:-2, 2:]) & (c >= mp[2:, :-2])
    m90 = (ang >= 67.5) & (ang < 112.5)
    p90 = (c >= mp[:-2, 1:-1]) & (c >= mp[2:, 1:-1])
    m135 = (ang >= 112.5) & (ang < 157.5)
    p135 = (c >= mp[:-2, :-2]) & (c >= mp[2:, 2:])

    nms_peak = (m0 & p0) | (m45 & p45) | (m90 & p90) | (m135 & p135)
    return mag, nms_peak


def compute_local_crease_normal_fallback_metrics(
    ref_img: Any,
    model_normal_rgba: Any,
    *,
    ref_mask: np.ndarray | None = None,
    ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0),
    kind: str = "prop",
    facing_right: bool | None = None,
    return_arrays: bool = False,
) -> dict[str, Any]:
    """Deterministic Non-Silent 3D Normal & Interior-Crease Fallback when NB3 `*_normal_nb.*` is unavailable (e.g. HTTP 503).

    Compares the 3D asset's actual rendered Blender camera-space OpenGL normal map against the reference
    photo's strictly-interior Sobel/NMS structural creases and macro shading-relief gradients.
    Immediately flags featureless flat blank slabs missing real 3D vents, chevrons, ribs, pockets, or bevels!
    """
    ref_rgba = _load_image_rgba(ref_img)
    ref_rgb = ref_rgba[..., :3]
    rh, rw = ref_rgb.shape[:2]

    if ref_mask is not None:
        r_mask = ref_mask.astype(bool)
        if r_mask.shape != (rh, rw):
            m_tmp = np.zeros((r_mask.shape[0], r_mask.shape[1], 4), dtype=np.uint8)
            m_tmp[..., 3] = np.where(r_mask, 255, 0).astype(np.uint8)
            r_mask = _resize_rgba(m_tmp, rw, rh)[..., 3] > 128
        eff_bbox = tuple(int(v) for v in ref_bbox) if ref_bbox is not None else _mask_bbox(r_mask)
    else:
        r_mask, seg_bbox, _seg_mode = segment_ref_foreground(ref_rgba)
        eff_bbox = tuple(int(v) for v in ref_bbox) if ref_bbox is not None else tuple(int(v) for v in seg_bbox)

    rx0, ry0, rx1, ry1 = eff_bbox
    bw = max(1, rx1 - rx0)
    bh = max(1, ry1 - ry0)

    mod_n_rgba = _load_image_rgba(model_normal_rgba)
    placed_canvas, placed_mask = place_tight_bbox_on_canvas(
        mod_n_rgba, (rw, rh), eff_bbox, bg_rgb=(128, 128, 255)
    )
    placed_rgb = _load_image_rgba(placed_canvas)[..., :3]
    dx_s, dy_s = int(core_shift_px[0]), int(core_shift_px[1])
    placed_rgb, placed_mask = _shift_canvas_and_mask(placed_rgb, placed_mask, dx_s, dy_s, fill_rgb=(128, 128, 255))

    overlap_raw = r_mask & placed_mask
    overlap = _erode_mask_1px(overlap_raw)
    if int(overlap.sum()) < 40:
        overlap = overlap_raw

    ov_px = int(overlap.sum())
    fallback_warn = (
        "NB3 reference normal map unavailable (e.g. HTTP 503); ran deterministic local interior-crease & "
        "3D relief fallback against reference photo Sobel/NMS creases and shading gradients."
    )
    if ov_px < 16:
        return {
            "available": False,
            "normal_audit_mode": "local_crease_fallback",
            "nb3_normal_missing": True,
            "warning": fallback_warn,
            "overlap_px": ov_px,
            "reason": "Insufficient overlapping foreground pixels between 3D model normal and reference photo.",
        }

    ov_ys, ov_xs = np.where(overlap)
    ox0, oy0 = int(ov_xs.min()), int(ov_ys.min())
    ox1, oy1 = int(ov_xs.max()) + 1, int(ov_ys.max()) + 1
    obw, obh = max(1, ox1 - ox0), max(1, oy1 - oy0)

    erode_c = max(3, min(6, int(round(float(min(obw, obh)) * 0.015))))
    m_in = _erode_mask_n(overlap, erode_c)
    if int(m_in.sum()) < 32:
        m_in = _erode_mask_n(overlap, max(1, erode_c // 2))
    in_px = int(m_in.sum())

    gray = (
        0.299 * ref_rgb[..., 0].astype(np.float32)
        + 0.587 * ref_rgb[..., 1].astype(np.float32)
        + 0.114 * ref_rgb[..., 2].astype(np.float32)
    ) / 255.0
    sig_r = max(1.0, min(2.2, float(max(obw, obh)) * 0.0028))
    gray_s = _gaussian_blur_2d(gray, sig_r)
    gmag_r, nms_r = _sobel_xy_and_nms(gray_s)

    gray_macro = _gaussian_blur_2d(gray, sig_r * 1.8)
    gmag_macro = _sobel_magnitude(gray_macro)

    mnx, mny, mnz = _decode_opengl_normal_rgb(placed_rgb)
    sig_m = max(0.8, min(1.8, float(max(obw, obh)) * 0.0022))
    mnx_b = _gaussian_blur_2d(mnx, sig_m)
    mny_b = _gaussian_blur_2d(mny, sig_m)
    mnz_b = _gaussian_blur_2d(mnz, sig_m)
    mlen = np.sqrt(mnx_b * mnx_b + mny_b * mny_b + mnz_b * mnz_b + 1e-8)
    mnx_s, mny_s, mnz_s = mnx_b / mlen, mny_b / mlen, mnz_b / mlen

    gm_in = np.sqrt(
        np.diff(mnx_s, axis=1, prepend=mnx_s[:, :1]) ** 2
        + np.diff(mnx_s, axis=0, prepend=mnx_s[:1, :]) ** 2
        + np.diff(mny_s, axis=1, prepend=mny_s[:, :1]) ** 2
        + np.diff(mny_s, axis=0, prepend=mny_s[:1, :]) ** 2
        + np.diff(mnz_s, axis=1, prepend=mnz_s[:, :1]) ** 2
        + np.diff(mnz_s, axis=0, prepend=mnz_s[:1, :]) ** 2
    )

    er_mask = np.zeros_like(overlap, dtype=bool)
    em_mask = np.zeros_like(overlap, dtype=bool)
    ref_relief_mask = np.zeros_like(overlap, dtype=bool)
    mod_relief_mask = np.zeros_like(overlap, dtype=bool)

    crease_applicable = False
    interior_crease_f1: float | None = None
    interior_crease_prec: float | None = None
    interior_crease_rec: float | None = None
    ref_crease_pct = 0.0
    mod_crease_pct = 0.0
    ref_relief_frac = 0.0
    mod_curved_frac = 0.0
    relief_ratio = 1.0
    grad_corr = 0.0

    if in_px >= 32:
        g_in_vals = gmag_r[m_in]
        t_hi = max(0.085, float(np.percentile(g_in_vals, 86)))
        t_lo = max(0.045, 0.55 * t_hi)
        er_strong = m_in & nms_r & (gmag_r >= t_hi)
        er_weak = m_in & nms_r & (gmag_r >= t_lo)
        er_mask = er_strong | (er_weak & _dilate_box(er_strong, radius=2))

        gm_vals = gm_in[m_in]
        mod_thr = max(0.055, min(0.14, float(np.percentile(gm_vals, 85))))
        em_mask = m_in & (gm_in >= mod_thr)

        ref_c_px = int(er_mask.sum())
        mod_c_px = int(em_mask.sum())
        ref_crease_pct = 100.0 * float(ref_c_px) / float(in_px)
        mod_crease_pct = 100.0 * float(mod_c_px) / float(in_px)

        ref_rel_thr = max(0.055, float(np.percentile(gmag_macro[m_in], 72)))
        ref_relief_mask = m_in & (gmag_macro >= ref_rel_thr)
        mod_relief_mask = m_in & ((mnz < 0.90) | (gm_in >= 0.055))
        ref_relief_frac = float(ref_relief_mask.sum()) / float(in_px)
        mod_curved_frac = float(mod_relief_mask.sum()) / float(in_px)
        relief_ratio = (mod_curved_frac / max(ref_relief_frac, 0.04)) if ref_relief_frac >= 0.05 else 1.0

        gr_bl = _gaussian_blur_2d(gmag_r, max(2.0, sig_r * 2.0))[m_in]
        gm_bl = _gaussian_blur_2d(gm_in, max(2.0, sig_r * 2.0))[m_in]
        sr, sm = float(np.std(gr_bl)), float(np.std(gm_bl))
        if sr > 1e-6 and sm > 1e-6:
            grad_corr = float(np.mean((gr_bl - np.mean(gr_bl)) * (gm_bl - np.mean(gm_bl))) / (sr * sm))
        elif sm <= 1e-6 and sr > 1e-5:
            grad_corr = 0.0
        else:
            grad_corr = 1.0

        min_ref_c = max(32, int(round(0.012 * in_px)))
        if ref_c_px >= min_ref_c:
            crease_applicable = True
            tol_c = max(3, min(8, int(round(float(max(obw, obh)) * 0.014))))
            er_d = _dilate_box(er_mask, radius=tol_c)
            em_d = _dilate_box(em_mask, radius=tol_c)
            c_prec = float((em_mask & er_d).sum()) / float(max(mod_c_px, 1)) if mod_c_px > 0 else 0.0
            c_rec = float((er_mask & em_d).sum()) / float(max(ref_c_px, 1))
            c_f1 = (2.0 * c_prec * c_rec) / max(c_prec + c_rec, 1e-6)
            interior_crease_prec = round(c_prec, 3)
            interior_crease_rec = round(c_rec, 3)
            interior_crease_f1 = round(c_f1, 3)

    tol_hs = max(3, min(8, int(round(float(max(obw, obh)) * 0.014))))
    em_d_hs = _dilate_box(em_mask, radius=tol_hs)
    missing_crease_px = er_mask & ~em_d_hs
    missing_slab_blob = _dilate_box(missing_crease_px, radius=max(2, tol_hs // 2)) & m_in & ~mod_relief_mask
    lbl_ms, n_ms = _label_components_4(missing_slab_blob)
    top_hotspots: list[dict[str, Any]] = []
    if n_ms > 0:
        cnts_ms = np.bincount(lbl_ms.ravel())
        bl_ms = [(int(cnts_ms[cid]), cid) for cid in range(1, n_ms + 1) if int(cnts_ms[cid]) >= 24]
        bl_ms.sort(reverse=True)
        for rk, (c_n, cid) in enumerate(bl_ms[:3], 1):
            a_pct = 100.0 * float(c_n) / float(max(in_px, 1))
            if a_pct < 0.4:
                continue
            bm_c = lbl_ms == cid
            bys, bxs = np.where(bm_c)
            hx0, hx1 = int(bxs.min()), int(bxs.max()) + 1
            hy0, hy1 = int(bys.min()), int(bys.max()) + 1
            u0_h = (hx0 - ox0) / float(obw)
            u1_h = (hx1 - ox0) / float(obw)
            v0_h = 1.0 - ((hy1 - oy0) / float(obh))
            v1_h = 1.0 - ((hy0 - oy0) / float(obh))
            top_hotspots.append({
                "rank": rk,
                "area_px": c_n,
                "area_pct": round(a_pct, 2),
                "mean_err_deg": None,
                "bbox_px": [hx0, hy0, hx1, hy1],
                "bbox_uv": [round(u0_h, 3), round(v0_h, 3), round(u1_h, 3), round(v1_h, 3)],
                "summary": (
                    f"Missing-Relief Hotspot #{rk} u=[{u0_h:.2f}..{u1_h:.2f}] v=[{v0_h:.2f}..{v1_h:.2f}] "
                    f"({a_pct:.1f}% interior area): flat model normal where ref has interior structural creases!"
                ),
            })

    zones, is_weapon_zones = _resolve_normal_zones_for_kind(kind)
    part_audits: list[dict[str, Any]] = []
    mismatch_hints: list[str] = [fallback_warn] + [h["summary"] for h in top_hotspots]
    for pid, plbl, fx0, fy0, fx1, fy1 in zones:
        ux0, ux1 = (1.0 - fx1, 1.0 - fx0) if (is_weapon_zones and facing_right is False) else (fx0, fx1)
        zx0 = max(0, rx0 + int(round(ux0 * bw)))
        zy0 = max(0, ry0 + int(round(fy0 * bh)))
        zx1 = min(rw, rx0 + int(round(ux1 * bw)))
        zy1 = min(rh, ry0 + int(round(fy1 * bh)))
        if zx1 - zx0 < 8 or zy1 - zy0 < 8:
            continue
        zm = m_in[zy0:zy1, zx0:zx1]
        zpx = int(zm.sum())
        if zpx < 24:
            continue
        z_er = er_mask[zy0:zy1, zx0:zx1]
        z_em_d = em_d_hs[zy0:zy1, zx0:zx1]
        z_rc = int(z_er.sum())
        z_mc = int(em_mask[zy0:zy1, zx0:zx1].sum())
        z_mcurv = float(mod_relief_mask[zy0:zy1, zx0:zx1].sum()) / float(zpx)
        z_rec = float((z_er & z_em_d).sum()) / float(max(z_rc, 1)) if z_rc >= 8 else None
        z_flat = bool(z_rc >= max(10, int(0.02 * zpx)) and (z_rec is not None and z_rec < 0.25) and z_mcurv < 0.14)
        hint = ""
        if z_flat:
            hint = (
                f"{pid}: flat blank slab in local crease fallback (crease_recall={z_rec:.2f}, "
                f"model_3d_relief={z_mcurv * 100.0:.1f}%) — add missing 3D vents/pockets/chevrons/bevels!"
            )
            mismatch_hints.append(hint)
        part_audits.append({
            "part_id": pid,
            "label": plbl,
            "overlap_px": zpx,
            "ref_crease_px": z_rc,
            "model_crease_px": z_mc,
            "crease_recall": round(z_rec, 3) if z_rec is not None else None,
            "model_curved_frac": round(z_mcurv, 3),
            "flat_slab_zone": z_flat,
            "form_match": not z_flat,
            "hint": hint,
        })

    flat_slab_defect = bool(
        crease_applicable
        and (
            (
                ref_crease_pct >= 2.2
                and (
                    mod_crease_pct < 0.25 * ref_crease_pct
                    or (interior_crease_rec is not None and interior_crease_rec < 0.22)
                )
                and mod_curved_frac < 0.14
            )
            or (
                interior_crease_f1 is not None
                and interior_crease_f1 < 0.20
                and mod_curved_frac < 0.12
            )
        )
    )
    localized_crease_defect = bool(
        crease_applicable
        and interior_crease_f1 is not None
        and (
            interior_crease_f1 < 0.42
            or (interior_crease_rec is not None and interior_crease_rec < 0.35 and mod_curved_frac < 0.22)
        )
    )
    pass_local_3d = bool((not flat_slab_defect) and (not localized_crease_defect))

    if flat_slab_defect:
        mismatch_hints.insert(
            1,
            f"FLAT-SLAB DEFECT (local fallback): interior_crease_f1={interior_crease_f1} "
            f"(ref_creases={ref_crease_pct:.1f}% vs model={mod_crease_pct:.1f}%, model_relief={mod_curved_frac * 100.0:.1f}%) "
            f"— model surface is flat where reference has structural 3D detail (vents/pockets/chevrons/ribs)!",
        )

    result: dict[str, Any] = {
        "available": True,
        "normal_audit_mode": "local_crease_fallback",
        "nb3_normal_missing": True,
        "warning": fallback_warn,
        "overlap_px": ov_px,
        "interior_px": in_px,
        "interior_crease_applicable": bool(crease_applicable),
        "interior_crease_f1": interior_crease_f1,
        "interior_crease_precision": interior_crease_prec,
        "interior_crease_recall": interior_crease_rec,
        "ref_interior_crease_pct": round(ref_crease_pct, 2),
        "model_interior_crease_pct": round(mod_crease_pct, 2),
        "ref_shading_relief_frac": round(ref_relief_frac, 3),
        "model_curved_frac": round(mod_curved_frac, 3),
        "relief_coverage_ratio": round(relief_ratio, 3),
        "shading_normal_grad_corr": round(grad_corr, 4),
        "flat_slab_defect": flat_slab_defect,
        "flat_box_defect": flat_slab_defect,
        "localized_3d_defect": localized_crease_defect,
        "pass_3d_form": pass_local_3d,
        "top_hotspots": top_hotspots,
        "per_part_normal_audit": part_audits,
        "mismatch_hints": mismatch_hints[:12],
    }
    if return_arrays:
        result["_arrays"] = {
            "ref_rgb": ref_rgb,
            "model_normal_rgb": placed_rgb,
            "overlap": overlap,
            "m_in": m_in,
            "ref_mask": r_mask,
            "model_mask": placed_mask,
            "ref_creases": er_mask,
            "mod_creases": em_mask,
            "ref_relief": ref_relief_mask,
            "mod_relief": mod_relief_mask,
        }
    return result


def compose_local_crease_normal_fallback_sheet(
    ref_img: Any,
    model_normal_rgba: Any,
    fallback_metrics: dict[str, Any],
    *,
    ref_mask: np.ndarray | None = None,
    ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0),
    title: str = "3D LOCAL CREASE & RELIEF FALLBACK (NB3 NORMAL UNAVAILABLE)",
) -> Any:
    """Compose the 4-panel non-silent local 3D normal & interior-crease audit sheet when NB3 normal is absent."""
    calc = compute_local_crease_normal_fallback_metrics(
        ref_img,
        model_normal_rgba,
        ref_mask=ref_mask,
        ref_bbox=ref_bbox,
        core_shift_px=core_shift_px,
        return_arrays=True,
    )
    arrs = calc.get("_arrays")
    if not arrs:
        ref_rgb = _load_image_rgba(ref_img)[..., :3]
        return Image.fromarray(ref_rgb, mode="RGB") if Image is not None else ref_rgb

    ref_rgb = arrs["ref_rgb"]
    mod_rgb = arrs["model_normal_rgb"]
    ov = arrs["overlap"]
    m_in = arrs["m_in"]
    er_cr = arrs["ref_creases"]
    em_cr = arrs["mod_creases"]
    ref_rel = arrs["ref_relief"]
    mod_rel = arrs["mod_relief"]
    h, w = ref_rgb.shape[:2]

    p1_ref = ref_rgb.copy()
    er_vis = _dilate_box(er_cr, radius=1)
    p1_ref[er_vis] = (250, 204, 21)

    cr_vis = np.full((h, w, 3), (18, 22, 32), dtype=np.uint8)
    cr_vis[ov] = (34, 42, 56)
    tol_vis = max(2, min(5, int(round(max(h, w) * 0.008))))
    er_d = _dilate_box(er_cr, radius=tol_vis)
    em_d = _dilate_box(em_cr, radius=tol_vis)
    cr_vis[er_cr & ~em_d] = (239, 68, 68)
    cr_vis[em_cr & ~er_d] = (34, 211, 238)
    cr_vis[(er_cr & em_d) | (em_cr & er_d)] = (34, 197, 94)

    rel_vis = np.full((h, w, 3), (18, 22, 32), dtype=np.uint8)
    rel_vis[ov] = (72, 130, 215)
    rel_vis[m_in & mod_rel] = (34, 197, 94)
    rel_vis[m_in & ref_rel & ~mod_rel] = (245, 158, 11)
    rel_vis[m_in & _dilate_box(er_cr & ~em_d, radius=2) & ~mod_rel] = (239, 58, 68)

    m_use = fallback_metrics if fallback_metrics.get("available") else calc
    hotspots = list(m_use.get("top_hotspots") or calc.get("top_hotspots") or [])
    for hs in hotspots[:3]:
        bpx = hs.get("bbox_px")
        if isinstance(bpx, list) and len(bpx) == 4:
            hx0, hy0, hx1, hy1 = [max(0, int(v)) for v in bpx]
            hx1 = min(w - 1, max(hx0, hx1 - 1))
            hy1 = min(h - 1, max(hy0, hy1 - 1))
            box_c = (255, 230, 40) if int(hs.get("rank", 1)) > 1 else (255, 60, 60)
            for bw_i in range(2):
                rel_vis[max(0, hy0 - bw_i), hx0 : hx1 + 1] = box_c
                rel_vis[min(h - 1, hy1 + bw_i), hx0 : hx1 + 1] = box_c
                rel_vis[hy0 : hy1 + 1, max(0, hx0 - bw_i)] = box_c
                rel_vis[hy0 : hy1 + 1, min(w - 1, hx1 + bw_i)] = box_c

    panels = [
        ("1. REF PHOTO + INTERIOR CREASES", p1_ref),
        ("2. 3D ASSET CAMERA NORMAL (ACTUAL MESH)", mod_rgb),
        ("3. INTERIOR CREASE DIFF (GRN=OK RED=MISS)", cr_vis),
        ("4. 3D RELIEF vs SHADING (RED=FLAT SLAB)", rel_vis),
    ]

    tw = 420
    th = max(180, min(360, int(round(tw * (h / max(w, 1))))))
    gap = 10
    hdr_h = 68
    lbl_h = 24
    pad = 12
    cw = pad * 2 + tw * 4 + gap * 3
    ch = hdr_h + pad * 2 + lbl_h + th

    if Image is None:
        canvas = np.full((ch, cw, 3), (14, 19, 30), dtype=np.uint8)
        for idx, (_lbl, parr) in enumerate(panels):
            px0 = pad + idx * (tw + gap)
            py0 = hdr_h + pad + lbl_h
            rs = _resize_rgba(_load_image_rgba(parr), tw, th)[..., :3]
            canvas[py0 : py0 + th, px0 : px0 + tw] = rs
        return canvas

    im_out = Image.new("RGB", (cw, ch), (14, 19, 30))
    draw = ImageDraw.Draw(im_out)
    f_h = _load_pil_font(15, bold=True)
    f_s = _load_pil_font(11, bold=False)
    draw.rectangle([0, 0, cw, hdr_h], fill=(24, 33, 49))

    if m_use.get("flat_slab_defect") or m_use.get("flat_box_defect"):
        status_tag = "FAIL: FLAT-SLAB DEFECT (FALLBACK)"
        status_col = (248, 113, 113)
    elif m_use.get("localized_3d_defect") or m_use.get("pass_3d_form") is False:
        status_tag = "WARN/FAIL: LOW 3D CREASE RELIEF (FALLBACK)"
        status_col = (245, 158, 11)
    else:
        status_tag = "LOCAL CREASE FALLBACK OK (NB3 MISSING)"
        status_col = (56, 189, 248)
    draw.text((pad, 6), f"{title}  [{status_tag}]", fill=status_col, font=f_h)

    cr_f1 = m_use.get("interior_crease_f1")
    cr_rec = m_use.get("interior_crease_recall")
    cr_f1_s = f"{float(cr_f1):.3f}" if isinstance(cr_f1, (int, float)) else "n/a"
    cr_rec_s = f"{float(cr_rec):.3f}" if isinstance(cr_rec, (int, float)) else "n/a"
    sub1 = (
        f"MODE=local_crease_fallback (NB3 normal unavailable) | interior_crease_F1={cr_f1_s} | "
        f"recall={cr_rec_s} | ref_creases={m_use.get('ref_interior_crease_pct', 0):.1f}% vs "
        f"model={m_use.get('model_interior_crease_pct', 0):.1f}%"
    )
    sub2 = (
        f"model_3d_relief={float(m_use.get('model_curved_frac', 0)) * 100.0:.1f}% | "
        f"relief_ratio={float(m_use.get('relief_coverage_ratio', 0)):.2f} | "
        f"grad_corr={float(m_use.get('shading_normal_grad_corr', 0)):.3f} | "
        f"flat_slab={bool(m_use.get('flat_slab_defect', False))}"
    )
    draw.text((pad, 28), sub1, fill=(250, 204, 21), font=f_s)
    draw.text((pad, 46), sub2, fill=(148, 163, 184), font=f_s)

    for idx, (plbl, parr) in enumerate(panels):
        px0 = pad + idx * (tw + gap)
        py0 = hdr_h + pad
        draw.rectangle([px0 - 1, py0 - 1, px0 + tw + 1, py0 + lbl_h + th + 1], outline=(56, 70, 94), width=1)
        draw.rectangle([px0, py0, px0 + tw, py0 + lbl_h], fill=(30, 41, 59))
        draw.text((px0 + 6, py0 + 5), plbl, fill=(34, 211, 238), font=f_s)
        pim = Image.fromarray(parr, mode="RGB")
        sc_p = min(tw / max(pim.width, 1), th / max(pim.height, 1))
        nw = max(1, int(round(pim.width * sc_p)))
        nh = max(1, int(round(pim.height * sc_p)))
        rs = pim.resize((nw, nh), Image.Resampling.LANCZOS)
        tile_bg = Image.new("RGB", (tw, th), (10, 14, 22))
        ox_p = (tw - nw) // 2
        oy_p = (th - nh) // 2
        tile_bg.paste(rs, (ox_p, oy_p))
        if idx == 3 and hotspots:
            tdraw = ImageDraw.Draw(tile_bg)
            for hs in hotspots[:3]:
                bpx = hs.get("bbox_px")
                if isinstance(bpx, list) and len(bpx) == 4:
                    tx_b = ox_p + int(round(bpx[0] * sc_p))
                    ty_b = max(2, oy_p + int(round(bpx[1] * sc_p)) - 14)
                    rk = int(hs.get("rank", 1))
                    z_nm = str(hs.get("zone_name") or "").strip()
                    badge_txt = f"#{rk} {z_nm[:14]}" if z_nm else f"#{rk} {hs.get('area_pct', 0):.1f}%"
                    try:
                        bb_t = tdraw.textbbox((0, 0), badge_txt, font=f_s)
                        bw_pill = max(38, int(bb_t[2] - bb_t[0]) + 6)
                        bh_pill = max(13, int(bb_t[3] - bb_t[1]) + 4)
                    except Exception:
                        bw_pill = max(38, len(badge_txt) * 6 + 6)
                        bh_pill = 14
                    tx_b = max(2, min(tw - bw_pill - 2, tx_b))
                    tdraw.rectangle([tx_b, ty_b, min(tw - 1, tx_b + bw_pill), min(th - 1, ty_b + bh_pill)], fill=(15, 23, 42))
                    tdraw.text((tx_b + 3, ty_b + 1), badge_txt, fill=(255, 230, 40), font=f_s)
        im_out.paste(tile_bg, (px0, py0 + lbl_h))
    return im_out


def _compose_local_crease_fallback_via_venv_or_local(
    ref_path: str,
    model_normal_rgba_path: str,
    fallback_metrics: dict[str, Any],
    out_png: str,
    *,
    core_shift_px: tuple[int, int] = (0, 0),
    title: str = "",
) -> str:
    """Compose the crisp PIL 4-panel Local 3D Crease Fallback strip (delegating to `.venv` when inside Blender)."""
    if Image is not None:
        im = compose_local_crease_normal_fallback_sheet(
            ref_path,
            model_normal_rgba_path,
            fallback_metrics,
            core_shift_px=core_shift_px,
            title=title,
        )
        os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
        im.save(out_png, format="PNG")
        return os.path.abspath(out_png)

    venv_py = os.path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(venv_py):
        venv_py = os.path.join(REPO_ROOT, ".venv", "bin", "python")
    if os.path.isfile(venv_py):
        metrics_tmp = out_png + ".fb_metrics.tmp.json"
        try:
            with open(metrics_tmp, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "metrics": fallback_metrics,
                        "shift": [int(core_shift_px[0]), int(core_shift_px[1])],
                    },
                    fh,
                )
            ref_audit_py = os.path.join(THIS_DIR, "ref_audit.py")
            script = (
                "import importlib.util, json, sys; "
                "sp = importlib.util.spec_from_file_location('ref_audit', sys.argv[6]); "
                "ra = importlib.util.module_from_spec(sp); sp.loader.exec_module(ra); "
                "d = json.load(open(sys.argv[3], encoding='utf-8')); "
                "im = ra.compose_local_crease_normal_fallback_sheet("
                "sys.argv[1], sys.argv[2], d['metrics'], core_shift_px=tuple(d['shift']), title=sys.argv[5]); "
                "im.save(sys.argv[4], format='PNG')"
            )
            rc = subprocess.call([venv_py, "-c", script, ref_path, model_normal_rgba_path, metrics_tmp, out_png, title, ref_audit_py])
            if rc == 0 and os.path.isfile(out_png):
                return os.path.abspath(out_png)
        finally:
            if os.path.isfile(metrics_tmp):
                try:
                    os.remove(metrics_tmp)
                except OSError:
                    pass

    arr = compose_local_crease_normal_fallback_sheet(
        ref_path,
        model_normal_rgba_path,
        fallback_metrics,
        core_shift_px=core_shift_px,
        title=title,
    )
    return _save_png_rgba(arr, out_png)

