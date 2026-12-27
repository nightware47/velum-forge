# Velum Forge v3.0 / v3.1 API Signature Quick-Reference

Machine-verified exact signatures for the Velum Forge v3.0 & v3.1 Python engine (`engine/blender/vflib`).
Always check these exact parameter names and argument types before writing builders or bake scripts — zero trial-and-error `TypeError` runs!

---

## 1. First-Try Workflow Order (3-5 Iteration Discipline)

1. **Stage 0 (Before writing geometry):** Run `vforge analyze-ref <dir> --kind <kind> --include-depth` + `vforge brief <dir>`.
   - For Roblox UGC hats/hair/helmets, call `ugc.get_roblox_head_envelope(scale_mode)` FIRST to lock exact inner sweatband radii and `visor_tip_min_z_m` (`0%` eye occlusion on Classic + Rthro from Iteration 1!).
2. **Iter 1 (Blockout + Instant Fit/QA Gate):** Run BOTH `vforge qa <script> --fast` AND `vforge verify-ref <script> --fast` on Iter 1! Never spend 10 iterations tuning curves on an oversized or colliding blockout.
3. **Iter 2-3 (3D Shape & Zone Refinement):** Fix any silhouette / normal / depth / QA culprit zones surfaced directly with `[zone=... @ (x,y,z)mm]` tags.
4. **Iter 4 (Materials & Patterns):** Run `vforge calibrate-materials` (on single-material multi-zone UGC atlases, read the per-zone target hex/roughness recommendations directly into `vflib.pbr_patterns`), then run full `vforge qa` (`0E/0W`).
5. **Stage 5-6 (Single Clean Bake & Export):** Resolve `bake.resolve_bake_context`, position showcase cameras via `refs.place_camera_from_pose` (never hand-roll azimuth/roll trig!), bake once via `vforge bake`, and verify via `vforge verify-export`.

---

## 2. Reference Cameras & 3D Guide (`vflib.refs`)

```python
refs.load_references(asset_dir: str, *, subject_objects=None, show_ortho_grid=None)
# Automatically excludes vf_no_export / vf_ignore_qa / *_ref rigs & cages and applies `roll_deg` from asset_spec.json!

refs.add_perspective_ref_camera(
    name: str, image_path: str = "", *,
    location, target, lens_mm: float = 35.0, roll_deg: float = 0.0,
    view_label: str = "perspective", alpha: float = 0.35, col=None,
)

refs.place_camera_from_pose(
    cam_ob, subject_objects=None, *,
    lo=None, hi=None,
    lens_mm: float = 50.0, azimuth_deg: float = 35.0,
    elevation_deg: float = 16.0, roll_deg: float = 0.0,
    distance_scale: float = 1.15, res_x=None, res_y=None,
    target_override=None, dist_override=None,
) -> dict  # Exact ref_audit.py pose math (+sin(az) -> +X, +cos(az) -> +Y, +roll around +Z)

refs.load_depth_normal_guide(asset_dir: str, ref_index: int = 0) -> dict
refs.spawn_3d_guide_cage_from_depth_normal(asset_dir, *, ref_indices=None, target_bbox=None, grid_res=64, build_visual_hull=True, ...)
```

---

## 3. Roblox UGC Fit Envelope & Sightlines (`vflib.ugc`)

```python
# Pure-Python safe (works outside Blender too):
env = ugc.get_roblox_head_envelope(scale_mode="classic", rig_path=None)
# Returns: head_rings_m, eye_band_m, eye_bands_all_m, recommended_hat_fit_m:
#   {"z_rim_recommended_m", "min_inner_rx_m", "min_inner_ry_m", "visor_tip_min_z_m", "max_bounds_studs"}
r_head = ugc.interpolate_head_radius_m(envelope, z_m=-0.024)

ugc.spawn_roblox_block_rig(rig_path=None, collection_name="VF_UGC_Dummy_ref", *, mount_attachment_name="HatAttachment", mount_attachment_loc=(0.0, 0.0, 0.0))
ugc.spawn_ugc_bounds_cage(ugc_type: str, scale="normal", collection_name="VF_UGC_Dummy_ref", *, attachment_loc=(0.0, 0.0, 0.0), attachment_name=None)
ugc.audit_ugc_eye_sightlines(acc_bvh, att_mw, *, ugc_type="hat", scale_mode="normal", allow_eye_occlusion=False, ...)
```

---

## 4. Coupled-Loop Dynamic Density (`vflib.detail`)

```python
detail.ComponentBudgetSpec(
    name: str, role: str = "hero_hardware", count: int = 1,
    curvature: float = 0.75, silhouette_weight: float = 1.0,
    min_segs: int | None = None, max_segs: int | None = None,
    segs_mult: int | None = None, ref_segs: int = 24, ref_tris: float | None = None,
    scaling_exp: float | None = None, bevel_segs: int | None = None, rings: int | None = None,
    coupled_to: str | None = None, coupling_ratio: float = 1.0,
    coupling_mode: str = "proportional",  # "proportional" | "exact" | "even_divisor"
    coupling_fixed_extra_segs: int = 0,
)

# NOTE: Function is `resolve_component_segs` (NOT `get_component_segs`!)
segs = detail.resolve_component_segs(name_or_role="primary_shell", *, default=None, plan=None)

result = detail.solve_density_plan_closed_loop(
    build_fn, components, *,
    asset_dir=None, base_tier=None, max_tris=None, ref_curved_frac=None,
    profile="", genre=None, target_util_band=(0.82, 0.95), hard_util_cap=0.97, max_iters=3,
)
```

---

## 5. QA-Safe Conformed Primitives & Semantic Zones (`vflib.quadflow`)

