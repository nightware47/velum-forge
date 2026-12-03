"""Shared Asset Detail Tier specification and resolver for Velum Forge.

Pure-Python module (zero `bpy` imports) so it can be imported identically by:
- Blender scene builders (`vflib.arch`, `vflib.doors`, `vflib.quadflow`)
- Blender QA audits (`vflib.integrity`, `qa_check.py`, `qa_pipeline.py`)
- OpenCascade B-Rep CAD bridge (`engine/cad/cad_bridge.py`)
- CLI / Studio server / unit tests (`velum_forge/*`)
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping


DEFAULT_DETAIL_TIER = "standard"
VALID_DETAIL_TIERS = ("low", "standard", "high", "ultra")
DETAIL_CLASSES = (
    "arch_shell",
    "site_ground",
    "glazing",
    "neon_bulbs",
    "botanicals",
    "hero_prop",
    "furniture",
    "cad_hardware",
    "secondary_prop",
)

_OVERRIDABLE_FIELDS = frozenset(
    {
        "hero_segs",
        "tube_segs",
        "arch_fillet_segs",
        "bevel_segs",
        "substeps",
        "cad_linear_deflection",
        "cad_angular_deflection",
        "cad_max_tris_per_prop",
        "hero_rho_min",
        "hero_rho_max",
        "cad_rho_max",
        "min_n_eff",
        "max_razor_ratio",
        "max_spread_ratio",
        "max_intra_mesh_spread",
        "max_boxiness_ortho",
    }
)


class DetailTierSpec(dict):
    """Dict-compatible detail tier configuration supporting both `spec['k']` and `spec.k` access."""

    def __getattr__(self, key: str) -> Any:
        if key == "arc_segs":
            return self["arch_fillet_segs"]
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(f"DetailTierSpec has no attribute {key!r}") from exc

    def to_dict(self) -> dict[str, Any]:
        return {k: (dict(v) if isinstance(v, Mapping) else v) for k, v in self.items()}

    def category_override(self, category: str, default: Any = None) -> Any:
        overrides = self.get("overrides") or {}
        if category in overrides:
            return overrides[category]
        return default

    def resolve_segs(self, role: str = "hero") -> int:
        """Return canonical segment/bevel count for a geometry role strictly bounded by this tier.

        - `"hero"`: `hero_segs` (`8 / 16 / 24 / 32`)
        - `"tube"`: `min(hero_segs, max(6, min_n_eff, tube_segs))` (`6 / 12 / 16 / 24`)
        - `"minor"`: `min(hero_segs, max(6, tube_segs))` (`6 / 8 / 12 / 16`)
        - `"fillet"` / `"arch_fillet"`: `arch_fillet_segs` (`8 / 12 / 18 / 24`)
        - `"bevel"`: `max(1, bevel_segs)` (`1 / 2 / 3 / 4`)
        - `"rings"`: `max(4, hero_segs // 2)` (`4 / 8 / 12 / 16`)
        - `"substeps"`: `max(2, substeps)` (`2 / 3 / 3 / 4`)
        """
        r = str(role or "hero").strip().lower()
        hero = max(6, int(self["hero_segs"]))
        if r in ("hero", "major", "cylinder", "revolved", "sphere"):
            return hero
        if r in ("tube", "pipe", "spline", "handle", "collar"):
            return min(hero, max(6, int(self["min_n_eff"]), int(self["tube_segs"])))
        if r in ("minor", "wire", "secondary", "bolt"):
            return min(hero, max(6, int(self["tube_segs"])))
        if r in ("fillet", "arch_fillet", "arc", "corner"):
            return max(4, int(self["arch_fillet_segs"]))
        if r in ("bevel", "bevels", "bevel_segs"):
            return max(1, int(self["bevel_segs"]))
        if r in ("rings", "dome", "lat"):
            return max(4, hero // 2)
        if r == "substeps":
            return max(2, int(self["substeps"]))
        return hero

    def segs_for(self, category: str = "hero_prop", default: int | None = None) -> int:
        """Return effective radial segment count for a semantic category, honoring `overrides`."""
        ov = self.category_override(category)
        if isinstance(ov, (int, float)) and ov > 0:
            return int(round(ov))
        if isinstance(ov, Mapping):
            for k in ("segs", "hero_segs", "radial_segs", "tube_segs"):
                if k in ov and isinstance(ov[k], (int, float)) and ov[k] > 0:
                    return int(round(ov[k]))
        if default is not None:
            return int(default)
        cat = str(category or "").lower()
        if cat in ("secondary_prop", "tube", "piping"):
            return int(self["tube_segs"])
        if cat in ("arch_shell", "arch_fillet", "curved_corner"):
            return int(self["arch_fillet_segs"])
        return int(self["hero_segs"])


_RAW_TIERS: dict[str, dict[str, Any]] = {
    "low": {
        "name": "low",
        "label": "Low (8 segs, 1 bevel)",
        "enabled": True,
        "hero_segs": 8,
        "tube_segs": 6,
        "arch_fillet_segs": 8,
        "bevel_segs": 1,
        "substeps": 2,
        "cad_linear_deflection": 0.0050,
        "cad_angular_deflection": 0.70,
        "cad_max_tris_per_prop": 2500,
        "hero_rho_min": 200.0,
        "hero_rho_max": 2000.0,
        "cad_rho_max": 3500.0,
        "min_n_eff": 6,
        "max_razor_ratio": 0.62,
        "max_spread_ratio": 12.0,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
        "high_poly": False,
        "overrides": {},
    },
    "standard": {
        "name": "standard",
        "label": "Standard (16 segs, 2 bevels)",
        "enabled": True,
        "hero_segs": 16,
        "tube_segs": 8,
        "arch_fillet_segs": 12,
        "bevel_segs": 2,
        "substeps": 3,
        "cad_linear_deflection": 0.0032,
        "cad_angular_deflection": 0.45,
        "cad_max_tris_per_prop": 6000,
        "hero_rho_min": 350.0,
        "hero_rho_max": 3500.0,
        "cad_rho_max": 6000.0,
        "min_n_eff": 12,
        "max_razor_ratio": 0.45,
        "max_spread_ratio": 11.5,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
        "high_poly": False,
        "overrides": {},
    },
    "high": {
        "name": "high",
        "label": "High (24 segs, 3 bevels)",
        "enabled": True,
        "hero_segs": 24,
        "tube_segs": 12,
        "arch_fillet_segs": 18,
        "bevel_segs": 3,
        "substeps": 3,
        "cad_linear_deflection": 0.0020,
        "cad_angular_deflection": 0.32,
        "cad_max_tris_per_prop": 12000,
        "hero_rho_min": 700.0,
        "hero_rho_max": 6500.0,
        "cad_rho_max": 10500.0,
        "min_n_eff": 16,
        "max_razor_ratio": 0.30,
        "max_spread_ratio": 10.5,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
        "high_poly": False,
        "overrides": {},
    },
    "ultra": {
        "name": "ultra",
        "label": "Ultra (32 segs, 4 bevels)",
        "enabled": True,
        "hero_segs": 32,
        "tube_segs": 16,
        "arch_fillet_segs": 24,
        "bevel_segs": 4,
        "substeps": 4,
        "cad_linear_deflection": 0.0010,
        "cad_angular_deflection": 0.22,
        "cad_max_tris_per_prop": 20000,
        "hero_rho_min": 1200.0,
        "hero_rho_max": 12000.0,
        "cad_rho_max": 16000.0,
        "min_n_eff": 24,
        "max_razor_ratio": 0.22,
        "max_spread_ratio": 10.0,
        "max_intra_mesh_spread": 15.0,
        "max_boxiness_ortho": 0.85,
        "high_poly": False,
        "overrides": {},
    },
}

DETAIL_TIERS: dict[str, DetailTierSpec] = {
    k: DetailTierSpec({**v, "overrides": dict(v["overrides"])}) for k, v in _RAW_TIERS.items()
}


def resolve_detail_tier(
    tier_name: str | Mapping[str, Any] | None = DEFAULT_DETAIL_TIER,
    overrides: Mapping[str, Any] | None = None,
    high_poly: bool = False,
) -> DetailTierSpec:
    """Resolve a detail tier name + optional overrides + `high_poly` flag into a `DetailTierSpec`.

    - Accepts `"low"`, `"standard"`, `"high"`, `"ultra"`, `"off"`, `None`, or an existing spec mapping.
    - When `tier_name is None` and `high_poly=True`, defaults to `"high"`; otherwise defaults to `"standard"`.
    - `overrides` may contain direct tier fields (e.g. `{"bevel_segs": 3}`) and/or per-category
      overrides (e.g. `{"hero_prop": 32, "secondary_prop": 16}`), stored under `spec["overrides"]`.
    """
    if isinstance(tier_name, Mapping):
        base = dict(tier_name)
        merged_ov = dict(base.get("overrides") or {})
        base_name = str(base.get("name") or DEFAULT_DETAIL_TIER).strip().lower()
        if base_name in _RAW_TIERS:
            merged = dict(_RAW_TIERS[base_name])
            merged.update(base)
        else:
            merged = dict(_RAW_TIERS[DEFAULT_DETAIL_TIER])
            merged.update(base)
        merged["overrides"] = merged_ov
        if high_poly:
            merged["high_poly"] = True
        spec = DetailTierSpec(merged)
    else:
        raw = "" if tier_name is None else str(tier_name).strip().lower()
        if not raw:
            raw = "high" if high_poly else DEFAULT_DETAIL_TIER
        if raw in ("off", "none", "disabled"):
            merged = dict(_RAW_TIERS[DEFAULT_DETAIL_TIER])
            merged["name"] = "off"
            merged["label"] = "Off (Unchecked)"
            merged["enabled"] = False
            merged["high_poly"] = bool(high_poly)
            merged["overrides"] = {}
            spec = DetailTierSpec(merged)
        else:
            if raw not in _RAW_TIERS:
                raise ValueError(
                    f"Unknown detail tier {tier_name!r}; expected one of {VALID_DETAIL_TIERS} or 'off'."
                )
            merged = dict(_RAW_TIERS[raw])
            merged["high_poly"] = bool(high_poly)
            merged["overrides"] = {}
            spec = DetailTierSpec(merged)

    if overrides:
        ov_dict = dict(spec.get("overrides") or {})
        for k, v in overrides.items():
            if v is None:
                continue
            key_str = str(k).strip()
            if key_str in _OVERRIDABLE_FIELDS:
                if key_str in (
                    "hero_segs",
                    "tube_segs",
                    "arch_fillet_segs",
                    "bevel_segs",
                    "substeps",
                    "cad_max_tris_per_prop",
                    "min_n_eff",
                ):
                    spec[key_str] = int(v)
                else:
                    spec[key_str] = float(v)
            else:
                ov_dict[key_str] = v
        spec["overrides"] = ov_dict

    return spec


def load_asset_detail_tier(
    asset_dir: str | os.PathLike[str] | None,
    *,
    fallback_tier: str = DEFAULT_DETAIL_TIER,
    overrides: Mapping[str, Any] | None = None,
    high_poly: bool | None = None,
) -> DetailTierSpec:
    """Load `detail_tier` & `detail_overrides` from `<asset_dir>/asset_spec.json` (with env fallback).

    `asset_dir` may be a directory containing `asset_spec.json`, a direct path to `asset_spec.json`,
    or a file inside the asset directory (its parent directory is inspected automatically).
    """
    spec_data: dict[str, Any] = {}
    if asset_dir is not None:
        p = Path(asset_dir)
        candidates = []
        if p.is_file():
            if p.name == "asset_spec.json":
                candidates.append(p)
            else:
                candidates.append(p.parent / "asset_spec.json")
                candidates.append(p.parent.parent / "asset_spec.json")
        else:
            candidates.append(p / "asset_spec.json")
        for cand in candidates:
            if cand.is_file():
                try:
                    spec_data = json.loads(cand.read_text(encoding="utf-8"))
                    break
                except Exception:
                    pass

    env_tier = (os.environ.get("VELUM_DETAIL_TIER") or "").strip().lower()
    raw_tier = env_tier or spec_data.get("detail_tier") or None
    raw_hp = spec_data.get("high_poly", False) if high_poly is None else bool(high_poly)

    if not raw_tier:
        raw_tier = "high" if (raw_hp and fallback_tier == DEFAULT_DETAIL_TIER) else fallback_tier

    merged_overrides: dict[str, Any] = {}
    if isinstance(spec_data.get("detail_overrides"), Mapping):
        merged_overrides.update(spec_data["detail_overrides"])
    if overrides:
        merged_overrides.update(overrides)

    return resolve_detail_tier(raw_tier, overrides=merged_overrides or None, high_poly=bool(raw_hp))


_ACTIVE_TIER: DetailTierSpec | None = None


def set_active_tier(
    tier_name: str | Mapping[str, Any] | None = DEFAULT_DETAIL_TIER,
    overrides: Mapping[str, Any] | None = None,
    high_poly: bool = False,
) -> DetailTierSpec:
    """Set the process-wide active Detail Tier used as default by `vflib` geometry primitives."""
    global _ACTIVE_TIER
    _ACTIVE_TIER = resolve_detail_tier(tier_name, overrides=overrides, high_poly=high_poly)
    return _ACTIVE_TIER


def get_active_tier() -> DetailTierSpec:
    """Return the active Detail Tier (falls back to `VELUM_DETAIL_TIER` env var or `"standard"`)."""
    if _ACTIVE_TIER is not None:
        return _ACTIVE_TIER
    env_tier = (os.environ.get("VELUM_DETAIL_TIER") or "").strip().lower()
    if env_tier in VALID_DETAIL_TIERS or env_tier == "off":
        return resolve_detail_tier(env_tier)
    return resolve_detail_tier(DEFAULT_DETAIL_TIER)


def reset_active_tier() -> None:
    """Clear the process-wide active Detail Tier override (restoring env/`"standard"` fallback)."""
    global _ACTIVE_TIER
    _ACTIVE_TIER = None


__all__ = [
    "DEFAULT_DETAIL_TIER",
    "DETAIL_CLASSES",
    "DETAIL_TIERS",
    "DetailTierSpec",
    "VALID_DETAIL_TIERS",
    "get_active_tier",
    "load_asset_detail_tier",
    "reset_active_tier",
    "resolve_detail_tier",
    "set_active_tier",
]
