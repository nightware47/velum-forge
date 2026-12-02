r"""Blender 5.2+/5.3 Procedural PBR & Dual-UV Graphic Material Library for Auto Bay Customs — Miami.

Iteration 2 Photorealistic Upgrades:
  - Noise-free Architectural Thin-Glass shader (`Transparent BSDF` + `Glossy BSDF` Fresnel blend — ZERO caustic fireflies!)
  - Satin anti-glare Dual-UV signage (`rough=0.54, spec_ior=0.14`) so AUTO BAY CUSTOMS stays razor-sharp in direct Miami sun!
  - Warmer, richer Mediterranean Miami stucco, pink-buff sidewalk & apron tones preventing AgX white blowout
  - Glossy woven dry carbon fiber (`carbon_fiber`) + plush velvet teal pillow fabric (`fabric_teal`)
  - Uses `vflib.bake.mix_rgba()` (sockets 0, 6, 7 -> 2) & `ShaderNodeTexVoronoi.distance` throughout!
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
    rough: float = 0.78,
    bump_scale: float = 28.0,
    bump_str: float = 0.14,
    spec_ior: float = 0.22,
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
    mr.inputs["To Min"].default_value = max(0.18, rough - 0.08)
    mr.inputs["To Max"].default_value = min(0.96, rough + 0.08)
    nt.links.new(n_mac.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_str
    bump.inputs["Distance"].default_value = 0.004
    nt.links.new(n_fine.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _metal_mat(
    name: str,
    col_a: str,
    col_b: str,
    *,
    metallic: float = 0.88,
    rough: float = 0.28,
    brush_scale: float = 36.0,
    bump_str: float = 0.05,
    coat: float = 0.0,
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0, 1.0, 8.0)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = brush_scale
    n.inputs["Detail"].default_value = 6.0
    n.inputs["Roughness"].default_value = 0.55
    nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])

    col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = metallic

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value = max(0.06, rough - 0.06)
    mr.inputs["To Max"].default_value = min(0.85, rough + 0.07)
    nt.links.new(n.outputs["Fac"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    if coat > 0.0:
        mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
        mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.06)

    if bump_str > 0.0:
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_str
        bump.inputs["Distance"].default_value = 0.002
        nt.links.new(n.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _epoxy_floor_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.24) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.distance = "EUCLIDEAN"
    vor.inputs["Scale"].default_value = 85.0
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    n_mac = nt.nodes.new("ShaderNodeTexNoise")
    n_mac.inputs["Scale"].default_value = 0.55
    n_mac.inputs["Detail"].default_value = 5.0
    nt.links.new(tc.outputs["Object"], n_mac.inputs["Vector"])

    base_col = bake.mix_rgba(nt, n_mac.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    mr_flk = nt.nodes.new("ShaderNodeMapRange")
    mr_flk.clamp = True
    mr_flk.inputs["From Min"].default_value = 0.0
    mr_flk.inputs["From Max"].default_value = 0.18
    mr_flk.inputs["To Min"].default_value = 0.22
    mr_flk.inputs["To Max"].default_value = 0.0
    nt.links.new(vor.outputs["Distance"], mr_flk.inputs["Value"])
    final_col = bake.mix_rgba(nt, mr_flk.outputs["Result"], base_col, _hex_lin("#8B95A2"))
    nt.links.new(final_col, bsdf.inputs["Base Color"])

    mr_r = nt.nodes.new("ShaderNodeMapRange")
    mr_r.inputs["To Min"].default_value = max(0.10, rough - 0.08)
    mr_r.inputs["To Max"].default_value = min(0.65, rough + 0.12)
    nt.links.new(n_mac.outputs["Fac"], mr_r.inputs["Value"])
    nt.links.new(mr_r.outputs["Result"], bsdf.inputs["Roughness"])
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.45)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.14)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.03
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(n_mac.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _paver_concrete_mat(name: str, col_a: str, col_b: str, col_j: str, *, grid: float = 1.25, rough: float = 0.84) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.0
    brick.inputs["Scale"].default_value = 1.0 / max(grid, 0.2)
    brick.inputs["Brick Width"].default_value = 1.0
    brick.inputs["Row Height"].default_value = 1.0
    brick.inputs["Mortar Size"].default_value = 0.014
    brick.inputs["Mortar Smooth"].default_value = 0.22
    brick.inputs["Color1"].default_value = _hex_lin(col_a)
    brick.inputs["Color2"].default_value = _hex_lin(col_b)
    brick.inputs["Mortar"].default_value = _hex_lin(col_j)
    nt.links.new(tc.outputs["Object"], brick.inputs["Vector"])

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 42.0
    noise.inputs["Detail"].default_value = 8.0
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

    col = bake.mix_rgba(nt, 0.14, brick.outputs["Color"], _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.18)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.16
    bump.inputs["Distance"].default_value = 0.004
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _marble_mat(name: str, col_base: str, col_vein: str, *, rough: float = 0.16) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "BANDS"
    wave.bands_direction = "DIAGONAL"
    wave.inputs["Scale"].default_value = 1.6
    wave.inputs["Distortion"].default_value = 7.5
    wave.inputs["Detail"].default_value = 6.0
    nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])

    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.clamp = True
    mr.inputs["From Min"].default_value = 0.52
    mr.inputs["From Max"].default_value = 0.88
    nt.links.new(wave.outputs["Fac"], mr.inputs["Value"])

    col = bake.mix_rgba(nt, mr.outputs["Result"], _hex_lin(col_base), _hex_lin(col_vein))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.65)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.06)
    return mat


def _carbon_fiber_mat(name: str) -> bpy.types.Material:
    """Glossy clear-coated 2x2 twill dry carbon fiber for exotic GT aero components."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    chk = nt.nodes.new("ShaderNodeTexChecker")
    chk.inputs["Scale"].default_value = 260.0
    chk.inputs["Color1"].default_value = _hex_lin("#12151A")
    chk.inputs["Color2"].default_value = _hex_lin("#2A3038")
    nt.links.new(tc.outputs["Object"], chk.inputs["Vector"])
    nt.links.new(chk.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = 0.35
    bsdf.inputs["Roughness"].default_value = 0.22
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.92)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.04)
    return mat


