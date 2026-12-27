r"""Blender 5.2+/5.3 Procedural PBR & Dual-UV Graphic Material Library for ZAP Flagship Store.

Engineering Guarantees:
  - Uses `vflib.bake.mix_rgba()` (RGBA sockets 0, 6, 7 -> 2) & `ShaderNodeTexVoronoi.distance` throughout!
  - Noise-free crystal-clear architectural thin-pane glass (`ZAP_Glass_Clear`, `ZAP_Glass_Studio`,
    `ZAP_Acrylic_Clear`) strictly on separate `*_Glass` meshes!
  - Emissive neon/bulb materials strictly reserved for separate `sc_role="neon"` / `vf_is_bulb=True` objects!
  - Zero `Emission Color` texture link on baked PBR materials (clean Roblox `SurfaceAppearance` import)!
  - Authentic Nero Marquina veined marble, diamond-quilted racing leather, woven carbon fiber, warm
    Venetian plaster, and 6 vibrant sneaker colorways!
"""
from __future__ import annotations

import os
import sys

import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
if ENGINE_BLENDER not in sys.path:
    sys.path.insert(0, ENGINE_BLENDER)

from vflib import bake, mats  # noqa: E402
from scene_constants import TEX_SRC_DIR  # noqa: E402


def _hex_lin(h: str) -> tuple[float, float, float, float]:
    return (*mats.linear(h), 1.0)


def _new_mat(name: str):
    return mats._new_node_material(name)


def _load_img(filename: str, colorspace: str = "sRGB") -> bpy.types.Image:
    path = os.path.join(TEX_SRC_DIR, filename)
    img = bpy.data.images.load(path, check_existing=True)
    img.colorspace_settings.name = colorspace
    return img


