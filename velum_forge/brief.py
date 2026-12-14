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

import base64
import json
import math
import os
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .genres.registry import canonical_kind, resolve_methodology

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_GENERATED_REF_PREFIXES = ("grid_", "annotated_", "crop_", "depth_", "normal_", "relief_")

# Category-aware per-part / per-feature inspection zones in normalized tight-bbox coordinates:
# `(part_id, label, x0_frac, y0_frac, x1_frac, y1_frac, check_presence)`
# Coordinates assume standard horizontal orientation where `x=0` is LEFT and `x=1` is RIGHT.
# For `weapon`, zones are authored assuming muzzle-RIGHT (`x=1`) and mirrored automatically when muzzle faces LEFT.
CATEGORY_FEATURE_ZONES: dict[str, list[tuple[str, str, float, float, float, float, bool]]] = {
    "weapon": [
        ("stock_rear", "Stock / Rear Brace / Hinge", 0.00, 0.14, 0.34, 0.78, True),
        ("rear_receiver_controls", "Rear Receiver, Charging Handle & Selector", 0.25, 0.16, 0.50, 0.60, False),
        ("upper_receiver_ejection", "Upper Receiver, Ejection Port & BCG", 0.38, 0.14, 0.68, 0.56, False),
        ("optic_top_rail", "Optic / Scope / Riser / Top Rail", 0.26, 0.00, 0.74, 0.36, True),
        ("pistol_grip_trigger", "Pistol Grip, Trigger & Trigger Guard", 0.26, 0.42, 0.54, 0.96, False),
        ("magazine_magwell", "Magwell, Release & Curved Magazine", 0.44, 0.40, 0.74, 1.00, True),
        ("handguard_mlok", "Handguard, M-LOK Slots & Front Bevel", 0.58, 0.16, 0.90, 0.58, False),
        ("foregrip_underbarrel", "Foregrip / Underbarrel Rail Mount", 0.60, 0.42, 0.88, 0.90, True),
        ("muzzle_barrel", "Barrel, Flash Hider / Suppressor / Muzzle", 0.78, 0.14, 1.00, 0.62, False),
    ],
    "vehicle": [
        ("front_fascia_grille", "Front Fascia, Grille & Headlights", 0.00, 0.35, 0.32, 0.92, False),
        ("hood_fenders", "Hood, A-Pillar & Front Fender", 0.14, 0.18, 0.50, 0.65, False),
        ("cabin_greenhouse", "Roofline, Glass & Mirrors", 0.28, 0.00, 0.76, 0.52, False),
        ("wheels_arches", "Wheels, Tires, Calipers & Arches", 0.08, 0.55, 0.92, 1.00, False),
        ("rear_deck_taillights", "Rear Deck, Taillights & Diffuser", 0.68, 0.25, 1.00, 0.95, False),
    ],
    "building": [
        ("roofline_parapet", "Roofline, Parapet Coping & HVAC", 0.00, 0.00, 1.00, 0.32, False),
        ("upper_facade_windows", "Upper Facade, Cornices & Windows", 0.05, 0.20, 0.95, 0.62, False),
        ("signage_canopy", "Signage, Awning & Canopy Fascia", 0.08, 0.34, 0.92, 0.68, False),
        ("entry_storefront_doors", "Storefront Mullions & Entry Doors", 0.10, 0.52, 0.90, 0.98, False),
        ("ground_plinth_base", "Base Plinth & Ground Datum Line", 0.00, 0.74, 1.00, 1.00, False),
    ],
    "ugc": [
        ("crown_top_silhouette", "Top Crown / Primary Shell", 0.08, 0.00, 0.92, 0.56, False),
        ("front_emblem_visor", "Front Emblem / Visor / Bill", 0.22, 0.28, 1.00, 0.95, False),
        ("strap_buckle_hardware", "Band, Chinstrap & Hardware Trim", 0.05, 0.48, 0.95, 0.92, False),
        ("lower_rim_cavity", "Lower Rim & Avatar Fit Edge", 0.05, 0.64, 0.95, 1.00, False),
    ],
    "organic": [
        ("head_eyes_mouth", "Head, Eye Socket & Jaw/Operculum", 0.00, 0.10, 0.36, 0.85, False),
        ("dorsal_ridge_fins", "Dorsal Profile & Upper Fins", 0.16, 0.00, 0.82, 0.48, False),
        ("midbody_lateral", "Midbody Contour & Lateral Anatomy", 0.24, 0.22, 0.76, 0.82, False),
        ("tail_caudal", "Peduncle & Caudal Tail", 0.68, 0.08, 1.00, 0.92, False),
    ],
    "cad": [
        ("upper_flange_boss", "Upper Feature / Cap / Boss", 0.10, 0.00, 0.90, 0.42, False),
        ("left_profile_chamfer", "Left Wall, Ribs & Chamfers", 0.00, 0.15, 0.46, 0.88, False),
        ("center_core_assembly", "Core Body, Fasteners & Ports", 0.22, 0.22, 0.78, 0.78, False),
        ("right_profile_chamfer", "Right Wall, Bosses & Coupling", 0.54, 0.15, 1.00, 0.88, False),
        ("base_mount_foot", "Base Mounting Flange / Foot", 0.08, 0.62, 0.92, 1.00, False),
    ],
}
CATEGORY_FEATURE_ZONES["prop"] = CATEGORY_FEATURE_ZONES["cad"]
CATEGORY_FEATURE_ZONES["retexture"] = CATEGORY_FEATURE_ZONES["cad"]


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


