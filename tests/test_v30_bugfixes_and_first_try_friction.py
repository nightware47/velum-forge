"""Regression tests for Velum Forge v3.0 post-scratch-test bug fixes & first-try friction reducers.

Covers:
  1. `vflib.ugc.get_roblox_head_envelope` & `interpolate_head_radius_m` (pure-Python + block.obj fit).
  2. `vflib.refs`: `load_references` ignoring `vf_no_export`/`*_ref` rigs + applying `roll_deg`,
     plus canonical `place_camera_from_pose` matching `ref_audit._frame_pose_camera`.
  3. `vflib.quadflow.add_wrap_around_keeper_bmesh(..., band_bvh=...)`: dual-safe rear clearance
     (`0` Z-fighting AND `0` S3/S4/S6-C intra-mesh clipping simultaneously!).
  4. `vflib.quadflow`: `cap_ring_coons_quad` (relax_iters=3), `extrude_welded_rim_flange_bmesh`,
     and `add_conformed_strap_bmesh` (inward skived tip chamfer) passing `elongated-face-audit` with 0 errors.
  5. `vflib.integrity.audit_elongated_wrapped_faces` & `audit_intra_mesh_clipping`: exact
     top-N `(zone, aspect, xyz_mm)` culprit reporting directly in error output.
  6. `vflib.ref_audit`: affine-aligned `compute_semantic_zone_3d_deltas` depth residual + low-conf
     guard, and `worst_tile_mean` 28.5 deg soft-pass ONLY when global 3D form has 0 hotspots.
  7. `vflib._ref_audit.pbr_calibration`: micro-shift + inward mask erosion + single-material
     multi-zone atlas protection (`shared_multi_zone_atlas=True`, zero destructive BSDF overwrite).
  8. `docs/V30_API_CHEATSHEET.md` LF/UTF-8 hygiene & kwarg coverage.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
ENGINE_BLENDER = REPO_ROOT / "engine" / "blender"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _load_py_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _find_vforge_exe() -> Path:
    for cand in (
        REPO_ROOT / ".venv" / "Scripts" / "vforge.exe",
        REPO_ROOT / ".venv" / "bin" / "vforge",
    ):
        if cand.is_file():
            return cand
    return Path("vforge")


class TestV30BugfixesPurePython(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.ugc = _load_py_module("vf_test_ugc_v30bf", ENGINE_BLENDER / "vflib" / "ugc.py")
        cls.ref_audit = _load_py_module("vf_test_ref_audit_v30bf", ENGINE_BLENDER / "vflib" / "ref_audit.py")

    def test_roblox_head_envelope_classic_and_normal(self) -> None:
        env_c = self.ugc.get_roblox_head_envelope("classic")
        self.assertEqual(env_c["scale_mode"], "classic")
        self.assertGreaterEqual(len(env_c["head_rings_m"]), 4)
        # Eye top on Classic is -0.285 studs = -0.0798 m; recommended visor tip stays strictly above!
        self.assertAlmostEqual(env_c["eye_band_m"]["z_top_m"], -0.0798, places=3)
        self.assertGreater(env_c["recommended_hat_fit_m"]["visor_tip_min_z_m"], env_c["eye_band_m"]["z_top_m"])
        r_top = self.ugc.interpolate_head_radius_m(env_c, 0.0)
        r_mid = self.ugc.interpolate_head_radius_m(env_c, -0.025)
        self.assertGreater(r_mid, r_top)
        self.assertGreater(r_mid, 0.12)

        env_n = self.ugc.get_roblox_head_envelope("normal")
        self.assertEqual(env_n["scale_mode"], "normal")
        self.assertAlmostEqual(env_n["eye_band_m"]["z_top_m"], -0.1050, places=3)
        self.assertGreater(env_n["recommended_hat_fit_m"]["min_inner_rx_m"], 0.08)

    def test_semantic_zone_depth_affine_alignment_no_80mm_bogus_recess(self) -> None:
        h, w = 128, 128
        mask = np.zeros((h, w), dtype=bool)
        mask[24:104, 24:104] = True
        # Synthetic identical ramp depth with a large linear scale+offset difference between Poisson & Z-buffer!
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        base_d = np.clip(60.0 + (xx - 24.0) * 1.4 + (yy - 24.0) * 0.4, 15.0, 240.0)
        mod_dep = np.where(mask, base_d, 0.0).astype(np.float32)
        # Shift ref depth by -45 u8 levels & scale 0.80x (classic Poisson vs Z-buffer affine shift!)
        ref_dep = np.where(mask, np.clip(base_d * 0.80 - 25.0, 12.0, 244.0), 0.0).astype(np.float32)

        # Build a clean zone_id RGBA canvas with 2 zones (large body + small 12px keeper)
        z_rgba = np.zeros((h, w, 4), dtype=np.uint8)
        z_rgba[24:104, 24:104] = (1, 1, 0, 255)
        z_rgba[56:68, 40:52] = (2, 1, 0, 255)
        z_lookup = {(1, 1): (1, "body"), (1, 2): (2, "keeper_r")}

        res = self.ref_audit.compute_semantic_zone_3d_deltas(
            mask,
            mask,
            ref_bbox=(24, 24, 104, 104),
            zone_id_rgba=z_rgba,
            zone_lookup=z_lookup,
            depth_arrays={"ref_depth_u8": ref_dep, "mod_depth_u8": mod_dep},
            camera_meta={"z_near_m": 1.0, "z_far_m": 1.45, "lens_mm": 120.0, "scene_scale": 1.0},
            ref_length_mm=450.0,
        )
        self.assertTrue(res["available"])
        by_name = {z["zone_name"]: z for z in res["zones"]}
        # After affine alignment, identical underlying 3D ramp MUST have ~0 mm residual (NOT ~80 mm!)
        self.assertLess(abs(float(by_name["keeper_r"]["depth_delta_mm"])), 5.0)
        self.assertLess(abs(float(by_name["body"]["depth_delta_mm"])), 5.0)

    def test_worst_tile_mean_edge_noise_soft_pass_guarded(self) -> None:
        # Build clean OpenGL normal map pair (`128x128` smooth hemisphere) where 1 small 6x6 edge tile
        # has ~27 deg error (e.g. thin specular rim noise) while global mean <= 10 deg & 0 hotspots!
        h, w = 128, 128
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        ux = (xx - 64.0) / 52.0
        uy = -(yy - 64.0) / 52.0
        r2 = ux * ux + uy * uy
        mask = r2 <= 1.0
        nz = np.sqrt(np.clip(1.0 - r2, 0.05, 1.0))

        def _enc(nx_a, ny_a, nz_a):
            norm = np.sqrt(nx_a * nx_a + ny_a * ny_a + nz_a * nz_a) + 1e-8
            rgba = np.zeros((h, w, 4), dtype=np.uint8)
            rgba[..., 0] = np.clip((nx_a / norm * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
            rgba[..., 1] = np.clip((ny_a / norm * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
            rgba[..., 2] = np.clip((nz_a / norm * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
            rgba[..., 3] = np.where(mask, 255, 0).astype(np.uint8)
            rgba[~mask, :3] = (128, 128, 255)
            return rgba

        ref_n = _enc(ux, uy, nz)
        # Rotate normals by 34 deg strictly inside ONE 6x6 tile (`gx=1, gy=1` -> after 3x3 macro blur,
        # tile mean sits right in `(26.2..28.2 deg)` — proving the 28.5 deg soft-pass with 0 hotspots!)
        ang_rad = math.radians(34.0)
        ca, sa = math.cos(ang_rad), math.sin(ang_rad)
        mx = ux.copy()
        my = uy.copy()
        mz = nz.copy()
        tile_m = mask & (yy >= 27) & (yy < 49) & (xx >= 27) & (xx < 49)
        mx[tile_m] = ux[tile_m] * ca + nz[tile_m] * sa
        mz[tile_m] = -ux[tile_m] * sa + nz[tile_m] * ca
        mod_n = _enc(mx, my, mz)

        out = self.ref_audit.compute_normal_verification_metrics(
            ref_n[..., :3],
            mod_n,
            ref_mask=mask,
            ref_bbox=(12, 12, 116, 116),
        )
        self.assertTrue(out["available"])
        self.assertGreater(out["worst_tile_macro_tol_mean_deg"], 26.0)
        self.assertLess(out["worst_tile_macro_tol_mean_deg"], 28.5)
        self.assertTrue(out["pass_3d_form"], f"Expected soft-pass on isolated 27 deg edge tile with 0 hotspots: {out}")

    def test_v30_api_cheatsheet_hygiene_and_keywords(self) -> None:
        p = REPO_ROOT / "docs" / "V30_API_CHEATSHEET.md"
        self.assertTrue(p.is_file())
        raw = p.read_bytes()
        self.assertEqual(raw.count(b"\r"), 0)
        txt = raw.decode("utf-8")
        self.assertEqual(len([c for c in txt if ord(c) > 0xFFFF]), 0)
        for tok in (
            "weave_pitch_mm",
            "tuck_into_band_m",
            "resolve_component_segs",
            "weld_dist",
            "place_camera_from_pose",
            "get_roblox_head_envelope",
        ):
            self.assertIn(tok, txt)


class TestV30BugfixesInBlender(unittest.TestCase):
    def test_blender_refs_primitives_audits_and_shared_atlas_calibration(self) -> None:
        vforge = _find_vforge_exe()
        with tempfile.TemporaryDirectory(prefix="vf_v30_bf_") as td:
            root = Path(td)
            out_json = root / "results.json"
            probe_py = root / "probe_v30_bugfixes.py"
            probe_py.write_text(
                f"""import json, math, os, sys
