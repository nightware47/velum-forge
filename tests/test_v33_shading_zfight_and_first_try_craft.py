"""Velum Forge v3.3 Comprehensive Regression & Verification Suite.

Covers all 4 Velum Forge v3.3 deliverables:
  1. Smooth Rounded Shading + Non-Destructive Modifier Stack (`vflib.geo.apply_smooth_rounded_shading`,
     `clear_sharp_edges`, `add_edge_split`, `copy_shading_modifiers`, `export.export_animated_glb`,
     `qa_check._mesh_world` EDGE_SPLIT-safe topology, and `shading-modifier-hygiene-audit`).
  2. Generalized Annular Slab / Ceiling / Floor Seam & Hole Audit (`floor-ring-seam-audit` /
     `audit_annular_slab_ring_seams`), Coplanar Z-Fighting & Open-Hole Audit
     (`coplanar-zfighting-and-hole-audit`, `resolve_coplanar_zfighting_faces`,
     `build_welded_opening_fascia_bmesh`), and Trim/Pilaster/Jamb Alignment Audit
     (`arch-trim-alignment-audit`).
  3. First-Try Image-7 Realistic Craft Standard (`first-try-craft-realism-audit`, Stage 0
     `component_craft_manifest` across ALL 8 categories, continuous curved UV enforcement,
     upgraded `add_molded_shell_chair_bmesh`, 12-slot `contact_sheet_seam_macros.png`, and
     `review.py` <= 4.9/10 severe caps).
  4. Docs, Skills, Gotcha #31, and byte-identical `AGENTS.md` (< 20,000 B, LF-only, 0 emojis).
"""

from __future__ import annotations

import hashlib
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

from velum_forge import brief, review
from velum_forge.doctor import find_blender_exe
from velum_forge.genres import registry


def _vforge_cmd(*args: str) -> list[str]:
    exe = REPO_ROOT / ".venv" / "Scripts" / "vforge.exe"
    if exe.is_file():
        return [str(exe), *args]
    return [sys.executable, "-m", "velum_forge.cli", *args]