def _box_blur_f32(arr: np.ndarray, radius: int) -> np.ndarray:
    """Fast O(HW) separable integral-image box blur on a 2D float32 array."""
    r = max(1, int(radius))
    pad = np.pad(arr.astype(np.float64), ((r, r), (r, r)), mode="edge")
    cs = np.cumsum(np.cumsum(pad, axis=0), axis=1)
    cs = np.pad(cs, ((1, 0), (1, 0)), mode="constant")
    h, w = arr.shape
    win = float((2 * r + 1) * (2 * r + 1))
    out = (
        cs[2 * r + 1 : 2 * r + 1 + h, 2 * r + 1 : 2 * r + 1 + w]
        - cs[:h, 2 * r + 1 : 2 * r + 1 + w]
        - cs[2 * r + 1 : 2 * r + 1 + h, :w]
        + cs[:h, :w]
    ) / win
    return out.astype(np.float32)


def _distance_transform_fg(mask: np.ndarray) -> np.ndarray:
    """Euclidean (or fast 2-pass Chamfer fallback) distance transform inside foreground `mask`."""
    try:
        from scipy import ndimage as _ndi  # type: ignore

        return _ndi.distance_transform_edt(mask).astype(np.float32)
    except Exception:
        pass
    h, w = mask.shape
    inf = float(h + w)
    dist = np.where(mask, inf, 0.0).astype(np.float32)
    for y in range(h):
        row = dist[y]
        if y > 0:
            prev = dist[y - 1]
            row[:] = np.minimum(row, prev + 1.0)
            row[1:] = np.minimum(row[1:], prev[:-1] + 1.4142)
            row[:-1] = np.minimum(row[:-1], prev[1:] + 1.4142)
        for x in range(1, w):
            if row[x] > row[x - 1] + 1.0:
                row[x] = row[x - 1] + 1.0
    for y in range(h - 1, -1, -1):
        row = dist[y]
        if y + 1 < h:
            nxt = dist[y + 1]
            row[:] = np.minimum(row, nxt + 1.0)
            row[1:] = np.minimum(row[1:], nxt[:-1] + 1.4142)
            row[:-1] = np.minimum(row[:-1], nxt[1:] + 1.4142)
        for x in range(w - 2, -1, -1):
            if row[x] > row[x + 1] + 1.0:
                row[x] = row[x + 1] + 1.0
    return dist


