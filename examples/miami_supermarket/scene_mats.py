r"""Blender 5.2+/5.3 Procedural PBR & Dual-UV Graphic Material Library
for Sol Market — Miami Neighborhood Supermarket & Convenience Store.

Engineering Guarantees:
  - Uses `vflib.bake.mix_rgba()` (sockets 0, 6, 7 -> 2) & `ShaderNodeTexVoronoi.distance` throughout!
  - Noise-free Architectural Thin-Glass shader (`Principled Alpha` + `Coat Weight`, ZERO caustic fireflies!).
  - Anti-glare satin Dual-UV signage (`rough=0.58, spec_ior=0.12`) so outdoor signage reads crisp in Miami sun.
  - Separate `sc_role="neon"` materials reserved exclusively for `vf_is_bulb=True` emissive objects!
"""
from __future__ import annotations

import os
import sys

import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
if ENGINE_BLENDER not in sys.path:
    sys.path.insert(0, ENGINE_BLENDER)

from vflib import bake, mats, props  # noqa: E402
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
    bump_scale: float = 32.0,
    bump_str: float = 0.15,
    spec_ior: float = 0.20,
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    n_mac = nt.nodes.new("ShaderNodeTexNoise")
    n_mac.inputs["Scale"].default_value = 0.45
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
    mr.inputs["To Min"].default_value = max(0.20, rough - 0.08)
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
    metallic: float = 0.85,
    rough: float = 0.28,
    brush_scale: float = 42.0,
    bump_str: float = 0.04,
    coat: float = 0.0,
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.0, 1.0, 6.0)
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


