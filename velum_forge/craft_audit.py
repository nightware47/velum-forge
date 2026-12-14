"""Headless Blender Hard-Surface & Organic Craft Audit + Deterministic Auto-Repair (`velum_forge.craft_audit`).

Invoked via:
    blender --background --factory-startup --python craft_audit.py -- \\
        --asset-dir <dir> --out-json <path> [--blend <file.blend>] [--script <build_*.py>] [--autofix] [--bake-res 2048]

Layer 1 Craft Metrics (0 LLM tokens):
- Bevel & specular catch-edge coverage (flags exterior edges > 55 deg lacking bevels)
- Sliver triangle ratio (aspect ratio > 15:1) & non-planar quad warping (> 3 deg)
- Hard-edge / UV-seam alignment (prevents normal-bake dark seam artifacts)
- Texel density spread (P90/P10 px/m across mesh objects + per-part outliers)
- Weighted Normals / flat-panel shading hygiene

Layer 2 Deterministic Auto-Repair (`--autofix`, 0 LLM tokens):
- Signed-volume outward normal enforcement on closed manifolds
- Remove doubles (0.05 mm) & dissolve zero-area degenerate faces
- Root grounding snap to Z = 0.0000 m
- Auto-add WeightedNormal (keep_sharp=True) on beveled hard-surface meshes
- Auto-fix Non-Color colorspace on Roughness/Metallic/Normal texture nodes
"""
from __future__ import annotations

import argparse
import json
import math
import os
import runpy
import statistics
import sys
import time
import traceback
from pathlib import Path
from typing import Any


DATA_INPUTS = {
    "Roughness",
    "Metallic",
    "Normal",
    "Alpha",
    "Specular IOR Level",
    "Coat Weight",
    "Coat Roughness",
    "IOR",
}


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    p = argparse.ArgumentParser(description="Velum Forge Software Craft Audit & Auto-Repair")
    p.add_argument("--asset-dir", required=True)
    p.add_argument("--out-json", required=True)
    p.add_argument("--blend", default="")
    p.add_argument("--script", default="")
    p.add_argument("--bake-res", type=int, default=2048)
    p.add_argument("--autofix", action="store_true")
    return p.parse_args(argv)


def _signed_volume_fix(bm: Any, bmesh_mod: Any) -> bool:
    """Enforce outward normals via 3D signed volume on closed manifolds. Returns True if flipped."""
    if not bm.faces:
        return False
    # Only flip if mesh is substantially closed (<= 5% boundary edges)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    if len(bm.edges) == 0 or (boundary / len(bm.edges)) > 0.05:
        return False
    vol6 = 0.0
    for f in bm.faces:
        if len(f.verts) >= 3:
            v0 = f.verts[0].co
            for k in range(1, len(f.verts) - 1):
                vol6 += float(v0.dot(f.verts[k].co.cross(f.verts[k + 1].co)))
    if vol6 < -1e-9:
        bmesh_mod.ops.reverse_faces(bm, faces=bm.faces[:])
        return True
    return False


