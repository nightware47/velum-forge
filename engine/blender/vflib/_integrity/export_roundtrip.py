"""Zero-byte export guard, post-export round-trip verification & CLI entrypoint (`vflib._integrity.export_roundtrip`)."""
from __future__ import annotations

import json
import math
import os
import sys

from ._common import (
    BVHTree,
    Vector,
    _NATURE_CLOTH_ORGANIC_EXACT_TOKENS,
    _NATURE_CLOTH_ORGANIC_SUBSTRS,
    _ORGANIC_SURFACE_EXACT_TOKENS,
    _ORGANIC_SURFACE_SUBSTRS,
    _aabb_overlap,
    _arch_role,
    _bay_door_id,
    _bay_role,
    _build_site_ground_bvh,
    _bvh_from_island,
    _clip_poly_2d,
    _connected_islands_data,
    _dist_point_to_polyline,
    _dist_point_to_segment,
    _edge_dihedral_deg,
    _edge_uv_continuous,
    _faces_2d_overlap_ratio,
    _fit_plane_newell,
    _import_vflib_sibling,
    _infer_detail_class,
    _is_cad_brep_mesh,
    _is_exempt_organic_nature_or_cloth,
    _is_exterior_wall_candidate,
    _is_glass_face,
    _is_glass_island,
    _is_glass_material,
    _is_glass_or_neon_or_helper,
    _is_organic_or_deforming_surface,
    _is_point_strictly_inside_bvh,
    _is_wall_shell_candidate,
    _min_point_cloud_dist,
    _name_tokens,
    _ortho_basis_for_plane,
    _parse_meta_prop,
    _parse_points_2d_prop,
    _parse_points_prop,
    _parse_vec3_prop,
    _point_outside_aabb_dist,
    _poly_area_2d,
    _principal_xy_axes,
    _sample_ground_z_under,
    _split_identifier_tokens,
    _tri_metrics_bm,
    _world_bmesh,
    bmesh,
    bpy,
    core,
    ensure_positive_signed_volume,
    verify_socket_contact,
)

from .hard_surface import audit_mesh_topology_hygiene
from .materials_uv import audit_glass_material_separation, audit_single_material_per_object
from .seating_and_topo import (
    audit_cylinder_twist_and_circularity,
    audit_elongated_wrapped_faces,
    audit_flat_starburst_fans,
    audit_intra_mesh_clipping,
    audit_shell_rim_alignment_and_solidify,
)


def _discover_export_artifacts(target_path: str, fbx_path: str | None, glb_path: str | None) -> dict:
    """Resolve `.blend`, `.fbx`, `.glb`, and `asset_spec.json` paths from a directory or `.blend` file."""
    abs_t = os.path.abspath(target_path)
    spec: dict = {}
    if os.path.isdir(abs_t):
        asset_dir = abs_t
        spec_p = os.path.join(asset_dir, "asset_spec.json")
        if os.path.isfile(spec_p):
            try:
                with open(spec_p, encoding="utf-8-sig") as fh:
                    spec = json.load(fh)
            except Exception:
                spec = {}
        slug = str(spec.get("slug") or os.path.basename(asset_dir))
        blend_cand = os.path.join(asset_dir, f"{slug}.blend")
        if not os.path.isfile(blend_cand):
            blends = sorted(
                f for f in os.listdir(asset_dir)
                if f.lower().endswith(".blend") and not f.startswith(".")
            )
            blend_cand = os.path.join(asset_dir, blends[0]) if blends else ""
        blend_path = blend_cand if blend_cand and os.path.isfile(blend_cand) else None
    else:
        blend_path = abs_t if abs_t.lower().endswith(".blend") and os.path.isfile(abs_t) else None
        asset_dir = os.path.dirname(abs_t)
        spec_p = os.path.join(asset_dir, "asset_spec.json")
        if os.path.isfile(spec_p):
            try:
                with open(spec_p, encoding="utf-8-sig") as fh:
                    spec = json.load(fh)
            except Exception:
                spec = {}

    if fbx_path is None:
        fbx_cands: list[str] = []
        for sub in ("roblox", "export", ""):
            d = os.path.join(asset_dir, sub) if sub else asset_dir
            if os.path.isdir(d):
                for fn in sorted(os.listdir(d)):
                    if fn.lower().endswith(".fbx") and not fn.lower().endswith("_lod1.fbx"):
                        fbx_cands.append(os.path.join(d, fn))
        fbx_path = fbx_cands[0] if fbx_cands else None

    if glb_path is None:
        slug = str(spec.get("slug") or os.path.basename(asset_dir))
        root_glb = os.path.join(asset_dir, f"{slug}.glb")
        if os.path.isfile(root_glb):
            glb_path = root_glb
        else:
            glb_cands: list[str] = []
            for sub in ("", "roblox", "export"):
                d = os.path.join(asset_dir, sub) if sub else asset_dir
                if os.path.isdir(d):
                    for fn in sorted(os.listdir(d)):
                        if fn.lower().endswith(".glb"):
                            glb_cands.append(os.path.join(d, fn))
            glb_path = glb_cands[0] if glb_cands else None

    return {
        "asset_dir": asset_dir,
        "spec": spec,
        "blend_path": os.path.abspath(blend_path) if blend_path and os.path.isfile(blend_path) else None,
        "fbx_path": os.path.abspath(fbx_path) if fbx_path and os.path.isfile(fbx_path) else None,
        "glb_path": os.path.abspath(glb_path) if glb_path and os.path.isfile(glb_path) else None,
    }


