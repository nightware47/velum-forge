---
name: velum-architecture-environments
description: Production standard for architectural landmarks, restaurants, commercial interiors, hospitality furniture, urban streetscapes, signage, and realistic 3D botanicals in Blender 5.2+ using Velum Forge.
---

# Velum Architecture & Environments

Use this skill alongside `velum-3d-workflow` whenever building **buildings, restaurants, storefronts, interiors, urban streetscapes, patios, seating/tables, custom lighting/bars, signage, or exterior landscaping**. Reference implementation: `examples/news_cafe_south_beach/`.

---

## 1. Multi-Datum Elevation Locking (Zero Negative Embedding / Zero Gaps)

Architectural environments never rest on a single `Z = 0` slab. Define explicit named elevation constants in a single shared module (or top of the build script) and reference them everywhere:

- `Z_ROAD = 0.000` (lowest road/street base datum)
- `Z_SW` (top of sidewalk/terrace slab, e.g., `0.152 m` above road curb)
- `Z_FLOOR_INT` (interior finished floor, e.g., `Z_SW + 0.025 m`)
- Explicit landing/step/balcony/parapet datums (`Z_STEP_1`, `Z_MEZZ`, `Z_BALCONY_2`, `Z_BALCONY_3`, `Z_ROOF`)
- **Rule:** Never place interior furniture, doors, storefront frames, planters, host stands, or street furniture with `Z < local_floor_z`. Anchor every part bottom strictly flush (`+0.000 m`) or seated into a physical curb/socket (`+0.002 m` max seat tolerance where appropriate).
- **Zero Wall-Window Holes (Full-Depth Rabbet Overlap):** Every window and door frame MUST overlap its surrounding wall piers, sills, and headers by **`+2–3 cm` on all 4 sides** and span the **full wall thickness** (`reveal_depth >= wall_thickness`), so ZERO daylight slits or see-through holes ever appear from inside or outside.
- **True Ceiling / Soffit Datum (`Z_CEILING_INT`):** Whenever cantilevered floor slabs include lower drip moldings or soffit drops (e.g., `z_bot - 0.060`), define an explicit `Z_CEILING_INT` constant for the TRUE underside and anchor all interior columns, crown moldings, ceiling beams, pendants, and soffit downlights strictly flush to `Z_CEILING_INT` (`max_z <= Z_CEILING_INT`, `0.000 m` upward clipping!).

---

## 2. Deterministic Obstacle Clearance Registry & Zero Wall/Window Holes

Before placing patio tables, chairs, umbrellas, planters, host stands, or sidewalk fixtures, maintain a `2D` exclusion registry (`list[(x, y, radius)]`) populated by:

- Structural columns, pilasters, building corners, and awning support posts
- Umbrella center poles and weighted stone/cast bases
- Planters, planter curbs, host podiums, trash bins, sign posts, curb ramps, bollards, hydrants, parking meters, bike racks, and tree wells
- **Clearance Rule:** Validate every placed furniture cluster against the clearance registry (`dist >= r_item + r_obstacle + walkway_margin`) and call `vflib.integrity.audit_grounding_and_clearances(...)` so chairs, barstools (`0.45–0.55 m` clear of bar footrails), table rims, and umbrellas never sink below local datums or intersect poles, walls, planters, or tree trunks.
- **Zero Wall-Opening / Window-Reveal Holes (STRICT):** Every window and doorway jamb, header, and sill MUST physically seal and overlap adjacent solid masonry piers, spandrels, and lintels (`>= 2–3 cm` reveal overlap on all 4 sides). Never leave see-through air slits or open wall cavities between a window frame and the surrounding facade masonry.

---

## 3. Structural Joint Locks, Separate Light Bulbs & Micro-Detail Rules

Furniture, railings, awnings, lighting fixtures, bar hardware, and architectural trim fail visual inspection when tubes miss collars, float, clip ceilings, or punch through opposite faces:

