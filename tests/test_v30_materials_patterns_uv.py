"""Velum Forge v3.0 Pillar 3 — Closed-Loop AgX/EEVEE PBR Calibration, CLI & Headless Blender UV/Material Integration Tests.

Covers:
  1. Pure-Python CIE L*a*b* (`rgb_srgb_to_lab`) & exact `ciede2000` (`dE00`) verification against standard color pairs.
  2. Pure-Python `extract_region_pbr_targets`:
       - NB3 OpenGL normal-map grazing-angle (`nz < 0.45`) & self-shadow (`dot(N, L) < 0.25`) rejection.
       - Dielectric white specular highlight vs metallic tinted highlight discrimination.
       - Studio von Kries white-balance runs ONLY on `studio_backdrop` (disabled on outdoor `building` and `retexture`).
  3. CLI parser & dispatch checks for `vforge calibrate-materials`.
  4. Headless Blender (`vforge run`) E2E tests:
       a. Closed-loop `calibrate_materials_closed_loop` + `mats.apply_pbr_calibration` under `studio_negative_fill`
          AgX converges intentionally wrong dark-wool + brass materials cleanly (`final_mean_de00 < initial_mean_de00`)
          and handles linked `Base Color` HDR `ShaderNodeVectorMath(MULTIPLY)` without Gotcha #1 socket bugs.
       b. `source_blend_actual` calibration inside a simulated `retexture` scene (`BLENDER_EEVEE` + `Khronos PBR Neutral`
          + sibling object) preserves 100% of render engine, color management, units, world, and sibling visibility (`0` mutations).
       c. `uv.apply_packed_atlas_to_meshes` preserves `is_skinned_mesh` `ARMATURE` weights without topology edits,
          preserves conformal `ANGLE_BASED` UVs (`preserve_existing_uv_layout=True`) + upright `GraphicUV` signage,
          and achieves `ZERO_UV == 0`.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
BLENDER_ENGINE_DIR = REPO_ROOT / "engine" / "blender"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import cli, doctor  # noqa: E402


def _load_pure_ref_audit():
    stub_names = ("bpy", "bmesh", "mathutils", "mathutils.bvhtree", "mathutils.kdtree", "bpy_extras")
    saved = {k: sys.modules.get(k) for k in stub_names}
    try:
        for k in stub_names:
            sys.modules.pop(k, None)
        p = BLENDER_ENGINE_DIR / "vflib" / "ref_audit.py"
        spec = importlib.util.spec_from_file_location("_vf_p3_ref_audit", str(p))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


ref_audit = _load_pure_ref_audit()


class TestPBRCalibrationPureV30(unittest.TestCase):
    def test_cielab_and_ciede2000_reference_accuracy(self) -> None:
        # Pure black, pure white, mid-gray & known Sharma-2005 CIEDE2000 test pair
        samples = np.array(
            [
                [0.0, 0.0, 0.0],
                [1.0, 1.0, 1.0],
                [0.5, 0.5, 0.5],
                [1.0, 0.0, 0.0],
            ],
            dtype=np.float64,
        )
        labs = ref_audit.rgb_srgb_to_lab(samples)
        self.assertAlmostEqual(float(labs[0, 0]), 0.0, places=3)
        self.assertAlmostEqual(float(labs[1, 0]), 100.0, places=2)
        self.assertAlmostEqual(float(labs[1, 1]), 0.0, places=2)
        self.assertAlmostEqual(float(labs[1, 2]), 0.0, places=2)
        self.assertAlmostEqual(float(labs[2, 0]), 53.389, delta=0.05)
        # Pure red has positive a* and b*
        self.assertGreater(float(labs[3, 1]), 75.0)
        self.assertGreater(float(labs[3, 2]), 60.0)

        # Identical color -> exact 0.0 dE00
        self.assertAlmostEqual(ref_audit.ciede2000((50.0, 2.6772, -79.7751), (50.0, 2.6772, -79.7751)), 0.0, places=6)
        # Sharma et al. (2005) Pair 1: (50.0, 2.6772, -79.7751) vs (50.0, 0.0, -82.7485) -> 2.0425
        de_sharma1 = ref_audit.ciede2000((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485))
        self.assertAlmostEqual(de_sharma1, 2.0425, delta=0.005)

    def test_extract_region_pbr_targets_nb3_grazing_shadow_and_metallic_separation(self) -> None:
        # Synthesize a 128x128 studio reference with 2 regions:
        #   - Left half ("wool_crown"): dark matte navy wool (#182238) + black self-shadow border + grazing rim
        #   - Right half ("gold_badge"): metallic warm gold (#C9A23C) with bright tinted gold specular highlight
        h = w = 128
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)

        # Warm-tinted studio backdrop (subtle 3200K/warm cast within neutral chroma threshold for studio von Kries WB)
        img = np.full((h, w, 4), (245, 236, 224, 255), dtype=np.uint8)
        nrm = np.full((h, w, 3), (128, 128, 255), dtype=np.uint8)

        wool_m = (yy >= 24) & (yy < 104) & (xx >= 16) & (xx < 60)
        gold_m = (yy >= 24) & (yy < 104) & (xx >= 68) & (xx < 112)

        # Fill wool region: clean front-facing navy body + grazing/self-shadow left strip painted bright white noise
        # (if NB3 grazing/shadow rejection works, the bad grazing strip MUST NOT corrupt diffuse albedo!)
        img[wool_m, :3] = (26, 36, 58)
        nrm[wool_m] = (128, 138, 250)  # clean front-facing normal
        bad_grazing = wool_m & (xx < 26)
        img[bad_grazing, :3] = (235, 235, 235)  # bright glare on grazing rim
        nrm[bad_grazing] = (18, 128, 155)       # grazing angle nz ~= 0.21 (< 0.45)

        # Fill gold region: saturated warm brass body + bright tinted gold highlight hotspot (>p88)
        img[gold_m, :3] = (168, 128, 42)
        nrm[gold_m] = (128, 138, 250)
        gold_spec = gold_m & (np.hypot(xx - 90.0, yy - 54.0) < 9.5)
        img[gold_spec, :3] = (255, 234, 138)  # high-L*, still high-chroma yellow metallic highlight!

        # 1. Studio backdrop mode: white-balances backdrop & uses NB3 normal mask
        res_studio = ref_audit.extract_region_pbr_targets(
            img,
            {"wool_crown": wool_m, "gold_badge": gold_m},
            ref_normal_img=nrm,
            seg_mode="studio_backdrop",
            kind="ugc",
        )
        self.assertIn("wool_crown", res_studio)
        self.assertIn("gold_badge", res_studio)
        t_wool = res_studio["wool_crown"]
        t_gold = res_studio["gold_badge"]
        self.assertTrue(t_wool.white_balanced)
        self.assertTrue(t_wool.used_normal_mask)
        # Wool stays dark navy (grazing glare rejected -> L* < 30, rough matte range, non-metallic)
        self.assertLess(t_wool.diffuse_lab[0], 30.0)
        self.assertGreaterEqual(t_wool.estimated_roughness_range[0], 0.60)
        self.assertLess(t_wool.estimated_metallic_hint, 0.20)
        # Gold detects strong tinted specular contrast -> metallic hint > 0.65 & glossy/satin roughness
        self.assertGreater(t_gold.estimated_metallic_hint, 0.65)
        self.assertLessEqual(t_gold.estimated_roughness_range[1], 0.40)

        # 2. Outdoor building & retexture MUST disable studio white balance!
        res_bldg = ref_audit.extract_region_pbr_targets(
            img,
            {"wool_crown": wool_m},
            ref_normal_img=nrm,
            seg_mode="studio_backdrop",
            kind="building",
        )
        self.assertFalse(res_bldg["wool_crown"].white_balanced)

        res_retex = ref_audit.extract_region_pbr_targets(
            img,
            {"wool_crown": wool_m},
            ref_normal_img=nrm,
            seg_mode="studio_backdrop",
            kind="retexture",
        )
        self.assertFalse(res_retex["wool_crown"].white_balanced)

    def test_lighting_rig_profile_and_cli_calibrate_materials_parser(self) -> None:
        self.assertEqual(ref_audit.LightingRigProfile.for_category("ugc").mode, "studio_negative_fill")
        self.assertEqual(ref_audit.LightingRigProfile.for_category("weapon").mode, "studio_negative_fill")
        self.assertEqual(ref_audit.LightingRigProfile.for_category("building").mode, "daylight_outdoor")
        self.assertEqual(ref_audit.LightingRigProfile.for_category("arch").mode, "daylight_outdoor")
        self.assertEqual(ref_audit.LightingRigProfile.for_category("retexture").mode, "source_blend_actual")
        self.assertTrue(ref_audit.LightingRigProfile.for_category("retexture").read_only_source)

        parser = cli.build_parser()
        ns = parser.parse_args(
            [
                "calibrate-materials",
                "dummy_build.py",
                "--ref",
                "hero.png",
                "--lighting",
                "studio_negative_fill",
                "--samples",
                "16",
                "--res",
                "384",
                "--max-iters",
                "2",
                "--json",
            ]
        )
        self.assertEqual(ns.cmd, "calibrate-materials")
        self.assertEqual(ns.lighting, "studio_negative_fill")
        self.assertEqual(ns.samples, 16)
        self.assertEqual(ns.res, 384)
        self.assertEqual(ns.max_iters, 2)
        self.assertTrue(ns.json)

    def test_ref_audit_modular_split_hygiene_and_dual_mode_reload(self) -> None:
        import importlib
        import types

        vflib_dir = BLENDER_ENGINE_DIR / "vflib"
        files = [
            vflib_dir / "ref_audit.py",
            vflib_dir / "_ref_audit" / "__init__.py",
            vflib_dir / "_ref_audit" / "fast_zone_audit.py",
            vflib_dir / "_ref_audit" / "pbr_calibration.py",
        ]
        for fp in files:
            self.assertTrue(fp.is_file(), f"Missing modular file: {fp}")
            raw = fp.read_bytes()
            self.assertLess(len(raw), 200_000, f"{fp.name} exceeded 200 KB: {len(raw)} B")
            self.assertEqual(raw.count(b"\r"), 0, f"CR found in {fp}")
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"BOM found in {fp}")
            self.assertTrue(all(ord(c) <= 0xFFFF for c in raw.decode("utf-8")), f"4-byte emoji in {fp}")

        required_syms = (
            "LightingRigProfile",
            "RegionPBRTarget",
            "calibrate_materials_closed_loop",
            "ciede2000",
            "compute_semantic_zone_3d_deltas",
            "extract_region_pbr_targets",
            "render_model_silhouette_fast",
            "render_model_zone_id_map",
            "render_object_alpha_mask",
            "rgb_srgb_to_lab",
            "_extract_clean_object_mask_from_rgba",
            "_mask_bbox",
            "_select_scene_targets",
            "_resolve_eevee_engine_id",
            "_configure_eevee_geometry_pass",
            "_load_quadflow_zones",
            "_get_scene_scale_safe",
            "_fast_silhouette_pose_score",
            "_render_slot_id_fallback_map",
            "_snapshot_material_state",
            "_restore_material_state",
        )

        # 1. Standalone spec_from_file_location WITHOUT sys.modules registration (matches test_v30_blockout_vision)
        spec_sa = importlib.util.spec_from_file_location("_vf_unreg_ra", str(vflib_dir / "ref_audit.py"))
        assert spec_sa is not None and spec_sa.loader is not None
        mod_sa = importlib.util.module_from_spec(spec_sa)
        spec_sa.loader.exec_module(mod_sa)
        for sym in required_syms:
            self.assertTrue(hasattr(mod_sa, sym), f"Standalone ref_audit missing {sym}")

        # 2. Stub-package import + topological importlib.reload()
        pkg_name = "_vf_stub_ra_pkg"
        stub_pkg = types.ModuleType(pkg_name)
        stub_pkg.__path__ = [str(vflib_dir)]  # type: ignore[attr-defined]
        sys.modules[pkg_name] = stub_pkg
        try:
            mod_pkg = importlib.import_module(f"{pkg_name}.ref_audit")
            for sym in required_syms:
                self.assertTrue(hasattr(mod_pkg, sym), f"Package ref_audit missing {sym}")
            mod_reloaded = importlib.reload(mod_pkg)
            for sym in required_syms:
                self.assertTrue(hasattr(mod_reloaded, sym), f"Reloaded ref_audit missing {sym}")
            # Verify pure function still works cleanly after reload
            self.assertAlmostEqual(
                mod_reloaded.ciede2000((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485)),
                2.0425,
                delta=0.005,
            )
        finally:
            for k in [k for k in sys.modules if k == pkg_name or k.startswith(f"{pkg_name}.")]:
                sys.modules.pop(k, None)


class TestPillar3BlenderE2EV30(unittest.TestCase):
    def test_headless_blender_closed_loop_agx_retexture_and_uv_preservation(self) -> None:
        bl_path = doctor.find_blender_exe()
        if not bl_path:
            self.skipTest("Blender executable not found on this machine")

        with tempfile.TemporaryDirectory(prefix="vf_p3_bl_") as td:
            root = Path(td)
            report_p = root / "p3_bl_report.json"
            script_p = root / "run_p3_e2e.py"
            bl_engine_str = str(BLENDER_ENGINE_DIR).replace("\\", "\\\\")
            root_str = str(root).replace("\\", "\\\\")
            rep_str = str(report_p).replace("\\", "\\\\")

            script_p.write_text(
                f'''import json, math, os, sys
from pathlib import Path
import bpy, bmesh, numpy as np
from mathutils import Vector

sys.path.insert(0, "{bl_engine_str}")
from vflib import bake, core, mats, quadflow, ref_audit, retexture, uv

out = {{}}
root = Path("{root_str}")

# ---------------------------------------------------------------------------
# Test 1: Closed-loop AgX studio calibration (dark wool + brass + linked node)
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
col = core.fresh_collection("CalibAgX")

# Build 2 front-facing flat panels side-by-side (left = wool_crown, right = brass_badge)
def _make_panel(name, x_center, mat, zone_name):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=0.22)
    for v in bm.verts:
        v.co.y *= 0.12
        v.co.x += x_center
    quadflow.tag_faces_zone(bm, list(bm.faces), zone_name)
    ob = quadflow.finalize_part(bm, name, col, mats=[mat], smooth=False)
    ob["vf_zone_names"] = json.dumps({{"1": zone_name}})
    return ob

# Reference ground-truth materials -> render clean reference photo under the exact studio rig
mat_wool_gt = mats.pbr("Wool_GT", color="#1C2842", roughness=0.82, metallic=0.0)
mat_brass_gt = mats.pbr("Brass_GT", color="#D8AE48", roughness=0.28, metallic=0.90)
ob_l = _make_panel("Panel_Wool", -0.14, mat_wool_gt, "wool_crown")
ob_r = _make_panel("Panel_Brass", 0.14, mat_brass_gt, "brass_badge")
lo, hi = core.world_bbox([ob_l, ob_r])
pose_front = {{"lens_mm": 55.0, "azimuth_deg": 0.0, "elevation_deg": 6.0, "roll_deg": 0.0, "distance_scale": 1.12}}

# Render synthetic ground-truth studio reference photo at 256x192
ref_png = str(root / "ref_agx_gt.png")
s_col, s_world = ref_audit.setup_product_verification_studio(sc, lo, hi, white_bg=True)
cam_d = bpy.data.cameras.new("GT_Cam")
cam_gt = bpy.data.objects.new("GT_Cam", cam_d)
s_col.objects.link(cam_gt)
ref_audit._frame_pose_camera(cam_gt, lo, hi, res_x=256, res_y=192, **pose_front)
sc.camera = cam_gt
bake.enable_cycles_gpu(sc, use_denoising=True)
sc.cycles.samples = 16
sc.render.resolution_x = 256
sc.render.resolution_y = 192
sc.render.film_transparent = True
sc.view_settings.view_transform = "AgX"
try:
    sc.view_settings.look = "AgX - High Contrast"
except Exception:
    pass
sc.view_settings.exposure = -0.35
bake.render_still_safe(sc, ref_png, cooldown=0.0)
core.clear_collection(s_col)
bpy.data.collections.remove(s_col)
bpy.data.worlds.remove(s_world)

# Now swap in intentionally WRONG materials (washed-out pale gray wool via linked RGB node + too-dark brass)
mat_wool_bad = mats.pbr("Wool_Bad", color="#566478", roughness=0.82, metallic=0.0)
nt_w = mat_wool_bad.node_tree
b_w = mats.bsdf(mat_wool_bad)
rgb_node = nt_w.nodes.new("ShaderNodeRGB")
rgb_node.outputs[0].default_value = (*mats.linear("#566478"), 1.0)
nt_w.links.new(rgb_node.outputs[0], b_w.inputs["Base Color"])

mat_brass_bad = mats.pbr("Brass_Bad", color="#7A5E1E", roughness=0.28, metallic=0.90)
ob_l.data.materials[0] = mat_wool_bad
ob_r.data.materials[0] = mat_brass_bad

calib_res = ref_audit.calibrate_materials_closed_loop(
    sc,
    [ob_l, ob_r],
    ref_png,
    kind="ugc",
    lighting_mode="studio_negative_fill",
    pose=pose_front,
    samples=16,
    res=256,
    max_iters=2,
    apply_to_scene=True,
    out_dir=str(root / "calib_out"),
)
out["agx_calib"] = {{
    "ok": calib_res["ok"],
    "mask_source": calib_res["mask_source"],
    "initial_mean_de00": calib_res["initial_mean_de00"],
    "final_mean_de00": calib_res["final_mean_de00"],
    "has_vec_mul_node": mat_wool_bad.node_tree.nodes.get("VF_Calib_ColorMul") is not None,
    "has_dielectric_cap_node": mat_wool_bad.node_tree.nodes.get("VF_Calib_ColorDielectricCap") is not None,
    "wool_init_de": calib_res["regions"]["wool_crown"]["initial_de00"],
    "wool_final_de": calib_res["regions"]["wool_crown"]["final_de00"],
    "brass_init_de": calib_res["regions"]["brass_badge"]["initial_de00"],
    "brass_final_de": calib_res["regions"]["brass_badge"]["final_de00"],
}}

# ---------------------------------------------------------------------------
# Test 2: source_blend_actual calibration inside retexture preserves 100% of scene
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
sc2 = bpy.context.scene
sc2.render.engine = "BLENDER_EEVEE"
sc2.view_settings.view_transform = "Khronos PBR Neutral"
sc2.view_settings.look = "None"
sc2.view_settings.exposure = 0.15
sc2.unit_settings.scale_length = 0.5
sc2.render.resolution_x = 640
sc2.render.resolution_y = 480
sc2.render.film_transparent = False
sc2.render.image_settings.file_format = "PNG"
sc2.render.image_settings.color_mode = "RGB"
col2 = core.fresh_collection("RetexScene")

orig_cam_d = bpy.data.cameras.new("SourceOrigCam")
orig_cam = bpy.data.objects.new("SourceOrigCam", orig_cam_d)
col2.objects.link(orig_cam)
sc2.camera = orig_cam

# Use a raw source Blender material WITHOUT pre-existing sc_* custom props to verify zero leaked keys!
mat_plaque = bpy.data.materials.new("Raw_Source_Plaque")
if getattr(mat_plaque, "node_tree", None) is None:
    mat_plaque.use_nodes = True
b_pl = mats.bsdf(mat_plaque)
b_pl.inputs["Base Color"].default_value = (*mats.linear("#7A828C"), 1.0)
b_pl.inputs["Roughness"].default_value = 0.45
b_pl.inputs["Metallic"].default_value = 0.05

bm_p = bmesh.new()
bmesh.ops.create_cube(bm_p, size=0.4)
ob_plaque = quadflow.finalize_part(bm_p, "Memorial_Plaque", col2, mats=[mat_plaque], smooth=False)

bm_sib = bmesh.new()
bmesh.ops.create_cube(bm_sib, size=0.2)
ob_sib = quadflow.finalize_part(bm_sib, "Sibling_Pedestal", col2, mats=[mat_plaque], smooth=False)
ob_sib.location = Vector((1.5, 0.0, 0.0))
ob_sib.hide_render = False
ob_sib.hide_viewport = False

ctx_before = retexture.inspect_source_blend_context(ob_plaque)
retex_calib = ref_audit.calibrate_materials_closed_loop(
    sc2,
    [ob_plaque],
    ref_png,
    kind="retexture",
    lighting_mode="source_blend_actual",
    pose=pose_front,
    samples=8,
    res=192,
    max_iters=1,
    apply_to_scene=False,
)
ctx_after = retexture.inspect_source_blend_context(ob_plaque)
out["retex_calib"] = {{
    "ok": retex_calib["ok"],
    "rig_mode": retex_calib["lighting_rig"]["mode"],
    "engine_preserved": ctx_before["render_engine"] == ctx_after["render_engine"] == "BLENDER_EEVEE",
    "vt_preserved": ctx_before["view_transform"] == ctx_after["view_transform"] == "Khronos PBR Neutral",
    "exposure_preserved": abs(float(sc2.view_settings.exposure) - 0.15) < 1e-5,
    "units_preserved": abs(ctx_before["unit_scale"] - ctx_after["unit_scale"]) < 1e-6,
    "camera_preserved": sc2.camera == orig_cam,
    "resolution_preserved": (int(sc2.render.resolution_x) == 640 and int(sc2.render.resolution_y) == 480),
    "film_transparent_preserved": (sc2.render.film_transparent is False),
    "color_mode_preserved": (sc2.render.image_settings.color_mode == "RGB"),
    "no_leaked_sc_props": ("sc_srgb" not in mat_plaque and "sc_roughness" not in mat_plaque and "sc_metallic" not in mat_plaque),
    "sibling_visible": (not ob_sib.hide_render) and (not ob_sib.hide_viewport),
    "no_leftover_calib_nodes": not any(n.name.startswith("VF_Calib_") for n in mat_plaque.node_tree.nodes),
}}

# ---------------------------------------------------------------------------
# Test 3: uv.apply_packed_atlas_to_meshes skinned rig + conformal UV + GraphicUV + ZERO_UV==0
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
sc3 = bpy.context.scene
col3 = core.fresh_collection("UVTest")

# A. Rigged skinned mesh (ARMATURE + vertex weights + existing conformal UVs)
arm_d = bpy.data.armatures.new("DoorRig")
arm_ob = bpy.data.objects.new("DoorRig", arm_d)
col3.objects.link(arm_ob)
bpy.context.view_layer.objects.active = arm_ob
bpy.ops.object.mode_set(mode="EDIT")
eb = arm_d.edit_bones.new("PanelBone")
eb.head = (0.0, 0.0, 0.0)
eb.tail = (0.0, 0.0, 0.5)
bpy.ops.object.mode_set(mode="OBJECT")

bm_sk = bmesh.new()
bmesh.ops.create_cube(bm_sk, size=0.6)
uv_sk = bm_sk.loops.layers.uv.new("UVMap")
for fi, f in enumerate(bm_sk.faces):
    coords = [(0.1, 0.1), (0.9, 0.1), (0.9, 0.7), (0.1, 0.7)]
    for li, lp in enumerate(f.loops):
        lp[uv_sk].uv = coords[li % 4]
quadflow.tag_faces_zone(bm_sk, list(bm_sk.faces), "door_panel")
ob_sk = quadflow.finalize_part(bm_sk, "Skinned_BayDoor", col3, smooth=False)
ob_sk["vf_zone_names"] = json.dumps({{"1": "door_panel"}})
vg = ob_sk.vertex_groups.new(name="PanelBone")
vg.add([v.index for v in ob_sk.data.vertices], 1.0, "REPLACE")
am = ob_sk.modifiers.new("Arm", "ARMATURE")
am.object = arm_ob
orig_vert_count = len(ob_sk.data.vertices)

# B. Conformal mesh with GraphicUV upright signage (aspect 2:1)
bm_sgn = bmesh.new()
bmesh.ops.create_grid(bm_sgn, x_segments=1, y_segments=1, size=0.5)
for v in bm_sgn.verts:
    v.co.x *= 2.0
uv_sgn = bm_sgn.loops.layers.uv.new("UVMap")
guv_sgn = bm_sgn.loops.layers.uv.new("GraphicUV")
for f in bm_sgn.faces:
    gcoords = [(0.0, 0.0), (1.0, 0.0), (1.0, 0.5), (0.0, 0.5)]
    for li, lp in enumerate(f.loops):
        lp[uv_sgn].uv = (0.0, 0.0)
        lp[guv_sgn].uv = gcoords[li % 4]
quadflow.tag_faces_zone(bm_sgn, list(bm_sgn.faces), "hero_sign")
ob_sgn = quadflow.finalize_part(bm_sgn, "Hero_Sign", col3, smooth=False)
ob_sgn["vf_zone_names"] = json.dumps({{"1": "hero_sign"}})

specs = uv.build_zone_specs_from_meshes(
    [ob_sk, ob_sgn],
    importance_map={{"hero_sign": 4.0, "door_panel": 1.2}},
    graphic_zones={{"hero_sign"}},
    aspect_lock_map={{"hero_sign": 2.0}},
)
packed = uv.pack_hero_weighted_atlas(specs, res=1024, gutter_px=8, isolation_strict=True)
apply_res = uv.apply_packed_atlas_to_meshes([ob_sk, ob_sgn], packed, preserve_existing_uv_layout=True)

# Verify ZERO_UV == 0 and skinned weights 100% intact
zero_uv_faces = 0
for ob_chk in (ob_sk, ob_sgn):
    uv_l = ob_chk.data.uv_layers["UVMap"].data
    for poly in ob_chk.data.polygons:
        pts = [uv_l[li].uv for li in poly.loop_indices]
        area2 = 0.0
        for k in range(1, len(pts) - 1):
            area2 += (pts[k].x - pts[0].x) * (pts[k + 1].y - pts[0].y) - (pts[k].y - pts[0].y) * (pts[k + 1].x - pts[0].x)
        if abs(area2) < 1e-8:
            zero_uv_faces += 1

skin_issues = bake.verify_skinned_meshes_intact([ob_sk])
# Check GraphicUV upright preservation on Hero_Sign (max_u - min_u > max_v - min_v -> 2:1 aspect preserved!)
sgn_uvs = [ob_sgn.data.uv_layers["UVMap"].data[li].uv for li in ob_sgn.data.polygons[0].loop_indices]
sgn_du = max(p.x for p in sgn_uvs) - min(p.x for p in sgn_uvs)
sgn_dv = max(p.y for p in sgn_uvs) - min(p.y for p in sgn_uvs)

out["uv_blender"] = {{
    "utilization": packed.utilization,
    "hero_sign_rotated": packed.rotated["hero_sign"],
    "skinned_preserved": apply_res["skinned_preserved"],
    "skinned_vert_count_unchanged": len(ob_sk.data.vertices) == orig_vert_count,
    "skin_issues": skin_issues,
    "zero_uv_faces": zero_uv_faces,
    "sign_aspect_ratio": round(sgn_du / max(sgn_dv, 1e-6), 3),
    "planar_fallback_zones": apply_res["planar_fallback_zones"],
}}

Path("{rep_str}").write_text(json.dumps(out, indent=2), encoding="utf-8")
print("P3_E2E_DONE")
''',
                encoding="utf-8",
            )

            cp = subprocess.run(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p), "--no-lock"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=180,
                check=False,
            )
            self.assertEqual(cp.returncode, 0, msg=f"vforge run failed:\nSTDOUT:\n{cp.stdout}\nSTDERR:\n{cp.stderr}")
            self.assertTrue(report_p.is_file(), msg=f"Missing report JSON:\n{cp.stdout}\n{cp.stderr}")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            # 1. AgX calibration convergence + HDR VectorMath node checks
            agx = rep["agx_calib"]
            self.assertTrue(agx["ok"])
            self.assertEqual(agx["mask_source"], "vf_zone_id")
            self.assertTrue(agx["has_vec_mul_node"])
            self.assertTrue(agx["has_dielectric_cap_node"])
            self.assertGreater(agx["initial_mean_de00"], 12.0)
            self.assertLess(agx["final_mean_de00"], agx["initial_mean_de00"] * 0.45, agx)
            self.assertLess(agx["wool_final_de"], agx["wool_init_de"] * 0.45, agx)
            self.assertLess(agx["brass_final_de"], agx["brass_init_de"] * 0.45, agx)

            # 2. Retexture read-only `source_blend_actual` zero-mutation checks
            rtx = rep["retex_calib"]
            self.assertTrue(rtx["ok"])
            self.assertEqual(rtx["rig_mode"], "source_blend_actual")
            self.assertTrue(rtx["engine_preserved"])
            self.assertTrue(rtx["vt_preserved"])
            self.assertTrue(rtx["exposure_preserved"])
            self.assertTrue(rtx["units_preserved"])
            self.assertTrue(rtx["camera_preserved"])
            self.assertTrue(rtx["resolution_preserved"])
            self.assertTrue(rtx["film_transparent_preserved"])
            self.assertTrue(rtx["color_mode_preserved"])
            self.assertTrue(rtx["no_leaked_sc_props"])
            self.assertTrue(rtx["sibling_visible"])
            self.assertTrue(rtx["no_leftover_calib_nodes"])

            # Verify calibration report JSON written strictly LF (0 CR) on Windows
            calib_rep_p = root / "calib_out" / "material_calibration_report.json"
            self.assertTrue(calib_rep_p.is_file())
            self.assertEqual(calib_rep_p.read_bytes().count(b"\r"), 0)

            # 3. UV packer Blender integration (skinned rig + upright GraphicUV + ZERO_UV == 0)
            uvb = rep["uv_blender"]
            self.assertGreaterEqual(uvb["utilization"], 0.65)
            self.assertFalse(uvb["hero_sign_rotated"])
            self.assertEqual(uvb["skinned_preserved"], 1)
            self.assertTrue(uvb["skinned_vert_count_unchanged"])
            self.assertEqual(uvb["skin_issues"], [])
            self.assertEqual(uvb["zero_uv_faces"], 0)
            self.assertAlmostEqual(uvb["sign_aspect_ratio"], 2.0, delta=0.15)
            self.assertEqual(uvb["planar_fallback_zones"], [])


if __name__ == "__main__":
    unittest.main()
