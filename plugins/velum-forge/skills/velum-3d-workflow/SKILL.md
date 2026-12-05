---
name: velum-3d-workflow
description: Master 6-stage Velum Forge runbook for building production-grade, zero-clipping, Cycles-baked 2K PBR 3D assets (vehicles, boats, architecture/environments, props, wildlife/fish) with Mandatory Pre-Build Grill-Me Interviews, 4 OFF-by-default opt-in toggles, configurable Detail Tiers, welded hard-surface walls & usable/animated doors, matched perspective cameras, optional Honest Rating Reviews, and hard detail-consistency QA. Activate first on any end-to-end 3D asset build or overhaul request.
---

# Velum Forge — Master 6-Stage 3D Asset Workflow (v1.3)

Use this skill whenever asked to create, overhaul, or productionize a 3D model. Every Velum Forge asset passes **6 deterministic engineering gates** plus an **optional Iterative Visual Critic & Strict Always-10/10 Rating Loop**.

## Pipeline Architecture

```text
Stage 0: Mandatory Pre-Build Grill-Me Interview, 4 Opt-In Toggles (ALL OFF), Detail Tier & Refs
   │
Stage 1: Tier-Calibrated Precision CAD Hardware (build123d -> STEP + 1:1m GLB) [velum-cad-brep]
   │
Stage 2: Welded Walls (vflib.arch), Usable/Bay Doors (vflib.doors), Quad-Flow / Organic BMesh (+Y fwd, Z=0)
   │
Stage 3: BVH Shell-Integrity, Wall/Door/Lamp Continuity, Clearances & Signed-Volume Normals
   │
Stage 4: All-4-Sides + Back-Side (`-Y`) Audit (`contact_sheet_arch_audit.png`), 10-View Visual & Hard QA (`0E/0W`)
   │
Stage 4B (OPTIONAL): Iterative Visual Critic & Strict Always-10/10 Loop (`vforge review` / `--rate-to-10`)
   │      Snapshot -> Honest X.X/10 Rating + Categorized Defects -> Fix -> Re-QA until 10.0/10
   │
Stage 5: Dedicated 2K (`2048x2048`) Per-Set Cycles GPU PBR Bake (1 finish default; opt-in --variants)
   │
Stage 6: Clean LOD0 Export + Animations/Manifest (0 `_src`; opt-in --lods for LOD1..LOD3) + Visual Review
```

## Stage-by-Stage Execution Checklist

### Stage 0 — Mandatory Pre-Build Grill-Me Interview, Opt-In Toggles, Detail Tier & References
1. **Mandatory Pre-Build Grill-Me Interview (ALWAYS BEFORE GEOMETRY CODE):**
   - Whenever a user prompts to build a building or complex asset, concisely interview/grill the user about anything unclear BEFORE writing geometry code: architectural style/materials, interior rooms/layout, which openings need usable hinged doors or animated sectional bay doors, target **Detail Tier** (`low` / `standard` / `high` / `ultra`, optional `detail_overrides`, whether `--high-poly` uncapped is desired), and opt-in site/pipeline features.
   - **Reference-Photo Ask-User Policy:** Whenever reference photos are provided and the user did NOT explicitly mention them in their prompt, you **MUST** ask whether to add **Botanics**, **Roads**, and **Variants** (keep **LODs** strictly OFF unless explicitly asked or toggled ON).
2. **Four Opt-In Toggles (ALL Default = `False` / OFF Unless Toggled ON or Explicitly Mentioned):**
   | Toggle (`asset_spec.json`) | CLI Flag | Default | When OFF | When ON |
   | :--- | :--- | :---: | :--- | :--- |
   | `include_botanics` | `--botanics` | `False` | Zero trees, palms, planters, hedges, vines, or flowers. | Full 3D curved botanicals + `deconflict_botanical_islands`. |
   | `include_roads` | `--roads` | `False` | Building walls sit **flush at `Z = 0.0000 m`** with **ZERO road, curb, sidewalk, apron, streetlamp, or hydrant**. | Multi-datum streetscape (`Z_ROAD`, `Z_SW`, `Z_FLOOR_INT`), curbs, apron & zero-clipping `build_streetlight_fixture`. |
   | `generate_lods` | `--lods` | `False` | *(Compute-heavy — skipped!)* Skips `LOD1`–`LOD3`, `lods/*.glb` & `lod_comparison_sheet.png`; exports `LOD0` only. | Builds instance-aware `LOD0`–`LOD3` + `lod_comparison_sheet.png`. |
   | `generate_variants` | `--variants` | `False` | *(Token/compute-heavy — skipped!)* Bakes **1 primary finish only** (`variants_count: 1`), skips alternate palettes & `variants_lineup.png`. | Bakes 4 palettes (`variants_count: 4`) reusing one packed `UVMap` + `variants_lineup.png`. |
