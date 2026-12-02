# Velum Forge — AI Agent 3D Engineering Playbook

This playbook teaches any AI coding/3D agent (**Google Antigravity**, **Claude Code**, **OpenAI Codex**, **Cursor**) how to produce studio-grade, zero-clipping, Cycles-baked 3D assets indistinguishable from hand-crafted AAA / Roblox flagship production work.

---

## 1. Why Naive AI 3D Scripts Fail (And How Velum Forge Solves Each Failure)

| Common AI 3D Failure | Root Cause | Velum Forge Solution |
| :--- | :--- | :--- |
| **Wasted compute on unwanted roads, trees, variants, or LODs** | Silently adding streetscapes, botanicals, 4 variants, or LOD1–LOD3 even when the user never requested them | **Mandatory Pre-Build Grill-Me Interview** + **4 Opt-In Toggles (ALL default OFF)**: `include_botanics`, `include_roads` (flush `Z = 0.0000 m` building walls with ZERO apron/road/curb/streetlamp/hydrant when OFF), `generate_lods`, `generate_variants`. When reference photos exist without explicit mention, ALWAYS ask about Botanics, Roads, and Variants (keep LODs OFF unless asked/toggled). |
| **Box-stacking `±4 mm` wall staggers, open parapet gaps & slab poke-throughs** | Stacking disconnected wall boxes with `±4 mm` offsets to dodge z-fighting, leaving unclosed parapet steps or rectangular slabs poking past curved corners | **`vflib.arch.Footprint2D` + `WallShellBuilder` + `sweep_profile_along_path` + `add_breeze_block_screen`**: monolithic welded $G^1$ tangent-filleted shells, welded parapet risers, single footprint-clipped roof/floor/ceiling slabs, continuous mitered moldings, flush welded breeze-block screens, and `finalize_hard_surface`. |
| **"Backdoors that go nowhere", 40 mm door gaps & static merged bay doors** | Pasting door slabs onto solid walls with zero cutout, merging swinging doors into glazing, or faking open garage doors as broken static blocks | Mandatory **`OpeningRecord`** cutouts on `WallShellBuilder` + **`vflib.doors.build_hinged_door_assembly`** (separate pivot-at-hinge leaves, `3 mm` reveal, `3–4 mm` double gap + `12 mm` T-astragal, Slotted Action + Roblox `HingeConstraint`) & **`build_sectional_bay_door`** (rigid-chord track kinematics + Armature + separate skinned Frame & Glass meshes + NLA `Open`/`Close` clips). |
| **500× CAD-vs-BMesh detail disparity (30k-tri bollard next to 2k-tri box lift)** | Tight OpenCascade deflection on small utility CAD props paired with crude cube/cylinder hero equipment | **Shared Detail Tiers (`vflib.detail` + `cad_bridge.py`)** (`low` 16 / `standard` 24 / `high` 32 / `ultra` 48 segs + `detail_overrides`) AND **HARD QA Detail-Consistency Error Gates** (`rho_norm`, `R_razor`, `N_eff`, PCA/OBB boxiness, `P90/P10` cross-asset spread, intra-mesh CAD/crude spread) in `qa_check.py`. |
| **Streetlight arms piercing pole backs or LED lenses & faceted tube elbows** | Uniform Catmull-Rom pinching 90° turns, inward tube winding, shattered smart-UVs, and uncollared arms stabbing through diffusers | Upgraded **`vflib.quadflow.add_spline_tube`** (Centripetal Catmull-Rom `α=0.5`, Wang 2008 RMF, outward winding, continuous cylindrical UVs) + **`vflib.arch.build_streetlight_fixture`** (cast mast collar + rear slip-fitter strictly outside LED diffuser) + `audit_pipe_and_lamp_joints`. |
| **Interior parts poking through curved hulls/bodies** | Extruding floors, bulkheads, lockers, or fin roots vertically/horizontally with fixed widths | Clamp coordinates analytically to the inner wall envelope + run a hard `BVHTree` overlap/raycast gate (`vflib.integrity`) that raises `RuntimeError` on any breach. |
| **Inverted red normals on forked/concave parts** | `bmesh.ops.recalc_face_normals` heuristic flips sign on thin V-boomerangs (e.g., scissor tail fins) | Compute exact 3D signed volume $\frac{1}{6}\sum v_0 \cdot (v_1 \times v_2)$ on every closed manifold and reverse faces if `< 0` (`ensure_positive_signed_volume`). |
| **Materials exporting blank grey to glTF / Roblox** | Procedural Blender nodes (`Noise`, `Voronoi`, `Wave`, `Bump`, `Mix`) are ignored by game exporters | Bake procedural shaders in Cycles GPU (`OPTIX`) onto a non-overlapping `2048x2048` UV atlas (`Color`, OpenGL `Normal`, `Roughness`, `Metalness`, `AO`, `ORM`) and wire `ShaderNodeTexImage` directly to `Principled BSDF`. |
| **Stair-stepped painted stripes & torn UV seams on opt-in LODs** | `uv.smart_project` merges coplanar faces across material borders; unconstrained `COLLAPSE` destroys UV seams | Split multi-material edges BEFORE `smart_project` + `pack_islands`, bake with `12–14 px` `EXTEND` margin, re-weld 3D vertices (`split_material_border_uv_islands`), and (when `--lods` is ON) lock `dec.delimit = {'UV', 'SEAM', 'SHARP'}` + planar `DISSOLVE`. |
| **Perspective photos broken by ortho blueprint grids** | Parking real Street View / 3/4 perspective photos onto flat ortho planes causes foreshortening & lens mismatch | Separate **`perspective`** references (matched `VF_RefCam_*` Blender perspective cameras with real `lens_mm`) from **`ortho_blueprint`** references (1:1m ortho planes + opt-in `--ortho-grid`). |
| **Boxy brick couches, stick balcony chairs, merged furniture & un-glowable lamps** | Using flat boxes for upholstery, merging seating into walls, or merging light bulbs into lamp housings | Use canonical **`vflib.quadflow`** furniture (`add_channel_tufted_banquette`, `add_lounge_armchair`, `add_parisian_bistro_chair`, `add_swivel_barstool`), never merge movable furniture into walls, and keep EVERY light bulb as a separate `sc_role="neon"` mesh (`audit_lighting_fixtures`). |
| **Premature "looks great" / grade-inflated single-pass slop** | Stopping after Iteration 1 despite geometry, seam, door, or detail-consistency flaws | Optional **Iterative Visual Critic & Strict Always-10/10 Loop (`vforge review`)**: archive snapshots, inspect mandatory macro close-up views, rate honestly (`0–10`, hard-capped on `qa_report.json` errors/warnings/defects), and NEVER stop below **`10.0 / 10`**! |