def _run_autofix(bpy: Any, bmesh: Any, blend_path: Path | None) -> list[str]:
    """Deterministically repair routine mesh & material hygiene defects with zero LLM turns."""
    repairs: list[str] = []
    mesh_objs = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_viewport]
    if not mesh_objs:
        return repairs

    flipped_objs = 0
    merged_verts_total = 0
    degen_removed_total = 0
    weighted_added = 0

    for ob in mesh_objs:
        bm = bmesh.new()
        try:
            bm.from_mesh(ob.data)
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()

            before_v = len(bm.verts)
            bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=0.00005)
            after_v = len(bm.verts)
            if after_v < before_v:
                merged_verts_total += before_v - after_v

            degen_faces = [f for f in bm.faces if f.calc_area() < 1e-9]
            if degen_faces:
                bmesh.ops.delete(bm, geom=degen_faces, context="FACES")
                degen_removed_total += len(degen_faces)

            if _signed_volume_fix(bm, bmesh):
                flipped_objs += 1

            # Check if object has sharp hard-surface edges and lacks WeightedNormal
            has_sharp_angles = any(
                len(e.link_faces) == 2 and e.calc_face_angle(0.0) > math.radians(40.0)
                for e in bm.edges
            )
            bm.to_mesh(ob.data)
            ob.data.update()

            if has_sharp_angles and not any(m.type == "WEIGHTED_NORMAL" for m in ob.modifiers):
                try:
                    mod = ob.modifiers.new(name="VelumWeightedNormal", type="WEIGHTED_NORMAL")
                    mod.keep_sharp = True
                    weighted_added += 1
                except Exception:
                    pass
        finally:
            bm.free()

    if flipped_objs:
        repairs.append(f"Flipped outward signed-volume normals on {flipped_objs} closed mesh(es)")
    if merged_verts_total:
        repairs.append(f"Merged {merged_verts_total} duplicate vertices (0.05mm tolerance)")
    if degen_removed_total:
        repairs.append(f"Removed {degen_removed_total} zero-area degenerate face(s)")
    if weighted_added:
        repairs.append(f"Added WeightedNormal (keep_sharp) to {weighted_added} hard-surface mesh(es)")

    # Snap asset grounding cleanly to Z = 0.0000 m if off by > 0.5 mm
    from mathutils import Vector

    min_z = float("inf")
    bpy.context.view_layer.update()
    for ob in mesh_objs:
        for corner in ob.bound_box:
            wco = ob.matrix_world @ Vector(corner)
            if wco.z < min_z:
                min_z = float(wco.z)
    if math.isfinite(min_z) and abs(min_z) > 0.0005 and abs(min_z) < 5.0:
        roots = [o for o in mesh_objs if o.parent is None]
        for r in roots:
            r.location.z -= min_z
        bpy.context.view_layer.update()
        repairs.append(f"Grounded asset to Z=0.0000m (shifted by {-min_z:+.4f}m)")

    # Fix sRGB vs Non-Color on data texture nodes
    fixed_colorspace = 0
    for mat in bpy.data.materials:
        if not mat or not mat.use_nodes or not mat.node_tree:
            continue
        for node in mat.node_tree.nodes:
            if node.type != "TEX_IMAGE" or node.image is None:
                continue
            out_sock = node.outputs.get("Color")
            if not out_sock:
                continue
            feeds_data = False
            for lk in out_sock.links:
                if lk.to_node.type in ("NORMAL_MAP", "BUMP", "DISPLACEMENT"):
                    feeds_data = True
                elif lk.to_node.type == "BSDF_PRINCIPLED" and lk.to_socket.name in DATA_INPUTS:
                    feeds_data = True
            if feeds_data and not node.image.colorspace_settings.is_data:
                try:
                    node.image.colorspace_settings.name = "Non-Color"
                    fixed_colorspace += 1
                except Exception:
                    pass
    if fixed_colorspace:
        repairs.append(f"Switched {fixed_colorspace} PBR data texture(s) to Non-Color colorspace")

    if blend_path and blend_path.is_file() and repairs:
        try:
            bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
            repairs.append(f"Saved auto-repaired scene to {blend_path.name}")
        except Exception:
            pass

    return repairs


