# Stage 0 Proportion Sheet & Engineering Brief — Caracal CMP 9 Modular 9mm Submachine Gun

- **Category / Subcategory:** `cad` / `mechanical_hardware` (CAD — Mechanical Hardware & Brackets)
- **QA Profile:** `game` | **Default Max Tris:** `20,000` | **Bake Res:** `2048x2048`
- **Prompt:** Production-grade modular Caracal CMP 9 9x19mm submachine gun built with build123d OpenCascade B-Rep CAD. Hero default loadout: Standard 9-inch barrel + octagonal M-LOK handguard, 5-ring ribbed tactical 9mm suppressor, Micro Red Dot optic on high riser with flipped-up front lens cap (separate glass lenses), folded front & rear BUIS, Caracal vertical foregrip on bottom Picatinny rail, telescoping twin-rail PDW stock on rear 1913 rail, 30-rd curved 9mm magazine, detachable ergonomic stippled Caracal pistol grip, ambidextrous T-charging handle, and field-strip internal blowback BCG + hammer. Full modular detachable kit stowed in organized sub-collections & individual GLB/STEP files: CMP 9K 6-inch barrel + K M-LOK handguard, birdcage flash hider, EOTech EXPS holographic sight, deployed front/rear BUIS, AFG-2 angled foregrip, side-folding skeleton truss stock, M4 collapsible carbine stock w/ 1913 buffer adapter, minimalist folding single-strut brace, and 20-rd compact magazine.

## 1. Anchor Datum & Scale Contract
```json
{
  "anchor_datum": {
    "ground_z_m": 0.0,
    "authoring_unit": "1:1 m"
  },
  "scale_export_contract": {
    "authoring_unit": "1:1 m (STEP + GLB)",
    "blend_scale_factor": 1.0,
    "roblox_studs_per_meter": 3.0
  }
}
```

## 2. Proportion Grammar & Measured Proportions
- **`overall_length_m`**: `0.865 m (hero suppressed w/ extended PDW stock) | 0.652 m (unsuppressed standard w/ PDW) | 0.436 m (standard no stock) | 0.358 m (CMP9K bare)` — *Primary bounding span*
- **`plate_thickness_m`**: `0.0035 m receiver wall / 0.0028 m octagonal M-LOK handguard wall` — *Structural wall/flange thickness (>= 0.002 m)*
- **`bore_diameters_m`**: `0.0090 m 9x19mm bore, 0.0160 m barrel OD, 0.0380 m suppressor OD, 0.010008 m MIL-STD-1913 pitch, 0.032x0.007 m M-LOK slot` — *Hole/shaft inner diameters & bolt circle pitch*
- **`fillet_radius_m`**: `0.0012-0.0035 m CNC receiver bevels & ergonomic grip radii` — *Edge fillet/chamfer radius*
- **`reference_subject_aspect_w_over_h`**: `1.984`
- **`upper_receiver_length_m`**: `0.212 m (Y=0.000..0.212 m)`
- **`rail_top_above_bore_m`**: `0.0430 m`
- **`handguard_std_length_m`**: `0.230 m (9in barrel 0.2286 m) | handguard_k_length_m: 0.135 m (6in barrel 0.1524 m)`
- **`suppressor_length_m`**: `0.215 m x 0.038 m OD (5 cooling/baffle rings)`
- **`pdw_stock_extension_m`**: `0.215 m rearward from rear 1913 rail (Y=0.000..-0.215 m)`

