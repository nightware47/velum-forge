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
from typing import Any, Callable, Iterator, Mapping, Sequence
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
        try:
            Image.fromarray(u8, mode="RGB").save(tmp, format="PNG", compress_level=6)
        except Exception:
            h, w = u8.shape[:2]
            raw = b"".join(b"\x00" + u8[y].tobytes() for y in range(h))
            tmp.write_bytes(_write_png_bytes(w, h, 8, 2, raw))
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
        try:
            Image.fromarray(u16).save(tmp, format="PNG")
        except Exception:
            h, w = u16.shape[:2]
            be = u16.astype(">u2")
            raw = b"".join(b"\x00" + be[y].tobytes() for y in range(h))
            tmp.write_bytes(_write_png_bytes(w, h, 16, 0, raw))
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


@contextmanager
def isolate_collection_for_render(
    target_col_or_name: Any,
    *,
    scene: Any = None,
) -> Iterator[dict[str, Any]]:
    """Temporarily isolate ONLY the target collection chain (and its descendants) for headless rendering.

    Un-excludes and reveals the target collection(s), their ancestor path to the scene root, and all
    descendant child collections while setting `hide_render = True` on every sibling/backup collection
    (e.g. `BerlinTowerBk/Tower.002`) during verification renders. Restores 100% of every collection's
    original `LayerCollection.exclude`, `LayerCollection.hide_viewport`, `Collection.hide_viewport`,
    and `Collection.hide_render` state on exit — never mutating saved `.blend` visibility!
    """
    if scene is None:
        _require_bpy()
        sc = bpy.context.scene
    else:
        sc = scene

    if sc is None:
        raise RuntimeError("isolate_collection_for_render could not resolve an active Blender scene.")

    # Resolve view layer cleanly (supports both live Blender scenes and lightweight test mocks)
    vl = None
    if bpy is not None and getattr(bpy, "context", None) is not None and getattr(bpy.context, "scene", None) == sc:
        vl = getattr(bpy.context, "view_layer", None)
    if vl is None:
        vls = getattr(sc, "view_layers", None)
        if vls:
            vl = vls[0]

    # Collect all collections in scene hierarchy and lookup by name
    root_col = sc.collection
    all_cols: list[Any] = []
    cols_by_name: dict[str, Any] = {}
    parent_map: dict[int, list[Any]] = {}

    def _walk_cols(col: Any) -> None:
        if col not in all_cols:
            all_cols.append(col)
        cols_by_name[str(col.name)] = col
        for ch in list(getattr(col, "children", ())):
            parent_map.setdefault(id(ch), []).append(col)
            _walk_cols(ch)

    _walk_cols(root_col)

    # Normalize single collection/name or sequence of collections/names
    if isinstance(target_col_or_name, (list, tuple, set)):
        raw_targets = list(target_col_or_name)
    else:
        raw_targets = [target_col_or_name]
    if not raw_targets:
        raise ValueError("isolate_collection_for_render requires at least one target collection or name.")

    target_cols: list[Any] = []
    for item in raw_targets:
        if isinstance(item, str):
            found = cols_by_name.get(item)
            if found is None and bpy is not None:
                found = bpy.data.collections.get(item)
            if found is None:
                avail = sorted(c.name for c in all_cols if c is not root_col)[:25]
                raise LookupError(
                    f"Target collection {item!r} not found in scene '{sc.name}'. Available: {avail}"
                )
            target_cols.append(found)
        elif item is not None and hasattr(item, "name"):
            target_cols.append(item)
        else:
            raise TypeError(f"Expected Collection or collection name str, got {type(item).__name__}")

    # Collect descendant collections of all targets + ancestor chain up to root_col
    keep_ids: set[int] = {id(root_col)}

    def _mark_descendants(col: Any) -> None:
        keep_ids.add(id(col))
        if col not in all_cols:
            all_cols.append(col)
        for ch in list(getattr(col, "children", ())):
            _mark_descendants(ch)

    def _mark_ancestors(col: Any) -> None:
        stack = [col]
        seen: set[int] = set()
        while stack:
            cur = stack.pop()
            if id(cur) in seen:
                continue
            seen.add(id(cur))
            keep_ids.add(id(cur))
            for par in parent_map.get(id(cur), ()):
                stack.append(par)

    for tc in target_cols:
        _mark_descendants(tc)
        _mark_ancestors(tc)

    # Snapshot every Collection & LayerCollection state before mutating
    saved_cols: list[tuple[Any, bool, bool]] = [
        (c, bool(getattr(c, "hide_viewport", False)), bool(getattr(c, "hide_render", False)))
        for c in all_cols
        if c is not root_col
    ]

    all_lcs: list[Any] = []
    if vl is not None and getattr(vl, "layer_collection", None) is not None:
        def _walk_lc(lc: Any) -> None:
            all_lcs.append(lc)
            for ch in list(getattr(lc, "children", ())):
                _walk_lc(ch)

        _walk_lc(vl.layer_collection)

    saved_lcs: list[tuple[Any, bool, bool]] = [
        (lc, bool(getattr(lc, "exclude", False)), bool(getattr(lc, "hide_viewport", False)))
        for lc in all_lcs
        if getattr(lc, "collection", None) is not root_col
    ]

    shown_names: list[str] = []
    hidden_names: list[str] = []
    try:
        for lc, _orig_ex, _orig_hv in saved_lcs:
            col = getattr(lc, "collection", None)
            if col is not None and id(col) in keep_ids:
                lc.exclude = False
                lc.hide_viewport = False

        for col, _orig_hv, _orig_hr in saved_cols:
            if id(col) in keep_ids:
                col.hide_viewport = False
                col.hide_render = False
                shown_names.append(str(col.name))
            else:
                col.hide_render = True
                hidden_names.append(str(col.name))

        if vl is not None and hasattr(vl, "update"):
            try:
                vl.update()
            except Exception:
                pass

        yield {
            "target_collections": [str(c.name) for c in target_cols],
            "shown_collections": shown_names,
            "hidden_collections": hidden_names,
        }
    finally:
        for col, orig_hv, orig_hr in saved_cols:
            try:
                col.hide_viewport = orig_hv
                col.hide_render = orig_hr
            except Exception:
                pass
        for lc, orig_ex, orig_hv in saved_lcs:
            try:
                lc.exclude = orig_ex
                lc.hide_viewport = orig_hv
            except Exception:
                pass
        if vl is not None and hasattr(vl, "update"):
            try:
                vl.update()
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


# Canonical PBR texture dict-key aliases for `wire_substance_pbr_material` (case-insensitive)
_SUBSTANCE_SLOT_ALIASES: dict[str, tuple[str, ...]] = {
    "BaseColor": (
        "basecolor", "base_color", "colormap", "color_map", "color",
        "albedo", "albedomap", "albedo_map", "diffuse", "diffusemap", "diffuse_map",
    ),
    "Metallic": (
        "metallic", "metallicmap", "metallic_map", "metalnessmap", "metalness_map",
        "metalness", "metal",
    ),
    "Roughness": (
        "roughness", "roughnessmap", "roughness_map", "rough",
    ),
    "Normal": (
        "normal", "normalmap", "normal_map", "norm", "nrm",
    ),
    "Displacement": (
        "displacement", "displacementmap", "displacement_map", "disp",
        "height", "heightmap", "height_map",
    ),
}
_SUBSTANCE_ALIAS_TO_CANONICAL: dict[str, str] = {
    alias: canon
    for canon, aliases in _SUBSTANCE_SLOT_ALIASES.items()
    for alias in aliases
}
_SUBSTANCE_AUX_KNOWN_KEYS: frozenset[str] = frozenset(
    {"ao", "ambientocclusion", "ambient_occlusion", "orm", "opacity", "alpha", "emissive", "emission"}
)


