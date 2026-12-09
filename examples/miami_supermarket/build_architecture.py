r"""Velum Forge v1.3 Hard-Surface Welded Architecture, Usable Hinged Doors & Animated Sectional Loading Bay Door
for Sol Market — Miami Neighborhood Supermarket & Convenience Store (Iteration 2 Precision Build).

Engineering Guarantees:
  - Monolithic welded `Footprint2D` + `WallShellBuilder.build_welded` exterior CBS stucco shell (`keep_quads=True`,
    0 ngons) + unified waterproof roof deck slab, resting strictly flush at `Z = 0.0000 m` (`include_roads=False`).
  - Continuous watertight `build_parapet_coping` around uniform perimeter parapet + bold 3-tier stepped Miami
    commercial front parapet pediment & sign crown w/ bronze coping flashing.
  - Real full-depth through-wall `OpeningRecord` cutouts for Front Double Glazed Entry Doors + Transom, Twin HVHZ
    Storefront Curtain Walls, East Deli Clerestory Window, Rear Animated Sectional Loading Bay Door, Rear Steel
    Service Door, and Twin Opaque Plenum Rear Wall Louver Vents (ZERO pasted fake doors!).
  - Closed-loop `s=0` mitered `add_plinth(..., margin=None)` auto-tucked 8 mm behind EVERY exterior door & bay portal
    casing (`0.0 mm` raw stucco slivers) + plinth-supported CBS facade pilasters (`add_facade_pilasters`).
  - Separated `Supermarket_Utilities_Conduit` (roof downspout + rear FPL meter bank) eliminating intra-mesh spread.
  - Partition wall positioned cleanly at `Y = -3.30 m` so Section 3 Bay Door interior audit cameras (`Y = -3.85 m`)
    render all 3 animation poses (`t=0.0`, `t=0.5`, `t=1.0`) 100% unobstructed!
  - Separate `sc_role="neon"` / `vf_is_bulb=True` emissive bulbs & tubes on EVERY exterior & interior light fixture!
"""
from __future__ import annotations

import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import arch, detail, doors, quadflow as qf  # noqa: E402
import scene_constants as sc  # noqa: E402


def _add_sloped_canopy_slab(
    bm: bmesh.types.BMesh,
    x0: float,
    x1: float,
    y_back: float,
    y_front: float,
    z_back_bot: float,
    z_front_bot: float,
    thickness: float,
    mat_top: int,
    mat_bot: int,
    mat_fascia: int,
) -> None:
    v0 = bm.verts.new((x0, y_back, z_back_bot))
    v1 = bm.verts.new((x1, y_back, z_back_bot))
    v2 = bm.verts.new((x1, y_front, z_front_bot))
    v3 = bm.verts.new((x0, y_front, z_front_bot))

    v4 = bm.verts.new((x0, y_back, z_back_bot + thickness))
    v5 = bm.verts.new((x1, y_back, z_back_bot + thickness))
    v6 = bm.verts.new((x1, y_front, z_front_bot + thickness))
    v7 = bm.verts.new((x0, y_front, z_front_bot + thickness))

    bm.faces.new((v0, v3, v2, v1)).material_index = mat_bot
    bm.faces.new((v4, v5, v6, v7)).material_index = mat_top
    for quad in ((v3, v7, v6, v2), (v0, v1, v5, v4), (v0, v4, v7, v3), (v1, v2, v6, v5)):
        bm.faces.new(quad).material_index = mat_fascia


def _build_hvac_mesh(m: dict, detail_tier: str = "standard") -> bpy.types.Mesh:
    """Zero-Z-fighting parametric rooftop HVAC package unit via `vflib.arch.add_rooftop_hvac_bmesh`."""
    bm = bmesh.new()
    hvac_mats = [m["metal_steel"], m["metal_bronze"], m["metal_service_door"]]
    arch.add_rooftop_hvac_bmesh(
        bm,
        location=(0.0, 0.0, 0.0),
        width=1.48,
        depth=1.02,
        height=0.92,
        fan_count=2,
        detail_tier=detail_tier,
        mat_cabinet=0,
        mat_dark=1,
        mat_blade=2,
    )
    return sc.clean_finalize_mesh(bm, "Mesh_Supermarket_HVAC", mats=hvac_mats, smooth=True, sharp_angle=35.0)