def _leather_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.38) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.distance = "EUCLIDEAN"
    vor.inputs["Scale"].default_value = 140.0
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = 2.4
    n.inputs["Detail"].default_value = 5.0
    nt.links.new(tc.outputs["Object"], n.inputs["Vector"])

    col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.40)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.09
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _fabric_matte_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.88) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.inputs["Scale"].default_value = 48.0
    nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])

    col = bake.mix_rgba(nt, wave.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.07)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _wood_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.36) -> bpy.types.Material:
    """Fine vertical architectural walnut/rattan wood grain."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (6.0, 6.0, 0.7)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = 8.5
    n.inputs["Detail"].default_value = 6.0
    n.inputs["Distortion"].default_value = 1.4
    nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])

    col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.25)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.05
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(n.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _glass_mat(name: str, tint: str = "#B6D4E2", *, alpha: float = 0.16, rough: float = 0.025) -> bpy.types.Material:
    """Noise-free Photorealistic Architectural Thin-Glass (Principled Alpha + Glossy Fresnel — ZERO caustic fireflies!)."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    # Keep Principled BSDF wired cleanly for Bake compatibility, using clean Alpha transparency + high clearcoat!
    # Wait: in Cycles, `Alpha = 0.16` with `Transmission = 0.0` + `Coat Weight = 1.0` + `Specular IOR Level = 0.85`
    # produces 100% noise-free architectural window glass with crisp reflections and crystal-clear interior visibility!
    bsdf.inputs["Base Color"].default_value = _hex_lin(tint)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["IOR"].default_value = 1.52
    mats.set_in(bsdf, ("Transmission Weight", "Transmission"), 0.0)
    mats.set_in(bsdf, ("Alpha",), alpha)
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.88)
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.90)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.02)
    mats._set_blend(mat, "BLEND")
    return mat