```python
quadflow.cap_ring_coons_quad(
    bm, ring_verts, *,
    frame=None, height_fn=None, dome_h=0.0, dome_profile="parabolic",
    mid_ring_scale=0.58, relax_iters=3, flip_winding=False,
    uv_lay=None, uv_box=(0.02, 0.02, 0.98, 0.98), planar_uv_fn=None,
    mat_idx=0, smooth=True, zone_name=None, zone_meta=None,
)

quadflow.bridge_2to1_ring(
    bm, ring_2n, ring_n, *,
    auto_align_phase=True, flip_winding=False,
    uv_lay=None, uv_box=(0.02, 0.02, 0.98, 0.98), uv_fn=None,
    v_2n=0.04, v_n=0.96, mat_idx=0, smooth=True, zone_name=None, zone_meta=None,
)

quadflow.extrude_welded_rim_flange_bmesh(
    bm, top_root_verts, bot_root_verts, eval_flange_pt_fn, *,
    u_coords=None, s_stations=(0.42, 0.85, 1.0),
    corner_mode="crescent_quad", corner_fracs=(0.28, 0.56, 0.80),
    delete_mouth_faces=True, split_warped_quads=True,
    top_uv_box=(0.02, 0.02, 0.98, 0.98), under_uv_box=None,
    mat_top=0, mat_under=None, mat_lip=None, uv_lay=None,
    subpart_role="primary_host", zone_name=None, zone_meta=None,
)

quadflow.add_conformed_domed_disc_bmesh(
    bm, *, center, axis_u, axis_v, axis_n, radius,
    rim_thick=0.0024, dome_h=0.0018, segs=24, oval_v_scale=1.0,
    bevel=None, dome_profile="parabolic", back_step_2to1="auto", pure_quad=False,
    host_bvh=None, tuck_depth_m=0.0009, conform_to_host=True,
    front_uv_box=(0.02, 0.02, 0.98, 0.98), back_uv_box=None,
    mat_front=0, mat_rim=None, mat_back=None, uv_lay=None,
    subpart_role="fastened_hardware", zone_name=None, zone_meta=None,
)

quadflow.sample_host_loop_strap_stations(
    host_ring_pts, host_normals, start_idx, end_idx, *,
    width_fn, thickness_fn, z_center_fn=None, tilt_fn=0.0,
    binormal_hint=(0.0, 0.0, 1.0), wrap=True,
)

quadflow.add_conformed_strap_bmesh(
    bm, stations, *,
    profile_mode="beveled_6v", tuck_depth_m=0.0006, host_bvh=None,
    max_host_wall_frac=0.35, min_inner_clearance_m=0.0012,
    end_tabs=None, closed=False, uv_box=(0.02, 0.02, 0.98, 0.98),
    mat_idx=0, uv_lay=None, smooth_front=True,
    subpart_role="tucked_trim", zone_name=None, zone_meta=None,
)

# NOTE: Parameter is `tuck_into_band_m` (NOT `tuck_into_band`!)
quadflow.add_wrap_around_keeper_bmesh(
    bm, center, tangent, normal, binormal, strap_width, strap_thickness, *,
    band_bvh=None, wall_thick=0.0018, axial_len=0.0085, bevel=0.00065,
    corner_segs=3, strap_clearance=0.00025, tuck_into_band_m=0.0009,
    mat_idx=0, uv_lay=None, uv_box=None, smooth=True,
)

quadflow.tag_faces_zone(bm, faces, zone_name, zone_meta=None, *, overwrite=True) -> int
quadflow.apply_zone_metadata(ob, zone_meta=None) -> dict[int, str]
```

---

## 6. Hero UV Packer, Physical mm Patterns & BakeContext (`vflib.uv`, `vflib.pbr_patterns`, `vflib.bake`)

```python
# Hero UV packing:
uv.UVZoneSpec(
    name: str, physical_area_m2: float, importance: float = 1.0,
    min_px_per_mm: float = 0.0, upright: bool = True,
    aspect_lock: float | None = None, max_aspect_distortion: float = 1.15, group: str = "baked",
)
packed = uv.pack_hero_weighted_atlas(zones, *, res=1024, gutter_px=6, outer_margin_uv=0.002, target_utilization=0.65, isolation_strict=False)
uv.apply_packed_atlas_to_meshes(objs, packed, *, zone_resolver=None, preserve_existing_uv_layout=True, uv_name="UVMap", clamp_margin=0.001)

# Physical mm PBR patterns (NOTE: `weave_pitch_mm`, NOT `wale_pitch_mm`!):
pbr_patterns.woven_twill_serge(width_mm, height_mm, px_per_mm, *, base_hex="#0B0E17", weave_pitch_mm=0.65, twill_ratio=(2, 2), wale_angle_deg=60.0, nap_mm=0.35, relief_mm=0.06, roughness=0.92, ...)
pbr_patterns.woven_ribbed_mohair(width_mm, height_mm, px_per_mm, *, base_hex="#1C1714", rib_pitch_mm=1.8, cord_aspect=2.2, relief_mm=0.35, roughness=0.88, ...)
pbr_patterns.woven_bullion_braid(width_mm, height_mm, px_per_mm, *, base_hex="#D6A035", bg_hex="#14110F", vellum_ribs=6, stitch_pitch_mm=2.8, sawtooth_depth_frac=0.15, relief_mm=0.45, roughness=0.58, metallic=0.06, ...)
pbr_patterns.leather_patent_bound_welt(width_mm, height_mm, px_per_mm, *, base_hex="#090B0E", welt_width_mm=4.0, stitch_pitch_mm=3.2, stitch_offset_mm=2.4, stitch_relief_mm=0.16, roughness_field=0.055, roughness_stitch=0.42, max_tilt_deg=14.0, ...)
pbr_patterns.quilted_satin_liner(width_mm, height_mm, px_per_mm, *, base_hex="#0C1226", diamond_pitch_mm=18.0, stitch_pitch_mm=2.4, puff_mm=1.2, roughness=0.44, ...)
pbr_patterns.metal_die_struck_relief(relief_mask_01, width_mm, height_mm, px_per_mm, *, base_hex="#EEDBA4", crevice_hex="#5E4316", relief_depth_mm=0.65, bevel_mm=0.25, roughness_field=0.03, roughness_crevice=0.38, metallic=0.99, cavity_darkening=0.78, ...)

# Unified BakeContext & UV hygiene (NOTE: `objs` is a LIST, kwarg is `weld_dist`, NOT `reweld_dist`!):
ctx = bake.resolve_bake_context(asset_dir, *, builder_module=None, argv=None, ref_index=None, env=None)
bake.bake_pbr_set(objs, out_dir, prefix, *, res=2048, samples=64, isolate_for_ao=True, cooldown_s=1.0, shared_non_color=None)
bake.reweld_and_clamp_uvs(objs, margin=0.001, weld_dist=1e-6)
bake.build_bake_report(ctx, *, textures=None, lods=None, variants=None, export=None, calibration=None, extra=None, out_path=None)
```

