<div align="center">
  <img src="plugins/velum-forge/assets/logo.svg" width="108" height="108" alt="Velum Forge Logo" />
  <h1>Velum Forge</h1>
  <p><strong>AI-Driven Hard-Surface Architecture, Tier-Calibrated B-Rep CAD, Blender 5.2+ Cycles GPU PBR Baking &amp; Game Asset Studio</strong></p>
  <p>
    <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-22c55e.svg" alt="MIT License" /></a>
    <img src="https://img.shields.io/badge/Blender-5.2%2B%20LTS-0ea5e9.svg" alt="Blender 5.2+" />
    <img src="https://img.shields.io/badge/CAD-build123d%20%2F%20OpenCascade-6366f1.svg" alt="build123d" />
    <img src="https://img.shields.io/badge/AI%20Agents-Antigravity%20%7C%20Claude%20%7C%20Codex%20%7C%20Cursor-fbbf24.svg" alt="AI Ready" />
  </p>
</div>

---

**Velum Forge (v2.5)** turns AI coding agents (**Google Antigravity**, **Claude Code CLI**, **Codex**, **Cursor**) into deterministic, studio-grade 3D asset engineers. Instead of fragile box-stacking, fake solid-wall doors, mismatched CAD-vs-BMesh poly densities, or un-exportable procedural shaders, Velum Forge enforces a **6-Gate Production Pipeline** combining Stage 0 Normal-First Nano Banana 3 forensics (`vforge analyze-ref` / `vforge brief`), Stage 2.5 blockout pose + 3D camera-space normal verification (`vforge verify-ref`), monolithic welded hard-surface architecture (`vflib.arch`), usable hinged & animated bendable sectional bay doors (`vflib.doors`), pure-quad modular firearms/weapons (`vflib.weapons` + 12 non-copy-paste part presets), Roblox rigid UGC accessories (`vflib.ugc`), in-place `.blend` UV unwrapping/texturing/engraving (`vflib.retexture`), tier-calibrated OpenCascade B-Rep CAD (`build123d` + `vflib.detail`), closed `S^2` `bmesh` surfacing, hard `BVHTree` + detail-consistency + seam-light-leak QA gates, `2048x2048` Cycles `OPTIX` GPU PBR baking, `vforge verify-export` round-trip validation, and opt-in multi-variants & seam-locked `LOD0`–`LOD3` chains.

## Showcase — Built 100% Programmatically with Velum Forge

### 1. Hard-Surface & Naval Architecture (`examples/sunrunner_24`)
*24-ft Offshore Center-Console Sportfisher — `build123d` CAD helm/cleats/prop + parametric Carolina-flare hull + `0` BVH shell breaches + `2048x2048` Cycles-baked Burmese teak, diamond non-skid & sonar UI + opt-in 4 showroom/patrol variants + opt-in `LOD0`–`LOD3` (`97.2k -> 13.0k` tris).*

| 4 Baked Showroom & Roleplay Variants | Macro Close-Up (`2048x2048` Baked Teak & Non-Skid) |
| :---: | :---: |
| ![Sunrunner 24 Variants](docs/images/sunrunner24_variants.png) | ![Sunrunner 24 Baked Closeup](docs/images/sunrunner24_baked_closeup.png) |

### 2. Organic Wildlife & Pelagic Anatomy (`examples/mahi_mahi`)
*Offshore Trophy Mahi-Mahi (`Coryphaena hippurus`, `1.20 m` LOA) — Closed `S^2` watertight manifolds + Bull/Cow cranial sexual dimorphism + `2048x2048` baked imbricated diamond scales, wet mucus roughness & gill operculum + opt-in 4 rarity tiers + 7-bone swim rig + opt-in `LOD0`–`LOD3` (`40.1k -> 4.5k` tris).*

| 4 Bull/Cow Rarity Variants | Macro Scales & Gill Operculum (`2048x2048` Bake) |
| :---: | :---: |
| ![Mahi-Mahi Variants](docs/images/mahimahi_variants.png) | ![Mahi-Mahi Baked Closeup](docs/images/mahimahi_baked_closeup.png) |

