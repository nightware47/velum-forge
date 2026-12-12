r"""Velum Forge v1.3 11-Fix Visual Verification Sheet Renderer for Auto Bay Customs — Miami.

Renders a crisp 12-panel Cycles GPU (`OPTIX`, denoised) close-up verification sheet (`renders/verify_11_fixes_sheet.png`)
proving EVERY SINGLE ONE of the 11 viewport fixes + upgraded high-detail workshop/showroom props:
  1. Streetlight RMF Arm, Cast Collar & Clear LED Diffuser (ZERO pole/lens clipping)
  2. Seamless G1 Curved Eyebrow Transition (straight -> curved SE corner -> straight)
  3. Interior Showroom Window/Door Header Reveal & Tight 3.5mm Double Entry Doors
  4. Canopy-Pier Junction (beveled pilaster capitals + wall steel ledger + gussets)
  5. Welded Stepped Rear Parapet Riser at X=3.60 (ZERO 37 cm cavity hole)
  6. Rear Through-Wall Service Door Swung OPEN (real walkable cutout into lit workshop!)
  7. NW Corner Mitered Belt Courses & Offset Downspout w/ Standoff Brackets
  8. SW Front-West Continuous Mitered Base Plinth & Corner Masonry
  9. Unified Curved-Clipped Roof Deck & Separate CAD HVAC Units (ZERO roof pinholes)
 10. Flush Welded Quatrefoil Breeze-Block Screen (ZERO checkerboard depth teeth)
 11. Animated Sectional Bay Door: Closed (0%) | Half-Open Elbow Bend (50%) | Open (100%)
 12. Upgraded High-Detail Workshop Props & VIP Showroom Lounge Armchairs
"""
from __future__ import annotations

import math
import os
import sys

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
RENDERS_DIR = os.path.join(THIS_DIR, "renders")
FIXES_TMP = os.path.join(RENDERS_DIR, "_fixes_panels")

if "--compose-only" not in sys.argv:
    import bpy
    from mathutils import Vector

    ENGINE_BLENDER = os.path.abspath(os.path.join(THIS_DIR, "..", "..", "engine", "blender"))
    for _p in (THIS_DIR, ENGINE_BLENDER):
        if _p not in sys.path:
            sys.path.insert(0, _p)

    from vflib import bake, core, doors  # noqa: E402
    import render_macro_qa as macro_qa  # noqa: E402


PANELS = [
    ("fix01_streetlight.png", "1. Streetlight RMF Arm, Cast Collar & Clear LED Lens"),
    ("fix02_eyebrow.png", "2. Seamless G1 Curved Eyebrow Transition"),
    ("fix03_entry_reveal.png", "3. Double Entry Doors (3.5mm+Astragal) & Header Reveal"),
    ("fix04_canopy_pier.png", "4. Canopy-Pier Ledger, Gussets & Pilaster Capitals"),
    ("fix05_rear_parapet.png", "5. Welded Stepped Rear Parapet (0 Cavity Hole)"),
    ("fix06_rear_backdoor_open.png", "6. Real Through-Wall Rear Backdoor (Swung Open!)"),
    ("fix07_nw_downspout.png", "7. NW Corner Mitered Trims & Offset Downspout"),
    ("fix08_sw_plinth.png", "8. SW Front-West Continuous Mitered Base Plinth"),
    ("fix09_roof_deck.png", "9. Unified Curved-Clipped Roof Deck & CAD HVAC"),
    ("fix10_breeze_wall.png", "10. Flush Welded Quatrefoil Breeze-Block Screen"),
    ("fix11_bay_door_anim.png", "11. Sectional Bay Door: 0% Closed | 50% Elbow | 100% Open"),
    ("fix12_high_detail_props.png", "12. High-Detail Workshop Props (32-Seg + 6-Seg Bevels)"),
]


def _compose_bay_triptych(p0: str, p50: str, p100: str, out_path: str) -> None:
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 18)
    except OSError:
        font = ImageFont.load_default()

    tw, th = 320, 480
    canvas = Image.new("RGB", (tw * 3 + 8, th), (16, 18, 22))
    draw = ImageDraw.Draw(canvas)
    for idx, (src, lbl) in enumerate(((p0, "0% CLOSED"), (p50, "50% ELBOW BEND"), (p100, "100% OPEN"))):
        if os.path.isfile(src):
            im = Image.open(src).convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
            x0 = idx * (tw + 4)
            canvas.paste(im, (x0, 0))
            draw.rectangle((x0 + 6, 6, x0 + 185, 32), fill=(12, 16, 22))
            draw.text((x0 + 12, 9), lbl, fill=(95, 245, 220), font=font)
    canvas.save(out_path)


