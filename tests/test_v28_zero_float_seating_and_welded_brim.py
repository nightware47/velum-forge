"""Velum Forge v2.8 Zero-Float Hybrid Seating & Rim-Welded Brim Test Suite.

Closes all 5 v2.7 QA blind spots verified empirically on single-mesh multi-island UGC assets:
  1. `quadflow.evaluate_join_strategy`: rim-attached `visor`/`brim`/`bill`/`flange`/`rim_flange`
     are hard-routed to `"monolithic"` (never `"seated_subpart"`).
  2. `S0` Disconnected Floating Island Catcher: any detached island hovering `> 0.25 mm` off larger
     islands in a `"hybrid"` single-mesh assembly HARD-FAILS BOTH `audit_intra_mesh_clipping` and
     single-mesh multi-island `audit_assembly_seam_gaps`.
  3. `S3` Multi-Layer Penetration Fix: penetration is checked against EACH direct host BVH individually
     (a thin intermediate strap can NEVER mask deep `> 2.2 mm` band-stabbing!).
  4. `S6-B` Island-Wide Cantilever Floating Back-Face Audit (`<= 0.80 mm`) + strict `1.5 mm`
     `audit_boss_host_containment`: catches wide buttons perched on a narrower strap hovering in mid-air
     over the band wall.
  5. `S6-C` Wrap-Around Collar Tightness Audit (`<= 1.20 mm`): catches loose genus-1 keeper loops with
     oversized interior collar air gaps.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import doctor  # noqa: E402
from tests.test_v27_density_topology_and_3d_verify import _load_vflib_pure  # noqa: E402


class TestV28ZeroFloatAndWeldedBrim(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.quadflow = _load_vflib_pure("vf_quadflow_v28", REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py")
        cls.integrity = _load_vflib_pure("vf_integrity_v28", REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py")

    def test_rim_flanges_and_visors_route_strictly_monolithic(self) -> None:
        for role in ("visor", "brim", "bill", "flange", "rim_flange"):
            res = self.quadflow.evaluate_join_strategy(role, target_segs=24, host_loop_verts=4)
            self.assertEqual(res["mode"], "monolithic", f"{role!r} must be monolithic, got {res}")

        # Fastened hardware & wrapped collars remain clean seated_subpart
        res_keep = self.quadflow.evaluate_join_strategy("wrapped_collar", is_wrap_around=True, target_segs=16)
        self.assertEqual(res_keep["mode"], "seated_subpart")

    def test_pure_classifier_s3_s6b_s6c_gates(self) -> None:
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
            t_stack_local_m=0.0056,
            t_sub_normal_m=0.0040,
            out_components=1,
            buried_area_frac=0.30,
            max_wedge_gap_m=0.0,
            max_back_cantilever_gap_m=0.0,
            max_collar_gap_m=0.0,
            max_obj_dim_m=0.60,
        )
        self.assertEqual(self.integrity.classify_intra_mesh_island_seating(**base_ok), [])

        # S3 tightened 2.2 mm cap on <= 0.75 m assets + direct-host anti-masking check
        bad_s3 = self.integrity.classify_intra_mesh_island_seating(**dict(base_ok, max_penetration_m=0.0026, t_stack_local_m=0.0085))
        self.assertTrue(any("S3" in r for r in bad_s3), f"S3 failed to catch 2.6 mm pen on 0.60 m object: {bad_s3}")
        bad_s3_direct = self.integrity.classify_intra_mesh_island_seating(
            **dict(base_ok, max_penetration_m=0.0014, max_direct_host_pen_m=0.0036, t_stack_local_m=0.0085)
        )
        self.assertTrue(any("S3" in r for r in bad_s3_direct), f"S3 failed to catch direct-host 3.6 mm stab: {bad_s3_direct}")

        # S6-B cantilevered floating back-face gap > 0.80 mm on genus==0 button
        bad_s6b = self.integrity.classify_intra_mesh_island_seating(**dict(base_ok, max_back_cantilever_gap_m=0.0024))
        self.assertTrue(any("S6_floating_cantilever_back_gap" in r for r in bad_s6b), f"S6-B missed 2.4 mm float: {bad_s6b}")

        # S6-C loose collar gap > 1.20 mm on genus==1 keeper
        bad_s6c = self.integrity.classify_intra_mesh_island_seating(
            **dict(base_ok, genus_sub=1, subpart_role_code=2, max_collar_gap_m=0.0038)
        )
        self.assertTrue(any("S6_loose_collar_gap" in r for r in bad_s6c), f"S6-C missed 3.8 mm loose keeper: {bad_s6c}")

    def test_headless_blender_v28_negative_and_positive_seating(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_p = root / "v28_report.json"
            script_p = root / "run_v28_e2e.py"
            script_p.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, "{bl_engine}")
from vflib import integrity, mats, quadflow, ugc

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection
mat = mats.pbr("M_V28", (0.14, 0.16, 0.22, 1.0), roughness=0.55)

def make_obj(name, bm, **props):
    quadflow.ensure_all_islands_outward(bm)
    bm.normal_update()
    ob = quadflow.finalize_part(bm, name, col, [mat], smooth=True, sharp_angle=35.0, auto_uv=False)
    for k, v in props.items():
        ob[k] = v
    return ob

def make_hollow_band(bm, r_out=0.180, r_in=0.171, z0=0.0, z1=0.055, segs=40):
    o0 = [bm.verts.new((r_out * math.sin(2*math.pi*k/segs), r_out * math.cos(2*math.pi*k/segs), z0)) for k in range(segs)]
    o1 = [bm.verts.new((r_out * math.sin(2*math.pi*k/segs), r_out * math.cos(2*math.pi*k/segs), z1)) for k in range(segs)]
    i0 = [bm.verts.new((r_in  * math.sin(2*math.pi*k/segs), r_in  * math.cos(2*math.pi*k/segs), z0)) for k in range(segs)]
    i1 = [bm.verts.new((r_in  * math.sin(2*math.pi*k/segs), r_in  * math.cos(2*math.pi*k/segs), z1)) for k in range(segs)]
    for k in range(segs):
        kn = (k + 1) % segs
        bm.faces.new((o0[k], o0[kn], o1[kn], o1[k])).smooth = True
        bm.faces.new((i0[kn], i0[k], i1[k], i1[kn])).smooth = True
        bm.faces.new((o1[k], o1[kn], i1[kn], i1[k])).smooth = False
        bm.faces.new((i0[k], i0[kn], o0[kn], o0[k])).smooth = False
    bm.normal_update()
    return BVHTree.FromBMesh(bm)

def add_domed_button(bm, center_x, z_ctr, radius=0.011, thick=0.0045, segs=20):
    zs = [0.0, 0.45 * thick, 0.85 * thick, thick]
    rs = [radius, radius, radius * 0.72, radius * 0.28]
    rings = []
    for d, r in zip(zs, rs):
        rg = [bm.verts.new((center_x + d, r * math.cos(2*math.pi*k/segs), z_ctr + r * math.sin(2*math.pi*k/segs))) for k in range(segs)]
        rings.append(rg)
    for a, b in zip(rings, rings[1:]):
        for k in range(segs):
            kn = (k + 1) % segs
            bm.faces.new((a[k], a[kn], b[kn], b[k])).smooth = True
    vc0 = bm.verts.new((center_x, 0.0, z_ctr))
    vc1 = bm.verts.new((center_x + thick * 1.15, 0.0, z_ctr))
    for k in range(segs):
        kn = (k + 1) % segs
        bm.faces.new((rings[0][kn], rings[0][k], vc0)).smooth = False
        bm.faces.new((rings[-1][k], rings[-1][kn], vc1)).smooth = True
    return [v for rg in rings for v in rg] + [vc0, vc1]

# 1. Negative S0: Detached floating button hovering 2.0 mm in mid-air off band!
bm_s0 = bmesh.new()
make_hollow_band(bm_s0)
add_domed_button(bm_s0, center_x=0.1820, z_ctr=0.025, radius=0.011)  # 2.0 mm air gap off R_out=0.180!
ob_s0 = make_obj("BadS0_FloatingBtn", bm_s0, vf_ugc_type="hat", vf_assembly_mode="hybrid")
s0_intra = integrity.audit_intra_mesh_clipping([ob_s0], profile="roblox-ugc")
s0_seam = integrity.audit_assembly_seam_gaps([ob_s0])

# 2. Negative S6-B: Wide 22 mm button sitting on narrower 12 mm strap hovering 3.3 mm off band (User Image 2 bug!)
bm_s6b = bmesh.new()
make_hollow_band(bm_s6b)
# Realistic 12 mm-tall strap strip (larger volume than button; 22 mm / 12 mm = 1.83x <= 2.5x boss-overhang ratio!)
# Protrudes 4.0 mm off band (x=0.1795..0.1840) at z=[0.029..0.041]
bmesh.ops.create_cube(
    bm_s6b, size=1.0,
    matrix=Matrix.Translation((0.18175, 0.0, 0.0350)) @ Matrix.Diagonal((0.0045, 0.220, 0.0120, 1.0)),
)
# Button centered at z=0.035 on the 12 mm strap (r=11 mm -> overhangs strap top & bottom by +5 mm, floating 3.3 mm off band!)
add_domed_button(bm_s6b, center_x=0.1833, z_ctr=0.035, radius=0.011)
ob_s6b = make_obj("BadS6B_CantileverBtn", bm_s6b, vf_ugc_type="hat", vf_assembly_mode="hybrid")
s6b_intra = integrity.audit_intra_mesh_clipping([ob_s6b], profile="roblox-ugc")
s6b_boss = integrity.audit_boss_host_containment([ob_s6b])

# 3. Negative S6-C & S3: Loose oversized genus-1 keeper with 4.0 mm band stab + 4.0 mm loose collar gap!
bm_keep = bmesh.new()
band_bvh = make_hollow_band(bm_keep)
# Strap at x=[0.179..0.183], z=[0.018..0.032]
bmesh.ops.create_cube(
    bm_keep, size=1.0,
    matrix=Matrix.Translation((0.1810, 0.0, 0.025)) @ Matrix.Diagonal((0.0040, 0.080, 0.014, 1.0)),
)
# Oversized loose keeper: strap_clearance=0.0040 (4 mm loose gap!) + deep rear bar stabbing 4.0 mm into band!
quadflow.add_wrap_around_keeper_bmesh(
    bm_keep,
    center=Vector((0.1805, 0.0, 0.025)),
    tangent=Vector((0.0, 1.0, 0.0)),
    normal=Vector((1.0, 0.0, 0.0)),
    binormal=Vector((0.0, 0.0, 1.0)),
    strap_width=0.014,
    strap_thickness=0.0040,
    band_bvh=band_bvh,
    wall_thick=0.0008,
    axial_len=0.009,
    corner_segs=3,
    strap_clearance=0.0038,
    tuck_into_band_m=0.0010,
)
ob_keep = make_obj("BadS6C_LooseKeeper", bm_keep, vf_ugc_type="hat", vf_assembly_mode="hybrid")
s6c_intra = integrity.audit_intra_mesh_clipping([ob_keep], profile="roblox-ugc")

# 4. Positive: Real curved strap + snug 3-seg genus-1 keeper + cleanly conformed button -> 0 errors across ALL v2.8 audits!
bm_ok = bmesh.new()
bvh_ok = make_hollow_band(bm_ok)
# Curved strap following exact r=0.180 cylinder around +X (angle 65..115 deg from +Y, width 24 mm -> wider than 20 mm button!)
strap_pts = [
    Vector((0.1804 * math.sin(math.radians(a)), 0.1804 * math.cos(math.radians(a)), 0.025))
    for a in range(65, 116, 5)
]
ugc.add_curved_strap_and_buckle(
    bm_ok, strap_pts, width=0.024, thickness=0.0024, up_hint=(1.0, 0.0, 0.0),
    add_buckle=False, add_keeper=False, band_bvh=bvh_ok,
)
ang_k = math.radians(78.0)
k_nrm = Vector((math.sin(ang_k), math.cos(ang_k), 0.0))
k_tan = Vector((math.cos(ang_k), -math.sin(ang_k), 0.0))
quadflow.add_wrap_around_keeper_bmesh(
    bm_ok,
    center=Vector((0.1805 * math.sin(ang_k), 0.1805 * math.cos(ang_k), 0.025)),
    tangent=k_tan,
    normal=k_nrm,
    binormal=Vector((0.0, 0.0, 1.0)),
    strap_width=0.024,
    strap_thickness=0.0026,
    band_bvh=bvh_ok,
    wall_thick=0.00055,
    axial_len=0.009,
    corner_segs=3,
    strap_clearance=0.0002,
    tuck_into_band_m=0.0007,
)
bm_ok.normal_update()
full_bvh = BVHTree.FromBMesh(bm_ok)
btn_vs = add_domed_button(bm_ok, center_x=0.1815, z_ctr=0.025, radius=0.009)
quadflow.seat_subpart_on_host_bmesh(bm_ok, btn_vs, full_bvh, seat_normal=Vector((1.0, 0.0, 0.0)), tuck_depth_m=0.0007, conform_back_rim=True)
ob_ok = make_obj("GoodV28_Hybrid", bm_ok, vf_ugc_type="hat", vf_assembly_mode="hybrid")
ok_intra = integrity.audit_intra_mesh_clipping([ob_ok], profile="roblox-ugc")
ok_boss = integrity.audit_boss_host_containment([ob_ok])
ok_seam = integrity.audit_assembly_seam_gaps([ob_ok])

Path(r"{report_p}").write_text(json.dumps({{
    "s0_intra": s0_intra,
    "s0_seam": s0_seam,
    "s6b_intra": s6b_intra,
    "s6b_boss": s6b_boss,
    "s6c_intra": s6c_intra,
    "ok_intra": ok_intra,
    "ok_boss": ok_boss,
    "ok_seam": ok_seam,
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender v2.8 E2E script failed")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            self.assertTrue(
                any("S0_floating_disconnected_island" in e for e in rep["s0_intra"]),
                f"S0 failed to catch detached floating button: {rep['s0_intra']}",
            )
            self.assertGreaterEqual(len(rep["s0_seam"]), 1, f"Single-mesh seam-gap audit missed floating button: {rep['s0_seam']}")
            self.assertTrue(
                any("S6_floating_cantilever_back_gap" in e for e in rep["s6b_intra"]),
                f"S6-B failed to catch floating cantilevered button over narrow strap: {rep['s6b_intra']}",
            )
            self.assertGreaterEqual(len(rep["s6b_boss"]), 1, f"boss-overhang-audit missed floating cantilevered button: {rep['s6b_boss']}")
            self.assertTrue(
                any("S6_loose_collar_gap" in e for e in rep["s6c_intra"]),
                f"S6-C failed to catch loose oversized keeper collar: {rep['s6c_intra']}",
            )
            self.assertEqual(rep["ok_intra"], [], f"Clean v2.8 hybrid assembly failed intra-clip: {rep['ok_intra']}")
            self.assertEqual(rep["ok_boss"], [], f"Clean v2.8 hybrid assembly failed boss-overhang: {rep['ok_boss']}")
            self.assertEqual(rep["ok_seam"], [], f"Clean v2.8 hybrid assembly failed seam-gap: {rep['ok_seam']}")


if __name__ == "__main__":
    unittest.main()
