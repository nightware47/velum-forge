# Velum Forge — Weapon Part Engineering Presets & First-Try Playbook (Non-Copy-Paste)

> **CRITICAL:** STRICT NON-COPY-PASTE ENGINEERING GUIDE: Each Weapon Part Preset below defines topology strategy, Stage 0 RGB ZOOM vs NB3 NORMAL reading rules, `vflib.weapons` primitive selection, `material_class` crease angle (< 38 deg), mechanical clearances, and anti-pitfalls. NEVER copy-paste dimensions, cross-sections, bevel widths, rail lengths, slot counts, or attachment shapes from another firearm (e.g. CMP 9). Measure EVERY proportion, chamfer angle, curve, and hardware count directly from the active weapon's Stage 0 references and `asset_brief.json`.

Programmatic source of truth: [`velum_forge/genres/weapon_part_presets.py`](../../../../velum_forge/genres/weapon_part_presets.py) (automatically wired into `asset_brief.json`, `PROPORTION_SHEET.md`, and `vforge brief` handoff prompts for `--kind weapon`).

---

## 1. Universal First-Try Engineering Contracts (Learned From Production Audits)

### A. Anti-Z-Fighting & Mechanical Clearance Contract (`vflib.weapons.CLEARANCE_CONTRACT_M`)

| Interface / Seam | Minimum Clearance | Why It Prevents Multi-Pass QA Debugging |
|---|---|---|
| Same-facing outer shells, roofs, skirts, receiver/BCG walls | **`>= 1.2 mm`** (`0.0012 m`) | Strictly clears `qa_check` `zf_eps = 1.0 mm` so co-directional outer skins never trigger Z-fighting |
| Anti-parallel inner/overlap seams (e.g. skirt underside vs flank bottom) | **`>= 0.7 mm`** (`0.0007 m`) | Strictly clears `qa_check` `anti_eps = 0.5 mm` |
| Control-pad recessed pocket reveal (bolt catch, mag release, selector) | **`>= 1.2 mm`** (`0.0012 m`) | Crisp physical shadow gap with zero bevel-lip clipping |
| Flat margin around Safe/Semi/Auto pictograms & factory rollmarks | **`>= 4.0 mm`** (`0.0040 m`) | Keeps `GraphicUV` markings crisp and ensures recessed pocket floors stay inside `|x|` projection threshold |
| Optic flip-cap hinge knuckles / rail-clamp cheeks to main tube | **`>= 1.2 mm`** (`0.0012 m`) | Eliminates clamp-to-tube and rail-end Z-fighting |
| Internal FCG cavity (trigger shoe, hammer, BCG to inner walls) | **`>= 2.0 mm`** (`0.0020 m`) | Clean field-strip and animated cycling with zero clipping |

### B. Detail-Tier Radial Segment Contract (`vflib.weapons.tier_segs()` / `tier_corner_segs()`)

Never hardcode `segs=28` or `corner_segs=3` across all tiers — exceeding `hero_segs` or dropping below `min_n_eff` fails `detail-consistency`! Always call `vflib.weapons.tier_segs()` and `tier_corner_segs()` (`low=8/1`, `standard=16/3`, `high=24/5`, `ultra=32/7`).

| Detail Tier | `hero_segs` (`tier_segs()`) | `min_n_eff` Floor | `buttpad_corner_segs` (`tier_corner_segs()`) | Default `bevel_segs` |
|---|---:|---:|---:|---:|
| `low` | `8` | `6` | `1` (`8` ring verts) | `1` |
| `standard` | `16` | `12` | `3` (`16` ring verts) | `2` |
| `high` | `24` | `16` | `5` (`24` ring verts) | `3` |
| `ultra` | `32` | `24` | `7` (`32` ring verts) | `4` |

### C. Per-Material Sharp-Edge Thresholds (`vflib.weapons.MATERIAL_SHARP_DEG` — ALL `< 38°`)

Never pass `sharp_deg >= 38.0` (trips `topology-hygiene-audit` `smooth_kink_deg = 38°`). Always finish every weapon part with `weapons.finalize_quad_weapon_part(..., material_class=...)` + `WEIGHTED_NORMAL`:

- **`cnc_billet` (`28.0°`)** — Machined aluminum uppers, slides, handguards, Picatinny rails, optic bodies, BUIS, BCG, melee blades.
- **`forged_cast` (`33.0°`)** — Forged/cast lowers, magwells, controls, magazines, hybrid metal+polymer stocks (prevents planar clamp star-shading bleed!).
- **`turned_cylinder` (`36.0°`)** — Revolved hollow barrels, suppressors, flash hiders, brakes, cylindrical optic tubes.
- **`polymer_molded` (`37.0°`)** — Injection-molded ergonomic pistol grips, vertical/angled foregrips, pure-polymer stocks, concave flip caps.
- **`rubber_pad` (`37.5°`)** — Curved fluted rubber shoulder buttpads and cheek pads.

### D. Viewport Framing & Standalone Render Hygiene

1. **Always save `.blend` files via `vflib.core.save_blend_framed(filepath)`** so every 3D viewport across all 11 Project Americas workspaces frames the `1:1 m` weapon cleanly instead of opening `398 m` away!
2. **Standalone showcase/render scripts** MUST auto-open their target `<slug>.blend` when expected meshes are absent from `bpy.data.objects` and exit non-zero if required meshes are still missing (never silently render blank gray frames!).
3. **Directory-friendly QA:** `vforge qa <asset_dir>` auto-resolves `<asset_dir>/<slug>.blend` (or primary non-baked `.blend`) automatically.

---

## 2. The 12 Modular Weapon Part Engineering Presets

### `upper_receiver` — Upper Receiver / Slide / Monolithic Chassis
- **Socket:** `Core` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Read `NB3 NORMAL` first to separate flat machined flank slabs (`#8080FF`) from chamfered upper/lower shoulders, scalloped lightening cuts, and stepped ejection bezels.
  - Verify exact serration/chevron count, ejection-port corner radii, brass deflector geometry, and Picatinny slot count strictly on `RGB ZOOM`.
  - Measure overall receiver height/length from the invariant core datum (bore centerline to top rail deck) before adding stocks or handguards.