_EXPORT_TEXTURE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".tga", ".exr", ".tif", ".tiff")


_EXPORT_MESH_EXTS = (".blend", ".fbx", ".glb")


def audit_export_file_sizes(
    asset_dir_or_blend: str | os.PathLike[str],
    *,
    fbx_path: str | os.PathLike[str] | None = None,
    glb_path: str | os.PathLike[str] | None = None,
    extra_files: list[str] | tuple[str, ...] | None = None,
) -> dict:
    """Universal zero-byte (`st_size == 0`) export & baked texture corruption guard.

    Verifies every discovered `.blend`, `.fbx`, `.glb`, and baked texture file under the asset's
    export/texture directories (plus any explicit `extra_files`) has `st_size > 0`, emitting hard
    errors for any 0-byte corrupted file caused by an interrupted bake/export or PSU crash.
    """
    target_str = os.fspath(asset_dir_or_blend)
    fbx_str = os.fspath(fbx_path) if fbx_path is not None else None
    glb_str = os.fspath(glb_path) if glb_path is not None else None
    disc = _discover_export_artifacts(target_str, fbx_str, glb_str)
    asset_dir = disc["asset_dir"]

    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(path_val: str | None, kind_label: str) -> None:
        if not path_val:
            return
        abs_p = os.path.abspath(path_val)
        if not os.path.isfile(abs_p):
            return
        key = os.path.normcase(abs_p)
        if key in seen:
            return
        seen.add(key)
        candidates.append((abs_p, kind_label))

    _add(disc["blend_path"], "blend")
    _add(disc["fbx_path"], "fbx")
    _add(disc["glb_path"], "glb")

    if asset_dir and os.path.isdir(asset_dir):
        tex_dirs: list[str] = []
        for sub in (
            "textures",
            "baked_textures",
            os.path.join("roblox", "textures"),
            os.path.join("export", "textures"),
            os.path.join("variants", "textures"),
        ):
            d = os.path.join(asset_dir, sub)
            if os.path.isdir(d):
                tex_dirs.append(d)
        try:
            for entry in sorted(os.listdir(asset_dir)):
                if entry.lower().startswith("textures_"):
                    d = os.path.join(asset_dir, entry)
                    if os.path.isdir(d):
                        tex_dirs.append(d)
        except OSError:
            pass
        for td in tex_dirs:
            for root, _dirs, files in os.walk(td):
                for fn in sorted(files):
                    if fn.lower().endswith(_EXPORT_TEXTURE_EXTS):
                        _add(os.path.join(root, fn), "baked texture")

        for sub in ("roblox", "export", "lods", "variants"):
            d = os.path.join(asset_dir, sub)
            if not os.path.isdir(d):
                continue
            try:
                for fn in sorted(os.listdir(d)):
                    fp = os.path.join(d, fn)
                    if not os.path.isfile(fp):
                        continue
                    low = fn.lower()
                    if low.endswith(_EXPORT_MESH_EXTS):
                        _add(fp, os.path.splitext(low)[1].lstrip("."))
                    elif low.endswith(_EXPORT_TEXTURE_EXTS):
                        _add(fp, "baked texture")
            except OSError:
                pass

    for ef in extra_files or ():
        if ef:
            low = str(ef).lower()
            lbl = "baked texture" if low.endswith(_EXPORT_TEXTURE_EXTS) else "export"
            _add(str(ef), lbl)

    checked: list[dict] = []
    zero_files: list[str] = []
    errors: list[str] = []
    for abs_p, kind_label in candidates:
        try:
            sz = int(os.stat(abs_p).st_size)
        except OSError as exc:
            errors.append(f"file-size-audit: unable to stat {kind_label} file '{abs_p}': {exc}")
            zero_files.append(abs_p)
            continue
        checked.append({"path": abs_p, "kind": kind_label, "size_bytes": sz})
        if sz <= 0:
            zero_files.append(abs_p)
            rel_label = os.path.relpath(abs_p, asset_dir) if asset_dir else abs_p
            errors.append(
                f"zero-byte (0 B) corrupted {kind_label} file detected (st_size == 0; possible interrupted bake/export or PSU crash): {rel_label}"
            )

    return {
        "pass": len(errors) == 0,
        "checked_count": len(checked),
        "checked_files": checked,
        "zero_byte_files": zero_files,
        "errors": errors,
    }


