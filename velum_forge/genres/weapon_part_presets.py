"""Non-Copy-Paste Weapon Part Engineering Presets & Guides (`velum_forge.genres.weapon_part_presets`).

Provides structured, pure-Python engineering methodology guides for all 12 modular firearm and melee
weapon part families across all 5 `weapon` subcategories (`smg_pdw`, `rifle_carbine`, `pistol_handgun`,
`shotgun_heavy`, `melee_blade`).

CRITICAL CONTRACT — NEVER COPY-PASTE GEOMETRY OR DIMENSIONS:
These presets are **engineering playbooks** encoding:
- What to measure on Stage 0 `RGB ZOOM` vs `NB3 NORMAL` per-part cards (with yaw guardrails)
- How to construct pure-quad watertight topology using `vflib.weapons` (ZERO Booleans, ZERO Steiner poles)
- Exact `MATERIAL_SHARP_DEG` crease class (`< 38 deg`), tier-calibrated radial segments, and first-try
  anti-Z-fighting clearances (`>= 1.2 mm` same-facing / `>= 0.7 mm` anti-parallel)
- Known pitfalls and detail-regression traps to avoid on Iteration 1

They NEVER prescribe fixed dimensions, copy-pasted silhouettes, or template geometry from another weapon.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

NON_COPY_PASTE_DIRECTIVE: str = (
    "STRICT NON-COPY-PASTE ENGINEERING GUIDE: Each Weapon Part Preset below defines topology strategy, "
    "Stage 0 RGB ZOOM vs NB3 NORMAL reading rules, `vflib.weapons` primitive selection, `material_class` "
    "crease angle (< 38 deg), mechanical clearances, and anti-pitfalls. NEVER copy-paste dimensions, "
    "cross-sections, bevel widths, rail lengths, slot counts, or attachment shapes from another firearm "
    "(e.g. CMP 9). Measure EVERY proportion, chamfer angle, curve, and hardware count directly from the "
    "active weapon's Stage 0 references and `asset_brief.json`."
)

WEAPON_CLEARANCE_CONTRACT_MM: dict[str, float] = {
    "same_facing_min_mm": 1.2,      # Exceeds QA `zf_eps = 1.0 mm` (co-directional shells/roofs/skirts)
    "anti_parallel_min_mm": 0.7,    # Exceeds QA `anti_eps = 0.5 mm` (opposite-facing internal seams)
    "pocket_reveal_min_mm": 1.2,    # Minimum gap around moving controls seated in milled recesses
    "pictogram_margin_mm": 4.0,     # Flat clearance around Safe/Semi/Auto icons & rollmarks
    "optic_hinge_gap_mm": 1.2,      # Clearance between optic flip-cap hinge knuckles & tube/clamp
    "trigger_fcg_gap_mm": 2.0,      # Internal clearance around trigger shoe, hammer & BCG walls
}

DETAIL_TIER_RADIAL_GUIDE: dict[str, dict[str, int]] = {
    "low": {"hero_segs": 8, "min_n_eff": 6, "buttpad_corner_segs": 1, "bevel_segs": 1},
    "standard": {"hero_segs": 16, "min_n_eff": 12, "buttpad_corner_segs": 3, "bevel_segs": 2},
    "high": {"hero_segs": 24, "min_n_eff": 16, "buttpad_corner_segs": 5, "bevel_segs": 3},
    "ultra": {"hero_segs": 32, "min_n_eff": 24, "buttpad_corner_segs": 7, "bevel_segs": 4},
}

_ALL_FIREARM_SUBS: tuple[str, ...] = ("smg_pdw", "rifle_carbine", "pistol_handgun", "shotgun_heavy")
_LONG_GUN_SUBS: tuple[str, ...] = ("smg_pdw", "rifle_carbine", "shotgun_heavy")


@dataclass(frozen=True)
class WeaponPartPreset:
    """Engineering & topology construction guide for a single modular weapon part family."""

    part_id: str
    title: str
    applies_to: tuple[str, ...]
    socket: str
    material_class: str
    sharp_deg: float
    reference_reading_rules: tuple[str, ...]
    topology_strategy: tuple[str, ...]
    recommended_primitives: tuple[str, ...]
    clearance_rules: tuple[str, ...]
    anti_pitfalls: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


WEAPON_PART_PRESETS: dict[str, WeaponPartPreset] = {
    "upper_receiver": WeaponPartPreset(
        part_id="upper_receiver",
        title="Upper Receiver / Slide / Monolithic Chassis",
        applies_to=_ALL_FIREARM_SUBS,
        socket="Core",
        material_class="cnc_billet",
        sharp_deg=28.0,
        reference_reading_rules=(
            "Read `NB3 NORMAL` first to separate flat machined flank slabs (`#8080FF`) from chamfered upper/lower shoulders, scalloped lightening cuts, and stepped ejection bezels.",
            "Verify exact serration/chevron count, ejection-port corner radii, brass deflector geometry, and Picatinny slot count strictly on `RGB ZOOM`.",
            "Measure overall receiver height/length from the invariant core datum (bore centerline to top rail deck) before adding stocks or handguards.",
        ),
        topology_strategy=(
            "Author the entire sculpted upper billet hull as ONE continuous shared-vertex shell via `add_quad_sculpted_milled_shell_y` (integrating double-chamfer upper crown, recessed CNC grooves/chevrons, stepped-bezel through-wall ejection port, and lower waist bevel skirt in ONE watertight manifold — NEVER stack disconnected roof + wall + skirt slabs!).",
            "Meet ALL mating shells (`Upper <-> Handguard`, `Upper <-> Lower`, `Upper <-> StockAdapter`) at EXACT `0.0000 mm` outer perimeter contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`) — NEVER leave `0.60 mm` daylight air slits to dodge B2B! Instead use `recessed_front_cap_m`/`recessed_rear_cap_m` (`1.2–2.0 mm` conical internal end-cap recess) + an internal interlocking sleeve/rail spline key + `compute_split_rail_phase_origin(split_y)` + `add_quad_picatinny_rail_y(..., recessed_seam_caps=...)` so zero daylight rays pass from ANY angle!",
            "Tag Upper and mating Handguard with a shared `vf_continuous_seam_group` (`vf_monolithic_shell=True` on sculpted upper) so `audit_mating_profile_continuity` (`<= 0.15 mm` seam/spine gap, `<= 0.6 mm` outer step) and `audit_through_seam_light_leaks` (`seam-light-leak-audit`, `0` light-leak rays) pass cleanly!",
        ),
        recommended_primitives=(
            "vflib.weapons.add_quad_sculpted_milled_shell_y",
            "vflib.weapons.compute_split_rail_phase_origin",
            "vflib.weapons.add_quad_picatinny_rail_y",
            "vflib.weapons.add_quad_rear_1913_rail_z",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')",
        ),
        clearance_rules=(
            "Match outer cross-section half-width and top rail base height flush (`<= 0.6 mm` step) with ALL mating Handguard options at EXACT `0.0000 mm` outer contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`), using `1.2–2.0 mm` recessed conical internal end-caps + internal interlocking backing sleeve/rail spline (`>= 1.2 mm` inward of outer walls) -> `0` daylight slits, `0` B2B, `0` ZF!",
            "Maintain `>= 1.2 mm` internal receiver cavity clearance around the Bolt Carrier Group (BCG) across the entire ejection-port stroke.",
            "Keep `>= 0.7 mm` (`anti_parallel_min_mm`) clearance on internal non-shared seams so zero B2B warnings occur.",
        ),
        anti_pitfalls=(
            "NEVER leave `0.3–0.6 mm` outer parting air slits or levitate Picatinny rail decks `+0.6 mm` above the crown to avoid B2B/ZF (creates ugly black vertical slits and T-holes under the rail — caught immediately by `seam-light-leak-audit` and `ORTHO BACKLIT SEAM AUDIT`!).",
            "NEVER stack separate disconnected roof, side wall, and lower skirt prisms on top of each other (creates harsh specular seams and boxy shading — always weld into ONE continuous shared-vertex shell!).",
            "NEVER offset Handguard wider than Upper or gap the top Picatinny rail spine by `> 0.15 mm` at the split seam to dodge Z-fighting.",
            "NEVER glue raised vertical bars onto a flat wall instead of cutting true recessed `chevron_band` / slide serrations, and NEVER close the ejection port with a fake black sticker.",
        ),
    ),
    "lower_receiver": WeaponPartPreset(
        part_id="lower_receiver",
        title="Lower Receiver / Frame / Magwell & Trigger Guard",
        applies_to=_ALL_FIREARM_SUBS,
        socket="Core_Lower",
        material_class="forged_cast",
        sharp_deg=33.0,
        reference_reading_rules=(
            "Inspect `NB3 NORMAL` to distinguish recessed trapezoidal/stepped lightening pockets and control channels from flush forged flats and flared magwell chamfers.",
            "Read `RGB ZOOM` to map exact rollmark/engraving zones, Safe/Semi/Auto pictogram positions, takedown-pin bosses, and trigger-guard sweep radius.",
            "Yaw Guardrail: never carve an exaggerated 50 deg front bevel onto a square-front magwell solely because a slightly yawed side photo shows a thin cyan `-X` strip.",
        ),
        topology_strategy=(
            "Author each side wall as a single monolithic `add_quad_milled_wall_yz` containing all control pockets, lightening recesses, and mag-release bays cleanly.",
            "Loft the flared magwell funnel via `rounded_profile_ring_2d(..., segs_per_corner=2)` + `add_quad_loft_rings`, and sweep the curved trigger guard via `add_quad_beveled_strut_yz`.",
            "Keep the FCG pocket hollow so the pivoting trigger shoe and internal hammer sit cleanly inside without clipping side walls.",
        ),
        recommended_primitives=(
            "vflib.weapons.add_quad_milled_wall_yz",
            "vflib.weapons.rounded_profile_ring_2d",
            "vflib.weapons.add_quad_loft_rings",
            "vflib.weapons.add_quad_beveled_strut_yz",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')",
        ),
        clearance_rules=(
            "Keep `>= 4.0 mm` (`pictogram_margin_mm`) flat margin around Safe/Semi/Auto pictograms and rollmarks, and keep recessed pocket floors inside the `GraphicUV` `|x|` projection band so markings never clip or project onto bevel lips.",
            "Maintain `>= 1.2 mm` pocket reveal clearance around bolt-catch paddles, mag-release buttons, and selector drums.",
            "Maintain `>= 2.0 mm` (`trigger_fcg_gap_mm`) clearance between inner lower walls and internal hammer/trigger linkages.",
        ),
        anti_pitfalls=(
            "NEVER build a lower receiver from flat un-beveled `bevel_end=0.0` slabs or stack +/-4 mm offset plates for lightening cuts.",
            "NEVER let rollmark decals straddle a pocket lip or lose crispness due to low UV texel allocation.",
            "NEVER merge the removable pistol grip, magazine, or articulated controls permanently when modular separation is requested.",
        ),
    ),
    "handguard_forend": WeaponPartPreset(
        part_id="handguard_forend",
        title="Handguard / Free-Float Shroud / Pump Forend",
        applies_to=_LONG_GUN_SUBS,
        socket="SOCKET_Handguard",
        material_class="cnc_billet",
        sharp_deg=28.0,
        reference_reading_rules=(
            "Use `NB3 NORMAL` to read exact cross-section facets (octagonal 45 deg shoulders, asymmetric lower chamfers, cylindrical heatshields, or rounded ribbed pump forends) and countersunk slot lips.",
            "ALWAYS count exact M-LOK / KeyMod / vent slots, anti-rotation tabs, and front chin cutback geometry on `RGB ZOOM`.",
            "Check cross-reference variants (`Standard` vs `K-compact` length) before locking handguard length and under-rail span.",
        ),
        topology_strategy=(
            "Use `add_perforated_octagonal_handguard` with exact `chamfer`, `lower_chamfer`, `slot_countersink`, and `front_chin_cutback` for monolithic slotted shrouds — ZERO Booleans!",
            "For ergonomic rounded shotgun pump forends or tapered polymer handguards, loft multi-station smooth profiles via `add_quad_loft_rings` / `add_quad_arch_loft_y`.",
            "Phase-align any integral top or underbarrel Picatinny rail cleanly with the upper receiver rail pitch (`compute_midlug_y`) so continuity across the handguard seam is exact.",
        ),
        recommended_primitives=(
            "vflib.weapons.add_perforated_octagonal_handguard",
            "vflib.weapons.add_quad_picatinny_rail_y",
            "vflib.weapons.add_quad_loft_rings",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')",
        ),
        clearance_rules=(
            "Maintain `>= 2.0 mm` radial clearance between inner handguard walls and the free-floating barrel / gas block.",
            "Flush-mate rear handguard cross-section & top rail spine cleanly to Upper Receiver at EXACT `0.0000 mm` outer contact (`compute_flush_split_seam_bounds(parting_gap_m=0.0)`, `<= 0.6 mm` outer step, `<= 0.15 mm` seam/spine gap, global `phase_origin_y` lug pitch continuity) using `1.2–2.0 mm` recessed conical internal end-caps (`recessed_rear_cap_m` / `recessed_seam_caps`) + internal interlocking sleeve/rail spline — ZERO `0.60 mm` daylight air slits, ZERO under-rail T-holes, ZERO outer overhang steps!",
        ),
        anti_pitfalls=(
            "NEVER boolean-cut M-LOK or cooling slots out of a cylinder/box (creates Steiner starburst poles and shredded sliver fans).",
            "NEVER leave `0.3–0.6 mm` outer parting air slits or levitate the top rail above the crown (`z_vis0 = z_base + 0.6 mm`) to dodge B2B/ZF — always tuck the rail base into the crown and recess ONLY the internal end-cap faces!",
            "NEVER widen a handguard `1–2 mm` wider than the mating upper receiver or gap the continuous top Picatinny rail spine across the seam.",
            "NEVER drop asymmetric lower chamfers, countersunk slot lips, or front 45 deg chin bevels, and keep distinct handguard options (e.g. KeyMod vs M-LOK vs K-compact) as selectable modular parts when references show multiple variants.",
        ),
    ),
    "barrel_and_muzzle": WeaponPartPreset(
        part_id="barrel_and_muzzle",
        title="Barrel, Gas Block, Flash Hider, Brake & Suppressor",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_Muzzle",
        material_class="turned_cylinder",
        sharp_deg=36.0,
        reference_reading_rules=(
            "Read `NB3 NORMAL` to identify true cylindrical tubes (`horizontal_cylinder`), tapered step transitions, QD locking collars, and suppressor expansion ribs.",
            "Verify exact flash-hider tine/port count, muzzle-brake baffle chamber count, wrench-flat count, and suppressor weld-rib count on `RGB ZOOM`.",
            "Verify barrel protrusion past the handguard end face (`muzzle_y - handguard_y1`) on canonical side references.",
        ),
        topology_strategy=(
            "Revolve barrels, threaded collars, compensators, and suppressors cleanly with `add_quad_revolve_y(..., segs=tier_segs(), bore_r=...)` so every bore is genuinely hollow with clean inward crown returns.",
            "Cut flash-hider prongs or brake ports using structured segmented ring spans (pure quads, zero Boolean tears) rather than sticking black decals onto solid cylinders.",
            "Keep barrel (`SOCKET_Barrel`) and interchangeable muzzle devices (`SOCKET_Muzzle`: flash hider, brake, suppressor) as separate watertight objects aligned coaxially to the bore centerline.",
        ),
        recommended_primitives=(
            "vflib.weapons.tier_segs",
            "vflib.weapons.add_quad_revolve_y",
            "vflib.weapons.add_quad_revolve_axis",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='turned_cylinder')",
        ),
        clearance_rules=(
            "Use `tier_segs()` (`16` standard / `24` high / `32` ultra) — NEVER hardcode `segs=28` on `high` tier (exceeds `hero_segs=24` detail-consistency limit).",
            "Seat muzzle device rear shoulder cleanly against barrel shoulder datum with zero floating air gap and coaxial bore alignment (`dx = dz = 0.000 mm`).",
        ),
        anti_pitfalls=(
            "NEVER ship solid closed-end barrels or suppressors with no hollow bore return.",
            "NEVER use `sharp_deg >= 38 deg` on revolved barrels (trips `topology-hygiene-audit` smooth-kink check; `turned_cylinder = 36.0 deg` keeps 24-seg rings silky smooth and end-caps crisp).",
            "NEVER hardcode mismatched radial counts between barrel, collar, and suppressor.",
        ),
    ),
    "optic_and_mount": WeaponPartPreset(
        part_id="optic_and_mount",
        title="Optic, Red-Dot, Holographic Sight, LPVO & Riser Mount",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_Optic",
        material_class="cnc_billet",
        sharp_deg=28.0,
        reference_reading_rules=(
            "Read `NB3 NORMAL` to separate cylindrical scope/red-dot main tubes, arched protective hoods (EOTech/holographic), recessed concave flip-up lens caps, and chamfered cantilever/riser legs.",
            "Check `RGB ZOOM` for turret windage/elevation cap placement, battery compartment side, cross-bolt screw heads, and exact height-over-bore (absolute vs lower-1/3 co-witness).",
            "Cross-ref check: record per-reference rail position offsets (`part_offsets`) when an optic is mounted farther forward or rearward across different photos.",
        ),
        topology_strategy=(
            "Keep opaque optic housing (`*_Body`) and transparent coated objective/ocular lenses (`*_Glass`, `sc_role='glass'`) strictly as SEPARATE mesh objects (`glass-separation-audit`).",
            "Phase-lock the Picatinny rail clamp to the nearest rail valley via `compute_midlug_y` + `add_quad_picatinny_clamp(bevel_segs=2)`.",
            "Build open flip-up lens caps with concave multi-station `add_quad_cup_revolve` (real inner cup + lip rim), turrets/knobs with `add_quad_revolve_axis`, and holographic hoods with `add_quad_arch_loft_y`.",
        ),
        recommended_primitives=(
            "vflib.weapons.compute_midlug_y",
            "vflib.weapons.add_quad_picatinny_clamp",
            "vflib.weapons.add_quad_revolve_y",
            "vflib.weapons.add_quad_cup_revolve",
            "vflib.weapons.add_quad_revolve_axis",
            "vflib.weapons.add_quad_arch_loft_y",
        ),
        clearance_rules=(
            "Maintain `>= 1.2 mm` (`optic_hinge_gap_mm`) clearance between flip-cap hinge knuckles / rail-clamp cheeks and the main optic tube or Picatinny lug ends.",
            "Recess `*_Glass` lenses `>= 2.0 mm` inside the objective/ocular hood bezel with zero coplanar overlap against inner tube caps.",
        ),
        anti_pitfalls=(
            "NEVER merge `*_Glass` lens materials onto the opaque optic housing mesh.",
            "NEVER build open flip-up lens caps as flat solid hockey-puck cylinders.",
            "NEVER eyeball optic Y position onto a Picatinny rail without `compute_midlug_y` (causes lug-end Z-fighting).",
        ),
    ),
    "iron_sights_buis": WeaponPartPreset(
        part_id="iron_sights_buis",
        title="Backup Iron Sights (Folded & Deployed BUIS / Fixed Sights)",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_FrontSight",
        material_class="cnc_billet",
        sharp_deg=28.0,
        reference_reading_rules=(
            "Check `RGB ZOOM` to distinguish folded low-profile BUIS vs upright deployed protective ears, aperture ring style, and front-post hood shape.",
            "Confirm front/rear sight rail slots per variant (e.g., compact K handguard shifts `SOCKET_FrontSight` rearward).",
        ),
        topology_strategy=(
            "Seat each sight on a phase-locked `add_quad_picatinny_clamp(bevel_segs=2)` snapped via `compute_midlug_y`.",
            "Construct real open protective sight wings (`add_quad_beveled_strut_yz` / `add_quad_box_bm(bevel_segs=2)`) framing a distinct front sight post or rear peep aperture drum — never solid rectangular blocks.",
            "Provide matching folded and deployed modular variants when references show both states.",
        ),
        recommended_primitives=(
            "vflib.weapons.compute_midlug_y",
            "vflib.weapons.add_quad_picatinny_clamp",
            "vflib.weapons.add_quad_beveled_strut_yz",
            "vflib.weapons.add_quad_revolve_axis",
            "vflib.weapons.add_quad_box_bm",
        ),
        clearance_rules=(
            "Snap clamp recoil lug strictly to `compute_midlug_y` valley center (`0.000 mm` rail-end Z-fighting).",
            "Keep `>= 1.2 mm` gap between hinged sight towers and adjacent optic mounts or charging handles.",
        ),
        anti_pitfalls=(
            "NEVER model deployed iron sights as solid closed vertical blocks without hollow protective wings and a sight post/aperture.",
            "NEVER clip folded rear BUIS into top-mounted charging handles or overhanging scope ocular bells.",
        ),
    ),
    "pistol_grip_and_foregrip": WeaponPartPreset(
        part_id="pistol_grip_and_foregrip",
        title="Ergonomic Pistol Grip, Vertical Foregrip & Angled Foregrip",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_Grip",
        material_class="polymer_molded",
        sharp_deg=37.0,
        reference_reading_rules=(
            "Inspect `NB3 NORMAL` (`vertical_curved_ergonomic`) to capture palm swell, front-strap pinch, backstrap arch, finger-groove pitch, and smooth side-wall rollover.",
            "Measure exact grip rake angle (`15–22 deg`), trigger-reach distance, and bottom heel flare on `RGB ZOOM`.",
            "Distinguish molded polymer texture (stippling/rib panels -> PBR Normal/Roughness shader) from true > 2 mm macro contours (beavertail, finger grooves, flared lip -> real 3D geometry).",
        ),
        topology_strategy=(
            "Loft pistol grips and vertical foregrips using `add_quad_ergonomic_grip(segs=tier_segs(), superellipse_p=2.0, front_pinch=..., rear_swell=...)` with concentric pure-quad strip caps.",
            "Build angled foregrips (AFG) and smooth thumb shelves with multi-station `add_quad_loft_rings` / `add_quad_beveled_strut_yz` + `rounded_profile_ring_2d`.",
            "Use `material_class='polymer_molded'` (`37.0 deg`, strictly `< 38 deg`) + `WEIGHTED_NORMAL` so organic grip curves shade like real injection-molded polymer without hard facet seams.",
        ),
        recommended_primitives=(
            "vflib.weapons.tier_segs",
            "vflib.weapons.add_quad_ergonomic_grip",
            "vflib.weapons.add_quad_loft_rings",
            "vflib.weapons.add_quad_picatinny_clamp",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='polymer_molded')",
        ),
        clearance_rules=(
            "Seat grip tang flush into the lower receiver grip boss (`0.000 mm` air gap) while stepping internal tang surfaces `>= 1.2 mm` clear of outer lower flanks.",
            "Phase-lock rail-mounted foregrips cleanly to the bottom Picatinny rail via `compute_midlug_y`.",
        ),
        anti_pitfalls=(
            "NEVER use boxy `superellipse_p=2.6` squircles or B-Rep Delaunay tessellation on ergonomic grips (creates flat slabs or spiderweb shading kinks).",
            "NEVER model < 1.5 mm stippling dots as 3D micro-cubes glued over the grip surface.",
            "NEVER leave a visible daylight gap between the grip beavertail and the lower receiver tang.",
        ),
    ),
    "magazine_and_ammo": WeaponPartPreset(
        part_id="magazine_and_ammo",
        title="Curved / Straight Magazine, Floorplate & Visible Top Round",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_Magazine",
        material_class="forged_cast",
        sharp_deg=33.0,
        reference_reading_rules=(
            "Measure exact magazine insertion cant, sweep radius (straight vs gentle 9mm curve vs steep 7.62 curve), witness-hole/rib count, and baseplate lip angle strictly on `RGB ZOOM`.",
            "Read `NB3 NORMAL` for corner-chamfer width, stamped side stiffening flutes, and beveled polymer floorplates.",
            "Yaw Guardrail: never misread a thin foreshortened front wall in a yawed side photo as a steep diagonal front chamfer.",
        ),
        topology_strategy=(
            "Loft the magazine body cleanly via `add_quad_curved_magazine` (even-vertex chamfered stations + pure-quad `_strip_cap_quads` floorplate/feed-lip caps — ZERO center poles!).",
            "Add distinct stepped locking floorplate + beveled bottom pad and, when modular/field-strip views apply, a separate revolved brass/FMJ top cartridge (`*_Ammo`) seated cleanly between the feed lips.",
            "Keep upper inserted magazine neck inset cleanly inside the hollow magwell (`>= 0.7 mm` anti-parallel / `>= 1.2 mm` same-facing clearance).",
        ),
        recommended_primitives=(
            "vflib.weapons.add_quad_curved_magazine",
            "vflib.weapons.add_quad_loft_rings",
            "vflib.weapons.add_quad_revolve_y",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')",
        ),
        clearance_rules=(
            "Clear internal magwell walls by `>= 1.2 mm` (`same_facing_min_mm`) along the inserted neck so magazine walls never Z-fight through the magwell sides.",
            "Seat top cartridge cleanly inside feed lips without clipping side lips.",
        ),
        anti_pitfalls=(
            "NEVER cap magazine ends with pole-fan triangles or ngons.",
            "NEVER invent curved sweep on a straight magazine or straight slabs on a curved 9mm/5.56/7.62 magazine.",
            "NEVER hard-merge the magazine into the lower receiver when modular reload/swap is expected.",
        ),
    ),
    "stock_and_brace": WeaponPartPreset(
        part_id="stock_and_brace",
        title="Folding Truss, Telescoping PDW, Carbine Buttstock & Brace",
        applies_to=_LONG_GUN_SUBS,
        socket="SOCKET_Stock",
        material_class="forged_cast",
        sharp_deg=33.0,
        reference_reading_rules=(
            "Read `NB3 NORMAL` carefully to capture rounded saddle/arch cheek rests, cylindrical buffer/PDW guide rods, contoured A-frame struts, and curved shoulder buttpad concavity.",
            "Verify exact stock variant per reference photo (`PDW twin-rail` vs `folding skeleton truss` vs `M4 collapsible` vs `minimalist brace`) in `cross_ref_reconciliation` before modeling.",
            "Verify cheek-rest elevation relative to the bore centerline and overall length-of-pull on `RGB ZOOM`.",
        ),
        topology_strategy=(
            "Build carbine/M4 arched cheek rests with `>= 10` smooth profile points per half-side via `add_quad_arch_loft_y` (NEVER coarse 5-point flat trapezoids!).",
            "Build folding truss / skeleton A-frame struts via `add_quad_beveled_strut_yz(..., corner_segs=2)`, cylindrical buffer/PDW rods via `add_quad_revolve_y(..., segs=tier_segs())`, and curved ribbed rubber shoulder pads via monolithic `add_quad_buttpad_fluted(..., corner_segs=tier_corner_segs())`.",
            "Use `material_class='forged_cast'` (`33.0 deg`) on hybrid metal-clamp + polymer stocks (like PDW twin-rail stocks) to eliminate planar clamp star-shading bleed, and `'polymer_molded'` (`37.0 deg`) / `'rubber_pad'` (`37.5 deg`) on pure molded shells/pads.",
        ),
        recommended_primitives=(
            "vflib.weapons.tier_segs",
            "vflib.weapons.tier_corner_segs",
            "vflib.weapons.add_quad_arch_loft_y",
            "vflib.weapons.add_quad_beveled_strut_yz",
            "vflib.weapons.add_quad_buttpad_fluted",
            "vflib.weapons.add_quad_revolve_y",
        ),
        clearance_rules=(
            "Use `corner_segs=tier_corner_segs()` (`5` on `high` tier -> `24` ring verts, `N_eff=24`) on `add_quad_buttpad_fluted` so curved loops pass `min_n_eff` cleanly on Iteration 1.",
            "Seat rear 1913 clamp / hinge knuckle / buffer castle nut cleanly on `SOCKET_Stock` with `>= 1.2 mm` non-coplanar step clearance from receiver endplate faces.",
        ),
        anti_pitfalls=(
            "NEVER glue rectangular `segments=1` tread cubes onto a curved buttpad (always loft flutes directly via `add_quad_buttpad_fluted`).",
            "NEVER horizontally squish an M4/carbine stock (e.g. `0.80x`) or bolt an oversized rectangular clamp brick onto the rear receiver — build a sleek tapered billet adapter + hex bolts + true-proportion cylindrical buffer tube + full-proportion buttstock!",
            "NEVER model curved carbine/M4 cheek rests as boxy 5-point flat trapezoids.",
            "NEVER apply `polymer_molded` (`37 deg`) globally to a hybrid metal-rail PDW stock with flat machined end-clamps (causes diagonal planar star-shading bleed -> use `forged_cast` `33 deg`).",
        ),
    ),
    "controls_and_hardware": WeaponPartPreset(
        part_id="controls_and_hardware",
        title="Controls: Bolt Catch, Mag Release, Selector, Trigger, Pins & Fences",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_Selector",
        material_class="forged_cast",
        sharp_deg=33.0,
        reference_reading_rules=(
            "Inspect BOTH left AND right macro views (`RGB ZOOM` + `NB3 NORMAL`) — modern firearms often have asymmetric left/right controls (e.g. paddle on left, oval guarded button on right).",
            "Distinguish negative-milled checkering/serration grooves cut INTO a rounded control pad from raised ridges, and note protective oval/stadium fences around magazine-release buttons.",
        ),
        topology_strategy=(
            "Build textured bolt-catch paddles, selector levers, and release buttons with `add_quad_milled_pad_yz` (negative-milled checkering/scallop grooves cut directly into a smooth bijective rounded pad — ZERO glued micro-cubes!).",
            "Build recessed oval/stadium magazine-release protective fences via `add_quad_stadium_collar_yz` (one monolithic hollow ring — NEVER 2 disconnected straight bars!).",
            "Revolve takedown/pivot pins and recessed dimples via `add_quad_revolve_axis`, and sweep curved trigger shoes cleanly via `add_quad_beveled_strut_yz`.",
        ),
        recommended_primitives=(
            "vflib.weapons.add_quad_milled_pad_yz",
            "vflib.weapons.add_quad_stadium_collar_yz",
            "vflib.weapons.add_quad_revolve_axis",
            "vflib.weapons.add_quad_beveled_strut_yz",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='forged_cast')",
        ),
        clearance_rules=(
            "Keep `>= 1.2 mm` (`pocket_reveal_min_mm`) perimeter reveal between every recessed control pad and its surrounding milled receiver pocket wall.",
            "Seat flush-mounted pins and stadium collars `>= 0.5 mm` into receiver flanks (no floating gaps, no coplanar overlap against outer flank skins).",
        ),
        anti_pitfalls=(
            "NEVER glue arrays of tiny un-beveled cubes onto a control pad to fake checkering (causes Z-fighting, tri bloat, and boxy highlights).",
            "NEVER fake a closed oval mag-release guard fence with 2 disconnected horizontal bars.",
            "NEVER omit right-side controls because the primary hero reference only shows the left side.",
        ),
    ),
    "charging_handle_and_internals": WeaponPartPreset(
        part_id="charging_handle_and_internals",
        title="Charging Handle, Bolt Carrier Group (BCG), Recoil Spring & Hammer",
        applies_to=_ALL_FIREARM_SUBS,
        socket="SOCKET_ChargingHandle",
        material_class="cnc_billet",
        sharp_deg=28.0,
        reference_reading_rules=(
            "Check `RGB ZOOM` and `NB3 NORMAL` for charging-handle architecture: rear AR-style T-handle vs side-mounted folding/reciprocating knob vs top-slotted MP5 tube.",
            "Check the open ejection port closeup to match BCG finish (polished/nitrided steel vs phosphate), extractor groove, serial/caliber laser mark flat, and forward-assist serrations if present.",
        ),
        topology_strategy=(
            "Loft sculpted charging-handle T-wings and ergonomic latches using `rounded_profile_ring_2d` + `add_quad_loft_rings` (never razor-edged rectangular bars).",
            "Model a real solid BCG block (`SOCKET_Bolt`) with recessed extractor slot and optional helical recoil guide rod + internal hammer (`CMP9_Internal_Hammer`-style field-strip kit) seated cleanly inside the hollow upper/lower cavity.",
            "Separate `SOCKET_ChargingHandle` and `SOCKET_Bolt` cleanly so reload/blowback/lock-back animations slide along `-Y` with zero mesh deformation.",
        ),
        recommended_primitives=(
            "vflib.weapons.rounded_profile_ring_2d",
            "vflib.weapons.add_quad_loft_rings",
            "vflib.weapons.add_quad_milled_wall_yz",
            "vflib.weapons.add_quad_revolve_y",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')",
        ),
        clearance_rules=(
            "Clear inner upper receiver walls and ejection-port bevel lips by `>= 1.2 mm` (`same_facing_min_mm`) so the BCG face shows crisp parallax depth behind the port bezel with zero Z-fighting.",
            "Clear top-rail rear slots and folded rear BUIS by `>= 1.2 mm` around charging-handle latch wings.",
        ),
        anti_pitfalls=(
            "NEVER leave an empty void or dark flat plane behind a real ejection port.",
            "NEVER let the BCG outer face sit within `<= 1.0 mm` of the upper receiver outer/inner wall (triggers Z-fighting).",
            "NEVER merge the charging handle or BCG into the upper receiver when animated blowback or field-stripping is desired.",
        ),
    ),
    "melee_blade_and_hilt": WeaponPartPreset(
        part_id="melee_blade_and_hilt",
        title="Combat Blade, Bevel Grind, Fuller, Crossguard, Tang & Pommel",
        applies_to=("melee_blade",),
        socket="Core",
        material_class="cnc_billet",
        sharp_deg=28.0,
        reference_reading_rules=(
            "Read `NB3 NORMAL` to distinguish flat-ground vs hollow-ground vs saber-ground blade bevels, fuller channel concavity, distal spine taper, and rounded ergonomic grip scales.",
            "Measure blade-to-handle ratio, spine thickness (`>= 2.5 mm`), clip/tanto/drop-point tip geometry, and guard sweep on `RGB ZOOM`.",
        ),
        topology_strategy=(
            "Author the blade as continuous aligned quad strips running from ricasso to tip (`add_quad_loft_rings` / `add_quad_arch_loft_y`) so the primary bevel grind line and fuller groove sit directly on clean edge loops.",
            "Maintain real `>= 0.5 mm` edge bevel thickness at the cutting edge and converge the tip with clean quads (zero pinched degenerate triangles or Steiner poles).",
            "Separate blade (`cnc_billet` `28 deg`), crossguard/bolster (`forged_cast` `33 deg`), contoured grip scales (`add_quad_ergonomic_grip(superellipse_p=2.0)`, `polymer_molded` `37 deg`), and pommel cap cleanly.",
        ),
        recommended_primitives=(
            "vflib.weapons.add_quad_loft_rings",
            "vflib.weapons.add_quad_arch_loft_y",
            "vflib.weapons.add_quad_ergonomic_grip",
            "vflib.weapons.rounded_profile_ring_2d",
            "vflib.weapons.finalize_quad_weapon_part(..., material_class='cnc_billet')",
        ),
        clearance_rules=(
            "Keep blade spine thickness `>= 2.5 mm` and cutting-edge safety micro-bevel `>= 0.5 mm` (prevents inverted-normal razor artifacts and bake ray misses).",
            "Seat grip scales flush against the full-tang spine with `0.000 mm` air gap and distinct `>= 1.2 mm` chamfer/bolster transitions.",
        ),
        anti_pitfalls=(
            "NEVER collapse cutting edges or blade tips to zero-thickness double-sided planes.",
            "NEVER boolean-cut fullers or serrations across diagonal blade triangles (destroys specular grind highlights).",
            "NEVER leave grip scales as flat un-contoured rectangular slabs.",
        ),
    ),
}

SUBCATEGORY_RECOMMENDED_PARTS: dict[str, tuple[str, ...]] = {
    "smg_pdw": (
        "upper_receiver",
        "lower_receiver",
        "handguard_forend",
        "barrel_and_muzzle",
        "optic_and_mount",
        "iron_sights_buis",
        "pistol_grip_and_foregrip",
        "magazine_and_ammo",
        "stock_and_brace",
        "controls_and_hardware",
        "charging_handle_and_internals",
    ),
    "rifle_carbine": (
        "upper_receiver",
        "lower_receiver",
        "handguard_forend",
        "barrel_and_muzzle",
        "optic_and_mount",
        "iron_sights_buis",
        "pistol_grip_and_foregrip",
        "magazine_and_ammo",
        "stock_and_brace",
        "controls_and_hardware",
        "charging_handle_and_internals",
    ),
    "pistol_handgun": (
        "upper_receiver",
        "lower_receiver",
        "barrel_and_muzzle",
        "optic_and_mount",
        "iron_sights_buis",
        "pistol_grip_and_foregrip",
        "magazine_and_ammo",
        "controls_and_hardware",
        "charging_handle_and_internals",
    ),
    "shotgun_heavy": (
        "upper_receiver",
        "lower_receiver",
        "handguard_forend",
        "barrel_and_muzzle",
        "optic_and_mount",
        "iron_sights_buis",
        "pistol_grip_and_foregrip",
        "magazine_and_ammo",
        "stock_and_brace",
        "controls_and_hardware",
        "charging_handle_and_internals",
    ),
    "melee_blade": (
        "melee_blade_and_hilt",
    ),
}


def get_weapon_part_presets(subcategory: str | None = None) -> dict[str, WeaponPartPreset]:
    """Return ordered weapon part engineering presets for `subcategory` (or all 12 when `None`)."""
    if subcategory is None or not str(subcategory).strip():
        return dict(WEAPON_PART_PRESETS)
    key = str(subcategory).strip().lower().replace("-", "_").replace(" ", "_")
    part_ids = SUBCATEGORY_RECOMMENDED_PARTS.get(key)
    if part_ids is None:
        return dict(WEAPON_PART_PRESETS)
    return {pid: WEAPON_PART_PRESETS[pid] for pid in part_ids if pid in WEAPON_PART_PRESETS}


def build_weapon_brief_presets_payload(subcategory: str | None = None) -> dict[str, Any]:
    """Build compact JSON-serializable weapon part preset metadata for `asset_brief.json`."""
    presets = get_weapon_part_presets(subcategory)
    return {
        "non_copy_paste_rule": NON_COPY_PASTE_DIRECTIVE,
        "subcategory": subcategory or "all",
        "clearance_contract_mm": dict(WEAPON_CLEARANCE_CONTRACT_MM),
        "detail_tier_radial_guide": {k: dict(v) for k, v in DETAIL_TIER_RADIAL_GUIDE.items()},
        "presets": {
            pid: {
                "title": p.title,
                "socket": p.socket,
                "material_class": p.material_class,
                "sharp_deg": p.sharp_deg,
                "recommended_primitives": list(p.recommended_primitives),
                "key_clearance": p.clearance_rules[0] if p.clearance_rules else "",
                "key_anti_pitfall": p.anti_pitfalls[0] if p.anti_pitfalls else "",
            }
            for pid, p in presets.items()
        },
    }


def render_weapon_part_guides_markdown(
    subcategory: str | None = None,
    *,
    compact: bool = False,
) -> str:
    """Render non-copy-paste Weapon Part Engineering Guides in Markdown for briefs, docs, or agent handoffs."""
    presets = get_weapon_part_presets(subcategory)
    sub_label = f"`{subcategory}`" if subcategory else "All Weapon Subcategories"
    clr = WEAPON_CLEARANCE_CONTRACT_MM

    if compact:
        lines = [
            f"   - **[WEAPON PART ENGINEERING GUIDES — {sub_label} (NON-COPY-PASTE PLAYBOOK)]:**",
            f"     - **RULE:** {NON_COPY_PASTE_DIRECTIVE}",
            (
                f"     - **First-Try Anti-ZF Clearance Contract:** same-facing `>= {clr['same_facing_min_mm']} mm`, "
                f"anti-parallel `>= {clr['anti_parallel_min_mm']} mm`, control-pocket reveal `>= {clr['pocket_reveal_min_mm']} mm`, "
                f"rollmark/pictogram flat margin `>= {clr['pictogram_margin_mm']} mm`, FCG/trigger `>= {clr['trigger_fcg_gap_mm']} mm`; "
                "use `vflib.weapons.tier_segs()` / `tier_corner_segs()` and `vflib.core.save_blend_framed(...)`!"
            ),
        ]
        for pid, p in presets.items():
            prims = ", ".join(f"`{fn.split('.')[-1]}`" for fn in p.recommended_primitives[:3])
            lines.append(
                f"     - **`{pid}`** (*{p.title}*, `{p.socket}`, `{p.material_class}` `{p.sharp_deg:g} deg`): "
                f"{p.topology_strategy[0]} Primitives: {prims}. Avoid: {p.anti_pitfalls[0]}"
            )
        lines.append(
            "     - Full 12-part playbook: `plugins/velum-forge/skills/velum-weapons-firearms/references/weapon-part-presets.md`"
        )
        return "\n".join(lines)

    lines = [
        f"## Weapon Part Engineering Presets ({sub_label} — Non-Copy-Paste Guides)",
        "",
        f"> **CRITICAL:** {NON_COPY_PASTE_DIRECTIVE}",
        "",
        "### First-Try Clearance Contract & Tier Radial Budget",
        f"- **Same-facing outer shells/skirts/roofs:** `>= {clr['same_facing_min_mm']} mm` (exceeds `zf_eps = 1.0 mm`)",
        f"- **Anti-parallel inner/overlap seams:** `>= {clr['anti_parallel_min_mm']} mm` (exceeds `anti_eps = 0.5 mm`)",
        f"- **Control pocket reveal / optic hinge gap:** `>= {clr['pocket_reveal_min_mm']} mm` / `>= {clr['optic_hinge_gap_mm']} mm`",
        f"- **Rollmark & Safe/Semi pictogram flat margin:** `>= {clr['pictogram_margin_mm']} mm` (pocket floor inside `GraphicUV` `|x|` threshold)",
        f"- **Trigger / Hammer / BCG internal clearance:** `>= {clr['trigger_fcg_gap_mm']} mm`",
        "- **Tier-Bound Radial Segments:** Always call `vflib.weapons.tier_segs()` and `tier_corner_segs()` (`low=8/1`, `standard=16/3`, `high=24/5`, `ultra=32/7`).",
        "",
    ]
    for pid, p in presets.items():
        lines.extend([
            f"### `{pid}` — {p.title}",
            f"- **Socket:** `{p.socket}` | **Material Class:** `{p.material_class}` (`{p.sharp_deg:g} deg`) | **Subcategories:** {', '.join(f'`{s}`' for s in p.applies_to)}",
            "- **Reference Reading (`RGB ZOOM` vs `NB3 NORMAL`):**",
            *(f"  - {r}" for r in p.reference_reading_rules),
            "- **Pure-Quad Topology Strategy:**",
            *(f"  - {t}" for t in p.topology_strategy),
            f"- **Recommended `vflib.weapons` Primitives:** {', '.join(f'`{fn}`' for fn in p.recommended_primitives)}",
            "- **Clearance Rules:**",
            *(f"  - {c}" for c in p.clearance_rules),
            "- **Anti-Pitfalls (NEVER Repeat):**",
            *(f"  - {a}" for a in p.anti_pitfalls),
            "",
        ])
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "DETAIL_TIER_RADIAL_GUIDE",
    "NON_COPY_PASTE_DIRECTIVE",
    "SUBCATEGORY_RECOMMENDED_PARTS",
    "WEAPON_CLEARANCE_CONTRACT_MM",
    "WEAPON_PART_PRESETS",
    "WeaponPartPreset",
    "build_weapon_brief_presets_payload",
    "get_weapon_part_presets",
    "render_weapon_part_guides_markdown",
]
