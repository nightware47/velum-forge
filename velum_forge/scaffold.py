"""Scaffold new Velum Forge 3D asset projects (`building`, `arch`, `ugc`, `weapon`, `prop`, `cad`, `vehicle`, `boat`, `organic`, `fish`, `retexture`)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import BLENDER_ENGINE_DIR, CAD_ENGINE_DIR
from .brief import build_asset_brief
from .genres.registry import canonical_kind, resolve_methodology
from .references import normalize_detail_overrides, normalize_detail_tier, normalize_scale_mode, write_asset_spec

_NON_CAFE_ARCH_HINTS = (
    "supermarket",
    "grocery",
    "retail",
    "store",
    "shop",
    "mall",
    "showroom",
    "bank",
    "deli",
    "pharmacy",
    "garage",
    "bay",
    "warehouse",
    "workshop",
    "hangar",
    "factory",
    "depot",
    "industrial",
    "memorial",
    "cairn",
    "monument",
    "statue",
    "museum",
    "civic",
    "courthouse",
    "house",
    "home",
    "villa",
    "cottage",
    "apartment",
    "residential",
    "townhouse",
)


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    return s or "custom_asset"


def _pascal(slug: str) -> str:
    return "".join(part.capitalize() for part in slug.split("_") if part)


def _resolve_scaffold_methodology(
    kind: str,
    name: str,
    subcategory: str | None,
    prompt: str,
    ugc_type: str | None,
):
    c_kind = canonical_kind(kind)
    sub_hint = subcategory or (ugc_type if c_kind == "ugc" else None)
    clean_prompt = str(prompt or "").strip()
    if c_kind == "building" and not sub_hint and not clean_prompt:
        low_name = name.lower()
        if any(h in low_name for h in _NON_CAFE_ARCH_HINTS):
            return resolve_methodology(kind, subcategory=None, prompt=name.replace("_", " "))
        # Preserve legacy v1.2 `scaffold_asset("building"|"arch", "test_building", td)` cafe fixture contract
        return resolve_methodology(kind, subcategory="hospitality_cafe", prompt="")
    return resolve_methodology(kind, subcategory=sub_hint, prompt=clean_prompt or name.replace("_", " "))


def scaffold_asset(
    kind: str,
    name: str,
    parent_dir: str | Path,
    *,
    subcategory: str | None = None,
    prompt: str = "",
    ugc_type: str | None = None,
    scale_mode: str | None = None,
    include_botanics: bool = False,
    include_roads: bool = False,
    generate_lods: bool = False,
    generate_variants: bool = False,
    detail_tier: str = "standard",
    detail_overrides: dict[str, Any] | list[str] | str | None = None,
    source_blend: str | None = None,
    target_object: str | None = None,
    in_place: bool = True,
    textures_out_dir: str | None = None,
) -> dict[str, str]:
    slug = _slugify(name)
    pascal = _pascal(slug)
    out_dir = Path(parent_dir).resolve() / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    bot_on = bool(include_botanics)
    roads_on = bool(include_roads)
    lods_on = bool(generate_lods)
    variants_on = bool(generate_variants)
    resolved_tier = normalize_detail_tier(detail_tier)
    resolved_scale_mode = normalize_scale_mode(scale_mode)
    clean_overrides = normalize_detail_overrides(detail_overrides)
    c_kind = canonical_kind(kind)
    methodology = _resolve_scaffold_methodology(kind, name, subcategory, prompt, ugc_type)
    resolved_prompt = str(prompt or "").strip() or name.replace("_", " ").title()
    resolved_ugc_type = (ugc_type or methodology.subcategory) if c_kind == "ugc" else None

    default_lengths = {
        "fish": 1.1,
        "organic": 1.2,
        "building": 14.0,
        "arch": 16.0,
        "boat": 7.2,
        "vehicle": 4.6,
        "cad": 0.22,
        "prop": 0.85,
        "ugc": 0.35,
        "retexture": 1.0,
        "weapon": 0.72,
    }

    spec_path = write_asset_spec(
        out_dir,
        slug=slug,
        title=name.replace("_", " ").title(),
        kind=kind,
        subcategory=methodology.subcategory,
        ugc_type=resolved_ugc_type,
        scale_mode=scale_mode,
        prompt=resolved_prompt,
        length_m=default_lengths.get(kind, methodology.default_length_m),
        bake_res=methodology.default_bake_res,
        include_botanics=bot_on,
        include_roads=roads_on,
        generate_lods=lods_on,
        generate_variants=variants_on,
        detail_tier=resolved_tier,
        detail_overrides=clean_overrides,
        source_blend=source_blend,
        target_object=target_object,
        in_place=in_place,
        textures_out_dir=textures_out_dir,
    )
    brief_info = build_asset_brief(
        out_dir,
        kind=kind,
        subcategory=methodology.subcategory,
        prompt=resolved_prompt,
        ugc_type=resolved_ugc_type,
        run_ref_analysis=False,
    )

    bl_engine = str(BLENDER_ENGINE_DIR).replace("\\", "\\\\")
    cad_engine = str(CAD_ENGINE_DIR).replace("\\", "\\\\")

    if c_kind == "retexture":
        retex_py = out_dir / f"retexture_{slug}.py"
        tex_dir_default = str(Path(textures_out_dir).resolve()).replace("\\", "\\\\") if textures_out_dir else ""
        src_obj_default = str(target_object or "")
        retex_py.write_text(
            f'''"""Velum Forge In-Place Retexture, UV Unwrap & Engraving Pipeline — {pascal} (`{methodology.subcategory}`).

Run strictly via `vforge run` on the existing source `.blend` (NEVER raw `blender.exe`):
    vforge run "{retex_py.name}" --blend "<source.blend>" -- --object "{src_obj_default or pascal}" --in-place

Preserves 100% of the source `.blend` project: scenes, workspaces, render settings, color management,
unit scale, collections, sibling objects, and the target object's exact world transform.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

import bpy
import numpy as np

THIS_DIR = Path(__file__).resolve().parent
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import bake as vf_bake  # noqa: E402
from vflib import retexture  # noqa: E402

SUBCATEGORY = "{methodology.subcategory}"
FINAL_RES = {int(methodology.default_bake_res)}
BAKE_RES = FINAL_RES * 2