- **Rigid Hard-Surface Topology Strategy:**
  - Author the entire sculpted upper billet hull as ONE continuous shared-vertex shell via `add_quad_sculpted_milled_shell_y(..., preserve_bay_loops=True, max_quad_aspect=8.0, local_loop_termination=True, dissolve_flat_loops=True, seal_front_bulkhead=True, seal_rear_bulkhead=True, recessed_front_cap_m=0.0014, front_bore_r=...)` using `build_even_thickness_hollow_shell_profile` + `project_rim_ring_coplanar` (and Complex Solidify `add_complex_solidify` `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT` if solidifying — NEVER `SIMPLE`!) so inner walls stay evenly thick, sealed/bored recessed bulkheads pass `0` non-manifold edges, and end rims stay `0.0000 mm` flush (`shell-rim-alignment-audit`).
  - Preserve full-height structural bay-boundary loops (`preserve_bay_boundaries=True`, `max_quad_aspect <= 8.0` — ZERO wrapped needle quads, enforced by `elongated-face-audit`) while terminating real 3D `chevron_band`, `left_pockets`, and uniform-fillet stepped-bezel through-wall ejection ports (`consistent_rounded_cutout_2d` + `offset_closed_poly_2d`) cleanly via `quadflow.emit_local_density_transition` (`3->1`/`4->2`/`3->2`/`2->1`) and `quadflow.dissolve_redundant_coplanar_loops` — NEVER strip 3D chevrons, pockets, or bevels to dodge QA (`weapon-craft-detail-audit` hard-fails stripped `< 220`-face blank bricks!).
  - Weld the top Picatinny rail directly into the receiver deck as ONE watertight manifold island via `weapons.add_welded_picatinny_rail_on_shell_y` / `add_quad_picatinny_rail_y(..., monolithic_lugs=True, two_quad_end_caps=True)` with exact 2-quad convex flat end caps (`quadflow.cap_concave_rail_profile_2quads` — ZERO `-0.6 mm` submerged loose rail spines, ZERO loose lug islands, ZERO folded inverted-normal concave cap triangles, enforced by `intra-mesh-clipping-audit`!).
  - Meet ALL mating shells (`Upper <-> Handguard`, `Upper <-> Lower`, `Upper <-> StockAdapter`) at EXACT `0.0000 mm` outer perimeter contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`) with `recessed_front_cap_m`/`recessed_rear_cap_m` (`1.2–2.0 mm` conical internal end-cap recess) + internal interlocking sleeve/rail spline + `compute_split_rail_phase_origin(split_y)` + shared `vf_continuous_seam_group` (`vf_monolithic_shell=True`, `vf_surface_type='rigid_hard_surface'`) so `mating-profile-continuity`, `seam-light-leak-audit`, `corner-fillet-audit`, `weapon-craft-detail-audit`, and `control-clipping-audit` pass cleanly!
- **Recommended `vflib.weapons` / `vflib.quadflow` Primitives:** `vflib.weapons.add_quad_sculpted_milled_shell_y`, `vflib.weapons.add_quad_recessed_chevron_grooves_yz`, `vflib.weapons.add_welded_picatinny_rail_on_shell_y`, `vflib.quadflow.cap_concave_rail_profile_2quads`, `vflib.quadflow.build_even_thickness_hollow_shell_profile`, `vflib.quadflow.project_rim_ring_coplanar`, `vflib.quadflow.add_complex_solidify`, `vflib.quadflow.consistent_rounded_cutout_2d`, `vflib.quadflow.offset_closed_poly_2d`, `vflib.quadflow.dissolve_redundant_coplanar_loops`, `vflib.weapons.compute_split_rail_phase_origin`, `vflib.weapons.add_quad_picatinny_rail_y`, `vflib.weapons.add_quad_rear_1913_rail_z`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Match outer cross-section half-width and top rail base height flush (`<= 0.6 mm` step) with ALL mating Handguard options at EXACT `0.0000 mm` outer contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`), using `1.2–2.0 mm` recessed conical internal end-caps + internal interlocking backing sleeve/rail spline (`>= 1.2 mm` inward of outer walls) -> `0` daylight slits, `0` B2B, `0` ZF!
  - Maintain `>= 1.2 mm` internal receiver cavity clearance around the Bolt Carrier Group (BCG) across the entire ejection-port stroke.
  - Keep `>= 0.7 mm` (`anti_parallel_min_mm`) clearance on internal non-shared seams so zero B2B warnings occur.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER strip 3D chevrons, recessed pockets, or chamfer bevels down to a blank rectangular brick to dodge QA (`weapon-craft-detail-audit` hard-fails `< 220`-face or zero-bevel receivers!).
  - NEVER leave open front/rear receiver cavities, stray internal floating cubes/sleeves poking out of end-caps (`control-clipping-audit`), full-perimeter chevron/pocket roof loop spam (`redundant-loop-audit`), or chopped uneven ejection-port corner fillets (`corner-fillet-audit`).
  - NEVER leave `0.3–0.6 mm` outer parting air slits or levitate Picatinny rail decks `+0.6 mm` above the crown to avoid B2B/ZF (creates ugly black vertical slits and T-holes under the rail — caught immediately by `seam-light-leak-audit` and `ORTHO BACKLIT SEAM AUDIT`!).
  - NEVER stack separate disconnected roof, side wall, and lower skirt prisms on top of each other (creates harsh specular seams and boxy shading — always weld into ONE continuous shared-vertex shell!).
  - NEVER offset Handguard wider than Upper or gap the top Picatinny rail spine by `> 0.15 mm` at the split seam to dodge Z-fighting.
  - NEVER glue raised vertical bars onto a flat wall instead of cutting true recessed `chevron_band` / slide serrations, and NEVER close the ejection port with a fake black sticker.

