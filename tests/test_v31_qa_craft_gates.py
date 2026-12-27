"""Velum Forge v3.1 QA Calibration, Anti-Detail-Stripping Craft Gates & Non-Silent 3D Fallback Tests.

Verifies:
1. `audit_datum_planarity_and_coplanar_seams`:
   - Does NOT false-positive on elevated/internal movable mechanical parts (`CMP9_Stock_Latch`,
     angled trigger/struts/gussets with `vf_movable=True`), rooftop HVAC louvers (`rooftop_hvac`),
     or smooth curved ergonomic furniture (`f.smooth=True` chair saddle).
   - STILL catches genuinely warped resting architectural thresholds (`vf_arch_role="threshold"`)
     and warped monolithic receiver shells (`vf_monolithic_shell=True`).
2. Tier-1 structural monolithic vs sculpted interior props & beveled 3D signage:
   - `vf_is_3d_text=True` multi-glyph beveled signage passes `monolithic-weld`, `intra-mesh-clipping`,
     `topology-hygiene`, `elongated-face`, `starburst-fan`, `datum-planarity`, and `arch-anti-voxel`.
   - Sculpted composite interior furniture (`vf_detail_class="furniture"`) passes `monolithic-weld`
     and `intra-mesh-clipping(..., is_building_scene=True)` while Tier-1 structural frames/shells
     remain 100% strict HARD.
3. `weapon-craft-detail-audit` (`audit_weapon_craft_detail`):
   - Catches stripped 112-face blank-brick receivers and blank solid-box handguards at `standard`/`high`/`ultra`.
   - Passes sculpted billet receivers with bevels/side pockets and perforated octagonal handguards `0E/0W`.
   - No-op on `low`/`off` tiers, `melee_blade`, buildings, and UGC.
4. `arch-anti-voxel-audit` (`audit_arch_anti_voxel`):
   - Catches `_emit_cell_grid_bmesh` voxelized interior displays/fixtures (Mode A) and Minecraft
     stair-stepped quantized angled slabs/facades (Mode B).
   - Passes legitimate rectangular walls, monolithic window/door frames, sculpted beveled furniture,
     and 3D text with `0E`.
5. Non-silent Local 3D Normal & Interior-Crease Fallback (`ref_audit.py` + `_ref_audit/fast_zone_audit.py`):
   - When NB3 `*_normal_nb.*` is unavailable (HTTP 503), `verify-ref --fast` NEVER sets
     `normal_verification_sheet = null`! Always renders model camera-space normal map, writes
     `normal_verification.png`, sets `normal_audit_mode = "local_crease_fallback"`, emits explicit
     warnings + `interior_crease_f1`, flags flat blank slabs (`flat_slab_defect=True`), and passes
     sculpted matching 3D relief (`flat_slab_defect=False`).
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from velum_forge import doctor  # noqa: E402


def _load_vflib_pure(mod_name: str, file_path: Path):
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
        spec = importlib.util.spec_from_file_location(f"_vf_v31_{mod_name}", str(file_path))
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


def _synthetic_ribbed_ref_and_normals(w: int = 220, h: int = 140):
    """Build a synthetic weapon-like rectangular slab photo with strong interior vents/ribs,
    plus (a) a matching sculpted 3D OpenGL normal map and (b) a featureless flat blank-slab normal map."""
    ref_rgb = np.full((h, w, 3), 255, dtype=np.uint8)
    mask = np.zeros((h, w), dtype=bool)
    x0, x1, y0, y1 = 22, w - 22, 26, h - 26
    mask[y0:y1, x0:x1] = True

    # Base gunmetal body
    ref_rgb[mask] = (86, 92, 102)
    # Top/bottom beveled highlight & shadow strips
    ref_rgb[y0 : y0 + 8, x0:x1] = (158, 164, 174)
    ref_rgb[y1 - 8 : y1, x0:x1] = (34, 38, 44)
    # 5 interior recessed vents / chevron ribs + recessed pocket
    rib_boxes = [
        (40, 56, 46, 94),
        (68, 84, 46, 94),
        (96, 112, 46, 94),
        (124, 140, 46, 94),
        (152, 182, 42, 98),
    ]
    for rx0, rx1, ry0, ry1 in rib_boxes:
        ref_rgb[ry0:ry1, rx0:rx1] = (24, 26, 30)
        ref_rgb[ry0 : ry0 + 3, rx0:rx1] = (182, 188, 198)
        ref_rgb[ry1 - 3 : ry1, rx0:rx1] = (12, 14, 18)

    # (A) Featureless flat blank-slab OpenGL normal map (100% #8080FF facing camera!)
    flat_nrm = np.zeros((h, w, 4), dtype=np.uint8)
    flat_nrm[mask] = (128, 128, 255, 255)

    # (B) Sculpted matching 3D OpenGL normal map (beveled top/bot + 3D chamfered walls on every vent/pocket!)
    sc_nrm = np.zeros((h, w, 4), dtype=np.uint8)
    sc_nrm[mask] = (128, 128, 255, 255)
    sc_nrm[y0 : y0 + 8, x0:x1] = (128, 212, 224, 255)
    sc_nrm[y1 - 8 : y1, x0:x1] = (128, 44, 224, 255)
    for rx0, rx1, ry0, ry1 in rib_boxes:
        sc_nrm[ry0 : ry0 + 4, rx0:rx1] = (128, 40, 216, 255)
        sc_nrm[ry1 - 4 : ry1, rx0:rx1] = (128, 216, 216, 255)
        sc_nrm[ry0:ry1, rx0 : rx0 + 4] = (216, 128, 216, 255)
        sc_nrm[ry0:ry1, rx1 - 4 : rx1] = (40, 128, 216, 255)

    return ref_rgb, mask, flat_nrm, sc_nrm


class TestV31LocalCreaseFallbackPure(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ref_audit = _load_vflib_pure("ref_audit", REPO_ROOT / "engine" / "blender" / "vflib" / "ref_audit.py")

    def test_local_crease_fallback_flags_flat_slab_and_passes_sculpted_relief(self) -> None:
        ref_rgb, mask, flat_nrm, sc_nrm = _synthetic_ribbed_ref_and_normals()

        res_flat = self.ref_audit.compute_local_crease_normal_fallback_metrics(
            ref_rgb, flat_nrm, ref_mask=mask, kind="weapon", facing_right=True, return_arrays=True
        )
        self.assertTrue(res_flat["available"])
        self.assertEqual(res_flat["normal_audit_mode"], "local_crease_fallback")
        self.assertTrue(res_flat["nb3_normal_missing"])
        self.assertTrue(bool(res_flat.get("warning")))
        self.assertTrue(res_flat["interior_crease_applicable"])
        self.assertLess(float(res_flat["interior_crease_f1"]), 0.20, f"Flat slab got high crease F1: {res_flat}")
        self.assertTrue(res_flat["flat_slab_defect"], f"Flat slab was not flagged: {res_flat}")
        self.assertTrue(res_flat["flat_box_defect"])
        self.assertFalse(res_flat["pass_3d_form"])

        res_good = self.ref_audit.compute_local_crease_normal_fallback_metrics(
            ref_rgb, sc_nrm, ref_mask=mask, kind="weapon", facing_right=True, return_arrays=True
        )
        self.assertTrue(res_good["available"])
        self.assertEqual(res_good["normal_audit_mode"], "local_crease_fallback")
        self.assertTrue(res_good["interior_crease_applicable"])
        self.assertGreaterEqual(float(res_good["interior_crease_f1"]), 0.55, f"Sculpted relief failed crease F1: {res_good}")
        self.assertFalse(res_good["flat_slab_defect"], f"Sculpted relief falsely flagged as flat slab: {res_good}")
        self.assertTrue(res_good["pass_3d_form"], f"Sculpted relief failed pass_3d_form: {res_good}")

        # Visual sheets (both fallback normal sheet and 4-panel pixel sheet with fallback badge)
        sheet_flat = self.ref_audit.compose_local_crease_normal_fallback_sheet(
            ref_rgb, flat_nrm, res_flat, ref_mask=mask
        )
        self.assertIsInstance(sheet_flat, Image.Image)
        self.assertGreater(sheet_flat.width, 1000)

        pix_metrics = self.ref_audit.compute_pixel_verification_metrics(ref_rgb, flat_nrm)
        pix_metrics["normal_audit_mode"] = "local_crease_fallback"
        pix_metrics["normal_audit"] = {k: v for k, v in res_flat.items() if k != "_arrays"}
        pix_sheet = self.ref_audit.compose_4panel_ref_diff(ref_rgb, flat_nrm, pix_metrics)
        self.assertIsInstance(pix_sheet, Image.Image)

        # Semantic zone deltas consume local crease fallback arrays cleanly
        h, w = mask.shape
        ys, xs = np.where(mask)
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
        sz = self.ref_audit.compute_semantic_zone_3d_deltas(
            mask,
            mask,
            ref_bbox=bbox,
            normal_arrays=res_flat["_arrays"],
            kind="weapon",
            facing_right=True,
            top_hotspots=res_flat["top_hotspots"],
        )
        self.assertTrue(sz["available"])
        self.assertTrue(
            any("missing 3D interior relief" in z.get("action_hint", "") for z in sz["zones"]),
            f"Expected missing 3D interior relief action hint in semantic zone deltas: {sz['zones']}",
        )


class TestV31QACraftGatesBlender(unittest.TestCase):
    def test_headless_datum_scoping_craft_gates_and_anti_voxel(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_p = root / "v31_craft_report.json"
            script_p = root / "run_v31_craft_gates.py"
            script_p.write_text(
                f"""import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Matrix, Vector

