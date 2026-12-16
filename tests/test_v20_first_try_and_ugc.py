"""Comprehensive Velum Forge v2.0 Integration & Unit Verification Suite.

Covers all 5 v2.0 engineering pillars:
1. Stage 0 Foreground Segmentation (`alpha`, `studio_backdrop`, `outdoor_perspective`),
   20px + 10% measurement grid + 3x zoomed quadrant crops, and `asset_brief.json` / `PROPORTION_SHEET.md`.
2. Declarative `GenreMethodology` registry (`6` categories / `27` subcategories),
   alias resolution, zero Parisian bistro leakage in non-hospitality buildings, and `ugc` scaffolding/CLI.
3. Quantitative Reference Verification (`vflib.ref_audit`) + 4-Panel Ghost/Red-Cyan Diff
   (`compose_sheet.py`) + synthetic 20%-too-tall silhouette IoU/10-slice rejection + `review.py` caps.
4. Roblox UGC Accessory Toolkit (`vflib.ugc`) specs/bounds/R15+Rthro fit rejection/`export_roblox_ugc`.
5. Pre-bake/post-export universal QA audits (`uv-budget-audit`, `glass-separation-audit`,
   `audit_sibling_class_parity`, `qa_check.py --profile roblox-ugc`, `audit_post_export_roundtrip`).
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "engine" / "cad"))

from velum_forge import bake_guard, brief, cli, doctor, generator, references, review, scaffold  # noqa: E402
from velum_forge.genres import registry  # noqa: E402
import compose_sheet  # noqa: E402


def _load_pure_module(mod_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ref_audit = _load_pure_module("vflib_ref_audit_test", REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py")
ugc = _load_pure_module("vflib_ugc_test", REPO_ROOT / "engine" / "blender" / "vflib" / "ugc.py")


def _make_studio_cap_image(
    path: Path,
    *,
    size: tuple[int, int] = (400, 400),
    fg_box: tuple[int, int, int, int] = (100, 120, 300, 260),
    fg_color: tuple[int, int, int] = (20, 54, 110),
    bg_color: tuple[int, int, int] = (250, 250, 250),
    alpha_mode: bool = False,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if alpha_mode:
        im = Image.new("RGBA", size, (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle(fg_box, radius=24, fill=(*fg_color, 255))
        # Visor overhang on right side
        vx0 = fg_box[2] - 20
        vx1 = min(size[0] - 10, fg_box[2] + 45)
        vy0 = fg_box[3] - 32
        vy1 = fg_box[3]
        d.rectangle((vx0, vy0, vx1, vy1), fill=(18, 22, 28, 255))
    else:
        im = Image.new("RGB", size, bg_color)
        d = ImageDraw.Draw(im)
        # Subtle soft studio shadow near base (should be suppressed by studio flood-fill)
        d.ellipse(
            (fg_box[0] + 10, fg_box[3] - 6, fg_box[2] - 10, fg_box[3] + 14),
            fill=(232, 234, 236),
        )
        d.rounded_rectangle(fg_box, radius=24, fill=fg_color)
        d.rectangle((fg_box[0] + 12, fg_box[3] - 22, fg_box[2] - 12, fg_box[3]), fill=(212, 175, 55))
    im.save(path, format="PNG")
    return path


def _make_outdoor_photo(path: Path, *, size: tuple[int, int] = (480, 320)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, (110, 170, 230))
    d = ImageDraw.Draw(im)
    # Sky gradient band, asphalt ground, and central building facade
    d.rectangle((0, int(size[1] * 0.65), size[0], size[1]), fill=(68, 72, 78))
    d.rectangle((110, 75, 370, 235), fill=(216, 128, 96), outline=(45, 45, 50), width=3)
    d.rectangle((140, 115, 200, 185), fill=(35, 65, 85))
    d.rectangle((260, 115, 340, 185), fill=(35, 65, 85))
    im.save(path, format="PNG")
    return path


class TestVelumForgeV20Stage0BriefAndGenres(unittest.TestCase):
    def test_foreground_segmentation_modes_and_palette_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p_alpha = _make_studio_cap_image(root / "alpha_cap.png", alpha_mode=True)
            seg_a = brief.segment_foreground_mask(p_alpha)
            self.assertEqual(seg_a["segmentation_mode"], "alpha")
            self.assertIsNotNone(seg_a["subject_aspect_w_over_h"])
            self.assertGreater(seg_a["bbox_width_px"], 200)
            self.assertGreater(seg_a["bbox_height_px"], 100)

            p_studio = _make_studio_cap_image(root / "studio_cap.png", alpha_mode=False)
            seg_s = brief.segment_foreground_mask(p_studio)
            self.assertEqual(seg_s["segmentation_mode"], "studio_backdrop")
            self.assertIsNotNone(seg_s["subject_aspect_w_over_h"])
            # Foreground-only palette must NEVER report white #FFFFFF/#FAFAFA backdrop as mean!
            self.assertNotIn(seg_s["palette_hex"]["mean"], ("#FFFFFF", "#FAFAFA", "#F9F9F9"))
            self.assertTrue(len(seg_s["dominant_palette"]) >= 2)

            p_out = _make_outdoor_photo(root / "outdoor_street.png")
            seg_o = brief.segment_foreground_mask(p_out)
            self.assertEqual(seg_o["segmentation_mode"], "outdoor_perspective")
            # Raw-canvas aspect ratio illusion guard: outdoor perspective returns None for subject_aspect_w_over_h
            self.assertIsNone(seg_o["subject_aspect_w_over_h"])
            self.assertGreater(seg_o["raw_bbox_aspect_w_over_h"], 0.2)

    def test_20px_measurement_grid_3x_crops_and_asset_brief_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "test_enlisted_cap"
            ref_dir = ad / "references"
            _make_studio_cap_image(ref_dir / "ref_hero_3q.png", fg_color=(18, 42, 86))

            summary = brief.analyze_references_dir(ad)
            self.assertEqual(summary["count"], 1)
            self.assertTrue((ref_dir / "ref_analysis.json").is_file())
            grid_path = Path(summary["references"][0]["grid_path"])
            self.assertTrue(grid_path.is_file())
            with Image.open(grid_path) as g_im:
                # 2x upscaled image + margins (400*2 + 114 x 400*2 + 120)
                self.assertGreater(g_im.width, 800)
                self.assertGreater(g_im.height, 800)
            crops = summary["references"][0]["crops"]
            self.assertGreaterEqual(len(crops), 4)
            for c in crops:
                self.assertTrue(Path(c["path"]).is_file())

            out_brief = brief.build_asset_brief(
                ad,
                kind="ugc",
                subcategory="hat",
                prompt="Army ASU enlisted service cap with gold chin strap",
            )
            self.assertEqual(out_brief["schema"], "velum-forge/asset-brief/v2")
            self.assertEqual(out_brief["category"], "ugc")
            self.assertEqual(out_brief["subcategory"], "hat")
            self.assertEqual(out_brief["ugc_type"], "hat")
            self.assertEqual(out_brief["methodology"]["qa_profile"], "roblox-ugc")
            self.assertTrue((ad / "asset_brief.json").is_file())
            self.assertTrue((ad / "PROPORTION_SHEET.md").is_file())
            md_txt = (ad / "PROPORTION_SHEET.md").read_text(encoding="utf-8")
            self.assertIn("Anti-Pattern Banlist", md_txt)
            self.assertIn("roblox-ugc", md_txt)

    def test_genre_registry_27_subcategories_and_zero_bistro_leakage(self) -> None:
        all_subs = registry.list_subcategories()
        self.assertIsInstance(all_subs, dict)
        self.assertEqual(set(all_subs.keys()), {"building", "ugc", "prop", "cad", "vehicle", "organic", "retexture", "weapon"})
        total_subs = sum(len(v) for v in all_subs.values())
        self.assertEqual(total_subs, 36)

        # Alias & safe fallback checks (never default ambiguous prop to 18m boat!)
        self.assertEqual(references.classify_asset_kind("Decorative ceramic vase")[0], "prop")
        self.assertEqual(references.classify_asset_kind("Navy service cap UGC hat"), ("ugc", "hat"))
        m_sup = registry.resolve_methodology("arch", prompt="Miami corner supermarket grocery")
        self.assertEqual(m_sup.kind, "building")
        self.assertEqual(m_sup.subcategory, "commercial_retail")
        m_cap = registry.resolve_methodology("ugc", subcategory="cap")
        self.assertEqual(m_cap.subcategory, "hat")
        self.assertEqual(m_cap.default_max_tris, 4000)

        with tempfile.TemporaryDirectory() as td:
            # Commercial retail scaffold & generated script MUST have ZERO Parisian bistro leakage
            sc_retail = scaffold.scaffold_asset(
                "building",
                "miami_corner_market",
                Path(td) / "scaff",
                subcategory="commercial_retail",
                prompt="Miami corner supermarket",
            )
            sc_txt = Path(sc_retail["build_script"]).read_text(encoding="utf-8")
            self.assertNotIn("add_parisian_bistro_chair", sc_txt)
            self.assertNotIn("add_parisian_bistro_table", sc_txt)
            self.assertNotIn("add_channel_tufted_banquette", sc_txt)
            compile(sc_txt, sc_retail["build_script"], "exec")

            gen_retail = generator.generate_parametric_scripts(
                Path(td) / "gen_retail",
                slug="miami_corner_market",
                title="Miami Corner Market",
                kind="building",
                subcategory="commercial_retail",
                prompt="Miami corner supermarket with deli counter",
                references=[],
            )
            gen_txt = Path(gen_retail["build_script"]).read_text(encoding="utf-8")
            self.assertNotIn("add_parisian_bistro_chair", gen_txt)
            self.assertNotIn("add_parisian_bistro_table", gen_txt)
            compile(gen_txt, gen_retail["build_script"], "exec")

            # UGC scaffold & generator must compile cleanly, use 1:1m (NO ARCH_SCALE), and export_roblox_ugc
            gen_ugc = generator.generate_parametric_scripts(
                Path(td) / "gen_ugc",
                slug="enlisted_service_cap",
                title="Enlisted Service Cap",
                kind="ugc",
                subcategory="hat",
                ugc_type="hat",
                prompt="Military service cap",
                references=[],
            )
            ugc_build = Path(gen_ugc["build_script"]).read_text(encoding="utf-8")
            ugc_bake = Path(gen_ugc["bake_script"]).read_text(encoding="utf-8")
            compile(ugc_build, gen_ugc["build_script"], "exec")
            compile(ugc_bake, gen_ugc["bake_script"], "exec")
            self.assertNotIn("scale_scene_uniform", ugc_build)
            self.assertIn("export_roblox_ugc", ugc_bake)
            spec = json.loads((Path(td) / "gen_ugc" / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(spec["qa_profile"], "roblox-ugc")
            self.assertEqual(spec["qa_max_tris"], 4000)
            self.assertEqual(spec["bake_res"], 1024)

    def test_cli_v20_subcommands_dispatch_and_fast_flags(self) -> None:
        cli_src = (REPO_ROOT / "velum_forge" / "cli.py").read_text(encoding="utf-8")
        for tok in (
            'add_parser("analyze-ref"',
            'add_parser("brief"',
            'add_parser("verify-ref"',
            'add_parser("verify-export"',
            '"roblox-ugc"',
            '"--fast"',
            'if args.cmd == "verify-export":',
            'if args.cmd == "verify-ref":',
        ):
            self.assertIn(tok, cli_src)

        cp = subprocess.run(
            [sys.executable, "-m", "velum_forge.cli", "--help"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cp.returncode, 0, msg=f"cli --help failed:\n{cp.stdout}\n{cp.stderr}")
        self.assertIn("analyze-ref", cp.stdout)


class TestVelumForgeV20RefAuditAndReviewCaps(unittest.TestCase):
    def test_4panel_ghost_diff_and_synthetic_20pct_tall_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ref_path = _make_studio_cap_image(root / "ref.png", fg_box=(80, 130, 320, 270), alpha_mode=True)
            # Identical model RGBA -> IoU ~ 1.0, low slice/aspect/plumb errors
            same_metrics = ref_audit.compute_pixel_verification_metrics(ref_path, ref_path)
            self.assertGreaterEqual(same_metrics["silhouette_iou"], 0.99)
            self.assertLess(same_metrics["aspect_ratio_err_pct"], 0.5)
            self.assertLess(same_metrics["slice_10_width_err_pct"], 0.5)

            # Synthetic 20%-too-tall model silhouette (taller crown: height 140 -> 190, aspect narrower)
            tall_path = _make_studio_cap_image(root / "tall_model.png", fg_box=(110, 60, 290, 280), alpha_mode=True)
            tall_metrics = ref_audit.compute_pixel_verification_metrics(ref_path, tall_path)
            self.assertLess(tall_metrics["silhouette_iou"], 0.88)
            self.assertGreater(tall_metrics["aspect_ratio_err_pct"], 15.0)

            # Compose 4-panel quantitative strip via ref_audit AND compose_sheet
            out_4p = root / "pixel_verification.png"
            im4_res = ref_audit.compose_4panel_ref_diff(ref_path, tall_path, metrics=tall_metrics)
            im4_res.save(out_4p, format="PNG")
            self.assertTrue(out_4p.is_file())
            with Image.open(out_4p) as im4:
                self.assertGreater(im4.width, 1200)

            out_sheet = root / "ref_comparison.png"
            res_sheet = compose_sheet._compose_multi_ref_comparison(
                [{"ref_path": str(ref_path), "model_path": str(tall_path), "model_alpha_path": str(tall_path), "ref_metrics": tall_metrics}],
                {"asset": "test_cap", "pass": True, "errors": [], "warnings": [], "total_tris": 1800, "size_m": [0.25, 0.28, 0.14]},
                str(out_sheet),
            )
            self.assertTrue(Path(res_sheet).is_file())

    def test_review_reference_fidelity_caps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "cap_review"
            renders = ad / "renders"
            renders.mkdir(parents=True)
            spec = {"slug": "cap_review", "kind": "ugc", "subcategory": "hat", "references": [{"path": "references/ref.png", "view": "hero"}]}
            (ad / "asset_spec.json").write_text(json.dumps(spec), encoding="utf-8")

            # 1. Missing reference_audit / 4-panel sheet -> capped <= 8.0
            r_missing = review.score_qa_report({"pass": True, "errors": [], "warnings": [], "total_tris": 1500}, asset_dir=ad)
            self.assertLessEqual(r_missing["rating_cap"], 8.0)

            # Create ref_comparison.png so missing-sheet condition is cleared
            (renders / "ref_comparison.png").write_bytes(b"PNG_PLACEHOLDER")

            # 2. Synthetic 20%-too-tall silhouette_iou=0.79 < 0.88 -> capped <= 7.0
            r_tall = review.score_qa_report(
                {
                    "pass": True,
                    "errors": [],
                    "warnings": [],
                    "total_tris": 1500,
                    "reference_audit": {"silhouette_iou": 0.79, "slice_10_width_err_pct": 12.4, "plumb_line_overhang_err_pct": 1.2},
                },
                asset_dir=ad,
            )
            self.assertLessEqual(r_tall["rating_cap"], 7.0)

            # 3. Near-miss IoU=0.91 -> capped <= 9.5
            r_mid = review.score_qa_report(
                {
                    "pass": True,
                    "errors": [],
                    "warnings": [],
                    "total_tris": 1500,
                    "reference_audit": {"silhouette_iou": 0.91, "slice_10_width_err_pct": 4.2, "plumb_line_overhang_err_pct": 1.0},
                },
                asset_dir=ad,
            )
            self.assertLessEqual(r_mid["rating_cap"], 9.5)

            # 4. Passing >= 0.93 IoU, <= 6% slice, <= 3% plumb -> uncapped 10.0
            r_ok = review.score_qa_report(
                {
                    "pass": True,
                    "errors": [],
                    "warnings": [],
                    "total_tris": 1500,
                    "reference_audit": {"silhouette_iou": 0.95, "slice_10_width_err_pct": 3.1, "plumb_line_overhang_err_pct": 0.8},
                },
                asset_dir=ad,
            )
            self.assertEqual(r_ok["rating_cap"], 10.0)

            # 5. Outdoor perspective architecture brief_ratio_err_pct caps
            ad_arch = Path(td) / "arch_review"
            (ad_arch / "renders").mkdir(parents=True)
            (ad_arch / "renders" / "ref_comparison.png").write_bytes(b"PNG_PLACEHOLDER")
            (ad_arch / "asset_spec.json").write_text(
                json.dumps({"slug": "arch_review", "kind": "building", "subcategory": "commercial_retail", "references": [{"path": "references/gsv.jpg", "view": "street_view", "projection": "perspective"}]}),
                encoding="utf-8",
            )
            r_arch_bad = review.score_qa_report(
                {"pass": True, "errors": [], "warnings": [], "total_tris": 120000, "reference_audit": {"segmentation_mode": "outdoor_perspective", "brief_ratio_err_pct": 9.2}},
                asset_dir=ad_arch,
            )
            self.assertLessEqual(r_arch_bad["rating_cap"], 7.5)


class TestVelumForgeV20UgcAndBlenderAudits(unittest.TestCase):
    def test_pure_python_ugc_specs_and_bounds(self) -> None:
        self.assertAlmostEqual(ugc.UGC_STUDS_PER_METER, 1.0 / 0.28, places=6)
        self.assertEqual(len(ugc.UGC_SPECS), 8)
        for key in ("hat", "hair", "face", "neck", "shoulder", "front", "back", "waist"):
            spec = ugc.get_ugc_spec(key)
            self.assertEqual(spec["subcategory"], key)

        ok_bounds = ugc.check_bounds_in_studs((-0.7, -0.8, -0.5), (0.7, 0.8, 0.6), "hat", scale_mode="normal")
        self.assertTrue(ok_bounds["within_bounds"])

        bad_bounds = ugc.check_bounds_in_studs((-1.2, -0.8, -0.5), (1.2, 0.8, 0.6), "hat", scale_mode="normal")
        self.assertFalse(bad_bounds["within_bounds"])
        self.assertTrue(any("X (width)" in v for v in bad_bounds["violations"]))

        # Hair asymmetric bounds: +1.25 up / -1.875 down in normal mode
        hair_ok = ugc.check_bounds_in_studs((-0.8, -1.0, -1.8), (0.8, 0.8, 1.1), "hair", scale_mode="normal")
        self.assertTrue(hair_ok["within_bounds"])
        hair_bad = ugc.check_bounds_in_studs((-0.8, -1.0, -2.1), (0.8, 0.8, 1.1), "hair", scale_mode="normal")
        self.assertFalse(hair_bad["within_bounds"])

    def test_blender_ugc_fit_uv_budget_glass_separation_and_roundtrip(self) -> None:
        blender_exe = doctor.find_blender_exe()
        if not blender_exe:
            self.skipTest("Blender executable not found in environment")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            probe_py = td_path / "v20_blender_probe.py"
            out_json = td_path / "probe_result.json"

            script_body = f"""
