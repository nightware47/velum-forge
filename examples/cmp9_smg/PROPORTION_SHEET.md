# Stage 0 Proportion Sheet & Engineering Brief — Caracal CMP 9 Modular 9mm Submachine Gun

- **Category / Subcategory:** `weapon` / `smg_pdw` (Weapon — Submachine Gun / PDW)
- **QA Profile:** `roblox` | **Default Max Tris:** `45,000` | **Bake Res:** `2048x2048`
- **Prompt:** Production-grade modular Caracal CMP 9 9x19mm submachine gun built with build123d OpenCascade B-Rep CAD. Hero default loadout: Standard 9-inch barrel + octagonal M-LOK handguard, 5-ring ribbed tactical 9mm suppressor, Micro Red Dot optic on high riser with flipped-up front lens cap (separate glass lenses), folded front & rear BUIS, Caracal vertical foregrip on bottom Picatinny rail, telescoping twin-rail PDW stock on rear 1913 rail, 30-rd curved 9mm magazine, detachable ergonomic stippled Caracal pistol grip, ambidextrous T-charging handle, and field-strip internal blowback BCG + hammer. Full modular detachable kit stowed in organized sub-collections & individual GLB/STEP files: CMP 9K 6-inch barrel + K M-LOK handguard, birdcage flash hider, EOTech EXPS holographic sight, deployed front/rear BUIS, AFG-2 angled foregrip, side-folding skeleton truss stock, M4 collapsible carbine stock w/ 1913 buffer adapter, minimalist folding single-strut brace, and 20-rd compact magazine.

## 1. Anchor Datum & Scale Contract
```json
{
  "anchor_datum": {
    "ground_z_m": 0.0,
    "authoring_unit": "1:1 m"
  },
  "scale_export_contract": {
    "authoring_unit": "1:1 m (NEVER ARCH_SCALE 4.0x)",
    "blend_scale_factor": 1.0,
    "roblox_studs_per_meter": 3.5714,
    "max_tris_per_meshpart": 20000
  }
}
```

## 2. Proportion Grammar & Measured Proportions
- **`overall_length_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Muzzle-to-buttpad total length in primary configuration (typically 0.58-0.78 m with stock/suppressor)*
- **`receiver_length_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Rear 1913 plate to upper-handguard seam (invariant core datum across all variants)*
- **`barrel_length_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Chamber-to-muzzle barrel length (e.g. 0.140-0.230 m)*
- **`bore_axis_height_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Height from trigger guard / grip datum to bore centerline & top rail deck*
- **`mag_sweep_angle_deg`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Forward magazine cant & curvature radius matching caliber (9x19mm curved stick)*
- **`reference_subject_aspect_w_over_h`**: `1.984`

