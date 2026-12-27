# Blender 5.2+ Headless & Cycles Baking Gotchas

Every item in this field guide was discovered and verified in production on Blender 5.2 LTS. Keep this checklist in mind whenever writing headless `bpy` automation.

---

## 1. `ShaderNodeMix(data_type="RGBA")` Socket Name Collision
In Blender 5.x, `ShaderNodeMix` exposes multiple input/output sockets with **identical `.name` strings** (`"A"`, `"B"`, `"Result"`) for `Float`, `Vector`, and `RGBA`:
- `mx.outputs["Result"]` or searching `.name == "Result"` returns **`outputs[0]` (`Float`)**, silently stripping RGB color channels!
- **Correct indices for `data_type = "RGBA"`:**
  - `mx.inputs[0]` -> Factor (`Float`)
  - `mx.inputs[6]` -> Color A (`RGBA`)
  - `mx.inputs[7]` -> Color B (`RGBA`)
  - `mx.outputs[2]` -> Color Result (`RGBA`)
- Helper: `vflib.bake.mix_rgba(nt, fac, col_a, col_b)`.

---

## 2. `Image.pixels.foreach_set` Writes Raw Bytes on `float_buffer=False`
When saving a baked float array (`bc_lin * ao_fac`, which is in **scene-linear** color space) into an 8-bit `bpy.data.images.new(..., float_buffer=False)` image tagged `colorspace_settings.name = "sRGB"`:
- `img.pixels.foreach_set(...)` does **not** apply linear-to-sRGB gamma conversion — it quantizes `[0..1]` linearly into `[0..255]`, making midtones ~2.2x too dark!
- **Fix:** Apply exact IEC 61966-2-1 sRGB transfer (`vflib.bake.lin_arr_to_srgb(arr)`) before `foreach_set`.
- Conversely, for data maps (`Normal`, `Roughness`, `Metalness`, `AO`, `ORM`), tag `colorspace_settings.name = "Non-Color"` and write linear `[0..1]` values directly without gamma encoding.

---

## 3. `ShaderNodeTexVoronoi`: `.distance` Replaced `.metric`
In Blender 5.x, `vor.metric = "MANHATTAN"` raises `AttributeError`. Use:
```python
vor = nt.nodes.new("ShaderNodeTexVoronoi")
vor.feature = "DISTANCE_TO_EDGE"  # or "F1", "SMOOTH_F1"
vor.distance = "MANHATTAN"        # "EUCLIDEAN", "MANHATTAN", "CHEBYCHEV", "MINKOWSKI"
```

---

## 4. Headless (`-b`) `bpy.ops.object.mode_set(mode="EDIT")` Poll Failure
Wrapping `bpy.ops.object.mode_set(mode="EDIT")` + `bpy.ops.mesh.select_all(action="SELECT")` solely inside `with bpy.context.temp_override(...)` in background mode (`blender -b`, where no `VIEW_3D` area exists) can fail with `Operator bpy.ops.mesh.select_all.poll() failed`.
- **Fix:** Set selection and active object directly on `bpy.context.view_layer` before calling `mode_set`:
```python
core.ensure_object_mode()
for o in bpy.context.view_layer.objects:
    o.select_set(False)
ob.select_set(True)
bpy.context.view_layer.objects.active = ob
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
# ... UV / mesh ops ...
bpy.ops.object.mode_set(mode="OBJECT")
ob.select_set(False)
```

---

## 5. Cloud-Synced Folders (`OneDrive` / `Dropbox`) Locking `OpenImageIO` Writes & Power-Loss Corruption
When Cycles writes several high-res PNGs rapidly into a OneDrive-synced folder, OneDrive's background indexer briefly locks newly created files, causing Blender's `OpenImageIO` saver to throw `Could not open file`. In addition, bare `shutil.copy2` writes can leave zero-filled (`0x00`) corrupted files if power is cut before the OS NTFS cache flushes.
- **Fix:** Always render/save into `tempfile.gettempdir()` first, stage to a sibling temp file, call `os.fsync()`, and atomically replace via `os.replace()` inside a 6-attempt `PermissionError` retry loop (`vflib.bake.render_still_safe` & `vflib.bake.save_png_8bit`).

---

## 6. Freed StructRNA References When Clearing Studio Collections
`vflib.core.clear_collection(studio_col)` automatically removes zero-user datablocks (`Light`, `Camera`, `Mesh`). Calling `bpy.data.lights.remove(light_data)` afterward raises `ReferenceError: StructRNA of type AreaLight has been removed`. Let `clear_collection` clean up datablocks on its own.