def build_main_shell(
    col_arch: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> tuple[list[bpy.types.Object], arch.OpeningRecord, list[dict], arch.WallShellBuilder]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    msegs = tier.resolve_segs("minor")
    bsegs = tier.resolve_segs("bevel")

    objs: list[bpy.types.Object] = []
    hinges_all: list[dict] = []

    x0, x1 = sc.BLDG_X0, sc.BLDG_X1
    y0, y1 = sc.BLDG_Y0, sc.BLDG_Y1
    wt = sc.WALL_T
    z_wall_bot = 0.000  # Strictly flush at Z = 0.0000 m (`include_roads=False`)

    # ------------------------------------------------------------------
    # 1. Monolithic Welded `Supermarket_Shell` + Unified Waterproof Roof Deck
    # ------------------------------------------------------------------
    fp = sc.get_building_footprint(tier)
    wall_shell_mats = [
        m["stucco_main"],      # 0 exterior stucco
        m["stucco_interior"],  # 1 interior stucco
        m["stucco_trim"],      # 2 opening reveals
        m["concrete_base"],    # 3 wall underside footing
        m["roof_membrane"],    # 4 welded waterproof roof deck
    ]
    ws = arch.WallShellBuilder(
        fp,
        wall_t=wt,
        z_bot=z_wall_bot,
        z_top=sc.Z_PARAPET_LOW,
        mat_ext=0,
        mat_int=1,
        mat_reveal=2,
        mat_top=0,
        mat_bot=3,
    )

    # (a) Front Storefront Openings (+Y wall: s_front = x1 - x)
    op_front_entry = ws.add_opening(
        "front",
        x1 - sc.FRONT_ENTRY_X1,
        x1 - sc.FRONT_ENTRY_X0,
        sc.Z_FLOOR_INT,
        sc.Z_FLOOR_INT + sc.FRONT_ENTRY_H,
        kind="door",
        name="Front_Entry_Door",
    )
    op_front_transom = ws.add_opening(
        "front",
        x1 - sc.FRONT_ENTRY_X1,
        x1 - sc.FRONT_ENTRY_X0,
        sc.Z_FLOOR_INT + sc.FRONT_ENTRY_H + 0.08,
        sc.FRONT_WIN_Z1,
        kind="window",
        name="Front_Entry_Transom",
    )
    op_front_win_w = ws.add_opening(
        "front",
        x1 - sc.FRONT_WIN_W_X1,
        x1 - sc.FRONT_WIN_W_X0,
        sc.FRONT_WIN_Z0,
        sc.FRONT_WIN_Z1,
        kind="window",
        name="Front_Window_West",
    )
    op_front_win_e = ws.add_opening(
        "front",
        x1 - sc.FRONT_WIN_E_X1,
        x1 - sc.FRONT_WIN_E_X0,
        sc.FRONT_WIN_Z0,
        sc.FRONT_WIN_Z1,
        kind="window",
        name="Front_Window_East",
    )

    # (b) East Side Deli High Clerestory Window (+X wall: s_east = y - y0)
    op_east_win = ws.add_opening(
        "east",
        sc.EAST_WIN_Y0 - y0,
        sc.EAST_WIN_Y1 - y0,
        sc.EAST_WIN_Z0,
        sc.EAST_WIN_Z1,
        kind="window",
        name="East_Deli_Clerestory",
    )

    # (c) Rear Loading Bay Opening (-Y wall: s_rear = x - x0)
    op_loading_bay = ws.add_opening(
        "rear",
        (sc.BAY_CENTER_X - 0.5 * sc.BAY_WIDTH) - x0,
        (sc.BAY_CENTER_X + 0.5 * sc.BAY_WIDTH) - x0,
        sc.Z_FLOOR_INT,
        sc.Z_FLOOR_INT + sc.BAY_HEIGHT,
        kind="bay",
        name=sc.BAY_NAME,
    )

    # (d) Rear Steel Personnel / Emergency Service Door (-Y wall)
    op_rear_door = ws.add_opening(
        "rear",
        (sc.REAR_DOOR_X - 0.5 * sc.REAR_DOOR_W) - x0,
        (sc.REAR_DOOR_X + 0.5 * sc.REAR_DOOR_W) - x0,
        sc.Z_FLOOR_INT,
        sc.Z_FLOOR_INT + sc.REAR_DOOR_H,
        kind="door",
        name="Rear_Service_Door",
    )

    # (e) Twin Recessed Opaque Plenum Rear Wall Louver Vents (-Y wall)
    vent_openings: list[arch.OpeningRecord] = []
    for idx_v, vx in enumerate(sc.REAR_VENT_XS, start=1):
        op_v = ws.add_opening(
            "rear",
            (vx - 0.5 * sc.REAR_VENT_W) - x0,
            (vx + 0.5 * sc.REAR_VENT_W) - x0,
            sc.REAR_VENT_Z0,
            sc.REAR_VENT_Z1,
            kind="vent",
            name=f"Rear_Vent_{idx_v:02d}",
        )
        vent_openings.append(op_v)

    # Welded waterproof roof deck slab unioned physically into `Supermarket_Shell`
    bm_deck = bmesh.new()
    fp.extrude_slab(
        bm_deck,
        sc.Z_ROOF_DECK - 0.16,
        sc.Z_ROOF_DECK,
        inset=wt - 0.04,
        mat_top=4,
        mat_bot=1,
        mat_side=4,
    )
    ob_deck_tmp = qf.finalize_part(
        bm_deck, "__vf_sm_roof_deck", col_arch, mats=wall_shell_mats, smooth=False, auto_uv=False, triangulate=False
    )
    try:
        ob_shell = ws.build_welded(
            col_arch,
            "Supermarket_Shell",
            mats=wall_shell_mats,
            extra_union_obs=[ob_deck_tmp],
            keep_quads=True,
            sharp_angle=35.0,
            detail_tier=tier,
            asset_set="hero",
        )
    finally:
        deck_me = ob_deck_tmp.data
        bpy.data.objects.remove(ob_deck_tmp, do_unlink=True)
        if deck_me is not None and deck_me.users == 0:
            bpy.data.meshes.remove(deck_me)

    sc.tag_asset(ob_shell, part="Supermarket_Shell", asset_set="hero", detail_class="arch_shell")
    objs.append(ob_shell)

    # ------------------------------------------------------------------
    # 1B. Watertight Continuous Perimeter Parapet Coping (`build_parapet_coping`)
    #     Excludes the stepped 3-tier central front facade crown (`WING_CROWN_X0..X1`), which carries its own
    #     watertight stepped bronze cap flashing cleanly above `Z_PARAPET_LOW`!
    # ------------------------------------------------------------------
    seg_front = fp.get_segment("front")
    s_crown_0 = seg_front["s_start"] + (x1 - sc.WING_CROWN_X1) + 0.04
    s_crown_1 = seg_front["s_start"] + (x1 - sc.WING_CROWN_X0) - 0.04
    ob_coping, _cop_info = arch.build_parapet_coping(
        col_arch,
        ws,
        "Supermarket_Parapet_Coping",
        drip_out=0.044,
        drip_in=0.042,
        skirt_drop=0.024,
        cap_height=0.080,
        step_flash_proj=0.036,
        mat=m["metal_bronze"],
        exclude_s_ranges=[(s_crown_0, s_crown_1)],
        asset_set="hero",
    )
    sc.tag_asset(ob_coping, part="Supermarket_Parapet_Coping", asset_set="hero", detail_class="arch_shell")
    objs.append(ob_coping)

    # ------------------------------------------------------------------
    # 1C. Monolithic Opaque Plenum Rear Wall Louver Vents (`add_wall_louver_vent`)
    # ------------------------------------------------------------------
    for idx_v, op_v in enumerate(vent_openings, start=1):
        ob_vent = arch.add_wall_louver_vent(
            col_arch,
            f"Rear_LouverVent_{idx_v:02d}",
            opening=op_v,
            blade_count=6,
            blade_pitch_deg=32.0,
            flange_overlap=0.024,
            frame_t=0.042,
            mats={"frame": m["metal_bronze"], "blades": m["metal_steel"], "baffle": m["metal_bronze"]},
            wall_builder=ws,
            register_exclusion=True,
            asset_set="hero",
        )
        sc.tag_asset(ob_vent, part=ob_vent.name, asset_set="hero", detail_class="secondary_prop")
        objs.append(ob_vent)

    # ------------------------------------------------------------------
    # 1D. Monolithic Rear Loading Bay Portal Frame (`add_portal_frame`) — BEFORE `add_plinth`!
    #     `sill_embed=0.012` places bottom at Z=0.008m (8 mm clear above shell underside 0.000m -> 0 ZF!)
    # ------------------------------------------------------------------
    ob_bay_portal = arch.add_portal_frame(
        col_arch,
        op_loading_bay,
        "Loading_Bay_Portal",
        jamb_w=0.048,
        head_h=0.044,
        wall_embed=0.024,
        sill_embed=0.012,
        emit_casing=True,
        casing_overlap=0.052,
        casing_head_overlap=0.084,
        casing_proj=0.062,
        interior_wall_inset=0.014,
        emit_interior_casing=False,
        emit_threshold=True,
        threshold_h=0.004,
        threshold_embed=0.012,
        threshold_inset=0.030,
        mats={"frame": m["metal_bronze"], "threshold": m["metal_steel"]},
        detail_tier=tier.name,
        asset_set="hero",
    )
    sc.tag_asset(ob_bay_portal, part=ob_bay_portal.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_bay_portal)

    # ------------------------------------------------------------------
    # 1E. Usable Exterior Hinged Doors (`build_hinged_door_assembly`) — BEFORE `add_plinth`!
    # ------------------------------------------------------------------
    col_doors = qf.sub_collection("Doors", col_arch)
    front_door_res = doors.build_hinged_door_assembly(
        col_doors,
        op_front_entry,
        "Front_Entry_Door",
        style="glazed",
        double=True,
        swing_dir=+1,
        mats={
            "frame": m["metal_bronze"],
            "leaf": m["metal_bronze"],
            "glass": m["glass_clear"],
            "hardware": m["metal_steel"],
        },
        detail_tier=tier,
        animate=True,
        open_angle_deg=92.0,
        asset_set="hero",
    )
    for dob in [front_door_res["frame"]] + list(front_door_res["leaves"]):
        sc.tag_asset(
            dob,
            part=dob.name,
            asset_set="hero",
            detail_class="arch_shell" if dob == front_door_res["frame"] else "hero_prop",
            movable=(dob in front_door_res["leaves"]),
        )
        objs.append(dob)
    for gob in list(front_door_res.get("glass_leaves") or []):
        sc.tag_asset(
            gob,
            part=gob.name,
            asset_set="glazing",
            role="glass",
            detail_class="glazing",
            movable=True,
        )
        objs.append(gob)
    hinges_all.extend(front_door_res["hinges"])

    rear_door_res = doors.build_hinged_door_assembly(
        col_doors,
        op_rear_door,
        "Rear_Service_Door",
        style="solid",
        double=False,
        swing_dir=+1,
        hinge_side="left",
        mats={
            "frame": m["metal_bronze"],
            "leaf": m["metal_service_door"],
            "hardware": m["metal_steel"],
        },
        detail_tier=tier,
        animate=True,
        open_angle_deg=95.0,
        asset_set="hero",
    )
    for dob in [rear_door_res["frame"]] + list(rear_door_res["leaves"]):
        sc.tag_asset(
            dob,
            part=dob.name,
            asset_set="hero",
            detail_class="arch_shell" if dob == rear_door_res["frame"] else "hero_prop",
            movable=(dob in rear_door_res["leaves"]),
        )
        objs.append(dob)
    hinges_all.extend(rear_door_res["hinges"])

    # ------------------------------------------------------------------
    # 1F. Flush-Grounded Closed-Loop Base Plinth (`add_plinth`, `s=0` Miters + 8 mm Casing Tuck!)
    # ------------------------------------------------------------------
    plinth_h = 0.30
    plinth_proj = 0.056
    ob_plinth = arch.add_plinth(
        col_arch,
        ws,
        "Supermarket_Base_Plinth",
        ground_z=0.000,
        height=plinth_h,
        projection=plinth_proj,
        embed_wall=0.020,
        embed_below=0.0,
        top_bevel=0.012,
        mat=m["concrete_base"],
        margin=None,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        asset_set="hero",
    )
    sc.tag_asset(ob_plinth, part="Supermarket_Base_Plinth", asset_set="hero", detail_class="arch_shell")
    objs.append(ob_plinth)

    # ------------------------------------------------------------------
    # 1G. Plinth-Supported Commercial CBS Pilasters (`add_facade_pilasters`, proj=0.042 <= 0.056 - 0.012!)
    #     Front pilasters embed 14 mm cleanly INTO canopy ledger (`Z_CANOPY_BOT - 0.006`) -> 0 back-to-back!
    # ------------------------------------------------------------------
    front_pil_xs = (-10.62, -9.15, -1.72, 1.72, 7.72, 10.62)
    front_pil_s = [x1 - px for px in front_pil_xs]
    ob_fpil, _ = arch.add_facade_pilasters(
        col_arch,
        ws,
        "front",
        front_pil_s,
        name="Supermarket_Front_Pilasters",
        width=0.32,
        projection=0.042,
        z_top=sc.Z_CANOPY_BOT - 0.006,
        ground_z=0.000,
        plinth_top_z=plinth_h,
        plinth_proj=plinth_proj,
        seat_mode="auto",
        mats=[m["stucco_trim"]],
        bevel=0.006,
        asset_set="hero",
    )
    sc.tag_asset(ob_fpil, part=ob_fpil.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_fpil)

    west_pil_s = [y1 - py for py in (4.60, 0.80, -3.00, -6.80)]
    ob_wpil, _ = arch.add_facade_pilasters(
        col_arch,
        ws,
        "west",
        west_pil_s,
        name="Supermarket_West_Pilasters",
        width=0.34,
        projection=0.042,
        z_top=sc.Z_PARAPET_LOW - 0.36,
        ground_z=0.000,
        plinth_top_z=plinth_h,
        plinth_proj=plinth_proj,
        seat_mode="auto",
        mats=[m["stucco_trim"]],
        bevel=0.006,
        asset_set="hero",
    )
    sc.tag_asset(ob_wpil, part=ob_wpil.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_wpil)

    east_pil_s = [py - y0 for py in (-6.80, -3.50, 2.10, 4.60)]
    ob_epil, _ = arch.add_facade_pilasters(
        col_arch,
        ws,
        "east",
        east_pil_s,
        name="Supermarket_East_Pilasters",
        width=0.34,
        projection=0.042,
        z_top=sc.Z_PARAPET_LOW - 0.36,
        ground_z=0.000,
        plinth_top_z=plinth_h,
        plinth_proj=plinth_proj,
        seat_mode="auto",
        mats=[m["stucco_trim"]],
        bevel=0.006,
        asset_set="hero",
    )
    sc.tag_asset(ob_epil, part=ob_epil.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_epil)

    # ------------------------------------------------------------------
    # 2. Monolithic Pure-Quad Storefront Curtain Walls & Clerestory Windows
    # ------------------------------------------------------------------
    col_win = qf.sub_collection("Windows", col_arch)
    z_tr_bar = sc.Z_FLOOR_INT + sc.FRONT_ENTRY_H + 0.04

    for w_op, w_name in ((op_front_win_w, "Front_Storefront_West"), (op_front_win_e, "Front_Storefront_East")):
        ob_cw = arch.add_curtain_wall(
            col_win,
            w_op,
            w_name,
            mats={"frame": m["metal_bronze"], "glass": m["glass_clear"]},
            detail_tier=tier,
            asset_set="hero",
            separate_glass=True,
            frame_t=0.056,
            frame_d=wt + 0.024,
            wall_embed=0.020,
            jamb_w=0.056,
            mullion_w=0.064,
            mullion_d=0.140,
            mullion_spacing=1.30,
            mullions_at_corners=True,
            transom_z=z_tr_bar,
            transom_h=0.064,
            transom_d=0.120,
            emit_casing=True,
            casing_overlap=0.026,
            casing_proj=0.020,
            emit_sill_casing=False,  # Seated solidly on swept concrete sill ledges below (`0` gap, `0` ZF!)
            glass_t=0.016,
            glass_embed=0.014,
            bevel=0.002,
        )
        sc.tag_asset(ob_cw, part=w_name, asset_set="hero", detail_class="glazing")
        objs.append(ob_cw)
        ob_cw_g = bpy.data.objects.get(str(ob_cw.get("vf_glass_object") or ""))
        if ob_cw_g is not None:
            sc.tag_asset(ob_cw_g, part=ob_cw_g.name, asset_set="glazing", role="glass", detail_class="glazing")
            objs.append(ob_cw_g)

    ob_transom = arch.add_window_assembly(
        col_win,
        op_front_transom,
        "Front_Entry_Transom",
        mats={"frame": m["metal_bronze"], "glass": m["glass_clear"]},
        detail_tier=tier,
        asset_set="hero",
        separate_glass=True,
        frame_t=0.046,
        frame_d=wt + 0.020,
        wall_embed=0.020,
        emit_casing=True,
        casing_overlap=0.024,
        casing_proj=0.018,
        emit_sill_casing=True,
        mullion_cols=2,
        mullion_rows=1,
        mullion_w=0.044,
        mullion_d=0.115,
        glass_t=0.014,
        glass_embed=0.012,
        bevel=0.002,
    )
    sc.tag_asset(ob_transom, part=ob_transom.name, asset_set="hero", detail_class="glazing")
    objs.append(ob_transom)
    ob_tr_g = bpy.data.objects.get(str(ob_transom.get("vf_glass_object") or ""))
    if ob_tr_g is not None:
        sc.tag_asset(ob_tr_g, part=ob_tr_g.name, asset_set="glazing", role="glass", detail_class="glazing")
        objs.append(ob_tr_g)

    ob_east_win = arch.add_window_assembly(
        col_win,
        op_east_win,
        "East_Deli_Clerestory",
        mats={"frame": m["metal_bronze"], "glass": m["glass_clear"]},
        detail_tier=tier,
        asset_set="hero",
        separate_glass=True,
        frame_t=0.048,
        frame_d=wt + 0.020,
        wall_embed=0.020,
        emit_casing=True,
        casing_overlap=0.024,
        casing_proj=0.018,
        emit_sill_casing=True,
        mullion_cols=3,
        mullion_rows=1,
        mullion_w=0.048,
        mullion_d=0.120,
        glass_t=0.014,
        glass_embed=0.012,
        bevel=0.002,
    )
    sc.tag_asset(ob_east_win, part=ob_east_win.name, asset_set="hero", detail_class="glazing")
    objs.append(ob_east_win)
    ob_ew_g = bpy.data.objects.get(str(ob_east_win.get("vf_glass_object") or ""))
    if ob_ew_g is not None:
        sc.tag_asset(ob_ew_g, part=ob_ew_g.name, asset_set="glazing", role="glass", detail_class="glazing")
        objs.append(ob_ew_g)

    # ------------------------------------------------------------------
    # 3A. Architectural Facade Trim (`Supermarket_Facade_Trim` — Pure Architectural Stucco/Cornice/Crown, 0 Conduit Spread!)
    # ------------------------------------------------------------------
    bm_tr = bmesh.new()
    trim_mats = [
        m["stucco_main"],      # 0
        m["stucco_trim"],      # 1
        m["emerald_canopy"],   # 2
        m["terracotta_trim"],  # 3
        m["mango_trim"],       # 4
        m["metal_bronze"],     # 5
        m["metal_steel"],      # 6
        m["concrete_base"],    # 7
    ]

    # Register Rear Service Door rain hood zone on `ws` so rear trim NEVER slices tie-rods!
    ws.add_exclusion_zone(
        "rear",
        (sc.REAR_DOOR_X - 0.90) - x0,
        (sc.REAR_DOOR_X + 0.90) - x0,
        sc.Z_FLOOR_INT + sc.REAR_DOOR_H + 0.06,
        sc.Z_FLOOR_INT + sc.REAR_DOOR_H + 0.48,
        kind="canopy",
        name="Rear_Door_RainHood",
    )

    # Closed-loop continuous mitered upper stucco cornice (`Z = 5.14..5.29`), mid architectural belt (`Z = 3.74..3.87`),
    # and signature Miami emerald stripe (`Z = 3.89..3.95`, cleanly separated 20 mm above belt -> 0 ZF!)
    # Swept cleanly around West -> Rear -> East -> outer Front shoulders!
    fp_belt_wrap = arch.Footprint2D.from_corners(
        [(sc.WING_CROWN_X0 + 0.02, y1, 0.0), (x0, y1, 0.0), (x0, y0, 0.0), (x1, y0, 0.0), (x1, y1, 0.0), (sc.WING_CROWN_X1 - 0.02, y1, 0.0)],
        closed=False,
        detail_tier=tier,
    )
    for bz, b_proj, b_h, mi in (
        (5.14, 0.11, 0.15, 1),
        (3.74, 0.092, 0.12, 1),
        (3.88, 0.056, 0.058, 2),
    ):
        b_prof = [
            (-0.02, 0.000),
            (b_proj - 0.010, 0.000),
            (b_proj, 0.010),
            (b_proj, b_h - 0.010),
            (b_proj - 0.010, b_h),
            (-0.02, b_h),
        ]
        arch.sweep_profile_along_path(
            bm_tr,
            fp_belt_wrap,
            b_prof,
            closed_path=False,
            up_lock="+Z",
            mat_idx=mi,
            z_base=bz,
            openings=list(ws.openings.values()),
            exclusion_zones=ws._exclusions,
            clearance_margin=0.025,
        )

    # Crisp terracotta accent strip along front flanking wings (`Z = 3.96..4.025`, stepped cleanly clear of emerald!)
    for x_seg0, x_seg1 in ((x0 + 0.06, sc.WING_CROWN_X0 - 0.04), (sc.WING_CROWN_X1 + 0.04, x1 - 0.06)):
        qf.add_box_bounds(bm_tr, x_seg0, x_seg1, y1 - 0.02, y1 + 0.072, 3.955, 4.025, mat_idx=3, bevel=0.005, bevel_segments=bsegs)
        # Architectural relief reveal bars on front upper stucco wing panels so they catch bright Miami sunlight
        qf.add_box_bounds(bm_tr, x_seg0 + 0.25, x_seg1 - 0.25, y1 - 0.02, y1 + 0.048, 4.48, 4.58, mat_idx=1, bevel=0.005, bevel_segments=bsegs)

    # Bold 3-Tier Symmetrical Stepped Miami Commercial Front Parapet Crown (`X = -6.80 .. +6.80`, `Z = 3.32 .. 6.68`)
    # Tier 1: Flanking Stepped Wings (`X = -6.80 .. +6.80`, `Z = 3.32 .. 5.98`)
    wx0, wx1 = sc.WING_CROWN_X0, sc.WING_CROWN_X1
    tx0, tx1 = sc.TOWER_X0, sc.TOWER_X1
    qf.add_box_bounds(bm_tr, wx0, wx1, y1 - wt - 0.03, y1 + 0.12, sc.Z_CANOPY_TOP - 0.02, 5.98, mat_idx=0, bevel=0.010, bevel_segments=bsegs)
    # Tier 1 Wing Coping Caps (`X = -6.84..-4.36` and `+4.36..+6.84`) + vertical step returns down to `5.55 m`!
    qf.add_box_bounds(bm_tr, wx0 - 0.04, tx0 + 0.04, y1 - wt - 0.07, y1 + 0.165, 5.965, 6.045, mat_idx=5, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm_tr, tx1 - 0.04, wx1 + 0.04, y1 - wt - 0.07, y1 + 0.165, 5.965, 6.045, mat_idx=5, bevel=0.006, bevel_segments=bsegs)
    for sx_ret in (wx0, wx1):
        qf.add_box_bounds(bm_tr, sx_ret - 0.036, sx_ret + 0.036, y1 - wt - 0.065, y1 + 0.158, sc.Z_PARAPET_LOW + 0.04, 5.975, mat_idx=5, bevel=0.005, bevel_segments=bsegs)
    # Tier 1 emerald & terracotta reveal accents on flanking stepped crown wings
    for sx0_w, sx1_w in ((wx0 + 0.16, tx0 - 0.08), (tx1 + 0.08, wx1 - 0.16)):
        qf.add_box_bounds(bm_tr, sx0_w, sx1_w, y1 + 0.08, y1 + 0.16, 5.66, 5.76, mat_idx=2, bevel=0.005, bevel_segments=bsegs)
        qf.add_box_bounds(bm_tr, sx0_w, sx1_w, y1 + 0.08, y1 + 0.15, 5.54, 5.61, mat_idx=3, bevel=0.004, bevel_segments=bsegs)

    # Tier 2: Central Main Marquee Tower (`X = -4.40 .. +4.40`, `Z = 3.35 .. 6.44` — cleanly 30 mm above canopy ledger top -> 0 B2B!)
    qf.add_box_bounds(bm_tr, tx0, tx1, y1 - wt - 0.04, y1 + 0.19, sc.Z_CANOPY_TOP + 0.05, sc.Z_SIGN_TOWER - 0.24, mat_idx=0, bevel=0.010, bevel_segments=bsegs)
    # Tier 3: Stepped Central Pediment Crown (`X = -3.92 .. +3.92`, `Z = 6.38 .. 6.68`)
    qf.add_box_bounds(bm_tr, tx0 + 0.48, tx1 - 0.48, y1 - wt - 0.02, y1 + 0.25, sc.Z_SIGN_TOWER - 0.28, sc.Z_SIGN_TOWER, mat_idx=1, bevel=0.010, bevel_segments=bsegs)
    # Bronze metal coping caps crowning Tier 2 shoulders & Tier 3 central crown (stepped clear in Y -> 0 ZF!)
    qf.add_box_bounds(bm_tr, tx0 - 0.04, tx0 + 0.52, y1 - wt - 0.08, y1 + 0.235, sc.Z_SIGN_TOWER - 0.255, sc.Z_SIGN_TOWER - 0.175, mat_idx=5, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm_tr, tx1 - 0.52, tx1 + 0.04, y1 - wt - 0.08, y1 + 0.235, sc.Z_SIGN_TOWER - 0.255, sc.Z_SIGN_TOWER - 0.175, mat_idx=5, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm_tr, tx0 + 0.44, tx1 - 0.44, y1 - wt - 0.06, y1 + 0.295, sc.Z_SIGN_TOWER - 0.015, sc.Z_SIGN_TOWER + 0.068, mat_idx=5, bevel=0.006, bevel_segments=bsegs)
    # Crisp terracotta & mango-gold horizontal reveal stripes crowning the central tower
    qf.add_box_bounds(bm_tr, tx0 + 0.56, tx1 - 0.56, y1 + 0.20, y1 + 0.282, sc.Z_SIGN_TOWER - 0.20, sc.Z_SIGN_TOWER - 0.125, mat_idx=3, bevel=0.004, bevel_segments=bsegs)
    qf.add_box_bounds(bm_tr, tx0 + 0.56, tx1 - 0.56, y1 + 0.20, y1 + 0.272, sc.Z_SIGN_TOWER - 0.11, sc.Z_SIGN_TOWER - 0.060, mat_idx=4, bevel=0.004, bevel_segments=bsegs)
    # Flanking architectural trim ribs framing the main marquee cabinet
    for rx in (tx0 + 0.19, tx1 - 0.19):
        qf.add_box_bounds(bm_tr, rx - 0.09, rx + 0.09, y1 + 0.14, y1 + 0.265, sc.Z_CANOPY_TOP + 0.06, sc.Z_SIGN_TOWER - 0.28, mat_idx=1, bevel=0.006, bevel_segments=bsegs)

    # Swept Concrete Window Sill Ledges beneath BOTH Front Storefront Curtain Walls
    for wx_a, wx_b in ((sc.FRONT_WIN_W_X0, sc.FRONT_WIN_W_X1), (sc.FRONT_WIN_E_X0, sc.FRONT_WIN_E_X1)):
        qf.add_box_bounds(
            bm_tr,
            wx_a - 0.06,
            wx_b + 0.06,
            y1 - wt - 0.024,
            y1 + 0.056,
            sc.FRONT_WIN_Z0 - 0.054,
            sc.FRONT_WIN_Z0 + 0.004,
            mat_idx=7,
            bevel=0.006,
            bevel_segments=bsegs,
        )

    # Rear Steel Service Door Overhead Rain Hood + Tie-Rods (`Z <= 2.74 m`, cleanly below `3.74 m` belt course!)
    z_hood0 = sc.Z_FLOOR_INT + sc.REAR_DOOR_H + 0.09
    z_hood1 = z_hood0 + 0.10
    qf.add_box_bounds(
        bm_tr,
        sc.REAR_DOOR_X - 0.84,
        sc.REAR_DOOR_X + 0.84,
        y0 - 0.72,
        y0 + 0.02,
        z_hood0,
        z_hood1,
        mat_idx=5,
        bevel=0.008,
        bevel_segments=bsegs,
    )
    z_rod_wall = z_hood1 + 0.26
    for sx_h in (-0.70, 0.70):
        qf.add_cylinder(
            bm_tr,
            (sc.REAR_DOOR_X + sx_h, y0 + 0.02, z_rod_wall),
            (sc.REAR_DOOR_X + sx_h, y0 - 0.58, z_hood1 - 0.02),
            0.014,
            segs=tsegs,
            mat_idx=6,
        )
        qf.add_box(bm_tr, (sc.REAR_DOOR_X + sx_h, y0 - 0.018, z_rod_wall), (0.065, 0.044, 0.065), mat_idx=5, bevel=0.004, bevel_segments=bsegs)

    ob_trim = sc.clean_finalize_part(
        bm_tr, "Supermarket_Facade_Trim", col_arch, mats=trim_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="hero",
    )
    sc.tag_asset(ob_trim, part=ob_trim.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_trim)

    # ------------------------------------------------------------------
    # 3B. Separated Exterior Utilities (`Supermarket_Utilities_Conduit`: Downspout + FPL Meter Bank + Dock Guard Ties)
    #     Keeping conduits & pipe collars in their own object guarantees tight intra-mesh detail cohesion (`< 15x`)!
    # ------------------------------------------------------------------
    bm_ut = bmesh.new()
    ut_mats = [m["metal_steel"], m["metal_bronze"], m["safety_yellow"]]

    # West Wall Offset Aluminum Roof Downspout w/ Leader Head & Cast Standoff Brackets
    ds_y = y0 + 0.72
    ds_x_in = x0 - 0.088
    ds_x_out = x0 - 0.185
    ds_pts = [
        (x0 + 0.04, ds_y, sc.Z_ROOF_DECK - 0.08),
        (ds_x_out, ds_y, sc.Z_ROOF_DECK - 0.08),
        (ds_x_out, ds_y, 3.55),
        (ds_x_in, ds_y, 3.25),
        (ds_x_in, ds_y, plinth_h + 0.18),
        (ds_x_in - 0.18, ds_y, 0.11),
    ]
    qf.add_spline_tube(
        bm_ut,
        ds_pts,
        0.042,
        segs=tsegs,
        mat_idx=0,
        fillet_radius=0.10,
        fillet_arc_segs=max(3, tier.resolve_segs("fillet") // 2),
    )
    qf.add_box_bounds(
        bm_ut, ds_x_out - 0.075, x0 + 0.02, ds_y - 0.105, ds_y + 0.105,
        sc.Z_ROOF_DECK - 0.22, sc.Z_ROOF_DECK + 0.04, mat_idx=0, bevel=0.008, bevel_segments=1,
    )
    for bz_br, x_pipe in ((4.25, ds_x_out), (2.70, ds_x_in), (1.65, ds_x_in), (0.75, ds_x_in)):
        qf.add_box_bounds(
            bm_ut, x_pipe + 0.030, x0 + 0.02, ds_y - 0.018, ds_y + 0.018,
            bz_br - 0.012, bz_br + 0.012, mat_idx=1, bevel=0.004, bevel_segments=1,
        )
        qf.add_revolved_ring(
            bm_ut, (x_pipe, ds_y, bz_br), 0.024, 0.054, 0.034, segs=tsegs, bevel=0.004, bevel_segments=1, mat_idx=1
        )

    # Rear Commercial FPL Electric Meter Bank & Offset Conduits
    for ex in (-9.45, -8.65):
        qf.add_box_bounds(
            bm_ut, ex - 0.24, ex + 0.24, y0 - 0.19, y0 + 0.02, 1.25, 2.05,
            mat_idx=0, bevel=0.010, bevel_segments=bsegs,
        )
        qf.add_cylinder(bm_ut, (ex, y0 - 0.18, 1.72), (ex, y0 - 0.245, 1.72), 0.075, segs=tsegs, mat_idx=1)
        c_pts = [
            (ex, y0 - 0.095, 2.02),
            (ex, y0 - 0.095, 3.42),
            (ex, y0 - 0.165, 3.64),
            (ex, y0 - 0.165, 4.10),
            (ex, y0 - 0.095, 4.28),
            (ex, y0 + 0.03, 4.28),
        ]
        qf.add_spline_tube(
            bm_ut, c_pts, 0.024, segs=tsegs, mat_idx=0, fillet_radius=0.06, fillet_arc_segs=3
        )

    # Rear Loading Bay Heavy Wall-Anchored Steel Guard Tie-Rails connecting CAD Dock Bollards physically into rear CBS wall!
    for bx in (sc.BAY_CENTER_X - 1.98, sc.BAY_CENTER_X + 1.98):
        for gz in (0.38, 0.72):
            qf.add_cylinder(bm_ut, (bx, y0 + 0.02, gz), (bx, y0 - 0.44, gz), 0.026, segs=tsegs, mat_idx=2)
            qf.add_box(bm_ut, (bx, y0 - 0.014, gz), (0.11, 0.032, 0.11), mat_idx=1, bevel=0.004, bevel_segments=1)

    ob_ut = sc.clean_finalize_part(
        bm_ut, "Supermarket_Utilities_Conduit", col_arch, mats=ut_mats, smooth=True, sharp_angle=35.0, asset_set="hero"
    )
    sc.tag_asset(ob_ut, part=ob_ut.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_ut)

    # ------------------------------------------------------------------
    # 4. Front Cantilevered Emerald Supermarket Canopy + Main Bilingual Marquee + Window Posters + Receiving Sign
    # ------------------------------------------------------------------
    bm_can = bmesh.new()
    can_mats = [
        m["metal_bronze"],    # 0 steel ledger, tie-rods & cabinet housings
        m["metal_white"],     # 1 clean white painted canopy soffit & sign bezels
        m["emerald_canopy"],  # 2 Miami emerald awning roof & fascia
        m["terracotta_trim"], # 3 terracotta trim bar
        m["mango_trim"],      # 4 mango-gold pinstripe
        m["metal_steel"],     # 5 clevis anchor brackets
        m["sign_marquee"],    # 6 SOL MARKET main marquee GraphicUV
        m["sign_fascia_l"],   # 7 left canopy department strip GraphicUV
        m["sign_fascia_r"],   # 8 right canopy department strip GraphicUV
        m["poster_produce"],  # 9 storefront poster 1
        m["poster_cafe"],     # 10 storefront poster 2
        m["poster_drinks"],   # 11 storefront poster 3
        m["poster_lotto"],    # 12 storefront poster 4
        m["sign_receiving"],  # 13 rear loading dock RECEIVING / ENTREGAS sign GraphicUV
    ]

    # Full-width wall ledger channel (inset 12 mm at ends from canopy slab -> 0 coplanar X-end ZF!) & sloped emerald canopy
    qf.add_box_bounds(
        bm_can, sc.CANOPY_X0 + 0.012, sc.CANOPY_X1 - 0.012, y1 - 0.02, y1 + 0.075,
        sc.Z_CANOPY_BOT - 0.02, sc.Z_CANOPY_TOP + 0.02, mat_idx=0, bevel=0.006, bevel_segments=bsegs,
    )
    _add_sloped_canopy_slab(
        bm_can, sc.CANOPY_X0, sc.CANOPY_X1, y1 + 0.04, sc.CANOPY_Y_FRONT,
        sc.Z_CANOPY_BOT, sc.Z_CANOPY_BOT - 0.14, 0.24,
        mat_top=2, mat_bot=1, mat_fascia=2,
    )
    # Crisp terracotta & mango-gold fascia nose rails (embedded cleanly into front face, stepped clear of top/bottom -> 0 ZF!)
    z_cf_bot = sc.Z_CANOPY_BOT - 0.14
    qf.add_box_bounds(
        bm_can, sc.CANOPY_X0 - 0.02, sc.CANOPY_X1 + 0.02, sc.CANOPY_Y_FRONT - 0.018, sc.CANOPY_Y_FRONT + 0.042,
        z_cf_bot + 0.205, z_cf_bot + 0.258, mat_idx=3, bevel=0.005, bevel_segments=bsegs,
    )
    qf.add_box_bounds(
        bm_can, sc.CANOPY_X0 - 0.02, sc.CANOPY_X1 + 0.02, sc.CANOPY_Y_FRONT - 0.018, sc.CANOPY_Y_FRONT + 0.038,
        z_cf_bot - 0.018, z_cf_bot + 0.030, mat_idx=4, bevel=0.005, bevel_segments=bsegs,
    )
    # Canopy front department banner plates (embedded 6 mm into canopy front face -> 0 floating, 0 ZF!)
    qf.add_uv_mapped_sign_plate(
        bm_can, (-5.45, sc.CANOPY_Y_FRONT + 0.006, z_cf_bot + 0.118), 9.20, 0.158, thickness=0.024,
        facing_axis="+Y", mat_front=7, mat_back=2, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )
    qf.add_uv_mapped_sign_plate(
        bm_can, (5.45, sc.CANOPY_Y_FRONT + 0.006, z_cf_bot + 0.118), 9.20, 0.158, thickness=0.024,
        facing_axis="+Y", mat_front=8, mat_back=2, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )

    # Angled canopy structural tension tie-rods anchored cleanly onto front stucco wall above fascia bands!
    for rod_x in (-10.10, -7.10, -4.65, 4.65, 7.10, 10.10):
        p_wall = Vector((rod_x, y1 - 0.02, sc.Z_CANOPY_TOP + 1.15))
        p_can = Vector((rod_x, sc.CANOPY_Y_FRONT - 0.24, z_cf_bot + 0.22))
        qf.add_cylinder(bm_can, p_wall, p_can, 0.018, segs=tsegs, mat_idx=0)
        qf.add_box(bm_can, (rod_x, y1 + 0.040, p_wall.z), (0.14, 0.12, 0.18), mat_idx=5, bevel=0.005, bevel_segments=bsegs)
        qf.add_box(bm_can, (rod_x, p_can.y, p_can.z + 0.036), (0.10, 0.12, 0.07), mat_idx=5, bevel=0.004, bevel_segments=bsegs)

    # Primary Backlit Bilingual Storefront Marquee Cabinet (`SOL MARKET • SUPERMERCADO & DELI`)
    mq_w, mq_h, mq_z = 7.45, 1.76, 4.88
    qf.add_box(bm_can, (0.0, y1 + 0.27, mq_z), (mq_w + 0.20, 0.28, mq_h + 0.18), mat_idx=0, bevel=0.012, bevel_segments=bsegs)
    qf.add_box(bm_can, (0.0, y1 + 0.40, mq_z), (mq_w + 0.08, 0.06, mq_h + 0.08), mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm_can, (0.0, y1 + 0.432, mq_z), mq_w, mq_h, thickness=0.024,
        facing_axis="+Y", mat_front=6, mat_back=0, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )

    # Larger, Crisp Storefront Interior Promotional Window Posters (`0.88 x 1.18 m`, 10 cm behind front glass!)
    poster_specs = [
        (-7.60, 9),   # Produce specials (West window left)
        (-3.55, 12),  # Florida Lotto & ATM (West window near entry)
        (3.55, 10),   # Hot Deli & Cafe Cubano (East window near entry)
        (6.20, 11),   # Ice Cold Beer & Soda (East window right)
    ]
    y_post = sc.INT_Y1 - 0.11
    for px, pmat in poster_specs:
        pw, ph, pz = 0.88, 1.18, 1.84
        qf.add_box(bm_can, (px, y_post - 0.016, pz), (pw + 0.04, 0.022, ph + 0.04), mat_idx=0, bevel=0.003, bevel_segments=bsegs)
        # Back face at `y_post - 0.013` embeds 8 mm cleanly into backing box (`y_post - 0.027 .. y_post - 0.005`) -> 0 ZF!
        qf.add_uv_mapped_sign_plate(
            bm_can, (px, y_post - 0.004, pz), pw, ph, thickness=0.018,
            facing_axis="+Y", mat_front=pmat, mat_back=1, uv_rect=(0.0, 0.0, 1.0, 1.0),
        )
        for hx in (-0.34, 0.34):
            qf.add_cylinder(
                bm_can, (px + hx, y_post - 0.016, pz + 0.5 * ph + 0.01),
                (px + hx, y_post - 0.016, sc.Z_CEIL_RETAIL + 0.02),
                0.006, segs=msegs, mat_idx=5,
            )

    # Rear Loading Dock Bilingual Sign Plaque (`RECEIVING / ENTREGAS — DELIVERIES ONLY`) beside Loading Bay!
    rx_s, rz_s = sc.BAY_CENTER_X + 2.75, 2.38
    qf.add_box(bm_can, (rx_s, y0 - 0.012, rz_s), (1.18, 0.044, 0.60), mat_idx=0, bevel=0.005, bevel_segments=bsegs)
    qf.add_uv_mapped_sign_plate(
        bm_can, (rx_s, y0 - 0.032, rz_s), 1.10, 0.52, thickness=0.018,
        facing_axis="-Y", mat_front=13, mat_back=0, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )

    ob_can = sc.clean_finalize_part(
        bm_can, "Supermarket_Canopy_And_Signage", col_arch, mats=can_mats, smooth=True, sharp_angle=35.0,
        asset_set="signage",
    )
    sc.tag_asset(ob_can, part=ob_can.name, asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_can)

    # ------------------------------------------------------------------
    # 5. Rooftop Mechanical: Linked Monolithic Skylights, Curb Pads, Plenum Ducts, Deli Exhaust & Linked HVAC
    # ------------------------------------------------------------------
    z_rf = sc.Z_ROOF_DECK
    bm_sky = bmesh.new()
    arch.add_skylight_bmesh(
        bm_sky,
        location=(0.0, 0.0, 0.0),
        width=2.40,
        depth=3.20,
        curb_h=0.32,
        cap_h=0.09,
        roof_embed=0.04,
        wall_t=0.08,
        cap_overhang=0.048,
        mullion_cols=0,
        mullion_rows=2,
        mullion_w=0.056,
        glass_t=0.020,
        glass_embed=0.016,
        mat_frame=0,
        mat_glass=1,
    )
    bm_sky_glass = arch._split_bmesh_by_material_index(bm_sky, 1)
    sky_mesh = sc.clean_finalize_mesh(
        bm_sky, "Mesh_Supermarket_Skylight", mats=[m["metal_bronze"]], smooth=True, sharp_angle=35.0, triangulate=False
    )
    sky_glass_mesh = sc.clean_finalize_mesh(
        bm_sky_glass, "Mesh_Supermarket_Skylight_Glass", mats=[m["glass_clear"]], smooth=False, sharp_angle=35.0, triangulate=False
    )
    for idx_s, sx in enumerate((-4.60, 4.60), start=1):
        sky_name = f"Supermarket_Skylight_{idx_s:02d}"
        ob_sky = qf.spawn_instance(
            sky_name,
            sky_mesh,
            col_arch,
            loc=(sx, 0.60, z_rf),
            asset_set="hero",
            instanced=True,
        )
        ob_sky["vf_arch_role"] = "skylight"
        ob_sky["vf_monolithic_frame"] = True
        ob_sky["vf_window_role"] = "skylight"
        ob_sky["vf_glass_object"] = f"{sky_name}_Glass"
        sc.tag_asset(ob_sky, part=ob_sky.name, asset_set="hero", detail_class="arch_shell", instanced=True)
        objs.append(ob_sky)

        ob_sky_g = qf.spawn_instance(
            f"{sky_name}_Glass",
            sky_glass_mesh,
            col_arch,
            loc=(sx, 0.60, z_rf),
            asset_set="glazing",
            instanced=True,
        )
        ob_sky_g["vf_arch_role"] = "glass"
        ob_sky_g["vf_window_role"] = "glass"
        ob_sky_g["vf_parent_window"] = sky_name
        sc.tag_asset(ob_sky_g, part=ob_sky_g.name, asset_set="glazing", role="glass", detail_class="glazing", instanced=True)
        objs.append(ob_sky_g)

    # Rooftop HVAC Curbs, Galvanized Plenum Ducts & Deli Upblast Exhaust Fan (Zero shared box-edge vertices!)
    bm_r = bmesh.new()
    roof_mats = [m["metal_steel"], m["metal_bronze"]]
    hvac_locs = ((-6.20, -5.20), (-1.40, -5.20))
    for hx, hy in hvac_locs:
        qf.add_box_bounds(
            bm_r, hx - 0.82, hx + 0.82, hy - 0.60, hy + 0.60, z_rf - 0.04, z_rf + 0.140,
            mat_idx=1, bevel=0.008, bevel_segments=bsegs,
        )
    # Ducts terminate cleanly inside HVAC & curb riser (distinct Y/Z bounds -> 0 non-manifold edges, 0 ZF!)
    qf.add_box_bounds(bm_r, -5.50, -2.10, -5.44, -4.96, z_rf + 0.24, z_rf + 0.54, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    qf.add_box_bounds(bm_r, -0.70, 3.68, -5.44, -4.96, z_rf + 0.24, z_rf + 0.54, mat_idx=0, bevel=0.008, bevel_segments=bsegs)
    qf.add_box_bounds(bm_r, 3.42, 4.02, -5.52, -4.88, z_rf - 0.04, z_rf + 0.59, mat_idx=1, bevel=0.008, bevel_segments=bsegs)

    # Deli Kitchen Rooftop Exhaust Hood Upblast Fan (`X = +8.20, Y = -1.60`)
    ex_x, ex_y = 8.20, -1.60
    qf.add_box_bounds(bm_r, ex_x - 0.44, ex_x + 0.44, ex_y - 0.44, ex_y + 0.44, z_rf - 0.04, z_rf + 0.28, mat_idx=1, bevel=0.008, bevel_segments=bsegs)
    qf.add_cylinder(bm_r, (ex_x, ex_y, z_rf + 0.25), (ex_x, ex_y, z_rf + 0.72), 0.25, 0.25, segs=hsegs, mat_idx=0)
    qf.add_cylinder(bm_r, (ex_x, ex_y, z_rf + 0.69), (ex_x, ex_y, z_rf + 1.03), 0.42, 0.33, segs=hsegs, mat_idx=0)
    qf.add_torus_ring(bm_r, (ex_x, ex_y, z_rf + 0.72), 0.428, 0.020, major_segs=hsegs, minor_segs=msegs, mat_idx=1)

    ob_roof = sc.clean_finalize_part(
        bm_r, "Supermarket_Rooftop_Ducts", col_arch, mats=roof_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="hero",
    )
    sc.tag_asset(ob_roof, part=ob_roof.name, asset_set="hero", detail_class="secondary_prop")
    objs.append(ob_roof)

    hvac_mesh = _build_hvac_mesh(m, detail_tier=tier.name)
    for idx_h, (hx, hy) in enumerate(hvac_locs, start=1):
        ob_hvac = qf.spawn_instance(
            f"Supermarket_HVAC_{idx_h:02d}",
            hvac_mesh,
            col_arch,
            loc=(hx, hy, z_rf + 0.136),
            asset_set="rooftop_hvac",
            instanced=True,
        )
        ob_hvac["vf_arch_role"] = "rooftop_hvac"
        ob_hvac["vf_ground_z"] = float(z_rf + 0.136)
        ob_hvac["vf_hvac_fan_count"] = 2
        sc.tag_asset(
            ob_hvac, part=ob_hvac.name, asset_set="rooftop_hvac",
            detail_class="hero_prop", instanced=True, movable=True,
        )
        objs.append(ob_hvac)

    return objs, op_loading_bay, hinges_all, ws


def build_loading_bay_door(
    col_arch: bpy.types.Collection,
    m: dict,
    op_loading_bay: arch.OpeningRecord,
    *,
    detail_tier: str = "standard",
) -> tuple[list[bpy.types.Object], list[bpy.types.Object], list[dict]]:
    """Build 1 animated bendable sectional overhead loading bay door on the rear `-Y` dock."""
    col_bay = qf.sub_collection("BayDoors", col_arch)
    bay_mats = {
        "frame": m["metal_white"],
        "track": m["metal_steel"],
        "glass": m["glass_clear"],
        "rubber": m["rubber_black"],
    }
    res = doors.build_sectional_bay_door(
        col_bay,
        op_loading_bay,
        sc.BAY_NAME,
        panel_count=5,
        r_elbow=0.40,
        open_fraction=sc.BAY_OPEN_FRAC,
        mats=bay_mats,
        detail_tier=detail_tier,
        animate=True,
        glazed_from_panel=3,
        window_cols=4,
        max_z_overhead=sc.Z_ROOF_DECK - 0.35,
        asset_set="bay_doors",
    )
    tr_ob = res["track_mesh"]
    fr_ob = res["frame"]
    gl_ob = res["glass"]
    arm_ob = res["armature"]

    sc.tag_asset(tr_ob, part=tr_ob.name, asset_set="bay_doors", detail_class="secondary_prop")
    sc.tag_asset(fr_ob, part=fr_ob.name, asset_set="bay_doors")
    mesh_objs = [tr_ob, fr_ob]
    if gl_ob is not None:
        sc.tag_asset(gl_ob, part=gl_ob.name, asset_set="bay_doors", role="glass", detail_class="glazing")
        mesh_objs.append(gl_ob)
    return mesh_objs, [arm_ob], [res["meta"]]


def build_interior_architecture(
    col_int: bpy.types.Collection,
    m: dict,
    ws_shell: arch.WallShellBuilder,
    *,
    detail_tier: str = "standard",
) -> tuple[list[bpy.types.Object], list[dict]]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    msegs = tier.resolve_segs("minor")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []
    hinges_int: list[dict] = []

    bm = bmesh.new()
    int_mats = [
        m["vct_floor"],        # 0 main retail VCT floor
        m["vct_accent"],       # 1 emerald VCT border / checkout lane guide stripe
        m["concrete_stock"],   # 2 sealed rear stockroom concrete floor
        m["stucco_interior"],  # 3 partition wall & soffit face
        m["ceiling_tile"],     # 4 acoustic retail ceiling grid
        m["metal_bronze"],     # 5 perimeter baseboard & ceiling grid trim
        m["metal_steel"],      # 6 steel bumper guard rail & hanger rods
        m["sign_aisle_1"],     # 7 aisle 1 hanging sign GraphicUV
        m["sign_aisle_2"],     # 8 aisle 2 hanging sign GraphicUV
        m["sign_aisle_3"],     # 9 aisle 3 hanging sign GraphicUV
    ]

    z_slab_bot = 0.006
    z_floor_top = sc.Z_PROP_FLOOR  # 0.018 m -> exact flush floor surface for all interior props (`0` floating, `0` sill ZF!)

    # 1. Retail Floor Slab & Stockroom Concrete Floor Slab (4 mm gap hidden inside partition wall -> 0 slab-to-slab ZF!)
    qf.add_box_bounds(
        bm, sc.INT_X0 - 0.008, sc.INT_X1 + 0.008, sc.PART_Y_CENTER + 0.002, sc.INT_Y1 + 0.008,
        z_slab_bot, z_floor_top, mat_idx=0,
    )
    qf.add_box_bounds(
        bm, sc.INT_X0 - 0.008, sc.INT_X1 + 0.008, sc.INT_Y0 - 0.008, sc.PART_Y_CENTER - 0.002,
        z_slab_bot, z_floor_top, mat_idx=2,
    )
    # Emerald VCT entrance welcome runner stripes (2 mm proud, 2 mm embedded -> 0 coplanar ZF!)
    z_st0, z_st1 = z_floor_top - 0.003, z_floor_top + 0.003
    qf.add_box_bounds(bm, -2.40, 2.40, 5.55, 5.75, z_st0, z_st1, mat_idx=1)
    qf.add_box_bounds(bm, -2.40, 2.40, 3.85, 4.05, z_st0, z_st1, mat_idx=1)

    # 2. Monolithic Partition Wall at `Y = -3.30 m` (clears Bay Door audit camera at `Y = -3.85 m` by 43 cm!)
    x_p0 = sc.INT_X0 - 0.004
    x_p1 = sc.INT_X1 + 0.004
    fp_part = arch.Footprint2D([(x_p0, sc.PART_Y_SOUTH), (x_p1, sc.PART_Y_SOUTH)], closed=False, is_ccw=True)
    ws_part = arch.WallShellBuilder(
        fp_part,
        wall_t=sc.PART_WALL_T,
        z_bot=sc.Z_FLOOR_INT - 0.006,
        z_top=sc.Z_ROOF_DECK - 0.156,
        mat_ext=3,
        mat_int=3,
        mat_reveal=3,
        mat_top=3,
        mat_bot=3,
    )
    op_stock_door = ws_part.add_opening(
        0,
        (sc.STOCK_DOOR_X - 0.5 * sc.STOCK_DOOR_W) - x_p0,
        (sc.STOCK_DOOR_X + 0.5 * sc.STOCK_DOOR_W) - x_p0,
        sc.Z_FLOOR_INT,
        sc.Z_FLOOR_INT + sc.STOCK_DOOR_H,
        kind="door",
        name="Interior_Stockroom_Door",
    )
    ws_part.build(bm)

    stock_res = doors.build_hinged_door_assembly(
        col_int,
        op_stock_door,
        "Interior_Stockroom_Door",
        style="solid",
        double=True,
        swing_dir=+1,
        mats={
            "frame": m["metal_bronze"],
            "leaf": m["metal_service_door"],
            "hardware": m["metal_steel"],
        },
        detail_tier=tier,
        animate=True,
        open_angle_deg=90.0,
        asset_set="int_arch",
    )
    for dob in [stock_res["frame"]] + list(stock_res["leaves"]):
        sc.tag_asset(
            dob,
            part=dob.name,
            asset_set="int_arch",
            detail_class="arch_shell" if dob == stock_res["frame"] else "hero_prop",
            movable=(dob in stock_res["leaves"]),
        )
        objs.append(dob)
    hinges_int.extend(stock_res["hinges"])

    # 3. Retail Drop-Ceiling Soffit Slab (`Z_CEIL_RETAIL = 3.850 .. 4.030`, stops cleanly at `PART_Y_NORTH = -3.18`)
    qf.add_box_bounds(
        bm, sc.INT_X0 - 0.008, sc.INT_X1 + 0.008, sc.PART_Y_NORTH - 0.004, sc.INT_Y1 + 0.008,
        sc.Z_CEIL_RETAIL, sc.Z_CEIL_RETAIL + 0.18, mat_idx=4,
    )
    # Stockroom exposed steel roof joists (`Z = 4.28 .. 4.49`)
    for jy in (-7.10, -5.30):
        qf.add_box_bounds(bm, sc.INT_X0 + 0.02, sc.INT_X1 - 0.02, jy - 0.07, jy + 0.07, 4.28, 4.49, mat_idx=5, bevel=0.004, bevel_segments=bsegs)

    # 4. ONE Continuous Closed-Loop Mitered Interior Perimeter Baseboard (`z_bot = 0.011` -> clear of floor 0.018 & threshold 0.016 -> 0 ZF!)
    ws_shell.add_interior_baseboard(
        bm,
        z_bot=sc.Z_FLOOR_INT - 0.009,
        height=0.129,
        wall_id=None,
        thickness=0.014,
        top_bevel=0.004,
        embed_wall=0.012,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        mat_idx=5,
    )
    # Partition wall baseboard inset 36 mm from East/West walls and seated at `z_bot=0.011` (5 mm below door frame 0.016 & 7 mm below floor 0.018 -> 0 ZF!)
    ws_part.add_interior_baseboard(
        bm,
        z_bot=sc.Z_FLOOR_INT - 0.009,
        height=0.129,
        wall_id=0,
        s0=0.036,
        s1=(x_p1 - x_p0) - 0.036,
        thickness=0.014,
        top_bevel=0.004,
        embed_wall=0.012,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        mat_idx=5,
    )

    # 5. Stainless steel cart-guard bumper rail along front-west & east retail walls
    qf.add_box_bounds(bm, sc.INT_X0 - 0.004, sc.INT_X0 + 0.048, 2.20, 5.95, 0.72, 0.80, mat_idx=6, bevel=0.006, bevel_segments=bsegs)
    qf.add_box_bounds(bm, sc.INT_X1 - 0.048, sc.INT_X1 + 0.004, 1.40, 5.95, 0.72, 0.80, mat_idx=6, bevel=0.006, bevel_segments=bsegs)

    # 6. Overhead Hanging Bilingual Aisle Marker Signs (plate backs embedded 8 mm cleanly into frame -> 0 ZF!)
    aisle_xs = (-5.50, -2.70, 0.10)
    for ax, amat in zip(aisle_xs, (7, 8, 9)):
        ay = 1.95
        az = 2.95
        aw, ah = 1.24, 0.38
        qf.add_box(bm, (ax, ay, az), (aw + 0.05, 0.044, ah + 0.05), mat_idx=5, bevel=0.005, bevel_segments=bsegs)
        qf.add_uv_mapped_sign_plate(
            bm, (ax, ay + 0.022, az), aw, ah, thickness=0.016,
            facing_axis="+Y", mat_front=amat, mat_back=5, uv_rect=(0.0, 0.0, 1.0, 1.0),
        )
        qf.add_uv_mapped_sign_plate(
            bm, (ax, ay - 0.022, az), aw, ah, thickness=0.016,
            facing_axis="-Y", mat_front=amat, mat_back=5, uv_rect=(0.0, 0.0, 1.0, 1.0),
        )
        for rx in (-0.42, 0.42):
            qf.add_cylinder(
                bm, (ax + rx, ay, az + 0.5 * ah + 0.01),
                (ax + rx, ay, sc.Z_CEIL_RETAIL + 0.02),
                0.008, segs=msegs, mat_idx=6,
            )

    ob_int = sc.clean_finalize_part(
        bm, "Interior_Architecture", col_int, mats=int_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="int_arch",
    )
    sc.tag_asset(ob_int, part=ob_int.name, asset_set="int_arch", detail_class="arch_shell")
    objs.insert(0, ob_int)

    # 7. Dedicated High-Texel-Density L-Shaped Deli Ceramic Subway Tile Backsplash (`asset_set="deli_tile"`)
    # Splitting detailed tiled walls out of `Interior_Architecture` preserves razor-sharp grout lines on 2K bake!
    bm_tile = bmesh.new()
    qf.add_box_bounds(
        bm_tile, sc.INT_X1 - 0.024, sc.INT_X1 + 0.006, sc.PART_Y_NORTH + 0.032, 0.68,
        z_floor_top + 0.145, 2.22, mat_idx=0, bevel=0.004, bevel_segments=bsegs,
    )
    qf.add_box_bounds(
        bm_tile, 6.20, sc.INT_X1 - 0.032, sc.PART_Y_NORTH - 0.006, sc.PART_Y_NORTH + 0.024,
        z_floor_top + 0.145, 2.22, mat_idx=0, bevel=0.004, bevel_segments=bsegs,
    )
    ob_tile = sc.clean_finalize_part(
        bm_tile, "Interior_Deli_Backsplash", col_int, mats=[m["deli_tile"]], smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="deli_tile",
    )
    sc.tag_asset(ob_tile, part=ob_tile.name, asset_set="deli_tile", detail_class="arch_shell")
    objs.append(ob_tile)
    return objs, hinges_int


def build_all_lighting_and_neon(
    col_light: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "standard",
) -> list[bpy.types.Object]:
    tier = detail.resolve_detail_tier(detail_tier, high_poly=False)
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    msegs = tier.resolve_segs("minor")
    bsegs = tier.resolve_segs("bevel")
    objs: list[bpy.types.Object] = []

    bm_h = bmesh.new()
    h_mats = [m["metal_bronze"], m["metal_white"], m["metal_steel"]]

    bm_cool = bmesh.new()
    bm_warm = bmesh.new()
    bm_red = bmesh.new()
    bm_grn = bmesh.new()

    x0, x1 = sc.BLDG_X0, sc.BLDG_X1
    y0, y1 = sc.BLDG_Y0, sc.BLDG_Y1

    # 1. Flush Front Canopy Soffit Recessed LED Downlights
    y_dl = y1 + 0.96
    t_can = (y_dl - (y1 + 0.04)) / (sc.CANOPY_Y_FRONT - (y1 + 0.04))
    z_soffit = sc.Z_CANOPY_BOT * (1.0 - t_can) + (sc.Z_CANOPY_BOT - 0.14) * t_can
    for dlx in (-9.6, -7.2, -4.8, -2.4, 0.0, 2.4, 4.8, 7.2, 9.6):
        qf.add_revolved_ring(
            bm_h, (dlx, y_dl, z_soffit - 0.012), 0.052, 0.084, 0.022, segs=hsegs, bevel_segments=bsegs, mat_idx=1
        )
        qf.add_cylinder(
            bm_warm, (dlx, y_dl, z_soffit - 0.015), (dlx, y_dl, z_soffit + 0.005), 0.054, segs=hsegs, mat_idx=0
        )

    # 2. Exterior Commercial Wall-Pack Security Lights (Sides + Rear Loading Bay + Rear Door)
    wallpacks = [
        (sc.BAY_CENTER_X - 2.15, y0, 3.22, 0.0, -1.0),
        (sc.BAY_CENTER_X + 2.15, y0, 3.22, 0.0, -1.0),
        (sc.REAR_DOOR_X - 1.05, y0, 2.38, 0.0, -1.0),
        (x0, -2.20, 3.18, -1.0, 0.0),
        (x0, 2.20, 3.18, -1.0, 0.0),
        (x1, -4.80, 3.18, 1.0, 0.0),
        (x1, 3.30, 3.18, 1.0, 0.0),
    ]
    for wx, wy, wz, nx, ny in wallpacks:
        if abs(ny) > 0.5:
            qf.add_box(bm_h, (wx, wy + ny * 0.075, wz), (0.34, 0.17, 0.22), mat_idx=0, bevel=0.010, bevel_segments=bsegs)
            qf.add_box(bm_warm, (wx, wy + ny * 0.156, wz - 0.01), (0.26, 0.030, 0.14), mat_idx=0, bevel=0.005, bevel_segments=bsegs)
        else:
            qf.add_box(bm_h, (wx + nx * 0.075, wy, wz), (0.17, 0.34, 0.22), mat_idx=0, bevel=0.010, bevel_segments=bsegs)
            qf.add_box(bm_warm, (wx + nx * 0.156, wy, wz - 0.01), (0.030, 0.26, 0.14), mat_idx=0, bevel=0.005, bevel_segments=bsegs)

    # 3. Miami Storefront Window Neon Frame Signs (neon tubes mounted cleanly on standoffs +22 mm ahead of dark chassis -> 0 lamp-joint clip!)
    y_neon = sc.INT_Y1 - 0.16
    for nx_c, bm_n in ((-5.58, bm_red), (4.88, bm_grn)):
        nz_c = 2.18
        nw, nh = 0.74, 0.36
        # Dark backing chassis at `y_neon - 0.036` (front at `y_neon - 0.022`); neon tubes at `y_neon + 0.008` (back at `y_neon - 0.004`)
        # -> 18 mm clear gap between backing and neon tubes, connected cleanly by 4 top/bottom standoff pins!
        qf.add_box(bm_h, (nx_c, y_neon - 0.036, nz_c), (nw + 0.05, 0.028, nh + 0.05), mat_idx=0, bevel=0.005, bevel_segments=bsegs)
        for sx_p in (-0.30, 0.30):
            for sz_p in (-0.5 * nh, 0.5 * nh):
                qf.add_cylinder(bm_h, (nx_c + sx_p, y_neon - 0.026, nz_c + sz_p), (nx_c + sx_p, y_neon + 0.006, nz_c + sz_p), 0.006, segs=msegs, mat_idx=2)
        # Connected continuous neon border ring + center horizontal glow bar cleanly anchored via vertical connectors
        qf.add_cylinder(bm_n, (nx_c - 0.5 * nw, y_neon + 0.008, nz_c + 0.5 * nh), (nx_c + 0.5 * nw, y_neon + 0.008, nz_c + 0.5 * nh), 0.012, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_n, (nx_c - 0.5 * nw, y_neon + 0.008, nz_c - 0.5 * nh), (nx_c + 0.5 * nw, y_neon + 0.008, nz_c - 0.5 * nh), 0.012, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_n, (nx_c - 0.5 * nw, y_neon + 0.012, nz_c - 0.5 * nh), (nx_c - 0.5 * nw, y_neon + 0.012, nz_c + 0.5 * nh), 0.012, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_n, (nx_c + 0.5 * nw, y_neon + 0.012, nz_c - 0.5 * nh), (nx_c + 0.5 * nw, y_neon + 0.012, nz_c + 0.5 * nh), 0.012, segs=tsegs, mat_idx=0)
        qf.add_cylinder(bm_n, (nx_c - 0.5 * nw, y_neon + 0.008, nz_c), (nx_c + 0.5 * nw, y_neon + 0.008, nz_c), 0.013, segs=tsegs, mat_idx=0)
        for hx in (-0.28, 0.28):
            qf.add_cylinder(bm_h, (nx_c + hx, y_neon - 0.036, nz_c + 0.5 * nh + 0.015), (nx_c + hx, y_neon - 0.036, sc.Z_CEIL_RETAIL + 0.02), 0.006, segs=msegs, mat_idx=2)

    # 4. Retail Commercial Ceiling Linear LED Troffer Fixtures (Flush at `Z_CEIL_RETAIL` -> 0 clipping!)
    z_ceil = sc.Z_CEIL_RETAIL
    for lx in (-7.20, -3.60, 0.00, 3.60, 7.20):
        for ly in (-1.80, 0.70, 3.20, 5.10):
            qf.add_box(bm_h, (lx, ly, z_ceil - 0.016), (0.38, 1.48, 0.040), mat_idx=1, bevel=0.006, bevel_segments=bsegs)
            qf.add_box(bm_cool, (lx, ly, z_ceil - 0.032), (0.30, 1.38, 0.022), mat_idx=0, bevel=0.004, bevel_segments=bsegs)

    # 5. Rear Stockroom Industrial High-Bay LED Strip Fixtures anchored cleanly up to `Z_ROOF_DECK`!
    z_hb = 4.18
    for sx in (-8.20, -2.00, 3.40, 8.20):
        sy = -5.80
        for rx in (-0.56, 0.56):
            qf.add_cylinder(bm_h, (sx + rx, sy, z_hb + 0.02), (sx + rx, sy, sc.Z_ROOF_DECK - 0.14), 0.009, segs=msegs, mat_idx=2)
        qf.add_box(bm_h, (sx, sy, z_hb + 0.018), (1.36, 0.30, 0.056), mat_idx=0, bevel=0.006, bevel_segments=bsegs)
        qf.add_box(bm_cool, (sx, sy, z_hb - 0.016), (1.26, 0.22, 0.022), mat_idx=0, bevel=0.003, bevel_segments=bsegs)

    ob_h = sc.clean_finalize_part(
        bm_h, "Supermarket_Lighting_Housings", col_light, mats=h_mats, smooth=True, sharp_angle=35.0, asset_set="lighting"
    )
    sc.tag_asset(ob_h, part=ob_h.name, asset_set="lighting", detail_class="secondary_prop")
    objs.append(ob_h)

    for bname, bm_n, nmat in (
        ("Supermarket_RetailLED_Bulbs", bm_cool, m["neon_cool_led"]),
        ("Supermarket_WarmLED_Bulbs", bm_warm, m["neon_warm_led"]),
        ("Supermarket_Neon_Red_Bulbs", bm_red, m["neon_red"]),
        ("Supermarket_Neon_Green_Bulbs", bm_grn, m["neon_green"]),
    ):
        ob_b = sc.clean_finalize_part(
            bm_n, bname, col_light, mats=[nmat], smooth=True, sharp_angle=35.0, asset_set="neon_bulbs"
        )
        sc.tag_asset(ob_b, part=bname, asset_set="neon_bulbs", role="neon", is_bulb=True)
        objs.append(ob_b)

    return objs