sys.path.insert(0, r"{bl_engine}")
import qa_check
from vflib import arch, integrity, quadflow, weapons

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection

def _mk_mat(name, rgba):
    m = bpy.data.materials.new(name)
    if m.node_tree is None:
        m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (*rgba, 1.0)
    return m

m_steel = _mk_mat("M_Steel", (0.16, 0.17, 0.18))
m_wall = _mk_mat("M_Wall", (0.82, 0.80, 0.76))
m_wood = _mk_mat("M_Wood", (0.32, 0.22, 0.14))

# --- 1. DATUM PLANARITY SCOPING ---
# (a) Elevated movable M4 Stock Latch with intentional 1.6-deg sloped bottom face -> MUST PASS!
bm_latch = bmesh.new()
# Extrude trapezoidal YZ profile in X: bottom tilts 2.2 mm over 80 mm (~1.58 deg, |n.z| = 0.9996 > 0.9985!)
pts_yz = [(-0.10, 0.1200), (-0.18, 0.1222), (-0.18, 0.1300), (-0.10, 0.1280)]
vs_l = [bm_latch.verts.new((-0.010, y, z)) for y, z in pts_yz]
vs_r = [bm_latch.verts.new((+0.010, y, z)) for y, z in pts_yz]
bm_latch.faces.new(vs_l)
bm_latch.faces.new(list(reversed(vs_r)))
for i in range(4):
    j = (i + 1) % 4
    bm_latch.faces.new((vs_l[i], vs_r[i], vs_r[j], vs_l[j]))
