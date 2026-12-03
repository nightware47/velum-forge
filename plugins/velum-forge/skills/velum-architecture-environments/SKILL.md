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
2. **`WallShellBuilder` — Monolithic Welded Walls, Perpendicular Openings, Stepped Parapets & Mandatory `OpeningRecord` Cutouts:**
   - Builds continuous all-quad manifold walls supporting variable/stepped parapet heights `z_top` with **welded vertical step-risers & closed roof bulkheads** (zero open parapet step-down cavities!).
   - **Perpendicular Opening & Step Projection (`WallShellBuilder._sample_pair_at_s`):** Projects straight-wall opening jambs and parapet step risers perpendicularly inward (`p_out - normal_out * wall_t`), permanently eliminating diagonal corner skew on rear doors, bay openings, and parapet steps (while keeping mitered corners & concentric arcs exact). Exposes `OpeningRecord.u_axis` and `Footprint2D.extract_subpath(s0, s1)`.
   - **`opening = shell.add_opening(wall_id, s0, s1, z0, z1, kind="door"|"window"|"bay"|"vent", name=...) -> OpeningRecord`:** Cuts BOTH outer and inner wall faces and stitches **welded full-depth jamb/sill/header reveal quads** across straight runs AND curved corners.
   - **ZERO "Backdoors That Go Nowhere":** Every exterior/interior door, window, garage bay, and through-wall louver MUST bind to a real pierced `OpeningRecord` — never paste door slabs onto an unbroken solid wall (`audit_door_openings` hard-errors!).
   - **Arched/Circular/Angled Cutouts (`arch.apply_clean_boolean`):** When non-rectangular cutouts are needed, overshoot cutters past both wall faces by `±0.05 m` and use Blender 5.x `solver="MANIFOLD"` (auto-falling back to `"EXACT"` — NEVER removed `solver="FAST"`!).
