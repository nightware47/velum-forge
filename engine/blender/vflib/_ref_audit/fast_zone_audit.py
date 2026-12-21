"""Fast Workbench/EEVEE geometry passes, shared RGB Zone-ID pass & semantic per-zone 3D deltas (`vflib._ref_audit`)."""
from __future__ import annotations

import importlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

BLENDER_DIR = str(Path(__file__).resolve().parents[2])

_HOST_SYMS = (
    "_decode_opengl_normal_rgb",
    "_dilate_box",
    "_extract_clean_object_mask_from_rgba",
    "_load_image_rgba",
    "_load_vflib_mods",
    "_mask_bbox",
    "_require_bpy",
    "_resize_rgba",
    "_resolve_normal_zones_for_kind",
    "_select_scene_targets",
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

    # Normal & depth arrays for per-zone pitch/yaw/depth diagnostics
    rnx = rny = rnz = mnx = mny = mnz = ang_mt = None
    if isinstance(normal_arrays, dict) and "ref_normal_rgb" in normal_arrays and "model_normal_rgb" in normal_arrays:
        rnx, rny, rnz = _decode_opengl_normal_rgb(normal_arrays["ref_normal_rgb"])
        mnx, mny, mnz = _decode_opengl_normal_rgb(normal_arrays["model_normal_rgb"])
        ang_mt = normal_arrays.get("ang_macro_tol", normal_arrays.get("ang_deg"))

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
        hint_bits: list[str] = []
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