def _collect_scene_audit_stats(objs, *, require_uv: bool = True, area_scale: float = 1.0) -> dict:
    """Measure `zero_uv_faces`, `neg_vol_islands`, `non_manifold_edges`, `mixed_glass`, and `_src` names."""
    dg = bpy.context.evaluated_depsgraph_get()
    zero_uv = 0
    tiny_zero_uv = 0
    neg_vol = 0
    nm_edges = 0
    uv_missing_objs: list[str] = []
    zero_uv_objs: list[str] = []
    seen_data: set[int] = set()
    sig_3d_area = 1e-4 * max(1.0, float(area_scale))

    for ob in objs:
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            nm_edges += sum(1 for e in bm.edges if len(e.link_faces) > 2)

            _, isls = _connected_islands_data(bm)
            for isl in isls:
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                if len(ifaces) < 4:
                    continue
                if not all(len(e.link_faces) == 2 for f in ifaces for e in f.edges):
                    continue
                ref_p = ifaces[0].verts[0].co
                vol = 0.0
                for cf in ifaces:
                    vs = [v.co - ref_p for v in cf.verts]
                    v0 = vs[0]
                    for i in range(1, len(vs) - 1):
                        vol += float(v0.dot(vs[i].cross(vs[i + 1]))) / 6.0
                if vol < -1e-8:
                    neg_vol += 1

            if require_uv and len(bm.faces) >= 4:
                uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
                if uv_lay is None:
                    uv_missing_objs.append(ob.name)
                else:
                    obj_sig_zero = 0
                    obj_all_zero = 0
                    for f in bm.faces:
                        uvs = [lp[uv_lay].uv for lp in f.loops]
                        if len(uvs) < 3:
                            continue
                        ua = 0.0
                        for i in range(1, len(uvs) - 1):
                            ua += 0.5 * abs(
                                (uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y)
                                - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y)
                            )
                        if ua < 1e-12:
                            obj_all_zero += 1
                        # Significant non-sliver 3D face (>= 1 cm^2 in 1:1m space) with collapsed UV area (< 1e-10)
                        if float(f.calc_area()) >= sig_3d_area and ua < 1e-10:
                            obj_sig_zero += 1
                    tiny_zero_uv += obj_all_zero
                    pct_z = 100.0 * obj_all_zero / max(1, len(bm.faces))
                    if obj_sig_zero > 0:
                        zero_uv += obj_sig_zero
                        zero_uv_objs.append(f"{ob.name}({obj_sig_zero})")
                    elif obj_all_zero >= 25 and pct_z > 8.0:
                        zero_uv += obj_all_zero
                        zero_uv_objs.append(f"{ob.name}({obj_all_zero}/{len(bm.faces)})")
        finally:
            bm.free()

    mixed_glass = audit_glass_material_separation(objs)
    multi_materials = audit_single_material_per_object(objs, baked_only=True)
    src_suffixes = sorted(o.name for o in bpy.data.objects if o.name.endswith("_src"))
    return {
        "mesh_count": len(objs),
        "zero_uv_faces": int(zero_uv),
        "tiny_sliver_zero_uv": int(tiny_zero_uv),
        "zero_uv_objs": zero_uv_objs,
        "neg_vol_islands": int(neg_vol),
        "non_manifold_edges": int(nm_edges),
        "uv_missing_objs": uv_missing_objs,
        "mixed_glass": mixed_glass,
        "multi_materials": multi_materials,
        "src_suffixes": src_suffixes,
    }


