---
name: velum-pbr-bake-lods
description: Cycles GPU (OPTIX/CUDA) 2048x2048 dedicated per-set PBR texture baking (1 primary finish + LOD0 by default), Blender 5.2+/5.3 shader & color-space guardrails, Dual-UV graphic & cylindrical RMF UV preservation, UV clamp-before-nudge packing, animated bay-door/hinged-door export, and opt-in --variants / --lods chains. Activate whenever baking textures, exporting, or generating opt-in variants or LODs.
---

# Velum Forge — Dedicated 2K Cycles PBR Baking, Clean Export & Opt-In Variants / LODs (v3.0)

Procedural Blender nodes (`TexNoise`, `TexVoronoi`, `TexWave`, `Bump`, `Mix`) render in Cycles but **export blank** to glTF, Roblox `SurfaceAppearance`, Unity, and Unreal. Partition large scenes by `ob["vf_asset_set"]` (`vflib.bake.group_objects_by_asset_set`), bake each set onto its own dedicated **`2048x2048` (2K)** non-overlapping UV atlas, and export clean **`LOD0`** (plus animated door rigs & manifest metadata).

> **Default vs. Opt-In Compute-Heavy Outputs (BOTH Default = OFF!):**
> - **`generate_variants` (`--variants` / `VELUM_GENERATE_VARIANTS`) = `False` by default:** Bake **1 primary finish only** (`variants_count: 1`, single `.blend`/`.glb` + 2K PBR set), skipping the 3 alternate palettes and `variants_lineup.png`.
> - **`generate_lods` (`--lods` / `VELUM_GENERATE_LODS`) = `False` by default:** Skip `LOD1`–`LOD3` decimation, `lods/*.glb`, and `lod_comparison_sheet.png`; export crisp `LOD0` only.
> - Only generate alternate palettes or `LOD1`–`LOD3` when explicitly opted in via `asset_spec.json`, CLI (`vforge bake <script.py> --variants --lods`), Studio UI toggles, or explicit user request!

---

## Seven Hard-Won Blender 5.2+/5.3 Rules (Never Violate These!)

1. **`ShaderNodeMix(data_type="RGBA")` Socket Indices:**
   - In Blender 5.2+, `ShaderNodeMix` exposes identically named `"A"`, `"B"`, and `"Result"` sockets across `Float`, `Vector`, and `RGBA`. Looking up by name binds `Float` (`outputs[0]`), turning colored shaders grayscale/white!
   - **Always use `vflib.bake.mix_rgba(nt, fac, col_a, col_b)`** (`inputs[0]` Factor, `inputs[6]` RGBA A, `inputs[7]` RGBA B, `outputs[2]` RGBA Result).
2. **`Image.pixels.foreach_set` on 8-bit `sRGB` Images (`float_buffer=False`) & Gotcha #16 Metallic `EMIT` BaseColor Pass:**
   - `foreach_set` writes `[0..1]` directly into raw 8-bit PNG bytes without linear-to-sRGB gamma encoding.
   - Always bake Base Color & AO into `float_buffer=True` `"Non-Color"` images, composite AO in linear space (`bc_lin * (0.72 + 0.28 * ao)`), then convert via **`vflib.bake.lin_arr_to_srgb()`** before calling `save_png_8bit(..., "sRGB")`.
   - **Gotcha #16 (`EMIT` Bake Pass for `Metallic > 0` BaseColor):** Cycles `DIFFUSE` (`COLOR`) outputs `BaseColor * (1.0 - Metallic)`, crushing metallic surfaces (`Metallic > 0.0`, e.g., anodized receivers, cast aluminum plaques, chrome, bronze) near black! Whenever baking `BaseColor` for metallic materials, route pure un-attenuated `BaseColor` into an `Emission` shader and bake via `type="EMIT"` instead of `DIFFUSE`, then restore `Principled BSDF` before `NORMAL`/`ROUGHNESS`/`AO` passes (see `docs/BLENDER_52_GOTCHAS.md` #16).
