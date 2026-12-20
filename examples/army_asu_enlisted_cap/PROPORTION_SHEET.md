# Stage 0 Proportion Sheet & Engineering Brief — U.S. Army ASU Enlisted Service Cap

- **Category / Subcategory:** `ugc` / `hat` (UGC Hat / Cap / Helmet)
- **QA Profile:** `roblox-ugc` | **Default Max Tris:** `4,000` | **Bake Res:** `1024x1024`
- **Prompt:** U.S. Army Dress Blue (ASU) Male Enlisted Service Cap Roblox UGC Hat (<=4,000 tris, 1 unified watertight Handle + HatAttachment, 1024x1024 PBR): midnight-navy wool/serge saucer crown with smooth horizontal rear shelf and subtle stitched piping, rimless 38.1mm 22k gold Enlisted Coat of Arms disk (texture-only die-struck relief at 9-10 px/mm) and 11.8mm elevated side buttons, 1/2-inch matte-satin two-vellum gold lace braid with sawtooth lower seam over dark espresso-charcoal coarse mohair band, 1/2-inch glossy black patent chin strap angling down through twin keepers with pointed overlap tabs, compact glossy black patent visor with bound edge welt and dotted perimeter stitching, and hollow wearable Rthro/R15 interior with stitched leatherette sweatband and diamond-quilted midnight-navy satin U.S. Army crest liner.

## 1. Anchor Datum & Scale Contract
```json
{
  "anchor_datum": {
    "authoring_scale": "1:1 m (NEVER ARCH_SCALE 4.0x)",
    "export_scale_studs_per_m": 3.5714,
    "r15_head_studs": [
      1.2,
      1.2,
      1.2
    ],
    "r15_upper_torso_studs": [
      2.0,
      2.0,
      1.0
    ],
    "ugc_type": "hat"
  },
  "scale_export_contract": {
    "authoring_unit": "1:1 m (+Y forward, +Z up, NO ARCH_SCALE)",
    "blend_scale_factor": 1.0,
    "roblox_studs_per_meter": 3.571428571428571,
    "export_formats": [
      "blend",
      "fbx",
      "glb",
      "ugc_manifest.json",
      "studio_setup.luau"
    ],
    "attachment_names": "HatAttachment",
    "bounds_studs": "Classic 3x3x3 | Normal 3.5x3.5x3.5 | Slender 3.5x3.5x3.5 studs"
  }
}
```

## 2. Proportion Grammar & Measured Proportions
- **`crown_width_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Left-to-right crown width (1:1 m)*
- **`total_length_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Front-to-back span including visor/brim*
- **`crown_height_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Sweatband-to-apex height & side slope angle deg*
- **`brim_projection_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Visor/brim forward projection & downward droop deg*
- **`head_cavity_diameter_m`**: `<MEASURE FROM REF / WEB SPEC BEFORE MODELING>` — *Inner sweatband opening matching 1.20-stud (0.336 m) R15 head*
- **`reference_subject_aspect_w_over_h`**: `1.388`

## 3. Reference Measurement Grids, Depth/Normal Maps & Per-Part Feature Cards
- `ref_hero_3q.jpg` (`mode=studio_backdrop`, role=`canonical_studio`, `bbox=[38, 125, 671, 581]`, `aspect=1.388`, `palette={'mean': '#524D46', 'p25': '#2F2B29', 'p75': '#6E6D52', 'dominant': ['#2D2825', '#BDA579', '#201F1A', '#44403B', '#D3C6B1']}`) -> Grid: `D:\Blender\Projects\velum-forge-main\examples\army_asu_enlisted_cap\references\grid_ref_hero_3q.png` | Relief: `D:\Blender\Projects\velum-forge-main\examples\army_asu_enlisted_cap\references\depth_normal\ref_hero_3q_relief_sheet.png`
  - **Individual Feature Cards & 3D Forms (4):** `crown_top_silhouette` (vertical_curved_ergonomic bev +37/-38° [315x153mm]), `front_emblem_visor` (vertical_curved_ergonomic bev +25/-35° [272x184mm]), `strap_buckle_hardware` (vertical_curved_ergonomic bev +25/-25° [291x127mm]), `lower_rim_cavity` (vertical_curved_ergonomic bev +25/-20° [279x98mm])
  - **Calibrated Profile Scan (350.0 x 252.1 mm (1.81 px/mm)):** x=9mm:z=[143..184]mm, x=79mm:z=[87..202]mm, x=149mm:z=[28..220]mm, x=219mm:z=[1..237]mm, x=289mm:z=[6..249]mm
  - **Section 3B — Depth+Normal 3D Geometry Guide (`depth=integrated_from_nanobanana_normal`, `curved=61%`, `relief_span=73.0mm`):**
    - *Horizontal 3D Structural Seams / Shelves:* v=0.932 (235mm, +34°->+18°), v=0.883 (223mm, +4°->-3°), v=0.593 (150mm, -53°->-26°), v=0.483 (122mm, -10°->-11°), v=0.354 (89mm, -2°->-1°), v=0.259 (65mm, +7°->+24°)
    - *Vertical 3D Splits / Steps:* u=0.155 (54mm, yaw -32°->-50°), u=0.226 (79mm, yaw -36°->-36°), u=0.903 (316mm, yaw +50°->+50°), u=0.933 (327mm, yaw +51°->+50°)
    - *Protrusions & Recesses (`>= 2mm` 3D features):* recess@(92,132)mm [171x45mm, step=-9.5mm], recess@(158,207)mm [310x84mm, step=-10.3mm], recess@(322,179)mm [51x113mm, step=-10.9mm], protrusion@(65,176)mm [113x44mm, step=+5.4mm], recess@(320,90)mm [20x82mm, step=-10.5mm], protrusion@(320,233)mm [38x22mm, step=+4.8mm]
    - *Centerline Vertical Slope & Relief (`u=0.50`):* z=19mm:h=-0.8mm/pitch=-9°, z=69mm:h=-10.1mm/pitch=-6°, z=120mm:h=-2.2mm/pitch=-13°, z=170mm:h=+25.6mm/pitch=-46°, z=221mm:h=+30.7mm/pitch=+55°

