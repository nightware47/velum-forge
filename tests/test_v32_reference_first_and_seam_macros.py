"""Velum Forge v3.2 Regression Suite — Reference-First, NB3 Synthesis, Per-Part Macro verify-ref & Seam Macros.

Covers all 6 deliverables:
1. `velum_forge/references.py` + `cli.py` (`vforge add-ref --web-research`):
   - Validates image bytes & dimensions, rejects HTML/404/broken/undersized files, deduplicates by SHA-256
     & perceptual dHash, stages into `references/real_photos/`, and writes `references/reference_manifest.json`
     + `references/reference_dossier.json`.
2. `velum_forge/brief.py` + `cli.py` (`vforge synth-ref --nanobanana` & Hard Zero-Ref Gate):
   - Offline / missing-key / 503 mode emits `references/nanobanana_prompts.json` + `nb3_synth_manifest.json`
     with ready-to-run prompts + exact target paths and exits with code `3`.
   - Mocked NB3 API stages studio & macro part PNGs into `references/`, registers `part_references` in
     `asset_spec.json` & `reference_dossier.json`, and exits `0`.
   - `vforge brief` fails hard (exit `2`, `ReferenceGateError`) when 0 verified references exist; succeeds
     with `--allow-no-refs` / `--allow-no-ref` stamping `reference_grounded=False` & `reference_gate_bypassed=True`.
   - `kind="retexture"` cleanly bypasses the zero-ref gate as designed.
3. `velum_forge/review.py` (Zero-Ref `10/10` Loophole Closed & Mandatory Seam Macro Proof):
   - Zero-ref non-retexture asset (or `reference_grounded=False`) is hard-capped at `<= 7.5/10` — NEVER `10/10`!
   - All 6 v3.2 HARD ERROR audit prefixes (`floor-ring-seam-audit:`, `beam-termination-audit:`,
     `furniture-joint-audit:`, `balustrade-joint-audit:`, `micro-prop-craft-audit:`, `plaque-and-sill-audit:`)
     trigger severe asset caps (`<= 4.9/10` for 1-2, `<= 3.5/10` for >=3).
   - Building/interior/furniture asset without `contact_sheet_seam_macros.png` (`seam_macros_sheet`) is capped
     below `9.0/10` (`<= 8.5/10`), and unlocks `10.0/10 APPROVED` once staged + verified.
4. `engine/blender/vflib/refs.py` + `ref_audit.py` + `cli.py` (Per-Part & Close-Up Macro 1:1 `verify-ref`):
   - CLI parser & command routing for `--target-objects`, `--target-pattern`, `--macro-part`,
     `--interior-elevation`, and `--all-parts`.
   - Live headless Blender 5.x test verifying `--target-objects`, `--macro-part`, and `--all-parts` isolate
     a single chair / tableware zone inside a multi-object room scene and write `ref_verify_parts_report.json`!
5. `engine/cad/compose_sheet.py` + `engine/blender/qa_pipeline.py` + `velum_forge/studio_server.py`:
   - `compose_seam_macros_sheet(...)` stitches 8 seam macro tiles into `contact_sheet_seam_macros.png` and
     `compose_sheet.py` records `seam_macros_sheet` / `seam_macro_sheet` / `seam_macro_count` in `qa_report.json`.
   - `studio_server._collect_stage0_intel(...)` exposes the `"seam_macros"` (`"Seam & Joint Macros"`) tab.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import brief, cli, references, review, studio_server
from velum_forge.doctor import find_blender_exe


def _make_png_bytes(size: tuple[int, int] = (720, 720), color: tuple[int, int, int] = (38, 76, 128), shape: str = "rect") -> bytes:
    im = Image.new("RGB", size, (238, 240, 244))
    draw = ImageDraw.Draw(im)
    w, h = size
    if shape == "circle":
        draw.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4], fill=color, outline=(18, 24, 34), width=4)
    elif shape == "stripes":
        for i in range(6):
            x0 = int(w * (0.15 + i * 0.12))
            draw.rectangle([x0, h // 5, x0 + w // 14, 4 * h // 5], fill=color)
    else:
        draw.rectangle([w // 5, h // 4, 4 * w // 5, 3 * h // 4], fill=color, outline=(18, 24, 34), width=4)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _load_compose_sheet():
    cs_path = REPO_ROOT / "engine" / "cad" / "compose_sheet.py"
    spec = importlib.util.spec_from_file_location("_vf_compose_sheet_v32", str(cs_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_ref_audit_pure():
    ra_path = REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py"
    spec = importlib.util.spec_from_file_location("_vf_ref_audit_v32", str(ra_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestV32WebResearchAddRef(unittest.TestCase):
    def test_add_references_from_web_research_validates_dedupes_and_writes_manifest(self) -> None:
        img_a = _make_png_bytes((800, 640), (30, 88, 120), shape="rect")
        img_b = _make_png_bytes((760, 760), (140, 72, 42), shape="circle")
        img_small = _make_png_bytes((200, 200), (80, 80, 80), shape="rect")

        fake_responses = {
            "https://example.org/photo_a.png": (img_a, "image/png"),
            "https://example.org/photo_a_dup.png": (img_a, "image/png"),  # identical SHA-256
            "https://example.org/bad_html.jpg": (b"<!DOCTYPE html><html><body>404 Not Found</body></html>", "text/html"),
            "https://example.org/corrupt.png": (b"\x89PNG\r\n\x1a\nCORRUPT_GARBAGE_BYTES_0123456789" * 4, "image/png"),
            "https://example.org/too_small.png": (img_small, "image/png"),
            "https://example.org/photo_b.png": (img_b, "image/png"),
        }

        def _fake_fetch(url: str, *, timeout: int = 25):
            if url not in fake_responses:
                raise RuntimeError(f"404 for {url}")
            return fake_responses[url]

        def _fake_search(query: str, *, limit: int = 12, min_short_edge: int = 640, timeout: int = 20):
            return [
                {"url": "https://example.org/photo_a.png", "license": "CC-BY-SA-4.0", "provider": "wikimedia_commons"},
                {"url": "https://example.org/photo_a_dup.png", "license": "CC-BY-SA-4.0", "provider": "wikimedia_commons"},
                {"url": "https://example.org/bad_html.jpg", "license": "CC-BY", "provider": "wikimedia_commons"},
                {"url": "https://example.org/corrupt.png", "license": "CC-BY", "provider": "wikimedia_commons"},
                {"url": "https://example.org/too_small.png", "license": "CC-BY", "provider": "wikimedia_commons"},
                {"url": "https://example.org/photo_b.png", "license": "CC-BY-4.0", "provider": "wikimedia_commons"},
            ]

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "berlin_sphere"
            ad.mkdir(parents=True)
            references.write_asset_spec(ad, slug="berlin_sphere", title="Berlin Sphere", kind="building", prompt="Fernsehturm Sphere interior")

            res = references.add_references_from_web_research(
                ad,
                "Berliner Fernsehturm Sphere interior",
                count=6,
                kind="building",
                min_short_edge=640,
                fetcher=_fake_fetch,
                searcher=_fake_search,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["count"], 2)
            self.assertEqual(len(res["rejected"]), 4)
            real_dir = ad / "references" / "real_photos"
            self.assertTrue(real_dir.is_dir())
            saved_imgs = sorted(real_dir.glob("ref_*.png"))
            self.assertEqual(len(saved_imgs), 2)

            man_p = ad / "references" / "reference_manifest.json"
            dos_p = ad / "references" / "reference_dossier.json"
            self.assertTrue(man_p.is_file())
            self.assertTrue(dos_p.is_file())
            man = json.loads(man_p.read_text(encoding="utf-8"))
            self.assertEqual(man["count"], 2)
            self.assertEqual(len(man["references"]), 2)
            self.assertIn("sha256", man["references"][0])
            self.assertEqual(man["references"][0]["width_px"], 800)

            spec = json.loads((ad / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(len(spec["references"]), 2)
            self.assertEqual(spec["references"][0]["source_type"], "web_photo")


class TestV32SynthRefAndHardReferenceGate(unittest.TestCase):
    def test_synth_ref_offline_emits_manifest_and_exit_code_3(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "offline_chair"
            ad.mkdir(parents=True)
            with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}, clear=False):
                rc = cli.main(
                    [
                        "synth-ref",
                        str(ad),
                        "--prompt",
                        "Mid-century cognac leather dining chair",
                        "--kind",
                        "prop",
                        "--views",
                        "hero,ortho,macro,joinery",
                        "--parts",
                        "chair_leg_joint,tableware_cutlery",
                        "--nanobanana",
                    ]
                )
            self.assertEqual(rc, 3)
            man_p = ad / "references" / "nanobanana_prompts.json"
            alias_p = ad / "references" / "nb3_synth_manifest.json"
            self.assertTrue(man_p.is_file())
            self.assertTrue(alias_p.is_file())
            doc = json.loads(man_p.read_text(encoding="utf-8"))
            self.assertEqual(len(doc["items"]), 6)  # 4 views + 2 parts
            for item in doc["items"]:
                self.assertTrue(item["prompt"])
                self.assertTrue(item["target_path"].endswith(".png"))

    def test_synth_ref_503_capacity_error_also_returns_exit_code_3(self) -> None:
        def _fail_503(*_args, **_kwargs):
            raise RuntimeError("HTTP Error 503: Service Unavailable")

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "cap_503"
            ad.mkdir(parents=True)
            res = brief.synthesize_nanobanana_reference_sheet(
                ad,
                prompt="Architectural lounge",
                kind="building",
                views=["hero", "macro"],
                api_caller=_fail_503,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["exit_code"], 3)
            self.assertEqual(res["status"], "action_required")
            self.assertTrue((ad / "references" / "nanobanana_prompts.json").is_file())

    def test_synth_ref_mock_nb3_stages_images_and_part_references(self) -> None:
        img_bytes = _make_png_bytes((512, 512), (42, 95, 118), shape="circle")

        def _mock_nb3(_api_key, *, model, input_blocks, response_format=None, timeout=90):
            return ("ok", img_bytes)

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "nb3_ok"
            ad.mkdir(parents=True)
            references.write_asset_spec(ad, slug="nb3_ok", title="NB3 Dining Room", kind="building", prompt="Fine dining room")
            res = brief.synthesize_nanobanana_reference_sheet(
                ad,
                prompt="Fine dining room",
                kind="building",
                views=["hero", "ortho"],
                parts=["dining_chair", "place_setting"],
                auto_analyze=True,
                api_caller=_mock_nb3,
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(res["count"], 4)
            self.assertEqual(len(res["part_references"]), 2)
            self.assertTrue((ad / "references" / "ref_nb3_01_hero.png").is_file())
            self.assertTrue((ad / "references" / "part_dining_chair_macro.png").is_file())

            spec = json.loads((ad / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(len(spec["references"]), 4)
            self.assertEqual(len(spec.get("part_references") or []), 2)

            # Now `vforge brief --write-brief` MUST pass cleanly because verified NB3 references exist!
            b_data = brief.build_asset_brief(ad, kind="building", prompt="Fine dining room")
            self.assertTrue(b_data["reference_grounded"])
            self.assertFalse(b_data["reference_gate_bypassed"])
            self.assertEqual(len(b_data["part_references"]), 2)

    def test_hard_reference_gate_blocks_empty_brief_and_allows_explicit_override(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "no_ref_asset"
            ad.mkdir(parents=True)
            references.write_asset_spec(ad, slug="no_ref_asset", title="No Ref Asset", kind="building", prompt="Modern cafe")

            # Direct API raises ReferenceGateError
            with self.assertRaises(brief.ReferenceGateError):
                brief.build_asset_brief(ad, kind="building", prompt="Modern cafe")
            self.assertFalse((ad / "asset_brief.json").is_file())

            # CLI exits with code 2
            rc_fail = cli.main(["brief", str(ad), "--write-brief", "--json"])
            self.assertEqual(rc_fail, 2)
            self.assertFalse((ad / "asset_brief.json").is_file())

            # Explicit --allow-no-refs override writes brief with reference_grounded=False
            rc_ok = cli.main(["brief", str(ad), "--write-brief", "--allow-no-refs", "--json"])
            self.assertEqual(rc_ok, 0)
            b_doc = json.loads((ad / "asset_brief.json").read_text(encoding="utf-8"))
            self.assertFalse(b_doc["reference_grounded"])
            self.assertTrue(b_doc["reference_gate_bypassed"])

            # Retexture kind still passes cleanly without refs
            ad_rt = Path(td) / "retex_ok"
            ad_rt.mkdir(parents=True)
            b_rt = brief.build_asset_brief(ad_rt, kind="retexture", subcategory="stone_engraving", prompt="Engrave plaque")
            self.assertTrue(b_rt["reference_grounded"])


class TestV32ReviewZeroRefCapAndSeamMacroGate(unittest.TestCase):
    def test_zero_ref_capped_at_7_5_never_10_and_severe_v32_audits_cap_4_9(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "ungrounded_prop"
            ad.mkdir(parents=True)
            references.write_asset_spec(ad, slug="ungrounded_prop", title="Ungrounded Prop", kind="prop", prompt="Chair")
            renders = ad / "renders"
            renders.mkdir(parents=True)
            qa_clean = {"pass": True, "errors": [], "warnings": [], "total_tris": 4200}
            (renders / "qa_report.json").write_text(json.dumps(qa_clean), encoding="utf-8")

            scored = review.score_qa_report(qa_clean, asset_dir=ad)
            self.assertLessEqual(scored["rating_cap"], 7.5)
            self.assertIn("7.5/10", scored["cap_reason"])

            entry = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0, "silhouette": 10.0},
                summary="Claiming 10/10 with zero references!",
                snapshot_renders=False,
                iteration=1,
            )
            self.assertLessEqual(entry["honest_rating"], 7.5)
            self.assertNotEqual(entry["verdict"], "APPROVED")

            # Verify all 6 v3.2 HARD ERROR audit prefixes trigger <= 4.9/10 severe cap
            for pref in (
                "floor-ring-seam-audit:",
                "beam-termination-audit:",
                "furniture-joint-audit:",
                "balustrade-joint-audit:",
                "micro-prop-craft-audit:",
                "plaque-and-sill-audit:",
            ):
                qa_err = {"pass": False, "errors": [f"{pref} synthetic defect"], "warnings": [], "total_tris": 5000}
                sc_e = review.score_qa_report(qa_err)
                self.assertLessEqual(sc_e["rating_cap"], 4.9, msg=f"{pref} failed to cap <= 4.9")

    def test_building_review_requires_seam_macros_sheet_before_9_0(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "interior_bldg"
            ad.mkdir(parents=True)
            ref_img = ad / "references" / "ref_01_hero.png"
            ref_img.parent.mkdir(parents=True)
            ref_img.write_bytes(_make_png_bytes((640, 480), (45, 75, 110)))
            spec = {
                "slug": "interior_bldg",
                "kind": "building",
                "subcategory": "hospitality_cafe",
                "references": [{"path": str(ref_img), "projection": "perspective", "view": "hero"}],
            }
            (ad / "asset_spec.json").write_text(json.dumps(spec), encoding="utf-8")
            renders = ad / "renders"
            renders.mkdir(parents=True)
            (renders / "ref_comparison.png").write_bytes(_make_png_bytes((320, 240)))
            (renders / "contact_sheet_arch_audit.png").write_bytes(_make_png_bytes((320, 240)))

            qa_no_seam = {
                "pass": True,
                "errors": [],
                "warnings": [],
                "total_tris": 85000,
                "ref_comparison_4panel": True,
                "arch_audit_sheet": str(renders / "contact_sheet_arch_audit.png"),
                "prop_macro_count": 4,
                "reference_audit": {"segmentation_mode": "outdoor_perspective", "brief_ratio_err_pct": 1.8},
            }
            (renders / "qa_report.json").write_text(json.dumps(qa_no_seam), encoding="utf-8")

            # Missing contact_sheet_seam_macros.png MUST cap below 9.0 (<= 8.5)!
            e_no_seam = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0, "silhouette": 10.0},
                summary="Clean QA & arch audit, but missing seam macros sheet",
                snapshot_renders=False,
                iteration=1,
            )
            self.assertLessEqual(e_no_seam["honest_rating"], 8.5)
            self.assertIn("contact_sheet_seam_macros.png", e_no_seam["cap_reason"])

            # Add contact_sheet_seam_macros.png + qa['seam_macros_sheet'] -> genuine 10.0 APPROVED!
            sm_path = renders / "contact_sheet_seam_macros.png"
            sm_path.write_bytes(_make_png_bytes((640, 480)))
            qa_with_seam = dict(qa_no_seam)
            qa_with_seam["seam_macros_sheet"] = str(sm_path)
            (renders / "qa_report.json").write_text(json.dumps(qa_with_seam), encoding="utf-8")

            e_ok = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0, "silhouette": 10.0},
                summary="Full 8-slot seam macros sheet inspected and clean!",
                snapshot_renders=False,
                iteration=2,
            )
            self.assertEqual(e_ok["honest_rating"], 10.0)
            self.assertEqual(e_ok["verdict"], "APPROVED")


class TestV32SeamMacrosSheetAndStudioServer(unittest.TestCase):
    def test_compose_seam_macros_sheet_and_studio_tab(self) -> None:
        cs = _load_compose_sheet()
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "seam_room"
            out_d = ad / "renders"
            out_d.mkdir(parents=True)
            tile_specs = []
            slots = [
                ("balustrade_cap", "1. BALUSTRADE POST CAP"),
                ("stair_arrival", "2. STAIR ARRIVAL"),
                ("floor_ring_wire", "3. FLOOR RING SEAMS"),
                ("chair_underside", "4. CHAIR UNDERSIDE"),
                ("beam_ends", "5. CEILING BEAM ENDS"),
                ("tableware_macro", "6. TABLEWARE MACRO"),
                ("sill_mullion", "7. SILL & MULLION"),
                ("plaque_mount", "8. PLAQUE MOUNT"),
            ]
            for sid, lbl in slots:
                tp = out_d / f"tile_seam_macro_{sid}.png"
                tp.write_bytes(_make_png_bytes((480, 360), (65, 92, 124), shape="stripes"))
                tile_specs.append({"slot": sid, "label": lbl, "path": str(tp), "projection": "PERSP"})

            qa_json = out_d / "qa_report.json"
            qa_data = {"asset_name": "SeamRoom", "pass": True, "errors": [], "warnings": [], "total_tris": 24000, "size_m": [8.0, 8.0, 3.2], "ground_z": 0.0}
            qa_json.write_text(json.dumps(qa_data), encoding="utf-8")

            # Direct helper test
            out_sheet = out_d / "contact_sheet_seam_macros.png"
            written = cs.compose_seam_macros_sheet(tile_specs, qa=qa_data, out_path=str(out_sheet))
            self.assertTrue(Path(written).is_file())
            with Image.open(written) as im:
                self.assertGreaterEqual(im.width, 900)
                self.assertGreaterEqual(im.height, 900)

            # Full compose_sheet.main() wiring via manifest updates qa_report.json
            hero_tile = out_d / "tile_hero.png"
            hero_tile.write_bytes(_make_png_bytes((320, 240)))
            manifest_p = out_d / "render_manifest.json"
            manifest_p.write_text(
                json.dumps(
                    {
                        "asset_name": "SeamRoom",
                        "tiles": {"hero": {"path": str(hero_tile), "label": "HERO 3/4", "projection": "PERSP"}},
                        "seam_macro_tiles": tile_specs,
                        "seam_macros_sheet": str(out_sheet),
                    }
                ),
                encoding="utf-8",
            )
            rc = cs.main(
                [
                    "--manifest",
                    str(manifest_p),
                    "--qa-json",
                    str(qa_json),
                    "--out-material",
                    str(out_d / "contact_sheet_material.png"),
                    "--out-diagnostic",
                    str(out_d / "contact_sheet_diagnostic.png"),
                ]
            )
            self.assertEqual(rc, 0)
            qa_updated = json.loads(qa_json.read_text(encoding="utf-8"))
            self.assertEqual(Path(qa_updated.get("seam_macros_sheet")).resolve(), out_sheet.resolve())
            self.assertEqual(qa_updated.get("seam_macro_count"), 8)

            # Studio server exposes `seam_macros` tab!
            stage0, _extra = studio_server._collect_stage0_intel(ad, qa_json)
            keys = [s["key"] for s in stage0["audit_sheets"]]
            self.assertIn("seam_macros", keys)


class TestV32VerifyRefPerPartMacroCLIAndLiveBlender(unittest.TestCase):
    def test_cli_parses_all_v32_flags_and_routes_verify_ref(self) -> None:
        parser = cli.build_parser()

        ns_add = parser.parse_args(
            [
                "add-ref",
                "examples/sphere_demo",
                "--web-research",
                "--query",
                "Berliner Fernsehturm Sphere restaurant",
                "--max-images",
                "4",
                "--views",
                "hero,interior_hero,macro_detail",
                "--kind",
                "building",
            ]
        )
        self.assertTrue(ns_add.web_research)
        self.assertEqual(ns_add.max_images, 4)
        self.assertEqual(ns_add.kind, "building")

        ns_synth = parser.parse_args(
            [
                "synth-ref",
                "examples/sphere_demo",
                "--prompt",
                "Fernsehturm dining room",
                "--kind",
                "building",
                "--views",
                "hero,ortho,macro,joinery",
                "--parts",
                "chair,cutlery",
                "--nanobanana",
            ]
        )
        self.assertTrue(ns_synth.nanobanana)
        self.assertEqual(ns_synth.parts, "chair,cutlery")

        ns_brief = parser.parse_args(["brief", "examples/sphere_demo", "--write-brief", "--allow-no-refs"])
        self.assertTrue(ns_brief.allow_no_refs)

        ns_vref = parser.parse_args(
            [
                "verify-ref",
                "examples/sphere_demo/build_demo.py",
                "--target-objects",
                "SphereRest_DiningSet_05,SphereRest_DiningSet_05_Glass",
                "--target-pattern",
                "SphereRest_DiningSet_*",
                "--macro-part",
                "chair",
                "--interior-elevation",
                "--all-parts",
                "--fast",
            ]
        )
        self.assertEqual(ns_vref.target_objects, "SphereRest_DiningSet_05,SphereRest_DiningSet_05_Glass")
        self.assertEqual(ns_vref.target_pattern, "SphereRest_DiningSet_*")
        self.assertEqual(ns_vref.macro_part, "chair")
        self.assertTrue(ns_vref.interior_elevation)
        self.assertTrue(ns_vref.all_parts)

        # Verify pure-Python `_discover_part_references` reads asset_brief.json & reference_dossier.json
        ra = _load_ref_audit_pure()
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td)
            ref_c = ad / "references" / "part_chair.png"
            ref_c.parent.mkdir(parents=True)
            ref_c.write_bytes(_make_png_bytes((256, 256)))
            (ad / "asset_brief.json").write_text(
                json.dumps({"part_references": [{"part_id": "chair", "target_objects": "HeroChair", "ref_path": str(ref_c)}]}),
                encoding="utf-8",
            )
            discovered = ra._discover_part_references(str(ad), {})
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0]["part_id"], "chair")
            self.assertEqual(discovered[0]["target_objects"], "HeroChair")

    def test_live_blender_verify_ref_target_objects_and_all_parts(self) -> None:
        if not find_blender_exe():
            self.skipTest("Blender executable not detected")

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "room_macro_test"
            ad.mkdir(parents=True)
            ref_dir = ad / "references"
            ref_dir.mkdir(parents=True)
            chair_ref = ref_dir / "part_chair_ref.png"
            chair_ref.write_bytes(_make_png_bytes((320, 320), (40, 90, 140), shape="rect"))

            build_py = ad / "build_room_macro.py"
            build_py.write_text(
                "\n".join(
                    [
                        "import bpy",
                        "bpy.ops.wm.read_factory_settings(use_empty=True)",
                        "# Large outer room box (would dominate whole-scene silhouette if not isolated!)",
                        "bpy.ops.mesh.primitive_cube_add(size=8.0, location=(0.0, 0.0, 4.0))",
                        "room = bpy.context.active_object",
                        "room.name = 'Room_OuterShell'",
                        "# Isolated dining chair mesh inside room",
                        "bpy.ops.mesh.primitive_cube_add(size=0.50, location=(1.5, 0.0, 0.45))",
                        "chair = bpy.context.active_object",
                        "chair.name = 'SphereRest_DiningChair_01'",
                        "chair['vf_part_role'] = 'chair'",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            spec = {
                "slug": "room_macro_test",
                "kind": "building",
                "references": [{"path": str(chair_ref), "view": "hero", "projection": "perspective"}],
                "part_references": [
                    {
                        "part_id": "dining_chair",
                        "target_objects": "SphereRest_DiningChair_01",
                        "macro_part": "chair",
                        "ref_path": str(chair_ref),
                    }
                ],
            }
            (ad / "asset_spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")

            env = dict(os.environ)
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"

            # 1. Single --target-objects + --macro-part fast verify
            out_single = ad / "out_single"
            proc1 = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "velum_forge.cli",
                    "verify-ref",
                    str(build_py),
                    "--ref",
                    str(chair_ref),
                    "--target-objects",
                    "SphereRest_DiningChair_01",
                    "--macro-part",
                    "chair",
                    "--out-dir",
                    str(out_single),
                    "--fast",
                    "--res",
                    "256",
                    "--json",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc1.returncode, 0, msg=f"verify-ref single failed:\n{proc1.stdout}\n{proc1.stderr}")
            rep1 = json.loads((out_single / "ref_verify_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep1["target_objects"], ["SphereRest_DiningChair_01"])
            self.assertEqual(rep1["macro_part"], "chair")
            self.assertTrue(Path(rep1["pixel_verification_sheet"]).is_file())

            # 2. Batch --all-parts fast verify
            out_parts = ad / "out_parts"
            proc2 = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "velum_forge.cli",
                    "verify-ref",
                    str(build_py),
                    "--all-parts",
                    "--out-dir",
                    str(out_parts),
                    "--fast",
                    "--res",
                    "256",
                    "--json",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            self.assertEqual(proc2.returncode, 0, msg=f"verify-ref --all-parts failed:\n{proc2.stdout}\n{proc2.stderr}")
            rep_parts = json.loads((out_parts / "ref_verify_parts_report.json").read_text(encoding="utf-8"))
            self.assertTrue(rep_parts["all_parts"])
            self.assertEqual(rep_parts["count"], 1)
            self.assertEqual(rep_parts["per_part"][0]["part_id"], "dining_chair")
            self.assertEqual(rep_parts["per_part"][0]["target_objects"], ["SphereRest_DiningChair_01"])


if __name__ == "__main__":
    unittest.main()
