"""Velum Forge v3.0 Phase A — Zero-Breakage Modularization, Semantic Zone Spine & QA/Export Isolation Tests.

Verifies:
1. Frozen v2.8 public & private symbol parity across `vflib.integrity` (54 public + 74 private)
   and `vflib.quadflow` (55 public + 15 private) plus all new v3.0 zone helpers.
2. All 4 import/load modes:
   (a) Standard package import (Blender `vflib.*` context, tested headless via `vforge run`)
   (b) Standalone `spec_from_file_location` with `__package__ == ""` (`bpy is None`)
   (c) Stubbed `_vf_stub_pkg` with immediate `sys.modules` teardown (`_load_vflib_pure`)
   (d) Direct CLI invocation (`python engine/blender/vflib/integrity.py --help`)
3. Topological `importlib.reload()` on both `integrity` and `quadflow` facades.
4. Pure-Python semantic zone contract: `tag_faces_zone`, `parse_zone_names` (incl. `vf_zone_table`
   fallback), `resolve_face_zone_name` 4-tier legacy fallback, `extract_region_masks_from_zone_map`
   RGB bit-exact decoding (`R=zone_id, G=oid_lo, B=oid_hi, alpha==255`, supporting `pass_index > 255`).
5. Headless Blender (`vforge run`) E2E verification of:
   - `tag_faces_zone` + `finalize_part(..., zone_meta=...)`
   - `ARCH_SCALE = 4.0x` physical mm centroid normalization (`get_zone_centroids_world` & `_integrity._zones`)
   - `vf_zone_id` + `vf_zone_names` persistence through `vflib.bake._extract_slot_submesh_bmesh`,
     `vflib.bake.split_objects_by_material`, `vflib.lod.build_lod_chain`, `vflib.gameready.bake_object`,
     `vflib.gameready.join` (collision-free ID remapping!), and `vflib.export._split_export_glass_mesh`
   - Unconditional `vf_ignore_qa` / `vf_no_export` exclusion (even under `include_hidden=True`) in
     `qa_check.run`, `qa_pipeline._select_targets`, `ref_audit._select_scene_targets`, and
     `export.parts_from_collection`.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.test_v27_density_topology_and_3d_verify import _load_vflib_pure  # noqa: E402
from velum_forge import doctor  # noqa: E402

VFLIB_DIR = REPO_ROOT / "engine" / "blender" / "vflib"

# Exact frozen v2.8 symbol sets from HEAD prior to v3.0 modularization
FROZEN_INTEGRITY_PUBLIC = frozenset({
    "audit_assembly_mode_conflicts", "audit_assembly_seam_gaps", "audit_atlas_texel_density",
    "audit_boss_host_containment", "audit_budget_density_vs_reference", "audit_cad_sharp_creases",
    "audit_control_housing_clipping_and_stray_islands", "audit_corner_fillet_consistency",
    "audit_cylinder_twist_and_circularity", "audit_datum_planarity_and_coplanar_seams",
    "audit_detail_consistency", "audit_door_openings", "audit_elongated_wrapped_faces",
    "audit_export_file_sizes", "audit_flat_starburst_fans", "audit_frame_integrity",
    "audit_glass_material_separation", "audit_grounding_and_clearances",
    "audit_interior_window_obstructions", "audit_intra_mesh_clipping", "audit_lighting_fixtures",
    "audit_mating_profile_continuity", "audit_mesh_topology_hygiene", "audit_monolithic_welding",
    "audit_pairwise_inter_object_clipping", "audit_per_island_normals_and_uvs",
    "audit_pipe_and_lamp_joints", "audit_plumbing_and_fixtures", "audit_post_export_roundtrip",
    "audit_prop_and_texture_quality", "audit_redundant_coplanar_loops", "audit_sectional_doors",
    "audit_shader_mappings", "audit_shell_rim_alignment_and_solidify",
    "audit_sibling_class_parity", "audit_single_material_per_object",
    "audit_site_ground_continuity", "audit_through_seam_light_leaks",
    "audit_trim_and_opening_clearances", "audit_uv_atlas_budget_and_orientation",
    "audit_wall_continuity", "audit_weapon_riggable_control_separation", "audit_window_openings",
    "classify_cylinder_twist_and_warp", "classify_elongated_flat_face",
    "classify_intra_mesh_island_seating", "classify_planar_transition_tri",
    "classify_shell_rim_alignment", "classify_starburst_vertex", "ensure_positive_signed_volume",
    "render_quad_flow_proof", "resolve_assembly_mode", "verify_quad_flow",
    "verify_socket_contact",
})

FROZEN_INTEGRITY_PRIVATE = frozenset({
    "_EXPORT_MESH_EXTS", "_EXPORT_TEXTURE_EXTS", "_NATURE_CLOTH_ORGANIC_EXACT_TOKENS",
    "_NATURE_CLOTH_ORGANIC_SUBSTRS", "_ORGANIC_SURFACE_EXACT_TOKENS", "_ORGANIC_SURFACE_SUBSTRS",
    "_TIER1_MONOLITHIC_ARCH_TOKENS", "_TIER1_MONOLITHIC_GENERIC_TOKENS",
    "_TIER1_MONOLITHIC_WEAPON_TOKENS", "_aabb_overlap", "_arch_role",
    "_audit_cladding_casing_gaps", "_audit_plinth_corner_miters", "_bay_door_id", "_bay_role",
    "_build_site_ground_bvh", "_bvh_from_island", "_cli_main", "_clip_poly_2d",
    "_collect_scene_audit_stats", "_compute_mesh_detail_metrics", "_connected_islands_data",
    "_detect_parapet_steps_geom", "_discover_export_artifacts", "_dist_point_to_polyline",
    "_dist_point_to_segment", "_edge_dihedral_deg", "_edge_uv_continuous",
    "_evaluate_hybrid_island_seating", "_extract_glass_end_caps", "_face_2d_obb_and_min_angle",
    "_faces_2d_overlap_ratio", "_fit_plane_newell", "_infer_detail_class", "_is_baked_pbr_mat",
    "_is_cad_brep_mesh", "_is_circular_cap_center", "_is_exempt_organic_nature_or_cloth",
    "_is_exterior_wall_candidate", "_is_flat_cutout_perimeter_pole", "_is_glass_face",
    "_is_glass_island", "_is_glass_material", "_is_glass_or_neon_or_helper",
    "_is_hybrid_assembly_hint", "_is_organic_or_deforming_surface",
    "_is_point_strictly_inside_bvh", "_is_preserved_label_mat",
    "_is_tier1_hard_monolithic_object", "_is_tiny_hardware_island",
    "_is_transparent_glass_material", "_is_wall_shell_candidate", "_island_seating_metrics",
    "_mat_has_image_base_color", "_material_uvmap_images", "_min_point_cloud_dist",
    "_name_tokens", "_ortho_basis_for_plane", "_parse_meta_prop", "_parse_points_2d_prop",
    "_parse_points_prop", "_parse_vec3_prop", "_point_outside_aabb_dist", "_poly_area_2d",
    "_principal_xy_axes", "_raster_uv_coverage_pct", "_run_post_export_roundtrip_in_blender",
    "_sample_ground_z_under", "_split_identifier_tokens", "_tri_metrics_bm",
    "_uv_layer_for_image_node", "_verify_rigged_armatures_roundtrip", "_weighted_median",
    "_world_bmesh",
})

FROZEN_QUADFLOW_PUBLIC = frozenset({
    "SUBPART_ROLE_CODES", "add_bougainvillea_cluster", "add_box", "add_box_bounds",
    "add_breeze_block", "add_channel_tufted_banquette", "add_closed_tube",
    "add_complex_solidify", "add_curved_leaf", "add_cylinder", "add_lofted_tube",
    "add_lounge_armchair", "add_mitered_frame", "add_parisian_bistro_chair",
    "add_parisian_bistro_table", "add_pipe_socket_collar", "add_quad_grid_box",
    "add_quad_sphere", "add_revolved_profile", "add_revolved_ring", "add_spline_tube",
    "add_swivel_barstool", "add_torus_ring", "add_uv_mapped_sign_plate",
    "add_wrap_around_keeper_bmesh", "build_even_thickness_hollow_shell_profile",
    "build_pendant_with_neon_bulb_meshes", "build_recessed_downlight_with_neon_bulb_meshes",
    "cap_concave_rail_profile_2quads", "clamp_boss_radius_to_host_face",
    "compute_flush_split_seam_bounds", "compute_rmf_frames", "consistent_rounded_cutout_2d",
    "deconflict_botanical_islands", "dissolve_redundant_coplanar_loops",
    "emit_cutout_concentric_bay_grid", "emit_local_density_transition",
    "ensure_all_islands_outward", "evaluate_join_strategy",
    "extrude_circular_boss_from_curved_grid", "extrude_circular_boss_from_planar_loop",
    "finalize_mesh_data", "finalize_part", "ground_objects_safe", "import_cad_to_bmesh",
    "offset_closed_poly_2d", "project_rim_ring_coplanar", "seat_subpart_on_host_bmesh",
    "snap_boundary_vertices_to_mesh_surface", "snap_verts_to_bmesh_surface",
    "spawn_fixture_with_neon_bulb", "spawn_instance", "sub_collection",
    "subdivide_elongated_coplanar_quads", "weld_mesh_islands_manifold",
})

FROZEN_QUADFLOW_PRIVATE = frozenset({
    "_active_tier", "_append_transformed_bmesh", "_apply_uv_rect_to_faces",
    "_bridge_planar_outer_to_uniform_circle_dp", "_cap_ring_strip_quads_vf",
    "_catmull_rom_spline", "_centripetal_cr_eval", "_clamp_then_nudge_uvs",
    "_dedupe_polyline", "_facing_basis", "_fillet_3d_polyline",
    "_is_point_inside_bvh_3ray", "_island_signed_volume", "_resample_closed_2d",
    "_resolve_yaw",
})


def _load_standalone(mod_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, str(file_path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestV30ModularizationAndZones(unittest.TestCase):
    def test_frozen_symbol_sets_and_dual_mode_loads(self) -> None:
        # Mode B: standalone spec_from_file_location with __package__ == ""
        integ_sa = _load_standalone("_vf_test_sa_integrity", VFLIB_DIR / "integrity.py")
        qf_sa = _load_standalone("_vf_test_sa_quadflow", VFLIB_DIR / "quadflow.py")

        # Frozen superset check (`frozen <= actual`) so v3.0 additions (e.g. Pillar 2 primitives) pass cleanly
        integ_actual = set(dir(integ_sa))
        qf_actual = set(dir(qf_sa))
        self.assertTrue(
            (FROZEN_INTEGRITY_PUBLIC | FROZEN_INTEGRITY_PRIVATE) <= integ_actual,
            f"integrity facade missing frozen symbols: {sorted((FROZEN_INTEGRITY_PUBLIC | FROZEN_INTEGRITY_PRIVATE) - integ_actual)}",
        )
        self.assertTrue(
            (FROZEN_QUADFLOW_PUBLIC | FROZEN_QUADFLOW_PRIVATE) <= qf_actual,
            f"quadflow facade missing frozen symbols: {sorted((FROZEN_QUADFLOW_PUBLIC | FROZEN_QUADFLOW_PRIVATE) - qf_actual)}",
        )
        for sym in (
            "VF_ZONE_LAYER", "VF_ZONE_NAMES_PROP", "tag_faces_zone", "apply_zone_metadata",
            "parse_zone_names", "resolve_face_zone_name", "remap_and_merge_zones",
            "get_zone_centroids_world", "extract_region_masks_from_zone_map",
        ):
            self.assertIn(sym, qf_actual, f"quadflow facade missing v3.0 zone symbol {sym!r}")

        # Mode C: _vf_stub_pkg with immediate sys.modules teardown
        integ_stub = _load_vflib_pure("vf_int_v30_test", VFLIB_DIR / "integrity.py")
        qf_stub = _load_vflib_pure("vf_qf_v30_test", VFLIB_DIR / "quadflow.py")
        self.assertEqual(qf_stub.evaluate_join_strategy("visor", target_segs=24)["mode"], "monolithic")
        self.assertEqual(integ_stub.resolve_assembly_mode({"vf_arch_role": "portal_frame"}), "monolithic")

        # Mode D: Direct CLI --help
        cp = subprocess.run(
            [sys.executable, str(VFLIB_DIR / "integrity.py"), "--help"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(cp.returncode, 0, msg=cp.stderr)
        self.assertIn("--verify-export", cp.stdout)

        # Topological importlib.reload() via normal sys.path package import (plus in Blender below!)
        bl_dir = str(REPO_ROOT / "engine" / "blender")
        added_path = bl_dir not in sys.path
        if added_path:
            sys.path.insert(0, bl_dir)
        try:
            # Load via a real package path on sys.path so importlib.reload() resolves the spec
            saved_mods = {k: sys.modules.get(k) for k in ("vflib", "vflib.integrity", "vflib.quadflow")}
            pkg_vflib = importlib.util.module_from_spec(
                importlib.util.spec_from_file_location(
                    "vflib",
                    str(VFLIB_DIR / "__init__.py"),
                    submodule_search_locations=[str(VFLIB_DIR)],
                )
            )
            sys.modules["vflib"] = pkg_vflib
            mod_int = importlib.import_module("vflib.integrity")
            mod_qf = importlib.import_module("vflib.quadflow")
            reloaded_int = importlib.reload(mod_int)
            reloaded_qf = importlib.reload(mod_qf)
            self.assertTrue(getattr(reloaded_int, "_FACADE_INITIALIZED", False))
            self.assertTrue(getattr(reloaded_qf, "_FACADE_INITIALIZED", False))
            self.assertEqual(reloaded_int.resolve_assembly_mode({"vf_arch_role": "wall_shell"}), "monolithic")
            self.assertEqual(reloaded_qf.evaluate_join_strategy("brim", target_segs=16)["mode"], "monolithic")
        finally:
            for k in list(sys.modules):
                if k == "vflib" or k.startswith("vflib."):
                    prev = saved_mods.get(k)
                    if prev is None:
                        sys.modules.pop(k, None)
                    else:
                        sys.modules[k] = prev
            if added_path and bl_dir in sys.path:
                sys.path.remove(bl_dir)

    def test_pure_python_zone_tagging_and_rgb_mask_decoding(self) -> None:
        qf = _load_vflib_pure("vf_qf_zones_pure", VFLIB_DIR / "quadflow.py")
        integ = _load_vflib_pure("vf_int_zones_pure", VFLIB_DIR / "integrity.py")

        # Pure-Python mock BMesh face & layer
        class _MockLayer:
            pass

        class _MockLayersInt(dict):
            def new(self, name: str):
                lay = _MockLayer()
                self[name] = lay
                return lay

        class _MockFace:
            is_valid = True
            material_index = 0

            def __init__(self):
                self._d = {}

            def __getitem__(self, k):
                return self._d.get(k, 0)

            def __setitem__(self, k, v):
                self._d[k] = v

        class _MockBM:
            def __init__(self, n: int):
                self.faces = type("_Faces", (), {"layers": type("_L", (), {"int": _MockLayersInt()})()})()
                self.face_list = [_MockFace() for _ in range(n)]

        bm = _MockBM(4)
        meta: dict[str, object] = {}
        id1 = qf.tag_faces_zone(bm, bm.face_list[:2], "Visor Top!", meta)
        id2 = qf.tag_faces_zone(bm, bm.face_list[2:], "band_outer", meta)
        id1_again = qf.tag_faces_zone(bm, [bm.face_list[0]], "visor_top", meta)
        self.assertEqual((id1, id2, id1_again), (1, 2, 1))
        self.assertEqual(qf.parse_zone_names(meta), {1: "visor_top", 2: "band_outer"})
        # Legacy vf_zone_table read fallback
        self.assertEqual(qf.parse_zone_names({"vf_zone_table": '{"3":"crown"}'}), {3: "crown"})

        # 4-tier legacy fallback chain
        class _FakeObj(dict):
            name = "TestPart"
            material_slots = []

        ob = _FakeObj(vf_zone_names=meta["vf_zone_names"])
        self.assertEqual(qf.resolve_face_zone_name(ob, 1), "visor_top")
        self.assertEqual(qf.resolve_face_zone_name(ob, 0, subpart_role_code=1), "role:fastened_hardware")
        ob_arch = _FakeObj(vf_arch_role="portal_frame")
        self.assertEqual(qf.resolve_face_zone_name(ob_arch, 0), "arch:portal_frame")
        self.assertEqual(qf.resolve_face_zone_name(_FakeObj(), 0), "TestPart:untagged")

        # ARCH_SCALE 4.0x normalization in _integrity._zones.world_pt_to_mm
        self.assertEqual(integ.world_pt_to_mm((0.4, -0.8, 4.0), scene_scale=4.0), [100.0, -200.0, 1000.0])
        self.assertEqual(integ.world_pt_to_mm((0.1, -0.2, 1.0), scene_scale=1.0), [100.0, -200.0, 1000.0])

        # Canonical shared RGB Zone-ID pass decoding (R=zone_id, G=oid_lo, B=oid_hi, alpha==255)
        img = np.zeros((6, 6, 4), dtype=np.uint8)
        # Object pass_index = 300 (lo=44, hi=1), zone_id = 255 -> opaque
        img[1:3, 1:3] = (255, 300 & 0xFF, (300 >> 8) & 0xFF, 255)
        # Anti-aliased edge pixel (alpha = 200) MUST be ignored!
        img[0, 0] = (255, 300 & 0xFF, (300 >> 8) & 0xFF, 200)
        # Object pass_index = 2, zone_id = 1 -> opaque
        img[4:6, 4:6] = (1, 2, 0, 255)
        lookup = {(300, 255): ("WallShell", "parapet_coping"), (2, 1): ("CapHandle", "visor_top")}
        masks = qf.extract_region_masks_from_zone_map(img, lookup, merge_by_zone_name=True)
        self.assertEqual(set(masks.keys()), {"parapet_coping", "visor_top"})
        self.assertEqual(int(masks["parapet_coping"].sum()), 4)
        self.assertEqual(int(masks["visor_top"].sum()), 4)

    def test_headless_blender_zone_persistence_arch_scale_and_qa_isolation(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_p = root / "v30_phase_a_report.json"
            lod_dir = root / "lods"
            script_p = root / "run_v30_phase_a_e2e.py"
            script_p.write_text(
                f"""
