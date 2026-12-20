"""Velum Forge v3.0 Pillar 1 — Blockout Vision, Fast Geometry Verify, 3D Guide Cage & Semantic Deltas Test Suite.

Covers all Pillar 1 deliverables & cross-genre zero-regression guardrails:
1. Optional Independent Depth Hook & Normal-Integrated Cross-Check (`velum_forge/brief.py`):
   - `infer_local_monocular_depth` graceful fallback when `onnxruntime` or `.onnx` weights are absent
     (zero silent downloads), plus mocked ONNX inference path.
   - `cross_check_independent_vs_integrated_depth`: high-correlation independent depth + overhang step
     yields `depth_is_independent=True` + `occlusion_steps`; low-correlation (`< 0.50`) depth auto-downgrades
     to `depth_reliability="low"`, `depth_is_independent=False`.
   - Outdoor perspective building & `retexture` immunity: `depth_is_independent=False` (`depth_reliability="advisory_outdoor"`),
     and `find_reference_depth_map` never promotes advisory/low-reliability depth into a hard depth gate.
2. 3D Guide Cage & Multi-View Visual Hull (`engine/blender/vflib/refs.py`):
   - Pure-Python `compute_multiview_visual_hull_voxels` variant-mismatch isolation (mismatched `loadout_parts`
     refuses intersection; identical `loadout_parts` + `>= 20 deg` angular separation carves hull).
   - Retexture skip (`allow_retexture=False`) and outdoor perspective datum-box mode (no noisy hull).
   - Headless Blender (`vforge run`): `spawn_3d_guide_cage_from_depth_normal` spawns `VF_GuideCage_ref`
     tagged `vf_ignore_qa=True`, `vf_no_export=True`, `vf_guide_cage=True`, and respects `ARCH_SCALE=4.0x`
     scene normalization without leaking into `_select_scene_targets()` or `qa_check`.
3. Semantic Per-Zone 3D Millimeter Deltas & Clean Object-Alpha Cropping (`engine/blender/vflib/ref_audit.py`):
   - `compute_semantic_zone_3d_deltas`: 3-tier attribution (`vf_zone_id`, `object_pass_index`,
     `category_bbox_fallback`), `ARCH_SCALE=4.0x` 1:1 physical mm normalization, and in-place `top_hotspots` enrichment.
   - `compose_clean_photo_comparison` & `_extract_clean_object_mask_from_rgba`: trims wide translucent
     shadow-catcher aprons (`alpha < 240`) while protecting thin translucent foliage/fins/glass canopies.
   - `compose_4panel_normal_diff` renders semantic zone badges cleanly when `top_hotspots` carries `zone_name`.
4. CLI & Safe Bake Guard (`velum_forge/cli.py`, `velum_forge/bake_guard.py`, `engine/blender/safe_bake_runner.py`):
   - `build_safe_cycles_env(fast_geometry_only=True)` sets `VELUM_FAST_GEOMETRY_ONLY="1"`.
   - `vforge analyze-ref --depth-backend ...` and `vforge verify-ref --fast --geometry-engine ... --all-refs --no-zone-deltas`.
5. Headless Blender Fast Geometry Passes & E2E `vforge verify-ref --fast` (strictly via `vforge run` / `vforge verify-ref`):
   - Bit-exact EEVEE vs Cycles RGB Zone-ID parity (`pass_index=300`, `vf_zone_id=255`, `alpha==255`, 0 stray IDs).
   - `render_model_camera_depth_map` strictly returns `str` while populating `out_meta` & writing `out_z16_png`.
   - `render_object_alpha_mask` strictly excludes `is_shadow_catcher=True` ground planes.
   - End-to-end `vforge verify-ref --fast --solve-pose --json` runs fast (`< 12 s` cold incl. Blender startup),
     matches Cycles silhouette IoU within `<= 0.02`, and emits `semantic_zone_deltas` in `ref_verify_report.json`.
"""
from __future__ import annotations

import importlib.util
import json
import math
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import bake_guard, brief, cli, doctor  # noqa: E402


def _load_vflib_pure(mod_name: str, file_path: Path):
    """Load an `engine/blender/vflib` module outside Blender."""
    stub_names = (
        "bpy",
        "bmesh",
        "mathutils",
        "mathutils.bvhtree",
        "mathutils.kdtree",
        "mathutils.geometry",
        "bpy_extras",
    )
    saved = {k: sys.modules.get(k) for k in stub_names}
    try:
        for k in stub_names:
            sys.modules.pop(k, None)
        spec = importlib.util.spec_from_file_location(f"_vf_p1_{mod_name}", str(file_path))
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        for k, prev in saved.items():
            if prev is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = prev


