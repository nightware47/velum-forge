# AGENTS.md — Velum Forge v2.1 Operating Rules

Universal AI 3D engineering rules for **Velum Forge** (Antigravity, Claude Code, Codex, Cursor). Detailed procedures live in the bundled skills—read the relevant `SKILL.md` before writing 3D code.

## 1. Read Bundled Skills First
- `plugins/velum-forge/skills/velum-3d-workflow/SKILL.md` — 6-stage pipeline, Grill-Me interview, 4 OFF toggles, Detail Tiers, QA & review loop.
- `plugins/velum-forge/skills/velum-architecture-environments/SKILL.md` — Welded walls (`vflib.arch`), hinged/sectional doors (`vflib.doors`), furniture & signage.
- `plugins/velum-forge/skills/velum-cad-brep/SKILL.md` — Tier-calibrated `build123d` B-Rep CAD -> `1:1 m` GLB.
- `plugins/velum-forge/skills/velum-organic-species/SKILL.md` — Closed `S^2` organic/fish/creature manifolds & swim rigs.
- `plugins/velum-forge/skills/velum-ugc-accessories/SKILL.md` — Roblox rigid UGC (`--kind ugc`, `vflib.ugc`, `<=4,000` tris, `1024x1024`, R15/Rthro fit cage, `export_roblox_ugc`).
- `plugins/velum-forge/skills/velum-pbr-bake-lods/SKILL.md` — GPU-only `OPTIX` `2048x2048` PBR baking (1 finish + `LOD0` default; opt-in `--variants`/`--lods`).
- `plugins/velum-forge/skills/velum-in-place-retexture/SKILL.md` — In-place `.blend` UV unwrapping, 1:1 ridge-snapped engraving, high-to-low baking & Substance-grade Height/Normal (`--kind retexture`, `vforge retexture`, `vflib.retexture`).
- `docs/BLENDER_52_GOTCHAS.md` — Blender 5.2+/5.3 shader, color-space, UV & safe-bake traps.

## 2. Pre-Build Interview & Four Opt-In Toggles (ALL Default OFF)
- **Grill-Me Interview:** Before writing geometry code for buildings/complex assets, concisely clarify style/materials, rooms/layout, hinged/sectional doors, Detail Tier, and opt-in features. When reference photos are given without mentioning extras, ask whether to enable **Botanics**, **Roads**, or **Variants** (keep **LODs** OFF unless asked).
- **Four Opt-In Toggles (default `False` unless toggled/explicitly requested):**
  - `include_botanics` (`--botanics`) — OFF: zero trees, palms, planters, hedges, or flowers.
  - `include_roads` (`--roads`) — OFF: walls flush at `Z = 0.0000 m`; zero road, curb, sidewalk, apron, streetlamp, or hydrant.
  - `generate_lods` (`--lods`) — OFF: export `LOD0` only; skip `LOD1–LOD3` & `lod_comparison_sheet.png`.
  - `generate_variants` (`--variants`) — OFF: bake 1 primary finish only (`variants_count: 1`).

## 3. References, Stage 0 Brief & First-Try Protocol (v2.0)
- **Registry (`velum_forge/genres/registry.py`):** Resolve category/subcategory contract (never copy-paste templates or leak Parisian bistro sets into non-hospitality stores).
- **Perspective vs. Ortho:** Mount matched perspective cameras (`vflib.refs.load_references`) for real photos; use `1:1 m` ortho planes & `--ortho-grid` strictly for ortho blueprints. Use web research only when `--web-research`/`--ref-url` is ON.
- **4-Step First-Try Flow:**
  1. `vforge analyze-ref` + `vforge brief` (Stage 0 foreground palette/aspect, `20 px`+`10%` grid, `asset_brief.json`).
  2. `vforge verify-ref` on blockout (4-panel Ghost/Red-Cyan Diff: `silhouette_iou >= 0.93`, `slice_10_width_err_pct <= 6%`, `brief_ratio_err_pct <= 5%`).
  3. `material_vs_ref.png` + `vforge qa --fast` (`uv-budget-audit` `>=45%` UV coverage/planar caps/upright UVs, `glass-separation-audit` separate `*_Glass` meshes, `--siblings` parity, `0E/0W`).
  4. Single clean GPU bake + `vforge verify-export` (`audit_post_export_roundtrip` across `.blend`/`.fbx`/`.glb`).

