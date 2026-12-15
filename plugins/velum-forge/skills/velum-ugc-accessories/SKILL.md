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

### A. Silhouette-First Triangle Allocation (`1,200 – 3,800` tris)
Spend polygons where the camera silhouette bends, never on flat interior faces or sub-millimeter surface reliefs:
- **Primary Shell / Crown / Frame (`45–55%` of budget):** Smooth `20–32`-segment radial profiles (`add_curved_shell_with_thickness`) with real physical wall thickness (`>= 2.5 mm`, `UGC_MIN_THICKNESS_M = 0.0025`) and a hollow inner cavity that clears the avatar head/torso cleanly.
- **Secondary Silhouettes (`25–35%`):** Visor/brim curves, straps, beveled buckles/keepers (`add_curved_strap_and_buckle`), RMF rim piping (`add_piping_welt_and_stitch_band`), or tapered hair strands (`add_layered_hair_strand_ribbon`).
- **Inner Lining / Backside (`10–15%`):** Simplified watertight cavity walls (`>= 2.5 mm` inset) so underside/inside views show finished thickness instead of paper-thin backfaces.
- **Zero-Gap Exact Snapping, Zero Intra-Mesh Clipping, Complex Solidify & Berlin Tower Laws (`intra-mesh-clipping-audit`, `elongated-face-audit`, `starburst-fan-audit`, `shell-rim-alignment-audit`, `monolithic-weld-audit`, `seam-gap-audit`, `datum-planarity-audit`, `pairwise-clipping`):**
  - Straps, brims, buckles, piping welts, visors, badges, and mounts MUST snap to exact `0.0000 mm` coincidence (`quadflow.snap_boundary_vertices_to_mesh_surface` / `snap_verts_to_bmesh_surface` with axis locks so flat seating rims never warp) or weld cleanly into **1 watertight manifold** (`quadflow.weld_mesh_islands_manifold`) with **`0` intra-mesh BVH self-intersections, `0` folded inverted-normal caps, and `0` open boundary holes** — NEVER stack overlapping loose boxes or leave Boolean sliver triangles (`< 5°`)!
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
   - Generate `20 px` + `10%` measurement grid (`references/grid_<stem>.png`) and foreground-only RGB swatches (`asset_brief.json`).
   - Lock real physical dimensions (`width_m`, `depth_m`, `height_m`), overhang plumb-lines (e.g. brim/visor projection vs crown), and target `scale_mode` (`"normal"` Rthro or `"classic"` R15).
2. **Stage 1–2 (Blockout + Primitives in `1:1 m`):**
   - Build the base shell + attachment (`vflib.ugc.add_ugc_attachment`) using `vflib.ugc` primitives and spawn `spawn_r15_reference_dummy("classic" | "normal")` + `spawn_ugc_bounds_cage(ugc_type, scale_mode)` inside `VF_UGC_Dummy_ref`.
3. **Stage 2.5 (`vforge verify-ref` on Blockout — BEFORE Detailing!):**
   - Mount pure-white negative-fill studio (`vflib.ref_audit.setup_product_verification_studio`, `visible_camera=False` dark bounce cards preventing dark wool/leather/brass gray washout).
   - Run 2-stage camera pose solve (`solve_reference_camera_pose`: `az / el / roll / lens_mm`) and verify the **4-Panel Quantitative Diff Strip** (`ref_comparison.png`): **`Silhouette IoU >= 0.93`**, **10-Slice Width Profile Error `<= 6%`**, **Plumb-Line Overhang Delta `<= 3%`**, plus `crop_audit.png` and `material_vs_ref.png`.
4. **Stage 3–4A (`vforge qa <script.py> --profile roblox-ugc --fast`):**
   - Calls `vflib.ugc.audit_ugc_compliance_and_fit(...)` enforcing:
     - `export_mesh_count == 1`, `tris <= 4000`, `material_slots == 1`, `uv_layers == 1`
     - `boundary_edges == 0`, `non_manifold_edges == 0`, `ngons == 0`, `uv_oob_faces == 0`, `zero_uv_faces == 0`, `neg_vol_islands == 0`
     - `100%` containment inside `normal_max_studs` / `classic_max_studs` around `Attachment`
     - BVH exterior avatar poke-through clipping `<= 0.035` studs and seat-line levitation gap `<= 0.080` studs
5. **Stage 4B (Visual Inspection of `contact_sheet_ugc_audit.png`):**
   - Inspect isolated 6-view + wire, **R15 Classic Fit**, **Rthro Normal Fit**, **Underside/Inside Cavity**, **Translucent Legal Bounds Cage**, `15 cm` detail macro, 4-panel `ref_comparison.png`, and `crop_audit.png`.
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
