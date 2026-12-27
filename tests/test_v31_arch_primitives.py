"""Velum Forge v3.1 Architecture, Doors & Commercial Interior Primitives QA Suite.

Builds a complete compact commercial storefront on an **angled + chamfered + curved** footprint
exercising EVERY upgraded & new v3.1 architectural, door, and commercial retail/hospitality
primitive, then verifies the full headless Blender `vforge qa ... --profile game --detail-tier high --fast`
pipeline passes strictly with `0` errors and `0` warnings!

Covers:
  1. Angled + chamfered + curved `Footprint2D` + `WallShellBuilder` (stepped parapet heights) +
     upgraded boundary-exact `Footprint2D.extrude_slab` (floor + roof deck, ZERO stair-stepping,
     ZERO starbursts, ZERO elongated slivers).
  2. New `arch.add_curved_parapet_facade` (curved Art Deco sail w/ cornice + angled 3-bay roof pergola).
  3. New `arch.add_swept_canopy_marquee` (`bullnose`, `fluted_deco`, and `marquee` styles).
  4. New `arch.add_fluted_column_wrap` (`fluted_round` portico column + `stepped_pier` angled corner pier).
  5. Verified angled/chamfered/curved openings & trim:
     - `arch.add_window_assembly` (angled wall)
     - `arch.add_curtain_wall` (curved Streamline Moderne corner)
     - `arch.add_portal_frame` (angled bay wall, 0 micro-tick AR explosions)
     - `arch.add_wall_louver_vent` (angled wall, 0 micro-tick AR explosions)
     - `arch.build_parapet_coping` + `arch.add_plinth` + `ws.add_interior_baseboard`
     - `doors.build_hinged_door_assembly` (double glazed on chamfered wall + solid service on rear)
     - `doors.build_sectional_bay_door` (rigged Armature bay door on angled wall, high-tier rollers)
  6. All 6 new sculpted zero-voxel commercial retail & hospitality interior primitives (`quadflow.*` & `props.*`):
     - `add_curved_reception_counter`
     - `spawn_recessed_display_bay` (arched niche + floating shelves + separate `sc_role='neon'` LED bulb)
     - `add_sculpted_apparel_rack`
     - `add_sculpted_display_pedestal`
     - `add_acoustic_slat_panel`
     - `build_beveled_signage_plaque` (beveled plaque + brass standoffs + flush 3D `FONT` lettering)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def _vforge_cmd(*args: str) -> list[str]:
    exe = REPO_ROOT / ".venv" / "Scripts" / "vforge.exe"
    if exe.is_file():
        return [str(exe), *args]
    return [sys.executable, "-m", "velum_forge.cli", *args]


class TestVelumForgeV31ArchPrimitives(unittest.TestCase):
    def test_v31_exports_and_zero_voxel_contracts(self) -> None:
        arch_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "arch.py").read_text(encoding="utf-8")
        for fn in (
            "def add_curved_parapet_facade_bmesh(",
            "def add_curved_parapet_facade(",
            "def add_swept_canopy_marquee_bmesh(",
            "def add_swept_canopy_marquee(",
            "def add_fluted_column_wrap_bmesh(",
            "def add_fluted_column_wrap(",
            "def _cap_polygon_2d_clean(",
        ):
            self.assertIn(fn, arch_src)

        ff_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "_quadflow" / "furniture_fixtures.py").read_text(encoding="utf-8")
        self.assertNotIn("_emit_cell_grid_bmesh(", ff_src, "furniture_fixtures.py must NEVER call _emit_cell_grid_bmesh voxel hacks!")
        for fn in (
            "def add_curved_reception_counter(",
            "def add_recessed_display_bay(",
            "def spawn_recessed_display_bay(",
            "def add_sculpted_apparel_rack(",
            "def add_sculpted_display_pedestal(",
            "def add_acoustic_slat_panel(",
            "def add_beveled_signage_plaque(",
            "def build_beveled_signage_plaque(",
        ):
            self.assertIn(fn, ff_src)

        props_src = (REPO_ROOT / "engine" / "blender" / "vflib" / "props.py").read_text(encoding="utf-8")
        self.assertNotIn("_emit_cell_grid_bmesh", props_src)
        for sym in (
            "add_curved_reception_counter",
            "add_recessed_display_bay",
            "spawn_recessed_display_bay",
            "add_sculpted_apparel_rack",
            "add_sculpted_display_pedestal",
            "add_acoustic_slat_panel",
            "add_beveled_signage_plaque",
            "build_beveled_signage_plaque",
        ):
            self.assertIn(sym, props_src)

    def test_headless_v31_commercial_storefront_full_qa_zero_errors_zero_warnings(self) -> None:
        """Build angled+chamfered+curved storefront + interior fixtures and pass `vforge qa --detail-tier high --fast` 0E/0W."""
        bl_engine = str(REPO_ROOT / "engine" / "blender").replace("\\", "\\\\")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            blend_path = root / "v31_storefront_test.blend"
            build_report_path = root / "build_stats.json"
            qa_out_dir = root / "qa_out"
            build_script = root / "build_v31_storefront.py"

            blend_esc = str(blend_path).replace("\\", "\\\\")
            rep_esc = str(build_report_path).replace("\\", "\\\\")

            build_script.write_text(
                f"""
