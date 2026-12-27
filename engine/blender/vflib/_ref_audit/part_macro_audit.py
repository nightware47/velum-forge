"""Per-part & close-up macro target filtering, zone-bbox cropping & `--all-parts` batch runner (`vflib._ref_audit`)."""
from __future__ import annotations

import fnmatch
import json
import os
import re
from pathlib import Path
from typing import Any

import numpy as np

_HOST_SYMS = (
    "_compose_4panel_via_venv_or_local",
    "_compose_local_crease_fallback_via_venv_or_local",
    "_compose_normal_4panel_via_venv_or_local",
    "_frame_pose_camera",
    "_get_scene_scale_safe",
    "_load_image_rgba",
    "_load_vflib_mods",
    "_require_bpy",
    "_select_scene_targets",
    "_shift_canvas_and_mask",
    "_targets_world_bbox",
    "compute_depth_verification_metrics",
    "compute_local_crease_normal_fallback_metrics",
    "compute_normal_verification_metrics",
    "compute_pixel_verification_metrics",
    "compute_semantic_zone_3d_deltas",
    "find_reference_depth_map",
    "find_reference_normal_map",
    "place_tight_bbox_on_canvas",
    "render_model_camera_depth_map",
    "render_model_camera_normal_map",
    "render_model_silhouette_fast",
    "render_model_zone_id_map",
    "segment_ref_foreground",
    "setup_product_verification_studio",
    "solve_reference_camera_pose",
)


def _bind_host(host_ns: dict[str, Any]) -> None:
    """Bind shared pure-Python/Blender helper references from `vflib.ref_audit`."""
    g = globals()
    for sym in _HOST_SYMS:
        if sym in host_ns:
            g[sym] = host_ns[sym]


def _parse_zone_ids_for_macro_part(ob: Any, macro_part: str) -> set[int]:
    """Return matching integer `vf_zone_id` values on `ob` for semantic tag `macro_part`."""
    mp_low = str(macro_part or "").strip().lower()
    if not mp_low:
        return set()
    znames_raw = ob.get("vf_zone_names")
    if znames_raw is None:
        return set()
    matching: set[int] = set()
    if isinstance(znames_raw, str):
        s = znames_raw.strip()
        if s.startswith("{"):
            try:
                zmap = json.loads(s)
                for k, v in zmap.items():
                    if mp_low in str(v).lower() or mp_low in str(k).lower():
                        try:
                            matching.add(int(k))
                        except (TypeError, ValueError):
                            pass
            except Exception:
                pass
        elif s.startswith("["):
            try:
                zlist = json.loads(s)
                for idx, v in enumerate(zlist):
                    if mp_low in str(v).lower():
                        matching.add(idx)
            except Exception:
                pass
        else:
            for idx, tok in enumerate(s.split(",")):
                if mp_low in tok.strip().lower():
                    matching.add(idx)
    elif isinstance(znames_raw, (list, tuple)):
        for idx, v in enumerate(znames_raw):
            if mp_low in str(v).lower():
                matching.add(idx)
    elif isinstance(znames_raw, dict):
        for k, v in znames_raw.items():
            if mp_low in str(v).lower() or mp_low in str(k).lower():
                try:
                    matching.add(int(k))
                except (TypeError, ValueError):
                    pass
    return matching


