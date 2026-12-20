"""Unit tests for Velum Forge v2.5 Universal Hard-Surface Topology, Snapping, Boss/Clipping/Rig Rules & QA Audits.

Verifies:
1. Root `AGENTS.md` and `plugins/velum-forge/rules/AGENTS.md` stay 100% SHA-256 byte-identical,
   strictly `< 24,000 B` (both disk and LF), and codify all v2.5 universal hard-surface rules & audits.
2. All 5 updated skills (`velum-3d-workflow`, `velum-weapons-firearms`, `velum-architecture-environments`,
   `velum-cad-brep`, `velum-organic-species`), `weapon-part-presets.md`, `weapon_part_presets.py`, and
   `velum_forge/genres/registry.py` document and wire the v2.5 universal rules & QA audits.
3. Pure-Python hard-surface geometry helpers in `vflib.quadflow`:
   - `offset_closed_poly_2d` (uniform concentric mitered 2D bezel offset)
   - `consistent_rounded_cutout_2d` (`rect_rounded`, `stadium` / M-LOK, and true VLTOR `keymod`)
   - `clamp_boss_radius_to_host_face` (universal boss-to-host containment clamp)
4. Pure-Python rigid hard-surface vs organic triangle classification in `vflib.integrity`:
   - `classify_planar_transition_tri` (allows clean flat-face transition tris on rigid hard-surface,
     rejects them on organic/deforming/SubD meshes, rejects slivers/high-aspect/curved tris).
5. Engine & QA wiring contracts across `quadflow.py`, `weapons.py`, `arch.py`, `integrity.py`,
   `qa_check.py`, and `qa_pipeline.py`.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import math
import sys
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_vflib_pure(mod_name: str, file_path: Path):
    """Import a `vflib` module in pure Python, stubbing Blender-only imports only if required."""
    spec = importlib.util.spec_from_file_location(mod_name, str(file_path))
    assert spec is not None and spec.loader is not None
    try:
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except ImportError:
        saved: dict[str, types.ModuleType | None] = {}
        stub_names = ("bpy", "bmesh", "mathutils", "mathutils.bvhtree", "mathutils.kdtree", "_vf_stub_pkg")
        for name in stub_names:
            saved[name] = sys.modules.get(name)
        try:
            bpy_stub = types.ModuleType("bpy")
            bmesh_stub = types.ModuleType("bmesh")
            mu_stub = types.ModuleType("mathutils")
            for cls_name in ("Vector", "Matrix", "Euler"):
                setattr(mu_stub, cls_name, type(cls_name, (), {}))
            bvh_stub = types.ModuleType("mathutils.bvhtree")
            setattr(bvh_stub, "BVHTree", type("BVHTree", (), {}))
            kd_stub = types.ModuleType("mathutils.kdtree")
            setattr(kd_stub, "KDTree", type("KDTree", (), {}))
            pkg_stub = types.ModuleType("_vf_stub_pkg")
            pkg_stub.__path__ = [str(file_path.parent)]  # type: ignore[attr-defined]
            for sub in ("core", "detail"):
                sub_mod = types.ModuleType(f"_vf_stub_pkg.{sub}")
                saved[f"_vf_stub_pkg.{sub}"] = sys.modules.get(f"_vf_stub_pkg.{sub}")
                sys.modules[f"_vf_stub_pkg.{sub}"] = sub_mod
                setattr(pkg_stub, sub, sub_mod)

            sys.modules["bpy"] = bpy_stub
            sys.modules["bmesh"] = bmesh_stub
            sys.modules["mathutils"] = mu_stub
            sys.modules["mathutils.bvhtree"] = bvh_stub
            sys.modules["mathutils.kdtree"] = kd_stub
            sys.modules["_vf_stub_pkg"] = pkg_stub

            pkg_mod_name = f"_vf_stub_pkg.{mod_name}"
            spec2 = importlib.util.spec_from_file_location(pkg_mod_name, str(file_path))
            assert spec2 is not None and spec2.loader is not None
            mod2 = importlib.util.module_from_spec(spec2)
            mod2.__package__ = "_vf_stub_pkg"
            spec2.loader.exec_module(mod2)
            return mod2
        finally:
            for name, orig in saved.items():
                if orig is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = orig


def _poly_signed_area(poly: list[tuple[float, float]]) -> float:
    area2 = 0.0
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        area2 += x0 * y1 - x1 * y0
    return 0.5 * area2


def _poly_turn_angles_deg(poly: list[tuple[float, float]]) -> list[float]:
    turns: list[float] = []
    n = len(poly)
    for i in range(n):
        a = poly[(i - 1) % n]
        b = poly[i]
        c = poly[(i + 1) % n]
        v1 = (b[0] - a[0], b[1] - a[1])
        v2 = (c[0] - b[0], c[1] - b[1])
        l1 = math.hypot(*v1)
        l2 = math.hypot(*v2)
        if l1 < 1e-12 or l2 < 1e-12:
            continue
        cos_t = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (l1 * l2)))
        turns.append(math.degrees(math.acos(cos_t)))
    return turns


from tests._source_helpers import (  # noqa: E402
    parse_vflib_func_args,
    parse_vflib_func_nodes,
    read_vflib_source,
)


def _parse_func_args(py_path: Path) -> dict[str, set[str]]:
    if py_path.parent.name == "vflib" and (py_path.parent / f"_{py_path.stem}").is_dir():
        return parse_vflib_func_args(REPO_ROOT, py_path.stem)
    tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
    out: dict[str, set[str]] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            args = {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
            out[node.name] = args
    return out


class TestUniversalHardSurfaceV25DocsAndPresets(unittest.TestCase):
    def test_agents_md_budget_sync_and_v25_tokens(self) -> None:
        root_md = REPO_ROOT / "AGENTS.md"
        plug_md = REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md"
        self.assertTrue(root_md.is_file())
        self.assertTrue(plug_md.is_file())

        b_root = root_md.read_bytes()
        b_plug = plug_md.read_bytes()
        self.assertEqual(
            hashlib.sha256(b_root).hexdigest(),
            hashlib.sha256(b_plug).hexdigest(),
            "AGENTS.md and plugins/velum-forge/rules/AGENTS.md must stay 100% byte-identical!",
        )
        self.assertLess(len(b_root), 24000, f"AGENTS.md on-disk bytes ({len(b_root)}) must be strictly < 24,000 B")
        lf_bytes = b_root.replace(b"\r\n", b"\n")
        self.assertLess(len(lf_bytes), 24000, f"AGENTS.md LF bytes ({len(lf_bytes)}) must be strictly < 24,000 B")

        txt = root_md.read_text(encoding="utf-8")
        for tok in (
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
        ):
            self.assertIn(tok, txt, msg=f"AGENTS.md missing required v2.5 token: {tok!r}")

    def test_all_five_skills_codify_v25_universal_hard_surface_rules(self) -> None:
        skills_dir = REPO_ROOT / "plugins" / "velum-forge" / "skills"

        wf_txt = (skills_dir / "velum-3d-workflow" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            "emit_local_density_transition",
            "dissolve_redundant_coplanar_loops",
            "consistent_rounded_cutout_2d",
            "offset_closed_poly_2d",
            "clamp_boss_radius_to_host_face",
            "snap_verts_to_bmesh_surface",
            "classify_planar_transition_tri",
            "redundant-loop-audit",
            "corner-fillet-audit",
            "boss-overhang-audit",
            "control-clipping-audit",
            "weapon-rig-separation-audit",
            "contact_sheet_topology.png",
        ):
            self.assertIn(tok, wf_txt, msg=f"velum-3d-workflow/SKILL.md missing {tok!r}")

        wp_txt = (skills_dir / "velum-weapons-firearms" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            "add_quad_curved_trigger",
            "add_quad_safety_selector",
            "dissolve_redundant_coplanar_loops",
            "consistent_rounded_cutout_2d",
            "clamp_boss_radius_to_host_face",
            "side_dent_depth",
            "KeyMod",
            "M-LOK",
            "SOCKET_Trigger",
            "SOCKET_SafetySelector",
            "redundant-loop-audit",
            "corner-fillet-audit",
            "boss-overhang-audit",
            "control-clipping-audit",
            "weapon-rig-separation-audit",
        ):
            self.assertIn(tok, wp_txt, msg=f"velum-weapons-firearms/SKILL.md missing {tok!r}")

        arch_txt = (skills_dir / "velum-architecture-environments" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            "clean_coplanar_loops=True",
            "consistent_rounded_cutout_2d",
            "snap_bridge_to_host_bmesh",
            "clamp_boss_radius_to_host_face",
            "redundant-loop-audit",
            "corner-fillet-audit",
            "boss-overhang-audit",
            "control-clipping-audit",
        ):
            self.assertIn(tok, arch_txt, msg=f"velum-architecture-environments/SKILL.md missing {tok!r}")

        cad_txt = (skills_dir / "velum-cad-brep" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            "consistent_rounded_cutout_2d",
            "clamp_boss_radius_to_host_face",
            "classify_planar_transition_tri",
            "corner-fillet-audit",
            "boss-overhang-audit",
            "vf_cad_brep",
        ):
            self.assertIn(tok, cad_txt, msg=f"velum-cad-brep/SKILL.md missing {tok!r}")

        org_txt = (skills_dir / "velum-organic-species" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            'vf_surface_type="organic"',
            "classify_planar_transition_tri",
            "dissolve_redundant_coplanar_loops",
            "quad_pct >= 70%",
        ):
            self.assertIn(tok, org_txt, msg=f"velum-organic-species/SKILL.md missing {tok!r}")

    def test_all_eight_skills_codify_v25_universal_mk116_and_berlin_tower_laws(self) -> None:
        skills_dir = REPO_ROOT / "plugins" / "velum-forge" / "skills"
        all_eight = (
            "velum-3d-workflow",
            "velum-weapons-firearms",
            "velum-architecture-environments",
            "velum-cad-brep",
            "velum-in-place-retexture",
            "velum-ugc-accessories",
            "velum-pbr-bake-lods",
            "velum-organic-species",
        )
        universal_tokens = (
            "emit_cutout_concentric_bay_grid",
            "cap_concave_rail_profile_2quads",
            "add_complex_solidify",
            "NON_MANIFOLD",
            "build_even_thickness_hollow_shell_profile",
            "project_rim_ring_coplanar",
            "stepped_2tier",
            "MetalnessMap",
            "RoughnessMap",
            "intra-mesh-clipping-audit",
            "elongated-face-audit",
            "starburst-fan-audit",
            "shell-rim-alignment-audit",
        )
        for skill_name in all_eight:
            txt = (skills_dir / skill_name / "SKILL.md").read_text(encoding="utf-8")
            for tok in universal_tokens:
                self.assertIn(tok, txt, msg=f"{skill_name}/SKILL.md missing universal v2.5 token {tok!r}")

        for skill_name in ("velum-3d-workflow", "velum-weapons-firearms"):
            txt = (skills_dir / skill_name / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("add_welded_picatinny_rail_on_shell_y", txt, msg=f"{skill_name}/SKILL.md missing welded rail token")

    def test_weapon_presets_and_genre_registry_v25_contracts(self) -> None:
        from velum_forge.genres import registry, weapon_part_presets as wpp

        self.assertEqual(len(wpp.WEAPON_PART_PRESETS), 12)

        def _blob(pid: str) -> str:
            p = wpp.WEAPON_PART_PRESETS[pid]
            return " ".join(
                (p.title, *p.reference_reading_rules, *p.topology_strategy, *p.recommended_primitives, *p.clearance_rules, *p.anti_pitfalls)
            )

        for pid, expected in (
            (
                "upper_receiver",
                (
                    "consistent_rounded_cutout_2d",
                    "dissolve_redundant_coplanar_loops",
                    "seal_front_bulkhead",
                    "control-clipping-audit",
                    "add_welded_picatinny_rail_on_shell_y",
                    "cap_concave_rail_profile_2quads",
                    "build_even_thickness_hollow_shell_profile",
                    "project_rim_ring_coplanar",
                    "add_complex_solidify",
                    "intra-mesh-clipping-audit",
                    "elongated-face-audit",
                    "shell-rim-alignment-audit",
                ),
            ),
            (
                "lower_receiver",
                (
                    "snap_verts_to_bmesh_surface",
                    "dissolve_redundant_coplanar_loops",
                    "integral trigger guard",
                    "weapon-rig-separation-audit",
                    "weld_mesh_islands_manifold",
                    "intra-mesh-clipping-audit",
                    "elongated-face-audit",
                ),
            ),
            (
                "handguard_forend",
                (
                    "keymod",
                    "M-LOK",
                    "consistent_rounded_cutout_2d",
                    "dissolve_redundant_coplanar_loops",
                    "corner-fillet-audit",
                    "emit_cutout_concentric_bay_grid",
                    "build_even_thickness_hollow_shell_profile",
                    "project_rim_ring_coplanar",
                    "add_welded_picatinny_rail_on_shell_y",
                    "cap_concave_rail_profile_2quads",
                    "starburst-fan-audit",
                    "shell-rim-alignment-audit",
                    "intra-mesh-clipping-audit",
                ),
            ),
            (
                "optic_and_mount",
                (
                    "build_even_thickness_hollow_shell_profile",
                    "project_rim_ring_coplanar",
                    "shell-rim-alignment-audit",
                    "intra-mesh-clipping-audit",
                ),
            ),
            ("pistol_grip_and_foregrip", ("side_dent_depth", "bilateral", "organic")),
            (
                "stock_and_brace",
                (
                    "clamp_boss_radius_to_host_face",
                    "boss-overhang-audit",
                    "dissolve_redundant_coplanar_loops",
                    "elongated-face-audit",
                    "intra-mesh-clipping-audit",
                    "weld_mesh_islands_manifold",
                ),
            ),
            (
                "controls_and_hardware",
                (
                    "add_quad_curved_trigger",
                    "add_quad_safety_selector",
                    "weapon-rig-separation-audit",
                    "control-clipping-audit",
                    "vf_through_axle=True",
                    "intra-mesh-clipping-audit",
                    "weld_mesh_islands_manifold",
                ),
            ),
        ):
            txt = _blob(pid)
            for tok in expected:
                self.assertIn(tok, txt, msg=f"weapon_part_presets[{pid!r}] missing {tok!r}")

        ref_md = (
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-weapons-firearms" / "references" / "weapon-part-presets.md"
        ).read_text(encoding="utf-8")
        for tok in (
            "add_quad_curved_trigger",
            "add_quad_safety_selector",
            "clamp_boss_radius_to_host_face",
            "consistent_rounded_cutout_2d",
            "dissolve_redundant_coplanar_loops",
            "emit_cutout_concentric_bay_grid",
            "cap_concave_rail_profile_2quads",
            "add_welded_picatinny_rail_on_shell_y",
            "build_even_thickness_hollow_shell_profile",
            "project_rim_ring_coplanar",
            "add_complex_solidify",
            "side_dent_depth",
            "KeyMod",
            "M-LOK",
            "boss-overhang-audit",
            "weapon-rig-separation-audit",
            "intra-mesh-clipping-audit",
            "elongated-face-audit",
            "starburst-fan-audit",
            "shell-rim-alignment-audit",
        ):
            self.assertIn(tok, ref_md, msg=f"weapon-part-presets.md missing {tok!r}")

        # Verify genre registry audit wiring across weapon, building, and cad
        for sub in ("smg_pdw", "rifle_carbine", "pistol_handgun", "shotgun_heavy"):
            audits = registry.GENRE_REGISTRY["weapon"][sub].enabled_audits
            for a in (
                "redundant-loop-audit",
                "corner-fillet-audit",
                "boss-overhang-audit",
                "control-clipping-audit",
                "weapon-rig-separation-audit",
                "pairwise-clipping",
            ):
                self.assertIn(a, audits, msg=f"weapon/{sub} missing audit {a!r}")

        for sub in ("commercial_retail", "industrial_bay"):
            audits = registry.GENRE_REGISTRY["building"][sub].enabled_audits
            for a in ("redundant-loop-audit", "corner-fillet-audit", "boss-overhang-audit", "control-clipping-audit"):
                self.assertIn(a, audits, msg=f"building/{sub} missing audit {a!r}")

        for sub in ("mechanical_hardware", "automotive_parts", "precision_instruments"):
            audits = registry.GENRE_REGISTRY["cad"][sub].enabled_audits
            for a in ("redundant-loop-audit", "corner-fillet-audit", "boss-overhang-audit", "control-clipping-audit"):
                self.assertIn(a, audits, msg=f"cad/{sub} missing audit {a!r}")


class TestUniversalHardSurfaceV25GeometryAndQAContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.quadflow = _load_vflib_pure("vf_quadflow_v25", REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py")
        cls.integrity = _load_vflib_pure("vf_integrity_v25", REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py")

    def test_genre_registry_wires_four_universal_v25_audits_across_all_genres(self) -> None:
        from velum_forge.genres import registry

        required = (
            "intra-mesh-clipping-audit",
            "elongated-face-audit",
            "starburst-fan-audit",
            "shell-rim-alignment-audit",
        )
        self.assertTrue(registry.GENRE_REGISTRY)
        checked = 0
        for kind, sub_map in registry.GENRE_REGISTRY.items():
            self.assertTrue(sub_map, msg=f"Empty subcategory map for kind={kind!r}")
            for sub, entry in sub_map.items():
                checked += 1
                for audit_key in required:
                    self.assertIn(
                        audit_key,
                        entry.enabled_audits,
                        msg=f"registry.GENRE_REGISTRY[{kind!r}][{sub!r}] missing universal audit {audit_key!r}",
                    )
        self.assertGreaterEqual(checked, 25)

    def test_quadflow_offset_closed_poly_2d_uniform_concentric_bezel(self) -> None:
        rect = [(0.0, 0.0), (0.044, 0.0), (0.044, 0.016), (0.0, 0.016)]
        delta = 0.0020
        out = self.quadflow.offset_closed_poly_2d(rect, delta, miter_limit=2.5)
        self.assertEqual(len(out), len(rect))
        us = [p[0] for p in out]
        vs = [p[1] for p in out]
        self.assertAlmostEqual(min(us), -delta, places=5)
        self.assertAlmostEqual(max(us), 0.044 + delta, places=5)
        self.assertAlmostEqual(min(vs), -delta, places=5)
        self.assertAlmostEqual(max(vs), 0.016 + delta, places=5)
        self.assertGreater(abs(_poly_signed_area(out)), abs(_poly_signed_area(rect)))

        inset = self.quadflow.offset_closed_poly_2d(rect, -0.0015, miter_limit=2.5)
        self.assertEqual(len(inset), len(rect))
        self.assertLess(abs(_poly_signed_area(inset)), abs(_poly_signed_area(rect)))
        self.assertAlmostEqual(min(p[0] for p in inset), 0.0015, places=5)
        self.assertAlmostEqual(max(p[1] for p in inset), 0.016 - 0.0015, places=5)

    def test_quadflow_consistent_rounded_cutout_2d_rect_stadium_keymod(self) -> None:
        # 1. Rounded billet ejection port (44 x 16 mm, R=3.2 mm, auto corner_segs for sharp_deg=28)
        port = self.quadflow.consistent_rounded_cutout_2d(
            0.0, 0.044, -0.008, 0.008, 0.0032, corner_segs=None, sharp_deg=28.0, style="rect_rounded"
        )
        self.assertGreaterEqual(len(port), 16)
        self.assertAlmostEqual(min(p[0] for p in port), 0.0, places=4)
        self.assertAlmostEqual(max(p[0] for p in port), 0.044, places=4)
        self.assertAlmostEqual(min(p[1] for p in port), -0.008, places=4)
        self.assertAlmostEqual(max(p[1] for p in port), 0.008, places=4)
        turns = _poly_turn_angles_deg(port)
        self.assertTrue(turns)
        self.assertLessEqual(max(turns), 28.5, f"Rounded cutout turn angle {max(turns):.1f} deg exceeded sharp_deg!")

        # Verify concentric outer bezel offset preserves point count and expands cleanly
        bezel = self.quadflow.offset_closed_poly_2d(port, 0.0018)
        self.assertEqual(len(bezel), len(port))
        self.assertGreater(abs(_poly_signed_area(bezel)), abs(_poly_signed_area(port)))

        # 2. Magpul M-LOK / stadium slot (28 x 7 mm, R=2.38 mm)
        stadium = self.quadflow.consistent_rounded_cutout_2d(
            0.0, 0.028, -0.0035, 0.0035, 0.00238, corner_segs=4, sharp_deg=28.0, style="stadium"
        )
        self.assertGreaterEqual(len(stadium), 16)
        self.assertAlmostEqual(max(p[0] for p in stadium) - min(p[0] for p in stadium), 0.028, places=4)
        self.assertAlmostEqual(max(p[1] for p in stadium) - min(p[1] for p in stadium), 0.007, places=4)
        self.assertLessEqual(max(_poly_turn_angles_deg(stadium)), 32.0)

        # 3. True VLTOR KeyMod keyhole (big circle Ø9.6 mm + narrow slot 5.94 mm + R=2.97 mm semicircular tail)
        km = self.quadflow.consistent_rounded_cutout_2d(
            0.0, 0.0145, -0.0048, 0.0048, 0.00297,
            style="keymod", keymod_big_r=0.0048, keymod_slot_w=0.00594,
        )
        self.assertGreaterEqual(len(km), 16)
        u_min = min(p[0] for p in km)
        u_max = max(p[0] for p in km)
        u_span = u_max - u_min
        v_span_total = max(p[1] for p in km) - min(p[1] for p in km)
        self.assertGreaterEqual(v_span_total, 2.0 * 0.0048 * 0.90)
        # Asymmetric keyhole check: big circular end must be noticeably wider than narrow slot end!
        left_vs = [p[1] for p in km if p[0] <= u_min + 0.35 * u_span]
        right_vs = [p[1] for p in km if p[0] >= u_max - 0.35 * u_span]
        self.assertTrue(left_vs and right_vs)
        span_left = max(left_vs) - min(left_vs)
        span_right = max(right_vs) - min(right_vs)
        self.assertGreater(
            max(span_left, span_right) - min(span_left, span_right),
            0.0020,
            "KeyMod polygon must have a distinct wide circular lobe (~9.6 mm) and narrower slot (~5.94 mm)!",
        )

    def test_quadflow_clamp_boss_radius_to_host_face_containment(self) -> None:
        # CMP9 stock adapter flat rear face: 33.6 x 41.6 mm, requested R=18.2 mm -> clamped to 16.1 mm
        r_clamped = self.quadflow.clamp_boss_radius_to_host_face(0.0336, 0.0416, 0.0182, edge_margin_m=0.0007)
        self.assertAlmostEqual(r_clamped, 0.0161, places=5)
        self.assertLessEqual(2.0 * r_clamped, 0.0336 - 2.0 * 0.0007 + 1e-9)

        # Already fits strictly inside -> unchanged
        r_ok = self.quadflow.clamp_boss_radius_to_host_face(0.0336, 0.0416, 0.0120, edge_margin_m=0.0007)
        self.assertAlmostEqual(r_ok, 0.0120, places=6)

        # Off-center boss respects nearest host edge
        r_off = self.quadflow.clamp_boss_radius_to_host_face(
            0.0336, 0.0416, 0.0160, edge_margin_m=0.0007, offset_u=0.0040, offset_v=0.0
        )
        self.assertAlmostEqual(r_off, 0.0121, places=5)
        self.assertLessEqual(0.0040 + r_off, 0.0336 * 0.5 - 0.0007 + 1e-9)

    def test_integrity_classify_planar_transition_tri_rigid_vs_organic(self) -> None:
        fn = self.integrity.classify_planar_transition_tri

        # Clean flat-face transition tri (coplanar flat wall + 90-deg crisp edge) on rigid hard-surface -> ALLOWED
        self.assertTrue(fn(35.0, 2.2, [0.0, 0.5, 90.0], is_rigid_hard_surface=True))
        self.assertTrue(fn(15.0, 8.0, [2.0, 60.0, 0.0], is_rigid_hard_surface=True))

        # Identical triangle on organic/deforming/SubD mesh -> REJECTED
        self.assertFalse(fn(35.0, 2.2, [0.0, 0.5, 90.0], is_rigid_hard_surface=False))

        # Bad flat slivers (angle < 15 deg or aspect > 8) -> REJECTED even on rigid hard-surface
        self.assertFalse(fn(12.0, 3.0, [0.0, 0.0, 90.0], is_rigid_hard_surface=True))
        self.assertFalse(fn(25.0, 9.5, [0.0, 0.0, 0.0], is_rigid_hard_surface=True))

        # Curved-surface triangle (dihedral between 2 deg and 60 deg) -> REJECTED
        self.assertFalse(fn(40.0, 1.8, [0.0, 18.0, 0.0], is_rigid_hard_surface=True))

    def test_quadflow_even_thickness_hollow_shell_and_coplanar_rim_projection(self) -> None:
        # Chamfered octagonal handguard cross-section (vertical flanks, horizontal decks, 45-deg chamfers)
        hw = 0.0190
        hh = 0.0250
        ch = 0.0075
        outer_oct = [
            (-hw + ch, -hh),
            (hw - ch, -hh),
            (hw, -hh + ch),
            (hw, hh - ch),
            (hw - ch, hh),
            (-hw + ch, hh),
            (-hw, hh - ch),
            (-hw, -hh + ch),
        ]
        wall_t = 0.0034
        inner_oct = self.quadflow.build_even_thickness_hollow_shell_profile(outer_oct, wall_t, miter_limit=2.5)
        self.assertEqual(len(inner_oct), len(outer_oct))
        self.assertLess(abs(_poly_signed_area(inner_oct)), abs(_poly_signed_area(outer_oct)))

        # Verify exact uniform perpendicular wall thickness across ALL 8 edges (incl. 45-deg chamfers — zero sqrt(2) error!)
        per_edge_t: list[float] = []
        n = len(outer_oct)
        for i in range(n):
            ax, az = outer_oct[i]
            bx, bz = outer_oct[(i + 1) % n]
            ex, ez = bx - ax, bz - az
            elen = math.hypot(ex, ez)
            self.assertGreater(elen, 1e-6)
            ix0, iz0 = inner_oct[i]
            ix1, iz1 = inner_oct[(i + 1) % n]
            mx, mz = 0.5 * (ix0 + ix1), 0.5 * (iz0 + iz1)
            # Perpendicular distance from inner edge midpoint to outer edge line
            dist = abs((mx - ax) * ez - (mz - az) * ex) / elen
            per_edge_t.append(dist)
            self.assertAlmostEqual(dist, wall_t, places=5, msg=f"Edge {i} perpendicular thickness drifted: {dist:.6f} vs {wall_t}")
        self.assertLessEqual(max(per_edge_t) / min(per_edge_t), 1.005)

        # Coplanar rim projection: Case A — flat transverse plane Y = 0.196 m
        y_plane = 0.1960
        outer_3d = [(x, y_plane, z) for (x, z) in outer_oct]
        skewed_inner_3d = [(x, y_plane + 0.0020 + 0.0005 * (i % 3), z) for i, (x, z) in enumerate(inner_oct)]
        proj_flat = self.quadflow.project_rim_ring_coplanar(
            outer_3d, skewed_inner_3d, (0.0, y_plane, 0.0), (0.0, 1.0, 0.0)
        )
        self.assertEqual(len(proj_flat), len(inner_oct))
        for p, orig_i in zip(proj_flat, inner_oct):
            self.assertAlmostEqual(p[1] - y_plane, 0.0, places=6)
            self.assertAlmostEqual(p[0], orig_i[0], places=5)
            self.assertAlmostEqual(p[2], orig_i[1], places=5)

        # Coplanar rim projection: Case B — angled 45-deg front chin cutback plane
        inv_s2 = math.sqrt(0.5)
        plane_origin = (0.0, 0.3800, 0.0)
        plane_normal = (0.0, inv_s2, -inv_s2)
        outer_cut = [(x, 0.3800 + z, z) for (x, z) in outer_oct]
        inner_skew = [(x, 0.3720 + 0.5 * z, z) for (x, z) in inner_oct]
        proj_cut = self.quadflow.project_rim_ring_coplanar(outer_cut, inner_skew, plane_origin, plane_normal)
        self.assertEqual(len(proj_cut), len(inner_oct))
        for p in proj_cut:
            plane_dist = abs(
                (p[0] - plane_origin[0]) * plane_normal[0]
                + (p[1] - plane_origin[1]) * plane_normal[1]
                + (p[2] - plane_origin[2]) * plane_normal[2]
            )
            self.assertAlmostEqual(plane_dist, 0.0, places=6, msg=f"Projected rim point {p} off angled plane by {plane_dist:.6f} m")

    def test_integrity_classify_elongated_flat_face(self) -> None:
        fn = self.integrity.classify_elongated_flat_face

        # Elongated coplanar flat quad (AR > 10) -> FLAGGED
        self.assertTrue(fn(18.5, 45.0, 4, True))
        self.assertTrue(fn(10.5, 89.0, 4, True))
        # Acute skewed coplanar flat quad (< 22 deg) -> FLAGGED even at moderate AR
        self.assertTrue(fn(4.0, 18.0, 4, True))
        # Acute coplanar flat tri (< 15 deg) -> FLAGGED
        self.assertTrue(fn(5.0, 12.0, 3, True))

        # Clean bulk flat quads & clean flat transition tris -> PASS
        self.assertFalse(fn(2.5, 88.0, 4, True))
        self.assertFalse(fn(8.0, 45.0, 4, True))
        self.assertFalse(fn(3.0, 35.0, 3, True))

        # Exempts bevel strips & standalone trim without coplanar long edges -> PASS
        self.assertFalse(fn(25.0, 10.0, 4, True, is_bevel_strip=True))
        self.assertFalse(fn(30.0, 12.0, 4, False))

    def test_integrity_classify_starburst_vertex(self) -> None:
        fn = self.integrity.classify_starburst_vertex

        # Valence >= 7 with >= 4 incident tris -> FLAGGED
        self.assertTrue(fn(7, 4))
        self.assertTrue(fn(11, 6))
        # Flat cutout perimeter vertex with valence > 7 -> FLAGGED even with 0 tris
        self.assertTrue(fn(8, 0, is_cutout_perimeter=True))
        self.assertTrue(fn(10, 2, is_cutout_perimeter=True))

        # Clean mk116 cutout rim (v4, 0 tris) & offset v5 holding-ring pole -> PASS
        self.assertFalse(fn(4, 0, is_cutout_perimeter=True))
        self.assertFalse(fn(5, 0, is_cutout_perimeter=True))
        self.assertFalse(fn(6, 2))
        self.assertFalse(fn(7, 2))

        # Exempts circular cap centers -> PASS
        self.assertFalse(fn(24, 24, is_circular_cap_center=True))
        self.assertFalse(fn(16, 16, True, is_cutout_perimeter=True))

    def test_integrity_classify_shell_rim_alignment(self) -> None:
        fn = self.integrity.classify_shell_rim_alignment

        # Clean Complex Solidify (NON_MANIFOLD) + flat rim + uniform wall -> []
        self.assertEqual(fn(0.5, 1.02, solidify_mode="NON_MANIFOLD", has_angled_corners=True), [])
        self.assertEqual(fn(0.0, 1.00, solidify_mode=None), [])

        # SIMPLE Solidify on angled shell -> "simple_solidify"
        tags_simple = fn(0.5, 1.05, solidify_mode="SIMPLE", has_angled_corners=True)
        self.assertIn("simple_solidify", tags_simple)
        self.assertNotIn("simple_solidify", fn(0.5, 1.05, solidify_mode="SIMPLE", has_angled_corners=False))

        # Tilted hollow shell rim (> 6 deg) -> "rim_tilt"
        self.assertIn("rim_tilt", fn(12.5, 1.05, solidify_mode=None))
        # Uneven wall thickness ratio (> 1.65) -> "wall_thickness_ratio"
        self.assertIn("wall_thickness_ratio", fn(1.0, 2.40, solidify_mode=None))

        # All 3 defects simultaneously
        all_tags = fn(15.0, 2.80, solidify_mode="SIMPLE", has_angled_corners=True)
        self.assertEqual(set(all_tags), {"simple_solidify", "rim_tilt", "wall_thickness_ratio"})

    def test_engine_and_qa_v25_signatures_and_audit_wiring(self) -> None:
        qf_funcs = _parse_func_args(REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py")
        for name in (
            "emit_local_density_transition",
            "dissolve_redundant_coplanar_loops",
            "emit_cutout_concentric_bay_grid",
            "add_complex_solidify",
            "build_even_thickness_hollow_shell_profile",
            "project_rim_ring_coplanar",
            "cap_concave_rail_profile_2quads",
            "offset_closed_poly_2d",
            "consistent_rounded_cutout_2d",
            "clamp_boss_radius_to_host_face",
            "snap_verts_to_bmesh_surface",
        ):
            self.assertIn(name, qf_funcs, msg=f"vflib/quadflow.py missing {name}")
        for p in ("max_quad_aspect", "min_quad_angle_deg", "preserve_bay_boundaries", "max_boundary_valence", "max_incident_tris"):
            self.assertIn(p, qf_funcs["dissolve_redundant_coplanar_loops"], msg=f"dissolve_redundant_coplanar_loops missing {p}")

        geo_funcs = _parse_func_args(REPO_ROOT / "engine" / "blender" / "vflib" / "geo.py")
        for p in ("mode", "thickness_mode", "boundary"):
            self.assertIn(p, geo_funcs["add_solidify"], msg=f"vflib/geo.py add_solidify missing {p}")

        wp_funcs = _parse_func_args(REPO_ROOT / "engine" / "blender" / "vflib" / "weapons.py")
        self.assertIn("add_quad_curved_trigger", wp_funcs)
        self.assertIn("add_quad_safety_selector", wp_funcs)
        self.assertIn("add_welded_picatinny_rail_on_shell_y", wp_funcs)
        for p in ("local_loop_termination", "dissolve_flat_loops", "preserve_bay_loops", "max_quad_aspect"):
            self.assertIn(p, wp_funcs["add_quad_milled_wall_yz"])
            self.assertIn(p, wp_funcs["add_quad_sculpted_milled_shell_y"])
        for p in ("monolithic_lugs", "two_quad_end_caps"):
            self.assertIn(p, wp_funcs["add_quad_picatinny_rail_y"])
        for p in ("seal_front_bulkhead", "seal_rear_bulkhead", "front_bore_r"):
            self.assertIn(p, wp_funcs["add_quad_sculpted_milled_shell_y"])
        for p in (
            "slot_corner_radius",
            "slot_corner_segs",
            "slot_style",
            "dissolve_flat_loops",
            "use_concentric_bay_grid",
            "even_wall_offset",
            "coplanar_end_rims",
        ):
            self.assertIn(p, wp_funcs["add_perforated_octagonal_handguard"])
        for p in ("side_dent_depth", "side_dent_z_frac", "palm_swell_depth"):
            self.assertIn(p, wp_funcs["add_quad_ergonomic_grip"])
        for p in ("surface_type", "pivot_world"):
            self.assertIn(p, wp_funcs["finalize_quad_weapon_part"])

        arch_funcs = _parse_func_args(REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py")
        self.assertIn("snap_bridge_to_host_bmesh", arch_funcs)
        self.assertIn("clean_coplanar_loops", arch_funcs["_emit_cell_grid_bmesh"])
        self.assertIn("clean_coplanar_loops", arch_funcs["finalize_hard_surface"])

        int_funcs = _parse_func_args(REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py")
        for name in (
            "classify_planar_transition_tri",
            "classify_elongated_flat_face",
            "classify_starburst_vertex",
            "classify_shell_rim_alignment",
            "audit_intra_mesh_clipping",
            "audit_elongated_wrapped_faces",
            "audit_flat_starburst_fans",
            "audit_shell_rim_alignment_and_solidify",
            "audit_redundant_coplanar_loops",
            "audit_corner_fillet_consistency",
            "audit_boss_host_containment",
            "audit_control_housing_clipping_and_stray_islands",
            "audit_weapon_riggable_control_separation",
        ):
            self.assertIn(name, int_funcs, msg=f"vflib/integrity.py missing {name}")

        qa_path = REPO_ROOT / "engine" / "blender" / "qa_check.py"
        qa_funcs = _parse_func_args(qa_path)
        self.assertIn("asset_kind", qa_funcs["run"])
        self.assertIn("subcategory", qa_funcs["run"])
        self.assertIn("include_hidden", qa_funcs["run"])
        qa_src = qa_path.read_text(encoding="utf-8")
        for key in (
            "intra-mesh-clipping-audit",
            "elongated-face-audit",
            "starburst-fan-audit",
            "shell-rim-alignment-audit",
            "redundant-loop-audit",
            "corner-fillet-audit",
            "boss-overhang-audit",
            "control-clipping-audit",
            "weapon-rig-separation-audit",
            "pairwise-clipping",
        ):
            self.assertIn(key, qa_src, msg=f"qa_check.py missing audit wiring {key!r}")

        pipe_src = (REPO_ROOT / "engine" / "blender" / "qa_pipeline.py").read_text(encoding="utf-8")
        self.assertIn("asset_kind=", pipe_src)
        self.assertIn("subcategory=", pipe_src)
        self.assertIn("ORTHO BACKLIT SEAM AUDIT", pipe_src)
        self.assertIn("UNDERSIDE SEAM CLAY MACRO", pipe_src)

    def test_cross_genre_builders_v25_parity_contracts(self) -> None:
        """Regression contract verifying arch, doors, props, quadflow furniture & ugc v2.5 0E/0W fixes."""
        qf_path = REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py"
        qf_funcs = _parse_func_args(qf_path)
        self.assertIn("subdivide_elongated_coplanar_quads", qf_funcs)
        for p in ("max_quad_aspect", "coplanar_deg", "max_cuts_per_edge", "max_passes"):
            self.assertIn(p, qf_funcs["subdivide_elongated_coplanar_quads"])
        qf_src = read_vflib_source(REPO_ROOT, "quadflow")
        # Non-ngon cylinder/spline caps & clean flush-seated furniture builders
        self.assertIn("brass_foot_prof", qf_src)
        self.assertIn("segs=(10, 2, 2)", qf_src)

        arch_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py").read_text(encoding="utf-8")
        self.assertIn("subdivide_elongated_coplanar_quads(", arch_src)
        # All orthogonal/curvilinear frame builders enable clean_coplanar_loops=True while keeping default False for pad grids
        self.assertGreaterEqual(arch_src.count("clean_coplanar_loops=True"), 6)
        self.assertIn("def _step_trim_at(", arch_src)
        self.assertIn("elif n_prof == 6:", arch_src)

        doors_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "doors.py").read_text(encoding="utf-8")
        self.assertIn("clean_coplanar_loops=True", doors_src)
        self.assertIn('track_ob["vf_arch_role"] = "bay_door_track"', doors_src)
        self.assertIn("triangulate=False", doors_src)

        props_funcs = _parse_func_args(REPO_ROOT / "engine" / "blender" / "vflib" / "props.py")
        self.assertIn("_cap_ring8_clean", props_funcs)
        self.assertIn("_cap_ring_quads_oval", props_funcs)

        ugc_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "ugc.py").read_text(encoding="utf-8")
        self.assertIn("Project open end rim strictly coplanar", ugc_src)
        self.assertIn("Coons-patch", ugc_src)
        self.assertIn("6-point loop", ugc_src)

    def test_universal_cylinder_twist_and_zero_twist_boss_contracts(self) -> None:
        """Verify universal zero-twist circular boss extruders, cylinder-twist QA audit,
        32-slice mating-profile continuity, and expanded structural monolithic-weld coverage.
        """
        qf_path = REPO_ROOT / "engine" / "blender" / "vflib" / "quadflow.py"
        qf_funcs = _parse_func_args(qf_path)
        self.assertIn("extrude_circular_boss_from_planar_loop", qf_funcs)
        self.assertIn("extrude_circular_boss_from_curved_grid", qf_funcs)
        for p in ("host_faces", "center", "axis_u", "axis_v", "axis_n", "profile_rd", "segs"):
            self.assertIn(p, qf_funcs["extrude_circular_boss_from_planar_loop"])
        for p in ("patch_faces", "center", "axis_u", "axis_v", "axis_n", "profile_rd"):
            self.assertIn(p, qf_funcs["extrude_circular_boss_from_curved_grid"])

        int_path = REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py"
        int_funcs = _parse_func_args(int_path)
        self.assertIn("classify_cylinder_twist_and_warp", int_funcs)
        self.assertIn("audit_cylinder_twist_and_circularity", int_funcs)
        int_src = read_vflib_source(REPO_ROOT, "integrity")
        self.assertIn("contour_slices: int = 32", int_src)
        self.assertIn("max_contour_step_m: float = 0.0008", int_src)
        self.assertIn("vf_max_islands", int_src)

        qa_src = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        self.assertIn("cylinder-twist-audit", qa_src)
        self.assertIn("audit_cylinder_twist_and_circularity", qa_src)

        # Pure-Python unit check of `classify_cylinder_twist_and_warp`
        _, fn_node = parse_vflib_func_nodes(REPO_ROOT, "integrity")["classify_cylinder_twist_and_warp"]
        ns: dict[str, object] = {}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "<integrity>", "exec"), ns)
        classify = ns["classify_cylinder_twist_and_warp"]
        self.assertEqual(classify(12.0, 5.0, 1.05), [])
        self.assertIn("warped_quad", classify(42.0, 5.0, 1.05))
        self.assertIn("cylinder_axial_twist", classify(12.0, 31.8, 1.05))
        self.assertIn("clustered_ring_angles", classify(12.0, 5.0, 7.09))


if __name__ == "__main__":
    unittest.main()
