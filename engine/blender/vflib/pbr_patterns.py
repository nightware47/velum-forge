"""Universal Physical mm-Calibrated Micro-Pattern PBR Library (`vflib.pbr_patterns`).

Generates resolution-independent, physically calibrated 2D PBR texture maps (`Color` sRGB,
`Normal` OpenGL +X/+Y/+Z, `Roughness`, `Metalness`, `Height`) strictly parameterized in real
millimeters (`width_mm`, `height_mm`, `px_per_mm`, `weave_pitch_mm`, `stitch_pitch_mm`, `grain_mm`).

Key engineering guarantees (100% pure-Python + NumPy, optional Pillow):
  1. Works identically in offline `.venv` scripts AND inside Blender's Pillow-less bundled Python.
  2. Resolution-independent physical slope normals (`height_to_opengl_normal_mm`): Scharr 3x3
     gradient scaled by `px_per_mm` so a 0.35 mm bead tilts to the exact same normal angle at 1K,
     2K, or 4K, clamped cleanly to `max_tilt_deg`.
  3. Automatic Nyquist anti-moire guard (`nyquist_attenuation`): when `pitch_mm * px_per_mm < 3.2`,
     smoothly attenuates periodic waves and shifts relief into isotropic periodic micro-nap +
     roughness variance — zero diagonal twill moire aliasing on 1K UGC atlases, crisp weave at 2K.
  4. True periodic torus FBM + native 2x-SSAA generation downsampled via Lanczos (or pure-NumPy
     area-prefiltered bilinear) with tangent-space unit-normal renormalization (zero coarse-grid
     `resize()` blocks per Gotcha #22).
  5. Single-pass IEC 61966-2-1 sRGB encoding (zero double-gamma washout per Gotchas #2/#24),
     atomic fsync PNG writes (8-bit sRGB/Non-Color + optional 16-bit `Height.png`), RNM normal
     blending, gutter-bounded atlas composition, and built-in `velum_forge.pbr_audit` compliance.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import struct
import time
from typing import Any, Mapping
import zlib

import numpy as np

try:  # Optional Pillow (present in .venv; absent in Blender's bundled Python)
    from PIL import Image  # type: ignore
except ImportError:  # pragma: no cover
    Image = None  # type: ignore


# ---------------------------------------------------------------------------
# Color Space, Periodic Noise, Resampling & Atomic PNG Helpers (Pure NumPy)
# ---------------------------------------------------------------------------

def parse_hex_srgb(color: str | tuple[float, float, float] | list[float]) -> tuple[float, float, float]:
    """Parse `'#RRGGBB'` or `(r, g, b)` (either `0..1` float or `0..255` int) into `0..1` sRGB."""
    if isinstance(color, str):
        h = color.strip().lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) != 6:
            raise ValueError(f"Invalid hex color: {color!r}")
        return (
            int(h[0:2], 16) / 255.0,
            int(h[2:4], 16) / 255.0,
            int(h[4:6], 16) / 255.0,
        )
    vals = [float(c) for c in color[:3]]
    if max(vals) > 1.001:
        vals = [c / 255.0 for c in vals]
    return (
        max(0.0, min(1.0, vals[0])),
        max(0.0, min(1.0, vals[1])),
        max(0.0, min(1.0, vals[2])),
    )


def srgb_to_linear(arr: np.ndarray | float) -> np.ndarray:
    """IEC 61966-2-1 sRGB `[0..1]` -> scene-linear `[0..1]`."""
    a = np.clip(np.asarray(arr, dtype=np.float32), 0.0, 1.0)
    return np.where(a <= 0.04045, a / 12.92, np.power(np.maximum((a + 0.055) / 1.055, 1e-8), 2.4)).astype(np.float32)


def linear_to_srgb(arr: np.ndarray | float) -> np.ndarray:
    """Scene-linear `[0..1]` -> IEC 61966-2-1 sRGB `[0..1]`."""
    a = np.clip(np.asarray(arr, dtype=np.float32), 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-8), 1.0 / 2.4) - 0.055).astype(np.float32)


def _clamp_dielectric_linear_rgb(
    lin_rgb: np.ndarray,
    *,
    min_lum: float = 0.0024,
    max_lum: float = 0.84,
) -> np.ndarray:
    """Keep dielectric linear RGB strictly inside `pbr_audit.py` physical energy conservation bounds."""
    out = np.clip(np.asarray(lin_rgb, dtype=np.float32), 0.0, 1.0)
    lum = 0.2126 * out[..., 0] + 0.7152 * out[..., 1] + 0.0722 * out[..., 2]
    low = lum < float(min_lum)
    if np.any(low):
        scale_up = float(min_lum) / np.maximum(lum, 1e-5)
        boosted = np.clip(out * scale_up[..., None], 0.0, 1.0)
        # Handle pure black pixels (lum == 0) gracefully with neutral floor lift
        zero_m = lum <= 1e-5
        boosted = np.where(zero_m[..., None], float(min_lum), boosted)
        out = np.where(low[..., None], boosted, out)
    high = lum > float(max_lum)
    if np.any(high):
        scale_dn = float(max_lum) / np.maximum(lum, 1e-5)
        out = np.where(high[..., None], np.clip(out * scale_dn[..., None], 0.0, 1.0), out)
    return out.astype(np.float32)


def _smoothstep(edge0: float, edge1: float, x: np.ndarray | float) -> np.ndarray | float:
    span = max(float(edge1) - float(edge0), 1e-8)
    t = np.clip((np.asarray(x, dtype=np.float32) - float(edge0)) / span, 0.0, 1.0)
    res = t * t * (3.0 - 2.0 * t)
    if np.ndim(x) == 0:
        return float(res)
    return res.astype(np.float32)


def nyquist_attenuation(pitch_mm: float, px_per_mm: float, *, lo_px: float = 1.2, hi_px: float = 3.2) -> float:
    """Return `[0..1]` amplitude attenuation factor preventing moire aliasing when features drop below 3.2 px/cycle."""
    px_per_cycle = max(0.0, float(pitch_mm) * float(px_per_mm))
    return float(_smoothstep(lo_px, hi_px, px_per_cycle))


def _gaussian_blur_2d(arr: np.ndarray, sigma: float, *, periodic_x: bool = False, periodic_y: bool = False) -> np.ndarray:
    """Separable 2D Gaussian filter in pure NumPy supporting periodic wrap or edge clamping."""
    s = float(sigma)
    if s <= 0.12:
        return np.asarray(arr, dtype=np.float32).copy()
    rad = max(1, int(math.ceil(s * 3.0)))
    k_idx = np.arange(-rad, rad + 1, dtype=np.float32)
    kern = np.exp(-0.5 * (k_idx / s) ** 2)
    kern /= float(np.sum(kern))
    src = np.asarray(arr, dtype=np.float32)
    h, w = src.shape[:2]

    mode_x = "wrap" if periodic_x else "edge"
    mode_y = "wrap" if periodic_y else "edge"
    if src.ndim == 2:
        px = np.pad(src, ((0, 0), (rad, rad)), mode=mode_x)
        tmp = np.zeros_like(src, dtype=np.float32)
        for i, kv in enumerate(kern):
            tmp += float(kv) * px[:, i : i + w]
        py = np.pad(tmp, ((rad, rad), (0, 0)), mode=mode_y)
        out = np.zeros_like(src, dtype=np.float32)
        for i, kv in enumerate(kern):
            out += float(kv) * py[i : i + h, :]
        return out
    ch_out = np.empty_like(src, dtype=np.float32)
    for c in range(src.shape[2]):
        ch_out[..., c] = _gaussian_blur_2d(src[..., c], s, periodic_x=periodic_x, periodic_y=periodic_y)
    return ch_out


def _periodic_value_noise_2d(
    h: int,
    w: int,
    freq_x: int,
    freq_y: int,
    rng: np.random.Generator,
) -> np.ndarray:
    """C2-continuous quintic-interpolated periodic 2D lattice noise on `[0..1]` (exact torus wrap)."""
    fx = max(1, int(freq_x))
    fy = max(1, int(freq_y))
    grid = rng.random((fy, fx), dtype=np.float32)

    u = (np.arange(w, dtype=np.float32) / float(w)) * float(fx)
    v = (np.arange(h, dtype=np.float32) / float(h)) * float(fy)
    ix0 = np.floor(u).astype(np.int32) % fx
    iy0 = np.floor(v).astype(np.int32) % fy
    ix1 = (ix0 + 1) % fx
    iy1 = (iy0 + 1) % fy

    tx = u - np.floor(u)
    ty = v - np.floor(v)
    # Perlin quintic fade for smooth C2 derivatives (zero blocky grid artifacts!)
    sx = tx * tx * tx * (tx * (tx * 6.0 - 15.0) + 10.0)
    sy = ty * ty * ty * (ty * (ty * 6.0 - 15.0) + 10.0)

    c00 = grid[iy0[:, None], ix0[None, :]]
    c10 = grid[iy0[:, None], ix1[None, :]]
    c01 = grid[iy1[:, None], ix0[None, :]]
    c11 = grid[iy1[:, None], ix1[None, :]]

    top = c00 + (c10 - c00) * sx[None, :]
    bot = c01 + (c11 - c01) * sx[None, :]
    return (top + (bot - top) * sy[:, None]).astype(np.float32)


def _periodic_fbm_2d(
    h: int,
    w: int,
    width_mm: float,
    height_mm: float,
    feature_mm: float,
    *,
    octaves: int = 4,
    lacunarity: float = 2.0,
    gain: float = 0.52,
    seed: int = 42,
    aniso_x: float = 1.0,
    aniso_y: float = 1.0,
) -> np.ndarray:
    """Resolution-independent periodic torus FBM parameterized by real physical `feature_mm`."""
    rng = np.random.default_rng(int(seed))
    feat = max(float(feature_mm), 1e-4)
    base_fx = max(2, int(round((float(width_mm) / feat) * float(aniso_x))))
    base_fy = max(2, int(round((float(height_mm) / feat) * float(aniso_y))))

    # Cap octave frequency at Nyquist (<= dim/2) so FBM never aliases!
    max_fx = max(2, w // 2)
    max_fy = max(2, h // 2)

    acc = np.zeros((h, w), dtype=np.float32)
    amp = 1.0
    tot = 0.0
    for oct_i in range(max(1, int(octaves))):
        scale = float(lacunarity) ** oct_i
        fx = min(max_fx, max(2, int(round(base_fx * scale))))
        fy = min(max_fy, max(2, int(round(base_fy * scale))))
        acc += _periodic_value_noise_2d(h, w, fx, fy, rng) * amp
        tot += amp
        amp *= float(gain)
    return np.clip(acc / max(tot, 1e-6), 0.0, 1.0).astype(np.float32)


def _periodic_worley_2d(
    h: int,
    w: int,
    cells_x: int,
    cells_y: int,
    *,
    seed: int = 31,
    jitter: float = 0.78,
) -> tuple[np.ndarray, np.ndarray]:
    """Exact torus-periodic 2D Worley/Voronoi cellular field returning `(f1_dist, f2_minus_f1_edge)`."""
    cx = max(2, int(cells_x))
    cy = max(2, int(cells_y))
    rng = np.random.default_rng(int(seed))
    # Jittered feature points inside each cell in [0.5 - j/2, 0.5 + j/2]
    j = max(0.0, min(0.95, float(jitter)))
    px_off = 0.5 + (rng.random((cy, cx), dtype=np.float32) - 0.5) * j
    py_off = 0.5 + (rng.random((cy, cx), dtype=np.float32) - 0.5) * j

    u = (np.arange(w, dtype=np.float32) / float(w)) * float(cx)
    v = (np.arange(h, dtype=np.float32) / float(h)) * float(cy)
    ix = np.floor(u).astype(np.int32) % cx
    iy = np.floor(v).astype(np.int32) % cy
    fx = (u - np.floor(u))[None, :]
    fy = (v - np.floor(v))[:, None]

    f1 = np.full((h, w), 1e6, dtype=np.float32)
    f2 = np.full((h, w), 1e6, dtype=np.float32)

    for dy in (-1, 0, 1):
        ny = (iy + dy) % cy
        for dx in (-1, 0, 1):
            nx = (ix + dx) % cx
            rx = float(dx) + px_off[ny[:, None], nx[None, :]] - fx
            ry = float(dy) + py_off[ny[:, None], nx[None, :]] - fy
            d = np.sqrt(rx * rx + ry * ry)
            closer1 = d < f1
            f2 = np.where(closer1, f1, np.minimum(f2, d))
            f1 = np.where(closer1, d, f1)

    return np.clip(f1, 0.0, 1.5).astype(np.float32), np.clip(f2 - f1, 0.0, 1.5).astype(np.float32)


def _resize_float_2d(arr: np.ndarray, target_w: int, target_h: int) -> np.ndarray:
    """High-quality Lanczos (PIL) or area-prefiltered bilinear (pure NumPy) 2D float32 resize."""
    src = np.asarray(arr, dtype=np.float32)
    sh, sw = src.shape[:2]
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    if sw == tw and sh == th:
        return src.copy()
    if Image is not None:
        return np.asarray(
            Image.fromarray(src, mode="F").resize((tw, th), Image.Resampling.LANCZOS),
            dtype=np.float32,
        )
    # Pure-NumPy anti-aliased downsample / bilinear upsample
    work = src
    if sw > tw * 1.4 or sh > th * 1.4:
        sig = max(0.5, 0.38 * max(sw / float(tw), sh / float(th)))
        work = _gaussian_blur_2d(work, sig)
    ys = np.clip((np.arange(th, dtype=np.float32) + 0.5) * (sh / float(th)) - 0.5, 0.0, max(sh - 1.0, 0.0))
    xs = np.clip((np.arange(tw, dtype=np.float32) + 0.5) * (sw / float(tw)) - 0.5, 0.0, max(sw - 1.0, 0.0))
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, sh - 1)
    x1 = np.minimum(x0 + 1, sw - 1)
    wy = (ys - y0)[:, None]
    wx = (xs - x0)[None, :]
    top = work[y0][:, x0] * (1.0 - wx) + work[y0][:, x1] * wx
    bot = work[y1][:, x0] * (1.0 - wx) + work[y1][:, x1] * wx
    return (top * (1.0 - wy) + bot * wy).astype(np.float32)


def _resize_u8(arr: np.ndarray, target_w: int, target_h: int, *, is_normal: bool = False) -> np.ndarray:
    """Resize uint8 `(H, W)` or `(H, W, 3)` cleanly; re-normalizes tangent normals when `is_normal=True`."""
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    if arr.shape[1] == tw and arr.shape[0] == th:
        return arr.copy()
    if arr.ndim == 2:
        if Image is not None:
            return np.asarray(Image.fromarray(arr, mode="L").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.uint8)
        f = _resize_float_2d(arr.astype(np.float32) / 255.0, tw, th)
        return np.clip(f * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)

    if Image is not None:
        raw = np.asarray(Image.fromarray(arr, mode="RGB").resize((tw, th), Image.Resampling.LANCZOS), dtype=np.float32)
    else:
        raw = np.stack([_resize_float_2d(arr[..., c].astype(np.float32), tw, th) for c in range(3)], axis=-1)

    if is_normal:
        nvec = raw / 127.5 - 1.0
        nvec[..., 2] = np.maximum(nvec[..., 2], 0.05)
        nlen = np.sqrt(np.maximum(np.sum(nvec * nvec, axis=-1, keepdims=True), 1e-12))
        nvec /= nlen
        return np.clip((nvec * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return np.clip(raw + 0.5, 0.0, 255.0).astype(np.uint8)


def _write_png_stdlib(width: int, height: int, bit_depth: int, color_type: int, raw_rows: bytes) -> bytes:
    """Minimal RFC-2083 PNG encoder using Python stdlib `zlib` + `struct` (works inside Blender without PIL)."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    idat = zlib.compress(raw_rows, level=6)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _replace_with_retry(src: Path, dst: Path, *, retries: int = 6, delay_s: float = 0.25) -> None:
    """Atomic `os.replace` with `PermissionError` retry loop for cloud-synced folders (Gotcha #5)."""
    for attempt in range(max(1, int(retries))):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == retries - 1:
                raise
            time.sleep(delay_s)