def resolve_substance_tex_paths(
    tex_paths: Mapping[str, str | Path],
) -> tuple[dict[str, Path], list[str], list[tuple[str, str]]]:
    """Resolve case-insensitive Substance/Velum PBR texture dict keys to existing files.

    Accepts canonical aliases:
      - `BaseColor`: `BaseColor`, `ColorMap`, `color`, `albedo`, `diffuse`
      - `Metallic`: `Metallic`, `MetalnessMap`, `metalness`
      - `Roughness`: `Roughness`, `RoughnessMap`, `roughness`
      - `Normal`: `Normal`, `NormalMap`, `normal`
      - `Displacement`: `Displacement`, `Height`, `HeightMap`, `displacement`

    Returns `(resolved_by_canonical, unrecognized_keys, missing_files)`.
    """
    norm_entries: dict[str, list[tuple[str, str | Path]]] = {}
    unrecognized: list[str] = []
    for raw_k, raw_v in (tex_paths or {}).items():
        nk = str(raw_k).strip().lower().replace("-", "_").replace(" ", "_")
        if nk in _SUBSTANCE_ALIAS_TO_CANONICAL:
            norm_entries.setdefault(nk, []).append((str(raw_k), raw_v))
        elif nk not in _SUBSTANCE_AUX_KNOWN_KEYS:
            unrecognized.append(str(raw_k))

    resolved: dict[str, Path] = {}
    missing: list[tuple[str, str]] = []
    for canon, aliases in _SUBSTANCE_SLOT_ALIASES.items():
        slot_missing: list[tuple[str, str]] = []
        for alias in aliases:
            for orig_k, raw_v in norm_entries.get(alias, ()):
                if not raw_v:
                    slot_missing.append((orig_k, "<empty>"))
                    continue
                p = Path(raw_v).resolve()
                if p.is_file():
                    resolved[canon] = p
                    break
                slot_missing.append((orig_k, str(p)))
            if canon in resolved:
                break
        if canon not in resolved and slot_missing:
            missing.extend(slot_missing)

    return resolved, unrecognized, missing


def wire_substance_pbr_material(
    ob: Any,
    mat_name: str,
    tex_paths: Mapping[str, str | Path],
    *,
    disp_scale: float = 0.055,
    disp_midlevel: float = 0.50,
    normal_strength: float = 1.0,
    connect_displacement: bool = False,
    drop_aux_uvs: tuple[str, ...] = ("GraphicUV",),
    strict: bool = True,
) -> Any:
    """Wire a clean Substance3d-style Principled BSDF material directly onto `ob` in-place.

    Accepts canonical PBR dict keys & case-insensitive aliases (`BaseColor`/`ColorMap`/`color`/`albedo`,
    `Metallic`/`MetalnessMap`/`metalness`, `Roughness`/`RoughnessMap`/`roughness`,
    `Normal`/`NormalMap`/`normal`, `Displacement`/`Height`/`HeightMap`/`displacement`).

    When `strict=True` (default) and `tex_paths` is non-empty, raises `ValueError` if ZERO image
    sockets were resolved/linked (preventing silent flat white `0.8` fallback BSDFs on typos or
    missing texture paths!).

    `connect_displacement` defaults to `False` so Blender EEVEE & Roblox Studio use pure tangent-space
    `NormalMap` without EEVEE 8-bit `dFdx/dFdy` displacement contour-ring terracing or curved UV-edge
    staircase teeth (the `Displacement` image node stays present for Cycles/Substance export).
    """
    resolved_paths, unrecognized_keys, missing_files = resolve_substance_tex_paths(tex_paths or {})
    if strict and bool(tex_paths) and len(resolved_paths) == 0:
        details: list[str] = []
        if unrecognized_keys:
            details.append(f"unrecognized keys={unrecognized_keys}")
        if missing_files:
            details.append(
                "missing files=[" + ", ".join(f"{k}: {p}" for k, p in missing_files) + "]"
            )
        if not details:
            details.append(f"no wireable PBR keys in {sorted(str(k) for k in tex_paths.keys())}")
        raise ValueError(
            f"wire_substance_pbr_material('{mat_name}'): 0 image sockets linked from non-empty tex_paths "
            f"({'; '.join(details)}). Accepted aliases: BaseColor/ColorMap/color/albedo, "
            f"Metallic/MetalnessMap/metalness, Roughness/RoughnessMap/roughness, "
            f"Normal/NormalMap/normal, Displacement/Height/HeightMap/displacement."
        )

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

    def _add_img(canon_key: str, cs: str, y_loc: int):
        p = resolved_paths.get(canon_key)
        if p is None or not p.is_file():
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
        if connect_displacement:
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
            "            im.gl_free()\n"
            "            reloaded.append(im.name)\n"
            "        except Exception:\n"
            "            pass\n"
            "for win in bpy.context.window_manager.windows:\n"
            "    for area in win.screen.areas:\n"
            "        area.tag_redraw()\n"
            "try:\n"
            "    bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=2)\n"
            "except Exception:\n"
            "    pass\n"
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