def compose_sheet() -> str:
    from PIL import Image, ImageDraw, ImageFont

    p_t0 = os.path.join(FIXES_TMP, "_bay_00.png")
    p_t50 = os.path.join(FIXES_TMP, "_bay_50.png")
    p_t100 = os.path.join(FIXES_TMP, "_bay_100.png")
    if os.path.isfile(p_t0) and os.path.isfile(p_t50) and os.path.isfile(p_t100):
        _compose_bay_triptych(p_t0, p_t50, p_t100, os.path.join(FIXES_TMP, "fix11_bay_door_anim.png"))

    try:
        font_hdr = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 28)
        font_lbl = ImageFont.truetype(r"C:\Windows\Fonts\arialbd.ttf", 19)
    except OSError:
        font_hdr = ImageFont.load_default()
        font_lbl = ImageFont.load_default()

    cw, ch = 640, 400
    pad, lbl_h, top_h = 14, 34, 58
    cols, rows = 4, 3
    W = cols * cw + (cols + 1) * pad
    H = top_h + rows * (ch + lbl_h) + (rows + 1) * pad

    sheet = Image.new("RGB", (W, H), (16, 18, 22))
    draw = ImageDraw.Draw(sheet)
    draw.rectangle((0, 0, W, top_h), fill=(22, 26, 34))
    draw.text(
        (20, 14),
        "AUTO BAY CUSTOMS MIAMI (Velum Forge v1.3, Detail: HIGH) — 11 Viewport Fixes + Props Verification",
        fill=(110, 240, 250),
        font=font_hdr,
    )

    for idx, (fname, title) in enumerate(PANELS):
        r, c = divmod(idx, cols)
        x0 = pad + c * (cw + pad)
        y0 = top_h + pad + r * (ch + lbl_h + pad)
        draw.rectangle((x0, y0, x0 + cw, y0 + lbl_h), fill=(26, 31, 40))
        draw.text((x0 + 8, y0 + 6), title, fill=(235, 242, 248), font=font_lbl)
        p = os.path.join(FIXES_TMP, fname)
        if os.path.isfile(p):
            im = Image.open(p).convert("RGB").resize((cw, ch), Image.Resampling.LANCZOS)
            sheet.paste(im, (x0, y0 + lbl_h))

    out_path = os.path.join(RENDERS_DIR, "verify_11_fixes_sheet.png")
    sheet.save(out_path)
    print(f"[Verify11] Saved {out_path}")
    return out_path