---

## 7. Hybrid GPU + All-Core CPU Power Spikes (`d.use = True`) & CPU OIDN Denoising Spikes
On high-core-count workstations (e.g. 16-core/32-thread Ryzen 9 + RTX GPU), two silent Cycles defaults cause simultaneous GPU + all-core CPU transient spikes during `vforge bake`:
1. **Never loop `for d in prefs.devices: d.use = True`:** That activates **both** the GPU (`OPTIX`/`CUDA`) and all CPU cores simultaneously! Always filter strictly to GPU-only:
   ```python
   for d in prefs.devices:
       d.use = (d.type == dev_type)
   ```
2. **Never leave default CPU `OPENIMAGEDENOISE` with `AUTO` threads:** Blender 5.2/5.3 defaults `sc.cycles.denoiser = "OPENIMAGEDENOISE"` with `denoising_use_gpu = False` and `threads_mode = "AUTO"`, firing an all-core AVX2 CPU spike right on top of a hot GPU pass!
- **Fix (Built Automatically into `vflib.bake.enable_cycles_gpu`, `engine/blender/safe_bake_runner.py`, `vforge run` & `vforge bake`):**
  - **NEVER invoke raw `blender.exe` / `blender -b` directly** for custom close-ups or renders — always launch custom `.blend` / render scripts with **`vforge run <script.py> [--blend <scene.blend>] [-- <args...>]`** (or `vforge bake` / `vforge qa`).
  - Strictly GPU-only device selection (`d.use = (d.type == dev_type)`).
  - GPU denoising (`sc.cycles.denoiser = "OPTIX"` on OptiX GPUs, or `denoising_use_gpu = True` on CUDA/HIP/ONEAPI/Metal).
  - Fixed CPU thread cap (`sc.render.threads_mode = "FIXED"`, `-t 8` / `VELUM_BLENDER_THREADS=8`, plus `OMP`/`TBB`/`OPENBLAS`/`MKL_NUM_THREADS=8`) and Windows `BELOW_NORMAL_PRIORITY_CLASS`.
  - Safe tile size (`sc.cycles.use_auto_tile = True`, `tile_size = 512`) + deduplicated `1.0 s` GC + thermal cooldown (`VELUM_BAKE_COOLDOWN=1.0`) between heavy Cycles passes.
  - Runtime operator interception via `engine/blender/safe_bake_runner.py` on `bpy.ops.object.bake` and `bpy.ops.render.render`, guaranteeing even legacy or AI-generated bake scripts cannot re-enable CPU hybrid rendering or skip cooldowns in headless `-b` mode.
  - Crash-safe (`fsync`'d) cross-process sequential GPU lock (`~/.velum-forge/gpu_bake.lock`) so concurrent bakes never overlap, plus `--factory-startup` by default in headless batch jobs (opt in with `--user-addons`).

---

## 8. `TEX_SKY` Node (`aerosol_density` vs. `dust_density` in Blender 5.3)
In Blender 5.3, `ShaderNodeTexSky` (Nishita sky) replaced `dust_density` with `aerosol_density`. Direct assignment raises `AttributeError`.
- **Fix:** Guard every sky-node attribute write:
```python
if hasattr(sky, "aerosol_density"):
    sky.aerosol_density = 0.28
elif hasattr(sky, "dust_density"):
    sky.dust_density = 0.28
```

---

## 9. UV Clamp-Before-Nudge Ordering (Edge Collapse Bug)
If you nudge degenerate UV triangles (`abs(area_2d) < 1e-10`) **before** clamping UVs inside `[0.001, 0.999]`, boundary-hugging triangles near `u=0` or `u=1` get clamped *after* nudging and collapse back onto the edge line.
- **Fix:** Always clamp every UV vertex inside `[0.001, 0.999]` **first**, then detect near-zero-area UV faces and apply a `0.00015` separation offset (`vflib.bake.reweld_and_clamp_uvs`).

---

## 10. Cycles `ShaderNodeWireframe` Auto-Triangulates Quads
Cycles/EEVEE `ShaderNodeWireframe` tessellates every quad into diagonal triangles at render time, making clean quad topology look triangulated in shader renders.
- **Fix:** To prove clean quad loops visually (`vflib.integrity.verify_quad_flow` / `render_quad_flow_proof`), run `tris_convert_to_quads` on a duplicate verification object and render it with a **`WIREFRAME` modifier** (never `ShaderNodeWireframe`).

---

## 11. `runpy.run_path` Raises `SystemExit(0)` on Build Scripts
Modular build scripts ending with `if __name__ == "__main__": raise SystemExit(main())` raise `SystemExit(0)` when loaded inside headless QA harnesses via `runpy.run_path(..., run_name="__main__")`.
- **Fix:** Catch `SystemExit` in `qa_pipeline.py` and treat `exc.code in (0, None)` as normal completion.

---

## 12. Sky-Glare Matte Canvas Washout & Helper Fill Light Glass Discs
Under high-altitude Nishita sunlight, Blender's default `Specular IOR Level = 0.5` turns striped awning/umbrella cotton fabrics milky white. Meanwhile, invisible studio helper `AREA` fill lights (`VF_IntFill`) appear as bright circular discs in storefront glass and picture frames.
- **Fix:** Set `Specular IOR Level` to `0.06–0.08` (`Roughness >= 0.80`) on matte canvas/linen fabrics, and set `light_obj.visible_glossy = False` on helper fill lights.

---

## 13. Instance-Safe `Z = 0` Grounding (`users > 1` Linked Meshes)
Looping over objects and translating `ob.data` vertices directly shifts a shared `Mesh` datablock `N` times (sending linked instances flying dozens of meters into the sky or underground).
- **Fix:** Use `vflib.geo.ground_objects_safe(objs)`: transform instanced objects via `ob.location.z` and translate any unique non-instanced `ob.data` at most once (tracked via `seen_mesh_ptrs`).

---

## 14. Non-Destructive Roblox Export Naming (`_src` Suffix Leak)
Renaming conflicting source objects to `<name>_src` inside `export_roblox()` without restoring them leaves permanent `_src` suffixes across Outliner collections when saving the `.blend`.
- **Fix:** Wrap export cleanup in `try ... finally` and restore every original source object name after writing `.fbx` / `.glb` / `.luau`.


---

## 15. True Ceiling Soffit Datums & Separate `*_Bulb` (`sc_role="neon"`) Light Objects
Floor slabs with lower drip moldings or architectural soffits drop the visible ceiling plane below `Z_F2_BOT` (e.g., `Z_CEILING_INT = Z_F2_BOT - 0.060`). Mounting pendant canopies or recessed downlights at `Z_F2_BOT` buries them upward inside the ceiling slab. Additionally, merging light bulbs into metal lamp housings prevents Roblox Studio from assigning `Enum.Material.Neon` to bulbs independently of PBR `SurfaceAppearance`.
- **Fix:** Anchor every ceiling/soffit light strictly flush at `Z_CEILING_INT` (`max_z <= Z_CEILING_INT`, `0.000 m` upward penetration), split EVERY glowing bulb/LED/candle flame into its own separate mesh object (`<Fixture>_Bulb_01`, `sc_role="neon"`, `vf_is_bulb=True`), exclude `sc_role == "neon"` objects from PBR texture baking, and export them with `role="neon"` (`material="Neon"`).

---

## 16. Cycles `DIFFUSE` Bake Darkens Metallic Surfaces (`BaseColor * (1 - Metallic)`)
In Cycles, `bpy.ops.object.bake(type="DIFFUSE")` with `use_pass_color = True` outputs **`BaseColor * (1.0 - Metallic)`**. On metallic surfaces (`Metallic = 0.4–0.9`, e.g., cast aluminum plaques, machined silver borders, bronze tablets, brushed steel), `DIFFUSE` baking crushes `BaseColor` near black and collapses luminance variance!
- **Fix:** When baking PBR `BaseColor` for materials with `Metallic > 0.0`, temporarily route the pure un-attenuated `BaseColor` node into an `Emission` shader and bake via `type="EMIT"` instead of `DIFFUSE` (then restore the `Principled BSDF` link before `NORMAL`/`ROUGHNESS`/`AO` passes).

---

## 17. Blender 5.3 `ShaderNodeTexSky.sky_type`: `"NISHITA"` Removed
In Blender 5.3+, `sky.sky_type = "NISHITA"` raises `TypeError: enum "NISHITA" not found in ('SINGLE_SCATTERING', 'MULTIPLE_SCATTERING', 'PREETHAM', 'HOSEK_WILKIE')`.
- **Fix:** Use `sky.sky_type = "MULTIPLE_SCATTERING"` (physical Nishita-successor sky in Blender 5.3+) or guard with `if "NISHITA" in sky.bl_rna.properties["sky_type"].enum_items` when supporting both 5.2 and 5.3.

---

## 18. Actual-Workspace Color Verification (`BLENDER_EEVEE` + `Khronos PBR Neutral` + Material Preview HDRI) & Roblox `< 20k`-Tri 3D Font Budget
Verifying an in-place retextured object inside a fabricated bright Cycles sky temp scene hides severe color/metallic dark-out when viewed in the source `.blend`'s actual workspace (`BLENDER_EEVEE` + `Khronos PBR Neutral` + Material Preview `studio_light` HDRI like `city.exr`, calibrated to match Roblox Studio — where high `Metallic >= 0.4` on flat vertical borders/letters reflects dark studio horizon and turns bright silver dark gray!). Meanwhile, beveled high-resolution Blender `FONT` paragraphs easily explode to `300,000+` triangles (violating Roblox's `20,000`-tri MeshPart limit) and clip into the plaque face if centered improperly.
- **Fix:**
  1. Always verify colors inside the source `.blend`'s ACTUAL scene (`engine`, `view_transform`, `look`, `exposure`, and active Layout viewport `studio_light` HDRI when `world is None`), and keep painted enamel / light-silver front faces low-metallic (`0.02–0.08`) when targeting Roblox Studio / EEVEE parity.
  2. For 3D Blender `FONT` text, strictly enforce `bevel_depth = 0.0`, `bevel_resolution = 0`, `resolution_u = 2`, `render_resolution_u = 0`, exact flush Z seating (`compute_flush_text_z`: `z_loc = z_face ± extrude`, `0.000 mm` clipping verified with a side-profile render), and split paragraph rows via `vflib.retexture.create_roblox_safe_3d_text_rows(...)` so EVERY `FONT` object stays strictly `< 20,000` tris.

