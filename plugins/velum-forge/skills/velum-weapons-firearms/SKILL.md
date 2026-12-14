---
name: velum-weapons-firearms
description: Production engineering methodology for modular CAD + pure-quad firearms and tactical weapons (`--kind weapon`, subcategories `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`, `melee_blade`) using `vflib.weapons`, per-part Depth/Normal reference forensics, cross-reference loadout/offset reconciliation, zero-Steiner-pole quad flow, canonical `SOCKET_*` modular attachments, separate `*_Glass` optic lenses, and Roblox Studio perspective verification. Activate whenever building, refining, or auditing any firearm, SMG, rifle, pistol, shotgun, optic, suppressor, or melee weapon.
---

# Velum Forge — Weapons & Modular Firearms Standard (`velum-weapons-firearms`)

Use this skill whenever building or refining any asset in the **`weapon`** category (`smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`, `melee_blade`).

## 1. Stage 0 Per-Part Normal-First Nano Banana 3 Forensics & Cross-Reference Reconciliation (MANDATORY)

Before writing a single line of geometry:
1. Run `vforge analyze-ref "<asset_dir>" --kind weapon --nanobanana` (**Normal-Map-First Default**, empirically verified via A/B testing: Nano Banana 3 OpenGL Tangent-Space Normal Maps achieved `7/7 = 100%` accuracy on flat planes vs 45° chamfers vs cylindrical tubes vs ergonomic grips AND unlock clean `#8080FF` foreground masking on cluttered sand/outdoor photos, whereas NB3 Depth Maps scored `1/7` with a `62`-level false L->R ramp and are strictly opt-in via `--include-depth`).
   - **Antigravity Built-In Nano Banana (`image-generator`) Workflow (Zero API Key Required):** When `GEMINI_API_KEY` is not set, invoke `image-generator` **SEQUENTIALLY (1–2 canonical refs at a time — never burst 6 parallel calls or risk HTTP 503)** using `normal_prompt` from `references/nanobanana/nanobanana_prompts.json`, then import via:
     ```powershell
     vforge analyze-ref "<asset_dir>" --kind weapon --import-normal <stem>=<normal_nb.jpg>
     ```
     (Or drop `<stem>_normal_nb.{png,jpg}` directly in `references/depth_normal/` — `analyze-ref` auto-discovers it, upgrades `outdoor_perspective` masks to `nanobanana_normal_mask`, and runs `analyze_part_normal_geometry` to classify every part's 3D `surface_form`.)
2. Inspect EVERY generated Stage 0 sheet via `read_file`:
   - `references/depth_normal/*_relief_sheet.png` (2-panel `REFERENCE RGB | NB3 TANGENT-SPACE NORMAL`) to read true flat receiver walls, 45° handguard bevels, cylindrical optic/suppressor/muzzle tubes, wrench flats, and ergonomic grip curvature.
   - `references/parts/<ref_stem>/*_card.png` — inspect **EACH component individually** (`stock_rear`, `rear_receiver_controls`, `upper_receiver_ejection`, `optic_top_rail`, `pistol_grip_trigger`, `magazine_magwell`, `handguard_forend`, `foregrip_underbarrel`, `muzzle_barrel`). **DUAL-VERIFICATION & YAW GUARDRAIL:** Use `NB3 NORMAL` to read 3D curvature, bevel angles, and concave/convex relief, **ALWAYS verify exact slot/groove/rib counts on `RGB ZOOM`**, and **NEVER carve an exaggerated 50° front bevel onto a square-front magazine/magwell/riser just because a ~5–8° yawed side photo shows a cyan `-X` strip** — match the true camera yaw (`azimuth_deg`) instead!
3. **Reconcile Cross-Reference Variant & Position Differences (`cross_ref_reconciliation`):**
   - Real weapon reference packs almost always mix configurations (e.g., Ref 1 has folding skeleton stock, Ref 2 has telescoping PDW stock + suppressor + foregrip, Ref 3 has no stock, Ref 4 has a different optic or the same optic slid forward along the top Picatinny rail).
   - Lock the **invariant core** (upper/lower receiver, bore axis, rail deck height, magwell) first.
   - Assign explicit per-reference `role` (`canonical_studio`, `alternate_variant`, `hero_perspective`, `oblique_detail`), `loadout_parts` (list of visible part names matching that photo), and `part_offsets` (`{"PartName": [dx, dy, dz]}` when an optic/foregrip sits forward/back on the rail in a given photo) inside `asset_spec.json`.
   - Real camera photos are **ALWAYS perspective** — never force orthographic blueprint planes or `--ortho-grid` onto real photographs!

## 2. Pure-Quad Flow (`vflib.weapons`) vs Archival B-Rep CAD (`build123d`)

**CRITICAL TOPOLOGY RULE:** Never export curved, ergonomic, or multi-filleted weapon meshes directly from OpenCascade B-Rep Delaunay tessellation into game-ready `.blend`/`.glb`/`.fbx` meshes! Delaunay tessellation creates Steiner starburst poles (`valence >= 9`), needle sliver fans (`< 4.5°`), and warped smooth-shading diagonal kinks (`> 38°`) — all hard-failed by `topology-hygiene-audit`!

- **Game-Ready Watertight Topology (`vflib.weapons` — Full Mechanical Detail + Sculpted Roundness on Iteration 1!):**
  - **NEVER trade fine mechanical detail for macro curvature (or vice versa):** Author the full mechanical detail set from Iteration 1 (hollow receivers, real through-wall ejection port + visible BCG/recoil spring/hammer, checkered bolt catch, knurled selector/pins, sculpted charging-handle T-wings, framed BUIS, phase-locked Picatinny lugs, factory `GraphicUV` rollmarks) **WHILE** simultaneously applying NB3-verified rounded cross-sections and smooth fillets so nothing looks like square stacked slabs!
  - **Per-Material Crease Thresholds (`MATERIAL_SHARP_DEG` — NEVER One Global `34°` Cutoff!):** Pass `material_class` into `weapons.finalize_quad_weapon_part(..., material_class=...)` (`"cnc_billet"` `28°`, `"forged_cast"` `33°`, `"turned_cylinder"` `36°`, `"polymer_molded"` `37°`, `"rubber_pad"` `37.5°` — all strictly `< 38°` so `topology-hygiene-audit` never sees smooth kinks!) with `FACE_AREA_WITH_ANGLE` weighted normals (`weighted_normal=True`) so billet flats stay crisp while molded polymer and multi-segment fillets wrap smoothly!
  - **Eliminate All 5 "Squarey" Anti-Patterns & ZERO Detail Regression on Iteration 1:**
    1. **Real pure-quad CNC cut-ins — NEVER drop milled pockets, bezels, or recessed grooves when converting from CAD/refs to pure-quad topology!** Use `weapons.add_quad_milled_wall_yz` (rounded blind pockets, trapezoidal `"MADE IN UAE"`/lightening recesses, stepped-bezel rounded ejection ports & control channels), `weapons.add_quad_recessed_chevron_grooves_yz` (true recessed angled receiver serrations — NEVER glue raised vertical boxes onto a flat flank!), `weapons.add_quad_stadium_collar_yz` (hollowed oval mag-release protective fences — NEVER 2 disconnected straight bars!), and `weapons.add_quad_milled_pad_yz` (negative milled checkering/scallop grooves cut into rounded control pads — NEVER tiny cubes glued on top!). All produce **`100%` pure quads, `0` Steiner poles, `0` slivers, and `0` Booleans**!
    2. **No zero-bevel flat slabs:** Never build receiver hulls or magwells as `bevel_end=0.0` / `smooth_sides=False` plates — loft multi-slope NB3-calibrated hulls via `weapons.add_quad_loft_rings` / `weapons.add_quad_arch_loft_y` / `weapons.rounded_profile_ring_2d(..., segs_per_corner=2)`.
    3. **No `bevel_segs=1` 45° sharp breaks:** Use `bevel_segs=2` (now the default on `add_quad_box_bm` & `add_quad_picatinny_clamp`) so every edge fillet steps `<= 22.5°` (below `sharp_deg`) instead of tripping hard sharp seams at `45°`.
    4. **No coarse 5-pt trapezoids, flat-puck caps, or box-stacked treads:** Build M4/carbine cheek rests with `>= 10` profile points per half-side via `weapons.add_quad_arch_loft_y`, open flip-up optic caps with concave multi-station `weapons.add_quad_cup_revolve`, conical stock adapters / turrets / pins with `weapons.add_quad_revolve_axis(..., segs=24..28)`, swept A-frame struts / trigger guards with `weapons.add_quad_beveled_strut_yz(..., corner_segs=2)`, and curved shoulder treads via `weapons.add_quad_buttpad_fluted(...)`.
    5. **True anatomical ellipses on grips:** Keep `weapons.add_quad_ergonomic_grip(..., segs=24, superellipse_p=2.0)` (true smooth ellipse with `front_pinch`/`rear_swell`, NOT boxy `p=2.6` squircles!).
  - Top/bottom/rear MIL-STD-1913 rails & clamps: `weapons.add_quad_picatinny_rail_y`, `add_quad_rear_1913_rail_z`, `add_quad_picatinny_clamp`, phase-locked cleanly via `weapons.compute_midlug_y(...)` (`0` rail-end Z-fighting, `0.000 mm` gaps!).
  - Perforated octagonal handguards with optional asymmetric upper/lower chamfers, `45°` countersunk slot lips & `45°` lower chin cutback: `weapons.add_perforated_octagonal_handguard(..., lower_chamfer=..., slot_countersink=..., front_chin_cutback=...)` (ZERO Booleans!).
  - Curved magazines: `weapons.add_quad_curved_magazine(...)` (pure-quad strip floorplate caps, ZERO center poles!).
  - Barrels, flash hiders, suppressors & optic tubes: `weapons.add_quad_revolve_y(..., bore_r=...)` / `weapons.add_quad_revolve_axis(...)` (even radial segments, hollow bore-through returns).
- **Archival Precision CAD Deliverables (`build123d`):**
  - When CAD `.step` / `.stl` deliverables are requested, generate matching parametric `build123d` assemblies in `cad/` with `fillet()`/`chamfer()` wrapped in `try/except`, fine tessellation (`tolerance=0.0004`, `angular_tolerance=0.08`), and ALWAYS visually verify `cad_bridge.render_cad_preview_sheet` before shipping!

## 3. Modular Separation, Sockets, Glass & Scale Contract

- **Strict `1:1 m` Scale:** Author, QA, bake, and export at `1:1 m` (`+Y` forward toward muzzle, `+Z` up, `blend_scale_factor = 1.0`, NEVER `ARCH_SCALE 4.0x`!).
- **Modular Attachments & `SOCKET_*` Empties:** Keep every detachable attachment (receiver, barrel, handguard, suppressor, muzzle brake, optic, front/rear BUIS, stock, foregrip, pistol grip, magazine, charging handle, bolt) as a separate watertight mesh (`<= 20,000` tris/MeshPart) mounted on canonical sockets from `weapons.WEAPON_SOCKET_CONTRACT` (`SOCKET_Optic`, `SOCKET_Muzzle`, `SOCKET_Underbarrel`, `SOCKET_Stock`, `SOCKET_Magazine`, `SOCKET_Grip`, `SOCKET_ChargingHandle`, etc.).
- **Strict Optic Lens Separation:** Keep EVERY scope/red-dot objective and ocular lens as its own separate `*_Glass` mesh (`sc_role = "glass"`), NEVER merged with opaque aluminum or polymer housings (`glass-separation-audit`).
- **Dark Anodized Metal Bake Guardrail:** Keep temporary float32 bake targets in `"Non-Color"` inside `vflib.bake.bake_pbr_set` (v2.2 default) so dark matte-black anodized receivers never suffer double-gamma sRGB washout!

## 4. Verification Gates, Topology Macros & Iteration Budget

1. **Clay + Wireframe Topology & 3D Asset Normal Verification:** Inspect BOTH `contact_sheet_topology.png` (Light-Gray Clay + Wireframe close-ups of curved grips/stocks/shrouds/optics) **AND** `qa_contact_normal_audit.png` / `normal_verification.png` (4-panel **3D Asset Camera-Space Normal vs Ref NB3 Normal** angular error heatmap & bevel/curve agreement rendered in Blender Cycles `Raw` mode by `ref_audit.render_model_camera_normal_map`). Even if 2D silhouette IoU is `0.95+`, flat-box stocks/grips/receivers or missing 45° chamfers light up bright RED and cap `honest_rating <= 7.0/10` (`flat_box_defect`) until fixed!
2. **Core-Locked Millimeter Diffs:** Read `reference_audit.per_ref[*].part_diffs_mm` and `core_locked_iou` in `qa_report.json` to make exact surgical millimeter corrections (`REAR/FRONT/TOP/BOT`) instead of guessing!
3. **Iteration Quota & Plateau Protection:** Respect the `10` iterations/session quota (`review_loop.max_iterations_per_session = 10`) and 3-iteration plateau hard-pass (`HARD_PASS_PLATEAU` when `0` QA errors). When the user requests follow-up modifications after passing, run `vforge review new-session "<asset_dir>" --budget 10` to unlock 10 fresh iterations.
4. **Roblox Studio Matched-Perspective Verification:** Run `vforge roblox-verify "<asset_dir>"` (calls `velum_forge.roblox_verify.generate_roblox_verify_luau`) to generate `<Slug>_RobloxVerifyCam.luau` and verify the imported weapon inside Roblox Studio from the exact focal length, azimuth, elevation, and framing of each reference photo!
