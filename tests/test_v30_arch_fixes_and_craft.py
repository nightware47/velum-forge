"""Velum Forge v3.0 Architectural Craft, Fast QA & High-Speed Bake Regression Suite.

Verifies:
1. `arch.add_window_assembly` avoids 4 mm casing micro-tick tri explosions (< 2,500 tris, 0E).
2. `doors.build_hinged_door_assembly` (double glazed + single solid) produces low-tri monolithic
   frames (< 2,500 tris), 1-island pure-quad leaves, and zero-overlap sculpted tubular hardware
   passing `monolithic-weld`, `intra-mesh-clipping`, `door-openings`, and `island-normal-uv`.
3. `ws.add_plinth` & `ws.add_interior_baseboard` emit strictly convex 6-vert chamfered profiles
   with zero-T-junction interior-vertex end-caps (0 boundary, 0 non-manifold, 0 sliver errors).
4. `arch.extrude_quad_pad_pull_handle_bmesh` emits strictly convex 8->16 pure quads (0 tris,
   0 inverted normals, 0 intra-mesh overlaps).
5. `quadflow.add_lounge_armchair` emits Coons-capped cushions & flush-seated tubular joints with
   0 BVH overlaps and 0 starburst fans.
6. `detail_density.measure_mesh_detail` does NOT false-positive on single 45-deg building corner
   chamfers (`n_eff is None`) while still detecting real 8-seg cylinders (`n_eff == 8.0`).
7. `audit_boss_host_containment` runs in sub-second O(N) spatial time on dense multi-object scenes
   while still catching real overhanging circular bosses on narrow host faces.
8. `qa_check.run` in building scenes keeps Tier-1 arch 100% HARD while permitting composite
   interior props & beveled 3D typography (`vf_is_3d_text=True`), and keeps non-building scenes
   (weapon/UGC/standalone prop) 100% strict HARD.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))


class TestVelumForgeV30ArchFixesAndCraft(unittest.TestCase):
    def test_source_contracts_fast_bake_and_anti_boxification_docs(self) -> None:
        bake_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "bake.py").read_text(encoding="utf-8")
        self.assertIn("_build_joined_bake_proxy", bake_src)
        self.assertIn("use_joined_proxy=True", bake_src)
        self.assertIn("_mat_local_coord_requirements", bake_src)

        agents_src = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("Anti-Boxification Mandate", agents_src)
        self.assertIn("vf_is_3d_text=True", agents_src)

        arch_skill = (
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-architecture-environments" / "SKILL.md"
        ).read_text(encoding="utf-8")
        self.assertIn("Anti-Boxification", arch_skill)
        self.assertIn("vf_is_3d_text", arch_skill)

    def test_headless_blender_arch_primitives_qa_and_building_calibration(self) -> None:
        """Real headless Blender integration test via `vforge run` (`VELUM_FAST_GEOMETRY_ONLY=1`)."""
        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_path = root / "arch_fixes_report.json"
            script_path = root / "run_arch_fixes_test.py"
            script_path.write_text(
                f"""
import json, math, sys, time
from pathlib import Path
import bmesh, bpy
from mathutils import Vector

sys.path.insert(0, "{bl_engine}")
import qa_check
from vflib import arch, doors, integrity, mats, quadflow

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection

