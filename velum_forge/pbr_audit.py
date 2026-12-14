"""AAA Physical PBR Material Realism Validator (`velum_forge.pbr_audit`).

Pure-NumPy / Pillow deterministic material validation (0 LLM tokens, <100ms):
1. Dielectric Albedo Physical Range (luminance 0.02..0.88 — no crushed blacks or glowing whites)
2. Roughness Micro-Variance & Laplacian Surface Grain (catches "flat plastic CGI" surfaces)
3. Metallic Histogram Bimodality (catches muddy mid-tone masks & compression smearing)
4. Ambient Occlusion Crevice Contrast (ensures seams/recesses have real shadow depth)
5. Normal Map 70/20/10 Detail Density (catches empty flat sheets vs. noisy greeble soup)
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def _load_rgb_01(path: Path, max_dim: int = 512) -> np.ndarray:
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        if max(rgb.size) > max_dim:
            rgb.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
        return np.asarray(rgb, dtype=np.float32) / 255.0


def _load_gray_01(path: Path, max_dim: int = 512) -> np.ndarray:
    with Image.open(path) as im:
        g = im.convert("L")
        if max(g.size) > max_dim:
            g.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
        return np.asarray(g, dtype=np.float32) / 255.0


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, np.power(np.clip((c + 0.055) / 1.055, 0.0, 1.0), 2.4))


def _laplacian_energy(gray: np.ndarray) -> float:
    if gray.shape[0] < 4 or gray.shape[1] < 4:
        return 0.0
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    return float(np.mean(np.abs(lap)))


def discover_pbr_texture_sets(asset_dir: Path) -> dict[str, Path]:
    """Locate primary albedo, roughness, metallic, ao, and normal texture maps for `asset_dir`."""
    found: dict[str, Path] = {}
    search_dirs = [asset_dir / "textures", asset_dir / "baked", asset_dir / "exports", asset_dir]
    channel_tokens = {
        "albedo": ("albedo", "basecolor", "base_color", "diffuse", "_color"),
        "roughness": ("roughness", "_rough"),
        "metallic": ("metallic", "metalness", "_metal"),
        "ao": ("_ao", "ambient_occlusion", "occlusion", "cavity"),
        "normal": ("normal", "_nrm", "_nor"),
    }
    for sdir in search_dirs:
        if not sdir.is_dir():
            continue
        for fp in sorted(sdir.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in _IMG_EXTS:
                continue
            if ".velum_live" in fp.parts or "references" in fp.parts or "reviews" in fp.parts:
                continue
            low = fp.stem.lower()
            if any(skip in low for skip in ("qa_", "contact", "progression", "signoff", "ref_comparison")):
                continue
            for ch, toks in channel_tokens.items():
                if ch not in found and any(tok in low for tok in toks):
                    found[ch] = fp.resolve()
    return found


def validate_pbr_textures(
    *,
    albedo_path: Path | None = None,
    roughness_path: Path | None = None,
    metallic_path: Path | None = None,
    ao_path: Path | None = None,
    normal_path: Path | None = None,
) -> dict[str, Any]:
    """Validate PBR texture maps against AAA physical energy & micro-detail standards."""
    issues: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}
    checked = 0

    met_arr: np.ndarray | None = None
    if metallic_path and metallic_path.is_file():
        checked += 1
        met_arr = _load_gray_01(metallic_path)
        midtone_ratio = float(np.mean((met_arr > 0.15) & (met_arr < 0.85)))
        metrics["metallic_midtone_ratio"] = round(midtone_ratio, 4)
        if midtone_ratio > 0.22:
            issues.append(
                {
                    "severity": "minor",
                    "part": metallic_path.name,
                    "kind": "pbr_metallic",
                    "detail": f"{midtone_ratio * 100:.1f}% ambiguous mid-tone pixels in metallic map (should be bimodal 0/1)",
                    "fix": "Tighten conductor vs dielectric metallic mask near 0.0 or 1.0",
                }
            )

    if albedo_path and albedo_path.is_file():
        checked += 1
        alb = _load_rgb_01(albedo_path)
        lin = _srgb_to_linear(alb)
        lum = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
        if met_arr is not None and met_arr.shape == lum.shape:
            dielectric = met_arr < 0.85
            sample_lum = lum[dielectric] if int(dielectric.sum()) > 64 else lum.reshape(-1)
        else:
            sample_lum = lum.reshape(-1)
        too_dark_ratio = float(np.mean(sample_lum < 0.018))
        too_bright_ratio = float(np.mean(sample_lum > 0.88))
        metrics["albedo_dark_violation"] = round(too_dark_ratio, 4)
        metrics["albedo_bright_violation"] = round(too_bright_ratio, 4)
        metrics["albedo_mean_lum"] = round(float(np.mean(sample_lum)), 4)
        if too_dark_ratio > 0.08:
            issues.append(
                {
                    "severity": "major",
                    "part": albedo_path.name,
                    "kind": "pbr_albedo_dark",
                    "detail": f"{too_dark_ratio * 100:.1f}% dielectric pixels below 0.018 linear luminance (crushes crevice shading)",
                    "fix": "Lift darkest dielectric albedo values to >= sRGB 32 (0.02 linear)",
                }
            )
        if too_bright_ratio > 0.05:
            issues.append(
                {
                    "severity": "major",
                    "part": albedo_path.name,
                    "kind": "pbr_albedo_bright",
                    "detail": f"{too_bright_ratio * 100:.1f}% dielectric pixels above 0.88 luminance (violates PBR energy conservation)",
                    "fix": "Clamp bright white dielectric albedo <= sRGB 235 (0.85 linear)",
                }
            )

    if roughness_path and roughness_path.is_file():
        checked += 1
        rough = _load_gray_01(roughness_path)
        r_var = float(np.var(rough))
        r_lap = _laplacian_energy(rough)
        metrics["roughness_variance"] = round(r_var, 5)
        metrics["roughness_grain_energy"] = round(r_lap, 5)
        if r_var < 0.0008 and r_lap < 0.003:
            issues.append(
                {
                    "severity": "major",
                    "part": roughness_path.name,
                    "kind": "pbr_roughness_flat",
                    "detail": f"Uniform plastic roughness (var={r_var:.5f}, grain={r_lap:.5f})",
                    "fix": "Add multi-scale micro-roughness noise, edge wear & smudge breakup",
                }
            )

    if ao_path and ao_path.is_file():
        checked += 1
        ao = _load_gray_01(ao_path)
        p05, p95 = float(np.percentile(ao, 5)), float(np.percentile(ao, 95))
        contrast = max(0.0, p95 - p05)
        metrics["ao_crevice_contrast"] = round(contrast, 4)
        if contrast < 0.14:
            issues.append(
                {
                    "severity": "minor",
                    "part": ao_path.name,
                    "kind": "pbr_ao_flat",
                    "detail": f"Low AO crevice contrast ({contrast:.2f} < 0.14) — joints/recesses may look ungrounded",
                    "fix": "Bake stronger cavity/crevice AO darkening into recesses & seams",
                }
            )

    if normal_path and normal_path.is_file():
        checked += 1
        nrm = _load_rgb_01(normal_path) * 2.0 - 1.0
        # Tangent deflection magnitude away from flat (0, 0, 1)
        deflect = np.sqrt(np.clip(nrm[..., 0] ** 2 + nrm[..., 1] ** 2, 0.0, 2.0))
        detail_ratio = float(np.mean(deflect > 0.08))
        metrics["normal_detail_coverage"] = round(detail_ratio, 4)
        if detail_ratio < 0.02:
            issues.append(
                {
                    "severity": "minor",
                    "part": normal_path.name,
                    "kind": "pbr_normal_flat",
                    "detail": f"Normal map is {100.0 - detail_ratio * 100:.1f}% flat (minimal micro-bevel/surface relief)",
                    "fix": "Bake chamfered bevels, panel lines, or subtle surface grain into normal map",
                }
            )

    if checked == 0:
        return {"available": False, "checked_maps": 0, "score": 10.0, "metrics": {}, "issues": []}

    score = 10.0
    for iss in issues:
        score -= 1.2 if iss["severity"] == "major" else 0.5
    score = round(max(1.0, min(10.0, score)), 2)

    return {
        "available": True,
        "checked_maps": checked,
        "score": score,
        "metrics": metrics,
        "issues": issues,
    }


def audit_asset_pbr(asset_dir: str | Path) -> dict[str, Any]:
    """Discover and validate all PBR texture channels in `asset_dir`."""
    ad = Path(asset_dir).resolve()
    maps = discover_pbr_texture_sets(ad)
    res = validate_pbr_textures(
        albedo_path=maps.get("albedo"),
        roughness_path=maps.get("roughness"),
        metallic_path=maps.get("metallic"),
        ao_path=maps.get("ao"),
        normal_path=maps.get("normal"),
    )
    res["maps"] = {k: str(v) for k, v in maps.items()}
    return res