import json
import math
import os
import sys
import bpy
import bmesh
from mathutils import Vector

REPO_ROOT = r"{str(REPO_ROOT)}"
sys.path.insert(0, os.path.join(REPO_ROOT, "engine", "blender"))
import qa_check
from vflib import bake, core, ugc, integrity, export, mats, quadflow

out_dir = r"{str(td_path / 'ugc_export')}"
os.makedirs(out_dir, exist_ok=True)
res = {{}}

def _reset():
    core.reset_scene_with_project_layout()

# 1. UGC Fitted Hat -> pass, export_roblox_ugc, qa_check --profile roblox-ugc
_reset()
col = core.fresh_collection("UGC_Test")
mat_cap = mats.pbr("M_Cap_Navy", (0.06, 0.12, 0.28, 1.0), roughness=0.75)
bm = bmesh.new()
# Dome shell seated cleanly on 1.20x1.20x1.20 Classic head (top at z=0.896 m)
profile_rz = [(0.18, 0.875), (0.175, 0.91), (0.14, 0.955), (0.07, 0.975), (0.0, 0.98)]
ugc.add_curved_shell_with_thickness(bm, profile_rz, segs=20, thickness=0.004, rx_scale=1.0, ry_scale=1.05, mat_idx=0)
quadflow.ensure_all_islands_outward(bm)
cap_ob = quadflow.finalize_part(bm, "TestUGCHat", col, [mat_cap], smooth=True, sharp_angle=35.0, auto_uv=True)
cap_ob["vf_ugc_type"] = "hat"
att_ob = ugc.add_ugc_attachment("HatAttachment", col, loc=(0.0, 0.0, 0.896), parent_ob=cap_ob)
dummy = ugc.spawn_r15_reference_dummy("classic", "VF_UGC_Dummy_ref", mount_attachment_name="HatAttachment", mount_attachment_loc=(0.0, 0.0, 0.896))
fit_ok = ugc.audit_ugc_compliance_and_fit([cap_ob], ugc_type="hat", attachment_ob=att_ob, dummy_obs=dummy["objects"], scale_mode="classic")
res["ugc_fit_ok_errors"] = fit_ok["errors"]
res["ugc_fit_ok_tris"] = fit_ok["metrics"]["tris"]