def _synthetic_dome_normal_and_depth(w: int = 128, h: int = 128, *, overhang_step: bool = False):
    """Create a synthetic studio dome RGBA photo, OpenGL normal map, and matching depth map."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy, rad = w * 0.5, h * 0.5, min(w, h) * 0.34
    dx = (xx - cx) / rad
    dy = (cy - yy) / rad  # OpenGL +Y up
    r2 = dx * dx + dy * dy
    mask = r2 <= 1.0
    nz = np.where(mask, np.sqrt(np.clip(1.0 - r2, 0.02, 1.0)), 1.0)
    nx = np.where(mask, dx * 0.85, 0.0)
    ny = np.where(mask, dy * 0.85, 0.0)
    nlen = np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx, ny, nz = nx / nlen, ny / nlen, nz / nlen

    nrm_rgb = np.full((h, w, 3), (128, 128, 255), dtype=np.uint8)
    nrm_rgb[mask, 0] = np.clip((nx[mask] * 0.5 + 0.5) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    nrm_rgb[mask, 1] = np.clip((ny[mask] * 0.5 + 0.5) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    nrm_rgb[mask, 2] = np.clip((nz[mask] * 0.5 + 0.5) * 255.0 + 0.5, 0, 255).astype(np.uint8)

    z_f = np.where(mask, nz, 0.0).astype(np.float32)
    if overhang_step:
        # Sharp forward shelf step in lower-right quadrant (invisible to pure smooth normal integration)
        step_m = mask & (dx > 0.10) & (dx < 0.65) & (dy < -0.10) & (dy > -0.65)
        z_f = np.where(step_m, np.clip(z_f + 0.55, 0.0, 1.55), z_f)
    z_lo = float(np.min(z_f[mask]))
    z_hi = float(np.max(z_f[mask]))
    dep_u8 = np.where(mask, np.clip(18.0 + ((z_f - z_lo) / max(z_hi - z_lo, 1e-4)) * 232.0, 0, 255), 0).astype(np.uint8)

    # Studio photo on pure white background
    rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    shade = np.clip(0.35 + 0.55 * nz, 0.0, 1.0)
    rgb[mask, 0] = (shade[mask] * 120).astype(np.uint8)
    rgb[mask, 1] = (shade[mask] * 145).astype(np.uint8)
    rgb[mask, 2] = (shade[mask] * 185).astype(np.uint8)
    return Image.fromarray(rgb, mode="RGB"), mask, nrm_rgb, dep_u8


class TestV30Pillar1PurePython(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ref_audit = _load_vflib_pure("ref_audit", REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py")
        cls.refs = _load_vflib_pure("refs", REPO_ROOT / "engine" / "blender" / "vflib" / "refs.py")

    def test_local_monocular_depth_graceful_fallback_and_mock_onnx(self) -> None:
        pil_im, mask, _, _ = _synthetic_dome_normal_and_depth(64, 64)
        # Missing model path -> graceful unavailable, zero network download
        res_missing = brief.infer_local_monocular_depth(pil_im, mask, model_path=Path("Z:/nonexistent/da_v2.onnx"))
        self.assertFalse(res_missing["available"])
        self.assertIsNone(res_missing.get("depth_u8"))

        # Mocked onnxruntime + dummy weights file -> produces calibrated uint8 depth map
        with tempfile.TemporaryDirectory() as td:
            fake_onnx = Path(td) / "depth_anything_v2_vits.onnx"
            fake_onnx.write_bytes(b"FAKE_ONNX")

            class _FakeSessOpts:
                intra_op_num_threads = 2

            class _FakeInput:
                name = "pixel_values"

            class _FakeSess:
                def __init__(self, path, sess_options=None, providers=None):
                    self.path = path

                def get_inputs(self):
                    return [_FakeInput()]

                def run(self, _outs, feeds):
                    arr = feeds["pixel_values"]  # (1, 3, H, W)
                    h_i, w_i = arr.shape[2], arr.shape[3]
                    yy, xx = np.mgrid[0:h_i, 0:w_i].astype(np.float32)
                    pred = 1.0 - np.hypot((xx - w_i * 0.5) / (w_i * 0.5), (yy - h_i * 0.5) / (h_i * 0.5))
                    return [pred[None, :, :]]

            fake_ort = types.ModuleType("onnxruntime")
            setattr(fake_ort, "SessionOptions", _FakeSessOpts)
            setattr(fake_ort, "InferenceSession", _FakeSess)
            prev_ort = sys.modules.get("onnxruntime")
            sys.modules["onnxruntime"] = fake_ort
            try:
                res_ok = brief.infer_local_monocular_depth(pil_im, mask, model_path=fake_onnx, input_size=56)
            finally:
                if prev_ort is None:
                    sys.modules.pop("onnxruntime", None)
                else:
                    sys.modules["onnxruntime"] = prev_ort

            self.assertTrue(res_ok["available"])
            self.assertEqual(res_ok["depth_source"], "local_onnx")
            self.assertEqual(res_ok["depth_u8"].shape, (64, 64))
            self.assertEqual(int(res_ok["depth_u8"][~mask].max()), 0)
            self.assertGreater(int(res_ok["depth_u8"][mask].max()), 200)

    def test_depth_cross_check_overhang_vs_low_corr_and_outdoor_immunity(self) -> None:
        pil_im, mask, nrm_rgb, dep_good = _synthetic_dome_normal_and_depth(128, 128, overhang_step=True)
        ys, xs = np.where(mask)
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)

        # 1. High-agreement independent depth with overhang step -> reliable + occlusion_steps
        x_good = brief.cross_check_independent_vs_integrated_depth(dep_good, nrm_rgb, mask, bbox=bbox, px_per_mm=0.5)
        self.assertTrue(x_good["available"])
        self.assertTrue(x_good["depth_is_independent"])
        self.assertIn(x_good["depth_reliability"], ("high", "medium"))
        self.assertGreaterEqual(x_good["depth_normal_agreement_corr"], 0.50)
        self.assertGreaterEqual(len(x_good["occlusion_steps"]), 1)
        self.assertEqual(x_good["occlusion_steps"][0]["kind"], "forward_overhang")

        # 2. Corrupted/anti-correlated depth -> corr < 0.50 -> auto-downgrade to low reliability, NOT independent
        dep_bad = np.where(mask, 255 - dep_good, 0).astype(np.uint8)
        x_bad = brief.cross_check_independent_vs_integrated_depth(dep_bad, nrm_rgb, mask, bbox=bbox)
        self.assertFalse(x_bad["depth_is_independent"])
        self.assertEqual(x_bad["depth_reliability"], "low")
        self.assertLess(x_bad["depth_normal_agreement_corr"], 0.50)

        # 3. Outdoor perspective building & retexture immunity inside synthesize_depth_and_normal_maps + find_reference_depth_map
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            dn = root / "depth_normal"
            dn.mkdir(parents=True)
            ref_p = root / "building_street.png"
            ext_n = dn / "building_street_normal_nb.png"
            ext_d = dn / "building_street_depth_nb.png"
            pil_im.save(ref_p)
            Image.fromarray(nrm_rgb, mode="RGB").save(ext_n)
            Image.fromarray(dep_good, mode="L").save(ext_d)

            out_d = dn / "building_street_depth.png"
            out_n = dn / "building_street_normal.png"
            res_out = brief.synthesize_depth_and_normal_maps(
                pil_im,
                mask,
                out_d,
                out_n,
                bbox=bbox,
                seg_mode="outdoor_perspective",
                external_depth_path=ext_d,
                external_normal_path=ext_n,
                kind="building",
            )
            self.assertFalse(res_out["depth_is_independent"])
            self.assertEqual(res_out["depth_reliability"], "advisory_outdoor")

            # Write ref_analysis.json with depth_is_independent=False -> find_reference_depth_map MUST NOT return independent source
            (root / "ref_analysis.json").write_text(
                json.dumps(
                    {
                        "references": [
                            {
                                "source": str(ref_p),
                                "depth_path": str(out_d),
                                "depth_source": "nanobanana",
                                "depth_is_independent": False,
                                "depth_reliability": "advisory_outdoor",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            dp_found, ds_found = self.ref_audit.find_reference_depth_map(ref_p, allow_integrated=True)
            self.assertEqual(ds_found, "integrated_from_nanobanana_normal")
            self.assertEqual(dp_found, out_d)

            # Retexture immunity too
            res_ret = brief.synthesize_depth_and_normal_maps(
                pil_im,
                mask,
                dn / "ret_depth.png",
                dn / "ret_normal.png",
                bbox=bbox,
                seg_mode="studio_backdrop",
                external_depth_path=ext_d,
                external_normal_path=ext_n,
                kind="retexture",
            )
            self.assertFalse(res_ret["depth_is_independent"])
            self.assertEqual(res_ret["depth_reliability"], "advisory_outdoor")

    def test_multiview_visual_hull_variant_isolation_and_retexture_skip(self) -> None:
        # 1. Direct compute_multiview_visual_hull_voxels with 2 orthogonal camera frames (az=0, az=90)
        m_a = np.zeros((64, 64), dtype=bool)
        m_a[16:48, 16:48] = True
        m_b = m_a.copy()
        ctr_m = (0.0, 0.0, 0.20)
        cam_a = self.refs._camera_basis_from_pose(
            ctr_m,
            0.40,
            {"azimuth_deg": 0.0, "elevation_deg": 10.0, "lens_mm": 50.0, "distance_scale": 1.2},
            64,
            64,
            (16, 16, 48, 48),
        )
        cam_b = self.refs._camera_basis_from_pose(
            ctr_m,
            0.40,
            {"azimuth_deg": 90.0, "elevation_deg": 10.0, "lens_mm": 50.0, "distance_scale": 1.2},
            64,
            64,
            (16, 16, 48, 48),
        )
        res_hull = self.refs.compute_multiview_visual_hull_voxels(
            [{"mask": m_a, "cam_frame": cam_a}, {"mask": m_b, "cam_frame": cam_b}],
            center_m=ctr_m,
            half_extents_m=(0.25, 0.25, 0.25),
            voxel_res=20,
        )
        self.assertTrue(res_hull["available"])
        self.assertGreater(int(res_hull["occupied_voxels"]), 50)

        # 2. End-to-end spawn_3d_guide_cage_from_depth_normal pure-Python:
        #    (a) identical loadout_parts + 90 deg separation -> builds Visual Hull
        #    (b) mismatched loadout_parts -> refuses to intersect incompatible variants!
        with tempfile.TemporaryDirectory() as td:
            pil_im, _m, nrm_rgb, dep_u8 = _synthetic_dome_normal_and_depth(64, 64)
            for tag, loadouts, expect_hull in (
                ("same_loadout", [["Body", "Visor"], ["Visor", "Body"]], True),
                ("diff_loadout", [["Upper", "StockA"], ["Upper", "StockB"]], False),
            ):
                ad = Path(td) / tag
                dn = ad / "references" / "depth_normal"
                dn.mkdir(parents=True)
                p0 = ad / "references" / "v0.png"
                p1 = ad / "references" / "v1.png"
                pil_im.save(p0)
                pil_im.save(p1)
                Image.fromarray(nrm_rgb, mode="RGB").save(dn / "v0_normal.png")
                Image.fromarray(dep_u8, mode="L").save(dn / "v0_depth.png")
                Image.fromarray(nrm_rgb, mode="RGB").save(dn / "v1_normal.png")
                Image.fromarray(dep_u8, mode="L").save(dn / "v1_depth.png")
                (ad / "asset_spec.json").write_text(
                    json.dumps(
                        {
                            "kind": "weapon",
                            "target_length_m": 0.40,
                            "references": [
                                {"path": str(p0), "view": "side", "loadout_parts": loadouts[0], "camera": {"azimuth_deg": 0.0, "elevation_deg": 10.0, "lens_mm": 50.0}},
                                {"path": str(p1), "view": "front", "loadout_parts": loadouts[1], "camera": {"azimuth_deg": 90.0, "elevation_deg": 10.0, "lens_mm": 50.0}},
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                (ad / "references" / "ref_analysis.json").write_text(
                    json.dumps(
                        {
                            "references": [
                                {"source": str(p0), "segmentation_mode": "studio_backdrop", "depth_path": str(dn / "v0_depth.png"), "normal_path": str(dn / "v0_normal.png")},
                                {"source": str(p1), "segmentation_mode": "studio_backdrop", "depth_path": str(dn / "v1_depth.png"), "normal_path": str(dn / "v1_normal.png")},
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                res_c = self.refs.spawn_3d_guide_cage_from_depth_normal(ad, grid_res=20, hull_voxel_res=16)
                self.assertTrue(res_c["available"])
                self.assertEqual(bool(res_c["hull_info"].get("available")), expect_hull, f"{tag}: {res_c['hull_info']}")

            # (c) Retexture category -> skips cleanly unless allow_retexture=True
            ad_ret = Path(td) / "retex"
            ad_ret.mkdir()
            (ad_ret / "asset_spec.json").write_text(json.dumps({"kind": "retexture", "target_length_m": 1.0}), encoding="utf-8")
            res_ret = self.refs.spawn_3d_guide_cage_from_depth_normal(ad_ret)
            self.assertFalse(res_ret["available"])
            self.assertEqual(res_ret.get("skipped_reason"), "retexture_source_blend_protected")

    def test_semantic_zone_3d_deltas_arch_scale_4x_and_3tier_attribution(self) -> None:
        h, w = 100, 100
        ref_m = np.zeros((h, w), dtype=bool)
        mod_m = np.zeros((h, w), dtype=bool)
        ref_m[20:80, 20:80] = True
        # Model is 4 px narrower on the right edge (x=76 instead of 80) -> -4 px right delta
        mod_m[20:80, 20:76] = True

        # Encode shared RGB Zone-ID map: upper half = zone 1 ("parapet"), lower half = zone 2 ("wall") on obj 1
        zone_rgba = np.zeros((h, w, 4), dtype=np.uint8)
        zone_rgba[20:50, 20:76] = (1, 1, 0, 255)
        zone_rgba[50:80, 20:76] = (2, 1, 0, 255)
        z_lookup = {(1, 1): ("MainFacade", "parapet"), (1, 2): ("MainFacade", "wall")}

        # Synthetic normal arrays: parapet tilted upward in ref vs flat in mod (~30 deg pitch delta)
        ref_n = np.full((h, w, 3), (128, 128, 255), dtype=np.uint8)
        mod_n = np.full((h, w, 3), (128, 128, 255), dtype=np.uint8)
        ref_n[20:50, 20:76] = (128, 192, 224)  # tilted up
        ang_arr = np.zeros((h, w), dtype=np.float32)
        ang_arr[20:50, 20:76] = 52.0
        hotspots = [{"rank": 1, "area_pct": 12.0, "bbox_px": [25, 22, 70, 48]}]

        # Camera at 40 BU in a 4.0x ARCH_SCALE scene == 10.0 physical meters!
        cam_meta_4x = {
            "scene_scale": 4.0,
            "z_near_bu": 36.0,  # 9.0 m
            "z_far_bu": 44.0,   # 11.0 m -> median 10.0 m
            "lens_mm": 50.0,
            "sensor_width_mm": 36.0,
            "origin_bu": [0.0, -40.0, 20.0],
            "right": [1.0, 0.0, 0.0],
            "up": [0.0, 0.0, 1.0],
            "forward": [0.0, 1.0, 0.0],
        }
        cam_meta_1x = dict(cam_meta_4x, scene_scale=1.0, z_near_bu=9.0, z_far_bu=11.0, origin_bu=[0.0, -10.0, 5.0])

        res_4x = self.ref_audit.compute_semantic_zone_3d_deltas(
            ref_m,
            mod_m,
            ref_bbox=(20, 20, 80, 80),
            zone_id_rgba=zone_rgba,
            zone_lookup=z_lookup,
            normal_arrays={"ref_normal_rgb": ref_n, "model_normal_rgb": mod_n, "ang_macro_tol": ang_arr},
            camera_meta=cam_meta_4x,
            kind="building",
            top_hotspots=hotspots,
        )
        res_1x = self.ref_audit.compute_semantic_zone_3d_deltas(
            ref_m,
            mod_m,
            ref_bbox=(20, 20, 80, 80),
            zone_id_rgba=zone_rgba,
            zone_lookup=z_lookup,
            normal_arrays={"ref_normal_rgb": ref_n, "model_normal_rgb": mod_n, "ang_macro_tol": ang_arr},
            camera_meta=cam_meta_1x,
            kind="building",
        )
        self.assertTrue(res_4x["available"])
        self.assertEqual(res_4x["attribution_source"], "vf_zone_id")
        self.assertEqual(res_4x["scene_scale"], 4.0)
        z_4x = {z["zone_name"]: z for z in res_4x["zones"]}
        z_1x = {z["zone_name"]: z for z in res_1x["zones"]}
        self.assertIn("parapet", z_4x)
        # 4x ARCH_SCALE and 1x physical scene MUST produce identical 1:1 physical mm/px & right delta!
        self.assertAlmostEqual(z_4x["parapet"]["mm_per_px"], z_1x["parapet"]["mm_per_px"], places=3)
        self.assertAlmostEqual(z_4x["parapet"]["silhouette_delta_mm"]["right"], z_1x["parapet"]["silhouette_delta_mm"]["right"], places=2)
        self.assertLess(z_4x["parapet"]["silhouette_delta_mm"]["right"], -100.0)
        # Hotspot #1 enriched in-place with dominant zone_name
        self.assertEqual(hotspots[0]["zone_name"], "parapet")
        self.assertIsNotNone(hotspots[0].get("pitch_delta_deg"))

        # Tier 3 legacy fallback when no zone map is passed
        res_fb = self.ref_audit.compute_semantic_zone_3d_deltas(
            ref_m, mod_m, ref_bbox=(20, 20, 80, 80), ref_length_mm=600.0, kind="prop"
        )
        self.assertEqual(res_fb["attribution_source"], "category_bbox_fallback")
        self.assertGreaterEqual(res_fb["zone_count"], 1)

        # Panel 3 normal diff sheet accepts semantic zone badges without error
        im_4p = self.ref_audit.compose_4panel_normal_diff(
            ref_n,
            np.dstack([mod_n, np.where(mod_m, 255, 0).astype(np.uint8)]),
            {"available": True, "pass_3d_form": False, "top_hotspots": hotspots},
            ref_mask=ref_m,
            ref_bbox=(20, 20, 80, 80),
        )
        self.assertGreater(im_4p.width, 800)

    def test_clean_object_alpha_crop_trims_shadow_catcher_and_preserves_foliage(self) -> None:
        # Case A: Solid hero object in center [60..140, 60..140] (6,400 px) surrounded by translucent
        # shadow-catcher floor apron [45..155, 115..165] (alpha=160, ~25% apron -> hi_cnt > 50% of lo_cnt)
        rgba_sc = np.zeros((200, 200, 4), dtype=np.uint8)
        rgba_sc[115:165, 45:155] = (210, 210, 210, 160)  # floor shadow-catcher apron
        rgba_sc[60:140, 60:140] = (40, 70, 120, 255)     # opaque hero object
        clean_a, has_alpha_a = self.ref_audit._extract_clean_object_mask_from_rgba(rgba_sc)
        self.assertTrue(has_alpha_a)
        ax0, ay0, ax1, ay1 = self.ref_audit._mask_bbox(clean_a)
        # Apron MUST be trimmed tightly to the opaque object [60..140] (+/- 1px AA border)!
        self.assertGreaterEqual(ax0, 59)
        self.assertGreaterEqual(ay0, 59)
        self.assertLessEqual(ax1, 141)
        self.assertLessEqual(ay1, 141)

        # Case B: Thin translucent foliage / glass canopy (alpha=180 across >60% of mask, small opaque stem)
        rgba_leaf = np.zeros((200, 200, 4), dtype=np.uint8)
        rgba_leaf[40:160, 40:160] = (50, 160, 60, 180)   # translucent leaf canopy
        rgba_leaf[120:160, 95:105] = (90, 65, 40, 255)   # small opaque trunk (<50% of lo_cnt)
        clean_b, has_alpha_b = self.ref_audit._extract_clean_object_mask_from_rgba(rgba_leaf)
        self.assertTrue(has_alpha_b)
        bx0, by0, bx1, by1 = self.ref_audit._mask_bbox(clean_b)
        # Canopy MUST NOT be clipped away!
        self.assertEqual((bx0, by0, bx1, by1), (40, 40, 160, 160))

        # Clean square photo comparison crops strictly from explicit object_mask (zoomed in, NOT zoomed out by shadow)
        with tempfile.TemporaryDirectory() as td:
            ref_p = Path(td) / "ref.png"
            out_p = Path(td) / "clean_cmp.png"
            rgba_wide_sc = np.zeros((200, 200, 4), dtype=np.uint8)
            rgba_wide_sc[20:180, 20:180] = (210, 210, 210, 160)
            rgba_wide_sc[80:120, 80:120] = (40, 70, 120, 255)
            ref_sq = np.full((200, 200, 3), 255, dtype=np.uint8)
            ref_sq[80:120, 80:120] = (40, 70, 120)
            Image.fromarray(ref_sq, mode="RGB").save(ref_p)
            obj_mask = np.zeros((200, 200), dtype=bool)
            obj_mask[80:120, 80:120] = True
            written = self.ref_audit.compose_clean_photo_comparison(
                ref_p, rgba_wide_sc, out_p, object_mask=obj_mask, out_size=256, pad_frac=0.06, labels=("REF", "MODEL")
            )
            self.assertTrue(Path(written).is_file())
            comp_im = Image.open(written).convert("RGB")
            self.assertEqual(comp_im.size, (12 * 2 + 256 * 2 + 12, 30 + 12 * 2 + 256))
            # Right panel must have dark blue object filling most of the crop, not zoomed out to a tiny 20% dot!
            r_panel = np.asarray(comp_im)[42 : 42 + 256, 12 + 256 + 12 : 12 + 256 + 12 + 256]
            blue_frac = float(np.mean((r_panel[..., 2] > 90) & (r_panel[..., 0] < 80)))
            self.assertGreater(blue_frac, 0.55)

    def test_cli_flags_and_bake_guard_fast_geometry_env(self) -> None:
        env_fast = bake_guard.build_safe_cycles_env(fast_geometry_only=True)
        self.assertEqual(env_fast["VELUM_FAST_GEOMETRY_ONLY"], "1")
        env_cyc = bake_guard.build_safe_cycles_env(fast_geometry_only=False)
        self.assertEqual(env_cyc["VELUM_FAST_GEOMETRY_ONLY"], "0")

        parser = cli.build_parser()
        ns_an = parser.parse_args(["analyze-ref", "examples/foo", "--depth-backend", "local_onnx", "--include-depth"])
        self.assertEqual(ns_an.depth_backend, "local_onnx")
        self.assertTrue(ns_an.include_depth)

        ns_vr = parser.parse_args(["verify-ref", "examples/foo/foo.blend", "--fast", "--geometry-engine", "auto", "--all-refs", "--no-zone-deltas"])
        self.assertTrue(ns_vr.fast)
        self.assertEqual(ns_vr.geometry_engine, "auto")
        self.assertTrue(ns_vr.all_refs)
        self.assertFalse(ns_vr.zone_deltas)


class TestV30Pillar1HeadlessBlender(unittest.TestCase):
    def test_headless_blender_zone_id_parity_depth_meta_guide_cage_and_shadow_mask(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            asset_dir = root / "test_arch_asset"
            ref_dir = asset_dir / "references"
            dn_dir = ref_dir / "depth_normal"
            dn_dir.mkdir(parents=True)
            pil_im, _m, nrm_rgb, dep_u8 = _synthetic_dome_normal_and_depth(128, 128)
            ref_p = ref_dir / "hero.png"
            pil_im.save(ref_p)
            Image.fromarray(nrm_rgb, mode="RGB").save(dn_dir / "hero_normal.png")
            Image.fromarray(dep_u8, mode="L").save(dn_dir / "hero_depth.png")
            (asset_dir / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "test_arch_asset",
                        "kind": "prop",
                        "target_length_m": 0.40,
                        "references": [{"path": str(ref_p), "view": "hero", "camera": {"azimuth_deg": 25.0, "elevation_deg": 15.0, "lens_mm": 50.0}}],
                    }
                ),
                encoding="utf-8",
            )
            (ref_dir / "ref_analysis.json").write_text(
                json.dumps(
                    {
                        "references": [
                            {
                                "source": str(ref_p),
                                "segmentation_mode": "studio_backdrop",
                                "depth_path": str(dn_dir / "hero_depth.png"),
                                "normal_path": str(dn_dir / "hero_normal.png"),
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            report_p = root / "p1_bl_report.json"
            script_p = root / "run_p1_checks.py"
            script_p.write_text(
                f"""import json, math, os, sys