### `lower_receiver` — Lower Receiver / Frame / Magwell & Trigger Guard
- **Socket:** `Core_Lower` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Inspect `NB3 NORMAL` to distinguish recessed trapezoidal/stepped lightening pockets and control channels from flush forged flats and flared magwell chamfers.
  - Read `RGB ZOOM` to map exact rollmark/engraving zones, Safe/Semi/Auto pictogram positions, takedown-pin bosses, integral trigger-guard sweep radii, and grip-tang knuckle undercut.
  - Yaw Guardrail: never carve an exaggerated 50 deg front bevel onto a square-front magwell solely because a slightly yawed side photo shows a thin cyan `-X` strip.
- **Rigid Hard-Surface Topology Strategy:**
  - Author the sculpted billet lower as ONE single watertight manifold island via `add_quad_monolithic_lower_chassis(bm, y_bounds, z_top, *, w_half=..., body_height=..., magwell_drop=..., magwell_cant_deg=..., magwell_flare=..., include_trigger_guard=True, include_side_pockets=True, include_mag_release_fence=True, include_takedown_bosses=True)` — unifying flared beveled magwell, recessed side lightening/rollmark pockets, zero-gap integral curved trigger guard, rear grip-tang shoulder with knuckle undercut, and zero-twist takedown bosses (`0E/0W` across `weapon-craft-detail-audit`, `datum-planarity-audit`, and `elongated-face-audit`)!
  - For custom multi-wall billet lowers, author each side wall via `add_quad_milled_wall_yz(..., preserve_bay_loops=True, max_quad_aspect=8.0, local_loop_termination=True, dissolve_flat_loops=True)` and weld the solid billet FCG floor, integral trigger guard bow, flared magwell funnel (`rounded_profile_ring_2d(..., segs_per_corner=2)` + `add_quad_loft_rings`), and rear grip-tang shoulder cleanly at `0.0000 mm` (`snap_verts_to_bmesh_surface` / `quadflow.weld_mesh_islands_manifold` -> `0` intra-mesh BVH self-intersections, `intra-mesh-clipping-audit`, `dissolve_redundant_coplanar_loops(..., preserve_bay_boundaries=True, max_quad_aspect=8.0)`).
  - Preserve multi-tier stepped billet reliefs without flattening or stripping down to a flat box (`weapon-craft-detail-audit`), keep flush outer counterbore seats (never inner-wall-punching bosses or floating dust-seal sticks), and keep the FCG pocket hollow so the separate pivoted `*_Trigger` and internal hammer sit cleanly inside without clipping side walls.
- **Recommended `vflib.weapons` / `vflib.quadflow` Primitives:** `vflib.weapons.add_quad_monolithic_lower_chassis`, `vflib.weapons.add_quad_milled_wall_yz`, `vflib.quadflow.snap_verts_to_bmesh_surface`, `vflib.quadflow.dissolve_redundant_coplanar_loops`, `vflib.weapons.rounded_profile_ring_2d`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_beveled_strut_yz`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')`
- **Clearance Rules:**
  - Keep `>= 4.0 mm` (`pictogram_margin_mm`) flat margin around Safe/Semi/Auto pictograms and rollmarks, and keep recessed pocket floors inside the `GraphicUV` `|x|` projection band so markings never clip or project onto bevel lips.
  - Maintain `>= 1.2 mm` pocket reveal clearance around bolt-catch paddles, mag-release buttons, and selector drums, with ZERO non-axle control geometry piercing through the inner receiver wall (`control-clipping-audit`).
  - Maintain `>= 2.0 mm` (`trigger_fcg_gap_mm`) clearance between inner lower walls and internal hammer/trigger linkages, and `>= 4.5 mm` clearance between trigger toe and inner trigger-guard floor.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER ship a stripped blank-brick lower receiver (`< 220` faces or zero bevels/pockets — hard-failed immediately by `weapon-craft-detail-audit`!).
  - NEVER leave floating vertical air gaps above the trigger guard, detached front gusset blocks, missing rear grip-tang shoulders behind the trigger guard, or inner-wall-punching bosses/dust-seal sticks (`seam-gap-audit`, `control-clipping-audit`).
  - NEVER build a lower receiver from flat un-beveled `bevel_end=0.0` slabs or stack +/-4 mm offset plates for lightening cuts.
  - NEVER let rollmark decals straddle a pocket lip or lose crispness due to low UV texel allocation.
  - NEVER merge the removable pistol grip, magazine, or articulated controls (`*_Trigger`, `*_SafetySelector`, `*_BoltCatch`, `*_MagRelease`, `*_TakedownPins`) into the lower receiver or a combined `*_Controls` blob (`weapon-rig-separation-audit`).

### `handguard_forend` — Handguard / Free-Float Shroud / Pump Forend
- **Socket:** `SOCKET_Handguard` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Use `NB3 NORMAL` to read exact cross-section facets (octagonal 45 deg shoulders, asymmetric lower chamfers, countersunk slot lips, or rounded ribbed pump forends).
  - ALWAYS count exact M-LOK / KeyMod / vent slots, anti-rotation tabs, and front chin cutback geometry on `RGB ZOOM`.
  - Check cross-reference variants (`Standard` vs `K-compact` length) before locking handguard length and under-rail span.