def _verify_rigged_armatures_roundtrip(label: str, *, require_bay_rig: bool = False) -> tuple[dict, list[str]]:
    """Verify Armature scale=(1,1,1), deform bones, non-empty vertex groups, and t=0->t=1 keyframe delta."""
    errs: list[str] = []
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    info = {"armatures": len(arms), "details": []}
    if require_bay_rig and not arms:
        errs.append(f"{label}: missing Armature for rigged bay door!")
        return info, errs

    sc = bpy.context.scene
    all_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    for arm in arms:
        sc_ok = all(abs(float(x) - 1.0) <= 1e-3 for x in arm.scale)
        if not sc_ok:
            errs.append(f"{label}: Armature {arm.name} has unapplied scale {tuple(round(x, 4) for x in arm.scale)} != (1,1,1)")
        deform_bones = [b.name for b in arm.data.bones if b.use_deform] if arm.data else []
        if not deform_bones:
            errs.append(f"{label}: Armature {arm.name} has 0 deform bones")

        bound_meshes = [
            m for m in all_meshes
            if m.parent == arm or any(md.type == "ARMATURE" and md.object == arm for md in m.modifiers)
        ]
        if not bound_meshes:
            errs.append(f"{label}: Armature {arm.name} has 0 skinned child meshes")
        for bm_ob in bound_meshes:
            non_empty_vgs = 0
            for vg in bm_ob.vertex_groups:
                gi = vg.index
                if any(any(g.group == gi and g.weight > 1e-4 for g in v.groups) for v in bm_ob.data.vertices):
                    non_empty_vgs += 1
            if non_empty_vgs == 0:
                errs.append(f"{label}: skinned mesh {bm_ob.name} has 0 non-empty vertex groups")

        # Measure real pose delta between start & end frames across active action or NLA strips
        ad = getattr(arm, "animation_data", None)
        actions_to_test = []
        seen_acts: set[int] = set()
        if ad is not None:
            if ad.action is not None:
                seen_acts.add(ad.action.as_pointer())
                actions_to_test.append((ad.action, float(ad.action.frame_range[0]), float(ad.action.frame_range[1])))
            for tr in getattr(ad, "nla_tracks", ()):
                for st in getattr(tr, "strips", ()):
                    if st.action is not None and st.action.as_pointer() not in seen_acts:
                        seen_acts.add(st.action.as_pointer())
                        actions_to_test.append((st.action, float(st.frame_start), float(st.frame_end)))
        # Multi-armature FBX imports name each Armature's own takes `<ArmatureName>|<ActionName>`
        # while attaching the alphabetically first take to every Armature's `ad.action`.
        arm_prefix = f"{arm.name}|"
        for act in bpy.data.actions:
            if act.name.startswith(arm_prefix) and act.as_pointer() not in seen_acts:
                seen_acts.add(act.as_pointer())
                actions_to_test.append((act, float(act.frame_range[0]), float(act.frame_range[1])))

        max_delta = 0.0
        if actions_to_test and arm.pose:
            saved_act = ad.action if ad else None
            saved_use_nla = bool(ad.use_nla) if ad else False
            saved_frame = sc.frame_current
            try:
                for act, f0, f1 in actions_to_test:
                    if abs(f1 - f0) < 1e-4:
                        continue
                    ad.use_nla = False
                    ad.action = act
                    if hasattr(act, "slots") and len(act.slots) > 0 and hasattr(ad, "action_slot"):
                        try:
                            ad.action_slot = act.slots[0]
                        except Exception:
                            pass
                    sc.frame_set(int(round(f0)))
                    bpy.context.view_layer.update()
                    mats_0 = {pb.name: pb.matrix.copy() for pb in arm.pose.bones}
                    sc.frame_set(int(round(f1)))
                    bpy.context.view_layer.update()
                    for pb in arm.pose.bones:
                        m0 = mats_0.get(pb.name)
                        if m0 is None:
                            continue
                        d_pos = (pb.matrix.translation - m0.translation).length
                        d_rot = sum(abs(pb.matrix[r][c] - m0[r][c]) for r in range(3) for c in range(3))
                        max_delta = max(max_delta, float(d_pos), float(d_rot) * 0.1)
            finally:
                if ad is not None:
                    ad.action = saved_act
                    ad.use_nla = saved_use_nla
                sc.frame_set(saved_frame)
                bpy.context.view_layer.update()

        if max_delta <= 1e-3:
            errs.append(
                f"{label}: Armature {arm.name} has zero keyframe/pose delta across t=0->t=1 "
                f"(actions={len(actions_to_test)}, max_delta={max_delta:.5f})"
            )

        info["details"].append(
            {
                "name": arm.name,
                "deform_bones": len(deform_bones),
                "bound_meshes": [m.name for m in bound_meshes],
                "actions_checked": len(actions_to_test),
                "max_pose_delta": round(max_delta, 4),
            }
        )
    return info, errs


