"""Compose labeled material, diagnostic, and multi-reference comparison contact sheets from QA renders.

Supports:
- Multi-reference side-by-side comparison (`ref_pairs` from `render_manifest.json`, matching EVERY
  perspective Street View / 3/4 photo to its exact rendered camera, OR ortho blueprints to ortho views).
- Opt-in subtle metric calibration grid (`--ortho-grid`) drawn STRICTLY on ORTHO blueprint tiles,
  never cluttering perspective photos!
- Optional Honest Rating badge in the header when `reviews/review_history.json` exists.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


def _load_ref_audit():
    """Load `vflib.ref_audit` cleanly outside Blender (without triggering `bpy` imports)."""
    ref_audit_path = Path(__file__).resolve().parent.parent / "blender" / "vflib" / "ref_audit.py"
    if not ref_audit_path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("vflib_ref_audit", str(ref_audit_path))
    if spec is None or spec.loader is None:
        return None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BG_DARK = (20, 24, 32)
PANEL_HEADER = (27, 33, 45)
BORDER = (48, 58, 76)
TEXT_PRIMARY = (238, 242, 247)
TEXT_MUTED = (165, 177, 194)
GREEN = (34, 197, 94)
RED = (239, 68, 68)
AMBER = (245, 158, 11)
CYAN = (34, 211, 238)
INDIGO = (129, 140, 248)
DARK_INK = (11, 18, 32)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        ["arialbd.ttf", "consolab.ttf", "segoeuib.ttf"]
        if bold
        else ["arial.ttf", "consola.ttf", "segoeui.ttf"]
    )
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for name in candidates:
        p = fonts_dir / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _truncate(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_w: int) -> str:
    if _text_size(draw, text, font)[0] <= max_w:
        return text
    suffix = "..."
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_size(draw, text[:mid] + suffix, font)[0] <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + suffix


def _open_tile(path: str | None, fallback_size: tuple[int, int], placeholder_label: str) -> Image.Image:
    if path and os.path.exists(path):
        with Image.open(path) as im:
            return im.convert("RGB")
    im = Image.new("RGB", fallback_size, (34, 40, 52))
    d = ImageDraw.Draw(im)
    f = _load_font(18, bold=True)
    msg = f"Missing tile: {placeholder_label}"
    tw, th = _text_size(d, msg, f)
    d.text(((fallback_size[0] - tw) // 2, (fallback_size[1] - th) // 2), msg, fill=AMBER, font=f)
    return im


def _resize_cover_pad(im: Image.Image, target_w: int, target_h: int, bg=(30, 35, 45)) -> Image.Image:
    if im.size == (target_w, target_h):
        return im
    src_w, src_h = im.size
    scale = min(target_w / max(src_w, 1), target_h / max(src_h, 1))
    nw = max(1, int(round(src_w * scale)))
    nh = max(1, int(round(src_h * scale)))
    resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", (target_w, target_h), bg)
    canvas.paste(resized, ((target_w - nw) // 2, (target_h - nh) // 2))
    return canvas


def _apply_ortho_blueprint_grid(im: Image.Image, ortho_scale_m: float | None = None) -> Image.Image:
    """Draw a subtle calibrated metric grid strictly on ORTHO blueprint renders (never perspective!)."""
    rgba = im.convert("RGBA")
    overlay = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    w, h = rgba.size

    if ortho_scale_m and ortho_scale_m > 0:
        # Pick clean metric grid spacing (0.1m, 0.25m, 0.5m, 1m, 2m, 5m)
        raw_step = ortho_scale_m / 8.0
        for cand in (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0):
            if cand >= raw_step:
                step_m = cand
                break
        else:
            step_m = 10.0
        px_per_m = w / float(ortho_scale_m)
        step_px = max(24.0, step_m * px_per_m)
        scale_lbl = f"ORTHO GRID: {step_m:g}m / div"
    else:
        step_px = max(32.0, w / 8.0)
        scale_lbl = "ORTHO BLUEPRINT GRID"

    cx, cy = w * 0.5, h * 0.5
    line_col = (34, 211, 238, 68)
    axis_col = (34, 211, 238, 128)

    k = 0
    while True:
        off = k * step_px
        col = axis_col if k == 0 else line_col
        drawn = False
        if cx + off < w:
            x = int(round(cx + off))
            d.line([(x, 0), (x, h)], fill=col, width=1)
            drawn = True
        if k > 0 and cx - off >= 0:
            x = int(round(cx - off))
            d.line([(x, 0), (x, h)], fill=col, width=1)
            drawn = True
        if not drawn:
            break
        k += 1

    k = 0
    while True:
        off = k * step_px
        col = axis_col if k == 0 else line_col
        drawn = False
        if cy + off < h:
            y = int(round(cy + off))
            d.line([(0, y), (w, y)], fill=col, width=1)
            drawn = True
        if k > 0 and cy - off >= 0:
            y = int(round(cy - off))
            d.line([(0, y), (w, y)], fill=col, width=1)
            drawn = True
        if not drawn:
            break
        k += 1

    f_badge = _load_font(12, bold=True)
    bw, bh = _text_size(d, scale_lbl, f_badge)
    d.rounded_rectangle([8, h - bh - 14, 18 + bw, h - 6], radius=4, fill=(15, 23, 42, 195))
    d.text((13, h - bh - 11), scale_lbl, fill=(103, 232, 249, 255), font=f_badge)

    return Image.alpha_composite(rgba, overlay).convert("RGB")


def _draw_header(
    canvas: Image.Image,
    qa: dict[str, Any],
    subtitle: str,
    header_h: int = 76,
    review_badge: str = "",
) -> None:
    draw = ImageDraw.Draw(canvas)
    w = canvas.width
    draw.rectangle([0, 0, w, header_h], fill=BG_DARK)
    draw.line([(0, header_h - 1), (w, header_h - 1)], fill=BORDER, width=2)

    passed = bool(qa.get("pass", False))
    pill_text = "PASS" if passed else "FAIL"
    pill_bg = GREEN if passed else RED
    pill_fg = DARK_INK if passed else (255, 255, 255)

    font_pill = _load_font(20, bold=True)
    font_title = _load_font(22, bold=True)
    font_meta = _load_font(15, bold=False)

    pad_x = 18
    pill_w, pill_h = 84, 38
    pill_y = (header_h - pill_h) // 2
    draw.rounded_rectangle([pad_x, pill_y, pad_x + pill_w, pill_y + pill_h], radius=8, fill=pill_bg)
    ptw, pth = _text_size(draw, pill_text, font_pill)
    draw.text(
        (pad_x + (pill_w - ptw) // 2, pill_y + (pill_h - pth) // 2 - 2),
        pill_text,
        fill=pill_fg,
        font=font_pill,
    )

    right_cursor = w - 16
    if review_badge:
        f_rb = _load_font(15, bold=True)
        rbw, rbh = _text_size(draw, review_badge, f_rb)
        rw = rbw + 24
        rh = 34
        rx0 = right_cursor - rw
        ry0 = (header_h - rh) // 2
        draw.rounded_rectangle([rx0, ry0, rx0 + rw, ry0 + rh], radius=8, fill=(30, 41, 59), outline=CYAN, width=2)
        draw.text((rx0 + 12, ry0 + (rh - rbh) // 2 - 1), review_badge, fill=CYAN, font=f_rb)
        right_cursor = rx0 - 10

    detail_tier = str(
        qa.get("detail_tier")
        or (qa.get("detail_consistency") or {}).get("tier")
        or ""
    ).strip()
    if detail_tier:
        det_errs = int((qa.get("detail_consistency") or {}).get("errors_count") or 0)
        det_color = TEXT_MUTED if detail_tier.lower() == "off" else (AMBER if det_errs > 0 else INDIGO)
        detail_badge = f"Detail: {detail_tier}"
        f_db = _load_font(15, bold=True)
        dbw, dbh = _text_size(draw, detail_badge, f_db)
        dw = dbw + 22
        dh = 34
        dx0 = right_cursor - dw
        dy0 = (header_h - dh) // 2
        draw.rounded_rectangle([dx0, dy0, dx0 + dw, dy0 + dh], radius=8, fill=(30, 41, 59), outline=det_color, width=2)
        draw.text((dx0 + 11, dy0 + (dh - dbh) // 2 - 1), detail_badge, fill=det_color, font=f_db)
        right_cursor = dx0 - 12

    right_reserve = max(18, w - right_cursor)

    asset_name = str(qa.get("asset_name") or "Asset")
    profile = str(qa.get("profile") or "roblox")
    renderer = str(qa.get("renderer") or "")
    title_x = pad_x + pill_w + 16
    title_str = f"{asset_name}  |  {subtitle}"
    if renderer:
        title_str += f"  ({renderer}, profile={profile})"
    else:
        title_str += f"  (profile={profile})"
    draw.text(
        (title_x, 12),
        _truncate(draw, title_str, font_title, max(120, w - title_x - right_reserve)),
        fill=TEXT_PRIMARY,
        font=font_title,
    )

    total_tris = qa.get("total_tris", 0)
    obj_count = qa.get("object_count", len(qa.get("objects", {})))
    size_m = qa.get("size_m") or [0, 0, 0]
    size_studs = qa.get("size_studs_sclib") or [round(v * 3.0, 2) for v in size_m]
    err_n = len(qa.get("errors", []))
    warn_n = len(qa.get("warnings", []))
    ground_z = qa.get("ground_z")

    meta_parts = [
        f"Tris: {total_tris:,}",
        f"Parts/Meshes: {obj_count}",
        f"Size(m): {size_m[0]:.3g} x {size_m[1]:.3g} x {size_m[2]:.3g}",
        f"Studs(3/m): {size_studs[0]:.2g} x {size_studs[1]:.2g} x {size_studs[2]:.2g}",
        f"Ground Z: {ground_z if ground_z is not None else 'n/a'}",
        f"Errors: {err_n}  Warnings: {warn_n}",
    ]
    meta_str = "   |   ".join(meta_parts)
    draw.text(
        (title_x, 44),
        _truncate(draw, meta_str, font_meta, max(120, w - title_x - right_reserve)),
        fill=TEXT_MUTED,
        font=font_meta,
    )


def _compose_grid(
    tile_specs: list[tuple[str, str | None, dict[str, Any]]],
    cols: int,
    rows: int,
    qa: dict[str, Any],
    subtitle: str,
    out_path: str,
    footer_lines: list[tuple[str, tuple[int, int, int]]] | None = None,
    ortho_grid: bool = False,
    review_badge: str = "",
) -> str:
    base_size = (640, 480)
    for _, path, _ in tile_specs:
        if path and os.path.exists(path):
            with Image.open(path) as im:
                base_size = im.size
            break

    tile_w, tile_h = base_size
    header_h = 76
    label_h = 34
    gap = 12
    pad = 14
    footer_h = (20 + len(footer_lines) * 24) if footer_lines else 0

    cell_w = tile_w
    cell_h = label_h + tile_h
    canvas_w = pad * 2 + cols * cell_w + (cols - 1) * gap
    canvas_h = header_h + pad * 2 + rows * cell_h + (rows - 1) * gap + footer_h

    canvas = Image.new("RGB", (canvas_w, canvas_h), BG_DARK)
    _draw_header(canvas, qa, subtitle, header_h=header_h, review_badge=review_badge)
    draw = ImageDraw.Draw(canvas)
    font_label = _load_font(15, bold=True)

    for idx, (label, path, meta) in enumerate(tile_specs):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (cell_w + gap)
        y0 = header_h + pad + r * (cell_h + gap)

        draw.rectangle([x0 - 2, y0 - 2, x0 + cell_w + 1, y0 + cell_h + 1], outline=BORDER, width=2)
        draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + label_h - 1], fill=PANEL_HEADER)
        draw.text((x0 + 10, y0 + 7), _truncate(draw, label, font_label, cell_w - 20), fill=TEXT_PRIMARY, font=font_label)

        tile_im = _open_tile(path, (tile_w, tile_h), label)
        if tile_im.size != (tile_w, tile_h):
            tile_im = _resize_cover_pad(tile_im, tile_w, tile_h)
        # Apply optional metric grid STRICTLY to ORTHO blueprint tiles — never perspective renders!
        if ortho_grid and str(meta.get("projection", "")).upper() == "ORTHO":
            tile_im = _apply_ortho_blueprint_grid(tile_im, meta.get("ortho_scale_m"))
        canvas.paste(tile_im, (x0, y0 + label_h))

    if footer_lines:
        fy0 = canvas_h - footer_h
        draw.line([(0, fy0), (canvas_w, fy0)], fill=BORDER, width=2)
        font_foot = _load_font(14, bold=False)
        for i, (line, color) in enumerate(footer_lines):
            txt = _truncate(draw, line, font_foot, canvas_w - 32)
            draw.text((16, fy0 + 10 + i * 24), txt, fill=color, font=font_foot)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, format="PNG")
    return out_path


def _build_footer_lines(qa: dict[str, Any]) -> list[tuple[str, tuple[int, int, int]]]:
    lines: list[tuple[str, tuple[int, int, int]]] = []
    for err in qa.get("errors", [])[:3]:
        lines.append((f"[ERROR] {err}", RED))
    remaining = 4 - len(lines)
    if remaining > 0:
        for warn in qa.get("warnings", [])[:remaining]:
            lines.append((f"[WARN]  {warn}", AMBER))
    if not lines:
        lines.append(("[OK]    No automated QA errors or warnings detected.", GREEN))
    else:
        total_e = len(qa.get("errors", []))
        total_w = len(qa.get("warnings", []))
        if total_e + total_w > len(lines):
            lines.append(
                (f"... +{total_e + total_w - len(lines)} more item(s) in qa_report.json", TEXT_MUTED)
            )
    return lines


def _compose_multi_ref_comparison(
    pairs: list[dict[str, Any]],
    qa: dict[str, Any],
    out_path: str,
    ortho_grid: bool = False,
    review_badge: str = "",
) -> str:
    """Compose a 4-panel Quantitative Reference Diff Strip per reference (Ref | Model | 50% Ghost | Red/Cyan Diff)."""
    valid_pairs = [
        p for p in pairs
        if p.get("ref_path") and os.path.exists(p["ref_path"]) and p.get("model_path") and os.path.exists(p["model_path"])
    ][:8]
    if not valid_pairs:
        return ""

    ref_audit = _load_ref_audit()
    pair_count = len(valid_pairs)
    panel_w = 460 if pair_count <= 4 else 400
    panel_h = 345 if pair_count <= 4 else 300

    header_h = 76
    label_h = 32
    pad = 14
    inner_gap = 8
    pair_gap_y = 18

    strip_w = panel_w * 4 + inner_gap * 3
    pair_h = label_h + panel_h
    canvas_w = pad * 2 + strip_w
    canvas_h = header_h + pad * 2 + pair_count * pair_h + (pair_count - 1) * pair_gap_y

    canvas = Image.new("RGB", (canvas_w, canvas_h), BG_DARK)
    subtitle = (
        "4-PANEL QUANTITATIVE REFERENCE VERIFICATION"
        if pair_count == 1
        else f"MULTI-ANGLE 4-PANEL REFERENCE VERIFICATION ({pair_count} MATCHED VIEWS)"
    )
    _draw_header(canvas, qa, subtitle, header_h=header_h, review_badge=review_badge)
    draw = ImageDraw.Draw(canvas)
    font_label = _load_font(13, bold=True)
    font_badge = _load_font(12, bold=True)
    font_tiny = _load_font(11, bold=True)

    for idx, p in enumerate(valid_pairs):
        px0 = pad
        py0 = header_h + pad + idx * (pair_h + pair_gap_y)
        is_ortho = str(p.get("projection", "")).upper() == "ORTHO"

        alpha_path = str(p.get("model_alpha_path") or "")
        mod_audit_path = alpha_path if (alpha_path and os.path.exists(alpha_path)) else p["model_path"]

        with Image.open(p["ref_path"]) as r_im:
            ref_rgb = r_im.convert("RGB")
        with Image.open(mod_audit_path) as m_im:
            mod_rgba = m_im.convert("RGBA")

        metrics: dict[str, Any] = dict(p.get("ref_metrics") or {})
        if ref_audit is not None:
            if not metrics:
                metrics = ref_audit.compute_pixel_verification_metrics(p["ref_path"], mod_rgba)
            p1_arr, p2_arr, _p3_arr, p4_arr, metrics = ref_audit.build_4panel_arrays(p["ref_path"], mod_rgba, metrics)
            p1_im = _resize_cover_pad(Image.fromarray(p1_arr, mode="RGB"), panel_w, panel_h, bg=(24, 28, 36))
            p2_im = _resize_cover_pad(Image.fromarray(p2_arr, mode="RGB"), panel_w, panel_h, bg=(24, 28, 36))
            p4_im = _resize_cover_pad(Image.fromarray(p4_arr, mode="RGB"), panel_w, panel_h, bg=(18, 22, 30))
        else:
            p1_im = _resize_cover_pad(ref_rgb, panel_w, panel_h, bg=(24, 28, 36))
            p2_im = _resize_cover_pad(mod_rgba.convert("RGB"), panel_w, panel_h, bg=(24, 28, 36))
            p4_im = Image.new("RGB", (panel_w, panel_h), (18, 22, 30))
            metrics = {"silhouette_iou": 0.0, "aspect_ratio_err_pct": 0.0, "slice_10_width_err_pct": 0.0, "plumb_line_overhang_err_pct": 0.0}

        if ortho_grid and is_ortho:
            p1_im = _apply_ortho_blueprint_grid(p1_im, p.get("ortho_scale_m"))
            p2_im = _apply_ortho_blueprint_grid(p2_im, p.get("ortho_scale_m"))

        p3_im = Image.blend(p1_im, p2_im, 0.50)

        # Stamp 10% labels onto Panel 1
        d1 = ImageDraw.Draw(p1_im)
        for pct in (20, 40, 60, 80):
            tx = int(round(panel_w * pct / 100.0))
            d1.text((max(2, tx - 10), 8), f"{pct}%", fill=CYAN, font=font_tiny)

        # Stamp quantitative metrics badge & legend onto Panel 4
        iou = float(metrics.get("silhouette_iou", 0.0))
        asp = float(metrics.get("aspect_ratio_err_pct", 0.0))
        slc = float(metrics.get("slice_10_width_err_pct", 0.0))
        plb = float(metrics.get("plumb_line_overhang_err_pct", 0.0))
        badge_col = GREEN if iou >= 0.93 else (AMBER if iou >= 0.88 else RED)

        d4 = ImageDraw.Draw(p4_im)
        badge_txt = f"IoU={iou:.3f} | Aspect d={asp:.1f}% | 10-Slice d={slc:.1f}% | Plumb d={plb:.1f}%"
        bw, bh = _text_size(d4, badge_txt, font_badge)
        d4.rounded_rectangle([6, 6, min(panel_w - 6, 18 + bw), 14 + bh], radius=5, fill=(15, 23, 42), outline=badge_col, width=2)
        d4.text((12, 9), _truncate(d4, badge_txt, font_badge, panel_w - 24), fill=badge_col, font=font_badge)

        leg_txt = "WHITE=Overlap  RED=Ref Missing  CYAN=Model Excess"
        lw, lh = _text_size(d4, leg_txt, font_tiny)
        d4.rounded_rectangle([6, panel_h - lh - 12, min(panel_w - 6, 16 + lw), panel_h - 4], radius=4, fill=(15, 23, 42))
        d4.text((11, panel_h - lh - 9), _truncate(d4, leg_txt, font_tiny, panel_w - 22), fill=TEXT_PRIMARY, font=font_tiny)

        panel_specs = [
            (str(p.get("ref_label") or os.path.basename(p["ref_path"])), CYAN if not is_ortho else AMBER, p1_im),
            (str(p.get("model_label") or "MODEL (TIGHT-BBOX)"), TEXT_PRIMARY, p2_im),
            ("50% GHOST STACK OVERLAY", AMBER, p3_im),
            (f"SILHOUETTE & EDGE DIFF (IoU={iou:.3f})", badge_col, p4_im),
        ]
        for col_i, (lbl, l_col, p_im) in enumerate(panel_specs):
            cx0 = px0 + col_i * (panel_w + inner_gap)
            draw.rectangle([cx0 - 2, py0 - 2, cx0 + panel_w + 1, py0 + pair_h + 1], outline=BORDER, width=2)
            draw.rectangle([cx0, py0, cx0 + panel_w - 1, py0 + label_h - 1], fill=PANEL_HEADER)
            draw.text((cx0 + 8, py0 + 7), _truncate(draw, lbl, font_label, panel_w - 16), fill=l_col, font=font_label)
            canvas.paste(p_im, (cx0, py0 + label_h))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, format="PNG")
    return out_path


def _compose_arch_audit_sheet(
    arch_tiles: list[dict[str, Any]],
    qa: dict[str, Any],
    out_path: str,
    ortho_grid: bool = False,
    review_badge: str = "",
) -> str:
    """Compose a high-res (3360 px wide) All-Sides, Back-Side & Architectural Macro Audit Sheet."""
    valid_tiles = [t for t in (arch_tiles or []) if t.get("path") and os.path.exists(t["path"])]
    if not valid_tiles:
        return ""

    # Group tiles into ordered diagnostic sections
    by_section: dict[str, list[dict[str, Any]]] = {
        "elevations": [],
        "doors": [],
        "bay_doors": [],
        "macros": [],
    }
    for t in valid_tiles:
        sec = str(t.get("section") or "macros").lower()
        by_section.setdefault(sec, []).append(t)

    section_meta = [
        ("elevations", "1. ALL 4 FULL-FRAME EXTERIOR ELEVATIONS (FRONT / BACK [MANDATORY] / LEFT / RIGHT)", 2, 1.50),
        ("doors", "2. HINGED DOORS — EXTERIOR & INTERIOR CLOSE-UPS (INCLUDING EVERY REAR DOOR)", 3, 4.0 / 3.0),
        ("bay_doors", "3. SECTIONAL BAY DOOR ANIMATION STRIP (t=0.0 CLOSED  |  t=0.5 MID-BEND  |  t=1.0 OPEN)", 3, 4.0 / 3.0),
        ("macros", "4. ARCHITECTURAL DETAIL MACROS (VENTS & BELT / ROOFTOP HVAC / STEPPED PARAPET / PLINTH & PILASTER)", 3, 4.0 / 3.0),
        ("prop_macros", "5. HERO PROP & PRODUCT CLOSE-UP MACROS [MANDATORY 10/10 VISUAL PROOF]", 3, 4.0 / 3.0),
    ]

    canvas_w = 3360
    pad = 24
    gap = 18
    header_h = 92
    sec_bar_h = 44
    tile_label_h = 36
    usable_w = canvas_w - pad * 2

    # Pre-compute section layouts and total canvas height
    layout_sections = []
    total_h = header_h + pad
    for sec_key, sec_title, default_cols, aspect in section_meta:
        items = by_section.get(sec_key) or []
        if not items:
            continue
        if sec_key == "elevations":
            cols = 2
        elif sec_key == "bay_doors":
            cols = min(3, len(items))
        elif sec_key == "macros" and len(items) == 4:
            cols = 4
        elif sec_key == "doors" and len(items) in (2, 4):
            cols = 2 if len(items) == 2 else 4
        else:
            cols = min(default_cols, max(1, len(items)))
        rows = math.ceil(len(items) / cols)
        tile_w = (usable_w - (cols - 1) * gap) // cols
        tile_h = max(240, int(round(tile_w / aspect)))
        cell_h = tile_label_h + tile_h
        sec_h = sec_bar_h + 10 + rows * cell_h + (rows - 1) * gap
        layout_sections.append((sec_key, sec_title, items, cols, rows, tile_w, tile_h, cell_h, total_h))
        total_h += sec_h + 24

    # Footer with up to 8 error/warning lines so architectural defects are readable right on the sheet
    footer_lines: list[tuple[str, tuple[int, int, int]]] = []
    for err in qa.get("errors", [])[:6]:
        footer_lines.append((f"[ERROR] {err}", RED))
    rem = 8 - len(footer_lines)
    if rem > 0:
        for warn in qa.get("warnings", [])[:rem]:
            footer_lines.append((f"[WARN]  {warn}", AMBER))
    if not footer_lines:
        footer_lines.append(("[OK]    0 automated QA errors and 0 warnings.", GREEN))
    else:
        tot = len(qa.get("errors", [])) + len(qa.get("warnings", []))
        if tot > len(footer_lines):
            footer_lines.append((f"... +{tot - len(footer_lines)} more item(s) in qa_report.json", TEXT_MUTED))

    footer_h = 28 + len(footer_lines) * 26
    canvas_h = total_h + footer_h

    canvas = Image.new("RGB", (canvas_w, canvas_h), BG_DARK)
    _draw_header(
        canvas,
        qa,
        "ALL-SIDES & ARCHITECTURAL MACRO AUDIT SHEET",
        header_h=header_h,
        review_badge=review_badge,
    )
    draw = ImageDraw.Draw(canvas)
    font_sec = _load_font(20, bold=True)
    font_lbl = _load_font(17, bold=True)

    for sec_key, sec_title, items, cols, _rows, tile_w, tile_h, cell_h, y_start in layout_sections:
        # Section banner bar
        draw.rounded_rectangle(
            [pad, y_start, canvas_w - pad, y_start + sec_bar_h],
            radius=6,
            fill=(30, 41, 59),
            outline=CYAN if sec_key == "elevations" else BORDER,
            width=2,
        )
        draw.text((pad + 16, y_start + 10), _truncate(draw, sec_title, font_sec, usable_w - 32), fill=CYAN if sec_key == "elevations" else TEXT_PRIMARY, font=font_sec)

        grid_y0 = y_start + sec_bar_h + 10
        for idx, item in enumerate(items):
            r = idx // cols
            c = idx % cols
            x0 = pad + c * (tile_w + gap)
            y0 = grid_y0 + r * (cell_h + gap)
            lbl = str(item.get("label") or item.get("key") or "VIEW")
            is_mandatory_back = ("BACK" in lbl.upper() and "MANDATORY" in lbl.upper()) or ("[REAR]" in lbl.upper())
            border_col = CYAN if is_mandatory_back else BORDER
            lbl_col = CYAN if is_mandatory_back else TEXT_PRIMARY

            draw.rectangle([x0 - 2, y0 - 2, x0 + tile_w + 1, y0 + cell_h + 1], outline=border_col, width=2)
            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_label_h - 1], fill=PANEL_HEADER)
            draw.text((x0 + 12, y0 + 8), _truncate(draw, lbl, font_lbl, tile_w - 24), fill=lbl_col, font=font_lbl)

            tile_im = _open_tile(item.get("path"), (tile_w, tile_h), lbl)
            if tile_im.size != (tile_w, tile_h):
                tile_im = _resize_cover_pad(tile_im, tile_w, tile_h, bg=(24, 28, 36))
            if ortho_grid and str(item.get("projection", "")).upper() == "ORTHO":
                tile_im = _apply_ortho_blueprint_grid(tile_im, item.get("ortho_scale_m"))
            canvas.paste(tile_im, (x0, y0 + tile_label_h))

    # Footer
    fy0 = canvas_h - footer_h
    draw.line([(0, fy0), (canvas_w, fy0)], fill=BORDER, width=2)
    font_foot = _load_font(16, bold=False)
    for i, (line, color) in enumerate(footer_lines):
        draw.text((pad, fy0 + 12 + i * 26), _truncate(draw, line, font_foot, usable_w), fill=color, font=font_foot)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, format="PNG")
    return out_path


def _compose_sectioned_audit_sheet(
    tiles: list[dict[str, Any]],
    qa: dict[str, Any],
    out_path: str,
    *,
    subtitle: str,
    section_meta: list[tuple[str, str, int, float]],
    canvas_w: int = 2400,
    ortho_grid: bool = False,
    review_badge: str = "",
) -> str:
    """Shared sectioned high-res contact sheet composer for UGC & non-arch surface audits."""
    valid_tiles = [t for t in (tiles or []) if t.get("path") and os.path.exists(t["path"])]
    if not valid_tiles:
        return ""

    by_section: dict[str, list[dict[str, Any]]] = {}
    default_sec = section_meta[0][0] if section_meta else "tiles"
    for t in valid_tiles:
        sec = str(t.get("section") or default_sec).lower()
        by_section.setdefault(sec, []).append(t)

    pad = 20
    gap = 16
    header_h = 84
    sec_bar_h = 40
    tile_label_h = 34
    usable_w = canvas_w - pad * 2

    layout_sections = []
    total_h = header_h + pad
    for sec_key, sec_title, default_cols, aspect in section_meta:
        items = by_section.get(sec_key) or []
        if not items:
            continue
        cols = min(default_cols, max(1, len(items)))
        rows = math.ceil(len(items) / cols)
        tile_w = (usable_w - (cols - 1) * gap) // cols
        tile_h = max(220, int(round(tile_w / aspect)))
        cell_h = tile_label_h + tile_h
        sec_h = sec_bar_h + 10 + rows * cell_h + (rows - 1) * gap
        layout_sections.append((sec_key, sec_title, items, cols, tile_w, tile_h, cell_h, total_h))
        total_h += sec_h + 20

    footer_lines = _build_footer_lines(qa)
    footer_h = 24 + len(footer_lines) * 24
    canvas_h = total_h + footer_h

    canvas = Image.new("RGB", (canvas_w, canvas_h), BG_DARK)
    _draw_header(canvas, qa, subtitle, header_h=header_h, review_badge=review_badge)
    draw = ImageDraw.Draw(canvas)
    font_sec = _load_font(18, bold=True)
    font_lbl = _load_font(15, bold=True)

    for sec_key, sec_title, items, cols, tile_w, tile_h, cell_h, y_start in layout_sections:
        is_hi = sec_key in ("avatar_fit", "surface_closeups")
        draw.rounded_rectangle(
            [pad, y_start, canvas_w - pad, y_start + sec_bar_h],
            radius=6,
            fill=(30, 41, 59),
            outline=CYAN if is_hi else BORDER,
            width=2,
        )
        draw.text(
            (pad + 14, y_start + 9),
            _truncate(draw, sec_title, font_sec, usable_w - 28),
            fill=CYAN if is_hi else TEXT_PRIMARY,
            font=font_sec,
        )
        grid_y0 = y_start + sec_bar_h + 10
        for idx, item in enumerate(items):
            r = idx // cols
            c = idx % cols
            x0 = pad + c * (tile_w + gap)
            y0 = grid_y0 + r * (cell_h + gap)
            lbl = str(item.get("label") or item.get("key") or "VIEW")
            draw.rectangle([x0 - 2, y0 - 2, x0 + tile_w + 1, y0 + cell_h + 1], outline=BORDER, width=2)
            draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + tile_label_h - 1], fill=PANEL_HEADER)
            draw.text((x0 + 10, y0 + 7), _truncate(draw, lbl, font_lbl, tile_w - 20), fill=TEXT_PRIMARY, font=font_lbl)

            tile_im = _open_tile(item.get("path"), (tile_w, tile_h), lbl)
            if tile_im.size != (tile_w, tile_h):
                tile_im = _resize_cover_pad(tile_im, tile_w, tile_h, bg=(24, 28, 36))
            if ortho_grid and str(item.get("projection", "")).upper() == "ORTHO":
                tile_im = _apply_ortho_blueprint_grid(tile_im, item.get("ortho_scale_m"))
            canvas.paste(tile_im, (x0, y0 + tile_label_h))

    fy0 = canvas_h - footer_h
    draw.line([(0, fy0), (canvas_w, fy0)], fill=BORDER, width=2)
    font_foot = _load_font(15, bold=False)
    for i, (line, color) in enumerate(footer_lines):
        draw.text((pad, fy0 + 10 + i * 24), _truncate(draw, line, font_foot, usable_w), fill=color, font=font_foot)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, format="PNG")
    return out_path


def _compose_ugc_audit_sheet(
    ugc_tiles: list[dict[str, Any]],
    qa: dict[str, Any],
    out_path: str,
    ortho_grid: bool = False,
    review_badge: str = "",
) -> str:
    """Compose the Roblox UGC Avatar Fit, Legal Bounds Cage, Underside & Macro Audit Sheet."""
    section_meta = [
        ("isolated", "1. ISOLATED 6-VIEW & WIREFRAME (SILHOUETTE, UV POLAR CAPS & TOPOLOGY)", 4, 4.0 / 3.0),
        ("avatar_fit", "2. AVATAR FIT (R15 CLASSIC & RTHRO), BOUNDS CAGE, UNDERSIDE CAVITY & 15 CM MACRO", 3, 4.0 / 3.0),
    ]
    return _compose_sectioned_audit_sheet(
        ugc_tiles,
        qa,
        out_path,
        subtitle="ROBLOX UGC AVATAR FIT & LEGAL BOUNDS AUDIT SHEET",
        section_meta=section_meta,
        canvas_w=2400,
        ortho_grid=ortho_grid,
        review_badge=review_badge,
    )


def _compose_surface_audit_sheet(
    surface_tiles: list[dict[str, Any]],
    qa: dict[str, Any],
    out_path: str,
    ortho_grid: bool = False,
    review_badge: str = "",
) -> str:
    """Compose Top (+Z), Bottom/Underside (-Z), Rear & Hero Macro Audit Sheet for non-arch assets."""
    section_meta = [
        ("surface_closeups", "ALL-SURFACE CLOSE-UP AUDIT (TOP +Z / UNDERSIDE -Z / REAR / HERO MACRO)", 2, 4.0 / 3.0),
    ]
    return _compose_sectioned_audit_sheet(
        surface_tiles,
        qa,
        out_path,
        subtitle="ALL-SURFACE CLOSE-UP AUDIT SHEET (TOP / UNDERSIDE / REAR)",
        section_meta=section_meta,
        canvas_w=2000,
        ortho_grid=ortho_grid,
        review_badge=review_badge,
    )


def compose_seam_macros_sheet(
    seam_tiles: list[dict[str, Any]],
    qa: dict[str, Any],
    out_path: str,
    *,
    review_badge: str = "",
) -> str:
    """Compose mandatory 12-slot (or N-slot) Wireframe & Clay Seam Macro Audit Sheet (`contact_sheet_seam_macros.png`)."""
    if not seam_tiles:
        return ""
    s_specs = [
        (
            str(t.get("label") or t.get("slot") or t.get("key") or "SEAM MACRO"),
            t.get("path"),
            {"projection": t.get("projection", "PERSP")},
        )
        for t in seam_tiles
    ]
    n_rows = max(1, (len(s_specs) + 1) // 2)
    _compose_grid(
        s_specs,
        cols=2,
        rows=n_rows,
        qa=qa,
        subtitle="MANDATORY CLOSE-UP WIREFRAME & CLAY SEAM MACRO AUDIT",
        out_path=out_path,
        footer_lines=_build_footer_lines(qa),
        ortho_grid=False,
        review_badge=review_badge,
    )
    return os.path.abspath(out_path)


def _load_review_badge(history_path: str, active_iteration: int = 0, qa: dict[str, Any] | None = None) -> str:
    last_iter = 0
    last_rating: float | None = None
    if history_path and os.path.isfile(history_path):
        try:
            data = json.loads(Path(history_path).read_text(encoding="utf-8-sig"))
            iters = data.get("iterations") or []
            if iters:
                last = iters[-1]
                last_iter = int(last.get("iteration", 0))
                last_rating = float(last.get("honest_rating", 0.0))
        except Exception:
            pass
    if active_iteration and int(active_iteration) > 0:
        act = int(active_iteration)
        if act == last_iter and last_rating is not None:
            return f"ITER {act}  •  {last_rating:.1f} / 10"
        if isinstance(qa, dict):
            errs = len(qa.get("errors") or [])
            warns = len(qa.get("warnings") or [])
            st = "QA PASS" if bool(qa.get("pass", errs == 0)) and errs == 0 else f"QA FAIL ({errs}E)"
            if warns > 0 and errs == 0:
                st = f"QA PASS ({warns}W)"
            return f"ITER {act}  •  {st}"
        return f"ITER {act}"
    if last_iter > 0 and last_rating is not None:
        return f"ITER {last_iter}  •  {last_rating:.1f} / 10"
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compose labeled QA & multi-reference contact sheets.")
    parser.add_argument("--manifest", help="Path to render_manifest.json from qa_pipeline.py")
    parser.add_argument("--tiles", help="Optional JSON mapping tile keys to file paths")
    parser.add_argument("--qa-json", required=True, help="Path to qa_report.json")
    parser.add_argument("--out-material", required=True, help="Output path for material 6-view contact sheet")
    parser.add_argument("--out-diagnostic", required=True, help="Output path for diagnostic 4-view contact sheet")
    parser.add_argument("--ref", default="", help="Optional explicit reference image path")
    parser.add_argument("--ref-dir", default="", help="Optional directory containing multiple reference photos")
    parser.add_argument("--out-ref", default="", help="Output path for reference comparison sheet")
    parser.add_argument("--out-arch-audit", default="", help="Optional output path for All-Sides & Architectural Macro Audit sheet (auto-generated alongside --out-material when arch_audit_tiles exist)")
    parser.add_argument("--out-ugc-audit", default="", help="Optional output path for Roblox UGC Avatar Fit & Bounds Audit sheet (auto-generated when ugc_audit_tiles exist)")
    parser.add_argument("--out-surface-audit", default="", help="Optional output path for non-arch Top/Bottom/Rear Surface Audit sheet")
    parser.add_argument("--out-seam-macros", default="", help="Optional output path for 8-slot Wireframe/Clay Seam Macros sheet (contact_sheet_seam_macros.png)")
    parser.add_argument("--ortho-grid", action="store_true", help="Overlay subtle metric grid strictly on ORTHO blueprint tiles")
    parser.add_argument("--review-history", default="", help="Optional path to reviews/review_history.json for rating header badge")
    parser.add_argument("--iteration", type=int, default=0, help="Active iteration number to display on sheet badges (prevents stale ITER N labels)")
    args = parser.parse_args(argv)

    with open(args.qa_json, encoding="utf-8") as fh:
        qa = json.load(fh)

    tiles: dict[str, dict[str, Any]] = {}
    ref_pairs: list[dict[str, Any]] = []
    arch_audit_tiles: list[dict[str, Any]] = []
    ugc_audit_tiles: list[dict[str, Any]] = []
    surface_audit_tiles: list[dict[str, Any]] = []
    topology_audit_tiles: list[dict[str, Any]] = []
    seam_macro_tiles: list[dict[str, Any]] = []
    manifest_arch_sheet = ""
    manifest_ugc_sheet = ""
    manifest_surface_sheet = ""
    manifest_topology_sheet = ""
    manifest_seam_macros_sheet = ""
    manifest_ortho_grid = False
    manifest_fast = False

    if args.manifest and os.path.exists(args.manifest):
        with open(args.manifest, encoding="utf-8") as fh:
            manifest = json.load(fh)
        tiles.update(manifest.get("tiles", {}))
        ref_pairs.extend(manifest.get("ref_pairs", []))
        arch_audit_tiles.extend(manifest.get("arch_audit_tiles", []))
        ugc_audit_tiles.extend(manifest.get("ugc_audit_tiles", []))
        surface_audit_tiles.extend(manifest.get("surface_audit_tiles", []))
        topology_audit_tiles.extend(manifest.get("topology_audit_tiles", []))
        seam_macro_tiles.extend(manifest.get("seam_macro_tiles", []))
        manifest_arch_sheet = str(manifest.get("arch_audit_sheet") or "")
        manifest_ugc_sheet = str(manifest.get("ugc_audit_sheet") or "")
        manifest_surface_sheet = str(manifest.get("surface_audit_sheet") or "")
        manifest_topology_sheet = str(manifest.get("topology_audit_sheet") or "")
        manifest_seam_macros_sheet = str(manifest.get("seam_macros_sheet") or manifest.get("seam_macro_sheet") or "")
        manifest_ortho_grid = bool(manifest.get("ortho_grid", False))
        manifest_fast = bool(manifest.get("fast", False))

    use_ortho_grid = bool(args.ortho_grid or manifest_ortho_grid)
    review_badge = _load_review_badge(args.review_history, active_iteration=int(args.iteration or 0), qa=qa)

    if args.tiles:
        raw = json.loads(args.tiles)
        if isinstance(raw, dict):
            for k, v in raw.items():
                if isinstance(v, str):
                    tiles[k] = {"path": v, "label": k.upper()}
                elif isinstance(v, dict):
                    tiles[k] = v

    # In --fast headless QA mode (zero renders), skip writing dummy "Missing tile" sheets
    if manifest_fast and not tiles:
        return 0

    def tile_entry(key: str, default_label: str, default_proj: str = "PERSP") -> tuple[str, str | None, dict[str, Any]]:
        item = dict(tiles.get(key) or {})
        item.setdefault("projection", default_proj)
        return item.get("label", default_label), item.get("path"), item

    material_specs = [
        tile_entry("hero", "HERO 3/4", "PERSP"),
        tile_entry("front", "FRONT (ORTHO)", "ORTHO"),
        tile_entry("side", "SIDE (ORTHO)", "ORTHO"),
        tile_entry("back", "BACK (ORTHO)", "ORTHO"),
        tile_entry("top", "TOP (ORTHO)", "ORTHO"),
        tile_entry("rear_34", "REAR 3/4", "PERSP"),
    ]
    _compose_grid(
        material_specs,
        cols=3,
        rows=2,
        qa=qa,
        subtitle="6-VIEW MATERIAL SHEET",
        out_path=args.out_material,
        ortho_grid=use_ortho_grid,
        review_badge=review_badge,
    )

    diagnostic_specs = [
        tile_entry("diag_wire", "WIREFRAME (HERO 3/4)", "PERSP"),
        tile_entry("diag_parts", "PART COLORS (HERO 3/4)", "PERSP"),
        tile_entry("diag_normals", "FACE ORIENTATION (BLUE=OUT / RED=FLIPPED)", "PERSP"),
        tile_entry("diag_bottom", "UNDERBODY / BOTTOM", "PERSP"),
    ]
    _compose_grid(
        diagnostic_specs,
        cols=2,
        rows=2,
        qa=qa,
        subtitle="4-VIEW DIAGNOSTIC SHEET",
        out_path=args.out_diagnostic,
        footer_lines=_build_footer_lines(qa),
        ortho_grid=False,
        review_badge=review_badge,
    )

    # Multi-reference comparison sheet
    if args.out_ref:
        existing_ref_paths = {os.path.normcase(os.path.abspath(p["ref_path"])) for p in ref_pairs if p.get("ref_path")}

        def _append_fallback_ref(rp: str) -> None:
            if not rp or not os.path.exists(rp):
                return
            nrp = os.path.normcase(os.path.abspath(rp))
            if nrp in existing_ref_paths:
                return
            existing_ref_paths.add(nrp)
            low = os.path.basename(rp).lower()
            # Real object photos are ALWAYS perspective — only explicit CAD blueprints/schematics use ORTHO!
            is_ortho = any(k in low for k in ("blueprint", "schematic", "cad_drawing"))
            use_key = "side" if "side" in low else ("front" if "front" in low else ("top" if "top" in low else "hero"))
            mod_label, mod_path, mod_meta = tile_entry(use_key, "MODEL", "ORTHO" if is_ortho else "PERSP")
            if mod_path and os.path.exists(mod_path):
                ref_pairs.append({
                    "ref_path": os.path.abspath(rp),
                    "ref_label": f"{'BLUEPRINT' if is_ortho else 'REFERENCE'} ({os.path.basename(rp)})",
                    "model_path": mod_path,
                    "model_label": f"MODEL — {mod_label}",
                    "projection": "ORTHO" if is_ortho else "PERSP",
                    "ortho_scale_m": mod_meta.get("ortho_scale_m"),
                })

        if args.ref:
            _append_fallback_ref(args.ref)
        # Only fall back to scanning raw ref_dir when render_manifest.json provided ZERO matched ref_pairs
        # (never dump alternate-loadout or unaligned photos onto mismatched default HERO 3/4 cameras!)
        if not ref_pairs and args.ref_dir and os.path.isdir(args.ref_dir):
            for fn in sorted(os.listdir(args.ref_dir)):
                if fn.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    _append_fallback_ref(os.path.join(args.ref_dir, fn))

        if ref_pairs:
            _compose_multi_ref_comparison(
                ref_pairs,
                qa=qa,
                out_path=args.out_ref,
                ortho_grid=use_ortho_grid,
                review_badge=review_badge,
            )

    # Mandatory All-Sides, Back-Side & Architectural Macro Audit Sheet (auto-composed whenever arch_audit_tiles exist!)
    qa_dirty = False
    if arch_audit_tiles:
        out_arch = (
            args.out_arch_audit
            or manifest_arch_sheet
            or os.path.join(os.path.dirname(os.path.abspath(args.out_material)), "contact_sheet_arch_audit.png")
        )
        composed_arch = _compose_arch_audit_sheet(
            arch_audit_tiles,
            qa=qa,
            out_path=out_arch,
            ortho_grid=use_ortho_grid,
            review_badge=review_badge,
        )
        if composed_arch:
            abs_arch = os.path.abspath(composed_arch)
            prop_macros_n = sum(1 for t in arch_audit_tiles if str(t.get("section") or "") == "prop_macros")
            if qa.get("arch_audit_sheet") != abs_arch or qa.get("prop_macro_count") != prop_macros_n:
                qa["arch_audit_sheet"] = abs_arch
                qa["prop_macro_count"] = prop_macros_n
                qa_dirty = True

    # Roblox UGC Avatar Fit & Legal Bounds Audit Sheet
    if ugc_audit_tiles:
        out_ugc = (
            args.out_ugc_audit
            or manifest_ugc_sheet
            or os.path.join(os.path.dirname(os.path.abspath(args.out_material)), "contact_sheet_ugc_audit.png")
        )
        composed_ugc = _compose_ugc_audit_sheet(
            ugc_audit_tiles,
            qa=qa,
            out_path=out_ugc,
            ortho_grid=use_ortho_grid,
            review_badge=review_badge,
        )
        if composed_ugc:
            abs_ugc = os.path.abspath(composed_ugc)
            if qa.get("ugc_audit_sheet") != abs_ugc:
                qa["ugc_audit_sheet"] = abs_ugc
                qa_dirty = True

    # Non-architectural Top/Bottom/Rear Surface Close-up Sheet
    if surface_audit_tiles:
        out_surf = (
            args.out_surface_audit
            or manifest_surface_sheet
            or os.path.join(os.path.dirname(os.path.abspath(args.out_material)), "contact_sheet_surface_audit.png")
        )
        composed_surf = _compose_surface_audit_sheet(
            surface_audit_tiles,
            qa=qa,
            out_path=out_surf,
            ortho_grid=use_ortho_grid,
            review_badge=review_badge,
        )
        if composed_surf:
            abs_surf = os.path.abspath(composed_surf)
            if qa.get("surface_audit_sheet") != abs_surf:
                qa["surface_audit_sheet"] = abs_surf
                qa_dirty = True

    # Mandatory Light-Gray Clay + Wireframe Close-Up Topology Macro Sheet (exposes shading warps & Delaunay poles!)
    if topology_audit_tiles:
        out_topo = (
            manifest_topology_sheet
            or os.path.join(os.path.dirname(os.path.abspath(args.out_material)), "contact_sheet_topology.png")
        )
        t_specs = [
            (str(t.get("label") or "TOPOLOGY"), t.get("path"), {"projection": t.get("projection", "PERSP")})
            for t in topology_audit_tiles
        ]
        n_rows_t = max(1, (len(t_specs) + 1) // 2)
        _compose_grid(
            t_specs,
            cols=2,
            rows=n_rows_t,
            qa=qa,
            subtitle="CLAY & WIREFRAME TOPOLOGY MACRO AUDIT",
            out_path=out_topo,
            footer_lines=_build_footer_lines(qa),
            ortho_grid=False,
            review_badge=review_badge,
        )
        abs_topo = os.path.abspath(out_topo)
        if qa.get("topology_sheet") != abs_topo:
            qa["topology_sheet"] = abs_topo
            qa_dirty = True

    # Velum Forge v3.2: Mandatory 8-Slot Wireframe & Clay Seam Macro Audit Sheet (`contact_sheet_seam_macros.png`)
    if seam_macro_tiles:
        out_seam = (
            args.out_seam_macros
            or manifest_seam_macros_sheet
            or os.path.join(os.path.dirname(os.path.abspath(args.out_material)), "contact_sheet_seam_macros.png")
        )
        composed_seam = compose_seam_macros_sheet(
            seam_macro_tiles,
            qa=qa,
            out_path=out_seam,
            review_badge=review_badge,
        )
        if composed_seam:
            abs_seam = os.path.abspath(composed_seam)
            if qa.get("seam_macros_sheet") != abs_seam or qa.get("seam_macro_sheet") != abs_seam:
                qa["seam_macros_sheet"] = abs_seam
                qa["seam_macro_sheet"] = abs_seam
                qa["seam_macro_count"] = len(seam_macro_tiles)
                qa_dirty = True

    if qa_dirty:
        try:
            with open(args.qa_json, "w", encoding="utf-8") as fh:
                json.dump(qa, fh, indent=2)
        except OSError:
            pass

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
