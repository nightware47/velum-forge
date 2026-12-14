"""Custom High-Resolution Cycles GPU Inspection Sheet for the Modular Caracal CMP 9 / CMP 9K.

Renders a comprehensive 8-tile high-res inspection sheet (`renders/modular_macro_sheet.png`):
  1. Left Full Profile — Hero Tactical Suppressed CMP 9 (PDW Stock, Micro Red Dot, Vertical Grip, 30rd Mag)
  2. Right Full Profile — Hero Tactical Suppressed CMP 9 (Ejection Port + BCG, Right Ambi Controls)
  3. Alternate Loadout A — Classic CMP 9K (6" Barrel, K M-LOK Handguard, Flash Hider, Deployed BUIS, Folding Truss Stock)
  4. Alternate Loadout B — Tactical Carbine (EOTech EXPS, AFG-2 Angled Grip, M4 Collapsible Stock, 20rd Compact Mag)
  5. Alternate Loadout C — Minimalist Brace + Field-Strip Internals View (Exposed Blowback BCG & Hammer!)
  6. Macro Close-Up: Left Receiver UAE Rollmarks (`CARACAL / CMP-9 / CAL. 9 X 19 / MADE IN UAE`) & Stippled Grip
  7. Macro Close-Up: Right Receiver Ejection Port (`CAL 9X19` BCG), Chevron Grooves & Ambi Controls
  8. Full Modular Arsenal Laydown (All 31 Detachable CAD Parts Laid Out Cleanly!)

Launch strictly via: `vforge run examples/cmp9_smg/render_modular_showcase.py --blend examples/cmp9_smg/cmp9_smg.blend`
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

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
    "CMP9_UpperReceiver", "CMP9_LowerReceiver", "CMP9_Controls", "CMP9_ChargingHandle",
    "CMP9_Internal_BCG", "CMP9_Internal_Hammer",
    "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std", "CMP9_Muzzle_Suppressor", "CMP9_UnderRail_7Slot",
    "CMP9_Optic_RedDot_Body", "CMP9_Optic_RedDot_Glass",
    "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded",
    "CMP9_Foregrip_Vertical", "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo",
    "CMP9_Stock_PDW_TwinRail",
    "CMP9K_Barrel_6in", "CMP9K_Handguard_MLOK", "CMP9_Muzzle_FlashHider",
    "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass",
    "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
    "CMP9_Foregrip_AFG2", "CMP9_Mag_20rd",
    "CMP9_Stock_FoldingTruss", "CMP9_Stock_M4Collapsible", "CMP9_Stock_MinimalistBrace",
]


def _setup_studio_lighting(sc: bpy.types.Scene) -> bpy.types.Collection:
    studio_col = vf_core.fresh_collection("_CMP9_Showcase_Studio")
    # Clean neutral light studio world
    world = bpy.data.worlds.get("_CMP9_Studio_World") or bpy.data.worlds.new("_CMP9_Studio_World")
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (0.34, 0.36, 0.40, 1.0)
    bg.inputs["Strength"].default_value = 0.70
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    sc.world = world

    # Crisp 3-point softbox key/rim/fill lighting to highlight CNC chamfers & anodized metal
    lights = [
        ("Key_LeftTop",  (-1.1, 0.35, 0.95), (0.0, 0.22, 0.20), 65.0, 0.95, (1.0, 0.99, 0.97)),
        ("Key_RightTop", (1.1,  0.35, 0.95), (0.0, 0.22, 0.20), 65.0, 0.95, (0.97, 0.99, 1.0)),
        ("Rim_Overhead", (0.0,  0.22, 1.45), (0.0, 0.22, 0.20), 55.0, 1.25, (1.0, 1.0, 1.0)),
        ("Fill_Low",     (0.0,  0.25, -0.55), (0.0, 0.22, 0.20), 22.0, 1.40, (0.85, 0.90, 1.0)),
    ]
    for lname, loc, tgt, energy, sz, col in lights:
        ld = bpy.data.lights.new(lname, type="AREA")
        ld.energy = energy
        ld.size = sz
        ld.color = col
        lo = bpy.data.objects.new(lname, ld)
        lo.location = loc
        direction = Vector(tgt) - Vector(loc)
        lo.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        lo.visible_glossy = True
        studio_col.objects.link(lo)
    return studio_col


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
    direction = Vector(tgt) - Vector(loc)
    co.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    studio_col.objects.link(co)
    return co


def _set_visible_parts(visible_names: set[str], overrides: dict[str, tuple[float, float, float]] | None = None) -> dict[str, Vector]:
    """Show strictly `visible_names`, optionally offsetting positions; returns original locations for restore."""
    # Ensure both collections are visible in view layer
    for cname in ("CMP9_SMG", "CMP9_Hero_Suppressed", "CMP9_Modular_Attachments"):
        c = bpy.data.collections.get(cname)
        if c is not None:
            vf_core.set_collection_visible(c, True)
    saved_locs: dict[str, Vector] = {}
    for pname in ALL_PARTS:
        ob = bpy.data.objects.get(pname)
        if ob is None:
            continue
        saved_locs[pname] = ob.location.copy()
        vis = pname in visible_names
        ob.hide_viewport = not vis
        ob.hide_render = not vis
        if overrides and pname in overrides:
            ob.location = Vector(overrides[pname])
        else:
            ob.location = Vector((0.0, 0.0, 0.0))
    bpy.context.view_layer.update()
    return saved_locs


def _restore_locs(saved_locs: dict[str, Vector]) -> None:
    for pname, loc in saved_locs.items():
        ob = bpy.data.objects.get(pname)
        if ob is not None:
            ob.location = loc


def _compose_sheet_via_venv(tiles: list[tuple[str, Path]], out_path: Path) -> None:
    """Compose 2x4 contact sheet using repo .venv Pillow (works cleanly under --factory-startup Blender 5.3)."""
    py_venv = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    payload = json.dumps([[t, str(p)] for t, p in tiles])
    comp_code = (
        "import json, sys; from PIL import Image, ImageDraw, ImageFont; "
        "tiles=json.loads(sys.argv[1]); out=sys.argv[2]; tw,th,pad,hdr=1280,720,16,38; "
        "c=Image.new('RGB',(2*tw+3*pad,4*(th+hdr)+5*pad),(16,19,25)); d=ImageDraw.Draw(c); "
        "fnt=ImageFont.truetype('arialbd.ttf',22); "
        "[ (d.rectangle([pad+(i%2)*(tw+pad),pad+(i//2)*(th+hdr+pad),pad+(i%2)*(tw+pad)+tw,pad+(i//2)*(th+hdr+pad)+hdr],fill=(28,34,46)), "
        "d.text((pad+(i%2)*(tw+pad)+14,pad+(i//2)*(th+hdr+pad)+7),t,fill=(238,242,248),font=fnt), "
        "c.paste(Image.open(p).convert('RGB').resize((tw,th),Image.Resampling.LANCZOS),(pad+(i%2)*(tw+pad),pad+(i//2)*(th+hdr+pad)+hdr))) "
        "for i,(t,p) in enumerate(tiles) ]; c.save(out,format='PNG')"
    )
    subprocess.check_call([str(py_venv), "-c", comp_code, payload, str(out_path)], cwd=str(REPO_ROOT))


def main() -> int:
    # Auto-open primary `cmp9_smg.blend` if invoked without `--blend` so we NEVER silently render blank gray frames!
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
    sc.cycles.samples = 48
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

    # Determine actual Z shift stored on LowerReceiver
    lower_ob = bpy.data.objects.get("CMP9_LowerReceiver")
    z0 = float(lower_ob.get("vf_z_shift", D.Z_GROUND_SHIFT)) if lower_ob else D.Z_GROUND_SHIFT

    hero_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", "CMP9_Controls", "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std",
        "CMP9_Muzzle_Suppressor", "CMP9_UnderRail_7Slot", "CMP9_Optic_RedDot_Body", "CMP9_Optic_RedDot_Glass",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_Foregrip_Vertical",
        "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Stock_PDW_TwinRail",
    }
    k_folding_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", "CMP9_Controls", "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9K_Barrel_6in", "CMP9K_Handguard_MLOK",
        "CMP9_Muzzle_FlashHider", "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
        "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Stock_FoldingTruss",
    }
    carbine_eotech_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", "CMP9_Controls", "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std",
        "CMP9_Muzzle_FlashHider", "CMP9_UnderRail_7Slot", "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_Foregrip_AFG2",
        "CMP9_PistolGrip", "CMP9_Mag_20rd", "CMP9_Stock_M4Collapsible",
    }
    fieldstrip_brace_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver", "CMP9_Controls", "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std",
        "CMP9_Muzzle_FlashHider", "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
        "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Stock_MinimalistBrace",
    }

    tiles: list[tuple[str, Path]] = []
    shots = [
        ("01_hero_left",  "1. HERO LOADOUT (LEFT) — Suppressed CMP 9 + Micro Red Dot + VFG + PDW Stock",
         hero_set, None, (-1.15, 0.22, z0 - 0.01), (0.0, 0.22, z0 - 0.01), None, 0.96),
        ("02_hero_right", "2. HERO LOADOUT (RIGHT) — Ejection Port / BCG + Right Ambi Controls",
         hero_set, None, (1.15, 0.22, z0 - 0.01), (0.0, 0.22, z0 - 0.01), None, 0.96),
        ("03_alt_cmp9k",  "3. MODULAR LOADOUT A — CMP 9K (6\" Barrel + K M-LOK + Flash Hider + Folding Truss + BUIS)",
         k_folding_set,
         {"CMP9_Muzzle_FlashHider": (0.0, D.Y_MUZZLE_K - D.Y_MUZZLE_STD, 0.0),
          "CMP9_BUIS_Front_Deployed": (0.0, D.Y_BUIS_FRONT_K - D.Y_BUIS_FRONT_STD, 0.0)},
         (-1.15, 0.08, z0 - 0.02), (0.0, 0.08, z0 - 0.02), None, 0.72),
        ("04_alt_eotech", "4. MODULAR LOADOUT B — Carbine Holo (EOTech EXPS + AFG-2 + M4 Stock + 20rd Mag)",
         carbine_eotech_set, None, (-1.15, 0.13, z0 - 0.01), (0.0, 0.13, z0 - 0.01), None, 0.84),
        ("05_fieldstrip", "5. FIELD-STRIP & MINIMALIST BRACE — Detachable BCG, Charging Handle, Hammer, Mag & Brace",
         fieldstrip_brace_set,
         {"CMP9_UpperReceiver": (0.0, 0.0, 0.095),
          "CMP9_Barrel_Std_9in": (0.0, 0.0, 0.095),
          "CMP9_Handguard_Std": (0.0, 0.0, 0.095),
          "CMP9_Muzzle_FlashHider": (0.0, 0.0, 0.095),
          "CMP9_BUIS_Front_Deployed": (0.0, 0.0, 0.095),
          "CMP9_BUIS_Rear_Deployed": (0.0, 0.0, 0.095),
          "CMP9_ChargingHandle": (0.0, -0.045, 0.095),
          "CMP9_Internal_BCG": (0.0, 0.0, 0.042),
          "CMP9_Mag_30rd": (0.0, 0.016, -0.055),
          "CMP9_Mag_30rd_Ammo": (0.0, 0.016, -0.055)},
         (-1.15, 0.12, z0 + 0.01), (0.0, 0.12, z0 + 0.01), None, 0.86),
        ("06_macro_left", "6. MACRO: LEFT UAE ROLLMARKS, CONTROLS & STIPPLED GRIP",
         hero_set, None, (-0.34, 0.115, z0 - 0.045), (0.0, 0.115, z0 - 0.045), 65.0, None),
        ("07_macro_right", "7. MACRO: RIGHT EJECTION PORT (CAL 9X19 BCG), CHEVRONS & AMBI CONTROLS",
         hero_set, None, (0.34, 0.125, z0 - 0.025), (0.0, 0.125, z0 - 0.025), 65.0, None),
        ("08_macro_front", "8. MACRO 3/4 FRONT — OCTAGONAL M-LOK, RUBY RED DOT, SUPPRESSOR & VERTICAL GRIP",
         hero_set, None, (-0.52, 0.72, z0 + 0.18), (0.0, 0.24, z0 + 0.00), 50.0, None),
    ]

    for slug, title, vis_set, ovs, cloc, ctgt, lens, osc in shots:
        saved = _set_visible_parts(vis_set, ovs)
        cam = _make_camera(studio_col, f"Cam_{slug}", cloc, ctgt, lens_mm=lens or 55.0, ortho_scale=osc)
        sc.camera = cam
        out_p = RENDERS_DIR / f"showcase_{slug}.png"
        vf_bake.render_still_safe(sc, str(out_p))
        tiles.append((title, out_p))
        _restore_locs(saved)

    # Compose 2x4 high-res contact sheet via repo .venv Pillow
    sheet_out = RENDERS_DIR / "modular_macro_sheet.png"
    _compose_sheet_via_venv(tiles, sheet_out)
    print(f"[CMP9 Showcase] Saved {sheet_out}", flush=True)

    # Render Bonus Armory Flat-Lay showing ALL 31 Detachable Modular CAD Parts neatly separated with zero overlap!
    laydown_offsets: dict[str, tuple[float, float, float]] = {
        # Row 1 (Top, Z + 0.25): Optics & Backup Iron Sights (spaced cleanly left->right)
        "CMP9_BUIS_Front_Folded":     (0.0,  0.22,  0.24),
        "CMP9_Optic_RedDot_Body":     (0.0,  0.24,  0.22),
        "CMP9_Optic_RedDot_Glass":    (0.0,  0.24,  0.22),
        "CMP9_Optic_EOTech_Body":     (0.0,  0.04,  0.22),
        "CMP9_Optic_EOTech_Glass":    (0.0,  0.04,  0.22),
        "CMP9_BUIS_Front_Deployed":   (0.0, -0.34,  0.24),
        "CMP9_BUIS_Rear_Deployed":    (0.0, -0.06,  0.24),
        "CMP9_BUIS_Rear_Folded":      (0.0, -0.20,  0.24),
        # Row 2 (Upper Mid, Z + 0.15): Muzzle Devices & Both Barrels (9" + 6")
        "CMP9_Muzzle_Suppressor":     (0.0,  0.14,  0.14),
        "CMP9_Muzzle_FlashHider":     (0.0,  0.05,  0.14),
        "CMP9_Barrel_Std_9in":        (0.0, -0.02,  0.14),
        "CMP9K_Barrel_6in":           (0.0, -0.32,  0.14),
        # Row 3 (Mid-Upper, Z + 0.04): Both Octagonal Handguards + Upper Receiver + Charging Handle + BCG
        "CMP9_Handguard_Std":         (0.0,  0.22,  0.03),
        "CMP9K_Handguard_MLOK":       (0.0,  0.04,  0.03),
        "CMP9_UpperReceiver":         (0.0, -0.04,  0.03),
        "CMP9_ChargingHandle":        (0.0, -0.10,  0.08),
        "CMP9_Internal_BCG":          (0.0, -0.32,  0.03),
        # Row 4 (Lower Mid, Z - 0.07): Under-Rail, Foregrips, Lower Receiver, Hammer, Pistol Grip, 30rd & 20rd Mags
        "CMP9_UnderRail_7Slot":       (0.0,  0.28, -0.03),
        "CMP9_Foregrip_Vertical":     (0.0,  0.28, -0.06),
        "CMP9_Foregrip_AFG2":         (0.0,  0.12, -0.06),
        "CMP9_Mag_20rd":              (0.0,  0.18, -0.10),
        "CMP9_Mag_30rd":              (0.0,  0.06, -0.10),
        "CMP9_Mag_30rd_Ammo":         (0.0,  0.06, -0.10),
        "CMP9_LowerReceiver":         (0.0, -0.04, -0.08),
        "CMP9_Controls":              (0.0, -0.04, -0.08),
        "CMP9_Internal_Hammer":       (0.0, -0.15, -0.06),
        "CMP9_PistolGrip":            (0.0, -0.04, -0.13),
        # Right Column (-Y rearward): ALL 4 Detachable Rear-1913 Stocks stacked cleanly with zero overlap!
        "CMP9_Stock_PDW_TwinRail":    (0.0, -0.34,  0.20),
        "CMP9_Stock_FoldingTruss":    (0.0, -0.34,  0.05),
        "CMP9_Stock_M4Collapsible":   (0.0, -0.34, -0.11),
        "CMP9_Stock_MinimalistBrace": (0.0, -0.34, -0.26),
    }
    saved_lay = _set_visible_parts(set(ALL_PARTS), laydown_offsets)
    sc.render.resolution_x = 1920
    sc.render.resolution_y = 1080
    cam_lay = _make_camera(studio_col, "Cam_laydown", (-1.85, 0.14, z0 - 0.01), (0.0, 0.14, z0 - 0.01), ortho_scale=1.64)
    sc.camera = cam_lay
    lay_out = RENDERS_DIR / "arsenal_laydown_31parts.png"
    vf_bake.render_still_safe(sc, str(lay_out))
    _restore_locs(saved_lay)
    print(f"[CMP9 Showcase] Saved {lay_out}", flush=True)

    # Audit ALL 31 modular parts (hero + alternate) for watertightness, zero ngons, zero UV errors, <=20k tris
    import bmesh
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
        tris = len(bm.faces)
        vol = bm.calc_volume(signed=True)
        bm.free()
        uv_ok = bool(me.uv_layers)
        bad = (open_e > 0 or nonm_e > 0 or ngons > 0 or tris > 20000 or vol <= 0.0 or not uv_ok)
        if bad:
            all_ok = False
            print(f"[AUDIT FAIL] {pname}: tris={tris} open={open_e} nonm={nonm_e} ngons={ngons} vol={vol:.2e} uv={uv_ok}")
    print(f"[CMP9 31-Part Full Kit Audit] ALL_OK={all_ok} (31/31 checked)", flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