import json, math, sys
from pathlib import Path
import bmesh, bpy
from mathutils import Vector

sys.path.insert(0, "{bl_engine}")
from vflib import arch, core, detail, doors, integrity, props, quadflow

bpy.ops.wm.read_factory_settings(use_empty=True)
col = bpy.context.scene.collection
tier = detail.resolve_detail_tier("high")
detail.set_active_tier(tier)

def _mk_mat(name, rgba, rough=0.5, metal=0.0, alpha=1.0, emit=0.0, role="solid"):
    m = bpy.data.materials.new(name)
    if getattr(m, "node_tree", None) is None:
        m.use_nodes = True
    bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value = (rgba[0], rgba[1], rgba[2], 1.0)
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = metal
    if alpha < 1.0 and "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = alpha
    if emit > 0.0 and "Emission Strength" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = (rgba[0], rgba[1], rgba[2], 1.0)
        bsdf.inputs["Emission Strength"].default_value = emit
    m["sc_srgb"] = list(rgba)
    m["sc_roughness"] = rough
    m["sc_metallic"] = metal
    m["sc_role"] = role
    return m

m_stucco   = _mk_mat("M_Stucco",   (0.88, 0.85, 0.80), rough=0.78)
m_trim     = _mk_mat("M_Trim",     (0.94, 0.92, 0.88), rough=0.62)
m_roof     = _mk_mat("M_Roof",     (0.32, 0.34, 0.36), rough=0.86)
m_floor    = _mk_mat("M_Floor",    (0.76, 0.74, 0.70), rough=0.32)
m_frame    = _mk_mat("M_Frame",    (0.14, 0.15, 0.16), rough=0.34, metal=0.85)
m_hw       = _mk_mat("M_Hardware", (0.82, 0.80, 0.78), rough=0.22, metal=0.94)
m_glass    = _mk_mat("M_Glass",    (0.70, 0.84, 0.90), rough=0.06, alpha=0.28, role="glass")
m_oak      = _mk_mat("M_Oak",      (0.46, 0.32, 0.20), rough=0.52)
m_walnut   = _mk_mat("M_Walnut",   (0.24, 0.16, 0.11), rough=0.48)
m_marble   = _mk_mat("M_Marble",   (0.90, 0.89, 0.86), rough=0.20)
m_brass    = _mk_mat("M_Brass",    (0.78, 0.62, 0.28), rough=0.26, metal=0.92)
m_felt     = _mk_mat("M_Felt",     (0.16, 0.17, 0.19), rough=0.92)
m_teal     = _mk_mat("M_Teal",     (0.10, 0.46, 0.44), rough=0.38)
m_led      = _mk_mat("M_WarmLED",  (1.00, 0.92, 0.76), rough=0.25, emit=4.0, role="neon")
m_rubber   = _mk_mat("M_Rubber",   (0.08, 0.08, 0.09), rough=0.85)