def compute_word_only_space_kerning(
    natural_right_x: float,
    target_col_width: float,
    word_space_count: int,
    per_kern_m: float,
    *,
    base_word_space_m: float = 0.0,
    min_word_ratio: float = 0.92,
    max_word_ratio: float = 1.35,
) -> tuple[int, int]:
    """Pure-Python solver for clamped word-space-only justification (NEVER stretches letters or creates word rivers!).

    Returns `(base_kern_per_space, remainder_units)` to distribute ONLY onto internal `' '` characters
    via `TextCurve.body_format[idx].kerning`, keeping `align_x = 'LEFT'` and 100% uniform letter tracking.
    When `base_word_space_m > 0`, clamps every word space strictly within `[min_word_ratio, max_word_ratio]`
    of `base_word_space_m` (default `0.92x..1.35x`) so short lines never turn into `5x` wide word rivers
    and long lines never get cramped!
    """
    if int(word_space_count) <= 0 or float(per_kern_m) <= 1e-12:
        return 0, 0
    total_units = int(round((float(target_col_width) - float(natural_right_x)) / float(per_kern_m)))
    base = int(total_units // int(word_space_count)) if total_units >= 0 else -int((-total_units) // int(word_space_count))
    rem = int(total_units - base * int(word_space_count))
    if float(base_word_space_m) > 1e-9:
        min_k = -int(round((float(base_word_space_m) * max(0.0, 1.0 - float(min_word_ratio))) / float(per_kern_m)))
        max_k = int(round((float(base_word_space_m) * max(0.0, float(max_word_ratio) - 1.0)) / float(per_kern_m)))
        if base < min_k:
            return min_k, 0
        if base > max_k:
            return max_k, 0
        if base == max_k and rem > 0:
            rem = 0
        if base == min_k and rem < 0:
            rem = 0
    return base, rem


def justify_text_lines_word_only(
    obj: Any,
    target_col_width: float,
    *,
    justify_lines: list[bool] | None = None,
    min_word_ratio: float = 0.92,
    max_word_ratio: float = 1.35,
) -> dict[str, Any]:
    """Apply clamped word-space-only justification to a Blender `FONT` object using `align_x = 'LEFT'`.

    Replaces Blender's broken `align_x = 'FLUSH'` (which pulls letters apart unevenly!) AND prevents
    unclamped word-space justification from creating giant `5x` word rivers on short lines by clamping
    every inter-word space strictly to `[min_word_ratio, max_word_ratio]` (default `0.92x..1.35x`).
    """
    _require_bpy()
    cu = obj.data
    cu.align_x = "LEFT"
    cu.text_boxes[0].width = 0.0
    scale_x = float(obj.scale.x)
    size = float(cu.size)
    sp_char = float(cu.space_character)
    sp_word = float(cu.space_word)
    font_vf = cu.font

    def _eval_right_x(text: str, space_kern: int = 0) -> float:
        tmp_cu = bpy.data.curves.new(f"{TEMP_PREFIX}JProbe", type="FONT")
        tmp_cu.font = font_vf
        tmp_cu.size = size
        tmp_cu.align_x = "LEFT"
        tmp_cu.space_character = sp_char
        tmp_cu.space_word = sp_word
        tmp_cu.resolution_u = 1
        tmp_cu.body = text
        lead = len(text) - len(text.lstrip(" "))
        if space_kern != 0:
            for i in range(lead, len(text)):
                if text[i] == " ":
                    tmp_cu.body_format[i].kerning = int(space_kern)
        tmp_ob = bpy.data.objects.new(f"{TEMP_PREFIX}JProbe", tmp_cu)
        tmp_ob.scale = mathutils.Vector((scale_x, 1.0, 1.0))
        bpy.context.scene.collection.objects.link(tmp_ob)
        bpy.context.view_layer.update()
        ev = tmp_ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = ev.to_mesh()
        rx = max((v.co.x for v in me.vertices), default=0.0) * scale_x
        ev.to_mesh_clear()
        bpy.data.objects.remove(tmp_ob, do_unlink=True)
        bpy.data.curves.remove(tmp_cu, do_unlink=True)
        return float(rx)

    base_sp_m = max(1e-6, _eval_right_x("H H", 0) - _eval_right_x("HH", 0))
    per_kern_m = (_eval_right_x("H H", 10) - _eval_right_x("H H", 0)) / 10.0
    for i in range(len(cu.body_format)):
        cu.body_format[i].kerning = 0

    lines = cu.body.split("\n")
    flags = justify_lines if justify_lines is not None else [True] * len(lines)
    offset = 0
    kerns_applied: list[int] = []
    for li, ln in enumerate(lines):
        lead = len(ln) - len(ln.lstrip(" "))
        sp_indices = [offset + i for i in range(lead, len(ln)) if ln[i] == " "]
        if li < len(flags) and flags[li] and len(sp_indices) > 0 and per_kern_m > 1e-12:
            rx_nat = _eval_right_x(ln, 0)
            base_k, rem_k = compute_word_only_space_kerning(
                rx_nat,
                target_col_width,
                len(sp_indices),
                per_kern_m,
                base_word_space_m=base_sp_m,
                min_word_ratio=min_word_ratio,
                max_word_ratio=max_word_ratio,
            )
            for si_i, char_i in enumerate(sp_indices):
                extra = 1 if (rem_k > 0 and si_i < rem_k) else (-1 if (rem_k < 0 and si_i < -rem_k) else 0)
                cu.body_format[char_i].kerning = base_k + extra
            kerns_applied.append(base_k)
        offset += len(ln) + 1
    bpy.context.view_layer.update()
    return {"base_word_space_m": round(base_sp_m, 6), "per_kern_m": round(per_kern_m, 7), "kerns_applied": kerns_applied}


def audit_3d_text_spacing_consistency(
    text_objs: list[Any],
    *,
    min_space_word: float = 0.95,
    max_space_word: float = 1.80,
) -> dict[str, Any]:
    """Hard QA gate rejecting Blender `align_x == 'FLUSH'`, cramped/cavernous `space_word` (`< 0.95` or `> 1.80`), mismatched tracking, or non-space kerning across 3D body text."""
    errors: list[str] = []
    if not text_objs:
        return {"passed": True, "errors": [], "checked": 0}
    ref_sc = round(float(text_objs[0].data.space_character), 4)
    ref_sw_raw = getattr(text_objs[0].data, "space_word", None)
    ref_sw = round(float(ref_sw_raw), 4) if ref_sw_raw is not None else None
    ref_sx = round(float(text_objs[0].scale.x), 4)
    ref_sz = round(float(text_objs[0].data.size), 5)
    for o in text_objs:
        cu = o.data
        if cu.align_x == "FLUSH":
            errors.append(f"{o.name}: uses align_x='FLUSH' (stretches character spacing unevenly! Use align_x='LEFT' + word-only kerning)")
        if abs(float(cu.space_character) - ref_sc) > 1e-3:
            errors.append(f"{o.name}: space_character={cu.space_character:.4f} differs from sibling {ref_sc:.4f}")
        sw_raw = getattr(cu, "space_word", None)
        if sw_raw is not None:
            sw_val = float(sw_raw)
            if sw_val < float(min_space_word):
                errors.append(
                    f"{o.name}: space_word={sw_val:.4f} < {float(min_space_word):.2f} "
                    f"(cramped word spacing; use ~1.20-1.30 per Gotcha #23)"
                )
            elif max_space_word is not None and sw_val > float(max_space_word):
                errors.append(
                    f"{o.name}: space_word={sw_val:.4f} > {float(max_space_word):.2f} "
                    f"(cavernous word spacing; use ~1.20-1.30 per Gotcha #23)"
                )
            if ref_sw is not None and abs(sw_val - ref_sw) > 1e-3:
                errors.append(f"{o.name}: space_word={sw_val:.4f} differs from sibling {ref_sw:.4f}")
        if abs(float(o.scale.x) - ref_sx) > 1e-3:
            errors.append(f"{o.name}: scale.x={o.scale.x:.4f} differs from sibling {ref_sx:.4f}")
        if abs(float(cu.size) - ref_sz) > 1e-4:
            errors.append(f"{o.name}: size={cu.size:.5f} differs from sibling {ref_sz:.5f}")
        for idx, ch in enumerate(cu.body):
            if idx < len(cu.body_format) and ch != " " and int(cu.body_format[idx].kerning) != 0:
                errors.append(f"{o.name}: non-space character {ch!r} at index {idx} has non-zero kerning={cu.body_format[idx].kerning}")
                break
    return {"passed": len(errors) == 0, "errors": errors, "checked": len(text_objs)}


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
    scale_x: float = 1.0,
    box_width: float = 0.0,
    extrude: float = 0.0014,
    face_normal_sign: int = -1,
    max_tris: int = DEFAULT_ROBLOX_TEXT_MAX_TRIS,
    resolution_u: int = DEFAULT_ROBLOX_TEXT_RES_U,
    space_character: float = 1.0,
    space_word: float = 1.20,
) -> tuple[list[Any], dict[str, int]]:
    """Create flush, non-clipping, strictly `< 20,000`-tri Blender `FONT` row objects parented to `ob_parent`.

    Enforces:
      - `bevel_depth = 0.0`, `bevel_resolution = 0`, `resolution_u = 2`, `render_resolution_u = 0`
      - Exact flush seating (`compute_flush_text_z`: `0.000 mm` clipping behind `z_face`)
      - **NEVER uses `align_x = 'FLUSH'`** (which pulls letters apart unevenly!); always uses `align_x = 'LEFT'`
        with 100% uniform `space_character` across all rows + exact **word-space-only** justification via
        `justify_text_lines_word_only` when `box_width > 0`!
      - Dynamic `depsgraph`-measured row chunking guaranteeing EVERY object has strictly `< max_tris` (< 20k)!
    """
    _require_bpy()
    created: list[Any] = []
    tri_report: dict[str, int] = {}
    z_loc = compute_flush_text_z(z_face, extrude, face_normal_sign=face_normal_sign)
    rot_y = 3.141592653589793 if int(face_normal_sign) < 0 else 0.0

    def _build_chunk(name: str, body: str, row_idx: int):
        cu = bpy.data.curves.new(name=name, type="FONT")
        cu.body = body
        cu.font = font_vf
        cu.size = float(size)
        cu.extrude = float(extrude)
        cu.bevel_depth = 0.0
        cu.bevel_resolution = 0
        cu.resolution_u = int(resolution_u)
        cu.render_resolution_u = 0
        cu.align_x = "LEFT"  # NEVER 'FLUSH' -> guarantees 100% identical character spacing on every row!
        cu.align_y = "TOP_BASELINE"
        cu.space_character = float(space_character)
        cu.space_word = float(space_word)
        cu.space_line = float(line_pitch) / max(float(size), 1e-5)
        cu.text_boxes[0].width = 0.0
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
        )
        collection.objects.link(ob_chunk)
        if is_flush and float(box_width) > 0.0:
            justify_text_lines_word_only(
                ob_chunk,
                float(box_width) * float(scale_x),
                justify_lines=[True] * (best_end - idx),
            )
        ob_chunk.parent = ob_parent
        ob_chunk.matrix_parent_inverse = mathutils.Matrix.Identity(4)
        tris = _eval_tris(ob_chunk)
        if tris >= 20000:
            raise RuntimeError(f"Roblox 20k-tri limit exceeded on 3D FONT '{obj_name}': {tris} tris")
        created.append(ob_chunk)
        tri_report[obj_name] = tris
        idx = best_end

    return created, tri_report


# =============================================================================
# 6. 1:1 REFERENCE-MEASURED 3D OVERLAY / TYPOGRAPHY ALIGNMENT & GHOST-DIFF AUDIT
# =============================================================================
def _load_gray_float01(img_or_path: str | Path | np.ndarray | Any) -> np.ndarray:
    """Load an image path, PIL Image, or NumPy array as a 2D float32 luminance array in `[0..1]`."""
    if isinstance(img_or_path, np.ndarray):
        arr = np.asarray(img_or_path, dtype=np.float32)
        if arr.ndim == 3:
            rgb = arr[:, :, :3]
            arr = 0.2126 * rgb[:, :, 0] + 0.7152 * rgb[:, :, 1] + 0.0722 * rgb[:, :, 2]
        if float(arr.max()) > 1.5:
            arr = arr / 255.0
        return np.clip(arr, 0.0, 1.0)
    if Image is None:
        raise RuntimeError("Loading image paths requires Pillow (run in Velum Forge .venv Python).")
    if isinstance(img_or_path, Image.Image):
        im = img_or_path.convert("L")
    else:
        with Image.open(img_or_path) as src:
            im = src.convert("L")
    return np.asarray(im, dtype=np.float32) / 255.0