---

## 19. Live Blender MCP EEVEE GPU Texture Reload & Viewport Capture (`gl_free` + `DRAW_WIN_SWAP`)
Calling `im.reload()` and `area.tag_redraw()` inside a live Blender 5.x MCP `execute_code` call does **not** flush EEVEE's cached GPU texture handles or force an immediate viewport swap — `bpy.ops.screen.screenshot_area` will capture the **stale pre-reload framebuffer** (or partially uploaded texture handles showing chrome/mirror artifacts).
- **Fix:** Always call `im.reload(); im.gl_free()` on reloaded `bpy.data.images`, pump `bpy.ops.wm.redraw_timer(type="DRAW_WIN_SWAP", iterations=2)` inside a `VIEW_3D` `temp_override`, and use `bpy.ops.render.opengl(write_still=True)` (restoring viewport camera/resolution/overlays in `try`/`finally`) when capturing live multi-angle verification renders. `vflib.retexture.build_mcp_live_reload_snippet(..., mode="reload_images")` now embeds `im.gl_free()` + `DRAW_WIN_SWAP` automatically.

---

## 20. Dual Blender MCP Socket Protocols on `127.0.0.1:9876` (`ahujasid` vs `lab_blender_org.mcp`)
Two popular Blender 5.x MCP add-ons both default to `127.0.0.1:9876` with incompatible wire framing:
- **`ahujasid/blender-mcp`** (`scripts/addons/blender_mcp.py`): expects raw JSON (`{"type": "ping"}`, **NO trailing `\0`**) and replies with raw JSON **without closing the socket or appending `\n`** (sending `\0` triggers silent `JSONDecodeError`; waiting for `\n` or EOF hangs until socket timeout).
- **Official Blender Lab `lab_blender_org.mcp`** (`extensions/lab_blender_org/mcp`): expects **null-byte `\0`-delimited** `{"type": "execute", "code": "...", "strict_json": false}\0` and closes after sending `\0`-delimited JSON.
- **Fix:** Bridge scripts connecting to `127.0.0.1:9876` should parse raw JSON incrementally on receive (returning as soon as `json.loads` succeeds without waiting for `\n`/EOF), support fallback to `\0`-delimited `lab_blender_org.mcp`, and hot-reload their worker module on `mtime` changes so Antigravity 2.0's long-lived stdio host never runs stale code.