- **Footrails, Barstools & Handrails:** Build closed rail rings with zero-twist `vflib.geo.add_torus_ring` and cast outer **T-collars** / sleeve ferrules that wrap the rail circumference. On barstools, physically connect the footrest ring to the central pedestal with **4 radial spokes** anchored inside a turned hub collar (`r_in >= 0.024 m` to avoid non-manifold center welds) and terminate spokes/brackets **strictly inside the collar centerline** (`r_end <= r_collar_center`), never protruding out the far side. Bolt barstool backrest arms onto beveled rear mounting flanges.
- **Brackets & Wall Mounts:** Add flush rear mounting flanges anchored directly to wall/bar apron surfaces (`0.000 m` gap).
- **Chairs, Patio Bistro Seating & Secondary/Balcony Parity (ZERO Floating Legs / ZERO Chopped Stubs — ALL Buildings):** Use the battle-tested CAD-locked helpers **`vflib.quadflow.add_parisian_bistro_chair(...)`**, **`add_parisian_bistro_table(...)`**, **`add_swivel_barstool(...)`**, and **`add_lounge_armchair(...)`** whenever building cafe, restaurant, hotel, balcony, lobby, patio, or bar seating. When writing custom chairs, **mathematically lock leg-to-seat-hoop radius (`hypot(leg_x, leg_y) == R_seat`)** so all 4 curved legs sweep cleanly INTO the underside of the seat hoop and tuck inward (ZERO floating air gap between legs and seat rim, ZERO flat chopped top stubs protruding outside the seat ring!), penetrate the circular foot stretcher ring directly into all 4 legs with turned collars (no tiny spindly pin spokes), fit flat floor glides/ferrules at `Z_local = 0.000 m`, and span woven/upholstered seats and backrest panels across **360 deg** into the perimeter frame groove. Give secondary/balcony/lobby lounge chairs the **same smooth Catmull-Rom bent frames (`add_spline_tube(..., substeps=3)`) and lofted cushions** (`add_lounge_armchair`) as hero seating — never kinked 4-point stick-wire arms + raw rectangular brick cushions!
- **Separate Emissive Bulb Mesh (`sc_role="neon"`) & Zero Ceiling/Wall Clipping for EVERY Light/Lamp (STRICT — ALL Buildings):**
  - Use **`vflib.quadflow.build_pendant_with_neon_bulb_meshes(...)`**, **`build_recessed_downlight_with_neon_bulb_meshes(...)`**, and **`spawn_fixture_with_neon_bulb(...)`** (or equivalent custom fixture + separate bulb pair) so **every** light source or lamp (pendants, chandeliers, wall sconces, brass picture lights, recessed ceiling LED downlights, table lanterns, votive candle flames, exterior streetlamps) keeps its glowing **bulb / LED lens / diffuser / flame as its OWN separate mesh object** (`<Fixture>_Bulb`, `ob["sc_role"] = "neon"`, `ob["vf_is_bulb"] = True`, automatically excluded from PBR baking by `vflib.bake.group_objects_by_asset_set(..., exclude_neon=True)`) so Roblox Studio can independently assign `Enum.Material.Neon` to every light source!
  - Define true soffit/ceiling underside elevation (`Z_CEILING_INT`, accounting for slab drop/soffit moldings) and mount every ceiling canopy rose, downlight bezel, and wall sconce backplate strictly **flush (`+0.000 m`)** (`vflib.integrity.audit_lighting_fixtures(meshes, ceiling_z=Z_CEILING_INT)`) — **NEVER clipping upward through the ceiling slab or sinking into walls**.
- **Storefront Awnings & Canopies:** Verify downward awning pitch (`z_front < z_wall_mount`) so rain sheds forward away from the facade, attach tension arms to the storefront transom/header, and clear operable doors/windows cleanly.
- **Breeze Blocks & Fretwork:** Use manifold geometric blocks (`vflib.geo.add_breeze_block(..., style="quatrefoil")`) recessed inside solid perimeter frames/coping rails rather than floating paper planes.