def _select_filtered_targets(
    base_targets: list[Any] | None = None,
    *,
    target_objects: str | list[str] | None = None,
    target_pattern: str = "",
    macro_part: str = "",
) -> list[Any]:
    """Filter scene mesh targets by explicit CSV names, fnmatch glob pattern, or semantic `macro_part` tag."""
    pool = list(base_targets) if base_targets is not None else _select_scene_targets()
    if not pool:
        return []

    filtered = list(pool)

    # 1. Explicit comma-separated object names (`--target-objects`)
    if target_objects:
        if isinstance(target_objects, str):
            wanted = [s.strip() for s in target_objects.split(",") if s.strip()]
        else:
            wanted = [str(s).strip() for s in target_objects if str(s).strip()]
        if wanted:
            w_exact = set(wanted)
            w_lower = {w.lower() for w in wanted}
            filtered = [o for o in filtered if o.name in w_exact or o.name.lower() in w_lower]

    # 2. Glob pattern (`--target-pattern`)
    pat = str(target_pattern or "").strip()
    if pat:
        pat_l = pat.lower()
        filtered = [
            o for o in filtered
            if fnmatch.fnmatchcase(o.name, pat) or fnmatch.fnmatchcase(o.name.lower(), pat_l)
        ]

    # 3. Semantic part/zone filter (`--macro-part`)
    mp = str(macro_part or "").strip().lower()
    if mp:
        mp_hits: list[Any] = []
        for o in filtered:
            role_s = str(o.get("vf_part_role") or o.get("vf_arch_role") or o.get("vf_subpart_role") or "").lower()
            if mp in role_s or mp in o.name.lower() or bool(_parse_zone_ids_for_macro_part(o, mp)):
                mp_hits.append(o)
        if mp_hits:
            filtered = mp_hits

    return filtered


def _compute_macro_part_world_bbox(targets: list[Any], macro_part: str = ""):
    """Compute exact world `(lo, hi)` of faces matching `macro_part` (`vf_zone_id`) or full `targets` AABB."""
    from mathutils import Vector  # type: ignore

    mp = str(macro_part or "").strip().lower()
    if mp:
        pts: list[Any] = []
        for ob in targets:
            me = getattr(ob, "data", None)
            if me is None:
                continue
            zids = _parse_zone_ids_for_macro_part(ob, mp)
            zid_attr = me.attributes.get("vf_zone_id") if hasattr(me, "attributes") else None
            if zids and zid_attr is not None:
                mw = ob.matrix_world
                for poly in me.polygons:
                    if poly.index < len(zid_attr.data) and int(zid_attr.data[poly.index].value) in zids:
                        for vi in poly.vertices:
                            pts.append(mw @ me.vertices[vi].co)
        if pts:
            lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
            hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
            return lo, hi
    return _targets_world_bbox(targets)


