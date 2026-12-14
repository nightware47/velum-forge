---
name: velum-cad-brep
description: Tier-calibrated OpenCascade B-Rep mechanical CAD modeling with build123d and cad_bridge.py. Use for machined, cast, or industrial hard-surface components (hydrants, parking meters, trash bins, wheels, cleats, throttles, propellers, brackets, enclosures, fasteners) exported as STEP + watertight 1:1 meter GLB matched cleanly to the active Velum Forge Detail Tier — and learn when to use structured quad-flow bmesh instead.
---

# Velum OpenCascade B-Rep CAD (`build123d` -> `cad_bridge.py`)

Use `build123d` + `engine/cad/cad_bridge.py` whenever a component requires exact **boolean unions/subtractions, circular bolt arrays, chamfered/filleted cast iron or machined metal housings, threaded collars, marine hardware, or street utilities**.

---

## 1. When to Use `build123d` B-Rep CAD vs. Structured Quad-Flow `bmesh`

Choose the right geometry generator up front so downstream editing, Subdivision Surface, `Alt+J` / `Un-Subdivide`, and scene-wide detail cohesion work cleanly:

| Use **`build123d` OpenCascade B-Rep** (`engine/cad/cad_bridge.py`) | Use **Structured Quad-Flow / Welded `bmesh`** (`vflib.arch`, `vflib.doors`, `vflib.quadflow`) |
| :--- | :--- |
| Fire hydrants, bollard posts, street lamp heads, parking meters, cast-iron drain grates, slotted trash bins, alloy wheels, brake rotors | Monolithic building walls, stepped parapets, curved slabs, mitered moldings, usable hinged & sectional bay doors (`vflib.arch`, `vflib.doors`) |
| Marine cleats, propellers, throttle levers, steering wheels, flanged deck vents, winches, machined brackets, hose reels | Bistro chairs, lounge armchairs, dining tables, barstools, tufted banquettes, workshop lifts/chests, tableware, architectural frames |
| Multi-cut industrial enclosures, precision gear teeth, countersunk fastener plates, archival firearm `.step`/`.stl` CAD deliverables | Curved/ergonomic firearm grips, stocks, handguards, optics & magazines (`vflib.weapons`) and any hero prop requiring pure quads (`>= 80%` `Alt+J`, `0` Steiner starburst poles, `0` sliver fans) |

**Why:** OpenCascade B-Rep exports Delaunay triangle fans across planar/filleted/lofted surfaces (`import_cad_to_bmesh`). That is ideal for archival STEP/STL and flat-flanged machined hardware, but creates Steiner starburst poles (`valence >= 9`), needle slivers (`< 4.5°`), and warped smooth-shading diagonal kinks on curved ergonomic grips, stocks, and shrouds — all hard-failed by `topology-hygiene-audit`! Always render and inspect **`cad_bridge.render_cad_preview_sheet(...)`** BEFORE importing any CAD part into Blender!

---

## 2. Mandatory Detail-Tier Calibration (`vflib.detail` + `cad_bridge.py`)

**Never export small CAD utility props at unchecked tight deflections (`0.0009 m / 0.16`)!** Tight default deflections turn tiny bollards, brake rotors, and trash bins into `14k–37k`-tri dense meshes (`19,000–42,000 tris/m²`), causing **100×–500× detail disparities** next to BMesh workshop equipment and triggering **HARD QA ERRORS** in `qa_check.py`!

Always pass **`detail_tier`** (`"low"`, `"standard"`, `"high"`, `"ultra"`, matching `asset_spec.json` / `vflib.detail.load_asset_detail_tier`) into `cad_bridge.export_cad_part(...)`, `cad_bridge.export_cad_assembly(...)`, and `cad_bridge.step_to_glb(...)`:

| Detail Tier (`--detail-tier`) | `cad_linear_deflection` | `cad_angular_deflection` | `cad_max_tris_per_prop` | `cad_rho_max` (`tris / m^1.5`) | Matching BMesh `hero_segs` / `tube_segs` / `bevel_segs` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`low`** | `0.0050 m` | `0.70 rad` | `2,500` | `3,500` | `8` / `6` / `1 bevel` |
| **`standard`** *(default)* | `0.0032 m` | `0.45 rad` | `6,000` | `6,000` | `16` / `8` / `2 bevels` |
| **`high`** | `0.0020 m` | `0.32 rad` | `12,000` | `10,500` | `24` / `12` / `3 bevels` |
| **`ultra`** | `0.0010 m` | `0.22 rad` | `20,000` | `16,000` | `32` / `16` / `4 bevels` |

`cad_bridge.py` reads these exact values from `vflib.detail.resolve_detail_tier(detail_tier)` and applies tier-calibrated OpenCascade tessellation + optional tri-cap reduction cleanly so every CAD prop stays strictly inside the scene's cross-asset cohesion band (`P90/P10 <= 10–12×`).

---

## 3. Standard `cad_bridge.py` Pipeline (`1:1 m`, `+Z` Up), Shading Hygiene & Stacked Clearances

