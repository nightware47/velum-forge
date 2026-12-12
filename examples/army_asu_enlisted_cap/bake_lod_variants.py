"""Velum Forge Stage 5-6 -- U.S. Army ASU Enlisted Service Cap: 2K Cycles GPU PBR Bake, LOD0 Export & Showcase.

User-locked settings for this asset (honored from `asset_spec.json`, env, and CLI -- default OFF):
  - `generate_variants = False` -> 1 primary Enlisted ASU finish ONLY (no alternate palettes, no `variants_lineup.png`).
  - `generate_lods     = False` -> clean `LOD0` ONLY (no `LOD1`-`LOD3`, no `lods/`, no `lod_comparison_sheet.png`).

Pipeline:
  1. Rebuild the 6 Roblox MeshParts via `build_army_asu_enlisted_cap.build_all()`
     (`Crown`, `InteriorLiner`, `BandBraid`, `Visor`, `ChinStrap`, `HardwareBrass`).
  2. Pack ONE shared non-overlapping `2048x2048` `UVMap` atlas across all 6 parts with weighted texel budget:
       Coat of Arms medallion face x4.0 (preserved `GraphicUV` planar emblem island), side buttons x2.8,
       gold braid x1.8, brass rims x1.8, patent visor x1.5, chin strap x1.5, mohair x1.3, interior
       sweatband / quilted satin crest x1.25, wool crown x1.0, under-visor x0.9, buried/hidden faces x0.3.
     Region borders are split before `smart_project` (zero cross-region bleed), then re-welded and
     clamped (`vflib.bake.reweld_and_clamp_uvs`, clamp-before-nudge).
  3. Power-safe GPU-only Cycles (`vflib.bake.enable_cycles_gpu`) bakes of the 6-map set:
       `Color` (sRGB, linear Base Color x linear cavity AO -> `lin_arr_to_srgb`), OpenGL tangent `Normal`,
       `Roughness`, `Metalness`, `AO`, channel-packed `ORM` (R=AO, G=Roughness, B=Metalness).
  4. Renders `variant_enlisted_asu.png`, `baked_closeup.png`, `baked_underside_closeup.png`,
     `baked_photo_comparison.png` (vs `references/ref_hero_3q.jpg`) and `blender-render-check.png`.
  5. Exports clean `LOD0` Roblox bundle (`export/`, 0 `_src` suffixes) + `army_asu_enlisted_cap.glb`,
     saves the master `.blend`, and syncs `.blend`, `.glb`, `blender-render-check.png` to `core.DESIGN_OUTPUT_DIR`.

Run:
    vforge bake "examples/army_asu_enlisted_cap/bake_lod_variants.py"
    vforge bake "examples/army_asu_enlisted_cap/bake_lod_variants.py" -- --rerender   (renders only, from master .blend)
"""
from __future__ import annotations

import importlib
import json
import math
import os
import shutil
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Quaternion, Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(THIS_DIR, "..", ".."))
ENGINE_BLENDER = os.path.join(REPO_ROOT, "engine", "blender")
for _p in (THIS_DIR, REPO_ROOT, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import bake, core, export, gameready, mats, render  # noqa: E402
import build_army_asu_enlisted_cap as builder  # noqa: E402

importlib.reload(builder)

ASSET = "ArmyASUEnlistedCap"
SLUG = "army_asu_enlisted_cap"
VARIANT_ID = "enlisted_asu"
TEX_SET = "cap_hero"
BAKE_RES = 2048
BAKE_MARGIN_PX = 16
ATLAS_MARGIN = 0.0045           # ~9 px gutter between packed islands at 2048
AO_DISTANCE_M = 0.030           # 3 cm cavity AO (an enclosed hat interior would crush to black at 10 m)
PART_ORDER = ("Crown", "InteriorLiner", "BandBraid", "Visor", "ChinStrap", "HardwareBrass")

BAKE_UV = "UVMap"
GRAPHIC_UV = "GraphicUV"
DISK_GRAPHIC_DIAM_M = 0.0381    # AR 670-1 1.5" (38.1 mm) rimless 3D Coat of Arms medallion (1.0x CAD)
BUTTON_GRAPHIC_DIAM_M = 0.0148  # `planar_uv_diam` used by the builder for the side buttons
BLANK_GRAPHIC_UV = (0.04, 0.04)

W_HIDDEN = 0.30
TEXEL_WEIGHTS = {
    "emblem_disk": 7.2,
    "emblem_button": 3.8,
    "gold": 3.7,
    "mohair": 3.7,
    "strap": 3.5,
    "patent": 4.8,
    "brass_rim": 2.2,
    "liner": 1.8,
    "crown": 0.85,
    "undervisor": 0.45,
    "hidden": 0.15,
}

TEX_DIR = os.path.join(THIS_DIR, "textures")
EXPORT_DIR = os.path.join(THIS_DIR, "export")
RENDERS_DIR = os.path.join(THIS_DIR, "renders")
LODS_DIR = os.path.join(THIS_DIR, "lods")
REF_JPG = os.path.join(THIS_DIR, "references", "ref_hero_3q.jpg")
MASTER_BLEND = os.path.join(THIS_DIR, f"{SLUG}.blend")
MASTER_GLB = os.path.join(THIS_DIR, f"{SLUG}.glb")
REPORT_JSON = os.path.join(THIS_DIR, "bake_report.json")

# Reference photo hero direction (Iter 17 verified 1:1 camera: az=24.0, el=17.0, roll=-5.5, lens=55.0 mm)
_AZ, _EL = math.radians(24.0), math.radians(17.0)
HERO_DIR = (math.sin(_AZ) * math.cos(_EL), math.cos(_AZ) * math.cos(_EL), math.sin(_EL))
HERO_ROLL_DEG = -5.5


# ---------------------------------------------------------------------------
# 0. Opt-in flags (asset_spec.json -> env -> CLI), both default False
# ---------------------------------------------------------------------------
def read_opt_in_flags() -> tuple[bool, bool]:
    spec: dict = {}
    spec_path = os.path.join(THIS_DIR, "asset_spec.json")
    if os.path.isfile(spec_path):
        try:
            with open(spec_path, encoding="utf-8-sig") as fh:
                spec = json.load(fh)
        except Exception:
            spec = {}

    def _resolve(spec_key: str, env_key: str, pos_flag: str, neg_flag: str) -> bool:
        val = bool(spec.get(spec_key, False))
        env_raw = os.environ.get(env_key)
        if env_raw is not None and env_raw.strip():
            val = env_raw.strip().lower() in ("1", "true", "yes", "on")
        if pos_flag in sys.argv:
            val = True
        if neg_flag in sys.argv:
            val = False
        return val

    return (
        _resolve("generate_variants", "VELUM_GENERATE_VARIANTS", "--variants", "--no-variants"),
        _resolve("generate_lods", "VELUM_GENERATE_LODS", "--lods", "--no-lods"),
    )


# ---------------------------------------------------------------------------
# 1. Weighted shared 2048x2048 atlas packer (GraphicUV emblem preservation)
# ---------------------------------------------------------------------------
def _unpitch_point_normal(c: Vector, n: Vector) -> tuple[Vector, Vector]:
    """Transform pitched world-space `(c, n)` back into upright head-space for exact classification."""
    pitch_deg = float(getattr(builder, "PITCH_DEG", 0.0))
    if abs(pitch_deg) < 1e-6:
        return c, n
    from mathutils import Matrix

    inv_rot = Matrix.Rotation(-math.radians(pitch_deg), 3, "X")
    piv = Vector((0.0, builder.Y_CENTER, 0.05))
    return inv_rot @ (c - piv) + piv, (inv_rot @ n).normalized()


def _oval_metrics(c: Vector) -> tuple[float, Vector]:
    """Return `(rho, radial_out)` of point `c` relative to the cap band oval."""
    rx, ry, yc = builder.BAND_RX, builder.BAND_RY, builder.Y_CENTER
    rho = math.hypot(c.x / rx, (c.y - yc) / ry)
    rad = Vector((c.x / (rx * rx), (c.y - yc) / (ry * ry), 0.0))
    if rad.length < 1e-9:
        return rho, Vector((0.0, 1.0, 0.0))
    return rho, rad.normalized()


def _has_emblem_uv(f: bmesh.types.BMFace, guv) -> bool:
    if guv is None:
        return False
    for lp in f.loops:
        u = lp[guv].uv
        if abs(u.x - BLANK_GRAPHIC_UV[0]) < 1e-4 and abs(u.y - BLANK_GRAPHIC_UV[1]) < 1e-4:
            return False
    us = [lp[guv].uv.x for lp in f.loops]
    vs = [lp[guv].uv.y for lp in f.loops]
    return (max(us) - min(us)) > 1e-5 or (max(vs) - min(vs)) > 1e-5


def classify_face(part: str, f: bmesh.types.BMFace, guv) -> str:
    """Map every polygon to a texel-budget region key (see `TEXEL_WEIGHTS`)."""
    c, n = _unpitch_point_normal(f.calc_center_median(), f.normal)
    mi = f.material_index
    rho, rad = _oval_metrics(c)
    n_rad = n.x * rad.x + n.y * rad.y

    if part == "Crown":
        # Inner hollow cavity ceiling is covered by the InteriorLiner; keep outer flared quarter-band!
        return "hidden" if (n.z < -0.30 and n_rad < 0.25) else "crown"
    if part == "InteriorLiner":
        # Visible inner sweatband (n_rad < -0.25) + quilted dome (n.z < -0.10); outer back wall/ceiling hidden
        return "liner" if (n.z < -0.10 or n_rad < -0.25) else "hidden"
    if part == "BandBraid":
        if n_rad <= 0.30:
            return "hidden"
        return "gold" if mi == 1 else "mohair"
    if part == "Visor":
        return "patent" if mi == 0 else "undervisor"
    if part == "ChinStrap":
        return "hidden" if n_rad < -0.50 else "strap"
    if part == "HardwareBrass":
        if mi == 0:
            if n.y > 0.05 and _has_emblem_uv(f, guv):
                return "emblem_disk"
            return "hidden" if n.y < -0.30 else "brass_rim"
        if n_rad > 0.45 and _has_emblem_uv(f, guv):
            return "emblem_button"
        return "hidden" if n_rad < -0.30 else "brass_rim"
    return "crown"


def _uv_area(f: bmesh.types.BMFace, uvl) -> float:
    pts = [lp[uvl].uv for lp in f.loops]
    a2 = 0.0
    for i in range(len(pts)):
        j = (i + 1) % len(pts)
        a2 += pts[i].x * pts[j].y - pts[j].x * pts[i].y
    return 0.5 * abs(a2)


def _select_only(objs: list[bpy.types.Object]) -> None:
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]