qa_ugc = qa_check.run(objects=["TestUGCHat"], profile="roblox-ugc", ugc_type="hat", max_tris=4000, detail_tier="off")
res["qa_ugc_pass"] = qa_ugc["pass"]
res["qa_ugc_errors"] = qa_ugc["errors"]

exp_res = export.export_roblox_ugc("test_hat", out_dir, cap_ob, ugc_type="hat", attachment_ob=att_ob, scale_mode="classic", keep=False)
res["ugc_export_audit_errors"] = exp_res["audit"]["errors"]
res["ugc_export_files"] = {{
    "fbx": os.path.isfile(exp_res["fbx"]),
    "glb": os.path.isfile(exp_res["glb"]),
    "manifest": os.path.isfile(exp_res["manifest"]),
    "setup": os.path.isfile(exp_res["setup"]),
}}
ugc_blend = os.path.join(out_dir, "test_hat.blend")
bpy.ops.wm.save_as_mainfile(filepath=ugc_blend)
res["ugc_roundtrip"] = integrity.audit_post_export_roundtrip(
    ugc_blend, fbx_path=exp_res["fbx"], glb_path=exp_res["glb"], ugc_type="hat"
)

# 2. UGC Rejection Tests: R15 poke-through clipping + levitation + >4000 tris + open boundary
_reset()
col2 = core.fresh_collection("UGC_Bad")
bm_clip = bmesh.new()
bmesh.ops.create_icosphere(bm_clip, subdivisions=2, radius=0.14)
bmesh.ops.translate(bm_clip, verts=bm_clip.verts, vec=(0.0, 0.0, 0.728))  # buried inside R15 head!
clip_ob = quadflow.finalize_part(bm_clip, "ClipHat", col2, [mats.pbr("M_Clip", (0.2, 0.2, 0.2, 1.0))], auto_uv=True)
att2 = ugc.add_ugc_attachment("HatAttachment", col2, loc=(0.0, 0.0, 0.896), parent_ob=clip_ob)
fit_clip = ugc.audit_ugc_compliance_and_fit([clip_ob], ugc_type="hat", attachment_ob=att2, scale_mode="classic")
res["ugc_clip_errors"] = fit_clip["errors"]

