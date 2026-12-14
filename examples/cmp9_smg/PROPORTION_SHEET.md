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
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +26/-39° [261x181mm]), `rear_receiver_controls` (flat_planar bev +36/-29° [259x210mm]), `upper_receiver_ejection` (flat_planar bev +36/-29° [301x193mm]), `optic_top_rail` (beveled_faceted bev +37/-46° [334x109mm]), `pistol_grip_trigger` (flat_planar bev +23/-29° [284x254mm]), `magazine_magwell` (flat_planar bev +26/-29° [300x266mm]), `handguard_forend` (beveled_faceted bev +37/-46° [318x203mm]), `foregrip_underbarrel` (flat_planar bev +30/-30° [232x228mm]), `muzzle_barrel` (beveled_faceted bev +38/-47° [216x228mm])
  - **Calibrated Profile Scan (835.0 x 421.0 mm (1.15 px/mm)):** x=21mm:z=[10..56]mm, x=188mm:z=[24..237]mm, x=355mm:z=[0..292]mm, x=522mm:z=[4..325]mm, x=689mm:z=[21..360]mm
- `02_hero_left_suppressed_sand.jpg` (`mode=nanobanana_normal_mask`, role=`alternate_variant`, `bbox=[38, 108, 994, 471]`, `aspect=2.634`, `palette={'mean': '#443E3C', 'p25': '#161616', 'p75': '#58585B', 'dominant': ['#AB8771', '#D0A78B', '#0E0C0C', '#2E2624', '#3D4045']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_02_hero_left_suppressed_sand.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\02_hero_left_suppressed_sand_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (beveled_faceted bev +28/-41° [316x190mm]), `rear_receiver_controls` (beveled_faceted bev +28/-40° [259x159mm]), `upper_receiver_ejection` (beveled_faceted bev +33/-41° [301x152mm]), `optic_top_rail` (beveled_faceted bev +35/-40° [451x131mm]), `pistol_grip_trigger` (beveled_faceted bev +18/-39° [284x190mm]), `magazine_magwell` (beveled_faceted bev +18/-42° [300x200mm]), `handguard_forend` (beveled_faceted bev +34/-42° [318x127mm]), `foregrip_underbarrel` (slotted_recessed_complex bev +22/-44° [284x123mm]), `muzzle_barrel` (horizontal_cylinder bev +35/-41° [216x60mm])
  - **Calibrated Profile Scan (835.0 x 317.1 mm (1.14 px/mm)):** x=21mm:z=[93..220]mm, x=188mm:z=[56..218]mm, x=355mm:z=[111..317]mm, x=522mm:z=[162..234]mm, x=689mm:z=[173..218]mm
- `03_ortho_side_right_cmp9k.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[146, 56, 873, 522]`, `aspect=1.56`, `palette={'mean': '#6B6A6A', 'p25': '#4A4949', 'p75': '#888787', 'dominant': ['#767576', '#8D8B8C', '#696969', '#989698', '#353535']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_03_ortho_side_right_cmp9k.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\03_ortho_side_right_cmp9k_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +24/-37° [318x373mm]), `rear_receiver_controls` (flat_planar bev +36/-37° [260x268mm]), `upper_receiver_ejection` (flat_planar bev +35/-42° [301x257mm]), `optic_top_rail` (beveled_faceted bev +41/-42° [451x218mm]), `pistol_grip_trigger` (flat_planar bev +37/-31° [285x320mm]), `magazine_magwell` (flat_planar bev +37/-23° [208x338mm]), `handguard_forend` (beveled_faceted bev +27/-42° [317x256mm]), `foregrip_underbarrel` (beveled_faceted bev +18/-21° [75x146mm]), `muzzle_barrel` (beveled_faceted bev +35/-43° [218x90mm])
  - **Calibrated Profile Scan (835.0 x 535.2 mm (0.87 px/mm)):** x=21mm:z=[113..535]mm, x=188mm:z=[246..535]mm, x=355mm:z=[253..534]mm, x=522mm:z=[13..534]mm, x=689mm:z=[396..534]mm
- `04_ortho_side_left_m4_stock_reddot.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[12, 6, 740, 405]`, `aspect=1.825`, `palette={'mean': '#57565B', 'p25': '#343438', 'p75': '#747379', 'dominant': ['#09090D', '#3F3E43', '#26252A', '#616065', '#4F4E53']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_04_ortho_side_left_m4_stock_reddot.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\04_ortho_side_left_m4_stock_reddot_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (beveled_faceted bev +24/-52° [316x270mm]), `rear_receiver_controls` (beveled_faceted bev +30/-31° [259x228mm]), `upper_receiver_ejection` (beveled_faceted bev +35/-36° [300x219mm]), `optic_top_rail` (beveled_faceted bev +35/-32° [452x186mm]), `pistol_grip_trigger` (slotted_recessed_complex bev +23/-32° [284x235mm]), `magazine_magwell` (beveled_faceted bev +28/-44° [302x288mm]), `handguard_forend` (beveled_faceted bev +40/-47° [318x188mm]), `foregrip_underbarrel` (beveled_faceted bev +31/-47° [284x247mm]), `muzzle_barrel` (beveled_faceted bev +40/-47° [218x126mm])
  - **Calibrated Profile Scan (835.0 x 457.6 mm (0.87 px/mm)):** x=21mm:z=[147..312]mm, x=188mm:z=[222..311]mm, x=355mm:z=[142..424]mm, x=522mm:z=[0..341]mm, x=689mm:z=[250..358]mm
- `05_ortho_side_right_brace_buis.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[10, 2, 844, 355]`, `aspect=2.363`, `palette={'mean': '#474F57', 'p25': '#222D38', 'p75': '#646C71', 'dominant': ['#02050F', '#131D2A', '#25313D', '#515B62', '#5F686D']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_05_ortho_side_right_brace_buis.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\05_ortho_side_right_brace_buis_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (beveled_faceted bev +19/-23° [317x248mm]), `rear_receiver_controls` (flat_planar bev +21/-23° [259x178mm]), `upper_receiver_ejection` (flat_planar bev +22/-21° [300x171mm]), `optic_top_rail` (beveled_faceted bev +21/-22° [451x140mm]), `pistol_grip_trigger` (flat_planar bev +19/-20° [210x156mm]), `magazine_magwell` (flat_planar bev +20/-19° [246x223mm]), `handguard_forend` (flat_planar bev +20/-21° [317x171mm]), `foregrip_underbarrel` (flat_planar bev +18/-16° [112x192mm]), `muzzle_barrel` (beveled_faceted bev +19/-20° [211x98mm])
  - **Calibrated Profile Scan (835.0 x 353.4 mm (1.00 px/mm)):** x=21mm:z=[139..283]mm, x=188mm:z=[235..265]mm, x=355mm:z=[69..348]mm, x=522mm:z=[4..302]mm, x=689mm:z=[225..303]mm
- `06_photo_left_eotech_afg_pdw.jpg` (`mode=outdoor_perspective`, role=`hero_perspective`, `bbox=[92, 49, 829, 568]`, `aspect=None`, `palette={'mean': '#676A6B', 'p25': '#1E2023', 'p75': '#94A0A7', 'dominant': ['#8CA2AD', '#84959E', '#1A1B1E', '#1E2226', '#0F1011']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_06_photo_left_eotech_afg_pdw.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\06_photo_left_eotech_afg_pdw_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +17/-16°), `rear_receiver_controls` (flat_planar bev +16/-14°), `upper_receiver_ejection` (flat_planar bev +18/-18°), `optic_top_rail` (flat_planar bev +17/-19°), `pistol_grip_trigger` (flat_planar bev +17/-15°), `magazine_magwell` (flat_planar bev +19/-18°), `handguard_forend` (flat_planar bev +22/-21°), `foregrip_underbarrel` (flat_planar bev +21/-21°), `muzzle_barrel` (flat_planar bev +22/-22°)
- `07_quarter_left_high_no_mag.jpg` (`mode=studio_backdrop`, role=`oblique_detail`, `bbox=[0, 20, 640, 342]`, `aspect=1.988`, `palette={'mean': '#383839', 'p25': '#151516', 'p75': '#3F3F41', 'dominant': ['#030304', '#0B0C0D', '#2F3031', '#38393A', '#1A1A1B']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_07_quarter_left_high_no_mag.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\07_quarter_left_high_no_mag_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +18/-22° [309x295mm]), `rear_receiver_controls` (flat_planar bev +17/-19° [258x177mm]), `upper_receiver_ejection` (flat_planar bev +16/-17° [300x194mm]), `optic_top_rail` (flat_planar bev +16/-19° [451x129mm]), `pistol_grip_trigger` (flat_planar bev +18/-19° [284x248mm]), `magazine_magwell` (flat_planar bev +17/-19° [274x256mm]), `handguard_forend` (flat_planar bev +16/-20° [317x202mm]), `foregrip_underbarrel` (flat_planar bev +18/-20° [123x104mm]), `muzzle_barrel` (flat_planar bev +17/-25° [209x111mm])
  - **Calibrated Profile Scan (835.0 x 420.1 mm (0.77 px/mm)):** x=21mm:z=[17..414]mm, x=188mm:z=[147..294]mm, x=355mm:z=[24..303]mm, x=522mm:z=[170..339]mm, x=689mm:z=[290..411]mm
- `08_detail_field_strip_bcg.jpg` (`mode=outdoor_perspective`, role=`oblique_detail`, `bbox=[45, 44, 518, 501]`, `aspect=None`, `palette={'mean': '#615F5D', 'p25': '#292724', 'p75': '#9F9B98', 'dominant': ['#1F1C1A', '#302E2C', '#0A0909', '#565554', '#4C4A4A']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_08_detail_field_strip_bcg.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\08_detail_field_strip_bcg_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +18/-19°), `rear_receiver_controls` (flat_planar bev +19/-19°), `upper_receiver_ejection` (flat_planar bev +19/-18°), `optic_top_rail` (flat_planar bev +16/-18°), `pistol_grip_trigger` (flat_planar bev +19/-19°), `magazine_magwell` (flat_planar bev +18/-18°), `handguard_forend` (flat_planar bev +18/-16°), `foregrip_underbarrel` (flat_planar bev +17/-18°), `muzzle_barrel` (flat_planar bev +16/-16°)
- `09_closeup_lower_receiver_uae.jpg` (`mode=studio_backdrop`, role=`oblique_detail`, `bbox=[23, 259, 989, 903]`, `aspect=1.5`, `palette={'mean': '#595959', 'p25': '#434343', 'p75': '#717171', 'dominant': ['#6D6D6D', '#656565', '#121212', '#858585', '#565656']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_09_closeup_lower_receiver_uae.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\09_closeup_lower_receiver_uae_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +15/-14° [316x389mm]), `rear_receiver_controls` (flat_planar bev +16/-13° [259x232mm]), `upper_receiver_ejection` (flat_planar bev +15/-14° [301x262mm]), `optic_top_rail` (flat_planar bev +14/-14° [451x150mm]), `pistol_grip_trigger` (flat_planar bev +16/-13° [284x314mm]), `magazine_magwell` (flat_planar bev +15/-14° [301x227mm]), `handguard_forend` (flat_planar bev +14/-15° [317x267mm]), `foregrip_underbarrel` (flat_planar bev +15/-15° [284x217mm]), `muzzle_barrel` (flat_planar bev +13/-16° [216x300mm])
  - **Calibrated Profile Scan (835.0 x 556.7 mm (1.16 px/mm)):** x=21mm:z=[137..513]mm, x=188mm:z=[1..456]mm, x=355mm:z=[130..407]mm, x=522mm:z=[153..483]mm, x=689mm:z=[148..494]mm
- `10_quarter_left_front_handguard_mro.png` (`mode=outdoor_perspective`, role=`oblique_detail`, `bbox=[30, 16, 343, 183]`, `aspect=None`, `palette={'mean': '#393E3E', 'p25': '#10181C', 'p75': '#505452', 'dominant': ['#010407', '#081015', '#131D20', '#272E30', '#1F2324']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_10_quarter_left_front_handguard_mro.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\10_quarter_left_front_handguard_mro_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +21/-20°), `rear_receiver_controls` (flat_planar bev +22/-20°), `upper_receiver_ejection` (beveled_faceted bev +22/-22°), `optic_top_rail` (beveled_faceted bev +24/-22°), `pistol_grip_trigger` (flat_planar bev +20/-21°), `magazine_magwell` (slotted_recessed_complex bev +21/-24°), `handguard_forend` (beveled_faceted bev +22/-26°), `foregrip_underbarrel` (beveled_faceted bev +20/-31°), `muzzle_barrel` (beveled_faceted bev +22/-26°)
- `11_closeup_right_controls_grip.jpg` (`mode=outdoor_perspective`, role=`oblique_detail`, `bbox=[48, 48, 552, 552]`, `aspect=None`, `palette={'mean': '#7B7B7B', 'p25': '#3E3E3E', 'p75': '#8D8D8D', 'dominant': ['#FFFFFF', '#141414', '#888888', '#4D4D4D', '#363636']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_11_closeup_right_controls_grip.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\depth_normal\11_closeup_right_controls_grip_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (9):** `stock_rear` (flat_planar bev +15/-16°), `rear_receiver_controls` (flat_planar bev +15/-17°), `upper_receiver_ejection` (flat_planar bev +16/-18°), `optic_top_rail` (flat_planar bev +16/-19°), `pistol_grip_trigger` (flat_planar bev +15/-16°), `magazine_magwell` (flat_planar bev +15/-17°), `handguard_forend` (flat_planar bev +17/-21°), `foregrip_underbarrel` (flat_planar bev +15/-18°), `muzzle_barrel` (flat_planar bev +19/-21°)

### Cross-Reference Variant & Offset Reconciliation
- Stock variant mismatch: rear stock detected in ['02_hero_left_suppressed_sand.jpg', '04_ortho_side_left_m4_stock_reddot.jpg', '05_ortho_side_right_brace_buis.jpg'] vs compact/stockless rear in ['01_hero_left_folding_stock.jpg', '03_ortho_side_right_cmp9k.jpg'] — assign per-reference `loadout_parts` in `asset_spec.json`!
- Underbarrel foregrip present in ['01_hero_left_folding_stock.jpg'] vs bare handguard in ['02_hero_left_suppressed_sand.jpg', '03_ortho_side_right_cmp9k.jpg', '04_ortho_side_left_m4_stock_reddot.jpg', '05_ortho_side_right_brace_buis.jpg'] — toggle foregrip via per-reference `loadout_parts`!
- Overall silhouette aspect varies significantly across studio refs (1.56 to 2.63) — indicates different stock/muzzle/suppressor attachments or oblique camera foreshortening.
- Slot `stock_rear` shows distinct variant geometry across references (proportion spread 34% across refs (0.54..0.73); distinct 3D forms ['beveled_faceted', 'flat_planar']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `rear_receiver_controls` shows distinct variant geometry across references (distinct 3D forms ['beveled_faceted', 'flat_planar']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `upper_receiver_ejection` shows distinct variant geometry across references (distinct 3D forms ['beveled_faceted', 'flat_planar']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `pistol_grip_trigger` shows distinct variant geometry across references (distinct 3D forms ['beveled_faceted', 'flat_planar', 'slotted_recessed_complex']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `magazine_magwell` shows distinct variant geometry across references (proportion spread 46% across refs (0.38..0.56); distinct 3D forms ['beveled_faceted', 'flat_planar']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `handguard_forend` shows distinct variant geometry across references (distinct 3D forms ['beveled_faceted', 'flat_planar']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `foregrip_underbarrel` shows distinct variant geometry across references (proportion spread 254% across refs (0.25..0.88); distinct 3D forms ['beveled_faceted', 'flat_planar', 'slotted_recessed_complex']) — keep separate selectable modular options and map per-reference `loadout_parts`!
- Slot `muzzle_barrel` shows distinct variant geometry across references (proportion spread 227% across refs (0.48..1.56); distinct 3D forms ['beveled_faceted', 'horizontal_cylinder']) — keep separate selectable modular options and map per-reference `loadout_parts`!

### Cross-Reference Variant Option Matrix (NEVER Squish — Keep Distinct Options)
- **Invariant Core Zones:** `optic_top_rail`
- **`stock_rear`** (`variant_option`): Create distinct selectable modular option(s) for `stock_rear` (proportion spread 34% across refs (0.54..0.73); distinct 3D forms ['beveled_faceted', 'flat_planar']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`rear_receiver_controls`** (`variant_option`): Create distinct selectable modular option(s) for `rear_receiver_controls` (distinct 3D forms ['beveled_faceted', 'flat_planar']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`upper_receiver_ejection`** (`variant_option`): Create distinct selectable modular option(s) for `upper_receiver_ejection` (distinct 3D forms ['beveled_faceted', 'flat_planar']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`pistol_grip_trigger`** (`variant_option`): Create distinct selectable modular option(s) for `pistol_grip_trigger` (distinct 3D forms ['beveled_faceted', 'flat_planar', 'slotted_recessed_complex']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`magazine_magwell`** (`variant_option`): Create distinct selectable modular option(s) for `magazine_magwell` (proportion spread 46% across refs (0.38..0.56); distinct 3D forms ['beveled_faceted', 'flat_planar']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`handguard_forend`** (`variant_option`): Create distinct selectable modular option(s) for `handguard_forend` (distinct 3D forms ['beveled_faceted', 'flat_planar']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`foregrip_underbarrel`** (`variant_option`): Create distinct selectable modular option(s) for `foregrip_underbarrel` (proportion spread 254% across refs (0.25..0.88); distinct 3D forms ['beveled_faceted', 'flat_planar', 'slotted_recessed_complex']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!
- **`muzzle_barrel`** (`variant_option`): Create distinct selectable modular option(s) for `muzzle_barrel` (proportion spread 227% across refs (0.48..1.56); distinct 3D forms ['beveled_faceted', 'horizontal_cylinder']) and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER average or squish one geometry to fit mismatched variants!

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
- Stage 0 Mandatory Per-Part Forensics & Quantitative Coordinate Scan: Run `vforge analyze-ref <dir> --kind weapon` to generate Normal-First maps (`references/depth_normal/`), calibrated millimeter silhouette stations (`extract_calibrated_profile_table`), quantitative 3D bevel slope degrees (`upper_bevel_deg`/`lower_bevel_deg`), individual RGB|Normal feature cards (`references/parts/`), and the Cross-Reference Variant Option Matrix BEFORE writing line 1 of geometry.
- Reconcile cross-reference differences explicitly in `asset_spec.json` (`role`, `loadout_parts`, `part_offsets`): create distinct selectable modular options when references depict different optics, handguards, uppers, magazines, or stocks — NEVER average two variants or horizontally squish geometry to fit a different variant photo!
- Author sculpted chamfered chassis/receivers as ONE monolithic continuous shared-vertex shell (`add_quad_sculpted_milled_shell_y` combining double-chamfer crowns/skirts WITH real recessed CNC pockets/chevrons/cutouts) and build curved/perforated components strictly via structured pure-quad flow (`vflib.weapons`) — ZERO stacked disconnected roof/wall/skirt slabs, ZERO Booleans, ZERO Delaunay Steiner poles (`valence >= 9`), ZERO needle slivers.
- Phase-lock continuous split linear features (e.g. Upper Receiver -> Handguard top MIL-STD-1913 rails) using ONE global `phase_origin_y` (`compute_split_rail_phase_origin`) with exact flush outer cross-sections (`<= 0.6 mm` step) and a crisp `0.6 mm` machined parting chamfer (`compute_flush_split_seam_bounds`) + recessed internal mating spigot — verified by `mating-profile-continuity` and assembled Light-Gray Clay junction macros!
- Keep EVERY modular attachment (barrel, suppressor, muzzle brake, handguard, optic, flip-up sights, stock, pistol grip, foregrip, magazine, charging handle) as its own separate watertight Mesh object (`<= 20,000` tris/MeshPart) mounted on canonical `SOCKET_*` anchors with mid-lug Picatinny slot phase alignment (`compute_midlug_y`) and `0.000 mm` air gaps.
- Keep optical scope/red-dot lenses as separate `*_Glass` meshes (`sc_role='glass'`) — NEVER merge glass lenses with opaque aluminum or polymer housings.
- Author & save at strict `1:1 m` real-world scale (`blend_scale_factor = 1.0`, NEVER `ARCH_SCALE 4.0x`), verify against real photos strictly in perspective (`vforge qa` + `contact_sheet_topology.png` assembled clay seam macros + `qa_contact_normal_audit.png`), export archival CAD `.step`/`.stl` when requested, and generate a matched Roblox Studio perspective verification rig via `velum_forge.roblox_verify`.
- Lock invariant core receiver dimensions first before attaching interchangeable stocks, handguard lengths (Standard vs K), optics, foregrips, and muzzle devices.
- Verify exact 45-degree lower front handguard chin cutbacks, scalloped ejection port pockets, ambidextrous paddle/button controls, and hollow flash-hider/suppressor baffles against per-part Depth/Normal cards.

## 6. Anti-Pattern Banlist
- NEVER model grips, stocks, shrouds, or optics by stacking raw un-beveled primitive boxes, disconnected roof/wall/skirt slabs, or triangulated Boolean soups.
- NEVER introduce an outer width/height step (`> 0.6 mm`) or broken rail spine notch (`> 1.5 mm`) across a continuous split assembly seam (Upper->Handguard).
- NEVER trade crisp mechanical micro-detail (milled pockets, bolt catch, trigger guard, rollmarks) for macro roundness, or vice versa — build BOTH simultaneously and guard against regression via `compute_iteration_part_diff`.
- NEVER leave Delaunay Steiner starburst poles (`valence >= 9`), needle slivers (`< 4.5 deg`), or smooth-shading diagonal kinks (`> 38 deg`) — inspect `contact_sheet_topology.png` (isolated + assembled seam Light-Gray Clay & Wireframe) before baking.
- NEVER treat real firearm photos as orthographic blueprints — real objects photographed by cameras are ALWAYS perspective.
- NEVER mix glass scope lenses with opaque receiver/optic materials on the same mesh, and NEVER leave rail-end Z-fighting or floating attachment gaps.

## 7. Mandatory Audits & Post-Export Verifiers
- **Enabled Audits:** `topology-hygiene-audit`, `mating-profile-continuity`, `seam-gap-audit`, `detail-consistency`, `glass-separation-audit`, `cad-sharp-creases`, `island-normal-uv-audit`, `uv-budget-audit`, `z-fighting`, `ref-audit`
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
  - Author the entire sculpted upper billet hull as ONE continuous shared-vertex shell via `add_quad_sculpted_milled_shell_y` (integrating double-chamfer upper crown, recessed CNC grooves/chevrons, stepped-bezel through-wall ejection port, and lower waist bevel skirt in ONE watertight manifold — NEVER stack disconnected roof + wall + skirt slabs!).
  - Phase-lock the top MIL-STD-1913 Picatinny rail across the Upper->Handguard split seam using `compute_split_rail_phase_origin(split_y)` + `add_quad_picatinny_rail_y(..., phase_origin_y=..., end_parting_chamfer=...)` with flush `0.6 mm` CNC parting clearance and a recessed internal trunnion spigot.
  - Tag Upper and mating Handguard with a shared `vf_continuous_seam_group` (`vf_monolithic_shell=True` on sculpted upper) so `audit_mating_profile_continuity` enforces `<= 0.6 mm` outer step and `<= 1.5 mm` continuous spine continuity!
- **Recommended `vflib.weapons` Primitives:** `vflib.weapons.add_quad_sculpted_milled_shell_y`, `vflib.weapons.compute_split_rail_phase_origin`, `vflib.weapons.add_quad_picatinny_rail_y`, `vflib.weapons.add_quad_rear_1913_rail_z`, `vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')`
- **Clearance Rules:**
  - Match outer cross-section half-width and top rail base height flush (`<= 0.6 mm` step) with ALL mating Handguard options at the split plane, using a `0.6 mm` machined parting chamfer (`compute_flush_split_seam_bounds`) + recessed internal spigot (`>= 2.0 mm` inward of outer walls).
  - Maintain `>= 1.2 mm` internal receiver cavity clearance around the Bolt Carrier Group (BCG) across the entire ejection-port stroke.
  - Keep `>= 0.7 mm` (`anti_parallel_min_mm`) clearance on internal non-shared seams so zero B2B warnings occur.
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER stack separate disconnected roof, side wall, and lower skirt prisms on top of each other (creates harsh specular seams and boxy shading — always weld into ONE continuous shared-vertex shell!).
  - NEVER offset Handguard wider than Upper or gap the top Picatinny rail spine by `> 1.5 mm` at the split seam to dodge Z-fighting.
  - NEVER glue raised vertical bars onto a flat wall instead of cutting true recessed `chevron_band` / slide serrations, and NEVER close the ejection port with a fake black sticker.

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
  - Flush-mate rear handguard cross-section & top rail spine cleanly to Upper Receiver (`<= 0.6 mm` outer step, `0.6 mm` chamfered parting seam, global `phase_origin_y` lug pitch continuity) with a recessed internal trunnion/barrel-nut collar — ZERO `1–2 mm` outer overhang steps or `5 mm` rail notches!
- **Anti-Pitfalls (NEVER Repeat):**
  - NEVER boolean-cut M-LOK or cooling slots out of a cylinder/box (creates Steiner starburst poles and shredded sliver fans).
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
  - NEVER horizontally squish an M4/carbine stock (e.g. `0.80x`) or bolt an oversized rectangular clamp brick onto the rear receiver — build a sleek tapered billet adapter + hex bolts + true-proportion cylindrical buffer tube + full-proportion buttstock!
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