from pathlib import Path
sys.path.insert(0, r"{ENGINE_BLENDER}")
import bmesh, bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from vflib import core, integrity, quadflow, ref_audit, refs, ugc
import qa_check

root = Path(r"{root}")
results = {{}}

# --- 1. refs.load_references ignores vf_no_export dummy rig & applies roll_deg; place_camera_from_pose ---
core.reset_scene_with_project_layout()
# Create small 0.36 m target mesh at origin
bm_t = bmesh.new()
bmesh.ops.create_cube(bm_t, size=0.36)
me_t = bpy.data.meshes.new("TargetCap")
bm_t.to_mesh(me_t)
bm_t.free()
ob_t = bpy.data.objects.new("TargetCap", me_t)
bpy.context.scene.collection.objects.link(ob_t)

# Create huge 1.8 m vf_no_export dummy rig inside VF_UGC_Dummy_ref (must be IGNORED by load_references!)
dummy_col = core.fresh_collection("VF_UGC_Dummy_ref")
dummy_col["vf_no_export"] = True
bm_d = bmesh.new()
bmesh.ops.create_cube(bm_d, size=1.80)
for v in bm_d.verts:
    v.co.z -= 0.90
me_d = bpy.data.meshes.new("Rig1_Body")
bm_d.to_mesh(me_d)
bm_d.free()
ob_d = bpy.data.objects.new("Rig1_Body", me_d)
ob_d["vf_no_export"] = True
ob_d["vf_ignore_qa"] = True
dummy_col.objects.link(ob_d)