# 1. Angled + Chamfered + Curved Streamline Moderne Commercial Footprint (CCW!)
#    - seg 0 (south):   (-6.5, -5.0) -> (4.0, -5.0)       (straight south rear)
#    - seg 1 (east_ang): (4.0, -5.0) -> (6.2, 2.8)        (angled ~16 deg east wall!)
#    - corner_2:        R = 1.8 m smooth G1 curved NE corner!
#    - seg 2 (north):   front +Y showcase facade
#    - seg 3 (nw_chamf): 45-deg chamfered NW entry facade!
#    - seg 4 (west):    straight west wall
fp = arch.Footprint2D.from_corners(
    [
        (-6.5, -5.0, 0.0, "south"),
        (4.0, -5.0, 0.0, "east_ang"),
        (6.2, 4.8, 1.80, "front"),
        (-3.6, 4.8, 0.0, "nw_chamf"),
        (-6.5, 2.0, 0.0, "west"),
    ],
    closed=True,
    arc_segs=tier.resolve_segs("fillet"),
)

Z_FLOOR = 0.040
Z_ROOF = 4.20
Z_PAR_LOW = 4.90
Z_PAR_HIGH = 5.55
WT = 0.26

ws = arch.WallShellBuilder(
    fp, z_bot=0.0, z_top=Z_PAR_LOW, wall_t=WT,
    mat_ext=0, mat_int=1, mat_reveal=1, mat_top=0, mat_bot=2,
)
# Stepped parapet height across curved NE corner + front facade
ws.set_wall_height("corner_2", Z_PAR_HIGH)
ws.set_wall_height("front", Z_PAR_HIGH)

# Openings across EVERY wall geometry type (angled, curved, chamfered, straight!):
# (a) Angled east wall: Bay opening (Portal Frame + Rigged Sectional Bay Door) + Wall Louver Vent
seg_ea = fp.get_segment("east_ang")
op_bay = ws.add_opening("east_ang", 1.1, 4.1, Z_FLOOR, 3.04, kind="bay", name="Angled_Bay_01")
op_vent = ws.add_opening("east_ang", 5.2, 6.4, 2.60, 3.25, kind="vent", name="Angled_LouverVent")

# (b) Curved NE corner panoramic curtain wall (spans east_ang -> corner_2 -> front!)
seg_c2 = fp.get_segment("corner_2")
seg_fr = fp.get_segment("front")
op_cw = ws.add_opening(
    "perimeter",
    seg_c2["s_start"] - 1.1,
    seg_c2["s_end"] + 2.4,
    0.42, 3.35,
    kind="window", name="Curved_Storefront_CW",
)

# (c) Chamfered 45-deg NW entry wall: Double glazed hinged storefront door!
seg_ch = fp.get_segment("nw_chamf")
ch_len = seg_ch["length"]
op_entry = ws.add_opening("nw_chamf", 0.5 * ch_len - 0.95, 0.5 * ch_len + 0.95, Z_FLOOR, 2.38, kind="door", name="Chamfer_Entry_Door")

# (d) Straight west wall: Window assembly!
op_win = ws.add_opening("west", 1.4, 4.6, 0.65, 3.10, kind="window", name="West_Display_Window")

# (e) South rear wall: Solid hinged steel service door!
op_rear = ws.add_opening("south", 1.6, 2.6, Z_FLOOR, 2.20, kind="door", name="Rear_Service_Door")

bm_shell = bmesh.new()
ws.build(bm_shell)
wall_ob = quadflow.finalize_part(
    bm_shell, "Store_Walls_Shell", col,
    mats=[m_stucco, m_trim, m_roof], smooth=True, sharp_angle=35.0,
    auto_uv=True, triangulate=False, asset_set="arch_shell",
)
arch.finalize_hard_surface(wall_ob, bevel_width=0.0, sharp_angle_deg=35.0, detail_tier=tier, triangulate=False, triangulate_ngons_only=True)
wall_ob["vf_arch_role"] = "wall_shell"
wall_ob["vf_detail_class"] = "arch_shell"
wall_ob["vf_is_wall_shell"] = True