def _atomic_save_u8_png(arr_u8: np.ndarray, path: str | Path) -> Path:
    """Atomically write an 8-bit grayscale (`L`) or RGB PNG via temp file + `os.fsync` + retry `os.replace`."""
    p = Path(path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".__vf_pat_{os.getpid()}_{p.name}")
    try:
        if Image is not None:
            mode = "L" if arr_u8.ndim == 2 else "RGB"
            Image.fromarray(arr_u8, mode=mode).save(tmp, format="PNG", compress_level=6)
        else:
            h, w = arr_u8.shape[:2]
            if arr_u8.ndim == 2:
                raw = b"".join(b"\x00" + arr_u8[y].tobytes() for y in range(h))
                png_b = _write_png_stdlib(w, h, 8, 0, raw)
            else:
                rgb = np.ascontiguousarray(arr_u8[..., :3], dtype=np.uint8)
                raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))
                png_b = _write_png_stdlib(w, h, 8, 2, raw)
            tmp.write_bytes(png_b)
        try:
            with open(tmp, "rb+") as fh:
                fh.flush()
                os.fsync(fh.fileno())
        except OSError:
            pass
        _replace_with_retry(tmp, p)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return p


def _atomic_save_u16_png(arr_01: np.ndarray, path: str | Path) -> Path:
    """Atomically write a 16-bit grayscale PNG (`I;16`) for Substance / Cycles height export."""
    p = Path(path).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    gray = arr_01[..., 0] if arr_01.ndim == 3 else arr_01
    u16 = np.clip(np.round(np.clip(gray, 0.0, 1.0) * 65535.0), 0, 65535).astype(np.uint16)
    tmp = p.with_name(f".__vf_pat16_{os.getpid()}_{p.name}")
    try:
        if Image is not None:
            Image.fromarray(u16).save(tmp, format="PNG")
        else:
            h, w = u16.shape[:2]
            be = u16.astype(">u2")
            raw = b"".join(b"\x00" + be[y].tobytes() for y in range(h))
            tmp.write_bytes(_write_png_stdlib(w, h, 16, 0, raw))
        try:
            with open(tmp, "rb+") as fh:
                fh.flush()
                os.fsync(fh.fileno())
        except OSError:
            pass
        _replace_with_retry(tmp, p)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return p


# ---------------------------------------------------------------------------
# Physical mm Height -> OpenGL Tangent Normal & RNM Normal Blending
# ---------------------------------------------------------------------------

