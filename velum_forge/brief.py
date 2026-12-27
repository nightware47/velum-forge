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
import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .genres.registry import canonical_kind, resolve_methodology
from .genres.weapon_part_presets import (
    build_weapon_brief_presets_payload,
    render_weapon_part_guides_markdown,
)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_GENERATED_REF_PREFIXES = ("grid_", "annotated_", "crop_", "depth_", "normal_", "relief_")
DEFAULT_NANOBANANA_IMAGE_MODEL = "gemini-3-pro-image"
DEFAULT_GEMINI_VISION_MODEL = "gemini-4-hydrogen"
GEMINI_INTERACTIONS_ENDPOINT = "https://generativelanguage.googleapis.com/v1/interactions"
GEMINI_API_REVISION = "2026-05-20"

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
        ("handguard_forend", "Handguard, Rail/Slots & Front Bevel", 0.58, 0.16, 0.90, 0.58, False),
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


def build_nanobanana_depth_prompt(
    ref_path: str | Path,
    *,
    kind: str = "prop",
    subject_title: str = "",
) -> str:
    """Build the standardized Nano Banana 3 (Gemini 3 Pro Image / 2.1) 1:1 grayscale 3D Depth Map prompt."""
    subj = subject_title.strip() or Path(ref_path).stem.replace("_", " ")
    c_kind = canonical_kind(kind)
    detail_hint = (
        "sharp machined flat receiver & handguard planes, 45-degree bevel transitions, recessed M-LOK keyhole slots with inner barrel behind them, proud side controls, Picatinny rail lugs/valleys, cylindrical optic tube/muzzle shading, curved magazine rib, and recessed stock lightening pockets"
        if c_kind == "weapon"
        else "sharp flat structural planes, crisp chamfered bevel transitions, recessed cavities/openings, cylindrical/curved sub-part volume, and fine surface relief"
    )
    return (
        f"Edit this reference photograph of the {subj} ({c_kind}) to produce a photorealistic, razor-sharp, "
        "1:1 pixel-aligned 3D grayscale DEPTH MAP for 3D CAD modeling reference.\n"
        "STRICT REQUIREMENTS:\n"
        "1. Keep the EXACT same silhouette, camera angle, framing, and alignment as the source photo — "
        "do NOT rotate, crop, move, add, or remove any part.\n"
        "2. Solid pure black (#000000) background everywhere outside the subject silhouette (including inside holes, cutouts, and loops).\n"
        "3. Grayscale depth encoding where closer surfaces nearest the camera are brighter white/light-gray, and farther/recessed surfaces are darker mid-gray to dark-gray.\n"
        f"4. Preserve {detail_hint} — NO blurry/puffy airbrushed radial glow.\n"
        "5. Output ONLY the clean grayscale depth map with zero text labels, borders, or watermarks."
    )


def build_nanobanana_normal_prompt(
    ref_path: str | Path,
    *,
    kind: str = "prop",
    subject_title: str = "",
) -> str:
    """Build the standardized Nano Banana 3 OpenGL Tangent-Space Normal Map prompt."""
    subj = subject_title.strip() or Path(ref_path).stem.replace("_", " ")
    c_kind = canonical_kind(kind)
    return (
        f"Edit this reference photograph of the {subj} ({c_kind}) to produce a razor-sharp, "
        "1:1 pixel-aligned 3D TANGENT-SPACE NORMAL MAP (OpenGL RGB encoding) for 3D CAD modeling reference.\n"
        "STRICT REQUIREMENTS:\n"
        "1. Keep the EXACT same silhouette, camera angle, framing, and alignment as the source photo — "
        "do NOT rotate, move, add, or remove any part.\n"
        "2. Solid neutral flat normal violet-blue (#8080FF, RGB 128, 128, 255) everywhere outside the silhouette (including inside holes and cutouts).\n"
        "3. Standard OpenGL tangent-space normal encoding: flat camera-facing planes = #8080FF; "
        "upward bevels/top curves = green-cyan (+Y); downward bevels/undersides = magenta-purple (-Y); "
        "right-facing edges = pink-red (+X); left-facing edges = cyan-blue (-X).\n"
        "4. Output ONLY the clean RGB normal map with zero text labels, borders, or watermarks."
    )


def _dilate_mask_1px(mask: np.ndarray) -> np.ndarray:
    p = np.pad(mask, ((1, 1), (1, 1)), mode="constant", constant_values=False)
    return (
        p[:-2, :-2] | p[:-2, 1:-1] | p[:-2, 2:]
        | p[1:-1, :-2] | p[1:-1, 1:-1] | p[1:-1, 2:]
        | p[2:, :-2] | p[2:, 1:-1] | p[2:, 2:]
    )