### 3. Architectural Landmarks, Interiors & Streetscapes (`examples/news_cafe_south_beach`)
*News Cafe South Beach (800 Ocean Dr, Miami Beach) — Streamline Moderne facade & pierced breeze blocks + 3D interior bar, mitered framed art & channel-tufted banquettes + structured quad-flow bistro furniture & tableware (`81.6%–86.2%` `Alt+J` quad recovery) + opt-in 3D curved palms/sea-grapes/bougainvillea & Ocean Dr streetscape + modular linked instancing + 19 dedicated `2048x2048` Cycles PBR sets (`--profile game`).*

| Ocean Drive Street-Level Hero Render | Macro Bistro Set & Joint-Lock Detail (`2048x2048` Bake) |
| :---: | :---: |
| ![News Cafe South Beach Hero](docs/images/newscafe_hero.png) | ![News Cafe Macro Bistro](docs/images/newscafe_macro_bistro.png) |

---

## Core v2.5 Engineering Pillars

- **Mandatory Pre-Build Grill-Me Interview & Four Opt-In Toggles (ALL Default = OFF):** Before building any building or complex asset, AI agents concisely interview you on ambiguous requirements (style, interior rooms, usable doors/bay doors, Detail Tier) and explicitly ask about **Botanics**, **Roads**, and **Variants** whenever reference photos are supplied without mention. All four heavy/site extras default to **OFF** unless toggled ON or requested in your prompt:
  - **`include_botanics` (`--botanics`)** — OFF by default (no trees, palms, planters, hedges, or flowers).
  - **`include_roads` (`--roads`)** — OFF by default (building walls sit **flush at `Z = 0.0000 m`** with ZERO road, curb, sidewalk, apron, streetlamp, or fire hydrant).
  - **`generate_lods` (`--lods`)** — OFF by default *(compute-heavy: skips `LOD1`–`LOD3` & `lod_comparison_sheet.png`, exports `LOD0` only)*.
  - **`generate_variants` (`--variants`)** — OFF by default *(token/compute-heavy: bakes 1 primary finish only, `variants_count: 1`, skips alternate palettes & `variants_lineup.png`)*.