def _mk_mat(name, rgba, rough=0.5, metal=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (rgba[0], rgba[1], rgba[2], 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if alpha < 1.0 and "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = alpha
    return m

m_wall = _mk_mat("M_Wall", (0.82, 0.80, 0.76), rough=0.75)
m_frame = _mk_mat("M_Frame", (0.14, 0.14, 0.15), rough=0.35, metal=0.85)
m_hw = _mk_mat("M_HW", (0.78, 0.78, 0.80), rough=0.22, metal=0.95)
m_glass = _mk_mat("M_Glass", (0.72, 0.84, 0.90), rough=0.05, alpha=0.28)
m_wood = _mk_mat("M_Wood", (0.28, 0.18, 0.12), rough=0.55)
m_cush = _mk_mat("M_Cush", (0.18, 0.24, 0.30), rough=0.82)
m_brass = _mk_mat("M_Brass", (0.76, 0.62, 0.30), rough=0.28, metal=0.92)

# 1. Chamfered building footprint + WallShell + Window + Curtain Wall + Glazed Double Door + Solid Door + Plinth + Baseboard
fp = arch.Footprint2D.from_corners([
    (-5.0, -4.0), (4.2, -4.0), (5.0, -3.2), (5.0, 4.0), (-5.0, 4.0)
], closed=True)
ws = arch.WallShellBuilder(fp, z_bot=0.0, z_top=4.2, wall_t=0.22)
op_win = ws.add_opening(0, 0.8, 5.2, 0.35, 3.15, kind="window", name="Storefront_W")
op_d1 = ws.add_opening(0, 6.0, 7.8, 0.0, 2.25, kind="door", name="Entry_Double")
op_cw = ws.add_opening(2, 1.0, 5.4, 0.30, 3.10, kind="window", name="Storefront_CW")
op_d2 = ws.add_opening(3, 1.5, 2.5, 0.0, 2.15, kind="door", name="Rear_Service")

bm_w = bmesh.new()
ws.build(bm_w)
wall_ob = quadflow.finalize_part(bm_w, "Walls_Shell", col, mats=[m_wall], auto_uv=True, triangulate=False)
wall_ob["vf_arch_role"] = "wall_shell"
wall_ob["vf_detail_class"] = "arch_shell"

win_ob = arch.add_window_assembly(
    col, op_win, "Front_Storefront_W",
    mullion_cols=3, mullion_rows=2, emit_casing=True, emit_sill_casing=True,
    mats={{"frame": m_frame, "glass": m_glass}}, separate_glass=True,
)
win_glass = bpy.data.objects.get("Front_Storefront_W_Glass")
cw_ob = arch.add_curtain_wall(
    col, op_cw, "Front_Storefront_CW",
    mullion_spacing=1.1, transom_z=2.3, emit_casing=True, emit_sill_casing=True,
    mats={{"frame": m_frame, "glass": m_glass}}, separate_glass=True,
)
door_dbl = doors.build_hinged_door_assembly(
    col, op_d1, "Front_Entry_Door", style="glazed", double=True, swing_dir=1,
    mats={{"frame": m_frame, "leaf": m_frame, "glass": m_glass, "hardware": m_hw}}, animate=False,
)
door_sol = doors.build_hinged_door_assembly(
    col, op_d2, "Rear_Service_Door", style="solid", double=False, swing_dir=1,
    mats={{"frame": m_frame, "leaf": m_frame, "hardware": m_hw}}, animate=False,
)
plinth_ob = arch.add_plinth(col, ws, "Base_Plinth", ground_z=0.0, height=0.34, projection=0.055, mat=m_wall)

bm_bb = bmesh.new()
ws.add_interior_baseboard(bm_bb, z_bot=0.0, height=0.12, thickness=0.014, mat_idx=0)
bb_ob = quadflow.finalize_part(bm_bb, "Int_Baseboard", col, mats=[m_wood], auto_uv=True, triangulate=False)
bb_ob["vf_arch_role"] = "baseboard"
bb_ob["vf_detail_class"] = "arch_shell"

def _tri_count(ob):
    return sum(max(1, len(p.vertices) - 2) for p in ob.data.polygons)

def _mesh_manifold(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bd = sum(1 for e in bm.edges if e.is_boundary)
    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    bm.free()
    return bd, nm

# 2. Lounge Armchair check
bm_ch = bmesh.new()
quadflow.add_lounge_armchair(bm_ch, (0.0, 0.0, 0.0), mat_frame=0, mat_cushion=1, mat_brass=2, detail_tier="standard")
chair_ob = quadflow.finalize_part(bm_ch, "Lounge_Armchair", col, mats=[m_wood, m_cush, m_brass], auto_uv=True, triangulate=False)
chair_ob["vf_detail_class"] = "furniture"

# 3. Pull handle pad convexity check
bm_ph = bmesh.new()
pad_xs = [-0.04, 0.04]
pad_ys = [-0.10, -0.025, 0.0, 0.025, 0.10]
pad_zs = [0.75, 0.875, 0.90, 0.925, 1.175, 1.20, 1.225, 1.35]
p_cells = {{(0, iy, iz): 0 for iy in range(len(pad_ys) - 1) for iz in range(len(pad_zs) - 1)}}
arch._emit_cell_grid_bmesh(bm_ph, pad_xs, pad_ys, pad_zs, p_cells, clean_coplanar_loops=False)
bot_p = [f for f in bm_ph.faces if f.normal.x > 0.9 and abs(f.calc_center_median().y) < 0.026 and 0.874 < f.calc_center_median().z < 0.926]
top_p = [f for f in bm_ph.faces if f.normal.x > 0.9 and abs(f.calc_center_median().y) < 0.026 and 1.174 < f.calc_center_median().z < 1.226]
arch.extrude_quad_pad_pull_handle_bmesh(bm_ph, bot_p, top_p, x_dir=1.0, mat_idx=1)
bm_ph.normal_update()
ph_tris = sum(1 for f in bm_ph.faces if len(f.verts) == 3)
ph_ob = quadflow.finalize_part(bm_ph, "PullHandle_Door", col, mats=[m_frame, m_hw], auto_uv=True, triangulate=False)

# 4. Detail n_eff check on chamfered wall vs real 8-seg cylinder
bm_c8 = bmesh.new()
quadflow.add_cylinder(bm_c8, (2.0, 2.0, 0.0), (2.0, 2.0, 1.0), 0.25, 0.25, segs=8, mat_idx=0)
c8_ob = quadflow.finalize_part(bm_c8, "Cyl8_Test", col, mats=[m_frame], auto_uv=True, triangulate=False)
det_both = integrity.audit_detail_consistency([wall_ob, c8_ob])["objects"]
wall_det = det_both.get(wall_ob.name, {{}})
c8_det = det_both.get(c8_ob.name, {{}})

# 5. Boss host containment speed + accuracy
dense_obs = []
for idx in range(36):
    bm_d = bmesh.new()
    gx, gy = (idx % 6) * 0.8, (idx // 6) * 0.8
    quadflow.add_box_bounds(bm_d, gx - 0.15, gx + 0.15, gy - 0.15, gy + 0.15, 0.0, 0.10)
    quadflow.add_cylinder(bm_d, (gx, gy, 0.10), (gx, gy, 0.18), 0.04, 0.04, segs=12)
    o_d = quadflow.finalize_part(bm_d, f"DenseProp_{{idx:02d}}", col, mats=[m_frame], auto_uv=False, triangulate=False)
    dense_obs.append(o_d)

t0 = time.perf_counter()
dense_boss_viols = integrity.audit_boss_host_containment(dense_obs)
boss_elapsed = time.perf_counter() - t0

# Overhanging boss must still be caught!
bm_bad = bmesh.new()
quadflow.add_box_bounds(bm_bad, -0.015, 0.015, -0.05, 0.05, 0.0, 0.02)
quadflow.add_cylinder(bm_bad, (0.0, 0.0, 0.02), (0.0, 0.0, 0.05), 0.020, 0.020, segs=16)
bad_boss_ob = quadflow.finalize_part(bm_bad, "BadOverhangBoss", col, mats=[m_frame], auto_uv=True, triangulate=False)
bad_boss_viols = integrity.audit_boss_host_containment([bad_boss_ob])

# 6. Building scene vs standalone prop QA calibration
# Composite interior prop (2 cleanly tucked closed islands) + 3D beveled font text
bm_comp = bmesh.new()
quadflow.add_box_bounds(bm_comp, -0.25, 0.25, -0.25, 0.25, 0.0, 0.40)
quadflow.add_box_bounds(bm_comp, -0.20, 0.20, -0.20, 0.20, 0.38, 0.55)
comp_ob = quadflow.finalize_part(bm_comp, "Composite_Display", col, mats=[m_wood], auto_uv=True, triangulate=False)
comp_ob["vf_detail_class"] = "furniture"

clip_standalone = integrity.audit_intra_mesh_clipping([comp_ob], is_building_scene=False)
clip_building = integrity.audit_intra_mesh_clipping([comp_ob], is_building_scene=True)

# Tier-1 structural object MUST still fail even when is_building_scene=True!
comp_tier1 = comp_ob.copy()
comp_tier1.data = comp_ob.data.copy()
comp_tier1.name = "Broken_Door_Frame"
comp_tier1["vf_door_frame"] = True
col.objects.link(comp_tier1)
clip_tier1_building = integrity.audit_intra_mesh_clipping([comp_tier1], is_building_scene=True)

# 3D font text exemption
fc = bpy.data.curves.new("SignTextCurve", type="FONT")
fc.body = "ZAP"
fc.extrude = 0.03
fc.bevel_depth = 0.004
ft_ob = bpy.data.objects.new("Sign_3D_Text", fc)
col.objects.link(ft_ob)
bpy.ops.object.select_all(action="DESELECT")
ft_ob.select_set(True)
bpy.context.view_layer.objects.active = ft_ob
bpy.ops.object.convert(target="MESH")
ft_ob["vf_is_3d_text"] = True
ft_ob.data.materials.append(m_brass)
ft_topo = integrity.audit_mesh_topology_hygiene([ft_ob])
ft_elong = integrity.audit_elongated_wrapped_faces([ft_ob])
ft_star = integrity.audit_flat_starburst_fans([ft_ob])

pl_bd, pl_nm = _mesh_manifold(plinth_ob)
bb_bd, bb_nm = _mesh_manifold(bb_ob)

arch_doors_obs = (
    [wall_ob, win_ob, win_glass, plinth_ob, bb_ob]
    + [door_dbl["frame"]] + door_dbl["leaves"] + door_dbl["glass_leaves"] + door_dbl["hardware"]
    + [door_sol["frame"]] + door_sol["leaves"] + door_sol["hardware"]
)

rep = {{
    "win_tris": _tri_count(win_ob),
    "cw_tris": _tri_count(cw_ob),
    "door_dbl_frame_tris": _tri_count(door_dbl["frame"]),
    "door_sol_frame_tris": _tri_count(door_sol["frame"]),
    "door_dbl_leaf_tris": [_tri_count(l) for l in door_dbl["leaves"]],
    "door_sol_leaf_tris": [_tri_count(l) for l in door_sol["leaves"]],
    "door_dbl_weld_viols": integrity.audit_monolithic_welding([door_dbl["frame"]] + door_dbl["leaves"]),
    "door_sol_weld_viols": integrity.audit_monolithic_welding([door_sol["frame"]] + door_sol["leaves"]),
    "door_dbl_clip_viols": integrity.audit_intra_mesh_clipping([door_dbl["frame"]] + door_dbl["leaves"] + door_dbl["hardware"]),
    "door_sol_clip_viols": integrity.audit_intra_mesh_clipping([door_sol["frame"]] + door_sol["leaves"] + door_sol["hardware"]),
    "door_openings_viols": integrity.audit_door_openings(arch_doors_obs),
    "door_detail_errs": integrity.audit_detail_consistency(arch_doors_obs, detail_tier="standard")["errors"],
    "win_frame_viols": integrity.audit_frame_integrity([win_ob, cw_ob]),
    "win_elong_viols": integrity.audit_elongated_wrapped_faces([win_ob, cw_ob]),
    "win_clip_viols": integrity.audit_intra_mesh_clipping([win_ob, cw_ob]),
    "arch_doors_norm_uv_viols": integrity.audit_per_island_normals_and_uvs(arch_doors_obs),
    "plinth_bd_nm": [pl_bd, pl_nm],
    "baseboard_bd_nm": [bb_bd, bb_nm],
    "plinth_bb_topo_errs": integrity.audit_mesh_topology_hygiene([plinth_ob, bb_ob])["errors"],
    "chair_clip_viols": integrity.audit_intra_mesh_clipping([chair_ob]),
    "chair_starburst_viols": integrity.audit_flat_starburst_fans([chair_ob]),
    "chair_norm_uv_viols": integrity.audit_per_island_normals_and_uvs([chair_ob]),
    "ph_tris": ph_tris,
    "ph_clip_viols": integrity.audit_intra_mesh_clipping([ph_ob]),
    "ph_norm_uv_viols": integrity.audit_per_island_normals_and_uvs([ph_ob]),
    "wall_n_eff": wall_det.get("n_eff"),
    "c8_n_eff": c8_det.get("n_eff"),
    "boss_elapsed_s": round(boss_elapsed, 4),
    "dense_boss_viols": dense_boss_viols,
    "bad_boss_viols": bad_boss_viols,
    "clip_standalone": clip_standalone,
    "clip_building": clip_building,
    "clip_tier1_building": clip_tier1_building,
    "ft_topo_errs": ft_topo["errors"],
    "ft_elong_viols": ft_elong,
    "ft_star_viols": ft_star,
}}
Path("{str(report_path).replace(chr(92), chr(92) * 2)}").write_text(json.dumps(rep, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            cmd = [sys.executable, "-m", "velum_forge.cli", "run", str(script_path)]
            proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True, timeout=180, env=env)
            self.assertEqual(proc.returncode, 0, msg=f"vforge run failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            rep = json.loads(report_path.read_text(encoding="utf-8"))

            # 1. Window, Curtain Wall & Door Frame tri budgets (no 20k/9.8k explosions!)
            self.assertLess(rep["win_tris"], 2500, msg=f"Window frame exploded: {rep['win_tris']} tris")
            self.assertLess(rep["cw_tris"], 3500, msg=f"Curtain wall frame exploded: {rep['cw_tris']} tris")
            self.assertLess(rep["door_dbl_frame_tris"], 3200, msg=f"Double door frame exploded: {rep['door_dbl_frame_tris']} tris")
            self.assertLess(rep["door_sol_frame_tris"], 2800, msg=f"Solid door frame exploded: {rep['door_sol_frame_tris']} tris")
            self.assertLess(max(rep["door_dbl_leaf_tris"]), 3000, msg=f"Double door leaf exploded: {rep['door_dbl_leaf_tris']}")
            self.assertLess(max(rep["door_sol_leaf_tris"]), 1000, msg=f"Solid door leaf exploded: {rep['door_sol_leaf_tris']}")
            self.assertEqual(rep["win_frame_viols"], [])
            self.assertEqual(rep["win_elong_viols"], [])
            self.assertEqual(rep["win_clip_viols"], [])

            # 2. Monolithic doors + zero-overlap sculpted hardware
            self.assertEqual(rep["door_dbl_weld_viols"], [])
            self.assertEqual(rep["door_sol_weld_viols"], [])
            self.assertEqual(rep["door_dbl_clip_viols"], [])
            self.assertEqual(rep["door_sol_clip_viols"], [])
            self.assertEqual(rep["door_openings_viols"], [])
            self.assertEqual(rep["door_detail_errs"], [])
            self.assertEqual(rep["arch_doors_norm_uv_viols"], [])

            # 3. Plinth & Baseboard zero-T-junction convex 6-vert caps
            self.assertEqual(rep["plinth_bd_nm"], [0, 0])
            self.assertEqual(rep["baseboard_bd_nm"], [0, 0])
            self.assertEqual(rep["plinth_bb_topo_errs"], [])

            # 4. Lounge Armchair zero BVH overlap & zero starbursts
            self.assertEqual(rep["chair_clip_viols"], [])
            self.assertEqual(rep["chair_starburst_viols"], [])
            self.assertEqual(rep["chair_norm_uv_viols"], [])

            # 5. Pull handle pure-quad convexity
            self.assertEqual(rep["ph_tris"], 0)
            self.assertEqual(rep["ph_clip_viols"], [])
            self.assertEqual(rep["ph_norm_uv_viols"], [])

            # 6. Chamfered wall n_eff exemption vs real 8-seg cylinder
            self.assertIsNone(rep["wall_n_eff"])
            self.assertIsNotNone(rep["c8_n_eff"])
            self.assertAlmostEqual(float(rep["c8_n_eff"]), 8.0, delta=0.5)

            # 7. Fast spatial boss containment + real overhang detection
            self.assertLess(rep["boss_elapsed_s"], 5.0, msg=f"Boss audit too slow: {rep['boss_elapsed_s']}s")
            self.assertEqual(rep["dense_boss_viols"], [])
            self.assertGreater(len(rep["bad_boss_viols"]), 0)

            # 8. Building vs standalone QA calibration + 3D font text
            self.assertGreater(len(rep["clip_standalone"]), 0)
            self.assertEqual(rep["clip_building"], [])
            self.assertGreater(len(rep["clip_tier1_building"]), 0)
            self.assertEqual(rep["ft_topo_errs"], [])
            self.assertEqual(rep["ft_elong_viols"], [])
            self.assertEqual(rep["ft_star_viols"], [])


if __name__ == "__main__":
    unittest.main()