import importlib, json, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector

sys.path.insert(0, "{bl_engine}")
import qa_check, qa_pipeline
from vflib import bake, core, export, gameready, integrity, lod, mats, quadflow, ref_audit

# 1. Verify topological reload works inside live Blender
importlib.reload(quadflow)
importlib.reload(integrity)

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
col = core.fresh_collection("PhaseA_Asset")
mat_a = mats.pbr("M_ZoneA", (0.2, 0.3, 0.4, 1.0), roughness=0.5)
mat_b = mats.pbr("M_ZoneB", (0.7, 0.5, 0.2, 1.0), roughness=0.4)
mat_g = mats.pbr("SM_Glass_Clear", (0.8, 0.9, 1.0, 1.0), roughness=0.05)

# 2. Build a tagged multi-material mesh via tag_faces_zone + finalize_part(..., zone_meta=...)
bm1 = bmesh.new()
zmeta1 = {{}}
quadflow.add_box(bm1, (0.0, 0.0, 0.5), (1.0, 1.0, 1.0), mat_idx=0)
n_a = len(bm1.faces)
quadflow.tag_faces_zone(bm1, list(bm1.faces), "wall_exterior", zmeta1)
quadflow.add_box(bm1, (1.5, 0.0, 0.5), (0.6, 0.6, 1.0), mat_idx=1)
bm1.faces.ensure_lookup_table()
f_b = list(bm1.faces)[n_a:]
quadflow.tag_faces_zone(bm1, f_b, "plinth_base", zmeta1)
ob1 = quadflow.finalize_part(
    bm1, "HeroPartA", col, [mat_a, mat_b],
    auto_uv=False, triangulate=False, asset_set="main", zone_meta=zmeta1,
)
ob1["sc_part"] = "HeroPartA"

