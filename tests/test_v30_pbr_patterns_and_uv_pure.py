"""Pure-Python Unit Tests for Velum Forge v3.0 Pillar 3 Core Libraries (`vflib.pbr_patterns` & `vflib.uv`).

Verifies:
  1. All 18 physical mm-calibrated micro-pattern generators across all 5 families pass
     `velum_forge.pbr_audit.validate_pbr_textures` (zero major albedo/roughness/metallic/normal defects).
  2. Resolution-independent physical slope normals (`height_to_opengl_normal_mm`): identical normal
     tilt angle across 1x vs 2x `px_per_mm` and exact OpenGL `+X` right / `+Y` up / `+Z` out polarity.
  3. Automatic Nyquist anti-moire attenuation when `pitch_mm * px_per_mm < 3.2`.
  4. Seamless periodic wrap boundary continuity on XY-tileable and X-tileable patterns.
  5. Reoriented Normal Mapping (`rnm_blend_normals`) unit-length & additive relief behavior.
  6. Gutter-bounded 2x-SSAA `compose_atlas_from_zones` + atomic 8-bit & 16-bit PNG writes.
  7. Declarative hero-weighted UV auto-packer (`vflib.uv.pack_hero_weighted_atlas`):
       - `>= 65%` atlas utilization across realistic multi-zone UGC / weapon / arch / retexture layouts
       - `0` overlaps, strictly inside `[0.002, 0.998]`, gutter `>= max(4 px, gutter_px)`
       - `isolation_strict=True` enforces pairwise gap `>= 0.008` (Gotcha #22)
       - `upright=True` guarantees `rotated[name] == False`
       - Aspect distortion strictly `< 2.0x` (`< 2.2x` Gotcha #21 cap)
       - Hard `min_px_per_mm` hero protection, feasibility warning when oversubscribed, and `ZERO_UV` 4x4 px floor.
"""
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path
import sys
import tempfile
import types
import unittest

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
VFLIB_DIR = REPO_ROOT / "engine" / "blender" / "vflib"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import velum_forge  # noqa: E402
from velum_forge import pbr_audit, references, scaffold  # noqa: E402


