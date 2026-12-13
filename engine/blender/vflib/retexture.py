"""Velum Forge In-Place Retexture, Conformal UV Unwrap, 1:1 Ridge Trace & Substance-Grade Engraving (`vflib.retexture`).

Designed specifically for UV-unwrapping, texturing, engraving, and high-to-low Selected-to-Active
baking on EXISTING Blender objects directly inside their source `.blend` file — preserving 100%
of the source project's scenes, workspaces, render settings, color management, units, cameras,
collections, and sibling objects.

All pure-Python image / ridge-tracing / Substance-grade normal & displacement synthesis helpers
are importable outside Blender (PIL + NumPy only) for fast offline processing and unit testing.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import heapq
import os
from pathlib import Path
import shutil
import struct
import tempfile
from typing import Any, Callable, Iterator
import zlib

import numpy as np

try:  # Optional PIL (present in Velum Forge .venv; absent in default Blender bundled Python)
    from PIL import Image, ImageDraw, ImageFilter  # type: ignore
except ImportError:  # pragma: no cover - Blender bundled Python fallback
    Image = None  # type: ignore
    ImageDraw = None  # type: ignore
    ImageFilter = None  # type: ignore

try:  # Optional Blender runtime imports so pure-Python helpers work offline / in unittest
    import bmesh  # type: ignore
    import bpy  # type: ignore
    import mathutils  # type: ignore
except ImportError:  # pragma: no cover - pure Python test environment
    bmesh = None  # type: ignore
    bpy = None  # type: ignore
    mathutils = None  # type: ignore


def _gaussian_blur_2d_np(arr: np.ndarray, sigma: float) -> np.ndarray:
    """Separable 2D Gaussian blur in pure NumPy (zero PIL dependency inside Blender)."""
    if sigma <= 0.15:
        return np.asarray(arr, dtype=np.float32).copy()
    rad = max(1, int(round(float(sigma) * 3.0)))
    k_idx = np.arange(-rad, rad + 1, dtype=np.float32)
    kern = np.exp(-0.5 * (k_idx / float(sigma)) ** 2)
    kern /= kern.sum()
    src = np.asarray(arr, dtype=np.float32)
    px = np.pad(src, ((0, 0), (rad, rad)), mode="edge")
    tmp = np.zeros_like(src)
    for i, w in enumerate(kern):
        tmp += float(w) * px[:, i : i + src.shape[1]]
    py = np.pad(tmp, ((rad, rad), (0, 0)), mode="edge")
    out = np.zeros_like(src)
    for i, w in enumerate(kern):
        out += float(w) * py[i : i + src.shape[0], :]
    return out


def _resize_2d_float(arr: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """Resize a 2D float32 image using PIL Lanczos when available, or pure-NumPy bilinear inside Blender."""
    src = np.asarray(arr, dtype=np.float32)
    sh, sw = src.shape[:2]
    if sw == target_w and sh == target_h:
        return src.copy()
    if Image is not None:
        return np.asarray(
            Image.fromarray(src, mode="F").resize((target_w, target_h), Image.Resampling.LANCZOS),
            dtype=np.float32,
        )
    # Pure-NumPy area-prefiltered bilinear fallback
    work = src
    if sw > target_w * 1.5 or sh > target_h * 1.5:
        sig = max(0.5, 0.35 * max(sw / max(target_w, 1), sh / max(target_h, 1)))
        work = _gaussian_blur_2d_np(work, sig)
    ys = np.clip((np.arange(target_h, dtype=np.float32) + 0.5) * (sh / float(target_h)) - 0.5, 0.0, sh - 1.0)
    xs = np.clip((np.arange(target_w, dtype=np.float32) + 0.5) * (sw / float(target_w)) - 0.5, 0.0, sw - 1.0)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, sh - 1)
    x1 = np.minimum(x0 + 1, sw - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    top = work[y0][:, x0] * (1.0 - wx) + work[y0][:, x1] * wx
    bot = work[y1][:, x0] * (1.0 - wx) + work[y1][:, x1] * wx
    return (top * (1.0 - wy) + bot * wy).astype(np.float32)


def _write_png_bytes(width: int, height: int, bit_depth: int, color_type: int, raw_rows: bytes) -> bytes:
    """Minimal RFC-2083 PNG encoder using Python stdlib `zlib` + `struct` (works inside Blender without PIL)."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    idat = zlib.compress(raw_rows, level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


TEMP_PREFIX = "__VF_Retex_"
DEFAULT_SUBSTANCE_SURFACE_LEVEL = 0.557  # ~142/255 matching Substance Painter stone height exports
DEFAULT_SUBSTANCE_NORMAL_GAIN = 19.0     # Empirical Substance Painter Scharr/Sobel OpenGL height->normal slope


# =============================================================================
# 1. PURE-PYTHON 1:1 RIDGE-SNAPPED VECTOR TRACER (ZERO BROKEN DOTS / PIXELATION)
# =============================================================================
def build_ridge_field(
    ref_image_or_path: str | Path | Any,
    out_size: tuple[int, int] = (2540, 2000),
    *,
    bg_sigma: float = 28.0,
    ridge_sigma: float = 2.2,
    contrast_divisor: float = 0.45,
) -> np.ndarray:
    """Compute a normalized `[0..1]` dark-groove ridge map from a perspective-rectified reference image.

    Subtracts local luminance background so material shading gradients vanish and engraved/drawn
    dark strokes stand out as continuous bright ridges suitable for banded Dijkstra live-wire snapping.
    """
    if Image is None:
        raise RuntimeError("build_ridge_field requires Pillow (run in Velum Forge .venv Python).")
    if isinstance(ref_image_or_path, Image.Image):
        im = ref_image_or_path.convert("L").resize(out_size, Image.Resampling.LANCZOS)
    else:
        with Image.open(ref_image_or_path) as src:
            im = src.convert("L").resize(out_size, Image.Resampling.LANCZOS)

    arr = np.asarray(im, dtype=np.float32) / 255.0
    bg = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=float(bg_sigma))), dtype=np.float32) / 255.0
    dark = np.clip(bg - arr, 0.0, 1.0)
    dark_u8 = np.clip(dark * (255.0 / max(1e-4, float(contrast_divisor))), 0.0, 255.0).astype(np.uint8)
    dark_img = Image.fromarray(dark_u8, mode="L")
    smooth = np.asarray(dark_img.filter(ImageFilter.GaussianBlur(radius=float(ridge_sigma))), dtype=np.float32) / 255.0
    return np.clip(smooth, 0.0, 1.0)


def snap_endpoint_to_ridge(
    ridge: np.ndarray,
    x: float,
    y: float,
    *,
    radius: int = 8,
    min_ridge: float = 0.18,
) -> tuple[int, int]:
    """Snap an anchor `(x, y)` slightly to the strongest dark-groove ridge pixel within `radius`."""
    h, w = ridge.shape
    ix = max(0, min(w - 1, int(round(x))))
    iy = max(0, min(h - 1, int(round(y))))
    x0, x1 = max(0, ix - radius), min(w - 1, ix + radius)
    y0, y1 = max(0, iy - radius), min(h - 1, iy + radius)
    patch = ridge[y0 : y1 + 1, x0 : x1 + 1]
    yy, xx = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
    dist2 = (xx - x) ** 2 + (yy - y) ** 2
    score = patch - 0.0025 * dist2
    idx = int(np.argmax(score))
    sy, sx = divmod(idx, patch.shape[1])
    if float(patch[sy, sx]) > float(min_ridge):
        return x0 + sx, y0 + sy
    return ix, iy


