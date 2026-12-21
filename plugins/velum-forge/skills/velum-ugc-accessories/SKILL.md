---
name: velum-ugc-accessories
description: Engineering methodology for Roblox Marketplace rigid UGC accessories (hat, hair, face, neck, shoulder, front, back, waist) using vflib.ugc, <=4,000-tri silhouette budgeting, <2 mm texture-only relief (8-10 px/mm), 1024x1024 non-uniform UV packing with planar caps, R15/Rthro avatar fit-cage verification, vforge verify-ref pixel matching, and export_roblox_ugc. Activate whenever building, auditing, or exporting a Roblox UGC accessory.
---

# Velum Forge — Roblox UGC Hats & Accessories Methodology (`vflib.ugc`)

Build compliant, upload-ready Roblox Marketplace **Rigid Accessories** on **Iteration 1–2** using reusable parametric primitives, R15/Rthro BVH fit-cage verification, and quantitative pixel overlay checks. Never use copy-paste hat/accessory templates.

---

## 1. Scale, Coordinate & Upload Contracts (ZERO Exceptions)

1. **Author in `1:1 m` Real Physical Meters (`+X` Right, `+Y` Forward, `+Z` Up):**
   - **NEVER** apply `ARCH_SCALE = 4.0x` to UGC accessories!
   - `vflib.ugc.UGC_STUDS_PER_METER = 1.0 / 0.28` (`3.5714285714285716` studs/m; `1 stud = 0.28 m`).
   - `vflib.export.export_roblox_ugc(...)` converts vertices and the canonical `Attachment` into exact Roblox studs on FBX export while keeping a clean `1:1 m` `.glb`.
2. **Hard Roblox Marketplace Validation Caps (`--profile roblox-ugc`):**
   - **Single Unified `Handle` Mesh:** `export_mesh_count == 1` (all bands, buckles, piping, hair tufts, and brim shells joined into one mesh). Exclude `VF_UGC_Dummy_ref` / `vf_no_export=True`.
   - **Triangle Budget:** Hard cap **`<= 4,000` triangles** (`UGC_MAX_TRIS`). Optimal target: **`1,200 – 3,800` tris**.
   - **Watertight & Clean Topology:** `0` boundary edges (`boundary_edges == 0`, zero single-sided paper planes), `0` non-manifold edges, `0` n-gons, `0` loose vertices, `0` degenerate faces, `0` negative signed-volume islands, applied scale `(1, 1, 1)`.
   - **Single Material & Single UV Map:** `material_slots == 1`, `uv_layers == 1`, `100%` of UVs strictly inside `[0.0, 1.0]` (`uv_oob_faces == 0`, `zero_uv_faces == 0`), total visible UV coverage `>= 45%`.
   - **Texture Resolution:** **`1024 x 1024`** default (`SurfaceAppearance`: `Color`, `Normal`, `Roughness`, `Metalness`); `2048 x 2048` hard ceiling.

---

## 2. All 8 Rigid Accessory Subcategories & Bounding Boxes (Studs)

All bounds are measured around the chosen canonical `Attachment` (`W_x x H_y x D_z` in Roblox studs):