---

## 21. Zero-Stretch UV Anisotropy (`<= 2.2×`), Back-Face Texel Balance & Unified Cast-Frame Continuity
Unrolling a long thin perimeter rim (e.g., `4.0 m × 22 mm`) or recessed step wall (`6.0 m × 6 mm`) into a single tall ribbon produces **`25×–148×` anisotropic UV stretch** (ugly vertical streaks & barcode stripes on close-up). Meanwhile, cramming a full-size back panel (`0.87 m²`) into a tiny UV corner starves it by `40×` relative to the front, and painting cast-metal frame side walls pitch black breaks physical continuity with the raised frame.
- **Fix:**
  1. Unwrap thin side/rim strips via `vflib.retexture.unwrap_side_strip_isotropic(...)` (multi-row `1:1` meter strips) and enforce **`audit_uv_anisotropic_stretch(..., max_stretch_ratio=2.2)`**.
  2. Enforce **`audit_region_texel_density_balance(..., max_density_ratio=2.5)`** so major secondary surfaces (e.g., back panels) match front resolution (`2048×2048` atlas).
  3. Keep raised border faces, outer perimeter rim, and frame step walls in the **same unified physical material** (never fake-paint side returns pitch black unless the real reference explicitly has dark painted returns!).

---

## 22. EEVEE 8-Bit `Displacement` Staircase Teeth & Contour Rings, Isolated Material UV Boxes & Roblox-Native 1K (2x-SSAA) Multi-Band Noise
Wiring an 8-bit `Displacement.png` into `ShaderNodeDisplacement -> Material Output.Displacement` alongside a `Normal Map` causes **Blender EEVEE** to compute screen-space `dFdx`/`dFdy` bump derivatives on 256 quantized height levels — producing ugly contour-ring banding AND massive 3D staircase teeth along any curved boundary where two materials/elevations touch in UV space (e.g., raised flange touching a recessed back panel, or raised medallion ring touching a recessed channel). Meanwhile, upsampling coarse noise grids via `Image.resize()` leaves visible square pixelation blocks at 1-inch macro zoom, and assigning a different `UV/m` scale or albedo to recessed channels makes them look mismatched from the main field.
- **Fix:**
  1. Leave `wire_substance_pbr_material(..., connect_displacement=False)` (default) for EEVEE & Roblox Studio targets so pure tangent-space `NormalMap` drives all surface micro-relief (ZERO 8-bit contour rings, ZERO staircase teeth; keep `Displacement.png` & 16-bit `Height.png` on disk for Cycles/Substance).
  2. Separate every distinct material/elevation into its **own isolated UV box** (`>= 0.008` UV gap, verified by `vflib.retexture.audit_uv_material_island_isolation`), and fill each padded box seamlessly with **ZERO 1-bit curved polygon mask cutoffs** so GPU hardware geometry edges slice every curve cleanly.
  3. Synthesize micro-grain via **2×-SSAA native multi-band Gaussian noise downsampled cleanly with Lanczos to Roblox-native `1024×1024` (1K)** (ZERO coarse-grid `resize()` upsampling, ZERO unnecessary 4K bloat on single props; pack uniform trim/frame swatches compactly so hero front & back panels maximize 1K texel density), and enforce **identical `UV/m` scale, color, roughness, and grain** across matching physical surfaces (e.g. medallion channel vs outer pebbled field).

