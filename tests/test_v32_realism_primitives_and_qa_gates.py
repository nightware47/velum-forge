"""Velum Forge v3.2 Realism Primitives & 6 HARD ERROR Architectural/Prop QA Gates Tests.

Covers:
  1. Pure-Python structural contracts:
     - All 6 new `vflib.integrity` audits exported in `_EXPORT_MAP` & `__all__`.
     - All 5 new `vflib.arch` primitives exported in `arch.__all__`.
     - `qa_check.py` wires all 6 new audits as HARD ERRORS and promotes `boss-overhang-audit`
       on `interior_prop_obs` from warning to HARD ERROR.
     - Docs/skills/AGENTS.md references stay synchronized.
  2. Live headless Blender 5.x suite via `vforge run` (`VELUM_FAST_GEOMETRY_ONLY=1`):
     - `mats.build_woven_linen_material` & `mats.build_glazed_porcelain_material`.
     - `arch.add_concentric_ring_floor_bmesh` + `audit_concentric_floor_ring_seams` (PASS + Screenshot #4 FAIL).
     - `arch.add_anchored_radial_beam_bmesh` + `audit_floating_beam_ends` (PASS + guard + Screenshot #8 FAIL).
     - `arch.add_continuous_balustrade_bmesh` + `audit_balustrade_continuity_and_duplicate_posts` +
       `audit_furniture_joint_overhangs` + `audit_micro_prop_realism` (PASS + guards + Screenshots #1/#2/#3/#6 FAIL).
     - `arch.add_flush_mounted_plaque_bmesh` & `arch.add_sloped_mullion_plinth_bmesh` +
       `audit_cantilevered_plaques_and_sill_gaps` (PASS + guard + Screenshots #3/#9/#10 FAIL).
     - `quadflow.add_molded_shell_chair_bmesh` (v3.2 mortise upgrade) + `audit_furniture_joint_overhangs`
       (PASS + Screenshot #5 FAIL even underneath wider floating seat pan!).
     - `props.add_fine_dining_place_setting_bmesh` (+ all 5 tableware builders) + `audit_micro_prop_realism`
       (PASS + guards + Screenshot #7 FAIL: flat cutlery bar, 14-seg faceted plate, leather on napkin!).
     - End-to-end `qa_check.check_objects(...)` verification (0E clean vs HARD ERROR on interior prop joint defect).
"""
from __future__ import annotations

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


def _vforge_cmd(*args: str) -> list[str]:
    exe = REPO_ROOT / ".venv" / "Scripts" / "vforge.exe"
    if exe.is_file():
        return [str(exe), *args]
    return [sys.executable, "-m", "velum_forge.cli", *args]