3. **Configurable Asset Detail Tier (`--detail-tier low|standard|high|ultra`, Default = `standard`):**
   - Calibrates **BOTH** `vflib` (`vflib.detail.resolve_detail_tier` / `load_asset_detail_tier`) **AND** `build123d` (`cad_bridge.py`) plus optional per-category `detail_overrides` (`hero_prop`, `furniture`, `cad_hardware`, `secondary_prop`, etc.):
     - `low` (`8` hero / `6` tube / `8` fillet segs, `1` bevel segment, CAD cap `2.5k`, `hero_rho` `200–2k`)
     - `standard` *(default)* (`16` hero / `8` tube / `12` fillet segs, `2` bevel segments, CAD cap `6k`, `hero_rho` `350–3.5k`)
     - `high` (`24` hero / `12` tube / `18` fillet segs, `3` bevel segments, CAD cap `12k`, `hero_rho` `700–6.5k`)
     - `ultra` (`32` hero / `16` tube / `24` fillet segs, `4` bevel segments, CAD cap `20k`, `hero_rho` `1.2k–12k`)
   - Coexists with **Opt-In High-Poly Uncapped Mode (`--high-poly --max-tris 0`, OFF by default)**: turning `--high-poly` ON sets `max_tris=0` and auto-bumps `standard` -> `high` while still allowing any explicit `--detail-tier`.
4. **Select Archetype & QA Profile Before Modeling:**

| Archetype | Companion Skills & Refs | Default QA Profile |
| :--- | :--- | :--- |
| **`building` / `arch`** (landmarks, restaurants, garages/shops, interiors) | `velum-architecture-environments` + `velum-cad-brep` (tier-calibrated utility hardware only) + `velum-pbr-bake-lods` — Refs: `examples/news_cafe_south_beach/`, `examples/auto_bay_customs_miami/` | **`--profile game`** (`--detail-tier standard`, `--max-tris 300000`, dedicated 2K PBR per `vf_asset_set`) |
| **`boat` / `vehicle` / `prop`** | `velum-cad-brep` + `velum-pbr-bake-lods` — Refs: `examples/sunrunner_24/`, `examples/cruiser_boat_7c/` | `--profile roblox` (or `--profile game` for high-poly) |
| **`fish` / `creature` / `organic`** | `velum-organic-species` + `velum-pbr-bake-lods` — Ref: `examples/mahi_mahi/` | `--profile roblox` (or `--profile game` for high-poly) |
| **`cad`** (precision mechanical assembly) | `velum-cad-brep` + `velum-pbr-bake-lods` | `--profile roblox` / `--profile print` |

5. **Reference Mode & Opt-In Web Research (`--web-research` / `--ref-url`, OFF by default):**
   - **Perspective photos (`projection: "perspective"`):** Mount matched Blender perspective cameras (`refs.load_references` / `refs.add_perspective_ref_camera`) — never force ortho planes or `--ortho-grid` onto perspective photos!
   - **Orthographic blueprints (`projection: "ortho_blueprint"`):** Mount `1:1 m` orthographic planes and use `--ortho-grid` strictly on ortho elevations.
   - **Opt-In Web Research:** When `--ref-url` or `--web-research` is enabled, verify real dimensions, awnings, signage, rooftop details, and interiors online and stage discovered angles via `vforge add-ref`.
6. **Starting from CLI:**
   ```powershell
   vforge generate red_snapper --kind fish --length 0.85 --detail-tier standard --ref path\to\snapper_photo.jpg
   vforge generate auto_bay_miami --kind building --length 24.5 --detail-tier standard --ref gsv1.jpg --ref gsv2.jpg --iterate
   vforge generate ocean_dr_800 --kind building --length 18.0 --detail-tier high --high-poly --botanics --roads --iterate --engine handoff
   ```