def _run_post_export_roundtrip_in_blender(
    asset_dir_or_blend: str,
    *,
    fbx_path: str | None = None,
    glb_path: str | None = None,
    ugc_type: str | None = None,
) -> dict:
    """In-Blender execution backend for `audit_post_export_roundtrip`."""
    disc = _discover_export_artifacts(asset_dir_or_blend, fbx_path, glb_path)
    spec = disc["spec"]
    kind = str(spec.get("kind") or "").strip().lower()
    eff_ugc_type = ugc_type or spec.get("ugc_type") or (spec.get("subcategory") if kind == "ugc" else None)
    is_building = (kind in ("building", "arch")) and not eff_ugc_type
    target_len = spec.get("target_length_m")

    errors: list[str] = []
    warnings: list[str] = []
    blend_stats: dict = {}
    fbx_stats: dict = {}
    glb_stats: dict = {}
    has_bay_rig = False

    # 0. Universal zero-byte (`st_size == 0`) export & baked texture corruption guard
    size_audit = audit_export_file_sizes(asset_dir_or_blend, fbx_path=fbx_path, glb_path=glb_path)
    errors.extend(size_audit["errors"])
    zero_set = {os.path.normcase(os.path.abspath(p)) for p in size_audit["zero_byte_files"]}
    checked_set = {os.path.normcase(os.path.abspath(c["path"])) for c in size_audit["checked_files"]}

    # 1. Inspect saved .blend
    if disc["blend_path"]:
        if os.path.normcase(os.path.abspath(disc["blend_path"])) in zero_set:
            blend_stats = {"zero_byte_corrupt": True, "size_bytes": 0}
        else:
            bpy.ops.wm.open_mainfile(filepath=disc["blend_path"])
            sc = bpy.context.scene
            sc_scale = core.get_scene_scale(sc)
            ws_count = len(bpy.data.workspaces)
            is_bldg_effective = is_building or (abs(sc_scale - core.ARCH_SCALE) < 0.05 and not eff_ugc_type)
            if is_bldg_effective:
                if abs(sc_scale - core.ARCH_SCALE) > 0.05:
                    errors.append(f"blend: vf_scene_scale={sc_scale} != {core.ARCH_SCALE} on building/arch .blend")
                if ws_count < 11:
                    errors.append(f"blend: workspace count={ws_count} < 11 Project Americas workspaces")
            elif eff_ugc_type or kind == "ugc":
                if abs(sc_scale - 1.0) > 0.05:
                    errors.append(f"blend: vf_scene_scale={sc_scale} != 1.0 (UGC must never receive 4x ARCH_SCALE!)")

            # Also verify every external texture image referenced by bpy.data.images on disk has st_size > 0
            for im in bpy.data.images:
                if getattr(im, "packed_file", None) is not None or not getattr(im, "filepath", ""):
                    continue
                try:
                    absp = os.path.abspath(bpy.path.abspath(im.filepath))
                except Exception:
                    continue
                norm_p = os.path.normcase(absp)
                if os.path.isfile(absp) and norm_p not in checked_set:
                    checked_set.add(norm_p)
                    try:
                        im_sz = int(os.stat(absp).st_size)
                    except OSError:
                        im_sz = 0
                    size_audit["checked_files"].append({"path": absp, "kind": "blend texture", "size_bytes": im_sz})
                    size_audit["checked_count"] = len(size_audit["checked_files"])
                    if im_sz <= 0:
                        zero_set.add(norm_p)
                        size_audit["zero_byte_files"].append(absp)
                        size_audit["pass"] = False
                        rel_lbl = os.path.relpath(absp, disc["asset_dir"]) if disc["asset_dir"] else absp
                        msg = (
                            f"zero-byte (0 B) corrupted blend texture file detected "
                            f"(st_size == 0; possible interrupted bake/export or PSU crash): {rel_lbl}"
                        )
                        size_audit["errors"].append(msg)
                        errors.append(msg)

            excluded = set()
            for col in bpy.data.collections:
                if col.name.endswith("_ref") or col.name in ("SC_Studio", "PreviewStudio", "QA_Studio") or col.name.startswith("EXPORT_") or col.name.endswith(("_LOD1", "_LOD2", "_LOD3")):
                    excluded.update(col.all_objects)
            blend_meshes = [o for o in sc.objects if o.type == "MESH" and o not in excluded and not o.hide_render]
            blend_stats = _collect_scene_audit_stats(blend_meshes, require_uv=False)
            blend_stats["vf_scene_scale"] = sc_scale
            blend_stats["workspaces"] = ws_count
            if blend_stats["src_suffixes"]:
                errors.append(f"blend: leftover _src object suffix(es): {blend_stats['src_suffixes'][:5]}")
            if blend_stats["neg_vol_islands"] > 0:
                errors.append(f"blend: {blend_stats['neg_vol_islands']} negative-volume inverted island(s)")
            if blend_stats["non_manifold_edges"] > 0:
                errors.append(f"blend: {blend_stats['non_manifold_edges']} non-manifold edge(s)")
            if blend_stats["zero_uv_faces"] > 0:
                errors.append(f"blend: {blend_stats['zero_uv_faces']} collapsed ZERO_UV face(s)")
            for mg in blend_stats["mixed_glass"]:
                errors.append(f"blend glass-separation-audit: {mg}")
            for mm in blend_stats.get("multi_materials") or ():
                errors.append(f"blend single-material-audit: {mm}")
            topo_res = audit_mesh_topology_hygiene(blend_meshes)
            blend_stats["topology_hygiene"] = topo_res.get("per_object", {})
            for te in topo_res.get("errors") or ():
                if is_building:
                    warnings.append(f"blend topology-hygiene-audit: {te}")
                else:
                    errors.append(f"blend topology-hygiene-audit: {te}")
            for tw in topo_res.get("warnings") or ():
                warnings.append(f"blend topology-hygiene-audit: {tw}")

            eff_blend_profile = "roblox-ugc" if (eff_ugc_type or kind == "ugc") else None
            _tier1_arch_roles = {
                "wall_shell", "door_frame", "window_frame", "portal_frame", "skylight_frame",
                "wall_vent", "plinth", "baseboard", "wainscot", "parapet_coping",
                "floor_slab", "ceiling_slab", "pilaster", "rooftop_hvac",
            }
            if is_bldg_effective:
                _b_tier1 = [
                    o for o in blend_meshes
                    if str(o.get("vf_arch_role") or "").strip().lower() in _tier1_arch_roles
                    or bool(o.get("vf_monolithic_frame")) or bool(o.get("vf_monolithic_shell"))
                    or bool(o.get("vf_is_wall_shell"))
                ]
                _b_props = [o for o in blend_meshes if o not in set(_b_tier1)]
            else:
                _b_tier1 = list(blend_meshes)
                _b_props = []

            intra_clip_viols = audit_intra_mesh_clipping(
                blend_meshes, profile=eff_blend_profile, is_building_scene=is_bldg_effective
            ) if blend_meshes else []
            blend_stats["intra_mesh_clipping"] = intra_clip_viols
            for ic in intra_clip_viols:
                errors.append(f"blend intra-mesh-clipping-audit: {ic}")

            elong_viols = audit_elongated_wrapped_faces(_b_tier1) if _b_tier1 else []
            blend_stats["elongated_faces"] = elong_viols
            for ef in elong_viols:
                errors.append(f"blend elongated-face-audit: {ef}")

            starburst_viols = audit_flat_starburst_fans(_b_tier1) if _b_tier1 else []
            blend_stats["starburst_fans"] = starburst_viols
            for sf in starburst_viols:
                errors.append(f"blend starburst-fan-audit: {sf}")

            rim_viols = audit_shell_rim_alignment_and_solidify(_b_tier1) if _b_tier1 else []
            blend_stats["shell_rim_alignment"] = rim_viols
            for rv in rim_viols:
                errors.append(f"blend shell-rim-alignment-audit: {rv}")

            cyl_viols = audit_cylinder_twist_and_circularity(_b_tier1) if _b_tier1 else []
            blend_stats["cylinder_twist"] = cyl_viols
            for cv in cyl_viols:
                errors.append(f"blend cylinder-twist-audit: {cv}")

            if _b_props:
                for p_viols, lbl in (
                    (audit_elongated_wrapped_faces(_b_props), "blend elongated-face-audit (interior prop)"),
                    (audit_flat_starburst_fans(_b_props), "blend starburst-fan-audit (interior prop)"),
                    (audit_shell_rim_alignment_and_solidify(_b_props), "blend shell-rim-alignment-audit (interior prop)"),
                    (audit_cylinder_twist_and_circularity(_b_props), "blend cylinder-twist-audit (interior prop)"),
                ):
                    for pv in p_viols:
                        warnings.append(f"{lbl}: {pv}")

            has_bay_rig = any(
                o.type == "ARMATURE"
                and (o.get("vf_bay_door_id") is not None or bool(o.get("vf_bay_door")) or "bay" in o.name.lower())
                for o in sc.objects
            )
    else:
        warnings.append("no .blend file found to audit")

    # Check manifest for expected animated bay doors & studsPerMeter scale
    fbx_spm = 4.0 if is_building else (1.0 / 0.28 if eff_ugc_type else 3.0)
    roblox_dir = os.path.join(disc["asset_dir"], "roblox")
    if os.path.isdir(roblox_dir):
        for fn in os.listdir(roblox_dir):
            if fn.endswith(".manifest.json"):
                try:
                    with open(os.path.join(roblox_dir, fn), encoding="utf-8-sig") as fh:
                        man = json.load(fh)
                    if man.get("bay_doors") or man.get("animated"):
                        has_bay_rig = True
                    if man.get("studsPerMeter"):
                        fbx_spm = float(man["studsPerMeter"])
                except Exception:
                    pass

    # 2. Re-import & audit .fbx
    if disc["fbx_path"]:
        if os.path.normcase(os.path.abspath(disc["fbx_path"])) in zero_set:
            fbx_stats = {"zero_byte_corrupt": True, "size_bytes": 0}
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.context.scene.unit_settings.scale_length = 1.0
            bpy.ops.import_scene.fbx(filepath=disc["fbx_path"])
            fbx_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
            fbx_stats = _collect_scene_audit_stats(fbx_meshes, require_uv=True, area_scale=fbx_spm * fbx_spm)
            if fbx_stats["src_suffixes"]:
                errors.append(f"fbx: leftover _src suffix(es): {fbx_stats['src_suffixes'][:5]}")
            if fbx_stats["uv_missing_objs"]:
                errors.append(f"fbx: missing UVMap on {fbx_stats['uv_missing_objs'][:5]}")
            if fbx_stats["zero_uv_faces"] > 0:
                errors.append(f"fbx: {fbx_stats['zero_uv_faces']} collapsed ZERO_UV face(s)")
            if fbx_stats["neg_vol_islands"] > 0:
                errors.append(f"fbx: {fbx_stats['neg_vol_islands']} negative-volume inverted island(s)")
            if fbx_stats["non_manifold_edges"] > 0:
                errors.append(f"fbx: {fbx_stats['non_manifold_edges']} non-manifold edge(s)")
            for mg in fbx_stats["mixed_glass"]:
                errors.append(f"fbx glass-separation-audit: {mg}")
            for mm in fbx_stats.get("multi_materials") or ():
                errors.append(f"fbx single-material-audit: {mm}")
            rig_info, rig_errs = _verify_rigged_armatures_roundtrip("fbx", require_bay_rig=has_bay_rig)
            fbx_stats["rig"] = rig_info
            errors.extend(rig_errs)
    else:
        warnings.append("no .fbx file found to audit")

    # 3. Re-import & audit .glb (1:1 m scale sanity check + topology + rig round-trip)
    if disc["glb_path"]:
        if os.path.normcase(os.path.abspath(disc["glb_path"])) in zero_set:
            glb_stats = {"zero_byte_corrupt": True, "size_bytes": 0}
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            core.import_glb_meters(disc["glb_path"])
            glb_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
            glb_stats = _collect_scene_audit_stats(glb_meshes, require_uv=True)
            lo, hi = core.world_bbox(glb_meshes)
            dims = hi - lo
            glb_stats["bbox_size_m"] = [round(float(dims.x), 4), round(float(dims.y), 4), round(float(dims.z), 4)]
            max_dim = max(float(dims.x), float(dims.y), float(dims.z))
            if target_len is not None:
                tl = float(target_len)
                if tl > 0.05 and (max_dim < tl * 0.25 or max_dim > tl * 4.0):
                    errors.append(
                        f"glb: 1:1m bbox max_dim={max_dim:.3f}m mismatches target_length_m={tl:.3f}m "
                        f"(possible 10x scale_length=0.1 export regression!)"
                    )
            elif eff_ugc_type and max_dim > 2.5:
                errors.append(f"glb: UGC 1:1m bbox max_dim={max_dim:.3f}m > 2.5m (not in meters!)")

            if glb_stats["src_suffixes"]:
                errors.append(f"glb: leftover _src suffix(es): {glb_stats['src_suffixes'][:5]}")
            if glb_stats["uv_missing_objs"]:
                errors.append(f"glb: missing UVMap on {glb_stats['uv_missing_objs'][:5]}")
            if glb_stats["zero_uv_faces"] > 0:
                errors.append(f"glb: {glb_stats['zero_uv_faces']} collapsed ZERO_UV face(s)")
            if glb_stats["neg_vol_islands"] > 0:
                errors.append(f"glb: {glb_stats['neg_vol_islands']} negative-volume inverted island(s)")
            if glb_stats["non_manifold_edges"] > 0:
                errors.append(f"glb: {glb_stats['non_manifold_edges']} non-manifold edge(s)")
            for mg in glb_stats["mixed_glass"]:
                errors.append(f"glb glass-separation-audit: {mg}")
            for mm in glb_stats.get("multi_materials") or ():
                errors.append(f"glb single-material-audit: {mm}")
            rig_info, rig_errs = _verify_rigged_armatures_roundtrip("glb", require_bay_rig=has_bay_rig)
            glb_stats["rig"] = rig_info
            errors.extend(rig_errs)
    else:
        warnings.append("no .glb file found to audit")

    if not disc["blend_path"] and not disc["fbx_path"] and not disc["glb_path"]:
        errors.append(f"no .blend, .fbx, or .glb artifacts found under {asset_dir_or_blend}")

    return {
        "ok": True,
        "pass": len(errors) == 0,
        "asset_dir": disc["asset_dir"],
        "blend_path": disc["blend_path"],
        "fbx_path": disc["fbx_path"],
        "glb_path": disc["glb_path"],
        "file_size_audit": size_audit,
        "blend": blend_stats,
        "fbx": fbx_stats,
        "glb": glb_stats,
        "errors": errors,
        "warnings": warnings,
    }