3. **Zero-Staircase Stripes, Cylindrical Tube UV Preservation & Clamp-Before-Nudge Ordering:**
   - `bpy.ops.uv.smart_project` merges coplanar faces across material boundaries and shatters smooth cylindrical RMF tubes!
   - **Fix (`vflib.bake.split_material_border_uv_islands` / `prepare_dedicated_set_uvs`):** Split `bmesh` edges where material indices differ BEFORE `smart_project` + `pack_islands` + `seams_from_islands()`, then re-weld 3D vertices (`bmesh.ops.remove_doubles(..., dist=1e-6)`).
   - **Cylindrical RMF Tubes (`preserve_uvs=True`):** Upgraded `quadflow.add_spline_tube` authors clean continuous cylindrical UVs (`u=k/segs`, `v=arc_len/(2*pi*r)`) with a single bottom seam — preserve them (`preserve_uvs=True`) during packing instead of overwriting with `smart_project`.
   - **Clamp-Before-Nudge (`vflib.bake.reweld_and_clamp_uvs`):** Always clamp every UV vertex inside `[0.001, 0.999]` **FIRST**, then detect near-zero-area degenerate UV faces (`abs(area2) < 1e-10`) and nudge by `0.00015`.
4. **Headless (`-b`) Edit Mode Selection, `TEX_SKY` & Blender 5.x API Guards:**
   - In background mode (`-b`), set `ob.select_set(True)` and `bpy.context.view_layer.objects.active = ob` directly on `view_layer` before calling `bpy.ops.object.mode_set(mode="EDIT")`.
   - Guard `ShaderNodeTexSky`: check `hasattr(sky, "aerosol_density")` (Blender 5.3+) before falling back to `sky.dust_density`.
   - Use `vor.distance = "MANHATTAN"` (never removed `.metric`), `solver="MANIFOLD"` / `"EXACT"` on Booleans (`vflib.arch.weld_wall_solids` / `apply_clean_boolean`, never removed `"FAST"`), `set_sharp_from_angle` + `WEIGHTED_NORMAL` + ngon-only triangulation (`finalize_hard_surface(..., triangulate=False, triangulate_ngons_only=True)` keeping clean quads in `.blend`, never removed `use_auto_smooth` or invalid `SMOOTH_BY_ANGLE`), and Slotted Actions (`act.slots.new` + `channelbag`, never removed `act.fcurves`).
5. **Cloud / OneDrive Sync File-Lock Immunity, Crash-Safe Atomic Writes & Universal Zero-Byte (`st_size == 0`) Guard:**
   - Always render/save to `tempfile.gettempdir()` first and copy via `os.fsync()` + atomic `os.replace()` with retry (`vflib.bake.render_still_safe`, `vflib.bake.save_png_8bit`, `_atomic_copy_fsync`).
   - **Universal `st_size == 0` Zero-Byte Bake/Export Integrity Guard:** `_atomic_copy_fsync` verifies BOTH source and destination `st_size > 0` before/after atomic replace (raising `RuntimeError` if any baked texture is `0` bytes), and `audit_post_export_roundtrip` (`vforge verify-export`) hard-fails if any exported `.blend`/`.fbx`/`.glb` or baked texture file has `st_size == 0` — preventing PSU-crash / disk-flush 0-byte corruption universally.
6. **Hardware-Safe Cycles GPU-Only & GPU Denoising (Never Hybrid GPU + All-Core CPU or Raw `blender.exe`!):**
   - **NEVER invoke raw `blender.exe` / `blender -b` directly for Cycles close-ups, renders, or bakes**, and **NEVER write `for d in prefs.devices: d.use = True`**. Always call **`vflib.bake.enable_cycles_gpu(sc)`** + **`vflib.bake.render_still_safe()`** inside scripts, and launch custom/close-up/bake Blender scripts exclusively via `vforge run` or `vforge bake`:
     ```powershell
     vforge run <custom_or_closeup.py> [--blend scene.blend] [--threads 8] [--cooldown 1.0] [-- <extra_args...>]
     vforge bake <script.py> [--blend scene.blend] [--lods] [--variants] [--threads 8] [--device auto|gpu|optix|cuda|hip|oneapi|metal|cpu] [--cooldown 1.0] [--tile-size 512] [--no-lock] [--user-addons] [-- <extra_args...>]
     ```
   - Both `vforge run` and `vforge bake` route scripts through `engine/blender/safe_bake_runner.py` with `--factory-startup`, `-t 8`, thread caps, `BELOW_NORMAL_PRIORITY_CLASS`, and the crash-safe sequential GPU lock (`~/.velum-forge/gpu_bake.lock`).
