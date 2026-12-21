"""Closed-loop per-region AgX / EEVEE Color & Roughness Calibration (`vflib._ref_audit`)."""
from __future__ import annotations

import importlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from .fast_zone_audit import (
    _configure_eevee_geometry_pass,
    _load_quadflow_zones,
    render_model_zone_id_map,
)

BLENDER_DIR = str(Path(__file__).resolve().parents[2])

_HOST_SYMS = (
    "_decode_opengl_normal_rgb",
    "_frame_pose_camera",
    "_load_image_rgba",
    "_load_vflib_mods",
    "_mask_bbox",
    "_require_bpy",
    "_resize_rgba",
    "_select_scene_targets",
    "_targets_world_bbox",
    "find_reference_normal_map",
    "segment_ref_foreground",
    "setup_product_verification_studio",
)


def _bind_host(host_ns: dict[str, Any]) -> None:
    """Bind shared pure-Python/Blender helper references from `vflib.ref_audit`."""
    g = globals()
    for sym in _HOST_SYMS:
        if sym in host_ns:
            g[sym] = host_ns[sym]


def _import_vflib_sibling(name: str):
    parent_pkg = __package__.rsplit(".", 1)[0] if (__package__ and "." in __package__) else ""
    if parent_pkg:
        try:
            return importlib.import_module(f"{parent_pkg}.{name}")
        except Exception:
            pass
    if BLENDER_DIR not in sys.path:
        sys.path.insert(0, BLENDER_DIR)
    return importlib.import_module(f"vflib.{name}")


def _srgb_to_linear_np(arr: np.ndarray) -> np.ndarray:
    a = np.clip(np.asarray(arr, dtype=np.float64), 0.0, 1.0)
    return np.where(a <= 0.04045, a / 12.92, np.power(np.maximum((a + 0.055) / 1.055, 1e-12), 2.4))


def _linear_to_srgb_np(arr: np.ndarray) -> np.ndarray:
    a = np.clip(np.asarray(arr, dtype=np.float64), 0.0, 1.0)
    return np.where(a <= 0.0031308, a * 12.92, 1.055 * np.power(np.maximum(a, 1e-12), 1.0 / 2.4) - 0.055)


def rgb_srgb_to_lab(rgb_srgb: np.ndarray) -> np.ndarray:
    """Convert sRGB `[0..1]` (`(..., 3)`) -> CIE `L*a*b*` (D65 illuminant) in pure NumPy."""
    lin = _srgb_to_linear_np(rgb_srgb)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    # sRGB -> CIE XYZ (D65)
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b) / 1.00000
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883
    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0

    def _f(t: np.ndarray) -> np.ndarray:
        return np.where(t > eps, np.cbrt(np.maximum(t, 0.0)), (kappa * t + 16.0) / 116.0)

    fx, fy, fz = _f(x), _f(y), _f(z)
    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b_ch = 200.0 * (fy - fz)
    return np.stack([L, a, b_ch], axis=-1).astype(np.float64)


def ciede2000(lab1: tuple[float, float, float] | np.ndarray, lab2: tuple[float, float, float] | np.ndarray) -> float:
    """Exact CIEDE2000 perceptual color difference (`dE00`) between two CIE `L*a*b*` triples (pure math)."""
    L1, a1, b1 = float(lab1[0]), float(lab1[1]), float(lab1[2])
    L2, a2, b2 = float(lab2[0]), float(lab2[1]), float(lab2[2])

    C1 = math.hypot(a1, b1)
    C2 = math.hypot(a2, b2)
    C_bar = 0.5 * (C1 + C2)
    C_bar7 = C_bar ** 7
    G = 0.5 * (1.0 - math.sqrt(C_bar7 / (C_bar7 + 25.0 ** 7)))

    a1p = (1.0 + G) * a1
    a2p = (1.0 + G) * a2
    C1p = math.hypot(a1p, b1)
    C2p = math.hypot(a2p, b2)

    h1p = (math.degrees(math.atan2(b1, a1p)) % 360.0) if (abs(b1) > 1e-12 or abs(a1p) > 1e-12) else 0.0
    h2p = (math.degrees(math.atan2(b2, a2p)) % 360.0) if (abs(b2) > 1e-12 or abs(a2p) > 1e-12) else 0.0

    dLp = L2 - L1
    dCp = C2p - C1p
    if C1p * C2p <= 1e-12:
        dhp = 0.0
    else:
        dh = h2p - h1p
        if abs(dh) <= 180.0:
            dhp = dh
        elif dh > 180.0:
            dhp = dh - 360.0
        else:
            dhp = dh + 360.0
    dHp = 2.0 * math.sqrt(max(C1p * C2p, 0.0)) * math.sin(math.radians(dhp * 0.5))

    L_bar_p = 0.5 * (L1 + L2)
    C_bar_p = 0.5 * (C1p + C2p)
    if C1p * C2p <= 1e-12:
        h_bar_p = h1p + h2p
    else:
        if abs(h1p - h2p) <= 180.0:
            h_bar_p = 0.5 * (h1p + h2p)
        elif (h1p + h2p) < 360.0:
            h_bar_p = 0.5 * (h1p + h2p + 360.0)
        else:
            h_bar_p = 0.5 * (h1p + h2p - 360.0)

    T = (
        1.0
        - 0.17 * math.cos(math.radians(h_bar_p - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * h_bar_p))
        + 0.32 * math.cos(math.radians(3.0 * h_bar_p + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * h_bar_p - 63.0))
    )
    d_theta = 30.0 * math.exp(-(((h_bar_p - 275.0) / 25.0) ** 2))
    C_bar_p7 = C_bar_p ** 7
    R_C = 2.0 * math.sqrt(C_bar_p7 / (C_bar_p7 + 25.0 ** 7))
    L_m50_2 = (L_bar_p - 50.0) ** 2
    S_L = 1.0 + (0.015 * L_m50_2) / math.sqrt(20.0 + L_m50_2)
    S_C = 1.0 + 0.045 * C_bar_p
    S_H = 1.0 + 0.015 * C_bar_p * T
    R_T = -math.sin(math.radians(2.0 * d_theta)) * R_C

    term_L = dLp / S_L
    term_C = dCp / S_C
    term_H = dHp / S_H
    return float(math.sqrt(max(0.0, term_L * term_L + term_C * term_C + term_H * term_H + R_T * term_C * term_H)))


def _rgb01_to_hex(rgb: tuple[float, float, float]) -> str:
    r = max(0, min(255, int(round(float(rgb[0]) * 255.0))))
    g = max(0, min(255, int(round(float(rgb[1]) * 255.0))))
    b = max(0, min(255, int(round(float(rgb[2]) * 255.0))))
    return f"#{r:02X}{g:02X}{b:02X}"


class RegionPBRTarget:
    """Extracted clean diffuse albedo, CIE Lab target, and specular/roughness estimate for one semantic region."""

    def __init__(
        self,
        *,
        name: str,
        pixel_count: int,
        clean_pixel_count: int,
        diffuse_srgb: tuple[float, float, float],
        diffuse_srgb_hex: str,
        diffuse_lab: tuple[float, float, float],
        p25_lab: tuple[float, float, float],
        p75_lab: tuple[float, float, float],
        specular_contrast: float,
        estimated_roughness_range: tuple[float, float],
        estimated_metallic_hint: float,
        confidence: float,
        white_balanced: bool = False,
        used_normal_mask: bool = False,
        warnings: list[str] | None = None,
    ) -> None:
        self.name = str(name)
        self.pixel_count = int(pixel_count)
        self.clean_pixel_count = int(clean_pixel_count)
        self.diffuse_srgb = tuple(float(c) for c in diffuse_srgb[:3])
        self.diffuse_srgb_hex = str(diffuse_srgb_hex)
        self.diffuse_lab = tuple(float(c) for c in diffuse_lab[:3])
        self.p25_lab = tuple(float(c) for c in p25_lab[:3])
        self.p75_lab = tuple(float(c) for c in p75_lab[:3])
        self.specular_contrast = float(specular_contrast)
        self.estimated_roughness_range = (
            float(estimated_roughness_range[0]),
            float(estimated_roughness_range[1]),
        )
        self.estimated_metallic_hint = float(estimated_metallic_hint)
        self.confidence = float(confidence)
        self.white_balanced = bool(white_balanced)
        self.used_normal_mask = bool(used_normal_mask)
        self.warnings = list(warnings or [])

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "pixel_count": self.pixel_count,
            "clean_pixel_count": self.clean_pixel_count,
            "diffuse_srgb": [round(c, 4) for c in self.diffuse_srgb],
            "diffuse_srgb_hex": self.diffuse_srgb_hex,
            "diffuse_lab": [round(c, 3) for c in self.diffuse_lab],
            "p25_lab": [round(c, 3) for c in self.p25_lab],
            "p75_lab": [round(c, 3) for c in self.p75_lab],
            "specular_contrast": round(self.specular_contrast, 4),
            "estimated_roughness_range": [
                round(self.estimated_roughness_range[0], 3),
                round(self.estimated_roughness_range[1], 3),
            ],
            "estimated_metallic_hint": round(self.estimated_metallic_hint, 3),
            "confidence": round(self.confidence, 3),
            "white_balanced": self.white_balanced,
            "used_normal_mask": self.used_normal_mask,
            "warnings": list(self.warnings),
        }


