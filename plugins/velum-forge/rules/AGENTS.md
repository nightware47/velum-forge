# Velum Forge 3D Asset Engineering Rules

Whenever creating, refining, baking, optimizing, or exporting 3D models (`.blend`, `.glb`, `.fbx`, `.step`, `build123d`, or `bpy` scripts), follow the **Velum Forge 6-Gate Standard**:

1. **Activate the Relevant Velum Forge Skill First**:
   - Read `velum-3d-workflow` for any end-to-end 3D asset request (Mandatory Pre-Build Grill-Me Interview, 4 Opt-In Toggles, Detail Tiers, `--profile game` vs `--profile roblox`).
   - Read `velum-architecture-environments` for buildings, restaurants, garages/shops, interiors, welded hard-surface walls (`vflib.arch`), usable hinged & animated sectional bay doors (`vflib.doors`), hospitality furniture, signage, and opt-in streetscapes/botanicals.
   - Read `velum-cad-brep` for tier-calibrated mechanical/hard-surface hardware (`build123d` B-Rep CAD via `cad_bridge.py` with `detail_tier`) — never use B-Rep Delaunay tessellation where `FIXED` quad-flow (`Alt+J` / SubD / `UNSUBDIV`) is required.
   - Read `velum-organic-species` for creatures, fish, animals, or organic characters.
   - Read `velum-pbr-bake-lods` whenever baking procedural shaders to dedicated `2048x2048` per-set PBR textures (1 primary finish + `LOD0` by default) or generating opt-in `--variants` / `--lods`.

2. **Mandatory Pre-Build Grill-Me Interview & Four Opt-In Toggles (ALL Default = OFF)**:
   - **Pre-Build Grill-Me Interview:** Before writing geometry code for any building or complex asset, concisely interview the user about anything unclear: architectural style/materials, interior rooms/layout, usable hinged doors & animated sectional bay doors, Detail Tier (`low` / `standard` / `high` / `ultra`, optional `detail_overrides`, `--high-poly`), and opt-in site/pipeline features.
   - **Reference-Photo Ask-User Policy:** Whenever reference photos are provided and the user did not explicitly mention them, you MUST ask whether to add **Botanics**, **Roads**, and **Variants** (keep **LODs** strictly OFF unless requested or toggled ON).
   - **Four Opt-In Toggles (ALL default = `False` unless toggled ON or explicitly named in the user prompt):**
     - `include_botanics` (`--botanics`) — default OFF (zero trees, palms, planters, hedges, vines, or flowers).
     - `include_roads` (`--roads`) — default OFF (building walls sit **flush at `Z = 0.0000 m`** with **ZERO road, curb, sidewalk, apron, streetlamp, or hydrant**!).
     - `generate_lods` (`--lods`) — default OFF *(compute-heavy: skip `LOD1`–`LOD3` decimation, `lods/*.glb`, and `lod_comparison_sheet.png`; export `LOD0` only)*.
     - `generate_variants` (`--variants`) — default OFF *(token/compute-heavy: bake **1 primary finish only**, `variants_count: 1`, skip alternate palettes and `variants_lineup.png`)*.

3. **Perspective-First Reference Matching & Opt-In Web Research (`--ref-url`, `--web-research`)**:
   - Never force orthographic blueprint planes or ortho grids onto real-world perspective photos (Street View, 3/4 shots, close-ups, aerials).
   - For **perspective photos**, mount matched Blender perspective cameras (`vflib.refs.load_references()` or `refs.add_perspective_ref_camera()` with matching `lens_mm`) so `vforge qa` renders multi-angle side-by-side `ref_comparison.png` pairs.
   - Use `1:1 m` orthographic planes and `--ortho-grid` **only** on true orthographic blueprints (`ortho_side`, `ortho_front`, `ortho_back`, `ortho_top`).
   - When `--ref-url` or `--web-research` is enabled, verify real dimensions, awnings, signage, rooftop details, and interiors online before modeling and stage angles via `vforge add-ref`.

4. **Real-World Scale, Datum Grounding, Linked Instancing & Strict Part Separation**:
   - Model strictly in **meters** (`1 unit = 1.0 m`, `+Y` forward, `+Z = Up`, `scale = (1, 1, 1)`). When `include_roads=False`, rest building walls flush at `Z = 0.0000 m` with ZERO apron/road/curb/streetlamp/hydrant; when `include_roads=True`, anchor to explicit datums (`Z_ROAD`, `Z_SW`, `Z_FLOOR_INT`, `Z_CEILING_INT`).
   - Keep repeating props as **linked `Mesh` instances** (`vf_asset_set`, `vf_instanced = True`), translate elevations safely via `vflib.geo.ground_objects_safe`, and **split `> 20k`-tri merged objects into separate linked instances or sub-parts FIRST** before lowering polygon detail.
   - **NEVER merge movable furniture or swinging door leaves into structural wall/window meshes.**
   - **Separate Emissive Bulb Object (`sc_role="neon"`) & Zero Ceiling/Wall Clipping on EVERY Light/Lamp:** Keep every glowing bulb/LED lens/flame as its own separate mesh object (`<Fixture>_Bulb`, `sc_role = "neon"`, `vf_is_bulb = True`, auto-excluded from PBR baking) with canopies/backplates flush (`+0.000 m`) against `Z_CEILING_INT` or wall face (`audit_lighting_fixtures`).