def _vct_tile_mat(
    name: str,
    col_a: str,
    col_b: str,
    col_grout: str,
    *,
    tile_m: float = 0.45,
    rough: float = 0.24,
) -> bpy.types.Material:
    """Commercial Miami supermarket speckled VCT vinyl composition floor tile."""
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")

    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.0
    brick.inputs["Scale"].default_value = 1.0 / max(tile_m, 0.15)
    brick.inputs["Brick Width"].default_value = 1.0
    brick.inputs["Row Height"].default_value = 1.0
    brick.inputs["Mortar Size"].default_value = 0.012
    brick.inputs["Mortar Smooth"].default_value = 0.18
    brick.inputs["Color1"].default_value = _hex_lin(col_a)
    brick.inputs["Color2"].default_value = _hex_lin(col_b)
    brick.inputs["Mortar"].default_value = _hex_lin(col_grout)
    nt.links.new(tc.outputs["Object"], brick.inputs["Vector"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.distance = "EUCLIDEAN"
    vor.inputs["Scale"].default_value = 90.0
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    mr_f = nt.nodes.new("ShaderNodeMapRange")
    mr_f.clamp = True
    mr_f.inputs["From Min"].default_value = 0.0
    mr_f.inputs["From Max"].default_value = 0.16
    mr_f.inputs["To Min"].default_value = 0.18
    mr_f.inputs["To Max"].default_value = 0.0
    nt.links.new(vor.outputs["Distance"], mr_f.inputs["Value"])

    col = bake.mix_rgba(nt, mr_f.outputs["Result"], brick.outputs["Color"], _hex_lin("#9A958A"))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), 0.50)
    mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.12)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.04
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(brick.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _subway_tile_mat(name: str, col_a: str, col_b: str, col_grout: str) -> bpy.types.Material:
    """Glossy horizontal staggered ceramic deli backsplash subway tile via universal `vflib.mats.wall_subway_tile()`."""
    return mats.wall_subway_tile(
        name, col_a, col_b, col_grout,
        scale=3.2, brick_width=0.72, row_height=0.24, mortar_size=0.016,
        roughness=0.20, coat=0.65, bump_strength=0.14,
    )


def _wood_mat(name: str, col_a: str, col_b: str, *, rough: float = 0.52) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.2, 6.0, 5.0)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = 9.0
    n.inputs["Detail"].default_value = 6.0
    n.inputs["Distortion"].default_value = 1.3
    nt.links.new(mp.outputs["Vector"], n.inputs["Vector"])

    col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(col_a), _hex_lin(col_b))
    nt.links.new(col, bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = rough
    mats.set_in(bsdf, ("Specular IOR Level", "Specular"), 0.25)

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.10
    bump.inputs["Distance"].default_value = 0.003
    nt.links.new(n.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _plastic_or_pack_mat(
    name: str,
    hex_a: str,
    hex_b: str | None = None,
    *,
    rough: float = 0.34,
    metallic: float = 0.02,
    coat: float = 0.18,
) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    nt = mat.node_tree
    if hex_b:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        n = nt.nodes.new("ShaderNodeTexNoise")
        n.inputs["Scale"].default_value = 12.0
        n.inputs["Detail"].default_value = 4.0
        nt.links.new(tc.outputs["Object"], n.inputs["Vector"])
        col = bake.mix_rgba(nt, n.outputs["Fac"], _hex_lin(hex_a), _hex_lin(hex_b))
        nt.links.new(col, bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = _hex_lin(hex_a)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = rough
    if coat > 0.0:
        mats.set_in(bsdf, ("Coat Weight", "Clearcoat"), coat)
        mats.set_in(bsdf, ("Coat Roughness", "Clearcoat Roughness"), 0.12)
    return mat


def _glass_mat(name: str, tint: str = "#B2D2DE", *, alpha: float = 0.16, rough: float = 0.025) -> bpy.types.Material:
    """Noise-free Architectural Thin-Glass (Principled Alpha + Glossy Coat — ZERO caustic fireflies!)."""
    mat, bsdf = _new_mat(name)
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
    rough: float = 0.56,
    metallic: float = 0.02,
    spec_ior: float = 0.12,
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


def _neon_mat(name: str, hex_col: str, strength: float = 9.5) -> bpy.types.Material:
    mat, bsdf = _new_mat(name)
    col = _hex_lin(hex_col)
    bsdf.inputs["Base Color"].default_value = col
    bsdf.inputs["Roughness"].default_value = 0.12
    bsdf.inputs["Emission Color"].default_value = col
    bsdf.inputs["Emission Strength"].default_value = strength
    mat["sc_role"] = "neon"
    return mat


def build_material_library(palette_override: dict | None = None) -> dict[str, bpy.types.Material]:
    p = {
        "stucco_a": "#EAE0CE",
        "stucco_b": "#DDD1BC",
        "stucco_trim_a": "#F4F0E8",
        "stucco_trim_b": "#E8E2D6",
        "emerald_a": "#0E6E58",
        "emerald_b": "#095242",
        "terracotta_a": "#C93B2B",
        "terracotta_b": "#A42C1E",
        "mango_a": "#E5A21E",
        "mango_b": "#C88814",
        "glass_tint": "#B0CEDB",
    }
    if palette_override:
        p.update(palette_override)

    m: dict[str, bpy.types.Material] = {}

    # 1. Exterior & Structural Architecture
    m["stucco_main"] = _stucco_mat("SM_Stucco_Main", p["stucco_a"], p["stucco_b"], rough=0.80, bump_scale=32.0)
    m["stucco_trim"] = _stucco_mat("SM_Stucco_Trim", p["stucco_trim_a"], p["stucco_trim_b"], rough=0.74, bump_scale=34.0)
    m["stucco_interior"] = _stucco_mat("SM_Stucco_Interior", "#F1ECE2", "#E6E0D4", rough=0.78, bump_scale=38.0, bump_str=0.08)
    m["concrete_base"] = _stucco_mat("SM_Concrete_Base", "#928F87", "#7F7C75", rough=0.86, bump_scale=40.0, bump_str=0.20)
    m["concrete_stock"] = _stucco_mat("SM_Concrete_Stockroom", "#7D7E80", "#6B6D70", rough=0.68, bump_scale=30.0, bump_str=0.12)
    m["roof_membrane"] = _stucco_mat("SM_Roof_Membrane", "#6A6E74", "#585C62", rough=0.88, bump_scale=46.0, bump_str=0.18)

    # 2. Commercial Metals & Storefront Accents
    m["metal_bronze"] = _metal_mat("SM_Anodized_Bronze", "#282D33", "#1D2126", metallic=0.82, rough=0.30, brush_scale=48.0)
    m["metal_steel"] = _metal_mat("SM_Galv_Steel", "#B4BCC4", "#929BA4", metallic=0.90, rough=0.26, brush_scale=52.0)
    m["metal_chrome"] = _metal_mat("SM_Chrome", "#E4E8EC", "#CED4DC", metallic=0.96, rough=0.10, brush_scale=68.0, bump_str=0.01)
    m["metal_white"] = _metal_mat("SM_Painted_White", "#ECEBE6", "#DFDDD6", metallic=0.18, rough=0.36, coat=0.25)
    m["metal_service_door"] = _metal_mat("SM_ServiceDoor_Grey", "#525A62", "#414850", metallic=0.58, rough=0.40)
    m["emerald_canopy"] = _metal_mat("SM_Emerald_Canopy", p["emerald_a"], p["emerald_b"], metallic=0.28, rough=0.36, coat=0.30)
    m["terracotta_trim"] = _metal_mat("SM_Terracotta_Accent", p["terracotta_a"], p["terracotta_b"], metallic=0.22, rough=0.34, coat=0.35)
    m["mango_trim"] = _metal_mat("SM_Mango_Accent", p["mango_a"], p["mango_b"], metallic=0.20, rough=0.34, coat=0.30)
    m["safety_yellow"] = _metal_mat("SM_Safety_Yellow", "#E6B21C", "#C49210", metallic=0.20, rough=0.36, coat=0.25)
    m["rack_orange"] = _metal_mat("SM_Rack_Orange", "#D95D1E", "#B64A14", metallic=0.28, rough=0.38)
    m["rack_blue"] = _metal_mat("SM_Rack_Blue", "#1F4F7A", "#173D5E", metallic=0.32, rough=0.38)
    m["rubber_black"] = _stucco_mat("SM_Rubber_Black", "#1B1E22", "#131518", rough=0.78, bump_scale=60.0, bump_str=0.12, spec_ior=0.20)
    m["conveyor_belt"] = _stucco_mat("SM_Conveyor_Belt", "#22252A", "#181B1F", rough=0.62, bump_scale=80.0, bump_str=0.10)

    # 3. Architectural & Cooler Glass (Preserved Transparent!)
    m["glass_clear"] = _glass_mat("SM_Glass_Clear", p["glass_tint"], alpha=0.17, rough=0.025)
    m["glass_cooler"] = _glass_mat("SM_Glass_Cooler", "#C4E2EE", alpha=0.15, rough=0.020)

    # 4. Interior Floors, Ceilings, Tile & Woods
    m["vct_floor"] = _vct_tile_mat("SM_VCT_Floor", "#E0DACD", "#D5CEBE", "#ACA596", tile_m=0.45, rough=0.24)
    m["vct_accent"] = _vct_tile_mat("SM_VCT_Accent", "#265E4F", "#1D4C3F", "#15382E", tile_m=0.45, rough=0.26)
    m["ceiling_tile"] = _vct_tile_mat("SM_Ceiling_Tile", "#ECEAE4", "#E4E1DA", "#BDBAB2", tile_m=0.60, rough=0.84)
    m["deli_tile"] = _subway_tile_mat("SM_Deli_SubwayTile", "#F2EDE4", "#E7E0D4", "#B8B0A4")
    m["wood_crate"] = _wood_mat("SM_Wood_Crate", "#B68652", "#946A3C", rough=0.62)
    m["wood_pallet"] = _wood_mat("SM_Wood_Pallet", "#A68458", "#866842", rough=0.74)
    m["wood_counter"] = _wood_mat("SM_Wood_DeliTrim", "#7A4C2C", "#5C361C", rough=0.40)
    m["cardboard"] = _stucco_mat("SM_Cardboard", "#B88C5A", "#9E7648", rough=0.86, bump_scale=48.0, bump_str=0.10)
    m["gondola_cream"] = _plastic_or_pack_mat("SM_Gondola_Cream", "#EAE4D6", "#DFD8C8", rough=0.40, metallic=0.12)
    m["ice_blue"] = _metal_mat("SM_IceBox_Blue", "#1C6EB0", "#14568C", metallic=0.30, rough=0.30, coat=0.35)
    m["vending_red"] = _metal_mat("SM_Vending_Red", "#C22228", "#9B1A1F", metallic=0.35, rough=0.26, coat=0.50)

    # 5. Supermarket Merchandise & Tropical Produce Palette
    m["pkg_red"] = _plastic_or_pack_mat("SM_Pkg_Red", "#CC2A26", "#AC201C", rough=0.34)
    m["pkg_blue"] = _plastic_or_pack_mat("SM_Pkg_Blue", "#1F62A8", "#164C86", rough=0.34)
    m["pkg_yellow"] = _plastic_or_pack_mat("SM_Pkg_Yellow", "#E6B41E", "#CC9A12", rough=0.36)
    m["pkg_green"] = _plastic_or_pack_mat("SM_Pkg_Green", "#248A4C", "#1B6E3A", rough=0.34)
    m["pkg_orange"] = _plastic_or_pack_mat("SM_Pkg_Orange", "#E26C1C", "#C25614", rough=0.34)
    m["pkg_white"] = _plastic_or_pack_mat("SM_Pkg_White", "#ECEAE2", "#DEDCD2", rough=0.32)
    m["pkg_purple"] = _plastic_or_pack_mat("SM_Pkg_Purple", "#6E3A8E", "#552B70", rough=0.34)
    m["pkg_gold"] = _plastic_or_pack_mat("SM_Pkg_Gold", "#C89432", "#A67622", rough=0.30, metallic=0.35)

    m["fruit_orange"] = _plastic_or_pack_mat("SM_Fruit_Orange", "#E87A14", "#CF640C", rough=0.46, coat=0.12)
    m["fruit_apple"] = _plastic_or_pack_mat("SM_Fruit_Apple", "#BE2220", "#961816", rough=0.26, coat=0.45)
    m["fruit_lime"] = _plastic_or_pack_mat("SM_Fruit_Lime", "#4E9A28", "#3B7A1C", rough=0.44, coat=0.14)
    m["fruit_plantain"] = _plastic_or_pack_mat("SM_Fruit_Plantain", "#D8B426", "#989E28", rough=0.52, coat=0.06)
    m["fruit_mango"] = _plastic_or_pack_mat("SM_Fruit_Mango", "#E05A24", "#D8A622", rough=0.36, coat=0.22)
    m["fruit_avocado"] = _plastic_or_pack_mat("SM_Fruit_Avocado", "#2E4C20", "#223816", rough=0.68, coat=0.04)
    m["fruit_stem"] = _wood_mat("SM_Fruit_Stem", "#4E3A1E", "#342410", rough=0.72)
    m["bread_crust"] = _stucco_mat("SM_Bread_Crust", "#C88A3C", "#9C6222", rough=0.72, bump_scale=64.0, bump_str=0.18)
    m["guava_glaze"] = _plastic_or_pack_mat("SM_Guava_Glaze", "#B62228", "#8A161A", rough=0.14, coat=0.75)

    # 5B. Universal Printed Packaging, Deli Wrap, Warehouse Shipping Carton & Produce Scale Dial Atlases (`GraphicUV`)
    atlas_p = os.path.join(TEX_SRC_DIR, "product_labels_atlas.png")
    if not os.path.isfile(atlas_p):
        props.generate_product_label_atlas(atlas_p)
    m["product_labels"] = props.make_product_label_material("SM_Product_Labels", atlas_p, rough=0.34, coat=0.22)

    deli_p = os.path.join(TEX_SRC_DIR, "deli_packaging_atlas.png")
    if not os.path.isfile(deli_p):
        props.generate_deli_packaging_atlas(deli_p)
    m["deli_packaging"] = props.make_product_label_material("SM_Deli_Packaging", deli_p, rough=0.46, coat=0.14)

    ship_p = os.path.join(TEX_SRC_DIR, "shipping_carton_atlas.png")
    if not os.path.isfile(ship_p):
        props.generate_shipping_carton_atlas(ship_p)
    m["shipping_carton"] = props.make_product_label_material("SM_Shipping_Carton", ship_p, rough=0.78, coat=0.0)

    dial_p = os.path.join(TEX_SRC_DIR, "produce_scale_dial.png")
    if not os.path.isfile(dial_p):
        props.generate_produce_scale_dial(dial_p, store_name="SOL MARKET")
    m["produce_scale_dial"] = props.make_product_label_material("SM_Produce_Scale_Dial", dial_p, rough=0.18, coat=0.65)

    # 6. Dual-UV (`GraphicUV`) Bilingual Signage & Menu Materials
    m["sign_marquee"] = _graphic_mat("SM_Sign_Marquee", "sign_main_marquee.png", rough=0.58, spec_ior=0.12, emit_strength=0.10)
    m["sign_fascia_l"] = _graphic_mat("SM_Sign_FasciaL", "sign_fascia_left.png", rough=0.56, spec_ior=0.12, emit_strength=0.06)
    m["sign_fascia_r"] = _graphic_mat("SM_Sign_FasciaR", "sign_fascia_right.png", rough=0.56, spec_ior=0.12, emit_strength=0.06)
    m["poster_produce"] = _graphic_mat("SM_Poster_Produce", "poster_produce.png", rough=0.48, spec_ior=0.14)
    m["poster_cafe"] = _graphic_mat("SM_Poster_Cafe", "poster_cafe.png", rough=0.48, spec_ior=0.14)
    m["poster_drinks"] = _graphic_mat("SM_Poster_Drinks", "poster_drinks.png", rough=0.48, spec_ior=0.14)
    m["poster_lotto"] = _graphic_mat("SM_Poster_Lotto", "poster_lotto.png", rough=0.48, spec_ior=0.14)
    m["sign_ice_box"] = _graphic_mat("SM_Sign_IceBox", "sign_ice_box.png", rough=0.42, spec_ior=0.18)
    m["sign_vending"] = _graphic_mat("SM_Sign_Vending", "sign_vending.png", rough=0.34, spec_ior=0.22, emit_strength=0.14)
    m["sign_deli_menu"] = _graphic_mat("SM_Sign_DeliMenu", "sign_deli_menu.png", rough=0.38, spec_ior=0.16, emit_strength=0.35)
    m["sign_cooler_drinks"] = _graphic_mat("SM_Sign_CoolerDrinks", "sign_cooler_drinks.png", rough=0.36, spec_ior=0.16, emit_strength=0.28)
    m["sign_cooler_dairy"] = _graphic_mat("SM_Sign_CoolerDairy", "sign_cooler_dairy.png", rough=0.36, spec_ior=0.16, emit_strength=0.28)
    m["sign_aisle_1"] = _graphic_mat("SM_Sign_Aisle1", "sign_aisle_1.png", rough=0.48, spec_ior=0.14)
    m["sign_aisle_2"] = _graphic_mat("SM_Sign_Aisle2", "sign_aisle_2.png", rough=0.48, spec_ior=0.14)
    m["sign_aisle_3"] = _graphic_mat("SM_Sign_Aisle3", "sign_aisle_3.png", rough=0.48, spec_ior=0.14)
    m["sign_receiving"] = _graphic_mat("SM_Sign_Receiving", "sign_receiving.png", rough=0.52, spec_ior=0.12)
    m["screen_pos"] = _graphic_mat("SM_Screen_POS", "screen_pos.png", rough=0.18, spec_ior=0.24, emit_strength=1.40)

    # 7. Separate Emissive Bulb & Neon Materials (`sc_role="neon"` ONLY — excluded from PBR baking!)
    m["neon_cool_led"] = _neon_mat("SM_Neon_CoolLED", "#F4F8FF", strength=10.0)
    m["neon_warm_led"] = _neon_mat("SM_Neon_WarmLED", "#FFE6BC", strength=10.5)
    m["neon_red"] = _neon_mat("SM_Neon_Red", "#FF3E34", strength=11.0)
    m["neon_green"] = _neon_mat("SM_Neon_Green", "#26F0A0", strength=10.5)
    m["neon_amber"] = _neon_mat("SM_Neon_Amber", "#FFB830", strength=10.0)
    return m