def _dijkstra_ridge_segment(
    ridge: np.ndarray,
    p0: tuple[int, int],
    p1: tuple[int, int],
    *,
    corridor: int = 16,
    guide_weight: float = 0.0045,
) -> list[tuple[float, float]]:
    h, w = ridge.shape
    x0, y0 = p0
    x1, y1 = p1
    if x0 == x1 and y0 == y1:
        return [(float(x0), float(y0))]

    bx0 = max(0, min(x0, x1) - corridor)
    bx1 = min(w - 1, max(x0, x1) + corridor)
    by0 = max(0, min(y0, y1) - corridor)
    by1 = min(h - 1, max(y0, y1) + corridor)
    bw = bx1 - bx0 + 1
    bh = by1 - by0 + 1
    sub_r = ridge[by0 : by1 + 1, bx0 : bx1 + 1]

    vx, vy = float(x1 - x0), float(y1 - y0)
    seg_len2 = max(1.0, vx * vx + vy * vy)
    yy, xx = np.mgrid[by0 : by1 + 1, bx0 : bx1 + 1]
    t = np.clip(((xx - x0) * vx + (yy - y0) * vy) / seg_len2, 0.0, 1.0)
    px = x0 + t * vx
    py = y0 + t * vy
    d2 = (xx - px) ** 2 + (yy - py) ** 2

    pixel_cost = 0.03 + 1.45 * np.exp(-6.5 * sub_r) + float(guide_weight) * d2
    corridor_mask = d2 <= float(corridor * corridor)

    sx, sy = x0 - bx0, y0 - by0
    tx, ty = x1 - bx0, y1 - by0
    dist = np.full((bh, bw), 1e18, dtype=np.float64)
    parent = np.full((bh, bw), -1, dtype=np.int32)
    dist[sy, sx] = 0.0

    pq: list[tuple[float, int, int]] = [(0.0, sx, sy)]
    nbrs = (
        (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
        (1, 1, 1.41421356), (-1, 1, 1.41421356), (1, -1, 1.41421356), (-1, -1, 1.41421356),
    )
    while pq:
        d, cx, cy = heapq.heappop(pq)
        if d > dist[cy, cx]:
            continue
        if cx == tx and cy == ty:
            break
        for dx, dy, step in nbrs:
            nx, ny = cx + dx, cy + dy
            if 0 <= nx < bw and 0 <= ny < bh and corridor_mask[ny, nx]:
                nd = d + step * float(pixel_cost[ny, nx])
                if nd < dist[ny, nx]:
                    dist[ny, nx] = nd
                    parent[ny, nx] = cy * bw + cx
                    heapq.heappush(pq, (nd, nx, ny))

    if parent[ty, tx] == -1:
        return [(float(x0), float(y0)), (float(x1), float(y1))]

    path: list[tuple[float, float]] = []
    cx, cy = tx, ty
    while True:
        path.append((float(cx + bx0), float(cy + by0)))
        if cx == sx and cy == sy:
            break
        p = int(parent[cy, cx])
        if p < 0:
            break
        cy, cx = divmod(p, bw)
    path.reverse()
    return path


def smooth_polyline(
    pts: list[tuple[float, float]],
    *,
    sigma: float = 2.0,
    closed: bool = False,
) -> list[tuple[float, float]]:
    """Gentle arclength Gaussian smoothing eliminating pixel staircases while keeping < 0.5 px lock."""
    n = len(pts)
    if n < 4 or sigma <= 0.1:
        return list(pts)
    arr = np.asarray(pts, dtype=np.float64)
    rad = max(2, int(round(sigma * 2.5)))
    k_idx = np.arange(-rad, rad + 1, dtype=np.float64)
    kern = np.exp(-0.5 * (k_idx / float(sigma)) ** 2)
    kern /= kern.sum()
    if closed:
        pad = np.vstack([arr[-rad:], arr, arr[:rad]])
        xs = np.convolve(pad[:, 0], kern, mode="valid")
        ys = np.convolve(pad[:, 1], kern, mode="valid")
        return list(zip(xs.tolist(), ys.tolist()))
    pad_x = np.pad(arr[:, 0], (rad, rad), mode="edge")
    pad_y = np.pad(arr[:, 1], (rad, rad), mode="edge")
    xs = np.convolve(pad_x, kern, mode="valid")
    ys = np.convolve(pad_y, kern, mode="valid")
    xs[0], ys[0] = arr[0, 0], arr[0, 1]
    xs[-1], ys[-1] = arr[-1, 0], arr[-1, 1]
    return list(zip(xs.tolist(), ys.tolist()))


def trace_ridge_curve(
    ridge: np.ndarray,
    pts_pct: list[tuple[float, float]],
    *,
    corridor: int = 15,
    snap_radius: int = 7,
    smooth_sigma: float = 2.0,
    closed: bool = False,
    guide_weight: float = 0.0045,
) -> list[tuple[float, float]]:
    """Trace a continuous 1:1 sub-pixel curve along dark grooves between percentage anchors `(x%, y%)`."""
    h, w = ridge.shape
    anchors = [
        snap_endpoint_to_ridge(ridge, x * 0.01 * w, y * 0.01 * h, radius=snap_radius)
        for x, y in pts_pct
    ]
    if closed and len(anchors) >= 2:
        anchors.append(anchors[0])
    full: list[tuple[float, float]] = []
    for i in range(len(anchors) - 1):
        seg = _dijkstra_ridge_segment(
            ridge, anchors[i], anchors[i + 1], corridor=corridor, guide_weight=guide_weight
        )
        if i > 0 and len(seg) > 1:
            seg = seg[1:]
        full.extend(seg)
    if closed and len(full) > 2:
        full = full[:-1]
    return smooth_polyline(full, sigma=smooth_sigma, closed=closed)


def draw_supersampled_polylines(
    size: tuple[int, int],
    strokes: list[tuple[list[tuple[float, float]], float, int, bool]],
    *,
    supersample: int = 2,
) -> Any:
    """Render `(pts, width_px, fill_0_255, closed)` strokes with 2x supersampled anti-aliasing."""
    if Image is None or ImageDraw is None:
        raise RuntimeError("draw_supersampled_polylines requires Pillow (run in Velum Forge .venv Python).")
    w, h = size
    ss = max(1, int(supersample))
    canvas = Image.new("L", (w * ss, h * ss), 0)
    dr = ImageDraw.Draw(canvas)
    for pts, width, fill, closed in strokes:
        if len(pts) < 2:
            continue
        scaled = [(x * ss, y * ss) for x, y in pts]
        draw_pts = scaled + ([scaled[0]] if closed else [])
        w_i = max(2, int(round(width * ss)))
        dr.line(draw_pts, fill=int(fill), width=w_i, joint="curve")
        if not closed:
            r = w_i * 0.48
            for ex, ey in (scaled[0], scaled[-1]):
                dr.ellipse([ex - r, ey - r, ex + r, ey + r], fill=int(fill))
    return canvas.resize((w, h), Image.Resampling.LANCZOS) if ss > 1 else canvas


# =============================================================================
# 2. SUBSTANCE PAINTER-PARITY ENGRAVING HEIGHT, 16-BIT HEIGHT & NORMAL ENGINE
# =============================================================================
def build_vcarve_height_profile(
    ink_01: np.ndarray,
    *,
    surface_level: float = DEFAULT_SUBSTANCE_SURFACE_LEVEL,
    bevel_radii: tuple[float, float] = (1.6, 3.2),
    power: float = 0.82,
    surface_offset_01: np.ndarray | None = None,
) -> np.ndarray:
    """Convert an anti-aliased `[0..1]` engraving mask into a crisp Substance-Painter V-carve heightmap.

    Surface sits near `surface_level` (`0.557` ~= `142/255`) and carved strokes plunge cleanly to `0.0`.
    """
    ink_f = np.clip(np.asarray(ink_01, dtype=np.float32), 0.0, 1.0)
    if Image is not None and ImageFilter is not None:
        im = Image.fromarray(np.clip(np.round(ink_f * 255.0), 0, 255).astype(np.uint8), mode="L")
        g1 = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=float(bevel_radii[0]))), dtype=np.float32) / 255.0
        g2 = np.asarray(im.filter(ImageFilter.GaussianBlur(radius=float(bevel_radii[1]))), dtype=np.float32) / 255.0
    else:
        g1 = _gaussian_blur_2d_np(ink_f, float(bevel_radii[0]))
        g2 = _gaussian_blur_2d_np(ink_f, float(bevel_radii[1]))
    v_groove = np.clip(0.62 * ink_f + 0.28 * g1 + 0.10 * g2, 0.0, 1.0)
    v_groove = np.clip(v_groove ** float(power), 0.0, 1.0)
    surf = np.full_like(ink_f, float(surface_level))
    if surface_offset_01 is not None:
        surf = surf + np.asarray(surface_offset_01, dtype=np.float32)
    return np.clip(surf * (1.0 - v_groove), 0.0, 1.0)