---

## 7. v3.1 Weapons Engine Primitives (`vflib.weapons` — 0E/0W High-Detail Craft)

```python
# Perforated octagonal handguard (0E/0W with keymod/mlok, front_chin_cutback, slot_countersink, lower_vents, bottom_slots & upper_crown_xz mating):
weapons.add_perforated_octagonal_handguard(
    bm, y0: float, y1: float, z_center: float, *,
    w_half: float = 0.0205, h_half: float = 0.0235, chamfer: float = 0.0085,
    lower_chamfer: float | None = None, wall_t: float = 0.0032,
    n_slots: int = 4, slot_len: float = 0.024, slot_countersink: float = 0.0,
    front_chin_cutback: float = 0.0, slot_corner_radius: float = 0.0,
    slot_corner_segs: int = 3, slot_style: str = "rect_rounded",  # "rect_rounded" | "mlok" | "keymod"
    dissolve_flat_loops: bool = True, use_concentric_bay_grid: bool = True,
    even_wall_offset: bool = True, coplanar_end_rims: bool = True,
    lower_vents: bool = False, lower_slot_count: int | None = None,
    lower_slot_style: str = "rect_rounded",  # "rect_rounded" | "mlok" | "slanted_vent" | "keymod"
    lower_slot_len: float | None = None, lower_slot_h: float = 0.0064,
    lower_slot_countersink: float | None = None, bottom_slots: bool = False,
    upper_crown_xz: Sequence[tuple[float, float]] | None = None,
    chin_fold_z: float | None = None,
) -> None

# Monolithic sculpted upper shell (0E/0W with sealed/bored recessed bulkheads, chevron_band, left_pockets, stepped-bezel ejection port):
weapons.add_quad_sculpted_milled_shell_y(
    bm, y_bounds: tuple[float, float], *,
    upper_crown_xz: Sequence[tuple[float, float]],
    side_z_bounds: tuple[float, float],
    lower_skirt_xz: Sequence[tuple[float, float]],
    x_inner: float, inner_crown_xz: Sequence[tuple[float, float]] | None = None,
    left_pockets: Sequence[dict[str, Any]] = (), right_pockets: Sequence[dict[str, Any]] = (),
    u_extra: Sequence[float] = (), v_extra: Sequence[float] = (),
    close_rear: bool = True, close_front: bool = True,
    front_parting_chamfer: float = 0.0, recessed_front_cap_m: float = 0.0,
    recessed_rear_cap_m: float = 0.0, local_loop_termination: bool = True,
    dissolve_flat_loops: bool = True, preserve_bay_loops: bool = True,
    max_quad_aspect: float = 8.0, seal_front_bulkhead: bool = False,
    seal_rear_bulkhead: bool = False, front_bore_r: float = 0.0,
) -> tuple[list[float], list[float]]

# Single-island sculpted billet lower receiver + flared magwell + integral curved trigger guard + recessed pockets + takedown bosses:
weapons.add_quad_monolithic_lower_chassis(
    bm, y_bounds: tuple[float, float] = (0.001, 0.196), z_top: float = -0.0195, *,
    w_half: float = 0.017, body_height: float = 0.0307, wall_t: float = 0.0034,
    magwell_y_bounds: tuple[float, float] | None = None, magwell_drop: float = 0.031,
    magwell_wall_t: float = 0.0028, magwell_cant_deg: float = 6.8, magwell_flare: float = 0.0008,
    trigger_slot_y_bounds: tuple[float, float] | None = None, trigger_slot_half_x: float = 0.004,
    trigger_guard_drop: float = 0.028, trigger_guard_thick: float = 0.0046,
    include_trigger_guard: bool = True, beavertail_rise: float = 0.0104,
    beavertail_len: float = 0.023, rear_cheek_bevel: float = 0.002,
    front_nose_len: float = 0.0095, front_nose_chamfer: float = 0.003,
    side_pocket_depth: float = 0.0014, include_side_pockets: bool = True,
    include_mag_release_fence: bool = True, include_takedown_bosses: bool = True,
    takedown_boss_r: float = 0.0028, takedown_boss_segs: int = 8,
) -> dict[str, Any]

# Pure-quad ribbed/slotted carbine stock body + 4-notch spanner castle nut collar:
weapons.add_quad_ribbed_stock_body(
    bm, y_rear: float = -0.185, y_front: float = -0.045, z_center: float = 0.0065, *,
    cheek_rx: float = 0.0205, cheek_rz: float = 0.0232, heel_drop: float = 0.095,
    pillar_len: float = 0.031, arch_segs: int = 16, n_mid_webs: int = 2,
    include_top_slots: bool = True, include_side_slots: bool = True,
    include_gusset_vents: bool = True, include_a_frame_strut: bool = True,
    include_latch_lever: bool = True, include_qd_socket: bool = True,
    qd_socket_depth: float = 0.0036,
) -> dict[str, Any]

weapons.add_quad_castle_nut_collar(
    bm, y_front: float = -0.03, z_center: float = 0.0065, *,
    tube_radius: float = 0.0146, collar_radius: float = 0.0168, collar_len: float = 0.0065,
    n_notches: int = 4, notch_depth: float = 0.0014, segs: int = 24,
    include_buffer_tube: bool = False, buffer_tube_len: float = 0.13,
    include_index_rib: bool = True, include_end_plate: bool = False,
    end_plate_thick: float = 0.0035, include_clamp_bolts: bool = False,
    bolt_offset_x: float = 0.0185, bolt_radius: float = 0.0036, bolt_segs: int = 16,
) -> dict[str, Any]

# Ergonomic grip (with optional pure-quad 3D finger/strap grooves), thin struts, chevrons, milled pads & ambi safety:
weapons.add_quad_ergonomic_grip(
    bm, rings_spec: Sequence[tuple[float, float, float, float, float]], *,
    segs: int = 24, superellipse_p: float = 2.0, front_pinch: float = 1.0, rear_swell: float = 1.0,
    cap_top: bool = True, cap_bottom: bool = True, side_dent_depth: float = 0.0026,
    side_dent_z_frac: tuple[float, float] = (0.1, 0.38), side_dent_y_center: float = 0.12,
    side_dent_y_sigma: float = 0.48, palm_swell_depth: float = 0.0014,
    palm_swell_z_frac: tuple[float, float] = (0.42, 0.84),
    finger_grooves: int = 0, groove_depth: float = 0.0008,
    groove_z_frac: tuple[float, float] = (0.35, 0.88), groove_strap: str = "both",
) -> None

weapons.add_quad_beveled_strut_yz(
    bm, path_yz: Sequence[tuple[float, float]], *,
    half_x: float, half_thick: float, chamfer_x: float = 0.002, chamfer_t: float = 0.002,
    corner_segs: int = 2, closed: bool = False,
) -> list[list[Any]]  # Quad-split thin end-caps pass AR <= 8.0 down to half_thick=0.0020

weapons.add_quad_recessed_chevron_grooves_yz(
    bm, y_centers: Sequence[float], z_bot: float, z_kink: float, z_top: float, x_out: float, x_in: float, *,
    groove_w: float = 0.0032, depth: float = 0.0016, kink_dy: float = -0.0052,
    lip_chamfer: float = 0.00035, y_span: tuple[float, float] | None = None, z_span: tuple[float, float] | None = None,
) -> None

weapons.add_quad_milled_pad_yz(
    bm, y_ctr: float, z_ctr: float, len_y: float, len_z: float, r_corner: float, x_base: float, x_top: float, *,
    grooves_u: Sequence[float] = (), grooves_v: Sequence[float] = (),
    groove_w: float = 0.0011, groove_d: float = 0.001, bevel_edge: float = 0.00045,
) -> None

weapons.add_quad_safety_selector(
    bm, *, host_half_w: float = 0.017, shaft_radius: float = 0.00475,
    flange_radius: float = 0.0067, flange_thick: float = 0.0016, wall_clearance: float = 0.0005,
    fwd_pointer_len: float = 0.008, rear_paddle_len: float = 0.0135,
    right_paddle_len: float | None = None, wing_protrusion: float = 0.0055,
    n_serrations: int = 4, shaft_segs: int = 16, pivot_offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> None

# Pivot-safe control finalization (prevents world-coord double-offset & sets vf_movable=True):
weapons.center_bmesh_to_pivot(bm, pivot_world: Sequence[float]) -> tuple[float, float, float]
weapons.finalize_quad_weapon_part(
    bm, name: str, col: Any, mat: Any | None = None, *,
    sharp_deg: float | None = None, material_class: str | None = None,
    weighted_normal: bool = True, weld_dist: float = 1e-05, asset_set: str = "",
    surface_type: str = "auto", pivot_world: Sequence[float] | None = None,
    center_verts_to_pivot: bool = False,
) -> Any
weapons.finalize_pivoted_weapon_control(
    bm, name: str, col: Any, pivot_world: Sequence[float], mat: Any | None = None, *,
    sharp_deg: float | None = None, material_class: str | None = "cnc_billet",
    weighted_normal: bool = True, weld_dist: float = 1e-05, asset_set: str = "",
    surface_type: str = "rigid_hard_surface", movable: bool = True,
) -> Any
```