# Write dummy ref image + asset_spec.json with roll_deg = -6.0
ref_dir = root / "references"
ref_dir.mkdir(exist_ok=True)
ref_img_p = ref_dir / "ref_hero_3q.png"
img_b = bpy.data.images.new("RefTmp", 64, 64, alpha=True)
px = np.ones((64, 64, 4), dtype=np.float32)
px[16:48, 16:48, :3] = (0.12, 0.14, 0.22)
px[28:36, 16:48, :3] = (0.85, 0.68, 0.24)
img_b.pixels.foreach_set(px.ravel())
img_b.filepath_raw = str(ref_img_p)
img_b.file_format = "PNG"
img_b.save()
(root / "asset_spec.json").write_text(json.dumps({{
    "target_length_m": 0.36,
    "references": [{{
        "filename": "ref_hero_3q.png",
        "path": str(ref_img_p),
        "view": "hero",
        "projection": "perspective",
        "camera": {{"lens_mm": 150.0, "azimuth_deg": 28.0, "elevation_deg": 12.0, "roll_deg": -6.0, "distance_scale": 1.15}},
    }}],
}}), encoding="utf-8")

refs.load_references(str(root))
ref_cam = bpy.data.objects.get("VF_RefCam_00_hero")
results["ref_cam_found"] = ref_cam is not None
results["ref_cam_roll_prop"] = float(ref_cam.get("vf_ref_roll_deg", 0.0)) if ref_cam else None
results["ref_cam_dist_m"] = float(ref_cam.location.length) if ref_cam else 999.0
# With 0.36 m cap (r=0.31 m) at 150 mm lens, dist ~ 3.9 m (whereas 1.8 m rig would be > 15 m!)
results["ref_cam_loc_x_positive"] = bool(ref_cam.location.x > 0.0) if ref_cam else False

