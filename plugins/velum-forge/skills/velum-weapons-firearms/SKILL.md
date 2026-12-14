---
name: velum-weapons-firearms
description: Production engineering methodology for modular CAD + pure-quad firearms and tactical weapons (`--kind weapon`, subcategories `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`, `melee_blade`) using `vflib.weapons`, per-part Depth/Normal reference forensics, cross-reference loadout/offset reconciliation, zero-Steiner-pole quad flow, canonical `SOCKET_*` modular attachments, separate `*_Glass` optic lenses, and Roblox Studio perspective verification. Activate whenever building, refining, or auditing any firearm, SMG, rifle, pistol, shotgun, optic, suppressor, or melee weapon.
---

# Velum Forge — Weapons & Modular Firearms Standard (`velum-weapons-firearms`)

Use this skill whenever building or refining any asset in the **`weapon`** category (`smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`, `melee_blade`).

## 1. Stage 0 Per-Part Nano Banana 3 Depth/Normal Forensics & Cross-Reference Reconciliation (MANDATORY)

Before writing a single line of geometry:
1. Run `vforge analyze-ref "<asset_dir>" --kind weapon --nanobanana` to generate **Nano Banana 3** Depth + OpenGL Tangent-Space Normal maps (`gemini-3-pro-image` / `gemini-nano-banana-2.1` via Gemini GA `/v1/interactions` + `gemini-4-hydrogen` when `GEMINI_API_KEY` is set, OR automatic `references/nanobanana/nanobanana_prompts.json` prompt manifest when offline).
   - **Antigravity Built-In Nano Banana (`image-generator`) Workflow (Zero API Key Required):** When `GEMINI_API_KEY` is not set in the shell, invoke the built-in `image-generator` subagent with the canonical prompts from `references/nanobanana/nanobanana_prompts.json` (or `build_nanobanana_depth_prompt` / `build_nanobanana_normal_prompt`) on the canonical studio references, then register them 1:1 onto the source reference foreground bbox (`register_external_map_to_ref_bbox`) via:
     ```powershell
     vforge analyze-ref "<asset_dir>" --kind weapon --import-depth <stem>=<depth_nb.jpg> --import-normal <stem>=<normal_nb.jpg>
     ```
     (Or place `<stem>_depth_nb.{png,jpg}` / `<stem>_normal_nb.{png,jpg}` directly in `references/depth_normal/` — `analyze-ref` auto-discovers and 1:1 registers them, and automatically derives OpenGL normals from Nano Banana depth when only depth is imported!)
2. Inspect EVERY generated Stage 0 sheet via `read_file`:
   - `references/depth_normal/*_relief_sheet.png` (RGB | Nano Banana 3 Depth | Nano Banana 3 Tangent-Space Normal, verifying `reg_iou` alignment) to read true bevel widths, rail lug pitch, flat machined receiver planes, 45° handguard bevels, recessed M-LOK slots, and grip contours.
   - `references/parts/<ref_stem>/*_card.png` — inspect **EACH component individually** (`stock_rear`, `rear_receiver_controls`, `upper_receiver_ejection`, `optic_top_rail`, `pistol_grip_trigger`, `magazine_magwell`, `handguard_mlok`, `foregrip_underbarrel`, `muzzle_barrel`) so NO attachment (scope, stock, grip, suppressor, magazine) is improvised or poorly shaped!
3. **Reconcile Cross-Reference Variant & Position Differences (`cross_ref_reconciliation`):**
   - Real weapon reference packs almost always mix configurations (e.g., Ref 1 has folding skeleton stock, Ref 2 has telescoping PDW stock + suppressor + foregrip, Ref 3 has no stock, Ref 4 has a different optic or the same optic slid forward along the top Picatinny rail).
   - Lock the **invariant core** (upper/lower receiver, bore axis, rail deck height, magwell) first.
   - Assign explicit per-reference `role` (`canonical_studio`, `alternate_variant`, `hero_perspective`, `oblique_detail`), `loadout_parts` (list of visible part names matching that photo), and `part_offsets` (`{"PartName": [dx, dy, dz]}` when an optic/foregrip sits forward/back on the rail in a given photo) inside `asset_spec.json`.
   - Real camera photos are **ALWAYS perspective** — never force orthographic blueprint planes or `--ortho-grid` onto real photographs!

## 2. Pure-Quad Flow (`vflib.weapons`) vs Archival B-Rep CAD (`build123d`)