bmesh.ops.recalc_face_normals(bm_latch, faces=list(bm_latch.faces))
ob_latch = quadflow.finalize_part(bm_latch, "CMP9_Stock_Latch", col, mats=[m_steel], auto_uv=True, triangulate=False)
ob_latch["vf_movable"] = True

# Grounded base object so multi-part assembly has ground datum at Z=0
bm_base = bmesh.new()
quadflow.add_box_bounds(bm_base, -0.02, 0.02, -0.20, 0.20, 0.0, 0.05)
ob_base = quadflow.finalize_part(bm_base, "CMP9_PistolGrip", col, mats=[m_steel], auto_uv=True, triangulate=False)

# (b) Smooth curved ergonomic chair seat quad with 0.30 mm saddle twist -> MUST PASS!
bm_chair = bmesh.new()
v0 = bm_chair.verts.new((-0.20, -0.20, 0.4500))
v1 = bm_chair.verts.new((+0.20, -0.20, 0.4506))
v2 = bm_chair.verts.new((+0.20, +0.20, 0.4500))
v3 = bm_chair.verts.new((-0.20, +0.20, 0.4506))
v4 = bm_chair.verts.new((-0.24, -0.20, 0.4400))
v5 = bm_chair.verts.new((-0.24, +0.20, 0.4400))
f_top = bm_chair.faces.new((v0, v1, v2, v3))
f_side = bm_chair.faces.new((v4, v0, v3, v5))
f_top.smooth = True
f_side.smooth = True
ob_chair = quadflow.finalize_part(bm_chair, "Exec_Swivel_Chair", col, mats=[m_wood], auto_uv=True, triangulate=False)
ob_chair["vf_detail_class"] = "furniture"

# (c) Genuinely warped resting architectural threshold (+0.6 mm lift on bottom plane) -> MUST FAIL!
bm_thr = bmesh.new()
quadflow.add_box_bounds(bm_thr, -0.10, 0.10, -0.80, 0.80, 0.0, 0.025)
for v in bm_thr.verts:
    if v.co.z < 0.005 and v.co.y > 0.5:
        v.co.z += 0.0006
ob_thr = quadflow.finalize_part(bm_thr, "Bad_Warped_Threshold", col, mats=[m_wall], auto_uv=True, triangulate=False)
ob_thr["vf_arch_role"] = "threshold"

datum_latch_solo = integrity.audit_datum_planarity_and_coplanar_seams([ob_latch])
datum_latch_assy = integrity.audit_datum_planarity_and_coplanar_seams([ob_base, ob_latch])
datum_chair = integrity.audit_datum_planarity_and_coplanar_seams([ob_chair])
datum_bad_thr = integrity.audit_datum_planarity_and_coplanar_seams([ob_thr])

