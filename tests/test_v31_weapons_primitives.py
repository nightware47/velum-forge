"""Velum Forge v3.1 Weapons Engine Primitive Fixes & Promoted High-Detail Builders Tests.

Verifies:
1. Pure-Python importability (no `bpy` required) and exact backwards-compatible signatures/defaults
   for all fixed and newly promoted primitives in `engine/blender/vflib/weapons.py`.
2. ALL 6 v3.0 weapons.py bug fixes + ALL promoted/upgraded high-detail primitives pass ALL 14
   `vflib.integrity` hard-surface, manifold, detail-consistency & `weapon-craft-detail-audit` gates
   with `0` errors and `0` warnings (`0E/0W`):
   - `add_perforated_octagonal_handguard`: `keymod`, `mlok`, `front_chin_cutback=0.0135`,
     `slot_countersink=0.0008`, `lower_vents=True` (`slanted_vent`), `bottom_slots=True`, and exact
     `upper_crown_xz` mating continuity (`audit_mating_profile_continuity == []`, `0.0000 mm` seam!).
   - `add_quad_sculpted_milled_shell_y`: `seal_front_bulkhead=True` + `recessed_front_cap_m=0.0014`
     (both bored `front_bore_r=0.0095` and solid `front_bore_r=0.0`), `left_pockets=[chevron_band, blind]`,
     and right stepped-bezel ejection port.
   - `add_quad_beveled_strut_yz`: thin end-caps at `half_thick=0.0026` and `0.0022`.
   - `finalize_quad_weapon_part(..., pivot_world=..., center_verts_to_pivot=True|False)` +
     `center_bmesh_to_pivot` + `finalize_pivoted_weapon_control` (zero double-offset + 100% back-compat!).
   - `add_quad_monolithic_lower_chassis` (default SMG & custom AR-15 proportions, 1 island!).
   - `add_quad_ribbed_stock_body` (top slots, side slots, gusset vents, QD sockets, latch lever, A-frame strut, 1 island!).
   - `add_quad_castle_nut_collar` (buffer tube + ramped index rib + end-plate, AND standalone + clamp bolts!).
   - `add_quad_ergonomic_grip(..., finger_grooves=4, groove_depth=0.0008)` (`organic`, 100% pure quads!).
   - `add_quad_milled_pad_yz`, `add_quad_recessed_chevron_grooves_yz`, and `add_quad_safety_selector`.
3. A complete, grounded, UV-unwrapped 9-part assembled firearm built from the v3.1 primitives passes
   full CLI `vforge qa --profile game --detail-tier high --fast` with `0E/0W`.
4. Reference asset `assets/cmp9_smg/cmp9_smg.blend` continues to pass `vforge qa --fast` with `0E/0W`.
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _vforge_cmd() -> list[str]:
    win_exe = REPO_ROOT / ".venv" / "Scripts" / "vforge.exe"
    if win_exe.exists():
        return [str(win_exe)]
    nix_exe = REPO_ROOT / ".venv" / "bin" / "vforge"
    if nix_exe.exists():
        return [str(nix_exe)]
    return [sys.executable, "-m", "velum_forge.cli"]


def _load_weapons_pure():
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
        file_path = REPO_ROOT / "engine" / "blender" / "vflib" / "weapons.py"
        spec = importlib.util.spec_from_file_location("_vf_v31_weapons_pure", str(file_path))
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


class TestV31WeaponsPurePythonContracts(unittest.TestCase):
    """Pure-Python import & backwards-compatible API signature contracts (no Blender needed)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.wp = _load_weapons_pure()

    def test_handguard_signature_and_defaults(self) -> None:
        sig = inspect.signature(self.wp.add_perforated_octagonal_handguard)
        expected_defaults = {
            "lower_vents": False,
            "lower_slot_count": None,
            "lower_slot_style": "rect_rounded",
            "lower_slot_len": None,
            "lower_slot_h": 0.0064,
            "lower_slot_countersink": None,
            "bottom_slots": False,
            "upper_crown_xz": None,
            "chin_fold_z": None,
        }
        for name, val in expected_defaults.items():
            self.assertIn(name, sig.parameters, f"Missing kwarg {name} on add_perforated_octagonal_handguard")
            self.assertEqual(sig.parameters[name].default, val, f"Unexpected default for {name}")

    def test_pivot_helpers_and_backwards_compat_default(self) -> None:
        sig_fin = inspect.signature(self.wp.finalize_quad_weapon_part)
        self.assertIn("pivot_world", sig_fin.parameters)
        self.assertIn("center_verts_to_pivot", sig_fin.parameters)
        # Critical back-compat invariant: default MUST remain False!
        self.assertIs(sig_fin.parameters["center_verts_to_pivot"].default, False)
        self.assertTrue(callable(getattr(self.wp, "center_bmesh_to_pivot", None)))
        fn_piv_ctrl = getattr(self.wp, "finalize_pivoted_weapon_control", None)
        self.assertTrue(callable(fn_piv_ctrl))
        sig_ctrl = inspect.signature(fn_piv_ctrl)
        self.assertIn("movable", sig_ctrl.parameters)
        self.assertIs(sig_ctrl.parameters["movable"].default, True)

    def test_weapons_module_uses_pure_lf_line_endings(self) -> None:
        raw = (REPO_ROOT / "engine" / "blender" / "vflib" / "weapons.py").read_bytes()
        self.assertNotIn(b"\r", raw, "engine/blender/vflib/weapons.py must use pure LF line endings (cr=0)")

    def test_promoted_and_upgraded_primitive_signatures(self) -> None:
        sig_strut = inspect.signature(self.wp.add_quad_beveled_strut_yz)
        for p in ("bm", "path_yz", "half_x", "half_thick", "chamfer_x", "chamfer_t", "corner_segs", "closed"):
            self.assertIn(p, sig_strut.parameters)

        sig_grip = inspect.signature(self.wp.add_quad_ergonomic_grip)
        self.assertEqual(sig_grip.parameters["finger_grooves"].default, 0)
        self.assertAlmostEqual(sig_grip.parameters["groove_depth"].default, 0.0008)
        self.assertEqual(sig_grip.parameters["groove_strap"].default, "both")

        for fn_name, req_params in (
            (
                "add_quad_monolithic_lower_chassis",
                (
                    "y_bounds",
                    "z_top",
                    "w_half",
                    "body_height",
                    "magwell_drop",
                    "magwell_cant_deg",
                    "magwell_flare",
                    "include_trigger_guard",
                    "include_side_pockets",
                    "include_takedown_bosses",
                ),
            ),
            (
                "add_quad_ribbed_stock_body",
                (
                    "y_rear",
                    "y_front",
                    "z_center",
                    "heel_drop",
                    "arch_segs",
                    "n_mid_webs",
                    "include_top_slots",
                    "include_side_slots",
                    "include_gusset_vents",
                    "include_a_frame_strut",
                    "include_latch_lever",
                    "include_qd_socket",
                ),
            ),
            (
                "add_quad_castle_nut_collar",
                (
                    "y_front",
                    "z_center",
                    "tube_radius",
                    "collar_radius",
                    "n_notches",
                    "notch_depth",
                    "segs",
                    "include_buffer_tube",
                    "include_index_rib",
                    "include_end_plate",
                    "include_clamp_bolts",
                ),
            ),
        ):
            fn = getattr(self.wp, fn_name, None)
            self.assertTrue(callable(fn), f"Missing promoted primitive {fn_name}")
            sig = inspect.signature(fn)
            for p in req_params:
                self.assertIn(p, sig.parameters, f"Missing parameter {p} on {fn_name}")


