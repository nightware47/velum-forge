"""Velum Forge v2.1 Dedicated `retexture` Category & In-Place Source `.blend` Test Suite.

Verifies:
1. `retexture` category & 4 subcategories (`stone_engraving`, `painted_decal`, `sculpt_bake`, `pbr_resurface`),
   aliases, `classify_asset_kind`, `scaffold_asset`, `generate_parametric_scripts`, `build_agent_handoff_prompt`,
   and CLI `vforge retexture` wiring.
2. Pure-Python `vflib.retexture` 1:1 Dijkstra ridge-snapping (`build_ridge_field` + `trace_ridge_curve`)
   and Substance Painter-parity V-carved Normal/Displacement/16-bit Height injection
   (`build_vcarve_height_profile` + `inject_substance_engraving_maps`).
3. Real headless Blender integration test via `vforge run`: creates a mock Project Americas-style
   multi-scene / custom-units / multi-object source `.blend`, runs in-place retexturing on ONE selected
   target object, and proves 100% preservation of scenes, workspaces, render engine, unit scale,
   sibling objects, target world transform, safety backup creation, and Substance3d PBR material wiring.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from velum_forge import brief, doctor, generator, references, scaffold  # noqa: E402
from velum_forge.genres import registry  # noqa: E402


def _load_retexture_mod():
    p = REPO_ROOT / "engine" / "blender" / "vflib" / "retexture.py"
    spec = importlib.util.spec_from_file_location("vflib_retexture_test", str(p))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


retex = _load_retexture_mod()


class TestVelumForgeV21RetextureCategory(unittest.TestCase):
    def test_registry_aliases_classification_and_brief(self) -> None:
        subs = registry.list_subcategories("retexture")
        self.assertEqual(subs, ["stone_engraving", "painted_decal", "sculpt_bake", "pbr_resurface"])

        self.assertEqual(registry.canonical_kind("texture"), "retexture")
        self.assertEqual(registry.canonical_kind("engrave"), "retexture")
        self.assertEqual(registry.canonical_kind("resurface"), "retexture")

        m_stone = registry.resolve_methodology("retexture", subcategory="memorial")
        self.assertEqual(m_stone.kind, "retexture")
        self.assertEqual(m_stone.subcategory, "stone_engraving")
        self.assertEqual(m_stone.default_bake_res, 1024)
        self.assertIn("velum-in-place-retexture", m_stone.recommended_skills)

        m_decal = registry.resolve_methodology("retexture", prompt="painted livery logo decal")
        self.assertEqual(m_decal.subcategory, "painted_decal")

        self.assertEqual(
            references.classify_asset_kind("Retexture and UV unwrap existing stone plaque")[0],
            "retexture",
        )

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "retex_brief"
            b = brief.build_asset_brief(ad, kind="retexture", subcategory="stone_engraving", prompt="Engrave monument")
            self.assertEqual(b["category"], "retexture")
            self.assertEqual(b["subcategory"], "stone_engraving")
            self.assertEqual(b["anchor_datum"]["mode"], "in_place_source_blend")
            self.assertTrue(b["anchor_datum"]["preserve_project_workspaces"])

    def test_scaffold_generator_handoff_and_cli_wiring(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fake_blend = root / "Project_Americas9.blend"
            fake_blend.write_bytes(b"")

            sc = scaffold.scaffold_asset(
                "retexture",
                "uss_thresher_memorial",
                root / "scaff",
                subcategory="stone_engraving",
                prompt="Engrave USS Thresher memorial directly in source blend",
                source_blend=str(fake_blend),
                target_object="USS Thresher Memorial",
                in_place=True,
            )
            retex_py = Path(sc["retexture_script"])
            self.assertTrue(retex_py.is_file())
            code = retex_py.read_text(encoding="utf-8")
            compile(code, str(retex_py), "exec")
            self.assertIn("preserve_source_blend_context", code)
            self.assertIn("resolve_target_object", code)
            self.assertIn("save_source_blend_safely", code)
            self.assertNotIn("reset_scene_with_project_layout", code)

            gen = generator.generate_parametric_scripts(
                root / "gen_retex",
                slug="uss_thresher_memorial",
                title="USS Thresher Memorial",
                kind="retexture",
                subcategory="stone_engraving",
                prompt="Texture and engrave USS Thresher Memorial in-place",
                references=[],
                source_blend=str(fake_blend),
                target_object="USS Thresher Memorial",
                in_place=True,
            )
            spec = json.loads((root / "gen_retex" / "asset_spec.json").read_text(encoding="utf-8"))
            self.assertEqual(spec["kind"], "retexture")
            self.assertEqual(spec["subcategory"], "stone_engraving")
            self.assertTrue(spec["retexture"]["in_place"])
            self.assertEqual(spec["retexture"]["target_object"], "USS Thresher Memorial")

            handoff = generator.build_agent_handoff_prompt(root / "gen_retex")
            self.assertIn("velum-in-place-retexture", handoff)
            self.assertIn("preserve_source_blend_context", handoff)
            self.assertIn("build_mcp_inspect_snippet", handoff)
            self.assertIn("build_mcp_live_reload_snippet", handoff)
            self.assertIn("USS Thresher Memorial", handoff)

        cli_src = (REPO_ROOT / "velum_forge" / "cli.py").read_text(encoding="utf-8")
        for tok in ('add_parser("retexture"', 'if args.cmd == "retexture":', '"--source-blend"', '"--in-place"'):
            self.assertIn(tok, cli_src)

    def test_pure_python_ridge_trace_and_substance_engraving_math(self) -> None:
        # 1. Synthetic curved black wave on speckled gray granite -> Dijkstra ridge-snap must stay < 1.5 px
        w, h = 400, 200
        rng = np.random.default_rng(42)
        bg = np.clip(210 + rng.normal(0, 10, (h, w)), 150, 245).astype(np.uint8)
        im = Image.fromarray(bg, mode="L")
        dr = ImageDraw.Draw(im)
        true_pts = [(float(x), float(100.0 + 18.0 * np.sin((x - 40.0) / 320.0 * np.pi))) for x in range(40, 361, 4)]
        dr.line(true_pts, fill=28, width=4)

        ridge = retex.build_ridge_field(im, out_size=(w, h), bg_sigma=16.0, ridge_sigma=1.5)
        # Deliberately pass straight-line anchors skipping the sine crest -> Dijkstra must follow the crest!
        traced = retex.trace_ridge_curve(ridge, [(10.0, 50.0), (90.0, 50.0)], corridor=32, snap_radius=6, smooth_sigma=1.5, guide_weight=0.0005)
        self.assertGreater(len(traced), 200)
        mid_pts = [y for x, y in traced if 185.0 <= x <= 215.0]
        self.assertTrue(mid_pts)
        # True sine crest at x=200 is y=118.0 (18 px below straight guide y=100!)
        self.assertGreater(float(np.mean(mid_pts)), 114.0)
        self.assertLess(float(np.mean(mid_pts)), 122.0)

        # 2. Substance Painter-parity V-carve height + Scharr OpenGL Normal + 16-bit Height
        ink = np.zeros((256, 256), dtype=np.float32)
        ink[96:160, 118:138] = 1.0  # Crisp vertical carved bar
        h_src = retex.build_vcarve_height_profile(ink, surface_level=0.557)

        res = 256
        bc = np.full((res, res, 4), 0.72, dtype=np.float32)
        nrm = np.zeros((res, res, 4), dtype=np.float32)
        nrm[:, :, 0] = 0.5
        nrm[:, :, 1] = 0.5
        nrm[:, :, 2] = 1.0
        nrm[:, :, 3] = 1.0
        disp = np.full((res, res, 4), 0.50, dtype=np.float32)
        rgh = np.full((res, res, 4), 0.62, dtype=np.float32)
        ao = np.ones((res, res, 4), dtype=np.float32)

        h16, stats = retex.inject_substance_engraving_maps(
            bc, nrm, disp, rgh, ao, h_src, ink, uv_rect=(0.05, 0.45, 0.65, 0.95), gain=19.0
        )
        self.assertEqual(h16.shape, (res, res))
        # Must hit full Substance Painter dynamic range on carved V-bevel walls
        self.assertLessEqual(stats["normal_r_range"][0], 20)
        self.assertGreaterEqual(stats["normal_r_range"][1], 235)
        self.assertLessEqual(stats["normal_g_range"][0], 20)
        self.assertGreaterEqual(stats["normal_g_range"][1], 235)
        self.assertEqual(stats["disp_range"][0], 0)
        self.assertGreaterEqual(stats["disp_range"][1], 140)
        # Verify OpenGL tangent sign: left wall of vertical bar (entering groove) has R > 0.7 (+X), right wall R < 0.3 (-X)
        ix0, iy0, ix1, iy1 = stats["pixel_box"]
        mid_row = (iy0 + iy1) // 2
        row_r = nrm[mid_row, ix0:ix1, 0]
        self.assertLess(int(np.argmax(row_r)), int(np.argmin(row_r)))

        # 3. Audit no flat untextured regions (catches untextured solid-color bottom face!)
        bc_test = np.full((256, 256, 3), 0.30, dtype=np.float32)  # flat gray bottom at right-bottom
        bc_test[0:128, 0:128, :] = np.clip(0.65 + rng.normal(0, 0.08, (128, 128, 3)), 0.0, 1.0)
        aud = retex.audit_no_flat_untextured_regions(
            bc_test,
            {"top_granite": (0.0, 0.5, 0.5, 1.0), "bottom_flat": (0.75, 0.0, 1.0, 0.25)},
        )
        self.assertFalse(aud["pass"])
        self.assertEqual(aud["flat_regions"], ["bottom_flat"])
        self.assertTrue(aud["regions"]["top_granite"]["textured_ok"])

    def test_live_blender_in_place_retexture_preserves_project_context(self) -> None:
        if not doctor.find_blender_exe():
            self.skipTest("Blender executable not installed in test environment")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_blend = root / "Mock_Project_Americas.blend"
            tex_dir = root / "textures_Target_Monument"
            report_json = root / "in_place_report.json"

            # Step 1: Create a multi-scene, custom-unit, multi-object source .blend
            setup_py = root / "make_source.py"
            setup_py.write_text(
                f"""