---

## 8. v3.1 Architecture & Commercial Retail/Hospitality Primitives (`vflib.arch`, `vflib.quadflow` / `vflib.props`)

> **ZERO-VOXELIZATION RULE:** NEVER use `arch._emit_cell_grid_bmesh` on curved/angled facades, canopies, signage, acoustic panels, or interior furniture/fixtures (`arch-anti-voxel-audit` hard-fails Mode A voxelized fixtures and Mode B stair-stepped quantized slabs!). Use these `0E/0W`-verified v3.1 quad-flow primitives instead:

```python
# Curved/stepped parapets, bullnose/Art-Deco canopies & fluted columns (`vflib.arch`):
arch.add_curved_parapet_facade_bmesh(
    bm, path_pts, *, z_bot: float = 3.8, z_top: float = 6.2, thickness: float = 0.28,
    wall_embed: float = 0.008, z_top_fn=None, stepped_crown=None,
    pergola_bays: int = 0, pergola_pier_w: float = 0.42, pergola_beam_h: float = 0.38,
    pergola_z_sill: float | None = None, cornice_proj: float = 0.0, cornice_h: float = 0.14,
    top_bevel: float = 0.014, closed_path: bool | None = None, miter_limit: float = 4.0,
    mat_main: int = 0, mat_trim: int = 1, mat_top: int | None = None, max_quad_aspect: float = 7.5,
) -> dict[str, Any]

arch.add_curved_parapet_facade(
    col, path_pts, name: str = "Curved_Parapet_Facade", *,
    mats=None, detail_tier=None, asset_set: str = "architecture_trim", sharp_angle: float = 35.0, **kwargs,
) -> bpy.types.Object

arch.add_swept_canopy_marquee_bmesh(
    bm, path_pts, *, z_bot: float = 3.5, height: float = 0.42, projection: float = 1.15,
    wall_embed: float = 0.024, profile_style: str = "bullnose",  # "bullnose" | "fluted_deco" | "eyebrow" | "marquee"
    flute_count: int = 4, bullnose_segs: int | None = None, recess_depth: float = 0.035,
    closed_path: bool | None = None, miter_limit: float = 4.0,
    mat_fascia: int = 0, mat_soffit: int = 1, mat_roof: int = 2, mat_accent: int | None = None,
    detail_tier=None, max_quad_aspect: float = 7.5,
) -> dict[str, Any]

arch.add_swept_canopy_marquee(
    col, path_pts, name: str = "Canopy_Marquee", *,
    mats=None, detail_tier=None, asset_set: str = "architecture_trim", sharp_angle: float = 35.0, **kwargs,
) -> bpy.types.Object

arch.add_fluted_column_wrap_bmesh(
    bm, center_xy: tuple[float, float], *, z_bot: float = 0.0, z_top: float = 3.8,
    radius: float = 0.2, style: str = "fluted_round",  # "fluted_round" | "stepped_pier"
    flute_count: int = 12, flute_depth: float = 0.011,
    base_h: float = 0.24, base_proj: float = 0.042, capital_h: float = 0.2, capital_proj: float = 0.042,
    top_embed: float = 0.008, yaw_rad: float = 0.0, width_x: float | None = None, depth_y: float | None = None,
    mat_shaft: int = 0, mat_trim: int = 1, detail_tier=None,
) -> dict[str, Any]

arch.add_fluted_column_wrap(
    col, center_xy: tuple[float, float], name: str = "Fluted_Column", *,
    mats=None, detail_tier=None, asset_set: str = "architecture_trim", sharp_angle: float = 35.0, **kwargs,
) -> bpy.types.Object

# Clean-topology slab extrusion (concentric 2:1 collars + quad pairing):
fp.extrude_slab(bm, z0: float, z1: float, *, inset: float = 0.0, mat_top: int = 0, mat_bot: int = 0, mat_side: int = 0, uv_scale: float = 0.25, clean_topology: bool = True)

# Sculpted commercial retail & hospitality fixtures (importable from BOTH `vflib.quadflow.*` and `vflib.props.*`):
quadflow.add_curved_reception_counter(
    bm, center, width=2.4, *, depth=0.78, height=1.06, facing_axis="+Y", yaw_rad=None,
    fluted=True, n_flutes=None, transaction_ledge=True,
    mat_body=0, mat_top=1, mat_plinth=2, mat_accent=3, detail_tier=None,
)
quadflow.add_recessed_display_bay(
    bm, center, width=1.6, height=2.4, *, depth=0.42, n_shelves=4, arch_top=True,
    shelf_thickness=0.032, plinth_h=0.38, frame_w=0.11, facing_axis="+Y", yaw_rad=None,
    mat_frame=0, mat_back=1, mat_shelf=2, mat_accent=3, detail_tier=None,
)
quadflow.spawn_recessed_display_bay(
    name, col, center, *, width=1.6, height=2.4, depth=0.42, n_shelves=4, arch_top=True,
    plinth_h=0.38, frame_w=0.11, facing_axis="+Y", yaw_rad=None, mats=None,
    backlit=True, detail_tier=None, asset_set="interior_furniture",
)
quadflow.add_sculpted_apparel_rack(
    bm, center, width=1.4, height=1.55, *, depth=0.52, style="arched",
    include_mid_bar=False, include_shelf=True, n_hangers=5, facing_axis="+Y", yaw_rad=None,
    mat_metal=0, mat_base=1, mat_wood=2, detail_tier=None,
)
quadflow.add_sculpted_display_pedestal(
    bm, center, *, width=1.1, depth=0.72, height=0.86, shape="pill", tiers=2, fluted=True,
    facing_axis="+Y", yaw_rad=None, mat_body=0, mat_top=1, mat_plinth=2, mat_accent=3, detail_tier=None,
)
quadflow.add_acoustic_slat_panel(
    bm, center, width=1.2, height=2.6, *, depth=0.044, slat_w=0.034, slat_gap=0.022,
    backing_t=0.014, border_frame=True, facing_axis="+Y", yaw_rad=None,
    mat_slat=0, mat_felt=1, mat_frame=2, detail_tier=None,
)
quadflow.add_beveled_signage_plaque(
    bm, center, width=0.9, height=0.45, *, thickness=0.026, shape="rounded_rect",
    corner_radius=0.042, bevel=0.006, standoffs=True, standoff_len=0.022,
    facing_axis="+Y", yaw_rad=None, mat_front=0, mat_frame=1, mat_standoff=2,
    uv_rect=(0.01, 0.01, 0.99, 0.99), detail_tier=None,
)
quadflow.build_beveled_signage_plaque(
    col, name, center, *, width=0.9, height=0.45, thickness=0.026, shape="rounded_rect",
    corner_radius=0.042, bevel=0.006, standoffs=True, standoff_len=0.022,
    text="", text_size=None, text_extrude=0.01, text_bevel=0.0,
    facing_axis="+Y", yaw_rad=None, mats=None, detail_tier=None, asset_set="signage",
)
```