def height_to_opengl_normal_mm(
    height_mm: np.ndarray,
    px_per_mm: float,
    *,
    max_tilt_deg: float = 65.0,
    tile_x: bool = True,
    tile_y: bool = True,
) -> np.ndarray:
    """Convert a real-millimeter heightfield into an OpenGL (`+X` right, `+Y` up, `+Z` out) uint8 normal map.

    Because the 3x3 isotropic Scharr gradient `dh/dpx` is multiplied by `px_per_mm`, a surface feature
    with a real physical slope (e.g. a 0.35 mm bead over 1.2 mm width) produces the EXACT SAME normal
    tilt angle whether baked at 1K, 2K, or 4K!
    """
    h_arr = np.asarray(height_mm, dtype=np.float32)
    pxm = max(float(px_per_mm), 1e-4)

    # Pad periodically along tiled axes so wrap seams have 0 normal discontinuity!
    p = np.pad(h_arr, ((0, 0), (1, 1)), mode="wrap" if tile_x else "edge")
    p = np.pad(p, ((1, 1), (0, 0)), mode="wrap" if tile_y else "edge")

    # 3x3 isotropic Scharr central difference (scale 1/32 gives exact derivative per pixel)
    dh_dx_px = (
        (3.0 * p[:-2, 2:] + 10.0 * p[1:-1, 2:] + 3.0 * p[2:, 2:])
        - (3.0 * p[:-2, :-2] + 10.0 * p[1:-1, :-2] + 3.0 * p[2:, :-2])
    ) / 32.0
    dh_dy_px = (
        (3.0 * p[2:, :-2] + 10.0 * p[2:, 1:-1] + 3.0 * p[2:, 2:])
        - (3.0 * p[:-2, :-2] + 10.0 * p[:-2, 1:-1] + 3.0 * p[:-2, 2:])
    ) / 32.0

    # Physical slopes dh/dx_mm and dh/dy_mm_up (image row y increases downward -> dy_up = -dy_img)
    # Surface z = h(x, y) has outward normal proportional to (-dh/dx, -dh/dy_up, +1) = (-dh/dx, +dh/dy_img, +1).
    nx = -dh_dx_px * pxm
    ny = +dh_dy_px * pxm

    max_slope = math.tan(math.radians(max(1.0, min(85.0, float(max_tilt_deg)))))
    mag = np.hypot(nx, ny)
    over = mag > max_slope
    if np.any(over):
        scale = max_slope / np.maximum(mag, 1e-8)
        nx = np.where(over, nx * scale, nx)
        ny = np.where(over, ny * scale, ny)

    nz = np.ones_like(nx, dtype=np.float32)
    inv_len = 1.0 / np.sqrt(np.maximum(nx * nx + ny * ny + nz * nz, 1e-12))
    nx *= inv_len
    ny *= inv_len
    nz *= inv_len

    out = np.empty((h_arr.shape[0], h_arr.shape[1], 3), dtype=np.uint8)
    out[..., 0] = np.clip((nx * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out[..., 1] = np.clip((ny * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out[..., 2] = np.clip((nz * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return out


def rnm_blend_normals(base_n_u8: np.ndarray, detail_n_u8: np.ndarray) -> np.ndarray:
    """Reoriented Normal Mapping (RNM) combining `base_n_u8` and `detail_n_u8` OpenGL uint8 normal maps."""
    b = np.asarray(base_n_u8, dtype=np.float64) / 127.5 - 1.0
    d = np.asarray(detail_n_u8, dtype=np.float64) / 127.5 - 1.0
    if d.shape[:2] != b.shape[:2]:
        d_u8 = _resize_u8(detail_n_u8, b.shape[1], b.shape[0], is_normal=True)
        d = d_u8.astype(np.float64) / 127.5 - 1.0

    tx, ty, tz = b[..., 0], b[..., 1], b[..., 2] + 1.0
    ux, uy, uz = -d[..., 0], -d[..., 1], d[..., 2]
    dot_tu = (tx * ux + ty * uy + tz * uz) / np.maximum(tz, 1e-6)
    rx = tx * dot_tu - ux
    ry = ty * dot_tu - uy
    rz = np.maximum(0.05, tz * dot_tu - uz)
    inv_len = 1.0 / np.sqrt(np.maximum(rx * rx + ry * ry + rz * rz, 1e-12))
    rx *= inv_len
    ry *= inv_len
    rz *= inv_len

    out = np.empty_like(base_n_u8, dtype=np.uint8)
    out[..., 0] = np.clip((rx * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out[..., 1] = np.clip((ry * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    out[..., 2] = np.clip((rz * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
    return out


# ---------------------------------------------------------------------------
# PBRPatternSet Data Container & Shared Finalization Pipeline
# ---------------------------------------------------------------------------

@dataclass
class PBRPatternSet:
    """Physically calibrated 5-channel PBR pattern output (all maps guaranteed aligned & PBR-compliant)."""

    color_srgb: np.ndarray      # (H, W, 3) uint8 sRGB (single gamma pass!)
    normal_opengl: np.ndarray   # (H, W, 3) uint8 OpenGL (+X right, +Y up, +Z out, unit-length)
    roughness: np.ndarray       # (H, W) uint8 Non-Color [0..255]
    metalness: np.ndarray       # (H, W) uint8 Non-Color [0..255] (bimodal-safe)
    height: np.ndarray          # (H, W) float32 [0..1] (16-bit Height.png / RNM ready)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def shape(self) -> tuple[int, int]:
        return (int(self.color_srgb.shape[0]), int(self.color_srgb.shape[1]))

    def to_linear_color(self) -> np.ndarray:
        """Return `(H, W, 3)` float32 scene-linear BaseColor in `[0..1]`."""
        return srgb_to_linear(self.color_srgb.astype(np.float32) / 255.0)

    def save_all(
        self,
        out_dir: str | Path,
        prefix: str,
        *,
        save_height_16bit: bool = False,
    ) -> dict[str, Path]:
        """Atomically save `Color`, `Normal`, `Roughness`, `Metalness` (and optional 16-bit `Height`)."""
        od = Path(out_dir).resolve()
        od.mkdir(parents=True, exist_ok=True)
        paths = {
            "Color": _atomic_save_u8_png(self.color_srgb, od / f"{prefix}_Color.png"),
            "Normal": _atomic_save_u8_png(self.normal_opengl, od / f"{prefix}_Normal.png"),
            "Roughness": _atomic_save_u8_png(self.roughness, od / f"{prefix}_Roughness.png"),
            "Metalness": _atomic_save_u8_png(self.metalness, od / f"{prefix}_Metalness.png"),
        }
        if save_height_16bit:
            paths["Height"] = _atomic_save_u16_png(self.height, od / f"{prefix}_Height.png")
        return paths


def _resolve_dims(width_mm: float, height_mm: float, px_per_mm: float, *, min_px: int = 32, max_px: int = 4096) -> tuple[int, int]:
    w = max(int(min_px), min(int(max_px), int(round(float(width_mm) * float(px_per_mm)))))
    h = max(int(min_px), min(int(max_px), int(round(float(height_mm) * float(px_per_mm)))))
    return h, w


def _finalize_pattern(
    *,
    color_lin_ss: np.ndarray,
    height_mm_ss: np.ndarray,
    rough_ss: np.ndarray,
    metal_ss: np.ndarray,
    out_h: int,
    out_w: int,
    px_per_mm_ss: float,
    max_tilt_deg: float,
    tile_x: bool,
    tile_y: bool,
    supersample: int,
    enforce_dielectric_bounds: bool = True,
    meta: dict[str, Any],
) -> PBRPatternSet:
    """Single-pass linear->sRGB + physical slope normal + 2x-SSAA Lanczos downsample + unit-normal renorm."""
    met_f = np.clip(np.asarray(metal_ss, dtype=np.float32), 0.0, 1.0)
    lin = np.clip(np.asarray(color_lin_ss, dtype=np.float32), 0.0, 1.0)

    if enforce_dielectric_bounds:
        dielectric_mask = met_f < 0.50
        if np.any(dielectric_mask):
            clamped = _clamp_dielectric_linear_rgb(lin, min_lum=0.0024, max_lum=0.84)
            lin = np.where(dielectric_mask[..., None], clamped, lin)

    # Ensure subtle physical micro-roughness breakup so `pbr_audit` never flags flat uniform plastic
    rgh_f = np.clip(np.asarray(rough_ss, dtype=np.float32), 0.02, 0.98)

    # Physical OpenGL tangent normal at supersampled resolution
    nrm_ss = height_to_opengl_normal_mm(
        height_mm_ss,
        px_per_mm_ss,
        max_tilt_deg=max_tilt_deg,
        tile_x=tile_x,
        tile_y=tile_y,
    )

    # Normalized [0..1] heightfield for 16-bit Height.png export
    h_min = float(np.min(height_mm_ss))
    h_max = float(np.max(height_mm_ss))
    if (h_max - h_min) > 1e-6:
        h_norm_ss = ((height_mm_ss - h_min) / (h_max - h_min)).astype(np.float32)
    else:
        h_norm_ss = np.full_like(height_mm_ss, 0.5, dtype=np.float32)

    # Single IEC 61966-2-1 sRGB encode (after optional SSAA linear downsample for physically accurate AA!)
    ss = max(1, int(supersample))
    if ss > 1 and (lin.shape[0] != out_h or lin.shape[1] != out_w):
        lin_ds = np.stack([_resize_float_2d(lin[..., c], out_w, out_h) for c in range(3)], axis=-1)
        srgb_u8 = np.clip(linear_to_srgb(lin_ds) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        nrm_u8 = _resize_u8(nrm_ss, out_w, out_h, is_normal=True)
        rgh_u8 = np.clip(_resize_float_2d(rgh_f, out_w, out_h) * 255.0 + 0.5, 5.0, 252.0).astype(np.uint8)
        met_u8 = np.clip(_resize_float_2d(met_f, out_w, out_h) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        h_out = np.clip(_resize_float_2d(h_norm_ss, out_w, out_h), 0.0, 1.0).astype(np.float32)
    else:
        srgb_u8 = np.clip(linear_to_srgb(lin) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        nrm_u8 = nrm_ss
        rgh_u8 = np.clip(rgh_f * 255.0 + 0.5, 5.0, 252.0).astype(np.uint8)
        met_u8 = np.clip(met_f * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        h_out = np.clip(h_norm_ss, 0.0, 1.0).astype(np.float32)

    return PBRPatternSet(
        color_srgb=srgb_u8,
        normal_opengl=nrm_u8,
        roughness=rgh_u8,
        metalness=met_u8,
        height=h_out,
        meta=dict(meta),
    )


def _coords_uv(h: int, w: int) -> tuple[np.ndarray, np.ndarray]:
    """Return periodic pixel-center `(u, v)` grids in `[0, 1)` where `v=1` is top row (`y=0`) and `v=0` is bottom."""
    u = (np.arange(w, dtype=np.float32) / float(w))[None, :]
    v = (1.0 - np.arange(h, dtype=np.float32) / float(h))[:, None]
    return u, v


# ---------------------------------------------------------------------------
# Family 1: Woven Textiles (Wool Serge/Twill, Ribbed Mohair, Bullion Braid, Canvas)
# ---------------------------------------------------------------------------

def woven_twill_serge(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#0B0E17",
    weave_pitch_mm: float = 0.65,
    twill_ratio: tuple[int, int] = (2, 2),
    wale_angle_deg: float = 60.0,
    nap_mm: float = 0.35,
    relief_mm: float = 0.06,
    roughness: float = 0.92,
    topstitch_v: float | None = None,
    stitch_pitch_mm: float = 2.2,
    supersample: int = 2,
    seed: int = 42,
) -> PBRPatternSet:
    """Physical mm tailored wool serge / twill fabric with automatic Nyquist anti-moire nap transition."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(weave_pitch_mm, px_per_mm)
    nx_cycles = max(1, int(round(float(width_mm) / max(float(weave_pitch_mm), 0.05))))
    tan_a = math.tan(math.radians(max(15.0, min(75.0, float(wale_angle_deg)))))
    ny_cycles = max(1, int(round((float(height_mm) / max(float(weave_pitch_mm), 0.05)) / max(tan_a, 0.25))))

    duty = float(twill_ratio[0]) / max(float(twill_ratio[0] + twill_ratio[1]), 1.0)
    twill_phase = (u * float(nx_cycles) + v * float(ny_cycles)) % 1.0
    twill_rib = np.sin(2.0 * math.pi * twill_phase) + 0.25 * np.cos(4.0 * math.pi * (twill_phase - 0.5 * duty))
    cross_yarn = np.cos(2.0 * math.pi * u * float(nx_cycles)) * np.cos(2.0 * math.pi * v * float(nx_cycles))

    # Periodic wool nap (smoothly takes over relief when twill is sub-Nyquist on 1K atlases!)
    nap_feat = max(float(nap_mm), 2.8 / max(float(px_per_mm), 0.1))
    nap = _periodic_fbm_2d(h, w, width_mm, height_mm, nap_feat, octaves=4, seed=seed)
    fine_fuzz = _periodic_fbm_2d(h, w, width_mm, height_mm, nap_feat * 0.55, octaves=3, seed=seed + 17)

    # Transfer attenuated periodic energy into soft isotropic wool felt nap (zero moire!)
    nap_amp = float(relief_mm) * (0.45 + 0.55 * (1.0 - att))
    h_mm = (
        0.5 * float(relief_mm)
        + float(relief_mm) * 0.42 * att * twill_rib
        + float(relief_mm) * 0.14 * att * cross_yarn
        + nap_amp * (nap - 0.5)
        + 0.30 * nap_amp * (fine_fuzz - 0.5)
    ).astype(np.float32)

    seam_mask = np.zeros((h, w), dtype=np.float32)
    tile_y = True
    if topstitch_v is not None:
        tile_y = False
        st_cycles = max(2, int(round(float(width_mm) / max(float(stitch_pitch_mm), 0.2))))
        dv_mm = (v - float(topstitch_v)) * float(height_mm)
        seam_groove = np.exp(-((dv_mm / 0.65) ** 2))
        stitch_dash = 0.5 + 0.5 * np.cos(2.0 * math.pi * u * float(st_cycles))
        h_mm = h_mm - float(relief_mm) * 2.2 * seam_groove * (0.45 + 0.55 * stitch_dash)
        seam_mask = seam_groove.astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    shade = (0.86 + 0.26 * nap + 0.14 * att * (0.5 + 0.5 * twill_rib) - 0.22 * seam_mask)
    col_lin = np.clip(base_lin[None, None, :] * shade[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) - 0.07 * nap + 0.06 * fine_fuzz - 0.08 * seam_mask, 0.68, 0.98)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=28.0,
        tile_x=True,
        tile_y=tile_y,
        supersample=ss,
        meta={
            "family": "woven_twill_serge",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "weave_pitch_mm": float(weave_pitch_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": tile_y,
            "specular_ior_level": 0.18,
        },
    )


def woven_ribbed_mohair(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#1C1714",
    rib_pitch_mm: float = 1.8,
    cord_aspect: float = 2.2,
    relief_mm: float = 0.35,
    roughness: float = 0.88,
    supersample: int = 2,
    seed: int = 55,
) -> PBRPatternSet:
    """Physical mm ribbed basketweave mohair band / grosgrain ribbon."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(rib_pitch_mm, px_per_mm)
    nx_pairs = max(1, int(round(float(width_mm) / max(float(rib_pitch_mm) * float(cord_aspect), 0.1))))
    ny_pairs = max(1, int(round(float(height_mm) / max(float(rib_pitch_mm) * 2.0, 0.1))))

    # Use periodic pixel-center phases `(u + 0.5/w)` / `(v + 0.5/h)` so cell seams never sit on row 0
    u_c = (np.arange(w, dtype=np.float32) + 0.5) / float(w)
    v_c = (1.0 - (np.arange(h, dtype=np.float32) + 0.5) / float(h))
    ux = (u_c * float(nx_pairs * 2))[None, :]
    vy = (v_c * float(ny_pairs * 2))[:, None]
    ix = np.floor(ux).astype(np.int32) % (nx_pairs * 2)
    iy = np.floor(vy).astype(np.int32) % (ny_pairs * 2)
    fx = ux % 1.0
    fy = vy % 1.0

    is_horiz = ((ix + iy) % 2) == 0
    horiz_cord = (np.sin(fy * math.pi) ** 0.52) * (0.85 + 0.15 * np.sin(fx * math.pi)) + 0.08 * np.sin(fy * math.pi * 5.0)
    vert_cord = (np.sin(fx * math.pi) ** 0.52) * (0.85 + 0.15 * np.sin(fy * math.pi)) + 0.08 * np.sin(fx * math.pi * 5.0)
    weave = np.where(is_horiz, horiz_cord, vert_cord)
    edge_x = np.clip(np.minimum(fx, 1.0 - fx) / 0.10, 0.0, 1.0)
    edge_y = np.clip(np.minimum(fy, 1.0 - fy) / 0.10, 0.0, 1.0)
    cell_mask = edge_x * edge_y

    fuzz = _periodic_fbm_2d(h, w, width_mm, height_mm, max(0.8, rib_pitch_mm * 0.6), octaves=4, seed=seed)
    h_norm = np.clip(0.10 + (0.84 * att) * weave * (0.30 + 0.70 * cell_mask) + (0.14 + 0.40 * (1.0 - att)) * (fuzz - 0.5), 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.45 + 1.15 * h_norm)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.08 - 0.16 * h_norm + 0.05 * (fuzz - 0.5), 0.62, 0.98)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=52.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "woven_ribbed_mohair",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "rib_pitch_mm": float(rib_pitch_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": True,
            "specular_ior_level": 0.22,
        },
    )


def woven_bullion_braid(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#D6A035",
    bg_hex: str = "#14110F",
    vellum_ribs: int = 6,
    stitch_pitch_mm: float = 2.8,
    sawtooth_depth_frac: float = 0.15,
    relief_mm: float = 0.45,
    roughness: float = 0.58,
    metallic: float = 0.06,
    supersample: int = 2,
    seed: int = 19,
) -> PBRPatternSet:
    """Physical mm X-tileable woven two-vellum gold/bullion braid with crisp lower sawtooth stitch-teeth."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att_rib = nyquist_attenuation(float(height_mm) / max(int(vellum_ribs), 1), px_per_mm)
    att_tooth = nyquist_attenuation(stitch_pitch_mm, px_per_mm)

    st_frac = max(0.0, min(0.30, float(sawtooth_depth_frac)))
    mid_v = st_frac + 0.5 * (1.0 - st_frac)
    lower_dome = np.maximum(np.sin(np.clip((v - st_frac) / max(mid_v - st_frac, 0.05), 0.0, 1.0) * math.pi), 0.0) ** 0.30
    upper_dome = np.maximum(np.sin(np.clip((v - mid_v) / max(1.0 - mid_v, 0.05), 0.0, 1.0) * math.pi), 0.0) ** 0.30
    band_domes = np.maximum(lower_dome, upper_dome)

    long_ribs = 0.5 + 0.5 * np.sin(np.clip((v - st_frac) / max(1.0 - st_frac, 0.05), 0.0, 1.0) * 2.0 * math.pi * float(vellum_ribs))
    x_weave_n = max(4, int(round(float(width_mm) / max(float(stitch_pitch_mm) * 0.65, 0.2))))
    cross_weave = 0.5 + 0.5 * np.cos(u * 2.0 * math.pi * float(x_weave_n) + v * 2.0 * math.pi * float(vellum_ribs))
    soft_fold = 1.0 - 0.22 * np.exp(-((v - mid_v) / 0.024) ** 2)
    lower_seam = 1.0 - 0.18 * np.exp(-((v - (st_frac + 0.008)) / 0.016) ** 2)
    lace_body = (0.56 + 0.20 * band_domes + 0.16 * att_rib * long_ribs + 0.06 * att_tooth * cross_weave) * soft_fold * lower_seam

    if st_frac > 0.01:
        n_teeth = max(2, int(round(float(width_mm) / max(float(stitch_pitch_mm), 0.2))))
        t_phase = (u * float(n_teeth)) % 1.0
        tooth_dist = np.abs(t_phase - 0.5)
        v_tooth_norm = np.clip((st_frac + 0.015 - v) / max(st_frac, 0.02), 0.0, 1.0)
        half_w = 0.40 - 0.16 * v_tooth_norm
        tooth_x = np.clip((half_w - tooth_dist) / 0.08 + 0.5, 0.0, 1.0)
        tooth_v = np.clip((v - 0.010) / 0.018, 0.0, 1.0) * np.clip((st_frac + 0.020 - v) / 0.018, 0.0, 1.0)
        tooth_mask = tooth_x * tooth_v
    else:
        tooth_mask = np.zeros((h, w), dtype=np.float32)

    in_upper = np.clip((v - st_frac) / 0.018, 0.0, 1.0)
    braid_mask = np.maximum(in_upper, tooth_mask)

    fuzz = _periodic_fbm_2d(h, w, width_mm, height_mm, max(0.8, stitch_pitch_mm * 0.5), octaves=3, seed=seed)
    h_norm = np.where(in_upper > tooth_mask, lace_body * in_upper, 0.08 + 0.78 * tooth_mask)
    h_norm = np.clip(h_norm + (fuzz - 0.5) * 0.04 * braid_mask, 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    gold_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    bg_lin = srgb_to_linear(np.array(parse_hex_srgb(bg_hex), dtype=np.float32))
    braid_col = np.clip(gold_lin[None, None, :] * (0.68 + 0.58 * h_norm)[..., None], 0.0, 1.0)
    col_lin = bg_lin[None, None, :] * (1.0 - braid_mask[..., None]) + braid_col * braid_mask[..., None]

    rgh = np.clip((float(roughness) + 0.10 - 0.18 * h_norm) * braid_mask + 0.88 * (1.0 - braid_mask) + 0.04 * (fuzz - 0.5), 0.25, 0.96)
    # Enforce bimodal metallic safety (<= 0.08 satin nylon/rayon OR >= 0.85 real bullion metallic thread)
    eff_met = float(metallic)
    if 0.08 < eff_met < 0.85:
        eff_met = 0.06 if eff_met < 0.45 else 0.88
    met = np.where(braid_mask > 0.5, eff_met, 0.0).astype(np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=55.0,
        tile_x=True,
        tile_y=False,
        supersample=ss,
        meta={
            "family": "woven_bullion_braid",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "stitch_pitch_mm": float(stitch_pitch_mm),
            "nyquist_att": round(min(att_rib, att_tooth), 4),
            "tile_x": True,
            "tile_y": False,
            "specular_ior_level": 0.30,
        },
    )


def woven_canvas_linen(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#EAE4D8",
    stripe_hex: str | None = None,
    stripe_pitch_mm: float | None = None,
    weave_pitch_mm: float = 1.1,
    relief_mm: float = 0.14,
    roughness: float = 0.88,
    supersample: int = 2,
    seed: int = 21,
) -> PBRPatternSet:
    """Physical mm awning canvas / upholstery linen (tags `specular_ior_level=0.07` per Gotcha #12)."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(weave_pitch_mm, px_per_mm)
    nx_c = max(1, int(round(float(width_mm) / max(float(weave_pitch_mm), 0.1))))
    ny_c = max(1, int(round(float(height_mm) / max(float(weave_pitch_mm), 0.1))))

    warp = np.sin(2.0 * math.pi * u * float(nx_c))
    weft = np.sin(2.0 * math.pi * v * float(ny_c))
    plain_weave = 0.5 + 0.28 * att * (warp * weft) + 0.16 * att * (np.abs(warp) + np.abs(weft) - 1.0)
    slub = _periodic_fbm_2d(h, w, width_mm, height_mm, max(3.0, weave_pitch_mm * 3.5), octaves=4, seed=seed)
    h_norm = np.clip(plain_weave + (0.18 + 0.25 * (1.0 - att)) * (slub - 0.5), 0.04, 0.96)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.broadcast_to(base_lin[None, None, :], (h, w, 3)).copy()
    if stripe_hex is not None:
        sp_mm = float(stripe_pitch_mm) if stripe_pitch_mm else max(20.0, float(width_mm) * 0.25)
        n_str = max(1, int(round(float(width_mm) / max(sp_mm, 1.0))))
        st_m = _smoothstep(0.46, 0.54, (u * float(n_str)) % 1.0)
        str_lin = srgb_to_linear(np.array(parse_hex_srgb(stripe_hex), dtype=np.float32))
        col_lin = col_lin * (1.0 - st_m[..., None]) + str_lin[None, None, :] * st_m[..., None]

    col_lin = np.clip(col_lin * (0.86 + 0.26 * h_norm)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) - 0.08 * (h_norm - 0.5) + 0.06 * (slub - 0.5), 0.76, 0.98)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=35.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "woven_canvas_linen",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "weave_pitch_mm": float(weave_pitch_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": True,
            "specular_ior_level": 0.07,  # Gotcha #12 sky-glare matte canvas guard!
        },
    )


# ---------------------------------------------------------------------------
# Family 2: Leathers & Quilted Liners
# ---------------------------------------------------------------------------

def leather_patent_bound_welt(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#090B0E",
    welt_width_mm: float = 4.0,
    stitch_pitch_mm: float = 3.2,
    stitch_offset_mm: float = 2.4,
    stitch_relief_mm: float = 0.16,
    roughness_field: float = 0.055,
    roughness_stitch: float = 0.42,
    max_tilt_deg: float = 14.0,
    supersample: int = 2,
    seed: int = 88,
) -> PBRPatternSet:
    """Physical mm X-tileable glossy patent leather with bound outer welt & dotted perimeter stitching.

    Caps normal tilt at `max_tilt_deg=14.0` so glossy stitch dimples catch clean highlights without
    fish-eye mirror crater artifacts!
    """
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    v_mm = v * float(height_mm)
    welt_w = max(0.5, float(welt_width_mm))
    att = nyquist_attenuation(stitch_pitch_mm, px_per_mm)

    welt_body = np.clip(1.0 - ((v_mm - 0.5 * welt_w) / (0.5 * welt_w)) ** 2, 0.0, 1.0) * (v_mm <= welt_w)
    welt_groove = np.exp(-(((v_mm - (welt_w + 0.35)) / 0.42) ** 2))

    n_dots = max(2, int(round(float(width_mm) / max(float(stitch_pitch_mm), 0.3))))
    dot_phase = (u * float(n_dots)) % 1.0
    du = (dot_phase - 0.5) / 0.24
    dv = (v_mm - float(stitch_offset_mm)) / 0.65
    d2 = du * du + dv * dv
    dot_pit = np.exp(-d2 * 1.65) * att
    dot_rim = np.exp(-(((np.sqrt(d2) - 1.15) / 0.45) ** 2)) * att

    micro_grain = _periodic_fbm_2d(h, w, width_mm, height_mm, 1.8, octaves=3, seed=seed)
    h_mm = (
        0.40
        + 0.28 * welt_body
        - 0.22 * welt_groove
        - float(stitch_relief_mm) * 1.10 * dot_pit
        + float(stitch_relief_mm) * 0.72 * dot_rim
        + 0.018 * (micro_grain - 0.5)
    ).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(
        base_lin[None, None, :] * (0.85 + 0.30 * welt_body + 0.45 * dot_rim - 0.25 * dot_pit + 0.08 * micro_grain)[..., None],
        0.0,
        1.0,
    )
    # Subtle micro-orange-peel roughness variance on patent field + matte waxed thread stitches
    rgh = np.clip(
        float(roughness_field)
        + 0.032 * welt_body
        + 0.09 * welt_groove
        + (float(roughness_stitch) - float(roughness_field)) * dot_pit
        + 0.055 * (micro_grain - 0.5),
        0.03,
        0.72,
    )
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=float(max_tilt_deg),
        tile_x=True,
        tile_y=False,
        supersample=ss,
        meta={
            "family": "leather_patent_bound_welt",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "welt_width_mm": float(welt_width_mm),
            "stitch_pitch_mm": float(stitch_pitch_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": False,
            "specular_ior_level": 0.55,
        },
    )


def leather_pebbled_matte(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#261D19",
    grain_mm: float = 1.6,
    relief_mm: float = 0.18,
    roughness: float = 0.48,
    stitch_rows_v: tuple[float, ...] = (),
    stitch_pitch_mm: float = 3.0,
    supersample: int = 2,
    seed: int = 31,
) -> PBRPatternSet:
    """Physical mm pebbled / full-grain matte leather with optional perimeter stitch rows."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(grain_mm, px_per_mm)
    cx = max(2, min(w // 3, int(round(float(width_mm) / max(float(grain_mm), 0.15)))))
    cy = max(2, min(h // 3, int(round(float(height_mm) / max(float(grain_mm), 0.15)))))
    f1, edge = _periodic_worley_2d(h, w, cx, cy, seed=seed, jitter=0.82)
    pebble = _smoothstep(0.02, 0.26, edge) * (1.0 - 0.35 * np.clip(f1, 0.0, 1.0))

    fbm = _periodic_fbm_2d(h, w, width_mm, height_mm, max(3.5, grain_mm * 3.0), octaves=4, seed=seed + 13)
    h_norm = np.clip(0.28 + 0.56 * att * pebble + (0.20 + 0.32 * (1.0 - att)) * (fbm - 0.5), 0.03, 0.97)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    st_mask = np.zeros((h, w), dtype=np.float32)
    tile_y = True
    if stitch_rows_v:
        tile_y = False
        n_st = max(2, int(round(float(width_mm) / max(float(stitch_pitch_mm), 0.3))))
        st_pill = np.clip(1.0 - (np.abs(((u * float(n_st)) % 1.0) - 0.5) / 0.30) ** 2.4, 0.0, 1.0)
        for rv in stitch_rows_v:
            dv_mm = (v - float(rv)) * float(height_mm)
            groove = np.exp(-((dv_mm / 0.60) ** 2))
            thread = np.exp(-((dv_mm / 0.34) ** 2)) * st_pill
            h_mm = h_mm - 0.45 * float(relief_mm) * groove + 0.95 * float(relief_mm) * thread
            st_mask = np.maximum(st_mask, thread.astype(np.float32))

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.72 + 0.52 * h_norm + 0.25 * st_mask)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.14 * (1.0 - h_norm) + 0.08 * (fbm - 0.5) + 0.16 * st_mask, 0.24, 0.88)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=42.0,
        tile_x=True,
        tile_y=tile_y,
        supersample=ss,
        meta={
            "family": "leather_pebbled_matte",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "grain_mm": float(grain_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": tile_y,
            "specular_ior_level": 0.35,
        },
    )


def quilted_satin_liner(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#0C1226",
    diamond_pitch_mm: float = 18.0,
    stitch_pitch_mm: float = 2.4,
    puff_mm: float = 1.2,
    roughness: float = 0.44,
    supersample: int = 2,
    seed: int = 71,
) -> PBRPatternSet:
    """Physical mm XY-tileable diamond-quilted satin liner / upholstery."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(diamond_pitch_mm, px_per_mm)
    # Use integer diagonal frequency so rotated 45-deg diamonds wrap seamlessly on both X & Y!
    n_diag = max(2, int(round(float(max(width_mm, height_mm)) / max(float(diamond_pitch_mm), 1.0))))
    d1 = (u + v) * float(n_diag)
    d2 = (u - v) * float(n_diag)
    f1 = np.abs((d1 % 1.0) - 0.5) * 2.0
    f2 = np.abs((d2 % 1.0) - 0.5) * 2.0
    edge_d = np.minimum(f1, f2)
    puff = np.clip(edge_d, 0.0, 1.0) ** 0.55
    seam = np.exp(-((edge_d / 0.085) ** 2))
    st_mult = max(2, int(round(float(diamond_pitch_mm) / max(float(stitch_pitch_mm), 0.3))))
    dash = 0.5 + 0.5 * np.sin((d1 + d2) * math.pi * float(st_mult))
    sheen = _periodic_fbm_2d(h, w, width_mm, height_mm, max(3.0, diamond_pitch_mm * 0.4), octaves=3, seed=seed)

    h_norm = np.clip(0.26 + 0.60 * puff - 0.20 * seam + 0.10 * seam * dash + 0.06 * (sheen - 0.5), 0.02, 0.98)
    h_mm = (h_norm * float(puff_mm)).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.55 + 0.85 * h_norm)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.16 * seam - 0.14 * puff + 0.06 * (sheen - 0.5), 0.20, 0.84)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=48.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "quilted_satin_liner",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "diamond_pitch_mm": float(diamond_pitch_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": True,
            "specular_ior_level": 0.42,
        },
    )


# ---------------------------------------------------------------------------
# Family 3: Metals & Die-Struck / Engraved Relief
# ---------------------------------------------------------------------------

def metal_coated_finish(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    finish: str = "anodized",  # "anodized" | "cerakote" | "parkerized" | "blued"
    base_hex: str = "#22262C",
    grain_mm: float = 0.35,
    relief_mm: float = 0.025,
    roughness: float | None = None,
    metallic: float | None = None,
    edge_wear_mask: np.ndarray | None = None,
    supersample: int = 2,
    seed: int = 101,
) -> PBRPatternSet:
    """Physical mm firearm / CAD / hardware metal finish (`anodized`, `cerakote`, `parkerized`, `blued`)."""
    presets = {
        "anodized":   dict(r=0.34, m=0.88, g_mul=1.0, rel_mul=1.0),
        "cerakote":   dict(r=0.46, m=0.06, g_mul=1.4, rel_mul=1.3),
        "parkerized": dict(r=0.52, m=0.86, g_mul=1.8, rel_mul=1.7),
        "blued":      dict(r=0.22, m=0.94, g_mul=0.7, rel_mul=0.6),
    }
    key = str(finish or "anodized").strip().lower()
    cfg = presets.get(key, presets["anodized"])
    eff_r = float(roughness) if roughness is not None else cfg["r"]
    eff_m = float(metallic) if metallic is not None else cfg["m"]
    if 0.08 < eff_m < 0.85:
        eff_m = 0.06 if eff_m < 0.45 else 0.88

    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss

    eff_g = max(float(grain_mm) * cfg["g_mul"], 2.4 / max(float(px_per_mm), 0.1))
    bead = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_g, octaves=4, seed=seed)
    smudge = _periodic_fbm_2d(h, w, width_mm, height_mm, max(8.0, eff_g * 12.0), octaves=3, seed=seed + 29)
    h_mm = ((0.5 + 0.85 * (bead - 0.5) + 0.15 * (smudge - 0.5)) * float(relief_mm) * cfg["rel_mul"]).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.90 + 0.16 * bead + 0.08 * (smudge - 0.5))[..., None], 0.0, 1.0)
    rgh = np.clip(eff_r + 0.09 * (bead - 0.5) + 0.11 * (smudge - 0.5), 0.08, 0.88)
    met = np.full((h, w), eff_m, dtype=np.float32)

    if edge_wear_mask is not None:
        wm = np.clip(_resize_float_2d(np.asarray(edge_wear_mask, dtype=np.float32), w, h), 0.0, 1.0)
        bare_lin = np.array([0.48, 0.50, 0.53], dtype=np.float32)
        col_lin = col_lin * (1.0 - wm[..., None]) + bare_lin[None, None, :] * wm[..., None]
        rgh = rgh * (1.0 - wm) + 0.22 * wm
        met = np.where(wm > 0.5, 0.94, met)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=26.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "metal_coated_finish",
            "finish": key,
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "grain_mm": float(grain_mm),
            "tile_x": True,
            "tile_y": True,
        },
    )


def metal_brushed(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#C6CACE",
    scratch_pitch_mm: float = 0.22,
    scratch_length_mm: float = 18.0,
    angle_deg: float = 0.0,
    relief_mm: float = 0.022,
    roughness: float = 0.26,
    metallic: float = 0.96,
    supersample: int = 2,
    seed: int = 102,
) -> PBRPatternSet:
    """Physical mm directional brushed steel / aluminum / stainless finish."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss

    eff_pitch = max(float(scratch_pitch_mm), 2.2 / max(float(px_per_mm), 0.1))
    aniso = max(2.0, float(scratch_length_mm) / eff_pitch)
    # 0 deg = horizontal brush along X; 90 deg = vertical brush along Y
    vertical = (abs((float(angle_deg) % 180.0) - 90.0) < 45.0)
    if vertical:
        streak = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_pitch, octaves=4, seed=seed, aniso_x=1.0, aniso_y=1.0 / aniso)
    else:
        streak = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_pitch, octaves=4, seed=seed, aniso_x=1.0 / aniso, aniso_y=1.0)
    macro = _periodic_fbm_2d(h, w, width_mm, height_mm, max(12.0, scratch_length_mm), octaves=3, seed=seed + 19)

    h_mm = ((0.5 + 0.90 * (streak - 0.5) + 0.10 * (macro - 0.5)) * float(relief_mm)).astype(np.float32)
    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.90 + 0.20 * streak + 0.06 * (macro - 0.5))[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.14 * (streak - 0.5) + 0.06 * (macro - 0.5), 0.08, 0.72)
    met = np.full((h, w), max(0.85, min(1.0, float(metallic))), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=24.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "metal_brushed",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "scratch_pitch_mm": float(scratch_pitch_mm),
            "angle_deg": float(angle_deg),
            "tile_x": True,
            "tile_y": True,
        },
    )


def metal_knurling(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#26282C",
    kind: str = "diamond",  # "diamond" | "straight"
    pitch_mm: float = 1.2,
    depth_mm: float = 0.35,
    flat_top_frac: float = 0.22,
    roughness: float = 0.36,
    metallic: float = 0.90,
    supersample: int = 2,
    seed: int = 103,
) -> PBRPatternSet:
    """Physical mm precision diamond or straight machined metal knurling (weapon grips, dials, CAD fasteners)."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(pitch_mm, px_per_mm)
    nx_k = max(2, int(round(float(width_mm) / max(float(pitch_mm), 0.1))))
    ny_k = max(2, int(round(float(height_mm) / max(float(pitch_mm), 0.1))))

    if str(kind).strip().lower() == "straight":
        tri = 1.0 - np.abs(((u * float(nx_k)) % 1.0) * 2.0 - 1.0)
    else:
        n_d = max(2, int(round(0.5 * (nx_k + ny_k))))
        t1 = 1.0 - np.abs((((u + v) * float(n_d)) % 1.0) * 2.0 - 1.0)
        t2 = 1.0 - np.abs((((u - v) * float(n_d)) % 1.0) * 2.0 - 1.0)
        tri = np.minimum(t1, t2)

    cap = max(0.02, min(0.60, float(flat_top_frac)))
    knurl = np.clip(tri / (1.0 - cap), 0.0, 1.0)
    micro = _periodic_fbm_2d(h, w, width_mm, height_mm, max(0.6, pitch_mm * 0.6), octaves=3, seed=seed)
    h_norm = np.clip(0.08 + 0.88 * att * knurl + (0.06 + 0.24 * (1.0 - att)) * (micro - 0.5), 0.0, 1.0)
    h_mm = (h_norm * float(depth_mm)).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.45 + 0.80 * h_norm)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.24 * (1.0 - h_norm) + 0.05 * (micro - 0.5), 0.12, 0.82)
    met = np.full((h, w), max(0.85, min(1.0, float(metallic))) if float(metallic) >= 0.45 else 0.04, dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=58.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "metal_knurling",
            "kind": str(kind).strip().lower(),
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "pitch_mm": float(pitch_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": True,
        },
    )


def metal_die_struck_relief(
    relief_mask_01: np.ndarray,
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#EEDBA4",
    crevice_hex: str = "#5E4316",
    relief_depth_mm: float = 0.65,
    bevel_mm: float = 0.25,
    roughness_field: float = 0.03,
    roughness_crevice: float = 0.38,
    metallic: float = 0.99,
    cavity_darkening: float = 0.78,
    supersample: int = 2,
    seed: int = 77,
) -> PBRPatternSet:
    """Physical mm die-struck emblem / medallion / rollmark / engraved relief from any `[0..1]` mask."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    pxm_ss = float(px_per_mm) * ss

    src_m = np.asarray(relief_mask_01, dtype=np.float32)
    if src_m.ndim == 3:
        src_m = src_m[..., 0]
    if float(np.max(src_m)) > 1.5:
        src_m = src_m / 255.0
    m = np.clip(_resize_float_2d(src_m, w, h), 0.0, 1.0)

    # Physical bevel profile in millimeters
    sig_near = max(0.4, float(bevel_mm) * pxm_ss * 0.55)
    sig_wide = max(1.0, float(bevel_mm) * pxm_ss * 1.85)
    blur_near = _gaussian_blur_2d(m, sig_near, periodic_x=False, periodic_y=False)
    blur_wide = _gaussian_blur_2d(m, sig_wide, periodic_x=False, periodic_y=False)

    sculpted = np.clip(0.74 * m + 0.26 * blur_near, 0.0, 1.0)
    grain = _periodic_fbm_2d(h, w, width_mm, height_mm, max(0.4, bevel_mm * 1.4), octaves=3, seed=seed)
    h_mm = ((sculpted + 0.03 * (grain - 0.5) * np.clip(m * 2.0, 0.0, 1.0)) * float(relief_depth_mm)).astype(np.float32)

    # Burnished crevice contrast around raised features
    cavity_near = np.clip((blur_near - sculpted) * 5.2, 0.0, 1.0)
    cavity_halo = np.clip((blur_wide - sculpted) * 2.6, 0.0, 1.0) * (1.0 - 0.50 * m)
    ao_dark = np.clip(np.maximum(cavity_near, cavity_halo * 0.78) * float(cavity_darkening), 0.0, 1.0)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    crev_lin = srgb_to_linear(np.array(parse_hex_srgb(crevice_hex), dtype=np.float32))
    ridge_lift = 1.0 + 0.10 * np.clip((sculpted - 0.55) / 0.45, 0.0, 1.0)
    col_lin = np.clip(
        base_lin[None, None, :] * ridge_lift[..., None] * (1.0 - ao_dark[..., None])
        + crev_lin[None, None, :] * ao_dark[..., None],
        0.0,
        1.0,
    )

    rgh = np.clip(
        float(roughness_field)
        + (float(roughness_crevice) - float(roughness_field)) * np.maximum(ao_dark, 0.35 * (blur_near - sculpted > 0.01))
        + 0.06 * sculpted * (1.0 - 0.5 * sculpted)
        + 0.03 * (grain - 0.5),
        0.02,
        0.92,
    )
    eff_met = max(0.85, min(1.0, float(metallic))) if float(metallic) >= 0.45 else max(0.0, min(0.08, float(metallic)))
    met = np.full((h, w), eff_met, dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=pxm_ss,
        max_tilt_deg=60.0,
        tile_x=False,
        tile_y=False,
        supersample=ss,
        meta={
            "family": "metal_die_struck_relief",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "relief_depth_mm": float(relief_depth_mm),
            "tile_x": False,
            "tile_y": False,
        },
    )


# ---------------------------------------------------------------------------
# Family 4: Architectural Surfaces (Stucco, Masonry/Subway Tile, Concrete, Wood, Granite)
# ---------------------------------------------------------------------------

def arch_stucco_plaster(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#F2ECE2",
    trowel_mm: float = 180.0,
    sand_grain_mm: float = 2.8,
    relief_mm: float = 1.4,
    roughness: float = 0.78,
    supersample: int = 2,
    seed: int = 201,
) -> PBRPatternSet:
    """Physical mm architectural stucco / plaster with trowel sweeps & sand aggregate."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss

    trowel = _periodic_fbm_2d(h, w, width_mm, height_mm, max(20.0, float(trowel_mm)), octaves=4, seed=seed, aniso_x=0.65, aniso_y=1.25)
    sand_feat = max(float(sand_grain_mm), 2.4 / max(float(px_per_mm), 0.05))
    sand = _periodic_fbm_2d(h, w, width_mm, height_mm, sand_feat, octaves=4, seed=seed + 37)
    h_norm = np.clip(0.55 * trowel + 0.45 * sand, 0.0, 1.0)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.90 + 0.16 * trowel + 0.06 * (sand - 0.5))[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.14 * (sand - 0.5) - 0.08 * (trowel - 0.5), 0.55, 0.96)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=44.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "arch_stucco_plaster",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "trowel_mm": float(trowel_mm),
            "tile_x": True,
            "tile_y": True,
        },
    )


