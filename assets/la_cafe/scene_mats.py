"""Blender 5.2+/5.3 Procedural & Dual-UV PBR Material Library for La Cafe.

Adheres strictly to Velum Forge Blender 5.2+/5.3 guardrails:
- Uses `vflib.bake.mix_rgba(nt, fac, col_a, col_b)` for every `ShaderNodeMix(data_type='RGBA')`.
- Uses `vor.distance = "MANHATTAN"` (never `.metric`).
- Keeps matte awnings/umbrellas at `Specular IOR Level = 0.06` (`Roughness >= 0.84`) to prevent sky-glare washout.
- Binds 2D signage/art `ShaderNodeTexImage` nodes explicitly to `ShaderNodeUVMap(uv_map='GraphicUV')`.
"""
from __future__ import annotations

import os
import bpy

from vflib import bake, mats
import scene_config as cfg


def _rgba(hex_c: str):
    return mats.linear(hex_c) + (1.0,)


def _make_procedural_noise_mat(
    name: str,
    col_a: str,
    col_b: str,
    *,
    roughness: float = 0.65,
    metallic: float = 0.0,
    specular: float = 0.45,
    noise_scale: float = 18.0,
    noise_detail: float = 6.0,
    bump_strength: float = 0.14,
    bump_dist: float = 0.004,
    rough_var: float = 0.06,
    coat: float = 0.0,
    role: str = "solid",
) -> bpy.types.Material:
    mat = mats.pbr(
        name, color=col_a, roughness=roughness, metallic=metallic,
        specular=specular, coat=coat, role=role,
    )
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = noise_scale
    noise.inputs["Detail"].default_value = noise_detail
    noise.inputs["Roughness"].default_value = 0.62
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

    # Blender 5.2/5.3 safe RGBA Mix!
    mixed_col = bake.mix_rgba(nt, noise.outputs["Fac"], _rgba(col_a), _rgba(col_b))
    nt.links.new(mixed_col, bsdf.inputs["Base Color"])

    if rough_var > 0.0:
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["To Min"].default_value = max(0.03, roughness - rough_var)
        mr.inputs["To Max"].default_value = min(0.98, roughness + rough_var)
        nt.links.new(noise.outputs["Fac"], mr.inputs["Value"])
        nt.links.new(mr.outputs["Result"], bsdf.inputs["Roughness"])

    if bump_strength > 0.0:
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_strength
        bump.inputs["Distance"].default_value = bump_dist
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    return mat