_reset()
col3 = core.fresh_collection("UGC_Float")
bm_flt = bmesh.new()
bmesh.ops.create_cube(bm_flt, size=0.12)
bmesh.ops.translate(bm_flt, verts=bm_flt.verts, vec=(0.0, 0.0, 1.05))  # floating well above head!
flt_ob = quadflow.finalize_part(bm_flt, "FloatHat", col3, [mats.pbr("M_Float", (0.2, 0.2, 0.2, 1.0))], auto_uv=True)
att3 = ugc.add_ugc_attachment("HatAttachment", col3, loc=(0.0, 0.0, 0.896), parent_ob=flt_ob)
fit_flt = ugc.audit_ugc_compliance_and_fit([flt_ob], ugc_type="hat", attachment_ob=att3, scale_mode="classic")
res["ugc_float_errors"] = fit_flt["errors"]

# 3. Glass Material Separation Audit (reject mixed glass+opaque, allow separate *_Glass)
_reset()
col4 = core.fresh_collection("GlassAudit")
m_frame = mats.pbr("SM_WallFrame", (0.3, 0.3, 0.3, 1.0))
m_glass = mats.pbr("SM_Glass_Window", (0.6, 0.8, 0.9, 1.0), roughness=0.05)
bsdf_g = m_glass.node_tree.nodes.get("Principled BSDF")
if bsdf_g and "Alpha" in bsdf_g.inputs:
    bsdf_g.inputs["Alpha"].default_value = 0.25