## 3. Reference Measurement Grids & Foreground-Only Palettes
- `01_hero_left_folding_stock.jpg` (`mode=studio_backdrop`, `bbox=[60, 44, 1024, 530]`, `aspect=1.984`, `palette={'mean': '#35363A', 'p25': '#0D0F12', 'p75': '#46494E', 'dominant': ['#010203', '#0A0C0E', '#212226', '#0E1013', '#18191C']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_01_hero_left_folding_stock.png`
- `02_hero_left_suppressed_sand.jpg` (`mode=outdoor_perspective`, `bbox=[82, 44, 942, 510]`, `aspect=None`, `palette={'mean': '#6C5547', 'p25': '#29211D', 'p75': '#AB7A69', 'dominant': ['#A77455', '#DEAE8A', '#9A684B', '#251A16', '#4E3427']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_02_hero_left_suppressed_sand.png`
- `03_ortho_side_right_cmp9k.jpg` (`mode=studio_backdrop`, `bbox=[146, 56, 873, 522]`, `aspect=1.56`, `palette={'mean': '#6B6A6A', 'p25': '#4A4949', 'p75': '#888787', 'dominant': ['#767576', '#8D8B8C', '#696969', '#989698', '#353535']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_03_ortho_side_right_cmp9k.png`
- `04_ortho_side_left_m4_stock_reddot.jpg` (`mode=studio_backdrop`, `bbox=[12, 6, 740, 405]`, `aspect=1.825`, `palette={'mean': '#57565B', 'p25': '#343438', 'p75': '#747379', 'dominant': ['#09090D', '#3F3E43', '#26252A', '#616065', '#4F4E53']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_04_ortho_side_left_m4_stock_reddot.png`
- `05_ortho_side_right_brace_buis.jpg` (`mode=studio_backdrop`, `bbox=[10, 2, 844, 355]`, `aspect=2.363`, `palette={'mean': '#474F57', 'p25': '#222D38', 'p75': '#646C71', 'dominant': ['#02050F', '#131D2A', '#25313D', '#515B62', '#5F686D']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_05_ortho_side_right_brace_buis.png`
- `06_photo_left_eotech_afg_pdw.jpg` (`mode=outdoor_perspective`, `bbox=[92, 49, 829, 568]`, `aspect=None`, `palette={'mean': '#676A6B', 'p25': '#1E2023', 'p75': '#94A0A7', 'dominant': ['#8CA2AD', '#84959E', '#1A1B1E', '#1E2226', '#0F1011']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_06_photo_left_eotech_afg_pdw.png`
- `07_quarter_left_high_no_mag.jpg` (`mode=studio_backdrop`, `bbox=[0, 20, 640, 342]`, `aspect=1.988`, `palette={'mean': '#383839', 'p25': '#151516', 'p75': '#3F3F41', 'dominant': ['#030304', '#0B0C0D', '#2F3031', '#38393A', '#1A1A1B']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_07_quarter_left_high_no_mag.png`
- `08_detail_field_strip_bcg.jpg` (`mode=outdoor_perspective`, `bbox=[45, 44, 518, 501]`, `aspect=None`, `palette={'mean': '#615F5D', 'p25': '#292724', 'p75': '#9F9B98', 'dominant': ['#1F1C1A', '#302E2C', '#0A0909', '#565554', '#4C4A4A']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_08_detail_field_strip_bcg.png`
- `09_closeup_lower_receiver_uae.jpg` (`mode=studio_backdrop`, `bbox=[23, 259, 989, 903]`, `aspect=1.5`, `palette={'mean': '#595959', 'p25': '#434343', 'p75': '#717171', 'dominant': ['#6D6D6D', '#656565', '#121212', '#858585', '#565656']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_09_closeup_lower_receiver_uae.png`
- `10_quarter_left_front_handguard_mro.png` (`mode=outdoor_perspective`, `bbox=[30, 16, 343, 183]`, `aspect=None`, `palette={'mean': '#393E3E', 'p25': '#10181C', 'p75': '#505452', 'dominant': ['#010407', '#081015', '#131D20', '#272E30', '#1F2324']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_10_quarter_left_front_handguard_mro.png`
- `11_closeup_right_controls_grip.jpg` (`mode=outdoor_perspective`, `bbox=[48, 48, 552, 552]`, `aspect=None`, `palette={'mean': '#7B7B7B', 'p25': '#3E3E3E', 'p75': '#8D8D8D', 'dominant': ['#FFFFFF', '#141414', '#888888', '#4D4D4D', '#363636']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\cmp9_smg\references\grid_11_closeup_right_controls_grip.png`

## 4. Feature Inventory & Detail Strategy
- [ ] Lock `overall_length_m` (Primary bounding span)
- [ ] Lock `plate_thickness_m` (Structural wall/flange thickness (>= 0.002 m))
- [ ] Lock `bore_diameters_m` (Hole/shaft inner diameters & bolt circle pitch)
- [ ] Lock `fillet_radius_m` (Edge fillet/chamfer radius)

```json
{
  "detail_tier": "high",
  "geometry_threshold_mm": 2.0,
  "texture_only_below_mm": 2.0,
  "default_max_tris": 20000,
  "default_bake_res": 2048
}
```

## 5. Subcategory Construction Rules
- Build in build123d calibrated strictly to active DetailTier deflection (cad_linear_deflection, cad_angular_deflection, cad_max_tris_per_prop).
- Enforce >= 2.0 mm clearance (MIN_STACKED_PART_CLEARANCE_M) between stacked multi-material CAD parts via check_assembly_clearances.
- Import into Blender via core.import_glb_meters() / cad_bridge.import_cad_glb() and apply cad_bridge.apply_cad_shading_hygiene (30 deg sharp creases + curved-strip protection + WEIGHTED_NORMAL).

## 6. Anti-Pattern Banlist
- NEVER allow stacked CAD sub-parts closer than 2.0 mm (causes shadow acne/Z-fighting).
- NEVER flat-shade curved cylinder walls or leave star-shaped hub triangulation artifacts.

## 7. Mandatory Audits & Post-Export Verifiers
- **Enabled Audits:** `cad-sharp-creases`, `detail-consistency`, `island-normal-uv-audit`, `uv-budget-audit`, `z-fighting`, `ref-audit`
- **Macro View:** 6-view + Top/Bottom/Rear
- **Macro View:** 15 cm bore, chamfer & hub-shading close-ups
- **Macro View:** 4-Panel Ref Diff
- **Post-Export:** audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, 1:1 m GLB)
