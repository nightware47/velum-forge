---
name: velum-architecture-environments
description: Production standard for architectural landmarks, restaurants, commercial garages/shops, interiors, monolithic welded hard-surface walls (vflib.arch), usable hinged & animated bendable sectional bay doors (vflib.doors), hospitality furniture, signage, and opt-in streetscapes/botanicals in Blender 5.2+ using Velum Forge.
---

# Velum Architecture & Environments (v1.3)

Use this skill alongside `velum-3d-workflow` whenever building **buildings, restaurants, garages/auto shops, storefronts, interiors, patios, seating/tables, custom lighting/bars, signage, or opt-in streetscapes/landscaping**. Reference implementations: `examples/news_cafe_south_beach/`, `examples/auto_bay_customs_miami/`.

---

## 0. Mandatory Pre-Build Grill-Me Interview & Opt-In Site Toggles (ALL Default = OFF)

Before writing ANY architectural geometry code:
1. **Grill/Interview the User Concisely on Anything Unclear:** Confirm architectural style & materials, interior rooms/layout/equipment, which openings need working hinged doors or animated sectional bay doors (and swing direction/bay count), target **Detail Tier** (`low` 16 / `standard` 24 default / `high` 32 / `ultra` 48 + optional `detail_overrides`, and whether `--high-poly` uncapped is requested), and opt-in site/pipeline features.
2. **Reference-Photo Ask-User Policy:** Whenever reference photos are provided and the user did NOT explicitly mention them in their prompt, you **MUST** ask whether to include **Botanics** (`--botanics`), **Roads** (`--roads`), and **Variants** (`--variants`). Keep **LODs** (`--lods`) strictly OFF unless explicitly asked or toggled ON.
3. **Strict OFF-by-Default Site Boundaries:**
   - **`include_roads = False` (default):** Anchor exterior building walls, plinths, and finished floor slabs **flush at `Z = 0.0000 m`** with **ZERO road, curb, sidewalk, concrete apron, streetlamp, or fire hydrant**.
   - **`include_botanics = False` (default):** Generate **ZERO** trees, palms, planters, hedges, shrubs, vines, or flowers.
   - Only build streetscapes (`Z_ROAD`, `Z_SW`, curbs, apron, streetlamps) when `include_roads=True` (`--roads`), and only build 3D botanicals when `include_botanics=True` (`--botanics`).

---

## 1. Hard-Surface Welded Architecture Standard (`vflib.arch` — ZERO Box-Stacking `±4 mm` Staggers!)

Never stack disconnected overlapping wall boxes with `±4 mm` depth staggers, leave open parapet step-down gaps, poke rectangular slabs through curved corners, or paste fake doors onto unbroken walls. Author monolithic welded hard-surface architecture via **`vflib.arch`**:

1. **`Footprint2D` — Tangent-Filleted 2D Footprint & Clipped Single Slabs:**
   - `fp = arch.Footprint2D.from_corners([(x, y, fillet_r), ...], closed=True, arc_segs=tier.arch_fillet_segs)` replaces sharp corners (`fillet_r > 0`) with exact $G^1$ tangent circular arcs sharing welded vertices with straight walls (zero stepped Streamline Moderne corner ledges!).
   - `fp_inner = fp.offset(-wall_t, miter_limit=4.0)` computes exact mitered inner/outer offsets with concentric arc stations.
   - `fp_inner.extrude_slab(bm, z0, z1, inset=0.0, mat_top=..., mat_bot=..., mat_side=...)` builds **ONE** watertight floor slab, ceiling soffit, or roof deck strictly matching the curved inner footprint — permanently eliminating rectangular slab corner poke-throughs and multi-slab roof seam pinholes!
2. **`WallShellBuilder` — Monolithic Welded Walls, Stepped Parapets & Mandatory `OpeningRecord` Cutouts:**
   - Builds continuous all-quad manifold walls supporting variable/stepped parapet heights `z_top` with **welded vertical step-risers & closed roof bulkheads** (zero open parapet step-down cavities!).
   - **`opening = shell.add_opening(wall_id, s0, s1, z0, z1, kind="door"|"window"|"bay"|"vent", name=...) -> OpeningRecord`:** Cuts BOTH outer and inner wall faces and stitches **welded full-depth jamb/sill/header reveal quads** across straight runs AND curved corners.
   - **ZERO "Backdoors That Go Nowhere":** Every exterior/interior door, window, garage bay, and through-wall louver MUST bind to a real pierced `OpeningRecord` — never paste door slabs onto an unbroken solid wall (`audit_door_openings` hard-errors!).
   - **Arched/Circular/Angled Cutouts (`arch.apply_clean_boolean`):** When non-rectangular cutouts are needed, overshoot cutters past both wall faces by `±0.05 m` and use Blender 5.x `solver="MANIFOLD"` (auto-falling back to `"EXACT"` — NEVER removed `solver="FAST"`!).
