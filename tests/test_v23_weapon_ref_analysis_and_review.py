"""Velum Forge v2.2 Upgrade Verification Suite (`tests/test_v23_weapon_ref_analysis_and_review.py`).

Verifies every v2.2 upgrade introduced in PR #6:
1. Dedicated `weapon` category (`smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`, `melee_blade`),
   aliases, `classify_asset_kind`, `vflib.weapons` pure-Python contracts & mid-lug Picatinny slot phase math,
   scaffolding, handoff skill routing, and `velum-weapons-firearms` skill.
2. Stage 0 upgraded Reference Analysis (`velum_forge.brief`):
   - Multi-cue Depth map (`*_depth.png`), OpenGL Tangent-Space Normal map (`*_normal.png`), and 3-panel Relief Sheet.
   - Individual per-part RGB|Depth|Normal feature cards (`references/parts/<stem>/*_card.png`).
   - Cross-reference variant & rail-offset reconciliation (`cross_ref_reconciliation` detecting stockless vs stocked
     and forward-shifted top-rail optics, auto-assigning `canonical_studio` vs `alternate_variant` / `hero_perspective`).
   - Non-destructive `sync_references_into_spec` preserving solved `camera`, `loadout_parts`, `part_offsets`, and `role`.
   - Real side/profile photos classified strictly as `perspective` (NEVER misclassified as `ortho_blueprint`).
   - Graceful offline degradation of optional `--nanobanana` enrichment when `GEMINI_API_KEY` is absent.
3. Review, Snapshot, Plateau, Per-Session Quota & Badge Fixes (`velum_forge.review`, `compose_sheet.py`, `ref_audit.py`):
   - `snapshot_iteration_renders` auto-increments sequential `iter_01..iter_09` folders (never reuses `iter_07`),
     never copies stale old `baked_*.png` / `showcase_*.png` / `iteration_progression.png`, and ALWAYS copies
     fresh `.qa-out` sheets including `qa_contact_topology.png`.
   - `compose_sheet._load_review_badge` displays live `--iteration N` instead of stale `ITER 6`.
   - 3-iteration plateau hard-pass (`HARD_PASS_PLATEAU` when `0` QA errors; still blocked when `errors > 0`).
   - Per-session 10-iteration quota (`HARD_PASS_SESSION_CAP`) + `start_new_review_session` allowing 10 more
     iterations (e.g. pass at Iter 9 -> Session #2 allows Iterations 10..19!).
   - Heterogeneous multi-reference fidelity scoring + `compute_core_locked_part_diffs` millimeter diagnostics
     (canonical studio pass isn't trapped at `7.0/10` by outdoor/variant refs!).
4. Roblox Studio matched-perspective verification camera rig (`velum_forge.roblox_verify`).
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "engine" / "cad"))

from velum_forge import brief, generator, references, review, roblox_verify, scaffold  # noqa: E402
from velum_forge.genres import registry  # noqa: E402
import compose_sheet  # noqa: E402


def _load_pure_module(mod_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ref_audit = _load_pure_module("vflib_ref_audit_v23", REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py")
weapons = _load_pure_module("vflib_weapons_v23", REPO_ROOT / "engine" / "blender" / "vflib" / "weapons.py")


def _make_weapon_studio_profile(
    path: Path,
    *,
    size: tuple[int, int] = (640, 320),
    with_stock: bool = True,
    with_optic: bool = False,
    optic_x_frac: float = 0.48,
    with_foregrip: bool = False,
    bg_color: tuple[int, int, int] = (252, 252, 252),
) -> Path:
    """Synthesize a clean side-profile SMG studio silhouette on white backdrop for deterministic testing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    im = Image.new("RGB", (w, h), bg_color)
    d = ImageDraw.Draw(im)

    # Core upper receiver + handguard + muzzle (muzzle facing RIGHT)
    rx0 = int(w * 0.30) if with_stock else int(w * 0.16)
    rx1 = int(w * 0.86) if with_stock else int(w * 0.84)
    ry0, ry1 = int(h * 0.34), int(h * 0.52)
    d.rectangle((rx0, ry0, rx1, ry1), fill=(32, 36, 42))
    # Muzzle flash hider
    d.rectangle((rx1, ry0 + 10, min(w - 14, rx1 + 36), ry1 - 10), fill=(48, 52, 58))
    # Lower receiver & pistol grip (rear half)
    gx0 = rx0 + int((rx1 - rx0) * 0.12)
    d.polygon([(gx0, ry1), (gx0 + 36, ry1), (gx0 + 18, int(h * 0.84)), (gx0 - 14, int(h * 0.84))], fill=(26, 28, 32))
    # Curved magazine (forward of trigger guard)
    mx0 = rx0 + int((rx1 - rx0) * 0.42)
    d.polygon([(mx0, ry1), (mx0 + 28, ry1), (mx0 + 48, int(h * 0.90)), (mx0 + 22, int(h * 0.90))], fill=(22, 24, 28))

    if with_stock:
        # Rear folding stock extending to left
        d.rectangle((int(w * 0.05), ry0 + 6, rx0, ry0 + 24), fill=(36, 40, 46))
        d.rectangle((int(w * 0.05), ry0 + 6, int(w * 0.09), int(h * 0.68)), fill=(36, 40, 46))
        d.line([(int(w * 0.09), int(h * 0.64)), (rx0, ry0 + 30)], fill=(36, 40, 46), width=10)

    if with_optic:
        # Red-dot scope rising cleanly above top rail deck at `optic_x_frac` of weapon span
        span_x0 = int(w * 0.05) if with_stock else rx0
        span_x1 = min(w - 14, rx1 + 36)
        ocx = int(span_x0 + (span_x1 - span_x0) * optic_x_frac)
        ow = 48
        d.rectangle((ocx - ow // 2, ry0 - 54, ocx + ow // 2, ry0), fill=(28, 32, 38))

    if with_foregrip:
        fx0 = rx0 + int((rx1 - rx0) * 0.66)
        d.rectangle((fx0, ry1, fx0 + 30, int(h * 0.78)), fill=(28, 32, 38))

    im.save(path, format="PNG")
    return path


class TestWeaponCategoryAndQuadToolkit(unittest.TestCase):
    def test_weapon_registry_subcategories_aliases_and_classify(self) -> None:
        subs = registry.list_subcategories("weapon")
        self.assertEqual(subs, ["smg_pdw", "rifle_carbine", "pistol_handgun", "shotgun_heavy", "melee_blade"])
        for alias in ("firearm", "gun", "smg", "rifle", "pistol", "shotgun", "carbine", "blaster", "melee"):
            self.assertEqual(registry.canonical_kind(alias), "weapon")

        self.assertEqual(references.classify_asset_kind("Caracal CMP 9 9mm Submachine Gun"), ("weapon", "smg_pdw"))
        self.assertEqual(references.classify_asset_kind("Modular AR-15 tactical carbine rifle"), ("weapon", "rifle_carbine"))
        self.assertEqual(references.classify_asset_kind("Tactical 9mm sidearm handgun pistol"), ("weapon", "pistol_handgun"))
        self.assertEqual(references.classify_asset_kind("Pump action 12ga combat shotgun"), ("weapon", "shotgun_heavy"))
        self.assertEqual(references.classify_asset_kind("Tactical combat knife bayonet"), ("weapon", "melee_blade"))

        # Verify weapon methodology scale contract & skill file exist
        meth = registry.resolve_methodology("weapon", prompt="Caracal CMP 9 SMG")
        self.assertEqual(meth.scale_export_contract["blend_scale_factor"], 1.0)
        self.assertIn("topology-hygiene-audit", meth.enabled_audits)
        self.assertIn("velum-weapons-firearms", meth.recommended_skills)
        skill_p = REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-weapons-firearms" / "SKILL.md"
        self.assertTrue(skill_p.is_file())

    def test_vflib_weapons_socket_contract_and_midlug_phase_math(self) -> None:
        for req_sock in ("SOCKET_Optic", "SOCKET_Muzzle", "SOCKET_Stock", "SOCKET_Magazine", "SOCKET_Underbarrel", "SOCKET_Grip"):
            self.assertIn(req_sock, weapons.WEAPON_SOCKET_CONTRACT)

        lugs = weapons.picatinny_lug_spans(0.0, 0.200, pitch=0.010, lug_len=0.00475)
        self.assertGreaterEqual(len(lugs), 18)
        # Snap a target Y cleanly into the center of a valley between two lugs
        snapped = weapons.compute_midlug_y(0.0, 0.200, 0.082, pitch=0.010, lug_len=0.00475, snap_to_valley=True)
        # Verify snapped coordinate is strictly OUTSIDE every lug interval (0 rail collision!)
        for a, b in lugs:
            self.assertFalse(a < snapped < b, msg=f"Valley snap {snapped} fell inside lug [{a}, {b}]")

    def test_weapon_scaffold_and_handoff_routing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sc = scaffold.scaffold_asset("weapon", "cmp9_test_smg", td, prompt="Caracal CMP 9 9mm SMG")
            spec_p = Path(sc.get("spec") or (Path(td) / "cmp9_test_smg" / "asset_spec.json"))
            spec = json.loads(spec_p.read_text(encoding="utf-8"))
            self.assertEqual(spec["kind"], "weapon")
            self.assertEqual(spec["subcategory"], "smg_pdw")
            handoff = generator.build_agent_handoff_prompt(Path(td) / "cmp9_test_smg")
            self.assertIn("velum-weapons-firearms", handoff)

    def test_real_side_photos_default_to_perspective_not_ortho(self) -> None:
        self.assertEqual(references.classify_reference_view("ref_01_side_right.jpg")[1], "perspective")
        self.assertEqual(references.classify_reference_view("cmp9_profile_left.png")[1], "perspective")
        self.assertEqual(references.classify_reference_view("gun_front_photo.jpg")[1], "perspective")
        # Explicit blueprints/orthos STILL classify as ortho_blueprint
        self.assertEqual(references.classify_reference_view("blueprint_side_ortho.png"), ("ortho_side", "ortho_blueprint"))


class TestStage0DepthNormalPerPartAndCrossRefReconciliation(unittest.TestCase):
    def test_depth_normal_feature_cards_and_cross_ref_optic_offset_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "modular_smg"
            ref_dir = ad / "references"
            # Ref 1: Canonical stocked SMG with optic at 0.45
            r1 = _make_weapon_studio_profile(ref_dir / "ref_01_stocked_optic_rear.png", with_stock=True, with_optic=True, optic_x_frac=0.45)
            # Ref 2: Same stocked SMG with optic shifted FORWARD to 0.60 + foregrip!
            r2 = _make_weapon_studio_profile(ref_dir / "ref_02_stocked_optic_fwd.png", with_stock=True, with_optic=True, optic_x_frac=0.60, with_foregrip=True)
            # Ref 3: Compact stockless K pistol variant (much narrower aspect, no stock, no optic)
            r3 = _make_weapon_studio_profile(ref_dir / "ref_03_compact_nostock.png", size=(460, 320), with_stock=False, with_optic=False)

            summary = brief.analyze_references_dir(ad, kind="weapon", use_nanobanana=False)
            self.assertEqual(summary["count"], 3)
            self.assertTrue(Path(summary["depth_normal_dir"]).is_dir())
            self.assertTrue(Path(summary["parts_dir"]).is_dir())

            # Every reference must produce Depth, Normal, Relief Sheet, and Individual Per-Part Feature Cards!
            for ref_item in summary["references"]:
                self.assertTrue(Path(ref_item["depth_path"]).is_file())
                self.assertTrue(Path(ref_item["normal_path"]).is_file())
                self.assertTrue(Path(ref_item["relief_sheet_path"]).is_file())
                with Image.open(ref_item["normal_path"]) as nrm_im:
                    arr = np.asarray(nrm_im)
                    self.assertEqual(arr.ndim, 3)
                    # Background neutral normal blue channel ~255
                    self.assertGreaterEqual(int(arr[0, 0, 2]), 240)
                present_cards = [p for p in ref_item["part_breakdown"] if p["present"] and p["card_path"]]
                self.assertGreaterEqual(len(present_cards), 4)
                for card in present_cards:
                    self.assertTrue(Path(card["card_path"]).is_file())

            # Cross-reference reconciliation MUST detect stock variant, foregrip diff, AND forward-shifted optic!
            recon = summary["cross_ref_reconciliation"]
            diffs_joined = "\n".join(recon["detected_differences"]).lower()
            self.assertIn("optic position offset", diffs_joined)
            self.assertIn("stock variant", diffs_joined)
            self.assertIn("foregrip", diffs_joined)

            # Non-destructive spec sync preserves solved camera, loadout_parts, and part_offsets!
            spec_init = {
                "slug": "modular_smg",
                "kind": "weapon",
                "references": [
                    {
                        "path": str(r1.resolve()),
                        "role": "canonical_studio",
                        "camera": {"azimuth_deg": 90.0, "elevation_deg": 0.5, "lens_mm": 85.0},
                        "loadout_parts": ["Upper", "Lower", "Stock_A", "Optic_1"],
                        "part_offsets": {"Optic_1": [0.0, 0.025, 0.0]},
                    }
                ],
            }
            (ad / "asset_spec.json").write_text(json.dumps(spec_init), encoding="utf-8")
            meta1 = references.analyze_reference_image(r1)
            meta1["suggested_role"] = "canonical_studio"
            references.sync_references_into_spec(ad, [meta1])
            spec_after = json.loads((ad / "asset_spec.json").read_text(encoding="utf-8"))
            ref0 = spec_after["references"][0]
            self.assertEqual(ref0["camera"]["azimuth_deg"], 90.0)
            self.assertEqual(ref0["loadout_parts"], ["Upper", "Lower", "Stock_A", "Optic_1"])
            self.assertEqual(ref0["part_offsets"], {"Optic_1": [0.0, 0.025, 0.0]})

    def test_nanobanana_enrichment_degrades_gracefully_without_key(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "nb_test"
            _make_weapon_studio_profile(ad / "references" / "ref_01.png")
            old_g = os.environ.pop("GEMINI_API_KEY", None)
            old_k = os.environ.pop("GOOGLE_API_KEY", None)
            try:
                res = brief.analyze_references_dir(ad, kind="weapon", use_nanobanana=True)
                self.assertIsNotNone(res["nanobanana"])
                self.assertFalse(res["nanobanana"]["available"])
                self.assertIn("GEMINI_API_KEY", res["nanobanana"]["reason"])
                self.assertEqual(res["nanobanana"]["image_model"], "gemini-3-pro-image")
                self.assertEqual(res["nanobanana"]["vision_model"], "gemini-4-hydrogen")

                # Prompt manifest for Antigravity `image-generator` (Nano Banana) MUST be written offline
                prompts_p = ad / "references" / "nanobanana" / "nanobanana_prompts.json"
                self.assertTrue(prompts_p.is_file())
                manifest = json.loads(prompts_p.read_text(encoding="utf-8"))
                self.assertIn("ref_01", manifest)
                self.assertIn("DEPTH MAP", manifest["ref_01"]["depth_prompt"])
                self.assertIn("TANGENT-SPACE NORMAL MAP", manifest["ref_01"]["normal_prompt"])

                # Guardrail: zero deprecated Gemini 2.5 / preview model strings in `brief.py`
                brief_src = (REPO_ROOT / "velum_forge" / "brief.py").read_text(encoding="utf-8")
                self.assertNotIn("gemini-2.5", brief_src)
                self.assertNotIn("gemini-3-pro-image-preview", brief_src)
                self.assertIn("/v1/interactions", brief_src)
            finally:
                if old_g is not None:
                    os.environ["GEMINI_API_KEY"] = old_g
                if old_k is not None:
                    os.environ["GOOGLE_API_KEY"] = old_k

    def test_nanobanana_external_depth_normal_registration_and_import(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ad = td_p / "nb_import_smg"
            ref_p = _make_weapon_studio_profile(ad / "references" / "cmp9_left.png", size=(640, 320), with_stock=True, with_optic=True)

            # Segment source ref to derive exact ground-truth silhouette, then place it into a 16:9 Nano Banana canvas
            seg = brief.segment_foreground_mask(ref_p)
            x0, y0, x1, y1 = seg["bbox"]
            fg_crop = seg["mask"][y0:y1, x0:x1]

            ext_w, ext_h = 1280, 720  # 16:9 Nano Banana aspect vs 2:1 source ref
            tw, th = 960, int(round(960 * (fg_crop.shape[0] / max(fg_crop.shape[1], 1))))
            ox, oy = (ext_w - tw) // 2, (ext_h - th) // 2
            rs_fg = np.asarray(
                Image.fromarray((fg_crop.astype(np.uint8) * 255), mode="L").resize((tw, th), Image.Resampling.NEAREST),
                dtype=np.uint8,
            ) > 127

            # Synthetic 16:9 Nano Banana Depth Map (#000000 bg + crisp machined flat planes)
            dep_canvas = np.zeros((ext_h, ext_w), dtype=np.uint8)
            dep_patch = np.where(rs_fg, 196, 0).astype(np.uint8)
            dep_canvas[oy : oy + th, ox : ox + tw] = dep_patch
            ext_depth_p = td_p / "ext_nb_depth.png"
            Image.fromarray(dep_canvas, mode="L").save(ext_depth_p, format="PNG")

            # Synthetic 16:9 Nano Banana OpenGL Normal Map (#8080FF bg + beveled surface normal)
            nrm_canvas = np.empty((ext_h, ext_w, 3), dtype=np.uint8)
            nrm_canvas[..., 0], nrm_canvas[..., 1], nrm_canvas[..., 2] = 128, 128, 255
            nrm_patch = nrm_canvas[oy : oy + th, ox : ox + tw].copy()
            nrm_patch[rs_fg] = np.array([152, 164, 240], dtype=np.uint8)
            nrm_canvas[oy : oy + th, ox : ox + tw] = nrm_patch
            ext_normal_p = td_p / "ext_nb_normal.png"
            Image.fromarray(nrm_canvas, mode="RGB").save(ext_normal_p, format="PNG")

            # Direct unit check on 1:1 bbox registration
            reg_d, iou_d = brief.register_external_map_to_ref_bbox(
                ext_depth_p, (640, 320), seg["bbox"], seg["mask"], mode="depth"
            )
            self.assertGreaterEqual(iou_d, 0.94)
            self.assertEqual(int(reg_d[0, 0]), 0)
            reg_n, iou_n = brief.register_external_map_to_ref_bbox(
                ext_normal_p, (640, 320), seg["bbox"], seg["mask"], mode="normal"
            )
            self.assertGreaterEqual(iou_n, 0.94)
            self.assertEqual(tuple(int(v) for v in reg_n[0, 0]), (128, 128, 255))

            # End-to-end `analyze_references_dir` with BOTH `--import-depth` & `--import-normal`
            res_both = brief.analyze_references_dir(
                ad,
                kind="weapon",
                import_depth_maps={"cmp9_left": ext_depth_p},
                import_normal_maps={"cmp9_left": ext_normal_p},
            )
            r0 = res_both["references"][0]
            self.assertEqual(r0["depth_source"], "nanobanana")
            self.assertEqual(r0["normal_source"], "nanobanana")
            self.assertGreaterEqual(float(r0["depth_reg_iou"]), 0.94)
            self.assertGreaterEqual(float(r0["normal_reg_iou"]), 0.94)
            self.assertTrue(Path(r0["relief_sheet_path"]).is_file())

            # Depth-only import MUST derive normals cleanly from the Nano Banana depth map!
            ad2 = td_p / "nb_depth_only"
            _make_weapon_studio_profile(ad2 / "references" / "cmp9_left.png", size=(640, 320), with_stock=True, with_optic=True)
            res_dep = brief.analyze_references_dir(
                ad2,
                kind="weapon",
                import_depth_maps={"cmp9_left": ext_depth_p},
            )
            r1 = res_dep["references"][0]
            self.assertEqual(r1["depth_source"], "nanobanana")
            self.assertEqual(r1["normal_source"], "derived_from_nanobanana_depth")
            self.assertGreaterEqual(float(r1["depth_reg_iou"]), 0.94)

    def test_normal_geometry_surface_form_classifier_outdoor_mask_and_oblique_exclusion(self) -> None:
        h, w = 60, 120
        mask = np.ones((h, w), dtype=bool)

        # 1. Flat planar wall (#8080FF)
        flat = np.full((h, w, 3), [128, 128, 255], dtype=np.uint8)
        self.assertEqual(brief.analyze_part_normal_geometry(flat, mask)["surface_form"], "flat_planar")

        # 2. Horizontal cylinder (ny sweeps +0.85 top -> -0.85 bottom)
        yy = np.linspace(0.85, -0.85, h, dtype=np.float32)[:, None]
        ny_c = np.broadcast_to(yy, (h, w))
        nz_c = np.sqrt(np.clip(1.0 - ny_c * ny_c, 0.01, 1.0))
        cyl_h = np.stack([
            np.full((h, w), 128, dtype=np.uint8),
            np.clip((ny_c * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8),
            np.clip((nz_c * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8),
        ], axis=-1)
        g_ch = brief.analyze_part_normal_geometry(cyl_h, mask)
        self.assertEqual(g_ch["surface_form"], "horizontal_cylinder")
        self.assertGreaterEqual(g_ch["cyl_horiz_corr"], 0.95)

        # 3. Vertical curved ergonomic grip (nx sweeps -0.80 left -> +0.80 right)
        xx = np.linspace(-0.80, 0.80, w, dtype=np.float32)[None, :]
        nx_c = np.broadcast_to(xx, (h, w))
        nz_v = np.sqrt(np.clip(1.0 - nx_c * nx_c, 0.01, 1.0))
        cyl_v = np.stack([
            np.clip((nx_c * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8),
            np.full((h, w), 128, dtype=np.uint8),
            np.clip((nz_v * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8),
        ], axis=-1)
        g_cv = brief.analyze_part_normal_geometry(cyl_v, mask)
        self.assertEqual(g_cv["surface_form"], "vertical_curved_ergonomic")
        self.assertGreaterEqual(g_cv["cyl_vert_corr"], 0.95)

        # 4. Beveled 45-deg faceted octagonal extrusion (top +45, middle flat, bottom -45)
        bev = np.full((h, w, 3), [128, 128, 255], dtype=np.uint8)
        bev[:15, :, :] = [128, 218, 218]
        bev[-15:, :, :] = [128, 38, 218]
        self.assertEqual(brief.analyze_part_normal_geometry(bev, mask)["surface_form"], "beveled_faceted")

        # 5. Cluttered outdoor photo upgraded to `nanobanana_normal_mask` + closeup excluded as `oblique_detail`
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ad = td_p / "outdoor_nb_smg"
            ref_dir = ad / "references"
            ref_dir.mkdir(parents=True)

            # Busy textured sand background (defeats studio_backdrop -> outdoor_perspective)
            rng = np.random.default_rng(7)
            sand = rng.integers(140, 235, size=(320, 640, 3), dtype=np.uint8)
            sand[110:170, 80:560] = [30, 32, 36]
            Image.fromarray(sand, mode="RGB").save(ref_dir / "hero_sand_left.png", format="PNG")

            # Clean NB3 Normal Map isolating the horizontal cylinder subject on #8080FF background
            nb_nrm = np.full((320, 640, 3), [128, 128, 255], dtype=np.uint8)
            nb_nrm[110:170, 80:560] = np.asarray(Image.fromarray(cyl_h, mode="RGB").resize((480, 60)), dtype=np.uint8)
            nb_nrm_p = td_p / "hero_sand_normal_nb.png"
            Image.fromarray(nb_nrm, mode="RGB").save(nb_nrm_p, format="PNG")

            # Also add a closeup detail ref (must classify as `oblique_detail`, NEVER `canonical_studio`!)
            _make_weapon_studio_profile(ref_dir / "09_closeup_receiver_detail.png", size=(320, 320), with_stock=False)

            res = brief.analyze_references_dir(ad, kind="weapon", import_normal_maps={"hero_sand_left": nb_nrm_p})
            by_name = {Path(r["source"]).name: r for r in res["references"]}
            self.assertEqual(by_name["hero_sand_left.png"]["segmentation_mode"], "nanobanana_normal_mask")
            self.assertEqual(by_name["hero_sand_left.png"]["normal_source"], "nanobanana")
            self.assertEqual(by_name["09_closeup_receiver_detail.png"]["suggested_role"], "oblique_detail")
            # Every present part card MUST carry decoded `normal_geometry`
            present_parts = [p for p in by_name["hero_sand_left.png"]["part_breakdown"] if p["present"]]
            self.assertGreaterEqual(len(present_parts), 2)
            for p in present_parts:
                self.assertIn("surface_form", p["normal_geometry"])

            # Verify `vforge roblox-verify` CLI works end-to-end
            from velum_forge import cli
            (ad / "asset_spec.json").write_text(
                json.dumps({
                    "slug": "outdoor_nb_smg",
                    "kind": "weapon",
                    "references": [{"filename": "hero_sand_left.png", "width_px": 640, "height_px": 320, "camera": {"lens_mm": 70.0, "azimuth_deg": -90.0}}],
                }),
                encoding="utf-8",
            )
            rc = cli.main(["roblox-verify", str(ad)])
            self.assertEqual(rc, 0)
            self.assertTrue((ad / "outdoor_nb_smg_RobloxVerifyCam.luau").is_file())


class TestReviewSnapshotsPlateauQuotaAndHeterogeneousRefAudit(unittest.TestCase):
    def _write_png(self, p: Path, color: tuple[int, int, int] = (40, 120, 200)) -> Path:
        p.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (64, 64), color).save(p, format="PNG")
        return p

    def test_sequential_snapshots_fresh_only_and_topology_sheet(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "snap_asset"
            renders = ad / "renders"
            qa_out = ad / ".qa-out"
            renders.mkdir(parents=True)
            qa_out.mkdir(parents=True)

            # Create stale renders from 2 hours ago (should NEVER be copied into new iteration!)
            old_ts = time.time() - 7200.0
            stale_baked = self._write_png(renders / "baked_closeup.png", (10, 10, 10))
            stale_prog = self._write_png(renders / "iteration_progression.png", (20, 20, 20))
            os.utime(stale_baked, (old_ts, old_ts))
            os.utime(stale_prog, (old_ts, old_ts))

            qa_start = time.time()
            # Fresh QA sheets written during this run
            (qa_out / "qa_report.json").write_text(json.dumps({"pass": True, "errors": [], "warnings": [], "total_tris": 4200}), encoding="utf-8")
            self._write_png(qa_out / "contact_sheet_material.png", (80, 90, 100))
            self._write_png(qa_out / "contact_sheet_topology.png", (180, 180, 185))
            self._write_png(qa_out / "ref_comparison.png", (30, 150, 200))

            s1 = review.snapshot_iteration_renders(ad, fresh_since_ts=qa_start, qa_out_dir=qa_out)
            self.assertEqual(s1["iteration"], 1)
            names1 = {Path(p).name for p in s1["images"]}
            self.assertIn("qa_contact_material.png", names1)
            self.assertIn("qa_contact_topology.png", names1)
            self.assertIn("ref_comparison.png", names1)
            self.assertNotIn("baked_closeup.png", names1)
            self.assertNotIn("iteration_progression.png", names1)

            # Calling snapshot again WITHOUT calling review log MUST advance to iter_02, iter_03 (NEVER reuse iter_01!)
            s2 = review.snapshot_iteration_renders(ad, fresh_since_ts=qa_start, qa_out_dir=qa_out)
            s3 = review.snapshot_iteration_renders(ad, fresh_since_ts=qa_start, qa_out_dir=qa_out)
            self.assertEqual(s2["iteration"], 2)
            self.assertEqual(s3["iteration"], 3)
            self.assertTrue((ad / "reviews" / "iter_01").is_dir())
            self.assertTrue((ad / "reviews" / "iter_02").is_dir())
            self.assertTrue((ad / "reviews" / "iter_03").is_dir())

            # Live iteration badge in compose_sheet MUST show ITER 18 instead of stale ITER 6!
            hist_p = ad / "reviews" / "review_history.json"
            hist_p.write_text(json.dumps({"iterations": [{"iteration": 6, "honest_rating": 7.0}]}), encoding="utf-8")
            badge = compose_sheet._load_review_badge(str(hist_p), active_iteration=18, qa={"pass": True, "errors": [], "warnings": []})
            self.assertIn("ITER 18", badge)
            self.assertNotIn("ITER 6", badge)

    def test_3_iter_plateau_hard_pass_and_error_block(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "plateau_asset"
            ad.mkdir(parents=True)
            ref_p = ad / "references" / "ref_01.png"
            ref_p.parent.mkdir(parents=True)
            ref_p.write_bytes(b"PNG")
            review.set_review_config(ad, enabled=True, plateau_patience=3, max_iterations_per_session=10)
            spec_p = ad / "asset_spec.json"
            sp_d = json.loads(spec_p.read_text(encoding="utf-8"))
            sp_d["references"] = [{"path": str(ref_p), "view": "hero", "projection": "perspective"}]
            spec_p.write_text(json.dumps(sp_d), encoding="utf-8")
            qa_pass = ad / "renders" / "qa_report.json"
            qa_pass.parent.mkdir(parents=True)
            Image.new("RGB", (64, 64), (48, 72, 96)).save(ad / "renders" / "ref_comparison.png", format="PNG")
            qa_pass.write_text(
                json.dumps(
                    {
                        "pass": True,
                        "errors": [],
                        "warnings": [],
                        "total_tris": 5000,
                        "ref_comparison_4panel": True,
                        "reference_audit": {"silhouette_iou": 0.96, "slice_10_width_err_pct": 2.0, "plumb_line_overhang_err_pct": 1.0},
                    }
                ),
                encoding="utf-8",
            )

            # Iter 1 improves -> ITERATE; Iter 2 flat -> ITERATE; Iter 3 flat -> ITERATE; Iter 4 flat (3 in a row at 8.5!) -> HARD_PASS_PLATEAU!
            e1 = review.record_iteration_review(ad, honest_rating=8.0, summary="Baseline", defects=["Detail|minor|Minor polish|Fix"], qa_report_path=qa_pass)
            self.assertEqual(e1["verdict"], "ITERATE")
            e2 = review.record_iteration_review(ad, honest_rating=8.5, summary="Improved", defects=["Detail|minor|Minor polish|Fix"], qa_report_path=qa_pass)
            self.assertEqual(e2["verdict"], "ITERATE")
            e3 = review.record_iteration_review(ad, honest_rating=8.5, summary="Flat 2", defects=["Detail|minor|Minor polish|Fix"], qa_report_path=qa_pass)
            self.assertEqual(e3["verdict"], "ITERATE")
            e4 = review.record_iteration_review(ad, honest_rating=8.5, summary="Flat 3", defects=["Detail|minor|Minor polish|Fix"], qa_report_path=qa_pass)
            self.assertEqual(e4["verdict"], "HARD_PASS_PLATEAU")
            self.assertTrue(e4["plateau_detected"])

            ok, msg = review.verify_review_approved(ad)
            self.assertTrue(ok, msg=msg)

            # Verify hard-pass NEVER triggers when QA errors exist!
            ad_err = Path(td) / "plateau_err_asset"
            ad_err.mkdir(parents=True)
            review.set_review_config(ad_err, enabled=True, plateau_patience=3)
            qa_fail = ad_err / "renders" / "qa_report.json"
            qa_fail.parent.mkdir(parents=True)
            qa_fail.write_text(json.dumps({"pass": False, "errors": ["z-fighting: overlap"], "warnings": [], "total_tris": 5000}), encoding="utf-8")
            for _ in range(3):
                ee = review.record_iteration_review(ad_err, honest_rating=7.0, summary="Still broken", qa_report_path=qa_fail)
            self.assertEqual(ee["verdict"], "ITERATE")
            ok_err, _ = review.verify_review_approved(ad_err)
            self.assertFalse(ok_err)

    def test_per_session_10_iter_quota_and_follow_up_session_9_to_19(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "quota_asset"
            ad.mkdir(parents=True)
            ref_p = ad / "references" / "ref_01.png"
            ref_p.parent.mkdir(parents=True)
            ref_p.write_bytes(b"PNG")
            review.set_review_config(ad, enabled=True, max_iterations_per_session=10, plateau_patience=99)
            spec_p = ad / "asset_spec.json"
            sp_d = json.loads(spec_p.read_text(encoding="utf-8"))
            sp_d["references"] = [{"path": str(ref_p), "view": "hero", "projection": "perspective"}]
            spec_p.write_text(json.dumps(sp_d), encoding="utf-8")
            qa_pass = ad / "renders" / "qa_report.json"
            qa_pass.parent.mkdir(parents=True)
            Image.new("RGB", (64, 64), (48, 72, 96)).save(ad / "renders" / "ref_comparison.png", format="PNG")
            qa_pass.write_text(
                json.dumps(
                    {
                        "pass": True,
                        "errors": [],
                        "warnings": [],
                        "total_tris": 5000,
                        "ref_comparison_4panel": True,
                        "reference_audit": {"silhouette_iou": 0.96, "slice_10_width_err_pct": 2.0, "plumb_line_overhang_err_pct": 1.0},
                    }
                ),
                encoding="utf-8",
            )

            # Pass cleanly at Iteration 9 in Session #1!
            for idx in range(1, 9):
                e = review.record_iteration_review(
                    ad,
                    honest_rating=round(6.0 + idx * 0.4, 1),
                    summary=f"Iter {idx}",
                    defects=["Polish|minor|Refining|Tweak"],
                    qa_report_path=qa_pass,
                )
                self.assertEqual(e["verdict"], "ITERATE")
            e9 = review.record_iteration_review(
                ad,
                honest_rating=10.0,
                rubric_scores={"prop_craft": 10.0, "texture_fidelity": 10.0},
                summary="Approved at 9",
                qa_report_path=qa_pass,
            )
            self.assertEqual(e9["verdict"], "APPROVED")
            self.assertTrue(review.verify_review_approved(ad)[0])

            # User now requests modifications -> open Session #2 granting 10 MORE iterations (10..19)!
            s2 = review.start_new_review_session(ad, budget=10, reason="user_requested_stock_mod")
            self.assertEqual(s2["session_id"], 2)
            self.assertEqual(s2["start_iteration"], 10)
            self.assertEqual(s2["max_allowed_iteration"], 19)

            # Iterations 10..18 stay ITERATE; Iteration 19 (10th in Session #2) hits HARD_PASS_SESSION_CAP!
            for idx in range(10, 19):
                em = review.record_iteration_review(
                    ad,
                    honest_rating=round(7.0 + (idx - 10) * 0.25, 1),
                    summary=f"Mod iter {idx}",
                    defects=["Mod|minor|Tuning|Adjust"],
                    qa_report_path=qa_pass,
                )
                self.assertEqual(em["verdict"], "ITERATE")
                self.assertEqual(em["session_id"], 2)
            e19 = review.record_iteration_review(
                ad,
                honest_rating=9.4,
                summary="Mod iter 19 hits 10/session cap",
                defects=["Mod|minor|Tiny|Done"],
                qa_report_path=qa_pass,
            )
            self.assertEqual(e19["iteration"], 19)
            self.assertEqual(e19["verdict"], "HARD_PASS_SESSION_CAP")
            self.assertEqual(e19["session_iteration_index"], 10)
            self.assertTrue(review.verify_review_approved(ad)[0])

    def test_heterogeneous_multi_ref_scoring_and_core_locked_mm_diffs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "hetero_smg"
            (ad / "renders").mkdir(parents=True)
            (ad / "renders" / "ref_comparison.png").write_bytes(b"PNG")
            spec = {
                "slug": "hetero_smg",
                "kind": "weapon",
                "references": [
                    {"path": "references/ref_studio.png", "role": "canonical_studio"},
                    {"path": "references/ref_desert.jpg", "role": "hero_perspective"},
                    {"path": "references/ref_oblique_variant.jpg", "role": "alternate_variant"},
                ],
            }
            (ad / "asset_spec.json").write_text(json.dumps(spec), encoding="utf-8")

            # Canonical studio matches cleanly (0.945 core IoU), while cluttered desert/variant refs are ~0.82:
            # Must NOT trap the whole asset at 7.0/10!
            qa_rep = {
                "pass": True,
                "errors": [],
                "warnings": [],
                "total_tris": 26956,
                "reference_audit": {
                    "count": 3,
                    "min_iou": 0.81,
                    "max_slice_10_err_pct": 14.5,
                    "per_ref": [
                        {
                            "ref_path": "references/ref_studio.png",
                            "role": "canonical_studio",
                            "segmentation_mode": "studio_backdrop",
                            "silhouette_iou": 0.938,
                            "core_locked_iou": 0.946,
                            "slice_10_width_err_pct": 4.8,
                            "plumb_line_overhang_err_pct": 1.4,
                        },
                        {
                            "ref_path": "references/ref_desert.jpg",
                            "role": "hero_perspective",
                            "segmentation_mode": "outdoor_perspective",
                            "silhouette_iou": 0.81,
                            "core_locked_iou": 0.86,
                            "slice_10_width_err_pct": 14.5,
                            "plumb_line_overhang_err_pct": 5.2,
                        },
                        {
                            "ref_path": "references/ref_oblique_variant.jpg",
                            "role": "alternate_variant",
                            "segmentation_mode": "subject_segmented",
                            "silhouette_iou": 0.82,
                            "core_locked_iou": 0.85,
                            "slice_10_width_err_pct": 12.1,
                            "plumb_line_overhang_err_pct": 4.9,
                        },
                    ],
                },
            }
            scored = review.score_qa_report(qa_rep, asset_dir=ad)
            self.assertEqual(scored["rating_cap"], 10.0)

            # Verify `compute_core_locked_part_diffs` measures exact millimeter protrusion using receiver+grip landmarks
            ref_m = np.zeros((220, 420), dtype=bool)
            mod_m = np.zeros((220, 420), dtype=bool)
            # Ref: horizontal receiver `[50..350]` (300 px = 600 mm -> 0.5 px/mm) + grip `[120..150]` + mag `[200..226]`
            ref_m[60:115, 50:350] = True
            ref_m[115:185, 120:150] = True
            ref_m[115:195, 200:226] = True
            # Model: same core shifted right +4 px, PLUS front muzzle extended +12 px (+24 mm) longer!
            mod_m[60:115, 54:366] = True
            mod_m[115:185, 124:154] = True
            mod_m[115:195, 204:230] = True
            diff = ref_audit.compute_core_locked_part_diffs(ref_m, mod_m, ref_length_mm=600.0, facing_right=True)
            self.assertGreater(diff["core_locked_iou"], 0.92)
            self.assertIsNotNone(diff["part_diffs_mm"])
            self.assertGreater(diff["part_diffs_mm"]["front"], 18.0)

    def test_roblox_verify_camera_rig_generation(self) -> None:
        fov = roblox_verify.lens_mm_to_roblox_vfov_deg(85.0, sensor_h_mm=24.0)
        self.assertGreater(fov, 10.0)
        self.assertLess(fov, 30.0)
        pose = roblox_verify.compute_roblox_camera_pose((-0.03, -0.35, -0.15), (0.03, 0.35, 0.12), lens_mm=85.0, azimuth_deg=90.0)
        self.assertEqual(pose["lens_mm"], 85.0)
        self.assertEqual(len(pose["eye_studs"]), 3)
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "rb_smg"
            ad.mkdir(parents=True)
            spec_p = ad / "asset_spec.json"
            spec = {
                "slug": "rb_smg",
                "title": "RB SMG",
                "references": [
                    {"path": "references/ref_01.png", "view": "side_profile", "width_px": 1200, "height_px": 600, "camera": {"lens_mm": 85.0, "azimuth_deg": 90.0, "elevation_deg": 0.0, "distance_scale": 1.15}}
                ],
            }
            spec_p.write_text(json.dumps(spec), encoding="utf-8")
            out_luau = ad / "roblox" / "RB_VerifyCam.luau"
            res_p = roblox_verify.generate_roblox_verify_luau(
                spec_p, (-0.03, -0.35, -0.15), (0.03, 0.35, 0.12), out_luau, model_name="RB_SMG"
            )
            self.assertTrue(Path(res_p).is_file())
            txt = out_luau.read_text(encoding="utf-8")
            self.assertIn("FieldOfView", txt)
            self.assertIn("CFrame.lookAt", txt)

    def test_3d_asset_normal_verification_catches_flat_box_and_caps_review(self) -> None:
        # Synthesize a curved cylindrical weapon barrel/body OpenGL normal map (reference NB3 target)
        h, w = 220, 480
        ref_nrm = np.full((h, w, 3), [128, 128, 255], dtype=np.uint8)
        y0, y1, x0, x1 = 60, 140, 60, 420
        yy = np.linspace(0.82, -0.82, y1 - y0, dtype=np.float32)[:, None]
        ny_c = np.broadcast_to(yy, (y1 - y0, x1 - x0))
        nz_c = np.sqrt(np.clip(1.0 - ny_c * ny_c, 0.01, 1.0))
        ref_nrm[y0:y1, x0:x1, 0] = 128
        ref_nrm[y0:y1, x0:x1, 1] = np.clip((ny_c * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        ref_nrm[y0:y1, x0:x1, 2] = np.clip((nz_c * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)

        # Case A: True 3D curved mesh camera-space normal RGBA (matches cylindrical curvature)
        mod_good = np.zeros((h, w, 4), dtype=np.uint8)
        mod_good[y0:y1, x0:x1, :3] = ref_nrm[y0:y1, x0:x1]
        mod_good[y0:y1, x0:x1, 3] = 255

        # Case B: Flat-box 3D mesh with 100% IDENTICAL 2D silhouette, but flat #8080FF normal!
        mod_box = np.zeros((h, w, 4), dtype=np.uint8)
        mod_box[y0:y1, x0:x1, :3] = [128, 128, 255]
        mod_box[y0:y1, x0:x1, 3] = 255

        res_good = ref_audit.compute_normal_verification_metrics(ref_nrm, mod_good, kind="weapon", facing_right=True)
        self.assertTrue(res_good["available"])
        self.assertTrue(res_good["pass_3d_form"])
        self.assertFalse(res_good["flat_box_defect"])
        self.assertLess(res_good["normal_mean_angular_err_deg"], 5.0)
        self.assertGreater(res_good["normal_cosine_sim"], 0.98)

        res_box = ref_audit.compute_normal_verification_metrics(ref_nrm, mod_box, kind="weapon", facing_right=True)
        self.assertTrue(res_box["available"])
        self.assertFalse(res_box["pass_3d_form"])
        self.assertTrue(res_box["flat_box_defect"])
        self.assertEqual(res_box["curved_coverage_ratio"], 0.0)
        self.assertGreater(res_box["normal_mean_angular_err_deg"], 25.0)
        self.assertTrue(any("flat_planar" in h_txt for h_txt in res_box["mismatch_hints"]))

        # Verify 4-panel 3D Asset Normal Comparison strip composes cleanly
        sheet = ref_audit.compose_4panel_normal_diff(ref_nrm, mod_box, res_box, title="TEST FLAT BOX")
        self.assertIsNotNone(sheet)

        # Verify `review._evaluate_reference_fidelity_cap` caps a flat-box 3D asset <= 7.0 EVEN WHEN 2D silhouette IoU=0.98!
        spec_doc = {"kind": "weapon", "references": [{"path": "ref_01.png", "role": "canonical_studio"}]}
        qa_flat = {
            "ref_comparison_4panel": True,
            "reference_audit": {
                "silhouette_iou": 0.98,
                "slice_10_width_err_pct": 1.5,
                "plumb_line_overhang_err_pct": 0.5,
                "normal_surface_audit": {
                    "count": 1,
                    "mean_angular_err_deg": res_box["normal_mean_angular_err_deg"],
                    "mean_cosine_sim": res_box["normal_cosine_sim"],
                    "min_curved_coverage_ratio": 0.0,
                    "any_flat_box_defect": True,
                },
            },
        }
        cap_flat, reason_flat, _ = review._evaluate_reference_fidelity_cap(qa_flat, spec_doc)
        self.assertLessEqual(cap_flat, 7.0)
        self.assertIn("flat_box_defect=True", reason_flat)

        qa_good = {
            "ref_comparison_4panel": True,
            "reference_audit": {
                "silhouette_iou": 0.98,
                "slice_10_width_err_pct": 1.5,
                "plumb_line_overhang_err_pct": 0.5,
                "normal_surface_audit": {
                    "count": 1,
                    "mean_angular_err_deg": res_good["normal_mean_angular_err_deg"],
                    "mean_cosine_sim": res_good["normal_cosine_sim"],
                    "min_curved_coverage_ratio": 1.0,
                    "any_flat_box_defect": False,
                },
            },
        }
        cap_good, reason_good, _ = review._evaluate_reference_fidelity_cap(qa_good, spec_doc)
        self.assertEqual(cap_good, 10.0)
        self.assertEqual(reason_good, "")

    def test_vflib_weapons_rounded_sculpted_primitives_and_material_sharp_presets(self) -> None:
        import inspect

        # 1. Per-material crease angle presets (`MATERIAL_SHARP_DEG` + `resolve_sharp_deg`) — ALL strictly < 38deg smooth-kink limit!
        self.assertEqual(weapons.resolve_sharp_deg(material_class="cnc_billet"), 28.0)
        self.assertEqual(weapons.resolve_sharp_deg(material_class="forged_cast"), 33.0)
        self.assertEqual(weapons.resolve_sharp_deg(material_class="turned_cylinder"), 36.0)
        self.assertEqual(weapons.resolve_sharp_deg(material_class="polymer_molded"), 37.0)
        self.assertEqual(weapons.resolve_sharp_deg(material_class="rubber_pad"), 37.5)
        for cls_k, deg_v in weapons.MATERIAL_SHARP_DEG.items():
            self.assertLess(deg_v, 38.0, msg=f"MATERIAL_SHARP_DEG[{cls_k!r}]={deg_v} must stay < 38deg topology-hygiene smooth_kink limit")
        # Explicit sharp_deg overrides material_class cleanly; omitted falls back to 34.0
        self.assertEqual(weapons.resolve_sharp_deg(material_class="polymer_molded", sharp_deg=32.0), 32.0)
        self.assertEqual(weapons.resolve_sharp_deg(), 34.0)
        with self.assertRaises(ValueError):
            weapons.resolve_sharp_deg(material_class="unknown_material")

        # 2. Pure-Python 2D rounded profiles guarantee even vertex counts & smooth corner turning angles
        rect = weapons.rounded_rect_ring_2d(0.0, 0.0, 0.040, 0.020, 0.004, corner_segs=3)
        self.assertEqual(len(rect), 16)
        self.assertEqual(len(rect) % 2, 0)

        square = [(-0.02, -0.02), (0.02, -0.02), (0.02, 0.02), (-0.02, 0.02)]
        filleted = weapons.rounded_profile_ring_2d(square, radius=0.004, segs_per_corner=2, ensure_even=True)
        self.assertGreaterEqual(len(filleted), 12)
        self.assertEqual(len(filleted) % 2, 0)
        # Turning angle at every fillet vertex must stay well below 46 deg (so smooth normals wrap instead of breaking at 90 deg!)
        import math
        for i in range(len(filleted)):
            a = filleted[(i - 1) % len(filleted)]
            b = filleted[i]
            c = filleted[(i + 1) % len(filleted)]
            v1 = (b[0] - a[0], b[1] - a[1])
            v2 = (c[0] - b[0], c[1] - b[1])
            l1 = math.hypot(*v1)
            l2 = math.hypot(*v2)
            cos_t = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / max(1e-12, l1 * l2)))
            turn_deg = math.degrees(math.acos(cos_t))
            self.assertLessEqual(turn_deg, 46.0)

        # 3. Anti-squarey defaults on existing & new pure-quad weapon primitives
        grip_sig = inspect.signature(weapons.add_quad_ergonomic_grip)
        self.assertEqual(grip_sig.parameters["superellipse_p"].default, 2.0)
        self.assertGreaterEqual(grip_sig.parameters["segs"].default, 24)
        self.assertIn("front_pinch", grip_sig.parameters)
        self.assertIn("rear_swell", grip_sig.parameters)

        box_sig = inspect.signature(weapons.add_quad_box_bm)
        self.assertEqual(box_sig.parameters["bevel_segs"].default, 2)
        clamp_sig = inspect.signature(weapons.add_quad_picatinny_clamp)
        self.assertEqual(clamp_sig.parameters["bevel_segs"].default, 2)

        hg_sig = inspect.signature(weapons.add_perforated_octagonal_handguard)
        self.assertIn("lower_chamfer", hg_sig.parameters)
        self.assertIn("slot_countersink", hg_sig.parameters)

        fin_sig = inspect.signature(weapons.finalize_quad_weapon_part)
        self.assertIn("material_class", fin_sig.parameters)

        for sym in (
            "add_quad_loft_rings",
            "add_quad_arch_loft_y",
            "add_quad_beveled_strut_yz",
            "add_quad_revolve_axis",
            "add_quad_cup_revolve",
            "add_quad_buttpad_fluted",
            "add_quad_milled_wall_yz",
            "add_quad_recessed_chevron_grooves_yz",
            "add_quad_stadium_collar_yz",
            "add_quad_milled_pad_yz",
        ):
            self.assertTrue(callable(getattr(weapons, sym, None)), msg=f"vflib.weapons missing {sym}")

        # Verify pure-Python ray-projection contour mapping for CNC milled pockets
        sq_poly = weapons.rounded_rect_ring_2d(0.10, 0.0, 0.04, 0.02, 0.004, corner_segs=3)
        hit = weapons._ray_intersect_closed_poly_2d((0.10, 0.0), (0.20, 0.0), sq_poly)
        self.assertAlmostEqual(hit[0], 0.12, places=4)
        self.assertAlmostEqual(hit[1], 0.0, places=4)

        # 4. Skill & AGENTS.md sync verify Dual-Quality Mandate (CNC cut-ins + roundness on Iter 1)
        skill_txt = (REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-weapons-firearms" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            "MATERIAL_SHARP_DEG",
            "add_quad_arch_loft_y",
            "add_quad_cup_revolve",
            "add_quad_buttpad_fluted",
            "add_quad_milled_wall_yz",
            "add_quad_recessed_chevron_grooves_yz",
            "add_quad_stadium_collar_yz",
            "add_quad_milled_pad_yz",
            "bevel_segs=2",
        ):
            self.assertIn(tok, skill_txt)
        a_root = (REPO_ROOT / "AGENTS.md").read_bytes()
        a_plug = (REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md").read_bytes()
        self.assertEqual(a_root, a_plug, "AGENTS.md and plugins/velum-forge/rules/AGENTS.md must stay byte-identical")

    def test_weapon_part_presets_non_copy_paste_and_first_try_guardrails(self) -> None:
        import ast
        import inspect
        from velum_forge import cli, generator
        from velum_forge.genres import weapon_part_presets as wpp

        # 1. All 12 non-copy-paste Weapon Part Presets validate cleanly against MATERIAL_SHARP_DEG (< 38 deg)
        self.assertEqual(len(wpp.WEAPON_PART_PRESETS), 12)
        self.assertIn("NEVER copy-paste", wpp.NON_COPY_PASTE_DIRECTIVE)
        for pid, preset in wpp.WEAPON_PART_PRESETS.items():
            self.assertEqual(preset.part_id, pid)
            self.assertIn(preset.material_class, weapons.MATERIAL_SHARP_DEG)
            self.assertEqual(preset.sharp_deg, weapons.MATERIAL_SHARP_DEG[preset.material_class])
            self.assertLess(preset.sharp_deg, 38.0)
            self.assertTrue(preset.reference_reading_rules)
            self.assertTrue(preset.topology_strategy)
            self.assertTrue(preset.recommended_primitives)
            self.assertTrue(preset.clearance_rules)
            self.assertTrue(preset.anti_pitfalls)

        # 2. All 5 weapon subcategories resolve cleanly to tailored preset subsets
        expected_subs = ("smg_pdw", "rifle_carbine", "pistol_handgun", "shotgun_heavy", "melee_blade")
        for sub in expected_subs:
            sub_map = wpp.get_weapon_part_presets(sub)
            self.assertTrue(sub_map, msg=f"Subcategory {sub} returned empty presets")
        self.assertEqual(list(wpp.get_weapon_part_presets("melee_blade").keys()), ["melee_blade_and_hilt"])
        pistol_keys = set(wpp.get_weapon_part_presets("pistol_handgun").keys())
        self.assertIn("upper_receiver", pistol_keys)
        self.assertNotIn("stock_and_brace", pistol_keys)
        self.assertNotIn("handguard_forend", pistol_keys)

        md_compact = wpp.render_weapon_part_guides_markdown("rifle_carbine", compact=True)
        md_full = wpp.render_weapon_part_guides_markdown("rifle_carbine", compact=False)
        self.assertIn("NEVER copy-paste", md_compact)
        self.assertIn("upper_receiver", md_compact)
        self.assertIn("stock_and_brace", md_full)

        # Reference playbook doc covers all 12 part families
        ref_md = (
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-weapons-firearms" / "references" / "weapon-part-presets.md"
        )
        self.assertTrue(ref_md.is_file(), "Missing weapon-part-presets.md reference playbook")
        ref_txt = ref_md.read_text(encoding="utf-8")
        for pid in wpp.WEAPON_PART_PRESETS:
            self.assertIn(pid, ref_txt)

        # 3. Stage 0 brief & AI handoff prompt auto-wire weapon part presets + save_blend_framed
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "test_carbine"
            ad.mkdir(parents=True)
            (ad / "asset_spec.json").write_text(
                json.dumps({"slug": "test_carbine", "title": "Test Carbine", "kind": "weapon", "subcategory": "rifle_carbine"}),
                encoding="utf-8",
            )
            brf = brief.build_asset_brief(ad, kind="weapon", subcategory="rifle_carbine", run_ref_analysis=False)
            self.assertIn("weapon_part_presets", brf)
            self.assertEqual(brf["weapon_part_presets"]["subcategory"], "rifle_carbine")
            self.assertIn("upper_receiver", brf["weapon_part_presets"]["presets"])
            prop_txt = (ad / "PROPORTION_SHEET.md").read_text(encoding="utf-8")
            self.assertIn("Weapon Part Engineering Presets", prop_txt)
            self.assertIn("NEVER copy-paste", prop_txt)

            handoff = generator.build_agent_handoff_prompt(ad)
            self.assertIn("NON-COPY-PASTE PLAYBOOK", handoff)
            self.assertIn("save_blend_framed", handoff)
            self.assertIn("weapons", handoff)

        # 4. First-try clearance contract + tier-bound segment helpers + buttpad corner_segs=5
        self.assertGreaterEqual(weapons.CLEARANCE_CONTRACT_M["same_facing_min_m"], 0.0012)
        self.assertGreaterEqual(weapons.CLEARANCE_CONTRACT_M["anti_parallel_min_m"], 0.0007)
        self.assertGreaterEqual(weapons.CLEARANCE_CONTRACT_M["pictogram_margin_m"], 0.0040)

        for t_name, exp_segs, exp_c in (("low", 8, 1), ("standard", 16, 3), ("high", 24, 5), ("ultra", 32, 7)):
            self.assertEqual(weapons.tier_segs(tier_name=t_name), exp_segs)
            self.assertEqual(weapons.tier_corner_segs(tier_name=t_name), exp_c)
            self.assertEqual(4 * (exp_c + 1), exp_segs)
        # Hardcoding segs=28 on `high` tier MUST clamp down cleanly to hero_segs=24!
        self.assertEqual(weapons.tier_segs(28, tier_name="high"), 24)
        self.assertEqual(weapons.tier_segs(8, tier_name="high"), 16)

        butt_sig = inspect.signature(weapons.add_quad_buttpad_fluted)
        self.assertEqual(butt_sig.parameters["corner_segs"].default, 5)

        # 5. `vflib.core.save_blend_framed` exists cleanly (AST check since core.py imports bpy)
        core_ast = ast.parse((REPO_ROOT / "engine" / "blender" / "vflib" / "core.py").read_text(encoding="utf-8"))
        core_defs = {n.name for n in core_ast.body if isinstance(n, ast.FunctionDef)}
        self.assertIn("save_blend_framed", core_defs)
        self.assertIn("frame_all_viewports", core_defs)

        # 6. CLI `vforge qa <dir>` directory auto-resolution
        with tempfile.TemporaryDirectory() as td:
            d1 = Path(td) / "my_smg"
            d1.mkdir()
            (d1 / "asset_spec.json").write_text(json.dumps({"slug": "my_smg"}), encoding="utf-8")
            (d1 / "my_smg_baked.blend").write_bytes(b"BLENDER")
            (d1 / "my_smg.blend").write_bytes(b"BLENDER")
            self.assertEqual(cli._resolve_qa_input_path(d1), (d1 / "my_smg.blend").resolve())

            d2 = Path(td) / "script_only"
            d2.mkdir()
            (d2 / "build_script_only.py").write_text("# test\n", encoding="utf-8")
            self.assertEqual(cli._resolve_qa_input_path(d2), (d2 / "build_script_only.py").resolve())

            d_empty = Path(td) / "empty_dir"
            d_empty.mkdir()
            with self.assertRaises(FileNotFoundError):
                cli._resolve_qa_input_path(d_empty)

        # 7. Standalone showcase script guards against missing `--blend`
        showcase_src = (REPO_ROOT / "examples" / "cmp9_smg" / "render_modular_showcase.py").read_text(encoding="utf-8")
        self.assertIn("Auto-opened", showcase_src)
        self.assertIn("return 0 if all_ok else 1", showcase_src)


if __name__ == "__main__":
    unittest.main()