def _parse_args() -> argparse.Namespace:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(description="In-place UV unwrap, texture, engrave & bake on existing Blender object.")
    ap.add_argument("--object", default="{src_obj_default}", help="Target MESH object name (defaults to active/selected MESH)")
    ap.add_argument("--textures-dir", default="{tex_dir_default}", help="Output folder for baked PBR + Height/Displacement maps")
    ap.add_argument("--in-place", action=argparse.BooleanOptionalAction, default={bool(in_place)}, help="Save directly into source .blend with automatic safety backup")
    ap.add_argument("--out-blend", default="", help="Optional explicit output .blend path instead of in-place overwrite")
    ap.add_argument("--no-backup", action="store_true", help="Skip pre-retexture safety backup .blend")
    ap.add_argument("--res", type=int, default=FINAL_RES, help="Final texture resolution (1024 or 2048; baked at 2x)")
    return ap.parse_args(argv)


def _classify_face_region(face) -> str:
    n = face.normal
    if n.z > 0.72:
        return "top"
    if n.z < -0.72:
        return "bottom"
    if abs(n.y) >= abs(n.x):
        return "front" if n.y < 0.0 else "back"
    return "right" if n.x > 0.0 else "left"


def run_retexture(args: argparse.Namespace) -> dict:
    sc = bpy.context.scene
    ob = retexture.resolve_target_object(args.object or None, scene=sc)
    ctx_before = retexture.inspect_source_blend_context(ob)
    safe_obj = ob.name.replace(" ", "_")
    tex_dir = Path(args.textures_dir) if args.textures_dir else (THIS_DIR / f"textures_{{safe_obj}}")
    tex_dir.mkdir(parents=True, exist_ok=True)

    final_res = int(args.res)
    bake_res = final_res * 2

    with retexture.preserve_source_blend_context(sc, target_obj=ob):
        # 1. Zero-stretch conformal UV unwrap by geometric zones
        region_counts = retexture.unwrap_conformal_by_regions(
            ob,
            _classify_face_region,
            hero_region="front",
            hero_uv_box=(0.012, 0.496, 0.636, 0.988),
        )

        # 2. Build temporary high-poly source & smooth averaged-normal bake cage
        ob_hi = ob.copy()
        ob_hi.name = f"{{retexture.TEMP_PREFIX}}HighPoly"
        ob_hi.data = ob.data.copy()
        ob_hi.data.name = f"{{retexture.TEMP_PREFIX}}HighPolyMesh"
        sc.collection.objects.link(ob_hi)

        mat_hi = bpy.data.materials.new(f"{{retexture.TEMP_PREFIX}}SourceMat")
        if getattr(mat_hi, "node_tree", None) is None:
            mat_hi.use_nodes = True
        nt = mat_hi.node_tree
        bsdf = nt.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.58, 0.61, 0.65, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.62
            bsdf.inputs["Emission Color"].default_value = (0.557, 0.557, 0.557, 1.0)
            bsdf.inputs["Emission Strength"].default_value = 1.0
        ob_hi.data.materials.clear()
        ob_hi.data.materials.append(mat_hi)

        ob_cage = retexture.build_averaged_normal_bake_cage(ob, inflate=0.08, scene=sc)

        # 3. GPU-only Selected-to-Active Cycles bake (isolated from sibling scene objects!)
        sc.render.engine = "CYCLES"
        vf_bake.enable_cycles_gpu(sc)
        w = bpy.data.worlds.new(f"{{retexture.TEMP_PREFIX}}BakeWorld")
        if getattr(w, "node_tree", None) is None:
            w.use_nodes = True
        w.node_tree.nodes["Background"].inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        sc.world = w

        ob.data.materials.clear()
        bc_2k = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, ob_cage, "DIFFUSE", res=bake_res, samples=16)
        ao_2k = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, ob_cage, "AO", res=bake_res, samples=32)
        nrm_2k = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, ob_cage, "NORMAL", res=bake_res, samples=16)
        rgh_2k = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, ob_cage, "ROUGHNESS", res=bake_res, samples=16)
        disp_2k = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, ob_cage, "EMIT", res=bake_res, samples=16)

        bc_1k = retexture.downsample_image_array(bc_2k, final_res, is_normal=False)
        ao_1k = retexture.downsample_image_array(ao_2k, final_res, is_normal=False)
        nrm_1k = retexture.downsample_image_array(nrm_2k, final_res, is_normal=True)
        rgh_1k = retexture.downsample_image_array(rgh_2k, final_res, is_normal=False)
        disp_1k = retexture.downsample_image_array(disp_2k, final_res, is_normal=False)
        met_1k = np.zeros((final_res, final_res, 4), dtype=np.float32)
        met_1k[:, :, 3] = 1.0

        # Optional: for stone_engraving / painted_decal, inject crisp Substance-grade V-carve maps:
        # height_16, _ = retexture.inject_substance_engraving_maps(bc_1k, nrm_1k, disp_1k, rgh_1k, ao_1k, h_src, ink_src, (0.012, 0.496, 0.636, 0.988), gain=19.0)
        height_16 = disp_1k[:, :, 0].astype(np.float64)

        orm_1k = np.zeros((final_res, final_res, 4), dtype=np.float32)
        orm_1k[:, :, 0] = ao_1k[:, :, 0]
        orm_1k[:, :, 1] = rgh_1k[:, :, 0]
        orm_1k[:, :, 3] = 1.0

        tex_paths = {{
            "BaseColor": tex_dir / f"{{ob.name}}_BaseColor.png",
            "Normal": tex_dir / f"{{ob.name}}_Normal.png",
            "Displacement": tex_dir / f"{{ob.name}}_Displacement.png",
            "Height": tex_dir / f"{{ob.name}}_Height.png",
            "Roughness": tex_dir / f"{{ob.name}}_Roughness.png",
            "Metallic": tex_dir / f"{{ob.name}}_Metallic.png",
            "AO": tex_dir / f"{{ob.name}}_AO.png",
            "ORM": tex_dir / f"{{ob.name}}_ORM.png",
        }}
        retexture.save_png_atomic(bc_1k, tex_paths["BaseColor"], is_srgb=True)
        retexture.save_png_atomic(nrm_1k, tex_paths["Normal"], is_srgb=False)
        retexture.save_png_atomic(disp_1k, tex_paths["Displacement"], is_srgb=False)
        retexture.save_png16_atomic(height_16, tex_paths["Height"])
        retexture.save_png_atomic(rgh_1k, tex_paths["Roughness"], is_srgb=False)
        retexture.save_png_atomic(met_1k, tex_paths["Metallic"], is_srgb=False)
        retexture.save_png_atomic(ao_1k, tex_paths["AO"], is_srgb=False)
        retexture.save_png_atomic(orm_1k, tex_paths["ORM"], is_srgb=False)

        # 4. Wire Substance3d-style PBR + Displacement material directly onto target object
        retexture.wire_substance_pbr_material(ob, ob.name, tex_paths)
        uv_boxes = retexture.collect_region_uv_boxes(ob, _classify_face_region)
        flat_audit = retexture.audit_no_flat_untextured_regions(bc_1k, uv_boxes)

    # 5. Source project settings are now 100% restored! Save safely in-place (with backup) or to --out-blend
    save_info = retexture.save_source_blend_safely(
        bpy.data.filepath or None,
        in_place=bool(args.in_place),
        backup=not bool(args.no_backup),
        out_blend_path=args.out_blend or None,
    )
    ctx_after = retexture.inspect_source_blend_context(ob)
    report = {{
        "ok": True,
        "subcategory": SUBCATEGORY,
        "region_counts": region_counts,
        "flat_region_audit": flat_audit,
        "textures": {{k: str(v) for k, v in tex_paths.items()}},
        "save": save_info,
        "context_preserved": {{
            "scene_match": ctx_before["scene_name"] == ctx_after["scene_name"],
            "workspaces_match": ctx_before["workspaces"] == ctx_after["workspaces"],
            "render_engine_match": ctx_before["render_engine"] == ctx_after["render_engine"],
            "color_management_match": (
                ctx_before["view_transform"] == ctx_after["view_transform"]
                and ctx_before["look"] == ctx_after["look"]
            ),
            "units_match": ctx_before["unit_scale"] == ctx_after["unit_scale"],
            "transform_match": (
                ctx_before.get("target_object", {{}}).get("location") == ctx_after.get("target_object", {{}}).get("location")
                and ctx_before.get("target_object", {{}}).get("rotation_euler") == ctx_after.get("target_object", {{}}).get("rotation_euler")
                and ctx_before.get("target_object", {{}}).get("scale") == ctx_after.get("target_object", {{}}).get("scale")
            ),
        }},
    }}
    (THIS_DIR / "retexture_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    run_retexture(_parse_args())
''',
            encoding="utf-8",
        )
        return {
            "slug": slug,
            "dir": str(out_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": str(retex_py),
            "retexture_script": str(retex_py),
        }

    if c_kind == "cad":
        build_py = out_dir / f"build_{slug}_cad.py"
        build_py.write_text(
            f'''"""Velum Forge Precision B-Rep CAD Part — {pascal} (`{methodology.subcategory}`, Meters, Z>=0, detail_tier={resolved_tier})."""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, "{cad_engine}")