### Stage 1 — Tier-Calibrated Precision Mechanical CAD Sub-Assemblies (`velum-cad-brep`)
- Build machined/cast industrial hardware (steering wheels, cleats, propellers, hydrants, parking meters, trash bins, door pulls, brackets, rotors/wheels) in `build123d` (`engine/cad/cad_bridge.py`) passing **`detail_tier=<tier>`** into `export_cad_part()` / `export_cad_assembly()` / `step_to_glb()`, verifying `MIN_STACKED_PART_CLEARANCE_M = 0.002` (`>= 2 mm`) via `check_assembly_clearances` / `check_mesh_hygiene`, and importing `1:1 m` `.glb` parts via `cad_bridge.import_cad_glb` / `apply_cad_shading_hygiene` (coplanar planar normals + `30°` sharp creases + weighted normals eliminating flat-hub/drilled-rotor star shading).
- Never let small CAD utility props hit 14k–30k tris next to sparse BMesh equipment — tier deflection & per-prop tri caps keep cross-asset density cohesive (`qa_check.py` hard-errors on mismatches!).
- Never use B-Rep Delaunay tessellation on furniture or tableware where `FIXED` quad-flow (`Alt+J` / SubD / `UNSUBDIV`) is needed.

### Stage 2 — Welded Architecture, Usable Doors, Quad-Flow & Organic Forms (`vflib`)
- Add `<velum-forge>/engine/blender` to `sys.path` and import `from vflib import core, detail, arch, doors, geo, quadflow, mats, gameready, integrity, bake, lod, export, render, refs`.
- **Coordinate, Unit & `4x` Architecture `.blend` Standard:** Initialize via `core.reset_scene_with_project_layout()` so every `.blend` carries the 11 Project Americas workspaces + `Metric / 0.1 / Centimeters / Separate Units=False`. Build, QA, bake, and export standard `1:1 m` `.glb` in real meters (`1 unit = 1.0 m`, `+X` = Right, `+Y` = Forward, `+Z` = Up, `scale = (1, 1, 1)`); for `building`/`arch`, apply `core.scale_scene_uniform(core.ARCH_SCALE)` (`4.0x` applied to meshes/armatures/keyframes/metadata, `4.0` studs/m matching `Upload to Roblox Export Scale = 0.1`) before saving `.blend`.
- **Datum Grounding & Instancing:** When `include_roads=False`, rest building walls flush at `Z = 0.0000 m` with ZERO apron/road/curb/streetlamp/hydrant; when `include_roads=True`, anchor to `Z_ROAD`, `Z_SW`, `Z_FLOOR_INT`, `Z_CEILING_INT`. Keep repeating props as linked `Mesh` instances (`vf_asset_set`, `vf_instanced = True`, `vf_detail_class`), split `> 20k`-tri merged objects into separate instances BEFORE lowering detail, NEVER merge movable furniture or swinging door leaves into walls, keep EVERY light bulb as a separate `sc_role="neon"` / `vf_is_bulb=True` object, and shift elevations safely via `vflib.geo.ground_objects_safe`.
- **Hard-Surface Welded Architecture, Monolithic Pure-Quad Frames/Vents, `s=0` Miters, Plinth Tuck & Watertight Pavement (`vflib.arch`):** Use `Footprint2D` + `WallShellBuilder` (perpendicular opening/step projection via `_sample_pair_at_s`, monolithic welded $G^1$ tangent-filleted walls, stepped parapets with welded risers, mandatory `OpeningRecord` real through-wall cutouts, `apply_clean_boolean(solver="MANIFOLD")`), **welded cross-walls & bulkheads** via `WallShellBuilder.add_cross_wall(...)` + `WallShellBuilder.build_welded(...)` / `vflib.arch.weld_wall_solids(...)` (Blender 5.3 `MANIFOLD` Boolean `UNION` + ngon-only triangulation keeping clean quads in `.blend`, plus auto step-straddle guard aligning stepped parapet bulkheads flush with the step plane), **shared-vertex monolithic pure-quad windows & curtain walls** (`_emit_cell_grid_bmesh`, `vf_monolithic_frame=True`) via `vflib.arch.add_window_assembly` & `vflib.arch.add_curtain_wall` bound strictly to `OpeningRecord` (`1` single pure-quad watertight non-glass frame island — zero stacked bar/box islands or corner overhangs, `>= 20 mm` jamb/sill/head masonry embed + `22 mm` exterior/interior aluminum casing overlap, `>= 12 mm` glass containment, clean quad mullions with `WEIGHTED_NORMAL`), **interior wainscot/baseboard casing tuck** via `WallShellBuilder.add_interior_wainscot(...)` / `add_interior_baseboard(...)` (`embed_into_casing=0.008` -> `0.0 mm` bare wall sliver gaps beside door/window casings), `Footprint2D.extrude_slab`, **closed-loop `s=0` mitered sweeps & casing-tucked plinths** (`add_horizontal_trim`, `_sweep_interior_profile`, `sweep_profile_along_path(..., openings=..., exclusion_zones=...)`, and `add_plinth(ground_z=..., margin=None)` merging wrap-around intervals across `s=0` with `0` missing outer-corner miter wedges and auto-tucking plinths `8 mm` behind exterior door casings via `casing_overlap - embed_into_casing` for `0.0 mm` raw exterior wall slivers, `vf_arch_role="plinth"`), **monolithic opaque plenum louver vents** (`add_wall_louver_vent`, `vf_arch_role="wall_vent"`, `vf_vent_backed=True`, `vf_monolithic_frame=True` — `1` pure-quad island with mitered ext/int casing flange, recessed dark acoustic/weather plenum backing plate, and pitched blades welded into jambs blocking 100% of straight & angled front-to-back rays), watertight vertical-return `build_parapet_coping` (`vf_arch_role="parapet_coping"`), `add_facade_pilasters` (`plinth_proj >= pilaster_proj + 12 mm` or auto wrapped pedestal), zero-z-fighting `add_rooftop_hvac_unit` (`vf_arch_role="rooftop_hvac"`), `add_breeze_block_screen`, **watertight site pavement** (`add_site_pavement_slab` & `build_watertight_pavement_regions`, `vf_arch_role="site_ground"`, when `--roads` is ON — fusing sidewalk/apron/road zones into shared-vertex pure-quad manifolds auto-snapping `<= 40 mm` seam cracks with `0` trenches or enclosed pits), upgraded RMF `quadflow.add_spline_tube` (with continuous cylindrical UVs), `build_streetlight_fixture` (when `--roads` is ON), and `finalize_hard_surface` (quad-preserving `triangulate=False, triangulate_ngons_only=True`). Both `vforge new building/arch` and `vforge generate --kind building/arch` scaffold this welded stack natively.
- **Usable Doors & Bendable Sectional Bay Doors (`vflib.doors`):** Bind every hinged door to an `OpeningRecord` via `build_hinged_door_assembly` (**monolithic single-island pure-quad `_Frame`** via `_emit_cell_grid_bmesh` with `vf_monolithic_frame=True` + separate pivot-at-hinge leaf objects, `24 mm` exterior/interior casing overlap published to `OpeningRecord.meta["casing_overlap"]`, full-wall-depth ADA threshold `0.5 * wall_t + 0.004`, `3 mm` reveal, `3–4 mm` double-door gap + `12 mm` T-astragal, Slotted Action + Roblox `HingeConstraint`). Build every sectional garage/bay door via `build_sectional_bay_door` + `activate_bay_door_action` (rigid-chord track kinematics + Armature + separate skinned `_Frame` & `_Glass` meshes with identity `matrix_parent_inverse`, locked child transforms, `vf_panel_idx`, coaxial rollers, Blender 5.3 NLA `Open`/`Close` actions + Roblox `bay_doors` manifest metadata).
- **Canonical Furniture & Botanicals:** Use `add_parisian_bistro_chair`, `add_parisian_bistro_table`, `add_swivel_barstool`, `add_lounge_armchair`, `add_channel_tufted_banquette`, `add_lofted_tube`, stepped `add_mitered_frame`, `add_uv_mapped_sign_plate`, and (only when `--botanics` is ON) `add_curved_leaf` / `add_bougainvillea_cluster`. Finalize quad-flow props with `quad_method="FIXED"`.

