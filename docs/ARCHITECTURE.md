# Velum Forge — System Architecture & Coordinate Conventions

## 1. End-to-End Pipeline Dataflow

```mermaid
flowchart LR
    S0["Stage 0: Pre-Build Grill-Me Interview\nOpt-In Toggles (ALL OFF) + Detail Tier"] --> A["build123d B-Rep CAD\n(Tier-Calibrated, 1:1m GLB)"]
    A -->|cad_bridge.py\nSTEP + 1:1m GLB| B["Blender 5.2+ Assembly\n(vflib.arch, vflib.doors, vflib.quadflow)"]
    B -->|BVHTree + 5-Frame Bay Rig\n+ Frame/Wall/Window/Door/Site/CAD Audits| C["Gate 3: Architectural &\nShell Integrity (0 Breaches)"]
    C -->|qa_pipeline.py + compose_sheet.py\n10 Views + All-4-Sides Arch Audit| D["Gate 4: Visual, Back-Side (-Y)\n& Hard Detail QA (0E / 0W)"]
    D -.->|Optional Opt-In\nvforge review| R["Gate 4B (Optional): Critic Loop\nHonest X.X/10 -> Strict 10.0/10"]
    R -.->|Iterate until 10.0/10| B
    D -->|Cycles OPTIX GPU\n2048x2048 Per-Set Atlas| E["Gate 5: Primary 2K 6-Map Bake\n(Opt-In --variants = 4 Palettes)"]
    E -->|vflib.export + Opt-In vflib.lod| F["Gate 6: Clean LOD0 Export\n(Opt-In --lods = LOD1-LOD3)\n.glb + .fbx + .studio_setup.luau"]
```

## 2. Coordinate & Scale Standards

| Stage / Target | Length Unit | Forward Axis | Right Axis | Up Axis | Notes |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`build123d` CAD** | `1.0 = 1 m` | `+Y` | `+X` | `+Z` | `cad_bridge.py` calibrates deflection via `detail_tier` and applies `R_ZUP_TO_GLTF` once on GLB export so Blender imports at `1:1 m` `Z-up`. |
| **Blender (`vflib`)** | `1.0 = 1 m` | `+Y` | `+X` | `+Z` | Single assets and `include_roads=False` building walls rest flush at `Z = 0.0000 m`; object scale `(1, 1, 1)`. |
| **glTF / GLB 2.0** | `1.0 = 1 m` | `+Z` / `-Z` | `+X` | `+Y` | Handled automatically by Blender's glTF 2.0 exporter (`export_apply=True`, `export_animations=True` + `NLA_TRACKS` for skinned bay doors). |
| **Roblox (`vflib.export`)** | `3.0 studs / m` | `-Z` (`LookVector`) | `+X` | `+Y` | `scale_mesh` bakes `3.0 studs/m` (`1.8 m` human = `5.4 studs` R15) and generates `.studio_setup.luau` with `TEXTURE_SETS`, `hinges`, and `bay_doors`. |

## 3. Repository Layout