def audit_post_export_roundtrip(
    asset_dir_or_blend: str | os.PathLike[str],
    *,
    fbx_path: str | os.PathLike[str] | None = None,
    glb_path: str | os.PathLike[str] | None = None,
    ugc_type: str | None = None,
) -> dict:
    """Post-Export Round-Trip Verification (`vforge verify-export` backend).

    Audits saved `.blend` + re-imported `.fbx` & `.glb` (plus every baked texture file) for
    `st_size > 0` zero-byte corruption, ZERO_UV==0, NEG_VOL==0, non_manifold==0, 0 mixed
    glass+opaque meshes, 0 `_src` suffixes, `vf_scene_scale` + 11 workspaces for buildings,
    rigged bay door Armature/Bone/VertexGroup/Keyframe round-trip, and 1:1m GLB bbox sanity check.
    Runnable both inside Blender and from standalone Python.
    """
    target_str = os.fspath(asset_dir_or_blend)
    fbx_str = os.fspath(fbx_path) if fbx_path is not None else None
    glb_str = os.fspath(glb_path) if glb_path is not None else None

    if bpy is not None:
        return _run_post_export_roundtrip_in_blender(
            target_str, fbx_path=fbx_str, glb_path=glb_str, ugc_type=ugc_type
        )

    # Pure-Python pre-check: catch 0-byte export & texture corruption immediately without crashing Blender
    disc = _discover_export_artifacts(target_str, fbx_str, glb_str)
    size_audit = audit_export_file_sizes(target_str, fbx_path=fbx_str, glb_path=glb_str)
    zero_set = {os.path.normcase(os.path.abspath(p)) for p in size_audit["zero_byte_files"]}
    has_readable_3d = any(
        p and os.path.normcase(os.path.abspath(p)) not in zero_set
        for p in (disc["blend_path"], disc["fbx_path"], disc["glb_path"])
    )
    if not has_readable_3d:
        errs = list(size_audit["errors"])
        if not disc["blend_path"] and not disc["fbx_path"] and not disc["glb_path"]:
            errs.append(f"no .blend, .fbx, or .glb artifacts found under {asset_dir_or_blend}")
        return {
            "ok": True,
            "pass": False,
            "asset_dir": disc["asset_dir"],
            "blend_path": disc["blend_path"],
            "fbx_path": disc["fbx_path"],
            "glb_path": disc["glb_path"],
            "file_size_audit": size_audit,
            "blend": {"zero_byte_corrupt": True, "size_bytes": 0} if disc["blend_path"] and os.path.normcase(os.path.abspath(disc["blend_path"])) in zero_set else {},
            "fbx": {"zero_byte_corrupt": True, "size_bytes": 0} if disc["fbx_path"] and os.path.normcase(os.path.abspath(disc["fbx_path"])) in zero_set else {},
            "glb": {"zero_byte_corrupt": True, "size_bytes": 0} if disc["glb_path"] and os.path.normcase(os.path.abspath(disc["glb_path"])) in zero_set else {},
            "errors": errs,
            "warnings": [],
        }

    # Standalone Python execution: delegate safely into Blender via `safe_bake_runner.py`
    import subprocess
    import tempfile

    _facade_file = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "integrity.py")
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(_facade_file))))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from velum_forge import bake_guard, doctor

    blender_exe = doctor.find_blender_exe()
    if not blender_exe:
        return {
            "ok": False,
            "pass": False,
            "file_size_audit": size_audit,
            "errors": list(size_audit["errors"]) + ["Blender executable not found for post-export roundtrip verification"],
            "warnings": [],
        }

    fd, tmp_json = tempfile.mkstemp(prefix="vf_verify_export_", suffix=".json")
    os.close(fd)
    try:
        extra = ["--verify-export", target_str, "--out-json", tmp_json]
        if fbx_str:
            extra.extend(["--fbx", fbx_str])
        if glb_str:
            extra.extend(["--glb", glb_str])
        if ugc_type:
            extra.extend(["--ugc-type", str(ugc_type)])
        cmd = bake_guard.build_safe_blender_bake_cmd(blender_exe, _facade_file, extra_script_args=extra)
        env = bake_guard.build_safe_cycles_env(cooldown=0.0)
        cp = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            creationflags=bake_guard.windows_creationflags(),
        )
        if os.path.isfile(tmp_json) and os.path.getsize(tmp_json) > 0:
            with open(tmp_json, encoding="utf-8") as fh:
                return json.load(fh)
        return {
            "ok": False,
            "pass": False,
            "errors": [f"Blender verify-export exited {cp.returncode} without JSON output: {(cp.stderr or cp.stdout)[-400:]}"],
            "warnings": [],
        }
    finally:
        if os.path.isfile(tmp_json):
            try:
                os.remove(tmp_json)
            except OSError:
                pass