7. **Dedicated Per-Set 2K Baking, Single-Material & Texel-Density Safeguards, Zero Baked `Emission Color` Link, Separate Neon Bulbs & Skinned Bay-Door Preservation:**
   - Partition by `vf_asset_set` (`2048x2048` each, `15x–45x` texel density), enable **`isolate_for_ao=True`** for instanced sets (`unique_mesh_reps`), preserve Dual-UV `GraphicUV` artwork (`prepare_sign_fixture_uvs` / `prepare_continuous_graphic_atlas_uvs`), and strip `GraphicUV` via `assign_baked_and_strip_graphic_uv`.
   - **`single-material-audit` (`vflib.bake.split_objects_by_material`):** Pre-bake, peel off preserved label/graphic atlases (`split_objects_by_material(meshes, only_materials=bake.is_preserved_label_material)`) while procedural materials still bake together; post-bake, run `split_objects_by_material(meshes)` so EVERY exported mesh carries strictly `1` material slot (zero unused extra slots, zero mixed baked + label/glass slots — enforced by `audit_single_material_per_object` / `single-material-audit` in `qa_check.py` & `audit_post_export_roundtrip`).
   - **`texel-density-audit` (`vflib.bake.rebalance_atlas_groups_by_texel_density`):** Rebalance overcrowded multi-object 2K `vf_asset_set` groups automatically (`min_px_per_m=80.0`, bucketing into `<set>`, `<set>_2`, ... while keeping linked `Mesh` instances grouped) so small detailed openings/trim/tile walls never blur alongside giant wall shells (enforced by `audit_atlas_texel_density` / `texel-density-audit`: `< 55 px/m` HARD ERROR, `< 80 px/m` warning).
   - **Zero `Emission Color` Texture Link on Baked Roblox PBR Materials (Non-Bulb Meshes):** Never wire an image texture into `Principled BSDF.Emission Color` on baked PBR materials (disconnect `Emission Color` so Roblox FBX `SurfaceAppearance` imports `ColorMap` cleanly — hard-enforced by `audit_single_material_per_object`!). Keep emissive lighting strictly on separate `<Fixture>_Bulb` objects (`sc_role == "neon"` / `vf_is_bulb == True`).
   - **Auto-Exclude Emissive Bulbs (`sc_role == "neon"` / `vf_is_bulb == True`):** `vflib.bake.group_objects_by_asset_set(objs, exclude_neon=True)` automatically excludes separate light bulbs/LED lenses/flames so they export cleanly with `role = "neon"` / `Enum.Material.Neon` in Roblox Studio.
   - **Preserve Welded Quad Topology, Monolithic Single-Island Frames/Vents, Watertight Pavement & Skinned Bay-Door Rigs (`_Frame` & `_Glass`):** Keep clean hard-surface quads on `weld_wall_solids` / `WallShellBuilder.build_welded` shells, shared-vertex monolithic single-island frames (`_emit_cell_grid_bmesh`, `vf_monolithic_frame=True` on `add_window_assembly`, `add_curtain_wall`, hinged door `_Frame`, and plenum-backed `add_wall_louver_vent` with `vf_vent_backed=True`), `s=0` mitered/casing-tucked plinths, multi-tier stepped 45° miters (`cap_mode="stepped_2tier"`), `mk116` concentric cutout bay grids (`emit_cutout_concentric_bay_grid`), bay-preserving flat panels (`max_quad_aspect <= 8.0`), welded 2-quad-cap rails (`cap_concave_rail_profile_2quads`), Complex Solidify / even-thickness hollow shells (`add_complex_solidify`, `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT`, `build_even_thickness_hollow_shell_profile`, `project_rim_ring_coplanar`), and watertight site pavement (`build_watertight_pavement_regions`) intact during UV packing (never destructively triangulate quads in `.blend`, split monolithic frame islands, downgrade curved hardware to cubes, or collapse window jamb embeds). NEVER strip or apply `ARMATURE` modifiers, never drop bone vertex groups or `vf_panel_idx`, and never clear identity `matrix_parent_inverse` / locked child transforms on sectional bay door meshes (`vf_bay_role in {"frame", "glass"}`) during UV packing, material replacement, or baking! Re-verify with `audit_intra_mesh_clipping` (`intra-mesh-clipping-audit`), `audit_elongated_wrapped_faces` (`elongated-face-audit`), `audit_flat_starburst_fans` (`starburst-fan-audit`), `audit_shell_rim_alignment_and_solidify` (`shell-rim-alignment-audit`), `audit_frame_integrity` (`frame-audit`), `audit_site_ground_continuity` (`site-ground-audit`), `audit_sectional_doors` (`0` unweighted verts, Glass drift `<= 6 mm`, panel separation `<= 12 mm`), and `audit_window_openings` before final export.
   - **Berlin Tower Universal Roblox Flat Non-Zero `MetalnessMap` & `RoughnessMap` Preservation Guard:** On Roblox FBX / `SurfaceAppearance` exports (`export_roblox`, `export_roblox_ugc`, `retexture`), **NEVER strip a constant/flat `MetalnessMap` or `RoughnessMap` when its value is non-zero** (e.g., chrome/stainless steel `Metallic == 1.0`, anodized aluminum `Metallic == 0.85`, smooth gloss `Roughness == 0.15`)! Stripping a flat `1.0` `MetalnessMap` turns metallic objects into matte plastic in Roblox Studio. Strip ONLY flat `Metallic == 0.0` (pure dielectrics) and flat neutral `Normal` `(128, 128, 255)`, and shrink constant non-zero `MetalnessMap` / `RoughnessMap` cleanly to lightweight `16x16` PNGs so Roblox `SurfaceAppearance` renders exact PBR metalness and roughness!