---

## 2. Step-by-Step Workflow for Any New Asset

### Step 0: Mandatory Pre-Build Grill-Me Interview & Opt-In Toggle Lock-In (BEFORE Modeling)
Before writing any geometry code for a building or complex asset:
1. **Interview/grill the user concisely** on anything ambiguous: architectural style & materials, interior rooms/layout, which openings need working hinged doors or animated bendable sectional bay doors, target **Detail Tier** (`low` 16 / `standard` 24 default / `high` 32 / `ultra` 48 + optional `detail_overrides`, and whether `--high-poly` uncapped is wanted).
2. **Reference-Photo Ask-User Policy:** If reference photos are provided and the user did not explicitly mention them, **ALWAYS ask** whether to add **Botanics** (`--botanics`), **Roads** (`--roads`), and **Variants** (`--variants`). Keep **LODs** (`--lods`) strictly OFF unless explicitly asked or toggled ON.
3. **Honor OFF-by-Default Toggles Strictly:**
   - `include_botanics=False`: zero trees, palms, planters, hedges, or flowers.
   - `include_roads=False`: building walls sit flush at `Z = 0.0000 m` with ZERO road, curb, sidewalk, apron, streetlamp, or hydrant.
   - `generate_lods=False`: skip `LOD1`–`LOD3` and `lod_comparison_sheet.png`; export crisp `LOD0` only.
   - `generate_variants=False`: bake 1 primary finish only (`variants_count: 1`), skip alternate palettes & `variants_lineup.png`.

### Step A: Research Real-World Dimensions, Location & Proportions First
Never invent proportions. Look up exact real-world measurements in **meters**:
- Naval vessels: Length Overall (`LOA`), Beam, Deadrise angles, Console eye height (`~1.45 m`), Wheel diameter (`0.38 m`).
- Wildlife / Fish: Total Length (`TL`), Body Depth % of `TL`, Width-to-Height compression ratio, Orbital eye position, Fin ray counts.
- Landmarks, Garages & Restaurants (**Opt-In Web & Street-View Research**, `--ref-url` / `--web-research`): When enabled, verify frontage/story heights, bay door dimensions, awnings, signage, rooftop HVAC/parapets, and interiors online — staging discovered photo angles via `vforge add-ref`.

### Step B: Build Tier-Calibrated Mechanical Sub-Parts in `build123d` (`engine/cad/`)
Run CAD hardware generation via `.venv` Python (`engine/cad/cad_bridge.py`) passing **`detail_tier=<tier>`** (`low|standard|high|ultra`) into `export_cad_part()` / `export_cad_assembly()` / `step_to_glb()`. This calibrates OpenCascade `(linear_deflection, angular_deflection)` and per-prop tri caps (`3.5k / 8k / 16k / 30k`) so CAD hardware matches BMesh prop fidelity and passes `qa_check.py`'s cross-asset spread gate cleanly.