### Stage 3 — BVH Shell-Integrity, Monolithic Frame/Vent, Wall/Window/Door/Trim/Site/CAD Continuity, Clearances & Signed-Volume Gate
- Run `audit_frame_integrity` (`frame-audit`: rejects stacked multi-island window/curtain-wall/door/vent frames `> 1` non-glass island, see-through louver vents lacking plenum backing, and `> 2.5 mm` blade-to-jamb gaps), `audit_wall_continuity` (floating plinth `<= 3 mm`, cantilevered pilaster `<= 10 mm`, overhanging coping `<= 40 mm`, Section 5 unwelded wall/bulkhead/partition BVH overlaps `> 12–15 mm` & stepped parapet bulkhead straddling `> 12 mm` low-side stub, plus `_audit_cladding_casing_gaps` exterior plinth & interior wainscot `2.5–45 mm` door-casing slivers and `_audit_plinth_corner_miters` missing `s=0` outer-corner miter wedges), `audit_window_openings` (`> 2.0 mm` window/curtain-wall jamb-to-masonry gaps, unbacked glass edges, and interior wainscot/baseboard `2.5–45 mm` cladding slivers beside door/window casings), `audit_site_ground_continuity` (`site-ground-audit`: rejects `1.5–35 mm` pavement seam cracks/trenches & 4-side-enclosed void/sunken pavement pits when site pavement exists), 3D `audit_door_openings` (center offset `<= 6 mm`, cutout gap `<= 2 mm`, leaf-to-jamb `<= 10 mm`, interior/exterior cladding slivers), 5-frame depsgraph `audit_sectional_doors` (`Glass` drift `<= 6 mm`, panel separation `<= 12 mm`), `audit_trim_and_opening_clearances`, `audit_cad_sharp_creases`, `audit_pipe_and_lamp_joints`, `audit_lighting_fixtures`, `audit_grounding_and_clearances`, and (when `--botanics` is ON) `deconflict_botanical_islands`.
- Clamp interior geometry inside curved outer shells, verify `0` shell breaches, `0` solid-wall fake doors, `0` ceiling/lens clips, enforce outward normals via `ensure_positive_signed_volume(bm)` / `ensure_all_islands_outward(bm)`, keep wall/leaf thickness `>= 1.6 mm` (`t_half >= 0.80 mm`), and verify `verify_quad_flow(ob)` (`>= 80%` `Alt+J`) on hero furniture.

