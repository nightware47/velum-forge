"""Unit tests for Velum Forge v2.4 Universal First-Try Fidelity Upgrades.

Verifies all general-purpose non-copy-paste methods added from the deep conversation audit:
- Stage 0 calibrated millimeter silhouette scanner (`extract_calibrated_profile_table`)
- Quantitative 3D bevel slope angle extraction (`analyze_part_normal_geometry`)
- Cross-reference Variant Option Matrix (`reconcile_cross_reference_variants`)
- Global cross-seam phase-locked Picatinny rail lattice (`compute_split_rail_phase_origin`, `picatinny_lug_spans`)
- Anti-regression per-part & 3D curvature iteration diff (`compute_iteration_part_diff`)
- Unmapped-variant distortion hint in `compute_pixel_verification_metrics`
- Byte-identical `AGENTS.md` <-> `plugins/velum-forge/rules/AGENTS.md` parity
"""
from __future__ import annotations

import hashlib
import importlib.util
import math
import sys
import unittest
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import brief, review


def _load_pure_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ref_audit = _load_pure_module("vf_ref_audit_pure", REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py")
weapons = _load_pure_module("vf_weapons_pure", REPO_ROOT / "engine" / "blender" / "vflib" / "weapons.py")


class TestUniversalV24Upgrades(unittest.TestCase):
    def test_calibrated_profile_table_millimeters(self) -> None:
        # 200x100 synthetic mask: stepped silhouette (taller on left, lower on right)
        mask = np.zeros((120, 240), dtype=bool)
        mask[10:110, 20:120] = True   # Left half: full 100px tall
        mask[40:90, 120:220] = True   # Right half: 50px tall centered
        bbox = (20, 10, 220, 110)     # 200x100 px -> aspect 2.0

        tab = brief.extract_calibrated_profile_table(
            mask, bbox, target_span_m=0.800, n_cols=10, n_rows=10, facing_right=True
        )
        self.assertTrue(tab["available"])
        self.assertAlmostEqual(tab["width_mm"], 800.0, places=1)
        self.assertAlmostEqual(tab["height_mm"], 400.0, places=1)
        self.assertAlmostEqual(tab["px_per_mm"], 0.25, places=3)
        self.assertEqual(len(tab["columns"]), 10)
        self.assertEqual(len(tab["rows"]), 10)
        # Left column (u ~ 0.05) spans 0..400mm; right column (u ~ 0.95) spans ~80..280mm
        self.assertAlmostEqual(tab["columns"][0]["height_mm"], 400.0, delta=8.0)
        self.assertAlmostEqual(tab["columns"][-1]["height_mm"], 200.0, delta=8.0)

    def test_normal_bevel_slope_angles_decoded(self) -> None:
        # Construct synthetic 90x60 OpenGL normal map with +45deg upper chamfer, flat center wall, -33deg lower bevel
        h, w = 90, 60
        mask = np.ones((h, w), dtype=bool)
        nrm = np.zeros((h, w, 3), dtype=np.uint8)

        def _enc(nx: float, ny: float, nz: float) -> tuple[int, int, int]:
            l = math.sqrt(nx * nx + ny * ny + nz * nz)
            return (
                int(round(((nx / l) * 0.5 + 0.5) * 255)),
                int(round(((ny / l) * 0.5 + 0.5) * 255)),
                int(round(((nz / l) * 0.5 + 0.5) * 255)),
            )

        up_ang = math.radians(45.0)
        dn_ang = math.radians(-33.0)
        nrm[:24, :] = _enc(0.0, math.sin(up_ang), math.cos(up_ang))
        nrm[24:66, :] = _enc(0.0, 0.0, 1.0)
        nrm[66:, :] = _enc(0.0, math.sin(dn_ang), math.cos(dn_ang))

        geo = brief.analyze_part_normal_geometry(nrm, mask)
        self.assertEqual(geo["surface_form"], "beveled_faceted")
        self.assertIsNotNone(geo["upper_bevel_deg"])
        self.assertIsNotNone(geo["lower_bevel_deg"])
        self.assertAlmostEqual(geo["upper_bevel_deg"], 45.0, delta=2.0)
        self.assertAlmostEqual(geo["lower_bevel_deg"], -33.0, delta=2.0)
        self.assertGreater(geo["curved_area_pct"], 40.0)
        self.assertIn("single-shell", geo["section_hint"].lower())

    def test_cross_ref_variant_option_matrix(self) -> None:
        refs = [
            {
                "source": "/tmp/ref_a_studio.jpg",
                "segmentation_mode": "studio_backdrop",
                "subject_aspect_w_over_h": 1.85,
                "profile_signature": {"has_top_optic": True, "optic_x_norm": 0.48, "has_rear_stock": True, "has_foregrip": False},
                "part_breakdown": [
                    {"part_id": "core_body", "present": True, "bbox_norm": [0.3, 0.2, 0.7, 0.6], "normal_geometry": {"surface_form": "flat_planar"}},
                    {"part_id": "optic_top_rail", "present": True, "bbox_norm": [0.42, 0.02, 0.56, 0.20], "normal_geometry": {"surface_form": "horizontal_cylinder"}},
                    {"part_id": "foregrip", "present": False, "bbox_norm": [0.6, 0.5, 0.8, 0.8], "normal_geometry": {"surface_form": "unknown"}},
                ],
            },
            {
                "source": "/tmp/ref_b_studio.jpg",
                "segmentation_mode": "studio_backdrop",
                "subject_aspect_w_over_h": 2.05,
                "profile_signature": {"has_top_optic": True, "optic_x_norm": 0.56, "has_rear_stock": True, "has_foregrip": True},
                "part_breakdown": [
                    {"part_id": "core_body", "present": True, "bbox_norm": [0.3, 0.2, 0.7, 0.6], "normal_geometry": {"surface_form": "flat_planar"}},
                    {"part_id": "optic_top_rail", "present": True, "bbox_norm": [0.48, 0.02, 0.68, 0.14], "normal_geometry": {"surface_form": "beveled_faceted"}},
                    {"part_id": "foregrip", "present": True, "bbox_norm": [0.62, 0.50, 0.76, 0.86], "normal_geometry": {"surface_form": "vertical_curved_ergonomic"}},
                ],
            },
        ]
        recon = brief.reconcile_cross_reference_variants(refs, kind="weapon")
        vmat = recon["variant_option_matrix"]
        self.assertIn("core_body", vmat["invariant_core_zones"])
        self.assertIn("optic_top_rail", vmat["varying_slots"])
        self.assertIn("foregrip", vmat["varying_slots"])
        self.assertEqual(vmat["varying_slots"]["foregrip"]["status"], "optional_attachment")
        self.assertEqual(vmat["varying_slots"]["optic_top_rail"]["status"], "variant_option")

    def test_split_rail_global_phase_lock_zero_drift(self) -> None:
        split_y = 0.1960
        pitch = 0.010
        lug_len = 0.00475
        orig = weapons.compute_split_rail_phase_origin(split_y, pitch=pitch, lug_len=lug_len)

        upper_lugs = weapons.picatinny_lug_spans(
            -0.004, split_y - 0.0003, pitch=pitch, lug_len=lug_len, phase_origin_y=orig
        )
        hg_lugs = weapons.picatinny_lug_spans(
            split_y + 0.0003, 0.376, pitch=pitch, lug_len=lug_len, phase_origin_y=orig
        )
        self.assertGreater(len(upper_lugs), 15)
        self.assertGreater(len(hg_lugs), 15)

        # Verify exact 10.000 mm lug-to-lug pitch across the split plane!
        last_upper = upper_lugs[-1]
        first_hg = hg_lugs[0]
        cross_pitch = first_hg[0] - last_upper[0]
        cross_valley = first_hg[0] - last_upper[1]
        self.assertAlmostEqual(cross_pitch, pitch, places=5)
        self.assertAlmostEqual(cross_valley, pitch - lug_len, places=5)
        # Verify split_y lies at the exact midpoint of the cross-seam valley!
        self.assertAlmostEqual(0.5 * (last_upper[1] + first_hg[0]), split_y, places=5)

    def test_iteration_part_diff_catches_detail_and_curvature_regression(self) -> None:
        prev_qa = {
            "objects": {
                "LowerReceiver": {"tris": 2400},
                "PistolGrip": {"tris": 1800},
            },
            "reference_audit": {
                "canonical_min_iou": 0.91,
                "normal_surface_audit": {"count": 1, "min_curved_coverage_ratio": 0.78},
            },
        }
        curr_qa_regressed = {
            "objects": {
                "LowerReceiver": {"tris": 2420},
                "PistolGrip": {"tris": 1100},  # -38.9% detail regression!
            },
            "reference_audit": {
                "canonical_min_iou": 0.90,
                "normal_surface_audit": {"count": 1, "min_curved_coverage_ratio": 0.62},  # -0.16 curvature regression!
            },
        }
        diff = review.compute_iteration_part_diff(prev_qa, curr_qa_regressed)
        self.assertFalse(diff["ok"])
        self.assertTrue(any("PistolGrip" in r for r in diff["regressions"]))
        self.assertTrue(any("CURVATURE REGRESSION" in r for r in diff["regressions"]))

        curr_qa_improved = {
            "objects": {
                "LowerReceiver": {"tris": 2500},
                "PistolGrip": {"tris": 2100},
            },
            "reference_audit": {
                "canonical_min_iou": 0.94,
                "normal_surface_audit": {"count": 1, "min_curved_coverage_ratio": 0.85},
            },
        }
        diff_ok = review.compute_iteration_part_diff(prev_qa, curr_qa_improved)
        self.assertTrue(diff_ok["ok"])
        self.assertGreaterEqual(len(diff_ok["improvements"]), 2)

    def test_ref_audit_emits_variant_mismatch_hint_on_aspect_delta(self) -> None:
        # Reference is wide (200x60), model render is narrow (120x60) -> aspect error ~40%
        ref = np.full((120, 240, 4), (255, 255, 255, 255), dtype=np.uint8)
        ref[30:90, 20:220] = (30, 30, 35, 255)
        mod = np.zeros((120, 240, 4), dtype=np.uint8)
        mod[30:90, 60:180] = (40, 40, 45, 255)
        m = ref_audit.compute_pixel_verification_metrics(ref, mod, ref_length_mm=650.0, facing_right=True)
        self.assertGreater(m["aspect_ratio_err_pct"], 5.0)
        self.assertIn("NEVER squish", m["variant_mismatch_hint"])

    def test_v25_zero_daylight_seam_contract_and_gates_wired(self) -> None:
        # 1. compute_flush_split_seam_bounds defaults to EXACT 0.0000 mm outer contact + recessed conical caps + interlock!
        qf_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py").read_text(encoding="utf-8")
        self.assertIn("parting_gap_m: float = 0.0", qf_src)
        self.assertIn("recessed_cap_m: float = 0.0020", qf_src)
        self.assertIn("interlock_overlap_m: float = 0.0040", qf_src)

        # 2. Universal 3D BVH through-seam light-leak audit & multi-height contour slicing wired in integrity.py & qa_check.py
        int_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py").read_text(encoding="utf-8")
        self.assertIn("def audit_through_seam_light_leaks(", int_src)
        self.assertIn("SEAM AIR-SLIT GAP", int_src)
        self.assertIn("MATING CROSS-SECTION CONTOUR STEP", int_src)
        self.assertIn("max_contour_step_m: float = 0.0008", int_src)
        self.assertIn("contour_slices: int = 32", int_src)
        self.assertIn("max_spine_gap_m: float = 0.00015", int_src)
        self.assertIn("max_outer_seam_gap_m: float = 0.00015", int_src)

        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        self.assertIn("audit_through_seam_light_leaks(", qa_src)
        self.assertIn("seam-light-leak-audit", qa_src)

        # 3. Orthographic Backlit Seam Audit & Underside Seam Clay Macro wired in qa_pipeline.py
        pipe_src = (REPO_ROOT / "engine" / "blender" / "qa_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("ORTHO BACKLIT SEAM AUDIT", pipe_src)
        self.assertIn("UNDERSIDE SEAM CLAY MACRO", pipe_src)

        # 4. Recessed conical end-caps supported in vflib/weapons.py
        wp_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "weapons.py").read_text(encoding="utf-8")
        self.assertIn("recessed_front_cap_m", wp_src)
        self.assertIn("recessed_rear_cap_m", wp_src)
        self.assertIn("recessed_seam_caps", wp_src)

    def test_agents_md_byte_identical_parity(self) -> None:
        root_md = REPO_ROOT / "AGENTS.md"
        plug_md = REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md"
        self.assertTrue(root_md.is_file())
        self.assertTrue(plug_md.is_file())
        h1 = hashlib.sha256(root_md.read_bytes()).hexdigest()
        h2 = hashlib.sha256(plug_md.read_bytes()).hexdigest()
        self.assertEqual(h1, h2, "AGENTS.md and plugins/velum-forge/rules/AGENTS.md must stay byte-identical!")


if __name__ == "__main__":
    unittest.main()