# 2. Boundary-Exact Curved+Chamfered Floor & Roof Slabs via upgraded `Footprint2D.extrude_slab`
bm_fl = bmesh.new()
fp.extrude_slab(bm_fl, 0.000, Z_FLOOR, inset=WT, mat_top=0, mat_bot=0, mat_side=0, clean_topology=True)
floor_ob = quadflow.finalize_part(
    bm_fl, "Store_Floor_Slab", col, mats=[m_floor],
    smooth=False, auto_uv=True, triangulate=False, asset_set="arch_slabs",
)
floor_ob["vf_arch_role"] = "floor_slab"
floor_ob["vf_detail_class"] = "arch_shell"

bm_rf = bmesh.new()
fp.extrude_slab(bm_rf, Z_ROOF - 0.18, Z_ROOF, inset=WT, mat_top=0, mat_bot=1, mat_side=0, clean_topology=True)
roof_ob = quadflow.finalize_part(
    bm_rf, "Store_Roof_Deck", col, mats=[m_roof, m_trim],
    smooth=False, auto_uv=True, triangulate=False, asset_set="arch_slabs",
)
roof_ob["vf_arch_role"] = "roof_slab"
roof_ob["vf_detail_class"] = "arch_shell"

# 3. Openings: Angled Window, Curved Curtain Wall, Angled Bay Portal, Angled Louver Vent, Hinged & Sectional Bay Doors
win_ob = arch.add_window_assembly(
    col, op_win, "West_Display_Window",
    mullion_cols=2, mullion_rows=1, emit_casing=True, emit_sill_casing=True,
    mats={{"frame": m_frame, "glass": m_glass}}, separate_glass=True, detail_tier=tier,
)
cw_ob = arch.add_curtain_wall(
    col, op_cw, "Curved_Storefront_CW",
    mullion_spacing=1.25, transom_z=2.55, emit_casing=True, emit_sill_casing=True,
    mats={{"frame": m_frame, "glass": m_glass}}, separate_glass=True, detail_tier=tier,
)
portal_ob = arch.add_portal_frame(
    col, op_bay, "Angled_Bay_Portal_01",
    interior_wall_inset=0.04, emit_casing=True, emit_interior_casing=False,
    mats={{"frame": m_frame}}, detail_tier=tier,
)
vent_ob = arch.add_wall_louver_vent(
    col, "Angled_LouverVent", op_vent,
    blade_count=5, mats={{"frame": m_frame, "blades": m_hw, "baffle": m_felt}},
    wall_builder=ws,
)
door_entry = doors.build_hinged_door_assembly(
    col, op_entry, "Chamfer_Entry_Door", style="glazed", double=True, swing_dir=1,
    mats={{"frame": m_frame, "leaf": m_frame, "glass": m_glass, "hardware": m_hw}},
    detail_tier=tier, animate=True,
)
door_rear = doors.build_hinged_door_assembly(
    col, op_rear, "Rear_Service_Door", style="solid", double=False, swing_dir=1,
    mats={{"frame": m_frame, "leaf": m_frame, "hardware": m_hw}},
    detail_tier=tier, animate=True,
)
bay_door = doors.build_sectional_bay_door(
    col, op_bay, "Angled_BayDoor_01",
    panel_count=5, r_elbow=0.40, open_fraction=0.0,
    mats={{"frame": m_frame, "track": m_hw, "glass": m_glass, "rubber": m_rubber}},
    detail_tier=tier, animate=True, max_z_overhead=Z_ROOF - 0.25,
)