def _make_voronoi_tile_mat(
    name: str,
    col_a: str,
    col_b: str,
    *,
    scale: float = 4.5,
    roughness: float = 0.72,
    bump_strength: float = 0.18,
    distance_metric: str = "MANHATTAN",
) -> bpy.types.Material:
    mat = mats.pbr(name, color=col_a, roughness=roughness, specular=0.35)
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.distance = distance_metric  # Blender 5.2+ API!
    vor.inputs["Scale"].default_value = scale
    vor.inputs["Randomness"].default_value = 0.12
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale * 5.0
    noise.inputs["Detail"].default_value = 5.0
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

    mixed = bake.mix_rgba(nt, noise.outputs["Fac"], _rgba(col_a), _rgba(col_b))
    nt.links.new(mixed, bsdf.inputs["Base Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = 0.004
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_checker_floor_mat(name: str, col_a: str = "#ECE8DF", col_b: str = "#1C2E27", scale: float = 16.0):
    mat = mats.pbr(name, color=col_a, roughness=0.22, coat=0.35, specular=0.5)
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    chk = nt.nodes.new("ShaderNodeTexChecker")
    chk.inputs["Scale"].default_value = scale
    chk.inputs["Color1"].default_value = _rgba(col_a)
    chk.inputs["Color2"].default_value = _rgba(col_b)
    nt.links.new(tc.outputs["Object"], chk.inputs["Vector"])

    vein = nt.nodes.new("ShaderNodeTexNoise")
    vein.inputs["Scale"].default_value = 9.0
    vein.inputs["Detail"].default_value = 6.0
    nt.links.new(tc.outputs["Object"], vein.inputs["Vector"])

    mixed = bake.mix_rgba(nt, 0.12, chk.outputs["Color"], _rgba("#D8D3C6"))
    nt.links.new(mixed, bsdf.inputs["Base Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.04
    bump.inputs["Distance"].default_value = 0.001
    nt.links.new(vein.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_marble_mat(name: str, base_col: str = "#F2F0EB", vein_col: str = "#B5B2AA", roughness: float = 0.14):
    mat = mats.pbr(name, color=base_col, roughness=roughness, coat=0.45, specular=0.55)
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "BANDS"
    wave.bands_direction = "DIAGONAL"
    wave.inputs["Scale"].default_value = 4.2
    wave.inputs["Distortion"].default_value = 8.5
    wave.inputs["Detail"].default_value = 6.0
    nt.links.new(tc.outputs["Object"], wave.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.72
    ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    ramp.color_ramp.elements[1].position = 0.96
    ramp.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1.0)
    nt.links.new(wave.outputs["Fac"], ramp.inputs["Fac"])

    mixed = bake.mix_rgba(nt, ramp.outputs["Color"], _rgba(base_col), _rgba(vein_col))
    nt.links.new(mixed, bsdf.inputs["Base Color"])
    return mat


def _make_wood_mat(name: str, col_a: str, col_b: str, roughness: float = 0.36, coat: float = 0.2):
    mat = mats.pbr(name, color=col_a, roughness=roughness, coat=coat, specular=0.45)
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (1.5, 10.0, 1.5)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.inputs["Scale"].default_value = 6.0
    wave.inputs["Distortion"].default_value = 4.5
    wave.inputs["Detail"].default_value = 4.0
    nt.links.new(mp.outputs["Vector"], wave.inputs["Vector"])

    mixed = bake.mix_rgba(nt, wave.outputs["Fac"], _rgba(col_a), _rgba(col_b))
    nt.links.new(mixed, bsdf.inputs["Base Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.08
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_rattan_weave_mat(name: str, col_a: str = "#BA8349", col_b: str = "#7C4F24"):
    mat = mats.pbr(name, color=col_a, roughness=0.58, specular=0.30)
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    chk = nt.nodes.new("ShaderNodeTexChecker")
    chk.inputs["Scale"].default_value = 62.0
    chk.inputs["Color1"].default_value = _rgba(col_a)
    chk.inputs["Color2"].default_value = _rgba(col_b)
    nt.links.new(tc.outputs["Object"], chk.inputs["Vector"])
    nt.links.new(chk.outputs["Color"], bsdf.inputs["Base Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.28
    bump.inputs["Distance"].default_value = 0.002
    nt.links.new(chk.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_graphic_mat(
    name: str,
    img_filename: str,
    *,
    roughness: float = 0.55,
    specular: float = 0.25,
    tint_hex: str | None = None,
    tint_fac: float = 0.0,
    uv_map: str = "GraphicUV",
) -> bpy.types.Material:
    mat = mats.pbr(name, color="#FFFFFF", roughness=roughness, specular=specular)
    nt = mat.node_tree
    bsdf = mats.bsdf(mat)

    uvm = nt.nodes.new("ShaderNodeUVMap")
    uvm.uv_map = uv_map

    tex = nt.nodes.new("ShaderNodeTexImage")
    img_path = os.path.join(cfg.TEX_SRC_DIR, img_filename)
    if os.path.isfile(img_path):
        img = bpy.data.images.load(img_path, check_existing=True)
        img.colorspace_settings.name = "sRGB"
        tex.image = img
    nt.links.new(uvm.outputs["UV"], tex.inputs["Vector"])

    if tint_hex and tint_fac > 0.0:
        out_col = bake.mix_rgba(nt, tint_fac, tex.outputs["Color"], _rgba(tint_hex))
        nt.links.new(out_col, bsdf.inputs["Base Color"])
    else:
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def build_materials(palette_overrides: dict[str, str] | None = None) -> dict[str, bpy.types.Material]:
    """Build or update the full La Cafe PBR material dictionary."""
    pal = dict(cfg.DEFAULT_PALETTE)
    if palette_overrides:
        pal.update(palette_overrides)

    M: dict[str, bpy.types.Material] = {}

    # Architecture stucco, pilasters, breeze blocks & slabs
    M["stucco_cream"] = _make_procedural_noise_mat(
        "LC_Stucco_Cream", pal["stucco_cream_a"], pal["stucco_cream_b"],
        roughness=0.78, specular=0.22, noise_scale=28.0, bump_strength=0.16, bump_dist=0.003,
    )
    M["stucco_white"] = _make_procedural_noise_mat(
        "LC_Stucco_White", pal["stucco_white_a"], pal["stucco_white_b"],
        roughness=0.72, specular=0.26, noise_scale=32.0, bump_strength=0.12, bump_dist=0.0025,
    )
    M["breeze_white"] = _make_procedural_noise_mat(
        "LC_Breeze_White", pal["breeze_a"], pal["breeze_b"],
        roughness=0.76, specular=0.24, noise_scale=35.0, bump_strength=0.18, bump_dist=0.003,
    )
    M["plinth_warm"] = _make_procedural_noise_mat(
        "LC_Plinth_Warm", pal["plinth_warm"], "#C9C0B0",
        roughness=0.80, specular=0.20, noise_scale=24.0, bump_strength=0.18,
    )
    M["roof_membrane"] = _make_procedural_noise_mat(
        "LC_Roof_Membrane", "#98968E", "#7F7D75",
        roughness=0.88, specular=0.12, noise_scale=14.0, bump_strength=0.22,
    )
    M["balc_divider"] = _make_procedural_noise_mat(
        "LC_Balcony_Divider_Green", pal["balc_divider_green"], "#113527",
        roughness=0.58, specular=0.28, noise_scale=24.0, bump_strength=0.08,
    )
    M["bronze_frame"] = mats.pbr("LC_Bronze_Frame", color=pal["bronze_frame"], roughness=0.34, metallic=0.82)
    M["aluminum_sash"] = mats.pbr("LC_Aluminum_Sash", color="#D8DDD9", roughness=0.30, metallic=0.72)
    M["glass_storefront"] = mats.pbr(
        "LC_Glass_Storefront", color="#D2E4E6", roughness=0.04, transmission=0.86,
        ior=1.50, alpha=0.24, specular=0.55, role="glass",
    )
    M["glass_upper"] = mats.pbr(
        "LC_Glass_Upper", color="#121E24", roughness=0.11, metallic=0.10,
        coat=0.55, specular=0.48, role="solid",
    )
    M["glass_mirror"] = mats.pbr("LC_Mirror_Glass", color="#E6ECEC", roughness=0.03, metallic=0.98, specular=0.8)

    # Matte canvas awnings & market umbrellas (CRITICAL: Specular IOR Level 0.06–0.08 -> ZERO sky glare washout!)
    M["awning_green"] = _make_procedural_noise_mat(
        "LC_Awning_Green", pal["awning_green_a"], pal["awning_green_b"],
        roughness=0.88, specular=0.06, noise_scale=95.0, bump_strength=0.14, bump_dist=0.0015,
    )
    M["awning_tan"] = _make_procedural_noise_mat(
        "LC_Awning_Tan", pal["awning_tan_a"], pal["awning_tan_b"],
        roughness=0.88, specular=0.06, noise_scale=90.0, bump_strength=0.14, bump_dist=0.0015,
    )
    M["umbrella_green"] = _make_procedural_noise_mat(
        "LC_Umbrella_Green", pal["umbrella_green_a"], pal["umbrella_green_b"],
        roughness=0.86, specular=0.07, noise_scale=85.0, bump_strength=0.12, bump_dist=0.0015,
    )

    # Dual-UV Signage & Graphics (with optional tint for variants!)
    awning_tint = pal.get("awning_tint")
    M["awning_front_graphic"] = _make_graphic_mat(
        "LC_Awning_Front_Graphic", "awning_la_cafe_front.png",
        roughness=0.86, specular=0.06,
        tint_hex=awning_tint, tint_fac=0.35 if awning_tint else 0.0,
    )
    M["awning_side_graphic"] = _make_graphic_mat(
        "LC_Awning_Side_Graphic", "awning_la_cafe_side.png",
        roughness=0.86, specular=0.06,
        tint_hex=awning_tint, tint_fac=0.35 if awning_tint else 0.0,
    )
    M["awning_hotel_graphic"] = _make_graphic_mat(
        "LC_Awning_Hotel_Graphic", "awning_hotel_800.png",
        roughness=0.86, specular=0.06,
    )
    M["host_front_graphic"] = _make_graphic_mat(
        "LC_Host_Front_Graphic", "host_podium_front.png", roughness=0.42, specular=0.25,
    )
    M["menu_sheet_graphic"] = _make_graphic_mat(
        "LC_Menu_Sheet_Graphic", "menu_board_sheet.png", roughness=0.48, specular=0.20,
    )
    M["bar_chalkboard_graphic"] = _make_graphic_mat(
        "LC_Bar_Chalkboard_Graphic", "bar_chalkboard.png", roughness=0.72, specular=0.12,
    )
    M["gallery_art_graphic"] = _make_graphic_mat(
        "LC_Gallery_Art_Graphic", "gallery_art_atlas.png", roughness=0.38, specular=0.22,
    )
    M["sign_ada_graphic"] = _make_graphic_mat(
        "LC_Sign_ADA_Graphic", "sign_ada.png", roughness=0.32, specular=0.35,
    )
    M["sign_badge_graphic"] = _make_graphic_mat(
        "LC_Sign_Badge_Graphic", "sign_corner_badge.png", roughness=0.35, specular=0.35,
    )
    M["curb_valet_graphic"] = _make_graphic_mat(
        "LC_Curb_Valet_Graphic", "curb_valet.png", roughness=0.76, specular=0.16,
    )

    # Street, Sidewalks & Ground
    M["sidewalk_concrete"] = _make_voronoi_tile_mat(
        "LC_Sidewalk_Concrete", pal["sidewalk_concrete"], "#B7B1A5", scale=3.2, roughness=0.78, bump_strength=0.16,
    )
    M["sidewalk_pink"] = _make_voronoi_tile_mat(
        "LC_Sidewalk_Pink", pal["sidewalk_pink"], "#B47A6D", scale=3.6, roughness=0.74, bump_strength=0.16,
    )
    M["patio_terrazzo"] = _make_voronoi_tile_mat(
        "LC_Patio_Terrazzo", "#D9D2C5", "#C7BFB0", scale=6.0, roughness=0.52, bump_strength=0.08,
    )
    M["curb_yellow"] = _make_procedural_noise_mat(
        "LC_Curb_Yellow", pal["curb_yellow"], "#C19225", roughness=0.74, specular=0.18, noise_scale=16.0, bump_strength=0.20,
    )
    M["tactile_yellow"] = _make_procedural_noise_mat(
        "LC_Tactile_Yellow", pal["tactile_yellow"], "#CCA020", roughness=0.65, specular=0.22, noise_scale=30.0, bump_strength=0.25,
    )
    M["asphalt"] = _make_procedural_noise_mat(
        "LC_Asphalt", pal["asphalt"], "#2A2C2F", roughness=0.86, specular=0.14, noise_scale=55.0, bump_strength=0.26,
    )
    M["trash_green"] = mats.pbr("LC_Trash_Green", color="#135237", roughness=0.40, metallic=0.45)
    M["cast_iron"] = mats.pbr("LC_Cast_Iron", color="#2B2E32", roughness=0.48, metallic=0.82)
    M["manhole_iron"] = mats.pbr("LC_Manhole_Iron", color="#404347", roughness=0.58, metallic=0.72)

    # Interior Architecture, Bar, Furniture & Tableware
    M["int_floor_checker"] = _make_checker_floor_mat("LC_Int_Floor_Checker", "#EFECE4", "#17332A", scale=10.0)
    M["int_wall_plaster"] = _make_procedural_noise_mat(
        "LC_Int_Wall_Plaster", "#F4EFE4", "#E8E0D0", roughness=0.74, specular=0.20, noise_scale=22.0, bump_strength=0.08,
    )
    M["int_wainscot_green"] = _make_procedural_noise_mat(
        "LC_Int_Wainscot_Green", "#134233", "#0D3226", roughness=0.42, specular=0.32, noise_scale=26.0, bump_strength=0.06,
    )
    M["int_ceiling"] = mats.pbr("LC_Int_Ceiling", color="#F5F1E8", roughness=0.82, specular=0.15)
    M["walnut_wood"] = _make_wood_mat("LC_Walnut_Wood", pal["walnut_wood"], "#321D12", roughness=0.34, coat=0.25)
    M["teak_wood"] = _make_wood_mat("LC_Teak_Wood", "#8C5A34", "#683F22", roughness=0.44, coat=0.15)
    M["marble_white"] = _make_marble_mat("LC_Marble_White", pal["marble_white"], "#B0ADA6", roughness=0.14)
    M["marble_emerald"] = _make_marble_mat("LC_Marble_Emerald", "#154D3D", "#2E735E", roughness=0.16)
    M["brass"] = mats.pbr("LC_Brass", color=pal["brass"], roughness=0.20, metallic=0.96)
    M["brass_antique"] = mats.pbr("LC_Brass_Antique", color="#A8823A", roughness=0.32, metallic=0.92)
    M["chrome"] = mats.pbr("LC_Chrome", color=pal["chrome"], roughness=0.12, metallic=0.96)
    M["espresso_steel"] = mats.pbr("LC_Espresso_Steel", color="#7F8890", roughness=0.22, metallic=0.92)
    M["velvet_emerald"] = _make_procedural_noise_mat(
        "LC_Velvet_Emerald", pal["velvet_emerald"], "#0B3528",
        roughness=0.82, specular=0.12, noise_scale=110.0, bump_strength=0.09,
    )
    M["leather_cognac"] = _make_procedural_noise_mat(
        "LC_Leather_Cognac", "#7A4526", "#5D3219", roughness=0.44, specular=0.32, noise_scale=70.0, bump_strength=0.10,
    )
    M["rattan_honey"] = _make_rattan_weave_mat("LC_Rattan_Honey", pal["rattan_honey"], "#865728")
    M["cream_chair"] = mats.pbr("LC_Cream_Chair", color="#EAE5DA", roughness=0.38, coat=0.15)
    M["porcelain_white"] = mats.pbr("LC_Porcelain_White", color="#F8F7F4", roughness=0.10, coat=0.65)
    M["coffee_dark"] = mats.pbr("LC_Coffee_Dark", color="#2B160B", roughness=0.08, coat=0.7)
    M["glass_clear"] = mats.pbr(
        "LC_Glass_Clear", color="#EEF6F8", roughness=0.03, transmission=0.90, ior=1.52, alpha=0.25, role="glass",
    )
    M["bottle_green"] = mats.pbr("LC_Bottle_Green", color="#1C5A34", roughness=0.08, coat=0.85, specular=0.65)
    M["bottle_amber"] = mats.pbr("LC_Bottle_Amber", color="#9C5316", roughness=0.08, coat=0.85, specular=0.65)
    M["bottle_ruby"] = mats.pbr("LC_Bottle_Ruby", color="#8A1C28", roughness=0.08, coat=0.85, specular=0.65)
    M["bottle_cobalt"] = mats.pbr("LC_Bottle_Cobalt", color="#1A428A", roughness=0.08, coat=0.85, specular=0.65)
    M["host_charcoal"] = mats.pbr("LC_Host_Charcoal", color=pal["host_charcoal"], roughness=0.45, metallic=0.15)
    M["mat_board_cream"] = mats.pbr("LC_MatBoard_Cream", color="#F2EDE2", roughness=0.82, specular=0.10)
    M["linen_napkin"] = mats.pbr("LC_Linen_Napkin", color="#F5F2EA", roughness=0.86, specular=0.08)

    # Warm emissive lighting fixtures
    M["opal_globe_warm"] = mats.pbr(
        "LC_Opal_Globe_Warm", color="#FFF4DF", roughness=0.16,
        emission="#FFD89B", emission_strength=4.2, role="neon",
    )
    M["led_cove_warm"] = mats.pbr(
        "LC_LED_Cove_Warm", color="#FFE6BA", roughness=0.2,
        emission="#FFCB7E", emission_strength=5.0, role="neon",
    )

    # Planters & Realistic 3D Botanicals
    M["terracotta"] = _make_procedural_noise_mat(
        "LC_Terracotta", pal["terracotta"], "#8C452B", roughness=0.74, specular=0.18, noise_scale=24.0, bump_strength=0.16,
    )
    M["stone_planter"] = _make_procedural_noise_mat(
        "LC_Stone_Planter", pal["stone_planter"], "#B8B1A2", roughness=0.78, specular=0.18, noise_scale=20.0, bump_strength=0.18,
    )
    M["soil_dark"] = _make_procedural_noise_mat(
        "LC_Soil_Dark", "#32241A", "#221811", roughness=0.94, specular=0.06, noise_scale=65.0, bump_strength=0.35,
    )
    M["palm_trunk"] = _make_procedural_noise_mat(
        "LC_Palm_Trunk", pal["palm_trunk"], "#4E4237", roughness=0.88, specular=0.10, noise_scale=30.0, bump_strength=0.32,
    )
    M["tree_bark"] = _make_procedural_noise_mat(
        "LC_Tree_Bark", "#5A4B3E", "#3E3228", roughness=0.90, specular=0.10, noise_scale=36.0, bump_strength=0.34,
    )
    M["palm_frond"] = _make_procedural_noise_mat(
        "LC_Palm_Frond", pal["foliage_mid"], pal["foliage_bright"],
        roughness=0.52, specular=0.22, noise_scale=20.0, bump_strength=0.12,
    )
    M["foliage_dark"] = _make_procedural_noise_mat(
        "LC_Foliage_Dark", pal["foliage_dark"], "#1B3A18",
        roughness=0.46, specular=0.26, noise_scale=28.0, bump_strength=0.10,
    )
    M["foliage_mid"] = _make_procedural_noise_mat(
        "LC_Foliage_Mid", pal["foliage_mid"], pal["foliage_bright"],
        roughness=0.48, specular=0.24, noise_scale=24.0, bump_strength=0.10,
    )
    M["bougainvillea"] = _make_procedural_noise_mat(
        "LC_Bougainvillea", pal["bougainvillea_a"], pal["bougainvillea_b"],
        roughness=0.64, specular=0.14, noise_scale=42.0, bump_strength=0.08,
    )
    M["coconut_husk"] = _make_procedural_noise_mat(
        "LC_Coconut_Husk", "#586A2A", "#6F532A", roughness=0.62, specular=0.22, noise_scale=22.0, bump_strength=0.14,
    )

    return M
