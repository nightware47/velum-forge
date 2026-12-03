r"""Velum Forge v1.3 Master Architectural Builder — Auto Bay Customs (Miami, FL).

Universal v1.3 Proof Build (`--profile game --detail-tier high --high-poly --max-tris 0 --forward-axis +Y`):
  - Honors Opt-In Toggles (`include_botanics`, `include_roads`, `detail_tier`) reading defaults from
    `asset_spec.json` or explicit `build_all(...)` kwargs / `VELUM_*` env vars!
    * When `include_roads=False`: exterior building walls rest strictly FLUSH at `Z = 0.0000 m` with ZERO
      road, curb, sidewalk, apron, streetlamp, hydrant, signs, or streetscape!
    * When `include_botanics=False`: ZERO palms, tree wells, planters, hedges, or bougainvillea!
  - Monolithic welded `Footprint2D` + `WallShellBuilder` architecture (`<= 12` islands on `AutoBay_Shell`),
    welded stepped parapet risers (ZERO 37 cm cavity), real through-wall cutouts for ALL 3 bays, front double
    showroom entry doors, panoramic curved corner glazing, rear vents, AND BOTH rear steel service doors!
  - `Footprint2D.extrude_slab` unified roof deck + curved-clipped showroom floor & ceiling soffit (ZERO SE corner poke-through!).
  - Continuous mitered `sweep_profile_along_path` base plinths, belt courses, seamless curved eyebrows & parapet copings +
    offset downspout with cast standoff brackets clearing belt courses!
  - Usable hinged doors (`vflib.doors.build_hinged_door_assembly`) w/ separate hinge-origin leaves, `3.5 mm` tight gap +
    `12 mm` T-astragal, interior/exterior hardware & Blender 5.x Slotted Actions!
  - ALL 3 Animated Bendable Sectional Bay Doors (`vflib.doors.build_sectional_bay_door`) w/ analytical rigid-chord
    elbow kinematics (`Bay 01 = 1.0`, `Bay 02 = 1.0`, `Bay 03 = 0.50`, verified flush-sealed at `0.00`!), Armatures & NLA clips!
  - Flush welded quatrefoil breeze wall (`vflib.arch.add_breeze_block_screen`), zero-clipping RMF streetlight
    (`vflib.arch.build_streetlight_fixture`), separated tier-calibrated CAD props, and high-detail workshop/showroom props!
"""
from __future__ import annotations

import importlib
import os
import sys

import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import core, doors, export as vf_export, gameready, integrity, quadflow as qf, refs  # noqa: E402
import scene_constants as sc  # noqa: E402
import scene_mats  # noqa: E402
import build_architecture  # noqa: E402
import build_shop_and_showroom  # noqa: E402
import build_street_and_nature  # noqa: E402

importlib.reload(sc)
importlib.reload(scene_mats)
importlib.reload(build_architecture)
importlib.reload(build_shop_and_showroom)
importlib.reload(build_street_and_nature)

COLL_NAME = "AutoBayCustomsMiami"


def _parse_env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        return bool(default)
    return raw.strip().lower() in ("1", "true", "yes", "on")


def clear_scene_and_setup_units() -> None:
    core.ensure_object_mode()
    for ob in list(bpy.data.objects):
        d = ob.data
        bpy.data.objects.remove(ob, do_unlink=True)
        core._free_data(d)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1.0


