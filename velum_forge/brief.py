"""Stage 0 Pre-Build Forensic Spec, Foreground Segmentation & Measurement Sheet (`velum_forge.brief`).

Eliminates Stage 0 misclassification, background-contaminated palettes, and raw-canvas aspect illusions
before writing any 3D geometry:
- `segment_foreground_mask(pil_img)` — 3-mode foreground extractor (`alpha`, `studio_backdrop`,
  `outdoor_perspective`) returning binary mask, tight bbox, subject aspect, and foreground-only
  `mean / p25 / p75` hex swatches.
- `generate_ref_measurement_sheet(img_path, out_grid_path, crops_dir=None)` — 2x upscaled annotated
  reference sheet with `20 px` + `10%` X/Y rulers, tight bbox readout, and `3x` zoomed quadrant crops.
- `analyze_references_dir(asset_dir)` — batch Stage 0 measurement pass on `<asset_dir>/references/`.
- `build_asset_brief(asset_dir, ...)` — locks `<asset_dir>/asset_brief.json` + `PROPORTION_SHEET.md`
  against the resolved `GenreMethodology`.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .genres.registry import resolve_methodology

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}


def _rgb_to_hex(rgb: np.ndarray | tuple[int, int, int] | list[float]) -> str:
    r, g, b = (max(0, min(255, int(round(float(c))))) for c in rgb[:3])
    return f"#{r:02X}{g:02X}{b:02X}"


def _extract_foreground_palette(fg_rgb: np.ndarray, *, bg_is_bright: bool = False) -> dict[str, Any]:
    """Compute foreground-only `mean / p25 / p75` hex swatches and dominant clusters."""
    if fg_rgb.size == 0:
        fallback = ["#12687A", "#E8B914", "#EEF2EB", "#1E293B"]
        return {"mean": fallback[0], "p25": fallback[1], "p75": fallback[2], "dominant": fallback}

    pts = fg_rgb.reshape(-1, 3)
    if bg_is_bright and len(pts) > 64:
        non_halo = pts[np.min(pts, axis=1) < 245]
        if len(non_halo) >= max(32, len(pts) // 4):
            pts = non_halo

    mean_hex = _rgb_to_hex(np.mean(pts, axis=0))
    p25_hex = _rgb_to_hex(np.percentile(pts, 25, axis=0))
    p75_hex = _rgb_to_hex(np.percentile(pts, 75, axis=0))

    # Subsample up to 40,000 pixels for fast MEDIANCUT clustering
    if len(pts) > 40000:
        step = max(1, len(pts) // 40000)
        sample_pts = pts[::step]
    else:
        sample_pts = pts

    small = Image.fromarray(sample_pts.reshape(-1, 1, 3).astype(np.uint8)).quantize(
        colors=12, method=Image.Quantize.MEDIANCUT
    )
    pal = small.getpalette() or []
    scored: list[tuple[float, str]] = []
    for cnt, idx in (small.getcolors() or []):
        base = idx * 3
        if base + 2 < len(pal):
            rc, gc, bc = pal[base], pal[base + 1], pal[base + 2]
            c_max = max(rc, gc, bc)
            c_min = min(rc, gc, bc)
            sat = (c_max - c_min) / max(c_max, 1)
            weight = 0.10 if sat < 0.12 else (0.45 + sat * 2.2)
            scored.append((float(cnt) * weight, f"#{rc:02X}{gc:02X}{bc:02X}"))
    scored.sort(key=lambda item: item[0], reverse=True)

    dominant: list[str] = []
    for _score, hx in scored:
        if hx not in dominant:
            dominant.append(hx)
        if len(dominant) >= 5:
            break
    if not dominant:
        dominant = [mean_hex, p25_hex, p75_hex]

    return {
        "mean": mean_hex,
        "p25": p25_hex,
        "p75": p75_hex,
        "dominant": dominant,
    }


def _flood_fill_border_bg(bg_candidate: np.ndarray) -> np.ndarray:
    """Return boolean mask of pixels in `bg_candidate` connected to any image border."""
    h, w = bg_candidate.shape
    scale = max(1.0, max(h, w) / 256.0)
    if scale > 1.0:
        sw = max(16, int(round(w / scale)))
        sh = max(16, int(round(h / scale)))
        small = np.asarray(
            Image.fromarray((bg_candidate.astype(np.uint8) * 255)).resize((sw, sh), Image.Resampling.NEAREST)
        ) > 127
    else:
        sw, sh = w, h
        small = bg_candidate.copy()

    visited = np.zeros((sh, sw), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    for x in range(sw):
        if small[0, x] and not visited[0, x]:
            visited[0, x] = True
            q.append((0, x))
        if small[sh - 1, x] and not visited[sh - 1, x]:
            visited[sh - 1, x] = True
            q.append((sh - 1, x))
    for y in range(sh):
        if small[y, 0] and not visited[y, 0]:
            visited[y, 0] = True
            q.append((y, 0))
        if small[y, sw - 1] and not visited[y, sw - 1]:
            visited[y, sw - 1] = True
            q.append((y, sw - 1))

    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < sh and 0 <= nx < sw and not visited[ny, nx] and small[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))

    if scale > 1.0:
        vis_full = np.asarray(
            Image.fromarray((visited.astype(np.uint8) * 255)).resize((w, h), Image.Resampling.NEAREST)
        ) > 127
        # Restrict upscaled mask cleanly to full-res candidate pixels (plus 1-pass border cleanup)
        return vis_full & bg_candidate
    return visited


def _remove_tiny_specks(mask: np.ndarray, min_neighbors: int = 3) -> np.ndarray:
    """Suppress isolated 1-2 px border noise speckles using fast 3x3 neighbor voting."""
    if mask.shape[0] < 4 or mask.shape[1] < 4:
        return mask
    pad = np.pad(mask.astype(np.uint8), 1, mode="constant", constant_values=0)
    nbrs = (
        pad[:-2, :-2] + pad[:-2, 1:-1] + pad[:-2, 2:]
        + pad[1:-1, :-2] + pad[1:-1, 2:]
        + pad[2:, :-2] + pad[2:, 1:-1] + pad[2:, 2:]
    )
    return mask & (nbrs >= min_neighbors)


def segment_foreground_mask(pil_img: Image.Image | str | Path) -> dict[str, Any]:
    """Segment subject foreground from background using alpha, studio flood-fill, or outdoor saliency.

    Returns:
        dict with keys:
        - `mask`: `np.ndarray` (`bool`, shape `(H, W)`)
        - `bbox`: `(x0, y0, x1, y1)` tight foreground bounds (`x1 > x0, y1 > y0`)
        - `width_px`, `height_px`, `bbox_width_px`, `bbox_height_px`
        - `subject_aspect_w_over_h`: `float | None` (`None` for `outdoor_perspective`!)
        - `raw_bbox_aspect_w_over_h`: `float`
        - `segmentation_mode`: `"alpha"`, `"studio_backdrop"`, or `"outdoor_perspective"`
        - `palette_hex`: `{"mean": "#...", "p25": "#...", "p75": "#...", "dominant": [...]}`
        - `dominant_palette`: `list[str]`
    """
    if isinstance(pil_img, (str, Path)):
        with Image.open(pil_img) as opened:
            rgba = opened.convert("RGBA")
    else:
        rgba = pil_img.convert("RGBA")

    w, h = rgba.size
    arr = np.asarray(rgba, dtype=np.uint8)
    alpha = arr[..., 3]
    rgb = arr[..., :3].astype(np.float32)

    fg_mask: np.ndarray | None = None
    mode = "outdoor_perspective"
    bg_is_bright = False

    # 1. Alpha channel segmentation (only when meaningful border transparency exists)
    border_alpha = np.concatenate([alpha[0, :], alpha[-1, :], alpha[:, 0], alpha[:, -1]])
    if np.min(alpha) < 240 and np.any(alpha > 32) and np.mean(border_alpha < 200) > 0.05:
        cand = alpha > 128
        if np.sum(cand) < 32:
            cand = alpha > 32
        if np.sum(cand) >= 16:
            fg_mask = cand
            mode = "alpha"

    # 2. Studio backdrop corner-seeded flood-fill
    if fg_mask is None and min(w, h) >= 16:
        b_strip = max(1, min(4, min(h, w) // 20))
        border_px = np.concatenate(
            [
                rgb[:b_strip, :].reshape(-1, 3),
                rgb[-b_strip:, :].reshape(-1, 3),
                rgb[:, :b_strip].reshape(-1, 3),
                rgb[:, -b_strip:].reshape(-1, 3),
            ],
            axis=0,
        )
        cp = max(4, min(14, min(h, w) // 12))
        corners = [
            rgb[:cp, :cp].reshape(-1, 3),
            rgb[:cp, -cp:].reshape(-1, 3),
            rgb[-cp:, :cp].reshape(-1, 3),
            rgb[-cp:, -cp:].reshape(-1, 3),
        ]
        corner_meds = [np.median(c, axis=0) for c in corners]
        max_corner_diff = max(float(np.linalg.norm(a - b)) for a in corner_meds for b in corner_meds)
        border_std = float(np.mean(np.std(border_px, axis=0)))

        if border_std < 30.0 and max_corner_diff < 48.0:
            bg_med = np.median(border_px, axis=0)
            dist = np.linalg.norm(rgb - bg_med[None, None, :], axis=-1)
            tol = max(20.0, min(42.0, border_std * 2.2 + 18.0))
            bg_cand = dist <= tol

            # Suppress soft studio contact shadows on bright white/gray sweeps
            if float(np.mean(bg_med)) > 205.0:
                bg_is_bright = True
                sat_span = np.max(rgb, axis=-1) - np.min(rgb, axis=-1)
                luma = np.mean(rgb, axis=-1)
                soft_shadow = (sat_span < 22.0) & (luma > 155.0) & (dist <= 70.0)
                bg_cand = bg_cand | soft_shadow

            bg_conn = _flood_fill_border_bg(bg_cand)
            cand_fg = _remove_tiny_specks(~bg_conn, min_neighbors=3)
            fg_frac = float(np.mean(cand_fg))
            if 0.005 <= fg_frac <= 0.96:
                ys_c, xs_c = np.where(cand_fg)
                if len(xs_c) > 25 and (xs_c.max() - xs_c.min() + 1) >= 6 and (ys_c.max() - ys_c.min() + 1) >= 6:
                    fg_mask = cand_fg
                    mode = "studio_backdrop"

    # 3. Outdoor perspective fallback: center-weighted edge-density + border-distance saliency
    if fg_mask is None:
        mode = "outdoor_perspective"
        border_px = np.vstack([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]])
        bg_med = np.median(border_px, axis=0)
        color_dist = np.linalg.norm(rgb - bg_med[None, None, :], axis=-1)
        luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]
        gx = np.abs(np.diff(luma, axis=1, prepend=luma[:, :1]))
        gy = np.abs(np.diff(luma, axis=0, prepend=luma[:1, :]))
        edge_mag = np.hypot(gx, gy)

        yy, xx = np.mgrid[0:h, 0:w]
        nx = (xx - 0.5 * w) / max(0.36 * w, 1.0)
        ny = (yy - 0.52 * h) / max(0.36 * h, 1.0)
        center_prior = np.exp(-0.5 * (nx * nx + ny * ny))

        saliency = (color_dist + 1.6 * edge_mag) * center_prior
        # Restrict outdoor saliency away from extreme sky/ground borders when selecting core subject pixels
        inner = np.zeros((h, w), dtype=bool)
        my = max(1, int(round(h * 0.08)))
        mx = max(1, int(round(w * 0.08)))
        inner[my : max(my + 1, h - my), mx : max(mx + 1, w - mx)] = True
        inner_vals = saliency[inner] if np.any(inner) else saliency.ravel()
        thresh = float(np.percentile(inner_vals, 52.0))
        fg_mask = inner & (saliency >= thresh)
        if np.sum(fg_mask) < 32:
            fg_mask = inner if np.any(inner) else np.ones((h, w), dtype=bool)

    ys, xs = np.where(fg_mask)
    if len(xs) > 0 and len(ys) > 0:
        x0, y0 = int(xs.min()), int(ys.min())
        x1, y1 = int(xs.max()) + 1, int(ys.max()) + 1
    else:
        x0, y0, x1, y1 = 0, 0, w, h
        fg_mask = np.ones((h, w), dtype=bool)

    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)
    raw_aspect = round(bw / bh, 3)
    subj_aspect = None if mode == "outdoor_perspective" else raw_aspect

    fg_rgb = arr[fg_mask][:, :3]
    pal = _extract_foreground_palette(fg_rgb, bg_is_bright=bg_is_bright)

    return {
        "mask": fg_mask,
        "bbox": (x0, y0, x1, y1),
        "width_px": int(w),
        "height_px": int(h),
        "bbox_width_px": int(bw),
        "bbox_height_px": int(bh),
        "subject_aspect_w_over_h": subj_aspect,
        "raw_bbox_aspect_w_over_h": raw_aspect,
        "segmentation_mode": mode,
        "palette_hex": pal,
        "dominant_palette": list(pal["dominant"]),
    }


def _load_font(size: int = 13) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for cand in ("arial.ttf", "DejaVuSans.ttf", "segoeui.ttf"):
        try:
            return ImageFont.truetype(cand, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def generate_ref_measurement_sheet(
    img_path: str | Path,
    out_grid_path: str | Path,
    crops_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Generate a 2x upscaled annotated measurement sheet (`20 px` + `10%` rulers, tight bbox & `3x` crops)."""
    src = Path(img_path)
    out_grid = Path(out_grid_path)
    out_grid.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src) as raw:
        im_rgba = raw.convert("RGBA")
        seg = segment_foreground_mask(im_rgba)
        w, h = im_rgba.size

        scale = 2
        margin_l = 58
        margin_t = 76
        margin_r = 56
        margin_b = 44

        up_w, up_h = w * scale, h * scale
        upscaled = im_rgba.convert("RGB").resize((up_w, up_h), Image.Resampling.BICUBIC)

        canvas = Image.new("RGB", (up_w + margin_l + margin_r, up_h + margin_t + margin_b), (14, 19, 30))
        canvas.paste(upscaled, (margin_l, margin_t))

        draw = ImageDraw.Draw(canvas, "RGBA")
        font_hdr = _load_font(16)
        font_sm = _load_font(11)

        # Header & foreground swatch bar
        x0, y0, x1, y1 = seg["bbox"]
        bw, bh = seg["bbox_width_px"], seg["bbox_height_px"]
        aspect_txt = f"{seg['subject_aspect_w_over_h']:.3f}" if seg["subject_aspect_w_over_h"] is not None else f"n/a (outdoor_perspective, raw={seg['raw_bbox_aspect_w_over_h']:.3f})"
        pal = seg["palette_hex"]
        hdr_txt = (
            f"{src.name} ({w}x{h}px -> 2x) | mode={seg['segmentation_mode']} | "
            f"bbox=({x0},{y0},{x1},{y1}) [{bw}x{bh}px] | W/H={aspect_txt}"
        )
        draw.text((14, 10), hdr_txt, fill=(241, 245, 249), font=font_hdr)

        # Draw foreground-only swatches (mean, p25, p75)
        sx = 14
        for lbl_sw, hx in (("mean", pal["mean"]), ("p25", pal["p25"]), ("p75", pal["p75"])):
            draw.rectangle([sx, 38, sx + 22, 58], fill=hx, outline=(226, 232, 240), width=1)
            draw.text((sx + 28, 41), f"{lbl_sw}:{hx}", fill=(203, 213, 225), font=font_sm)
            sx += 135

        # 20 px original-image coordinate lines (every 40 px on 2x canvas)
        for px_x in range(0, w + 1, 20):
            gx = margin_l + px_x * scale
            major = (px_x % 100 == 0)
            col = (34, 211, 238, 125 if major else 55)
            draw.line([(gx, margin_t), (gx, margin_t + up_h)], fill=col, width=1)
            if major or px_x == w:
                draw.text((gx - 10, margin_t - 16), f"{px_x}", fill=(34, 211, 238), font=font_sm)

        for px_y in range(0, h + 1, 20):
            gy = margin_t + px_y * scale
            major = (px_y % 100 == 0)
            col = (34, 211, 238, 125 if major else 55)
            draw.line([(margin_l, gy), (margin_l + up_w, gy)], fill=col, width=1)
            if major or px_y == h:
                draw.text((10, gy - 6), f"{px_y}", fill=(34, 211, 238), font=font_sm)

        # 10% percentile X/Y ticks along bottom & right margins
        for pct in range(0, 101, 10):
            px = margin_l + int(round((pct / 100.0) * up_w))
            py = margin_t + int(round((pct / 100.0) * up_h))
            draw.line([(px, margin_t + up_h), (px, margin_t + up_h + 7)], fill=(251, 191, 36), width=2)
            draw.text((px - 11, margin_t + up_h + 11), f"{pct}%", fill=(251, 191, 36), font=font_sm)
            draw.line([(margin_l + up_w, py), (margin_l + up_w + 7, py)], fill=(251, 191, 36), width=2)
            draw.text((margin_l + up_w + 10, py - 6), f"{pct}%", fill=(251, 191, 36), font=font_sm)

        # Tight foreground bounding box overlay
        bx0 = margin_l + x0 * scale
        by0 = margin_t + y0 * scale
        bx1 = margin_l + x1 * scale
        by1 = margin_t + y1 * scale
        draw.rectangle([bx0, by0, bx1, by1], outline=(34, 197, 94), width=3)
        draw.rectangle([bx0, max(margin_t, by0 - 20), min(margin_l + up_w, bx0 + 185), by0], fill=(22, 163, 74, 215))
        draw.text((bx0 + 6, max(margin_t, by0 - 17)), f"FG {bw}x{bh}px | W/H={aspect_txt.split()[0]}", fill=(255, 255, 255), font=font_sm)

        canvas.save(out_grid, format="PNG")

        # 3x auto-zoomed quadrant crops around tight foreground bbox
        crop_paths: list[dict[str, Any]] = []
        if crops_dir is not None:
            cdir = Path(crops_dir)
            cdir.mkdir(parents=True, exist_ok=True)
            xm = x0 + bw // 2
            ym = y0 + bh // 2
            pad_x = max(8, int(round(bw * 0.08)))
            pad_y = max(8, int(round(bh * 0.08)))
            quads = {
                "top_left": (max(0, x0 - pad_x), max(0, y0 - pad_y), min(w, xm + pad_x), min(h, ym + pad_y)),
                "top_right": (max(0, xm - pad_x), max(0, y0 - pad_y), min(w, x1 + pad_x), min(h, ym + pad_y)),
                "bottom_left": (max(0, x0 - pad_x), max(0, ym - pad_y), min(w, xm + pad_x), min(h, y1 + pad_y)),
                "bottom_right": (max(0, xm - pad_x), max(0, ym - pad_y), min(w, x1 + pad_x), min(h, y1 + pad_y)),
                "center_detail": (
                    max(0, x0 + bw // 4 - pad_x),
                    max(0, y0 + bh // 4 - pad_y),
                    min(w, x1 - bw // 4 + pad_x),
                    min(h, y1 - bh // 4 + pad_y),
                ),
            }
            rgb_full = im_rgba.convert("RGB")
            for q_name, q_box in quads.items():
                if q_box[2] - q_box[0] < 4 or q_box[3] - q_box[1] < 4:
                    continue
                cropped = rgb_full.crop(q_box)
                zoomed = cropped.resize((cropped.width * 3, cropped.height * 3), Image.Resampling.LANCZOS)
                q_path = cdir / f"crop_{src.stem}_{q_name}.png"
                zoomed.save(q_path, format="PNG")
                crop_paths.append({"quadrant": q_name, "bbox": list(q_box), "path": str(q_path.resolve())})

    return {
        "source": str(src.resolve()),
        "grid_path": str(out_grid.resolve()),
        "crops": crop_paths,
        "bbox": list(seg["bbox"]),
        "bbox_width_px": seg["bbox_width_px"],
        "bbox_height_px": seg["bbox_height_px"],
        "subject_aspect_w_over_h": seg["subject_aspect_w_over_h"],
        "raw_bbox_aspect_w_over_h": seg["raw_bbox_aspect_w_over_h"],
        "segmentation_mode": seg["segmentation_mode"],
        "palette_hex": seg["palette_hex"],
        "dominant_palette": seg["dominant_palette"],
    }


def analyze_references_dir(asset_dir: str | Path) -> dict[str, Any]:
    """Run Stage 0 foreground segmentation + 20 px measurement grids + 3x crops on `<asset_dir>/references/`."""
    ad = Path(asset_dir).resolve()
    ref_dir = ad / "references"
    crops_dir = ref_dir / "crops"
    results: list[dict[str, Any]] = []

    if ref_dir.is_dir():
        for rf in sorted(ref_dir.iterdir()):
            if not rf.is_file() or rf.suffix.lower() not in IMAGE_EXTS:
                continue
            if rf.stem.startswith(("grid_", "annotated_", "crop_")):
                continue
            grid_out = ref_dir / f"grid_{rf.stem}.png"
            results.append(generate_ref_measurement_sheet(rf, grid_out, crops_dir=crops_dir))

    merged_palette: list[str] = []
    for item in results:
        for hx in item.get("dominant_palette", []):
            if hx not in merged_palette:
                merged_palette.append(hx)

    summary = {
        "asset_dir": str(ad),
        "references_dir": str(ref_dir),
        "crops_dir": str(crops_dir) if results else None,
        "count": len(results),
        "extracted_palette": merged_palette[:6],
        "references": results,
    }
    if ref_dir.is_dir():
        out_json = ref_dir / "ref_analysis.json"
        out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        summary["analysis_json"] = str(out_json)
    return summary


def _default_anchor_datum(kind: str, subcategory: str, ugc_type: str | None) -> dict[str, Any]:
    if kind == "retexture":
        return {
            "mode": "in_place_source_blend",
            "preserve_project_workspaces": True,
            "preserve_render_and_units": True,
            "preserve_object_transform": True,
            "subcategory": subcategory,
        }
    if kind == "ugc":
        return {
            "authoring_scale": "1:1 m (NEVER ARCH_SCALE 4.0x)",
            "export_scale_studs_per_m": round(1.0 / 0.28, 4),
            "r15_head_studs": [1.20, 1.20, 1.20],
            "r15_upper_torso_studs": [2.0, 2.0, 1.0],
            "ugc_type": ugc_type or subcategory,
        }
    if kind in ("building", "arch"):
        return {
            "ground_z_m": 0.0,
            "door_height_m": 2.13,
            "authoring_unit": "1:1 m -> 4.0x .blend (11 workspaces)",
        }
    return {
        "ground_z_m": 0.0,
        "authoring_unit": "1:1 m",
    }


def _render_proportion_sheet_md(brief: dict[str, Any]) -> str:
    meth = brief["methodology"]
    lines = [
        f"# Stage 0 Proportion Sheet & Engineering Brief — {brief['title']}",
        "",
        f"- **Category / Subcategory:** `{brief['category']}` / `{brief['subcategory']}` ({meth['label']})",
        f"- **QA Profile:** `{meth['qa_profile']}` | **Default Max Tris:** `{meth['default_max_tris']:,}` | **Bake Res:** `{meth['default_bake_res']}x{meth['default_bake_res']}`",
        f"- **Prompt:** {brief['prompt']}",
        "",
        "## 1. Anchor Datum & Scale Contract",
        "```json",
        json.dumps({"anchor_datum": brief["anchor_datum"], "scale_export_contract": meth["scale_export_contract"]}, indent=2),
        "```",
        "",
        "## 2. Proportion Grammar & Measured Proportions",
    ]
    mp = brief.get("measured_proportions") or {}
    for k, desc in meth["proportion_grammar"].items():
        val = mp.get(k, "<MEASURE FROM REF / WEB SPEC BEFORE MODELING>")
        lines.append(f"- **`{k}`**: `{val}` — *{desc}*")
    for k, v in mp.items():
        if k not in meth["proportion_grammar"]:
            lines.append(f"- **`{k}`**: `{v}`")

    ref_an = brief.get("reference_analysis") or {}
    refs = ref_an.get("references") or []
    lines.extend(["", "## 3. Reference Measurement Grids & Foreground-Only Palettes"])
    if refs:
        for r in refs:
            lines.append(
                f"- `{Path(r['source']).name}` (`mode={r['segmentation_mode']}`, `bbox={r['bbox']}`, "
                f"`aspect={r['subject_aspect_w_over_h']}`, `palette={r['palette_hex']}`) -> Grid: `{r['grid_path']}`"
            )
    else:
        lines.append("- *(No reference images found in `references/` — research & lock dimensions before modeling.)*")

    lines.extend(["", "## 4. Feature Inventory & Detail Strategy"])
    for item in brief.get("feature_inventory") or []:
        lines.append(f"- [ ] {item}")
    lines.extend(
        [
            "",
            "```json",
            json.dumps(brief["detail_strategy"], indent=2),
            "```",
            "",
            "## 5. Subcategory Construction Rules",
        ]
    )
    for rule in meth["construction_rules"]:
        lines.append(f"- {rule}")
    lines.extend(["", "## 6. Anti-Pattern Banlist"])
    for ban in meth["anti_pattern_banlist"]:
        lines.append(f"- {ban}")
    lines.extend(["", "## 7. Mandatory Audits & Post-Export Verifiers"])
    lines.append(f"- **Enabled Audits:** {', '.join(f'`{a}`' for a in meth['enabled_audits'])}")
    for m in meth["macro_camera_recipe"]:
        lines.append(f"- **Macro View:** {m}")
    for v in meth["post_export_verifiers"]:
        lines.append(f"- **Post-Export:** {v}")
    lines.append("")
    return "\n".join(lines)


def build_asset_brief(
    asset_dir: str | Path,
    *,
    kind: str | None = None,
    subcategory: str | None = None,
    prompt: str = "",
    ugc_type: str | None = None,
    anchor_datum: dict[str, Any] | None = None,
    measured_proportions: dict[str, Any] | None = None,
    feature_inventory: list[str] | None = None,
    real_world_specs: dict[str, Any] | None = None,
    detail_strategy: dict[str, Any] | None = None,
    run_ref_analysis: bool = True,
) -> dict[str, Any]:
    """Generate and persist `<asset_dir>/asset_brief.json` and `<asset_dir>/PROPORTION_SHEET.md`."""
    ad = Path(asset_dir).resolve()
    ad.mkdir(parents=True, exist_ok=True)

    spec_path = ad / "asset_spec.json"
    spec: dict[str, Any] = {}
    if spec_path.is_file():
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        except Exception:
            spec = {}

    resolved_kind = str(kind or spec.get("kind") or "prop").strip().lower()
    resolved_prompt = str(prompt or spec.get("prompt") or ad.name.replace("_", " ").title()).strip()
    resolved_ugc_type = ugc_type or spec.get("ugc_type")
    resolved_sub = subcategory or spec.get("subcategory") or (resolved_ugc_type if resolved_kind == "ugc" else None)

    methodology = resolve_methodology(resolved_kind, subcategory=resolved_sub, prompt=resolved_prompt)
    if methodology.kind == "ugc" and not resolved_ugc_type:
        resolved_ugc_type = methodology.subcategory

    ref_analysis = analyze_references_dir(ad) if run_ref_analysis else {"count": 0, "references": [], "extracted_palette": []}

    merged_anchor = _default_anchor_datum(methodology.kind, methodology.subcategory, resolved_ugc_type)
    if isinstance(anchor_datum, dict):
        merged_anchor.update(anchor_datum)

    merged_props: dict[str, Any] = {}
    for r in ref_analysis.get("references") or []:
        if r.get("subject_aspect_w_over_h") is not None:
            merged_props.setdefault("reference_subject_aspect_w_over_h", r["subject_aspect_w_over_h"])
            break
    if isinstance(measured_proportions, dict):
        merged_props.update(measured_proportions)

    inv = list(feature_inventory or [])
    if not inv:
        inv = [f"Lock `{k}` ({desc})" for k, desc in methodology.proportion_grammar.items()]

    specs_block: dict[str, Any] = {
        "target_length_m": float(spec.get("target_length_m") or methodology.default_length_m),
        "reference_urls": list(spec.get("reference_urls") or []),
        "allow_web_research": bool(spec.get("allow_web_research", False)),
    }
    if isinstance(real_world_specs, dict):
        specs_block.update(real_world_specs)

    det_strat: dict[str, Any] = {
        "detail_tier": str(spec.get("detail_tier") or "standard"),
        "geometry_threshold_mm": 2.0,
        "texture_only_below_mm": 2.0,
        "default_max_tris": methodology.default_max_tris,
        "default_bake_res": methodology.default_bake_res,
    }
    if isinstance(detail_strategy, dict):
        det_strat.update(detail_strategy)

    brief: dict[str, Any] = {
        "schema": "velum-forge/asset-brief/v2",
        "slug": str(spec.get("slug") or ad.name),
        "title": str(spec.get("title") or ad.name.replace("_", " ").title()),
        "category": methodology.kind,
        "subcategory": methodology.subcategory,
        "ugc_type": resolved_ugc_type,
        "prompt": resolved_prompt,
        "real_world_specs": specs_block,
        "anchor_datum": merged_anchor,
        "measured_proportions": merged_props,
        "feature_inventory": inv,
        "detail_strategy": det_strat,
        "methodology": methodology.to_dict(),
        "reference_analysis": ref_analysis,
    }

    brief_path = ad / "asset_brief.json"
    prop_md_path = ad / "PROPORTION_SHEET.md"
    brief_path.write_text(json.dumps(brief, indent=2), encoding="utf-8")
    prop_md_path.write_text(_render_proportion_sheet_md(brief), encoding="utf-8")
    brief["brief_path"] = str(brief_path)
    brief["proportion_sheet_path"] = str(prop_md_path)
    return brief