- **Rigid Hard-Surface Topology Strategy:**
  - Use `add_perforated_octagonal_handguard(..., use_concentric_bay_grid=True, even_wall_offset=True, coplanar_end_rims=True, slot_corner_radius=..., slot_corner_segs=3, slot_style='mlok'|'keymod'|'rect_rounded', slot_countersink=..., front_chin_cutback=..., lower_vents=True, lower_slot_count=..., lower_slot_style='rect_rounded'|'mlok'|'slanted_vent'|'keymod', bottom_slots=..., upper_crown_xz=..., dissolve_flat_loops=True)` built on **`quadflow.emit_cutout_concentric_bay_grid`** — `0E/0W` verified with KeyMod, M-LOK, slanted/KeyMod lower cooling vents, countersinks, angled front chin cutback, and `upper_crown_xz` station matching (`starburst-fan-audit`, `elongated-face-audit`, `weapon-craft-detail-audit`)!
  - Compute inner octagonal hollow walls via **`quadflow.build_even_thickness_hollow_shell_profile`** (exact perpendicular wall thickness — zero `sqrt(2)` 45° chamfer distortion!) + **`quadflow.project_rim_ring_coplanar`** (exact `0.0000 mm` flush `FLAT` rear & front cutback end rims — and `add_complex_solidify` `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT` if solidifying, NEVER `SIMPLE`! Enforced by `shell-rim-alignment-audit`).
  - Weld top/under Picatinny rails monolithically onto the handguard shell (`weapons.add_welded_picatinny_rail_on_shell_y`, `monolithic_lugs=True`, `quadflow.cap_concave_rail_profile_2quads` exact 2-quad convex caps — `1` manifold island, ZERO `-0.6 mm` submerged rail spines or inverted concave caps, `intra-mesh-clipping-audit`), author true **Magpul M-LOK** (`7.0 mm`, `R = 2.38 mm`) and true **VLTOR KeyMod** (`consistent_rounded_cutout_2d(..., style='keymod', keymod_big_r=0.0048, keymod_slot_w=0.00594)`) slots cleanly via `dissolve_redundant_coplanar_loops` (`redundant-loop-audit`, `corner-fillet-audit`), and phase-align integral rails via `compute_split_rail_phase_origin` / `compute_midlug_y`.
- **Recommended `vflib.weapons` / `vflib.quadflow` Primitives:** `vflib.weapons.add_perforated_octagonal_handguard`, `vflib.quadflow.emit_cutout_concentric_bay_grid`, `vflib.quadflow.build_even_thickness_hollow_shell_profile`, `vflib.quadflow.project_rim_ring_coplanar`, `vflib.quadflow.add_complex_solidify`, `vflib.weapons.add_welded_picatinny_rail_on_shell_y`, `vflib.quadflow.cap_concave_rail_profile_2quads`, `vflib.quadflow.consistent_rounded_cutout_2d`, `vflib.quadflow.dissolve_redundant_coplanar_loops`, `vflib.weapons.add_quad_picatinny_rail_y`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Maintain `>= 2.0 mm` radial clearance between inner handguard walls and the free-floating barrel / gas block.
  - Flush-mate rear handguard cross-section & top rail spine cleanly to BOTH Upper & Lower Receivers at EXACT `0.0000 mm` outer contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`, `<= 0.6 mm` peak step, `<= 1.2 mm` 16-slice multi-height Z contour match across upper & lower bevels, `<= 0.15 mm` seam/spine gap, global `phase_origin_y` lug pitch continuity) by matching `upper_crown_xz` and lofting an integral full-width rear clamping collar seamlessly into the forend with `1.2–2.0 mm` recessed conical internal end-caps + internal interlocking sleeve/rail spline — ZERO narrower glued-on clamping saddle boxes, ZERO lower-bevel notch steps, ZERO `0.60 mm` daylight air slits!
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER strip KeyMod/M-LOK slots, lower cooling vents, countersinks, or front chin cutbacks down to a solid unperforated box (`weapon-craft-detail-audit` hard-fails stripped handguards `< 220` faces or zero bevels!).
  - NEVER fake VLTOR KeyMod slots as stepped sharp-cornered rectangles, spam `60+` full-perimeter coplanar Y-rings around the entire octagonal shroud (`redundant-loop-audit`), or leave chopped uneven M-LOK/vent corner fillets (`corner-fillet-audit`).
  - NEVER boolean-cut M-LOK or cooling slots out of a cylinder/box (creates Steiner starburst poles and shredded sliver fans).
  - NEVER glue a narrower clamping saddle box underneath a pinched lower chamfer that leaves a `2–4 mm` sideways zig-zag overhang against the Upper/Lower Receiver — loft the rear clamping collar monolithically inside the handguard shell (`<= 1.2 mm` 16-slice contour match verified on `UNDERSIDE SEAM CLAY MACRO`!).
  - NEVER leave `0.3–0.6 mm` outer parting air slits or levitate the top rail above the crown (`z_vis0 = z_base + 0.6 mm`) to dodge B2B/ZF — always tuck the rail base into the crown and recess ONLY the internal end-cap faces!
  - NEVER widen a handguard `1–2 mm` wider than the mating upper receiver or gap the continuous top Picatinny rail spine across the seam.
  - NEVER drop asymmetric lower chamfers, countersunk slot lips, or front 45 deg chin bevels, and keep distinct handguard options (e.g. KeyMod vs M-LOK vs K-compact) as selectable modular parts when references show multiple variants.

### `barrel_and_muzzle` — Barrel, Gas Block, Flash Hider, Brake & Suppressor
- **Socket:** `SOCKET_Muzzle` | **Material Class:** `turned_cylinder` (`36 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Read `NB3 NORMAL` to identify true cylindrical tubes (`horizontal_cylinder`), tapered step transitions, QD locking collars, and suppressor expansion ribs.
  - Verify exact flash-hider tine/port count, muzzle-brake baffle chamber count, wrench-flat count, and suppressor weld-rib count on `RGB ZOOM`.
  - Verify barrel protrusion past the handguard end face (`muzzle_y - handguard_y1`) on canonical side references.
- **Pure-Quad Topology Strategy:**
  - Revolve barrels, threaded collars, compensators, and suppressors cleanly with `add_quad_revolve_y(..., segs=tier_segs(), bore_r=...)` so every bore is genuinely hollow with clean inward crown returns.
  - Cut flash-hider prongs or brake ports using structured segmented ring spans (pure quads, zero Boolean tears) rather than sticking black decals onto solid cylinders.
  - Keep barrel (`SOCKET_Barrel`) and interchangeable muzzle devices (`SOCKET_Muzzle`: flash hider, brake, suppressor) as separate watertight objects aligned coaxially to the bore centerline.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.tier_segs`, `vflib.weapons.add_quad_revolve_y`, `vflib.weapons.add_quad_revolve_axis`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='turned_cylinder')`