# 3. Verify ARCH_SCALE = 4.0x normalization on get_zone_centroids_world
sc["vf_scene_scale"] = 4.0
centroids_4x = quadflow.get_zone_centroids_world(ob1)
sc["vf_scene_scale"] = 1.0
centroids_1x = quadflow.get_zone_centroids_world(ob1)

# 4. Verify persistence through bake.split_objects_by_material
split_objs = bake.split_objects_by_material([ob1])
split_zones = {{o.name: quadflow.parse_zone_names(o) for o in split_objs}}
split_has_attr = {{o.name: ("vf_zone_id" in o.data.attributes) for o in split_objs}}

# 5. Verify persistence through lod.build_lod_chain
lod_summary = lod.build_lod_chain(split_objs, r"{lod_dir}", "phasea", collection_prefix="PhaseA")
lod1_col = bpy.data.collections.get("PhaseA_LOD1")
lod1_objs = list(lod1_col.objects) if lod1_col else []
lod1_zones = {{o.name: quadflow.parse_zone_names(o) for o in lod1_objs}}
lod1_has_attr = {{o.name: ("vf_zone_id" in o.data.attributes) for o in lod1_objs}}

# 6. Verify gameready.bake_object & gameready.join collision-free zone ID remapping!
bm_j1 = bmesh.new()
zm_j1 = {{}}
quadflow.add_box(bm_j1, (0.0, 0.0, 0.25), (0.5, 0.5, 0.5), mat_idx=0)
quadflow.tag_faces_zone(bm_j1, list(bm_j1.faces), "visor_top", zm_j1)
ob_j1 = quadflow.finalize_part(bm_j1, "JoinSrc1", col, [mat_a], auto_uv=False, triangulate=False, zone_meta=zm_j1)

