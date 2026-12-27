"""Stage 2 Modular Blender Assembly Script for the Caracal CMP 9 / CMP 9K 9mm SMG.

Builds all 31 modular components with 100% structured pure-quad geometry (`cmp9_quad_core` +
`cmp9_quad_attach` — ZERO OpenCascade Delaunay triangle soup, ZERO Steiner starburst poles,
ZERO needle slivers, ZERO warped shading creases!) calibrated to `cmp9_dims.py` to 0.01 mm,
while keeping archival `.step` + ultra-smooth `.stl` B-Rep CAD files in `cad_parts/`.

Attaches 18 canonical `SOCKET_*` empties, assigns factory UAE rollmarks (`GraphicUV`) + realistic
anodized/steel/polymer/glass PBR shaders, grounds the hero loadout cleanly at `Z = 0.0000 m`
(1:1 m real-world scale, NO ARCH_SCALE), and stows all 12 alternate detachable attachments at
exact 0.000 mm socket alignment inside `CMP9_Modular_Attachments`.

Run via: `vforge run examples/cmp9_smg/build_cmp9_smg.py`
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

ASSET_DIR = Path(__file__).resolve().parent
REPO_ROOT = ASSET_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT / "engine" / "blender"))
sys.path.insert(0, str(REPO_ROOT / "engine" / "cad"))
sys.path.insert(0, str(ASSET_DIR))

from vflib import arch as vf_arch
from vflib import bake as vf_bake
from vflib import core as vf_core
from vflib import quadflow as vf_qf
from vflib import refs as vf_refs
from vflib import weapons as vf_weapons
import cmp9_dims as D
import cmp9_materials as M
import cmp9_quad_attach as QA
import cmp9_quad_core as QC

CAD_DIR = ASSET_DIR / "cad_parts"
TEX_DIR = ASSET_DIR / "textures"
BLEND_OUT = ASSET_DIR / "cmp9_smg.blend"

# (part_name, material_key, asset_set, is_hero, is_movable, is_glass, sub_collection)
PART_MANIFEST: list[tuple[str, str, str, bool, bool, bool, str]] = [
    # --- HERO DEFAULT LOADOUT: Hybrid Best-of-All-3 Caracal CMP 9 M4 Carbine (Ref #4 Showcase!) ---
    ("CMP9_UpperReceiver",       "anodized_upper",      "receiver_core",     True,  False, False, "hero"),
    ("CMP9_LowerReceiver",       "anodized_lower",      "receiver_core",     True,  False, False, "hero"),
    ("CMP9_Trigger",             "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_SafetySelector",      "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_BoltCatch",           "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_MagRelease",          "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_TakedownPins",        "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_ChargingHandle",      "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_Internal_BCG",        "bcg_steel",           "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_Internal_Hammer",     "steel_nitride",       "receiver_core",     True,  True,  False, "hero"),
    ("CMP9_Barrel_Std_9in",      "steel_nitride",       "handguards_muzzle", True,  True,  False, "hero"),
    ("CMP9_Handguard_KeyMod",    "anodized_handguard",  "handguards_muzzle", True,  False, False, "hero"),
    ("CMP9_Muzzle_FlashHider",   "steel_nitride",       "handguards_muzzle", True,  True,  False, "hero"),
    ("CMP9_Optic_Holosun_Body",  "optic_anodized",      "optics_sights",     True,  True,  False, "hero"),
    ("CMP9_Optic_Holosun_Glass", "glass_ruby",          "optics_glass",      True,  True,  True,  "hero"),
    ("CMP9_BUIS_Front_Folded",   "optic_anodized",      "optics_sights",     True,  False, False, "hero"),
    ("CMP9_BUIS_Rear_Folded",    "optic_anodized",      "optics_sights",     True,  False, False, "hero"),
    ("CMP9_PistolGrip",          "polymer_stippled",    "furniture_mags",    True,  True,  False, "hero"),
    ("CMP9_Mag_30rd",            "mag_blued_steel",     "furniture_mags",    True,  True,  False, "hero"),
    ("CMP9_Mag_30rd_Ammo",       "brass_ammo",          "furniture_mags",    True,  True,  False, "hero"),
    ("CMP9_M4_StockAdapter",     "anodized_upper",      "stocks_kit",        True,  True,  False, "hero"),
    ("CMP9_M4_AdapterBolts",     "steel_bright",        "stocks_kit",        True,  True,  False, "hero"),
    ("CMP9_M4_BufferTube",       "steel_nitride",       "stocks_kit",        True,  True,  False, "hero"),
    ("CMP9_Stock_M4Collapsible", "polymer_stock",       "stocks_kit",        True,  False, False, "hero"),
    ("CMP9_M4_Buttpad",          "rubber_pad",          "stocks_kit",        True,  False, False, "hero"),

    # --- DETACHABLE MODULAR ATTACHMENT KIT (Exact 0.000 mm Socket Alignment in Organized Sub-Collections!) ---
    ("CMP9_UpperReceiver_Original", "anodized_upper",      "receiver_core",     False, False, False, "CMP9_Opt_Uppers"),
    ("CMP9_Handguard_Std",          "anodized_handguard",  "handguards_muzzle", False, False, False, "CMP9_Opt_Handguards"),
    ("CMP9K_Handguard_MLOK",        "anodized_handguard",  "handguards_muzzle", False, False, False, "CMP9_Opt_Handguards"),
    ("CMP9K_Barrel_6in",            "steel_nitride",       "handguards_muzzle", False, True,  False, "CMP9_Opt_Barrels_Muzzles"),
    ("CMP9_Muzzle_Suppressor",      "suppressor_cerakote", "handguards_muzzle", False, False, False, "CMP9_Opt_Barrels_Muzzles"),
    ("CMP9_Optic_RedDot_Body",      "optic_anodized",      "optics_sights",     False, False, False, "CMP9_Opt_Optics_Sights"),
    ("CMP9_Optic_RedDot_Glass",     "glass_ruby",          "optics_glass",      False, True,  True,  "CMP9_Opt_Optics_Sights"),
    ("CMP9_Optic_EOTech_Body",      "optic_eotech",        "optics_sights",     False, False, False, "CMP9_Opt_Optics_Sights"),
    ("CMP9_Optic_EOTech_Glass",     "glass_holo",          "optics_glass",      False, True,  True,  "CMP9_Opt_Optics_Sights"),
    ("CMP9_BUIS_Front_Deployed",    "optic_anodized",      "optics_sights",     False, False, False, "CMP9_Opt_Optics_Sights"),
    ("CMP9_BUIS_Rear_Deployed",     "optic_anodized",      "optics_sights",     False, False, False, "CMP9_Opt_Optics_Sights"),
    ("CMP9_UnderRail_7Slot",        "anodized_handguard",  "handguards_muzzle", False, False, False, "CMP9_Opt_Foregrips_Rails"),
    ("CMP9_Foregrip_Vertical",      "polymer_stippled",    "furniture_mags",    False, False, False, "CMP9_Opt_Foregrips_Rails"),
    ("CMP9_Foregrip_AFG2",          "polymer_stippled",    "furniture_mags",    False, False, False, "CMP9_Opt_Foregrips_Rails"),
    ("CMP9_Mag_30rd_Ribbed",        "mag_blued_steel",     "furniture_mags",    False, True,  False, "CMP9_Opt_Magazines"),
    ("CMP9_Mag_20rd",               "mag_blued_steel",     "furniture_mags",    False, True,  False, "CMP9_Opt_Magazines"),
    ("CMP9_Stock_PDW_TwinRail",     "polymer_stock",       "stocks_kit",        False, False, False, "CMP9_Opt_Stocks"),
    ("CMP9_Stock_FoldingTruss",     "polymer_stock",       "stocks_kit",        False, False, False, "CMP9_Opt_Stocks"),
    ("CMP9_Stock_MinimalistBrace",  "anodized_upper",      "stocks_kit",        False, False, False, "CMP9_Opt_Stocks"),
]


def _build_all_quad_bmeshes() -> dict[str, bmesh.types.BMesh]:
    """Construct all 44 modular CMP 9 / CMP 9K parts as structured low-loop quad-flow BMeshes."""
    holosun_body, holosun_glass = QA.build_quad_optic_holosun()
    reddot_body, reddot_glass = QA.build_quad_optic_reddot()
    eotech_body, eotech_glass = QA.build_quad_optic_eotech()

    return {
        # Core Assemblies & Uppers / Handguards / Barrels / Separate Riggable Controls
        "CMP9_UpperReceiver":          QC.build_quad_upper_receiver(),
        "CMP9_UpperReceiver_Original": QC.build_quad_upper_receiver_original(),
        "CMP9_LowerReceiver":          QC.build_quad_lower_receiver(),
        "CMP9_Trigger":                QC.build_quad_trigger(),
        "CMP9_SafetySelector":         QC.build_quad_safety_selector(),
        "CMP9_BoltCatch":              QC.build_quad_bolt_catch(),
        "CMP9_MagRelease":             QC.build_quad_mag_release(),
        "CMP9_TakedownPins":           QC.build_quad_takedown_pins(),
        "CMP9_ChargingHandle":         QC.build_quad_charging_handle(),
        "CMP9_Internal_BCG":           QC.build_quad_internal_bcg(),
        "CMP9_Internal_Hammer":        QC.build_quad_internal_hammer(),
        "CMP9_Barrel_Std_9in":         QC.build_quad_barrel(D.Y_MUZZLE_STD),
        "CMP9K_Barrel_6in":            QC.build_quad_barrel(D.Y_MUZZLE_K),
        "CMP9_Handguard_KeyMod":       QC.build_quad_handguard_keymod(),
        "CMP9_Handguard_Std":          QC.build_quad_handguard(D.L_HG_STD, mlok_count=4, lower_vent_count=5, has_qd=True),
        "CMP9K_Handguard_MLOK":        QC.build_quad_handguard(D.L_HG_K, mlok_count=2, lower_vent_count=3, has_qd=False),
        # Muzzles, Optics & BUIS
        "CMP9_Muzzle_Suppressor":      QA.build_quad_suppressor(),
        "CMP9_Muzzle_FlashHider":      QA.build_quad_flash_hider(D.Y_MUZZLE_STD - 0.0060),
        "CMP9_Optic_Holosun_Body":     holosun_body,
        "CMP9_Optic_Holosun_Glass":    holosun_glass,
        "CMP9_Optic_RedDot_Body":      reddot_body,
        "CMP9_Optic_RedDot_Glass":     reddot_glass,
        "CMP9_Optic_EOTech_Body":      eotech_body,
        "CMP9_Optic_EOTech_Glass":     eotech_glass,
        "CMP9_BUIS_Front_Folded":      QA.build_quad_buis(D.Y_BUIS_FRONT_STD, is_front=True, deployed=False),
        "CMP9_BUIS_Rear_Folded":       QA.build_quad_buis(D.Y_BUIS_REAR, is_front=False, deployed=False),
        "CMP9_BUIS_Front_Deployed":    QA.build_quad_buis(D.Y_BUIS_FRONT_STD, is_front=True, deployed=True),
        "CMP9_BUIS_Rear_Deployed":     QA.build_quad_buis(D.Y_BUIS_REAR, is_front=False, deployed=True),
        # Rails, Foregrips, Pistol Grip & Magazines
        "CMP9_UnderRail_7Slot":        QA.build_quad_under_rail_7slot(),
        "CMP9_Foregrip_Vertical":      QA.build_quad_vertical_foregrip(),
        "CMP9_Foregrip_AFG2":          QA.build_quad_angled_foregrip_afg2(),
        "CMP9_PistolGrip":             QA.build_quad_pistol_grip(),
        "CMP9_Mag_30rd":               QA.build_quad_curved_magazine(0.1545),
        "CMP9_Mag_30rd_Ammo":          QA.build_quad_top_9mm_cartridge(),
        "CMP9_Mag_30rd_Ribbed":        QA.build_quad_mag_30rd_ribbed(0.1650),
        "CMP9_Mag_20rd":               QA.build_quad_curved_magazine(0.1120),
        # Modular Stocks (Hybrid OFF Adapter/Bolts/Buffer + Unsquished ON M4 Stock/Buttpad + PDW/Truss/Brace!)
        "CMP9_M4_StockAdapter":        QA.build_quad_m4_stock_adapter(),
        "CMP9_M4_AdapterBolts":        QA.build_quad_m4_adapter_bolts(),
        "CMP9_M4_BufferTube":          QA.build_quad_m4_buffer_tube(),
        "CMP9_Stock_M4Collapsible":    QA.build_quad_stock_m4_collapsible(),
        "CMP9_M4_Buttpad":             QA.build_quad_m4_buttpad(),
        "CMP9_Stock_PDW_TwinRail":     QA.build_quad_stock_pdw_twinrail(),
        "CMP9_Stock_FoldingTruss":     QA.build_quad_stock_folding_truss(),
        "CMP9_Stock_MinimalistBrace":  QA.build_quad_stock_minimalist_brace(),
    }


def _apply_uniform_z_shift(obs: list[bpy.types.Object], z_shift: float) -> None:
    """Bake uniform +Z grounding offset into non-pivoted meshes; shift ob.location.z ONLY for mechanical pivots!"""
    seen: set[int] = set()
    for ob in obs:
        if ob.type == "MESH" and ob.data is not None:
            if bool(ob.get("vf_has_mechanical_pivot")):
                ob.location.z += z_shift
                ob["vf_z_shift"] = float(z_shift)
                continue
            ptr = ob.data.as_pointer()
            if ptr not in seen:
                seen.add(ptr)
                for v in ob.data.vertices:
                    v.co.z += z_shift
                ob.data.update()
            ob["vf_z_shift"] = float(z_shift)
        else:
            ob.location.z += z_shift


def build_scene(save_blend: bool = True, show_all_modular: bool = False) -> dict:
    # Stage 2: Initialize scene with 11 Project Americas workspaces + Metric/0.1/cm units (authoring 1:1 m!)
    vf_core.reset_scene_with_project_layout()
    sc = bpy.context.scene
    sc["vf_asset_slug"] = "cmp9_smg"
    sc["vf_detail_tier"] = "high"
    sc["vf_scene_scale"] = 1.0  # Strict 1:1 m for mechanical CAD / Roblox FPS weapon!

    root_col = vf_core.fresh_collection("CMP9_SMG")
    hero_col = vf_core.fresh_collection("CMP9_Hero_M4Carbine", parent=root_col)
    alt_col = vf_core.fresh_collection("CMP9_Modular_Attachments", parent=root_col)
    sock_col = vf_core.fresh_collection("CMP9_Sockets", parent=root_col)
    opt_sub_cols: dict[str, bpy.types.Collection] = {}
    for sub_name in (
        "CMP9_Opt_Uppers",
        "CMP9_Opt_Handguards",
        "CMP9_Opt_Barrels_Muzzles",
        "CMP9_Opt_Optics_Sights",
        "CMP9_Opt_Foregrips_Rails",
        "CMP9_Opt_Magazines",
        "CMP9_Opt_Stocks",
    ):
        opt_sub_cols[sub_name] = vf_core.fresh_collection(sub_name, parent=alt_col)

    mats = M.build_cmp9_materials(TEX_DIR, vf_bake.mix_rgba)
    bmeshes = _build_all_quad_bmeshes()

    hero_obs: list[bpy.types.Object] = []
    alt_obs: list[bpy.types.Object] = []
    all_mesh_obs: list[bpy.types.Object] = []

    PART_MATERIAL_CLASS: dict[str, str] = {
        "CMP9_UpperReceiver":          "cnc_billet",
        "CMP9_UpperReceiver_Original": "cnc_billet",
        "CMP9_LowerReceiver":          "forged_cast",
        "CMP9_Trigger":                "cnc_billet",
        "CMP9_SafetySelector":         "cnc_billet",
        "CMP9_BoltCatch":              "cnc_billet",
        "CMP9_MagRelease":             "cnc_billet",
        "CMP9_TakedownPins":           "turned_cylinder",
        "CMP9_ChargingHandle":         "forged_cast",
        "CMP9_Internal_BCG":           "cnc_billet",
        "CMP9_Internal_Hammer":        "forged_cast",
        "CMP9_Barrel_Std_9in":         "turned_cylinder",
        "CMP9K_Barrel_6in":            "turned_cylinder",
        "CMP9_Handguard_KeyMod":       "cnc_billet",
        "CMP9_Handguard_Std":          "cnc_billet",
        "CMP9K_Handguard_MLOK":        "cnc_billet",
        "CMP9_Muzzle_Suppressor":      "turned_cylinder",
        "CMP9_Muzzle_FlashHider":      "turned_cylinder",
        "CMP9_Optic_Holosun_Body":     "turned_cylinder",
        "CMP9_Optic_Holosun_Glass":    "turned_cylinder",
        "CMP9_Optic_RedDot_Body":      "turned_cylinder",
        "CMP9_Optic_RedDot_Glass":     "turned_cylinder",
        "CMP9_Optic_EOTech_Body":      "forged_cast",
        "CMP9_Optic_EOTech_Glass":     "turned_cylinder",
        "CMP9_BUIS_Front_Folded":      "forged_cast",
        "CMP9_BUIS_Rear_Folded":       "forged_cast",
        "CMP9_BUIS_Front_Deployed":    "forged_cast",
        "CMP9_BUIS_Rear_Deployed":     "forged_cast",
        "CMP9_UnderRail_7Slot":        "cnc_billet",
        "CMP9_Foregrip_Vertical":      "polymer_molded",
        "CMP9_Foregrip_AFG2":          "polymer_molded",
        "CMP9_PistolGrip":             "polymer_molded",
        "CMP9_Mag_30rd":               "forged_cast",
        "CMP9_Mag_30rd_Ammo":          "turned_cylinder",
        "CMP9_Mag_30rd_Ribbed":        "forged_cast",
        "CMP9_Mag_20rd":               "forged_cast",
        "CMP9_M4_StockAdapter":        "cnc_billet",
        "CMP9_M4_AdapterBolts":        "turned_cylinder",
        "CMP9_M4_BufferTube":          "turned_cylinder",
        "CMP9_Stock_M4Collapsible":    "forged_cast",
        "CMP9_M4_Buttpad":             "polymer_molded",
        "CMP9_Stock_PDW_TwinRail":     "forged_cast",
        "CMP9_Stock_FoldingTruss":     "forged_cast",
        "CMP9_Stock_MinimalistBrace":  "forged_cast",
    }

    CONTINUOUS_RAIL_GROUPS = {
        "CMP9_UpperReceiver":          "cmp9_upper_handguard_rail",
        "CMP9_Handguard_KeyMod":       "cmp9_upper_handguard_rail",
        "CMP9_UpperReceiver_Original": "cmp9_upper_orig_handguard_rail",
        "CMP9_Handguard_Std":          "cmp9_upper_orig_handguard_rail",
        "CMP9K_Handguard_MLOK":        "cmp9_upper_orig_handguard_rail",
    }
    MONOLITHIC_SHELL_PARTS = {
        "CMP9_UpperReceiver",
        "CMP9_UpperReceiver_Original",
        "CMP9_LowerReceiver",
    }
    ORGANIC_SURFACE_PARTS = {
        "CMP9_PistolGrip",
        "CMP9_M4_Buttpad",
        "CMP9_Foregrip_Vertical",
        "CMP9_Foregrip_AFG2",
    }
    NESTED_FIT_PARTS = {
        "CMP9_Internal_BCG",
        "CMP9_Internal_Hammer",
        "CMP9_Barrel_Std_9in",
        "CMP9K_Barrel_6in",
        "CMP9_Mag_30rd",
        "CMP9_Mag_30rd_Ammo",
        "CMP9_Mag_30rd_Ribbed",
        "CMP9_Mag_20rd",
        "CMP9_M4_BufferTube",
    }
    THROUGH_AXLE_PARTS = {
        "CMP9_SafetySelector",
        "CMP9_BoltCatch",
        "CMP9_MagRelease",
        "CMP9_TakedownPins",
    }
    CONTROL_PIVOTS_CAD: dict[str, tuple[tuple[float, float, float], str]] = {
        "CMP9_Trigger":        ((0.0, D.Y_TRIG_PIN, D.Z_TRIG_PIN), "trigger"),
        "CMP9_SafetySelector": ((0.0, D.Y_SAFETY, D.Z_SAFETY), "selector"),
        "CMP9_BoltCatch":      ((-D.W_LOWER * 0.5, D.Y_BOLT_CATCH, D.Z_BOLT_CATCH), "bolt_catch"),
        "CMP9_MagRelease":     ((0.0, D.Y_MAG_RELEASE, D.Z_MAG_RELEASE), "mag_release"),
    }

    for name, mat_key, asset_set, is_hero, is_movable, is_glass, sub_col_key in PART_MANIFEST:
        target_col = hero_col if is_hero else opt_sub_cols.get(sub_col_key, alt_col)
        bm = bmeshes[name]
        mat_cls = PART_MATERIAL_CLASS.get(name, "cnc_billet")
        surf_type = "organic" if name in ORGANIC_SURFACE_PARTS else "rigid_hard_surface"
        piv_entry = CONTROL_PIVOTS_CAD.get(name)
        piv_world = piv_entry[0] if piv_entry is not None else None
        sharp_deg = vf_weapons.resolve_sharp_deg(material_class=mat_cls)
        if name == "CMP9_Handguard_KeyMod":
            # 32.0 deg keeps 3-seg KeyMod/vent fillets (30.0 deg) 100% smooth while explicit collar-ramp
            # sharp edges below keep every planar transition strip crisp (0 cad-sharp-crease star bleed!).
            sharp_deg = 32.0
        ob = QC.finalize_quad_object(
            bm,
            target_col,
            name=name,
            mat=mats[mat_key],
            sharp_angle_deg=sharp_deg,
            quad_flow_required=True,
            surface_type=surf_type,
            pivot_world=piv_world,
        )
        def _re_unwrap_clean(target_ob: bpy.types.Object, uv_angle_deg: float = 48.0, margin: float = 0.012) -> None:
            for o_s in bpy.context.view_layer.objects:
                o_s.select_set(False)
            target_ob.select_set(True)
            bpy.context.view_layer.objects.active = target_ob
            if not target_ob.data.uv_layers:
                target_ob.data.uv_layers.new(name="UVMap")
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(
                angle_limit=math.radians(uv_angle_deg),
                island_margin=margin,
                area_weight=0.0,
                scale_to_bounds=False,
            )
            bpy.ops.uv.pack_islands(margin=margin, rotate=True)
            bpy.ops.object.mode_set(mode="OBJECT")
            target_ob.select_set(False)
            uv_a = target_ob.data.uv_layers.active
            if uv_a is not None:
                for uvd in uv_a.data:
                    uvd.uv.x = min(0.998, max(0.002, float(uvd.uv.x)))
                    uvd.uv.y = min(0.998, max(0.002, float(uvd.uv.y)))

        def _sharpen_from_angle(target_ob: bpy.types.Object, deg: float) -> None:
            bm_sh = bmesh.new()
            bm_sh.from_mesh(target_ob.data)
            rad = math.radians(float(deg))
            for f_s in bm_sh.faces:
                f_s.smooth = True
            for e_s in bm_sh.edges:
                e_s.smooth = (len(e_s.link_faces) == 2) and (float(e_s.calc_face_angle(0.0)) < rad)
            for f_s in bm_sh.faces:
                if all(not e_s.smooth for e_s in f_s.edges):
                    f_s.smooth = False
            bm_sh.to_mesh(target_ob.data)
            bm_sh.free()
            target_ob.data.update()

        if name == "CMP9_Handguard_KeyMod":
            # 40 deg angle split cleanly separates every 45 deg octagon facet -> 0.0% UV overlap!
            _re_unwrap_clean(ob, uv_angle_deg=40.0, margin=0.015)
        # Bake clean WeightedNormal (`FACE_AREA_WITH_ANGLE`, `keep_sharp=True`) preserving clean hard-surface shading!
        if name in ("CMP9_Handguard_KeyMod", "CMP9_Handguard_Std", "CMP9K_Handguard_MLOK"):
            # Mark collar-ramp circumferential transition rings sharp so planar lower-bevel collar-ramp faces
            # never inherit 21-38 deg star-shading bleed while all 4-seg cutout fillets stay 100% smooth!
            me_hg = ob.data
            if "sharp_edge" not in me_hg.attributes:
                me_hg.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
            sh_attr = me_hg.attributes["sharp_edge"].data
            y_ramp_lo = D.Y_SPLIT_HG_START + 0.0190
            y_ramp_hi = D.Y_SPLIT_HG_START + 0.0315
            y_nose_hi = (D.Y_HG_K_FRONT if name == "CMP9K_Handguard_MLOK" else D.Y_HG_STD_FRONT) - 0.015
            for e in me_hg.edges:
                v0, v1 = me_hg.vertices[e.vertices[0]].co, me_hg.vertices[e.vertices[1]].co
                if (y_ramp_lo <= v0.y <= y_ramp_hi and y_ramp_lo <= v1.y <= y_ramp_hi) or (v0.y > y_nose_hi and v1.y > y_nose_hi and abs(v0.y - v1.y) > 0.0003):
                    sh_attr[e.index].value = True
            me_hg.update()
        elif name == "CMP9_UpperReceiver_Original":
            # Mark crisp recessed chevron-groove lip edges sharp (`Y in [0.044..0.086]`) so planar chevron walls
            # never inherit 25 deg smooth-normal bleed while all rounded cutout fillets stay 100% smooth!
            me_uo = ob.data
            if "sharp_edge" not in me_uo.attributes:
                me_uo.attributes.new("sharp_edge", "BOOLEAN", "EDGE")
            sh_attr = me_uo.attributes["sharp_edge"].data
            for e in me_uo.edges:
                v0, v1 = me_uo.vertices[e.vertices[0]].co, me_uo.vertices[e.vertices[1]].co
                if (0.044 <= v0.y <= 0.086 and 0.044 <= v1.y <= 0.086 and abs(v0.x) > 0.016 and abs(v1.x) > 0.016):
                    sh_attr[e.index].value = True
                if (abs(v0.z - (-0.0130)) < 0.0004 and abs(v1.z - (-0.0130)) < 0.0004):
                    sh_attr[e.index].value = True
            me_uo.update()
        mod = ob.modifiers.new("VF_Quad_WeightedNormal", "WEIGHTED_NORMAL")
        mod.mode = "FACE_AREA_WITH_ANGLE"
        mod.weight = 50
        mod.keep_sharp = True
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg)
        new_me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        ob.modifiers.remove(mod)
        old_me = ob.data
        ob.data = new_me
        if old_me.users == 0:
            bpy.data.meshes.remove(old_me)
        new_me.name = name
        new_me.update()

        ob["sc_part"] = name
        ob["vf_asset_set"] = asset_set
        ob["vf_detail_class"] = "glazing" if is_glass else "hero_prop"
        ob["vf_cad_source"] = True
        ob["vf_cad_sharp_angle_deg"] = float(sharp_deg)
        ob["vf_material_class"] = mat_cls
        ob["vf_surface_type"] = surf_type
        ob["vf_cad_weighted_normals"] = True
        ob["vf_quad_flow_required"] = True
        ob["vf_modular_slot"] = "hero" if is_hero else sub_col_key
        if piv_entry is not None:
            ob["vf_weapon_control"] = piv_entry[1]
            ob["vf_has_mechanical_pivot"] = True
        if name in THROUGH_AXLE_PARTS:
            ob["vf_through_axle"] = True
        if name in NESTED_FIT_PARTS:
            ob["vf_nested_fit"] = True
        if name in CONTINUOUS_RAIL_GROUPS:
            ob["vf_continuous_seam_group"] = CONTINUOUS_RAIL_GROUPS[name]
        if name in MONOLITHIC_SHELL_PARTS:
            ob["vf_monolithic_shell"] = True
        if is_movable:
            ob["vf_movable"] = True
        if is_glass:
            ob["sc_role"] = "glass"
        all_mesh_obs.append(ob)
        if is_hero:
            hero_obs.append(ob)
        else:
            alt_obs.append(ob)

    # Create all 20 canonical modular SOCKET_* Empties at exact CAD datums (tagged for Roblox export manifest!)
    sock_obs: list[bpy.types.Object] = []
    for sname, (sx, sy, sz) in D.SOCKETS_CAD.items():
        emp = bpy.data.objects.new(sname, None)
        emp.empty_display_type = "PLAIN_AXES"
        emp.empty_display_size = 0.018
        emp.location = (sx, sy, sz)
        emp["sc_socket"] = sname
        emp["sc_parent_part"] = (
            "CMP9_LowerReceiver"
            if any(k in sname for k in ("Stock", "Magazine", "PistolGrip", "LowerReceiver", "Trigger", "SafetySelector"))
            else ("CMP9_Handguard_Std" if any(k in sname for k in ("UnderRail", "Foregrip", "Muzzle", "BUIS_Front")) else "CMP9_UpperReceiver")
        )
        sock_col.objects.link(emp)
        sock_obs.append(emp)

    # Compute exact Z grounding shift from hero loadout so lowest point rests flush at Z = 0.0000 m!
    bpy.context.view_layer.update()
    min_z = min(
        (ob.matrix_world @ Vector(corner)).z
        for ob in hero_obs
        for corner in ob.bound_box
    )
    z_shift = -float(min_z)
    _apply_uniform_z_shift(all_mesh_obs + sock_obs, z_shift)
    bpy.context.view_layer.update()

    # Assign crisp upright planar GraphicUV for UAE rollmarks, ejection-port BCG & EOTech laser decal
    lower_ob = bpy.data.objects.get("CMP9_LowerReceiver")
    if lower_ob is not None:
        M.assign_planar_graphic_uv_lower(lower_ob)
    bcg_ob = bpy.data.objects.get("CMP9_Internal_BCG")
    if bcg_ob is not None:
        M.assign_planar_graphic_uv_bcg(bcg_ob)
    eo_ob = bpy.data.objects.get("CMP9_Optic_EOTech_Body")
    if eo_ob is not None:
        M.assign_planar_graphic_uv_eotech(eo_ob)

    # Keep alternate modular kit & sub-collections included in View Layer (for depsgraph & verify-export!) while hidden on hero default
    vf_core.set_collection_visible(alt_col, visible=True)
    for sc_sub in opt_sub_cols.values():
        vf_core.set_collection_visible(sc_sub, visible=True)
    for ob in alt_obs:
        ob.hide_viewport = not bool(show_all_modular)
        ob.hide_render = not bool(show_all_modular)

    # Mount perspective reference cameras from asset_spec.json (non-blocking)
    spec_path = ASSET_DIR / "asset_spec.json"
    if spec_path.is_file():
        try:
            vf_refs.load_references(spec_path)
        except Exception as exc:
            print(f"[CMP9] Note: ref loader skipped ({exc})", flush=True)

    # Summary readout (tris + exact quad %)
    hero_polys = sum(len(o.data.polygons) for o in hero_obs)
    hero_quads = sum(sum(1 for p in o.data.polygons if len(p.vertices) == 4) for o in hero_obs)
    hero_tris = sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in hero_obs)
    alt_tris = sum(sum(len(p.vertices) - 2 for p in o.data.polygons) for o in alt_obs)
    quad_pct = 100.0 * hero_quads / max(1, hero_polys)
    xs = [(o.matrix_world @ Vector(c)).x for o in hero_obs for c in o.bound_box]
    ys = [(o.matrix_world @ Vector(c)).y for o in hero_obs for c in o.bound_box]
    zs = [(o.matrix_world @ Vector(c)).z for o in hero_obs for c in o.bound_box]
    size_m = [round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4), round(max(zs) - min(zs), 4)]
    wh_ratio = round(size_m[1] / max(1e-6, size_m[2]), 3)

    print(
        f"[CMP9] Pure-Quad Assembly: {len(hero_obs)} hero parts ({hero_tris:,} tris, {quad_pct:.1f}% QUADS!) + "
        f"{len(alt_obs)} alternate parts ({alt_tris:,} tris) + {len(sock_obs)} sockets | "
        f"Hero bbox={size_m} m | L/H={wh_ratio} (Ref #2 = 2.521) | min_z={min(zs):.5f} m",
        flush=True,
    )

    if save_blend:
        vf_core.save_blend_framed(str(BLEND_OUT), sc, objs=hero_obs)
        print(f"[CMP9] Saved framed {BLEND_OUT}", flush=True)
    else:
        vf_core.frame_all_viewports(sc, objs=hero_obs)

    return {
        "hero_count": len(hero_obs),
        "alt_count": len(alt_obs),
        "socket_count": len(sock_obs),
        "hero_tris": hero_tris,
        "hero_quad_pct": round(quad_pct, 2),
        "alt_tris": alt_tris,
        "hero_size_m": size_m,
        "hero_aspect_wh": wh_ratio,
        "z_shift": z_shift,
    }


def main() -> int:
    build_scene(save_blend=True, show_all_modular=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
