"""Universal Quantitative Reference Verification & Camera-Pose Solver (`vflib.ref_audit`).

Pure-Python / NumPy (+ optional PIL) foreground segmentation, tight-bbox alignment,
silhouette/slice/plumb-line/edge verification metrics, and 4-panel Ghost Overlay +
Red/Cyan/White Diff strip generation.

Blender GPU Cycles helpers (lazy `bpy` import, strictly GPU-only via
`vflib.bake.enable_cycles_gpu`, NEVER enabling CPU+GPU `d.use = True`):
- `setup_product_verification_studio(...)`
- `solve_reference_camera_pose(...)`
- `render_paired_crop_audit(...)`
- `render_material_vs_ref_swatch(...)`
- CLI `main()` callable via `vforge verify-ref`
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any

import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFont  # type: ignore
except ImportError:  # Blender's bundled Python 3.13 may lack Pillow
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFont = None  # type: ignore


THIS_DIR = os.path.dirname(os.path.abspath(__file__))
BLENDER_DIR = os.path.dirname(THIS_DIR)
ENGINE_DIR = os.path.dirname(BLENDER_DIR)
REPO_ROOT = os.path.dirname(ENGINE_DIR)


def _require_bpy():
    import bpy  # type: ignore

    return bpy


def _load_vflib_mods():
    """Import `bake` and `core` safely whether imported as `vflib.ref_audit` or run as `__main__`."""
    if __package__:
        from . import bake, core

        return bake, core
    if BLENDER_DIR not in sys.path:
        sys.path.insert(0, BLENDER_DIR)
    from vflib import bake, core  # type: ignore

    return bake, core


# ---------------------------------------------------------------------------
# Pure-Python / NumPy / Optional-PIL Image Helpers
# ---------------------------------------------------------------------------

def _load_image_rgba(img_or_path: Any) -> np.ndarray:
    """Load an image path, PIL Image, or NumPy array into `(H, W, 4)` uint8 RGBA top-to-bottom."""
    if isinstance(img_or_path, np.ndarray):
        arr = img_or_path
        if arr.dtype != np.uint8:
            if np.issubdtype(arr.dtype, np.floating) and float(np.max(arr) if arr.size else 0.0) <= 1.0001:
                arr = np.clip(arr * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
            else:
                arr = np.clip(arr, 0, 255).astype(np.uint8)
        if arr.ndim == 2:
            rgba = np.empty((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
            rgba[..., :3] = arr[..., None]
            rgba[..., 3] = 255
            return rgba
        if arr.ndim == 3 and arr.shape[2] == 3:
            rgba = np.empty((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
            rgba[..., :3] = arr
            rgba[..., 3] = 255
            return rgba
        if arr.ndim == 3 and arr.shape[2] >= 4:
            return np.ascontiguousarray(arr[..., :4])
        raise ValueError(f"Unsupported image array shape: {arr.shape}")

    if Image is not None and isinstance(img_or_path, Image.Image):
        return np.asarray(img_or_path.convert("RGBA"), dtype=np.uint8)

    path_str = str(img_or_path)
    if not os.path.isfile(path_str):
        raise FileNotFoundError(f"Image file not found: {path_str}")

    if Image is not None:
        with Image.open(path_str) as im:
            return np.asarray(im.convert("RGBA"), dtype=np.uint8)

    # Blender fallback (no Pillow installed in Blender 3.13)
    bpy = _require_bpy()
    img = bpy.data.images.load(os.path.abspath(path_str), check_existing=False)
    try:
        w, h = int(img.size[0]), int(img.size[1])
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        arr_f = buf.reshape((h, w, 4))[::-1]
        return np.clip(arr_f * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    finally:
        try:
            bpy.data.images.remove(img)
        except Exception:
            pass


def _save_png_rgba(arr: np.ndarray, out_path: str | Path) -> str:
    """Save `(H, W, 3|4)` uint8 array to PNG (PIL when available, pure-Python zlib PNG fallback)."""
    p = os.path.abspath(str(out_path))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if arr.ndim == 3 and arr.shape[2] == 3:
        rgba = np.empty((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
        rgba[..., :3] = arr
        rgba[..., 3] = 255
    else:
        rgba = np.ascontiguousarray(arr[..., :4].astype(np.uint8))

    if Image is not None:
        mode = "RGB" if arr.ndim == 3 and arr.shape[2] == 3 else "RGBA"
        Image.fromarray(arr if mode == "RGB" else rgba, mode=mode).save(p, format="PNG")
        return p

    h, w, _ = rgba.shape
    raw_rows = b"".join(b"\x00" + rgba[y].tobytes() for y in range(h))
    compressed = zlib.compress(raw_rows, level=6)

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png_bytes = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", compressed) + _chunk(b"IEND", b"")
    with open(p, "wb") as fh:
        fh.write(png_bytes)
    return p


def _resize_rgba(arr: np.ndarray, new_w: int, new_h: int) -> np.ndarray:
    """Resize `(H, W, 4)` uint8 array to `(new_h, new_w, 4)` uint8."""
    new_w = max(1, int(new_w))
    new_h = max(1, int(new_h))
    if arr.shape[1] == new_w and arr.shape[0] == new_h:
        return arr
    if Image is not None:
        im = Image.fromarray(arr, mode="RGBA").resize((new_w, new_h), Image.Resampling.LANCZOS)
        return np.asarray(im, dtype=np.uint8)

    # Pure-NumPy bilinear resize fallback (for inside Blender without PIL)
    src_h, src_w = arr.shape[:2]
    xs = np.linspace(0.0, max(src_w - 1, 0), new_w)
    ys = np.linspace(0.0, max(src_h - 1, 0), new_h)
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    x1 = np.minimum(x0 + 1, src_w - 1)
    y1 = np.minimum(y0 + 1, src_h - 1)
    wx = (xs - x0)[None, :, None].astype(np.float32)
    wy = (ys - y0)[:, None, None].astype(np.float32)
    c00 = arr[y0[:, None], x0[None, :]].astype(np.float32)
    c01 = arr[y0[:, None], x1[None, :]].astype(np.float32)
    c10 = arr[y1[:, None], x0[None, :]].astype(np.float32)
    c11 = arr[y1[:, None], x1[None, :]].astype(np.float32)
    out = (c00 * (1.0 - wx) + c01 * wx) * (1.0 - wy) + (c10 * (1.0 - wx) + c11 * wx) * wy
    return np.clip(out + 0.5, 0.0, 255.0).astype(np.uint8)


def _mask_bbox(mask: np.ndarray) -> tuple[int, int, int, int]:
    """Return tight `(x0, y0, x1, y1)` bbox of boolean mask, or full image if empty."""
    h, w = mask.shape[:2]
    ys, xs = np.where(mask)
    if xs.size == 0 or ys.size == 0:
        return (0, 0, w, h)
    return (int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


def _flood_fill_from_borders(eligible: np.ndarray) -> np.ndarray:
    """Fast pure-NumPy 4-connected flood-fill seeded from all eligible border pixels."""
    h, w = eligible.shape
    visited = np.zeros((h, w), dtype=bool)
    visited[0, :] = eligible[0, :]
    visited[-1, :] = eligible[-1, :]
    visited[:, 0] |= eligible[:, 0]
    visited[:, -1] |= eligible[:, -1]
    if not np.any(visited):
        return visited

    for _ in range(18):
        prev_count = int(visited.sum())
        for y in range(1, h):
            visited[y] |= visited[y - 1] & eligible[y]
        for y in range(h - 2, -1, -1):
            visited[y] |= visited[y + 1] & eligible[y]
        for x in range(1, w):
            visited[:, x] |= visited[:, x - 1] & eligible[:, x]
        for x in range(w - 2, -1, -1):
            visited[:, x] |= visited[:, x + 1] & eligible[:, x]
        if int(visited.sum()) == prev_count:
            break
    return visited


def _dilate_box(mask: np.ndarray, radius: int = 2) -> np.ndarray:
    """Pure-NumPy morphological box dilation."""
    if radius <= 0:
        return mask
    h, w = mask.shape
    out = mask.copy()
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dy == 0 and dx == 0:
                continue
            y0_s = max(0, -dy)
            y1_s = min(h, h - dy)
            x0_s = max(0, -dx)
            x1_s = min(w, w - dx)
            y0_d = max(0, dy)
            y1_d = min(h, h + dy)
            x0_d = max(0, dx)
            x1_d = min(w, w + dx)
            out[y0_d:y1_d, x0_d:x1_d] |= mask[y0_s:y1_s, x0_s:x1_s]
    return out


def _box_blur_2d(arr: np.ndarray, k: int = 9) -> np.ndarray:
    """Separable integral-image 2D box blur in pure NumPy."""
    r = max(1, k // 2)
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


def _sobel_magnitude(gray: np.ndarray) -> np.ndarray:
    """Pure-NumPy 3x3 Sobel gradient magnitude."""
    p = np.pad(gray.astype(np.float32), ((1, 1), (1, 1)), mode="edge")
    gx = (
        (p[:-2, 2:] + 2.0 * p[1:-1, 2:] + p[2:, 2:])
        - (p[:-2, :-2] + 2.0 * p[1:-1, :-2] + p[2:, :-2])
    )
    gy = (
        (p[2:, :-2] + 2.0 * p[2:, 1:-1] + p[2:, 2:])
        - (p[:-2, :-2] + 2.0 * p[:-2, 1:-1] + p[:-2, 2:])
    )
    return np.hypot(gx, gy)


def _sample_border_bg_rgb(rgba: np.ndarray) -> tuple[int, int, int]:
    """Median RGB of the outer 2px border."""
    rgb = rgba[..., :3]
    top = rgb[:2, :, :].reshape(-1, 3)
    bot = rgb[-2:, :, :].reshape(-1, 3)
    lft = rgb[:, :2, :].reshape(-1, 3)
    rgt = rgb[:, -2:, :].reshape(-1, 3)
    border = np.concatenate([top, bot, lft, rgt], axis=0)
    med = np.median(border, axis=0)
    return (int(round(med[0])), int(round(med[1])), int(round(med[2])))


def _drop_tiny_noise_components(mask: np.ndarray, min_frac: float = 0.008) -> np.ndarray:
    """Remove tiny speck artifacts by 4-way connected-region bounding cleanup when needed."""
    total = int(mask.sum())
    if total <= 16:
        return mask
    # Fast morphological opening (erode 1px then dilate 1px) keeps solid shapes and removes 1px specks,
    # OR'd with original only where 3x3 neighborhood has >= 4 foreground pixels.
    p = np.pad(mask.astype(np.uint8), ((1, 1), (1, 1)), mode="constant")
    nbr_sum = (
        p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:]
        + p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:]
        + p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:]
    )
    cleaned = mask & (nbr_sum >= 4)
    if int(cleaned.sum()) >= max(8, int(total * min_frac)):
        return cleaned
    return mask


# ---------------------------------------------------------------------------
# Core Public Quantitative Functions (Pure-Python / NumPy / Optional PIL)
# ---------------------------------------------------------------------------

def _largest_central_component(mask: np.ndarray, *, min_area_frac: float = 0.005) -> np.ndarray:
    """Keep the primary central connected subject component, dropping scattered background clutter/casings/watermarks."""
    h, w = mask.shape
    total = int(mask.sum())
    if total < 24:
        return mask
    try:
        from scipy import ndimage as _ndi  # type: ignore

        labeled, n_comp = _ndi.label(mask)
    except Exception:
        # Pure-NumPy iterative BFS fallback for inside Blender Python without scipy
        labeled = np.zeros((h, w), dtype=np.int32)
        n_comp = 0
        ys, xs = np.where(mask)
        visited = np.zeros((h, w), dtype=bool)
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
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        stack.append((ny, nx))

    if n_comp <= 1:
        return mask
    counts = np.bincount(labeled.ravel())
    counts[0] = 0
    # Score each component by area weighted by proximity to image center (ignores corner watermarks/brackets)
    cy_mid, cx_mid = h * 0.5, w * 0.5
    best_id = 0
    best_score = -1.0
    for cid in range(1, n_comp + 1):
        area = int(counts[cid])
        if area < max(24, int(h * w * min_area_frac)):
            continue
        ys_c, xs_c = np.where(labeled == cid)
        dy = (float(ys_c.mean()) - cy_mid) / max(h * 0.5, 1.0)
        dx = (float(xs_c.mean()) - cx_mid) / max(w * 0.5, 1.0)
        center_w = math.exp(-0.65 * (dx * dx + dy * dy))
        sc_val = float(area) * (0.25 + 0.75 * center_w)
        if sc_val > best_score:
            best_score = sc_val
            best_id = cid
    if best_id <= 0:
        best_id = int(np.argmax(counts))
    return labeled == best_id


def _load_explicit_ref_mask(ref_img_or_path: Any, h: int, w: int) -> np.ndarray | None:
    """Check for a verified pre-computed mask at `<ref_dir>/../ref_masks/<stem>_mask.png` or `<ref_dir>/<stem>_mask.png`."""
    if not isinstance(ref_img_or_path, (str, os.PathLike)):
        return None
    rp = Path(str(ref_img_or_path))
    cands = [
        rp.parent.parent / "ref_masks" / f"{rp.stem}_mask.png",
        rp.parent / f"{rp.stem}_mask.png",
    ]
    for mp in cands:
        if mp.is_file():
            m_rgba = _load_image_rgba(str(mp))
            if m_rgba.shape[0] != h or m_rgba.shape[1] != w:
                m_rgba = _resize_rgba(m_rgba, w, h)
            # Support grayscale mask OR RGBA alpha mask
            if np.any(m_rgba[..., 3] < 250) and np.any(m_rgba[..., 3] > 128):
                mask = m_rgba[..., 3] > 128
            else:
                mask = m_rgba[..., 0] > 128
            if float(mask.mean()) >= 0.002:
                return mask
    return None


def segment_ref_foreground(img_rgba_or_rgb: Any) -> tuple[np.ndarray, tuple[int, int, int, int], str]:
    """Segment reference foreground via (0) explicit mask, (1) alpha, (2) studio border flood-fill,
    or (3) shadow-invariant chromaticity + luminance border model + largest central subject extraction.

    Returns:
        `(mask_bool, bbox_xyxy, mode)` where `bbox_xyxy = (x0, y0, x1, y1)`.
    """
    rgba = _load_image_rgba(img_rgba_or_rgb)
    h, w = rgba.shape[:2]

    # 0. Explicit verified mask override (when staged in `ref_masks/<stem>_mask.png`)
    exp_mask = _load_explicit_ref_mask(img_rgba_or_rgb, h, w)
    if exp_mask is not None:
        return exp_mask, _mask_bbox(exp_mask), "explicit_mask"

    alpha = rgba[..., 3]

    # 1. Alpha channel segmentation
    if np.any(alpha < 250) and np.any(alpha > 128):
        mask = alpha > 128
        frac = float(mask.mean())
        if 0.002 <= frac <= 0.985:
            return mask, _mask_bbox(mask), "alpha"

    rgb_f = rgba[..., :3].astype(np.float32)
    border_pts = np.concatenate(
        [
            rgb_f[:3, :, :].reshape(-1, 3),
            rgb_f[-3:, :, :].reshape(-1, 3),
            rgb_f[:, :3, :].reshape(-1, 3),
            rgb_f[:, -3:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    bg_rgb = np.median(border_pts, axis=0)
    border_dist = np.linalg.norm(border_pts - bg_rgb[None, :], axis=1)
    uniform_frac = float((border_dist <= 28.0).mean())
    bg_lum = float(0.299 * bg_rgb[0] + 0.587 * bg_rgb[1] + 0.114 * bg_rgb[2])

    # 2. Studio backdrop flood-fill from image corners/borders (preserves interior highlights, drops stray noise!)
    is_studio = uniform_frac >= 0.72 or (bg_lum >= 225.0 and float((border_pts.min(axis=1) >= 205.0).mean()) >= 0.65)
    if is_studio:
        dist_all = np.linalg.norm(rgb_f - bg_rgb[None, None, :], axis=2)
        eligible = dist_all <= 28.0
        if float(bg_rgb.min()) >= 228.0:
            min_ch = rgb_f.min(axis=2)
            chroma = rgb_f.max(axis=2) - min_ch
            luma_w = 0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2]
            # Strip bright studio sweep & soft achromatic floor contact shadows connected to border
            eligible |= (min_ch >= 216.0) & (chroma <= 16.0)
            eligible |= (luma_w >= 165.0) & (chroma <= 18.0) & (dist_all <= 92.0)
        visited = _flood_fill_from_borders(eligible)
        fg_raw = ~visited
        # Punch out enclosed pure-white studio backdrop holes (e.g. open stock A-frame windows, trigger guards, handle loops)
        if float(bg_rgb.min()) >= 228.0:
            min_ch = rgb_f.min(axis=2)
            chroma = rgb_f.max(axis=2) - min_ch
            interior_white_hole = (min_ch >= 242.0) & (chroma <= 10.0)
            fg_raw = fg_raw & ~interior_white_hole
        fg_mask = _largest_central_component(_drop_tiny_noise_components(fg_raw))
        frac = float(fg_mask.mean())
        if 0.004 <= frac <= 0.97:
            return fg_mask, _mask_bbox(fg_mask), "studio_backdrop"

    # 3. Shadow-invariant chromaticity + luminance separation for textured backdrops (e.g., matte-black object on sand/wall)
    rgb_sum = rgb_f.sum(axis=2) + 12.0
    r_ch = rgb_f[..., 0] / rgb_sum
    g_ch = rgb_f[..., 1] / rgb_sum
    b_ch = rgb_f[..., 2] / rgb_sum
    b_sum = border_pts.sum(axis=1) + 12.0
    bg_rc = float(np.median(border_pts[:, 0] / b_sum))
    bg_gc = float(np.median(border_pts[:, 1] / b_sum))
    bg_bc = float(np.median(border_pts[:, 2] / b_sum))
    bg_chrom_spread = max(
        0.025,
        float(
            np.percentile(
                np.sqrt(
                    (border_pts[:, 0] / b_sum - bg_rc) ** 2
                    + (border_pts[:, 1] / b_sum - bg_gc) ** 2
                    + (border_pts[:, 2] / b_sum - bg_bc) ** 2
                ),
                90,
            )
        ),
    )
    chrom_dist = np.sqrt((r_ch - bg_rc) ** 2 + (g_ch - bg_gc) ** 2 + (b_ch - bg_bc) ** 2)
    gray = 0.299 * rgb_f[..., 0] + 0.587 * rgb_f[..., 1] + 0.114 * rgb_f[..., 2]
    b_gray = 0.299 * border_pts[:, 0] + 0.587 * border_pts[:, 1] + 0.114 * border_pts[:, 2]
    bg_gray_med = float(np.median(b_gray))
    bg_gray_std = max(12.0, float(np.std(b_gray)))
    # Background warmth / saturation check: shadows on warm sand keep warm chroma (R > B), dark metal/polymer is neutral!
    bg_sat = float(np.max(bg_rgb) - np.min(bg_rgb))
    pix_sat = rgb_f.max(axis=2) - rgb_f.min(axis=2)

    if bg_sat >= 24.0:
        # Colored textured backdrop (sand, wood, desk, foliage): require chromaticity divergence OR neutral dark subject!
        is_neutral_dark = (gray < min(bg_gray_med - 2.0 * bg_gray_std, 96.0)) & (pix_sat <= 26.0)
        is_chrom_fg = chrom_dist > max(0.055, bg_chrom_spread * 1.95)
        raw_fg = is_neutral_dark | (is_chrom_fg & (np.abs(gray - bg_gray_med) > 16.0))
    else:
        # Neutral/gray wall or studio gradient backdrop: flood-fill background by local luminance+chroma similarity!
        bg_elig = (np.abs(gray - bg_gray_med) <= max(36.0, bg_gray_std * 2.4)) & (chrom_dist <= max(0.045, bg_chrom_spread * 2.2))
        visited_bg = _flood_fill_from_borders(bg_elig)
        raw_fg = ~visited_bg

    # Clean noise & isolate the single primary central subject (removes scattered shell casings & watermarks!)
    fg_clean = _drop_tiny_noise_components(raw_fg)
    fg_mask = _largest_central_component(fg_clean, min_area_frac=0.008)
    frac = float(fg_mask.mean())
    if 0.015 <= frac <= 0.88:
        return fg_mask, _mask_bbox(fg_mask), "subject_segmented"

    # Final fallback: edge + border contrast + largest central component
    grad = _sobel_magnitude(gray)
    dist_all = np.linalg.norm(rgb_f - bg_rgb[None, None, :], axis=2)
    g95 = float(np.percentile(grad, 95)) + 1e-5
    d95 = float(np.percentile(dist_all, 95)) + 1e-5
    yy = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    center_prior = 0.35 + 0.65 * np.exp(-0.5 * ((xx / 0.65) ** 2 + (yy / 0.65) ** 2))
    sal = (0.55 * np.clip(grad / g95, 0.0, 1.5) + 0.45 * np.clip(dist_all / d95, 0.0, 1.5)) * center_prior
    sal_smooth = _box_blur_2d(sal, k=max(5, min(h, w) // 48 | 1))
    fg_mask = _largest_central_component(sal_smooth >= float(np.percentile(sal_smooth, 65)))
    frac = float(fg_mask.mean())
    if frac < 0.02 or frac > 0.96:
        fg_mask = np.zeros((h, w), dtype=bool)
        fg_mask[int(0.10 * h) : max(int(0.10 * h) + 1, int(0.90 * h)), int(0.10 * w) : max(int(0.10 * w) + 1, int(0.90 * w))] = True
    return fg_mask, _mask_bbox(fg_mask), "outdoor_perspective"


def _extract_clean_object_mask_from_rgba(
    rgba: np.ndarray,
    *,
    object_mask: np.ndarray | None = None,
) -> tuple[np.ndarray, bool]:
    """Return `(mod_mask_bool, has_real_alpha)` excluding Cycles shadow-catcher aprons safely.

    Protects thin translucent foliage/fins/glass: only trims wide semi-transparent shadow-catcher
    aprons (`128 < alpha < 240`) when solid opaque interior pixels (`alpha >= 240`) represent
    at least 50% of the `alpha > 128` region (so thin foliage/glass alpha cutouts are NEVER clipped).
    """
    h, w = rgba.shape[:2]
    alpha = rgba[..., 3]
    has_real_alpha = bool(np.any(alpha < 250) and np.any(alpha > 128))
    if object_mask is not None:
        m = np.asarray(object_mask, dtype=bool)
        if m.shape != (h, w):
            m_rgba = np.zeros((m.shape[0], m.shape[1], 4), dtype=np.uint8)
            m_rgba[..., 3] = np.where(m, 255, 0).astype(np.uint8)
            m = _resize_rgba(m_rgba, w, h)[..., 3] > 128
        return m, has_real_alpha

    if has_real_alpha:
        m_lo = alpha > 128
        m_hi = alpha >= 240
        lo_cnt = int(m_lo.sum())
        hi_cnt = int(m_hi.sum())
        # Detect translucent shadow-catcher floor aprons while protecting thin foliage/glass (`hi_cnt < 0.5*lo_cnt`)
        if lo_cnt >= 32 and hi_cnt >= max(16, int(0.50 * lo_cnt)):
            apron_cnt = lo_cnt - hi_cnt
            # Only strip when a meaningful translucent apron (> 3% of silhouette area) exists
            if apron_cnt > max(12, int(0.03 * lo_cnt)):
                m_clean = _dilate_box(m_hi, radius=1) & m_lo
                if int(m_clean.sum()) >= max(16, int(0.50 * lo_cnt)):
                    return m_clean, True
        return m_lo, True

    mod_mask, _, _ = segment_ref_foreground(rgba)
    return mod_mask, False


def place_tight_bbox_on_canvas(
    model_rgba: Any,
    ref_size: tuple[int, int],
    ref_bbox: tuple[int, int, int, int],
    bg_rgb: tuple[int, int, int] = (255, 255, 255),
    *,
    object_mask: np.ndarray | None = None,
) -> tuple[Any, np.ndarray]:
    """Crop `alpha > 128` tight bbox of `model_rgba` (excluding shadow-catcher aprons) and place inside `ref_bbox`.

    Eliminates uncropped framing-scale shrinkage (e.g. 18% smaller cap renders).
    Returns `(canvas_img_or_rgb_arr, placed_mask_bool)`.
    """
    rgba = _load_image_rgba(model_rgba)
    mod_mask, has_real_alpha = _extract_clean_object_mask_from_rgba(rgba, object_mask=object_mask)

    mx0, my0, mx1, my1 = _mask_bbox(mod_mask)
    crop_rgba = rgba[my0:my1, mx0:mx1]
    crop_mask = mod_mask[my0:my1, mx0:mx1]
    mw = max(1, mx1 - mx0)
    mh = max(1, my1 - my0)

    ref_w, ref_h = max(1, int(ref_size[0])), max(1, int(ref_size[1]))
    rx0, ry0, rx1, ry1 = [int(v) for v in ref_bbox]
    rw = max(1, rx1 - rx0)
    rh = max(1, ry1 - ry0)

    scale = min(rw / float(mw), rh / float(mh))
    nw = max(1, int(round(mw * scale)))
    nh = max(1, int(round(mh * scale)))
    ox = rx0 + (rw - nw) // 2
    oy = ry0 + (rh - nh) // 2

    resized_rgba = _resize_rgba(crop_rgba, nw, nh)
    # Resize binary mask cleanly alongside RGBA
    mask_rgba = np.zeros((crop_mask.shape[0], crop_mask.shape[1], 4), dtype=np.uint8)
    mask_rgba[..., 3] = np.where(crop_mask, 255, 0).astype(np.uint8)
    resized_mask = _resize_rgba(mask_rgba, nw, nh)[..., 3] > 128

    canvas = np.empty((ref_h, ref_w, 3), dtype=np.uint8)
    canvas[..., 0] = int(bg_rgb[0])
    canvas[..., 1] = int(bg_rgb[1])
    canvas[..., 2] = int(bg_rgb[2])
    placed_mask = np.zeros((ref_h, ref_w), dtype=bool)

    # Clip destination rectangle to canvas bounds safely
    dx0 = max(0, ox)
    dy0 = max(0, oy)
    dx1 = min(ref_w, ox + nw)
    dy1 = min(ref_h, oy + nh)
    if dx1 > dx0 and dy1 > dy0:
        sx0 = dx0 - ox
        sy0 = dy0 - oy
        sx1 = sx0 + (dx1 - dx0)
        sy1 = sy0 + (dy1 - dy0)
        patch = resized_rgba[sy0:sy1, sx0:sx1]
        pa = (patch[..., 3:4].astype(np.float32)) / 255.0
        # If input had no real alpha (opaque fallback), mask by foreground mask
        if not has_real_alpha:
            pa = np.where(resized_mask[sy0:sy1, sx0:sx1, None], 1.0, 0.0).astype(np.float32)
        bg_patch = canvas[dy0:dy1, dx0:dx1].astype(np.float32)
        blended = patch[..., :3].astype(np.float32) * pa + bg_patch * (1.0 - pa)
        canvas[dy0:dy1, dx0:dx1] = np.clip(blended + 0.5, 0.0, 255.0).astype(np.uint8)
        placed_mask[dy0:dy1, dx0:dx1] = resized_mask[sy0:sy1, sx0:sx1]

    if Image is not None:
        return Image.fromarray(canvas, mode="RGB"), placed_mask
    return canvas, placed_mask


def compose_clean_photo_comparison(
    ref_path: str | Path,
    model_beauty_rgba_or_path: Any,
    out_path: str | Path,
    *,
    object_mask: np.ndarray | None = None,
    out_size: int = 720,
    pad_frac: float = 0.08,
    bg_rgb: tuple[int, int, int] = (255, 255, 255),
    preserve_shadow_in_crop: bool = True,
    labels: tuple[str, str] | None = None,
) -> str:
    """Compose a 1:1 tight-bbox side-by-side comparison (`ref` vs `model`) immune to shadow-catcher zoom-out.

    Computes the model's tight square framing strictly from `object_mask` (or clean object alpha via
    `_extract_clean_object_mask_from_rgba`), while cropping from the beauty render WITH its grounded
    soft contact shadow intact inside `pad_frac` (when `preserve_shadow_in_crop=True`).
    """
    ref_rgba = _load_image_rgba(str(ref_path))
    mod_rgba = _load_image_rgba(model_beauty_rgba_or_path)

    ref_mask, ref_bbox, _ = segment_ref_foreground(str(ref_path))
    mod_mask, mod_has_alpha = _extract_clean_object_mask_from_rgba(mod_rgba, object_mask=object_mask)
    mod_bbox = _mask_bbox(mod_mask)

    def _flatten_to_bg(rgba_in: np.ndarray, has_alpha: bool) -> np.ndarray:
        if not has_alpha:
            return rgba_in[..., :3].copy()
        a = rgba_in[..., 3:4].astype(np.float32) / 255.0
        bg = np.array(bg_rgb, dtype=np.float32)[None, None, :]
        return np.clip(rgba_in[..., :3].astype(np.float32) * a + bg * (1.0 - a) + 0.5, 0.0, 255.0).astype(np.uint8)

    ref_has_alpha = bool(np.any(ref_rgba[..., 3] < 250) and np.any(ref_rgba[..., 3] > 128))
    ref_rgb = _flatten_to_bg(ref_rgba, ref_has_alpha)
    mod_rgb = _flatten_to_bg(mod_rgba, mod_has_alpha)

    if not preserve_shadow_in_crop:
        bg_u8 = np.array(bg_rgb, dtype=np.uint8)
        mod_rgb = np.where(mod_mask[..., None], mod_rgb, bg_u8[None, None, :])

    def _fit_square_by_bbox(rgb_arr: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
        h_a, w_a = rgb_arr.shape[:2]
        x0, y0, x1, y1 = [int(v) for v in bbox]
        bw = max(1, x1 - x0)
        bh = max(1, y1 - y0)
        side = max(1, int(round(max(bw, bh) * (1.0 + 2.0 * float(pad_frac)))))
        cx = 0.5 * (x0 + x1)
        cy = 0.5 * (y0 + y1)
        # Sample full square centered on the TRUE object bbox (preserving soft shadows inside the pad!)
        sx0 = int(round(cx - 0.5 * side))
        sy0 = int(round(cy - 0.5 * side))
        sx1 = sx0 + side
        sy1 = sy0 + side

        sq = np.empty((side, side, 4), dtype=np.uint8)
        sq[..., 0], sq[..., 1], sq[..., 2], sq[..., 3] = int(bg_rgb[0]), int(bg_rgb[1]), int(bg_rgb[2]), 255
        ix0 = max(0, sx0)
        iy0 = max(0, sy0)
        ix1 = min(w_a, sx1)
        iy1 = min(h_a, sy1)
        if ix1 > ix0 and iy1 > iy0:
            dx0 = ix0 - sx0
            dy0 = iy0 - sy0
            sq[dy0 : dy0 + (iy1 - iy0), dx0 : dx0 + (ix1 - ix0), :3] = rgb_arr[iy0:iy1, ix0:ix1]
        return _resize_rgba(sq, int(out_size), int(out_size))

    sz = max(128, int(out_size))
    left = _fit_square_by_bbox(ref_rgb, ref_bbox)
    right = _fit_square_by_bbox(mod_rgb, mod_bbox)

    gap = 12
    pad = 12
    hdr_h = 30 if labels else 0
    w_tot = pad * 2 + sz * 2 + gap
    h_tot = hdr_h + pad * 2 + sz
    canvas = np.full((h_tot, w_tot, 4), (24, 27, 34, 255), dtype=np.uint8)
    canvas[hdr_h + pad : hdr_h + pad + sz, pad : pad + sz] = left
    canvas[hdr_h + pad : hdr_h + pad + sz, pad + sz + gap : pad + sz * 2 + gap] = right

    if labels and Image is not None:
        im = Image.fromarray(canvas[..., :3], mode="RGB")
        draw = ImageDraw.Draw(im)
        f_lbl = _load_pil_font(14, bold=True)
        draw.text((pad, 7), str(labels[0]), fill=(34, 211, 238), font=f_lbl)
        draw.text((pad + sz + gap, 7), str(labels[1]), fill=(74, 222, 128), font=f_lbl)
        os.makedirs(os.path.dirname(os.path.abspath(str(out_path))), exist_ok=True)
        im.save(str(out_path), format="PNG")
        return os.path.abspath(str(out_path))

    return _save_png_rgba(canvas[..., :3], out_path)


def _edge_chamfer_distance(
    ref_gray: np.ndarray,
    mod_gray: np.ndarray,
    ref_mask: np.ndarray,
    mod_mask: np.ndarray,
) -> float:
    """Compute mean symmetric Euclidean distance (in px) between Sobel edge maps."""
    union_dil = _dilate_box(ref_mask | mod_mask, radius=2)
    g_ref = _sobel_magnitude(ref_gray) * union_dil
    g_mod = _sobel_magnitude(mod_gray) * union_dil

    t_ref = max(25.0, float(np.percentile(g_ref[union_dil], 82)) if np.any(union_dil) else 25.0)
    t_mod = max(25.0, float(np.percentile(g_mod[union_dil], 82)) if np.any(union_dil) else 25.0)
    pts_ref = np.argwhere(g_ref >= t_ref)
    pts_mod = np.argwhere(g_mod >= t_mod)
    if pts_ref.shape[0] == 0 or pts_mod.shape[0] == 0:
        return 0.0 if pts_ref.shape[0] == pts_mod.shape[0] else float(max(ref_gray.shape))

    if pts_ref.shape[0] > 600:
        pts_ref = pts_ref[:: max(1, pts_ref.shape[0] // 600)]
    if pts_mod.shape[0] > 600:
        pts_mod = pts_mod[:: max(1, pts_mod.shape[0] // 600)]

    pr = pts_ref.astype(np.float32)
    pm = pts_mod.astype(np.float32)
    d2 = np.sum((pr[:, None, :] - pm[None, :, :]) ** 2, axis=2)
    d_r2m = np.sqrt(np.min(d2, axis=1))
    d_m2r = np.sqrt(np.min(d2, axis=0))
    return float(0.5 * (np.mean(d_r2m) + np.mean(d_m2r)))


def compute_core_locked_part_diffs(
    ref_mask: np.ndarray,
    mod_mask: np.ndarray,
    *,
    ref_length_mm: float | None = None,
    facing_right: bool | None = None,
    max_shift_frac: float = 0.12,
) -> dict[str, Any]:
    """Compute core-locked silhouette IoU and signed per-extremity pixel/millimeter diffs.

    Searches integer `(dx, dy)` shifts around the tight-bbox alignment so peripheral
    attachment variations (e.g. longer stock, suppressor, moved optic) do not drag the
    core body off-center, then reports exact signed outer boundary deltas (`left`, `right`,
    `top`, `bottom` in px, plus `rear`, `front`, `top`, `bottom` in mm when `ref_length_mm`
    is supplied).
    """
    h, w = ref_mask.shape[:2]
    rx0, ry0, rx1, ry1 = _mask_bbox(ref_mask)
    rw = max(1, rx1 - rx0)
    rh = max(1, ry1 - ry0)

    # Downsample slightly for fast coarse search on large images, then refine 1px around peak
    scale = 1
    if max(h, w) > 360:
        scale = max(1, int(round(max(h, w) / 280.0)))
    r_sub = ref_mask[::scale, ::scale]
    m_sub = mod_mask[::scale, ::scale]
    sh, sw = r_sub.shape[:2]
    max_dx = max(2, int(round((rw / float(scale)) * max_shift_frac)))
    max_dy = max(2, int(round((rh / float(scale)) * max_shift_frac)))
    step_c = max(1, max(max_dx, max_dy) // 10)

    def _shifted_iou(rm: np.ndarray, mm: np.ndarray, dx: int, dy: int) -> float:
        mh, mw = rm.shape[:2]
        y_r0 = max(0, dy)
        y_r1 = min(mh, mh + dy)
        x_r0 = max(0, dx)
        x_r1 = min(mw, mw + dx)
        if y_r1 <= y_r0 or x_r1 <= x_r0:
            return 0.0
        y_m0 = max(0, -dy)
        y_m1 = y_m0 + (y_r1 - y_r0)
        x_m0 = max(0, -dx)
        x_m1 = x_m0 + (x_r1 - x_r0)
        r_crop = rm[y_r0:y_r1, x_r0:x_r1]
        m_crop = mm[y_m0:y_m1, x_m0:x_m1]
        inter = int(np.logical_and(r_crop, m_crop).sum())
        if inter == 0:
            return 0.0
        # Exact union across full canvas: |R| + |M| - |R n M|
        union = int(rm.sum()) + int(mm.sum()) - inter
        return float(inter) / float(max(union, 1))

    def _better(v: float, dx: int, dy: int, bv: float, bdx: int, bdy: int) -> bool:
        if v > bv + 1e-6:
            return True
        if abs(v - bv) <= 1e-6 and (dx * dx + dy * dy) < (bdx * bdx + bdy * bdy):
            return True
        return False

    best_dx_s, best_dy_s = 0, 0
    best_iou_s = _shifted_iou(r_sub, m_sub, 0, 0)
    for dy in range(-max_dy, max_dy + 1, step_c):
        for dx in range(-max_dx, max_dx + 1, step_c):
            v = _shifted_iou(r_sub, m_sub, dx, dy)
            if _better(v, dx, dy, best_iou_s, best_dx_s, best_dy_s):
                best_iou_s = v
                best_dx_s, best_dy_s = dx, dy

    # Fine 1-pixel refinement in downsampled space
    if step_c > 1:
        r_dx0, r_dy0 = best_dx_s, best_dy_s
        for dy in range(r_dy0 - step_c, r_dy0 + step_c + 1):
            for dx in range(r_dx0 - step_c, r_dx0 + step_c + 1):
                v = _shifted_iou(r_sub, m_sub, dx, dy)
                if _better(v, dx, dy, best_iou_s, best_dx_s, best_dy_s):
                    best_iou_s = v
                    best_dx_s, best_dy_s = dx, dy

    # Full-resolution fine search around scaled peak
    best_dx = best_dx_s * scale
    best_dy = best_dy_s * scale
    best_iou = _shifted_iou(ref_mask, mod_mask, best_dx, best_dy)
    fine_rad = max(1, scale)
    c_dx, c_dy = best_dx, best_dy
    for dy in range(c_dy - fine_rad, c_dy + fine_rad + 1):
        for dx in range(c_dx - fine_rad, c_dx + fine_rad + 1):
            v = _shifted_iou(ref_mask, mod_mask, dx, dy)
            if _better(v, dx, dy, best_iou, best_dx, best_dy):
                best_iou = v
                best_dx, best_dy = dx, dy

    # Signed outer extremity deltas after core lock: positive = model protrudes farther than ref
    mx0, my0, mx1, my1 = _mask_bbox(mod_mask)
    m_x0_s = mx0 + best_dx
    m_x1_s = mx1 + best_dx
    m_y0_s = my0 + best_dy
    m_y1_s = my1 + best_dy
    diff_left_px = float(rx0 - m_x0_s)
    diff_right_px = float(m_x1_s - rx1)
    diff_top_px = float(ry0 - m_y0_s)
    diff_bot_px = float(m_y1_s - ry1)

    out: dict[str, Any] = {
        "core_locked_iou": round(float(best_iou), 4),
        "core_shift_px": [int(best_dx), int(best_dy)],
        "part_diffs_px": {
            "left": round(diff_left_px, 2),
            "right": round(diff_right_px, 2),
            "top": round(diff_top_px, 2),
            "bottom": round(diff_bot_px, 2),
        },
        "px_per_mm": None,
        "part_diffs_mm": None,
    }
    if ref_length_mm is not None and float(ref_length_mm) > 1.0:
        px_per_mm = float(rw) / float(ref_length_mm)
        out["px_per_mm"] = round(px_per_mm, 4)
        if facing_right is True:
            rear_mm = diff_left_px / px_per_mm
            front_mm = diff_right_px / px_per_mm
            out["part_diffs_mm"] = {
                "rear": round(rear_mm, 2),
                "front": round(front_mm, 2),
                "top": round(diff_top_px / px_per_mm, 2),
                "bottom": round(diff_bot_px / px_per_mm, 2),
            }
        elif facing_right is False:
            rear_mm = diff_right_px / px_per_mm
            front_mm = diff_left_px / px_per_mm
            out["part_diffs_mm"] = {
                "rear": round(rear_mm, 2),
                "front": round(front_mm, 2),
                "top": round(diff_top_px / px_per_mm, 2),
                "bottom": round(diff_bot_px / px_per_mm, 2),
            }
        else:
            out["part_diffs_mm"] = {
                "left": round(diff_left_px / px_per_mm, 2),
                "right": round(diff_right_px / px_per_mm, 2),
                "top": round(diff_top_px / px_per_mm, 2),
                "bottom": round(diff_bot_px / px_per_mm, 2),
            }
    return out


def compute_pixel_verification_metrics(
    ref_img: Any,
    model_rgba: Any,
    *,
    brief_ratios: dict[str, float] | None = None,
    actual_ratios: dict[str, float] | None = None,
    ref_length_mm: float | None = None,
    facing_right: bool | None = None,
    ref_role: str = "",
    object_mask: np.ndarray | None = None,
    precomputed_ref_seg: tuple[np.ndarray, tuple[int, int, int, int], str] | None = None,
) -> dict[str, Any]:
    """Compute hard quantitative alignment & shape metrics between reference and model render."""
    ref_rgba = _load_image_rgba(ref_img)
    ref_h_img, ref_w_img = ref_rgba.shape[:2]
    if precomputed_ref_seg is not None:
        ref_mask, ref_bbox, seg_mode = precomputed_ref_seg
    else:
        ref_mask, ref_bbox, seg_mode = segment_ref_foreground(ref_img)
    rx0, ry0, rx1, ry1 = ref_bbox
    rw = max(1, rx1 - rx0)
    rh = max(1, ry1 - ry0)

    mod_rgba = _load_image_rgba(model_rgba)
    mod_raw_mask, _ = _extract_clean_object_mask_from_rgba(mod_rgba, object_mask=object_mask)
    mx0, my0, mx1, my1 = _mask_bbox(mod_raw_mask)
    mw = max(1, mx1 - mx0)
    mh = max(1, my1 - my0)

    bg_rgb = _sample_border_bg_rgb(ref_rgba) if seg_mode == "studio_backdrop" else (255, 255, 255)
    placed_canvas, placed_mask = place_tight_bbox_on_canvas(
        mod_rgba, (ref_w_img, ref_h_img), ref_bbox, bg_rgb=bg_rgb, object_mask=mod_raw_mask
    )
    placed_rgb = _load_image_rgba(placed_canvas)[..., :3]

    # 1. Silhouette IoU
    inter = int(np.logical_and(ref_mask, placed_mask).sum())
    union = int(np.logical_or(ref_mask, placed_mask).sum())
    iou = float(inter) / float(max(union, 1))

    # 2. Aspect ratio error %
    ref_aspect = float(rw) / float(rh)
    mod_aspect = float(mw) / float(mh)
    aspect_err_pct = abs(mod_aspect - ref_aspect) / max(ref_aspect, 1e-6) * 100.0

    # 3. 10-Slice horizontal width error % across 5%..95% height of ref_bbox
    # For single-hull slices (fill/span >= 0.72, e.g. caps/bottles/buildings), use outer bounding span `xs.max - xs.min + 1`.
    # For multi-branch slices separated by empty air (e.g. firearm mag + air + grip, tripod/chair legs), use mean filled
    # cross-sectional foreground pixel width so a 1 px branch-tip height delta never jumps across 200 px of empty air!
    slice_errs: list[float] = []
    min_denom = max(1.0, 0.08 * float(rw))
    for k in range(10):
        frac = 0.05 + 0.10 * k
        y_c = ry0 + frac * rh
        y_a = max(ry0, int(round(y_c - 0.025 * rh)))
        y_b = min(ry1, max(y_a + 1, int(round(y_c + 0.025 * rh))))
        band_h = float(max(1, y_b - y_a))

        band_r = ref_mask[y_a:y_b]
        band_m = placed_mask[y_a:y_b]
        xs_r = np.where(band_r)[1]
        xs_m = np.where(band_m)[1]
        span_r = float(int(xs_r.max()) - int(xs_r.min()) + 1) if xs_r.size else 0.0
        span_m = float(int(xs_m.max()) - int(xs_m.min()) + 1) if xs_m.size else 0.0
        fill_r = float(band_r.sum()) / band_h
        fill_m = float(band_m.sum()) / band_h
        is_multi_branch = (
            (span_r > 0.0 and (fill_r / span_r) < 0.72)
            or (span_m > 0.0 and (fill_m / span_m) < 0.72)
        )
        w_r = fill_r if is_multi_branch else span_r
        w_m = fill_m if is_multi_branch else span_m
        err_k = abs(w_m - w_r) / max(w_r, min_denom) * 100.0
        slice_errs.append(round(float(err_k), 3))
    slice_mean = float(np.mean(slice_errs)) if slice_errs else 0.0
    slice_max = float(np.max(slice_errs)) if slice_errs else 0.0

    # 4. Plumb-line overhang delta % (upper half vs lower half X extent)
    y_mid = ry0 + rh // 2

    def _half_extents(m: np.ndarray, ya: int, yb: int) -> tuple[float, float, float]:
        xs = np.where(m[ya:yb])[1]
        if xs.size == 0:
            mid = float(rx0 + rw * 0.5)
            return mid, mid, mid
        xl = float(xs.min())
        xr = float(xs.max())
        return xl, xr, 0.5 * (xl + xr)

    r_ul, r_ur, r_uc = _half_extents(ref_mask, ry0, max(ry0 + 1, y_mid))
    r_ll, r_lr, r_lc = _half_extents(ref_mask, min(ry1 - 1, y_mid), ry1)
    m_ul, m_ur, m_uc = _half_extents(placed_mask, ry0, max(ry0 + 1, y_mid))
    m_ll, m_lr, m_lc = _half_extents(placed_mask, min(ry1 - 1, y_mid), ry1)

    d_right = (m_lr - m_ur) - (r_lr - r_ur)
    d_left = (m_ll - m_ul) - (r_ll - r_ul)
    d_center = (m_lc - m_uc) - (r_lc - r_uc)
    plumb_err_pct = max(abs(d_right), abs(d_left), abs(d_center)) / float(rw) * 100.0

    # 5. Center of mass offset %
    rys, rxs = np.where(ref_mask)
    mys, mxs = np.where(placed_mask)
    if rxs.size and mxs.size:
        com_dist = math.hypot(float(mxs.mean() - rxs.mean()), float(mys.mean() - rys.mean()))
        com_err_pct = com_dist / max(math.hypot(float(rw), float(rh)), 1.0) * 100.0
    else:
        com_err_pct = 100.0

    # 6. Symmetric Sobel edge Chamfer distance (px)
    ref_gray = (
        0.299 * ref_rgba[..., 0].astype(np.float32)
        + 0.587 * ref_rgba[..., 1].astype(np.float32)
        + 0.114 * ref_rgba[..., 2].astype(np.float32)
    )
    mod_gray = (
        0.299 * placed_rgb[..., 0].astype(np.float32)
        + 0.587 * placed_rgb[..., 1].astype(np.float32)
        + 0.114 * placed_rgb[..., 2].astype(np.float32)
    )
    chamfer_px = _edge_chamfer_distance(ref_gray, mod_gray, ref_mask, placed_mask)

    # 7. Brief ratio comparison (when brief ratios & actual ratios are supplied)
    brief_ratio_err_pct: float | None = None
    brief_ratio_details: dict[str, float] = {}
    if isinstance(brief_ratios, dict) and isinstance(actual_ratios, dict):
        errs_b: list[float] = []
        for k, bval in brief_ratios.items():
            if k not in actual_ratios:
                continue
            try:
                bf = float(bval)
                af = float(actual_ratios[k])
            except (TypeError, ValueError):
                continue
            if abs(bf) < 1e-6:
                continue
            pct = abs(af - bf) / abs(bf) * 100.0
            brief_ratio_details[k] = round(pct, 3)
            errs_b.append(pct)
        if errs_b:
            brief_ratio_err_pct = round(max(errs_b), 3)

    # 8. Core-locked alignment IoU + per-extremity pixel/mm diffs
    core_diff = compute_core_locked_part_diffs(
        ref_mask,
        placed_mask,
        ref_length_mm=ref_length_mm,
        facing_right=facing_right,
    )

    # 9. Unmapped-variant distortion guardrail hint (prevents squishing a part to fit a different variant photo!)
    variant_mismatch_hint = ""
    max_part_mm = 0.0
    if isinstance(core_diff.get("part_diffs_mm"), dict):
        max_part_mm = max((abs(float(v)) for v in core_diff["part_diffs_mm"].values()), default=0.0)
    if aspect_err_pct > 5.0 or max_part_mm > 15.0:
        variant_mismatch_hint = (
            f"Large extremity/aspect delta (aspect_err={aspect_err_pct:.1f}%, max_part_diff={max_part_mm:.1f} mm) — "
            "verify whether this reference photo depicts a DIFFERENT modular attachment/variant option (bind per-ref "
            "`loadout_parts` / `part_offsets` in `asset_spec.json` — NEVER squish a part horizontally to fit the wrong variant!)."
        )

    return {
        "segmentation_mode": seg_mode,
        "role": str(ref_role or "").strip().lower(),
        "ref_size": [int(ref_w_img), int(ref_h_img)],
        "ref_bbox": [int(rx0), int(ry0), int(rx1), int(ry1)],
        "ref_aspect": round(ref_aspect, 4),
        "model_aspect": round(mod_aspect, 4),
        "silhouette_iou": round(iou, 4),
        "core_locked_iou": core_diff["core_locked_iou"],
        "core_shift_px": core_diff["core_shift_px"],
        "part_diffs_px": core_diff["part_diffs_px"],
        "part_diffs_mm": core_diff["part_diffs_mm"],
        "px_per_mm": core_diff["px_per_mm"],
        "aspect_ratio_err_pct": round(aspect_err_pct, 3),
        "slice_10_width_err_pct": round(slice_mean, 3),
        "slice_10_max_err_pct": round(slice_max, 3),
        "slice_10_errors_pct": slice_errs,
        "variant_mismatch_hint": variant_mismatch_hint,
        "plumb_line_overhang_err_pct": round(plumb_err_pct, 3),
        "center_of_mass_err_pct": round(com_err_pct, 3),
        "edge_chamfer_px": round(chamfer_px, 3),
        "brief_ratio_err_pct": brief_ratio_err_pct,
        "brief_ratio_details": brief_ratio_details,
    }


def _load_pil_font(size: int, bold: bool = False):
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


def build_4panel_arrays(
    ref_img: Any,
    model_rgba: Any,
    metrics: dict[str, Any] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, dict[str, Any]]:
    """Build the 4 aligned RGB uint8 numpy arrays `(ref_ticks, model_aligned, ghost_50, diff_rgb)`.

    Works both WITH and WITHOUT Pillow installed.
    """
    ref_rgba = _load_image_rgba(ref_img)
    ref_h, ref_w = ref_rgba.shape[:2]
    ref_mask, ref_bbox, seg_mode = segment_ref_foreground(ref_img)
    if not metrics:
        metrics = compute_pixel_verification_metrics(ref_img, model_rgba)

    bg_rgb = _sample_border_bg_rgb(ref_rgba) if seg_mode == "studio_backdrop" else (255, 255, 255)
    placed_canvas, placed_mask = place_tight_bbox_on_canvas(
        model_rgba, (ref_w, ref_h), ref_bbox, bg_rgb=bg_rgb
    )
    mod_rgb = _load_image_rgba(placed_canvas)[..., :3]
    ref_rgb = ref_rgba[..., :3].copy()

    # Panel 1: Reference with subtle 10% ruler ticks + bbox frame
    p1 = ref_rgb.copy()
    tick_col = np.array([34, 211, 238], dtype=np.uint8)
    tick_len = max(6, min(ref_w, ref_h) // 40)
    for k in range(1, 10):
        tx = int(round(ref_w * (k / 10.0)))
        ty = int(round(ref_h * (k / 10.0)))
        if 0 <= tx < ref_w:
            p1[:tick_len, tx] = tick_col
            p1[-tick_len:, tx] = tick_col
        if 0 <= ty < ref_h:
            p1[ty, :tick_len] = tick_col
            p1[ty, -tick_len:] = tick_col
    rx0, ry0, rx1, ry1 = ref_bbox
    rx1_c = min(ref_w - 1, max(rx0, rx1 - 1))
    ry1_c = min(ref_h - 1, max(ry0, ry1 - 1))
    p1[ry0, rx0 : rx1_c + 1] = tick_col
    p1[ry1_c, rx0 : rx1_c + 1] = tick_col
    p1[ry0 : ry1_c + 1, rx0] = tick_col
    p1[ry0 : ry1_c + 1, rx1_c] = tick_col

    # Panel 2: Tight-bbox aligned Model
    p2 = mod_rgb

    # Panel 3: 50% Ghost Stack Overlay
    p3 = np.clip(0.50 * ref_rgb.astype(np.float32) + 0.50 * mod_rgb.astype(np.float32) + 0.5, 0, 255).astype(np.uint8)

    # Panel 4: Red / Cyan / White Silhouette & Edge Diff
    p4 = np.full((ref_h, ref_w, 3), (18, 22, 30), dtype=np.uint8)
    overlap = ref_mask & placed_mask
    missing = ref_mask & ~placed_mask
    excess = placed_mask & ~ref_mask
    p4[overlap] = (242, 246, 252)
    p4[missing] = (239, 68, 68)
    p4[excess] = (34, 211, 238)

    # Overlay crisp internal edge mismatches on top of overlap white
    ref_gray = (0.299 * ref_rgb[..., 0] + 0.587 * ref_rgb[..., 1] + 0.114 * ref_rgb[..., 2]).astype(np.float32)
    mod_gray = (0.299 * mod_rgb[..., 0] + 0.587 * mod_rgb[..., 1] + 0.114 * mod_rgb[..., 2]).astype(np.float32)
    g_r = _sobel_magnitude(ref_gray) > 55.0
    g_m = _sobel_magnitude(mod_gray) > 55.0
    p4[overlap & g_r & ~g_m] = (255, 130, 120)
    p4[overlap & g_m & ~g_r] = (100, 225, 250)

    return p1, p2, p3, p4, metrics


def compose_4panel_ref_diff(
    ref_img: Any,
    model_rgba: Any,
    metrics: dict[str, Any] | None = None,
    title: str = "",
    *,
    panel_width: int = 440,
) -> Any:
    """Build the 4-panel quantitative reference verification strip as a PIL Image.

    Panels:
      1. Reference w/ 10% ruler ticks
      2. Tight-bbox aligned Model Render
      3. 50% Translucent Ghost Stack Overlay (`Image.blend`)
      4. Red/Cyan/White Silhouette & Edge Diff w/ IoU / Aspect / 10-Slice / Plumb badge
    """
    if metrics is None:
        metrics = compute_pixel_verification_metrics(ref_img, model_rgba)

    p1_arr, p2_arr, p3_arr, p4_arr, metrics = build_4panel_arrays(ref_img, model_rgba, metrics)
    src_h, src_w = p1_arr.shape[:2]
    pw = max(240, int(panel_width))
    ph = max(180, int(round(pw * (src_h / max(src_w, 1)))))

    if Image is None:
        # Pure-NumPy horizontal concatenation fallback when called inside Blender without Pillow
        gap = 8
        out = np.full((ph, pw * 4 + gap * 3, 3), (20, 24, 32), dtype=np.uint8)
        for i, arr in enumerate((p1_arr, p2_arr, p3_arr, p4_arr)):
            rgba_tmp = np.empty((arr.shape[0], arr.shape[1], 4), dtype=np.uint8)
            rgba_tmp[..., :3] = arr
            rgba_tmp[..., 3] = 255
            rs = _resize_rgba(rgba_tmp, pw, ph)[..., :3]
            x0 = i * (pw + gap)
            out[:, x0 : x0 + pw] = rs
        return out

    im1 = Image.fromarray(p1_arr, mode="RGB").resize((pw, ph), Image.Resampling.LANCZOS)
    im2 = Image.fromarray(p2_arr, mode="RGB").resize((pw, ph), Image.Resampling.LANCZOS)
    im3_blend = Image.blend(im1, im2, 0.50)
    im4 = Image.fromarray(p4_arr, mode="RGB").resize((pw, ph), Image.Resampling.LANCZOS)

    # Draw 10% labels on Panel 1
    d1 = ImageDraw.Draw(im1)
    f_tiny = _load_pil_font(11, bold=True)
    for pct in (20, 40, 60, 80):
        tx = int(round(pw * pct / 100.0))
        d1.text((max(2, tx - 10), 10), f"{pct}%", fill=(34, 211, 238), font=f_tiny)

    # Draw numeric metrics + Red/Cyan/White legend on Panel 4
    d4 = ImageDraw.Draw(im4)
    iou = float(metrics.get("silhouette_iou", 0.0))
    asp = float(metrics.get("aspect_ratio_err_pct", 0.0))
    slc = float(metrics.get("slice_10_width_err_pct", 0.0))
    plb = float(metrics.get("plumb_line_overhang_err_pct", 0.0))
    badge_col = (34, 197, 94) if iou >= 0.93 else ((245, 158, 11) if iou >= 0.88 else (239, 68, 68))

    f_badge = _load_pil_font(13, bold=True)
    badge_txt = f"IoU={iou:.3f} | Aspect d={asp:.1f}% | 10-Slice d={slc:.1f}% | Plumb d={plb:.1f}%"
    b_box = d4.textbbox((0, 0), badge_txt, font=f_badge)
    bw, bh = b_box[2] - b_box[0], b_box[3] - b_box[1]
    d4.rounded_rectangle([6, 6, min(pw - 6, 18 + bw), 14 + bh], radius=5, fill=(15, 23, 42), outline=badge_col, width=2)
    d4.text((12, 9), badge_txt, fill=badge_col, font=f_badge)

    if str(metrics.get("normal_audit_mode") or "") == "local_crease_fallback":
        na_fb = metrics.get("normal_audit") or {}
        cf1_fb = na_fb.get("interior_crease_f1")
        cf1_s = f"{float(cf1_fb):.2f}" if isinstance(cf1_fb, (int, float)) else "n/a"
        if na_fb.get("flat_slab_defect") or na_fb.get("flat_box_defect"):
            fb_tag, fb_col = f"3D FALLBACK (NO NB3): crease_F1={cf1_s} [FLAT SLAB]", (239, 68, 68)
        elif na_fb.get("localized_3d_defect") or na_fb.get("pass_3d_form") is False:
            fb_tag, fb_col = f"3D FALLBACK (NO NB3): crease_F1={cf1_s} [LOW RELIEF]", (245, 158, 11)
        else:
            fb_tag, fb_col = f"3D FALLBACK (NO NB3): crease_F1={cf1_s} [RELIEF OK]", (34, 211, 238)
        fb_box = d4.textbbox((0, 0), fb_tag, font=f_tiny)
        fbw, fbh = fb_box[2] - fb_box[0], fb_box[3] - fb_box[1]
        y_fb = 18 + bh
        d4.rounded_rectangle([6, y_fb, min(pw - 6, 16 + fbw), y_fb + fbh + 6], radius=4, fill=(15, 23, 42), outline=fb_col, width=1)
        d4.text((11, y_fb + 3), fb_tag, fill=fb_col, font=f_tiny)

    legend_txt = "WHITE=Overlap  RED=Ref Missing  CYAN=Model Excess"
    l_box = d4.textbbox((0, 0), legend_txt, font=f_tiny)
    lw, lh = l_box[2] - l_box[0], l_box[3] - l_box[1]
    d4.rounded_rectangle([6, ph - lh - 12, min(pw - 6, 16 + lw), ph - 4], radius=4, fill=(15, 23, 42))
    d4.text((11, ph - lh - 9), legend_txt, fill=(220, 228, 238), font=f_tiny)

    pad = 12
    gap = 10
    lbl_h = 28
    title_h = 34 if title else 0
    canvas_w = pad * 2 + pw * 4 + gap * 3
    canvas_h = title_h + pad * 2 + lbl_h + ph
    canvas = Image.new("RGB", (canvas_w, canvas_h), (20, 24, 32))
    draw = ImageDraw.Draw(canvas)

    if title:
        f_title = _load_pil_font(16, bold=True)
        draw.rectangle([0, 0, canvas_w, title_h], fill=(27, 33, 45))
        draw.text((pad, 7), title, fill=(238, 242, 247), font=f_title)

    f_lbl = _load_pil_font(13, bold=True)
    panel_defs = [
        ("1. REFERENCE (10% GRID)", im1, (34, 211, 238)),
        ("2. TIGHT-BBOX MODEL", im2, (238, 242, 247)),
        ("3. 50% GHOST OVERLAY", im3_blend, (245, 158, 11)),
        ("4. SILHOUETTE & EDGE DIFF", im4, badge_col),
    ]
    y0 = title_h + pad
    for idx, (lbl, im_p, col) in enumerate(panel_defs):
        x0 = pad + idx * (pw + gap)
        draw.rectangle([x0 - 1, y0 - 1, x0 + pw, y0 + lbl_h + ph], outline=(48, 58, 76), width=1)
        draw.rectangle([x0, y0, x0 + pw - 1, y0 + lbl_h - 1], fill=(27, 33, 45))
        draw.text((x0 + 8, y0 + 6), lbl, fill=col, font=f_lbl)
        canvas.paste(im_p, (x0, y0 + lbl_h))

    return canvas


# ---------------------------------------------------------------------------
# Blender GPU Cycles Verification & Pose-Solver Functions (Lazy bpy)
# ---------------------------------------------------------------------------

def _select_scene_targets() -> list[Any]:
    bpy = _require_bpy()
    excluded = set()
    for col in bpy.data.collections:
        nm = col.name
        if (
            bool(col.get("vf_ignore_qa"))
            or bool(col.get("vf_no_export"))
            or nm in {"SC_Studio", "PreviewStudio", "QA_Studio", "VF_RefStudio_ref"}
            or nm.endswith(("_ref", "_LOD1", "_LOD2", "_LOD3"))
            or nm.startswith("EXPORT_")
        ):
            excluded.update(col.all_objects)
    obs = [
        o
        for o in bpy.context.scene.objects
        if o.type == "MESH"
        and o not in excluded
        and not bool(o.get("vf_ignore_qa"))
        and not bool(o.get("vf_no_export"))
        and not o.hide_render
    ]
    non_cube = [o for o in obs if o.name != "Cube"]
    return non_cube or obs


def _targets_world_bbox(targets: list[Any]):
    from mathutils import Vector  # type: ignore

    _, core = _load_vflib_mods()
    return core.world_bbox(targets)


def setup_product_verification_studio(
    sc: Any,
    target_lo: Any,
    target_hi: Any,
    *,
    white_bg: bool = True,
) -> tuple[Any, Any]:
    """Create pure-white studio + off-camera dark negative-fill cards (`visible_camera=False`).

    Prevents gray bounce washout on dark wool, patent leather, and mirror brass.
    """
    bpy = _require_bpy()
    from mathutils import Vector  # type: ignore

    _, core = _load_vflib_mods()
    col = core.fresh_collection("VF_RefStudio_ref")

    lo = Vector(target_lo)
    hi = Vector(target_hi)
    center = (lo + hi) * 0.5
    radius = max((hi - lo).length * 0.5, 0.12)

    def _add_area(name: str, off: tuple[float, float, float], size: float, energy: float, color=(1.0, 1.0, 1.0)):
        ld = bpy.data.lights.new(name, "AREA")
        ld.size = size
        ld.energy = energy
        ld.color = color
        ob = bpy.data.objects.new(name, ld)
        col.objects.link(ob)
        loc = center + Vector(off) * radius
        ob.location = loc
        ob.rotation_euler = (center - loc).to_track_quat("-Z", "Y").to_euler()
        return ob

    scale_e = radius * radius
    _add_area("VF_RefKey", (1.7, -1.5, 2.5), radius * 1.9, 105.0 * scale_e, (1.0, 0.99, 0.97))
    _add_area("VF_RefFill", (-2.0, -1.1, 1.1), radius * 2.1, 46.0 * scale_e, (0.93, 0.96, 1.0))
    _add_area("VF_RefRim", (-0.8, 2.2, 1.9), radius * 1.6, 58.0 * scale_e, (1.0, 1.0, 1.0))

    # Off-camera matte-black negative-fill cards (`visible_camera=False`) to protect deep shadows & speculars
    neg_mat = bpy.data.materials.get("VF_NegFillCardMat") or bpy.data.materials.new("VF_NegFillCardMat")
    if getattr(neg_mat, "node_tree", None) is None:
        neg_mat.use_nodes = True
    nt_m = neg_mat.node_tree
    nt_m.nodes.clear()
    out_m = nt_m.nodes.new("ShaderNodeOutputMaterial")
    bsdf_m = nt_m.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf_m.inputs["Base Color"].default_value = (0.01, 0.01, 0.012, 1.0)
    bsdf_m.inputs["Roughness"].default_value = 0.88
    nt_m.links.new(bsdf_m.outputs["BSDF"], out_m.inputs["Surface"])

    for cname, offset, sx, sy in (
        ("VF_NegFill_L", (-2.35, -0.4, 0.35), radius * 1.8, radius * 1.5),
        ("VF_NegFill_R", (2.35, -0.4, 0.35), radius * 1.8, radius * 1.5),
        ("VF_NegFill_TopFront", (0.2, -2.1, 2.2), radius * 2.0, radius * 1.4),
    ):
        bpy.ops.mesh.primitive_plane_add(size=1.0, location=center + Vector(offset) * radius)
        card = bpy.context.active_object
        card.name = cname
        card.scale = (sx, sy, 1.0)
        card.rotation_euler = (center - card.location).to_track_quat("-Z", "Y").to_euler()
        card.data.materials.append(neg_mat)
        card.visible_camera = False
        for c in list(card.users_collection):
            c.objects.unlink(card)
        col.objects.link(card)

    world = bpy.data.worlds.new("VF_RefStudioWorld")
    if getattr(world, "node_tree", None) is None:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    w_out = nt.nodes.new("ShaderNodeOutputWorld")
    lp = nt.nodes.new("ShaderNodeLightPath")
    env_bg = nt.nodes.new("ShaderNodeBackground")
    env_bg.inputs["Color"].default_value = (0.90, 0.92, 0.95, 1.0) if white_bg else (0.55, 0.60, 0.68, 1.0)
    env_bg.inputs["Strength"].default_value = 0.85
    cam_bg = nt.nodes.new("ShaderNodeBackground")
    cam_bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0) if white_bg else (0.82, 0.85, 0.89, 1.0)
    cam_bg.inputs["Strength"].default_value = 1.0
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(env_bg.outputs["Background"], mix.inputs[1])
    nt.links.new(cam_bg.outputs["Background"], mix.inputs[2])
    nt.links.new(mix.outputs["Shader"], w_out.inputs["Surface"])

    sc.world = world
    return col, world


def _frame_pose_camera(
    cam: Any,
    lo: Any,
    hi: Any,
    *,
    lens_mm: float,
    azimuth_deg: float,
    elevation_deg: float,
    roll_deg: float,
    res_x: int,
    res_y: int,
    distance_scale: float = 1.08,
) -> None:
    from mathutils import Quaternion, Vector  # type: ignore

    center = (Vector(lo) + Vector(hi)) * 0.5
    radius = max((Vector(hi) - Vector(lo)).length * 0.5, 0.05)
    cam.data.type = "PERSP"
    cam.data.lens = float(lens_mm)
    aspect = res_x / max(res_y, 1)
    fov_h = 2.0 * math.atan(cam.data.sensor_width / (2.0 * max(float(lens_mm), 8.0)))
    fov_v = 2.0 * math.atan(math.tan(fov_h * 0.5) / aspect)
    dist = radius / max(math.sin(min(fov_h, fov_v) * 0.5), 0.12) * float(distance_scale)

    az = math.radians(float(azimuth_deg))
    el = math.radians(float(elevation_deg))
    d = Vector((math.sin(az) * math.cos(el), math.cos(az) * math.cos(el), math.sin(el)))
    loc = center + d * dist
    direction = center - loc
    rot_q = direction.to_track_quat("-Z", "Y")
    roll_q = Quaternion((0.0, 0.0, 1.0), math.radians(float(roll_deg)))
    cam.location = loc
    cam.rotation_euler = (rot_q @ roll_q).to_euler()
    cam.data.clip_start = max(0.005, dist / 500.0)
    cam.data.clip_end = max(dist * 25.0, 200.0)


def _rotate_rgba_2d(rgba: np.ndarray, angle_deg: float) -> np.ndarray:
    """Fast pure-NumPy 2D image rotation around center (transparent padding) for coarse roll check."""
    if abs(angle_deg) < 1e-4:
        return rgba
    h, w = rgba.shape[:2]
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    cx, cy = (w - 1) * 0.5, (h - 1) * 0.5
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dx = xx - cx
    dy = yy - cy
    sx = np.rint(cx + ca * dx + sa * dy).astype(np.int32)
    sy = np.rint(cy - sa * dx + ca * dy).astype(np.int32)
    valid = (sx >= 0) & (sx < w) & (sy >= 0) & (sy < h)
    out = np.zeros_like(rgba)
    out[valid] = rgba[sy[valid], sx[valid]]
    return out


def solve_reference_camera_pose(
    sc: Any,
    targets: list[Any],
    ref_img_path: str | Path,
    init_pose: dict[str, Any] | None = None,
    *,
    samples: int = 12,
    res: int = 420,
    update_spec: bool = False,
    spec_path: str | Path | None = None,
    ref_index: int = 0,
    out_best_png: str | Path | None = None,
    geometry_engine: str = "cycles",
) -> dict[str, Any]:
    """2-stage coarse -> fine camera pose search maximizing tight-bbox `silhouette_iou`.

    Sweeps `(lens_mm, azimuth_deg, elevation_deg, roll_deg)` using either:
    - `geometry_engine="fast"` / `"auto"`: ~16 ms/frame `BLENDER_WORKBENCH` silhouette sweep + EEVEE normal tie-breaker (~4 s total!), or
    - `geometry_engine="cycles"` (default): GPU-only `film_transparent=True` Cycles renders.
    """
    bpy = _require_bpy()
    bake, core = _load_vflib_mods()
    use_fast = str(geometry_engine or "cycles").strip().lower() in ("fast", "workbench", "eevee")

    ref_rgba = _load_image_rgba(str(ref_img_path))
    rh, rw = ref_rgba.shape[:2]
    aspect = rw / max(rh, 1)
    if rw >= rh:
        res_x = int(res)
        res_y = max(128, int(round(res / max(aspect, 0.25))))
        c_res_x = min(256, res_x)
        c_res_y = max(96, int(round(c_res_x / max(aspect, 0.25))))
    else:
        res_y = int(res)
        res_x = max(128, int(round(res * aspect)))
        c_res_y = min(256, res_y)
        c_res_x = max(96, int(round(c_res_y * aspect)))

    lo, hi = _targets_world_bbox(targets)
    pose0 = dict(init_pose or {})
    az0 = float(pose0.get("azimuth_deg", 30.0))
    el0 = float(pose0.get("elevation_deg", 16.0))
    lens0 = float(pose0.get("lens_mm", 50.0))
    roll0 = float(pose0.get("roll_deg", 0.0))
    dist_s = float(pose0.get("distance_scale", 1.08))

    saved_cam = sc.camera
    saved_world = sc.world
    saved_eng = sc.render.engine
    saved_rx, saved_ry = sc.render.resolution_x, sc.render.resolution_y
    saved_pct = sc.render.resolution_percentage
    saved_transp = sc.render.film_transparent
    saved_fmt = sc.render.image_settings.file_format
    saved_cm = sc.render.image_settings.color_mode
    saved_hide = {o: o.hide_render for o in sc.objects}

    studio_col = None
    studio_world = None
    tmp_dir = tempfile.mkdtemp(prefix="vf_pose_")
    try:
        for o in sc.objects:
            o.hide_render = o not in targets

        if use_fast:
            studio_col = core.fresh_collection("VF_RefStudio_ref")
        else:
            studio_col, studio_world = setup_product_verification_studio(sc, lo, hi, white_bg=True)
        cam_data = bpy.data.cameras.new("VF_PoseSolveCam")
        cam = bpy.data.objects.new("VF_PoseSolveCam", cam_data)
        studio_col.objects.link(cam)
        sc.camera = cam

        if not use_fast:
            bake.enable_cycles_gpu(sc, use_denoising=False)
        else:
            bake.configure_safe_threads(sc)
        sc.render.resolution_percentage = 100
        sc.render.film_transparent = True
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_mode = "RGBA"

        def _render_pose_rgba(lens_v: float, az_v: float, el_v: float, roll_v: float, rx_v: int, ry_v: int, smp_v: int, tag: str) -> str:
            sc.render.resolution_x = rx_v
            sc.render.resolution_y = ry_v
            _frame_pose_camera(
                cam,
                lo,
                hi,
                lens_mm=lens_v,
                azimuth_deg=az_v,
                elevation_deg=el_v,
                roll_deg=roll_v,
                res_x=rx_v,
                res_y=ry_v,
                distance_scale=dist_s,
            )
            tmp_png = os.path.join(tmp_dir, f"{tag}.png")
            if use_fast:
                return render_model_silhouette_fast(sc, cam, tmp_png, clay_preview=False)
            sc.cycles.samples = max(4, int(smp_v))
            bake.render_still_safe(sc, tmp_png, cooldown=0.0)
            return tmp_png

        ref_full_mask, ref_full_bbox, ref_full_seg_mode = segment_ref_foreground(str(ref_img_path))
        ref_full_seg = (ref_full_mask, ref_full_bbox, ref_full_seg_mode)

        def _eval_pose(lens_v: float, az_v: float, el_v: float, roll_v: float, tag: str) -> tuple[tuple[float, float], str]:
            tmp_png = _render_pose_rgba(lens_v, az_v, el_v, roll_v, res_x, res_y, samples, tag)
            score = _fast_silhouette_pose_score(ref_full_mask, ref_full_bbox, tmp_png)
            return score, tmp_png

        # Stage 1: Perspective focal-length + full/seeded azimuth/elevation search (+ free 2D roll check!)
        coarse_cands: list[tuple[tuple[float, float], dict[str, float]]] = []
        if "azimuth_deg" in pose0:
            coarse_az = [az0 + d for d in (-20.0, -10.0, 0.0, 10.0, 20.0)]
        else:
            # Full-hemisphere sweep when azimuth is unknown (never traps solver at 30 deg when photo is -90 or +90!)
            coarse_az = [-150.0, -120.0, -90.0, -60.0, -30.0, 0.0, 30.0, 60.0, 90.0, 120.0, 150.0]
        coarse_el = [max(-30.0, min(75.0, el0 + d)) for d in (-10.0, 0.0, 10.0)]
        coarse_lens = [lens0] if "lens_mm" in pose0 else [35.0, 50.0, 85.0]
        # Preserve exact explicit/subject mask when evaluating coarse candidates!
        m_rgba_tmp = np.zeros((rh, rw, 4), dtype=np.uint8)
        m_rgba_tmp[..., 3] = np.where(ref_full_mask, 255, 0).astype(np.uint8)
        ref_coarse_mask = _resize_rgba(m_rgba_tmp, c_res_x, c_res_y)[..., 3] > 128
        ref_coarse_bbox = _mask_bbox(ref_coarse_mask)

        idx = 0
        for lv in coarse_lens:
            for av in coarse_az:
                for ev in coarse_el:
                    idx += 1
                    c_png = _render_pose_rgba(lv, av, ev, 0.0, c_res_x, c_res_y, max(4, min(int(samples), 8)), f"coarse_{idx:03d}")
                    c_arr = _load_image_rgba(c_png)
                    for r_sign_ang in (-6.0, -3.0, 0.0, 3.0, 6.0):
                        rot_arr = _rotate_rgba_2d(c_arr, r_sign_ang)
                        sc_c = _fast_silhouette_pose_score(ref_coarse_mask, ref_coarse_bbox, rot_arr)
                        # Both signs will be tested in 3D during Stage 2
                        coarse_cands.append((sc_c, {"lens_mm": lv, "azimuth_deg": av, "elevation_deg": ev, "roll_deg": r_sign_ang}))

        coarse_cands.sort(key=lambda item: item[0], reverse=True)
        top_seed = coarse_cands[0][1] if coarse_cands else {"lens_mm": lens0, "azimuth_deg": az0, "elevation_deg": el0, "roll_deg": roll0}

        # Stage 2: Full-res 3D fine search around top coarse pose (including +/- roll verification!)
        b_az = top_seed["azimuth_deg"]
        b_el = top_seed["elevation_deg"]
        b_ln = top_seed["lens_mm"]
        r_mag = abs(top_seed["roll_deg"])
        roll_Seeds = sorted({roll0, -r_mag, r_mag, -5.5, 5.5, -3.0, 3.0, 0.0})

        best_score = (-1.0, -1e9)
        best_pose = {"lens_mm": b_ln, "azimuth_deg": b_az, "elevation_deg": b_el, "roll_deg": roll0, "distance_scale": dist_s}
        best_metrics: dict[str, Any] = {}
        best_png = ""

        # Step 2a: lock best 3D roll on top coarse (az, el, lens)
        for ri, rv in enumerate(roll_Seeds):
            sc_val, png_val = _eval_pose(b_ln, b_az, b_el, rv, f"fine_roll_{ri:02d}")
            if sc_val > best_score:
                best_score = sc_val
                best_pose = {"lens_mm": b_ln, "azimuth_deg": b_az, "elevation_deg": b_el, "roll_deg": rv, "distance_scale": dist_s}
                best_png = png_val

        # Step 2b: refine az/el/lens around best roll
        b_rl = best_pose["roll_deg"]
        fine_cands: list[tuple[float, float, float, float]] = []
        for da in (-6.0, -3.0, 3.0, 6.0):
            fine_cands.append((b_ln, b_az + da, b_el, b_rl))
        for de in (-4.0, -2.0, 2.0, 4.0):
            fine_cands.append((b_ln, b_az, max(-30.0, min(75.0, b_el + de)), b_rl))
        for dl in (-10.0, 10.0):
            fine_cands.append((max(20.0, b_ln + dl), b_az, b_el, b_rl))
        # Also test second-best distinct coarse (az, el) if available
        for _sc, alt in coarse_cands[1:]:
            if abs(alt["azimuth_deg"] - b_az) >= 5.0 or abs(alt["elevation_deg"] - b_el) >= 4.0:
                fine_cands.append((alt["lens_mm"], alt["azimuth_deg"], alt["elevation_deg"], b_rl))
                break

        for f_i, (lv, av, ev, rv) in enumerate(fine_cands):
            sc_val, png_val = _eval_pose(lv, av, ev, rv, f"fine_{f_i:03d}")
            if sc_val > best_score:
                best_score = sc_val
                best_pose = {"lens_mm": lv, "azimuth_deg": av, "elevation_deg": ev, "roll_deg": rv, "distance_scale": dist_s}
                best_png = png_val

        if best_png:
            best_metrics = compute_pixel_verification_metrics(ref_rgba, best_png, precomputed_ref_seg=ref_full_seg)

        # Step 2c (v2.7): Normal-assisted tie-breaker among top fine candidates when a verified Ref NB3 Normal exists!
        # Breaks silhouette-plateau pitch/roll ambiguities using 4-sample camera-space normal alignment.
        ref_nrm_pose = find_reference_normal_map(str(ref_img_path))
        if ref_nrm_pose is not None and ref_nrm_pose.is_file() and best_png:
            try:
                tie_cands: list[tuple[float, float, float, float]] = [
                    (best_pose["lens_mm"], best_pose["azimuth_deg"], best_pose["elevation_deg"], best_pose["roll_deg"]),
                    (best_pose["lens_mm"], best_pose["azimuth_deg"], max(-30.0, min(75.0, best_pose["elevation_deg"] - 2.5)), best_pose["roll_deg"]),
                    (best_pose["lens_mm"], best_pose["azimuth_deg"], max(-30.0, min(75.0, best_pose["elevation_deg"] + 2.5)), best_pose["roll_deg"]),
                ]
                best_tie_score = -1e9
                for ti, (lv, av, ev, rv) in enumerate(tie_cands):
                    if ti == 0:
                        m_t, p_t = best_metrics, best_png
                    else:
                        sc_t, p_t = _eval_pose(lv, av, ev, rv, f"nrmtie_{ti:02d}")
                        if float(sc_t[0]) < float(best_metrics.get("silhouette_iou", 0.0)) - 0.015:
                            continue
                        m_t = compute_pixel_verification_metrics(ref_rgba, p_t, precomputed_ref_seg=ref_full_seg)
                    # Skip candidates that materially worsen silhouette IoU
                    if float(m_t.get("silhouette_iou", 0.0)) < float(best_metrics.get("silhouette_iou", 0.0)) - 0.015:
                        continue
                    _frame_pose_camera(
                        cam, lo, hi, lens_mm=lv, azimuth_deg=av, elevation_deg=ev, roll_deg=rv,
                        res_x=res_x, res_y=res_y, distance_scale=dist_s,
                    )
                    sc.render.resolution_x = res_x
                    sc.render.resolution_y = res_y
                    tmp_nrm = os.path.join(tmp_dir, f"nrmtie_{ti:02d}_nrm.png")
                    render_model_camera_normal_map(sc, cam, tmp_nrm, samples=4, engine=("eevee" if use_fast else "cycles"))
                    c_sh = tuple(m_t.get("core_shift_px") or (0, 0))
                    n_m = compute_normal_verification_metrics(
                        str(ref_nrm_pose),
                        tmp_nrm,
                        core_shift_px=(int(c_sh[0]), int(c_sh[1])),
                    )
                    cos_t = float(n_m.get("macro_tol_cos", n_m.get("normal_cosine_sim", 0.0))) if n_m.get("available") else 0.0
                    joint_sc = (
                        float(m_t.get("silhouette_iou", 0.0))
                        + 0.15 * cos_t
                        - 0.002 * float(m_t.get("slice_10_width_err_pct", 0.0))
                    )
                    if joint_sc > best_tie_score:
                        best_tie_score = joint_sc
                        best_pose = {"lens_mm": lv, "azimuth_deg": av, "elevation_deg": ev, "roll_deg": rv, "distance_scale": dist_s}
                        best_metrics = m_t
                        best_png = p_t
            except Exception:
                pass

        # In fast mode, render the single winning pose with shaded Workbench clay preview for crisp 4-panel inspection!
        if use_fast and best_png:
            sc.render.resolution_x = res_x
            sc.render.resolution_y = res_y
            _frame_pose_camera(
                cam,
                lo,
                hi,
                lens_mm=best_pose["lens_mm"],
                azimuth_deg=best_pose["azimuth_deg"],
                elevation_deg=best_pose["elevation_deg"],
                roll_deg=best_pose["roll_deg"],
                res_x=res_x,
                res_y=res_y,
                distance_scale=best_pose["distance_scale"],
            )
            clay_png = os.path.join(tmp_dir, "best_clay_preview.png")
            render_model_silhouette_fast(sc, cam, clay_png, clay_preview=True)
            best_png = clay_png

        saved_render = ""
        if out_best_png and best_png and os.path.isfile(best_png):
            import shutil

            os.makedirs(os.path.dirname(os.path.abspath(str(out_best_png))), exist_ok=True)
            shutil.copy2(best_png, str(out_best_png))
            saved_render = os.path.abspath(str(out_best_png))

        if update_spec and spec_path and os.path.isfile(str(spec_path)):
            sp = Path(spec_path)
            try:
                spec_data = json.loads(sp.read_text(encoding="utf-8-sig"))
                refs = spec_data.get("references") or []
                if 0 <= ref_index < len(refs):
                    cam_dict = dict(refs[ref_index].get("camera") or {})
                    cam_dict.update({
                        "lens_mm": round(float(best_pose["lens_mm"]), 2),
                        "azimuth_deg": round(float(best_pose["azimuth_deg"]), 2),
                        "elevation_deg": round(float(best_pose["elevation_deg"]), 2),
                        "roll_deg": round(float(best_pose["roll_deg"]), 2),
                        "distance_scale": round(float(best_pose["distance_scale"]), 3),
                        "type": "PERSP",
                    })
                    refs[ref_index]["camera"] = cam_dict
                    spec_data["references"] = refs
                    sp.write_text(json.dumps(spec_data, indent=2) + "\n", encoding="utf-8", newline="\n")
            except Exception:
                pass

        return {
            "pose": {k: round(float(v), 3) for k, v in best_pose.items()},
            "metrics": best_metrics,
            "best_render_path": saved_render,
            "geometry_engine": "fast" if use_fast else "cycles",
        }
    finally:
        for o, h in saved_hide.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = h
            except ReferenceError:
                pass
        sc.camera = saved_cam
        sc.world = saved_world
        sc.render.engine = saved_eng
        sc.render.resolution_x = saved_rx
        sc.render.resolution_y = saved_ry
        sc.render.resolution_percentage = saved_pct
        sc.render.film_transparent = saved_transp
        sc.render.image_settings.file_format = saved_fmt
        sc.render.image_settings.color_mode = saved_cm
        if studio_col is not None and studio_col.name in bpy.data.collections:
            core.clear_collection(studio_col)
            bpy.data.collections.remove(studio_col)
        if studio_world is not None and studio_world.name in bpy.data.worlds:
            bpy.data.worlds.remove(studio_world)
        try:
            import shutil

            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass


def render_paired_crop_audit(
    sc: Any,
    targets: list[Any],
    ref_crops: list[Any],
    out_path: str | Path,
    *,
    samples: int = 24,
    tile_size: tuple[int, int] = (480, 360),
) -> str:
    """Render matched zoomed model close-ups paired beside reference crops into `crop_audit.png`."""
    bpy = _require_bpy()
    from mathutils import Vector  # type: ignore

    bake, core = _load_vflib_mods()
    if not ref_crops:
        return ""

    lo, hi = _targets_world_bbox(targets)
    center = (lo + hi) * 0.5
    size = hi - lo
    radius = max(size.length * 0.5, 0.1)

    saved_cam = sc.camera
    saved_world = sc.world
    saved_rx, saved_ry = sc.render.resolution_x, sc.render.resolution_y
    saved_hide = {o: o.hide_render for o in sc.objects}
    studio_col = None
    studio_world = None
    tmp_dir = tempfile.mkdtemp(prefix="vf_crops_")
    pairs_rendered: list[tuple[str, str, str]] = []

    try:
        for o in sc.objects:
            o.hide_render = o not in targets
        studio_col, studio_world = setup_product_verification_studio(sc, lo, hi, white_bg=True)
        cam_data = bpy.data.cameras.new("VF_CropAuditCam")
        cam = bpy.data.objects.new("VF_CropAuditCam", cam_data)
        studio_col.objects.link(cam)
        sc.camera = cam

        bake.enable_cycles_gpu(sc, use_denoising=True)
        sc.cycles.samples = samples
        sc.render.resolution_x = tile_size[0]
        sc.render.resolution_y = tile_size[1]
        sc.render.image_settings.file_format = "PNG"

        default_zones = [
            ("FRONT DETAIL", center + Vector((0.0, size.y * 0.25, 0.0)), Vector((0.0, 1.0, 0.25))),
            ("SIDE PROFILE", center, Vector((1.0, 0.0, 0.15))),
            ("TOP / CROWN", center + Vector((0.0, 0.0, size.z * 0.30)), Vector((0.35, 0.70, 0.75))),
            ("REAR CORNER", center + Vector((0.0, -size.y * 0.25, 0.0)), Vector((-0.65, -0.75, 0.25))),
        ]

        for idx, entry in enumerate(ref_crops[:6]):
            if isinstance(entry, (str, Path)):
                rp = str(entry)
                lbl = os.path.basename(rp)
                tgt_pt, d_vec = default_zones[idx % len(default_zones)][1:]
                span = radius * 0.55
            else:
                rp = str(entry.get("path") or "")
                lbl = str(entry.get("label") or os.path.basename(rp) or f"CROP {idx+1}")
                tgt_raw = entry.get("target")
                dir_raw = entry.get("direction")
                tgt_pt = Vector(tgt_raw) if tgt_raw else default_zones[idx % len(default_zones)][1]
                d_vec = Vector(dir_raw) if dir_raw else default_zones[idx % len(default_zones)][2]
                span = float(entry.get("span") or (radius * 0.55))

            if not rp or not os.path.isfile(rp):
                continue

            d_norm = d_vec.normalized()
            cam.data.type = "PERSP"
            cam.data.lens = 55.0
            dist = max(span * 2.2, 0.15)
            cam.location = tgt_pt + d_norm * dist
            cam.rotation_euler = (tgt_pt - cam.location).to_track_quat("-Z", "Y").to_euler()
            cam.data.clip_start = max(0.005, dist / 200.0)
            cam.data.clip_end = max(dist * 20.0, 100.0)

            mod_png = os.path.join(tmp_dir, f"crop_mod_{idx:02d}.png")
            bake.render_still_safe(sc, mod_png, cooldown=0.0)
            pairs_rendered.append((lbl, rp, mod_png))

        if not pairs_rendered:
            return ""

        tw, th = tile_size
        gap = 10
        row_h = th + 28
        canvas = np.full((len(pairs_rendered) * row_h + gap, tw * 2 + gap * 3, 4), (20, 24, 32, 255), dtype=np.uint8)
        for r_i, (_lbl, rp, mp) in enumerate(pairs_rendered):
            y0 = gap // 2 + r_i * row_h + 24
            r_arr = _resize_rgba(_load_image_rgba(rp), tw, th)
            m_arr = _resize_rgba(_load_image_rgba(mp), tw, th)
            canvas[y0 : y0 + th, gap : gap + tw] = r_arr
            canvas[y0 : y0 + th, gap * 2 + tw : gap * 2 + tw * 2] = m_arr
        return _save_png_rgba(canvas[..., :3], out_path)
    finally:
        for o, h in saved_hide.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = h
            except ReferenceError:
                pass
        sc.camera = saved_cam
        sc.world = saved_world
        sc.render.resolution_x = saved_rx
        sc.render.resolution_y = saved_ry
        if studio_col is not None and studio_col.name in bpy.data.collections:
            core.clear_collection(studio_col)
            bpy.data.collections.remove(studio_col)
        if studio_world is not None and studio_world.name in bpy.data.worlds:
            bpy.data.worlds.remove(studio_world)
        try:
            import shutil

            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass


def render_material_vs_ref_swatch(
    sc: Any,
    mat: Any,
    ref_crop_path: str | Path,
    out_path: str | Path,
    *,
    swatch_size_m: float = 0.25,
    samples: int = 24,
    tile_size: tuple[int, int] = (512, 512),
) -> str:
    """Fast flat-card render of `mat` at 1:1 physical scale paired beside `ref_crop_path`."""
    bpy = _require_bpy()
    from mathutils import Vector  # type: ignore

    bake, core = _load_vflib_mods()
    if not os.path.isfile(str(ref_crop_path)):
        raise FileNotFoundError(f"Reference crop not found: {ref_crop_path}")

    saved_cam = sc.camera
    saved_world = sc.world
    saved_rx, saved_ry = sc.render.resolution_x, sc.render.resolution_y
    saved_hide = {o: o.hide_render for o in sc.objects}
    swatch_col = None
    studio_col = None
    studio_world = None
    tmp_dir = tempfile.mkdtemp(prefix="vf_swatch_")
    try:
        for o in sc.objects:
            o.hide_render = True
        swatch_col = core.fresh_collection("VF_SwatchCard_ref")
        bpy.ops.mesh.primitive_plane_add(size=float(swatch_size_m), location=(0.0, 0.0, 0.0))
        card = bpy.context.active_object
        card.name = "VF_MaterialSwatchCard"
        if isinstance(mat, str):
            mat_ob = bpy.data.materials.get(mat)
        else:
            mat_ob = mat
        if mat_ob is not None:
            card.data.materials.append(mat_ob)
        for c in list(card.users_collection):
            c.objects.unlink(card)
        swatch_col.objects.link(card)
        card.hide_render = False

        hs = swatch_size_m * 0.5
        studio_col, studio_world = setup_product_verification_studio(
            sc, Vector((-hs, -hs, -0.02)), Vector((hs, hs, 0.02)), white_bg=True
        )
        cam_data = bpy.data.cameras.new("VF_SwatchCam")
        cam = bpy.data.objects.new("VF_SwatchCam", cam_data)
        studio_col.objects.link(cam)
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = float(swatch_size_m)
        cam.location = (0.0, 0.0, 1.0)
        cam.rotation_euler = (0.0, 0.0, 0.0)
        sc.camera = cam

        bake.enable_cycles_gpu(sc, use_denoising=True)
        sc.cycles.samples = samples
        sc.render.resolution_x = tile_size[0]
        sc.render.resolution_y = tile_size[1]
        sc.render.image_settings.file_format = "PNG"

        mod_png = os.path.join(tmp_dir, "swatch_render.png")
        bake.render_still_safe(sc, mod_png, cooldown=0.0)

        tw, th = tile_size
        gap = 12
        ref_arr = _resize_rgba(_load_image_rgba(str(ref_crop_path)), tw, th)[..., :3]
        mod_arr = _resize_rgba(_load_image_rgba(mod_png), tw, th)[..., :3]
        out_arr = np.full((th + gap * 2, tw * 2 + gap * 3, 3), (20, 24, 32), dtype=np.uint8)
        out_arr[gap : gap + th, gap : gap + tw] = ref_arr
        out_arr[gap : gap + th, gap * 2 + tw : gap * 2 + tw * 2] = mod_arr
        return _save_png_rgba(out_arr, out_path)
    finally:
        for o, h in saved_hide.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = h
            except ReferenceError:
                pass
        sc.camera = saved_cam
        sc.world = saved_world
        sc.render.resolution_x = saved_rx
        sc.render.resolution_y = saved_ry
        for cname in ("VF_SwatchCard_ref", "VF_RefStudio_ref"):
            c = bpy.data.collections.get(cname)
            if c is not None:
                core.clear_collection(c)
                bpy.data.collections.remove(c)
        if studio_world is not None and studio_world.name in bpy.data.worlds:
            bpy.data.worlds.remove(studio_world)
        try:
            import shutil

            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 3D Asset Camera-Space Normal & Depth Verification (v2.7 Localized + Crease + Depth)
# ---------------------------------------------------------------------------

_WEAPON_NORMAL_ZONES: list[tuple[str, str, float, float, float, float]] = [
    ("stock_rear", "Stock / Rear", 0.00, 0.14, 0.32, 0.78),
    ("rear_receiver", "Rear Receiver", 0.25, 0.18, 0.48, 0.58),
    ("upper_receiver", "Upper Receiver", 0.38, 0.16, 0.66, 0.54),
    ("optic_top_rail", "Optic / Top Rail", 0.28, 0.00, 0.72, 0.34),
    ("pistol_grip", "Pistol Grip", 0.28, 0.46, 0.54, 0.96),
    ("magazine", "Magazine", 0.44, 0.42, 0.72, 1.00),
    ("handguard_forend", "Handguard / Forend", 0.58, 0.16, 0.88, 0.56),
    ("foregrip", "Foregrip", 0.60, 0.44, 0.86, 0.88),
    ("muzzle_barrel", "Muzzle / Suppressor", 0.78, 0.16, 1.00, 0.60),
]

_CATEGORY_NORMAL_ZONES: dict[str, list[tuple[str, str, float, float, float, float]]] = {
    "weapon": _WEAPON_NORMAL_ZONES,
    "ugc": [
        ("crown_top_silhouette", "Top Crown / Primary Shell", 0.08, 0.00, 0.92, 0.56),
        ("front_emblem_visor", "Front Emblem / Visor / Bill", 0.22, 0.28, 1.00, 0.95),
        ("strap_buckle_hardware", "Band, Chinstrap & Hardware Trim", 0.05, 0.48, 0.95, 0.92),
        ("lower_rim_cavity", "Lower Rim & Avatar Fit Edge", 0.05, 0.64, 0.95, 1.00),
    ],
    "vehicle": [
        ("front_fascia_grille", "Front Fascia & Grille", 0.00, 0.35, 0.32, 0.92),
        ("hood_fenders", "Hood & Front Fender", 0.14, 0.18, 0.50, 0.65),
        ("cabin_greenhouse", "Roofline & Glass", 0.28, 0.00, 0.76, 0.52),
        ("wheels_arches", "Wheels & Arches", 0.08, 0.55, 0.92, 1.00),
        ("rear_deck_taillights", "Rear Deck & Taillights", 0.68, 0.25, 1.00, 0.95),
    ],
    "building": [
        ("roofline_parapet", "Roofline & Parapet", 0.00, 0.00, 1.00, 0.32),
        ("upper_facade_windows", "Upper Facade & Windows", 0.05, 0.20, 0.95, 0.62),
        ("signage_canopy", "Signage & Canopy", 0.08, 0.34, 0.92, 0.68),
        ("entry_storefront_doors", "Storefront & Entry Doors", 0.10, 0.52, 0.90, 0.98),
        ("ground_plinth_base", "Base Plinth & Datum", 0.00, 0.74, 1.00, 1.00),
    ],
    "organic": [
        ("head_eyes_mouth", "Head & Jaw", 0.00, 0.10, 0.36, 0.85),
        ("dorsal_ridge_fins", "Dorsal Profile & Fins", 0.16, 0.00, 0.82, 0.48),
        ("midbody_lateral", "Midbody Contour", 0.24, 0.22, 0.76, 0.82),
        ("tail_caudal", "Peduncle & Tail", 0.68, 0.08, 1.00, 0.92),
    ],
    "cad": [
        ("upper_flange_boss", "Upper Feature / Boss", 0.10, 0.00, 0.90, 0.42),
        ("left_profile_chamfer", "Left Wall & Chamfers", 0.00, 0.15, 0.46, 0.88),
        ("center_core_assembly", "Core Body & Ports", 0.22, 0.22, 0.78, 0.78),
        ("right_profile_chamfer", "Right Wall & Bosses", 0.54, 0.15, 1.00, 0.88),
        ("base_mount_foot", "Base Mounting Foot", 0.08, 0.62, 0.92, 1.00),
    ],
}

_GENERIC_NORMAL_ZONES: list[tuple[str, str, float, float, float, float]] = [
    ("upper_left", "Upper-Left", 0.00, 0.00, 0.50, 0.50),
    ("upper_right", "Upper-Right", 0.50, 0.00, 1.00, 0.50),
    ("lower_left", "Lower-Left", 0.00, 0.50, 0.50, 1.00),
    ("lower_right", "Lower-Right", 0.50, 0.50, 1.00, 1.00),
    ("center_core", "Center Core", 0.20, 0.20, 0.80, 0.80),
]


def _resolve_normal_zones_for_kind(kind: str) -> tuple[list[tuple[str, str, float, float, float, float]], bool]:
    ck = str(kind or "prop").strip().lower()
    if ck in ("weapon", "firearm", "smg", "rifle", "pistol", "shotgun"):
        return _WEAPON_NORMAL_ZONES, True
    if ck in ("ugc", "hat", "cap", "helmet"):
        return _CATEGORY_NORMAL_ZONES["ugc"], False
    if ck in ("vehicle", "boat", "car"):
        return _CATEGORY_NORMAL_ZONES["vehicle"], False
    if ck in ("building", "arch"):
        return _CATEGORY_NORMAL_ZONES["building"], False
    if ck in ("organic", "fish", "creature"):
        return _CATEGORY_NORMAL_ZONES["organic"], False
    if ck in ("cad", "prop", "retexture"):
        return _CATEGORY_NORMAL_ZONES["cad"], False
    return _GENERIC_NORMAL_ZONES, False


def find_reference_normal_map(
    ref_img_path: str | Path,
    *,
    allow_fallback: bool = False,
) -> Path | None:
    """Locate a verified Nano Banana 3 OpenGL Normal Map for `ref_img_path` (`references/depth_normal/`)."""
    if not ref_img_path:
        return None
    rp = Path(str(ref_img_path))
    if not rp.name:
        return None
    dn_dir = rp.parent / "depth_normal"
    if not dn_dir.is_dir():
        return None

    # 1. Check `ref_analysis.json` for a 1:1 registered Nano Banana 3 normal map (`normal_source == "nanobanana"`)
    an_json = rp.parent / "ref_analysis.json"
    if an_json.is_file():
        try:
            an = json.loads(an_json.read_text(encoding="utf-8-sig"))
            for item in an.get("references") or []:
                src_p = Path(str(item.get("source") or ""))
                if src_p.name.lower() == rp.name.lower():
                    ns = str(item.get("normal_source") or "")
                    np_str = str(item.get("normal_path") or "")
                    if (ns == "nanobanana" or allow_fallback) and np_str and Path(np_str).is_file():
                        return Path(np_str)
        except Exception:
            pass

    # 2. Direct `<stem>_normal_nb.*` / `<stem>_normal_nanobanana.*` auto-discovery
    for suffix in ("_normal_nb", "_normal_nanobanana"):
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            cand = dn_dir / f"{rp.stem}{suffix}{ext}"
            if cand.is_file():
                return cand

    if allow_fallback:
        cand = dn_dir / f"{rp.stem}_normal.png"
        if cand.is_file():
            return cand
    return None


def find_reference_depth_map(
    ref_img_path: str | Path,
    *,
    allow_integrated: bool = True,
    allow_fallback: bool = False,
) -> tuple[Path | None, str]:
    """Locate a verified Stage 0 Reference Depth/Height map (`nanobanana`, `local_onnx`, or `integrated_from_nanobanana_normal`).

    Respects Stage 0 cross-check reliability (`depth_is_independent` / `depth_reliability`):
    if an external or local ONNX depth map was downgraded to advisory-only (`depth_is_independent is False`,
    e.g., `corr < 0.50`, `outdoor_perspective`, or `retexture`), returns `"integrated_from_nanobanana_normal"`
    instead of an independent depth source so QA never false-caps on unreliable monocular depth.

    Returns `(depth_path_or_None, depth_source_tag)`.
    """
    if not ref_img_path:
        return None, ""
    rp = Path(str(ref_img_path))
    if not rp.name:
        return None, ""
    dn_dir = rp.parent / "depth_normal"
    if not dn_dir.is_dir():
        return None, ""

    an_json = rp.parent / "ref_analysis.json"
    if an_json.is_file():
        try:
            an = json.loads(an_json.read_text(encoding="utf-8-sig"))
            for item in an.get("references") or []:
                src_p = Path(str(item.get("source") or ""))
                if src_p.name.lower() == rp.name.lower():
                    ds = str(item.get("depth_source") or "")
                    dp_str = str(item.get("depth_path") or "")
                    is_indep_flag = item.get("depth_is_independent")
                    if dp_str and Path(dp_str).is_file():
                        if ds in ("nanobanana", "local_onnx"):
                            if is_indep_flag is False:
                                if allow_integrated:
                                    return Path(dp_str), "integrated_from_nanobanana_normal"
                                return None, ""
                            return Path(dp_str), ds
                        if allow_integrated and ds == "integrated_from_nanobanana_normal":
                            return Path(dp_str), ds
                        if allow_fallback:
                            return Path(dp_str), ds or "local_fallback"
        except Exception:
            pass

    for suffix in ("_depth_nb", "_depth_nanobanana"):
        for ext in (".png", ".jpg", ".jpeg", ".webp"):
            cand = dn_dir / f"{rp.stem}{suffix}{ext}"
            if cand.is_file():
                return cand, "nanobanana"

    if allow_fallback:
        cand = dn_dir / f"{rp.stem}_depth.png"
        if cand.is_file():
            return cand, "local_fallback"
    return None, ""


def _decode_opengl_normal_rgb(rgb_u8: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    f = rgb_u8[..., :3].astype(np.float32) / 127.5 - 1.0
    nx, ny, nz = f[..., 0], f[..., 1], f[..., 2]
    n_len = np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    return nx / n_len, ny / n_len, nz / n_len


def _gaussian_blur_2d(arr: np.ndarray, sigma: float) -> np.ndarray:
    """Fast separable 2D Gaussian filter (scipy fast path + pure-NumPy fallback inside Blender)."""
    s = float(sigma)
    if s <= 0.15:
        return arr.astype(np.float32, copy=True)
    try:
        from scipy import ndimage as _ndi  # type: ignore

        return _ndi.gaussian_filter(arr.astype(np.float32), s).astype(np.float32)
    except Exception:
        pass
    r = max(1, int(math.ceil(3.0 * s)))
    kx = np.arange(-r, r + 1, dtype=np.float32)
    kern = np.exp(-0.5 * (kx / s) ** 2)
    kern /= float(np.sum(kern))
    h, w = arr.shape
    a = arr.astype(np.float32)
    px = np.pad(a, ((0, 0), (r, r)), mode="edge")
    tmp = np.zeros_like(a, dtype=np.float32)
    for i, kv in enumerate(kern):
        tmp += float(kv) * px[:, i : i + w]
    py = np.pad(tmp, ((r, r), (0, 0)), mode="edge")
    out = np.zeros_like(a, dtype=np.float32)
    for i, kv in enumerate(kern):
        out += float(kv) * py[i : i + h, :]
    return out


def _min_filter_box(arr: np.ndarray, radius: int) -> np.ndarray:
    """Separable 2D minimum filter over `(2*radius+1) x (2*radius+1)` window (pure NumPy)."""
    r = max(0, int(radius))
    if r == 0:
        return arr.copy()
    try:
        from scipy import ndimage as _ndi  # type: ignore

        return _ndi.minimum_filter(arr, size=2 * r + 1)
    except Exception:
        pass
    h, w = arr.shape
    px = np.pad(arr, ((0, 0), (r, r)), mode="edge")
    tmp = px[:, r : r + w].copy()
    for dx in range(-r, r + 1):
        if dx != 0:
            np.minimum(tmp, px[:, r + dx : r + dx + w], out=tmp)
    py = np.pad(tmp, ((r, r), (0, 0)), mode="edge")
    out = py[r : r + h, :].copy()
    for dy in range(-r, r + 1):
        if dy != 0:
            np.minimum(out, py[r + dy : r + dy + h, :], out=out)
    return out


def _erode_mask_n(mask: np.ndarray, iterations: int) -> np.ndarray:
    m = mask.astype(bool, copy=True)
    for _ in range(max(0, int(iterations))):
        p = np.pad(m, ((1, 1), (1, 1)), mode="constant", constant_values=False)
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
        if not np.any(m):
            break
    return m


def _label_components_4(mask: np.ndarray) -> tuple[np.ndarray, int]:
    """4-connected component labeling (scipy fast path + pure-NumPy BFS fallback)."""
    m = mask.astype(bool)
    if not np.any(m):
        return np.zeros(m.shape, dtype=np.int32), 0
    try:
        from scipy import ndimage as _ndi  # type: ignore

        lbl, nc = _ndi.label(m)
        return lbl.astype(np.int32), int(nc)
    except Exception:
        pass
    h, w = m.shape
    lbl = np.zeros((h, w), dtype=np.int32)
    vis = np.zeros((h, w), dtype=bool)
    nc = 0
    ys, xs = np.where(m)
    for sy, sx in zip(ys.tolist(), xs.tolist()):
        if vis[sy, sx]:
            continue
        nc += 1
        stack = [(sy, sx)]
        vis[sy, sx] = True
        while stack:
            cy, cx = stack.pop()
            lbl[cy, cx] = nc
            for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not vis[ny, nx]:
                    vis[ny, nx] = True
                    stack.append((ny, nx))
    return lbl, nc


def _integrate_normal_mirror_dct(
    nx: np.ndarray,
    ny: np.ndarray,
    nz: np.ndarray,
    mask: np.ndarray,
    *,
    nz_min: float = 0.45,
) -> np.ndarray:
    """Pure-NumPy Mirror-DCT Frankot-Chellappa integration of unit OpenGL normals into relative height Z."""
    h, w = mask.shape[:2]
    m = mask.astype(bool)
    if h < 4 or w < 4 or not np.any(m):
        return np.zeros((h, w), dtype=np.float32)
    nz_safe = np.maximum(nz, float(nz_min))
    p = np.where(m, -nx / nz_safe, 0.0).astype(np.float64)
    q = np.where(m, ny / nz_safe, 0.0).astype(np.float64)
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
    z = np.real(np.fft.ifft2(Z_hat))[:h, :w].astype(np.float32)
    return np.where(m, z - float(np.median(z[m])), 0.0).astype(np.float32)


def _classify_normal_surface_form(
    nx: np.ndarray,
    ny: np.ndarray,
    nz: np.ndarray,
    mask: np.ndarray,
) -> dict[str, Any]:
    m = mask.astype(bool)
    px = int(m.sum())
    if px < 20:
        return {"surface_form": "unknown", "px": px, "flatness_frac": 0.0, "curved_frac": 0.0}
    nx_v, ny_v, nz_v = nx[m], ny[m], nz[m]
    flat_frac = float(np.mean((nz_v >= 0.90) & (np.abs(nx_v) < 0.25) & (np.abs(ny_v) < 0.25)))
    curved_frac = float(np.mean(nz_v < 0.90))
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

    cyl_h = _corr(yf, -ny_v)
    cyl_v = _corr(xf, nx_v)
    th = max(1, h // 3)
    tw = max(1, w // 3)
    ny_top = float(np.mean(ny[:th, :][m[:th, :]])) if np.any(m[:th, :]) else 0.0
    ny_bot = float(np.mean(ny[max(0, h - th) :, :][m[max(0, h - th) :, :]])) if np.any(m[max(0, h - th) :, :]) else 0.0
    nx_l = float(np.mean(nx[:, :tw][m[:, :tw]])) if np.any(m[:, :tw]) else 0.0
    nx_r = float(np.mean(nx[:, max(0, w - tw) :][m[:, max(0, w - tw) :]])) if np.any(m[:, max(0, w - tw) :]) else 0.0

    if cyl_h >= 0.50 and (ny_top - ny_bot) >= 0.35 and flat_frac < 0.38:
        form = "horizontal_cylinder"
    elif cyl_v >= 0.45 and (nx_r - nx_l) >= 0.35 and flat_frac < 0.45:
        form = "vertical_curved_ergonomic"
    elif flat_frac >= 0.62 and up_frac < 0.14 and dn_frac < 0.14:
        form = "flat_planar"
    elif (up_frac >= 0.08 and dn_frac >= 0.08) or (left_frac >= 0.10 and right_frac >= 0.10 and flat_frac >= 0.30):
        form = "beveled_faceted"
    else:
        form = "slotted_recessed_complex"

    return {
        "surface_form": form,
        "px": px,
        "flatness_frac": round(flat_frac, 3),
        "curved_frac": round(curved_frac, 3),
        "cyl_horiz_corr": round(cyl_h, 3),
        "cyl_vert_corr": round(cyl_v, 3),
    }


def _erode_mask_1px(mask: np.ndarray) -> np.ndarray:
    p = np.pad(mask.astype(bool), ((1, 1), (1, 1)), mode="constant", constant_values=False)
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _shift_canvas_and_mask(
    rgb: np.ndarray,
    mask: np.ndarray,
    dx: int,
    dy: int,
    fill_rgb: tuple[int, int, int] = (128, 128, 255),
) -> tuple[np.ndarray, np.ndarray]:
    if dx == 0 and dy == 0:
        return rgb, mask
    h, w = mask.shape[:2]
    out_rgb = np.empty((h, w, 3), dtype=np.uint8)
    out_rgb[..., 0], out_rgb[..., 1], out_rgb[..., 2] = fill_rgb
    out_mask = np.zeros((h, w), dtype=bool)
    y_d0 = max(0, dy)
    y_d1 = min(h, h + dy)
    x_d0 = max(0, dx)
    x_d1 = min(w, w + dx)
    if y_d1 > y_d0 and x_d1 > x_d0:
        y_s0 = y_d0 - dy
        y_s1 = y_s0 + (y_d1 - y_d0)
        x_s0 = x_d0 - dx
        x_s1 = x_s0 + (x_d1 - x_d0)
        out_rgb[y_d0:y_d1, x_d0:x_d1] = rgb[y_s0:y_s1, x_s0:x_s1]
        out_mask[y_d0:y_d1, x_d0:x_d1] = mask[y_s0:y_s1, x_s0:x_s1]
    return out_rgb, out_mask


def _extract_normal_map_mask(nrm_rgb: np.ndarray) -> np.ndarray:
    border = np.concatenate(
        [
            nrm_rgb[:3, :, :].reshape(-1, 3),
            nrm_rgb[-3:, :, :].reshape(-1, 3),
            nrm_rgb[:, :3, :].reshape(-1, 3),
            nrm_rgb[:, -3:, :].reshape(-1, 3),
        ],
        axis=0,
    ).astype(np.float32)
    bg_med = np.median(border, axis=0)
    dist = np.linalg.norm(nrm_rgb[..., :3].astype(np.float32) - bg_med[None, None, :], axis=2)
    return _drop_tiny_noise_components(dist > 15.0)


def compute_normal_verification_metrics(
    ref_normal_img: Any,
    model_normal_rgba: Any,
    *,
    ref_mask: np.ndarray | None = None,
    ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0),
    kind: str = "prop",
    facing_right: bool | None = None,
    return_arrays: bool = False,
) -> dict[str, Any]:
    """Compare a 3D asset's rendered Blender Camera-Space Normal Map against a Reference NB3 Normal Map (v2.7).

    Combines global curvature checks with localized macro-form (`LP_tol`), contiguous >45-deg hotspot cluster
    detection, 6x6 worst-tile gating, strict 45-deg directional bevel agreement, opposite-sign pitch-flip
    detection, and adaptive interior 3D normal-crease alignment (`interior_crease_f1`).
    """
    ref_n_rgba = _load_image_rgba(ref_normal_img)
    ref_n_rgb = ref_n_rgba[..., :3]
    rh, rw = ref_n_rgb.shape[:2]

    if ref_mask is not None:
        r_mask = ref_mask.astype(bool)
        if r_mask.shape != (rh, rw):
            m_tmp = np.zeros((r_mask.shape[0], r_mask.shape[1], 4), dtype=np.uint8)
            m_tmp[..., 3] = np.where(r_mask, 255, 0).astype(np.uint8)
            r_mask = _resize_rgba(m_tmp, rw, rh)[..., 3] > 128
    else:
        r_mask = _extract_normal_map_mask(ref_n_rgb)

    eff_bbox = tuple(int(v) for v in ref_bbox) if ref_bbox is not None else _mask_bbox(r_mask)
    rx0, ry0, rx1, ry1 = eff_bbox
    bw = max(1, rx1 - rx0)
    bh = max(1, ry1 - ry0)

    # Align 3D model camera-space normal map tightly into `eff_bbox` on neutral #8080FF background + apply core lock shift
    mod_n_rgba = _load_image_rgba(model_normal_rgba)
    placed_canvas, placed_mask = place_tight_bbox_on_canvas(
        mod_n_rgba, (rw, rh), eff_bbox, bg_rgb=(128, 128, 255)
    )
    placed_rgb = _load_image_rgba(placed_canvas)[..., :3]
    dx_s, dy_s = int(core_shift_px[0]), int(core_shift_px[1])
    placed_rgb, placed_mask = _shift_canvas_and_mask(placed_rgb, placed_mask, dx_s, dy_s, fill_rgb=(128, 128, 255))

    overlap_raw = r_mask & placed_mask
    overlap = _erode_mask_1px(overlap_raw)
    if int(overlap.sum()) < 40:
        overlap = overlap_raw

    ov_px = int(overlap.sum())
    if ov_px < 16:
        return {
            "available": False,
            "overlap_px": ov_px,
            "reason": "Insufficient overlapping foreground pixels between 3D model normal and reference normal.",
        }

    rnx, rny, rnz = _decode_opengl_normal_rgb(ref_n_rgb)
    mnx, mny, mnz = _decode_opengl_normal_rgb(placed_rgb)

    dot = np.clip(rnx * mnx + rny * mny + rnz * mnz, -1.0, 1.0)
    ang_deg = np.degrees(np.arccos(dot))

    dot_ov = dot[overlap]
    ang_ov = ang_deg[overlap]
    mean_cos = float(np.mean(dot_ov))
    mean_ang = float(np.mean(ang_ov))
    med_ang = float(np.median(ang_ov))
    p90_ang = float(np.percentile(ang_ov, 90))
    within_20 = float(np.mean(ang_ov <= 20.0)) * 100.0
    within_30 = float(np.mean(ang_ov <= 30.0)) * 100.0

    # Curvature / Bevel Fidelity (anti-flat-box detector! Use nz < 0.86 = tilted >30deg to exclude NB3 flat-wall noise)
    ref_curved = overlap & (rnz < 0.86)
    mod_curved = overlap & (mnz < 0.88)
    ref_curved_frac = float(ref_curved.sum()) / float(ov_px)
    mod_curved_frac = float(mod_curved.sum()) / float(ov_px)
    curved_ratio = mod_curved_frac / max(ref_curved_frac, 0.01) if ref_curved_frac >= 0.04 else 1.0

    if int(ref_curved.sum()) >= 16:
        curved_ang_err = float(np.mean(ang_deg[ref_curved]))
        xy_dot = rnx[ref_curved] * mnx[ref_curved] + rny[ref_curved] * mny[ref_curved]
        bevel_dir_agree = float(np.mean(xy_dot > 0.0)) * 100.0
        curved_recall = float(np.mean((mnz[ref_curved] < 0.92) & (ang_deg[ref_curved] <= 30.0)))
    else:
        curved_ang_err = mean_ang
        bevel_dir_agree = 100.0
        curved_recall = 1.0

    # ---- v2.7 Dual-Scale Macro-Form + +-2px Local Tolerance Field (strips weave/micro-texture & 1-2px billet jitter!) ----
    ov_ys, ov_xs = np.where(overlap)
    ox0, oy0 = int(ov_xs.min()), int(ov_ys.min())
    ox1, oy1 = int(ov_xs.max()) + 1, int(ov_ys.max()) + 1
    obw, obh = max(1, ox1 - ox0), max(1, oy1 - oy0)

    sig_macro = max(1.5, min(3.0, float(max(obw, obh)) * 0.0032))
    r_tol = max(1, min(2, int(round(float(max(obw, obh)) * 0.0030))))

    def _norm3(x: np.ndarray, y: np.ndarray, z: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        l = np.sqrt(x * x + y * y + z * z + 1e-8)
        return x / l, y / l, z / l

    rnx_m, rny_m, rnz_m = _norm3(_gaussian_blur_2d(rnx, sig_macro), _gaussian_blur_2d(rny, sig_macro), _gaussian_blur_2d(rnz, sig_macro))
    mnx_m, mny_m, mnz_m = _norm3(_gaussian_blur_2d(mnx, sig_macro), _gaussian_blur_2d(mny, sig_macro), _gaussian_blur_2d(mnz, sig_macro))
    dot_macro = np.clip(rnx_m * mnx_m + rny_m * mny_m + rnz_m * mnz_m, -1.0, 1.0)
    ang_macro = np.degrees(np.arccos(dot_macro))
    ang_macro_tol = _min_filter_box(np.where(overlap, ang_macro, 180.0), radius=r_tol)

    amt_ov = ang_macro_tol[overlap]
    macro_tol_mean = float(np.mean(amt_ov))
    macro_tol_med = float(np.median(amt_ov))
    macro_tol_p90 = float(np.percentile(amt_ov, 90))
    macro_tol_cos = float(np.mean(np.cos(np.radians(amt_ov))))
    macro_tol_gt45_pct = float(np.mean(amt_ov > 45.0)) * 100.0
    macro_p90 = float(np.percentile(ang_macro[overlap], 90))
    panel4_red_mask = overlap & ((ang_deg > 40.0) | (ref_curved & ~mod_curved & (ang_deg > 22.0)))
    panel4_red_pct = float(panel4_red_mask.sum()) / float(ov_px) * 100.0

    # Strict 45-deg directional bevel agreement & opposite-sign vertical pitch flips on macro field
    if int(ref_curved.sum()) >= 16:
        rn_xy = np.hypot(rnx_m[ref_curved], rny_m[ref_curved])
        mn_xy = np.hypot(mnx_m[ref_curved], mny_m[ref_curved])
        valid_xy = (rn_xy > 0.15) & (mn_xy > 0.10)
        if np.any(valid_xy):
            cos_xy = (rnx_m[ref_curved] * mnx_m[ref_curved] + rny_m[ref_curved] * mny_m[ref_curved]) / (rn_xy * mn_xy + 1e-6)
            strict_bevel_45 = float(np.mean(cos_xy[valid_xy] >= 0.7071)) * 100.0
        else:
            strict_bevel_45 = 100.0
    else:
        strict_bevel_45 = 100.0

    pitch_flip_mask = overlap & (rny_m * mny_m < -0.04) & (np.abs(rny_m - mny_m) > 0.45)
    pitch_sign_flip_pct = float(pitch_flip_mask.sum()) / float(ov_px) * 100.0

    # Diagnostic Procrustes global normal-rotation bias (camera pose pitch/roll diagnostic)
    global_bias_deg = 0.0
    try:
        step_sub = max(1, ov_px // 4000)
        R_vec = np.stack([rnx[overlap][::step_sub], rny[overlap][::step_sub], rnz[overlap][::step_sub]], axis=1)
        M_vec = np.stack([mnx[overlap][::step_sub], mny[overlap][::step_sub], mnz[overlap][::step_sub]], axis=1)
        H_mat = M_vec.T @ R_vec
        U_s, _S_s, Vt_s = np.linalg.svd(H_mat)
        R_opt = Vt_s.T @ U_s.T
        if np.linalg.det(R_opt) < 0:
            Vt_s[-1, :] *= -1.0
            R_opt = Vt_s.T @ U_s.T
        global_bias_deg = float(np.degrees(np.arccos(np.clip((float(np.trace(R_opt)) - 1.0) * 0.5, -1.0, 1.0))))
    except Exception:
        global_bias_deg = 0.0

    # Connected severe error hotspot clusters (`ang_macro_tol > 45 deg`)
    severe_blob_mask = overlap & (ang_macro_tol > 45.0)
    lbl_s, n_blobs = _label_components_4(severe_blob_mask)
    top_hotspots: list[dict[str, Any]] = []
    max_severe_cluster_pct = 0.0
    severe_clusters_ge1pct = 0
    if n_blobs > 0:
        cnts_s = np.bincount(lbl_s.ravel())
        blob_list: list[tuple[int, int]] = [(int(cnts_s[cid]), cid) for cid in range(1, n_blobs + 1) if int(cnts_s[cid]) >= 16]
        blob_list.sort(reverse=True)
        if blob_list:
            max_severe_cluster_pct = float(blob_list[0][0]) / float(ov_px) * 100.0
            severe_clusters_ge1pct = sum(1 for c_n, _ in blob_list if (float(c_n) / float(ov_px) * 100.0) >= 1.0)
        for rank_idx, (c_n, cid) in enumerate(blob_list[:3], 1):
            area_pct = float(c_n) / float(ov_px) * 100.0
            if area_pct < 0.25:
                continue
            bm_c = lbl_s == cid
            bys, bxs = np.where(bm_c)
            hx0, hx1 = int(bxs.min()), int(bxs.max()) + 1
            hy0, hy1 = int(bys.min()), int(bys.max()) + 1
            u0_h = (hx0 - ox0) / float(obw)
            u1_h = (hx1 - ox0) / float(obw)
            v0_h = 1.0 - ((hy1 - oy0) / float(obh))
            v1_h = 1.0 - ((hy0 - oy0) / float(obh))
            r_ny_h = float(np.mean(rny_m[bm_c]))
            m_ny_h = float(np.mean(mny_m[bm_c]))
            r_nx_h = float(np.mean(rnx_m[bm_c]))
            m_nx_h = float(np.mean(mnx_m[bm_c]))
            h_mean = float(np.mean(ang_macro_tol[bm_c]))
            r_dir = "upward" if r_ny_h > 0.20 else ("downward" if r_ny_h < -0.20 else ("right" if r_nx_h > 0.20 else ("left" if r_nx_h < -0.20 else "flat")))
            m_dir = "upward" if m_ny_h > 0.20 else ("downward" if m_ny_h < -0.20 else ("right" if m_nx_h > 0.20 else ("left" if m_nx_h < -0.20 else "flat")))
            summary_h = (
                f"Hotspot #{rank_idx} u=[{u0_h:.2f}..{u1_h:.2f}] v=[{v0_h:.2f}..{v1_h:.2f}] "
                f"({area_pct:.2f}% area, {h_mean:.0f}deg): REF {r_dir} (ny={r_ny_h:+.2f}) vs MOD {m_dir} (ny={m_ny_h:+.2f})"
            )
            top_hotspots.append({
                "rank": rank_idx,
                "area_px": c_n,
                "area_pct": round(area_pct, 2),
                "mean_err_deg": round(h_mean, 1),
                "bbox_px": [hx0, hy0, hx1, hy1],
                "bbox_uv": [round(u0_h, 3), round(v0_h, 3), round(u1_h, 3), round(v1_h, 3)],
                "ref_mean_ny": round(r_ny_h, 3),
                "mod_mean_ny": round(m_ny_h, 3),
                "summary": summary_h,
            })

    # 6x6 localized tile hotspot grid on `ang_macro_tol` (min tile area >= 0.8% of overlap)
    worst_tile_mean = macro_tol_mean
    worst_tile_gt45 = macro_tol_gt45_pct
    tiles_gt30 = 0
    tile_min_px = max(40, int(round(ov_px * 0.008)))
    for gy in range(6):
        for gx in range(6):
            tx0 = ox0 + int(gx * obw / 6)
            tx1 = ox0 + int((gx + 1) * obw / 6)
            ty0 = oy0 + int(gy * obh / 6)
            ty1 = oy0 + int((gy + 1) * obh / 6)
            tm = overlap[ty0:ty1, tx0:tx1]
            if int(tm.sum()) < tile_min_px:
                continue
            ta = ang_macro_tol[ty0:ty1, tx0:tx1][tm]
            t_mean = float(np.mean(ta))
            t_gt45 = float(np.mean(ta > 45.0)) * 100.0
            if t_mean > worst_tile_mean:
                worst_tile_mean = t_mean
            if t_gt45 > worst_tile_gt45:
                worst_tile_gt45 = t_gt45
            if t_mean > 30.0:
                tiles_gt30 += 1

    # Per-map adaptive interior 3D normal-crease alignment (`||grad(N_macro)||` strictly inside silhouette!)
    erode_c = max(3, min(6, int(round(float(min(obw, obh)) * 0.012))))
    m_in = _erode_mask_n(overlap, erode_c)

    def _nrm_grad_mag(nx_a: np.ndarray, ny_a: np.ndarray, nz_a: np.ndarray) -> np.ndarray:
        return np.sqrt(
            np.diff(nx_a, axis=1, prepend=nx_a[:, :1]) ** 2
            + np.diff(nx_a, axis=0, prepend=nx_a[:1, :]) ** 2
            + np.diff(ny_a, axis=1, prepend=ny_a[:, :1]) ** 2
            + np.diff(ny_a, axis=0, prepend=ny_a[:1, :]) ** 2
            + np.diff(nz_a, axis=1, prepend=nz_a[:, :1]) ** 2
            + np.diff(nz_a, axis=0, prepend=nz_a[:1, :]) ** 2
        )

    gr_in = _nrm_grad_mag(rnx_m, rny_m, rnz_m)
    gm_in = _nrm_grad_mag(mnx_m, mny_m, mnz_m)
    in_px = int(m_in.sum())
    crease_applicable = False
    interior_crease_f1: float | None = None
    interior_crease_prec: float | None = None
    interior_crease_rec: float | None = None
    crease_err_mean_deg: float | None = None
    er_mask = np.zeros_like(overlap, dtype=bool)
    em_mask = np.zeros_like(overlap, dtype=bool)
    if in_px >= 64:
        ref_thr_c = max(0.035, float(np.percentile(gr_in[m_in], 88)))
        mod_thr_c = max(0.035, float(np.percentile(gm_in[m_in], 88)))
        er_mask = m_in & (gr_in >= ref_thr_c)
        em_mask = m_in & (gm_in >= mod_thr_c)
        ref_c_px = int(er_mask.sum())
        if ref_c_px >= max(60, int(round(0.015 * in_px))):
            crease_err_mean = float(np.mean(ang_macro_tol[er_mask]))
            crease_err_mean_deg = round(crease_err_mean, 2)
            # Only apply the interior 3D crease gate when ref creases correspond to real macro 3D geometry
            # (i.e., either the model itself has interior creases OR the model macro normals genuinely disagree
            # along the ref creases > 15 deg). Prevents smooth curved domes with localized zero-mean stamped/embossed
            # texture relief (where macro_tol error is ~0.2 deg) from falsely failing!
            has_macro_crease_signal = (int(em_mask.sum()) >= max(30, int(round(0.008 * in_px)))) or (crease_err_mean > 15.0)
            if has_macro_crease_signal:
                crease_applicable = True
                tol_c = max(3, min(8, int(round(float(max(obw, obh)) * 0.012))))
                er_d = _dilate_box(er_mask, radius=tol_c)
                em_d = _dilate_box(em_mask, radius=tol_c)
                c_prec = float((em_mask & er_d).sum()) / float(max(int(em_mask.sum()), 1))
                c_rec = float((er_mask & em_d).sum()) / float(max(ref_c_px, 1))
                c_f1 = (2.0 * c_prec * c_rec) / max(c_prec + c_rec, 1e-6)
                interior_crease_prec = round(c_prec, 3)
                interior_crease_rec = round(c_rec, 3)
                interior_crease_f1 = round(c_f1, 3)

    # Per-part 3D surface-form agreement across genre-aware feature zones
    zones, is_weapon_zones = _resolve_normal_zones_for_kind(kind)
    part_audits: list[dict[str, Any]] = []
    mismatch_hints: list[str] = [h["summary"] for h in top_hotspots]
    for pid, plbl, fx0, fy0, fx1, fy1 in zones:
        if is_weapon_zones and facing_right is False:
            ux0, ux1 = 1.0 - fx1, 1.0 - fx0
        else:
            ux0, ux1 = fx0, fx1
        zx0 = max(0, rx0 + int(round(ux0 * bw)))
        zy0 = max(0, ry0 + int(round(fy0 * bh)))
        zx1 = min(rw, rx0 + int(round(ux1 * bw)))
        zy1 = min(rh, ry0 + int(round(fy1 * bh)))
        if zx1 - zx0 < 8 or zy1 - zy0 < 8:
            continue
        zm = overlap[zy0:zy1, zx0:zx1]
        zpx = int(zm.sum())
        if zpx < 30:
            continue
        r_form = _classify_normal_surface_form(rnx[zy0:zy1, zx0:zx1], rny[zy0:zy1, zx0:zx1], rnz[zy0:zy1, zx0:zx1], zm)
        m_form = _classify_normal_surface_form(mnx[zy0:zy1, zx0:zx1], mny[zy0:zy1, zx0:zx1], mnz[zy0:zy1, zx0:zx1], zm)
        z_ang = float(np.mean(ang_deg[zy0:zy1, zx0:zx1][zm]))
        z_ang_tol = float(np.mean(ang_macro_tol[zy0:zy1, zx0:zx1][zm]))
        z_gt45 = float(np.mean(ang_macro_tol[zy0:zy1, zx0:zx1][zm] > 45.0)) * 100.0
        z_cos = float(np.mean(dot[zy0:zy1, zx0:zx1][zm]))
        z_match = ((r_form["surface_form"] == m_form["surface_form"]) or (z_ang_tol <= 18.0)) and (z_gt45 <= 12.0)
        hint = ""
        if r_form["surface_form"] in ("horizontal_cylinder", "vertical_curved_ergonomic", "beveled_faceted") and m_form["surface_form"] == "flat_planar":
            hint = f"{pid}: 3D asset is flat_planar (err={z_ang:.1f}deg) vs ref {r_form['surface_form']} — add true curvature/chamfers!"
            mismatch_hints.append(hint)
        elif not z_match or z_ang_tol > 24.0 or z_gt45 > 12.0:
            hint = f"{pid}: localized 3D form mismatch (macro_tol={z_ang_tol:.1f}deg, >45deg={z_gt45:.1f}%, model={m_form['surface_form']} vs ref={r_form['surface_form']})"
            mismatch_hints.append(hint)
        part_audits.append({
            "part_id": pid,
            "label": plbl,
            "overlap_px": zpx,
            "ref_form": r_form["surface_form"],
            "model_form": m_form["surface_form"],
            "form_match": bool(z_match),
            "angular_err_deg": round(z_ang, 2),
            "macro_tol_angular_err_deg": round(z_ang_tol, 2),
            "macro_tol_gt45_pct": round(z_gt45, 1),
            "cosine_sim": round(z_cos, 4),
            "ref_curved_frac": r_form["curved_frac"],
            "model_curved_frac": m_form["curved_frac"],
            "hint": hint,
        })

    if global_bias_deg > 10.0:
        mismatch_hints.append(
            f"Global normal-rotation bias={global_bias_deg:.1f}deg — verify camera pose pitch/roll via `vforge verify-ref --solve-pose`."
        )

    flat_box_defect = bool(
        ref_curved_frac >= 0.18
        and (
            curved_ratio < 0.30
            or (curved_ratio < 0.45 and bevel_dir_agree < 60.0)
            or (curved_recall < 0.20 and curved_ang_err > 38.0)
        )
    )
    # Single-tile edge-noise guard: keep strict 26.0 deg cutoff whenever ANY real hotspot/global drift exists,
    # and relax to 28.5 deg ONLY when global 3D form is already razor-tight (<=15 deg mean, <=1.0% severe,
    # <=0.5% max blob, <=10% worst-tile severe, 0 hotspots) to avoid wasting 5+ iterations on +/-0.5 deg NB3 edge noise!
    tile_mean_limit = (
        28.5
        if (
            macro_tol_mean <= 15.0
            and macro_tol_gt45_pct <= 1.0
            and max_severe_cluster_pct <= 0.5
            and worst_tile_gt45 <= 10.0
            and severe_clusters_ge1pct == 0
        )
        else 26.0
    )
    localized_3d_defect = bool(
        max_severe_cluster_pct > 1.0
        or macro_tol_gt45_pct > 2.5
        or worst_tile_gt45 > 15.0
        or worst_tile_mean > tile_mean_limit
        or pitch_sign_flip_pct > 6.0
        or (
            crease_applicable
            and interior_crease_f1 is not None
            and interior_crease_f1 < 0.48
            and (crease_err_mean_deg is None or crease_err_mean_deg > 15.0)
        )
    )
    # v2.7 Strict Localized 3D Form Gate: eliminates false-greens on localized 60+ deg red bands while staying jitter-immune on clean billet weapons!
    pass_3d_form = bool(
        macro_tol_mean <= 20.0
        and macro_tol_med <= 16.0
        and macro_tol_p90 <= 32.0
        and macro_tol_cos >= 0.90
        and curved_ratio >= 0.45
        and bevel_dir_agree >= 70.0
        and not flat_box_defect
        and not localized_3d_defect
    )

    result: dict[str, Any] = {
        "available": True,
        "normal_audit_mode": "nb3_normal",
        "overlap_px": ov_px,
        "normal_cosine_sim": round(mean_cos, 4),
        "normal_mean_angular_err_deg": round(mean_ang, 2),
        "normal_median_angular_err_deg": round(med_ang, 2),
        "normal_p90_angular_err_deg": round(p90_ang, 2),
        "normal_within_20deg_pct": round(within_20, 1),
        "normal_within_30deg_pct": round(within_30, 1),
        "macro_p90_angular_err_deg": round(macro_p90, 2),
        "macro_tol_mean_deg": round(macro_tol_mean, 2),
        "macro_tol_med_deg": round(macro_tol_med, 2),
        "macro_tol_p90_deg": round(macro_tol_p90, 2),
        "macro_tol_cos": round(macro_tol_cos, 4),
        "macro_tol_severe_gt45_pct": round(macro_tol_gt45_pct, 2),
        "panel4_red_defect_pct": round(panel4_red_pct, 2),
        "max_severe_cluster_pct": round(max_severe_cluster_pct, 2),
        "severe_clusters_ge1pct": int(severe_clusters_ge1pct),
        "worst_tile_macro_tol_mean_deg": round(worst_tile_mean, 2),
        "worst_tile_macro_tol_gt45_pct": round(worst_tile_gt45, 1),
        "tiles_macro_tol_gt30_count": int(tiles_gt30),
        "strict_bevel_dir_45_pct": round(strict_bevel_45, 1),
        "pitch_sign_flip_pct": round(pitch_sign_flip_pct, 2),
        "global_normal_bias_deg": round(global_bias_deg, 2),
        "interior_crease_applicable": bool(crease_applicable),
        "interior_crease_f1": interior_crease_f1,
        "interior_crease_precision": interior_crease_prec,
        "interior_crease_recall": interior_crease_rec,
        "top_hotspots": top_hotspots,
        "ref_curved_frac": round(ref_curved_frac, 3),
        "model_curved_frac": round(mod_curved_frac, 3),
        "curved_coverage_ratio": round(curved_ratio, 3),
        "curved_region_angular_err_deg": round(curved_ang_err, 2),
        "curved_recall": round(curved_recall, 3),
        "bevel_direction_agreement_pct": round(bevel_dir_agree, 1),
        "flat_box_defect": flat_box_defect,
        "localized_3d_defect": localized_3d_defect,
        "pass_3d_form": pass_3d_form,
        "per_part_normal_audit": part_audits,
        "mismatch_hints": mismatch_hints[:12],
    }
    if return_arrays:
        result["_arrays"] = {
            "ref_normal_rgb": ref_n_rgb,
            "model_normal_rgb": placed_rgb,
            "overlap": overlap,
            "ref_mask": r_mask,
            "model_mask": placed_mask,
            "ang_deg": ang_deg,
            "ang_macro_tol": ang_macro_tol,
            "ref_curved": ref_curved,
            "mod_curved": mod_curved,
            "ref_creases": er_mask,
            "mod_creases": em_mask,
        }
    return result


def compute_depth_verification_metrics(
    ref_depth_or_normal_img: Any,
    model_depth_or_normal_rgba: Any,
    *,
    ref_mask: np.ndarray | None = None,
    ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0),
    depth_source: str = "nanobanana",
    return_arrays: bool = False,
) -> dict[str, Any]:
    """Compare 3D asset relief height/Z-depth against Reference Depth/Height map using planar-detrended affine fit.

    - When `depth_source == "integrated_from_nanobanana_normal"`, integrates BOTH the reference normal map and
      the model camera normal map with identical Mirror-DCT Poisson integration so pure normal-integrated targets
      never false-fail on occlusion step-jumps!
    - When `depth_source == "nanobanana"` (external/fused depth), compares Blender's rendered linear Z-depth map
      directly against the reference depth map.
    """
    is_integrated_pair = (str(depth_source or "").strip().lower() == "integrated_from_nanobanana_normal")

    ref_rgba = _load_image_rgba(ref_depth_or_normal_img)
    rh, rw = ref_rgba.shape[:2]
    if ref_mask is not None:
        r_mask = ref_mask.astype(bool)
        if r_mask.shape != (rh, rw):
            m_tmp = np.zeros((r_mask.shape[0], r_mask.shape[1], 4), dtype=np.uint8)
            m_tmp[..., 3] = np.where(r_mask, 255, 0).astype(np.uint8)
            r_mask = _resize_rgba(m_tmp, rw, rh)[..., 3] > 128
    else:
        r_mask = _extract_normal_map_mask(ref_rgba[..., :3]) if is_integrated_pair else (ref_rgba[..., 0] > 10)

    eff_bbox = tuple(int(v) for v in ref_bbox) if ref_bbox is not None else _mask_bbox(r_mask)
    mod_rgba = _load_image_rgba(model_depth_or_normal_rgba)
    bg_fill = (128, 128, 255) if is_integrated_pair else (0, 0, 0)
    placed_canvas, placed_mask = place_tight_bbox_on_canvas(mod_rgba, (rw, rh), eff_bbox, bg_rgb=bg_fill)
    placed_rgb = _load_image_rgba(placed_canvas)[..., :3]
    dx_s, dy_s = int(core_shift_px[0]), int(core_shift_px[1])
    placed_rgb, placed_mask = _shift_canvas_and_mask(placed_rgb, placed_mask, dx_s, dy_s, fill_rgb=bg_fill)

    overlap_raw = r_mask & placed_mask
    overlap = _erode_mask_1px(overlap_raw)
    if int(overlap.sum()) < 40:
        overlap = overlap_raw
    ov_px = int(overlap.sum())
    if ov_px < 24:
        return {"available": False, "overlap_px": ov_px, "reason": "Insufficient overlapping foreground pixels for depth audit."}

    if is_integrated_pair:
        rnx, rny, rnz = _decode_opengl_normal_rgb(ref_rgba[..., :3])
        mnx, mny, mnz = _decode_opengl_normal_rgb(placed_rgb)
        zr = _integrate_normal_mirror_dct(rnx, rny, rnz, overlap)
        zm = _integrate_normal_mirror_dct(mnx, mny, mnz, overlap)
    else:
        zr = ref_rgba[..., 0].astype(np.float32) / 255.0
        zm = placed_rgb[..., 0].astype(np.float32) / 255.0

    ys, xs = np.where(overlap)
    ox0, oy0 = int(xs.min()), int(ys.min())
    ox1, oy1 = int(xs.max()) + 1, int(ys.max()) + 1
    obw, obh = max(1, ox1 - ox0), max(1, oy1 - oy0)

    zr_v = zr[overlap].astype(np.float64)
    zm_v = zm[overlap].astype(np.float64)
    zr_span = max(float(np.percentile(zr_v, 95) - np.percentile(zr_v, 5)), 1e-4)
    zm_span = max(float(np.percentile(zm_v, 95) - np.percentile(zm_v, 5)), 1e-4)

    # Pure affine correlation
    corr_affine = float(np.corrcoef(zr_v, zm_v)[0, 1]) if (float(np.std(zr_v)) > 1e-6 and float(np.std(zm_v)) > 1e-6) else 0.0

    # Planar-detrended affine fit: zr ~= a * zm + bx * xn + by * yn + c (enforcing a > 0!)
    xn = (xs.astype(np.float64) - 0.5 * (ox0 + ox1)) / float(obw)
    yn = (ys.astype(np.float64) - 0.5 * (oy0 + oy1)) / float(obh)
    A = np.column_stack([zm_v, xn, yn, np.ones_like(zm_v)])
    try:
        coef, _, _, _ = np.linalg.lstsq(A, zr_v, rcond=None)
        a_fit, bx_fit, by_fit, c_fit = float(coef[0]), float(coef[1]), float(coef[2]), float(coef[3])
    except Exception:
        a_fit, bx_fit, by_fit, c_fit = 1.0, 0.0, 0.0, 0.0

    if a_fit <= 0.0:
        # Never allow an inverted depth fit to appear correlated!
        a_eff = 0.0
        z_fit_v = bx_fit * xn + by_fit * yn + c_fit
        corr_det = min(0.0, corr_affine)
    else:
        a_eff = a_fit
        z_fit_v = a_eff * zm_v + bx_fit * xn + by_fit * yn + c_fit
        corr_det = float(np.corrcoef(zr_v, z_fit_v)[0, 1]) if (float(np.std(zr_v)) > 1e-6 and float(np.std(z_fit_v)) > 1e-6) else 0.0

    err_v = np.abs(zr_v - z_fit_v) / zr_span
    det_mae = float(np.mean(err_v))
    det_p90 = float(np.percentile(err_v, 90))
    # Protrusion relief amplitude scale ratio (model relief span / reference relief span for integrated pairs)
    scale_ratio = float(zm_span / zr_span) if is_integrated_pair else (float(1.0 / max(a_eff, 1e-4)) if a_eff > 1e-3 else 0.0)

    # Worst 6x6 tile detrended depth MAE
    err_map = np.zeros((rh, rw), dtype=np.float32)
    err_map[overlap] = err_v.astype(np.float32)
    worst_tile_mae = det_mae
    t_min_px = max(40, int(round(ov_px * 0.008)))
    for gy in range(6):
        for gx in range(6):
            tx0 = ox0 + int(gx * obw / 6)
            tx1 = ox0 + int((gx + 1) * obw / 6)
            ty0 = oy0 + int(gy * obh / 6)
            ty1 = oy0 + int((gy + 1) * obh / 6)
            tm = overlap[ty0:ty1, tx0:tx1]
            if int(tm.sum()) < t_min_px:
                continue
            tm_mae = float(np.mean(err_map[ty0:ty1, tx0:tx1][tm]))
            if tm_mae > worst_tile_mae:
                worst_tile_mae = tm_mae

    if is_integrated_pair:
        # Normal-integrated height is derived from the same normal map already audited directly;
        # thin/flat orthographic silhouettes experience Poisson boundary drift, so keep pass_depth advisory.
        pass_depth = bool(a_fit > 0.0 and corr_det >= 0.55)
    else:
        pass_depth = bool(a_fit > 0.0 and corr_det >= 0.85 and det_p90 <= 0.22)

    out: dict[str, Any] = {
        "available": True,
        "depth_source": str(depth_source or ""),
        "is_independent_depth": not is_integrated_pair,
        "mode": "integrated_normal_height" if is_integrated_pair else "camera_z_depth",
        "overlap_px": ov_px,
        "depth_affine_corr": round(corr_affine, 4),
        "depth_detrended_corr": round(corr_det, 4),
        "depth_detrended_mae": round(det_mae, 4),
        "depth_detrended_p90_err": round(det_p90, 4),
        "depth_protrusion_scale_ratio": round(scale_ratio, 3),
        "depth_worst_tile_mae": round(worst_tile_mae, 4),
        "pass_depth_relief": pass_depth,
    }
    if return_arrays:
        def _to_u8(z_a: np.ndarray) -> np.ndarray:
            lo_z = float(np.percentile(z_a[overlap], 2))
            hi_z = float(np.percentile(z_a[overlap], 98))
            zn = np.clip((z_a - lo_z) / max(hi_z - lo_z, 1e-4), 0.0, 1.0)
            return np.where(overlap, np.clip(18.0 + zn * 232.0 + 0.5, 0, 255), 0).astype(np.uint8)

        out["_arrays"] = {
            "ref_depth_u8": _to_u8(zr),
            "mod_depth_u8": _to_u8(zm),
            "err_map": err_map,
            "overlap": overlap,
        }
    return out


def compose_4panel_normal_diff(
    ref_normal_img: Any,
    model_normal_rgba: Any,
    normal_metrics: dict[str, Any],
    *,
    ref_mask: np.ndarray | None = None,
    ref_bbox: tuple[int, int, int, int] | None = None,
    core_shift_px: tuple[int, int] = (0, 0),
    title: str = "3D ASSET NORMAL AUDIT (MODEL CAMERA-SPACE NORMAL vs REF NB3 NORMAL)",
    ref_depth_img: Any | None = None,
    model_depth_rgba: Any | None = None,
    depth_metrics: dict[str, Any] | None = None,
    depth_source: str = "integrated_from_nanobanana_normal",
) -> Any:
    """Compose the v2.7 3D Asset Normal & Depth Verification Sheet (1-row 4-panel OR 2-row 8-panel when depth is available).

    Row 1:
      1. Reference NB3 Normal | 2. 3D Asset Camera Normal | 3. Angular Error Heatmap (+ numbered red hotspot boxes) | 4. Curve Agreement
    Row 2 (v2.7 — automatically rendered whenever depth/height comparison runs):
      5. Ref 3D Height/Depth | 6. Model Z-Depth/Height | 7. Detrended Depth Error Heatmap | 8. Interior 3D Crease Overlay
    """
    calc = compute_normal_verification_metrics(
        ref_normal_img,
        model_normal_rgba,
        ref_mask=ref_mask,
        ref_bbox=ref_bbox,
        core_shift_px=core_shift_px,
        return_arrays=True,
    )
    arrs = calc.get("_arrays")
    if not arrs:
        ref_rgb = _load_image_rgba(ref_normal_img)[..., :3]
        return Image.fromarray(ref_rgb, mode="RGB") if Image is not None else ref_rgb

    ref_rgb = arrs["ref_normal_rgb"]
    mod_rgb = arrs["model_normal_rgb"]
    ov = arrs["overlap"]
    ang = arrs["ang_deg"]
    ref_c = arrs["ref_curved"]
    mod_c = arrs["mod_curved"]
    er_cr = arrs.get("ref_creases")
    em_cr = arrs.get("mod_creases")
    h, w = ref_rgb.shape[:2]

    # Panel 3: 3D Angular Error Heatmap (0 deg=navy, 15 deg=cyan, 30 deg=yellow, 60+ deg=bright red)
    t = np.clip(ang / 60.0, 0.0, 1.0)
    heat = np.full((h, w, 3), (18, 22, 32), dtype=np.uint8)
    r_ch = np.clip(np.where(t < 0.5, 18.0 + 474.0 * t, 255.0), 0, 255)
    g_ch = np.clip(np.where(t < 0.25, 40.0 + 760.0 * t, np.where(t < 0.6, 230.0, 230.0 - 500.0 * (t - 0.6))), 0, 255)
    b_ch = np.clip(np.where(t < 0.35, 140.0 + 260.0 * t, np.where(t < 0.6, 231.0 - 900.0 * (t - 0.35), 24.0)), 0, 255)
    heat[ov, 0] = r_ch[ov].astype(np.uint8)
    heat[ov, 1] = g_ch[ov].astype(np.uint8)
    heat[ov, 2] = b_ch[ov].astype(np.uint8)
    sil_only = (arrs["ref_mask"] ^ arrs["model_mask"]) & ~ov
    heat[sil_only] = (55, 62, 78)

    # Draw numbered hotspot repair boxes directly on Panel 3 array
    m_use = normal_metrics if normal_metrics.get("available") else calc
    hotspots = list(m_use.get("top_hotspots") or calc.get("top_hotspots") or [])
    for hs in hotspots[:3]:
        bpx = hs.get("bbox_px")
        if isinstance(bpx, list) and len(bpx) == 4:
            hx0, hy0, hx1, hy1 = [max(0, int(v)) for v in bpx]
            hx1 = min(w - 1, max(hx0, hx1 - 1))
            hy1 = min(h - 1, max(hy0, hy1 - 1))
            box_c = (255, 230, 40) if int(hs.get("rank", 1)) > 1 else (255, 60, 60)
            for bw_i in range(2):
                heat[max(0, hy0 - bw_i), hx0 : hx1 + 1] = box_c
                heat[min(h - 1, hy1 + bw_i), hx0 : hx1 + 1] = box_c
                heat[hy0 : hy1 + 1, max(0, hx0 - bw_i)] = box_c
                heat[hy0 : hy1 + 1, min(w - 1, hx1 + bw_i)] = box_c

    # Panel 4: Bevel/Curve Agreement (Green=curved match, Blue=flat match, Yellow=moderate err, RED=flat-box/wrong bevel!)
    agree = np.full((h, w, 3), (18, 22, 32), dtype=np.uint8)
    agree[ov & ~ref_c & (ang <= 25.0)] = (72, 130, 215)
    agree[ov & ref_c & mod_c & (ang <= 25.0)] = (34, 197, 94)
    agree[ov & (ang > 25.0) & (ang <= 40.0)] = (245, 190, 35)
    agree[ov & ((ang > 40.0) | (ref_c & ~mod_c & (ang > 22.0)))] = (239, 58, 68)
    agree[sil_only] = (55, 62, 78)

    row1_panels = [
        ("1. REF NB3 NORMAL (TARGET 3D FORM)", ref_rgb),
        ("2. 3D ASSET CAMERA NORMAL (ACTUAL MESH)", mod_rgb),
        ("3. 3D NORMAL ERROR + HOTSPOTS (RED=60+)", heat),
        ("4. CURVE AGREEMENT (GRN=OK / RED=WRONG)", agree),
    ]

    # Optional Row 2 (v2.7 Depth + Interior 3D Crease Overlay)
    row2_panels: list[tuple[str, np.ndarray]] = []
    d_calc: dict[str, Any] = {}
    if ref_depth_img is not None and model_depth_rgba is not None:
        d_calc = compute_depth_verification_metrics(
            ref_depth_img,
            model_depth_rgba,
            ref_mask=arrs["ref_mask"],
            ref_bbox=ref_bbox,
            core_shift_px=core_shift_px,
            depth_source=depth_source,
            return_arrays=True,
        )
    elif isinstance(depth_metrics, dict) and depth_metrics.get("available"):
        # Compute integrated normal height visualization automatically from the normal pair
        d_calc = compute_depth_verification_metrics(
            ref_normal_img,
            model_normal_rgba,
            ref_mask=arrs["ref_mask"],
            ref_bbox=ref_bbox,
            core_shift_px=core_shift_px,
            depth_source="integrated_from_nanobanana_normal",
            return_arrays=True,
        )

    if d_calc.get("available") and d_calc.get("_arrays"):
        da = d_calc["_arrays"]
        d_ov = da["overlap"]
        r_dep_rgb = np.repeat(da["ref_depth_u8"][..., None], 3, axis=2)
        m_dep_rgb = np.repeat(da["mod_depth_u8"][..., None], 3, axis=2)
        de = np.clip(da["err_map"] / 0.30, 0.0, 1.0)
        d_heat = np.full((h, w, 3), (18, 22, 32), dtype=np.uint8)
        d_heat[d_ov, 0] = np.clip(np.where(de[d_ov] < 0.5, 24.0 + 460.0 * de[d_ov], 255.0), 0, 255).astype(np.uint8)
        d_heat[d_ov, 1] = np.clip(np.where(de[d_ov] < 0.5, 190.0, 220.0 - 380.0 * (de[d_ov] - 0.5)), 0, 255).astype(np.uint8)
        d_heat[d_ov, 2] = np.clip(np.where(de[d_ov] < 0.4, 220.0 - 400.0 * de[d_ov], 30.0), 0, 255).astype(np.uint8)

        # Panel 8: Interior 3D Crease Overlay (RED=Ref Missing, CYAN=Model Extra, GREEN=Matched 3D Crease)
        cr_vis = np.full((h, w, 3), (18, 22, 32), dtype=np.uint8)
        cr_vis[ov] = (34, 42, 56)
        if er_cr is not None and em_cr is not None:
            tol_vis = max(2, min(5, int(round(max(h, w) * 0.006))))
            er_d = _dilate_box(er_cr, radius=tol_vis)
            em_d = _dilate_box(em_cr, radius=tol_vis)
            cr_vis[er_cr & ~em_d] = (239, 68, 68)
            cr_vis[em_cr & ~er_d] = (34, 211, 238)
            cr_vis[(er_cr & em_d) | (em_cr & er_d)] = (34, 197, 94)

        row2_panels = [
            ("5. REF 3D HEIGHT / DEPTH", r_dep_rgb),
            ("6. MODEL CAMERA Z-DEPTH / HEIGHT", m_dep_rgb),
            ("7. DETRENDED DEPTH ERROR (RED=30%+)", d_heat),
            ("8. INTERIOR 3D CREASES (GRN=OK RED=REF)", cr_vis),
        ]

    d_use = depth_metrics if (isinstance(depth_metrics, dict) and depth_metrics.get("available")) else d_calc
    tw = 420
    th = max(180, min(360, int(round(tw * (h / max(w, 1))))))
    gap = 10
    hdr_h = 68
    lbl_h = 24
    pad = 12
    n_rows = 2 if row2_panels else 1
    cw = pad * 2 + tw * 4 + gap * 3
    ch = hdr_h + pad * 2 + n_rows * (lbl_h + th) + (gap if n_rows == 2 else 0)

    if Image is None:
        canvas = np.full((ch, cw, 3), (14, 19, 30), dtype=np.uint8)
        for r_idx, r_panels in enumerate([row1_panels] + ([row2_panels] if row2_panels else [])):
            for idx, (_lbl, parr) in enumerate(r_panels):
                px0 = pad + idx * (tw + gap)
                py0 = hdr_h + pad + r_idx * (lbl_h + th + gap) + lbl_h
                rs = _resize_rgba(_load_image_rgba(parr), tw, th)[..., :3]
                canvas[py0 : py0 + th, px0 : px0 + tw] = rs
        return canvas

    im_out = Image.new("RGB", (cw, ch), (14, 19, 30))
    draw = ImageDraw.Draw(im_out)
    f_h = _load_pil_font(15, bold=True)
    f_s = _load_pil_font(11, bold=False)
    draw.rectangle([0, 0, cw, hdr_h], fill=(24, 33, 49))
    if m_use.get("pass_3d_form"):
        status_tag = "PASS 3D FORM"
        status_col = (74, 222, 128)
    elif m_use.get("flat_box_defect"):
        status_tag = "FAIL: FLAT-BOX DEFECT"
        status_col = (248, 113, 113)
    elif m_use.get("localized_3d_defect"):
        status_tag = "FAIL: LOCALIZED 3D FORM DEFECT"
        status_col = (248, 113, 113)
    else:
        status_tag = "FAIL 3D FORM"
        status_col = (248, 113, 113)
    draw.text((pad, 6), f"{title}  [{status_tag}]", fill=status_col, font=f_h)
    sub_line1 = (
        f"LP_tol: mean={m_use.get('macro_tol_mean_deg', m_use.get('normal_mean_angular_err_deg', 0)):.1f}deg | "
        f"p90={m_use.get('macro_tol_p90_deg', m_use.get('normal_p90_angular_err_deg', 0)):.1f}deg | "
        f"cos={m_use.get('macro_tol_cos', m_use.get('normal_cosine_sim', 0)):.3f} | "
        f">45deg={m_use.get('macro_tol_severe_gt45_pct', 0):.2f}% | "
        f"max_blob={m_use.get('max_severe_cluster_pct', 0):.2f}% | "
        f"worst_tile={m_use.get('worst_tile_macro_tol_gt45_pct', 0):.1f}% | "
        f"pitch_flip={m_use.get('pitch_sign_flip_pct', 0):.1f}%"
    )
    cr_f1 = m_use.get("interior_crease_f1")
    cr_txt = f"crease_F1={cr_f1:.3f}" if cr_f1 is not None else "crease_F1=n/a"
    d_txt = (
        f" | depth_corr={d_use.get('depth_detrended_corr', 0):.3f} p90={d_use.get('depth_detrended_p90_err', 0):.3f} scale={d_use.get('depth_protrusion_scale_ratio', 1):.2f}"
        if isinstance(d_use, dict) and d_use.get("available")
        else ""
    )
    sub_line2 = (
        f"RAW: mean={m_use.get('normal_mean_angular_err_deg', 0):.1f}deg within20={m_use.get('normal_within_20deg_pct', 0):.0f}% | "
        f"curved_ratio={m_use.get('curved_coverage_ratio', 0):.2f} | bevel45={m_use.get('strict_bevel_dir_45_pct', m_use.get('bevel_direction_agreement_pct', 0)):.0f}% | "
        f"{cr_txt}{d_txt}"
    )
    draw.text((pad, 28), sub_line1, fill=(226, 232, 240), font=f_s)
    draw.text((pad, 46), sub_line2, fill=(148, 163, 184), font=f_s)

    all_rows = [row1_panels] + ([row2_panels] if row2_panels else [])
    for r_idx, r_panels in enumerate(all_rows):
        for idx, (plbl, parr) in enumerate(r_panels):
            px0 = pad + idx * (tw + gap)
            py0 = hdr_h + pad + r_idx * (lbl_h + th + gap)
            draw.rectangle([px0 - 1, py0 - 1, px0 + tw + 1, py0 + lbl_h + th + 1], outline=(56, 70, 94), width=1)
            draw.rectangle([px0, py0, px0 + tw, py0 + lbl_h], fill=(30, 41, 59))
            draw.text((px0 + 6, py0 + 5), plbl, fill=(34, 211, 238), font=f_s)
            pim = Image.fromarray(parr, mode="RGB")
            sc_p = min(tw / max(pim.width, 1), th / max(pim.height, 1))
            nw = max(1, int(round(pim.width * sc_p)))
            nh = max(1, int(round(pim.height * sc_p)))
            rs = pim.resize((nw, nh), Image.Resampling.LANCZOS)
            tile_bg = Image.new("RGB", (tw, th), (10, 14, 22))
            ox_p = (tw - nw) // 2
            oy_p = (th - nh) // 2
            tile_bg.paste(rs, (ox_p, oy_p))
            # Stamp crisp numbered badges onto Panel 3 hotspots (with semantic zone + deg/mm delta when available)
            if r_idx == 0 and idx == 2 and hotspots:
                tdraw = ImageDraw.Draw(tile_bg)
                for hs in hotspots[:3]:
                    bpx = hs.get("bbox_px")
                    if isinstance(bpx, list) and len(bpx) == 4:
                        tx_b = ox_p + int(round(bpx[0] * sc_p))
                        ty_b = max(2, oy_p + int(round(bpx[1] * sc_p)) - 14)
                        rk = int(hs.get("rank", 1))
                        z_nm = str(hs.get("zone_name") or "").strip()
                        if z_nm:
                            z_short = z_nm[:14]
                            d_bits: list[str] = []
                            p_deg = hs.get("pitch_delta_deg")
                            if isinstance(p_deg, (int, float)) and abs(float(p_deg)) >= 1.0:
                                d_bits.append(f"{float(p_deg):+.0f}d")
                            d_mm = hs.get("delta_mm")
                            if isinstance(d_mm, (int, float)) and abs(float(d_mm)) >= 0.5:
                                d_bits.append(f"{float(d_mm):+.1f}mm")
                            badge_txt = f"#{rk} {z_short}" + (f" {'/'.join(d_bits)}" if d_bits else "")
                        else:
                            badge_txt = f"#{rk} {hs.get('area_pct', 0):.1f}%"
                        try:
                            bb_t = tdraw.textbbox((0, 0), badge_txt, font=f_s)
                            bw_pill = max(38, int(bb_t[2] - bb_t[0]) + 6)
                            bh_pill = max(13, int(bb_t[3] - bb_t[1]) + 4)
                        except Exception:
                            bw_pill = max(38, len(badge_txt) * 6 + 6)
                            bh_pill = 14
                        tx_b = max(2, min(tw - bw_pill - 2, tx_b))
                        tdraw.rectangle([tx_b, ty_b, min(tw - 1, tx_b + bw_pill), min(th - 1, ty_b + bh_pill)], fill=(15, 23, 42))
                        tdraw.text((tx_b + 3, ty_b + 1), badge_txt, fill=(255, 230, 40), font=f_s)
            im_out.paste(tile_bg, (px0, py0 + lbl_h))
    return im_out


def render_model_camera_depth_map(
    sc: Any,
    cam_obj: Any,
    out_depth_rgba_png: str | Path,
    *,
    targets: list[Any] | None = None,
    samples: int = 4,
    engine: str = "cycles",
    out_z16_png: str | Path | None = None,
    out_meta: dict[str, Any] | None = None,
) -> str:
    """Render the 3D asset's normalized linear Camera View-Z Depth Map (brighter=closer, darker=farther, RGBA).

    Strictly returns `os.path.abspath(out_depth_rgba_png)` (`str`) for 100% backward compatibility.
    Supports `engine="eevee"`/`"fast"` (~45-280 ms, pixel-equivalent mean diff `0.12/255` vs Cycles on Blender 5.3.1,
    with automatic Cycles fallback if headless EEVEE fails) AND optional `out_z16_png` (16-bit linear depth) +
    `out_meta` dict (`z_near_bu`, `z_far_bu`, `z_near_m`, `z_far_m`, `scene_scale`, `engine_used`, `z16_path`).
    """
    bpy = _require_bpy()
    from mathutils import Vector  # type: ignore

    bake, _core = _load_vflib_mods()
    tgt_list = targets if targets else _select_scene_targets()
    lo, hi = _targets_world_bbox(tgt_list)
    scene_scale = _get_scene_scale_safe(sc)
    corners = [
        Vector((x, y, z))
        for x in (lo.x, hi.x)
        for y in (lo.y, hi.y)
        for z in (lo.z, hi.z)
    ]
    cam_inv = cam_obj.matrix_world.inverted()
    z_dists = [-(cam_inv @ c).z for c in corners]
    z_near = max(0.005, min(z_dists) - 0.01 * max(1e-3, max(z_dists) - min(z_dists)))
    z_far = max(z_near + 0.02, max(z_dists) + 0.01 * max(1e-3, max(z_dists) - min(z_dists)))

    vl = bpy.context.view_layer
    prev_cam = sc.camera
    prev_override = vl.material_override
    prev_eng = sc.render.engine
    prev_samples = int(sc.cycles.samples)
    prev_denoise = bool(sc.cycles.use_denoising)
    prev_transp = bool(sc.render.film_transparent)
    prev_cm = sc.render.image_settings.color_mode
    prev_fmt = sc.render.image_settings.file_format
    prev_depth = getattr(sc.render.image_settings, "color_depth", "8")
    prev_vt = sc.view_settings.view_transform
    prev_dd = sc.display_settings.display_device
    prev_look = sc.view_settings.look
    prev_exp = float(sc.view_settings.exposure)
    prev_gam = float(sc.view_settings.gamma)
    prev_bounces = int(sc.cycles.max_bounces)
    img_set = sc.render.image_settings
    prev_img_cm = getattr(img_set, "color_management", "FOLLOW_SCENE")
    prev_img_dd = getattr(getattr(img_set, "display_settings", None), "display_device", "sRGB")
    prev_img_vt = getattr(getattr(img_set, "view_settings", None), "view_transform", "Raw")
    prev_img_look = getattr(getattr(img_set, "view_settings", None), "look", "None")
    prev_img_exp = float(getattr(getattr(img_set, "view_settings", None), "exposure", 0.0))
    prev_img_gam = float(getattr(getattr(img_set, "view_settings", None), "gamma", 1.0))

    mat = bpy.data.materials.new(name="VF_CameraDepthAuditMat_TMP")
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    n_cam = nt.nodes.new("ShaderNodeCameraData")
    n_map = nt.nodes.new("ShaderNodeMapRange")
    n_map.clamp = True
    n_map.inputs["From Min"].default_value = float(z_near)
    n_map.inputs["From Max"].default_value = float(z_far)
    # Near = bright white (0.96), Far = dark gray (0.08) matching Stage 0 depth convention
    n_map.inputs["To Min"].default_value = 0.96
    n_map.inputs["To Max"].default_value = 0.08
    n_comb = nt.nodes.new("ShaderNodeCombineColor")
    n_emit = nt.nodes.new("ShaderNodeEmission")
    n_emit.inputs["Strength"].default_value = 1.0
    n_out = nt.nodes.new("ShaderNodeOutputMaterial")

    nt.links.new(n_cam.outputs["View Z Depth"], n_map.inputs["Value"])
    nt.links.new(n_map.outputs["Result"], n_comb.inputs["Red"])
    nt.links.new(n_map.outputs["Result"], n_comb.inputs["Green"])
    nt.links.new(n_map.outputs["Result"], n_comb.inputs["Blue"])
    nt.links.new(n_comb.outputs["Color"], n_emit.inputs["Color"])
    nt.links.new(n_emit.outputs["Emission"], n_out.inputs["Surface"])

    out_p = os.path.abspath(str(out_depth_rgba_png))
    os.makedirs(os.path.dirname(out_p), exist_ok=True)
    req_eng = str(engine or "cycles").strip().lower()
    engine_used = "CYCLES"
    try:
        sc.camera = cam_obj
        sc.render.film_transparent = True
        img_set.file_format = "PNG"
        img_set.color_mode = "RGBA"
        sc.display_settings.display_device = "sRGB"
        sc.view_settings.view_transform = "Raw"
        sc.view_settings.look = "None"
        sc.view_settings.exposure = 0.0
        sc.view_settings.gamma = 1.0
        if hasattr(img_set, "color_management"):
            img_set.color_management = "OVERRIDE"
            img_set.display_settings.display_device = "sRGB"
            img_set.view_settings.view_transform = "Raw"
            img_set.view_settings.look = "None"
            img_set.view_settings.exposure = 0.0
            img_set.view_settings.gamma = 1.0
        vl.material_override = mat

        def _do_render(dst_file: str) -> str:
            if req_eng in ("eevee", "fast", "auto"):
                eid = _configure_eevee_geometry_pass(sc)
                if eid is not None:
                    try:
                        bake.render_still_safe(sc, dst_file, cooldown=0.0)
                        return eid
                    except Exception:
                        pass
            bake.enable_cycles_gpu(sc, use_denoising=False)
            sc.cycles.samples = max(1, int(samples))
            sc.cycles.use_denoising = False
            sc.cycles.max_bounces = 0
            bake.render_still_safe(sc, dst_file, cooldown=0.0)
            return "CYCLES"

        engine_used = _do_render(out_p)
        z16_written: str | None = None
        if out_z16_png:
            z16_p = os.path.abspath(str(out_z16_png))
            os.makedirs(os.path.dirname(z16_p), exist_ok=True)
            n_map.inputs["To Min"].default_value = 0.0
            n_map.inputs["To Max"].default_value = 1.0
            try:
                img_set.color_depth = "16"
            except Exception:
                pass
            _do_render(z16_p)
            z16_written = z16_p

        if isinstance(out_meta, dict):
            mw_c = cam_obj.matrix_world
            rot3 = mw_c.to_3x3().normalized()
            out_meta.update({
                "z_near_bu": round(float(z_near), 5),
                "z_far_bu": round(float(z_far), 5),
                "z_near_m": round(float(z_near) / scene_scale, 5),
                "z_far_m": round(float(z_far) / scene_scale, 5),
                "scene_scale": scene_scale,
                "lens_mm": float(cam_obj.data.lens),
                "sensor_width_mm": float(cam_obj.data.sensor_width),
                "origin_bu": [float(mw_c.translation.x), float(mw_c.translation.y), float(mw_c.translation.z)],
                "right": [float(v) for v in (rot3 @ Vector((1.0, 0.0, 0.0)))],
                "up": [float(v) for v in (rot3 @ Vector((0.0, 1.0, 0.0)))],
                "forward": [float(v) for v in (rot3 @ Vector((0.0, 0.0, -1.0)))],
                "engine_used": engine_used,
                "z16_path": z16_written,
            })
        return out_p
    finally:
        vl.material_override = prev_override
        sc.camera = prev_cam
        sc.render.engine = prev_eng
        sc.cycles.samples = prev_samples
        sc.cycles.use_denoising = prev_denoise
        sc.cycles.max_bounces = prev_bounces
        sc.render.film_transparent = prev_transp
        img_set.color_mode = prev_cm
        img_set.file_format = prev_fmt
        try:
            img_set.color_depth = prev_depth
        except Exception:
            pass
        try:
            sc.display_settings.display_device = prev_dd
            sc.view_settings.view_transform = prev_vt
            sc.view_settings.look = prev_look
            if hasattr(img_set, "color_management"):
                img_set.color_management = prev_img_cm
                img_set.display_settings.display_device = prev_img_dd
                img_set.view_settings.view_transform = prev_img_vt
                img_set.view_settings.look = prev_img_look
                img_set.view_settings.exposure = prev_img_exp
                img_set.view_settings.gamma = prev_img_gam
        except Exception:
            pass
        sc.view_settings.exposure = prev_exp
        sc.view_settings.gamma = prev_gam
        try:
            if mat.name in bpy.data.materials:
                bpy.data.materials.remove(mat)
        except Exception:
            pass


def render_model_camera_normal_map(
    sc: Any,
    cam_obj: Any,
    out_normal_rgba_png: str | Path,
    *,
    samples: int = 4,
    engine: str = "cycles",
) -> str:
    """Render the 3D asset's TRUE OpenGL Camera-Space Normal Map (`R=nx, G=ny, B=nz` in [0,1] on transparent BG).

    Supports `engine="eevee"`/`"fast"` (~44 ms warm, pixel-equivalent `mean diff = 0.14/255` vs Cycles on Blender 5.3.1,
    with automatic Cycles fallback) and `engine="cycles"` (zero-bounce GPU Emission override).
    """
    bpy = _require_bpy()
    bake, _core = _load_vflib_mods()

    vl = bpy.context.view_layer
    prev_cam = sc.camera
    prev_override = vl.material_override
    prev_eng = sc.render.engine
    prev_samples = int(sc.cycles.samples)
    prev_denoise = bool(sc.cycles.use_denoising)
    prev_transp = bool(sc.render.film_transparent)
    prev_cm = sc.render.image_settings.color_mode
    prev_fmt = sc.render.image_settings.file_format
    prev_vt = sc.view_settings.view_transform
    prev_dd = sc.display_settings.display_device
    prev_look = sc.view_settings.look
    prev_exp = float(sc.view_settings.exposure)
    prev_gam = float(sc.view_settings.gamma)
    prev_bounces = int(sc.cycles.max_bounces)
    img_set = sc.render.image_settings
    prev_img_cm = getattr(img_set, "color_management", "FOLLOW_SCENE")
    prev_img_dd = getattr(getattr(img_set, "display_settings", None), "display_device", "sRGB")
    prev_img_vt = getattr(getattr(img_set, "view_settings", None), "view_transform", "Raw")
    prev_img_look = getattr(getattr(img_set, "view_settings", None), "look", "None")
    prev_img_exp = float(getattr(getattr(img_set, "view_settings", None), "exposure", 0.0))
    prev_img_gam = float(getattr(getattr(img_set, "view_settings", None), "gamma", 1.0))

    mat = bpy.data.materials.new(name="VF_CameraNormalAuditMat_TMP")
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    n_geo = nt.nodes.new("ShaderNodeNewGeometry")
    n_vt = nt.nodes.new("ShaderNodeVectorTransform")
    n_vt.vector_type = "NORMAL"
    n_vt.convert_from = "WORLD"
    n_vt.convert_to = "CAMERA"
    n_norm = nt.nodes.new("ShaderNodeVectorMath")
    n_norm.operation = "NORMALIZE"
    n_madd = nt.nodes.new("ShaderNodeVectorMath")
    n_madd.operation = "MULTIPLY_ADD"
    # Cycles/EEVEE CAMERA space has +X right, +Y up, -Z toward camera -> flip Z sign to match OpenGL (+Z toward viewer)!
    n_madd.inputs[1].default_value = (0.5, 0.5, -0.5)
    n_madd.inputs[2].default_value = (0.5, 0.5, 0.5)
    n_emit = nt.nodes.new("ShaderNodeEmission")
    n_emit.inputs["Strength"].default_value = 1.0
    n_out = nt.nodes.new("ShaderNodeOutputMaterial")

    nt.links.new(n_geo.outputs["Normal"], n_vt.inputs["Vector"])
    nt.links.new(n_vt.outputs["Vector"], n_norm.inputs[0])
    nt.links.new(n_norm.outputs["Vector"], n_madd.inputs[0])
    nt.links.new(n_madd.outputs["Vector"], n_emit.inputs["Color"])
    nt.links.new(n_emit.outputs["Emission"], n_out.inputs["Surface"])

    out_p = os.path.abspath(str(out_normal_rgba_png))
    os.makedirs(os.path.dirname(out_p), exist_ok=True)
    req_eng = str(engine or "cycles").strip().lower()
    try:
        sc.camera = cam_obj
        sc.render.film_transparent = True
        img_set.file_format = "PNG"
        img_set.color_mode = "RGBA"
        # Override BOTH scene and image_settings color management to `Raw` so AgX/Filmic NEVER desaturate normals!
        sc.display_settings.display_device = "sRGB"
        sc.view_settings.view_transform = "Raw"
        sc.view_settings.look = "None"
        sc.view_settings.exposure = 0.0
        sc.view_settings.gamma = 1.0
        if hasattr(img_set, "color_management"):
            img_set.color_management = "OVERRIDE"
            img_set.display_settings.display_device = "sRGB"
            img_set.view_settings.view_transform = "Raw"
            img_set.view_settings.look = "None"
            img_set.view_settings.exposure = 0.0
            img_set.view_settings.gamma = 1.0
        vl.material_override = mat

        rendered_ok = False
        if req_eng in ("eevee", "fast", "auto"):
            eid = _configure_eevee_geometry_pass(sc)
            if eid is not None:
                try:
                    bake.render_still_safe(sc, out_p, cooldown=0.0)
                    rendered_ok = True
                except Exception:
                    rendered_ok = False
        if not rendered_ok:
            bake.enable_cycles_gpu(sc, use_denoising=False)
            sc.cycles.samples = max(1, int(samples))
            sc.cycles.use_denoising = False
            sc.cycles.max_bounces = 0
            bake.render_still_safe(sc, out_p, cooldown=0.0)
        return out_p
    finally:
        vl.material_override = prev_override
        sc.camera = prev_cam
        sc.render.engine = prev_eng
        sc.cycles.samples = prev_samples
        sc.cycles.use_denoising = prev_denoise
        sc.cycles.max_bounces = prev_bounces
        sc.render.film_transparent = prev_transp
        img_set.color_mode = prev_cm
        img_set.file_format = prev_fmt
        try:
            sc.display_settings.display_device = prev_dd
            sc.view_settings.view_transform = prev_vt
            sc.view_settings.look = prev_look
            if hasattr(img_set, "color_management"):
                img_set.color_management = prev_img_cm
                img_set.display_settings.display_device = prev_img_dd
                img_set.view_settings.view_transform = prev_img_vt
                img_set.view_settings.look = prev_img_look
                img_set.view_settings.exposure = prev_img_exp
                img_set.view_settings.gamma = prev_img_gam
        except Exception:
            pass
        sc.view_settings.exposure = prev_exp
        sc.view_settings.gamma = prev_gam
        try:
            if mat.name in bpy.data.materials:
                bpy.data.materials.remove(mat)
        except Exception:
            pass


def _compose_normal_4panel_via_venv_or_local(
    ref_normal_path: str,
    model_normal_rgba_path: str,
    normal_metrics: dict[str, Any],
    out_png: str,
    *,
    core_shift_px: tuple[int, int] = (0, 0),
    title: str = "",
    ref_depth_path: str | None = None,
    model_depth_rgba_path: str | None = None,
    depth_metrics: dict[str, Any] | None = None,
    depth_source: str = "integrated_from_nanobanana_normal",
) -> str:
    """Compose the crisp PIL 4/8-panel 3D Asset Normal & Depth Audit strip (delegating to `.venv` when inside Blender)."""
    if Image is not None:
        im = compose_4panel_normal_diff(
            ref_normal_path,
            model_normal_rgba_path,
            normal_metrics,
            core_shift_px=core_shift_px,
            title=title,
            ref_depth_img=ref_depth_path,
            model_depth_rgba=model_depth_rgba_path,
            depth_metrics=depth_metrics,
            depth_source=depth_source,
        )
        os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
        im.save(out_png, format="PNG")
        return os.path.abspath(out_png)

    venv_py = os.path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(venv_py):
        venv_py = os.path.join(REPO_ROOT, ".venv", "bin", "python")
    if os.path.isfile(venv_py):
        metrics_tmp = out_png + ".nrm_metrics.tmp.json"
        try:
            with open(metrics_tmp, "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "metrics": normal_metrics,
                        "shift": [int(core_shift_px[0]), int(core_shift_px[1])],
                        "ref_depth_path": ref_depth_path,
                        "model_depth_rgba_path": model_depth_rgba_path,
                        "depth_metrics": depth_metrics,
                        "depth_source": depth_source,
                    },
                    fh,
                )
            ref_audit_py = os.path.join(THIS_DIR, "ref_audit.py")
            script = (
                "import importlib.util, json, sys; "
                "sp = importlib.util.spec_from_file_location('ref_audit', sys.argv[6]); "
                "ra = importlib.util.module_from_spec(sp); sp.loader.exec_module(ra); "
                "d = json.load(open(sys.argv[3], encoding='utf-8')); "
                "im = ra.compose_4panel_normal_diff("
                "sys.argv[1], sys.argv[2], d['metrics'], core_shift_px=tuple(d['shift']), title=sys.argv[5], "
                "ref_depth_img=d.get('ref_depth_path'), model_depth_rgba=d.get('model_depth_rgba_path'), "
                "depth_metrics=d.get('depth_metrics'), depth_source=d.get('depth_source') or 'integrated_from_nanobanana_normal'); "
                "im.save(sys.argv[4], format='PNG')"
            )
            rc = subprocess.call([venv_py, "-c", script, ref_normal_path, model_normal_rgba_path, metrics_tmp, out_png, title, ref_audit_py])
            if rc == 0 and os.path.isfile(out_png):
                return os.path.abspath(out_png)
        finally:
            if os.path.isfile(metrics_tmp):
                try:
                    os.remove(metrics_tmp)
                except OSError:
                    pass

    arr = compose_4panel_normal_diff(
        ref_normal_path,
        model_normal_rgba_path,
        normal_metrics,
        core_shift_px=core_shift_px,
        title=title,
        ref_depth_img=ref_depth_path,
        model_depth_rgba=model_depth_rgba_path,
        depth_metrics=depth_metrics,
        depth_source=depth_source,
    )
    return _save_png_rgba(arr, out_png)


# ---------------------------------------------------------------------------
# CLI Entrypoint (`vforge verify-ref` & `vforge calibrate-materials`)
# ---------------------------------------------------------------------------

def _compose_4panel_via_venv_or_local(
    ref_path: str,
    model_rgba_path: str,
    metrics: dict[str, Any],
    out_png: str,
    title: str = "",
) -> str:
    """Compose the crisp PIL 4-panel strip, delegating to `.venv` Python when running inside Blender."""
    if Image is not None:
        im = compose_4panel_ref_diff(ref_path, model_rgba_path, metrics, title=title)
        os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
        im.save(out_png, format="PNG")
        return os.path.abspath(out_png)

    venv_py = os.path.join(REPO_ROOT, ".venv", "Scripts", "python.exe")
    if not os.path.isfile(venv_py):
        venv_py = os.path.join(REPO_ROOT, ".venv", "bin", "python")
    if os.path.isfile(venv_py):
        metrics_tmp = out_png + ".metrics.tmp.json"
        try:
            with open(metrics_tmp, "w", encoding="utf-8") as fh:
                json.dump(metrics, fh)
            ref_audit_py = os.path.join(THIS_DIR, "ref_audit.py")
            script = (
                "import importlib.util, json, sys; "
                "sp = importlib.util.spec_from_file_location('ref_audit', sys.argv[6]); "
                "ra = importlib.util.module_from_spec(sp); sp.loader.exec_module(ra); "
                "m = json.load(open(sys.argv[3], encoding='utf-8')); "
                "im = ra.compose_4panel_ref_diff(sys.argv[1], sys.argv[2], m, title=sys.argv[5]); "
                "im.save(sys.argv[4], format='PNG')"
            )
            rc = subprocess.call([venv_py, "-c", script, ref_path, model_rgba_path, metrics_tmp, out_png, title, ref_audit_py])
            if rc == 0 and os.path.isfile(out_png):
                return os.path.abspath(out_png)
        finally:
            if os.path.isfile(metrics_tmp):
                try:
                    os.remove(metrics_tmp)
                except OSError:
                    pass

    arr = compose_4panel_ref_diff(ref_path, model_rgba_path, metrics, title=title)
    return _save_png_rgba(arr, out_png)


def _verify_single_reference_in_scene(
    sc: Any,
    base_targets: list[Any],
    *,
    ref_path: str,
    ref_index: int,
    out_dir: str,
    spec_path: str,
    spec_data: dict[str, Any],
    solve_pose: bool,
    update_spec: bool,
    samples: int,
    res: int,
    geometry_engine: str,
    enable_zone_deltas: bool,
    sheet_suffix: str = "",
) -> dict[str, Any]:
    """Run pose solve / render + normal/depth + semantic per-zone 3D deltas for one reference view."""
    bpy = _require_bpy()
    bake, core = _load_vflib_mods()
    from mathutils import Vector as _V3  # type: ignore

    refs_list = spec_data.get("references") or []
    ref_entry = dict(refs_list[ref_index]) if (0 <= ref_index < len(refs_list)) else {}
    init_pose = dict(ref_entry.get("camera") or {})
    ref_loadout_parts = [str(n) for n in (ref_entry.get("loadout_parts") or [])]
    ref_part_offsets = dict(ref_entry.get("part_offsets") or {})
    spec_kind = str(spec_data.get("kind") or "prop")
    target_len_m = float(spec_data.get("target_length_m") or 0.0)
    ref_length_mm: float | None = (target_len_m * 1000.0) if target_len_m > 1e-4 else None
    if ref_entry.get("loadout_length_m"):
        try:
            ll_m = float(ref_entry["loadout_length_m"])
            if ll_m > 1e-4:
                ref_length_mm = ll_m * 1000.0
        except Exception:
            pass
    ref_role = str(ref_entry.get("suggested_role") or ref_entry.get("view") or "")

    # Snapshot object visibility + locations so `--all-refs` restores cleanly between views
    saved_vis: dict[str, tuple[bool, bool, tuple[float, float, float]]] = {}
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name in sc.objects:
            saved_vis[o.name] = (
                bool(o.hide_render),
                bool(o.hide_viewport),
                (float(o.location.x), float(o.location.y), float(o.location.z)),
            )

    targets = list(base_targets)
    try:
        if ref_loadout_parts:
            lset = set(ref_loadout_parts)
            for o in bpy.data.objects:
                if o.type == "MESH" and o.name in sc.objects:
                    o.hide_render = o.name not in lset
                    o.hide_viewport = o.name not in lset
            for oname, delta in ref_part_offsets.items():
                ob_o = bpy.data.objects.get(str(oname))
                if ob_o is not None and isinstance(delta, (list, tuple)) and len(delta) == 3:
                    ob_o.location = ob_o.location + _V3((float(delta[0]), float(delta[1]), float(delta[2])))
            bpy.context.view_layer.update()
            targets = [o for o in bpy.data.objects if o.type == "MESH" and o.name in lset and o.name in sc.objects] or targets

        sfx = f"_{sheet_suffix}" if sheet_suffix else ""
        model_rgba_png = os.path.join(out_dir, f"verify_ref_model_rgba{sfx}.png")
        pass_eng = "eevee" if geometry_engine in ("fast", "workbench", "eevee") else "cycles"

        if solve_pose:
            res_solve = solve_reference_camera_pose(
                sc,
                targets,
                ref_path,
                init_pose=init_pose,
                samples=min(samples, 16),
                res=res,
                update_spec=update_spec,
                spec_path=spec_path,
                ref_index=ref_index,
                out_best_png=model_rgba_png,
                geometry_engine=geometry_engine,
            )
            pose = res_solve["pose"]
            metrics = res_solve["metrics"]
        else:
            lo, hi = _targets_world_bbox(targets)
            ref_rgba = _load_image_rgba(ref_path)
            rh, rw = ref_rgba.shape[:2]
            aspect = rw / max(rh, 1)
            rx = res if rw >= rh else max(128, int(round(res * aspect)))
            ry = res if rh > rw else max(128, int(round(res / max(aspect, 0.25))))
            pose = {
                "lens_mm": float(init_pose.get("lens_mm", 50.0)),
                "azimuth_deg": float(init_pose.get("azimuth_deg", 30.0)),
                "elevation_deg": float(init_pose.get("elevation_deg", 16.0)),
                "roll_deg": float(init_pose.get("roll_deg", 0.0)),
                "distance_scale": float(init_pose.get("distance_scale", 1.08)),
            }
            if geometry_engine in ("fast", "workbench", "eevee"):
                fast_col = core.fresh_collection("VF_FastVerifyCam_ref")
                try:
                    cam_data = bpy.data.cameras.new("VF_VerifyRefCam")
                    cam = bpy.data.objects.new("VF_VerifyRefCam", cam_data)
                    fast_col.objects.link(cam)
                    _frame_pose_camera(cam, lo, hi, res_x=rx, res_y=ry, **pose)
                    sc.render.resolution_x = rx
                    sc.render.resolution_y = ry
                    render_model_silhouette_fast(sc, cam, model_rgba_png, clay_preview=True)
                    metrics = compute_pixel_verification_metrics(
                        ref_path,
                        model_rgba_png,
                        ref_length_mm=ref_length_mm,
                        ref_role=ref_role,
                    )
                finally:
                    core.clear_collection(fast_col)
                    bpy.data.collections.remove(fast_col)
            else:
                studio_col, studio_world = setup_product_verification_studio(sc, lo, hi, white_bg=True)
                try:
                    cam_data = bpy.data.cameras.new("VF_VerifyRefCam")
                    cam = bpy.data.objects.new("VF_VerifyRefCam", cam_data)
                    studio_col.objects.link(cam)
                    sc.camera = cam
                    _frame_pose_camera(cam, lo, hi, res_x=rx, res_y=ry, **pose)
                    bake.enable_cycles_gpu(sc, use_denoising=True)
                    sc.cycles.samples = samples
                    sc.render.resolution_x = rx
                    sc.render.resolution_y = ry
                    sc.render.film_transparent = True
                    sc.render.image_settings.file_format = "PNG"
                    sc.render.image_settings.color_mode = "RGBA"
                    bake.render_still_safe(sc, model_rgba_png, cooldown=0.0)
                    metrics = compute_pixel_verification_metrics(
                        ref_path,
                        model_rgba_png,
                        ref_length_mm=ref_length_mm,
                        ref_role=ref_role,
                    )
                finally:
                    core.clear_collection(studio_col)
                    bpy.data.collections.remove(studio_col)
                    bpy.data.worlds.remove(studio_world)

        # 3D Asset Normal, Depth & Semantic Per-Zone 3D Delta Verification (v2.7 / v3.0 / v3.1 Non-Silent Fallback)
        ref_nrm_path = find_reference_normal_map(ref_path)
        ref_dep_path, ref_dep_src = find_reference_depth_map(ref_path, allow_integrated=True)
        has_nb3_normal = bool(ref_nrm_path is not None and ref_nrm_path.is_file())
        normal_audit: dict[str, Any] | None = None
        normal_audit_mode = "nb3_normal" if has_nb3_normal else "local_crease_fallback"
        audit_warnings: list[str] = []
        depth_audit: dict[str, Any] | None = None
        semantic_zone_deltas: dict[str, Any] | None = None
        normal_verify_png: str | None = None
        model_normal_png: str | None = None
        model_depth_png: str | None = None
        model_zone_png: str | None = None

        # ALWAYS render camera-space model normal map so NB3 503 NEVER silently skips 3D surface relief checks!
        need_geom_cam = True
        if need_geom_cam:
            lo, hi = _targets_world_bbox(targets)
            nrm_col = core.fresh_collection("VF_NormalVerifyCam_ref")
            try:
                cam_d = bpy.data.cameras.new("VF_NormalVerifyCam")
                cam_n = bpy.data.objects.new("VF_NormalVerifyCam", cam_d)
                nrm_col.objects.link(cam_n)
                ref_rgba_n = _load_image_rgba(ref_path)
                rh_n, rw_n = ref_rgba_n.shape[:2]
                asp_n = rw_n / max(rh_n, 1)
                rx_n = res if rw_n >= rh_n else max(128, int(round(res * asp_n)))
                ry_n = res if rh_n > rw_n else max(128, int(round(res / max(asp_n, 0.25))))
                _frame_pose_camera(cam_n, lo, hi, res_x=rx_n, res_y=ry_n, **pose)
                sc.render.resolution_x = rx_n
                sc.render.resolution_y = ry_n

                c_shift = tuple(metrics.get("core_shift_px") or (0, 0))
                az_v = float(pose.get("azimuth_deg", 0.0)) % 360.0
                f_right = True if (45.0 <= az_v <= 135.0) else (False if (225.0 <= az_v <= 315.0) else None)
                depth_meta: dict[str, Any] = {}
                normal_arrays: dict[str, np.ndarray] | None = None
                depth_arrays: dict[str, np.ndarray] | None = None
                d_ref_for_sheet: str | None = None
                d_mod_for_sheet: str | None = None
                d_src_for_sheet = "integrated_from_nanobanana_normal"

                model_normal_png = os.path.join(out_dir, f"verify_ref_model_normal{sfx}.png")
                render_model_camera_normal_map(sc, cam_n, model_normal_png, samples=4, engine=pass_eng)

                if has_nb3_normal:
                    model_depth_png = os.path.join(out_dir, f"verify_ref_model_depth{sfx}.png")
                    render_model_camera_depth_map(
                        sc, cam_n, model_depth_png, targets=targets, samples=4, engine=pass_eng, out_meta=depth_meta
                    )
                    normal_audit = compute_normal_verification_metrics(
                        str(ref_nrm_path),
                        model_normal_png,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        kind=spec_kind,
                        facing_right=f_right,
                        return_arrays=bool(enable_zone_deltas),
                    )
                    if isinstance(normal_audit, dict) and "_arrays" in normal_audit:
                        normal_arrays = normal_audit.pop("_arrays")

                    if ref_dep_src in ("nanobanana", "local_onnx") and ref_dep_path is not None and ref_dep_path.is_file():
                        depth_audit = compute_depth_verification_metrics(
                            str(ref_dep_path),
                            model_depth_png,
                            core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                            depth_source=ref_dep_src,
                            return_arrays=bool(enable_zone_deltas),
                        )
                        d_ref_for_sheet = str(ref_dep_path)
                        d_mod_for_sheet = model_depth_png
                        d_src_for_sheet = ref_dep_src
                    else:
                        depth_audit = compute_depth_verification_metrics(
                            str(ref_nrm_path),
                            model_normal_png,
                            core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                            depth_source="integrated_from_nanobanana_normal",
                            return_arrays=bool(enable_zone_deltas),
                        )
                        d_ref_for_sheet = str(ref_nrm_path)
                        d_mod_for_sheet = model_normal_png
                        d_src_for_sheet = "integrated_from_nanobanana_normal"
                    if isinstance(depth_audit, dict) and "_arrays" in depth_audit:
                        depth_arrays = depth_audit.pop("_arrays")
                else:
                    normal_audit = compute_local_crease_normal_fallback_metrics(
                        os.path.abspath(ref_path),
                        model_normal_png,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        kind=spec_kind,
                        facing_right=f_right,
                        return_arrays=bool(enable_zone_deltas),
                    )
                    if isinstance(normal_audit, dict) and "_arrays" in normal_audit:
                        normal_arrays = normal_audit.pop("_arrays")
                    if isinstance(normal_audit, dict) and normal_audit.get("warning"):
                        audit_warnings.append(str(normal_audit["warning"]))

                if enable_zone_deltas:
                    if not depth_meta:
                        model_depth_png = os.path.join(out_dir, f"verify_ref_model_depth{sfx}.png")
                        try:
                            render_model_camera_depth_map(
                                sc, cam_n, model_depth_png, targets=targets, samples=2, engine=pass_eng, out_meta=depth_meta
                            )
                        except Exception:
                            pass
                    model_zone_png = os.path.join(out_dir, f"verify_ref_model_zone_id{sfx}.png")
                    try:
                        z_res = render_model_zone_id_map(sc, cam_n, targets, model_zone_png, engine=pass_eng)
                    except Exception:
                        z_res = None
                        model_zone_png = None
                    r_mask_z, r_bbox_z, _ = segment_ref_foreground(ref_path)
                    r_bbox_z = tuple(int(v) for v in r_bbox_z)
                    mod_rgba_z = _load_image_rgba(model_rgba_png)
                    _, m_mask_z = place_tight_bbox_on_canvas(mod_rgba_z, (rw_n, rh_n), r_bbox_z)
                    if int(c_shift[0]) != 0 or int(c_shift[1]) != 0:
                        _, m_mask_z = _shift_canvas_and_mask(
                            np.zeros((rh_n, rw_n, 3), dtype=np.uint8), m_mask_z, int(c_shift[0]), int(c_shift[1])
                        )
                    semantic_zone_deltas = compute_semantic_zone_3d_deltas(
                        r_mask_z,
                        m_mask_z,
                        ref_bbox=r_bbox_z,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        zone_id_rgba=model_zone_png if (z_res and z_res.get("ok")) else None,
                        zone_lookup=(z_res.get("zone_lookup") if isinstance(z_res, dict) else None),
                        normal_arrays=normal_arrays,
                        depth_arrays=depth_arrays,
                        camera_meta=depth_meta or {"scene_scale": _get_scene_scale_safe(sc)},
                        ref_length_mm=ref_length_mm,
                        kind=spec_kind,
                        facing_right=f_right,
                        top_hotspots=(normal_audit.get("top_hotspots") if isinstance(normal_audit, dict) else None),
                    )
                    metrics["semantic_zone_deltas"] = semantic_zone_deltas

                if has_nb3_normal and isinstance(normal_audit, dict):
                    normal_verify_png = os.path.join(out_dir, f"normal_verification{sfx}.png")
                    _compose_normal_4panel_via_venv_or_local(
                        str(ref_nrm_path),
                        model_normal_png,
                        normal_audit,
                        normal_verify_png,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        title=f"3D ASSET NORMAL & DEPTH VERIFICATION — {os.path.basename(ref_path)}",
                        ref_depth_path=d_ref_for_sheet,
                        model_depth_rgba_path=d_mod_for_sheet,
                        depth_metrics=depth_audit,
                        depth_source=d_src_for_sheet,
                    )
                    metrics["normal_audit_mode"] = normal_audit_mode
                    metrics["normal_audit"] = normal_audit
                    metrics["depth_audit"] = depth_audit
                elif isinstance(normal_audit, dict) and model_normal_png:
                    normal_verify_png = os.path.join(out_dir, f"normal_verification{sfx}.png")
                    _compose_local_crease_fallback_via_venv_or_local(
                        os.path.abspath(ref_path),
                        model_normal_png,
                        normal_audit,
                        normal_verify_png,
                        core_shift_px=(int(c_shift[0]), int(c_shift[1])),
                        title=f"3D LOCAL CREASE FALLBACK (NO NB3) — {os.path.basename(ref_path)}",
                    )
                    metrics["normal_audit_mode"] = normal_audit_mode
                    metrics["normal_audit"] = normal_audit
                    if audit_warnings:
                        metrics["warnings"] = list(audit_warnings)
            finally:
                core.clear_collection(nrm_col)
                bpy.data.collections.remove(nrm_col)

        verify_png = os.path.join(out_dir, f"pixel_verification{sfx}.png")
        _compose_4panel_via_venv_or_local(
            os.path.abspath(ref_path),
            model_rgba_png,
            metrics,
            verify_png,
            title=f"REFERENCE VERIFICATION — {os.path.basename(ref_path)}",
        )
        return {
            "ref_index": int(ref_index),
            "ref_path": os.path.abspath(ref_path),
            "geometry_engine": geometry_engine,
            "normal_audit_mode": normal_audit_mode,
            "warnings": audit_warnings,
            "model_rgba_path": os.path.abspath(model_rgba_png),
            "model_normal_path": os.path.abspath(model_normal_png) if model_normal_png else None,
            "model_depth_path": os.path.abspath(model_depth_png) if model_depth_png else None,
            "model_zone_id_path": os.path.abspath(model_zone_png) if model_zone_png else None,
            "pixel_verification_sheet": os.path.abspath(verify_png),
            "normal_verification_sheet": os.path.abspath(normal_verify_png) if normal_verify_png else None,
            "pose": pose,
            "metrics": metrics,
            "normal_audit": normal_audit,
            "depth_audit": depth_audit,
            "semantic_zone_deltas": semantic_zone_deltas,
        }
    finally:
        for oname, (h_ren, h_vp, loc_t) in saved_vis.items():
            ob_r = bpy.data.objects.get(oname)
            if ob_r is not None:
                ob_r.hide_render = h_ren
                ob_r.hide_viewport = h_vp
                ob_r.location = _V3(loc_t)
        bpy.context.view_layer.update()


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        raw = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    else:
        raw = list(argv)

    parser = argparse.ArgumentParser(description="Velum Forge Stage 2.5 Quantitative Reference Verification.")
    parser.add_argument("--script", default="", help="Builder Python script to execute before verifying")
    parser.add_argument("--blend", default="", help="Optional .blend file to open before verifying")
    parser.add_argument("--ref", default="", help="Reference image path (optional when --all-refs is passed)")
    parser.add_argument("--out-dir", default="", help="Output directory for pixel_verification.png & JSON")
    parser.add_argument("--solve-pose", action="store_true", help="Run 2-stage coarse->fine camera pose solver")
    parser.add_argument("--update-spec", action="store_true", help="Persist solved camera pose into asset_spec.json")
    parser.add_argument("--spec", default="", help="Optional asset_spec.json path")
    parser.add_argument("--ref-index", type=int, default=0, help="Reference index inside asset_spec.json")
    parser.add_argument("--samples", type=int, default=16, help="Cycles samples for verification render")
    parser.add_argument("--res", type=int, default=420, help="Long-edge resolution for pose search / render")
    parser.add_argument("--fast", action="store_true", help="Use Workbench silhouette + EEVEE normal/depth/zone-ID (~20x faster than Cycles)")
    parser.add_argument("--geometry-engine", default="cycles", choices=["auto", "fast", "cycles"], help="Geometry render engine ('fast'/'auto' = Workbench+EEVEE; 'cycles' = GPU Cycles)")
    parser.add_argument("--all-refs", action="store_true", help="Verify every reference in asset_spec.json inside one Blender launch")
    parser.add_argument("--zone-deltas", action=argparse.BooleanOptionalAction, default=True, help="Compute semantic per-zone 3D mm/deg deltas (default: True)")
    parser.add_argument("--calibrate-materials", action="store_true", help="Run closed-loop per-region AgX/EEVEE PBR calibration instead of geometry verification")
    parser.add_argument("--lighting", default="auto", choices=["auto", "studio_negative_fill", "daylight_outdoor", "source_blend_actual"], help="Lighting rig mode for --calibrate-materials")
    parser.add_argument("--max-iters", type=int, default=2, help="Max calibration iterations (default: 2)")
    parser.add_argument("--target-de00", type=float, default=2.5, help="Convergence CIEDE2000 threshold (default: 2.5)")
    parser.add_argument("--kind", default="", help="Optional asset category override for calibration lighting rig")
    parser.add_argument("--json", action="store_true", help="Print JSON summary")
    args = parser.parse_args(raw)

    if not args.ref and not args.all_refs:
        print("ERROR: --ref is required unless --all-refs is passed.", file=sys.stderr)
        return 2

    bpy = _require_bpy()
    bake, core = _load_vflib_mods()

    if args.blend and os.path.isfile(args.blend):
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(args.blend))
    elif args.script:
        import runpy

        sp = os.path.abspath(args.script)
        sdir = os.path.dirname(sp)
        if sdir not in sys.path:
            sys.path.insert(0, sdir)
        try:
            runpy.run_path(sp, run_name="__main__")
        except SystemExit as exc:
            if exc.code not in (0, None):
                raise RuntimeError(f"Build script exited with code {exc.code}: {sp}") from exc

    base_dir = (
        os.path.dirname(os.path.abspath(args.script or args.blend))
        if (args.script or args.blend)
        else (os.path.dirname(os.path.abspath(args.ref)) if args.ref else os.getcwd())
    )
    out_dir = os.path.abspath(args.out_dir) if args.out_dir else os.path.join(base_dir, "renders")
    os.makedirs(out_dir, exist_ok=True)

    spec_path = args.spec or os.path.join(base_dir, "asset_spec.json")
    spec_data: dict[str, Any] = {}
    if os.path.isfile(spec_path):
        try:
            spec_data = json.loads(Path(spec_path).read_text(encoding="utf-8-sig"))
        except Exception:
            spec_data = {}

    eff_kind = str(args.kind or spec_data.get("kind") or "prop").strip().lower()
    is_source_actual_calib = bool(args.calibrate_materials) and (
        str(args.lighting).strip().lower() == "source_blend_actual"
        or (str(args.lighting).strip().lower() == "auto" and eff_kind == "retexture")
    )

    if not is_source_actual_calib:
        raw_scale = float(core.get_scene_scale(bpy.context.scene))
        if abs(raw_scale - 1.0) > 1e-3:
            core.scale_scene_uniform(1.0 / raw_scale, scene=bpy.context.scene)

    targets = _select_scene_targets()
    if not targets:
        print("ERROR: No target mesh objects found for reference verification.", file=sys.stderr)
        return 1

    sc = bpy.context.scene

    if args.calibrate_materials:
        refs_list = spec_data.get("references") or []
        idx_r = max(0, min(len(refs_list) - 1, int(args.ref_index))) if refs_list else 0
        ref_entry = dict(refs_list[idx_r]) if refs_list else {}
        ref_p = args.ref or str(ref_entry.get("path") or "")
        if not ref_p or not os.path.isfile(ref_p):
            print("ERROR: --ref is required (or must exist in asset_spec.json) for --calibrate-materials.", file=sys.stderr)
            return 2
        pose = dict(ref_entry.get("camera") or {}) or None
        report = calibrate_materials_closed_loop(
            sc,
            targets,
            ref_p,
            kind=eff_kind,
            lighting_mode=str(args.lighting),
            pose=pose,
            samples=int(args.samples),
            res=int(args.res),
            max_iters=int(args.max_iters),
            target_de00=float(args.target_de00),
            apply_to_scene=False,
            out_dir=out_dir,
        )
        if args.json:
            print(json.dumps(report, indent=2), flush=True)
        else:
            print(f"@@CALIBRATE_MATERIALS@@ {json.dumps(report)}", flush=True)
        return 0

    eff_geom_engine = "fast" if args.fast else ("fast" if args.geometry_engine == "auto" else str(args.geometry_engine))

    ref_jobs: list[tuple[int, str, str]] = []
    if args.all_refs:
        spec_refs = spec_data.get("references") or []
        for idx_r, r_item in enumerate(spec_refs):
            rp_s = str(r_item.get("path") or "")
            if rp_s and os.path.isfile(rp_s):
                ref_jobs.append((idx_r, rp_s, "" if len(ref_jobs) == 0 else f"ref{idx_r:02d}"))
        if not ref_jobs and args.ref and os.path.isfile(args.ref):
            ref_jobs.append((int(args.ref_index), args.ref, ""))
    else:
        ref_jobs.append((int(args.ref_index), args.ref, ""))

    if not ref_jobs:
        print("ERROR: No valid reference image(s) found for verification.", file=sys.stderr)
        return 2

    per_ref_reports: list[dict[str, Any]] = []
    for idx_r, rp_s, sfx in ref_jobs:
        rep_one = _verify_single_reference_in_scene(
            sc,
            targets,
            ref_path=rp_s,
            ref_index=idx_r,
            out_dir=out_dir,
            spec_path=spec_path,
            spec_data=spec_data,
            solve_pose=bool(args.solve_pose),
            update_spec=bool(args.update_spec),
            samples=int(args.samples),
            res=int(args.res),
            geometry_engine=eff_geom_engine,
            enable_zone_deltas=bool(args.zone_deltas),
            sheet_suffix=sfx,
        )
        per_ref_reports.append(rep_one)

    report = dict(per_ref_reports[0])
    if len(per_ref_reports) > 1 or args.all_refs:
        report["all_refs"] = True
        report["per_ref_reports"] = per_ref_reports
    rep_path = os.path.join(out_dir, "ref_verify_report.json")
    Path(rep_path).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")

    if args.json:
        print(json.dumps(report, indent=2), flush=True)
    else:
        print(f"@@VERIFY_REF@@ {json.dumps(report)}", flush=True)
    return 0


# ---------------------------------------------------------------------------
# Modular `_ref_audit` Sub-Package Loader (Dual-Mode + Topological Reload)
# ---------------------------------------------------------------------------

_SUBMOD_NAMES = ("fast_zone_audit", "pbr_calibration")

try:
    _IS_RELOAD = bool(_FACADE_INITIALIZED)  # type: ignore[name-defined]
except NameError:
    _IS_RELOAD = False


def _load_ref_audit_subpkg():
    if __package__:
        subpkg_name = f"{__package__}._ref_audit"
        pkg = importlib.import_module("._ref_audit", package=__package__)
        return subpkg_name, pkg
    subpkg_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ref_audit")
    init_py = os.path.join(subpkg_dir, "__init__.py")
    subpkg_name = "_vf_standalone__ref_audit"
    pkg = sys.modules.get(subpkg_name)
    if pkg is None:
        spec = importlib.util.spec_from_file_location(
            subpkg_name, init_py, submodule_search_locations=[subpkg_dir]
        )
        assert spec is not None and spec.loader is not None
        pkg = importlib.util.module_from_spec(spec)
        sys.modules[subpkg_name] = pkg
        spec.loader.exec_module(pkg)
    return subpkg_name, pkg


_EXPORT_MAP = {
    "fast_zone_audit": ('_resolve_eevee_engine_id', '_configure_eevee_geometry_pass', '_load_quadflow_zones', '_get_scene_scale_safe', 'render_model_silhouette_fast', 'render_object_alpha_mask', 'render_model_zone_id_map', '_fast_silhouette_pose_score', 'compute_semantic_zone_3d_deltas', '_sobel_xy_and_nms', 'compute_local_crease_normal_fallback_metrics', 'compose_local_crease_normal_fallback_sheet', '_compose_local_crease_fallback_via_venv_or_local'),
    "pbr_calibration": ('_srgb_to_linear_np', '_linear_to_srgb_np', 'rgb_srgb_to_lab', 'ciede2000', '_rgb01_to_hex', 'RegionPBRTarget', 'LightingRigProfile', '_estimate_coarse_key_light_dir', 'extract_region_pbr_targets', '_setup_daylight_calibration_world', '_render_slot_id_fallback_map', '_map_zones_to_materials', '_detect_viewport_studio_hdri_path', '_compute_agx_step_multiplier', '_compute_secant_step_multiplier', '_snapshot_material_state', '_restore_material_state', 'calibrate_materials_closed_loop'),
}

_SUBPKG_NAME, _SUBPKG = _load_ref_audit_subpkg()
_LOADED_SUBMODS = {}
_ns = globals()
for _sm in _SUBMOD_NAMES:
    _full = f"{_SUBPKG_NAME}.{_sm}"
    if _IS_RELOAD and _full in sys.modules:
        _mod = importlib.reload(sys.modules[_full])
    else:
        _mod = importlib.import_module(f".{_sm}", package=_SUBPKG_NAME)
    _mod._bind_host(_ns)
    _LOADED_SUBMODS[_sm] = _mod
    for _sym in _EXPORT_MAP[_sm]:
        _ns[_sym] = getattr(_mod, _sym)

_FACADE_INITIALIZED = True


__all__ = [
    "LightingRigProfile",
    "RegionPBRTarget",
    "build_4panel_arrays",
    "calibrate_materials_closed_loop",
    "ciede2000",
    "compose_4panel_normal_diff",
    "compose_4panel_ref_diff",
    "compose_clean_photo_comparison",
    "compose_local_crease_normal_fallback_sheet",
    "compute_depth_verification_metrics",
    "compute_local_crease_normal_fallback_metrics",
    "compute_normal_verification_metrics",
    "compute_pixel_verification_metrics",
    "compute_semantic_zone_3d_deltas",
    "extract_region_pbr_targets",
    "find_reference_depth_map",
    "find_reference_normal_map",
    "main",
    "place_tight_bbox_on_canvas",
    "render_material_vs_ref_swatch",
    "render_model_camera_depth_map",
    "render_model_camera_normal_map",
    "render_model_silhouette_fast",
    "render_model_zone_id_map",
    "render_object_alpha_mask",
    "render_paired_crop_audit",
    "rgb_srgb_to_lab",
    "segment_ref_foreground",
    "setup_product_verification_studio",
    "solve_reference_camera_pose",
]


if __name__ == "__main__":
    raise SystemExit(main())