# Compare place_camera_from_pose against ref_audit._frame_pose_camera (exact parity!)
c_d1 = bpy.data.cameras.new("PoseA")
c_o1 = bpy.data.objects.new("PoseA", c_d1)
bpy.context.scene.collection.objects.link(c_o1)
refs.place_camera_from_pose(c_o1, [ob_t], lens_mm=158.0, azimuth_deg=28.0, elevation_deg=12.0, roll_deg=-6.0, res_x=512, res_y=512)
c_d2 = bpy.data.cameras.new("PoseB")
c_o2 = bpy.data.objects.new("PoseB", c_d2)
bpy.context.scene.collection.objects.link(c_o2)
lo_t, hi_t = core.world_bbox([ob_t])
ref_audit._frame_pose_camera(c_o2, lo_t, hi_t, lens_mm=158.0, azimuth_deg=28.0, elevation_deg=12.0, roll_deg=-6.0, res_x=512, res_y=512, distance_scale=1.15)
results["pose_loc_diff_mm"] = round(float((c_o1.location - c_o2.location).length) * 1000.0, 4)
results["pose_rot_diff_deg"] = round(math.degrees(c_o1.rotation_euler.to_quaternion().rotation_difference(c_o2.rotation_euler.to_quaternion()).angle), 4)

# --- 2. Pillar 2 primitives + add_wrap_around_keeper_bmesh(band_bvh=...) -> 0 zfight, 0 clip, 0 elongated ---
core.reset_scene_with_project_layout()
bm = bmesh.new()
uv_l = bm.loops.layers.uv.new("UVMap")
zmeta = {{}}

# Build hollow cylindrical band (44 segs, r_out=0.140, r_in=0.134 -> 6.0 mm wall, z=0.0..0.06)
N = 44
r_out_x, r_out_y = 0.136, 0.148
wall_t = 0.0060
o_bot = [bm.verts.new((r_out_x * math.cos(2*math.pi*k/N), r_out_y * math.sin(2*math.pi*k/N), 0.00)) for k in range(N)]
o_mid = [bm.verts.new((r_out_x * math.cos(2*math.pi*k/N), r_out_y * math.sin(2*math.pi*k/N), 0.015)) for k in range(N)]
o_top = [bm.verts.new((r_out_x * math.cos(2*math.pi*k/N), r_out_y * math.sin(2*math.pi*k/N), 0.065)) for k in range(N)]
i_bot = [bm.verts.new(((r_out_x - wall_t) * math.cos(2*math.pi*k/N), (r_out_y - wall_t) * math.sin(2*math.pi*k/N), 0.00)) for k in range(N)]
i_top = [bm.verts.new(((r_out_x - wall_t) * math.cos(2*math.pi*k/N), (r_out_y - wall_t) * math.sin(2*math.pi*k/N), 0.060)) for k in range(N)]
band_f = []
for ra, rb in ((o_bot, o_mid), (o_mid, o_top), (i_top, i_bot)):
    for k in range(N):
        kn = (k + 1) % N
        f = bm.faces.new((ra[k], ra[kn], rb[kn], rb[k]))
        for lp, uv_c in zip(f.loops, ((0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45))):
            lp[uv_l].uv = uv_c
        band_f.append(f)
for k in range(N):
    kn = (k + 1) % N
    f = bm.faces.new((i_bot[k], i_bot[kn], o_bot[kn], o_bot[k]))
    for lp, uv_c in zip(f.loops, ((0.05, 0.05), (0.45, 0.05), (0.45, 0.45), (0.05, 0.45))):
        lp[uv_l].uv = uv_c
    band_f.append(f)