---

## 23. Blender `TextCurve.align_x = "FLUSH"` Destroys Character Spacing (Use `align_x = "LEFT"` + Word-Only `body_format[i].kerning`)
Blender's `TextCurve.align_x = "FLUSH"` stretches **character spacing (`space_character`) between every letter** to fill `text_boxes[0].width` (producing `E M M E T T   E .` on justified rows while short final lines with `align_x = "LEFT"` stay tightly kerned), and Blender's `align_x = "JUSTIFY"` ignores lines terminated by explicit `\n` breaks.
- **Fix:** **NEVER use `align_x = "FLUSH"`** on multi-line 3D plaque/signage paragraphs. Always set `align_x = "LEFT"` with identical `size`, `scale.x`, `space_character` (`~1.00–1.02`), and natural `space_word` (`~1.20–1.30`, NEVER cramped `< 0.95` or cavernous `2.0`), and justify full lines strictly via **clamped** inter-word spacing (`vflib.retexture.justify_text_lines_word_only(..., min_word_ratio=0.92, max_word_ratio=1.35)` — preventing `5×` word rivers on short lines and cramped spaces on long lines!) + `vflib.retexture.audit_3d_text_spacing_consistency(...)`.

---

## 24. Double-Gamma Encoding on `retexture.save_png_atomic(..., is_srgb=True)` & Disconnected Stacked Architectural Boxes
Two subtle bugs produce washed-out textures and broken wireframe corners:
1. **`save_png_atomic(..., is_srgb=True)` ALREADY calls `lin_arr_to_srgb()` internally!** Passing an already sRGB-encoded array with `is_srgb=True` double-gamma-encodes `BaseColor` (turning charcoal steel mid-grey and RAL 3020 crimson red pastel salmon). Pass **scene-linear** `[0..1]` arrays when `is_srgb=True`, or pass `is_srgb=False` if the array is already in sRGB!
2. **Ad-hoc `add_box_bm` / `add_lofted_prism_bm` stacked bars** on custom portal hoods, storefronts, thresholds, canopies, or hinged door leaves leave `10–26` loose disconnected islands and hundreds of non-adjacent BVH self-intersections / internal hidden faces visible in wireframe/Edit Mode.
- **Fix:** Build orthogonal frames/storefronts/door leaves via `vflib.arch._emit_cell_grid_bmesh`, curved/sloped portal hoods via **`vflib.arch.build_mitered_u_arch_surround_bmesh`**, multi-height thresholds via **`vflib.arch.build_quad_extruded_threshold_bmesh`**, and smooth 16-segment round door hardware via **`vflib.arch.extrude_quad_pad_pull_handle_bmesh` / `extrude_quad_pad_hinge_bmesh`** (NEVER downgrade round handles/hinges to 4-sided cubes; keep exposed `MITER_ARC` bevels while leaving hidden contact pockets crisp `90°`!). Reserve `vflib.arch.weld_mesh_islands_manifold(ob, keep_quads=True)` strictly for genuinely non-grid intersections, and pass **`vflib.integrity.audit_monolithic_welding(objs)`** (`monolithic-weld-audit`) / **`vflib.retexture.audit_in_place_added_meshes(objs)`**.