def _load_rgb_u8(img_or_path: str | Path | np.ndarray | Any) -> np.ndarray:
    """Load an image path, PIL Image, or NumPy array as an `(H, W, 3)` uint8 RGB array."""
    if isinstance(img_or_path, np.ndarray):
        arr = np.asarray(img_or_path)
        if arr.ndim == 2:
            arr = np.stack([arr, arr, arr], axis=-1)
        elif arr.shape[2] >= 3:
            arr = arr[:, :, :3]
        if arr.dtype != np.uint8:
            scale = 255.0 if float(arr.max()) <= 1.5 else 1.0
            arr = np.clip(arr * scale, 0.0, 255.0).astype(np.uint8)
        return arr.copy()
    if Image is None:
        raise RuntimeError("Loading image paths requires Pillow (run in Velum Forge .venv Python).")
    if isinstance(img_or_path, Image.Image):
        im = img_or_path.convert("RGB")
    else:
        with Image.open(img_or_path) as src:
            im = src.convert("RGB")
    return np.asarray(im, dtype=np.uint8)


def measure_reference_element_bbox(
    ref_gray_or_path: str | Path | np.ndarray | Any,
    roi_box: tuple[int, int, int, int],
    *,
    polarity: str = "auto",
    bg_sigma: float = 0.0,
    threshold_frac: float = 0.36,
    min_contrast: float = 0.06,
    min_area_px: int = 8,
) -> dict[str, Any]:
    """Measure the exact pixel and ROI-normalized bounding box of a 3D text/emblem element in a 1:1 reference crop.

    Prevents eyeballing/guessing font size, letter tracking, star diameter, or center offset on plaques
    and signage. Computes local background subtraction inside `roi_box = (x0, y0, x1, y1)` so shading
    gradients do not skew the measured bounding box.
    """
    gray = _load_gray_float01(ref_gray_or_path)
    h_img, w_img = gray.shape[:2]
    x0 = max(0, min(w_img - 1, int(round(roi_box[0]))))
    y0 = max(0, min(h_img - 1, int(round(roi_box[1]))))
    x1 = max(x0 + 1, min(w_img, int(round(roi_box[2]))))
    y1 = max(y0 + 1, min(h_img, int(round(roi_box[3]))))
    roi_w = float(x1 - x0)
    roi_h = float(y1 - y0)

    patch = gray[y0:y1, x0:x1]
    sig = float(bg_sigma) if bg_sigma > 0.0 else max(4.0, 0.14 * min(roi_w, roi_h))
    bg = _gaussian_blur_2d_np(patch, sig)

    dark_resp = np.clip(bg - patch, 0.0, 1.0)
    bright_resp = np.clip(patch - bg, 0.0, 1.0)
    pol = str(polarity).lower()
    if pol == "dark":
        resp = dark_resp
        used_pol = "dark"
    elif pol == "bright":
        resp = bright_resp
        used_pol = "bright"
    elif pol == "abs":
        resp = np.maximum(dark_resp, bright_resp)
        used_pol = "abs"
    else:
        p99_d = float(np.percentile(dark_resp, 99.0))
        p99_b = float(np.percentile(bright_resp, 99.0))
        if p99_d >= p99_b:
            resp = dark_resp
            used_pol = "dark"
        else:
            resp = bright_resp
            used_pol = "bright"

    peak = float(np.percentile(resp, 99.5))
    if peak < float(min_contrast):
        return {
            "found": False,
            "polarity": used_pol,
            "peak_contrast": round(peak, 4),
            "roi_box": (x0, y0, x1, y1),
            "mask_area_px": 0,
        }

    thr = max(float(min_contrast), peak * float(threshold_frac))
    mask = resp >= thr
    ys, xs = np.nonzero(mask)
    if len(xs) < int(min_area_px):
        return {
            "found": False,
            "polarity": used_pol,
            "peak_contrast": round(peak, 4),
            "roi_box": (x0, y0, x1, y1),
            "mask_area_px": int(len(xs)),
        }

    # Robust 1%-99% bounds reject isolated dust/noise pixels while keeping glyph serifs/star tips intact
    lx0 = float(np.percentile(xs, 0.5))
    lx1 = float(np.percentile(xs, 99.5)) + 1.0
    ly0 = float(np.percentile(ys, 0.5))
    ly1 = float(np.percentile(ys, 99.5)) + 1.0
    w_px = max(1.0, lx1 - lx0)
    h_px = max(1.0, ly1 - ly0)
    cx_local = 0.5 * (lx0 + lx1)
    cy_local = 0.5 * (ly0 + ly1)
    return {
        "found": True,
        "polarity": used_pol,
        "peak_contrast": round(peak, 4),
        "roi_box": (x0, y0, x1, y1),
        "pixel_bbox": (round(x0 + lx0, 2), round(y0 + ly0, 2), round(x0 + lx1, 2), round(y0 + ly1, 2)),
        "roi_rel_bbox": (
            round(lx0 / roi_w, 4),
            round(ly0 / roi_h, 4),
            round(lx1 / roi_w, 4),
            round(ly1 / roi_h, 4),
        ),
        "center_px": (round(x0 + cx_local, 2), round(y0 + cy_local, 2)),
        "center_rel": (round(cx_local / roi_w, 4), round(cy_local / roi_h, 4)),
        "width_px": round(w_px, 2),
        "height_px": round(h_px, 2),
        "width_rel": round(w_px / roi_w, 4),
        "height_rel": round(h_px / roi_h, 4),
        "aspect": round(w_px / h_px, 4),
        "mask_area_px": int(len(xs)),
    }