### Stage 4 — All-4-Sides + Back-Side (`-Y`) Audit Sheet, 10-View Visual & Hard QA Gate (`0` Errors, `0` Warnings)
- Run:
  ```powershell
  vforge qa path\to\build_asset.py --profile roblox --detail-tier standard --forward-axis +Y
  vforge qa path\to\build_building.py --profile game --detail-tier standard --forward-axis +Y --max-tris 300000 --snapshot-iteration
  vforge qa path\to\build_building.py --profile game --detail-tier high --high-poly --max-tris 0 --forward-axis +Y --snapshot-iteration
  ```
- `qa_check.py` enforces **HARD ERRORS** on `audit_detail_consistency` (`rho_norm = tris / area**0.75`, razor-edge ratio `R_razor`, curved-loop `N_eff`, PCA/OBB boxiness, cross-asset `P90/P10` spread, intra-mesh CAD/crude spread), cylindrical & planar coplanar Z-fighting (`_run_fast_zfighting_check`), **`audit_frame_integrity` (`frame-audit`)**, **`audit_site_ground_continuity` (`site-ground-audit`)**, `audit_cad_sharp_creases`, `audit_trim_and_opening_clearances`, 5-frame depsgraph `audit_sectional_doors`, 3D `audit_door_openings`, `audit_window_openings` (`window-audit`), `audit_pipe_and_lamp_joints`, and `audit_wall_continuity` (including Section 5 unwelded wall/bulkhead overlaps, stepped parapet bulkhead straddling, exterior plinth door-casing slivers & `s=0` outer-corner miter wedges). Note `qa_check.py` permits exact `0.000 m` flush floor-resting contact on distinct `vf_movable`/`vf_instanced` objects (no sinking hacks needed!).
- **MANDATORY ALL-4-SIDES & BACK-SIDE (`-Y`) INSPECTION (`contact_sheet_arch_audit.png`):** **NEVER verify only front/3/4 hero views!** `qa_pipeline.py` + `compose_sheet.py` automatically generate **`contact_sheet_arch_audit.png`** (`3360px+` wide, recorded as `arch_audit_sheet` in `qa_report.json`) with ALL 4 full-frame exterior elevations (`FRONT +Y`, **`BACK -Y [MANDATORY]`**, `LEFT -X`, `RIGHT +X`), Exterior+Interior close-ups of EVERY hinged door (explicitly including `[REAR]` doors), the 3-frame sectional bay door interior strip (`t=0.0, 0.5, 1.0`), and Section 4 macro tiles including **`MACRO: WINDOW-WALL JAMB SEAMS`**, **`MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION`**, Rear Vents/Belt Course, Rooftop HVAC, Stepped Parapet Coping, Plinth/Pilaster Base, and CAD hardware.
- **Always inspect visually** (`read_file`): **`contact_sheet_arch_audit.png`**, `renders/qa_contact_material.png`, `renders/qa_contact_diagnostic.png`, `renders/ref_comparison.png`, and `renders/refcam_*.png` before approving any building or advancing to Stage 5.
- **Custom Close-Up / Inspection Scripts (`vforge run`):** If rendering extra close-ups from an existing `.blend`, **NEVER invoke raw `blender.exe -b` directly** — always run `vforge run <script.py> --blend <scene.blend> [-- <out_dir>]` so `safe_bake_runner.py` enforces GPU-only Cycles, GPU denoising, `-t 8`, and thermal cooldowns.