# 4. Parapet Coping, Plinth & Interior Baseboard on Angled/Curved Footprint
coping_ob, _coping_info = arch.build_parapet_coping(
    col, ws, "Store_Parapet_Coping", mat=m_trim,
)
plinth_ob = arch.add_plinth(col, ws, "Store_Base_Plinth", ground_z=0.0, height=0.34, projection=0.048, mat=m_trim)
bm_bb = bmesh.new()
# Built-in millwork exclusion along south wall where `Interior_Gallery_DisplayBay` (`x=-1.8`, `w=1.65`) seats flush to masonry!
ws.add_interior_baseboard(
    bm_bb, z_bot=Z_FLOOR - 0.002, height=0.122, thickness=0.014, mat_idx=0,
    exclusion_zones=[{{"wall_id": "south", "s0": 4.70 - 0.83, "s1": 4.70 + 0.83, "z0": 0.0, "z1": 2.60}}],
)
bb_ob = quadflow.finalize_part(bm_bb, "Store_Interior_Baseboard", col, mats=[m_walnut], auto_uv=True, triangulate=False)
bb_ob["vf_arch_role"] = "baseboard"
bb_ob["vf_detail_class"] = "arch_shell"

# 5. NEW v3.1 Architectural Primitives (Curved Sail Parapet, Pergola Parapet, Bullnose/Fluted/Marquee Canopies, Fluted Columns)
# 5a. Curved Art Deco Sail Parapet crowning the curved NE corner (`z_top_fn` smooth rise + welded cornice!)
fp_sail = fp.extract_subpath(seg_c2["s_start"] - 0.60, seg_c2["s_end"] + 1.60)
sail_ob = arch.add_curved_parapet_facade(
    col, fp_sail, "NE_Curved_ArtDeco_Sail",
    z_bot=Z_PAR_HIGH + 0.072, z_top=6.65, thickness=0.26, wall_embed=0.025,
    z_top_fn=lambda u: 6.10 + 0.72 * math.sin(math.pi * u),
    cornice_proj=0.085, cornice_h=0.16, top_bevel=0.014,
    mats={{"main": m_stucco, "trim": m_trim, "top": m_trim}}, detail_tier=tier,
)
# 5b. Open-bay Art Deco roof pergola along straight west wall
seg_w = fp.get_segment("west")
fp_perg = fp.extract_subpath(seg_w["s_start"] + 0.50, seg_w["s_end"] - 0.50)
perg_ob = arch.add_curved_parapet_facade(
    col, fp_perg, "West_Roof_Pergola_Parapet",
    z_bot=Z_PAR_LOW + 0.072, z_top=6.05, thickness=0.24, wall_embed=0.025,
    pergola_bays=3, pergola_pier_w=0.38, pergola_beam_h=0.34,
    mats={{"main": m_stucco, "trim": m_trim, "top": m_trim}}, detail_tier=tier,
)
# 5c. Curved Streamline Moderne Bullnose Canopy wrapping NE corner above Curtain Wall
fp_can_ne = fp.extract_subpath(seg_c2["s_start"] - 1.30, seg_c2["s_end"] + 2.60)
can_bull_ob = arch.add_swept_canopy_marquee(
    col, fp_can_ne, "NE_Bullnose_Canopy",
    z_bot=3.48, height=0.40, projection=1.18, wall_embed=0.030,
    profile_style="bullnose",
    mats={{"fascia": m_teal, "soffit": m_trim, "roof": m_roof}}, detail_tier=tier,
)
# 5d. Horizontal Fluted Art Deco Eyebrow Canopy along chamfered NW entry facade
fp_can_nw = fp.extract_subpath(seg_ch["s_start"] + 0.15, seg_ch["s_end"] - 0.15)
can_flute_ob = arch.add_swept_canopy_marquee(
    col, fp_can_nw, "NW_Fluted_Entry_Canopy",
    z_bot=2.66, height=0.64, projection=0.95, wall_embed=0.030,
    profile_style="fluted_deco", flute_count=3,
    mats={{"fascia": m_trim, "soffit": m_trim, "roof": m_roof, "accent": m_brass}}, detail_tier=tier,
)
# 5e. Commercial Marquee Canopy along west display window
fp_can_w = fp.extract_subpath(seg_w["s_start"] + 1.0, seg_w["s_end"] - 1.0)
can_marq_ob = arch.add_swept_canopy_marquee(
    col, fp_can_w, "West_Storefront_Marquee",
    z_bot=3.32, height=0.46, projection=0.88, wall_embed=0.030,
    profile_style="marquee",
    mats={{"fascia": m_frame, "soffit": m_trim, "roof": m_roof, "accent": m_teal}}, detail_tier=tier,
)
# 5f. Fluted Round Portico Column under NE Bullnose Canopy + Angled Stepped Corner Pier
p_col_pt, _, p_col_nrm = fp.sample_at_s(seg_c2["s_start"] + 0.5 * seg_c2["length"])
col_xy = (float(p_col_pt.x + p_col_nrm.x * 0.85), float(p_col_pt.y + p_col_nrm.y * 0.85))
fluted_col_ob = arch.add_fluted_column_wrap(
    col, col_xy, "NE_Fluted_Portico_Column",
    z_bot=0.0, z_top=3.48, radius=0.19, style="fluted_round", flute_count=12,
    top_embed=0.020, mats={{"shaft": m_trim, "trim": m_brass}}, detail_tier=tier,
)
p_ch_mid, p_ch_tan, p_ch_nrm = fp.sample_at_s(seg_ch["s_start"] + 0.18)
pier_xy = (float(p_ch_mid.x + p_ch_nrm.x * 0.62), float(p_ch_mid.y + p_ch_nrm.y * 0.62))
pier_yaw = math.atan2(float(p_ch_tan.y), float(p_ch_tan.x))
pier_ob = arch.add_fluted_column_wrap(
    col, pier_xy, "NW_Stepped_Corner_Pier",
    z_bot=0.0, z_top=2.66, width_x=0.34, depth_y=0.34, style="stepped_pier",
    yaw_rad=pier_yaw, top_embed=0.020, mats={{"shaft": m_stucco, "trim": m_trim}}, detail_tier=tier,
)