class TestV33ShadingZFightAndFirstTryCraft(unittest.TestCase):
    def test_v33_exports_wiring_12slot_macros_and_docs_parity(self) -> None:
        # 1. Module exports
        integrity_txt = (REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py").read_text(encoding="utf-8")
        for fn in (
            "audit_shading_modifier_hygiene",
            "audit_annular_slab_ring_seams",
            "audit_coplanar_zfighting_and_holes",
            "audit_arch_trim_alignment",
            "audit_first_try_craft_realism",
        ):
            self.assertIn(fn, integrity_txt, f"integrity.py missing export {fn}")

        geo_txt = (REPO_ROOT / "engine" / "blender" / "vflib" / "geo.py").read_text(encoding="utf-8")
        for fn in (
            "def clear_sharp_edges(",
            "def add_edge_split(",
            "def apply_smooth_rounded_shading(",
            "def copy_shading_modifiers(",
            "resolve_coplanar_zfighting_faces",
            "build_welded_opening_fascia_bmesh",
        ):
            self.assertIn(fn, geo_txt, f"geo.py missing {fn}")

        arch_txt = (REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py").read_text(encoding="utf-8")
        for fn in (
            "resolve_coplanar_zfighting_faces",
            "build_welded_opening_fascia_bmesh",
        ):
            self.assertIn(f'"{fn}"', arch_txt, f"arch.py missing __all__ export {fn}")

        # 2. qa_check.py wiring & EDGE_SPLIT-safe _mesh_world
        qa_txt = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        for tok in (
            "_SHADING_ONLY_MOD_TYPES",
            "shading-modifier-hygiene-audit:",
            "coplanar-zfighting-and-hole-audit:",
            "arch-trim-alignment-audit:",
            "first-try-craft-realism-audit:",
            '"shading_modifier_hygiene"',
            '"coplanar_zfighting_and_holes"',
            '"arch_trim_alignment"',
            '"first_try_craft_realism"',
        ):
            self.assertIn(tok, qa_txt, f"qa_check.py missing v3.3 wiring {tok}")

        # 3. 12-slot seam macro sheet in qa_pipeline.py
        qp_txt = (REPO_ROOT / "engine" / "blender" / "qa_pipeline.py").read_text(encoding="utf-8")
        for slot in (
            '"balustrade_cap"',
            '"stair_arrival"',
            '"floor_ring_wire"',
            '"chair_underside"',
            '"beam_ends"',
            '"tableware_macro"',
            '"sill_mullion"',
            '"plaque_mount"',
            '"ceiling_ring_wire"',
            '"stairwell_fascia"',
            '"pilaster_trim_jamb"',
            '"hero_prop_shading"',
        ):
            self.assertIn(slot, qp_txt, f"qa_pipeline.py missing 12-slot seam macro {slot}")

        # 4. Docs, Gotcha #31, Cheatsheet #12, Skills & byte-identical AGENTS.md (< 20,000 B)
        gotchas = (REPO_ROOT / "docs" / "BLENDER_52_GOTCHAS.md").read_text(encoding="utf-8")
        for tok in ("## 31.", "apply_smooth_rounded_shading", "EDGE_SPLIT", "WEIGHTED_NORMAL", "MikkTSpace"):
            self.assertIn(tok, gotchas, f"BLENDER_52_GOTCHAS.md missing {tok}")

        cheat = (REPO_ROOT / "docs" / "V30_API_CHEATSHEET.md").read_text(encoding="utf-8")
        for tok in (
            "## 12.",
            "geo.apply_smooth_rounded_shading",
            "arch.resolve_coplanar_zfighting_faces",
            "arch.build_welded_opening_fascia_bmesh",
            "integrity.audit_shading_modifier_hygiene",
            "integrity.audit_coplanar_zfighting_and_holes",
            "integrity.audit_arch_trim_alignment",
            "integrity.audit_first_try_craft_realism",
        ):
            self.assertIn(tok, cheat, f"V30_API_CHEATSHEET.md missing {tok}")

        root_md = (REPO_ROOT / "AGENTS.md").read_bytes()
        plug_md = (REPO_ROOT / "plugins" / "velum-forge" / "rules" / "AGENTS.md").read_bytes()
        self.assertEqual(hashlib.sha256(root_md).hexdigest(), hashlib.sha256(plug_md).hexdigest())
        self.assertLess(len(root_md), 20000)
        self.assertEqual(root_md.count(b"\r"), 0)
        txt_md = root_md.decode("utf-8")
        for tok in (
            "apply_smooth_rounded_shading",
            "shading-modifier-hygiene-audit",
            "coplanar-zfighting-and-hole-audit",
            "arch-trim-alignment-audit",
            "first-try-craft-realism-audit",
            "component_craft_manifest",
            "resolve_coplanar_zfighting_faces",
            "build_welded_opening_fascia_bmesh",
        ):
            self.assertIn(tok, txt_md, f"AGENTS.md missing v3.3 token {tok}")

    def test_v33_component_craft_manifest_all_8_categories_and_review_caps(self) -> None:
        all_kinds = ("building", "prop", "weapon", "vehicle", "ugc", "organic", "cad", "retexture")
        for kind in all_kinds:
            man = brief.build_default_component_craft_manifest(kind, detail_tier="high")
            self.assertIsInstance(man, list)
            self.assertGreaterEqual(len(man), 1, f"Empty craft manifest for kind={kind}")
            for entry in man:
                self.assertIn("component_id", entry)
                self.assertIn("match_token", entry)
                self.assertGreaterEqual(int(entry["min_faces"]), 32)
                self.assertGreaterEqual(len(entry["required_subparts"]), 3)
                self.assertIn("apply_smooth_rounded_shading", entry["shading_modifier_stack"])
            meth = registry.resolve_methodology(kind)
            self.assertIn("shading-modifier-hygiene-audit", meth.enabled_audits)
            self.assertIn("first-try-craft-realism-audit", meth.enabled_audits)
            if kind == "building":
                self.assertIn("coplanar-zfighting-and-hole-audit", meth.enabled_audits)
                self.assertIn("arch-trim-alignment-audit", meth.enabled_audits)

        with tempfile.TemporaryDirectory() as td:
            ad = Path(td) / "dining_room_v33"
            ad.mkdir(parents=True)
            bdoc = brief.build_asset_brief(
                ad, kind="building", subcategory="hospitality_cafe", prompt="Revolving restaurant",
                run_ref_analysis=False, allow_no_refs=True,
            )
            self.assertIn("component_craft_manifest", bdoc)
            self.assertGreaterEqual(len(bdoc["component_craft_manifest"]), 3)
            prop_md = (ad / "PROPORTION_SHEET.md").read_text(encoding="utf-8")
            self.assertIn("## 4B. First-Try Image-7 Component Craft & Shading Manifest", prop_md)

        # Verify review.py severe rating caps <= 4.9/10 for ALL 4 new v3.3 audits (and <= 3.5 with >= 3)
        cfg = review.normalize_review_config({"require_zero_qa_errors": True})
        for tag in (
            "shading-modifier-hygiene-audit: Chair has 120 sharp edges",
            "coplanar-zfighting-and-hole-audit: Fascia overlaps Ceiling",
            "arch-trim-alignment-audit: Brass trim protrudes 14mm past Pilaster",
            "first-try-craft-realism-audit: Primitive placeholder box on DiningChair",
        ):
            sc1 = review.score_qa_report({"pass": False, "errors": [tag], "warnings": []}, cfg=cfg)
            self.assertLessEqual(sc1["rating_cap"], 4.9, f"Expected <= 4.9 cap for {tag}, got {sc1}")

        sc3 = review.score_qa_report(
            {
                "pass": False,
                "errors": [
                    "shading-modifier-hygiene-audit: err1",
                    "coplanar-zfighting-and-hole-audit: err2",
                    "arch-trim-alignment-audit: err3",
                ],
                "warnings": [],
            },
            cfg=cfg,
        )
        self.assertLessEqual(sc3["rating_cap"], 3.5)

    def test_v33_shading_seams_zfight_trim_and_first_try_craft_in_blender(self) -> None:
        if not find_blender_exe():
            self.skipTest("Blender executable not found on PATH / install dirs")

        blender_script = r'''
import json
import math
import os
import bmesh
import bpy
from mathutils import Matrix, Vector

from vflib import arch, export, geo, integrity, mats, props, quadflow
import qa_check

out_path = os.environ["VF_V33_TEST_OUT"]
tmp_dir = os.environ["VF_V33_TMP_DIR"]
res = {}


def _clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def _mk_mat(name, rgba=(0.6, 0.5, 0.4, 1.0), rough=0.45, metal=0.0):
    m = bpy.data.materials.new(name)
    if getattr(m, "node_tree", None) is None:
        m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = rgba
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    return m


def _count_sharp_edges(me):
    attr = me.attributes.get("sharp_edge")
    if attr is None or len(attr.data) != len(me.edges):
        return 0
    buf = [False] * len(me.edges)
    attr.data.foreach_get("value", buf)
    return int(sum(1 for v in buf if v))


def _make_beveled_block(name, size=(0.6, 0.4, 0.3), loc=(0.0, 0.0, 0.15), bevel_w=0.015, segs=2, col=None):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts[:])
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=bevel_w, segments=segs, affect="EDGES", clamp_overlap=True)
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    (col or bpy.context.scene.collection).objects.link(ob)
    return ob


# ==============================================================================
# TEST A: apply_smooth_rounded_shading, copy_shading_modifiers, QA safety & GLB roundtrip
# ==============================================================================
_clear_scene()
col = bpy.context.scene.collection
m_wood = _mk_mat("M_Wood_V33", (0.28, 0.18, 0.12, 1.0), rough=0.42)
ob_p = _make_beveled_block("Hero_BeveledCabinet", size=(0.8, 0.5, 0.6), loc=(0.0, 0.0, 0.30), bevel_w=0.02, segs=3, col=col)
ob_p.data.materials.append(m_wood)

# Intentionally stamp sharp_edge marks and flat shading first
bm_s = bmesh.new()
bm_s.from_mesh(ob_p.data)
for e in bm_s.edges:
    e.smooth = False
for f in bm_s.faces:
    f.smooth = False
bm_s.to_mesh(ob_p.data)
bm_s.free()
sharp_before = _count_sharp_edges(ob_p.data)

geo.apply_smooth_rounded_shading(ob_p, split_angle_deg=35.0, weighted_normal_weight=50, keep_sharp=False)
sharp_after = _count_sharp_edges(ob_p.data)
mod_types = [md.type for md in ob_p.modifiers]
es_mod = next((md for md in ob_p.modifiers if md.type == "EDGE_SPLIT"), None)
wn_mod = next((md for md in ob_p.modifiers if md.type == "WEIGHTED_NORMAL"), None)
all_smooth = all(p.use_smooth for p in ob_p.data.polygons)

# Copy shading modifiers onto a linked instance
ob_inst = bpy.data.objects.new("Hero_BeveledCabinet_Inst", ob_p.data)
ob_inst.location = (2.0, 0.0, 0.30)
col.objects.link(ob_inst)
copied = geo.copy_shading_modifiers(ob_p, ob_inst)
inst_mod_types = [md.type for md in ob_inst.modifiers]

# QA check must see 0 boundary_edges, 0 duplicate_verts, 1 island despite live EDGE_SPLIT!
qa_p = qa_check.run(objects=[ob_p.name], profile="game", detail_tier="standard", uv=False)
ob_metrics = qa_p["objects"][ob_p.name]

# GLB export roundtrip with export_apply=True default
glb_path = os.path.join(tmp_dir, "smooth_prop_v33.glb")
export.export_animated_glb(glb_path, [ob_p])
bpy.ops.import_scene.gltf(filepath=glb_path)
imp_obs = [o for o in bpy.context.scene.objects if o.type == "MESH" and o not in (ob_p, ob_inst)]
imp_top_err_deg = 999.0
if imp_obs:
    imp_me = imp_obs[0].data
    # Check flat top-cap polygon loop normals match world +Z within < 2 deg!
    top_errs = []
    for p in imp_me.polygons:
        if p.normal.z > 0.99:
            for li in p.loop_indices:
                ln = imp_me.loops[li].normal
                ang = math.degrees(math.acos(max(-1.0, min(1.0, float(ln.dot(Vector((0.0, 0.0, 1.0))))))))
                top_errs.append(ang)
    if top_errs:
        imp_top_err_deg = max(top_errs)

res["A_shading_stack"] = {
    "sharp_before": sharp_before,
    "sharp_after": sharp_after,
    "mod_types": mod_types,
    "es_use_angle": bool(es_mod and es_mod.use_edge_angle),
    "es_use_sharp": bool(es_mod and es_mod.use_edge_sharp),
    "wn_keep_sharp": bool(wn_mod and wn_mod.keep_sharp),
    "wn_weight": int(wn_mod.weight) if wn_mod else -1,
    "all_smooth": all_smooth,
    "copied_ok": bool(copied),
    "inst_mod_types": inst_mod_types,
    "qa_boundary_edges": ob_metrics["boundary_edges"],
    "qa_duplicate_verts": ob_metrics["duplicate_verts"],
    "qa_islands": ob_metrics["islands"],
    "qa_shading_viols": qa_p["arch_audits"]["shading_modifier_hygiene"],
    "glb_exists": os.path.isfile(glb_path),
    "glb_top_normal_max_err_deg": round(imp_top_err_deg, 3),
}


# ==============================================================================
# TEST B: shading-modifier-hygiene-audit (FAIL sharp, FAIL reversed, FAIL flat, PASS smooth, PASS exempt)
# ==============================================================================
_clear_scene()
col = bpy.context.scene.collection
ob_sharp = _make_beveled_block("DiningChair_Sharp", col=col)
bm_x = bmesh.new()
bm_x.from_mesh(ob_sharp.data)
for e in bm_x.edges:
    e.smooth = False
bm_x.to_mesh(ob_sharp.data)
bm_x.free()
v_sharp = integrity.audit_shading_modifier_hygiene([ob_sharp])

ob_rev = _make_beveled_block("DiningChair_ReversedStack", col=col)
geo.clear_sharp_edges(ob_rev)
ob_rev.modifiers.new("VF_WeightedNormal", "WEIGHTED_NORMAL")
ob_rev.modifiers.new("VF_EdgeSplit", "EDGE_SPLIT")
v_rev = integrity.audit_shading_modifier_hygiene([ob_rev])

ob_nomod = _make_beveled_block("DiningChair_NoMods", col=col)
geo.clear_sharp_edges(ob_nomod)
for p in ob_nomod.data.polygons:
    p.use_smooth = False
v_nomod = integrity.audit_shading_modifier_hygiene([ob_nomod], require_modifiers=True)

ob_good_prop = _make_beveled_block("DiningChair_Clean", col=col)
props.finalize_prop_object(ob_good_prop, split_angle_deg=35.0)
v_good = integrity.audit_shading_modifier_hygiene([ob_good_prop], require_modifiers=True)

ob_exempt = _make_beveled_block("CAD_Bracket_Exempt", col=col)
ob_exempt["vf_cad_brep"] = True
ob_exempt["vf_allow_sharp_edges"] = True
v_exempt = integrity.audit_shading_modifier_hygiene([ob_exempt], require_modifiers=True)

res["B_shading_audit"] = {
    "sharp_count": len(v_sharp),
    "rev_count": len(v_rev),
    "nomod_count": len(v_nomod),
    "good_count": len(v_good),
    "exempt_count": len(v_exempt),
}


# ==============================================================================
# TEST C: Generalized Annular Slab / Ceiling Ring Seam Audit (Images 2 & 3)
# ==============================================================================
_clear_scene()
col = bpy.context.scene.collection

def _make_annular_ceiling_patch(name, r_in, r_out, z_bot, thick, segs):
    bm = bmesh.new()
    # Downward-facing ceiling slab ring: bottom at z_bot (-Z normal), top at z_bot + thick
    v_bi, v_bo, v_ti, v_to = [], [], [], []
    for i in range(segs):
        a = math.tau * i / segs
        ca, sa = math.cos(a), math.sin(a)
        v_bi.append(bm.verts.new((r_in * ca, r_in * sa, z_bot)))
        v_bo.append(bm.verts.new((r_out * ca, r_out * sa, z_bot)))
        v_ti.append(bm.verts.new((r_in * ca, r_in * sa, z_bot + thick)))
        v_to.append(bm.verts.new((r_out * ca, r_out * sa, z_bot + thick)))
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((v_bi[i], v_bi[j], v_bo[j], v_bo[i]))  # -Z downward
        bm.faces.new((v_ti[i], v_to[i], v_to[j], v_ti[j]))  # +Z upward
        bm.faces.new((v_bo[i], v_bo[j], v_to[j], v_to[i]))
        bm.faces.new((v_bi[j], v_bi[i], v_ti[i], v_ti[j]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob["vf_arch_role"] = "ceiling_slab"
    col.objects.link(ob)
    return ob

c_in_bad = _make_annular_ceiling_patch("ObsDeck_Ceiling_Inner", 1.8, 4.0, 3.20, 0.12, segs=32)
c_out_bad = _make_annular_ceiling_patch("ObsDeck_Ceiling_Outer", 4.0, 6.5, 3.20, 0.12, segs=48)
v_ceil_bad = integrity.audit_annular_slab_ring_seams([c_in_bad, c_out_bad])

# Non-slab prop named ObsDeck_BarCounter must NOT trigger false positives!
bar_ob = _make_beveled_block("ObsDeck_BarCounter", size=(2.2, 1.4, 1.05), loc=(0.0, 0.0, 0.525), col=col)
v_bar_fp = integrity.audit_annular_slab_ring_seams([bar_ob])

# Clean welded concentric ceiling on ONE locked 48-seg grid
_clear_scene()
col = bpy.context.scene.collection
bm_cw = bmesh.new()
arch.add_concentric_ring_floor_bmesh(
    bm_cw,
    z_top=3.32,
    thickness=0.12,
    rings=[
        {"r_in": 1.8, "r_out": 4.0, "mat_idx": 0, "name": "inner_ceil"},
        {"r_in": 4.0, "r_out": 6.5, "mat_idx": 1, "name": "outer_ceil"},
    ],
    segs=48,
    weld_shared_radii=True,
)
me_cw = bpy.data.meshes.new("ObsDeck_Ceiling_Welded")
bm_cw.to_mesh(me_cw)
bm_cw.free()
c_clean = bpy.data.objects.new("ObsDeck_Ceiling_Welded", me_cw)
c_clean["vf_arch_role"] = "ceiling_slab"
col.objects.link(c_clean)
v_ceil_clean = integrity.audit_annular_slab_ring_seams([c_clean])

res["C_annular_ceiling"] = {
    "bad_count": len(v_ceil_bad),
    "bar_fp_count": len(v_bar_fp),
    "clean_count": len(v_ceil_clean),
}


# ==============================================================================
# TEST D: Coplanar Z-Fighting & Open-Hole Audit + Repair Utilities (Image 4)
# ==============================================================================
_clear_scene()
col = bpy.context.scene.collection

# 1. Stairwell fascia overlapping ceiling slab at 1.8mm coplanar offset -> FAIL
def _make_box_ob(name, lo, hi, role=""):
    bm = bmesh.new()
    cx, cy, cz = 0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1]), 0.5 * (lo[2] + hi[2])
    sx, sy, sz = hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, sz), verts=bm.verts[:])
    bmesh.ops.translate(bm, vec=(cx, cy, cz), verts=bm.verts[:])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    if role:
        ob["vf_arch_role"] = role
    col.objects.link(ob)
    return ob

ceil_slab = _make_box_ob("Ceiling_Slab_D", (-2.0, -2.0, 3.00), (2.0, 2.0, 3.20), role="ceiling_slab")
# Fascia bottom face at Z=3.0018 (1.8mm above ceiling bottom Z=3.0000, same -Z facing, overlapping XY!)
fascia_zf = _make_box_ob("Stairwell_Fascia_ZF", (-0.8, -0.8, 3.0018), (0.8, 0.8, 3.18), role="fascia")
v_zf_bad = integrity.audit_coplanar_zfighting_and_holes([ceil_slab, fascia_zf])

# Fix fascia via resolve_coplanar_zfighting_faces (passing Object directly!)
# Check coplanar z-fighting specifically (check_open_holes=False after stripping hidden cap against ceiling slab)
res_fix = arch.resolve_coplanar_zfighting_faces(fascia_zf, ceil_slab, offset_tol_m=0.0025)
v_zf_after = integrity.audit_coplanar_zfighting_and_holes([ceil_slab, fascia_zf], check_open_holes=False)

# 2. Open rectangular boundary hole in closed architectural bulkhead -> FAIL
bh_ob = _make_box_ob("Stairwell_Bulkhead_Hole", (5.0, -1.0, 2.2), (7.0, 1.0, 3.2), role="bulkhead")
bm_h = bmesh.new()
bm_h.from_mesh(bh_ob.data)
bm_h.faces.ensure_lookup_table()
# Delete front +Y face -> 2.0m x 1.0m open rectangular hole!
front_f = max(bm_h.faces, key=lambda f: float(f.normal.y))
bmesh.ops.delete(bm_h, geom=[front_f], context="FACES")
bm_h.to_mesh(bh_ob.data)
bm_h.free()
v_hole_bad = integrity.audit_coplanar_zfighting_and_holes([bh_ob])

# 3. Welded opening fascia via build_welded_opening_fascia_bmesh around ceiling cutout -> PASS!
bm_wf = bmesh.new()
arch.build_welded_opening_fascia_bmesh(
    bm_wf,
    [(-0.6, -0.6), (0.6, -0.6), (0.6, 0.6), (-0.6, 0.6)],
    z_bot=2.992,
    z_top=3.208,
    wall_thick=0.045,
)
me_wf = bpy.data.meshes.new("Stairwell_Welded_Fascia")
bm_wf.to_mesh(me_wf)
bm_wf.free()
ob_wf = bpy.data.objects.new("Stairwell_Welded_Fascia", me_wf)
ob_wf["vf_arch_role"] = "fascia"
col.objects.link(ob_wf)
v_wf_clean = integrity.audit_coplanar_zfighting_and_holes([ceil_slab, ob_wf])

# 4. Distinct closed solid islands resting flush back-to-back (0.00mm) -> ZERO false positives!
bm_rest = bmesh.new()
bmesh.ops.create_cube(bm_rest, size=1.0, matrix=Matrix.Translation((0.0, 0.0, 0.20)) @ Matrix.Diagonal((0.5, 0.5, 0.04, 1.0)))
bmesh.ops.create_cube(bm_rest, size=1.0, matrix=Matrix.Translation((0.0, 0.0, 0.25)) @ Matrix.Diagonal((0.46, 0.46, 0.06, 1.0)))
me_rest = bpy.data.meshes.new("Seat_Cushion_Resting")
bm_rest.to_mesh(me_rest)
bm_rest.free()
ob_rest = bpy.data.objects.new("Seat_Cushion_Resting", me_rest)
col.objects.link(ob_rest)
v_rest_fp = integrity.audit_coplanar_zfighting_and_holes([ob_rest])

res["D_coplanar_and_holes"] = {
    "zf_bad_count": len(v_zf_bad),
    "zf_deleted_faces": res_fix["deleted_faces"],
    "zf_after_fix_count": len(v_zf_after),
    "hole_bad_count": len(v_hole_bad),
    "welded_fascia_clean_count": len(v_wf_clean),
    "resting_closed_solids_fp_count": len(v_rest_fp),
}


# ==============================================================================
# TEST E: arch-trim-alignment-audit (Image 6: protruding nub, short cornice, jamb daylight slit)
# ==============================================================================
_clear_scene()
col = bpy.context.scene.collection

# Pilaster: X in [-0.10, +0.10], Y in [-0.10, +0.10], Z in [0.0, 3.0]
pilaster = _make_box_ob("Core_Pilaster_A", (-0.10, -0.10, 0.0), (0.10, 0.10, 3.0), role="pilaster")
# 1. Protruding thin brass trim sticking 14mm past pilaster X=+0.10 -> ends at X=+0.114!
nub_trim = _make_box_ob("Core_Brass_Trim_Nub", (-1.00, 0.06, 1.50), (0.114, 0.095, 1.53), role="trim_belt")
v_nub = integrity.audit_arch_trim_alignment([pilaster, nub_trim])

# 2. Short baseboard running along Core_Wall_B and stopping 18mm short of Core_Pilaster_B (X=-0.10) -> FAIL!
_clear_scene()
col = bpy.context.scene.collection
wall_b = _make_box_ob("Core_Wall_B", (-1.40, -0.10, 0.0), (-0.10, 0.07, 3.0), role="wall_shell")
pilaster2 = _make_box_ob("Core_Pilaster_B", (-0.10, -0.10, 0.0), (0.10, 0.12, 3.0), role="pilaster")
short_bb = _make_box_ob("Core_Baseboard_Short", (-1.20, 0.07, 0.0), (-0.118, 0.095, 0.10), role="baseboard")
v_short = integrity.audit_arch_trim_alignment([wall_b, pilaster2, short_bb])

# 3. Door jamb with 9mm vertical daylight slit next to wall!
_clear_scene()
col = bpy.context.scene.collection
wall_j = _make_box_ob("Core_Wall_J", (-1.50, -0.10, 0.0), (0.00, 0.10, 3.0), role="wall_shell")
jamb_bad = _make_box_ob("Entry_Door_Jamb_Slit", (0.009, -0.09, 0.0), (0.079, 0.09, 2.2), role="door_frame")
v_jamb = integrity.audit_arch_trim_alignment([wall_j, jamb_bad])

# 4. Clean flush trim + flush jamb + excluded furniture/mullion/sill -> ZERO violations!
_clear_scene()
col = bpy.context.scene.collection
pilaster_ok = _make_box_ob("Core_Pilaster_OK", (-0.10, -0.10, 0.0), (0.10, 0.10, 3.0), role="pilaster")
bb_ok = _make_box_ob("Core_Baseboard_OK", (-1.20, 0.07, 0.0), (-0.10, 0.095, 0.10), role="baseboard")
jamb_ok = _make_box_ob("Entry_Door_Jamb_OK", (0.10, -0.09, 0.0), (0.17, 0.09, 2.2), role="door_frame")
# Non-trim zone-prefixed objects must be ignored
sill_skip = _make_box_ob("ObsDeck_PerimeterSill", (-1.20, -1.00, 0.70), (-0.115, -0.95, 0.75))
mull_skip = _make_box_ob("SphereRest_MinorMullions", (-1.20, -2.00, 0.0), (-0.115, -1.96, 0.08))
v_trim_ok = integrity.audit_arch_trim_alignment([pilaster_ok, bb_ok, jamb_ok, sill_skip, mull_skip])

res["E_trim_alignment"] = {
    "nub_count": len(v_nub),
    "short_count": len(v_short),
    "jamb_slit_count": len(v_jamb),
    "clean_count": len(v_trim_ok),
}


# ==============================================================================
# TEST F: first-try-craft-realism-audit + Image-7 Molded Chair Benchmark (Image 5 -> Image 7)
# ==============================================================================
_clear_scene()
col = bpy.context.scene.collection

# 1. Primitive-fallback 6-face box chair -> FAIL
box_chair = _make_box_ob("Hero_DiningChair_Box", (-0.25, -0.25, 0.0), (0.25, 0.25, 0.85))
v_box = integrity.audit_first_try_craft_realism([box_chair], detail_tier="standard", asset_kind="prop")

# 2. Faceted 8-seg circular dining table -> FAIL
bm_oct = bmesh.new()
bmesh.ops.create_cone(bm_oct, cap_ends=True, cap_tris=False, segments=8, radius1=0.45, radius2=0.45, depth=0.05)
me_oct = bpy.data.meshes.new("Hero_DiningTable_Octagon")
bm_oct.to_mesh(me_oct)
bm_oct.free()
ob_oct = bpy.data.objects.new("Hero_DiningTable_Octagon", me_oct)
ob_oct.location = (0.0, 0.0, 0.74)
col.objects.link(ob_oct)
v_oct = integrity.audit_first_try_craft_realism([ob_oct], detail_tier="standard", asset_kind="prop")

# 3. Shattered per-face UV seams on smooth curved cylinder (reproduces Image 5 MikkTSpace faceting!) -> FAIL
bm_shat = bmesh.new()
bmesh.ops.create_cone(bm_shat, cap_ends=True, cap_tris=False, segments=24, radius1=0.25, radius2=0.25, depth=0.40)
for f in bm_shat.faces:
    f.smooth = True
uv_s = bm_shat.loops.layers.uv.new("UVMap")
for fi, f in enumerate(bm_shat.faces):
    # Separate every single quad to an isolated random-ish UV box -> 100% curved edges are UV seams!
    ox = (fi % 6) * 0.16
    oy = (fi // 6) * 0.16
    for li, lp in enumerate(f.loops):
        lp[uv_s].uv = (ox + (0.05 if li in (1, 2) else 0.0), oy + (0.05 if li in (2, 3) else 0.0))
me_shat = bpy.data.meshes.new("Hero_Upholstery_ShatteredUV")
bm_shat.to_mesh(me_shat)
bm_shat.free()
ob_shat = bpy.data.objects.new("Hero_Upholstery_ShatteredUV", me_shat)
col.objects.link(ob_shat)
v_shat = integrity.audit_first_try_craft_realism([ob_shat], detail_tier="standard", asset_kind="prop")

# 4. Stage 0 component_craft_manifest enforcement (min_faces=120 -> 30-face beveled block FAILS!)
brief_dir = os.path.join(tmp_dir, "craft_brief_dir")
os.makedirs(brief_dir, exist_ok=True)
with open(os.path.join(brief_dir, "asset_brief.json"), "w", encoding="utf-8") as fh:
    json.dump({"component_craft_manifest": [{"component_id": "dining_chair", "match_token": "chair", "min_faces": 120, "required_subparts": ["legs", "seat", "back"]}]}, fh)
ob_under = _make_beveled_block("SphereRest_Chair_Under", size=(0.5, 0.5, 0.8), bevel_w=0.01, segs=1, col=col)
v_manifest = integrity.audit_first_try_craft_realism([ob_under], detail_tier="standard", asset_kind="building", asset_dir=brief_dir)

# 5. Upgraded Image-7 Molded Shell Dining Chair via quadflow.add_molded_shell_chair_bmesh + finalize_part -> PASS ALL!
_clear_scene()
col = bpy.context.scene.collection
m_w = _mk_mat("Chair_Walnut", (0.24, 0.14, 0.09, 1.0), rough=0.38)
m_l = _mk_mat("Chair_Leather", (0.28, 0.16, 0.12, 1.0), rough=0.45)
m_k = _mk_mat("Chair_Leg", (0.14, 0.11, 0.09, 1.0), rough=0.40)
m_b = _mk_mat("Chair_Brass", (0.76, 0.62, 0.30, 1.0), rough=0.25, metal=0.92)
bm_ch = bmesh.new()
quadflow.add_molded_shell_chair_bmesh(
    bm_ch, center=(0.0, 0.0, 0.0), rot_z=0.0, seat_h=0.46, shell_r=0.256, shell_t=0.016,
    back_h=0.38, mat_wood=0, mat_uph=1, mat_leg=2, mat_ferrule=3, segs=24,
)
ob_ch = quadflow.finalize_part(bm_ch, "SphereRest_DiningChair_Hero", col, mats=[m_w, m_l, m_k, m_b], auto_uv=False, triangulate=False)
ch_sharp = _count_sharp_edges(ob_ch.data)
ch_mods = [md.type for md in ob_ch.modifiers]
v_ch_shade = integrity.audit_shading_modifier_hygiene([ob_ch], require_modifiers=True)
v_ch_craft = integrity.audit_first_try_craft_realism([ob_ch], detail_tier="standard", asset_kind="building", asset_dir=brief_dir)
v_ch_furn = integrity.audit_furniture_joint_overhangs([ob_ch])

res["F_first_try_craft"] = {
    "box_chair_fails": len(v_box),
    "oct_table_fails": len(v_oct),
    "shattered_uv_fails": len(v_shat),
    "manifest_under_fails": len(v_manifest),
    "hero_chair_faces": len(ob_ch.data.polygons),
    "hero_chair_sharp_edges": ch_sharp,
    "hero_chair_mods": ch_mods,
    "hero_chair_shading_viols": v_ch_shade,
    "hero_chair_craft_viols": v_ch_craft,
    "hero_chair_furn_viols": v_ch_furn,
}

with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(res, fh, indent=2)
'''

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            script_p = td_p / "test_v33_blender.py"
            out_p = td_p / "v33_results.json"
            script_p.write_text(blender_script, encoding="utf-8")

            env = os.environ.copy()
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            env["VF_V33_TEST_OUT"] = str(out_p)
            env["VF_V33_TMP_DIR"] = str(td_p)

            proc = subprocess.run(
                _vforge_cmd("run", str(script_p), "--no-lock"),
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"vforge run test_v33_blender.py failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
            )
            self.assertTrue(out_p.is_file(), "Missing v33_results.json output")
            data = json.loads(out_p.read_text(encoding="utf-8"))

            # Assert A: apply_smooth_rounded_shading + linked copy + QA safety + GLB roundtrip
            a = data["A_shading_stack"]
            self.assertGreater(a["sharp_before"], 0)
            self.assertEqual(a["sharp_after"], 0)
            self.assertEqual(a["mod_types"], ["EDGE_SPLIT", "WEIGHTED_NORMAL"])
            self.assertTrue(a["es_use_angle"])
            self.assertFalse(a["es_use_sharp"])
            self.assertFalse(a["wn_keep_sharp"])
            self.assertEqual(a["wn_weight"], 50)
            self.assertTrue(a["all_smooth"])
            self.assertEqual(a["inst_mod_types"], ["EDGE_SPLIT", "WEIGHTED_NORMAL"])
            self.assertEqual(a["qa_boundary_edges"], 0, "Live EDGE_SPLIT must NOT cause false boundary_edges in qa_check!")
            self.assertEqual(a["qa_duplicate_verts"], 0, "Live EDGE_SPLIT must NOT cause false duplicate_verts in qa_check!")
            self.assertEqual(a["qa_islands"], 1, "Live EDGE_SPLIT must NOT fragment islands in qa_check!")
            self.assertEqual(a["qa_shading_viols"], [])
            self.assertTrue(a["glb_exists"])
            self.assertLess(a["glb_top_normal_max_err_deg"], 2.0, f"GLB roundtrip flat-cap normal drifted: {a}")

            # Assert B: shading-modifier-hygiene-audit
            b = data["B_shading_audit"]
            self.assertGreater(b["sharp_count"], 0)
            self.assertGreater(b["rev_count"], 0)
            self.assertGreater(b["nomod_count"], 0)
            self.assertEqual(b["good_count"], 0)
            self.assertEqual(b["exempt_count"], 0)

            # Assert C: Generalized annular ceiling seam audit
            c = data["C_annular_ceiling"]
            self.assertGreater(c["bad_count"], 0, "Mismatched 32-vs-48 ceiling ring must FAIL audit_annular_slab_ring_seams!")
            self.assertEqual(c["bar_fp_count"], 0, "ObsDeck_BarCounter must NOT trigger false floor/ceiling ring errors!")
            self.assertEqual(c["clean_count"], 0, "Welded 48-seg concentric ceiling must PASS!")

            # Assert D: Coplanar Z-fighting & open bulkhead holes + repair utilities
            d = data["D_coplanar_and_holes"]
            self.assertGreater(d["zf_bad_count"], 0, "1.8mm stairwell fascia vs ceiling overlap must FAIL!")
            self.assertGreater(d["zf_deleted_faces"], 0, "resolve_coplanar_zfighting_faces must delete overlapping face(s)!")
            self.assertEqual(d["zf_after_fix_count"], 0, "After resolve_coplanar_zfighting_faces, audit must PASS!")
            self.assertGreater(d["hole_bad_count"], 0, "Open rectangular hole in closed bulkhead must FAIL!")
            self.assertEqual(d["welded_fascia_clean_count"], 0, "build_welded_opening_fascia_bmesh must PASS!")
            self.assertEqual(d["resting_closed_solids_fp_count"], 0, "Flush resting closed solid islands must NOT false-positive!")

            # Assert E: arch-trim-alignment-audit
            e = data["E_trim_alignment"]
            self.assertGreater(e["nub_count"], 0, "14mm protruding brass trim nub past pilaster must FAIL!")
            self.assertGreater(e["short_count"], 0, "18mm short baseboard gap to pilaster must FAIL!")
            self.assertGreater(e["jamb_slit_count"], 0, "9mm vertical door jamb daylight slit must FAIL!")
            self.assertEqual(e["clean_count"], 0, "Flush trim + seated jamb + excluded sill/mullion must PASS!")

            # Assert F: first-try-craft-realism-audit + Image-7 Molded Chair Benchmark
            f = data["F_first_try_craft"]
            self.assertGreater(f["box_chair_fails"], 0, "Primitive 6-face box chair must FAIL first-try-craft-realism-audit!")
            self.assertGreater(f["oct_table_fails"], 0, "Faceted 8-seg table must FAIL!")
            self.assertGreater(f["shattered_uv_fails"], 0, "Shattered per-face curved UVs (Image 5) must FAIL!")
            self.assertGreater(f["manifest_under_fails"], 0, "Under-sculpted manifest component must FAIL!")
            self.assertGreaterEqual(f["hero_chair_faces"], 120)
            self.assertEqual(f["hero_chair_sharp_edges"], 0)
            self.assertEqual(f["hero_chair_mods"], ["EDGE_SPLIT", "WEIGHTED_NORMAL"])
            self.assertEqual(f["hero_chair_shading_viols"], [], f"Hero chair shading failed: {f['hero_chair_shading_viols']}")
            self.assertEqual(f["hero_chair_craft_viols"], [], f"Hero chair craft/UV failed: {f['hero_chair_craft_viols']}")
            self.assertEqual(f["hero_chair_furn_viols"], [], f"Hero chair mortise failed: {f['hero_chair_furn_viols']}")


if __name__ == "__main__":
    unittest.main()