def _load_pure_vflib_module(stem: str):
    mod_path = VFLIB_DIR / f"{stem}.py"
    spec = importlib.util.spec_from_file_location(f"_vf_pure_test_{stem}", str(mod_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


pbr_patterns = _load_pure_vflib_module("pbr_patterns")
vf_uv = _load_pure_vflib_module("uv")
vf_mats = _load_pure_vflib_module("mats")
vf_bake = _load_pure_vflib_module("bake")


class TestPBRPatternsV30(unittest.TestCase):
    def test_all_18_generators_registered_and_pass_pbr_audit(self) -> None:
        self.assertEqual(len(pbr_patterns.PATTERN_GENERATORS), 18)

        # Synthetic crisp medallion mask for `metal_die_struck_relief`
        yy, xx = np.mgrid[0:128, 0:128].astype(np.float32)
        cx = cy = 64.0
        r = np.hypot(xx - cx, yy - cy)
        med_mask = np.clip((38.0 - r) / 4.0, 0.0, 1.0)
        med_mask = np.where((r > 18.0) & (r < 24.0), 0.15, med_mask).astype(np.float32)

        calls = {
            "woven_twill_serge": lambda: pbr_patterns.woven_twill_serge(60.0, 60.0, 2.0, base_hex="#151B2B", topstitch_v=0.84),
            "woven_ribbed_mohair": lambda: pbr_patterns.woven_ribbed_mohair(80.0, 40.0, 2.0, base_hex="#201B18"),
            "woven_bullion_braid": lambda: pbr_patterns.woven_bullion_braid(80.0, 32.0, 2.5, base_hex="#D6A035"),
            "woven_canvas_linen": lambda: pbr_patterns.woven_canvas_linen(120.0, 120.0, 1.0, base_hex="#EAE4D8", stripe_hex="#1B5E4A", stripe_pitch_mm=40.0),
            "leather_patent_bound_welt": lambda: pbr_patterns.leather_patent_bound_welt(96.0, 48.0, 2.0, base_hex="#14161B"),
            "leather_pebbled_matte": lambda: pbr_patterns.leather_pebbled_matte(64.0, 64.0, 2.0, stitch_rows_v=(0.18, 0.82)),
            "quilted_satin_liner": lambda: pbr_patterns.quilted_satin_liner(108.0, 108.0, 1.2, base_hex="#141E3A"),
            "metal_coated_finish": lambda: pbr_patterns.metal_coated_finish(64.0, 64.0, 2.0, finish="anodized", base_hex="#22262C"),
            "metal_brushed": lambda: pbr_patterns.metal_brushed(80.0, 80.0, 1.6, base_hex="#C6CACE"),
            "metal_knurling": lambda: pbr_patterns.metal_knurling(48.0, 48.0, 3.0, kind="diamond", pitch_mm=1.6),
            "metal_die_struck_relief": lambda: pbr_patterns.metal_die_struck_relief(med_mask, 38.1, 38.1, 3.4),
            "arch_stucco_plaster": lambda: pbr_patterns.arch_stucco_plaster(600.0, 600.0, 0.22),
            "arch_masonry_tile": lambda: pbr_patterns.arch_masonry_tile(600.0, 450.0, 0.30),
            "arch_brushed_concrete": lambda: pbr_patterns.arch_brushed_concrete(800.0, 800.0, 0.16, joint_grid_mm=400.0),
            "arch_wood_planks": lambda: pbr_patterns.arch_wood_planks(1200.0, 560.0, 0.16),
            "arch_pebbled_stone_granite": lambda: pbr_patterns.arch_pebbled_stone_granite(240.0, 240.0, 0.55),
            "organic_fish_scales": lambda: pbr_patterns.organic_fish_scales(130.0, 100.0, 1.2),
            "organic_skin_pores": lambda: pbr_patterns.organic_skin_pores(64.0, 64.0, 2.0),
        }
        self.assertEqual(set(calls.keys()), set(pbr_patterns.PATTERN_GENERATORS.keys()))

        with tempfile.TemporaryDirectory(prefix="vf_pat_audit_") as td:
            td_p = Path(td)
            for name, fn in calls.items():
                pat = fn()
                self.assertEqual(pat.color_srgb.dtype, np.uint8)
                self.assertEqual(pat.normal_opengl.dtype, np.uint8)
                self.assertEqual(pat.roughness.dtype, np.uint8)
                self.assertEqual(pat.metalness.dtype, np.uint8)
                self.assertEqual(pat.height.dtype, np.float32)

                # Unit-length normal verification across every pixel
                nvec = pat.normal_opengl.astype(np.float32) / 127.5 - 1.0
                nlen = np.sqrt(np.sum(nvec * nvec, axis=-1))
                self.assertTrue(np.all((nlen >= 0.94) & (nlen <= 1.06)), f"{name}: non-unit normals min={nlen.min():.3f} max={nlen.max():.3f}")
                self.assertTrue(np.all(nvec[..., 2] > 0.0), f"{name}: negative Z normal")

                paths = pat.save_all(td_p / name, name, save_height_16bit=(name == "metal_die_struck_relief"))
                for mk in ("Color", "Normal", "Roughness", "Metalness"):
                    self.assertTrue(paths[mk].is_file() and paths[mk].stat().st_size > 60, f"{name}: missing/empty {mk}")
                if name == "metal_die_struck_relief":
                    self.assertTrue(paths["Height"].is_file() and paths["Height"].stat().st_size > 100)

                # Validate directly against `velum_forge.pbr_audit.validate_pbr_textures`!
                audit = pbr_audit.validate_pbr_textures(
                    albedo_path=paths["Color"],
                    roughness_path=paths["Roughness"],
                    metallic_path=paths["Metalness"],
                    normal_path=paths["Normal"],
                    kind="ugc",
                )
                self.assertTrue(
                    audit["passed"],
                    f"{name} failed pbr_audit (score={audit['score']}): {audit['issues']}",
                )
                # Ensure zero major issues AND zero metallic midtone issues
                majors = [i for i in audit["issues"] if i["severity"] == "major"]
                self.assertEqual(majors, [], f"{name} major pbr_audit issues: {majors}")

        # Gotcha #12 metadata tag check on canvas/linen
        canvas_pat = calls["woven_canvas_linen"]()
        self.assertAlmostEqual(float(canvas_pat.meta["specular_ior_level"]), 0.07, places=3)

    def test_opengl_normal_polarity_and_resolution_independence(self) -> None:
        # Ramp rising toward +X (right) -> outward normal points -X (R < 128)
        w_mm = 10.0
        for px_per_mm in (4.0, 8.0):
            n = int(round(w_mm * px_per_mm))
            x_mm = np.linspace(0.0, w_mm, n, dtype=np.float32)[None, :]
            y_mm = np.linspace(w_mm, 0.0, n, dtype=np.float32)[:, None]  # row 0 = +Y top
            # 30-degree slope rising in +X: dh/dx = tan(30 deg)
            slope = math.tan(math.radians(30.0))
            h_x = np.broadcast_to(x_mm * slope, (n, n))
            nrm_x = pbr_patterns.height_to_opengl_normal_mm(h_x, px_per_mm, tile_x=False, tile_y=False)
            mid = nrm_x[n // 2, n // 2].astype(np.float32) / 127.5 - 1.0
            tilt_deg = math.degrees(math.atan2(-mid[0], mid[2]))
            self.assertAlmostEqual(tilt_deg, 30.0, delta=1.5, msg=f"X-slope mismatch at {px_per_mm} px/mm")
            self.assertLess(int(nrm_x[n // 2, n // 2, 0]), 90)  # -X normal -> R < 128

            # 30-degree slope rising toward +Y (top of image, row 0) -> outward normal points -Y (G < 128)
            h_y = np.broadcast_to(y_mm * slope, (n, n))
            nrm_y = pbr_patterns.height_to_opengl_normal_mm(h_y, px_per_mm, tile_x=False, tile_y=False)
            mid_y = nrm_y[n // 2, n // 2].astype(np.float32) / 127.5 - 1.0
            tilt_y_deg = math.degrees(math.atan2(-mid_y[1], mid_y[2]))
            self.assertAlmostEqual(tilt_y_deg, 30.0, delta=1.5, msg=f"Y-slope mismatch at {px_per_mm} px/mm")
            self.assertLess(int(nrm_y[n // 2, n // 2, 1]), 90)  # OpenGL +Y up -> rising top tilts -Y (G < 128)

    def test_nyquist_anti_moire_guard(self) -> None:
        # Sub-Nyquist wool serge (0.65 mm pitch at 1.0 px/mm = 0.65 px/cycle < 1.2 -> att == 0.0)
        low_res = pbr_patterns.woven_twill_serge(80.0, 80.0, 1.0, weave_pitch_mm=0.65, supersample=1)
        # Mid-transition (0.65 mm pitch at 3.5 px/mm = 2.275 px/cycle -> 0 < att < 1)
        mid_res = pbr_patterns.woven_twill_serge(40.0, 40.0, 3.5, weave_pitch_mm=0.65, supersample=1)
        # Well-resolved (0.65 mm pitch at 6.0 px/mm = 3.9 px/cycle > 3.2 -> att == 1.0)
        hi_res = pbr_patterns.woven_twill_serge(24.0, 24.0, 6.0, weave_pitch_mm=0.65, supersample=1)

        self.assertEqual(low_res.meta["nyquist_att"], 0.0)
        self.assertGreater(mid_res.meta["nyquist_att"], 0.1)
        self.assertLess(mid_res.meta["nyquist_att"], 0.9)
        self.assertEqual(hi_res.meta["nyquist_att"], 1.0)
        # Even at sub-Nyquist 1K scale, isotropic micro-nap maintains healthy roughness/normal variance
        self.assertGreater(float(np.std(low_res.roughness)), 1.5)

    def test_periodic_seamless_tiling_boundaries(self) -> None:
        # XY-tileable patterns must have smooth boundary continuity across col 0 <-> col -1 and row 0 <-> row -1
        for pat in (
            pbr_patterns.woven_ribbed_mohair(72.0, 36.0, 2.0, supersample=1),
            pbr_patterns.quilted_satin_liner(90.0, 90.0, 1.2, supersample=1),
            pbr_patterns.arch_stucco_plaster(400.0, 400.0, 0.25, supersample=1),
            pbr_patterns.arch_pebbled_stone_granite(200.0, 200.0, 0.5, supersample=1),
        ):
            h = pat.height
            # Compare wrap-edge jump to interior neighbor step (seamless periodic torus has zero step jump!)
            int_dx = float(np.mean(np.abs(h[:, 1:] - h[:, :-1])))
            wrap_dx = float(np.mean(np.abs(h[:, 0] - h[:, -1])))
            int_dy = float(np.mean(np.abs(h[1:, :] - h[:-1, :])))
            wrap_dy = float(np.mean(np.abs(h[0, :] - h[-1, :])))
            self.assertLessEqual(wrap_dx, int_dx * 2.2 + 0.02, f"{pat.meta['family']} X-seam jump too large")
            self.assertLessEqual(wrap_dy, int_dy * 2.2 + 0.02, f"{pat.meta['family']} Y-seam jump too large")

    def test_rnm_blend_normals_and_atlas_composition(self) -> None:
        pat_a = pbr_patterns.woven_ribbed_mohair(64.0, 32.0, 2.0, supersample=1)
        pat_b = pbr_patterns.leather_pebbled_matte(64.0, 64.0, 2.0, supersample=1)
        flat = np.full(pat_b.normal_opengl.shape, (128, 128, 255), dtype=np.uint8)

        # Blending detail onto flat normal must reproduce detail within 2/255
        blended_id = pbr_patterns.rnm_blend_normals(flat, pat_b.normal_opengl)
        self.assertLess(float(np.mean(np.abs(blended_id.astype(np.float32) - pat_b.normal_opengl.astype(np.float32)))), 1.5)

        # Blending two non-flat normals stays unit-length with positive Z
        blended_2 = pbr_patterns.rnm_blend_normals(pat_a.normal_opengl, pat_b.normal_opengl)
        nv = blended_2.astype(np.float32) / 127.5 - 1.0
        nlen = np.sqrt(np.sum(nv * nv, axis=-1))
        self.assertTrue(np.all((nlen >= 0.94) & (nlen <= 1.06)))
        self.assertTrue(np.all(nv[..., 2] > 0.0))

        # Compose 2-zone 2x-SSAA atlas and verify atomic write + pbr_audit
        boxes = {
            "mohair": (0.012, 0.510, 0.988, 0.988),
            "leather": (0.012, 0.012, 0.988, 0.490),
        }
        with tempfile.TemporaryDirectory(prefix="vf_atlas_comp_") as td:
            res = pbr_patterns.compose_atlas_from_zones(
                boxes,
                {"mohair": pat_a, "leather": pat_b},
                res=256,
                supersample=2,
                out_dir=td,
                prefix="T_TestAtlas",
                save_height_16bit=True,
            )
            self.assertEqual(res["Color"].shape, (256, 256, 3))
            self.assertEqual(res["Normal"].shape, (256, 256, 3))
            for k in ("Color", "Normal", "Roughness", "Metalness", "Height"):
                self.assertTrue(res["paths"][k].is_file() and res["paths"][k].stat().st_size > 100)
            audit = pbr_audit.validate_pbr_textures(
                albedo_path=res["paths"]["Color"],
                roughness_path=res["paths"]["Roughness"],
                metallic_path=res["paths"]["Metalness"],
                normal_path=res["paths"]["Normal"],
                kind="ugc",
            )
            self.assertTrue(audit["passed"], audit["issues"])


        # Blend + compose + atomic save must also work with Pillow unavailable (Blender bundled Python fallback)
        orig_img = pbr_patterns.Image
        try:
            pbr_patterns.Image = None
            pat_nopil = pbr_patterns.woven_twill_serge(60.0, 60.0, 2.0, supersample=2)
            with tempfile.TemporaryDirectory(prefix="vf_nopil_") as td_np:
                np_paths = pat_nopil.save_all(td_np, "nopil", save_height_16bit=True)
                for k in ("Color", "Normal", "Roughness", "Metalness", "Height"):
                    self.assertTrue(np_paths[k].is_file() and np_paths[k].stat().st_size > 60)
                aud_np = pbr_audit.validate_pbr_textures(
                    albedo_path=np_paths["Color"],
                    roughness_path=np_paths["Roughness"],
                    metallic_path=np_paths["Metalness"],
                    normal_path=np_paths["Normal"],
                    kind="ugc",
                )
                self.assertTrue(aud_np["passed"], aud_np["issues"])
        finally:
            pbr_patterns.Image = orig_img

    def test_compose_atlas_touching_boxes_zero_bleed_and_linear_downsampling(self) -> None:
        # Touching boxes (min_gutter_uv == 0.0) must clamp pad_px_work -> 0 so edge dilation never bleeds
        h, w = 128, 64
        n_flat = np.zeros((h, w, 3), dtype=np.uint8)
        n_flat[..., 0] = 128
        n_flat[..., 1] = 128
        n_flat[..., 2] = 255
        r_const = np.full((h, w), 128, dtype=np.uint8)
        m_zero = np.zeros((h, w), dtype=np.uint8)
        h_mid = np.full((h, w), 0.5, dtype=np.float32)

        c_red = np.zeros((h, w, 3), dtype=np.uint8)
        c_red[..., 0] = int(round(float(pbr_patterns.linear_to_srgb(0.85)) * 255.0))
        c_red[..., 1] = int(round(float(pbr_patterns.linear_to_srgb(0.02)) * 255.0))
        c_red[..., 2] = int(round(float(pbr_patterns.linear_to_srgb(0.02)) * 255.0))

        # High-contrast 1px checkerboard (0 vs 255) at exact work_res box size (128x64) -> 2x SSAA averages 0.0 & 1.0 in linear light!
        yy, xx = np.mgrid[0:h, 0:w]
        chk = (((yy + xx) & 1) * 255).astype(np.uint8)
        c_chk = np.stack([chk, chk, chk], axis=-1)

        pat_red = pbr_patterns.PBRPatternSet(c_red, n_flat, r_const, m_zero, h_mid)
        pat_chk = pbr_patterns.PBRPatternSet(c_chk, n_flat, r_const, m_zero, h_mid)

        boxes = {
            "left_red": (0.0, 0.0, 0.5, 1.0),
            "right_chk": (0.5, 0.0, 1.0, 1.0),
        }
        res = pbr_patterns.compose_atlas_from_zones(
            boxes,
            {"left_red": pat_red, "right_chk": pat_chk},
            res=64,
            supersample=2,
            pad_px=6,
        )
        self.assertEqual(res["atlas"].meta["pad_px_work"], 0)
        color = res["Color"].astype(np.float32) / 255.0
        # Column 31 (left edge of seam) must stay cleanly red with zero bleed from right checkerboard
        self.assertGreater(float(color[:, 31, 0].mean()), 0.85)
        self.assertLess(float(color[:, 31, 2].mean()), 0.20)
        # Interior of right half: 50/50 linear average of 0.0 & 1.0 encodes to sRGB ~0.7354 (NOT naive sRGB 0.50!)
        right_mean = float(color[8:56, 40:56, 0].mean())
        self.assertGreater(right_mean, 0.68, f"Expected linear-space sRGB ~0.735, got {right_mean:.3f}")
        self.assertLess(right_mean, 0.78)


class TestHeroWeightedUVPackerV30(unittest.TestCase):
    def _assert_atlas_invariants(
        self,
        zones: list,
        packed,
        *,
        min_util: float = 0.65,
        expected_min_gap: float | None = None,
    ) -> None:
        self.assertEqual(set(packed.boxes.keys()), {z.name for z in zones})
        self.assertGreaterEqual(packed.utilization, min_util, f"Low utilization: {packed.utilization:.3f}")

        min_px_uv = 4.0 / float(packed.res)
        for z in zones:
            u0, v0, u1, v1 = packed.boxes[z.name]
            self.assertGreaterEqual(u0, 0.002 - 1e-6)
            self.assertGreaterEqual(v0, 0.002 - 1e-6)
            self.assertLessEqual(u1, 0.998 + 1e-6)
            self.assertLessEqual(v1, 0.998 + 1e-6)
            self.assertGreaterEqual(u1 - u0, min_px_uv - 1e-6, f"{z.name} collapsed in U")
            self.assertGreaterEqual(v1 - v0, min_px_uv - 1e-6, f"{z.name} collapsed in V")
            if z.upright:
                self.assertFalse(packed.rotated[z.name], f"Upright zone {z.name} rotated!")
            if z.aspect_lock is not None:
                target_ar = (1.0 / z.aspect_lock) if packed.rotated[z.name] else z.aspect_lock
                actual_ar = (u1 - u0) / max(v1 - v0, 1e-9)
                dist = max(actual_ar / target_ar, target_ar / actual_ar)
                self.assertLess(dist, 2.0, f"{z.name} aspect distortion {dist:.2f}x >= 2.0x")

        # Exact zero-overlap & pairwise gutter verification
        names = [z.name for z in zones]
        req_gap = expected_min_gap if expected_min_gap is not None else max(4.0, float(packed.gutter_px)) / float(packed.res)
        for i in range(len(names)):
            au0, av0, au1, av1 = packed.boxes[names[i]]
            for j in range(i + 1, len(names)):
                bu0, bv0, bu1, bv1 = packed.boxes[names[j]]
                gap = max(bu0 - au1, au0 - bu1, bv0 - av1, av0 - bv1)
                self.assertGreaterEqual(
                    gap,
                    req_gap - 1e-5,
                    f"Zones {names[i]} & {names[j]} overlap or violate gutter (gap={gap:.5f} < {req_gap:.5f})",
                )

    def test_asu_cap_ugc_hero_layout_isolation_strict(self) -> None:
        # Realistic 15-zone Army ASU Cap 1024x1024 Roblox UGC layout
        zones = [
            vf_uv.UVZoneSpec("medallion", 0.0017, importance=6.0, min_px_per_mm=7.5, upright=True, aspect_lock=1.0),
            vf_uv.UVZoneSpec("medallion_back", 0.0012, importance=0.4, upright=False, aspect_lock=1.0),
            vf_uv.UVZoneSpec("button_l", 0.00018, importance=3.0, min_px_per_mm=4.0, upright=True, aspect_lock=1.0),
            vf_uv.UVZoneSpec("button_r", 0.00018, importance=3.0, min_px_per_mm=4.0, upright=True, aspect_lock=1.0),
            vf_uv.UVZoneSpec("strap", 0.0042, importance=1.6, upright=True, aspect_lock=3.0),
            vf_uv.UVZoneSpec("keeper_l", 0.0006, importance=1.2, upright=True, aspect_lock=2.5),
            vf_uv.UVZoneSpec("keeper_r", 0.0006, importance=1.2, upright=True, aspect_lock=2.5),
            vf_uv.UVZoneSpec("visor_top", 0.0110, importance=2.5, min_px_per_mm=2.5, upright=True, aspect_lock=2.2),
            vf_uv.UVZoneSpec("gold_braid", 0.0085, importance=2.8, min_px_per_mm=2.5, upright=True, aspect_lock=6.0),
            vf_uv.UVZoneSpec("mohair_band", 0.0190, importance=1.8, upright=True, aspect_lock=5.0),
            vf_uv.UVZoneSpec("crown_side", 0.0520, importance=1.0, upright=True, aspect_lock=1.8),
            vf_uv.UVZoneSpec("crown_top", 0.0360, importance=0.9, upright=False, aspect_lock=1.0),
            vf_uv.UVZoneSpec("liner_dome", 0.0300, importance=1.0, upright=True, aspect_lock=1.0),
            vf_uv.UVZoneSpec("sweatband", 0.0160, importance=0.6, upright=True, aspect_lock=1.2),
            vf_uv.UVZoneSpec("undervisor", 0.0105, importance=0.4, upright=False, aspect_lock=1.2),
        ]
        packed = vf_uv.pack_hero_weighted_atlas(zones, res=1024, gutter_px=8, isolation_strict=True)
        self._assert_atlas_invariants(zones, packed, min_util=0.65, expected_min_gap=0.008)
        # Hero medallion MUST achieve dramatically higher px/mm than low-importance undervisor
        self.assertGreater(packed.achieved_px_per_mm["medallion"], packed.achieved_px_per_mm["undervisor"] * 4.0)
        self.assertGreaterEqual(packed.achieved_px_per_mm["medallion"], 7.0)

    def test_building_mixed_signage_and_reserved_glass_layout(self) -> None:
        zones = [
            vf_uv.UVZoneSpec("storefront_sign_main", 1.8, importance=4.5, upright=True, aspect_lock=4.0, group="graphic"),
            vf_uv.UVZoneSpec("menu_board", 0.65, importance=3.5, upright=True, aspect_lock=1.5, group="graphic"),
            vf_uv.UVZoneSpec("facade_stucco", 28.0, importance=1.2, upright=False),
            vf_uv.UVZoneSpec("parapet_coping", 4.5, importance=0.9, upright=False),
            vf_uv.UVZoneSpec("base_plinth", 5.2, importance=1.0, upright=True, aspect_lock=3.2),
            vf_uv.UVZoneSpec("window_frames", 3.4, importance=1.0, upright=False),
            vf_uv.UVZoneSpec("reserved_glass", 8.0, importance=0.1, upright=False, group="reserved"),
        ]
        packed = vf_uv.pack_hero_weighted_atlas(zones, res=2048, gutter_px=6, isolation_strict=False)
        self._assert_atlas_invariants(zones, packed, min_util=0.65, expected_min_gap=6.0 / 2048.0)
        # Reserved glass stays compact so opaque geometry + signage keep atlas area
        gbox = packed.boxes["reserved_glass"]
        self.assertLess((gbox[2] - gbox[0]) * (gbox[3] - gbox[1]), 0.01)

    def test_oversubscribed_min_px_per_mm_emits_feasibility_warning_without_crashing(self) -> None:
        # Impossible requirement on 1024px (asking for 10 px/mm over 0.25 m^2 = 250,000 mm^2 -> 25M pixels!)
        zones = [
            vf_uv.UVZoneSpec("giant_plaque_front", 0.25, importance=3.0, min_px_per_mm=10.0, upright=True, aspect_lock=1.25),
            vf_uv.UVZoneSpec("giant_plaque_back", 0.25, importance=2.0, min_px_per_mm=8.0, upright=True, aspect_lock=1.25),
            vf_uv.UVZoneSpec("tiny_pin", 0.00001, importance=0.2, upright=False, aspect_lock=1.0),
        ]
        packed = vf_uv.pack_hero_weighted_atlas(zones, res=1024, gutter_px=8, isolation_strict=True)
        self._assert_atlas_invariants(zones, packed, min_util=0.65, expected_min_gap=0.008)
        self.assertTrue(len(packed.warnings) >= 1, "Expected feasibility warning on oversubscribed min_px_per_mm")

    def test_deterministic_packing(self) -> None:
        zones = [
            vf_uv.UVZoneSpec("a", 0.02, importance=3.0, upright=True, aspect_lock=1.4),
            vf_uv.UVZoneSpec("b", 0.05, importance=1.2, upright=False, aspect_lock=2.1),
            vf_uv.UVZoneSpec("c", 0.01, importance=2.5, upright=True, aspect_lock=0.8),
            vf_uv.UVZoneSpec("d", 0.08, importance=0.7, upright=False),
        ]
        p1 = vf_uv.pack_hero_weighted_atlas(zones, res=1024, gutter_px=6)
        p2 = vf_uv.pack_hero_weighted_atlas(zones, res=1024, gutter_px=6)
        self.assertEqual(p1.boxes, p2.boxes)
        self.assertEqual(p1.rotated, p2.rotated)
        self.assertEqual(p1.utilization, p2.utilization)

    def test_tiny_aspect_locked_and_unlocked_expansion_respect_distortion_cap(self) -> None:
        # Tiny extreme aspect-locked strip (hits min_box_side_uv boost) + unlocked zone (expanded for utilization)
        zones = [
            vf_uv.UVZoneSpec("dominant_body", 2.0, importance=2.0, upright=False),
            vf_uv.UVZoneSpec("unlocked_fill", 0.15, importance=1.2, upright=False, aspect_lock=None),
            vf_uv.UVZoneSpec(
                "tiny_serial_plate",
                1e-6,
                importance=0.1,
                upright=True,
                aspect_lock=5.0,
                max_aspect_distortion=1.01,
            ),
        ]
        packed = vf_uv.pack_hero_weighted_atlas(zones, res=1024, gutter_px=8, isolation_strict=True)
        self._assert_atlas_invariants(zones, packed, min_util=0.65, expected_min_gap=0.008)

        # Tiny aspect_lock=5.0 zone must preserve exact 5:1 aspect (NOT clamped asymmetrically to 1:1!)
        pu0, pv0, pu1, pv1 = packed.boxes["tiny_serial_plate"]
        plate_ar = (pu1 - pu0) / max(pv1 - pv0, 1e-9)
        self.assertAlmostEqual(plate_ar, 5.0, delta=0.15)

        # Unlocked zones (initial AR=1.0) must NEVER exceed 2.0x aspect distortion after utilization expansion
        for uname in ("dominant_body", "unlocked_fill"):
            u0, v0, u1, v1 = packed.boxes[uname]
            ar = (u1 - u0) / max(v1 - v0, 1e-9)
            dist = max(ar, 1.0 / max(ar, 1e-9))
            self.assertLess(dist, 2.0, f"Unlocked zone '{uname}' exceeded 2.0x distortion: {dist:.3f}x")


class TestBakeContextCalibrationAndSpecHygieneV30(unittest.TestCase):
    def test_mats_apply_pbr_calibration_numpy_linear_and_srgb_bounds(self) -> None:
        # 1. uint8 sRGB RGBA array: linear multiply + dielectric [0.0018, 0.85] clamp + alpha preserved
        img_u8 = np.zeros((4, 4, 4), dtype=np.uint8)
        img_u8[..., 0] = 128
        img_u8[..., 1] = 100
        img_u8[..., 2] = 200
        img_u8[..., 3] = 211

        # Strong darkening (0.4x linear) & brightening (3.5x linear hitting dielectric 0.85 cap)
        dark = vf_mats.apply_pbr_calibration(img_u8, {"base_color_mult": (0.4, 0.4, 0.4)}, strength=1.0)
        self.assertEqual(dark.dtype, np.uint8)
        self.assertEqual(dark.shape, img_u8.shape)
        self.assertTrue(np.all(dark[..., 3] == 211))
        self.assertLess(int(dark[0, 0, 0]), 128)
        self.assertGreater(int(dark[0, 0, 0]), 60)

        bright = vf_mats.apply_pbr_calibration(img_u8, {"base_color_mult": (3.5, 3.5, 3.5)}, strength=1.0)
        # Dielectric 0.85 linear cap encodes to sRGB ~0.931 (~237/255), NEVER clipping to 255!
        self.assertLessEqual(int(bright[..., :3].max()), 239)

        # Metallic allows up to 0.98 linear (~253/255)
        bright_met = vf_mats.apply_pbr_calibration(
            img_u8,
            {"base_color_mult": (3.5, 3.5, 3.5), "metallic_target": 0.95},
            strength=1.0,
        )
        self.assertGreater(int(bright_met[0, 0, 2]), 245)

        # Strength=0.0 is an exact no-op on linear float arrays (except physical bounds)
        lin_f = np.full((2, 2, 3), 0.25, dtype=np.float32)
        noop = vf_mats.apply_pbr_calibration(lin_f, {"base_color_mult": (2.5, 0.3, 1.8)}, strength=0.0)
        self.assertTrue(np.allclose(noop, lin_f, atol=1e-5))

        # Extreme multipliers clamped to [0.18, 4.5]
        lin_hi = vf_mats.apply_pbr_calibration(
            np.full((2, 2, 3), 0.10, dtype=np.float32),
            {"base_color_mult": (20.0, 0.01, 1.0)},
            strength=1.0,
        )
        self.assertAlmostEqual(float(lin_hi[0, 0, 0]), 0.45, places=4)
        self.assertAlmostEqual(float(lin_hi[0, 0, 1]), 0.018, places=4)
        self.assertAlmostEqual(float(lin_hi[0, 0, 2]), 0.10, places=4)

    def test_bake_context_precedence_and_report_hygiene(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_bakectx_") as td:
            ad = Path(td) / "service_cap"
            ad.mkdir(parents=True, exist_ok=True)
            references.write_asset_spec(
                ad,
                slug="service_cap",
                title="Service Cap",
                kind="ugc",
                subcategory="hat",
                ugc_type="hat",
                scale_mode="classic",
                prompt="Dress cap",
                bake_res=1024,
                generate_lods=False,
                generate_variants=True,
                variants_count=3,
                detail_tier="high",
                references=[
                    {
                        "filename": "ref_secondary.png",
                        "role": "secondary",
                        "camera": {"type": "PERSP", "azimuth_deg": 90.0, "elevation_deg": 5.0, "lens_mm": 65.0},
                    },
                    {
                        "filename": "ref_hero.png",
                        "role": "primary",
                        "camera": {"type": "PERSP", "azimuth_deg": 28.0, "elevation_deg": 12.0, "lens_mm": 50.0},
                    },
                ],
            )
            spec = json.loads((ad / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(spec["scale_mode"], "classic")

            builder_mod = types.SimpleNamespace(
                UGC_TYPE="hat",
                SCALE_MODE="slender",
                DETAIL_TIER="low",
                BAKE_RES=512,
                DEFAULT_GENERATE_LODS=True,
            )

            # Tier 1: asset_spec beats builder constants, UGC NEVER applies ARCH_SCALE 4x
            ctx_spec = vf_bake.resolve_bake_context(ad, builder_module=builder_mod, argv=[], env={})
            self.assertEqual(ctx_spec.scale_mode, "classic")
            self.assertEqual(ctx_spec.sources["scale_mode"], "asset_spec")
            self.assertEqual(ctx_spec.detail_tier, "high")
            self.assertEqual(ctx_spec.bake_res, 1024)
            self.assertFalse(ctx_spec.generate_lods)
            self.assertTrue(ctx_spec.generate_variants)
            self.assertEqual(ctx_spec.variants_count, 3)
            self.assertEqual(ctx_spec.lighting_mode, "studio_negative_fill")
            self.assertFalse(ctx_spec.apply_arch_scale_4x)
            self.assertEqual(ctx_spec.velum_forge_version, velum_forge.get_velum_forge_version())
            self.assertEqual(ctx_spec.hero_pose["azimuth_deg"], 28.0)
            self.assertEqual(ctx_spec.hero_pose["ref_filename"], "ref_hero.png")

            # Tier 2: VELUM_* env beats asset_spec
            ctx_env = vf_bake.resolve_bake_context(
                ad,
                builder_module=builder_mod,
                argv=[],
                env={
                    "VELUM_SCALE_MODE": "slender",
                    "VELUM_BAKE_RES": "2048",
                    "VELUM_GENERATE_LODS": "1",
                    "VELUM_DETAIL_TIER": "ultra",
                },
            )
            self.assertEqual(ctx_env.scale_mode, "slender")
            self.assertEqual(ctx_env.sources["scale_mode"], "env")
            self.assertEqual(ctx_env.bake_res, 2048)
            self.assertTrue(ctx_env.generate_lods)
            self.assertEqual(ctx_env.detail_tier, "ultra")

            # Tier 3: CLI beats VELUM_* env
            ctx_cli = vf_bake.resolve_bake_context(
                ad,
                builder_module=builder_mod,
                argv=["--scale-mode", "normal", "--res", "512", "--no-lods", "--ref-index", "0"],
                env={"VELUM_SCALE_MODE": "slender", "VELUM_BAKE_RES": "2048", "VELUM_GENERATE_LODS": "1"},
            )
            self.assertEqual(ctx_cli.scale_mode, "normal")
            self.assertEqual(ctx_cli.sources["scale_mode"], "cli")
            self.assertEqual(ctx_cli.bake_res, 512)
            self.assertFalse(ctx_cli.generate_lods)
            self.assertEqual(ctx_cli.hero_pose["azimuth_deg"], 90.0)

            # build_bake_report writes atomic valid JSON with canonical version & scale_mode
            rep_path = ad / "variants_and_lods_report.json"
            rep = vf_bake.build_bake_report(ctx_cli, out_path=rep_path)
            self.assertTrue(rep_path.is_file())
            rep_disk = json.loads(rep_path.read_text(encoding="utf-8"))
            self.assertEqual(rep_disk["velum_forge_version"], velum_forge.__version__)
            self.assertEqual(rep_disk["scale_mode"], "normal")
            self.assertEqual(rep["hero_pose"]["azimuth_deg"], 90.0)

            # Verify canonical_studio role selection & weapon/retexture ARCH_SCALE=4x immunity + retexture 1K default
            ad_w = Path(td) / "smg_weapon"
            ad_w.mkdir(parents=True, exist_ok=True)
            (ad_w / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "smg_weapon",
                        "kind": "weapon",
                        "apply_arch_scale_4x": True,
                        "references": [
                            {"filename": "outdoor.png", "role": "secondary_environment", "camera": {"azimuth_deg": 10.0}},
                            {"filename": "studio.png", "role": "canonical_studio", "camera": {"azimuth_deg": 42.0, "lens_mm": 85.0}},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            ctx_w = vf_bake.resolve_bake_context(ad_w, argv=[], env={"VELUM_APPLY_ARCH_SCALE_4X": "1"})
            self.assertFalse(ctx_w.apply_arch_scale_4x)
            self.assertEqual(ctx_w.hero_pose["azimuth_deg"], 42.0)
            self.assertEqual(ctx_w.hero_pose["ref_filename"], "studio.png")

            ad_r = Path(td) / "retex_stone"
            ad_r.mkdir(parents=True, exist_ok=True)
            (ad_r / "asset_spec.json").write_text(json.dumps({"slug": "retex_stone", "kind": "retexture"}), encoding="utf-8")
            ctx_r = vf_bake.resolve_bake_context(ad_r, argv=[], env={"VELUM_APPLY_ARCH_SCALE_4X": "1"})
            self.assertFalse(ctx_r.apply_arch_scale_4x)
            self.assertEqual(ctx_r.bake_res, 1024)
            self.assertEqual(ctx_r.lighting_mode, "source_blend_actual")

    def test_references_and_scaffold_persist_scale_mode_and_bake_context(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vf_scaf_v30_") as td:
            res_ugc = scaffold.scaffold_asset("ugc", "dress_hat", td, ugc_type="hat", scale_mode="classic")
            spec = json.loads(Path(res_ugc["spec"]).read_text(encoding="utf-8"))
            self.assertEqual(spec["scale_mode"], "classic")
            b_src = Path(res_ugc["build_script"]).read_text(encoding="utf-8")
            k_src = Path(res_ugc["bake_script"]).read_text(encoding="utf-8")
            compile(b_src, res_ugc["build_script"], "exec")
            compile(k_src, res_ugc["bake_script"], "exec")
            self.assertIn('SCALE_MODE = "classic"', b_src)
            self.assertIn("bake.resolve_bake_context", k_src)
            self.assertIn("scale_mode=ctx.scale_mode", k_src)
            self.assertIn("VelumForgeVersion", k_src)

            res_bldg = scaffold.scaffold_asset("building", "corner_cafe", td)
            bk_bldg = Path(res_bldg["bake_script"]).read_text(encoding="utf-8")
            compile(bk_bldg, res_bldg["bake_script"], "exec")
            self.assertIn("bake.resolve_bake_context", bk_bldg)
            self.assertIn("bake.build_bake_report", bk_bldg)
            self.assertIn("VelumForgeVersion", bk_bldg)


if __name__ == "__main__":
    unittest.main()