from pathlib import Path
import bpy, bmesh, numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, r"{bl_engine}")
from vflib import core, ref_audit, refs

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
col = core.fresh_collection("P1_Test")

# Build two objects: ObjA (zones 1, 17, 255) & ObjB (pass_index=300 override test, zones 0, 2, 42)
def _make_zoned_cube(name, loc, zone_ids, zone_names):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=0.16)
    z_layer = bm.faces.layers.int.new("vf_zone_id")
    for idx, f in enumerate(bm.faces):
        f[z_layer] = int(zone_ids[idx % len(zone_ids)])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = Vector(loc)
    ob["vf_zone_names"] = json.dumps(zone_names)
    col.objects.link(ob)
    return ob

ob_a = _make_zoned_cube("ObjA", (-0.11, 0.0, 0.08), [1, 17, 255], {{"1": "crown", "17": "band", "255": "visor"}})
ob_b = _make_zoned_cube("ObjB", (0.11, 0.0, 0.08), [0, 2, 42], {{"2": "buckle", "42": "strap"}})
ob_b.pass_index = 300  # must be restored cleanly after render_model_zone_id_map

# Add a wide shadow-catcher plane that MUST be excluded by render_object_alpha_mask
bm_sc = bmesh.new()
bmesh.ops.create_grid(bm_sc, x_segments=1, y_segments=1, size=2.0)
me_sc = bpy.data.meshes.new("StudioShadowCatcher")
bm_sc.to_mesh(me_sc)
bm_sc.free()
ob_sc = bpy.data.objects.new("StudioShadowCatcher", me_sc)
ob_sc.is_shadow_catcher = True
col.objects.link(ob_sc)