| `ugc_type` | Roblox `AccessoryType` | Exact Case-Sensitive `Attachment` Name(s) | Classic Max (`X x Y x Z`) | Normal / Rthro Max (`X x Y x Z`) | Slender Max (`X x Y x Z`) | Asymmetric Offset Rules |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **`hat`** | `Hat` | `HatAttachment` | `3.0 x 4.0 x 3.0` | `1.87 x 2.50 x 1.87` | `1.78 x 2.50 x 1.78` | Centered on `HatAttachment` |
| **`hair`** | `Hair` | `HairAttachment` | `3.0 x 5.0 x 3.5`* | `1.87 x 3.12 x 2.18`* | `1.78 x 3.12 x 2.08`* | Classic: `+2.0/-3.0` Y, `+1.5/-2.0` Z; Normal: `+1.25/-1.875` Y, `+0.9375/-1.25` Z |
| **`face`** | `Face` | `FaceCenterAttachment`, `FaceFrontAttachment` *(Eyebrow/Lash: `1.5x0.5x0.5`)* | `3.0 x 2.0 x 2.0` | `1.87 x 1.25 x 1.25` | `1.78 x 1.25 x 1.18` | Centered on Face attachment |
| **`neck`** | `Neck` | `NeckAttachment` | `3.0 x 3.0 x 2.0` | `2.95 x 3.68 x 2.16` | `2.59 x 3.39 x 1.92` | Centered on `NeckAttachment` |
| **`shoulder`** | `Shoulder` | `LeftCollarAttachment`, `RightCollarAttachment`, `LeftShoulderAttachment`, `RightShoulderAttachment`, `NeckAttachment` | `3.0 x 3.0 x 3.0` *(Neck: `7.0x3.0x3.0`)* | `2.95 x 3.68 x 3.24` *(Shldr: `2.67x4.40x3.09`, Neck: `6.90x3.68x3.24`)* | `2.59 x 3.39 x 2.88` *(Shldr: `2.37x3.96x2.75`, Neck: `6.05x3.39x2.88`)* | Centered on chosen attachment |
| **`front`** | `Front` | `BodyFrontAttachment` | `3.0 x 3.0 x 3.0` | `2.95 x 3.68 x 3.24` | `2.59 x 3.39 x 2.88` | Centered on `BodyFrontAttachment` |
| **`back`** | `Back` | `BodyBackAttachment` | `10.0 x 7.0 x 4.5`* | `9.86 x 8.59 x 4.87`* | `8.64 x 7.91 x 4.32`* | Classic: `1.5` front / `3.0` behind; Normal: `1.623` front / `3.246` behind |
| **`waist`** | `Waist` | `WaistCenterAttachment`, `WaistFrontAttachment`, `WaistBackAttachment` | `4.0 x 3.5 x 7.0`* | `3.94 x 4.29 x 7.57`* | `3.76 x 3.29 x 6.73`* | Classic: `+1.5/-2.0` Y; Normal: `+1.842/-2.457` Y |

---

## 3. `< 4,000`-Tri Silhouette Budgeting & `< 2 mm` Texture-Only Relief Rule