---

## 25. Universal Zero-Gap Exact Vertex Snapping (`seam-gap-audit`) & Axis-Locked Datum Planarity (`datum-planarity-audit`)
Backing mating static parts apart by `0.2–0.5 mm` to avoid raw `BVHTree.overlap` hits creates visible bright hairline sky cracks in Blender/Roblox/Unreal across buildings, vehicles, props, and UGC accessories. Conversely, running **unconstrained 3D `BVHTree.find_nearest` + `inset_embed`** on a shared floor/wall corner grabs the target's orthogonal bottom cap (`n = (0, 0, -1)`) or rear cap (`n = (-1, 0, 0)`) and lifts flat bottom vertices `+0.5 mm` off the floor, turning a flat threshold underside into a visibly sloped ramp!
- **Fix:**
  1. Always snap mating vertices/edges/faces to **EXACT `0.0000 mm` coincidence** using shared datums or **`vflib.arch.snap_boundary_vertices_to_mesh_surface(bm, target_ob, ..., snap_axis="Y", lock_axes=("X", "Z"), min_normal_dot=0.5)`**. Passing `snap_axis` / `lock_axes` automatically strips orthogonal cap faces from the target BVH, intersects strictly along the snap line (exact ray-cast + analytic line-plane fallback on shared boundary edges like `Z = Z_FLOOR`), keeps locked datum axes bit-exact (`0.0000 mm` drift!), and restricts any optional `inset_embed` strictly along `snap_axis` (never lifting flat undersides or tilting vertical ends!). When coplanar resting bottoms meet (e.g. threshold + portal hood both at `Z = Z_FLOOR`), use `inset_embed = 0.0` to eliminate BOTH underside slope AND underside Z-fighting!
  2. `qa_check.py` and `retexture.audit_in_place_added_meshes` enforce **`seam-gap-audit`** (`vflib.integrity.audit_assembly_seam_gaps`: rejects unintended `0.08–15 mm` air gaps across ALL categories), **`datum-planarity-audit`** (`vflib.integrity.audit_datum_planarity_and_coplanar_seams`: rejects unintentionally sloped/warped flat resting bottoms `> 0.15 mm` or twisted bottom quads `> 0.08 mm`), and true 3D volumetric **`audit_pairwise_inter_object_clipping`** (`> 8 mm`) so exact `0.0000 mm` coplanar contact and minor `<= 4 mm` flush tuck PASS cleanly!

---

