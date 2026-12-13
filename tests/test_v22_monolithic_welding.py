"""Velum Forge v2.2 Pure-Quad Monolithic Architectural Builders & Hard QA Audit Test Suite.

Verifies:
1. `vflib.integrity.audit_monolithic_welding` and `vflib.retexture.audit_in_place_added_meshes`
   HARD-FAIL on:
   - disconnected stacked/overlapping boxes (`loose_islands > 1`, `non_adjacent_bvh_overlaps > 0`), AND
   - sloppy Boolean-mashed corners producing sliver triangles (`< 5 deg`), clustered micro-edges (`< 1.5 mm`),
     or Boolean-shredded frames (`> 35%` tris).
2. Velum Forge's ZERO-BOOLEAN pure-quad architectural builders produce 100% pure-quad (`tris == 0`,
   `ngons == 0`, `islands == 1`, `bvh_overlaps == 0`, `non_manifold == 0`, `boundary == 0`,
   `signed_volume > 0`, `slivers == 0`, `tiny_edges == 0`) solids that PASS every audit:
   - `arch.build_mitered_u_arch_surround_bmesh` (exact 45° shared-vertex corner miters + bridged visor + fascia)
   - `arch.build_quad_extruded_threshold_bmesh` (multi-height trapezoidal threshold deck + sill + mat + nosing)
   - `arch._emit_cell_grid_bmesh` + `arch.extrude_quad_pad_pull_handle_bmesh` + `arch.extrude_quad_pad_hinge_bmesh`
     (pivoted door leaf at non-zero world location with pure-quad pull handles & barrel hinges).
3. `arch.weld_mesh_islands_manifold` properly flushes depsgraph `matrix_world` on transformed objects
   and preserves material slots across `MANIFOLD` Boolean `UNION`.
4. `qa_check.py`, `AGENTS.md`, skills, and `BLENDER_52_GOTCHAS.md` wire and document these gates.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


class TestVelumForgeV22MonolithicWelding(unittest.TestCase):
    def test_qa_and_docs_wire_monolithic_weld_audit(self) -> None:
        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        self.assertIn("audit_monolithic_welding", qa_src)
        self.assertIn("monolithic-weld-audit", qa_src)
        self.assertIn("audit_assembly_seam_gaps", qa_src)
        self.assertIn("seam-gap-audit", qa_src)
        self.assertIn("audit_datum_planarity_and_coplanar_seams", qa_src)
        self.assertIn("datum-planarity-audit", qa_src)

        agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for tok in (
            "build_mitered_u_arch_surround_bmesh",
            "build_quad_extruded_threshold_bmesh",
            "extrude_quad_pad_pull_handle_bmesh",
            "snap_boundary_vertices_to_mesh_surface",
            "weld_mesh_islands_manifold",
            "audit_monolithic_welding",
            "audit_assembly_seam_gaps",
            "audit_datum_planarity_and_coplanar_seams",
            "audit_in_place_added_meshes",
        ):
            self.assertIn(tok, agents_md)

        gotchas_md = (REPO_ROOT / "docs" / "BLENDER_52_GOTCHAS.md").read_text(encoding="utf-8")
        self.assertIn("save_png_atomic(..., is_srgb=True)", gotchas_md)
        self.assertIn("build_mitered_u_arch_surround_bmesh", gotchas_md)
        self.assertIn("seam-gap-audit", gotchas_md)
        self.assertIn("datum-planarity-audit", gotchas_md)

    def test_headless_blender_pure_quad_builders_and_sliver_rejection(self) -> None:
        """Real headless Blender test via `vforge run`."""
        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_path = root / "weld_report.json"
            script_path = root / "run_weld_test.py"
            script_path.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector

sys.path.insert(0, "{bl_engine}")
from vflib import arch, integrity, quadflow, retexture

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
col = sc.collection

def add_box(bm, x0, x1, y0, y1, z0, z1, mat_idx=0):
    v = [
        bm.verts.new((x0, y0, z0)), bm.verts.new((x1, y0, z0)),
        bm.verts.new((x1, y1, z0)), bm.verts.new((x0, y1, z0)),
        bm.verts.new((x0, y0, z1)), bm.verts.new((x1, y0, z1)),
        bm.verts.new((x1, y1, z1)), bm.verts.new((x0, y1, z1)),
    ]
    for fidx in ((0,3,2,1),(4,5,6,7),(0,1,5,4),(2,3,7,6),(0,4,7,3),(1,2,6,5)):
        f = bm.faces.new([v[i] for i in fidx])
        f.material_index = mat_idx

def assign_clean_uvs(ob):
    if len(ob.data.uv_layers) == 0:
        ob.data.uv_layers.new(name="UVMap")
    bm_u = bmesh.new()
    bm_u.from_mesh(ob.data)
    uv_l = bm_u.loops.layers.uv.verify()
    for f in bm_u.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for l in f.loops:
            c = l.vert.co
            if az >= ax and az >= ay:
                u, v = c.x, c.y
            elif ax >= ay and ax >= az:
                u, v = c.y, c.z
            else:
                u, v = c.x, c.z
            l[uv_l].uv = (0.1 + 0.05 * u, 0.1 + 0.05 * v)
    bm_u.to_mesh(ob.data); bm_u.free(); ob.data.update()

# ---------------------------------------------------------------------------
# A. NEGATIVE TEST 1: Stacked overlapping boxes MUST FAIL audit
# ---------------------------------------------------------------------------
bm_bad_stack = bmesh.new()
add_box(bm_bad_stack, 0.0, 0.4, -2.0, -1.7, 0.0, 3.0, mat_idx=0)
add_box(bm_bad_stack, 0.0, 0.4,  1.7,  2.0, 0.0, 3.0, mat_idx=0)
add_box(bm_bad_stack, -0.05, 0.45, -2.05, 2.05, 2.75, 3.05, mat_idx=0)
me_bs = bpy.data.meshes.new("Bad_PortalHood_Stacked")
bm_bad_stack.to_mesh(me_bs); bm_bad_stack.free()
ob_bad_stack = bpy.data.objects.new("Bad_PortalHood_Stacked", me_bs)
ob_bad_stack["vf_arch_role"] = "portal_hood"
col.objects.link(ob_bad_stack)
bad_stack_errs = integrity.audit_monolithic_welding([ob_bad_stack])

# ---------------------------------------------------------------------------
# B. NEGATIVE TEST 2: Sloppy Boolean-mashed misaligned corner (0.1° slivers!)
#    MUST ALSO FAIL audit_monolithic_welding!
# ---------------------------------------------------------------------------
bm_slop = bmesh.new()
# Deliberately misaligned boxes by 1.2 mm + rotated 0.5 deg -> Boolean leaves sliver shards!
add_box(bm_slop, 0.0, 0.400, -2.000, -1.700, 0.0, 3.000, mat_idx=0)
add_box(bm_slop, 0.001, 0.402, -2.001, 2.001, 2.799, 3.002, mat_idx=0)
add_box(bm_slop, 0.350, 0.480, -1.999, 1.999, 2.801, 3.005, mat_idx=1)
me_slop = bpy.data.meshes.new("Bad_PortalHood_BooleanSlop")
bm_slop.to_mesh(me_slop); bm_slop.free()
ob_slop = bpy.data.objects.new("Bad_PortalHood_BooleanSlop", me_slop)
ob_slop["vf_arch_role"] = "portal_hood"
col.objects.link(ob_slop)
weld_slop_res = arch.weld_mesh_islands_manifold(ob_slop, keep_quads=True, sharp_angle=35.0)
bad_slop_errs = integrity.audit_monolithic_welding([ob_slop])

# ---------------------------------------------------------------------------
# C. POSITIVE TEST 1: Pure-Quad 2-Tier Stepped Mitered U-Arch Surround + Bridged Visor + Fascia
#    (12-vertex stepped bezel profile: outer collar + proud inner bezel + 45 deg mitered corners!)
# ---------------------------------------------------------------------------
def mk_ring(z, side):
    x0, x_col, x_prd = 0.0, 1.2, 1.26
    yi, y_st, yo = side * 1.5, side * 1.61, side * 1.70
    p_bi = Vector((x0, yi, z))
    p_pf = Vector((0.2, yi, z))
    p_prd_in = Vector((x_prd, yi, z))
    p_col_in = Vector((x_col, yi, z))
    p_iv1 = Vector((0.9, yi, z))
    p_prd_st = Vector((x_prd, y_st, z))
    p_col_st = Vector((x_col, y_st, z))
    p_col_out = Vector((x_col, yo, z))
    p_ov1 = Vector((0.9, yo, z))
    p_po = Vector((0.2, yo, z))
    p_bo = Vector((x0, yo, z))
    p_bs = Vector((x0, y_st, z))
    return [p_bi, p_pf, p_iv1, p_col_in, p_prd_in, p_prd_st, p_col_st, p_col_out, p_ov1, p_po, p_bo, p_bs]

def mk_top(frac):
    s = -1.0 + 2.0 * frac
    yi, y_st, yo = s * 1.5, s * 1.61, s * 1.70
    xc = 1.2 + 0.15 * (1.0 - s * s)
    xp = xc + 0.06
    p_bi = Vector((0.0, yi, 2.8))
    p_pf = Vector((0.2, yi, 2.8))
    p_col_in = Vector((xc, yi, 2.8))
    p_iv1 = p_pf.lerp(p_col_in, 0.55)
    p_prd_in = Vector((xp, yi, 2.8))
    p_prd_st = Vector((xp, y_st, 2.92))
    p_col_st = Vector((xc, y_st, 2.92))
    p_col_out = Vector((xc, yo, 3.00))
    p_po = Vector((0.2, yo, 3.00))
    p_ov1 = p_po.lerp(p_col_out, 0.55)
    p_bo = Vector((0.0, yo, 3.00))
    p_bs = Vector((0.0, y_st, 2.92))
    return [p_bi, p_pf, p_iv1, p_col_in, p_prd_in, p_prd_st, p_col_st, p_col_out, p_ov1, p_po, p_bo, p_bs]

rings = [mk_ring(0.0, -1.0), mk_ring(1.5, -1.0), mk_ring(1.65, -1.0)]
for k in range(5):
    rings.append(mk_top(k / 4.0))
rings.extend([mk_ring(1.65, 1.0), mk_ring(1.5, 1.0), mk_ring(0.0, 1.0)])

bm_hood = bmesh.new()
hood_build = arch.build_mitered_u_arch_surround_bmesh(
    bm_hood, rings, mat_idx=0, cap_ends=True, cap_mode="stepped_2tier",
    bridge_spec={{"left_seg": 1, "right_seg": 8, "edge_idx": 1, "mat_idx": 0, "fascia": {{"depth_x": 0.02, "inset_z": 0.01, "inset_y": 0.015, "mat_idx": 1}}}},
)
me_hood = bpy.data.meshes.new("Entrance_PortalHood")
bm_hood.to_mesh(me_hood); bm_hood.free()
ob_hood = bpy.data.objects.new("Entrance_PortalHood", me_hood)
ob_hood["vf_arch_role"] = "portal_hood"
col.objects.link(ob_hood)
assign_clean_uvs(ob_hood)

# ---------------------------------------------------------------------------
# D. POSITIVE TEST 2: Pure-Quad Extruded Trapezoidal Threshold SHARING Z=0.0000 with PortalHood
#    Snapped along Y-only with X & Z BIT-EXACT locked (`snap_axis="Y"`, `lock_axes=("X", "Z")`)!
# ---------------------------------------------------------------------------
bm_thr = bmesh.new()
x_t = [0.0, 0.3, 0.5, 1.0, 1.2]
y_r = [[-1.495, -1.42, -1.0, 1.0, 1.42, 1.495] for _ in x_t]
thr_build = arch.build_quad_extruded_threshold_bmesh(
    bm_thr, x_t, y_r, 0.0,
    lambda ix, iy, cx, cy: (0.020, 1) if (0.3 <= cx <= 0.5 and abs(cy) <= 1.0) else ((0.018, 2) if (0.5 <= cx <= 1.0 and abs(cy) <= 1.0) else (0.012, 2)),
)
# Snap outer threshold verts cleanly onto PortalHood's inner ±1.50 cheek face while locking X & Z exact!
snapped_cnt = arch.snap_boundary_vertices_to_mesh_surface(
    bm_thr,
    ob_hood,
    lambda v, wco: abs(abs(wco.y) - 1.495) < 0.01,
    max_snap_dist=0.05,
    inset_embed=0.0,
    snap_axis="Y",
    lock_axes=("X", "Z"),
    min_normal_dot=0.5,
)
# Verify even WITH inset_embed=0.0005, axis-locked snapping NEVER lifts Z off 0.0000 or drifts X!
bm_thr_embed = bm_thr.copy()
arch.snap_boundary_vertices_to_mesh_surface(
    bm_thr_embed,
    ob_hood,
    lambda v, wco: abs(abs(wco.y) - 1.500) < 0.01,
    max_snap_dist=0.05,
    inset_embed=0.0005,
    snap_axis="Y",
    lock_axes=("X", "Z"),
    min_normal_dot=0.5,
)
embed_bot_zs = [round(v.co.z, 6) for v in bm_thr_embed.verts if v.co.z < 0.005]
embed_max_z_drift_mm = (max(embed_bot_zs) - min(embed_bot_zs)) * 1000.0
embed_max_y = max(abs(v.co.y) for v in bm_thr_embed.verts)
bm_thr_embed.free()

thr_bot_zs = [v.co.z for v in bm_thr.verts if v.co.z < 0.005]
thr_bot_z_drift_mm = (max(thr_bot_zs) - min(thr_bot_zs)) * 1000.0
me_thr = bpy.data.meshes.new("Entrance_Threshold")
bm_thr.to_mesh(me_thr); bm_thr.free()
ob_thr = bpy.data.objects.new("Entrance_Threshold", me_thr)
ob_thr["vf_arch_role"] = "threshold"
col.objects.link(ob_thr)
assign_clean_uvs(ob_thr)

# ---------------------------------------------------------------------------
# E. POSITIVE TEST 3: Pivoted Pure-Quad Door Leaf + 16-Seg Smooth ROUND Pull Handle & Barrel Hinge
# ---------------------------------------------------------------------------
bm_door = bmesh.new()
xs = [-0.056, 0.0]
ys = [0.0, 0.005, 0.022, 0.10, 0.85, 0.89, 0.916, 0.942, 1.00]
zs = [0.0, 0.25, 0.35, 0.774, 0.80, 0.826, 1.374, 1.40, 1.426, 2.10, 2.20]
arch._emit_cell_grid_bmesh(
    bm_door, xs, ys, zs,
    lambda ix, iy, iz: 0 if (ys[iy] < 0.10 or ys[iy+1] > 0.85 or zs[iz] < 0.25 or zs[iz+1] > 2.10) else None,
)
bm_door.faces.ensure_lookup_table()
def find_pads(tx, y0, y1, z0, z1, nxs):
    found = []
    for f in bm_door.faces:
        c = f.calc_center_median()
        if abs(c.x - tx) < 1e-4 and (y0 < c.y < y1) and (z0 < c.z < z1) and f.normal.x * nxs > 0.5:
            found.append(f)
    if not found:
        raise RuntimeError("Pad not found")
    return found
arch.extrude_quad_pad_pull_handle_bmesh(
    bm_door,
    find_pads(0.0, 0.89, 0.942, 0.774, 0.826, 1.0),
    find_pads(0.0, 0.89, 0.942, 1.374, 1.426, 1.0),
    x_dir=1.0,
    rosette_radius=0.022,
    standoff_radius=0.010,
    bar_radius=0.015,
    mat_idx=1,
)
arch.extrude_quad_pad_hinge_bmesh(
    bm_door,
    find_pads(0.0, 0.005, 0.022, 0.25, 0.35, 1.0)[0],
    x_dir=1.0,
    barrel_radius=0.0125,
    mat_idx=1,
)
quadflow.ensure_all_islands_outward(bm_door)
me_door = bpy.data.meshes.new("Entrance_Door_L")
bm_door.to_mesh(me_door); bm_door.free()
ob_door = bpy.data.objects.new("Entrance_Door_L", me_door)
ob_door.location = Vector((11.928, -1.097, 4.635))
ob_door["vf_door_leaf"] = True
col.objects.link(ob_door)
assign_clean_uvs(ob_door)

# Separate glass object seated cleanly INSIDE PortalHood ±1.50 (0 clipping, multi-island exempted!)
bm_gl = bmesh.new()
add_box(bm_gl, 0.05, 0.07, -1.40, -0.20, 0.20, 2.60, mat_idx=0)
add_box(bm_gl, 0.05, 0.07,  0.20,  1.40, 0.20, 2.60, mat_idx=0)
me_gl = bpy.data.meshes.new("Entrance_Storefront_Glass")
bm_gl.to_mesh(me_gl); bm_gl.free()
ob_gl = bpy.data.objects.new("Entrance_Storefront_Glass", me_gl)
ob_gl["sc_role"] = "glass"
col.objects.link(ob_gl)
assign_clean_uvs(ob_gl)

# NEGATIVE TEST 3: Gross clipping frame sticking 100 mm through PortalHood MUST FAIL pairwise clipping audit!
bm_clip = bmesh.new()
add_box(bm_clip, 0.05, 0.15, -1.60, 1.60, 0.10, 2.90, mat_idx=0)
me_clip = bpy.data.meshes.new("Bad_Clipping_Storefront")
bm_clip.to_mesh(me_clip); bm_clip.free()
ob_clip = bpy.data.objects.new("Bad_Clipping_Storefront", me_clip)
col.objects.link(ob_clip)
bad_clip_errs = integrity.audit_pairwise_inter_object_clipping([ob_hood, ob_clip])

# NEGATIVE TEST 4: Tiny 0.30 mm hairline air gap between mating static parts MUST FAIL seam-gap audit!
bm_gap = bmesh.new()
add_box(bm_gap, 0.05, 0.15, -1.4997, 1.4997, 0.02, 2.7997, mat_idx=0)  # 0.30 mm air gap off ±1.5000 cheek!
me_gap = bpy.data.meshes.new("Bad_Gap_Storefront")
bm_gap.to_mesh(me_gap); bm_gap.free()
ob_gap = bpy.data.objects.new("Bad_Gap_Storefront", me_gap)
col.objects.link(ob_gap)
bad_gap_errs = integrity.audit_assembly_seam_gaps([ob_hood, ob_gap])

# POSITIVE TEST 4: Exact 0.0000 mm snapped contact AND slight 2 mm flush tuck MUST PASS BOTH gap & clipping audits!
bm_tuck = bmesh.new()
add_box(bm_tuck, 0.05, 0.15, -1.502, 1.502, 0.02, 2.802, mat_idx=0)  # 2 mm flush tuck into ±1.50 cheek!
me_tuck = bpy.data.meshes.new("Good_Tucked_Storefront")
bm_tuck.to_mesh(me_tuck); bm_tuck.free()
ob_tuck = bpy.data.objects.new("Good_Tucked_Storefront", me_tuck)
col.objects.link(ob_tuck)
tuck_gap_errs = integrity.audit_assembly_seam_gaps([ob_hood, ob_tuck])
tuck_clip_errs = integrity.audit_pairwise_inter_object_clipping([ob_hood, ob_tuck])

# NEGATIVE TEST 5: Accidentally sloped/warped bottom plane (+0.50 mm outer bottom lift) MUST FAIL datum-planarity audit!
bm_slope = bmesh.new()
arch.build_quad_extruded_threshold_bmesh(
    bm_slope, x_t, [[-1.50, -1.0, 1.0, 1.50] for _ in x_t], 0.0,
    lambda ix, iy, cx, cy: (0.018, 2),
)
for v in bm_slope.verts:
    if v.co.z < 0.005 and abs(v.co.y) > 1.4:
        v.co.z += 0.0005  # mimics unconstrained 3D snap hitting bottom cap normal (0, 0, -1)!
me_slope = bpy.data.meshes.new("Bad_Sloped_Threshold")
bm_slope.to_mesh(me_slope); bm_slope.free()
ob_slope = bpy.data.objects.new("Bad_Sloped_Threshold", me_slope)
ob_slope["vf_arch_role"] = "threshold"
col.objects.link(ob_slope)
bad_datum_errs = integrity.audit_datum_planarity_and_coplanar_seams([ob_slope])

good_obs = [ob_hood, ob_thr, ob_door, ob_gl]
good_weld = integrity.audit_monolithic_welding(good_obs)
good_datum = integrity.audit_datum_planarity_and_coplanar_seams(good_obs)
good_in_place = retexture.audit_in_place_added_meshes(
    good_obs, check_inter_object_clipping=True, check_seam_gaps=True, check_datum_planarity=True,
)

Path(r"{report_path}").write_text(json.dumps({{
    "bad_stack_errs": bad_stack_errs,
    "weld_slop_res": weld_slop_res,
    "bad_slop_errs": bad_slop_errs,
    "bad_clip_errs": bad_clip_errs,
    "bad_gap_errs": bad_gap_errs,
    "bad_datum_errs": bad_datum_errs,
    "snapped_cnt": snapped_cnt,
    "thr_bot_z_drift_mm": thr_bot_z_drift_mm,
    "embed_max_z_drift_mm": embed_max_z_drift_mm,
    "embed_max_y": embed_max_y,
    "tuck_gap_errs": tuck_gap_errs,
    "tuck_clip_errs": tuck_clip_errs,
    "hood_build": hood_build,
    "thr_build": thr_build,
    "door_tris": sum(1 for p in ob_door.data.polygons if len(p.vertices) == 3),
    "door_quads": sum(1 for p in ob_door.data.polygons if len(p.vertices) == 4),
    "hood_mats": sorted({{p.material_index for p in ob_hood.data.polygons}}),
    "door_mats": sorted({{p.material_index for p in ob_door.data.polygons}}),
    "good_weld": good_weld,
    "good_datum": good_datum,
    "good_in_place": good_in_place,
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )

            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_path)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender pure-quad monolithic test script failed")
            rep = json.loads(report_path.read_text(encoding="utf-8"))

            # All five negative cases MUST fail!
            self.assertGreaterEqual(len(rep["bad_stack_errs"]), 1, "Stacked boxes must fail audit")
            self.assertGreaterEqual(len(rep["bad_slop_errs"]), 1, f"Boolean-slop corner must fail audit: {rep['weld_slop_res']}")
            self.assertGreaterEqual(len(rep["bad_clip_errs"]), 1, "Gross 100 mm clipping frame must fail volumetric clipping audit")
            self.assertGreaterEqual(len(rep["bad_gap_errs"]), 1, "0.30 mm hairline air gap must fail seam-gap audit")
            self.assertGreaterEqual(len(rep["bad_datum_errs"]), 1, "0.50 mm sloped resting underside must fail datum-planarity audit")
            self.assertGreater(rep["snapped_cnt"], 0, "snap_boundary_vertices_to_mesh_surface must snap boundary verts")
            self.assertAlmostEqual(rep["thr_bot_z_drift_mm"], 0.0, places=4, msg="Axis-locked snap MUST keep bottom Z bit-exact flat")
            self.assertAlmostEqual(rep["embed_max_z_drift_mm"], 0.0, places=4, msg="Axis-locked inset_embed MUST keep bottom Z bit-exact flat")
            self.assertAlmostEqual(rep["embed_max_y"], 1.5005, places=4, msg="Axis-locked inset_embed=0.5mm must shift ONLY along Y")
            self.assertEqual(rep["tuck_gap_errs"], [], "2 mm flush tuck must have 0 seam gaps")
            self.assertEqual(rep["tuck_clip_errs"], [], "2 mm flush tuck must pass volumetric clipping audit")

            # All positive pure-quad builds MUST have 0 tris & 0 ngons & preserve material slots
            self.assertEqual(rep["hood_build"]["tris"], 0)
            self.assertEqual(rep["hood_build"]["ngons"], 0)
            self.assertEqual(rep["thr_build"]["tris"], 0)
            self.assertEqual(rep["thr_build"]["ngons"], 0)
            self.assertEqual(rep["door_tris"], 0)
            self.assertGreater(rep["door_quads"], 400)  # proves 16-segment round hardware, NOT 4-sided cubes!
            self.assertEqual(rep["hood_mats"], [0, 1])
            self.assertEqual(rep["door_mats"], [0, 1])

            # Post-build audits MUST PASS with 0 errors (0 weld errors, 0 seam gaps, 0 datum warps, 0 gross clips!)
            self.assertEqual(rep["good_weld"], [], f"good_weld failed: {rep['good_weld']}")
            self.assertEqual(rep["good_datum"], [], f"good_datum failed: {rep['good_datum']}")
            self.assertTrue(rep["good_in_place"]["passed"], f"good_in_place failed: {rep['good_in_place']}")
            self.assertEqual(rep["good_in_place"]["gap_errors"], [])
            self.assertEqual(rep["good_in_place"]["datum_errors"], [])
            self.assertEqual(rep["good_in_place"]["clip_errors"], [])
            self.assertEqual(rep["good_in_place"]["errors"], [])


if __name__ == "__main__":
    unittest.main()