### A. v2.7 Per-Component Water-Filling Density & Real-Life Hybrid Assembly (`82–95%` = `3,280–3,800` tris on Curved Hero UGC)
Spend polygons where the camera silhouette and small hero hardware bend, never on flat interior faces or sub-millimeter surface reliefs — and **NEVER leave `25–55%` of the `4,000`-tri budget unused while starving side buttons/keepers down to blocky 8-sided octagons or 1-quad bricks**:
- **Per-Component Water-Filling & Closed-Loop Solver (`vflib.detail` + `budget-density-audit`):** Declare `ComponentBudgetSpec` entries across universal `COMPONENT_ROLES` (`primary_shell`, `secondary_silhouette`, `hero_hardware` with floor `>= 16` segs, `edge_bevel_trim`, `minor_hardware`, `interior_cavity`) and run `detail.solve_density_plan_closed_loop(build_fn, components, asset_dir=THIS_DIR, max_tris=ugc.UGC_MAX_TRIS, profile="roblox-ugc")` (or `compute_dynamic_density_plan`) + `detail.apply_dynamic_density_metadata(handle, plan)`. Marginal sagitta-error water-filling upgrades starved small circular hardware (`20–32` segs) and curved trims before diminishing-return crown increments, converging cleanly inside `82–95%` (`3,280–3,800` tris; `UGC_WARN_NEAR_CEILING_TRIS = 3920`, zero spurious near-ceiling warnings!). Leaving `< 58%` coarse (`<= 28`-seg) OR leaving `starved_subpart_faceted` (`min_exterior_ring_segs < 12` smooth circular hardware with `>= 10%` unused budget) triggers a hard **`budget-density-audit`** QA error and caps review rating at `<= 8.0/10`.
- **Primary Shell / Crown / Frame (`45–55%` of budget):** Smooth `40–56`-segment exterior curved profiles with plush multi-ring rolled rims (`>= 2.5 mm` wall thickness, `UGC_MIN_THICKNESS_M = 0.0025`) and a clean `2:1`-reduced hollow inner cavity (`20–24` segs) that clears the avatar head/torso.
- **Secondary Silhouettes & Hero Hardware (`30–40%`):** Visors, brims, bills, and structural flanges MUST grow **monolithically** directly from the host band's outer bottom rim edge loop (`evaluate_join_strategy("visor") == "monolithic"`, pure-quad curved temple corners — ZERO separate visor slabs stabbing through the band wall or chopped-off square corners!), tapered straps terminating in smooth rounded button-end tabs, genuine 3-seg beveled genus-1 wrap-around keepers (`quadflow.add_wrap_around_keeper_bmesh`), smooth `20`-seg domed buttons, and smooth `32`-seg circular medallions.
- **Inner Lining / Backside (`10–15%`):** Simplified watertight cavity walls (`>= 2.5 mm` inset) so underside/inside views show finished thickness instead of paper-thin backfaces.
- **v2.7/v2.8 Real-Life Hybrid Assembly (`vf_assembly_mode="hybrid"`), Zero-Float Seating & ZERO Weird Carved Backs (`intra-mesh-clipping-audit`, `elongated-face-audit`, `starburst-fan-audit`, `shell-rim-alignment-audit`, `monolithic-weld-audit`, `seam-gap-audit`, `datum-planarity-audit`, `pairwise-clipping`, `boss-overhang-audit`):**
  - **NEVER carve weird V-grooves, stepped rear channels, slanted inner teeth, or concave back dishes** into straps, visors, keepers, medallions, or buttons to dodge Z-fighting or air-gap checks, and **NEVER run Boolean UNION on curved intersecting cylinders/domes** (Delaunay sliver soup!).
  - **NEVER destroy detail by forcing `islands == 1` onto coarse host quads** (e.g., turning `20`-seg buttons into `8`-gon octagons, turning wrap-around keepers into 1-quad fins, or widening tapered straps into square bays!). Instead, query `quadflow.evaluate_join_strategy(...)` (consuming `ComponentBudgetSpec.min_segs`):
    1. Keep continuous structural shells AND rim-attached flanges/visors/brims (crown + braid + mohair band + welded visor + inner cavity) as **1 monolithic island** (`monolithic`).
    2. Use **`extruded_boss`** (`quadflow.extrude_circular_boss_from_planar_loop` / `extrude_circular_boss_from_curved_grid`) ONLY when C1–C4 pass (`host_max_clean_segs >= max(12, 0.80 * target_segs)`, inscribed fit `<= 0.85 * R_host`, distortion `<= 10%`).
    3. Use **`seated_subpart`** (`vf_assembly_mode="hybrid"` on the single Roblox UGC `Handle`) for distinct real-world fastened/wrapped/tucked hardware (buttons, wrap-around keepers, straps, medallions) via `quadflow.seat_subpart_on_host_bmesh(..., tuck_depth_m=0.0009, conform_back_rim=True)` & `quadflow.add_wrap_around_keeper_bmesh(...)` (stamping face attr `vf_subpart_role` — persisted through `vflib.bake` & `vflib.lod` so `verify-export` matches `qa_check`!). Every seated sub-part inside a `"hybrid"` `Handle` MUST pass ALL v2.8 mathematical seating gates (`integrity.classify_intra_mesh_island_seating` + `_evaluate_hybrid_island_seating`):
       - **S0 Disconnected Float:** Zero detached islands hovering `> 0.25 mm` off larger islands (also enforced by single-mesh `audit_assembly_seam_gaps`).
       - **S1–S2 Watertight & Anti-Box-Stacking:** Watertight outward solids with real hardware/trim role asymmetry.
       - **S3 Direct-Host Penetration (No Multi-Layer Masking):** Measured against EACH direct host BVH individually (`<= min(2.2 mm, 0.42 * t_stack_local, 0.50 * t_sub)` on `<= 0.75 m` objects — a thin intermediate strap can NEVER mask deep band-stabbing!).
       - **S4–S5 Zero Cavity Poke-Through & Buried Ratio:** `connected_components(V_sub^out) == 1` vs `host_stack`, buried area `<= 65%`.
       - **S6 / S6-B / S6-C Zero Wedge, Cantilever Back-Face & Loose Collar Gaps:** `<= 0.80 mm` exposed cantilever back-face gap on `genus == 0` sub-parts (catches buttons floating off a band behind a narrower strap!), `<= 1.20 mm` inner collar gap on `genus >= 1` wrap-around keepers, AND strict `<= 1.5 mm` `boss-overhang-audit` solid backing!
  - Whenever thickening hollow accessory shells/helmets/visors, ALWAYS use **Complex Solidify** (`quadflow.add_complex_solidify` / `geo.add_solidify`: `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT` — **NEVER `SIMPLE` Solidify** on angled shells!) or procedural perpendicular offsets (`quadflow.build_even_thickness_hollow_shell_profile` + `quadflow.project_rim_ring_coplanar` for exact `0.0000 mm` flush `FLAT` end rims!).
  - Preserve structural bay-boundary loops (`dissolve_redundant_coplanar_loops(..., preserve_bay_boundaries=True, max_quad_aspect=8.0)` — ZERO long wrapped needle quads!) and author perforated visor vents/cutouts via `quadflow.emit_cutout_concentric_bay_grid` (ZERO starburst corner fans!), splitting concave extruded trim ends into 2 convex quads (`cap_concave_rail_profile_2quads`).
  - **Anti-Detail-Deletion / Anti-Cube-Downgrade & Stepped 45° Miters:** **NEVER** delete bevels, downgrade round buckles/buttons/piping into simple cubes, or flatten multi-tier stepped bezels (`cap_mode="stepped_2tier"`) to dodge QA or tri caps — fix topology cleanly! Preserve flat non-zero `MetalnessMap` & `RoughnessMap` (`16x16`) on Roblox `SurfaceAppearance` exports (strip ONLY `Metallic == 0.0` & neutral `Normal` so brass/gold/chrome accessories never turn matte plastic!).