import bpy
sc = bpy.context.scene
sc.name = "NxG_Custom"
sc.render.engine = "BLENDER_EEVEE"
sc.unit_settings.system = "METRIC"
sc.unit_settings.scale_length = 0.1
sc.unit_settings.length_unit = "CENTIMETERS"
sc.view_settings.view_transform = "AgX"

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

# Sibling object that MUST stay 100% untouched
bpy.ops.mesh.primitive_cube_add(size=2.0, location=(12.0, -4.0, 1.0))
sib = bpy.context.active_object
sib.name = "Sibling_Building"

# Target object selected & active inside its own collection
col = bpy.data.collections.new("Target Collection")
sc.collection.children.link(col)
bpy.ops.mesh.primitive_cube_add(size=1.5, location=(0.0, 15.0, 0.75))
tgt = bpy.context.active_object
tgt.name = "Target Monument"
for c in list(tgt.users_collection):
    c.objects.unlink(tgt)
col.objects.link(tgt)
bpy.ops.object.select_all(action="DESELECT")
tgt.select_set(True)
bpy.context.view_layer.objects.active = tgt

# Second scene that MUST stay intact
sc2 = bpy.data.scenes.new("Secondary_Scene")
bpy.context.window.scene = sc

bpy.ops.wm.save_as_mainfile(filepath=r"{src_blend}")
""",
                encoding="utf-8",
            )
            rc1 = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(setup_py)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc1, 0)
            self.assertTrue(src_blend.is_file())

            # Step 2: Run in-place retexture directly inside src_blend using vflib.retexture
            run_py = root / "run_in_place.py"
            bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
            run_py.write_text(
                f"""