def measure_reference_arc_band(
    ref_gray_or_path: str | Path | np.ndarray | Any,
    center_xy: tuple[float, float],
    r_inner_px: float,
    r_outer_px: float,
    *,
    angle_range_deg: tuple[float, float] = (170.0, 370.0),
    polarity: str = "abs",
    rim_margin_frac: float = 0.10,
    radial_samples: int = 40,
    angular_samples: int = 360,
    threshold_frac: float = 0.34,
    min_contrast: float = 0.055,
) -> dict[str, Any]:
    """Measure exact angular span (deg) and radial channel fill of curved arc text/stars inside an annular ring.

    Angles use standard image polar coordinates (`0 deg = +X right`, `90 deg = +Y down`,
    `180 deg = -X left`, `270 deg = -Y top`, `360 deg = +X right`).
    Trims `rim_margin_frac` at the inner and outer ring rims so raised border walls do not bias measurements.
    """
    gray = _load_gray_float01(ref_gray_or_path)
    h_img, w_img = gray.shape[:2]
    cx, cy = float(center_xy[0]), float(center_xy[1])
    r0 = float(r_inner_px)
    r1 = float(r_outer_px)
    if r1 <= r0 + 2.0:
        raise ValueError(f"r_outer_px ({r1}) must exceed r_inner_px ({r0}) by > 2 px")

    chan_w = r1 - r0
    r_lo = r0 + chan_w * float(rim_margin_frac)
    r_hi = r1 - chan_w * float(rim_margin_frac)
    a0, a1 = float(angle_range_deg[0]), float(angle_range_deg[1])
    if a1 <= a0:
        raise ValueError(f"angle_range_deg end ({a1}) must be > start ({a0})")

    rs = np.linspace(r_lo, r_hi, max(8, int(radial_samples)), dtype=np.float32)
    thetas_deg = np.linspace(a0, a1, max(36, int(angular_samples)), dtype=np.float32)
    thetas_rad = np.deg2rad(thetas_deg)

    # Bilinear polar sampling: shape (radial_samples, angular_samples)
    sx = cx + rs[:, None] * np.cos(thetas_rad)[None, :]
    sy = cy + rs[:, None] * np.sin(thetas_rad)[None, :]
    valid = (sx >= 0.0) & (sx <= w_img - 1.001) & (sy >= 0.0) & (sy <= h_img - 1.001)
    sx_c = np.clip(sx, 0.0, w_img - 1.001)
    sy_c = np.clip(sy, 0.0, h_img - 1.001)
    x0i = np.floor(sx_c).astype(np.int32)
    y0i = np.floor(sy_c).astype(np.int32)
    wx = sx_c - x0i
    wy = sy_c - y0i
    band = (
        gray[y0i, x0i] * (1.0 - wx) * (1.0 - wy)
        + gray[y0i, x0i + 1] * wx * (1.0 - wy)
        + gray[y0i + 1, x0i] * (1.0 - wx) * wy
        + gray[y0i + 1, x0i + 1] * wx * wy
    )

    # Subtract smooth angular background along each radius so lighting across the plaque cancels out
    bg_band = _gaussian_blur_2d_np(band, sigma=max(3.0, 0.08 * len(thetas_deg)))
    dark_r = np.clip(bg_band - band, 0.0, 1.0)
    bright_r = np.clip(band - bg_band, 0.0, 1.0)
    pol = str(polarity).lower()
    if pol == "dark":
        resp = dark_r
        used_pol = "dark"
    elif pol == "bright":
        resp = bright_r
        used_pol = "bright"
    elif pol == "abs":
        resp = np.maximum(dark_r, bright_r)
        used_pol = "abs"
    else:
        used_pol = "dark" if float(np.percentile(dark_r, 99.0)) >= float(np.percentile(bright_r, 99.0)) else "bright"
        resp = dark_r if used_pol == "dark" else bright_r

    resp = np.where(valid, resp, 0.0)
    peak = float(np.percentile(resp, 99.5))
    if peak < float(min_contrast):
        return {
            "found": False,
            "polarity": used_pol,
            "peak_contrast": round(peak, 4),
            "span_deg": 0.0,
            "radial_fill_ratio": 0.0,
        }

    thr = max(float(min_contrast), peak * float(threshold_frac))
    mask = resp >= thr
    # Collapse along radius for angular span, and along active angles for radial fill
    ang_active = mask.sum(axis=0) >= max(2, int(round(0.10 * len(rs))))
    ang_idx = np.nonzero(ang_active)[0]
    if len(ang_idx) < 3:
        return {
            "found": False,
            "polarity": used_pol,
            "peak_contrast": round(peak, 4),
            "span_deg": 0.0,
            "radial_fill_ratio": 0.0,
        }

    t_start = float(thetas_deg[int(ang_idx[0])])
    t_end = float(thetas_deg[int(ang_idx[-1])])
    span_deg = max(0.0, t_end - t_start)

    sub_mask = mask[:, ang_idx]
    rad_active = sub_mask.mean(axis=1) >= 0.06
    rad_idx = np.nonzero(rad_active)[0]
    if len(rad_idx) < 2:
        r_start, r_end = r_lo, r_hi
    else:
        r_start = float(rs[int(rad_idx[0])])
        r_end = float(rs[int(rad_idx[-1])])
    radial_fill = max(0.0, min(1.0, (r_end - r_start) / max(chan_w, 1e-5)))

    return {
        "found": True,
        "polarity": used_pol,
        "peak_contrast": round(peak, 4),
        "theta_start_deg": round(t_start, 2),
        "theta_end_deg": round(t_end, 2),
        "center_angle_deg": round(0.5 * (t_start + t_end), 2),
        "span_deg": round(span_deg, 2),
        "r_start_px": round(r_start, 2),
        "r_end_px": round(r_end, 2),
        "center_radius_px": round(0.5 * (r_start + r_end), 2),
        "radial_fill_ratio": round(radial_fill, 4),
    }


def fit_font_params_to_bbox(
    cur_w: float,
    cur_h: float,
    target_w: float,
    target_h: float,
    *,
    cur_size: float,
    cur_space_character: float = 1.0,
    min_space_character: float = 0.80,
    max_space_character: float = 2.20,
    char_count: int = 0,
) -> dict[str, float]:
    """Solve exact Blender `FONT` `(size, space_character, scale_x)` to match a reference-measured bbox 1:1.

    Given an evaluated 3D `FONT` object's current `(cur_w, cur_h)` and the target `(target_w, target_h)`
    measured from the registered reference photo:
      1. Locks vertical cap height via `new_size = cur_size * (target_h / cur_h)`.
      2. Adjusts `space_character` (tracking) within `[min_space_character, max_space_character]` to hit `target_w`.
      3. Emits a residual `scale_x` (`1.0` whenever tracking alone reaches `target_w`) if glyph aspect differs.
    """
    cw = max(float(cur_w), 1e-6)
    ch = max(float(cur_h), 1e-6)
    tw = max(float(target_w), 1e-6)
    th = max(float(target_h), 1e-6)

    h_ratio = th / ch
    new_size = float(cur_size) * h_ratio
    scaled_w = cw * h_ratio
    w_ratio = tw / max(scaled_w, 1e-6)

    if int(char_count) > 1:
        # Approximate advance contribution: (N - 1) inter-character strides scale linearly with space_character,
        # while the last glyph width (~1/N) stays fixed at new_size.
        n = float(char_count)
        adv_frac = (n - 1.0) / n
        desired_stride_mult = max(0.25, (w_ratio - (1.0 - adv_frac)) / max(adv_frac, 1e-4))
        raw_spacing = float(cur_space_character) * desired_stride_mult
    else:
        raw_spacing = float(cur_space_character) * w_ratio

    new_spacing = max(float(min_space_character), min(float(max_space_character), raw_spacing))
    if int(char_count) > 1:
        n = float(char_count)
        adv_frac = (n - 1.0) / n
        achieved_w_mult = (1.0 - adv_frac) + adv_frac * (new_spacing / max(float(cur_space_character), 1e-6))
    else:
        achieved_w_mult = new_spacing / max(float(cur_space_character), 1e-6)

    pred_w_after_spacing = scaled_w * achieved_w_mult
    scale_x = tw / max(pred_w_after_spacing, 1e-6)
    return {
        "size": round(new_size, 6),
        "space_character": round(new_spacing, 4),
        "scale_x": round(scale_x, 4),
        "predicted_w": round(pred_w_after_spacing * scale_x, 6),
        "predicted_h": round(ch * h_ratio, 6),
    }