bm_j2 = bmesh.new()
zm_j2 = {{}}
quadflow.add_box(bm_j2, (1.0, 0.0, 0.25), (0.5, 0.5, 0.5), mat_idx=0)
quadflow.tag_faces_zone(bm_j2, list(bm_j2.faces), "button_left", zm_j2)
ob_j2 = quadflow.finalize_part(bm_j2, "JoinSrc2", col, [mat_a], auto_uv=False, triangulate=False, zone_meta=zm_j2)

baked_j1 = gameready.bake_object(ob_j1, "BakedJ1", col)
baked_j2 = gameready.bake_object(ob_j2, "BakedJ2", col)
joined = gameready.join([baked_j1, baked_j2], "JoinedMerged")
joined_znames = quadflow.parse_zone_names(joined)
bm_chk = bmesh.new()
bm_chk.from_mesh(joined.data)
zlay = bm_chk.faces.layers.int.get("vf_zone_id")
joined_face_ids = sorted({{int(f[zlay]) for f in bm_chk.faces}}) if zlay is not None else []
bm_chk.free()

# 7. Verify export._split_export_glass_mesh preserves vf_zone_id & vf_zone_names
bm_gl = bmesh.new()
zm_gl = {{}}
quadflow.add_box(bm_gl, (0.0, 0.0, 0.2), (0.4, 0.4, 0.4), mat_idx=0)
n_op = len(bm_gl.faces)
quadflow.tag_faces_zone(bm_gl, list(bm_gl.faces), "frame_body", zm_gl)
quadflow.add_box(bm_gl, (0.0, 0.3, 0.2), (0.3, 0.02, 0.3), mat_idx=1)
bm_gl.faces.ensure_lookup_table()
f_gl = list(bm_gl.faces)[n_op:]
quadflow.tag_faces_zone(bm_gl, f_gl, "glass_pane", zm_gl)
ob_gl = quadflow.finalize_part(bm_gl, "WinWithGlass", col, [mat_a, mat_g], auto_uv=False, triangulate=False, zone_meta=zm_gl)
exp_col = core.fresh_collection("EXPORT_TestGlass")
glass_ob, _ = export._split_export_glass_mesh(ob_gl, "WinWithGlass_Glass", exp_col)
glass_znames = quadflow.parse_zone_names(glass_ob)
glass_has_attr = bool(glass_ob and "vf_zone_id" in glass_ob.data.attributes)