def _derive_opengl_normal_from_depth(
    depth_u8: np.ndarray,
    fg_mask: np.ndarray,
    *,
    strength: float = 4.2,
) -> tuple[np.ndarray, float]:
    """Derive a clean OpenGL (+Y up) tangent-space RGB normal map from a uint8 depth map."""
    depth_f = depth_u8.astype(np.float32) / 255.0
    p = np.pad(depth_f, ((1, 1), (1, 1)), mode="edge")
    gx = (3.0 * p[:-2, 2:] + 10.0 * p[1:-1, 2:] + 3.0 * p[2:, 2:] - (3.0 * p[:-2, :-2] + 10.0 * p[1:-1, :-2] + 3.0 * p[2:, :-2])) / 32.0
    gy = (3.0 * p[2:, :-2] + 10.0 * p[2:, 1:-1] + 3.0 * p[2:, 2:] - (3.0 * p[:-2, :-2] + 10.0 * p[:-2, 1:-1] + 3.0 * p[:-2, 2:])) / 32.0
    nx = -gx * float(strength)
    ny = gy * float(strength)
    nz = np.ones_like(nx, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len
    h, w = depth_u8.shape
    nrm_rgb = np.empty((h, w, 3), dtype=np.uint8)
    nrm_rgb[..., 0] = np.where(fg_mask, np.clip((nx * 0.5 + 0.5) * 255.0 + 0.5, 0, 255), 128).astype(np.uint8)
    nrm_rgb[..., 1] = np.where(fg_mask, np.clip((ny * 0.5 + 0.5) * 255.0 + 0.5, 0, 255), 128).astype(np.uint8)
    nrm_rgb[..., 2] = np.where(fg_mask, np.clip((nz * 0.5 + 0.5) * 255.0 + 0.5, 0, 255), 255).astype(np.uint8)
    energy = float(np.mean(np.hypot(gx[fg_mask], gy[fg_mask]))) if np.any(fg_mask) else 0.0
    return nrm_rgb, energy


def _gaussian_blur_2d_np(arr: np.ndarray, sigma: float) -> np.ndarray:
    """Pure-NumPy separable 2D Gaussian blur (zero scipy dependency, identical to Gaussian filter)."""
    s = float(sigma)
    if s <= 0.15:
        return arr.astype(np.float32, copy=True)
    r = max(1, int(math.ceil(3.0 * s)))
    k_x = np.arange(-r, r + 1, dtype=np.float32)
    kern = np.exp(-0.5 * (k_x / s) ** 2)
    kern /= float(np.sum(kern))
    h, w = arr.shape
    a = arr.astype(np.float32)
    # Separable X pass
    px = np.pad(a, ((0, 0), (r, r)), mode="edge")
    tmp = np.zeros_like(a, dtype=np.float32)
    for i, kv in enumerate(kern):
        tmp += float(kv) * px[:, i : i + w]
    # Separable Y pass
    py = np.pad(tmp, ((r, r), (0, 0)), mode="edge")
    out = np.zeros_like(a, dtype=np.float32)
    for i, kv in enumerate(kern):
        out += float(kv) * py[i : i + h, :]
    return out


def _erode_mask_np(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    """Pure-NumPy 4-connected morphological erosion."""
    m = mask.astype(bool, copy=True)
    for _ in range(max(0, int(iterations))):
        p = np.pad(m, ((1, 1), (1, 1)), mode="constant", constant_values=False)
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
        if not np.any(m):
            break
    return m


def _connected_components_np(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """4-connected component labeling (scipy fast path + pure-NumPy BFS fallback)."""
    m = mask.astype(bool)
    if not np.any(m):
        return np.zeros(m.shape, dtype=np.int32), 0
    try:
        from scipy import ndimage as _ndi  # type: ignore

        labeled, n_comp = _ndi.label(m)
        return labeled.astype(np.int32), int(n_comp)
    except Exception:
        pass
    h, w = m.shape
    labeled = np.zeros((h, w), dtype=np.int32)
    visited = np.zeros((h, w), dtype=bool)
    n_comp = 0
    ys, xs = np.where(m)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if visited[sy, sx]:
            continue
        n_comp += 1
        stack = [(sy, sx)]
        visited[sy, sx] = True
        while stack:
            cy, cx = stack.pop()
            labeled[cy, cx] = n_comp
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not visited[ny, nx]:
                    visited[ny, nx] = True
                    stack.append((ny, nx))
    return labeled, n_comp


def _decode_opengl_normal_unit(normal_rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decode uint8 OpenGL (+X right, +Y up, +Z out) normal RGB into unit `(nx, ny, nz)` float32 arrays."""
    f = normal_rgb[..., :3].astype(np.float32) / 127.5 - 1.0
    nx, ny, nz = f[..., 0], f[..., 1], f[..., 2]
    n_len = np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    return nx / n_len, ny / n_len, nz / n_len


def integrate_opengl_normal_to_height(
    normal_rgb: np.ndarray,
    fg_mask: np.ndarray,
    *,
    px_per_mm: float | None = None,
    nz_min: float = 0.30,
) -> dict[str, Any]:
    """Integrate an OpenGL camera/tangent-space normal map into a glare-free 3D height field via Mirror-DCT Poisson.

    Uses Neumann zero-slope mirror padding + 2D FFT Frankot-Chellappa integration (pure NumPy, zero scipy,
    zero wrap-around boundary artifacts). Because `(p, q) = (-nx/nz, +ny/nz)` are dimensionless slopes `dZ/dX`,
    dividing `height_px` by `px_per_mm` directly yields physical millimeter relative surface relief `height_mm`.
    """
    m = fg_mask.astype(bool)
    h, w = m.shape[:2]
    if h < 4 or w < 4 or not np.any(m):
        zeros_u8 = np.zeros((h, w), dtype=np.uint8)
        zeros_f = np.zeros((h, w), dtype=np.float32)
        return {
            "depth_u8": zeros_u8,
            "height_px": zeros_f,
            "height_mm": zeros_f if (px_per_mm and px_per_mm > 1e-6) else None,
            "height_span_px": 0.0,
            "height_span_mm": 0.0 if (px_per_mm and px_per_mm > 1e-6) else None,
        }

    nx, ny, nz = _decode_opengl_normal_unit(normal_rgb)
    nz_safe = np.maximum(nz, float(nz_min))
    # OpenGL +Y is UP (opposite image-down row index y_img), so dz/dy_img = -(-ny/nz) = +ny/nz
    p = np.where(m, -nx / nz_safe, 0.0).astype(np.float64)
    q = np.where(m, ny / nz_safe, 0.0).astype(np.float64)

    # Mirror-pad to (2H, 2W) for exact Neumann boundary conditions (no periodic wrap-around ramp!)
    p_pad = np.block([[p, -p[:, ::-1]], [p[::-1, :], -p[::-1, ::-1]]])
    q_pad = np.block([[q, q[:, ::-1]], [-q[::-1, :], -q[::-1, ::-1]]])
    fy = np.fft.fftfreq(2 * h)[:, None] * (2.0 * math.pi)
    fx = np.fft.fftfreq(2 * w)[None, :] * (2.0 * math.pi)
    P_hat = np.fft.fft2(p_pad)
    Q_hat = np.fft.fft2(q_pad)
    denom = fx * fx + fy * fy
    denom[0, 0] = 1.0
    Z_hat = (-1j * fx * P_hat - 1j * fy * Q_hat) / denom
    Z_hat[0, 0] = 0.0
    z_px = np.real(np.fft.ifft2(Z_hat))[:h, :w].astype(np.float32)

    fg_vals = z_px[m]
    fg_med = float(np.median(fg_vals))
    z_px = np.where(m, z_px - fg_med, 0.0).astype(np.float32)

    z_lo = float(np.percentile(z_px[m], 2))
    z_hi = float(np.percentile(z_px[m], 98))
    z_p05 = float(np.percentile(z_px[m], 5))
    z_p95 = float(np.percentile(z_px[m], 95))
    span_px = max(0.0, z_p95 - z_p05)

    z_norm = np.clip((z_px - z_lo) / max(z_hi - z_lo, 1e-4), 0.0, 1.0)
    depth_u8 = np.where(m, np.clip(16.0 + z_norm * 234.0 + 0.5, 16.0, 250.0), 0.0).astype(np.uint8)

    ppm = float(px_per_mm) if (px_per_mm is not None and float(px_per_mm) > 1e-6) else None
    z_mm = (z_px / ppm).astype(np.float32) if ppm is not None else None
    span_mm = round(span_px / ppm, 2) if ppm is not None else None

    return {
        "depth_u8": depth_u8,
        "height_px": z_px,
        "height_mm": z_mm,
        "height_span_px": round(span_px, 3),
        "height_span_mm": span_mm,
    }


def fuse_depth_and_normal_screened_poisson(
    depth_u8: np.ndarray,
    normal_rgb: np.ndarray,
    fg_mask: np.ndarray,
    *,
    lam: float = 0.04,
    px_per_mm: float | None = None,
    nz_min: float = 0.30,
) -> dict[str, Any]:
    """Fuse an external NB3 Depth Map with a verified NB3 Normal Map via detrended Screened Poisson.

    1. Integrates the NB3 Normal Map into a pure normal-consistent baseline height `z_nrm`.
    2. Scales `depth_u8` to match `z_nrm`'s foreground IQR, fits the spurious global planar ramp
       `diff = z_dep - z_nrm ~= gx*x + gy*y + c`, and subtracts ONLY that global ramp (eliminating
       NB3's false 62-level L->R perspective tilt while keeping true occlusion depth steps!).
    3. Solves Screened Poisson `(omega_x^2 + omega_y^2 + lam) Z_hat = -i*wx*P_hat - i*wy*Q_hat + lam*Z_dep_hat`
       with Neumann mirror padding in pure NumPy.
    """
    m = fg_mask.astype(bool)
    h, w = m.shape[:2]
    integ = integrate_opengl_normal_to_height(normal_rgb, m, px_per_mm=px_per_mm, nz_min=nz_min)
    if h < 4 or w < 4 or int(m.sum()) < 24:
        integ["detrend_plane"] = [0.0, 0.0, 0.0]
        return integ

    z_nrm = integ["height_px"].astype(np.float64)
    d_f = depth_u8.astype(np.float64)
    d_fg = d_f[m]
    n_fg = z_nrm[m]
    d_iqr = max(float(np.percentile(d_fg, 90) - np.percentile(d_fg, 10)), 1e-4)
    n_iqr = max(float(np.percentile(n_fg, 90) - np.percentile(n_fg, 10)), 1e-4)
    d_scaled = (d_f - float(np.median(d_fg))) * (n_iqr / d_iqr)

    # Fit and subtract ONLY the spurious global planar tilt difference vs normal-integrated height
    ys, xs = np.where(m)
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    bw = max(1.0, float(x1 - x0))
    bh = max(1.0, float(y1 - y0))
    cx = 0.5 * (x0 + x1)
    cy = 0.5 * (y0 + y1)
    xn = (xs.astype(np.float64) - cx) / bw
    yn = (ys.astype(np.float64) - cy) / bh
    diff_fg = d_scaled[m] - n_fg
    A = np.column_stack([xn, yn, np.ones_like(xn)])
    try:
        coef, _, _, _ = np.linalg.lstsq(A, diff_fg, rcond=None)
        gx_c, gy_c, gc_c = float(coef[0]), float(coef[1]), float(coef[2])
    except Exception:
        gx_c, gy_c, gc_c = 0.0, 0.0, 0.0

    yy_grid, xx_grid = np.mgrid[0:h, 0:w].astype(np.float64)
    plane = gx_c * ((xx_grid - cx) / bw) + gy_c * ((yy_grid - cy) / bh) + gc_c
    z_dep_det = np.where(m, d_scaled - plane, 0.0)

    nx, ny, nz = _decode_opengl_normal_unit(normal_rgb)
    nz_safe = np.maximum(nz, float(nz_min))
    p = np.where(m, -nx / nz_safe, 0.0).astype(np.float64)
    q = np.where(m, ny / nz_safe, 0.0).astype(np.float64)

    # Mirror-pad (p, q) odd/even and z_dep even/even for exact Neumann Screened Poisson
    p_pad = np.block([[p, -p[:, ::-1]], [p[::-1, :], -p[::-1, ::-1]]])
    q_pad = np.block([[q, q[:, ::-1]], [-q[::-1, :], -q[::-1, ::-1]]])
    z_pad = np.block([[z_dep_det, z_dep_det[:, ::-1]], [z_dep_det[::-1, :], z_dep_det[::-1, ::-1]]])

    fy = np.fft.fftfreq(2 * h)[:, None] * (2.0 * math.pi)
    fx = np.fft.fftfreq(2 * w)[None, :] * (2.0 * math.pi)
    P_hat = np.fft.fft2(p_pad)
    Q_hat = np.fft.fft2(q_pad)
    Zd_hat = np.fft.fft2(z_pad)
    lam_v = max(1e-5, float(lam))
    denom = fx * fx + fy * fy + lam_v
    Z_hat = (-1j * fx * P_hat - 1j * fy * Q_hat + lam_v * Zd_hat) / denom
    z_fused = np.real(np.fft.ifft2(Z_hat))[:h, :w].astype(np.float32)

    z_fused = np.where(m, z_fused - float(np.median(z_fused[m])), 0.0).astype(np.float32)
    z_lo = float(np.percentile(z_fused[m], 2))
    z_hi = float(np.percentile(z_fused[m], 98))
    z_p05 = float(np.percentile(z_fused[m], 5))
    z_p95 = float(np.percentile(z_fused[m], 95))
    span_px = max(0.0, z_p95 - z_p05)

    z_norm = np.clip((z_fused - z_lo) / max(z_hi - z_lo, 1e-4), 0.0, 1.0)
    depth_fused_u8 = np.where(m, np.clip(16.0 + z_norm * 234.0 + 0.5, 16.0, 250.0), 0.0).astype(np.uint8)

    ppm = float(px_per_mm) if (px_per_mm is not None and float(px_per_mm) > 1e-6) else None
    z_mm = (z_fused / ppm).astype(np.float32) if ppm is not None else None
    span_mm = round(span_px / ppm, 2) if ppm is not None else None

    return {
        "depth_u8": depth_fused_u8,
        "height_px": z_fused,
        "height_mm": z_mm,
        "height_span_px": round(span_px, 3),
        "height_span_mm": span_mm,
        "detrend_plane": [round(gx_c, 4), round(gy_c, 4), round(gc_c, 4)],
    }


VALID_DEPTH_BACKENDS = ("auto", "nanobanana", "local_onnx", "integrated")
DEFAULT_LOCAL_DEPTH_MODEL_PATH = Path.home() / ".velum-forge" / "models" / "depth_anything_v2_vits.onnx"


def infer_local_monocular_depth(
    pil_img: Image.Image,
    fg_mask: np.ndarray,
    *,
    model_path: str | Path | None = None,
    input_size: int = 518,
) -> dict[str, Any]:
    """Optional zero-PyTorch local ONNX monocular depth inference (Depth-Anything-V2 ViT-S).

    Requires optional `velum-forge[depth]` (`onnxruntime`) and a locally cached `.onnx` weights file
    (defaults to `~/.velum-forge/models/depth_anything_v2_vits.onnx` or `VELUM_DEPTH_ONNX_MODEL`).
    Never downloads weights silently and gracefully returns `{"available": False, "reason": ...}`
    whenever `onnxruntime` or the model file is absent.
    """
    try:
        import onnxruntime as ort  # type: ignore
    except Exception:
        return {
            "available": False,
            "reason": "onnxruntime not installed (optional extra: `pip install velum-forge[depth]`)",
        }

    env_p = os.environ.get("VELUM_DEPTH_ONNX_MODEL", "").strip()
    mp = Path(model_path) if model_path else (Path(env_p) if env_p else DEFAULT_LOCAL_DEPTH_MODEL_PATH)
    if not mp.is_file():
        return {
            "available": False,
            "model_path": str(mp),
            "reason": f"Local ONNX depth model not found at {mp}",
        }

    rgb = pil_img.convert("RGB")
    w, h = rgb.size
    fg = fg_mask.astype(bool)
    if fg.shape != (h, w):
        fg = np.asarray(
            Image.fromarray((fg.astype(np.uint8) * 255)).resize((w, h), Image.Resampling.NEAREST)
        ) > 127

    sz = max(140, int(round(int(input_size) / 14.0)) * 14)
    rs = np.asarray(rgb.resize((sz, sz), Image.Resampling.BICUBIC), dtype=np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    inp = np.transpose((rs - mean) / std, (2, 0, 1))[None, ...].astype(np.float32)

    try:
        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = min(4, max(1, (os.cpu_count() or 4) // 2))
        sess = ort.InferenceSession(str(mp), sess_options=sess_opts, providers=["CPUExecutionProvider"])
        in_name = sess.get_inputs()[0].name
        raw_out = sess.run(None, {in_name: inp})[0]
    except Exception as exc:
        return {"available": False, "model_path": str(mp), "reason": f"ONNX inference failed: {exc}"}

    pred = np.squeeze(np.asarray(raw_out, dtype=np.float32))
    if pred.ndim != 2:
        return {"available": False, "model_path": str(mp), "reason": f"Unexpected ONNX depth output shape {pred.shape}"}

    pred_im = Image.fromarray(pred, mode="F").resize((w, h), Image.Resampling.BILINEAR)
    pred_hw = np.asarray(pred_im, dtype=np.float32)
    fg_vals = pred_hw[fg] if np.any(fg) else pred_hw.ravel()
    lo_d = float(np.percentile(fg_vals, 2))
    hi_d = float(np.percentile(fg_vals, 98))
    d_norm = np.clip((pred_hw - lo_d) / max(hi_d - lo_d, 1e-5), 0.0, 1.0)
    depth_u8 = np.where(fg, np.clip(16.0 + d_norm * 234.0 + 0.5, 16.0, 250.0), 0.0).astype(np.uint8)
    return {
        "available": True,
        "depth_u8": depth_u8,
        "depth_source": "local_onnx",
        "model_path": str(mp.resolve()),
        "input_size": sz,
    }


def cross_check_independent_vs_integrated_depth(
    indep_depth_u8: np.ndarray,
    normal_rgb: np.ndarray,
    fg_mask: np.ndarray,
    *,
    bbox: tuple[int, int, int, int] | None = None,
    lam: float = 0.04,
    px_per_mm: float | None = None,
    reliability_corr_floor: float = 0.50,
    facing_right: bool = True,
) -> dict[str, Any]:
    """Cross-check an independent monocular/NB3 depth map against normal-integrated Poisson height.

    1. Runs `integrate_opengl_normal_to_height` (pure normal height `z_nrm`) and
       `fuse_depth_and_normal_screened_poisson` (detrended Screened Poisson `z_fused`).
    2. Computes planar-detrended Pearson correlation `depth_normal_agreement_corr` between
       `indep_depth_u8` and `z_nrm`. When `< reliability_corr_floor` (e.g. specular chrome/glass
       or cluttered reflections fooled monocular depth), sets `depth_reliability = "low"` and
       `depth_is_independent = False` so downstream QA never false-caps on noisy depth!
    3. Extracts occlusion depth steps (`z_fused - z_nrm`) to detect true 3D overhangs/cantilevers
       (visor projection, storefront canopy, suppressor standoff, wheel arch lip).
    """
    m = fg_mask.astype(bool)
    h, w = m.shape[:2]
    integ = integrate_opengl_normal_to_height(normal_rgb, m, px_per_mm=px_per_mm)
    if h < 4 or w < 4 or int(m.sum()) < 32:
        return {
            "available": False,
            "depth_reliability": "low",
            "depth_is_independent": False,
            "depth_normal_agreement_corr": 0.0,
            "occlusion_steps": [],
            "fused": integ,
        }

    fused = fuse_depth_and_normal_screened_poisson(
        indep_depth_u8, normal_rgb, m, lam=lam, px_per_mm=px_per_mm
    )

    z_nrm = integ["height_px"].astype(np.float64)
    z_fus = fused["height_px"].astype(np.float64)
    d_f = indep_depth_u8.astype(np.float64)

    ys, xs = np.where(m)
    x0, x1 = (int(bbox[0]), int(bbox[2])) if bbox is not None else (int(xs.min()), int(xs.max()) + 1)
    y0, y1 = (int(bbox[1]), int(bbox[3])) if bbox is not None else (int(ys.min()), int(ys.max()) + 1)
    bw = max(1.0, float(x1 - x0))
    bh = max(1.0, float(y1 - y0))

    # Planar-detrended correlation between independent depth and normal-integrated height
    xn = (xs.astype(np.float64) - 0.5 * (x0 + x1)) / bw
    yn = (ys.astype(np.float64) - 0.5 * (y0 + y1)) / bh
    d_fg = d_f[m]
    n_fg = z_nrm[m]
    A = np.column_stack([d_fg, xn, yn, np.ones_like(d_fg)])
    try:
        coef, _, _, _ = np.linalg.lstsq(A, n_fg, rcond=None)
        a_fit = float(coef[0])
        pred_n = a_fit * d_fg + float(coef[1]) * xn + float(coef[2]) * yn + float(coef[3])
        if a_fit <= 0.0 or float(np.std(pred_n)) < 1e-6 or float(np.std(n_fg)) < 1e-6:
            corr = 0.0
        else:
            corr = float(np.corrcoef(n_fg, pred_n)[0, 1])
    except Exception:
        a_fit, corr = 0.0, 0.0

    is_reliable = bool(a_fit > 0.0 and corr >= float(reliability_corr_floor))
    reliability = "high" if corr >= 0.72 else ("medium" if is_reliable else "low")

    # Occlusion steps: regions where Screened Poisson fused height departs cleanly from continuous normal integration
    ppm = float(px_per_mm) if (px_per_mm is not None and float(px_per_mm) > 1e-6) else None
    mm_per_px = (1.0 / ppm) if ppm is not None else None
    step_field = np.where(m, z_fus - z_nrm, 0.0).astype(np.float32)
    z_span = max(float(np.percentile(z_fus[m], 95) - np.percentile(z_fus[m], 5)), 1e-4)
    step_thr_px = max(z_span * 0.09, (3.0 * ppm) if ppm is not None else 2.5)
    min_step_px = max(24, int(round(float(m.sum()) * 0.004)))

    occlusion_steps: list[dict[str, Any]] = []
    if is_reliable:
        m_in = _erode_mask_np(m, iterations=max(2, min(5, int(round(min(bw, bh) * 0.01)))))
        if int(m_in.sum()) < 32:
            m_in = m
        for s_kind, s_mask in (
            ("forward_overhang", m_in & (step_field >= step_thr_px)),
            ("recessed_step", m_in & (step_field <= -step_thr_px)),
        ):
            lbl, n_c = _connected_components_np(s_mask)
            if n_c <= 0:
                continue
            cnts = np.bincount(lbl.ravel())
            for cid in range(1, n_c + 1):
                area_px = int(cnts[cid])
                if area_px < min_step_px:
                    continue
                cm = lbl == cid
                sys_c, sxs_c = np.where(cm)
                sx0, sx1 = int(sxs_c.min()), int(sxs_c.max()) + 1
                sy0, sy1 = int(sys_c.min()), int(sys_c.max()) + 1
                u0_s = max(0.0, min(1.0, (sx0 - x0) / bw))
                u1_s = max(0.0, min(1.0, (sx1 - x0) / bw))
                if not facing_right:
                    u0_s, u1_s = 1.0 - u1_s, 1.0 - u0_s
                v0_s = max(0.0, min(1.0, 1.0 - (sy1 - y0) / bh))
                v1_s = max(0.0, min(1.0, 1.0 - (sy0 - y0) / bh))
                step_px = float(np.median(step_field[cm]))
                item_s: dict[str, Any] = {
                    "kind": s_kind,
                    "bbox_norm": [round(u0_s, 4), round(v0_s, 4), round(u1_s, 4), round(v1_s, 4)],
                    "center_norm": [round(0.5 * (u0_s + u1_s), 4), round(0.5 * (v0_s + v1_s), 4)],
                    "area_frac": round(float(area_px) / float(max(int(m.sum()), 1)), 4),
                    "step_px": round(step_px, 2),
                    "step_norm": round(step_px / z_span, 4),
                }
                if mm_per_px is not None:
                    item_s["step_mm"] = round(step_px * mm_per_px, 2)
                occlusion_steps.append(item_s)
        occlusion_steps.sort(key=lambda it: abs(float(it.get("step_norm", 0.0))) * float(it.get("area_frac", 0.0)), reverse=True)

    return {
        "available": True,
        "depth_reliability": reliability,
        "depth_is_independent": is_reliable,
        "depth_normal_agreement_corr": round(corr, 4),
        "detrend_plane": fused.get("detrend_plane", [0.0, 0.0, 0.0]),
        "occlusion_steps": occlusion_steps[:8],
        "fused": fused if is_reliable else integ,
    }


def extract_3d_relief_guide(
    normal_rgb: np.ndarray,
    height_px_or_depth: np.ndarray,
    mask: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    target_span_m: float | None = None,
    facing_right: bool = True,
    depth_source: str = "",
    normal_source: str = "",
    n_stations: int = 20,
) -> dict[str, Any]:
    """Extract Stage 0 quantitative 3D cross-sections, interior structural seams, and protrusion/recess features.

    Gives Stage 2 builders exact normalized & millimeter elevations, surface slopes (`pitch_deg`/`yaw_deg`),
    and protrusion depths (`mm`) directly from the reference Depth + Normal maps BEFORE writing geometry.
    """
    x0, y0, x1, y1 = [int(v) for v in bbox]
    sub_m = mask[y0:y1, x0:x1].astype(bool)
    bh, bw = sub_m.shape[:2]
    if bw < 8 or bh < 8 or int(sub_m.sum()) < 48:
        return {"available": False, "reason": "Insufficient foreground pixels for 3D relief guide."}

    sub_n = normal_rgb[y0:y1, x0:x1, :3].copy()
    sub_h = height_px_or_depth[y0:y1, x0:x1].astype(np.float32)
    if not facing_right:
        sub_m = sub_m[:, ::-1]
        sub_n = sub_n[:, ::-1, :].copy()
        # Mirroring horizontally flips nx sign!
        sub_n[..., 0] = (255 - sub_n[..., 0]).astype(np.uint8)
        sub_h = sub_h[:, ::-1]

    nx, ny, nz = _decode_opengl_normal_unit(sub_n)
    sig = max(1.2, min(2.5, max(bw, bh) * 0.0028))
    nx_s = _gaussian_blur_2d_np(nx, sig)
    ny_s = _gaussian_blur_2d_np(ny, sig)
    nz_s = _gaussian_blur_2d_np(nz, sig)
    n_len = np.sqrt(nx_s * nx_s + ny_s * ny_s + nz_s * nz_s + 1e-8)
    nx_s, ny_s, nz_s = nx_s / n_len, ny_s / n_len, nz_s / n_len

    span_m = float(target_span_m) if (target_span_m is not None and float(target_span_m) > 1e-4) else None
    mm_per_px = (span_m * 1000.0 / float(bw)) if span_m is not None else None
    px_per_mm = (1.0 / mm_per_px) if (mm_per_px is not None and mm_per_px > 1e-9) else None
    width_mm = round(span_m * 1000.0, 2) if span_m is not None else None
    height_mm = round(float(bh) * mm_per_px, 2) if mm_per_px is not None else None

    # Ensure height array is relative to foreground median and converted to mm when calibrated
    h_rel_px = np.where(sub_m, sub_h - float(np.median(sub_h[sub_m])), 0.0).astype(np.float32)
    h_span_px = max(float(np.percentile(h_rel_px[sub_m], 95) - np.percentile(h_rel_px[sub_m], 5)), 1e-4)
    h_rel_mm = (h_rel_px * mm_per_px).astype(np.float32) if mm_per_px is not None else None
    h_span_mm = round(h_span_px * mm_per_px, 2) if mm_per_px is not None else None

    # Overall curved fraction (consistent with ref_audit.py `rnz < 0.86`)
    overall_curved_frac = round(float(np.mean(nz[sub_m] < 0.86)), 4)

    nst = max(6, min(32, int(n_stations)))

    # 1. Vertical cross-sections at u = 0.25, 0.50, 0.75 (bottom v=0 -> top v=1)
    v_sections: dict[str, list[dict[str, Any]]] = {}
    band_hw = max(1, bw // 60)
    for u_val in (0.25, 0.50, 0.75):
        cx = max(0, min(bw - 1, int(round(u_val * (bw - 1)))))
        xa, xb = max(0, cx - band_hw), min(bw, cx + band_hw + 1)
        pts: list[dict[str, Any]] = []
        for k in range(nst):
            v_up = (k + 0.5) / float(nst)
            r_img = max(0, min(bh - 1, int(round((1.0 - v_up) * (bh - 1)))))
            ya, yb = max(0, r_img - 1), min(bh, r_img + 2)
            pm = sub_m[ya:yb, xa:xb]
            if not np.any(pm):
                continue
            vx = float(np.mean(nx_s[ya:yb, xa:xb][pm]))
            vy = float(np.mean(ny_s[ya:yb, xa:xb][pm]))
            vz = float(np.mean(nz_s[ya:yb, xa:xb][pm]))
            vl = max(math.sqrt(vx * vx + vy * vy + vz * vz), 1e-6)
            vx, vy, vz = vx / vl, vy / vl, vz / vl
            hp = float(np.mean(h_rel_px[ya:yb, xa:xb][pm]))
            pt: dict[str, Any] = {
                "v_norm": round(v_up, 4),
                "nx": round(vx, 3),
                "ny": round(vy, 3),
                "nz": round(vz, 3),
                "pitch_deg": round(math.degrees(math.atan2(vy, max(vz, 0.05))), 1),
                "yaw_deg": round(math.degrees(math.atan2(vx, max(vz, 0.05))), 1),
                "rel_height_norm": round(hp / h_span_px, 4),
            }
            if mm_per_px is not None and height_mm is not None:
                pt["z_mm"] = round(v_up * height_mm, 1)
                pt["rel_height_mm"] = round(hp * mm_per_px, 2)
            pts.append(pt)
        v_sections[f"u_{int(round(u_val * 100)):02d}"] = pts

    # 2. Horizontal cross-sections at v = 0.20, 0.45, 0.70 (left u=0 -> right u=1)
    h_sections: dict[str, list[dict[str, Any]]] = {}
    band_hh = max(1, bh // 60)
    for v_up in (0.20, 0.45, 0.70):
        cy = max(0, min(bh - 1, int(round((1.0 - v_up) * (bh - 1)))))
        ya, yb = max(0, cy - band_hh), min(bh, cy + band_hh + 1)
        pts = []
        for k in range(nst):
            u_val = (k + 0.5) / float(nst)
            c_img = max(0, min(bw - 1, int(round(u_val * (bw - 1)))))
            xa, xb = max(0, c_img - 1), min(bw, c_img + 2)
            pm = sub_m[ya:yb, xa:xb]
            if not np.any(pm):
                continue
            vx = float(np.mean(nx_s[ya:yb, xa:xb][pm]))
            vy = float(np.mean(ny_s[ya:yb, xa:xb][pm]))
            vz = float(np.mean(nz_s[ya:yb, xa:xb][pm]))
            vl = max(math.sqrt(vx * vx + vy * vy + vz * vz), 1e-6)
            vx, vy, vz = vx / vl, vy / vl, vz / vl
            hp = float(np.mean(h_rel_px[ya:yb, xa:xb][pm]))
            pt = {
                "u_norm": round(u_val, 4),
                "nx": round(vx, 3),
                "ny": round(vy, 3),
                "nz": round(vz, 3),
                "pitch_deg": round(math.degrees(math.atan2(vy, max(vz, 0.05))), 1),
                "yaw_deg": round(math.degrees(math.atan2(vx, max(vz, 0.05))), 1),
                "rel_height_norm": round(hp / h_span_px, 4),
            }
            if mm_per_px is not None and width_mm is not None:
                pt["x_mm"] = round(u_val * width_mm, 1)
                pt["rel_height_mm"] = round(hp * mm_per_px, 2)
            pts.append(pt)
        h_sections[f"v_{int(round(v_up * 100)):02d}"] = pts

    # 3. Auto-detected interior 3D structural seams (horizontal & vertical peaks of ||grad(N)||)
    erode_it = max(3, min(7, int(round(min(bw, bh) * 0.012))))
    m_in = _erode_mask_np(sub_m, iterations=erode_it)
    if int(m_in.sum()) < 32:
        m_in = sub_m

    def _diff_y(a: np.ndarray) -> np.ndarray:
        return np.abs(np.diff(a, axis=0, prepend=a[:1, :]))

    def _diff_x(a: np.ndarray) -> np.ndarray:
        return np.abs(np.diff(a, axis=1, prepend=a[:, :1]))

    g_horiz = np.sqrt(_diff_y(nx_s) ** 2 + _diff_y(ny_s) ** 2 + _diff_y(nz_s) ** 2)
    g_vert = np.sqrt(_diff_x(nx_s) ** 2 + _diff_x(ny_s) ** 2 + _diff_x(nz_s) ** 2)

    seams: list[dict[str, Any]] = []
    # Horizontal seams (elevation bands: crown rim, braid, strap, visor brow, belt course)
    row_e = np.zeros(bh, dtype=np.float32)
    min_row_px = max(8, int(bw * 0.04))
    for r in range(bh):
        rm = m_in[r, :]
        if int(rm.sum()) >= min_row_px:
            row_e[r] = float(np.percentile(g_horiz[r, rm], 85))
    # Smooth 1D energy profile
    row_e_sm = _gaussian_blur_2d_np(row_e[:, None], 1.8)[:, 0]
    nz_rows = row_e_sm[row_e_sm > 1e-4]
    h_thr = max(0.055, float(np.percentile(nz_rows, 72)) if nz_rows.size else 0.055)
    win_r = max(4, bh // 48)
    h_cands: list[tuple[float, int]] = []
    for r in range(win_r, bh - win_r):
        v_cur = float(row_e_sm[r])
        if v_cur >= h_thr and v_cur >= float(np.max(row_e_sm[r - win_r : r + win_r + 1])) - 1e-7:
            if not h_cands or (r - h_cands[-1][1]) >= win_r:
                h_cands.append((v_cur, r))
            elif v_cur > h_cands[-1][0]:
                h_cands[-1] = (v_cur, r)
    h_cands.sort(key=lambda t: t[0], reverse=True)
    for en, r in sorted(h_cands[:10], key=lambda t: t[1]):
        v_up = 1.0 - (float(r) / float(max(bh - 1, 1)))
        ra0, ra1 = max(0, r - max(3, win_r)), max(1, r - 1)
        rb0, rb1 = min(bh - 1, r + 1), min(bh, r + max(3, win_r) + 1)
        ma = m_in[ra0:ra1, :]
        mb = m_in[rb0:rb1, :]
        pa = (
            float(np.degrees(np.arctan2(np.mean(ny_s[ra0:ra1, :][ma]), max(float(np.mean(nz_s[ra0:ra1, :][ma])), 0.05))))
            if np.any(ma)
            else 0.0
        )
        pb = (
            float(np.degrees(np.arctan2(np.mean(ny_s[rb0:rb1, :][mb]), max(float(np.mean(nz_s[rb0:rb1, :][mb])), 0.05))))
            if np.any(mb)
            else 0.0
        )
        dh_px = (
            float(np.mean(h_rel_px[rb0:rb1, :][mb]) - np.mean(h_rel_px[ra0:ra1, :][ma]))
            if (np.any(ma) and np.any(mb))
            else 0.0
        )
        s_item: dict[str, Any] = {
            "axis": "horizontal",
            "pos_norm": round(v_up, 4),
            "energy": round(en, 4),
            "pitch_above_deg": round(pa, 1),
            "pitch_below_deg": round(pb, 1),
            "step_delta_deg": round(abs(pa - pb), 1),
        }
        if mm_per_px is not None and height_mm is not None:
            s_item["pos_mm"] = round(v_up * height_mm, 1)
            s_item["height_step_mm"] = round(dh_px * mm_per_px, 2)
        seams.append(s_item)

    # Vertical seams (receiver-to-handguard split, pilasters, keepers, buckles)
    col_e = np.zeros(bw, dtype=np.float32)
    min_col_px = max(8, int(bh * 0.04))
    for c in range(bw):
        cm = m_in[:, c]
        if int(cm.sum()) >= min_col_px:
            col_e[c] = float(np.percentile(g_vert[cm, c], 85))
    col_e_sm = _gaussian_blur_2d_np(col_e[None, :], 1.8)[0, :]
    nz_cols = col_e_sm[col_e_sm > 1e-4]
    v_thr = max(0.06, float(np.percentile(nz_cols, 78)) if nz_cols.size else 0.06)
    win_c = max(4, bw // 48)
    v_cands: list[tuple[float, int]] = []
    for c in range(win_c, bw - win_c):
        v_cur = float(col_e_sm[c])
        if v_cur >= v_thr and v_cur >= float(np.max(col_e_sm[c - win_c : c + win_c + 1])) - 1e-7:
            if not v_cands or (c - v_cands[-1][1]) >= win_c:
                v_cands.append((v_cur, c))
            elif v_cur > v_cands[-1][0]:
                v_cands[-1] = (v_cur, c)
    v_cands.sort(key=lambda t: t[0], reverse=True)
    for en, c in sorted(v_cands[:6], key=lambda t: t[1]):
        u_val = float(c) / float(max(bw - 1, 1))
        ca0, ca1 = max(0, c - max(3, win_c)), max(1, c - 1)
        cb0, cb1 = min(bw - 1, c + 1), min(bw, c + max(3, win_c) + 1)
        ma = m_in[:, ca0:ca1]
        mb = m_in[:, cb0:cb1]
        yl = (
            float(np.degrees(np.arctan2(np.mean(nx_s[:, ca0:ca1][ma]), max(float(np.mean(nz_s[:, ca0:ca1][ma])), 0.05))))
            if np.any(ma)
            else 0.0
        )
        yr = (
            float(np.degrees(np.arctan2(np.mean(nx_s[:, cb0:cb1][mb]), max(float(np.mean(nz_s[:, cb0:cb1][mb])), 0.05))))
            if np.any(mb)
            else 0.0
        )
        dh_px = (
            float(np.mean(h_rel_px[:, cb0:cb1][mb]) - np.mean(h_rel_px[:, ca0:ca1][ma]))
            if (np.any(ma) and np.any(mb))
            else 0.0
        )
        s_item = {
            "axis": "vertical",
            "pos_norm": round(u_val, 4),
            "energy": round(en, 4),
            "yaw_left_deg": round(yl, 1),
            "yaw_right_deg": round(yr, 1),
            "step_delta_deg": round(abs(yr - yl), 1),
        }
        if mm_per_px is not None and width_mm is not None:
            s_item["pos_mm"] = round(u_val * width_mm, 1)
            s_item["height_step_mm"] = round(dh_px * mm_per_px, 2)
        seams.append(s_item)

    # 4. Protruding & recessed local 3D sub-features (high-pass residual of height map)
    lp_rad = max(5, int(round(min(bw, bh) * 0.045)))
    h_filled = np.where(sub_m, h_rel_px, 0.0)
    w_blur = np.maximum(_box_blur_f32(sub_m.astype(np.float32), lp_rad), 1e-4)
    h_local_bg = _box_blur_f32(h_filled, lp_rad) / w_blur
    h_resid = np.where(m_in, h_rel_px - h_local_bg, 0.0)

    step_thr_px = max(h_span_px * 0.045, (2.0 * px_per_mm) if px_per_mm is not None else 1.5)
    min_feat_px = max(24, int(round(float(sub_m.sum()) * 0.0025)))
    features: list[dict[str, Any]] = []
    for f_kind, f_mask in (
        ("protrusion", m_in & (h_resid >= step_thr_px)),
        ("recess", m_in & (h_resid <= -step_thr_px)),
    ):
        lbl, n_c = _connected_components_np(f_mask)
        if n_c <= 0:
            continue
        cnts = np.bincount(lbl.ravel())
        for cid in range(1, n_c + 1):
            area_px = int(cnts[cid])
            if area_px < min_feat_px:
                continue
            cm = lbl == cid
            fys, fxs = np.where(cm)
            fx0, fx1 = int(fxs.min()), int(fxs.max()) + 1
            fy0, fy1 = int(fys.min()), int(fys.max()) + 1
            u0_f, u1_f = fx0 / float(bw), fx1 / float(bw)
            v0_f = 1.0 - (fy1 / float(bh))
            v1_f = 1.0 - (fy0 / float(bh))
            peak_px = float(np.percentile(h_resid[cm], 90) if f_kind == "protrusion" else np.percentile(h_resid[cm], 10))
            f_entry: dict[str, Any] = {
                "kind": f_kind,
                "bbox_norm": [round(u0_f, 4), round(v0_f, 4), round(u1_f, 4), round(v1_f, 4)],
                "center_norm": [round(0.5 * (u0_f + u1_f), 4), round(0.5 * (v0_f + v1_f), 4)],
                "area_frac": round(float(area_px) / float(max(int(sub_m.sum()), 1)), 4),
                "peak_step_norm": round(peak_px / h_span_px, 4),
                "mean_normal_xyz": [
                    round(float(np.mean(nx_s[cm])), 3),
                    round(float(np.mean(ny_s[cm])), 3),
                    round(float(np.mean(nz_s[cm])), 3),
                ],
            }
            if mm_per_px is not None and width_mm is not None and height_mm is not None:
                f_entry["center_mm"] = [round(0.5 * (u0_f + u1_f) * width_mm, 1), round(0.5 * (v0_f + v1_f) * height_mm, 1)]
                f_entry["size_mm"] = [round((u1_f - u0_f) * width_mm, 1), round((v1_f - v0_f) * height_mm, 1)]
                f_entry["peak_step_mm"] = round(peak_px * mm_per_px, 2)
            features.append(f_entry)

    features.sort(key=lambda item: abs(float(item.get("peak_step_norm", 0.0))) * float(item.get("area_frac", 0.0)), reverse=True)

    return {
        "available": True,
        "facing_right": bool(facing_right),
        "depth_source": depth_source,
        "normal_source": normal_source,
        "overall_curved_frac": overall_curved_frac,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "px_per_mm": round(px_per_mm, 4) if px_per_mm is not None else None,
        "height_span_px": round(h_span_px, 3),
        "height_span_mm": h_span_mm,
        "vertical_cross_sections": v_sections,
        "horizontal_cross_sections": h_sections,
        "structural_seams": seams,
        "protrusion_and_recess_features": features[:10],
    }


def register_external_map_to_ref_bbox(
    ext_img_or_path: str | Path | Image.Image,
    ref_size: tuple[int, int],
    ref_bbox: tuple[int, int, int, int],
    ref_mask: np.ndarray,
    *,
    mode: str = "depth",
) -> tuple[np.ndarray, float]:
    """Register an external Nano Banana Depth or Normal map 1:1 onto the source reference's tight foreground bbox.

    Handles aspect ratio differences (e.g. 16:9 generated map -> 1.92:1 source photo) cleanly by cropping
    the external map's tight subject bbox and mapping it directly into `ref_bbox`, masking background
    pixels strictly to `#000000` (depth) or `#8080FF` (normal).

    Returns `(registered_array, registration_iou)`.
    """
    if isinstance(ext_img_or_path, Image.Image):
        im = ext_img_or_path.convert("RGB")
    else:
        with Image.open(ext_img_or_path) as raw:
            im = raw.convert("RGB")

    ext_rgb = np.asarray(im, dtype=np.uint8)
    eh, ew = ext_rgb.shape[:2]
    if mode == "depth":
        ext_gray = np.asarray(im.convert("L"), dtype=np.uint8)
        ext_fg = ext_gray > 10
    else:
        border = np.concatenate(
            [
                ext_rgb[:4, :, :].reshape(-1, 3),
                ext_rgb[-4:, :, :].reshape(-1, 3),
                ext_rgb[:, :4, :].reshape(-1, 3),
                ext_rgb[:, -4:, :].reshape(-1, 3),
            ],
            axis=0,
        ).astype(np.float32)
        bg_med = np.median(border, axis=0)
        dist = np.linalg.norm(ext_rgb.astype(np.float32) - bg_med[None, None, :], axis=2)
        ext_fg = dist > 14.0

    ys, xs = np.where(ext_fg)
    if xs.size == 0 or ys.size == 0:
        ex0, ey0, ex1, ey1 = 0, 0, ew, eh
    else:
        ex0, ey0, ex1, ey1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1

    ref_w, ref_h = int(ref_size[0]), int(ref_size[1])
    rx0, ry0, rx1, ry1 = [int(v) for v in ref_bbox]
    rw = max(1, rx1 - rx0)
    rh = max(1, ry1 - ry0)

    # Crop external tight bbox & fit cleanly into `ref_bbox`
    crop_fg_im = Image.fromarray((ext_fg[ey0:ey1, ex0:ex1].astype(np.uint8) * 255), mode="L")
    rs_fg = np.asarray(crop_fg_im.resize((rw, rh), Image.Resampling.NEAREST), dtype=np.uint8) > 127
    reg_fg = np.zeros((ref_h, ref_w), dtype=bool)
    reg_fg[ry0:ry1, rx0:rx1] = rs_fg

    inter = int(np.logical_and(ref_mask, reg_fg).sum())
    union = int(np.logical_or(ref_mask, reg_fg).sum())
    reg_iou = round(float(inter) / float(max(union, 1)), 4)

    keep_mask = _dilate_mask_1px(ref_mask) if np.any(ref_mask) else reg_fg

    if mode == "depth":
        crop_d = im.convert("L").crop((ex0, ey0, ex1, ey1)).resize((rw, rh), Image.Resampling.LANCZOS)
        canvas = np.zeros((ref_h, ref_w), dtype=np.uint8)
        canvas[ry0:ry1, rx0:rx1] = np.asarray(crop_d, dtype=np.uint8)
        canvas = np.where(keep_mask, canvas, 0).astype(np.uint8)
        return canvas, reg_iou

    crop_n = im.crop((ex0, ey0, ex1, ey1)).resize((rw, rh), Image.Resampling.LANCZOS)
    canvas_n = np.empty((ref_h, ref_w, 3), dtype=np.uint8)
    canvas_n[..., 0] = 128
    canvas_n[..., 1] = 128
    canvas_n[..., 2] = 255
    canvas_n[ry0:ry1, rx0:rx1] = np.asarray(crop_n, dtype=np.uint8)
    canvas_n[..., 0] = np.where(keep_mask, canvas_n[..., 0], 128).astype(np.uint8)
    canvas_n[..., 1] = np.where(keep_mask, canvas_n[..., 1], 128).astype(np.uint8)
    canvas_n[..., 2] = np.where(keep_mask, canvas_n[..., 2], 255).astype(np.uint8)
    return canvas_n, reg_iou


def extract_mask_from_nanobanana_normal(
    ext_normal_path: str | Path | Image.Image,
    ref_size: tuple[int, int],
) -> tuple[np.ndarray, tuple[int, int, int, int], np.ndarray]:
    """Extract a clean foreground mask, tight bbox, and aligned RGB normal map from a Nano Banana 3 Normal Map.

    Unlocks studio-grade foreground segmentation on cluttered outdoor / textured-sand / black-on-black photos
    where classical backdrop flood-fill falls back to `outdoor_perspective`.
    """
    if isinstance(ext_normal_path, Image.Image):
        im = ext_normal_path.convert("RGB")
    else:
        with Image.open(ext_normal_path) as raw:
            im = raw.convert("RGB")

    ref_w, ref_h = int(ref_size[0]), int(ref_size[1])
    im_rs = im.resize((ref_w, ref_h), Image.Resampling.LANCZOS) if im.size != (ref_w, ref_h) else im
    nrm_rgb = np.asarray(im_rs, dtype=np.uint8)

    border = np.concatenate(
        [
            nrm_rgb[:4, :, :].reshape(-1, 3),
            nrm_rgb[-4:, :, :].reshape(-1, 3),
            nrm_rgb[:, :4, :].reshape(-1, 3),
            nrm_rgb[:, -4:, :].reshape(-1, 3),
        ],
        axis=0,
    ).astype(np.float32)
    bg_med = np.median(border, axis=0)
    dist = np.linalg.norm(nrm_rgb.astype(np.float32) - bg_med[None, None, :], axis=2)
    fg = _remove_tiny_specks(dist > 16.0, min_neighbors=3)
    ys, xs = np.where(fg)
    if xs.size >= 32 and ys.size >= 32:
        bbox = (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)
    else:
        bbox = (0, 0, ref_w, ref_h)
        fg = np.ones((ref_h, ref_w), dtype=bool)

    keep = _dilate_mask_1px(fg)
    clean = nrm_rgb.copy()
    clean[..., 0] = np.where(keep, clean[..., 0], 128).astype(np.uint8)
    clean[..., 1] = np.where(keep, clean[..., 1], 128).astype(np.uint8)
    clean[..., 2] = np.where(keep, clean[..., 2], 255).astype(np.uint8)
    return fg, bbox, clean


def analyze_part_normal_geometry(normal_rgb: np.ndarray, mask: np.ndarray) -> dict[str, Any]:
    """Decode OpenGL tangent-space normal RGB into quantitative 3D surface-form, curvature & bevel forensics.

    Empirically verified at 7/7 (100%) accuracy on Nano Banana 3 OpenGL Normal Maps for distinguishing:
    - `flat_planar` (e.g. machined receiver side wall)
    - `horizontal_cylinder` (e.g. suppressor, optic tube, barrel/muzzle, stock buffer tube)
    - `vertical_curved_ergonomic` (e.g. pistol grip, vertical foregrip)
    - `beveled_faceted` (e.g. 45-deg octagonal handguard chamfers)
    - `slotted_recessed_complex` (mixed pockets, controls, lattice trusses)
    """
    m = mask.astype(bool)
    px = int(m.sum())
    if px < 20 or normal_rgb.ndim != 3:
        return {
            "surface_form": "unknown",
            "px": px,
            "flatness_frac": 0.0,
            "up_bevel_frac": 0.0,
            "down_bevel_frac": 0.0,
            "cyl_horiz_corr": 0.0,
            "cyl_vert_corr": 0.0,
            "ny_top_bot": [0.0, 0.0],
            "nx_left_right": [0.0, 0.0],
            "mean_normal_xyz": [0.0, 0.0, 1.0],
        }

    f = normal_rgb.astype(np.float32) / 127.5 - 1.0
    nx, ny, nz = f[..., 0], f[..., 1], f[..., 2]
    n_len = np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    nx, ny, nz = nx / n_len, ny / n_len, nz / n_len

    nx_v, ny_v, nz_v = nx[m], ny[m], nz[m]
    flat_frac = float(np.mean((nz_v >= 0.90) & (np.abs(nx_v) < 0.25) & (np.abs(ny_v) < 0.25)))
    up_frac = float(np.mean(ny_v >= 0.28))
    dn_frac = float(np.mean(ny_v <= -0.28))
    left_frac = float(np.mean(nx_v <= -0.28))
    right_frac = float(np.mean(nx_v >= 0.28))

    h, w = m.shape
    yy, xx = np.mgrid[0:h, 0:w]
    yf = yy[m].astype(np.float32)
    xf = xx[m].astype(np.float32)

    def _corr(a: np.ndarray, b: np.ndarray) -> float:
        if float(np.std(a)) < 1e-5 or float(np.std(b)) < 1e-5:
            return 0.0
        return float(np.corrcoef(a, b)[0, 1])

    cyl_h_r = _corr(yf, -ny_v)
    cyl_v_r = _corr(xf, nx_v)

    t_h = max(1, h // 3)
    t_w = max(1, w // 3)
    top_m = m[:t_h, :]
    bot_m = m[max(0, h - t_h) :, :]
    left_m = m[:, :t_w]
    right_m = m[:, max(0, w - t_w) :]
    ny_top = float(np.mean(ny[:t_h, :][top_m])) if np.any(top_m) else 0.0
    ny_bot = float(np.mean(ny[max(0, h - t_h) :, :][bot_m])) if np.any(bot_m) else 0.0
    nx_left = float(np.mean(nx[:, :t_w][left_m])) if np.any(left_m) else 0.0
    nx_right = float(np.mean(nx[:, max(0, w - t_w) :][right_m])) if np.any(right_m) else 0.0

    # Classify dominant 3D cross-section surface form (separating continuous cylinders from flat-walled 45-deg octagons!)
    if cyl_h_r >= 0.50 and (ny_top - ny_bot) >= 0.35 and flat_frac < 0.38:
        form = "horizontal_cylinder"
    elif cyl_v_r >= 0.45 and (nx_right - nx_left) >= 0.35 and flat_frac < 0.45:
        form = "vertical_curved_ergonomic"
    elif flat_frac >= 0.62 and up_frac < 0.14 and dn_frac < 0.14:
        form = "flat_planar"
    elif (up_frac >= 0.08 and dn_frac >= 0.08) or (left_frac >= 0.10 and right_frac >= 0.10 and flat_frac >= 0.30):
        form = "beveled_faceted"
    else:
        form = "slotted_recessed_complex"

    # Quantitative 3D bevel & curvature slope angles decoded directly from OpenGL (nx, ny, nz)
    nz_pos = np.maximum(nz_v, 0.05)
    pitch_deg = np.degrees(np.arctan2(ny_v, nz_pos))
    yaw_deg = np.degrees(np.arctan2(nx_v, nz_pos))
    up_mask = ny_v >= 0.22
    dn_mask = ny_v <= -0.22
    lf_mask = nx_v <= -0.22
    rt_mask = nx_v >= 0.22
    upper_bevel_deg = round(float(np.median(pitch_deg[up_mask])), 1) if int(up_mask.sum()) >= 8 else None
    lower_bevel_deg = round(float(np.median(pitch_deg[dn_mask])), 1) if int(dn_mask.sum()) >= 8 else None
    left_slope_deg = round(float(np.median(yaw_deg[lf_mask])), 1) if int(lf_mask.sum()) >= 8 else None
    right_slope_deg = round(float(np.median(yaw_deg[rt_mask])), 1) if int(rt_mask.sum()) >= 8 else None
    curved_area_pct = round(float(np.mean(nz_v < 0.906)) * 100.0, 1)

    if form == "horizontal_cylinder":
        section_hint = "continuous horizontal cylinder — revolve/loft smooth circular cross-section (tier_segs, never flat box)"
    elif form == "vertical_curved_ergonomic":
        section_hint = "curved ergonomic wrap — smooth elliptical loft (p=2.0, tier_segs, never squircle or faceted slab)"
    elif form == "beveled_faceted":
        u_s = f"+{upper_bevel_deg:.0f}deg" if upper_bevel_deg is not None else "n/a"
        l_s = f"{lower_bevel_deg:.0f}deg" if lower_bevel_deg is not None else "n/a"
        section_hint = f"single-shell chamfered/beveled loft (upper {u_s} / lower {l_s}) — NEVER stack disconnected flat slabs"
    elif form == "flat_planar":
        section_hint = "flat machined/structural plane with crisp perimeter edge fillets (bevel_segs>=2)"
    else:
        section_hint = "recessed/slotted multi-depth profile — integrate real recessed pockets/slots into continuous outer shell"

    return {
        "surface_form": form,
        "px": px,
        "flatness_frac": round(flat_frac, 3),
        "up_bevel_frac": round(up_frac, 3),
        "down_bevel_frac": round(dn_frac, 3),
        "cyl_horiz_corr": round(cyl_h_r, 3),
        "cyl_vert_corr": round(cyl_v_r, 3),
        "ny_top_bot": [round(ny_top, 3), round(ny_bot, 3)],
        "nx_left_right": [round(nx_left, 3), round(nx_right, 3)],
        "mean_normal_xyz": [
            round(float(np.mean(nx_v)), 3),
            round(float(np.mean(ny_v)), 3),
            round(float(np.mean(nz_v)), 3),
        ],
        "upper_bevel_deg": upper_bevel_deg,
        "lower_bevel_deg": lower_bevel_deg,
        "left_slope_deg": left_slope_deg,
        "right_slope_deg": right_slope_deg,
        "curved_area_pct": curved_area_pct,
        "section_hint": section_hint,
    }


def extract_calibrated_profile_table(
    mask: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    target_span_m: float | None = None,
    n_cols: int = 20,
    n_rows: int = 10,
    facing_right: bool = True,
) -> dict[str, Any]:
    """Scan a segmented foreground silhouette into calibrated normalized & millimeter coordinate stations.

    Works universally across ALL 3D categories (buildings, vehicles, props, CAD, organics, UGC, weapons):
    - `columns`: `n_cols` vertical scan stations from `u=0` (left/rear) to `u=1` (right/front), reporting
      exact bottom/top heights (`v=0` at ground/bottom, `v=1` at top) and vertical fill fraction.
    - `rows`: `n_rows` horizontal slice stations from `v=0` (bottom) to `v=1` (top), reporting left/right
      span and filled cross-section width.
    - When `target_span_m` is supplied (`> 0`), also outputs exact millimeter & meter coordinates so builders
      construct 1:1 reference-locked proportions on Iteration 1 instead of eyeballing!
    """
    x0, y0, x1, y1 = [int(v) for v in bbox]
    sub = mask[y0:y1, x0:x1].astype(bool)
    bh, bw = sub.shape
    if bw < 2 or bh < 2:
        return {
            "available": False,
            "bbox_px": [x0, y0, x1, y1],
            "columns": [],
            "rows": [],
        }
    if not facing_right:
        sub = sub[:, ::-1]

    span_m = float(target_span_m) if (target_span_m is not None and float(target_span_m) > 1e-4) else None
    mm_per_px = (span_m * 1000.0 / float(bw)) if span_m is not None else None
    width_mm = round(span_m * 1000.0, 2) if span_m is not None else None
    height_mm = round(float(bh) * mm_per_px, 2) if mm_per_px is not None else None

    nc = max(4, min(40, int(n_cols)))
    nr = max(4, min(24, int(n_rows)))

    cols_out: list[dict[str, Any]] = []
    for i in range(nc):
        c0 = int(round(i * bw / float(nc)))
        c1 = max(c0 + 1, int(round((i + 1) * bw / float(nc))))
        u_mid = 0.5 * (c0 + c1) / float(bw)
        strip = sub[:, c0:c1]
        ys = np.where(strip)[0]
        if ys.size == 0:
            entry: dict[str, Any] = {
                "u_norm": round(u_mid, 4),
                "present": False,
                "v_bot_norm": None,
                "v_top_norm": None,
                "height_frac": 0.0,
                "fill_frac": 0.0,
            }
        else:
            r_top = int(ys.min())
            r_bot = int(ys.max()) + 1
            # Convert image-down Y into physical +Z upward normalized coordinate [0=bottom, 1=top]
            v_bot = (bh - r_bot) / float(bh)
            v_top = (bh - r_top) / float(bh)
            entry = {
                "u_norm": round(u_mid, 4),
                "present": True,
                "v_bot_norm": round(v_bot, 4),
                "v_top_norm": round(v_top, 4),
                "height_frac": round(max(0.0, v_top - v_bot), 4),
                "fill_frac": round(float(strip.mean()), 4),
            }
            if mm_per_px is not None and height_mm is not None and width_mm is not None:
                entry["x_mm"] = round(u_mid * width_mm, 1)
                entry["z_bot_mm"] = round(v_bot * height_mm, 1)
                entry["z_top_mm"] = round(v_top * height_mm, 1)
                entry["height_mm"] = round((v_top - v_bot) * height_mm, 1)
        cols_out.append(entry)

    rows_out: list[dict[str, Any]] = []
    for j in range(nr):
        # Iterate from bottom (v=0) to top (v=1) for intuitive physical elevation reading
        v_lo = j / float(nr)
        v_hi = (j + 1) / float(nr)
        r_a = max(0, int(round((1.0 - v_hi) * bh)))
        r_b = min(bh, max(r_a + 1, int(round((1.0 - v_lo) * bh))))
        v_mid = 0.5 * (v_lo + v_hi)
        band = sub[r_a:r_b, :]
        xs = np.where(band)[1]
        if xs.size == 0:
            rentry: dict[str, Any] = {
                "v_norm": round(v_mid, 4),
                "present": False,
                "u_left_norm": None,
                "u_right_norm": None,
                "span_frac": 0.0,
                "filled_width_frac": 0.0,
            }
        else:
            u_l = int(xs.min()) / float(bw)
            u_r = (int(xs.max()) + 1) / float(bw)
            filled_w = float(band.sum()) / float(max(1, r_b - r_a)) / float(bw)
            rentry = {
                "v_norm": round(v_mid, 4),
                "present": True,
                "u_left_norm": round(u_l, 4),
                "u_right_norm": round(u_r, 4),
                "span_frac": round(max(0.0, u_r - u_l), 4),
                "filled_width_frac": round(filled_w, 4),
            }
            if mm_per_px is not None and height_mm is not None and width_mm is not None:
                rentry["z_mm"] = round(v_mid * height_mm, 1)
                rentry["x_left_mm"] = round(u_l * width_mm, 1)
                rentry["x_right_mm"] = round(u_r * width_mm, 1)
                rentry["span_mm"] = round((u_r - u_l) * width_mm, 1)
                rentry["filled_width_mm"] = round(filled_w * width_mm, 1)
        rows_out.append(rentry)

    return {
        "available": True,
        "facing_right": bool(facing_right),
        "bbox_px": [x0, y0, x1, y1],
        "bbox_wh_px": [int(bw), int(bh)],
        "aspect_w_over_h": round(float(bw) / float(bh), 4),
        "calibrated_span_m": round(span_m, 4) if span_m is not None else None,
        "width_mm": width_mm,
        "height_mm": height_mm,
        "px_per_mm": round(1.0 / mm_per_px, 4) if (mm_per_px is not None and mm_per_px > 1e-9) else None,
        "columns": cols_out,
        "rows": rows_out,
    }


def _find_nanobanana_external_map(relief_dir: Path, stem: str, kind_tag: str) -> Path | None:
    """Locate a pre-generated Nano Banana depth/normal map inside `references/depth_normal/`."""
    for suffix in (f"_{kind_tag}_nb", f"_{kind_tag}_nanobanana"):
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            cand = relief_dir / f"{stem}{suffix}{ext}"
            if cand.is_file():
                return cand
    return None


def synthesize_depth_and_normal_maps(
    pil_img: Image.Image,
    mask: np.ndarray,
    out_depth_path: str | Path,
    out_normal_path: str | Path,
    *,
    out_relief_sheet_path: str | Path | None = None,
    bbox: tuple[int, int, int, int] | None = None,
    seg_mode: str = "",
    external_depth_path: str | Path | None = None,
    external_normal_path: str | Path | None = None,
    include_depth_panel: bool | None = None,
    px_per_mm: float | None = None,
    depth_backend: str = "auto",
    kind: str = "prop",
    facing_right: bool = True,
) -> dict[str, Any]:
    """Produce high-fidelity OpenGL Tangent-Space Normal (`*_normal.png`) & True-3D Depth/Height (`*_depth.png`) maps.

    **v2.7/v3.0 True-3D Depth + Normal Standard:**
    1. When a verified Nano Banana 3 OpenGL Normal Map exists WITHOUT an external NB3 Depth Map (and
       `depth_backend` is `"auto"` or `"integrated"`), automatically integrate the NB3 Normal Map via
       pure-NumPy Mirror-DCT Frankot-Chellappa Poisson integration (`depth_source = "integrated_from_nanobanana_normal"`).
    2. When an independent depth map is supplied (`external_depth_path`, NB3 `_depth_nb.*`, OR opt-in
       `depth_backend="local_onnx"` via `infer_local_monocular_depth`), cross-check it against the normal
       integration (`cross_check_independent_vs_integrated_depth`). Reliable pairs fuse via Screened Poisson
       (`lam=0.04`) and emit `occlusion_steps`; low-agreement pairs (`corr < 0.50`) or `outdoor_perspective` /
       `retexture` refs auto-downgrade `depth_is_independent = False` so QA never false-caps!
    3. Display the 3-panel relief sheet (`RGB | 3D DEPTH/HEIGHT | NB3 NORMAL`) by default whenever NB3 Normal or Depth exists.
    """
    rgb_full = np.asarray(pil_img.convert("RGB"), dtype=np.float32)
    h, w = rgb_full.shape[:2]
    fg = mask.astype(bool)
    if fg.shape != (h, w):
        fg = np.asarray(
            Image.fromarray((fg.astype(np.uint8) * 255)).resize((w, h), Image.Resampling.NEAREST)
        ) > 127

    if bbox is None:
        ys_m, xs_m = np.where(fg)
        if xs_m.size and ys_m.size:
            eff_bbox = (int(xs_m.min()), int(ys_m.min()), int(xs_m.max()) + 1, int(ys_m.max()) + 1)
        else:
            eff_bbox = (0, 0, w, h)
    else:
        eff_bbox = (int(bbox[0]), int(bbox[1]), int(bbox[2]), int(bbox[3]))

    dp = Path(out_depth_path)
    np_p = Path(out_normal_path)
    stem_base = dp.stem[:-6] if dp.stem.endswith("_depth") else dp.stem

    backend_norm = str(depth_backend or "auto").strip().lower()
    if backend_norm not in VALID_DEPTH_BACKENDS:
        backend_norm = "auto"
    c_kind = canonical_kind(kind)
    # Outdoor perspective & retexture assets keep independent depth advisory-only (NEVER false-capping!)
    depth_advisory_only = bool(seg_mode == "outdoor_perspective" or c_kind == "retexture")

    ext_d = (
        None
        if backend_norm == "integrated"
        else (Path(external_depth_path) if external_depth_path else _find_nanobanana_external_map(dp.parent, stem_base, "depth"))
    )
    ext_n = Path(external_normal_path) if external_normal_path else _find_nanobanana_external_map(np_p.parent, stem_base, "normal")

    depth_source = "local_fallback"
    depth_fusion_mode = "luminance_fallback"
    normal_source = "local_fallback"
    depth_reg_iou: float | None = None
    normal_reg_iou: float | None = None
    depth_u8: np.ndarray | None = None
    normal_rgb: np.ndarray | None = None
    height_px_arr: np.ndarray | None = None
    height_mm_arr: np.ndarray | None = None
    height_span_mm: float | None = None
    depth_reliability: str = "integrated"
    depth_is_independent: bool = False
    depth_normal_corr: float | None = None
    occlusion_steps: list[dict[str, Any]] = []
    relief_energy = 0.0

    # 1. Ingest & 1:1 register Nano Banana 3 Normal Map FIRST (primary 3D curvature & bevel authority)
    if ext_n is not None and ext_n.is_file():
        if seg_mode == "nanobanana_normal_mask":
            _, _, normal_rgb = extract_mask_from_nanobanana_normal(ext_n, (w, h))
            normal_reg_iou = 1.0
        else:
            normal_rgb, normal_reg_iou = register_external_map_to_ref_bbox(
                ext_n, (w, h), eff_bbox, fg, mode="normal"
            )
        normal_source = "nanobanana"

    # 2. Ingest & 1:1 register Nano Banana 3 Depth Map OR optional local ONNX monocular depth when requested
    if ext_d is not None and ext_d.is_file() and backend_norm in ("auto", "nanobanana"):
        depth_u8, depth_reg_iou = register_external_map_to_ref_bbox(
            ext_d, (w, h), eff_bbox, fg, mode="depth"
        )
        depth_source = "nanobanana"
        depth_fusion_mode = "nb3_depth_raw"
        depth_is_independent = not depth_advisory_only
        depth_reliability = "advisory_outdoor" if depth_advisory_only else "high"
    elif backend_norm == "local_onnx" or (backend_norm == "auto" and include_depth_panel is True and ext_d is None):
        onnx_res = infer_local_monocular_depth(pil_img, fg)
        if onnx_res.get("available") and onnx_res.get("depth_u8") is not None:
            depth_u8 = onnx_res["depth_u8"]
            depth_source = "local_onnx"
            depth_fusion_mode = "local_onnx_raw"
            depth_is_independent = not depth_advisory_only
            depth_reliability = "advisory_outdoor" if depth_advisory_only else "high"

    # 2b. v2.7/v3.0 Dual-Map Screened Poisson Fusion + Cross-Check (when BOTH NB3 Normal & Independent Depth exist!)
    if normal_rgb is not None and depth_u8 is not None and normal_source == "nanobanana" and depth_source in ("nanobanana", "local_onnx"):
        xchk = cross_check_independent_vs_integrated_depth(
            depth_u8,
            normal_rgb,
            fg,
            bbox=eff_bbox,
            lam=0.04,
            px_per_mm=px_per_mm,
            facing_right=facing_right,
        )
        depth_normal_corr = xchk.get("depth_normal_agreement_corr")
        occlusion_steps = list(xchk.get("occlusion_steps") or [])
        fused_blk = xchk["fused"]
        depth_u8 = fused_blk["depth_u8"]
        height_px_arr = fused_blk["height_px"]
        height_mm_arr = fused_blk["height_mm"]
        height_span_mm = fused_blk["height_span_mm"]
        if xchk.get("depth_is_independent"):
            depth_fusion_mode = "screened_poisson"
            depth_is_independent = not depth_advisory_only
            depth_reliability = "advisory_outdoor" if depth_advisory_only else str(xchk.get("depth_reliability") or "high")
        else:
            # Low agreement (< 0.50): keep clean normal-integrated height & disable hard depth gating!
            # Preserve explicit `--import-depth` provenance (`depth_source == "nanobanana"`) so legacy
            # Stage 0 contracts still report the imported source while `depth_is_independent=False`
            # & `depth_reliability="low"` prevent downstream QA from hard-gating on noisy/flat depth.
            if depth_source != "nanobanana":
                depth_source = "integrated_from_nanobanana_normal"
            depth_fusion_mode = "frankot_chellappa_mirror_dct"
            depth_is_independent = False
            depth_reliability = "low"

    # 2c. v2.7 Automatic Glare-Free Mirror-DCT Poisson Height Integration (when NB3 Normal exists without NB3 Depth!)
    elif normal_rgb is not None and depth_u8 is None and normal_source == "nanobanana":
        integ = integrate_opengl_normal_to_height(normal_rgb, fg, px_per_mm=px_per_mm)
        depth_u8 = integ["depth_u8"]
        height_px_arr = integ["height_px"]
        height_mm_arr = integ["height_mm"]
        height_span_mm = integ["height_span_mm"]
        depth_source = "integrated_from_nanobanana_normal"
        depth_fusion_mode = "frankot_chellappa_mirror_dct"
        depth_is_independent = False
        depth_reliability = "integrated"

    # 3. If Nano Banana Depth is present without separate Normal, derive OpenGL Normal from Nano Banana Depth
    if depth_u8 is not None and normal_rgb is None:
        normal_rgb, relief_energy = _derive_opengl_normal_from_depth(depth_u8, fg, strength=5.0)
        normal_source = "derived_from_nanobanana_depth"

    # 4. Flat-plane-safe offline fallback ONLY when NEITHER NB3 Normal NOR NB3 Depth was supplied
    if depth_u8 is None or normal_rgb is None:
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

        # Edge-capped silhouette bevel (NO puffy center-blob glow on flat machined receivers!)
        dt = _distance_transform_fg(fg_w)
        edge_r = max(4.0, min(ww, wh) * 0.028)
        bevel_rim = np.power(np.clip(dt / edge_r, 0.0, 1.0), 0.65)
        bevel_smooth = _box_blur_f32(bevel_rim, radius=max(1, min(ww, wh) // 240))

        # Multi-scale Shape-from-Shading local relief (bevels, rail lugs, receiver scallops, slots)
        fg_vals = gray[fg_w] if np.any(fg_w) else gray.ravel()
        lo_g = float(np.percentile(fg_vals, 5))
        hi_g = float(np.percentile(fg_vals, 95))
        gray_n = np.clip((gray - lo_g) / max(hi_g - lo_g, 0.08), 0.0, 1.0)
        fg_med = float(np.median(gray_n[fg_w])) if np.any(fg_w) else 0.5
        gray_filled = np.where(fg_w, gray_n, fg_med)
        med_blur = _box_blur_f32(gray_filled, radius=max(3, min(ww, wh) // 48))
        fine_blur = _box_blur_f32(gray_filled, radius=max(1, min(ww, wh) // 240))
        local_relief = np.clip(0.55 + 0.70 * (fine_blur - med_blur) + 0.30 * (med_blur - fg_med), 0.0, 1.0)

        depth_f = np.where(fg_w, 0.42 * bevel_smooth + 0.58 * local_relief, 0.0).astype(np.float32)
        if np.any(fg_w):
            d_lo = float(np.percentile(depth_f[fg_w], 2))
            d_hi = float(np.percentile(depth_f[fg_w], 99))
            depth_f = np.where(fg_w, np.clip((depth_f - d_lo) / max(d_hi - d_lo, 1e-4), 0.06, 1.0), 0.0)
        depth_u8_w = np.clip(depth_f * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)

        nrm_rgb_w, relief_energy = _derive_opengl_normal_from_depth(depth_u8_w, fg_w, strength=4.2)
        if depth_u8 is None:
            if (ww, wh) != (w, h):
                depth_u8 = np.asarray(Image.fromarray(depth_u8_w, mode="L").resize((w, h), Image.Resampling.BILINEAR), dtype=np.uint8)
            else:
                depth_u8 = depth_u8_w
        if normal_rgb is None:
            if (ww, wh) != (w, h):
                normal_rgb = np.asarray(Image.fromarray(nrm_rgb_w, mode="RGB").resize((w, h), Image.Resampling.BILINEAR), dtype=np.uint8)
            else:
                normal_rgb = nrm_rgb_w

    if height_px_arr is None and depth_u8 is not None:
        height_px_arr = depth_u8.astype(np.float32)

    if relief_energy <= 0.0 and depth_u8 is not None and np.any(fg):
        _, relief_energy = _derive_opengl_normal_from_depth(depth_u8, fg, strength=4.2)

    depth_im = Image.fromarray(depth_u8, mode="L")
    normal_im = Image.fromarray(normal_rgb, mode="RGB")

    dp.parent.mkdir(parents=True, exist_ok=True)
    np_p.parent.mkdir(parents=True, exist_ok=True)
    depth_im.save(dp, format="PNG")
    normal_im.save(np_p, format="PNG")

    # v2.7: Default to 3-panel (RGB | 3D HEIGHT/DEPTH | NORMAL) whenever NB3 Normal or NB3 Depth exists!
    show_depth = (
        bool(include_depth_panel)
        if include_depth_panel is not None
        else (depth_source in ("nanobanana", "integrated_from_nanobanana_normal") or normal_source == "nanobanana")
    )

    sheet_str: str | None = None
    if out_relief_sheet_path is not None:
        sp = Path(out_relief_sheet_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        n_tag = "NANO BANANA 3" if normal_source == "nanobanana" else ("FROM NB DEPTH" if normal_source == "derived_from_nanobanana_depth" else "LOCAL FALLBACK")
        if depth_source == "nanobanana" and depth_fusion_mode == "screened_poisson":
            d_tag = "SCREENED POISSON FUSED (NB3 DEPTH+NORMAL)"
        elif depth_source == "local_onnx" and depth_fusion_mode == "screened_poisson":
            d_tag = "SCREENED POISSON FUSED (LOCAL ONNX+NORMAL)"
        elif depth_source == "local_onnx":
            d_tag = "LOCAL ONNX MONOCULAR DEPTH"
        elif depth_source == "nanobanana":
            d_tag = "NANO BANANA 3 DEPTH"
        elif depth_source == "integrated_from_nanobanana_normal":
            d_tag = "POISSON HEIGHT (FROM NB3 NORMAL)"
        else:
            d_tag = "LOCAL FALLBACK"
        panels = [("1. REFERENCE RGB (COUNT & PROPORTION AUTHORITY)", pil_img.convert("RGB"))]
        if show_depth:
            panels.append((f"2. 3D HEIGHT / DEPTH ({d_tag})", depth_im.convert("RGB")))
            panels.append((f"3. TANGENT-SPACE NORMAL ({n_tag})", normal_im))
        else:
            panels.append((f"2. TANGENT-SPACE NORMAL ({n_tag} — 3D FORM/BEVELS)", normal_im))

        tw = 620 if len(panels) == 2 else 440
        th = max(200, min(500, int(round(tw * (h / max(w, 1))))))
        gap = 12
        hdr_h = 50
        lbl_h = 26
        pad = 14
        cw = pad * 2 + tw * len(panels) + gap * (len(panels) - 1)
        ch = hdr_h + pad * 2 + lbl_h + th
        canvas = Image.new("RGB", (cw, ch), (14, 19, 30))
        draw = ImageDraw.Draw(canvas)
        f_hdr = _load_font(15)
        f_lbl = _load_font(12)
        draw.rectangle([0, 0, cw, hdr_h], fill=(24, 33, 49))
        best_iou = normal_reg_iou if normal_reg_iou is not None else depth_reg_iou
        iou_tag = f" | reg_iou={best_iou:.3f}" if best_iou is not None else ""
        span_tag = f" | relief={height_span_mm:.1f}mm" if height_span_mm is not None else ""
        hdr_line = (
            f"STAGE 0 3D RELIEF ANALYSIS | NORMAL: {n_tag}{iou_tag}{span_tag} | mode={seg_mode or 'auto'}"
            + (f" | DEPTH: {d_tag}" if show_depth else " | DEPTH: OFF")
        )
        draw.text((pad, 14), hdr_line, fill=(241, 245, 249), font=f_hdr)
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
        "depth_source": depth_source,
        "depth_fusion_mode": depth_fusion_mode,
        "depth_reliability": depth_reliability,
        "depth_is_independent": bool(depth_is_independent),
        "depth_normal_agreement_corr": depth_normal_corr,
        "occlusion_steps": occlusion_steps,
        "normal_source": normal_source,
        "depth_reg_iou": depth_reg_iou,
        "normal_reg_iou": normal_reg_iou,
        "show_depth_panel": show_depth,
        "relief_gradient_mean": round(relief_energy, 5),
        "height_span_mm": height_span_mm,
        "depth_array": depth_u8,
        "height_px_array": height_px_arr,
        "height_mm_array": height_mm_arr,
        "normal_array": normal_rgb,
    }


def _infer_horizontal_facing_right(mask: np.ndarray, bbox: tuple[int, int, int, int], *, stem: str = "") -> bool:
    """Determine whether a side-profile weapon/vehicle faces RIGHT (+X) or LEFT (-X)."""
    # Explicit side-view naming convention (e.g. `04_ortho_side_left` = left side shown -> muzzle LEFT)
    sl = stem.lower()
    is_detail = any(tok in sl for tok in ("closeup", "detail", "field_strip", "macro", "bcg"))
    if not is_detail:
        has_left = any(tok in sl for tok in ("_left", "side_left", "hero_left", "photo_left", "profile_left"))
        has_right = any(tok in sl for tok in ("_right", "side_right", "hero_right", "photo_right", "profile_right"))
        if has_left and not has_right:
            return False
        if has_right and not has_left:
            return True

    x0, y0, x1, y1 = bbox
    sub = mask[y0:y1, x0:x1]
    bh, bw = sub.shape
    if bw < 8 or bh < 8:
        return True
    # Compare outer 16% strips in lower-mid to lower zone (stock/buttplate has far more lower mass than a barrel/muzzle tip!)
    s_w = max(2, int(round(bw * 0.16)))
    left_strip = sub[:, :s_w]
    right_strip = sub[:, -s_w:]
    ly = np.where(left_strip)[0]
    ry = np.where(right_strip)[0]
    l_span = int(ly.max() - ly.min() + 1) if ly.size else 0
    r_span = int(ry.max() - ry.min() + 1) if ry.size else 0
    l_low = float(left_strip[int(bh * 0.45) :, :].mean())
    r_low = float(right_strip[int(bh * 0.45) :, :].mean())
    if abs(l_low - r_low) >= 0.04:
        return l_low > r_low
    if abs(l_span - r_span) >= max(4, int(bh * 0.08)):
        return l_span >= r_span
    return float(left_strip.mean()) >= float(right_strip.mean())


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
    rear_upper_fill = float(sub[int(bh * 0.24) : max(1, int(bh * 0.58)), : max(1, int(bw * 0.22))].mean())
    rear_bottom_fill = float(sub[int(bh * 0.76) :, : max(1, int(bw * 0.18))].mean())
    foregrip_fill = float(
        sub[int(bh * 0.48) : max(1, int(bh * 0.82)), int(bw * 0.69) : max(int(bw * 0.70), int(bw * 0.88))].mean()
    )
    muzzle_fill = float(
        sub[int(bh * 0.15) : max(1, int(bh * 0.55)), int(bw * 0.86) : bw].mean()
    )
    has_stock = bool(
        (aspect >= 2.05 and rear_fill >= 0.12)
        or (aspect >= 1.72 and rear_upper_fill >= 0.18 and rear_bottom_fill < 0.06)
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
        "has_rear_stock": has_stock,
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
    include_depth_panel: bool = False,
    normal_source: str = "",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Crop individual per-part RGB + Normal (+ optional Depth) inspection cards with 3D surface-form forensics."""
    c_kind = canonical_kind(kind)
    zones = CATEGORY_FEATURE_ZONES.get(c_kind, CATEGORY_FEATURE_ZONES["prop"])
    w, h = pil_img.size
    x0, y0, x1, y1 = bbox
    bw = max(1, x1 - x0)
    bh = max(1, y1 - y0)

    facing_right = _infer_horizontal_facing_right(mask, bbox, stem=stem) if c_kind in ("weapon", "vehicle", "organic") else True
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
        sub_nrm = normal_rgb[cy0:cy1, cx0:cx1]
        nrm_geo = analyze_part_normal_geometry(sub_nrm, sub_mask)

        card_path_str: str | None = None
        if present:
            crop_box = (cx0, cy0, cx1, cy1)
            c_rgb = rgb_im.crop(crop_box)
            c_dep = depth_im.crop(crop_box)
            c_nrm = normal_im.crop(crop_box)
            n_src_lbl = "NB3 NORMAL" if normal_source == "nanobanana" else "NORMAL ZOOM"
            panels = [("RGB ZOOM (VERIFY COUNTS)", c_rgb)]
            if include_depth_panel:
                panels.append(("DEPTH ZOOM (RELATIVE ONLY)", c_dep))
            panels.append((f"{n_src_lbl} (3D FORM/BEVELS)", c_nrm))

            tw = 420 if len(panels) == 2 else 300
            th = max(160, min(360, int(round(tw * (c_rgb.height / max(c_rgb.width, 1))))))
            gap = 8
            hdr_h = 46
            lbl_h = 22
            pad_c = 10
            cw = pad_c * 2 + tw * len(panels) + gap * (len(panels) - 1)
            ch = hdr_h + pad_c * 2 + lbl_h + th
            card = Image.new("RGB", (cw, ch), (15, 20, 30))
            dc = ImageDraw.Draw(card)
            f_h = _load_font(14)
            f_s = _load_font(11)
            dc.rectangle([0, 0, cw, hdr_h], fill=(24, 33, 49))
            ub = nrm_geo.get("upper_bevel_deg")
            lb = nrm_geo.get("lower_bevel_deg")
            bevel_tag = (
                f" | bev={('+' + str(ub) if ub is not None else 'n/a')}/{lb if lb is not None else 'n/a'}deg"
                if (ub is not None or lb is not None)
                else ""
            )
            dc.text((pad_c, 6), f"FEATURE: {label} ({part_id}) | FORM: {nrm_geo['surface_form']}{bevel_tag}", fill=(241, 245, 249), font=f_h)
            dc.text(
                (pad_c, 26),
                f"bbox=({cx0},{cy0},{cx1},{cy1}) [{cx1-cx0}x{cy1-cy0}px] | flat={nrm_geo['flatness_frac']*100:.0f}% | crv={nrm_geo.get('curved_area_pct', 0):.0f}% | cylH={nrm_geo['cyl_horiz_corr']:+.2f} | cylV={nrm_geo['cyl_vert_corr']:+.2f} | hex={part_hex}",
                fill=(148, 163, 184),
                font=f_s,
            )
            for idx, (plbl, pim) in enumerate(panels):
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
            "normal_geometry": nrm_geo,
            "card_path": card_path_str,
        })

    return part_cards, sig


def _is_closeup_or_detail_ref_name(filename: str) -> bool:
    """True strictly for close-up / macro / detail / internal crops (NEVER promoted to canonical_studio)."""
    sl = filename.lower()
    return any(tok in sl for tok in ("closeup", "close_up", "detail", "field_strip", "macro", "bcg", "internal"))


def _is_oblique_angle_ref_name(filename: str) -> bool:
    """True for 3/4 or oblique perspective full-subject hero angles."""
    sl = filename.lower()
    return any(tok in sl for tok in ("quarter", "_3q"))


def _is_detail_or_oblique_ref_name(filename: str) -> bool:
    return _is_closeup_or_detail_ref_name(filename) or _is_oblique_angle_ref_name(filename)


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

    # Determine whether ANY non-closeup, non-oblique clean full-profile studio view exists.
    # If none exist (e.g., a sole clean studio hero 3/4 photo like `ref_hero_3q.jpg`), promote full-subject
    # clean studio `_3q`/`quarter` views to `canonical_studio` — NEVER promoting closeups/macros/details!
    has_non_oblique_clean_profile = any(
        str(r.get("segmentation_mode") or "") in ("alpha", "studio_backdrop", "nanobanana_normal_mask")
        and not _is_detail_or_oblique_ref_name(Path(str(r.get("source") or "")).name)
        for r in ref_results
    )

    # Compute median studio aspect ONLY across full-profile studio views (exclude closeups/details!)
    studio_aspects = [
        float(r["subject_aspect_w_over_h"])
        for r in ref_results
        if r.get("subject_aspect_w_over_h") is not None
        and str(r.get("segmentation_mode") or "") in ("alpha", "studio_backdrop", "nanobanana_normal_mask")
        and not _is_closeup_or_detail_ref_name(Path(str(r.get("source") or "")).name)
        and (not _is_oblique_angle_ref_name(Path(str(r.get("source") or "")).name) or not has_non_oblique_clean_profile)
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
        is_closeup = _is_closeup_or_detail_ref_name(src_name)
        is_oblique = _is_oblique_angle_ref_name(src_name)
        is_clean_seg = seg_mode in ("alpha", "studio_backdrop", "nanobanana_normal_mask")
        is_detail = is_closeup or (is_oblique and has_non_oblique_clean_profile)

        if is_closeup:
            role = "oblique_detail"
        elif is_oblique and has_non_oblique_clean_profile:
            role = "oblique_detail"
        elif seg_mode == "outdoor_perspective":
            role = "hero_perspective"
        elif is_clean_seg:
            if med_aspect is not None and aspect is not None and abs(float(aspect) - med_aspect) / max(med_aspect, 0.1) > 0.28:
                role = "alternate_variant"
            else:
                role = "canonical_studio"
        else:
            role = "hero_perspective"

        # Only compare full-silhouette attachments/offsets across clean-segmented non-closeup profile views!
        if not is_detail and is_clean_seg:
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

        if role == "canonical_studio":
            canonical_refs.append(src_name)
        else:
            variant_refs.append(src_name)

        item["suggested_role"] = role
        per_ref_roles[src_name] = {
            "role": role,
            "segmentation_mode": seg_mode,
            "aspect_w_over_h": aspect,
            "has_top_optic": bool(sig.get("has_top_optic", False)) if (not is_detail and is_clean_seg) else False,
            "optic_x_norm": sig.get("optic_x_norm") if (not is_detail and is_clean_seg) else None,
            "has_rear_stock": bool(sig.get("has_rear_stock", False)) if (not is_detail and is_clean_seg) else False,
            "has_foregrip": bool(sig.get("has_foregrip", False)) if (not is_detail and is_clean_seg) else False,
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

    # Universal Cross-Reference Variant Option Matrix (ALL 3D categories — buildings, vehicles, props, weapons, UGC!)
    clean_profile_refs = [
        item for item in ref_results
        if not _is_closeup_or_detail_ref_name(Path(str(item.get("source") or "")).name)
        and (not _is_oblique_angle_ref_name(Path(str(item.get("source") or "")).name) or not has_non_oblique_clean_profile)
        and str(item.get("segmentation_mode") or "") in ("alpha", "studio_backdrop", "nanobanana_normal_mask")
        and (item.get("part_breakdown") or [])
    ]
    part_obs: dict[str, dict[str, dict[str, Any]]] = {}
    for item in clean_profile_refs:
        rname = Path(str(item.get("source") or "ref")).name
        for pb in item.get("part_breakdown") or []:
            pid = str(pb.get("part_id") or "")
            if not pid:
                continue
            bn = pb.get("bbox_norm") or [0.0, 0.0, 0.0, 0.0]
            bw_n = max(1e-4, float(bn[2]) - float(bn[0]))
            bh_n = max(1e-4, float(bn[3]) - float(bn[1]))
            ng = pb.get("normal_geometry") or {}
            part_obs.setdefault(pid, {})[rname] = {
                "present": bool(pb.get("present")),
                "bbox_norm": [round(float(v), 3) for v in bn],
                "zone_aspect": round(bw_n / bh_n, 3) if pb.get("present") else None,
                "surface_form": str(ng.get("surface_form") or "unknown") if pb.get("present") else None,
                "upper_bevel_deg": ng.get("upper_bevel_deg") if pb.get("present") else None,
                "lower_bevel_deg": ng.get("lower_bevel_deg") if pb.get("present") else None,
            }

    invariant_core_zones: list[str] = []
    varying_slots: dict[str, dict[str, Any]] = {}
    for pid, obs_map in part_obs.items():
        present_in = [rn for rn, o in obs_map.items() if o["present"]]
        absent_in = [rn for rn, o in obs_map.items() if not o["present"]]
        aspects_p = [float(o["zone_aspect"]) for o in obs_map.values() if o["present"] and o["zone_aspect"] is not None]
        forms_p = sorted({str(o["surface_form"]) for o in obs_map.values() if o["present"] and o["surface_form"] and o["surface_form"] != "unknown"})
        aspect_spread = ((max(aspects_p) - min(aspects_p)) / max(min(aspects_p), 0.05)) if len(aspects_p) >= 2 else 0.0

        is_optional = bool(present_in and absent_in)
        is_variant_shape = bool(len(aspects_p) >= 2 and aspect_spread > 0.28) or (len(forms_p) >= 2)
        if is_optional or is_variant_shape:
            reason_bits = []
            if is_optional:
                reason_bits.append(f"present in {present_in} vs absent in {absent_in}")
            if aspect_spread > 0.28:
                reason_bits.append(f"proportion spread {aspect_spread * 100:.0f}% across refs ({min(aspects_p):.2f}..{max(aspects_p):.2f})")
            if len(forms_p) >= 2:
                reason_bits.append(f"distinct 3D forms {forms_p}")
            varying_slots[pid] = {
                "status": "optional_attachment" if is_optional else "variant_option",
                "present_in": present_in,
                "absent_in": absent_in,
                "aspect_spread_frac": round(aspect_spread, 3),
                "forms_observed": forms_p,
                "per_ref": obs_map,
                "recommendation": (
                    f"Create distinct selectable modular option(s) for `{pid}` ({'; '.join(reason_bits)}) "
                    "and bind each reference via `loadout_parts` / `part_offsets` in `asset_spec.json` — "
                    "NEVER average or squish one geometry to fit mismatched variants!"
                ),
            }
            if is_variant_shape and not is_optional:
                detected_diffs.append(
                    f"Slot `{pid}` shows distinct variant geometry across references ({'; '.join(reason_bits)}) — "
                    "keep separate selectable modular options and map per-reference `loadout_parts`!"
                )
        elif present_in:
            invariant_core_zones.append(pid)

    return {
        "count": len(ref_results),
        "canonical_refs": canonical_refs,
        "variant_refs": variant_refs,
        "detected_differences": detected_diffs,
        "per_ref_roles": per_ref_roles,
        "variant_option_matrix": {
            "clean_profile_refs_analyzed": len(clean_profile_refs),
            "invariant_core_zones": invariant_core_zones,
            "varying_slots": varying_slots,
        },
    }


def _extract_interaction_outputs(raw: dict[str, Any]) -> tuple[str, bytes | None]:
    """Extract `(text, image_bytes)` from a Gemini Interactions API response (or legacy candidates fallback)."""
    text_chunks: list[str] = []
    img_bytes: bytes | None = None
    for step in raw.get("steps") or []:
        if step.get("type") != "model_output":
            continue
        for blk in step.get("content") or []:
            btype = blk.get("type")
            if btype == "text" and blk.get("text"):
                text_chunks.append(str(blk["text"]))
            elif btype == "image" and blk.get("data") and img_bytes is None:
                try:
                    img_bytes = base64.b64decode(blk["data"])
                except Exception:
                    pass
    if not text_chunks and img_bytes is None:
        # Fallback if a proxy returns legacy candidates schema
        for cand in raw.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                if part.get("text"):
                    text_chunks.append(str(part["text"]))
                inline = part.get("inlineData") or part.get("inline_data")
                if inline and inline.get("data") and img_bytes is None:
                    try:
                        img_bytes = base64.b64decode(inline["data"])
                    except Exception:
                        pass
    return "\n".join(text_chunks).strip(), img_bytes


def _call_gemini_interactions(
    api_key: str,
    *,
    model: str,
    input_blocks: list[dict[str, Any]],
    response_format: dict[str, Any] | None = None,
    timeout: int = 90,
) -> tuple[str, bytes | None]:
    """Call Google's GA Gemini Interactions API (`POST /v1/interactions`) cleanly without deprecated SDKs."""
    payload: dict[str, Any] = {
        "model": model,
        "input": input_blocks,
        "store": False,
    }
    if response_format is not None:
        payload["response_format"] = response_format
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        GEMINI_INTERACTIONS_ENDPOINT,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
            "Api-Revision": GEMINI_API_REVISION,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    return _extract_interaction_outputs(raw)


def _image_file_to_data_url(path: Path) -> tuple[str, str]:
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return mime, f"data:{mime};base64,{b64}"


def generate_nanobanana_depth_and_normal_maps_api(
    ref_files: list[Path],
    relief_dir: Path,
    *,
    kind: str = "prop",
    subject_title: str = "",
    image_model: str = DEFAULT_NANOBANANA_IMAGE_MODEL,
    generate_normal: bool = True,
    generate_depth: bool = False,
    max_refs: int = 6,
) -> dict[str, Any]:
    """Call Nano Banana 3 (`gemini-3-pro-image` / `gemini-nano-banana-2.1`) via Interactions API for Normal (+ opt-in Depth) maps.

    **Normal-Map-First Default (Empirically Verified via A/B Test):**
    Generates OpenGL Tangent-Space Normal Maps by default (`generate_normal=True, generate_depth=False`),
    which achieved 7/7 (100%) 3D curvature/bevel/roundness accuracy AND unlocks background-free segmentation on
    outdoor photos — while skipping Depth Maps by default (which scored 1/7 on curvature and introduced a false
    62-level L->R depth ramp while doubling API quota & 503 capacity failures). Pass `generate_depth=True`
    (`--include-depth`) only when opt-in relative depth maps are explicitly needed.
    """
    relief_dir.mkdir(parents=True, exist_ok=True)
    nb_dir = relief_dir.parent / "nanobanana"
    nb_dir.mkdir(parents=True, exist_ok=True)

    prompts_manifest: dict[str, dict[str, Any]] = {}
    for rf in ref_files[:max_refs]:
        prompts_manifest[rf.stem] = {
            "source": str(rf.resolve()),
            "recommended_mode": "normal_only_sequential",
            "normal_out": str((relief_dir / f"{rf.stem}_normal_nb.png").resolve()),
            "normal_prompt": build_nanobanana_normal_prompt(rf, kind=kind, subject_title=subject_title),
            "depth_opt_in_only": True,
            "depth_out": str((relief_dir / f"{rf.stem}_depth_nb.png").resolve()),
            "depth_prompt": build_nanobanana_depth_prompt(rf, kind=kind, subject_title=subject_title),
        }
    prompts_json = nb_dir / "nanobanana_prompts.json"
    prompts_json.write_text(json.dumps(prompts_manifest, indent=2), encoding="utf-8")

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if not api_key:
        return {
            "enabled": True,
            "available": False,
            "image_model": image_model,
            "generate_normal": bool(generate_normal),
            "generate_depth": bool(generate_depth),
            "prompts_manifest": str(prompts_json.resolve()),
            "generated_depth": {},
            "generated_normal": {},
            "reason": (
                "GEMINI_API_KEY / GOOGLE_API_KEY not set — wrote Normal-Map-First Nano Banana 3 prompts to "
                f"`{prompts_json.name}`. Invoke Antigravity's `image-generator` SEQUENTIALLY (1 ref at a time) "
                "using `normal_prompt` and import via `--import-normal STEM=PATH` (or export `GEMINI_API_KEY`)."
            ),
        }

    generated_depth: dict[str, str] = {}
    generated_normal: dict[str, str] = {}
    errors: dict[str, str] = {}

    for rf in ref_files[:max_refs]:
        info = prompts_manifest[rf.stem]
        depth_dst = Path(info["depth_out"])
        normal_dst = Path(info["normal_out"])
        mime, data_url = _image_file_to_data_url(rf)

        if generate_normal:
            if not normal_dst.is_file():
                try:
                    _txt, n_bytes = _call_gemini_interactions(
                        api_key,
                        model=image_model,
                        input_blocks=[
                            {"type": "text", "text": info["normal_prompt"]},
                            {"type": "image", "image_url": data_url, "mime_type": mime},
                        ],
                        response_format={"type": "image", "image_size": "2K"},
                        timeout=90,
                    )
                    if n_bytes:
                        normal_dst.write_bytes(n_bytes)
                        generated_normal[rf.stem] = str(normal_dst.resolve())
                except Exception as exc:
                    errors[f"{rf.stem}_normal"] = str(exc)
            else:
                generated_normal[rf.stem] = str(normal_dst.resolve())

        if generate_depth:
            if not depth_dst.is_file():
                try:
                    _txt, d_bytes = _call_gemini_interactions(
                        api_key,
                        model=image_model,
                        input_blocks=[
                            {"type": "text", "text": info["depth_prompt"]},
                            {"type": "image", "image_url": data_url, "mime_type": mime},
                        ],
                        response_format={"type": "image", "image_size": "2K"},
                        timeout=90,
                    )
                    if d_bytes:
                        depth_dst.write_bytes(d_bytes)
                        generated_depth[rf.stem] = str(depth_dst.resolve())
                except Exception as exc:
                    errors[f"{rf.stem}_depth"] = str(exc)
            else:
                generated_depth[rf.stem] = str(depth_dst.resolve())

    return {
        "enabled": True,
        "available": True,
        "image_model": image_model,
        "generate_normal": bool(generate_normal),
        "generate_depth": bool(generate_depth),
        "prompts_manifest": str(prompts_json.resolve()),
        "generated_depth": generated_depth,
        "generated_normal": generated_normal,
        "errors": errors,
    }


def enrich_references_with_nanobanana(
    asset_dir: str | Path,
    ref_results: list[dict[str, Any]],
    *,
    kind: str = "prop",
    prompt: str = "",
    vision_model: str = DEFAULT_GEMINI_VISION_MODEL,
    image_model: str = DEFAULT_NANOBANANA_IMAGE_MODEL,
    generate_turnaround: bool = False,
) -> dict[str, Any]:
    """Optional Gemini 4 + Nano Banana 3 reference enrichment via GA Interactions API (`/v1/interactions`)."""
    ad = Path(asset_dir).resolve()
    out_dir = ad / "references" / "nanobanana"
    out_dir.mkdir(parents=True, exist_ok=True)
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if not api_key:
        return {
            "enabled": True,
            "available": False,
            "vision_model": vision_model,
            "image_model": image_model,
            "reason": "GEMINI_API_KEY / GOOGLE_API_KEY not set — skipped remote Gemini/Nano Banana API call (use Antigravity built-in `image-generator` + `--import-depth`/`--import-normal`, or export `GEMINI_API_KEY`).",
        }
    if not ref_results:
        return {"enabled": True, "available": False, "reason": "No reference images staged."}

    input_blocks: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": (
                f"You are a senior 3D CAD & hard-surface reference forensics engineer analyzing `{kind}` references "
                f"for: {prompt or ad.name}.\n"
                "Analyze EVERY reference photo individually and return strict JSON with keys:\n"
                '  "invariant_core": description of shared core geometry & proportions across all photos,\n'
                '  "parts": list of {"name", "shape_profile", "bevels_chamfers", "surface_material", "present_in_refs", "notes"},\n'
                '  "cross_ref_differences": list of attachment/stock/optic/position offset differences between photos.\n'
                "Be concrete on cross-sections (octagonal, superellipse, fluted cylinder, 45-deg cutback), "
                "fastener/slot counts, and relative rail offsets."
            ),
        }
    ]
    for item in ref_results[:4]:
        src_p = Path(str(item.get("source") or ""))
        if not src_p.is_file():
            continue
        mime, data_url = _image_file_to_data_url(src_p)
        input_blocks.append({"type": "text", "text": f"Reference file: {src_p.name}"})
        input_blocks.append({"type": "image", "image_url": data_url, "mime_type": mime})

    result: dict[str, Any] = {
        "enabled": True,
        "available": True,
        "vision_model": vision_model,
        "image_model": image_model,
        "analysis": None,
        "synthesized_turnaround_path": None,
    }

    try:
        txt, _ = _call_gemini_interactions(
            api_key,
            model=vision_model,
            input_blocks=input_blocks,
            response_format={"type": "text", "mime_type": "application/json"},
            timeout=60,
        )
        if txt:
            parsed = json.loads(txt)
            result["analysis"] = parsed
            (out_dir / "nanobanana_part_analysis.json").write_text(json.dumps(parsed, indent=2), encoding="utf-8")
    except Exception as exc:
        result["vision_error"] = str(exc)

    if generate_turnaround and ref_results:
        hero_src = Path(str(ref_results[0].get("source") or ""))
        if hero_src.is_file():
            mime, data_url = _image_file_to_data_url(hero_src)
            try:
                _, img_bytes = _call_gemini_interactions(
                    api_key,
                    model=image_model,
                    input_blocks=[
                        {
                            "type": "text",
                            "text": (
                                f"Generate a clean neutral-gray studio technical orthographic turnaround sheet "
                                f"(left side, right side, top, front) of this exact {kind} ({prompt or ad.name}) "
                                "on a solid flat white background with crisp silhouette and accurate mechanical details."
                            ),
                        },
                        {"type": "image", "image_url": data_url, "mime_type": mime},
                    ],
                    response_format={"type": "image", "image_size": "2K"},
                    timeout=90,
                )
                if img_bytes:
                    out_img = out_dir / "nanobanana_turnaround.png"
                    out_img.write_bytes(img_bytes)
                    result["synthesized_turnaround_path"] = str(out_img.resolve())
            except Exception as exc:
                result["image_error"] = str(exc)

    return result


SYNTH_REF_EXIT_ACTION_REQUIRED = 3


class ReferenceGateError(RuntimeError):
    """Raised by `build_asset_brief` when zero verified references exist and `require_references=True`."""


def discover_reference_image_files(asset_dir: str | Path) -> list[Path]:
    """Return sorted verified visual reference image files in `references/` and `references/real_photos/`."""
    ad = Path(asset_dir).resolve()
    ref_dir = ad / "references"
    if not ref_dir.is_dir():
        return []
    found: list[Path] = []
    seen: set[str] = set()
    for scan_dir in (ref_dir, ref_dir / "real_photos"):
        if not scan_dir.is_dir():
            continue
        for rf in sorted(scan_dir.iterdir()):
            if not rf.is_file() or rf.suffix.lower() not in IMAGE_EXTS:
                continue
            if rf.stem.startswith(_GENERATED_REF_PREFIXES) or rf.stem.endswith("_mask"):
                continue
            key = os.path.normcase(str(rf.resolve()))
            if key not in seen:
                seen.add(key)
                found.append(rf)
    return found


def _call_gemini_interactions_with_backoff(
    api_key: str,
    *,
    model: str,
    input_blocks: list[dict[str, Any]],
    response_format: dict[str, Any] | None = None,
    timeout: int = 90,
    max_retries: int = 3,
    base_delay: float = 1.5,
) -> tuple[str, bytes | None]:
    """Invoke `_call_gemini_interactions` with exponential backoff on HTTP 429/503 transient capacity errors."""
    last_exc: Exception | None = None
    for attempt in range(max(1, int(max_retries))):
        try:
            return _call_gemini_interactions(
                api_key,
                model=model,
                input_blocks=input_blocks,
                response_format=response_format,
                timeout=timeout,
            )
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code in (429, 503) and attempt + 1 < max_retries:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
        except Exception as exc:
            last_exc = exc
            if ("503" in str(exc) or "UNAVAILABLE" in str(exc).upper()) and attempt + 1 < max_retries:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    if last_exc is not None:
        raise last_exc
    return "", None


def _build_nb3_synth_prompt(
    subject: str,
    *,
    kind: str,
    view: str,
    style: str = "photorealistic_studio",
    part_name: str | None = None,
) -> str:
    """Build deterministic, zero-glare, 1:1 geometry-ready Nano Banana 3 synthesis prompt."""
    c_kind = canonical_kind(kind)
    v_low = str(view or "hero").strip().lower()
    if part_name:
        clean_part = str(part_name).replace("_", " ").strip()
        return (
            f"Photorealistic 1:1 macro architectural/product reference card of the {clean_part} from {subject} ({c_kind}). "
            "Shot on a calibrated 100mm macro telephoto lens on a clean seamless neutral #EAECEF studio sweep with soft even "
            "diffused lighting (zero harsh specular glare, zero lens distortion, zero text/watermarks). "
            "Crystal-clear visible mechanical joinery, bevels, fasteners, seam tolerances, material grain, and true proportions."
        )
    if c_kind == "building" or str(kind).lower() in ("building", "arch", "interior"):
        if v_low in ("ortho", "elevation", "ortho_elevation", "side_profile", "front_elevation"):
            return (
                f"Crisp architectural elevation / bay-module reference photograph of {subject}. "
                "Orthographic-telephoto framing (85mm, strictly vertical verticals, zero fisheye, level horizon), "
                "even overcast/interior architectural daylight showing mullions, sill-to-mullion seating, ceiling beams, "
                "balustrades, floor joints, and true real-world proportions. Zero watermarks, zero text."
            )
        if v_low in ("macro", "joinery", "macro_detail"):
            return (
                f"Close-up architectural joinery & detail macro reference photograph of {subject}. "
                "90mm macro lens showing authentic craftsmanship at material junctions: flush floor-ring transitions, "
                "centered saddle-neck balustrade post caps, mitered mullion plinths, and finely crafted interior hardware. "
                "Soft natural lighting, razor-sharp focus, zero text/watermarks."
            )
        return (
            f"Editorial architectural photography hero view ({v_low}) of {subject}. "
            "Shot on a 28mm tilt-shift architectural lens with strictly level horizon and vertical lines, "
            "balanced natural + warm interior lighting, zero fisheye distortion, crisp authentic materials and furniture proportions. "
            "Zero people blocking hero furniture, zero text or watermarks."
        )
    view_desc_map = {
        "hero": "clean 3/4 front-hero view",
        "front_3q": "clean 3/4 front view",
        "ortho": "true orthographic side elevation profile",
        "side_profile": "true orthographic side elevation profile",
        "rear_3q": "clean 3/4 rear view showing back/underside details",
        "macro": "close-up macro view of primary mechanical joints, fasteners, bevels and surface grain",
        "macro_detail": "close-up macro view of primary mechanical joints, fasteners, bevels and surface grain",
        "joinery": "close-up macro view of seam joinery, hardware interfaces and mounting collars",
    }
    v_desc = view_desc_map.get(v_low, f"clean {v_low.replace('_', ' ')} view")
    style_desc = (
        "seamless neutral #EAECEF studio sweep with calibrated 90mm telephoto lens and soft even diffused key+fill lighting"
        if style != "architectural_editorial"
        else "clean editorial daylight environment with calibrated 50mm lens and level horizon"
    )
    return (
        f"Photorealistic studio 3D modeling reference photograph ({v_desc}) of {subject} ({c_kind}). "
        f"Shot on a {style_desc} — zero harsh glare, zero dramatic silhouette-obscuring shadows, zero cropping of the subject. "
        "Every bevel, chamfer, seam, curve, fastener, and material texture must be razor-sharp and unambiguous. "
        "Zero text labels, zero borders, zero watermarks."
    )


def synthesize_nanobanana_reference_sheet(
    asset_dir: str | Path,
    *,
    prompt: str = "",
    kind: str = "prop",
    views: list[str] | tuple[str, ...] | None = None,
    parts: list[str] | tuple[str, ...] | None = None,
    style: str = "photorealistic_studio",
    image_model: str = DEFAULT_NANOBANANA_IMAGE_MODEL,
    auto_analyze: bool = True,
    use_nanobanana: bool = True,
    api_caller: Any = None,
) -> dict[str, Any]:
    """Synthesize multi-angle studio/architectural & per-part macro references via Nano Banana 3.

    - When `GEMINI_API_KEY` (or `GOOGLE_API_KEY` or `api_caller`) is available and Nano Banana 3
      succeeds, writes crisp 2K PNGs into `<asset_dir>/references/`, registers them in
      `asset_spec.json["references"]` & `part_references` + `references/reference_dossier.json`,
      and (when `auto_analyze=True`) chains `analyze_references_dir`.
    - When offline, missing `GEMINI_API_KEY`, or encountering persistent 503 capacity errors,
      writes structured `<asset_dir>/references/nanobanana_prompts.json` (and legacy alias
      `references/nb3_synth_manifest.json`) with exact ready-to-run prompts + target output paths
      and returns `status="action_required"`, `exit_code=3` (`SYNTH_REF_EXIT_ACTION_REQUIRED`) —
      NEVER silently skipping references!
    """
    from .references import analyze_reference_image, sync_references_into_spec

    ad = Path(asset_dir).resolve()
    ref_dir = ad / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)

    spec_path = ad / "asset_spec.json"
    spec: dict[str, Any] = {}
    if spec_path.is_file():
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
        except Exception:
            spec = {}

    resolved_kind = str(kind or spec.get("kind") or "prop").strip().lower()
    c_kind = canonical_kind(resolved_kind)
    resolved_prompt = str(prompt or spec.get("prompt") or spec.get("title") or ad.name.replace("_", " ").title()).strip()

    default_views = (
        ["hero", "ortho", "macro", "joinery"]
        if c_kind == "building"
        else ["front_3q", "side_profile", "rear_3q", "macro_detail"]
    )
    clean_views = [re.sub(r"[^a-zA-Z0-9_-]+", "_", str(v).strip().lower()).strip("_") for v in (views or default_views) if str(v).strip()]
    if not clean_views:
        clean_views = default_views
    clean_parts = [re.sub(r"[^a-zA-Z0-9_-]+", "_", str(p).strip().lower()).strip("_") for p in (parts or []) if str(p).strip()]

    now_iso = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    plan_items: list[dict[str, Any]] = []
    for idx_v, vw in enumerate(clean_views, start=1):
        fname = f"ref_nb3_{idx_v:02d}_{vw}.png"
        out_path = (ref_dir / fname).resolve()
        is_ortho = vw in ("ortho", "ortho_side", "ortho_front", "ortho_back", "ortho_top", "elevation", "side_profile")
        role = "canonical_studio" if c_kind != "building" else ("hero_perspective" if vw in ("hero", "front_3q") else "macro_detail")
        plan_items.append(
            {
                "id": f"view_{idx_v:02d}_{vw}",
                "kind": "view",
                "view": vw,
                "part_id": None,
                "role": role,
                "projection": "ortho_blueprint" if vw == "ortho" else "perspective",
                "target_path": str(out_path),
                "filename": fname,
                "prompt": _build_nb3_synth_prompt(resolved_prompt, kind=resolved_kind, view=vw, style=style),
            }
        )

    for pid in clean_parts:
        fname = f"part_{pid}_macro.png"
        out_path = (ref_dir / fname).resolve()
        plan_items.append(
            {
                "id": f"part_{pid}",
                "kind": "part",
                "view": "closeup",
                "part_id": pid,
                "role": "macro_part",
                "projection": "perspective",
                "target_path": str(out_path),
                "filename": fname,
                "prompt": _build_nb3_synth_prompt(resolved_prompt, kind=resolved_kind, view="macro_detail", style=style, part_name=pid),
            }
        )

    prompts_manifest_path = ref_dir / "nanobanana_prompts.json"
    nb3_alias_path = ref_dir / "nb3_synth_manifest.json"
    manifest_payload: dict[str, Any] = {
        "schema": "velum-forge/nanobanana-synth-prompts/v3.2",
        "asset_dir": str(ad),
        "kind": resolved_kind,
        "prompt": resolved_prompt,
        "style": style,
        "image_model": image_model,
        "created_at": now_iso,
        "instructions": (
            "Generate each target image via Nano Banana 3 / host `image-generator` tool into `target_path` "
            "(1:1 clean studio/architectural framing, zero watermarks), then re-run `vforge analyze-ref` & `vforge brief`."
        ),
        "items": plan_items,
    }
    prompts_manifest_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")
    nb3_alias_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")

    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""
    if (not use_nanobanana) or (not api_key and api_caller is None):
        reason = (
            "GEMINI_API_KEY / GOOGLE_API_KEY not set — wrote Nano Banana 3 synthesis prompts to "
            f"`{prompts_manifest_path.name}`. Fulfill each item into `target_path` via your `image-generator` tool "
            "or export `GEMINI_API_KEY` and re-run `vforge synth-ref --nanobanana`."
        )
        return {
            "ok": False,
            "status": "action_required",
            "exit_code": SYNTH_REF_EXIT_ACTION_REQUIRED,
            "available": False,
            "asset_dir": str(ad),
            "image_model": image_model,
            "prompts_manifest": str(prompts_manifest_path.resolve()),
            "nb3_synth_manifest": str(nb3_alias_path.resolve()),
            "generated": [],
            "part_references": [],
            "errors": {},
            "reason": reason,
        }

    caller = api_caller or _call_gemini_interactions_with_backoff
    generated: list[dict[str, Any]] = []
    part_references: list[dict[str, Any]] = []
    errors: dict[str, str] = {}
    capacity_failed = False

    for item in plan_items:
        out_p = Path(item["target_path"])
        try:
            _txt, img_bytes = caller(
                api_key or "injected",
                model=image_model,
                input_blocks=[{"type": "text", "text": item["prompt"]}],
                response_format={"type": "image", "image_size": "2K"},
                timeout=90,
            )
            if not img_bytes:
                raise RuntimeError("Nano Banana 3 returned empty image payload")
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(img_bytes)
            # Validate written bytes decode cleanly as an image
            with Image.open(out_p) as im_chk:
                im_chk.verify()
            meta = analyze_reference_image(
                out_p,
                view="closeup" if item["part_id"] else ("ortho_side" if item["view"] == "ortho" else "auto"),
                projection=item["projection"],
            )
            meta["source_type"] = "nanobanana3_synth"
            meta["role"] = item["role"]
            meta["suggested_role"] = item["role"]
            meta["synth_prompt"] = item["prompt"]
            meta["synth_model"] = image_model
            meta["retrieved_at"] = now_iso
            meta["sha256"] = hashlib.sha256(img_bytes).hexdigest()
            if item["part_id"]:
                meta["part_id"] = item["part_id"]
                part_references.append(
                    {
                        "part_id": item["part_id"],
                        "target_pattern": f"*{item['part_id']}*",
                        "macro_part": item["part_id"],
                        "ref_path": str(out_p.resolve()),
                        "role": "macro_part",
                        "source_type": "nanobanana3_synth",
                    }
                )
            generated.append(meta)
        except Exception as exc:
            err_s = str(exc)
            errors[item["id"]] = err_s
            if "503" in err_s or "429" in err_s or "UNAVAILABLE" in err_s.upper():
                capacity_failed = True

    if generated:
        sync_references_into_spec(ad, generated)
        if spec_path.is_file() and part_references:
            try:
                sp_cur = json.loads(spec_path.read_text(encoding="utf-8-sig"))
                prev_pr = list(sp_cur.get("part_references") or [])
                by_pid = {str(p.get("part_id") or "").lower(): i for i, p in enumerate(prev_pr)}
                for pr in part_references:
                    k_p = str(pr["part_id"]).lower()
                    if k_p in by_pid:
                        prev_pr[by_pid[k_p]] = pr
                    else:
                        prev_pr.append(pr)
                sp_cur["part_references"] = prev_pr
                spec_path.write_text(json.dumps(sp_cur, indent=2), encoding="utf-8")
            except Exception:
                pass
        # Update reference_dossier.json with part_references & synth provenance
        dossier_p = ref_dir / "reference_dossier.json"
        dos: dict[str, Any] = {}
        if dossier_p.is_file():
            try:
                dos = json.loads(dossier_p.read_text(encoding="utf-8-sig"))
            except Exception:
                dos = {}
        dos.setdefault("schema", "velum-forge/reference-dossier/v3.2")
        dos["asset_dir"] = str(ad)
        dos["kind"] = resolved_kind
        dos["updated_at"] = now_iso
        p_map = dict(dos.get("part_refs") or {})
        for pr in part_references:
            p_map[pr["part_id"]] = pr["ref_path"]
        dos["part_refs"] = p_map
        dos["part_references"] = part_references or list(dos.get("part_references") or [])
        dossier_p.write_text(json.dumps(dos, indent=2), encoding="utf-8")

    analysis_summary: dict[str, Any] | None = None
    if generated and auto_analyze:
        try:
            analysis_summary = analyze_references_dir(
                ad,
                kind=resolved_kind,
                use_nanobanana=False,
                prompt=resolved_prompt,
            )
        except Exception as exc:
            errors["auto_analyze"] = str(exc)

    if not generated:
        return {
            "ok": False,
            "status": "action_required",
            "exit_code": SYNTH_REF_EXIT_ACTION_REQUIRED,
            "available": not capacity_failed,
            "asset_dir": str(ad),
            "image_model": image_model,
            "prompts_manifest": str(prompts_manifest_path.resolve()),
            "nb3_synth_manifest": str(nb3_alias_path.resolve()),
            "generated": [],
            "part_references": [],
            "errors": errors,
            "reason": (
                "Nano Banana 3 image synthesis did not produce images (503/capacity or API error). "
                f"Ready-to-run prompts saved to `{prompts_manifest_path.name}`."
            ),
        }

    return {
        "ok": True,
        "status": "synthesized" if not errors else "partial",
        "exit_code": 0,
        "available": True,
        "asset_dir": str(ad),
        "image_model": image_model,
        "prompts_manifest": str(prompts_manifest_path.resolve()),
        "nb3_synth_manifest": str(nb3_alias_path.resolve()),
        "count": len(generated),
        "generated": generated,
        "part_references": part_references,
        "analysis": analysis_summary,
        "errors": errors,
    }


def generate_ref_measurement_sheet(
    img_path: str | Path,
    out_grid_path: str | Path,
    crops_dir: str | Path | None = None,
    *,
    relief_dir: str | Path | None = None,
    parts_dir: str | Path | None = None,
    kind: str = "prop",
    external_depth_path: str | Path | None = None,
    external_normal_path: str | Path | None = None,
    include_depth_panel: bool | None = None,
    target_length_m: float | None = None,
    depth_backend: str = "auto",
) -> dict[str, Any]:
    """Generate 2x upscaled annotated measurement sheet (`20 px` + `10%` rulers), NB3 normal/relief maps, `3x` crops & per-part 3D feature cards."""
    src = Path(img_path)
    out_grid = Path(out_grid_path)
    out_grid.parent.mkdir(parents=True, exist_ok=True)
    rdir_probe = Path(relief_dir) if relief_dir is not None else (out_grid.parent / "depth_normal")

    with Image.open(src) as raw:
        im_rgba = raw.convert("RGBA")
        seg = segment_foreground_mask(im_rgba)
        w, h = im_rgba.size

        # BREAKTHROUGH: On cluttered outdoor/sand/black-on-black photos where classical segmentation falls back to
        # `outdoor_perspective`, automatically upgrade to a razor-sharp foreground mask using Nano Banana 3 Normal Map!
        ext_n_probe = Path(external_normal_path) if external_normal_path else _find_nanobanana_external_map(rdir_probe, src.stem, "normal")
        if seg["segmentation_mode"] == "outdoor_perspective" and ext_n_probe is not None and ext_n_probe.is_file():
            nb_fg, nb_bbox, _ = extract_mask_from_nanobanana_normal(ext_n_probe, (w, h))
            nb_bw = max(1, nb_bbox[2] - nb_bbox[0])
            nb_bh = max(1, nb_bbox[3] - nb_bbox[1])
            if 0.01 <= float(nb_fg.mean()) <= 0.94 and nb_bw >= 16 and nb_bh >= 16:
                arr_rgb = np.asarray(im_rgba.convert("RGB"), dtype=np.uint8)
                pal_nb = _extract_foreground_palette(arr_rgb[nb_fg], bg_is_bright=False)
                seg["mask"] = nb_fg
                seg["bbox"] = nb_bbox
                seg["bbox_width_px"] = nb_bw
                seg["bbox_height_px"] = nb_bh
                seg["subject_aspect_w_over_h"] = round(nb_bw / float(nb_bh), 3)
                seg["raw_bbox_aspect_w_over_h"] = round(nb_bw / float(nb_bh), 3)
                seg["segmentation_mode"] = "nanobanana_normal_mask"
                seg["palette_hex"] = pal_nb
                seg["dominant_palette"] = list(pal_nb["dominant"])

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
        px_per_mm_est: float | None = None
        if target_length_m is not None and float(target_length_m) > 1e-4 and seg["bbox_width_px"] > 0:
            px_per_mm_est = float(seg["bbox_width_px"]) / (float(target_length_m) * 1000.0)
        if relief_dir is not None or parts_dir is not None:
            rdir = Path(relief_dir) if relief_dir is not None else (out_grid.parent / "depth_normal")
            facing_hint = (
                _infer_horizontal_facing_right(seg["mask"], seg["bbox"], stem=src.stem)
                if canonical_kind(kind) in ("weapon", "vehicle", "organic")
                else True
            )
            relief_info = synthesize_depth_and_normal_maps(
                im_rgba,
                seg["mask"],
                rdir / f"{src.stem}_depth.png",
                rdir / f"{src.stem}_normal.png",
                out_relief_sheet_path=rdir / f"{src.stem}_relief_sheet.png",
                bbox=seg["bbox"],
                seg_mode=seg["segmentation_mode"],
                external_depth_path=external_depth_path,
                external_normal_path=external_normal_path,
                include_depth_panel=include_depth_panel,
                px_per_mm=px_per_mm_est,
                depth_backend=depth_backend,
                kind=kind,
                facing_right=facing_hint,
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
                    include_depth_panel=bool(relief_info.get("show_depth_panel", False)),
                    normal_source=str(relief_info.get("normal_source") or ""),
                )

        facing_r_cal = bool(profile_sig.get("facing_right", True)) if profile_sig else (
            _infer_horizontal_facing_right(seg["mask"], seg["bbox"], stem=src.stem)
            if canonical_kind(kind) in ("weapon", "vehicle", "organic")
            else True
        )
        profile_table: dict[str, Any] = {}
        relief_3d_guide: dict[str, Any] = {}
        if seg["segmentation_mode"] in ("alpha", "studio_backdrop", "nanobanana_normal_mask"):
            profile_table = extract_calibrated_profile_table(
                seg["mask"],
                seg["bbox"],
                target_span_m=target_length_m,
                n_cols=20,
                n_rows=10,
                facing_right=facing_r_cal,
            )
            if relief_info.get("normal_array") is not None and relief_info.get("height_px_array") is not None:
                relief_3d_guide = extract_3d_relief_guide(
                    relief_info["normal_array"],
                    relief_info["height_px_array"],
                    seg["mask"],
                    seg["bbox"],
                    target_span_m=target_length_m,
                    facing_right=facing_r_cal,
                    depth_source=str(relief_info.get("depth_source") or ""),
                    normal_source=str(relief_info.get("normal_source") or ""),
                    n_stations=20,
                )
                if isinstance(relief_3d_guide, dict) and relief_3d_guide.get("available"):
                    relief_3d_guide["occlusion_steps"] = list(relief_info.get("occlusion_steps") or [])
                    relief_3d_guide["depth_reliability"] = relief_info.get("depth_reliability")
                    relief_3d_guide["depth_is_independent"] = bool(relief_info.get("depth_is_independent", False))
                    relief_3d_guide["depth_normal_agreement_corr"] = relief_info.get("depth_normal_agreement_corr")
            # Enrich each detected part card with exact millimeter bounding box when calibrated span is known
            if profile_table.get("width_mm") and profile_table.get("height_mm"):
                w_mm = float(profile_table["width_mm"])
                h_mm = float(profile_table["height_mm"])
                for pcard in part_cards:
                    bn = pcard.get("bbox_norm")
                    if bn and len(bn) == 4:
                        u0_c, v_top_img, u1_c, v_bot_img = [float(v) for v in bn]
                        if not facing_r_cal:
                            u0_c, u1_c = 1.0 - u1_c, 1.0 - u0_c
                        z_bot_n = max(0.0, 1.0 - v_bot_img)
                        z_top_n = max(0.0, 1.0 - v_top_img)
                        pcard["bounds_mm"] = {
                            "x0_mm": round(u0_c * w_mm, 1),
                            "x1_mm": round(u1_c * w_mm, 1),
                            "len_mm": round(max(0.0, u1_c - u0_c) * w_mm, 1),
                            "z0_mm": round(z_bot_n * h_mm, 1),
                            "z1_mm": round(z_top_n * h_mm, 1),
                            "height_mm": round(max(0.0, z_top_n - z_bot_n) * h_mm, 1),
                        }

    return {
        "source": str(src.resolve()),
        "grid_path": str(out_grid.resolve()),
        "depth_path": relief_info.get("depth_path"),
        "normal_path": relief_info.get("normal_path"),
        "relief_sheet_path": relief_info.get("relief_sheet_path"),
        "depth_source": relief_info.get("depth_source"),
        "depth_fusion_mode": relief_info.get("depth_fusion_mode"),
        "depth_reliability": relief_info.get("depth_reliability"),
        "depth_is_independent": relief_info.get("depth_is_independent"),
        "depth_normal_agreement_corr": relief_info.get("depth_normal_agreement_corr"),
        "occlusion_steps": relief_info.get("occlusion_steps") or [],
        "normal_source": relief_info.get("normal_source"),
        "depth_reg_iou": relief_info.get("depth_reg_iou"),
        "normal_reg_iou": relief_info.get("normal_reg_iou"),
        "relief_gradient_mean": relief_info.get("relief_gradient_mean"),
        "height_span_mm": relief_info.get("height_span_mm"),
        "overall_curved_frac": relief_3d_guide.get("overall_curved_frac") if isinstance(relief_3d_guide, dict) else None,
        "crops": crop_paths,
        "part_breakdown": part_cards,
        "profile_signature": profile_sig,
        "profile_table": profile_table,
        "relief_3d_guide": relief_3d_guide,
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
    nanobanana_model: str = DEFAULT_NANOBANANA_IMAGE_MODEL,
    include_depth: bool = False,
    depth_backend: str = "auto",
    generate_turnaround: bool = False,
    prompt: str = "",
    import_depth_maps: dict[str, str | Path] | None = None,
    import_normal_maps: dict[str, str | Path] | None = None,
) -> dict[str, Any]:
    """Run Stage 0 foreground segmentation, 20px grids, Normal-First Nano Banana 3 maps, 3D curvature forensics, per-part feature cards & cross-ref reconciliation."""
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
    subject_title = str(spec.get("title") or ad.name.replace("_", " ").title()).strip()

    # Stage any explicitly imported Nano Banana normal/depth maps cleanly into `references/depth_normal/<stem>_*_nb.*`
    if import_depth_maps or import_normal_maps:
        relief_dir.mkdir(parents=True, exist_ok=True)
        for stem_k, src_p in (import_depth_maps or {}).items():
            sp = Path(src_p)
            if sp.is_file():
                dst = relief_dir / f"{Path(stem_k).stem}_depth_nb{sp.suffix.lower() or '.png'}"
                if sp.resolve() != dst.resolve():
                    shutil.copy2(sp, dst)
        for stem_k, src_p in (import_normal_maps or {}).items():
            sp = Path(src_p)
            if sp.is_file():
                dst = relief_dir / f"{Path(stem_k).stem}_normal_nb{sp.suffix.lower() or '.png'}"
                if sp.resolve() != dst.resolve():
                    shutil.copy2(sp, dst)

    ref_files = discover_reference_image_files(ad)

    # Normal-Map-First Nano Banana 3 pass (Depth is opt-in via `include_depth=True` per A/B test verdict!)
    nb_maps_info: dict[str, Any] | None = None
    if use_nanobanana and ref_files:
        nb_maps_info = generate_nanobanana_depth_and_normal_maps_api(
            ref_files,
            relief_dir,
            kind=resolved_kind,
            subject_title=subject_title,
            image_model=nanobanana_model,
            generate_normal=True,
            generate_depth=bool(include_depth),
        )

    target_len_val: float | None = None
    try:
        tl_raw = spec.get("target_length_m")
        if tl_raw is not None and float(tl_raw) > 1e-4:
            target_len_val = float(tl_raw)
    except (TypeError, ValueError):
        target_len_val = None

    results: list[dict[str, Any]] = []
    for rf in ref_files:
        grid_out = ref_dir / f"grid_{rf.stem}.png"
        results.append(
            generate_ref_measurement_sheet(
                rf,
                grid_out,
                crops_dir=crops_dir,
                relief_dir=relief_dir,
                parts_dir=parts_dir,
                kind=resolved_kind,
                include_depth_panel=(True if include_depth else None),
                target_length_m=target_len_val,
                depth_backend=depth_backend,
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
            image_model=nanobanana_model,
            generate_turnaround=generate_turnaround,
        )
        if nb_maps_info:
            nanobanana_info["depth_normal_maps"] = nb_maps_info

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


def build_default_component_craft_manifest(
    kind: str,
    subcategory: str = "",
    detail_tier: str = "standard",
    prompt: str = "",
) -> list[dict[str, Any]]:
    """Build Stage 0 First-Try Image-7 Component Craft & Shading Manifest (v3.3) across ALL 8 categories.

    Locks concrete sub-part anatomy, bevel/chamfer expectations, curved segment floors, continuous
    curved UV continuity, and the `vflib.geo.apply_smooth_rounded_shading` modifier stack BEFORE
    Iteration 1 modeling begins — enforced automatically by `first-try-craft-realism-audit`.
    """
    c_kind = canonical_kind(kind)
    tier = str(detail_tier or "standard").strip().lower()
    curve_segs = 32 if tier == "ultra" else (24 if tier == "high" else (16 if tier == "standard" else 12))
    face_mult = 1.6 if tier == "ultra" else (1.25 if tier == "high" else (1.0 if tier == "standard" else 0.7))
    shading_rule = (
        "vflib.geo.apply_smooth_rounded_shading(ob, split_angle_deg=35.0..45.0): "
        "0 sharp_edge marks, Shade Smooth, non-destructive VF_EdgeSplit -> VF_WeightedNormal"
    )
    uv_rule = (
        "Continuous cylindrical/parametric UVs on curved upholstery/wood/organic/cylindrical surfaces "
        "(<=35% internal UV-seam edges; zero per-face MikkTSpace tangent faceting)"
    )
    bevel_rule = (
        "2-3 seg rounded bevels/chamfers on every exposed edge; ZERO un-beveled primitive boxes or flat slabs"
    )

    def _entry(
        comp_id: str,
        match_token: str,
        base_faces: int,
        subparts: list[str],
        primitives: list[str],
    ) -> dict[str, Any]:
        return {
            "component_id": comp_id,
            "match_token": match_token,
            "min_faces": max(32, int(round(base_faces * face_mult))),
            "min_curve_segs": curve_segs,
            "required_subparts": subparts,
            "bevel_chamfer_rule": bevel_rule,
            "uv_continuity_rule": uv_rule,
            "shading_modifier_stack": shading_rule,
            "recommended_primitives": primitives,
        }

    if c_kind == "building":
        items = [
            _entry(
                "dining_chair",
                "chair",
                120,
                ["tapered_legs_with_ferrules", "beveled_apron_frame", "domed_upholstered_seat_cushion", "curved_wrap_backrest_shell_and_pad"],
                ["vflib.props.add_molded_shell_chair_bmesh", "vflib.props.add_curved_back_barstool_bmesh", "vflib.geo.apply_smooth_rounded_shading"],
            ),
            _entry(
                "table_unit",
                "table",
                96,
                ["bullnose_beveled_top", "under_table_apron_or_pedestal_column", "weighted_base_plinth_or_tapered_legs"],
                ["vflib.quadflow.add_conformed_domed_disc_bmesh", "vflib.props.add_curved_reception_counter", "vflib.geo.apply_smooth_rounded_shading"],
            ),
            _entry(
                "tableware_setting",
                "place_setting",
                120,
                ["concave_porcelain_plate_with_foot_ring", "folded_linen_napkin_with_pocket", "sculpted_fork_and_knife", "stemmed_crystal_wine_glass"],
                ["vflib.quadflow.add_fine_dining_place_setting_bmesh", "vflib.geo.apply_smooth_rounded_shading"],
            ),
            _entry(
                "balustrade_railing",
                "balustrade",
                96,
                ["continuous_swept_curved_handrail_24seg", "centered_saddle_neck_posts", "single_corner_newel_inside_curb"],
                ["vflib.arch.add_continuous_balustrade_bmesh", "vflib.geo.apply_smooth_rounded_shading"],
            ),
        ]
        return items
    if c_kind == "weapon":
        return [
            _entry(
                "receiver_chassis",
                "receiver",
                180,
                ["sculpted_milled_upper_lower_chassis", "45deg_chamfered_bevels", "recessed_ejection_port_and_pockets", "welded_picatinny_rail"],
                ["vflib.weapons.add_quad_sculpted_milled_shell_y", "vflib.weapons.add_quad_monolithic_lower_chassis", "vflib.weapons.add_welded_picatinny_rail_on_shell_y"],
            ),
            _entry(
                "handguard_barrel",
                "handguard",
                140,
                ["octagonal_perforated_handguard_with_mlok_slots", "inner_gas_block_and_barrel", "muzzle_device"],
                ["vflib.weapons.add_perforated_octagonal_handguard", "vflib.geo.apply_smooth_rounded_shading"],
            ),
            _entry(
                "ergonomic_grip_stock",
                "grip",
                96,
                ["contoured_ergonomic_grip_with_beavertail", "ribbed_stock_with_buttpad", "separate_pivoted_controls"],
                ["vflib.weapons.add_quad_ergonomic_grip", "vflib.weapons.add_quad_ribbed_stock_body", "vflib.weapons.finalize_pivoted_weapon_control"],
            ),
        ]
    if c_kind == "vehicle":
        return [
            _entry(
                "vehicle_hull_body",
                "hull",
                240,
                ["smooth_contoured_outer_body_or_hull", "chamfered_trim_and_panel_breaks", "separate_glass_canopy_or_windshield"],
                ["vflib.quadflow.finalize_part", "vflib.geo.apply_smooth_rounded_shading"],
            ),
            _entry(
                "vehicle_wheel_or_console",
                "wheel",
                120,
                ["multi_piece_rim_or_helm_spokes", "rounded_tire_profile_or_seat_bolsters", "fastener_lug_hardware"],
                ["vflib.cad_bridge.import_cad_glb", "vflib.geo.apply_smooth_rounded_shading"],
            ),
        ]
    if c_kind == "ugc":
        return [
            _entry(
                "ugc_handle_mesh",
                "handle",
                180,
                ["hollow_thickened_shell_complex_solidify", "smooth_primary_silhouette_16plus_segs", "beveled_brim_or_hardware_trim"],
                ["vflib.quadflow.build_even_thickness_hollow_shell_profile", "vflib.geo.apply_smooth_rounded_shading"],
            ),
        ]
    if c_kind == "organic":
        return [
            _entry(
                "organic_body_manifold",
                "body",
                240,
                ["closed_s2_all_quad_body_contour", "sculpted_appendages_or_fins_merged_smoothly", "separate_polar_jewel_eyes"],
                ["vflib.quadflow.add_conformed_domed_disc_bmesh", "vflib.geo.apply_smooth_rounded_shading"],
            ),
        ]
    if c_kind == "cad":
        return [
            _entry(
                "cad_precision_part",
                "part",
                120,
                ["true_filleted_brep_edges", "countersunk_bores_and_chamfers", "clearance_verified_mating_faces"],
                ["vflib.cad_bridge.import_cad_glb", "vflib.geo.apply_smooth_rounded_shading"],
            ),
        ]
    if c_kind == "retexture":
        return [
            _entry(
                "retexture_target_mesh",
                "target",
                32,
                ["preserved_source_topology_and_transform", "isotropic_low_stretch_uv_islands", "1to1_ridge_engraving_and_substance_pbr_maps"],
                ["vflib.retexture.unwrap_conformal_by_regions", "vflib.retexture.wire_substance_pbr_material"],
            ),
        ]
    # Default: prop / furniture / fixture
    return [
        _entry(
            "hero_prop_assembly",
            "prop",
            96,
            ["sculpted_primary_body_with_bevels", "secondary_functional_hardware_or_frame", "tertiary_fasteners_feet_or_trim"],
            ["vflib.props.finalize_prop_object", "vflib.geo.apply_smooth_rounded_shading"],
        ),
    ]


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
                part_items = []
                for p in present_parts:
                    ng = p.get("normal_geometry") or {}
                    ub, lb = ng.get("upper_bevel_deg"), ng.get("lower_bevel_deg")
                    b_txt = f" bev {ub:+.0f}/{lb:+.0f}°" if (ub is not None and lb is not None) else ""
                    bm = p.get("bounds_mm")
                    m_txt = f" [{bm['len_mm']:.0f}x{bm['height_mm']:.0f}mm]" if isinstance(bm, dict) else ""
                    part_items.append(f"`{p['part_id']}` ({ng.get('surface_form', 'unknown')}{b_txt}{m_txt})")
                lines.append(f"  - **Individual Feature Cards & 3D Forms ({len(present_parts)}):** {', '.join(part_items)}")
            ptab = r.get("profile_table") or {}
            if ptab.get("available") and ptab.get("columns"):
                cal_tag = (
                    f"{ptab['width_mm']:.1f} x {ptab['height_mm']:.1f} mm ({ptab['px_per_mm']:.2f} px/mm)"
                    if ptab.get("width_mm") and ptab.get("height_mm")
                    else f"aspect W/H={ptab.get('aspect_w_over_h')}"
                )
                sample_cols = [c for c in ptab["columns"][::4] if c.get("present")]
                col_str = ", ".join(
                    (
                        f"x={c['x_mm']:.0f}mm:z=[{c['z_bot_mm']:.0f}..{c['z_top_mm']:.0f}]mm"
                        if "x_mm" in c
                        else f"u={c['u_norm']:.2f}:v=[{c['v_bot_norm']:.2f}..{c['v_top_norm']:.2f}]"
                    )
                    for c in sample_cols
                )
                lines.append(f"  - **Calibrated Profile Scan ({cal_tag}):** {col_str}")
            r3d = r.get("relief_3d_guide") or {}
            if isinstance(r3d, dict) and r3d.get("available"):
                h_seams = [s for s in (r3d.get("structural_seams") or []) if s.get("axis") == "horizontal"]
                v_seams = [s for s in (r3d.get("structural_seams") or []) if s.get("axis") == "vertical"]
                feats = list(r3d.get("protrusion_and_recess_features") or [])
                span_lbl = f"relief_span={r3d['height_span_mm']:.1f}mm" if r3d.get("height_span_mm") is not None else f"relief_span={r3d.get('height_span_px', 0):.1f}px"
                lines.append(
                    f"  - **Section 3B — Depth+Normal 3D Geometry Guide (`depth={r3d.get('depth_source')}`, `curved={float(r3d.get('overall_curved_frac') or 0)*100:.0f}%`, `{span_lbl}`):**"
                )
                if h_seams:
                    hs_txt = ", ".join(
                        (
                            f"v={s['pos_norm']:.3f} ({s['pos_mm']:.0f}mm, {s['pitch_above_deg']:+.0f}°->{s['pitch_below_deg']:+.0f}°)"
                            if "pos_mm" in s
                            else f"v={s['pos_norm']:.3f} ({s['pitch_above_deg']:+.0f}°->{s['pitch_below_deg']:+.0f}°)"
                        )
                        for s in h_seams[:7]
                    )
                    lines.append(f"    - *Horizontal 3D Structural Seams / Shelves:* {hs_txt}")
                if v_seams:
                    vs_txt = ", ".join(
                        (
                            f"u={s['pos_norm']:.3f} ({s['pos_mm']:.0f}mm, yaw {s['yaw_left_deg']:+.0f}°->{s['yaw_right_deg']:+.0f}°)"
                            if "pos_mm" in s
                            else f"u={s['pos_norm']:.3f}"
                        )
                        for s in v_seams[:5]
                    )
                    lines.append(f"    - *Vertical 3D Splits / Steps:* {vs_txt}")
                if feats:
                    ft_txt = ", ".join(
                        (
                            f"{f['kind']}@({f['center_mm'][0]:.0f},{f['center_mm'][1]:.0f})mm [{f['size_mm'][0]:.0f}x{f['size_mm'][1]:.0f}mm, step={f['peak_step_mm']:+.1f}mm]"
                            if "center_mm" in f
                            else f"{f['kind']}@u={f['center_norm'][0]:.2f},v={f['center_norm'][1]:.2f}"
                        )
                        for f in feats[:6]
                    )
                    lines.append(f"    - *Protrusions & Recesses (`>= 2mm` 3D features):* {ft_txt}")
                c50 = (r3d.get("vertical_cross_sections") or {}).get("u_50") or []
                if c50:
                    s_pts = ", ".join(
                        (
                            f"z={p['z_mm']:.0f}mm:h={p['rel_height_mm']:+.1f}mm/pitch={p['pitch_deg']:+.0f}°"
                            if "z_mm" in p
                            else f"v={p['v_norm']:.2f}:pitch={p['pitch_deg']:+.0f}°"
                        )
                        for p in c50[::4]
                    )
                    lines.append(f"    - *Centerline Vertical Slope & Relief (`u=0.50`):* {s_pts}")
        recon = ref_an.get("cross_ref_reconciliation") or {}
        diffs = recon.get("detected_differences") or []
        if diffs:
            lines.extend(["", "### Cross-Reference Variant & Offset Reconciliation"])
            for d_txt in diffs:
                lines.append(f"- {d_txt}")
        vmat = recon.get("variant_option_matrix") or {}
        vslots = vmat.get("varying_slots") or {}
        if vslots:
            lines.extend(["", "### Cross-Reference Variant Option Matrix (NEVER Squish — Keep Distinct Options)"])
            if vmat.get("invariant_core_zones"):
                lines.append(f"- **Invariant Core Zones:** {', '.join(f'`{z}`' for z in vmat['invariant_core_zones'])}")
            for pid, vinfo in vslots.items():
                lines.append(f"- **`{pid}`** (`{vinfo.get('status')}`): {vinfo.get('recommendation')}")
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
            "## 4B. First-Try Image-7 Component Craft & Shading Manifest (v3.3)",
            "- **HARD LAW:** Build sculpted multi-part anatomy, 2–3 seg rounded bevels, continuous curved UVs, and `vflib.geo.apply_smooth_rounded_shading` (`0` stamped `sharp_edge`, `VF_EdgeSplit -> VF_WeightedNormal`) on **Iteration 1** (ZERO placeholder boxes!).",
        ]
    )
    for cm in brief.get("component_craft_manifest") or []:
        if not isinstance(cm, dict):
            continue
        subs = ", ".join(f"`{s}`" for s in (cm.get("required_subparts") or []))
        prims = ", ".join(f"`{p}`" for p in (cm.get("recommended_primitives") or []))
        lines.append(
            f"- **`{cm.get('component_id', 'component')}`** (`match='{cm.get('match_token', '')}'`, "
            f"`min_faces>={cm.get('min_faces', 48)}`, `min_curve_segs>={cm.get('min_curve_segs', 16)}`): "
            f"subparts=[{subs}] | primitives=[{prims}]"
        )
    lines.extend(
        [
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
    if brief.get("category") == "weapon":
        lines.extend(["", render_weapon_part_guides_markdown(brief.get("subcategory"), compact=False).rstrip()])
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
    component_craft_manifest: list[dict[str, Any]] | None = None,
    run_ref_analysis: bool = True,
    require_references: bool = True,
    allow_no_refs: bool = False,
) -> dict[str, Any]:
    """Generate and persist `<asset_dir>/asset_brief.json` and `<asset_dir>/PROPORTION_SHEET.md`.

    **Velum Forge v3.2 Hard Reference Gate:**
    When `require_references=True` and `allow_no_refs=False` (default for all non-`retexture` kinds),
    refuses to create a locked `asset_brief.json` if ZERO verified reference images (real photos or
    Nano Banana 3 sheets) exist in `references/` or `asset_spec.json["references"]`, raising
    `ReferenceGateError` (mapped to exit code `2` in `vforge brief`). Passing `allow_no_refs=True`
    (CLI `--allow-no-refs` / `--allow-no-ref`) explicitly stamps `"reference_grounded": false` and
    `"reference_gate_bypassed": true` in `asset_brief.json` (and `asset_spec.json` if present).
    """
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

    staged_ref_files = discover_reference_image_files(ad)
    spec_refs = [
        r for r in (spec.get("references") or [])
        if isinstance(r, dict) and (r.get("path") or r.get("filename"))
    ]
    has_verified_refs = bool(staged_ref_files or spec_refs)
    is_retexture = methodology.kind == "retexture"
    enforce_gate = bool(require_references and not allow_no_refs and not is_retexture and run_ref_analysis)
    if enforce_gate and not has_verified_refs:
        raise ReferenceGateError(
            "ERROR [reference-gate]: 0 reference images in references/. "
            "Fetch real photos via 'vforge add-ref <dir> --web-research --query \"...\"' OR synthesize "
            "studio/architectural references via 'vforge synth-ref <dir> --nanobanana --prompt \"...\"' "
            "before modeling (or pass --allow-no-refs to accept a 7.5/10 review cap)."
        )

    ref_analysis = (
        analyze_references_dir(ad, kind=methodology.kind, prompt=resolved_prompt)
        if run_ref_analysis
        else {"count": len(spec_refs), "references": [], "extracted_palette": []}
    )
    reference_grounded = bool(
        is_retexture
        or has_verified_refs
        or int(ref_analysis.get("count") or 0) > 0
    )
    reference_gate_bypassed = bool(not reference_grounded and (allow_no_refs or not require_references))

    # Merge any part_references declared in asset_spec.json or references/reference_dossier.json
    part_references: list[dict[str, Any]] = []
    seen_part_ids: set[str] = set()
    dossier_p = ad / "references" / "reference_dossier.json"
    dossier_doc: dict[str, Any] = {}
    if dossier_p.is_file():
        try:
            dossier_doc = json.loads(dossier_p.read_text(encoding="utf-8-sig"))
        except Exception:
            dossier_doc = {}
    for src_pr_list in (spec.get("part_references"), dossier_doc.get("part_references")):
        if isinstance(src_pr_list, list):
            for pr in src_pr_list:
                if not isinstance(pr, dict):
                    continue
                pid = str(pr.get("part_id") or pr.get("macro_part") or "").strip()
                if pid and pid.lower() not in seen_part_ids:
                    seen_part_ids.add(pid.lower())
                    part_references.append(dict(pr))
    if isinstance(dossier_doc.get("part_refs"), dict):
        for pid, rp in dossier_doc["part_refs"].items():
            if str(pid).lower() not in seen_part_ids and rp:
                seen_part_ids.add(str(pid).lower())
                part_references.append(
                    {
                        "part_id": str(pid),
                        "target_pattern": f"*{pid}*",
                        "macro_part": str(pid),
                        "ref_path": str(rp),
                        "role": "macro_part",
                    }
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

    craft_manifest = (
        [dict(e) for e in component_craft_manifest if isinstance(e, dict)]
        if component_craft_manifest is not None
        else build_default_component_craft_manifest(
            methodology.kind,
            subcategory=methodology.subcategory,
            detail_tier=str(det_strat.get("detail_tier") or "standard"),
            prompt=resolved_prompt,
        )
    )

    brief: dict[str, Any] = {
        "schema": "velum-forge/asset-brief/v2",
        "slug": str(spec.get("slug") or ad.name),
        "title": str(spec.get("title") or ad.name.replace("_", " ").title()),
        "category": methodology.kind,
        "subcategory": methodology.subcategory,
        "ugc_type": resolved_ugc_type,
        "prompt": resolved_prompt,
        "reference_grounded": reference_grounded,
        "reference_gate_bypassed": reference_gate_bypassed,
        "part_references": part_references,
        "real_world_specs": specs_block,
        "anchor_datum": merged_anchor,
        "measured_proportions": merged_props,
        "feature_inventory": inv,
        "detail_strategy": det_strat,
        "component_craft_manifest": craft_manifest,
        "methodology": methodology.to_dict(),
        "reference_analysis": ref_analysis,
    }
    if methodology.kind == "weapon":
        brief["weapon_part_presets"] = build_weapon_brief_presets_payload(methodology.subcategory)

    if spec_path.is_file():
        try:
            spec["reference_grounded"] = reference_grounded
            if reference_gate_bypassed:
                spec["reference_gate_bypassed"] = True
            elif "reference_gate_bypassed" in spec:
                spec["reference_gate_bypassed"] = False
            spec_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
        except Exception:
            pass

    brief_path = ad / "asset_brief.json"
    prop_md_path = ad / "PROPORTION_SHEET.md"
    brief_path.write_text(json.dumps(brief, indent=2), encoding="utf-8")
    prop_md_path.write_text(_render_proportion_sheet_md(brief), encoding="utf-8")
    brief["brief_path"] = str(brief_path)
    brief["proportion_sheet_path"] = str(prop_md_path)
    return brief