def arch_masonry_tile(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    tile_hex_a: str = "#F0EBE1",
    tile_hex_b: str = "#E4DDD0",
    grout_hex: str = "#A29A8E",
    tile_w_mm: float = 150.0,
    tile_h_mm: float = 75.0,
    grout_mm: float = 3.0,
    stagger: float = 0.5,
    relief_mm: float = 2.0,
    roughness_tile: float = 0.22,
    roughness_grout: float = 0.86,
    supersample: int = 2,
    seed: int = 202,
) -> PBRPatternSet:
    """Physical mm staggered ceramic subway tile / architectural brickwork (seamless XY tiling)."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    # Ensure even rows when staggered by 0.5 so vertical tiling wraps seamlessly!
    ny = max(2, int(round(float(height_mm) / max(float(tile_h_mm), 5.0))))
    if abs(float(stagger)) > 1e-3 and (ny % 2 != 0):
        ny += 1
    nx = max(1, int(round(float(width_mm) / max(float(tile_w_mm), 5.0))))

    vy = v * float(ny)
    row_idx = np.floor(vy).astype(np.int32)
    fy = vy % 1.0

    ux = u * float(nx) + (row_idx % 2) * float(stagger)
    col_idx = np.floor(ux).astype(np.int32) % nx
    fx = ux % 1.0

    gx_frac = min(0.25, max(0.015, float(grout_mm) / max(float(tile_w_mm), 1.0)))
    gy_frac = min(0.25, max(0.015, float(grout_mm) / max(float(tile_h_mm), 1.0)))
    dx_edge = np.minimum(fx, 1.0 - fx)
    dy_edge = np.minimum(fy, 1.0 - fy)
    bx = _smoothstep(gx_frac * 0.45, gx_frac * 1.25, dx_edge)
    by = _smoothstep(gy_frac * 0.45, gy_frac * 1.25, dy_edge)
    tile_mask = bx * by

    # Per-tile deterministic tint variation (periodic across wrapped tile indices)
    rng = np.random.default_rng(int(seed))
    tile_var = rng.random((ny, nx), dtype=np.float32)
    t_rand = tile_var[row_idx % ny, col_idx % nx]

    glaze = _periodic_fbm_2d(h, w, width_mm, height_mm, max(12.0, tile_h_mm * 0.35), octaves=3, seed=seed + 11)
    grout_n = _periodic_fbm_2d(h, w, width_mm, height_mm, max(2.0, grout_mm * 0.8), octaves=3, seed=seed + 23)

    h_norm = np.clip(0.12 + 0.80 * tile_mask + 0.04 * (glaze - 0.5) * tile_mask + 0.06 * (grout_n - 0.5) * (1.0 - tile_mask), 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    c_a = srgb_to_linear(np.array(parse_hex_srgb(tile_hex_a), dtype=np.float32))
    c_b = srgb_to_linear(np.array(parse_hex_srgb(tile_hex_b), dtype=np.float32))
    c_g = srgb_to_linear(np.array(parse_hex_srgb(grout_hex), dtype=np.float32))
    tile_col = c_a[None, None, :] * (1.0 - t_rand[..., None]) + c_b[None, None, :] * t_rand[..., None]
    tile_col *= (0.94 + 0.10 * glaze)[..., None]
    grout_col = c_g[None, None, :] * (0.86 + 0.24 * grout_n)[..., None]
    col_lin = np.clip(grout_col * (1.0 - tile_mask[..., None]) + tile_col * tile_mask[..., None], 0.0, 1.0)

    rgh = np.clip(
        float(roughness_grout) * (1.0 - tile_mask) + float(roughness_tile) * tile_mask + 0.05 * (glaze - 0.5),
        0.08,
        0.96,
    )
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=54.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "arch_masonry_tile",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "tile_w_mm": float(tile_w_mm),
            "tile_h_mm": float(tile_h_mm),
            "grout_mm": float(grout_mm),
            "tile_x": True,
            "tile_y": True,
        },
    )


def arch_brushed_concrete(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#B5B1AA",
    broom_pitch_mm: float = 3.5,
    aggregate_mm: float = 4.5,
    joint_grid_mm: float | None = None,
    relief_mm: float = 0.9,
    roughness: float = 0.84,
    supersample: int = 2,
    seed: int = 203,
) -> PBRPatternSet:
    """Physical mm broom-finished sidewalk / architectural poured concrete."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    eff_broom = max(float(broom_pitch_mm), 2.2 / max(float(px_per_mm), 0.05))
    broom = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_broom, octaves=3, seed=seed, aniso_x=0.12, aniso_y=1.0)
    agg = _periodic_fbm_2d(h, w, width_mm, height_mm, max(float(aggregate_mm), eff_broom), octaves=4, seed=seed + 17)
    blotch = _periodic_fbm_2d(h, w, width_mm, height_mm, max(80.0, float(width_mm) * 0.25), octaves=3, seed=seed + 41)

    h_norm = np.clip(0.32 * broom + 0.48 * agg + 0.20 * blotch, 0.04, 0.96)
    joint_mask = np.zeros((h, w), dtype=np.float32)
    if joint_grid_mm is not None and float(joint_grid_mm) > 10.0:
        nj_x = max(1, int(round(float(width_mm) / float(joint_grid_mm))))
        nj_y = max(1, int(round(float(height_mm) / float(joint_grid_mm))))
        jx = np.minimum((u * nj_x) % 1.0, 1.0 - ((u * nj_x) % 1.0))
        jy = np.minimum((v * nj_y) % 1.0, 1.0 - ((v * nj_y) % 1.0))
        jw = min(0.08, max(0.008, 6.0 / float(joint_grid_mm)))
        joint_mask = np.maximum(1.0 - _smoothstep(0.0, jw, jx), 1.0 - _smoothstep(0.0, jw, jy))
        h_norm = np.clip(h_norm - 0.55 * joint_mask, 0.01, 0.98)

    h_mm = (h_norm * float(relief_mm)).astype(np.float32)
    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.78 + 0.24 * blotch + 0.16 * (agg - 0.5) - 0.35 * joint_mask)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) + 0.12 * (agg - 0.5) - 0.08 * (blotch - 0.5) + 0.08 * joint_mask, 0.62, 0.98)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=42.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "arch_brushed_concrete",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "broom_pitch_mm": float(broom_pitch_mm),
            "tile_x": True,
            "tile_y": True,
        },
    )