1. Author parametric parts in `.venv\Scripts\python.exe` with `build123d` (`mm` or `m`, strictly converted to **`1.0 unit = 1.0 m`** at export).
2. Read the asset's active tier (`vflib.detail.load_asset_detail_tier(asset_dir).name` or CLI `--detail-tier`) and export both parametric `.step` (for CAD archival/inspection) and watertight triangulated `.glb` via `engine/cad/cad_bridge.py`:
   ```python
   cad_bridge.export_cad_part(part, out_dir, "safety_bollard", detail_tier=tier.name)
   ```
3. **Stacked Sub-Part Clearance (`MIN_STACKED_PART_CLEARANCE_M = 0.002`) & Mesh Hygiene:**
   - Maintain **`>= 2 mm` (`MIN_STACKED_PART_CLEARANCE_M = 0.002`)** axial/surface clearance between stacked multi-material CAD sub-parts (e.g., forged wheel hub vs. drilled brake rotor vs. caliper) to prevent coplanar Z-fighting.
   - Run **`cad_bridge.check_mesh_hygiene(mesh, part_name=...)`** (catches degenerate zero-area triangles `< 1e-10 m²` and intra-mesh coplanar-overlapping triangle pairs) and **`cad_bridge.check_assembly_clearances(named_meshes, min_clearance=MIN_STACKED_PART_CLEARANCE_M)`** (both wired into `cad_bridge.inspect_mesh_file`).
4. Keep hardware pivots centered cleanly (`X=0, Y=0, Z_min=0.0000 m`) so Blender assembly scripts can spawn linked instances cleanly across buildings, decks, or hulls.
5. **Import & B-Rep Planar Shading Hygiene (`cad_bridge.import_cad_glb` + `apply_cad_shading_hygiene`):**
   - Import CAD `.glb` assemblies via **`cad_bridge.import_cad_glb(...)`** (or post-process any CAD object with **`cad_bridge.apply_cad_shading_hygiene(ob, sharp_angle_deg=30.0, planar_crease_deg=8.0, use_weighted_normals=True)`**), which detects multi-triangle coplanar B-Rep planar patches (exact planar normals — **eliminating Delaunay triangle-fan starburst shading bleed** on flat wheel hubs, drilled brake rotors, and flanges!) while preserving smooth curved fillets via `30°` `sharp_edge` creases + baked `WEIGHTED_NORMAL (FACE_AREA_WITH_ANGLE, keep_sharp=True)` and tagging `vf_cad_source = True`, `vf_detail_class = "cad_hardware"`.
   - `vflib.geo.import_cad_to_bmesh(...)` remains available for merging simple single-material B-Rep parts into a `bmesh` (always follow with `apply_cad_shading_hygiene` on the finalized CAD mesh).

---

## 4. Quality Guardrails

- **Wrap Edge Finishing & Inspect CAD Previews Before Assembly:** Wrap `fillet(part.edges(), radius=...)` / `chamfer()` in `try/except` on every major sub-assembly so edges aren't left razor-sharp, use lofting/sweeping between smooth cross-sections instead of stacking primitive boxes, keep fine tessellation (`tolerance` / `angular_tolerance`) calibrated to tier, and render `cad_bridge.render_cad_preview_sheet` + inspect `contact_sheet_topology.png` (Light-Gray Clay + Wireframe) so `topology-hygiene-audit` passes with `0` Steiner starburst poles and `0` needle slivers!
- **Never merge dense CAD props into sparse BMesh meshes:** Keep CAD hardware as separate linked instances (`vf_detail_class = "cad_hardware"`) — merging a CAD hose reel or bin into a low-poly workbench or streetlamp triggers `qa_check.py`'s **intra-mesh island density mixing (`> 15×`) HARD ERROR**!
- **Pass `audit_cad_sharp_creases` & `_run_fast_zfighting_check`:** `qa_check.py` hard-errors on smooth-shaded planar CAD faces bordering `>= 45°` unsharpened edges or corner-normal bleed `> 20°`, and on coplanar/cylindrical overlaps (`<= 2.5 mm`). Always run `import_cad_glb` / `apply_cad_shading_hygiene` and keep `>= 2 mm` stacked clearances.
- **Respect `include_roads=False`:** Do NOT generate or spawn street hydrants, parking meters, street trash bins, or streetlamp heads when `include_roads=False`.
- Check fillet radii stay strictly below half the thinnest adjacent wall thickness (`r_fillet < 0.45 * min_wall`) so OpenCascade Booleans never create inverted/zero-thickness shells.
- Verify imported GLB meshes show **`0` non-manifold edges**, **`0` negative signed-volume islands**, **exact meter scale (`scale=(1,1,1)`)**, and **PASS** `audit_detail_consistency` + `audit_cad_sharp_creases` in `vforge qa --detail-tier <tier>`.
- Group small repeating CAD utilities onto dedicated modular `vf_asset_set` groups (`2048x2048` PBR bake) or assign `DOWNWEIGHT_PARTS` only for tiny micro-screws/bolts inside larger hero hardware.