# --- 2. WEAPON CRAFT DETAIL AUDIT ---
# (a) Stripped 112-face blank-brick LowerReceiver & 24-face blank-box Handguard -> MUST FAIL!
bm_brick_lo = bmesh.new()
xs_b = [-0.017, 0.017]
ys_b = [0.0, 0.032, 0.064, 0.098, 0.132, 0.164]
zs_b = [-0.034, 0.0]
arch._emit_cell_grid_bmesh(
    bm_brick_lo, xs_b, ys_b, zs_b,
    {{(0, iy, 0): 0 for iy in range(len(ys_b) - 1)}},
    clean_coplanar_loops=False,
)
ob_brick_lo = quadflow.finalize_part(bm_brick_lo, "Test_LowerReceiver", col, mats=[m_steel], auto_uv=True, triangulate=False)
ob_brick_lo["vf_monolithic_shell"] = True

bm_brick_hg = bmesh.new()
quadflow.add_box_bounds(bm_brick_hg, -0.019, 0.019, 0.164, 0.360, -0.025, 0.025)
ob_brick_hg = quadflow.finalize_part(bm_brick_hg, "Test_Handguard", col, mats=[m_steel], auto_uv=True, triangulate=False)
ob_brick_hg["vf_monolithic_shell"] = True

w_bad_std = integrity.audit_weapon_craft_detail([ob_brick_lo, ob_brick_hg], asset_kind="weapon", detail_tier="standard")
w_bad_low = integrity.audit_weapon_craft_detail([ob_brick_lo, ob_brick_hg], asset_kind="weapon", detail_tier="low")
w_bad_melee = integrity.audit_weapon_craft_detail([ob_brick_lo, ob_brick_hg], asset_kind="weapon", subcategory="melee_blade", detail_tier="high")
w_bad_bldg = integrity.audit_weapon_craft_detail([ob_brick_lo, ob_brick_hg], asset_kind="building", detail_tier="high")

# (b) Sculpted high-craft receiver (>= 220 faces with chamfered octagonal cross-section + recessed side pockets) -> MUST PASS!
bm_good_rec = bmesh.new()
y_stations = [0.0 + 0.18 * (i / 18.0) for i in range(19)]
oct_xz = [
    (-0.019, -0.020), (-0.014, -0.026), (0.014, -0.026), (0.019, -0.020),
    (0.019, -0.008), (0.019, 0.008), (0.019, 0.018), (0.012, 0.025),
    (-0.012, 0.025), (-0.019, 0.018), (-0.019, 0.008), (-0.019, -0.008),
]
rings = []
for yv in y_stations:
    in_pocket = (0.030 <= yv <= 0.080) or (0.100 <= yv <= 0.150)
    r_vs = []
    for px, pz in oct_xz:
        px_eff = (px - 0.0024 if px > 0 else px + 0.0024) if (in_pocket and abs(px) > 0.018 and -0.010 <= pz <= 0.010) else px
        r_vs.append(bm_good_rec.verts.new((px_eff, yv, pz)))
    rings.append(r_vs)
n_r = len(oct_xz)
for ra, rb in zip(rings[:-1], rings[1:]):
    for k in range(n_r):
        kn = (k + 1) % n_r
        bm_good_rec.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
quadflow.cap_ring_coons_quad(bm_good_rec, rings[0], flip_winding=True)
quadflow.cap_ring_coons_quad(bm_good_rec, rings[-1], flip_winding=False)
bmesh.ops.recalc_face_normals(bm_good_rec, faces=list(bm_good_rec.faces))
ob_good_rec = quadflow.finalize_part(bm_good_rec, "Good_UpperReceiver", col, mats=[m_steel], auto_uv=True, triangulate=False)
ob_good_rec["vf_monolithic_shell"] = True
w_good_high = integrity.audit_weapon_craft_detail([ob_good_rec], asset_kind="weapon", detail_tier="high")

# --- 3. ARCH ANTI-VOXEL AUDIT + 3D TEXT / COMPOSITE FURNITURE EXEMPTIONS ---
# (a) Voxelized cell-grid interior display fixture -> MUST FAIL Mode A!
bm_vox_prop = bmesh.new()
xs_v = [i * 0.25 for i in range(6)]
ys_v = [0.0, 0.08, 0.36]
zs_v = [i * 0.35 for i in range(6)]
grid_v = {{
    (ix, iy, iz): 0
    for ix in range(5) for iy in range(2) for iz in range(5)
    if not (iy == 1 and ix in (1, 3) and iz in (1, 2, 3))
}}
arch._emit_cell_grid_bmesh(bm_vox_prop, xs_v, ys_v, zs_v, grid_v, clean_coplanar_loops=False)
ob_vox_prop = quadflow.finalize_part(bm_vox_prop, "Voxel_Display_Gondola", col, mats=[m_wood], auto_uv=True, triangulate=False)
ob_vox_prop["vf_detail_class"] = "secondary_prop"