### Step C: Build Welded Architecture (`vflib.arch`), Usable Doors (`vflib.doors`) & Quad-Flow Assets (`vflib`)
- Load the active detail spec via `vflib.detail.load_asset_detail_tier(THIS_DIR)` (or `resolve_detail_tier(...)`) and tag objects with `vf_detail_class`.
- **Architecture:** Use `Footprint2D`, `WallShellBuilder` (with mandatory `OpeningRecord` cutouts for every door, window, bay, and vent — zero solid-wall backdoors!), `Footprint2D.extrude_slab`, `sweep_profile_along_path`, `add_breeze_block_screen`, `build_streetlight_fixture` (only when `--roads` is ON), and `finalize_hard_surface`.
- **Doors:** Use `vflib.doors.build_hinged_door_assembly` for every hinged door and `vflib.doors.build_sectional_bay_door` for every overhead sectional bay door.
- **Scale & Instances:** Keep every Roblox `MeshPart` `< 20,000` tris (`--profile roblox`); use `--profile game --max-tris 300000` for standard architecture, or `--profile game --high-poly --max-tris 0` when High-Poly Uncapped Mode is toggled ON. Split `> 20k`-tri merged items into linked instances (`spawn_instance`) BEFORE lowering detail. Keep closed foil/leaf thickness `>= 1.6 mm` (`half_thickness >= 0.80 mm`). Note `qa_check.py` allows exact `0.000 m` flush floor-resting contact on distinct `vf_movable`/`vf_instanced` objects — no `-2.5 mm` sinking hacks needed!

### Step D: Pass the 10-View Visual, Macro Close-Up & Hard Detail-Consistency QA Gate (`0` Errors, `0` Warnings)
Run `vforge qa <build_script.py> --profile game --detail-tier <tier> --forward-axis +Y` (add `--high-poly --max-tris 0` when High-Poly Uncapped is ON; add `--ortho-grid` ONLY for orthographic blueprints; add `--snapshot-iteration` when Iterative Review mode is enabled).
`qa_check.py` runs **HARD ERROR** checks on detail density (`rho_norm`), razor-edge ratio (`R_razor`), curved-loop `N_eff`, PCA/OBB boxiness, cross-asset `P90/P10` spread, intra-mesh CAD/crude spread, `audit_wall_continuity`, `audit_door_openings`, `audit_sectional_doors`, `audit_pipe_and_lamp_joints`, and `audit_lighting_fixtures`.
**Never trust exit code `0` alone** — visually inspect `contact_sheet_material.png`, `contact_sheet_diagnostic.png`, multi-angle `ref_comparison.png`, AND close-up macro views (door/bay joints, parapet miters, furniture/equipment detail, light mounts/bulbs) via `read_file`!

### Step D2 (Optional): Iterative Visual Critic & Strict Always-10/10 Loop (`vforge review`)
When `review_loop.enabled` is turned ON in `asset_spec.json` (`--iterate`, `--rate-to-10`, `vforge review config <dir> --enable`, or Studio UI):
1. Compare all matched perspective / QA / macro renders against every reference photo + `qa_report.json`.
2. Write an honest **Iteration N Review — Honest Rating: X.X / 10** calling out specific defects by category (no grade inflation, never rush or fake scores, respect active opt-in toggles!).
3. Log via `vforge review log <dir> --score <X.X> --summary "..." --strength "..." --defect "Category|severity|Description|Fix"`.
4. Fix every defect and **NEVER stop, approve, or proceed to Stage 5 below `10.0 / 10`** (`0` unresolved defects, `0` QA errors/warnings).

### Step E: Bake Dedicated `2048x2048` Per-Set Cycles GPU PBR Atlases & Clean Export (Opt-In Variants & LODs)
Run `vforge bake <bake_lod_variants.py>` (routed through `safe_bake_runner.py` GPU-only guard + `isolate_for_ao=True` + Dual-UV `GraphicUV` + `preserve_uvs=True` for cylindrical RMF tubes):
- **Default (`generate_variants=False`, `generate_lods=False`):** Bakes **1 primary finish** (`variants_count: 1`) + exports clean **`LOD0`** (including `export_animations=True` for skinned bay doors + `bay_doors` / `hinges` / `TEXTURE_SETS` in `.studio_setup.luau`, restoring all `_src` Outliner suffixes). Visually inspect `baked_closeup.png` and `T_<Asset>_<var>_<set>_Color.png` / `_Normal.png`.
- **When `--variants` is ON:** Reuses single-packed `UVMap` (`shared_non_color`) across 4 palettes and visually verifies `variants_lineup.png`.
- **When `--lods` is ON:** Generates instance-aware `LOD1`–`LOD3` (`delimit={'UV', 'SEAM', 'SHARP'}`, planar `DISSOLVE`) and visually verifies `lod_comparison_sheet.png`.