def audit_3d_overlay_vs_reference(
    ref_img_or_path: str | Path | np.ndarray | Any,
    render_img_or_path: str | Path | np.ndarray | Any,
    regions: list[dict[str, Any]],
    *,
    out_diff_path: str | Path | None = None,
    max_center_err_pct: float = 4.5,
    max_size_err_pct: float = 8.5,
    max_span_err_deg: float = 10.0,
    max_radial_fill_err_pct: float = 14.0,
) -> dict[str, Any]:
    """Hard quantitative + 4-panel Ghost/Red-Cyan Diff QA audit for 3D overlays (text/arcs/stars) vs reference photo.

    Both `ref_img_or_path` and `render_img_or_path` MUST frame the exact same 1:1 registered bounding rect
    (if dimensions differ, `render` is resized to `ref` resolution automatically).

    Each item in `regions` is a dict:
      - `kind == "bbox"`: `{"name": "TEXAS", "kind": "bbox", "roi": (x0, y0, x1, y1), "polarity": "dark"}`
      - `kind == "arc"`:  `{"name": "HEADER", "kind": "arc", "center_xy": (cx, cy), "r_inner_px": r0, "r_outer_px": r1, "angle_range_deg": (170, 370), "polarity": "abs"}`

    Returns `{"passed": bool, "errors": [...], "regions": {...}, "diff_path": ...}`.
    """
    ref_gray = _load_gray_float01(ref_img_or_path)
    ren_gray_raw = _load_gray_float01(render_img_or_path)
    rh, rw = ref_gray.shape[:2]
    ren_gray = _resize_2d_float(ren_gray_raw, rw, rh) if ren_gray_raw.shape[:2] != (rh, rw) else ren_gray_raw

    errors: list[str] = []
    report_regions: dict[str, dict[str, Any]] = {}

    for reg in regions:
        name = str(reg.get("name", "region"))
        kind = str(reg.get("kind", "bbox")).lower()
        pol = str(reg.get("polarity", "auto"))

        if kind == "bbox":
            roi = tuple(reg["roi"])
            m_ref = measure_reference_element_bbox(ref_gray, roi, polarity=pol)
            m_ren = measure_reference_element_bbox(ren_gray, roi, polarity=pol)
            reg_errs: list[str] = []
            if not m_ref.get("found"):
                reg_errs.append(f"{name}: reference feature not detected inside ROI {roi}")
            if not m_ren.get("found"):
                reg_errs.append(f"{name}: rendered 3D overlay not detected inside ROI {roi}")

            metrics: dict[str, Any] = {"kind": "bbox", "ref": m_ref, "render": m_ren}
            if m_ref.get("found") and m_ren.get("found"):
                dcx_pct = abs(m_ren["center_rel"][0] - m_ref["center_rel"][0]) * 100.0
                dcy_pct = abs(m_ren["center_rel"][1] - m_ref["center_rel"][1]) * 100.0
                w_err_pct = abs(m_ren["width_px"] - m_ref["width_px"]) / max(m_ref["width_px"], 1.0) * 100.0
                h_err_pct = abs(m_ren["height_px"] - m_ref["height_px"]) / max(m_ref["height_px"], 1.0) * 100.0
                metrics.update({
                    "center_dx_pct": round(dcx_pct, 2),
                    "center_dy_pct": round(dcy_pct, 2),
                    "width_err_pct": round(w_err_pct, 2),
                    "height_err_pct": round(h_err_pct, 2),
                })
                if max(dcx_pct, dcy_pct) > float(max_center_err_pct):
                    reg_errs.append(
                        f"{name}: center drift dx={dcx_pct:.1f}% dy={dcy_pct:.1f}% > {max_center_err_pct:.1f}% "
                        f"(ref={m_ref['center_rel']} vs render={m_ren['center_rel']})"
                    )
                if w_err_pct > float(max_size_err_pct):
                    reg_errs.append(
                        f"{name}: width error {w_err_pct:.1f}% > {max_size_err_pct:.1f}% "
                        f"(ref={m_ref['width_px']:.1f}px vs render={m_ren['width_px']:.1f}px)"
                    )
                if h_err_pct > float(max_size_err_pct):
                    reg_errs.append(
                        f"{name}: height error {h_err_pct:.1f}% > {max_size_err_pct:.1f}% "
                        f"(ref={m_ref['height_px']:.1f}px vs render={m_ren['height_px']:.1f}px)"
                    )
            metrics["passed"] = len(reg_errs) == 0
            metrics["errors"] = reg_errs
            errors.extend(reg_errs)
            report_regions[name] = metrics

        elif kind == "arc":
            cxy = tuple(reg["center_xy"])
            r0 = float(reg["r_inner_px"])
            r1 = float(reg["r_outer_px"])
            arange = tuple(reg.get("angle_range_deg", (170.0, 370.0)))
            m_ref = measure_reference_arc_band(ref_gray, cxy, r0, r1, angle_range_deg=arange, polarity=pol)
            m_ren = measure_reference_arc_band(ren_gray, cxy, r0, r1, angle_range_deg=arange, polarity=pol)
            reg_errs = []
            if not m_ref.get("found"):
                reg_errs.append(f"{name}: reference arc feature not detected in annulus r=[{r0:.1f},{r1:.1f}]")
            if not m_ren.get("found"):
                reg_errs.append(f"{name}: rendered arc feature not detected in annulus r=[{r0:.1f},{r1:.1f}]")

            metrics = {"kind": "arc", "ref": m_ref, "render": m_ren}
            if m_ref.get("found") and m_ren.get("found"):
                span_err = abs(m_ren["span_deg"] - m_ref["span_deg"])
                center_ang_err = abs(m_ren["center_angle_deg"] - m_ref["center_angle_deg"])
                fill_err_pct = abs(m_ren["radial_fill_ratio"] - m_ref["radial_fill_ratio"]) * 100.0
                metrics.update({
                    "span_err_deg": round(span_err, 2),
                    "center_angle_err_deg": round(center_ang_err, 2),
                    "radial_fill_err_pct": round(fill_err_pct, 2),
                })
                if span_err > float(max_span_err_deg):
                    reg_errs.append(
                        f"{name}: arc span error {span_err:.1f} deg > {max_span_err_deg:.1f} deg "
                        f"(ref={m_ref['span_deg']:.1f} deg vs render={m_ren['span_deg']:.1f} deg)"
                    )
                if fill_err_pct > float(max_radial_fill_err_pct):
                    reg_errs.append(
                        f"{name}: radial channel fill error {fill_err_pct:.1f}% > {max_radial_fill_err_pct:.1f}% "
                        f"(ref={m_ref['radial_fill_ratio']*100:.1f}% vs render={m_ren['radial_fill_ratio']*100:.1f}%)"
                    )
            metrics["passed"] = len(reg_errs) == 0
            metrics["errors"] = reg_errs
            errors.extend(reg_errs)
            report_regions[name] = metrics
        else:
            errors.append(f"{name}: unsupported audit region kind {kind!r}")

    saved_diff: str | None = None
    if out_diff_path is not None and Image is not None and ImageDraw is not None:
        ref_rgb = _load_rgb_u8(ref_img_or_path)
        ren_rgb_raw = _load_rgb_u8(render_img_or_path)
        if ren_rgb_raw.shape[:2] != (rh, rw):
            ren_rgb = np.asarray(
                Image.fromarray(ren_rgb_raw, mode="RGB").resize((rw, rh), Image.Resampling.LANCZOS),
                dtype=np.uint8,
            )
        else:
            ren_rgb = ren_rgb_raw

        # Build 4-panel 1:1 Ghost + Red/Cyan Edge Diff sheet
        p_ref = Image.fromarray(ref_rgb, mode="RGB")
        p_ren = Image.fromarray(ren_rgb, mode="RGB")
        ghost = np.clip(0.5 * ref_rgb.astype(np.float32) + 0.5 * ren_rgb.astype(np.float32), 0, 255).astype(np.uint8)
        p_ghost = Image.fromarray(ghost, mode="RGB")

        # High-pass local contrast edges: Red = Ref only, Cyan = Render only, White/Grey = Aligned
        ref_hp = np.abs(ref_gray - _gaussian_blur_2d_np(ref_gray, 5.0))
        ren_hp = np.abs(ren_gray - _gaussian_blur_2d_np(ren_gray, 5.0))
        ref_e = np.clip(ref_hp / max(float(np.percentile(ref_hp, 98.5)), 1e-4), 0.0, 1.0)
        ren_e = np.clip(ren_hp / max(float(np.percentile(ren_hp, 98.5)), 1e-4), 0.0, 1.0)
        diff_rgb = np.zeros((rh, rw, 3), dtype=np.uint8)
        diff_rgb[:, :, 0] = np.clip(ref_e * 255.0, 0, 255).astype(np.uint8)
        diff_rgb[:, :, 1] = np.clip(ren_e * 255.0, 0, 255).astype(np.uint8)
        diff_rgb[:, :, 2] = np.clip(ren_e * 255.0, 0, 255).astype(np.uint8)
        p_diff = Image.fromarray(diff_rgb, mode="RGB")

        d_ref = ImageDraw.Draw(p_ref)
        d_ren = ImageDraw.Draw(p_ren)
        d_gh = ImageDraw.Draw(p_ghost)
        for name, m in report_regions.items():
            if m.get("kind") == "bbox":
                if m["ref"].get("found"):
                    b = m["ref"]["pixel_bbox"]
                    d_ref.rectangle(b, outline=(60, 240, 90), width=2)
                    d_gh.rectangle(b, outline=(60, 240, 90), width=2)
                if m["render"].get("found"):
                    b = m["render"]["pixel_bbox"]
                    d_ren.rectangle(b, outline=(60, 210, 255), width=2)
                    d_gh.rectangle(b, outline=(60, 210, 255), width=2)

        hdr = 28
        gap = 8
        sheet_w = rw * 2 + gap * 3
        sheet_h = (rh + hdr) * 2 + gap * 3
        sheet = Image.new("RGB", (sheet_w, sheet_h), (20, 22, 26))
        ds = ImageDraw.Draw(sheet)
        panels = [
            (0, 0, "1. REGISTERED REF (Green = Target BBox)", p_ref),
            (1, 0, "2. WORKSPACE RENDER (Cyan = Render BBox)", p_ren),
            (0, 1, "3. 50/50 GHOST OVERLAY (Green=Ref, Cyan=Render)", p_ghost),
            (1, 1, f"4. RED/CYAN DIFF ({'PASS' if not errors else f'FAIL: {len(errors)} err'})", p_diff),
        ]
        for col, row, title, im in panels:
            px = gap + col * (rw + gap)
            py = gap + row * (rh + hdr + gap)
            ds.rectangle([px, py, px + rw, py + hdr], fill=(32, 36, 44))
            ds.text((px + 8, py + 7), title, fill=(235, 240, 245))
            sheet.paste(im, (px, py + hdr))

        out_p = Path(out_diff_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out_p)
        saved_diff = str(out_p)

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "regions": report_regions,
        "diff_path": saved_diff,
    }