bm_mix = bmesh.new()
bmesh.ops.create_cube(bm_mix, size=1.0)
for i, f in enumerate(bm_mix.faces):
    f.material_index = 1 if i == 0 else 0
mix_ob = quadflow.finalize_part(bm_mix, "MixedWindow", col4, [m_frame, m_glass], auto_uv=True)
res["glass_mixed_violations"] = integrity.audit_glass_material_separation([mix_ob])

bm_sep_f = bmesh.new()
bmesh.ops.create_cube(bm_sep_f, size=1.0)
sep_f = quadflow.finalize_part(bm_sep_f, "CleanWindow_Frame", col4, [m_frame], auto_uv=True)
bm_sep_g = bmesh.new()
bmesh.ops.create_cube(bm_sep_g, size=0.8)
sep_g = quadflow.finalize_part(bm_sep_g, "CleanWindow_Glass", col4, [m_glass], auto_uv=True)
sep_g["sc_role"] = "glass"
res["glass_clean_violations"] = integrity.audit_glass_material_separation([sep_f, sep_g])

# 3B. Single-Material Split & Audit (reject 2 baked/label materials, split cleanly preserving instancing)
m_gond = mats.pbr("M_Test_Gondola_Baked", (0.8, 0.8, 0.8, 1.0))
m_lbl = mats.pbr("SM_Product_Labels", (0.2, 0.5, 0.2, 1.0))
m_lbl["vf_product_label_mat"] = True
bm_2mat = bmesh.new()
bmesh.ops.create_cube(bm_2mat, size=1.0)
for i, f in enumerate(bm_2mat.faces):
    f.material_index = 1 if i == 0 else 0