from build123d import Align, Box, BuildPart, BuildSketch, Cylinder, Locations, Mode, Plane, RectangleRounded, extrude, fillet
from cad_bridge import export_cad_part


def build_part():
    with BuildPart() as p:
        with BuildSketch(Plane.XY):
            RectangleRounded(0.180, 0.110, radius=0.018)
        extrude(amount=0.016)
        top_e = p.edges().filter_by(lambda e: abs(e.center().Z - 0.016) < 1e-4)
        fillet(top_e, radius=0.003)
        with Locations([(-0.065, -0.032, 0.016), (0.065, -0.032, 0.016), (-0.065, 0.032, 0.016), (0.065, 0.032, 0.016)]):
            Cylinder(radius=0.0045, height=0.024, align=(Align.CENTER, Align.CENTER, Align.MAX), mode=Mode.SUBTRACT)
        with Locations((0, 0, -0.025)):
            Box(0.6, 0.6, 0.05, mode=Mode.SUBTRACT)
    return p.part


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "cad"))
    ap.add_argument("--detail-tier", default=os.environ.get("VELUM_DETAIL_TIER", "{resolved_tier}"))
    args = ap.parse_args()
    res = export_cad_part(build_part(), args.out_dir, "{slug}", metallic=0.85, roughness=0.24, detail_tier=args.detail_tier)
    print(json.dumps(res, indent=2))
    return 0 if res["inspection"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return {
            "slug": slug,
            "dir": str(out_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": str(build_py),
        }

    build_py = out_dir / f"build_{slug}.py"
    bake_py = out_dir / "bake_lod_variants.py"

    if c_kind == "ugc":
        ugc_sub = resolved_ugc_type or "hat"
        build_py.write_text(
            f'''"""Velum Forge Roblox UGC Rigid Accessory — {pascal} (`ugc_type={ugc_sub}`, 1 unit = 1.0 m, NEVER ARCH_SCALE 4x)."""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import core, detail, gameready, integrity, mats, quadflow, refs, ugc  # noqa: E402

UGC_TYPE = "{ugc_sub}"
SCALE_MODE = "{resolved_scale_mode}"
DETAIL_TIER = "{resolved_tier}"


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def build_all(collection_name: str = "{pascal}", clear_scene: bool = True) -> tuple[bpy.types.Collection, list[bpy.types.Object]]:
    if clear_scene:
        clear_scene_and_setup_units()
    tier = detail.set_active_tier(DETAIL_TIER)
    root_col = core.fresh_collection(collection_name)

    spec = ugc.UGC_SPECS[UGC_TYPE]
    att_name = spec["attachments"][0]
    # Non-exporting canonical R15/Rthro dummy + legal Roblox bounds cage aligned at attachment origin
    dummy_res = ugc.spawn_r15_reference_dummy(scale=SCALE_MODE, mount_attachment_name=att_name, mount_attachment_loc=(0.0, 0.0, 0.0))
    ugc.spawn_ugc_bounds_cage(UGC_TYPE, scale=SCALE_MODE, attachment_loc=(0.0, 0.0, 0.0), attachment_name=att_name)

    mat = mats.pbr("{pascal}_Mat", color="#1E293B", roughness=0.45, metallic=0.05)
    bm = bmesh.new()
    # Parametric watertight curved shell with real thickness & inner avatar cavity (1:1 m)
    if UGC_TYPE in ("hat", "hair"):
        profile_rz = [(0.118, -0.020), (0.114, 0.022), (0.092, 0.062), (0.048, 0.088), (0.0, 0.096)]
        shell_center = (0.0, 0.0, 0.0)
    elif UGC_TYPE == "face":
        profile_rz = [(0.116, -0.025), (0.116, 0.025)]
        shell_center = (0.0, 0.010, 0.0)
    elif UGC_TYPE == "back":
        profile_rz = [(0.160, -0.140), (0.155, 0.000), (0.120, 0.120), (0.0, 0.160)]
        shell_center = (0.0, -0.165, 0.0)
    elif UGC_TYPE == "front":
        profile_rz = [(0.140, -0.110), (0.135, 0.000), (0.105, 0.095), (0.0, 0.130)]
        shell_center = (0.0, 0.145, 0.0)
    else:
        profile_rz = [(0.165, -0.020), (0.160, 0.020), (0.125, 0.055), (0.0, 0.075)]
        shell_center = (0.0, 0.0, 0.0)
    ugc.add_curved_shell_with_thickness(
        bm,
        profile_rz,
        segs=max(16, tier.hero_segs),
        thickness=0.004,
        rx_scale=1.0,
        ry_scale=1.06,
        center=shell_center,
        mat_idx=0,
    )
    quadflow.ensure_all_islands_outward(bm)
    ob = quadflow.finalize_part(bm, "{pascal}_Handle", root_col, mats=[mat], smooth=True, sharp_angle=42.0, asset_set="ugc_handle")
    ob["vf_detail_class"] = "hero_prop"
    ob["vf_ugc_scale_mode"] = SCALE_MODE

    att_ob = ugc.add_ugc_attachment(att_name, root_col, loc=(0.0, 0.0, 0.0), parent_ob=ob)

    meshes = [ob]
    refs.load_references(THIS_DIR, subject_objects=meshes)
    audit = ugc.audit_ugc_compliance_and_fit(meshes, ugc_type=UGC_TYPE, attachment_ob=att_ob, dummy_obs=dummy_res["objects"], scale_mode=SCALE_MODE)
    if audit["errors"]:
        raise RuntimeError("UGC audit failed: " + "; ".join(audit["errors"]))
    gameready.validate(meshes, max_tris=4000, deduplicate_meshes=False)
    return root_col, meshes


def main() -> int:
    _col, meshes = build_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    core.log(f"Built UGC {pascal} ({{sum(len(o.data.polygons) for o in meshes)}} tris, 1:1 m)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        bake_py.write_text(
            f'''"""Velum Forge 1024x1024 Cycles SurfaceAppearance Baker & Roblox UGC Exporter for {pascal}."""
from __future__ import annotations

import json
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (THIS_DIR, "{bl_engine}"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bpy  # noqa: E402
from vflib import bake, export, ugc  # noqa: E402
import build_{slug} as builder  # noqa: E402


def main() -> int:
    # Inherit scale_mode, bake_res, samples, hero pose & VelumForgeVersion from asset_spec.json (CLI -> env -> spec -> builder)
    ctx = bake.resolve_bake_context(THIS_DIR, builder_module=builder)
    col, meshes = builder.build_all(clear_scene=True)
    handle = meshes[0]
    bake.enable_cycles_gpu(bpy.context.scene)
    bake.prepare_dedicated_set_uvs([handle])
    tex_dir = os.path.join(THIS_DIR, "textures")
    paths = bake.bake_pbr_set([handle], tex_dir, f"T_{pascal}_ugc", res=ctx.bake_res, samples=ctx.samples, isolate_for_ao=True)
    mat = bake.make_baked_pbr_material(f"Baked_{pascal}", paths)
    bake.assign_baked_and_strip_graphic_uv([handle], mat)

    att_name = ugc.UGC_SPECS[builder.UGC_TYPE]["attachments"][0]
    res = export.export_roblox_ugc(
        "{pascal}",
        os.path.join(THIS_DIR, "roblox"),
        handle,
        ugc_type=builder.UGC_TYPE,
        attachment_name=att_name,
        textures=paths,
        scale_mode=ctx.scale_mode,
        attributes={{"VelumForgeVersion": ctx.velum_forge_version}},
    )
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}_baked.blend"))
    bake.build_bake_report(
        ctx,
        textures=paths,
        export=res.get("data", {{}}),
        extra={{"ugc_type": builder.UGC_TYPE}},
        out_path=os.path.join(THIS_DIR, "variants_and_lods_report.json"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return {
            "slug": slug,
            "dir": str(out_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": str(build_py),
            "bake_script": str(bake_py),
        }

    if c_kind == "building":
        is_cafe = methodology.subcategory == "hospitality_cafe"
        gram_keys = ", ".join(methodology.proportion_grammar.keys())
        if is_cafe:
            interior_block = f'''    col_patio = quadflow.sub_collection("Patio_Furniture", root_col)
    col_bot = quadflow.sub_collection("Botanicals", root_col) if include_botanics else None

    m_stucco = mats.pbr("{pascal}_Stucco", color="#F5EFE6", roughness=0.72)
    m_trim = mats.pbr("{pascal}_Trim", color="#E7DFD3", roughness=0.64)
    m_plinth = mats.pbr("{pascal}_Plinth", color="#8B857C", roughness=0.78)
    m_metal = mats.pbr("{pascal}_MetalFrame", color="#22262C", roughness=0.32, metallic=0.82)
    m_glass = mats.pbr("{pascal}_Glass", color="#CFE4F2", roughness=0.06, metallic=0.05)
    m_sw = mats.pbr("{pascal}_Sidewalk", color="#C7B9AD", roughness=0.82)
    m_wood = mats.pbr("{pascal}_Wood", color="#5C3A21", roughness=0.45)
    m_weave = mats.pbr("{pascal}_Weave", color="#B3844D", roughness=0.55)
    m_leather = mats.pbr("{pascal}_Leather", color="#6E1D1B", roughness=0.40)
    m_marble = mats.pbr("{pascal}_Marble", color="#F2EFE9", roughness=0.18)
    m_brass = mats.pbr("{pascal}_Brass", color="#D4AF37", roughness=0.22, metallic=0.92)
    m_bulb = mats.pbr("{pascal}_WarmBulb", color="#FFF1D6", roughness=0.22, metallic=0.0, emission="#FFE4B5", emission_strength=6.0, role="neon", roblox_material="Neon")
    m_leaf = mats.pbr("{pascal}_Leaf", color="#2B5E2E", roughness=0.52)

    meshes: list[bpy.types.Object] = []

    # Opt-in sidewalk apron (ONLY when include_roads=True; when OFF, building walls sit flush at Z=0.0000 m with ZERO apron!)
    if include_roads:
        bm_sw = bmesh.new()
        quadflow.add_box_bounds(bm_sw, -6.0, 6.0, -5.0, 5.0, Z_ROAD, z_sw, mat_idx=0)
        sw_ob = quadflow.finalize_part(bm_sw, "Sidewalk_Terrace", col_arch, mats=[m_sw], smooth=False, asset_set="street_curbs")
        meshes.append(sw_ob)

    # Monolithic welded hard-surface wall shell (`Footprint2D` + `WallShellBuilder` with real through-wall openings)
    z_base = (z_sw - 0.010) if include_roads else 0.000
    fp = arch.Footprint2D.from_corners(
        [(-4.5, -4.5, 0.0), (4.5, -4.5, 0.0), (4.5, -0.2, 0.0), (-4.5, -0.2, 0.0)],
        closed=True,
        detail_tier=tier,
        wall_ids=["rear", "east", "front", "west"],
    )
    ws = arch.WallShellBuilder(
        fp,
        wall_t=wall_t,
        z_bot=z_base,
        z_top=z_parapet,
        mat_ext=0,
        mat_int=0,
        mat_reveal=1,
        mat_top=0,
        mat_bot=0,
    )
    op_entry = ws.add_opening("front", 3.65, 5.35, z_floor_int, z_floor_int + 2.25, kind="door", name="Front_Entry_Door")
    op_win_e = ws.add_opening("front", 0.95, 3.15, z_floor_int + 0.55, z_floor_int + 2.45, kind="window", name="Front_Storefront_Window_E")
    op_win_w = ws.add_opening("front", 5.85, 8.05, z_floor_int + 0.55, z_floor_int + 2.45, kind="window", name="Front_Storefront_Window_W")

    bm_sh = bmesh.new()
    ws.build(bm_sh)
    fp.extrude_slab(bm_sh, z_base + 0.004, z_floor_int, inset=wall_t - 0.04, mat_top=1, mat_bot=1, mat_side=1)
    fp.extrude_slab(bm_sh, z_ceiling_int, z_ceiling_int + 0.24, inset=wall_t - 0.04, mat_top=1, mat_bot=1, mat_side=1)
    sh_ob = quadflow.finalize_part(
        bm_sh, "Building_Shell", col_arch, mats=[m_stucco, m_trim],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="facade",
    )
    arch.finalize_hard_surface(sh_ob, bevel_width=0.0, sharp_angle_deg=35.0, detail_tier=tier, triangulate=False, triangulate_ngons_only=True)
    sh_ob["vf_arch_role"] = "wall_shell"
    sh_ob["vf_detail_class"] = "arch_shell"

    # Usable hinged front entry door, gap-free storefront windows (separate *_Glass), grounded base plinth & parapet coping
    door_res = doors.build_hinged_door_assembly(
        col_arch,
        op_entry,
        "Front_Entry_Door",
        style="glazed",
        double=True,
        swing_dir=1,
        mats={{"frame": m_metal, "leaf": m_metal, "glass": m_glass, "hardware": m_brass}},
        detail_tier=tier,
        animate=True,
        asset_set="facade",
    )
    win_e_ob = arch.add_window_assembly(
        col_arch, op_win_e, "Front_Storefront_Window_E",
        mats=[m_metal, m_glass], mullion_cols=2, detail_tier=tier, asset_set="facade",
    )
    win_w_ob = arch.add_window_assembly(
        col_arch, op_win_w, "Front_Storefront_Window_W",
        mats=[m_metal, m_glass], mullion_cols=2, detail_tier=tier, asset_set="facade",
    )
    plinth_ob = arch.add_plinth(
        col_arch, ws, "Base_Plinth",
        ground_z=z_sw, height=0.32, projection=0.055, embed_wall=0.020,
        embed_below=(0.010 if include_roads else 0.0), mat=m_plinth, margin=None, asset_set="facade",
    )
    coping_ob, _cop_info = arch.build_parapet_coping(
        col_arch, ws, "Parapet_Coping", mat=m_metal, asset_set="facade",
    )

    # Separate sculpted interior banquette (NEVER merged into walls/windows!)
    bm_banq = bmesh.new()
    quadflow.add_channel_tufted_banquette(bm_banq, (0.0, -3.65, z_floor_int + 0.0014), 2.40, facing_axis="+Y", mat_wood=0, mat_leather=1, mat_brass=2, detail_tier=tier)
    banq_ob = quadflow.finalize_part(bm_banq, "Interior_Banquette_01", col_int, mats=[m_wood, m_leather, m_brass], asset_set="interior_banquette")

    # Flush-mounted ceiling pendant (0.000 m upward clip) + separate sc_role="neon" bulb object
    pend_mesh, bulb_mesh = quadflow.build_pendant_with_neon_bulb_meshes("Interior_Pendant", m_brass, m_bulb, segs=tier.hero_segs)
    pend_ob, bulb_ob = quadflow.spawn_fixture_with_neon_bulb("Interior_Pendant_01", pend_mesh, bulb_mesh, col_lit, loc=(0.0, -2.2, z_ceiling_int - 0.0010), asset_set="interior_lighting")

    # Prototype linked CAD-locked Parisian bistro table & chair centered at local origin
    bm_tbl = bmesh.new()
    quadflow.add_parisian_bistro_table(bm_tbl, (0.0, 0.0, 0.0), mat_iron=0, mat_marble=1, mat_brass=2, detail_tier=tier)
    tbl_mesh = quadflow.finalize_mesh_data(bm_tbl, "BistroTable_Mesh", mats=[m_wood, m_marble, m_brass])

    bm_chr = bmesh.new()
    quadflow.add_parisian_bistro_chair(bm_chr, (0.0, 0.0, 0.0), mat_frame=0, mat_weave=1, mat_brass=2, detail_tier=tier)
    chr_mesh = quadflow.finalize_mesh_data(bm_chr, "BistroChair_Mesh", mats=[m_wood, m_weave, m_brass])

    meshes.extend([sh_ob, door_res["frame"], *door_res["leaves"], *door_res.get("glass_leaves", []), *([win_e_ob] if not isinstance(win_e_ob, tuple) else win_e_ob), *([win_w_ob] if not isinstance(win_w_ob, tuple) else win_w_ob), plinth_ob, coping_ob, banq_ob, pend_ob, bulb_ob])
    z_patio_seat = (z_sw + 0.0014) if include_roads else 0.0000
    for i, x in enumerate((-2.2, 0.0, 2.2), 1):
        meshes.append(quadflow.spawn_instance(f"Bistro_Table_{{i}}", tbl_mesh, col_patio, loc=(x, 2.0, z_patio_seat), asset_set="patio_tables"))
        meshes.append(quadflow.spawn_instance(f"Bistro_Chair_{{i}}L", chr_mesh, col_patio, loc=(x - 0.56, 2.0, z_patio_seat), rot=(0.0, 0.0, -1.5708), asset_set="patio_chairs"))
        meshes.append(quadflow.spawn_instance(f"Bistro_Chair_{{i}}R", chr_mesh, col_patio, loc=(x + 0.56, 2.0, z_patio_seat), rot=(0.0, 0.0, 1.5708), asset_set="patio_chairs"))'''
        else:
            interior_block = f'''    col_bot = quadflow.sub_collection("Botanicals", root_col) if include_botanics else None

    m_stucco = mats.pbr("{pascal}_Stucco", color="#F5EFE6", roughness=0.72)
    m_trim = mats.pbr("{pascal}_Trim", color="#E7DFD3", roughness=0.64)
    m_plinth = mats.pbr("{pascal}_Plinth", color="#8B857C", roughness=0.78)
    m_metal = mats.pbr("{pascal}_MetalFrame", color="#22262C", roughness=0.32, metallic=0.82)
    m_glass = mats.pbr("{pascal}_Glass", color="#CFE4F2", roughness=0.06, metallic=0.05)
    m_sw = mats.pbr("{pascal}_Sidewalk", color="#C7B9AD", roughness=0.82)
    m_brass = mats.pbr("{pascal}_Brass", color="#D4AF37", roughness=0.22, metallic=0.92)
    m_bulb = mats.pbr("{pascal}_WarmBulb", color="#FFF1D6", roughness=0.22, metallic=0.0, emission="#FFE4B5", emission_strength=6.0, role="neon", roblox_material="Neon")
    m_leaf = mats.pbr("{pascal}_Leaf", color="#2B5E2E", roughness=0.52)

    meshes: list[bpy.types.Object] = []

    # Opt-in sidewalk apron (ONLY when include_roads=True; when OFF, building walls sit flush at Z=0.0000 m with ZERO apron!)
    if include_roads:
        bm_sw = bmesh.new()
        quadflow.add_box_bounds(bm_sw, -6.0, 6.0, -5.0, 5.0, Z_ROAD, z_sw, mat_idx=0)
        sw_ob = quadflow.finalize_part(bm_sw, "Sidewalk_Terrace", col_arch, mats=[m_sw], smooth=False, asset_set="street_curbs")
        meshes.append(sw_ob)

    # Monolithic welded hard-surface wall shell (`Footprint2D` + `WallShellBuilder` with real through-wall openings)
    z_base = (z_sw - 0.010) if include_roads else 0.000
    fp = arch.Footprint2D.from_corners(
        [(-4.5, -4.5, 0.0), (4.5, -4.5, 0.0), (4.5, -0.2, 0.0), (-4.5, -0.2, 0.0)],
        closed=True,
        detail_tier=tier,
        wall_ids=["rear", "east", "front", "west"],
    )
    ws = arch.WallShellBuilder(
        fp,
        wall_t=wall_t,
        z_bot=z_base,
        z_top=z_parapet,
        mat_ext=0,
        mat_int=0,
        mat_reveal=1,
        mat_top=0,
        mat_bot=0,
    )
    op_entry = ws.add_opening("front", 3.65, 5.35, z_floor_int, z_floor_int + 2.25, kind="door", name="Front_Entry_Door")
    op_win_e = ws.add_opening("front", 0.95, 3.15, z_floor_int + 0.55, z_floor_int + 2.45, kind="window", name="Front_Storefront_Window_E")
    op_win_w = ws.add_opening("front", 5.85, 8.05, z_floor_int + 0.55, z_floor_int + 2.45, kind="window", name="Front_Storefront_Window_W")

    bm_sh = bmesh.new()
    ws.build(bm_sh)
    fp.extrude_slab(bm_sh, z_base + 0.004, z_floor_int, inset=wall_t - 0.04, mat_top=1, mat_bot=1, mat_side=1)
    fp.extrude_slab(bm_sh, z_ceiling_int, z_ceiling_int + 0.24, inset=wall_t - 0.04, mat_top=1, mat_bot=1, mat_side=1)
    sh_ob = quadflow.finalize_part(
        bm_sh, "Building_Shell", col_arch, mats=[m_stucco, m_trim],
        smooth=True, sharp_angle=35.0, triangulate=False, asset_set="facade",
    )
    arch.finalize_hard_surface(sh_ob, bevel_width=0.0, sharp_angle_deg=35.0, detail_tier=tier, triangulate=False, triangulate_ngons_only=True)
    sh_ob["vf_arch_role"] = "wall_shell"
    sh_ob["vf_detail_class"] = "arch_shell"

    # Usable hinged front entry door, gap-free windows (separate *_Glass), grounded base plinth & parapet coping
    door_res = doors.build_hinged_door_assembly(
        col_arch,
        op_entry,
        "Front_Entry_Door",
        style="glazed",
        double=True,
        swing_dir=1,
        mats={{"frame": m_metal, "leaf": m_metal, "glass": m_glass, "hardware": m_brass}},
        detail_tier=tier,
        animate=True,
        asset_set="facade_openings",
    )
    win_e_ob = arch.add_window_assembly(
        col_arch, op_win_e, "Front_Storefront_Window_E",
        mats=[m_metal, m_glass], mullion_cols=2, detail_tier=tier, asset_set="facade_openings",
        separate_glass=True,
    )
    win_w_ob = arch.add_window_assembly(
        col_arch, op_win_w, "Front_Storefront_Window_W",
        mats=[m_metal, m_glass], mullion_cols=2, detail_tier=tier, asset_set="facade_openings",
        separate_glass=True,
    )
    plinth_ob = arch.add_plinth(
        col_arch, ws, "Base_Plinth",
        ground_z=z_sw, height=0.32, projection=0.055, embed_wall=0.020,
        embed_below=(0.010 if include_roads else 0.0), mat=m_plinth, margin=None, asset_set="facade",
    )
    coping_ob, _cop_info = arch.build_parapet_coping(
        col_arch, ws, "Parapet_Coping", mat=m_metal, asset_set="facade",
    )

    # Flush-mounted ceiling pendant (0.000 m upward clip) + separate sc_role="neon" bulb object
    # Add bespoke `{methodology.subcategory}` fixtures/props into `col_int` via `vflib.props` / `vflib.quadflow` / `cad_bridge` (per asset_brief.json).
    pend_mesh, bulb_mesh = quadflow.build_pendant_with_neon_bulb_meshes("Interior_Pendant", m_brass, m_bulb, segs=tier.hero_segs)
    pend_ob, bulb_ob = quadflow.spawn_fixture_with_neon_bulb("Interior_Pendant_01", pend_mesh, bulb_mesh, col_lit, loc=(0.0, -2.2, z_ceiling_int - 0.0010), asset_set="interior_lighting")

    meshes.extend([sh_ob, door_res["frame"], *door_res["leaves"], *door_res.get("glass_leaves", []), *arch.collect_glass_objects([win_e_ob, win_w_ob]), plinth_ob, coping_ob, pend_ob, bulb_ob])'''

        build_py.write_text(
            f'''"""Velum Forge Architectural Builder — {pascal} (`kind={kind}`, `subcategory={methodology.subcategory}`, 1 unit = 1.0 m, +Y forward, +Z up).

Subcategory Methodology: {methodology.label}
Proportion Grammar Keys: {gram_keys}
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import arch, core, detail, doors, gameready, integrity, mats, props, quadflow, refs  # noqa: E402

# Opt-In Site Feature Defaults & Multi-Datum Elevations (meters, +Y forward, +Z up)
SUBCATEGORY = "{methodology.subcategory}"
INCLUDE_BOTANICS = {bot_on}
INCLUDE_ROADS = {roads_on}
DETAIL_TIER = "{resolved_tier}"

Z_ROAD = 0.000
Z_SW = 0.152 if INCLUDE_ROADS else 0.000
Z_FLOOR_INT = Z_SW + 0.025
Z_CEILING_INT = Z_SW + 3.600  # True ceiling soffit underside (zero upward lamp clipping)


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def build_all(
    collection_name: str = "{pascal}",
    clear_scene: bool = True,
    include_botanics: bool = INCLUDE_BOTANICS,
    include_roads: bool = INCLUDE_ROADS,
) -> tuple[bpy.types.Collection, list[bpy.types.Object]]:
    if clear_scene:
        clear_scene_and_setup_units()
    tier = detail.set_active_tier(DETAIL_TIER)
    z_sw = 0.152 if include_roads else 0.000
    z_floor_int = z_sw + 0.025
    z_ceiling_int = z_sw + 3.600
    z_parapet = z_ceiling_int + 0.720
    wall_t = 0.300

    root_col = core.fresh_collection(collection_name)
    col_arch = quadflow.sub_collection("Architecture_Shell", root_col)
    col_int = quadflow.sub_collection("Interior_Fixtures", root_col)
    col_lit = quadflow.sub_collection("Interior_Lighting", root_col)
{interior_block}

    # Opt-in 3D curved planter botanicals (ONLY when include_botanics=True!)
    if include_botanics and col_bot is not None:
        bm_bot = bmesh.new()
        px, py = -3.6, 0.6
        quadflow.add_revolved_profile(
            bm_bot,
            [(0.0, z_sw + 0.004), (0.18, z_sw + 0.004), (0.215, z_sw), (0.22, z_sw + 0.004),
             (0.28, z_sw + 0.46), (0.25, z_sw + 0.46), (0.21, z_sw + 0.40), (0.0, z_sw + 0.40)],
            segs=tier.hero_segs, center=(px, py, 0.0), mat_idx=0, cap_poles=False,
        )
        quadflow.add_cylinder(bm_bot, (px, py, z_sw + 0.38), (px, py, z_sw + 0.68), 0.024, 0.012, segs=tier.resolve_segs("minor"), mat_idx=0)
        for k in range(6):
            ang = (2.0 * math.pi * k) / 6.0
            lz = z_sw + 0.44 + 0.032 * k
            quadflow.add_curved_leaf(bm_bot, (px + 0.008 * math.cos(ang), py + 0.008 * math.sin(ang), lz), (math.cos(ang), math.sin(ang), 0.4), length=0.42, width=0.08, mat_idx=0)
        quadflow.deconflict_botanical_islands(bm_bot)
        bot_ob = quadflow.finalize_part(bm_bot, "Corner_Planter_Botanicals", col_bot, mats=[m_leaf], asset_set="botanicals")
        meshes.append(bot_ob)

    quadflow.ground_objects_safe(meshes, target_z=Z_ROAD)
    lit_errs = integrity.audit_lighting_fixtures(meshes, ceiling_z=z_ceiling_int)
    if lit_errs:
        raise RuntimeError("Lighting audit failed: " + "; ".join(lit_errs))
    refs.load_references(THIS_DIR, subject_objects=meshes)
    gameready.validate(meshes, max_tris=300000, deduplicate_meshes=True)
    return root_col, meshes


def main() -> int:
    from vflib import bake as vf_bake

    _col, meshes = build_all()
    meshes = vf_bake.split_objects_by_material(meshes, only_materials=vf_bake.is_preserved_label_material)
    core.scale_scene_uniform(core.ARCH_SCALE)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    core.log(f"Built {pascal} ({{sum(len(o.data.polygons) for o in meshes)}} tris, arch_scale={{core.ARCH_SCALE}}x)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        bake_py.write_text(
            f'''"""Velum Forge Dedicated 2K Per-Set Cycles PBR Baker (+ Opt-In Variants & Instance LOD0-LOD3) for {pascal}."""
from __future__ import annotations

import json
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (THIS_DIR, "{bl_engine}"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bpy  # noqa: E402
from vflib import bake, core, export, lod  # noqa: E402
import build_{slug} as builder  # noqa: E402

DEFAULT_GENERATE_LODS = {lods_on}
DEFAULT_GENERATE_VARIANTS = {variants_on}


def _load_spec() -> dict:
    sp = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(sp):
        try:
            with open(sp, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except Exception:
            return {{}}
    return {{}}


def _resolve_opt_in(env_key: str, spec_val, default_val: bool) -> bool:
    raw = os.environ.get(env_key)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if spec_val is not None:
        return bool(spec_val)
    return bool(default_val)


def main() -> int:
    ctx = bake.resolve_bake_context(THIS_DIR, builder_module=builder)
    gen_lods = bool(ctx.generate_lods or DEFAULT_GENERATE_LODS) if ctx.sources.get("generate_lods") == "default" else ctx.generate_lods
    gen_variants = bool(ctx.generate_variants or DEFAULT_GENERATE_VARIANTS) if ctx.sources.get("generate_variants") == "default" else ctx.generate_variants

    col, meshes = builder.build_all(clear_scene=True)
    bake.enable_cycles_gpu(bpy.context.scene)
    groups = bake.rebalance_atlas_groups_by_texel_density(
        bake.group_objects_by_asset_set(meshes, exclude_neon=True, exclude_glass=True),
        res=ctx.bake_res,
    )
    tex_dir = os.path.join(THIS_DIR, "textures")
    tex_sets = {{}}
    mats_by_set = {{}}
    for skey, g_objs in groups.items():
        bake.prepare_dedicated_set_uvs(g_objs)
        paths = bake.bake_pbr_set(g_objs, tex_dir, f"T_{pascal}_default_{{skey}}", res=ctx.bake_res, samples=ctx.samples, isolate_for_ao=True)
        mat = bake.make_baked_pbr_material(f"Baked_{pascal}_{{skey}}", paths)
        bake.assign_baked_and_strip_graphic_uv(g_objs, mat)
        tex_sets[skey] = paths
        mats_by_set[skey] = mat
    meshes = bake.split_objects_by_material(meshes)

    lod_summary = {{}}
    if gen_lods:
        lod_summary = lod.build_lod_chain(meshes, os.path.join(THIS_DIR, "lods"), "{slug}", collection_prefix="{pascal}", planar_sets={{"facade"}})
    specs = [
        dict(
            name=o.name,
            objects=[o],
            role="neon" if bake.is_neon_bulb(o) else ("glass" if o.get("sc_role") == "glass" else "baked_solid"),
            material="Neon" if bake.is_neon_bulb(o) else ("Glass" if o.get("sc_role") == "glass" else "SmoothPlastic"),
            texture_set=None if (bake.is_neon_bulb(o) or o.get("sc_role") == "glass") else o.get("vf_asset_set"),
        )
        for o in meshes
    ]
    export.export_roblox(
        "{pascal}",
        os.path.join(THIS_DIR, "roblox"),
        specs,
        source_collection=col,
        spm=core.ARCH_STUDS_PER_METER,
        prebaked_texture_sets=tex_sets,
        prebaked_materials_by_set=mats_by_set,
        attributes={{"VelumForgeVersion": ctx.velum_forge_version}},
        max_tris=300000,
    )
    if ctx.apply_arch_scale_4x:
        core.scale_scene_uniform(core.ARCH_SCALE)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}_variants_lods.blend"))
    bake.build_bake_report(
        ctx,
        lods=lod_summary,
        variants={{"default": {{"textures": tex_sets}}}},
        extra={{"subcategory": builder.SUBCATEGORY, "generate_lods": gen_lods, "generate_variants": gen_variants}},
        out_path=os.path.join(THIS_DIR, "variants_and_lods_report.json"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
            encoding="utf-8",
        )
        return {
            "slug": slug,
            "dir": str(out_dir),
            "spec": str(spec_path),
            "brief": str(brief_info["brief_path"]),
            "build_script": str(build_py),
            "bake_script": str(bake_py),
        }

    # Full Blender + BVH Integrity + 2K Bake + Opt-In LOD scaffold (`prop`, `fish`, `organic`, `boat`, `vehicle`)
    build_py.write_text(
        f'''"""Velum Forge Parametric Watertight 3D Builder — {pascal} (`kind={kind}`, `subcategory={methodology.subcategory}`, 1 unit = 1.0 m, Z=0 ground)."""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Matrix, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if "{bl_engine}" not in sys.path:
    sys.path.insert(0, "{bl_engine}")

from vflib import core, gameready, integrity, mats  # noqa: E402


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


def _unwrap_clean(ob: bpy.types.Object) -> None:
    core.ensure_object_mode()
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(58.0), island_margin=0.012, scale_to_bounds=False)
    bpy.ops.uv.pack_islands(rotate=True, margin=0.010)
    bpy.ops.object.mode_set(mode="OBJECT")
    ob.select_set(False)


def build_all(collection_name: str = "{pascal}", clear_scene: bool = True) -> tuple[bpy.types.Collection, list[bpy.types.Object]]:
    if clear_scene:
        clear_scene_and_setup_units()
    col = core.fresh_collection(collection_name)

    mat_primary = mats.pbr("{pascal}_Primary", color="#12687A", roughness=0.24, metallic=0.15)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=3, radius=0.35)
    bmesh.ops.scale(bm, vec=Vector((0.65, 1.45, 0.55)), verts=bm.verts[:])
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    integrity.ensure_positive_signed_volume(bm)

    me = bpy.data.meshes.new("Body")
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    me.materials.append(mat_primary)

    ob = bpy.data.objects.new("Body", me)
    col.objects.link(ob)
    ob["sc_part"] = "Body"
    ob["sc_role"] = "solid"
    _unwrap_clean(ob)

    meshes = [ob]
    lo, _hi = core.world_bbox(meshes)
    if abs(lo.z) > 1e-7:
        for m_ob in meshes:
            m_ob.data.transform(Matrix.Translation((0.0, 0.0, -lo.z)))
            m_ob.data.update()

    gameready.validate(meshes)
    return col, meshes


def main() -> int:
    _col, meshes = build_all()
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}.blend"))
    core.log(f"Built {pascal} ({{sum(len(o.data.polygons) for o in meshes)}} tris)")
    return 0


if __name__ == "__main__":
    main()
''',
        encoding="utf-8",
    )

    bake_py.write_text(
        f'''"""Velum Forge 2048x2048 Cycles PBR Baker (+ Opt-In LOD0-LOD3 & Variants) Runner for {pascal}."""
from __future__ import annotations

import json
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
for _p in (THIS_DIR, "{bl_engine}"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bpy  # noqa: E402
from vflib import bake, core, lod  # noqa: E402
import build_{slug} as builder  # noqa: E402

DEFAULT_GENERATE_LODS = {lods_on}
DEFAULT_GENERATE_VARIANTS = {variants_on}


def _load_spec() -> dict:
    sp = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(sp):
        try:
            with open(sp, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except Exception:
            return {{}}
    return {{}}


def _resolve_opt_in(env_key: str, spec_val, default_val: bool) -> bool:
    raw = os.environ.get(env_key)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if spec_val is not None:
        return bool(spec_val)
    return bool(default_val)


def main() -> int:
    ctx = bake.resolve_bake_context(THIS_DIR, builder_module=builder)
    gen_lods = bool(ctx.generate_lods or DEFAULT_GENERATE_LODS) if ctx.sources.get("generate_lods") == "default" else ctx.generate_lods
    gen_variants = bool(ctx.generate_variants or DEFAULT_GENERATE_VARIANTS) if ctx.sources.get("generate_variants") == "default" else ctx.generate_variants

    col, meshes = builder.build_all(clear_scene=True)
    part_objs = {{o["sc_part"]: o for o in meshes}}
    bake.enable_cycles_gpu(bpy.context.scene)
    lod_summary = {{}}
    if gen_lods:
        lod_summary = lod.build_lod_chain(part_objs, os.path.join(THIS_DIR, "lods"), "{slug}", collection_prefix="{pascal}")
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(THIS_DIR, "{slug}_variants_lods.blend"))
    bake.build_bake_report(
        ctx,
        lods=lod_summary,
        extra={{"generate_lods": gen_lods, "generate_variants": gen_variants}},
        out_path=os.path.join(THIS_DIR, "variants_and_lods_report.json"),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
''',
        encoding="utf-8",
    )
    return {
        "slug": slug,
        "dir": str(out_dir),
        "spec": str(spec_path),
        "brief": str(brief_info["brief_path"]),
        "build_script": str(build_py),
        "bake_script": str(bake_py),
    }