class LightingRigProfile:
    """Category-matched actual lighting rig configuration used during closed-loop PBR calibration."""

    def __init__(
        self,
        *,
        mode: str,
        engine: str,
        view_transform: str,
        look: str,
        exposure: float,
        gamma: float = 1.0,
        use_negative_fill: bool = False,
        sun_elevation_deg: float = 42.0,
        sun_rotation_deg: float = 35.0,
        read_only_source: bool = False,
    ) -> None:
        self.mode = str(mode)
        self.engine = str(engine)
        self.view_transform = str(view_transform)
        self.look = str(look)
        self.exposure = float(exposure)
        self.gamma = float(gamma)
        self.use_negative_fill = bool(use_negative_fill)
        self.sun_elevation_deg = float(sun_elevation_deg)
        self.sun_rotation_deg = float(sun_rotation_deg)
        self.read_only_source = bool(read_only_source)

    @classmethod
    def for_category(cls, kind: str = "prop", *, explicit_mode: str = "auto") -> "LightingRigProfile":
        req = str(explicit_mode or "auto").strip().lower()
        ck = str(kind or "prop").strip().lower()
        if req == "auto":
            if ck in ("building", "arch"):
                req = "daylight_outdoor"
            elif ck == "retexture":
                req = "source_blend_actual"
            else:
                req = "studio_negative_fill"
        if req == "daylight_outdoor":
            return cls(
                mode="daylight_outdoor",
                engine="CYCLES",
                view_transform="AgX",
                look="AgX - Medium High Contrast",
                exposure=-0.25,
                use_negative_fill=False,
                sun_elevation_deg=42.0,
                sun_rotation_deg=38.0,
            )
        if req == "source_blend_actual":
            return cls(
                mode="source_blend_actual",
                engine="SOURCE",
                view_transform="SOURCE",
                look="SOURCE",
                exposure=0.0,
                use_negative_fill=False,
                read_only_source=True,
            )
        return cls(
            mode="studio_negative_fill",
            engine="CYCLES",
            view_transform="AgX",
            look="AgX - High Contrast",
            exposure=-0.35,
            use_negative_fill=True,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "engine": self.engine,
            "view_transform": self.view_transform,
            "look": self.look,
            "exposure": round(self.exposure, 3),
            "gamma": round(self.gamma, 3),
            "use_negative_fill": self.use_negative_fill,
            "sun_elevation_deg": round(self.sun_elevation_deg, 1),
            "sun_rotation_deg": round(self.sun_rotation_deg, 1),
            "read_only_source": self.read_only_source,
        }


def _estimate_coarse_key_light_dir(
    lin_rgb: np.ndarray,
    nx: np.ndarray,
    ny: np.ndarray,
    nz: np.ndarray,
    fg_mask: np.ndarray,
) -> np.ndarray:
    """Fit dominant key light vector `L_hat` via least-squares Lambertian regression `lum ~ c0 + N . L`."""
    valid = fg_mask & (nz >= 0.35)
    if int(valid.sum()) < 32:
        v = np.array([0.35, 0.55, 0.76], dtype=np.float64)
        return v / np.linalg.norm(v)
    lum = 0.2126 * lin_rgb[..., 0] + 0.7152 * lin_rgb[..., 1] + 0.0722 * lin_rgb[..., 2]
    lv = lum[valid]
    # Trim extreme specular peaks (>92nd pct) and deep shadow pits (<8th pct) for clean Lambertian fit
    lo_l, hi_l = float(np.percentile(lv, 8)), float(np.percentile(lv, 92))
    mid = valid & (lum >= lo_l) & (lum <= max(hi_l, lo_l + 1e-4))
    if int(mid.sum()) < 24:
        mid = valid
    A = np.column_stack(
        [
            nx[mid].astype(np.float64),
            ny[mid].astype(np.float64),
            nz[mid].astype(np.float64),
            np.ones(int(mid.sum()), dtype=np.float64),
        ]
    )
    y_vec = lum[mid].astype(np.float64)
    try:
        coef, _, _, _ = np.linalg.lstsq(A, y_vec, rcond=None)
        L = np.array([float(coef[0]), float(coef[1]), max(0.25, float(coef[2]))], dtype=np.float64)
        nrm = float(np.linalg.norm(L))
        if nrm > 1e-4 and math.isfinite(nrm):
            return L / nrm
    except Exception:
        pass
    v = np.array([0.35, 0.55, 0.76], dtype=np.float64)
    return v / np.linalg.norm(v)


def extract_region_pbr_targets(
    ref_img: Any,
    region_masks: dict[str, np.ndarray],
    *,
    ref_normal_img: Any | None = None,
    seg_mode: str | None = None,
    kind: str = "prop",
) -> dict[str, RegionPBRTarget]:
    """Extract clean diffuse albedo (`L*a*b*` + sRGB) and roughness/metallic hints per semantic region from a reference photo.

    Pure-Python + NumPy (zero `bpy` requirement):
      - Optional studio von Kries white-balance runs STRICTLY when `seg_mode == "studio_backdrop"`
        (explicitly disabled on `building`/`arch` outdoor photos and `retexture` source views).
      - When `ref_normal_img` (NB3 OpenGL normal map) is supplied:
          1. Rejects grazing angles (`nz < 0.45`).
          2. Fits coarse key light `L_hat` and rejects self-shadow pixels (`dot(N, L_hat) < 0.25`).
      - Separates specular highlights (`L* > p85` of region) vs clean diffuse body (`p20..p78`),
        and distinguishes dielectric white speculars (chroma drops at highlight) from metallic
        tinted reflections (chroma stays elevated at highlight).
    """
    ref_rgba = _load_image_rgba(ref_img)
    h, w = ref_rgba.shape[:2]
    rgb_srgb = ref_rgba[..., :3].astype(np.float64) / 255.0

    # Resolve foreground & segmentation mode if not supplied
    ck = str(kind or "prop").strip().lower()
    if seg_mode is None:
        fg_mask, _fg_bbox, detected_mode = segment_ref_foreground(ref_rgba)
        eff_seg_mode = detected_mode
    else:
        eff_seg_mode = str(seg_mode).strip().lower()
        fg_mask = np.zeros((h, w), dtype=bool)
        for m in region_masks.values():
            if m is not None and m.shape == (h, w):
                fg_mask |= m.astype(bool)
        if not bool(np.any(fg_mask)):
            fg_mask = np.ones((h, w), dtype=bool)

    # Studio von Kries white-balance ONLY on studio backdrop (NEVER outdoor building or retexture!)
    white_balanced = False
    lin_rgb = _srgb_to_linear_np(rgb_srgb)
    if eff_seg_mode == "studio_backdrop" and ck not in ("building", "arch", "retexture"):
        bg_mask = ~fg_mask
        if int(bg_mask.sum()) >= 32:
            bg_lin = lin_rgb[bg_mask]
            bg_med = np.median(bg_lin, axis=0)
            bg_lum = float(0.2126 * bg_med[0] + 0.7152 * bg_med[1] + 0.0722 * bg_med[2])
            # Only white-balance neutral light studio backdrops (avoid tinted green/blue screens!)
            bg_chroma = float(np.max(bg_med) - np.min(bg_med)) / max(bg_lum, 1e-4)
            if bg_lum >= 0.45 and bg_chroma <= 0.25:
                gains = np.clip(bg_lum / np.maximum(bg_med, 1e-3), 0.78, 1.28)
                lin_rgb = np.clip(lin_rgb * gains[None, None, :], 0.0, 1.0)
                rgb_srgb = _linear_to_srgb_np(lin_rgb)
                white_balanced = True

    # Optional NB3 OpenGL normal map grazing & self-shadow rejection
    used_normal = False
    n_ok_mask = np.ones((h, w), dtype=bool)
    if ref_normal_img is not None:
        try:
            n_rgba = _load_image_rgba(ref_normal_img)
            if n_rgba.shape[:2] != (h, w):
                n_rgba = _resize_rgba(n_rgba, w, h)
            nx, ny, nz = _decode_opengl_normal_rgb(n_rgba[..., :3])
            L_hat = _estimate_coarse_key_light_dir(lin_rgb, nx, ny, nz, fg_mask)
            ndotl = nx * float(L_hat[0]) + ny * float(L_hat[1]) + nz * float(L_hat[2])
            n_ok_mask = (nz >= 0.45) & (ndotl >= 0.25)
            used_normal = True
        except Exception:
            used_normal = False
            n_ok_mask = np.ones((h, w), dtype=bool)

    lab_img = rgb_srgb_to_lab(rgb_srgb)
    L_img = lab_img[..., 0]
    C_img = np.hypot(lab_img[..., 1], lab_img[..., 2])

    targets: dict[str, RegionPBRTarget] = {}
    for name, raw_mask in region_masks.items():
        if raw_mask is None:
            continue
        rm = np.asarray(raw_mask, dtype=bool)
        if rm.shape != (h, w):
            m_u8 = np.zeros((rm.shape[0], rm.shape[1], 4), dtype=np.uint8)
            m_u8[..., 3] = np.where(rm, 255, 0).astype(np.uint8)
            rm = _resize_rgba(m_u8, w, h)[..., 3] > 128

        px_total = int(rm.sum())
        if px_total < 8:
            continue

        warns: list[str] = []
        # 1. Apply NB3 normal grazing + self-shadow rejection when sufficient pixels survive
        clean_geo = rm & n_ok_mask if used_normal else rm
        if int(clean_geo.sum()) < max(12, int(px_total * 0.15)):
            clean_geo = rm
            if used_normal:
                warns.append("NB3 normal grazing/shadow mask left <15% pixels; fell back to full region mask.")

        L_geo = L_img[clean_geo]
        C_geo = C_img[clean_geo]
        p20_L = float(np.percentile(L_geo, 20))
        p50_L = float(np.percentile(L_geo, 50))
        p78_L = float(np.percentile(L_geo, 78))
        p88_L = float(np.percentile(L_geo, 88))
        p95_L = float(np.percentile(L_geo, 95))

        # 2. Separate diffuse body (p20..p78) from specular highlight lobe (>p88)
        diff_mask = clean_geo & (L_img >= p20_L) & (L_img <= max(p78_L, p20_L + 0.5))
        if int(diff_mask.sum()) < 8:
            diff_mask = clean_geo
        spec_mask = clean_geo & (L_img >= p88_L)

        # Specular contrast & roughness estimation
        spec_contrast = max(0.0, (p95_L - p50_L) / 100.0)
        if spec_contrast >= 0.34:
            rough_rng = (0.06, 0.22)  # glossy patent leather / mirror metal / clearcoat
        elif spec_contrast >= 0.22:
            rough_rng = (0.18, 0.38)  # satin / coated metal / varnished wood
        elif spec_contrast >= 0.12:
            rough_rng = (0.38, 0.62)  # semi-matte leather / painted / brushed stone
        else:
            rough_rng = (0.64, 0.90)  # matte wool / canvas / stucco / raw fabric

        # Dielectric vs metallic specular chromaticity test:
        # Dielectric specular highlights are white (chroma drops vs diffuse body);
        # Colored metals (gold/brass/copper) keep high chroma inside highlights!
        med_C_diff = float(np.median(C_img[diff_mask]))
        med_C_spec = float(np.median(C_img[spec_mask])) if int(spec_mask.sum()) >= 4 else med_C_diff
        if spec_contrast >= 0.20 and med_C_diff >= 12.0 and med_C_spec >= 0.72 * med_C_diff:
            # Tinted highlight lobe -> strong metallic conductor signal (e.g. gold/brass)
            metal_hint = min(0.95, 0.68 + 0.65 * spec_contrast)
        elif spec_contrast >= 0.38 and p95_L >= 82.0 and med_C_diff < 10.0 and p50_L >= 42.0:
            # Bright neutral mirror reflection (chrome/stainless)
            metal_hint = 0.75
        else:
            metal_hint = 0.0

        # Clean diffuse linear RGB -> median robust against noise outliers
        diff_lin_med = np.median(lin_rgb[diff_mask], axis=0)
        diff_srgb_med = tuple(float(c) for c in _linear_to_srgb_np(diff_lin_med))
        diff_lab_med = tuple(float(c) for c in np.median(lab_img[diff_mask], axis=0))
        p25_lab = tuple(float(c) for c in np.percentile(lab_img[diff_mask], 25, axis=0))
        p75_lab = tuple(float(c) for c in np.percentile(lab_img[diff_mask], 75, axis=0))

        # Confidence combines pixel sample count, normal-map availability & low diffuse spread
        iqr_L = max(0.0, float(p75_lab[0] - p25_lab[0]))
        size_factor = min(1.0, math.sqrt(float(int(diff_mask.sum())) / 400.0))
        spread_factor = max(0.35, 1.0 - max(0.0, iqr_L - 8.0) / 45.0)
        conf = max(0.15, min(1.0, size_factor * spread_factor * (1.0 if used_normal else 0.85)))

        targets[str(name)] = RegionPBRTarget(
            name=str(name),
            pixel_count=px_total,
            clean_pixel_count=int(diff_mask.sum()),
            diffuse_srgb=diff_srgb_med,
            diffuse_srgb_hex=_rgb01_to_hex(diff_srgb_med),
            diffuse_lab=diff_lab_med,
            p25_lab=p25_lab,
            p75_lab=p75_lab,
            specular_contrast=spec_contrast,
            estimated_roughness_range=rough_rng,
            estimated_metallic_hint=metal_hint,
            confidence=conf,
            white_balanced=white_balanced,
            used_normal_mask=used_normal,
            warnings=warns,
        )
    return targets