3. **Opening/Vent-Aware Continuous Trim, Louver Vents, Stepped Coping Flashing, Flush Plinths, Supported Pilasters & Rooftop HVAC:**
   - **Belt Courses & Moldings (`arch.add_horizontal_trim` / `arch.sweep_profile_along_path(..., openings=..., exclusion_zones=..., clearance_margin=0.020)`):** Sweep closed 2D profiles (`[(d_out, dz), ...]`) with `up_lock="+Z"` along any open/closed `Footprint2D` while automatically splitting cleanly around doors, windows, and registered exclusion zones (`WallShellBuilder.add_exclusion_zone`) — producing welded mitered manifolds with zero trim-through-vent or trim-through-door intersections (`audit_trim_and_opening_clearances`).
   - **Wall Louver Vents (`arch.add_wall_louver_vent` / `add_wall_louver_vent_bmesh`):** Builds flush-seated louvered wall vents tagged `vf_arch_role="wall_vent"` and automatically registers an exclusion zone so belt courses break cleanly around every vent.
   - **Watertight Stepped Parapet Coping (`WallShellBuilder.build_parapet_coping` / `arch.build_parapet_coping`):** Automatically emits watertight vertical return coping flashing saddles across every `z_low -> z_high` parapet step (tagged `vf_arch_role="parapet_coping"`), eliminating overhanging coping ends (`<= 40 mm`) and unclosed parapet transitions (`<= 50 mm`).
   - **Flush Grounded Plinths & Supported Pilasters (`arch.add_plinth(ground_z=...)` & `arch.add_facade_pilasters`):** Builds square flush plinths (`min_z == ground_z - embed_below`, tagged `vf_arch_role="plinth"`, floating error `<= 3 mm`). `add_facade_pilasters` (`vf_arch_role="pilaster"`) automatically enforces `plinth_proj >= pilaster_proj + 12 mm` — or, when a plinth is thinner, automatically emits a grounded wrapped pedestal down to `ground_z` so pilasters NEVER cantilever in mid-air (`<= 10 mm`).
   - **Zero-Z-Fighting Rooftop HVAC (`arch.add_rooftop_hvac_unit` / `add_rooftop_hvac_bmesh`):** Builds true hollow all-quad pierced top-deck fan wells, `>= 18 mm` stepped radial shroud collars clear of well walls, recessed dark well floors, separate central motor hub + spider arms + 5 pitched axial fan blades, concentric wire guards + stepped crossbars, side coil louvers, and grounded steel curb skids (tagged `vf_arch_role="rooftop_hvac"` — zero cylindrical/coplanar Z-fighting!).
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
   - **Mandatory `OpeningRecord` binding:** Derives frame & leaves strictly from `OpeningRecord` on all wall orientations (`+Y`, `-Y`, `+X`, `-X`, angled) and tags `vf_door_id`, `vf_door_role` (`"frame"|"leaf"`), `vf_opening_center`, `vf_opening_width`, and `vf_opening_height` for 3D `audit_door_openings`.
   - **Strict Part Separation & Hinge Pivot:** Stationary frame/transom stays in `Architecture/DoorFrames`; each swinging leaf (`Door_<Name>_L`, `Door_<Name>_R`) exports as its **own separate object** with **Object Origin at the exact vertical hinge pin `(x_hinge, y_hinge, z_floor)`** (`vf_door_leaf=True`, `vf_opening_name=opening.name`, `vf_hinge_axis="+Z"`, `vf_movable=True`).
   - **Precision Casing Overlap, Clearances & Hardware:** Includes exterior & interior perimeter casing trim flanges (`24 mm` overlap `>= 18 mm`, overall wrap `wall_t + 36 mm`), exact `3 mm` jamb/head reveal (`audit_door_openings` enforces center offset `<= 6 mm`, cutout gap `<= 2 mm`, leaf-to-jamb `<= 10 mm`), `6 mm` floor undercut, **`3–4 mm` double-door meeting gap + `12 mm` overlapping T-astragal/weatherstrip** on passive leaf (ZERO 40 mm gaps!), plus interior & exterior hardware (push/pull handles or crash bar).
   - **Animation & Roblox Export:** Authors Blender 5.2+/5.3 **Slotted Action** (`Action.slots.new` + `channelbag` — NOT deprecated `action.fcurves`!) and emits `SOCKET_Hinge_*` + `hinges` metadata for Roblox `HingeConstraint`/`Motor6D`.
2. **Animated Bendable Sectional Overhead Bay Doors (`vflib.doors.SectionalTrackPath` + `build_sectional_bay_door` + `activate_bay_door_action`):**
   - **Analytical Rigid-Chord Track Kinematics:** Solves `||Track(s_top) - Track(s_bot)|| == H_p` (with `H_p = (opening.height + 0.02) / panel_count`, `panel_gap_z = 0.003 m`) via exact bisection along the 3-segment Vertical -> Quarter-Circle Elbow (`r_elbow`) -> Horizontal Overhead track. Coaxial rollers stay `<= 3.3 mm` from the track spline across the elbow; panels stay 100% rigid and seal flush shut at `open_fraction = 0.0` (never Curve Deform warping glass!).
   - **Zero-Drift Skinning & Blender 5.3 NLA Evaluation:** Outputs stationary `*_TrackAndOpener` mesh + Armature `*_Armature` (`Root` + `Bone_Panel_01..0N`, distinct from mesh names!) + separate skinned `*_Frame` and `*_Glass` (`sc_role="glass"`) meshes with **identity `matrix_parent_inverse`**, **locked child transforms (`lock_location/rotation/scale = True`)**, persisted `vf_panel_idx` (`POINT` int attribute) with `0` unweighted vertices, and Blender 5.3 NLA `Open`/`Close` strips (`influence=1.0`, `blend_type="REPLACE"`, `extrapolation="HOLD"`, `ad.use_nla=True`, refreshed via `activate_bay_door_action`) + `vf_bay_door_id`, `vf_bay_role`, `vf_bay_track_points`, and Roblox `bay_doors` manifest metadata.
   - Verified automatically across **5 depsgraph frames (`t = 0.0, 0.25, 0.50, 0.75, 1.0`)** by `integrity.audit_sectional_doors` (`Glass` drift `<= 6 mm`, panel separation `<= 12 mm`, track deviation `<= 30 mm`). **Preserve `ARMATURE` modifiers & vertex groups through Stage 5 baking!**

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

