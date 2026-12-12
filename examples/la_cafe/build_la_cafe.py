"""Master Velum Forge Stage 2/3 Orchestrator for La Cafe (Miami Beach Art Deco Corner Cafe).

Assembles:
- Streetscape & Multi-Datum Sidewalk/Road Base (`Z_ROAD = 0.0000 m`)
- 3-Story Corner Building Shell, Pierced Breeze-Block Balconies, Storefront & Scalloped "La Cafe" Awnings
- Outdoor Bistro Patio (6 Market Umbrellas, 12 Marble Bistro Tables + Tableware, 26 Rattan/Cream Chairs, Host Podium & Menu Stand)
- Furnished Interior Bar (L-shaped Emerald/Marble Bar, Zero-Overhang Brass Footrail, CAD Espresso Machine, Backbar Bottles,
  6 Quad-Flow Barstools, Tufted Banquettes, 7 Interior Dining Tables, 8 Real 3D Mitered Framed Artworks + Picture Lights, Pendants)
- Realistic 3D Botanicals (3 Coconut Palms, 1 Coastal Shade Tree, 10 Potted Plants/Trees, Corner Hedge Bed, Magenta Bougainvillea)
- 5 Matched Perspective Reference Cameras (`VF_RefCam_*`) loaded from `asset_spec.json`
- Quad-Flow Topology Verification (`>= 80%` Alt+J on Hero Furniture) & Grounding Audit
- Saves clean `la_cafe.blend` and `la_cafe.glb`
"""
from __future__ import annotations

import json
import math
import os
import sys

import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import core, gameready, integrity, refs  # noqa: E402
import scene_config as cfg  # noqa: E402
import scene_mats  # noqa: E402
import build_architecture  # noqa: E402
import build_patio  # noqa: E402
import build_interior  # noqa: E402
import build_botanicals  # noqa: E402


def _clear_scene() -> None:
    core.ensure_object_mode()
    for ob in list(bpy.data.objects):
        data = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        if data is not None and data.users == 0:
            for coll in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras, bpy.data.curves):
                try:
                    if coll.get(data.name) == data:
                        coll.remove(data)
                        break
                except (TypeError, ReferenceError):
                    pass
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def build_scene(palette_overrides: dict[str, str] | None = None, save_blend: bool = True, export_glb: bool = False) -> dict:
    """Build the entire La Cafe scene cleanly and return summary dict."""
    _clear_scene()
    root_col = core.fresh_collection("LaCafe")
    M = scene_mats.build_materials(palette_overrides)
    registry = cfg.ClearanceRegistry()

    all_objs: list[bpy.types.Object] = []

    # 1. Streetscape, Sidewalks, Curbs & CAD Utilities
    all_objs.extend(build_architecture.build_street_and_sidewalk(root_col, M, registry))

    # 2. Corner Building Shell, Pierced Breeze-Block Parapets, Storefront & Scalloped "La Cafe" Awnings
    all_objs.extend(build_architecture.build_building_shell(root_col, M, registry))
    all_objs.extend(build_architecture.build_awnings_and_signage(root_col, M))

    # 3. Botanicals first into clearance registry so patio umbrellas/tables never touch palms/planters!
    all_objs.extend(build_botanicals.build_botanicals(root_col, M, registry))

    # 4. Outdoor Patio (Umbrellas, Tables, Chairs, Host Podium & Menu Stand)
    patio_objs, table_mesh, chair_mesh = build_patio.build_patio(root_col, M, registry)
    all_objs.extend(patio_objs)

    # 5. Furnished Interior Bar, Barstools, Banquettes, Dining Tables, Framed Wall Art & Lighting
    all_objs.extend(build_interior.build_interior(root_col, M, table_mesh, chair_mesh))

    # Ensure every single object has scale (1, 1, 1) and clean grounding at Z_min = 0.0000 m
    lo, hi = core.world_bbox(all_objs)
    if abs(lo.z) > 1e-4:
        # Instance-safe grounding shift if needed
        from vflib import quadflow as qf
        qf.ground_objects_safe(all_objs, target_z=0.0)
        lo, hi = core.world_bbox(all_objs)

    # Verify structured quad-flow recovery (`>= 80%` Alt+J) on hero furniture prototypes!
    qf_report = {}
    for probe_name in ("LaCafe_PatioChair_01", "LaCafe_PatioTable_01", "LaCafe_Barstool_01"):
        ob_p = bpy.data.objects.get(probe_name)
        if ob_p is not None:
            qf_report[probe_name] = integrity.verify_quad_flow(ob_p, min_quad_ratio=0.80)

    # Load all 5 matched perspective reference cameras (`VF_RefCam_*`) from `asset_spec.json`
    refs.load_references(THIS_DIR, subject_objects=all_objs, show_ortho_grid=False)

    # Compute scene totals
    total_tris = sum(gameready.triangle_count(o, False) for o in all_objs if o.type == "MESH")
    unique_meshes = len({o.data.as_pointer() for o in all_objs if o.type == "MESH" and o.data is not None})
    sets = sorted({str(o.get("vf_asset_set", "misc")) for o in all_objs if o.type == "MESH"})

    summary = {
        "asset": "la_cafe",
        "objects": len(all_objs),
        "unique_meshes": unique_meshes,
        "total_tris": total_tris,
        "bbox_min_m": [round(lo.x, 4), round(lo.y, 4), round(lo.z, 4)],
        "bbox_max_m": [round(hi.x, 4), round(hi.y, 4), round(hi.z, 4)],
        "size_m": [round(hi.x - lo.x, 4), round(hi.y - lo.y, 4), round(hi.z - lo.z, 4)],
        "asset_sets": sets,
        "quad_flow_checks": qf_report,
    }
    print(f"[LaCafe Build] {len(all_objs)} objects ({unique_meshes} unique meshes), {total_tris:,} tris, "
          f"size={summary['size_m']} m, ground_z={summary['bbox_min_m'][2]:.4f} m")
    for k, v in qf_report.items():
        print(f"  [QuadFlow] {k}: quad_ratio={v.get('quad_ratio', 0)*100:.1f}% ok={v.get('ok')}")

    if save_blend:
        blend_path = os.path.join(THIS_DIR, "la_cafe.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend_path)
        print(f"[LaCafe Build] Saved {blend_path}")

    if export_glb:
        glb_path = os.path.join(THIS_DIR, "la_cafe.glb")
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        for o in all_objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = all_objs[0]
        bpy.ops.export_scene.gltf(filepath=glb_path, use_selection=True, export_format="GLB", export_apply=True)
        for o in all_objs:
            o.select_set(False)
        print(f"[LaCafe Build] Exported {glb_path}")

    with open(os.path.join(THIS_DIR, "build_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    return summary


if __name__ == "__main__":
    build_scene(save_blend=True, export_glb=True)
