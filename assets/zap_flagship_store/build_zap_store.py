r"""Velum Forge v3.0 Master Architectural Builder — ZAP Flagship Store (Collins Ave & 7th St, Vice City).

Preserves the exact outer-wall footprint, size, and iconic sweeping curved Art Deco corner sail of the
existing `ZAP` collection in `Project Americas10.blend` while delivering a complete real-life flagship
clothing & sneaker concept store (inspired by WE THE BEST x SNIPES, 673 Collins Ave, Miami Beach):
  - Standard detail tier (`--profile game --detail-tier standard --max-tris 300000 --forward-axis +Y`)
  - ALL 4 opt-in toggles OFF by default (`include_botanics=False`, `include_roads=False`,
    `generate_lods=False`, `generate_variants=False` — flush at `Z = 0.0000 m`!)
  - All 5 interior zones & functionalities:
      1. Main Sales Floor (sneaker wall cages + sculpted sneakers + concrete ZAP try-on benches +
         full-height Miami teal/pink sunburst mural + apparel racks/tables/gondola + mannequins +
         fluted-oak Cashwrap counter w/ dual POS & overhead promo screen + exposed steel ceiling & HVAC)
      2. Entrance Hero Centerpiece (2-tier white plinth + custom teal/hot-pink 2-seater JetCar)
      3. Community Recording Studio & Vocal Booth behind pastel teal/pink Art Deco portal
      4. Mezzanine Executive Office & VIP Lounge accessed via white powder-coated spiral staircase
      5. 3 Walk-In Fitting Rooms & Back-of-House Sneaker Stockroom w/ usable Rear Service Exit Door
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

from vflib import bake, core, export as vf_export, gameready, quadflow as qf, refs  # noqa: E402
import scene_constants as sc  # noqa: E402
import scene_mats  # noqa: E402
import build_architecture  # noqa: E402
import build_interior_fixtures  # noqa: E402

importlib.reload(sc)
importlib.reload(scene_mats)
importlib.reload(build_architecture)
importlib.reload(build_interior_fixtures)

COLL_NAME = "ZAP"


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
        f"[Config] ZAP Flagship Store: detail_tier={tier.name}, "
        f"include_roads={eff_roads}, include_botanics={eff_botanics}, Z_GROUND=0.000m"
    )

    col = core.fresh_collection(collection_name)
    m = scene_mats.build_material_library(palette_override=palette_override)
    meshes: list[bpy.types.Object] = []
    door_hinges: list[dict] = []

    col_arch = qf.sub_collection("Architecture", col)
    col_int = qf.sub_collection("Interior_Architecture", col)
    col_ret = qf.sub_collection("Interior_Retail", col)
    col_studio = qf.sub_collection("Interior_RecordingStudio", col)
    col_off = qf.sub_collection("Interior_ExecutiveOffice", col)
    col_boh = qf.sub_collection("Interior_Fitting_Stockroom", col)
    col_light = qf.sub_collection("Lighting_And_Neon", col)

    # 1. Exact-Footprint Monolithic Welded Exterior Shell, Windows, Doors, Curved Sail & Parapets
    arch_objs, ext_hinges, ws_shell = build_architecture.build_main_shell(col_arch, m, detail_tier=tier.name)
    meshes.extend(arch_objs)
    door_hinges.extend(ext_hinges)

    # 2. Interior Floors, South-Wing Partitions, Studio Art Deco Portal, Mezzanine, Spiral Stair & Exposed Ceiling/HVAC
    int_objs, int_hinges = build_architecture.build_interior_architecture(col_int, m, ws_shell, detail_tier=tier.name)
    meshes.extend(int_objs)
    door_hinges.extend(int_hinges)

    # 3. Zone 1 & 2: Entrance Hero JetCar Centerpiece, Sneaker Wall Cages, Sculpted Sneakers, Concrete Benches & Mural/Apparel/Cashwrap
    meshes.extend(build_interior_fixtures.build_jetcar_centerpiece(col_ret, m, detail_tier=tier.name))
    meshes.extend(build_interior_fixtures.build_sneaker_wall_and_benches(col_ret, m, detail_tier=tier.name))
    meshes.extend(build_interior_fixtures.build_apparel_floor_and_cashwrap(col_ret, m, detail_tier=tier.name))

    # 4. Zone 3: Community Recording Studio & Vocal Booth
    meshes.extend(build_interior_fixtures.build_recording_studio(col_studio, m, detail_tier=tier.name))

    # 5. Zone 4: Mezzanine Executive Office & VIP Waiting Lounge
    meshes.extend(build_interior_fixtures.build_executive_office(col_off, m, detail_tier=tier.name))

    # 6. Zone 5: 3 Walk-In Fitting Rooms & Back-of-House Sneaker Stockroom
    meshes.extend(build_interior_fixtures.build_fitting_rooms_and_stockroom(col_boh, m, detail_tier=tier.name))

    # 7. All Exterior & Interior Lighting Fixtures w/ Separate `sc_role='neon'` Bulbs & ON-AIR Neon
    meshes.extend(build_architecture.build_all_lighting_and_neon(col_light, m, detail_tier=tier.name))

    # 7B. Separate preserved 2K graphic/mural/livery/packaging materials into standalone single-material objects
    #     (keeps full 2048x2048 texel density & satisfies `single-material-audit`!)
    meshes = bake.split_objects_by_material(
        meshes,
        only_materials=bake.is_preserved_label_material,
    )

    # 8. Instance-Safe Global Grounding Verification (`Z_min == 0.0000 m`)
    lo_pre, _hi_pre = core.world_bbox(meshes)
    if abs(lo_pre.z) > 1e-4:
        qf.ground_objects_safe(meshes, target_z=0.0)

    # 9. Functional Game / Roblox Sockets
    core.socket("StoreEntrance", col, (-4.35, 7.65, 0.05), parent_part="ZAP_Shell")
    core.socket("JetCarDisplay", col, (-0.35, 3.85, 0.40), parent_part="ZAP_JetCar_Podium")
    core.socket("CashwrapCheckout", col, (7.75, 4.45, 0.05), parent_part="ZAP_Cashwrap_Counter")
    core.socket("RecordingStudio", col, (1.10, -5.05, 0.05), parent_part="ZAP_Partition_SouthMain")
    core.socket("ExecutiveOffice", col, (8.10, -6.10, sc.Z_MEZZ_FLOOR + 0.05), parent_part="ZAP_Mezzanine_Slab")
    core.socket("RearServiceEntry", col, (-4.65, -11.90, 0.05), parent_part="ZAP_Shell")

    bpy.context.scene["vf_door_hinges_json"] = json.dumps(door_hinges)

    # 10. Validate Unique Meshes (enforcing Roblox <20k tris/mesh check too!)
    unique_obs: list[bpy.types.Object] = []
    seen_ptr: set[int] = set()
    max_single_tris = 0
    max_single_name = ""
    for ob in meshes:
        if ob.data is not None and ob.data.as_pointer() not in seen_ptr:
            seen_ptr.add(ob.data.as_pointer())
            unique_obs.append(ob)
            tc = gameready.triangle_count(ob, False)
            if tc > max_single_tris:
                max_single_tris = tc
                max_single_name = ob.name
    gameready.validate(unique_obs, max_tris=300_000, verbose=True)

    lo, hi = core.world_bbox(meshes)
    sz = hi - lo
    total_tris = sum(gameready.triangle_count(o, False) for o in meshes)
    core.log(
        f"Built ZAP Flagship Store: {len(meshes)} meshes ({len(unique_obs)} unique), "
        f"{total_tris:,} total tris, max_single={max_single_name} ({max_single_tris:,} tris), "
        f"size={sz.x:.2f} x {sz.y:.2f} x {sz.z:.2f} m, ground_z={lo.z:.4f} m"
    )
    return col, meshes


def main() -> int:
    col, meshes = build_all(clear_scene=True)
    blend_path = os.path.join(THIS_DIR, "zap_flagship_store.blend")
    glb_path = os.path.join(THIS_DIR, "zap_flagship_store.glb")
    vf_export.export_animated_glb(glb_path, list(meshes), export_animations=True, export_skins=False)
    core.scale_scene_uniform(core.ARCH_SCALE)
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    core.log(f"Saved {blend_path} ({core.ARCH_SCALE}x arch scale) & {glb_path} (1:1m)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