## 4. Feature Inventory & Detail Strategy
- [ ] Lock `crown_width_m` (Left-to-right crown width (1:1 m))
- [ ] Lock `total_length_m` (Front-to-back span including visor/brim)
- [ ] Lock `crown_height_m` (Sweatband-to-apex height & side slope angle deg)
- [ ] Lock `brim_projection_m` (Visor/brim forward projection & downward droop deg)
- [ ] Lock `head_cavity_diameter_m` (Inner sweatband opening matching 1.20-stud (0.336 m) R15 head)

```json
{
  "detail_tier": "high",
  "geometry_threshold_mm": 2.0,
  "texture_only_below_mm": 2.0,
  "default_max_tris": 4000,
  "default_bake_res": 1024
}
```

## 5. Subcategory Construction Rules
- Author & QA strictly in 1:1 m real physical meters (NEVER apply ARCH_SCALE = 4.0x); export_roblox_ugc converts to 3.5714 studs/m (1 stud = 0.28 m).
- Allocate triangles within 1,200-3,800 tris (hard cap <= 4,000 tris) to smooth primary silhouette curves and bevels.
- Enforce single watertight exported mesh (1 Handle mesh, 0 boundary/non-manifold edges, 0 ngons), 1 material slot, and 1 UVMap in [0, 1].
- Model real physical wall thickness (>= 2.5 mm) and hollow avatar fit cavity via vflib.ugc primitives (zero single-sided paper planes).
- Keep < 2 mm relief details (embroidery, crests, stitching, rivets) strictly texture-only on a hero-weighted 1024x1024 SurfaceAppearance atlas (8-10 px/mm) instead of 3D Z-fighting decals.
- Use planar (X, Y) UVs on flat horizontal caps (zero polar-fan starbursts) and isotropic cylindrical strip UVs on bands/piping, keeping visible UV coverage >= 45%.
- Mount canonical case-sensitive Attachment empty via vflib.ugc.add_ugc_attachment and verify zero R15/Rthro avatar head/torso clipping and legal bounding-box cage compliance.
- Check crown-to-visor plumb line and 10-slice silhouette profile against reference photo at blockout via vforge verify-ref before detailing.
- Keep embroidered crests, rank insignia, hatband cords, and button hardware texture-only (< 2 mm relief) on the 1024x1024 UV atlas or cleanly beveled low-tri collars.

## 6. Anti-Pattern Banlist
- NEVER exceed 4,000 triangles or split into multiple Handle MeshParts.
- NEVER apply ARCH_SCALE = 4.0x to UGC assets.
- NEVER model 3D embossed badges/emblems < 2 mm proud over curved crowns (causes Z-fighting & tri bloat).
- NEVER use polar-fan UVs on flat circular caps or uv.pack_islands strip collapse (< 45% UV coverage).
- NEVER ship single-sided zero-thickness shells or clip through the R15 Classic / Rthro Normal avatar dummy.

## 7. Mandatory Audits & Post-Export Verifiers
- **Enabled Audits:** `intra-mesh-clipping-audit`, `elongated-face-audit`, `starburst-fan-audit`, `shell-rim-alignment-audit`, `roblox-ugc`, `ugc-bounds-cage`, `ugc-avatar-fit`, `uv-budget-audit`, `island-normal-uv-audit`, `z-fighting`, `ref-audit`
- **Macro View:** contact_sheet_ugc_audit.png: 6-view isolated + wireframe
- **Macro View:** R15 Classic dummy fit overlay (1.20x1.20x1.20 stud head / torso)
- **Macro View:** Rthro Normal dummy fit overlay + translucent legal bounds cage
- **Macro View:** Underside / inner cavity close-up + 15 cm crown/trim/emblem macro
- **Macro View:** 4-Panel Quantitative Ref Diff (ref_comparison.png) + paired crop_audit.png
- **Post-Export:** audit_ugc_compliance_and_fit (<=4000 tris, 1 watertight Handle, bounds cage, R15/Rthro fit)
- **Post-Export:** audit_post_export_roundtrip (ZERO_UV=0, NEG_VOL=0, 1 mat, 1 UV, 3.5714 studs/m Accessory Luau)