---

## 4. Real 3D Interior Architecture, Sculpted Banquettes & Framed Art (Never Flat Stickers or Boxy Bricks)

- **Banquettes, Couches & Upholstered Seating (NEVER Boxy Bricks):** NEVER build couches or banquettes out of raw `add_quad_grid_box` rectangular bricks! Use **`vflib.quadflow.add_channel_tufted_banquette(...)`** (or custom multi-ring `vflib.quadflow.add_lofted_tube(...)` lofts) featuring:
  - A recessed wood toe-kick plinth resting flush at `Z_FLOOR_INT` (`9 cm` diner legroom) + beveled upholstered lower apron + rear backing panel;
  - A **12-ring lofted ergonomic waterfall plush seat cushion** with crowned dome, generous rounded front knee roll, soft edge pillowing, and upper/lower front stitched welt piping;
  - **Reclined (`10°`) sculpted S-curved half-round vertical channel-tufted bolsters** (`flute_rx = flute_w * 0.515` -> `+1.5%` tight nesting so deep creases have **zero dark brick gaps**) crowned by a continuous rolled headrest bolster;
  - **Beveled wood & brass side wing end-cheeks** enclosing BOTH ends solidly from floor to crest with brass armrest cap beads & vertical inlay strips.
- **Framed Artworks & Mirrors:** Build 3-tier nested museum frames using stepped **45 deg mitered moldings** (`vflib.quadflow.add_mitered_frame(..., front_inset=0.007, step_depth=0.009)`) + gilded brass inner fillets + 3D recessed museum mat boards + recessed canvas/glass planes + 3D brass picture lights overhead (`add_spline_tube` + shade + **separate `sc_role="neon"` bulb object**). When generating interior paintings/photos, use `image-generator` (when available) to create a crisp museum-grade fine-art print & photography sheet rather than crude geometric stick-figure cartoons, and never paste flat single-quad posters on walls.
- **Bar & Kitchen Back-of-House:** Include stepped bottle speed-rails, brass gallery rails, under-counter refrigeration/espresso hardware, espresso portafilters, glassware racks, and warm under-shelf LED coves (with separate `sc_role="neon"` diffuser strips).

---

## 5. Realistic 3D Botanicals (Zero Blobs or Broomsticks)

Never represent trees or shrubs with displaced icospheres, metaballs, or rigid straight cone spokes:

- **Coconut / Royal Palms:** Curved tapered trunks built via `vflib.geo.add_spline_tube` with alternating **sawtooth leaf-scar rings**, woody crownshafts, and gracefully drooping **curved pinnate fronds** fitted with angled individual leaflets (`vflib.geo.add_curved_leaf`) and coconut clusters.
- **Coastal / Deciduous Trees (Sea Grape / Tropical Canopy):** Gnarled forked boughs (`add_spline_tube` branching hierarchies), fluted/fissured bark profiles, and layered leaf clusters with natural pitch/roll variation.
- **Bougainvillea & Planters:** Terracotta/stone planters with soil mounds sitting **below** the rim (never exposed planter base boxes poking through sidewalks!), climbing woody vines, dark ovate leaves, and **3-bract papery blossoms** (`vflib.geo.add_bougainvillea_cluster`).
- **Botanical De-Confliction:** Run `vflib.geo.deconflict_botanical_islands` (bounded non-oscillating impulse separation on overlapping foliage/petal islands) so leaves and bracts never Z-fight or slice cleanly through each other while staying anchored to their stems.

---

## 6. Structured Quad-Flow Topology for Architectural Hero Props

Tables, chairs, barstools, cups, saucers, glasses, planters, and architectural moldings must convert cleanly between tris and quads (`Alt+J` / `UNSUBDIV` / Subdivision Surface):