def _setup_daylight_calibration_world(sc: Any, rig: LightingRigProfile) -> Any:
    """Create a Blender 5.2+/5.3-safe outdoor daylight world (`MULTIPLE_SCATTERING` + `aerosol_density` guard)."""
    bpy = _require_bpy()
    world = bpy.data.worlds.new("VF_DaylightCalibWorld_TMP")
    if getattr(world, "node_tree", None) is None:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    w_out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = 0.85
    sky = nt.nodes.new("ShaderNodeTexSky")
    # Gotcha #17: Blender 5.3 removed "NISHITA" in favor of "MULTIPLE_SCATTERING"
    try:
        enum_ids = [it.identifier for it in sky.bl_rna.properties["sky_type"].enum_items]
        if "MULTIPLE_SCATTERING" in enum_ids:
            sky.sky_type = "MULTIPLE_SCATTERING"
        elif "NISHITA" in enum_ids:
            sky.sky_type = "NISHITA"
    except Exception:
        try:
            sky.sky_type = "MULTIPLE_SCATTERING"
        except Exception:
            pass
    for attr, val in (
        ("sun_elevation", math.radians(rig.sun_elevation_deg)),
        ("sun_rotation", math.radians(rig.sun_rotation_deg)),
        ("sun_intensity", 1.0),
        ("air_density", 1.0),
        ("ozone_density", 1.0),
    ):
        if hasattr(sky, attr):
            try:
                setattr(sky, attr, val)
            except Exception:
                pass
    # Gotcha #8: `aerosol_density` (Blender 5.3) vs `dust_density` (Blender 5.2)
    if hasattr(sky, "aerosol_density"):
        try:
            sky.aerosol_density = 0.28
        except Exception:
            pass
    elif hasattr(sky, "dust_density"):
        try:
            sky.dust_density = 0.28
        except Exception:
            pass
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], w_out.inputs["Surface"])
    sc.world = world
    return world