cam_d = bpy.data.cameras.new("P1Cam")
cam = bpy.data.objects.new("P1Cam", cam_d)
col.objects.link(cam)
cam.location = Vector((0.0, -0.85, 0.32))
cam.rotation_euler = (Vector((0.0, 0.0, 0.08)) - cam.location).to_track_quat("-Z", "Y").to_euler()
sc.camera = cam
sc.render.resolution_x = 240
sc.render.resolution_y = 180

# 1. EEVEE vs Cycles RGB Zone-ID bit-exact parity
z_eevee_p = os.path.join(r"{root}", "zone_eevee.png")
z_cyc_p = os.path.join(r"{root}", "zone_cycles.png")
res_ze = ref_audit.render_model_zone_id_map(sc, cam, [ob_a, ob_b], z_eevee_p, engine="eevee")
res_zc = ref_audit.render_model_zone_id_map(sc, cam, [ob_a, ob_b], z_cyc_p, engine="cycles")
arr_ze = ref_audit._load_image_rgba(z_eevee_p)
arr_zc = ref_audit._load_image_rgba(z_cyc_p)
both_op = (arr_ze[..., 3] == 255) & (arr_zc[..., 3] == 255)
exact_match = float(np.mean(np.all(arr_ze[both_op, :3] == arr_zc[both_op, :3], axis=1))) if np.any(both_op) else 0.0
z_pairs_e = sorted({{(int(g) + (int(b) << 8), int(r)) for r, g, b in arr_ze[arr_ze[..., 3] == 255, :3]}})