**CRITICAL TOPOLOGY RULE:** Never export curved, ergonomic, or multi-filleted weapon meshes directly from OpenCascade B-Rep Delaunay tessellation into game-ready `.blend`/`.glb`/`.fbx` meshes! Delaunay tessellation creates Steiner starburst poles (`valence >= 9`), needle sliver fans (`< 4.5°`), and warped smooth-shading diagonal kinks (`> 38°`) — all hard-failed by `topology-hygiene-audit`!

- **Game-Ready Watertight Topology (`vflib.weapons` — Pure Quads First):**
  - Top/bottom/rear MIL-STD-1913 rails & clamps: `weapons.add_quad_picatinny_rail_y`, `add_quad_rear_1913_rail_z`, `add_quad_picatinny_clamp`, phase-locked cleanly via `weapons.compute_midlug_y(...)` (`0` rail-end Z-fighting, `0.000 mm` gaps!).
  - Perforated M-LOK handguard with optional 45° lower front chin cutback: `weapons.add_perforated_octagonal_handguard(..., front_chin_cutback=...)` (ZERO Booleans!).
  - Curved magazines: `weapons.add_quad_curved_magazine(...)` (pure-quad strip floorplate caps, ZERO center poles!).
  - Pistol grips & vertical foregrips: `weapons.add_quad_ergonomic_grip(...)` (superellipse pure-quad loft + concentric strip caps).
  - Barrels, flash hiders, suppressors & optic tubes: `weapons.add_quad_revolve_y(..., bore_r=...)` (even radial segments, hollow bore-through returns).
  - Finalize every mesh with `weapons.finalize_quad_weapon_part(..., sharp_deg=34.0, weighted_normal=True)`.
- **Archival Precision CAD Deliverables (`build123d`):**
  - When CAD `.step` / `.stl` deliverables are requested, generate matching parametric `build123d` assemblies in `cad/` with `fillet()`/`chamfer()` wrapped in `try/except`, fine tessellation (`tolerance=0.0004`, `angular_tolerance=0.08`), and ALWAYS visually verify `cad_bridge.render_cad_preview_sheet` before shipping!

## 3. Modular Separation, Sockets, Glass & Scale Contract

- **Strict `1:1 m` Scale:** Author, QA, bake, and export at `1:1 m` (`+Y` forward toward muzzle, `+Z` up, `blend_scale_factor = 1.0`, NEVER `ARCH_SCALE 4.0x`!).
- **Modular Attachments & `SOCKET_*` Empties:** Keep every detachable attachment (receiver, barrel, handguard, suppressor, muzzle brake, optic, front/rear BUIS, stock, foregrip, pistol grip, magazine, charging handle, bolt) as a separate watertight mesh (`<= 20,000` tris/MeshPart) mounted on canonical sockets from `weapons.WEAPON_SOCKET_CONTRACT` (`SOCKET_Optic`, `SOCKET_Muzzle`, `SOCKET_Underbarrel`, `SOCKET_Stock`, `SOCKET_Magazine`, `SOCKET_Grip`, `SOCKET_ChargingHandle`, etc.).
- **Strict Optic Lens Separation:** Keep EVERY scope/red-dot objective and ocular lens as its own separate `*_Glass` mesh (`sc_role = "glass"`), NEVER merged with opaque aluminum or polymer housings (`glass-separation-audit`).
- **Dark Anodized Metal Bake Guardrail:** Keep temporary float32 bake targets in `"Non-Color"` inside `vflib.bake.bake_pbr_set` (v2.2 default) so dark matte-black anodized receivers never suffer double-gamma sRGB washout!

## 4. Verification Gates, Topology Macros & Iteration Budget

1. **Clay + Wireframe Topology Check:** Inspect `contact_sheet_topology.png` (Light-Gray Clay + Wireframe close-ups of curved grips/stocks/shrouds/optics) on EVERY QA run — dark anodized shaders hide shading kinks that clay exposes instantly!
2. **Core-Locked Millimeter Diffs:** Read `reference_audit.per_ref[*].part_diffs_mm` and `core_locked_iou` in `qa_report.json` to make exact surgical millimeter corrections (`REAR/FRONT/TOP/BOT`) instead of guessing!
3. **Iteration Quota & Plateau Protection:** Respect the `10` iterations/session quota (`review_loop.max_iterations_per_session = 10`) and 3-iteration plateau hard-pass (`HARD_PASS_PLATEAU` when `0` QA errors). When the user requests follow-up modifications after passing, run `vforge review new-session "<asset_dir>" --budget 10` to unlock 10 fresh iterations.
4. **Roblox Studio Matched-Perspective Verification:** Generate `<Asset>_RobloxVerifyCam.luau` via `velum_forge.roblox_verify.generate_roblox_camera_script(...)` to verify the imported weapon inside Roblox Studio from the exact focal length, azimuth, elevation, and framing of each reference photo!