### Stage 4B (OPTIONAL) — Iterative Visual Critic & Strict Always-10/10 Loop (`vforge review`)
Check `asset_spec.json["review_loop"]["enabled"]` (or whether iterative review was requested).
- **If `enabled == false`:** skip straight to Stage 5 once Stage 4 passes (`0` errors, `0` warnings).
- **If `enabled == true` (always Strict `10.0 / 10`):**
  1. Visually inspect ALL rendered & macro views — explicitly including **`contact_sheet_arch_audit.png`** (`BACK -Y [MANDATORY]`, `[REAR]` doors, 3-frame bay door animation strip, Rear Vents/HVAC/Parapet/Plinth macros) — against ALL reference photos + `qa_report.json`.
  2. Rate honestly from `0` to `10` (no grade inflation, never rush or fake scores, never add botanics/roads/LODs/variants when their opt-in toggle is OFF!). **NEVER approve or proceed to Stage 5 below `10.0 / 10`** (even `9.5` or `9.6` must keep iterating!).
  3. Record each iteration via `vforge review log` (automatic QA/defect caps, archives snapshots, updates `reviews/REVIEW_LOG.md` & `reviews/iteration_progression.png`):
     ```powershell
     vforge review log path\to\asset_dir --score 7.8 --summary "Progress check" --strength "Welded walls & working bay rig" --defect "Detail|major|Workshop lift too blocky|Upgrade to standard tier bevels and rams"
     ```
  4. Keep iterating until **`honest_rating == 10.0 / 10`**, `0` unresolved defects, AND `QA PASS (0E/0W)`.

### Stage 5 — Dedicated `2048x2048` Per-Set Cycles GPU PBR Bake (`velum-pbr-bake-lods`)
- Partition large scenes by `ob["vf_asset_set"]` (`vflib.bake.group_objects_by_asset_set(..., exclude_neon=True)`) and bake **each set onto its own `2048x2048` (2K)** 6-map atlas (`Color` `sRGB` via `lin_arr_to_srgb` + OpenGL `Normal`, `Roughness`, `Metalness`, `AO`, `ORM` `Non-Color`) via GPU-only Cycles (`vforge bake` / `enable_cycles_gpu`), with `isolate_for_ao=True`, `GraphicUV` preservation, clamp-before-nudge UVs, `preserve_uvs=True` on RMF cylindrical tubes, and **preserving `ARMATURE` modifiers & vertex groups on skinned bay doors (`_Frame` & `_Glass`)**.
- **Default (`generate_variants=False`):** Bake **1 primary finish only** (`variants_count: 1`). Only bake alternate finishes reusing `shared_non_color` + render `variants_lineup.png` when `--variants` / `generate_variants` is ON.

### Stage 6 — Clean `LOD0` Export, Animations/Manifest & Opt-In `LOD1`–`LOD3`
- Export via `vflib.export.export_roblox(..., prebaked_texture_sets=..., max_tris=..., export_animations=True)` writing per-set `TEXTURE_SETS`, `hinges`, and `bay_doors` metadata into `.studio_setup.luau` and restoring all `_src` Outliner renames (`0` `_src` suffixes).
- **Default (`generate_lods=False`):** Skip `LOD1`–`LOD3` decimation, `lods/*.glb`, and `lod_comparison_sheet.png`! Only run instance-aware `vflib.lod.build_lod_chain` (`100% / ~50% / ~25% / ~10%`, `delimit={'UV', 'SEAM', 'SHARP'}`, planar `DISSOLVE`) and verify `lod_comparison_sheet.png` when `--lods` / `generate_lods` is ON.
- Visually inspect `baked_closeup.png` (plus `variants_lineup.png` if `--variants`, `lod_comparison_sheet.png` if `--lods`, and `reviews/iteration_progression.png` if `--iterate`), then sync to `core.DESIGN_OUTPUT_DIR`.

