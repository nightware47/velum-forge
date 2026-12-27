---
name: velum-in-place-retexture
description: Dedicated engineering workflow (`--kind retexture`, `vforge retexture`, `vflib.retexture`) for UV unwrapping, texturing, 1:1 ridge-snapped engraving/decal tracing, high-to-low sculpted rock/surface baking, and Substance Painter-parity V-carved Height/Normal synthesis directly on EXISTING Blender objects inside their source `.blend` file while preserving 100% of the source project's scenes, workspaces, render settings, units, collections, and sibling objects. Activate whenever the user wants to UV-unwrap, texture, engrave, or resurface an existing object in a `.blend` file (such as a selected object in Project Americas9).
---

# Velum Forge — In-Place UV Unwrapping, Texturing & Engraving (`vflib.retexture`)

Use this skill whenever the user asks to **UV-unwrap, texture, engrave, sculpt-bake, or resurface an EXISTING mesh object inside a source `.blend` file** (e.g., selecting an object in `Project Americas9.blend` and saying *"texture this object like the real-life reference"*).

---

## 1. Golden Rule of In-Place Source `.blend` Editing (ZERO Destructive Clobbering)

When retexturing an existing project `.blend`:
1. **NEVER** call `vflib.core.reset_scene_with_project_layout()` — that wipes the user's scenes, workspaces, sibling objects, and render settings!
2. **ALWAYS** open the source `.blend` via `vforge run <script.py> --blend "<source.blend>"` (never raw `blender.exe`) and wrap all temporary Cycles GPU baking inside:
   ```python
   from vflib import retexture
   ob = retexture.resolve_target_object(object_name)  # explicit --object OR active/selected MESH!
   with retexture.preserve_source_blend_context():
       ...
   ```
   `preserve_source_blend_context()` snapshots and 100% restores:
   - Active scene & all sibling scenes/workspaces
   - Render engine, Cycles device/samples/bake settings, world, and color management (`view_transform`, `look`, `exposure`, `gamma`)
   - Exact unit settings (`system`, `scale_length`, `length_unit`)
   - Every object's `hide_viewport`, `hide_render`, selection state, and active object
   - Automatically removes ONLY temporary `__VF_Retex_*` objects, meshes, materials, worlds, and images!