- Author with explicit quad-grid / revolved / swept `bmesh` helpers (`vflib.geo.add_torus_ring`, `add_revolved_profile`, `add_revolved_ring`, `add_quad_sphere`, `add_quad_grid_box`, `add_spline_tube`) using continuous edge loops and polar/grid pole rings.
- Triangulate exported meshes exclusively via `bmesh.ops.triangulate(..., quad_method="FIXED")` (`vflib.geo.finalize_mesh_data` / `finalize_part`) so diagonal pairing recovers **>= 80%** clean quads on `bpy.ops.mesh.tris_convert_to_quads()` (`Alt+J`).
- Verify hero props with `vflib.integrity.verify_quad_flow(...)` and visual `WIREFRAME` modifier proof sheets (never rely on Cycles `ShaderNodeWireframe`, which auto-triangulates quads).

---

## 7. Modular Outliner Hierarchy, Linked Instancing & `vf_asset_set`

Large scenes **must never** be joined into 1–2 monolithic meshes that crush all chairs, interior decor, facades, and trees onto a single cramped UV atlas:

- Split the scene into semantic Outliner sub-collections using `vflib.geo.sub_collection(...)` (e.g., `Architecture/Shell`, `Architecture/Windows`, `Architecture/Balconies`, `Interior/Bar`, `Interior/Banquettes`, `Interior/Lighting`, `Patio/Tables`, `Patio/Chairs`, `Patio/Umbrellas`, `Botanicals/Palms`, `Streetscape/Curbs_And_Props`).
- **NEVER Merge Movable Furniture Into Structural Wall/Window Meshes (STRICT):** Keep EVERY movable chair, balcony lounge seat, couch/banquette, barstool, table, umbrella, and freestanding planter as its own separate linked furniture instance in a furniture collection — NEVER join seating or props into building walls, windows, or balcony masonry!
- Stamp repeating assets (bistro chairs, balcony lounge chairs, barstools, marble tables, espresso cups, banquettes, palms, awnings, breeze blocks) with **linked `Mesh` datablocks** (`vflib.geo.spawn_instance(...)`, local pivot centered at `X=0, Y=0, Z=0`), tagging each part with `ob["vf_asset_set"] = "<set_key>"` and `ob["vf_instanced"] = True`.
- **Split-Before-Decimate (`> 20k` Tris Rule):** If any object exceeds `20,000` tris because multiple repeated or separable items are joined together (e.g., 2+ barstools, dining chairs, tables + tableware, lighting fixtures, or architectural props), **split them into individual linked instances or logical sub-objects FIRST** rather than lowering poly detail or decimating. Each single instance stays crisp, lightweight, and comfortably under `20k` tris while multiplying UV texel density.
- Group texture baking by `vf_asset_set` and bake **each set onto its own dedicated `2048x2048` (2K) 6-map PBR atlas** (delivering 15x–45x higher texel density than monolithic atlases).
- Save clean `.blend` scenes with **zero `_src` Outliner suffixes**.

---

## 8. Dual-UV Signage, 2D Artwork & Lighting/Material Hygiene

- **Programmatic 2D Graphics (`textures_src/`):** Generate crisp typography, awnings logos, street signs (`ONE WAY`, `STOP`, Miami street markers), menus, and gallery artwork via Pillow (`PIL`) into `textures_src/`.
- **Dual-UV Baking:** Keep raw artwork readable on a dedicated `GraphicUV` UV layer mapped cleanly onto sign faces (`vflib.geo.add_uv_mapped_sign_plate`), while baking the full scene PBR atlas onto `UVMap` (`vflib.bake.prepare_sign_fixture_uvs` / `prepare_continuous_graphic_atlas_uvs`). Remove `GraphicUV` only after baking (`vflib.bake.assign_baked_and_strip_graphic_uv`).
- **Sky-Glare & Interior Fill Light Hygiene:**
  - Keep matte awning and umbrella canvases at low `Specular IOR Level` (`0.06–0.08`) so Nishita daylight never washes fabric stripes white.
  - Set `ob.visible_glossy = False` on any invisible helper interior fill/bounce area lights so circular white discs never reflect in storefront glass, picture glass, or chrome.

