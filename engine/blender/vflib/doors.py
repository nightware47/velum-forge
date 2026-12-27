"""Usable hinged entry/service doors and rigid-chord animated sectional overhead bay doors.

Every door binds strictly to a real pierced `OpeningRecord` from `vflib.arch.WallShellBuilder`
so "backdoors pasted onto solid walls" become structurally impossible.

Blender 5.2/5.3 Animation Compatibility:
- Uses Slotted Actions (`Action.slots.new(id_type='OBJECT', ...)`, `ad.action_slot = slot`,
  `act.layers[0].strips[0].channelbag(slot, ensure=True)`) and explicit-range NLA strips
  so animations export cleanly to Blender, glTF 2.0 (`NLA_TRACKS`), FBX, and Roblox.
"""

from __future__ import annotations

import json
import math
from typing import Any, Sequence

import bmesh
import bpy
from mathutils import Matrix, Quaternion, Vector

from . import arch, core, detail, quadflow


# ---------------------------------------------------------------------------
# Blender 5.2/5.3 Slotted Action & NLA Helpers
# ---------------------------------------------------------------------------

def _ensure_slotted_action(ob: bpy.types.Object, action_name: str):
    """Create a Blender 5.x Slotted Action bound to `ob` and return `(action, slot)`."""
    act = bpy.data.actions.new(name=action_name)
    ad = ob.animation_data or ob.animation_data_create()
    slot = None
    if hasattr(act, "slots"):
        slot = act.slots.new(id_type="OBJECT", name=ob.name)
    ad.action = act
    if slot is not None and hasattr(ad, "action_slot"):
        ad.action_slot = slot
    return act, slot


def _action_fcurves(act: bpy.types.Action, slot: Any = None):
    """Return fcurves list/collection for a Blender 5.x Slotted Action (or legacy fallback)."""
    if hasattr(act, "layers") and len(act.layers) > 0:
        layer = act.layers[0]
        if len(layer.strips) > 0 and slot is not None:
            cbag = layer.strips[0].channelbag(slot, ensure=True)
            return cbag.fcurves
    if hasattr(act, "fcurves"):
        return act.fcurves
    return []


def _push_action_to_nla(
    ob: bpy.types.Object,
    act: bpy.types.Action,
    slot: Any,
    track_name: str,
    frame_start: int,
    frame_end: int,
    *,
    mute: bool = True,
):
    """Push `act` (with its Blender 5.x `slot`) onto a dedicated NLA track for glTF/FBX export."""
    ad = ob.animation_data or ob.animation_data_create()
    track = ad.nla_tracks.new()
    track.name = track_name
    track.mute = False
    strip = track.strips.new(track_name, int(frame_start), act)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    strip.action_frame_start = float(frame_start)
    strip.action_frame_end = float(frame_end)
    strip.frame_start = float(frame_start)
    strip.frame_end = float(frame_end)
    strip.blend_type = "REPLACE"
    strip.extrapolation = "HOLD"
    strip.use_animated_influence = False
    strip.influence = 1.0
    ad.use_nla = True
    track.mute = bool(mute)
    return track, strip


def _opening_frame(opening: arch.OpeningRecord) -> tuple[Vector, Vector, Vector, float]:
    """Return strictly right-handed `(x_dir, y_out, z_up, yaw_rad)` locked to `opening`.

    - `y_out` = `opening.normal_out` (horizontal outward normal, Blender +Y forward)
    - `z_up`  = `(0, 0, 1)`
    - `x_dir` = `y_out.cross(z_up)` (`det([x_dir, y_out, z_up]) == +1`, pure Z rotation `yaw_rad`)
    """
    y_out = Vector((opening.normal_out.x, opening.normal_out.y, 0.0)).normalized()
    z_up = Vector((0.0, 0.0, 1.0))
    x_dir = y_out.cross(z_up).normalized()
    yaw = math.atan2(x_dir.y, x_dir.x)
    return x_dir, y_out, z_up, yaw


def _resolve_door_mats(mats: Any) -> tuple[Any, Any, Any, Any]:
    """Normalize `mats` (dict, sequence, or single Material/None) -> `(frame, leaf, glass, hardware)`."""
    if mats is None:
        return None, None, None, None
    if isinstance(mats, dict):
        m_frame = mats.get("frame", mats.get("metal"))
        m_leaf = mats.get("leaf", m_frame)
        m_glass = mats.get("glass")
        m_hw = mats.get("hardware", mats.get("chrome", m_frame))
        return m_frame, m_leaf, m_glass, m_hw
    if isinstance(mats, (list, tuple)):
        seq = list(mats)
        m0 = seq[0] if len(seq) > 0 else None
        m1 = seq[1] if len(seq) > 1 else m0
        m2 = seq[2] if len(seq) > 2 else m1
        m3 = seq[3] if len(seq) > 3 else m0
        return m0, m1, m2, m3
    return mats, mats, mats, mats


# ---------------------------------------------------------------------------
# Usable Hinged Entry & Service Doors
# ---------------------------------------------------------------------------