- **Hard-Surface Welded Architecture, Monolithic Pure-Quad Frames/Portals/Skylights/Vents, `s=0` Miters, Plinth Tuck & Watertight Pavement (`vflib.arch` & `vflib.quadflow` v2):** Replaces box-stacking `±4 mm` staggers with monolithic $G^1$ tangent-filleted `Footprint2D` + `WallShellBuilder` shells (perpendicular opening & parapet-step projection via `_sample_pair_at_s`), **welded cross-walls & stepped-parapet bulkheads** (`WallShellBuilder.add_cross_wall(...)`, `WallShellBuilder.build_welded(...)`, `weld_wall_solids(...)` using Blender 5.3 `MANIFOLD` Boolean `UNION` + ngon-only triangulation keeping clean hard-surface quads in `.blend` + auto step-straddle guard aligning bulkheads flush with stepped parapet planes), **shared-vertex monolithic pure-quad windows, curtain walls, portal frames & skylights** (`_emit_cell_grid_bmesh`, `vf_monolithic_frame=True` on `add_window_assembly`, `add_curtain_wall`, `add_portal_frame` / `add_portal_frame_bmesh` with floor-grounded `sill_embed`, `interior_wall_inset` track clearance, and `opening.meta["casing_overlap"]`, plus `add_skylight` / `add_skylight_bmesh` with curb+cap+mullions + embedded glass — `1` single pure-quad watertight non-glass frame island with `0` non-manifold edges, zero stacked bar/box islands or corner overhangs, `>= 20 mm` masonry embed + `22 mm` casing overlap + `>= 12 mm` glass containment + clean quad mullions with `WEIGHTED_NORMAL`), **interior wainscot/baseboard casing tuck** (`add_interior_wainscot(...)` / `add_interior_baseboard(...)` with `embed_into_casing=0.008` eliminating bare wall slivers beside casings), welded stepped parapets with watertight vertical-return coping flashing (`build_parapet_coping`), guaranteed through-wall `OpeningRecord` cutouts (zero fake "backdoors that go nowhere"), footprint-clipped single roof/floor/ceiling slabs, **closed-loop `s=0` mitered sweeps & door-casing-tucked plinths** (`add_horizontal_trim`, `_sweep_interior_profile`, `sweep_profile_along_path(..., openings=..., exclusion_zones=...)`, and `add_plinth(ground_z=..., margin=None)` merging wrap-around intervals across `s=0` with `0` missing outer-corner miter wedges and auto-tucking plinths `8 mm` behind exterior door/portal casings via `casing_overlap - embed_into_casing` for `0.0 mm` raw exterior wall slivers), **monolithic opaque plenum louver vents** (`add_wall_louver_vent`, `vf_vent_backed=True`, `vf_monolithic_frame=True` — `1` single pure-quad watertight island with mitered ext/int casing flange, recessed dark acoustic/weather plenum backing plate defaulting to `idx_baffle=0` (`mat_frame`) on 2-mat calls, and welded pitched blades blocking 100% of straight & angled front-to-back rays), plinth-supported/auto-pedestal pilasters (`add_facade_pilasters`), zero-z-fighting pierced rooftop HVAC (`add_rooftop_hvac_unit`), flush welded `add_breeze_block_screen`, **watertight site pavement** (`add_site_pavement_slab`, `build_watertight_pavement_regions`, & `weld_t_junctions_bmesh`, auto-snapping `<= 40 mm` seam cracks with `0` narrow trenches, enclosed pavement pits, or T-junction non-manifold tears when `--roads` is ON), Centripetal Catmull-Rom + Wang (2008) RMF `add_spline_tube` with cylindrical UVs, zero-clipping `build_streetlight_fixture`, and quad-preserving `finalize_hard_surface`. Both `vforge new building/arch` and `vforge generate --kind building/arch` scaffold this welded stack (including `add_plinth(..., margin=None)`) natively.
- **Usable Hinged Doors & Animated Bendable Sectional Bay Doors (`vflib.doors`):** Every door binds to a pierced `OpeningRecord`. Hinged doors build a **monolithic single-island pure-quad `_Frame`** (`_emit_cell_grid_bmesh`, `vf_monolithic_frame=True`, publishing `OpeningRecord.meta["casing_overlap"]`) and export separate pivot-at-hinge leaves (`24 mm` exterior/interior casing overlap, full-wall-depth ADA threshold `0.5 * wall_t + 0.004`, `3 mm` reveal, `3–4 mm` double-door gap + `12 mm` T-astragal, Blender 5.x Slotted Actions + Roblox `HingeConstraint`/`SOCKET_Hinge_*`). Sectional garage/bay doors (`build_sectional_bay_door` + `activate_bay_door_action`) use analytical rigid-chord track kinematics + multi-panel Armature + separate skinned `_Frame` & `_Glass` meshes (identity `matrix_parent_inverse`, locked child transforms, `vf_panel_idx`, coaxial rollers, Blender 5.3 NLA `Open`/`Close` clips that bend cleanly around the elbow and seal flush shut, preserved through Stage 5 baking) + Roblox `bay_doors` manifest metadata.
- **Configurable Detail Tiers, CAD Shading Hygiene & Mandatory All-4-Sides + Back-Side (`-Y`) Audit Sheet (`vflib.detail` + `cad_bridge.py` + `qa_check.py`):** Four cohesive tiers — **`low` (`8` segs, `1` bevel)**, **`standard` (`16` segs, `2` bevels, default)**, **`high` (`24` segs, `3` bevels)**, **`ultra` (`32` segs, `4` bevels)** + optional `detail_overrides`, coexisting with `--high-poly --max-tris 0` — calibrate BOTH `vflib` AND `build123d` (`cad_bridge.py` with `import_cad_glb` / `apply_cad_shading_hygiene` planar normals + `30°` sharp creases and `>= 2 mm` `check_assembly_clearances`). `qa_check.py` enforces detail consistency ($\rho_{\text{norm}}$, $R_{\text{razor}}$, $N_{\text{eff}}$, $P_{90}/P_{10}$), **`audit_frame_integrity` (`frame-audit`: rejects stacked multi-island window/curtain-wall/door/portal_frame/skylight/vent frames `> 1` non-glass island, non-manifold boundary tears `non_manifold_edges > 0`, floating portal jambs `> 2.0 mm`, see-through louver vents lacking plenum backing, and `> 2.5 mm` blade-to-jamb gaps)**, **`audit_site_ground_continuity` (`site-ground-audit`: rejects `1.5–35 mm` pavement seam cracks/trenches, 4-side-enclosed void/sunken pavement pits, and Pass 3 non-manifold site-ground slab tears when site pavement exists)**, 5-frame depsgraph `audit_sectional_doors`, 3D `audit_door_openings`, `audit_window_openings` (`window-audit`: `> 2.0 mm` window/curtain-wall jamb-to-masonry gaps, unbacked glass edges, exterior vertical casing-to-sill ledge `2.0–25.0 mm` support gaps & interior wainscot/baseboard `2.5–45 mm` slivers), `audit_trim_and_opening_clearances`, `audit_wall_continuity` (including Section 5 unwelded cross-wall/bulkhead BVH overlaps `> 12–15 mm`, stepped parapet bulkhead straddling `> 12 mm`, `_audit_cladding_casing_gaps` exterior plinth door-casing slivers & `_audit_plinth_corner_miters` missing `s=0` outer-corner miter wedges), `audit_cad_sharp_creases`, and cylindrical/planar `_run_fast_zfighting_check` as **HARD QA ERRORS**. For buildings, `qa_pipeline.py` + `compose_sheet.py` automatically generate **`contact_sheet_arch_audit.png`** (`3360px+` wide, recorded as `arch_audit_sheet` in `qa_report.json`) showcasing ALL 4 exterior elevations (`FRONT +Y`, **`BACK -Y [MANDATORY]`**, `LEFT -X`, `RIGHT +X`), Exterior+Interior close-ups of EVERY hinged door (including `[REAR]` doors), the 3-frame sectional bay door interior animation strip (`t=0.0, 0.5, 1.0`), and Section 4 architectural/CAD macros including **`MACRO: WINDOW-WALL JAMB SEAMS`** and **`MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION`** — agents MUST inspect it before approving any building!