---

## 9. Mandatory Architectural QA Cameras, Opt-In High-Poly Toggle & Always-10/10 Review

- **Standard vs Opt-In High-Poly Uncapped Mode:** By default, run `vforge qa` with `--profile game --max-tris 300000` (or `--profile roblox` for strict `<20k`/part). When **High-Poly Uncapped Mode** is explicitly toggled (`--high-poly`, `high_poly_uncapped: true`, Studio UI toggle, or explicit prompt request such as *"photorealistic high-poly"* / *"no 300k cap"*), pass **`--profile game --high-poly --max-tris 0`** and adhere strictly to Photorealistic ArchViz fidelity floors (for ALL architectural buildings & environments):
  - **Never slash radial segments or botanicals to chase a tri cap** (`--max-tris 0` = unlimited BVH; still use linked instances for 2K texel density).
  - Hero furniture/tabletops/rings/globes: `24–36` radial segs; curved bentwood/legs: `12–16` segs + Catmull-Rom `substeps=3` (`add_spline_tube(..., substeps=3)`); tableware/bottles: `16–24` segs; micro-beveled architectural trim (`add_box(..., bevel=0.004..0.020)`) & `20–24`-seg curved curbs/breeze blocks (`add_breeze_block(..., style="quatrefoil")`); coconut palms (`20–24`-seg curved trunks, `14–18` fronds × `16–22` pairs of `3`-seg curved V-folded leaflets) + dense branched shade trees & hedges (`40k–250k+` botanical tris).
- **Opt-In Web & Street-View Research (`--ref-url`, `--web-research`):** When `allow_web_research` is enabled or Google Maps / official site `reference_urls` are provided in `asset_spec.json` or the prompt, run targeted web searches before modeling to verify exact real-world dimensions, frontage/story heights, awning & umbrella branding/colors/hardware, rooftop aerial HVAC & parapets, neighboring context, and interior furnishings — staging additional verified angles via `vforge add-ref`.
- In addition to standard turntable + contact sheets, render and visually inspect **5 mandatory close-up macro views** BEFORE declaring geometry complete or rating `10.0 / 10` (wide contact sheets hide interior & seam defects!):
  1. **Street-level pedestrian hero angles** matched to reference photography/Street View.
  2. **Barstool & footrail joint macro** (`baked_bar_joints.png`) proving 4-spoke offset torus footrest rings, zero rail overhang past T-collars, bolted backrest flanges, and barstool clearance.
  3. **Bistro & balcony chair/table joint macro** (`baked_chair_joints.png` / `baked_macro_bistro.png`) proving smooth curved frames, 360°-locked woven seats/backs, flush `Z` glides, separate furniture objects (never merged with walls), and crisp 2K tableware/signage.
  4. **Banquette/couch & 3D framed art macro** (`baked_banquette_art.png`) proving lofted waterfall seat cushions, gap-free reclined channel bolsters, wood/brass wing cheeks, and stepped 3D museum frames.
  5. **Light fixture mount + separate bulb mesh & window-reveal seam macros** proving every light/lamp has a separate `sc_role="neon"` bulb object with zero ceiling/wall clipping, and every window/door frame seals solidly into adjacent walls with zero see-through holes.
- **Strict Always-`10.0 / 10` Self-Rating Standard:** Whenever Iterative Critic / Honest Rating is active, the target is **ALWAYS `10.0 / 10`** with `0` QA errors, `0` QA warnings, and `0` unresolved defects — never rush, never fake scores, and never stop or proceed to baking below **`10 / 10`**. Blocky brick couches, see-through wall/window holes, furniture merged into walls/windows, lights lacking a separate bulb mesh or clipping the ceiling, or (in High-Poly Uncapped Mode) faceted `<= 10`-seg hero props are `[MAJOR]`/`[CRITICAL]` defects blocking `10.0 / 10`.