def arch_wood_planks(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#8C5D34",
    dark_grain_hex: str = "#4D3018",
    plank_w_mm: float = 140.0,
    plank_len_mm: float = 1200.0,
    grain_pitch_mm: float = 4.5,
    gap_mm: float = 2.0,
    relief_mm: float = 0.8,
    roughness: float = 0.54,
    supersample: int = 2,
    seed: int = 204,
) -> PBRPatternSet:
    """Physical mm wood planks / marine teak decking with staggered butt joints & cathedral grain."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    ny_p = max(2, int(round(float(height_mm) / max(float(plank_w_mm), 10.0))))
    if ny_p % 2 != 0:
        ny_p += 1
    nx_p = max(1, int(round(float(width_mm) / max(float(plank_len_mm), 40.0))))

    vy = v * float(ny_p)
    p_row = np.floor(vy).astype(np.int32)
    fy = vy % 1.0
    ux = u * float(nx_p) + (p_row % 2) * 0.5
    p_col = np.floor(ux).astype(np.int32) % nx_p
    fx = ux % 1.0

    gy_f = min(0.18, max(0.012, float(gap_mm) / max(float(plank_w_mm), 1.0)))
    gx_f = min(0.12, max(0.006, float(gap_mm) / max(float(plank_len_mm), 1.0)))
    plank_mask = _smoothstep(gy_f * 0.4, gy_f * 1.2, np.minimum(fy, 1.0 - fy)) * _smoothstep(gx_f * 0.4, gx_f * 1.2, np.minimum(fx, 1.0 - fx))

    rng = np.random.default_rng(int(seed))
    p_tone = 0.82 + 0.34 * rng.random((ny_p, nx_p), dtype=np.float32)
    p_phase = rng.random((ny_p, nx_p), dtype=np.float32)
    tone_map = p_tone[p_row % ny_p, p_col % nx_p]
    phase_map = p_phase[p_row % ny_p, p_col % nx_p]

    eff_g = max(float(grain_pitch_mm), 2.4 / max(float(px_per_mm), 0.05))
    warp = _periodic_fbm_2d(h, w, width_mm, height_mm, max(20.0, plank_w_mm * 0.6), octaves=3, seed=seed + 7, aniso_x=0.22, aniso_y=1.0)
    rings_y = max(2, int(round(float(height_mm) / eff_g)))
    ring_wave = 0.5 + 0.5 * np.sin(2.0 * math.pi * (v * float(rings_y) + 1.8 * warp + phase_map))
    fine_pore = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_g * 0.7, octaves=3, seed=seed + 19, aniso_x=0.14, aniso_y=1.0)

    h_norm = np.clip((0.12 + 0.76 * plank_mask) + (0.08 * ring_wave + 0.08 * (fine_pore - 0.5)) * plank_mask, 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    c_hi = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    c_lo = srgb_to_linear(np.array(parse_hex_srgb(dark_grain_hex), dtype=np.float32))
    grain_fac = np.clip(0.35 + 0.55 * ring_wave + 0.15 * fine_pore, 0.0, 1.0)
    wood_col = (c_lo[None, None, :] * (1.0 - grain_fac[..., None]) + c_hi[None, None, :] * grain_fac[..., None]) * tone_map[..., None]
    gap_col = c_lo[None, None, :] * 0.25
    col_lin = np.clip(gap_col * (1.0 - plank_mask[..., None]) + wood_col * plank_mask[..., None], 0.0, 1.0)

    rgh = np.clip((float(roughness) + 0.14 * (1.0 - ring_wave) + 0.08 * (fine_pore - 0.5)) * plank_mask + 0.90 * (1.0 - plank_mask), 0.22, 0.96)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=45.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "arch_wood_planks",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "plank_w_mm": float(plank_w_mm),
            "tile_x": True,
            "tile_y": True,
        },
    )


def arch_pebbled_stone_granite(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#3B3E44",
    light_speck_hex: str = "#8C9096",
    dark_speck_hex: str = "#1B1D21",
    speckle_mm: float = 3.0,
    relief_mm: float = 0.35,
    roughness: float = 0.45,
    supersample: int = 2,
    seed: int = 205,
) -> PBRPatternSet:
    """Physical mm 2x-SSAA multi-band granite / pebbled cast stone (ZERO coarse-grid resize blocks per Gotcha #22)."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss

    eff_sp = max(float(speckle_mm), 2.2 / max(float(px_per_mm), 0.05))
    coarse = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_sp * 4.5, octaves=4, seed=seed)
    mid = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_sp * 1.4, octaves=4, seed=seed + 13)
    fine = _periodic_fbm_2d(h, w, width_mm, height_mm, eff_sp * 0.65, octaves=3, seed=seed + 29)

    quartz = _smoothstep(0.60, 0.78, mid)
    mica = _smoothstep(0.62, 0.80, 1.0 - fine)
    h_norm = np.clip(0.35 * coarse + 0.40 * mid + 0.25 * fine, 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    c_base = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    c_hi = srgb_to_linear(np.array(parse_hex_srgb(light_speck_hex), dtype=np.float32))
    c_lo = srgb_to_linear(np.array(parse_hex_srgb(dark_speck_hex), dtype=np.float32))

    col_lin = c_base[None, None, :] * (0.86 + 0.26 * coarse)[..., None]
    col_lin = col_lin * (1.0 - 0.65 * quartz[..., None]) + c_hi[None, None, :] * (0.65 * quartz[..., None])
    col_lin = col_lin * (1.0 - 0.65 * mica[..., None]) + c_lo[None, None, :] * (0.65 * mica[..., None])
    col_lin = np.clip(col_lin, 0.0, 1.0)

    rgh = np.clip(float(roughness) - 0.16 * quartz + 0.18 * mica + 0.08 * (coarse - 0.5), 0.14, 0.88)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=42.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "arch_pebbled_stone_granite",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "speckle_mm": float(speckle_mm),
            "tile_x": True,
            "tile_y": True,
        },
    )