def build_hinged_door_assembly(
    col: bpy.types.Collection,
    opening: arch.OpeningRecord,
    name: str,
    *,
    style: str = "glazed",
    double: bool = False,
    swing_dir: int = 1,
    mats: Any = None,
    detail_tier: str | dict[str, Any] | None = None,
    animate: bool = True,
    open_angle_deg: float = 90.0,
    hinge_side: str = "left",
    asset_set: str = "architecture_doors",
    separate_glass: bool = True,
) -> dict[str, Any]:
    """Build a usable hinged single or double door locked strictly to a pierced `OpeningRecord`.

    Engineering guarantees:
      - Requires an actual `OpeningRecord` from `WallShellBuilder.add_opening` (zero fake wall-pasted doors!).
      - Stationary frame (`<name>_Frame`) + separate swinging leaf object(s) (`<name>_Leaf` or `_L`/`_R`)
        with each leaf's Object Origin placed at the exact vertical hinge pin `(x_hinge, y_hinge, z_sill)`.
      - Tight `3 mm` perimeter reveal, `6 mm` floor sweep undercut over low-profile ADA threshold, and
        `3.5 mm` double-door meeting gap + `12 mm` overlapping T-astragal/weatherstrip (zero 40 mm gap!).
      - Full interior + exterior hardware (pull handles & push bar on glazed; lever + panic bar on solid).
      - Emits `SOCKET_Hinge_*` + Roblox `HingeConstraint` metadata + Blender 5.x Slotted Action (`*_Door_Open`).
    """
    if not isinstance(opening, arch.OpeningRecord):
        raise TypeError("build_hinged_door_assembly requires a real OpeningRecord from WallShellBuilder.")

    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    hw_segs = tier.resolve_segs("tube")
    b_segs = tier.resolve_segs("bevel")
    m_frame, m_leaf, m_glass, m_hw = _resolve_door_mats(mats)
    style_low = str(style).strip().lower()
    outswing = int(swing_dir) >= 0

    x_dir, y_out, _z_up, yaw = _opening_frame(opening)
    origin_sill = opening.origin_sill.copy()
    rot_m = Matrix.Rotation(yaw, 4, "Z")
    xf_opening = Matrix.Translation(origin_sill) @ rot_m

    w_open = float(opening.width)
    h_open = float(opening.height)
    wall_t = float(opening.wall_t)

    frame_t = min(0.052, max(0.036, w_open * 0.04))
    frame_d = wall_t + 0.020  # Jamb throat wraps full wall thickness + 20 mm (>= wall_t + 10 mm)
    casing_lap = 0.024        # Exterior & interior trim casing overlaps masonry cutout by 24 mm (>= 18 mm!)
    casing_proj = 0.018       # Projects 18 mm proud of both wall faces (stepped 8 mm proud of jamb throat -> 0 ZF!)
    reveal = 0.003            # Exact 3.0 mm leaf-to-jamb & leaf-to-head reveal
    undercut = 0.012          # 4 mm clearance above 8 mm low-profile ADA beveled threshold
    meeting_gap = 0.0035      # 3.5 mm double-door gap (covered by 12 mm overlapping T-astragal!)
    leaf_t = 0.046

    clear_w = max(0.50, w_open - 2.0 * frame_t)
    clear_h = max(1.60, h_open - frame_t)

    # Position leaf thickness flush near swing face so 90-95 deg swing clears masonry jamb cleanly
    y_leaf_center = (0.5 * wall_t - 0.5 * leaf_t - 0.006) if outswing else (-0.5 * wall_t + 0.5 * leaf_t + 0.006)
    y_hinge_pin = (y_leaf_center + 0.5 * leaf_t) if outswing else (y_leaf_center - 0.5 * leaf_t)

    # 1. Monolithic Shared-Vertex Stationary Frame (jambs, header, ext/int >= 24 mm casing flanges,
    #    internal stop rabbet, and full-throat-depth ADA threshold unified into 1 pure-quad watertight island!)
    bm_fr = bmesh.new()
    hw_open = 0.5 * w_open
    hcw = 0.5 * clear_w
    # Unify hidden masonry receptor embed (`wall_embed`) with `casing_lap` AND seat casings strictly
    # outward from `±y_fd_half` so there are ZERO 4 mm coplanar frame micro-ticks that explode tri counts!
    wall_embed = casing_lap
    stop_w = 0.014
    # Stop rabbet sits 4.0 mm clear of closed door leaf face (tight weatherstrip shadow line, ZERO Frame<->Leaf back-to-back!)
    stop_y0 = (y_leaf_center - 0.5 * leaf_t - 0.024) if outswing else (y_leaf_center + 0.5 * leaf_t + 0.004)
    stop_y0 = max(-0.5 * wall_t + 0.012, min(0.5 * wall_t - 0.032, stop_y0))
    stop_y1 = stop_y0 + 0.020

    # Low-profile ADA floor threshold spans full jamb-throat depth (`±y_fd_half`) cleanly!
    thresh_z0 = -0.004 if opening.z_sill > 0.004 else 0.000
    thresh_z1 = 0.010

    y_w_half = 0.5 * wall_t
    y_fd_half = max(0.5 * frame_d, max(abs(stop_y0), abs(stop_y1)) + 0.014)
    y_cas_in = y_fd_half
    y_cas_half = max(y_w_half + casing_proj, y_fd_half + 0.014)
    thresh_hy = y_fd_half

    fr_xs_raw = [
        -hw_open - casing_lap,
        -hcw, -hcw + stop_w, hcw - stop_w, hcw,
        hw_open + casing_lap,
    ]
    if thresh_z0 >= -1e-4:
        fr_xs_raw.extend((-hw_open, hw_open))
    fr_xs = arch._dedupe_sorted_ticks(fr_xs_raw)
    fr_ys = arch._dedupe_sorted_ticks([
        -y_cas_half, -y_fd_half,
        stop_y0, stop_y1,
        y_fd_half, y_cas_half,
    ])
    z_embed_bot = thresh_z0 if thresh_z0 < -1e-4 else thresh_z1
    fr_zs = arch._dedupe_sorted_ticks([
        thresh_z0, thresh_z1, clear_h - stop_w, clear_h,
        h_open + casing_lap,
    ])

    nx_f, ny_f, nz_f = len(fr_xs) - 1, len(fr_ys) - 1, len(fr_zs) - 1
    fr_cells: dict[tuple[int, int, int], int] = {}
    for ix in range(nx_f):
        xc = 0.5 * (fr_xs[ix] + fr_xs[ix + 1])
        in_clear_x = (-hcw <= xc <= hcw)
        in_stop_hole_x = (-hcw + stop_w <= xc <= hcw - stop_w)
        in_cas_x = (-hw_open - casing_lap <= xc <= hw_open + casing_lap)
        in_wall_x = (abs(xc) > hw_open)
        for iy in range(ny_f):
            yc = 0.5 * (fr_ys[iy] + fr_ys[iy + 1])
            in_thr_y = (-y_fd_half <= yc <= y_fd_half)
            in_cas_y = (y_cas_in <= yc <= y_cas_half) or (-y_cas_half <= yc <= -y_cas_in)
            in_stop_y = (stop_y0 <= yc <= stop_y1)
            in_ada_y = (-thresh_hy <= yc <= thresh_hy)
            # When z_sill == 0.0, lift ONLY the hidden inside-wall jamb bottom (`|x| > hw_open`, `|y| <= y_fd_half`)
            # to `thresh_z1` (10 mm) so frame underside NEVER coplanarly z-fights with WallShellBuilder's bottom cap
            # at `z_bot == 0.0`, while exterior/interior casings and doorway jambs sit flush at `z == 0.0`!
            z_lo_cell = z_embed_bot if (in_wall_x and in_thr_y) else thresh_z0
            for iz in range(nz_f):
                zc = 0.5 * (fr_zs[iz] + fr_zs[iz + 1])
                in_clear = in_clear_x and (zc <= clear_h)
                solid = False
                # A. Jambs & header throat (embeds 24 mm into masonry, meets threshold cleanly)
                if in_cas_x and in_thr_y and (z_lo_cell <= zc <= h_open + casing_lap) and not in_clear:
                    solid = True
                # B. Exterior & interior casing flanges (24 mm masonry overlap, >= 14 mm proud of throat)
                elif in_cas_x and in_cas_y and (thresh_z0 <= zc <= h_open + casing_lap) and not in_clear:
                    solid = True
                # C. Internal stop rabbet (continuous jambs + header stop, welded into throat & seated atop threshold)
                elif in_clear_x and in_stop_y and (thresh_z1 <= zc <= clear_h):
                    if not (in_stop_hole_x and zc <= clear_h - stop_w):
                        solid = True
                # D. Full-throat-depth ADA threshold (welded into left/right jambs along full 2D vertical faces!)
                elif in_clear_x and in_ada_y and (thresh_z0 <= zc <= thresh_z1):
                    solid = True
                if solid:
                    fr_cells[(ix, iy, iz)] = 0

    arch._emit_cell_grid_bmesh(bm_fr, fr_xs, fr_ys, fr_zs, fr_cells, clean_coplanar_loops=True)

    bmesh.ops.transform(bm_fr, matrix=xf_opening, verts=list(bm_fr.verts))
    quadflow.ensure_all_islands_outward(bm_fr)
    frame_ob = quadflow.finalize_part(
        bm_fr,
        f"{name}_Frame",
        col,
        mats=[m_frame] if m_frame is not None else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    arch.finalize_hard_surface(
        frame_ob,
        bevel_width=0.0,
        sharp_angle_deg=35.0,
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
    )
    opening.meta["casing_overlap"] = float(casing_lap)
    _op_center_list = [round(float(c), 5) for c in opening.center]
    _op_u_list = [round(float(c), 5) for c in opening.u_axis]
    _op_n_list = [round(float(c), 5) for c in opening.normal_out]

    def _tag_hinged_door_meta(ob: bpy.types.Object, door_role: str) -> None:
        ob["vf_door_id"] = str(name)
        ob["vf_door_role"] = str(door_role)
        ob["vf_opening_id"] = str(opening.name)
        ob["vf_opening_name"] = str(opening.name)
        ob["vf_opening_center"] = _op_center_list
        ob["vf_opening_u_axis"] = _op_u_list
        ob["vf_opening_normal"] = _op_n_list
        ob["vf_opening_width"] = float(w_open)
        ob["vf_opening_height"] = float(h_open)
        ob["vf_wall_thickness"] = float(wall_t)
        ob["vf_door_double"] = bool(double)
        ob["vf_door_reveal"] = float(reveal)
        ob["vf_door_casing_overlap"] = float(casing_lap)

    _tag_hinged_door_meta(frame_ob, "frame")
    frame_ob["vf_detail_class"] = "arch_shell"
    frame_ob["vf_door_frame"] = True
    frame_ob["vf_monolithic_frame"] = True

    # 2. Build 1 or 2 Separate Swinging Leaf Objects (Object Origin == exact vertical hinge pin!)
    leaf_h = max(1.40, clear_h - reveal - undercut)
    if double:
        leaf_w = 0.5 * (clear_w - 2.0 * reveal - meeting_gap)
        leaf_specs = [
            (f"{name}_Leaf_L", -0.5 * clear_w, +1.0, False),  # Hinged on -X jamb, extends +X
            (f"{name}_Leaf_R", +0.5 * clear_w, -1.0, True),   # Hinged on +X jamb, extends -X, carries T-astragal
        ]
    else:
        leaf_w = clear_w - 2.0 * reveal
        hinge_right = str(hinge_side).strip().lower() == "right"
        leaf_specs = [
            (
                f"{name}_Leaf",
                +0.5 * clear_w if hinge_right else -0.5 * clear_w,
                -1.0 if hinge_right else +1.0,
                False,
            )
        ]

    use_sep_glass = bool(separate_glass) and style_low == "glazed" and (m_glass is not None)
    if use_sep_glass:
        leaf_mats = [m for m in (m_leaf, m_hw) if m is not None]
        idx_leaf = 0
        idx_glass = 0
        idx_hw = (len(leaf_mats) - 1) if m_hw is not None else 0
    else:
        leaf_mats = [m for m in (m_leaf, m_glass, m_hw) if m is not None]
        idx_leaf = 0
        idx_glass = 1 if (m_glass is not None and len(leaf_mats) > 1) else 0
        idx_hw = (len(leaf_mats) - 1) if m_hw is not None else 0
    if not leaf_mats:
        leaf_mats = None

    leaf_obs: list[bpy.types.Object] = []
    glass_leaf_obs: list[bpy.types.Object] = []
    hardware_obs: list[bpy.types.Object] = []
    socket_obs: list[bpy.types.Object] = []
    hinge_metas: list[dict[str, Any]] = []
    actions: list[bpy.types.Action] = []

    y_rel_leaf = y_leaf_center - y_hinge_pin  # Leaf body offset relative to hinge pin at y=0
    y0_leaf = y_rel_leaf - 0.5 * leaf_t
    y1_leaf = y_rel_leaf + 0.5 * leaf_t

    for leaf_idx, (leaf_name, x_jamb_local, dir_x, add_astragal) in enumerate(leaf_specs):
        bm_lf = bmesh.new()
        bm_lg = bmesh.new() if use_sep_glass else None
        bm_hw = bmesh.new()
        # Local X runs from hinge pin (x=0) out along `dir_x`:
        # Leave exact 3 mm reveal gap from jamb at x = 0..dir_x*reveal
        xa = dir_x * reveal
        xb = dir_x * (reveal + leaf_w)
        x_lo, x_hi = min(xa, xb), max(xa, xb)
        z_lo = undercut
        z_hi = undercut + leaf_h

        # Overlapping 12 mm T-astragal lip on double-door passive leaf meeting stile (overlaps stile face by 12 mm
        # AND projects 6 mm proud outside the leaf face -> 100% manifold 0 non-manifold edges, 0.0 mm leaf clipping!)
        ast_x0 = min(xb - dir_x * 0.012, xb + dir_x * 0.012)
        ast_x1 = max(xb - dir_x * 0.012, xb + dir_x * 0.012)
        rail_inset_y = 0.010
        if outswing:
            ast_y0, ast_y1 = y0_leaf - 0.006, y0_leaf
        else:
            ast_y0, ast_y1 = y1_leaf, y1_leaf + 0.006

        if style_low == "glazed":
            stile_w = min(0.090, leaf_w * 0.16)
            top_rail = 0.105
            bot_rail = 0.210
            z_mid_bar = 1.00
            rail_y0, rail_y1 = y0_leaf + rail_inset_y, y1_leaf - rail_inset_y

            # 1-island Monolithic Pure-Quad Glazed Door Leaf (stiles + rails + mid bar + optional T-astragal!)
            lf_xs_raw = [x_lo, x_lo + stile_w, x_hi - stile_w, x_hi]
            if add_astragal:
                lf_xs_raw.extend((ast_x0, ast_x1))
            lf_ys_raw = [y0_leaf, rail_y0, rail_y1, y1_leaf]
            if add_astragal:
                lf_ys_raw.extend((ast_y0, ast_y1))
            lf_zs_raw = [
                z_lo, z_lo + bot_rail,
                z_mid_bar - 0.024, z_mid_bar + 0.024,
                z_hi - top_rail, z_hi,
            ]
            lf_xs = arch._dedupe_sorted_ticks(lf_xs_raw)
            lf_ys = arch._dedupe_sorted_ticks(lf_ys_raw)
            lf_zs = arch._dedupe_sorted_ticks(lf_zs_raw)
            lf_cells: dict[tuple[int, int, int], int] = {}
            for ix in range(len(lf_xs) - 1):
                xc = 0.5 * (lf_xs[ix] + lf_xs[ix + 1])
                in_stile_x = (x_lo <= xc <= x_lo + stile_w) or (x_hi - stile_w <= xc <= x_hi)
                in_body_x = (x_lo <= xc <= x_hi)
                in_ast_x = add_astragal and (ast_x0 <= xc <= ast_x1)
                for iy in range(len(lf_ys) - 1):
                    yc = 0.5 * (lf_ys[iy] + lf_ys[iy + 1])
                    in_full_y = (y0_leaf <= yc <= y1_leaf)
                    in_rail_y = (rail_y0 <= yc <= rail_y1)
                    in_ast_y = add_astragal and (ast_y0 <= yc <= ast_y1)
                    for iz in range(len(lf_zs) - 1):
                        zc = 0.5 * (lf_zs[iz] + lf_zs[iz + 1])
                        in_rail_z = (
                            (z_lo <= zc <= z_lo + bot_rail)
                            or (z_hi - top_rail <= zc <= z_hi)
                            or (z_mid_bar - 0.024 <= zc <= z_mid_bar + 0.024)
                        )
                        if in_stile_x and in_full_y:
                            lf_cells[(ix, iy, iz)] = idx_leaf
                        elif in_body_x and in_rail_y and in_rail_z:
                            lf_cells[(ix, iy, iz)] = idx_leaf
                        elif in_ast_x and in_ast_y:
                            lf_cells[(ix, iy, iz)] = idx_leaf
            arch._emit_cell_grid_bmesh(bm_lf, lf_xs, lf_ys, lf_zs, lf_cells, clean_coplanar_loops=True)

            # Tempered insulated glazing pane (10 mm thick, recessed into stiles & rails by 6 mm -> zero daylight leaks!)
            quadflow.add_box_bounds(
                bm_lg if bm_lg is not None else bm_lf,
                x_lo + stile_w - 0.006, x_hi - stile_w + 0.006,
                y_rel_leaf - 0.005, y_rel_leaf + 0.005,
                z_lo + bot_rail - 0.006, z_hi - top_rail + 0.006,
                mat_idx=0 if bm_lg is not None else idx_glass,
            )

            # Sculpted bent-U tubular stainless pull handle (exterior) + horizontal tubular push bar (interior)
            # Zero overlapping cylinders! Seated cleanly flush (`0.3 mm` kerf -> 0 clipping, 0 floating!)
            x_pull = xb - dir_x * (stile_w * 0.55)
            y_ext = y1_leaf + 0.0003
            y_int = y0_leaf - 0.0003
            quadflow.add_spline_tube(
                bm_hw,
                [
                    (x_pull, y_ext, 0.90),
                    (x_pull, y_ext + 0.056, 0.90),
                    (x_pull, y_ext + 0.056, 1.24),
                    (x_pull, y_ext, 1.24),
                ],
                0.013,
                segs=hw_segs,
                mat_idx=0,
                cap_ends=True,
                fillet_radius=0.022,
            )
            x_pb0 = x_lo + stile_w * 0.55
            x_pb1 = x_hi - stile_w * 0.55
            quadflow.add_spline_tube(
                bm_hw,
                [
                    (x_pb0, y_int, 1.00),
                    (x_pb0, y_int - 0.056, 1.00),
                    (x_pb1, y_int - 0.056, 1.00),
                    (x_pb1, y_int, 1.00),
                ],
                0.013,
                segs=hw_segs,
                mat_idx=0,
                cap_ends=True,
                fillet_radius=0.022,
            )
        else:
            # 1-island Monolithic Pure-Quad Commercial Flush Steel Service Door (+ optional welded T-astragal!)
            # Kickplates & commercial hardware mount cleanly on `bm_hw` (0.3 mm kerf -> 0 micro-ticks, ~80-tri leaf!)
            x_hdl = xb - dir_x * 0.075
            x_cb0 = x_lo + 0.08
            x_cb1 = x_hi - 0.08
            lf_xs_raw = [x_lo, x_hi]
            if add_astragal:
                lf_xs_raw.extend((ast_x0, ast_x1))
            lf_ys_raw = [y0_leaf, y1_leaf]
            if add_astragal:
                lf_ys_raw.extend((ast_y0, ast_y1))
            lf_zs_raw = [z_lo, z_hi]
            lf_xs = arch._dedupe_sorted_ticks(lf_xs_raw)
            lf_ys = arch._dedupe_sorted_ticks(lf_ys_raw)
            lf_zs = arch._dedupe_sorted_ticks(lf_zs_raw)
            lf_cells = {}
            for ix in range(len(lf_xs) - 1):
                xc = 0.5 * (lf_xs[ix] + lf_xs[ix + 1])
                in_body_x = (x_lo <= xc <= x_hi)
                in_ast_x = add_astragal and (ast_x0 <= xc <= ast_x1)
                for iy in range(len(lf_ys) - 1):
                    yc = 0.5 * (lf_ys[iy] + lf_ys[iy + 1])
                    in_full_y = (y0_leaf <= yc <= y1_leaf)
                    in_ast_y = add_astragal and (ast_y0 <= yc <= ast_y1)
                    for iz in range(len(lf_zs) - 1):
                        if in_body_x and in_full_y:
                            lf_cells[(ix, iy, iz)] = idx_leaf
                        elif in_ast_x and in_ast_y:
                            lf_cells[(ix, iy, iz)] = idx_leaf
            arch._emit_cell_grid_bmesh(bm_lf, lf_xs, lf_ys, lf_zs, lf_cells, clean_coplanar_loops=True)

            # Protective stainless kickplates on both sides (flush 0.3 mm kerf -> ZERO z-fighting & ZERO overlap!)
            y_ext = y1_leaf + 0.0003
            y_int = y0_leaf - 0.0003
            quadflow.add_box_bounds(
                bm_hw, x_lo + 0.020, x_hi - 0.020, y_ext, y_ext + 0.0035, z_lo + 0.012, z_lo + 0.22,
                mat_idx=0, bevel=0.001, bevel_segments=b_segs,
            )
            quadflow.add_box_bounds(
                bm_hw, x_lo + 0.020, x_hi - 0.020, y_int - 0.0035, y_int, z_lo + 0.012, z_lo + 0.22,
                mat_idx=0, bevel=0.001, bevel_segments=b_segs,
            )

            # Exterior commercial escutcheon + bent-L tubular lever handle + deadbolt cylinder (zero overlap!)
            quadflow.add_box_bounds(
                bm_hw, x_hdl - 0.024, x_hdl + 0.024, y_ext, y_ext + 0.008, 0.94, 1.14,
                mat_idx=0, bevel=0.002, bevel_segments=b_segs,
            )
            quadflow.add_spline_tube(
                bm_hw,
                [
                    (x_hdl, y_ext + 0.0094, 1.00),
                    (x_hdl, y_ext + 0.056, 1.00),
                    (x_hdl - dir_x * 0.115, y_ext + 0.056, 1.00),
                ],
                0.010,
                segs=hw_segs,
                mat_idx=0,
                cap_ends=True,
                fillet_radius=0.016,
            )
            quadflow.add_cylinder(
                bm_hw, (x_hdl, y_ext + 0.0094, 1.10), (x_hdl, y_ext + 0.023, 1.10),
                0.014, 0.013, segs=hw_segs, mat_idx=0,
            )
            # Interior panic crash bar (beveled housing + separated push pad, zero intra-mesh overlap & 0 back-to-back!)
            quadflow.add_box_bounds(
                bm_hw, x_cb0, x_cb1, y_int - 0.036, y_int, 0.96, 1.03,
                mat_idx=0, bevel=0.004, bevel_segments=b_segs,
            )
            quadflow.add_box_bounds(
                bm_hw, x_cb0 + 0.04, x_cb1 - 0.04, y_int - 0.066, y_int - 0.0375, 0.972, 1.018,
                mat_idx=0, bevel=0.005, bevel_segments=b_segs,
            )

        # 3 machined commercial barrel hinge knuckles along hinge edge (zero overlap, snug to leaf & frame!)
        y_knuckle = 0.0035 if outswing else -0.0035
        for z_h in (0.28, 0.5 * leaf_h, leaf_h - 0.24):
            quadflow.add_cylinder(
                bm_hw, (0.0, y_knuckle, z_h - 0.052), (0.0, y_knuckle, z_h + 0.052),
                0.0085, 0.0085, segs=hw_segs, mat_idx=0,
            )

        quadflow.ensure_all_islands_outward(bm_lf)
        # Prune unused material slots on the leaf mesh (hardware moved to `*_Hardware`, zero unused-slot warnings!)
        leaf_mats_pruned = leaf_mats
        if leaf_mats:
            used_idxs = sorted({int(f.material_index) for f in bm_lf.faces if 0 <= int(f.material_index) < len(leaf_mats)})
            if used_idxs and len(used_idxs) < len(leaf_mats):
                remap_m = {old_i: new_i for new_i, old_i in enumerate(used_idxs)}
                for f in bm_lf.faces:
                    f.material_index = remap_m.get(int(f.material_index), 0)
                leaf_mats_pruned = [leaf_mats[i] for i in used_idxs]
        leaf_me = quadflow.finalize_mesh_data(
            bm_lf, leaf_name, mats=leaf_mats_pruned, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=False
        )
        leaf_ob = bpy.data.objects.new(leaf_name, leaf_me)
        hinge_world = xf_opening @ Vector((x_jamb_local, y_hinge_pin, 0.0))
        leaf_ob.location = hinge_world
        leaf_ob.rotation_euler = (0.0, 0.0, yaw)
        leaf_ob.scale = (1.0, 1.0, 1.0)
        _tag_hinged_door_meta(leaf_ob, "leaf")
        leaf_ob["vf_door_leaf"] = True
        leaf_ob["vf_hinge_axis"] = "+Z"
        leaf_ob["vf_movable"] = True
        leaf_ob["vf_asset_set"] = asset_set
        leaf_ob["vf_detail_class"] = "hero_prop"
        leaf_ob["vf_door_style"] = style_low
        leaf_ob["vf_door_swing_dir"] = 1 if outswing else -1
        leaf_ob["vf_door_leaf_width"] = float(leaf_w)
        leaf_ob["vf_door_meeting_gap"] = float(meeting_gap if double else 0.0)
        col.objects.link(leaf_ob)
        from . import geo as vf_geo
        vf_geo.apply_smooth_rounded_shading(leaf_ob, split_angle_deg=35.0, weighted_normal_weight=50, keep_sharp=False)
        leaf_obs.append(leaf_ob)

        if len(bm_hw.faces) > 0:
            quadflow.ensure_all_islands_outward(bm_hw)
            hw_suffix = f"_{'L' if leaf_idx == 0 else 'R'}" if double else ""
            hw_name = f"{name}_Hardware{hw_suffix}"
            hw_mats = [m_hw or m_leaf or m_frame] if (m_hw or m_leaf or m_frame) is not None else None
            hw_me = quadflow.finalize_mesh_data(
                bm_hw, hw_name, mats=hw_mats, smooth=True, sharp_angle=35.0, auto_uv=True, triangulate=False
            )
            hw_ob = bpy.data.objects.new(hw_name, hw_me)
            hw_ob.parent = leaf_ob
            hw_ob.matrix_parent_inverse = Matrix.Identity(4)
            hw_ob.location = (0.0, 0.0, 0.0)
            hw_ob.rotation_euler = (0.0, 0.0, 0.0)
            hw_ob.scale = (1.0, 1.0, 1.0)
            hw_ob["vf_door_hardware"] = True
            hw_ob["vf_parent_door_leaf"] = leaf_name
            hw_ob["vf_movable"] = True
            hw_ob["vf_asset_set"] = asset_set
            hw_ob["vf_detail_class"] = "secondary_prop"
            col.objects.link(hw_ob)
            vf_geo.apply_smooth_rounded_shading(hw_ob, split_angle_deg=35.0, weighted_normal_weight=50, keep_sharp=False)
            hardware_obs.append(hw_ob)
        else:
            bm_hw.free()

        if bm_lg is not None:
            if len(bm_lg.faces) > 0:
                quadflow.ensure_all_islands_outward(bm_lg)
                lg_name = f"{leaf_name}_Glass"
                lg_me = quadflow.finalize_mesh_data(
                    bm_lg, lg_name, mats=[m_glass], smooth=False, sharp_angle=35.0, auto_uv=True
                )
                lg_ob = bpy.data.objects.new(lg_name, lg_me)
                lg_ob.parent = leaf_ob
                lg_ob.matrix_parent_inverse = Matrix.Identity(4)
                lg_ob.location = (0.0, 0.0, 0.0)
                lg_ob.rotation_euler = (0.0, 0.0, 0.0)
                lg_ob.scale = (1.0, 1.0, 1.0)
                lg_ob["sc_part"] = lg_name
                lg_ob["sc_role"] = "glass"
                lg_ob["vf_door_id"] = str(name)
                lg_ob["vf_door_role"] = "leaf_glass"
                lg_ob["vf_door_leaf_glass"] = True
                lg_ob["vf_parent_door_leaf"] = leaf_name
                lg_ob["vf_parent_window"] = leaf_name
                lg_ob["vf_window_role"] = "glass"
                lg_ob["vf_arch_role"] = "glass"
                lg_ob["vf_opening_id"] = str(opening.name)
                lg_ob["vf_detail_class"] = "glazing"
                lg_ob["vf_asset_set"] = "glazing"
                lg_ob["vf_movable"] = True
                col.objects.link(lg_ob)
                leaf_ob["vf_glass_object"] = lg_name
                glass_leaf_obs.append(lg_ob)
            else:
                bm_lg.free()

        # Compute signed swing rotation around +Z so leaf swings outward (into +Y_out) or inward (-Y_out):
        # Right-hand rule around +Z: rotating (+X) by +90 deg swings toward (+Y_out)!
        # Rotating (-X) by -90 deg swings toward (+Y_out)!
        # Therefore swing sign = (+1 if dir_x > 0 else -1) * (+1 if outswing else -1).
        swing_sign = (1.0 if dir_x > 0 else -1.0) * (1.0 if outswing else -1.0)
        open_rad = swing_sign * math.radians(abs(float(open_angle_deg)))

        # Roblox Socket + HingeConstraint manifest record
        sock_name = f"Hinge_{leaf_name}"
        sock_ob = core.socket(
            sock_name, col, location=hinge_world, rotation=(0.0, 0.0, yaw),
            parent_part=frame_ob.name, hinge_only=True,
        )
        socket_obs.append(sock_ob)
        ang_a, ang_b = sorted((0.0, swing_sign * abs(float(open_angle_deg))))
        hinge_metas.append(
            {
                "name": f"Hinge_{leaf_name}",
                "socket": sock_name,
                "part0": frame_ob.name,
                "part1": leaf_name,
                "actuator": "Servo",
                "lower": round(ang_a, 2),
                "upper": round(ang_b, 2),
                "speed": 3.0,
                "torque": 5e5,
                "opening_name": opening.name,
            }
        )

        # Blender 5.2/5.3 Slotted Action (`Door_Open`)
        if animate:
            act_name = f"{leaf_name}_Door_Open"
            act, slot = _ensure_slotted_action(leaf_ob, act_name)
            leaf_ob.rotation_mode = "XYZ"
            for frame_i, frac in ((1, 0.0), (15, 0.35), (30, 0.85), (40, 1.0)):
                leaf_ob.rotation_euler = (0.0, 0.0, yaw + open_rad * frac)
                leaf_ob.keyframe_insert(data_path="rotation_euler", frame=frame_i)
            for fc in _action_fcurves(act, slot):
                for kp in fc.keyframe_points:
                    kp.interpolation = "BEZIER"
            _push_action_to_nla(leaf_ob, act, slot, act_name, 1, 40, mute=True)
            # Reset resting door cleanly to closed pose (0 deg)
            leaf_ob.animation_data.action = None
            leaf_ob.rotation_euler = (0.0, 0.0, yaw)
            actions.append(act)

    return {
        "name": name,
        "opening": opening,
        "frame": frame_ob,
        "leaves": leaf_obs,
        "glass_leaves": glass_leaf_obs,
        "hardware": hardware_obs,
        "sockets": socket_obs,
        "hinges": hinge_metas,
        "actions": actions,
    }


# ---------------------------------------------------------------------------
# SectionalTrackPath & Animated Rigid-Panel Sectional Overhead Bay Doors
# ---------------------------------------------------------------------------

class SectionalTrackPath:
    """Exact C1 piecewise-analytical overhead garage door track (Vertical -> Circular Elbow -> Horizontal).

    Local track coordinates:
      - `y = 0` is vertical roller centerline; `-y` runs INTO the garage interior.
      - `z = 0` is floor sill datum (`z_floor`).
      - Vertical run `s in [0, L_vert]` rises to `z_elb = L_vert` (`>= opening_height + head_overlap` so
        at `open_fraction = 0.0` every panel sits 100% vertical, sealed flush at floor AND header!).
      - Quarter-circle elbow `s in [L_vert, L_vert + pi*r_elbow/2]` sweeps into `-y`.
      - Horizontal overhead track runs into `-y` at `z_ovh = L_vert + r_elbow`.
    """

    def __init__(
        self,
        opening_height: float,
        panel_count: int = 5,
        r_elbow: float = 0.42,
        *,
        head_overlap: float = 0.02,
        vertical_lift_extra: float = 0.0,
        max_z_overhead: float | None = None,
        z_floor: float = 0.0,
    ) -> None:
        self.z_floor = float(z_floor)
        self.opening_height = max(1.8, float(opening_height))
        self.panel_count = max(2, int(panel_count))
        self.head_overlap = max(0.0, float(head_overlap))
        self.door_height = self.opening_height + self.head_overlap
        self.panel_height = self.door_height / self.panel_count
        self.L_vert = self.door_height + max(0.0, float(vertical_lift_extra))
        r_elb = max(0.22, float(r_elbow))
        if max_z_overhead is not None:
            avail = float(max_z_overhead) - self.z_floor - self.L_vert
            if avail > 0.22:
                r_elb = min(r_elb, avail)
        self.r_elbow = r_elb
        self.L_arc = 0.5 * math.pi * self.r_elbow
        self.z_overhead_local = self.L_vert + self.r_elbow
        self.z_overhead_world = self.z_floor + self.z_overhead_local
        # Full open puts bottom of panel 0 cleanly overhead past elbow (zero bay obstruction)
        self.d_max = self.L_vert + self.L_arc + 0.12

    def eval_local(self, s: float) -> tuple[float, float]:
        """Evaluate `(y_local, z_local)` at arc-length `s >= 0`."""
        s = max(0.0, float(s))
        if s <= self.L_vert:
            return 0.0, s
        if s <= self.L_vert + self.L_arc:
            theta = (s - self.L_vert) / self.r_elbow
            return -self.r_elbow * (1.0 - math.cos(theta)), self.L_vert + self.r_elbow * math.sin(theta)
        u = s - (self.L_vert + self.L_arc)
        return -self.r_elbow - u, self.L_vert + self.r_elbow

    def solve_panels(self, open_fraction: float) -> list[dict[str, Any]]:
        """Solve exact rigid-chord panel kinematics via 36-step bisection (`||p_top - p_bot|| == H_p < 1e-9 m`).

        Returns list of `panel_count` dicts with `index`, `s_bot`, `s_top`, `p_bot` (Vector),
        `p_top` (Vector), `pitch_rad` (rotation around local +X), and `chord_len`.
        """
        frac = max(0.0, min(1.0, float(open_fraction)))
        s_cur = frac * self.d_max
        hp = self.panel_height
        out: list[dict[str, Any]] = []

        for idx in range(self.panel_count):
            yb, zb = self.eval_local(s_cur)
            # Bracket s_top: by triangle inequality s_top >= s_cur + hp
            lo = s_cur + hp
            hi = s_cur + hp * 1.6
            while True:
                yt, zt = self.eval_local(hi)
                if math.hypot(yt - yb, zt - zb) >= hp:
                    break
                hi += hp * 0.5
            # Bisection to < 1e-11 m
            for _ in range(36):
                mid = 0.5 * (lo + hi)
                ym, zm = self.eval_local(mid)
                if math.hypot(ym - yb, zm - zb) < hp:
                    lo = mid
                else:
                    hi = mid
            s_top = 0.5 * (lo + hi)
            yt, zt = self.eval_local(s_top)
            dy = yt - yb
            dz = zt - zb
            # R_x(+pitch) @ (0, 0, hp) == (0, -hp*sin(pitch), +hp*cos(pitch)) == (0, dy, dz)
            pitch = math.atan2(-dy, dz)
            out.append(
                {
                    "index": idx,
                    "s_bot": s_cur,
                    "s_top": s_top,
                    "p_bot": Vector((0.0, yb, zb)),
                    "p_top": Vector((0.0, yt, zt)),
                    "pitch_rad": pitch,
                    "chord_len": math.hypot(dy, dz),
                }
            )
            s_cur = s_top
        return out

    def sample_track_polyline(self, arc_segs: int = 16, extra_horiz: float = 0.35) -> list[tuple[float, float]]:
        """Return ordered `(y_local, z_local)` centerline points for sweeping steel J-tracks."""
        pts: list[tuple[float, float]] = [(0.0, 0.0), (0.0, self.L_vert)]
        n_a = max(6, int(arc_segs))
        for k in range(1, n_a + 1):
            theta = 0.5 * math.pi * (k / n_a)
            pts.append((-self.r_elbow * (1.0 - math.cos(theta)), self.L_vert + self.r_elbow * math.sin(theta)))
        horiz_end = -(self.r_elbow + self.door_height + max(0.2, float(extra_horiz)))
        pts.append((horiz_end, self.z_overhead_local))
        return pts

    def to_metadata(self, *, opening_name: str, track_origin_world: Vector, yaw_rad: float, width: float) -> dict[str, Any]:
        return {
            "opening_name": opening_name,
            "z_floor": round(self.z_floor, 5),
            "z_bay_top": round(self.z_floor + self.opening_height, 5),
            "z_overhead": round(self.z_overhead_world, 5),
            "r_elbow": round(self.r_elbow, 5),
            "L_vert": round(self.L_vert, 5),
            "d_max": round(self.d_max, 5),
            "panel_count": self.panel_count,
            "panel_height": round(self.panel_height, 5),
            "door_height": round(self.door_height, 5),
            "door_width": round(float(width), 5),
            "track_origin_blender": [round(c, 5) for c in track_origin_world],
            "yaw_rad": round(float(yaw_rad), 6),
        }


def pose_sectional_bay_door(
    arm_ob: bpy.types.Object,
    open_fraction: float,
    track: SectionalTrackPath | None = None,
    prev_quats: dict[str, Quaternion] | None = None,
) -> list[dict[str, Any]]:
    """Apply exact rigid-chord panel pose at `open_fraction in [0, 1]` to a sectional bay door Armature."""
    if track is None:
        raw_meta = arm_ob.get("vf_bay_door_meta_json")
        if not raw_meta:
            raise ValueError(f"Armature {arm_ob.name!r} is missing 'vf_bay_door_meta_json'.")
        meta = json.loads(str(raw_meta))
        track = SectionalTrackPath(
            opening_height=float(meta["z_bay_top"]) - float(meta["z_floor"]),
            panel_count=int(meta["panel_count"]),
            r_elbow=float(meta["r_elbow"]),
            head_overlap=float(meta["door_height"]) - (float(meta["z_bay_top"]) - float(meta["z_floor"])),
            vertical_lift_extra=float(meta["L_vert"]) - float(meta["door_height"]),
            z_floor=float(meta["z_floor"]),
        )

    states = track.solve_panels(open_fraction)
    hp = track.panel_height
    for st in states:
        idx = st["index"]
        bname = f"Bone_Panel_{idx + 1:02d}"
        pb = arm_ob.pose.bones.get(bname)
        db = arm_ob.data.bones.get(bname)
        if pb is None or db is None:
            continue
        m_rest = db.matrix_local.copy()
        m_delta = (
            Matrix.Translation(st["p_bot"])
            @ Matrix.Rotation(st["pitch_rad"], 4, "X")
            @ Matrix.Translation((0.0, 0.0, -idx * hp))
        )
        m_basis = m_rest.inverted() @ m_delta @ m_rest
        loc, quat, _scl = m_basis.decompose()
        if prev_quats is not None:
            pq = prev_quats.get(bname)
            if pq is not None and pq.dot(quat) < 0.0:
                quat = -quat
            prev_quats[bname] = quat.copy()
        pb.rotation_mode = "QUATERNION"
        pb.location = loc
        pb.rotation_quaternion = quat
        pb.scale = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()
    return states


def build_sectional_bay_door(
    col: bpy.types.Collection,
    opening: arch.OpeningRecord,
    name: str,
    *,
    panel_count: int = 5,
    r_elbow: float = 0.42,
    open_fraction: float = 0.0,
    mats: Any = None,
    detail_tier: str | dict[str, Any] | None = None,
    animate: bool = True,
    glazed_from_panel: int = 1,
    window_cols: int = 4,
    max_z_overhead: float | None = None,
    asset_set: str = "architecture_doors",
) -> dict[str, Any]:
    """Build a rigid-panel animated sectional overhead bay door locked to `opening`.

    Produces:
      1. `<name>_TrackAndOpener`: stationary steel J-tracks, curved elbows, overhead rails, torsion shaft/springs & opener.
      2. `<name>_Armature`: `Root` + `Bone_Panel_01..0N` (distinct from mesh names -> Roblox-safe).
      3. `<name>_Frame`: skinned rigid-panel aluminum frame mesh (100% 1-bone weights per panel).
      4. `<name>_Glass`: separate skinned glass mesh (`sc_role='glass'`, 100% 1-bone weights per panel).
      5. Blender 5.2/5.3 Slotted Actions (`<name>_Open`, `<name>_Close`, frames `1..60`) pushed to NLA tracks.
      6. `vf_bay_door_meta` dict stored on Armature & returned for Roblox `manifest.json` + `studio_setup.luau`.
    """
    if not isinstance(opening, arch.OpeningRecord):
        raise TypeError("build_sectional_bay_door requires a real OpeningRecord from WallShellBuilder.")

    tier = detail.resolve_detail_tier(detail_tier) if detail_tier is not None else detail.get_active_tier()
    arc_segs = tier.resolve_segs("fillet")
    cyl_segs = tier.resolve_segs("tube")
    b_segs = tier.resolve_segs("bevel")
    m_frame, m_track, m_glass, m_rubber = _resolve_door_mats(mats)
    if isinstance(mats, dict):
        m_track = mats.get("track", mats.get("steel", m_frame))
        m_rubber = mats.get("rubber", mats.get("seal", m_track))

    x_dir, y_out, _z_up, yaw = _opening_frame(opening)
    wall_t = float(opening.wall_t)
    w_open = float(opening.width)
    h_open = float(opening.height)

    # Door sits just behind interior wall face, overlapping side jambs by 25 mm each side & header by 20 mm.
    # Real sectional doors mount hinges/rollers on the BACK face (`y=0`) with panel body FORWARD (`y in [0, +panel_t]`),
    # so bending backward into `-Y` around `r_elbow` OPENS the exterior joint with ZERO elbow-pinch z-fighting!
    panel_t = 0.044
    track_inset = panel_t + 0.010  # 10 mm clear behind interior wall face when vertical (y_f1 = +0.044)
    track_origin = opening.origin_sill - y_out * (0.5 * wall_t + track_inset)
    xf_track = Matrix.Translation(track_origin) @ Matrix.Rotation(yaw, 4, "Z")

    track = SectionalTrackPath(
        opening_height=h_open,
        panel_count=panel_count,
        r_elbow=r_elbow,
        head_overlap=0.020,
        max_z_overhead=max_z_overhead,
        z_floor=opening.z_sill,
    )
    door_w = w_open + 0.050  # 25 mm weather-seal overlap on left & right interior jambs
    hw = 0.5 * door_w
    hp = track.panel_height
    n_panels = track.panel_count

    # 1. Stationary Tracks, Curved Elbows, Torsion Shaft, Drums & Overhead Opener
    #    Every bracket embeds 4 mm cleanly into wall (<= 8 mm pairwise clip limit) & tracks use authentic
    #    hollow open-inward C-channel steel profiles swept with exact planar YZ frames (0.000 mm Z-drift,
    #    0.000 mm roller clipping inside the channel!).
    bm_tr = bmesh.new()
    track_yz = track.sample_track_polyline(arc_segs=arc_segs, extra_horiz=0.45)
    # Lift steel J-track bottom 4 mm above concrete slab (real washdown rust clearance + zero floor back-to-back!)
    track_yz_steel = [(track_yz[0][0], max(0.004, track_yz[0][1]))] + list(track_yz[1:])
    # 8-vert open-inward C-channel steel track profile in `(u_out, n_inplane)`:
    #   roller wheel spans `u_out in [-0.010, +0.010]`, `n_inplane in [-0.0265, +0.0135]`,
    #   riding strictly INSIDE the hollow 6 mm steel channel (`u_out < +0.013`, `n in [-0.029, +0.016]`) -> 0.0 mm clip!
    c_prof = [
        (-0.004, -0.035),
        (0.019, -0.035),
        (0.019, 0.022),
        (-0.004, 0.022),
        (-0.004, 0.016),
        (0.013, 0.016),
        (0.013, -0.029),
        (-0.004, -0.029),
    ]
    y_end = track_yz[-1][0]
    z_torsion = track.z_overhead_local + 0.14
    z_op = track.z_overhead_local + 0.28
    y_op_end = y_end - 0.22
    kerf = 0.0014  # 1.4 mm mechanical clearance (> 1.0 mm back-to-back eps, < 2.0 mm float tol, 0 BVH overlaps!)
    wall_tuck = 0.004  # 4 mm flush masonry seating (<= 8 mm pairwise clipping budget, 0 mm gap!)

    def _sweep_planar_yz_c_track(bm_dst: bmesh.types.BMesh, tx_c: float, sx_sign: float) -> None:
        """Sweep open-inward C-channel strictly in the YZ plane (`0.0000 mm` Z-drift, 3-quad caps)."""
        n_pts = len(track_yz_steel)
        if n_pts < 2:
            return
        # Exact 2D YZ edge tangents & normals (`+Y` on vertical run, `+Z` on horizontal run!)
        e_tans: list[tuple[float, float]] = []
        e_nrms: list[tuple[float, float]] = []
        for i in range(n_pts - 1):
            dy = track_yz_steel[i + 1][0] - track_yz_steel[i][0]
            dz = track_yz_steel[i + 1][1] - track_yz_steel[i][1]
            el = max(1e-9, math.hypot(dy, dz))
            ty, tz = dy / el, dz / el
            e_tans.append((ty, tz))
            e_nrms.append((tz, -ty))
        rings_c: list[list[bmesh.types.BMVert]] = []
        for i in range(n_pts):
            py, pz = track_yz_steel[i]
            if i == 0:
                ny, nz = e_nrms[0]
                m_sc = 1.0
            elif i == n_pts - 1:
                ny, nz = e_nrms[-1]
                m_sc = 1.0
            elif abs(e_nrms[i][0]) < 1e-6:
                # Tangent joint entering horizontal overhead rail -> lock exact `+Z` normal (`0.000 mm` Z-drift!)
                ny, nz = e_nrms[i]
                m_sc = 1.0
            elif abs(e_nrms[i - 1][1]) < 1e-6:
                # Tangent joint leaving vertical run -> lock exact `+Y` normal (`0.000 mm` Y-drift!)
                ny, nz = e_nrms[i - 1]
                m_sc = 1.0
            else:
                n0y, n0z = e_nrms[i - 1]
                n1y, n1z = e_nrms[i]
                by, bz = n0y + n1y, n0z + n1z
                bl = math.hypot(by, bz)
                if bl < 1e-7:
                    ny, nz, m_sc = n1y, n1z, 1.0
                else:
                    ny, nz = by / bl, bz / bl
                    m_sc = 1.0 / max(0.35, ny * n0y + nz * n0z)
            rg = [
                bm_dst.verts.new((tx_c + sx_sign * u_o, py + ny * (n_v * m_sc), pz + nz * (n_v * m_sc)))
                for u_o, n_v in c_prof
            ]
            rings_c.append(rg)
        tr_faces: list[bmesh.types.BMFace] = []
        np_c = len(c_prof)
        for i in range(n_pts - 1):
            r0, r1 = rings_c[i], rings_c[i + 1]
            for p in range(np_c):
                pn = (p + 1) % np_c
                f = bm_dst.faces.new((r0[p], r1[p], r1[pn], r0[pn]))
                f.material_index = 0
                tr_faces.append(f)
        # 3 pure convex mitered trapezoid end-caps per open end (`0` tris, `0` slivers, `0.0 deg` rim tilt!)
        for end_r, rev_c in ((rings_c[0], True), (rings_c[-1], False)):
            for vs_q in ((end_r[0], end_r[1], end_r[6], end_r[7]), (end_r[1], end_r[2], end_r[5], end_r[6]), (end_r[2], end_r[3], end_r[4], end_r[5])):
                fc = bm_dst.faces.new(tuple(reversed(vs_q)) if rev_c else vs_q)
                fc.material_index = 0
                tr_faces.append(fc)
        if quadflow._island_signed_volume(bm_dst.verts, tr_faces) < -1e-11:
            bmesh.ops.reverse_faces(bm_dst, faces=tr_faces)
        for f in tr_faces:
            f.normal_update()
        quadflow._apply_uv_rect_to_faces(bm_dst, tr_faces, "UVMap")

    for sx in (-1.0, 1.0):
        tx = sx * (hw + 0.036)
        _sweep_planar_yz_c_track(bm_tr, tx, sx)
        x_ch0, x_ch1 = min(tx + sx * (-0.004), tx + sx * 0.019), max(tx + sx * (-0.004), tx + sx * 0.019)
        x_ch_mid = 0.5 * (x_ch0 + x_ch1)
        # Wall mounting angle brackets: flush behind vertical C-track (`+0.022 + kerf -> wall + 4 mm`)
        for zb in (0.45, 1.45, 2.45, max(2.6, track.L_vert - 0.15)):
            if zb < track.L_vert:
                quadflow.add_box_bounds(
                    bm_tr,
                    x_ch0, x_ch1,
                    0.022 + kerf, track_inset + wall_tuck,
                    zb - 0.04, zb + 0.04,
                    mat_idx=0, bevel=0.002, bevel_segments=b_segs,
                )
        # Overhead horizontal track hanger drop-struts: seated flush ATOP horizontal C-track & BELOW crossbar!
        for yh in (-track.r_elbow - 0.6, 0.5 * (-track.r_elbow + y_end), y_end + 0.12):
            quadflow.add_box_bounds(
                bm_tr, x_ch_mid - 0.011, x_ch_mid + 0.011, yh - 0.012, yh + 0.012,
                track.z_overhead_local + 0.022 + kerf, z_op + 0.075 - kerf,
                mat_idx=0, bevel=0.002, bevel_segments=b_segs,
            )

    # Rear steel overhead stabilizer crossbar tying left/right track hangers directly to opener mount (ZERO floating opener!)
    y_tie = y_end + 0.12
    quadflow.add_box_bounds(
        bm_tr, -(hw + 0.056), hw + 0.056, y_tie - 0.018, y_tie + 0.018,
        z_op + 0.075, z_op + 0.115, mat_idx=0, bevel=0.002, bevel_segments=b_segs,
    )
    # Torsion spring shaft (segmented cleanly between bearings, springs & cable drums -> ZERO overlap!),
    # strictly ABOVE overhead door sweep & clear of interior header wall (`65 mm` cable drum + 7 mm clearance -> 0 clip!)
    y_torsion = track_inset - 0.072
    # Center bearing plate (embeds 4 mm cleanly into interior header wall -> 0 gap, <= 8 mm clip limit!)
    quadflow.add_box_bounds(
        bm_tr, -0.055, 0.055, y_torsion - 0.035, track_inset + wall_tuck, z_torsion - 0.070, z_torsion + 0.070, mat_idx=0, bevel=0.003, bevel_segments=b_segs
    )
    for sx in (-1.0, 1.0):
        # Short shaft stub from center bearing plate -> torsion spring
        quadflow.add_cylinder(
            bm_tr, (sx * (0.055 + kerf), y_torsion, z_torsion), (sx * (0.075 - kerf), y_torsion, z_torsion),
            0.016, 0.016, segs=cyl_segs, mat_idx=0,
        )
        # Torsion springs flanking center bearing plate
        quadflow.add_cylinder(
            bm_tr, (sx * 0.075, y_torsion, z_torsion), (sx * 0.68, y_torsion, z_torsion),
            0.034, 0.034, segs=cyl_segs, mat_idx=0,
        )
        # Outer torsion shaft segment from spring -> cable drum
        drum_in = hw - 0.040
        drum_out = hw + 0.028
        if drum_in - 0.68 > 0.01:
            quadflow.add_cylinder(
                bm_tr, (sx * (0.68 + kerf), y_torsion, z_torsion), (sx * (drum_in - kerf), y_torsion, z_torsion),
                0.016, 0.016, segs=cyl_segs, mat_idx=0,
            )
        # Cable drum seated cleanly inward of end-bearing plate
        quadflow.add_cylinder(
            bm_tr, (sx * drum_in, y_torsion, z_torsion), (sx * drum_out, y_torsion, z_torsion),
            0.065, 0.065, segs=cyl_segs, mat_idx=0,
        )
        # Short shaft coupling drum -> end-bearing plate
        plate_in = hw + 0.036
        plate_out = hw + 0.088
        quadflow.add_cylinder(
            bm_tr, (sx * (drum_out + kerf), y_torsion, z_torsion), (sx * (plate_in - kerf), y_torsion, z_torsion),
            0.016, 0.016, segs=cyl_segs, mat_idx=0,
        )
        # End-bearing wall plate tying shaft into interior header wall
        quadflow.add_box_bounds(
            bm_tr,
            min(sx * plate_in, sx * plate_out), max(sx * plate_in, sx * plate_out),
            y_torsion - 0.028, track_inset + wall_tuck,
            z_torsion - 0.065, z_torsion + 0.065, mat_idx=0, bevel=0.003, bevel_segments=b_segs,
        )
    # Center overhead trolley rail (butts flush between opener powerhead & header clevis bracket -> ZERO overlap!)
    quadflow.add_box_bounds(
        bm_tr, -0.028, 0.028, y_op_end + 0.06 + kerf, track_inset - 0.045 - kerf, z_op - 0.022, z_op + 0.022, mat_idx=0, bevel=0.002, bevel_segments=b_segs
    )
    # Header clevis mounting bracket anchoring trolley rail to interior wall
    quadflow.add_box_bounds(
        bm_tr, -0.058, 0.058, track_inset - 0.045, track_inset + wall_tuck, z_op - 0.055, z_op + 0.055, mat_idx=0, bevel=0.003, bevel_segments=b_segs
    )
    # Vertical hanger strap tying stabilizer crossbar to trolley rail top (flush at both ends!)
    quadflow.add_box_bounds(
        bm_tr, -0.028, 0.028, y_tie - 0.012, y_tie + 0.012, z_op + 0.022 + kerf, z_op + 0.075 - kerf, mat_idx=0, bevel=0.002, bevel_segments=b_segs
    )
    # Motorized opener powerhead (flush against trolley rail rear end)
    quadflow.add_box_bounds(
        bm_tr, -0.155, 0.155, y_op_end - 0.34, y_op_end + 0.06, z_op - 0.095, z_op + 0.095, mat_idx=0, bevel=0.012, bevel_segments=b_segs
    )

    bmesh.ops.transform(bm_tr, matrix=xf_track, verts=list(bm_tr.verts))
    track_ob = quadflow.finalize_part(
        bm_tr,
        f"{name}_TrackAndOpener",
        col,
        mats=[m_track] if m_track is not None else None,
        smooth=True,
        sharp_angle=35.0,
        auto_uv=True,
        triangulate=False,
        asset_set=asset_set,
    )
    arch.finalize_hard_surface(
        track_ob,
        bevel_width=0.0,
        sharp_angle_deg=35.0,
        detail_tier=detail_tier,
        triangulate=False,
        triangulate_ngons_only=True,
        keep_quads=True,
    )
    # Clean non-overlapping UV unwrap & island pack on multi-part steel track/opener (0% UV overlap!)
    if len(track_ob.data.polygons) > 0:
        uv_t = track_ob.data.uv_layers.get("UVMap") or track_ob.data.uv_layers.new(name="UVMap")
        track_ob.data.uv_layers.active = uv_t
        core.ensure_object_mode()
        for o_sel in bpy.context.view_layer.objects:
            o_sel.select_set(False)
        track_ob.select_set(True)
        bpy.context.view_layer.objects.active = track_ob
        try:
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.015, scale_to_bounds=False)
            bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.015)
            bpy.ops.object.mode_set(mode="OBJECT")
        finally:
            core.ensure_object_mode()
            track_ob.select_set(False)
        bm_tu = bmesh.new()
        bm_tu.from_mesh(track_ob.data)
        quadflow._clamp_then_nudge_uvs(bm_tu)
        bm_tu.to_mesh(track_ob.data)
        bm_tu.free()
        track_ob.data.update()
    track_ob["vf_opening_name"] = opening.name
    track_ob["vf_opening_id"] = opening.name
    track_ob["vf_arch_role"] = "bay_door_track"
    track_ob["vf_detail_class"] = "hero_prop"
    track_ob["vf_bay_door_part"] = "track"
    track_ob["vf_bay_door_id"] = str(name)
    track_ob["vf_bay_role"] = "track"
    track_ob["vf_allow_sloped_datum"] = True  # Smooth 90-deg circular steel elbow tangentially approaches horizontal!

    # Compute dense world-space track spline points for QA & runtime kinematics verification
    world_track_pts = [
        [round(float(c), 5) for c in (xf_track @ Vector((0.0, py, pz)))]
        for py, pz in track_yz
    ]
    world_track_json = json.dumps(world_track_pts)
    track_ob["vf_bay_track_points"] = world_track_json

    # 2. Armature (`Root` + `Bone_Panel_01..0N`, distinct from mesh names!)
    core.ensure_object_mode()
    arm_data = bpy.data.armatures.new(f"{name}_ArmatureData")
    arm_ob = bpy.data.objects.new(f"{name}_Armature", arm_data)
    arm_ob.location = track_origin
    arm_ob.rotation_euler = (0.0, 0.0, yaw)
    arm_ob.scale = (1.0, 1.0, 1.0)
    col.objects.link(arm_ob)

    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm_ob.select_set(True)
    bpy.context.view_layer.objects.active = arm_ob
    bpy.ops.object.mode_set(mode="EDIT")
    try:
        eb_root = arm_data.edit_bones.new("Root")
        eb_root.head = Vector((0.0, 0.0, 0.0))
        eb_root.tail = Vector((0.0, 0.0, 0.25))
        eb_root.roll = 0.0
        for i in range(n_panels):
            eb = arm_data.edit_bones.new(f"Bone_Panel_{i + 1:02d}")
            eb.head = Vector((0.0, 0.0, i * hp))
            eb.tail = Vector((0.0, 0.0, (i + 1) * hp))
            eb.roll = 0.0
            eb.parent = eb_root
            eb.use_connect = False
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        arm_ob.select_set(False)

    # 3. Separate Skinned Frame & Glass Meshes with 100% Rigid 1-Bone Weights per Panel
    #    Create custom int layers BEFORE populating verts and build each panel in an isolated
    #    BMesh so bevel ops or layer allocations can NEVER invalidate BMVert handles!
    bm_fr = bmesh.new()
    fr_panel_lay = bm_fr.verts.layers.int.new("vf_panel_idx")
    fr_uv_lay = bm_fr.loops.layers.uv.new("UVMap")

    bm_gl = bmesh.new()
    gl_panel_lay = bm_gl.verts.layers.int.new("vf_panel_idx")
    gl_uv_lay = bm_gl.loops.layers.uv.new("UVMap")

    def _append_panel_bmesh(dst_bm, dst_panel_lay, dst_uv_lay, src_bm, panel_idx):
        for v in list(src_bm.verts):
            if not v.link_faces:
                src_bm.verts.remove(v)
        if not src_bm.faces:
            src_bm.free()
            return
        bmesh.ops.recalc_face_normals(src_bm, faces=list(src_bm.faces))
        quadflow.ensure_all_islands_outward(src_bm)
        src_uv = src_bm.loops.layers.uv.get("UVMap")
        vmap = {}
        for v in src_bm.verts:
            nv = dst_bm.verts.new(v.co)
            nv[dst_panel_lay] = int(panel_idx)
            vmap[v] = nv
        for f in src_bm.faces:
            nf = dst_bm.faces.new([vmap[v] for v in f.verts])
            nf.material_index = f.material_index
            if src_uv is not None:
                for slp, dlp in zip(f.loops, nf.loops):
                    dlp[dst_uv_lay].uv = slp[src_uv].uv.copy()
        src_bm.free()

    n_wcols = max(2, int(window_cols))
    stile_end = 0.072
    muntin_w = 0.056
    rail_h = 0.068
    # Panel body sits FORWARD of the y=0 hinge/roller axis (y in [0, +panel_t]) -> zero elbow-bend pinch!
    y_f0 = 0.000
    y_f1 = panel_t
    y_fmid = 0.5 * (y_f0 + y_f1)
    panel_gap_z = 0.003  # Tight 3 mm articulation seam between panels (<= 5 mm hinge gap at ALL elbow angles!)

    for i in range(n_panels):
        zb = i * hp + (0.008 if i == 0 else 0.5 * panel_gap_z)
        zt = (i + 1) * hp - (0.0 if i == n_panels - 1 else 0.5 * panel_gap_z)
        bm_pf = bmesh.new()
        bm_pg = bmesh.new()

        # Bottom EPDM rubber floor weather-seal on Panel 0 resting flush at z = 0.000 (0.20 mm flush under panel -> ZERO overlap!)
        if i == 0:
            quadflow.add_box_bounds(
                bm_pf, -(hw - 0.004), hw - 0.004, y_f0 + 0.006, y_f1 - 0.006, 0.000, zb - kerf,
                mat_idx=1 if m_rubber else 0, bevel=0.0015, bevel_segments=b_segs,
            )

        is_glazed = i >= int(glazed_from_panel)
        if not is_glazed:
            # Solid insulated aluminum bottom kick panel with flush architectural horizontal stiffening ribs
            quadflow.add_box_bounds(bm_pf, -hw, hw, y_f0, y_f1, zb, zt, mat_idx=0, bevel=0.003, bevel_segments=b_segs)
            for z_rib in (zb + 0.14 * (zt - zb), zt - 0.14 * (zt - zb)):
                quadflow.add_box_bounds(
                    bm_pf, -hw + 0.04, hw - 0.04, y_f1 + kerf, y_f1 + 0.007, z_rib - 0.014, z_rib + 0.014,
                    mat_idx=0, bevel=0.002, bevel_segments=b_segs,
                )
        else:
            # Full-view glazed aluminum sectional panel: ONE monolithic shared-vertex quad manifold via `_emit_cell_grid_bmesh`!
            inner_span = door_w - 2.0 * stile_end
            cell_w = inner_span / n_wcols
            p_xs_raw = [-hw, -hw + stile_end, hw - stile_end, hw]
            muntin_ranges: list[tuple[float, float]] = []
            for m_i in range(1, n_wcols):
                mx = -hw + stile_end + m_i * cell_w
                muntin_ranges.append((mx - 0.5 * muntin_w, mx + 0.5 * muntin_w))
                p_xs_raw.extend((mx - 0.5 * muntin_w, mx + 0.5 * muntin_w))
            p_xs = arch._dedupe_sorted_ticks(p_xs_raw)
            p_ys = [y_f0, y_f1]
            p_zs = arch._dedupe_sorted_ticks([zb, zb + rail_h, zt - rail_h, zt])
            p_cells: dict[tuple[int, int, int], int] = {}
            for ix in range(len(p_xs) - 1):
                xc = 0.5 * (p_xs[ix] + p_xs[ix + 1])
                in_stile_or_muntin = (
                    xc < -hw + stile_end
                    or xc > hw - stile_end
                    or any(xa <= xc <= xb for xa, xb in muntin_ranges)
                )
                for iz in range(len(p_zs) - 1):
                    zc = 0.5 * (p_zs[iz] + p_zs[iz + 1])
                    in_rail = (zc < zb + rail_h) or (zc > zt - rail_h)
                    if in_rail or in_stile_or_muntin:
                        p_cells[(ix, 0, iz)] = 0
            arch._emit_cell_grid_bmesh(bm_pf, p_xs, p_ys, p_zs, p_cells, clean_coplanar_loops=True)

            # Recessed glass panes into separate skinned glass mesh (`sc_role='glass'`, centered in panel thickness)
            for c_i in range(n_wcols):
                gx0 = -hw + stile_end + c_i * cell_w + (0.5 * muntin_w if c_i > 0 else 0.0) - 0.006
                gx1 = -hw + stile_end + (c_i + 1) * cell_w - (0.5 * muntin_w if c_i < n_wcols - 1 else 0.0) + 0.006
                quadflow.add_box_bounds(
                    bm_pg, gx0, gx1, y_fmid - 0.0045, y_fmid + 0.0045, zb + rail_h - 0.006, zt - rail_h + 0.006, mat_idx=0
                )

        # Real sectional garage door rollers sit COAXIAL WITH THE PANEL HINGE PINS (`i * hp` for intermediate panels,
        # `0.011 m` for panel 0 bottom bracket, `n_panels * hp - 0.011 m` for top panel top bracket) so EVERY roller
        # tracks the J-track spline to <= 10 mm across the entire circular elbow!
        if i == 0:
            roller_specs = [(0.011, zb + 0.014, 0.010)]
        else:
            roller_specs = [(i * hp, zb + 0.022, 0.020)]
        if i == n_panels - 1:
            roller_specs.append((n_panels * hp - 0.011, zt - 0.022, 0.010))

        y_axle = y_f0 - 0.0065  # 6.5 mm behind panel back face -> 0.5 mm clear of panel & coaxial with J-track (< 10 mm!)
        for z_roller, z_br_mid, r_wheel in roller_specs:
            for sx in (-1.0, 1.0):
                bx_lo = (hw - 0.085) if sx > 0 else (-hw + 0.035)
                bx_hi = (hw - 0.035) if sx > 0 else (-hw + 0.085)
                z_b0 = min(z_roller - 0.009, z_br_mid - 0.018)
                z_b1 = max(z_roller + 0.009, z_br_mid + 0.018)
                quadflow.add_box_bounds(
                    bm_pf, bx_lo, bx_hi, y_f0 - 0.018, y_f0 - kerf, z_b0, z_b1,
                    mat_idx=0, bevel=0.002, bevel_segments=b_segs,
                )
                # Monolithic revolved roller shaft + wheel starting flush outside bracket X face (ZERO overlap!)
                x_start = sx * (hw - 0.035 + kerf)
                x_w0 = sx * (hw + 0.026)
                x_w1 = sx * (hw + 0.046)
                L_ax = abs(x_w0 - x_start)
                L_tot = abs(x_w1 - x_start)
                roller_prof = [
                    (0.0, 0.0),
                    (0.006, 0.0),
                    (0.006, L_ax),
                    (r_wheel, L_ax),
                    (r_wheel, L_tot),
                    (0.0, L_tot),
                ]
                quadflow.add_revolved_profile(
                    bm_pf, roller_prof, segs=cyl_segs,
                    center=(x_start, y_axle, z_roller), axis=(sx, 0.0, 0.0),
                    mat_idx=0, cap_poles=False,
                )

        _append_panel_bmesh(bm_fr, fr_panel_lay, fr_uv_lay, bm_pf, i)
        _append_panel_bmesh(bm_gl, gl_panel_lay, gl_uv_lay, bm_pg, i)

    def _build_skinned_part(bm_part, panel_layer, obj_name, part_mats, role, detail_cls, aset, bay_role):
        ngons = [f for f in bm_part.faces if len(f.verts) > 4]
        if ngons:
            bmesh.ops.triangulate(bm_part, faces=ngons, quad_method="FIXED", ngon_method="BEAUTY")
        quadflow._clamp_then_nudge_uvs(bm_part)

        bm_part.verts.ensure_lookup_table()
        vert_panel_ids = [int(v[panel_layer]) for v in bm_part.verts]

        me = bpy.data.meshes.new(obj_name)
        bm_part.to_mesh(me)
        bm_part.free()

        # Persist panel ownership directly on mesh point attribute BEFORE any UV/Edit roundtrip!
        if len(me.vertices) > 0:
            p_attr = me.attributes.get("vf_panel_idx") or me.attributes.new("vf_panel_idx", "INT", "POINT")
            p_attr.data.foreach_set("value", vert_panel_ids)

        if part_mats:
            for m in part_mats:
                if m is not None:
                    me.materials.append(m)
        if len(me.polygons) > 0:
            me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
            sa = me.attributes.get("sharp_edge")
            if sa is not None:
                me.attributes.remove(sa)
        me.update()

        ob = bpy.data.objects.new(obj_name, me)
        ob.parent = arm_ob
        # Guarantee exact identity local & parent-inverse transform -> ZERO double-transform!
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.location = (0.0, 0.0, 0.0)
        ob.rotation_euler = (0.0, 0.0, 0.0)
        ob.scale = (1.0, 1.0, 1.0)
        col.objects.link(ob)

        # Clean non-overlapping UV unwrap & island packing across all panels (preserves mesh point attributes!)
        if len(me.polygons) > 0:
            uv_l = me.uv_layers.get("UVMap") or me.uv_layers.new(name="UVMap")
            me.uv_layers.active = uv_l
            core.ensure_object_mode()
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            ob.select_set(True)
            bpy.context.view_layer.objects.active = ob
            try:
                bpy.ops.object.mode_set(mode="EDIT")
                bpy.ops.mesh.select_all(action="SELECT")
                bpy.ops.uv.smart_project(angle_limit=math.radians(60.0), island_margin=0.015, scale_to_bounds=False)
                bpy.ops.uv.pack_islands(rotate=True, scale=True, margin=0.015)
                bpy.ops.object.mode_set(mode="OBJECT")
            finally:
                core.ensure_object_mode()
                ob.select_set(False)
            bm_u = bmesh.new()
            bm_u.from_mesh(me)
            quadflow._clamp_then_nudge_uvs(bm_u)
            bm_u.to_mesh(me)
            bm_u.free()
            me.update()

        # Read back persisted panel ownership directly from mesh point attribute (with Z-coordinate fallback)
        # and assign 100% rigid 1-bone weights (`Bone_Panel_01..0N`, weight=1.0) with ZERO unweighted vertices!
        vgroups = [ob.vertex_groups.new(name=f"Bone_Panel_{idx + 1:02d}") for idx in range(n_panels)]
        grouped_indices: list[list[int]] = [[] for _ in range(n_panels)]
        p_attr_post = me.attributes.get("vf_panel_idx")
        if p_attr_post is not None and len(p_attr_post.data) == len(me.vertices):
            post_ids = [0] * len(me.vertices)
            p_attr_post.data.foreach_get("value", post_ids)
        else:
            post_ids = [max(0, min(n_panels - 1, int(v.co.z / max(hp, 1e-6)))) for v in me.vertices]

        for v_idx, p_idx in enumerate(post_ids):
            clamped = max(0, min(n_panels - 1, int(p_idx)))
            grouped_indices[clamped].append(v_idx)
        for p_idx, idxs in enumerate(grouped_indices):
            if idxs:
                vgroups[p_idx].add(idxs, 1.0, "REPLACE")

        # Hard invariant: ZERO unweighted vertices allowed on any skinned bay door mesh!
        unweighted = [v.index for v in me.vertices if len(v.groups) == 0]
        if unweighted:
            raise RuntimeError(f"Skinned bay door mesh {obj_name!r} has {len(unweighted)} unweighted vertices.")

        mod_arm = ob.modifiers.new("Armature", "ARMATURE")
        mod_arm.object = arm_ob
        mod_arm.use_vertex_groups = True

        # Velum Forge v3.3 smooth rounded shading stack (EDGE_SPLIT -> WEIGHTED_NORMAL, zero sharp_edge)
        from . import geo as vf_geo

        vf_geo.apply_smooth_rounded_shading(ob, split_angle_deg=35.0)

        # Lock skinned child transforms so Object-mode drags NEVER explode panels or desync Glass from Frame!
        ob.lock_location = (True, True, True)
        ob.lock_rotation = (True, True, True)
        ob.lock_rotation_w = True
        ob.lock_scale = (True, True, True)

        ob["vf_opening_name"] = opening.name
        ob["vf_opening_id"] = opening.name
        ob["vf_detail_class"] = detail_cls
        ob["vf_asset_set"] = aset
        ob["vf_bay_door_id"] = str(name)
        ob["vf_bay_role"] = str(bay_role)
        ob["vf_bay_door_part"] = str(bay_role)
        ob["vf_bay_panel_count"] = int(n_panels)
        ob["vf_bay_panel_height"] = float(hp)
        if role:
            ob["sc_role"] = role
        return ob

    frame_mats = [m for m in (m_frame, m_rubber) if m is not None] or None
    frame_ob = _build_skinned_part(
        bm_fr, fr_panel_lay, f"{name}_Frame", frame_mats, None, "hero_prop", asset_set, "frame"
    )
    frame_ob["vf_movable"] = True

    glass_ob = None
    if len(bm_gl.verts) > 0:
        glass_ob = _build_skinned_part(
            bm_gl, gl_panel_lay, f"{name}_Glass", [m_glass] if m_glass is not None else None,
            "glass", "glazing", "glazing", "glass",
        )
        glass_ob["vf_movable"] = True
    else:
        bm_gl.free()

    # Metadata stored cleanly on Armature for QA & Roblox export (`manifest.json` + `studio_setup.luau`)
    meta = track.to_metadata(
        opening_name=opening.name,
        track_origin_world=track_origin,
        yaw_rad=yaw,
        width=door_w,
    )
    meta["name"] = name
    meta["armature"] = arm_ob.name
    meta["frame_mesh"] = frame_ob.name
    meta["glass_mesh"] = glass_ob.name if glass_ob is not None else None
    meta["track_mesh"] = track_ob.name
    meta["open_fraction_default"] = float(open_fraction)

    arm_ob["vf_bay_door"] = True
    arm_ob["vf_bay_door_id"] = str(name)
    arm_ob["vf_bay_role"] = "armature"
    arm_ob["vf_opening_name"] = opening.name
    arm_ob["vf_opening_id"] = opening.name
    arm_ob["vf_bay_door_meta_json"] = json.dumps(meta)
    arm_ob["vf_panel_count"] = n_panels
    arm_ob["vf_panel_height"] = float(hp)
    arm_ob["vf_bay_panel_count"] = n_panels
    arm_ob["vf_bay_panel_height"] = float(hp)
    arm_ob["vf_bay_track_points"] = world_track_json
    arm_ob["vf_r_elbow"] = float(track.r_elbow)
    arm_ob["vf_z_floor"] = float(opening.z_sill)
    arm_ob["vf_z_head"] = float(opening.z_head)
    if animate:
        arm_ob["vf_bay_open_action"] = f"{name}_Open"

    # 4. Blender 5.2/5.3 Slotted Actions (`<name>_Open`, `<name>_Close`, frames 1..60) pushed to NLA
    #    Bake every integer frame (1..60) so rigid-chord hinges stay < 1 mm seamless around the elbow!
    actions: list[bpy.types.Action] = []
    if animate:
        sample_frames = list(range(1, 61))
        for clip_suffix, reverse_clip in (("Open", False), ("Close", True)):
            act_name = f"{name}_{clip_suffix}"
            act, slot = _ensure_slotted_action(arm_ob, act_name)
            prev_quats: dict[str, Quaternion] = {}
            for fr in sample_frames:
                u = (fr - 1.0) / 59.0
                # Smoothstep ease-in/ease-out
                eased = u * u * (3.0 - 2.0 * u)
                frac = (1.0 - eased) if reverse_clip else eased
                pose_sectional_bay_door(arm_ob, frac, track=track, prev_quats=prev_quats)
                for idx in range(n_panels):
                    pb = arm_ob.pose.bones[f"Bone_Panel_{idx + 1:02d}"]
                    pb.keyframe_insert(data_path="location", frame=fr)
                    pb.keyframe_insert(data_path="rotation_quaternion", frame=fr)
            for fc in _action_fcurves(act, slot):
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"  # Dense 4-frame analytical chord samples -> exact linear slerp
            _push_action_to_nla(arm_ob, act, slot, act_name, 1, 60, mute=True)
            actions.append(act)
        # Detach active action so resting pose reflects requested `open_fraction` cleanly
        arm_ob.animation_data.action = None

    # Set resting pose at requested `open_fraction` (default 0.0 = flush sealed shut!)
    pose_sectional_bay_door(arm_ob, open_fraction, track=track)

    return {
        "name": name,
        "opening": opening,
        "track": track,
        "track_mesh": track_ob,
        "armature": arm_ob,
        "frame": frame_ob,
        "glass": glass_ob,
        "actions": actions,
        "meta": meta,
    }