def _discover_part_references(
    base_dir: str,
    spec_data: dict[str, Any],
) -> list[dict[str, Any]]:
    """Collect `part_references` entries from `asset_spec.json`, `asset_brief.json`, and `reference_dossier.json`."""
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add_entry(raw: dict[str, Any]) -> None:
        pid = str(raw.get("part_id") or raw.get("macro_part") or raw.get("name") or "").strip()
        rp = str(raw.get("ref_path") or raw.get("path") or "").strip()
        if not rp:
            return
        if not os.path.isabs(rp):
            cand1 = os.path.join(base_dir, rp)
            cand2 = os.path.join(base_dir, "references", rp)
            rp = cand1 if os.path.isfile(cand1) else (cand2 if os.path.isfile(cand2) else cand1)
        if not os.path.isfile(rp):
            return
        key = (pid or Path(rp).stem).lower()
        if key in seen:
            return
        seen.add(key)
        entries.append(
            {
                "part_id": pid or Path(rp).stem,
                "target_objects": raw.get("target_objects") or "",
                "target_pattern": raw.get("target_pattern") or "",
                "macro_part": str(raw.get("macro_part") or pid or ""),
                "interior_elevation": bool(raw.get("interior_elevation", False)),
                "ref_path": os.path.abspath(rp),
                "role": str(raw.get("role") or "macro_part"),
                "camera": dict(raw.get("camera") or {}),
            }
        )

    for item in (spec_data.get("part_references") or []):
        if isinstance(item, dict):
            _add_entry(item)

    for json_cand in (
        os.path.join(base_dir, "asset_brief.json"),
        os.path.join(base_dir, "references", "reference_dossier.json"),
    ):
        if not os.path.isfile(json_cand):
            continue
        try:
            doc = json.loads(Path(json_cand).read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        for item in (doc.get("part_references") or []):
            if isinstance(item, dict):
                _add_entry(item)
        if isinstance(doc.get("part_refs"), dict):
            for pid, rp_val in doc["part_refs"].items():
                if isinstance(rp_val, str):
                    _add_entry({"part_id": str(pid), "macro_part": str(pid), "target_pattern": f"*{pid}*", "ref_path": rp_val})
                elif isinstance(rp_val, dict):
                    _add_entry({"part_id": str(pid), **rp_val})

    return entries


def _verify_single_reference_in_scene(
    sc: Any,
    base_targets: list[Any],
    *,
    ref_path: str,
    ref_index: int,
    out_dir: str,
    spec_path: str,
    spec_data: dict[str, Any],
    solve_pose: bool,
    update_spec: bool,
    samples: int,
    res: int,
    geometry_engine: str,
    enable_zone_deltas: bool,
    sheet_suffix: str = "",
    target_objects: str | list[str] | None = None,
    target_pattern: str = "",
    macro_part: str = "",
    interior_elevation: bool = False,
    pose_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run pose solve / render + normal/depth + semantic per-zone 3D deltas for one reference view (whole or macro part)."""
    bpy = _require_bpy()
    bake, core = _load_vflib_mods()
    from mathutils import Vector as _V3  # type: ignore

    refs_list = spec_data.get("references") or []
    ref_entry = dict(refs_list[ref_index]) if (0 <= ref_index < len(refs_list)) else {}
    init_pose = dict(ref_entry.get("camera") or {})
    if isinstance(pose_override, dict):
        init_pose.update({k: v for k, v in pose_override.items() if v is not None})
    ref_loadout_parts = [str(n) for n in (ref_entry.get("loadout_parts") or [])]
    ref_part_offsets = dict(ref_entry.get("part_offsets") or {})
    spec_kind = str(spec_data.get("kind") or "prop")
    target_len_m = float(spec_data.get("target_length_m") or 0.0)
    ref_length_mm: float | None = (target_len_m * 1000.0) if target_len_m > 1e-4 else None
    if ref_entry.get("loadout_length_m"):
        try:
            ll_m = float(ref_entry["loadout_length_m"])
            if ll_m > 1e-4:
                ref_length_mm = ll_m * 1000.0
        except Exception:
            pass
    ref_role = str(ref_entry.get("suggested_role") or ref_entry.get("view") or "")
    is_part_isolated = bool(target_objects or target_pattern or macro_part)

    # Snapshot object visibility + locations so `--all-refs` / `--all-parts` restores cleanly between views
    saved_vis: dict[str, tuple[bool, bool, tuple[float, float, float]]] = {}
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name in sc.objects:
            saved_vis[o.name] = (
                bool(o.hide_render),
                bool(o.hide_viewport),
                (float(o.location.x), float(o.location.y), float(o.location.z)),
            )

    targets = list(base_targets)
    try:
        if is_part_isolated:
            part_targets = _select_filtered_targets(
                base_targets,
                target_objects=target_objects,
                target_pattern=target_pattern,
                macro_part=macro_part,
            )
            if part_targets:
                targets = part_targets
                if not interior_elevation:
                    tset = {o.name for o in targets}
                    for o in bpy.data.objects:
                        if o.type == "MESH" and o.name in sc.objects:
                            o.hide_render = o.name not in tset
                            o.hide_viewport = o.name not in tset
                    bpy.context.view_layer.update()
        elif ref_loadout_parts:
            lset = set(ref_loadout_parts)
            for o in bpy.data.objects:
                if o.type == "MESH" and o.name in sc.objects:
                    o.hide_render = o.name not in lset
                    o.hide_viewport = o.name not in lset
            for oname, delta in ref_part_offsets.items():
                ob_o = bpy.data.objects.get(str(oname))
                if ob_o is not None and isinstance(delta, (list, tuple)) and len(delta) == 3:
                    ob_o.location = ob_o.location + _V3((float(delta[0]), float(delta[1]), float(delta[2])))
            bpy.context.view_layer.update()
            targets = [o for o in bpy.data.objects if o.type == "MESH" and o.name in lset and o.name in sc.objects] or targets

        sfx = f"_{sheet_suffix}" if sheet_suffix else ""
        model_rgba_png = os.path.join(out_dir, f"verify_ref_model_rgba{sfx}.png")
        pass_eng = "eevee" if geometry_engine in ("fast", "workbench", "eevee") else "cycles"
        macro_lo, macro_hi = _compute_macro_part_world_bbox(targets, macro_part=macro_part)
        if is_part_isolated:
            part_span_m = float((macro_hi - macro_lo).length)
            if part_span_m > 1e-4:
                ref_length_mm = part_span_m * 1000.0

        if solve_pose and not macro_part and not interior_elevation:
            res_solve = solve_reference_camera_pose(
                sc,
                targets,
                ref_path,
                init_pose=init_pose,
                samples=min(samples, 16),
                res=res,
                update_spec=update_spec,
                spec_path=spec_path,
                ref_index=ref_index,
                out_best_png=model_rgba_png,
                geometry_engine=geometry_engine,
            )
            pose = res_solve["pose"]
            metrics = res_solve["metrics"]
        else:
            lo, hi = macro_lo, macro_hi
            ref_rgba = _load_image_rgba(ref_path)
            rh, rw = ref_rgba.shape[:2]
            aspect = rw / max(rh, 1)
            rx = res if rw >= rh else max(128, int(round(res * aspect)))
            ry = res if rh > rw else max(128, int(round(res / max(aspect, 0.25))))
            default_lens = 30.0 if interior_elevation else (85.0 if macro_part else 50.0)
            default_dscale = 0.90 if interior_elevation else (1.15 if macro_part else 1.08)
            pose = {
                "lens_mm": float(init_pose.get("lens_mm", default_lens)),
                "azimuth_deg": float(init_pose.get("azimuth_deg", 30.0)),
                "elevation_deg": float(init_pose.get("elevation_deg", 12.0 if interior_elevation else 16.0)),
                "roll_deg": float(init_pose.get("roll_deg", 0.0)),
                "distance_scale": float(init_pose.get("distance_scale", default_dscale)),
            }
            if geometry_engine in ("fast", "workbench", "eevee"):
                fast_col = core.fresh_collection("VF_FastVerifyCam_ref")
                try:
                    cam_data = bpy.data.cameras.new("VF_VerifyRefCam")
                    cam = bpy.data.objects.new("VF_VerifyRefCam", cam_data)
                    fast_col.objects.link(cam)
                    _frame_pose_camera(cam, lo, hi, res_x=rx, res_y=ry, **pose)
                    if macro_part:
                        cam.data.clip_start = 0.002
                    elif interior_elevation:
                        cam.data.clip_start = max(0.02, min(0.25, float((hi - lo).length) * 0.04))
                    sc.render.resolution_x = rx
                    sc.render.resolution_y = ry
                    render_model_silhouette_fast(sc, cam, model_rgba_png, clay_preview=True)
                    metrics = compute_pixel_verification_metrics(
                        ref_path,
                        model_rgba_png,
                        ref_length_mm=ref_length_mm,
                        ref_role=ref_role,
                    )
                finally:
                    core.clear_collection(fast_col)
                    bpy.data.collections.remove(fast_col)
            else:
                studio_col, studio_world = setup_product_verification_studio(sc, lo, hi, white_bg=not interior_elevation)
                try:
                    cam_data = bpy.data.cameras.new("VF_VerifyRefCam")
                    cam = bpy.data.objects.new("VF_VerifyRefCam", cam_data)
                    studio_col.objects.link(cam)
                    sc.camera = cam
                    _frame_pose_camera(cam, lo, hi, res_x=rx, res_y=ry, **pose)
                    if macro_part:
                        cam.data.clip_start = 0.002
                    elif interior_elevation:
                        ld_int = bpy.data.lights.new("VF_InteriorElevFill", "POINT")
                        ld_int.energy = max(60.0, float((hi - lo).length) ** 2 * 18.0)
                        ld_int.shadow_soft_size = 0.65
                        l_ob = bpy.data.objects.new("VF_InteriorElevFill", ld_int)
                        l_ob.location = cam.location.copy()
                        studio_col.objects.link(l_ob)
                        cam.data.clip_start = max(0.02, min(0.25, float((hi - lo).length) * 0.04))
                    bake.enable_cycles_gpu(sc, use_denoising=True)
                    sc.cycles.samples = samples
                    sc.render.resolution_x = rx
                    sc.render.resolution_y = ry
                    sc.render.film_transparent = True
                    sc.render.image_settings.file_format = "PNG"
                    sc.render.image_settings.color_mode = "RGBA"
                    bake.render_still_safe(sc, model_rgba_png, cooldown=0.0)
                    metrics = compute_pixel_verification_metrics(
                        ref_path,
                        model_rgba_png,
                        ref_length_mm=ref_length_mm,
                        ref_role=ref_role,
                    )
                finally:
                    core.clear_collection(studio_col)
                    bpy.data.collections.remove(studio_col)
                    bpy.data.worlds.remove(studio_world)

        # 3D Asset Normal, Depth & Semantic Per-Zone 3D Delta Verification (v2.7 / v3.0 / v3.1 Non-Silent Fallback)
        ref_nrm_path = find_reference_normal_map(ref_path)
        ref_dep_path, ref_dep_src = find_reference_depth_map(ref_path, allow_integrated=True)
        has_nb3_normal = bool(ref_nrm_path is not None and ref_nrm_path.is_file())
        normal_audit: dict[str, Any] | None = None
        normal_audit_mode = "nb3_normal" if has_nb3_normal else "local_crease_fallback"
        audit_warnings: list[str] = []
        depth_audit: dict[str, Any] | None = None
        semantic_zone_deltas: dict[str, Any] | None = None
        normal_verify_png: str | None = None
        model_normal_png: str | None = None
        model_depth_png: str | None = None
        model_zone_png: str | None = None

        lo, hi = _compute_macro_part_world_bbox(targets, macro_part=macro_part)
        nrm_col = core.fresh_collection("VF_NormalVerifyCam_ref")
        try:
            cam_d = bpy.data.cameras.new("VF_NormalVerifyCam")
            cam_n = bpy.data.objects.new("VF_NormalVerifyCam", cam_d)
            nrm_col.objects.link(cam_n)
            ref_rgba_n = _load_image_rgba(ref_path)
            rh_n, rw_n = ref_rgba_n.shape[:2]
            asp_n = rw_n / max(rh_n, 1)
            rx_n = res if rw_n >= rh_n else max(128, int(round(res * asp_n)))
            ry_n = res if rh_n > rw_n else max(128, int(round(res / max(asp_n, 0.25))))
            _frame_pose_camera(cam_n, lo, hi, res_x=rx_n, res_y=ry_n, **pose)
            if macro_part:
                cam_n.data.clip_start = 0.002
            elif interior_elevation:
                cam_n.data.clip_start = max(0.02, min(0.25, float((hi - lo).length) * 0.04))
            sc.render.resolution_x = rx_n
            sc.render.resolution_y = ry_n

            c_shift = tuple(metrics.get("core_shift_px") or (0, 0))
            az_v = float(pose.get("azimuth_deg", 0.0)) % 360.0
            f_right = True if (45.0 <= az_v <= 135.0) else (False if (225.0 <= az_v <= 315.0) else None)
            depth_meta: dict[str, Any] = {}
            normal_arrays: dict[str, np.ndarray] | None = None
            depth_arrays: dict[str, np.ndarray] | None = None
            d_ref_for_sheet: str | None = None
            d_mod_for_sheet: str | None = None
            d_src_for_sheet = "integrated_from_nanobanana_normal"

            model_normal_png = os.path.join(out_dir, f"verify_ref_model_normal{sfx}.png")
            render_model_camera_normal_map(sc, cam_n, model_normal_png, samples=4, engine=pass_eng)

            if has_nb3_normal:
                model_depth_png = os.path.join(out_dir, f"verify_ref_model_depth{sfx}.png")
                render_model_camera_depth_map(
                    sc, cam_n, model_depth_png, targets=targets, samples=4, engine=pass_eng, out_meta=depth_meta
                )
                normal_audit = compute_normal_verification_metrics(
                    str(ref_nrm_path),
                    model_normal_png,
                    core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                    kind=spec_kind,
                    facing_right=f_right,
                    return_arrays=bool(enable_zone_deltas),
                )
                if isinstance(normal_audit, dict) and "_arrays" in normal_audit:
                    normal_arrays = normal_audit.pop("_arrays")

                if ref_dep_src in ("nanobanana", "local_onnx") and ref_dep_path is not None and ref_dep_path.is_file():
                    depth_audit = compute_depth_verification_metrics(
                        str(ref_dep_path),
                        model_depth_png,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        depth_source=ref_dep_src,
                        return_arrays=bool(enable_zone_deltas),
                    )
                    d_ref_for_sheet = str(ref_dep_path)
                    d_mod_for_sheet = model_depth_png
                    d_src_for_sheet = ref_dep_src
                else:
                    depth_audit = compute_depth_verification_metrics(
                        str(ref_nrm_path),
                        model_normal_png,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        depth_source="integrated_from_nanobanana_normal",
                        return_arrays=bool(enable_zone_deltas),
                    )
                    d_ref_for_sheet = str(ref_nrm_path)
                    d_mod_for_sheet = model_normal_png
                    d_src_for_sheet = "integrated_from_nanobanana_normal"
                if isinstance(depth_audit, dict) and "_arrays" in depth_audit:
                    depth_arrays = depth_audit.pop("_arrays")
            else:
                normal_audit = compute_local_crease_normal_fallback_metrics(
                    os.path.abspath(ref_path),
                    model_normal_png,
                    core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                    kind=spec_kind,
                    facing_right=f_right,
                    return_arrays=bool(enable_zone_deltas),
                )
                if isinstance(normal_audit, dict) and "_arrays" in normal_audit:
                    normal_arrays = normal_audit.pop("_arrays")
                if isinstance(normal_audit, dict) and normal_audit.get("warning"):
                    audit_warnings.append(str(normal_audit["warning"]))

            if enable_zone_deltas:
                if not depth_meta:
                    model_depth_png = os.path.join(out_dir, f"verify_ref_model_depth{sfx}.png")
                    try:
                        render_model_camera_depth_map(
                            sc, cam_n, model_depth_png, targets=targets, samples=2, engine=pass_eng, out_meta=depth_meta
                        )
                    except Exception:
                        pass
                model_zone_png = os.path.join(out_dir, f"verify_ref_model_zone_id{sfx}.png")
                try:
                    z_res = render_model_zone_id_map(sc, cam_n, targets, model_zone_png, engine=pass_eng)
                except Exception:
                    z_res = None
                    model_zone_png = None
                r_mask_z, r_bbox_z, _ = segment_ref_foreground(ref_path)
                r_bbox_z = tuple(int(v) for v in r_bbox_z)
                mod_rgba_z = _load_image_rgba(model_rgba_png)
                _, m_mask_z = place_tight_bbox_on_canvas(mod_rgba_z, (rw_n, rh_n), r_bbox_z)
                if int(c_shift[0]) != 0 or int(c_shift[1]) != 0:
                    _, m_mask_z = _shift_canvas_and_mask(
                        np.zeros((rh_n, rw_n, 3), dtype=np.uint8), m_mask_z, int(c_shift[0]), int(c_shift[1])
                    )
                semantic_zone_deltas = compute_semantic_zone_3d_deltas(
                    r_mask_z,
                    m_mask_z,
                    ref_bbox=r_bbox_z,
                    core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                    zone_id_rgba=model_zone_png if (z_res and z_res.get("ok")) else None,
                    zone_lookup=(z_res.get("zone_lookup") if isinstance(z_res, dict) else None),
                    normal_arrays=normal_arrays,
                    depth_arrays=depth_arrays,
                    camera_meta=depth_meta or {"scene_scale": _get_scene_scale_safe(sc)},
                    ref_length_mm=ref_length_mm,
                    kind=spec_kind,
                    facing_right=f_right,
                    top_hotspots=(normal_audit.get("top_hotspots") if isinstance(normal_audit, dict) else None),
                )
                metrics["semantic_zone_deltas"] = semantic_zone_deltas

            if has_nb3_normal and isinstance(normal_audit, dict):
                normal_verify_png = os.path.join(out_dir, f"normal_verification{sfx}.png")
                _compose_normal_4panel_via_venv_or_local(
                    str(ref_nrm_path),
                    model_normal_png,
                    normal_audit,
                    normal_verify_png,
                    core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                    title=f"3D ASSET NORMAL & DEPTH VERIFICATION — {os.path.basename(ref_path)}",
                    ref_depth_path=d_ref_for_sheet,
                    model_depth_rgba_path=d_mod_for_sheet,
                    depth_metrics=depth_audit,
                    depth_source=d_src_for_sheet,
                )
                metrics["normal_audit_mode"] = normal_audit_mode
                metrics["normal_audit"] = normal_audit
                metrics["depth_audit"] = depth_audit
            elif isinstance(normal_audit, dict) and model_normal_png:
                normal_verify_png = os.path.join(out_dir, f"normal_verification{sfx}.png")
                _compose_local_crease_fallback_via_venv_or_local(
                    os.path.abspath(ref_path),
                    model_normal_png,
                    normal_audit,
                    normal_verify_png,
                    core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                    title=f"3D LOCAL CREASE FALLBACK (NO NB3) — {os.path.basename(ref_path)}",
                )
                metrics["normal_audit_mode"] = normal_audit_mode
                metrics["normal_audit"] = normal_audit
                if audit_warnings:
                    metrics["warnings"] = list(audit_warnings)
        finally:
            core.clear_collection(nrm_col)
            bpy.data.collections.remove(nrm_col)

        verify_png = os.path.join(out_dir, f"pixel_verification{sfx}.png")
        _compose_4panel_via_venv_or_local(
            os.path.abspath(ref_path),
            model_rgba_png,
            metrics,
            verify_png,
            title=f"REFERENCE VERIFICATION — {os.path.basename(ref_path)}",
        )
        return {
            "ref_index": int(ref_index),
            "ref_path": os.path.abspath(ref_path),
            "target_objects": [o.name for o in targets],
            "macro_part": str(macro_part or ""),
            "interior_elevation": bool(interior_elevation),
            "geometry_engine": geometry_engine,
            "normal_audit_mode": normal_audit_mode,
            "warnings": audit_warnings,
            "model_rgba_path": os.path.abspath(model_rgba_png),
            "model_normal_path": os.path.abspath(model_normal_png) if model_normal_png else None,
            "model_depth_path": os.path.abspath(model_depth_png) if model_depth_png else None,
            "model_zone_id_path": os.path.abspath(model_zone_png) if model_zone_png else None,
            "pixel_verification_sheet": os.path.abspath(verify_png),
            "normal_verification_sheet": os.path.abspath(normal_verify_png) if normal_verify_png else None,
            "pose": pose,
            "metrics": metrics,
            "normal_audit": normal_audit,
            "depth_audit": depth_audit,
            "semantic_zone_deltas": semantic_zone_deltas,
        }
    finally:
        for oname, (h_ren, h_vp, loc_t) in saved_vis.items():
            ob_r = bpy.data.objects.get(oname)
            if ob_r is not None:
                ob_r.hide_render = h_ren
                ob_r.hide_viewport = h_vp
                ob_r.location = _V3(loc_t)
        bpy.context.view_layer.update()


def _run_all_parts_verification(
    sc: Any,
    all_scene_targets: list[Any],
    *,
    base_dir: str,
    out_dir: str,
    spec_path: str,
    spec_data: dict[str, Any],
    solve_pose: bool,
    samples: int,
    res: int,
    geometry_engine: str,
    enable_zone_deltas: bool,
    interior_elevation: bool = False,
) -> dict[str, Any] | None:
    """Batch-verify every `part_references` entry in one Blender launch & update `qa_report.json`."""
    part_refs = _discover_part_references(base_dir, spec_data)
    if not part_refs:
        return None
    per_part_reports: list[dict[str, Any]] = []
    for idx_p, pref in enumerate(part_refs):
        pid = str(pref.get("part_id") or f"part_{idx_p:02d}")
        safe_pid = re.sub(r"[^a-zA-Z0-9_-]+", "_", pid).strip("_") or f"part_{idx_p:02d}"
        rep_p = _verify_single_reference_in_scene(
            sc,
            all_scene_targets,
            ref_path=str(pref["ref_path"]),
            ref_index=idx_p,
            out_dir=out_dir,
            spec_path=spec_path,
            spec_data=spec_data,
            solve_pose=bool(solve_pose),
            update_spec=False,
            samples=int(samples),
            res=int(res),
            geometry_engine=geometry_engine,
            enable_zone_deltas=bool(enable_zone_deltas),
            sheet_suffix=f"part_{safe_pid}",
            target_objects=pref.get("target_objects") or "",
            target_pattern=str(pref.get("target_pattern") or ""),
            macro_part=str(pref.get("macro_part") or pid),
            interior_elevation=bool(pref.get("interior_elevation") or interior_elevation),
            pose_override=pref.get("camera") or None,
        )
        rep_p["part_id"] = pid
        per_part_reports.append(rep_p)

    parts_report = {
        "all_parts": True,
        "count": len(per_part_reports),
        "per_part": per_part_reports,
    }
    parts_rep_path = os.path.join(out_dir, "ref_verify_parts_report.json")
    Path(parts_rep_path).write_text(json.dumps(parts_report, indent=2) + "\n", encoding="utf-8", newline="\n")

    qa_p = os.path.join(out_dir, "qa_report.json")
    if os.path.isfile(qa_p):
        try:
            qa_doc = json.loads(Path(qa_p).read_text(encoding="utf-8-sig"))
            if isinstance(qa_doc, dict):
                ra_blk = dict(qa_doc.get("reference_audit") or {})
                ra_blk["per_part"] = [
                    {
                        "part_id": r.get("part_id"),
                        "ref_path": r.get("ref_path"),
                        "target_objects": r.get("target_objects"),
                        "silhouette_iou": (r.get("metrics") or {}).get("silhouette_iou"),
                        "slice_10_width_err_pct": (r.get("metrics") or {}).get("slice_10_width_err_pct"),
                        "pixel_verification_sheet": r.get("pixel_verification_sheet"),
                        "normal_verification_sheet": r.get("normal_verification_sheet"),
                    }
                    for r in per_part_reports
                ]
                qa_doc["reference_audit"] = ra_blk
                Path(qa_p).write_text(json.dumps(qa_doc, indent=2) + "\n", encoding="utf-8", newline="\n")
        except Exception:
            pass
    return parts_report