_BUILDER_SCRIPT = r'''
import json
import math
import os
import sys

import bmesh
import bpy

REPO = os.environ["VF_TEST_REPO"]
OUT_BLEND = os.environ["VF_TEST_OUT_BLEND"]
OUT_META = os.environ["VF_TEST_OUT_META"]

engine_dir = os.path.join(REPO, "engine", "blender")
if engine_dir not in sys.path:
    sys.path.insert(0, engine_dir)

from vflib import core, integrity, weapons as wp

core.reset_scene_with_project_layout()
col = bpy.context.scene.collection

mat_metal = bpy.data.materials.new("Mat_WeaponMetal")
if not mat_metal.use_nodes:
    mat_metal.use_nodes = True
mat_poly = bpy.data.materials.new("Mat_WeaponPolymer")
if not mat_poly.use_nodes:
    mat_poly.use_nodes = True


def _unwrap_clean(target_ob, uv_angle_deg: float = 42.0, margin: float = 0.015) -> None:
    for o_s in bpy.context.view_layer.objects:
        o_s.select_set(False)
    target_ob.select_set(True)
    bpy.context.view_layer.objects.active = target_ob
    if not target_ob.data.uv_layers:
        target_ob.data.uv_layers.new(name="UVMap")
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(
        angle_limit=math.radians(uv_angle_deg),
        island_margin=margin,
        area_weight=0.0,
        scale_to_bounds=True,
    )
    bpy.ops.uv.pack_islands(margin=margin, rotate=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    target_ob.select_set(False)
    uv_a = target_ob.data.uv_layers.active
    if uv_a is not None:
        for uvd in uv_a.data:
            uvd.uv.x = min(0.998, max(0.002, float(uvd.uv.x)))
            uvd.uv.y = min(0.998, max(0.002, float(uvd.uv.y)))


def _audit_single_object(ob, *, monolithic_shell: bool = True):
    if monolithic_shell:
        ob["vf_monolithic_shell"] = True
    audits = (
        "audit_frame_integrity",
        "audit_intra_mesh_clipping",
        "audit_elongated_wrapped_faces",
        "audit_flat_starburst_fans",
        "audit_redundant_coplanar_loops",
        "audit_corner_fillet_consistency",
        "audit_shell_rim_alignment_and_solidify",
        "audit_boss_host_containment",
        "audit_mesh_topology_hygiene",
        "audit_datum_planarity_and_coplanar_seams",
        "audit_cad_sharp_creases",
        "audit_cylinder_twist_and_circularity",
        "audit_monolithic_welding",
        "audit_detail_consistency",
    )
    errs = []
    warns = []
    objs = [ob]
    for aname in audits:
        fn = getattr(integrity, aname)
        res = fn(objs, detail_tier="high") if aname == "audit_detail_consistency" else fn(objs)
        if isinstance(res, dict):
            errs.extend(f"[{aname}] {e}" for e in res.get("errors", []))
            warns.extend(f"[{aname}] {w}" for w in res.get("warnings", []))
        elif isinstance(res, list):
            errs.extend(f"[{aname}] {e}" for e in res)
    wc = integrity.audit_weapon_craft_detail(objs, asset_kind="weapon", detail_tier="high")
    errs.extend(f"[weapon-craft-detail-audit] {e}" for e in wc.get("errors", []))
    warns.extend(f"[weapon-craft-detail-audit] {w}" for w in wc.get("warnings", []))
    return errs, warns


def _mesh_stats(ob):
    bm_i = bmesh.new()
    bm_i.from_mesh(ob.data)
    vis = set()
    n_isl = 0
    for f0 in bm_i.faces:
        if f0.index in vis:
            continue
        n_isl += 1
        st = [f0]
        vis.add(f0.index)
        while st:
            cf = st.pop()
            for e in cf.edges:
                for nf in e.link_faces:
                    if nf.index not in vis:
                        vis.add(nf.index)
                        st.append(nf)
    st_d = {
        "islands": n_isl,
        "quads": sum(1 for f in bm_i.faces if len(f.verts) == 4),
        "tris": sum(1 for f in bm_i.faces if len(f.verts) == 3),
        "ngons": sum(1 for f in bm_i.faces if len(f.verts) > 4),
        "non_manifold": sum(1 for e in bm_i.edges if not e.is_manifold),
        "boundary": sum(1 for e in bm_i.edges if e.is_boundary),
        "has_pivot": bool(ob.get("vf_has_mechanical_pivot")),
    }
    bm_i.free()
    return st_d


upper_crown = [(0.0095, 0.0235), (0.0125, 0.0235), (0.0205, 0.0155)]
lower_skirt = [(0.0205, -0.0145), (0.0170, -0.0185), (0.0145, -0.0185)]

# --- PART A: Build & per-object-audit ALL extra standalone primitive variants ---
variant_objs = []

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.145, z_center=0.0, w_half=0.0205, h_half=0.0235,
    chamfer=0.0085, wall_t=0.0032, n_slots=4, slot_len=0.024, slot_style="keymod",
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_KeyMod", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.145, z_center=0.0, w_half=0.0205, h_half=0.0235,
    chamfer=0.0085, wall_t=0.0032, n_slots=4, slot_len=0.024,
    front_chin_cutback=0.0135, slot_style="mlok",
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_MLOK_Cutback", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_sculpted_milled_shell_y(
    bm, (0.0, 0.195), upper_crown_xz=upper_crown, side_z_bounds=(-0.0145, 0.0155),
    lower_skirt_xz=lower_skirt, x_inner=0.0145,
    seal_front_bulkhead=True, seal_rear_bulkhead=True,
    recessed_front_cap_m=0.0014, front_bore_r=0.0,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "UpperReceiver_SolidBulkhead", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_monolithic_lower_chassis(
    bm, y_bounds=(0.0, 0.215), z_top=-0.020, w_half=0.0180, body_height=0.0320,
    magwell_drop=0.0350, magwell_cant_deg=3.5, magwell_flare=0.0012,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "LowerReceiver_AR15", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_castle_nut_collar(
    bm, y_front=-0.030, z_center=0.0065,
    include_buffer_tube=False, include_end_plate=False, include_clamp_bolts=True,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "CastleNut_ClampBolts", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_beveled_strut_yz(bm, [(0.0, 0.0), (0.045, 0.0), (0.090, -0.035)], half_x=0.012, half_thick=0.0026, chamfer_x=0.0016, chamfer_t=0.0010, corner_segs=2)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "StockStrut_Thin0026", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_beveled_strut_yz(bm, [(0.0, 0.0), (0.060, -0.045)], half_x=0.012, half_thick=0.0022, chamfer_x=0.0016, chamfer_t=0.0009, corner_segs=2)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "StockStrut_Thin0022", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_recessed_chevron_grooves_yz(bm, y_centers=[0.025, 0.032, 0.039, 0.046], z_bot=-0.009, z_kink=0.0, z_top=0.009, x_out=0.020, x_in=0.015)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Receiver_ChevronPanel", col, mat_metal, material_class="cnc_billet"))

# --- Generalization / Fuzz Regression Variants (v3.1 Verifier 1a/1b/1c, 2a/2b, 3 + wide/compact extremes) ---
bm = bmesh.new()
wp.add_perforated_octagonal_handguard(bm, y0=0.0, y1=0.160, z_center=0.0, front_chin_cutback=0.0135, slot_style="keymod")
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_1a_KeyMod160_Cutback", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(bm, y0=0.0, y1=0.160, z_center=0.0, slot_style="mlok", lower_vents=True)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_1a_MLOK160_LowerVents", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.150, z_center=0.0, front_chin_cutback=0.0135, slot_style="keymod",
    lower_vents=True, lower_slot_count=4,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_1b_150_LV4_Cutback", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.160, z_center=0.0, front_chin_cutback=0.0135, slot_style="keymod",
    lower_vents=True, lower_slot_count=3, lower_slot_style="slanted_vent",
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_1b_160_LV3_Slant", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.160, z_center=0.0, front_chin_cutback=0.0135, slot_style="keymod",
    lower_vents=True, lower_slot_count=4, lower_slot_style="slanted_vent",
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_1b_160_LV4_Slant", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.195, z_center=0.0, slot_style="keymod",
    lower_vents=True, lower_slot_count=3, lower_slot_style="keymod",
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_1c_LV_KeyMod195", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm, y0=0.0, y1=0.220, z_center=0.0, n_slots=4, slot_len=0.024, slot_countersink=0.0008,
    front_chin_cutback=0.016, slot_style="mlok", lower_vents=True, lower_slot_count=4, lower_slot_style="keymod",
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "Handguard_220_MLOK_LV4_KM_CS", col, mat_metal, material_class="cnc_billet"))

crown_gen = [(0.0085, 0.0245), (0.0155, 0.0215), (0.0205, 0.0145)]
skirt_gen = [(0.0205, -0.0145), (0.0170, -0.0185)]
bm = bmesh.new()
wp.add_quad_sculpted_milled_shell_y(
    bm, (0.0, 0.220), upper_crown_xz=crown_gen, side_z_bounds=(-0.0145, 0.0145),
    lower_skirt_xz=skirt_gen, x_inner=0.0165,
    left_pockets=[
        {"kind": "chevron_band", "y_centers": [0.022, 0.030, 0.038, 0.046], "z_bot": -0.009, "z_kink": 0.001, "z_top": 0.010, "depth": 0.0015},
        {"kind": "rect_rounded", "u0": 0.080, "u1": 0.165, "v0": -0.008, "v1": 0.009, "depth": 0.0014},
    ],
    right_pockets=[
        {"kind": "rect_rounded", "u0": 0.075, "u1": 0.145, "v0": -0.006, "v1": 0.008, "through": True, "bezel_step": (0.0018, 0.0012)},
    ],
    seal_front_bulkhead=True, recessed_front_cap_m=0.0014, front_bore_r=0.0095,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "UpperReceiver_2a_220_Bored", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_sculpted_milled_shell_y(
    bm, (0.0, 0.165), upper_crown_xz=crown_gen, side_z_bounds=(-0.0145, 0.0145),
    lower_skirt_xz=skirt_gen, x_inner=0.0165,
    left_pockets=[
        {"kind": "chevron_band", "y_centers": [0.022, 0.029, 0.036], "z_bot": -0.008, "z_kink": 0.0, "z_top": 0.008, "depth": 0.0015},
    ],
    seal_front_bulkhead=True, recessed_front_cap_m=0.0020, front_bore_r=0.0,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "UpperReceiver_2b_165_Solid", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_sculpted_milled_shell_y(
    bm, (0.0, 0.165),
    upper_crown_xz=upper_crown,
    side_z_bounds=(-0.0145, 0.0155),
    lower_skirt_xz=lower_skirt,
    x_inner=0.0145,
    left_pockets=[{"kind": "chevron_band", "y_centers": [0.022, 0.029, 0.036], "z_bot": -0.008, "z_kink": 0.0, "z_top": 0.008}],
    seal_front_bulkhead=True, seal_rear_bulkhead=True, recessed_front_cap_m=0.0020, front_bore_r=0.0,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "UpperReceiver_Short165_Solid", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_sculpted_milled_shell_y(
    bm, (0.0, 0.185), upper_crown_xz=crown_gen, side_z_bounds=(-0.0145, 0.0145),
    lower_skirt_xz=skirt_gen, x_inner=0.0165,
    right_pockets=[
        {"kind": "rect_rounded", "u0": 0.065, "u1": 0.130, "v0": -0.006, "v1": 0.008, "through": True},
    ],
    seal_front_bulkhead=True, seal_rear_bulkhead=False, recessed_front_cap_m=0.0014, front_bore_r=0.0095,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "UpperReceiver_OpenRear_NoBezel", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_monolithic_lower_chassis(
    bm, y_bounds=(0.0, 0.240), w_half=0.020, body_height=0.036, magwell_drop=0.042, magwell_cant_deg=2.0,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "LowerReceiver_3_Cant2_240", col, mat_metal, material_class="cnc_billet"))

bm = bmesh.new()
wp.add_quad_monolithic_lower_chassis(
    bm, y_bounds=(0.0, 0.175), w_half=0.0155, body_height=0.027, magwell_drop=0.028, magwell_cant_deg=5.0,
)
variant_objs.append(wp.finalize_quad_weapon_part(bm, "LowerReceiver_CompactSMG_175", col, mat_metal, material_class="cnc_billet"))

stats = {}
variant_audit_errors = {}
variant_audit_warnings = {}
bpy.context.view_layer.update()
for ob in variant_objs:
    stats[ob.name] = _mesh_stats(ob)
    errs, warns = _audit_single_object(ob, monolithic_shell=(ob.name != "CastleNut_ClampBolts"))
    if errs:
        variant_audit_errors[ob.name] = errs
    if warns:
        variant_audit_warnings[ob.name] = warns
    bpy.data.objects.remove(ob, do_unlink=True)

# --- PART B: Build a cohesive, grounded, UV-unwrapped 9-part assembled rifle for full `vforge qa --fast`! ---
left_pockets = [
    {
        "kind": "chevron_band",
        "y_centers": [0.025, 0.032, 0.039, 0.046],
        "z_bot": -0.009,
        "z_kink": 0.000,
        "z_top": 0.009,
        "groove_w": 0.0032,
        "depth": 0.0016,
        "kink_dy": -0.0045,
        "lip_chamfer": 0.00035,
    },
    {
        "kind": "rect_rounded",
        "u0": 0.075,
        "u1": 0.145,
        "v0": -0.007,
        "v1": 0.007,
        "radius": 0.0035,
        "depth": 0.0016,
        "through": False,
    },
]
right_pockets = [
    {
        "kind": "rect_rounded",
        "u0": 0.068,
        "u1": 0.132,
        "v0": -0.0065,
        "v1": 0.0085,
        "radius": 0.0030,
        "through": True,
        "bezel_step": (0.0018, 0.0012),
    },
]
bm = bmesh.new()
wp.add_quad_sculpted_milled_shell_y(
    bm,
    (0.0, 0.195),
    upper_crown_xz=upper_crown,
    side_z_bounds=(-0.0145, 0.0155),
    lower_skirt_xz=lower_skirt,
    x_inner=0.0145,
    left_pockets=left_pockets,
    right_pockets=right_pockets,
    seal_front_bulkhead=True,
    seal_rear_bulkhead=True,
    recessed_front_cap_m=0.0014,
    front_bore_r=0.0095,
)
ob_up = wp.finalize_quad_weapon_part(bm, "UpperReceiver_Full", col, mat_metal, material_class="cnc_billet")

bm = bmesh.new()
wp.add_perforated_octagonal_handguard(
    bm,
    y0=0.195,
    y1=0.345,
    z_center=0.0,
    w_half=0.0205,
    h_half=0.0235,
    chamfer=0.0085,
    lower_chamfer=0.0085,
    wall_t=0.0032,
    n_slots=4,
    slot_len=0.024,
    slot_countersink=0.0008,
    front_chin_cutback=0.0135,
    slot_style="keymod",
    lower_vents=True,
    lower_slot_count=3,
    lower_slot_style="slanted_vent",
    bottom_slots=True,
    upper_crown_xz=upper_crown,
)
ob_hg = wp.finalize_quad_weapon_part(bm, "Handguard_FullVents_Matched", col, mat_metal, material_class="cnc_billet")

bpy.context.view_layer.update()
mating_errs = integrity.audit_mating_profile_continuity([ob_up, ob_hg])

# Lower receiver interlocked cleanly `0.70 mm` inside UpperReceiver lower skirt (`z_top = -0.0178`,
# ZERO B2B pairs, ZERO seam gap!) and clearing Handguard rear face by `0.80 mm` (`y1 = 0.1942`)!
bm = bmesh.new()
meta_lo = wp.add_quad_monolithic_lower_chassis(bm, y_bounds=(0.001, 0.1942), z_top=-0.0178)
ob_lo = wp.finalize_quad_weapon_part(bm, "LowerReceiver_Monolithic", col, mat_metal, material_class="cnc_billet")

# Ergonomic grip with 4 real 3D pure-quad finger grooves tucked `0.80 mm` cleanly into lower tang underside
z_lo_bot = meta_lo["z_bot"]
grip_rings = [
    (0.043, z_lo_bot + 0.0008, 0.0136, 0.0185, 0.00),
    (0.038, z_lo_bot - 0.0180, 0.0144, 0.0205, 0.24),
    (0.031, z_lo_bot - 0.0420, 0.0152, 0.0218, 0.29),
    (0.023, z_lo_bot - 0.0680, 0.0156, 0.0224, 0.30),
    (0.015, z_lo_bot - 0.0940, 0.0150, 0.0220, 0.30),
]
bm = bmesh.new()
wp.add_quad_ergonomic_grip(bm, grip_rings, segs=24, finger_grooves=4, groove_depth=0.0008, groove_strap="both")
ob_grip = wp.finalize_quad_weapon_part(bm, "PistolGrip_FingerGrooves", col, mat_poly, material_class="polymer_molded", surface_type="organic")

# Buffer tube + 4-notch castle nut + monolithic end-plate interlocked cleanly (`Y=+1.7 mm`)
# into UpperReceiver (`Y=0.0`) AND LowerReceiver (`Y=1.0 mm`) — ZERO B2B pairs, ZERO seam gap!
bm = bmesh.new()
meta_cn = wp.add_quad_castle_nut_collar(
    bm,
    y_front=-0.0018,
    z_center=0.0015,
    include_buffer_tube=True,
    buffer_tube_len=0.115,
    include_index_rib=True,
    include_end_plate=True,
    end_plate_thick=0.0035,
)
ob_cn = wp.finalize_quad_weapon_part(bm, "BufferTube_CastleNut", col, mat_metal, material_class="turned_cylinder")
ob_cn["vf_nested_fit"] = True

# Ribbed collapsible carbine stock telescoping cleanly over the buffer tube (`Y = -0.185 .. -0.045`)!
bm = bmesh.new()
wp.add_quad_ribbed_stock_body(bm, y_rear=-0.185, y_front=-0.045, z_center=0.0015)
ob_st = wp.finalize_quad_weapon_part(bm, "Stock_RibbedBody", col, mat_poly, material_class="polymer_molded")

# Mechanical controls: Trigger (back-compat local pivot), SafetySelector (through-axle pivot), BoltCatch (world-centered pivot!)
piv_tr = (0.0, 0.5 * (meta_lo["trigger_slot_y"][0] + meta_lo["trigger_slot_y"][1]), z_lo_bot + 0.0095)
bm = bmesh.new()
wp.add_quad_curved_trigger(bm, drop_z=0.0265)
ob_trig = wp.finalize_quad_weapon_part(bm, "Trigger_LocalDefault", col, mat_metal, material_class="cnc_billet", pivot_world=piv_tr)
ob_trig["vf_weapon_control"] = "trigger"
ob_trig["vf_movable"] = True
bpy.context.view_layer.update()
tr_w = [ob_trig.matrix_world @ v.co for v in ob_trig.data.vertices]
tr_z_bounds = (min(float(v.z) for v in tr_w), max(float(v.z) for v in tr_w))

piv_saf = (0.0, 0.052, -0.032)
bm = bmesh.new()
wp.add_quad_safety_selector(bm, host_half_w=0.0170)
ob_saf = wp.finalize_quad_weapon_part(bm, "SafetySelector_Ambi", col, mat_metal, material_class="cnc_billet", pivot_world=piv_saf)
ob_saf["vf_through_axle"] = True
ob_saf["vf_weapon_control"] = "selector"
ob_saf["vf_movable"] = True

piv_bc = (-0.0162, 0.095, -0.034)
bm = bmesh.new()
wp.add_quad_milled_pad_yz(
    bm, y_ctr=piv_bc[1], z_ctr=piv_bc[2], len_y=0.016, len_z=0.012, r_corner=0.0022,
    x_base=-0.0162, x_top=-0.0222, grooves_u=[-0.004, 0.0, 0.004], grooves_v=[-0.003, 0.003],
)
ob_bc = wp.finalize_pivoted_weapon_control(bm, "BoltCatch_MilledPad", col, piv_bc, mat_metal)
ob_bc["vf_weapon_control"] = "bolt_catch"
ob_bc["vf_through_axle"] = True
bpy.context.view_layer.update()
bc_w = [ob_bc.matrix_world @ v.co for v in ob_bc.data.vertices]
bc_actual_yz = (
    0.5 * (min(float(v.y) for v in bc_w) + max(float(v.y) for v in bc_w)),
    0.5 * (min(float(v.z) for v in bc_w) + max(float(v.z) for v in bc_w)),
)

rifle_objs = [ob_up, ob_hg, ob_lo, ob_grip, ob_cn, ob_st, ob_trig, ob_saf, ob_bc]

# Ground entire rifle assembly cleanly to Z = 0.0000 m and unwrap UVs
bpy.context.view_layer.update()
z_min_rifle = min(float((o.matrix_world @ v.co).z) for o in rifle_objs for v in o.data.vertices)
for o in rifle_objs:
    o.location.z -= z_min_rifle
    _unwrap_clean(o, uv_angle_deg=42.0, margin=0.015)

bpy.context.view_layer.update()
for ob in rifle_objs:
    stats[ob.name] = _mesh_stats(ob)

core.save_blend_framed(OUT_BLEND)
with open(OUT_META, "w", encoding="utf-8") as fh:
    json.dump(
        {
            "mating_errs": mating_errs,
            "bc_expected_yz": [piv_bc[1], piv_bc[2]],
            "bc_actual_yz": list(bc_actual_yz),
            "tr_z_bounds": list(tr_z_bounds),
            "tr_pivot_z": piv_tr[2],
            "variant_audit_errors": variant_audit_errors,
            "variant_audit_warnings": variant_audit_warnings,
            "stats": stats,
        },
        fh,
        indent=2,
    )
'''