import json, sys
from pathlib import Path
import bpy, numpy as np
sys.path.insert(0, "{bl_engine}")
from vflib import bake as vf_bake, retexture

sc = bpy.context.scene
# Resolve WITHOUT passing name -> must pick active/selected 'Target Monument'!
ob = retexture.resolve_target_object(None, scene=sc)
ctx_before = retexture.inspect_source_blend_context(ob)

with retexture.preserve_source_blend_context(sc, target_obj=ob):
    # Deliberately perturb transform, color management, and unit scale inside context to prove full restoration!
    ob.location = (99.0, -42.0, 12.5)
    sc.view_settings.view_transform = "Standard"
    sc.unit_settings.scale_length = 1.0
    retexture.unwrap_conformal_by_regions(
        ob,
        lambda f: "front" if f.normal.y < -0.5 else "other",
        hero_region="front",
        hero_uv_box=(0.05, 0.45, 0.65, 0.95),
    )
    ob_hi = ob.copy()
    ob_hi.name = f"{{retexture.TEMP_PREFIX}}Hi"
    ob_hi.data = ob.data.copy()
    ob_hi.data.name = f"{{retexture.TEMP_PREFIX}}HiMesh"
    sc.collection.objects.link(ob_hi)
    m_hi = bpy.data.materials.new(f"{{retexture.TEMP_PREFIX}}Mat")
    if getattr(m_hi, "node_tree", None) is None:
        m_hi.use_nodes = True
    bsdf = m_hi.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.6, 0.62, 0.66, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.55
    bsdf.inputs["Emission Color"].default_value = (0.557, 0.557, 0.557, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 1.0
    ob_hi.data.materials.clear()
    ob_hi.data.materials.append(m_hi)

    cage = retexture.build_averaged_normal_bake_cage(ob, inflate=0.08, scene=sc)
    sc.render.engine = "CYCLES"
    vf_bake.enable_cycles_gpu(sc)
    w = bpy.data.worlds.new(f"{{retexture.TEMP_PREFIX}}W")
    if getattr(w, "node_tree", None) is None:
        w.use_nodes = True
    sc.world = w
    ob.data.materials.clear()

    bc = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, cage, "DIFFUSE", res=256, samples=4)
    ao = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, cage, "AO", res=256, samples=4)
    nrm = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, cage, "NORMAL", res=256, samples=4)
    rgh = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, cage, "ROUGHNESS", res=256, samples=4)
    disp = retexture.bake_selected_to_active_pass(sc, ob_hi, ob, cage, "EMIT", res=256, samples=4)

    ink = np.zeros((256, 256), dtype=np.float32)
    ink[100:156, 112:144] = 1.0
    h_src = retexture.build_vcarve_height_profile(ink)
    h16, stats = retexture.inject_substance_engraving_maps(bc, nrm, disp, rgh, ao, h_src, ink, (0.05, 0.45, 0.65, 0.95))
    uv_boxes = retexture.collect_region_uv_boxes(ob, lambda f: "front" if f.normal.y < -0.5 else "other")
    flat_audit = retexture.audit_no_flat_untextured_regions(bc, uv_boxes)

    tex_dir = Path(r"{tex_dir}")
    met = np.zeros((256, 256, 4), dtype=np.float32); met[:, :, 3] = 1.0
    paths = {{
        "BaseColor": retexture.save_png_atomic(bc, tex_dir / "Target Monument_BaseColor.png", is_srgb=True),
        "Normal": retexture.save_png_atomic(nrm, tex_dir / "Target Monument_Normal.png"),
        "Displacement": retexture.save_png_atomic(disp, tex_dir / "Target Monument_Displacement.png"),
        "Height": retexture.save_png16_atomic(h16, tex_dir / "Target Monument_Height.png"),
        "Roughness": retexture.save_png_atomic(rgh, tex_dir / "Target Monument_Roughness.png"),
        "Metallic": retexture.save_png_atomic(met, tex_dir / "Target Monument_Metallic.png"),
        "AO": retexture.save_png_atomic(ao, tex_dir / "Target Monument_AO.png"),
    }}
    retexture.wire_substance_pbr_material(ob, "Target Monument", paths)