- **Stage 0 Normal-First Nano Banana 3 Forensics, Modular Weapons (`vflib.weapons`), Roblox UGC (`vflib.ugc`), In-Place Retexturing (`vflib.retexture`) & Universal Seam/Export Gates:** Run `vforge analyze-ref` + `vforge brief` for calibrated millimeter silhouette tables, OpenGL normal bevel/form decoding, 2-panel `RGB ZOOM | NB3 NORMAL` per-part cards, and cross-reference `variant_option_matrix` reconciliation; pass `vforge verify-ref` (4-panel Ghost/Diff + 3D camera-space normal audit) before detailing; enforce universal `seam-light-leak-audit`, `mating-profile-continuity` (16-slice contour continuity), `monolithic-weld-audit`, `seam-gap-audit`, `datum-planarity-audit`, `single-material-audit`, `texel-density-audit`, and `vforge verify-export` (`st_size > 0` zero-byte guard + `.blend`/`.fbx`/`.glb` round-trip check).

---

## Quick Start & 1-Click Installer

### Windows (Zero-Prerequisite PowerShell 1-Liner or Native Setup Wizard)
> **No Python, `uv`, or Git on `PATH`? No problem.** `install.ps1` and `Setup-VelumForge.cmd` automatically bootstrap standalone `uv` + portable CPython 3.12 (rejecting broken Windows Store stubs) and deep-scan all drives (`C:`–`Z:`), **Steam libraries (`libraryfolders.vdf`)**, **Blender Launcher**, **Windows Registry (`.blend` file associations, `Uninstall` keys, `MuiCache`)**, **Scoop/Chocolatey**, and **Microsoft Store** to find `blender.exe` automatically.