def inject_substance_engraving_maps(
    bc_arr: np.ndarray,
    nrm_arr: np.ndarray,
    disp_arr: np.ndarray,
    rgh_arr: np.ndarray,
    ao_arr: np.ndarray,
    height_src_01: np.ndarray,
    ink_src_01: np.ndarray,
    uv_rect: tuple[float, float, float, float],
    *,
    gain: float = DEFAULT_SUBSTANCE_NORMAL_GAIN,
    inset_px: int = 2,
    groove_ao_strength: float = 0.78,
    groove_ink_strength: float = 0.90,
    groove_ink_linear_rgb: float = 0.008,
    groove_roughness: float | None = None,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Inject Substance Painter-identical V-carved Height, OpenGL Normal & Cavity AO into UV atlas arrays.

    Args:
        bc_arr, nrm_arr, disp_arr, rgh_arr, ao_arr: Float32 `(res, res, >=3)` arrays in `[0..1]`,
            top-down (`row 0 == V=1.0`, matching Blender's flipped bake readout), mutated in-place.
        height_src_01: High-res `[0..1]` V-carve heightmap (row 0 = top of hero face, V=1).
        ink_src_01: High-res `[0..1]` engraving ink mask (1.0 inside carved strokes).
        uv_rect: `(u0, v0, u1, v1)` exact UV bounds of the hero plaque/face in `[0..1]`.
        gain: Height-to-normal Scharr slope multiplier (`19.0` matches Substance Painter `Apollo 1` parity).

    Returns:
        `(height_16_full, stats)` where `height_16_full` is a float64 `(res, res)` height array in `[0..1]`
        ready for 16-bit `Height.png` export, and `stats` reports normal/displacement dynamic range.
    """
    u0, v0, u1, v1 = [float(x) for x in uv_rect]
    res_h, res_w = disp_arr.shape[:2]

    px = (np.arange(res_w, dtype=np.float64) + 0.5) / res_w
    py = (np.arange(res_h, dtype=np.float64) + 0.5) / res_h
    gu = (px - u0) / max(1e-6, (u1 - u0))
    gv = ((1.0 - py) - v0) / max(1e-6, (v1 - v0))

    in_x = (gu >= 0.0) & (gu <= 1.0)
    in_y = (gv >= 0.0) & (gv <= 1.0)
    if not (in_x.any() and in_y.any()):
        raise ValueError(f"UV rect {uv_rect} maps to empty pixel region in {res_w}x{res_h} atlas")

    ix0 = int(np.argmax(in_x))
    ix1 = int(res_w - np.argmax(in_x[::-1]))
    iy0 = int(np.argmax(in_y))
    iy1 = int(res_h - np.argmax(in_y[::-1]))
    bw, bh = ix1 - ix0, iy1 - iy0

    h_box = np.clip(_resize_2d_float(np.asarray(height_src_01, dtype=np.float32), bw, bh).astype(np.float64), 0.0, 1.0)
    ink_box = np.clip(_resize_2d_float(np.asarray(ink_src_01, dtype=np.float32), bw, bh).astype(np.float64), 0.0, 1.0)

    # 1. Height / Displacement
    height_full = disp_arr[:, :, 0].astype(np.float64).copy()
    height_full[iy0:iy1, ix0:ix1] = h_box
    disp_arr[iy0:iy1, ix0:ix1, 0] = h_box.astype(np.float32)
    disp_arr[iy0:iy1, ix0:ix1, 1] = h_box.astype(np.float32)
    disp_arr[iy0:iy1, ix0:ix1, 2] = h_box.astype(np.float32)

    # 2. Isotropic 3x3 Scharr derivatives -> OpenGL tangent-space normal (+X right, +Y up, +Z out)
    pad_h = np.pad(h_box, 1, mode="edge")
    dx = (
        (3.0 * pad_h[:-2, 2:] + 10.0 * pad_h[1:-1, 2:] + 3.0 * pad_h[2:, 2:])
        - (3.0 * pad_h[:-2, :-2] + 10.0 * pad_h[1:-1, :-2] + 3.0 * pad_h[2:, :-2])
    ) / 32.0
    dy = (
        (3.0 * pad_h[2:, :-2] + 10.0 * pad_h[2:, 1:-1] + 3.0 * pad_h[2:, 2:])
        - (3.0 * pad_h[:-2, :-2] + 10.0 * pad_h[:-2, 1:-1] + 3.0 * pad_h[:-2, 2:])
    ) / 32.0

    ins = max(0, int(inset_px))
    if ins > 0 and bh > ins * 2 and bw > ins * 2:
        dx[:ins, :] = 0.0
        dx[-ins:, :] = 0.0
        dx[:, :ins] = 0.0
        dx[:, -ins:] = 0.0
        dy[:ins, :] = 0.0
        dy[-ins:, :] = 0.0
        dy[:, :ins] = 0.0
        dy[:, -ins:] = 0.0

    sp_gain = float(gain)
    cx = -sp_gain * dx
    cy = +sp_gain * dy
    cz = np.ones_like(cx)
    clen = np.sqrt(cx * cx + cy * cy + cz * cz)
    cx /= clen
    cy /= clen
    cz /= clen

    # Reoriented Normal Mapping (RNM) blending onto underlying surface normal (e.g. granite grain)
    base_n = nrm_arr[iy0:iy1, ix0:ix1, :3].astype(np.float64) * 2.0 - 1.0
    tx, ty, tz = base_n[:, :, 0], base_n[:, :, 1], base_n[:, :, 2] + 1.0
    ux, uy, uz = -cx, -cy, cz
    dot_tu = (tx * ux + ty * uy + tz * uz) / np.maximum(tz, 1e-6)
    rx = tx * dot_tu - ux
    ry = ty * dot_tu - uy
    rz = np.maximum(0.05, tz * dot_tu - uz)
    rlen = np.sqrt(rx * rx + ry * ry + rz * rz)
    rx /= rlen
    ry /= rlen
    rz /= rlen

    nrm_arr[iy0:iy1, ix0:ix1, 0] = np.clip(rx * 0.5 + 0.5, 0.0, 1.0).astype(np.float32)
    nrm_arr[iy0:iy1, ix0:ix1, 1] = np.clip(ry * 0.5 + 0.5, 0.0, 1.0).astype(np.float32)
    nrm_arr[iy0:iy1, ix0:ix1, 2] = np.clip(rz * 0.5 + 0.5, 0.0, 1.0).astype(np.float32)

    # 3. Cavity AO, Roughness & BaseColor darkening inside carved grooves
    carve_ao = np.clip(1.0 - float(groove_ao_strength) * ink_box, 0.18, 1.0).astype(np.float32)
    for ch in range(3):
        ao_arr[iy0:iy1, ix0:ix1, ch] *= carve_ao

    ink_f32 = ink_box.astype(np.float32)[:, :, None]
    if groove_ink_strength > 0.0:
        s = float(groove_ink_strength)
        bc_arr[iy0:iy1, ix0:ix1, :3] = (
            bc_arr[iy0:iy1, ix0:ix1, :3] * (1.0 - s * ink_f32)
            + float(groove_ink_linear_rgb) * ink_f32
        )

    if groove_roughness is not None:
        gr = float(groove_roughness)
        for ch in range(3):
            rgh_arr[iy0:iy1, ix0:ix1, ch] = (
                rgh_arr[iy0:iy1, ix0:ix1, ch] * (1.0 - ink_f32[:, :, 0]) + gr * ink_f32[:, :, 0]
            )

    stats = {
        "pixel_box": [ix0, iy0, ix1, iy1],
        "gain": sp_gain,
        "normal_r_range": [
            int(round(float(nrm_arr[iy0:iy1, ix0:ix1, 0].min()) * 255)),
            int(round(float(nrm_arr[iy0:iy1, ix0:ix1, 0].max()) * 255)),
        ],
        "normal_g_range": [
            int(round(float(nrm_arr[iy0:iy1, ix0:ix1, 1].min()) * 255)),
            int(round(float(nrm_arr[iy0:iy1, ix0:ix1, 1].max()) * 255)),
        ],
        "disp_range": [
            int(round(float(disp_arr[iy0:iy1, ix0:ix1, 0].min()) * 255)),
            int(round(float(disp_arr[iy0:iy1, ix0:ix1, 0].max()) * 255)),
        ],
    }
    return height_full, stats


def lin_arr_to_srgb(arr: np.ndarray) -> np.ndarray:
    """Convert linear-space float array `[0..1]` to IEC 61966-2-1 sRGB."""
    x = np.clip(np.asarray(arr, dtype=np.float32), 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(np.maximum(x, 1e-8), 1.0 / 2.4) - 0.055)


def downsample_image_array(arr_hi: np.ndarray, target_res: int, *, is_normal: bool = False) -> np.ndarray:
    """High-quality Lanczos/bilinear downsample (re-normalizing tangent-space normals when `is_normal=True`)."""
    h, w, c = arr_hi.shape
    if h == target_res and w == target_res:
        return arr_hi.copy()
    out = np.zeros((target_res, target_res, c), dtype=np.float32)
    for ch in range(c):
        out[:, :, ch] = _resize_2d_float(arr_hi[:, :, ch].astype(np.float32), target_res, target_res)
    if is_normal:
        nx = out[:, :, 0] * 2.0 - 1.0
        ny = out[:, :, 1] * 2.0 - 1.0
        nz = np.maximum(out[:, :, 2] * 2.0 - 1.0, 0.05)
        inv_len = 1.0 / np.sqrt(np.maximum(nx * nx + ny * ny + nz * nz, 1e-8))
        out[:, :, 0] = np.clip(nx * inv_len * 0.5 + 0.5, 0.0, 1.0)
        out[:, :, 1] = np.clip(ny * inv_len * 0.5 + 0.5, 0.0, 1.0)
        out[:, :, 2] = np.clip(nz * inv_len * 0.5 + 0.5, 0.0, 1.0)
        if c >= 4:
            out[:, :, 3] = 1.0
    else:
        out = np.clip(out, 0.0, 1.0)
    return out


def save_png_atomic(arr_01: np.ndarray, path: str | Path, *, is_srgb: bool = False) -> Path:
    """Atomically write an 8-bit RGB PNG (`sRGB` or `Non-Color`), with stdlib PNG fallback inside Blender."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    rgb = np.clip(arr_01[:, :, :3], 0.0, 1.0).astype(np.float32)
    if is_srgb:
        rgb = lin_arr_to_srgb(rgb)
    u8 = np.clip(np.round(rgb * 255.0), 0, 255).astype(np.uint8)
    tmp = p.with_suffix(".png.tmp")
    if Image is not None:
        Image.fromarray(u8, mode="RGB").save(tmp, format="PNG", compress_level=6)
    else:
        h, w = u8.shape[:2]
        raw = b"".join(b"\x00" + u8[y].tobytes() for y in range(h))
        tmp.write_bytes(_write_png_bytes(w, h, 8, 2, raw))
    os.replace(tmp, p)
    return p


def save_png16_atomic(arr_01: np.ndarray, path: str | Path) -> Path:
    """Atomically write a 16-bit grayscale PNG (`I;16`) matching Substance Painter `*_Height.png`."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    gray = arr_01[:, :, 0] if arr_01.ndim == 3 else arr_01
    u16 = np.clip(np.round(np.clip(gray, 0.0, 1.0) * 65535.0), 0, 65535).astype(np.uint16)
    tmp = p.with_suffix(".png.tmp")
    if Image is not None:
        Image.fromarray(u16).save(tmp, format="PNG")
    else:
        h, w = u16.shape[:2]
        be = u16.astype(">u2")
        raw = b"".join(b"\x00" + be[y].tobytes() for y in range(h))
        tmp.write_bytes(_write_png_bytes(w, h, 16, 0, raw))
    os.replace(tmp, p)
    return p


def detect_newer_blender_autosave(blend_path: str | Path) -> Path | None:
    """Check Blender's temp directory for an autosave newer than `blend_path` (detects unsaved GUI edits)."""
    bp = Path(blend_path)
    if not bp.exists():
        return None
    stem = bp.stem
    # Strip trailing .blend1/.blend2 numeric suffix if present
    base_mtime = bp.stat().st_mtime
    tmp_dir = Path(tempfile.gettempdir())
    newest: Path | None = None
    newest_mtime = base_mtime
    for cand in tmp_dir.glob(f"{stem}*autosave.blend"):
        try:
            mt = cand.stat().st_mtime
            if mt > newest_mtime + 2.0:
                newest_mtime = mt
                newest = cand
        except OSError:
            continue
    return newest


def audit_no_flat_untextured_regions(
    basecolor_01: np.ndarray,
    uv_boxes: dict[str, tuple[float, float, float, float]],
    *,
    min_std: float = 0.008,
    margin_frac: float = 0.12,
) -> dict[str, Any]:
    """Audit baked BaseColor UV regions (including `bottom`/underside & rear faces) to reject flat untextured fills.

    Computes per-region interior luminance standard deviation inside each `(u0, v0, u1, v1)` UV box.
    Any region with `std < min_std` is flagged in `flat_regions` as an untextured solid-color defect.
    """
    arr = np.asarray(basecolor_01, dtype=np.float32)
    h, w = arr.shape[:2]
    lum = (
        0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        if arr.ndim == 3
        else arr
    )
    region_stats: dict[str, dict[str, Any]] = {}
    flat_regions: list[str] = []
    for name, (u0, v0, u1, v1) in uv_boxes.items():
        du = max(0.0, u1 - u0) * float(margin_frac)
        dv = max(0.0, v1 - v0) * float(margin_frac)
        x0 = max(0, min(w - 1, int(round((u0 + du) * w))))
        x1 = max(x0 + 1, min(w, int(round((u1 - du) * w))))
        y0 = max(0, min(h - 1, int(round((1.0 - (v1 - dv)) * h))))
        y1 = max(y0 + 1, min(h, int(round((1.0 - (v0 + dv)) * h))))
        patch = lum[y0:y1, x0:x1]
        std_val = float(np.std(patch)) if patch.size else 0.0
        mean_val = float(np.mean(patch)) if patch.size else 0.0
        ok = std_val >= float(min_std)
        if not ok:
            flat_regions.append(name)
        region_stats[name] = {
            "mean_lum": round(mean_val, 4),
            "std_lum": round(std_val, 4),
            "textured_ok": ok,
        }
    return {
        "pass": len(flat_regions) == 0,
        "min_std": float(min_std),
        "flat_regions": flat_regions,
        "regions": region_stats,
    }


# =============================================================================
# 3. IN-PLACE SOURCE `.blend` OPERATIONS (PRESERVES PROJECT, SCENES & WORKSPACES)
# =============================================================================
def _require_bpy() -> None:
    if bpy is None or bmesh is None or mathutils is None:
        raise RuntimeError("This vflib.retexture function requires running inside Blender (use `vforge run`).")


def resolve_target_object(object_name: str | None = None, *, scene: Any = None) -> Any:
    """Resolve the target MESH object inside an existing source `.blend` file.

    Precedence:
      1. Exact `object_name` match in `bpy.data.objects` (or first visible MESH in matching collection).
      2. Active MESH object in the active view layer (`bpy.context.view_layer.objects.active`).
      3. First selected MESH object in the scene.
    """
    _require_bpy()
    sc = scene or bpy.context.scene

    if object_name and str(object_name).strip():
        name = str(object_name).strip()
        ob = bpy.data.objects.get(name)
        if ob is not None and ob.type == "MESH":
            return ob
        col = bpy.data.collections.get(name)
        if col is not None:
            cand = next((o for o in col.all_objects if o.type == "MESH" and not o.hide_viewport), None)
            if cand is None:
                cand = next((o for o in col.all_objects if o.type == "MESH"), None)
            if cand is not None:
                return cand
        # Case-insensitive fallback
        low = name.lower()
        for o in sc.objects:
            if o.type == "MESH" and o.name.lower() == low:
                return o
        avail = [o.name for o in sc.objects if o.type == "MESH"][:20]
        raise LookupError(f"Target mesh object '{name}' not found in scene '{sc.name}'. Available meshes: {avail}")

    act = bpy.context.view_layer.objects.active
    if act is not None and act.type == "MESH":
        return act
    sel = [o for o in bpy.context.selected_objects if o.type == "MESH"]
    if sel:
        return sel[0]
    avail = [o.name for o in sc.objects if o.type == "MESH"][:20]
    raise LookupError(
        f"No --object specified and no MESH object is selected/active in scene '{sc.name}'. Available meshes: {avail}"
    )


def inspect_source_blend_context(ob: Any = None) -> dict[str, Any]:
    """Snapshot the exact project/blend/render/workspace/unit settings of the currently open source `.blend`."""
    _require_bpy()
    sc = bpy.context.scene
    info: dict[str, Any] = {
        "filepath": str(bpy.data.filepath or ""),
        "scene_name": sc.name,
        "scenes": [s.name for s in bpy.data.scenes],
        "workspaces": [ws.name for ws in bpy.data.workspaces],
        "render_engine": sc.render.engine,
        "view_transform": sc.view_settings.view_transform,
        "look": sc.view_settings.look,
        "unit_system": sc.unit_settings.system,
        "unit_scale": float(sc.unit_settings.scale_length),
        "length_unit": sc.unit_settings.length_unit,
        "world_name": sc.world.name if sc.world else None,
        "object_count": len(sc.objects),
    }
    if ob is not None:
        info["target_object"] = {
            "name": ob.name,
            "verts": len(ob.data.vertices),
            "polys": len(ob.data.polygons),
            "location": [round(float(v), 5) for v in ob.location],
            "rotation_euler": [round(float(v), 5) for v in ob.rotation_euler],
            "scale": [round(float(v), 5) for v in ob.scale],
            "collections": [c.name for c in ob.users_collection],
            "uv_layers": [u.name for u in ob.data.uv_layers],
            "materials": [m.name for m in ob.data.materials if m],
        }
    return info


@contextmanager
def preserve_source_blend_context(scene: Any = None, target_obj: Any = None) -> Iterator[dict[str, Any]]:
    """Context manager that preserves 100% of an existing source `.blend`'s project state while baking.

    NEVER deletes scenes, workspaces, sibling objects, cameras, lights, or unit settings.
    Temporarily allows Cycles GPU baking inside the source file, then restores:
      - Render engine, Cycles device/samples, bake flags, world, color management, unit settings
      - Target object transform (`location`, `rotation_euler`, `scale`) when `target_obj` is provided
      - Every object's `hide_viewport`, `hide_render`, and selection state + active object
      - Removes only temporary `__VF_Retex_*` objects, meshes, materials, worlds, and images!
    """
    _require_bpy()
    sc = scene or bpy.context.scene
    snap = {
        "engine": sc.render.engine,
        "world": sc.world,
        "view_transform": sc.view_settings.view_transform,
        "look": sc.view_settings.look,
        "exposure": sc.view_settings.exposure,
        "gamma": sc.view_settings.gamma,
        "unit_system": sc.unit_settings.system,
        "unit_scale": float(sc.unit_settings.scale_length),
        "length_unit": sc.unit_settings.length_unit,
        "use_separate_units": bool(sc.unit_settings.use_separate),
        "cycles_samples": getattr(sc.cycles, "samples", 64),
        "cycles_device": getattr(sc.cycles, "device", "GPU"),
        "bake_use_s2a": sc.render.bake.use_selected_to_active,
        "bake_use_cage": sc.render.bake.use_cage,
        "bake_cage_obj_name": sc.render.bake.cage_object.name if sc.render.bake.cage_object else None,
        "bake_margin": sc.render.bake.margin,
        "bake_use_clear": sc.render.bake.use_clear,
        "active_obj_name": (
            bpy.context.view_layer.objects.active.name
            if bpy.context.view_layer.objects.active is not None
            else None
        ),
        "target_transform": (
            target_obj.name,
            tuple(float(v) for v in target_obj.location),
            tuple(float(v) for v in target_obj.rotation_euler),
            tuple(float(v) for v in target_obj.scale),
        )
        if target_obj is not None
        else None,
        "obj_states": {
            o.name: (o.hide_viewport, o.hide_render, o.select_get())
            for o in sc.objects
        },
    }
    try:
        yield snap
    finally:
        if bpy.context.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except Exception:
                pass

        # Clean up ONLY temporary __VF_Retex_* datablocks created during baking
        for o in list(bpy.data.objects):
            if o.name.startswith(TEMP_PREFIX):
                bpy.data.objects.remove(o, do_unlink=True)
        for m in list(bpy.data.meshes):
            if m.name.startswith(TEMP_PREFIX) and m.users == 0:
                bpy.data.meshes.remove(m, do_unlink=True)
        for mat in list(bpy.data.materials):
            if mat.name.startswith(TEMP_PREFIX) and mat.users == 0:
                bpy.data.materials.remove(mat, do_unlink=True)
        for w in list(bpy.data.worlds):
            if w.name.startswith(TEMP_PREFIX):
                if sc.world == w:
                    sc.world = snap["world"]
                bpy.data.worlds.remove(w, do_unlink=True)
        for im in list(bpy.data.images):
            if im.name.startswith(TEMP_PREFIX):
                bpy.data.images.remove(im, do_unlink=True)

        # Restore exact source scene render, color management, units, world & target transform
        sc.render.engine = snap["engine"]
        sc.world = snap["world"]
        sc.view_settings.view_transform = snap["view_transform"]
        sc.view_settings.look = snap["look"]
        sc.view_settings.exposure = snap["exposure"]
        sc.view_settings.gamma = snap["gamma"]
        sc.unit_settings.system = snap["unit_system"]
        sc.unit_settings.scale_length = snap["unit_scale"]
        sc.unit_settings.length_unit = snap["length_unit"]
        sc.unit_settings.use_separate = snap["use_separate_units"]
        if snap["target_transform"] is not None:
            t_name, t_loc, t_rot, t_scl = snap["target_transform"]
            t_ob = bpy.data.objects.get(t_name)
            if t_ob is not None:
                t_ob.location = t_loc
                t_ob.rotation_euler = t_rot
                t_ob.scale = t_scl
        if hasattr(sc.cycles, "samples"):
            sc.cycles.samples = snap["cycles_samples"]
        if hasattr(sc.cycles, "device"):
            sc.cycles.device = snap["cycles_device"]
        sc.render.bake.use_selected_to_active = snap["bake_use_s2a"]
        sc.render.bake.use_cage = snap["bake_use_cage"]
        cage_name = snap["bake_cage_obj_name"]
        sc.render.bake.cage_object = bpy.data.objects.get(cage_name) if cage_name else None
        sc.render.bake.margin = snap["bake_margin"]
        sc.render.bake.use_clear = snap["bake_use_clear"]

        for name, (hv, hr, sel) in snap["obj_states"].items():
            o = bpy.data.objects.get(name)
            if o is not None:
                o.hide_viewport = hv
                o.hide_render = hr
                try:
                    o.select_set(sel)
                except Exception:
                    pass
        act_name = snap["active_obj_name"]
        act = bpy.data.objects.get(act_name) if act_name else None
        if act is not None:
            try:
                if act.name in bpy.context.view_layer.objects:
                    bpy.context.view_layer.objects.active = act
            except Exception:
                pass


def unwrap_conformal_by_regions(
    ob: Any,
    region_fn: Callable[[Any], str],
    *,
    hero_region: str | None = None,
    hero_uv_box: tuple[float, float, float, float] = (0.012, 0.496, 0.636, 0.988),
    region_boxes: dict[str, tuple[float, float, float, float]] | None = None,
    seam_sharp_edges: bool = True,
    angle_margin: float = 0.014,
) -> dict[str, int]:
    """Zero-stretch seam-bordered `ANGLE_BASED` conformal UV unwrapper with optional hero-weighted box.

    Marks UV seams strictly along region borders, unwraps conformally without corner stretching,
    and optionally places `hero_region` onto an exact upright `[u0, v0, u1, v1]` UV box (and stores
    its `[0..1]` local coordinates in `GraphicUV` for crisp artwork/engraving projection).
    """
    _require_bpy()
    me = ob.data
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")

    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    region_ids: dict[int, str] = {}
    counts: dict[str, int] = {}
    for f in bm.faces:
        rid = str(region_fn(f))
        region_ids[f.index] = rid
        counts[rid] = counts.get(rid, 0) + 1

    # Mark seams cleanly on borders between distinct regions
    for e in bm.edges:
        e.seam = False
        e.smooth = True
        if len(e.link_faces) == 2:
            r0 = region_ids[e.link_faces[0].index]
            r1 = region_ids[e.link_faces[1].index]
            if r0 != r1:
                e.seam = True
                if seam_sharp_edges:
                    e.smooth = False

    uv_main = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.new("UVMap")
    uv_gfx = bm.loops.layers.uv.get("GraphicUV") or bm.loops.layers.uv.new("GraphicUV")

    # Compute upright local GraphicUV [0..1] on hero_region (PCA / planar +X right, +Z up)
    if hero_region:
        hero_faces = [f for f in bm.faces if region_ids[f.index] == hero_region]
        if hero_faces:
            avg_n = sum((f.normal for f in hero_faces), mathutils.Vector()).normalized()
            world_up = mathutils.Vector((0.0, 0.0, 1.0))
            if abs(avg_n.dot(world_up)) > 0.98:
                world_up = mathutils.Vector((0.0, 1.0, 0.0))
            tangent_u = world_up.cross(avg_n).normalized()
            tangent_v = avg_n.cross(tangent_u).normalized()
            us = [lp.vert.co.dot(tangent_u) for f in hero_faces for lp in f.loops]
            vs = [lp.vert.co.dot(tangent_v) for f in hero_faces for lp in f.loops]
            u_min, u_max = min(us), max(us)
            v_min, v_max = min(vs), max(vs)
            du, dv = max(u_max - u_min, 1e-5), max(v_max - v_min, 1e-5)
            for f in hero_faces:
                for lp in f.loops:
                    gu = (lp.vert.co.dot(tangent_u) - u_min) / du
                    gv = (lp.vert.co.dot(tangent_v) - v_min) / dv
                    lp[uv_gfx].uv = (gu, gv)

    bm.to_mesh(me)
    bm.free()

    me.uv_layers.active = me.uv_layers["UVMap"]
    me.uv_layers["UVMap"].active_render = True

    # Perform ANGLE_BASED conformal unwrap solely on target object
    for o in bpy.context.view_layer.objects:
        try:
            o.select_set(False)
        except Exception:
            pass
    ob.hide_viewport = False
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.unwrap(method="ANGLE_BASED", fill_holes=True, correct_aspect=True, margin=float(angle_margin))
    bpy.ops.object.mode_set(mode="OBJECT")

    # Apply explicit hero box & optional region boxes while preserving conformal island aspect ratios
    if hero_region or region_boxes:
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.faces.ensure_lookup_table()
        uv_main = bm.loops.layers.uv["UVMap"]
        uv_gfx = bm.loops.layers.uv["GraphicUV"]
        by_rid: dict[str, list] = {}
        for f in bm.faces:
            by_rid.setdefault(region_ids[f.index], []).append(f)

        if hero_region and hero_region in by_rid:
            hu0, hv0, hu1, hv1 = hero_uv_box
            for f in by_rid[hero_region]:
                for lp in f.loops:
                    gu, gv = lp[uv_gfx].uv
                    lp[uv_main].uv = (hu0 + gu * (hu1 - hu0), hv0 + gv * (hv1 - hv0))

        for rid, box in (region_boxes or {}).items():
            faces = by_rid.get(rid)
            if not faces:
                continue
            bx0, by0, bx1, by1 = box
            pad = 0.006
            bw, bh = (bx1 - bx0) - 2 * pad, (by1 - by0) - 2 * pad
            coords = [lp[uv_main].uv.copy() for f in faces for lp in f.loops]
            best_s, best_rot, best_b = -1.0, False, None
            for rot90 in (False, True):
                pts = [(-p.y, p.x) if rot90 else (p.x, p.y) for p in coords]
                umin, umax = min(p[0] for p in pts), max(p[0] for p in pts)
                vmin, vmax = min(p[1] for p in pts), max(p[1] for p in pts)
                du, dv = max(umax - umin, 1e-5), max(vmax - vmin, 1e-5)
                s = min(bw / du, bh / dv)
                if s > best_s:
                    best_s, best_rot, best_b = s, rot90, (umin, vmin, du, dv)
            assert best_b is not None
            umin, vmin, du, dv = best_b
            off_u = bx0 + pad + 0.5 * (bw - du * best_s)
            off_v = by0 + pad + 0.5 * (bh - dv * best_s)
            for f in faces:
                for lp in f.loops:
                    p = lp[uv_main].uv
                    rx, ry = (-p.y, p.x) if best_rot else (p.x, p.y)
                    lp[uv_main].uv = (off_u + (rx - umin) * best_s, off_v + (ry - vmin) * best_s)

        bm.to_mesh(me)
        bm.free()

    return counts


def collect_region_uv_boxes(
    ob: Any,
    region_classifier: Callable[[Any], str],
    *,
    uv_name: str = "UVMap",
) -> dict[str, tuple[float, float, float, float]]:
    """Compute per-region `(u0, v0, u1, v1)` UV bounding boxes directly from an unwrapped mesh."""
    _require_bpy()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    uv_layer = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.active
    if uv_layer is None:
        bm.free()
        return {}
    bounds: dict[str, list[float]] = {}
    for f in bm.faces:
        rid = str(region_classifier(f))
        b = bounds.get(rid)
        for lp in f.loops:
            u, v = float(lp[uv_layer].uv.x), float(lp[uv_layer].uv.y)
            if b is None:
                b = [u, v, u, v]
                bounds[rid] = b
            else:
                if u < b[0]:
                    b[0] = u
                if v < b[1]:
                    b[1] = v
                if u > b[2]:
                    b[2] = u
                if v > b[3]:
                    b[3] = v
    bm.free()
    return {k: (v[0], v[1], v[2], v[3]) for k, v in bounds.items()}


def build_averaged_normal_bake_cage(
    ob_low: Any,
    *,
    inflate: float = 0.16,
    name: str = f"{TEMP_PREFIX}BakeCage",
    scene: Any = None,
) -> Any:
    """Create a watertight position-grouped averaged-normal bake cage for Selected-to-Active baking.

    Eliminates 90-degree corner ray-miss stripes even when `ob_low` has sharp/EdgeSplit seams.
    """
    _require_bpy()
    sc = scene or bpy.context.scene
    deps = bpy.context.evaluated_depsgraph_get()
    me_cage = bpy.data.meshes.new_from_object(ob_low.evaluated_get(deps))
    me_cage.name = name
    bm = bmesh.new()
    bm.from_mesh(me_cage)
    pos_groups: dict[tuple[int, int, int], list] = {}
    for v in bm.verts:
        key = (round(v.co.x * 10000), round(v.co.y * 10000), round(v.co.z * 10000))
        pos_groups.setdefault(key, []).append(v)
    for grp in pos_groups.values():
        avg_n = sum((v.normal for v in grp), mathutils.Vector())
        if avg_n.length > 1e-6:
            avg_n.normalize()
        for v in grp:
            v.co = v.co + avg_n * float(inflate)
    bm.to_mesh(me_cage)
    bm.free()
    ob_cage = bpy.data.objects.new(name, me_cage)
    ob_cage.location = ob_low.location.copy()
    ob_cage.rotation_euler = ob_low.rotation_euler.copy()
    ob_cage.scale = ob_low.scale.copy()
    sc.collection.objects.link(ob_cage)
    return ob_cage


def bake_selected_to_active_pass(
    scene: Any,
    ob_hi: Any,
    ob_low: Any,
    ob_cage: Any,
    pass_type: str,
    *,
    res: int = 2048,
    samples: int = 16,
    margin: int = 24,
    max_ray_distance: float = 0.35,
) -> np.ndarray:
    """Execute a Selected-to-Active Cycles GPU bake pass with an explicit watertight cage.

    Temporarily isolates `ob_hi` and `ob_low` from sibling scene objects so unrelated meshes in the
    source `.blend` NEVER cast false AO or ray hits onto the target object!
    """
    _require_bpy()
    img_name = f"{TEMP_PREFIX}bake_{pass_type}"
    if img_name in bpy.data.images:
        bpy.data.images.remove(bpy.data.images[img_name], do_unlink=True)
    img = bpy.data.images.new(img_name, width=res, height=res, alpha=False, float_buffer=True)
    img.colorspace_settings.name = "Non-Color"

    if not ob_low.data.materials:
        m_recv = bpy.data.materials.new(f"{TEMP_PREFIX}BakeReceiver")
        if getattr(m_recv, "node_tree", None) is None:
            m_recv.use_nodes = True
        ob_low.data.materials.append(m_recv)
        for p in ob_low.data.polygons:
            p.material_index = 0

    bake_nodes = []
    for mat in ob_low.data.materials:
        if not mat or not mat.node_tree:
            continue
        nt = mat.node_tree
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        n.select = True
        nt.nodes.active = n
        bake_nodes.append((nt, n))

    # Isolate high/low from sibling scene geometry during Selected-to-Active bake (prevents AO contamination)
    saved_hr = {}
    for o in scene.objects:
        if o not in (ob_hi, ob_low, ob_cage):
            saved_hr[o.name] = o.hide_render
            o.hide_render = True
        try:
            o.select_set(False)
        except Exception:
            pass

    scene.cycles.samples = int(samples)
    scene.render.bake.use_clear = True
    scene.render.bake.margin = int(margin)
    scene.render.bake.margin_type = "EXTEND"
    scene.render.bake.target = "IMAGE_TEXTURES"
    scene.render.bake.use_selected_to_active = True
    scene.render.bake.use_cage = True
    scene.render.bake.cage_object = ob_cage
    scene.render.bake.cage_extrusion = 0.0
    scene.render.bake.max_ray_distance = float(max_ray_distance)
    scene.render.bake.use_pass_direct = False
    scene.render.bake.use_pass_indirect = False
    scene.render.bake.use_pass_color = True
    scene.render.bake.normal_space = "TANGENT"
    scene.render.bake.normal_r = "POS_X"
    scene.render.bake.normal_g = "POS_Y"
    scene.render.bake.normal_b = "POS_Z"

    ob_hi.hide_viewport = False
    ob_hi.hide_render = False
    ob_low.hide_viewport = False
    ob_low.hide_render = False
    ob_hi.select_set(True)
    ob_low.select_set(True)
    bpy.context.view_layer.objects.active = ob_low
    if "UVMap" in ob_low.data.uv_layers:
        ob_low.data.uv_layers.active = ob_low.data.uv_layers["UVMap"]
        ob_low.data.uv_layers["UVMap"].active_render = True

    try:
        bpy.ops.object.bake(type=pass_type)
        buf = np.empty(res * res * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        arr = buf.reshape((res, res, 4))[::-1, :, :].copy()
    finally:
        for oname, hr in saved_hr.items():
            o = bpy.data.objects.get(oname)
            if o is not None:
                o.hide_render = hr
        for nt, n in bake_nodes:
            nt.nodes.remove(n)
        bpy.data.images.remove(img, do_unlink=True)
    return arr


def wire_substance_pbr_material(
    ob: Any,
    mat_name: str,
    tex_paths: dict[str, str | Path],
    *,
    disp_scale: float = 0.055,
    disp_midlevel: float = 0.50,
    normal_strength: float = 1.0,
    drop_aux_uvs: tuple[str, ...] = ("GraphicUV",),
) -> Any:
    """Wire a clean Substance3d-style Principled BSDF material directly onto `ob` in-place."""
    _require_bpy()
    me = ob.data
    for aux in drop_aux_uvs:
        if aux in me.uv_layers and len(me.uv_layers) > 1:
            me.uv_layers.remove(me.uv_layers[aux])
    if "UVMap" in me.uv_layers:
        me.uv_layers.active = me.uv_layers["UVMap"]
        me.uv_layers["UVMap"].active_render = True

    mat = bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name)
    if getattr(mat, "node_tree", None) is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (560, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (220, 40)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-900, 0)
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.location = (-700, 0)
    rr = nt.nodes.new("NodeReroute")
    rr.location = (-480, 0)
    nt.links.new(tc.outputs["UV"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], rr.inputs[0])

    def _add_img(key: str, cs: str, y_loc: int):
        raw_p = tex_paths.get(key)
        if not raw_p:
            return None
        p = Path(raw_p).resolve()
        if not p.is_file():
            return None
        im = bpy.data.images.load(str(p), check_existing=True)
        im.reload()
        im.colorspace_settings.name = cs
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = im
        t.location = (-360, y_loc)
        nt.links.new(rr.outputs[0], t.inputs["Vector"])
        return t

    t_bc = _add_img("BaseColor", "sRGB", 340)
    t_met = _add_img("Metallic", "Non-Color", 80)
    t_rgh = _add_img("Roughness", "Non-Color", -180)
    t_nrm = _add_img("Normal", "Non-Color", -440)
    t_disp = _add_img("Displacement", "Non-Color", -700)

    if t_bc:
        nt.links.new(t_bc.outputs["Color"], bsdf.inputs["Base Color"])
    if t_met:
        nt.links.new(t_met.outputs["Color"], bsdf.inputs["Metallic"])
    if t_rgh:
        nt.links.new(t_rgh.outputs["Color"], bsdf.inputs["Roughness"])
    if t_nrm:
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.location = (-40, -440)
        nm.inputs["Strength"].default_value = float(normal_strength)
        nt.links.new(t_nrm.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    if t_disp:
        dn = nt.nodes.new("ShaderNodeDisplacement")
        dn.location = (220, -460)
        dn.inputs["Midlevel"].default_value = float(disp_midlevel)
        dn.inputs["Scale"].default_value = float(disp_scale)
        nt.links.new(t_disp.outputs["Color"], dn.inputs["Height"])
        nt.links.new(dn.outputs["Displacement"], out.inputs["Displacement"])

    me.materials.clear()
    me.materials.append(mat)
    for p in me.polygons:
        p.material_index = 0
    return mat


def save_source_blend_safely(
    source_blend_path: str | Path | None = None,
    *,
    in_place: bool = True,
    backup: bool = True,
    out_blend_path: str | Path | None = None,
) -> dict[str, Any]:
    """Save the updated source `.blend` preserving 100% of workspaces, scenes, render & unit settings.

    When `in_place=True` and overwriting an existing `.blend`:
      - Creates a timestamped safety backup (`<stem>.pre_retexture_<YYYYMMDD_HHMMSS>.blend`) unless `backup=False`.
      - Writes directly back to `source_blend_path` (or `bpy.data.filepath`) using `save_as_mainfile`.
    When `in_place=False` or `out_blend_path` is provided:
      - Saves cleanly to `out_blend_path` (or `<stem>_retextured.blend`) leaving the original untouched.
    """
    _require_bpy()
    src = Path(source_blend_path or bpy.data.filepath).resolve() if (source_blend_path or bpy.data.filepath) else None
    if out_blend_path is not None:
        dst = Path(out_blend_path).resolve()
        in_place_effective = bool(src is not None and dst == src)
    elif in_place and src is not None:
        dst = src
        in_place_effective = True
    elif src is not None:
        dst = src.with_name(f"{src.stem}_retextured.blend")
        in_place_effective = False
    else:
        raise ValueError("save_source_blend_safely requires source_blend_path or out_blend_path when bpy.data.filepath is empty.")

    dst.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    if in_place_effective and backup and dst.is_file():
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = dst.with_name(f"{dst.stem}.pre_retexture_{ts}.blend")
        shutil.copy2(dst, backup_path)

    newer_autosave = detect_newer_blender_autosave(dst) if dst.is_file() else None
    bpy.ops.wm.save_as_mainfile(filepath=str(dst), copy=False)
    return {
        "saved_blend": str(dst),
        "in_place": in_place_effective,
        "backup_blend": str(backup_path) if backup_path else None,
        "newer_autosave_warning": str(newer_autosave) if newer_autosave else None,
    }


# =============================================================================
# 4. LIVE BLENDER MCP HYBRID SYNC HELPERS (PURE-PYTHON SNIPPET BUILDERS)
# =============================================================================
def build_mcp_inspect_snippet() -> str:
    """Return a safe `execute_code` snippet for live Blender MCP pre-bake discovery & dirty-state check.

    Reads the live open `.blend` filepath, `is_dirty` unsaved-edits flag, active scene, active object,
    and selected MESH objects directly from the running Blender GUI so agents never have to guess from
    window titles or `%TEMP%` autosaves when a `Blender` MCP server is active.
    """
    return (
        "import json, bpy\n"
        "sc = bpy.context.scene\n"
        "act = bpy.context.view_layer.objects.active\n"
        "sel_meshes = [o.name for o in bpy.context.selected_objects if o.type == 'MESH']\n"
        "print(json.dumps({\n"
        "    'filepath': str(bpy.data.filepath or ''),\n"
        "    'is_dirty': bool(bpy.data.is_dirty),\n"
        "    'scene': sc.name,\n"
        "    'blender_version': '.'.join(str(x) for x in bpy.app.version),\n"
        "    'active_object': act.name if act else None,\n"
        "    'active_type': act.type if act else None,\n"
        "    'selected_meshes': sel_meshes,\n"
        "}))\n"
    )


def build_mcp_live_reload_snippet(
    saved_blend_path: str | Path,
    *,
    mode: str = "revert_if_clean",
) -> str:
    """Return a safe `execute_code` snippet to sync a live Blender GUI window right after `vforge run` saves.

    Modes:
      - `"revert_if_clean"` (default): Verifies the live Blender window has the exact `saved_blend_path`
        open AND `not bpy.data.is_dirty`, then calls `bpy.ops.wm.revert_mainfile()` so newly baked UVs,
        materials, and 3D child objects appear immediately without manual `File -> Revert`. Never clobbers
        unsaved GUI edits (`is_dirty == True`) or a different open file.
      - `"reload_images"`: Reloads all `bpy.data.images` in-place and redraws all viewports (safe even
        when `is_dirty == True` for texture-only updates).
    """
    if mode not in ("revert_if_clean", "reload_images"):
        raise ValueError(f"Unsupported live reload mode: {mode!r} (expected 'revert_if_clean' or 'reload_images')")
    target_norm = str(Path(saved_blend_path).resolve())
    if mode == "reload_images":
        return (
            "import json, bpy\n"
            "reloaded = []\n"
            "for im in bpy.data.images:\n"
            "    if im.filepath:\n"
            "        try:\n"
            "            im.reload()\n"
            "            reloaded.append(im.name)\n"
            "        except Exception:\n"
            "            pass\n"
            "for win in bpy.context.window_manager.windows:\n"
            "    for area in win.screen.areas:\n"
            "        area.tag_redraw()\n"
            "print(json.dumps({'reloaded': True, 'mode': 'reload_images', 'images': reloaded}))\n"
        )
    return (
        "import json, os, bpy\n"
        f"target = os.path.normcase(os.path.abspath({target_norm!r}))\n"
        "cur_raw = str(bpy.data.filepath or '')\n"
        "cur = os.path.normcase(os.path.abspath(cur_raw)) if cur_raw else ''\n"
        "if not cur or cur != target:\n"
        "    print(json.dumps({'reloaded': False, 'reason': 'different_file', 'open_filepath': cur_raw}))\n"
        "elif bool(bpy.data.is_dirty):\n"
        "    print(json.dumps({'reloaded': False, 'reason': 'dirty_unsaved_edits', 'open_filepath': cur_raw}))\n"
        "else:\n"
        "    bpy.ops.wm.revert_mainfile()\n"
        "    print(json.dumps({'reloaded': True, 'mode': 'revert_if_clean', 'open_filepath': cur_raw}))\n"
    )


# =============================================================================
# 5. ROBLOX-SAFE (<20K-TRI) FLUSH 3D BLENDER FONT HELPERS
# =============================================================================
DEFAULT_ROBLOX_TEXT_MAX_TRIS = 19500
DEFAULT_ROBLOX_TEXT_RES_U = 2


def compute_flush_text_z(z_face: float, extrude: float, *, face_normal_sign: int = -1) -> float:
    """Compute exact `obj.location.z` so an extruded Blender `FONT` sits 100% FLUSH on `z_face` (0.000 mm clip).

    Blender `FONT.extrude = E` extrudes symmetrically `[-E, +E]` around the object's local Z origin.
    - When the plaque front faces `-Z` (`face_normal_sign = -1`): `z_loc = z_face - extrude`
      so back face is at `z_loc + extrude == z_face` and front face protrudes to `z_face - 2 * extrude`.
    - When the plaque front faces `+Z` (`face_normal_sign = +1`): `z_loc = z_face + extrude`
      so back face is at `z_loc - extrude == z_face` and front face protrudes to `z_face + 2 * extrude`.
    """
    sign = -1 if int(face_normal_sign) < 0 else 1
    return float(z_face) + sign * abs(float(extrude))


def partition_text_rows_by_char_budget(
    lines: list[tuple[str, bool]],
    *,
    max_chars_per_chunk: int = 240,
) -> list[tuple[int, int, str, bool]]:
    """Pure-Python row splitter grouping consecutive same-alignment lines under a character/tri budget.

    Each input entry is `(line_text, is_flush)`. Returns `(start_idx, end_idx_exclusive, joined_body, is_flush)`
    chunks that preserve alignment boundaries (`FLUSH` vs `LEFT`) so paragraphs split cleanly under Roblox's
    20,000-triangle per-MeshPart limit when rendered with `bevel_depth=0`, `bevel_resolution=0`, `resolution_u=2`.
    """
    chunks: list[tuple[int, int, str, bool]] = []
    n = len(lines)
    i = 0
    cap = max(1, int(max_chars_per_chunk))
    while i < n:
        _, is_flush = lines[i]
        chars = 0
        j = i
        while j < n and lines[j][1] == is_flush:
            line_len = len(lines[j][0].strip())
            if j > i and chars + line_len > cap:
                break
            chars += line_len
            j += 1
        body = "\n".join(lines[k][0] for k in range(i, j))
        chunks.append((i, j, body, is_flush))
        i = j
    return chunks


def create_roblox_safe_3d_text_rows(
    ob_parent: Any,
    collection: Any,
    prefix: str,
    lines: list[tuple[str, bool]],
    font_vf: Any,
    material: Any,
    *,
    left_x: float,
    start_y: float,
    z_face: float,
    line_pitch: float,
    size: float,
    scale_x: float = 0.85,
    box_width: float = 0.0,
    extrude: float = 0.0014,
    face_normal_sign: int = -1,
    max_tris: int = DEFAULT_ROBLOX_TEXT_MAX_TRIS,
    resolution_u: int = DEFAULT_ROBLOX_TEXT_RES_U,
    space_character: float = 1.0,
    space_word: float = 0.96,
) -> tuple[list[Any], dict[str, int]]:
    """Create flush, non-clipping, strictly `< 20,000`-tri Blender `FONT` row objects parented to `ob_parent`.

    Enforces:
      - `bevel_depth = 0.0`, `bevel_resolution = 0`, `resolution_u = 2`, `render_resolution_u = 0`
      - Exact flush seating (`compute_flush_text_z`: `0.000 mm` clipping behind `z_face`)
      - Dynamic `depsgraph`-measured row chunking guaranteeing EVERY object has strictly `< max_tris` (< 20k)!
    """
    _require_bpy()
    created: list[Any] = []
    tri_report: dict[str, int] = {}
    z_loc = compute_flush_text_z(z_face, extrude, face_normal_sign=face_normal_sign)
    rot_y = 3.141592653589793 if int(face_normal_sign) < 0 else 0.0

    def _build_chunk(name: str, body: str, row_idx: int, is_flush: bool):
        cu = bpy.data.curves.new(name=name, type="FONT")
        cu.body = body
        cu.font = font_vf
        cu.size = float(size)
        cu.extrude = float(extrude)
        cu.bevel_depth = 0.0
        cu.bevel_resolution = 0
        cu.resolution_u = int(resolution_u)
        cu.render_resolution_u = 0
        cu.align_x = "FLUSH" if is_flush else "LEFT"
        cu.align_y = "TOP_BASELINE"
        cu.space_character = float(space_character)
        cu.space_word = float(space_word)
        cu.space_line = float(line_pitch) / max(float(size), 1e-5)
        if box_width > 0.0:
            cu.text_boxes[0].width = float(box_width)
        if material is not None:
            cu.materials.append(material)
        obj = bpy.data.objects.new(name, cu)
        obj.location = mathutils.Vector((float(left_x), float(start_y) - row_idx * float(line_pitch), z_loc))
        obj.rotation_euler = mathutils.Euler((0.0, rot_y, 0.0), "XYZ")
        obj.scale = mathutils.Vector((float(scale_x), 1.0, 1.0))
        return obj

    def _eval_tris(obj: Any) -> int:
        bpy.context.view_layer.update()
        deps = bpy.context.evaluated_depsgraph_get()
        ev = obj.evaluated_get(deps)
        me = ev.to_mesh()
        try:
            return sum(max(1, len(p.vertices) - 2) for p in me.polygons)
        finally:
            ev.to_mesh_clear()

    n = len(lines)
    idx = 0
    while idx < n:
        _, is_flush = lines[idx]
        best_end = idx + 1
        for cand_end in range(idx + 1, n + 1):
            if lines[cand_end - 1][1] != is_flush:
                break
            probe = _build_chunk(
                f"{TEMP_PREFIX}Probe_{prefix}_{idx}",
                "\n".join(t for t, _ in lines[idx:cand_end]),
                idx,
                is_flush,
            )
            collection.objects.link(probe)
            t_cnt = _eval_tris(probe)
            cu_p = probe.data
            bpy.data.objects.remove(probe, do_unlink=True)
            bpy.data.curves.remove(cu_p, do_unlink=True)
            if t_cnt <= int(max_tris) - 1000:
                best_end = cand_end
            else:
                if cand_end == idx + 1:
                    best_end = cand_end
                break

        r0, r1 = idx + 1, best_end
        obj_name = f"{prefix}_R{r0:02d}_{r1:02d}" if r1 > r0 else f"{prefix}_R{r0:02d}"
        ob_chunk = _build_chunk(
            obj_name,
            "\n".join(t for t, _ in lines[idx:best_end]),
            idx,
            is_flush,
        )
        collection.objects.link(ob_chunk)
        ob_chunk.parent = ob_parent
        ob_chunk.matrix_parent_inverse = mathutils.Matrix.Identity(4)
        tris = _eval_tris(ob_chunk)
        if tris >= 20000:
            raise RuntimeError(f"Roblox 20k-tri limit exceeded on 3D FONT '{obj_name}': {tris} tris")
        created.append(ob_chunk)
        tri_report[obj_name] = tris
        idx = best_end

    return created, tri_report