---

## 9. v3.1 Craft Audits & Non-Silent Local Crease Fallback (`vflib.integrity`, `vflib.ref_audit`)

```python
# Anti-detail-stripping hard QA gates (wired into qa_check.py):
integrity.audit_weapon_craft_detail(
    objs, *, asset_kind: str | None = None, subcategory: str | None = None,
    detail_tier: str = "standard", min_receiver_faces: int = 220, min_handguard_faces: int = 220,
) -> dict[str, list[str]]  # `weapon-craft-detail-audit` (opt-out: vf_allow_simple_hull=True)

integrity.audit_arch_anti_voxel(
    objs, *, is_building_scene: bool = False, detail_tier: str = "standard",
    min_voxel_faces: int = 64, min_stair_corners: int = 10,
) -> list[str]  # `arch-anti-voxel-audit` (opt-out: vf_allow_orthogonal_grid=True)

# Non-silent 3D normal/crease fallback when NB3 *_normal_nb.* is unavailable (HTTP 503):
ref_audit.compute_local_crease_normal_fallback_metrics(
    ref_img: Any, model_normal_rgba: Any, *,
    ref_mask: np.ndarray | None = None, ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0), kind: str = "prop",
    facing_right: bool | None = None, return_arrays: bool = False,
) -> dict[str, Any]

ref_audit.compose_local_crease_normal_fallback_sheet(
    ref_img: Any, model_normal_rgba: Any, fallback_metrics: dict[str, Any], *,
    ref_mask: np.ndarray | None = None, ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0),
    title: str = "3D LOCAL CREASE & RELIEF FALLBACK (NB3 NORMAL UNAVAILABLE)",
) -> Any
```