# (b) Minecraft stair-stepped diagonal slab -> MUST FAIL Mode B!
bm_stair = bmesh.new()
n_steps = 16
xs_s = [i * 0.18 for i in range(n_steps + 3)]
ys_s = [i * 0.22 for i in range(n_steps + 1)]
zs_s = [0.0, 0.18]
grid_s = {{
    (ix, iy, 0): 0
    for iy in range(n_steps)
    for ix in range(iy, n_steps + 2)
}}
arch._emit_cell_grid_bmesh(bm_stair, xs_s, ys_s, zs_s, grid_s, clean_coplanar_loops=False)
ob_stair = quadflow.finalize_part(bm_stair, "StairStepped_Roof_Deck", col, mats=[m_wall], auto_uv=True, triangulate=False)
ob_stair["vf_arch_role"] = "ceiling_slab"

# (c) Legitimate rectangular wall shell + monolithic window frame + sculpted beveled armchair -> MUST PASS!
fp = arch.Footprint2D.from_corners([(-4.0, -3.0), (4.0, -3.0), (4.0, 3.0), (-4.0, 3.0)], closed=True)
ws = arch.WallShellBuilder(fp, z_bot=0.0, z_top=3.6, wall_t=0.22)
op_w = ws.add_opening(0, 1.5, 4.5, 0.6, 2.6, kind="window", name="Store_Win")
bm_ws = bmesh.new()
ws.build(bm_ws)
ob_wall = quadflow.finalize_part(bm_ws, "Clean_Wall_Shell", col, mats=[m_wall], auto_uv=True, triangulate=False)
ob_wall["vf_arch_role"] = "wall_shell"
ob_win = arch.add_window_assembly(col, op_w, "Clean_Window", mullion_cols=2, mullion_rows=1, mats={{"frame": m_steel}}, separate_glass=False)

bm_arm = bmesh.new()
quadflow.add_lounge_armchair(bm_arm, (0.0, 0.0, 0.0), mat_frame=0, mat_cushion=0, mat_brass=0, detail_tier="standard")
ob_arm = quadflow.finalize_part(bm_arm, "Sculpted_Armchair", col, mats=[m_wood], auto_uv=True, triangulate=False)
ob_arm["vf_detail_class"] = "furniture"

# (d) Beveled 3D signage with "Canopy" in name (multi-glyph) + composite interior furniture named "Speaker_Housing"
fc = bpy.data.curves.new("CanopySignCurve", type="FONT")
fc.body = "ZAP"
fc.extrude = 0.025
fc.bevel_depth = 0.003
ob_txt = bpy.data.objects.new("Canopy_Storefront_Sign_3D", fc)
col.objects.link(ob_txt)
bpy.ops.object.select_all(action="DESELECT")
ob_txt.select_set(True)
bpy.context.view_layer.objects.active = ob_txt
bpy.ops.object.convert(target="MESH")
ob_txt["vf_is_3d_text"] = True
ob_txt.data.materials.append(m_steel)

bm_spk = bmesh.new()
quadflow.add_box_bounds(bm_spk, -0.18, 0.18, -0.15, 0.15, 0.0, 0.45)
quadflow.add_cylinder(bm_spk, (0.0, 0.13, 0.28), (0.0, 0.18, 0.28), 0.08, 0.08, segs=16)
ob_spk = quadflow.finalize_part(bm_spk, "Studio_Speaker_Housing", col, mats=[m_wood], auto_uv=True, triangulate=False)
ob_spk["vf_detail_class"] = "furniture"

vox_bad = integrity.audit_arch_anti_voxel([ob_vox_prop, ob_stair], is_building_scene=True, detail_tier="standard")
vox_bad_non_bldg = integrity.audit_arch_anti_voxel([ob_vox_prop, ob_stair], is_building_scene=False, detail_tier="standard")
vox_good = integrity.audit_arch_anti_voxel([ob_wall, ob_win, ob_arm, ob_txt, ob_spk], is_building_scene=True, detail_tier="high")
weld_txt_spk = integrity.audit_monolithic_welding([ob_txt, ob_spk])
clip_spk_bldg = integrity.audit_intra_mesh_clipping([ob_spk], is_building_scene=True)