def synthesize_depth_and_normal_maps(
    pil_img: Image.Image,
    mask: np.ndarray,
    out_depth_path: str | Path,
    out_normal_path: str | Path,
    *,
    out_relief_sheet_path: str | Path | None = None,
    bbox: tuple[int, int, int, int] | None = None,
    seg_mode: str = "",
) -> dict[str, Any]:
    """Synthesize multi-cue Depth (`*_depth.png`) & OpenGL Tangent-Space Normal (`*_normal.png`) maps.

    Fuses silhouette Euclidean volume thickness (`dist^0.55`) with multi-scale Shape-from-Shading
    luminance relief so 3D surface curvature, bevels, slots, rails, and recessed pockets are
    explicitly visible before modeling.
    """
    rgb_full = np.asarray(pil_img.convert("RGB"), dtype=np.float32)
    h, w = rgb_full.shape[:2]
    fg = mask.astype(bool)
    if fg.shape != (h, w):
        fg = np.asarray(
            Image.fromarray((fg.astype(np.uint8) * 255)).resize((w, h), Image.Resampling.NEAREST)
        ) > 127

    work_scale = min(1.0, 960.0 / float(max(h, w, 1)))
    if work_scale < 0.99:
        wh = max(16, int(round(h * work_scale)))
        ww = max(16, int(round(w * work_scale)))
        rgb_w = np.asarray(pil_img.convert("RGB").resize((ww, wh), Image.Resampling.BILINEAR), dtype=np.float32)
        fg_w = np.asarray(
            Image.fromarray((fg.astype(np.uint8) * 255)).resize((ww, wh), Image.Resampling.NEAREST)
        ) > 127
    else:
        ww, wh = w, h
        rgb_w = rgb_full
        fg_w = fg

    gray = (0.299 * rgb_w[..., 0] + 0.587 * rgb_w[..., 1] + 0.114 * rgb_w[..., 2]) / 255.0

    # 1. Silhouette distance-transform dome volume
    dt = _distance_transform_fg(fg_w)
    dt_max = float(np.percentile(dt[fg_w], 98)) if np.any(fg_w) else 1.0
    dt_norm = np.clip(dt / max(dt_max, 1.0), 0.0, 1.0)
    vol_dome = np.power(dt_norm, 0.55)
    vol_smooth = _box_blur_f32(vol_dome, radius=max(2, min(ww, wh) // 160))

    # 2. Multi-scale Shape-from-Shading local relief (bevels, rail lugs, receiver scallops, slots)
    fg_vals = gray[fg_w] if np.any(fg_w) else gray.ravel()
    lo_g = float(np.percentile(fg_vals, 5))
    hi_g = float(np.percentile(fg_vals, 95))
    gray_n = np.clip((gray - lo_g) / max(hi_g - lo_g, 0.08), 0.0, 1.0)
    fg_med = float(np.median(gray_n[fg_w])) if np.any(fg_w) else 0.5
    gray_filled = np.where(fg_w, gray_n, fg_med)
    med_blur = _box_blur_f32(gray_filled, radius=max(3, min(ww, wh) // 48))
    fine_blur = _box_blur_f32(gray_filled, radius=max(1, min(ww, wh) // 240))
    local_relief = np.clip(0.5 + 0.65 * (fine_blur - med_blur) + 0.35 * (med_blur - fg_med), 0.0, 1.0)

    # 3. Fused depth map `[0, 1]` inside mask, `0` outside
    depth_f = np.where(fg_w, 0.62 * vol_smooth + 0.38 * local_relief, 0.0).astype(np.float32)
    if np.any(fg_w):
        d_lo = float(np.percentile(depth_f[fg_w], 2))
        d_hi = float(np.percentile(depth_f[fg_w], 99))
        depth_f = np.where(fg_w, np.clip((depth_f - d_lo) / max(d_hi - d_lo, 1e-4), 0.05, 1.0), 0.0)
    depth_u8_w = np.clip(depth_f * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)

    # 4. Tangent-space OpenGL normal map via Scharr gradient on fused height + micro-relief
    height_n = np.where(fg_w, 0.72 * depth_f + 0.28 * fine_blur, 0.0).astype(np.float32)
    p = np.pad(height_n, ((1, 1), (1, 1)), mode="edge")
    gx = (3.0 * p[:-2, 2:] + 10.0 * p[1:-1, 2:] + 3.0 * p[2:, 2:] - (3.0 * p[:-2, :-2] + 10.0 * p[1:-1, :-2] + 3.0 * p[2:, :-2])) / 32.0
    gy = (3.0 * p[2:, :-2] + 10.0 * p[2:, 1:-1] + 3.0 * p[2:, 2:] - (3.0 * p[:-2, :-2] + 10.0 * p[:-2, 1:-1] + 3.0 * p[:-2, 2:])) / 32.0
    strength = 4.2
    nx = -gx * strength
    ny = gy * strength
    nz = np.ones_like(nx, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    nrm_rgb_w = np.empty((wh, ww, 3), dtype=np.uint8)
    nrm_rgb_w[..., 0] = np.where(fg_w, np.clip((nx * 0.5 + 0.5) * 255.0 + 0.5, 0, 255), 128).astype(np.uint8)
    nrm_rgb_w[..., 1] = np.where(fg_w, np.clip((ny * 0.5 + 0.5) * 255.0 + 0.5, 0, 255), 128).astype(np.uint8)
    nrm_rgb_w[..., 2] = np.where(fg_w, np.clip((nz * 0.5 + 0.5) * 255.0 + 0.5, 0, 255), 255).astype(np.uint8)

    relief_energy = float(np.mean(np.hypot(gx[fg_w], gy[fg_w]))) if np.any(fg_w) else 0.0

    if (ww, wh) != (w, h):
        depth_im = Image.fromarray(depth_u8_w, mode="L").resize((w, h), Image.Resampling.BILINEAR)
        normal_im = Image.fromarray(nrm_rgb_w, mode="RGB").resize((w, h), Image.Resampling.BILINEAR)
        depth_u8 = np.asarray(depth_im, dtype=np.uint8)
        normal_rgb = np.asarray(normal_im, dtype=np.uint8)
    else:
        depth_u8 = depth_u8_w
        normal_rgb = nrm_rgb_w
        depth_im = Image.fromarray(depth_u8, mode="L")
        normal_im = Image.fromarray(normal_rgb, mode="RGB")

    dp = Path(out_depth_path)
    np_p = Path(out_normal_path)
    dp.parent.mkdir(parents=True, exist_ok=True)
    np_p.parent.mkdir(parents=True, exist_ok=True)
    depth_im.save(dp, format="PNG")
    normal_im.save(np_p, format="PNG")

    sheet_str: str | None = None
    if out_relief_sheet_path is not None:
        sp = Path(out_relief_sheet_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        tw = 420
        th = max(180, min(460, int(round(tw * (h / max(w, 1))))))
        gap = 12
        hdr_h = 50
        lbl_h = 26
        pad = 14
        cw = pad * 2 + tw * 3 + gap * 2
        ch = hdr_h + pad * 2 + lbl_h + th
        canvas = Image.new("RGB", (cw, ch), (14, 19, 30))
        draw = ImageDraw.Draw(canvas)
        f_hdr = _load_font(15)
        f_lbl = _load_font(12)
        draw.rectangle([0, 0, cw, hdr_h], fill=(24, 33, 49))
        draw.text(
            (pad, 14),
            f"STAGE 0 RELIEF ANALYSIS | mode={seg_mode or 'auto'} | relief_grad={relief_energy:.4f} | OpenGL +Y Normal",
            fill=(241, 245, 249),
            font=f_hdr,
        )
        panels = [
            ("1. REFERENCE RGB", pil_img.convert("RGB")),
            ("2. SYNTHESIZED DEPTH MAP (VOLUME + SFS)", depth_im.convert("RGB")),
            ("3. TANGENT-SPACE NORMAL MAP (BEVELS & SLOTS)", normal_im),
        ]
        for idx, (lbl, im_p) in enumerate(panels):
            x0 = pad + idx * (tw + gap)
            y0 = hdr_h + pad
            draw.rectangle([x0 - 1, y0 - 1, x0 + tw + 1, y0 + lbl_h + th + 1], outline=(56, 70, 94), width=1)
            draw.rectangle([x0, y0, x0 + tw, y0 + lbl_h], fill=(30, 41, 59))
            draw.text((x0 + 8, y0 + 6), lbl, fill=(34, 211, 238), font=f_lbl)
            scale_p = min(tw / max(im_p.width, 1), th / max(im_p.height, 1))
            nw = max(1, int(round(im_p.width * scale_p)))
            nh = max(1, int(round(im_p.height * scale_p)))
            rs = im_p.resize((nw, nh), Image.Resampling.LANCZOS)
            tile_bg = Image.new("RGB", (tw, th), (10, 14, 22))
            tile_bg.paste(rs, ((tw - nw) // 2, (th - nh) // 2))
            canvas.paste(tile_bg, (x0, y0 + lbl_h))
        canvas.save(sp, format="PNG")
        sheet_str = str(sp.resolve())

    return {
        "depth_path": str(dp.resolve()),
        "normal_path": str(np_p.resolve()),
        "relief_sheet_path": sheet_str,
        "relief_gradient_mean": round(relief_energy, 5),
        "depth_array": depth_u8,
        "normal_array": normal_rgb,
    }


def _infer_horizontal_facing_right(mask: np.ndarray, bbox: tuple[int, int, int, int]) -> bool:
    """Heuristically determine whether a side-profile weapon/vehicle faces RIGHT (+X) or LEFT (-X)."""
    x0, y0, x1, y1 = bbox
    sub = mask[y0:y1, x0:x1]
    bh, bw = sub.shape
    if bw < 8 or bh < 8:
        return True
    s_w = max(2, int(round(bw * 0.22)))
    left_strip = sub[:, :s_w]
    right_strip = sub[:, -s_w:]
    ly = np.where(left_strip)[0]
    ry = np.where(right_strip)[0]
    l_span = int(ly.max() - ly.min() + 1) if ly.size else 0
    r_span = int(ry.max() - ry.min() + 1) if ry.size else 0
    l_mass = float(left_strip[bh // 2 :, :].mean())
    r_mass = float(right_strip[bh // 2 :, :].mean())
    if abs(l_span - r_span) >= max(4, int(bh * 0.08)):
        return l_span >= r_span
    return l_mass >= r_mass


def _extract_profile_signature(
    mask: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    kind: str,
    facing_right: bool,
) -> dict[str, Any]:
    """Extract normalized silhouette feature peaks (top optic position, rear stock, foregrip, front length)."""
    x0, y0, x1, y1 = bbox
    sub = mask[y0:y1, x0:x1]
    bh, bw = sub.shape
    if not facing_right:
        sub = sub[:, ::-1]
    aspect = round(float(bw) / float(max(bh, 1)), 4)

    top_row = np.full(bw, bh, dtype=np.int32)
    has_col = np.any(sub, axis=0)
    for col in range(bw):
        if has_col[col]:
            top_row[col] = int(np.argmax(sub[:, col]))

    mid_cols = top_row[int(bw * 0.25) : max(int(bw * 0.26), int(bw * 0.85))]
    valid_mid = mid_cols[mid_cols < bh]
    deck_y = float(np.percentile(valid_mid, 50)) if valid_mid.size else (0.25 * bh)

    rise_thresh = max(4.0, bh * 0.085)
    protruding = (top_row < (deck_y - rise_thresh)) & has_col
    top_peaks: list[dict[str, Any]] = []
    in_seg = False
    seg_start = 0
    for c in range(bw + 1):
        val = bool(protruding[c]) if c < bw else False
        if val and not in_seg:
            in_seg = True
            seg_start = c
        elif not val and in_seg:
            in_seg = False
            seg_w = c - seg_start
            if seg_w >= max(3, int(bw * 0.015)):
                peak_y = int(np.min(top_row[seg_start:c]))
                top_peaks.append({
                    "x_start_norm": round(seg_start / float(bw), 4),
                    "x_end_norm": round(c / float(bw), 4),
                    "x_center_norm": round(0.5 * (seg_start + c) / float(bw), 4),
                    "width_frac": round(seg_w / float(bw), 4),
                    "height_above_deck_frac": round((deck_y - peak_y) / float(max(bh, 1)), 4),
                })

    central_peaks = [p for p in top_peaks if 0.22 <= p["x_center_norm"] <= 0.78 and p["width_frac"] >= 0.045]
    primary_optic = max(central_peaks, key=lambda p: p["width_frac"] * p["height_above_deck_frac"]) if central_peaks else None

    rear_fill = float(sub[int(bh * 0.15) : max(1, int(bh * 0.75)), : max(1, int(bw * 0.22))].mean())
    foregrip_fill = float(
        sub[int(bh * 0.48) : max(1, int(bh * 0.85)), int(bw * 0.60) : max(int(bw * 0.61), int(bw * 0.85))].mean()
    )
    muzzle_fill = float(
        sub[int(bh * 0.15) : max(1, int(bh * 0.55)), int(bw * 0.86) : bw].mean()
    )

    return {
        "facing_right": bool(facing_right),
        "aspect_w_over_h": aspect,
        "deck_y_frac": round(deck_y / float(max(bh, 1)), 4),
        "top_peaks": top_peaks,
        "has_top_optic": primary_optic is not None,
        "optic_x_norm": primary_optic["x_center_norm"] if primary_optic else None,
        "optic_width_frac": primary_optic["width_frac"] if primary_optic else None,
        "rear_stock_fill": round(rear_fill, 4),
        "has_rear_stock": bool(aspect >= 2.15 and rear_fill >= 0.12),
        "foregrip_zone_fill": round(foregrip_fill, 4),
        "has_foregrip": bool(foregrip_fill >= 0.14),
        "muzzle_zone_fill": round(muzzle_fill, 4),
    }


def extract_per_part_feature_cards(
    pil_img: Image.Image,
    mask: np.ndarray,
    depth_u8: np.ndarray,
    normal_rgb: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    kind: str = "prop",
    parts_dir: str | Path,
    stem: str = "ref",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Crop individual per-part RGB + Depth + Normal inspection cards so every feature is analyzed individually."""
    c_kind = canonical_kind(kind)
    zones = CATEGORY_FEATURE_ZONES.get(c_kind, CATEGORY_FEATURE_ZONES["prop"])
    w, h = pil_img.size
    x0, y0, x1, y1 = bbox
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)

    facing_right = _infer_horizontal_facing_right(mask, bbox) if c_kind in ("weapon", "vehicle", "organic") else True
    sig = _extract_profile_signature(mask, bbox, kind=c_kind, facing_right=facing_right)

    pdir = Path(parts_dir) / stem
    pdir.mkdir(parents=True, exist_ok=True)
    rgb_im = pil_img.convert("RGB")
    depth_im = Image.fromarray(depth_u8, mode="L").convert("RGB")
    normal_im = Image.fromarray(normal_rgb, mode="RGB")
    rgb_arr = np.asarray(rgb_im, dtype=np.uint8)

    part_cards: list[dict[str, Any]] = []
    pad_x = max(6, int(round(bw * 0.03)))
    pad_y = max(6, int(round(bh * 0.03)))

    for part_id, label, fx0, fy0, fx1, fy1, check_presence in zones:
        if c_kind == "weapon" and not facing_right:
            ux0, ux1 = 1.0 - fx1, 1.0 - fx0
        else:
            ux0, ux1 = fx0, fx1
        cx0 = max(0, int(round(x0 + ux0 * bw)) - pad_x)
        cy0 = max(0, int(round(y0 + fy0 * bh)) - pad_y)
        cx1 = min(w, int(round(x0 + ux1 * bw)) + pad_x)
        cy1 = min(h, int(round(y0 + fy1 * bh)) + pad_y)
        if cx1 - cx0 < 8 or cy1 - cy0 < 8:
            continue

        sub_mask = mask[cy0:cy1, cx0:cx1]
        fg_frac = float(sub_mask.mean()) if sub_mask.size else 0.0
        present = (fg_frac >= 0.035) if check_presence else (fg_frac >= 0.01)

        if present and np.any(sub_mask):
            ys_p, xs_p = np.where(sub_mask)
            tx0 = max(cx0, cx0 + int(xs_p.min()) - 8)
            ty0 = max(cy0, cy0 + int(ys_p.min()) - 8)
            tx1 = min(cx1, cx0 + int(xs_p.max()) + 9)
            ty1 = min(cy1, cy0 + int(ys_p.max()) + 9)
            if (tx1 - tx0) >= 12 and (ty1 - ty0) >= 12:
                cx0, cy0, cx1, cy1 = tx0, ty0, tx1, ty1
                sub_mask = mask[cy0:cy1, cx0:cx1]
                fg_frac = float(sub_mask.mean())

        sub_rgb = rgb_arr[cy0:cy1, cx0:cx1]
        part_hex = _rgb_to_hex(np.mean(sub_rgb[sub_mask], axis=0)) if np.any(sub_mask) else "#808080"
        sub_depth = depth_u8[cy0:cy1, cx0:cx1]
        depth_std = float(np.std(sub_depth[sub_mask])) / 255.0 if np.any(sub_mask) else 0.0

        card_path_str: str | None = None
        if present:
            crop_box = (cx0, cy0, cx1, cy1)
            c_rgb = rgb_im.crop(crop_box)
            c_dep = depth_im.crop(crop_box)
            c_nrm = normal_im.crop(crop_box)
            tw = 300
            th = max(140, min(320, int(round(tw * (c_rgb.height / max(c_rgb.width, 1))))))
            gap = 8
            hdr_h = 44
            lbl_h = 22
            pad_c = 10
            cw = pad_c * 2 + tw * 3 + gap * 2
            ch = hdr_h + pad_c * 2 + lbl_h + th
            card = Image.new("RGB", (cw, ch), (15, 20, 30))
            dc = ImageDraw.Draw(card)
            f_h = _load_font(14)
            f_s = _load_font(11)
            dc.rectangle([0, 0, cw, hdr_h], fill=(24, 33, 49))
            dc.text((pad_c, 6), f"FEATURE: {label} ({part_id})", fill=(241, 245, 249), font=f_h)
            dc.text(
                (pad_c, 25),
                f"bbox=({cx0},{cy0},{cx1},{cy1}) [{cx1-cx0}x{cy1-cy0}px] | fg={fg_frac*100:.1f}% | depth_std={depth_std:.3f} | hex={part_hex}",
                fill=(148, 163, 184),
                font=f_s,
            )
            for idx, (plbl, pim) in enumerate((("RGB ZOOM", c_rgb), ("DEPTH ZOOM", c_dep), ("NORMAL ZOOM", c_nrm))):
                px0 = pad_c + idx * (tw + gap)
                py0 = hdr_h + pad_c
                dc.rectangle([px0, py0, px0 + tw, py0 + lbl_h], fill=(30, 41, 59))
                dc.text((px0 + 6, py0 + 4), plbl, fill=(34, 211, 238), font=f_s)
                sc_p = min(tw / max(pim.width, 1), th / max(pim.height, 1))
                nw = max(1, int(round(pim.width * sc_p)))
                nh = max(1, int(round(pim.height * sc_p)))
                rs = pim.resize((nw, nh), Image.Resampling.LANCZOS)
                bg_tile = Image.new("RGB", (tw, th), (10, 14, 22))
                bg_tile.paste(rs, ((tw - nw) // 2, (th - nh) // 2))
                card.paste(bg_tile, (px0, py0 + lbl_h))
            c_path = pdir / f"{part_id}_card.png"
            card.save(c_path, format="PNG")
            card_path_str = str(c_path.resolve())

        part_cards.append({
            "part_id": part_id,
            "label": label,
            "present": bool(present),
            "bbox": [int(cx0), int(cy0), int(cx1), int(cy1)],
            "bbox_norm": [
                round((cx0 - x0) / float(bw), 4),
                round((cy0 - y0) / float(bh), 4),
                round((cx1 - x0) / float(bw), 4),
                round((cy1 - y0) / float(bh), 4),
            ],
            "fg_fill_frac": round(fg_frac, 4),
            "depth_contrast": round(depth_std, 4),
            "mean_hex": part_hex,
            "card_path": card_path_str,
        })

    return part_cards, sig


def reconcile_cross_reference_variants(
    ref_results: list[dict[str, Any]],
    *,
    kind: str = "prop",
) -> dict[str, Any]:
    """Compare staged references to detect attachment/loadout variants, optic rail offsets, and reference roles."""
    c_kind = canonical_kind(kind)
    if not ref_results:
        return {
            "count": 0,
            "canonical_refs": [],
            "variant_refs": [],
            "detected_differences": [],
            "per_ref_roles": {},
        }

    studio_aspects = [
        float(r["subject_aspect_w_over_h"])
        for r in ref_results
        if r.get("subject_aspect_w_over_h") is not None
        and str(r.get("segmentation_mode") or "") in ("alpha", "studio_backdrop")
    ]
    med_aspect = float(np.median(studio_aspects)) if studio_aspects else None

    canonical_refs: list[str] = []
    variant_refs: list[str] = []
    detected_diffs: list[str] = []
    per_ref_roles: dict[str, dict[str, Any]] = {}

    optic_refs: list[tuple[str, float, float]] = []
    stock_yes: list[str] = []
    stock_no: list[str] = []
    foregrip_yes: list[str] = []
    foregrip_no: list[str] = []

    for item in ref_results:
        src_name = Path(str(item.get("source") or "ref")).name
        seg_mode = str(item.get("segmentation_mode") or "")
        sig = item.get("profile_signature") or {}
        aspect = item.get("subject_aspect_w_over_h")

        if sig.get("has_top_optic") and sig.get("optic_x_norm") is not None:
            optic_refs.append((src_name, float(sig["optic_x_norm"]), float(sig.get("optic_width_frac") or 0.0)))
        if c_kind == "weapon":
            if sig.get("has_rear_stock"):
                stock_yes.append(src_name)
            else:
                stock_no.append(src_name)
            if sig.get("has_foregrip"):
                foregrip_yes.append(src_name)
            else:
                foregrip_no.append(src_name)

        if seg_mode == "outdoor_perspective":
            role = "hero_perspective"
        elif seg_mode in ("alpha", "studio_backdrop"):
            if med_aspect is not None and aspect is not None and abs(float(aspect) - med_aspect) / max(med_aspect, 0.1) > 0.22:
                role = "alternate_variant"
            else:
                role = "canonical_studio"
        else:
            role = "hero_perspective"

        if role == "canonical_studio":
            canonical_refs.append(src_name)
        else:
            variant_refs.append(src_name)

        item["suggested_role"] = role
        per_ref_roles[src_name] = {
            "role": role,
            "segmentation_mode": seg_mode,
            "aspect_w_over_h": aspect,
            "has_top_optic": bool(sig.get("has_top_optic", False)),
            "optic_x_norm": sig.get("optic_x_norm"),
            "has_rear_stock": bool(sig.get("has_rear_stock", False)),
            "has_foregrip": bool(sig.get("has_foregrip", False)),
            "facing_right": sig.get("facing_right"),
        }

    if c_kind == "weapon" and stock_yes and stock_no:
        detected_diffs.append(
            f"Stock variant mismatch: rear stock detected in {stock_yes} vs compact/stockless rear in {stock_no} — "
            "assign per-reference `loadout_parts` in `asset_spec.json`!"
        )
    if c_kind == "weapon" and foregrip_yes and foregrip_no:
        detected_diffs.append(
            f"Underbarrel foregrip present in {foregrip_yes} vs bare handguard in {foregrip_no} — "
            "toggle foregrip via per-reference `loadout_parts`!"
        )
    if len(optic_refs) >= 2:
        optic_refs_sorted = sorted(optic_refs, key=lambda t: t[1])
        first_n, first_x, _ = optic_refs_sorted[0]
        last_n, last_x, _ = optic_refs_sorted[-1]
        shift_pct = (last_x - first_x) * 100.0
        if shift_pct >= 3.5:
            detected_diffs.append(
                f"Top-rail optic position offset detected: `{last_n}` optic sits {shift_pct:.1f}% further forward "
                f"along the rail than `{first_n}` (x_norm {last_x:.3f} vs {first_x:.3f}) — "
                "configure `part_offsets` on the reference entry in `asset_spec.json`!"
            )
    elif len(optic_refs) == 1 and len(ref_results) >= 2:
        detected_diffs.append(
            f"Top-rail optic present ONLY in `{optic_refs[0][0]}` (iron sights / bare rail in other refs) — "
            "configure per-reference `loadout_parts`!"
        )

    if len(studio_aspects) >= 2:
        a_min, a_max = min(studio_aspects), max(studio_aspects)
        if (a_max - a_min) / max(a_min, 0.1) > 0.20:
            detected_diffs.append(
                f"Overall silhouette aspect varies significantly across studio refs ({a_min:.2f} to {a_max:.2f}) — "
                "indicates different stock/muzzle/suppressor attachments or oblique camera foreshortening."
            )

    return {
        "count": len(ref_results),
        "canonical_refs": canonical_refs,
        "variant_refs": variant_refs,
        "detected_differences": detected_diffs,
        "per_ref_roles": per_ref_roles,
    }


def enrich_references_with_nanobanana(
    asset_dir: str | Path,
    ref_results: list[dict[str, Any]],
    *,
    kind: str = "prop",
    prompt: str = "",
    vision_model: str = "gemini-2.5-flash",
    image_model: str = "gemini-3-pro-image-preview",
    generate_turnaround: bool = False,
) -> dict[str, Any]:
    """Optional Gemini / Nano Banana 3 reference enrichment (structured per-part breakdown + optional turnaround)."""
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if not api_key:
        return {
            "enabled": True,
            "available": False,
            "reason": "GEMINI_API_KEY / GOOGLE_API_KEY not set — skipped remote Nano Banana 3 / Gemini enrichment (local depth/normal/feature-card analysis completed offline).",
        }
    if not ref_results:
        return {"enabled": True, "available": False, "reason": "No reference images staged."}

    ad = Path(asset_dir).resolve()
    out_dir = ad / "references" / "nanobanana"
    out_dir.mkdir(parents=True, exist_ok=True)

    parts_payload: list[dict[str, Any]] = [
        {
            "text": (
                f"You are a senior 3D CAD & hard-surface reference forensics engineer analyzing `{kind}` references "
                f"for: {prompt or ad.name}.\n"
                "Analyze EVERY reference photo individually and return strict JSON with keys:\n"
                '  "invariant_core": description of shared core geometry & proportions across all photos,\n'
                '  "parts": list of {"name", "shape_profile", "bevels_chamfers", "surface_material", "present_in_refs", "notes"},\n'
                '  "cross_ref_differences": list of attachment/stock/optic/position offset differences between photos.\n'
                "Be concrete on cross-sections (octagonal, superellipse, fluted cylinder, 45-deg cutback), "
                "fastener/slot counts, and relative rail offsets."
            )
        }
    ]
    for item in ref_results[:4]:
        src_p = Path(str(item.get("source") or ""))
        if not src_p.is_file():
            continue
        mime = "image/png" if src_p.suffix.lower() == ".png" else "image/jpeg"
        b64 = base64.b64encode(src_p.read_bytes()).decode("ascii")
        parts_payload.append({"text": f"Reference file: {src_p.name}"})
        parts_payload.append({"inline_data": {"mime_type": mime, "data": b64}})

    result: dict[str, Any] = {
        "enabled": True,
        "available": True,
        "vision_model": vision_model,
        "image_model": image_model,
        "analysis": None,
        "synthesized_turnaround_path": None,
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{vision_model}:generateContent?key={api_key}"
    body = json.dumps({
        "contents": [{"parts": parts_payload}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        txt = raw["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(txt)
        result["analysis"] = parsed
        (out_dir / "nanobanana_part_analysis.json").write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    except Exception as exc:
        result["vision_error"] = str(exc)

    if generate_turnaround and ref_results:
        img_url = f"https://generativelanguage.googleapis.com/v1beta/models/{image_model}:generateContent?key={api_key}"
        hero_src = Path(str(ref_results[0].get("source") or ""))
        if hero_src.is_file():
            mime = "image/png" if hero_src.suffix.lower() == ".png" else "image/jpeg"
            b64 = base64.b64encode(hero_src.read_bytes()).decode("ascii")
            img_body = json.dumps({
                "contents": [
                    {
                        "parts": [
                            {
                                "text": (
                                    f"Generate a clean neutral-gray studio technical orthographic turnaround sheet "
                                    f"(left side, right side, top, front) of this exact {kind} ({prompt or ad.name}) "
                                    "on a solid flat white background with crisp silhouette and accurate mechanical details."
                                )
                            },
                            {"inline_data": {"mime_type": mime, "data": b64}},
                        ]
                    }
                ],
                "generationConfig": {"responseModalities": ["IMAGE"]},
            }).encode("utf-8")
            ireq = urllib.request.Request(img_url, data=img_body, headers={"Content-Type": "application/json"}, method="POST")
            try:
                with urllib.request.urlopen(ireq, timeout=60) as iresp:
                    iraw = json.loads(iresp.read().decode("utf-8"))
                for part in iraw.get("candidates", [{}])[0].get("content", {}).get("parts", []):
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        out_img = out_dir / "nanobanana_turnaround.png"
                        out_img.write_bytes(base64.b64decode(inline["data"]))
                        result["synthesized_turnaround_path"] = str(out_img.resolve())
                        break
            except Exception as exc:
                result["image_error"] = str(exc)

    return result


def generate_ref_measurement_sheet(
    img_path: str | Path,
    out_grid_path: str | Path,
    crops_dir: str | Path | None = None,
    *,
    relief_dir: str | Path | None = None,
    parts_dir: str | Path | None = None,
    kind: str = "prop",
) -> dict[str, Any]:
    """Generate 2x upscaled annotated measurement sheet (`20 px` + `10%` rulers), depth/normal maps, `3x` crops & per-part feature cards."""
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

        relief_info: dict[str, Any] = {}
        part_cards: list[dict[str, Any]] = []
        profile_sig: dict[str, Any] = {}
        if relief_dir is not None or parts_dir is not None:
            rdir = Path(relief_dir) if relief_dir is not None else (out_grid.parent / "depth_normal")
            relief_info = synthesize_depth_and_normal_maps(
                im_rgba,
                seg["mask"],
                rdir / f"{src.stem}_depth.png",
                rdir / f"{src.stem}_normal.png",
                out_relief_sheet_path=rdir / f"{src.stem}_relief_sheet.png",
                bbox=seg["bbox"],
                seg_mode=seg["segmentation_mode"],
            )
            if parts_dir is not None:
                part_cards, profile_sig = extract_per_part_feature_cards(
                    im_rgba,
                    seg["mask"],
                    relief_info["depth_array"],
                    relief_info["normal_array"],
                    seg["bbox"],
                    kind=kind,
                    parts_dir=parts_dir,
                    stem=src.stem,
                )

    return {
        "source": str(src.resolve()),
        "grid_path": str(out_grid.resolve()),
        "depth_path": relief_info.get("depth_path"),
        "normal_path": relief_info.get("normal_path"),
        "relief_sheet_path": relief_info.get("relief_sheet_path"),
        "relief_gradient_mean": relief_info.get("relief_gradient_mean"),
        "crops": crop_paths,
        "part_breakdown": part_cards,
        "profile_signature": profile_sig,
        "bbox": list(seg["bbox"]),
        "bbox_width_px": seg["bbox_width_px"],
        "bbox_height_px": seg["bbox_height_px"],
        "subject_aspect_w_over_h": seg["subject_aspect_w_over_h"],
        "raw_bbox_aspect_w_over_h": seg["raw_bbox_aspect_w_over_h"],
        "segmentation_mode": seg["segmentation_mode"],
        "palette_hex": seg["palette_hex"],
        "dominant_palette": seg["dominant_palette"],
    }


def analyze_references_dir(
    asset_dir: str | Path,
    *,
    kind: str | None = None,
    use_nanobanana: bool = False,
    generate_turnaround: bool = False,
    prompt: str = "",
) -> dict[str, Any]:
    """Run Stage 0 foreground segmentation, 20px grids, depth/normal maps, per-part feature cards & cross-ref reconciliation."""
    ad = Path(asset_dir).resolve()
    ref_dir = ad / "references"
    crops_dir = ref_dir / "crops"
    relief_dir = ref_dir / "depth_normal"
    parts_dir = ref_dir / "parts"

    spec: dict[str, Any] = {}
    spec_path = ad / "asset_spec.json"
    if spec_path.is_file():
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        except Exception:
            spec = {}
    resolved_kind = str(kind or spec.get("kind") or "prop").strip().lower()
    resolved_prompt = str(prompt or spec.get("prompt") or ad.name.replace("_", " ").title()).strip()

    results: list[dict[str, Any]] = []
    if ref_dir.is_dir():
        for rf in sorted(ref_dir.iterdir()):
            if not rf.is_file() or rf.suffix.lower() not in IMAGE_EXTS:
                continue
            if rf.stem.startswith(_GENERATED_REF_PREFIXES) or rf.stem.endswith("_mask"):
                continue
            grid_out = ref_dir / f"grid_{rf.stem}.png"
            results.append(
                generate_ref_measurement_sheet(
                    rf,
                    grid_out,
                    crops_dir=crops_dir,
                    relief_dir=relief_dir,
                    parts_dir=parts_dir,
                    kind=resolved_kind,
                )
            )

    reconciliation = reconcile_cross_reference_variants(results, kind=resolved_kind)

    nanobanana_info: dict[str, Any] | None = None
    if use_nanobanana:
        nanobanana_info = enrich_references_with_nanobanana(
            ad,
            results,
            kind=resolved_kind,
            prompt=resolved_prompt,
            generate_turnaround=generate_turnaround,
        )

    merged_palette: list[str] = []
    for item in results:
        for hx in item.get("dominant_palette", []):
            if hx not in merged_palette:
                merged_palette.append(hx)

    summary = {
        "asset_dir": str(ad),
        "kind": canonical_kind(resolved_kind),
        "references_dir": str(ref_dir),
        "crops_dir": str(crops_dir) if results else None,
        "depth_normal_dir": str(relief_dir) if results else None,
        "parts_dir": str(parts_dir) if results else None,
        "count": len(results),
        "extracted_palette": merged_palette[:6],
        "cross_ref_reconciliation": reconciliation,
        "nanobanana": nanobanana_info,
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
    lines.extend(["", "## 3. Reference Measurement Grids, Depth/Normal Maps & Per-Part Feature Cards"])
    if refs:
        for r in refs:
            role_tag = f", role=`{r.get('suggested_role')}`" if r.get("suggested_role") else ""
            relief_tag = f" | Relief: `{r['relief_sheet_path']}`" if r.get("relief_sheet_path") else ""
            lines.append(
                f"- `{Path(r['source']).name}` (`mode={r['segmentation_mode']}`{role_tag}, `bbox={r['bbox']}`, "
                f"`aspect={r['subject_aspect_w_over_h']}`, `palette={r['palette_hex']}`) -> Grid: `{r['grid_path']}`{relief_tag}"
            )
            present_parts = [p for p in (r.get("part_breakdown") or []) if p.get("present") and p.get("card_path")]
            if present_parts:
                part_str = ", ".join(f"`{p['part_id']}`" for p in present_parts)
                lines.append(f"  - **Individual Feature Cards ({len(present_parts)}):** {part_str}")
        recon = ref_an.get("cross_ref_reconciliation") or {}
        diffs = recon.get("detected_differences") or []
        if diffs:
            lines.extend(["", "### Cross-Reference Variant & Offset Reconciliation"])
            for d_txt in diffs:
                lines.append(f"- {d_txt}")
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

    ref_analysis = (
        analyze_references_dir(ad, kind=methodology.kind, prompt=resolved_prompt)
        if run_ref_analysis
        else {"count": 0, "references": [], "extracted_palette": []}
    )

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