def _audit_scene_craft(bpy: Any, bmesh: Any, bake_res: int = 2048) -> dict[str, Any]:
    """Run deterministic hard-surface & game-ready craft checks across all visible meshes."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    mesh_objs = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_viewport and not o.hide_render]

    total_tris = 0
    total_verts = 0
    total_hard_exterior_edges = 0
    total_unbeveled_razor_edges = 0
    total_sliver_tris = 0
    total_warped_quads = 0
    total_sharp_unseamed_edges = 0
    total_sharp_checked = 0
    total_curvature_poles = 0
    total_curvature_spikes = 0
    rest_edges_total = 0
    secondary_edges_total = 0
    tertiary_edges_total = 0

    part_texel_densities: list[tuple[str, float]] = []
    unbeveled_parts: list[dict[str, Any]] = []
    sliver_parts: list[dict[str, Any]] = []
    warped_parts: list[dict[str, Any]] = []
    seam_parts: list[dict[str, Any]] = []
    pole_parts: list[dict[str, Any]] = []
    spike_parts: list[dict[str, Any]] = []
    missing_wn_parts: list[str] = []

    for ob in mesh_objs:
        if ob.get("vf_razor_ok"):
            allow_razor = True
        else:
            allow_razor = False

        bm = bmesh.new()
        try:
            eval_ob = ob.evaluated_get(depsgraph)
            bm.from_object(eval_ob, depsgraph)
            bm.transform(ob.matrix_world)
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()

            v_cnt = len(bm.verts)
            f_cnt = len(bm.faces)
            if v_cnt == 0 or f_cnt == 0:
                continue
            total_verts += v_cnt

            # 1. Bevel & specular catch-edge audit (>55 deg edges lacking adjacent narrow bevel strip)
            obj_razor = 0
            obj_hard = 0
            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                e_len = e.calc_length()
                if e_len < 0.004:  # ignore tiny micro-detail < 4mm
                    continue
                ang = e.calc_face_angle(0.0)
                if ang > math.radians(55.0):
                    obj_hard += 1
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    # A beveled edge typically has at least one narrow adjacent strip face (< 8mm width)
                    # or angle <= 45 deg per bevel step. Sharp > 68 deg between two broad faces = razor edge!
                    w0 = f0.calc_area() / max(e_len, 1e-6)
                    w1 = f1.calc_area() / max(e_len, 1e-6)
                    if ang > math.radians(68.0) and min(w0, w1) > 0.008 and not allow_razor:
                        obj_razor += 1
            total_hard_exterior_edges += obj_hard
            total_unbeveled_razor_edges += obj_razor
            if obj_razor >= 4:
                unbeveled_parts.append({"part": ob.name, "razor_edges": obj_razor, "hard_edges": obj_hard})

            # 2. Quad non-planarity & triangle sliver ratio
            obj_warped = 0
            obj_slivers = 0
            for f in bm.faces:
                n_v = len(f.verts)
                total_tris += max(1, n_v - 2)
                if n_v == 4:
                    p0, p1, p2, p3 = (v.co for v in f.verts)
                    n1 = (p1 - p0).cross(p2 - p0)
                    n2 = (p2 - p0).cross(p3 - p0)
                    if n1.length > 1e-9 and n2.length > 1e-9:
                        cos_a = max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))
                        if math.degrees(math.acos(cos_a)) > 3.5:
                            obj_warped += 1
                # Evaluate triangle aspect ratio L_max / (2 * r_in)
                v0 = f.verts[0].co
                for k in range(1, n_v - 1):
                    a = (f.verts[k].co - v0).length
                    b = (f.verts[k + 1].co - f.verts[k].co).length
                    c = (v0 - f.verts[k + 1].co).length
                    l_max = max(a, b, c)
                    s = 0.5 * (a + b + c)
                    area = 0.5 * (f.verts[k].co - v0).cross(f.verts[k + 1].co - v0).length
                    if area > 1e-9 and s > 1e-9:
                        r_in = area / s
                        aspect = l_max / max(2.0 * r_in, 1e-9)
                        if aspect > 18.0 and l_max > 0.01:
                            obj_slivers += 1
            total_warped_quads += obj_warped
            total_sliver_tris += obj_slivers
            if obj_slivers >= 6:
                sliver_parts.append({"part": ob.name, "sliver_tris": obj_slivers})
            if obj_warped >= 4:
                warped_parts.append({"part": ob.name, "warped_quads": obj_warped})

            # 3. Hard-edge / UV-seam alignment & Texel Density
            uv_layer = bm.loops.layers.uv.active
            if uv_layer is not None:
                obj_sharp_unseamed = 0
                for e in bm.edges:
                    if len(e.link_faces) != 2:
                        continue
                    if not e.smooth or e.calc_face_angle(0.0) > math.radians(65.0):
                        total_sharp_checked += 1
                        # Check if UV coordinates split across the two adjacent faces
                        l0, l1 = e.link_loops[0], e.link_loops[1]
                        uv0_a = l0[uv_layer].uv
                        uv0_b = l0.link_loop_next[uv_layer].uv
                        uv1_a = l1[uv_layer].uv
                        uv1_b = l1.link_loop_next[uv_layer].uv
                        same_uv = (
                            ((uv0_a - uv1_a).length < 1e-4 and (uv0_b - uv1_b).length < 1e-4)
                            or ((uv0_a - uv1_b).length < 1e-4 and (uv0_b - uv1_a).length < 1e-4)
                        )
                        if same_uv and not e.seam and e.calc_length() > 0.01:
                            obj_sharp_unseamed += 1
                total_sharp_unseamed_edges += obj_sharp_unseamed
                if obj_sharp_unseamed >= 8:
                    seam_parts.append({"part": ob.name, "unseamed_sharp_edges": obj_sharp_unseamed})

                world_area_sum = 0.0
                uv_area_sum = 0.0
                for f in bm.faces:
                    wa = f.calc_area()
                    if wa <= 1e-9:
                        continue
                    uvs = [lp[uv_layer].uv for lp in f.loops]
                    ua = 0.5 * abs(
                        sum(
                            uvs[i].x * uvs[(i + 1) % len(uvs)].y - uvs[(i + 1) % len(uvs)].x * uvs[i].y
                            for i in range(len(uvs))
                        )
                    )
                    world_area_sum += wa
                    uv_area_sum += ua
                if world_area_sum > 1e-6 and uv_area_sum > 1e-8:
                    td = (math.sqrt(uv_area_sum) * float(bake_res)) / math.sqrt(world_area_sum)
                    part_texel_densities.append((ob.name, round(td, 1)))

            # 4. Weighted normal presence on hard-surface objects
            if obj_hard >= 8 and not any(m.type == "WEIGHTED_NORMAL" for m in ob.modifiers):
                missing_wn_parts.append(ob.name)

            # 5. No-Reference Pole-on-Curvature, Curvature Smoothness & 70/20/10 Detail Balance
            obj_poles = 0
            for v in bm.verts:
                val = len(v.link_edges)
                if val >= 6 and not v.is_boundary and len(v.link_faces) >= 4:
                    # Discrete angle deficit |2*pi - sum(corner_angles)| = Gaussian curvature proxy
                    ang_sum = 0.0
                    for lp in v.link_loops:
                        try:
                            ang_sum += lp.calc_angle()
                        except Exception:
                            pass
                    if abs((2.0 * math.pi) - ang_sum) > 0.45:
                        obj_poles += 1
            total_curvature_poles += obj_poles
            if obj_poles >= 6:
                pole_parts.append({"part": ob.name, "curvature_poles": obj_poles})

            obj_spikes = 0
            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                deg = math.degrees(e.calc_face_angle(0.0))
                if deg < 8.0:
                    rest_edges_total += 1
                elif deg <= 40.0:
                    secondary_edges_total += 1
                else:
                    tertiary_edges_total += 1
                # Detect localized curvature spikes on smooth-shaded edges (lumpy boolean/pinch)
                if e.smooth and deg > 52.0 and e.calc_length() > 0.008:
                    obj_spikes += 1
            total_curvature_spikes += obj_spikes
            if obj_spikes >= 6:
                spike_parts.append({"part": ob.name, "curvature_spikes": obj_spikes})
        finally:
            bm.free()

    unbeveled_parts.sort(key=lambda x: -x["razor_edges"])
    sliver_parts.sort(key=lambda x: -x["sliver_tris"])
    warped_parts.sort(key=lambda x: -x["warped_quads"])
    seam_parts.sort(key=lambda x: -x["unseamed_sharp_edges"])
    pole_parts.sort(key=lambda x: -x["curvature_poles"])
    spike_parts.sort(key=lambda x: -x["curvature_spikes"])

    total_classified_edges = max(1, rest_edges_total + secondary_edges_total + tertiary_edges_total)
    detail_balance = {
        "rest_pct": round(100.0 * rest_edges_total / total_classified_edges, 1),
        "secondary_pct": round(100.0 * secondary_edges_total / total_classified_edges, 1),
        "tertiary_pct": round(100.0 * tertiary_edges_total / total_classified_edges, 1),
    }

    bevel_coverage = 1.0
    if total_hard_exterior_edges > 0:
        bevel_coverage = round(
            max(0.0, 1.0 - (total_unbeveled_razor_edges / float(total_hard_exterior_edges))),
            3,
        )

    td_vals = sorted(v for _, v in part_texel_densities if v > 0)
    td_spread = 1.0
    td_median = 0.0
    td_outliers: list[dict[str, Any]] = []
    if len(td_vals) >= 2:
        td_median = round(statistics.median(td_vals), 1)
        p10 = td_vals[max(0, int(len(td_vals) * 0.1))]
        p90 = td_vals[min(len(td_vals) - 1, int(len(td_vals) * 0.9))]
        td_spread = round(p90 / max(p10, 1.0), 2)
        for name, td in part_texel_densities:
            if td_median > 0 and (td < td_median * 0.55 or td > td_median * 1.85):
                td_outliers.append({"part": name, "texel_density": td, "median": td_median})
        td_outliers.sort(key=lambda x: -abs(x["texel_density"] - x["median"]))

    return {
        "ok": True,
        "object_count": len(mesh_objs),
        "total_verts": total_verts,
        "total_tris": total_tris,
        "bevel_coverage": bevel_coverage,
        "unbeveled_razor_edges": total_unbeveled_razor_edges,
        "unbeveled_parts": unbeveled_parts[:6],
        "sliver_tris": total_sliver_tris,
        "sliver_parts": sliver_parts[:6],
        "warped_quads": total_warped_quads,
        "warped_parts": warped_parts[:6],
        "sharp_unseamed_edges": total_sharp_unseamed_edges,
        "seam_parts": seam_parts[:6],
        "texel_density_median": td_median,
        "texel_density_spread": td_spread,
        "texel_density_outliers": td_outliers[:6],
        "missing_weighted_normals": missing_wn_parts[:6],
        "curvature_poles": total_curvature_poles,
        "pole_parts": pole_parts[:6],
        "curvature_spikes": total_curvature_spikes,
        "spike_parts": spike_parts[:6],
        "detail_balance_70_20_10": detail_balance,
    }


def main(argv: list[str]) -> int:
    args = _parse_args(argv)
    import bpy  # type: ignore
    import bmesh  # type: ignore

    started = time.time()
    asset_dir = Path(args.asset_dir).resolve()
    out_json = Path(args.out_json).resolve()
    blend_path = Path(args.blend).resolve() if args.blend else None
    script_path = Path(args.script).resolve() if args.script else None

    try:
        if blend_path and blend_path.is_file():
            bpy.ops.wm.open_mainfile(filepath=str(blend_path))
        elif script_path and script_path.is_file():
            bpy.ops.wm.read_factory_settings(use_empty=True)
            if str(asset_dir) not in sys.path:
                sys.path.insert(0, str(asset_dir))
            prev_cwd = os.getcwd()
            os.chdir(str(asset_dir))
            try:
                runpy.run_path(str(script_path), run_name="__main__")
            finally:
                os.chdir(prev_cwd)
        else:
            raise FileNotFoundError("Neither --blend nor --script exists for craft audit.")

        repairs: list[str] = []
        if args.autofix:
            repairs = _run_autofix(bpy, bmesh, blend_path)

        audit = _audit_scene_craft(bpy, bmesh, bake_res=max(256, int(args.bake_res)))
        audit["repairs_applied"] = repairs
        audit["elapsed_ms"] = int((time.time() - started) * 1000)

        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(audit, indent=2), encoding="utf-8")
        print(json.dumps(audit))
        return 0
    except Exception:
        tb = traceback.format_exc()
        err = {"ok": False, "error": tb[-1200:], "elapsed_ms": int((time.time() - started) * 1000)}
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(err, indent=2), encoding="utf-8")
        print(json.dumps(err), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