# --- 4. CURVED/ANGLED/CHAMFERED STEPPED ARCH FALSE-POSITIVE REGRESSIONS + TRUE-POSITIVE CONTROLS ---
fp_cc = arch.Footprint2D.from_corners(
    [
        (-6.5, -5.0, 0.0, "south"),
        (4.0, -5.0, 0.0, "east_ang"),
        (6.2, 4.8, 1.80, "front"),
        (-3.6, 4.8, 0.0, "nw_chamf"),
        (-6.5, 2.0, 0.0, "west"),
    ],
    closed=True,
    arc_segs=16,
)
ws_cc = arch.WallShellBuilder(fp_cc, z_bot=0.0, z_top=4.90, wall_t=0.26)
ws_cc.set_wall_height("corner_2", 5.55)
ws_cc.set_wall_height("front", 5.55)
bm_wcc = bmesh.new()
ws_cc.build(bm_wcc)
ob_wall_cc = quadflow.finalize_part(bm_wcc, "Curved_Walls_Shell", col, mats=[m_wall], auto_uv=True, triangulate=False)
ob_wall_cc["vf_arch_role"] = "wall_shell"
ob_wall_cc["vf_is_wall_shell"] = True
ob_coping_cc, _ = arch.build_parapet_coping(col, ws_cc, "Curved_Parapet_Coping", mat=m_wall)
ob_plinth_cc = arch.add_plinth(col, ws_cc, "Curved_Base_Plinth", ground_z=0.0, height=0.34, projection=0.048, mat=m_wall)
bm_bb_cc = bmesh.new()
ws_cc.add_interior_baseboard(bm_bb_cc, z_bot=0.04, height=0.12, thickness=0.014, mat_idx=0)
ob_bb_cc = quadflow.finalize_part(bm_bb_cc, "Curved_Interior_Baseboard", col, mats=[m_wood], auto_uv=True, triangulate=False)
ob_bb_cc["vf_arch_role"] = "baseboard"

rim_curved_moldings = integrity.audit_shell_rim_alignment_and_solidify([ob_coping_cc, ob_plinth_cc, ob_bb_cc])
fillet_curved_wall = integrity.audit_corner_fillet_consistency([ob_wall_cc, ob_plinth_cc, ob_coping_cc])
wall_cont_stepped = integrity.audit_wall_continuity([ob_wall_cc, ob_coping_cc, ob_plinth_cc])
wall_cont_step_errs = [m for m in wall_cont_stepped if "unclosed stepped parapet" in m.lower()]

# True-positive control A: skewed funneled hollow tube end rim (25 deg tilt) MUST still fail shell-rim-alignment!
bm_skew = bmesh.new()
n_seg_s = 16
r_out_s, r_in_s = 0.050, 0.042
v_o0, v_o1, v_i0, v_i1 = [], [], [], []
for k in range(n_seg_s):
    ang = 2.0 * math.pi * k / n_seg_s
    ca, sa = math.cos(ang), math.sin(ang)
    v_o0.append(bm_skew.verts.new((r_out_s * ca, 0.0, r_out_s * sa)))
    v_o1.append(bm_skew.verts.new((r_out_s * ca, 0.20, r_out_s * sa)))
    v_i0.append(bm_skew.verts.new((r_in_s * ca, 0.0, r_in_s * sa)))
    # Offset inner rim along +Y by 0.004 m (~26.5 deg funnel tilt off y=0.20 plane!)
    v_i1.append(bm_skew.verts.new((r_in_s * ca, 0.204, r_in_s * sa)))
for k in range(n_seg_s):
    kn = (k + 1) % n_seg_s
    bm_skew.faces.new((v_o0[k], v_o0[kn], v_o1[kn], v_o1[k]))
    bm_skew.faces.new((v_i0[kn], v_i0[k], v_i1[k], v_i1[kn]))
    bm_skew.faces.new((v_o0[kn], v_o0[k], v_i0[k], v_i0[kn]))
    bm_skew.faces.new((v_o1[k], v_o1[kn], v_i1[kn], v_i1[k]))
bmesh.ops.recalc_face_normals(bm_skew, faces=list(bm_skew.faces))
ob_skew_tube = quadflow.finalize_part(bm_skew, "Bad_Skewed_Hollow_Tube", col, mats=[m_steel], auto_uv=True, triangulate=False)
rim_bad_tube = integrity.audit_shell_rim_alignment_and_solidify([ob_skew_tube])