3. **`arch.sweep_profile_along_path` — Continuous Mitered Trim, Eyebrows & Copings:**
   - Sweep closed 2D profiles (`[(d_out, dz), ...]`) with `up_lock="+Z"` along any open/closed `Footprint2D` for plinths, belt courses, Art Deco speedlines, curved eyebrows, parapet copings, and curbs — producing **1 welded mitered manifold** with zero stepped corner seams and zero downspout-through-molding clips.
4. **`arch.add_breeze_block_screen` — Single Flush Welded Pierced Masonry Screen:**
   - Generates an `M × N` pierced masonry grid (`style="quatrefoil"`, etc.) as **one flush welded manifold mesh** sharing boundary vertices (omitting internal hidden cell divider faces) — **ZERO checkerboard depth staggering!**
5. **Upgraded RMF `quadflow.add_spline_tube` + `arch.build_streetlight_fixture`:**
   - `quadflow.add_spline_tube` uses **Centripetal Catmull-Rom (`alpha=0.5`)** + **Wang (2008) Double-Reflection RMF** + fixed outward winding + optional constant-radius `fillet_radius` elbows + continuous cylindrical UVs (`preserve_uvs=True` so `smart_project` never shatters curved tubes into seams). Use `quadflow.add_pipe_socket_collar` at mechanical/pipe terminations.
   - When `--roads` is ON, use **`arch.build_streetlight_fixture(...)`**: wraps the curved arm base in a revolved cast mast-clamping collar at the outer pole wall (never piercing pole centerline/back face!) and enters the luminaire via a rear horizontal slip-fitter tenon strictly behind/above the separate `sc_role="neon"` LED diffuser (`audit_pipe_and_lamp_joints` enforces zero lens clipping!).
6. **`arch.finalize_hard_surface(ob, bevel_width=0.004, bevel_segs=tier.bevel_segs, sharp_angle_deg=35.0)`:**
   - Verified Blender 5.2+/5.3 shading stack: `BEVEL` (`limit_method='ANGLE'`, `miter_outer='MITER_ARC'`, `use_clamp_overlap=True`) -> `use_smooth=True` -> `me.set_sharp_from_angle(...)` -> `WEIGHTED_NORMAL` (`mode='FACE_AREA_WITH_ANGLE'`, `keep_sharp=True`) -> bake split normals -> `FIXED` triangulate. *(Never use deprecated `mesh.use_auto_smooth` or invalid `type="SMOOTH_BY_ANGLE"`!)*

---

## 2. Usable Hinged Doors & Animated Bendable Sectional Bay Doors (`vflib.doors`)

Never merge swinging doors into static glazing or fake half-open garage doors with broken static rectangles!

1. **Usable Hinged Doors (`vflib.doors.build_hinged_door_assembly`):**
   - **Mandatory `OpeningRecord` binding:** Cannot be placed without a real pierced wall opening.
   - **Strict Part Separation & Hinge Pivot:** Stationary frame/transom stays in `Architecture/DoorFrames`; each swinging leaf (`Door_<Name>_L`, `Door_<Name>_R`) exports as its **own separate object** with **Object Origin at the exact vertical hinge pin `(x_hinge, y_hinge, z_floor)`** (`vf_door_leaf=True`, `vf_opening_name=opening.name`, `vf_hinge_axis="+Z"`, `vf_movable=True`).
   - **Precision Clearances & Hardware:** `3 mm` jamb/head reveal, `6 mm` floor undercut, **`3–4 mm` double-door meeting gap + `12 mm` overlapping T-astragal/weatherstrip** on passive leaf (ZERO 40 mm gaps!), plus interior & exterior hardware (push/pull handles or crash bar).
   - **Animation & Roblox Export:** Authors Blender 5.2+/5.3 **Slotted Action** (`Action.slots.new` + `channelbag` — NOT deprecated `action.fcurves`!) and emits `SOCKET_Hinge_*` + `hinges` metadata for Roblox `HingeConstraint`/`Motor6D`.
2. **Animated Bendable Sectional Overhead Bay Doors (`vflib.doors.SectionalTrackPath` + `build_sectional_bay_door`):**
   - **Analytical Rigid-Chord Track Kinematics:** Solves `||Track(s_top) - Track(s_bot)|| == H_p` (with `H_p = (opening.height + 0.02) / panel_count`) via exact bisection along the 3-segment Vertical -> Quarter-Circle Elbow (`r_elbow`) -> Horizontal Overhead track. Panels stay 100% rigid, bend smoothly around the track elbow with zero hinge gap, and seal flush shut at floor & header at `open_fraction = 0.0` (never Curve Deform warping glass!).
   - **Dual-Target Rig & Export:** Outputs stationary `*_TrackAndOpener` mesh + Armature `*_Armature` (`Root` + `Bone_Panel_01..0N`, distinct from mesh names!) + separate skinned `*_Frame` and `*_Glass` (`sc_role="glass"`) meshes with 100% rigid 1-bone weights per panel + Blender 5.x Slotted Actions (`*_Open`, `*_Close`, frames `1..60`) pushed to NLA strips (`export_animations=True`, `export_animation_mode='NLA_TRACKS'`, `export_skins=True`) + `vf_bay_door_meta` / `bay_doors` manifest metadata for Roblox `.studio_setup.luau`!
   - Verified automatically by `integrity.audit_sectional_doors` at `open_fraction = 0.0 / 0.5 / 1.0`.

