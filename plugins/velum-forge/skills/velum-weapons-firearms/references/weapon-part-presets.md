# Velum Forge — Weapon Part Engineering Presets & First-Try Playbook (Non-Copy-Paste)

> **STRICT NON-COPY-PASTE RULE:** Every preset in this playbook is an **engineering & topology guide** explaining *how* to read Stage 0 `RGB ZOOM` + `NB3 NORMAL` cards, *which* `vflib.weapons` pure-quad primitives and `MATERIAL_SHARP_DEG` crease class to apply, and *which* exact clearances and pitfalls to respect so every firearm or melee weapon reaches full CNC mechanical detail **AND** NB3-calibrated roundness on **Iteration 1** with `0` QA errors.
>
> **NEVER copy-paste dimensions, cross-sections, rail lengths, slot counts, bevel widths, or attachment silhouettes from another weapon (e.g., CMP 9).** Measure every dimension, curve, angle, and feature count directly from the active asset's Stage 0 references and `asset_brief.json`.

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

Never hardcode `segs=28` or `corner_segs=3` across all tiers — exceeding `hero_segs` or dropping below `min_n_eff` fails `detail-consistency`!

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

### 1. `upper_receiver` — Upper Receiver / Slide / Monolithic Chassis
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `Core` | **Material Class:** `cnc_billet` (`28°`)
- **Read References:** Use `NB3 NORMAL` to separate flat flank slabs (`#8080FF`) from chamfered shoulders, scalloped cuts, and stepped ejection bezels. Count serrations/chevrons and rail slots strictly on `RGB ZOOM`.
- **Topology Strategy:** Author each flank as **ONE monolithic `add_quad_milled_wall_yz`** containing all blind pockets, stepped-bezel through ejection ports, and native `"chevron_band"` serrations — never touching wall blocks! Keep the interior hollow so the BCG shows genuinely behind the port.
- **Primitives:** `add_quad_milled_wall_yz`, `add_quad_picatinny_rail_y`, `add_quad_rear_1913_rail_z`, `add_quad_loft_rings`.
- **Avoid:** Multi-chunk touching walls (non-manifold + ZF), raised glued bars instead of recessed chevrons, painted sticker ejection ports.

### 2. `lower_receiver` — Lower Receiver / Frame / Magwell & Trigger Guard
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `Core_Lower` | **Material Class:** `forged_cast` (`33°`)
- **Read References:** Read `NB3 NORMAL` for recessed trapezoidal/control pockets and magwell flare; map rollmarks, Safe/Semi/Auto icons, and pin bosses on `RGB ZOOM`. Never carve fake front bevels onto a square magwell from a slightly yawed photo!
- **Topology Strategy:** Build each flank as ONE monolithic `add_quad_milled_wall_yz` with blind control channels/lightening pockets; loft flared magwells via `rounded_profile_ring_2d(segs_per_corner=2)` + `add_quad_loft_rings`, sweep trigger guards via `add_quad_beveled_strut_yz`.
- **Clearances:** `>= 4.0 mm` flat margin around pictograms/rollmarks (pocket floors inside `GraphicUV` `|x|` band), `>= 1.2 mm` control pocket reveal, `>= 2.0 mm` internal FCG gap.
- **Avoid:** Zero-bevel flat slabs, box-stacked lightening plates, markings straddling pocket lips.

### 3. `handguard_forend` — Handguard / Free-Float Shroud / Pump Forend
- **Applies to:** `smg_pdw`, `rifle_carbine`, `shotgun_heavy` | **Socket:** `SOCKET_Handguard` | **Material Class:** `cnc_billet` (`28°`) / `polymer_molded` (`37°`)
- **Read References:** Read `NB3 NORMAL` for octagonal bevel angles, asymmetric lower chamfers, slot countersinks, or rounded ribbed pump curvature; verify exact slot count and front chin cutback on `RGB ZOOM`.
- **Topology Strategy:** Use `add_perforated_octagonal_handguard(chamfer=..., lower_chamfer=..., slot_countersink=..., front_chin_cutback=...)` for slotted shrouds (ZERO Booleans!), or multi-station `add_quad_loft_rings` / `add_quad_arch_loft_y` for curved forends. Phase-lock top/under rails via `compute_midlug_y`.
- **Clearances:** `>= 2.0 mm` radial clearance over free-floating barrel / gas block.
- **Avoid:** Boolean slot cutouts (Steiner poles + sliver fans), dropping asymmetric chamfers or chin bevels, rail pitch mismatch across the upper seam.

### 4. `barrel_and_muzzle` — Barrel, Gas Block, Flash Hider, Brake & Suppressor
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_Muzzle` | **Material Class:** `turned_cylinder` (`36°`)
- **Read References:** Read `NB3 NORMAL` for cylindrical tubes, step collars, and weld ribs; verify prong/port/baffle counts and barrel protrusion on `RGB ZOOM`.
- **Topology Strategy:** Revolve via `add_quad_revolve_y(..., segs=tier_segs(), bore_r=...)` with genuine hollow bore returns; build flash-hider prongs/ports from pure-quad segmented ring spans. Keep `SOCKET_Barrel` and `SOCKET_Muzzle` cleanly separated and coaxial.
- **Avoid:** Closed solid barrels/suppressors with no hollow bore, hardcoding `segs=28` on `high` tier, `sharp_deg >= 38°`.

### 5. `optic_and_mount` — Red-Dot, Holographic Sight, LPVO Scope & Riser Mount
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_Optic` | **Material Class:** `cnc_billet` (`28°`) / `turned_cylinder` (`36°`)
- **Read References:** Separate cylindrical tubes, arched holographic hoods, concave flip caps, and riser legs on `NB3 NORMAL`; check height-over-bore, turrets, and cross-ref rail position offsets (`part_offsets`) on `RGB ZOOM`.
- **Topology Strategy:** Separate `*_Body` and `*_Glass` (`sc_role="glass"` — NEVER merge!). Phase-lock clamp via `compute_midlug_y` + `add_quad_picatinny_clamp(bevel_segs=2)`. Build open flip-up caps via concave `add_quad_cup_revolve` (NEVER flat pucks!).
- **Clearances:** `>= 1.2 mm` hinge/clamp clearance from main tube; recess `*_Glass` lenses `>= 2.0 mm` inside bezels.