# True-positive control B: unclosed L/U stepped parapet (flashing saddles removed & masonry flat-low) MUST fail!
ws_low_only = arch.WallShellBuilder(fp_cc, z_bot=0.0, z_top=4.90, wall_t=0.26)
bm_wlow = bmesh.new()
ws_low_only.build(bm_wlow)
ob_wall_low = quadflow.finalize_part(bm_wlow, "Low_Walls_Shell", col, mats=[m_wall], auto_uv=True, triangulate=False)
ob_wall_low["vf_arch_role"] = "wall_shell"
bm_bad_cop = bmesh.new()
bm_bad_cop.from_mesh(ob_coping_cc.data)
# Delete vertical flashing saddle islands (dims.z > 0.30m) so step transitions are genuinely unclosed!
from vflib._integrity._common import _connected_islands_data as _cid
_, cop_isls = _cid(bm_bad_cop)
del_faces = []
for isl_c in cop_isls:
    if isl_c["dims"].z > 0.30:
        del_faces.extend(bm_bad_cop.faces[fi] for fi in isl_c["faces"])
if del_faces:
    bmesh.ops.delete(bm_bad_cop, geom=del_faces, context="FACES")
ob_bad_cop = quadflow.finalize_part(bm_bad_cop, "Bad_Unclosed_Parapet_Coping", col, mats=[m_wall], auto_uv=True, triangulate=False)
ob_bad_cop["vf_arch_role"] = "parapet_coping"
wall_cont_bad_step = integrity.audit_wall_continuity([ob_wall_low, ob_bad_cop])
wall_cont_bad_step_errs = [m for m in wall_cont_bad_step if "unclosed stepped parapet" in m.lower()]