## 26. EEVEE Zone-ID Edge Aliasing (`ShaderNodeAttribute("vf_zone_id")` & `filter_size=0.01`)
Rendering integer face attributes (`vf_zone_id` on `FACE`/`INT`, plus object IDs encoded in `G + 256*B`) through a `BLENDER_EEVEE` Emission shader with Blender's default `sc.render.filter_size = 1.5`, `dither_intensity > 0.0`, or multi-sample TAA blends neighboring integer zone/object IDs across silhouette and seam pixels — producing phantom zone IDs and corrupting `extract_region_masks_from_zone_map` and closed-loop PBR region masking.
- **Fix:** Inside `vflib.ref_audit.render_model_zone_id_map`, **ALWAYS** set `sc.render.filter_size = 0.01`, `sc.render.dither_intensity = 0.0`, `sc.eevee.taa_render_samples = 1`, `sc.view_settings.view_transform = "Raw"`, `sc.view_settings.look = "None"`, and `sc.render.film_transparent = True`, encode `R = zone_id (0..255)`, `G = obj_id & 0xFF`, `B = (obj_id >> 8) & 0x7F` (up to `32,767` objects), and decode masks strictly on opaque pixels (`alpha == 255`), restoring every scene/material override inside `try...finally`.

---

## 27. Blender 5.3 `mat.use_nodes` Deprecation Guard
In Blender 5.3+, `Material.use_nodes` is enabled by default and assigning `mat.use_nodes = True` unconditionally triggers deprecation warnings (scheduled for removal in upcoming releases).
- **Fix:** Always guard material node-tree setup with `if getattr(mat, "node_tree", None) is None: mat.use_nodes = True` before reading `mat.node_tree` (enforced across `vflib.mats.apply_pbr_calibration`, `vflib.ref_audit`, and all v3.0 calibration/zone shaders).

---

## 28. `safe_bake_runner.py` Lazy GPU Probe Under `VELUM_FAST_GEOMETRY_ONLY=1`
Eagerly invoking `prefs.addons["cycles"].preferences.get_devices()` at `safe_bake_runner.py` startup adds ~1.5 s of CUDA/OPTIX driver probe latency even on geometry-only Workbench/EEVEE runs (`vforge verify-ref --fast`), where Cycles never renders.
- **Fix:** When `VELUM_FAST_GEOMETRY_ONLY=1` is set (by `vforge verify-ref --fast`), `safe_bake_runner.py` defers `bake.enable_cycles_gpu()` into `_enforce_hardware_safe_cycles()` so it fires lazily ONLY if a scene switches to `sc.render.engine == "CYCLES"`. This eliminates the ~1.5 s startup tax on fast Workbench/EEVEE verification passes while keeping Cycles 100% GPU-only locked (`d.use = (d.type == dev_type)`, GPU denoiser, `FIXED <= 8` threads, `512px` tiles, sequential `gpu_bake.lock`).

---

## 29. Double-Sided Thin Architectural Glass `ShaderNodeFresnel` Backface TIR Pitch-Black Grazing Mirror
Using `ShaderNodeFresnel` to mix `Transparent BSDF` and `Glossy BSDF` on double-sided thin architectural glass slabs (stair balustrades, bar sneeze shields, speedgate glass wings, panoramic dome glazing) causes Blender 5.x Cycles to evaluate **`1 / IOR`** on exiting backfaces — hitting Total Internal Reflection (`Fac = 1.0`, pitch-black opaque mirror!) from grazing interior viewing angles.
- **Fix:** Never drive thin-slab architectural glass reflection with `ShaderNodeFresnel`. Use **`vflib.mats.build_architectural_glass_material(...)`**, which drives `MixShader(Transparent BSDF, Glossy BSDF)` with front/back-symmetric **`ShaderNodeLayerWeight` (`Facing`, `Blend=blend`)** strictly clamped via `ShaderNodeMath(MAXIMUM, min_reflect)` -> `ShaderNodeMath(MINIMUM, max_reflect)` plus **`ShaderNodeLightPath -> Is Shadow Ray`** bypass so exterior sunlight streams through windows cleanly and thin glass remains crystal-clear from every straight-on and grazing angle.

---