def _unwrap_isotropic_strips(bm: bmesh.types.BMesh, part: str, uvl, guv, k_uv: float) -> None:
    """Replace smart_project on curved `BandBraid` / `ChinStrap` sectors with 1:1 isotropic strip UVs.

    Prevents `smart_project` from edge-on squashing curved cylinder strips (`35:1` anisotropy).
    Uses continuous `GraphicUV` coordinates scaled per-island by exact 3D arc-lengths `(L_u, L_v)`!
    """
    if guv is None:
        return
    # Group connected faces of matching strip region
    visited: set[int] = set()
    for seed in bm.faces:
        if seed.index in visited:
            continue
        reg = classify_face(part, seed, guv)
        if reg not in ("gold", "mohair", "strap"):
            continue
        stack = [seed]
        comp: list[bmesh.types.BMFace] = []
        visited.add(seed.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited and classify_face(part, nf, guv) == reg:
                        visited.add(nf.index)
                        stack.append(nf)

        # Skip CAD keeper sub-islands on ChinStrap (keep their smart_project UVs if guv has wrap jumps)
        max_du, max_dv = 0.0, 0.0
        for f in comp:
            fus = [lp[guv].uv.x for lp in f.loops]
            fvs = [lp[guv].uv.y for lp in f.loops]
            max_du = max(max_du, max(fus) - min(fus))
            max_dv = max(max_dv, max(fvs) - min(fvs))
        if max_du > 0.85 or max_dv > 0.85:
            continue  # wrap seam inside island (e.g. CAD keeper sleeve); keep smart_project

        # Compute exact average 3D meters per unit GraphicUV (L_u, L_v) via triangle Jacobians
        lu_sum, lv_sum, w_sum = 0.0, 0.0, 0.0
        for f in comp:
            if len(f.loops) < 3:
                continue
            p0 = f.loops[0].vert.co
            g0 = f.loops[0][guv].uv
            for k in range(1, len(f.loops) - 1):
                p1, p2 = f.loops[k].vert.co, f.loops[k + 1].vert.co
                g1, g2 = f.loops[k][guv].uv, f.loops[k + 1][guv].uv
                du1, dv1 = g1.x - g0.x, g1.y - g0.y
                du2, dv2 = g2.x - g0.x, g2.y - g0.y
                det = du1 * dv2 - du2 * dv1
                if abs(det) < 1e-10:
                    continue
                dp1 = p1 - p0
                dp2 = p2 - p0
                dp_du = (dp1 * dv2 - dp2 * dv1) / det
                dp_dv = (dp2 * du1 - dp1 * du2) / det
                area = abs(det)
                lu_sum += dp_du.length * area
                lv_sum += dp_dv.length * area
                w_sum += area
        if w_sum <= 1e-12:
            continue
        L_u = lu_sum / w_sum
        L_v = lv_sum / w_sum

        gus = [lp[guv].uv.x for f in comp for lp in f.loops]
        gvs = [lp[guv].uv.y for f in comp for lp in f.loops]
        g_uc = 0.5 * (min(gus) + max(gus))
        g_vc = 0.5 * (min(gvs) + max(gvs))
        w = TEXEL_WEIGHTS.get(reg, 1.0)
        for f in comp:
            for lp in f.loops:
                g = lp[guv].uv
                lp[uvl].uv = (
                    0.5 + (g.x - g_uc) * L_u * k_uv * w,
                    0.5 + (g.y - g_vc) * L_v * k_uv * w,
                )


def pack_cap_atlas(parts: dict[str, bpy.types.Object]) -> dict[str, dict]:
    """Deterministic weighted shared atlas on `UVMap` for all 6 parts; returns per-region texel report."""
    objs = [parts[k] for k in PART_ORDER]
    core.ensure_object_mode()

    # A) Split edges on every material / texel-region border AND 6 angular sectors (60 deg) on outer ring
    #    parts (`BandBraid`, `ChinStrap`, `Visor`, `Crown` outer wall/rim) so no long strip caps pack_islands!
    for name in PART_ORDER:
        me = parts[name].data
        if BAKE_UV not in me.uv_layers:
            me.uv_layers.new(name=BAKE_UV)
        me.uv_layers.active = me.uv_layers[BAKE_UV]
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        guv = bm.loops.layers.uv.get(GRAPHIC_UV)
        keys = {f.index: (f.material_index, classify_face(name, f, guv)) for f in bm.faces}

        def _sector(f: bmesh.types.BMFace) -> int:
            c, _ = _unpitch_point_normal(f.calc_center_median(), f.normal)
            ang = math.atan2(c.x, c.y - builder.Y_CENTER)  # -pi..pi
            return int(math.floor((ang + math.pi) / (math.pi / 6.0))) % 12

        sectors = {f.index: _sector(f) for f in bm.faces}
        border = set()
        for e in bm.edges:
            if len(e.link_faces) >= 2 and len({keys[lf.index] for lf in e.link_faces}) > 1:
                border.add(e)
            elif name in ("BandBraid", "ChinStrap", "Visor", "Crown") and len(e.link_faces) == 2:
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if sectors[f0.index] != sectors[f1.index]:
                    if name != "Crown" or _oval_metrics(0.5 * (f0.calc_center_median() + f1.calc_center_median()))[0] > 0.85:
                        border.add(e)
        if border:
            bmesh.ops.split_edges(bm, edges=list(border))
        bm.to_mesh(me)
        bm.free()
        me.update()

    # B) One multi-object smart_project -> uniform 3D-proportional island scale across all parts
    ts = bpy.context.scene.tool_settings
    prev_sync = ts.use_uv_select_sync
    ts.use_uv_select_sync = True
    _select_only(objs)
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(56.0), island_margin=0.002, scale_to_bounds=False)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")

    # C) UV-units-per-meter of the smart projection (flat crown/visor faces) -> true 3D metric scale
    uv_sum, a3_sum = 0.0, 0.0
    for name in ("Crown", "Visor"):
        bm = bmesh.new()
        bm.from_mesh(parts[name].data)
        uvl = bm.loops.layers.uv[BAKE_UV]
        guv = bm.loops.layers.uv.get(GRAPHIC_UV)
        for f in bm.faces:
            key = classify_face(name, f, guv)
            if key in ("hidden", "undervisor"):
                continue
            uv_sum += _uv_area(f, uvl)
            a3_sum += f.calc_area()
        bm.free()
    k_uv = math.sqrt(uv_sum / max(a3_sum, 1e-12))

    # D) Replace emblem, liner, and curved band/strap sectors with 1:1 isotropic UVs, then weight all islands
    for name in PART_ORDER:
        me = parts[name].data
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        uvl = bm.loops.layers.uv[BAKE_UV]
        guv = bm.loops.layers.uv.get(GRAPHIC_UV)
        if name in ("BandBraid", "ChinStrap"):
            _unwrap_isotropic_strips(bm, name, uvl, guv, k_uv)
        for f in bm.faces:
            key = classify_face(name, f, guv)
            if name in ("BandBraid", "ChinStrap") and key in ("gold", "mohair", "strap"):
                continue  # already isotropically unwrapped & weighted per-island
            w = TEXEL_WEIGHTS.get(key, 1.0)
            if key in ("emblem_disk", "emblem_button") and guv is not None:
                diam = DISK_GRAPHIC_DIAM_M if key == "emblem_disk" else BUTTON_GRAPHIC_DIAM_M
                off_u = 0.0
                if key == "emblem_button":
                    off_u = 3.0 if f.calc_center_median().x > 0.0 else 2.0  # keep L/R buttons as distinct islands
                for lp in f.loops:
                    g = lp[guv].uv
                    lp[uvl].uv = (0.5 + off_u + (g.x - 0.5) * diam * k_uv, 0.5 + (g.y - 0.5) * diam * k_uv)
            elif key == "liner" and guv is not None:
                # Single seamless concentric polar island (sweatband + quilted satin + gold crest)
                liner_diam_m = 2.0 * max(builder.BAND_RX, builder.BAND_RY)
                for lp in f.loops:
                    g = lp[guv].uv
                    lp[uvl].uv = (0.5 + (g.x - 0.5) * liner_diam_m * k_uv, 0.5 + (g.y - 0.5) * liner_diam_m * k_uv)
            for lp in f.loops:
                uv = lp[uvl].uv
                lp[uvl].uv = (0.5 + (uv.x - 0.5) * w, 0.5 + (uv.y - 0.5) * w)
        bm.to_mesh(me)
        bm.free()
        me.update()

    # E) Pack every island into [0, 1]^2 preserving the weighted relative scales
    _select_only(objs)
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        try:
            bpy.ops.uv.select_all(action="SELECT")
        except RuntimeError:
            pass
        try:
            bpy.ops.uv.pack_islands(
                rotate=True, scale=True, margin_method="FRACTION", margin=ATLAS_MARGIN, shape_method="CONCAVE"
            )
        except TypeError:
            bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=ATLAS_MARGIN)
        bpy.ops.uv.seams_from_islands()
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        ts.use_uv_select_sync = prev_sync
        for o in objs:
            o.select_set(False)

    # F) Re-weld 3D verts (watertight) + clamp-before-nudge UVs
    bake.reweld_and_clamp_uvs(objs)
    for o in objs:
        me = o.data
        me.uv_layers.active = me.uv_layers[BAKE_UV]
        try:
            me.uv_layers[BAKE_UV].active_render = True
        except AttributeError:
            pass

    # G) Texel density report (px / mm at 2048)
    report: dict[str, dict] = {}
    for name in PART_ORDER:
        bm = bmesh.new()
        bm.from_mesh(parts[name].data)
        uvl = bm.loops.layers.uv[BAKE_UV]
        guv = bm.loops.layers.uv.get(GRAPHIC_UV)
        for f in bm.faces:
            key = classify_face(name, f, guv)
            r = report.setdefault(key, {"uv_area": 0.0, "area_m2": 0.0})
            r["uv_area"] += _uv_area(f, uvl)
            r["area_m2"] += f.calc_area()
        bm.free()
    total_uv = sum(r["uv_area"] for r in report.values())
    for key, r in report.items():
        r["px_per_mm"] = round(math.sqrt(r["uv_area"] / max(r["area_m2"], 1e-12)) * BAKE_RES / 1000.0, 2)
        r["atlas_pct"] = round(100.0 * r["uv_area"], 2)
        r["uv_area"] = round(r["uv_area"], 5)
        r["area_m2"] = round(r["area_m2"], 6)
    core.log(f"[atlas] coverage={100.0 * total_uv:.1f}% texel report: " + json.dumps(report))
    return report