quadflow.tag_faces_zone(bm, band_f, "band", zmeta)

# Cap top & inner cavity via cap_ring_coons_quad (must pass elongated-face-audit with relax_iters=3!)
quadflow.cap_ring_coons_quad(bm, o_top, dome_h=0.012, uv_lay=uv_l, uv_box=(0.52, 0.52, 0.96, 0.96), zone_name="crown_top", zone_meta=zmeta)
quadflow.cap_ring_coons_quad(bm, i_top, dome_h=0.008, flip_winding=True, uv_lay=uv_l, uv_box=(0.52, 0.05, 0.96, 0.45), zone_name="liner", zone_meta=zmeta)

# Extrude welded rim flange (visor) on front arc (exact u_coords matching host loop angles!)
front_idxs = [k for k in range(N) if math.sin(2*math.pi*k/N) > 0.25]
top_rv = [o_mid[k] for k in front_idxs]
bot_rv = [o_bot[k] for k in front_idxs]
n_fr = len(front_idxs)
ang0 = 2.0 * math.pi * front_idxs[0] / float(N)
ang1 = 2.0 * math.pi * front_idxs[-1] / float(N)
def _eval_v(u, s, is_top):
    ang = ang0 + u * (ang1 - ang0)
    ca, sa = math.cos(ang), math.sin(ang)
    env = math.sin(math.pi * max(0.0, min(1.0, u))) ** 0.72
    ext = 0.068 * s * env
    x = (r_out_x + ext) * ca
    y = (r_out_y + ext) * sa
    z_top = 0.015 - 0.040 * s * (env ** 0.85)
    thick = 0.0050 * (1.0 - 0.25 * s)
    return (x, y, z_top if is_top else (z_top - thick))
quadflow.extrude_welded_rim_flange_bmesh(
    bm, top_rv, bot_rv, _eval_v,
    top_uv_box=(0.05, 0.52, 0.45, 0.96), uv_lay=uv_l, zone_name="visor", zone_meta=zmeta,
)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
bm.normal_update()
host_bvh = BVHTree.FromBMesh(bm)

# Build conformed strap WITH slim skived rounded tabs (1:1 host-loop spacing so 0 chordal float,
# and tabs strictly outside the main body `[22..158 deg]` -> zero self-overlap!)
def _band_frame(th):
    x = r_out_x * math.cos(th)
    y = r_out_y * math.sin(th)
    n = Vector((math.cos(th) / r_out_x, math.sin(th) / r_out_y, 0.0)).normalized()
    return (Vector((x, y, 0.028)), n, Vector((0.0, 0.0, 1.0)))

st_list = []
for k in range(21):
    frac = k / 20.0
    th = math.radians(22.0 + 136.0 * frac)
    pos, nrm, binrm = _band_frame(th)
    st_list.append({{"pos": pos, "normal": nrm, "binormal": binrm, "width": 0.015, "thickness": 0.0022}})
quadflow.add_conformed_strap_bmesh(
    bm, st_list, host_bvh=host_bvh, tuck_depth_m=0.0007,
    end_tabs={{
        "start": {{"eval_frame_fn": _band_frame, "anchor_param": math.radians(14.5), "anchor_radius": 0.009, "param_per_m": 1.0 / 0.142}},
        "end": {{"eval_frame_fn": _band_frame, "anchor_param": math.radians(165.5), "anchor_radius": 0.009, "param_per_m": 1.0 / 0.142}},
    }},
    uv_lay=uv_l, zone_name="chin_strap", zone_meta=zmeta,
)

# Build wrap-around keeper WITH `band_bvh=host_bvh` (MUST pass BOTH zfighting AND intra-mesh-clipping!)
th_k = math.radians(45.0)
pk, nk, bk = _band_frame(th_k)
loc_kp, _, _, _ = host_bvh.ray_cast(pk + nk * 0.020, -nk, 0.060)
if loc_kp is not None:
    pk = loc_kp
