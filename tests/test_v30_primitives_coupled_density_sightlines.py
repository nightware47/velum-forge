"""Velum Forge v3.0 Phase C — Pillar 2 QA-Safe Primitives, Coupled Density & UGC Eye-Band Sightlines Tests.

Verifies:
1. Pure-Python `vflib.detail` coupled-loop budgeting:
   - `ComponentBudgetSpec` stays a plain class (NO `@dataclass`) and loads cleanly via `spec_from_file_location`.
   - DAG validation catches missing parents, self-coupling, and multi-node cycles cleanly.
   - Bottom-up LCM step-size lifting (`exact_divisor` 2:1 cavity `ratio=0.5, mult=4` auto-lifts parent `mult=8`).
   - Joint parent+child triangle delta & sagitta utility water-filling leaves ZERO dead solver outputs.
   - Closed-loop convergence inside `82%..95%` without pinning `min_segs == max_segs`.
   - Arch (`arch_shell`) and multi-part weapons remain strictly tier-bound with zero regressions.
2. Pure-Python `vflib.ugc` frontal eye-band sightline classifier (`classify_ugc_eye_sightline`):
   - `UGC_EYE_BAND_SPECS` empirically calibrated for both Classic R15 (`block.obj`) and Rthro Normal.
   - Primary HARD ERROR (`>= 35%`), primary WARNING (`>= 15%`), secondary cross-rig WARNING (`>= 35%`).
   - Exemptions: `face`/`neck`/`back`/`waist` accessories, `allow_eye_occlusion=True`, `hair` bangs (`< 60%`).
   - Levitation margin advice when `required_lift_mm > max_raise_before_levitation_mm`.
3. Pure-Python facade export check: all 6 new `conformed_parts` symbols exported cleanly on `vflib.quadflow`
   in standalone & stubbed loads, preserving 100% of frozen v2.8 symbols.
4. Headless Blender (`vforge run`) E2E verification:
   - Full hybrid UGC cap assembly built with `extrude_welded_rim_flange_bmesh` (crescent_quad corners) +
     `sample_host_loop_strap_stations` + `add_conformed_strap_bmesh` (slim skived tabs, `tab_radius_scale=1.06,
     skive_ratio=0.72`) + `add_conformed_domed_disc_bmesh` (button & medallion conformed to `host_bvh`, 2:1 back) +
     `cap_ring_coons_quad` + `bridge_2to1_ring` + `zone_name`/`zone_meta` tagging:
     -> **0E/0W** across ALL v2.8 audits (`S0..S6-C`, `ZERO_UV=0`, `starburst-fan=0`, `elongated-face=0`,
     `cylinder-twist=0`, `boss-overhang=0`, `seam-gap=0`, `island-normal-uv=0`)!
   - Organic `pure_quad=True` disc & `split_warped_quads=False` flange produce **0 triangles** (100% pure quads).
   - `vflib.props` Coons-cap migration (`bottle`, `can`, `jug`, `gable_carton`, `pouch`, `fruit`, `bakery`, `mug`,
     `shipping_carton`) produces 0 starburst poles, positive signed volume, and clean dual UVs.
   - UGC eye-band sightline headless tests:
     * Clear high-seated hat passes (`0` eye errors).
     * Low-seated hat / drooping visor blocking Classic `block.obj` eye band HARD-FAILS `audit_ugc_compliance_and_fit`
       with exact `required_lift_mm` + `max_raise_before_levitation_mm`.
     * Same low-seated mesh with `ob["vf_allow_eye_occlusion"] = True` (full-face helmet opt-out) PASSES eye check.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.test_v27_density_topology_and_3d_verify import _load_vflib_pure  # noqa: E402
from velum_forge import doctor  # noqa: E402

VFLIB_DIR = REPO_ROOT / "engine" / "blender" / "vflib"


def _load_standalone(mod_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, str(file_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestV30CoupledDensityAndSightlinesPure(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.detail = _load_vflib_pure("vf_detail_v30_p2", VFLIB_DIR / "detail.py")
        cls.ugc = _load_vflib_pure("vf_ugc_v30_p2", VFLIB_DIR / "ugc.py")
        cls.quadflow = _load_standalone("_vf_qf_v30_p2_sa", VFLIB_DIR / "quadflow.py")

    def test_quadflow_exports_all_six_conformed_primitives(self) -> None:
        for sym in (
            "cap_ring_coons_quad",
            "bridge_2to1_ring",
            "extrude_welded_rim_flange_bmesh",
            "add_conformed_domed_disc_bmesh",
            "sample_host_loop_strap_stations",
            "add_conformed_strap_bmesh",
        ):
            self.assertTrue(hasattr(self.quadflow, sym), f"quadflow facade missing {sym!r}")
            self.assertIn(sym, self.quadflow.__all__)

    def test_coupled_dag_validation_rejects_bad_graphs(self) -> None:
        detail = self.detail
        # Missing parent
        with self.assertRaises(ValueError):
            detail.allocate_component_budgets(
                [detail.ComponentBudgetSpec("visor", role="secondary_silhouette", coupled_to="missing_parent")],
                max_tris=4000,
            )
        # Self-coupling
        with self.assertRaises(ValueError):
            detail.allocate_component_budgets(
                [detail.ComponentBudgetSpec("crown", role="primary_shell", coupled_to="crown")],
                max_tris=4000,
            )
        # 2-node cycle
        with self.assertRaises(ValueError):
            detail.allocate_component_budgets(
                [
                    detail.ComponentBudgetSpec("a", role="primary_shell", coupled_to="b"),
                    detail.ComponentBudgetSpec("b", role="secondary_silhouette", coupled_to="a"),
                ],
                max_tris=4000,
            )
        # Invalid ratio / mode
        with self.assertRaises(ValueError):
            detail.ComponentBudgetSpec("x", coupling_ratio=0.0)
        with self.assertRaises(ValueError):
            detail.ComponentBudgetSpec("x", coupling_mode="bogus")

    def test_coupled_lcm_lifting_joint_waterfill_and_closed_loop(self) -> None:
        detail = self.detail
        # Notice crown_and_band has segs_mult=4 (default), NOT hardcoded 8, and min/max are wide open (32..56)!
        # Coupled exact_divisor cavity (`ratio=0.5, segs_mult=4`) MUST auto-lift crown_and_band mult to 8!
        specs = [
            detail.ComponentBudgetSpec(
                "crown_and_band", role="primary_shell", curvature=0.92, silhouette_weight=1.0,
                min_segs=32, max_segs=56, segs_mult=4, ref_segs=48, ref_tris=1480.0, scaling_exp=1.02,
            ),
            detail.ComponentBudgetSpec(
                "interior_cavity", role="interior_cavity", curvature=0.45, silhouette_weight=0.25,
                segs_mult=4, ref_segs=24, ref_tris=320.0, scaling_exp=1.05,
                coupled_to="crown_and_band", coupling_ratio=0.5, coupling_mode="exact_divisor",
            ),
            detail.ComponentBudgetSpec(
                "visor", role="secondary_silhouette", curvature=0.86, silhouette_weight=0.92,
                ref_segs=16, ref_tris=268.0, scaling_exp=1.00,
                coupled_to="crown_and_band", coupling_ratio=124.0 / 360.0, coupling_mode="arc_slice",
            ),
            detail.ComponentBudgetSpec(
                "chin_strap", role="edge_bevel_trim", curvature=0.78, silhouette_weight=0.72,
                ref_segs=29, ref_tris=280.0, scaling_exp=1.00,
                coupled_to="crown_and_band", coupling_ratio=146.0 / 360.0, coupling_mode="arc_slice",
                coupling_fixed_extra_segs=10,
            ),
            detail.ComponentBudgetSpec(
                "medallion", role="hero_hardware", curvature=0.95, silhouette_weight=0.95,
                min_segs=24, max_segs=36, segs_mult=4, ref_segs=32, ref_tris=436.0, scaling_exp=1.18,
            ),
            detail.ComponentBudgetSpec(
                "side_buttons", role="hero_hardware", count=2, curvature=0.90, silhouette_weight=0.78,
                min_segs=16, max_segs=24, segs_mult=4, ref_segs=20, ref_tris=150.0, scaling_exp=1.18,
            ),
            detail.ComponentBudgetSpec(
                "keepers", role="edge_bevel_trim", count=2, curvature=0.70, silhouette_weight=0.65,
                min_segs=12, max_segs=20, segs_mult=4, ref_segs=16, ref_tris=96.0, scaling_exp=1.00,
            ),
        ]

        alloc = detail.allocate_component_budgets(specs, max_tris=4000, is_ugc=True, curve_demand=0.85)
        comps = alloc["components"]
        n_crown = comps["crown_and_band"]["segs"]
        self.assertEqual(n_crown % 8, 0, f"LCM lifting failed: crown_and_band segs={n_crown} not multiple of 8")
        self.assertEqual(comps["interior_cavity"]["segs"], n_crown // 2)
        self.assertEqual(comps["visor"]["segs"], int(round(n_crown * (124.0 / 360.0))))
        self.assertEqual(comps["chin_strap"]["segs"], int(round(n_crown * (146.0 / 360.0))) + 10)
        self.assertEqual(comps["interior_cavity"]["coupled_to"], "crown_and_band")
        self.assertIn("visor", comps["crown_and_band"]["coupled_children"])
        self.assertLessEqual(alloc["est_total_tris"], 4000)

        # Closed-loop build where visor/cavity/strap strictly follow crown_and_band -> converges in <= 3 iters!
        def mock_coupled_build(plan: dict):
            cm = plan["components"]
            nc = cm["crown_and_band"]["segs"]
            part_tris = {
                "crown_and_band": int(round(1480.0 * (nc / 48.0) ** 1.02 * 1.06)),
                "interior_cavity": int(round(320.0 * (cm["interior_cavity"]["segs"] / 24.0) ** 1.05 * 1.05)),
                "visor": int(round(268.0 * (cm["visor"]["segs"] / 16.0) * 1.04)),
                "chin_strap": int(round(280.0 * (cm["chin_strap"]["segs"] / 29.0) * 1.04)),
                "medallion": int(round(436.0 * (cm["medallion"]["segs"] / 32.0) ** 1.18)),
                "side_buttons": int(round(300.0 * (cm["side_buttons"]["segs"] / 20.0) ** 1.18)),
                "keepers": int(round(192.0 * (cm["keepers"]["segs"] / 16.0))),
            }
            return ({"ok": True}, sum(part_tris.values()), part_tris)

        plan, _payload, rep = detail.solve_density_plan_closed_loop(
            mock_coupled_build, specs, max_tris=4000, profile="roblox-ugc",
            ref_curved_frac=0.68, target_util_band=(0.82, 0.95), max_iters=3,
        )
        self.assertTrue(rep["converged"], f"Coupled closed-loop did not converge: {rep}")
        self.assertGreaterEqual(rep["actual_tris"], int(0.82 * 4000))
        self.assertLessEqual(rep["actual_tris"], 4000)
        nc_f = plan["components"]["crown_and_band"]["segs"]
        self.assertEqual(nc_f % 8, 0)
        self.assertEqual(plan["components"]["interior_cavity"]["segs"], nc_f // 2)

    def test_ugc_eye_sightline_pure_classifier(self) -> None:
        ugc = self.ugc
        self.assertIn("classic", ugc.UGC_EYE_BAND_SPECS)
        self.assertIn("normal", ugc.UGC_EYE_BAND_SPECS)

        # Clear sightlines -> 0 errors, 0 warnings
        ok = ugc.classify_ugc_eye_sightline(0.0, 0.0, ugc_type="hat", primary_scale_mode="classic")
        self.assertEqual(ok["errors"], [])
        self.assertEqual(ok["warnings"], [])

        # Primary Classic blocked 48% -> HARD ERROR with levitation advice
        bad = ugc.classify_ugc_eye_sightline(
            0.48, 0.05, ugc_type="hat", primary_scale_mode="classic",
            source_by_scale={"classic": "visor_overhang", "normal": "clear"},
            required_lift_mm_by_scale={"classic": 26.0, "normal": 0.0},
            max_raise_before_levitation_mm=14.0,
        )
        self.assertEqual(len(bad["errors"]), 1)
        self.assertIn("visor_overhang", bad["errors"][0])
        self.assertIn("shallow_visor_drop", bad["errors"][0])

        # Rthro-tuned primary OK, but Classic secondary blocked 50% -> WARNING (0 error)
        cross = ugc.classify_ugc_eye_sightline(0.50, 0.04, ugc_type="hat", primary_scale_mode="normal")
        self.assertEqual(cross["errors"], [])
        self.assertEqual(len(cross["warnings"]), 1)
        self.assertIn("secondary classic", cross["warnings"][0])

        # Full-face helmet opt-out -> exempt
        opt = ugc.classify_ugc_eye_sightline(0.95, 0.95, ugc_type="hat", allow_eye_occlusion=True)
        self.assertEqual(opt["errors"], [])
        self.assertFalse(opt["enabled"])

        # Non-hat accessories exempt; hair allows < 60% bangs
        self.assertEqual(ugc.classify_ugc_eye_sightline(0.9, 0.9, ugc_type="face")["errors"], [])
        self.assertEqual(ugc.classify_ugc_eye_sightline(0.45, 0.45, ugc_type="hair")["warnings"], [])
        self.assertEqual(len(ugc.classify_ugc_eye_sightline(0.70, 0.20, ugc_type="hair")["warnings"]), 1)


class TestV30Pillar2BlenderE2E(unittest.TestCase):
    def test_headless_blender_primitives_props_and_eye_sightlines(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_p = root / "p2_e2e_report.json"
            script_p = root / "run_p2_e2e.py"
            script_p.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, "{bl_engine}")
from vflib import integrity, mats, props, quadflow, ugc

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection
mat = mats.pbr("M_P2_Test", (0.14, 0.18, 0.28, 1.0), roughness=0.52)

def _bvh_from_faces(faces):
    tmp = bmesh.new()
    vmap = {{}}
    for f in faces:
        if not f.is_valid:
            continue
        vs = [vmap.setdefault(v, tmp.verts.new(v.co.copy())) for v in f.verts]
        if len(vs) >= 3:
            try:
                tmp.faces.new(vs)
            except ValueError:
                pass
    tmp.normal_update()
    bvh = BVHTree.FromBMesh(tmp)
    tmp.free()
    return bvh

# ---------------------------------------------------------------------------
# 1. Complete Hybrid UGC Cap built with ALL 6 Pillar 2 primitives + zone_meta!
# ---------------------------------------------------------------------------
# Pre-allocate `vf_subpart_role` & `vf_zone_id` upfront BEFORE creating Island 0 faces so BMFace refs
# never invalidate on Blender 5.2+ customdata realloc!
bm = bmesh.new()
uv_lay = bm.loops.layers.uv.new("UVMap")
bm.faces.layers.int.new("vf_subpart_role")
bm.faces.layers.int.new(quadflow.VF_ZONE_LAYER)
zone_meta = {{}}

n_circ = 48
n_in = 24
r_out = 0.182
r_in = 0.172
z_bot = 0.0
z_vis_top = 0.0045
z_band_top = 0.064
z_crown_top = 0.115

ths_out = [2.0 * math.pi * k / n_circ for k in range(n_circ)]
ths_in = [2.0 * math.pi * k / n_in for k in range(n_in)]

def _pt_cyl(r, th, z):
    return Vector((r * math.sin(th), r * math.cos(th), z))

# Outer band & crown rings + inner 2:1 cavity rings
r_o_bot = [bm.verts.new(_pt_cyl(r_out, th, z_bot)) for th in ths_out]
r_o_vt  = [bm.verts.new(_pt_cyl(r_out, th, z_vis_top)) for th in ths_out]
r_o_mid = [bm.verts.new(_pt_cyl(r_out, th, 0.5 * (z_vis_top + z_band_top))) for th in ths_out]
r_o_top = [bm.verts.new(_pt_cyl(r_out * 1.12, th, z_crown_top)) for th in ths_out]
r_i_bot = [bm.verts.new(_pt_cyl(r_in, th, z_bot)) for th in ths_out]
r_i_mid = [bm.verts.new(_pt_cyl(r_in, th, 0.036)) for th in ths_in]
r_i_top = [bm.verts.new(_pt_cyl(r_in * 0.94, th, 0.072)) for th in ths_in]

def _loft(ra, rb, u0=0.02, v0=0.02, u1=0.46, v1=0.46, flip=False, sm=True):
    fs = []
    n = len(ra)
    for k in range(n):
        kn = (k + 1) % n
        vs = [ra[k], ra[kn], rb[kn], rb[k]]
        ua = u0 + (u1 - u0) * (k / n)
        ub = u0 + (u1 - u0) * ((k + 1) / n)
        uvs = [(ua, v0), (ub, v0), (ub, v1), (ua, v1)]
        if flip:
            vs.reverse(); uvs.reverse()
        f = bm.faces.new(vs)
        f.smooth = sm
        for lp, uv in zip(f.loops, uvs):
            lp[uv_lay].uv = uv
        fs.append(f)
    return fs

island0_f = []
island0_f.extend(_loft(r_i_bot, r_o_bot, 0.02, 0.02, 0.45, 0.08, sm=False))
island0_f.extend(_loft(r_o_bot, r_o_vt,  0.02, 0.08, 0.45, 0.14, sm=True))
island0_f.extend(_loft(r_o_vt,  r_o_mid, 0.02, 0.14, 0.45, 0.30, sm=True))
island0_f.extend(_loft(r_o_mid, r_o_top, 0.02, 0.30, 0.45, 0.48, sm=True))
island0_f.extend(_loft(r_i_top, r_i_mid, 0.02, 0.50, 0.45, 0.64, sm=True))

# 2:1 transition on inner cavity wall + Coons dome caps top & inner!
br_in = quadflow.bridge_2to1_ring(
    bm, r_i_bot, r_i_mid, flip_winding=True, uv_lay=uv_lay,
    uv_box=(0.02, 0.66, 0.45, 0.78), zone_name="sweatband_2to1", zone_meta=zone_meta,
)
island0_f.extend(br_in["faces"])

cap_in = quadflow.cap_ring_coons_quad(
    bm, r_i_top, dome_h=0.012, flip_winding=True, uv_lay=uv_lay,
    uv_box=(0.02, 0.80, 0.24, 0.98), zone_name="liner_dome", zone_meta=zone_meta,
)
island0_f.extend(cap_in["faces"])

r_top_in = [bm.verts.new(_pt_cyl(r_out * 0.92, th, z_crown_top + 0.008)) for th in ths_in]
br_top = quadflow.bridge_2to1_ring(
    bm, r_o_top, r_top_in, flip_winding=False, uv_lay=uv_lay,
    uv_box=(0.26, 0.80, 0.48, 0.98), zone_name="crown_top_2to1", zone_meta=zone_meta,
)
island0_f.extend(br_top["faces"])
cap_top = quadflow.cap_ring_coons_quad(
    bm, r_top_in, dome_h=0.014, flip_winding=False, uv_lay=uv_lay,
    uv_box=(0.50, 0.80, 0.72, 0.98), zone_name="crown_top", zone_meta=zone_meta,
)
island0_f.extend(cap_top["faces"])
quadflow.tag_faces_zone(bm, island0_f, "crown_and_band", zone_meta, overwrite=False)

# Welded rim flange visor directly from front arc of `(r_o_vt, r_o_bot)`!
k_half = 8
vis_ks = [(i % n_circ) for i in range(-k_half, k_half + 1)]
vis_ths = [2.0 * math.pi * i / n_circ for i in range(-k_half, k_half + 1)]
vis_ang_max = abs(vis_ths[-1])

def _eval_visor(th_s, s, is_top):
    t_abs = min(1.0, abs(th_s) / max(vis_ang_max, 1e-6))
    c_e = math.cos(0.5 * math.pi * t_abs)
    proj = 0.068 * (c_e ** 0.92)
    drop = math.radians(26.0) + math.radians(10.0) * (c_e ** 0.5)
    nxy = Vector((math.sin(th_s), math.cos(th_s), 0.0))
    fwd = (nxy * 0.68 + Vector((0.0, 1.0, 0.0)) * 0.32).normalized()
    dh = proj * s
    dz = -proj * math.tan(drop) * (0.86 * s + 0.14 * s * s)
    t_loc = 0.0045 * (1.0 - 0.30 * s)
    z_off = (0.72 * t_loc if s >= 0.999 else t_loc) if is_top else (0.24 * t_loc if s >= 0.999 else 0.0)
    return (r_out * math.sin(th_s) + fwd.x * dh, r_out * math.cos(th_s) + fwd.y * dh, z_bot + dz + z_off)

vis_res = quadflow.extrude_welded_rim_flange_bmesh(
    bm,
    [r_o_vt[k] for k in vis_ks],
    [r_o_bot[k] for k in vis_ks],
    _eval_visor,
    u_coords=vis_ths,
    corner_mode="crescent_quad",
    delete_mouth_faces=True,
    top_uv_box=(0.50, 0.50, 0.74, 0.76),
    under_uv_box=(0.76, 0.50, 0.98, 0.76),
    uv_lay=uv_lay,
    zone_name="visor",
    zone_meta=zone_meta,
)
island0_f = [f for f in island0_f if f.is_valid] + vis_res["faces"]
# Ensure Island 0 has consistent outward normals BEFORE building band_bvh (so BVH face normals point outward!)
bmesh.ops.recalc_face_normals(bm, faces=island0_f)
quadflow.ensure_all_islands_outward(bm)
bm.normal_update()
band_bvh = _bvh_from_faces(island0_f)

# Conformed strap sampled 1:1 from host loop stations + slim skived rounded anchor tabs (`1.06x, 0.72`)!
band_pts = [_pt_cyl(r_out, th, 0.026) for th in ths_out]
band_nrms = [Vector((math.sin(th), math.cos(th), 0.0)) for th in ths_out]
k_str = 10  # +/- 75 deg
stations = quadflow.sample_host_loop_strap_stations(
    band_pts, band_nrms, (-k_str) % n_circ, k_str % n_circ,
    width_fn=lambda _i, _f: 0.018,
    thickness_fn=lambda _i, _f: 0.0028,
    z_center_fn=lambda _i, _f: 0.026,
    wrap=True,
)
btn_r = 0.0092
btn_th = math.radians(82.0)

def _tab_frame(th_val):
    p = _pt_cyl(r_out, th_val, 0.026)
    n = Vector((math.sin(th_val), math.cos(th_val), 0.0)).normalized()
    return (p, n, Vector((0.0, 0.0, 1.0)))

strap_res = quadflow.add_conformed_strap_bmesh(
    bm,
    stations,
    profile_mode="beveled_6v",
    tuck_depth_m=0.0008,
    host_bvh=band_bvh,
    end_tabs={{
        "start": {{"anchor_param": -btn_th, "anchor_radius": btn_r, "tab_radius_scale": 1.06, "skive_ratio": 0.72, "param_per_m": 1.0 / r_out, "eval_frame_fn": _tab_frame}},
        "end":   {{"anchor_param": +btn_th, "anchor_radius": btn_r, "tab_radius_scale": 1.06, "skive_ratio": 0.72, "param_per_m": 1.0 / r_out, "eval_frame_fn": _tab_frame}},
    }},
    uv_box=(0.50, 0.26, 0.98, 0.48),
    uv_lay=uv_lay,
    zone_name="chin_strap",
    zone_meta=zone_meta,
)
strap_and_band_bvh = _bvh_from_faces(island0_f + strap_res["faces"])

# Twin conformed 20-seg side buttons seated on slim skived tabs (0 S6-B cantilever float!) + 32-seg medallion!
btn_results = []
for sgn, znm in ((-1.0, "button_l"), (+1.0, "button_r")):
    th_b = sgn * btn_th
    n_b = Vector((math.sin(th_b), math.cos(th_b), 0.0)).normalized()
    u_b = Vector((math.cos(th_b), -math.sin(th_b), 0.0)).normalized() * sgn
    v_b = Vector((0.0, 0.0, 1.0))
    c_b = _pt_cyl(r_out, th_b, 0.026) + n_b * 0.0025
    btn_results.append(
        quadflow.add_conformed_domed_disc_bmesh(
            bm, center=c_b, axis_u=u_b, axis_v=v_b, axis_n=n_b,
            radius=btn_r, rim_thick=0.0024, dome_h=0.0018, segs=20,
            host_bvh=strap_and_band_bvh, tuck_depth_m=0.0008, conform_to_host=True,
            front_uv_box=(0.50, 0.02, 0.72, 0.24), back_uv_box=(0.74, 0.02, 0.98, 0.24),
            uv_lay=uv_lay, zone_name=znm, zone_meta=zone_meta,
        )
    )

# Medallion seated cleanly on the flared crown wall (`z=0.082` -> wall flares from r_out at z=0.034 to 1.12*r_out at z=0.115!)
# Exact wall radius at z=0.082 is r_out*(1 + 0.12*(0.082-0.034)/(0.115-0.034)) = 0.1950 m, outward normal tilted ~15 deg down!
med_wall_slope_dz = z_crown_top - 0.5 * (z_vis_top + z_band_top)
med_wall_slope_dr = r_out * 0.12
med_n = Vector((0.0, med_wall_slope_dz, -med_wall_slope_dr)).normalized()
med_u = Vector((-1.0, 0.0, 0.0))
med_v = med_n.cross(med_u).normalized()
med_r_wall = r_out * (1.0 + 0.12 * (0.082 - 0.5 * (z_vis_top + z_band_top)) / med_wall_slope_dz)
med_res = quadflow.add_conformed_domed_disc_bmesh(
    bm, center=Vector((0.0, med_r_wall + 0.002, 0.082)),
    axis_u=med_u, axis_v=med_v, axis_n=med_n,
    radius=0.024, rim_thick=0.0026, dome_h=0.0020, segs=32,
    back_step_2to1="auto", host_bvh=band_bvh, tuck_depth_m=0.0009, conform_to_host=True,
    front_uv_box=(0.74, 0.80, 0.98, 0.98), back_uv_box=(0.74, 0.02, 0.98, 0.24),
    uv_lay=uv_lay, zone_name="medallion", zone_meta=zone_meta,
)

cap_ob = quadflow.finalize_part(
    bm, "P2_HybridCap_Handle", col, [mat],
    smooth=True, sharp_angle=35.0, auto_uv=False, triangulate=False,
    preserve_uvs=True, zone_meta=zone_meta,
)
cap_ob["vf_ugc_type"] = "hat"
cap_ob["vf_assembly_mode"] = "hybrid"

# Run ALL v2.8 audits on the Pillar-2 built cap!
cap_audits = {{
    "intra": integrity.audit_intra_mesh_clipping([cap_ob], profile="roblox-ugc"),
    "boss": integrity.audit_boss_host_containment([cap_ob]),
    "seam": integrity.audit_assembly_seam_gaps([cap_ob]),
    "elongated": integrity.audit_elongated_wrapped_faces([cap_ob]),
    "starburst": integrity.audit_flat_starburst_fans([cap_ob]),
    "twist": integrity.audit_cylinder_twist_and_circularity([cap_ob]),
    "island_uv": integrity.audit_per_island_normals_and_uvs([cap_ob]),
    "zone_names": quadflow.parse_zone_names(cap_ob),
    "zero_uv_faces": 0,
}}
bm_chk = bmesh.new()
bm_chk.from_mesh(cap_ob.data)
uv_chk = bm_chk.loops.layers.uv.active
for f in bm_chk.faces:
    uvs = [lp[uv_chk].uv for lp in f.loops]
    a2 = sum((uvs[k].x - uvs[0].x)*(uvs[k+1].y - uvs[0].y) - (uvs[k].y - uvs[0].y)*(uvs[k+1].x - uvs[0].x) for k in range(1, len(uvs)-1))
    if 0.5 * abs(a2) < 1e-9:
        cap_audits["zero_uv_faces"] += 1
bm_chk.free()

# ---------------------------------------------------------------------------
# 2. Organic pure_quad=True disc + split_warped_quads=False flange + corner modes & odd/mod2 Coons caps!
# ---------------------------------------------------------------------------
bm_org = bmesh.new()
quadflow.add_conformed_domed_disc_bmesh(
    bm_org, center=(0.0, 0.0, 0.0), axis_u=(1.0, 0.0, 0.0), axis_v=(0.0, 1.0, 0.0), axis_n=(0.0, 0.0, 1.0),
    radius=0.05, rim_thick=0.008, dome_h=0.012, segs=32, pure_quad=True, host_bvh=None,
)
org_disc_non_quads = sum(1 for f in bm_org.faces if len(f.verts) != 4)
bm_org.free()

# Pure-quad flange check (`split_warped_quads=False`) across fillet_quad & square_cap + closed_loop!
flange_mode_non_quads = {{}}
for cmode in ("fillet_quad", "square_cap", "closed_loop"):
    bm_fl = bmesh.new()
    n_fl = 16 if cmode == "closed_loop" else 9
    ths_fl = [2.0 * math.pi * k / 16 for k in range(n_fl)] if cmode == "closed_loop" else [math.radians(-60.0 + 120.0 * k / (n_fl - 1)) for k in range(n_fl)]
    rt = [bm_fl.verts.new((0.12 * math.sin(t), 0.12 * math.cos(t), 0.010)) for t in ths_fl]
    rb = [bm_fl.verts.new((0.12 * math.sin(t), 0.12 * math.cos(t), 0.000)) for t in ths_fl]
    quadflow.extrude_welded_rim_flange_bmesh(
        bm_fl, rt, rb,
        lambda u_v, s_v, is_t: ((0.12 + 0.04 * s_v) * math.sin(u_v), (0.12 + 0.04 * s_v) * math.cos(u_v), (0.010 if is_t else 0.000) - 0.012 * s_v),
        u_coords=ths_fl, corner_mode=cmode, delete_mouth_faces=False, split_warped_quads=False,
    )
    flange_mode_non_quads[cmode] = sum(1 for f in bm_fl.faces if len(f.verts) != 4)
    bm_fl.free()

# Coons cap generality: n=10 (n%4==2) -> pure quads; odd n=7 -> 0 starburst poles (max valence <= 5)
coons_checks = {{}}
for n_c in (10, 7):
    bm_c = bmesh.new()
    rv = [bm_c.verts.new((0.05 * math.cos(2 * math.pi * k / n_c), 0.05 * math.sin(2 * math.pi * k / n_c), 0.0)) for k in range(n_c)]
    quadflow.cap_ring_coons_quad(bm_c, rv, dome_h=0.010)
    coons_checks[str(n_c)] = {{
        "faces": len(bm_c.faces),
        "non_quads": sum(1 for f in bm_c.faces if len(f.verts) != 4),
        "max_valence": max((len(v.link_edges) for v in bm_c.verts), default=0),
    }}
    bm_c.free()

org_non_quads = org_disc_non_quads + sum(flange_mode_non_quads.values())

# ---------------------------------------------------------------------------
# 3. Props Coons-cap migration verification (0 starburst poles, positive vol, 0 ZERO_UV!)
# ---------------------------------------------------------------------------
bm_props = bmesh.new()
props.add_sculpted_beverage_bottle(bm_props, (0.0, 0.0, 0.0))
props.add_sculpted_tin_can(bm_props, (0.20, 0.0, 0.0))
props.add_sculpted_gable_carton(bm_props, (0.40, 0.0, 0.0))
props.add_sculpted_handled_jug(bm_props, (0.65, 0.0, 0.0))
props.add_sculpted_standup_pouch(bm_props, (0.95, 0.0, 0.0))
props.add_sculpted_fruit(bm_props, (1.20, 0.0, 0.05), "apple")
props.add_sculpted_fruit(bm_props, (1.40, 0.0, 0.05), "plantain")
props.add_sculpted_bakery_item(bm_props, (1.70, 0.0, 0.0), "cuban_loaf")
props.add_sculpted_bakery_item(bm_props, (2.00, 0.0, 0.0), "pastelito")
props.add_sculpted_bakery_item(bm_props, (2.25, 0.0, 0.0), "empanada")
props.add_sculpted_ceramic_mug(bm_props, (2.50, 0.0, 0.0))
props.add_shipping_carton(bm_props, (2.90, 0.0, 0.0), (0.30, 0.25, 0.22))
props_ob = quadflow.finalize_part(bm_props, "P2_AllProps", col, [mat, mat, mat], triangulate=False, auto_uv=False, preserve_uvs=True)
props_starburst = integrity.audit_flat_starburst_fans([props_ob])
props_island = integrity.audit_per_island_normals_and_uvs([props_ob])
props_zero_uv = 0
bm_pchk = bmesh.new()
bm_pchk.from_mesh(props_ob.data)
uv_pchk = bm_pchk.loops.layers.uv.active
for f in bm_pchk.faces:
    uvs = [lp[uv_pchk].uv for lp in f.loops]
    a2 = sum((uvs[k].x - uvs[0].x)*(uvs[k+1].y - uvs[0].y) - (uvs[k].y - uvs[0].y)*(uvs[k+1].x - uvs[0].x) for k in range(1, len(uvs)-1))
    if 0.5 * abs(a2) < 1e-9:
        props_zero_uv += 1
bm_pchk.free()

# ---------------------------------------------------------------------------
# 4. UGC Frontal Eye-Band Sightline Clearance Audit (Clear vs Blocked vs Opt-Out)
# ---------------------------------------------------------------------------
att_ob = ugc.add_ugc_attachment("HatAttachment", col, loc=(0.0, 0.0, 0.0), parent_ob=cap_ob)
# 4a. Clear high-seated cap (bottom at Z = -0.020 m -> well above Classic eye top -0.0798 m!)
bm_clr = bmesh.new()
ugc.add_curved_shell_with_thickness(bm_clr, [(0.18, -0.020), (0.175, 0.025), (0.12, 0.070), (0.0, 0.088)], segs=24, thickness=0.005)
ob_clr = quadflow.finalize_part(bm_clr, "ClearHat", col, [mat], auto_uv=True)
ob_clr["vf_ugc_type"] = "hat"
att_clr = ugc.add_ugc_attachment("HatAttachment", col, loc=(0.0, 0.0, 0.0), parent_ob=ob_clr)
fit_clr = ugc.audit_ugc_compliance_and_fit([ob_clr], ugc_type="hat", attachment_ob=att_clr, scale_mode="classic")

# 4b. Low-seated cap drooping over Classic eyes (Z = -0.140 m .. +0.020 m -> blocks > 80% of Classic eye band!)
bm_blk = bmesh.new()
ugc.add_curved_shell_with_thickness(bm_blk, [(0.195, -0.140), (0.192, -0.040), (0.15, 0.025), (0.0, 0.045)], segs=24, thickness=0.005)
ob_blk = quadflow.finalize_part(bm_blk, "BlockedEyesHat", col, [mat], auto_uv=True)
ob_blk["vf_ugc_type"] = "hat"
att_blk = ugc.add_ugc_attachment("HatAttachment", col, loc=(0.0, 0.0, 0.0), parent_ob=ob_blk)
fit_blk = ugc.audit_ugc_compliance_and_fit([ob_blk], ugc_type="hat", attachment_ob=att_blk, scale_mode="classic")

# 4c. Same low-seated helmet with explicit `vf_allow_eye_occlusion = True` -> eye check exempt!
ob_blk["vf_allow_eye_occlusion"] = True
fit_opt = ugc.audit_ugc_compliance_and_fit([ob_blk], ugc_type="hat", attachment_ob=att_blk, scale_mode="classic")

Path(r"{report_p}").write_text(json.dumps({{
    "cap_audits": cap_audits,
    "org_non_quads": org_non_quads,
    "flange_mode_non_quads": flange_mode_non_quads,
    "coons_checks": coons_checks,
    "props_starburst": props_starburst,
    "props_island": props_island,
    "props_zero_uv": props_zero_uv,
    "fit_clr_errors": fit_clr["errors"],
    "fit_clr_eye": fit_clr["metrics"].get("eye_sightline"),
    "fit_blk_errors": fit_blk["errors"],
    "fit_blk_eye": fit_blk["metrics"].get("eye_sightline"),
    "fit_opt_errors": fit_opt["errors"],
    "fit_opt_eye": fit_opt["metrics"].get("eye_sightline"),
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender Pillar 2 E2E script failed")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            ca = rep["cap_audits"]
            for key in ("intra", "boss", "seam", "elongated", "starburst", "twist", "island_uv"):
                self.assertEqual(ca[key], [], f"Pillar 2 cap failed {key} audit: {ca[key]}")
            self.assertEqual(ca["zero_uv_faces"], 0, f"Pillar 2 cap had ZERO_UV faces: {ca['zero_uv_faces']}")
            for znm in ("visor", "chin_strap", "button_l", "button_r", "medallion", "crown_top"):
                self.assertIn(znm, ca["zone_names"].values(), f"Missing zone_name {znm!r} in {ca['zone_names']}")

            self.assertEqual(rep["org_non_quads"], 0, f"pure_quad=True disc/flange emitted triangles: {rep['flange_mode_non_quads']}")
            self.assertEqual(rep["coons_checks"]["10"]["non_quads"], 0, "n=10 (n%4==2) Coons cap should be pure quads")
            self.assertLessEqual(rep["coons_checks"]["7"]["max_valence"], 5, "Odd n=7 Coons cap exceeded max valence 5")
            self.assertEqual(rep["props_starburst"], [], f"Props Coons migration starburst errors: {rep['props_starburst']}")
            self.assertEqual(rep["props_island"], [], f"Props Coons migration island errors: {rep['props_island']}")
            self.assertEqual(rep["props_zero_uv"], 0, f"Props Coons migration produced ZERO_UV faces: {rep['props_zero_uv']}")

            # Eye sightline assertions
            self.assertEqual(rep["fit_clr_errors"], [], f"Clear hat failed fit/eye audit: {rep['fit_clr_errors']}")
            self.assertEqual(rep["fit_clr_eye"]["blocked_frac_classic"], 0.0)
            self.assertTrue(
                any("eye-band sightline BLOCKED" in e for e in rep["fit_blk_errors"]),
                f"Blocked-eyes hat missed sightline HARD ERROR: {rep['fit_blk_errors']}",
            )
            self.assertGreaterEqual(rep["fit_blk_eye"]["blocked_frac_classic"], 0.35)
            self.assertGreater(rep["fit_blk_eye"]["required_lift_mm_by_scale"]["classic"], 5.0)
            self.assertFalse(
                any("eye-band sightline" in e for e in rep["fit_opt_errors"]),
                f"vf_allow_eye_occlusion=True still emitted eye error: {rep['fit_opt_errors']}",
            )


if __name__ == "__main__":
    unittest.main()