5. **Hard-Surface Welded Architecture (`vflib.arch`), Usable/Bendable Doors (`vflib.doors`) & Sculpted Furniture**:
   - **ZERO Box-Stacking `±4 mm` Staggers:** Build monolithic welded $G^1$ tangent-filleted walls and stepped parapets with welded risers via `vflib.arch.Footprint2D` + `WallShellBuilder` (mandatory `OpeningRecord` real through-wall cutouts — **NEVER paste "backdoors that go nowhere" onto solid walls!**), footprint-clipped single roof/floor/ceiling slabs (`Footprint2D.extrude_slab` — zero corner poke-throughs!), continuous mitered trim/eyebrow/coping sweeps (`sweep_profile_along_path`), flush welded pierced masonry screens (`add_breeze_block_screen` — zero checkerboard depth stagger!), RMF tubes (`vflib.quadflow.add_spline_tube` with Centripetal Catmull-Rom + Wang 2008 RMF + outward winding + cylindrical UVs), zero-clipping `build_streetlight_fixture` (when `--roads` is ON), and `finalize_hard_surface` (`BEVEL` `MITER_ARC` + `set_sharp_from_angle` + `WEIGHTED_NORMAL`).
   - **Usable Hinged & Bendable Sectional Bay Doors (`vflib.doors`):** Every door MUST bind to a pierced `OpeningRecord`. Use `build_hinged_door_assembly` (separate pivot-at-hinge leaf objects, `3 mm` reveal, `3–4 mm` double-door gap + `12 mm` T-astragal, interior+exterior hardware, Blender 5.x Slotted Action + Roblox `HingeConstraint`/`SOCKET_Hinge_*`) and `build_sectional_bay_door` (analytical rigid-chord track kinematics + multi-panel Armature + separate skinned Frame & Glass meshes + Blender 5.x Slotted NLA `Open`/`Close` actions + Roblox `bay_doors` manifest metadata).
   - **Sculpted Furniture & Watertight Normals:** Use canonical CAD-locked `vflib.quadflow` furniture (`add_parisian_bistro_chair`, `add_parisian_bistro_table`, `add_swivel_barstool`, `add_lounge_armchair`, `add_channel_tufted_banquette`, `add_lofted_tube`), stepped `add_mitered_frame` art, locked barstool/footrail/chair joints, `audit_grounding_and_clearances`, positive per-island exact 3D signed volume (`ensure_positive_signed_volume` / `ensure_all_islands_outward`), wall thickness `>= 1.6 mm`, and `quad_method="FIXED"` (`>= 80%` `Alt+J`).

6. **Configurable Detail Tiers & Mandatory QA + Hard Detail-Consistency Error Gate (`0` Errors, `0` Warnings)**:
   - Calibrate BOTH `vflib` (`vflib.detail`) AND `build123d` (`cad_bridge.py`) to `--detail-tier low|standard|high|ultra` (`16 / 24 / 32 / 48` segs, default `standard`, optional `detail_overrides`), coexisting with `--high-poly --max-tris 0`.
   - Run `vforge qa <asset> --profile game --detail-tier <tier> --forward-axis +Y` (`--max-tris 300000`, or `--high-poly --max-tris 0`, or `--profile roblox`). `qa_check.py` enforces scale-normalized density `rho_norm = tris / area**0.75`, razor-edge ratio `R_razor`, curved-loop `N_eff`, PCA/OBB boxiness, cross-asset spread (`P90/P10`), intra-mesh CAD/crude island mixing, plus `audit_wall_continuity`, `audit_door_openings`, `audit_sectional_doors`, and `audit_pipe_and_lamp_joints` as **HARD QA ERRORS**.
   - **Visually inspect** `contact_sheet_material.png`, `contact_sheet_diagnostic.png`, multi-angle `ref_comparison.png`, AND close-up macro views (door/bay joints, parapet miters, furniture/bar joints, light mounts/bulbs, window reveals) before declaring geometry complete.

7. **Optional Iterative Critic & Strict Always-10/10 Rating Loop (`review_loop.enabled` / when requested)**:
   - When enabled, snapshot each pass (`--snapshot-iteration`), compare every render against all reference photos + `qa_report.json`, and log an honest **Iteration N Review — Honest Rating: X.X / 10** via `vforge review log` (no grade inflation, automatic QA/defect caps). **NEVER stop, approve, or proceed to Stage 5 below `10.0 / 10`** (`0` QA errors/warnings, `0` unresolved defects). Respect active opt-in toggles (never add botanics/roads/LODs/variants when OFF).

8. **Cycles GPU Dedicated `2048x2048` Per-Set PBR Baking & Clean Export (Opt-In Variants & LODs)**:
   - Bake each `vf_asset_set` onto its own `2048x2048` (2K) 6-map atlas (`Color` `sRGB` + `Normal`, `Roughness`, `Metalness`, `AO`, `ORM` `Non-Color`) with `isolate_for_ao=True`, `GraphicUV` preservation, clamp-before-nudge UVs, atomic writes, and strictly GPU-only `vflib.bake.enable_cycles_gpu(sc)`.
   - By default bake **1 primary finish only** and export clean `LOD0` (with `export_animations=True`, `bay_doors`, `hinges`, and `TEXTURE_SETS` in `.studio_setup.luau`, restoring all `_src` Outliner names). Only generate 4 alternate finishes (`variants_lineup.png`) when `--variants` is ON, and only generate instance-aware `LOD1`–`LOD3` (`lod_comparison_sheet.png`) when `--lods` is ON.
