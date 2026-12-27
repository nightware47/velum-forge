"""Hard BVH Shell-Integrity, Socket-Contact & Signed-Volume Normal Gates (`vflib.integrity`).

Thin public facade re-exporting 100% of public and private symbols from `vflib._integrity.*` with
dual-mode eager loading (Blender `vflib`, pure-Python `_vf_stub_pkg`, standalone `spec_from_file_location`),
strict topological `importlib.reload()`, and direct CLI invocation (`python integrity.py`).
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys

_SUBMOD_NAMES = ('_common', '_zones', 'arch_openings', 'arch_frames_doors', 'arch_site', 'materials_uv', 'hard_surface', 'seating_and_topo', 'detail_density', 'assembly_seams', 'export_roundtrip')

try:
    _IS_RELOAD = bool(_FACADE_INITIALIZED)  # type: ignore[name-defined]
except NameError:
    _IS_RELOAD = False


def _load_subpkg():
    if __package__:
        subpkg_name = f"{__package__}._integrity"
        pkg = importlib.import_module("._integrity", package=__package__)
        return subpkg_name, pkg
    subpkg_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_integrity")
    init_py = os.path.join(subpkg_dir, "__init__.py")
    subpkg_name = "_vf_standalone__integrity"
    pkg = sys.modules.get(subpkg_name)
    if pkg is None:
        spec = importlib.util.spec_from_file_location(
            subpkg_name, init_py, submodule_search_locations=[subpkg_dir]
        )
        assert spec is not None and spec.loader is not None
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[subpkg_name] = pkg
        spec.loader.exec_module(pkg)
    return subpkg_name, pkg


_SUBPKG_NAME, _SUBPKG = _load_subpkg()
_LOADED_SUBMODS = {}
for _sm in _SUBMOD_NAMES:
    _full = f"{_SUBPKG_NAME}.{_sm}"
    if _IS_RELOAD and _full in sys.modules:
        _mod = importlib.reload(sys.modules[_full])
    else:
        _mod = importlib.import_module(f".{_sm}", package=_SUBPKG_NAME)
    _LOADED_SUBMODS[_sm] = _mod

_EXPORT_MAP = {
    '_common': ('ensure_positive_signed_volume', 'verify_socket_contact', '_ORGANIC_SURFACE_SUBSTRS', '_ORGANIC_SURFACE_EXACT_TOKENS', '_NATURE_CLOTH_ORGANIC_SUBSTRS', '_NATURE_CLOTH_ORGANIC_EXACT_TOKENS', '_is_exempt_organic_nature_or_cloth', '_split_identifier_tokens', '_is_organic_or_deforming_surface', '_is_glass_or_neon_or_helper', '_is_cad_brep_mesh', '_tri_metrics_bm', '_world_bmesh', '_connected_islands_data', '_bvh_from_island', '_aabb_overlap', '_is_wall_shell_candidate', '_is_exterior_wall_candidate', '_principal_xy_axes', '_parse_vec3_prop', '_parse_points_prop', '_parse_points_2d_prop', '_is_glass_material', '_is_glass_face', '_is_glass_island', '_arch_role', '_dist_point_to_segment', '_dist_point_to_polyline', '_build_site_ground_bvh', '_sample_ground_z_under', '_parse_meta_prop', '_bay_door_id', '_bay_role', '_point_outside_aabb_dist', '_min_point_cloud_dist', '_is_point_strictly_inside_bvh', '_edge_dihedral_deg', '_edge_uv_continuous', '_ortho_basis_for_plane', '_poly_area_2d', '_clip_poly_2d', '_faces_2d_overlap_ratio', '_fit_plane_newell', '_name_tokens', '_infer_detail_class'),
    '_zones': ('VF_ZONE_LAYER', 'VF_ZONE_NAMES_PROP', 'get_scene_scale_factor', 'parse_obj_zone_names', 'resolve_zone_label', 'dominant_zone_for_faces', 'world_pt_to_mm', 'format_zone_tag', 'make_diagnostic_record', 'begin_diagnostics_collection', 'end_diagnostics_collection', 'emit_diagnostic', 'faces_world_centroid_and_bbox_mm', 'points_world_centroid_and_bbox_mm'),
    'arch_openings': ('audit_door_openings', '_audit_cladding_casing_gaps', '_extract_glass_end_caps', 'audit_window_openings', 'audit_interior_window_obstructions', 'audit_interior_shell_containment', 'audit_shaft_enclosure_clearances', 'audit_balustrade_continuity_and_duplicate_posts', 'audit_cantilevered_plaques_and_sill_gaps'),
    'arch_frames_doors': ('_is_tiny_hardware_island', 'audit_frame_integrity', 'audit_sectional_doors'),
    'arch_site': ('audit_grounding_and_clearances', 'audit_lighting_fixtures', 'audit_pipe_and_lamp_joints', 'audit_trim_and_opening_clearances', 'audit_cad_sharp_creases', 'audit_wall_continuity', '_detect_parapet_steps_geom', '_audit_plinth_corner_miters', 'audit_site_ground_continuity', 'audit_plumbing_and_fixtures', 'audit_arch_anti_voxel', 'audit_concentric_floor_ring_seams', 'audit_annular_slab_ring_seams', 'audit_floating_beam_ends', 'audit_arch_trim_alignment'),
    'materials_uv': ('_mat_has_image_base_color', 'audit_shader_mappings', 'audit_prop_and_texture_quality', 'audit_per_island_normals_and_uvs', '_is_transparent_glass_material', 'audit_glass_material_separation', '_is_preserved_label_mat', '_is_baked_pbr_mat', 'audit_single_material_per_object', 'audit_atlas_texel_density', '_uv_layer_for_image_node', '_material_uvmap_images', '_raster_uv_coverage_pct', 'audit_uv_atlas_budget_and_orientation', 'audit_micro_prop_realism', 'audit_first_try_craft_realism'),
    'hard_surface': ('verify_quad_flow', 'render_quad_flow_proof', 'classify_planar_transition_tri', 'audit_mesh_topology_hygiene', 'audit_redundant_coplanar_loops', 'audit_corner_fillet_consistency', 'audit_boss_host_containment', 'audit_control_housing_clipping_and_stray_islands', 'audit_weapon_riggable_control_separation', 'audit_weapon_craft_detail', 'audit_furniture_joint_overhangs', 'audit_shading_modifier_hygiene'),
    'seating_and_topo': ('_TIER1_MONOLITHIC_ARCH_TOKENS', '_TIER1_MONOLITHIC_WEAPON_TOKENS', '_TIER1_MONOLITHIC_GENERIC_TOKENS', '_is_tier1_hard_monolithic_object', 'resolve_assembly_mode', 'audit_assembly_mode_conflicts', 'classify_intra_mesh_island_seating', '_island_seating_metrics', '_evaluate_hybrid_island_seating', 'audit_intra_mesh_clipping', 'classify_elongated_flat_face', '_face_2d_obb_and_min_angle', 'audit_elongated_wrapped_faces', 'classify_starburst_vertex', '_is_circular_cap_center', '_is_flat_cutout_perimeter_pole', 'audit_flat_starburst_fans', 'classify_shell_rim_alignment', 'audit_shell_rim_alignment_and_solidify', 'classify_cylinder_twist_and_warp', 'audit_cylinder_twist_and_circularity'),
    'detail_density': ('_weighted_median', '_is_hybrid_assembly_hint', '_compute_mesh_detail_metrics', 'audit_detail_consistency', 'audit_budget_density_vs_reference', 'audit_sibling_class_parity'),
    'assembly_seams': ('audit_monolithic_welding', 'audit_assembly_seam_gaps', 'audit_pairwise_inter_object_clipping', 'audit_datum_planarity_and_coplanar_seams', 'audit_mating_profile_continuity', 'audit_through_seam_light_leaks', 'audit_coplanar_zfighting_and_holes'),
    'export_roundtrip': ('_discover_export_artifacts', '_EXPORT_TEXTURE_EXTS', '_EXPORT_MESH_EXTS', 'audit_export_file_sizes', '_collect_scene_audit_stats', '_verify_rigged_armatures_roundtrip', '_run_post_export_roundtrip_in_blender', 'audit_post_export_roundtrip', '_cli_main'),
}

_ns = globals()
for _sm, _syms in _EXPORT_MAP.items():
    _mod = _LOADED_SUBMODS[_sm]
    for _sym in _syms:
        _ns[_sym] = getattr(_mod, _sym)

# Also expose common runtime handles from `_common`
for _rt in ("bpy", "bmesh", "Vector", "BVHTree", "core"):
    _ns[_rt] = getattr(_LOADED_SUBMODS["_common"], _rt)

__all__ = sorted(sym for syms in _EXPORT_MAP.values() for sym in syms if not sym.startswith("_"))
_FACADE_INITIALIZED = True

if __name__ == "__main__":
    raise SystemExit(_cli_main())
