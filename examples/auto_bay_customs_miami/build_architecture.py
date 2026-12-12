r"""Velum Forge v1.3 Hard-Surface Welded Architecture & Usable/Animated Doors — Auto Bay Customs (Miami, FL).

Universal v1.3 Engine Guarantees (Fixes ALL Architectural Viewport Defects):
  - `Footprint2D` (exact G1 tangent-filleted SE corner) + `WallShellBuilder` monolithic welded all-quad
    exterior walls (`<= 12` islands on `AutoBay_Shell`!) with welded vertical step-risers between
    `Z_PARAPET_SHOP` and `Z_PARAPET_SHOWROOM` (ZERO 37 cm parapet cavity hole!).
  - Real full-depth through-wall `OpeningRecord` cutouts for ALL 3 front service bays, front showroom
    entry doors + transom, continuous straight->curved->straight panoramic showroom glazing, 3 rear
    louver vents, AND BOTH rear steel service doors (100% walkable interior corridors — ZERO fake backdoors!).
  - `Footprint2D.extrude_slab` for ONE unified curved-clipped roof deck, ONE curved-clipped showroom
    terrazzo floor slab, and ONE curved-clipped showroom ceiling soffit (ZERO SE corner poke-throughs!).
  - `sweep_profile_along_path` for continuous welded mitered base plinths, belt courses, seamless
    straight->curved->straight Art Deco eyebrows, and continuous parapet copings (ZERO stepped ledges!).
  - Offset rear/west downspout routed cleanly around belt courses with standoff brackets (ZERO clipping!).
  - `vflib.doors.build_hinged_door_assembly` for Front Double Glazed Entry Doors (`3.5 mm` meeting gap +
    `12 mm` T-astragal, separate hinge-origin leaves, Slotted Actions) AND BOTH Rear Steel Service Doors!
  - `vflib.doors.build_sectional_bay_door` for ALL 3 bay doors (`BayDoor_01=1.0`, `BayDoor_02=1.0`,
    `BayDoor_03=0.50` smoothly articulated around the `r=0.42m` track elbow, sealing flush shut at `0.00`!).
  - Separate linked `AutoBay_HVAC_01..02` (`cad_hardware`) decoupled from `AutoBay_Rooftop_Skylights`.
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


def _build_hvac_mesh(m: dict, detail_tier: str = "high") -> bpy.types.Mesh:
    """Build zero-Z-fighting parametric rooftop HVAC condenser mesh via `vflib.arch.add_rooftop_hvac_bmesh`."""
    bm = bmesh.new()
    hvac_mats = [m["metal_steel"], m["cladding_dark"], m["metal_black"]]
    arch.add_rooftop_hvac_bmesh(
        bm,
        location=(0.0, 0.0, 0.0),
        width=1.44,
        depth=0.98,
        height=0.92,
        fan_count=2,
        detail_tier=detail_tier,
        mat_cabinet=0,
        mat_dark=1,
        mat_blade=2,
    )
    return sc.clean_finalize_mesh(bm, "Mesh_Parametric_HVAC_Unit", mats=hvac_mats, smooth=True, sharp_angle=35.0)


def build_main_shell(
    col_arch: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str = "high",
) -> tuple[list[bpy.types.Object], dict[str, arch.OpeningRecord], list[dict], arch.WallShellBuilder]:
    """Build monolithic welded `AutoBay_Shell`, `AutoBay_Facade_Trim`, `AutoBay_Glazing`, `AutoBay_EntryTransom`,
    usable hinged doors (`Showroom_EntryDoor`, `Rear_Workshop_Door`, `Rear_Showroom_Door`),
    canopy/marquee, rooftop skylights, and separate linked CAD HVAC units.
    """
    tier = detail.resolve_detail_tier(detail_tier, high_poly=True)
    objs: list[bpy.types.Object] = []
    hinges_all: list[dict] = []

    x0, x1 = sc.BLDG_X0, sc.BLDG_X1
    y0, y1 = sc.BLDG_Y0, sc.BLDG_Y1
    wt = sc.WALL_T
    rcx, rcy = x1 - sc.CORNER_RAD, y1 - sc.CORNER_RAD  # (9.20, 1.50)

    # When roads/sidewalks exist, seat masonry wall base 8 mm into concrete slab (0 back-to-back!).
    # When roads=False, rest exterior walls strictly flush at Z = 0.0000 m!
    z_wall_bot = (sc.Z_SW - 0.008) if sc.INCLUDE_ROADS else 0.000

    # ------------------------------------------------------------------
    # 1. Monolithic Welded `AutoBay_Shell` (WallShellBuilder + Welded Roof Bulkhead + Unified Roof Deck)
    #    1 single welded manifold island (`keep_quads=True`, 0 ngons, 0 step-straddle, 0 cross-island overlap!)
    # ------------------------------------------------------------------
    fp = sc.get_building_footprint(tier)
    wall_shell_mats = [
        m["stucco_main"],    # 0 exterior & interior stucco
        m["stucco_trim"],    # 1 opening reveals
        m["concrete_base"],  # 2 wall footing underside
        m["roof_membrane"],  # 3 welded waterproof roof deck
    ]
    ws = arch.WallShellBuilder(
        fp,
        wall_t=wt,
        z_bot=z_wall_bot,
        z_top=sc.Z_PARAPET_SHOP,
        mat_ext=0,
        mat_int=0,
        mat_reveal=1,
        mat_top=0,
        mat_bot=2,
    )

    # Stepped parapet heights aligned STRICTLY with West face of partition/bulkhead (`X_step = WP_X1 = 3.46`)!
    ws.set_parapet_height(sc.WP_X1 - x0, x1 - x0, sc.Z_PARAPET_SHOWROOM, wall_id="rear")
    ws.set_wall_height("east", sc.Z_PARAPET_SHOWROOM)
    ws.set_wall_height("corner_2", sc.Z_PARAPET_SHOWROOM)
    ws.set_parapet_height(0.0, rcx - sc.WP_X1, sc.Z_PARAPET_SHOWROOM, wall_id="front")

    # (a) 3 Front Garage Service Bay Openings (wall "front", s_front = rcx - x)
    bay_openings: dict[str, arch.OpeningRecord] = {}
    for bx, bname in zip(sc.BAY_CENTERS, sc.BAY_NAMES):
        s_a = rcx - (bx + sc.BAY_WIDTH * 0.5)
        s_b = rcx - (bx - sc.BAY_WIDTH * 0.5)
        bay_openings[bname] = ws.add_opening(
            "front", s_a, s_b, sc.Z_FLOOR_SHOP, sc.Z_BAY_TOP, kind="bay", name=bname
        )

    # (b) Front Showroom Double Entry Door + Transom Window Opening (wall "front")
    s_ed0 = rcx - sc.FRONT_ENTRY_X1
    s_ed1 = rcx - sc.FRONT_ENTRY_X0
    z_tr_bot = sc.Z_FLOOR_SHOWROOM + sc.FRONT_ENTRY_H
    op_front_entry = ws.add_opening(
        "front", s_ed0, s_ed1, sc.Z_FLOOR_SHOWROOM, z_tr_bot, kind="door", name="Front_Entry_Door"
    )
    op_transom = ws.add_opening(
        "front", s_ed0, s_ed1, z_tr_bot + 0.08, sc.Z_SHOWROOM_CEIL - 0.04, kind="window", name="Front_Entry_Transom"
    )

    # (c) Continuous Panoramic Showroom Curtain Wall (East -> G1 Curved SE Corner -> Front!)
    seg_east = fp.get_segment("east")
    seg_front = fp.get_segment("front")
    s_glz_start = seg_east["s_start"] + (-5.56 - y0)
    s_glz_end = seg_front["s_start"] + (rcx - 6.24)
    z_g0 = sc.Z_FLOOR_SHOWROOM + 0.34
    z_g1 = sc.Z_SHOWROOM_CEIL - 0.04
    op_panoramic = ws.add_opening(
        "perimeter", s_glz_start, s_glz_end, z_g0, z_g1, kind="window", name="Showroom_Panoramic_Glazing"
    )

    # (d) BOTH Real Through-Wall Rear Steel Service Doors (walkable interior corridors!)
    op_rear_shop = ws.add_opening(
        "rear",
        (sc.REAR_SHOP_DOOR_X - 0.5 * sc.REAR_DOOR_W) - x0,
        (sc.REAR_SHOP_DOOR_X + 0.5 * sc.REAR_DOOR_W) - x0,
        sc.Z_FLOOR_SHOP,
        sc.Z_FLOOR_SHOP + sc.REAR_DOOR_H,
        kind="door",
        name="Rear_Workshop_Door",
    )
    op_rear_show = ws.add_opening(
        "rear",
        (sc.REAR_SHOWROOM_DOOR_X - 0.5 * sc.REAR_DOOR_W) - x0,
        (sc.REAR_SHOWROOM_DOOR_X + 0.5 * sc.REAR_DOOR_W) - x0,
        sc.Z_FLOOR_SHOWROOM,
        sc.Z_FLOOR_SHOWROOM + sc.REAR_DOOR_H,
        kind="door",
        name="Rear_Showroom_Door",
    )

    # (e) 3 Real Recessed Rear Wall Louver Ventilation Openings (cleanly framed between lower & mid belt courses
    #     and clear of `Shop_WheelDisplayWall` at X = -6.95 .. -3.45!)
    vent_openings: list[arch.OpeningRecord] = []
    for idx_v, vx in enumerate((-2.55, 0.85, 4.35), start=1):
        op_v = ws.add_opening(
            "rear",
            (vx - 0.58) - x0,
            (vx + 0.58) - x0,
            sc.z_abs(3.42),
            sc.z_abs(3.98),
            kind="vent",
            name=f"Rear_Vent_{idx_v:02d}",
        )
        vent_openings.append(op_v)

    # (f) Roof Step-Divider Parapet Bulkhead Cross-Wall (`X = [3.46, 3.74]`, West face flush with X_step = 3.46!)
    #     Physically boolean-welded into `AutoBay_Shell` via `ws.build_welded` -> 0 step-straddle, 0 T-junction overlap!
    ws.add_cross_wall(
        (sc.SHOWROOM_SPLIT_X, sc.WP_Y0),
        (sc.SHOWROOM_SPLIT_X, sc.WP_Y1),
        wall_t=0.28,
        z_bot=sc.Z_ROOF_DECK - 0.04,
        z_top=sc.Z_PARAPET_SHOWROOM,
        wall_id="roof_bulkhead",
        align_to_parapet_step=True,
        seat_into_perimeter=True,
        mat_ext=0,
        mat_int=0,
        mat_reveal=1,
        mat_top=0,
        mat_bot=0,
    )

    shell_mats = [
        m["stucco_main"],    # 0
        m["stucco_trim"],    # 1
        m["cladding_dark"],  # 2
        m["metal_black"],    # 3
        m["metal_steel"],    # 4
        m["concrete_base"],  # 5
        m["roof_membrane"],  # 6
        m["canopy_teal"],    # 7
        m["coral_paint"],    # 8
    ]

    # Unified curved-clipped waterproof roof deck slab welded cleanly into `AutoBay_Shell` via MANIFOLD UNION
    bm_deck = bmesh.new()
    fp.extrude_slab(
        bm_deck,
        sc.Z_ROOF_DECK - 0.16,
        sc.Z_ROOF_DECK,
        inset=wt - 0.04,
        mat_top=3,
        mat_bot=3,
        mat_side=3,
    )
    ob_deck_tmp = qf.finalize_part(
        bm_deck, "__vf_autobay_roof_deck", col_arch, mats=wall_shell_mats, smooth=False, auto_uv=False, triangulate=False
    )
    try:
        ob_shell = ws.build_welded(
            col_arch,
            "AutoBay_Shell",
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

    sc.tag_asset(ob_shell, part="AutoBay_Shell", asset_set="hero", detail_class="arch_shell")
    objs.append(ob_shell)

    tx0, tx1 = 1.70, 5.45

    # ------------------------------------------------------------------
    # 1B. Universal Stepped Parapet Coping w/ Watertight Vertical Return Step Flashing
    #     (`vflib.arch.build_parapet_coping` — ZERO exposed white step or inside notch!)
    # ------------------------------------------------------------------
    s_tower_0 = seg_front["s_start"] + (rcx - tx1) + 0.04
    s_tower_1 = seg_front["s_start"] + (rcx - tx0) - 0.04
    ob_coping, _cop_info = arch.build_parapet_coping(
        col_arch,
        ws,
        "AutoBay_Parapet_Coping",
        drip_out=0.044,
        drip_in=0.042,
        skirt_drop=0.024,
        cap_height=0.080,
        step_flash_proj=0.036,
        mat=m["metal_black"],
        exclude_s_ranges=[(s_tower_0, s_tower_1)],
        asset_set="hero_openings",
    )
    sc.tag_asset(ob_coping, part="AutoBay_Parapet_Coping", asset_set="hero_openings", detail_class="arch_shell")
    objs.append(ob_coping)

    # ------------------------------------------------------------------
    # 1C. Universal Recessed Rear Wall Louver Vents (`vflib.arch.add_wall_louver_vent`)
    #     Auto-registers trim exclusion zones on `ws` so belt courses NEVER slice vents!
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
            mats={"frame": m["metal_black"], "blades": m["metal_steel"], "baffle": m["metal_black"]},
            wall_builder=ws,
            register_exclusion=True,
            asset_set="hero_openings",
        )
        sc.tag_asset(ob_vent, part=ob_vent.name, asset_set="hero_openings", detail_class="secondary_prop")
        objs.append(ob_vent)

    # ------------------------------------------------------------------
    # 1C-bis. Universal Monolithic Pure-Quad Bay Portal Frames (`vflib.arch.add_portal_frame`)
    #         Built BEFORE `add_plinth` so `opening.meta["casing_overlap"]` tucks `AutoBay_Base_Plinth`
    #         8 mm cleanly BEHIND every bay portal casing (`0` plinth clash, `0` stacked corner notch!)
    # ------------------------------------------------------------------
    for idx_b, bname in enumerate(sc.BAY_NAMES, start=1):
        ob_bp = arch.add_portal_frame(
            col_arch,
            bay_openings[bname],
            f"AutoBay_BayPortal_{idx_b:02d}",
            jamb_w=0.045,
            head_h=0.042,
            wall_embed=0.024,
            sill_embed=0.008,
            emit_casing=True,
            casing_overlap=0.052,
            casing_head_overlap=0.088,
            casing_proj=0.064,
            interior_wall_inset=0.014,
            emit_interior_casing=False,
            emit_threshold=True,
            threshold_h=0.004,
            threshold_embed=0.014,
            threshold_inset=0.032,
            mats={"frame": m["metal_black"], "threshold": m["metal_steel"]},
            detail_tier=tier.name,
            asset_set="hero_openings",
        )
        sc.tag_asset(ob_bp, part=ob_bp.name, asset_set="hero_openings", detail_class="secondary_prop")
        objs.append(ob_bp)

    # ------------------------------------------------------------------
    # 1D. Universal Flush-Grounded Base Plinth (`vflib.arch.add_plinth`)
    #     Strictly anchored to `ground_z = Z_SW` (or `0.0000 m` when roads=False), closed-loop `s=0`
    #     SW miter corner, and `margin=None` automatic `8 mm` exterior door-casing tuck (`0.0 mm` sliver)!
    # ------------------------------------------------------------------
    plinth_h = 0.30
    plinth_proj = 0.058
    z_plinth = sc.Z_SW
    ob_plinth = arch.add_plinth(
        col_arch,
        ws,
        "AutoBay_Base_Plinth",
        ground_z=sc.Z_SW,
        height=plinth_h,
        projection=plinth_proj,
        embed_wall=0.020,
        embed_below=0.006 if sc.INCLUDE_ROADS else 0.0,
        top_bevel=0.012,
        mat=m["concrete_base"],
        margin=None,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        asset_set="hero_openings",
    )
    sc.tag_asset(ob_plinth, part="AutoBay_Base_Plinth", asset_set="hero_openings", detail_class="arch_shell")
    objs.append(ob_plinth)

    # ------------------------------------------------------------------
    # 1E. Universal Structurally-Seated Facade Pilasters (`vflib.arch.add_facade_pilasters`)
    #     - East Showroom pilasters (`proj=0.092 > plinth_proj`) -> auto grounded wrapped pedestals to `Z_SW`!
    #     - Front Workshop fluted pilasters (`proj=0.044 <= plinth_proj - 12 mm`) -> 100% plinth-supported!
    # ------------------------------------------------------------------
    east_pil_s = [py - y0 for py in (-9.8, -8.8, -7.8, -6.8, -5.85)]
    ob_east_pil, _east_pil_recs = arch.add_facade_pilasters(
        col_arch,
        ws,
        "east",
        east_pil_s,
        name="AutoBay_East_Pilasters",
        width=0.28,
        projection=0.092,
        z_top=sc.Z_PARAPET_SHOWROOM - 0.22,
        ground_z=sc.Z_SW,
        plinth_top_z=sc.Z_SW + plinth_h,
        plinth_proj=plinth_proj,
        seat_mode="auto",
        mats=[m["stucco_trim"], m["concrete_base"]],
        bevel=0.006,
        asset_set="hero_openings",
    )
    sc.tag_asset(ob_east_pil, part="AutoBay_East_Pilasters", asset_set="hero_openings", detail_class="secondary_prop")
    objs.append(ob_east_pil)

    pier_spans = [
        (x0 + 0.02, sc.BAY_CENTERS[0] - sc.BAY_WIDTH * 0.5),
        (sc.BAY_CENTERS[0] + sc.BAY_WIDTH * 0.5, sc.BAY_CENTERS[1] - sc.BAY_WIDTH * 0.5),
        (sc.BAY_CENTERS[1] + sc.BAY_WIDTH * 0.5, sc.BAY_CENTERS[2] - sc.BAY_WIDTH * 0.5),
        (sc.BAY_CENTERS[2] + sc.BAY_WIDTH * 0.5, sc.FRONT_ENTRY_X0),
    ]
    z_pil_top = sc.Z_CANOPY_WALL - 0.244  # Embeds 11 mm into underside of anodized canopy ledger channel (0 b2b!)
    front_flute_s: list[float] = []
    for px0, px1 in pier_spans:
        cx_p = 0.5 * (px0 + px1)
        for off in (-0.22, 0.0, 0.22):
            if px0 + 0.16 < cx_p + off < px1 - 0.16:
                front_flute_s.append(rcx - (cx_p + off))
    ob_front_pil, _front_pil_recs = arch.add_facade_pilasters(
        col_arch,
        ws,
        "front",
        front_flute_s,
        name="AutoBay_Front_Pilasters",
        width=0.088,
        projection=0.044,
        z_top=z_pil_top - 0.095,
        ground_z=sc.Z_SW,
        plinth_top_z=sc.Z_SW + plinth_h,
        plinth_proj=plinth_proj,
        seat_mode="auto",
        mats=[m["stucco_trim"]],
        bevel=0.006,
        asset_set="hero_openings",
    )
    sc.tag_asset(ob_front_pil, part="AutoBay_Front_Pilasters", asset_set="hero_openings", detail_class="secondary_prop")
    objs.append(ob_front_pil)

    # ------------------------------------------------------------------
    # 2. Architectural Facade Trim, Belt Courses (Opening/Vent-Safe!), Marquee Tower, Cladding,
    #    Offset Downspout w/ Standoff Brackets, Rear Stoops/Hoods & Bay Portal Frames
    # ------------------------------------------------------------------
    bm_tr = bmesh.new()

    # Register Rear Door rain-hood & tie-rod zones on `ws` so rear trim never slices tie-rods!
    for dx in (sc.REAR_SHOP_DOOR_X, sc.REAR_SHOWROOM_DOOR_X):
        ws.add_exclusion_zone(
            "rear",
            (dx - 0.88) - x0,
            (dx + 0.88) - x0,
            sc.Z_FLOOR_SHOP + sc.REAR_DOOR_H + 0.08,
            sc.Z_FLOOR_SHOP + sc.REAR_DOOR_H + 0.45,
            kind="canopy",
            name=f"Rear_Hood_{dx:.1f}",
        )

    # Continuous welded mitered stucco belt courses wrapping SW -> West -> NW -> Rear -> NE -> East!
    # Passes `openings` & `exclusion_zones` to `sweep_profile_along_path` -> ZERO vent/trim collisions!
    fp_belt_wrap = arch.Footprint2D.from_corners(
        [(x0, y1 - 0.02, 0.0), (x0, y0, 0.0), (x1, y0, 0.0), (x1, -5.58, 0.0)],
        closed=False,
        detail_tier=tier,
    )
    for bz_leg, b_proj, b_h in ((4.12, 0.14, 0.15), (6.24, 0.10, 0.14)):
        b_prof = [
            (-0.02, 0.000),
            (b_proj - 0.012, 0.000),
            (b_proj, 0.012),
            (b_proj, b_h - 0.012),
            (b_proj - 0.012, b_h),
            (-0.02, b_h),
        ]
        arch.sweep_profile_along_path(
            bm_tr,
            fp_belt_wrap,
            b_prof,
            closed_path=False,
            up_lock="+Z",
            mat_idx=1,
            z_base=sc.z_abs(bz_leg),
            openings=list(ws.openings.values()),
            exclusion_zones=ws._exclusions,
            clearance_margin=0.025,
        )
    # Rear lower datum belt course (`z_abs(3.22)..z_abs(3.32)`) cleanly ABOVE door hood tie-rods (`<= 3.15 m`)
    # AND cleanly BELOW rear louver vents (`>= 3.40 m`), routed via `ws.add_horizontal_trim`!
    ws.add_horizontal_trim(
        bm_tr,
        [(-0.02, 0.0), (0.075, 0.0), (0.085, 0.01), (0.085, 0.09), (0.075, 0.10), (-0.02, 0.10)],
        z_base=sc.z_abs(3.22),
        wall_id="rear",
        s0=0.04,
        s1=(x1 - x0) - 0.04,
        mat_idx=1,
        margin=0.025,
    )

    # Seamless G1 Continuous Curved Streamline Moderne Eyebrows (ZERO straight-to-curve ledges!)
    fp_eyebrow = arch.Footprint2D.from_corners(
        [(x1, -5.85, 0.0), (x1, y1, sc.CORNER_RAD), (5.42, y1, 0.0)],
        closed=False,
        detail_tier=tier,
    )
    for ez_legacy, eth, proj in ((4.75, 0.20, 0.62), (6.36, 0.16, 0.44)):
        ez = sc.z_abs(ez_legacy)
        eb_prof = [
            (-0.06, 0.000),
            (proj - 0.016, 0.000),
            (proj, 0.016),
            (proj, eth - 0.016),
            (proj - 0.016, eth),
            (-0.06, eth),
        ]
        arch.sweep_profile_along_path(
            bm_tr, fp_eyebrow, eb_prof, closed_path=False, up_lock="+Z", mat_idx=1, z_base=ez
        )

    # Continuous swept teal nose accent stripes on both Streamline Moderne eyebrows (inset 12 mm at ends -> 0 ZF!)
    fp_eyebrow_stripe = arch.Footprint2D.from_corners(
        [(x1, -5.838, 0.0), (x1, y1, sc.CORNER_RAD), (5.432, y1, 0.0)],
        closed=False,
        detail_tier=tier,
    )
    for ez_legacy, eth, proj in ((4.75, 0.20, 0.62), (6.36, 0.16, 0.44)):
        ez = sc.z_abs(ez_legacy)
        stripe_prof = [
            (proj - 0.008, eth * 0.34),
            (proj + 0.022, eth * 0.34),
            (proj + 0.022, eth * 0.66),
            (proj - 0.008, eth * 0.66),
        ]
        arch.sweep_profile_along_path(
            bm_tr, fp_eyebrow_stripe, stripe_prof, closed_path=False, up_lock="+Z", mat_idx=7, z_base=ez
        )

    # Continuous swept stone window sill ledge wrapping East -> SE Curved Corner -> Front showroom glass!
    # Top at `z_g0 + 0.004` seats vertical jamb casings (`Z >= z_g0`) cleanly into stone sill -> 0 gap, 0 ZF!
    fp_sill = arch.Footprint2D.from_corners(
        [(x1, -5.62, 0.0), (x1, y1, sc.CORNER_RAD), (6.18, y1, 0.0)],
        closed=False,
        detail_tier=tier,
    )
    arch.sweep_profile_along_path(
        bm_tr,
        fp_sill,
        [(-wt - 0.028, 0.0), (0.044, 0.0), (0.048, 0.008), (0.048, 0.048), (0.040, 0.054), (-wt - 0.028, 0.054)],
        closed_path=False,
        up_lock="+Z",
        mat_idx=5,
        z_base=z_g0 - 0.050,
    )

    # West Wall Offset Aluminum Roof Downspout with Cast Standoff Brackets & Belt-Course Jog Bends!
    # Clears EVERY belt course (z_abs 4.12 proj=0.14 & z_abs 6.24 proj=0.10) cleanly by >= 28 mm!
    ds_y = y0 + 0.55
    ds_x_wall = x0
    ds_x_in = x0 - 0.095   # normal run (95 mm from wall -> 50 mm air gap)
    ds_x_out = x0 - 0.225  # offset run clearing 140 mm belt course by 40 mm!
    ds_pts = [
        (ds_x_wall + 0.04, ds_y, sc.Z_ROOF_DECK - 0.08),
        (ds_x_out, ds_y, sc.Z_ROOF_DECK - 0.08),
        (ds_x_out, ds_y, sc.z_abs(3.86)),
        (ds_x_in, ds_y, sc.z_abs(3.52)),
        (ds_x_in, ds_y, z_plinth + plinth_h + 0.16),
        (ds_x_in - 0.18, ds_y, z_plinth + 0.09),
    ]
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    msegs = tier.resolve_segs("minor")
    bsegs = tier.resolve_segs("bevel")
    qf.add_spline_tube(bm_tr, ds_pts, 0.044, segs=hsegs, mat_idx=4, fillet_radius=0.11, fillet_arc_segs=max(3, tier.resolve_segs("fillet") // 2))
    # Cast leader head collector box at roof scupper + wall standoff brackets (narrower Z than collar -> 0 ZF!)
    qf.add_box_bounds(
        bm_tr, ds_x_out - 0.08, ds_x_wall + 0.02, ds_y - 0.11, ds_y + 0.11,
        sc.Z_ROOF_DECK - 0.22, sc.Z_ROOF_DECK + 0.04, mat_idx=4, bevel=0.008, bevel_segments=bsegs,
    )
    for bz_br, x_pipe in (
        (sc.z_abs(5.15), ds_x_out),
        (sc.z_abs(3.10), ds_x_in),
        (sc.z_abs(1.90), ds_x_in),
        (sc.z_abs(0.95), ds_x_in),
    ):
        qf.add_box_bounds(
            bm_tr, x_pipe + 0.032, ds_x_wall + 0.02, ds_y - 0.020, ds_y + 0.020,
            bz_br - 0.012, bz_br + 0.012, mat_idx=3, bevel=0.004, bevel_segments=bsegs,
        )
        qf.add_revolved_ring(bm_tr, (x_pipe, ds_y, bz_br), 0.026, 0.056, 0.036, segs=hsegs, bevel=0.004, bevel_segments=bsegs, mat_idx=3)

    # Rear Electrical Panels & Offset Conduits (clearing rear belt courses!)
    for ex in (-11.6, -10.8):
        qf.add_box_bounds(bm_tr, ex - 0.28, ex + 0.28, y0 - 0.20, y0 + 0.02, sc.z_abs(1.35), sc.z_abs(2.25), mat_idx=4, bevel=0.008, bevel_segments=bsegs)
        c_pts = [
            (ex, y0 - 0.10, sc.z_abs(2.22)),
            (ex, y0 - 0.10, sc.z_abs(2.82)),
            (ex, y0 - 0.19, sc.z_abs(3.15)),
            (ex, y0 - 0.19, sc.z_abs(4.42)),
            (ex, y0 - 0.11, sc.z_abs(4.72)),
            (ex, y0 - 0.11, sc.z_abs(5.10)),
            (ex, y0 + 0.03, sc.z_abs(5.10)),
        ]
        qf.add_spline_tube(bm_tr, c_pts, 0.026, segs=tsegs, mat_idx=4, fillet_radius=0.068, fillet_arc_segs=max(3, tier.resolve_segs("fillet") // 2))

    # Rear Concrete Stoops & Overhead Rain Hoods flanking BOTH real rear doors (tie-rods cleanly below 3.22 m belt!)
    for dx in (sc.REAR_SHOP_DOOR_X, sc.REAR_SHOWROOM_DOOR_X):
        if sc.INCLUDE_ROADS:
            qf.add_box_bounds(
                bm_tr, dx - 0.72, dx + 0.72, y0 - 0.94, y0 - 0.008,
                z_wall_bot + 0.006, sc.Z_FLOOR_SHOP - 0.012, mat_idx=5, bevel=0.010,
            )
        # Beveled steel canopy rain hood cleanly above door frame (`2.83 .. 2.94 m`)
        z_hood0 = sc.Z_FLOOR_SHOP + sc.REAR_DOOR_H + 0.11
        z_hood1 = z_hood0 + 0.11
        qf.add_box_bounds(
            bm_tr, dx - 0.84, dx + 0.84, y0 - 0.72, y0 + 0.02,
            z_hood0, z_hood1,
            mat_idx=3, bevel=0.008,
        )
        # Tension tie-rods anchored cleanly at `z_hood1 + 0.19` (`3.12 m` — 95 mm clear below `3.22 m` belt course!)
        z_rod_wall = z_hood1 + 0.19
        for sx_h in (-0.72, 0.72):
            qf.add_cylinder(
                bm_tr, (dx + sx_h, y0 + 0.02, z_rod_wall),
                (dx + sx_h, y0 - 0.60, z_hood1 - 0.02),
                0.014, segs=tsegs, mat_idx=4,
            )
            qf.add_box(bm_tr, (dx + sx_h, y0 - 0.018, z_rod_wall), (0.06, 0.044, 0.06), mat_idx=3, bevel=0.004)

    # West Wall Ribbed Architectural Dark Metal Cladding Band
    qf.add_box_bounds(bm_tr, x0 - 0.052, x0 + 0.02, y0 + 0.85, y1 - 0.60, sc.z_abs(4.30), sc.z_abs(6.18), mat_idx=2, bevel=0.008)
    for ry_i in range(27):
        ry = y0 + 1.05 + ry_i * 0.44
        if ry < y1 - 0.75:
            qf.add_box_bounds(bm_tr, x0 - 0.088, x0 - 0.038, ry - 0.032, ry + 0.032, sc.z_abs(4.34), sc.z_abs(6.14), mat_idx=3)

    # Front Workshop Pier Capital Blocks cleanly terminating `AutoBay_Front_Pilasters` flutes into canopy ledger!
    for px0, px1 in pier_spans:
        cx_p = 0.5 * (px0 + px1)
        qf.add_box_bounds(bm_tr, cx_p - 0.32, cx_p + 0.32, y1 - 0.02, y1 + 0.072, z_pil_top - 0.11, z_pil_top, mat_idx=1, bevel=0.008)

    # Upper Front Workshop Ribbed Metal Fascia Cladding Band (clear of canopy ledger top & marquee side!)
    qf.add_box_bounds(bm_tr, x0 + 0.36, 1.66, y1 - 0.02, y1 + 0.062, sc.z_abs(4.76), sc.z_abs(6.32), mat_idx=2, bevel=0.008)
    for rx_i in range(36):
        rx = x0 + 0.62 + rx_i * 0.43
        if rx < 1.56:
            qf.add_box_bounds(bm_tr, rx - 0.032, rx + 0.032, y1 + 0.044, y1 + 0.090, sc.z_abs(4.80), sc.z_abs(6.28), mat_idx=3)

    # Note: Monolithic pure-quad Bay Portal Frames (`AutoBay_BayPortal_01..03`) are built via
    # `vflib.arch.add_portal_frame` in Section 1C-bis above!

    # Stepped Miami Art Deco Central Marquee Tower (X = 1.70 .. 5.45, Z up to Z_PARAPET_TOWER)
    qf.add_box_bounds(bm_tr, tx0, tx1, y1 - wt - 0.055, y1 + 0.245, sc.Z_CANOPY_WALL - 0.012, sc.z_abs(7.52), mat_idx=0, bevel=0.012)
    qf.add_box_bounds(bm_tr, tx0 + 0.32, tx1 - 0.32, y1 - wt - 0.025, y1 + 0.305, sc.z_abs(7.46), sc.z_abs(8.02), mat_idx=1, bevel=0.012)
    qf.add_box_bounds(bm_tr, tx0 + 0.72, tx1 - 0.72, y1 - wt + 0.008, y1 + 0.365, sc.z_abs(7.96), sc.Z_PARAPET_TOWER, mat_idx=1, bevel=0.012)
    qf.add_box_bounds(bm_tr, tx0 + 0.68, tx1 - 0.68, y1 - wt - 0.042, y1 + 0.402, sc.Z_PARAPET_TOWER - 0.014, sc.Z_PARAPET_TOWER + 0.072, mat_idx=3, bevel=0.008)
    qf.add_box_bounds(bm_tr, tx0 + 0.85, tx1 - 0.85, y1 + 0.18, y1 + 0.388, sc.z_abs(4.78), sc.z_abs(8.22), mat_idx=2, bevel=0.008)
    for fx in (tx0 + 1.05, tx0 + 1.45, 0.5 * (tx0 + tx1), tx1 - 1.45, tx1 - 1.05):
        h_fin = sc.z_abs(8.42 if abs(fx - 0.5 * (tx0 + tx1)) < 0.2 else (8.10 if abs(fx - 0.5 * (tx0 + tx1)) < 0.6 else 7.68))
        qf.add_box_bounds(bm_tr, fx - 0.055, fx + 0.055, y1 + 0.32, y1 + 0.51, sc.z_abs(4.76), h_fin, mat_idx=1, bevel=0.008)
    for sz_leg, mi in ((5.35, 7), (5.58, 8), (7.18, 7), (7.38, 8)):
        sz = sc.z_abs(sz_leg)
        qf.add_box_bounds(bm_tr, tx0 - 0.06, tx1 + 0.06, y1 + 0.14, y1 + 0.34, sz, sz + 0.085, mat_idx=mi, bevel=0.006)

    # Roof Bulkhead Top Coping Cap aligned to welded bulkhead `[WP_X1=3.46, SH_X0=3.74]`
    # Tucks cleanly under rear perimeter coping inner drip & into front marquee tower back (0 notch, 0 coplanar ZF!)
    qf.add_box_bounds(
        bm_tr, sc.WP_X1 - 0.032, sc.SH_X0 + 0.036,
        y0 + wt + 0.016, y1 - wt - 0.044,
        sc.Z_PARAPET_SHOWROOM - 0.020, sc.Z_PARAPET_SHOWROOM + 0.072, mat_idx=3, bevel=0.006,
    )

    ob_trim = sc.clean_finalize_part(
        bm_tr, "AutoBay_Facade_Trim", col_arch, mats=shell_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="hero_trim",
    )
    sc.tag_asset(ob_trim, part="AutoBay_Facade_Trim", asset_set="hero_trim", detail_class="secondary_prop")
    objs.append(ob_trim)

    # ------------------------------------------------------------------
    # 3. Universal Gap-Free Panoramic Showroom Curtain Wall & Front Entry Transom
    #    (`vflib.arch.add_curtain_wall` + `vflib.arch.add_window_assembly` — 0.0 mm jamb gaps,
    #    quad-clean WEIGHTED_NORMAL mullions w/ 0 bevel shading twist, separate *_Glass meshes!)
    # ------------------------------------------------------------------
    z_tr_bar = sc.Z_FLOOR_SHOWROOM + sc.FRONT_ENTRY_H + 0.04
    ob_glz = arch.add_curtain_wall(
        col_arch,
        op_panoramic,
        "AutoBay_Glazing",
        mats={"frame": m["metal_black"], "glass": m["glass_clear"]},
        detail_tier=tier,
        asset_set="hero_openings",
        separate_glass=True,
        frame_t=0.056,
        frame_d=wt + 0.024,
        wall_embed=0.020,
        jamb_w=0.056,
        mullion_w=0.064,
        mullion_d=0.144,
        mullion_spacing=1.28,
        mullions_at_corners=True,
        transom_z=z_tr_bar,
        transom_h=0.068,
        transom_d=0.120,
        emit_casing=True,
        casing_overlap=0.026,
        casing_proj=0.020,
        emit_sill_casing=False,  # Stone sill ledge below supports sill cleanly with 0 ZF!
        glass_t=0.016,
        glass_embed=0.014,
        bevel=0.002,
    )
    sc.tag_asset(ob_glz, part="AutoBay_Glazing", asset_set="hero_openings", detail_class="glazing")
    objs.append(ob_glz)
    ob_glz_g = bpy.data.objects.get(str(ob_glz.get("vf_glass_object") or ""))
    if ob_glz_g is not None:
        sc.tag_asset(ob_glz_g, part=ob_glz_g.name, asset_set="glazing", role="glass", detail_class="glazing")
        objs.append(ob_glz_g)

    ob_transom = arch.add_window_assembly(
        col_arch,
        op_transom,
        "AutoBay_EntryTransom",
        mats={"frame": m["metal_black"], "glass": m["glass_clear"]},
        detail_tier=tier,
        asset_set="hero_openings",
        separate_glass=True,
        frame_t=0.048,
        frame_d=wt + 0.020,
        wall_embed=0.020,
        emit_casing=True,
        casing_overlap=0.024,
        casing_proj=0.018,
        emit_sill_casing=True,
        mullion_cols=2,
        mullion_rows=1,
        mullion_w=0.044,
        mullion_d=0.120,
        glass_t=0.014,
        glass_embed=0.012,
        bevel=0.002,
    )
    sc.tag_asset(ob_transom, part="AutoBay_EntryTransom", asset_set="hero_openings", detail_class="glazing")
    objs.append(ob_transom)
    ob_tr_g = bpy.data.objects.get(str(ob_transom.get("vf_glass_object") or ""))
    if ob_tr_g is not None:
        sc.tag_asset(ob_tr_g, part=ob_tr_g.name, asset_set="glazing", role="glass", detail_class="glazing")
        objs.append(ob_tr_g)

    # ------------------------------------------------------------------
    # 4. Usable Hinged Entry & Rear Service Doors (`vflib.doors.build_hinged_door_assembly`)
    #    - Front Showroom Double Glazed Entry Doors: 3.5 mm tight center gap + 12 mm T-astragal + separate *_Glass leaves
    #    - Rear Workshop & Rear Showroom Steel Service Doors: through-wall cutouts + interior panic crash bars!
    # ------------------------------------------------------------------
    front_door_res = doors.build_hinged_door_assembly(
        col_arch,
        op_front_entry,
        "Showroom_EntryDoor",
        style="glazed",
        double=True,
        swing_dir=+1,
        mats={
            "frame": m["metal_black"],
            "leaf": m["metal_black"],
            "glass": m["glass_clear"],
            "hardware": m["metal_steel"],
        },
        detail_tier=tier,
        animate=True,
        open_angle_deg=92.0,
        asset_set="hero_openings",
        separate_glass=True,
    )
    for dob in [front_door_res["frame"]] + list(front_door_res["leaves"]):
        sc.tag_asset(dob, part=dob.name, asset_set="hero_openings", movable=(dob in front_door_res["leaves"]))
        objs.append(dob)
    for gob in front_door_res.get("glass_leaves", []):
        sc.tag_asset(gob, part=gob.name, asset_set="glazing", role="glass", detail_class="glazing", movable=True)
        objs.append(gob)
    hinges_all.extend(front_door_res["hinges"])

    for r_op, r_name in ((op_rear_shop, "Rear_Workshop_Door"), (op_rear_show, "Rear_Showroom_Door")):
        r_res = doors.build_hinged_door_assembly(
            col_arch,
            r_op,
            r_name,
            style="solid",
            double=False,
            swing_dir=+1,
            hinge_side="left",
            mats={
                "frame": m["metal_black"],
                "leaf": m["cladding_dark"],
                "hardware": m["metal_steel"],
            },
            detail_tier=tier,
            animate=True,
            open_angle_deg=95.0,
            asset_set="hero_openings",
        )
        for dob in [r_res["frame"]] + list(r_res["leaves"]):
            sc.tag_asset(dob, part=dob.name, asset_set="hero_openings", movable=(dob in r_res["leaves"]))
            objs.append(dob)
        hinges_all.extend(r_res["hinges"])

    # ------------------------------------------------------------------
    # 5. Cantilevered Architectural Canopy w/ Ledger Channel & Pier Gussets + Dual-UV Signage
    # ------------------------------------------------------------------
    bm_c = bmesh.new()
    can_mats = [
        m["cladding_dark"],   # 0 roof/top
        m["canopy_teal"],     # 1 teal soffit
        m["metal_black"],     # 2 charcoal steel fascia & tie-rods
        m["metal_steel"],     # 3 clevis brackets & sign bezels
        m["sign_marquee"],    # 4 AUTO BAY CUSTOMS main marquee GraphicUV
        m["sign_bay_03"],     # 5 West Bay (X=-10.4) -> 03 PERFORMANCE & DYNO
        m["sign_bay_02"],     # 6 Center Bay (X=-5.2) -> 02 BESPOKE WRAPS & WHEELS
        m["sign_bay_01"],     # 7 East/Showroom Bay (X=0.0) -> 01 DETAILING & AERO LAB
    ]
    # Full-width wall steel ledger channel receiving sloped canopy rear edge cleanly (Fixes Canopy-Pier Junction!)
    qf.add_box_bounds(
        bm_c, -14.16, 9.22, y1 - 0.02, y1 + 0.08,
        sc.Z_CANOPY_WALL - 0.255, sc.Z_CANOPY_WALL + 0.025, mat_idx=2, bevel=0.006,
    )
    _add_sloped_canopy_slab(
        bm_c, -14.15, 9.20, y1 + 0.04, 5.25,
        sc.Z_CANOPY_WALL - 0.22, sc.Z_CANOPY_FRONT - 0.22, 0.22,
        mat_top=0, mat_bot=1, mat_fascia=2,
    )
    qf.add_box_bounds(bm_c, -14.18, 9.23, 5.235, 5.285, sc.Z_CANOPY_FRONT - 0.232, sc.Z_CANOPY_FRONT + 0.012, mat_idx=3, bevel=0.008)
    for rod_x in (-13.25, -7.80, -2.60, 2.85, 6.20, 8.95):
        p_wall = Vector((rod_x, y1 - 0.02, sc.Z_CANOPY_WALL + 1.05))
        p_can = Vector((rod_x, 4.95, sc.Z_CANOPY_FRONT - 0.02))
        qf.add_cylinder(bm_c, p_wall, p_can, 0.020, segs=hsegs, mat_idx=2)
        qf.add_box(bm_c, (rod_x, y1 + 0.045, p_wall.z), (0.16, 0.14, 0.22), mat_idx=3, bevel=0.006)
        qf.add_box(bm_c, (rod_x, 4.95, p_can.z + 0.045), (0.12, 0.14, 0.08), mat_idx=3, bevel=0.005)
        # Beveled under-canopy steel wall-gusset bracket at each pier (20 mm below ledger bottom -> 0 ZF!)
        qf.add_box_bounds(
            bm_c, rod_x - 0.045, rod_x + 0.045, y1 - 0.01, y1 + 0.42,
            sc.Z_CANOPY_WALL - 0.275, sc.Z_CANOPY_WALL - 0.185, mat_idx=2, bevel=0.005,
        )

    # Main Marquee Cabinet (`AUTO BAY CUSTOMS`)
    mq_cx = -5.70
    mq_w, mq_h, mq_z = 13.60, 1.32, sc.z_abs(5.62)
    qf.add_box(bm_c, (mq_cx, y1 + 0.16, mq_z), (mq_w + 0.18, 0.30, mq_h + 0.16), mat_idx=2, bevel=0.014)
    qf.add_box(bm_c, (mq_cx, y1 + 0.30, mq_z), (mq_w + 0.08, 0.06, mq_h + 0.08), mat_idx=3, bevel=0.008)
    qf.add_uv_mapped_sign_plate(
        bm_c, (mq_cx, y1 + 0.336, mq_z), mq_w, mq_h, thickness=0.024,
        facing_axis="+Y", mat_front=4, mat_back=2, uv_rect=(0.0, 0.0, 1.0, 1.0),
    )

    # 3 Overhead Bay Header Plaques
    for bx, smat in zip(sc.BAY_CENTERS, (5, 6, 7)):
        bh_z = sc.Z_BAY_TOP + 0.22
        bw, bh = 2.60, 0.44
        qf.add_box(bm_c, (bx, y1 + 0.09, bh_z), (bw + 0.10, 0.16, bh + 0.08), mat_idx=2, bevel=0.008)
        qf.add_uv_mapped_sign_plate(
            bm_c, (bx, y1 + 0.176, bh_z), bw, bh, thickness=0.022,
            facing_axis="+Y", mat_front=smat, mat_back=2, uv_rect=(0.0, 0.0, 1.0, 1.0),
        )

    ob_can = sc.clean_finalize_part(
        bm_c, "AutoBay_Canopy_And_Marquee", col_arch, mats=can_mats, smooth=True, sharp_angle=35.0, asset_set="signage"
    )
    sc.tag_asset(ob_can, part="AutoBay_Canopy_And_Marquee", asset_set="signage", detail_class="secondary_prop")
    objs.append(ob_can)

    # ------------------------------------------------------------------
    # 6. Linked Monolithic Skylight Monitors (`vflib.arch.add_skylight_bmesh`)
    #    + Rooftop HVAC Curbs, Plenum Ducts & Exhaust Stacks (DECOUPLED from CAD HVAC!)
    # ------------------------------------------------------------------
    z_rf = sc.Z_ROOF_DECK
    bm_sky = bmesh.new()
    arch.add_skylight_bmesh(
        bm_sky,
        location=(0.0, 0.0, 0.0),
        width=2.70,
        depth=4.00,
        curb_h=0.34,
        cap_h=0.10,
        roof_embed=0.04,
        wall_t=0.08,
        cap_overhang=0.050,
        mullion_cols=0,
        mullion_rows=3,
        mullion_w=0.060,
        glass_t=0.022,
        glass_embed=0.018,
        mat_frame=0,
        mat_glass=1,
    )
    bm_sky_glass = arch._split_bmesh_by_material_index(bm_sky, 1)
    sky_mesh = sc.clean_finalize_mesh(
        bm_sky, "Mesh_AutoBay_Skylight", mats=[m["metal_black"]], smooth=True, sharp_angle=35.0, triangulate=False
    )
    sky_glass_mesh = sc.clean_finalize_mesh(
        bm_sky_glass, "Mesh_AutoBay_Skylight_Glass", mats=[m["glass_clear"]], smooth=False, sharp_angle=35.0, triangulate=False
    )
    for idx_s, bx in enumerate(sc.BAY_CENTERS, start=1):
        sky_name = f"AutoBay_Skylight_{idx_s:02d}"
        ob_sky = qf.spawn_instance(
            sky_name,
            sky_mesh,
            col_arch,
            loc=(bx, -3.80, z_rf),
            asset_set="hero_trim",
            instanced=True,
        )
        ob_sky["vf_arch_role"] = "skylight"
        ob_sky["vf_monolithic_frame"] = True
        ob_sky["vf_window_role"] = "skylight"
        ob_sky["vf_glass_object"] = f"{sky_name}_Glass"
        sc.tag_asset(ob_sky, part=ob_sky.name, asset_set="hero_trim", detail_class="arch_shell", instanced=True)
        objs.append(ob_sky)

        ob_sky_g = qf.spawn_instance(
            f"{sky_name}_Glass",
            sky_glass_mesh,
            col_arch,
            loc=(bx, -3.80, z_rf),
            asset_set="glazing",
            instanced=True,
        )
        ob_sky_g["vf_arch_role"] = "glass"
        ob_sky_g["vf_window_role"] = "glass"
        ob_sky_g["vf_parent_window"] = sky_name
        sc.tag_asset(ob_sky_g, part=ob_sky_g.name, asset_set="glazing", role="glass", detail_class="glazing", instanced=True)
        objs.append(ob_sky_g)

    bm_r = bmesh.new()
    roof_mats = [
        m["metal_steel"],    # 0 galvanized ducts & exhaust stacks
        m["metal_black"],    # 1 HVAC & exhaust curbs
    ]
    # Curb pads under separate linked parametric HVAC units + galvanized main plenum ducts (ZERO HVAC clipping!)
    hvac_locs = ((-11.2, -8.2), (-6.8, -8.2))
    for hx, hy in hvac_locs:
        qf.add_box_bounds(bm_r, hx - 0.80, hx + 0.80, hy - 0.58, hy + 0.58, z_rf - 0.04, z_rf + 0.140, mat_idx=1, bevel=0.008)

    # Connecting plenum ducts embedded 14 mm cleanly into HVAC cabinets & 20 mm above exhaust curbs -> 0 B2B, 0 ZF!
    qf.add_box_bounds(bm_r, -10.50, -7.50, -8.42, -7.98, z_rf + 0.26, z_rf + 0.56, mat_idx=0, bevel=0.008)
    qf.add_box_bounds(bm_r, -6.10, -1.0, -8.42, -7.98, z_rf + 0.26, z_rf + 0.56, mat_idx=0, bevel=0.008)
    for sx, sy in ((-1.2, -8.3), (0.6, -8.3)):
        qf.add_box_bounds(bm_r, sx - 0.42, sx + 0.42, sy - 0.42, sy + 0.42, z_rf - 0.04, z_rf + 0.24, mat_idx=1, bevel=0.008, bevel_segments=bsegs)
        qf.add_cylinder(bm_r, (sx, sy, z_rf + 0.22), (sx, sy, z_rf + 1.75), 0.24, segs=hsegs, mat_idx=0)
        qf.add_torus_ring(bm_r, (sx, sy, z_rf + 0.95), 0.255, 0.018, major_segs=hsegs, minor_segs=msegs, mat_idx=1)
        for k in range(3):
            a = k * math.tau / 3.0
            qf.add_cylinder(
                bm_r,
                (sx + 0.22 * math.cos(a), sy + 0.22 * math.sin(a), z_rf + 1.68),
                (sx + 0.24 * math.cos(a), sy + 0.24 * math.sin(a), z_rf + 1.99),
                0.013, segs=msegs, mat_idx=1,
            )
        qf.add_cylinder(bm_r, (sx, sy, z_rf + 1.96), (sx, sy, z_rf + 2.18), 0.36, 0.04, segs=hsegs, mat_idx=0)

    ob_roof = sc.clean_finalize_part(
        bm_r, "AutoBay_Rooftop_Ducts", col_arch, mats=roof_mats, smooth=True, sharp_angle=35.0, triangulate=False, asset_set="hero_trim"
    )
    sc.tag_asset(ob_roof, part="AutoBay_Rooftop_Ducts", asset_set="hero_trim", detail_class="secondary_prop")
    objs.append(ob_roof)

    # Separate Linked Zero-Z-Fighting Parametric Rooftop HVAC Units (`vflib.arch.add_rooftop_hvac_bmesh`)
    # Embedded 4 mm into steel roof curb pad top (`z_rf + 0.140`) -> ZERO coplanar back-to-back faces!
    hvac_mesh = _build_hvac_mesh(m, detail_tier=tier.name)
    for idx_h, (hx, hy) in enumerate(hvac_locs, start=1):
        ob_hvac = qf.spawn_instance(
            f"AutoBay_HVAC_{idx_h:02d}",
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

    return objs, bay_openings, hinges_all, ws


def build_bay_rollup_doors(
    col_arch: bpy.types.Collection,
    m: dict,
    bay_openings: dict[str, arch.OpeningRecord],
    *,
    detail_tier: str = "high",
) -> tuple[list[bpy.types.Object], list[bpy.types.Object], list[dict]]:
    """Build ALL 3 animated bendable sectional bay doors via `vflib.doors.build_sectional_bay_door`.

    Returns `(mesh_objects, armature_objects, bay_door_metas)`:
      - `BayDoor_01` (East / Showroom side, X=0.0): `open_fraction = 1.00` (fully open overhead)
      - `BayDoor_02` (Center, X=-5.2): `open_fraction = 1.00` (fully open overhead)
      - `BayDoor_03` (West, X=-10.4): `open_fraction = 0.50` (smoothly articulated around elbow!)
    Every door has Blender 5.x Slotted NLA `Open` & `Close` actions and seals flush at `0.00`!
    """
    mesh_objs: list[bpy.types.Object] = []
    arm_objs: list[bpy.types.Object] = []
    metas: list[dict] = []

    bay_mats = {
        "frame": m["metal_black"],
        "track": m["metal_steel"],
        "glass": m["glass_clear"],
        "rubber": m["rubber_black"],
    }

    for bname, open_frac in zip(sc.BAY_NAMES, sc.BAY_OPEN_FRACTIONS):
        op = bay_openings[bname]
        res = doors.build_sectional_bay_door(
            col_arch,
            op,
            bname,
            panel_count=5,
            r_elbow=0.42,
            open_fraction=open_frac,
            mats=bay_mats,
            detail_tier=detail_tier,
            animate=True,
            glazed_from_panel=0,  # Full-view glazed luxury exotic auto bay doors!
            window_cols=4,
            max_z_overhead=sc.Z_TRUSS_BOT - 0.25,
            asset_set="bay_doors",
        )
        tr_ob = res["track_mesh"]
        fr_ob = res["frame"]
        gl_ob = res["glass"]
        arm_ob = res["armature"]

        sc.tag_asset(tr_ob, part=tr_ob.name, asset_set="bay_doors", detail_class="secondary_prop")
        sc.tag_asset(fr_ob, part=fr_ob.name, asset_set="bay_doors")
        mesh_objs.extend([tr_ob, fr_ob])
        if gl_ob is not None:
            sc.tag_asset(gl_ob, part=gl_ob.name, asset_set="bay_doors", role="glass", detail_class="glazing")
            mesh_objs.append(gl_ob)
        arm_objs.append(arm_ob)
        metas.append(res["meta"])

    return mesh_objs, arm_objs, metas


def build_interior_architecture(
    col_int: bpy.types.Collection,
    m: dict,
    ws_shell: arch.WallShellBuilder,
    *,
    detail_tier: str = "high",
) -> list[bpy.types.Object]:
    """Build epoxy workshop floor w/ CAD grates, CURVED-CLIPPED showroom terrazzo floor & ceiling soffit
    (`Footprint2D.extrude_slab` -> ZERO SE corner poke-through, ZERO door sill strip!), ONE welded pierced
    Shop<->Showroom structural partition wall + gap-free `Interior_Viewing_Window` (`add_window_assembly`),
    roof trusses, and casing-tucked wainscoting & baseboards (`ws.add_interior_wainscot` / `add_interior_baseboard`).
    """
    tier = detail.resolve_detail_tier(detail_tier, high_poly=True)
    bm = bmesh.new()
    int_mats = [
        m["epoxy_shop"],          # 0
        m["epoxy_stripe_cyan"],   # 1
        m["epoxy_stripe_yellow"], # 2
        m["terrazzo_showroom"],   # 3
        m["terrazzo_border"],     # 4
        m["metal_black"],         # 5
        m["stucco_trim"],         # 6
        m["metal_steel"],         # 7
        m["cladding_dark"],       # 8
    ]

    x0, y0 = sc.BLDG_X0, sc.BLDG_Y0
    z_slab_bot = (sc.Z_SW - 0.014) if sc.INCLUDE_ROADS else 0.006
    z_floor_top = sc.Z_FLOOR_SHOP - 0.002  # 2 mm below casing & wall sill, 2 mm above threshold bottom -> 0 B2B, 0 ZF!
    z_st0, z_st1 = z_floor_top - 0.003, z_floor_top + 0.003

    # 1. Workshop Floor Slab (extends 8 mm into rear/west inner walls -> strictly clear of 4 mm door casing back-embed
    #    & 14 mm wainscot embed, ZERO pale stucco sill edge strip, ZERO Z-fighting!) + Bay Guide Stripes + CAD Grates
    qf.add_box_bounds(
        bm, sc.WP_X0 - 0.008, sc.SHOWROOM_SPLIT_X - 0.002, sc.WP_Y0 - 0.008, sc.WP_Y1 + 0.020,
        z_slab_bot, z_floor_top, mat_idx=0,
    )
    for bx in sc.BAY_CENTERS:
        qf.add_box_bounds(bm, bx - 1.95, bx - 1.85, -8.30, 2.20, z_st0, z_st1, mat_idx=1)
        qf.add_box_bounds(bm, bx + 1.85, bx + 1.95, -8.30, 2.20, z_st0, z_st1, mat_idx=1)
        qf.add_box_bounds(bm, bx - 1.85, bx + 1.85, -8.40, -8.30, z_st0, z_st1 + 0.0005, mat_idx=1)
        qf.add_box_bounds(bm, bx - 2.02, bx + 2.02, 2.55, 2.68, z_st0, z_st1, mat_idx=2)
        z_grate = max(z_slab_bot + 0.002, z_floor_top - 0.023)
        sc.import_cad_into_bmesh(bm, "floor_trench_grate.glb", (bx, 1.35, z_grate), mat_idx=7)

    # 2. ONE Curved-Clipped VIP Showroom Terrazzo Floor Slab (embed=+8 mm cleanly clears 4 mm door casing back-embed
    #    & meets Rear_Showroom_Door & Front_Entry_Door ADA thresholds -> ZERO stucco sill strip, ZERO ZF, ZERO poke-through!)
    fp_show = sc.get_showroom_inner_footprint(tier, embed=0.008)
    fp_show.extrude_slab(
        bm, z_slab_bot, z_floor_top, inset=0.0, mat_top=3, mat_bot=3, mat_side=3
    )
    # Recessed Nero marble border frame strictly inside curved showroom corner (`X <= 9.10` or `Y <= 1.10`)
    qf.add_box_bounds(bm, 4.35, 9.15, -9.20, -9.00, z_st0, z_st1, mat_idx=4)
    qf.add_box_bounds(bm, 4.35, 8.75, 2.15, 2.35, z_st0, z_st1, mat_idx=4)
    qf.add_box_bounds(bm, 4.35, 4.55, -8.996, 2.146, z_st0, z_st1, mat_idx=4)
    qf.add_box_bounds(bm, 9.65, 9.85, -8.996, 0.95, z_st0, z_st1, mat_idx=4)

    # 3. ONE Monolithic All-Quad Structural Partition Wall (`X = [3.46, 3.74]`) docked flush against `AutoBay_Shell`
    #    (4 mm embed < 12 mm penetration limit, 0 unwelded box overlap!) with real pierced `op_int_view` cutout!
    y_p0 = sc.WP_Y0 - 0.004
    y_p1 = sc.WP_Y1 + 0.004
    fp_part = arch.Footprint2D([(sc.SH_X0, y_p0), (sc.SH_X0, y_p1)], closed=False, is_ccw=True)
    ws_part = arch.WallShellBuilder(
        fp_part,
        wall_t=0.28,
        z_bot=sc.Z_FLOOR_SHOP - 0.006,
        z_top=sc.Z_ROOF_DECK - 0.156,  # Embeds 4 mm into welded roof deck underside (`Z_ROOF_DECK - 0.160`) -> 0 gap, 0 pen!
        mat_ext=6,
        mat_int=6,
        mat_reveal=6,
        mat_top=6,
        mat_bot=6,
    )
    z_vw0, z_vw1 = sc.Z_FLOOR_SHOP + 0.96, sc.Z_SHOWROOM_CEIL - 0.08
    op_int_view = ws_part.add_opening(
        0,
        -7.56 - y_p0,
        1.56 - y_p0,
        z_vw0,
        z_vw1,
        kind="window",
        name="Interior_Viewing_Window",
    )
    ws_part.build(bm)

    # Standalone Gap-Free `Interior_Viewing_Window` (`vflib.arch.add_window_assembly` — 0.0 mm jamb gap, 0 bevel twist!)
    ob_int_win = arch.add_window_assembly(
        col_int,
        op_int_view,
        "Interior_Viewing_Window",
        mats={"frame": m["metal_black"], "glass": m["glass_clear"]},
        detail_tier=tier,
        asset_set="int_openings",
        separate_glass=True,
        frame_t=0.052,
        frame_d=0.312,
        wall_embed=0.020,
        emit_casing=True,
        casing_overlap=0.024,
        casing_proj=0.018,
        emit_sill_casing=True,
        mullion_cols=5,
        mullion_rows=1,
        mullion_w=0.072,
        mullion_d=0.156,
        glass_t=0.016,
        glass_embed=0.014,
        bevel=0.002,
    )
    sc.tag_asset(ob_int_win, part="Interior_Viewing_Window", asset_set="int_openings", detail_class="glazing")
    ob_int_win_g = bpy.data.objects.get(str(ob_int_win.get("vf_glass_object") or ""))
    if ob_int_win_g is not None:
        sc.tag_asset(ob_int_win_g, part=ob_int_win_g.name, asset_set="glazing", role="glass", detail_class="glazing")

    # 4. ONE Curved-Clipped Flush Showroom Ceiling Soffit (ZERO SE corner poke-through!)
    fp_show.extrude_slab(
        bm, sc.Z_SHOWROOM_CEIL, sc.Z_SHOWROOM_CEIL + 0.22, inset=0.0, mat_top=6, mat_bot=6, mat_side=6
    )

    # Showroom Rear & East Perimeter Baseboard via ONE continuous mitered `ws_shell.add_interior_baseboard`
    # Miter-wraps cleanly around NE corner (0 box overlap!) & tucks 8 mm behind Rear_Showroom_Door casing (0.0 mm sliver!)
    seg_rear_int = ws_shell.footprint.get_segment("rear")
    seg_east_int = ws_shell.footprint.get_segment("east")
    ws_shell.add_interior_baseboard(
        bm,
        z_bot=sc.Z_FLOOR_SHOWROOM - 0.009,
        height=0.129,
        wall_id=None,
        s0=seg_rear_int["s_start"] + (sc.SH_X0 - x0) - 0.004,
        s1=seg_east_int["s_start"] + (-5.56 - y0) + 0.004,
        thickness=0.014,
        top_bevel=0.004,
        embed_wall=0.012,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        mat_idx=4,
    )

    # 5. Exposed Industrial Steel H-Columns & Open-Web Warren Roof Trusses
    truss_ys = (-9.6, -7.1, -4.6, -2.1, 0.4, 2.6)
    for ty in truss_ys:
        qf.add_box_bounds(bm, sc.WP_X0 + 0.028, sc.WP_X1 - 0.028, ty - 0.072, ty + 0.072, sc.Z_TRUSS_BOT, sc.Z_TRUSS_BOT + 0.09, mat_idx=5)
        qf.add_box_bounds(bm, sc.WP_X0 + 0.028, sc.WP_X1 - 0.028, ty - 0.072, ty + 0.072, sc.Z_ROOF_DECK - 0.22, sc.Z_ROOF_DECK - 0.13, mat_idx=5)
        n_diag = 14
        span_x = (sc.WP_X1 - 0.02) - (sc.WP_X0 + 0.02)
        dx = span_x / n_diag
        for k in range(n_diag):
            xa = sc.WP_X0 + 0.02 + k * dx
            xb = xa + dx
            za = sc.Z_TRUSS_BOT + 0.045 if k % 2 == 0 else sc.Z_ROOF_DECK - 0.175
            zb = sc.Z_ROOF_DECK - 0.175 if k % 2 == 0 else sc.Z_TRUSS_BOT + 0.045
            qf.add_cylinder(bm, (xa, ty, za), (xb, ty, zb), 0.024, segs=min(10, tier.resolve_segs("minor")), mat_idx=5)
        for col_x in (sc.WP_X0 + 0.095, sc.WP_X1 - 0.095):
            qf.add_box_bounds(bm, col_x - 0.088, col_x + 0.088, ty - 0.088, ty + 0.088, sc.Z_FLOOR_SHOP - 0.004, sc.Z_TRUSS_BOT + 0.02, mat_idx=5, bevel=0.004)
            qf.add_box_bounds(bm, col_x - 0.14, col_x + 0.14, ty - 0.14, ty + 0.14, sc.Z_FLOOR_SHOP - 0.011, sc.Z_FLOOR_SHOP + 0.03, mat_idx=7)

    # 6. Workshop Rear & West Interior Wainscoting + Cyan Accent Cap via `ws_shell.add_interior_wainscot`
    #    Panel (`12 mm`) & cyan cap (`16 mm`) tuck cleanly `8–11 mm` BEHIND `Rear_Workshop_Door` interior casing (`18 mm` proj)
    #    -> ZERO bare stucco vertical slivers, ZERO NW corner box overlap, ZERO casing poke-through, ZERO Z-fighting!
    ws_shell.add_interior_wainscot(
        bm,
        z_bot=sc.Z_FLOOR_SHOP - 0.007,
        z_top=sc.Z_FLOOR_SHOP + 1.27,
        wall_id="west",
        s0=sc.WALL_T + 0.004,
        s1=(sc.BLDG_Y1 - y0) - sc.WALL_T - 0.018,
        thickness=0.012,
        cap_height=0.050,
        cap_thickness=0.016,
        cap_bevel=0.004,
        embed_wall=0.014,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        mat_panel=8,
        mat_cap=1,
    )
    ws_shell.add_interior_wainscot(
        bm,
        z_bot=sc.Z_FLOOR_SHOP - 0.007,
        z_top=sc.Z_FLOOR_SHOP + 1.27,
        wall_id="rear",
        s0=sc.WALL_T,
        s1=(sc.WP_X1 - x0) + 0.004,
        thickness=0.012,
        cap_height=0.050,
        cap_thickness=0.016,
        cap_bevel=0.004,
        embed_wall=0.014,
        casing_overlap=0.024,
        embed_into_casing=0.008,
        mat_panel=8,
        mat_cap=1,
    )

    ob = sc.clean_finalize_part(
        bm, "Interior_Architecture", col_int, mats=int_mats, smooth=True, sharp_angle=35.0,
        triangulate=False, asset_set="int_arch",
    )
    sc.tag_asset(ob, part="Interior_Architecture", asset_set="int_arch", detail_class="arch_shell")
    out_int = [ob, ob_int_win]
    if ob_int_win_g is not None:
        out_int.append(ob_int_win_g)
    return out_int


def build_all_lighting_and_neon(
    col_light: bpy.types.Collection,
    m: dict,
    *,
    detail_tier: str | None = None,
) -> list[bpy.types.Object]:
    """Build EVERY light fixture with separate `sc_role='neon'` bulbs/tubes, flush embedding & ZERO clipping!"""
    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hsegs = tier.resolve_segs("hero")
    tsegs = tier.resolve_segs("tube")
    msegs = tier.resolve_segs("minor")
    bsegs = tier.resolve_segs("bevel")
    arc_n = tier.resolve_segs("fillet")
    objs: list[bpy.types.Object] = []

    bm_h = bmesh.new()
    h_mats = [m["metal_black"], m["metal_brass"], m["metal_steel"]]

    bm_nc = bmesh.new()  # Miami Cyan Neon Tubes
    bm_nr = bmesh.new()  # Sunset Coral Neon Tubes
    bm_wb = bmesh.new()  # Warm Showroom / Soffit LED Bulbs
    bm_cb = bmesh.new()  # Cool Workshop High-Bay & Hex Detailing LED Bars

    y1, x1 = sc.BLDG_Y1, sc.BLDG_X1
    rcx, rcy = sc.BLDG_X1 - sc.CORNER_RAD, sc.BLDG_Y1 - sc.CORNER_RAD
    r_out = sc.CORNER_RAD
    z_deck_anchor = sc.Z_ROOF_DECK - 0.08

    # 1. Exterior Miami Art Deco Neon Tubes (All brackets embedded cleanly INTO masonry walls!)
    for nx, bm_t in ((2.08, bm_nc), (2.42, bm_nr), (4.73, bm_nr), (5.07, bm_nc)):
        qf.add_cylinder(bm_t, (nx, y1 + 0.365, sc.z_abs(4.90)), (nx, y1 + 0.365, sc.z_abs(7.62)), 0.022, segs=tsegs, mat_idx=0)
        for bz_l in (5.2, 6.2, 7.2):
            qf.add_cylinder(bm_h, (nx, y1 + 0.16, sc.z_abs(bz_l)), (nx, y1 + 0.365, sc.z_abs(bz_l)), 0.011, segs=msegs, mat_idx=0)

    z_cn = sc.Z_CANOPY_FRONT - 0.11
    qf.add_cylinder(bm_nc, (-14.08, 5.31, z_cn), (9.16, 5.31, z_cn), 0.018, segs=tsegs, mat_idx=0)
    for bx_s in range(-14, 10, 2):
        qf.add_cylinder(bm_h, (float(bx_s), 5.20, z_cn), (float(bx_s), 5.31, z_cn), 0.009, segs=msegs, mat_idx=0)

    # ONE Continuous Smooth RMF Neon Ribbon per Eyebrow (Front -> Tier-Matched Curved Corner -> East!)
    for ez_leg, proj, bm_t in ((4.85, 0.655, bm_nc), (6.44, 0.475, bm_nr)):
        ez = sc.z_abs(ez_leg)
        ribbon_pts = [(5.48, y1 + proj, ez), (7.30, y1 + proj, ez)]
        for k in range(arc_n + 1):
            a = 0.5 * math.pi * (1.0 - k / float(arc_n))
            ribbon_pts.append((rcx + (r_out + proj) * math.cos(a), rcy + (r_out + proj) * math.sin(a), ez))
        ribbon_pts.extend([(x1 + proj, -2.0, ez), (x1 + proj, -5.78, ez)])
        qf.add_spline_tube(bm_t, ribbon_pts, 0.018, segs=tsegs, mat_idx=0, substeps=1)
        for sx_b in (5.8, 7.2, 8.6):
            qf.add_cylinder(bm_h, (sx_b, y1 + proj - 0.08, ez), (sx_b, y1 + proj, ez), 0.009, segs=msegs, mat_idx=0)
        for ang_d in (18.0, 45.0, 72.0):
            aa = math.radians(ang_d)
            qf.add_cylinder(
                bm_h,
                (rcx + (r_out + proj - 0.08) * math.cos(aa), rcy + (r_out + proj - 0.08) * math.sin(aa), ez),
                (rcx + (r_out + proj) * math.cos(aa), rcy + (r_out + proj) * math.sin(aa), ez),
                0.009, segs=msegs, mat_idx=0,
            )
        for sy_b in (-5.0, -2.5, 0.0):
            qf.add_cylinder(bm_h, (x1 + proj - 0.08, sy_b, ez), (x1 + proj, sy_b, ez), 0.009, segs=msegs, mat_idx=0)

    # Marquee flanking coral neon bars
    for mz_leg in (4.86, 6.38):
        mz = sc.z_abs(mz_leg)
        qf.add_cylinder(bm_nr, (-12.50, y1 + 0.35, mz), (1.10, y1 + 0.35, mz), 0.018, segs=tsegs, mat_idx=0)
        for bx_m in (-12.0, -8.5, -5.0, -1.5, 0.8):
            qf.add_cylinder(bm_h, (bx_m, y1 - 0.06, mz), (bx_m, y1 + 0.35, mz), 0.010, segs=msegs, mat_idx=0)

    # 2. Flush Canopy Soffit Recessed LED Downlights
    y_dl = 4.45
    t_can = (y_dl - (y1 + 0.04)) / (5.25 - (y1 + 0.04))
    z_soffit = (sc.Z_CANOPY_WALL - 0.22) * (1.0 - t_can) + (sc.Z_CANOPY_FRONT - 0.22) * t_can
    for dlx in (-11.6, -9.2, -6.4, -4.0, -1.2, 1.2, 4.2, 6.2, 8.2):
        qf.add_revolved_ring(bm_h, (dlx, y_dl, z_soffit - 0.014), 0.056, 0.088, 0.022, segs=hsegs, bevel_segments=bsegs, mat_idx=0)
        qf.add_cylinder(bm_wb, (dlx, y_dl, z_soffit - 0.017), (dlx, y_dl, z_soffit + 0.004), 0.058, segs=hsegs, mat_idx=0)

    # Exterior Cylinder Up/Down Sconces (front piers + flanking BOTH real rear service doors!)
    sconce_pts = [
        (-13.25, y1 + 0.085, sc.z_abs(2.55)),
        (-7.80, y1 + 0.085, sc.z_abs(2.55)),
        (-2.60, y1 + 0.085, sc.z_abs(2.55)),
        (2.85, y1 + 0.085, sc.z_abs(2.55)),
        (sc.REAR_SHOP_DOOR_X - 0.96, sc.BLDG_Y0 - 0.085, sc.z_abs(2.35)),
        (sc.REAR_SHOWROOM_DOOR_X - 0.96, sc.BLDG_Y0 - 0.085, sc.z_abs(2.35)),
    ]
    for sx, sy, sz in sconce_pts:
        sign_y = 1.0 if sy > 0 else -1.0
        qf.add_box(bm_h, (sx, sy - sign_y * 0.055, sz), (0.10, 0.112, 0.22), mat_idx=0, bevel=0.004, bevel_segments=bsegs)
        qf.add_cylinder(bm_h, (sx, sy, sz - 0.14), (sx, sy, sz + 0.14), 0.052, segs=hsegs, mat_idx=0)
        qf.add_cylinder(bm_wb, (sx, sy, sz - 0.155), (sx, sy, sz - 0.130), 0.042, segs=hsegs, mat_idx=0)
        qf.add_cylinder(bm_wb, (sx, sy, sz + 0.130), (sx, sy, sz + 0.155), 0.042, segs=hsegs, mat_idx=0)

    # 3. Workshop High-Bay Industrial LED Fixtures (Bays 03 & 02) anchored cleanly up into roof deck!
    #    Includes extruded aluminum heat-sink fins so high-bay housings match fixture detail density!
    z_hb = sc.z_abs(4.88)
    for bx in (sc.BAY_CENTERS[0], sc.BAY_CENTERS[1]):
        for ly in (-7.1, -4.6, -2.1):
            for rx in (-0.65, 0.65):
                qf.add_cylinder(bm_h, (bx + rx, ly, z_hb + 0.03), (bx + rx, ly, z_deck_anchor), 0.009, segs=msegs, mat_idx=2)
            qf.add_box(bm_h, (bx, ly, z_hb + 0.020), (1.58, 0.34, 0.065), mat_idx=0, bevel=0.008, bevel_segments=bsegs)
            for fin_i in range(6):
                fy_off = -0.125 + fin_i * 0.050
                qf.add_box(bm_h, (bx, ly + fy_off, z_hb + 0.060), (1.48, 0.012, 0.026), mat_idx=2, bevel=0.002, bevel_segments=bsegs)
            qf.add_box(bm_cb, (bx, ly, z_hb - 0.020), (1.46, 0.26, 0.024), mat_idx=0, bevel=0.003, bevel_segments=bsegs)

    # Bay 01 Iconic Hexagonal Detailing LED Light Grid (cleanly above open sectional bay door!)
    z_hex = sc.z_abs(4.86)
    hex_r = 0.56
    dx_h = hex_r * 1.5
    dy_h = hex_r * math.sqrt(3.0)
    hex_centers = []
    for col_i in (-1, 0, 1):
        for row_i in range(-2, 3):
            cx = sc.BAY_CENTERS[2] + col_i * dx_h
            cy = -3.70 + row_i * dy_h + (0.5 * dy_h if (col_i % 2 != 0) else 0.0)
            if -7.4 < cy < -0.2:
                hex_centers.append((cx, cy))

    seen_edges = set()
    seen_verts: list[tuple[float, float]] = []
    seen_vset = set()
    for cx, cy in hex_centers:
        verts_hex = [
            (round(cx + hex_r * math.cos(k * math.pi / 3.0), 4), round(cy + hex_r * math.sin(k * math.pi / 3.0), 4))
            for k in range(6)
        ]
        for vx, vy in verts_hex:
            if (vx, vy) not in seen_vset:
                seen_vset.add((vx, vy))
                seen_verts.append((vx, vy))
                qf.add_cylinder(bm_h, (vx, vy, z_hex - 0.024), (vx, vy, z_hex + 0.030), 0.028, segs=tsegs, mat_idx=0)
        for k in range(6):
            p0, p1 = verts_hex[k], verts_hex[(k + 1) % 6]
            key = (min(p0, p1), max(p0, p1))
            if key in seen_edges:
                continue
            seen_edges.add(key)
            v0, v1 = Vector((p0[0], p0[1], 0.0)), Vector((p1[0], p1[1], 0.0))
            d_u = (v1 - v0).normalized()
            a0_h, a1_h = v0 + d_u * 0.014, v1 - d_u * 0.014
            a0_b, a1_b = v0 + d_u * 0.024, v1 - d_u * 0.024
            qf.add_cylinder(bm_h, (a0_h.x, a0_h.y, z_hex + 0.014), (a1_h.x, a1_h.y, z_hex + 0.014), 0.014, segs=msegs, mat_idx=0)
            qf.add_cylinder(bm_cb, (a0_b.x, a0_b.y, z_hex - 0.011), (a1_b.x, a1_b.y, z_hex - 0.011), 0.013, segs=msegs, mat_idx=0)

    sorted_v = sorted(seen_verts, key=lambda pt: (round(pt[1], 1), pt[0]))
    anchor_indices = [
        0, 3, len(sorted_v) // 3, len(sorted_v) // 3 + 3,
        (2 * len(sorted_v)) // 3, (2 * len(sorted_v)) // 3 + 3,
        len(sorted_v) - 4, len(sorted_v) - 1,
    ]
    for ai in sorted(set(max(0, min(len(sorted_v) - 1, idx)) for idx in anchor_indices)):
        vx, vy = sorted_v[ai]
        qf.add_cylinder(bm_h, (vx, vy, z_hex + 0.022), (vx, vy, z_deck_anchor), 0.006, segs=min(8, msegs), mat_idx=2)

    # 4. VIP Showroom Recessed Ceiling Downlights + Modern Brass Ring Chandelier
    z_sc = sc.Z_SHOWROOM_CEIL
    for sdx in (4.85, 7.25, 9.55):
        for sdy in (-8.4, -5.6, -2.8, 0.2, 2.2):
            if sdx > 8.8 and sdy > 1.0:
                continue
            qf.add_revolved_ring(bm_h, (sdx, sdy, z_sc - 0.014), 0.056, 0.086, 0.020, segs=hsegs, bevel_segments=bsegs, mat_idx=0)
            qf.add_cylinder(bm_wb, (sdx, sdy, z_sc - 0.017), (sdx, sdy, z_sc + 0.004), 0.058, segs=hsegs, mat_idx=0)

    ch_x, ch_y = 7.25, -4.20
    qf.add_revolved_ring(bm_h, (ch_x, ch_y, z_sc - 0.016), 0.0, 0.22, 0.044, segs=hsegs, bevel=0.006, bevel_segments=bsegs, mat_idx=1)
    for ring_r, ring_z_leg in ((0.92, 3.74), (0.56, 3.52)):
        ring_z = sc.z_abs(ring_z_leg)
        qf.add_torus_ring(bm_h, (ch_x, ch_y, ring_z + 0.018), ring_r, 0.018, major_segs=hsegs, minor_segs=msegs, mat_idx=1)
        qf.add_torus_ring(bm_wb, (ch_x, ch_y, ring_z - 0.011), ring_r, 0.014, major_segs=hsegs, minor_segs=msegs, mat_idx=0)
        for k in range(4):
            a = math.radians(45.0 + k * 90.0)
            p_top = (ch_x + 0.16 * math.cos(a), ch_y + 0.16 * math.sin(a), z_sc - 0.030)
            p_bot = (ch_x + ring_r * math.cos(a), ch_y + ring_r * math.sin(a), ring_z + 0.018)
            qf.add_cylinder(bm_h, p_top, p_bot, 0.005, segs=msegs, mat_idx=2)

    ob_h = sc.clean_finalize_part(
        bm_h, "AutoBay_Lighting_Housings", col_light, mats=h_mats, smooth=True, sharp_angle=35.0, asset_set="lighting"
    )
    sc.tag_asset(ob_h, part="AutoBay_Lighting_Housings", asset_set="lighting", detail_class="secondary_prop")
    objs.append(ob_h)

    for bname, bmesh_n, nmat in (
        ("AutoBay_Neon_Cyan_Bulbs", bm_nc, m["neon_cyan"]),
        ("AutoBay_Neon_Coral_Bulbs", bm_nr, m["neon_coral"]),
        ("AutoBay_WarmLED_Bulbs", bm_wb, m["neon_warm_bulb"]),
        ("AutoBay_ShopLED_Bulbs", bm_cb, m["neon_cool_led"]),
    ):
        ob_b = sc.clean_finalize_part(
            bmesh_n, bname, col_light, mats=[nmat], smooth=True, sharp_angle=35.0, asset_set="neon_bulbs"
        )
        sc.tag_asset(ob_b, part=bname, asset_set="neon_bulbs", role="neon", is_bulb=True)
        objs.append(ob_b)

    return objs