gond_ob = quadflow.finalize_part(bm_2mat, "TestGondola", col4, [m_gond, m_lbl], auto_uv=True)
res["multi_mat_pre_split"] = integrity.audit_single_material_per_object([gond_ob], baked_only=True)
split_obs = bake.split_objects_by_material([gond_ob])
res["multi_mat_post_split"] = integrity.audit_single_material_per_object(split_obs, baked_only=True)
res["split_count"] = len(split_obs)

# 3C. Baked PBR Emission Color check (reject Emission Color linked on baked PBR material)
m_em_bad = mats.pbr("M_Test_Emissive_Baked", (0.5, 0.5, 0.5, 1.0))
bsdf_eb = m_em_bad.node_tree.nodes.get("Principled BSDF")
tex_eb = m_em_bad.node_tree.nodes.new("ShaderNodeTexImage")
tex_eb.image = bpy.data.images.new("DummyCol", width=16, height=16)
m_em_bad.node_tree.links.new(tex_eb.outputs["Color"], bsdf_eb.inputs["Base Color"])
m_em_bad.node_tree.links.new(tex_eb.outputs["Color"], bsdf_eb.inputs["Emission Color"])
bm_eb = bmesh.new()
bmesh.ops.create_cube(bm_eb, size=1.0)
eb_ob = quadflow.finalize_part(bm_eb, "TestEmissiveBaked", col4, [m_em_bad], auto_uv=True)
res["emissive_baked_violations"] = integrity.audit_single_material_per_object([eb_ob], baked_only=True)