---

## 10. v3.1 Interior Host-Shell Topology, Curved Sweeps, Thin Architectural Glass & Retexture Safety (`vflib.arch`, `vflib.quadflow`, `vflib.mats`, `vflib.integrity`, `vflib.retexture`)

```python
# In-place retexture strict alias wiring & headless render collection isolation (`vflib.retexture`):
retexture.wire_substance_pbr_material(
    ob, mat_name: str, tex_paths: Mapping[str, str | Path], *,
    disp_scale: float = 0.055, disp_midlevel: float = 0.50, normal_strength: float = 1.0,
    connect_displacement: bool = False, drop_aux_uvs: tuple[str, ...] = ("GraphicUV",),
    strict: bool = True,  # Accepts BaseColor/ColorMap/color/albedo, Metallic/MetalnessMap/metalness, etc.; raises ValueError if 0 linked!
) -> bpy.types.Material

with retexture.isolate_collection_for_render(target_col_or_name, *, scene=None) as info:
    # Un-excludes ONLY target collection chain + descendants; sets hide_render=True on sibling/backup collections; restores 100% on exit!
    ...

# TIR-free double-sided thin architectural glass (`vflib.mats` — symmetric LayerWeight Facing, NEVER Fresnel!):
mats.build_architectural_glass_material(
    name: str, *,
    tint=(0.86, 0.93, 0.96, 1.0), min_reflect: float = 0.05, max_reflect: float = 0.30,
    blend: float = 0.22, roughness: float = 0.015, shadow_bypass: bool = True,
) -> bpy.types.Material

# Curved/conical host-shell radial envelope survey, circular profile sweeps & 3D fluted tambour (`vflib.arch`):
arch.survey_cylindrical_shell_envelope(
    ob, z_min: float, z_max: float, *,
    z_step: float = 0.25, center_xy: tuple[float, float] = (0.0, 0.0),
    spike_margin_m: float = 0.020, outer_margin_m: float = 0.015,
    angle_samples: int = 360, r_start: float = 0.05, r_max: float | None = None,
) -> dict[str, Any]  # slices (r_in/r_out, r_safe_hide_inner_spikes, r_safe_max_no_exterior_poke), slope_knees, meridian_rib_peaks

arch.add_swept_profile_arc_bmesh(
    bm, profile_rz: Sequence[tuple[float, float]], ang_start: float, ang_end: float, segs: int, *,
    center_xy: tuple[float, float] = (0.0, 0.0), mat_idx: int = 0, mat_per_seg=None,
    cap_ends: bool = True, closed: bool = False, smooth: bool = True, weld_dist: float = 1e-5,
) -> list[BMFace]

arch.add_fluted_tambour_arc_bmesh(
    bm, r_base: float, z0: float, z1: float, ang_start: float, ang_end: float, flute_count: int, *,
    flute_depth: float = 0.014, center_xy: tuple[float, float] = (0.0, 0.0),
    wall_thick: float = 0.04, mat_idx: int = 0, cap_ends: bool = True,
    flute_style: str = "half_round", segs_per_flute: int = 4, outward: bool = True,
) -> list[BMFace]

# High-poly molded shell dining chair & curved-back swivel barstool (`vflib.quadflow`):
quadflow.add_molded_shell_chair_bmesh(
    bm, center=(0.0, 0.0, 0.0), *,
    rot_z: float = 0.0, seat_h: float = 0.46, shell_r: float = 0.256, shell_t: float = 0.016,
    back_h: float = 0.38, mat_wood: int = 0, mat_uph: int = 1, mat_leg: int = 2,
    mat_ferrule: int = 3, segs: int = 20,
) -> list[BMVert]

quadflow.add_curved_back_barstool_bmesh(
    bm, center=(0.0, 0.0, 0.0), *,
    rot_z: float = 0.0, seat_h: float = 0.76,
    mat_base: int = 0, mat_stem: int = 1, mat_wood: int = 2, mat_uph: int = 3, segs: int = 20,
) -> list[BMVert]

# Interior host-shell poke-through & structural shaft enclosure clearance audits (`vflib.integrity`):
integrity.audit_interior_shell_containment(
    interior_objs, host_shell_obs, *,
    radial_margin_m: float = 0.015, center_xy: tuple[float, float] = (0.0, 0.0),
    z_band: tuple[float, float] | None = None, exclude_names=(),
) -> list[str]

integrity.audit_shaft_enclosure_clearances(
    core_objs, shaft_obs, *,
    z_min: float | None = None, z_max: float | None = None,
    alcove_angle_range_deg: tuple[float, float] | None = None, min_clearance_m: float = 0.01,
) -> list[str]
```

---

## 11. v3.2 Reference-First, Realism Primitives, 6 Hard Interior/Prop QA Gates & Seam Macro Sheet