- **`velum_forge/`** — Python CLI (`vforge`), Reference & Asset Spec manager (`references.py` with `include_botanics`, `include_roads`, `generate_lods`, `generate_variants`, `detail_tier`, `detail_overrides`), Environment Doctor (`doctor.py`), Asset Scaffolder (`scaffold.py`, building/arch templates powered natively by `Footprint2D` + `WallShellBuilder` + `OpeningRecord` + `build_hinged_door_assembly` + `add_window_assembly` + `add_plinth(..., margin=None)` + `build_parapet_coping`), Generator & Brief Builder (`generator.py`, matching welded building/arch templates with automatic `margin=None` casing tuck), Hardware-Safe Bake Guard (`bake_guard.py`), Optional Strict-10/10 Review Loop (`review.py`), Setup Wizard (`installer_gui.py`), and Desktop Studio App (`studio_server.py` + `ui/index.html`).
- **`engine/blender/`** — `vflib` (`core`, `detail`, `arch` [perpendicular openings, welded cross-walls/bulkheads via `add_cross_wall` / `build_welded` / `weld_wall_solids` with `MANIFOLD` Boolean `UNION` + quad preservation + auto step-straddle alignment, shared-vertex monolithic pure-quad `_emit_cell_grid_bmesh` frames (`vf_monolithic_frame=True`) for gap-free `add_window_assembly`, straight/curved `add_curtain_wall`, floor-grounded `add_portal_frame` / `add_portal_frame_bmesh` (`interior_wall_inset`, `opening.meta["casing_overlap"]`), rooftop `add_skylight` / `add_skylight_bmesh`, and opaque plenum-backed `add_wall_louver_vent` (`vf_vent_backed=True`, dark `idx_baffle=0` fallback on 2-mat calls), interior casing-tucked `add_interior_wainscot` / `add_interior_baseboard`, closed-loop `s=0` mitered vent-aware trims & door-casing-tucked `add_plinth(..., margin=None)`, stepped parapet coping, supported pilasters, pierced rooftop HVAC, and watertight site pavement `add_site_pavement_slab` / `build_watertight_pavement_regions` / `weld_t_junctions_bmesh`], `doors` [monolithic single-island pure-quad `_Frame` hinged doors with `OpeningRecord.meta["casing_overlap"]` & full-wall-depth ADA threshold `0.5 * wall_t + 0.004`, plus NLA-evaluated rigid-chord bay doors], `geo`, `quadflow`, `mats`, `gameready`, `integrity` [`audit_frame_integrity` (`frame-audit` covering windows, doors, `portal_frame` grounding, `skylight`, vents, and `non_manifold_edges == 0`), `audit_site_ground_continuity` (`site-ground-audit`, incl. Pass 3 non-manifold slab tears), 5-frame depsgraph bay-door, 3D door-opening, `audit_window_openings` window/curtain-wall, exterior casing-to-sill support & interior wainscot/baseboard casing-sliver, trim-clearance, `audit_wall_continuity` incl. Section 5 unwelded wall/bulkhead BVH overlap, stepped parapet step-straddling, `_audit_cladding_casing_gaps` exterior plinth door-casing slivers & `_audit_plinth_corner_miters` `s=0` corner miters, and CAD sharp-crease audits], `bake`, `lod`, `export`, `refs`, `render`), `sclib` compatibility shim, `safe_bake_runner.py`, and standalone `qa_pipeline.py` (10-view + All-4-Sides/Back `-Y`/Macro `contact_sheet_arch_audit.png` including `MACRO: WINDOW-WALL JAMB SEAMS` and `MACRO: STEPPED PARAPET & BULKHEAD T-JUNCTION`) + hard detail/architectural/frame/site-ground/Z-fighting `qa_check.py`.
- **`engine/cad/`** — `cad_bridge.py` (`build123d` <-> `trimesh` / `pymeshlab`, tier-calibrated via `vflib.detail`, `apply_cad_shading_hygiene` / `import_cad_glb`, `MIN_STACKED_PART_CLEARANCE_M = 0.002` + `check_assembly_clearances` / `check_mesh_hygiene`), `compose_sheet.py` (6-view material, 4-view diagnostic, multi-ref comparison, and `3360px+` `contact_sheet_arch_audit.png` recorded as `arch_audit_sheet` in `qa_report.json`), and `run_qa.ps1`.
- **`plugins/velum-forge/`** — Official Google Antigravity plugin (`plugin.json`, `rules/AGENTS.md`, and 5 `SKILL.md` modules including `velum-architecture-environments`), mirrored to Claude Code (`~/.claude/skills`) and Cursor (`.cursor/rules`) by `vforge install-ai`.
- **`examples/`** — Production reference generators (`news_cafe_south_beach`, `auto_bay_customs_miami`, `sunrunner_24`, `cruiser_boat_7c`, `memorial`, and `mahi_mahi`).