---

## Standard 6-Map `2048x2048` Output Set

| Map | Filename | Color Space | Bake Pass |
| :--- | :--- | :---: | :--- |
| **Albedo + Cavity AO** | `T_<Asset>_<var>_<set>_Color.png` | `sRGB` | `DIFFUSE` (`COLOR`) (or `EMIT` per Gotcha #16 when `Metallic > 0`) × linear `AO` -> `lin_arr_to_srgb` |
| **Tangent Normal (OpenGL)** | `T_<Asset>_<var>_<set>_Normal.png` | `Non-Color` | `NORMAL` (`TANGENT`, `+X / +Y / +Z`) |
| **Roughness** | `T_<Asset>_<var>_<set>_Roughness.png` | `Non-Color` | `ROUGHNESS` |
| **Metalness** | `T_<Asset>_<var>_<set>_Metalness.png` | `Non-Color` | `EMIT` (Metallic socket override) |
| **Ambient Occlusion** | `T_<Asset>_<var>_<set>_AO.png` | `Non-Color` | `AO` (`isolate_for_ao=True`) |
| **Channel-Packed ORM** | `T_<Asset>_<var>_<set>_ORM.png` | `Non-Color` | `R = AO`, `G = Roughness`, `B = Metalness` |

---

## Clean `LOD0` Export, Door/Bay-Door Animations & Opt-In Variants / `LOD1`–`LOD3`

1. **Default `LOD0` & Single-Finish Export (`generate_variants=False`, `generate_lods=False`):**
   - Bake **1 primary finish** onto dedicated 2K sets and visually inspect `baked_closeup.png` + `T_<Asset>_<var>_<set>_Color.png` / `_Normal.png`.
   - Export via `vflib.export.export_roblox(..., prebaked_texture_sets=..., max_tris=..., export_animations=True)` so:
     - Skinned sectional bay doors (`vflib.doors.build_sectional_bay_door`) export with `export_animations=True`, `export_animation_mode='NLA_TRACKS'`, `export_skins=True`, and `bay_doors` track metadata in `manifest.json` / `.studio_setup.luau`.
     - Usable hinged doors (`vflib.doors.build_hinged_door_assembly`) export as separate pivot-at-hinge leaves with `SOCKET_Hinge_*` + `hinges` metadata for Roblox `HingeConstraint`/`Motor6D`.
     - Per-set `TEXTURE_SETS` are written into `.studio_setup.luau` and **all `_src` Outliner suffixes are restored in `finally:`**.
2. **Opt-In Multi-Variants (`--variants` / `generate_variants=True`):**
   - Reuse the single-packed `UVMap` across all 4 finish palettes via `shared_non_color=...` (`5x` faster re-bakes), write `variants_count: 4`, and visually inspect `variants_lineup.png`.
3. **Opt-In Instance-Aware & Seam-Locked `LOD1`–`LOD3` (`--lods` / `generate_lods=True`):**
   - Mark UV island borders as seams (`bpy.ops.uv.seams_from_islands()`) before replacing multi-slot procedural materials with the single baked material.
   - Decimate at most once per unique `ob.data` (`mesh_cache` in `vflib.lod.build_lod_chain`) so linked instances share decimated meshes.
   - On `COLLAPSE` decimation (`LOD1 ~0.50`, `LOD2 ~0.25`, `LOD3 ~0.10`), set `dec.delimit = {"UV", "SEAM", "SHARP"}` so UV seams never tear.
   - Use planar `DISSOLVE` (`1.8° / 2.6° / 3.4°`, `delimit = {"UV", "SEAM", "SHARP"}`) on double-walled hulls or flat architectural windows/awnings (`planar_parts` / `planar_sets`), push thin exterior decal ribbons (`PaintPrimary`) outboard by `+3..+13 mm`, and visually inspect `lod_comparison_sheet.png`.

---

## Velum Forge v2.5 Pre-Bake UV/Glass/Single-Material Gates & Post-Export Round-Trip (`vforge verify-export`)

1. **Pre-Bake & Reference Protocol (`material_vs_ref.png` + `vforge qa --fast`):**
   - Complete `vforge analyze-ref` / `vforge brief` (`velum_forge/genres/registry.py`) -> `vforge verify-ref` blockout pose + 4-panel Ghost/Diff & 3D normal gate -> `material_vs_ref.png` 1:1 swatch check + `vforge qa --fast` BEFORE running a full Cycles bake (bake **once** after geometry & UVs are locked!).
   - `qa_check.py` enforces **`uv-budget-audit`** (`audit_uv_atlas_budget_and_orientation`: catches `< 45%` `uv.pack_islands` thin-strip collapse, buried faces `> 2%`, polar-fan cap UV singularities, and inverted signage `+U/+V` handedness), **`glass-separation-audit`** (`audit_glass_material_separation`: separates `*_Glass` from opaque frames), **`single-material-audit`** (`audit_single_material_per_object`: enforces `1` material slot per baked/exported object via `split_objects_by_material` and rejects baked `Emission Color` links on non-bulb meshes), and **`texel-density-audit`** (`audit_atlas_texel_density`: enforces `>= 55 px/m` error / `>= 80 px/m` warning via `rebalance_atlas_groups_by_texel_density`).
2. **Roblox UGC (`--profile roblox-ugc` / `velum-ugc-accessories`):**
   - Bake single `Handle` meshes at `1024x1024` (`1` material, `1` UVMap in `[0,1]`) and export via `vflib.export.export_roblox_ugc` (`3.5714 studs/m`).
3. **Mandatory Post-Export Gate (`vforge verify-export`):**
   - Always run `vforge verify-export <asset_dir_or_blend>` (`audit_post_export_roundtrip`) after Stage 6 to confirm **`st_size > 0` (`0` zero-byte corrupted `.blend`/`.fbx`/`.glb` or baked textures)**, `ZERO_UV == 0`, `NEG_VOL == 0`, `non_manifold == 0`, `0` mixed glass+opaque or multi-material meshes (`single-material-audit`), `0` baked `Emission Color` links on non-bulb meshes, `0 _src` suffixes, `1:1 m` GLB bbox sanity, intact FBX/GLB Armature + Bone + VertexGroup + keyframe delta (`t=0 -> t=1`), preserved non-zero flat `MetalnessMap`/`RoughnessMap`, and PASS on all universal hard QA gates (`intra-mesh-clipping-audit`, `elongated-face-audit`, `starburst-fan-audit`, `shell-rim-alignment-audit`).

---

## Velum Forge v3.0 — Closed-Loop AgX Calibration, `vflib.pbr_patterns`, Hero UV Auto-Packer, `BakeContext` & Zone Persistence

1. **Closed-Loop Actual-Lighting PBR Calibration (`vforge calibrate-materials`):**
   - Extracts per-region CIELAB targets from references via `vflib.ref_audit.extract_region_pbr_targets` (rejecting grazing angles `nz < 0.45` and self-shadows when NB3 Normals exist) and solves AgX/EEVEE albedo & roughness multipliers in 1–2 fast GPU passes (`ref_audit.calibrate_materials_closed_loop`: `studio_negative_fill`, `daylight_outdoor`, or `source_blend_actual`).
   - Applies linear multipliers cleanly via `vflib.mats.apply_pbr_calibration(mat_or_array, calib_entry, *, strength=1.0)` using unclamped HDR `ShaderNodeVectorMath(MULTIPLY)` + dielectric `[0.0018, 0.85]` & bimodal metallic clamps (Gotcha #1 & Gotcha #27 `mat.use_nodes` safe).
2. **Physical mm-Calibrated Micro-Pattern Library (`vflib.pbr_patterns`):**
   - Pure-Python + NumPy 5-family / 18-generator library (`woven_twill_serge`, `woven_ribbed_mohair`, `woven_bullion_braid`, `woven_canvas_linen`, `leather_patent_bound_welt`, `leather_pebbled_matte`, `quilted_satin_liner`, `metal_coated_finish`, `metal_brushed`, `metal_knurling`, `metal_die_struck_relief`, `arch_stucco_plaster`, `arch_masonry_tile`, `arch_brushed_concrete`, `arch_wood_planks`, `arch_pebbled_stone_granite`, `organic_fish_scales`, `organic_skin_pores`) featuring resolution-independent `height_to_opengl_normal_mm`, automatic Nyquist anti-moire attenuation, 2x-SSAA periodic FBM, RNM normal blending (`rnm_blend_normals`), and `pbr_audit.py` compliance.
3. **Declarative Hero-Weighted UV Auto-Packer (`vflib.uv`):**
   - Pack non-uniform atlases via `vflib.uv.pack_hero_weighted_atlas(zones, *, res=1024|2048, gutter_px=6, isolation_strict=False)` + `apply_packed_atlas_to_meshes(..., preserve_existing_uv_layout=True)` (preserving conformal `ANGLE_BASED` islands, `GraphicUV` signage, and `bake.is_skinned_mesh(ob)` rigged bay doors/weapons/organics; finishes with `bake.reweld_and_clamp_uvs`).
   - `vflib.bake.prepare_mixed_graphic_atlas_uvs` accepts opt-in `zone_specs=None, use_hero_packer=False` (default `False` keeps legacy callers 100% unchanged).
4. **Universal `BakeContext`, Semantic Zone Persistence & Lazy GPU Probe:**
   - Resolve bake configuration via `vflib.bake.resolve_bake_context(asset_dir, *, builder_module=None, argv=None, ref_index=None)` (5-tier precedence `CLI -> VELUM_* -> asset_spec.json -> builder -> defaults`, propagating `scale_mode`, `apply_arch_scale_4x`, and canonical `VelumForgeVersion = "3.0.0"` via `build_bake_report` and `export_roblox`/`export_roblox_ugc`).
   - Semantic zone layers (`vf_zone_id` `FACE`/`INT` + `ob["vf_zone_names"]`) persist automatically through `bake._extract_slot_submesh_bmesh`, `lod.build_lod_chain`, `gameready.bake_object`/`join` (`remap_and_merge_zones` with single-user shared-datablock guard), and `export._split_export_glass_mesh` with zero runtime overhead in GLB/FBX.
   - Under `VELUM_FAST_GEOMETRY_ONLY=1` (used by `vforge verify-ref --fast`), `safe_bake_runner.py` defers `bake.enable_cycles_gpu()` lazily until a scene actually switches to `CYCLES` (Gotcha #28).