def _render_slot_id_fallback_map(
    sc: Any,
    cam_obj: Any,
    targets: list[Any],
    out_png: str,
    *,
    engine: str = "eevee",
) -> tuple[str, dict[int, str], dict[str, Any]]:
    """Temporary per-material-slot Emission ID pass (for untagged multi-material objects; restored in `finally`)."""
    bpy = _require_bpy()
    bake, _core = _load_vflib_mods()

    vl = bpy.context.view_layer
    saved_hide = {o: bool(o.hide_render) for o in sc.objects}
    prev_cam = sc.camera
    prev_override = vl.material_override
    prev_eng = sc.render.engine
    prev_samples = int(getattr(sc.cycles, "samples", 64))
    prev_denoise = bool(getattr(sc.cycles, "use_denoising", True))
    prev_bounces = int(getattr(sc.cycles, "max_bounces", 8))
    prev_pix_filt = getattr(sc.cycles, "pixel_filter_type", "BLACKMAN_HARRIS")
    prev_filt_w = float(getattr(sc.cycles, "filter_width", 1.5))
    prev_transp = bool(sc.render.film_transparent)
    prev_filter = float(sc.render.filter_size)
    prev_dither = float(sc.render.dither_intensity)
    img_set = sc.render.image_settings
    prev_fmt = img_set.file_format
    prev_cm = img_set.color_mode
    prev_vt = sc.view_settings.view_transform
    prev_dd = sc.display_settings.display_device
    prev_look = sc.view_settings.look
    prev_exp = float(sc.view_settings.exposure)
    prev_gam = float(sc.view_settings.gamma)
    prev_img_cm = getattr(img_set, "color_management", "FOLLOW_SCENE")
    prev_img_dd = getattr(getattr(img_set, "display_settings", None), "display_device", "sRGB")
    prev_img_vt = getattr(getattr(img_set, "view_settings", None), "view_transform", "Raw")
    prev_img_look = getattr(getattr(img_set, "view_settings", None), "look", "None")
    prev_img_exp = float(getattr(getattr(img_set, "view_settings", None), "exposure", 0.0))
    prev_img_gam = float(getattr(getattr(img_set, "view_settings", None), "gamma", 1.0))

    # Build unique temp emission material per original material (up to 254 unique materials)
    orig_mats_by_mesh: dict[Any, list[Any]] = {}
    id_to_mat_name: dict[int, str] = {}
    mat_name_to_obj: dict[str, Any] = {}
    mat_to_tmp: dict[int, Any] = {}
    tmp_mats: list[Any] = []
    next_id = 1

    for ob in targets:
        me = getattr(ob, "data", None)
        if me is None or me in orig_mats_by_mesh:
            continue
        orig_list = list(me.materials)
        orig_mats_by_mesh[me] = orig_list
        for m in orig_list:
            if m is None:
                continue
            ptr = m.as_pointer()
            if ptr in mat_to_tmp or next_id > 254:
                continue
            mid = next_id
            next_id += 1
            id_to_mat_name[mid] = m.name
            mat_name_to_obj[m.name] = m
            tm = bpy.data.materials.new(name=f"VF_SlotIdMat_{mid:03d}_TMP")
            if getattr(tm, "node_tree", None) is None:
                tm.use_nodes = True
            nt = tm.node_tree
            nt.nodes.clear()
            em = nt.nodes.new("ShaderNodeEmission")
            em.inputs["Color"].default_value = (mid / 255.0, 0.0, 0.0, 1.0)
            em.inputs["Strength"].default_value = 1.0
            out_n = nt.nodes.new("ShaderNodeOutputMaterial")
            nt.links.new(em.outputs["Emission"], out_n.inputs["Surface"])
            mat_to_tmp[ptr] = tm
            tmp_mats.append(tm)

    tgt_set = set(targets)
    try:
        for me, orig_list in orig_mats_by_mesh.items():
            for slot_i, m in enumerate(orig_list):
                if m is not None and m.as_pointer() in mat_to_tmp:
                    me.materials[slot_i] = mat_to_tmp[m.as_pointer()]
        for o in sc.objects:
            o.hide_render = o not in tgt_set
        vl.material_override = None
        sc.camera = cam_obj
        sc.render.film_transparent = True
        sc.render.filter_size = 0.01
        sc.render.dither_intensity = 0.0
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

        rendered = False
        if str(engine or "eevee").strip().lower() in ("eevee", "fast", "auto"):
            eid = _configure_eevee_geometry_pass(sc)
            if eid is not None:
                try:
                    bake.render_still_safe(sc, out_png, cooldown=0.0)
                    rendered = True
                except Exception:
                    rendered = False
        if not rendered:
            bake.enable_cycles_gpu(sc, use_denoising=False)
            sc.cycles.samples = 1
            sc.cycles.use_denoising = False
            sc.cycles.max_bounces = 0
            try:
                sc.cycles.pixel_filter_type = "BOX"
                sc.cycles.filter_width = 0.01
            except Exception:
                pass
            bake.render_still_safe(sc, out_png, cooldown=0.0)
        return os.path.abspath(out_png), id_to_mat_name, mat_name_to_obj
    finally:
        for me, orig_list in orig_mats_by_mesh.items():
            try:
                for slot_i, m in enumerate(orig_list):
                    if slot_i < len(me.materials):
                        me.materials[slot_i] = m
            except Exception:
                pass
        for tm in tmp_mats:
            try:
                if tm.name in bpy.data.materials:
                    bpy.data.materials.remove(tm)
            except Exception:
                pass
        for o, hr in saved_hide.items():
            try:
                if o and o.name in bpy.data.objects:
                    o.hide_render = hr
            except ReferenceError:
                pass
        vl.material_override = prev_override
        sc.camera = prev_cam
        sc.render.engine = prev_eng
        try:
            sc.cycles.samples = prev_samples
            sc.cycles.use_denoising = prev_denoise
            sc.cycles.max_bounces = prev_bounces
            sc.cycles.pixel_filter_type = prev_pix_filt
            sc.cycles.filter_width = prev_filt_w
        except Exception:
            pass
        sc.render.film_transparent = prev_transp
        sc.render.filter_size = prev_filter
        sc.render.dither_intensity = prev_dither
        img_set.file_format = prev_fmt
        img_set.color_mode = prev_cm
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


def _map_zones_to_materials(targets: list[Any]) -> dict[str, list[Any]]:
    """Map each semantic zone name (or object/material name) on `targets` to its assigned Blender Material(s)."""
    qfz = _load_quadflow_zones()
    zone_to_mats: dict[str, list[Any]] = {}
    seen_pairs: set[tuple[str, int]] = set()

    def _add(zname: str, mat: Any) -> None:
        if mat is None or not zname:
            return
        key = (zname, mat.as_pointer())
        if key not in seen_pairs:
            seen_pairs.add(key)
            zone_to_mats.setdefault(zname, []).append(mat)

    for ob in targets:
        me = getattr(ob, "data", None)
        if me is None or not getattr(me, "materials", None):
            continue
        mats_list = list(me.materials)
        fallback_lbl = (
            str(ob.get("vf_zone_name") or "").strip()
            or str(ob.get("vf_arch_role") or "").strip()
            or str(ob.get("sc_part") or "").strip()
            or ob.name
        )
        zmap: dict[int, str] = qfz.parse_zone_names(ob) if qfz is not None else {}
        attr_z = me.attributes.get("vf_zone_id") if hasattr(me, "attributes") else None
        if zmap and attr_z is not None and len(attr_z.data) == len(me.polygons):
            for p_i, poly in enumerate(me.polygons):
                mi = int(poly.material_index)
                if 0 <= mi < len(mats_list) and mats_list[mi] is not None:
                    zid = int(attr_z.data[p_i].value)
                    zn = zmap.get(zid) or fallback_lbl
                    _add(zn, mats_list[mi])
                    _add(mats_list[mi].name, mats_list[mi])
        else:
            for m in mats_list:
                if m is not None:
                    _add(fallback_lbl, m)
                    _add(m.name, m)
    return zone_to_mats


def _detect_viewport_studio_hdri_path() -> str | None:
    """Locate the active Layout viewport's Material Preview `studio_light` HDRI (e.g. `city.exr`) if present."""
    bpy = _require_bpy()
    hdri_name = ""
    try:
        for scr in bpy.data.screens:
            for area in scr.areas:
                if area.type == "VIEW_3D":
                    for sp in area.spaces:
                        if sp.type == "VIEW_3D":
                            sl = getattr(getattr(sp, "shading", None), "studio_light", "")
                            if sl:
                                hdri_name = str(sl)
                                break
                if hdri_name:
                    break
            if hdri_name:
                break
    except Exception:
        hdri_name = ""

    if not hdri_name:
        return None
    try:
        datafiles = Path(bpy.utils.resource_path("LOCAL")) / "datafiles" / "studiolights" / "world"
        cand = datafiles / hdri_name
        if cand.is_file():
            return str(cand)
        if not hdri_name.lower().endswith(".exr"):
            cand2 = datafiles / f"{hdri_name}.exr"
            if cand2.is_file():
                return str(cand2)
    except Exception:
        pass
    return None


def _compute_agx_step_multiplier(
    ref_srgb: tuple[float, float, float],
    mod_srgb: tuple[float, float, float],
    *,
    gamma_agx: float = 0.85,
    damping: float = 0.72,
) -> tuple[float, float, float]:
    """Compute damped AgX-compensated linear RGB multiplier in `[0.18, 4.5]`."""
    ref_lin = _srgb_to_linear_np(np.array(ref_srgb, dtype=np.float64))
    mod_lin = _srgb_to_linear_np(np.array(mod_srgb, dtype=np.float64))
    ratio = np.clip((ref_lin + 0.003) / (mod_lin + 0.003), 0.18, 4.5)
    exp_pow = float(damping) / max(float(gamma_agx), 0.35)
    step = np.clip(np.power(ratio, exp_pow), 0.18, 4.5)
    return (float(step[0]), float(step[1]), float(step[2]))


def _compute_secant_step_multiplier(
    prev_total_mult: tuple[float, float, float],
    prev_mod_lin: np.ndarray,
    cur_total_mult: tuple[float, float, float],
    cur_mod_lin: np.ndarray,
    ref_lin: np.ndarray,
) -> tuple[float, float, float]:
    """Per-channel log-space secant update for iteration 2+ convergence under nonlinear AgX/EEVEE tonemapping."""
    out: list[float] = []
    for c in range(3):
        m0 = max(0.18, float(prev_total_mult[c]))
        m1 = max(0.18, float(cur_total_mult[c]))
        y0 = math.log(max(float(prev_mod_lin[c]) + 0.003, 1e-5))
        y1 = math.log(max(float(cur_mod_lin[c]) + 0.003, 1e-5))
        yt = math.log(max(float(ref_lin[c]) + 0.003, 1e-5))
        dm = math.log(m1) - math.log(m0)
        dy = y1 - y0
        if abs(dm) > 1e-3 and abs(dy) > 1e-3 and (dy / dm) > 0.15:
            slope = max(0.25, min(2.5, dy / dm))
            log_step = max(-0.85, min(0.85, (yt - y1) / slope))
            step = math.exp(log_step)
        else:
            ratio = max(0.18, min(4.5, (float(ref_lin[c]) + 0.003) / (float(cur_mod_lin[c]) + 0.003)))
            step = ratio ** 0.72
        out.append(max(0.25, min(4.0, float(step))))
    return (out[0], out[1], out[2])