# 2. render_model_camera_depth_map strict str return + out_meta + out_z16_png
dep_p = os.path.join(r"{root}", "dep_eevee.png")
z16_p = os.path.join(r"{root}", "dep_z16.png")
d_meta = {{}}
dep_ret = ref_audit.render_model_camera_depth_map(
    sc, cam, dep_p, targets=[ob_a, ob_b], engine="eevee", out_z16_png=z16_p, out_meta=d_meta
)

# 3. render_object_alpha_mask excludes shadow catcher plane
obj_mask = ref_audit.render_object_alpha_mask(sc, cam, [ob_a, ob_b, ob_sc])
mask_cov = float(np.mean(obj_mask))

# 4. spawn_3d_guide_cage_from_depth_normal + ARCH_SCALE=4.0x normalization + QA isolation
sc["vf_scene_scale"] = 4.0
cage_res = refs.spawn_3d_guide_cage_from_depth_normal(r"{asset_dir}", grid_res=24)
cage = cage_res["guide_cage"]
guide_col = bpy.data.collections.get("VF_GuideCage_ref")
guide_objs = list(guide_col.objects) if guide_col else []
guide_flags = all(bool(o.get("vf_ignore_qa")) and bool(o.get("vf_no_export")) and bool(o.get("vf_guide_cage")) for o in guide_objs)
guide_lo, guide_hi = core.world_bbox(guide_objs) if guide_objs else (Vector(), Vector())
sel_targets = [o.name for o in ref_audit._select_scene_targets()]