tk = bk.cross(nk).normalized()
kp_res = quadflow.add_wrap_around_keeper_bmesh(
    bm, pk + nk * 0.00075, tk, nk, bk, 0.015, 0.0022,
    band_bvh=host_bvh, wall_thick=0.0012, axial_len=0.0085, tuck_into_band_m=0.0012, uv_lay=uv_l,
)
quadflow.tag_faces_zone(bm, kp_res["faces"], "keeper_r", zmeta)

me_cap = bpy.data.meshes.new("CapTest")
bm.to_mesh(me_cap)
bm.free()
ob_cap = bpy.data.objects.new("CapTest", me_cap)
ob_cap["vf_assembly_mode"] = "hybrid"
ob_cap["vf_ugc_type"] = "hat"
ob_cap["vf_beveled_rim"] = True
ob_cap["vf_variable_wall_shell"] = True
quadflow.apply_zone_metadata(ob_cap, zmeta)
bpy.context.scene.collection.objects.link(ob_cap)

results["elongated_errors"] = integrity.audit_elongated_wrapped_faces([ob_cap])
results["clipping_errors"] = integrity.audit_intra_mesh_clipping([ob_cap], profile="roblox-ugc")

# Run exact _run_fast_zfighting_check on ob_cap using REAL connected island IDs (matching qa_check.py!)
bm_z = bmesh.new()
bm_z.from_mesh(ob_cap.data)
bmesh.ops.triangulate(bm_z, faces=bm_z.faces[:])
bm_z.verts.ensure_lookup_table()
bm_z.faces.ensure_lookup_table()
# Assign true connected-component island IDs per face
v_isl_z = {{}}
isl_id_z = 0
for v0 in bm_z.verts:
    if v0.index in v_isl_z:
        continue
    isl_id_z += 1
    stk = [v0]
    v_isl_z[v0.index] = isl_id_z
    while stk:
        cv = stk.pop()
        for e in cv.link_edges:
            ov = e.other_vert(cv)
            if ov.index not in v_isl_z:
                v_isl_z[ov.index] = isl_id_z
                stk.append(ov)
verts_z = [v.co.copy() for v in bm_z.verts]
tris_z = [[v.index for v in f.verts] for f in bm_z.faces]
tri_meta_z = [(0, v_isl_z[f.verts[0].index], f.normal.copy()) for f in bm_z.faces]
lo_z = Vector((min(v.x for v in verts_z), min(v.y for v in verts_z), min(v.z for v in verts_z)))
hi_z = Vector((max(v.x for v in verts_z), max(v.y for v in verts_z), max(v.z for v in verts_z)))
zf_pairs, _ = qa_check._run_fast_zfighting_check([ob_cap], verts_z, tris_z, tri_meta_z, [(lo_z, hi_z)], [0], eps=0.0010, profile="roblox-ugc")
bm_z.free()
results["zfighting_pairs"] = len(zf_pairs)

# --- 3. Deliberate bad elongated quad reports exact top-N culprit (zone, asp, xyz_mm) ---
bm_bad = bmesh.new()
# Flat box with a 16:1 coplanar needle strip split on top face
vs_b = [
    bm_bad.verts.new((0.0, 0.0, 0.0)), bm_bad.verts.new((0.16, 0.0, 0.0)),
    bm_bad.verts.new((0.16, 0.10, 0.0)), bm_bad.verts.new((0.0, 0.10, 0.0)),
    bm_bad.verts.new((0.0, 0.0, 0.05)), bm_bad.verts.new((0.16, 0.0, 0.05)),
    bm_bad.verts.new((0.16, 0.008, 0.05)), bm_bad.verts.new((0.0, 0.008, 0.05)),
    bm_bad.verts.new((0.16, 0.10, 0.05)), bm_bad.verts.new((0.0, 0.10, 0.05)),
]
f_needle = bm_bad.faces.new((vs_b[4], vs_b[5], vs_b[6], vs_b[7]))
f_rest = bm_bad.faces.new((vs_b[7], vs_b[6], vs_b[8], vs_b[9]))
zm_bad = {{}}
quadflow.tag_faces_zone(bm_bad, [f_needle, f_rest], "needle_panel", zm_bad)
me_bad = bpy.data.meshes.new("BadNeedle")
bm_bad.to_mesh(me_bad)
bm_bad.free()
ob_bad = bpy.data.objects.new("BadNeedle", me_bad)
quadflow.apply_zone_metadata(ob_bad, zm_bad)
bpy.context.scene.collection.objects.link(ob_bad)
bad_msgs = integrity.audit_elongated_wrapped_faces([ob_bad])
results["bad_elongated_msg"] = bad_msgs[0] if bad_msgs else ""

