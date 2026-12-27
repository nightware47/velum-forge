"""Structured quad-flow geometry, universal hard-surface loop termination, linked instancing & safe grounding.

Thin public facade re-exporting 100% of public and private symbols from `vflib._quadflow.*` with
dual-mode eager loading (Blender `vflib`, pure-Python `_vf_stub_pkg`, standalone `spec_from_file_location`)
and strict topological `importlib.reload()` support.
"""
from __future__ import annotations

import importlib
import importlib.util
import os
import sys

_SUBMOD_NAMES = ('_core', 'zones', 'primitives', 'furniture_fixtures', 'loop_cleanup', 'cutouts_shells', 'bosses_seating', 'conformed_parts')

try:
    _IS_RELOAD = bool(_FACADE_INITIALIZED)  # type: ignore[name-defined]
except NameError:
    _IS_RELOAD = False


def _load_subpkg():
    if __package__:
        subpkg_name = f"{__package__}._quadflow"
        pkg = importlib.import_module("._quadflow", package=__package__)
        return subpkg_name, pkg
    subpkg_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_quadflow")
    init_py = os.path.join(subpkg_dir, "__init__.py")
    subpkg_name = "_vf_standalone__quadflow"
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
    '_core': ('_active_tier', '_resample_closed_2d', 'sub_collection', 'spawn_instance', '_island_signed_volume', 'ensure_all_islands_outward', '_clamp_then_nudge_uvs', 'finalize_mesh_data', 'finalize_part', '_apply_uv_rect_to_faces', '_append_transformed_bmesh', '_resolve_yaw', '_facing_basis', 'import_cad_to_bmesh', 'ground_objects_safe', 'compute_flush_split_seam_bounds'),
    'zones': ('VF_ZONE_LAYER', 'VF_ZONE_NAMES_PROP', 'VF_ZONE_NAMES_LEGACY_PROP', 'tag_faces_zone', 'apply_zone_metadata', 'parse_zone_names', 'resolve_face_zone_name', 'remap_and_merge_zones', 'get_zone_centroids_world', 'extract_region_masks_from_zone_map'),
    'primitives': ('add_box', 'add_box_bounds', 'add_quad_grid_box', 'add_cylinder', 'add_closed_tube', 'add_lofted_tube', 'add_torus_ring', '_dedupe_polyline', '_centripetal_cr_eval', '_catmull_rom_spline', '_fillet_3d_polyline', 'compute_rmf_frames', 'add_spline_tube', 'add_pipe_socket_collar', 'add_revolved_profile', 'add_revolved_ring', 'add_quad_sphere', 'add_mitered_frame', 'add_uv_mapped_sign_plate', 'add_curved_leaf', 'add_bougainvillea_cluster', 'add_breeze_block', 'deconflict_botanical_islands'),
    'furniture_fixtures': ('add_channel_tufted_banquette', 'add_parisian_bistro_chair', 'add_parisian_bistro_table', 'add_swivel_barstool', 'add_lounge_armchair', 'build_pendant_with_neon_bulb_meshes', 'build_recessed_downlight_with_neon_bulb_meshes', 'spawn_fixture_with_neon_bulb', 'add_curved_reception_counter', 'add_recessed_display_bay', 'spawn_recessed_display_bay', 'add_sculpted_apparel_rack', 'add_sculpted_display_pedestal', 'add_acoustic_slat_panel', 'add_beveled_signage_plaque', 'build_beveled_signage_plaque', 'add_molded_shell_chair_bmesh', 'add_curved_back_barstool_bmesh'),
    'loop_cleanup': ('emit_local_density_transition', 'dissolve_redundant_coplanar_loops', 'subdivide_elongated_coplanar_quads'),
    'cutouts_shells': ('offset_closed_poly_2d', 'consistent_rounded_cutout_2d', 'clamp_boss_radius_to_host_face', 'build_even_thickness_hollow_shell_profile', 'project_rim_ring_coplanar', 'add_complex_solidify', 'cap_concave_rail_profile_2quads', 'emit_cutout_concentric_bay_grid'),
    'bosses_seating': ('snap_verts_to_bmesh_surface', 'weld_mesh_islands_manifold', 'snap_boundary_vertices_to_mesh_surface', '_cap_ring_strip_quads_vf', '_bridge_planar_outer_to_uniform_circle_dp', 'extrude_circular_boss_from_planar_loop', 'extrude_circular_boss_from_curved_grid', 'SUBPART_ROLE_CODES', 'evaluate_join_strategy', '_is_point_inside_bvh_3ray', 'seat_subpart_on_host_bmesh', 'add_wrap_around_keeper_bmesh'),
    'conformed_parts': ('cap_ring_coons_quad', 'bridge_2to1_ring', 'extrude_welded_rim_flange_bmesh', 'add_conformed_domed_disc_bmesh', 'sample_host_loop_strap_stations', 'add_conformed_strap_bmesh'),
}

_ns = globals()
for _sm, _syms in _EXPORT_MAP.items():
    _mod = _LOADED_SUBMODS[_sm]
    for _sym in _syms:
        _ns[_sym] = getattr(_mod, _sym)

# Also expose common runtime handles from `_core`
for _rt in ("bpy", "bmesh", "Vector", "Matrix", "Euler", "BVHTree", "core", "detail"):
    _ns[_rt] = getattr(_LOADED_SUBMODS["_core"], _rt)

__all__ = sorted(sym for syms in _EXPORT_MAP.values() for sym in syms if not sym.startswith("_"))
_FACADE_INITIALIZED = True