3. **Preserve Target Object Identity:** Keep the target object's exact original name, collection(s), parent, world `location`, `rotation_euler`, `scale`, and clean low-poly topology.
4. **Live Blender MCP Hybrid Protocol & Safety Backup Protocol:**
   - **When a live `Blender` MCP server is active (`ping` succeeds):**
     - **Stage 1 Discovery & Dirty-State Guard:** Run `retexture.build_mcp_inspect_snippet()` via `execute_code` to read the EXACT open `bpy.data.filepath`, `is_dirty`, `active_object`, and `selected_meshes` directly from the running Blender GUI (never guess from window titles or `%TEMP%` autosaves!). If `is_dirty == True`, prompt the user to save (`Ctrl+S`) or save cleanly via `bpy.ops.wm.save_mainfile()` with confirmation BEFORE running the headless GPU bake.
     - **Heavy Cycles GPU Baking (Still `vforge run`):** Always run multi-pass 2K/4K Cycles GPU bakes via `vforge run <script.py> --blend "<source.blend>"` (`safe_bake_runner.py`: GPU-only OPTIX, `FIXED <= 8` threads, `512px` tiles, `BELOW_NORMAL_PRIORITY_CLASS`) so the live Blender GUI never freezes, crashes, or hits CPU+GPU power spikes.
     - **Automatic Live Viewport Sync (ZERO Visibility Hijacking & ZERO Unhiding!):**
     - **NEVER** toggle `hide_viewport`, `hide_render`, `hide_set`, `layer_collection.exclude`, or move the user's live 3D Viewport camera inside the open Blender GUI! Do ALL multi-angle verification renders strictly headless via `vforge run` (read-only on the `.blend`, never saved).
     - For texture-only updates, ALWAYS use `retexture.build_mcp_live_reload_snippet(source_blend, mode="reload_images")` (`im.reload(); im.gl_free()` + `DRAW_WIN_SWAP` — avoids `revert_mainfile` visibility resets!); reserve `mode="revert"` (`revert_mainfile`) strictly for full-scene disk reloads when the user explicitly requests reverting the open `.blend`.
     - When adding/updating modeled in-place parts (such as doors, storefronts, thresholds, brackets, frames, or portal hoods): build them as **100% monolithic welded solids** (`vflib.arch._emit_cell_grid_bmesh`, `build_mitered_u_arch_surround_bmesh(..., cap_mode="stepped_2tier")` preserving multi-tier stepped 45° miters, `build_quad_extruded_threshold_bmesh`, `quadflow.emit_cutout_concentric_bay_grid` for slotted panels with zero starburst fans, `quadflow.cap_concave_rail_profile_2quads` for 2-quad convex rail caps, `quadflow.weld_mesh_islands_manifold`, `snap_boundary_vertices_to_mesh_surface(..., snap_axis=..., lock_axes=...)` for `0.0000 mm` exact snapping, `quadflow.dissolve_redundant_coplanar_loops(..., preserve_bay_boundaries=True, max_quad_aspect=8.0)` preserving bay loops, and **Complex Solidify** `quadflow.add_complex_solidify` / `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT` or `build_even_thickness_hollow_shell_profile` + `project_rim_ring_coplanar` — **NEVER `SIMPLE` Solidify** on angled shells!). **Anti-Detail-Deletion / Anti-Cube-Downgrade Mandate:** NEVER delete bevels or downgrade round hardware into simple cubes to pass QA! Verify **`retexture.audit_in_place_added_meshes(objs)`** AND the universal hard QA gates (**`intra-mesh-clipping-audit`**, **`elongated-face-audit`**, **`starburst-fan-audit`**, **`shell-rim-alignment-audit`**, `monolithic-weld-audit`, `seam-gap-audit`, `datum-planarity-audit`, `pairwise-clipping`: `islands == 1`, `non_adjacent_bvh_overlaps == 0`, `non_manifold == 0`, `boundary_edges == 0`, `ngons == 0`, `0` seam gaps, `0` warped/sloped resting bottoms, `0` gross clipping, `ZERO_UV == 0`), write the verified collection to a compact staging `.blend` via `bpy.data.libraries.write`, and swap ONLY that collection into the live session via `bpy.data.libraries.load` (zero visibility or camera disruption!). On Roblox `SurfaceAppearance` exports, preserve non-zero flat `MetalnessMap` & `RoughnessMap` (`16x16`; strip ONLY `Metallic == 0.0` & neutral `Normal` so chrome/metal never turns matte plastic!).
     - **Lightweight Non-Bake Tweaks Directly Live:** Small non-bake adjustments (3D `FONT` size/copy/spacing, shader sliders, object selection/focus) can execute directly inside the open Blender session via `execute_code`.
   - **Headless Fallback (When `Blender` MCP is offline):**
     - Check `retexture.detect_newer_blender_autosave(source_blend)` before writing back to `<source.blend>`. If a newer `*_autosave.blend` exists in `%TEMP%`, warn the user to save (`Ctrl+S`) first (never silently destroy unsaved GUI work!).
     - Save via `retexture.save_source_blend_safely(source_blend, in_place=True, backup=True)`, which writes a timestamped `<stem>.pre_retexture_<YYYYMMDD_HHMMSS>.blend` backup before saving directly into `<source.blend>`, and instruct the user to click `File -> Revert` in Blender.

---

## 2. Subcategories (`--kind retexture --subcategory <subcat>`)

| Subcategory | Aliases | Primary Use Case | Default Res |
| :--- | :--- | :--- | :---: |
| **`stone_engraving`** *(default)* | `monument`, `memorial`, `plaque`, `carving`, `engrave`, `granite` | Existing stone/granite/marble monuments, plaques, headstones, reliefs requiring 1:1 emblem tracing, sculpted high-to-low rock-pitched height, and Substance Painter-grade V-carved text/line normals. | `1024` *(2x bake `2048`)* |
| **`painted_decal`** | `signage`, `decal`, `label`, `livery`, `graphics`, `print` | Existing signs, vehicles, equipment panels, or props needing clean upright `+U/+V` UV mapping and crisp painted typography/emblems/livery. | `2048` *(2x bake `4096`)* |
| **`sculpt_bake`** | `highpoly_bake`, `rock_bake`, `relief`, `detail_bake`, `normal_bake` | Non-destructive high-poly sculpted relief baked Selected-to-Active (`Normal`, `Displacement`, 16-bit `Height`, `AO`) onto an existing low-poly mesh. | `2048` *(2x bake `4096`)* |
| **`pbr_resurface`** | `resurface`, `material`, `reuv`, `reunwrap`, `lookdev` | General conformal UV re-unwrapping, multi-zone procedural/reference PBR lookdev, and 2x-supersampled baking inside the source `.blend`. | `2048` *(2x bake `4096`)* |