```powershell
# Clone (or HTTPS zip fallback) + auto-bootstrap Python 3.12 .venv + detect Blender + install AI skills:
irm https://raw.githubusercontent.com/velumix/velum-forge/main/install.ps1 | iex
```
Or after cloning/downloading locally:
- Double-click **`Setup-VelumForge.cmd`** to open the zero-dependency native Windows `.NET` Setup Wizard (includes a **Browse...** picker if Blender lives on an external drive).
- Double-click **`Launch-VelumForge-Studio.cmd`** (or run `vforge studio`) to launch the **Velum Forge Studio** desktop app.
- Need to point to a custom portable Blender manually? Click **`Locate blender.exe...`** in Studio's Environment Doctor tab or run:
  ```powershell
  vforge set-blender "D:\CustomTools\Blender 5.2\blender.exe"
  ```

### macOS / Linux
```bash
git clone https://github.com/velumix/velum-forge.git
cd velum-forge && chmod +x install.sh && ./install.sh
vforge studio
```

---

## Generating Your First 3D Model (Perspective Photos, Detail Tiers & Opt-In Toggles)

### In the Desktop Studio App (`vforge studio`)
1. Open **Velum Forge Studio** (`Launch-VelumForge-Studio.cmd` or `vforge studio`) — it opens directly to **`+ Generate 3D Asset`**.
2. **Step 1:** Enter a name (e.g. `Auto Bay Customs Miami`, `CMP9 SMG`, or `Red Snapper`), pick an archetype (`Fish / Creature`, `Architecture / Street Scene`, `Weapon / Firearm`, `Roblox UGC Accessory`, `Boat / Vehicle`, `Mechanical CAD`, `Prop`, or `In-Place .blend Retexture`), set real-world meters, and describe your model.
3. **Step 2 (Perspective-First References):** **Drag & drop** multiple photos/Street Views/blueprints (or press **`Ctrl+V`**).
   - **Real perspective photos** (`Hero 3/4`, `Street View`, `Close-Up`, `Aerial`) automatically spawn **matched Blender Perspective Cameras (`VF_RefCam_*`)** with real focal lengths (`24mm`–`85mm`) — producing a **multi-angle side-by-side `ref_comparison.png`** without forcing ortho grids onto perspective shots!
   - **Orthographic blueprints** (`Ortho Side / Front / Back / Top`) place `1:1 m` orthographic planes and unlock the **opt-in Metric Blueprint Grid** strictly on ortho views.
4. **Step 3 — Detail Tier & Opt-In Toggles (ALL Site & Compute-Heavy Extras Default OFF):**
   - Pick a **Detail Tier** (`Low · 8 segs · 1 bevel`, `Standard · 16 segs · 2 bevels` default, `High · 24 segs · 3 bevels`, `Ultra · 32 segs · 4 bevels`) + optional per-category `detail_overrides`, calibrating both Blender BMesh and `build123d` CAD hardware cohesively.
   - Optionally toggle **`Botanics`** (trees/palms/planters), **`Roads`** (sidewalk/road/curb/streetlamps; OFF = building sits flush at `Z = 0.0000 m`), **`LODs`** *(Compute-heavy)*, and **`Variants`** *(Token/Compute-heavy)* — all unchecked by default.
   - Optionally toggle **`Enable Iterative Visual Critic & Honest Rating Loop`** (iterates toward genuine **`10.0 / 10`** with a `10`/session quota & `3`-iteration plateau hard-pass at `0` QA errors), **`High-Poly Photorealistic Mode`** (`--high-poly --max-tris 0`, auto-bumping `standard` -> `high` while remaining freely configurable), or **`Allow Web & Street-View Research`** / Google Maps URLs.
5. **Step 4 — Pick how to build:**
   - **Generate 3D Asset Now (Instant + Ref QA):** Builds a reference-calibrated multi-part `.blend` + `.glb`, renders the 10-view QA sheets + **Multi-Angle Reference vs. Model (`ref_comparison.png`)**, and bakes your primary 2K PBR finish (plus opt-in variants / `LOD1`–`LOD3` only when toggled ON).
   - **Generate Bespoke via Local AI CLI (`Claude` / `Codex` / `Gemini`):** Drives your installed multimodal AI CLI directly against `references/*` and `asset_spec.json`.
   - **Stage & Copy Prompt for Antigravity / Cursor:** Stages `references/` + `asset_spec.json` and copies a ready-to-paste prompt with the Mandatory Pre-Build Grill-Me Interview, active Opt-In Toggles, and Detail Tier contract.