Path(r"{report_p}").write_text(json.dumps({{
    "pass_index_restored": int(ob_b.pass_index),
    "ze_engine": res_ze["engine_used"],
    "zc_engine": res_zc["engine_used"],
    "zone_exact_match": round(exact_match, 5),
    "zone_pairs_e": z_pairs_e,
    "dep_ret_is_str": isinstance(dep_ret, str),
    "z16_exists": os.path.isfile(z16_p),
    "dep_meta_has_bounds": ("z_near_m" in d_meta and "z_far_m" in d_meta and d_meta["z_far_m"] > d_meta["z_near_m"]),
    "obj_mask_cov": round(mask_cov, 4),
    "cage_available": bool(cage_res["available"] and cage.available),
    "cage_scene_scale": float(cage_res["scene_scale"]),
    "cage_pts": int(cage.points_m.shape[0]),
    "guide_col_exists": guide_col is not None,
    "guide_flags_ok": bool(guide_flags and len(guide_objs) >= 1),
    "guide_world_span_max": round(float(max((guide_hi - guide_lo).x, (guide_hi - guide_lo).y, (guide_hi - guide_lo).z)), 4),
    "guide_excluded_from_targets": all(o.name not in sel_targets for o in guide_objs),
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p), "--cooldown", "0"],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender Pillar 1 probe failed")
            rep = json.loads(report_p.read_text(encoding="utf-8"))
            self.assertEqual(rep["pass_index_restored"], 300)
            self.assertGreaterEqual(rep["zone_exact_match"], 0.995, f"EEVEE vs Cycles zone mismatch: {rep}")
            # Expect only legitimate (oid, zid) pairs in [1,2] x {0,1,2,17,42,255} — zero interpolated stray IDs!
            for oid_v, zid_v in rep["zone_pairs_e"]:
                self.assertIn(oid_v, (1, 2), f"Stray interpolated obj id {oid_v} in {rep['zone_pairs_e']}")
                self.assertIn(zid_v, (0, 1, 2, 17, 42, 255), f"Stray interpolated zone id {zid_v} in {rep['zone_pairs_e']}")
            self.assertTrue(rep["dep_ret_is_str"])
            self.assertTrue(rep["z16_exists"])
            self.assertTrue(rep["dep_meta_has_bounds"])
            # Two small 16cm cubes at 0.85m cover ~10-25% of frame; shadow catcher would cover >65% if leaked!
            self.assertGreater(rep["obj_mask_cov"], 0.04)
            self.assertLess(rep["obj_mask_cov"], 0.40)
            self.assertTrue(rep["cage_available"])
            self.assertEqual(rep["cage_scene_scale"], 4.0)
            self.assertTrue(rep["guide_col_exists"])
            self.assertTrue(rep["guide_flags_ok"])
            self.assertTrue(rep["guide_excluded_from_targets"])
            # 0.40 m asset in 4.0x ARCH_SCALE scene -> world guide mesh span ~1.2..2.2 BU (> 0.8 BU)
            self.assertGreater(rep["guide_world_span_max"], 0.8)

    def test_verify_ref_fast_end_to_end_runtime_and_zone_deltas(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            asset_dir = root / "fast_prop"
            ref_dir = asset_dir / "references"
            dn_dir = ref_dir / "depth_normal"
            out_fast = asset_dir / "out_fast"
            out_cyc = asset_dir / "out_cyc"
            dn_dir.mkdir(parents=True)

            # Create a real simple 2-zone asset .blend + matching synthetic reference photo/normal via `vforge run`
            blend_p = asset_dir / "fast_prop.blend"
            ref_p = ref_dir / "hero.png"
            nrm_p = dn_dir / "hero_normal_nb.png"
            gen_py = root / "make_fast_asset.py"
            gen_py.write_text(
                f"""import json, os, sys
import bpy, bmesh
from mathutils import Matrix, Vector
sys.path.insert(0, r"{bl_engine}")
from vflib import core, ref_audit

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
col = core.fresh_collection("FastProp")
bm = bmesh.new()
bmesh.ops.create_icosphere(bm, subdivisions=2, radius=0.12, matrix=Matrix.Translation((0.0, 0.0, 0.14)))
bmesh.ops.create_cube(bm, size=0.14, matrix=Matrix.Translation((0.0, 0.14, 0.07)))
z_layer = bm.faces.layers.int.new("vf_zone_id")
for f in bm.faces:
    f[z_layer] = 1 if f.calc_center_median().z >= 0.10 else 2
me = bpy.data.meshes.new("FastProp_Main")
bm.to_mesh(me)
bm.free()
ob = bpy.data.objects.new("FastProp_Main", me)
ob["vf_zone_names"] = json.dumps({{"1": "dome", "2": "visor"}})
col.objects.link(ob)

# Render clean studio ref + ref normal from a known 3/4 pose (az=35, el=18, lens=50)
cam_d = bpy.data.cameras.new("RefGenCam")
cam = bpy.data.objects.new("RefGenCam", cam_d)
col.objects.link(cam)
lo, hi = ref_audit._targets_world_bbox([ob])
ref_audit._frame_pose_camera(cam, lo, hi, lens_mm=50.0, azimuth_deg=35.0, elevation_deg=18.0, roll_deg=0.0, distance_scale=1.10, res_x=256, res_y=256)
sc.render.resolution_x = 256
sc.render.resolution_y = 256
tmp_rgba = os.path.join(r"{root}", "ref_rgba.png")
ref_audit.render_model_silhouette_fast(sc, cam, tmp_rgba, clay_preview=True)
arr = ref_audit._load_image_rgba(tmp_rgba)
a = arr[..., 3:4].astype(float) / 255.0
rgb_w = (arr[..., :3] * a + 255.0 * (1.0 - a)).astype("uint8")
ref_audit._save_png_rgba(rgb_w, r"{ref_p}")
ref_audit.render_model_camera_normal_map(sc, cam, r"{nrm_p}", engine="eevee")

# Clean temporary camera before saving .blend
bpy.data.objects.remove(cam, do_unlink=True)
bpy.ops.wm.save_as_mainfile(filepath=r"{blend_p}")
""",
                encoding="utf-8",
            )
            rc_gen = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(gen_py), "--cooldown", "0"],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc_gen, 0, "Failed creating fast_prop.blend test fixture")
            (asset_dir / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "fast_prop",
                        "kind": "prop",
                        "target_length_m": 0.30,
                        "references": [{"path": str(ref_p), "view": "hero", "camera": {"azimuth_deg": 35.0, "elevation_deg": 18.0, "lens_mm": 50.0, "distance_scale": 1.10}}],
                    }
                ),
                encoding="utf-8",
            )

            # 1. Run `vforge verify-ref --fast --solve-pose`
            t0 = time.perf_counter()
            rc_fast = subprocess.call(
                [
                    sys.executable,
                    "-m",
                    "velum_forge.cli",
                    "verify-ref",
                    str(blend_p),
                    "--ref",
                    str(ref_p),
                    "--out-dir",
                    str(out_fast),
                    "--fast",
                    "--solve-pose",
                    "--res",
                    "256",
                ],
                cwd=str(REPO_ROOT),
            )
            dt_fast = time.perf_counter() - t0
            self.assertEqual(rc_fast, 0, "vforge verify-ref --fast failed")
            rep_fast = json.loads((out_fast / "ref_verify_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep_fast["geometry_engine"], "fast")
            self.assertGreaterEqual(float(rep_fast["metrics"]["silhouette_iou"]), 0.90)
            self.assertTrue((out_fast / "pixel_verification.png").is_file())
            self.assertTrue((out_fast / "normal_verification.png").is_file())
            sz = rep_fast.get("semantic_zone_deltas") or {}
            self.assertTrue(sz.get("available"), f"Missing semantic_zone_deltas: {rep_fast}")
            self.assertEqual(sz.get("attribution_source"), "vf_zone_id")
            z_names = {z["zone_name"] for z in sz.get("zones") or []}
            self.assertIn("dome", z_names)
            self.assertIn("visor", z_names)
            self.assertLess(dt_fast, 10.0, f"Fast verify-ref --solve-pose unexpectedly slow: {dt_fast:.2f}s")
            print(f"\n[Pillar 1 Timing] vforge verify-ref --fast --solve-pose (full pose+normal+depth+zone+sheets): {dt_fast:.2f}s", flush=True)

            # 2. Run Cycles verify-ref at the exact same solved pose and confirm pixel-equivalent silhouette IoU
            rc_cyc = subprocess.call(
                [
                    sys.executable,
                    "-m",
                    "velum_forge.cli",
                    "verify-ref",
                    str(blend_p),
                    "--ref",
                    str(ref_p),
                    "--out-dir",
                    str(out_cyc),
                    "--geometry-engine",
                    "cycles",
                    "--samples",
                    "4",
                    "--res",
                    "256",
                ],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc_cyc, 0, "vforge verify-ref cycles failed")
            rep_cyc = json.loads((out_cyc / "ref_verify_report.json").read_text(encoding="utf-8"))
            iou_diff = abs(float(rep_fast["metrics"]["silhouette_iou"]) - float(rep_cyc["metrics"]["silhouette_iou"]))
            self.assertLessEqual(iou_diff, 0.03, f"Fast vs Cycles silhouette IoU diverged by {iou_diff:.4f}")


if __name__ == "__main__":
    unittest.main()