# ---------------------------------------------------------------------------
# 2. Power-safe GPU-only Cycles 2048x2048 6-map PBR bake
# ---------------------------------------------------------------------------
def _make_bake_img(name: str, colorspace: str, fill=(0.0, 0.0, 0.0, 1.0)) -> bpy.types.Image:
    old = bpy.data.images.get(name)
    if old is not None:
        bpy.data.images.remove(old)
    img = bpy.data.images.new(name, width=BAKE_RES, height=BAKE_RES, alpha=False, float_buffer=True)
    img.colorspace_settings.name = colorspace
    img.generated_color = fill
    return img


def _read_float_img(img: bpy.types.Image) -> np.ndarray:
    w, h = img.size
    buf = np.zeros(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    return buf.reshape((h, w, 4))


def _attach_targets(ob: bpy.types.Object, img: bpy.types.Image) -> list[tuple]:
    created = []
    for sl in ob.material_slots:
        if sl.material is None or sl.material.node_tree is None:
            continue
        nt = sl.material.node_tree
        if any(nt2 is nt for nt2, _ in created):
            continue
        tn = nt.nodes.new("ShaderNodeTexImage")
        tn.name = "VF_BakeTarget"
        tn.image = img
        for n in nt.nodes:
            n.select = False
        tn.select = True
        nt.nodes.active = tn
        created.append((nt, tn))
    return created


def _remove_targets(created: list[tuple]) -> None:
    for nt, tn in created:
        nt.nodes.remove(tn)


def _route_to_emission(materials: list[bpy.types.Material], sock_name: str) -> list[tuple]:
    undo = []
    for mat in materials:
        nt = mat.node_tree
        out = mats.output_node(mat)
        b = mats.bsdf(mat)
        if out is None or b is None:
            continue
        prev = out.inputs["Surface"].links[0].from_socket if out.inputs["Surface"].is_linked else None
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Strength"].default_value = 1.0
        s_in = mats.sock(b, sock_name)
        if s_in is not None and s_in.is_linked:
            nt.links.new(s_in.links[0].from_socket, em.inputs["Color"])
        elif s_in is not None:
            dv = s_in.default_value
            em.inputs["Color"].default_value = tuple(dv) if hasattr(dv, "__len__") else (dv, dv, dv, 1.0)
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        undo.append((nt, em, out, prev))
    return undo


def _restore_emission(undo: list[tuple]) -> None:
    for nt, em, out, prev in reversed(undo):
        if prev is not None:
            nt.links.new(prev, out.inputs["Surface"])
        nt.nodes.remove(em)


def _bake_pass(proxy, used_mats, pass_type: str, samples: int, colorspace="Non-Color", fill=(0, 0, 0, 1),
               emit_socket: str | None = None) -> np.ndarray:
    sc = bpy.context.scene
    img = _make_bake_img(f"__cap_bake_{pass_type}_{emit_socket or ''}", colorspace, fill)
    undo = _route_to_emission(used_mats, emit_socket) if emit_socket else []
    tn = _attach_targets(proxy, img)
    try:
        sc.cycles.samples = int(samples)
        _select_only([proxy])
        bpy.ops.object.bake(type=pass_type, uv_layer=BAKE_UV)
        arr = _read_float_img(img).copy()
    finally:
        _remove_targets(tn)
        if undo:
            _restore_emission(undo)
        bpy.data.images.remove(img)
        bake.cooldown()
    return arr


def bake_cap_pbr(parts: dict[str, bpy.types.Object]) -> tuple[bpy.types.Material, dict[str, str], str]:
    sc = bpy.context.scene
    backend = bake.enable_cycles_gpu(sc)
    sc.cycles.use_denoising = False
    core.log(f"[bake] Cycles backend={backend} (power-safe GPU-only, CPU hybrid OFF), res={BAKE_RES}x{BAKE_RES}")

    if sc.world is None:
        sc.world = bpy.data.worlds.new("CapBakeWorld")
    prev_ao_dist = sc.world.light_settings.distance
    sc.world.light_settings.distance = AO_DISTANCE_M

    # Joined proxy from EVALUATED meshes (modifiers + custom normals baked in) so margins never cross objects
    dg = bpy.context.evaluated_depsgraph_get()
    tmp_col = core.fresh_collection("__CAP_BakeProxy")
    dups = []
    for k in PART_ORDER:
        src = parts[k]
        me = bpy.data.meshes.new_from_object(src.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        cp = bpy.data.objects.new(f"__bake_{k}", me)
        cp.matrix_world = src.matrix_world.copy()
        tmp_col.objects.link(cp)
        dups.append(cp)
    core.ensure_object_mode()
    _select_only(dups)
    bpy.ops.object.join()
    proxy = bpy.context.view_layer.objects.active
    proxy.name = "__CapBakeProxy"
    proxy.data.uv_layers.active = proxy.data.uv_layers[BAKE_UV]

    prev_hide = [(o, o.hide_render) for o in sc.objects if o != proxy and o.type == "MESH"]
    for o, _ in prev_hide:
        o.hide_render = True

    used_mats = []
    for s in proxy.material_slots:
        if s.material is not None and s.material not in used_mats:
            used_mats.append(s.material)

    bk = sc.render.bake
    bk.use_selected_to_active = False
    bk.use_clear = True
    bk.margin = BAKE_MARGIN_PX
    try:
        bk.margin_type = "EXTEND"
    except (TypeError, AttributeError):
        pass
    bk.target = "IMAGE_TEXTURES"
    bk.normal_space = "TANGENT"
    bk.normal_r, bk.normal_g, bk.normal_b = "POS_X", "POS_Y", "POS_Z"  # OpenGL (+Y up)

    try:
        ao_arr = np.clip(_bake_pass(proxy, used_mats, "AO", 128)[..., 0], 0.0, 1.0)
        norm_arr = _bake_pass(proxy, used_mats, "NORMAL", 16, fill=(0.5, 0.5, 1.0, 1.0))
        rough_arr = _bake_pass(proxy, used_mats, "ROUGHNESS", 16)[..., 0]
        bc_lin = _bake_pass(proxy, used_mats, "EMIT", 16, emit_socket="Base Color")[..., :3]
        metal_arr = _bake_pass(proxy, used_mats, "EMIT", 8, emit_socket="Metallic")[..., 0]
    finally:
        for o, hs in prev_hide:
            o.hide_render = hs
        core.clear_collection(tmp_col)
        bpy.data.collections.remove(tmp_col)
        sc.world.light_settings.distance = prev_ao_dist

    res = BAKE_RES
    ao_fac = (0.80 + 0.20 * ao_arr)[..., None]  # gentle cavity AO; keeps hollow interior crisp, not crushed
    color_rgba = np.ones((res, res, 4), dtype=np.float32)
    color_rgba[..., :3] = bake.lin_arr_to_srgb(np.clip(bc_lin * ao_fac, 0.0, 1.0))
    norm_rgba = np.ones((res, res, 4), dtype=np.float32)
    norm_rgba[..., :3] = np.clip(norm_arr[..., :3], 0.0, 1.0)
    rough_c = np.clip(rough_arr, 0.025, 1.0)
    metal_c = np.clip(metal_arr, 0.0, 1.0)
    rough_rgba = np.ones((res, res, 4), dtype=np.float32)
    rough_rgba[..., :3] = rough_c[..., None]
    metal_rgba = np.ones((res, res, 4), dtype=np.float32)
    metal_rgba[..., :3] = metal_c[..., None]
    ao_rgba = np.ones((res, res, 4), dtype=np.float32)
    ao_rgba[..., :3] = ao_arr[..., None]
    orm_rgba = np.ones((res, res, 4), dtype=np.float32)
    orm_rgba[..., 0] = ao_arr
    orm_rgba[..., 1] = rough_c
    orm_rgba[..., 2] = metal_c

    prefix = f"T_{ASSET}_{VARIANT_ID}_{TEX_SET}"
    paths = {k: os.path.join(TEX_DIR, f"{prefix}_{k}.png") for k in ("Color", "Normal", "Roughness", "Metalness", "AO", "ORM")}
    bake.save_png_8bit(color_rgba, paths["Color"], "sRGB")
    bake.save_png_8bit(norm_rgba, paths["Normal"], "Non-Color")
    bake.save_png_8bit(rough_rgba, paths["Roughness"], "Non-Color")
    bake.save_png_8bit(metal_rgba, paths["Metalness"], "Non-Color")
    bake.save_png_8bit(ao_rgba, paths["AO"], "Non-Color")
    bake.save_png_8bit(orm_rgba, paths["ORM"], "Non-Color")

    baked_mat = bake.make_baked_pbr_material(f"M_{ASSET}_{VARIANT_ID}_Baked", paths)
    baked_mat["sc_role"] = "baked_pbr"
    bsdf_b = mats.bsdf(baked_mat)
    if bsdf_b is not None:
        mats.set_in(bsdf_b, ("Specular IOR Level", "Specular"), 0.30)
    for k in PART_ORDER:
        me = parts[k].data
        g = me.uv_layers.get(GRAPHIC_UV)
        if g is not None:
            me.uv_layers.remove(g)
        while len(me.uv_layers) > 1:
            me.uv_layers.remove(me.uv_layers[-1])
        me.uv_layers[0].name = BAKE_UV
        me.uv_layers.active_index = 0
        me.materials.clear()
        me.materials.append(baked_mat)
        for poly in me.polygons:
            poly.material_index = 0
        me.update()
    return baked_mat, paths, backend


# ---------------------------------------------------------------------------
# 3. Showcase renders (hero, front macro, hollow underside, photo match)
# ---------------------------------------------------------------------------
def _look_at(ob: bpy.types.Object, loc: Vector, tgt: Vector, lens: float | None = None) -> None:
    ob.location = loc
    ob.rotation_euler = (tgt - loc).to_track_quat("-Z", "Y").to_euler()
    if lens is not None and ob.type == "CAMERA":
        ob.data.lens = lens
        ob.data.clip_start = 0.005
        ob.data.clip_end = 50.0


def _face_group_center(ob: bpy.types.Object, mat_index: int) -> Vector:
    pts = [ob.matrix_world @ ob.data.vertices[vi].co for p in ob.data.polygons if p.material_index == mat_index
           for vi in p.vertices]
    if not pts:
        lo, hi = core.world_bbox([ob])
        return (lo + hi) * 0.5
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return (lo + hi) * 0.5


def _find_ref_camera() -> bpy.types.Object | None:
    for o in bpy.data.objects:
        if o.type == "CAMERA" and ("vf_ref_lens_mm" in o or "ref" in o.name.lower()):
            return o
    return None


def _compose_photo_comparison(ref_path: str, render_path: str, out_path: str) -> str | None:
    if not (os.path.isfile(ref_path) and os.path.isfile(render_path)):
        return None
    try:
        from PIL import Image, ImageDraw

        with Image.open(ref_path) as a:
            a_w, a_h = a.size
            r_im = a.convert("RGB")
        with Image.open(render_path) as b:
            b_rgba = b.convert("RGBA")

        # Composite RGBA render onto pure #FFFFFF at EXACT pixel bbox of ref_hero_3q.jpg (37, 125, 634, 456 in 700x700)
        from PIL import ImageFilter

        tgt_w, tgt_h = 800, 800
        r_im = r_im.resize((tgt_w, tgt_h), Image.Resampling.LANCZOS)
        alpha = b_rgba.split()[3]
        tight_mask = alpha.point(lambda p: 255 if p > 128 else 0)
        bbox = tight_mask.getbbox() or alpha.getbbox()
        m_im = Image.new("RGB", (tgt_w, tgt_h), (255, 255, 255))
        if bbox is not None:
            # Exact ref_hero_3q.jpg subject bbox (x0=37, y0=125, w=634, h=456 in 700x700) -> scaled to tgt_w x tgt_h
            rx0 = int(round((37.0 / 700.0) * tgt_w))
            ry0 = int(round((125.0 / 700.0) * tgt_h))
            box_w = max(1, int(round((634.0 / 700.0) * tgt_w)))
            box_h = max(1, int(round((456.0 / 700.0) * tgt_h)))

            crop_rgba = b_rgba.crop(bbox)
            scale = min(box_w / max(1, crop_rgba.width), box_h / max(1, crop_rgba.height))
            nw = max(1, int(round(crop_rgba.width * scale)))
            nh = max(1, int(round(crop_rgba.height * scale)))
            crop_rgba = crop_rgba.resize((nw, nh), Image.Resampling.LANCZOS)

            px = rx0 + (box_w - nw) // 2
            py = ry0 + (box_h - nh) // 2

            # Subtle soft drop shadow matching ref_hero_3q.jpg
            sh_mask = Image.new("L", (tgt_w, tgt_h), 0)
            sh_mask.paste(crop_rgba.split()[3], (px + 10, py + 12))
            sh_blur = sh_mask.filter(ImageFilter.GaussianBlur(radius=14))
            sh_layer = Image.new("RGBA", (tgt_w, tgt_h), (0, 0, 0, 0))
            sh_alpha = sh_blur.point(lambda p: int(p * 0.24))
            sh_layer.paste((40, 44, 52, 255), (0, 0), sh_alpha)

            fg_layer = Image.new("RGBA", (tgt_w, tgt_h), (0, 0, 0, 0))
            fg_layer.paste(crop_rgba, (px, py))
            comp = Image.alpha_composite(Image.new("RGBA", (tgt_w, tgt_h), (255, 255, 255, 255)), sh_layer)
            comp = Image.alpha_composite(comp, fg_layer)
            m_im = comp.convert("RGB")
        else:
            m_im = Image.alpha_composite(Image.new("RGBA", b_rgba.size, (255, 255, 255, 255)), b_rgba).convert("RGB").resize((tgt_w, tgt_h), Image.Resampling.LANCZOS)

        pad, hdr = 16, 44
        canvas = Image.new("RGB", (pad * 3 + r_im.width + m_im.width, hdr + r_im.height + pad), (20, 24, 32))
        dr = ImageDraw.Draw(canvas)
        dr.text((pad, 14), "REFERENCE PHOTO (ref_hero_3q.jpg)", fill=(235, 240, 248))
        dr.text((pad * 2 + r_im.width, 14), "BAKED 2K PBR LOD0 (Enlisted ASU, 1:1 aligned)", fill=(96, 230, 150))
        canvas.paste(r_im, (pad, hdr))
        canvas.paste(m_im, (pad * 2 + r_im.width, hdr))
        tmp = out_path + ".tmp.png"
        canvas.save(tmp, format="PNG")
        os.replace(tmp, out_path)
        return out_path
    except ImportError:
        pass

    # Pure numpy/bpy fallback (no PIL inside Blender's Python)
    def _load(p: str, h: int) -> np.ndarray:
        im = bpy.data.images.load(p, check_existing=False)
        try:
            w0, h0 = im.size
            w = max(1, int(round(w0 * h / h0)))
            im.scale(w, h)
            px = np.empty(w * h * 4, dtype=np.float32)
            im.pixels.foreach_get(px)
            return px.reshape((h, w, 4))
        finally:
            bpy.data.images.remove(im)

    h = 800
    a = _load(ref_path, h)
    b = _load(render_path, h)
    b[..., :3] = b[..., :3] * b[..., 3:4] + (1.0 - b[..., 3:4])
    b[..., 3] = 1.0
    pad = 16
    canvas = np.empty((h + 2 * pad, a.shape[1] + b.shape[1] + 3 * pad, 4), dtype=np.float32)
    canvas[..., 0], canvas[..., 1], canvas[..., 2], canvas[..., 3] = 0.08, 0.094, 0.125, 1.0
    canvas[pad:pad + h, pad:pad + a.shape[1]] = a
    canvas[pad:pad + h, 2 * pad + a.shape[1]:2 * pad + a.shape[1] + b.shape[1]] = b
    canvas[..., 3] = 1.0
    img = bake.save_png_8bit(canvas, out_path, "sRGB")
    if img is not None:
        bpy.data.images.remove(img)
    return out_path


def _add_neg_fill_card(st: bpy.types.Collection, name: str, c: Vector, d: tuple[float, float, float], dist: float,
                       size: tuple[float, float]) -> bpy.types.Object:
    """Add an off-camera matte black glossy-only negative-fill card for high-contrast visor & brass reflections."""
    mat = bpy.data.materials.get("CAP_NegFill")
    if mat is None:
        mat = bpy.data.materials.new("CAP_NegFill")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfDiffuse")
        bsdf.inputs["Color"].default_value = (0.008, 0.008, 0.010, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.98
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    me = bpy.data.meshes.new(name)
    hx, hy = 0.5 * size[0], 0.5 * size[1]
    bm = bmesh.new()
    vs = [bm.verts.new((-hx, -hy, 0.0)), bm.verts.new((hx, -hy, 0.0)),
          bm.verts.new((hx, hy, 0.0)), bm.verts.new((-hx, hy, 0.0))]
    bm.faces.new(vs)
    bm.to_mesh(me)
    bm.free()

    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(mat)
    st.objects.link(ob)
    dv = Vector(d).normalized()
    ob.location = c + dv * dist
    ob.rotation_euler = (-dv).to_track_quat("-Z", "Y").to_euler()
    ob.visible_camera = False
    ob.visible_shadow = False
    ob.visible_diffuse = False
    ob.visible_glossy = True
    return ob


def _upgrade_high_contrast_studio(st: bpy.types.Collection, meshes: list[bpy.types.Object]) -> None:
    """Replace flat default studio lights with crisp softboxes + dark negative-fill cards (#44 item 5)."""
    lo, hi = core.world_bbox(meshes)
    c = (lo + hi) * 0.5

    # Remove default render.setup_studio area lights and replace with calibrated high-contrast softbox rig
    for o in list(st.objects):
        if o.type == "LIGHT":
            ldata = o.data
            st.objects.unlink(o)
            bpy.data.objects.remove(o)
            if ldata.users == 0:
                bpy.data.lights.remove(ldata)

    # Clean bright white studio world + large floor so no dark horizon strip ever cuts into frame
    sc = bpy.context.scene
    for o in st.objects:
        if o.type == "MESH" and "Floor" in o.name:
            o.scale = (6.0, 6.0, 1.0)
    if sc.world and sc.world.node_tree:
        for n in sc.world.node_tree.nodes:
            if n.type == "BACKGROUND":
                n.inputs["Strength"].default_value = 0.72
            elif n.type == "VALTORGB":
                n.color_ramp.elements[0].color = (0.92, 0.93, 0.95, 1.0)
                n.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)

    def _rect_light(lname: str, d: tuple[float, float, float], dist: float, sx: float, sy: float, energy: float,
                    col=(1.0, 1.0, 1.0)):
        ld = bpy.data.lights.new(lname, type="AREA")
        ld.shape = "RECTANGLE"
        ld.size = sx
        ld.size_y = sy
        ld.energy = energy
        ld.color = col
        ob = bpy.data.objects.new(lname, ld)
        st.objects.link(ob)
        dv = Vector(d).normalized()
        ob.location = c + dv * dist
        ob.rotation_euler = (-dv).to_track_quat("-Z", "Y").to_euler()
        return ob

    _rect_light("CAP_KeySoftbox", (-0.42, 0.72, 0.55), 0.70, 0.42, 0.28, 7.2, (1.0, 0.99, 0.97))
    _rect_light("CAP_RimKicker", (0.55, -0.65, 0.52), 0.75, 0.52, 0.35, 5.0, (0.97, 0.99, 1.0))
    _rect_light("CAP_SideFill", (0.85, 0.42, 0.25), 0.80, 0.75, 0.50, 1.4, (0.94, 0.97, 1.0))

    _add_neg_fill_card(st, "CAP_NegRight", c, (0.76, 0.64, 0.24), 0.54, (0.48, 0.36))
    _add_neg_fill_card(st, "CAP_NegTop", c, (0.16, 0.56, 0.82), 0.58, (0.64, 0.46))
    _add_neg_fill_card(st, "CAP_NegLeft", c, (-0.84, 0.34, 0.20), 0.54, (0.46, 0.36))


def render_suite(parts: dict[str, bpy.types.Object]) -> dict[str, str]:
    os.makedirs(RENDERS_DIR, exist_ok=True)
    sc = bpy.context.scene
    meshes = [parts[k] for k in PART_ORDER]
    bake.enable_cycles_gpu(sc, use_denoising=True)
    sc.cycles.samples = 160
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    try:
        sc.view_settings.view_transform = "AgX"
    except TypeError:
        pass

    shots: dict[str, str] = {}
    prev_cam = sc.camera
    st = render.setup_studio(meshes, backdrop="product")
    _upgrade_high_contrast_studio(st, meshes)
    cd = bpy.data.cameras.new("CAP_ShowcaseCam")
    cam = bpy.data.objects.new("CAP_ShowcaseCam", cd)
    st.objects.link(cam)
    sc.camera = cam
    try:
        # A) Hero 3/4 matching the exact verified reference camera (az=24, el=17, roll=-5.5, lens=55)
        sc.render.resolution_x, sc.render.resolution_y = 1600, 1200
        render.frame_camera(cam, meshes, HERO_DIR, lens=55.0, margin=0.80, aspect=1600 / 1200)
        q_roll = Quaternion((0.0, 0.0, 1.0), math.radians(HERO_ROLL_DEG))
        cam.rotation_euler = (cam.rotation_euler.to_quaternion() @ q_roll).to_euler()
        p = os.path.join(RENDERS_DIR, f"variant_{VARIANT_ID}.png")
        bake.render_still_safe(sc, p)
        shots["variant"] = p
        shutil.copy2(p, os.path.join(RENDERS_DIR, "blender-render-check.png"))
        shots["render_check"] = os.path.join(RENDERS_DIR, "blender-render-check.png")

        # B) Front macro: full Coat of Arms medallion, gold braid, mohair weave, chin strap & visor stitching
        disk_c = _face_group_center(parts["HardwareBrass"], 0)
        sc.render.resolution_x, sc.render.resolution_y = 1600, 1100
        tgt = Vector((disk_c.x, disk_c.y + 0.012, disk_c.z - 0.018))
        d = Vector((0.36, 1.0, 0.22)).normalized()
        _look_at(cam, tgt + d * 0.34, tgt, 58.0)
        p = os.path.join(RENDERS_DIR, "baked_closeup.png")
        bake.render_still_safe(sc, p)
        shots["baked_closeup"] = p

        # C) Hollow underside: stitched leather sweatband + deep midnight-navy diamond-quilted satin crest
        floor_obs = [o for o in st.objects if o.type == "MESH"]
        for fo in floor_obs:
            fo.hide_render = True
        ld = bpy.data.lights.new("CAP_UnderFill", type="AREA")
        ld.energy = 1.05
        ld.size = 0.28
        lo_ob = bpy.data.objects.new("CAP_UnderFill", ld)
        st.objects.link(lo_ob)
        yc = builder.Y_CENTER
        _look_at(lo_ob, Vector((0.02, yc - 0.03, -0.22)), Vector((0.0, yc, 0.06)))
        sc.render.resolution_x, sc.render.resolution_y = 1400, 1400
        _look_at(cam, Vector((0.055, yc - 0.085, -0.27)), Vector((0.0, yc, 0.045)), 45.0)
        p = os.path.join(RENDERS_DIR, "baked_underside_closeup.png")
        bake.render_still_safe(sc, p)
        shots["baked_underside_closeup"] = p
        st.objects.unlink(lo_ob)
        bpy.data.objects.remove(lo_ob)
        bpy.data.lights.remove(ld)
        for fo in floor_obs:
            fo.hide_render = False

        # D) Visor dotted-stitch macro closeup (`baked_visor_closeup.png`)
        v_lo, v_hi = core.world_bbox([parts["Visor"]])
        v_tgt = Vector((0.5 * (v_lo.x + v_hi.x) + 0.015, v_hi.y - 0.025, v_lo.z + 0.012))
        sc.render.resolution_x, sc.render.resolution_y = 1600, 1000
        _look_at(cam, v_tgt + Vector((0.06, 0.12, 0.07)).normalized() * 0.19, v_tgt, 60.0)
        p_vis = os.path.join(RENDERS_DIR, "baked_visor_closeup.png")
        bake.render_still_safe(sc, p_vis)
        shots["baked_visor_closeup"] = p_vis

        # E) Reference perspective match (1:1 pure-white studio composite) + side-by-side comparison
        floor_obs = [o for o in st.objects if o.type == "MESH"]
        for fo in floor_obs:
            fo.hide_render = True
        prev_trans = sc.render.film_transparent
        prev_cmode = sc.render.image_settings.color_mode
        sc.render.film_transparent = True
        sc.render.image_settings.color_mode = "RGBA"
        sc.render.resolution_x, sc.render.resolution_y = 1080, 1080
        render.frame_camera(cam, meshes, HERO_DIR, lens=55.0, margin=0.68, aspect=1.0)
        cam.rotation_euler = (cam.rotation_euler.to_quaternion() @ q_roll).to_euler()
        cam.data.clip_end = 250.0
        p = os.path.join(RENDERS_DIR, "baked_ref_perspective.png")
        bake.render_still_safe(sc, p)
        shots["baked_ref_perspective"] = p
        sc.render.film_transparent = prev_trans
        sc.render.image_settings.color_mode = prev_cmode
        for fo in floor_obs:
            fo.hide_render = False
        comp = _compose_photo_comparison(REF_JPG, p, os.path.join(RENDERS_DIR, "baked_photo_comparison.png"))
        if comp:
            shots["baked_photo_comparison"] = comp
    finally:
        sc.camera = prev_cam if (prev_cam is not None and prev_cam.name in bpy.data.objects) else None
        core.clear_collection(st)
        bpy.data.collections.remove(st)
    return shots


# ---------------------------------------------------------------------------
# 4. Clean LOD0 Roblox bundle + master GLB / .blend + Design Model Output sync
# ---------------------------------------------------------------------------
def export_lod0(col: bpy.types.Collection, parts: dict[str, bpy.types.Object], baked_mat, tex_paths: dict[str, str],
                extra_manifest: dict) -> dict:
    meshes = [parts[k] for k in PART_ORDER]
    parts_spec = [
        dict(
            name=k,
            objects=[parts[k]],
            role="solid",
            collide=k in ("Crown", "BandBraid"),
            render_fidelity="Precise",
            texture_set=TEX_SET,
        )
        for k in PART_ORDER
    ]
    lo, hi = core.world_bbox(meshes)
    rel_tex = {k: f"textures/{os.path.basename(tex_paths[k])}" for k in ("Color", "Normal", "Roughness", "Metalness")}
    res = export.export_roblox(
        ASSET,
        EXPORT_DIR,
        parts=parts_spec,
        source_collection=col,
        primary=dict(name=ASSET, center=(lo + hi) * 0.5, size=hi - lo),
        attributes={
            "Asset": ASSET,
            "Item": "U.S. Army Dress Blue (ASU) Enlisted Service Cap",
            "Variant": VARIANT_ID,
            "LengthMeters": round(hi.y - lo.y, 4),
        },
        tags=["Uniform", "Headwear", "Army", "ASU", "Enlisted"],
        reference="Crown",
        prebaked_material=baked_mat,
        prebaked_textures=rel_tex,
        prebaked_texture_sets={TEX_SET: dict(tex_paths)},
        prebaked_materials_by_set={TEX_SET: baked_mat},
        extra_manifest=extra_manifest,
    )
    bad = [o.name for o in bpy.data.objects if o.name.endswith("_src")]
    if bad:
        raise RuntimeError(f"Export left `_src` suffixed objects behind: {bad}")
    missing = [k for k in PART_ORDER if bpy.data.objects.get(k) is not parts[k]]
    if missing:
        raise RuntimeError(f"Export did not restore source part names: {missing}")

    core.ensure_object_mode()
    _select_only(meshes)
    bpy.ops.export_scene.gltf(filepath=MASTER_GLB, use_selection=True, export_format="GLB", export_apply=True)
    for o in meshes:
        o.select_set(False)
    shutil.copy2(MASTER_GLB, os.path.join(EXPORT_DIR, f"{SLUG}.glb"))
    return res


def _purge_and_save_master() -> None:
    for c in list(bpy.data.collections):
        if c.name.startswith(("SC_Studio", "__CAP_", "EXPORT_")):
            core.clear_collection(c)
            bpy.data.collections.remove(c)
    try:
        bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    except TypeError:
        bpy.data.orphans_purge()
    try:
        bpy.ops.file.pack_all()
    except RuntimeError as exc:
        core.log(f"[save] pack_all skipped: {exc}")
    bpy.ops.wm.save_as_mainfile(filepath=MASTER_BLEND)


def sync_design_output(shots: dict[str, str]) -> list[str]:
    os.makedirs(core.DESIGN_OUTPUT_DIR, exist_ok=True)
    pairs = [
        (MASTER_BLEND, os.path.join(core.DESIGN_OUTPUT_DIR, f"{SLUG}.blend")),
        (MASTER_GLB, os.path.join(core.DESIGN_OUTPUT_DIR, f"{SLUG}.glb")),
        (shots["render_check"], os.path.join(core.DESIGN_OUTPUT_DIR, "blender-render-check.png")),
    ]
    out = []
    for src, dst in pairs:
        if os.path.isfile(src):
            shutil.copy2(src, dst)
            out.append(dst)
    return out


def verify_outputs(paths: list[str]) -> None:
    bad = [p for p in paths if (not os.path.isfile(p)) or os.path.getsize(p) == 0]
    if bad:
        raise RuntimeError(f"Missing or zero-byte outputs: {bad}")
    core.log(f"[verify] {len(paths)} output files present, 0 zero-byte files")


# ---------------------------------------------------------------------------
# Entrypoints
# ---------------------------------------------------------------------------
def main() -> int:
    gen_variants, gen_lods = read_opt_in_flags()
    core.log(f"[Stage5-6] generate_variants={gen_variants} generate_lods={gen_lods} (user default: both False)")
    if gen_variants:
        core.log("[Stage5-6] generate_variants requested, but this asset ships ONE Enlisted ASU finish; skipping palettes.")

    col, meshes = builder.build_all(clear_scene=True)
    parts = {o.name: o for o in meshes}
    missing = [k for k in PART_ORDER if k not in parts]
    if missing:
        raise RuntimeError(f"Builder did not produce expected parts: {missing} (got {sorted(parts)})")

    texel = pack_cap_atlas(parts)
    baked_mat, tex_paths, backend = bake_cap_pbr(parts)
    tris = {k: gameready.triangle_count(parts[k], False) for k in PART_ORDER}

    lod_summary = {"LOD0": {"tris": sum(tris.values()), "parts": len(PART_ORDER), "screen_size": 1.0}}
    if gen_lods:
        from vflib import lod

        lod_summary = lod.build_lod_chain(parts, LODS_DIR, SLUG, collection_prefix=ASSET)
    else:
        core.log("[Stage6] generate_lods=False -> LOD0 only (skipped LOD1-LOD3, lods/, lod_comparison_sheet.png)")

    shots = render_suite(parts)

    extra = {
        "asset": ASSET,
        "variant": VARIANT_ID,
        "variants_count": 1,
        "generate_variants": False,
        "generate_lods": bool(gen_lods),
        "bakeResolution": BAKE_RES,
        "lods": lod_summary,
    }
    exp = export_lod0(col, parts, baked_mat, tex_paths, extra)

    _purge_and_save_master()
    synced = sync_design_output(shots)

    outputs = list(tex_paths.values()) + list(shots.values()) + [MASTER_BLEND, MASTER_GLB, exp["fbx"], exp["manifest"],
                                                                exp["setup"], os.path.join(EXPORT_DIR, f"{SLUG}.glb")]
    outputs += synced
    verify_outputs(outputs)

    lo, hi = core.world_bbox([parts[k] for k in PART_ORDER])
    report = {
        "ok": True,
        "asset": SLUG,
        "cycles_backend": backend,
        "bake_res": BAKE_RES,
        "generate_variants": False,
        "generate_lods": bool(gen_lods),
        "variants_count": 1,
        "tris": tris,
        "total_tris": sum(tris.values()),
        "dims_m": [round(v, 4) for v in (hi - lo)],
        "texel_report": texel,
        "textures": {k: os.path.relpath(v, THIS_DIR).replace("\\", "/") for k, v in tex_paths.items()},
        "renders": {k: os.path.relpath(v, THIS_DIR).replace("\\", "/") for k, v in shots.items()},
        "export": {k: os.path.relpath(exp[k], THIS_DIR).replace("\\", "/") for k in ("fbx", "manifest", "setup")},
        "master_blend": os.path.basename(MASTER_BLEND),
        "master_glb": os.path.basename(MASTER_GLB),
        "design_output": synced,
    }
    with open(REPORT_JSON, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(report, fh, indent=2)
    core.log(f"DONE: 2K GPU PBR bake + LOD0 export -> {REPORT_JSON}")
    return 0


def rerender_from_master() -> int:
    bpy.ops.wm.open_mainfile(filepath=MASTER_BLEND)
    parts = {k: bpy.data.objects[k] for k in PART_ORDER}
    shots = render_suite(parts)
    bpy.ops.wm.save_as_mainfile(filepath=MASTER_BLEND)
    synced = sync_design_output(shots)
    verify_outputs(list(shots.values()) + synced)
    return 0


if __name__ == "__main__":
    if "--rerender" in sys.argv:
        raise SystemExit(rerender_from_master())
    raise SystemExit(main())
