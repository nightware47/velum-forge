r"""Velum Forge v1.3 Master Architectural Builder — Sol Market (Miami Neighborhood Supermarket & Convenience Store).

Standard-Poly Photorealistic Build (`--profile game --detail-tier standard --max-tris 300000 --forward-axis +Y`):
  - Honors ALL 4 Opt-In Toggles (ALL OFF by default: `include_roads=False`, `include_botanics=False`,
    `generate_lods=False`, `generate_variants=False`):
      * Exterior building walls, concrete plinth, ADA door thresholds & under-canopy units sit strictly FLUSH
        at `Z = 0.0000 m` with ZERO road, curb, sidewalk, apron, streetlamp, hydrant, or botanicals!
  - Monolithic welded `Footprint2D` + `WallShellBuilder.build_welded` CBS stucco shell + stepped front parapet
    w/ watertight return coping (`build_parapet_coping`), real through-wall cutouts for EVERY door, window,
    rear louver vent, and the rear loading bay!
  - Usable hinged doors (`Front_Entry_Door`, `Rear_Service_Door`, `Interior_Stockroom_Door`) + 1 Animated
    Bendable Sectional Overhead Loading Bay Door (`Loading_Bay_Door`) w/ rigid-chord kinematics, Armature & NLA!
  - Full walkthrough Miami supermarket interior: cart corral & wire carts, 3 checkout lanes w/ POS & lane lights,
    3 double-sided stocked grocery gondola aisles, 2 fresh tropical produce islands + hanging CAD dial scale,
    11-door perimeter glass refrigerated dairy & beverage coolers, L-shaped Miami deli/bakery/cafe cubano counter
    + CAD deli slicer, and partitioned rear stockroom w/ pallet racking & U-boat cart!
"""
from __future__ import annotations

import importlib
import json
import os
import sys