# 6. NEW v3.1 Commercial Retail & Hospitality Interior Fixtures (ZERO Voxels!)
# 6a. Fluted Curved Reception / Checkout Counter
bm_cnt = bmesh.new()
quadflow.add_curved_reception_counter(
    bm_cnt, (-0.8, 1.4, Z_FLOOR), width=2.40, depth=0.78, height=1.06,
    facing_axis="+Y", fluted=True, transaction_ledge=True,
    mat_body=0, mat_top=1, mat_plinth=2, mat_accent=3, detail_tier=tier,
)
counter_ob = quadflow.finalize_part(
    bm_cnt, "Interior_Reception_Counter", col,
    mats=[m_oak, m_marble, m_frame, m_brass], smooth=True, sharp_angle=35.0,
    auto_uv=True, triangulate=False, asset_set="interior_furniture",
)
counter_ob["vf_detail_class"] = "furniture"

# 6b. Recessed Backlit Arched Display Bay + Floating Shelves + Separate Neon LED Strip (flush against south interior wall!)
bay_disp_ob, bay_led_ob = quadflow.spawn_recessed_display_bay(
    "Interior_Gallery_DisplayBay", col, (-1.8, -5.0 + WT + 0.5 * 0.42, Z_FLOOR),
    width=1.65, height=2.45, depth=0.42, n_shelves=4, arch_top=True,
    facing_axis="+Y",
    mats={{"frame": m_trim, "back": m_stucco, "shelf": m_oak, "accent": m_brass, "led": m_led}},
    backlit=True, detail_tier=tier, asset_set="interior_furniture",
)

# 6c. Sculpted Boutique Apparel Rack
bm_rack = bmesh.new()
quadflow.add_sculpted_apparel_rack(
    bm_rack, (-3.6, -1.2, Z_FLOOR), width=1.42, height=1.56, depth=0.52,
    style="arched", include_shelf=True, n_hangers=5,
    facing_axis="+X", mat_metal=0, mat_base=1, mat_wood=2, detail_tier=tier,
)
rack_ob = quadflow.finalize_part(
    bm_rack, "Interior_Apparel_Rack", col,
    mats=[m_brass, m_marble, m_walnut], smooth=True, sharp_angle=35.0,
    auto_uv=True, triangulate=False, asset_set="interior_furniture",
)
rack_ob["vf_detail_class"] = "furniture"