### B. The `< 2 mm` Texture-Only Relief Rule (`8–10 px/mm`)
- **NEVER** sculpt `< 2 mm` raised embroidery, woven braid ridges, stitching threads, micro-rivets, or thin metal emblem reliefs as 3D triangles inside the `<= 4,000`-tri cage! Micro-3D reliefs bloat polycounts past `4k`, create Z-fighting pairs, and break `audit_detail_consistency`.
- Instead, keep the underlying surface smooth (`<= 4,000` tris) and author/bake `< 2 mm` relief into the **`1024 x 1024` `NormalMap` + `ColorMap` + `RoughnessMap` + `MetalnessMap`** at **`8–10 px/mm`** (e.g. a `40 mm` front crest occupying `~350–420 px` on the `1024` atlas achieves `~9–10.5 px/mm`!).

---

## 4. `1024 x 1024` Non-Uniform UV Packing & Planar-Cap Rules

1. **Hero-Weighted Non-Uniform Packing (Never Blind Uniform `uv.pack_islands`):**
   - `bpy.ops.uv.pack_islands` allocates equal texel density to hidden inner sweatbands and front emblems, starving hero graphics!
   - Pack intentionally inside `[0.002, 0.998]`:
     - **Hero Zones (front crest, emblem patch, visor top, outer crown/front plate):** `55–65%` of atlas area (`8–10 px/mm`).
     - **Secondary Visible Surfaces (bands, piping, straps, side tufts):** `20–30%` of atlas area.
     - **Inner Cavity / Underside Lining:** `10–15%` of atlas area (keeps `ZERO_UV == 0` while maximizing exterior fidelity).