---

## 3. Datum Grounding, Obstacle Clearances & Window/Ceiling Integrity

- **Datum Strategy:**
  - When `include_roads=False`: `Z_FLOOR_EXT = 0.000` (walls/plinths rest strictly flush at `Z = 0.0000 m`), `Z_FLOOR_INT` (e.g. `0.000` or raised interior threshold), and explicit `Z_CEILING_INT` / `Z_ROOF` / `Z_PARAPET` datums.
  - When `include_roads=True`: define explicit `Z_ROAD = 0.000`, `Z_SW` (e.g. `0.152 m`), `Z_FLOOR_INT`, and `Z_CEILING_INT`.
- **Flush Contact (`qa_check.py` Refinement):** Distinct `vf_movable`/`vf_instanced` objects may rest flush at `0.000 m` directly on floor slabs without triggering back-to-back face warnings — never use `-2.5 mm` sinking hacks!
- **True Ceiling / Soffit Datum (`Z_CEILING_INT`):** Anchor all interior columns, crown moldings, pendants, and soffit downlights strictly flush to `Z_CEILING_INT` (`max_z <= Z_CEILING_INT`, `0.000 m` upward clipping!).
- **2D Obstacle Clearance Registry:** Track columns, awning posts, umbrella bases, bollards, and (when enabled) planters/trees in `list[(x, y, radius)]` and verify via `vflib.integrity.audit_grounding_and_clearances(...)`.
- **Zero Window/Wall Holes:** Seat every window/door frame cleanly inside its `OpeningRecord` spanning full `wall_t` with `>= 2–3 cm` rabbet overlap — zero daylight slits or air cavities.

---

## 4. Structural Joint Locks, Separate Light Bulbs & Sculpted Furniture

- **Footrails, Barstools & Handrails:** Use zero-twist `vflib.geo.add_torus_ring` + cast outer T-collars; connect barstool footrests with **4 radial spokes** anchored inside a turned hub collar (`r_in >= 0.024 m`, `r_end <= r_collar_center`) and bolt backrest arms onto beveled rear flanges.
- **Canonical Seating & Tables (NEVER Boxy Bricks or Floating-Leg Patio Chairs):** Use **`vflib.quadflow.add_parisian_bistro_chair`**, **`add_parisian_bistro_table`**, **`add_swivel_barstool`**, **`add_lounge_armchair`**, and **`add_channel_tufted_banquette`** (recessed wood toe-kick, 12-ring lofted waterfall seat, reclined gap-free S-curved vertical bolsters, beveled wood/brass wing cheeks). Give VIP/balcony/lobby lounge seating the same smooth RMF frames and lofted cushions (`add_lounge_armchair`) — never reuse patio chairs in VIP lounges or build brick couches!
- **Separate Emissive Bulb Mesh (`sc_role="neon"`) & Zero Ceiling/Wall Clipping on EVERY Light/Lamp:** Use `build_pendant_with_neon_bulb_meshes`, `build_recessed_downlight_with_neon_bulb_meshes`, `spawn_fixture_with_neon_bulb`, or `arch.build_streetlight_fixture` so EVERY glowing bulb/LED lens/flame is its own separate mesh object (`<Fixture>_Bulb`, `sc_role = "neon"`, `vf_is_bulb = True`, auto-excluded from PBR baking), with canopies/backplates flush (`+0.000 m`) against `Z_CEILING_INT` or wall face (`audit_lighting_fixtures`).
- **Framed Artworks & Mirrors:** Build 3-tier nested museum frames via stepped `vflib.quadflow.add_mitered_frame(..., front_inset=0.007, step_depth=0.009)` + recessed canvas/glass + overhead brass picture lights with separate `sc_role="neon"` bulbs.
- **Storefront Awnings:** Enforce downward pitch (`z_front < z_wall_mount`), anchor tension arms to headers, and clear operable doors/windows cleanly.

---

## 5. Opt-In Realistic 3D Botanicals (ONLY When `include_botanics=True` / `--botanics`)