```python
# Stage 0 Reference-First Web Discovery, NB3 Synthesis & Per-Part Macro verify-ref (CLI + Python):
#   vforge add-ref <asset_dir> [images...] [--web-research] [--query "<terms>"] [--ref-url <url> ...] [--max-images|--count 6] [--views hero,3q,interior_hero,macro_detail] [--min-short-edge 640] [--kind <kind>]
#   vforge synth-ref <asset_dir> [--prompt "<desc>"] [--kind <kind>] [--views hero,ortho,macro,joinery] [--parts "chair,place_setting,..."] [--style photorealistic_studio|architectural_editorial] [--nanobanana|--no-nanobanana] [--auto-analyze]
#   vforge brief <asset_dir> [--allow-no-refs]   # Hard exit code 2 if 0 verified refs (except retexture); zero-ref reviews capped <= 7.5/10!
#   vforge verify-ref <target> [--target-objects <csv>] [--target-pattern "<glob>"] [--macro-part <part_or_zone>] [--interior-elevation] [--all-parts]

# v3.2 High-Poly Welded Architectural Interior Primitives (`vflib.arch`):
arch.add_concentric_ring_floor_bmesh(
    bm, *, center_xy=(0.0, 0.0), z_top: float, thickness: float,
    rings: list[dict], segs: int = 120, ang_phase_rad: float = 0.0,
    divider_strips: list[dict] | None = None, weld_shared_radii: bool = True,
    uv_scale: float = 1.0, zone_prefix: str = "concentric_floor", strict: bool = False,
) -> dict[str, Any]  # ONE shared angular grid -> ZERO crossing floor ring seams!

arch.add_anchored_radial_beam_bmesh(
    bm, *, angle_rad: float, r_in_host: float, r_out_host: float, z_ceiling: float,
    width: float = 0.14, depth: float = 0.16, embed_in: float = 0.025, embed_out: float = 0.025,
    embed_top: float = 0.010, outer_slope_rad: float = 0.0, inner_slope_rad: float = 0.0,
    chamfer: float = 0.008, center_xy=(0.0, 0.0), mat_idx: int = 0,
    accent_strip_mat_idx: int | None = None, accent_strip_width: float = 0.0,
) -> dict[str, Any]  # Enforces embed_in/embed_out >= 15 mm, embed_top >= 5 mm -> ZERO floating beam ends!

arch.add_continuous_balustrade_bmesh(
    bm_metal, *, rail_path_pts, post_positions, bm_glass=None,
    rail_radius: float = 0.024, tube_segs: int = 24, max_chord_m: float = 0.12,
    closed_loop: bool = False, end_cap_mode: str = "hemisphere_fillet",
    post_radius: float = 0.020, saddle_neck_height: float = 0.032, saddle_neck_radius: float = 0.011,
    min_post_spacing_m: float = 0.35, base_flange_radius: float = 0.038, curb_bounds=None,
    glass_thickness: float = 0.015, mat_metal_idx: int = 0, mat_accent_idx=None, mat_glass_idx: int = 0,
) -> dict[str, Any]  # Centered saddle-neck posts, 0mm rail offset, duplicate-post & curb-overhang guards!

arch.add_flush_mounted_plaque_bmesh(
    bm, *, sill_center_xy=(0.0, 0.0), angle_rad: float, r_sill_in: float, r_sill_out: float,
    z_sill_in: float, z_sill_out: float, width: float = 0.62, height: float = 0.145,
    thickness: float = 0.016, tilt_deg: float = 34.0, bottom_clearance_m: float = 0.006,
    edge_margin_m: float = 0.012, curved_to_sill: bool = True, curve_segs: int = 12,
    standoff_radius: float = 0.010, mat_frame_idx: int = 0, mat_face_idx: int = 1, mat_pedestal_idx: int = 0,
) -> dict[str, Any]  # Sill-contained angled plaque + twin rear brass standoffs + det(J)>0 upright UVs!

arch.add_sloped_mullion_plinth_bmesh(
    bm, *, center_xy=(0.0, 0.0), angle_rad: float, r_sill_in: float, r_sill_out: float,
    z_sill_top: float, mullion_width: float = 0.12, mullion_depth: float = 0.14,
    slope_rad: float = 0.0, plinth_height: float = 0.045, embed_down: float = 0.006,
    louver_arc_span_rad: float = 0.0, louver_pitch: float = 0.014, baffle_depth: float = 0.018,
    mat_plinth_idx: int = 0, mat_louver_idx: int = 1, mat_baffle_idx: int = 2,
) -> dict[str, Any]  # Horizontal mitered mullion shoe + shallow <=22mm baffled sill grille!

# v3.2 Museum-Grade Fine-Dining Tableware (`vflib.props`) & Linen/Porcelain Materials (`vflib.mats`):
props.add_porcelain_plate_bmesh(bm, *, center=(0,0,0), outer_radius=0.140, well_radius=0.088, height=0.022, segs=36, mat_idx=0, accent_rim_mat_idx=None)
props.add_folded_linen_napkin_bmesh(bm, *, center=(0,0,0), width=0.095, length=0.185, height=0.016, fold_style="pocket_trifold", yaw_rad=0.0, mat_idx=0)
props.add_sculpted_cutlery_fork_bmesh(bm, *, origin=(0,0,0), length=0.205, yaw_rad=0.0, mat_idx=0)
props.add_sculpted_cutlery_knife_bmesh(bm, *, origin=(0,0,0), length=0.228, yaw_rad=0.0, mat_idx=0)
props.add_crystal_wine_glass_bmesh(bm_glass, *, center=(0,0,0), total_height=0.225, segs=32, mat_idx=0)
props.add_fine_dining_place_setting_bmesh(bm_opaque, bm_glass, *, table_center, seat_dir_xy, table_top_z, mat_porcelain=0, mat_linen=1, mat_cutlery=2, mat_glass=0, include_bread_plate=True, segs_plate=36, segs_glass=32)
mats.build_woven_linen_material(name="Interior_Linen_Ivory", *, base_color=(0.86, 0.83, 0.77), weave_scale=420.0, roughness=0.84, sheen=0.45)
mats.build_glazed_porcelain_material(name="Interior_Porcelain_Ivory", *, base_color=(0.95, 0.93, 0.89), roughness=0.10, coat_weight=0.85)

# v3.2 Six New HARD ERROR Audits (`vflib.integrity`, wired into `qa_check.py` & `review.py` severe caps):
integrity.audit_concentric_floor_ring_seams(objs, *, z_coplanar_tol_m=0.008, radial_overlap_tol_m=0.002) -> list[str]  # `floor-ring-seam-audit`
integrity.audit_floating_beam_ends(objs, *, min_length_m=0.60, min_aspect=4.0, max_end_air_gap_m=0.005) -> list[str]  # `beam-termination-audit`
integrity.audit_furniture_joint_overhangs(objs, *, max_overhang_m=0.002, max_splay_deg=35.0) -> list[str]             # `furniture-joint-audit`
integrity.audit_balustrade_continuity_and_duplicate_posts(objs, *, max_rail_post_lateral_offset_m=0.003, min_post_spacing_m=0.180, max_base_flange_overhang_m=0.002) -> list[str]  # `balustrade-joint-audit`
integrity.audit_cantilevered_plaques_and_sill_gaps(objs, *, max_plaque_overhang_m=0.008, max_plaque_hover_m=0.025, max_sill_mullion_gap_m=0.003, max_unbaffled_sill_slot_m=0.025) -> list[str]  # `plaque-and-sill-audit`
integrity.audit_micro_prop_realism(objs, *, min_tableware_circle_segs=28, min_handrail_tube_segs=20, max_curved_rail_chord_m=0.16) -> list[str]  # `micro-prop-craft-audit`
```