save_info = retexture.save_source_blend_safely(in_place=True, backup=True)
ctx_after = retexture.inspect_source_blend_context(ob)
leftover_tmp = [o.name for o in bpy.data.objects if o.name.startswith(retexture.TEMP_PREFIX)]
Path(r"{report_json}").write_text(json.dumps({{
    "ctx_before": ctx_before,
    "ctx_after": ctx_after,
    "save_info": save_info,
    "stats": stats,
    "flat_audit": flat_audit,
    "leftover_tmp": leftover_tmp,
    "has_sibling": "Sibling_Building" in bpy.data.objects,
    "has_second_scene": "Secondary_Scene" in bpy.data.scenes,
}}, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )
            rc2 = subprocess.call(
                [sys.executable, "-m", "velum_forge.cli", "run", str(run_py), "--blend", str(src_blend)],
                cwd=str(REPO_ROOT),
            )
            self.assertEqual(rc2, 0)
            rep = json.loads(report_json.read_text(encoding="utf-8"))

            # Verify 100% source project preservation (including color management, units & target transform)!
            self.assertEqual(rep["ctx_after"]["scene_name"], "NxG_Custom")
            self.assertEqual(rep["ctx_after"]["render_engine"], "BLENDER_EEVEE")
            self.assertEqual(rep["ctx_after"]["view_transform"], rep["ctx_before"]["view_transform"])
            self.assertEqual(rep["ctx_after"]["look"], rep["ctx_before"]["look"])
            self.assertAlmostEqual(rep["ctx_after"]["unit_scale"], 0.1, places=5)
            self.assertEqual(rep["ctx_after"]["length_unit"], "CENTIMETERS")
            self.assertEqual(rep["ctx_after"]["workspaces"], rep["ctx_before"]["workspaces"])
            self.assertTrue(rep["has_sibling"])
            self.assertTrue(rep["has_second_scene"])
            self.assertEqual(rep["leftover_tmp"], [])
            # Verify flat-region audit detects engraved front (textured) vs flat un-textured 'other'
            self.assertIn("front", rep["flat_audit"]["regions"])
            self.assertTrue(rep["flat_audit"]["regions"]["front"]["textured_ok"])
            self.assertIn("other", rep["flat_audit"]["flat_regions"])
            # Verify target transform, collection, single UVMap & Substance3d PBR material
            tgt_after = rep["ctx_after"]["target_object"]
            self.assertEqual(tgt_after["location"], [0.0, 15.0, 0.75])
            self.assertEqual(tgt_after["collections"], ["Target Collection"])
            self.assertEqual(tgt_after["uv_layers"], ["UVMap"])
            self.assertEqual(tgt_after["materials"], ["Target Monument"])
            # Verify in-place save + timestamped safety backup + 16-bit Height map
            self.assertTrue(rep["save_info"]["in_place"])
            self.assertTrue(Path(rep["save_info"]["backup_blend"]).is_file())
            self.assertTrue((tex_dir / "Target Monument_Height.png").is_file())
            self.assertLessEqual(rep["stats"]["normal_r_range"][0], 20)
            self.assertGreaterEqual(rep["stats"]["normal_r_range"][1], 235)

    def test_live_blender_mcp_hybrid_helpers_and_docs(self) -> None:
        # 1. Inspect snippet compiles cleanly & reads filepath, is_dirty, active_object, selected_meshes
        sn_inspect = retex.build_mcp_inspect_snippet()
        compile(sn_inspect, "<mcp_inspect>", "exec")
        for tok in ("bpy.data.filepath", "bpy.data.is_dirty", "selected_meshes", "active_object"):
            self.assertIn(tok, sn_inspect)

        # 2. Live reload snippet (`revert_if_clean` + `reload_images`) compiles cleanly & guards dirty edits
        sn_revert = retex.build_mcp_live_reload_snippet(Path("D:/Blender/Project_Test.blend"), mode="revert_if_clean")
        compile(sn_revert, "<mcp_revert>", "exec")
        for tok in ("dirty_unsaved_edits", "different_file", "bpy.ops.wm.revert_mainfile()"):
            self.assertIn(tok, sn_revert)

        sn_imgs = retex.build_mcp_live_reload_snippet(Path("D:/Blender/Project_Test.blend"), mode="reload_images")
        compile(sn_imgs, "<mcp_reload_images>", "exec")
        self.assertIn("im.reload()", sn_imgs)
        self.assertIn("tag_redraw()", sn_imgs)

        with self.assertRaises(ValueError):
            retex.build_mcp_live_reload_snippet("a.blend", mode="invalid_mode")

        # 3. Skill, rules, and Blender 5.3 gotchas document the Live Blender MCP Hybrid Protocol & metallic EMIT bake
        skill_txt = (REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-in-place-retexture" / "SKILL.md").read_text(encoding="utf-8")
        for tok in ("build_mcp_inspect_snippet", "build_mcp_live_reload_snippet", "revert_mainfile", "get_viewport_screenshot", "EMIT"):
            self.assertIn(tok, skill_txt)

        gotchas_txt = (REPO_ROOT / "docs" / "BLENDER_52_GOTCHAS.md").read_text(encoding="utf-8")
        for tok in ("BaseColor * (1.0 - Metallic)", "MULTIPLE_SCATTERING", "NISHITA"):
            self.assertIn(tok, gotchas_txt)

        for rule_p in (REPO_ROOT / "AGENTS.md", REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md"):
            rt = rule_p.read_text(encoding="utf-8")
            self.assertIn("build_mcp_inspect_snippet", rt)
            self.assertIn("build_mcp_live_reload_snippet", rt)
            self.assertIn("create_roblox_safe_3d_text_rows", rt)
            self.assertIn("compute_flush_text_z", rt)
            self.assertLess(len(rt.encode("utf-8")), 24000)

        # 4. Roblox-safe (<20k-tri) flush 3D Blender FONT pure-Python helpers
        self.assertAlmostEqual(retex.compute_flush_text_z(-0.005, 0.0014, face_normal_sign=-1), -0.0064, places=6)
        self.assertAlmostEqual(retex.compute_flush_text_z(0.005, 0.0014, face_normal_sign=+1), 0.0064, places=6)
        sample_lines = [(f"LINE {i:02d} ARLINGTON CEMETERY HISTORICAL MARKER TEXT", True) for i in range(10)] + [
            ("OWNERSHIP AND MAINTENANCE.", False)
        ]
        chunks = retex.partition_text_rows_by_char_budget(sample_lines, max_chars_per_chunk=160)
        self.assertGreaterEqual(len(chunks), 4)
        self.assertFalse(chunks[-1][3])  # final short line stays LEFT-aligned separate from FLUSH lines
        self.assertTrue(all(c[3] for c in chunks[:-1]))
        self.assertEqual(sum(c[1] - c[0] for c in chunks), len(sample_lines))

    def test_1to1_3d_overlay_reference_measurement_and_ghost_diff_audit(self) -> None:
        """Verify 1:1 bbox/arc measurement, font solver, and hard Ghost/Red-Cyan Diff QA gate."""
        h, w = 256, 256
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx, cy = 128.0, 128.0
        rr = np.hypot(xx - cx, yy - cy)
        ang = (np.rad2deg(np.arctan2(yy - cy, xx - cx)) + 360.0) % 360.0

        def _synth_medallion(
            *,
            texas_x0: int,
            texas_x1: int,
            texas_y0: int,
            texas_y1: int,
            arc_half_span: float,
            arc_r0: float,
            arc_r1: float,
            star_rad: float,
        ) -> np.ndarray:
            img = np.full((h, w), 0.72, dtype=np.float32)
            # Annular channel between r=82..114
            chan = (rr >= 82.0) & (rr <= 114.0)
            img[chan] = 0.56
            # Dark "TEXAS" lettering block inside center ROI
            img[texas_y0:texas_y1, texas_x0:texas_x1] = 0.16
            # Curved "TEXAS HISTORICAL COMMISSION" arc band centered at top (270 deg)
            a_lo = 270.0 - arc_half_span
            a_hi = 270.0 + arc_half_span
            in_arc = (rr >= arc_r0) & (rr <= arc_r1) & (ang >= a_lo) & (ang <= a_hi)
            # Simulate discrete letters along arc
            letter_stripes = (((ang - a_lo) % 7.0) < 4.5)
            img[in_arc & letter_stripes] = 0.94
            # Bottom 3 bright stars around 90 deg (70, 90, 110 deg)
            for s_ang in (70.0, 90.0, 110.0):
                sx = cx + 98.0 * np.cos(np.deg2rad(s_ang))
                sy = cy + 98.0 * np.sin(np.deg2rad(s_ang))
                img[np.hypot(xx - sx, yy - sy) <= star_rad] = 0.96
            return img

        ref = _synth_medallion(
            texas_x0=84, texas_x1=172, texas_y0=116, texas_y1=142,
            arc_half_span=92.0, arc_r0=88.0, arc_r1=108.0, star_rad=9.0,
        )
        # 1. Exact measurements on reference
        m_tex = retex.measure_reference_element_bbox(ref, (64, 96, 192, 160), polarity="dark")
        self.assertTrue(m_tex["found"])
        self.assertAlmostEqual(m_tex["width_px"], 88.0, delta=3.0)
        self.assertAlmostEqual(m_tex["height_px"], 26.0, delta=3.0)
        self.assertAlmostEqual(m_tex["center_rel"][0], 0.5, delta=0.03)

        m_arc = retex.measure_reference_arc_band(ref, (cx, cy), 82.0, 114.0, angle_range_deg=(170.0, 370.0), polarity="bright")
        self.assertTrue(m_arc["found"])
        self.assertAlmostEqual(m_arc["span_deg"], 184.0, delta=6.0)
        self.assertGreaterEqual(m_arc["radial_fill_ratio"], 0.50)

        # 2. Font solver closes height + width simultaneously
        solved = retex.fit_font_params_to_bbox(
            cur_w=60.0, cur_h=18.0, target_w=88.0, target_h=26.0,
            cur_size=0.04, cur_space_character=1.0, char_count=5,
        )
        self.assertAlmostEqual(solved["predicted_h"], 26.0, delta=0.1)
        self.assertAlmostEqual(solved["predicted_w"], 88.0, delta=0.1)
        self.assertGreater(solved["size"], 0.05)

        regions = [
            {"name": "TEXAS", "kind": "bbox", "roi": (64, 96, 192, 160), "polarity": "dark"},
            {"name": "HEADER_ARC", "kind": "arc", "center_xy": (cx, cy), "r_inner_px": 82.0, "r_outer_px": 114.0, "angle_range_deg": (170.0, 370.0), "polarity": "bright"},
            {"name": "STARS", "kind": "bbox", "roi": (80, 206, 176, 244), "polarity": "bright"},
        ]

        with tempfile.TemporaryDirectory() as td:
            # 3. Close match PASSES and writes 4-panel Ghost + Red/Cyan Diff PNG
            ren_good = _synth_medallion(
                texas_x0=85, texas_x1=171, texas_y0=116, texas_y1=142,
                arc_half_span=90.0, arc_r0=88.5, arc_r1=107.5, star_rad=8.8,
            )
            diff_ok = Path(td) / "diff_pass.png"
            rep_ok = retex.audit_3d_overlay_vs_reference(ref, ren_good, regions, out_diff_path=diff_ok)
            self.assertTrue(rep_ok["passed"], rep_ok["errors"])
            self.assertTrue(diff_ok.is_file())

            # 4. Flawed overlay (too small & left-shifted TEXAS, short/thin 140-deg arc, tiny stars) MUST FAIL HARD!
            ren_bad = _synth_medallion(
                texas_x0=74, texas_x1=136, texas_y0=120, texas_y1=138,
                arc_half_span=68.0, arc_r0=93.0, arc_r1=103.0, star_rad=5.0,
            )
            diff_fail = Path(td) / "diff_fail.png"
            rep_fail = retex.audit_3d_overlay_vs_reference(ref, ren_bad, regions, out_diff_path=diff_fail)
            self.assertFalse(rep_fail["passed"])
            self.assertFalse(rep_fail["regions"]["TEXAS"]["passed"])
            self.assertFalse(rep_fail["regions"]["HEADER_ARC"]["passed"])
            self.assertFalse(rep_fail["regions"]["STARS"]["passed"])
            self.assertGreaterEqual(len(rep_fail["errors"]), 5)
            self.assertTrue(diff_fail.is_file())

    def test_uv_anisotropic_stretch_texel_balance_and_gpu_reload_guards(self) -> None:
        """Verify isotropic stretch math, EEVEE gl_free/DRAW_WIN_SWAP reload snippet, and Wave-7 docs."""
        # 1. Exact 1:1 isotropic quad -> stretch == 1.0
        v3_rim = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 0.0, 0.022), (0.0, 0.0, 0.022)]
        u2_iso = [(0.0, 0.0), (0.5, 0.0), (0.5, 0.011), (0.0, 0.011)]
        self.assertAlmostEqual(retex.compute_polygon_uv_stretch_ratio(v3_rim, u2_iso), 1.0, places=5)

        # 2. Squashed 25x outer rim -> detected as ~25x stretch (> 2.2x)
        u2_stretched = [(0.0, 0.0), (0.25, 0.0), (0.25, 0.1375), (0.0, 0.1375)]
        st_bad = retex.compute_polygon_uv_stretch_ratio(v3_rim, u2_stretched)
        self.assertGreater(st_bad, 20.0)

        # 3. Live MCP image reload snippet flushes EEVEE GPU handles + pumps DRAW_WIN_SWAP
        sn_imgs = retex.build_mcp_live_reload_snippet("a.blend", mode="reload_images")
        compile(sn_imgs, "<mcp_reload_gpu>", "exec")
        self.assertIn("gl_free()", sn_imgs)
        self.assertIn("DRAW_WIN_SWAP", sn_imgs)

        # 4. Docs, skill & rules codify zero-stretch UV, back texel balance, unified frame & dual MCP protocols
        gotchas_txt = (REPO_ROOT / "docs" / "BLENDER_52_GOTCHAS.md").read_text(encoding="utf-8")
        for tok in ("gl_free", "DRAW_WIN_SWAP", "ahujasid/blender-mcp", "lab_blender_org.mcp", "audit_uv_anisotropic_stretch", "audit_region_texel_density_balance"):
            self.assertIn(tok, gotchas_txt)

        skill_txt = (REPO_ROOT / "plugins" / "velum-forge" / "skills" / "velum-in-place-retexture" / "SKILL.md").read_text(encoding="utf-8")
        for tok in (
            "unwrap_side_strip_isotropic",
            "audit_uv_anisotropic_stretch",
            "audit_region_texel_density_balance",
            "audit_uv_material_island_isolation",
            "connect_displacement=False",
            "audit_3d_overlay_vs_reference",
        ):
            self.assertIn(tok, skill_txt)

        # 5. EEVEE 8-bit displacement default OFF + isolated material UV box check (prevents staircase teeth!)
        import inspect
        sig = inspect.signature(retex.wire_substance_pbr_material)
        self.assertFalse(sig.parameters["connect_displacement"].default)

        iso_ok = retex.check_uv_box_isolation(
            {"front": (0.01, 0.34, 0.45, 0.98), "back": (0.47, 0.34, 0.91, 0.98), "med_chan": (0.01, 0.17, 0.15, 0.31)},
            min_gap_uv=0.008,
        )
        self.assertTrue(iso_ok["passed"], iso_ok["errors"])

        iso_bad = retex.check_uv_box_isolation(
            {"med_raised": (0.01, 0.01, 0.27, 0.27), "med_chan": (0.04, 0.04, 0.24, 0.24)},
            min_gap_uv=0.008,
        )
        self.assertFalse(iso_bad["passed"])
        self.assertEqual(len(iso_bad["errors"]), 1)

        # 6. Clamped word-space-only justification math (NEVER align_x='FLUSH' or 5x word rivers!)
        base_k, rem_k = retex.compute_word_only_space_kerning(0.5754, 0.6540, 8, 0.0001288)
        self.assertGreater(base_k, 0)
        self.assertLess(abs(rem_k), 8)
        self.assertAlmostEqual(0.5754 + (base_k * 8 + rem_k) * 0.0001288, 0.6540, delta=0.0002)
        # Short line clamped strictly to <= 1.35x baseline word space (eliminates 5x rivers!)
        clamped_k, clamped_rem = retex.compute_word_only_space_kerning(
            0.515, 0.654, 6, 0.00016, base_word_space_m=0.0066, min_word_ratio=0.92, max_word_ratio=1.35
        )
        self.assertEqual(clamped_rem, 0)
        self.assertLessEqual(0.0066 + clamped_k * 0.00016, 0.0066 * 1.37)
        self.assertIn("justify_text_lines_word_only", skill_txt)
        self.assertIn("audit_3d_text_spacing_consistency", skill_txt)
        self.assertIn("align_x = \"FLUSH\"", gotchas_txt)


if __name__ == "__main__":
    unittest.main()