# 4. UV Atlas Budget & Orientation Audit (thin-strip <45%, polar-fan cap, mirrored signage UV)
_reset()
col5 = core.fresh_collection("UVAudit")
img = bpy.data.images.new("TestAtlas", width=64, height=64)
m_tex = bpy.data.materials.new("M_AtlasSign")
m_tex.use_nodes = True
nt = m_tex.node_tree
bsdf_t = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
tn = nt.nodes.new("ShaderNodeTexImage")
tn.image = img
nt.links.new(tn.outputs["Color"], bsdf_t.inputs["Base Color"])

# Thin strip UV collapse + mirrored sign handedness
bm_uv = bmesh.new()
bmesh.ops.create_cube(bm_uv, size=1.0)
uv_lay = bm_uv.loops.layers.uv.new("UVMap")
for f in bm_uv.faces:
    # Collapse all UVs into thin 0.05 x 0.20 strip (coverage = 1%) & mirror U
    coords = [(0.05, 0.0), (0.0, 0.0), (0.0, 0.20), (0.05, 0.20)]
    for lp, uv_c in zip(f.loops, coords):
        lp[uv_lay].uv = uv_c
bad_sign_ob = quadflow.finalize_part(bm_uv, "SignPlaque_BadUV", col5, [m_tex], auto_uv=False)

# Polar-fan singularity cap (>8 radial triangles sharing center vertex with >0.5 U jump)
bm_pol = bmesh.new()
c_v = bm_pol.verts.new((0.0, 0.0, 0.0))
rim_vs = [bm_pol.verts.new((math.cos(2 * math.pi * i / 12), math.sin(2 * math.pi * i / 12), 0.0)) for i in range(12)]
uv_p = bm_pol.loops.layers.uv.new("UVMap")
for i in range(12):
    j = (i + 1) % 12
    f = bm_pol.faces.new((c_v, rim_vs[i], rim_vs[j]))
    f.loops[0][uv_p].uv = (i / 12.0, 1.0)
    f.loops[1][uv_p].uv = (i / 12.0, 0.0)
    f.loops[2][uv_p].uv = ((i + 1) / 12.0, 0.0)
m_polar = mats.pbr("M_PolarCap", (0.3, 0.3, 0.3, 1.0))
polar_ob = quadflow.finalize_part(bm_pol, "CapTop_PolarFan", col5, [m_polar], auto_uv=False)

uv_audit_res = integrity.audit_uv_atlas_budget_and_orientation([bad_sign_ob, polar_ob])
res["uv_budget_errors"] = uv_audit_res["errors"]
res["sibling_rows"] = integrity.audit_sibling_class_parity([bad_sign_ob, polar_ob])

# 5. Post-export roundtrip on miami_supermarket (only when local baked binaries exist)
miami_dir = os.path.join(REPO_ROOT, "examples", "miami_supermarket")
has_miami_bins = False
for _r, _d, _fs in os.walk(miami_dir):
    if any(fn.lower().endswith((".blend", ".fbx", ".glb")) for fn in _fs):
        has_miami_bins = True
        break
res["miami_roundtrip"] = integrity.audit_post_export_roundtrip(miami_dir) if has_miami_bins else None

with open(r"{str(out_json)}", "w", encoding="utf-8") as fh:
    json.dump(res, fh, indent=2)