---

## 3. The 6-Stage In-Place Retexture & Engraving Pipeline

### Stage 1 — Target Resolution & High-Res Reference Prep
- Stage a project workspace via CLI (optional) or work directly with `vflib.retexture`:
  ```powershell
  vforge retexture "D:\Blender\Blender Saves\Project Americas9.blend" `
    --object "USS Thresher Memorial" `
    --subcategory stone_engraving `
    --ref path\to\closeup.jpg `
    --textures-dir "D:\Blender\Resources\Substance3d\textures_USS_Thresher_Memorial" `
    --in-place
  ```
- Inspect the target object's geometry (`retexture.inspect_source_blend_context(ob)`), measure exact physical aspect ratios of any engraved/painted hero face, and if the user's photo is low-res/angled, research/download a clean straight-on close-up and perspective-rectify it to match the hero face's exact aspect ratio (`W / H`).

### Stage 2 — Zero-Stretch Conformal UV Unwrapping (`unwrap_conformal_by_regions`)
- **NEVER** use naive planar projection + Laplacian relax on 3D rock/side walls (causes severe corner UV stretching).
- Classify faces into geometric/material regions (e.g., `hero_face`, `front_smooth`, `front_lip`, `base_shelf`, `rock_sides`, `bottom`), mark seams strictly along region borders, and unwrap with `ANGLE_BASED` conformal unwrapping:
  ```python
  counts = retexture.unwrap_conformal_by_regions(
      ob,
      classify_face_region,
      hero_region="slope",
      hero_uv_box=(0.012, 0.496, 0.636, 0.988),
      region_boxes={...},
  )
  ```
- Allocate `~55–65%` width × `~49%` height to the hero engraved/painted face (maximizing texel density on fine lettering & line art at `2048×2048`) while keeping **balanced texel density (`audit_region_texel_density_balance`, `<= 2.5×`)** across equal-area secondary surfaces (NEVER starve a full-size back panel into a tiny corner!).
- **ZERO-Stretch Side/Rim Unwrapping, Isolated Material UV Boxes & Same-Surface Scale Parity:**
  - Unroll thin perimeter rims and step walls via `retexture.unwrap_side_strip_isotropic(...)` (multi-row `1:1` meter ribbons) and pass **`retexture.audit_uv_anisotropic_stretch(..., max_stretch_ratio=2.2)`** — NEVER crush a 4 m perimeter rim into a tall strip (`25×–148×` barcode streaking!).
  - Separate every distinct material or 3D elevation (e.g., raised border vs recessed back panel, raised medallion ring vs recessed channel) into its **OWN isolated UV box (`audit_uv_material_island_isolation`, `>= 0.008` UV gap)** and fill the full padded box seamlessly with **ZERO 1-bit curved polygon mask cutoffs** (prevents jagged staircase teeth along curves!).
  - Use **2×-SSAA native multi-band Gaussian micro-grain downsampled to Roblox-native `1024×1024` (1K)** for single props/plaques (ZERO coarse-grid `resize()` upsampling, ZERO unnecessary 4K bloat — compact uniform frame swatches so hero front & back panels get maximum 1K pixels!), keep matching cast surfaces (e.g. medallion ring channel vs outer pebbled field) at **100% identical `UV/m` scale, color, and grain**, keep cast/machined frame fronts, outer rims, and step returns in the **same unified physical material**, and keep `wire_substance_pbr_material(..., connect_displacement=False)` on EEVEE/Roblox targets (eliminates 8-bit `dFdx/dFdy` displacement contour rings & staircase teeth!).

### Stage 3 — 1:1 Ridge-Snapped Vector Tracing & Typography (ZERO Broken Dots!)
- **NEVER** binary-threshold a low-res/noisy granite photo for engraved lines (produces broken dotted/pixelated artifacts).
- Instead, extract a local-background-subtracted dark-groove ridge field and trace EVERY curve 1:1 via banded Dijkstra shortest-path live-wire snapping + gentle sub-pixel smoothing:
  ```python
  ridge = retexture.build_ridge_field(ref_rect_png, out_size=(2540, 2000))
  pts = retexture.trace_ridge_curve(ridge, anchors_pct, corridor=15, snap_radius=7, smooth_sigma=2.0)
  ink_img = retexture.draw_supersampled_polylines((2540, 2000), strokes, supersample=2)
  ```
- **Mandatory Pre-Bake Macro Verification:** Render 3 macro-zoom red-overlay tiles (`verify_macro_left/center/right.png`) over the rectified reference photo and visually confirm **10/10, 1:1 lock (`< 0.5 px` error)** on every single curve, junction, and digit BEFORE running Blender!
- Match real-world monument typography (font family, stroke weight, cap-height numerals, letter tracking) on the same supersampled canvas (`2540×2000`).

### Stage 4 — High-Poly Relief Sculpt & Selected-to-Active Cycles GPU Bake
- Inside `with retexture.preserve_source_blend_context(sc):`:
  - Duplicate the target mesh into a temporary `__VF_Retex_HighPoly` cage (`60K–100K` polys for rock-pitched stone), sculpt true 3D multi-scale chiseled relief, and write a native `POINT` `FLOAT` mesh attribute `RockHeight` (remember: `ShaderNodeAttribute` reads `me.attributes.new(..., type="FLOAT", domain="POINT")`, NOT `bm.verts.layers.float`, and never call `me.materials.clear()` after assigning polygon `material_index`!).
  - Build a watertight position-grouped averaged-normal bake cage (`ob_cage = retexture.build_averaged_normal_bake_cage(ob, inflate=0.16)`) so 90° corners NEVER produce green/pink ray-miss stripes.
  - Bake `DIFFUSE` (or **`EMIT` for metallic `BaseColor`** — remember Cycles `DIFFUSE` multiplies by `1 - Metallic`, turning aluminum/bronze/chrome near-black!), `AO`, `NORMAL`, `ROUGHNESS`, and `EMIT` (Displacement/Metallic) at **`2×` supersampling** (`2048 -> 1024` or `4096 -> 2048`) via `retexture.bake_selected_to_active_pass(...)` (which automatically isolates `ob_hi`/`ob_low` from sibling objects in the source `.blend` so nearby buildings/trees never cast false AO!).
  - **Do NOT bake blurry Cycles `ShaderNodeBump` for fine carved text/linework** — keep only the fine stone/material micro-grain bump in Cycles so Stage 5 injects razor-sharp Substance-grade V-carve normals directly in UV space!

### Stage 5 — Substance Painter-Parity Engraving Height, 16-Bit Height & OpenGL Normal Synthesis
- Inject crisp V-carved depth directly onto the exact hero UV rectangle at final map resolution (`1024×1024` or `2048×2048`):
  ```python
  height_src = retexture.build_vcarve_height_profile(ink_01, surface_level=0.557)
  height_16, stats = retexture.inject_substance_engraving_maps(
      bc_1k, nrm_1k, disp_1k, rgh_1k, ao_1k,
      height_src, ink_01,
      uv_rect=(0.012, 0.496, 0.636, 0.988),
      gain=19.0,  # Exact Substance Painter Scharr/Sobel OpenGL normal slope (Apollo 1 parity)
  )
  ```
- This delivers **identical Substance Painter engraving parity**:
  - `Displacement.png`: stone surface `~142/255` (`0.557`), carved grooves plunging cleanly to **`0/255` (`0.000`)**.
  - `Height.png`: true **16-bit grayscale (`I;16`)** precision height map.
  - `Normal.png`: vivid OpenGL tangent-space `+X/+Y/+Z` V-bevel walls (`R, G ∈ [0..255]`) **RNM-blended** cleanly onto the Cycles-baked stone grain normal with ZERO Cycles raytrace blur!
  - `AO.png` / `ORM.png`: deepened groove cavity occlusion.
- Save all 8 maps atomically (`BaseColor` `sRGB`, `Normal`, `Displacement`, `Height` 16-bit, `Roughness`, `Metallic`, `AO`, `ORM` `Non-Color`).

### Stage 6 — In-Place Material Wiring, Safe Save & Visual Proof
- Wire the Substance3d-style Principled BSDF (`BaseColor`, `Metallic`, `Roughness`, `Normal`, `Displacement`) directly onto `ob` via `retexture.wire_substance_pbr_material(ob, ob.name, tex_paths)` (drops auxiliary `GraphicUV` leaving clean single `UVMap`).
- Exit `preserve_source_blend_context()` (automatically restoring 100% of the source project's scenes, workspaces, render engine, world, color management, units, and object visibility/selection).
- Save safely via `retexture.save_source_blend_safely(source_blend, in_place=True, backup=True)`. If a live `Blender` MCP server is active, immediately run `retexture.build_mcp_live_reload_snippet(source_blend, mode="reload_images")` via `execute_code` so the open Blender viewport updates live with ZERO visibility/camera hijacking (zero manual `File -> Revert`) and capture a live `get_viewport_screenshot`.
- **Mandatory Actual-Workspace Color Verification & 1:1 Reference-Measured 3D Overlay / Ghost-Diff Gate:**
  - **NEVER** verify final colors only inside a fabricated bright sky temp scene — always render verification views inside the source `.blend`'s **ACTUAL scene, render engine (`BLENDER_EEVEE` / `CYCLES`), color management (`Khronos PBR Neutral` / `AgX`), and active Layout Material Preview `studio_light` HDRI** (e.g., `city.exr` @ `studiolight_rotate_z`) so colors match the user's open workspace and Roblox Studio 1:1!
  - **NEVER eyeball/guess 3D text size, letter tracking, curved-arc span, star/emblem diameter, or center coordinates!** Before authoring 3D overlays (`FONT` headers, state/title callouts, curved ring text, stars, badges), measure every element directly from the 1:1 registered reference crop via `retexture.measure_reference_element_bbox(...)` and `retexture.measure_reference_arc_band(...)`, then solve exact Blender `FONT` `(size, space_character, scale_x)` via `retexture.fit_font_params_to_bbox(...)`!
  - **Mandatory 4-Panel 1:1 Ghost + Red/Cyan Diff Audit (`audit_3d_overlay_vs_reference`):** Side-by-side crops in opposite quadrants hide 25% scale errors and 45° arc shortages. Always run `retexture.audit_3d_overlay_vs_reference(ref_crop, render_crop, regions, out_diff_path="verify_overlay_diff_1to1.png")` on the exact same registered bounding rect and verify `passed == True` (`center_drift <= 4.5%`, `width/height_err <= 8.5%`, `arc_span_err <= 10°`, `radial_fill_err <= 14%`) before reporting done!
- **Roblox-Safe `< 20,000`-Tri Flush 3D Blender `FONT` Standard (`create_roblox_safe_3d_text_rows`):**
  - Whenever an asset requires **3D Blender `FONT` text** (e.g., cast-aluminum historical markers, plaques, raised signage):
    1. Set **`bevel_depth = 0.0`**, **`bevel_resolution = 0`**, **`resolution_u = 2`**, and **`render_resolution_u = 0`** on every text object.
    2. Seat back faces **EXACTLY FLUSH** at the target face datum (`z_loc = retexture.compute_flush_text_z(z_face, extrude, face_normal_sign=...)`, `0.000 mm` clipping into the mesh — verified via a grazing side-profile render!).
    3. Split paragraph rows via `retexture.create_roblox_safe_3d_text_rows(...)` so **EVERY single `FONT` object stays strictly `< 20,000` tris** (verified via `depsgraph` evaluated mesh).
    4. **NEVER use `align_x = "FLUSH"`** (stretches character spacing unevenly between lines!). Always keep `align_x = "LEFT"` with uniform `space_character` and natural `space_word >= 0.95` (default `1.20`) across all sibling rows, justify full lines strictly via clamped `0.92x–1.35x` word-only space kerning (`retexture.justify_text_lines_word_only(..., min_word_ratio=0.92, max_word_ratio=1.35)`), and pass `retexture.audit_3d_text_spacing_consistency(text_objs)`.
- Visually inspect **all four proofs** before reporting done:
  1. 1:1 cropped insignia/trace overlay (`verify_insignia_1to1.png` / `verify_macro_left/center/right.png`).
  2. Zoomed `Normal.png` + `Displacement.png` relief depth check (`R,G=[0..255]`, `Disp=[0..142+]`).
  3. 6-panel **actual-workspace** verification sheet (Real Photo vs Actual Workspace Front, 1:1 Cropped Insignia vs Actual Workspace Insignia, Text/Relief Macro, Grazing Side-Profile Flush Proof for 3D text).
  4. **Mandatory Bottom / Underside Verification Render & `audit_no_flat_untextured_regions`:** NEVER assign a flat solid-color placeholder material to the bottom/underside or rear faces — every UV region must have real PBR texture + grain/bump (`std_lum >= 0.008`) verified visually from underneath!

---

## 4. Velum Forge v3.0 In-Place Retexture Upgrades & Strict Non-Mutation Guards

1. **Read-Only Fast Verification (`vforge verify-ref --fast` & `compose_clean_photo_comparison`):**
   - Fast Workbench/EEVEE verification (`VELUM_FAST_GEOMETRY_ONLY=1`) runs strictly read-only on the target object; **NEVER** auto-spawns 3D guide cages (`VF_GuideCage_ref`) into the source `.blend`.
2. **Actual-Workspace Closed-Loop Calibration (`vforge calibrate-materials`, `lighting_mode="source_blend_actual"`):**
   - Runs 100% inside `retexture.preserve_source_blend_context()` using the source `.blend`'s real `BLENDER_EEVEE` + `Khronos PBR Neutral` + viewport HDRI (Gotcha #18), restoring every material slot/override/filter setting in `try...finally`.
3. **Physical 2x-SSAA Micro-Patterns & Conformal-Safe Hero UV Packing:**
   - Combine `vflib.pbr_patterns` (`arch_pebbled_stone_granite`, `metal_die_struck_relief` accepting `retexture.build_ridge_field` masks, 2x-SSAA Lanczos + RNM normal blending, `connect_displacement=False`) with `vflib.uv.pack_hero_weighted_atlas(..., isolation_strict=True)` (`>= 0.008` UV gap) and `apply_packed_atlas_to_meshes(..., preserve_existing_uv_layout=True)` — affinely rescaling existing `ANGLE_BASED` conformal islands into isolated UV boxes without ever overwriting conformal unwraps!
4. **Opt-In Semantic Zone Tagging (`tag_zones=False` Default):**
   - Semantic `vf_zone_id`/`vf_zone_names` tagging is strictly opt-in (`tag_zones=False` default) on `retexture` so source `.blend` mesh custom attributes and custom properties are NEVER mutated unless explicitly requested.
5. **Strict PBR Alias Wiring (`wire_substance_pbr_material`) & Headless Render Collection Isolation (`isolate_collection_for_render` — Gotcha #30):**
   - `retexture.wire_substance_pbr_material(ob, mat_name, tex_paths, strict=True)` resolves canonical dict-key aliases case-insensitively (`BaseColor`/`ColorMap`/`color`/`albedo`, `Metallic`/`MetalnessMap`/`metalness`, `Roughness`/`RoughnessMap`/`roughness`, `Normal`/`NormalMap`/`normal`, `Displacement`/`Height`/`HeightMap`/`displacement`) and raises a clear `ValueError` whenever `tex_paths` is non-empty and `0` image sockets were linked — preventing silent flat white `0.8` fallback materials!
   - When rendering headless Cycles verification stills inside multi-collection source `.blend` files containing hidden/backup collections (e.g. `BerlinTowerBk/Tower.002`), ALWAYS wrap renders inside `with retexture.isolate_collection_for_render(target_col_or_name, scene=sc):` so ONLY the target collection chain and its descendants render while sibling/backup collections have `hide_render=True`, restoring 100% of original collection `exclude`/`hide_viewport`/`hide_render` flags on exit without mutating saved `.blend` visibility.
6. **v3.3 Smooth Rounded Shading & Continuous Curved UVs on Retextured / Added Props (`apply_smooth_rounded_shading`, Gotcha #31):**
   - Never shatter curved upholstery/stone/metal surfaces into per-face planar UV islands (`> 35%` internal UV-seam edges across smooth curved edges rotates MikkTSpace tangents per quad and creates checkerboard NormalMap faceting — caught by `first-try-craft-realism-audit`!).
   - Whenever adding new architectural trim, furniture, or props into an existing `.blend`, strip all `sharp_edge` marks and apply **`vflib.geo.apply_smooth_rounded_shading(ob, split_angle_deg=35.0..45.0)`** (`VF_EdgeSplit` -> `VF_WeightedNormal`) instead of stamping sharp edges!