def build_all(
    collection_name: str = COLL_NAME,
    clear_scene: bool = True,
    palette_override: dict | None = None,
    include_botanics: bool | None = None,
    include_roads: bool | None = None,
    detail_tier: str | None = None,
) -> tuple[bpy.types.Collection, list[bpy.types.Object]]:
    if clear_scene:
        clear_scene_and_setup_units()

    spec = sc.load_spec_defaults()
    eff_roads = _parse_env_bool("VELUM_INCLUDE_ROADS", bool(spec.get("include_roads", False))) if include_roads is None else bool(include_roads)
    eff_botanics = _parse_env_bool("VELUM_INCLUDE_BOTANICS", bool(spec.get("include_botanics", False))) if include_botanics is None else bool(include_botanics)
    eff_tier_name = (
        detail_tier
        or (os.environ.get("VELUM_DETAIL_TIER") or "").strip().lower()
        or str(spec.get("detail_tier") or "high")
    )

    tier = sc.configure_site_mode(
        include_roads=eff_roads,
        include_botanics=eff_botanics,
        detail_tier=eff_tier_name,
    )
    core.log(
        f"[Config] AutoBayCustomsMiami: detail_tier={tier.name}, "
        f"include_roads={eff_roads}, include_botanics={eff_botanics}, Z_SW={sc.Z_SW:.3f}m"
    )

    col = core.fresh_collection(collection_name)
    m = scene_mats.build_material_library(palette_override=palette_override)
    meshes: list[bpy.types.Object] = []
    armatures: list[bpy.types.Object] = []
    obstacles: list[tuple[float, float, float]] = []

    col_arch = qf.sub_collection("Architecture", col)
    col_int = qf.sub_collection("Interior_Architecture", col)
    col_shop = qf.sub_collection("Workshop_Equipment", col)
    col_show = qf.sub_collection("VIP_Showroom", col)
    col_light = qf.sub_collection("Lighting_And_Neon", col)

    # 1. Opt-In Streetscape Plinth, Miami Boulevard, Cross-Street, Curbs & Sidewalks (`include_roads`)
    col_street = None
    col_patio = None
    if eff_roads:
        col_street = qf.sub_collection("Streetscape", col)
        col_patio = qf.sub_collection("VIP_Patio", col)
        meshes.extend(build_street_and_nature.build_road_and_sidewalks(col_street, m))

    # 2. Monolithic Welded Architecture, Panoramic Curved Glazing, Usable Hinged Doors, Animated Bay Doors & Rooftop
    arch_objs, bay_openings, door_hinges, ws_shell = build_architecture.build_main_shell(col_arch, m, detail_tier=tier.name)
    meshes.extend(arch_objs)

    bay_meshes, bay_arms, bay_metas = build_architecture.build_bay_rollup_doors(
        col_arch, m, bay_openings, detail_tier=tier.name
    )
    meshes.extend(bay_meshes)
    armatures.extend(bay_arms)

    meshes.extend(build_architecture.build_interior_architecture(col_int, m, ws_shell, detail_tier=tier.name))
    meshes.extend(build_architecture.build_all_lighting_and_neon(col_light, m))

    # 3. Opt-In VIP Outdoor Patio (Flush Welded Breeze-Block Screen, Linked Parisian Furniture & Vented Umbrellas)
    patio_objs: list[bpy.types.Object] = []
    shared_chair_mesh = None
    if eff_roads and col_patio is not None:
        patio_objs, shared_chair_mesh, p_obs = build_street_and_nature.build_patio_breeze_and_furniture(
            col_patio, m, detail_tier=tier.name
        )
        meshes.extend(patio_objs)
        obstacles.extend(p_obs)

    # 4. Balanced High-Detail Workshop Equipment & Linked CAD Wheels/Brakes/Hose Reels
    shop_objs, cad_display_meshes = build_shop_and_showroom.build_workshop_equipment(col_shop, m, detail_tier=tier.name)
    meshes.extend(shop_objs)

    # 5. VIP Showroom Interior (Reception Counter, Banquette, Lounge Armchairs, Bar, Barstools, Pedestals, Framed Art)
    meshes.extend(
        build_shop_and_showroom.build_showroom_interior(
            col_show, m, cad_display_meshes, shared_chair_mesh, detail_tier=tier.name
        )
    )

    # 6. Opt-In Monument Pylon Sign, CAD Bollards, CAD Hydrant, CAD Trash Bins, Zero-Clip Streetlight & Signs
    if eff_roads and col_street is not None:
        meshes.extend(
            build_street_and_nature.build_monument_and_street_hardware(
                col_street, m, obstacles, detail_tier=tier.name
            )
        )

    # 7. Opt-In High-Poly 3D Miami Botanicals (5 Coconut Palms, Planters, Tropical Hedges & Bougainvillea)
    if eff_botanics:
        col_bot = qf.sub_collection("Botanicals", col)
        meshes.extend(build_street_and_nature.build_tropical_botanicals(col_bot, m, obstacles))

    # 8. Instance-Safe Global Grounding at Z = 0.0000 m (skip shifting if already exact flush to preserve skinned armatures!)
    lo_pre, _hi_pre = core.world_bbox(meshes)
    if abs(lo_pre.z) > 1e-4:
        dz_fix = -lo_pre.z
        qf.ground_objects_safe(meshes, target_z=0.0)
        for arm in armatures:
            arm.location.z += dz_fix

    # 9. Quick Built-In Integrity Sanity Checks
    if patio_objs:
        patio_furniture = [o for o in patio_objs if "Chair" in o.name or "Table" in o.name]
        audit_patio = integrity.audit_grounding_and_clearances(patio_furniture, floor_z=sc.Z_SW, tol=0.004)
        core.log(f"[Audit] Patio furniture grounding check: {len(audit_patio)} issues")

    # 10. Functional Roblox / Game Engine Sockets
    core.socket("Bay01_Entry", col, (sc.BAY_CENTERS[2], 4.20, sc.Z_SW + 0.05), parent_part="AutoBay_Shell")
    core.socket("Bay02_Entry", col, (sc.BAY_CENTERS[1], 4.20, sc.Z_SW + 0.05), parent_part="AutoBay_Shell")
    core.socket("Bay03_Entry", col, (sc.BAY_CENTERS[0], 4.20, sc.Z_SW + 0.05), parent_part="AutoBay_Shell")
    core.socket("ShowroomEntrance", col, (5.10, 4.10, sc.Z_SW + 0.05), parent_part="AutoBay_Shell")
    core.socket("ReceptionDesk", col, (7.35, -0.35, sc.Z_FLOOR_SHOWROOM + 1.15), parent_part="Showroom_ReceptionCounter")
    if eff_roads:
        core.socket("StreetLamp_Corner", col, (15.33, -2.80, sc.Z_SW + 7.35), parent_part="Street_MiamiLamp")

    # Store door hinge & bay door metadata cleanly on scene for export/bake scripts
    bpy.context.scene["vf_door_hinges_json"] = __import__("json").dumps(door_hinges)
    bpy.context.scene["vf_bay_doors_json"] = __import__("json").dumps(bay_metas)

    # 11. Load any staged references if present
    refs.load_references(THIS_DIR, subject_objects=meshes)

    # 12. Validate Unique Meshes (High-Poly Uncapped Mode)
    unique_obs: list[bpy.types.Object] = []
    seen_ptr: set[int] = set()
    for ob in meshes:
        if ob.data is not None and ob.data.as_pointer() not in seen_ptr:
            seen_ptr.add(ob.data.as_pointer())
            unique_obs.append(ob)
    gameready.validate(unique_obs, max_tris=2_000_000, verbose=True)

    lo, hi = core.world_bbox(meshes)
    sz = hi - lo
    total_tris = sum(gameready.triangle_count(o, False) for o in meshes)
    core.log(
        f"Built Auto Bay Customs Miami: {len(meshes)} meshes + {len(armatures)} armatures "
        f"({len(unique_obs)} unique meshes), {total_tris:,} total tris, "
        f"size={sz.x:.2f} x {sz.y:.2f} x {sz.z:.2f} m, ground_z={lo.z:.4f} m"
    )
    return col, meshes


def main() -> int:
    col, meshes = build_all(clear_scene=True)
    blend_path = os.path.join(THIS_DIR, "auto_bay_customs_miami.blend")
    glb_path = os.path.join(THIS_DIR, "auto_bay_customs_miami.glb")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    export_objs = list(meshes) + [o for o in col.all_objects if o.type == "ARMATURE"]
    vf_export.export_animated_glb(glb_path, export_objs, export_animations=True, export_skins=True)
    # Restore showcase resting poses after glTF NLA sampling (Bay03=0.50 elbow bend, Bay02=1.00, Bay01=1.00)!
    for bname, open_frac in zip(sc.BAY_NAMES, sc.BAY_OPEN_FRACTIONS):
        arm = bpy.data.objects.get(f"{bname}_Armature")
        if arm is not None:
            doors.pose_sectional_bay_door(arm, open_frac)
    core.log(f"Saved {blend_path} & {glb_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