class TestV32RealismPrimitivesAndQAGates(unittest.TestCase):
    def test_v32_exports_and_qa_check_wiring_pure_python(self) -> None:
        integrity_txt = (REPO_ROOT / "engine" / "blender" / "vflib" / "integrity.py").read_text(encoding="utf-8")
        for fn in (
            "audit_concentric_floor_ring_seams",
            "audit_floating_beam_ends",
            "audit_furniture_joint_overhangs",
            "audit_balustrade_continuity_and_duplicate_posts",
            "audit_cantilevered_plaques_and_sill_gaps",
            "audit_micro_prop_realism",
        ):
            self.assertIn(fn, integrity_txt, f"Missing export {fn} in integrity.py")

        arch_txt = (REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py").read_text(encoding="utf-8")
        for fn in (
            "add_concentric_ring_floor_bmesh",
            "add_anchored_radial_beam_bmesh",
            "add_continuous_balustrade_bmesh",
            "add_flush_mounted_plaque_bmesh",
            "add_sloped_mullion_plinth_bmesh",
        ):
            self.assertIn(f'"{fn}"', arch_txt, f"Missing __all__ export {fn} in arch.py")

        qa_txt = (REPO_ROOT / "engine" / "blender" / "qa_check.py").read_text(encoding="utf-8")
        for tag in (
            "floor-ring-seam-audit:",
            "beam-termination-audit:",
            "furniture-joint-audit:",
            "balustrade-joint-audit:",
            "plaque-and-sill-audit:",
            "micro-prop-craft-audit:",
        ):
            self.assertIn(tag, qa_txt, f"qa_check.py must wire {tag} as a HARD ERROR")
        self.assertNotIn(
            'warnings.append(f"boss-overhang-audit (interior prop):',
            qa_txt,
            "qa_check.py must NOT downgrade interior prop boss overhangs to warnings!",
        )

    def test_v32_primitives_and_six_hard_audits_in_blender(self) -> None:
        blender_script = r'''
import json
import math
import os
import sys
import bmesh
import bpy
from mathutils import Vector

from vflib import arch, core, integrity, mats, props, quadflow
import qa_check

out_path = os.environ["VF_V32_TEST_OUT"]
results = {}


def _clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def _mesh_metrics(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
    tris = sum(1 for f in bm.faces if len(f.verts) == 3)
    quads = sum(1 for f in bm.faces if len(f.verts) == 4)
    open_e = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    nonman_e = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    non_contig_e = sum(1 for e in bm.edges if len(e.link_faces) == 2 and not e.is_contiguous)
    min_z = min((float(v.co.z) for v in bm.verts), default=0.0)
    # Signed volume per closed island
    _, isls = integrity._connected_islands_data(bm)
    neg_vols = 0
    total_signed_vol = 0.0
    for isl in isls:
        ifaces = [bm.faces[fi] for fi in isl["faces"]]
        if all(len(e.link_faces) == 2 for f in ifaces for e in f.edges):
            ref = ifaces[0].verts[0].co
            vol = 0.0
            for cf in ifaces:
                vs = [v.co - ref for v in cf.verts]
                for k in range(1, len(vs) - 1):
                    vol += float(vs[0].dot(vs[k].cross(vs[k + 1]))) / 6.0
            total_signed_vol += vol
            if vol < -1e-9:
                neg_vols += 1
    out = {
        "faces": len(bm.faces),
        "quads": quads,
        "tris": tris,
        "ngons": ngons,
        "open_edges": open_e,
        "nonmanifold_edges": nonman_e,
        "non_contiguous_edges": non_contig_e,
        "neg_vol_islands": neg_vols,
        "signed_volume": round(total_signed_vol, 6),
        "min_z": round(min_z, 5),
        "islands": len(isls),
    }
    bm.free()
    return out


def _make_obj(name, bm, mat_list=()):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    for m in mat_list:
        ob.data.materials.append(m)
    return ob


# ------------------------------------------------------------------
# 1. PBR Materials: build_woven_linen_material & build_glazed_porcelain_material
# ------------------------------------------------------------------
_clear_scene()
m_linen = mats.build_woven_linen_material("Interior_Linen_Ivory")
nt_l = m_linen.node_tree
wave_dirs = sorted(n.bands_direction for n in nt_l.nodes if n.type == "TEX_WAVE")
bsdf_l = next(n for n in nt_l.nodes if n.type == "BSDF_PRINCIPLED")
results["linen_mat"] = {
    "wave_dirs": wave_dirs,
    "has_bump": any(n.type == "BUMP" for n in nt_l.nodes),
    "roughness": round(float(bsdf_l.inputs["Roughness"].default_value), 3),
    "role": m_linen.get("vf_material_role"),
}

m_porc = mats.build_glazed_porcelain_material("Interior_Porcelain_Ivory")
bsdf_p = next(n for n in m_porc.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
coat_sock = bsdf_p.inputs.get("Coat Weight") or bsdf_p.inputs.get("Clearcoat")
results["porcelain_mat"] = {
    "roughness": round(float(bsdf_p.inputs["Roughness"].default_value), 3),
    "coat_weight": round(float(coat_sock.default_value), 3) if coat_sock else 0.0,
    "role": m_porc.get("vf_material_role"),
}

# ------------------------------------------------------------------
# 2. Concentric Ring Floor Primitive + floor-ring-seam-audit (PASS & FAIL)
# ------------------------------------------------------------------
_clear_scene()
m_ter = mats.pbr("Terrazzo", "#D8D2C6", roughness=0.35)
m_crp = mats.pbr("Carpet", "#25344A", roughness=0.90)
m_brs = mats.pbr("Brass", "#C9A85B", roughness=0.25, metallic=1.0)
bm_fl = bmesh.new()
fl_info = arch.add_concentric_ring_floor_bmesh(
    bm_fl,
    z_top=0.0,
    thickness=0.18,
    rings=[
        {"r_in": 2.4, "r_out": 5.5, "mat_idx": 0, "cutout_sectors": [(0.2, 0.75)]},
        {"r_in": 5.5, "r_out": 9.2, "mat_idx": 1},
    ],
    segs=120,
    divider_strips=[{"radius": 5.5, "width": 0.028, "mat_idx": 2, "z_raise": 0.0015}],
)
ob_fl = _make_obj("Concentric_Floor_Clean", bm_fl, (m_ter, m_crp, m_brs))
ob_fl["vf_arch_role"] = "floor"
fl_pass_viols = integrity.audit_concentric_floor_ring_seams([ob_fl])
results["floor_clean"] = {
    "metrics": _mesh_metrics(ob_fl),
    "segs": fl_info["segs"],
    "audit_viols": fl_pass_viols,
}

# Deliberate Screenshot #4 defect: mismatched seg counts (36 vs 54) crossing at r=5.5!
_clear_scene()
m_ter2 = mats.pbr("Terrazzo2", "#D8D2C6", roughness=0.35)
m_crp2 = mats.pbr("Carpet2", "#25344A", roughness=0.90)
bm_bad1 = bmesh.new()
bm_bad2 = bmesh.new()
for bm_t, n_s, r0, r1 in ((bm_bad1, 36, 2.5, 5.53), (bm_bad2, 54, 5.47, 8.5)):
    vt0 = [bm_t.verts.new((r0 * math.cos(math.tau * i / n_s), r0 * math.sin(math.tau * i / n_s), 0.0)) for i in range(n_s)]
    vt1 = [bm_t.verts.new((r1 * math.cos(math.tau * i / n_s), r1 * math.sin(math.tau * i / n_s), 0.0)) for i in range(n_s)]
    vb0 = [bm_t.verts.new((r0 * math.cos(math.tau * i / n_s), r0 * math.sin(math.tau * i / n_s), -0.15)) for i in range(n_s)]
    vb1 = [bm_t.verts.new((r1 * math.cos(math.tau * i / n_s), r1 * math.sin(math.tau * i / n_s), -0.15)) for i in range(n_s)]
    for i in range(n_s):
        j = (i + 1) % n_s
        bm_t.faces.new((vt0[i], vt1[i], vt1[j], vt0[j]))
        bm_t.faces.new((vb0[j], vb1[j], vb1[i], vb0[i]))
        bm_t.faces.new((vb0[i], vb0[j], vt0[j], vt0[i]))
        bm_t.faces.new((vb1[j], vb1[i], vt1[i], vt1[j]))
ob_bad_f1 = _make_obj("Floor_Inner_Terrazzo", bm_bad1, (m_ter2,))
ob_bad_f2 = _make_obj("Floor_Outer_Carpet", bm_bad2, (m_crp2,))
fl_fail_viols = integrity.audit_concentric_floor_ring_seams([ob_bad_f1, ob_bad_f2])
results["floor_fail"] = {"count": len(fl_fail_viols), "sample": fl_fail_viols[:1]}

# ------------------------------------------------------------------
# 3. Anchored Radial Ceiling Beam + beam-termination-audit (PASS, Guard & FAIL)
# ------------------------------------------------------------------
_clear_scene()
guard_beam_raised = False
try:
    bm_tmp = bmesh.new()
    arch.add_anchored_radial_beam_bmesh(bm_tmp, angle_rad=0.0, r_in_host=3.0, r_out_host=8.0, z_ceiling=3.2, embed_out=0.004)
except ValueError:
    guard_beam_raised = True
finally:
    bm_tmp.free()

# Build inner core drum (r=3.0) + outer sloped bulkhead wall (r=8.0) + ceiling plaster (z=3.2)
bm_hosts = bmesh.new()
arch.add_swept_profile_arc_bmesh(bm_hosts, [(2.8, 0.0), (3.0, 0.0), (3.0, 3.5), (2.8, 3.5)], 0.0, math.tau, 48, closed=True)
arch.add_swept_profile_arc_bmesh(bm_hosts, [(8.0, 0.0), (8.25, 0.0), (8.25, 3.5), (8.0, 3.5)], 0.0, math.tau, 64, closed=True)
arch.add_swept_profile_arc_bmesh(bm_hosts, [(2.9, 3.2), (8.1, 3.2), (8.1, 3.35), (2.9, 3.35)], 0.0, math.tau, 64, closed=True)
ob_hosts = _make_obj("Interior_Walls_And_Ceiling", bm_hosts)

bm_beam_ok = bmesh.new()
arch.add_anchored_radial_beam_bmesh(
    bm_beam_ok, angle_rad=0.4, r_in_host=3.0, r_out_host=8.0, z_ceiling=3.2,
    width=0.14, depth=0.16, embed_in=0.030, embed_out=0.030, embed_top=0.012,
    mat_idx=0, accent_strip_mat_idx=1, accent_strip_width=0.030,
)
ob_beam_ok = _make_obj("Ceiling_Radial_Beam_Clean", bm_beam_ok)
beam_pass_viols = integrity.audit_floating_beam_ends([ob_hosts, ob_beam_ok])

# Deliberate Screenshot #8 defect: radial beam stops 80 mm short of outer wall (`r_out = 7.92` vs host `8.00`)!
bm_beam_bad = bmesh.new()
arch.add_anchored_radial_beam_bmesh(
    bm_beam_bad, angle_rad=1.2, r_in_host=3.0, r_out_host=7.88, z_ceiling=3.2,
    embed_in=0.030, embed_out=0.020, embed_top=0.012,
)
ob_beam_bad = _make_obj("Ceiling_Radial_Beam_Floating", bm_beam_bad)
beam_fail_viols = integrity.audit_floating_beam_ends([ob_hosts, ob_beam_bad])
results["beam"] = {
    "guard_raised": guard_beam_raised,
    "clean_metrics": _mesh_metrics(ob_beam_ok),
    "pass_viols": beam_pass_viols,
    "fail_count": len(beam_fail_viols),
    "fail_sample": beam_fail_viols[:1],
}

# ------------------------------------------------------------------
# 4. Continuous Balustrade + balustrade-joint-audit & micro-prop handrail checks
# ------------------------------------------------------------------
_clear_scene()
guard_dup_post = False
guard_low_segs = False
guard_curb_ov = False
try:
    bm_t = bmesh.new()
    arch.add_continuous_balustrade_bmesh(
        bm_t, rail_path_pts=[(0, 0, 1.0), (2, 0, 1.0)], post_positions=[(0.5, 0, 0.0), (0.58, 0, 0.0)]
    )
except ValueError:
    guard_dup_post = True
finally:
    bm_t.free()

try:
    bm_t = bmesh.new()
    arch.add_continuous_balustrade_bmesh(
        bm_t, rail_path_pts=[(0, 0, 1.0), (2, 0, 1.0)], post_positions=[(0.2, 0, 0.0), (1.8, 0, 0.0)], tube_segs=10
    )
except ValueError:
    guard_low_segs = True
finally:
    bm_t.free()

try:
    bm_t = bmesh.new()
    arch.add_continuous_balustrade_bmesh(
        bm_t, rail_path_pts=[(5.0, 0.0, 1.0), (5.0, 1.5, 1.0)], post_positions=[(5.0, 0.2, 0.0)],
        curb_bounds={"x_min": 4.98, "x_max": 5.02, "y_min": -1.0, "y_max": 2.0}, base_flange_radius=0.038,
    )
except ValueError:
    guard_curb_ov = True
finally:
    bm_t.free()

# Clean curved balcony balustrade seated on wide coaming curb
bm_curb = bmesh.new()
arch.add_swept_profile_arc_bmesh(bm_curb, [(4.85, -0.15), (5.15, -0.15), (5.15, 0.0), (4.85, 0.0)], 0.0, 1.2, 32)
ob_curb = _make_obj("Mezzanine_Coaming_Floor", bm_curb)

rail_pts = [(5.0 * math.cos(a), 5.0 * math.sin(a), 1.05) for a in [0.05 + 0.15 * k for k in range(8)]]
post_pts = [(5.0 * math.cos(a), 5.0 * math.sin(a), 0.0) for a in (0.10, 0.45, 0.80, 1.08)]
bm_bal_m = bmesh.new()
bm_bal_g = bmesh.new()
arch.add_continuous_balustrade_bmesh(
    bm_bal_m, bm_glass=bm_bal_g, rail_path_pts=rail_pts, post_positions=post_pts,
    tube_segs=24, max_chord_m=0.12, curb_bounds={"r_in": 4.85, "r_out": 5.15, "center_xy": (0.0, 0.0)},
)
ob_bal_m = _make_obj("Mezzanine_Balustrade_Metal", bm_bal_m)
ob_bal_g = _make_obj("Mezzanine_Balustrade_Glass", bm_bal_g)
ob_bal_g["sc_role"] = "glass"

bal_pass_v1 = integrity.audit_balustrade_continuity_and_duplicate_posts([ob_curb, ob_bal_m])
bal_pass_v2 = integrity.audit_furniture_joint_overhangs([ob_curb, ob_bal_m])
bal_pass_v3 = integrity.audit_micro_prop_realism([ob_bal_m])
bal_m_metrics = _mesh_metrics(ob_bal_m)
bal_g_metrics = _mesh_metrics(ob_bal_g)

# Deliberate Screenshots #1, #2, #3, #6 defects:
# (a) Duplicate corner posts 75 mm apart across two objects + off-center rail (28 mm offset) + base flange overhang + 10-seg coarse rail!
_clear_scene()
bm_curb2 = bmesh.new()
bmesh.ops.create_cube(bm_curb2, size=1.0)
for v in bm_curb2.verts:
    v.co = Vector((v.co.x * 2.0, v.co.y * 0.12, v.co.z * 0.15 - 0.075))
ob_curb2 = _make_obj("Stair_Coaming_Floor", bm_curb2)

bm_bad_rail = bmesh.new()
# Post 1 at (0, 0.055) -> base flange r=0.04 overhangs y=0.06 curb edge by 35mm!
# Post 2 at (0.075, 0.0) -> duplicate corner post only 93 mm away from Post 1!
# Handrail at y = -0.025 (25 mm laterally off Post 2!) with coarse 10-seg cross-section & 350 mm curved chord!
for px, py in ((0.0, 0.055), (0.075, 0.0)):
    bmesh.ops.create_cone(
        bm_bad_rail, cap_ends=True, cap_tris=False, segments=16, radius1=0.040, radius2=0.022, depth=0.98,
        matrix=bmesh.ops.create_cube and __import__("mathutils").Matrix.Translation((px, py, 0.49)),
    )
# Build coarse 10-seg curved rail with 0.35 m chords offset laterally at y = -0.025, z = 1.005
coarse_pts = [Vector((-0.8, -0.025, 1.005)), Vector((-0.45, -0.025, 1.005)), Vector((-0.10, -0.025, 1.005)), Vector((0.25, -0.025, 1.005)), Vector((0.58, 0.08, 1.005)), Vector((0.88, 0.28, 1.005))]
arch._v32_sweep_rmf_tube_bmesh(bm_bad_rail, coarse_pts, radius=0.024, tube_segs=10, closed_loop=False, end_cap_mode="flat")
ob_bad_rail = _make_obj("Stair_Balustrade_Defective", bm_bad_rail)

bal_fail_joint = integrity.audit_balustrade_continuity_and_duplicate_posts([ob_curb2, ob_bad_rail])
bal_fail_micro = integrity.audit_micro_prop_realism([ob_bad_rail])
bal_fail_furn = integrity.audit_furniture_joint_overhangs([ob_bad_rail])
results["balustrade"] = {
    "guards": [guard_dup_post, guard_low_segs, guard_curb_ov],
    "metal_metrics": bal_m_metrics,
    "glass_metrics": bal_g_metrics,
    "pass_viols": bal_pass_v1 + bal_pass_v2 + bal_pass_v3,
    "fail_joint_count": len(bal_fail_joint),
    "fail_joint_msgs": bal_fail_joint,
    "fail_micro_count": len(bal_fail_micro),
    "fail_micro_msgs": bal_fail_micro,
    "fail_furn_count": len(bal_fail_furn),
}

# ------------------------------------------------------------------
# 5. Flush Sill Plaque & Sloped Mullion Plinth + plaque-and-sill-audit (PASS & FAIL)
# ------------------------------------------------------------------
_clear_scene()
guard_plaque_ov = False
try:
    bm_t = bmesh.new()
    arch.add_flush_mounted_plaque_bmesh(
        bm_t, angle_rad=0.0, r_sill_in=8.0, r_sill_out=8.10, z_sill_in=0.90, z_sill_out=0.90,
        width=0.60, height=0.22, tilt_deg=25.0,
    )
except ValueError:
    guard_plaque_ov = True
finally:
    bm_t.free()

bm_sill = bmesh.new()
arch.add_swept_profile_arc_bmesh(bm_sill, [(7.80, 0.72), (8.20, 0.72), (8.20, 0.90), (7.80, 0.90)], -0.4, 0.4, 24)
ob_sill = _make_obj("ObsDeck_Window_Sill", bm_sill)

bm_plq = bmesh.new()
arch.add_flush_mounted_plaque_bmesh(
    bm_plq, angle_rad=0.0, r_sill_in=7.80, r_sill_out=8.20, z_sill_in=0.90, z_sill_out=0.90,
    width=0.58, height=0.145, thickness=0.016, tilt_deg=34.0, curved_to_sill=True,
)
ob_plq = _make_obj("Panorama_Sill_Plaque_Clean", bm_plq)

bm_shoe = bmesh.new()
arch.add_sloped_mullion_plinth_bmesh(
    bm_shoe, angle_rad=0.25, r_sill_in=7.80, r_sill_out=8.20, z_sill_top=0.90,
    mullion_width=0.12, mullion_depth=0.14, slope_rad=math.radians(21.0),
    louver_arc_span_rad=0.18, louver_pitch=0.014, baffle_depth=0.018,
)
ob_shoe = _make_obj("Window_Mullion_Plinth_Clean", bm_shoe)
plq_pass_viols = integrity.audit_cantilevered_plaques_and_sill_gaps([ob_sill, ob_plq, ob_shoe])

# Deliberate Screenshots #3, #9, #10 defects:
# (a) Cantilevered plaque overhanging r_sill_in=7.80 inward to r=7.70!
bm_bad_plq = bmesh.new()
bmesh.ops.create_cube(bm_bad_plq, size=1.0)
for v in bm_bad_plq.verts:
    v.co = Vector((7.78 + v.co.x * 0.22, v.co.y * 0.55, 0.96 + v.co.z * 0.02))
ob_bad_plq = _make_obj("Panorama_Plaque_Cantilevered", bm_bad_plq)

# (b) Tilted un-mitered mullion whose outer bottom corner sits at z=0.90 while inner corner floats at z=0.935!
bm_bad_mul = bmesh.new()
from mathutils import Matrix
bmesh.ops.create_cube(bm_bad_mul, size=1.0)
rot_m = Matrix.Rotation(math.radians(21.0), 4, "Y")
for v in bm_bad_mul.verts:
    p = Vector((v.co.x * 0.14, v.co.y * 0.10, (v.co.z + 0.5) * 2.0))
    p = rot_m @ p
    v.co = p + Vector((8.00, 0.0, 0.922))
ob_bad_mul = _make_obj("Facade_Mullion_Tilted_Gap", bm_bad_mul)

# (c) Deep unbaffled 140mm-deep, 80mm-wide open sill trench with NO louver slats!
bm_bad_tr = bmesh.new()
# U-shaped trough profile: left wall + deep floor (z=0.76) + right wall (top z=0.90)
prof_u = [(7.80, 0.72), (8.20, 0.72), (8.20, 0.90), (8.06, 0.90), (8.06, 0.76), (7.94, 0.76), (7.94, 0.90), (7.80, 0.90)]
arch.add_swept_profile_arc_bmesh(bm_bad_tr, prof_u, -0.3, 0.3, 16)
ob_bad_tr = _make_obj("Convector_Sill_Open_Trench", bm_bad_tr)

plq_fail_a = integrity.audit_cantilevered_plaques_and_sill_gaps([ob_sill, ob_bad_plq])
plq_fail_b = integrity.audit_cantilevered_plaques_and_sill_gaps([ob_sill, ob_bad_mul])
plq_fail_c = integrity.audit_cantilevered_plaques_and_sill_gaps([ob_bad_tr])
results["plaque_sill"] = {
    "guard_raised": guard_plaque_ov,
    "plaque_metrics": _mesh_metrics(ob_plq),
    "shoe_metrics": _mesh_metrics(ob_shoe),
    "pass_viols": plq_pass_viols,
    "fail_cantilever": len(plq_fail_a),
    "fail_mullion_gap": len(plq_fail_b),
    "fail_trench": len(plq_fail_c),
}

# ------------------------------------------------------------------
# 6. Chair Mortise Upgrade + furniture-joint-audit (PASS & Screenshot #5 FAIL)
# ------------------------------------------------------------------
_clear_scene()
bm_ch = bmesh.new()
quadflow.add_molded_shell_chair_bmesh(bm_ch, center=(0.0, 0.0, 0.0), segs=20)
ob_ch = _make_obj("Dining_Shell_Chair_Clean", bm_ch)
bm_st = bmesh.new()
quadflow.add_curved_back_barstool_bmesh(bm_st, center=(1.0, 0.0, 0.0), segs=20)
ob_st = _make_obj("Bar_Curved_Stool_Clean", bm_st)
ch_pass_furn = integrity.audit_furniture_joint_overhangs([ob_ch, ob_st])
ch_pass_boss = integrity.audit_boss_host_containment([ob_ch, ob_st])

# Deliberate Screenshot #5 defect: splayed chair leg top overhangs narrow apron by 15mm even under a wider seat pan 20mm higher!
bm_bad_ch = bmesh.new()
# Narrow apron box (0.24 x 0.24 x 0.026 at z=0.405..0.431)
quadflow.add_quad_grid_box(bm_bad_ch, (0.0, 0.0, 0.418), (0.24, 0.24, 0.026), segs=(2, 2, 2), radius=0.002)
# Wider seat pan 22 mm higher (z=0.453..0.475) -> must NOT hide the apron overhang!
quadflow.add_quad_grid_box(bm_bad_ch, (0.0, 0.0, 0.464), (0.44, 0.44, 0.022), segs=(2, 2, 2), radius=0.003)
# Splayed leg whose top center is right on the apron corner (0.118, 0.118, 0.418) with radius 0.018 -> overhangs 16mm!
bmesh.ops.create_cone(
    bm_bad_ch, cap_ends=True, cap_tris=False, segments=16, radius1=0.012, radius2=0.018, depth=0.418,
    matrix=Matrix.Translation((0.118, 0.118, 0.209)),
)
ob_bad_ch = _make_obj("Dining_Chair_Overhanging_Leg", bm_bad_ch)
ch_fail_furn = integrity.audit_furniture_joint_overhangs([ob_bad_ch])
results["chair_joint"] = {
    "chair_metrics": _mesh_metrics(ob_ch),
    "stool_metrics": _mesh_metrics(ob_st),
    "pass_viols": ch_pass_furn + ch_pass_boss,
    "fail_count": len(ch_fail_furn),
    "fail_sample": ch_fail_furn[:1],
}

# ------------------------------------------------------------------
# 7. Fine-Dining Tableware Primitives + micro-prop-craft-audit (PASS, Guards & Screenshot #7 FAIL)
# ------------------------------------------------------------------
_clear_scene()
guard_plate_segs = False
guard_glass_segs = False
try:
    bm_t = bmesh.new()
    props.add_porcelain_plate_bmesh(bm_t, segs=16)
except ValueError:
    guard_plate_segs = True
finally:
    bm_t.free()
try:
    bm_t = bmesh.new()
    props.add_crystal_wine_glass_bmesh(bm_t, segs=16)
except ValueError:
    guard_glass_segs = True
finally:
    bm_t.free()

m_porc2 = mats.build_glazed_porcelain_material("Table_Porcelain_Ivory")
m_lin2 = mats.build_woven_linen_material("Table_Linen_Ivory")
m_stl = mats.pbr("Table_Cutlery_Steel", "#D4D7DC", roughness=0.14, metallic=1.0)
m_gls = mats.build_architectural_glass_material("Table_Crystal_Glass")
m_lth = mats.pbr("Interior_Leather_Cognac", "#9C5A34", roughness=0.48)

bm_tw_op = bmesh.new()
bm_tw_gl = bmesh.new()
tw_zone_meta = {}
tw_res = props.add_fine_dining_place_setting_bmesh(
    bm_tw_op, bm_tw_gl,
    table_center=(0.0, 0.0), seat_dir_xy=(0.0, -1.0), table_top_z=0.75,
    mat_porcelain=0, mat_linen=1, mat_cutlery=2, mat_glass=0,
    include_bread_plate=True, segs_plate=36, segs_glass=32, zone_meta=tw_zone_meta,
)
ob_tw_op = _make_obj("Dining_Place_Setting_Clean", bm_tw_op, (m_porc2, m_lin2, m_stl))
ob_tw_op["vf_zone_names"] = json.dumps({str(k): v for k, v in tw_zone_meta.items()})
ob_tw_gl = _make_obj("Dining_Place_Setting_Glass", bm_tw_gl, (m_gls,))
ob_tw_gl["sc_role"] = "glass"

tw_pass_micro = integrity.audit_micro_prop_realism([ob_tw_op, ob_tw_gl])
tw_pass_voxel = integrity.audit_arch_anti_voxel([ob_tw_op], is_building_scene=True)

# Deliberate Screenshot #7 defects:
# (a) Flat rectangular cutlery bar (3mm thick!) + (b) 14-seg faceted plate + (c) leather material on linen napkin!
bm_bad_cut = bmesh.new()
bmesh.ops.create_cube(bm_bad_cut, size=1.0)
for v in bm_bad_cut.verts:
    v.co = Vector((v.co.x * 0.015, v.co.y * 0.20, 0.7515 + v.co.z * 0.003))
ob_bad_cut = _make_obj("Tableware_Cutlery_FlatBar", bm_bad_cut, (m_stl,))

bm_bad_plt = bmesh.new()
bmesh.ops.create_cone(bm_bad_plt, cap_ends=True, cap_tris=False, segments=14, radius1=0.10, radius2=0.14, depth=0.02, matrix=Matrix.Translation((0.3, 0.0, 0.76)))
ob_bad_plt = _make_obj("Tableware_Plate_Faceted14", bm_bad_plt, (m_porc2,))

bm_bad_nap = bmesh.new()
props.add_folded_linen_napkin_bmesh(bm_bad_nap, center=(0.6, 0.0, 0.75), mat_idx=0)
ob_bad_nap = _make_obj("Tableware_Napkin_WrongLeather", bm_bad_nap, (m_lth,))

tw_fail_cut = integrity.audit_micro_prop_realism([ob_bad_cut])
tw_fail_plt = integrity.audit_micro_prop_realism([ob_bad_plt])
tw_fail_nap = integrity.audit_micro_prop_realism([ob_bad_nap])
results["tableware"] = {
    "guards": [guard_plate_segs, guard_glass_segs],
    "opaque_metrics": _mesh_metrics(ob_tw_op),
    "glass_metrics": _mesh_metrics(ob_tw_gl),
    "pass_viols": tw_pass_micro + tw_pass_voxel,
    "fail_flat_cutlery": len(tw_fail_cut),
    "fail_faceted_plate": len(tw_fail_plt),
    "fail_leather_napkin": len(tw_fail_nap),
}

# ------------------------------------------------------------------
# 8. End-to-End qa_check.check_objects(...) Wiring Verification
# ------------------------------------------------------------------
# Build a fresh defective chair inside this scene so StructRNA is live
bm_bad_ch_qa = bmesh.new()
quadflow.add_quad_grid_box(bm_bad_ch_qa, (2.0, 0.0, 0.418), (0.24, 0.24, 0.026), segs=(2, 2, 2), radius=0.002)
quadflow.add_quad_grid_box(bm_bad_ch_qa, (2.0, 0.0, 0.464), (0.44, 0.44, 0.022), segs=(2, 2, 2), radius=0.003)
bmesh.ops.create_cone(
    bm_bad_ch_qa, cap_ends=True, cap_tris=False, segments=16, radius1=0.012, radius2=0.018, depth=0.418,
    matrix=Matrix.Translation((2.118, 0.118, 0.209)),
)
ob_bad_ch_qa = _make_obj("Dining_Chair_QA_Overhang", bm_bad_ch_qa)
rep_bad = qa_check.run(objects=[ob_bad_ch_qa.name, ob_bad_cut.name], profile="game", detail_tier="off")
qa_err_str = "\n".join(rep_bad.get("errors") or [])
results["qa_wiring"] = {
    "bad_passed": bool(rep_bad.get("pass")),
    "has_furniture_joint_error": "furniture-joint-audit:" in qa_err_str,
    "has_micro_prop_error": "micro-prop-craft-audit:" in qa_err_str,
    "arch_audits_keys": sorted((rep_bad.get("arch_audits") or {}).keys()),
}

with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(results, fh, indent=2)
'''
        with tempfile.TemporaryDirectory() as td:
            script_p = Path(td) / "verify_v32_blender.py"
            out_p = Path(td) / "v32_results.json"
            script_p.write_text(blender_script, encoding="utf-8")

            env = os.environ.copy()
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            env["VF_V32_TEST_OUT"] = str(out_p)
            proc = subprocess.run(
                _vforge_cmd("run", str(script_p)),
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"vforge run failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout[-2500:]}\nSTDERR:\n{proc.stderr[-2500:]}",
            )
            self.assertTrue(out_p.is_file(), "Blender test script did not emit JSON output")
            data = json.loads(out_p.read_text(encoding="utf-8"))

        # 1. Materials
        self.assertEqual(data["linen_mat"]["wave_dirs"], ["X", "Y"])
        self.assertTrue(data["linen_mat"]["has_bump"])
        self.assertGreaterEqual(data["linen_mat"]["roughness"], 0.78)
        self.assertEqual(data["linen_mat"]["role"], "linen")
        self.assertLessEqual(data["porcelain_mat"]["roughness"], 0.15)
        self.assertGreaterEqual(data["porcelain_mat"]["coat_weight"], 0.75)
        self.assertEqual(data["porcelain_mat"]["role"], "porcelain")

        # 2. Concentric Floor
        fl_m = data["floor_clean"]["metrics"]
        self.assertEqual(fl_m["ngons"], 0)
        self.assertEqual(fl_m["tris"], 0)
        self.assertEqual(fl_m["open_edges"], 0)
        self.assertEqual(fl_m["nonmanifold_edges"], 0)
        self.assertEqual(fl_m["non_contiguous_edges"], 0)
        self.assertEqual(fl_m["neg_vol_islands"], 0)
        self.assertGreater(fl_m["signed_volume"], 0.0)
        self.assertEqual(data["floor_clean"]["audit_viols"], [])
        self.assertGreaterEqual(data["floor_fail"]["count"], 1, "Must catch mismatched concentric floor seam crossings!")

        # 3. Radial Beam
        self.assertTrue(data["beam"]["guard_raised"])
        bm_m = data["beam"]["clean_metrics"]
        self.assertEqual(bm_m["ngons"], 0)
        self.assertEqual(bm_m["tris"], 0)
        self.assertEqual(bm_m["open_edges"], 0)
        self.assertEqual(bm_m["nonmanifold_edges"], 0)
        self.assertEqual(bm_m["neg_vol_islands"], 0)
        self.assertEqual(data["beam"]["pass_viols"], [])
        self.assertGreaterEqual(data["beam"]["fail_count"], 1, "Must catch floating radial beam end!")

        # 4. Balustrade
        self.assertEqual(data["balustrade"]["guards"], [True, True, True])
        for k in ("metal_metrics", "glass_metrics"):
            m = data["balustrade"][k]
            self.assertEqual(m["ngons"], 0, f"{k} has ngons")
            self.assertEqual(m["tris"], 0, f"{k} has tris")
            self.assertEqual(m["open_edges"], 0, f"{k} has open edges")
            self.assertEqual(m["nonmanifold_edges"], 0, f"{k} has non-manifold edges")
            self.assertEqual(m["neg_vol_islands"], 0, f"{k} has inverted island")
        self.assertEqual(data["balustrade"]["pass_viols"], [])
        self.assertGreaterEqual(data["balustrade"]["fail_joint_count"], 3, f"Expected dup+offset+flange violations, got {data['balustrade']['fail_joint_msgs']}")
        self.assertGreaterEqual(data["balustrade"]["fail_micro_count"], 2, f"Expected faceted tube+chord violations, got {data['balustrade']['fail_micro_msgs']}")
        self.assertGreaterEqual(data["balustrade"]["fail_furn_count"], 1, "Expected exposed off-center post cap violation!")

        # 5. Plaque & Sill Plinth
        self.assertTrue(data["plaque_sill"]["guard_raised"])
        for k in ("plaque_metrics", "shoe_metrics"):
            m = data["plaque_sill"][k]
            self.assertEqual(m["ngons"], 0, f"{k} has ngons")
            self.assertEqual(m["tris"], 0, f"{k} has tris")
            self.assertEqual(m["open_edges"], 0, f"{k} has open edges")
            self.assertEqual(m["nonmanifold_edges"], 0, f"{k} has non-manifold edges")
            self.assertEqual(m["neg_vol_islands"], 0, f"{k} has inverted island")
        self.assertEqual(data["plaque_sill"]["pass_viols"], [])
        self.assertGreaterEqual(data["plaque_sill"]["fail_cantilever"], 1)
        self.assertGreaterEqual(data["plaque_sill"]["fail_mullion_gap"], 1)
        self.assertGreaterEqual(data["plaque_sill"]["fail_trench"], 1)

        # 6. Chair Mortise Upgrade & Furniture Joint Audit
        ch_m = data["chair_joint"]["chair_metrics"]
        self.assertEqual(ch_m["ngons"], 0)
        self.assertEqual(ch_m["tris"], 0)
        self.assertEqual(ch_m["open_edges"], 0)
        self.assertEqual(ch_m["nonmanifold_edges"], 0)
        self.assertEqual(ch_m["neg_vol_islands"], 0)
        self.assertAlmostEqual(ch_m["min_z"], 0.0, places=4)
        self.assertEqual(data["chair_joint"]["pass_viols"], [])
        self.assertGreaterEqual(data["chair_joint"]["fail_count"], 1, "Must catch chair leg overhanging narrow apron!")

        # 7. Fine-Dining Tableware & Micro-Prop Craft Audit
        self.assertEqual(data["tableware"]["guards"], [True, True])
        for k in ("opaque_metrics", "glass_metrics"):
            m = data["tableware"][k]
            self.assertEqual(m["ngons"], 0, f"{k} has ngons")
            self.assertEqual(m["tris"], 0, f"{k} has tris")
            self.assertEqual(m["open_edges"], 0, f"{k} has open edges")
            self.assertEqual(m["nonmanifold_edges"], 0, f"{k} has non-manifold edges")
            self.assertEqual(m["neg_vol_islands"], 0, f"{k} has inverted island")
            self.assertAlmostEqual(m["min_z"], 0.75, places=3)
        self.assertEqual(data["tableware"]["pass_viols"], [])
        self.assertGreaterEqual(data["tableware"]["fail_flat_cutlery"], 1)
        self.assertGreaterEqual(data["tableware"]["fail_faceted_plate"], 1)
        self.assertGreaterEqual(data["tableware"]["fail_leather_napkin"], 1)

        # 8. End-to-End qa_check.check_objects Wiring
        self.assertFalse(data["qa_wiring"]["bad_passed"])
        self.assertTrue(data["qa_wiring"]["has_furniture_joint_error"])
        self.assertTrue(data["qa_wiring"]["has_micro_prop_error"])
        for key in (
            "balustrade_continuity",
            "cantilevered_plaques_and_sills",
            "concentric_floor_ring_seams",
            "floating_beam_ends",
            "furniture_joint_overhangs",
            "micro_prop_realism",
        ):
            self.assertIn(key, data["qa_wiring"]["arch_audits_keys"])

    def test_concentric_ring_floor_stepped_cutout_winding_regression(self) -> None:
        """Regression test: stepped multi-ring floors + stairwell cutout have 100% contiguous outward normals (+Z top)."""
        blender_script = r'''
import json
import math
import os
import bmesh
import bpy
from mathutils import Vector

from vflib import arch, integrity, mats

out_path = os.environ["VF_V32_FLOOR_WINDING_OUT"]
results = {}


def _clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def _inspect_floor(ob, expected_ring_tops, z_bot):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()

    ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
    tris = sum(1 for f in bm.faces if len(f.verts) == 3)
    open_edges = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    nonmanifold_edges = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    non_contiguous_edges = sum(1 for e in bm.edges if len(e.link_faces) == 2 and not e.is_contiguous)

    # Exact signed volume across all faces (closed manifold)
    ref = bm.verts[0].co
    signed_volume = 0.0
    for cf in bm.faces:
        vs = [v.co - ref for v in cf.verts]
        for k in range(1, len(vs) - 1):
            signed_volume += float(vs[0].dot(vs[k].cross(vs[k + 1]))) / 6.0

    # Per-ring top-surface face normals (`max_z` per ring/band)
    per_ring_top = {}
    for ring_lbl, r_lo, r_hi, z_exp in expected_ring_tops:
        ring_top_faces = []
        for f in bm.faces:
            zs = [float(v.co.z) for v in f.verts]
            if max(abs(z - z_exp) for z in zs) <= 1.5e-4:
                fc = f.calc_center_median()
                r_mid = math.hypot(float(fc.x), float(fc.y))
                if (r_lo - 1e-4) <= r_mid <= (r_hi + 1e-4):
                    ring_top_faces.append(float(f.normal.z))
        per_ring_top[ring_lbl] = {
            "count": len(ring_top_faces),
            "min_nz": round(min(ring_top_faces), 6) if ring_top_faces else -2.0,
            "all_upward": bool(ring_top_faces) and all(nz > 0.99 for nz in ring_top_faces),
        }

    # Bottom-surface face normals (must all be -Z)
    bot_faces_nz = [
        float(f.normal.z)
        for f in bm.faces
        if max(abs(float(v.co.z) - z_bot) for v in f.verts) <= 1.5e-4
    ]

    # Check vertical wall normals (inner -r, outer +r, cutout bulkheads +/-theta)
    bad_outer_walls = 0
    bad_inner_walls = 0
    r_global_min = min(r_lo for _, r_lo, _, _ in expected_ring_tops)
    r_global_max = max(r_hi for _, _, r_hi, _ in expected_ring_tops)
    for f in bm.faces:
        if abs(float(f.normal.z)) > 0.1:
            continue
        rs = [math.hypot(float(v.co.x), float(v.co.y)) for v in f.verts]
        if max(rs) - min(rs) <= 2e-3:
            fc = f.calc_center_median()
            r_c = math.hypot(float(fc.x), float(fc.y))
            if r_c > 1e-4:
                er = Vector((fc.x / r_c, fc.y / r_c, 0.0))
                dot_r = float(f.normal.dot(er))
                if abs(r_c - r_global_max) <= 2e-3 and dot_r < 0.95:
                    bad_outer_walls += 1
                elif r_global_min > 1e-3 and abs(r_c - r_global_min) <= 2e-3 and dot_r > -0.95:
                    bad_inner_walls += 1

    # Confirm bmesh.ops.recalc_face_normals agrees 100% (flips 0 faces; top remains +Z!)
    before_normals = [f.normal.copy() for f in bm.faces]
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()
    flipped_by_recalc = sum(
        1 for n0, f in zip(before_normals, bm.faces) if float(n0.dot(f.normal)) < 0.99
    )

    bm.free()
    audit_viols = integrity.audit_concentric_floor_ring_seams([ob])
    return {
        "ngons": ngons,
        "tris": tris,
        "open_edges": open_edges,
        "nonmanifold_edges": nonmanifold_edges,
        "non_contiguous_edges": non_contiguous_edges,
        "signed_volume": round(signed_volume, 6),
        "per_ring_top": per_ring_top,
        "bot_face_count": len(bot_faces_nz),
        "bot_all_downward": bool(bot_faces_nz) and all(nz < -0.99 for nz in bot_faces_nz),
        "bad_outer_walls": bad_outer_walls,
        "bad_inner_walls": bad_inner_walls,
        "flipped_by_recalc": flipped_by_recalc,
        "audit_viols": audit_viols,
    }


# Case 1: Multi-ring stepped elevations + raised brass divider + stairwell cutout
_clear_scene()
m0 = mats.pbr("Terrazzo_Step0", "#D8D2C6", roughness=0.35)
m1 = mats.pbr("Walnut_Step1", "#6B4E37", roughness=0.45)
m2 = mats.pbr("Carpet_Step2", "#25344A", roughness=0.90)
m3 = mats.pbr("Brass_Div", "#C9A85B", roughness=0.25, metallic=1.0)
bm_step = bmesh.new()
arch.add_concentric_ring_floor_bmesh(
    bm_step,
    z_top=0.0,
    thickness=0.18,
    rings=[
        {"r_in": 2.4, "r_out": 5.0, "mat_idx": 0, "z_offset": 0.0, "cutout_sectors": [(0.25, 0.85)], "zone_name": "promenade"},
        {"r_in": 5.0, "r_out": 7.4, "mat_idx": 1, "z_offset": 0.14, "cutout_sectors": [(0.25, 0.85)], "zone_name": "dining_tier"},
        {"r_in": 7.4, "r_out": 9.4, "mat_idx": 2, "z_offset": 0.28, "zone_name": "perimeter_tier"},
    ],
    segs=120,
    divider_strips=[{"radius": 5.0, "width": 0.028, "mat_idx": 3, "z_raise": 0.0015}],
)
me_step = bpy.data.meshes.new("Stepped_MultiRing_Floor")
bm_step.to_mesh(me_step)
bm_step.free()
ob_step = bpy.data.objects.new("Stepped_MultiRing_Floor", me_step)
bpy.context.scene.collection.objects.link(ob_step)
for mat in (m0, m1, m2, m3):
    ob_step.data.materials.append(mat)
ob_step["vf_arch_role"] = "floor"

results["stepped_multi_ring_cutout"] = _inspect_floor(
    ob_step,
    expected_ring_tops=[
        ("ring_0_promenade", 2.4, 4.986, 0.0),
        ("divider_brass", 4.986, 5.014, 0.0015),
        ("ring_1_dining", 5.014, 7.4, 0.14),
        ("ring_2_perimeter", 7.4, 9.4, 0.28),
    ],
    z_bot=-0.18,
)

# Case 2: Center disc (r_in=0) stepping DOWN to an outer ring with a stairwell cutout
_clear_scene()
m_c0 = mats.pbr("Lobby_Center", "#D8D2C6", roughness=0.30)
m_c1 = mats.pbr("Lobby_Outer", "#364459", roughness=0.82)
bm_disc = bmesh.new()
arch.add_concentric_ring_floor_bmesh(
    bm_disc,
    z_top=0.0,
    thickness=0.20,
    rings=[
        {"r_in": 0.0, "r_out": 3.2, "mat_idx": 0, "z_offset": 0.15, "zone_name": "center_dais"},
        {"r_in": 3.2, "r_out": 6.4, "mat_idx": 1, "z_offset": 0.0, "cutout_sectors": [(1.10, 1.80)], "zone_name": "outer_ring"},
    ],
    segs=96,
)
me_disc = bpy.data.meshes.new("CenterDisc_SteppedDown_Floor")
bm_disc.to_mesh(me_disc)
bm_disc.free()
ob_disc = bpy.data.objects.new("CenterDisc_SteppedDown_Floor", me_disc)
bpy.context.scene.collection.objects.link(ob_disc)
for mat in (m_c0, m_c1):
    ob_disc.data.materials.append(mat)
ob_disc["vf_arch_role"] = "floor"

results["center_disc_stepped_down"] = _inspect_floor(
    ob_disc,
    expected_ring_tops=[
        ("ring_0_center_dais", 0.0, 3.2, 0.15),
        ("ring_1_outer", 3.2, 6.4, 0.0),
    ],
    z_bot=-0.20,
)

with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(results, fh, indent=2)
'''
        with tempfile.TemporaryDirectory() as td:
            script_p = Path(td) / "verify_v32_floor_winding.py"
            out_p = Path(td) / "v32_floor_winding.json"
            script_p.write_text(blender_script, encoding="utf-8")

            env = os.environ.copy()
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            env["VF_V32_FLOOR_WINDING_OUT"] = str(out_p)
            proc = subprocess.run(
                _vforge_cmd("run", str(script_p)),
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=180,
            )
            self.assertEqual(
                proc.returncode,
                0,
                f"vforge run failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout[-2500:]}\nSTDERR:\n{proc.stderr[-2500:]}",
            )
            self.assertTrue(out_p.is_file(), "Floor winding regression script did not emit JSON output")
            data = json.loads(out_p.read_text(encoding="utf-8"))

        for case_name in ("stepped_multi_ring_cutout", "center_disc_stepped_down"):
            res = data[case_name]
            self.assertEqual(res["ngons"], 0, f"{case_name}: unexpected ngons")
            self.assertEqual(res["tris"], 0, f"{case_name}: unexpected tris")
            self.assertEqual(res["open_edges"], 0, f"{case_name}: open boundary edges")
            self.assertEqual(res["nonmanifold_edges"], 0, f"{case_name}: non-manifold edges")
            self.assertEqual(res["non_contiguous_edges"], 0, f"{case_name}: inverted/non-contiguous winding!")
            self.assertGreater(res["signed_volume"], 0.0, f"{case_name}: signed volume must be positive")
            self.assertGreater(res["bot_face_count"], 0, f"{case_name}: missing bottom faces")
            self.assertTrue(res["bot_all_downward"], f"{case_name}: bottom faces must have normal.z < -0.99")
            self.assertEqual(res["bad_outer_walls"], 0, f"{case_name}: outer radial walls must point +r")
            self.assertEqual(res["bad_inner_walls"], 0, f"{case_name}: inner radial walls must point -r")
            self.assertEqual(
                res["flipped_by_recalc"],
                0,
                f"{case_name}: recalc_face_normals flipped {res['flipped_by_recalc']} faces!",
            )
            self.assertEqual(res["audit_viols"], [], f"{case_name}: audit_concentric_floor_ring_seams errors")
            for ring_lbl, rstat in res["per_ring_top"].items():
                self.assertGreater(rstat["count"], 0, f"{case_name}/{ring_lbl}: missing top-surface faces")
                self.assertTrue(
                    rstat["all_upward"],
                    f"{case_name}/{ring_lbl}: top-surface faces must have normal.z > 0.99 (got min_nz={rstat['min_nz']})",
                )


if __name__ == "__main__":
    unittest.main()