## 4. Core Modeling, Architecture, Doors, CAD & Props Gates
- **Workspaces, Units & Scale (New Assets):** Init via `vflib.core.reset_scene_with_project_layout()` (11 Project Americas workspaces, `Metric`, `Unit Scale = 0.1`, `Length = Centimeters`, `scale=(1,1,1)`). Author/QA/bake/export `1:1 m` (`+Y` fwd, `+Z` up); apply `core.scale_scene_uniform(core.ARCH_SCALE)` (`4.0x`) to `building`/`arch` `.blend` only (NEVER to `ugc` or `retexture`).
- **Part Separation & Grounding:** Keep repeating assets as linked instances (`vf_asset_set`, `vf_instanced=True`); split `>20k`-tri merged objects before lowering detail; NEVER merge furniture or swinging door leaves into walls/windows; separate every transparent glass pane (`*_Glass`, `sc_role="glass"`) and every glowing bulb/lens (`sc_role="neon"`, `vf_is_bulb=True`, `audit_lighting_fixtures`). Shift elevations via `vflib.geo.ground_objects_safe`.
- **Welded Hard-Surface Architecture (`vflib.arch`, ZERO box-stacking):** Use `Footprint2D` + `WallShellBuilder` (real through-wall `OpeningRecord` cutouts — never fake backdoors on solid walls!), `add_cross_wall` + `build_welded` / `weld_wall_solids` (Blender 5.3 `MANIFOLD` Boolean `UNION` + ngon-only triangulation), monolithic pure-quad frames (`_emit_cell_grid_bmesh`, `vf_monolithic_frame=True`) via `add_window_assembly`, `add_curtain_wall`, `add_portal_frame` (`portal_frame`), and `add_skylight`, interior trim casing tuck (`add_interior_wainscot`, `add_interior_baseboard`), closed-loop `s=0` mitered sweeps & casing-tucked plinths (`add_plinth(..., margin=None)`), opaque plenum louver vents (`add_wall_louver_vent`, `vf_vent_backed=True`, `idx_baffle=0` default baffle on 2-mat calls), `build_parapet_coping`, `add_facade_pilasters`, `add_rooftop_hvac_unit`, `add_breeze_block_screen`, watertight site pavement when `--roads` ON (`add_site_pavement_slab`, `build_watertight_pavement_regions`, `weld_t_junctions_bmesh`), and `finalize_hard_surface`.
- **Usable & Bendable Doors (`vflib.doors`):** Bind every door to an `OpeningRecord` using `build_hinged_door_assembly` (monolithic `_Frame` + pivot-at-hinge leaf + `HingeConstraint`) and `build_sectional_bay_door` (rigid-chord Armature + separate skinned `_Frame`/`_Glass`).
- **Detail Tiers, CAD & Sculpted Props:** Calibrate `vflib.detail` & `build123d` (`cad_bridge.py`: `import_cad_glb`, `apply_cad_shading_hygiene`, `>=2 mm` stacked clearance) to `--detail-tier low|standard|high|ultra` (`8/16/24/32` segs, `1/2/3/4` bevels; coexists with `--high-poly --max-tris 0`). Stock retail/interiors with sculpted textured `vflib.props` (zero untextured boxes/cylinders/spheres, `>=14 mm` jug handle clearance, `resting_on_z=True` fruit) and wall-aligned tile shaders (`vflib.mats.wall_subway_tile` / `make_wall_aligned_coords`). Enforce outward normals (`ensure_all_islands_outward`) and `>=1.6 mm` thickness.