def _cli_main() -> int:
    import argparse

    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    p = argparse.ArgumentParser(description="Velum Forge Post-Export Round-Trip Verification (vflib.integrity)")
    p.add_argument("target", nargs="?", default=None, help="Asset directory or .blend file")
    p.add_argument("--verify-export", dest="verify_export", default=None, help="Asset directory or .blend file")
    p.add_argument("--fbx", default=None, help="Optional explicit .fbx path")
    p.add_argument("--glb", default=None, help="Optional explicit .glb path")
    p.add_argument("--ugc-type", default=None, help="Optional UGC subcategory")
    p.add_argument("--out-json", default=None, help="Optional file path to write JSON report")
    p.add_argument("--json", action="store_true", help="Print JSON report cleanly")
    args = p.parse_args(argv)

    target = args.verify_export or args.target
    if not target:
        p.error("target asset_dir_or_blend (or --verify-export) is required")

    res = audit_post_export_roundtrip(
        target, fbx_path=args.fbx, glb_path=args.glb, ugc_type=args.ugc_type
    )
    if args.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
        with open(args.out_json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=2)

    if args.json:
        print(json.dumps(res, indent=2), flush=True)
    else:
        status = "PASS" if res.get("pass") else "FAIL"
        print(
            f"[verify-export] {status} | errors={len(res.get('errors') or [])} "
            f"warnings={len(res.get('warnings') or [])} | glb={res.get('glb_path')} | fbx={res.get('fbx_path')}",
            flush=True,
        )
        for err in res.get("errors") or []:
            print(f"  [ERROR] {err}", flush=True)
        for warn in res.get("warnings") or []:
            print(f"  [WARN]  {warn}", flush=True)
    return 0 if res.get("pass") else 1