2. **Planar `(X, Y)` Caps (Zero Polar-Fan Pinch):**
   - Top dome caps, underside rims, and flat medallions MUST use planar `(X, Y)` UVs (handled automatically by `vflib.ugc.add_curved_shell_with_thickness`), never radial polar fans that smear textures into a central pinch.
3. **Isotropic `(theta, s)` Strip UVs & Text Orientation:**
   - Use continuous arc-length strip UVs on bands, straps, and piping (`add_piping_welt_and_stitch_band`, `add_curved_strap_and_buckle`) with `u` increasing left-to-right when facing the viewer (`+U` right, `+V` up) so crests, serial markings, and lettering never mirror backwards.

---

## 5. R15 / Rthro Avatar Fit-Cage Verification & Single-Photo Pixel Lock

### Step-by-Step First-Try UGC Workflow
1. **Stage 0 (`vforge analyze-ref` + `vforge brief --kind ugc --subcategory <hat|hair|...>`):**
   - Generate `20 px` + `10%` measurement grid (`references/grid_<stem>.png`), foreground-only RGB swatches, **Mirror-DCT Poisson integrated (or Screened Poisson fused) glare-free 3D height map** (`integrate_opengl_normal_to_height`), and **Section 3B Quantitative 3D Relief Guide** (`extract_3d_relief_guide`: vertical/horizontal cross-sections, interior `||∇N||` structural seams, protrusion depths & `part_curved_demand` in `asset_brief.json` / `PROPORTION_SHEET.md`). Sole clean studio-backdrop `3/4` refs (`ref_hero_3q.jpg`) stay `canonical_studio`.
   - Lock real physical dimensions (`width_m`, `depth_m`, `height_m`), overhang plumb-lines, seam elevations, and target `scale_mode` (`"normal"` Rthro or `"classic"` R15).
2. **Stage 1–2 (Envelope-Locked Fit + Depth+Normal Guided Build + Water-Filling Density in `1:1 m`):**
   - Call **`env = vflib.ugc.get_roblox_head_envelope(scale_mode)`** FIRST (pure-Python safe!) to lock exact inner sweatband radii (`min_inner_rx_m`, `min_inner_ry_m`), crown seat Z (`z_rim_recommended_m`), and frontal visor tip clearance (`visor_tip_min_z_m`) for **0% eye occlusion on BOTH Classic `block.obj` & Rthro from Iteration 1**! Check `docs/V30_API_CHEATSHEET.md` for exact v3.0 signatures.
   - Load Stage 0 3D relief coordinates via `guide = vflib.refs.load_depth_normal_guide(THIS_DIR)` so crown flare, braid/strap seams, visor droop, and protrusion depths match the reference before Iteration 1!
   - Build the monolithic base shell + attachment (`vflib.ugc.add_ugc_attachment`) + clean seated sub-parts (`vf_assembly_mode="hybrid"`, `quadflow.seat_subpart_on_host_bmesh`, `quadflow.add_wrap_around_keeper_bmesh`) inside `detail.solve_density_plan_closed_loop(...)` targeting `82–95%` (`3,280–3,800` tris), and spawn `spawn_roblox_block_rig()` + `spawn_ugc_bounds_cage(ugc_type, scale_mode)` inside `VF_UGC_Dummy_ref`.