### Universal Wave 5 Standard — Sculpted Textured 3D Props (`vflib.props`), Wall-Aligned Tiles (`vflib.mats`) & Strict Prop/Texture 10/10 Gate
- **ZERO Basic-Shape Untextured Props/Products:** Never populate retail shelves, coolers, counters, displays, bars, or kitchens with plain untextured boxes, constant-radius flat cylinders, or smooth spheres. Use **`vflib.props`** sculpted silhouettes (`add_sculpted_box_package`, `add_sculpted_beverage_bottle`, `add_sculpted_tin_can`, `add_sculpted_handled_jug`, `add_sculpted_gable_carton`, `add_sculpted_standup_pouch`, `add_sculpted_multipack_carrier`, `add_sculpted_fruit`, `add_sculpted_bakery_item`) + crisp `2048x2048` printed packaging label atlases (`generate_product_label_atlas`, `make_product_label_material`).
- **Wall-Aligned Tile Shaders, Dedicated Texel Density & Window Clearances:** Use **`vflib.mats.make_wall_aligned_coords()` / `wall_subway_tile()`** on vertical tile/brick walls, split small detailed tile walls into dedicated `vf_asset_set`s so 2K baking preserves crisp grout lines, and keep interior hoods/cabinets clear of architectural window apertures (`audit_prop_and_texture_quality`, `audit_shader_mappings`, `audit_interior_window_obstructions`).
- **10/10 Rating Parity Across ALL 3D Props & Textures:** `vforge review log` explicitly scores **`prop_craft`** and **`texture_fidelity`** and caps any review below `10.0` if ANY rubric subscore is `< 10.0` or if `qa_report.json` reports primitive/untextured props, misaligned wall shaders, or window obstructions.

### Universal Wave 6 Standard — Sculptural Close-Up Craft, Zero-Bug Normals/UVs/Plumbing, Section 5 Prop Macros & Anti-Grade-Inflation Gate
- **Close-Up-Ready `vflib.props` Silhouettes & Atlases:** Every jug, bottle, can, box, pouch, open-top 4-pack carrier, open slatted produce crate (`add_slatted_produce_crate`), unburied fruit (`resting_on_z=True`), hollow mug (`add_sculpted_ceramic_mug`), shipping carton (`add_shipping_carton`), deli wrap (`generate_deli_packaging_atlas`), and scale dial (`generate_produce_scale_dial`) must hold up at tight `15–50 cm` close-up inspection with zero clipped handles, zero chopped side text (FDA Nutrition + UPC side panel), and zero clipped sign copy (`draw_fitted_text`).
- **Zero-Bug Topology, CAD Shading, Dual-UV Packing & Hard QA:** `vflib.quadflow.ensure_all_islands_outward` eliminates inverted islands engine-wide, `cad_bridge.apply_cad_shading_hygiene` preserves smooth curved CAD bowls/cylinders, and `vflib.bake.prepare_mixed_graphic_atlas_uvs` guarantees `ZERO_UV = 0` during Dual-UV baking. `qa_check.py` enforces `audit_prop_and_texture_quality` (buried produce `> 30%`, clipped container handles `< 14 mm`, checkout/stockroom non-exemption), `audit_per_island_normals_and_uvs` (`island-normal-uv-audit`), and `audit_plumbing_and_fixtures` (`plumbing-fixture-audit`) as HARD QA ERRORS.
- **Mandatory Section 5 Hero Prop Macros & Anti-Grade-Inflation `review.py` Gate:** `qa_pipeline.py` + `compose_sheet.py` automatically append **Section 5 (`HERO PROP & PRODUCT CLOSE-UP MACROS`, `prop_macro_count`)** to `contact_sheet_arch_audit.png`. Severe prop/UV/normal/fixture failures automatically cap `honest_rating` at `<= 4.9 / 10` (`<= 3.5 / 10` for `>= 3` severe errors), and `building`/`arch` assets CANNOT receive `10.0 / 10` without explicit `prop_craft == 10.0`, `texture_fidelity == 10.0`, and close-up macro proof!
