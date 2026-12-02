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
| Multi-cut industrial enclosures, precision gear teeth, countersunk fastener plates (`STEP` export needed) | Any hero prop where clean `Alt+J` (`>= 80%` quad recovery), `Subdivision Surface`, and `Decimate -> Un-Subdivide` are required |

**Why:** OpenCascade B-Rep exports Delaunay triangle fans across planar/filleted surfaces (`import_cad_to_bmesh`). That is ideal and watertight for machined metal hardware, but breaks manual loop selection, SubD smoothing, and `Un-Subdivide` on curved hospitality furniture and tableware.

---

## 2. Mandatory Detail-Tier Calibration (`vflib.detail` + `cad_bridge.py`)

**Never export small CAD utility props at unchecked tight deflections (`0.0009 m / 0.16`)!** Tight default deflections turn tiny bollards, brake rotors, and trash bins into `14k–37k`-tri dense meshes (`19,000–42,000 tris/m²`), causing **100×–500× detail disparities** next to BMesh workshop equipment and triggering **HARD QA ERRORS** in `qa_check.py`!

Always pass **`detail_tier`** (`"low"`, `"standard"`, `"high"`, `"ultra"`, matching `asset_spec.json` / `vflib.detail.load_asset_detail_tier`) into `cad_bridge.export_cad_part(...)`, `cad_bridge.export_cad_assembly(...)`, and `cad_bridge.step_to_glb(...)`:

| Detail Tier (`--detail-tier`) | `cad_linear_deflection` | `cad_angular_deflection` | `cad_max_tris_per_prop` | `cad_rho_max` (`tris / m^1.5`) | Matching BMesh `hero_segs` / `tube_segs` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **`low`** | `0.0040 m` | `0.55 rad` | `3,500` | `3,500` | `16` / `8` |
| **`standard`** *(default)* | `0.0025 m` | `0.40 rad` | `8,000` | `7,000` | `24` / `12` |
| **`high`** | `0.0012 m` | `0.28 rad` | `16,000` | `12,000` | `32` / `16` |
| **`ultra`** | `0.0006 m` | `0.18 rad` | `30,000` | `20,000` | `48` / `24` |

`cad_bridge.py` reads these exact values from `vflib.detail.resolve_detail_tier(detail_tier)` and applies tier-calibrated OpenCascade tessellation + optional tri-cap reduction cleanly so every CAD prop stays strictly inside the scene's cross-asset cohesion band (`P90/P10 <= 10–12×`).

---

## 3. Standard `cad_bridge.py` Pipeline (`1:1 m`, `+Z` Up)

1. Author parametric parts in `.venv\Scripts\python.exe` with `build123d` (`mm` or `m`, strictly converted to **`1.0 unit = 1.0 m`** at export).
2. Read the asset's active tier (`vflib.detail.load_asset_detail_tier(asset_dir).name` or CLI `--detail-tier`) and export both parametric `.step` (for CAD archival/inspection) and watertight triangulated `.glb` via `engine/cad/cad_bridge.py`:
   ```python
   cad_bridge.export_cad_part(part, out_dir, "safety_bollard", detail_tier=tier.name)
   ```
3. Keep hardware pivots centered cleanly (`X=0, Y=0, Z_min=0.0000 m`) so Blender assembly scripts can spawn linked instances cleanly across buildings, decks, or hulls.
4. Import into Blender via `vflib.geo.import_cad_to_bmesh(...)` (ensures outward signed-volume normals, `quad_method="FIXED"`, clean material slot mapping, `vf_asset_set`, and `vf_detail_class = "cad_hardware"`).

---

## 4. Quality Guardrails

- **Never merge dense CAD props into sparse BMesh meshes:** Keep CAD hardware as separate linked instances (`vf_detail_class = "cad_hardware"`) — merging a CAD hose reel or bin into a low-poly workbench or streetlamp triggers `qa_check.py`'s **intra-mesh island density mixing (`> 15×`) HARD ERROR**!
- **Respect `include_roads=False`:** Do NOT generate or spawn street hydrants, parking meters, street trash bins, or streetlamp heads when `include_roads=False`.
- Check fillet radii stay strictly below half the thinnest adjacent wall thickness (`r_fillet < 0.45 * min_wall`) so OpenCascade Booleans never create inverted/zero-thickness shells.
- Verify imported GLB meshes show **`0` non-manifold edges**, **`0` negative signed-volume islands**, **exact meter scale (`scale=(1,1,1)`)**, and **PASS** `audit_detail_consistency` in `vforge qa --detail-tier <tier>`.
- Group small repeating CAD utilities onto dedicated modular `vf_asset_set` groups (`2048x2048` PBR bake) or assign `DOWNWEIGHT_PARTS` only for tiny micro-screws/bolts inside larger hero hardware.