---

## 12. v3.3 Smooth Rounded Shading Stack, Coplanar/Hole Repair, Trim Alignment & First-Try Image-7 Craft Standard

```python
# Canonical Smooth Rounded Shading & Non-Destructive Modifier Stack (`vflib.geo`, `vflib.props`, `vflib.arch`):
geo.clear_sharp_edges(me_or_ob) -> int  # Clears ALL mesh sharp_edge marks + e.smooth=True
geo.add_edge_split(ob, *, angle_deg: float = 35.0, use_edge_angle: bool = True, use_edge_sharp: bool = False, name: str = "VF_EdgeSplit")
geo.apply_smooth_rounded_shading(
    ob, *, split_angle_deg: float = 35.0, weighted_normal_weight: int = 50,
    keep_sharp: bool = False, clear_sharp: bool = True, use_edge_sharp: bool = False,
) -> bpy.types.Object  # Exact Blender 5.3 order: clear sharp_edge -> Shade Smooth -> VF_EdgeSplit -> VF_WeightedNormal!
geo.copy_shading_modifiers(src_ob, dst_ob) -> list[str]  # Copies VF_EdgeSplit + VF_WeightedNormal onto linked instances
props.finalize_prop_object(ob, *, split_angle_deg: float = 35.0, weighted_normal_weight: int = 50) -> bpy.types.Object
arch.finalize_hard_surface(ob, *, crease_deg: float = 35.0, use_modifier_stack: bool = True, allow_sharp_edges: bool = False, ...) -> bpy.types.Object

# Coplanar Z-Fighting Elimination & Welded Opening Fascia (`vflib.arch`, re-exported in `vflib.geo`):
arch.resolve_coplanar_zfighting_faces(
    target: BMesh | Object, ref: BMesh | Object | None = None, *,
    offset_tol_m: float = 0.0025, angle_tol_deg: float = 8.0, min_overlap_ratio: float = 0.35,
    include_opposite: bool = False, keep_preference: str = "larger_area",
) -> dict[str, int]  # Deletes redundant overlapping coplanar faces (intra-mesh or against ref)
arch.build_welded_opening_fascia_bmesh(
    bm, opening_loop_xy: Sequence[tuple[float, float]], z_bot: float, z_top: float, *,
    wall_thick: float = 0.045, mat_idx: int = 0, mat_trim_idx: int | None = None,
    trim_height: float = 0.025, trim_proj: float = 0.008, uv_scale: float = 1.0,
    zone_name: str = "opening_fascia", zone_meta=None,
) -> dict[str, Any]  # Closed watertight quad opening fascia collar with optional integrated trim!

# Stage 0 Component Craft Manifest (`velum_forge.brief`):
brief.build_default_component_craft_manifest(kind: str, subcategory: str = "", detail_tier: str = "standard", prompt: str = "") -> list[dict]

# v3.3 Four New HARD ERROR Audits + Generalized Annular Slab Audit (`vflib.integrity`, wired into `qa_check.py` & `review.py` <=4.9/10 caps):
integrity.audit_shading_modifier_hygiene(objs, *, require_modifiers: bool = True, allow_baked_without_modifiers: bool = True) -> list[str]  # `shading-modifier-hygiene-audit`
integrity.audit_annular_slab_ring_seams(objs, *, z_coplanar_tol_m=0.008, radial_overlap_tol_m=0.002) -> list[str]  # alias of upgraded `floor-ring-seam-audit` (floors + ceilings + soffits + canopies + stairwell rims!)
integrity.audit_coplanar_zfighting_and_holes(objs, *, coplanar_tol_m: float = 0.0025, min_overlap_area_m2: float = 0.0025, min_hole_span_m: float = 0.020) -> list[str]  # `coplanar-zfighting-and-hole-audit`
integrity.audit_arch_trim_alignment(objs, *, min_nub_m: float = 0.001, max_nub_m: float = 0.035, min_short_gap_m: float = 0.002, max_short_gap_m: float = 0.040, min_jamb_gap_m: float = 0.001, max_jamb_gap_m: float = 0.040) -> list[str]  # `arch-trim-alignment-audit`
integrity.audit_first_try_craft_realism(objs, *, detail_tier: str = "standard", asset_kind=None, asset_dir=None, max_curved_uv_seam_frac: float = 0.35) -> list[str]  # `first-try-craft-realism-audit`
```