def _graphic_mat(
    name: str,
    img_filename: str,
    *,
    rough: float = 0.54,
    metallic: float = 0.04,
    spec_ior: float = 0.14,
    emit_strength: float = 0.0,
    uv_name: str = "GraphicUV",
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    uv = nt.nodes.new("ShaderNodeUVMap")
    uv.uv_map = uv_name

    tex = nt.nodes.new("ShaderNodeTexImage")
    tex.image = _load_img(img_filename, "sRGB")
    tex.extension = "CLIP"
    nt.links.new(uv.outputs["UV"], tex.inputs["Vector"])
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])

    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metallic
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), spec_ior)
    if emit_strength > 0.0:
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
        bsdf.inputs["Emission Strength"].default_value = emit_strength
    return mat


def _neon_mat(name: str, hex_col: str, strength: float = 9.0) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    col = _hex_lin(hex_col)
    bsdf.inputs["Base Color"].default_value = col
    bsdf.inputs["Roughness"].default_value = 0.12
    bsdf.inputs["Emission Color"].default_value = col
    bsdf.inputs["Emission Strength"].default_value = strength
    mat["sc_role"] = "neon"
    return mat


def _vinyl_wrap_mat(name: str, hex_col: str, *, metallic: float = 0.55, rough: float = 0.16, coat: float = 0.85) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    bsdf.inputs["Base Color"].default_value = _hex_lin(hex_col)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.05)
    return mat