def _stucco_mat(
    name: str,
    col_a: str,
    col_b: str,
    *,
    rough: float = 0.80,
    bump_scale: float = 28.0,
    bump_str: float = 0.14,
    spec_ior: float = 0.18,
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    n_mac = nt.nodes.new("ShaderNodeTexNoise")
    n_mac.inputs["Scale"].default_value = 0.42
    n_mac.inputs["Detail"].default_value = 5.0
    n_mac.inputs["Roughness"].default_value = 0.62
    nt.links.new(tc.outputs["Object"], n_mac.inputs["Vector"])

    n_fine = nt.nodes.new("ShaderNodeTexNoise")
    n_fine.inputs["Scale"].default_value = bump_scale
    n_fine.inputs["Detail"].default_value = 8.0
    n_fine.inputs["Roughness"].default_value = 0.68
    nt.links.new(tc.outputs["Object"], n_fine.inputs["Vector"])

    col = bake.mix_rgba(nt, n_mac.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), spec_ior)

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value = max(0.22, rough - 0.08)
    mr.inputs["To Max"].default_value = min(0.95, rough + 0.08)
    nt.links.new(n_mac.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_str
    bump.inputs["Distance"].default_value = 0.004
    nt.links.new(n_fine.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _polished_concrete_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.24, coat: float = 0.45) -> bpy.types.Material:
    """Warm Miami Beach seamless polished sand-concrete retail floor (acs_02-acs_06)."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    n1 = nt.nodes.new("ShaderNodeTexNoise")
    n1.inputs["Scale"].default_value = 0.55
    n1.inputs["Detail"].default_value = 6.0
    n1.inputs["Roughness"].default_value = 0.65
    nt.links.new(tc.outputs["Object"], n1.inputs["Vector"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.distance = "EUCLIDEAN"
    vor.inputs["Scale"].default_value = 44.0
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    col1 = bake.mix_rgba(nt, n1.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    mr_agg = nt.nodes.new("ShaderNodeMapRange")
    mr_agg.clamp = True
    mr_agg.inputs["From Min"].default_value = 0.0
    mr_agg.inputs["From Max"].default_value = 0.14
    mr_agg.inputs["To Min"].default_value = 0.14
    mr_agg.inputs["To Max"].default_value = 0.0
    nt.links.new(vor.outputs["Distance"], mr_agg.inputs["Value"])

    col2 = bake.mix_rgba(nt, mr_agg.outputs["Result"], col1, _hex_lin("#AEA393"))
    nt.links.new(col2, bsdf.inputs["Base Color"])

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value = max(0.14, rough - 0.07)
    mr.inputs["To Max"].default_value = min(0.65, rough + 0.09)
    nt.links.new(n1.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.10)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.030
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(n1.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _metal_mat(
    name: str,
    col_a: str,
    col_b: str,
    *,
    metallic: float = 0.88,
    rough: float = 0.26,
    brush_scale: float = 36.0,
    bump_str: float = 0.04,
    coat: float = 0.0,
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0, 1.0, 5.5)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = brush_scale
    n.inputs["Detail"].default_value = 5.0
    n.inputs["Roughness"].default_value = 0.55
    nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])

    col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = metallic

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value = max(0.08, rough - 0.06)
    mr.inputs["To Max"].default_value = min(0.85, rough + 0.07)
    nt.links.new(n.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    if coat > 0.0:
        mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
        mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.08)

    if bump_str > 0.0:
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_str
        bump.inputs["Distance"].default_value = 0.002
        nt.links.new(n.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _wood_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.42, grain_scale: float = 9.0) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (grain_scale, grain_scale * 0.25, grain_scale * 0.25)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    wv = nt.nodes.new("ShaderNodeTexWave")
    wv.wave_type = "BANDS"
    wv.inputs["Scale"].default_value = 2.4
    wv.inputs["Distortion"].default_value = 4.5
    wv.inputs["Detail"].default_value = 4.0
    nt.links.new(mp.outputs["Vector"], wv.inputs["Vector"])

    col = bake.mix_rgba(nt, wv.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.22)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.06
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(wv.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _marble_mat(name: str, col_base: str, col_vein: str, *, rough: float = 0.12) -> bpy.types.Material:
    """Authentic luxury Italian Nero Marquina / Pietra Grey marble with razor-fine natural mineral veins (acs_01)."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    # Domain-warp Object coordinates with organic FBM noise -> organic fracture veins, ZERO zebra stripes!
    n_warp = nt.nodes.new("ShaderNodeTexNoise")
    n_warp.inputs["Scale"].default_value = 1.65
    n_warp.inputs["Detail"].default_value = 7.0
    n_warp.inputs["Roughness"].default_value = 0.62
    nt.links.new(tc.outputs["Object"], n_warp.inputs["Vector"])

    vm_add = nt.nodes.new("ShaderNodeVectorMath")
    vm_add.operation = "SCALE"
    vm_add.inputs["Scale"].default_value = 0.55
    nt.links.new(n_warp.outputs["Color"], vm_add.inputs[0])

    v_comb = nt.nodes.new("ShaderNodeVectorMath")
    v_comb.operation = "ADD"
    nt.links.new(tc.outputs["Object"], v_comb.inputs[0])
    nt.links.new(vm_add.outputs["Vector"], v_comb.inputs[1])

    vor_vein = nt.nodes.new("ShaderNodeTexVoronoi")
    vor_vein.feature = "DISTANCE_TO_EDGE"
    vor_vein.inputs["Scale"].default_value = 1.85
    nt.links.new(v_comb.outputs["Vector"], vor_vein.inputs["Vector"])

    # Razor-thin bright calcite vein along fracture ridges (`0.00 -> 0.055`)
    mr_v = nt.nodes.new("ShaderNodeMapRange")
    mr_v.clamp = True
    mr_v.inputs["From Min"].default_value = 0.000
    mr_v.inputs["From Max"].default_value = 0.052
    mr_v.inputs["To Min"].default_value = 0.90
    mr_v.inputs["To Max"].default_value = 0.00
    nt.links.new(vor_vein.outputs["Distance"], mr_v.inputs["Value"])

    # Subtle stone clouding variation across dark charcoal base
    base_col = bake.mix_rgba(nt, n_warp.outputs["Fac"], _hex_lin(col_base), _hex_lin("#363A40"))
    col = bake.mix_rgba(nt, mr_v.outputs["Result"], base_col, _hex_lin(col_vein))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.78)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.05)
    return mat