- **Clearance Rules:**
  - Use `tier_segs()` (`16` standard / `24` high / `32` ultra) — NEVER hardcode `segs=28` on `high` tier (exceeds `hero_segs=24` detail-consistency limit).
  - Seat muzzle device rear shoulder cleanly against barrel shoulder datum with zero floating air gap and coaxial bore alignment (`dx = dz = 0.000 mm`).
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER ship solid closed-end barrels or suppressors with no hollow bore return.
  - NEVER use `sharp_deg >= 38 deg` on revolved barrels (trips `topology-hygiene-audit` smooth-kink check; `turned_cylinder = 36.0 deg` keeps 24-seg rings silky smooth and end-caps crisp).
  - NEVER hardcode mismatched radial counts between barrel, collar, and suppressor.

### `optic_and_mount` — Optic, Red-Dot, Holographic Sight, LPVO & Riser Mount
- **Socket:** `SOCKET_Optic` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Read `NB3 NORMAL` to separate cylindrical scope/red-dot main tubes, arched protective hoods (EOTech/holographic), recessed concave flip-up lens caps, and chamfered cantilever/riser legs.
  - Check `RGB ZOOM` for turret windage/elevation cap placement, battery compartment side, cross-bolt screw heads, and exact height-over-bore (absolute vs lower-1/3 co-witness).
  - Cross-ref check: record per-reference rail position offsets (`part_offsets`) when an optic is mounted farther forward or rearward across different photos.
- **Pure-Quad Topology Strategy:**
  - Keep opaque optic housing (`*_Body`) and transparent coated objective/ocular lenses (`*_Glass`, `sc_role='glass'`) strictly as SEPARATE mesh objects (`glass-separation-audit`), and weld multi-part optic housings, turrets, risers, and clamps cleanly (`quadflow.weld_mesh_islands_manifold`) so `0` intra-mesh BVH self-intersections remain (`intra-mesh-clipping-audit`).
  - Phase-lock the Picatinny rail clamp to the nearest rail valley via `compute_midlug_y` + `add_quad_picatinny_clamp(bevel_segs=2)`.
  - Build open flip-up lens caps with concave multi-station `add_quad_cup_revolve` (real inner cup + lip rim), turrets/knobs with `add_quad_revolve_axis`, and protective holographic hoods with `add_quad_arch_loft_y` + `build_even_thickness_hollow_shell_profile` / `project_rim_ring_coplanar` (`shell-rim-alignment-audit` — uniform perpendicular wall thickness & `0.0000 mm` flush end rims!).
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.compute_midlug_y`, `vflib.weapons.add_quad_picatinny_clamp`, `vflib.weapons.add_quad_revolve_y`, `vflib.weapons.add_quad_cup_revolve`, `vflib.weapons.add_quad_revolve_axis`, `vflib.weapons.add_quad_arch_loft_y`
- **Clearance Rules:**
  - Maintain `>= 1.2 mm` (`optic_hinge_gap_mm`) clearance between flip-cap hinge knuckles / rail-clamp cheeks and the main optic tube or Picatinny lug ends.
  - Recess `*_Glass` lenses `>= 2.0 mm` inside the objective/ocular hood bezel with zero coplanar overlap against inner tube caps.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER merge `*_Glass` lens materials onto the opaque optic housing mesh.
  - NEVER build open flip-up lens caps as flat solid hockey-puck cylinders.
  - NEVER eyeball optic Y position onto a Picatinny rail without `compute_midlug_y` (causes lug-end Z-fighting).

### `iron_sights_buis` — Backup Iron Sights (Folded & Deployed BUIS / Fixed Sights)
- **Socket:** `SOCKET_FrontSight` / `SOCKET_RearSight` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Check `RGB ZOOM` to distinguish folded low-profile BUIS vs upright deployed protective ears, aperture ring style, and front-post hood shape.
  - Confirm front/rear sight rail slots per variant (e.g., compact K handguard shifts `SOCKET_FrontSight` rearward).
- **Pure-Quad Topology Strategy:**
  - Seat each sight on a phase-locked `add_quad_picatinny_clamp(bevel_segs=2)` snapped via `compute_midlug_y`.
  - Construct real open protective sight wings (`add_quad_beveled_strut_yz` / `add_quad_box_bm(bevel_segs=2)`) framing a distinct front sight post or rear peep aperture drum — never solid rectangular blocks.
  - Provide matching folded and deployed modular variants when references show both states.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.compute_midlug_y`, `vflib.weapons.add_quad_picatinny_clamp`, `vflib.weapons.add_quad_beveled_strut_yz`, `vflib.weapons.add_quad_revolve_axis`, `vflib.weapons.add_quad_box_bm`
- **Clearance Rules:**
  - Snap clamp recoil lug strictly to `compute_midlug_y` valley center (`0.000 mm` rail-end Z-fighting).
  - Keep `>= 1.2 mm` gap between hinged sight towers and adjacent optic mounts or charging handles.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER model deployed iron sights as solid closed vertical blocks without hollow protective wings and a sight post/aperture.
  - NEVER clip folded rear BUIS into top-mounted charging handles or overhanging scope ocular bells.

