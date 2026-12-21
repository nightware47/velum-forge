# Velum Forge v3.0 API Signature Quick-Reference

Machine-verified exact signatures for the Velum Forge v3.0 Python engine (`engine/blender/vflib`).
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
r_head = ugc.interpolate_head_radius_m(env, z_m=-0.024)

ugc.spawn_roblox_block_rig(rig_path=None, collection_name="VF_UGC_Dummy_ref", *, mount_attachment_name="HatAttachment", mount_attachment_loc=(0.0, 0.0, 0.0))
ugc.spawn_ugc_bounds_cage(ugc_type: str, scale="normal", collection_name="VF_UGC_Dummy_ref", *, attachment_loc=(0.0, 0.0, 0.0), attachment_name=None)
ugc.audit_ugc_eye_sightlines(acc_bvh, att_mw, *, ugc_type="hat", scale_mode="normal", allow_eye_occlusion=False, ...)
```

---

## 4. Coupled-Loop Dynamic Density (`vflib.detail`)

```python
detail.ComponentBudgetSpec(
    name: str, role: str, min_segs: int, max_segs: int,
    priority: float = 1.0, step: int = 4,
    coupled_to: str | None = None, coupling_ratio: float = 1.0,
    coupling_mode: str = "scale",  # "scale" | "exact" | "divisor"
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
uv.UVZoneSpec(name: str, weight: float, aspect: float = 1.0, ...)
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