def _carbon_fiber_mat(name: str) -> bpy.types.Material:
    """Woven gloss carbon fiber for JetCar splitter, hood vent, intakes & diffuser (uses wall-aligned coords!)."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    vec_out = mats.make_wall_aligned_coords(nt)
    chk = nt.nodes.new("ShaderNodeTexChecker")
    chk.inputs["Scale"].default_value = 95.0
    chk.inputs["Color1"].default_value = _hex_lin("#14171C")
    chk.inputs["Color2"].default_value = _hex_lin("#2A2F38")
    nt.links.new(vec_out, chk.inputs["Vector"])
    nt.links.new(chk.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = 0.42
    bsdf.inputs["Roughness"].default_value = 0.24
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.85)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.06)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.001
    nt.links.new(chk.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _quilted_leather_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.38) -> bpy.types.Material:
    """Diamond-quilted cognac/tan luxury racing leather for JetCar bucket seats (acs_02)."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (0.0, 0.0, 0.7854)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "DISTANCE_TO_EDGE"
    vor.inputs["Scale"].default_value = 26.0
    vor.inputs["Randomness"].default_value = 0.0
    nt.links.new(mp.outputs["Vector"], vor.inputs["Vector"])

    mr_q = nt.nodes.new("ShaderNodeMapRange")
    mr_q.clamp = True
    mr_q.inputs["From Min"].default_value = 0.00
    mr_q.inputs["From Max"].default_value = 0.14
    mr_q.inputs["To Min"].default_value = 0.0
    mr_q.inputs["To Max"].default_value = 1.0
    nt.links.new(vor.outputs["Distance"], mr_q.inputs["Value"])

    col = bake.mix_rgba(nt, mr_q.outputs["Result"], _hex_lin(col_b), _hex_lin(col_a))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.32)
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.22)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.22
    bump.inputs["Distance"].default_value = 0.003
    nt.links.new(mr_q.outputs["Result"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _fabric_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.86, spec_ior: float = 0.07, scale: float = 55.0) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = 7.0
    nt.links.new(tc.outputs["Object"], n.inputs["Vector"])
    col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), spec_ior)
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.12
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(n.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _graphic_mat(
    name: str,
    filename: str,
    *,
    uv_layer: str = "GraphicUV",
    rough: float = 0.45,
    metallic: float = 0.0,
    spec_ior: float = 0.16,
    coat: float = 0.0,
    preserved_atlas: bool = False,
) -> bpy.types.Material:
    """Dual-UV graphic image material (zero Emission link for clean Roblox PBR baking)."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_layer
    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = _load_img(filename, "sRGB")
    tex.extension = "CLIP"
    nt.links.new(uv.outputs["UV"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), spec_ior)
    if coat > 0.0:
        mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
        mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.06)
    if preserved_atlas:
        mat["vf_preserved_label_mat"] = True
        mat["vf_src_tex"] = filename
    return mat


def _glass_mat(name: str, tint: str = "#C2DCE4", alpha: float = 0.14, rough: float = 0.02) -> bpy.types.Material:
    """Crystal-clear, noise-free architectural thin-pane glass (light blue-clear tint + crisp specular!)."""
    mat, bsdf = _new_mat(name)
    bsdf.inputs["Base Color"].default_value = _hex_lin(tint)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Alpha"].default_value = alpha
    if "IOR" in bsdf.inputs:
        bsdf.inputs["IOR"].default_value = 1.45
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.48)
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.28)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.02)
    return mat


def _neon_mat(name: str, hex_col: str, strength: float = 6.5) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    lin = _hex_lin(hex_col)
    bsdf.inputs["Base Color"].default_value = lin
    bsdf.inputs["Roughness"].default_value = 0.12
    mats.set_in(bsdf, ("Emission Color", "Emission"), lin)
    mats.set_in(bsdf, ("Emission Strength",), strength)
    mat["sc_role"] = "neon"
    return mat


def build_material_library(palette_override: dict | None = None) -> dict[str, bpy.types.Material]:
    p = dict(palette_override or {})
    m: dict[str, bpy.types.Material] = {}

    # 1. Exterior Miami Beach Architecture (matched to Street View 698 Collins Ave!)
    m["stucco_ext"] = _stucco_mat("ZAP_Stucco_Ext", p.get("ext_a", "#DFD6C7"), p.get("ext_b", "#D2C8B6"), rough=0.82, bump_str=0.14)
    m["stucco_trim"] = _stucco_mat("ZAP_Stucco_Trim", "#ECE6DC", "#E0D9CD", rough=0.74, bump_str=0.09)
    m["concrete_base"] = _stucco_mat("ZAP_Concrete_Base", "#B8B0A4", "#A49C90", rough=0.86, bump_scale=38.0, bump_str=0.18)
    m["roof_membrane"] = _stucco_mat("ZAP_Roof_Membrane", "#C2BCB2", "#B0AAA0", rough=0.88, bump_scale=22.0, bump_str=0.14)
    m["aluminum_frame"] = _metal_mat("ZAP_Aluminum_Frame", "#DCE0E4", "#C2C8CE", metallic=0.84, rough=0.28)
    m["dark_bronze_trim"] = _metal_mat("ZAP_Dark_Bronze", "#30343A", "#22262C", metallic=0.82, rough=0.34)
    m["brass_gold"] = _metal_mat("ZAP_Brushed_Brass", "#E4BA54", "#C69834", metallic=0.94, rough=0.20, coat=0.28)
    m["sign_white"] = _stucco_mat("ZAP_Sign_White", "#F6F6F4", "#EAEAE6", rough=0.28, bump_str=0.01, spec_ior=0.38)
    m["sign_orange"] = _stucco_mat("ZAP_Sign_Orange", "#F46622", "#DC5214", rough=0.32, bump_str=0.01, spec_ior=0.34)

    # 2. Interior Surfaces (matched directly to August Construction Solutions photos acs_01-acs_06!)
    m["stucco_int"] = _stucco_mat("ZAP_Plaster_Int", "#EFECE6", "#E5E0D8", rough=0.76, bump_str=0.07)
    m["venetian_gray"] = _stucco_mat("ZAP_Venetian_Gray", "#ACA9A2", "#94918A", rough=0.52, bump_scale=14.0, bump_str=0.11, spec_ior=0.26)
    m["floor_concrete"] = _polished_concrete_mat("ZAP_Floor_Concrete", "#DFD4C2", "#D2C5B0", rough=0.22, coat=0.48)
    m["floor_stockroom"] = _polished_concrete_mat("ZAP_Floor_Stockroom", "#9B9892", "#88857E", rough=0.56, coat=0.10)
    m["ceiling_steel"] = _metal_mat("ZAP_Ceiling_DarkSteel", "#283036", "#1C2227", metallic=0.68, rough=0.46, bump_str=0.05)
    m["hvac_galv"] = _metal_mat("ZAP_HVAC_Galvanized", "#C8CFD5", "#AAB2BA", metallic=0.88, rough=0.28, brush_scale=56.0, bump_str=0.05)
    m["white_steel"] = _metal_mat("ZAP_White_PowderSteel", "#F4F4F2", "#E8E8E5", metallic=0.12, rough=0.26, bump_str=0.02, coat=0.25)
    m["chrome_steel"] = _metal_mat("ZAP_Chrome_Steel", "#E8ECF0", "#CFD6DD", metallic=0.96, rough=0.10)
    m["black_steel"] = _metal_mat("ZAP_Black_Steel", "#202328", "#15171B", metallic=0.78, rough=0.32)
    m["carbon_fiber"] = _carbon_fiber_mat("ZAP_Carbon_Fiber")
    m["deco_teal"] = _stucco_mat("ZAP_Deco_Teal", "#64CFC5", "#4AB6AC", rough=0.42, bump_str=0.03, spec_ior=0.26)
    m["deco_pink"] = _stucco_mat("ZAP_Deco_Pink", "#EE8AB2", "#D86C96", rough=0.42, bump_str=0.03, spec_ior=0.26)
    m["concrete_bench"] = _stucco_mat("ZAP_Bench_Concrete", "#C2B9AA", "#AFA696", rough=0.70, bump_scale=44.0, bump_str=0.14)
    m["white_lacquer"] = _metal_mat("ZAP_White_Lacquer", "#F8F8F7", "#EFEFED", metallic=0.02, rough=0.14, bump_str=0.01, coat=0.72)
    m["oak_fluted"] = _wood_mat("ZAP_Oak_Fluted", "#D2AC7A", "#B58C5A", rough=0.42, grain_scale=12.0)
    m["walnut_dark"] = _wood_mat("ZAP_Walnut_Dark", "#4E3220", "#321E12", rough=0.36, grain_scale=10.0)
    m["marble_dark"] = _marble_mat("ZAP_Marble_Dark", "#20242A", "#D4CCC2", rough=0.12)
    m["leather_taupe"] = _metal_mat("ZAP_Leather_Taupe", "#908678", "#746B5E", metallic=0.24, rough=0.32, bump_str=0.06, coat=0.22)
    m["boucle_cream"] = _fabric_mat("ZAP_Boucle_Cream", "#DBD6CC", "#C6C0B4", rough=0.90, spec_ior=0.06, scale=95.0)
    m["fabric_gray"] = _fabric_mat("ZAP_Fabric_Gray", "#C8C6C0", "#B4B1AA", rough=0.86)
    m["rug_woven"] = _fabric_mat("ZAP_Rug_Woven", "#3E4046", "#585A60", rough=0.94, spec_ior=0.05, scale=75.0)
    m["fabric_tan"] = _quilted_leather_mat("ZAP_Seat_Tan", "#C27E48", "#94582C", rough=0.38)
    m["acoustic_foam"] = _fabric_mat("ZAP_Acoustic_Foam", "#262A30", "#1B1E23", rough=0.94, spec_ior=0.05)
    m["mannequin_matte"] = _stucco_mat("ZAP_Mannequin_Matte", "#EEE8DC", "#E4DCCE", rough=0.44, bump_str=0.015)

    # 3. 6 Vibrant Multi-Colorway Sneaker & Apparel Materials (dense authentic sneaker wall!)
    m["sneaker_white_teal"] = _fabric_mat("ZAP_Sneaker_Teal", "#F4F6F6", "#20C8B4", rough=0.40, spec_ior=0.24)
    m["sneaker_crimson"] = _fabric_mat("ZAP_Sneaker_Crimson", "#D82434", "#9E1622", rough=0.42, spec_ior=0.22)
    m["sneaker_volt_gold"] = _fabric_mat("ZAP_Sneaker_Gold", "#EAB82C", "#C89818", rough=0.40, spec_ior=0.24)
    m["sneaker_coral_pink"] = _fabric_mat("ZAP_Sneaker_Pink", "#F05298", "#CA3678", rough=0.40, spec_ior=0.24)
    m["sneaker_royal"] = _fabric_mat("ZAP_Sneaker_Royal", "#265CD8", "#183E9C", rough=0.42, spec_ior=0.22)
    m["sneaker_obsidian"] = _fabric_mat("ZAP_Sneaker_Obsidian", "#22262E", "#14171D", rough=0.38, spec_ior=0.26)
    m["sneaker_sole"] = _stucco_mat("ZAP_Sneaker_Sole", "#F6F6F4", "#E6E6E2", rough=0.60, bump_str=0.03)
    m["sneaker_gum_sole"] = _stucco_mat("ZAP_Sneaker_GumSole", "#BA8652", "#9E6E3E", rough=0.64, bump_str=0.04)

    m["apparel_teal"] = _fabric_mat("ZAP_Apparel_Teal", "#28C4B2", "#1CA294", rough=0.86)
    m["apparel_coral"] = _fabric_mat("ZAP_Apparel_Coral", "#EC5696", "#D2407C", rough=0.86)
    m["apparel_gold"] = _fabric_mat("ZAP_Apparel_Gold", "#E6B638", "#CC9C24", rough=0.86)
    m["apparel_white"] = _fabric_mat("ZAP_Apparel_White", "#F4F4F2", "#E6E6E2", rough=0.86)
    m["apparel_black"] = _fabric_mat("ZAP_Apparel_Black", "#1E2228", "#14161A", rough=0.88)
    m["apparel_red"] = _fabric_mat("ZAP_Apparel_Red", "#D0222E", "#AE1822", rough=0.86)
    m["apparel_navy"] = _fabric_mat("ZAP_Apparel_Navy", "#1C2E4A", "#132036", rough=0.88)

    # 4. Crisp 2K Dual-UV Graphics, Mural, Livery & Preserved Atlases
    m["mural_sunburst"] = _graphic_mat("ZAP_Mural_Sunburst", "mural_miami_sunburst.png", uv_layer="GraphicUV", rough=0.72, spec_ior=0.10, preserved_atlas=True)
    m["jetcar_livery"] = _graphic_mat("ZAP_JetCar_Livery", "jetcar_livery.png", uv_layer="UVMap", rough=0.09, metallic=0.60, spec_ior=0.68, coat=0.95, preserved_atlas=True)
    m["shoebox_atlas"] = _graphic_mat("ZAP_Shoebox_Atlas", "zap_shoebox_atlas.png", uv_layer="UVMap", rough=0.50, spec_ior=0.18, preserved_atlas=True)
    m["apparel_atlas"] = _graphic_mat("ZAP_Apparel_Atlas", "zap_apparel_atlas.png", uv_layer="UVMap", rough=0.84, spec_ior=0.07, preserved_atlas=True)

    m["screen_campaign"] = _graphic_mat("ZAP_Screen_Campaign", "screen_campaign_wide.png", rough=0.18, spec_ior=0.35, coat=0.45, preserved_atlas=True)
    m["screen_totem"] = _graphic_mat("ZAP_Screen_Totem", "screen_totem_vertical.png", rough=0.18, spec_ior=0.35, coat=0.45, preserved_atlas=True)
    m["screen_cashwrap"] = _graphic_mat("ZAP_Screen_Cashwrap", "screen_cashwrap_promo.png", rough=0.18, spec_ior=0.35, coat=0.45, preserved_atlas=True)
    m["screen_pos"] = _graphic_mat("ZAP_Screen_POS", "screen_pos.png", rough=0.22, spec_ior=0.30, preserved_atlas=True)
    m["screen_daw"] = _graphic_mat("ZAP_Screen_DAW", "screen_studio_daw.png", rough=0.20, spec_ior=0.32, preserved_atlas=True)
    m["sign_tees"] = _graphic_mat("ZAP_Sign_Tees", "sign_graphic_tees.png", rough=0.48, spec_ior=0.14, preserved_atlas=True)
    m["sign_bench"] = _graphic_mat("ZAP_Sign_Bench", "sign_bench_plaque.png", rough=0.42, metallic=0.24, spec_ior=0.22, preserved_atlas=True)
    m["sign_facade_sub"] = _graphic_mat("ZAP_Sign_FacadeSub", "sign_facade_sub.png", rough=0.38, spec_ior=0.20, preserved_atlas=True)
    m["art_portrait"] = _graphic_mat("ZAP_Art_Portrait", "art_office_portrait.png", rough=0.56, spec_ior=0.10, preserved_atlas=True)
    m["art_platinum"] = _graphic_mat("ZAP_Art_Platinum", "art_platinum_plaque.png", rough=0.22, metallic=0.32, spec_ior=0.34, coat=0.42, preserved_atlas=True)

    # 5. Pure Crystal-Clear Architectural Glass & Mirror Materials (ALWAYS on separate `*_Glass` objects!)
    m["glass_clear"] = _glass_mat("ZAP_Glass_Clear", "#C2DCE4", alpha=0.14, rough=0.02)
    m["glass_studio"] = _glass_mat("ZAP_Glass_Studio", "#B8D8DA", alpha=0.16, rough=0.02)
    m["acrylic_clear"] = _glass_mat("ZAP_Acrylic_Clear", "#DCF0F6", alpha=0.12, rough=0.015)
    m["mirror"] = _metal_mat("ZAP_Mirror_Silver", "#EFF2F4", "#E6EAEC", metallic=0.98, rough=0.025)

    # 6. Separate Emissive Neon & Light Bulb Materials (`sc_role="neon"` ONLY!)
    m["neon_warm"] = _neon_mat("ZAP_Neon_Warm", "#FFF1D6", strength=7.5)
    m["neon_cool"] = _neon_mat("ZAP_Neon_Cool", "#F2F8FF", strength=8.5)
    m["neon_headlight"] = _neon_mat("ZAP_Neon_Headlight", "#E8F6FF", strength=11.0)
    m["neon_teal"] = _neon_mat("ZAP_Neon_Teal", "#24F2D4", strength=6.5)
    m["neon_pink"] = _neon_mat("ZAP_Neon_Pink", "#FF46A6", strength=6.5)
    m["neon_onair"] = _neon_mat("ZAP_Neon_OnAir", "#FF2E3A", strength=7.5)

    return m
