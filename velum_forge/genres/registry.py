"""Declarative Category -> Subcategory Engineering Methodology Registry (`velum_forge.genres.registry`).

Provides reusable engineering contracts (proportion grammars, construction rules, anti-pattern
banlists, active QA profiles/audits, macro camera recipes, post-export verifiers, and scale
contracts) across all 8 core 3D categories and 36 subcategories — never copy-paste templates.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

KIND_ALIASES: dict[str, str] = {
    "arch": "building",
    "boat": "vehicle",
    "fish": "organic",
    "texture": "retexture",
    "engrave": "retexture",
    "uv_texture": "retexture",
    "resurface": "retexture",
    "firearm": "weapon",
    "gun": "weapon",
    "smg": "weapon",
    "rifle": "weapon",
    "pistol": "weapon",
    "shotgun": "weapon",
    "carbine": "weapon",
    "blaster": "weapon",
    "melee": "weapon",
}

SUBCATEGORY_ALIASES: dict[str, dict[str, str]] = {
    "building": {
        "retail": "commercial_retail",
        "store": "commercial_retail",
        "supermarket": "commercial_retail",
        "shop": "commercial_retail",
        "cafe": "hospitality_cafe",
        "bistro": "hospitality_cafe",
        "restaurant": "hospitality_cafe",
        "hospitality": "hospitality_cafe",
        "garage": "industrial_bay",
        "warehouse": "industrial_bay",
        "industrial": "industrial_bay",
        "bay": "industrial_bay",
        "monument": "civic_monument",
        "memorial": "civic_monument",
        "civic": "civic_monument",
        "house": "residential",
        "home": "residential",
    },
    "ugc": {
        "cap": "hat",
        "helmet": "hat",
        "headwear": "hat",
        "crown": "hat",
        "wig": "hair",
        "glasses": "face",
        "mask": "face",
        "collar": "neck",
        "scarf": "neck",
        "pauldron": "shoulder",
        "cape": "back",
        "backpack": "back",
        "wings": "back",
        "belt": "waist",
    },
    "prop": {
        "appliance": "appliance_equipment",
        "equipment": "appliance_equipment",
        "packaging": "retail_packaging",
        "product": "retail_packaging",
        "signage": "signage_art",
        "art": "signage_art",
        "lighting": "lighting_fixture",
        "lamp": "lighting_fixture",
    },
    "cad": {
        "hardware": "mechanical_hardware",
        "mechanical": "mechanical_hardware",
        "automotive": "automotive_parts",
        "auto": "automotive_parts",
        "precision": "precision_instruments",
        "instrument": "precision_instruments",
    },
    "vehicle": {
        "boat": "marine_boat",
        "marine": "marine_boat",
        "car": "ground_vehicle",
        "truck": "ground_vehicle",
        "plane": "aircraft",
        "helicopter": "aircraft",
    },
    "organic": {
        "fish": "fish_marine",
        "marine": "fish_marine",
        "creature": "creature_animal",
        "animal": "creature_animal",
        "botanical": "botanical_hero",
        "plant": "botanical_hero",
        "tree": "botanical_hero",
    },
    "retexture": {
        "monument": "stone_engraving",
        "memorial": "stone_engraving",
        "plaque": "stone_engraving",
        "carving": "stone_engraving",
        "engrave": "stone_engraving",
        "granite": "stone_engraving",
        "stone": "stone_engraving",
        "decal": "painted_decal",
        "signage": "painted_decal",
        "label": "painted_decal",
        "livery": "painted_decal",
        "graphics": "painted_decal",
        "print": "painted_decal",
        "sculpt": "sculpt_bake",
        "highpoly": "sculpt_bake",
        "highpoly_bake": "sculpt_bake",
        "rock_bake": "sculpt_bake",
        "relief": "sculpt_bake",
        "normal_bake": "sculpt_bake",
        "resurface": "pbr_resurface",
        "material": "pbr_resurface",
        "reuv": "pbr_resurface",
        "reunwrap": "pbr_resurface",
        "lookdev": "pbr_resurface",
    },
    "weapon": {
        "smg": "smg_pdw",
        "pdw": "smg_pdw",
        "submachine": "smg_pdw",
        "submachine_gun": "smg_pdw",
        "cmp9": "smg_pdw",
        "mp5": "smg_pdw",
        "mp7": "smg_pdw",
        "mpx": "smg_pdw",
        "rifle": "rifle_carbine",
        "carbine": "rifle_carbine",
        "assault_rifle": "rifle_carbine",
        "ar15": "rifle_carbine",
        "m4": "rifle_carbine",
        "ak": "rifle_carbine",
        "dmr": "rifle_carbine",
        "sniper": "rifle_carbine",
        "pistol": "pistol_handgun",
        "handgun": "pistol_handgun",
        "sidearm": "pistol_handgun",
        "revolver": "pistol_handgun",
        "glock": "pistol_handgun",
        "shotgun": "shotgun_heavy",
        "lmg": "shotgun_heavy",
        "heavy": "shotgun_heavy",
        "launcher": "shotgun_heavy",
        "melee": "melee_blade",
        "sword": "melee_blade",
        "knife": "melee_blade",
        "blade": "melee_blade",
        "dagger": "melee_blade",
        "axe": "melee_blade",
    },
}


@dataclass(frozen=True)
class GenreMethodology:
    """Declarative engineering methodology contract for a `(kind, subcategory)` pair."""

    kind: str
    subcategory: str
    label: str
    description: str
    proportion_grammar: dict[str, str]
    construction_rules: tuple[str, ...]
    anti_pattern_banlist: tuple[str, ...]
    recommended_skills: tuple[str, ...]
    qa_profile: str
    enabled_audits: tuple[str, ...]
    macro_camera_recipe: tuple[str, ...]
    post_export_verifiers: tuple[str, ...]
    scale_export_contract: dict[str, Any]
    default_max_tris: int
    default_bake_res: int
    default_length_m: float = 1.0
    default_subcategories_keywords: tuple[str, ...] = field(default=(), repr=False)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("default_subcategories_keywords", None)
        return d


def canonical_kind(kind: str | None) -> str:
    """Normalize legacy kind aliases (`arch`->`building`, `boat`->`vehicle`, `fish`->`organic`)."""
    raw = str(kind or "prop").strip().lower()
    return KIND_ALIASES.get(raw, raw)


# ---------------------------------------------------------------------------
# Shared Rule Fragments (Composed Declaratively Across Subcategories)
# ---------------------------------------------------------------------------
_ARCH_COMMON_RULES: tuple[str, ...] = (
    "Construct monolithic welded walls and stepped parapets via vflib.arch.Footprint2D + WallShellBuilder (plus add_cross_wall + build_welded/weld_wall_solids for interior bulkheads and partitions).",
    "Carve every doorway, window, storefront, and louver aperture with real through-wall OpeningRecord cutouts; seat monolithic single-island pure-quad frames via _emit_cell_grid_bmesh (add_window_assembly, add_curtain_wall, add_portal_frame).",
    "Keep every glass pane on a separate *_Glass mesh object (sc_role='glass', separate_glass=True) — NEVER mix transparent glass and opaque frame materials on the same mesh.",
    "Use vflib.doors.build_hinged_door_assembly for hinged doors and vflib.doors.build_sectional_bay_door for rigged/animated overhead bay doors (preserving Armature + vertex groups through baking & FBX/GLB export).",
    "Use closed-loop s=0 mitered plinths (add_plinth margin=None tucking behind door casings), parapet coping (build_parapet_coping), and wall-aligned tile shaders (vflib.mats.wall_subway_tile / make_wall_aligned_coords).",
    "Keep every light/lamp bulb or emissive lens as a separate mesh object (sc_role='neon', vf_is_bulb=True) flush-mounted against ceiling/wall datums with zero clipping.",
    "Apply vflib.geo.apply_smooth_rounded_shading (0 sharp_edge, Shade Smooth, non-destructive VF_EdgeSplit -> VF_WeightedNormal) across ALL props, furniture, fixtures, and architectural trims, and unwrap curved upholstery/wood with continuous cylindrical/parametric UVs (zero per-face UV-seam faceting).",
    "Match concentric floor, ceiling, soffit, and canopy ring segment counts seamlessly (zero crescent chordal holes), resolve coplanar fascia/slab overlaps via vflib.arch.resolve_coplanar_zfighting_faces / build_welded_opening_fascia_bmesh, and flush-miter baseboards, cornices, and jambs against pilasters/walls (zero protruding nubs or daylight slits).",
)

_ARCH_COMMON_BANLIST: tuple[str, ...] = (
    "NEVER stack +/-4 mm offset boxes for walls, frames, vents, or parapets (box-stacking).",
    "NEVER paste backdoors onto solid walls without a real OpeningRecord through-wall cutout.",
    "NEVER mix SM_Glass_* / Alpha < 0.9 with opaque frame materials on the same mesh object.",
    "NEVER merge movable furniture or swinging door leaves into structural walls or windows.",
    "NEVER add trees, planters, roads, curbs, aprons, LOD1-LOD3, or palette variants unless explicitly opted in.",
    "NEVER stock retail/commercial rooms with Parisian bistro chairs/tables or untextured basic-shape cubes/cylinders.",
    "NEVER stamp sharp_edge marks on props/furniture/assets, ship primitive placeholder cubes on Iter 1, leave open stairwell bulkhead holes or coplanar fascia z-fighting, or leave protruding brass nubs / short cornices / jamb daylight gaps.",
)

_UNIVERSAL_TOPO_AUDITS: tuple[str, ...] = (
    "intra-mesh-clipping-audit",
    "elongated-face-audit",
    "starburst-fan-audit",
    "shell-rim-alignment-audit",
    "shading-modifier-hygiene-audit",
    "first-try-craft-realism-audit",
)

_ARCH_COMMON_AUDITS: tuple[str, ...] = (
    *_UNIVERSAL_TOPO_AUDITS,
    "frame-audit",
    "glass-separation-audit",
    "wall-continuity",
    "floor-ring-seam-audit",
    "coplanar-zfighting-and-hole-audit",
    "arch-trim-alignment-audit",
    "mating-profile-continuity",
    "redundant-loop-audit",
    "corner-fillet-audit",
    "boss-overhang-audit",
    "control-clipping-audit",
    "pairwise-clipping",
    "window-audit",
    "door-audit",
    "sectional-door-audit",
    "trim-clearance-audit",
    "site-ground-audit",
    "cad-sharp-creases",
    "pipe-lamp-audit",
    "lighting-fixtures",
    "prop-craft-audit",
    "shader-mapping-audit",
    "window-obstruction-audit",
    "island-normal-uv-audit",
    "plumbing-fixture-audit",
    "uv-budget-audit",
    "detail-consistency",
    "z-fighting",
)

_ARCH_COMMON_MACROS: tuple[str, ...] = (
    "All 4 full-frame exterior elevations (FRONT +Y, BACK -Y [MANDATORY], LEFT -X, RIGHT +X)",
    "Exterior & interior close-ups of every hinged door (including [REAR] doors)",
    "Sectional bay door 3-frame animation strip (t=0.0, t=0.5, t=1.0) when bay doors exist",
    "MACRO: WINDOW-WALL JAMB SEAMS & MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION",
    "12-slot Wireframe/Clay Seam Macros (contact_sheet_seam_macros.png: balustrade, stair, floor & ceiling ring wires, chair underside, beam ends, tableware, sill/plaque, stairwell fascia, pilaster/trim/jamb corner & hero prop smooth shading macro)",
    "Section 5 close-up macros (15-50 cm) of stocked props, signage, fixtures & hardware",
)

_ARCH_SCALE_CONTRACT: dict[str, Any] = {
    "authoring_unit": "1:1 m (+Y forward, +Z up)",
    "blend_scale_factor": 4.0,
    "blend_workspaces": 11,
    "roblox_studs_per_meter": 4.0,
    "export_formats": ["blend", "glb", "fbx", "studio_setup.luau"],
}

_UGC_COMMON_RULES: tuple[str, ...] = (
    "Author & QA strictly in 1:1 m real physical meters (NEVER apply ARCH_SCALE = 4.0x); export_roblox_ugc converts to 3.5714 studs/m (1 stud = 0.28 m).",
    "Allocate triangles within 1,200-3,800 tris (hard cap <= 4,000 tris) to smooth primary silhouette curves and bevels.",
    "Enforce single watertight exported mesh (1 Handle mesh, 0 boundary/non-manifold edges, 0 ngons), 1 material slot, and 1 UVMap in [0, 1].",
    "Model real physical wall thickness (>= 2.5 mm) and hollow avatar fit cavity via vflib.ugc primitives (zero single-sided paper planes).",
    "Keep < 2 mm relief details (embroidery, crests, stitching, rivets) strictly texture-only on a hero-weighted 1024x1024 SurfaceAppearance atlas (8-10 px/mm) instead of 3D Z-fighting decals.",
    "Use planar (X, Y) UVs on flat horizontal caps (zero polar-fan starbursts) and isotropic cylindrical strip UVs on bands/piping, keeping visible UV coverage >= 45%.",
    "Mount canonical case-sensitive Attachment empty via vflib.ugc.add_ugc_attachment and verify zero R15/Rthro avatar head/torso clipping and legal bounding-box cage compliance.",
)

_UGC_COMMON_BANLIST: tuple[str, ...] = (
    "NEVER exceed 4,000 triangles or split into multiple Handle MeshParts.",
    "NEVER apply ARCH_SCALE = 4.0x to UGC assets.",
    "NEVER model 3D embossed badges/emblems < 2 mm proud over curved crowns (causes Z-fighting & tri bloat).",
    "NEVER use polar-fan UVs on flat circular caps or uv.pack_islands strip collapse (< 45% UV coverage).",
    "NEVER ship single-sided zero-thickness shells or clip through the R15 Classic / Rthro Normal avatar dummy.",
)

_UGC_COMMON_AUDITS: tuple[str, ...] = (
    *_UNIVERSAL_TOPO_AUDITS,
    "roblox-ugc",
    "ugc-bounds-cage",
    "ugc-avatar-fit",
    "uv-budget-audit",
    "island-normal-uv-audit",
    "z-fighting",
    "ref-audit",
)

_UGC_COMMON_MACROS: tuple[str, ...] = (
    "contact_sheet_ugc_audit.png: 6-view isolated + wireframe",
    "R15 Classic dummy fit overlay (1.20x1.20x1.20 stud head / torso)",
    "Rthro Normal dummy fit overlay + translucent legal bounds cage",
    "Underside / inner cavity close-up + 15 cm crown/trim/emblem macro",
    "4-Panel Quantitative Ref Diff (ref_comparison.png) + paired crop_audit.png",
)

_UGC_SCALE_CONTRACT: dict[str, Any] = {
    "authoring_unit": "1:1 m (+Y forward, +Z up, NO ARCH_SCALE)",
    "blend_scale_factor": 1.0,
    "roblox_studs_per_meter": 1.0 / 0.28,
    "export_formats": ["blend", "fbx", "glb", "ugc_manifest.json", "studio_setup.luau"],
}

_RETEXTURE_COMMON_RULES: tuple[str, ...] = (
    "Work directly inside the existing source `.blend` via `vforge run <script.py> --blend <source.blend>` wrapped in `vflib.retexture.preserve_source_blend_context()` — NEVER call `reset_scene_with_project_layout()`, delete sibling objects/collections, or alter project workspaces, render settings, color management, or unit scale!",
    "Resolve the target mesh via `vflib.retexture.resolve_target_object(object_name)` (explicit `--object` or active/selected MESH) and preserve its exact original world location, rotation, scale, collection membership, and clean low-poly topology.",
    "Check `vflib.retexture.detect_newer_blender_autosave(blend_path)` before saving in-place, and save via `vflib.retexture.save_source_blend_safely(..., in_place=True, backup=True)` so an automatic timestamped `.pre_retexture_*.blend` safety backup is always created.",
    "Unwrap zero-stretch seam-bordered conformal `ANGLE_BASED` UVs via `vflib.retexture.unwrap_conformal_by_regions(...)` with hero-weighted upright `+U/+V` allocation for plaques/decals/engravings.",
    "Isolate sibling scene geometry during Selected-to-Active Cycles GPU (`OPTIX`) 2x-supersampled baking using a watertight position-grouped averaged-normal cage (`vflib.retexture.build_averaged_normal_bake_cage`) to eliminate 90-degree corner ray-miss stripes and false AO.",
    "Wire the final single Substance3d-style Principled BSDF material (`BaseColor` sRGB, `Normal` OpenGL, `Displacement`, `Roughness`, `Metallic`, plus 16-bit `Height`, `AO`, `ORM`) via `vflib.retexture.wire_substance_pbr_material(...)` and drop auxiliary `GraphicUV` layers.",
)

_RETEXTURE_COMMON_BANLIST: tuple[str, ...] = (
    "NEVER call `core.reset_scene_with_project_layout()` or delete scenes/workspaces/sibling objects when retexturing an existing `.blend`.",
    "NEVER alter the source project's unit settings, render engine, color management, or the target object's world transform.",
    "NEVER use raw binary photo-thresholding for engraved line art or decals (creates broken dotted/pixelated artifacts — use 1:1 Dijkstra ridge-snapped continuous vector tracing via `vflib.retexture.trace_ridge_curve`).",
    "NEVER bake soft blurry Cycles `ShaderNodeBump` as the sole normal for fine carved typography — inject Substance Painter-parity Scharr/Sobel V-carve normals (`gain=19.0`, RNM-blended) + full `0.557 -> 0.000` displacement plunge via `vflib.retexture.inject_substance_engraving_maps`.",
    "NEVER use naive planar projection + Laplacian relax on 3D rock/side walls (causes corner UV stretching).",
    "NEVER leave underside/bottom/rear faces with a flat untextured solid color placeholder — EVERY surface zone (including bottom bases) MUST receive real textured PBR grain/bump verified by `audit_no_flat_untextured_regions` AND a bottom/underside render!",
    "NEVER invoke raw `blender.exe` / `blender -b` directly — always run via `vforge run ... --blend <source.blend>`.",
)

_RETEXTURE_COMMON_AUDITS: tuple[str, ...] = (
    *_UNIVERSAL_TOPO_AUDITS,
    "uv-budget-audit",
    "island-normal-uv-audit",
    "ref-audit",
)

_RETEXTURE_COMMON_MACROS: tuple[str, ...] = (
    "6-panel baked verification sheet (Real Close-Up vs Baked Front, Hero Close-Up Macro, Real 3/4 vs Baked 3/4, Surface Relief Macro) + dedicated Bottom/Underside verification render",
    "3-tile macro-zoom red-overlay trace verification (`verify_macro_left/center/right.png`) locking 1:1 (< 0.5 px) before baking",
    "Normal + Displacement side-by-side macro verification confirming full [0..255] OpenGL tangent V-bevels and [0..142] height plunge",
)

_RETEXTURE_SCALE_CONTRACT: dict[str, Any] = {
    "authoring_unit": "PRESERVE SOURCE .blend EXACTLY (units, scale, workspaces, scenes, render settings untouched)",
    "blend_scale_factor": 1.0,
    "in_place_source_blend": True,
    "export_formats": ["source_blend_in_place", "BaseColor.png", "Normal.png", "Displacement.png", "Height_16bit.png", "Roughness.png", "Metallic.png", "AO.png", "ORM.png"],
}


def _retexture_entry(
    subcategory: str,
    label: str,
    description: str,
    proportion_grammar: dict[str, str],
    extra_rules: tuple[str, ...],
    extra_banlist: tuple[str, ...] = (),
    *,
    default_bake_res: int = 1024,
    keywords: tuple[str, ...] = (),
) -> GenreMethodology:
    return GenreMethodology(
        kind="retexture",
        subcategory=subcategory,
        label=label,
        description=description,
        proportion_grammar=proportion_grammar,
        construction_rules=_RETEXTURE_COMMON_RULES + extra_rules,
        anti_pattern_banlist=_RETEXTURE_COMMON_BANLIST + extra_banlist,
        recommended_skills=("velum-in-place-retexture", "velum-pbr-bake-lods", "velum-3d-workflow"),
        qa_profile="game",
        enabled_audits=_RETEXTURE_COMMON_AUDITS,
        macro_camera_recipe=_RETEXTURE_COMMON_MACROS,
        post_export_verifiers=(
            "Source .blend context check (exact original scenes, workspaces, render engine, units, sibling objects & target transform preserved)",
            "Texture map check (BaseColor sRGB, Normal OpenGL R/G [0..255], Displacement [0..142+], 16-bit Height, Roughness, Metallic, AO, ORM)",
            "Visual close-up sheet + 1:1 macro red-overlay lock verification",
        ),
        scale_export_contract=dict(_RETEXTURE_SCALE_CONTRACT),
        default_max_tris=300000,
        default_bake_res=default_bake_res,
        default_length_m=1.0,
        default_subcategories_keywords=keywords,
    )


def _arch_entry(
    subcategory: str,
    label: str,
    description: str,
    proportion_grammar: dict[str, str],
    extra_rules: tuple[str, ...],
    extra_banlist: tuple[str, ...] = (),
    *,
    default_length_m: float = 16.0,
    keywords: tuple[str, ...] = (),
) -> GenreMethodology:
    return GenreMethodology(
        kind="building",
        subcategory=subcategory,
        label=label,
        description=description,
        proportion_grammar=proportion_grammar,
        construction_rules=_ARCH_COMMON_RULES + extra_rules,
        anti_pattern_banlist=_ARCH_COMMON_BANLIST + extra_banlist,
        recommended_skills=("velum-3d-workflow", "velum-architecture-environments", "velum-pbr-bake-lods"),
        qa_profile="game",
        enabled_audits=_ARCH_COMMON_AUDITS,
        macro_camera_recipe=_ARCH_COMMON_MACROS,
        post_export_verifiers=(
            "audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, non_manifold=0, 0 mixed glass)",
            "11 Project Americas workspaces + vf_scene_scale=4.0 in .blend",
            "1:1 m GLB world bbox check + Roblox FBX/GLB Armature/Animation round-trip",
        ),
        scale_export_contract=dict(_ARCH_SCALE_CONTRACT),
        default_max_tris=300000,
        default_bake_res=2048,
        default_length_m=default_length_m,
        default_subcategories_keywords=keywords,
    )


def _ugc_entry(
    subcategory: str,
    label: str,
    attachment_names: str,
    bounds_hint: str,
    proportion_grammar: dict[str, str],
    extra_rules: tuple[str, ...],
    *,
    default_length_m: float = 0.35,
    keywords: tuple[str, ...] = (),
) -> GenreMethodology:
    return GenreMethodology(
        kind="ugc",
        subcategory=subcategory,
        label=label,
        description=f"Roblox Marketplace rigid UGC accessory ({subcategory}); Attachment: {attachment_names}; Bounds: {bounds_hint}.",
        proportion_grammar=proportion_grammar,
        construction_rules=_UGC_COMMON_RULES + extra_rules,
        anti_pattern_banlist=_UGC_COMMON_BANLIST,
        recommended_skills=("velum-3d-workflow", "velum-ugc-accessories", "velum-pbr-bake-lods"),
        qa_profile="roblox-ugc",
        enabled_audits=_UGC_COMMON_AUDITS,
        macro_camera_recipe=_UGC_COMMON_MACROS,
        post_export_verifiers=(
            "audit_ugc_compliance_and_fit (<=4000 tris, 1 watertight Handle, bounds cage, R15/Rthro fit)",
            "audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, 1 mat, 1 UV, 3.5714 studs/m Accessory Luau)",
        ),
        scale_export_contract=dict(_UGC_SCALE_CONTRACT, attachment_names=attachment_names, bounds_studs=bounds_hint),
        default_max_tris=4000,
        default_bake_res=1024,
        default_length_m=default_length_m,
        default_subcategories_keywords=keywords,
    )


def _weapon_entry(
    sub: str,
    label: str,
    desc: str,
    grammar: dict[str, str],
    extra_rules: tuple[str, ...],
    extra_bans: tuple[str, ...] = (),
    *,
    default_length_m: float = 0.72,
    default_max_tris: int = 45000,
    keywords: tuple[str, ...] = (),
) -> GenreMethodology:
    return GenreMethodology(
        kind="weapon",
        subcategory=sub,
        label=label,
        description=desc,
        proportion_grammar=grammar,
        construction_rules=(
            "Stage 0 Mandatory Per-Part Forensics & Quantitative Coordinate Scan: Run `vforge analyze-ref <dir> --kind weapon` to generate Normal-First maps (`references/depth_normal/`), calibrated millimeter silhouette stations (`extract_calibrated_profile_table`), quantitative 3D bevel slope degrees (`upper_bevel_deg`/`lower_bevel_deg`), individual RGB|Normal feature cards (`references/parts/`), and the Cross-Reference Variant Option Matrix BEFORE writing line 1 of geometry.",
            "Reconcile cross-reference differences explicitly in `asset_spec.json` (`role`, `loadout_parts`, `part_offsets`): create distinct selectable modular options when references depict different optics, handguards, uppers, magazines, or stocks — NEVER average two variants or horizontally squish geometry to fit a different variant photo!",
            "Author sculpted chamfered chassis/receivers as ONE monolithic continuous shared-vertex shell (`add_quad_sculpted_milled_shell_y` combining double-chamfer crowns/skirts WITH locally terminated CNC pockets/chevrons/cutouts and sealed front/rear bulkheads) and terminate rigid hard-surface feature loops locally (`emit_local_density_transition` `3->1`/`4->2`/`3->2`/`2->1`, `dissolve_redundant_coplanar_loops`, clean flat-face transition tris `min_angle >= 15 deg`, `aspect <= 8`) while keeping organic grips/buttpads strict all-quad — ZERO stacked disconnected roof/wall/skirt slabs, ZERO Booleans, ZERO stray internal cubes, ZERO Delaunay Steiner poles (`valence >= 9`), ZERO needle slivers.",
            "Enforce uniform cutout corner fillets (`consistent_rounded_cutout_2d` for rounded ports, Magpul M-LOK, and true VLTOR KeyMod + `offset_closed_poly_2d` concentric bezels), strict boss-to-host containment (`clamp_boss_radius_to_host_face` on stock adapters, castle nuts & gusset ribs), monolithic zero-gap integral trigger guard junctions (`snap_verts_to_bmesh_surface`), and anatomical bilateral pistol-grip concave thumb/index side dents (`add_quad_ergonomic_grip`).",
            "Separate EVERY articulated firearm control into its own pivot-centered riggable mesh (`*_Trigger` via `add_quad_curved_trigger`, `*_SafetySelector` via `add_quad_safety_selector`, `*_BoltCatch`, `*_MagRelease`, `*_TakedownPins` with `vf_has_mechanical_pivot=True` / `vf_through_axle=True`) — NEVER merge controls into a single `*_Controls` blob or punch non-axle bars through hollow receiver walls!",
            "Phase-lock continuous split linear features (e.g. Upper Receiver -> Handguard top MIL-STD-1913 rails) using ONE global `phase_origin_y` (`compute_split_rail_phase_origin`) with exact `0.0000 mm` outer contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`, `<= 0.6 mm` step) + `1.2-2.0 mm` recessed conical internal end-caps + internal interlocking backing — verified by `mating-profile-continuity`, `seam-light-leak-audit`, and assembled Light-Gray Clay + Backlit Seam macros!",
            "Keep EVERY modular attachment (barrel, suppressor, muzzle brake, handguard, optic, flip-up sights, stock, pistol grip, foregrip, magazine, charging handle, separate controls) as its own separate watertight Mesh object (`<= 20,000` tris/MeshPart) mounted on canonical `SOCKET_*` anchors with mid-lug Picatinny slot phase alignment (`compute_midlug_y`) and `0.000 mm` air gaps.",
            "Keep optical scope/red-dot lenses as separate `*_Glass` meshes (`sc_role='glass'`) — NEVER merge glass lenses with opaque aluminum or polymer housings.",
            "Author & save at strict `1:1 m` real-world scale (`blend_scale_factor = 1.0`, NEVER `ARCH_SCALE 4.0x`), verify against real photos strictly in perspective (`vforge qa` + 6-tile `contact_sheet_topology.png` assembled clay seam macros + `qa_contact_normal_audit.png`), export archival CAD `.step`/`.stl` when requested, and generate a matched Roblox Studio perspective verification rig via `velum_forge.roblox_verify`.",
            *extra_rules,
        ),
        anti_pattern_banlist=(
            "NEVER model grips, stocks, shrouds, or optics by stacking raw un-beveled primitive boxes, disconnected roof/wall/skirt slabs, or triangulated Boolean soups.",
            "NEVER spam full-perimeter coplanar loops across flat roofs/bevels/flanks (`redundant-loop-audit`), leave chopped uneven cutout corner fillets (`corner-fillet-audit`), overhang circular bosses/gusset ribs past planar host faces (`boss-overhang-audit`), leave open receiver end-caps or stray internal cubes (`control-clipping-audit`), or merge `Trigger`/`SafetySelector`/`BoltCatch`/`MagRelease` into a single `*_Controls` blob (`weapon-rig-separation-audit`).",
            "NEVER introduce an outer width/height step (`> 0.6 mm`) or broken rail spine notch (`> 1.5 mm`) across a continuous split assembly seam (Upper->Handguard).",
            "NEVER trade crisp mechanical micro-detail (milled pockets, bolt catch, trigger guard, rollmarks) for macro roundness, or vice versa — build BOTH simultaneously and guard against regression via `compute_iteration_part_diff`.",
            "NEVER leave Delaunay Steiner starburst poles (`valence >= 9`), needle slivers (`< 4.5 deg`), or smooth-shading diagonal kinks (`> 38 deg`) — inspect 6-tile `contact_sheet_topology.png` (isolated + assembled seam Light-Gray Clay & Wireframe) before baking.",
            "NEVER treat real firearm photos as orthographic blueprints — real objects photographed by cameras are ALWAYS perspective.",
            "NEVER mix glass scope lenses with opaque receiver/optic materials on the same mesh, and NEVER leave rail-end Z-fighting or floating attachment gaps.",
            *extra_bans,
        ),
        recommended_skills=("velum-3d-workflow", "velum-weapons-firearms", "velum-cad-brep", "velum-pbr-bake-lods"),
        qa_profile="roblox",
        enabled_audits=(
            *_UNIVERSAL_TOPO_AUDITS,
            "topology-hygiene-audit",
            "redundant-loop-audit",
            "corner-fillet-audit",
            "boss-overhang-audit",
            "control-clipping-audit",
            "weapon-rig-separation-audit",
            "pairwise-clipping",
            "seam-light-leak-audit",
            "mating-profile-continuity",
            "seam-gap-audit",
            "detail-consistency",
            "glass-separation-audit",
            "cad-sharp-creases",
            "island-normal-uv-audit",
            "uv-budget-audit",
            "z-fighting",
            "ref-audit",
        ),
        macro_camera_recipe=(
            "6-view material + 4-view diag + Light-Gray Clay & Wireframe `contact_sheet_topology.png`",
            "15-35 cm macros: Receiver/Controls, Handguard/M-LOK/Chin-Bevel, Optic/Rail Clamp, Grip/Magwell, Stock Hinge, Muzzle/Suppressor",
            "Matched Perspective 4-Panel Ghost/Diff `ref_comparison.png` with per-ref `loadout_parts` & `part_offsets` + core-locked mm diffs",
        ),
        post_export_verifiers=(
            "audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, 0 mixed glass, topology-hygiene PASS, <=20k tris/part, 1:1 m GLB)",
            "Roblox Studio matched-perspective verification rig (`velum_forge.roblox_verify`)",
        ),
        scale_export_contract={
            "authoring_unit": "1:1 m (NEVER ARCH_SCALE 4.0x)",
            "blend_scale_factor": 1.0,
            "roblox_studs_per_meter": 3.5714,
            "max_tris_per_meshpart": 20000,
        },
        default_max_tris=default_max_tris,
        default_bake_res=2048,
        default_length_m=default_length_m,
        default_subcategories_keywords=keywords,
    )


GENRE_REGISTRY: dict[str, dict[str, GenreMethodology]] = {
    "building": {
        "commercial_retail": _arch_entry(
            "commercial_retail",
            "Commercial / Retail Storefront",
            "Retail storefronts, supermarkets, corner shops, and showrooms with glazed entries, signage, shelving/coolers, and interior merchandising.",
            {
                "frontage_width_m": "Total storefront span (+X)",
                "depth_m": "Total building depth (-Y)",
                "parapet_height_m": "Facade roof/parapet elevation above Z_SW",
                "floor_to_ceiling_m": "Clear interior soffit height (Z_CEILING_INT - Z_FLOOR_INT)",
                "storefront_glazing_ratio": "Glazed aperture width vs. total frontage",
                "plinth_height_m": "Base masonry plinth height (tucked behind door casings)",
            },
            (
                "Stock interior retail fixtures, shelving, coolers, and checkout counters strictly using sculpted/textured vflib.props builders (dedicated packaging label atlases, ZERO untextured boxes/cylinders).",
                "Align vertical tile/brick backsplashes with vflib.mats.wall_subway_tile() / make_wall_aligned_coords() and isolate small tile walls into dedicated bake sets for crisp grout lines.",
                "Ensure interior hoods, signage, and shelving never obstruct glazed storefront window apertures (window-obstruction-audit).",
            ),
            ("NEVER place cafe tables or bistro chairs in non-hospitality retail stores.",),
            default_length_m=18.0,
            keywords=("retail", "store", "shop", "market", "supermarket", "grocery", "deli", "pharmacy", "mall", "showroom", "bank"),
        ),
        "hospitality_cafe": _arch_entry(
            "hospitality_cafe",
            "Hospitality / Cafe / Restaurant",
            "Street-front cafes, bistros, lounges, and restaurants with awnings, dining seating, bars, banquettes, and warm interior/patio lighting.",
            {
                "frontage_width_m": "Total facade frontage (+X)",
                "depth_m": "Interior + terrace footprint depth (-Y)",
                "parapet_height_m": "Main roofline/parapet elevation above Z_SW",
                "floor_to_ceiling_m": "Interior dining ceiling soffit height",
                "awning_projection_m": "Storefront canopy/awning outward projection & pitch deg",
                "door_width_m": "Entry doorway clear width & double/single leaf spec",
            },
            (
                "Build hospitality seating with canonical vflib.quadflow primitives (add_parisian_bistro_chair, add_parisian_bistro_table, add_swivel_barstool, add_lounge_armchair, add_channel_tufted_banquette) keeping hypot(leg_x, leg_y) == R_seat.",
                "Build stepped 3D framed interior art (add_mitered_frame + add_uv_mapped_sign_plate) and downward-pitched storefront awnings.",
                "Stock counters/bars with sculpted textured tableware, bottles, mugs, and espresso/bar equipment via vflib.props.",
            ),
            default_length_m=16.0,
            keywords=("bistro", "cafe", "coffee", "restaurant", "diner", "bar", "bakery", "pub", "lounge", "hotel", "hospitality", "patio"),
        ),
        "industrial_bay": _arch_entry(
            "industrial_bay",
            "Industrial / Auto Bay / Warehouse",
            "Multi-bay service garages, workshops, warehouses, and loading docks with portal frames, animated sectional bay doors, HVAC, and CAD shop equipment.",
            {
                "frontage_width_m": "Total facade span (+X)",
                "depth_m": "Bay depth (-Y)",
                "parapet_height_m": "Stepped parapet / roofline heights across bays",
                "bay_door_width_m": "Sectional bay opening clear width",
                "bay_door_height_m": "Sectional bay opening clear height & overhead track clearance",
                "wall_thickness_m": "Masonry / tilt-up wall thickness",
            },
            (
                "Seat every bay portal with monolithic vflib.arch.add_portal_frame (floor-grounded sill_embed + interior_wall_inset track clearance) and animated rigid-chord vflib.doors.build_sectional_bay_door.",
                "Build rooftop HVAC units via vflib.arch.add_rooftop_hvac_unit, opaque plenum wall louver vents via add_wall_louver_vent, and pilasters via add_facade_pilasters.",
                "Calibrate hybrid build123d CAD shop tools/hardware (lifts, compressors, racks) to the active DetailTier and apply cad_bridge.apply_cad_shading_hygiene.",
            ),
            ("NEVER place residential sofas or cafe bistro sets inside industrial/automotive service bays.",),
            default_length_m=22.0,
            keywords=("garage", "bay", "auto", "workshop", "warehouse", "hangar", "industrial", "factory", "depot", "loading", "service"),
        ),
        "civic_monument": _arch_entry(
            "civic_monument",
            "Civic / Monument / Memorial",
            "Masonry cairns, civic memorials, monuments, pavilions, and heritage stone structures requiring monolithic ashlar/quarry stone fidelity and crisp plaques.",
            {
                "base_width_m": "Plinth/base footprint width (+X)",
                "base_depth_m": "Plinth/base footprint depth (-Y)",
                "total_height_m": "Apex elevation above Z=0",
                "taper_profile_ratios": "Width ratios at 0%, 25%, 50%, 75%, 100% height",
                "plaque_bbox_m": "Inscription plaque width, height & mounting elevation",
            },
            (
                "Weld multi-course masonry/stone shafts cleanly into a single watertight manifold (ZERO unjoined stacked blocks with air gaps).",
                "Verify stone cleavage/ashlar feature scale with a 1:1 material_vs_ref.png swatch pre-check BEFORE baking.",
                "Use planar (X, Y) UV projection on all top/bottom stone caps (no polar-fan pinch) and verify upright (+U/+V) UV orientation on engraved plaques.",
            ),
            (
                "NEVER use small noisy Voronoi bumps where reference shows large directional quarry cleavage or ashlar blocks.",
                "NEVER inject cafe furniture, storefront awnings, or HVAC boxes onto monuments.",
            ),
            default_length_m=4.0,
            keywords=("memorial", "cairn", "monument", "statue", "plaza", "museum", "civic", "courthouse", "shrine", "obelisk", "archway"),
        ),
        "residential": _arch_entry(
            "residential",
            "Residential / House / Villa",
            "Houses, townhouses, villas, and residential interiors with proportioned rooflines, hinged exterior/interior doors, windows, and residential furnishings.",
            {
                "frontage_width_m": "House frontage width (+X)",
                "depth_m": "Footprint depth (-Y)",
                "eave_height_m": "Wall/eave datum height above Z_SW",
                "ridge_height_m": "Roof ridge/parapet peak height",
                "story_count": "Number of floor levels & window sill/head elevations",
            },
            (
                "Proportion window sill/head datums, porch eaves, and interior room partitions via WallShellBuilder + add_cross_wall + build_welded.",
                "Use interior baseboards/wainscot (add_interior_baseboard / add_interior_wainscot) with embed_into_casing=0.008 so trim tucks cleanly behind door casings.",
            ),
            default_length_m=12.0,
            keywords=("house", "home", "villa", "cottage", "apartment", "residential", "loft", "bungalow", "condo", "townhouse"),
        ),
    },
    "ugc": {
        "hat": _ugc_entry(
            "hat",
            "UGC Hat / Cap / Helmet",
            "HatAttachment",
            "Classic 3x3x3 | Normal 3.5x3.5x3.5 | Slender 3.5x3.5x3.5 studs",
            {
                "crown_width_m": "Left-to-right crown width (1:1 m)",
                "total_length_m": "Front-to-back span including visor/brim",
                "crown_height_m": "Sweatband-to-apex height & side slope angle deg",
                "brim_projection_m": "Visor/brim forward projection & downward droop deg",
                "head_cavity_diameter_m": "Inner sweatband opening matching 1.20-stud (0.336 m) R15 head",
            },
            (
                "Check crown-to-visor plumb line and 10-slice silhouette profile against reference photo at blockout via vforge verify-ref before detailing.",
                "Keep embroidered crests, rank insignia, hatband cords, and button hardware texture-only (< 2 mm relief) on the 1024x1024 UV atlas or cleanly beveled low-tri collars.",
            ),
            default_length_m=0.32,
            keywords=("hat", "cap", "helmet", "beanie", "fedora", "crown", "beret", "shako", "visor", "cowboy", "tophat"),
        ),
        "hair": _ugc_entry(
            "hair",
            "UGC Hair / Wig",
            "HairAttachment",
            "Classic/Normal/Slender 3.5x4.5x3.5 studs (asymmetric Y-2.0/+1.5, Z-1.5/+2.0)",
            {
                "skull_cap_radius_m": "Inner cranial cap wrapping R15 1.20-stud head cleanly",
                "strand_silhouette_width_m": "Outer hair volume width (+X)",
                "back_drop_length_m": "Rear hair drop below HairAttachment (respecting Z -1.5 stud limit)",
            },
            (
                "Build layered, tapered quad-flow hair ribbons via vflib.ugc.add_layered_hair_strand_ribbon over a fitted watertight skull cap (zero stray single-sided planes).",
                "Orient hair strand UV strips isotropically along strand length (V = root-to-tip) for crisp anisotropic highlights.",
            ),
            default_length_m=0.36,
            keywords=("hair", "wig", "ponytail", "braid", "bangs", "afro", "mohawk", "curls", "locks"),
        ),
        "face": _ugc_entry(
            "face",
            "UGC Face Accessory (Glasses / Mask)",
            "FaceCenterAttachment, FaceFrontAttachment",
            "Classic 2x2x2 | Normal 2.5x2.5x2.5 | Slender 2.5x2.5x2.5 studs",
            {
                "bridge_width_m": "Nose-bridge span & temple width matching R15 face front",
                "frame_height_m": "Vertical lens/mask span",
                "temple_depth_m": "Ear-arm depth clearing R15 head sides without clipping",
            },
            (
                "Keep face frames and temples watertight with >= 2.5 mm physical thickness and clear frontal clearance from the R15 face surface.",
                "Avoid mixing transparent glass and opaque frames if single-mesh Handle requires opaque SurfaceAppearance (or use subtle specular painted lens finish).",
            ),
            default_length_m=0.20,
            keywords=("face", "glasses", "shades", "goggles", "mask", "sunglasses", "monocle", "beard", "mustache"),
        ),
        "neck": _ugc_entry(
            "neck",
            "UGC Neck Accessory (Collar / Scarf)",
            "NeckAttachment",
            "Classic 2x2x2 | Normal 2.5x2.5x2.5 | Slender 2.5x2.5x2.5 studs",
            {
                "collar_inner_radius_m": "Inner neck ring clearing R15 neck cylinder cleanly",
                "outer_drape_width_m": "Outer collar/scarf radial span",
                "drape_drop_m": "Vertical collar/pendant drop below NeckAttachment",
            },
            (
                "Wrap collar/scarf rings cleanly around NeckAttachment with >= 3 mm inner neck clearance and zero UpperTorso intersection.",
            ),
            default_length_m=0.26,
            keywords=("neck", "collar", "scarf", "tie", "bowtie", "chain", "necklace", "choker", "bandana"),
        ),
        "shoulder": _ugc_entry(
            "shoulder",
            "UGC Shoulder Accessory (Pauldron / Pet)",
            "LeftCollarAttachment, RightCollarAttachment, LeftShoulderAttachment, RightShoulderAttachment",
            "Classic 2x2x2 | Normal 2.5x2.5x2.5 | Slender 2.5x2.5x2.5 studs",
            {
                "mount_span_m": "Attachment cradle span fitting R15 shoulder/collar contour",
                "silhouette_height_m": "Vertical rise above shoulder line",
                "silhouette_depth_m": "Front-to-back depth staying within 2.5 stud cage",
            },
            (
                "Seat underside concavity cleanly onto the R15/Rthro shoulder top without floating or clipping into the head/neck envelope.",
            ),
            default_length_m=0.28,
            keywords=("shoulder", "pauldron", "epaulet", "parrot", "armor_shoulder"),
        ),
        "front": _ugc_entry(
            "front",
            "UGC Front / Chest Accessory",
            "BodyFrontAttachment",
            "Classic 2x2x2 | Normal 2.5x2.5x2.5 | Slender 2.5x2.5x2.5 studs",
            {
                "chest_width_m": "Width across UpperTorso front (+X)",
                "chest_height_m": "Vertical span on torso",
                "projection_m": "Forward standoff clearing 2x2x1 stud UpperTorso front face",
            },
            (
                "Contour chest armor/vests/straps cleanly to the R15 UpperTorso front (+Y/+Z) with straps wrapping smoothly without Z-fighting.",
            ),
            default_length_m=0.42,
            keywords=("front", "chest", "vest", "bib", "medal", "chestplate", "harness"),
        ),
        "back": _ugc_entry(
            "back",
            "UGC Back Accessory (Backpack / Wings / Cape)",
            "BodyBackAttachment",
            "Classic/Normal/Slender 5x5x5 studs (asymmetric X+/-2.5, Y-3.0/+2.0, Z+/-2.5)",
            {
                "wingspan_or_width_m": "Left-to-right width (+X, <= 5 studs)",
                "vertical_span_m": "Top-to-bottom height (+Z)",
                "back_projection_m": "Rearward depth behind BodyBackAttachment (<= 3.0 studs rear)",
            },
            (
                "Seat backpack/wing harness cleanly against BodyBackAttachment with zero UpperTorso poke-through and symmetric/clean strap wrap.",
            ),
            default_length_m=0.65,
            keywords=("back", "backpack", "wings", "cape", "sword", "quiver", "jetpack", "shield", "katana"),
        ),
        "waist": _ugc_entry(
            "waist",
            "UGC Waist Accessory (Belt / Holster / Tail)",
            "WaistCenterAttachment, WaistFrontAttachment, WaistBackAttachment",
            "Classic 3x3x3 | Normal 3.5x3.5x3.5 | Slender 3.5x3.5x3.5 studs (Z-1.5/+2.0)",
            {
                "waist_inner_width_m": "Inner belt loop clearing LowerTorso/Waist",
                "belt_height_m": "Strap vertical height & buckle width",
                "side_projection_m": "Holster/pouch/tail projection within bounds",
            },
            (
                "Build continuous curved waist belts & holsters via vflib.ugc.add_curved_strap_and_buckle with zero LowerTorso clipping.",
            ),
            default_length_m=0.45,
            keywords=("waist", "belt", "holster", "fanny", "pouch", "tail", "hip", "satchel"),
        ),
    },
    "prop": {
        "furniture": GenreMethodology(
            kind="prop",
            subcategory="furniture",
            label="Prop — Furniture & Seating",
            description="Sculpted quad-flow chairs, tables, barstools, couches, desks, and shelving with mathematically locked joinery.",
            proportion_grammar={
                "seat_height_m": "Floor-to-seat elevation (typically 0.44-0.46 m chair, 0.75 m stool)",
                "overall_width_m": "Total left-to-right span (+X)",
                "overall_depth_m": "Total front-to-back depth (+Y)",
                "overall_height_m": "Floor-to-top backrest/tabletop height (+Z)",
            },
            construction_rules=(
                "Use vflib.quadflow canonical furniture primitives (add_parisian_bistro_chair, add_parisian_bistro_table, add_swivel_barstool, add_lounge_armchair, add_channel_tufted_banquette) or Centripetal Catmull-Rom + Wang 2008 RMF tubes.",
                "Mathematically lock all leg-to-seat, rung-to-leg, and backrest flange joints (hypot(leg_x, leg_y) == R_seat; zero floating gaps).",
                "Calibrate radial segments and bevels strictly to the active DetailTier (8/16/24/32).",
            ),
            anti_pattern_banlist=(
                "NEVER build cushions or couches from raw un-lofted boxes.",
                "NEVER leave floating chair legs, disconnected footrest spokes, or faceted <min_n_eff cylinders.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-architecture-environments", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "detail-consistency", "prop-craft-audit", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + 4-view diag + Top/Bottom/Rear", "15-35 cm joinery/collar/cushion-stitch close-up macros", "4-Panel Ref Diff (when refs exist)"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, <=20k tris/part, 1:1 m GLB)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=0.85,
            default_subcategories_keywords=("chair", "table", "sofa", "couch", "stool", "bench", "desk", "shelf", "cabinet", "furniture"),
        ),
        "appliance_equipment": GenreMethodology(
            kind="prop",
            subcategory="appliance_equipment",
            label="Prop — Appliances & Equipment",
            description="Commercial coolers, ovens, espresso machines, POS terminals, digital scales, and shop machinery with separate glass doors and crisp dials.",
            proportion_grammar={
                "width_m": "Overall equipment width (+X)",
                "depth_m": "Overall equipment depth (+Y)",
                "height_m": "Overall height above datum (+Z)",
                "display_screen_or_dial_size_m": "Gauge/dial/screen panel dimensions",
            },
            construction_rules=(
                "Keep glass cooler/oven doors and viewing panes on separate *_Glass mesh objects (sc_role='glass') — NEVER mix glass and opaque frame materials on one mesh.",
                "Generate dedicated high-DPI PIL dial/screen/UI textures (e.g. generate_produce_scale_dial) and preserve GraphicUV + upright +U/+V orientation.",
                "Combine structured quad-flow chassis with tier-calibrated build123d CAD hardware (apply_cad_shading_hygiene).",
            ),
            anti_pattern_banlist=(
                "NEVER fuse glass doors with metal appliance frames.",
                "NEVER leave blank untextured dials/screens or mirrored backwards text UVs.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "detail-consistency", "glass-separation-audit", "prop-craft-audit", "cad-sharp-creases", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + 4-view diag + Top/Bottom/Rear", "15-35 cm dial/UI/hinge/handle close-ups", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (0 mixed glass, ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=1.20,
            default_subcategories_keywords=("fridge", "cooler", "freezer", "oven", "espresso", "register", "pos", "scale", "hvac", "appliance", "machine"),
        ),
        "retail_packaging": GenreMethodology(
            kind="prop",
            subcategory="retail_packaging",
            label="Prop — Retail Packaging & Consumables",
            description="Sculpted bottles, cans, handled jugs, gable cartons, standup pouches, multipacks, and slatted produce crates with printed FDA/UPC label atlases.",
            proportion_grammar={
                "container_height_m": "Base-to-cap height (+Z)",
                "body_diameter_or_width_m": "Primary container cross-section",
                "neck_and_cap_ratio": "Shoulder taper & neck/cap proportion",
                "handle_wall_clearance_m": "Exterior handle clearance (>= 0.014 m from jug wall)",
            },
            construction_rules=(
                "Use vflib.props builders (add_sculpted_beverage_bottle, add_sculpted_tin_can, add_sculpted_handled_jug, add_sculpted_gable_carton, add_sculpted_standup_pouch, add_sculpted_multipack_carrier, add_slatted_produce_crate).",
                "Generate dedicated PIL printed packaging atlases (generate_product_label_atlas / generate_deli_packaging_atlas) with upright text, UPC-A barcode, and nutrition panel.",
                "Ensure handled jugs keep >= 14 mm exterior handle-to-wall clearance and fruit/produce rest cleanly (resting_on_z=True, < 30% buried).",
            ),
            anti_pattern_banlist=(
                "NEVER use plain untextured cubes, flat constant-radius cylinders, or smooth spheres for retail products.",
                "NEVER let jug handles clip back into the container body (< 14 mm clearance) or invert +U/+V label text.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "prop-craft-audit", "island-normal-uv-audit", "uv-budget-audit", "detail-consistency", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "15 cm label legibility, cap threads & handle clearance macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, upright label UVs)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=0.30,
            default_subcategories_keywords=("bottle", "can", "jug", "carton", "pouch", "package", "cereal", "milk", "packaging", "crate", "mug"),
        ),
        "signage_art": GenreMethodology(
            kind="prop",
            subcategory="signage_art",
            label="Prop — Signage, Neon & Framed Art",
            description="Stepped 3D mitered frames, storefront blade signs, neon scripts, plaques, and menu boards with upright high-DPI artwork.",
            proportion_grammar={
                "sign_width_m": "Panel/frame width",
                "sign_height_m": "Panel/frame height",
                "frame_depth_m": "Molded bezel thickness & step inset",
            },
            construction_rules=(
                "Build frames with vflib.quadflow.add_mitered_frame + add_uv_mapped_sign_plate (zero stretched edge UVs).",
                "Keep neon lettering/tubes as separate mesh objects tagged sc_role='neon', vf_is_bulb=True.",
                "Verify upright +U/+V UV handedness so text and graphics never bake or export backwards.",
            ),
            anti_pattern_banlist=(
                "NEVER mirror signage UVs (-U) or bake emissive neon bulbs into diffuse atlases.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "uv-budget-audit", "lighting-fixtures", "island-normal-uv-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("Front & oblique 45 deg plaque/neon close-ups", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, upright signage UVs)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=1.40,
            default_subcategories_keywords=("sign", "neon", "plaque", "frame", "art", "poster", "menu", "billboard", "banner"),
        ),
        "lighting_fixture": GenreMethodology(
            kind="prop",
            subcategory="lighting_fixture",
            label="Prop — Lighting Fixtures",
            description="Pendants, sconces, chandeliers, streetlamps, and recessed downlights with separate sc_role='neon' bulbs and zero mount clipping.",
            proportion_grammar={
                "canopy_diameter_m": "Ceiling/wall mount plate span",
                "drop_height_m": "Mount plane to shade/bulb bottom",
                "shade_diameter_m": "Reflector/globe outer diameter",
            },
            construction_rules=(
                "Separate every emissive bulb/lens into its own mesh object (sc_role='neon', vf_is_bulb=True) via build_pendant_with_neon_bulb_meshes / spawn_fixture_with_neon_bulb.",
                "Mount backplates/canopies strictly flush to their wall/ceiling datum (0.000 m clipping, verified by audit_lighting_fixtures).",
            ),
            anti_pattern_banlist=(
                "NEVER merge emissive bulbs into metallic shades or housings.",
                "NEVER clip canopies above ceiling soffits or behind wall faces.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "lighting-fixtures", "pipe-lamp-audit", "detail-consistency", "island-normal-uv-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "15 cm canopy mount & bulb clearance macro"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=0.45,
            default_subcategories_keywords=("lamp", "pendant", "sconce", "chandelier", "lantern", "light", "fixture", "streetlight"),
        ),
    },
    "cad": {
        "mechanical_hardware": GenreMethodology(
            kind="cad",
            subcategory="mechanical_hardware",
            label="CAD — Mechanical Hardware & Brackets",
            description="Tier-calibrated build123d OpenCascade B-Rep brackets, hinges, valves, flanges, and fasteners exported to STEP + watertight 1:1 m GLB.",
            proportion_grammar={
                "overall_length_m": "Primary bounding span",
                "plate_thickness_m": "Structural wall/flange thickness (>= 0.002 m)",
                "bore_diameters_m": "Hole/shaft inner diameters & bolt circle pitch",
                "fillet_radius_m": "Edge fillet/chamfer radius",
            },
            construction_rules=(
                "Build in build123d calibrated strictly to active DetailTier deflection (cad_linear_deflection, cad_angular_deflection, cad_max_tris_per_prop).",
                "Enforce >= 2.0 mm clearance (MIN_STACKED_PART_CLEARANCE_M) between stacked multi-material CAD parts via check_assembly_clearances.",
                "Import into Blender via core.import_glb_meters() / cad_bridge.import_cad_glb() and apply cad_bridge.apply_cad_shading_hygiene (30 deg sharp creases + curved-strip protection + WEIGHTED_NORMAL).",
            ),
            anti_pattern_banlist=(
                "NEVER allow stacked CAD sub-parts closer than 2.0 mm (causes shadow acne/Z-fighting).",
                "NEVER flat-shade curved cylinder walls or leave star-shaped hub triangulation artifacts.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "cad-sharp-creases", "redundant-loop-audit", "corner-fillet-audit", "boss-overhang-audit", "control-clipping-audit", "detail-consistency", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "15 cm bore, chamfer & hub-shading close-ups", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, 1:1 m GLB)",),
            scale_export_contract={"authoring_unit": "1:1 m (STEP + GLB)", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=0.25,
            default_subcategories_keywords=("bracket", "hinge", "valve", "flange", "gear", "hardware", "latch", "clamp", "mechanical"),
        ),
        "automotive_parts": GenreMethodology(
            kind="cad",
            subcategory="automotive_parts",
            label="CAD — Automotive & Motorsport Parts",
            description="Drilled brake rotors, calipers, alloy wheels, manifolds, and suspension assemblies with crisp planar hub shading and bolt-pattern fidelity.",
            proportion_grammar={
                "outer_diameter_m": "Wheel/rotor outer diameter",
                "axial_width_m": "Rim/hub axial depth",
                "spoke_or_lug_count": "Exact radial count of spokes/lugs/cooling holes",
                "hub_bore_m": "Center bore & offset datum",
            },
            construction_rules=(
                "Use cad_bridge.apply_cad_shading_hygiene with planar face merging and curved cylinder protection so drilled/slotted rotors have zero radial star shading.",
                "Keep rotor hat, friction ring, and caliper separated by >= 2.0 mm clearance.",
            ),
            anti_pattern_banlist=("NEVER exceed active DetailTier cad_max_tris_per_prop or mix uncalibrated dense CAD props with blocky meshes.",),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "cad-sharp-creases", "redundant-loop-audit", "corner-fillet-audit", "boss-overhang-audit", "control-clipping-audit", "detail-consistency", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "15 cm lug/rotor-slot/spoke-fillet macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=40000,
            default_bake_res=2048,
            default_length_m=0.45,
            default_subcategories_keywords=("brake", "rotor", "caliper", "wheel", "rim", "suspension", "engine", "exhaust", "automotive", "turbo"),
        ),
        "precision_instruments": GenreMethodology(
            kind="cad",
            subcategory="precision_instruments",
            label="CAD — Precision Instruments & Optics",
            description="Cameras, optical instruments, gauges, microscopes, and watches with separate lens glass and legible engraved scales.",
            proportion_grammar={
                "chassis_w_d_h_m": "Instrument body dimensions",
                "barrel_diameter_m": "Primary lens/tube outer diameter",
                "knurl_or_dial_pitch": "Dial tick & bezel proportions",
            },
            construction_rules=(
                "Keep optical lens glass as a separate *_Glass mesh object (sc_role='glass').",
                "Author dial/scale markings via high-DPI PIL textures with upright +U/+V UV orientation.",
            ),
            anti_pattern_banlist=("NEVER fuse glass lenses with metal barrels.",),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "cad-sharp-creases", "glass-separation-audit", "redundant-loop-audit", "corner-fillet-audit", "boss-overhang-audit", "control-clipping-audit", "detail-consistency", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "15 cm lens coating & dial text macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (0 mixed glass, ZERO_UV=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=30000,
            default_bake_res=2048,
            default_length_m=0.22,
            default_subcategories_keywords=("microscope", "lens", "camera", "gauge", "dial", "watch", "instrument", "optical", "telescope"),
        ),
    },
    "vehicle": {
        "marine_boat": GenreMethodology(
            kind="vehicle",
            subcategory="marine_boat",
            label="Vehicle — Marine Boat / Vessel",
            description="Continuous lofted watercraft hulls with consoles, railings, separate windshields, navigation lights, and Roblox SEAT_* sockets.",
            proportion_grammar={
                "loa_m": "Length overall (+Y bow to stern)",
                "beam_m": "Maximum hull beam (+X)",
                "freeboard_height_m": "Keel-to-sheer & cabin/T-top height (+Z)",
                "deadrise_deg": "Hull V-bottom deadrise angle",
            },
            construction_rules=(
                "Loft continuous watertight hull surfaces with >= 1.6 mm thickness and positive signed volume.",
                "Separate windshield glass (*_Glass, sc_role='glass') and navigation light lenses (sc_role='neon') cleanly.",
                "Place canonical SEAT_* / driver socket empties and verify zero railing/console clipping.",
            ),
            anti_pattern_banlist=(
                "NEVER fuse cabin/console windshields with opaque frames.",
                "NEVER leave non-manifold hull seams or > 20k tris per Roblox MeshPart.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "glass-separation-audit", "lighting-fixtures", "detail-consistency", "cad-sharp-creases", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "Helm console, transom/outboard & bow rail macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (0 mixed glass, ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=60000,
            default_bake_res=2048,
            default_length_m=7.20,
            default_subcategories_keywords=("boat", "yacht", "rib", "skiff", "cruiser", "vessel", "ship", "kayak", "jetski", "marine"),
        ),
        "ground_vehicle": GenreMethodology(
            kind="vehicle",
            subcategory="ground_vehicle",
            label="Vehicle — Ground Vehicle (Car / Truck / Buggy)",
            description="Lofted vehicle bodywork with CAD wheels/brakes, separate windshield/window glass, separate emissive headlights/taillights, and seat sockets.",
            proportion_grammar={
                "length_m": "Bumper-to-bumper length (+Y)",
                "width_m": "Track width across fenders (+X)",
                "height_m": "Ground-to-roof height (+Z)",
                "wheelbase_m": "Front-to-rear axle spacing & wheel outer diameter",
                "ground_clearance_m": "Undercarriage height above Z=0",
            },
            construction_rules=(
                "Ground tires flush at Z = 0.000 m with wheel arches clearing tire envelopes cleanly.",
                "Separate all window/windshield panes (*_Glass) and all headlight/taillight bulbs (sc_role='neon').",
                "Use build123d CAD or tier-matched quad-flow for rims, rotors, calipers, and suspension links.",
            ),
            anti_pattern_banlist=(
                "NEVER merge glass windshields into body panels or clip tires into wheel wells.",
                "NEVER mix high-density CAD rims next to blocky 8-tri body panels.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "glass-separation-audit", "lighting-fixtures", "detail-consistency", "cad-sharp-creases", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "Wheel/caliper, grille/headlight & cabin macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (0 mixed glass, ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=120000,
            default_bake_res=2048,
            default_length_m=4.60,
            default_subcategories_keywords=("car", "truck", "van", "sedan", "suv", "motorcycle", "rover", "ground", "bus", "buggy"),
        ),
        "aircraft": GenreMethodology(
            kind="vehicle",
            subcategory="aircraft",
            label="Vehicle — Aircraft / Drone / Rotorcraft",
            description="Aerodynamic lofted fuselages, airfoils, rotors/propellers, separate canopy glass, and navigation strobes.",
            proportion_grammar={
                "fuselage_length_m": "Nose-to-tail length (+Y)",
                "wingspan_m": "Wingtip-to-wingtip span (+X)",
                "height_m": "Landing-gear-to-tail-fin height (+Z)",
                "wing_sweep_and_dihedral_deg": "Airfoil sweep & dihedral angles",
            },
            construction_rules=(
                "Maintain symmetric airfoil chord profiles and >= 1.6 mm trailing-edge thickness.",
                "Keep cockpit canopy glazing on separate *_Glass and wingtip strobes on sc_role='neon'.",
            ),
            anti_pattern_banlist=("NEVER build paper-thin zero-thickness wings or control surfaces.",),
            recommended_skills=("velum-3d-workflow", "velum-cad-brep", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "glass-separation-audit", "lighting-fixtures", "detail-consistency", "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "Cockpit canopy, landing gear & wing-root fillet macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (0 mixed glass, ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=90000,
            default_bake_res=2048,
            default_length_m=9.50,
            default_subcategories_keywords=("plane", "jet", "helicopter", "drone", "aircraft", "wing", "biplane", "uav"),
        ),
    },
    "organic": {
        "fish_marine": GenreMethodology(
            kind="organic",
            subcategory="fish_marine",
            label="Organic — Fish & Marine Species",
            description="Closed S^2 quad-flow fish/marine manifolds with biological fin thickness (>= 1.6 mm), polar jewel eyes, and socket-verified joints.",
            proportion_grammar={
                "loa_m": "Snout-to-caudal fork length (+Y)",
                "body_depth_ratio": "Max dorsal-ventral depth / LOA",
                "body_width_ratio": "Max lateral beam / LOA",
                "fin_span_ratios": "Dorsal, pectoral, pelvic & caudal fin ratios",
            },
            construction_rules=(
                "Build closed S^2 quad-flow body & fin manifolds (ensure_positive_signed_volume, >= 1.6 mm fin thickness).",
                "Verify fin-to-body socket contact with integrity.verify_socket_contact(..., forbid_medial_cross_names={'Eyes'}).",
                "Build polar jewel eyes with corneal clearcoat/gloss separation and clean cylindrical/planar UV seams.",
            ),
            anti_pattern_banlist=(
                "NEVER use zero-thickness single-sided fin planes.",
                "NEVER allow medial eye crossing or inverted signed-volume islands.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-organic-species", "velum-pbr-bake-lods"),
            qa_profile="roblox",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "island-normal-uv-audit", "detail-consistency", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "Eye/gill-plate & fin-socket seam macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, <=20k tris/part)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=20000,
            default_bake_res=2048,
            default_length_m=1.10,
            default_subcategories_keywords=("fish", "snapper", "mahi", "tuna", "shark", "whale", "dolphin", "marlin", "tarpon", "salmon"),
        ),
        "creature_animal": GenreMethodology(
            kind="organic",
            subcategory="creature_animal",
            label="Organic — Creature & Animal",
            description="Closed S^2 quad-flow quadruped/biped/avian manifolds with clean edge-loop topology, <= 4 skin weights/vertex, and anatomically grounded limbs.",
            proportion_grammar={
                "length_m": "Nose-to-tail or stance span",
                "shoulder_height_m": "Ground-to-withers/crown height (+Z)",
                "limb_proportions": "Upper/lower segment ratios & paw/hoof ground contact",
            },
            construction_rules=(
                "Maintain closed S^2 manifold topology with clean deform loops around joints and <= 4 bone weights per vertex when rigged.",
                "Ground paws/feet/hooves cleanly at Z = 0.000 m with zero floating or sunken digits.",
            ),
            anti_pattern_banlist=("NEVER exceed 4 vertex weights/vert on skinned rigs or leave open mesh tears.",),
            recommended_skills=("velum-3d-workflow", "velum-organic-species", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "island-normal-uv-audit", "detail-consistency", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "Face/eyes, joint loops & paw/foot contact macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, Armature/weights)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=50000,
            default_bake_res=2048,
            default_length_m=1.50,
            default_subcategories_keywords=("creature", "animal", "dog", "cat", "wolf", "bird", "dragon", "deer", "horse", "bear"),
        ),
        "botanical_hero": GenreMethodology(
            kind="organic",
            subcategory="botanical_hero",
            label="Organic — Hero Botanical / Tree / Plant",
            description="3D curved branching trees, palms, and hero plants with V-folded leaflet geometry (t_half >= 0.80 mm) and deconflicted botanical islands.",
            proportion_grammar={
                "total_height_m": "Root-to-crown apex (+Z)",
                "canopy_spread_m": "Crown diameter (+X/+Y)",
                "trunk_caliper_m": "Base/DBH trunk diameter & taper",
            },
            construction_rules=(
                "Build curved branching boughs via Catmull-Rom RMF tubes and 3D curved/V-folded leaflets (t_half >= 0.80 mm) — NEVER smooth icosphere tree blobs!",
                "Run vflib.quadflow.deconflict_botanical_islands to eliminate intersecting leaf/frond Z-fighting.",
            ),
            anti_pattern_banlist=(
                "NEVER represent tree canopies as icospheres, metaballs, or zero-thickness flat planes.",
                "NEVER skip deconflict_botanical_islands.",
            ),
            recommended_skills=("velum-3d-workflow", "velum-organic-species", "velum-pbr-bake-lods"),
            qa_profile="game",
            enabled_audits=(*_UNIVERSAL_TOPO_AUDITS, "island-normal-uv-audit", "uv-budget-audit", "z-fighting", "ref-audit"),
            macro_camera_recipe=("6-view + Top/Bottom/Rear", "Bark/bough junction & leaflet V-fold macros", "4-Panel Ref Diff"),
            post_export_verifiers=("audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0)",),
            scale_export_contract={"authoring_unit": "1:1 m", "blend_scale_factor": 1.0, "roblox_studs_per_meter": 3.0},
            default_max_tris=60000,
            default_bake_res=2048,
            default_length_m=3.50,
            default_subcategories_keywords=("tree", "palm", "plant", "flower", "botanical", "fern", "shrub", "cactus", "bush"),
        ),
    },
    "retexture": {
        "stone_engraving": _retexture_entry(
            "stone_engraving",
            "Retexture — Stone Engraving, Monuments & Plaques",
            "In-place UV unwrapping, 1:1 ridge-snapped emblem tracing, sculpted high-to-low rock-pitched granite baking, and Substance Painter-parity V-carved text/insignia engraving directly inside the source `.blend`.",
            {
                "hero_face_aspect_ratio": "Exact physical width / height of the engraved face (matched 1:1 to artwork canvas)",
                "hero_uv_allocation": "Hero inscription face UV box (e.g. ~55-65% width x 49% height on 1024/2048 atlas)",
                "rock_relief_depth": "Physical high-poly rock-pitched chisel depth relative to mesh scale",
                "engraving_normal_gain": "Substance Painter Scharr/Sobel OpenGL normal gain (default 19.0) & displacement plunge (142 -> 0)",
            },
            (
                "Trace real-life monument emblems/illustrations 1:1 using `vflib.retexture.build_ridge_field` + `trace_ridge_curve` (banded Dijkstra ridge snapping) and verify 3 macro-zoom red-overlay crops BEFORE baking.",
                "Physically sculpt high-poly (~60K-100K) rock-pitched granite faces with a `POINT` `FLOAT` `RockHeight` mesh attribute and bake Selected-to-Active (`DIFFUSE`, `AO`, `NORMAL`, `ROUGHNESS`, `EMIT`->`Displacement`) through `build_averaged_normal_bake_cage`.",
                "Inject Substance Painter-parity V-carved typography & line art directly in UV space via `vflib.retexture.inject_substance_engraving_maps(..., gain=19.0)` + 16-bit `*_Height.png`.",
            ),
            ("NEVER paint blurry warped Voronoi blotches into BaseColor instead of baking true 3D sculpted rock normals + displacement.",),
            default_bake_res=1024,
            keywords=("memorial", "monument", "engrave", "engraving", "granite", "stone", "plaque", "tombstone", "headstone", "carve", "carving", "inscription", "thresher", "apollo"),
        ),
        "painted_decal": _retexture_entry(
            "painted_decal",
            "Retexture — Painted Decals, Signage & Livery",
            "In-place UV unwrapping and crisp painted graphics, typography, emblems, or livery baking onto existing meshes inside the source `.blend`.",
            {
                "hero_panel_aspect_ratio": "Physical width / height of the primary graphic panel",
                "uv_orientation": "Strict upright +U right / +V up handedness (zero mirrored lettering)",
                "texel_density_px_per_m": "Target pixel density on primary signage/decal zone",
            },
            (
                "Use `vflib.retexture.build_ridge_field` + `trace_ridge_curve` for crisp 1:1 logo/emblem outlines and supersampled PIL typography for signage/decals.",
                "Verify zero backwards/mirrored text and clean edge seams across multi-panel surfaces.",
            ),
            default_bake_res=2048,
            keywords=("decal", "sign", "signage", "livery", "label", "logo", "paint", "painted", "graphic", "graphics", "print", "billboard", "emblem"),
        ),
        "sculpt_bake": _retexture_entry(
            "sculpt_bake",
            "Retexture — High-to-Low Sculpted Surface Baking",
            "Non-destructive high-poly procedural/sculpted relief creation baked Selected-to-Active onto an existing low-poly mesh inside the source `.blend`.",
            {
                "cage_inflate_units": "Averaged-normal watertight bake cage inflation clearing peak high-poly relief",
                "max_ray_distance": "Selected-to-Active ray distance covering deepest hollows without cross-wall hits",
                "displacement_range": "Midlevel 0.50 centered height range + 16-bit Height export",
            },
            (
                "Keep the target object's existing low-poly mesh count and world transform untouched while baking high-poly sculpted `Normal`, `Displacement`, 16-bit `Height`, and `AO` via `build_averaged_normal_bake_cage`.",
                "Verify zero corner ray-miss stripes and zero inverted tangent-space normal islands.",
            ),
            default_bake_res=2048,
            keywords=("sculpt", "highpoly", "rock", "relief", "bake", "normal", "displacement", "brick", "masonry", "bark", "chisel"),
        ),
        "pbr_resurface": _retexture_entry(
            "pbr_resurface",
            "Retexture — General UV Unwrap & PBR Resurfacing",
            "Clean zero-stretch conformal UV re-unwrapping, multi-zone procedural/reference PBR lookdev, and 2x-supersampled baking directly inside the source `.blend`.",
            {
                "uv_stretch_ratio": "Target conformal UV stretch <= 1.15x across all visible islands",
                "texel_density_uniformity": "Uniform texel density across secondary walls with hero priority on primary faces",
                "pbr_map_set": "BaseColor (sRGB), Normal (OpenGL), Displacement, Height (16-bit), Roughness, Metallic, AO, ORM",
            },
            (
                "Classify mesh faces cleanly by geometric/material zones and unwrap with `vflib.retexture.unwrap_conformal_by_regions` (zero corner stretching or stray fragments).",
                "Match real-life reference palette, grain scale, and roughness response verified via side-by-side Cycles renders.",
            ),
            default_bake_res=2048,
            keywords=("retexture", "texture", "resurface", "unwrap", "uv", "material", "pbr", "reuv", "reunwrap", "lookdev", "existing"),
        ),
    },
    "weapon": {
        "smg_pdw": _weapon_entry(
            "smg_pdw",
            "Weapon — Submachine Gun / PDW",
            "Compact modular 9mm/PDW submachine guns (e.g. Caracal CMP 9/9K, MP5, MPX, APC9) with monolithic upper, M-LOK/Picatinny rails, curved stick mags, folding/telescoping stocks, optics, foregrips & suppressors.",
            {
                "overall_length_m": "Muzzle-to-buttpad total length in primary configuration (typically 0.58-0.78 m with stock/suppressor)",
                "receiver_length_m": "Rear 1913 plate to upper-handguard seam (invariant core datum across all variants)",
                "barrel_length_m": "Chamber-to-muzzle barrel length (e.g. 0.140-0.230 m)",
                "bore_axis_height_m": "Height from trigger guard / grip datum to bore centerline & top rail deck",
                "mag_sweep_angle_deg": "Forward magazine cant & curvature radius matching caliber (9x19mm curved stick)",
            },
            (
                "Lock invariant core receiver dimensions first before attaching interchangeable stocks, handguard lengths (Standard vs K), optics, foregrips, and muzzle devices.",
                "Verify exact 45-degree lower front handguard chin cutbacks, scalloped ejection port pockets, ambidextrous paddle/button controls, and hollow flash-hider/suppressor baffles against per-part Depth/Normal cards.",
            ),
            default_length_m=0.68,
            default_max_tris=45000,
            keywords=("smg", "pdw", "submachine", "9mm", "cmp9", "cmp", "mp5", "mp7", "mpx", "apc9", "uzi", "vector", "p90", "caracal"),
        ),
        "rifle_carbine": _weapon_entry(
            "rifle_carbine",
            "Weapon — Rifle / Carbine / DMR",
            "Modular tactical rifles, carbines, and precision DMRs (AR-15/M4, SCAR, HK416, AK, bolt-action) with free-float rails, adjustable stocks, LPVO/red-dot optics, bipods & muzzle brakes.",
            {
                "overall_length_m": "Muzzle-to-buttpad length (typically 0.78-1.05 m)",
                "barrel_length_m": "Barrel length from receiver face to crown (e.g. 0.368-0.508 m)",
                "handguard_length_m": "Free-float M-LOK/quad-rail handguard span & gas-block clearance",
                "optic_height_over_bore_m": "Centerline height of scope/LPVO/red-dot mount above rail deck (e.g. 39 mm lower-1/3)",
                "length_of_pull_m": "Trigger shoe face to rear buttpad surface (0.31-0.36 m)",
            },
            (
                "Separate upper receiver, lower receiver, free-float handguard, barrel + gas block/tube, bolt carrier/dust cover, buffer tube/folding stock, magazine, and modular rail optics/grips cleanly on `SOCKET_*` empties.",
                "Verify scope tube concentricity, turret knurling/caps, and cantilevered mount ring spacing individually via per-part feature cards.",
            ),
            default_length_m=0.86,
            default_max_tris=55000,
            keywords=("rifle", "carbine", "assault", "ar15", "ar-15", "m4", "m16", "ak", "ak47", "ak74", "scar", "hk416", "dmr", "sniper", "bolt", "5.56", "7.62"),
        ),
        "pistol_handgun": _weapon_entry(
            "pistol_handgun",
            "Weapon — Pistol / Handgun / Sidearm",
            "Semi-automatic pistols and revolvers with reciprocating slide, ejection port, serrations, ergonomic polymer/alloy frame, beaver tail, accessory under-rail, optic cut & detachable magazine.",
            {
                "overall_length_m": "Muzzle-to-beavertail length (typically 0.18-0.23 m)",
                "barrel_length_m": "Barrel length (0.095-0.135 m)",
                "slide_height_and_width_m": "Slide cross-section profile, bevels & serration pitch",
                "grip_angle_deg": "Grip rake angle (typically 18-22 deg) and magwell contour",
            },
            (
                "Separate reciprocating Slide, Barrel, Frame, Trigger, Hammer/Striker plate, Magazine, Optic (RMR/red-dot), and Under-Rail Light on canonical sockets so reload & blowback animations work cleanly.",
                "Model slide serrations and chamfered slide top flats with clean quad loops — never coarse jagged Booleans.",
            ),
            default_length_m=0.21,
            default_max_tris=25000,
            keywords=("pistol", "handgun", "sidearm", "revolver", "glock", "1911", "beretta", "sig", "p320", "deagle", "desert eagle", "9mm pistol"),
        ),
        "shotgun_heavy": _weapon_entry(
            "shotgun_heavy",
            "Weapon — Shotgun / LMG / Heavy Weapon",
            "Pump-action and semi-auto combat shotguns, belt-fed LMGs, and tactical launchers with dual-tube barrel/magazine assemblies, ribbed forends, heatshields & folding bipods.",
            {
                "overall_length_m": "Muzzle-to-buttpad total length (typically 0.88-1.15 m)",
                "barrel_and_magtube_spacing_m": "Center-to-center spacing between upper barrel and under-barrel magazine tube/gas cylinder",
                "receiver_loading_port_m": "Receiver length, ejection port & underside loading gate dimensions",
                "forend_travel_m": "Pump forend / handguard length and rail/sling mount clearance",
            },
            (
                "Maintain exact coaxial parallelism between barrel, magazine tube, barrel clamp, and sliding pump forend (`SOCKET_Forend`, `SOCKET_Barrel`, `SOCKET_Bipod`).",
            ),
            default_length_m=0.98,
            default_max_tris=55000,
            keywords=("shotgun", "pump", "benelli", "remington", "mossberg", "spas", "lmg", "machine gun", "minigun", "launcher", "rpg", "grenade", "heavy weapon", "12ga"),
        ),
        "melee_blade": _weapon_entry(
            "melee_blade",
            "Weapon — Tactical Knife / Sword / Melee Blade",
            "Precision blades, combat knives, swords, and tactical tools with clean bevel grinds, fullers, guard/crossguard, pommel, tang, and contoured ergonomic grip scales.",
            {
                "overall_length_m": "Tip-to-pommel total length (0.28 m knife to 1.05 m sword)",
                "blade_length_and_spine_m": "Blade length, spine thickness (>= 2.5 mm) & primary bevel grind angle",
                "handle_length_m": "Guard-to-pommel ergonomic grip length & swell profile",
            },
            (
                "Author blade bevel grinds, distal taper, fuller grooves, and tip convergence strictly with clean quad edge-flow along the bevel ridge — zero pinched razor triangles or flipped-normal zero-thickness edges (`>= 0.5 mm` edge bevel).",
            ),
            default_length_m=0.38,
            default_max_tris=18000,
            keywords=("knife", "dagger", "sword", "katana", "machete", "axe", "tomahawk", "bayonet", "blade", "melee", "combat knife"),
        ),
    },
}

_DEFAULT_SUBCATEGORY_BY_KIND: dict[str, str] = {
    "building": "commercial_retail",
    "ugc": "hat",
    "prop": "furniture",
    "cad": "mechanical_hardware",
    "vehicle": "marine_boat",
    "organic": "fish_marine",
    "retexture": "stone_engraving",
    "weapon": "smg_pdw",
}


def list_subcategories(kind: str | None = None) -> dict[str, list[str]] | list[str]:
    """Return available subcategories (`list[str]` for a specific `kind`, or `dict[kind, list[str]]` when `kind=None`)."""
    if kind is not None and str(kind).strip():
        ck = canonical_kind(kind)
        sub_map = GENRE_REGISTRY.get(ck)
        if not sub_map:
            return []
        return list(sub_map.keys())
    return {cat: list(subs.keys()) for cat, subs in GENRE_REGISTRY.items()}


def resolve_methodology(
    kind: str | None,
    subcategory: str | None = None,
    prompt: str = "",
) -> GenreMethodology:
    """Resolve the active `GenreMethodology` for `(kind, subcategory, prompt)`.

    Resolution precedence:
    1. Explicit `subcategory` (canonical or alias) under canonical `kind`.
    2. Keyword match against `prompt` across subcategories of `kind`.
    3. Category default subcategory (`commercial_retail`, `hat`, `furniture`, `mechanical_hardware`, `marine_boat`, `fish_marine`).
    """
    ck = canonical_kind(kind)
    if ck not in GENRE_REGISTRY:
        ck = "prop"
    sub_map = GENRE_REGISTRY[ck]

    raw_sub = str(subcategory or "").strip().lower().replace("-", "_").replace(" ", "_")
    if raw_sub:
        alias_sub = SUBCATEGORY_ALIASES.get(ck, {}).get(raw_sub, raw_sub)
        if alias_sub in sub_map:
            return sub_map[alias_sub]

    low_prompt = f" {str(prompt or '').lower()} "
    if low_prompt.strip():
        best_sub: str | None = None
        best_hits = 0
        for sub_key, meth in sub_map.items():
            hits = sum(1 for kw in meth.default_subcategories_keywords if kw in low_prompt)
            if hits > best_hits:
                best_hits = hits
                best_sub = sub_key
        if best_sub is not None:
            return sub_map[best_sub]

    default_sub = _DEFAULT_SUBCATEGORY_BY_KIND[ck]
    return sub_map[default_sub]