### 6. `iron_sights_buis` — Backup Iron Sights (Folded & Deployed BUIS / Fixed Sights)
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_FrontSight` / `SOCKET_RearSight` | **Material Class:** `cnc_billet` (`28°`)
- **Topology Strategy:** Phase-lock clamps via `compute_midlug_y`; build real hollow protective wings (`add_quad_beveled_strut_yz`) framing a distinct front post or rear aperture drum — never closed rectangular towers. Provide both folded and deployed variants when shown in references.

### 7. `pistol_grip_and_foregrip` — Ergonomic Pistol Grip, Vertical & Angled Foregrips
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_Grip` / `SOCKET_Underbarrel` | **Material Class:** `polymer_molded` (`37°`)
- **Read References:** Read `NB3 NORMAL` (`vertical_curved_ergonomic`) for palm swell, front-strap pinch, and backstrap arch; measure rake angle (`15–22°`) and finger-groove pitch on `RGB ZOOM`. Keep `< 2 mm` stippling in PBR/Normal shader, `> 2 mm` contours in 3D mesh.
- **Topology Strategy:** Loft with `add_quad_ergonomic_grip(segs=tier_segs(), superellipse_p=2.0, front_pinch=..., rear_swell=...)` (true anatomical ellipse, NEVER boxy `p=2.6` squircles or B-Rep Delaunay spiderwebs!).

### 8. `magazine_and_ammo` — Curved / Straight Box Magazine, Floorplate & Top Round
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_Magazine` | **Material Class:** `forged_cast` (`33°`) / `polymer_molded` (`37°`)
- **Topology Strategy:** Loft via `add_quad_curved_magazine` (even-vertex chamfered rings + pure-quad `_strip_cap_quads` caps, zero center poles), add stepped floorplate, and keep a separate `*_Ammo` brass/FMJ top round for field-strip views. Clear internal magwell walls by `>= 1.2 mm`.

### 9. `stock_and_brace` — Folding Truss, Telescoping PDW, Carbine Stock & Brace
- **Applies to:** `smg_pdw`, `rifle_carbine`, `shotgun_heavy` | **Socket:** `SOCKET_Stock` | **Material Class:** `forged_cast` (`33°` hybrid) / `polymer_molded` (`37°`) / `rubber_pad` (`37.5°`)
- **Topology Strategy:** Carbine cheek rests need `>= 10` profile points/half-side via `add_quad_arch_loft_y` (NEVER coarse 5-pt trapezoids); truss struts via `add_quad_beveled_strut_yz(corner_segs=2)`; curved fluted rubber shoulder pads via monolithic `add_quad_buttpad_fluted(corner_segs=tier_corner_segs())` (NEVER glued tread cubes!).
- **Avoid:** `polymer_molded` (`37°`) on hybrid metal-clamp PDW stocks (causes planar star-shading bleed -> use `forged_cast` `33°`), low `corner_segs=3` on `high` tier (`N_eff=16.0` borderline -> `tier_corner_segs()` gives `5` -> `24` verts!).

### 10. `controls_and_hardware` — Bolt Catch, Mag Release, Selector, Trigger, Pins & Fences
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_Selector` / `SOCKET_Trigger` | **Material Class:** `forged_cast` (`33°`)
- **Topology Strategy:** Negative-milled checkering/scallops cut into rounded pads via `add_quad_milled_pad_yz` (ZERO glued micro-cubes!), hollowed oval mag-release fences via `add_quad_stadium_collar_yz` (ZERO disconnected twin bars!), revolved takedown pins via `add_quad_revolve_axis`, swept triggers via `add_quad_beveled_strut_yz`. Inspect BOTH left and right sides!

### 11. `charging_handle_and_internals` — Charging Handle, BCG, Recoil Spring & Hammer
- **Applies to:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy` | **Socket:** `SOCKET_ChargingHandle` / `SOCKET_Bolt` | **Material Class:** `cnc_billet` (`28°`)
- **Topology Strategy:** Loft sculpted T-wings or side knobs via `rounded_profile_ring_2d` + `add_quad_loft_rings`; place a real machined BCG (`SOCKET_Bolt`) with recessed extractor/rollmark flat `>= 1.2 mm` behind the inner ejection-port wall so parallax depth is crisp with `0` Z-fighting.

### 12. `melee_blade_and_hilt` — Combat Blade, Bevel Grind, Fuller, Crossguard & Pommel
- **Applies to:** `melee_blade` | **Socket:** `Core` | **Material Class:** `cnc_billet` (`28°`) blade + `polymer_molded` (`37°`) grip
- **Topology Strategy:** Follow primary bevel grind, distal spine taper, and fuller grooves along continuous quad strips (`add_quad_loft_rings` / `add_quad_arch_loft_y`) with `>= 2.5 mm` spine and `>= 0.5 mm` safety edge bevel (never zero-thickness planes or pinched tip poles). Contour scales with `add_quad_ergonomic_grip(superellipse_p=2.0)`.