# 6d. Sculpted 2-Tier Exhibition Display Pedestal
bm_ped = bmesh.new()
quadflow.add_sculpted_display_pedestal(
    bm_ped, (1.8, 1.4, Z_FLOOR), width=1.20, depth=0.74, height=0.84,
    shape="pill", tiers=2, facing_axis="+Y",
    mat_body=0, mat_top=1, mat_plinth=2, mat_accent=3, detail_tier=tier,
)
ped_ob = quadflow.finalize_part(
    bm_ped, "Interior_Exhibition_Pedestal", col,
    mats=[m_trim, m_marble, m_frame, m_brass], smooth=True, sharp_angle=35.0,
    auto_uv=True, triangulate=False, asset_set="interior_furniture",
)
ped_ob["vf_detail_class"] = "furniture"

# 6e. Beveled Wood-Slat Acoustic Wall Panel mounted flush on interior south wall with 25 mm architectural shadow reveal above baseboard
bm_slat = bmesh.new()
props.add_acoustic_slat_panel(
    bm_slat, (1.10, -5.0 + WT, Z_FLOOR + 0.145), width=1.50, height=2.55, depth=0.046,
    slat_w=0.036, slat_gap=0.022, border_frame=True, facing_axis="+Y",
    mat_slat=0, mat_felt=1, mat_frame=2, detail_tier=tier,
)
slat_ob = quadflow.finalize_part(
    bm_slat, "Interior_Acoustic_SlatPanel", col,
    mats=[m_walnut, m_felt, m_frame], smooth=True, sharp_angle=35.0,
    auto_uv=True, triangulate=False, asset_set="interior_furniture",
)
slat_ob["vf_detail_class"] = "secondary_prop"

# 6f. Beveled Signage Plaque + Turned Brass Standoffs + Flush 3D FONT Typography mounted flush on exterior west wall
plaque_ob, sign_text_ob = props.build_beveled_signage_plaque(
    col, "Exterior_Brand_Plaque", (-6.5, -3.55, 2.15),
    width=1.05, height=0.48, thickness=0.026, shape="rounded_rect",
    standoffs=True, standoff_len=0.022, text="VELUM",
    facing_axis="-X",
    mats={{"front": m_frame, "frame": m_brass, "standoff": m_brass, "text": m_brass}},
    detail_tier=tier, asset_set="signage",
)

bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath="{blend_esc}")

def _bm_stats(ob):
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    bd = sum(1 for e in bm.edges if e.is_boundary)
    nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    tris = sum(max(1, len(f.verts) - 2) for f in bm.faces)
    bm.free()
    return {{"tris": tris, "boundary": bd, "non_manifold": nm}}