class TestV31WeaponsHeadlessQA(unittest.TestCase):
    """Headless Blender E2E tests via `vforge run` and `vforge qa --fast`."""

    def test_all_v31_fixed_and_promoted_primitives_pass_vforge_qa_zero_errors_zero_warnings(self) -> None:
        stem = "v31_weapons_primitives_suite"
        qa_out_dir = REPO_ROOT / ".qa-out" / stem
        with tempfile.TemporaryDirectory(prefix="vf_v31_wp_") as td:
            td_path = Path(td)
            script_path = td_path / "build_v31_weapons_suite.py"
            blend_path = td_path / f"{stem}.blend"
            meta_path = td_path / "v31_weapons_meta.json"
            qa_json_path = qa_out_dir / "qa_report.json"

            script_path.write_text(_BUILDER_SCRIPT, encoding="utf-8")
            env = os.environ.copy()
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            env["VF_TEST_REPO"] = str(REPO_ROOT)
            env["VF_TEST_OUT_BLEND"] = str(blend_path)
            env["VF_TEST_OUT_META"] = str(meta_path)

            try:
                res_build = subprocess.run(
                    _vforge_cmd() + ["run", str(script_path)],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertEqual(
                    res_build.returncode,
                    0,
                    f"vforge run failed (rc={res_build.returncode}):\nSTDOUT:\n{res_build.stdout}\nSTDERR:\n{res_build.stderr}",
                )
                self.assertTrue(blend_path.exists(), "Expected suite .blend to be saved")
                self.assertTrue(meta_path.exists(), "Expected metadata json to be written")

                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                self.assertEqual(meta["mating_errs"], [], f"Upper<->Handguard mating failed: {meta['mating_errs']}")
                self.assertEqual(
                    meta["variant_audit_errors"],
                    {},
                    f"Standalone v3.1 primitive variants had audit errors: {meta['variant_audit_errors']}",
                )
                self.assertEqual(
                    meta["variant_audit_warnings"],
                    {},
                    f"Standalone v3.1 primitive variants had audit warnings: {meta['variant_audit_warnings']}",
                )

                # Verify world-centered pivot (Bug 6: ZERO double-offset!)
                self.assertAlmostEqual(meta["bc_actual_yz"][0], meta["bc_expected_yz"][0], places=4)
                self.assertAlmostEqual(meta["bc_actual_yz"][1], meta["bc_expected_yz"][1], places=4)
                self.assertTrue(meta["stats"]["BoltCatch_MilledPad"]["has_pivot"])
                # Verify local-authored trigger back-compat (`center_verts_to_pivot=False`)
                self.assertLess(meta["tr_z_bounds"][0], meta["tr_pivot_z"] - 0.022)
                self.assertGreater(meta["tr_z_bounds"][1], meta["tr_pivot_z"])
                self.assertTrue(meta["stats"]["Trigger_LocalDefault"]["has_pivot"])

                # Verify manifoldness & monolithic island contracts on every built primitive
                monolithic_names = (
                    "UpperReceiver_Full",
                    "UpperReceiver_SolidBulkhead",
                    "UpperReceiver_2a_220_Bored",
                    "UpperReceiver_2b_165_Solid",
                    "UpperReceiver_Short165_Solid",
                    "UpperReceiver_OpenRear_NoBezel",
                    "Handguard_FullVents_Matched",
                    "Handguard_KeyMod",
                    "Handguard_MLOK_Cutback",
                    "Handguard_1a_KeyMod160_Cutback",
                    "Handguard_1a_MLOK160_LowerVents",
                    "Handguard_1b_150_LV4_Cutback",
                    "Handguard_1b_160_LV3_Slant",
                    "Handguard_1b_160_LV4_Slant",
                    "Handguard_1c_LV_KeyMod195",
                    "Handguard_220_MLOK_LV4_KM_CS",
                    "LowerReceiver_Monolithic",
                    "LowerReceiver_AR15",
                    "LowerReceiver_3_Cant2_240",
                    "LowerReceiver_CompactSMG_175",
                    "Stock_RibbedBody",
                    "BufferTube_CastleNut",
                    "PistolGrip_FingerGrooves",
                    "StockStrut_Thin0026",
                    "StockStrut_Thin0022",
                    "Receiver_ChevronPanel",
                    "BoltCatch_MilledPad",
                    "Trigger_LocalDefault",
                )
                for name in monolithic_names:
                    st = meta["stats"][name]
                    self.assertEqual(st["islands"], 1, f"{name} should be 1 monolithic island, got {st}")
                    self.assertEqual(st["ngons"], 0, f"{name} has ngons: {st}")
                    self.assertEqual(st["non_manifold"], 0, f"{name} has non-manifold edges: {st}")
                    self.assertEqual(st["boundary"], 0, f"{name} has open boundary edges: {st}")

                # Ergonomic pistol grip with finger grooves MUST remain 100% pure quad (0 tris!)
                self.assertEqual(meta["stats"]["PistolGrip_FingerGrooves"]["tris"], 0)
                self.assertGreater(meta["stats"]["PistolGrip_FingerGrooves"]["quads"], 300)

                # Run full production `vforge qa --profile game --detail-tier high --fast` on the assembled rifle!
                res_qa = subprocess.run(
                    _vforge_cmd()
                    + [
                        "qa",
                        str(blend_path),
                        "--profile",
                        "game",
                        "--detail-tier",
                        "high",
                        "--fast",
                    ],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertTrue(qa_json_path.exists(), f"Expected qa_report.json at {qa_json_path}\nSTDOUT:\n{res_qa.stdout}")
                qa_data = json.loads(qa_json_path.read_text(encoding="utf-8"))
                errors = qa_data.get("errors", [])
                warnings = qa_data.get("warnings", [])
                self.assertEqual(
                    res_qa.returncode,
                    0,
                    f"vforge qa failed (rc={res_qa.returncode}):\nERRORS={errors}\nWARNINGS={warnings}\nSTDOUT:\n{res_qa.stdout}\nSTDERR:\n{res_qa.stderr}",
                )
                self.assertEqual(errors, [], f"Expected 0 QA errors, got: {errors}")
                self.assertEqual(warnings, [], f"Expected 0 QA warnings, got: {warnings}")
            finally:
                if qa_out_dir.exists():
                    shutil.rmtree(qa_out_dir, ignore_errors=True)

    def test_cmp9_smg_reference_asset_still_passes_vforge_qa_fast(self) -> None:
        cmp9_blend = REPO_ROOT / "assets" / "cmp9_smg" / "cmp9_smg.blend"
        if not cmp9_blend.exists():
            self.skipTest(f"Reference asset not present at {cmp9_blend}")
        stem = "cmp9_smg_v31_regression_check"
        qa_out_dir = REPO_ROOT / ".qa-out" / stem
        with tempfile.TemporaryDirectory(prefix="vf_v31_cmp9_") as td:
            td_path = Path(td)
            tmp_blend = td_path / f"{stem}.blend"
            shutil.copy2(cmp9_blend, tmp_blend)
            spec_src = cmp9_blend.parent / "asset_spec.json"
            if spec_src.exists():
                shutil.copy2(spec_src, td_path / "asset_spec.json")
            qa_json_path = qa_out_dir / "qa_report.json"
            env = os.environ.copy()
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            try:
                res = subprocess.run(
                    _vforge_cmd()
                    + [
                        "qa",
                        str(tmp_blend),
                        "--profile",
                        "game",
                        "--detail-tier",
                        "high",
                        "--fast",
                    ],
                    cwd=str(REPO_ROOT),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                self.assertTrue(qa_json_path.exists(), f"Expected qa_report.json at {qa_json_path}\nSTDOUT:\n{res.stdout}")
                qa_data = json.loads(qa_json_path.read_text(encoding="utf-8"))
                errors = qa_data.get("errors", [])
                warnings = qa_data.get("warnings", [])
                self.assertEqual(
                    res.returncode,
                    0,
                    f"cmp9_smg.blend QA failed:\nERRORS={errors}\nWARNINGS={warnings}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}",
                )
                self.assertEqual(errors, [], f"cmp9_smg.blend had QA errors: {errors}")
                self.assertEqual(warnings, [], f"cmp9_smg.blend had QA warnings: {warnings}")
            finally:
                if qa_out_dir.exists():
                    shutil.rmtree(qa_out_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