def activate_bay_door_action(
    arm_ob: bpy.types.Object,
    clip: str = "Open",
    *,
    use_nla: bool = False,
) -> bpy.types.Action:
    """Bind a sectional bay door's Blender 5.x Slotted Action (`Open` or `Close`) cleanly for playback."""
    ad = arm_ob.animation_data or arm_ob.animation_data_create()
    door_id = str(arm_ob.get("vf_bay_door_id") or arm_ob.name.replace("_Armature", ""))
    act_name = str(arm_ob.get("vf_bay_open_action")) if (clip == "Open" and arm_ob.get("vf_bay_open_action")) else f"{door_id}_{clip}"
    act = bpy.data.actions.get(act_name)
    if act is None:
        raise KeyError(f"Bay door action {act_name!r} not found in bpy.data.actions.")
    slot = act.slots[0] if (hasattr(act, "slots") and len(act.slots) > 0) else None
    for tr in ad.nla_tracks:
        tr.mute = True
    # Bind action first so Blender 5.3 depsgraph registers the ANIMATION->POSE relation cleanly
    ad.action = act
    if slot is not None and hasattr(ad, "action_slot"):
        ad.action_slot = slot
    bpy.context.view_layer.update()
    if use_nla:
        ad.action = None
        tr_target = ad.nla_tracks.get(act_name)
        if tr_target is not None:
            tr_target.mute = False
            ad.use_nla = True
        bpy.context.view_layer.update()
    return act


__all__ = [
    "SectionalTrackPath",
    "activate_bay_door_action",
    "build_hinged_door_assembly",
    "build_sectional_bay_door",
    "pose_sectional_bay_door",
]
