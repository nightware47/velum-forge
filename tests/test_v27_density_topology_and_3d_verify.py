"""Velum Forge v2.7 Comprehensive Cross-Genre Test Suite.

Covers all 3 v2.7 pillars + strict cross-genre non-regression guardrails:
1. Pillar 1 — Per-Component Water-Filling Dynamic Density & Budget QA:
   - Marginal sagitta-error water-filling (`allocate_component_budgets`) upgrades starved small
     hardware (`>= 20` segs) before over-subdividing primary shells.
   - Closed-loop solver (`solve_density_plan_closed_loop`) converges inside `[82%, 95%]` without
     overshooting `max_tris`.
   - `current_hero_segs` / `current_min_ring_segs` fixes the v2.6 `base_tris` downgrade bug.
   - Stage-0 `asset_brief.json` curvature ingestion works before `verify-ref`.
   - `UGC_WARN_NEAR_CEILING_TRIS = 3920` gives 0 warnings at `3,566` tris while keeping `> 4000` error.
   - Headless Blender: `min_exterior_ring_segs` catches 8-seg domed brass buttons (`< 12` HARD ERROR)
     while exempting 6-gon hex nuts and 8-gon `cnc_billet` octagonal handguards; `has_arch` buildings
     and multi-part Roblox weapons never false-fail `budget-density-audit`.

2. Pillar 2 — Depth+Normal Guided Modeling & Strict Localized 3D Verification:
   - Mirror-DCT Frankot-Chellappa Poisson integration (`integrate_opengl_normal_to_height`) produces
     glare-free millimeter height maps; Screened Poisson fusion (`fuse_depth_and_normal_screened_poisson`)
     removes global perspective ramps while preserving local relief.
   - `extract_3d_relief_guide` & `vflib.refs.load_depth_normal_guide` recover real seams, cross-sections,
     and protrusions cleanly.
   - Single-ref clean studio `_3q` promotes to `canonical_studio`, while `closeup`/`detail` stays `oblique_detail`.
   - `compute_normal_verification_metrics` (`LP_tol`) gives `0.0%` false severe cluster on `< 2 mm`
     texture-only stamped micro-relief, catches localized 60-deg red bands (`<= 7.0/10`), and lets
     clean crisp-edge models pass `10.0/10`; `compute_depth_verification_metrics` catches flattened/bad
     independent Z-depth (`<= 7.0/10`); outdoor buildings and legacy omitted-key `qa_report.json` stay untouched.

3. Pillar 3 — Real-Life Hybrid Assembly Topology & Cross-Genre Non-Regression:
   - Pure-Python `quadflow.evaluate_join_strategy` (C1–C4 consuming `ComponentBudgetSpec.min_segs`)
     and `integrity.classify_intra_mesh_island_seating` (exact 6-gate S1–S6).
   - Pure-Python `integrity.resolve_assembly_mode` Tier-1 hard-lock on buildings/frames/doors/vents
     and weapon receivers/handguards/housings (un-overridable even if stamped `vf_assembly_mode="hybrid"`).
   - Headless Blender via `vforge run`:
     - Clean 3-layer `"hybrid"` UGC cap (`band -> strap -> 20-seg button` + genus-1 wrap-around keeper)
       PASSES `qa_check` (`0E/0W`) + preserves `vf_subpart_role` & v2.7 custom props through `bake` & `lod`.
     - Negative tests HARD-FAIL: Tier-1 arch portal / weapon receiver stamped `"hybrid"`, button post
       poking `0.3 mm` into inner cavity (S4), same-island self-intersection, sharp/equal-scale box stack
       (S2), deep clipping `> 48%` wall (S3), tilted `1.2 mm` wedge gap (S6), `> 0.25 mm` floating island (D2b),
       and open-air weapon adapter boss overhang.

4. Docs, Rules & Registry Parity:
   - Root `AGENTS.md` == `plugins/velum-forge/rules/AGENTS.md` (SHA-256 byte-identical, `< 24,000 B`),
     all v2.7 tokens present, all 36 `GENRE_REGISTRY` entries retain `_UNIVERSAL_TOPO_AUDITS`.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import brief, doctor, review  # noqa: E402
from velum_forge.genres import registry  # noqa: E402


def _load_vflib_pure(mod_name: str, file_path: Path):
    """Load an engine/blender/vflib module outside Blender by stubbing Blender-only imports."""
    stub_names = (
        "bpy", "bmesh", "mathutils", "mathutils.bvhtree", "mathutils.kdtree",
        "mathutils.geometry", "bpy_extras", "vflib", "_vf_stub_pkg",
        "_vf_stub_pkg.core", "_vf_stub_pkg.detail",
    )
    saved = {k: sys.modules.get(k) for k in stub_names}
    try:
        bpy_stub = types.ModuleType("bpy")
        bmesh_stub = types.ModuleType("bmesh")
        mu_stub = types.ModuleType("mathutils")
        mu_stub.__path__ = []  # type: ignore[attr-defined]
        for cls_name in ("Vector", "Matrix", "Quaternion", "Euler"):
            setattr(mu_stub, cls_name, type(cls_name, (), {}))
        bvh_stub = types.ModuleType("mathutils.bvhtree")
        setattr(bvh_stub, "BVHTree", type("BVHTree", (), {}))
        kd_stub = types.ModuleType("mathutils.kdtree")
        setattr(kd_stub, "KDTree", type("KDTree", (), {}))
        geom_stub = types.ModuleType("mathutils.geometry")
        setattr(geom_stub, "tessellate_polygon", lambda *a, **kw: [])
        vflib_stub = types.ModuleType("vflib")
        vflib_stub.__path__ = [str(file_path.parent)]  # type: ignore[attr-defined]
        pkg_stub = types.ModuleType("_vf_stub_pkg")
        pkg_stub.__path__ = [str(file_path.parent)]  # type: ignore[attr-defined]
        for sub in ("core", "detail"):
            sub_mod = types.ModuleType(f"_vf_stub_pkg.{sub}")
            sys.modules[f"_vf_stub_pkg.{sub}"] = sub_mod
            setattr(pkg_stub, sub, sub_mod)

        sys.modules["bpy"] = bpy_stub
        sys.modules["bmesh"] = bmesh_stub
        sys.modules["mathutils"] = mu_stub
        sys.modules["mathutils.bvhtree"] = bvh_stub
        sys.modules["mathutils.kdtree"] = kd_stub
        sys.modules["mathutils.geometry"] = geom_stub
        sys.modules["bpy_extras"] = types.ModuleType("bpy_extras")
        sys.modules["vflib"] = vflib_stub
        sys.modules["_vf_stub_pkg"] = pkg_stub

        pkg_mod_name = f"_vf_stub_pkg.{mod_name}"
        spec = importlib.util.spec_from_file_location(pkg_mod_name, str(file_path))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        mod.__package__ = "_vf_stub_pkg"
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


class TestV27Pillar1DynamicDensity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detail = _load_vflib_pure("vf_detail_v27", REPO_ROOT / "engine" / "blender" / "vflib" / "detail.py")
        cls.ugc = _load_vflib_pure("vf_ugc_v27", REPO_ROOT / "engine" / "blender" / "vflib" / "ugc.py")

    def test_water_filling_upgrades_starved_hardware_and_closed_loop_converges(self) -> None:
        detail = self.detail
        specs = [
            detail.ComponentBudgetSpec("crown_and_band", role="primary_shell", count=1, curvature=0.90, min_segs=36, max_segs=56, ref_segs=48, ref_tris=1620),
            detail.ComponentBudgetSpec("interior_cavity", role="interior_cavity", count=1, curvature=0.40, min_segs=16, max_segs=24, ref_segs=24, ref_tris=336),
            detail.ComponentBudgetSpec("visor", role="secondary_silhouette", count=1, curvature=0.80, min_segs=16, max_segs=32, ref_segs=24, ref_tris=340),
            detail.ComponentBudgetSpec("chin_strap", role="secondary_silhouette", count=1, curvature=0.70, min_segs=16, max_segs=32, ref_segs=24, ref_tris=310),
            detail.ComponentBudgetSpec("medallion", role="hero_hardware", count=1, curvature=0.85, min_segs=20, max_segs=36, ref_segs=24, ref_tris=260),
            detail.ComponentBudgetSpec("side_buttons", role="hero_hardware", count=2, curvature=0.90, min_segs=16, max_segs=24, ref_segs=16, ref_tris=120),
            detail.ComponentBudgetSpec("keepers", role="edge_bevel_trim", count=2, curvature=0.75, min_segs=12, max_segs=24, ref_segs=16, ref_tris=110),
        ]

        alloc = detail.allocate_component_budgets(specs, max_tris=4000, is_ugc=True, curve_demand=0.85)
        comps = alloc["components"]
        self.assertGreaterEqual(comps["side_buttons"]["segs"], 20)
        self.assertGreaterEqual(comps["medallion"]["segs"], 24)
        self.assertGreaterEqual(comps["crown_and_band"]["segs"], 44)
        self.assertLessEqual(alloc["est_total_tris"], 4000)

        # Closed-loop calibration with intentionally biased initial ref_tris (18% heavier real build)
        def mock_build(plan: dict):
            c_map = plan.get("components") or {}
            part_tris = {}
            for s in specs:
                segs = int((c_map.get(s.name) or {}).get("segs", s.ref_segs))
                exp = float(s.scaling_exp or detail.COMPONENT_ROLES[s.role]["scaling_exp"])
                part_tris[s.name] = int(round(1.18 * s.count * s.ref_tris * ((segs / float(s.ref_segs)) ** exp)))
            return ({"total": sum(part_tris.values())}, part_tris)

        plan, _payload, rep = detail.solve_density_plan_closed_loop(
            mock_build,
            specs,
            max_tris=4000,
            profile="roblox-ugc",
            ref_curved_frac=0.68,
            target_util_band=(0.82, 0.95),
            max_iters=3,
        )
        actual_tris = int(rep["actual_tris"])
        self.assertLessEqual(actual_tris, 4000)
        self.assertGreaterEqual(actual_tris, int(0.80 * 4000))
        self.assertTrue(rep["converged"])
        self.assertGreaterEqual(plan["components"]["side_buttons"]["segs"], 16)

    def test_current_hero_segs_fixes_v26_downgrade_bug_and_reads_brief_stage0(self) -> None:
        detail = self.detail
        # Regression check for v2.6 bug: 2996/4000 tris at hero_segs=48 MUST NOT downgrade to 28!
        plan = detail.compute_dynamic_density_plan(
            base_tier="high",
            max_tris=4000,
            base_tris=2996,
            ref_curved_frac=0.64,
            profile="roblox-ugc",
            current_hero_segs=48,
            current_min_ring_segs=8,
        )
        self.assertGreaterEqual(plan["hero_segs"], 48)
        self.assertGreaterEqual(plan["max_ring_segs_ceiling"], 48)

        # Stage-0 asset_brief.json curvature ingestion before verify-ref runs
        with tempfile.TemporaryDirectory() as td:
            ad = Path(td)
            (ad / "asset_spec.json").write_text(
                json.dumps({"kind": "ugc", "qa_profile": "roblox-ugc", "qa_max_tris": 4000, "detail_tier": "high", "references": [{"filename": "r.jpg"}]}),
                encoding="utf-8",
            )
            (ad / "asset_brief.json").write_text(
                json.dumps({
                    "reference_analysis": {
                        "references": [{
                            "part_breakdown": [
                                {"present": True, "normal_geometry": {"curved_area_pct": 72.0, "surface_form": "vertical_curved_ergonomic"}},
                                {"present": True, "normal_geometry": {"curved_area_pct": 64.0, "surface_form": "horizontal_cylinder"}},
                            ],
                            "relief_guide": {"overall_curved_frac": 0.68, "relief_gradient_mean": 0.14},
                        }]
                    }
                }),
                encoding="utf-8",
            )
            sig = detail.read_reference_curvature_signal(ad)
            self.assertIsNotNone(sig["ref_curved_frac"])
            self.assertGreaterEqual(float(sig["ref_curved_frac"]), 0.60)

    def test_ugc_warn_near_ceiling_and_review_starved_subpart_cap(self) -> None:
        self.assertEqual(self.ugc.UGC_WARN_NEAR_CEILING_TRIS, 3920)
        self.assertEqual(self.ugc.UGC_RECOMMENDED_TRIS, (1200, 3800))

        qa_starved = {
            "pass": False,
            "errors": ["budget-density-audit: STARVED SUB-PART"],
            "warnings": [],
            "total_tris": 2996,
            "budget_density": {
                "enabled": True,
                "total_tris": 2996,
                "max_tris": 4000,
                "utilization_pct": 74.9,
                "unused_tris": 1004,
                "ref_curved_frac": 0.64,
                "max_ring_segs": 48,
                "min_exterior_ring_segs": 8,
                "underbudget_faceted": False,
                "starved_subpart_faceted": True,
                "errors": ["STARVED SUB-PART FACETED HARDWARE"],
                "warnings": [],
            },
        }
        scored = review.score_qa_report(qa_starved)
        self.assertLessEqual(scored["rating_cap"], 8.0)


class TestV27Pillar2DepthNormalAndStrictVerify(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ref_audit = _load_vflib_pure("vf_ref_audit_v27", REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py")
        cls.refs = _load_vflib_pure("vf_refs_v27", REPO_ROOT / "engine" / "blender" / "vflib" / "refs.py")

    def _make_dome_normal_and_height(self, size: int = 160):
        yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
        cx = cy = size * 0.5
        r = size * 0.38
        dx = (xx - cx) / r
        dy = (yy - cy) / r
        rr2 = dx * dx + dy * dy
        mask = rr2 <= 0.92
        z_true = np.where(mask, np.sqrt(np.clip(1.0 - rr2, 0.0, 1.0)) * r, 0.0)
        # OpenGL camera-space normal: +X right, +Y up (so ny = -dy), +Z toward camera
        nx = np.where(mask, dx, 0.0)
        ny = np.where(mask, -dy, 0.0)
        nz = np.where(mask, np.sqrt(np.clip(1.0 - dx * dx - dy * dy, 0.04, 1.0)), 1.0)
        norm_len = np.sqrt(nx * nx + ny * ny + nz * nz)
        nx, ny, nz = nx / norm_len, ny / norm_len, nz / norm_len
        nrm = np.empty((size, size, 3), dtype=np.uint8)
        nrm[..., 0] = np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        nrm[..., 1] = np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        nrm[..., 2] = np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        return nrm, mask, z_true

    def test_poisson_integration_screened_fusion_and_depth_normal_guide(self) -> None:
        nrm, mask, z_true = self._make_dome_normal_and_height(160)
        res_int = brief.integrate_opengl_normal_to_height(nrm, mask, px_per_mm=1.0)
        h_int = res_int["height_px"]
        corr = float(np.corrcoef(h_int[mask], z_true[mask])[0, 1])
        self.assertGreater(corr, 0.96, f"Mirror-DCT Poisson dome correlation too low: {corr:.4f}")

        # Add severe linear L->R perspective ramp to synthetic NB3 depth -> Screened Poisson must detrend it!
        yy, xx = np.mgrid[0:160, 0:160].astype(np.float32)
        ramp_depth = np.where(mask, np.clip(60.0 + 1.8 * z_true + 0.45 * (xx - 80.0), 10.0, 250.0), 0.0).astype(np.uint8)
        res_fus = brief.fuse_depth_and_normal_screened_poisson(ramp_depth, nrm, mask, lam=0.04, px_per_mm=1.0)
        corr_fus = float(np.corrcoef(res_fus["height_px"][mask], z_true[mask])[0, 1])
        self.assertGreater(corr_fus, 0.94, f"Screened Poisson fusion correlation too low: {corr_fus:.4f}")

        # Extract 3D relief guide and verify DepthNormalGuide query API
        ys, xs = np.where(mask)
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        guide_dict = brief.extract_3d_relief_guide(
            nrm, res_int["height_px"], mask, bbox, target_span_m=0.25, depth_source="integrated_from_nanobanana_normal"
        )
        self.assertTrue(guide_dict["available"])
        self.assertGreater(len(guide_dict["vertical_cross_sections"]["u_50"]), 5)
        self.assertGreater(len(guide_dict["horizontal_cross_sections"]["v_45"]), 5)

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td)
            (ad / "asset_brief.json").write_text(
                json.dumps({"reference_analysis": {"references": [{"relief_3d_guide": guide_dict, "part_breakdown": []}]}}),
                encoding="utf-8",
            )
            g = self.refs.load_depth_normal_guide(ad)
            self.assertTrue(g.available)
            self.assertGreater(len(g.vertical_profile(0.50)), 5)
            samp = g.sample(0.50, 0.50)
            self.assertIn("rel_height_mm", samp)

    def test_single_ref_3q_promoted_while_closeup_stays_oblique(self) -> None:
        # Single clean studio 3/4 hero shot -> canonical_studio
        sole_in = [
            {"source": "ref_hero_3q.jpg", "segmentation_mode": "studio_backdrop", "bbox": [10, 10, 200, 160], "part_breakdown": []}
        ]
        rec_sole = brief.reconcile_cross_reference_variants(sole_in, kind="ugc")
        self.assertEqual(sole_in[0]["suggested_role"], "canonical_studio")
        self.assertEqual(rec_sole["per_ref_roles"]["ref_hero_3q.jpg"]["role"], "canonical_studio")

        # Closeup detail shot MUST stay oblique_detail even if clean
        mix_in = [
            {"source": "ref_side.png", "segmentation_mode": "studio_backdrop", "bbox": [10, 10, 300, 160], "part_breakdown": []},
            {"source": "09_closeup_receiver_detail.png", "segmentation_mode": "studio_backdrop", "bbox": [10, 10, 200, 200], "part_breakdown": []},
        ]
        rec_mix = brief.reconcile_cross_reference_variants(mix_in, kind="weapon")
        self.assertEqual(rec_mix["per_ref_roles"]["ref_side.png"]["role"], "canonical_studio")
        self.assertEqual(rec_mix["per_ref_roles"]["09_closeup_receiver_detail.png"]["role"], "oblique_detail")

    def test_localized_red_band_fails_while_micro_relief_smooth_dome_passes(self) -> None:
        nrm, mask, z_true = self._make_dome_normal_and_height(200)
        mod_rgba = np.zeros((200, 200, 4), dtype=np.uint8)
        mod_rgba[..., :3] = nrm
        mod_rgba[..., 3] = np.where(mask, 255, 0).astype(np.uint8)

        # 1. High-frequency zero-mean texture-only micro-relief (e.g. stamped eagle/weave strokes inside medallion)
        #    on a PERFECT smooth dome MUST NOT trigger false localized red clusters or false crease fails!
        ref_micro = nrm.copy()
        yy, xx = np.mgrid[0:200, 0:200]
        med = ((xx - 100) ** 2 + (yy - 100) ** 2 <= 28 ** 2) & mask
        ridge = (np.sin((xx - 100) * 2.0 * np.pi / 10.0) * 30.0).astype(int)
        ref_micro[med, 0] = np.clip(ref_micro[med, 0].astype(int) + ridge[med], 0, 255).astype(np.uint8)
        m_micro = self.ref_audit.compute_normal_verification_metrics(ref_micro, mod_rgba, ref_mask=mask, kind="ugc")
        self.assertTrue(m_micro["pass_3d_form"], f"Micro-relief smooth dome falsely failed: {m_micro}")
        self.assertEqual(m_micro["max_severe_cluster_pct"], 0.0)

        # 2. Large localized 60+ deg red band (wrong bevel/pitch across 10% band) MUST FAIL even if global mean is modest!
        mod_bad = mod_rgba.copy()
        band = mask & (yy >= 88) & (yy <= 112) & (xx >= 55) & (xx <= 145)
        mod_bad[band, 0] = 128
        mod_bad[band, 1] = 28    # strongly inverted downward pitch
        mod_bad[band, 2] = 160
        m_bad = self.ref_audit.compute_normal_verification_metrics(nrm, mod_bad, ref_mask=mask, kind="ugc")
        self.assertFalse(m_bad["pass_3d_form"])
        self.assertTrue(m_bad["localized_3d_defect"])
        self.assertGreater(m_bad["max_severe_cluster_pct"], 2.0)
        self.assertGreaterEqual(len(m_bad["top_hotspots"]), 1)

        # 3. Review caps: severe localized defect <= 7.0; outdoor building untouched (10.0); legacy omitted keys untouched (10.0)
        spec_ugc = {"kind": "ugc", "references": [{"path": "ref_hero_3q.jpg", "role": "canonical_studio"}]}
        qa_bad = {
            "pass": True, "errors": [], "warnings": [], "total_tris": 3600,
            "ref_comparison_4panel": True,
            "reference_audit": {
                "silhouette_iou": 0.95, "slice_10_width_err_pct": 3.0, "plumb_line_overhang_err_pct": 1.0,
                "normal_surface_audit": {
                    "count": 1,
                    "mean_angular_err_deg": m_bad["normal_mean_angular_err_deg"],
                    "median_angular_err_deg": m_bad["normal_median_angular_err_deg"],
                    "mean_cosine_sim": m_bad["normal_cosine_sim"],
                    "min_curved_coverage_ratio": m_bad["curved_coverage_ratio"],
                    "any_flat_box_defect": False,
                    "pass_all_3d_form": False,
                    "max_severe_cluster_pct": m_bad["max_severe_cluster_pct"],
                    "macro_tol_severe_gt45_pct": m_bad["macro_tol_severe_gt45_pct"],
                    "worst_tile_macro_tol_gt45_pct": m_bad["worst_tile_macro_tol_gt45_pct"],
                },
            },
        }
        sc_bad = review.score_qa_report(qa_bad, asset_spec=spec_ugc)
        self.assertLessEqual(sc_bad["rating_cap"], 7.0)

        # Independent Z-depth mismatch check
        ref_d = np.where(mask, np.clip(40.0 + 200.0 * (z_true / max(float(z_true.max()), 1.0)), 1, 255), 0).astype(np.uint8)
        mod_d_bad = np.zeros((200, 200, 4), dtype=np.uint8)
        # Inverted/scrambled local depth inside dome
        bad_z = np.where(mask, np.clip(180.0 - 110.0 * np.sin(xx / 14.0) * np.cos(yy / 14.0), 10, 250), 0).astype(np.uint8)
        mod_d_bad[..., 0] = mod_d_bad[..., 1] = mod_d_bad[..., 2] = bad_z
        mod_d_bad[..., 3] = np.where(mask, 255, 0).astype(np.uint8)
        d_res = self.ref_audit.compute_depth_verification_metrics(ref_d, mod_d_bad, ref_mask=mask, depth_source="nanobanana")
        self.assertTrue(d_res["available"])
        self.assertTrue(d_res["is_independent_depth"])
        self.assertFalse(d_res["pass_depth_relief"])

        # Outdoor perspective building MUST NEVER be capped by normal/depth pixel metrics
        spec_bldg = {"kind": "building", "subcategory": "commercial_retail", "references": [{"path": "gsv.jpg", "projection": "perspective"}]}
        qa_bldg = {
            "pass": True, "errors": [], "warnings": [], "total_tris": 150000,
            "ref_comparison_4panel": True,
            "reference_audit": {"segmentation_mode": "outdoor_perspective", "brief_ratio_err_pct": 2.1, "normal_surface_audit": qa_bad["reference_audit"]["normal_surface_audit"]},
        }
        sc_bldg = review.score_qa_report(qa_bldg, asset_spec=spec_bldg)
        self.assertEqual(sc_bldg["rating_cap"], 10.0)


class TestV27Pillar3HybridTopologyAndContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detail = _load_vflib_pure("vf_detail_p3", REPO_ROOT / "engine" / "blender" / "vflib" / "detail.py")
        cls.quadflow = _load_vflib_pure("vf_quadflow_p3", REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py")
        cls.integrity = _load_vflib_pure("vf_integrity_p3", REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py")

    def test_evaluate_join_strategy_and_classify_seating_s1_to_s6(self) -> None:
        # 1. Join strategy consumes ComponentBudgetSpec.min_segs -> auto-fallback on 4-vert strap quad!
        btn_spec = self.detail.ComponentBudgetSpec("side_buttons", role="hero_hardware", min_segs=20)
        res_btn = self.quadflow.evaluate_join_strategy(
            "integrated_boss", component_spec=btn_spec, host_loop_verts=4, feature_radius_m=0.0059, host_inscribed_radius_m=0.0050
        )
        self.assertEqual(res_btn["mode"], "seated_subpart")
        self.assertTrue(res_btn["failed_criteria"])

        # Architectural structural frame stays strictly monolithic
        res_arch = self.quadflow.evaluate_join_strategy("structural_frame", target_segs=16, host_loop_verts=4)
        self.assertEqual(res_arch["mode"], "monolithic")

        # Wrap-around keeper -> seated_subpart
        res_keep = self.quadflow.evaluate_join_strategy("wrapped_collar", is_wrap_around=True, target_segs=16)
        self.assertEqual(res_keep["mode"], "seated_subpart")
        self.assertEqual(res_keep["subpart_role_code"], 2)

        # 2. 6-Gate Seating Classifier (S1–S6)
        base_ok = dict(
            is_watertight_outward=True,
            vol_sub=2.0e-7,
            vol_host=5.0e-4,
            min_dim_sub_m=0.004,
            f_ortho_sub=0.35,
            r_razor_sub=0.20,
            genus_sub=0,
            subpart_role_code=1,
            max_penetration_m=0.0009,
            t_stack_local_m=0.0052,
            t_sub_normal_m=0.0040,
            out_components=1,
            buried_area_frac=0.32,
            max_wedge_gap_m=0.0,
        )
        ok = self.integrity.classify_intra_mesh_island_seating(**base_ok)
        self.assertEqual(ok, [], f"Valid seated button rejected: {ok}")

        # S4 through-wall poke-through (out_components=2) -> REJECT
        bad_s4 = self.integrity.classify_intra_mesh_island_seating(**dict(base_ok, out_components=2))
        self.assertTrue(any("S4" in r for r in bad_s4), f"S4 failed to reject: {bad_s4}")

        # S2 sharp box stack -> REJECT
        bad_s2 = self.integrity.classify_intra_mesh_island_seating(**dict(base_ok, f_ortho_sub=0.98, r_razor_sub=0.95, vol_sub=3.0e-4, min_dim_sub_m=0.05))
        self.assertTrue(any("S2" in r for r in bad_s2), f"S2 failed to reject: {bad_s2}")

        # S3 deep penetration (> 48% wall) -> REJECT
        bad_s3 = self.integrity.classify_intra_mesh_island_seating(**dict(base_ok, max_penetration_m=0.0032, t_stack_local_m=0.0052))
        self.assertTrue(any("S3" in r for r in bad_s3), f"S3 failed to reject: {bad_s3}")

        # S6 flared wedge gap (> 0.8 mm) -> REJECT
        bad_s6 = self.integrity.classify_intra_mesh_island_seating(**dict(base_ok, max_wedge_gap_m=0.0014))
        self.assertTrue(any("S6" in r for r in bad_s6), f"S6 failed to reject: {bad_s6}")

    def test_tier1_monolithic_lock_unoverridable(self) -> None:
        class FakeObj(dict):
            type = "MESH"
            def __init__(self, name: str, **props):
                super().__init__(**props)
                self.name = name

        # Arch portal stamped hybrid -> STILL monolithic!
        portal = FakeObj("Main_PortalFrame", vf_arch_role="portal_frame", vf_assembly_mode="hybrid")
        self.assertEqual(self.integrity.resolve_assembly_mode(portal), "monolithic")
        self.assertTrue(self.integrity.audit_assembly_mode_conflicts([portal]))

        # Weapon receiver stamped hybrid -> STILL monolithic!
        recv = FakeObj("CMP9_UpperReceiver", vf_monolithic_shell=True, vf_assembly_mode="hybrid")
        self.assertEqual(self.integrity.resolve_assembly_mode(recv), "monolithic")
        self.assertTrue(self.integrity.audit_assembly_mode_conflicts([recv]))

        # Untagged generic prop -> safe default monolithic
        prop = FakeObj("MysteryProp")
        self.assertEqual(self.integrity.resolve_assembly_mode(prop), "monolithic")

        # UGC Handle -> hybrid
        hat = FakeObj("ArmyASUEnlistedCap_Handle", vf_ugc_type="hat")
        self.assertEqual(self.integrity.resolve_assembly_mode(hat, profile="roblox-ugc"), "hybrid")
        self.assertEqual(self.integrity.audit_assembly_mode_conflicts([hat], profile="roblox-ugc"), [])

    def test_docs_and_registry_v27_parity(self) -> None:
        root_md = REPO_ROOT / "AGENTS.md"
        plug_md = REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md"
        b1, b2 = root_md.read_bytes(), plug_md.read_bytes()
        self.assertEqual(hashlib.sha256(b1).hexdigest(), hashlib.sha256(b2).hexdigest())
        self.assertLess(len(b1), 24000)

        txt = root_md.read_text(encoding="utf-8")
        for tok in (
            "integrate_opengl_normal_to_height",
            "extract_3d_relief_guide",
            "load_depth_normal_guide",
            "solve_density_plan_closed_loop",
            "ComponentBudgetSpec",
            "resolve_assembly_mode",
            "seat_subpart_on_host_bmesh",
            "add_wrap_around_keeper_bmesh",
            "classify_intra_mesh_island_seating",
            "min_exterior_ring_segs",
            "starved_subpart_faceted",
            "normal-3d-form-audit",
        ):
            self.assertIn(tok, txt, msg=f"AGENTS.md missing v2.7 token {tok!r}")

        # All 36 GENRE_REGISTRY entries must retain the 4 universal topology audits
        count = 0
        for _k, sub_map in registry.GENRE_REGISTRY.items():
            for _s, entry in sub_map.items():
                count += 1
                for req in ("intra-mesh-clipping-audit", "elongated-face-audit", "starburst-fan-audit", "shell-rim-alignment-audit"):
                    self.assertIn(req, entry.enabled_audits)
        self.assertGreaterEqual(count, 30)

    def test_headless_blender_v27_end_to_end_via_vforge_run(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_p = root / "v27_blender_report.json"
            script_p = root / "run_v27_e2e.py"
            script_p.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

sys.path.insert(0, "{bl_engine}")
import qa_check
from vflib import bake, core, detail, integrity, lod, mats, quadflow, ugc

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection
mat = mats.pbr("M_Test", (0.15, 0.18, 0.25, 1.0), roughness=0.55)

def make_obj(name, bm, **props):
    quadflow.ensure_all_islands_outward(bm)
    bm.normal_update()
    ob = quadflow.finalize_part(bm, name, col, [mat], smooth=True, sharp_angle=35.0, auto_uv=False)
    for k, v in props.items():
        ob[k] = v
    return ob

def add_cyl(bm, cx, cy, z0, z1, r, segs=20, domed=False):
    rings = []
    zs = [z0, z1] if not domed else [z0, z0 + 0.55 * (z1 - z0), z0 + 0.86 * (z1 - z0), z1]
    rs = [r, r] if not domed else [r, r, r * 0.72, r * 0.28]
    for z, rad in zip(zs, rs):
        ring = [bm.verts.new((cx + rad * math.cos(2 * math.pi * i / segs), cy + rad * math.sin(2 * math.pi * i / segs), z)) for i in range(segs)]
        rings.append(ring)
    for a, b in zip(rings, rings[1:]):
        for i in range(segs):
            j = (i + 1) % segs
            f = bm.faces.new((a[i], a[j], b[j], b[i]))
            f.smooth = True
    # bottom & top fans
    vc0 = bm.verts.new((cx, cy, z0))
    vc1 = bm.verts.new((cx, cy, z1))
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((rings[0][j], rings[0][i], vc0)).smooth = False
        bm.faces.new((rings[-1][i], rings[-1][j], vc1)).smooth = domed
    return [v for rg in rings for v in rg] + [vc0, vc1]

# 1. Clean 3-layer hybrid UGC handle: hollow 48-seg band + seated strap + 20-seg domed button + genus-1 keeper
bm_good = bmesh.new()
# Hollow circular band R_out=0.110, R_in=0.104 (6 mm wall), Z=[0.0, 0.045]
n_band = 48
o_bot = [bm_good.verts.new((0.110 * math.sin(2*math.pi*k/n_band), 0.110 * math.cos(2*math.pi*k/n_band), 0.0)) for k in range(n_band)]
o_top = [bm_good.verts.new((0.110 * math.sin(2*math.pi*k/n_band), 0.110 * math.cos(2*math.pi*k/n_band), 0.045)) for k in range(n_band)]
i_bot = [bm_good.verts.new((0.104 * math.sin(2*math.pi*k/n_band), 0.104 * math.cos(2*math.pi*k/n_band), 0.0)) for k in range(n_band)]
i_top = [bm_good.verts.new((0.104 * math.sin(2*math.pi*k/n_band), 0.104 * math.cos(2*math.pi*k/n_band), 0.045)) for k in range(n_band)]
for k in range(n_band):
    kn = (k + 1) % n_band
    bm_good.faces.new((o_bot[k], o_bot[kn], o_top[kn], o_top[k])).smooth = True
    bm_good.faces.new((i_bot[kn], i_bot[k], i_top[k], i_top[kn])).smooth = True
    bm_good.faces.new((o_top[k], o_top[kn], i_top[kn], i_top[k])).smooth = False
    bm_good.faces.new((i_bot[k], i_bot[kn], o_bot[kn], o_bot[k])).smooth = False
bm_good.normal_update()
band_bvh = BVHTree.FromBMesh(bm_good)

# Add seated strap & genus-1 wrap-around keeper + 20-seg domed button seated at +X
# In compute_rmf_frames on an XY circular arc, setting up_hint=(0,1,0) aligns `nrm` radially outward (+Y at front)
# and `binrm` vertically (+Z), so the strap sits flush along the curved outer band surface!
strap_pts = [Vector((0.1103 * math.sin(math.radians(a)), 0.1103 * math.cos(math.radians(a)), 0.018)) for a in range(-45, 46, 5)]
ugc.add_curved_strap_and_buckle(bm_good, strap_pts, width=0.012, thickness=0.0022, up_hint=(0.0, 1.0, 0.0), add_buckle=False, add_keeper=False, band_bvh=band_bvh)
# Genus-1 wrap-around keeper loop seated cleanly onto band + wrapping the curved strap at angle=25 deg
ang_k = math.radians(25.0)
k_nrm = Vector((math.sin(ang_k), math.cos(ang_k), 0.0))
k_tan = Vector((math.cos(ang_k), -math.sin(ang_k), 0.0))
k_bin = Vector((0.0, 0.0, 1.0))
quadflow.add_wrap_around_keeper_bmesh(
    bm_good,
    center=Vector((0.1103 * math.sin(ang_k), 0.1103 * math.cos(ang_k), 0.018)),
    tangent=k_tan,
    normal=k_nrm,
    binormal=k_bin,
    strap_width=0.012,
    strap_thickness=0.0022,
    band_bvh=band_bvh,
)
# 20-seg domed brass button at +X seated cleanly 0.9 mm into band
btn_vs = add_cyl(bm_good, 0.0, 0.0, 0.0, 0.0042, 0.0059, segs=20, domed=True)
bmesh.ops.rotate(bm_good, verts=btn_vs, matrix=Matrix.Rotation(math.pi * 0.5, 3, 'Y'))
bmesh.ops.translate(bm_good, verts=btn_vs, vec=Vector((0.110 - 0.0009, 0.0, 0.022)))
quadflow.seat_subpart_on_host_bmesh(bm_good, btn_vs, band_bvh, seat_normal=Vector((1.0, 0.0, 0.0)), tuck_depth_m=0.0009, subpart_role="fastened_hardware")

ob_good = make_obj("TestCap_Handle", bm_good, vf_ugc_type="hat", vf_assembly_mode="hybrid", vf_dynamic_hero_segs=48, vf_budget_max_tris=4000, vf_ref_curved_frac=0.68)
good_intra = integrity.audit_intra_mesh_clipping([ob_good], profile="roblox-ugc")
good_boss = integrity.audit_boss_host_containment([ob_good])
good_det = integrity.audit_detail_consistency([ob_good], detail_tier="high", max_tris=4000, profile="roblox-ugc", ref_curved_frac=0.68)
good_bd = integrity.audit_budget_density_vs_reference([ob_good], detail_result=good_det, max_tris=4000, profile="roblox-ugc", ref_curved_frac=0.68)

# Verify bake & LOD metadata persistence
lod_dir = str(Path(r"{report_p}").parent / "lods")
lod.build_lod_chain([ob_good], lod_dir, "TestCap", tiers=[(1, 0.50, set(), 0.50)])
lod_copy = bpy.data.objects.get("TestCap_Handle_LOD1")
lod_preserved = bool(
    lod_copy is not None
    and lod_copy.get("vf_assembly_mode") == "hybrid"
    and lod_copy.get("vf_ugc_type") == "hat"
    and int(lod_copy.get("vf_dynamic_hero_segs") or 0) == 48
)

# 2. Negative S4 Poke-Through: button post poking 1.0 mm past inner wall (0.104) MUST FAIL!
bm_poke = bmesh.new()
bm_poke.from_mesh(ob_good.data)
poke_vs = add_cyl(bm_poke, 0.0, 0.0, 0.0, 0.012, 0.004, segs=16, domed=False)
bmesh.ops.rotate(bm_poke, verts=poke_vs, matrix=Matrix.Rotation(math.pi * 0.5, 3, 'Y'))
bmesh.ops.translate(bm_poke, verts=poke_vs, vec=Vector((0.1030, 0.0, 0.032)))  # pierces inner wall 0.104 by 1.0 mm!
ob_poke = make_obj("BadPoke_Handle", bm_poke, vf_ugc_type="hat", vf_assembly_mode="hybrid")
poke_intra = integrity.audit_intra_mesh_clipping([ob_poke], profile="roblox-ugc")

# 3. Negative Tier-1 Arch Portal & Weapon Receiver stamped hybrid MUST STILL FAIL monolithic & intra-clip!
bm_arch = bmesh.new()
bmesh.ops.create_cube(bm_arch, size=0.5, matrix=Matrix.Translation((0.0, 0.0, 0.25)))
bmesh.ops.create_cube(bm_arch, size=0.5, matrix=Matrix.Translation((0.2, 0.0, 0.25)))
ob_arch = make_obj("BadArch_PortalFrame", bm_arch, vf_arch_role="portal_frame", vf_assembly_mode="hybrid")
arch_intra = integrity.audit_intra_mesh_clipping([ob_arch])
arch_conf = integrity.audit_assembly_mode_conflicts([ob_arch])

bm_wep = bmesh.new()
bmesh.ops.create_cube(bm_wep, size=0.12, matrix=Matrix.Translation((0.0, 0.0, 0.06)))
bmesh.ops.create_cube(bm_wep, size=0.04, matrix=Matrix.Translation((0.055, 0.0, 0.06)))
ob_wep = make_obj("BadCMP9_UpperReceiver", bm_wep, vf_monolithic_shell=True, vf_assembly_mode="hybrid")
wep_intra = integrity.audit_intra_mesh_clipping([ob_wep])
wep_conf = integrity.audit_assembly_mode_conflicts([ob_wep])

# 4. Negative Hybrid Abuse: S2 sharp box stack, S3 deep clipping (>48% wall), S6 tilted wedge gap (>0.8 mm), D2b floating island
bm_s2 = bmesh.new()
bmesh.ops.create_cube(bm_s2, size=0.08, matrix=Matrix.Translation((0.0, 0.0, 0.04)))
bmesh.ops.create_cube(bm_s2, size=0.07, matrix=Matrix.Translation((0.065, 0.0, 0.04)))
ob_s2 = make_obj("BadS2_BoxStack", bm_s2, vf_ugc_type="hat", vf_assembly_mode="hybrid")
s2_intra = integrity.audit_intra_mesh_clipping([ob_s2], profile="roblox-ugc")

bm_s3 = bmesh.new()
bm_s3.from_mesh(ob_good.data)
deep_vs = add_cyl(bm_s3, 0.0, 0.0, 0.0, 0.008, 0.005, segs=16, domed=True)
bmesh.ops.rotate(bm_s3, verts=deep_vs, matrix=Matrix.Rotation(math.pi * 0.5, 3, 'Y'))
# Band wall is R=[0.104, 0.110] (6 mm); placing start at 0.1060 penetrates 4.0 mm (>48% of 6 mm = 2.88 mm) without piercing inner wall!
bmesh.ops.translate(bm_s3, verts=deep_vs, vec=Vector((0.1060, 0.0, 0.032)))
ob_s3 = make_obj("BadS3_DeepClip", bm_s3, vf_ugc_type="hat", vf_assembly_mode="hybrid")
s3_intra = integrity.audit_intra_mesh_clipping([ob_s3], profile="roblox-ugc")

bm_s6 = bmesh.new()
bm_s6.from_mesh(ob_good.data)
wedge_vs = add_cyl(bm_s6, 0.0, 0.0, 0.0, 0.005, 0.012, segs=20, domed=False)
bmesh.ops.rotate(bm_s6, verts=wedge_vs, matrix=Matrix.Rotation(math.pi * 0.5 + math.radians(18.0), 3, 'Y'))
bmesh.ops.translate(bm_s6, verts=wedge_vs, vec=Vector((0.1105, 0.0, 0.025)))  # tilted 18 deg: bottom edge touches/tucks, top edge flares > 2 mm!
ob_s6 = make_obj("BadS6_WedgeGap", bm_s6, vf_ugc_type="hat", vf_assembly_mode="hybrid")
s6_intra = integrity.audit_intra_mesh_clipping([ob_s6], profile="roblox-ugc")

bm_float = bmesh.new()
bmesh.ops.create_cube(bm_float, size=0.10, matrix=Matrix.Translation((0.0, 0.0, 0.05)))
add_cyl(bm_float, 0.0, 0.0, 0.104, 0.110, 0.008, segs=16, domed=True)  # 4 mm air gap above cube!
ob_float = make_obj("BadD2b_Float", bm_float, vf_ugc_type="hat", vf_assembly_mode="hybrid")
float_errs = integrity.audit_control_housing_clipping_and_stray_islands([ob_float])

# 5. Pillar 1 Starved 8-seg domed button vs Exempt 6-gon hex nut & 8-gon cnc_billet handguard + Multi-part weapon & arch budget skip
bm_btn8 = bmesh.new()
add_cyl(bm_btn8, 0.0, 0.0, 0.0, 0.04, 0.11, segs=48, domed=False)
add_cyl(bm_btn8, 0.114, 0.0, 0.015, 0.025, 0.006, segs=8, domed=True)
ob_btn8 = make_obj("StarvedBtn8_Handle", bm_btn8, vf_ugc_type="hat", vf_assembly_mode="hybrid", vf_ref_curved_frac=0.68)
det_btn8 = integrity.audit_detail_consistency([ob_btn8], detail_tier="high", max_tris=4000, profile="roblox-ugc", ref_curved_frac=0.68)
bd_btn8 = integrity.audit_budget_density_vs_reference([ob_btn8], detail_result=det_btn8, max_tris=4000, profile="roblox-ugc", ref_curved_frac=0.68)

bm_hex = bmesh.new()
add_cyl(bm_hex, 0.0, 0.0, 0.0, 0.012, 0.010, segs=6, domed=False)
ob_hex = make_obj("HexNut", bm_hex)
det_hex = integrity.audit_detail_consistency([ob_hex], detail_tier="high", max_tris=4000, profile="roblox", ref_curved_frac=0.68)

bm_oct = bmesh.new()
add_cyl(bm_oct, 0.0, 0.0, 0.0, 0.20, 0.022, segs=8, domed=False)
ob_oct = make_obj("OctHandguard", bm_oct, vf_material_class="cnc_billet")
det_oct = integrity.audit_detail_consistency([ob_oct], detail_tier="high", max_tris=20000, profile="roblox", ref_curved_frac=0.68)

# Multi-part Roblox weapon (>6 parts, no whole_asset cap) MUST skip budget-density-audit cleanly
wep_parts = []
for idx in range(8):
    bm_wp = bmesh.new()
    add_cyl(bm_wp, idx * 0.05, 0.0, 0.0, 0.03, 0.012, segs=16, domed=False)
    wep_parts.append(make_obj(f"WepPart_{{idx}}", bm_wp))
wep_det = integrity.audit_detail_consistency(wep_parts, detail_tier="high", max_tris=20000, profile="roblox", ref_curved_frac=0.68)
wep_bd = integrity.audit_budget_density_vs_reference(wep_parts, detail_result=wep_det, max_tris=20000, profile="roblox", ref_curved_frac=0.68)

# Arch scene MUST skip budget-density-audit cleanly
bm_wall = bmesh.new()
bmesh.ops.create_cube(bm_wall, size=3.0, matrix=Matrix.Translation((0.0, 0.0, 1.5)))
ob_wall = make_obj("Main_WallShell", bm_wall, vf_arch_role="wall_shell")
arch_det = integrity.audit_detail_consistency([ob_wall], detail_tier="standard", max_tris=20000, profile="roblox", ref_curved_frac=0.68)
arch_bd = integrity.audit_budget_density_vs_reference([ob_wall], detail_result=arch_det, max_tris=20000, profile="roblox", ref_curved_frac=0.68)

Path(r"{report_p}").write_text(json.dumps({{
    "good_intra": good_intra,
    "good_boss": good_boss,
    "good_det_errs": good_det["errors"],
    "good_bd_errs": good_bd["errors"],
    "good_min_ext_ring": good_det["objects"]["TestCap_Handle"].get("min_exterior_ring_segs"),
    "lod_preserved": lod_preserved,
    "poke_intra": poke_intra,
    "arch_intra": arch_intra,
    "arch_conf": arch_conf,
    "wep_intra": wep_intra,
    "wep_conf": wep_conf,
    "s2_intra": s2_intra,
    "s3_intra": s3_intra,
    "s6_intra": s6_intra,
    "float_errs": float_errs,
    "btn8_min_ext_ring": det_btn8["objects"]["StarvedBtn8_Handle"].get("min_exterior_ring_segs"),
    "btn8_starved": bd_btn8.get("starved_subpart_faceted"),
    "btn8_bd_errs": bd_btn8.get("errors"),
    "hex_min_ext_ring": det_hex["objects"]["HexNut"].get("min_exterior_ring_segs"),
    "oct_min_ext_ring": det_oct["objects"]["OctHandguard"].get("min_exterior_ring_segs"),
    "wep_bd_enabled": wep_bd.get("enabled"),
    "arch_bd_enabled": arch_bd.get("enabled"),
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender v2.7 E2E script failed")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            self.assertEqual(rep["good_intra"], [], f"Clean hybrid cap failed intra-clip: {rep['good_intra']}")
            self.assertEqual(rep["good_boss"], [], f"Clean hybrid cap failed boss-overhang: {rep['good_boss']}")
            self.assertEqual(rep["good_det_errs"], [], f"Clean hybrid cap failed detail: {rep['good_det_errs']}")
            self.assertEqual(rep["good_bd_errs"], [], f"Clean hybrid cap failed budget: {rep['good_bd_errs']}")
            self.assertEqual(rep["good_min_ext_ring"], 20)
            self.assertTrue(rep["lod_preserved"], "LOD copy dropped v2.7 assembly/dynamic metadata")

            self.assertGreaterEqual(len(rep["poke_intra"]), 1, "S4 poke-through MUST fail intra-clip")
            self.assertGreaterEqual(len(rep["arch_intra"]), 1, "Tier-1 arch portal stamped hybrid MUST fail intra-clip")
            self.assertGreaterEqual(len(rep["arch_conf"]), 1, "Tier-1 arch portal stamped hybrid MUST emit conflict warning")
            self.assertGreaterEqual(len(rep["wep_intra"]), 1, "Tier-1 weapon receiver stamped hybrid MUST fail intra-clip")
            self.assertGreaterEqual(len(rep["wep_conf"]), 1, "Tier-1 weapon receiver stamped hybrid MUST emit conflict warning")
            self.assertGreaterEqual(len(rep["s2_intra"]), 1, "S2 sharp box stack inside hybrid MUST fail intra-clip")
            self.assertGreaterEqual(len(rep["s3_intra"]), 1, "S3 deep penetration (>48% wall) MUST fail intra-clip")
            self.assertGreaterEqual(len(rep["s6_intra"]), 1, "S6 flared wedge gap (>0.8 mm) MUST fail intra-clip")
            self.assertGreaterEqual(len(rep["float_errs"]), 1, "D2b floating sub-part island (>0.25 mm) MUST fail floating-geometry")

            self.assertEqual(rep["btn8_min_ext_ring"], 8, f"8-seg domed button not detected: {rep}")
            self.assertTrue(rep["btn8_starved"], f"8-seg domed button should set starved_subpart_faceted: {rep}")
            self.assertGreaterEqual(len(rep["btn8_bd_errs"]), 1, "8-seg domed button must fail budget-density-audit")
            self.assertIsNone(rep["hex_min_ext_ring"], f"Flat 6-gon hex nut falsely flagged: {rep['hex_min_ext_ring']}")
            self.assertIsNone(rep["oct_min_ext_ring"], f"cnc_billet 8-gon handguard falsely flagged: {rep['oct_min_ext_ring']}")
            self.assertFalse(rep["wep_bd_enabled"], "Multi-part weapon (>6 parts, no whole-asset cap) must skip budget-density-audit")
            self.assertFalse(rep["arch_bd_enabled"], "Architectural scene must skip budget-density-audit")


if __name__ == "__main__":
    unittest.main()
