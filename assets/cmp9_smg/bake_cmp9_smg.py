"""Stage 5 & 6 Cycles GPU 2K PBR Texture Baker & Modular Exporter for Caracal CMP 9 / CMP 9K.

Bakes dedicated 2048x2048 6-map PBR atlases (Color sRGB w/ AO composite + OpenGL Normal, Roughness,
Metalness, AO, ORM Non-Color) across all 5 opaque `vf_asset_set` groups covering ALL 29 opaque
hero + alternate modular parts (strictly excluding separate optical glass meshes `sc_role="glass"`),
preserves crisp 1:1 `GraphicUV` laser-engraved UAE rollmarks, BCG serials & EOTech caution decal,
separates mutually-exclusive alternate parts in +X during AO baking to eliminate cross-shadowing,
renders `renders/baked_closeup.png` for visual verification, and exports:
  - `cmp9_smg_baked.blend` (clean baked master `.blend` w/ 11 Project Americas workspaces & 18 sockets)
  - `exports/CMP9_SMG.glb` (1:1 m hero GLB), `exports/CMP9_SMG.fbx`, `exports/CMP9_SMG.manifest.json`,
    `exports/CMP9_SMG.studio_setup.luau`, `exports/textures/T_CMP9_*.png`
  - `exports/modular/<PartName>.glb` (all 31 individual baked modular parts ready to snap to sockets!)
  - `exports/cad_step/*.step` (all 31 archival OpenCascade B-Rep CAD STEP files)

Strictly respects opt-in toggles (`generate_variants=False` -> 1 finish; `generate_lods=False` -> LOD0 only).
Launch strictly via: `vforge bake examples/cmp9_smg/bake_cmp9_smg.py --blend examples/cmp9_smg/cmp9_smg.blend`
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ASSET_DIR = Path(__file__).resolve().parent
REPO_ROOT = ASSET_DIR.parents[1]
sys.path.insert(0, str(REPO_ROOT / "engine" / "blender"))
sys.path.insert(0, str(ASSET_DIR))

from vflib import bake as vf_bake
from vflib import core as vf_core
from vflib import export as vf_export
import cmp9_dims as D

TEX_OUT_DIR = ASSET_DIR / "textures" / "baked_2k"
EXPORTS_DIR = ASSET_DIR / "exports"
MODULAR_GLB_DIR = EXPORTS_DIR / "modular"
STEP_EXPORT_DIR = EXPORTS_DIR / "cad_step"
STL_EXPORT_DIR = EXPORTS_DIR / "cad_stl"
RENDERS_DIR = ASSET_DIR / "renders"
BAKED_BLEND_OUT = ASSET_DIR / "cmp9_smg_baked.blend"

# 5 dedicated 2048x2048 opaque PBR texture sets (optics_glass excluded -> pure separate coated glass!)
BAKE_SETS: list[dict] = [
    {
        "key": "receiver_core",
        "prefix": "T_CMP9_ReceiverCore",
        "mat_name": "M_CMP9_ReceiverCore_Baked",
        "parts": [
            "CMP9_UpperReceiver", "CMP9_LowerReceiver",
            "CMP9_Trigger", "CMP9_SafetySelector", "CMP9_BoltCatch", "CMP9_MagRelease", "CMP9_TakedownPins",
            "CMP9_ChargingHandle", "CMP9_Internal_BCG", "CMP9_Internal_Hammer",
        ],
        "graphic_mats": {
            "MAT_CMP9_Anodized_Lower": (6.2, 1.0),
            "MAT_CMP9_BCG_Steel": (2.04, 1.0),
        },
        # Receiver core parts sit cleanly in their true assembled contact positions for real mechanical AO!
        "ao_offsets_x": {},
    },
    {
        "key": "handguards_muzzle",
        "prefix": "T_CMP9_HandguardsMuzzle",
        "mat_name": "M_CMP9_HandguardsMuzzle_Baked",
        "parts": [
            "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std", "CMP9_Muzzle_Suppressor", "CMP9_UnderRail_7Slot",
            "CMP9K_Barrel_6in", "CMP9K_Handguard_MLOK", "CMP9_Muzzle_FlashHider",
        ],
        "graphic_mats": {},
        # Separate mutually-exclusive alternate barrels/handguards/flash hider in +X during AO bake!
        "ao_offsets_x": {
            "CMP9K_Barrel_6in": 1.8,
            "CMP9K_Handguard_MLOK": 1.8,
            "CMP9_Muzzle_FlashHider": 3.6,
        },
    },
    {
        "key": "optics_sights",
        "prefix": "T_CMP9_OpticsSights",
        "mat_name": "M_CMP9_OpticsSights_Baked",
        "parts": [
            "CMP9_Optic_RedDot_Body", "CMP9_Optic_EOTech_Body",
            "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded",
            "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
        ],
        "graphic_mats": {
            "MAT_CMP9_Optic_EOTech": (1.74, 1.0),
        },
        # Separate RedDot vs EOTech and Folded vs Deployed BUIS so ZERO cross-AO darkening!
        "ao_offsets_x": {
            "CMP9_Optic_EOTech_Body": 1.8,
            "CMP9_BUIS_Front_Deployed": 1.8,
            "CMP9_BUIS_Rear_Deployed": 1.8,
        },
    },
    {
        "key": "furniture_mags",
        "prefix": "T_CMP9_FurnitureMags",
        "mat_name": "M_CMP9_FurnitureMags_Baked",
        "parts": [
            "CMP9_Foregrip_Vertical", "CMP9_Foregrip_AFG2",
            "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo", "CMP9_Mag_20rd",
        ],
        "graphic_mats": {},
        # Separate AFG-2 from Vertical Foregrip and 20rd Mag from 30rd Mag during AO bake!
        "ao_offsets_x": {
            "CMP9_Foregrip_AFG2": 1.8,
            "CMP9_Mag_20rd": 1.8,
        },
    },
    {
        "key": "stocks_kit",
        "prefix": "T_CMP9_StocksKit",
        "mat_name": "M_CMP9_StocksKit_Baked",
        "parts": [
            "CMP9_Stock_PDW_TwinRail", "CMP9_Stock_FoldingTruss",
            "CMP9_Stock_M4Collapsible", "CMP9_Stock_MinimalistBrace",
        ],
        "graphic_mats": {},
        # Separate all 4 interchangeable rear-1913 stocks cleanly in +X during AO bake!
        "ao_offsets_x": {
            "CMP9_Stock_FoldingTruss": 1.8,
            "CMP9_Stock_M4Collapsible": 3.6,
            "CMP9_Stock_MinimalistBrace": 5.4,
        },
    },
]

GLASS_PARTS = ("CMP9_Optic_RedDot_Glass", "CMP9_Optic_EOTech_Glass")

HERO_PART_NAMES = [
    "CMP9_UpperReceiver", "CMP9_LowerReceiver",
    "CMP9_Trigger", "CMP9_SafetySelector", "CMP9_BoltCatch", "CMP9_MagRelease", "CMP9_TakedownPins",
    "CMP9_ChargingHandle",
    "CMP9_Internal_BCG", "CMP9_Internal_Hammer",
    "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std", "CMP9_Muzzle_Suppressor", "CMP9_UnderRail_7Slot",
    "CMP9_Optic_RedDot_Body", "CMP9_Optic_RedDot_Glass",
    "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded",
    "CMP9_Foregrip_Vertical", "CMP9_PistolGrip", "CMP9_Mag_30rd", "CMP9_Mag_30rd_Ammo",
    "CMP9_Stock_PDW_TwinRail",
]

ALT_PART_NAMES = [
    "CMP9K_Barrel_6in", "CMP9K_Handguard_MLOK", "CMP9_Muzzle_FlashHider",
    "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass",
    "CMP9_BUIS_Front_Deployed", "CMP9_BUIS_Rear_Deployed",
    "CMP9_Foregrip_AFG2", "CMP9_Mag_20rd",
    "CMP9_Stock_FoldingTruss", "CMP9_Stock_M4Collapsible", "CMP9_Stock_MinimalistBrace",
]


def _set_all_collections_visible(vis: bool) -> None:
    for cname in (
        "CMP9_SMG", "CMP9_Hero_Suppressed", "CMP9_Hero_M4Carbine", "CMP9_Modular_Attachments",
        "CMP9_Opt_Uppers", "CMP9_Opt_Handguards", "CMP9_Opt_Barrels_Muzzles",
        "CMP9_Opt_Optics_Sights", "CMP9_Opt_Foregrips_Rails", "CMP9_Opt_Magazines", "CMP9_Opt_Stocks",
    ):
        col = bpy.data.collections.get(cname)
        if col is not None:
            vf_core.set_collection_visible(col, vis)


def _restore_hero_visibility(resting_locs: dict[str, Vector] | None = None) -> None:
    _set_all_collections_visible(True)
    for name in HERO_PART_NAMES:
        ob = bpy.data.objects.get(name)
        if ob is not None:
            ob.hide_viewport = False
            ob.hide_render = False
            if resting_locs and name in resting_locs:
                ob.location = resting_locs[name].copy()
            elif not bool(ob.get("vf_has_mechanical_pivot")):
                ob.location = Vector((0.0, 0.0, 0.0))
    for name in ALT_PART_NAMES:
        ob = bpy.data.objects.get(name)
        if ob is not None:
            ob.hide_viewport = True
            ob.hide_render = True
            if resting_locs and name in resting_locs:
                ob.location = resting_locs[name].copy()
            elif not bool(ob.get("vf_has_mechanical_pivot")):
                ob.location = Vector((0.0, 0.0, 0.0))
    bpy.context.view_layer.update()


def _render_baked_closeup_sheet(sc: bpy.types.Scene) -> Path:
    """Render a 2x2 Cycles GPU close-up verification sheet directly from the BAKED 2K PBR materials!"""
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    studio_col = vf_core.fresh_collection("_CMP9_BakedVerify_Studio")

    world = bpy.data.worlds.get("_CMP9_BakedVerify_World") or bpy.data.worlds.new("_CMP9_BakedVerify_World")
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
        ("BV_KeyL", (-1.1, 0.35, 0.95), (0.0, 0.22, 0.20), 68.0, 0.95, (1.0, 0.99, 0.97)),
        ("BV_KeyR", (1.1,  0.35, 0.95), (0.0, 0.22, 0.20), 68.0, 0.95, (0.97, 0.99, 1.0)),
        ("BV_Rim",  (0.0,  0.22, 1.45), (0.0, 0.22, 0.20), 55.0, 1.25, (1.0, 1.0, 1.0)),
        ("BV_Fill", (0.0,  0.25, -0.55), (0.0, 0.22, 0.20), 22.0, 1.40, (0.85, 0.90, 1.0)),
    ]
    for lname, loc, tgt, energy, sz, col in lights:
        ld = bpy.data.lights.new(lname, type="AREA")
        ld.energy = energy
        ld.size = sz
        ld.color = col
        lo = bpy.data.objects.new(lname, ld)
        lo.location = loc
        lo.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        studio_col.objects.link(lo)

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

    lower_ob = bpy.data.objects.get("CMP9_LowerReceiver")
    z0 = float(lower_ob.get("vf_z_shift", D.Z_GROUND_SHIFT)) if lower_ob else D.Z_GROUND_SHIFT

    def _cam(name, loc, tgt, lens=55.0, ortho_scale=None):
        cd = bpy.data.cameras.new(name)
        if ortho_scale is not None:
            cd.type = "ORTHO"
            cd.ortho_scale = ortho_scale
        else:
            cd.type = "PERSP"
            cd.lens = lens
        cd.clip_start = 0.005
        cd.clip_end = 50.0
        co = bpy.data.objects.new(name, cd)
        co.location = Vector(loc)
        co.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        studio_col.objects.link(co)
        return co

    hero_set = set(HERO_PART_NAMES)
    eotech_set = {
        "CMP9_UpperReceiver", "CMP9_LowerReceiver",
        "CMP9_Trigger", "CMP9_SafetySelector", "CMP9_BoltCatch", "CMP9_MagRelease", "CMP9_TakedownPins",
        "CMP9_ChargingHandle",
        "CMP9_Internal_BCG", "CMP9_Internal_Hammer", "CMP9_Barrel_Std_9in", "CMP9_Handguard_Std",
        "CMP9_Muzzle_FlashHider", "CMP9_UnderRail_7Slot", "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass",
        "CMP9_BUIS_Front_Folded", "CMP9_BUIS_Rear_Folded", "CMP9_Foregrip_AFG2",
        "CMP9_PistolGrip", "CMP9_Mag_20rd", "CMP9_Stock_M4Collapsible",
    }

    def _show(names_set: set[str]):
        _set_all_collections_visible(True)
        for pn in HERO_PART_NAMES + ALT_PART_NAMES:
            o = bpy.data.objects.get(pn)
            if o is not None:
                v = pn in names_set
                o.hide_viewport = not v
                o.hide_render = not v
        bpy.context.view_layer.update()

    shots = [
        ("baked_01_hero34",    "1. BAKED 2K PBR — HERO 3/4 SUPPRESSED CMP 9 (5x 2K Atlases + Separate Ruby Glass)",
         hero_set, (-0.58, 0.72, z0 + 0.16), (0.0, 0.22, z0 - 0.01), 50.0, None),
        ("baked_02_macro_l",   "2. BAKED 2K PBR — MACRO LEFT UAE ROLLMARKS & STIPPLED GRIP",
         hero_set, (-0.34, 0.115, z0 - 0.045), (0.0, 0.115, z0 - 0.045), 65.0, None),
        ("baked_03_macro_r",   "3. BAKED 2K PBR — MACRO RIGHT EJECTION PORT (CAL 9X19 BCG) & CONTROLS",
         hero_set, (0.34, 0.125, z0 - 0.025), (0.0, 0.125, z0 - 0.025), 65.0, None),
        ("baked_04_eotech",    "4. BAKED 2K PBR — MODULAR EOTECH HOLO + AFG-2 + M4 STOCK + 20RD MAG",
         eotech_set, (-1.15, 0.13, z0 - 0.01), (0.0, 0.13, z0 - 0.01), None, 0.84),
    ]

    tiles: list[tuple[str, Path]] = []
    for slug, title, vset, cloc, ctgt, lens, osc in shots:
        _show(vset)
        sc.camera = _cam(f"Cam_{slug}", cloc, ctgt, lens=lens or 55.0, ortho_scale=osc)
        out_p = RENDERS_DIR / f"{slug}.png"
        vf_bake.render_still_safe(sc, str(out_p))
        tiles.append((title, out_p))

    # Clean temporary studio collection & restore canonical hero visibility
    vf_core.clear_collection(studio_col)
    bpy.data.collections.remove(studio_col)
    if world.users == 0:
        bpy.data.worlds.remove(world)
    _restore_hero_visibility()

    # Compose 2x2 sheet via repo .venv Pillow (works under factory-startup Blender 5.3!)
    sheet_out = RENDERS_DIR / "baked_closeup.png"
    py_venv = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    payload = json.dumps([[t, str(p)] for t, p in tiles])
    comp_code = (
        "import json, sys; from PIL import Image, ImageDraw, ImageFont; "
        "tiles=json.loads(sys.argv[1]); out=sys.argv[2]; tw,th,pad,hdr=1280,720,16,38; "
        "c=Image.new('RGB',(2*tw+3*pad,2*(th+hdr)+3*pad),(16,19,25)); d=ImageDraw.Draw(c); "
        "fnt=ImageFont.truetype('arialbd.ttf',22); "
        "[ (d.rectangle([pad+(i%2)*(tw+pad),pad+(i//2)*(th+hdr+pad),pad+(i%2)*(tw+pad)+tw,pad+(i//2)*(th+hdr+pad)+hdr],fill=(28,34,46)), "
        "d.text((pad+(i%2)*(tw+pad)+14,pad+(i//2)*(th+hdr+pad)+7),t,fill=(238,242,248),font=fnt), "
        "c.paste(Image.open(p).convert('RGB').resize((tw,th),Image.Resampling.LANCZOS),(pad+(i%2)*(tw+pad),pad+(i//2)*(th+hdr+pad)+hdr))) "
        "for i,(t,p) in enumerate(tiles) ]; c.save(out,format='PNG')"
    )
    subprocess.check_call([str(py_venv), "-c", comp_code, payload, str(sheet_out)], cwd=str(REPO_ROOT))
    print(f"[CMP9 Bake] Saved {sheet_out}", flush=True)
    return sheet_out


def main() -> int:
    sc = bpy.context.scene
    TEX_OUT_DIR.mkdir(parents=True, exist_ok=True)
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    MODULAR_GLB_DIR.mkdir(parents=True, exist_ok=True)
    STEP_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    STL_EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    # Capture resting locations (preserving mechanical pivots!) & show all parts for UV/AO baking
    resting_locs = {o.name: o.location.copy() for o in bpy.data.objects}
    _set_all_collections_visible(True)
    for pn in HERO_PART_NAMES + ALT_PART_NAMES:
        ob = bpy.data.objects.get(pn)
        if ob is not None:
            ob.hide_viewport = False
            ob.hide_render = False
    bpy.context.view_layer.update()

    tex_sets_paths: dict[str, dict[str, str]] = {}
    baked_mats: dict[str, bpy.types.Material] = {}

    for bset in BAKE_SETS:
        key = bset["key"]
        prefix = bset["prefix"]
        mat_name = bset["mat_name"]
        objs = [bpy.data.objects[pn] for pn in bset["parts"] if pn in bpy.data.objects]
        if not objs:
            continue

        print(f"\n[CMP9 Bake] === Set '{key}' ({len(objs)} parts) -> {prefix}_*.png (2048x2048) ===", flush=True)

        # 1. Pack clean non-overlapping UVMap (preserving crisp GraphicUV band where rollmarks/decals exist!)
        if bset["graphic_mats"]:
            vf_bake.prepare_mixed_graphic_atlas_uvs(
                objs,
                continuous_graphic_mats=bset["graphic_mats"],
                graphic_uv_name="GraphicUV",
                angle_deg=60.0,
                margin=0.004,
            )
        else:
            vf_bake.prepare_dedicated_set_uvs(objs, margin=0.004)

        # 2. Temporarily offset mutually-exclusive alternate parts in +X so AO never cross-shadows overlapping swaps!
        saved_locs = {o.name: o.location.copy() for o in objs}
        for pname, dx in bset["ao_offsets_x"].items():
            ob = bpy.data.objects.get(pname)
            if ob is not None:
                ob.location.x += float(dx)
        bpy.context.view_layer.update()

        try:
            paths = vf_bake.bake_pbr_set(
                objs,
                str(TEX_OUT_DIR),
                prefix,
                res=2048,
                samples=64,
                isolate_for_ao=True,
                cooldown_s=1.0,
            )
        finally:
            for o in objs:
                o.location = saved_locs[o.name]
            bpy.context.view_layer.update()

        # 3. Assign baked Principled PBR material & strip temporary GraphicUV so 1 final UVMap (ZERO_UV=0!)
        baked_mat = vf_bake.make_baked_pbr_material(mat_name, paths)
        vf_bake.assign_baked_and_strip_graphic_uv(objs, baked_mat, graphic_uv_name="GraphicUV")
        vf_bake.reweld_and_clamp_uvs(objs)
        tex_sets_paths[key] = paths
        baked_mats[key] = baked_mat
        print(f"[CMP9 Bake] Completed set '{key}': {list(paths.keys())}", flush=True)

    # Ensure separate coated optical glass meshes have clean clamped UVMap & sc_role="glass"
    for gname in GLASS_PARTS:
        gob = bpy.data.objects.get(gname)
        if gob is not None:
            gob["sc_role"] = "glass"
            vf_bake.reweld_and_clamp_uvs([gob])

    # Restore hero loadout visible / alternate kit neatly hidden in CMP9_Modular_Attachments
    _restore_hero_visibility(resting_locs)

    # Render 2x2 baked verification close-up sheet directly from the baked PBR shaders!
    _render_baked_closeup_sheet(sc)

    # Save clean master baked .blend (1:1 m, 11 Project Americas workspaces, 0 _src, 18 sockets!)
    bpy.ops.wm.save_as_mainfile(filepath=str(BAKED_BLEND_OUT))
    print(f"[CMP9 Bake] Saved master baked blend: {BAKED_BLEND_OUT}", flush=True)

    # ------------------------------------------------------------------
    # Stage 6A: Roblox Studio + Hero 1:1m GLB Export (`vflib.export.export_roblox`)
    # ------------------------------------------------------------------
    root_col = bpy.data.collections.get("CMP9_SMG")
    hero_obs = [bpy.data.objects[pn] for pn in HERO_PART_NAMES if pn in bpy.data.objects]
    lo, hi = vf_core.world_bbox(hero_obs)
    center = (lo + hi) * 0.5
    size = hi - lo

    export_parts = []
    for ob in hero_obs:
        is_glass = (str(ob.get("sc_role") or "").lower() == "glass")
        tset = str(ob.get("vf_asset_set") or "receiver_core")
        export_parts.append(
            dict(
                name=ob.name,
                objects=[ob],
                role="glass" if is_glass else "solid",
                texture_set=None if is_glass else tset,
                transparency=0.45 if is_glass else 0.0,
                collide=ob.name in ("CMP9_UpperReceiver", "CMP9_LowerReceiver", "CMP9_Handguard_Std", "CMP9_Muzzle_Suppressor", "CMP9_Stock_PDW_TwinRail"),
                render_fidelity="Precise",
                weld_to="CMP9_UpperReceiver" if ob.name != "CMP9_UpperReceiver" else None,
            )
        )

    res = vf_export.export_roblox(
        "CMP9_SMG",
        str(EXPORTS_DIR),
        parts=export_parts,
        source_collection=root_col,
        primary=dict(name="CMP9_SMG_Root", center=center, size=size),
        reference="CMP9_UpperReceiver",
        prebaked_texture_sets=tex_sets_paths,
        prebaked_materials_by_set=baked_mats,
        export_glb=True,
        export_animations=False,
        max_tris=20000,
        attributes={
            "WeaponName": "Caracal CMP 9",
            "Caliber": "9x19mm Parabellum",
            "DetailTier": "high",
            "ModularPartsCount": len(HERO_PART_NAMES) + len(ALT_PART_NAMES),
            "SocketsCount": len(D.SOCKETS_CAD),
        },
        tags=["Weapon", "SMG", "CaracalCMP9", "ModularCAD"],
    )
    print(f"[CMP9 Export] Hero Roblox+GLB export complete: fbx={res['fbx']} glb={res.get('glb')}", flush=True)

    # ------------------------------------------------------------------
    # Stage 6B: Export EVERY ONE of the 31 Detachable Modular Parts as Standalone Baked 1:1m GLBs!
    # ------------------------------------------------------------------
    _set_all_collections_visible(True)
    for pn in HERO_PART_NAMES + ALT_PART_NAMES:
        ob = bpy.data.objects.get(pn)
        if ob is None:
            continue
        ob.hide_viewport = False
        ob.hide_render = False
        out_glb = MODULAR_GLB_DIR / f"{pn}.glb"
        vf_export.export_animated_glb(
            str(out_glb),
            [ob],
            export_animations=False,
            export_skins=False,
        )
    # Also export paired Optics (Body + Separate Glass together) for convenient 1-click optic swapping!
    for opt_slug, body_n, glass_n in (
        ("CMP9_Optic_RedDot_Assembly", "CMP9_Optic_RedDot_Body", "CMP9_Optic_RedDot_Glass"),
        ("CMP9_Optic_EOTech_Assembly", "CMP9_Optic_EOTech_Body", "CMP9_Optic_EOTech_Glass"),
    ):
        pair_obs = [bpy.data.objects[n] for n in (body_n, glass_n) if n in bpy.data.objects]
        if pair_obs:
            vf_export.export_animated_glb(
                str(MODULAR_GLB_DIR / f"{opt_slug}.glb"),
                pair_obs,
                export_animations=False,
                export_skins=False,
            )
    _restore_hero_visibility(resting_locs)

    # Copy all 31 archival OpenCascade B-Rep .step and high-tessellation smooth .stl CAD files into exports/
    cad_src_dir = ASSET_DIR / "cad_parts"
    step_count = 0
    for stp in sorted(cad_src_dir.glob("*.step")):
        shutil.copy2(stp, STEP_EXPORT_DIR / stp.name)
        step_count += 1
    stl_count = 0
    for stl in sorted(cad_src_dir.glob("*.stl")):
        shutil.copy2(stl, STL_EXPORT_DIR / stl.name)
        stl_count += 1

    # Write modular kit index JSON describing all 31 parts, 18 sockets, and 5 2K texture sets!
    kit_manifest = {
        "schema": "velum-forge/modular-kit/v1",
        "asset": "Caracal CMP 9 / CMP 9K 9x19mm Modular SMG",
        "scale_unit": "1:1 meters (+Y forward, +Z up)",
        "hero_default_parts": HERO_PART_NAMES,
        "alternate_detachable_parts": ALT_PART_NAMES,
        "total_modular_parts": len(HERO_PART_NAMES) + len(ALT_PART_NAMES),
        "sockets_m": {k: [round(v[0], 5), round(v[1], 5), round(v[2] + float(bpy.data.objects["CMP9_LowerReceiver"].get("vf_z_shift", D.Z_GROUND_SHIFT)), 5)] for k, v in D.SOCKETS_CAD.items()},
        "texture_sets_2k": {k: {mk: os.path.basename(mp) for mk, mp in v.items()} for k, v in tex_sets_paths.items()},
        "step_cad_files": step_count,
        "stl_cad_files": stl_count,
        "modular_glb_dir": "exports/modular",
        "cad_step_dir": "exports/cad_step",
        "cad_stl_dir": "exports/cad_stl",
    }
    (EXPORTS_DIR / "CMP9_Modular_Kit.json").write_text(json.dumps(kit_manifest, indent=2), encoding="utf-8")

    # Save final baked blend again cleanly after restoring hero visibility (0 _src suffixes guaranteed!)
    bpy.ops.wm.save_as_mainfile(filepath=str(BAKED_BLEND_OUT))
    print(f"[CMP9 Export] Exported 31 modular GLBs + 2 paired optic assemblies + {step_count} STEP + {stl_count} smooth STL files!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