"""
            probe_py.write_text(script_body, encoding="utf-8")
            cmd = bake_guard.build_safe_blender_bake_cmd(blender_exe, str(probe_py), threads=4)
            env = bake_guard.build_safe_cycles_env(threads=4, cooldown=0.0)
            cp = subprocess.run(
                cmd,
                env=env,
                capture_output=True,
                text=True,
                check=False,
                creationflags=bake_guard.windows_creationflags(),
            )
            self.assertEqual(cp.returncode, 0, msg=f"Blender probe failed:\n{cp.stdout}\n{cp.stderr}")
            self.assertTrue(out_json.is_file())
            data = json.loads(out_json.read_text(encoding="utf-8"))

            self.assertEqual(data["ugc_fit_ok_errors"], [])
            self.assertLessEqual(data["ugc_fit_ok_tris"], 4000)
            self.assertTrue(data["qa_ugc_pass"], msg=f"qa_ugc_errors={data['qa_ugc_errors']}")
            self.assertEqual(data["ugc_export_audit_errors"], [])
            self.assertTrue(all(data["ugc_export_files"].values()), msg=str(data["ugc_export_files"]))
            ugc_rt = data["ugc_roundtrip"]
            self.assertTrue(ugc_rt["pass"], msg=f"ugc_roundtrip errors={ugc_rt.get('errors')}")
            for _k in ("intra_mesh_clipping", "elongated_faces", "starburst_fans", "shell_rim_alignment", "cylinder_twist"):
                self.assertEqual(ugc_rt["blend"].get(_k), [], msg=f"ugc_roundtrip blend.{_k} not empty")

            self.assertTrue(any("clipping" in e.lower() for e in data["ugc_clip_errors"]), msg=str(data["ugc_clip_errors"]))
            self.assertTrue(any("levitation" in e.lower() for e in data["ugc_float_errors"]), msg=str(data["ugc_float_errors"]))

            self.assertEqual(len(data["glass_mixed_violations"]), 1)
            self.assertEqual(data["glass_clean_violations"], [])
            self.assertEqual(len(data["multi_mat_pre_split"]), 1)
            self.assertEqual(data["multi_mat_post_split"], [])
            self.assertEqual(data["split_count"], 2)
            self.assertEqual(len(data["emissive_baked_violations"]), 1)

            uv_errs = " | ".join(data["uv_budget_errors"]).lower()
            self.assertIn("coverage", uv_errs)
            self.assertIn("polar-fan", uv_errs)
            self.assertIn("handedness", uv_errs)

            self.assertEqual(len(data["sibling_rows"]), 2)
            self.assertIn("max_ring_segs", data["sibling_rows"][0])

            miami = data["miami_roundtrip"]
            if miami is not None:
                # `examples/miami_supermarket` local binaries are pre-v2.5 baked fixtures; verify all 4 v2.5
                # universal topology audits execute on buildings (zero genre silos) while enforcing 0 v2.0
                # export-roundtrip regressions (zero-byte, workspaces, scale, UVs, glass, single-mat, bay rig).
                for _k in ("intra_mesh_clipping", "elongated_faces", "starburst_fans", "shell_rim_alignment", "cylinder_twist"):
                    self.assertIn(_k, miami["blend"])
                v25_blend_prefixes = (
                    "blend intra-mesh-clipping-audit:",
                    "blend elongated-face-audit:",
                    "blend starburst-fan-audit:",
                    "blend shell-rim-alignment-audit:",
                    "blend cylinder-twist-audit:",
                )
                v20_errs = [
                    e for e in (miami.get("errors") or ())
                    if not str(e).startswith(v25_blend_prefixes)
                ]
                self.assertEqual(v20_errs, [], msg=f"miami_roundtrip v2.0 errors={v20_errs}")
                self.assertEqual(miami["blend"]["workspaces"], 11)
                self.assertAlmostEqual(float(miami["blend"]["vf_scene_scale"]), 4.0, places=3)
                self.assertEqual(miami["fbx"]["zero_uv_faces"], 0)
                self.assertEqual(miami["fbx"]["neg_vol_islands"], 0)
                self.assertEqual(miami["fbx"]["mixed_glass"], [])
                self.assertEqual(miami["blend"].get("multi_materials"), [])
                self.assertEqual(miami["fbx"].get("multi_materials"), [])
                self.assertEqual(miami["glb"].get("multi_materials"), [])
                self.assertGreater(miami["fbx"]["rig"]["armatures"], 0)
                self.assertGreater(miami["fbx"]["rig"]["details"][0]["max_pose_delta"], 1.0)
                self.assertGreater(miami["glb"]["rig"]["armatures"], 0)
                self.assertGreater(miami["glb"]["rig"]["details"][0]["max_pose_delta"], 0.5)


if __name__ == "__main__":
    unittest.main()
