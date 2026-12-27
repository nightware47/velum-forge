"""Automated verification suite for Velum Forge v1.2 features:
- Perspective vs. Ortho Blueprint reference classification & camera defaults
- Optional Iterative Critic & Honest Rating Review engine (`velum_forge.review`)
- Multi-reference side-by-side contact sheet + strictly-ortho optional metric grid (`compose_sheet.py`)
- Studio HTTP API endpoints (`studio_server.py`)
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from velum_forge import bake_guard, cli, doctor, generator, references, review, scaffold, studio_server  # noqa: E402


def _make_sample_png(path: Path, color: tuple[int, int, int], label: str, size=(640, 480)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, color)
    d = ImageDraw.Draw(im)
    d.rectangle([40, 40, size[0] - 40, size[1] - 40], outline=(240, 240, 240), width=4)
    d.text((60, 60), label, fill=(255, 255, 255))
    im.save(path, format="PNG")
    return path


class TestVelumForgeV12(unittest.TestCase):
    def test_perspective_vs_ortho_classification(self) -> None:
        # Real photos & Street View captures must default to perspective (never ortho!)
        self.assertEqual(references.classify_reference_view("gsv_800_ocean_dr.jpg"), ("street_view", "perspective"))
        self.assertEqual(references.classify_reference_view("IMG_4821.png"), ("hero", "perspective"))
        self.assertEqual(references.classify_reference_view("pasted_photo_1.png"), ("hero", "perspective"))
        self.assertEqual(references.classify_reference_view("doorway_closeup.jpg"), ("closeup", "perspective"))
        self.assertEqual(references.classify_reference_view("drone_aerial.png"), ("aerial", "perspective"))

        # Explicit orthographic blueprints classify as ortho_blueprint
        self.assertEqual(references.classify_reference_view("boat_side_ortho.png"), ("ortho_side", "ortho_blueprint"))
        self.assertEqual(references.classify_reference_view("hull_blueprint_front.png"), ("ortho_front", "ortho_blueprint"))
        self.assertEqual(references.classify_reference_view("deck_floorplan.png"), ("ortho_top", "ortho_blueprint"))
        self.assertEqual(
            references.classify_reference_view("photo.png", explicit_view="hero", explicit_projection="perspective"),
            ("hero", "perspective"),
        )

    def test_optional_review_loop_and_qa_caps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "ocean_dr_800"
            ad.mkdir(parents=True)
            renders = ad / "renders"
            _make_sample_png(renders / "ref_comparison.png", (36, 72, 110), "Iter 1 Render")
            _make_sample_png(renders / "qa_contact_material.png", (42, 60, 88), "QA Material")

            # Stage verified visual reference so v3.2 zero-ref gate allows 10.0/10 APPROVED
            _make_sample_png(ad / "references" / "ref_01_hero.png", (36, 72, 110), "Ref Hero")
            (ad / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "ocean_dr_800",
                        "kind": "prop",
                        "references": [{"path": str(ad / "references" / "ref_01_hero.png"), "view": "hero", "projection": "perspective"}],
                    }
                ),
                encoding="utf-8",
            )

            # Default is OFF (optional!), but target is always strictly locked at 10.0/10
            cfg0 = review.get_review_config(ad)
            self.assertFalse(cfg0["enabled"])
            self.assertEqual(cfg0["target_score"], 10.0)
            self.assertTrue(cfg0["strict_ten"])

            # Even if caller passes target_score=9.0, review loop locks target_score=10.0
            cfg1 = review.set_review_config(ad, enabled=True, target_score=9.0, max_iterations=3, focus_notes="Botanicals & glazing")
            self.assertTrue(cfg1["enabled"])
            self.assertEqual(cfg1["target_score"], 10.0)
            self.assertTrue(cfg1["strict_ten"])

            # QA report WITH errors must cap an inflated score at 7.9/10!
            _good_ref_audit = {"silhouette_iou": 0.96, "slice_10_width_err_pct": 2.1, "plumb_line_overhang_err_pct": 1.0}
            (renders / "qa_report.json").write_text(
                json.dumps(
                    {
                        "pass": False,
                        "total_tris": 48210,
                        "errors": ["floating/detached part in BreezeBlock_04", "z-fighting: Curb<->Sidewalk"],
                        "warnings": ["UV overlap 12% on Signage"],
                        "ref_comparison_4panel": True,
                        "reference_audit": _good_ref_audit,
                    }
                ),
                encoding="utf-8",
            )
            it1 = review.record_iteration_review(
                ad,
                honest_rating=6.2,
                summary="Massing and 8th St rhythm are strong, but clear defects hold it back from 10/10.",
                strengths=["Perforated 3D breeze blocks", "Strong building massing"],
                defects=[
                    "Botanicals|major|Buttonwood trees look like smooth icosphere blobs|Replace with branching boughs and broad-leaf canopy",
                    "Upper Windows|major|Solid stucco walls partially hide recessed L2/L3 glazing|Carve clean openings and seat dark reflective glass",
                ],
            )
            self.assertEqual(it1["iteration"], 1)
            self.assertEqual(it1["honest_rating"], 6.2)
            self.assertEqual(it1["verdict"], "ITERATE")

            # Iteration 2: even if someone claims 9.2 while QA still has 1 error, cap forces 7.9!
            _make_sample_png(renders / "ref_comparison.png", (40, 108, 92), "Iter 2 Render")
            (renders / "qa_report.json").write_text(
                json.dumps(
                    {
                        "pass": False,
                        "total_tris": 51200,
                        "errors": ["floating/detached part in BreezeBlock_04 (6mm gap)"],
                        "warnings": [],
                        "ref_comparison_4panel": True,
                        "reference_audit": _good_ref_audit,
                    }
                ),
                encoding="utf-8",
            )
            it2 = review.record_iteration_review(
                ad,
                honest_rating=9.2,
                summary="Huge jump on dark windows and palm fronds, but QA still has a floating block.",
                strengths=["Legible News Cafe script above umbrellas", "100% outward blue face orientation"],
                defects=["Geometric QA|critical|Floating breeze blocks due to 6mm gap|Bridge masonry mortar joints"],
            )
            self.assertEqual(it2["honest_rating"], 7.9)
            self.assertIn("Capped at 7.9/10", it2["cap_reason"])
            self.assertEqual(it2["delta_from_previous"], 1.7)
            self.assertEqual(it2["verdict"], "ITERATE")

            # Next-iteration prompt includes unresolved defect, previous score & always-10/10 rule
            nxt = review.build_next_iteration_prompt(ad)
            self.assertIn("Iteration 3 Refinement", nxt)
            self.assertIn("7.9 / 10", nxt)
            self.assertIn("Floating breeze blocks", nxt)
            self.assertIn("10.0 / 10", nxt)

            # Iteration 3: QA clean (0E/0W) + 9.3/10 must STILL iterate (never approve below 10.0/10!)
            _make_sample_png(renders / "ref_comparison.png", (28, 120, 96), "Iter 3 Render")
            (renders / "qa_report.json").write_text(
                json.dumps({"pass": True, "total_tris": 54100, "errors": [], "warnings": [], "ref_comparison_4panel": True, "reference_audit": _good_ref_audit}),
                encoding="utf-8",
            )
            it3 = review.record_iteration_review(
                ad,
                honest_rating=9.3,
                summary="Strong 9.3 pass, one minor awning polish item still short of 10/10.",
                strengths=["Organic shade tree canopy", "Zero QA errors or warnings"],
                defects=["Signage|minor|Awning lettering slightly small|Scale News Cafe typography"],
            )
            self.assertEqual(it3["honest_rating"], 9.3)
            self.assertEqual(it3["verdict"], "ITERATE")

            # Iteration 4: Claiming 10.0/10 while defects remain is capped at 9.5 & stays ITERATE
            it4 = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                summary="Trying to rush 10/10 with defect still listed.",
                strengths=["Great framing"],
                defects=["Trim|minor|Missing drip cap|Add bevel trim"],
            )
            self.assertEqual(it4["honest_rating"], 9.5)
            self.assertEqual(it4["verdict"], "ITERATE")

            # Iteration 5: QA clean (0E/0W) + 0 defects + 10.0/10 -> APPROVED!
            _make_sample_png(renders / "ref_comparison.png", (28, 130, 88), "Iter 5 Final Render")
            it5 = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                summary="All Street View angles match 10/10 with organic tropical canopy and clean 0E/0W QA.",
                strengths=["Organic shade tree canopy", "Zero QA errors or warnings"],
                defects=[],
            )
            self.assertEqual(it5["honest_rating"], 10.0)
            self.assertEqual(it5["verdict"], "APPROVED")
            self.assertTrue((ad / "reviews" / "REVIEW_LOG.md").is_file())
            self.assertTrue((ad / "reviews" / "iteration_progression.png").is_file())

    def test_compose_sheet_multi_ref_and_strict_ortho_grid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            tiles = {}
            for key, lbl, proj in (
                ("hero", "HERO 3/4", "PERSP"),
                ("front", "FRONT (ORTHO)", "ORTHO"),
                ("side", "SIDE (ORTHO)", "ORTHO"),
                ("back", "BACK (ORTHO)", "ORTHO"),
                ("top", "TOP (ORTHO)", "ORTHO"),
                ("rear_34", "REAR 3/4", "PERSP"),
                ("diag_wire", "WIREFRAME", "PERSP"),
                ("diag_parts", "PARTS", "PERSP"),
                ("diag_normals", "NORMALS", "PERSP"),
                ("diag_bottom", "BOTTOM", "PERSP"),
            ):
                p = _make_sample_png(d / f"tile_{key}.png", (70, 90, 120), lbl)
                tiles[key] = {"path": str(p), "label": lbl, "projection": proj, "ortho_scale_m": 4.0 if proj == "ORTHO" else None}

            r1 = _make_sample_png(d / "gsv_corner.png", (120, 80, 60), "Street View 1")
            r2 = _make_sample_png(d / "gsv_front.png", (100, 120, 60), "Street View 2")
            r3 = _make_sample_png(d / "side_ortho.png", (60, 110, 120), "Ortho Side")

            m1 = _make_sample_png(d / "tile_refcam_00.png", (80, 100, 140), "Matched Cam 1")
            m2 = _make_sample_png(d / "tile_refcam_01.png", (90, 110, 140), "Matched Cam 2")

            manifest = {
                "asset_name": "OceanDr800",
                "ortho_grid": True,
                "tiles": tiles,
                "ref_pairs": [
                    {"ref_path": str(r1), "ref_label": "REFERENCE (gsv_corner.png) [STREET_VIEW]", "model_path": str(m1), "model_label": "MODEL — PERSP 28mm", "projection": "PERSP"},
                    {"ref_path": str(r2), "ref_label": "REFERENCE (gsv_front.png) [STREET_VIEW]", "model_path": str(m2), "model_label": "MODEL — PERSP 28mm", "projection": "PERSP"},
                    {"ref_path": str(r3), "ref_label": "BLUEPRINT (side_ortho.png) [SIDE ORTHO]", "model_path": tiles["side"]["path"], "model_label": "MODEL — SIDE (ORTHO)", "projection": "ORTHO", "ortho_scale_m": 4.0},
                ],
            }
            qa = {"pass": True, "asset_name": "OceanDr800", "profile": "roblox", "renderer": "Cycles OPTIX", "total_tris": 18200, "object_count": 5, "size_m": [16.0, 11.0, 10.5], "ground_z": 0.0, "errors": [], "warnings": []}
            man_p = d / "render_manifest.json"
            qa_p = d / "qa_report.json"
            hist_p = d / "review_history.json"
            man_p.write_text(json.dumps(manifest), encoding="utf-8")
            qa_p.write_text(json.dumps(qa), encoding="utf-8")
            hist_p.write_text(json.dumps({"iterations": [{"iteration": 2, "honest_rating": 7.8}]}), encoding="utf-8")

            out_mat = d / "material.png"
            out_diag = d / "diagnostic.png"
            out_ref = d / "ref_comparison.png"
            rc = subprocess.call(
                [
                    sys.executable,
                    str(REPO_ROOT / "engine" / "cad" / "compose_sheet.py"),
                    "--manifest", str(man_p),
                    "--qa-json", str(qa_p),
                    "--out-material", str(out_mat),
                    "--out-diagnostic", str(out_diag),
                    "--out-ref", str(out_ref),
                    "--review-history", str(hist_p),
                    "--ortho-grid",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(out_mat.is_file())
            self.assertTrue(out_diag.is_file())
            self.assertTrue(out_ref.is_file())
            with Image.open(out_ref) as im:
                # 3 stacked pairs should be substantially taller than single-pair comparison!
                self.assertGreater(im.height, 1000)

    def test_studio_api_review_endpoints(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), studio_server.StudioHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                ad = Path(td) / "api_test_asset"
                ad.mkdir()
                _make_sample_png(ad / "renders" / "qa_contact_material.png", (30, 80, 120), "API Test Render")

                # 1. GET /
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
                    self.assertEqual(resp.status, 200)
                    html = resp.read().decode("utf-8")
                    self.assertIn("Enable Iterative Visual Critic", html)
                    self.assertIn("Metric Calibration Grid (Ortho Blueprints Only)", html)
                    self.assertIn("gen-ref-urls", html)
                    self.assertIn("gen-web-research", html)

                # 2. POST /api/review/config (target always locked to 10.0; high_poly & web_research toggles work!)
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/review/config",
                    data=json.dumps({
                        "asset_dir": str(ad),
                        "enabled": True,
                        "target_score": 8.5,
                        "max_iterations": 4,
                        "high_poly_uncapped": True,
                        "allow_web_research": True,
                        "reference_urls": ["https://maps.google.com/?q=800+Ocean+Dr"],
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                    self.assertTrue(body["config"]["enabled"])
                    self.assertEqual(body["config"]["target_score"], 10.0)
                    self.assertIn("[HIGH-POLY UNCAPPED MODE: ON", body["handoff_prompt"])
                    self.assertIn("--max-tris 0", body["handoff_prompt"])
                    self.assertIn("[WEB & LOCATION RESEARCH: ON]", body["handoff_prompt"])
                    self.assertIn("https://maps.google.com/?q=800+Ocean+Dr", body["handoff_prompt"])

                # Turn high_poly_uncapped & allow_web_research OFF again and verify defaults return
                req_off = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/review/config",
                    data=json.dumps({
                        "asset_dir": str(ad),
                        "high_poly_uncapped": False,
                        "allow_web_research": False,
                        "reference_urls": [],
                    }).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_off) as resp:
                    body_off = json.loads(resp.read().decode("utf-8"))
                    self.assertNotIn("[HIGH-POLY UNCAPPED MODE: ON", body_off["handoff_prompt"])
                    self.assertNotIn("[WEB & LOCATION RESEARCH: ON]", body_off["handoff_prompt"])

                # 3. POST /api/review/log
                req2 = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/review/log",
                    data=json.dumps(
                        {
                            "asset_dir": str(ad),
                            "honest_rating": 7.4,
                            "summary": "Solid pass 1",
                            "strengths": ["Clean proportions"],
                            "defects": ["Trim|major|Missing bevel|Add 12mm chamfer"],
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req2) as resp:
                    body2 = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body2["ok"])
                    self.assertEqual(body2["entry"]["honest_rating"], 7.4)

                # 4. GET /api/review/prompt
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/review/prompt?asset_dir={urllib.parse.quote(str(ad))}") as resp:
                    body3 = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body3["ok"])
                    self.assertIn("Missing bevel", body3["prompt"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_bake_guard_flags_env_and_sequential_lock(self) -> None:
        cmd_safe = bake_guard.build_safe_blender_bake_cmd("blender.exe", "bake.py", threads=6, user_addons=False)
        self.assertIn("--factory-startup", cmd_safe)
        self.assertIn("-t", cmd_safe)
        self.assertIn("6", cmd_safe)
        self.assertTrue(any(part.endswith("safe_bake_runner.py") for part in cmd_safe))
        self.assertIn("--", cmd_safe)
        self.assertTrue(cmd_safe[cmd_safe.index("--") + 1].endswith("bake.py"))

        cmd_extra = bake_guard.build_safe_blender_bake_cmd(
            "blender.exe", "bake.py", threads=4, extra_script_args=["--fast"]
        )
        self.assertEqual(cmd_extra[-1], "--fast")

        cmd_blend = bake_guard.build_safe_blender_bake_cmd(
            "blender.exe", "closeups.py", blend_file="asset.blend", threads=6, extra_script_args=["out_dir"]
        )
        self.assertLess(cmd_blend.index("-P"), cmd_blend.index("--"))
        blend_arg = next(a for a in cmd_blend if a.endswith("asset.blend"))
        self.assertLess(cmd_blend.index(blend_arg), cmd_blend.index("-t"))
        self.assertEqual(
            [os.path.normcase(cmd_blend[-2]), cmd_blend[-1]],
            [os.path.normcase(str(Path("closeups.py").resolve())), "out_dir"],
        )

        parse_argv, forwarded = cli._split_script_argv(["run", "closeups.py", "--blend", "asset.blend", "--cooldown", "0.2", "--", "out_dir", "--flag"])
        self.assertEqual(parse_argv, ["run", "closeups.py", "--blend", "asset.blend", "--cooldown", "0.2"])
        self.assertEqual(forwarded, ["out_dir", "--flag"])

        cmd_addons = bake_guard.build_safe_blender_bake_cmd("blender.exe", "bake.py", threads=8, user_addons=True)
        self.assertNotIn("--factory-startup", cmd_addons)

        env = bake_guard.build_safe_cycles_env(threads=6, device="optix", cooldown=1.5, tile_size=256)
        self.assertEqual(env["VELUM_BLENDER_THREADS"], "6")
        self.assertEqual(env["VELUM_CYCLES_DEVICE"], "optix")
        self.assertEqual(env["VELUM_BAKE_COOLDOWN"], "1.5")
        self.assertEqual(env["VELUM_CYCLES_TILE_SIZE"], "256")
        self.assertEqual(env["OMP_NUM_THREADS"], "6")
        self.assertEqual(env["TBB_NUM_THREADS"], "6")
        self.assertEqual(env["OPENBLAS_NUM_THREADS"], "6")
        self.assertEqual(env["MKL_NUM_THREADS"], "6")

        cflags = bake_guard.windows_creationflags()
        if sys.platform == "win32":
            self.assertEqual(cflags, getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x00004000))
        else:
            self.assertEqual(cflags, 0)

        # Verify stale PID lock recovery & clean acquire/release
        with tempfile.TemporaryDirectory() as td:
            lf = Path(td) / "gpu_bake.lock"
            lf.write_text(json.dumps({"pid": 9999999, "label": "stale"}), encoding="utf-8")
            with bake_guard.gpu_bake_lock(enabled=True, lock_file=lf, label="live_test"):
                self.assertTrue(lf.is_file())
            self.assertFalse(lf.exists())

    def test_multi_perspective_azimuth_spread(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "multi_gsv"
            p1 = _make_sample_png(ad / "references" / "gsv_01.png", (40, 80, 120), "GSV 1")
            p2 = _make_sample_png(ad / "references" / "gsv_02.png", (60, 100, 120), "GSV 2")
            r1 = references.analyze_reference_image(p1)
            r2 = references.analyze_reference_image(p2)
            spec_p = references.write_asset_spec(
                ad, slug="multi_gsv", title="Multi GSV", kind="arch", prompt="Street", references=[r1, r2]
            )
            spec = json.loads(spec_p.read_text(encoding="utf-8"))
            az0 = spec["references"][0]["camera"]["azimuth_deg"]
            az1 = spec["references"][1]["camera"]["azimuth_deg"]
            self.assertNotEqual(az0, az1)


class TestVelumForgeMergedFeatures(unittest.TestCase):
    def test_building_and_arch_auto_profile_and_strict_ten(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for kind in ("building", "arch"):
                ad = Path(td) / f"cafe_{kind}"
                created = generator.generate_parametric_scripts(
                    ad,
                    slug=f"cafe_{kind}",
                    title=f"Cafe {kind.title()}",
                    kind=kind,
                    prompt="Art Deco corner bistro",
                    length_m=14.0,
                    references=[],
                    rate_to_ten=True,
                )
                spec = json.loads(Path(created["spec"]).read_text(encoding="utf-8"))
                self.assertEqual(spec["qa_profile"], "game")
                self.assertEqual(spec["bake_res"], 2048)
                self.assertTrue(spec["rate_to_ten"])
                self.assertTrue(spec["review_loop"]["enabled"])
                self.assertTrue(spec["review_loop"]["strict_ten"])
                self.assertEqual(spec["review_loop"]["target_score"], 10.0)

                build_src = Path(created["build_script"]).read_text(encoding="utf-8")
                bake_src = Path(created["bake_script"]).read_text(encoding="utf-8")
                self.assertIn("quadflow", build_src)
                self.assertIn("Z_CEILING_INT", build_src)
                self.assertIn("add_parisian_bistro_chair", build_src)
                self.assertIn("add_channel_tufted_banquette", build_src)
                self.assertIn("build_pendant_with_neon_bulb_meshes", build_src)
                self.assertIn("audit_lighting_fixtures", build_src)
                self.assertIn("refs.load_references", build_src)
                self.assertIn("shared_non_color", bake_src)
                self.assertIn("export.export_roblox", bake_src)

                brief = generator.build_agent_handoff_prompt(ad)
                self.assertIn("velum-architecture-environments", brief)
                self.assertIn("10 out of 10", brief)
                self.assertIn("split them into separate linked instances", brief)
                self.assertNotIn("[HIGH-POLY UNCAPPED MODE: ON", brief)

    def test_high_poly_uncapped_toggle_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Default OFF
            ad_def = Path(td) / "bistro_default"
            created_def = generator.generate_parametric_scripts(
                ad_def,
                slug="bistro_default",
                title="Bistro Default",
                kind="building",
                prompt="Corner bistro",
                length_m=14.0,
                references=[],
            )
            spec_def = json.loads(Path(created_def["spec"]).read_text(encoding="utf-8"))
            self.assertFalse(spec_def["high_poly_uncapped"])
            self.assertEqual(spec_def["qa_max_tris"], 300000)
            brief_def = generator.build_agent_handoff_prompt(ad_def)
            self.assertNotIn("[HIGH-POLY UNCAPPED MODE: ON", brief_def)
            self.assertIn("--max-tris 300000", brief_def)

            # Explicit prompt override high_poly=True activates uncapped block while honoring active standard tier (16 segs / 2 bevels)
            brief_ovr = generator.build_agent_handoff_prompt(ad_def, high_poly=True)
            self.assertIn("[HIGH-POLY UNCAPPED MODE: ON", brief_ovr)
            self.assertIn("--high-poly --max-tris 0", brief_ovr)
            self.assertIn("`16` radial segments (`2` bevel segments)", brief_ovr)

            # Opt-in ON persisted in asset_spec.json
            ad_hp = Path(td) / "bistro_high_poly"
            created_hp = generator.generate_parametric_scripts(
                ad_hp,
                slug="bistro_high_poly",
                title="Bistro High Poly",
                kind="prop",
                prompt="Photorealistic hero patio",
                length_m=2.0,
                references=[],
                high_poly_uncapped=True,
                rate_to_ten=True,
            )
            spec_hp = json.loads(Path(created_hp["spec"]).read_text(encoding="utf-8"))
            self.assertTrue(spec_hp["high_poly_uncapped"])
            self.assertEqual(spec_hp["qa_max_tris"], 0)
            self.assertEqual(spec_hp["qa_profile"], "game")
            brief_hp = generator.build_agent_handoff_prompt(ad_hp)
            self.assertIn("[HIGH-POLY UNCAPPED MODE: ON", brief_hp)
            self.assertIn("--profile game --high-poly --max-tris 0", brief_hp)
            self.assertIn("NEVER stop, approve, or proceed to Stage 5 baking below `10.0 / 10`", brief_hp)

    def test_scaffold_building_and_arch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for kind in ("building", "arch"):
                res = scaffold.scaffold_asset(kind, f"test_{kind}", td)
                btxt = Path(res["build_script"]).read_text(encoding="utf-8")
                ktxt = Path(res["bake_script"]).read_text(encoding="utf-8")
                self.assertIn("quadflow", btxt)
                self.assertIn("Z_CEILING_INT", btxt)
                self.assertIn("add_channel_tufted_banquette", btxt)
                self.assertIn("add_parisian_bistro_chair", btxt)
                self.assertIn("build_pendant_with_neon_bulb_meshes", btxt)
                self.assertIn("audit_lighting_fixtures", btxt)
                self.assertIn("refs.load_references", btxt)
                self.assertIn("exclude_neon=True", ktxt)
                self.assertIn("prepare_dedicated_set_uvs", ktxt)

    def test_doctor_expects_six_skills(self) -> None:
        skills_root = REPO_ROOT / "plugins" / "velum-forge" / "skills"
        found = sorted(p.name for p in skills_root.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
        self.assertEqual(
            found,
            [
                "velum-3d-workflow",
                "velum-architecture-environments",
                "velum-cad-brep",
                "velum-in-place-retexture",
                "velum-organic-species",
                "velum-pbr-bake-lods",
                "velum-ugc-accessories",
                "velum-weapons-firearms",
            ],
        )
        rep = doctor.run_doctor()
        agy_chk = next((c for c in rep.get("checks") or [] if c.get("id") == "antigravity"), None)
        self.assertIsNotNone(agy_chk)
        self.assertIn("8/8 skills", str(agy_chk.get("detail") or ""))

    def test_opt_in_web_research_reference_urls_and_arch_craft_guardrails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Default OFF: allow_web_research is False and reference_urls is empty
            ad_off = Path(td) / "cafe_offline"
            created_off = generator.generate_parametric_scripts(
                ad_off,
                slug="cafe_offline",
                title="Cafe Offline",
                kind="building",
                prompt="Corner Art Deco bistro with patio and lounge",
                length_m=18.0,
                references=[],
            )
            spec_off = json.loads(Path(created_off["spec"]).read_text(encoding="utf-8"))
            self.assertFalse(spec_off["allow_web_research"])
            self.assertEqual(spec_off["reference_urls"], [])
            brief_off = generator.build_agent_handoff_prompt(ad_off)
            self.assertNotIn("[WEB & LOCATION RESEARCH: ON]", brief_off)
            # Architectural craft & separation guardrails MUST always appear on building briefs
            self.assertIn("add_parisian_bistro_chair", brief_off)
            self.assertIn("add_parisian_bistro_table", brief_off)
            self.assertIn("add_swivel_barstool", brief_off)
            self.assertIn("add_lounge_armchair", brief_off)
            self.assertIn("add_channel_tufted_banquette", brief_off)
            self.assertIn("build_pendant_with_neon_bulb_meshes", brief_off)
            self.assertIn("hypot(leg_x, leg_y) == R_seat", brief_off)
            self.assertIn("Never Merge Movable Furniture Into Walls/Windows", brief_off)
            self.assertIn("Zero Wall / Window-Reveal Holes", brief_off)
            self.assertIn('sc_role="neon"', brief_off)
            self.assertIn("Mandatory Close-Up Macro Inspection", brief_off)

            # Explicit brief override turns web research ON without modifying spec
            brief_ovr = generator.build_agent_handoff_prompt(ad_off, web_research=True)
            self.assertIn("[WEB & LOCATION RESEARCH: ON]", brief_ovr)

            # Supplying reference_urls auto-enables allow_web_research and deduplicates cleanly
            ad_web = Path(td) / "cafe_web"
            created_web = generator.generate_parametric_scripts(
                ad_web,
                slug="cafe_web",
                title="Cafe Web",
                kind="building",
                prompt="Ocean Drive restaurant with branded umbrellas",
                length_m=18.0,
                references=[],
                reference_urls=[
                    "https://maps.google.com/?q=800+Ocean+Dr+Miami+Beach",
                    "https://newscafesouthbeach.com/",
                    "https://newscafesouthbeach.com/",
                ],
            )
            spec_web = json.loads(Path(created_web["spec"]).read_text(encoding="utf-8"))
            self.assertTrue(spec_web["allow_web_research"])
            self.assertEqual(
                spec_web["reference_urls"],
                [
                    "https://maps.google.com/?q=800+Ocean+Dr+Miami+Beach",
                    "https://newscafesouthbeach.com/",
                ],
            )
            brief_web = generator.build_agent_handoff_prompt(ad_web)
            self.assertIn("[WEB & LOCATION RESEARCH: ON]", brief_web)
            self.assertIn("https://maps.google.com/?q=800+Ocean+Dr+Miami+Beach", brief_web)
            self.assertIn("https://newscafesouthbeach.com/", brief_web)

            next_prompt = review.build_next_iteration_prompt(ad_web)
            self.assertIn("Web & Location Research (`ON`)", next_prompt)
            self.assertIn("add_channel_tufted_banquette", next_prompt)
            self.assertIn('sc_role="neon"', next_prompt)

    def test_studio_discover_assets_and_new_examples(self) -> None:
        discovered = {a["name"]: a for a in studio_server.discover_assets()}
        for expected in ("mahi_mahi", "sunrunner_24", "news_cafe_south_beach", "cruiser_boat_7c", "memorial"):
            self.assertIn(expected, discovered)
        nc = discovered["news_cafe_south_beach"]
        self.assertEqual(nc["kind"], "building")
        self.assertEqual(nc["qa_profile"], "game")
        self.assertEqual(nc["bake_res"], 2048)
        self.assertEqual(len(nc["references"]), 5)
        self.assertFalse(nc["include_botanics"])
        self.assertFalse(nc["include_roads"])
        self.assertFalse(nc["generate_lods"])
        self.assertFalse(nc["generate_variants"])
        self.assertEqual(nc["detail_tier"], "standard")


class TestVelumForgeV13OptInAndDetailTiers(unittest.TestCase):
    def test_four_opt_in_toggles_default_false_and_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad_def = Path(td) / "garage_default"
            ad_def.mkdir()
            spec_p = references.write_asset_spec(
                ad_def, slug="garage_default", title="Garage Default", kind="building", prompt="Auto shop"
            )
            spec = json.loads(spec_p.read_text(encoding="utf-8"))
            self.assertFalse(spec["include_botanics"])
            self.assertFalse(spec["include_roads"])
            self.assertFalse(spec["generate_lods"])
            self.assertFalse(spec["generate_variants"])
            self.assertEqual(spec["variants_count"], 1)
            self.assertEqual(spec["detail_tier"], "standard")
            self.assertEqual(spec["detail_overrides"], {})
            self.assertIn("--detail-tier standard", spec["workflow_commands"]["qa"])
            self.assertNotIn("--lods", spec["workflow_commands"]["bake"])
            self.assertNotIn("--variants", spec["workflow_commands"]["bake"])

            ad_on = Path(td) / "garage_full"
            ad_on.mkdir()
            spec_on_p = references.write_asset_spec(
                ad_on,
                slug="garage_full",
                title="Garage Full",
                kind="building",
                prompt="Auto shop with palms, street, variants, and LODs",
                include_botanics=True,
                include_roads=True,
                generate_lods=True,
                generate_variants=True,
                detail_tier="ultra",
                detail_overrides={"hero_prop": 48, "secondary_prop": 16},
            )
            spec_on = json.loads(spec_on_p.read_text(encoding="utf-8"))
            self.assertTrue(spec_on["include_botanics"])
            self.assertTrue(spec_on["include_roads"])
            self.assertTrue(spec_on["generate_lods"])
            self.assertTrue(spec_on["generate_variants"])
            self.assertEqual(spec_on["variants_count"], 4)
            self.assertEqual(spec_on["detail_tier"], "ultra")
            self.assertEqual(spec_on["detail_overrides"], {"hero_prop": 48, "secondary_prop": 16})
            self.assertIn("--detail-tier ultra", spec_on["workflow_commands"]["qa"])
            self.assertIn("--lods", spec_on["workflow_commands"]["bake"])
            self.assertIn("--variants", spec_on["workflow_commands"]["bake"])

    def test_detail_tier_presets_overrides_and_high_poly_coexistence(self) -> None:
        self.assertEqual(references.DETAIL_TIER_PRESETS["low"]["hero_segs"], 8)
        self.assertEqual(references.DETAIL_TIER_PRESETS["standard"]["hero_segs"], 16)
        self.assertEqual(references.DETAIL_TIER_PRESETS["high"]["hero_segs"], 24)
        self.assertEqual(references.DETAIL_TIER_PRESETS["ultra"]["hero_segs"], 32)
        self.assertEqual(references.DETAIL_TIER_PRESETS["low"]["bevel_segs"], 1)
        self.assertEqual(references.DETAIL_TIER_PRESETS["standard"]["bevel_segs"], 2)
        self.assertEqual(references.DETAIL_TIER_PRESETS["high"]["bevel_segs"], 3)
        self.assertEqual(references.DETAIL_TIER_PRESETS["ultra"]["bevel_segs"], 4)
        self.assertIn("1 bevel", references.DETAIL_TIER_PRESETS["low"]["label"])
        self.assertIn("2 bevels", references.DETAIL_TIER_PRESETS["standard"]["label"])
        self.assertIn("3 bevels", references.DETAIL_TIER_PRESETS["high"]["label"])
        self.assertIn("4 bevels", references.DETAIL_TIER_PRESETS["ultra"]["label"])

        # Keep engine/blender/vflib/detail.py synchronized with references.DETAIL_TIER_PRESETS
        detail_py = Path(references.__file__).resolve().parent.parent / "engine" / "blender" / "vflib" / "detail.py"
        spec_mod = importlib.util.spec_from_file_location("_vf_detail_sync_test", str(detail_py))
        assert spec_mod is not None and spec_mod.loader is not None
        vf_detail = importlib.util.module_from_spec(spec_mod)
        spec_mod.loader.exec_module(vf_detail)

        for tier_name, ref_preset in references.DETAIL_TIER_PRESETS.items():
            eng_spec = vf_detail.resolve_detail_tier(tier_name)
            for key in ("hero_segs", "tube_segs", "arch_fillet_segs", "bevel_segs", "min_n_eff", "cad_max_tris_per_prop"):
                self.assertEqual(eng_spec[key], ref_preset[key], f"Mismatch on {tier_name}.{key}")
            self.assertIn("bevel", eng_spec.label.lower())
        self.assertEqual(
            references.normalize_detail_overrides("hero_prop=32, secondary_prop=16"),
            {"hero_prop": 32, "secondary_prop": 16},
        )
        self.assertEqual(
            references.normalize_detail_overrides('{"cad_hardware": 24, "furniture": 32}'),
            {"cad_hardware": 24, "furniture": 32},
        )

        with tempfile.TemporaryDirectory() as td:
            # High-Poly ON without explicit detail_tier auto-defaults to "high"
            ad_hp = Path(td) / "hp_auto"
            ad_hp.mkdir()
            sp_hp = references.write_asset_spec(
                ad_hp, slug="hp_auto", title="HP Auto", kind="building", prompt="Bistro", high_poly_uncapped=True
            )
            spec_hp = json.loads(sp_hp.read_text(encoding="utf-8"))
            self.assertTrue(spec_hp["high_poly_uncapped"])
            self.assertEqual(spec_hp["qa_max_tris"], 0)
            self.assertEqual(spec_hp["detail_tier"], "high")

            # High-Poly ON with explicit tier preserves explicit tier ("ultra" or "standard")
            ad_ultra = Path(td) / "hp_ultra"
            ad_ultra.mkdir()
            sp_u = references.write_asset_spec(
                ad_ultra,
                slug="hp_ultra",
                title="HP Ultra",
                kind="building",
                prompt="Bistro",
                high_poly_uncapped=True,
                detail_tier="ultra",
            )
            self.assertEqual(json.loads(sp_u.read_text(encoding="utf-8"))["detail_tier"], "ultra")

            # set_review_config auto-bumps standard -> high on high_poly_uncapped=True, while honoring explicit tier
            ad_rev = Path(td) / "rev_tier"
            ad_rev.mkdir()
            references.write_asset_spec(ad_rev, slug="rev_tier", title="Rev Tier", kind="building", prompt="Shop")
            review.set_review_config(ad_rev, high_poly_uncapped=True)
            s1 = json.loads((ad_rev / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(s1["detail_tier"], "high")
            self.assertEqual(s1["qa_max_tris"], 0)
            review.set_review_config(ad_rev, detail_tier="low", detail_overrides={"hero_prop": 32})
            s2 = json.loads((ad_rev / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(s2["detail_tier"], "low")
            self.assertEqual(s2["detail_overrides"], {"hero_prop": 32})
            self.assertTrue(s2["high_poly_uncapped"])

    def test_roads_off_zero_apron_and_opt_in_template_guards(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "flush_shop"
            created = generator.generate_parametric_scripts(
                ad, slug="flush_shop", title="Flush Shop", kind="building", prompt="Minimalist garage", length_m=14.0, references=[]
            )
            build_src = Path(created["build_script"]).read_text(encoding="utf-8")
            bake_src = Path(created["bake_script"]).read_text(encoding="utf-8")
            self.assertIn("INCLUDE_BOTANICS = False", build_src)
            self.assertIn("INCLUDE_ROADS = False", build_src)
            self.assertIn("Z_SW = 0.152 if INCLUDE_ROADS else 0.000", build_src)
            self.assertIn("if include_roads:", build_src)
            self.assertIn("if include_botanics and col_bot is not None:", build_src)
            self.assertIn("DEFAULT_GENERATE_LODS = False", bake_src)
            self.assertIn("DEFAULT_GENERATE_VARIANTS = False", bake_src)
            self.assertIn("VELUM_GENERATE_LODS", bake_src)
            self.assertIn("VELUM_GENERATE_VARIANTS", bake_src)
            self.assertIn("if gen_lods:", bake_src)

            # Fish/prop bake template also respects VELUM_GENERATE_LODS / VELUM_GENERATE_VARIANTS
            ad_prop = Path(td) / "reef_fish"
            created_prop = generator.generate_parametric_scripts(
                ad_prop, slug="reef_fish", title="Reef Fish", kind="fish", prompt="Snapper", length_m=0.8, references=[]
            )
            prop_bake = Path(created_prop["bake_script"]).read_text(encoding="utf-8")
            self.assertIn("DEFAULT_GENERATE_LODS = False", prop_bake)
            self.assertIn("DEFAULT_GENERATE_VARIANTS = False", prop_bake)
            self.assertIn("active_variants = VARIANTS if gen_variants else VARIANTS[:1]", prop_bake)
            self.assertIn('"variants_lineup.png" if gen_variants else "blender-render-check.png"', prop_bake)

            # Scaffold writes asset_spec.json and guards botanics, roads, LODs, variants
            sc_res = scaffold.scaffold_asset("building", "clean_studio", td)
            self.assertTrue(Path(sc_res["spec"]).is_file())
            sc_spec = json.loads(Path(sc_res["spec"]).read_text(encoding="utf-8"))
            self.assertFalse(sc_spec["include_botanics"])
            self.assertFalse(sc_spec["include_roads"])
            self.assertFalse(sc_spec["generate_lods"])
            self.assertFalse(sc_spec["generate_variants"])
            self.assertEqual(sc_spec["detail_tier"], "standard")
            sc_build = Path(sc_res["build_script"]).read_text(encoding="utf-8")
            sc_bake = Path(sc_res["bake_script"]).read_text(encoding="utf-8")
            self.assertIn("INCLUDE_ROADS = False", sc_build)
            self.assertIn("INCLUDE_BOTANICS = False", sc_build)
            self.assertIn("if gen_lods:", sc_bake)

    def test_brief_grill_me_ref_photo_ask_policy_and_dynamic_stages(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "miami_garage"
            ref_png = _make_sample_png(ad / "references" / "gsv_front.png", (60, 90, 120), "Street View")
            r_meta = references.analyze_reference_image(ref_png)
            generator.generate_parametric_scripts(
                ad,
                slug="miami_garage",
                title="Miami Garage",
                kind="building",
                prompt="Art Deco 3-bay custom garage",
                length_m=24.0,
                references=[r_meta],
                detail_tier="high",
                detail_overrides={"hero_prop": 32, "secondary_prop": 16},
            )

            brief = generator.build_agent_handoff_prompt(ad)
            # Mandatory Pre-Build Grill-Me Interview & Reference-Photo Ask-User Policy
            self.assertIn("[PRE-BUILD GRILL-ME INTERVIEW]", brief)
            self.assertIn("Reference Photos Attached", brief)
            self.assertIn("**Botanics**", brief)
            self.assertIn("**Roads**", brief)
            self.assertIn("**Variants**", brief)
            self.assertIn("Keep **LODs** strictly `OFF`", brief)

            # Opt-In Features & Roads=OFF zero-apron contract
            self.assertIn("[OPT-IN FEATURES]", brief)
            self.assertIn("`Z = 0.0000 m` with ZERO apron", brief)
            self.assertIn("variants_count: 1", brief)
            # Stage 5 omits multi-variant lineup & LOD comparison sheet when both are OFF!
            stage5 = brief.split("5. **Bake Dedicated", 1)[1]
            self.assertNotIn("renders/variants_lineup.png", stage5)
            self.assertNotIn("renders/lod_comparison_sheet.png", stage5)
            self.assertIn("Single Primary Finish — Variants & LODs OFF", stage5)
            self.assertNotIn(" --lods", stage5)
            self.assertNotIn(" --variants", stage5)

            # Detail Tier & Hard-Surface/Doors/QA Cohesion contract
            self.assertIn("[ASSET DETAIL TIER & COHESION]", brief)
            self.assertIn('detail_tier = "high"', brief)
            self.assertIn('"hero_prop": 32', brief)
            self.assertIn("vflib.arch.Footprint2D", brief)
            self.assertIn("vflib.doors.build_hinged_door_assembly", brief)
            self.assertIn("vflib.doors.build_sectional_bay_door", brief)
            self.assertIn("--detail-tier high", brief)

            # Explicit brief overrides activate LODs & Variants dynamically
            brief_both = generator.build_agent_handoff_prompt(ad, generate_lods=True, generate_variants=True)
            self.assertIn("renders/variants_lineup.png", brief_both)
            self.assertIn("renders/lod_comparison_sheet.png", brief_both)
            self.assertIn(" --lods --variants", brief_both)

            # Next-iteration critique prompt enforces active toggle boundaries & detail tier
            nxt = review.build_next_iteration_prompt(ad)
            self.assertIn("`include_botanics`: `OFF`", nxt)
            self.assertIn("`include_roads`: `OFF`", nxt)
            self.assertIn("`Z = 0.0000 m` with ZERO apron", nxt)
            self.assertIn("`generate_lods`: `OFF`", nxt)
            self.assertIn("`generate_variants`: `OFF`", nxt)
            self.assertIn("Active Detail Tier & Cohesion Gate (`high`", nxt)
            self.assertIn("--detail-tier high", nxt)

    def test_bake_guard_env_opt_in_propagation_and_cli_flags(self) -> None:
        env = bake_guard.build_safe_cycles_env(
            threads=4, generate_lods=False, generate_variants=True, detail_tier="high"
        )
        self.assertEqual(env["VELUM_GENERATE_LODS"], "0")
        self.assertEqual(env["VELUM_GENERATE_VARIANTS"], "1")
        self.assertEqual(env["VELUM_DETAIL_TIER"], "high")

        with tempfile.TemporaryDirectory() as td:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli.main(
                    [
                        "generate",
                        "cli_showroom",
                        "--kind",
                        "building",
                        "--dir",
                        td,
                        "--engine",
                        "handoff",
                        "--botanics",
                        "--detail-tier",
                        "high",
                        "--detail-override",
                        "hero_prop=32",
                    ]
                )
            self.assertEqual(rc, 0)
            ad = Path(td) / "cli_showroom"
            spec = json.loads((ad / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertTrue(spec["include_botanics"])
            self.assertFalse(spec["include_roads"])
            self.assertFalse(spec["generate_lods"])
            self.assertFalse(spec["generate_variants"])
            self.assertEqual(spec["variants_count"], 1)
            self.assertEqual(spec["detail_tier"], "high")
            self.assertEqual(spec["detail_overrides"], {"hero_prop": 32})

            # `vforge brief` CLI overrides work cleanly
            buf_brf = io.StringIO()
            with contextlib.redirect_stdout(buf_brf):
                rc_brf = cli.main(["brief", str(ad), "--roads", "--lods", "--variants", "--detail-tier", "ultra"])
            self.assertEqual(rc_brf, 0)
            brf_out = buf_brf.getvalue()
            self.assertIn('detail_tier = "ultra"', brf_out)
            self.assertIn(" --lods --variants", brf_out)

            with contextlib.redirect_stdout(io.StringIO()):
                rc_cfg = cli.main(
                    [
                        "review",
                        "config",
                        str(ad),
                        "--roads",
                        "--lods",
                        "--variants",
                        "--detail-tier",
                        "ultra",
                        "--detail-override",
                        "secondary_prop=16",
                    ]
                )
            self.assertEqual(rc_cfg, 0)
            spec2 = json.loads((ad / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertTrue(spec2["include_roads"])
            self.assertTrue(spec2["generate_lods"])
            self.assertTrue(spec2["generate_variants"])
            self.assertEqual(spec2["variants_count"], 4)
            self.assertEqual(spec2["detail_tier"], "ultra")
            self.assertEqual(spec2["detail_overrides"], {"secondary_prop": 16})

            with contextlib.redirect_stdout(io.StringIO()):
                rc_new = cli.main(["new", "building", "cli_loft", "--dir", td, "--detail-tier", "low"])
            self.assertEqual(rc_new, 0)
            loft_spec = json.loads((Path(td) / "cli_loft" / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(loft_spec["detail_tier"], "low")
            self.assertFalse(loft_spec["include_botanics"])
            self.assertFalse(loft_spec["include_roads"])

    def test_studio_server_generate_review_scaffold_and_ui_controls(self) -> None:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), studio_server.StudioHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1. GET / exposes all 4 opt-in switches (unchecked by default), badges & Detail Tier dropdown
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
                html = resp.read().decode("utf-8")
                for needle in (
                    'id="gen-botanics"',
                    'id="gen-roads"',
                    'id="gen-lods"',
                    'id="gen-variants"',
                    'id="gen-detail-tier"',
                    'id="gen-detail-overrides"',
                    "Compute-heavy",
                    "Token/Compute-heavy",
                    "Low &middot; 8 segs &middot; 1 bevel",
                    "Standard &middot; 16 segs &middot; 2 bevels",
                    "High &middot; 24 segs &middot; 3 bevels",
                    "Ultra &middot; 32 segs &middot; 4 bevels",
                ):
                    self.assertIn(needle, html)
                # None of the 4 opt-in toggles may be pre-checked in HTML
                self.assertNotIn('id="gen-botanics" checked', html)
                self.assertNotIn('id="gen-roads" checked', html)
                self.assertNotIn('id="gen-lods" checked', html)
                self.assertNotIn('id="gen-variants" checked', html)

            with tempfile.TemporaryDirectory() as td:
                # 2. POST /api/generate (handoff) defaults -> all 4 False, standard tier, variants_count=1
                req_def = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/generate",
                    data=json.dumps(
                        {
                            "name": "studio_default_bldg",
                            "kind": "building",
                            "prompt": "Modern showroom",
                            "engine": "handoff",
                            "parent_dir": td,
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_def) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                    self.assertFalse(body["options"]["include_botanics"])
                    self.assertFalse(body["options"]["include_roads"])
                    self.assertFalse(body["options"]["generate_lods"])
                    self.assertFalse(body["options"]["generate_variants"])
                    self.assertEqual(body["options"]["detail_tier"], "standard")
                    self.assertIn("[PRE-BUILD GRILL-ME INTERVIEW]", body["handoff_prompt"])
                    self.assertIn("ZERO apron", body["handoff_prompt"])

                spec_def = json.loads((Path(td) / "studio_default_bldg" / "asset_spec.json").read_text(encoding="utf-8"))
                self.assertEqual(spec_def["variants_count"], 1)
                self.assertFalse(spec_def["include_roads"])

                # 3. POST /api/generate (handoff) with explicit ON flags + ultra tier + overrides
                req_on = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/generate",
                    data=json.dumps(
                        {
                            "name": "studio_full_bldg",
                            "kind": "building",
                            "prompt": "Full showroom",
                            "engine": "handoff",
                            "parent_dir": td,
                            "include_botanics": True,
                            "include_roads": True,
                            "generate_lods": True,
                            "generate_variants": True,
                            "detail_tier": "ultra",
                            "detail_overrides": {"hero_prop": 48, "secondary_prop": 16},
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_on) as resp:
                    body_on = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body_on["ok"])
                    self.assertEqual(body_on["options"]["detail_tier"], "ultra")
                    self.assertEqual(body_on["options"]["detail_overrides"], {"hero_prop": 48, "secondary_prop": 16})
                    self.assertIn("renders/variants_lineup.png", body_on["handoff_prompt"])
                    self.assertIn("renders/lod_comparison_sheet.png", body_on["handoff_prompt"])

                # 4. POST /api/review/config toggles opt-in flags & High-Poly -> high auto-bump
                ad_def = Path(td) / "studio_default_bldg"
                req_cfg = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/review/config",
                    data=json.dumps(
                        {
                            "asset_dir": str(ad_def),
                            "high_poly_uncapped": True,
                            "include_botanics": True,
                            "generate_lods": True,
                            "detail_overrides": "hero_prop=32, secondary_prop=16",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_cfg) as resp:
                    body_cfg = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body_cfg["ok"])
                    self.assertEqual(body_cfg["spec_options"]["detail_tier"], "high")
                    self.assertTrue(body_cfg["spec_options"]["include_botanics"])
                    self.assertFalse(body_cfg["spec_options"]["include_roads"])
                    self.assertTrue(body_cfg["spec_options"]["generate_lods"])
                    self.assertFalse(body_cfg["spec_options"]["generate_variants"])
                    self.assertEqual(
                        body_cfg["spec_options"]["detail_overrides"], {"hero_prop": 32, "secondary_prop": 16}
                    )
                    self.assertIn("--detail-tier high", body_cfg["next_iteration_prompt"])

                # 5. POST /api/scaffold forwards toggles & writes asset_spec.json
                req_sc = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/scaffold",
                    data=json.dumps(
                        {
                            "kind": "building",
                            "name": "studio_scaf",
                            "parent_dir": td,
                            "include_roads": True,
                            "detail_tier": "low",
                        }
                    ).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req_sc) as resp:
                    body_sc = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body_sc["ok"])
                    sc_spec = json.loads(Path(body_sc["created"]["spec"]).read_text(encoding="utf-8"))
                    self.assertTrue(sc_spec["include_roads"])
                    self.assertFalse(sc_spec["include_botanics"])
                    self.assertEqual(sc_spec["detail_tier"], "low")
        finally:
            srv.shutdown()
            srv.server_close()


class TestVelumForgeArchAuditAndCadHygiene(unittest.TestCase):
    def test_compose_sheet_generates_arch_audit_sheet_and_updates_qa_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            tiles = {}
            for key, lbl, proj in (
                ("hero", "HERO 3/4", "PERSP"),
                ("front", "FRONT (ORTHO)", "ORTHO"),
                ("side", "SIDE (ORTHO)", "ORTHO"),
                ("back", "BACK (ORTHO)", "ORTHO"),
                ("top", "TOP (ORTHO)", "ORTHO"),
                ("rear_34", "REAR 3/4", "PERSP"),
                ("diag_wire", "WIREFRAME", "PERSP"),
                ("diag_parts", "PARTS", "PERSP"),
                ("diag_normals", "NORMALS", "PERSP"),
                ("diag_bottom", "BOTTOM", "PERSP"),
            ):
                p = _make_sample_png(d / f"tile_{key}.png", (70, 90, 120), lbl)
                tiles[key] = {"path": str(p), "label": lbl, "projection": proj, "ortho_scale_m": 12.0 if proj == "ORTHO" else None}

            arch_audit_tiles = []
            for key, section, lbl, col in (
                ("elev_front", "elevations", "FRONT (+Y) ELEVATION", (60, 100, 140)),
                ("elev_back", "elevations", "BACK (-Y) ELEVATION [MANDATORY]", (140, 80, 60)),
                ("elev_left", "elevations", "LEFT (-X) ELEVATION", (70, 110, 90)),
                ("elev_right", "elevations", "RIGHT (+X) ELEVATION", (90, 90, 130)),
                ("door_rear_ext", "doors", "[REAR] Workshop Door — EXTERIOR", (120, 90, 60)),
                ("door_rear_int", "doors", "[REAR] Workshop Door — INTERIOR", (80, 100, 110)),
                ("bay_t0", "bay_doors", "BAY DOOR t=0.0 CLOSED", (65, 85, 115)),
                ("bay_t5", "bay_doors", "BAY DOOR t=0.5 MID-BEND", (75, 95, 125)),
                ("bay_t1", "bay_doors", "BAY DOOR t=1.0 OPEN", (85, 105, 135)),
                ("macro_vents", "macros", "REAR VENTS & BELT COURSE", (100, 90, 80)),
                ("macro_hvac", "macros", "ROOFTOP HVAC SHROUD & HUB", (90, 100, 110)),
                ("macro_parapet", "macros", "STEPPED PARAPET & COPING", (110, 105, 95)),
                ("macro_plinth", "macros", "PLINTH & PILASTER BASE", (95, 95, 95)),
            ):
                p = _make_sample_png(d / f"arch_{key}.png", col, lbl)
                arch_audit_tiles.append(
                    {
                        "key": key,
                        "section": section,
                        "label": lbl,
                        "path": str(p),
                        "projection": "ORTHO" if section == "elevations" else "PERSP",
                    }
                )

            manifest = {
                "asset_name": "AutoBayMiami",
                "tiles": tiles,
                "arch_audit_tiles": arch_audit_tiles,
            }
            qa = {
                "pass": True,
                "asset_name": "AutoBayMiami",
                "profile": "game",
                "detail_tier": "standard",
                "renderer": "Cycles OPTIX",
                "total_tris": 145000,
                "object_count": 48,
                "size_m": [24.5, 16.0, 7.2],
                "ground_z": 0.0,
                "errors": [],
                "warnings": [],
            }
            man_p = d / "render_manifest.json"
            qa_p = d / "qa_report.json"
            man_p.write_text(json.dumps(manifest), encoding="utf-8")
            qa_p.write_text(json.dumps(qa), encoding="utf-8")

            out_mat = d / "contact_sheet_material.png"
            out_diag = d / "contact_sheet_diagnostic.png"
            expected_arch = d / "contact_sheet_arch_audit.png"

            rc = subprocess.call(
                [
                    sys.executable,
                    str(REPO_ROOT / "engine" / "cad" / "compose_sheet.py"),
                    "--manifest", str(man_p),
                    "--qa-json", str(qa_p),
                    "--out-material", str(out_mat),
                    "--out-diagnostic", str(out_diag),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue(expected_arch.is_file())
            with Image.open(expected_arch) as im:
                self.assertGreaterEqual(im.width, 3360)
                self.assertGreater(im.height, 2000)

            qa_after = json.loads(qa_p.read_text(encoding="utf-8"))
            self.assertEqual(Path(qa_after["arch_audit_sheet"]).resolve(), expected_arch.resolve())

            # Explicit --out-arch-audit override also updates qa_report.json
            custom_arch = d / "custom_arch_audit.png"
            rc2 = subprocess.call(
                [
                    sys.executable,
                    str(REPO_ROOT / "engine" / "cad" / "compose_sheet.py"),
                    "--manifest", str(man_p),
                    "--qa-json", str(qa_p),
                    "--out-material", str(out_mat),
                    "--out-diagnostic", str(out_diag),
                    "--out-arch-audit", str(custom_arch),
                ]
            )
            self.assertEqual(rc2, 0)
            self.assertTrue(custom_arch.is_file())
            qa_after2 = json.loads(qa_p.read_text(encoding="utf-8"))
            self.assertEqual(Path(qa_after2["arch_audit_sheet"]).resolve(), custom_arch.resolve())

    def test_cad_bridge_mesh_hygiene_and_assembly_clearances(self) -> None:
        import importlib.util
        import numpy as np

        cb_path = REPO_ROOT / "engine" / "cad" / "cad_bridge.py"
        spec = importlib.util.spec_from_file_location("_test_cad_bridge", str(cb_path))
        self.assertIsNotNone(spec)
        assert spec is not None and spec.loader is not None
        cad_bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cad_bridge)

        self.assertAlmostEqual(cad_bridge.MIN_STACKED_PART_CLEARANCE_M, 0.002, places=6)

        class _SimpleMesh:
            def __init__(self, verts: np.ndarray, faces: np.ndarray) -> None:
                self.vertices = np.asarray(verts, dtype=np.float64)
                self.faces = np.asarray(faces, dtype=np.int64)
                self.bounds = np.array([self.vertices.min(axis=0), self.vertices.max(axis=0)], dtype=np.float64)

        def _make_plate(z0: float, z1: float, xy: float = 0.05) -> _SimpleMesh:
            verts = np.array(
                [
                    [-xy, -xy, z0], [xy, -xy, z0], [xy, xy, z0], [-xy, xy, z0],
                    [-xy, -xy, z1], [xy, -xy, z1], [xy, xy, z1], [-xy, xy, z1],
                ],
                dtype=np.float64,
            )
            faces = np.array(
                [
                    [0, 2, 1], [0, 3, 2],
                    [4, 5, 6], [4, 6, 7],
                    [0, 1, 5], [0, 5, 4],
                    [1, 2, 6], [1, 6, 5],
                    [2, 3, 7], [2, 7, 6],
                    [3, 0, 4], [3, 4, 7],
                ],
                dtype=np.int64,
            )
            return _SimpleMesh(verts, faces)

        # 1. Clean mesh passes check_mesh_hygiene with zero warnings
        clean_plate = _make_plate(0.0, 0.01)
        hyg_clean = cad_bridge.check_mesh_hygiene(clean_plate, part_name="CleanHub")
        self.assertEqual(hyg_clean["degenerate_tris"], 0)
        self.assertEqual(hyg_clean["coplanar_overlap_pairs"], 0)
        self.assertEqual(hyg_clean["warnings"], [])

        # 2. Mesh with zero-area degenerate tri + coplanar overlapping faces is flagged
        bad_verts = np.vstack([clean_plate.vertices, [[0.0, 0.0, 0.01]]])
        bad_faces = np.vstack(
            [
                clean_plate.faces,
                [[4, 5, 6], [4, 6, 7]],  # duplicate coplanar top face (z-fighting!)
                [[8, 8, 5]],             # degenerate zero-area triangle
            ]
        )
        hyg_bad = cad_bridge.check_mesh_hygiene(_SimpleMesh(bad_verts, bad_faces), part_name="BadRotor")
        self.assertGreaterEqual(hyg_bad["degenerate_tris"], 1)
        self.assertGreaterEqual(hyg_bad["coplanar_overlap_pairs"], 1)
        self.assertTrue(len(hyg_bad["warnings"]) >= 2)

        # 3. Stacked multi-material CAD sub-parts with 0.5 mm gap (< 2 mm) MUST fail check_assembly_clearances
        rotor = _make_plate(0.000, 0.010, xy=0.015)
        hub_too_close = _make_plate(0.0105, 0.0205, xy=0.015)  # 0.5 mm gap!
        clr_bad = cad_bridge.check_assembly_clearances({"Rotor": rotor, "Hub": hub_too_close})
        self.assertEqual(len(clr_bad["violations"]), 1)
        self.assertLess(clr_bad["violations"][0]["measured_clearance_m"], 0.002)
        self.assertTrue(len(clr_bad["warnings"]) == 1)

        # 4. Stacked CAD sub-parts with 3.0 mm gap (>= 2 mm) MUST pass cleanly
        hub_clear = _make_plate(0.013, 0.023, xy=0.015)  # 3.0 mm gap!
        clr_ok = cad_bridge.check_assembly_clearances({"Rotor": rotor, "Hub": hub_clear})
        self.assertEqual(clr_ok["violations"], [])
        self.assertEqual(clr_ok["warnings"], [])

    def test_universal_rules_skills_and_docs_codify_arch_audit_and_new_apis(self) -> None:
        arch_audit_docs = [
            REPO_ROOT / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-3d-workflow" / "SKILL.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-architecture-environments" / "SKILL.md",
            REPO_ROOT / "docs" / "AI_AGENT_PLAYBOOK.md",
            REPO_ROOT / "README.md",
        ]
        for doc_path in arch_audit_docs:
            txt = doc_path.read_text(encoding="utf-8")
            for needle in (
                "contact_sheet_arch_audit.png",
                "arch_audit_sheet",
                "BACK",
                "-Y",
                "[REAR]",
                "add_rooftop_hvac_unit",
                "add_plinth",
                "build_parapet_coping",
                "audit_sectional_doors",
                "audit_door_openings",
                "audit_trim_and_opening_clearances",
                "audit_cad_sharp_creases",
                "_run_fast_zfighting_check",
            ):
                self.assertIn(needle, txt, msg=f"Missing {needle!r} in {doc_path.relative_to(REPO_ROOT)}")

        cad_skill = (REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-cad-brep" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        for needle in (
            "apply_cad_shading_hygiene",
            "import_cad_glb",
            "MIN_STACKED_PART_CLEARANCE_M",
            "check_assembly_clearances",
            "check_mesh_hygiene",
            "audit_cad_sharp_creases",
        ):
            self.assertIn(needle, cad_skill)

        bake_skill = (REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-pbr-bake-lods" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        for needle in (
            "ARMATURE",
            "vertex groups",
            "_Frame",
            "_Glass",
            "weld_wall_solids",
            "add_window_assembly",
            "add_curtain_wall",
            "audit_window_openings",
            "triangulate_ngons_only=True",
        ):
            self.assertIn(needle, bake_skill)

    def test_building_templates_use_welded_wall_shell_and_gap_free_windows(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for kind in ("building", "arch"):
                sc_res = scaffold.scaffold_asset(kind, f"welded_scaf_{kind}", td)
                sc_src = Path(sc_res["build_script"]).read_text(encoding="utf-8")

                gen_dir = Path(td) / f"welded_gen_{kind}"
                gen_res = generator.generate_parametric_scripts(
                    gen_dir,
                    slug=f"welded_gen_{kind}",
                    title=f"Welded Gen {kind.title()}",
                    kind=kind,
                    prompt="Art Deco welded commercial building",
                    length_m=14.0,
                    references=[],
                )
                gen_src = Path(gen_res["build_script"]).read_text(encoding="utf-8")

                for label, src in (("scaffold", sc_src), ("generator", gen_src)):
                    for required in (
                        "arch.Footprint2D.from_corners",
                        "arch.WallShellBuilder",
                        "ws.add_opening(",
                        'kind="door"',
                        'kind="window"',
                        "fp.extrude_slab(",
                        "doors.build_hinged_door_assembly",
                        "arch.add_window_assembly",
                        "arch.add_plinth",
                        "arch.build_parapet_coping",
                        "arch.finalize_hard_surface",
                    ):
                        self.assertIn(
                            required,
                            src,
                            msg=f"{label} ({kind}) missing welded architecture call {required!r}",
                        )
                    # Must not regress to legacy stacked shell boxes!
                    self.assertNotIn("add_box_bounds(bm_sh", src, msg=f"{label} ({kind}) regressed to stacked wall boxes")
                    self.assertNotIn("box_stacking", src, msg=f"{label} ({kind}) regressed to box_stacking")

    def test_universal_docs_codify_window_welding_wainscot_and_macro_gates(self) -> None:
        docs_to_check = [
            REPO_ROOT / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-3d-workflow" / "SKILL.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-architecture-environments" / "SKILL.md",
            REPO_ROOT / "docs" / "AI_AGENT_PLAYBOOK.md",
            REPO_ROOT / "docs" / "ARCHITECTURE.md",
            REPO_ROOT / "README.md",
        ]
        for doc_path in docs_to_check:
            txt = doc_path.read_text(encoding="utf-8")
            for needle in (
                "audit_window_openings",
                "add_window_assembly",
                "add_curtain_wall",
                "add_cross_wall",
                "build_welded",
                "weld_wall_solids",
                "add_interior_wainscot",
                "add_interior_baseboard",
                "MACRO: WINDOW-WALL JAMB SEAMS",
                "MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION",
            ):
                self.assertIn(needle, txt, msg=f"Missing {needle!r} in {doc_path.relative_to(REPO_ROOT)}")

        # Also confirm compose_sheet renders cleanly with the two new Section 4 macro tiles
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            tiles = {
                key: {
                    "path": str(_make_sample_png(d / f"t_{key}.png", (70, 90, 120), key)),
                    "label": key.upper(),
                    "projection": "PERSP",
                }
                for key in ("hero", "front", "side", "back", "top", "rear_34", "diag_wire", "diag_parts", "diag_normals", "diag_bottom")
            }
            arch_tiles = [
                {
                    "key": "elev_back",
                    "section": "elevations",
                    "label": "BACK (-Y) ELEVATION [MANDATORY]",
                    "path": str(_make_sample_png(d / "elev_back.png", (120, 80, 70), "BACK")),
                    "projection": "ORTHO",
                },
                {
                    "key": "macro_window_jamb",
                    "section": "macros",
                    "label": "MACRO: WINDOW-WALL JAMB SEAMS",
                    "path": str(_make_sample_png(d / "macro_win.png", (80, 110, 130), "WIN JAMB")),
                    "projection": "PERSP",
                },
                {
                    "key": "macro_parapet_t_junction",
                    "section": "macros",
                    "label": "MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION",
                    "path": str(_make_sample_png(d / "macro_parapet.png", (110, 95, 85), "PARAPET T")),
                    "projection": "PERSP",
                },
            ]
            man_p = d / "render_manifest.json"
            qa_p = d / "qa_report.json"
            man_p.write_text(json.dumps({"asset_name": "WallWinTest", "tiles": tiles, "arch_audit_tiles": arch_tiles}), encoding="utf-8")
            qa_p.write_text(json.dumps({"pass": True, "asset_name": "WallWinTest", "profile": "game", "detail_tier": "high", "renderer": "Cycles OPTIX", "total_tris": 42000, "object_count": 20, "size_m": [14.0, 10.0, 6.0], "ground_z": 0.0, "errors": [], "warnings": []}), encoding="utf-8")
            rc = subprocess.call(
                [
                    sys.executable,
                    str(REPO_ROOT / "engine" / "cad" / "compose_sheet.py"),
                    "--manifest", str(man_p),
                    "--qa-json", str(qa_p),
                    "--out-material", str(d / "mat.png"),
                    "--out-diagnostic", str(d / "diag.png"),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue((d / "contact_sheet_arch_audit.png").is_file())

    def test_universal_docs_codify_wave3_monolithic_frames_plenum_miters_and_site_gates(self) -> None:
        all_docs = [
            REPO_ROOT / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-3d-workflow" / "SKILL.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-architecture-environments" / "SKILL.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-pbr-bake-lods" / "SKILL.md",
            REPO_ROOT / "docs" / "AI_AGENT_PLAYBOOK.md",
            REPO_ROOT / "docs" / "ARCHITECTURE.md",
            REPO_ROOT / "README.md",
        ]
        for doc_path in all_docs:
            txt = doc_path.read_text(encoding="utf-8")
            for needle in (
                "audit_frame_integrity",
                "frame-audit",
                "audit_site_ground_continuity",
                "site-ground-audit",
                "vf_vent_backed",
                "plenum",
                "vf_monolithic_frame=True",
                "_emit_cell_grid_bmesh",
                "s=0",
                "build_watertight_pavement_regions",
            ):
                self.assertIn(needle, txt, msg=f"Missing Wave 3 contract {needle!r} in {doc_path.relative_to(REPO_ROOT)}")

        arch_docs = [p for p in all_docs if p.parent.name != "velum-pbr-bake-lods"]
        for doc_path in arch_docs:
            txt = doc_path.read_text(encoding="utf-8")
            for needle in (
                "add_site_pavement_slab",
                "margin=None",
                "_audit_cladding_casing_gaps",
                "_audit_plinth_corner_miters",
            ):
                self.assertIn(needle, txt, msg=f"Missing Wave 3 arch contract {needle!r} in {doc_path.relative_to(REPO_ROOT)}")

    def test_wave3_arch_and_qa_exports_via_ast(self) -> None:
        import ast

        arch_path = REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py"
        arch_tree = ast.parse(arch_path.read_text(encoding="utf-8"), filename=str(arch_path))

        top_funcs = {
            node.name: node
            for node in arch_tree.body
            if isinstance(node, ast.FunctionDef)
        }
        for fn_name in ("_emit_cell_grid_bmesh", "add_site_pavement_slab", "build_watertight_pavement_regions", "add_plinth"):
            self.assertIn(fn_name, top_funcs, msg=f"arch.py missing function {fn_name!r}")

        # Verify __all__ exports both watertight site pavement helpers cleanly
        all_exports: set[str] = set()
        for node in arch_tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                all_exports.add(elt.value)
        self.assertIn("add_site_pavement_slab", all_exports)
        self.assertIn("build_watertight_pavement_regions", all_exports)

        # Verify add_plinth exposes casing_overlap, embed_into_casing, and margin=None default
        plinth_fn = top_funcs["add_plinth"]
        arg_names = [a.arg for a in plinth_fn.args.args] + [a.arg for a in plinth_fn.args.kwonlyargs]
        for param in ("casing_overlap", "embed_into_casing", "margin"):
            self.assertIn(param, arg_names, msg=f"arch.add_plinth missing parameter {param!r}")

        # Verify integrity.py defines the Wave 3 audit gates & qa_check.py wires frame-audit + site-ground-audit
        from tests._source_helpers import parse_vflib_func_args

        integ_funcs = set(parse_vflib_func_args(REPO_ROOT, "integrity"))
        for fn_name in (
            "audit_frame_integrity",
            "audit_site_ground_continuity",
            "_audit_cladding_casing_gaps",
            "_audit_plinth_corner_miters",
        ):
            self.assertIn(fn_name, integ_funcs, msg=f"integrity.py missing function {fn_name!r}")

        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        self.assertIn("audit_frame_integrity", qa_src)
        self.assertIn("frame-audit", qa_src)
        self.assertIn("audit_site_ground_continuity", qa_src)
        self.assertIn("site-ground-audit", qa_src)

    def test_wave4_portal_skylight_t_junction_baffle_and_integrity_gates(self) -> None:
        import ast

        # 1. arch.py defines & exports portal frame, skylight, and T-junction welding APIs
        arch_path = REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py"
        arch_src = arch_path.read_text(encoding="utf-8")
        arch_tree = ast.parse(arch_src, filename=str(arch_path))

        top_funcs = {
            node.name: node
            for node in arch_tree.body
            if isinstance(node, ast.FunctionDef)
        }
        expected_arch_fns = (
            "add_portal_frame",
            "add_portal_frame_bmesh",
            "add_skylight",
            "add_skylight_bmesh",
            "weld_t_junctions_bmesh",
        )
        for fn_name in expected_arch_fns:
            self.assertIn(fn_name, top_funcs, msg=f"arch.py missing function {fn_name!r}")

        all_exports: set[str] = set()
        for node in arch_tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                all_exports.add(elt.value)
        for fn_name in expected_arch_fns:
            self.assertIn(fn_name, all_exports, msg=f"arch.py __all__ missing export {fn_name!r}")

        # Verify portal frame exposes sill_embed, interior_wall_inset & casing_overlap
        portal_fn = top_funcs["add_portal_frame_bmesh"]
        portal_params = [a.arg for a in portal_fn.args.args] + [a.arg for a in portal_fn.args.kwonlyargs]
        for param in ("sill_embed", "interior_wall_inset", "casing_overlap"):
            self.assertIn(param, portal_params, msg=f"add_portal_frame_bmesh missing parameter {param!r}")
        portal_src = ast.get_source_segment(arch_src, portal_fn) or ""
        self.assertIn("_emit_cell_grid_bmesh", portal_src)
        self.assertIn('opening.meta["casing_overlap"]', portal_src)

        # Verify skylight builds via _emit_cell_grid_bmesh and embeds glass
        sky_fn = top_funcs["add_skylight_bmesh"]
        sky_src = ast.get_source_segment(arch_src, sky_fn) or ""
        self.assertIn("_emit_cell_grid_bmesh", sky_src)
        self.assertIn("glass_embed", sky_src)

        # 2. add_wall_louver_vent 2-mat fallback assigns idx_baffle to 0 (mat_frame), NEVER idx_blades
        vent_fn = top_funcs["add_wall_louver_vent"]
        baffle_assigns: list[ast.expr] = []
        for sub in ast.walk(vent_fn):
            if isinstance(sub, ast.Assign):
                if any(isinstance(t, ast.Name) and t.id == "idx_baffle" for t in sub.targets):
                    baffle_assigns.append(sub.value)
        self.assertTrue(baffle_assigns, msg="add_wall_louver_vent missing idx_baffle assignments")
        has_zero_fallback = False
        has_list_zero_fallback = False
        for expr in baffle_assigns:
            # Must NEVER assign idx_blades to idx_baffle
            for inner in ast.walk(expr):
                if isinstance(inner, ast.Name):
                    self.assertNotEqual(
                        inner.id,
                        "idx_blades",
                        msg="add_wall_louver_vent must never fall back idx_baffle to idx_blades",
                    )
            if isinstance(expr, ast.Constant) and expr.value == 0:
                has_zero_fallback = True
            if (
                isinstance(expr, ast.IfExp)
                and isinstance(expr.orelse, ast.Constant)
                and expr.orelse.value == 0
            ):
                has_list_zero_fallback = True
        self.assertTrue(has_zero_fallback, msg="add_wall_louver_vent missing dict fallback idx_baffle = 0")
        self.assertTrue(has_list_zero_fallback, msg="add_wall_louver_vent missing list/tuple fallback ... else 0")

        # 3. scaffold.py and generator.py pass margin=None on arch.add_plinth (no margin=0.028)
        for rel in ("velum_forge/scaffold.py", "velum_forge/generator.py"):
            src_txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("margin=0.028", src_txt, msg=f"{rel} must not hardcode margin=0.028 on add_plinth")
            self.assertIn("arch.add_plinth(", src_txt, msg=f"{rel} missing arch.add_plinth call")
            self.assertIn("margin=None", src_txt, msg=f"{rel} must pass margin=None for automatic casing tuck")
        with tempfile.TemporaryDirectory() as td:
            sc_b = Path(scaffold.scaffold_asset("building", "plinth_scaf", td)["build_script"]).read_text(encoding="utf-8")
            gen_b = Path(
                generator.generate_parametric_scripts(
                    Path(td) / "plinth_gen",
                    slug="plinth_gen",
                    title="Plinth Gen",
                    kind="building",
                    prompt="Modern shop",
                    length_m=14.0,
                    references=[],
                )["build_script"]
            ).read_text(encoding="utf-8")
            for lbl, bsrc in (("scaffold", sc_b), ("generator", gen_b)):
                self.assertIn("margin=None", bsrc, msg=f"Generated {lbl} build script missing margin=None")
                self.assertNotIn("margin=0.028", bsrc, msg=f"Generated {lbl} build script regressed to margin=0.028")

        # 4. integrity.py checks portal_frame/skylight/non_manifold, sill support, and Pass 3 site tears
        from tests._source_helpers import get_vflib_func_source

        frame_src = get_vflib_func_source(REPO_ROOT, "integrity", "audit_frame_integrity")
        for needle in ("portal_frame", "skylight", "non-manifold", "len(e.link_faces) != 2"):
            self.assertIn(needle, frame_src, msg=f"audit_frame_integrity missing {needle!r}")

        win_src = get_vflib_func_source(REPO_ROOT, "integrity", "audit_window_openings")
        for needle in ("sill_support_bvh", "sill_casing", "sill ledge"):
            self.assertIn(needle, win_src, msg=f"audit_window_openings missing {needle!r}")

        site_src = get_vflib_func_source(REPO_ROOT, "integrity", "audit_site_ground_continuity")
        for needle in ("Pass 3", "pavement_nm_viols", "non-manifold site pavement tear"):
            self.assertIn(needle, site_src, msg=f"audit_site_ground_continuity missing {needle!r}")

        # 5. Documentation codifies Wave 4 monolithic portal/skylight/T-junction/non-manifold guarantees
        wave4_docs = [
            REPO_ROOT / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md",
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-architecture-environments" / "SKILL.md",
            REPO_ROOT / "docs" / "AI_AGENT_PLAYBOOK.md",
            REPO_ROOT / "docs" / "ARCHITECTURE.md",
            REPO_ROOT / "README.md",
        ]
        for doc_path in wave4_docs:
            dtxt = doc_path.read_text(encoding="utf-8")
            for needle in (
                "add_portal_frame",
                "add_skylight",
                "weld_t_junctions_bmesh",
                "idx_baffle=0",
                "portal_frame",
                "non_manifold_edges",
                "Pass 3",
            ):
                self.assertIn(needle, dtxt, msg=f"Missing Wave 4 doc contract {needle!r} in {doc_path.relative_to(REPO_ROOT)}")

    def test_project_americas_workspaces_units_and_4x_arch_scale_contracts(self) -> None:
        tpl_path = REPO_ROOT / "engine" / "blender" / "templates" / "americas_workspace.blend"
        self.assertTrue(tpl_path.is_file(), msg="Missing tracked americas_workspace.blend template")
        self.assertLess(tpl_path.stat().st_size, 1_000_000, msg="Workspace template should stay lightweight (< 1 MB)")

        core_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "core.py").read_text(encoding="utf-8")
        for sym in (
            "ARCH_SCALE = 4.0",
            "ARCH_STUDS_PER_METER = 4.0",
            "PROJECT_UNIT_SCALE = 0.1",
            'PROJECT_LENGTH_UNIT = "CENTIMETERS"',
            "def apply_project_units(",
            "def get_scene_scale(",
            "def reset_scene_with_project_layout(",
            "def scale_scene_uniform(",
            "def migrate_blend_to_project_layout(",
            "def import_glb_meters(",
        ):
            self.assertIn(sym, core_src, msg=f"vflib/core.py missing {sym!r}")

        cad_src = (REPO_ROOT / "engine" / "cad" / "cad_bridge.py").read_text(encoding="utf-8")
        self.assertIn("unit_settings.scale_length = 1.0", cad_src, msg="cad_bridge.import_cad_glb must neutralize scale_length=0.1")

        export_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "export.py").read_text(encoding="utf-8")
        self.assertIn("core.get_scene_scale", export_src, msg="export.py must respect vf_scene_scale")
        self.assertIn("target_studs_per_meter", export_src, msg="export_roblox must support target_studs_per_meter")

        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("get_scene_scale", qa_src, msg="qa_pipeline.py must normalize scaled .blend scenes before QA")
        self.assertIn("scale_scene_uniform(1.0 / raw_blend_scale", qa_src)

        with tempfile.TemporaryDirectory() as td:
            sc_b = Path(scaffold.scaffold_asset("building", "arch_scaf", td)["build_script"]).read_text(encoding="utf-8")
            sc_f = Path(scaffold.scaffold_asset("fish", "fish_scaf", td)["build_script"]).read_text(encoding="utf-8")
            gen_b = Path(
                generator.generate_parametric_scripts(
                    Path(td) / "arch_gen",
                    slug="arch_gen",
                    title="Arch Gen",
                    kind="building",
                    prompt="Modern shop",
                    length_m=14.0,
                    references=[],
                )["build_script"]
            ).read_text(encoding="utf-8")
            gen_f = Path(
                generator.generate_parametric_scripts(
                    Path(td) / "fish_gen",
                    slug="fish_gen",
                    title="Fish Gen",
                    kind="fish",
                    prompt="Reef snapper",
                    length_m=0.8,
                    references=[],
                )["build_script"]
            ).read_text(encoding="utf-8")

            for lbl, src_txt in (("scaffold_arch", sc_b), ("scaffold_fish", sc_f), ("gen_arch", gen_b), ("gen_fish", gen_f)):
                self.assertIn("core.reset_scene_with_project_layout()", src_txt, msg=f"{lbl} must initialize with Project Americas layout")
            for lbl, src_txt in (("scaffold_arch", sc_b), ("gen_arch", gen_b)):
                self.assertIn("core.scale_scene_uniform(core.ARCH_SCALE)", src_txt, msg=f"{lbl} must apply 4x scale before .blend save")
            for lbl, src_txt in (("scaffold_fish", sc_f), ("gen_fish", gen_f)):
                self.assertNotIn("scale_scene_uniform(core.ARCH_SCALE)", src_txt, msg=f"{lbl} must NOT apply 4x architecture scaling")

    def test_universal_detail_tier_segment_and_bevel_enforcement(self) -> None:
        """Verify active Detail Tier context, tier-bounded vflib defaults, zero upward seg clamps, and max_ring_segs QA gate."""
        detail_py = REPO_ROOT / "engine" / "blender" / "vflib" / "detail.py"
        spec_mod = importlib.util.spec_from_file_location("_vf_detail_tier_ctx_test", str(detail_py))
        assert spec_mod is not None and spec_mod.loader is not None
        vf_detail = importlib.util.module_from_spec(spec_mod)
        spec_mod.loader.exec_module(vf_detail)

        expected = {
            "low": (8, 6, 6, 1),
            "standard": (16, 12, 8, 2),
            "high": (24, 16, 12, 3),
            "ultra": (32, 24, 16, 4),
        }
        try:
            for tname, (h_exp, t_exp, m_exp, b_exp) in expected.items():
                spec = vf_detail.set_active_tier(tname)
                self.assertEqual(vf_detail.get_active_tier().name, tname)
                self.assertEqual(spec.resolve_segs("hero"), h_exp)
                self.assertEqual(spec.resolve_segs("tube"), t_exp)
                self.assertEqual(spec.resolve_segs("minor"), m_exp)
                self.assertEqual(spec.resolve_segs("bevel"), b_exp)
                self.assertLessEqual(spec.resolve_segs("tube"), spec.resolve_segs("hero"))
                self.assertLessEqual(spec.resolve_segs("minor"), spec.resolve_segs("tube"))
        finally:
            vf_detail.reset_active_tier()

        # vflib/quadflow.py primitives must default to None (active tier) rather than hardcoded 24/32/36,
        # add_parisian_bistro_chair must NOT inflate s_major by 1.25x, and add_revolved_ring must honor bevel_segments.
        from tests._source_helpers import read_vflib_source

        qf_src = read_vflib_source(REPO_ROOT, "quadflow")
        for sym in (
            "def add_box(bm, center, size, mat_idx=0, rot_euler=None, *, bevel=0.0, bevel_segments=None):",
            "def add_cylinder(bm, p0, p1, r0, r1=None, segs=None,",
            "def add_torus_ring(bm, center, major_r, minor_r, major_segs=None, minor_segs=None,",
            "def add_revolved_profile(bm, profile_rz, segs=None,",
            "def add_quad_sphere(bm, center, radius=0.5, segs=None, rings=None,",
            "bevel_segments=None,",
            "s_major = s_hero",
        ):
            self.assertIn(sym, qf_src, msg=f"vflib/quadflow.py missing tier-bound default {sym!r}")
        self.assertNotIn("s_hero * 1.25", qf_src, msg="add_parisian_bistro_chair must not inflate hero_segs by 1.25x")

        # integrity.py & qa_check.py enforce closed-360-deg circular loop upper bound `max_ring_segs`
        integ_src = read_vflib_source(REPO_ROOT, "integrity")
        self.assertIn("max_ring_segs", integ_src)
        self.assertIn("over-segmented closed circular loop", integ_src)
        qa_chk_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        self.assertIn('"max_ring_segs"', qa_chk_src)

        # Auto Bay builders must NEVER hardcode upward segment clamps (max(24/28/32/36, ...)) or bsegs = 6
        for rel in (
            "examples/auto_bay_customs_miami/build_shop_and_showroom.py",
            "examples/auto_bay_customs_miami/build_street_and_nature.py",
            "examples/auto_bay_customs_miami/build_architecture.py",
        ):
            bsrc = (REPO_ROOT / rel).read_text(encoding="utf-8")
            for forbidden in ("max(24,", "max(28,", "max(32,", "max(36,", "bsegs = 6 if"):
                self.assertNotIn(forbidden, bsrc, msg=f"{rel} must not contain upward clamp {forbidden!r}")

        # scaffold.py & generator.py templates bind active tier via detail.set_active_tier(DETAIL_TIER)
        with tempfile.TemporaryDirectory() as td:
            sc_b = Path(scaffold.scaffold_asset("building", "tier_scaf", td, detail_tier="standard")["build_script"]).read_text(encoding="utf-8")
            gen_b = Path(
                generator.generate_parametric_scripts(
                    Path(td) / "tier_gen",
                    slug="tier_gen",
                    title="Tier Gen",
                    kind="building",
                    prompt="Modern shop",
                    length_m=14.0,
                    references=[],
                    detail_tier="standard",
                )["build_script"]
            ).read_text(encoding="utf-8")
            for lbl, bsrc in (("scaffold", sc_b), ("generator", gen_b)):
                self.assertIn("detail.set_active_tier(DETAIL_TIER)", bsrc, msg=f"{lbl} must set active tier")
                self.assertNotIn("segs=24", bsrc, msg=f"{lbl} must not hardcode segs=24")

    def test_wave5_universal_prop_craft_shader_window_and_review_gates(self) -> None:
        """Verify universal vflib.props sculpted/textured prop library, wall-aligned tile helpers,
        universal QA detectors (prop-craft, shader-mapping, window-obstruction), and strict
        10/10 review subscore parity + archived snapshot discovery."""
        import ast

        # 1. Pure-Python PIL atlas generator in vflib/props.py works outside Blender & emits 2048x2048 PNG
        props_py = REPO_ROOT / "engine" / "blender" / "vflib" / "props.py"
        spec_p = importlib.util.spec_from_file_location("_vf_props_wave5_test", str(props_py))
        assert spec_p is not None and spec_p.loader is not None
        vf_props = importlib.util.module_from_spec(spec_p)
        spec_p.loader.exec_module(vf_props)
        with tempfile.TemporaryDirectory() as td:
            atlas_p = Path(td) / "atlas.png"
            vf_props.generate_product_label_atlas(str(atlas_p), size=512)
            self.assertTrue(atlas_p.is_file())
            with Image.open(atlas_p) as im:
                self.assertEqual(im.size, (512, 512))
            u0, v0, u1, v1 = vf_props.label_uv_rect(0)
            self.assertTrue(0.0 <= u0 < u1 <= 0.25 and 0.75 <= v0 < v1 <= 1.0)

        # 2. Verify sculpted prop builders & wall-aligned tile helpers exist in AST
        props_tree = ast.parse(props_py.read_text(encoding="utf-8"), filename=str(props_py))
        props_fns = {n.name for n in props_tree.body if isinstance(n, ast.FunctionDef)}
        for fn in (
            "generate_product_label_atlas",
            "make_product_label_material",
            "add_sculpted_box_package",
            "add_sculpted_beverage_bottle",
            "add_sculpted_tin_can",
            "add_sculpted_handled_jug",
            "add_sculpted_gable_carton",
            "add_sculpted_standup_pouch",
            "add_sculpted_multipack_carrier",
            "add_sculpted_fruit",
            "add_sculpted_bakery_item",
        ):
            self.assertIn(fn, props_fns, msg=f"vflib/props.py missing {fn!r}")

        mats_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "mats.py").read_text(encoding="utf-8")
        self.assertIn("def make_wall_aligned_coords(", mats_src)
        self.assertIn("def wall_subway_tile(", mats_src)

        # 3. Verify universal QA audits wired into integrity.py and qa_check.py
        from tests._source_helpers import read_vflib_source

        integ_src = read_vflib_source(REPO_ROOT, "integrity")
        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        for fn in ("audit_shader_mappings", "audit_interior_window_obstructions", "audit_prop_and_texture_quality"):
            self.assertIn(f"def {fn}(", integ_src)
            self.assertIn(f"vf_integrity.{fn}(", qa_src)

        # 4. Strict 10/10 review gate caps score if ANY prop_craft / texture_fidelity subscore < 10.0,
        #    AND discovers already-archived iter_XX snapshots even when snapshot_renders=False!
        self.assertIn("prop_craft", review.DEFAULT_RUBRIC_WEIGHTS)
        self.assertIn("texture_fidelity", review.DEFAULT_RUBRIC_WEIGHTS)
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "wave5_store"
            _make_sample_png(ad / "references" / "ref_01_hero.png", (44, 82, 74), "Wave5 Ref")
            (ad / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "wave5_store",
                        "kind": "prop",
                        "references": [{"path": str(ad / "references" / "ref_01_hero.png"), "view": "hero", "projection": "perspective"}],
                    }
                ),
                encoding="utf-8",
            )
            iter1_dir = ad / "reviews" / "iter_01"
            _make_sample_png(iter1_dir / "qa_contact_material.png", (44, 82, 74), "Iter 1 Archived")
            _make_sample_png(ad / "renders" / "ref_comparison.png", (44, 82, 74), "Ref Comparison")
            (iter1_dir / "qa_report.json").write_text(
                json.dumps(
                    {
                        "pass": True,
                        "total_tris": 42000,
                        "errors": [],
                        "warnings": [],
                        "ref_comparison_4panel": True,
                        "reference_audit": {"silhouette_iou": 0.96, "slice_10_width_err_pct": 2.0, "plumb_line_overhang_err_pct": 1.0},
                    }
                ),
                encoding="utf-8",
            )
            # Claiming 10.0 while prop_craft=7.5 MUST be capped at 9.5 & stay ITERATE!
            it1 = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 7.5, "texture_fidelity": 8.0, "silhouette": 10.0},
                summary="Good shell, but shelf products are still basic shapes.",
                snapshot_renders=False,
                iteration=1,
            )
            self.assertEqual(it1["honest_rating"], 9.5)
            self.assertEqual(it1["verdict"], "ITERATE")
            self.assertIn("prop_craft", it1["cap_reason"])
            # Archived render in iter_01 must be discovered automatically even with snapshot_renders=False!
            self.assertIsNotNone(it1["primary_image"])
            self.assertTrue(Path(it1["primary_image"]).is_file())

            # Once ALL rubric subscores including prop_craft & texture_fidelity reach 10.0 -> APPROVED!
            (ad / "renders" / "qa_report.json").write_text(
                (iter1_dir / "qa_report.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            it2 = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0, "silhouette": 10.0},
                summary="All sculpted textured props and architecture verified 10/10.",
                snapshot_renders=False,
                iteration=2,
            )
            self.assertEqual(it2["honest_rating"], 10.0)
            self.assertEqual(it2["verdict"], "APPROVED")

    def test_wave6_sculptural_props_normals_plumbing_uv_macros_and_strict_review(self) -> None:
        """Verify Wave 6 universal upgrades: AAA vflib.props atlases & builders, quadflow outward-winding
        index_update fix, cad_bridge cylinder-strip guard, vflib.bake mixed-atlas zero-UV packer,
        new HARD QA detectors (normals/UVs, plumbing, buried produce, clipped handles), Section 5
        prop_macros in contact_sheet_arch_audit.png, and strict anti-grade-inflation review caps."""
        import ast
        import subprocess

        # 1. Pure-Python PIL atlas generators in vflib/props.py (product + deli + carton + scale dial)
        props_py = REPO_ROOT / "engine" / "blender" / "vflib" / "props.py"
        spec_p = importlib.util.spec_from_file_location("_vf_props_wave6_test", str(props_py))
        assert spec_p is not None and spec_p.loader is not None
        vf_props = importlib.util.module_from_spec(spec_p)
        spec_p.loader.exec_module(vf_props)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            p_prod = td_p / "prod.png"
            p_deli = td_p / "deli.png"
            p_ship = td_p / "ship.png"
            p_dial = td_p / "dial.png"
            vf_props.generate_product_label_atlas(str(p_prod), size=512)
            vf_props.generate_deli_packaging_atlas(str(p_deli), size=512)
            vf_props.generate_shipping_carton_atlas(str(p_ship), size=512)
            vf_props.generate_produce_scale_dial(str(p_dial), size=512)
            for p_img in (p_prod, p_deli, p_ship, p_dial):
                self.assertTrue(p_img.is_file(), msg=f"Missing generated atlas {p_img}")
                with Image.open(p_img) as im:
                    self.assertEqual(im.size, (512, 512))

        # 2. Verify new Wave 6 functions exist in AST across props.py, quadflow.py, cad_bridge.py, bake.py, integrity.py, qa_check.py
        props_tree = ast.parse(props_py.read_text(encoding="utf-8"), filename=str(props_py))
        props_fns = {n.name for n in props_tree.body if isinstance(n, ast.FunctionDef)}
        for fn in (
            "draw_fitted_text",
            "generate_deli_packaging_atlas",
            "generate_shipping_carton_atlas",
            "generate_produce_scale_dial",
            "add_slatted_produce_crate",
            "add_sculpted_ceramic_mug",
            "add_shipping_carton",
        ):
            self.assertIn(fn, props_fns, msg=f"vflib/props.py missing Wave 6 function {fn!r}")

        from tests._source_helpers import read_vflib_source

        qf_src = read_vflib_source(REPO_ROOT, "quadflow")
        self.assertIn("bm.faces.index_update()", qf_src)

        cad_src = (REPO_ROOT / "engine" / "cad" / "cad_bridge.py").read_text(encoding="utf-8")
        self.assertIn("patch_is_planar", cad_src)

        bake_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "bake.py").read_text(encoding="utf-8")
        self.assertIn("def prepare_mixed_graphic_atlas_uvs(", bake_src)

        integ_src = read_vflib_source(REPO_ROOT, "integrity")
        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        for fn in ("audit_per_island_normals_and_uvs", "audit_plumbing_and_fixtures"):
            self.assertIn(f"def {fn}(", integ_src)
            self.assertIn(f"vf_integrity.{fn}(", qa_src)
        self.assertIn("buried", integ_src.lower())
        self.assertIn("protrusion", integ_src.lower())

        # 3. Verify Section 5 (HERO PROP & PRODUCT CLOSE-UP MACROS) composes into contact_sheet_arch_audit.png
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            tiles = {
                key: {
                    "path": str(_make_sample_png(d / f"t_{key}.png", (70, 90, 120), key)),
                    "label": key.upper(),
                    "projection": "PERSP",
                }
                for key in ("hero", "front", "side", "back", "top", "rear_34", "diag_wire", "diag_parts", "diag_normals", "diag_bottom")
            }
            arch_tiles = [
                {
                    "key": "elev_front",
                    "section": "elevations",
                    "label": "FRONT (+Y) ELEVATION",
                    "path": str(_make_sample_png(d / "e_f.png", (70, 95, 110), "FRONT")),
                    "projection": "ORTHO",
                },
                {
                    "key": "elev_back",
                    "section": "elevations",
                    "label": "BACK (-Y) ELEVATION [MANDATORY]",
                    "path": str(_make_sample_png(d / "e_b.png", (120, 80, 70), "BACK")),
                    "projection": "ORTHO",
                },
                {
                    "key": "prop_macro_1",
                    "section": "prop_macros",
                    "label": "PROP MACRO: DAIRY JUGS & HANDLE",
                    "path": str(_make_sample_png(d / "pm1.png", (95, 115, 85), "JUG MACRO")),
                    "projection": "PERSP",
                },
                {
                    "key": "prop_macro_2",
                    "section": "prop_macros",
                    "label": "PROP MACRO: PRODUCE CRATES & SCALE",
                    "path": str(_make_sample_png(d / "pm2.png", (110, 90, 105), "PRODUCE MACRO")),
                    "projection": "PERSP",
                },
            ]
            man_p = d / "render_manifest.json"
            rep_p = d / "qa_report.json"
            man_p.write_text(json.dumps({"asset_name": "Wave6Test", "tiles": tiles, "arch_audit_tiles": arch_tiles}), encoding="utf-8")
            rep_p.write_text(
                json.dumps(
                    {
                        "pass": True,
                        "asset_name": "Wave6Test",
                        "profile": "game",
                        "detail_tier": "standard",
                        "renderer": "Cycles OPTIX",
                        "total_tris": 68000,
                        "object_count": 24,
                        "size_m": [16.0, 12.0, 6.0],
                        "ground_z": 0.0,
                        "errors": [],
                        "warnings": [],
                    }
                ),
                encoding="utf-8",
            )

            compose_py = REPO_ROOT / "engine" / "cad" / "compose_sheet.py"
            res = subprocess.run(
                [
                    sys.executable,
                    str(compose_py),
                    "--manifest", str(man_p),
                    "--qa-json", str(rep_p),
                    "--out-material", str(d / "contact_sheet_material.png"),
                    "--out-diagnostic", str(d / "contact_sheet_diagnostic.png"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            rep_after = json.loads(rep_p.read_text(encoding="utf-8"))
            self.assertEqual(rep_after.get("prop_macro_count"), 2)
            self.assertTrue(Path(rep_after["arch_audit_sheet"]).is_file())

        # 4. Anti-grade-inflation strict review caps:
        #    (a) >= 3 severe prop/UV/normal/fixture QA errors MUST cap <= 3.5 / 10!
        #    (b) building/arch asset claiming 10.0 without macro audit proof MUST cap <= 8.5 / 10!
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "wave6_bldg"
            ad.mkdir(parents=True, exist_ok=True)
            _make_sample_png(ad / "references" / "ref_01_facade.png", (60, 80, 90), "Wave6 Facade Ref")
            (ad / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "wave6_bldg",
                        "kind": "building",
                        "references": [{"path": str(ad / "references" / "ref_01_facade.png"), "view": "street_view", "projection": "perspective"}],
                    }
                ),
                encoding="utf-8",
            )
            qa_dir = ad / "renders"
            qa_dir.mkdir(parents=True, exist_ok=True)
            _make_sample_png(qa_dir / "ref_comparison.png", (60, 80, 90), "Ref Comparison")
            _bldg_ref_audit = {"segmentation_mode": "outdoor_perspective", "brief_ratio_err_pct": 1.5}
            (qa_dir / "qa_report.json").write_text(
                json.dumps(
                    {
                        "pass": False,
                        "total_tris": 120000,
                        "errors": [
                            "prop-craft-audit: Jug handle clipped inside body",
                            "island-normal-uv-audit: Inverted normal island (-0.002 m^3)",
                            "plumbing-fixture-audit: Faucet without sink basin",
                        ],
                        "warnings": [],
                        "ref_comparison_4panel": True,
                        "reference_audit": _bldg_ref_audit,
                    }
                ),
                encoding="utf-8",
            )
            r_bad = review.record_iteration_review(
                ad,
                honest_rating=9.2,
                rubric_scores={"prop_craft": 9.0, "texture_fidelity": 9.0},
                summary="Inflated test rating",
                snapshot_renders=False,
                iteration=1,
            )
            self.assertLessEqual(r_bad["honest_rating"], 3.5)
            self.assertEqual(r_bad["verdict"], "ITERATE")

            # Clean QA pass, but missing macro/audit sheet for a building -> capped <= 8.5!
            (qa_dir / "qa_report.json").write_text(
                json.dumps({"pass": True, "total_tris": 120000, "errors": [], "warnings": [], "ref_comparison_4panel": True, "reference_audit": _bldg_ref_audit}),
                encoding="utf-8",
            )
            r_no_macro = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0, "silhouette": 10.0},
                summary="Clean QA but no close-up macro proof",
                snapshot_renders=False,
                iteration=2,
            )
            self.assertLessEqual(r_no_macro["honest_rating"], 8.5)
            self.assertEqual(r_no_macro["verdict"], "ITERATE")

            # Add contact_sheet_arch_audit.png + contact_sheet_seam_macros.png + prop_macro_count >= 1 -> genuine 10.0 APPROVED!
            _make_sample_png(qa_dir / "contact_sheet_arch_audit.png", (60, 80, 90), "Audit + Prop Macros")
            _make_sample_png(qa_dir / "contact_sheet_seam_macros.png", (60, 80, 90), "Seam Macros")
            (qa_dir / "qa_report.json").write_text(
                json.dumps(
                    {
                        "pass": True,
                        "total_tris": 120000,
                        "errors": [],
                        "warnings": [],
                        "ref_comparison_4panel": True,
                        "reference_audit": _bldg_ref_audit,
                        "arch_audit_sheet": str(qa_dir / "contact_sheet_arch_audit.png"),
                        "seam_macros_sheet": str(qa_dir / "contact_sheet_seam_macros.png"),
                        "prop_macro_count": 4,
                    }
                ),
                encoding="utf-8",
            )
            r_ok = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0, "silhouette": 10.0},
                summary="Verified 10/10 with Section 5 prop macros.",
                snapshot_renders=False,
                iteration=3,
            )
            self.assertEqual(r_ok["honest_rating"], 10.0)
            self.assertEqual(r_ok["verdict"], "APPROVED")

        # 5. Verify universal docs codify Wave 6 rules
        for rel in (
            "AGENTS.md",
            "plugins/velum-forge/rules/AGENTS.md",
            "plugins/velum-forge/skills/velum-3d-workflow/SKILL.md",
            "plugins/velum-forge/skills/velum-architecture-environments/SKILL.md",
        ):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("audit_per_island_normals_and_uvs", txt, msg=f"{rel} missing island-normal-uv-audit")
            self.assertIn("audit_plumbing_and_fixtures", txt, msg=f"{rel} missing plumbing-fixture-audit")
            self.assertIn("prop_macro_count", txt, msg=f"{rel} missing Section 5 prop_macro_count")

    def test_separate_window_glass_and_roblox_bay_door_animation_contracts(self) -> None:
        import ast

        # 1. vflib/arch.py: separate_glass=True default on add_window_assembly, add_curtain_wall, add_skylight
        #    + public split_glass_from_object helper exported in __all__
        arch_path = REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py"
        arch_src = arch_path.read_text(encoding="utf-8")
        arch_tree = ast.parse(arch_src, filename=str(arch_path))
        top_funcs = {n.name: n for n in arch_tree.body if isinstance(n, ast.FunctionDef)}
        self.assertIn("split_glass_from_object", top_funcs)
        for fn_name in ("add_window_assembly", "add_curtain_wall", "add_skylight"):
            fn = top_funcs[fn_name]
            kw_map = {
                a.arg: d
                for a, d in zip(fn.args.kwonlyargs, fn.args.kw_defaults)
                if d is not None
            }
            self.assertIn("separate_glass", kw_map, msg=f"arch.{fn_name} missing separate_glass kwarg")
            self.assertIsInstance(kw_map["separate_glass"], ast.Constant)
            self.assertIs(kw_map["separate_glass"].value, True, msg=f"arch.{fn_name} separate_glass must default True")
        self.assertIn('"split_glass_from_object"', arch_src)
        self.assertIn('glass_ob["sc_role"] = "glass"', arch_src)
        self.assertIn('glass_ob["vf_window_role"] = str(window_role)', arch_src)

        # 2. vflib/doors.py: build_hinged_door_assembly separates glazed leaf glass & returns glass_leaves
        doors_path = REPO_ROOT / "engine" / "blender" / "vflib" / "doors.py"
        doors_src = doors_path.read_text(encoding="utf-8")
        doors_tree = ast.parse(doors_src, filename=str(doors_path))
        door_funcs = {n.name: n for n in doors_tree.body if isinstance(n, ast.FunctionDef)}
        hinged_fn = door_funcs["build_hinged_door_assembly"]
        h_kw = {a.arg: d for a, d in zip(hinged_fn.args.kwonlyargs, hinged_fn.args.kw_defaults) if d is not None}
        self.assertIn("separate_glass", h_kw)
        self.assertIs(h_kw["separate_glass"].value, True)
        self.assertIn('"glass_leaves": glass_leaf_obs', doors_src)
        self.assertIn('lg_ob["vf_parent_door_leaf"] = leaf_name', doors_src)

        # 3. vflib/integrity.py: handles separate window glass, leaf_glass, and fixture_glass cleanly
        from tests._source_helpers import read_vflib_source

        integ_src = read_vflib_source(REPO_ROOT, "integrity")
        for needle in ("leaf_glass", "vf_door_leaf_glass", "fixture_glass", "vf_parent_window"):
            self.assertIn(needle, integ_src, msg=f"integrity.py missing separate-glass handling for {needle!r}")

        # 4. vflib/export.py: unit-scale baked armature + unmuted NLA FBX export + glass auto-split + weld_to
        exp_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "export.py").read_text(encoding="utf-8")
        for needle in (
            "split_glass=True",
            "_split_export_glass_mesh",
            "L_vert_studs",
            "track_right_roblox",
            "dup_tr.mute = False",
            "sc_cur.unit_settings.scale_length = 1.0",
            "core._scale_armature_object(arm_dup, eff_spm",
            "core._scale_action_fcurves([act_copy], eff_spm)",
            "weld_to=spec.get(\"weld_to\")",
            "_restore_renamed_sources()",
        ):
            self.assertIn(needle, exp_src, msg=f"export.py missing {needle!r}")

        # 5. studio_setup.luau: weld_to + complete Roblox Studio BayDoorController, KeyframeSequences & ProximityPrompt
        luau_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "templates" / "studio_setup.luau").read_text(
            encoding="utf-8"
        )
        for needle in (
            "info.weld_to",
            "BAY_DOOR_CONTROLLER_SRC",
            "BayDoorController",
            "KeyframeSequence",
            "AnimationController",
            "ProximityPrompt",
            "TrackFrameRelPrimary",
            "b.Transform = restRel:Inverse() * deltaTrack * restRel",
            "LVertStuds",
            "TargetOpenFraction",
        ):
            self.assertIn(needle, luau_src, msg=f"studio_setup.luau missing {needle!r}")
        # Ensure clean UTF-8 LF without 4-byte emojis
        self.assertFalse(any(ord(ch) > 0xFFFF for ch in luau_src), msg="studio_setup.luau must not contain 4-byte emojis")

    def test_universal_glass_separation_single_mat_and_texel_density_contracts(self) -> None:
        from tests._source_helpers import read_vflib_source

        arch_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py").read_text(encoding="utf-8")
        bake_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "bake.py").read_text(encoding="utf-8")
        integ_src = read_vflib_source(REPO_ROOT, "integrity")
        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        gen_src = (REPO_ROOT / "velum_forge" / "generator.py").read_text(encoding="utf-8")
        scaf_src = (REPO_ROOT / "velum_forge" / "scaffold.py").read_text(encoding="utf-8")

        self.assertIn("def collect_glass_objects(", arch_src)
        self.assertIn('"collect_glass_objects"', arch_src)
        self.assertIn("def is_glass_object(", bake_src)
        self.assertIn("exclude_glass=True", bake_src)
        self.assertIn("def rebalance_atlas_groups_by_texel_density(", bake_src)
        self.assertIn("def audit_atlas_texel_density(", integ_src)
        self.assertIn("unused extra slots", integ_src)
        self.assertIn("audit_atlas_texel_density", qa_src)

        for label, src in (("generator.py", gen_src), ("scaffold.py", scaf_src)):
            self.assertIn("collect_glass_objects(", src, msg=f"{label} must collect separate *_Glass objects into meshes")
            self.assertIn('asset_set="facade_openings"', src, msg=f"{label} must isolate openings into facade_openings set")
            self.assertIn("only_materials=vf_bake.is_preserved_label_material", src, msg=f"{label} pre-bake must split only preserved label atlases")
            self.assertIn("split_objects_by_material(meshes)", src, msg=f"{label} post-bake must enforce single-material outputs")
            self.assertIn("rebalance_atlas_groups_by_texel_density(", src, msg=f"{label} must rebalance overcrowded bake atlases")

        abc_dir = REPO_ROOT / "examples" / "auto_bay_customs_miami"
        abc_arch = (abc_dir / "build_architecture.py").read_text(encoding="utf-8")
        abc_build = (abc_dir / "build_auto_bay_customs_miami.py").read_text(encoding="utf-8")
        abc_bake = (abc_dir / "bake_lod_variants.py").read_text(encoding="utf-8")
        self.assertIn("Mesh_AutoBay_Skylight_Glass", abc_arch)
        self.assertIn("vf_glass_object", abc_arch)
        self.assertIn("glass_leaves", abc_arch)
        self.assertIn('asset_set="hero_openings"', abc_arch)
        self.assertIn('asset_set="hero_trim"', abc_arch)
        self.assertIn('asset_set="int_openings"', abc_arch)
        self.assertIn("only_materials=bake.is_preserved_label_material", abc_build)
        self.assertIn("rebalance_atlas_groups_by_texel_density", abc_bake)
        self.assertIn("split_objects_by_material(meshes)", abc_bake)


if __name__ == "__main__":
    import urllib.parse

    unittest.main(verbosity=2)