# =============================================================================
# 7. ZERO-STRETCH ISOTROPIC SIDE-STRIP UV UNWRAPPING & TEXEL-DENSITY BALANCE AUDITS
# =============================================================================
def compute_polygon_uv_stretch_ratio(
    verts_3d: list[tuple[float, float, float]],
    uvs_2d: list[tuple[float, float]],
) -> float:
    """Compute anisotropic UV stretch ratio (`max(uv/world) / min(uv/world)`) across a polygon's edges.

    Returns `1.0` for perfectly isotropic 1:1 conformal UVs; values `> 2.2` indicate visible directional
    texture streaking (e.g., long perimeter rims or thin step walls squashed into tall strips).
    """
    n = min(len(verts_3d), len(uvs_2d))
    if n < 3:
        return 1.0
    ratios: list[float] = []
    for i in range(n):
        j = (i + 1) % n
        dx = float(verts_3d[j][0]) - float(verts_3d[i][0])
        dy = float(verts_3d[j][1]) - float(verts_3d[i][1])
        dz = float(verts_3d[j][2]) - float(verts_3d[i][2])
        d3 = (dx * dx + dy * dy + dz * dz) ** 0.5
        du = float(uvs_2d[j][0]) - float(uvs_2d[i][0])
        dv = float(uvs_2d[j][1]) - float(uvs_2d[i][1])
        d2 = (du * du + dv * dv) ** 0.5
        if d3 > 1e-5 and d2 > 1e-7:
            ratios.append(d2 / d3)
    if len(ratios) < 2:
        return 1.0
    return float(max(ratios) / max(min(ratios), 1e-9))


def unwrap_side_strip_isotropic(
    bm: Any,
    uv_layer: Any,
    faces_list: list[Any],
    *,
    u_start: float,
    u_end: float,
    v_start: float,
    uv_per_m: float,
    min_dv: float = 0.0024,
    row_gap_v: float = 0.0065,
    chain_gap_u: float = 0.007,
) -> float:
    """Unroll thin perimeter rims or step-wall quads into multi-row 1:1 isotropic UV strips (ZERO stretch!).

    Instead of crushing a 4 m x 22 mm perimeter rim into a single tall ribbon (25x-150x stretch), wraps
    connected edge chains cleanly across rows at exact `uv_per_m` in BOTH U and V. Returns the next free V.
    """
    _require_bpy()
    if not faces_list:
        return float(v_start)
    fset = set(faces_list)
    adj: dict[Any, list[Any]] = {f: [] for f in faces_list}
    for f in faces_list:
        for e in f.edges:
            if abs(e.verts[0].co.z - e.verts[1].co.z) > 1e-4:
                for nf in e.link_faces:
                    if nf in fset and nf is not f:
                        adj[f].append(nf)

    visited: set[Any] = set()
    chains: list[list[Any]] = []
    for f in faces_list:
        if f in visited:
            continue
        comp: list[Any] = []
        q = [f]
        seen = {f}
        while q:
            cur = q.pop(0)
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    q.append(nb)
        start = next((c for c in comp if len(adj[c]) <= 1), comp[0])
        ordered: list[Any] = []
        cur = start
        while cur is not None and cur not in visited:
            visited.add(cur)
            ordered.append(cur)
            cur = next((nb for nb in adj[cur] if nb not in visited), None)
        for c in comp:
            if c not in visited:
                visited.add(c)
                ordered.append(c)
        chains.append(ordered)

    def _quad_dims(f: Any) -> tuple[float, float, float, float]:
        zs = [float(v.co.z) for v in f.verts]
        zmin, zmax = min(zs), max(zs)
        zspan = max(zmax - zmin, 1e-5)
        lo_vs = [v for v in f.verts if v.co.z <= 0.5 * (zmin + zmax)]
        if len(lo_vs) >= 2:
            xy_len = ((lo_vs[1].co.x - lo_vs[0].co.x) ** 2 + (lo_vs[1].co.y - lo_vs[0].co.y) ** 2) ** 0.5
        else:
            xy_len = max(1e-4, float(f.calc_area()) / zspan)
        return max(xy_len, 1e-5), zspan, zmin, zmax

    cur_u = float(u_start)
    cur_v = float(v_start)
    cur_row_dv = 0.0
    for ci, ch in enumerate(chains):
        if ci > 0 and cur_u > float(u_start):
            cur_u += float(chain_gap_u)
        prev_right_xy: tuple[float, float] | None = None
        for fi, f in enumerate(ch):
            xy_len, zspan, zmin, zmax = _quad_dims(f)
            du = xy_len * float(uv_per_m)
            dv = max(float(min_dv), zspan * float(uv_per_m))
            if cur_u + du > float(u_end) and cur_u > float(u_start):
                cur_v += cur_row_dv + float(row_gap_v)
                cur_u = float(u_start)
                cur_row_dv = 0.0
                prev_right_xy = None
            f_u0, f_u1 = cur_u, cur_u + du
            f_v0, f_v1 = cur_v, cur_v + dv
            cur_u = f_u1
            cur_row_dv = max(cur_row_dv, dv)

            xy_pts: list[tuple[float, float]] = []
            for v in f.verts:
                p = (round(float(v.co.x), 5), round(float(v.co.y), 5))
                if p not in xy_pts:
                    xy_pts.append(p)
            if len(xy_pts) >= 2:
                pA, pB = xy_pts[0], xy_pts[1]
                if prev_right_xy is not None:
                    dA = ((pA[0] - prev_right_xy[0]) ** 2 + (pA[1] - prev_right_xy[1]) ** 2) ** 0.5
                    dB = ((pB[0] - prev_right_xy[0]) ** 2 + (pB[1] - prev_right_xy[1]) ** 2) ** 0.5
                    if dB < dA:
                        pA, pB = pB, pA
                elif fi + 1 < len(ch):
                    nxt_xy = {(round(float(v.co.x), 5), round(float(v.co.y), 5)) for v in ch[fi + 1].verts}
                    if pA in nxt_xy and pB not in nxt_xy:
                        pA, pB = pB, pA
                prev_right_xy = pB
                for lp in f.loops:
                    pxy = (round(float(lp.vert.co.x), 5), round(float(lp.vert.co.y), 5))
                    dA = ((pxy[0] - pA[0]) ** 2 + (pxy[1] - pA[1]) ** 2) ** 0.5
                    dB = ((pxy[0] - pB[0]) ** 2 + (pxy[1] - pB[1]) ** 2) ** 0.5
                    u_val = f_u0 if dA <= dB else f_u1
                    v_val = f_v0 + ((float(lp.vert.co.z) - zmin) / zspan) * (f_v1 - f_v0)
                    lp[uv_layer].uv = (u_val, v_val)
            else:
                for li, lp in enumerate(f.loops):
                    u_val = f_u0 if li in (0, 3) else f_u1
                    v_val = f_v0 + ((float(lp.vert.co.z) - zmin) / zspan) * (f_v1 - f_v0)
                    lp[uv_layer].uv = (u_val, v_val)
    return cur_v + cur_row_dv + float(row_gap_v)


def audit_uv_anisotropic_stretch(
    ob: Any,
    *,
    uv_name: str = "UVMap",
    max_stretch_ratio: float = 2.2,
    region_classifier: Callable[[Any], str] | None = None,
) -> dict[str, Any]:
    """Hard QA audit detecting stretched UV faces (e.g. 25x outer rims or 148x step-wall barcode streaks)."""
    _require_bpy()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    uv_layer = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.active
    if uv_layer is None:
        bm.free()
        return {"passed": False, "errors": [f"{ob.name}: missing UV layer '{uv_name}'"], "max_stretch": 0.0, "by_region": {}}

    by_reg: dict[str, float] = {}
    worst = 1.0
    stretched_faces = 0
    for f in bm.faces:
        v3 = [(float(lp.vert.co.x), float(lp.vert.co.y), float(lp.vert.co.z)) for lp in f.loops]
        u2 = [(float(lp[uv_layer].uv.x), float(lp[uv_layer].uv.y)) for lp in f.loops]
        st = compute_polygon_uv_stretch_ratio(v3, u2)
        rid = str(region_classifier(f)) if region_classifier else "all"
        by_reg[rid] = max(by_reg.get(rid, 1.0), st)
        if st > worst:
            worst = st
        if st > float(max_stretch_ratio):
            stretched_faces += 1
    bm.free()

    errors = [
        f"{ob.name}: region '{rid}' UV anisotropic stretch {val:.2f}x > {max_stretch_ratio:.2f}x"
        for rid, val in sorted(by_reg.items())
        if val > float(max_stretch_ratio)
    ]
    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "max_stretch": round(worst, 3),
        "stretched_faces": stretched_faces,
        "by_region": {k: round(v, 3) for k, v in sorted(by_reg.items())},
    }