### From the Command Line (`vforge`)
```powershell
# Generate a building (clean Z=0 flush shell, Standard 16-seg / 2-bevel tier, 1 primary finish, LOD0 only by default):
vforge generate auto_bay_miami --kind building --length 24.5 --detail-tier standard --ref gsv_front.jpg --ref gsv_corner.jpg --iterate

# Opt in explicitly to Botanics, Roads, High Detail Tier, High-Poly Uncapped, Web Research, Variants or LODs:
vforge generate ocean_dr_800 --kind building --length 18.0 --detail-tier high --high-poly --botanics --roads --variants --lods --ref gsv_front.jpg --ref-url "https://maps.google.com/?q=800+Ocean+Dr+Miami+Beach" --rate-to-10 --engine handoff

# Stage 0 Normal-First Nano Banana 3 Forensics, Stage 2.5 Pose + 3D Normal Check & Stage 6B Post-Export Audit:
vforge analyze-ref examples\cmp9_smg --kind weapon --nanobanana
vforge brief examples\cmp9_smg
vforge verify-ref examples\cmp9_smg
vforge roblox-verify examples\cmp9_smg                             # Matched-perspective Roblox Studio verify script
vforge verify-export examples\cmp9_smg                             # Post-export .blend/.fbx/.glb + 0-byte guard

# Retexture / UV-unwrap / engrave an existing mesh in-place inside its source .blend:
vforge retexture "D:\Blender\Blender Saves\Project Americas9.blend" --object "USS Thresher Memorial" --in-place

# Configure Iterative Review (honest 10.0/10 target, 10/session budget, 3-iter plateau at 0 QA errors), Detail Tier, or Opt-In Toggles:
vforge review config examples\mahi_mahi --enable --detail-tier high --high-poly --web-research [--botanics] [--roads] [--lods] [--variants]
vforge review log examples\mahi_mahi --score 7.8 --summary "Strong shell & usable doors; workshop lifts need tier detail" --strength "0 wall holes & smooth bay rig" --defect "Detail|major|Scissor lift below rho_norm floor|Add beveled deck rails & hydraulic rams"
vforge review status examples\mahi_mahi      # Score trajectory + reviews/iteration_progression.png
vforge review prompt examples\mahi_mahi      # Focused Next-Iteration defect-fix prompt
vforge review new-session examples\mahi_mahi --budget 10          # Grant 10 fresh iterations on follow-up edits

# Run 10-View QA + Hard Detail-Consistency & Architectural Audits (--detail-tier auto-reads asset_spec.json):
vforge qa examples\news_cafe_south_beach\build_news_cafe_south_beach.py --profile game --detail-tier high --high-poly --max-tris 0 --forward-axis +Y
vforge qa examples\mahi_mahi\build_mahi_mahi.py --profile roblox --detail-tier standard --forward-axis +Y --snapshot-iteration
vforge qa examples\cmp9_smg --profile roblox --fast --siblings     # Fast headless sibling QA gate

# Attach perspective photos (or ortho blueprints) & run QA with multi-ref side-by-side comparison:
vforge add-ref examples\mahi_mahi C:\photos\dorado_ref.jpg --view hero --lens 50
vforge qa path\to\build_blueprint_asset.py --forward-axis +Y --ortho-grid   # --ortho-grid strictly for ortho blueprints

# Other core commands:
vforge new building corner_bistro --detail-tier standard [--botanics] [--roads] [--lods] [--variants]
vforge doctor                                                     # Verify Blender 5.2+/5.3, CAD venv & AI skills
vforge install-ai --workspace C:\path\to\your\game                # Sync Antigravity, Claude & Cursor skills/rules
vforge bake examples\mahi_mahi\bake_lod_variants.py               # Hardware-safe GPU-only 2K PBR (1 finish + LOD0 default)
# Opt into compute/token-heavy multi-variants or LOD1-LOD3 explicitly:
# vforge bake <script.py> [--variants] [--lods] [--threads 8] [--device auto|gpu|optix|cuda|cpu] [--cooldown 1.0] [--tile-size 512] [--no-lock] [--user-addons]
vforge run path\to\custom_or_closeup.py --blend scene.blend       # GPU-safe headless wrapper for custom scripts
vforge inspect path\to\mesh.glb                                   # Inspect watertightness, Euler, m/studs & 20k cap
vforge studio                                                     # Launch Velum Forge Studio desktop app
```