## 30. `wire_substance_pbr_material` Dict-Key Aliases & `strict=True` Guard + `isolate_collection_for_render` Backup-Overlay Fix
Two silent hazards occur when authoring or retexturing assets inside large multi-collection source `.blend` files (e.g. `Project Americas10.blend`):
1. Passing `ColorMap`/`MetalnessMap`/`RoughnessMap`/`NormalMap`/`Height` (or lowercase `color`/`albedo`/`metalness`) into `vflib.retexture.wire_substance_pbr_material` previously ignored non-`BaseColor`/`Metallic` keys silently and left a flat white `0.8` Principled BSDF!
2. Rendering headless Cycles verification stills in a multi-collection project where hidden/excluded backup collections (e.g. `BerlinTowerBk/Tower.002`) sit at the same world origin causes backup meshes with `hide_render=False` to ghost right over the newly built geometry!
- **Fix:**
  1. `vflib.retexture.wire_substance_pbr_material(..., strict=True)` now resolves all canonical dict-key aliases case-insensitively (`BaseColor`/`ColorMap`/`color`/`albedo`, `Metallic`/`MetalnessMap`/`metalness`, `Roughness`/`RoughnessMap`/`roughness`, `Normal`/`NormalMap`/`normal`, `Displacement`/`Height`/`HeightMap`/`displacement`) and raises a clear `ValueError` listing unrecognized/missing keys whenever `tex_paths` is non-empty and `0` image sockets were linked.
  2. Always wrap headless verification renders inside **`with vflib.retexture.isolate_collection_for_render(target_col_or_name, scene=sc):`** so ONLY the target collection chain (and its descendants) renders while sibling/backup collections have `hide_render=True` temporarily, restoring 100% of every collection's original `exclude`/`hide_viewport`/`hide_render` flags on exit without mutating saved `.blend` visibility.

---

## 31. Blender 5.3 Smooth Rounded Shading (`EDGE_SPLIT -> WEIGHTED_NORMAL`), `export_apply=True`, QA Split-Edge Trap & Shattered Curved UV Tangents (v3.3)
Empirically verified on Blender 5.3.1: four subtle pitfalls create faceted hard edges, broken flat-cap normals, false QA topology errors, and checkerboard leather/upholstery faceting:
1. **Stamping `sharp_edge` (`e.smooth = False` / `set_sharp_from_angle`)** bakes destructive hard creases into curved furniture, upholstery, props, and beveled hard-surface assets — AND reversing the modifier stack (`WEIGHTED_NORMAL -> EDGE_SPLIT`) destroys flat-plane normals (`2.6 deg -> 45.4 deg` error on beveled caps!).
2. **Modifiers live on `Object`, NOT `Mesh` datablocks** — linked instances (`ob_dup = bpy.data.objects.new(name, proto.data)`) silently lose `EDGE_SPLIT` + `WEIGHTED_NORMAL` unless explicitly copied via `vflib.geo.copy_shading_modifiers(proto, inst)`.
3. **GLB/FBX Export & Topological QA Traps:** Exporting non-skinned meshes with `export_apply=False` strips `EDGE_SPLIT` + `WEIGHTED_NORMAL` normals (`47.2 deg` shading drift on roundtrip!). Conversely, evaluating a live `EDGE_SPLIT` modifier inside `bmesh.from_object(ob, dg)` splits edges into fake `boundary_edges`, `duplicate_verts`, and fragmented islands!
4. **Shattered Per-Face UV Seams on Curved Surfaces (`> 35%` smooth curved edges):** Assigning independent per-face box/planar UVs on curved leather/upholstery/wood (e.g. chair backs) rotates MikkTSpace tangents across every quad — turning any 2K NormalMap into faceted checkerboard shading even with 100% smooth vertex normals!
- **Fix:**
  1. Always finalize props, furniture, fixtures, weapons, and hard-surface parts with **`vflib.geo.apply_smooth_rounded_shading(ob, split_angle_deg=35.0, weighted_normal_weight=50, keep_sharp=False)`** (`45.0 deg` for curved upholstery/organic bevels): strips ALL `sharp_edge` marks, sets all polygons `Shade Smooth`, and appends **`VF_EdgeSplit` (`use_edge_angle=True, use_edge_sharp=False`) FIRST**, then **`VF_WeightedNormal` (`mode='FACE_AREA', weight=50, keep_sharp=False`) SECOND**.
  2. Propagate modifiers to linked instances via `vflib.geo.copy_shading_modifiers(src, dst)` (automatic in `quadflow.spawn_instance`). `vflib.export.export_animated_glb` defaults `export_apply=True` on non-skinned meshes (`False` on Armature-skinned meshes), while `qa_check._mesh_world` and `_integrity._common._world_bmesh` bypass/mute shading-only modifiers (`EDGE_SPLIT`, `WEIGHTED_NORMAL`) during topological manifold checks.
  3. Unwrap curved upholstery, wood shells, and cylindrical props with continuous cylindrical/parametric UVs (`<= 35%` internal UV-seam edges across smooth curved edges) and pass **`shading-modifier-hygiene-audit`** + **`first-try-craft-realism-audit`**.