Never add botanicals when `include_botanics=False`. When `--botanics` is ON, never use displaced icospheres or straight cone spokes:
- **Palms:** Curved tapered trunks (`add_spline_tube`) with sawtooth leaf-scar rings, woody crownshafts, curved pinnate fronds, and individual angled leaflets (`vflib.geo.add_curved_leaf`, `t_half >= 0.80 mm`).
- **Shade Trees & Bougainvillea/Planters:** Forked RMF boughs, layered leaf clusters, soil mounds below planter rims, and 3-bract blossoms (`add_bougainvillea_cluster`).
- **De-Confliction:** Run `vflib.geo.deconflict_botanical_islands` so overlapping leaves/bracts never Z-fight.

---

## 6. Detail Tiers, Hero Equipment Parity & Hard QA Consistency (`vflib.detail`)

Match architectural hero props, shop equipment (lifts, tool chests, compressors, workbenches), furniture, and CAD utility hardware cleanly to the active Detail Tier (`vflib.detail.load_asset_detail_tier(THIS_DIR)`):
- Tag every object with `ob["vf_detail_class"]` (`arch_shell`, `site_ground`, `glazing`, `neon_bulbs`, `botanicals`, `hero_prop`, `furniture`, `cad_hardware`, `secondary_prop`).
- **NEVER pair 14k–30k-tri CAD utility props with blocky unbeveled cube/cylinder workshop equipment!** Pass `detail_tier` into `cad_bridge.py` AND build hero equipment with beveled chassis, hydraulic rams, hose/cable splines, recessed drawer pulls, casters, and gauge bezels meeting the tier's `hero_rho_min` / `max_razor_ratio` / `min_n_eff` floors (`qa_check.py` fails with **HARD ERRORS** on boxiness, razor-edges, CAD bloat, `P90/P10` spread `> 10–12×`, or intra-mesh CAD+crude mixing `> 15×`!).
- Author quad-flow hero furniture/tableware with `quad_method="FIXED"` (`>= 80%` `Alt+J` via `verify_quad_flow`).

---

## 7. Modular Outliner Hierarchy, Linked Instancing & Dual-UV Signage

- Organize into semantic sub-collections (`vflib.geo.sub_collection`): `Architecture/Shell`, `Architecture/DoorFrames`, `Architecture/Doors`, `Architecture/BayDoors`, `Architecture/Windows`, `Interior/...`, `Lighting/...`, and (only if opted in) `Botanicals/...`, `Streetscape/...`.
- **NEVER merge movable furniture or swinging door leaves into structural walls/windows.** Stamp repeating assets as linked `Mesh` instances (`spawn_instance`, `vf_asset_set`, `vf_instanced = True`), split `> 20k`-tri merged objects into separate instances BEFORE lowering detail, and bake each `vf_asset_set` onto its own dedicated `2048x2048` 6-map atlas.
- **Dual-UV Signage & Lighting Hygiene:** Generate crisp 2D graphics (`textures_src/`) on `GraphicUV` (`add_uv_mapped_sign_plate`), keep matte canvas `Specular IOR Level` at `0.06–0.08`, and set `visible_glossy = False` on helper interior fill lights.

---

## 8. Mandatory Architectural QA, Macro Close-Ups & Strict Always-10/10 Review

- Run `vforge qa <build_script.py> --profile game --detail-tier <tier> --forward-axis +Y` (`--max-tris 300000`, or `--high-poly --max-tris 0` when High-Poly Uncapped is toggled ON, or `--profile roblox`).
- Visually inspect **6 mandatory macro close-up areas** alongside the 10-view contact sheets & multi-angle `ref_comparison.png` BEFORE declaring geometry complete or rating `10.0 / 10`:
  1. **Street-level / exterior hero angles** matched to reference photos (plus verifying `Z = 0.0000 m` clean base with zero apron/botanicals when those toggles are OFF).
  2. **Parapet step-downs, curved corners, roof-slab inner edge & molding miters** (zero open parapet holes, zero corner ledges, zero slab poke-throughs).
  3. **Hinged door leaves, rear service doors & sectional bay door elbow articulation** (real through-wall openings, `3–4 mm` double gap + T-astragal, flush closed bay seal & smooth curved-elbow articulation).
  4. **Furniture / barstool / workshop equipment detail macro** (cohesive tier bevels & silhouettes, locked joints, separate furniture instances).
  5. **Light fixture mounts + separate `sc_role="neon"` bulbs & (when `--roads` ON) streetlight pole collar + LED diffuser clearance** (zero ceiling or lens clipping!).
  6. **Window-to-wall reveal seams & breeze-block screens** (full-depth flush masonry, zero daylight slits, zero checkerboard stagger).
- Whenever Iterative Critic / Honest Rating is active, **NEVER stop or proceed to baking below `10.0 / 10`** (`0` QA errors, `0` QA warnings, `0` unresolved defects), and strictly respect active opt-in toggles!