def audit_region_texel_density_balance(
    ob: Any,
    region_classifier: Callable[[Any], str],
    *,
    uv_name: str = "UVMap",
    max_density_ratio: float = 2.5,
    min_area_3d: float = 0.05,
) -> dict[str, Any]:
    """Hard QA audit ensuring major secondary surfaces (like a monument/plaque back) are NOT starved of UV resolution.

    Compares linear texel density `sqrt(area_uv / area_3d)` across all regions with 3D area `>= min_area_3d`
    and fails if `max_density / min_density > max_density_ratio` (e.g., catches a 40x-starved back panel!).
    """
    _require_bpy()
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    uv_layer = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.active
    if uv_layer is None:
        bm.free()
        return {"passed": False, "errors": [f"{ob.name}: missing UV layer '{uv_name}'"], "regions": {}}

    acc: dict[str, list[float]] = {}
    for f in bm.faces:
        rid = str(region_classifier(f))
        a3 = float(f.calc_area())
        pts = [(float(lp[uv_layer].uv.x), float(lp[uv_layer].uv.y)) for lp in f.loops]
        a2 = 0.0
        for i in range(1, len(pts) - 1):
            a2 += abs((pts[i][0] - pts[0][0]) * (pts[i + 1][1] - pts[0][1]) - (pts[i + 1][0] - pts[0][0]) * (pts[i][1] - pts[0][1])) * 0.5
        cur = acc.setdefault(rid, [0.0, 0.0])
        cur[0] += a3
        cur[1] += a2
    bm.free()

    densities: dict[str, float] = {}
    report: dict[str, dict[str, float]] = {}
    for rid, (a3, a2) in sorted(acc.items()):
        dens = (a2 / max(a3, 1e-9)) ** 0.5 if a3 > 1e-9 else 0.0
        report[rid] = {"area_3d": round(a3, 5), "area_uv": round(a2, 5), "linear_uv_per_m": round(dens, 4)}
        if a3 >= float(min_area_3d):
            densities[rid] = dens

    errors: list[str] = []
    ratio = 1.0
    if len(densities) >= 2:
        hi_r = max(densities, key=densities.get)  # type: ignore[arg-type]
        lo_r = min(densities, key=densities.get)  # type: ignore[arg-type]
        ratio = densities[hi_r] / max(densities[lo_r], 1e-9)
        if ratio > float(max_density_ratio):
            errors.append(
                f"{ob.name}: texel density imbalance {ratio:.2f}x > {max_density_ratio:.2f}x "
                f"('{hi_r}'={densities[hi_r]:.3f} vs '{lo_r}'={densities[lo_r]:.3f} UV/m)"
            )
    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "density_ratio": round(ratio, 3),
        "regions": report,
    }


def check_uv_box_isolation(
    region_boxes: dict[str, tuple[float, float, float, float]],
    *,
    min_gap_uv: float = 0.008,
    ignore_pairs: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Pure-Python check verifying distinct material/elevation UV boxes never touch or overlap.

    Touching/overlapping distinct materials in UV space (e.g., raised border touching recessed panel or
    medallion ring touching medallion channel) causes 1-bit raster mask staircase teeth along curved edges.
    Each distinct material zone must be isolated by `>= min_gap_uv` so its entire padded box can be filled
    seamlessly with ZERO curved raster cutoff.
    """
    names = sorted(region_boxes.keys())
    ignored = {tuple(sorted(p)) for p in (ignore_pairs or set())}
    errors: list[str] = []
    pair_gaps: dict[str, float] = {}
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            a, b = names[i], names[j]
            if (a, b) in ignored:
                continue
            au0, av0, au1, av1 = region_boxes[a]
            bu0, bv0, bu1, bv1 = region_boxes[b]
            gap_u = max(bu0 - au1, au0 - bu1)
            gap_v = max(bv0 - av1, av0 - bv1)
            gap = max(gap_u, gap_v)
            pair_gaps[f"{a} <-> {b}"] = round(float(gap), 5)
            if gap < float(min_gap_uv):
                errors.append(
                    f"UV boxes '{a}' and '{b}' touch/overlap (gap={gap:.4f} < {min_gap_uv:.4f}) "
                    "-> will cause curved-edge staircase jaggies!"
                )
    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "min_gap_uv": float(min_gap_uv),
        "pair_gaps": pair_gaps,
    }


def audit_uv_material_island_isolation(
    ob: Any,
    region_classifier: Callable[[Any], str],
    *,
    uv_name: str = "UVMap",
    min_gap_uv: float = 0.008,
    ignore_pairs: set[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """Live Blender `bmesh` hard QA audit ensuring distinct material/elevation regions sit in isolated UV boxes."""
    boxes = collect_region_uv_boxes(ob, region_classifier, uv_name=uv_name)
    res = check_uv_box_isolation(boxes, min_gap_uv=min_gap_uv, ignore_pairs=ignore_pairs)
    res["boxes"] = {k: [round(x, 5) for x in v] for k, v in boxes.items()}
    return res


def audit_in_place_added_meshes(
    objs: list[Any],
    *,
    max_bvh_overlaps: int = 0,
    uv_name: str = "UVMap",
    check_inter_object_clipping: bool = True,
    check_seam_gaps: bool = True,
    check_datum_planarity: bool = True,
) -> dict[str, Any]:
    """Hard QA gate for architectural meshes modeled in-place inside a source `.blend` (doors,
    portal hoods, storefronts, thresholds, stairs, trim).

    Enforces:
      1. `vflib.integrity.audit_monolithic_welding` (`islands == 1`, `non_adjacent_bvh_overlaps == 0`,
         `non_manifold_edges == 0`, `boundary_edges == 0`, `ngons == 0`, `sliver_tris == 0`, `signed_volume > 0`).
      2. `vflib.integrity.audit_assembly_seam_gaps` (`0` unintended `0.08–15 mm` air gaps — exact `0.000 mm` snapped contact!).
      3. `vflib.integrity.audit_datum_planarity_and_coplanar_seams` (`0` unintentionally sloped/warped flat resting bottoms or micro-tilted datum faces!).
      4. `vflib.integrity.audit_pairwise_inter_object_clipping` (`0` gross volumetric clipping `> 8 mm`, allowing `0.000 mm` exact snapping & minor tuck!).
      5. `ZERO_UV == 0` on `uv_name` for every mesh.
    """
    _require_bpy()
    from . import integrity as vf_integrity

    weld_errors = vf_integrity.audit_monolithic_welding(objs, max_bvh_overlaps=max_bvh_overlaps)
    gap_errors = (
        vf_integrity.audit_assembly_seam_gaps(objs)
        if check_seam_gaps
        else []
    )
    datum_errors = (
        vf_integrity.audit_datum_planarity_and_coplanar_seams(objs)
        if check_datum_planarity
        else []
    )
    clip_errors = (
        vf_integrity.audit_pairwise_inter_object_clipping(objs)
        if check_inter_object_clipping
        else []
    )
    uv_errors: list[str] = []
    for ob in objs:
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        me = ob.data
        if uv_name not in me.uv_layers:
            uv_errors.append(f"'{ob.name}': missing UV layer '{uv_name}'")
            continue
        uvl = me.uv_layers[uv_name].data
        zero_uv = 0
        for p in me.polygons:
            pts = [uvl[li].uv for li in p.loop_indices]
            area2 = sum(
                pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                for i in range(len(pts))
            )
            if abs(area2) < 1e-10:
                zero_uv += 1
        if zero_uv > 0:
            uv_errors.append(f"'{ob.name}': {zero_uv} zero-area UV polygons on '{uv_name}'")

    all_errors = list(weld_errors) + list(gap_errors) + list(datum_errors) + list(clip_errors) + list(uv_errors)
    return {
        "passed": len(all_errors) == 0,
        "errors": all_errors,
        "weld_errors": weld_errors,
        "gap_errors": gap_errors,
        "datum_errors": datum_errors,
        "clip_errors": clip_errors,
        "uv_errors": uv_errors,
    }



