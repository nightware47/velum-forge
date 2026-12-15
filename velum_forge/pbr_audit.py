"""Deterministic Physical PBR Texture Map Validator (`velum_forge.pbr_audit`).

Pure-NumPy / Pillow deterministic material validation (0 LLM tokens, <100ms, 0 Blender):
1. UV Gutter & Transparency Exclusion (ignores alpha==0 and border-connected unbaked black margins)
2. Dielectric Albedo Physical Range (calibrated for dark anodized metal / firearms / black granite,
   excluding conductor/semi-metallic pixels >= 0.50 metallic)
3. Roughness Micro-Variance & Laplacian Surface Grain (catches uniform plastic surfaces while
   honoring intentional <=32px Roblox SurfaceAppearance flat non-zero swatches per Rule #6)
4. Metallic Histogram Bimodality (catches muddy mid-tone masks & compression smearing)
5. Ambient Occlusion Crevice Contrast (ensures seams/recesses have real shadow depth)
6. Normal Map Detail Coverage (catches empty flat sheets vs sculpted/beveled relief)
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image


_IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")
_DARK_MATERIAL_KINDS = {"weapon", "retexture", "cad", "vehicle", "dark_stone", "metal", "ugc"}
_SKIP_DIR_NAMES = {".velum_live", ".qa-out", "references", "reviews", "renders", "previews", "ref_masks"}
_SKIP_STEM_TOKENS = (
    "qa_",
    "contact",
    "progression",
    "signoff",
    "ref_comparison",
    "normal_verification",
    "_relief_sheet",
    "_normal_nb",
    "_depth_nb",
)


def _load_rgba_01(path: Path, max_dim: int = 512) -> tuple[np.ndarray, tuple[int, int]]:
    with Image.open(path) as im:
        native_size = (int(im.width), int(im.height))
        rgba = im.convert("RGBA")
        if max(rgba.size) > max_dim:
            rgba.thumbnail((max_dim, max_dim), Image.Resampling.BILINEAR)
        arr = np.asarray(rgba, dtype=np.float32) / 255.0
        return arr, native_size


def _load_gray_01(path: Path, max_dim: int = 512, *, nearest: bool = False) -> tuple[np.ndarray, tuple[int, int]]:
    with Image.open(path) as im:
        native_size = (int(im.width), int(im.height))
        g = im.convert("L")
        if max(g.size) > max_dim:
            resamp = Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR
            g.thumbnail((max_dim, max_dim), resamp)
        return np.asarray(g, dtype=np.float32) / 255.0, native_size


def _srgb_to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, np.power(np.clip((c + 0.055) / 1.055, 0.0, 1.0), 2.4))


def _laplacian_energy(gray: np.ndarray, mask: np.ndarray | None = None) -> float:
    if gray.shape[0] < 4 or gray.shape[1] < 4:
        return 0.0
    lap = (
        -4.0 * gray[1:-1, 1:-1]
        + gray[:-2, 1:-1]
        + gray[2:, 1:-1]
        + gray[1:-1, :-2]
        + gray[1:-1, 2:]
    )
    if mask is not None and mask.shape == gray.shape:
        inner = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
        if int(inner.sum()) >= 16:
            return float(np.mean(np.abs(lap[inner])))
    return float(np.mean(np.abs(lap)))


def _border_connected_black_mask(rgb: np.ndarray, eps: float = 1e-4) -> np.ndarray:
    """Return boolean mask of exact-black `(0, 0, 0)` UV gutter pixels connected to the image border."""
    h, w = rgb.shape[:2]
    is_black = (rgb[..., 0] <= eps) & (rgb[..., 1] <= eps) & (rgb[..., 2] <= eps)
    if not bool(is_black.any()):
        return np.zeros((h, w), dtype=bool)
    visited = np.zeros((h, w), dtype=bool)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        if is_black[0, x] and not visited[0, x]:
            visited[0, x] = True
            q.append((0, x))
        if is_black[h - 1, x] and not visited[h - 1, x]:
            visited[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(1, h - 1):
        if is_black[y, 0] and not visited[y, 0]:
            visited[y, 0] = True
            q.append((y, 0))
        if is_black[y, w - 1] and not visited[y, w - 1]:
            visited[y, w - 1] = True
            q.append((y, w - 1))
    while q:
        cy, cx = q.popleft()
        for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and is_black[ny, nx]:
                visited[ny, nx] = True
                q.append((ny, nx))
    return visited


def _build_active_texel_mask(
    rgba: np.ndarray,
    *,
    ignore_uv_gutters: bool = True,
    ao_arr: np.ndarray | None = None,
    rough_arr: np.ndarray | None = None,
) -> tuple[np.ndarray, float]:
    """Return `(active_mask, excluded_gutter_ratio)` excluding alpha==0 and unbaked black UV margins."""
    alpha_ok = rgba[..., 3] >= 0.5
    if not ignore_uv_gutters:
        gutter_ratio = float(1.0 - np.mean(alpha_ok))
        return alpha_ok, gutter_ratio
    rgb = rgba[..., :3]
    is_exact_black = (rgb[..., 0] <= 1e-4) & (rgb[..., 1] <= 1e-4) & (rgb[..., 2] <= 1e-4)
    gutter = _border_connected_black_mask(rgb)
    # Interior unbaked UV packing gaps between islands have exact (0,0,0) albedo AND exact 0 AO or 0 roughness
    if ao_arr is not None:
        ao_zero = _resize_mask_to(ao_arr <= 1e-4, is_exact_black.shape)
        gutter = gutter | (is_exact_black & ao_zero)
    if rough_arr is not None:
        r_zero = _resize_mask_to(rough_arr <= 1e-4, is_exact_black.shape)
        gutter = gutter | (is_exact_black & r_zero)
    active = alpha_ok & (~gutter)
    total = int(active.size)
    active_count = int(active.sum())
    # If the entire image is solid black (genuine corrupt/empty bake), keep all opaque pixels so we catch it!
    if active_count < max(16, int(total * 0.01)):
        return alpha_ok if int(alpha_ok.sum()) >= 16 else np.ones(alpha_ok.shape, dtype=bool), 0.0
    gutter_ratio = float(1.0 - (active_count / max(1, total)))
    return active, gutter_ratio


def _resize_mask_to(mask: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    if mask.shape == shape:
        return mask
    im = Image.fromarray((mask.astype(np.uint8)) * 255, mode="L").resize((shape[1], shape[0]), Image.Resampling.NEAREST)
    return np.asarray(im, dtype=np.uint8) > 127


def discover_pbr_texture_sets(asset_dir: Path) -> dict[str, Path]:
    """Locate primary albedo, roughness, metallic, ao, and normal texture maps for `asset_dir`."""
    found: dict[str, Path] = {}
    search_dirs = [
        asset_dir / "textures",
        asset_dir / "roblox" / "textures",
        asset_dir / "baked",
        asset_dir / "export",
        asset_dir / "exports",
        asset_dir,
    ]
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
            if any(part in _SKIP_DIR_NAMES for part in fp.parts):
                continue
            low = fp.stem.lower()
            if any(skip in low for skip in _SKIP_STEM_TOKENS):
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
    kind: str | None = None,
    ignore_uv_gutters: bool = True,
    dark_material_aware: bool = True,
) -> dict[str, Any]:
    """Validate PBR texture maps against physical energy & micro-detail standards."""
    issues: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}
    checked = 0

    norm_kind = str(kind or "").strip().lower()
    is_dark_profile = bool(dark_material_aware and (norm_kind in _DARK_MATERIAL_KINDS))
    dark_lum_floor = 0.0012 if is_dark_profile else 0.0020
    dark_ratio_limit = 0.30

    ao_pre: np.ndarray | None = None
    if ao_path and ao_path.is_file():
        ao_pre, _ = _load_gray_01(ao_path, nearest=True)
    rough_pre: np.ndarray | None = None
    rough_native: tuple[int, int] = (0, 0)
    if roughness_path and roughness_path.is_file():
        rough_pre, rough_native = _load_gray_01(roughness_path)

    active_mask: np.ndarray | None = None
    alb_arr: np.ndarray | None = None
    if albedo_path and albedo_path.is_file():
        rgba, _ = _load_rgba_01(albedo_path)
        alb_arr = rgba[..., :3]
        active_mask, gutter_ratio = _build_active_texel_mask(
            rgba,
            ignore_uv_gutters=ignore_uv_gutters,
            ao_arr=ao_pre,
            rough_arr=rough_pre,
        )
        metrics["uv_gutter_excluded_ratio"] = round(gutter_ratio, 4)

    met_arr: np.ndarray | None = None
    if metallic_path and metallic_path.is_file():
        checked += 1
        met_arr, met_native = _load_gray_01(metallic_path, nearest=True)
        m_mask = _resize_mask_to(active_mask, met_arr.shape) if active_mask is not None else np.ones(met_arr.shape, dtype=bool)
        met_samples = met_arr[m_mask] if int(m_mask.sum()) >= 16 else met_arr.reshape(-1)
        midtone_ratio = float(np.mean((met_samples > 0.15) & (met_samples < 0.78)))
        metrics["metallic_midtone_ratio"] = round(midtone_ratio, 4)
        metrics["metallic_native_size"] = list(met_native)
        if midtone_ratio > 0.22:
            issues.append(
                {
                    "severity": "minor",
                    "part": metallic_path.name,
                    "kind": "pbr_metallic",
                    "detail": f"{midtone_ratio * 100:.1f}% ambiguous mid-tone pixels in metallic map (should be bimodal 0/1)",
                    "fix": "Tighten conductor vs dielectric metallic mask near 0.0 or >= 0.80",
                }
            )

    if albedo_path and albedo_path.is_file() and alb_arr is not None:
        checked += 1
        lin = _srgb_to_linear(alb_arr)
        lum = 0.2126 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.0722 * lin[..., 2]
        a_mask = active_mask if active_mask is not None else np.ones(lum.shape, dtype=bool)
        if met_arr is not None:
            met_aligned = _resize_mask_to(met_arr >= 0.50, lum.shape)
            dielectric = a_mask & (~met_aligned)
            sample_lum = lum[dielectric] if int(dielectric.sum()) > 64 else lum[a_mask]
        else:
            sample_lum = lum[a_mask]
        if sample_lum.size == 0:
            sample_lum = lum.reshape(-1)

        too_dark_ratio = float(np.mean(sample_lum < dark_lum_floor))
        too_bright_ratio = float(np.mean(sample_lum > 0.88))
        metrics["albedo_dark_floor_linear"] = dark_lum_floor
        metrics["albedo_dark_violation"] = round(too_dark_ratio, 4)
        metrics["albedo_bright_violation"] = round(too_bright_ratio, 4)
        metrics["albedo_mean_lum"] = round(float(np.mean(sample_lum)), 4)
        if too_dark_ratio > dark_ratio_limit:
            issues.append(
                {
                    "severity": "major",
                    "part": albedo_path.name,
                    "kind": "pbr_albedo_dark",
                    "detail": (
                        f"{too_dark_ratio * 100:.1f}% active dielectric pixels below {dark_lum_floor:.3f} linear "
                        "luminance (crushes crevice shading)"
                    ),
                    "fix": "Lift crushed-black dielectric albedo values above ~sRGB 24-30 (0.008-0.015 linear)",
                }
            )
        if too_bright_ratio > 0.05:
            issues.append(
                {
                    "severity": "major",
                    "part": albedo_path.name,
                    "kind": "pbr_albedo_bright",
                    "detail": f"{too_bright_ratio * 100:.1f}% active dielectric pixels above 0.88 luminance (violates PBR energy conservation)",
                    "fix": "Clamp bright white dielectric albedo <= sRGB 235 (0.85 linear)",
                }
            )

    if roughness_path and roughness_path.is_file() and rough_pre is not None:
        checked += 1
        rough, r_native = rough_pre, rough_native
        is_roblox_swatch = max(r_native) <= 32
        metrics["roughness_native_size"] = list(r_native)
        metrics["roughness_is_roblox_constant_swatch"] = is_roblox_swatch
        r_mask = _resize_mask_to(active_mask, rough.shape) if active_mask is not None else np.ones(rough.shape, dtype=bool)
        r_samples = rough[r_mask] if int(r_mask.sum()) >= 16 else rough.reshape(-1)
        r_var = float(np.var(r_samples))
        r_lap = _laplacian_energy(rough, mask=r_mask)
        metrics["roughness_variance"] = round(r_var, 5)
        metrics["roughness_grain_energy"] = round(r_lap, 5)
        if (not is_roblox_swatch) and r_var < 0.0008 and r_lap < 0.003:
            issues.append(
                {
                    "severity": "major",
                    "part": roughness_path.name,
                    "kind": "pbr_roughness_flat",
                    "detail": f"Uniform plastic roughness (var={r_var:.5f}, grain={r_lap:.5f})",
                    "fix": "Add multi-scale micro-roughness noise, edge wear & smudge breakup",
                }
            )

    if ao_path and ao_path.is_file() and ao_pre is not None:
        checked += 1
        ao = ao_pre
        ao_mask = _resize_mask_to(active_mask, ao.shape) if active_mask is not None else np.ones(ao.shape, dtype=bool)
        ao_samples = ao[ao_mask] if int(ao_mask.sum()) >= 16 else ao.reshape(-1)
        p05, p95 = float(np.percentile(ao_samples, 5)), float(np.percentile(ao_samples, 95))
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
        nrm_rgba, _ = _load_rgba_01(normal_path)
        nrm = nrm_rgba[..., :3] * 2.0 - 1.0
        n_mask = _resize_mask_to(active_mask, nrm.shape[:2]) if active_mask is not None else np.ones(nrm.shape[:2], dtype=bool)
        deflect = np.sqrt(np.clip(nrm[..., 0] ** 2 + nrm[..., 1] ** 2, 0.0, 2.0))
        d_samples = deflect[n_mask] if int(n_mask.sum()) >= 16 else deflect.reshape(-1)
        detail_ratio = float(np.mean(d_samples > 0.08))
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
        return {"available": False, "passed": True, "checked_maps": 0, "score": 10.0, "metrics": {}, "issues": []}

    score = 10.0
    for iss in issues:
        score -= 1.2 if iss["severity"] == "major" else 0.5
    score = round(max(1.0, min(10.0, score)), 2)

    return {
        "available": True,
        "passed": not any(iss["severity"] == "major" for iss in issues),
        "checked_maps": checked,
        "score": score,
        "dark_material_profile": is_dark_profile,
        "metrics": metrics,
        "issues": issues,
    }


def audit_asset_pbr(asset_dir: str | Path, *, kind: str | None = None) -> dict[str, Any]:
    """Discover and validate primary PBR texture channels in `asset_dir`."""
    ad = Path(asset_dir).resolve()
    target_dir = ad.parent if ad.is_file() else ad
    inferred_kind = kind
    if not inferred_kind:
        spec_file = target_dir / "asset_spec.json"
        if spec_file.is_file():
            try:
                sp = json.loads(spec_file.read_text(encoding="utf-8-sig"))
                if isinstance(sp, dict):
                    inferred_kind = str(sp.get("kind") or "") or None
            except Exception:
                pass
    maps = discover_pbr_texture_sets(target_dir)
    res = validate_pbr_textures(
        albedo_path=maps.get("albedo"),
        roughness_path=maps.get("roughness"),
        metallic_path=maps.get("metallic"),
        ao_path=maps.get("ao"),
        normal_path=maps.get("normal"),
        kind=inferred_kind,
    )
    res["maps"] = {k: str(v) for k, v in maps.items()}
    return res