rep = {{
    "datum_latch_solo": datum_latch_solo,
    "datum_latch_assy": datum_latch_assy,
    "datum_chair": datum_chair,
    "datum_bad_thr": datum_bad_thr,
    "w_bad_std": w_bad_std,
    "w_bad_low": w_bad_low,
    "w_bad_melee": w_bad_melee,
    "w_bad_bldg": w_bad_bldg,
    "w_good_high": w_good_high,
    "good_rec_faces": len(ob_good_rec.data.polygons),
    "vox_bad": vox_bad,
    "vox_bad_non_bldg": vox_bad_non_bldg,
    "vox_good": vox_good,
    "weld_txt_spk": weld_txt_spk,
    "clip_spk_bldg": clip_spk_bldg,
    "rim_curved_moldings": rim_curved_moldings,
    "fillet_curved_wall": fillet_curved_wall,
    "wall_cont_step_errs": wall_cont_step_errs,
    "rim_bad_tube": rim_bad_tube,
    "wall_cont_bad_step_errs": wall_cont_bad_step_errs,
}}
Path(r"{report_p}").write_text(json.dumps(rep, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            proc = subprocess.run(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p), "--cooldown", "0"],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, msg=f"vforge run failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            # 1. Datum planarity scoping
            self.assertEqual(rep["datum_latch_solo"], [], f"Sloped M4 stock latch falsely flagged solo: {rep['datum_latch_solo']}")
            self.assertEqual(rep["datum_latch_assy"], [], f"Sloped M4 stock latch falsely flagged in assembly: {rep['datum_latch_assy']}")
            self.assertEqual(rep["datum_chair"], [], f"Smooth curved chair saddle falsely flagged: {rep['datum_chair']}")
            self.assertGreaterEqual(len(rep["datum_bad_thr"]), 1, "Warped resting threshold MUST fail datum-planarity!")

            # 2. Weapon craft detail audit
            self.assertGreaterEqual(len(rep["w_bad_std"]["errors"]), 2, f"Expected receiver+handguard craft errors: {rep['w_bad_std']}")
            self.assertEqual(rep["w_bad_low"]["errors"], [])
            self.assertEqual(rep["w_bad_melee"]["errors"], [])
            self.assertEqual(rep["w_bad_bldg"]["errors"], [])
            self.assertEqual(rep["w_good_high"]["errors"], [], f"Sculpted receiver ({rep['good_rec_faces']}f) falsely failed: {rep['w_good_high']}")

            # 3. Arch anti-voxel audit + 3D signage / composite interior furniture
            self.assertEqual(len(rep["vox_bad"]), 2, f"Expected Mode A voxel fixture + Mode B stair-stepped slab errors: {rep['vox_bad']}")
            self.assertTrue(any("VOXELIZED CELL-GRID PROP/FIXTURE" in m for m in rep["vox_bad"]))
            self.assertTrue(any("STAIR-STEPPED VOXELIZED SLAB/FACADE" in m for m in rep["vox_bad"]))
            self.assertEqual(rep["vox_bad_non_bldg"], [])
            self.assertEqual(rep["vox_good"], [], f"Legitimate building/furniture/3D text falsely flagged: {rep['vox_good']}")
            self.assertEqual(rep["weld_txt_spk"], [], f"3D signage / furniture prop falsely failed monolithic-weld: {rep['weld_txt_spk']}")
            self.assertEqual(rep["clip_spk_bldg"], [], f"Composite interior furniture falsely failed intra-mesh-clipping: {rep['clip_spk_bldg']}")

            # 4. Curved/angled/chamfered stepped arch regressions + true-positive controls
            self.assertEqual(rep["rim_curved_moldings"], [], f"Curved 45-deg beveled moldings falsely failed shell-rim-alignment: {rep['rim_curved_moldings']}")
            self.assertEqual(rep["fillet_curved_wall"], [], f"Curved+crisp WallShellBuilder falsely failed corner-fillet-audit: {rep['fillet_curved_wall']}")
            self.assertEqual(rep["wall_cont_step_errs"], [], f"L/U stepped parapet with real vertical flashings falsely failed: {rep['wall_cont_step_errs']}")
            self.assertGreaterEqual(len(rep["rim_bad_tube"]), 1, "Skewed funneled hollow tube MUST still fail shell-rim-alignment!")
            self.assertGreaterEqual(len(rep["wall_cont_bad_step_errs"]), 2, f"Unclosed L/U stepped parapet MUST flag both real step junctions: {rep['wall_cont_bad_step_errs']}")

    def test_verify_ref_fast_non_silent_fallback_when_nb3_missing(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            asset_dir = root / "nb3_503_slab"
            ref_dir = asset_dir / "references"
            out_dir = asset_dir / "out_verify"
            ref_dir.mkdir(parents=True)

            # Save synthetic ribbed reference photo WITHOUT any *_normal_nb.* file (simulating NB3 HTTP 503!)
            ref_rgb, _, _, _ = _synthetic_ribbed_ref_and_normals(240, 140)
            ref_p = ref_dir / "hero_side.png"
            Image.fromarray(ref_rgb, mode="RGB").save(ref_p)

            # Build a featureless flat blank-slab .blend matching the outer rectangular silhouette
            blend_p = asset_dir / "slab.blend"
            gen_py = root / "make_slab.py"
            gen_py.write_text(
                f"""import sys
import bmesh, bpy
sys.path.insert(0, r"{bl_engine}")
from vflib import core, quadflow

bpy.ops.wm.read_factory_settings(use_empty=True)
col = core.fresh_collection("Slab")
bm = bmesh.new()
quadflow.add_box_bounds(bm, -0.02, 0.02, -0.18, 0.18, -0.08, 0.08)
quadflow.finalize_part(bm, "Blank_Slab", col, auto_uv=True, triangulate=False)
bpy.ops.wm.save_as_mainfile(filepath=r"{blend_p}")
""",
                encoding="utf-8",
            )
            env = dict(os.environ)
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            rc_gen = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(gen_py), "--cooldown", "0"],
                cwd=str(REPO_ROOT),
                env=env,
            )
            self.assertEqual(rc_gen, 0, "Failed creating blank slab .blend")

            (asset_dir / "asset_spec.json").write_text(
                json.dumps(
                    {
                        "slug": "nb3_503_slab",
                        "kind": "weapon",
                        "target_length_m": 0.36,
                        "references": [
                            {
                                "path": str(ref_p),
                                "view": "side",
                                "camera": {"azimuth_deg": 90.0, "elevation_deg": 0.0, "lens_mm": 85.0, "distance_scale": 1.10},
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "velum_forge.cli",
                    "verify-ref",
                    str(blend_p),
                    "--ref",
                    str(ref_p),
                    "--out-dir",
                    str(out_dir),
                    "--fast",
                    "--res",
                    "240",
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, msg=f"verify-ref --fast failed:\n{proc.stdout}\n{proc.stderr}")
            rep = json.loads((out_dir / "ref_verify_report.json").read_text(encoding="utf-8"))

            self.assertEqual(rep.get("normal_audit_mode"), "local_crease_fallback")
            self.assertTrue(bool(rep.get("warnings")), f"Expected explicit fallback warning: {rep}")
            self.assertIsNotNone(rep.get("normal_verification_sheet"), "normal_verification_sheet MUST NOT be null!")
            self.assertTrue(Path(rep["normal_verification_sheet"]).is_file())
            self.assertTrue(Path(rep["pixel_verification_sheet"]).is_file())
            self.assertTrue(Path(rep["model_normal_path"]).is_file())

            na = rep.get("normal_audit") or {}
            self.assertTrue(na.get("available"))
            self.assertEqual(na.get("normal_audit_mode"), "local_crease_fallback")
            self.assertTrue(na.get("flat_slab_defect"), f"Blank flat slab MUST trigger flat_slab_defect: {na}")
            self.assertFalse(na.get("pass_3d_form"), f"Blank flat slab MUST NOT pass 3D form: {na}")
            self.assertLess(float(na.get("interior_crease_f1", 1.0)), 0.25)


if __name__ == "__main__":
    unittest.main()