# 8. Verify unconditional vf_ignore_qa / vf_no_export exclusion (even with include_hidden=True!)
bm_cage = bmesh.new()
quadflow.add_box(bm_cage, (5.0, 5.0, 5.0), (1.0, 1.0, 1.0), mat_idx=0)
cage_ob = quadflow.finalize_part(bm_cage, "CustomGuideCage", col, [mat_a], auto_uv=False, triangulate=False)
cage_ob["vf_ignore_qa"] = True
cage_ob["vf_no_export"] = True
cage_ob["sc_part"] = "ShouldNeverExport"

bm_ign_col = bmesh.new()
quadflow.add_box(bm_ign_col, (8.0, 8.0, 8.0), (1.0, 1.0, 1.0), mat_idx=0)
ign_col = core.fresh_collection("IgnoredGuideCol")
ign_col["vf_ignore_qa"] = True
ign_ob = quadflow.finalize_part(bm_ign_col, "ColIgnoredMesh", ign_col, [mat_a], auto_uv=False, triangulate=False)

pipe_targets_vis = [o.name for o in qa_pipeline._select_targets(None, None, include_hidden=False)]
pipe_targets_hid = [o.name for o in qa_pipeline._select_targets(None, None, include_hidden=True)]
pipe_targets_col = [o.name for o in qa_pipeline._select_targets("PhaseA_Asset", None, include_hidden=True)]
ref_targets = [o.name for o in ref_audit._select_scene_targets()]
exp_parts = [p["name"] for p in export.parts_from_collection(col)]
qa_res_hid = qa_check.run(profile="game", include_hidden=True, uv=False, detail_tier="off")

