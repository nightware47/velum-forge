"""Velum Forge v3.1 Interior Host-Shell Topology, Curved Sweeps, Thin Architectural Glass & Retexture Safety Tests.

Covers:
  1. Pure-Python unit checks:
     - `vflib.retexture.resolve_substance_tex_paths` & `wire_substance_pbr_material` case-insensitive
       alias resolution (`BaseColor`/`ColorMap`/`color`/`albedo`, `Metallic`/`MetalnessMap`/`metalness`,
       `Roughness`/`RoughnessMap`/`roughness`, `Normal`/`NormalMap`/`normal`,
       `Displacement`/`Height`/`HeightMap`/`displacement`) + `strict=True` raising `ValueError` on
       unrecognized keys or missing files.
     - `vflib.retexture.isolate_collection_for_render` mock scene/collection test proving target
       chain un-exclusion, sibling `hide_render=True`, and 100% restoration on normal exit & exception.
     - Gotchas #29-#30, `V30_API_CHEATSHEET.md`, `AGENTS.md`, and SKILL.md contract tokens.
  2. Live headless Blender 5.x verification via `vforge run` (`VELUM_FAST_GEOMETRY_ONLY=1`):
     - `retexture.wire_substance_pbr_material` wiring real PNGs via aliases (`ColorMap`, `MetalnessMap`,
       `RoughnessMap`, `NormalMap`, `Height`) + `strict=True` raising `ValueError` inside Blender.
     - `retexture.isolate_collection_for_render` isolating a target collection in Blender while hiding
       a sibling backup collection (`BackupCol`) and restoring 100% of `LayerCollection.exclude`,
       `hide_viewport`, and `hide_render` on exit.
     - `mats.build_architectural_glass_material` node-graph contract (uses `LAYER_WEIGHT` not `FRESNEL`,
       has `MAXIMUM` + `MINIMUM` reflection clamps, `MIX_SHADER` Transparent+Glossy, and `LIGHT_PATH`
       `Is Shadow Ray` bypass).
     - `arch.survey_cylindrical_shell_envelope` on a piecewise-linear ribbed cone+cylinder host shell
       (verifies `r_in_min/max`, `r_out_min/max`, `r_safe_hide_inner_spikes`, `r_safe_max_no_exterior_poke`,
       detected `slope_knees`, and detected `meridian_rib_peaks`).
     - `arch.add_swept_profile_arc_bmesh`, `arch.add_fluted_tambour_arc_bmesh`,
       `quadflow.add_molded_shell_chair_bmesh`, and `quadflow.add_curved_back_barstool_bmesh`
       (0 ngons, 0 open boundary edges, 0 non-manifold edges, outward signed volume > 0, chair grounded
       at `Z == 0.0`, zero cushion-through-shell poke-through, and passes `integrity.audit_arch_anti_voxel`).
     - `integrity.audit_interior_shell_containment` & `integrity.audit_shaft_enclosure_clearances`
       (both clean PASS and deliberate poke-through FAIL cases!).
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

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_retexture_mod():
    p = REPO_ROOT / "engine" / "blender" / "vflib" / "retexture.py"
    spec = importlib.util.spec_from_file_location("vflib_retexture_v31_test", str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _vforge_cmd(*args: str) -> list[str]:
    exe = REPO_ROOT / ".venv" / "Scripts" / "vforge.exe"
    if exe.is_file():
        return [str(exe), *args]
    return [sys.executable, "-m", "velum_forge.cli", *args]


retex = _load_retexture_mod()


class _MockCol:
    def __init__(self, name: str, *, hide_viewport: bool = False, hide_render: bool = False):
        self.name = name
        self.hide_viewport = hide_viewport
        self.hide_render = hide_render
        self.children: list[_MockCol] = []


class _MockLayerCol:
    def __init__(self, col: _MockCol, *, exclude: bool = False, hide_viewport: bool = False):
        self.collection = col
        self.exclude = exclude
        self.hide_viewport = hide_viewport
        self.children: list[_MockLayerCol] = []


class _MockViewLayer:
    def __init__(self, root_lc: _MockLayerCol):
        self.layer_collection = root_lc
        self.updates = 0

    def update(self) -> None:
        self.updates += 1


class _MockScene:
    def __init__(self, root_col: _MockCol, root_lc: _MockLayerCol):
        self.name = "MockScene"
        self.collection = root_col
        self.view_layers = [_MockViewLayer(root_lc)]


class TestV31InteriorTopologyAndGlass(unittest.TestCase):
    def test_wire_substance_alias_resolution_and_strict_guard_pure_python(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            f_col = root / "Mat_ColorMap.png"
            f_met = root / "Mat_MetalnessMap.png"
            f_rgh = root / "Mat_RoughnessMap.png"
            f_nrm = root / "Mat_NormalMap.png"
            f_hgt = root / "Mat_Height.png"
            for f in (f_col, f_met, f_rgh, f_nrm, f_hgt):
                f.write_bytes(b"\x89PNG\r\n\x1a\n")

            # Case-insensitive alias variants across Substance & Velum conventions
            resolved, unrec, missing = retex.resolve_substance_tex_paths(
                {
                    "ColorMap": f_col,
                    "metalness": f_met,
                    "ROUGHNESSMAP": f_rgh,
                    "normal": f_nrm,
                    "HeightMap": f_hgt,
                }
            )
            self.assertEqual(unrec, [])
            self.assertEqual(missing, [])
            self.assertEqual(set(resolved.keys()), {"BaseColor", "Metallic", "Roughness", "Normal", "Displacement"})
            self.assertEqual(resolved["BaseColor"], f_col.resolve())
            self.assertEqual(resolved["Metallic"], f_met.resolve())
            self.assertEqual(resolved["Roughness"], f_rgh.resolve())
            self.assertEqual(resolved["Normal"], f_nrm.resolve())
            self.assertEqual(resolved["Displacement"], f_hgt.resolve())

            # Second alias set (`albedo`, `MetalnessMap`, `roughness`, `NormalMap`, `displacement`)
            resolved2, unrec2, missing2 = retex.resolve_substance_tex_paths(
                {
                    "albedo": str(f_col),
                    "MetalnessMap": str(f_met),
                    "roughness": str(f_rgh),
                    "NormalMap": str(f_nrm),
                    "displacement": str(f_hgt),
                }
            )
            self.assertEqual(unrec2, [])
            self.assertEqual(missing2, [])
            self.assertEqual(set(resolved2.keys()), {"BaseColor", "Metallic", "Roughness", "Normal", "Displacement"})

            # Strict guard raises ValueError BEFORE touching bpy when non-empty tex_paths links 0 sockets
            with self.assertRaises(ValueError) as ctx_bad_keys:
                retex.wire_substance_pbr_material(
                    None, "BadKeysMat", {"TotallyUnknownMap": f_col, "FooBar": f_met}, strict=True
                )
            self.assertIn("TotallyUnknownMap", str(ctx_bad_keys.exception))

            with self.assertRaises(ValueError) as ctx_missing:
                retex.wire_substance_pbr_material(
                    None, "MissingFileMat", {"ColorMap": root / "does_not_exist.png"}, strict=True
                )
            self.assertIn("does_not_exist.png", str(ctx_missing.exception))

    def test_isolate_collection_for_render_restores_flags_pure_python(self) -> None:
        root_col = _MockCol("Master")
        hero_parent = _MockCol("TowerGroup", hide_viewport=True, hide_render=True)
        hero_target = _MockCol("Berlin Tower", hide_viewport=True, hide_render=True)
        hero_child = _MockCol("Interior.Tower", hide_viewport=False, hide_render=True)
        backup_col = _MockCol("BerlinTowerBk", hide_viewport=True, hide_render=False)
        sibling_col = _MockCol("CityContext", hide_viewport=False, hide_render=False)

        hero_target.children.append(hero_child)
        hero_parent.children.append(hero_target)
        root_col.children.extend([hero_parent, backup_col, sibling_col])

        lc_root = _MockLayerCol(root_col)
        lc_parent = _MockLayerCol(hero_parent, exclude=True, hide_viewport=True)
        lc_target = _MockLayerCol(hero_target, exclude=True, hide_viewport=True)
        lc_child = _MockLayerCol(hero_child, exclude=True, hide_viewport=False)
        lc_backup = _MockLayerCol(backup_col, exclude=False, hide_viewport=True)
        lc_sibling = _MockLayerCol(sibling_col, exclude=False, hide_viewport=False)

        lc_target.children.append(lc_child)
        lc_parent.children.append(lc_target)
        lc_root.children.extend([lc_parent, lc_backup, lc_sibling])
        sc = _MockScene(root_col, lc_root)

        with retex.isolate_collection_for_render("Berlin Tower", scene=sc) as info:
            self.assertEqual(info["target_collections"], ["Berlin Tower"])
            # Ancestor + target + descendant must all be un-excluded and visible for render
            self.assertFalse(lc_parent.exclude)
            self.assertFalse(lc_target.exclude)
            self.assertFalse(lc_child.exclude)
            self.assertFalse(hero_parent.hide_render)
            self.assertFalse(hero_target.hide_render)
            self.assertFalse(hero_child.hide_render)
            # Sibling & backup collections MUST be hidden from render!
            self.assertTrue(backup_col.hide_render)
            self.assertTrue(sibling_col.hide_render)

        # On exit, 100% of original flags MUST be restored bit-for-bit!
        self.assertTrue(lc_parent.exclude)
        self.assertTrue(lc_parent.hide_viewport)
        self.assertTrue(lc_target.exclude)
        self.assertTrue(lc_target.hide_viewport)
        self.assertTrue(lc_child.exclude)
        self.assertFalse(lc_child.hide_viewport)
        self.assertTrue(hero_parent.hide_viewport)
        self.assertTrue(hero_parent.hide_render)
        self.assertTrue(hero_target.hide_viewport)
        self.assertTrue(hero_target.hide_render)
        self.assertFalse(hero_child.hide_viewport)
        self.assertTrue(hero_child.hide_render)
        self.assertTrue(backup_col.hide_viewport)
        self.assertFalse(backup_col.hide_render)
        self.assertFalse(sibling_col.hide_viewport)
        self.assertFalse(sibling_col.hide_render)

        # Also verify restoration on exception inside the context block
        with self.assertRaises(RuntimeError):
            with retex.isolate_collection_for_render(hero_target, scene=sc):
                self.assertTrue(backup_col.hide_render)
                raise RuntimeError("simulated render error")
        self.assertFalse(backup_col.hide_render)
        self.assertTrue(lc_target.exclude)

    def test_docs_skills_and_gotchas_v31_interior_tokens(self) -> None:
        gotchas = (REPO_ROOT / "docs" / "BLENDER_52_GOTCHAS.md").read_text(encoding="utf-8")
        for tok in (
            "## 29.",
            "ShaderNodeFresnel",
            "ShaderNodeLayerWeight",
            "build_architectural_glass_material",
            "## 30.",
            "wire_substance_pbr_material",
            "isolate_collection_for_render",
        ):
            self.assertIn(tok, gotchas, msg=f"BLENDER_52_GOTCHAS.md missing {tok!r}")

        cheat = (REPO_ROOT / "docs" / "V30_API_CHEATSHEET.md").read_text(encoding="utf-8")
        for tok in (
            "retexture.wire_substance_pbr_material",
            "retexture.isolate_collection_for_render",
            "mats.build_architectural_glass_material",
            "arch.survey_cylindrical_shell_envelope",
            "arch.add_swept_profile_arc_bmesh",
            "arch.add_fluted_tambour_arc_bmesh",
            "quadflow.add_molded_shell_chair_bmesh",
            "quadflow.add_curved_back_barstool_bmesh",
            "integrity.audit_interior_shell_containment",
            "integrity.audit_shaft_enclosure_clearances",
        ):
            self.assertIn(tok, cheat, msg=f"V30_API_CHEATSHEET.md missing {tok!r}")

        arch_skill = (
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-architecture-environments" / "SKILL.md"
        ).read_text(encoding="utf-8")
        for tok in (
            "survey_cylindrical_shell_envelope",
            "add_swept_profile_arc_bmesh",
            "add_fluted_tambour_arc_bmesh",
            "add_molded_shell_chair_bmesh",
            "build_architectural_glass_material",
            "audit_interior_shell_containment",
            "audit_shaft_enclosure_clearances",
        ):
            self.assertIn(tok, arch_skill, msg=f"velum-architecture-environments/SKILL.md missing {tok!r}")

        retex_skill = (
            REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-in-place-retexture" / "SKILL.md"
        ).read_text(encoding="utf-8")
        for tok in ("isolate_collection_for_render", "strict=True", "ColorMap", "MetalnessMap"):
            self.assertIn(tok, retex_skill, msg=f"velum-in-place-retexture/SKILL.md missing {tok!r}")

    def test_headless_blender_v31_interior_primitives_glass_and_audits(self) -> None:
        """Exercise every new Blender-backed primitive, glass shader, retexture helper & audit in Blender 5.x."""
        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            report_path = root / "v31_interior_report.json"
            script_path = root / "verify_v31_interior.py"
            tex_dir = root / "tex"
            tex_dir.mkdir(parents=True, exist_ok=True)

            rep_esc = str(report_path).replace("\\", "\\\\")
            tex_esc = str(tex_dir).replace("\\", "\\\\")

            script_path.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy, numpy as np
from mathutils import Vector

sys.path.insert(0, "{bl_engine}")
from vflib import arch, detail, integrity, mats, quadflow, retexture

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
col_main = bpy.data.collections.new("HeroTarget")
sc.collection.children.link(col_main)
col_child = bpy.data.collections.new("HeroTarget_Interior")
col_main.children.link(col_child)
col_backup = bpy.data.collections.new("BackupTowerBk")
sc.collection.children.link(col_backup)

# =========================================================================
# 1. retexture.wire_substance_pbr_material (aliases + strict=True) & isolate_collection_for_render
# =========================================================================
tex_dir = Path("{tex_esc}")
arr = np.full((16, 16, 3), 0.5, dtype=np.float32)
p_col = retexture.save_png_atomic(arr, tex_dir / "Test_ColorMap.png", is_srgb=True)
p_met = retexture.save_png_atomic(np.zeros((16, 16, 3), dtype=np.float32), tex_dir / "Test_MetalnessMap.png")
p_rgh = retexture.save_png_atomic(np.full((16, 16, 3), 0.4, dtype=np.float32), tex_dir / "Test_RoughnessMap.png")
n_arr = np.zeros((16, 16, 3), dtype=np.float32); n_arr[:, :, 0] = 0.5; n_arr[:, :, 1] = 0.5; n_arr[:, :, 2] = 1.0
p_nrm = retexture.save_png_atomic(n_arr, tex_dir / "Test_NormalMap.png")
p_hgt = retexture.save_png_atomic(arr, tex_dir / "Test_Height.png")

bm_cube = bmesh.new()
bmesh.ops.create_cube(bm_cube, size=1.0)
ob_retex = quadflow.finalize_part(bm_cube, "RetexTarget", col_main, auto_uv=True, triangulate=False)

mat_wired = retexture.wire_substance_pbr_material(
    ob_retex,
    "WiredAliasesMat",
    {{
        "ColorMap": p_col,
        "metalness": p_met,
        "RoughnessMap": p_rgh,
        "normal": p_nrm,
        "Height": p_hgt,
    }},
    strict=True,
)
bsdf_w = next(n for n in mat_wired.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
wired_sockets = {{
    "Base Color": bool(bsdf_w.inputs["Base Color"].is_linked),
    "Metallic": bool(bsdf_w.inputs["Metallic"].is_linked),
    "Roughness": bool(bsdf_w.inputs["Roughness"].is_linked),
    "Normal": bool(bsdf_w.inputs["Normal"].is_linked),
}}

strict_raised = False
try:
    retexture.wire_substance_pbr_material(ob_retex, "BadMat", {{"BogusKey": p_col}}, strict=True)
except ValueError:
    strict_raised = True

# Test isolate_collection_for_render on real Blender LayerCollections
vl = bpy.context.view_layer
lc_main = vl.layer_collection.children["HeroTarget"]
lc_child = lc_main.children["HeroTarget_Interior"]
lc_bk = vl.layer_collection.children["BackupTowerBk"]
lc_main.exclude = True
lc_child.exclude = True
col_main.hide_render = True
col_backup.hide_render = False

with retexture.isolate_collection_for_render("HeroTarget", scene=sc) as iso_info:
    iso_during = {{
        "main_excluded": bool(lc_main.exclude),
        "child_excluded": bool(lc_child.exclude),
        "main_hide_render": bool(col_main.hide_render),
        "backup_hide_render": bool(col_backup.hide_render),
    }}
iso_after = {{
    "main_excluded": bool(lc_main.exclude),
    "child_excluded": bool(lc_child.exclude),
    "main_hide_render": bool(col_main.hide_render),
    "backup_hide_render": bool(col_backup.hide_render),
}}

# =========================================================================
# 2. mats.build_architectural_glass_material node graph contract
# =========================================================================
m_glass = mats.build_architectural_glass_material(
    "ArchGlass_Test",
    tint=(0.86, 0.93, 0.96, 1.0),
    min_reflect=0.05,
    max_reflect=0.30,
    blend=0.22,
    roughness=0.015,
    shadow_bypass=True,
)
g_nodes = list(m_glass.node_tree.nodes)
g_types = [n.type for n in g_nodes]
g_math_ops = [n.operation for n in g_nodes if n.type == "MATH"]
glass_report = {{
    "has_layer_weight": "LAYER_WEIGHT" in g_types,
    "has_fresnel": "FRESNEL" in g_types,
    "has_transparent": "BSDF_TRANSPARENT" in g_types,
    "has_glossy": "BSDF_GLOSSY" in g_types,
    "has_light_path": "LIGHT_PATH" in g_types,
    "math_ops": sorted(g_math_ops),
    "sc_role": str(m_glass.get("sc_role") or ""),
}}

# =========================================================================
# 3. arch.survey_cylindrical_shell_envelope (piecewise-linear cone + 12 meridian ribs!)
# =========================================================================
bm_host = bmesh.new()
n_az = 120
# 2-segment piecewise-linear cone with exact knee at Z = 4.0m:
#   Z = 0.0 -> r_in = 8.0, r_out = 8.40
#   Z = 4.0 -> r_in = 6.0, r_out = 6.40  (slope dr/dz = -0.50)
#   Z = 8.0 -> r_in = 5.6, r_out = 6.00  (slope dr/dz = -0.10 -> delta slope = 0.40 at Z=4.0!)
# Plus 12 inward meridian ribs (0.12m deep) at angles 0, 30, 60, ..., 330 deg!
z_rings_spec = [(0.0, 8.0, 8.40), (4.0, 6.0, 6.40), (8.0, 5.6, 6.00)]
in_rings, out_rings = [], []
for z_v, r_in_base, r_out_base in z_rings_spec:
    ri_row, ro_row = [], []
    for k in range(n_az):
        ang = math.tau * k / n_az
        # Sharp inward rib every 10th vertex (12 ribs total around 360 deg!)
        rib = 0.12 if (k % 10 == 0) else 0.0
        r_i = r_in_base - rib
        r_o = r_out_base
        ri_row.append(bm_host.verts.new((r_i * math.cos(ang), r_i * math.sin(ang), z_v)))
        ro_row.append(bm_host.verts.new((r_o * math.cos(ang), r_o * math.sin(ang), z_v)))
    in_rings.append(ri_row)
    out_rings.append(ro_row)
for zi in range(len(z_rings_spec) - 1):
    for k in range(n_az):
        kn = (k + 1) % n_az
        bm_host.faces.new((out_rings[zi][k], out_rings[zi][kn], out_rings[zi + 1][kn], out_rings[zi + 1][k]))
        bm_host.faces.new((in_rings[zi][kn], in_rings[zi][k], in_rings[zi + 1][k], in_rings[zi + 1][kn]))
for k in range(n_az):
    kn = (k + 1) % n_az
    bm_host.faces.new((in_rings[0][k], in_rings[0][kn], out_rings[0][kn], out_rings[0][k]))
    bm_host.faces.new((out_rings[-1][k], out_rings[-1][kn], in_rings[-1][kn], in_rings[-1][k]))
quadflow.ensure_all_islands_outward(bm_host)
host_ob = quadflow.finalize_part(bm_host, "HostConicalShell", col_main, auto_uv=False, triangulate=False)

survey = arch.survey_cylindrical_shell_envelope(
    host_ob, 0.25, 7.75, z_step=0.5, center_xy=(0.0, 0.0), spike_margin_m=0.020, outer_margin_m=0.015, angle_samples=360
)

# =========================================================================
# 4. Swept Profile Arc, Fluted Tambour Arc, Molded Shell Chair & Curved-Back Barstool
# =========================================================================
def _mesh_quality(bm_in):
    bm_in.verts.ensure_lookup_table()
    bm_in.edges.ensure_lookup_table()
    bm_in.faces.ensure_lookup_table()
    bm_in.normal_update()
    ngons = sum(1 for f in bm_in.faces if len(f.verts) > 4)
    tris = sum(1 for f in bm_in.faces if len(f.verts) == 3)
    quads = sum(1 for f in bm_in.faces if len(f.verts) == 4)
    bd = sum(1 for e in bm_in.edges if e.is_boundary)
    nm = sum(1 for e in bm_in.edges if not e.is_manifold and not e.is_boundary)
    # Signed volume summed across all faces relative to first vertex
    vol = 0.0
    if bm_in.verts:
        ref = bm_in.verts[0].co.copy()
        for f in bm_in.faces:
            vs = f.verts
            v0 = vs[0].co - ref
            for i in range(1, len(vs) - 1):
                vol += float(v0.dot((vs[i].co - ref).cross(vs[i + 1].co - ref))) / 6.0
    min_z = min((float(v.co.z) for v in bm_in.verts), default=0.0)
    return {{
        "faces": len(bm_in.faces),
        "quads": quads,
        "tris": tris,
        "ngons": ngons,
        "boundary": bd,
        "non_manifold": nm,
        "signed_volume": round(vol, 6),
        "min_z": round(min_z, 6),
    }}

# 4a. Swept profile arc (8-pt stepped waterfall counter profile over 140 deg arc)
bm_arc = bmesh.new()
prof_8 = [
    (3.20, 0.00), (3.85, 0.00), (3.92, 0.15), (3.92, 0.92),
    (4.02, 0.98), (4.02, 1.06), (3.26, 1.06), (3.20, 0.96),
]
arch.add_swept_profile_arc_bmesh(
    bm_arc, prof_8, math.radians(-70.0), math.radians(70.0), segs=24, center_xy=(0.0, 0.0), cap_ends=True
)
arc_q = _mesh_quality(bm_arc)
arc_ob = quadflow.finalize_part(bm_arc, "SweptCounterArc", col_child, auto_uv=False, triangulate=False)

# 4b. Fluted tambour arc (24 flutes over 180 deg arc)
bm_flute = bmesh.new()
arch.add_fluted_tambour_arc_bmesh(
    bm_flute, r_base=3.60, z0=0.0, z1=2.60, ang_start=0.0, ang_end=math.pi, flute_count=24,
    flute_depth=0.014, wall_thick=0.04, cap_ends=True,
)
flute_q = _mesh_quality(bm_flute)
flute_ob = quadflow.finalize_part(bm_flute, "FlutedTambourArc", col_child, auto_uv=False, triangulate=False)

# 4c. Molded shell dining chair + cushion-inside-shell clearance verification
bm_chair = bmesh.new()
quadflow.add_molded_shell_chair_bmesh(
    bm_chair, center=(0.0, 0.0, 0.0), rot_z=0.0, seat_h=0.46, shell_r=0.256, shell_t=0.016, back_h=0.38,
    mat_wood=0, mat_uph=1, mat_leg=2, mat_ferrule=3, segs=20,
)
chair_q = _mesh_quality(bm_chair)
# Separate connected upholstery islands (seat cushion vs inner backrest pad) to verify:
#   - Seat cushion rear contour stays strictly >= 9 mm inside shell inner wall (`r_inner_wall = 0.240 m`)
#   - Inner backrest pad stays strictly inside the reclined shell inner wall (ZERO poke-through!)
cy_arc = 0.025
uph_faces = [f for f in bm_chair.faces if f.material_index == 1]
visited_f = set()
uph_islands = []
for f in uph_faces:
    if f.index in visited_f:
        continue
    comp = []
    stack = [f]
    visited_f.add(f.index)
    while stack:
        cur = stack.pop()
        comp.append(cur)
        for e in cur.edges:
            for nf in e.link_faces:
                if nf.material_index == 1 and nf.index not in visited_f:
                    visited_f.add(nf.index)
                    stack.append(nf)
    uph_islands.append(comp)
# Lower-Z island = seat cushion; upper-Z island = curved backrest pad
uph_islands.sort(key=lambda comp: sum(v.co.z for f in comp for v in f.verts) / max(1, sum(len(f.verts) for f in comp)))
seat_isl = uph_islands[0]
pad_isl = uph_islands[-1]
seat_uph_max_r_rear = max(
    (math.hypot(float(v.co.x), float(v.co.y) - cy_arc) for f in seat_isl for v in f.verts if v.co.y < cy_arc),
    default=0.0,
)
pad_uph_max_r_rear = max(
    (math.hypot(float(v.co.x), float(v.co.y) - cy_arc) for f in pad_isl for v in f.verts if v.co.y < cy_arc),
    default=0.0,
)
chair_shell_inner_r = 0.256 - 0.016
chair_cush_clearance_mm = round((chair_shell_inner_r - seat_uph_max_r_rear) * 1000.0, 3)
chair_pad_max_r_reclined_ok = (len(uph_islands) == 2 and pad_uph_max_r_rear <= chair_shell_inner_r + 0.055)

# Verify ALL 4 splayed leg tops sit cleanly >= 5 mm inside the under-seat apron/spider XY & Z bounds (0 overhang!)
leg_faces_all = [f for f in bm_chair.faces if f.material_index in (2, 3)]
vis_l = set()
leg_comps = []
for f in leg_faces_all:
    if f.index in vis_l:
        continue
    comp = []
    st = [f]
    vis_l.add(f.index)
    while st:
        cur = st.pop()
        comp.append(cur)
        for e in cur.edges:
            for nf in e.link_faces:
                if nf.material_index in (2, 3) and nf.index not in vis_l:
                    vis_l.add(nf.index)
                    st.append(nf)
    leg_comps.append(comp)
# Separate spider/apron island (min_z > 0.35) from the 4 leg islands (min_z < 0.05)
apron_comps = [c for c in leg_comps if min(v.co.z for f in c for v in f.verts) > 0.30]
four_legs = [c for c in leg_comps if min(v.co.z for f in c for v in f.verts) < 0.05]
apron_vs = [v.co for f in apron_comps[0] for v in f.verts]
ap_x0, ap_x1 = min(p.x for p in apron_vs), max(p.x for p in apron_vs)
ap_y0, ap_y1 = min(p.y for p in apron_vs), max(p.y for p in apron_vs)
ap_z0, ap_z1 = min(p.z for p in apron_vs), max(p.z for p in apron_vs)
leg_min_xy_inset_mm = 1e9
leg_top_z_inside_apron = True
for lcomp in four_legs:
    lvs = [v.co for f in lcomp for v in f.verts]
    z_hi = max(p.z for p in lvs)
    if not (ap_z0 + 0.002 <= z_hi <= ap_z1 - 0.002):
        leg_top_z_inside_apron = False
    top_vs = [p for p in lvs if p.z >= z_hi - 0.005]
    for p in top_vs:
        inset = min(p.x - ap_x0, ap_x1 - p.x, p.y - ap_y0, ap_y1 - p.y) * 1000.0
        leg_min_xy_inset_mm = min(leg_min_xy_inset_mm, inset)
chair_leg_top_check = {{
    "apron_count": len(apron_comps),
    "leg_count": len(four_legs),
    "min_xy_inset_mm": round(leg_min_xy_inset_mm, 3),
    "top_z_inside_apron": leg_top_z_inside_apron,
}}
chair_ob = quadflow.finalize_part(bm_chair, "MoldedShellChair", col_child, auto_uv=False, triangulate=False)

# 4d. Curved-back swivel barstool
bm_stool = bmesh.new()
quadflow.add_curved_back_barstool_bmesh(bm_stool, center=(1.2, 0.0, 0.0), seat_h=0.76, segs=20)
stool_q = _mesh_quality(bm_stool)
stool_ob = quadflow.finalize_part(bm_stool, "CurvedBackBarstool", col_child, auto_uv=False, triangulate=False)

# Verify ALL 4 sculpted objects pass `audit_arch_anti_voxel` in a high-tier building scene!
anti_voxel_viols = integrity.audit_arch_anti_voxel(
    [arc_ob, flute_ob, chair_ob, stool_ob], is_building_scene=True, detail_tier="high"
)

# =========================================================================
# 5. integrity.audit_interior_shell_containment (PASS + FAIL)
# =========================================================================
bm_safe = bmesh.new()
arch.add_swept_profile_arc_bmesh(
    bm_safe, [(4.5, 1.0), (5.5, 1.0), (5.5, 3.0), (4.5, 3.0)], 0.0, math.tau, segs=32, closed=True
)
safe_int_ob = quadflow.finalize_part(bm_safe, "SafeInteriorRing", col_child, auto_uv=False, triangulate=False)

bm_poke = bmesh.new()
arch.add_swept_profile_arc_bmesh(
    bm_poke, [(5.5, 5.0), (6.5, 5.0), (6.5, 6.0), (5.5, 6.0)], 0.0, math.tau, segs=32, closed=True
)
poke_int_ob = quadflow.finalize_part(bm_poke, "PokingInteriorRing", col_child, auto_uv=False, triangulate=False)

contain_pass = integrity.audit_interior_shell_containment(
    [safe_int_ob], [host_ob], radial_margin_m=0.015, center_xy=(0.0, 0.0), z_band=(0.25, 7.75)
)
contain_fail = integrity.audit_interior_shell_containment(
    [safe_int_ob, poke_int_ob], [host_ob], radial_margin_m=0.015, center_xy=(0.0, 0.0), z_band=(0.25, 7.75)
)

# =========================================================================
# 6. integrity.audit_shaft_enclosure_clearances (PASS + FAIL)
# =========================================================================
# Rectangular structural shaft X=[-2.0, +2.0], Y=[-2.0, +2.0] -> corner r_max = sqrt(8) = 2.8284 m!
bm_shaft = bmesh.new()
quadflow.add_box(bm_shaft, (0.0, 0.0, 2.0), (4.0, 4.0, 4.0))
shaft_ob = quadflow.finalize_part(bm_shaft, "ElevatorShaft", col_main, auto_uv=False, triangulate=False)

# Clean enclosing core drum: r_outer = 3.10 m > 2.8284 + 0.01 m, with doorway alcove on +X (-20..+20 deg)
bm_core_ok = bmesh.new()
arch.add_swept_profile_arc_bmesh(
    bm_core_ok, [(2.95, 0.0), (3.10, 0.0), (3.10, 4.0), (2.95, 4.0)],
    math.radians(20.0), math.radians(340.0), segs=48, cap_ends=True
)
core_ok_ob = quadflow.finalize_part(bm_core_ok, "CoreDrum_Clean", col_child, auto_uv=False, triangulate=False)

# Undersized core drum: r_outer = 2.65 m < 2.8284 m -> shaft corners poke out!
bm_core_bad = bmesh.new()
arch.add_swept_profile_arc_bmesh(
    bm_core_bad, [(2.50, 0.0), (2.65, 0.0), (2.65, 4.0), (2.50, 4.0)],
    math.radians(20.0), math.radians(340.0), segs=48, cap_ends=True
)
core_bad_ob = quadflow.finalize_part(bm_core_bad, "CoreDrum_Undersized", col_child, auto_uv=False, triangulate=False)

shaft_pass = integrity.audit_shaft_enclosure_clearances(
    [core_ok_ob], [shaft_ob], z_min=0.0, z_max=4.0, alcove_angle_range_deg=(340.0, 20.0), min_clearance_m=0.01
)
shaft_fail = integrity.audit_shaft_enclosure_clearances(
    [core_bad_ob], [shaft_ob], z_min=0.0, z_max=4.0, alcove_angle_range_deg=(340.0, 20.0), min_clearance_m=0.01
)

report = {{
    "wired_sockets": wired_sockets,
    "strict_raised": strict_raised,
    "iso_during": iso_during,
    "iso_after": iso_after,
    "glass_report": glass_report,
    "survey": {{
        "r_in_min": survey["r_in_min"],
        "r_out_min": survey["r_out_min"],
        "r_safe_hide_inner_spikes": survey["r_safe_hide_inner_spikes"],
        "r_safe_max_no_exterior_poke": survey["r_safe_max_no_exterior_poke"],
        "slice_count": len(survey["slices"]),
        "slope_knees": survey["slope_knees"],
        "meridian_rib_count": survey["meridian_rib_count"],
    }},
    "arc_q": arc_q,
    "flute_q": flute_q,
    "chair_q": chair_q,
    "chair_cush_clearance_mm": chair_cush_clearance_mm,
    "chair_pad_max_r_reclined_ok": chair_pad_max_r_reclined_ok,
    "chair_leg_top_check": chair_leg_top_check,
    "stool_q": stool_q,
    "anti_voxel_viols": anti_voxel_viols,
    "contain_pass": contain_pass,
    "contain_fail": contain_fail,
    "shaft_pass": shaft_pass,
    "shaft_fail": shaft_fail,
}}
Path("{rep_esc}").write_text(json.dumps(report, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )

            env = dict(os.environ)
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            proc = subprocess.run(
                _vforge_cmd("run", str(script_path)),
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=180,
                env=env,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"vforge run failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            rep = json.loads(report_path.read_text(encoding="utf-8"))

            # 1. Retexture alias wiring + strict + collection isolation
            self.assertTrue(all(rep["wired_sockets"].values()), msg=f"Unlinked sockets: {rep['wired_sockets']}")
            self.assertTrue(rep["strict_raised"])
            self.assertEqual(
                rep["iso_during"],
                {
                    "main_excluded": False,
                    "child_excluded": False,
                    "main_hide_render": False,
                    "backup_hide_render": True,
                },
            )
            self.assertEqual(
                rep["iso_after"],
                {
                    "main_excluded": True,
                    "child_excluded": True,
                    "main_hide_render": True,
                    "backup_hide_render": False,
                },
            )

            # 2. Architectural glass shader graph (Layer Weight + clamp + Light Path, NO Fresnel!)
            gr = rep["glass_report"]
            self.assertTrue(gr["has_layer_weight"])
            self.assertFalse(gr["has_fresnel"])
            self.assertTrue(gr["has_transparent"])
            self.assertTrue(gr["has_glossy"])
            self.assertTrue(gr["has_light_path"])
            self.assertIn("MAXIMUM", gr["math_ops"])
            self.assertIn("MINIMUM", gr["math_ops"])
            self.assertEqual(gr["sc_role"], "glass")

            # 3. Host shell radial envelope survey (knee at Z ~= 4.0 m & 12 meridian ribs!)
            sv = rep["survey"]
            self.assertGreaterEqual(sv["slice_count"], 10)
            self.assertIsNotNone(sv["r_safe_hide_inner_spikes"])
            self.assertIsNotNone(sv["r_safe_max_no_exterior_poke"])
            self.assertAlmostEqual(sv["r_safe_hide_inner_spikes"], sv["r_in_min"] - 0.020, places=4)
            self.assertAlmostEqual(sv["r_safe_max_no_exterior_poke"], sv["r_out_min"] - 0.015, places=4)
            self.assertTrue(
                any(abs(k["z"] - 4.0) <= 0.55 for k in sv["slope_knees"]),
                msg=f"Expected slope knee near Z=4.0m, got {sv['slope_knees']}",
            )
            self.assertEqual(sv["meridian_rib_count"], 12, msg=f"Expected 12 meridian ribs, got {sv}")

            # 4. Swept profile arc, fluted tambour arc, molded shell chair & curved-back barstool
            for key in ("arc_q", "flute_q", "chair_q", "stool_q"):
                q = rep[key]
                self.assertEqual(q["ngons"], 0, msg=f"{key} has ngons: {q}")
                self.assertEqual(q["boundary"], 0, msg=f"{key} has boundary edges: {q}")
                self.assertEqual(q["non_manifold"], 0, msg=f"{key} has non-manifold edges: {q}")
                self.assertGreater(q["signed_volume"], 0.0, msg=f"{key} has non-positive signed volume: {q}")
            # Swept arc (8-pt), fluted tambour, and molded chair must be 100% pure quads (0 tris!)
            self.assertEqual(rep["arc_q"]["tris"], 0, msg=f"arc_q not pure quads: {rep['arc_q']}")
            self.assertEqual(rep["flute_q"]["tris"], 0, msg=f"flute_q not pure quads: {rep['flute_q']}")
            self.assertEqual(rep["chair_q"]["tris"], 0, msg=f"chair_q not pure quads: {rep['chair_q']}")
            self.assertAlmostEqual(rep["chair_q"]["min_z"], 0.0, places=4)
            self.assertAlmostEqual(rep["stool_q"]["min_z"], 0.0, places=4)
            self.assertGreaterEqual(
                rep["chair_cush_clearance_mm"],
                9.0,
                msg=f"Chair cushion too close to backrest shell: {rep['chair_cush_clearance_mm']} mm",
            )
            self.assertTrue(rep["chair_pad_max_r_reclined_ok"])
            ltc = rep["chair_leg_top_check"]
            self.assertEqual(ltc["apron_count"], 1, msg=f"Expected 1 apron island: {ltc}")
            self.assertEqual(ltc["leg_count"], 4, msg=f"Expected 4 leg islands: {ltc}")
            self.assertTrue(ltc["top_z_inside_apron"], msg=f"Leg top cap protrudes outside apron Z: {ltc}")
            self.assertGreaterEqual(
                ltc["min_xy_inset_mm"],
                5.0,
                msg=f"Chair leg top overhangs/crowds under-seat apron XY bounds: {ltc}",
            )
            self.assertEqual(rep["anti_voxel_viols"], [], msg=f"anti-voxel failed: {rep['anti_voxel_viols']}")

            # 5. Containment audit PASS & FAIL
            self.assertEqual(rep["contain_pass"], [], msg=f"Expected clean containment PASS: {rep['contain_pass']}")
            self.assertEqual(len(rep["contain_fail"]), 1, msg=f"Expected 1 containment breach: {rep['contain_fail']}")
            self.assertIn("PokingInteriorRing", rep["contain_fail"][0])

            # 6. Shaft enclosure clearance audit PASS & FAIL
            self.assertEqual(rep["shaft_pass"], [], msg=f"Expected clean shaft enclosure PASS: {rep['shaft_pass']}")
            self.assertEqual(len(rep["shaft_fail"]), 1, msg=f"Expected 1 shaft enclosure breach: {rep['shaft_fail']}")
            self.assertIn("ElevatorShaft", rep["shaft_fail"][0])


if __name__ == "__main__":
    unittest.main()