stats = {{
    "wall_shell": _bm_stats(wall_ob),
    "floor_slab": _bm_stats(floor_ob),
    "roof_deck": _bm_stats(roof_ob),
    "sail_parapet": _bm_stats(sail_ob),
    "pergola_parapet": _bm_stats(perg_ob),
    "bullnose_canopy": _bm_stats(can_bull_ob),
    "fluted_canopy": _bm_stats(can_flute_ob),
    "marquee_canopy": _bm_stats(can_marq_ob),
    "fluted_column": _bm_stats(fluted_col_ob),
    "stepped_pier": _bm_stats(pier_ob),
    "portal_frame": _bm_stats(portal_ob),
    "louver_vent": _bm_stats(vent_ob),
    "counter": _bm_stats(counter_ob),
    "display_bay": _bm_stats(bay_disp_ob),
    "display_led_is_neon": (str(bay_led_ob.get("sc_role")) == "neon" and bool(bay_led_ob.get("vf_is_bulb"))),
    "apparel_rack": _bm_stats(rack_ob),
    "pedestal": _bm_stats(ped_ob),
    "acoustic_slats": _bm_stats(slat_ob),
    "plaque": _bm_stats(plaque_ob),
    "sign_text_is_3d": (sign_text_ob is not None and bool(sign_text_ob.get("vf_is_3d_text"))),
    "sign_text_stats": _bm_stats(sign_text_ob) if sign_text_ob is not None else {{"tris": 0, "boundary": -1, "non_manifold": -1}},
    "sign_text_clip_viols": integrity.audit_intra_mesh_clipping([sign_text_ob], is_building_scene=True) if sign_text_ob is not None else [],
}}
Path("{rep_esc}").write_text(json.dumps(stats, indent=2), encoding="utf-8")
""",
                encoding="utf-8",
            )

            env = dict(os.environ)
            env["VELUM_FAST_GEOMETRY_ONLY"] = "1"

            # Step 1: Build `.blend` scene via `vforge run`
            p_build = subprocess.run(
                _vforge_cmd("run", str(build_script)),
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=180,
                env=env,
            )
            self.assertEqual(
                p_build.returncode,
                0,
                msg=f"vforge run build failed:\nSTDOUT:\n{p_build.stdout}\nSTDERR:\n{p_build.stderr}",
            )
            stats = json.loads(build_report_path.read_text(encoding="utf-8"))
            self.assertTrue(stats["display_led_is_neon"])
            self.assertTrue(stats["sign_text_is_3d"])
            self.assertGreater(stats["sign_text_stats"]["tris"], 0)
            self.assertLess(stats["sign_text_stats"]["tris"], 20000)
            self.assertEqual(stats["sign_text_stats"]["boundary"], 0, msg=f"sign_text open boundary: {stats['sign_text_stats']}")
            self.assertEqual(stats["sign_text_stats"]["non_manifold"], 0, msg=f"sign_text non-manifold: {stats['sign_text_stats']}")
            self.assertEqual(stats["sign_text_clip_viols"], [], msg=f"sign_text clip viols: {stats['sign_text_clip_viols']}")

            for key in (
                "wall_shell", "floor_slab", "roof_deck", "sail_parapet", "pergola_parapet",
                "bullnose_canopy", "fluted_canopy", "marquee_canopy", "fluted_column",
                "stepped_pier", "portal_frame", "louver_vent", "counter", "display_bay",
                "apparel_rack", "pedestal", "acoustic_slats", "plaque",
            ):
                self.assertEqual(stats[key]["boundary"], 0, msg=f"{key} has open boundary edges: {stats[key]}")
                self.assertEqual(stats[key]["non_manifold"], 0, msg=f"{key} has non-manifold edges: {stats[key]}")
                self.assertGreater(stats[key]["tris"], 0, msg=f"{key} is empty")

            # Step 2: Run full `vforge qa ... --profile game --detail-tier high --fast`
            qa_out_dir = REPO_ROOT / ".qa-out" / blend_path.stem
            qa_json_path = qa_out_dir / "qa_report.json"
            if qa_json_path.is_file():
                qa_json_path.unlink()
            try:
                p_qa = subprocess.run(
                    _vforge_cmd(
                        "qa",
                        str(blend_path),
                        "--profile", "game",
                        "--detail-tier", "high",
                        "--fast",
                    ),
                    cwd=str(REPO_ROOT),
                    capture_output=True,
                    text=True,
                    timeout=240,
                    env=env,
                )
                self.assertTrue(
                    qa_json_path.is_file(),
                    msg=f"qa_report.json missing at {qa_json_path}!\nSTDOUT:\n{p_qa.stdout}\nSTDERR:\n{p_qa.stderr}",
                )
                qa_rep = json.loads(qa_json_path.read_text(encoding="utf-8"))
                errs = qa_rep.get("errors") or []
                warns = qa_rep.get("warnings") or []
                self.assertEqual(
                    errs,
                    [],
                    msg=f"vforge qa reported {len(errs)} error(s):\n" + "\n".join(f"  - {e}" for e in errs),
                )
                self.assertEqual(
                    warns,
                    [],
                    msg=f"vforge qa reported {len(warns)} warning(s):\n" + "\n".join(f"  - {w}" for w in warns),
                )
                self.assertEqual(
                    p_qa.returncode,
                    0,
                    msg=f"vforge qa exited {p_qa.returncode}:\nSTDOUT:\n{p_qa.stdout}\nSTDERR:\n{p_qa.stderr}",
                )
            finally:
                import shutil
                if qa_out_dir.is_dir():
                    shutil.rmtree(qa_out_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