## 8. Mandatory All-4-Sides + Back-Side (`-Y`) Audit Sheet (`contact_sheet_arch_audit.png`) & Strict Always-10/10 Review

- Run `vforge qa <build_script.py> --profile game --detail-tier <tier> --forward-axis +Y` (`--max-tris 300000`, or `--high-poly --max-tris 0` when High-Poly Uncapped is toggled ON, or `--profile roblox`).
- **HARD QA ERROR Gates Enforced Automatically (`qa_check.py` + `vflib.integrity`):**
  - 5-frame depsgraph `audit_sectional_doors` (`Glass` drift `<= 6 mm`, panel separation `<= 12 mm`, track deviation `<= 30 mm`, active `ARMATURE` mod + vertex groups + `0` unweighted verts).
  - 3D `audit_door_openings` (center offset `<= 6 mm`, bare cutout gap `<= 2 mm`, wall intrusion `<= 8 mm`, diagonal jamb skew `<= 8 mm`, leaf-to-jamb `<= 10 mm`, double-door gap `<= 6 mm`).
  - `audit_trim_and_opening_clearances` (belt courses/canopy rods vs wall louver vents & clear openings).
  - `audit_wall_continuity` (floating plinth `<= 3 mm`, cantilevered pilaster `<= 10 mm`, overhanging coping `<= 40 mm`, unclosed stepped parapet `<= 50 mm`).
  - `audit_cad_sharp_creases` (smooth-shaded planar CAD star shading) + `_run_fast_zfighting_check` (cylindrical & planar coplanar overlap).
- **MANDATORY ALL-4-SIDES & BACK-SIDE (`-Y`) INSPECTION (`contact_sheet_arch_audit.png`):** **NEVER verify only front/3/4 hero views!** `qa_pipeline.py` + `compose_sheet.py` automatically generate **`contact_sheet_arch_audit.png`** (`3360px+` wide, recorded as `arch_audit_sheet` in `qa_report.json`) alongside `contact_sheet_material.png`, `contact_sheet_diagnostic.png`, and multi-angle `ref_comparison.png`. Agents **MUST** visually inspect ALL 4 sections of `contact_sheet_arch_audit.png` BEFORE approving any building or rating `10.0 / 10`:
  1. **All 4 full-frame exterior elevations:** `FRONT (+Y)`, **`BACK (-Y) [MANDATORY]`**, `LEFT (-X)`, and `RIGHT (+X)` (verifying `Z = 0.0000 m` flush plinths, pilasters, stepped parapets, rear vents, and zero apron/botanicals when those toggles are OFF).
  2. **Exterior + Interior close-ups of EVERY hinged door (explicitly including `[REAR]` doors):** real through-wall cutouts, `24 mm` casing overlap, `3 mm` reveal, `3–4 mm` double-door gap + T-astragal, zero daylight slits.
  3. **3-frame sectional bay door interior animation strip (`t=0.0 Closed`, `t=0.5 Mid-Bend`, `t=1.0 Open`):** verifying rigid panels bending smoothly around the track elbow with zero detached glass and flush closed seal.
  4. **Unobstructed architectural & hardware macros:** Rear Vents & Belt Course (zero trim slicing), Rooftop HVAC Shroud & Hub (zero Z-fighting), Stepped Parapet & Coping (watertight vertical return flashing), Plinth & Pilaster Base (grounded, zero cantilevers), CAD Hardware (clean planar normals), plus light mounts/separate `sc_role="neon"` bulbs & furniture/equipment detail parity.
- Whenever Iterative Critic / Honest Rating is active, **NEVER stop or proceed to baking below `10.0 / 10`** (`0` QA errors, `0` QA warnings, `0` unresolved defects), and strictly respect active opt-in toggles!