# --- 4. Single-material multi-zone atlas guard in calibrate_materials_closed_loop ---
core.reset_scene_with_project_layout()
mat_shared = bpy.data.materials.new("M_SharedAtlas")
mat_shared.use_nodes = True
bsdf_s = next(n for n in mat_shared.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
bsdf_s.inputs["Base Color"].default_value = (0.2, 0.2, 0.2, 1.0)
bm_s = bmesh.new()
bmesh.ops.create_cube(bm_s, size=0.4)
zm_s = {{}}
f_list = list(bm_s.faces)
quadflow.tag_faces_zone(bm_s, f_list[:3], "zone_dark", zm_s)
quadflow.tag_faces_zone(bm_s, f_list[3:], "zone_gold", zm_s)
me_s = bpy.data.meshes.new("SharedAtlasObj")
bm_s.to_mesh(me_s)
bm_s.free()
me_s.materials.append(mat_shared)
ob_s = bpy.data.objects.new("SharedAtlasObj", me_s)
quadflow.apply_zone_metadata(ob_s, zm_s)
bpy.context.scene.collection.objects.link(ob_s)

calib = ref_audit.calibrate_materials_closed_loop(
    bpy.context.scene, [ob_s], str(ref_img_p),
    kind="ugc", lighting_mode="studio_negative_fill",
    pose={{"lens_mm": 80.0, "azimuth_deg": 35.0, "elevation_deg": 25.0, "roll_deg": 0.0}},
    samples=4, res=128, max_iters=2, apply_to_scene=True,
)
results["calib_shared_atlas"] = bool(calib.get("shared_multi_zone_atlas"))
results["calib_iters_run"] = len(calib.get("iterations") or [])
results["calib_mat_untouched"] = not bool(mat_shared.get("vf_pbr_calibrated"))
results["calib_flags"] = {{k: v.get("flags") for k, v in (calib.get("regions") or {{}}).items()}}

Path(r"{out_json}").write_text(json.dumps(results, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )

            env = os.environ.copy()
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"
            cp = subprocess.run(
                [str(vforge), "run", str(probe_py)],
                capture_output=True,
                text=True,
                timeout=120,
                env=env,
            )
            self.assertEqual(cp.returncode, 0, f"probe failed:\nSTDOUT:\n{cp.stdout}\nSTDERR:\n{cp.stderr}")
            data = json.loads(out_json.read_text(encoding="utf-8"))

            # 1. refs.py checks
            self.assertTrue(data["ref_cam_found"])
            self.assertAlmostEqual(data["ref_cam_roll_prop"], -6.0, places=3)
            self.assertLess(data["ref_cam_dist_m"], 6.5, f"Dummy rig polluted ref cam distance: {data}")
            self.assertTrue(data["ref_cam_loc_x_positive"])
            self.assertLess(data["pose_loc_diff_mm"], 0.1)
            self.assertLess(data["pose_rot_diff_deg"], 0.01)

            # 2. Pillar 2 primitives + keeper band_bvh checks
            self.assertEqual(data["elongated_errors"], [], f"Pillar 2 primitives failed elongated audit: {data['elongated_errors']}")
            self.assertEqual(data["clipping_errors"], [], f"Keeper/strap/visor failed clipping audit: {data['clipping_errors']}")
            self.assertEqual(data["zfighting_pairs"], 0, f"Keeper with band_bvh tripped zfighting: {data['zfighting_pairs']}")

            # 3. Culprit reporting check
            self.assertIn("top=[#1 needle_panel asp=", data["bad_elongated_msg"])
            self.assertIn("mm]", data["bad_elongated_msg"])

            # 4. Shared multi-zone atlas guard check
            self.assertTrue(data["calib_shared_atlas"])
            self.assertEqual(data["calib_iters_run"], 1)
            self.assertTrue(data["calib_mat_untouched"])


if __name__ == "__main__":
    unittest.main()