---

## AI Agent Skills & Documentation (Antigravity, Claude Code, Codex, Cursor)

Running `install.ps1` or `vforge install-ai` automatically installs:
1. **Google Antigravity Plugin** (`~/.gemini/config/plugins/velum-forge`) with always-on `rules/AGENTS.md` and **8** progressive-disclosure skills:
   - [`velum-3d-workflow`](plugins/velum-forge/skills/velum-3d-workflow/SKILL.md) — Master 6-Gate 3D runbook (Mandatory Pre-Build Grill-Me Interview, 4 Opt-In Toggles, Stage 0 Normal-First NB3 forensics, Detail Tiers, `--profile roblox` vs `--profile game`, and optional Iterative Honest Rating Loop with 10/session budget & 3-iter plateau hard-pass).
   - [`velum-architecture-environments`](plugins/velum-forge/skills/velum-architecture-environments/SKILL.md) — Welded hard-surface architecture (`vflib.arch`), usable hinged & animated bendable sectional bay doors (`vflib.doors`), hospitality furniture, Dual-UV signage, sculpted props (`vflib.props`), and opt-in streetscapes/botanicals.
   - [`velum-weapons-firearms`](plugins/velum-forge/skills/velum-weapons-firearms/SKILL.md) — Modular firearms & weapons (`--kind weapon`, 12 non-copy-paste part presets in `references/weapon-part-presets.md`, pure-quad `vflib.weapons`, `SOCKET_*` attachments, separate optic `*_Glass`, and `vforge roblox-verify`).
   - [`velum-cad-brep`](plugins/velum-forge/skills/velum-cad-brep/SKILL.md) — Tier-calibrated `build123d` OpenCascade mechanical hardware (`STEP` + `1:1 m` `GLB`) and B-Rep vs. quad-flow routing.
   - [`velum-organic-species`](plugins/velum-forge/skills/velum-organic-species/SKILL.md) — Closed `S^2` organic/creature manifolds, signed-volume outward normals, polar jewel eyes & analytical swim rigs.
   - [`velum-ugc-accessories`](plugins/velum-forge/skills/velum-ugc-accessories/SKILL.md) — Roblox Marketplace rigid UGC accessories (`--kind ugc --profile roblox-ugc`, `vflib.ugc`, `<= 4,000` tris, `1` watertight `Handle` + `Attachment`, `1024x1024`, R15/Rthro fit cage, `export_roblox_ugc`).
   - [`velum-pbr-bake-lods`](plugins/velum-forge/skills/velum-pbr-bake-lods/SKILL.md) — Cycles `OPTIX` `2048x2048` dedicated per-set PBR baking (1 primary finish + `LOD0` default), `single-material-audit`, `texel-density-audit`, `isolate_for_ao`, zero-byte `st_size == 0` guard, UV clamp-before-nudge, and opt-in `--variants` / `--lods`.
   - [`velum-in-place-retexture`](plugins/velum-forge/skills/velum-in-place-retexture/SKILL.md) — Non-destructive in-place `.blend` UV unwrapping, 1:1 ridge-snapped engraving, high-to-low baking & Substance-grade Height/Normal synthesis (`--kind retexture`, `vforge retexture`, `vflib.retexture`).
2. **Claude Code CLI Skills** (`~/.claude/skills/velum-*` — all **8** skills) + root [`CLAUDE.md`](CLAUDE.md).
3. **Universal Agent Docs** — [`AGENTS.md`](AGENTS.md), [`docs/AI_AGENT_PLAYBOOK.md`](docs/AI_AGENT_PLAYBOOK.md), [`docs/BLENDER_52_GOTCHAS.md`](docs/BLENDER_52_GOTCHAS.md), and [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## License
MIT &copy; [Velumix](https://github.com/velumix)