def main() -> int:
    os.makedirs(FIXES_TMP, exist_ok=True)
    blend_p = os.path.join(THIS_DIR, "auto_bay_customs_miami.blend")
    if not os.path.isfile(blend_p):
        raise FileNotFoundError(f"Missing {blend_p} — build or bake scene first.")

    bpy.ops.wm.open_mainfile(filepath=blend_p)
    sc = bpy.context.scene
    bake.enable_cycles_gpu(sc)
    st_col = macro_qa.setup_miami_sky_and_fill(sc, lighting_mode="midday")
    sc.view_settings.exposure = -0.58

    # Add gentle rear fill light so rear-wall/NW-corner/backdoor shots read with crystal-clear detail!
    rear_fill_d = bpy.data.lights.new("VF_RearFill", "AREA")
    rear_fill_d.shape = "RECTANGLE"
    rear_fill_d.size = 18.0
    rear_fill_d.size_y = 6.0
    rear_fill_d.energy = 1400.0
    rear_fill_d.color = (0.95, 0.97, 1.0)
    rear_fill_o = bpy.data.objects.new("VF_RearFill", rear_fill_d)
    rear_fill_o.location = (-1.5, -18.5, 5.5)
    rear_fill_o.rotation_euler = (math.radians(-78.0), 0.0, 0.0)
    rear_fill_o.visible_camera = False
    rear_fill_o.visible_glossy = False
    st_col.objects.link(rear_fill_o)

    samples = 40
    pw, ph = 800, 500

    try:
        # 1. Streetlight arm/collar/LED lens close-up (X=12.68..15.85, Y=-2.80, Z=6.8..8.3)
        macro_qa.render_cam(sc, st_col, (14.6, 1.6, 6.2), (14.3, -2.8, 7.65), 36.0, os.path.join(FIXES_TMP, "fix01_streetlight.png"), w=pw, h=ph, samples=samples)
        # 2. Seamless curved eyebrow transition (SE corner X=9.2..11.8, Y=1.5..4.1, Z=4.7..6.6)
        macro_qa.render_cam(sc, st_col, (15.2, 8.2, 5.2), (9.8, 2.3, 5.5), 38.0, os.path.join(FIXES_TMP, "fix02_eyebrow.png"), w=pw, h=ph, samples=samples)
        # 3. Double Entry Doors (3.5mm + T-astragal) & interior/exterior header reveal
        macro_qa.render_cam(sc, st_col, (5.1, 6.8, 2.0), (5.1, 3.2, 2.35), 35.0, os.path.join(FIXES_TMP, "fix03_entry_reveal.png"), w=pw, h=ph, samples=samples)
        # 4. Canopy-Pier Junction (beveled pilaster capitals + ledger channel + gussets)
        macro_qa.render_cam(sc, st_col, (-4.2, 7.6, 3.2), (-2.6, 3.6, 4.35), 38.0, os.path.join(FIXES_TMP, "fix04_canopy_pier.png"), w=pw, h=ph, samples=samples)
        # 5. Welded Stepped Rear Parapet at X=3.60 (ZERO 37 cm cavity hole!)
        macro_qa.render_cam(sc, st_col, (6.2, -16.8, 6.4), (4.6, -10.5, 6.85), 42.0, os.path.join(FIXES_TMP, "fix05_rear_parapet.png"), w=pw, h=ph, samples=samples)

        # 6. Rear Through-Wall Service Door Swung OPEN (+75 deg) proving real walkable interior passage!
        rear_leaf = bpy.data.objects.get("Rear_Workshop_Door_Leaf")
        saved_rot = rear_leaf.rotation_euler.copy() if rear_leaf else None
        if rear_leaf is not None:
            rear_leaf.rotation_euler.z += math.radians(78.0)
            bpy.context.view_layer.update()
        macro_qa.render_cam(sc, st_col, (-6.2, -13.8, 1.9), (-8.1, -9.2, 1.6), 34.0, os.path.join(FIXES_TMP, "fix06_rear_backdoor_open.png"), w=pw, h=ph, samples=samples)
        if rear_leaf is not None and saved_rot is not None:
            rear_leaf.rotation_euler = saved_rot
            bpy.context.view_layer.update()

        # 7. NW Corner Mitered Belt Courses & Offset Downspout w/ Standoff Brackets
        macro_qa.render_cam(sc, st_col, (-18.4, -14.8, 3.8), (-14.0, -9.9, 3.6), 36.0, os.path.join(FIXES_TMP, "fix07_nw_downspout.png"), w=pw, h=ph, samples=samples)
        # 8. SW Front-West Continuous Mitered Base Plinth & Corner
        macro_qa.render_cam(sc, st_col, (-17.2, 6.6, 1.35), (-13.8, 3.3, 1.05), 38.0, os.path.join(FIXES_TMP, "fix08_sw_plinth.png"), w=pw, h=ph, samples=samples)
        # 9. Unified Curved-Clipped Roof Deck & Separate CAD HVAC Units (ZERO roof pinholes)
        macro_qa.render_cam(sc, st_col, (14.5, 11.5, 16.5), (-1.5, -3.5, 5.9), 34.0, os.path.join(FIXES_TMP, "fix09_roof_deck.png"), w=pw, h=ph, samples=samples)
        # 10. Flush Welded Quatrefoil Breeze-Block Screen
        macro_qa.render_cam(sc, st_col, (11.8, 9.8, 1.55), (8.2, 7.2, 1.15), 40.0, os.path.join(FIXES_TMP, "fix10_breeze_wall.png"), w=pw, h=ph, samples=samples)

        # 11. Animated Sectional Bay Door Triptych: Closed (0%) | Half-Open Elbow Bend (50%) | Open (100%)
        arm_b3 = bpy.data.objects.get("BayDoor_03_Armature")
        p_t0 = os.path.join(FIXES_TMP, "_bay_00.png")
        p_t50 = os.path.join(FIXES_TMP, "_bay_50.png")
        p_t100 = os.path.join(FIXES_TMP, "_bay_100.png")
        if arm_b3 is not None:
            for frac, out_f, cam_loc, cam_tgt in (
                (0.00, p_t0, (-10.4, 7.8, 2.2), (-10.4, 3.2, 2.3)),
                (0.50, p_t50, (-8.4, 0.2, 3.1), (-10.8, 2.9, 3.9)),
                (1.00, p_t100, (-8.0, -0.4, 2.8), (-10.6, 2.4, 4.3)),
            ):
                doors.pose_sectional_bay_door(arm_b3, frac)
                macro_qa.render_cam(sc, st_col, cam_loc, cam_tgt, 26.0, out_f, w=480, h=720, samples=32)
            # Restore resting half-open pose (0.50)
            doors.pose_sectional_bay_door(arm_b3, 0.50)

        # 12. Upgraded High-Detail Workshop Props (Compressor, Workbench, Lift, Tool Chest)
        macro_qa.render_cam(sc, st_col, (-8.6, -5.8, 1.85), (-11.6, -9.2, 1.35), 30.0, os.path.join(FIXES_TMP, "fix12_high_detail_props.png"), w=pw, h=ph, samples=samples)
    finally:
        core.clear_collection(st_col)
        bpy.data.collections.remove(st_col)

    src_hits = [o.name for o in bpy.data.objects if o.name.endswith("_src")]
    print(f"[Verify11] Master .blend _src suffix check: {len(src_hits)} ({src_hits})")
    try:
        compose_sheet()
    except ModuleNotFoundError:
        print("[Verify11] Rendered all raw panels; run with venv python --compose-only to compose final sheet.")
    return 0


if __name__ == "__main__":
    if "--compose-only" in sys.argv:
        compose_sheet()
        raise SystemExit(0)
    raise SystemExit(main())