## 5. Hard QA Audits, All-4-Sides Inspection & Strict 10/10 Review
- **Run `vforge qa`** (`--profile game` / `roblox` / `roblox-ugc`). Hard errors enforce: `audit_frame_integrity` (`frame-audit`, `non_manifold_edges == 0`), `audit_wall_continuity` (`_audit_cladding_casing_gaps`, `_audit_plinth_corner_miters`), `audit_window_openings`, `audit_site_ground_continuity` (`site-ground-audit`, Pass 3 non-manifold tears), `audit_door_openings`, `audit_sectional_doors`, `audit_trim_and_opening_clearances`, `audit_cad_sharp_creases`, `audit_pipe_and_lamp_joints`, `audit_lighting_fixtures`, `audit_prop_and_texture_quality`, `audit_shader_mappings`, `audit_interior_window_obstructions`, `audit_per_island_normals_and_uvs`, `audit_plumbing_and_fixtures`, `_run_fast_zfighting_check`, and detail-consistency density/spread.
- **Mandatory Visual Audit (`contact_sheet_arch_audit.png` / `arch_audit_sheet`):** Inspect ALL 4 elevations (`FRONT +Y`, `BACK -Y`, `LEFT -X`, `RIGHT +X`), `[REAR]` door close-ups, bay-door strip, Section 4 macros (`MACRO: WINDOW-WALL JAMB SEAMS`, `MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION`), and Section 5 hero prop macros (`prop_macro_count`) alongside `contact_sheet_material.png`, `contact_sheet_diagnostic.png`, and `ref_comparison.png` until `0E/0W`.
- **Optional Iterative Rating Loop (`--iterate` / `--rate-to-10`):** Log via `vforge review log` with zero grade inflation (`prop_craft`, `texture_fidelity`, `reference_fidelity` caps apply). NEVER approve or proceed to Stage 5 below `10.0 / 10`.

## 6. Safe GPU Baking & Execution Wrapper (ZERO Raw `blender.exe`)
- **NEVER run raw `blender.exe` / `blender -b`** or enable all devices (`for d in prefs.devices: d.use = True`). Always execute via **`vforge run <script.py> [--blend <scene.blend>] [-- <args...>]`** (or `vforge bake` / `vforge qa`).
- Bake `2048x2048` dedicated per-set 6-map atlases (`Color` sRGB + `Normal`/`Roughness`/`Metalness`/`AO`/`ORM` Non-Color) using GPU-only `enable_cycles_gpu`, `isolate_for_ao=True`, `GraphicUV` / `prepare_mixed_graphic_atlas_uvs` (`ZERO_UV=0`), preserving bay-door Armatures and restoring `_src` suffixes.

## 7. Dedicated `retexture` Category (In-Place `.blend` UV Unwrap, Texturing & Engraving)
- For UV unwrapping, texturing, engraving, sculpt-baking, or resurfacing **existing Blender objects** inside a source `.blend` (e.g., a selected object in `Project Americas9`), route to **`--kind retexture`** (`stone_engraving`, `painted_decal`, `sculpt_bake`, `pbr_resurface`), `vforge retexture <source.blend>`, `vflib.retexture`, and `velum-in-place-retexture`.
- **Strict Source-Project Preservation:** ALWAYS wrap baking in `with vflib.retexture.preserve_source_blend_context():` — NEVER call `reset_scene_with_project_layout()`, delete sibling objects/collections/scenes/workspaces, or alter the source `.blend`'s render engine, color management, units, or object transform. Check `detect_newer_blender_autosave()` and save via `save_source_blend_safely(..., in_place=True, backup=True)`.
- **1:1 Tracing, Substance-Grade Engraving & Underside Coverage:** Trace line art 1:1 via `build_ridge_field` + `trace_ridge_curve` (verified with 3 macro-zoom overlays — zero dotted binary thresholding), inject Substance-parity V-carved normals (`gain=19.0` Scharr RNM-blended `R,G=[0..255]`), `142->0` Displacement & 16-bit `Height.png` via `inject_substance_engraving_maps`, and verify EVERY face (including `bottom`/underside) is textured via `audit_no_flat_untextured_regions` + a bottom render.
