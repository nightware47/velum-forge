"""Velum Forge v3.0 Phase E1 regression tests: AGENTS.md rule-budget compression,
106 legacy + 14 v3.0 token parity, Gotchas #26-#28, and v3.0 Skill docs hygiene.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]

# Complete inventory of 106 unique tokens asserted across existing Velum Forge test suites
LEGACY_AGENTS_MD_TOKENS: tuple[str, ...] = (
    # test_universal_hard_surface_v25.py (34)
    "emit_local_density_transition",
    "dissolve_redundant_coplanar_loops",
    "preserve_bay_boundaries=True",
    "max_quad_aspect",
    "emit_cutout_concentric_bay_grid",
    "cap_concave_rail_profile_2quads",
    "add_welded_picatinny_rail_on_shell_y",
    "add_complex_solidify",
    "NON_MANIFOLD",
    "CONSTRAINTS",
    "build_even_thickness_hollow_shell_profile",
    "project_rim_ring_coplanar",
    "stepped_2tier",
    "MetalnessMap",
    "RoughnessMap",
    "consistent_rounded_cutout_2d",
    "offset_closed_poly_2d",
    "clamp_boss_radius_to_host_face",
    "snap_verts_to_bmesh_surface",
    "add_quad_curved_trigger",
    "add_quad_safety_selector",
    "intra-mesh-clipping-audit",
    "elongated-face-audit",
    "starburst-fan-audit",
    "shell-rim-alignment-audit",
    "redundant-loop-audit",
    "corner-fillet-audit",
    "boss-overhang-audit",
    "control-clipping-audit",
    "weapon-rig-separation-audit",
    "SafetySelector",
    "BoltCatch",
    "MagRelease",
    "TakedownPins",
    # test_v12_features.py Wave 1 (13)
    "contact_sheet_arch_audit.png",
    "arch_audit_sheet",
    "BACK",
    "-Y",
    "[REAR]",
    "add_rooftop_hvac_unit",
    "add_plinth",
    "build_parapet_coping",
    "audit_sectional_doors",
    "audit_door_openings",
    "audit_trim_and_opening_clearances",
    "audit_cad_sharp_creases",
    "_run_fast_zfighting_check",
    # test_v12_features.py Wave 2 (10)
    "audit_window_openings",
    "add_window_assembly",
    "add_curtain_wall",
    "add_cross_wall",
    "build_welded",
    "weld_wall_solids",
    "add_interior_wainscot",
    "add_interior_baseboard",
    "MACRO: WINDOW-WALL JAMB SEAMS",
    "MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION",
    # test_v12_features.py Wave 3 (14)
    "audit_frame_integrity",
    "frame-audit",
    "audit_site_ground_continuity",
    "site-ground-audit",
    "vf_vent_backed",
    "plenum",
    "vf_monolithic_frame=True",
    "_emit_cell_grid_bmesh",
    "s=0",
    "build_watertight_pavement_regions",
    "add_site_pavement_slab",
    "margin=None",
    "_audit_cladding_casing_gaps",
    "_audit_plinth_corner_miters",
    # test_v12_features.py Wave 4 (7)
    "add_portal_frame",
    "add_skylight",
    "weld_t_junctions_bmesh",
    "idx_baffle=0",
    "portal_frame",
    "non_manifold_edges",
    "Pass 3",
    # test_v12_features.py Wave 6 (3)
    "audit_per_island_normals_and_uvs",
    "audit_plumbing_and_fixtures",
    "prop_macro_count",
    # test_v21_retexture.py (4)
    "build_mcp_inspect_snippet",
    "build_mcp_live_reload_snippet",
    "create_roblox_safe_3d_text_rows",
    "compute_flush_text_z",
    # test_v22_monolithic_welding.py (9)
    "build_mitered_u_arch_surround_bmesh",
    "build_quad_extruded_threshold_bmesh",
    "extrude_quad_pad_pull_handle_bmesh",
    "snap_boundary_vertices_to_mesh_surface",
    "weld_mesh_islands_manifold",
    "audit_monolithic_welding",
    "audit_assembly_seam_gaps",
    "audit_datum_planarity_and_coplanar_seams",
    "audit_in_place_added_meshes",
    # test_v27_density_topology_and_3d_verify.py (12)
    "integrate_opengl_normal_to_height",
    "extract_3d_relief_guide",
    "load_depth_normal_guide",
    "solve_density_plan_closed_loop",
    "ComponentBudgetSpec",
    "resolve_assembly_mode",
    "seat_subpart_on_host_bmesh",
    "add_wrap_around_keeper_bmesh",
    "classify_intra_mesh_island_seating",
    "min_exterior_ring_segs",
    "starved_subpart_faceted",
    "normal-3d-form-audit",
)

# 14 canonical v3.0 Pillars 1-4 tokens pinned in AGENTS.md
V30_AGENTS_MD_TOKENS: tuple[str, ...] = (
    "verify-ref --fast",
    "spawn_3d_guide_cage_from_depth_normal",
    "extrude_welded_rim_flange_bmesh",
    "add_conformed_domed_disc_bmesh",
    "add_conformed_strap_bmesh",
    "cap_ring_coons_quad",
    "bridge_2to1_ring",
    "coupled_to",
    "audit_ugc_eye_sightlines",
    "calibrate-materials",
    "vflib.pbr_patterns",
    "pack_hero_weighted_atlas",
    "tag_faces_zone",
    "vf_zone_names",
)


class TestV30AgentsMdBudgetAndParity(unittest.TestCase):
    def _assert_utf8_lf_no_emoji(self, path: Path) -> str:
        raw = path.read_bytes()
        self.assertEqual(raw.count(b"\r"), 0, f"{path} must use strict LF line endings (0 CR bytes)")
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"{path} must not carry a UTF-8 BOM")
        txt = raw.decode("utf-8")
        hi = [ch for ch in txt if ord(ch) > 0xFFFF]
        self.assertEqual(len(hi), 0, f"{path} must contain 0 4-byte emojis, found {hi[:5]!r}")
        return txt

    def test_agents_md_soft_and_hard_budget_lf_hygiene_and_sha256_parity(self) -> None:
        root_md = REPO_ROOT / "AGENTS.md"
        plug_md = REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md"
        self.assertTrue(root_md.is_file())
        self.assertTrue(plug_md.is_file())

        b_root = root_md.read_bytes()
        b_plug = plug_md.read_bytes()
        self.assertEqual(
            hashlib.sha256(b_root).hexdigest(),
            hashlib.sha256(b_plug).hexdigest(),
            "AGENTS.md and plugins/velum-forge/rules/AGENTS.md must stay 100% SHA-256 byte-identical",
        )
        self._assert_utf8_lf_no_emoji(root_md)
        self._assert_utf8_lf_no_emoji(plug_md)

        # v3.0 soft budget < 20,000 B (and hard ceiling < 24,000 B)
        self.assertLess(len(b_root), 20000, f"AGENTS.md ({len(b_root)} B) must stay < 20,000 B soft ceiling")
        self.assertLess(len(b_root), 24000, f"AGENTS.md ({len(b_root)} B) must stay < 24,000 B hard ceiling")

        # Also check installed global copy when it points at this repo checkout
        global_plugin = Path.home() / ".gemini" / "config" / "plugins" / "velum-forge"
        global_root_marker = global_plugin / ".velum_forge_root"
        global_md = global_plugin / "rules" / "AGENTS.md"
        if global_root_marker.is_file() and global_md.is_file():
            try:
                linked_root = Path(global_root_marker.read_text(encoding="utf-8").strip()).resolve()
            except Exception:
                linked_root = None
            if linked_root == REPO_ROOT.resolve():
                self.assertEqual(
                    hashlib.sha256(global_md.read_bytes()).hexdigest(),
                    hashlib.sha256(b_root).hexdigest(),
                    "Installed ~/.gemini/config/plugins/velum-forge/rules/AGENTS.md is out of sync with repo AGENTS.md",
                )

    def test_agents_md_retains_all_106_legacy_and_14_v30_tokens(self) -> None:
        self.assertEqual(len(set(LEGACY_AGENTS_MD_TOKENS)), 106)
        self.assertEqual(len(set(V30_AGENTS_MD_TOKENS)), 14)
        self.assertEqual(len(set(LEGACY_AGENTS_MD_TOKENS) | set(V30_AGENTS_MD_TOKENS)), 120)

        txt = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        for tok in LEGACY_AGENTS_MD_TOKENS:
            self.assertIn(tok, txt, msg=f"AGENTS.md missing required legacy token: {tok!r}")
        for tok in V30_AGENTS_MD_TOKENS:
            self.assertIn(tok, txt, msg=f"AGENTS.md missing required v3.0 token: {tok!r}")
        # Additional critical v3.0 zone & context anchors
        for extra in ("vf_zone_id", "resolve_bake_context", "VELUM_FAST_GEOMETRY_ONLY=1"):
            self.assertIn(extra, txt, msg=f"AGENTS.md missing v3.0 anchor: {extra!r}")

    def test_gotchas_26_to_28_and_v30_skills_parity_and_hygiene(self) -> None:
        gotchas_p = REPO_ROOT / "docs" / "BLENDER_52_GOTCHAS.md"
        g_txt = self._assert_utf8_lf_no_emoji(gotchas_p)
        for tok in (
            "## 26.",
            "filter_size = 0.01",
            "vf_zone_id",
            "## 27.",
            "mat.use_nodes",
            "## 28.",
            "VELUM_FAST_GEOMETRY_ONLY=1",
            "_enforce_hardware_safe_cycles",
        ):
            self.assertIn(tok, g_txt, msg=f"BLENDER_52_GOTCHAS.md missing v3.0 token: {tok!r}")

        skill_checks = {
            "velum-3d-workflow": (
                "verify-ref --fast",
                "spawn_3d_guide_cage_from_depth_normal",
                "extrude_welded_rim_flange_bmesh",
                "calibrate-materials",
                "vflib.pbr_patterns",
                "pack_hero_weighted_atlas",
                "tag_faces_zone",
            ),
            "velum-ugc-accessories": (
                "verify-ref --fast",
                "extrude_welded_rim_flange_bmesh",
                "add_conformed_domed_disc_bmesh",
                "add_conformed_strap_bmesh",
                "audit_ugc_eye_sightlines",
                "pack_hero_weighted_atlas",
                "tag_faces_zone",
            ),
            "velum-pbr-bake-lods": (
                "calibrate-materials",
                "apply_pbr_calibration",
                "vflib.pbr_patterns",
                "pack_hero_weighted_atlas",
                "resolve_bake_context",
                "vf_zone_names",
                "VELUM_FAST_GEOMETRY_ONLY=1",
            ),
            "velum-in-place-retexture": (
                "verify-ref --fast",
                "source_blend_actual",
                "vflib.pbr_patterns",
                "preserve_existing_uv_layout=True",
                "isolation_strict=True",
                "tag_zones=False",
            ),
        }
        for skill_name, tokens in skill_checks.items():
            sp = REPO_ROOT / "plugins" / "velum-forge" / "skills" / skill_name / "SKILL.md"
            s_txt = self._assert_utf8_lf_no_emoji(sp)
            for tok in tokens:
                self.assertIn(tok, s_txt, msg=f"{skill_name}/SKILL.md missing v3.0 token: {tok!r}")


if __name__ == "__main__":
    unittest.main()