3. **Stage 2.5 (Iter-1 `vforge qa --fast` + `vforge verify-ref --fast` — BEFORE Detailing!):**
   - Run **`vforge qa <script.py> --profile roblox-ugc --fast`** on Iteration 1 alongside `vforge verify-ref --fast` so avatar fit, `0%` eye occlusion, and topology hygiene lock BEFORE fine curve tuning! Position showcase/bake cameras via `vflib.refs.place_camera_from_pose` (never hand-write azimuth/roll trig!).
   - Mount pure-white negative-fill studio (`vflib.ref_audit.setup_product_verification_studio`, `visible_camera=False` dark bounce cards preventing dark wool/leather/brass gray washout).
   - Run 2-stage camera pose solve (`solve_reference_camera_pose` with normal-assisted Stage 2 tie-breaking) and verify BOTH the **4-Panel Quantitative Diff Strip** (`ref_comparison.png`: `Silhouette IoU >= 0.93`, `slice_10_width_err_pct <= 6%`, `plumb_line_overhang_err_pct <= 3%`) **AND** the **8-Panel Localized 3D Normal + Depth + Interior-Crease Audit** (`normal_verification.png`: `max_severe_cluster_pct <= 1.0%`, `macro_tol_severe_gt45_pct <= 2.5%`, 6×6 `worst_tile <= 15%`, `pitch_sign_flip_pct <= 6%`, `interior_crease_f1 >= 0.48`, planar-detrended depth `corr >= 0.88`, `p90 <= 0.18`; texture-only `< 2 mm` stamped relief yields `0.000%` false clusters!), plus `crop_audit.png` and `material_vs_ref.png`.
4. **Stage 3–4A (`vforge qa <script.py> --profile roblox-ugc --fast`):**
   - Calls `vflib.ugc.audit_ugc_compliance_and_fit(...)` enforcing:
     - `export_mesh_count == 1`, `tris <= 4000`, `material_slots == 1`, `uv_layers == 1`
     - `boundary_edges == 0`, `non_manifold_edges == 0`, `ngons == 0`, `uv_oob_faces == 0`, `zero_uv_faces == 0`, `neg_vol_islands == 0`
     - `100%` containment inside `normal_max_studs` / `classic_max_studs` around `Attachment`
     - BVH exterior avatar poke-through clipping `<= 0.035` studs and seat-line levitation gap `<= 0.080` studs
5. **Stage 4B (Visual Inspection of `contact_sheet_ugc_audit.png` & Section `2e` Hybrid Seam Macros in `contact_sheet_topology.png`):**
   - Inspect isolated 6-view + wire, **R15 Classic Fit** (`spawn_roblox_block_rig`), **Rthro Normal Fit**, **Underside/Inside Cavity**, **Translucent Legal Bounds Cage**, `15 cm` detail macro, 4-panel `ref_comparison.png`, 8-panel `qa_contact_normal_audit.png`, AND `contact_sheet_topology.png` Section `2e` (**Single-Mesh Hybrid Sub-Part Tangent Clay+Wireframe Close-Ups + Underside Bottom-Rim Wireframe Macro**, `clip_start=0.001`) so floating buttons, loose keepers, or detached brim corners can never slip past QA!
6. **Stage 5–6 (Single `1024x1024` GPU Bake + `export_roblox_ugc` + `vforge verify-export`):**
   - Bake single primary finish at `1024x1024` via `vflib.bake.enable_cycles_gpu`, then export:
     ```python
     from vflib import export, ugc
     export.export_roblox_ugc(
         "MyAccessory",
         out_dir,
         handle_ob,
         ugc_type="hat",
         attachment_ob=att_ob,
         textures={"Color": color_png, "Normal": norm_png, "Roughness": rough_png, "Metalness": metal_png},
         scale_mode="normal",
     )
     ```
   - Verify with `vforge verify-export` (`ZERO_UV == 0`, `NEG_VOL == 0`, `tris <= 4000`, `ugc_manifest.json` + `Accessory` `.studio_setup.luau` clean).

---

## 6. Velum Forge v3.0 UGC Upgrades (Pillars 1–4 First-Try Execution)