### `pistol_grip_and_foregrip` — Ergonomic Pistol Grip, Vertical Foregrip & Angled Foregrip
- **Socket:** `SOCKET_Grip` / `SOCKET_Underbarrel` | **Material Class:** `polymer_molded` (`37 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Inspect `NB3 NORMAL` (`vertical_curved_ergonomic`) to capture palm swell, front-strap pinch, backstrap arch, finger-groove pitch, and smooth side-wall rollover.
  - Measure exact grip rake angle (`15–22 deg`), trigger-reach distance, and bottom heel flare on `RGB ZOOM`.
  - Distinguish molded polymer texture (stippling/rib panels -> PBR Normal/Roughness shader) from true > 2 mm macro contours (beavertail, finger grooves, flared lip -> real 3D geometry).
- **Organic All-Quad Topology Strategy:**
  - Loft ergonomic pistol grips and vertical foregrips in strict all-quad organic flow (`surface_type='organic'`) using `add_quad_ergonomic_grip(segs=tier_segs(), superellipse_p=2.0, front_pinch=..., rear_swell=..., side_dent_depth=0.0026, side_dent_z_frac=(0.10, 0.38), side_dent_y_center=0.12, side_dent_y_sigma=0.48, palm_swell_depth=0.0014, finger_grooves=..., groove_depth=0.0008, groove_strap='both')` — sculpting anatomical **bilateral `-X`/`+X` concave thumb/trigger-finger side dents** below the tang rim smoothly into the lower palm swell plus optional real 3D pure-quad horizontal finger/strap grooves with concentric pure-quad strip caps.
  - Build angled foregrips (AFG) and smooth thumb shelves with multi-station `add_quad_loft_rings` / `add_quad_beveled_strut_yz` + `rounded_profile_ring_2d`, and integrate the high-rise beavertail cleanly into the grip body (no overlapping 2nd island).
  - Use `material_class='polymer_molded'` (`37.0 deg`, strictly `< 38 deg`) + `WEIGHTED_NORMAL` so organic grip curves shade like real injection-molded polymer without hard facet seams.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.tier_segs`, `vflib.weapons.add_quad_ergonomic_grip`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_picatinny_clamp`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='polymer_molded', surface_type='organic')`
- **Clearance Rules:**
  - Seat grip tang and upper front shoulder flush at `0.0000 mm` against the lower receiver's integral rear grip tang shoulder (ZERO clip AND ZERO `3–8 mm` gap behind trigger guard!) while stepping internal tang surfaces `>= 1.2 mm` clear of outer lower flanks.
  - Phase-lock rail-mounted foregrips cleanly to the bottom Picatinny rail via `compute_midlug_y`.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER omit anatomical bilateral `-X`/`+X` concave thumb/trigger-finger side dents (leaving a strictly convex sausage cylinder) or use boxy `superellipse_p=2.6` squircles / B-Rep Delaunay tessellation on ergonomic grips.
  - NEVER model < 1.5 mm stippling dots as 3D micro-cubes glued over the grip surface.
  - NEVER leave a visible daylight gap between the grip front shoulder / beavertail and the lower receiver rear tang.

### `magazine_and_ammo` — Curved / Straight Magazine, Floorplate & Visible Top Round
- **Socket:** `SOCKET_Magazine` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Measure exact magazine insertion cant, sweep radius (straight vs gentle 9mm curve vs steep 7.62 curve), witness-hole/rib count, and baseplate lip angle strictly on `RGB ZOOM`.
  - Read `NB3 NORMAL` for corner-chamfer width, stamped side stiffening flutes, and beveled polymer floorplates.
  - Yaw Guardrail: never misread a thin foreshortened front wall in a yawed side photo as a steep diagonal front chamfer.
- **Rigid Hard-Surface Topology Strategy:**
  - Loft the magazine body cleanly via `add_quad_curved_magazine` (even-vertex chamfered stations + pure-quad `_strip_cap_quads` floorplate/feed-lip caps — ZERO center poles!) and run `quadflow.dissolve_redundant_coplanar_loops` on flat rigid side walls (`redundant-loop-audit`).
  - Add distinct stepped locking floorplate + beveled bottom pad and, when modular/field-strip views apply, a separate revolved brass/FMJ top cartridge (`*_Ammo`) seated cleanly between the feed lips.
  - Keep upper inserted magazine neck inset cleanly inside the hollow magwell (`>= 0.7 mm` anti-parallel / `>= 1.2 mm` same-facing clearance, tagged `vf_nested_fit=True`).
- **Recommended `vflib.weapons` / `vflib.quadflow` Primitives:** `vflib.weapons.add_quad_curved_magazine`, `vflib.quadflow.dissolve_redundant_coplanar_loops`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_revolve_y`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')`
- **Clearance Rules:**
  - Clear internal magwell walls by `>= 1.2 mm` (`same_facing_min_mm`) along the inserted neck so magazine walls never Z-fight through the magwell sides.
  - Seat top cartridge cleanly inside feed lips without clipping side lips.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER cap magazine ends with pole-fan triangles or ngons.
  - NEVER invent curved sweep on a straight magazine or straight slabs on a curved 9mm/5.56/7.62 magazine.
  - NEVER hard-merge the magazine into the lower receiver when modular reload/swap is expected.

### `stock_and_brace` — Folding Truss, Telescoping PDW, Carbine Buttstock & Brace
- **Socket:** `SOCKET_Stock` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Read `NB3 NORMAL` carefully to capture rounded saddle/arch cheek rests, cylindrical buffer/PDW guide rods, contoured A-frame struts, and curved shoulder buttpad concavity.
  - Verify exact stock variant per reference photo (`PDW twin-rail` vs `folding skeleton truss` vs `M4 collapsible` vs `minimalist brace`) in `cross_ref_reconciliation` before modeling.
  - Verify cheek-rest elevation relative to the bore centerline, adapter-block width vs circular buffer boss containment, and overall length-of-pull on `RGB ZOOM`.
- **Rigid Hard-Surface & Organic Pad Topology Strategy:**
  - Build detailed pure-quad ribbed/slotted carbine stock shells as 1 single watertight island via `add_quad_ribbed_stock_body(bm, y_rear, y_front, z_center, *, include_top_slots=True, include_side_slots=True, include_gusset_vents=True, include_a_frame_strut=True, include_latch_lever=True, include_qd_socket=True)` and pair with `add_quad_castle_nut_collar(..., n_notches=4, include_buffer_tube=True, include_index_rib=True, include_end_plate=True, include_clamp_bolts=True)` (4-notch spanner castle nut + buffer tube + clamp bolts). For custom arched cheek rests, use `>= 10` smooth profile points per half-side via `add_quad_arch_loft_y` (NEVER coarse 5-point flat trapezoids!), preserving structural bay-boundary loops (`preserve_bay_boundaries=True`, `max_quad_aspect <= 8.0` — `elongated-face-audit`) while terminating flat mid-web loops locally via `quadflow.dissolve_redundant_coplanar_loops` (`redundant-loop-audit`).
  - Enforce **boss-to-host containment (`clamp_boss_radius_to_host_face`)**: clamp rear stock-adapter circular bosses (`D_boss <= W_host - 2 * margin`), buffer castle nuts (use recessed spanner notches via `add_quad_castle_nut_collar`, NEVER protruding pegs!), and front stock gusset ribs strictly inside their planar host faces (`boss-overhang-audit`)!
  - Build folding truss / skeleton A-frame struts via `add_quad_beveled_strut_yz(..., half_thick>=0.0020, corner_segs=2)` (quad-split thin end-caps passing `AR <= 8.0`) with `0.0000 mm` snapped cross-braces (`snap_verts_to_bmesh_surface`) welded monolithically via `quadflow.weld_mesh_islands_manifold` (`0` intra-mesh BVH self-intersections — `intra-mesh-clipping-audit`), cylindrical buffer/PDW rods via `add_quad_revolve_y(..., segs=tier_segs())`, and curved ribbed rubber shoulder pads via monolithic `add_quad_buttpad_fluted(..., corner_segs=tier_corner_segs())` (`surface_type='organic'`).
  - Use `material_class='forged_cast'` (`33.0 deg`) on hybrid metal-clamp + polymer stocks (like PDW twin-rail stocks) to eliminate planar clamp star-shading bleed, and `'polymer_molded'` (`37.0 deg`) / `'rubber_pad'` (`37.5 deg`) on pure molded shells/pads.
- **Recommended `vflib.weapons` / `vflib.quadflow` Primitives:** `vflib.weapons.add_quad_ribbed_stock_body`, `vflib.weapons.add_quad_castle_nut_collar`, `vflib.weapons.tier_segs`, `vflib.weapons.tier_corner_segs`, `vflib.quadflow.clamp_boss_radius_to_host_face`, `vflib.quadflow.dissolve_redundant_coplanar_loops`, `vflib.weapons.add_quad_arch_loft_y`, `vflib.weapons.add_quad_beveled_strut_yz`, `vflib.weapons.add_quad_buttpad_fluted`, `vflib.weapons.add_quad_revolve_y`
- **Clearance Rules:**
  - Use `corner_segs=tier_corner_segs()` (`5` on `high` tier -> `24` ring verts, `N_eff=24`) on `add_quad_buttpad_fluted` so curved loops pass `min_n_eff` cleanly on Iteration 1.
  - Clamp adapter rear bosses & gusset ribs strictly inside host width (`edge_margin_m >= 0.0006 m`, `boss-overhang-audit`), seat adapter front face flush (`0.0000 mm` overlap) against rear 1913 tower, and snap folding-truss cross-braces cleanly into struts.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER overhang circular buffer-tube bosses, castle nuts, or front stock gusset ribs past the edges of their narrower mounting block/web (`boss-overhang-audit`) or leave detached floating cross-braces (`seam-gap-audit`).
  - NEVER glue rectangular `segments=1` tread cubes onto a curved buttpad (always loft flutes directly via `add_quad_buttpad_fluted`).
  - NEVER horizontally squish an M4/carbine stock (e.g. `0.80x`) or bolt an oversized rectangular clamp brick onto the rear receiver — build a sleek tapered billet adapter + hex bolts + true-proportion cylindrical buffer tube + full-proportion buttstock!
  - NEVER model curved carbine/M4 cheek rests as boxy 5-point flat trapezoids.
  - NEVER apply `polymer_molded` (`37 deg`) globally to a hybrid metal-rail PDW stock with flat machined end-clamps (causes diagonal planar star-shading bleed -> use `forged_cast` `33 deg`).

### `controls_and_hardware` — Separate Riggable Controls: Trigger, SafetySelector, BoltCatch, MagRelease & TakedownPins
- **Socket:** `SOCKET_Selector` / `SOCKET_Trigger` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Inspect BOTH left AND right macro views (`RGB ZOOM` + `NB3 NORMAL`) — modern firearms often have asymmetric left/right controls (e.g. paddle on left, oval guarded button on right) and chamfered flat-cheek trigger blades + faceted diamond safety wings.
  - Distinguish negative-milled checkering/serration grooves cut INTO a rounded control pad from raised ridges, verify trigger/selector pivot pin centers, and note protective oval/stadium fences around magazine-release buttons.
- **Riggable Control Topology Strategy:**
  - Author EVERY articulated firearm control as its **OWN separate pivot-centered mesh** via `finalize_pivoted_weapon_control(bm, name, col, pivot_world, mat, material_class='forged_cast', movable=True)` (auto-centers world-authored verts to `pivot_world` via `center_bmesh_to_pivot` and sets `vf_has_mechanical_pivot=True`, `vf_movable=True` — or `finalize_quad_weapon_part(..., pivot_world=..., center_verts_to_pivot=True)` — NEVER merge into a single `*_Controls` blob! Enforced by `weapon-rig-separation-audit`): `*_Trigger`, `*_SafetySelector`, `*_BoltCatch`, `*_MagRelease`, and `*_TakedownPins`.
  - Build **Geissele SSA / USGI Mil-Spec curved D-blade triggers** via `weapons.add_quad_curved_trigger(...)` (`6.10 mm` crowned front finger pad `R = 6.0 mm` w/ `0.9 mm` edge bevel, flat parallel `±X` machined cheeks, `4.7 mm` tapered rear spine, `R = 20.5 mm` crescent arc, `33.5 mm` pivot-to-toe drop, internal `R = 4.2 mm` hub centered at local pivot `(0,0,0)` on `SOCKET_Trigger`, `vf_weapon_control='trigger'`).
  - Build **ambidextrous faceted safety selectors** via `weapons.add_quad_safety_selector(...)` (`Ø 9.50 mm` internal cross-shaft, `Ø 13.4 mm` circular base flanges, faceted diamond ambi wings `+8.0 mm` fwd pointer / `-13.5 mm` serrated rear paddle clearing outer receiver flanks by `0.5 mm` across `0°–90°` throw, centered at local pivot `(0,0,0)` on `SOCKET_SafetySelector`, `vf_weapon_control='selector'`, `vf_through_axle=True`).
  - Build separate `*_BoltCatch` paddles and `*_MagRelease` buttons via `add_quad_milled_pad_yz` welded monolithically to their arms (`quadflow.weld_mesh_islands_manifold` -> `0` intra-mesh clipping, `intra-mesh-clipping-audit`, strictly on outer flanks with `vf_through_axle=True` on slim cylindrical cross-axles only — ZERO inner-wall punch-through and ZERO cube-downgrade!), oval guard fences via `add_quad_stadium_collar_yz`, and flush `*_TakedownPins` via `add_quad_revolve_axis` (`vf_through_axle=True`).
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.finalize_pivoted_weapon_control`, `vflib.weapons.center_bmesh_to_pivot`, `vflib.weapons.add_quad_curved_trigger`, `vflib.weapons.add_quad_safety_selector`, `vflib.weapons.add_quad_milled_pad_yz`, `vflib.weapons.add_quad_stadium_collar_yz`, `vflib.weapons.add_quad_revolve_axis`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast', pivot_world=..., center_verts_to_pivot=True)`
- **Clearance Rules:**
  - Keep `>= 1.2 mm` (`pocket_reveal_min_mm`) perimeter reveal between every recessed control pad and its surrounding milled receiver pocket wall, `0.5 mm` back-face clearance on safety selector wings, and `>= 4.5 mm` toe clearance above the inner trigger-guard floor.
  - Keep non-axle control bars strictly outside hollow receiver inner walls (`control-clipping-audit`), keep `ob.location` at the real mechanical pivot axis (`<= 15 mm` of AABB, upper 55% Z for Trigger), and tag true cross-pins/selector shafts with `vf_through_axle=True`.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER merge `Trigger`, `SafetySelector`, `BoltCatch`, `MagRelease`, and `TakedownPins` into a single `*_Controls` blob with origin `(0,0,0)` (`weapon-rig-separation-audit`), and NEVER model triggers as round sausage ellipses.
  - NEVER punch flat control paddles, bolt-catch bars, mag-release housings, or un-bored pin blocks straight through hollow receiver inner walls (`control-clipping-audit`).
  - NEVER glue arrays of tiny un-beveled cubes onto a control pad to fake checkering, fake a closed oval mag-release guard fence with 2 disconnected horizontal bars, or omit right-side controls.

### `charging_handle_and_internals` — Charging Handle, Bolt Carrier Group (BCG), Recoil Spring & Hammer
- **Socket:** `SOCKET_ChargingHandle` / `SOCKET_Bolt` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Check `RGB ZOOM` and `NB3 NORMAL` for charging-handle architecture: rear AR-style T-handle vs side-mounted folding/reciprocating knob vs top-slotted MP5 tube.
  - Check the open ejection port closeup to match BCG finish (polished/nitrided steel vs phosphate), extractor groove, serial/caliber laser mark flat, and forward-assist serrations if present.
- **Pure-Quad Topology Strategy:**
  - Loft sculpted charging-handle T-wings and ergonomic latches using `rounded_profile_ring_2d` + `add_quad_loft_rings` (never razor-edged rectangular bars).
  - Model a real solid BCG block (`SOCKET_Bolt`) with recessed extractor slot and optional helical recoil guide rod + internal hammer (`CMP9_Internal_Hammer`-style field-strip kit) seated cleanly inside the hollow upper/lower cavity.
  - Separate `SOCKET_ChargingHandle` and `SOCKET_Bolt` cleanly so reload/blowback/lock-back animations slide along `-Y` with zero mesh deformation.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.rounded_profile_ring_2d`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_milled_wall_yz`, `vflib.weapons.add_quad_revolve_y`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Clear inner upper receiver walls and ejection-port bevel lips by `>= 1.2 mm` (`same_facing_min_mm`) so the BCG face shows crisp parallax depth behind the port bezel with zero Z-fighting.
  - Clear top-rail rear slots and folded rear BUIS by `>= 1.2 mm` around charging-handle latch wings.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER leave an empty void or dark flat plane behind a real ejection port.
  - NEVER let the BCG outer face sit within `<= 1.0 mm` of the upper receiver outer/inner wall (triggers Z-fighting).
  - NEVER merge the charging handle or BCG into the upper receiver when animated blowback or field-stripping is desired.

### `melee_blade_and_hilt` — Combat Blade, Bevel Grind, Fuller, Crossguard, Tang & Pommel
- **Socket:** `Core` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `melee_blade`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Read `NB3 NORMAL` to distinguish flat-ground vs hollow-ground vs saber-ground blade bevels, fuller channel concavity, distal spine taper, and rounded ergonomic grip scales.
  - Measure blade-to-handle ratio, spine thickness (`>= 2.5 mm`), clip/tanto/drop-point tip geometry, and guard sweep on `RGB ZOOM`.
- **Pure-Quad Topology Strategy:**
  - Author the blade as continuous aligned quad strips running from ricasso to tip (`add_quad_loft_rings` / `add_quad_arch_loft_y`) so the primary bevel grind line and fuller groove sit directly on clean edge loops.
  - Maintain real `>= 0.5 mm` edge bevel thickness at the cutting edge and converge the tip with clean quads (zero pinched degenerate triangles or Steiner poles).
  - Separate blade (`cnc_billet` `28 deg`), crossguard/bolster (`forged_cast` `33 deg`), contoured grip scales (`add_quad_ergonomic_grip(superellipse_p=2.0)`, `polymer_molded` `37 deg`), and pommel cap cleanly.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_arch_loft_y`, `vflib.weapons.add_quad_ergonomic_grip`, `vflib.weapons.rounded_profile_ring_2d`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Keep blade spine thickness `>= 2.5 mm` and cutting-edge safety micro-bevel `>= 0.5 mm` (prevents inverted-normal razor artifacts and bake ray misses).
  - Seat grip scales flush against the full-tang spine with `0.000 mm` air gap and distinct `>= 1.2 mm` chamfer/bolster transitions.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER collapse cutting edges or blade tips to zero-thickness double-sided planes.
  - NEVER boolean-cut fullers or serrations across diagonal blade triangles (destroys specular grind highlights).
  - NEVER leave grip scales as flat un-contoured rectangular slabs.