# ---------------------------------------------------------------------------
# Family 5: Organic Micro-Surfaces (Fish Scales, Skin Pores)
# ---------------------------------------------------------------------------

def organic_fish_scales(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#2A8C78",
    dorsal_hex: str = "#164A62",
    belly_hex: str = "#D4C66A",
    scale_mm: float = 6.5,
    overlap: float = 0.52,
    relief_mm: float = 0.45,
    roughness: float = 0.16,
    iridescence_tint: float = 0.18,
    supersample: int = 2,
    seed: int = 301,
) -> PBRPatternSet:
    """Physical mm overlapping imbricated fish scales (X-tileable with dorsal-to-belly vertical gradient)."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss
    u, v = _coords_uv(h, w)

    att = nyquist_attenuation(scale_mm, px_per_mm)
    nx_s = max(2, int(round(float(width_mm) / max(float(scale_mm), 0.5))))
    ny_s = max(2, int(round(float(height_mm) / max(float(scale_mm) * (1.0 - 0.5 * float(overlap)), 0.5))))
    if ny_s % 2 != 0:
        ny_s += 1

    # Evaluate overlapping semicircular scalloped imbrication across 2 staggered layers
    def _scallop_layer(u_in: np.ndarray, v_in: np.ndarray) -> np.ndarray:
        fx = (u_in * float(nx_s)) % 1.0 - 0.5
        fy = (v_in * float(ny_s)) % 1.0
        r = np.sqrt((fx / 0.56) ** 2 + (fy / 0.88) ** 2)
        dome = np.clip(1.0 - r * r, 0.0, 1.0) ** 0.55
        rim = np.exp(-(((r - 0.92) / 0.10) ** 2))
        return np.clip(dome + 0.18 * rim, 0.0, 1.0)

    lay_a = _scallop_layer(u, v)
    lay_b = _scallop_layer(u + 0.5 / float(nx_s), v + 0.5 / float(ny_s))
    scale_h = np.maximum(lay_a, lay_b)

    slime = _periodic_fbm_2d(h, w, width_mm, height_mm, max(3.0, scale_mm * 1.6), octaves=3, seed=seed)
    h_norm = np.clip(0.14 + 0.78 * att * scale_h + (0.08 + 0.25 * (1.0 - att)) * (slime - 0.5), 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    c_mid = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    c_top = srgb_to_linear(np.array(parse_hex_srgb(dorsal_hex), dtype=np.float32))
    c_bot = srgb_to_linear(np.array(parse_hex_srgb(belly_hex), dtype=np.float32))
    # Vertical body gradient: v=1 dorsal -> v=0.5 lateral -> v=0 belly
    top_w = np.clip((v - 0.5) * 2.0, 0.0, 1.0)
    bot_w = np.clip((0.5 - v) * 2.0, 0.0, 1.0)
    mid_w = 1.0 - top_w - bot_w
    grad_col = c_top[None, None, :] * top_w[..., None] + c_mid[None, None, :] * mid_w[..., None] + c_bot[None, None, :] * bot_w[..., None]

    # Subtle iridescent scale-edge glint
    irid_col = np.array([0.15, 0.65, 0.72], dtype=np.float32)
    irid_w = float(iridescence_tint) * np.clip(scale_h * (1.0 - scale_h) * 3.5, 0.0, 1.0)
    col_lin = grad_col * (0.72 + 0.44 * h_norm)[..., None]
    col_lin = np.clip(col_lin * (1.0 - irid_w[..., None]) + irid_col[None, None, :] * irid_w[..., None], 0.0, 1.0)

    rgh = np.clip(float(roughness) + 0.14 * (1.0 - h_norm) + 0.08 * (slime - 0.5), 0.06, 0.68)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=44.0,
        tile_x=True,
        tile_y=False,
        supersample=ss,
        meta={
            "family": "organic_fish_scales",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "scale_mm": float(scale_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": False,
        },
    )


def organic_skin_pores(
    width_mm: float,
    height_mm: float,
    px_per_mm: float,
    *,
    base_hex: str = "#C48E72",
    pore_mm: float = 1.2,
    wrinkle_mm: float = 9.0,
    relief_mm: float = 0.22,
    roughness: float = 0.56,
    supersample: int = 2,
    seed: int = 302,
) -> PBRPatternSet:
    """Physical mm organic skin / creature hide pores & micro-wrinkles (seamless XY tiling)."""
    out_h, out_w = _resolve_dims(width_mm, height_mm, px_per_mm)
    ss = max(1, int(supersample))
    h, w = out_h * ss, out_w * ss

    att = nyquist_attenuation(pore_mm, px_per_mm)
    cx = max(2, min(w // 3, int(round(float(width_mm) / max(float(pore_mm), 0.15)))))
    cy = max(2, min(h // 3, int(round(float(height_mm) / max(float(pore_mm), 0.15)))))
    f1, edge = _periodic_worley_2d(h, w, cx, cy, seed=seed, jitter=0.85)
    pores = np.exp(-((f1 / 0.22) ** 2))
    cells = _smoothstep(0.02, 0.20, edge)

    wrinkle = _periodic_fbm_2d(h, w, width_mm, height_mm, max(2.0, float(wrinkle_mm)), octaves=4, seed=seed + 11, aniso_x=0.55, aniso_y=1.2)
    mottle = _periodic_fbm_2d(h, w, width_mm, height_mm, max(4.0, float(wrinkle_mm) * 2.2), octaves=3, seed=seed + 29)

    h_norm = np.clip(0.42 + 0.34 * att * cells - 0.32 * att * pores + (0.28 + 0.22 * (1.0 - att)) * (wrinkle - 0.5), 0.02, 0.98)
    h_mm = (h_norm * float(relief_mm)).astype(np.float32)

    base_lin = srgb_to_linear(np.array(parse_hex_srgb(base_hex), dtype=np.float32))
    col_lin = np.clip(base_lin[None, None, :] * (0.84 + 0.18 * mottle + 0.12 * (h_norm - 0.5) - 0.14 * pores)[..., None], 0.0, 1.0)
    rgh = np.clip(float(roughness) - 0.10 * (mottle - 0.5) + 0.14 * pores + 0.08 * (1.0 - cells), 0.28, 0.88)
    met = np.zeros((h, w), dtype=np.float32)

    return _finalize_pattern(
        color_lin_ss=col_lin,
        height_mm_ss=h_mm,
        rough_ss=rgh,
        metal_ss=met,
        out_h=out_h,
        out_w=out_w,
        px_per_mm_ss=float(px_per_mm) * ss,
        max_tilt_deg=34.0,
        tile_x=True,
        tile_y=True,
        supersample=ss,
        meta={
            "family": "organic_skin_pores",
            "width_mm": float(width_mm),
            "height_mm": float(height_mm),
            "px_per_mm": float(px_per_mm),
            "pore_mm": float(pore_mm),
            "nyquist_att": round(att, 4),
            "tile_x": True,
            "tile_y": True,
        },
    )


# ---------------------------------------------------------------------------
# Gutter-Bounded Multi-Zone Atlas Compositor (2x-SSAA -> Target Res + Atomic Save)
# ---------------------------------------------------------------------------

def _min_pairwise_gutter_uv(boxes: Mapping[str, tuple[float, float, float, float]]) -> float:
    names = list(boxes.keys())
    if len(names) < 2:
        return 0.05
    best = 1.0
    for i in range(len(names)):
        au0, av0, au1, av1 = boxes[names[i]]
        for j in range(i + 1, len(names)):
            bu0, bv0, bu1, bv1 = boxes[names[j]]
            g = max(bu0 - au1, au0 - bu1, bv0 - av1, av0 - bv1)
            if g < best:
                best = g
    return max(0.0, float(best))


def compose_atlas_from_zones(
    boxes: Mapping[str, tuple[float, float, float, float]],
    zone_patterns: Mapping[str, PBRPatternSet],
    *,
    res: int = 1024,
    supersample: int = 2,
    pad_px: int | None = None,
    bg_color_srgb: tuple[int, int, int] = (14, 16, 20),
    bg_roughness: int = 200,
    out_dir: str | Path | None = None,
    prefix: str | None = None,
    save_height_16bit: bool = False,
) -> dict[str, Any]:
    """Composite per-zone `PBRPatternSet`s into a single 2x-SSAA atlas with strict gutter-bounded bleed.

    Coordinates follow Blender UV convention (`v=0` bottom -> image bottom row `H-1`, `v=1` top -> row `0`).
    Guarantees edge-bleed padding NEVER crosses half the minimum inter-box gutter (`pad_px <= floor(min_gutter/2)`).
    """
    target_res = max(64, int(res))
    ss = max(1, int(supersample))
    work_res = target_res * ss

    min_gutter_uv = _min_pairwise_gutter_uv(boxes)
    # Never bleed across touching boxes (`min_gutter_uv == 0 -> max_safe_pad == 0`)!
    max_safe_pad = max(0, int(math.floor(0.5 * min_gutter_uv * work_res)))
    eff_pad = min(max(0, int(pad_px) * ss), max_safe_pad) if pad_px is not None else min(4 * ss, max_safe_pad)

    # Composite BaseColor strictly in scene-linear float32 until final single sRGB encode (0 double-gamma / linear AA!)
    bg_lin = srgb_to_linear(np.array(bg_color_srgb, dtype=np.float32) / 255.0)
    canvas_c_lin = np.broadcast_to(bg_lin[None, None, :], (work_res, work_res, 3)).copy()
    canvas_n = np.full((work_res, work_res, 3), (128, 128, 255), dtype=np.uint8)
    canvas_r = np.full((work_res, work_res), int(bg_roughness), dtype=np.uint8)
    canvas_m = np.zeros((work_res, work_res), dtype=np.uint8)
    canvas_h = np.full((work_res, work_res), 0.5, dtype=np.float32)

    for zname, box in boxes.items():
        pat = zone_patterns.get(zname)
        if pat is None:
            continue
        u0, v0, u1, v1 = [float(x) for x in box]
        x0 = max(0, min(work_res - 1, int(round(u0 * work_res))))
        x1 = max(x0 + 1, min(work_res, int(round(u1 * work_res))))
        y0 = max(0, min(work_res - 1, int(round((1.0 - v1) * work_res))))
        y1 = max(y0 + 1, min(work_res, int(round((1.0 - v0) * work_res))))
        bw, bh = x1 - x0, y1 - y0

        pat_lin = pat.to_linear_color()
        c_lin_r = np.clip(
            np.stack([_resize_float_2d(pat_lin[..., c], bw, bh) for c in range(3)], axis=-1),
            0.0,
            1.0,
        )
        n_r = _resize_u8(pat.normal_opengl, bw, bh, is_normal=True)
        r_r = _resize_u8(pat.roughness, bw, bh, is_normal=False)
        m_r = _resize_u8(pat.metalness, bw, bh, is_normal=False)
        h_r = np.clip(_resize_float_2d(pat.height, bw, bh), 0.0, 1.0)

        px0 = max(0, x0 - eff_pad)
        py0 = max(0, y0 - eff_pad)
        px1 = min(work_res, x1 + eff_pad)
        py1 = min(work_res, y1 + eff_pad)
        lx, rx = x0 - px0, px1 - x1
        ty, by = y0 - py0, py1 - y1

        canvas_c_lin[py0:py1, px0:px1] = np.pad(c_lin_r, ((ty, by), (lx, rx), (0, 0)), mode="edge")
        canvas_n[py0:py1, px0:px1] = np.pad(n_r, ((ty, by), (lx, rx), (0, 0)), mode="edge")
        canvas_r[py0:py1, px0:px1] = np.pad(r_r, ((ty, by), (lx, rx)), mode="edge")
        canvas_m[py0:py1, px0:px1] = np.pad(m_r, ((ty, by), (lx, rx)), mode="edge")
        canvas_h[py0:py1, px0:px1] = np.pad(h_r, ((ty, by), (lx, rx)), mode="edge")

    # Downsample cleanly ss x ss -> target_res via exact box-averaging in linear space so
    # multi-tap Lanczos kernels NEVER ring or bleed across adjacent UV box boundaries!
    if work_res != target_res:
        lin_lo = canvas_c_lin.reshape(target_res, ss, target_res, ss, 3).mean(axis=(1, 3)).astype(np.float32)
        out_c = np.clip(linear_to_srgb(lin_lo) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        n_vec = (canvas_n.astype(np.float32) / 127.5 - 1.0).reshape(target_res, ss, target_res, ss, 3).mean(axis=(1, 3))
        n_vec[..., 2] = np.maximum(n_vec[..., 2], 0.05)
        n_vec /= np.sqrt(np.maximum(np.sum(n_vec * n_vec, axis=-1, keepdims=True), 1e-12))
        out_n = np.clip((n_vec * 0.5 + 0.5) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        r_lo = canvas_r.astype(np.float32).reshape(target_res, ss, target_res, ss).mean(axis=(1, 3))
        m_lo = canvas_m.astype(np.float32).reshape(target_res, ss, target_res, ss).mean(axis=(1, 3))
        out_r = np.clip(r_lo + 0.5, 0.0, 255.0).astype(np.uint8)
        out_m = np.clip(m_lo + 0.5, 0.0, 255.0).astype(np.uint8)
        out_h = np.clip(canvas_h.reshape(target_res, ss, target_res, ss).mean(axis=(1, 3)), 0.0, 1.0).astype(np.float32)
    else:
        out_c = np.clip(linear_to_srgb(canvas_c_lin) * 255.0 + 0.5, 0.0, 255.0).astype(np.uint8)
        out_n, out_r, out_m, out_h = canvas_n, canvas_r, canvas_m, canvas_h

    atlas = PBRPatternSet(
        color_srgb=out_c,
        normal_opengl=out_n,
        roughness=out_r,
        metalness=out_m,
        height=out_h,
        meta={
            "res": target_res,
            "supersample": ss,
            "pad_px_work": eff_pad,
            "min_gutter_uv": round(min_gutter_uv, 5),
            "zones": sorted(z for z in boxes if z in zone_patterns),
        },
    )

    result: dict[str, Any] = {
        "atlas": atlas,
        "Color": out_c,
        "Normal": out_n,
        "Roughness": out_r,
        "Metalness": out_m,
        "Height": out_h,
        "paths": {},
    }
    if out_dir is not None and prefix:
        result["paths"] = atlas.save_all(out_dir, prefix, save_height_16bit=save_height_16bit)
    return result


# Canonical registry of all 18 physical generators across all 5 families
PATTERN_GENERATORS: dict[str, Any] = {
    # Family 1: Woven Textiles
    "woven_twill_serge": woven_twill_serge,
    "woven_ribbed_mohair": woven_ribbed_mohair,
    "woven_bullion_braid": woven_bullion_braid,
    "woven_canvas_linen": woven_canvas_linen,
    # Family 2: Leathers & Quilting
    "leather_patent_bound_welt": leather_patent_bound_welt,
    "leather_pebbled_matte": leather_pebbled_matte,
    "quilted_satin_liner": quilted_satin_liner,
    # Family 3: Metals & Die-Struck Relief
    "metal_coated_finish": metal_coated_finish,
    "metal_brushed": metal_brushed,
    "metal_knurling": metal_knurling,
    "metal_die_struck_relief": metal_die_struck_relief,
    # Family 4: Architectural Surfaces
    "arch_stucco_plaster": arch_stucco_plaster,
    "arch_masonry_tile": arch_masonry_tile,
    "arch_brushed_concrete": arch_brushed_concrete,
    "arch_wood_planks": arch_wood_planks,
    "arch_pebbled_stone_granite": arch_pebbled_stone_granite,
    # Family 5: Organic Micro-Surfaces
    "organic_fish_scales": organic_fish_scales,
    "organic_skin_pores": organic_skin_pores,
}

__all__ = [
    "PATTERN_GENERATORS",
    "PBRPatternSet",
    "arch_brushed_concrete",
    "arch_masonry_tile",
    "arch_pebbled_stone_granite",
    "arch_stucco_plaster",
    "arch_wood_planks",
    "compose_atlas_from_zones",
    "height_to_opengl_normal_mm",
    "leather_patent_bound_welt",
    "leather_pebbled_matte",
    "linear_to_srgb",
    "metal_brushed",
    "metal_coated_finish",
    "metal_die_struck_relief",
    "metal_knurling",
    "nyquist_attenuation",
    "organic_fish_scales",
    "organic_skin_pores",
    "parse_hex_srgb",
    "quilted_satin_liner",
    "rnm_blend_normals",
    "srgb_to_linear",
    "woven_bullion_braid",
    "woven_canvas_linen",
    "woven_ribbed_mohair",
    "woven_twill_serge",
]