import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
for _p in (THIS_DIR, ENGINE_BLENDER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from vflib import bake, core, doors, export as vf_export, gameready, quadflow as qf, refs  # noqa: E402
import scene_constants as sc  # noqa: E402
import scene_mats  # noqa: E402
import build_architecture  # noqa: E402
import build_store_fixtures  # noqa: E402

importlib.reload(sc)
importlib.reload(scene_mats)
importlib.reload(build_architecture)
importlib.reload(build_store_fixtures)

COLL_NAME = "MiamiSupermarket"


def _parse_env_bool(key: str, default: bool) -> bool:
    raw = os.environ.get(key)
    if raw is None or not raw.strip():
        return bool(default)
    return raw.strip().lower() in ("1", "true", "yes", "on")


def clear_scene_and_setup_units() -> None:
    core.reset_scene_with_project_layout()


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
        or str(spec.get("detail_tier") or "standard")
    )

    tier = sc.configure_site_mode(
        include_roads=eff_roads,
        include_botanics=eff_botanics,
        detail_tier=eff_tier_name,
    )
    core.log(
        f"[Config] MiamiSupermarket: detail_tier={tier.name}, "
        f"include_roads={eff_roads}, include_botanics={eff_botanics}, Z_GROUND=0.000m"
    )

    col = core.fresh_collection(collection_name)
    m = scene_mats.build_material_library(palette_override=palette_override)
    meshes: list[bpy.types.Object] = []
    armatures: list[bpy.types.Object] = []
    door_hinges: list[dict] = []

    col_arch = qf.sub_collection("Architecture", col)
    col_int = qf.sub_collection("Interior_Architecture", col)
    col_ret = qf.sub_collection("Interior_Retail", col)
    col_stock = qf.sub_collection("Interior_Stockroom", col)
    col_ext_eq = qf.sub_collection("Exterior_Equipment", col)
    col_light = qf.sub_collection("Lighting_And_Neon", col)

    # 1. Monolithic Welded Architecture, Glazing, Exterior Usable Doors, Canopy/Signage & Rooftop
    arch_objs, op_loading_bay, ext_hinges, ws_shell = build_architecture.build_main_shell(
        col_arch, m, detail_tier=tier.name
    )
    meshes.extend(arch_objs)
    door_hinges.extend(ext_hinges)

    # 2. Animated Bendable Sectional Rear Loading Bay Door (`Loading_Bay_Door`)
    bay_meshes, bay_arms, bay_metas = build_architecture.build_loading_bay_door(
        col_arch, m, op_loading_bay, detail_tier=tier.name
    )
    meshes.extend(bay_meshes)
    armatures.extend(bay_arms)

    # 3. Interior Architecture (VCT & Stockroom Floors, Partition Wall + Usable Double Stockroom Door, Ceilings, Baseboards, Aisle Signs)
    int_objs, int_hinges = build_architecture.build_interior_architecture(
        col_int, m, ws_shell, detail_tier=tier.name
    )
    meshes.extend(int_objs)
    door_hinges.extend(int_hinges)

    # 4. Exterior Under-Canopy Equipment (Ice Box, Cold-Drink Vending) & Rear Loading Dock CAD Hardware
    meshes.extend(build_store_fixtures.build_exterior_commercial_equipment(col_ext_eq, m, detail_tier=tier.name))

    # 5. Full Walkthrough Supermarket Retail Floor & Rear Stockroom Fixtures
    meshes.extend(build_store_fixtures.build_cart_corral_and_carts(col_ret, m, detail_tier=tier.name))
    meshes.extend(build_store_fixtures.build_checkout_lanes(col_ret, col_light, m, detail_tier=tier.name))
    meshes.extend(build_store_fixtures.build_grocery_gondolas(col_ret, m, detail_tier=tier.name))
    meshes.extend(build_store_fixtures.build_perimeter_coolers(col_ret, m, detail_tier=tier.name))
    meshes.extend(build_store_fixtures.build_produce_and_deli(col_ret, m, detail_tier=tier.name))
    meshes.extend(build_store_fixtures.build_stockroom_equipment(col_stock, m, detail_tier=tier.name))

    # 6. All Exterior & Interior Lighting Fixtures w/ Separate `sc_role='neon'` Bulbs & Tubes
    meshes.extend(build_architecture.build_all_lighting_and_neon(col_light, m, detail_tier=tier.name))

    # 6B. Separate preserved 2K label/packaging/carton/dial materials into standalone single-material objects
    #     (keeps full 2048x2048 texel density & prevents Roblox multi-material Slot-1 overwrites!)
    meshes = bake.split_objects_by_material(
        meshes,
        only_materials=bake.is_preserved_label_material,
    )

    # 7. Instance-Safe Global Grounding Verification (`Z_min == 0.0000 m`)
    lo_pre, _hi_pre = core.world_bbox(meshes)
    if abs(lo_pre.z) > 1e-4:
        dz_fix = -lo_pre.z
        qf.ground_objects_safe(meshes, target_z=0.0)
        for arm in armatures:
            arm.location.z += dz_fix

    # 8. Functional Game / Roblox Sockets
    core.socket("StoreEntrance", col, (0.0, sc.BLDG_Y1 + 0.90, 0.05), parent_part="Supermarket_Shell")
    core.socket("LoadingBay_Rear", col, (sc.BAY_CENTER_X, sc.BLDG_Y0 - 0.80, 0.05), parent_part="Supermarket_Shell")
    core.socket("RearServiceEntry", col, (sc.REAR_DOOR_X, sc.BLDG_Y0 - 0.60, 0.05), parent_part="Supermarket_Shell")
    core.socket("DeliCounter", col, (5.80, -1.02, sc.Z_FLOOR_INT + 1.00), parent_part="Retail_Deli_DisplayCase")

    # Store door hinge & sectional bay door metadata cleanly on scene for export/bake scripts
    bpy.context.scene["vf_door_hinges_json"] = json.dumps(door_hinges)
    bpy.context.scene["vf_bay_doors_json"] = json.dumps(bay_metas)

    # 9. Load any staged references if present
    refs.load_references(THIS_DIR, subject_objects=meshes)

    # 10. Validate Unique Meshes
    unique_obs: list[bpy.types.Object] = []
    seen_ptr: set[int] = set()
    for ob in meshes:
        if ob.data is not None and ob.data.as_pointer() not in seen_ptr:
            seen_ptr.add(ob.data.as_pointer())
            unique_obs.append(ob)
    gameready.validate(unique_obs, max_tris=300_000, verbose=True)

    lo, hi = core.world_bbox(meshes)
    sz = hi - lo
    total_tris = sum(gameready.triangle_count(o, False) for o in meshes)
    core.log(
        f"Built Sol Market Miami Supermarket: {len(meshes)} meshes + {len(armatures)} armatures "
        f"({len(unique_obs)} unique meshes), {total_tris:,} total tris, "
        f"size={sz.x:.2f} x {sz.y:.2f} x {sz.z:.2f} m, ground_z={lo.z:.4f} m"
    )
    return col, meshes


def main() -> int:
    col, meshes = build_all(clear_scene=True)
    blend_path = os.path.join(THIS_DIR, "miami_supermarket.blend")
    glb_path = os.path.join(THIS_DIR, "miami_supermarket.glb")
    export_objs = list(meshes) + [o for o in col.all_objects if o.type == "ARMATURE"]
    vf_export.export_animated_glb(glb_path, export_objs, export_animations=True, export_skins=True)
    # Restore showcase resting pose on animated loading bay door after glTF NLA sampling
    arm = bpy.data.objects.get(f"{sc.BAY_NAME}_Armature")
    if arm is not None:
        doors.pose_sectional_bay_door(arm, sc.BAY_OPEN_FRAC)
    core.scale_scene_uniform(core.ARCH_SCALE)
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    core.log(f"Saved {blend_path} ({core.ARCH_SCALE}x arch scale) & {glb_path} (1:1m)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