1. **Fast 3D Blockout Verification & Clean Comparisons (`vforge verify-ref --fast`):**
   - Run `vforge verify-ref --fast` (`VELUM_FAST_GEOMETRY_ONLY=1`, ~4–6 s Workbench + EEVEE Raw Normal/Depth/Zone-ID) during blockout iterations and optionally spawn `vflib.refs.spawn_3d_guide_cage_from_depth_normal` (`VF_GuideCage_ref`, `vf_ignore_qa=True`, `vf_no_export=True` — strictly excluded from tri count, fit-cage, and export).
   - Use `vflib.ref_audit.compose_clean_photo_comparison` (`render_object_alpha_mask`) so `baked_photo_comparison.png` crops tightly around the accessory with zero shadow-catcher zoom-out.
2. **QA-Safe Conformed Primitives, Coupled Budgeting & Frontal Eye Sightlines:**
   - Build visors/brims, buttons/medallions, chin straps, and dome caps directly from `vflib.quadflow`:
     - `extrude_welded_rim_flange_bmesh` (monolithic welded visor/brim flanges with smooth curved temple corners)
     - `add_conformed_domed_disc_bmesh` (surface-conformed buttons/badges/emblems — zero flat hovering rims)
     - `add_conformed_strap_bmesh` + `sample_host_loop_strap_stations` (curved straps with slim skived anchor tabs — zero S6-B cantilever float)
     - `cap_ring_coons_quad` (pole-free pure-quad crown/button dome caps) and `bridge_2to1_ring` (2:1 inner-cavity step-down)
   - Link coupled ring counts via `ComponentBudgetSpec(..., coupled_to="crown", coupling_ratio=..., coupling_mode=...)` inside `detail.solve_density_plan_closed_loop(...)` so crown, inner cavity, visor, and strap lift cleanly in integer multiples.
   - **Automatic Frontal Eye-Band / Sightline Clearance Audit (`vflib.ugc.audit_ugc_eye_sightlines`):** Runs inside `audit_ugc_compliance_and_fit` across BOTH Classic `block.obj` and Rthro Normal heads (`hat` primary occlusion `>= 35%` -> ERROR, `>= 15%` -> WARN; `hair >= 60%` -> WARN), reporting `required_lift_mm` alongside `max_raise_before_levitation_mm`. Opt out on full-face helmets/ski masks via `ob["vf_allow_eye_occlusion"] = True`.
3. **Closed-Loop AgX Materials, Nyquist 1K Patterns, Hero UV Auto-Packer & `BakeContext`:**
   - Run `vforge calibrate-materials` (`studio_negative_fill` AgX + `mats.apply_pbr_calibration`) to lock dark wool/mohair/brass/patent leather albedo & roughness in 1–2 fast passes (auto-applying Gotcha #12 `specular_ior_level=0.07` on matte textiles).
   - Generate crisp, moire-free 1K textures via `vflib.pbr_patterns` (`woven_twill_serge`, `woven_ribbed_mohair`, `woven_bullion_braid`, `leather_patent_bound_welt`, `quilted_satin_liner`, `metal_die_struck_relief`) with automatic Nyquist anti-moire protection.
   - Pack non-uniform `1024x1024` hero atlases declaratively via `vflib.uv.pack_hero_weighted_atlas(..., res=1024, isolation_strict=True)` + `apply_packed_atlas_to_meshes`.
   - Inherit `scale_mode`, `hero_pose`, and `VelumForgeVersion` cleanly via `vflib.bake.resolve_bake_context(...)` (auto-persisted in `asset_spec.json`; NEVER sets `apply_arch_scale_4x=True` on UGC).
4. **Semantic Zone Tagging (`vf_zone_id` / `vf_zone_names`):**
   - Tag every sub-part during build via `quadflow.tag_faces_zone(bm, faces, zone_name, zone_meta)` + `finalize_part(..., zone_meta=zone_meta)` so `qa_check.py` and `ref_audit.py` immediately pinpoint exact `[zone=button_right @ (x, y, z)mm]` diagnostics for any Z-fighting, `ZERO_UV`, `S0..S6-C`, or `boss-overhang` issue without throwaway debug scripts.