Path(r"{report_p}").write_text(json.dumps({{
    "centroids_4x": centroids_4x,
    "centroids_1x": centroids_1x,
    "split_zones": split_zones,
    "split_has_attr": split_has_attr,
    "lod1_zones": lod1_zones,
    "lod1_has_attr": lod1_has_attr,
    "joined_znames": joined_znames,
    "joined_face_ids": joined_face_ids,
    "glass_znames": glass_znames,
    "glass_has_attr": glass_has_attr,
    "pipe_targets_vis": pipe_targets_vis,
    "pipe_targets_hid": pipe_targets_hid,
    "pipe_targets_col": pipe_targets_col,
    "ref_targets": ref_targets,
    "exp_parts": exp_parts,
    "qa_objects_hid": sorted(qa_res_hid.get("objects", {{}}).keys()),
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender v3.0 Phase A E2E script failed")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            # ARCH_SCALE=4.0x centroid must be exact 1/4th of 1.0x centroid in physical mm
            c4 = rep["centroids_4x"]["wall_exterior"]["centroid_mm"]
            c1 = rep["centroids_1x"]["wall_exterior"]["centroid_mm"]
            self.assertAlmostEqual(c4[2], c1[2] / 4.0, places=2)
            self.assertAlmostEqual(c1[2], 500.0, places=1)
            self.assertAlmostEqual(c4[2], 125.0, places=1)

            # Bake split preserved vf_zone_id + vf_zone_names
            self.assertTrue(rep["split_has_attr"] and all(rep["split_has_attr"].values()))
            self.assertTrue(all(len(v) == 2 for v in rep["split_zones"].values()))

            # LOD1 preserved vf_zone_id + vf_zone_names
            self.assertTrue(rep["lod1_has_attr"] and all(rep["lod1_has_attr"].values()))
            self.assertTrue(all(len(v) == 2 for v in rep["lod1_zones"].values()))

            # Join remapped colliding IDs (1 & 1 -> 1 & 2)
            self.assertEqual(set(rep["joined_znames"].values()), {"visor_top", "button_left"})
            self.assertEqual(rep["joined_face_ids"], [1, 2])

            # Glass split preserved vf_zone_id + vf_zone_names
            self.assertTrue(rep["glass_has_attr"])
            self.assertIn("glass_pane", rep["glass_znames"].values())

            # Unconditional exclusion of vf_ignore_qa / vf_no_export everywhere
            for lst_key in ("pipe_targets_vis", "pipe_targets_hid", "pipe_targets_col", "ref_targets", "qa_objects_hid"):
                self.assertNotIn("CustomGuideCage", rep[lst_key], f"{lst_key} leaked vf_ignore_qa object")
                self.assertNotIn("ColIgnoredMesh", rep[lst_key], f"{lst_key} leaked vf_ignore_qa collection object")
            self.assertNotIn("ShouldNeverExport", rep["exp_parts"])

    def test_headless_blender_zone_diagnostics_across_qa_audits(self) -> None:
        """Prove intentional zfighting, ZERO_UV, elongated-face, S6-B/boss-overhang & seam-gap
        failures emit exact `[zone=<name> @ (x, y, z)mm]` inline tags AND structured `qa_report['diagnostics']`,
        while a clean tagged mesh produces 0 diagnostics with zero false positives.
        """
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not found")

        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_p = root / "v30_b2_diag_report.json"
            script_p = root / "run_v30_b2_diag.py"
            script_p.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Matrix, Vector

sys.path.insert(0, "{bl_engine}")
import qa_check
from vflib import core, integrity, mats, quadflow

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection
mat = mats.pbr("M_B2", (0.2, 0.25, 0.3, 1.0), roughness=0.5)

# 1) Z-FIGHTING + ZERO_UV on a tagged mesh
bm_zf = bmesh.new()
zm_zf = {{}}
quadflow.add_box(bm_zf, (0.0, 0.0, 0.10), (0.20, 0.20, 0.20), mat_idx=0)
n0 = len(bm_zf.faces)
quadflow.tag_faces_zone(bm_zf, list(bm_zf.faces), "crown_shell", zm_zf)
# Overlapping coplanar slab right on top of Z=0.200 (0.0002 m = 0.2 mm offset -> Z-fighting!)
quadflow.add_box(bm_zf, (0.0, 0.0, 0.2002), (0.14, 0.14, 0.0002), mat_idx=0)
bm_zf.faces.ensure_lookup_table()
f_decal = list(bm_zf.faces)[n0:]
quadflow.tag_faces_zone(bm_zf, f_decal, "visor_decal", zm_zf)
uv_lay = bm_zf.loops.layers.uv.new("UVMap")
# Give crown_shell valid UVs and collapse visor_decal UVs to (0.5, 0.5) -> ZERO_UV strictly in visor_decal!
for f in bm_zf.faces:
    if f in set(f_decal):
        for lp in f.loops:
            lp[uv_lay].uv = (0.5, 0.5)
    else:
        for k, lp in enumerate(f.loops):
            lp[uv_lay].uv = ((k & 1) * 0.4 + 0.05, ((k >> 1) & 1) * 0.4 + 0.05)
ob_zf = quadflow.finalize_part(
    bm_zf, "DiagZF_UV", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_zf,
)
# Collapse visor_decal UVs directly on mesh after finalize_part (since finalize_mesh_data nudges zero-area UVs!)
bm_zuv = bmesh.new()
bm_zuv.from_mesh(ob_zf.data)
uv_lay2 = bm_zuv.loops.layers.uv.active
zlay2 = bm_zuv.faces.layers.int.get("vf_zone_id")
for f in bm_zuv.faces:
    if zlay2 is not None and int(f[zlay2]) == 2:
        for lp in f.loops:
            lp[uv_lay2].uv = (0.5, 0.5)
bm_zuv.to_mesh(ob_zf.data)
bm_zuv.free()
ob_zf.data.update()
qa_zf = qa_check.run(objects=[ob_zf.name], profile="game", detail_tier="off")

# 2) ELONGATED FLAT FACE on a tagged flat wall zone (100:1 needle quad sharing coplanar long edge!)
# Cleanly add a full-height vertical loop cut at y=0.196 so side walls stay rectangular quads and ONLY the
# top/bottom 0.004 x 0.400 m needle strip (100:1 aspect) fails `elongated-face-audit`!
bm_el = bmesh.new()
zm_el = {{}}
v0 = bm_el.verts.new((-0.20, -0.20, 0.0))
v1 = bm_el.verts.new(( 0.20, -0.20, 0.0))
v2 = bm_el.verts.new(( 0.20,  0.196, 0.0))
v3 = bm_el.verts.new((-0.20,  0.196, 0.0))
v2b = bm_el.verts.new(( 0.20, 0.20, 0.0))
v3b = bm_el.verts.new((-0.20, 0.20, 0.0))
v4 = bm_el.verts.new((-0.20, -0.20, 0.10))
v5 = bm_el.verts.new(( 0.20, -0.20, 0.10))
v6 = bm_el.verts.new(( 0.20,  0.196, 0.10))
v7 = bm_el.verts.new((-0.20,  0.196, 0.10))
v8 = bm_el.verts.new(( 0.20,  0.20, 0.10))
v9 = bm_el.verts.new((-0.20,  0.20, 0.10))
bm_el.faces.new((v3, v2, v1, v0))
bm_el.faces.new((v3b, v2b, v2, v3))
bm_el.faces.new((v4, v5, v6, v7))
bm_el.faces.new((v7, v6, v8, v9))
bm_el.faces.new((v0, v1, v5, v4))
bm_el.faces.new((v2b, v3b, v9, v8))
bm_el.faces.new((v1, v2, v6, v5))
bm_el.faces.new((v2, v2b, v8, v6))
bm_el.faces.new((v3, v0, v4, v7))
bm_el.faces.new((v3b, v3, v7, v9))
bm_el.faces.ensure_lookup_table()
quadflow.tag_faces_zone(bm_el, list(bm_el.faces), "panel_body", zm_el)
# Re-tag just the 100:1 needle strip faces (y > 0.197 on top & bottom)
bm_el.faces.ensure_lookup_table()
needle_faces = [f for f in bm_el.faces if f.calc_center_median().y > 0.197]
quadflow.tag_faces_zone(bm_el, needle_faces, "needle_trim_strip", zm_el)
ob_el = quadflow.finalize_part(
    bm_el, "DiagElong", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_el,
)
qa_el = qa_check.run(objects=[ob_el.name], profile="game", uv=False, detail_tier="off")

# 3) S6-B CANTILEVER FLOAT + BOSS OVERHANG on a tagged hybrid UGC mesh (button perched over narrow strap)
bm_s6 = bmesh.new()
zm_s6 = {{}}
# Thick cylindrical band host (R=0.095, wall=0.008)
quadflow.add_cylinder(bm_s6, (0.0, 0.0, 0.0), (0.0, 0.0, 0.045), 0.095, 0.095, segs=32)
n_band = len(bm_s6.faces)
quadflow.tag_faces_zone(bm_s6, list(bm_s6.faces), "band_outer", zm_s6)
# Narrow strap sitting on band at +X (thickness 0.004, height 0.010, seated slightly into band)
quadflow.add_box(bm_s6, (0.0965, 0.0, 0.0225), (0.0045, 0.050, 0.010))
bm_s6.faces.ensure_lookup_table()
f_strap = list(bm_s6.faces)[n_band:]
n_after_strap = len(bm_s6.faces)
quadflow.tag_faces_zone(bm_s6, f_strap, "chin_strap", zm_s6)
# (a) Circular button (R=0.0072 -> 14.4mm OD on 10mm strap -> 1.44x <= 1.55x ratio, +2.2mm overhang!)
#     seated at y=-0.012 -> trips boss-overhang-audit!
quadflow.add_cylinder(bm_s6, (0.0980, -0.012, 0.0225), (0.1030, -0.012, 0.0225), 0.0072, 0.0072, segs=16)
bm_s6.faces.ensure_lookup_table()
f_btn = list(bm_s6.faces)[n_after_strap:]
n_after_btn = len(bm_s6.faces)
quadflow.tag_faces_zone(bm_s6, f_btn, "button_right", zm_s6)
# (b) Wide cantilever medallion (R=0.011 -> 22mm OD on 10mm strap) at y=+0.012 -> overhanging back rim sits
#     ~3.3 mm off band_outer in mid-air -> trips S6_floating_cantilever_back_gap!
quadflow.add_cylinder(bm_s6, (0.0980, 0.012, 0.0225), (0.1030, 0.012, 0.0225), 0.011, 0.011, segs=16)
bm_s6.faces.ensure_lookup_table()
f_cant = list(bm_s6.faces)[n_after_btn:]
quadflow.tag_faces_zone(bm_s6, f_cant, "cantilever_medallion", zm_s6)
ob_s6 = quadflow.finalize_part(
    bm_s6, "DiagHybridS6B", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_s6,
)
ob_s6["vf_assembly_mode"] = "hybrid"
ob_s6["vf_ugc_type"] = "hat"
qa_s6 = qa_check.run(objects=[ob_s6.name], profile="roblox-ugc", uv=False, detail_tier="off")

# 3b) SEAM GAP (2.0 mm air gap between two tagged mating parts)
bm_ga = bmesh.new()
zm_ga = {{}}
quadflow.add_box(bm_ga, (-0.050, 0.0, 0.050), (0.100, 0.100, 0.100), mat_idx=0)
quadflow.tag_faces_zone(bm_ga, list(bm_ga.faces), "left_cheek", zm_ga)
ob_ga = quadflow.finalize_part(bm_ga, "DiagSeamA", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_ga)

bm_gb = bmesh.new()
zm_gb = {{}}
quadflow.add_box(bm_gb, (0.052, 0.0, 0.050), (0.100, 0.100, 0.100), mat_idx=0)
quadflow.tag_faces_zone(bm_gb, list(bm_gb.faces), "right_shroud", zm_gb)
ob_gb = quadflow.finalize_part(bm_gb, "DiagSeamB", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_gb)
qa_sg = qa_check.run(objects=[ob_ga.name, ob_gb.name], profile="game", uv=False, detail_tier="off")

# 4) CLEAN TAGGED MESH -> 0 diagnostics, 0 false positives
bm_ok = bmesh.new()
zm_ok = {{}}
quadflow.add_box(bm_ok, (0.0, 0.0, 0.10), (0.20, 0.20, 0.20), mat_idx=0)
quadflow.tag_faces_zone(bm_ok, list(bm_ok.faces), "clean_cube", zm_ok)
uv_ok = bm_ok.loops.layers.uv.new("UVMap")
for f in bm_ok.faces:
    for k, lp in enumerate(f.loops):
        lp[uv_ok].uv = ((k & 1) * 0.4 + 0.05, ((k >> 1) & 1) * 0.4 + 0.05)
ob_ok = quadflow.finalize_part(
    bm_ok, "DiagClean", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_ok,
)
qa_ok = qa_check.run(objects=[ob_ok.name], profile="game", uv=True, detail_tier="off")

# 5) LINKED INSTANCES: UV-cache world centroid independence + remap_and_merge_zones users>1 isolation
ob_zf_inst = ob_zf.copy()
ob_zf_inst.name = "DiagZF_UV_LinkedInst"
ob_zf_inst.location = (1.0, 0.0, 0.0)
col.objects.link(ob_zf_inst)
bpy.context.view_layer.update()
qa_inst = qa_check.run(objects=[ob_zf.name, ob_zf_inst.name], profile="game", uv=True, detail_tier="off")

bm_sh = bmesh.new()
zm_sh = {{}}
quadflow.add_box(bm_sh, (0.0, 0.0, 0.05), (0.1, 0.1, 0.1), mat_idx=0)
quadflow.tag_faces_zone(bm_sh, list(bm_sh.faces), "shared_zone", zm_sh)
ob_sh_a = quadflow.finalize_part(bm_sh, "SharedA", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_sh)
ob_sh_ext = ob_sh_a.copy()
ob_sh_ext.name = "SharedExternalSibling"
ob_sh_ext.location = (0.5, 0.0, 0.0)
col.objects.link(ob_sh_ext)
bm_other = bmesh.new()
zm_other = {{}}
quadflow.add_box(bm_other, (0.2, 0.0, 0.05), (0.1, 0.1, 0.1), mat_idx=0)
quadflow.tag_faces_zone(bm_other, list(bm_other.faces), "other_zone", zm_other)
ob_other = quadflow.finalize_part(bm_other, "OtherPart", col, [mat], auto_uv=False, triangulate=False, zone_meta=zm_other)
# Remap ob_other (zone 1) + ob_sh_a (zone 1 -> remapped to 2); ob_sh_ext MUST keep its untouched zone 1!
merged_sh = quadflow.remap_and_merge_zones([ob_other, ob_sh_a], ob_other)
ext_zids = [int(d.value) for d in ob_sh_ext.data.attributes["vf_zone_id"].data]
remapped_zids = [int(d.value) for d in ob_sh_a.data.attributes["vf_zone_id"].data]

Path(r"{report_p}").write_text(json.dumps({{
    "qa_zf_errors": qa_zf["errors"],
    "qa_zf_zfighting": qa_zf["zfighting"],
    "qa_zf_diagnostics": qa_zf["diagnostics"],
    "qa_zf_uv_zones": qa_zf["objects"][ob_zf.name].get("uv_zero_area_zones", []),
    "qa_el_errors": qa_el["errors"],
    "qa_el_diagnostics": qa_el["diagnostics"],
    "qa_s6_errors": qa_s6["errors"],
    "qa_s6_diagnostics": qa_s6["diagnostics"],
    "qa_sg_errors": qa_sg["errors"],
    "qa_sg_diagnostics": qa_sg["diagnostics"],
    "qa_ok_errors": qa_ok["errors"],
    "qa_ok_diagnostics": qa_ok["diagnostics"],
    "qa_inst_uv_a": qa_inst["objects"][ob_zf.name].get("uv_zero_area_zones", []),
    "qa_inst_uv_b": qa_inst["objects"][ob_zf_inst.name].get("uv_zero_area_zones", []),
    "merged_sh": {{str(k): v for k, v in merged_sh.items()}},
    "ext_zids": sorted(set(ext_zids)),
    "remapped_zids": sorted(set(remapped_zids)),
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(script_p)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc, 0, "Headless Blender v3.0 Phase B2 diagnostics script failed")
            rep = json.loads(report_p.read_text(encoding="utf-8"))

            # 1) Z-fighting & ZERO_UV report exact semantic zones + mm centroids
            zf_errs = [e for e in rep["qa_zf_errors"] if e.startswith("z-fighting:")]
            self.assertTrue(zf_errs, f"Expected z-fighting error, got {rep['qa_zf_errors']}")
            self.assertIn("[zone=", zf_errs[0])
            self.assertIn("visor_decal", zf_errs[0])
            self.assertIn("mm]", zf_errs[0])
            self.assertTrue(any(d["audit"] == "zfighting" and "visor_decal" in d["zone"] for d in rep["qa_zf_diagnostics"]))

            uv_errs = [e for e in rep["qa_zf_errors"] if "zero-area UV faces" in e]
            self.assertTrue(uv_errs, f"Expected ZERO_UV error, got {rep['qa_zf_errors']}")
            self.assertIn("[zone=visor_decal @", uv_errs[0])
            self.assertTrue(any(d["audit"] == "uv-zero-area" and d["zone"] == "visor_decal" for d in rep["qa_zf_diagnostics"]))

            # 2) Elongated face error reports exact `needle_trim_strip` zone + mm centroid
            el_errs = [e for e in rep["qa_el_errors"] if e.startswith("elongated-face-audit:")]
            self.assertTrue(el_errs, f"Expected elongated-face error, got {rep['qa_el_errors']}")
            self.assertIn("[zone=needle_trim_strip @", el_errs[0])
            self.assertTrue(any(d["audit"] == "elongated-face-audit" and d["zone"] == "needle_trim_strip" for d in rep["qa_el_diagnostics"]))

            # 3) S6-B cantilever float & boss-overhang report exact semantic zones + mm centroids
            s6_errs = [e for e in rep["qa_s6_errors"] if "S6_floating_cantilever_back_gap" in e]
            self.assertTrue(s6_errs, f"Expected S6-B error, got {rep['qa_s6_errors']}")
            self.assertIn("cantilever_medallion", s6_errs[0])
            self.assertIn("mm]", s6_errs[0])
            self.assertTrue(
                any(d["audit"] == "intra-mesh-clipping-audit" and "cantilever_medallion" in d["zone"] for d in rep["qa_s6_diagnostics"]),
                f"Expected intra-mesh diagnostic for cantilever_medallion, got {rep['qa_s6_diagnostics']}",
            )
            boss_errs = [e for e in rep["qa_s6_errors"] if e.startswith("boss-overhang-audit:")]
            self.assertTrue(boss_errs, f"Expected boss-overhang error, got {rep['qa_s6_errors']}")
            self.assertIn("button_right->chin_strap", boss_errs[0])
            self.assertIn("mm]", boss_errs[0])
            self.assertTrue(
                any(d["audit"] == "boss-overhang-audit" and "button_right->chin_strap" in d["zone"] for d in rep["qa_s6_diagnostics"]),
                f"Expected boss-overhang diagnostic for button_right->chin_strap, got {rep['qa_s6_diagnostics']}",
            )

            # 3b) Seam-gap reports exact `left_cheek<->right_shroud` zone pair + mm centroid
            sg_errs = [e for e in rep["qa_sg_errors"] if e.startswith("seam-gap-audit:")]
            self.assertTrue(sg_errs, f"Expected seam-gap error, got {rep['qa_sg_errors']}")
            self.assertIn("left_cheek<->right_shroud", sg_errs[0])
            self.assertIn("mm]", sg_errs[0])
            self.assertTrue(
                any(d["audit"] == "seam-gap-audit" and d["zone"] == "left_cheek<->right_shroud" for d in rep["qa_sg_diagnostics"]),
                f"Expected seam-gap diagnostic for left_cheek<->right_shroud, got {rep['qa_sg_diagnostics']}",
            )

            # 4) Clean mesh emits 0 errors & 0 error diagnostics (zero overhead / zero false positives!)
            self.assertEqual(rep["qa_ok_errors"], [])
            self.assertEqual([d for d in rep["qa_ok_diagnostics"] if d["severity"] == "error"], [])

            # 5) Linked instances report distinct world centroids AND remap_and_merge_zones isolates shared datablocks
            self.assertTrue(rep["qa_inst_uv_a"] and rep["qa_inst_uv_b"])
            cen_a = rep["qa_inst_uv_a"][0]["centroid_mm"]
            cen_b = rep["qa_inst_uv_b"][0]["centroid_mm"]
            self.assertAlmostEqual(cen_b[0] - cen_a[0], 1000.0, delta=2.0)
            self.assertEqual(rep["ext_zids"], [1], "External linked sibling datablock must NOT be mutated by remap!")
            self.assertEqual(rep["remapped_zids"], [2], "Joined source copy must remap cleanly to zone 2!")


if __name__ == "__main__":
    unittest.main()