def _snapshot_material_state(mats_set: set[Any]) -> dict[Any, dict[str, Any]]:
    """Snapshot editable Principled BSDF defaults + calibration nodes so dry-run calibration restores 100% cleanly."""
    snap: dict[Any, dict[str, Any]] = {}
    for m in mats_set:
        nt = getattr(m, "node_tree", None)
        b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None) if nt is not None else None
        if b is None:
            continue
        bc = b.inputs.get("Base Color")
        rg = b.inputs.get("Roughness")
        mt = b.inputs.get("Metallic")
        sp = b.inputs.get("Specular IOR Level") or b.inputs.get("Specular")
        snap[m] = {
            "bc_val": tuple(float(v) for v in bc.default_value) if (bc is not None and not bc.is_linked) else None,
            "bc_src": (bc.links[0].from_socket if (bc is not None and bc.is_linked) else None),
            "r_val": float(rg.default_value) if (rg is not None and not rg.is_linked) else None,
            "r_src": (rg.links[0].from_socket if (rg is not None and rg.is_linked) else None),
            "m_val": float(mt.default_value) if (mt is not None and not mt.is_linked) else None,
            "sp_val": float(sp.default_value) if (sp is not None and not sp.is_linked) else None,
            "diffuse_color": tuple(float(v) for v in getattr(m, "diffuse_color", (0.8, 0.8, 0.8, 1.0))),
            "roughness": float(getattr(m, "roughness", 0.5)),
            "metallic": float(getattr(m, "metallic", 0.0)),
            "had_sc_srgb": "sc_srgb" in m,
            "sc_srgb": list(m["sc_srgb"]) if "sc_srgb" in m else None,
            "had_sc_roughness": "sc_roughness" in m,
            "sc_roughness": m.get("sc_roughness"),
            "had_sc_metallic": "sc_metallic" in m,
            "sc_metallic": m.get("sc_metallic"),
            "had_calib_flag": "vf_pbr_calibrated" in m,
            "prev_calib_flag": m.get("vf_pbr_calibrated"),
            "existing_calib_nodes": {
                n.name for n in nt.nodes if n.name.startswith("VF_Calib_")
            },
        }
    return snap


def _restore_material_state(snap: dict[Any, dict[str, Any]]) -> None:
    """Restore materials from `_snapshot_material_state` with zero leftover calibration nodes."""
    for m, st in snap.items():
        try:
            nt = getattr(m, "node_tree", None)
            if nt is None:
                continue
            b = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if b is None:
                continue
            bc = b.inputs.get("Base Color")
            rg = b.inputs.get("Roughness")
            mt = b.inputs.get("Metallic")
            sp = b.inputs.get("Specular IOR Level") or b.inputs.get("Specular")
            if bc is not None:
                if st["bc_src"] is not None:
                    for lk in list(bc.links):
                        nt.links.remove(lk)
                    nt.links.new(st["bc_src"], bc)
                elif st["bc_val"] is not None:
                    bc.default_value = st["bc_val"]
            if rg is not None:
                if st["r_src"] is not None:
                    for lk in list(rg.links):
                        nt.links.remove(lk)
                    nt.links.new(st["r_src"], rg)
                elif st["r_val"] is not None:
                    rg.default_value = st["r_val"]
            if mt is not None and st["m_val"] is not None:
                mt.default_value = st["m_val"]
            if sp is not None and st["sp_val"] is not None:
                sp.default_value = st["sp_val"]
            for n in list(nt.nodes):
                if n.name.startswith("VF_Calib_") and n.name not in st["existing_calib_nodes"]:
                    nt.nodes.remove(n)
            try:
                m.diffuse_color = st["diffuse_color"]
                m.roughness = st["roughness"]
                m.metallic = st["metallic"]
            except Exception:
                pass
            if st.get("had_sc_srgb"):
                m["sc_srgb"] = st["sc_srgb"]
            elif "sc_srgb" in m:
                del m["sc_srgb"]
            if st.get("had_sc_roughness"):
                m["sc_roughness"] = st["sc_roughness"]
            elif "sc_roughness" in m:
                del m["sc_roughness"]
            if st.get("had_sc_metallic"):
                m["sc_metallic"] = st["sc_metallic"]
            elif "sc_metallic" in m:
                del m["sc_metallic"]
            if st["had_calib_flag"]:
                m["vf_pbr_calibrated"] = st["prev_calib_flag"]
            elif "vf_pbr_calibrated" in m:
                del m["vf_pbr_calibrated"]
        except Exception:
            pass


