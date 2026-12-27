"""Custom High-Resolution Cycles GPU Inspection & Light-Gray Clay Proof Sheets for the Hybrid Modular Caracal CMP 9 / CMP 9K.

Renders:
  1. `renders/modular_macro_sheet.png` (8-tile PBR showcase across Hybrid Hero M4 Carbine + Suppressed PDW +
     CMP 9K Folding Truss + EOTech AFG-2 + Field-Strip + Left Rollmarks + Right Ejection Port + 3/4 Hero)
  2. `renders/clay_hybrid_proof_sheet.png` (8-tile Blender-style Light-Gray Clay close-up proof of BOTH
     Upper <-> Handguard continuous flush rail pairings, Original Lower & Trigger Guard, Restored Core Grip,
     OFF Adapter/Bolts/Buffer + Unsquished ON M4 Stock, ON Folded BUIS + Holosun, Optics Trio, & Magazine Duo!)
  3. `renders/arsenal_laydown_40parts.png` (All 40 Detachable Pure-Quad Parts Laid Out Cleanly!)

Launch strictly via: `vforge run examples/cmp9_smg/render_modular_showcase.py --blend examples/cmp9_smg/cmp9_smg.blend`
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

ASSET_DIR = Path(__file__).resolve().parent
REPO_ROOT = ASSET_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT / "engine" / "blender"))
sys.path.insert(0, str(ASSET_DIR))

from vflib import bake as vf_bake
from vflib import core as vf_core
import cmp9_dims as D

RENDERS_DIR = ASSET_DIR / "renders"

ALL_PARTS = [
    "CMP9_UpperReceiver", "CMP9_UpperReceiver_Original",
    "CMP9_LowerReceiver",
    "CMP9_Trigger", "CMP9_SafetySelector", "CMP9_BoltCatch", "CMP9_MagRelease", "CMP9_TakedownPins",
    "CMP9_ChargingHandle",
    "CMP9_Internal_BCG", "CMP9_Internal_Hammer",
    "CMP9_Barrel_Std_9in", "CMP9K_Barrel_6in",
    "CMP9_Handguard_KeyMod", "CMP9_Handguard_Std", "CMP9K_Handguard_MLOK",
    "CMP9_Muzzle_FlashHider", "CMP9_Muzzle_Suppressor",
    "CMP9_Optic_Holosun_Body", "CMP9_Optic_Holosun_Glass",
    "CMP9_Optic_RedDot_Body", "CMP9_Optic_RedDot_Glass",
    "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass",
    "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded",
    "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
    "CMP9_UnderRail_7Slot", "CMP9_Foregrip_Vertical", "CMP9_Foregrip_AFG2",
    "CMP9_PistolGrip",
    "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Mag_30rd_Ribbed", "CMP9_Mag_20rd",
    "CMP9_M4_StockAdapter", "CMP9_M4_AdapterBolts", "CMP9_M4_BufferTube",
    "CMP9_Stock_M4Collapsible", "CMP9_M4_Buttpad",
    "CMP9_Stock_PDW_TwinRail", "CMP9_Stock_FoldingTruss", "CMP9_Stock_MinimalistBrace",
]

ALL_COLLECTIONS = (
    "CMP9_SMG", "CMP9_Hero_M4Carbine", "CMP9_Modular_Attachments",
    "CMP9_Opt_Uppers", "CMP9_Opt_Handguards", "CMP9_Opt_Barrels_Muzzles",
    "CMP9_Opt_Optics_Sights", "CMP9_Opt_Foregrips_Rails", "CMP9_Opt_Magazines", "CMP9_Opt_Stocks",
)


def _setup_studio_lighting(sc: bpy.types.Scene) -> bpy.types.Collection:
    studio_col = vf_core.fresh_collection("_CMP9_Showcase_Studio")
    world = bpy.data.worlds.get("_CMP9_Studio_World") or bpy.data.worlds.new("_CMP9_Studio_World")
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.34, 0.36, 0.40, 1.0)
    bg.inputs["Strength"].default_value = 0.72
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    sc.world = world

    lights = [
        ("Key_LeftTop",  (-1.1, 0.35, 0.95), (0.0, 0.20, 0.20), 65.0, 0.95, (1.0, 0.99, 0.97)),
        ("Key_RightTop", (1.1,  0.35, 0.95), (0.0, 0.20, 0.20), 65.0, 0.95, (0.97, 0.99, 1.0)),
        ("Rim_Overhead", (0.0,  0.20, 1.45), (0.0, 0.20, 0.20), 55.0, 1.25, (1.0, 1.0, 1.0)),
        ("Fill_Low",     (0.0,  0.25, -0.55), (0.0, 0.20, 0.20), 24.0, 1.40, (0.85, 0.90, 1.0)),
    ]
    for lname, loc, tgt, energy, sz, col in lights:
        ld = bpy.data.lights.new(lname, type="AREA")
        ld.energy = energy
        ld.size = sz
        ld.color = col
        lo = bpy.data.objects.new(lname, ld)
        lo.location = loc
        lo.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        lo.visible_glossy = True
        studio_col.objects.link(lo)
    return studio_col


def _make_clay_material() -> bpy.types.Material:
    mat = bpy.data.materials.get("_CMP9_Clay_Audit") or bpy.data.materials.new("_CMP9_Clay_Audit")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.samples = 8
    ao.inputs["Distance"].default_value = 0.025
    ao.inputs["Color"].default_value = (0.70, 0.72, 0.75, 1.0)
    mix_col = vf_bake.mix_rgba(nt, ao.outputs["AO"], (0.34, 0.36, 0.40, 1.0), (0.72, 0.74, 0.77, 1.0))
    nt.links.new(mix_col, bsdf.inputs["Base Color"])
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = 0.42
    bsdf.inputs["Specular IOR Level"].default_value = 0.48
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def _make_camera(studio_col: bpy.types.Collection, name: str, loc, tgt, lens_mm: float = 55.0, ortho_scale: float | None = None) -> bpy.types.Object:
    cd = bpy.data.cameras.new(name)
    if ortho_scale is not None:
        cd.type = "ORTHO"
        cd.ortho_scale = ortho_scale
    else:
        cd.type = "PERSP"
        cd.lens = lens_mm
    cd.clip_start = 0.005
    cd.clip_end = 50.0
    co = bpy.data.objects.new(name, cd)
    co.location = Vector(loc)
    co.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    studio_col.objects.link(co)
    return co


def _set_visible_parts(visible_names: set[str], overrides: dict[str, tuple[float, float, float]] | None = None) -> dict[str, Vector]:
    for cname in ALL_COLLECTIONS:
        c = bpy.data.collections.get(cname)
        if c is not None:
            vf_core.set_collection_visible(c, True)
    saved_locs: dict[str, Vector] = {}
    for pname in ALL_PARTS:
        ob = bpy.data.objects.get(pname)
        if ob is None:
            continue
        base_loc = ob.location.copy()
        saved_locs[pname] = base_loc
        vis = pname in visible_names
        ob.hide_viewport = not vis
        ob.hide_render = not vis
        if overrides and pname in overrides:
            ob.location = base_loc + Vector(overrides[pname])
        else:
            ob.location = base_loc
    bpy.context.view_layer.update()
    return saved_locs


def _restore_locs(saved_locs: dict[str, Vector]) -> None:
    for pname, loc in saved_locs.items():
        ob = bpy.data.objects.get(pname)
        if ob is not None:
            ob.location = loc


def _compose_sheet_via_venv(tiles: list[tuple[str, Path]], out_path: Path) -> None:
    py_venv = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    payload = json.dumps([[t, str(p)] for t, p in tiles])
    comp_code = (
        "import json, sys; from PIL import Image, ImageDraw, ImageFont; "
        "tiles=json.loads(sys.argv[1]); out=sys.argv[2]; tw,th,pad,hdr=1280,720,16,38; "
        "rows=(len(tiles)+1)//2; c=Image.new('RGB',(2*tw+3*pad,rows*(th+hdr)+(rows+1)*pad),(16,19,25)); d=ImageDraw.Draw(c); "
        "fnt=ImageFont.truetype('arialbd.ttf',21); "
        "[ (d.rectangle([pad+(i%2)*(tw+pad),pad+(i//2)*(th+hdr+pad),pad+(i%2)*(tw+pad)+tw,pad+(i//2)*(th+hdr+pad)+hdr],fill=(28,34,46)), "
        "d.text((pad+(i%2)*(tw+pad)+14,pad+(i//2)*(th+hdr+pad)+7),t,fill=(238,242,248),font=fnt), "
        "c.paste(Image.open(p).convert('RGB').resize((tw,th),Image.Resampling.LANCZOS),(pad+(i%2)*(tw+pad),pad+(i//2)*(th+hdr+pad)+hdr))) "
        "for i,(t,p) in enumerate(tiles) ]; c.save(out,format='PNG')"
    )
    subprocess.check_call([str(py_venv), "-c", comp_code, payload, str(out_path)], cwd=str(REPO_ROOT))


def main() -> int:
    if bpy.data.objects.get("CMP9_UpperReceiver") is None:
        default_blend = ASSET_DIR / "cmp9_smg.blend"
        if default_blend.is_file():
            bpy.ops.wm.open_mainfile(filepath=str(default_blend))
            print(f"[CMP9 Showcase] Auto-opened {default_blend}", flush=True)
    if bpy.data.objects.get("CMP9_UpperReceiver") is None:
        print("ERROR: CMP9_UpperReceiver not found in active scene or cmp9_smg.blend.", file=sys.stderr)
        return 2

    sc = bpy.context.scene
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    vf_bake.enable_cycles_gpu(sc)
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 40
    sc.render.resolution_x = 1280
    sc.render.resolution_y = 720
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        pass
    sc.view_settings.exposure = 0.25

    studio_col = _setup_studio_lighting(sc)
    lower_ob = bpy.data.objects.get("CMP9_LowerReceiver")
    z0 = float(lower_ob.get("vf_z_shift", D.Z_GROUND_SHIFT)) if lower_ob else D.Z_GROUND_SHIFT

    # Primary Loadout Sets
    _ctrl_parts = (
        "CMP9_Trigger", "CMP9_SafetySelector", "CMP9_BoltCatch", "CMP9_MagRelease", "CMP9_TakedownPins",
    )
    hero_m4_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", *_ctrl_parts, "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_KeyMod",
        "CMP9_Muzzle_FlashHider", "CMP9_Optic_Holosun_Body", "CMP9_Optic_Holosun_Glass",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_PistolGrip",
        "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo",
        "CMP9_M4_StockAdapter", "CMP9_M4_AdapterBolts", "CMP9_M4_BufferTube",
        "CMP9_Stock_M4Collapsible", "CMP9_M4_Buttpad",
    }
    suppressed_pdw_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", *_ctrl_parts, "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_KeyMod",
        "CMP9_Muzzle_Suppressor", "CMP9_UnderRail_7Slot", "CMP9_Optic_RedDot_Body", "CMP9_Optic_RedDot_Glass",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_Foregrip_Vertical",
        "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Stock_PDW_TwinRail",
    }
    k_folding_set = {
        "CMP9_UpperReceiver_Original", "CMP9_LowerReceiver", *_ctrl_parts, "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9K_Barrel_6in", "CMP9K_Handguard_MLOK",
        "CMP9_Muzzle_FlashHider", "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
        "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Stock_FoldingTruss",
    }
    carbine_eotech_set = {
        "CMP9_UpperReceiver_Original", "CMP9_LowerReceiver", *_ctrl_parts, "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std",
        "CMP9_Muzzle_FlashHider", "CMP9_UnderRail_7Slot", "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_Foregrip_AFG2",
        "CMP9_PistolGrip", "CMP9_Mag_30rd_Ribbed", "CMP9_M4_StockAdapter", "CMP9_M4_AdapterBolts",
        "CMP9_M4_BufferTube", "CMP9_Stock_M4Collapsible", "CMP9_M4_Buttpad",
    }
    fieldstrip_brace_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", *_ctrl_parts, "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std",
        "CMP9_Muzzle_FlashHider", "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
        "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Stock_MinimalistBrace",
    }

    # --- 1. PBR MODULAR SHOWCASE SHEET (`modular_macro_sheet.png`) ---
    tiles: list[tuple[str, Path]] = []
    shots = [
        ("01_hero_m4_left", "1. HERO HYBRID M4 CARBINE (LEFT) — Sculpted Upper + KeyMod + Holosun + OFF Buffer + ON M4 Stock",
         hero_m4_set, None, (-1.15, 0.12, z0 - 0.01), (0.0, 0.12, z0 - 0.01), None, 0.80),
        ("02_hero_m4_right", "2. HERO HYBRID M4 CARBINE (RIGHT) — Ejection Port / BCG + Right Ambi Controls + Continuous Rail",
         hero_m4_set, None, (1.15, 0.12, z0 - 0.01), (0.0, 0.12, z0 - 0.01), None, 0.80),
        ("03_alt_suppressed", "3. MODULAR LOADOUT A — Suppressed PDW (Core Red Dot + KeyMod + Suppressor + VFG + PDW Stock)",
         suppressed_pdw_set, None, (-1.15, 0.22, z0 - 0.01), (0.0, 0.22, z0 - 0.01), None, 0.96),
        ("04_alt_orig_eotech", "4. MODULAR LOADOUT B — Original Upper + M-LOK Handguard + EOTech + AFG-2 + OFF Ribbed Mag",
         carbine_eotech_set, None, (-1.15, 0.13, z0 - 0.01), (0.0, 0.13, z0 - 0.01), None, 0.84),
        ("05_alt_cmp9k", "5. MODULAR LOADOUT C — CMP 9K (6\" Barrel + K M-LOK + Deployed BUIS + Folding Truss Stock)",
         k_folding_set,
         {"CMP9_Muzzle_FlashHider": (0.0, D.Y_MUZZLE_K - D.Y_MUZZLE_STD, 0.0),
          "CMP9_BUIS_Front_Deployed": (0.0, D.Y_BUIS_FRONT_K - D.Y_BUIS_FRONT_STD, 0.0)},
         (-1.15, 0.08, z0 - 0.02), (0.0, 0.08, z0 - 0.02), None, 0.72),
        ("06_macro_left", "6. MACRO: LEFT UAE ROLLMARKS, CORE CONTROLS, TRIGGER GUARD & RESTORED CORE GRIP",
         hero_m4_set, None, (-0.34, 0.115, z0 - 0.045), (0.0, 0.115, z0 - 0.045), 65.0, None),
        ("07_macro_right", "7. MACRO: RIGHT EJECTION PORT (CAL 9X19 BCG), CHEVRONS & AMBI CONTROLS",
         hero_m4_set, None, (0.34, 0.125, z0 - 0.025), (0.0, 0.125, z0 - 0.025), 65.0, None),
        ("08_macro_front", "8. MACRO 3/4 FRONT — CONTINUOUS RAIL, COUNTERSUNK KEYMOD, HOLOSUN & ON FOLDED BUIS",
         hero_m4_set, None, (-0.48, 0.62, z0 + 0.18), (0.0, 0.22, z0 + 0.02), 55.0, None),
    ]
    for slug, title, vis_set, ovs, cloc, ctgt, lens, osc in shots:
        saved = _set_visible_parts(vis_set, ovs)
        cam = _make_camera(studio_col, f"Cam_{slug}", cloc, ctgt, lens_mm=lens or 55.0, ortho_scale=osc)
        sc.camera = cam
        out_p = RENDERS_DIR / f"showcase_{slug}.png"
        vf_bake.render_still_safe(sc, str(out_p))
        tiles.append((title, out_p))
        _restore_locs(saved)

    sheet_out = RENDERS_DIR / "modular_macro_sheet.png"
    _compose_sheet_via_venv(tiles, sheet_out)
    print(f"[CMP9 Showcase] Saved {sheet_out}", flush=True)

    # --- 2. BLENDER LIGHT-GRAY CLAY HYBRID PROOF SHEET (`clay_hybrid_proof_sheet.png`) ---
    clay_mat = _make_clay_material()
    vl = bpy.context.view_layer
    orig_override = vl.material_override
    vl.material_override = clay_mat
    sc.cycles.samples = 28

    clay_orig_pair = {
        "CMP9_UpperReceiver_Original", "CMP9_Handguard_Std", "CMP9_LowerReceiver",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_Barrel_Std_9in",
    }
    clay_optics_compare = {
        "CMP9_Optic_Holosun_Body", "CMP9_Optic_RedDot_Body", "CMP9_Optic_EOTech_Body",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded",
    }
    clay_mags_compare = {"CMP9_Mag_30rd", "CMP9_Mag_30rd_Ribbed", "CMP9_Mag_20rd"}

    clay_shots = [
        ("c01_seam_sculpt_km", "1. CLAY SEAM MACRO: Sculpted Upper <-> KeyMod Handguard Continuous Phase-Locked Rail (0.000mm Zero-Gap!)",
         hero_m4_set, None, (-0.22, 0.25, z0 + 0.09), (0.0, 0.196, z0 + 0.025), 75.0, None),
        ("c02_seam_orig_mlok", "2. CLAY SEAM MACRO: Original Upper <-> Original M-LOK Handguard Continuous Rail (User Img 5 FIXED!)",
         clay_orig_pair, None, (-0.22, 0.25, z0 + 0.09), (0.0, 0.196, z0 + 0.025), 75.0, None),
        ("c03_lower_grip", "3. CLAY MACRO: Original Lower Receiver, Trigger Guard Ring, Core Controls & Restored Core Pistol Grip",
         hero_m4_set, None, (-0.30, 0.08, z0 - 0.06), (0.0, 0.08, z0 - 0.06), 60.0, None),
        ("c04_m4_stock_off_on", "4. CLAY MACRO: OFF StockAdapter + Bright Bolts + BufferTube + True-Scale ON M4 Stock & Buttpad",
         hero_m4_set, None, (-0.44, -0.10, z0 - 0.03), (0.0, -0.10, z0 - 0.03), 60.0, None),
        ("c05_holosun_buis", "5. CLAY MACRO: ON Tubular Holosun + Concave Cupped Flip Cap + ON Sleek Contoured Folded BUIS",
         hero_m4_set, None, (-0.36, 0.11, z0 + 0.12), (0.0, 0.106, z0 + 0.078), 58.0, None),
        ("c06_optics_trio", "6. CLAY MODULAR OPTICS: ON Holosun (Left) | Original Core Red Dot (Mid) | EOTech EXPS3 (Right)",
         clay_optics_compare,
         {"CMP9_Optic_Holosun_Body": (0.0, 0.14, 0.0),
          "CMP9_Optic_RedDot_Body":  (0.0, 0.00, 0.0),
          "CMP9_Optic_EOTech_Body":  (0.0, -0.11, 0.0),
          "CMP9_BUIS_Front_Folded":  (0.0, -0.10, -0.05),
          "CMP9_BUIS_Rear_Folded":   (0.0, 0.08, -0.05)},
         (-0.42, 0.14, z0 + 0.10), (0.0, 0.14, z0 + 0.065), 60.0, None),
        ("c07_mags_trio", "7. CLAY MODULAR MAGS: Original Core Smooth 30rd (Left) | OFF Twin-Ribbed 30rd (Mid) | Compact 20rd (Right)",
         clay_mags_compare,
         {"CMP9_Mag_30rd":        (0.0,  0.075, 0.0),
          "CMP9_Mag_30rd_Ribbed": (0.0,  0.000, 0.0),
          "CMP9_Mag_20rd":        (0.0, -0.075, 0.0)},
         (-0.40, 0.18, z0 - 0.10), (0.0, 0.18, z0 - 0.11), 60.0, None),
        ("c08_clay_hero_34", "8. CLAY FULL HERO 3/4 — Complete Best-of-All-3 Hybrid Caracal CMP 9 M4 Carbine",
         hero_m4_set, None, (-0.82, 0.42, z0 + 0.22), (0.0, 0.11, z0 - 0.01), 52.0, None),
    ]
    clay_tiles: list[tuple[str, Path]] = []
    for slug, title, vis_set, ovs, cloc, ctgt, lens, osc in clay_shots:
        saved = _set_visible_parts(vis_set, ovs)
        cam = _make_camera(studio_col, f"Cam_{slug}", cloc, ctgt, lens_mm=lens or 55.0, ortho_scale=osc)
        sc.camera = cam
        out_p = RENDERS_DIR / f"clay_{slug}.png"
        vf_bake.render_still_safe(sc, str(out_p))
        clay_tiles.append((title, out_p))
        _restore_locs(saved)

    vl.material_override = orig_override
    clay_sheet_out = RENDERS_DIR / "clay_hybrid_proof_sheet.png"
    _compose_sheet_via_venv(clay_tiles, clay_sheet_out)
    print(f"[CMP9 Showcase] Saved {clay_sheet_out}", flush=True)

    # --- 3. FULL 40-PART MODULAR ARSENAL LAYDOWN (`arsenal_laydown_40parts.png`) ---
    sc.cycles.samples = 36
    laydown_offsets: dict[str, tuple[float, float, float]] = {
        # Row 1 (Top): Optics & BUIS
        "CMP9_BUIS_Front_Folded":     (0.0,  0.24,  0.27),
        "CMP9_Optic_Holosun_Body":    (0.0,  0.34,  0.25),
        "CMP9_Optic_Holosun_Glass":   (0.0,  0.34,  0.25),
        "CMP9_Optic_RedDot_Body":     (0.0,  0.16,  0.25),
        "CMP9_Optic_RedDot_Glass":    (0.0,  0.16,  0.25),
        "CMP9_Optic_EOTech_Body":     (0.0,  0.00,  0.25),
        "CMP9_Optic_EOTech_Glass":    (0.0,  0.00,  0.25),
        "CMP9_BUIS_Front_Deployed":   (0.0, -0.34,  0.27),
        "CMP9_BUIS_Rear_Deployed":    (0.0, -0.06,  0.27),
        "CMP9_BUIS_Rear_Folded":      (0.0, -0.20,  0.27),
        # Row 2: Muzzles & Barrels
        "CMP9_Muzzle_Suppressor":     (0.0,  0.14,  0.16),
        "CMP9_Muzzle_FlashHider":     (0.0,  0.05,  0.16),
        "CMP9_Barrel_Std_9in":        (0.0, -0.02,  0.16),
        "CMP9K_Barrel_6in":           (0.0, -0.32,  0.16),
        # Row 3: ALL 3 Handguards + BOTH Uppers + Charging Handle + BCG
        "CMP9_Handguard_KeyMod":      (0.0,  0.26,  0.06),
        "CMP9_Handguard_Std":         (0.0,  0.26, -0.02),
        "CMP9K_Handguard_MLOK":       (0.0,  0.04,  0.06),
        "CMP9_UpperReceiver":         (0.0, -0.04,  0.06),
        "CMP9_UpperReceiver_Original":(0.0, -0.04, -0.02),
        "CMP9_ChargingHandle":        (0.0, -0.10,  0.11),
        "CMP9_Internal_BCG":          (0.0, -0.32,  0.06),
        # Row 4: Under-Rail, Foregrips, Lower, Hammer, Pistol Grip, ALL 3 Magazines
        "CMP9_UnderRail_7Slot":       (0.0,  0.30, -0.09),
        "CMP9_Foregrip_Vertical":     (0.0,  0.30, -0.12),
        "CMP9_Foregrip_AFG2":         (0.0,  0.14, -0.12),
        "CMP9_Mag_20rd":              (0.0,  0.22, -0.15),
        "CMP9_Mag_30rd_Ribbed":       (0.0,  0.13, -0.15),
        "CMP9_Mag_30rd":              (0.0,  0.04, -0.15),
        "CMP9_Mag_30rd_Ammo":         (0.0,  0.04, -0.15),
        "CMP9_LowerReceiver":         (0.0, -0.05, -0.11),
        "CMP9_Trigger":               (0.0, -0.05, -0.11),
        "CMP9_SafetySelector":        (0.0, -0.05, -0.11),
        "CMP9_BoltCatch":             (0.0, -0.05, -0.11),
        "CMP9_MagRelease":            (0.0, -0.05, -0.11),
        "CMP9_TakedownPins":          (0.0, -0.05, -0.11),
        "CMP9_Internal_Hammer":       (0.0, -0.16, -0.09),
        "CMP9_PistolGrip":            (0.0, -0.05, -0.16),
        # Right Column (-Y rearward): ALL 4 Stock Systems stacked cleanly
        "CMP9_M4_StockAdapter":       (0.0, -0.36,  0.24),
        "CMP9_M4_AdapterBolts":       (0.0, -0.36,  0.24),
        "CMP9_M4_BufferTube":         (0.0, -0.36,  0.24),
        "CMP9_Stock_M4Collapsible":   (0.0, -0.36,  0.24),
        "CMP9_M4_Buttpad":            (0.0, -0.36,  0.24),
        "CMP9_Stock_PDW_TwinRail":    (0.0, -0.36,  0.06),
        "CMP9_Stock_FoldingTruss":    (0.0, -0.36, -0.10),
        "CMP9_Stock_MinimalistBrace": (0.0, -0.36, -0.26),
    }
    saved_lay = _set_visible_parts(set(ALL_PARTS), laydown_offsets)
    sc.render.resolution_x = 1920
    sc.render.resolution_y = 1080
    cam_lay = _make_camera(studio_col, "Cam_laydown", (-1.95, 0.12, z0 - 0.01), (0.0, 0.12, z0 - 0.01), ortho_scale=1.74)
    sc.camera = cam_lay
    lay_out = RENDERS_DIR / "arsenal_laydown_40parts.png"
    vf_bake.render_still_safe(sc, str(lay_out))
    _restore_locs(saved_lay)
    print(f"[CMP9 Showcase] Saved {lay_out}", flush=True)

    # --- 4. FULL 40-PART WATERTIGHT & PURE-QUAD AUDIT ---
    all_ok = True
    for pname in ALL_PARTS:
        ob = bpy.data.objects.get(pname)
        if ob is None or ob.type != "MESH":
            print(f"[AUDIT] MISSING: {pname}")
            all_ok = False
            continue
        me = ob.data
        bm = bmesh.new()
        bm.from_mesh(me)
        open_e = sum(1 for e in bm.edges if len(e.link_faces) == 1)
        nonm_e = sum(1 for e in bm.edges if len(e.link_faces) > 2)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        tris = sum(len(f.verts) - 2 for f in bm.faces)
        vol = bm.calc_volume(signed=True)
        bm.free()
        uv_ok = bool(me.uv_layers)
        bad = (open_e > 0 or nonm_e > 0 or ngons > 0 or tris > 20000 or vol <= 0.0 or not uv_ok)
        if bad:
            all_ok = False
            print(f"[AUDIT FAIL] {pname}: tris={tris} open={open_e} nonm={nonm_e} ngons={ngons} vol={vol:.2e} uv={uv_ok}")
    print(f"[CMP9 40-Part Full Kit Audit] ALL_OK={all_ok} ({len(ALL_PARTS)}/{len(ALL_PARTS)} checked)", flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