## 3. Reference Measurement Grids, Depth/Normal Maps & Per-Part Feature Cards
- `01_hero_left_folding_stock.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[60, 44, 1024, 530]`, `aspect=1.984`, `palette={'mean': '#35363A', 'p25': '#0D0F12', 'p75': '#46494E', 'dominant': ['#010203', '#0A0C0E', '#212226', '#0E1013', '#18191C']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_01_hero_left_folding_stock.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\01_hero_left_folding_stock_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (beveled_faceted), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (beveled_faceted), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (beveled_faceted)
- `02_hero_left_suppressed_sand.jpg` (`mode=nanobanana_normal_mask`, role=`alternate_variant`, `bbox=[38, 108, 994, 471]`, `aspect=2.634`, `palette={'mean': '#443E3C', 'p25': '#161616', 'p75': '#58585B', 'dominant': ['#AB8771', '#D0A78B', '#0E0C0C', '#2E2624', '#3D4045']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_02_hero_left_suppressed_sand.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\02_hero_left_suppressed_sand_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (beveled_faceted), `rear_receiver_controls` (beveled_faceted), `upper_receiver_ejection` (beveled_faceted), `optic_top_rail` (beveled_faceted), `pistol_grip_trigger` (beveled_faceted), `magazine_magwell` (beveled_faceted), `handguard_forend` (beveled_faceted), `foregrip_underbarrel` (slotted_recessed_complex), `muzzle_barrel` (horizontal_cylinder)
- `03_ortho_side_right_cmp9k.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[146, 56, 873, 522]`, `aspect=1.56`, `palette={'mean': '#6B6A6A', 'p25': '#4A4949', 'p75': '#888787', 'dominant': ['#767576', '#8D8B8C', '#696969', '#989698', '#353535']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_03_ortho_side_right_cmp9k.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\03_ortho_side_right_cmp9k_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (beveled_faceted), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (beveled_faceted), `foregrip_underbarrel` (beveled_faceted), `muzzle_barrel` (beveled_faceted)
- `04_ortho_side_left_m4_stock_reddot.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[12, 6, 740, 405]`, `aspect=1.825`, `palette={'mean': '#57565B', 'p25': '#343438', 'p75': '#747379', 'dominant': ['#09090D', '#3F3E43', '#26252A', '#616065', '#4F4E53']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_04_ortho_side_left_m4_stock_reddot.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\04_ortho_side_left_m4_stock_reddot_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (beveled_faceted), `rear_receiver_controls` (beveled_faceted), `upper_receiver_ejection` (beveled_faceted), `optic_top_rail` (beveled_faceted), `pistol_grip_trigger` (slotted_recessed_complex), `magazine_magwell` (beveled_faceted), `handguard_forend` (beveled_faceted), `foregrip_underbarrel` (beveled_faceted), `muzzle_barrel` (beveled_faceted)
- `05_ortho_side_right_brace_buis.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[10, 2, 844, 355]`, `aspect=2.363`, `palette={'mean': '#474F57', 'p25': '#222D38', 'p75': '#646C71', 'dominant': ['#02050F', '#131D2A', '#25313D', '#515B62', '#5F686D']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_05_ortho_side_right_brace_buis.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\05_ortho_side_right_brace_buis_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (beveled_faceted), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (beveled_faceted), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (flat_planar), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (beveled_faceted)
- `06_photo_left_eotech_afg_pdw.jpg` (`mode=outdoor_perspective`, role=`hero_perspective`, `bbox=[92, 49, 829, 568]`, `aspect=None`, `palette={'mean': '#676A6B', 'p25': '#1E2023', 'p75': '#94A0A7', 'dominant': ['#8CA2AD', '#84959E', '#1A1B1E', '#1E2226', '#0F1011']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_06_photo_left_eotech_afg_pdw.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\06_photo_left_eotech_afg_pdw_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (flat_planar), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (flat_planar), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (flat_planar)
- `07_quarter_left_high_no_mag.jpg` (`mode=studio_backdrop`, role=`oblique_detail`, `bbox=[0, 20, 640, 342]`, `aspect=1.988`, `palette={'mean': '#383839', 'p25': '#151516', 'p75': '#3F3F41', 'dominant': ['#030304', '#0B0C0D', '#2F3031', '#38393A', '#1A1A1B']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_07_quarter_left_high_no_mag.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\07_quarter_left_high_no_mag_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (flat_planar), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (flat_planar), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (flat_planar)
- `08_detail_field_strip_bcg.jpg` (`mode=outdoor_perspective`, role=`oblique_detail`, `bbox=[45, 44, 518, 501]`, `aspect=None`, `palette={'mean': '#615F5D', 'p25': '#292724', 'p75': '#9F9B98', 'dominant': ['#1F1C1A', '#302E2C', '#0A0909', '#565554', '#4C4A4A']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_08_detail_field_strip_bcg.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\08_detail_field_strip_bcg_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (flat_planar), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (flat_planar), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (flat_planar)
- `09_closeup_lower_receiver_uae.jpg` (`mode=studio_backdrop`, role=`oblique_detail`, `bbox=[23, 259, 989, 903]`, `aspect=1.5`, `palette={'mean': '#595959', 'p25': '#434343', 'p75': '#717171', 'dominant': ['#6D6D6D', '#656565', '#121212', '#858585', '#565656']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_09_closeup_lower_receiver_uae.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\09_closeup_lower_receiver_uae_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (flat_planar), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (flat_planar), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (flat_planar)
- `10_quarter_left_front_handguard_mro.png` (`mode=outdoor_perspective`, role=`oblique_detail`, `bbox=[30, 16, 343, 183]`, `aspect=None`, `palette={'mean': '#393E3E', 'p25': '#10181C', 'p75': '#505452', 'dominant': ['#010407', '#081015', '#131D20', '#272E30', '#1F2324']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_10_quarter_left_front_handguard_mro.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\10_quarter_left_front_handguard_mro_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (beveled_faceted), `optic_top_rail` (beveled_faceted), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (slotted_recessed_complex), `handguard_forend` (beveled_faceted), `foregrip_underbarrel` (beveled_faceted), `muzzle_barrel` (beveled_faceted)
- `11_closeup_right_controls_grip.jpg` (`mode=outdoor_perspective`, role=`oblique_detail`, `bbox=[48, 48, 552, 552]`, `aspect=None`, `palette={'mean': '#7B7B7B', 'p25': '#3E3E3E', 'p75': '#8D8D8D', 'dominant': ['#FFFFFF', '#141414', '#888888', '#4D4D4D', '#363636']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_11_closeup_right_controls_grip.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\11_closeup_right_controls_grip_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar), `rear_receiver_controls` (flat_planar), `upper_receiver_ejection` (flat_planar), `optic_top_rail` (flat_planar), `pistol_grip_trigger` (flat_planar), `magazine_magwell` (flat_planar), `handguard_forend` (flat_planar), `foregrip_underbarrel` (flat_planar), `muzzle_barrel` (flat_planar)

### Cross-Reference Variant & Offset Reconciliation
- Stock variant mismatch: rear stock detected in ['02_hero_left_suppressed_sand.jpg', '04_ortho_side_left_m4_stock_reddot.jpg', '05_ortho_side_right_brace_buis.jpg'] vs compact/stockless rear in ['01_hero_left_folding_stock.jpg', '03_ortho_side_right_cmp9k.jpg'] — assign per-reference `loadout_parts` in `asset_spec.json`!
- Underbarrel foregrip present in ['01_hero_left_folding_stock.jpg'] vs bare handguard in ['02_hero_left_suppressed_sand.jpg', '03_ortho_side_right_cmp9k.jpg', '04_ortho_side_left_m4_stock_reddot.jpg', '05_ortho_side_right_brace_buis.jpg'] — toggle foregrip via per-reference `loadout_parts`!
- Overall silhouette aspect varies significantly across studio refs (1.56 to 2.63) — indicates different stock/muzzle/suppressor attachments or oblique camera foreshortening.

## 4. Feature Inventory & Detail Strategy
- [ ] Lock `overall_length_m` (Muzzle-to-buttpad total length in primary configuration (typically 0.58-0.78 m with stock/suppressor))
- [ ] Lock `receiver_length_m` (Rear 1913 plate to upper-handguard seam (invariant core datum across all variants))
- [ ] Lock `barrel_length_m` (Chamber-to-muzzle barrel length (e.g. 0.140-0.230 m))
- [ ] Lock `bore_axis_height_m` (Height from trigger guard / grip datum to bore centerline & top rail deck)
- [ ] Lock `mag_sweep_angle_deg` (Forward magazine cant & curvature radius matching caliber (9x19mm curved stick))

```json
{
  "detail_tier": "high",
  "geometry_threshold_mm": 2.0,
  "texture_only_below_mm": 2.0,
  "default_max_tris": 45000,
  "default_bake_res": 2048
}
```

## 5. Subcategory Construction Rules
- Stage 0 Mandatory Per-Part Forensics: Run `vforge analyze-ref <dir> --kind weapon` to generate Depth + Tangent-Space Normal maps (`references/depth_normal/`) and individual RGB|Depth|Normal feature cards (`references/parts/`) for EVERY component (receiver, handguard, stock, optic, muzzle, magazine, pistol grip, foregrip) before writing geometry.
- Reconcile cross-reference differences explicitly in `asset_spec.json` (`role`, `loadout_parts`, `part_offsets`): e.g. Ref 1 stock A vs Ref 2 stock B, or Ref 3 optic slid forward along the top rail — NEVER let different loadouts or cluttered outdoor shots corrupt core receiver proportions.
- Build curved, ergonomic, and perforated weapon components using structured pure-quad flow (`vflib.weapons`: `add_quad_picatinny_rail_y`, `add_quad_picatinny_clamp`, `add_perforated_octagonal_handguard`, `add_quad_curved_magazine`, `add_quad_ergonomic_grip`, `add_quad_revolve_y`) — ZERO Booleans, ZERO Delaunay soup, ZERO Steiner starburst poles (`valence >= 9`), ZERO needle slivers.
- Keep EVERY modular attachment (barrel, suppressor, muzzle brake, handguard, optic, flip-up sights, stock, pistol grip, foregrip, magazine, charging handle) as its own separate watertight Mesh object (`<= 20,000` tris/MeshPart) mounted on canonical `SOCKET_*` anchors with mid-lug Picatinny slot phase alignment (`compute_midlug_y`) and `0.000 mm` air gaps.
- Keep optical scope/red-dot lenses as separate `*_Glass` meshes (`sc_role='glass'`) — NEVER merge glass lenses with opaque aluminum or polymer housings.
- Author & save at strict `1:1 m` real-world scale (`blend_scale_factor = 1.0`, NEVER `ARCH_SCALE 4.0x`), verify against real photos strictly in perspective (`vforge qa` + `contact_sheet_topology.png`), export archival CAD `.step`/`.stl` when requested, and generate a matched Roblox Studio perspective verification rig via `velum_forge.roblox_verify`.
- Lock invariant core receiver dimensions first before attaching interchangeable stocks, handguard lengths (Standard vs K), optics, foregrips, and muzzle devices.
- Verify exact 45-degree lower front handguard chin cutbacks, scalloped ejection port pockets, ambidextrous paddle/button controls, and hollow flash-hider/suppressor baffles against per-part Depth/Normal cards.

## 6. Anti-Pattern Banlist
- NEVER model grips, stocks, shrouds, or optics by stacking raw un-beveled primitive boxes or triangulated Boolean soups.
- NEVER leave Delaunay Steiner starburst poles (`valence >= 9`), needle slivers (`< 4.5 deg`), or smooth-shading diagonal kinks (`> 38 deg`) — inspect `contact_sheet_topology.png` (Light-Gray Clay + Wireframe) before baking.
- NEVER treat real firearm photos as orthographic blueprints — real objects photographed by cameras are ALWAYS perspective.
- NEVER mix glass scope lenses with opaque receiver/optic materials on the same mesh, and NEVER leave rail-end Z-fighting or floating attachment gaps.

## 7. Mandatory Audits & Post-Export Verifiers
- **Enabled Audits:** `topology-hygiene-audit`, `seam-gap-audit`, `detail-consistency`, `glass-separation-audit`, `cad-sharp-creases`, `island-normal-uv-audit`, `uv-budget-audit`, `z-fighting`, `ref-audit`
- **Macro View:** 6-view material + 4-view diag + Light-Gray Clay & Wireframe `contact_sheet_topology.png`
- **Macro View:** 15-35 cm macros: Receiver/Controls, Handguard/M-LOK/Chin-Bevel, Optic/Rail Clamp, Grip/Magwell, Stock Hinge, Muzzle/Suppressor
- **Macro View:** Matched Perspective 4-Panel Ghost/Diff `ref_comparison.png` with per-ref `loadout_parts` & `part_offsets` + core-locked mm diffs
- **Post-Export:** audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, 0 mixed glass, topology-hygiene PASS, <=20k tris/part, 1:1 m GLB)
- **Post-Export:** Roblox Studio matched-perspective verification rig (`velum_forge.roblox_verify`)

## Weapon Part Engineering Presets (`smg_pdw` — Non-Copy-Paste Guides)

> **CRITICAL:** STRICT NON-COPY-PASTE ENGINEERING GUIDE: Each Weapon Part Preset below defines topology strategy, Stage 0 RGB ZOOM vs NB3 NORMAL reading rules, `vflib.weapons` primitive selection, `material_class` crease angle (< 38 deg), mechanical clearances, and anti-pitfalls. NEVER copy-paste dimensions, cross-sections, bevel widths, rail lengths, slot counts, or attachment shapes from another firearm (e.g. CMP 9). Measure EVERY proportion, chamfer angle, curve, and hardware count directly from the active weapon's Stage 0 references and `asset_brief.json`.

### First-Try Clearance Contract & Tier Radial Budget
- **Same-facing outer shells/skirts/roofs:** `>= 1.2 mm` (exceeds `zf_eps = 1.0 mm`)
- **Anti-parallel inner/overlap seams:** `>= 0.7 mm` (exceeds `anti_eps = 0.5 mm`)
- **Control pocket reveal / optic hinge gap:** `>= 1.2 mm` / `>= 1.2 mm`
- **Rollmark & Safe/Semi pictogram flat margin:** `>= 4.0 mm` (pocket floor inside `GraphicUV` `|x|` threshold)
- **Trigger / Hammer / BCG internal clearance:** `>= 2.0 mm`
- **Tier-Bound Radial Segments:** Always call `vflib.weapons.tier_segs()` and `tier_corner_segs()` (`low=8/1`, `standard=16/3`, `high=24/5`, `ultra=32/7`).

### `upper_receiver` — Upper Receiver / Slide / Monolithic Chassis
- **Socket:** `Core` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Read `NB3 NORMAL` first to separate flat machined flank slabs (`#8080FF`) from chamfered upper/lower shoulders, scalloped lightening cuts, and stepped ejection bezels.
  - Verify exact serration/chevron count, ejection-port corner radii, brass deflector geometry, and Picatinny slot count strictly on `RGB ZOOM`.
  - Measure overall receiver height/length from the invariant core datum (bore centerline to top rail deck) before adding stocks or handguards.
- **Pure-Quad Topology Strategy:**
  - Build each left and right receiver flank as ONE monolithic `add_quad_milled_wall_yz` spanning the full receiver Y range — pass all blind pockets, stepped-bezel through ejection ports, and native `chevron_band` serrations into that single wall.
  - Join the roof spine, top rail, rear 1913/buffer interface, and inner floor cleanly around the real hollow interior so the Bolt Carrier Group (BCG) is genuinely visible through the ejection port.
  - Keep `bevel_segs >= 2` on machined corners and split any non-planar corner ramp quads (`dot < 0.88`) automatically via `vflib.weapons`.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_quad_milled_wall_yz`, `vflib.weapons.add_quad_picatinny_rail_y`, `vflib.weapons.add_quad_rear_1913_rail_z`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Step outer roof/skirt shoulders inward `>= 1.2 mm` (`same_facing_min_mm`) relative to monolithic flank walls so outer skins never coplanar Z-fight.
  - Maintain `>= 0.7 mm` (`anti_parallel_min_mm`) vertical/lateral separation between upper skirt undersides and flank bottom edges.
  - Keep internal receiver cavity clear of BCG outer walls by `>= 1.2 mm` across the entire ejection-port stroke.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER assemble a receiver flank from 2+ touching wall blocks (creates non-manifold seams and Z-fighting).
  - NEVER glue raised vertical bars onto a flat wall instead of cutting true recessed `chevron_band` / slide serrations.
  - NEVER close the ejection port with a painted black sticker or drop CNC milled pockets during pure-quad conversion.

### `lower_receiver` — Lower Receiver / Frame / Magwell & Trigger Guard
- **Socket:** `Core_Lower` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Inspect `NB3 NORMAL` to distinguish recessed trapezoidal/stepped lightening pockets and control channels from flush forged flats and flared magwell chamfers.
  - Read `RGB ZOOM` to map exact rollmark/engraving zones, Safe/Semi/Auto pictogram positions, takedown-pin bosses, and trigger-guard sweep radius.
  - Yaw Guardrail: never carve an exaggerated 50 deg front bevel onto a square-front magwell solely because a slightly yawed side photo shows a thin cyan `-X` strip.
- **Pure-Quad Topology Strategy:**
  - Author each side wall as a single monolithic `add_quad_milled_wall_yz` containing all control pockets, lightening recesses, and mag-release bays cleanly.
  - Loft the flared magwell funnel via `rounded_profile_ring_2d(..., segs_per_corner=2)` + `add_quad_loft_rings`, and sweep the curved trigger guard via `add_quad_beveled_strut_yz`.
  - Keep the FCG pocket hollow so the pivoting trigger shoe and internal hammer sit cleanly inside without clipping side walls.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_quad_milled_wall_yz`, `vflib.weapons.rounded_profile_ring_2d`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_beveled_strut_yz`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')`
- **Clearance Rules:**
  - Keep `>= 4.0 mm` (`pictogram_margin_mm`) flat margin around Safe/Semi/Auto pictograms and rollmarks, and keep recessed pocket floors inside the `GraphicUV` `|x|` projection band so markings never clip or project onto bevel lips.
  - Maintain `>= 1.2 mm` pocket reveal clearance around bolt-catch paddles, mag-release buttons, and selector drums.
  - Maintain `>= 2.0 mm` (`trigger_fcg_gap_mm`) clearance between inner lower walls and internal hammer/trigger linkages.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER build a lower receiver from flat un-beveled `bevel_end=0.0` slabs or stack +/-4 mm offset plates for lightening cuts.
  - NEVER let rollmark decals straddle a pocket lip or lose crispness due to low UV texel allocation.
  - NEVER merge the removable pistol grip, magazine, or articulated controls permanently when modular separation is requested.

### `handguard_forend` — Handguard / Free-Float Shroud / Pump Forend
- **Socket:** `SOCKET_Handguard` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Use `NB3 NORMAL` to read exact cross-section facets (octagonal 45 deg shoulders, asymmetric lower chamfers, cylindrical heatshields, or rounded ribbed pump forends) and countersunk slot lips.
  - ALWAYS count exact M-LOK / KeyMod / vent slots, anti-rotation tabs, and front chin cutback geometry on `RGB ZOOM`.
  - Check cross-reference variants (`Standard` vs `K-compact` length) before locking handguard length and under-rail span.
- **Pure-Quad Topology Strategy:**
  - Use `add_perforated_octagonal_handguard` with exact `chamfer`, `lower_chamfer`, `slot_countersink`, and `front_chin_cutback` for monolithic slotted shrouds — ZERO Booleans!
  - For ergonomic rounded shotgun pump forends or tapered polymer handguards, loft multi-station smooth profiles via `add_quad_loft_rings` / `add_quad_arch_loft_y`.
  - Phase-align any integral top or underbarrel Picatinny rail cleanly with the upper receiver rail pitch (`compute_midlug_y`) so continuity across the handguard seam is exact.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_perforated_octagonal_handguard`, `vflib.weapons.add_quad_picatinny_rail_y`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Maintain `>= 2.0 mm` radial clearance between inner handguard walls and the free-floating barrel / gas block.
  - Seat the rear handguard collar flush (`0.000 mm` gap) or stepped cleanly against the upper receiver front face without coplanar skin overlap (`>= 1.2 mm` step if sleeved).
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER boolean-cut M-LOK or cooling slots out of a cylinder/box (creates Steiner starburst poles and shredded sliver fans).
  - NEVER drop asymmetric lower chamfers or front 45 deg chin bevels that define the firearm's unmistakable silhouette.
  - NEVER mismatch top-rail lug pitch between upper receiver and handguard.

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
  - Keep opaque optic housing (`*_Body`) and transparent coated objective/ocular lenses (`*_Glass`, `sc_role='glass'`) strictly as SEPARATE mesh objects (`glass-separation-audit`).
  - Phase-lock the Picatinny rail clamp to the nearest rail valley via `compute_midlug_y` + `add_quad_picatinny_clamp(bevel_segs=2)`.
  - Build open flip-up lens caps with concave multi-station `add_quad_cup_revolve` (real inner cup + lip rim), turrets/knobs with `add_quad_revolve_axis`, and holographic hoods with `add_quad_arch_loft_y`.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.compute_midlug_y`, `vflib.weapons.add_quad_picatinny_clamp`, `vflib.weapons.add_quad_revolve_y`, `vflib.weapons.add_quad_cup_revolve`, `vflib.weapons.add_quad_revolve_axis`, `vflib.weapons.add_quad_arch_loft_y`
- **Clearance Rules:**
  - Maintain `>= 1.2 mm` (`optic_hinge_gap_mm`) clearance between flip-cap hinge knuckles / rail-clamp cheeks and the main optic tube or Picatinny lug ends.
  - Recess `*_Glass` lenses `>= 2.0 mm` inside the objective/ocular hood bezel with zero coplanar overlap against inner tube caps.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER merge `*_Glass` lens materials onto the opaque optic housing mesh.
  - NEVER build open flip-up lens caps as flat solid hockey-puck cylinders.
  - NEVER eyeball optic Y position onto a Picatinny rail without `compute_midlug_y` (causes lug-end Z-fighting).

### `iron_sights_buis` — Backup Iron Sights (Folded & Deployed BUIS / Fixed Sights)
- **Socket:** `SOCKET_FrontSight` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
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
- **Socket:** `SOCKET_Grip` | **Material Class:** `polymer_molded` (`37 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Inspect `NB3 NORMAL` (`vertical_curved_ergonomic`) to capture palm swell, front-strap pinch, backstrap arch, finger-groove pitch, and smooth side-wall rollover.
  - Measure exact grip rake angle (`15–22 deg`), trigger-reach distance, and bottom heel flare on `RGB ZOOM`.
  - Distinguish molded polymer texture (stippling/rib panels -> PBR Normal/Roughness shader) from true > 2 mm macro contours (beavertail, finger grooves, flared lip -> real 3D geometry).
- **Pure-Quad Topology Strategy:**
  - Loft pistol grips and vertical foregrips using `add_quad_ergonomic_grip(segs=tier_segs(), superellipse_p=2.0, front_pinch=..., rear_swell=...)` with concentric pure-quad strip caps.
  - Build angled foregrips (AFG) and smooth thumb shelves with multi-station `add_quad_loft_rings` / `add_quad_beveled_strut_yz` + `rounded_profile_ring_2d`.
  - Use `material_class='polymer_molded'` (`37.0 deg`, strictly `< 38 deg`) + `WEIGHTED_NORMAL` so organic grip curves shade like real injection-molded polymer without hard facet seams.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.tier_segs`, `vflib.weapons.add_quad_ergonomic_grip`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_picatinny_clamp`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='polymer_molded')`
- **Clearance Rules:**
  - Seat grip tang flush into the lower receiver grip boss (`0.000 mm` air gap) while stepping internal tang surfaces `>= 1.2 mm` clear of outer lower flanks.
  - Phase-lock rail-mounted foregrips cleanly to the bottom Picatinny rail via `compute_midlug_y`.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER use boxy `superellipse_p=2.6` squircles or B-Rep Delaunay tessellation on ergonomic grips (creates flat slabs or spiderweb shading kinks).
  - NEVER model < 1.5 mm stippling dots as 3D micro-cubes glued over the grip surface.
  - NEVER leave a visible daylight gap between the grip beavertail and the lower receiver tang.

### `magazine_and_ammo` — Curved / Straight Magazine, Floorplate & Visible Top Round
- **Socket:** `SOCKET_Magazine` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Measure exact magazine insertion cant, sweep radius (straight vs gentle 9mm curve vs steep 7.62 curve), witness-hole/rib count, and baseplate lip angle strictly on `RGB ZOOM`.
  - Read `NB3 NORMAL` for corner-chamfer width, stamped side stiffening flutes, and beveled polymer floorplates.
  - Yaw Guardrail: never misread a thin foreshortened front wall in a yawed side photo as a steep diagonal front chamfer.
- **Pure-Quad Topology Strategy:**
  - Loft the magazine body cleanly via `add_quad_curved_magazine` (even-vertex chamfered stations + pure-quad `_strip_cap_quads` floorplate/feed-lip caps — ZERO center poles!).
  - Add distinct stepped locking floorplate + beveled bottom pad and, when modular/field-strip views apply, a separate revolved brass/FMJ top cartridge (`*_Ammo`) seated cleanly between the feed lips.
  - Keep upper inserted magazine neck inset cleanly inside the hollow magwell (`>= 0.7 mm` anti-parallel / `>= 1.2 mm` same-facing clearance).
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_quad_curved_magazine`, `vflib.weapons.add_quad_loft_rings`, `vflib.weapons.add_quad_revolve_y`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')`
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
  - Verify cheek-rest elevation relative to the bore centerline and overall length-of-pull on `RGB ZOOM`.
- **Pure-Quad Topology Strategy:**
  - Build carbine/M4 arched cheek rests with `>= 10` smooth profile points per half-side via `add_quad_arch_loft_y` (NEVER coarse 5-point flat trapezoids!).
  - Build folding truss / skeleton A-frame struts via `add_quad_beveled_strut_yz(..., corner_segs=2)`, cylindrical buffer/PDW rods via `add_quad_revolve_y(..., segs=tier_segs())`, and curved ribbed rubber shoulder pads via monolithic `add_quad_buttpad_fluted(..., corner_segs=tier_corner_segs())`.
  - Use `material_class='forged_cast'` (`33.0 deg`) on hybrid metal-clamp + polymer stocks (like PDW twin-rail stocks) to eliminate planar clamp star-shading bleed, and `'polymer_molded'` (`37.0 deg`) / `'rubber_pad'` (`37.5 deg`) on pure molded shells/pads.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.tier_segs`, `vflib.weapons.tier_corner_segs`, `vflib.weapons.add_quad_arch_loft_y`, `vflib.weapons.add_quad_beveled_strut_yz`, `vflib.weapons.add_quad_buttpad_fluted`, `vflib.weapons.add_quad_revolve_y`
- **Clearance Rules:**
  - Use `corner_segs=tier_corner_segs()` (`5` on `high` tier -> `24` ring verts, `N_eff=24`) on `add_quad_buttpad_fluted` so curved loops pass `min_n_eff` cleanly on Iteration 1.
  - Seat rear 1913 clamp / hinge knuckle / buffer castle nut cleanly on `SOCKET_Stock` with `>= 1.2 mm` non-coplanar step clearance from receiver endplate faces.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER glue rectangular `segments=1` tread cubes onto a curved buttpad (always loft flutes directly via `add_quad_buttpad_fluted`).
  - NEVER model curved carbine/M4 cheek rests as boxy 5-point flat trapezoids.
  - NEVER apply `polymer_molded` (`37 deg`) globally to a hybrid metal-rail PDW stock with flat machined end-clamps (causes diagonal planar star-shading bleed -> use `forged_cast` `33 deg`).

### `controls_and_hardware` — Controls: Bolt Catch, Mag Release, Selector, Trigger, Pins & Fences
- **Socket:** `SOCKET_Selector` | **Material Class:** `forged_cast` (`33 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**
  - Inspect BOTH left AND right macro views (`RGB ZOOM` + `NB3 NORMAL`) — modern firearms often have asymmetric left/right controls (e.g. paddle on left, oval guarded button on right).
  - Distinguish negative-milled checkering/serration grooves cut INTO a rounded control pad from raised ridges, and note protective oval/stadium fences around magazine-release buttons.
- **Pure-Quad Topology Strategy:**
  - Build textured bolt-catch paddles, selector levers, and release buttons with `add_quad_milled_pad_yz` (negative-milled checkering/scallop grooves cut directly into a smooth bijective rounded pad — ZERO glued micro-cubes!).
  - Build recessed oval/stadium magazine-release protective fences via `add_quad_stadium_collar_yz` (one monolithic hollow ring — NEVER 2 disconnected straight bars!).
  - Revolve takedown/pivot pins and recessed dimples via `add_quad_revolve_axis`, and sweep curved trigger shoes cleanly via `add_quad_beveled_strut_yz`.
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_quad_milled_pad_yz`, `vflib.weapons.add_quad_stadium_collar_yz`, `vflib.weapons.add_quad_revolve_axis`, `vflib.weapons.add_quad_beveled_strut_yz`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')`
- **Clearance Rules:**
  - Keep `>= 1.2 mm` (`pocket_reveal_min_mm`) perimeter reveal between every recessed control pad and its surrounding milled receiver pocket wall.
  - Seat flush-mounted pins and stadium collars `>= 0.5 mm` into receiver flanks (no floating gaps, no coplanar overlap against outer flank skins).
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER glue arrays of tiny un-beveled cubes onto a control pad to fake checkering (causes Z-fighting, tri bloat, and boxy highlights).
  - NEVER fake a closed oval mag-release guard fence with 2 disconnected horizontal bars.
  - NEVER omit right-side controls because the primary hero reference only shows the left side.

### `charging_handle_and_internals` — Charging Handle, Bolt Carrier Group (BCG), Recoil Spring & Hammer
- **Socket:** `SOCKET_ChargingHandle` | **Material Class:** `cnc_billet` (`28 deg`) | **Subcategories:** `smg_pdw`, `rifle_carbine`, `pistol_handgun`, `shotgun_heavy`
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