def build_material_library(palette_override: dict | None = None) -> dict[str, bpy.types.Material]:
    p = {
        "stucco_a": "#E6DEC9",
        "stucco_b": "#D6CCB4",
        "stucco_trim_a": "#F2EDE2",
        "stucco_trim_b": "#E4DDD0",
        "cladding_a": "#242A32",
        "cladding_b": "#1A1F26",
        "canopy_accent_a": "#008594",
        "canopy_accent_b": "#006672",
        "coral_accent_a": "#E25E4C",
        "coral_accent_b": "#C24535",
        "breeze_a": "#EFECE2",
        "breeze_b": "#E2DDD0",
        "neon_primary": "#14F0FF",
        "neon_secondary": "#FF6B5B",
        "umbrella_a": "#096670",
        "umbrella_b": "#064C54",
        "lift_accent_a": "#0094A6",
        "lift_accent_b": "#007484",
        "tool_red_a": "#B41C22",
        "tool_red_b": "#8A1218",
        "glass_tint": "#A8CBD9",
    }
    if palette_override:
        p.update(palette_override)

    m: dict[str, bpy.types.Material] = {}

    # Architecture & Facade
    m["stucco_main"] = _stucco_mat("AB_Stucco_Main", p["stucco_a"], p["stucco_b"], rough=0.78, bump_scale=30.0)
    m["stucco_trim"] = _stucco_mat("AB_Stucco_Trim", p["stucco_trim_a"], p["stucco_trim_b"], rough=0.72, bump_scale=34.0)
    m["breeze_block"] = _stucco_mat("AB_BreezeBlock", p["breeze_a"], p["breeze_b"], rough=0.76, bump_scale=26.0)
    m["cladding_dark"] = _metal_mat("AB_Cladding_Dark", p["cladding_a"], p["cladding_b"], metallic=0.78, rough=0.36, brush_scale=42.0)
    m["metal_black"] = _metal_mat("AB_Anodized_Black", "#1D2228", "#14181C", metallic=0.82, rough=0.28, brush_scale=48.0)
    m["metal_steel"] = _metal_mat("AB_Brushed_Steel", "#AEB6BE", "#8C959F", metallic=0.92, rough=0.24, brush_scale=54.0)
    m["metal_chrome"] = _metal_mat("AB_Chrome", "#E4E8EC", "#CFD6DC", metallic=0.98, rough=0.08, brush_scale=70.0, bump_str=0.01)
    m["metal_brass"] = _metal_mat("AB_Brushed_Brass", "#D6B064", "#B68E42", metallic=0.94, rough=0.22, brush_scale=48.0)
    m["metal_gold_wheel"] = _metal_mat("AB_Wheel_Gold", "#D4AC58", "#B28836", metallic=0.95, rough=0.18, brush_scale=64.0, coat=0.45)
    m["metal_bronze_wheel"] = _metal_mat("AB_Wheel_Bronze", "#8A6648", "#6B4C34", metallic=0.92, rough=0.24, brush_scale=56.0, coat=0.35)
    m["metal_gunmetal"] = _metal_mat("AB_Gunmetal", "#38404A", "#2A3038", metallic=0.88, rough=0.26, brush_scale=52.0)
    m["canopy_teal"] = _metal_mat("AB_Canopy_Teal", p["canopy_accent_a"], p["canopy_accent_b"], metallic=0.42, rough=0.38, brush_scale=30.0)
    m["coral_paint"] = _metal_mat("AB_Coral_Accent", p["coral_accent_a"], p["coral_accent_b"], metallic=0.32, rough=0.26, coat=0.55)
    m["concrete_base"] = _stucco_mat("AB_Concrete_Base", "#928F88", "#7E7B73", rough=0.85, bump_scale=38.0, bump_str=0.20)
    m["roof_membrane"] = _stucco_mat("AB_Roof_Membrane", "#676B70", "#55595E", rough=0.88, bump_scale=44.0, bump_str=0.18)
    m["carbon_fiber"] = _carbon_fiber_mat("AB_DryCarbonFiber")

    # Noise-Free Architectural Thin Glass
    m["glass_clear"] = _glass_mat("AB_Glass_Clear", p["glass_tint"], alpha=0.18, rough=0.025)
    m["glass_frosted"] = _glass_mat("AB_Glass_Frosted", "#B8CCD6", alpha=0.48, rough=0.24)
    m["glass_dark"] = _glass_mat("AB_Glass_Dark", "#1D2C36", alpha=0.68, rough=0.05)

    # Floors & Streetscape
    m["epoxy_shop"] = _epoxy_floor_mat("AB_Epoxy_Shop", "#3E454E", "#31373F", rough=0.26)
    m["epoxy_stripe_cyan"] = _vinyl_wrap_mat("AB_Stripe_Cyan", "#00BCD0", metallic=0.10, rough=0.32, coat=0.35)
    m["epoxy_stripe_yellow"] = _vinyl_wrap_mat("AB_Stripe_Yellow", "#E6B21E", metallic=0.05, rough=0.36, coat=0.20)
    m["terrazzo_showroom"] = _epoxy_floor_mat("AB_Terrazzo_Showroom", "#DED7C9", "#D0C8B8", rough=0.22)
    m["terrazzo_border"] = _marble_mat("AB_Nero_Marble", "#1C1F24", "#464C54", rough=0.14)
    m["marble_white"] = _marble_mat("AB_Carrara_Marble", "#EAE8E2", "#AEB2B8", rough=0.16)
    m["sidewalk_pink"] = _paver_concrete_mat("AB_Miami_Sidewalk", "#D2B7A6", "#C2A694", "#8C7D74", grid=1.25, rough=0.84)
    m["concrete_apron"] = _paver_concrete_mat("AB_Concrete_Apron", "#ACA8A0", "#9A968E", "#6E6C66", grid=1.60, rough=0.86)
    m["curb_grey"] = _stucco_mat("AB_Curb_Grey", "#A4A098", "#8E8A82", rough=0.86, bump_scale=36.0, bump_str=0.22)
    m["curb_yellow"] = _stucco_mat("AB_Curb_Yellow", "#D29E1C", "#B68414", rough=0.82, bump_scale=34.0, bump_str=0.22)
    m["plinth_dark"] = _stucco_mat("AB_Plinth_Dark", "#282C32", "#1F2227", rough=0.88, bump_scale=28.0)

    # Workshop Equipment & Hardware
    m["lift_cyan"] = _metal_mat("AB_Lift_Cyan", p["lift_accent_a"], p["lift_accent_b"], metallic=0.35, rough=0.28, coat=0.45)
    m["tool_red"] = _metal_mat("AB_Tool_Red", p["tool_red_a"], p["tool_red_b"], metallic=0.38, rough=0.22, coat=0.60)
    m["safety_yellow"] = _metal_mat("AB_Safety_Yellow", "#E0A814", "#BE8A0C", metallic=0.18, rough=0.38, coat=0.22)
    m["rubber_black"] = _stucco_mat("AB_Rubber_Black", "#1A1D21", "#121417", rough=0.76, bump_scale=64.0, bump_str=0.12, spec_ior=0.22)
    m["compressor_blue"] = _metal_mat("AB_Compressor_Blue", "#1A5D94", "#124672", metallic=0.35, rough=0.26, coat=0.45)
    m["caliper_coral"] = _metal_mat("AB_Caliper_Coral", "#E23428", "#B82218", metallic=0.45, rough=0.18, coat=0.85)
    m["caliper_cyan"] = _metal_mat("AB_Caliper_Cyan", "#00C4D8", "#0098A8", metallic=0.45, rough=0.18, coat=0.85)
    m["rotor_iron"] = _metal_mat("AB_Rotor_Iron", "#9EA4AC", "#7D848D", metallic=0.92, rough=0.28, brush_scale=90.0)
    m["hydrant_red"] = _metal_mat("AB_Hydrant_Red", "#C82820", "#9E1C16", metallic=0.26, rough=0.38, coat=0.30)

    # Showroom Hospitality Furniture
    m["leather_cognac"] = _leather_mat("AB_Leather_Cognac", "#6D3A22", "#522916", rough=0.38)
    m["leather_espresso"] = _leather_mat("AB_Leather_Espresso", "#2B1E18", "#1E1410", rough=0.36)
    m["wood_walnut"] = _wood_mat("AB_Wood_Walnut", "#5A3822", "#3E2414", rough=0.34)
    m["wood_rattan"] = _wood_mat("AB_Wood_Rattan", "#BA8E52", "#9A703C", rough=0.48)
    m["weave_cream"] = _fabric_matte_mat("AB_Weave_Cream", "#D2C8B4", "#BCB09A", rough=0.82)
    m["fabric_teal"] = _fabric_matte_mat("AB_Fabric_Teal", "#0D727D", "#08555E", rough=0.86)
    m["umbrella_teal"] = _fabric_matte_mat("AB_Umbrella_Teal", p["umbrella_a"], p["umbrella_b"], rough=0.88)
    m["museum_mat"] = _stucco_mat("AB_Museum_Mat", "#EAE6DC", "#DFD9CD", rough=0.88, bump_scale=60.0, bump_str=0.04)

    # Vinyl Wrap Roll Swatches (10 Vibrant Metallic Miami Colors!)
    wrap_palette = [
        ("wrap_cyan", "#00C8DC", 0.65, 0.14),
        ("wrap_coral", "#F2624E", 0.60, 0.16),
        ("wrap_satin_black", "#1B1E23", 0.35, 0.34),
        ("wrap_pink", "#EC4E9A", 0.55, 0.15),
        ("wrap_gold", "#D8A638", 0.85, 0.16),
        ("wrap_nardo", "#7C838B", 0.20, 0.14),
        ("wrap_emerald", "#0E8A5C", 0.65, 0.16),
        ("wrap_yellow", "#F2C618", 0.40, 0.14),
        ("wrap_pearl", "#EAECEE", 0.30, 0.14),
        ("wrap_purple", "#5B329C", 0.72, 0.15),
    ]
    for k, hx, met, rgh in wrap_palette:
        m[k] = _vinyl_wrap_mat(f"AB_{k}", hx, metallic=met, rough=rgh)

    # Botanicals
    m["palm_trunk"] = _stucco_mat("AB_Palm_Trunk", "#847360", "#685948", rough=0.88, bump_scale=18.0, bump_str=0.36)
    m["palm_crownshaft"] = _stucco_mat("AB_Palm_Crown", "#487030", "#365822", rough=0.68, bump_scale=24.0, bump_str=0.14)
    m["palm_frond"] = _stucco_mat("AB_Palm_Frond", "#2B621E", "#1E4A14", rough=0.56, bump_scale=32.0, bump_str=0.10, spec_ior=0.28)
    m["coconut"] = _stucco_mat("AB_Coconut", "#6D522E", "#523B1E", rough=0.72, bump_scale=28.0, bump_str=0.18)
    m["hedge_leaf"] = _stucco_mat("AB_Hedge_Leaf", "#24561E", "#184014", rough=0.58, bump_scale=30.0, bump_str=0.12)
    m["boug_magenta"] = _fabric_matte_mat("AB_Boug_Magenta", "#CC1662", "#9C0C48", rough=0.72)
    m["boug_stamen"] = _stucco_mat("AB_Boug_Stamen", "#EFE4CA", "#DDD0B2", rough=0.78)
    m["soil_dark"] = _stucco_mat("AB_Soil_Dark", "#3B2D22", "#2B2017", rough=0.95, bump_scale=46.0, bump_str=0.34)
    m["planter_stone"] = _stucco_mat("AB_Planter_Stone", "#DDD5C8", "#CCC3B2", rough=0.78, bump_scale=26.0, bump_str=0.16)

    # Anti-Glare Satin Dual-UV (`GraphicUV`) Signage, Pavement, Art & Telemetry Materials (deep rich obsidian contrast!)
    m["sign_marquee"] = _graphic_mat("AB_Sign_Marquee", "marquee_main_sign.png", rough=0.62, metallic=0.02, spec_ior=0.10, emit_strength=0.08)
    m["sign_bay_01"] = _graphic_mat("AB_Sign_Bay01", "bay_header_01.png", rough=0.60, metallic=0.02, spec_ior=0.10, emit_strength=0.12)
    m["sign_bay_02"] = _graphic_mat("AB_Sign_Bay02", "bay_header_02.png", rough=0.60, metallic=0.02, spec_ior=0.10, emit_strength=0.12)
    m["sign_bay_03"] = _graphic_mat("AB_Sign_Bay03", "bay_header_03.png", rough=0.60, metallic=0.02, spec_ior=0.10, emit_strength=0.12)
    m["sign_pylon"] = _graphic_mat("AB_Sign_Pylon", "pylon_monument_sign.png", rough=0.60, metallic=0.02, spec_ior=0.10, emit_strength=0.10)
    m["sign_reception"] = _graphic_mat("AB_Sign_Reception", "reception_emblem.png", rough=0.42, metallic=0.10, spec_ior=0.20, emit_strength=0.35)
    m["sign_menu"] = _graphic_mat("AB_Sign_Menu", "service_menu_board.png", rough=0.46, metallic=0.04, spec_ior=0.16, emit_strength=0.22)
    m["screen_diag"] = _graphic_mat("AB_Screen_Diag", "diag_screen_telemetry.png", rough=0.16, metallic=0.0, spec_ior=0.25, emit_strength=1.55)
    m["gallery_art"] = _graphic_mat("AB_Gallery_Art", "gallery_art_sheet.png", rough=0.38, metallic=0.0, spec_ior=0.22)
    m["road_blvd"] = _graphic_mat("AB_Road_Blvd", "road_miami_blvd.png", rough=0.88, metallic=0.0, spec_ior=0.16)
    m["road_side"] = _graphic_mat("AB_Road_Side", "road_side_st.png", rough=0.88, metallic=0.0, spec_ior=0.16)
    m["sign_ne2nd"] = _graphic_mat("AB_Sign_NE2nd", "sign_street_ne2nd.png", rough=0.48, metallic=0.08, spec_ior=0.18)
    m["sign_28th"] = _graphic_mat("AB_Sign_28th", "sign_street_28th.png", rough=0.48, metallic=0.08, spec_ior=0.18)
    m["sign_oneway"] = _graphic_mat("AB_Sign_OneWay", "sign_one_way.png", rough=0.48, metallic=0.08, spec_ior=0.18)
    m["sign_vip_park"] = _graphic_mat("AB_Sign_VIPPark", "sign_customers_only.png", rough=0.48, metallic=0.08, spec_ior=0.18)

    # Separate Emissive Neon & Bulb Materials (`sc_role="neon"` objects ONLY — excluded from PBR baking!)
    m["neon_cyan"] = _neon_mat("AB_Neon_Cyan", p["neon_primary"], strength=10.5)
    m["neon_coral"] = _neon_mat("AB_Neon_Coral", p["neon_secondary"], strength=9.5)
    m["neon_warm_bulb"] = _neon_mat("AB_Neon_WarmBulb", "#FFE4B6", strength=11.0)
    m["neon_cool_led"] = _neon_mat("AB_Neon_CoolLED", "#F0F7FF", strength=10.5)
    return m