def calibrate_materials_closed_loop(
    sc: Any,
    targets: list[Any],
    ref_path: str | Path,
    *,
    kind: str = "prop",
    lighting_mode: str = "auto",
    pose: dict[str, Any] | None = None,
    ref_normal_path: str | Path | None = None,
    samples: int = 16,
    res: int = 384,
    max_iters: int = 2,
    target_de00: float = 2.5,
    apply_to_scene: bool = False,
    out_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Closed-loop per-region AgX / EEVEE Color & Roughness Calibration under the asset's ACTUAL lighting.

    Flow:
      1. Frames camera from `pose` (or clean default perspective framing of `targets`).
      2. Extracts per-region pixel masks using the shared `render_model_zone_id_map` pass (`vf_zone_id`
         + `vf_zone_names`), falling back cleanly to a temporary slot-ID emission pass (in `try...finally`)
         for untagged multi-material objects.
      3. Aligns the model masks onto the reference photo (`place_tight_bbox_on_canvas` + NEAREST) and runs
         `extract_region_pbr_targets` (with optional NB3 normal grazing/shadow masking).
      4. Renders 1..`max_iters` fast passes (16 spp @ 384 px) under the category's ACTUAL lighting rig:
           - `studio_negative_fill`: `AgX` + `AgX - High Contrast`, `exposure=-0.35`, negative-fill cards
           - `daylight_outdoor`: `AgX` + Blender 5.3-safe `MULTIPLE_SCATTERING` sky (`aerosol_density` guard)
           - `source_blend_actual`: strictly read-only inside `retexture.preserve_source_blend_context()`,
             preserving the source `.blend`'s actual render engine (`BLENDER_EEVEE` / `CYCLES`),
             `Khronos PBR Neutral` CM, and viewport HDRI (Gotcha #18).
      5. Solves damped AgX-compensated linear RGB multipliers (`[0.18, 4.5]`) on Iter 1 and log-space
         secant refinement on Iter 2 (`< 2.5 dE00`), clamping to `pbr_audit.py` dielectric `[0.0018, 0.85]`
         & bimodal metallic (`<=0.08` or `>=0.85`), and flags Gotcha #12 matte sky-glare & Gotcha #18
         flat EEVEE metallic dark-out.
      6. Restores 100% of scene & material state when `apply_to_scene=False` (or keeps calibrated materials
         while still restoring all scene/lighting/camera/visibility state when `apply_to_scene=True`).
    """
    bpy = _require_bpy()
    bake, core = _load_vflib_mods()
    vf_mats = _import_vflib_sibling("mats")
    vf_retexture = _import_vflib_sibling("retexture")

    tgt_list = [o for o in (targets or _select_scene_targets()) if getattr(o, "type", "") == "MESH"]
    if not tgt_list:
        raise ValueError("calibrate_materials_closed_loop requires at least one target MESH object")

    ref_p = os.path.abspath(str(ref_path))
    if not os.path.isfile(ref_p):
        raise FileNotFoundError(f"Reference image not found: {ref_p}")

    eff_nrm = ref_normal_path if (ref_normal_path and os.path.isfile(str(ref_normal_path))) else find_reference_normal_map(ref_p)
    rig = LightingRigProfile.for_category(kind, explicit_mode=lighting_mode)
    eff_iters = max(1, min(4, int(max_iters)))
    eff_res = max(128, min(1024, int(res)))
    eff_samples = max(4, min(128, int(samples)))

    tmp_dir = tempfile.mkdtemp(prefix="vf_matcalib_")
    out_root = os.path.abspath(str(out_dir)) if out_dir else tmp_dir
    os.makedirs(out_root, exist_ok=True)

    ref_rgba = _load_image_rgba(ref_p)
    rh, rw = ref_rgba.shape[:2]
    ref_fg_mask, ref_bbox, seg_mode = segment_ref_foreground(ref_rgba)
    rx0, ry0, rx1, ry1 = [int(v) for v in ref_bbox]
    bw, bh = max(1, rx1 - rx0), max(1, ry1 - ry0)

    aspect = rw / max(rh, 1)
    ren_x = eff_res if rw >= rh else max(128, int(round(eff_res * aspect)))
    ren_y = eff_res if rh > rw else max(128, int(round(eff_res / max(aspect, 0.25))))

    eff_pose = {
        "lens_mm": float((pose or {}).get("lens_mm", 50.0)),
        "azimuth_deg": float((pose or {}).get("azimuth_deg", 35.0)),
        "elevation_deg": float((pose or {}).get("elevation_deg", 16.0)),
        "roll_deg": float((pose or {}).get("roll_deg", 0.0)),
        "distance_scale": float((pose or {}).get("distance_scale", 1.08)),
    }

    # Snapshot all scene settings + materials before touching anything
    saved_cam = sc.camera
    saved_world = sc.world
    saved_eng = sc.render.engine
    saved_rx, saved_ry = int(sc.render.resolution_x), int(sc.render.resolution_y)
    saved_transp = bool(sc.render.film_transparent)
    saved_fmt = sc.render.image_settings.file_format
    saved_cm = sc.render.image_settings.color_mode
    saved_vt = sc.view_settings.view_transform
    saved_look = sc.view_settings.look
    saved_exp = float(sc.view_settings.exposure)
    saved_gam = float(sc.view_settings.gamma)
    saved_samples = int(getattr(sc.cycles, "samples", 64))
    saved_denoise = bool(getattr(sc.cycles, "use_denoising", True))
    saved_bounces = int(getattr(sc.cycles, "max_bounces", 8))
    saved_hide = {o: bool(o.hide_render) for o in sc.objects}

    zone_to_mats = _map_zones_to_materials(tgt_list)
    all_target_mats: set[Any] = set()
    for ob in tgt_list:
        for m in getattr(ob.data, "materials", ()):
            if m is not None:
                all_target_mats.add(m)
    mat_snapshot = _snapshot_material_state(all_target_mats)

    cam_col = None
    studio_col = None
    temp_world = None
    temp_hdri_img = None
    retex_cm = vf_retexture.preserve_source_blend_context(sc, target_obj=tgt_list[0]) if rig.read_only_source else None

    try:
        if retex_cm is not None:
            retex_cm.__enter__()

        lo, hi = _targets_world_bbox(tgt_list)
        cam_col = core.fresh_collection("__VF_Retex_CalibCam" if rig.read_only_source else "VF_CalibCam_ref")
        cam_d = bpy.data.cameras.new("__VF_Retex_CalibCam" if rig.read_only_source else "VF_CalibCam")
        cam_ob = bpy.data.objects.new(cam_d.name, cam_d)
        cam_col.objects.link(cam_ob)
        _frame_pose_camera(cam_ob, lo, hi, res_x=ren_x, res_y=ren_y, **eff_pose)

        sc.camera = cam_ob
        sc.render.resolution_x = ren_x
        sc.render.resolution_y = ren_y

        # 1. Shared RGB Zone-ID pass (or slot-ID fallback when single-mesh untagged multi-material)
        zone_id_png = os.path.join(tmp_dir, "calib_zone_id.png")
        z_res = render_model_zone_id_map(sc, cam_ob, tgt_list, zone_id_png, engine="eevee")
        z_rgba = _load_image_rgba(zone_id_png)
        qfz = _load_quadflow_zones()

        # Check if targets are untagged single/multi-material -> fallback to temporary slot-ID emission pass
        has_face_tags = bool(np.any((z_rgba[..., 3] == 255) & (z_rgba[..., 0] > 0)))
        distinct_objs = len(z_res.get("obj_index_to_name") or {})
        use_slot_fallback = (not has_face_tags) and distinct_objs == 1 and len(all_target_mats) > 1

        mod_region_masks: dict[str, np.ndarray] = {}
        mask_source = "vf_zone_id" if has_face_tags else "object_pass_index"
        if use_slot_fallback:
            slot_png = os.path.join(tmp_dir, "calib_slot_id.png")
            slot_png, id_to_mname, mname_to_obj = _render_slot_id_fallback_map(sc, cam_ob, tgt_list, slot_png, engine="eevee")
            s_rgba = _load_image_rgba(slot_png)
            valid_s = s_rgba[..., 3] == 255
            s_ids = s_rgba[..., 0].astype(np.int32)
            for mid, mname in id_to_mname.items():
                mk = valid_s & (s_ids == mid)
                if int(mk.sum()) >= 12:
                    mod_region_masks[mname] = mk
                    zone_to_mats.setdefault(mname, [mname_to_obj[mname]])
            mask_source = "material_slot_fallback"
        else:
            if qfz is not None and hasattr(qfz, "extract_region_masks_from_zone_map"):
                mod_region_masks = qfz.extract_region_masks_from_zone_map(
                    z_rgba, z_res.get("zone_lookup") or {}, merge_by_zone_name=True
                )
            else:
                valid_z = z_rgba[..., 3] == 255
                zid_a = z_rgba[..., 0].astype(np.int32)
                oid_a = z_rgba[..., 1].astype(np.int32) + (z_rgba[..., 2].astype(np.int32) << 8)
                pk_a = (oid_a << 8) | zid_a
                z_lk = z_res.get("zone_lookup") or {}
                for pk_v in np.unique(pk_a[valid_z]):
                    pk_i = int(pk_v)
                    if pk_i == 0:
                        continue
                    oi_i, zi_i = pk_i >> 8, pk_i & 0xFF
                    hit = z_lk.get((oi_i, zi_i)) or z_lk.get((oi_i, 0))
                    lbl = hit[1] if isinstance(hit, tuple) else str(hit or f"obj_{oi_i}")
                    mk = valid_z & (pk_a == pk_i)
                    if int(mk.sum()) >= 12:
                        mod_region_masks[lbl] = (mod_region_masks[lbl] | mk) if lbl in mod_region_masks else mk

        # Align model masks onto reference canvas using exact NEAREST tight-bbox placement
        mod_fg = np.zeros((ren_y, ren_x), dtype=bool)
        for mk in mod_region_masks.values():
            mod_fg |= mk
        if not bool(np.any(mod_fg)):
            raise RuntimeError("Zone-ID calibration pass rendered 0 visible target pixels.")

        mx0, my0, mx1, my1 = _mask_bbox(mod_fg)
        mw_b, mh_b = max(1, mx1 - mx0), max(1, my1 - my0)
        sc_align = min(float(bw) / float(mw_b), float(bh) / float(mh_b))
        nw_a = max(1, int(round(mw_b * sc_align)))
        nh_a = max(1, int(round(mh_b * sc_align)))
        ox_a = rx0 + (bw - nw_a) // 2
        oy_a = ry0 + (bh - nh_a) // 2
        xs_nn = np.clip(np.rint(np.linspace(mx0, mx1 - 1, nw_a)).astype(np.int32), 0, ren_x - 1)
        ys_nn = np.clip(np.rint(np.linspace(my0, my1 - 1, nh_a)).astype(np.int32), 0, ren_y - 1)

        # Refine `(ox_a, oy_a)` with a fast micro core-shift maximizing foreground IoU against `ref_fg_mask`
        # so thin stripes/bands (e.g. gold braid between dark wool & mohair) align cleanly before sampling!
        fg_patch = mod_fg[ys_nn[:, None], xs_nn[None, :]]
        best_iou = -1.0
        best_ox, best_oy = ox_a, oy_a
        step_s = max(1, int(round(0.015 * float(max(bw, bh)))))
        for pass_step in (step_s, max(1, step_s // 2)):
            cand_ox, cand_oy = best_ox, best_oy
            for dy_s in (-pass_step, 0, pass_step):
                for dx_s in (-pass_step, 0, pass_step):
                    tx, ty = cand_ox + dx_s, cand_oy + dy_s
                    px0, py0 = max(0, tx), max(0, ty)
                    px1, py1 = min(rw, tx + nw_a), min(rh, ty + nh_a)
                    if px1 <= px0 or py1 <= py0:
                        continue
                    sub_m = fg_patch[py0 - ty : py1 - ty, px0 - tx : px1 - tx]
                    sub_r = ref_fg_mask[py0:py1, px0:px1]
                    inter = int(np.logical_and(sub_m, sub_r).sum())
                    union = int(fg_patch.sum()) + int(ref_fg_mask.sum()) - inter
                    sc_iou = float(inter) / float(max(union, 1))
                    if sc_iou > best_iou + 1e-6:
                        best_iou = sc_iou
                        best_ox, best_oy = tx, ty
        ox_a, oy_a = best_ox, best_oy

        dx0_c, dy0_c = max(0, ox_a), max(0, oy_a)
        dx1_c, dy1_c = min(rw, ox_a + nw_a), min(rh, oy_a + nh_a)

        def _erode4(m_in: np.ndarray, iters: int = 1) -> np.ndarray:
            out_m = m_in
            for _ in range(max(0, int(iters))):
                if out_m.shape[0] < 3 or out_m.shape[1] < 3:
                    break
                nxt = np.zeros_like(out_m)
                nxt[1:-1, 1:-1] = (
                    out_m[1:-1, 1:-1]
                    & out_m[:-2, 1:-1]
                    & out_m[2:, 1:-1]
                    & out_m[1:-1, :-2]
                    & out_m[1:-1, 2:]
                )
                out_m = nxt
            return out_m

        erode_px = max(1, min(3, int(round(0.004 * float(max(bw, bh))))))
        ref_region_masks: dict[str, np.ndarray] = {}
        for zname, mk in mod_region_masks.items():
            patch = mk[ys_nn[:, None], xs_nn[None, :]]
            canvas = np.zeros((rh, rw), dtype=bool)
            if dx1_c > dx0_c and dy1_c > dy0_c:
                canvas[dy0_c:dy1_c, dx0_c:dx1_c] = patch[dy0_c - oy_a : dy1_c - oy_a, dx0_c - ox_a : dx1_c - ox_a]
            ref_ov = canvas & ref_fg_mask
            base_m = ref_ov if int(ref_ov.sum()) >= 12 else (canvas if int(canvas.sum()) >= 12 else None)
            if base_m is None:
                continue
            # Trim outer 1..3 px zone border when enough core pixels survive so adjacent dark/light zones
            # never bleed into narrow bands (e.g. wool/mohair contaminating a thin gold braid stripe!)
            eroded = _erode4(base_m, iters=erode_px)
            if int(eroded.sum()) >= max(24, int(0.25 * int(base_m.sum()))):
                ref_region_masks[zname] = eroded
            else:
                eroded1 = _erode4(base_m, iters=1)
                ref_region_masks[zname] = eroded1 if int(eroded1.sum()) >= 16 else base_m

        # 2. Extract clean diffuse reference targets per semantic region
        ref_targets = extract_region_pbr_targets(
            ref_rgba,
            ref_region_masks,
            ref_normal_img=str(eff_nrm) if eff_nrm is not None else None,
            seg_mode=seg_mode,
            kind=kind,
        )

        # 3. Configure ACTUAL category-matched lighting rig
        if rig.mode == "studio_negative_fill":
            studio_col, temp_world = setup_product_verification_studio(sc, lo, hi, white_bg=True)
            bake.enable_cycles_gpu(sc, use_denoising=True)
            sc.cycles.samples = eff_samples
            sc.cycles.max_bounces = 6
            sc.view_settings.view_transform = rig.view_transform
            try:
                sc.view_settings.look = rig.look
            except Exception:
                pass
            sc.view_settings.exposure = rig.exposure
            sc.view_settings.gamma = rig.gamma
        elif rig.mode == "daylight_outdoor":
            temp_world = _setup_daylight_calibration_world(sc, rig)
            bake.enable_cycles_gpu(sc, use_denoising=True)
            sc.cycles.samples = eff_samples
            sc.cycles.max_bounces = 6
            sc.view_settings.view_transform = rig.view_transform
            try:
                sc.view_settings.look = rig.look
            except Exception:
                pass
            sc.view_settings.exposure = rig.exposure
            sc.view_settings.gamma = rig.gamma
        else:
            # `source_blend_actual`: strictly keep source engine (EEVEE / Cycles) + source CM (e.g. Khronos PBR Neutral)!
            # If source world is empty/None, attach active viewport Material Preview studio HDRI temporarily (restored by preserve_source_blend_context)
            if sc.world is None:
                hdri_p = _detect_viewport_studio_hdri_path()
                temp_world = bpy.data.worlds.new("__VF_Retex_CalibWorld")
                if getattr(temp_world, "node_tree", None) is None:
                    temp_world.use_nodes = True
                nt_w = temp_world.node_tree
                nt_w.nodes.clear()
                w_out = nt_w.nodes.new("ShaderNodeOutputWorld")
                bg = nt_w.nodes.new("ShaderNodeBackground")
                bg.inputs["Strength"].default_value = 1.0
                if hdri_p and os.path.isfile(hdri_p):
                    env_n = nt_w.nodes.new("ShaderNodeTexEnvironment")
                    temp_hdri_img = bpy.data.images.load(hdri_p, check_existing=True)
                    env_n.image = temp_hdri_img
                    nt_w.links.new(env_n.outputs["Color"], bg.inputs["Color"])
                else:
                    bg.inputs["Color"].default_value = (0.62, 0.65, 0.70, 1.0)
                nt_w.links.new(bg.outputs["Background"], w_out.inputs["Surface"])
                sc.world = temp_world
            if sc.render.engine == "CYCLES":
                bake.enable_cycles_gpu(sc, use_denoising=True)
                sc.cycles.samples = eff_samples

        # Hide non-target objects unless in `source_blend_actual` or studio rig cards/lights
        keep_visible = set(tgt_list)
        if studio_col is not None:
            keep_visible.update(studio_col.objects)
        if not rig.read_only_source:
            for o in sc.objects:
                if o.type == "MESH":
                    o.hide_render = o not in keep_visible

        sc.camera = cam_ob
        sc.render.resolution_x = ren_x
        sc.render.resolution_y = ren_y
        sc.render.film_transparent = True
        sc.render.image_settings.file_format = "PNG"
        sc.render.image_settings.color_mode = "RGBA"

        # 4. Closed-loop render + Lab delta + damped AgX / secant calibration loop
        cum_mult: dict[str, tuple[float, float, float]] = {zn: (1.0, 1.0, 1.0) for zn in ref_targets}
        prev_mult_hist: dict[str, tuple[float, float, float]] = {}
        prev_mod_lin_hist: dict[str, np.ndarray] = {}
        initial_de00: dict[str, float] = {}
        final_de00: dict[str, float] = {}
        final_mod_lab: dict[str, tuple[float, float, float]] = {}
        final_mod_hex: dict[str, str] = {}
        region_flags: dict[str, list[str]] = {zn: [] for zn in ref_targets}
        region_rough_delta: dict[str, float] = {zn: 0.0 for zn in ref_targets}
        region_spec_ior: dict[str, float | None] = {zn: None for zn in ref_targets}
        region_metal_target: dict[str, float | None] = {zn: None for zn in ref_targets}
        iter_history: list[dict[str, Any]] = []
        render_paths: list[str] = []

        # Helper to render & measure per-region model Lab/sRGB
        def _measure_render(iter_idx: int) -> tuple[dict[str, dict[str, Any]], str]:
            out_png = os.path.join(out_root, f"calib_iter_{iter_idx:02d}.png")
            bake.render_still_safe(sc, out_png, cooldown=0.0)
            render_paths.append(out_png)
            m_rgba = _load_image_rgba(out_png)
            m_srgb = m_rgba[..., :3].astype(np.float64) / 255.0
            m_lin = _srgb_to_linear_np(m_srgb)
            m_lab = rgb_srgb_to_lab(m_srgb)
            measured: dict[str, dict[str, Any]] = {}
            for zn, mk in mod_region_masks.items():
                if zn not in ref_targets:
                    continue
                valid_m = mk & (m_rgba[..., 3] >= 200)
                if int(valid_m.sum()) < 8:
                    continue
                L_v = m_lab[..., 0][valid_m]
                p20, p78 = float(np.percentile(L_v, 20)), float(np.percentile(L_v, 78))
                body = valid_m & (m_lab[..., 0] >= p20) & (m_lab[..., 0] <= max(p78, p20 + 0.5))
                if int(body.sum()) < 8:
                    body = valid_m
                lin_med = np.median(m_lin[body], axis=0)
                srgb_med = tuple(float(c) for c in _linear_to_srgb_np(lin_med))
                lab_med = tuple(float(c) for c in np.median(m_lab[body], axis=0))
                spec_c = max(0.0, (float(np.percentile(L_v, 95)) - float(np.percentile(L_v, 50))) / 100.0)
                measured[zn] = {
                    "lin_med": lin_med,
                    "srgb_med": srgb_med,
                    "lab_med": lab_med,
                    "spec_contrast": spec_c,
                }
            return measured, out_png

        is_eevee_actual = str(sc.render.engine).upper().startswith("BLENDER_EEVEE")

        # Detect single-material multi-zone texture atlases (e.g. Roblox UGC 1-material hats where
        # dark wool + bright gold + patent leather share ONE Principled BSDF!). Mutating that shared
        # material with the first zone's multiplier would destroy every other zone on the atlas!
        mat_ptr_to_zones: dict[int, set[str]] = {}
        for zn in ref_targets:
            for m_obj in (zone_to_mats.get(zn) or []):
                mat_ptr_to_zones.setdefault(m_obj.as_pointer(), set()).add(zn)
        shared_atlas_mat_ptrs = {ptr for ptr, zset in mat_ptr_to_zones.items() if len(zset) >= 2}
        all_zones_shared_atlas = bool(ref_targets) and all(
            bool(zone_to_mats.get(zn)) and all(m_obj.as_pointer() in shared_atlas_mat_ptrs for m_obj in (zone_to_mats.get(zn) or []))
            for zn in ref_targets
        )

        for it in range(eff_iters + 1):
            meas, r_png = _measure_render(it)
            iter_de: dict[str, float] = {}
            all_converged = True

            for zn, tgt in ref_targets.items():
                m_info = meas.get(zn)
                if m_info is None:
                    continue
                de = ciede2000(tgt.diffuse_lab, m_info["lab_med"])
                iter_de[zn] = round(de, 3)
                if it == 0:
                    initial_de00[zn] = de
                final_de00[zn] = de
                final_mod_lab[zn] = m_info["lab_med"]
                final_mod_hex[zn] = _rgb01_to_hex(m_info["srgb_med"])
                if de > float(target_de00):
                    all_converged = False

                # Check Gotcha #12 (matte sky-glare) & Gotcha #18 (EEVEE flat metallic dark-out) on Iter 0
                if it == 0:
                    mats_for_z = zone_to_mats.get(zn) or []
                    if mats_for_z and all(m.as_pointer() in shared_atlas_mat_ptrs for m in mats_for_z):
                        if "shared_atlas_per_zone_only" not in region_flags[zn]:
                            region_flags[zn].append("shared_atlas_per_zone_only")
                    cur_r_vals = [float(m.get("sc_roughness", getattr(m, "roughness", 0.5))) for m in mats_for_z]
                    cur_m_vals = [float(m.get("sc_metallic", getattr(m, "metallic", 0.0))) for m in mats_for_z]
                    avg_r = sum(cur_r_vals) / len(cur_r_vals) if cur_r_vals else 0.5
                    avg_m = sum(cur_m_vals) / len(cur_m_vals) if cur_m_vals else 0.0

                    # Gotcha #12: Matte fabric/canvas/wool (`rough >= 0.72`) showing excess specular sheen (`L_mod > L_ref + 5` or elevated specular)
                    if (
                        tgt.estimated_roughness_range[0] >= 0.60
                        and avg_m < 0.2
                        and (m_info["spec_contrast"] > tgt.specular_contrast + 0.06 or (m_info["lab_med"][0] > tgt.diffuse_lab[0] + 6.0 and avg_r >= 0.70))
                    ):
                        region_spec_ior[zn] = 0.07
                        if "gotcha_12_matte_specular_glare" not in region_flags[zn]:
                            region_flags[zn].append("gotcha_12_matte_specular_glare")

                    # Gotcha #18: EEVEE actual-workspace high-metallic flat surface turning dark gray vs light/bright ref
                    if (
                        is_eevee_actual
                        and avg_m >= 0.40
                        and tgt.diffuse_lab[0] >= 55.0
                        and (tgt.diffuse_lab[0] - m_info["lab_med"][0]) >= 12.0
                    ):
                        region_metal_target[zn] = 0.06
                        if "gotcha_18_eevee_metallic_darkout" not in region_flags[zn]:
                            region_flags[zn].append("gotcha_18_eevee_metallic_darkout")
                    elif tgt.estimated_metallic_hint >= 0.68 and avg_m < 0.50 and not is_eevee_actual:
                        region_metal_target[zn] = 0.90

                    # Roughness contrast delta (if model specular contrast deviates from ref)
                    r_lo, r_hi = tgt.estimated_roughness_range
                    r_mid = 0.5 * (r_lo + r_hi)
                    if abs(m_info["spec_contrast"] - tgt.specular_contrast) >= 0.08:
                        region_rough_delta[zn] = max(-0.25, min(0.25, r_mid - avg_r))

            mean_de = round(sum(iter_de.values()) / max(len(iter_de), 1), 3) if iter_de else 0.0
            iter_history.append(
                {
                    "iter": it,
                    "render_path": r_png,
                    "mean_de00": mean_de,
                    "per_region_de00": iter_de,
                }
            )

            # Always compute per-zone AgX-compensated recommended multipliers even on single-material atlases!
            ref_lin_by_z = {zn: _srgb_to_linear_np(np.array(tgt.diffuse_srgb, dtype=np.float64)) for zn, tgt in ref_targets.items()}
            applied_mat_ptrs: set[int] = set()
            did_mutate_any_mat = False
            for zn, tgt in ref_targets.items():
                m_info = meas.get(zn)
                if m_info is None:
                    continue
                if it == 0 or zn not in prev_mod_lin_hist:
                    step_m = _compute_agx_step_multiplier(tgt.diffuse_srgb, m_info["srgb_med"])
                else:
                    step_m = _compute_secant_step_multiplier(
                        prev_mult_hist[zn],
                        prev_mod_lin_hist[zn],
                        cum_mult[zn],
                        m_info["lin_med"],
                        ref_lin_by_z[zn],
                    )
                prev_mult_hist[zn] = cum_mult[zn]
                prev_mod_lin_hist[zn] = m_info["lin_med"].copy()
                new_cum = tuple(max(0.18, min(4.5, cum_mult[zn][c] * step_m[c])) for c in range(3))
                cum_mult[zn] = new_cum

                if it >= eff_iters or all_converged or all_zones_shared_atlas:
                    continue

                # Apply fresh from snapshot ONLY to dedicated per-zone materials (never overwrite a shared
                # multi-zone texture atlas BSDF with one single zone's multiplier!)
                calib_payload: dict[str, Any] = {
                    "base_color_mult": new_cum,
                    "roughness_delta": region_rough_delta[zn] if abs(region_rough_delta[zn]) > 1e-3 else None,
                    "metallic_target": region_metal_target[zn],
                    "specular_ior_level": region_spec_ior[zn],
                }
                for m_obj in zone_to_mats.get(zn) or []:
                    ptr = m_obj.as_pointer()
                    if ptr in applied_mat_ptrs or ptr in shared_atlas_mat_ptrs:
                        continue
                    applied_mat_ptrs.add(ptr)
                    if m_obj in mat_snapshot:
                        _restore_material_state({m_obj: mat_snapshot[m_obj]})
                    vf_mats.apply_pbr_calibration(m_obj, calib_payload, strength=1.0)
                    did_mutate_any_mat = True

            if it >= eff_iters or all_converged or not iter_de or not did_mutate_any_mat:
                break

        # Build structured per-region calibration recommendations
        regions_out: dict[str, dict[str, Any]] = {}
        for zn, tgt in ref_targets.items():
            d0 = initial_de00.get(zn)
            df = final_de00.get(zn)
            m_lab = final_mod_lab.get(zn, tgt.diffuse_lab)
            dL = float(m_lab[0] - tgt.diffuse_lab[0])
            da = float(m_lab[1] - tgt.diffuse_lab[1])
            db = float(m_lab[2] - tgt.diffuse_lab[2])
            regions_out[zn] = {
                "zone_name": zn,
                "materials": [m.name for m in (zone_to_mats.get(zn) or [])],
                "target": tgt.to_dict(),
                "rendered_srgb_hex": final_mod_hex.get(zn, tgt.diffuse_srgb_hex),
                "rendered_lab": [round(c, 3) for c in m_lab],
                "lab_delta": {"dL": round(dL, 3), "da": round(da, 3), "db": round(db, 3)},
                "initial_de00": round(d0, 3) if d0 is not None else None,
                "final_de00": round(df, 3) if df is not None else None,
                "converged": bool(df is not None and df <= float(target_de00)),
                "recommended": {
                    "base_color_mult": [round(c, 4) for c in cum_mult[zn]],
                    "roughness_delta": round(region_rough_delta[zn], 3),
                    "metallic_target": region_metal_target[zn],
                    "specular_ior_level": region_spec_ior[zn],
                },
                "flags": list(region_flags[zn]),
            }

        init_vals = [v for v in initial_de00.values() if v is not None]
        fin_vals = [v for v in final_de00.values() if v is not None]
        report = {
            "ok": True,
            "ref_path": ref_p,
            "ref_normal_path": str(eff_nrm) if eff_nrm is not None else None,
            "kind": kind,
            "lighting_rig": rig.to_dict(),
            "mask_source": mask_source,
            "segmentation_mode": seg_mode,
            "shared_multi_zone_atlas": bool(shared_atlas_mat_ptrs),
            "applied_to_scene": bool(apply_to_scene),
            "target_de00": float(target_de00),
            "initial_mean_de00": round(sum(init_vals) / max(len(init_vals), 1), 3) if init_vals else None,
            "final_mean_de00": round(sum(fin_vals) / max(len(fin_vals), 1), 3) if fin_vals else None,
            "converged": all(v <= float(target_de00) for v in fin_vals) if fin_vals else False,
            "iterations": iter_history,
            "regions": regions_out,
        }

        if not apply_to_scene:
            _restore_material_state(mat_snapshot)

        if out_dir:
            rep_file = os.path.join(out_root, "material_calibration_report.json")
            Path(rep_file).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
            report["report_path"] = rep_file
        return report
    finally:
        if not apply_to_scene:
            _restore_material_state(mat_snapshot)
        if cam_col is not None and cam_col.name in bpy.data.collections:
            core.clear_collection(cam_col)
            bpy.data.collections.remove(cam_col)
        if studio_col is not None and studio_col.name in bpy.data.collections:
            core.clear_collection(studio_col)
            bpy.data.collections.remove(studio_col)
        if retex_cm is not None:
            # Always restore source .blend context cleanly (zero mutations to engine/CM/world/siblings!)
            retex_cm.__exit__(None, None, None)
        else:
            for o, hr in saved_hide.items():
                try:
                    if o and o.name in bpy.data.objects:
                        o.hide_render = hr
                except ReferenceError:
                    pass
            sc.world = saved_world
            sc.render.engine = saved_eng
            try:
                sc.view_settings.view_transform = saved_vt
                sc.view_settings.look = saved_look
            except Exception:
                pass
            sc.view_settings.exposure = saved_exp
            sc.view_settings.gamma = saved_gam
            try:
                sc.cycles.samples = saved_samples
                sc.cycles.use_denoising = saved_denoise
                sc.cycles.max_bounces = saved_bounces
            except Exception:
                pass
            if temp_world is not None and temp_world.name in bpy.data.worlds:
                try:
                    bpy.data.worlds.remove(temp_world)
                except Exception:
                    pass
        # Restore camera, resolution, film transparency, and image settings unconditionally (incl. source_blend_actual!)
        sc.camera = saved_cam
        sc.render.resolution_x = saved_rx
        sc.render.resolution_y = saved_ry
        sc.render.film_transparent = saved_transp
        sc.render.image_settings.file_format = saved_fmt
        sc.render.image_settings.color_mode = saved_cm
        if temp_hdri_img is not None:
            try:
                if temp_hdri_img.users == 0 and temp_hdri_img.name in bpy.data.images:
                    bpy.data.images.remove(temp_hdri_img)
            except Exception:
                pass
        try:
            import shutil

            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass

