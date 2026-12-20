"""Shared Asset Detail Tier specification and resolver for Velum Forge.

Pure-Python module (zero `bpy` imports) so it can be imported identically by:
- Blender scene builders (`vflib.arch`, `vflib.doors`, `vflib.quadflow`)
- Blender QA audits (`vflib.integrity`, `qa_check.py`, `qa_pipeline.py`)
- OpenCascade B-Rep CAD bridge (`engine/cad/cad_bridge.py`)
- CLI / Studio server / unit tests (`velum_forge/*`)
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence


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
_ACTIVE_DENSITY_PLAN: dict[str, Any] | None = None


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
    """Clear the process-wide active Detail Tier & dynamic density plan overrides."""
    global _ACTIVE_TIER, _ACTIVE_DENSITY_PLAN
    _ACTIVE_TIER = None
    _ACTIVE_DENSITY_PLAN = None


def set_active_density_plan(plan: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Set the process-wide active v2.7 dynamic density plan (only active when explicitly set)."""
    global _ACTIVE_DENSITY_PLAN
    _ACTIVE_DENSITY_PLAN = dict(plan) if plan is not None else None
    return _ACTIVE_DENSITY_PLAN


def get_active_density_plan() -> dict[str, Any] | None:
    """Return the active dynamic density plan, or `None` when strictly using static Detail Tiers."""
    return _ACTIVE_DENSITY_PLAN


def reset_active_density_plan() -> None:
    """Clear the active dynamic density plan without disturbing the active Detail Tier."""
    global _ACTIVE_DENSITY_PLAN
    _ACTIVE_DENSITY_PLAN = None


# ---------------------------------------------------------------------------
# Velum Forge v2.7: Dynamic Per-Component Budget & Reference-Driven Density System
# ---------------------------------------------------------------------------
COMPONENT_ROLES: dict[str, dict[str, Any]] = {
    "primary_shell": {
        "weight": 1.00,
        "default_curvature": 0.85,
        "min_segs_ugc": 32,
        "max_segs_ugc": 56,
        "min_segs_hero": 32,
        "max_segs_hero": 64,
        "segs_mult": 4,
        "scaling_exp": 1.35,
        "default_ref_tris": 720.0,
        "tier_role": "hero",
    },
    "secondary_silhouette": {
        "weight": 0.85,
        "default_curvature": 0.80,
        "min_segs_ugc": 20,
        "max_segs_ugc": 36,
        "min_segs_hero": 24,
        "max_segs_hero": 48,
        "segs_mult": 4,
        "scaling_exp": 1.15,
        "default_ref_tris": 220.0,
        "tier_role": "fillet",
    },
    "hero_hardware": {
        "weight": 0.80,
        "default_curvature": 0.90,
        "min_segs_ugc": 16,
        "max_segs_ugc": 32,
        "min_segs_hero": 20,
        "max_segs_hero": 36,
        "segs_mult": 4,
        "scaling_exp": 1.40,
        "default_ref_tris": 180.0,
        "tier_role": "tube",
    },
    "edge_bevel_trim": {
        "weight": 0.65,
        "default_curvature": 0.70,
        "min_segs_ugc": 16,
        "max_segs_ugc": 32,
        "min_segs_hero": 16,
        "max_segs_hero": 40,
        "segs_mult": 2,
        "scaling_exp": 1.10,
        "default_ref_tris": 120.0,
        "tier_role": "bevel",
    },
    "minor_hardware": {
        "weight": 0.40,
        "default_curvature": 0.65,
        "min_segs_ugc": 10,
        "max_segs_ugc": 16,
        "min_segs_hero": 12,
        "max_segs_hero": 20,
        "segs_mult": 2,
        "scaling_exp": 1.35,
        "default_ref_tris": 64.0,
        "tier_role": "minor",
    },
    "interior_cavity": {
        "weight": 0.25,
        "default_curvature": 0.45,
        "min_segs_ugc": 16,
        "max_segs_ugc": 24,
        "min_segs_hero": 16,
        "max_segs_hero": 32,
        "segs_mult": 4,
        "scaling_exp": 1.30,
        "default_ref_tris": 260.0,
        "tier_role": "rings",
    },
}


class ComponentBudgetSpec:
    """Per-component budget specification for marginal-error water-filling density allocation.

    Implemented as a lightweight plain class (not `@dataclass`) so dynamic `importlib.util.module_from_spec`
    loaders that omit `sys.modules[name]` registration (e.g. `tests/test_dynamic_density.py` under Python 3.12
    + `from __future__ import annotations`) always load cleanly.
    """

    def __init__(
        self,
        name: str,
        role: str = "hero_hardware",
        count: int = 1,
        curvature: float = 0.75,
        silhouette_weight: float = 1.0,
        min_segs: int | None = None,
        max_segs: int | None = None,
        segs_mult: int | None = None,
        ref_segs: int = 24,
        ref_tris: float | None = None,
        scaling_exp: float | None = None,
        bevel_segs: int | None = None,
        rings: int | None = None,
        coupled_to: str | None = None,
        coupling_ratio: float = 1.0,
        coupling_mode: str = "proportional",
        coupling_fixed_extra_segs: int = 0,
    ) -> None:
        self.name = str(name)
        self.role = str(role or "hero_hardware")
        self.count = int(count)
        self.curvature = float(curvature)
        self.silhouette_weight = float(silhouette_weight)
        self.min_segs = int(min_segs) if min_segs is not None else None
        self.max_segs = int(max_segs) if max_segs is not None else None
        self.segs_mult = int(segs_mult) if segs_mult is not None else None
        self.ref_segs = int(ref_segs)
        self.ref_tris = float(ref_tris) if ref_tris is not None else None
        self.scaling_exp = float(scaling_exp) if scaling_exp is not None else None
        self.bevel_segs = int(bevel_segs) if bevel_segs is not None else None
        self.rings = int(rings) if rings is not None else None
        c_to = str(coupled_to).strip() if coupled_to is not None else ""
        self.coupled_to: str | None = c_to if c_to else None
        c_ratio = float(coupling_ratio)
        if c_ratio <= 0.0:
            raise ValueError(f"ComponentBudgetSpec({self.name!r}): coupling_ratio must be > 0 (got {coupling_ratio!r})")
        self.coupling_ratio = c_ratio
        c_mode = str(coupling_mode or "proportional").strip().lower()
        if c_mode not in ("proportional", "arc_slice", "exact_divisor"):
            raise ValueError(
                f"ComponentBudgetSpec({self.name!r}): unknown coupling_mode={coupling_mode!r}; "
                "expected 'proportional', 'arc_slice', or 'exact_divisor'"
            )
        self.coupling_mode = c_mode
        self.coupling_fixed_extra_segs = int(coupling_fixed_extra_segs)

    def __repr__(self) -> str:
        c_str = (
            f", coupled_to={self.coupled_to!r}, coupling_ratio={self.coupling_ratio}, "
            f"coupling_mode={self.coupling_mode!r}"
            if self.coupled_to
            else ""
        )
        return (
            f"ComponentBudgetSpec(name={self.name!r}, role={self.role!r}, count={self.count}, "
            f"curvature={self.curvature}, silhouette_weight={self.silhouette_weight}, "
            f"min_segs={self.min_segs}, max_segs={self.max_segs}{c_str})"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "role": self.normalized_role(),
            "count": self.count,
            "curvature": self.curvature,
            "silhouette_weight": self.silhouette_weight,
            "min_segs": self.min_segs,
            "max_segs": self.max_segs,
            "segs_mult": self.segs_mult,
            "ref_segs": self.ref_segs,
            "ref_tris": self.ref_tris,
            "scaling_exp": self.scaling_exp,
            "bevel_segs": self.bevel_segs,
            "rings": self.rings,
            "coupled_to": self.coupled_to,
            "coupling_ratio": self.coupling_ratio,
            "coupling_mode": self.coupling_mode,
            "coupling_fixed_extra_segs": self.coupling_fixed_extra_segs,
        }

    def normalized_role(self) -> str:
        r = str(self.role or "hero_hardware").strip().lower()
        return r if r in COMPONENT_ROLES else "hero_hardware"

    @classmethod
    def from_any(cls, item: "ComponentBudgetSpec | Mapping[str, Any]") -> "ComponentBudgetSpec":
        if isinstance(item, cls):
            return item
        if isinstance(item, Mapping):
            role = str(item.get("role") or "hero_hardware").strip().lower()
            role_cfg = COMPONENT_ROLES.get(role, COMPONENT_ROLES["hero_hardware"])
            return cls(
                name=str(item.get("name") or role),
                role=role if role in COMPONENT_ROLES else "hero_hardware",
                count=max(1, int(item.get("count", 1))),
                curvature=float(item.get("curvature", role_cfg["default_curvature"])),
                silhouette_weight=float(item.get("silhouette_weight", 1.0)),
                min_segs=int(item["min_segs"]) if item.get("min_segs") is not None else None,
                max_segs=int(item["max_segs"]) if item.get("max_segs") is not None else None,
                segs_mult=int(item["segs_mult"]) if item.get("segs_mult") is not None else None,
                ref_segs=max(4, int(item.get("ref_segs", 24))),
                ref_tris=float(item["ref_tris"]) if item.get("ref_tris") is not None else None,
                scaling_exp=float(item["scaling_exp"]) if item.get("scaling_exp") is not None else None,
                bevel_segs=int(item["bevel_segs"]) if item.get("bevel_segs") is not None else None,
                rings=int(item["rings"]) if item.get("rings") is not None else None,
                coupled_to=item.get("coupled_to"),
                coupling_ratio=float(item.get("coupling_ratio", 1.0)),
                coupling_mode=str(item.get("coupling_mode", "proportional")),
                coupling_fixed_extra_segs=int(item.get("coupling_fixed_extra_segs", 0)),
            )
        raise TypeError(f"Expected ComponentBudgetSpec or mapping, got {type(item).__name__}")


def _round_multiple(val: float, mult: int = 4, lo: int = 8, hi: int = 64) -> int:
    m = max(1, int(mult))
    snapped = int(round(float(val) / m)) * m
    return max(int(lo), min(int(hi), snapped))


def _ceil_multiple(val: float, mult: int = 4, lo: int = 6, hi: int = 64) -> int:
    m = max(1, int(mult))
    snapped = int(math.ceil(float(val) / m)) * m
    return max(int(lo), min(int(hi), snapped))


def _est_component_tris(
    segs: int,
    *,
    count: int,
    ref_tris: float,
    ref_segs: int,
    scaling_exp: float,
) -> float:
    ratio = max(float(segs), 1.0) / max(float(ref_segs), 1.0)
    return max(1.0, float(count) * max(float(ref_tris), 1.0) * (ratio ** float(scaling_exp)))


def resolve_component_segs(
    name_or_role: str = "primary_shell",
    *,
    default: int | None = None,
    plan: Mapping[str, Any] | None = None,
) -> int:
    """Resolve segment count for a component name or role from active density plan, else active tier."""
    active_plan = plan if plan is not None else _ACTIVE_DENSITY_PLAN
    key = str(name_or_role or "primary_shell").strip()
    key_low = key.lower()
    if isinstance(active_plan, Mapping):
        comps = active_plan.get("components")
        if isinstance(comps, Mapping):
            hit = comps.get(key) or comps.get(key_low)
            if isinstance(hit, Mapping) and hit.get("segs") is not None:
                return max(4, int(hit["segs"]))
        role_segs = active_plan.get("role_segs")
        if isinstance(role_segs, Mapping) and key_low in role_segs:
            return max(4, int(role_segs[key_low]))
        alias_map = {
            "hero": "hero_segs",
            "primary_shell": "hero_segs",
            "secondary_silhouette": "arc_segs",
            "arc": "arc_segs",
            "visor": "arc_segs",
            "hero_hardware": "medallion_segs",
            "medallion": "medallion_segs",
            "button": "medallion_segs",
            "minor_hardware": "minor_segs",
            "minor": "minor_segs",
            "bevel": "bevel_segs",
            "edge_bevel_trim": "bevel_segs",
            "rings": "roll_rings",
            "interior_cavity": "interior_segs",
            "interior": "interior_segs",
        }
        mapped_key = alias_map.get(key_low)
        if mapped_key and active_plan.get(mapped_key) is not None:
            return max(1, int(active_plan[mapped_key]))

    if default is not None:
        return int(default)
    role_cfg = COMPONENT_ROLES.get(key_low)
    tier_role = role_cfg["tier_role"] if role_cfg else key_low
    return get_active_tier().resolve_segs(tier_role)


def read_reference_curvature_signal(asset_dir: str | os.PathLike[str] | None) -> dict[str, Any]:
    """Read reference curvature, Stage-0 brief complexity & triangle budget hints.

    Fuses `asset_spec.json`, Stage-0 `asset_brief.json` (`part_breakdown[*].normal_geometry`,
    `relief_gradient_mean`, `depth_contrast`), and `renders/ref_verify_report.json` /
    `renders/qa_report.json`. Pure-Python (zero `bpy`).
    """
    out: dict[str, Any] = {
        "ref_curved_frac": None,
        "brief_curved_frac": None,
        "part_curved_demand": {},
        "relief_gradient_mean": None,
        "part_complexity_score": None,
        "normal_p90_angular_err_deg": None,
        "has_references": False,
        "max_tris": None,
        "profile": "",
        "kind": "",
        "detail_tier": None,
        "edge_chamfer_px": None,
    }
    if asset_dir is None:
        return out
    p = Path(asset_dir)
    root = p.parent if p.is_file() else p

    spec_p = root / "asset_spec.json"
    if spec_p.is_file():
        try:
            spec = json.loads(spec_p.read_text(encoding="utf-8-sig"))
            out["kind"] = str(spec.get("kind") or "").strip().lower()
            out["profile"] = str(spec.get("qa_profile") or "").strip().lower()
            if spec.get("qa_max_tris") is not None:
                out["max_tris"] = int(spec["qa_max_tris"])
            if spec.get("detail_tier"):
                out["detail_tier"] = str(spec["detail_tier"]).strip().lower()
            refs_list = spec.get("references") or []
            if refs_list:
                out["has_references"] = True
        except Exception:
            pass

    # Stage-0 reference complexity signals from asset_brief.json (available BEFORE verify-ref!)
    brief_p = root / "asset_brief.json"
    if brief_p.is_file():
        try:
            brief = json.loads(brief_p.read_text(encoding="utf-8-sig"))
            ra_b = brief.get("reference_analysis") or {}
            part_curved: dict[str, float] = {}
            weighted_c_num = 0.0
            weighted_c_den = 0.0
            depth_contrasts: list[float] = []
            relief_grads: list[float] = []
            for r_ent in ra_b.get("references") or []:
                if not isinstance(r_ent, dict):
                    continue
                if r_ent.get("relief_gradient_mean") is not None:
                    relief_grads.append(float(r_ent["relief_gradient_mean"]))
                pcd = r_ent.get("part_curved_demand")
                if isinstance(pcd, Mapping):
                    for pid, cval in pcd.items():
                        try:
                            cf = max(0.0, min(1.0, float(cval)))
                            part_curved[str(pid)] = max(part_curved.get(str(pid), 0.0), cf)
                        except (TypeError, ValueError):
                            pass
                for pb in r_ent.get("part_breakdown") or []:
                    if not isinstance(pb, dict) or not pb.get("present", True):
                        continue
                    pid = str(pb.get("part_id") or "")
                    if pb.get("depth_contrast") is not None:
                        depth_contrasts.append(float(pb["depth_contrast"]))
                    ng = pb.get("normal_geometry")
                    if isinstance(ng, dict) and ng.get("curved_area_pct") is not None:
                        cf = max(0.0, min(1.0, float(ng["curved_area_pct"]) / 100.0))
                        px_wt = max(1.0, float(ng.get("px") or 1.0))
                        weighted_c_num += cf * px_wt
                        weighted_c_den += px_wt
                        if pid:
                            part_curved[pid] = max(part_curved.get(pid, 0.0), round(cf, 4))
            if weighted_c_den > 0.0:
                out["brief_curved_frac"] = round(weighted_c_num / weighted_c_den, 4)
                out["has_references"] = True
            elif part_curved:
                out["brief_curved_frac"] = round(sum(part_curved.values()) / len(part_curved), 4)
                out["has_references"] = True
            if part_curved:
                out["part_curved_demand"] = part_curved
            if relief_grads:
                out["relief_gradient_mean"] = round(sum(relief_grads) / len(relief_grads), 5)
            if depth_contrasts or part_curved:
                mean_dc = (sum(depth_contrasts) / len(depth_contrasts)) if depth_contrasts else 0.0
                mean_rg = out["relief_gradient_mean"] or 0.0
                n_curved_parts = sum(1 for v in part_curved.values() if v >= 0.45)
                comp_score = min(1.0, 0.45 * min(1.0, n_curved_parts / 4.0) + 0.35 * min(1.0, mean_dc / 0.20) + 0.20 * min(1.0, mean_rg / 0.025))
                out["part_complexity_score"] = round(comp_score, 4)
        except Exception:
            pass

    curved_vals: list[float] = []
    chamfer_vals: list[float] = []
    p90_errs: list[float] = []
    for cand in (
        root / "renders" / "ref_verify_report.json",
        root / "renders" / "qa_report.json",
    ):
        if not cand.is_file():
            continue
        try:
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
        except Exception:
            continue
        # ref_verify_report.json schema
        na = data.get("normal_audit") or (data.get("metrics") or {}).get("normal_audit")
        if isinstance(na, dict):
            if na.get("ref_curved_frac") is not None:
                curved_vals.append(float(na["ref_curved_frac"]))
            if na.get("normal_p90_angular_err_deg") is not None:
                p90_errs.append(float(na["normal_p90_angular_err_deg"]))
        ec = (data.get("metrics") or {}).get("edge_chamfer_px")
        if ec is not None:
            chamfer_vals.append(float(ec))
        # qa_report.json schema
        ra = data.get("reference_audit") or {}
        for pr in ra.get("per_ref") or []:
            pna = pr.get("normal_audit") if isinstance(pr, dict) else None
            if isinstance(pna, dict):
                if pna.get("ref_curved_frac") is not None:
                    curved_vals.append(float(pna["ref_curved_frac"]))
                if pna.get("normal_p90_angular_err_deg") is not None:
                    p90_errs.append(float(pna["normal_p90_angular_err_deg"]))
            if isinstance(pr, dict) and pr.get("edge_chamfer_px") is not None:
                chamfer_vals.append(float(pr["edge_chamfer_px"]))

    if curved_vals:
        out["ref_curved_frac"] = round(max(curved_vals), 4)
        out["has_references"] = True
    elif out["brief_curved_frac"] is not None:
        out["ref_curved_frac"] = out["brief_curved_frac"]
    if chamfer_vals:
        out["edge_chamfer_px"] = round(sum(chamfer_vals) / len(chamfer_vals), 3)
    if p90_errs:
        out["normal_p90_angular_err_deg"] = round(max(p90_errs), 2)
    return out


def allocate_component_budgets(
    components: Sequence[ComponentBudgetSpec | Mapping[str, Any]],
    *,
    max_tris: int,
    target_util_min: float = 0.82,
    target_util_max: float = 0.95,
    hard_util_cap: float = 0.96,
    curve_demand: float = 0.8,
    edge_chamfer_px: float | None = None,
    is_ugc: bool = False,
    actual_component_tris: Mapping[str, int] | None = None,
    actual_component_segs: Mapping[str, int] | None = None,
    base_tier: str | Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Allocate per-component segment counts via marginal sagitta-error-per-triangle water-filling.

    Because circular sagitta error scales as `1 / s^2` while small hero hardware (buttons,
    medallions, keepers, knobs, muzzle devices) has tiny marginal triangle cost `delta_T`,
    water-filling automatically upgrades starved small curved details FIRST before spending
    diminishing-return triangles pushing a primary shell from 48 to 64 segments.
    """
    spec_tier = resolve_detail_tier(base_tier or DEFAULT_DETAIL_TIER)
    eff_max_tris = max(400, int(max_tris))
    cd = max(0.0, min(1.0, float(curve_demand)))
    t_lo = max(0.55, min(0.95, float(target_util_min)))
    t_hi = max(t_lo, min(0.97, float(target_util_max)))
    h_cap = max(t_hi, min(0.98, float(hard_util_cap)))

    target_util = t_lo + (t_hi - t_lo) * (0.45 + 0.55 * cd)
    target_tris = float(eff_max_tris) * target_util
    hard_cap_tris = float(eff_max_tris) * h_cap

    chamfer_boost = 1.0
    if edge_chamfer_px is not None:
        if float(edge_chamfer_px) >= 6.0:
            chamfer_boost = 1.25
        elif float(edge_chamfer_px) <= 2.5:
            chamfer_boost = 0.85

    parsed = [ComponentBudgetSpec.from_any(c) for c in components]
    if not parsed:
        return {
            "components": {},
            "est_total_tris": 0,
            "max_tris": eff_max_tris,
            "target_tris": int(round(target_tris)),
            "hard_cap_tris": int(round(hard_cap_tris)),
            "est_utilization": 0.0,
            "primary_segs": int(spec_tier.hero_segs),
            "secondary_segs": int(spec_tier.arch_fillet_segs),
            "hero_hardware_segs": max(16, int(spec_tier.tube_segs)),
            "minor_hardware_segs": int(spec_tier.tube_segs),
            "interior_segs": max(16, int(spec_tier.hero_segs) // 2),
            "bevel_segs": int(spec_tier.bevel_segs),
            "roll_rings": max(3, int(spec_tier.bevel_segs) + 1),
            "max_ring_segs_ceiling": int(spec_tier.hero_segs),
        }

    act_tris = {str(k): float(v) for k, v in (actual_component_tris or {}).items() if v is not None and float(v) > 0}
    act_segs = {str(k): int(v) for k, v in (actual_component_segs or {}).items() if v is not None and int(v) > 0}

    state: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}
    for c in parsed:
        if c.name in by_name:
            raise ValueError(f"Duplicate ComponentBudgetSpec name: {c.name!r}")
        role = c.normalized_role()
        rcfg = COMPONENT_ROLES[role]
        mult = max(1, int(c.segs_mult if c.segs_mult is not None else rcfg["segs_mult"]))
        role_lo = int(rcfg["min_segs_ugc"] if is_ugc else rcfg["min_segs_hero"])
        role_hi = int(rcfg["max_segs_ugc"] if is_ugc else rcfg["max_segs_hero"])
        if spec_tier.hero_segs <= 8:
            role_lo = min(role_lo, max(6, int(spec_tier.hero_segs)))
        lo_s = _ceil_multiple(c.min_segs if c.min_segs is not None else role_lo, mult=mult, lo=max(6, mult), hi=role_hi)
        hi_s = _round_multiple(c.max_segs if c.max_segs is not None else role_hi, mult=mult, lo=lo_s, hi=64 if not is_ugc else 56)
        if hi_s < lo_s:
            hi_s = lo_s

        exp_val = float(c.scaling_exp if c.scaling_exp is not None else rcfg["scaling_exp"])
        ref_s = max(4, int(c.ref_segs))
        ref_t = float(c.ref_tris if c.ref_tris is not None else rcfg["default_ref_tris"])
        if c.name in act_tris:
            ref_t = max(4.0, act_tris[c.name] / float(max(1, c.count)))
            if c.name in act_segs:
                ref_s = max(4, act_segs[c.name])

        w_eff = float(rcfg["weight"]) * max(0.05, float(c.silhouette_weight))
        if role == "edge_bevel_trim":
            w_eff *= chamfer_boost

        st_entry: dict[str, Any] = {
            "spec": c,
            "name": c.name,
            "role": role,
            "count": max(1, int(c.count)),
            "mult": mult,
            "lo": lo_s,
            "hi": hi_s,
            "segs": lo_s,
            "abs_lo": max(6 if role != "primary_shell" else 16, mult),
            "ref_segs": ref_s,
            "ref_tris": ref_t,
            "exp": exp_val,
            "weight": w_eff,
            "curvature": max(0.05, min(1.0, float(c.curvature))),
            "coupled_to": c.coupled_to,
            "coupling_ratio": float(c.coupling_ratio),
            "coupling_mode": str(c.coupling_mode),
            "coupling_fixed_extra_segs": int(c.coupling_fixed_extra_segs),
            "children": [],
        }
        state.append(st_entry)
        by_name[c.name] = st_entry

    # Validate coupled-loop DAG (reject missing parents, self-coupling, and cycles) & topologically sort
    for st in state:
        parent_name = st["coupled_to"]
        if parent_name is None:
            continue
        if parent_name == st["name"]:
            raise ValueError(f"ComponentBudgetSpec({st['name']!r}) cannot be coupled to itself")
        if parent_name not in by_name:
            raise ValueError(
                f"ComponentBudgetSpec({st['name']!r}) coupled_to unknown parent {parent_name!r}; "
                f"available: {sorted(by_name)}"
            )
        by_name[parent_name]["children"].append(st)

    topo_order: list[dict[str, Any]] = []
    visit_mark: dict[str, int] = {}

    def _dfs_dag(node: dict[str, Any], path: list[str]) -> None:
        nm = node["name"]
        mk = visit_mark.get(nm, 0)
        if mk == 1:
            cyc = " -> ".join(path[path.index(nm):] + [nm])
            raise ValueError(f"Cyclic component coupling detected: {cyc}")
        if mk == 2:
            return
        visit_mark[nm] = 1
        p_nm = node["coupled_to"]
        if p_nm is not None:
            _dfs_dag(by_name[p_nm], path + [nm])
        visit_mark[nm] = 2
        topo_order.append(node)

    for st in state:
        if visit_mark.get(st["name"], 0) == 0:
            _dfs_dag(st, [])

    # Bottom-up LCM step-size lifting for exact_divisor coupled children (e.g. 2:1 cavity ratio=0.5,
    # mult=4 lifts parent crown_and_band mult to lcm(4, round(4/0.5)) = 8 -> 32/40/48/56 automatically!)
    for st in reversed(topo_order):
        p_nm = st["coupled_to"]
        if p_nm is not None and st["coupling_mode"] == "exact_divisor":
            parent_st = by_name[p_nm]
            req_step = max(1, int(round(float(st["mult"]) / max(float(st["coupling_ratio"]), 1e-6))))
            new_mult = math.lcm(int(parent_st["mult"]), req_step)
            if new_mult <= max(parent_st["hi"], 64):
                parent_st["mult"] = new_mult
                parent_st["abs_lo"] = _ceil_multiple(parent_st["abs_lo"], mult=new_mult, lo=new_mult, hi=max(parent_st["hi"], new_mult))
                parent_st["lo"] = _ceil_multiple(parent_st["lo"], mult=new_mult, lo=new_mult, hi=max(parent_st["hi"], new_mult))
                parent_st["hi"] = max(parent_st["lo"], (parent_st["hi"] // new_mult) * new_mult)
                parent_st["segs"] = parent_st["lo"]

    def _derive_child_segs(child_st: dict[str, Any], parent_segs: int) -> int:
        ratio = float(child_st["coupling_ratio"])
        extra = int(child_st["coupling_fixed_extra_segs"])
        mode = child_st["coupling_mode"]
        raw = float(parent_segs) * ratio
        if mode == "exact_divisor":
            derived = max(4, int(round(raw))) + extra
        elif mode == "arc_slice":
            derived = max(4, int(round(raw))) + extra
        else:
            derived = _round_multiple(raw, mult=child_st["mult"], lo=max(4, child_st["abs_lo"]), hi=max(child_st["hi"], 64)) + extra
        c_spec: ComponentBudgetSpec = child_st["spec"]
        if c_spec.min_segs is not None:
            derived = max(int(c_spec.min_segs), derived)
        if c_spec.max_segs is not None:
            derived = min(int(c_spec.max_segs), derived)
        return max(4, int(derived))

    def _descendants(root_st: dict[str, Any]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        queue = list(root_st["children"])
        while queue:
            cur = queue.pop(0)
            out.append(cur)
            queue.extend(cur["children"])
        return out

    def _propagate_coupled(root_st: dict[str, Any], root_segs: int) -> dict[str, int]:
        vals: dict[str, int] = {root_st["name"]: int(root_segs)}
        for child_st in _descendants(root_st):
            p_val = vals[child_st["coupled_to"]]
            vals[child_st["name"]] = _derive_child_segs(child_st, p_val)
        return vals

    def _sync_all_coupled() -> None:
        for st in topo_order:
            p_nm = st["coupled_to"]
            if p_nm is not None:
                st["segs"] = _derive_child_segs(st, int(by_name[p_nm]["segs"]))

    _sync_all_coupled()
    roots = [st for st in state if st["coupled_to"] is None]
    root_descendants = {st["name"]: _descendants(st) for st in roots}

    def _cost(st: dict[str, Any], s_val: int) -> float:
        return _est_component_tris(
            s_val,
            count=st["count"],
            ref_tris=st["ref_tris"],
            ref_segs=st["ref_segs"],
            scaling_exp=st["exp"],
        )

    def _group_cost(root_st: dict[str, Any], root_segs: int) -> float:
        vals = _propagate_coupled(root_st, root_segs)
        return sum(_cost(by_name[nm], sv) for nm, sv in vals.items())

    est_total = sum(_cost(st, st["segs"]) for st in state)

    # Step 1 guard: if floors already exceed hard_cap_tris, step down lowest-weight uncoupled roots safely
    for _ in range(256):
        if est_total <= hard_cap_tris:
            break
        candidates = [st for st in roots if st["segs"] - st["mult"] >= st["abs_lo"]]
        if not candidates:
            break

        def _victim_score(rt: dict[str, Any]) -> float:
            s_cur = rt["segs"]
            s_prev = s_cur - rt["mult"]
            v_cur = _propagate_coupled(rt, s_cur)
            v_prev = _propagate_coupled(rt, s_prev)
            loss = 0.0
            saved_t = 0.0
            for nm in v_cur:
                node = by_name[nm]
                sc_i, sp_i = float(v_cur[nm]), float(v_prev[nm])
                saved_t += _cost(node, int(sc_i)) - _cost(node, int(sp_i))
                if sp_i < sc_i:
                    loss += node["weight"] * node["curvature"] * ((1.0 / (sp_i * sp_i)) - (1.0 / (sc_i * sc_i)))
            return loss / max(saved_t, 1.0)

        victim = min(candidates, key=_victim_score)
        old_c = _group_cost(victim, victim["segs"])
        victim["segs"] -= victim["mult"]
        new_c = _group_cost(victim, victim["segs"])
        for nm, sv in _propagate_coupled(victim, victim["segs"]).items():
            by_name[nm]["segs"] = sv
        est_total += new_c - old_c

    # Step 2: Marginal sagitta-error-per-triangle water-filling over UNCOUPLED roots only!
    # Coupled children never allocate independent budget; upgrading a parent prices the FULL joint
    # triangle delta AND joint sagitta-error reduction across the parent + all coupled descendants.
    _ROLE_VISUAL_EXP = {
        "primary_shell": 6.5,
        "secondary_silhouette": 1.6,
        "hero_hardware": 1.0,
        "edge_bevel_trim": 0.75,
        "minor_hardware": 0.40,
        "interior_cavity": 0.30,
    }
    for _ in range(512):
        if est_total >= target_tris:
            break
        best_st = None
        best_gain = -1.0
        best_delta = 0.0
        best_vals: dict[str, int] | None = None
        for st in roots:
            nxt = st["segs"] + st["mult"]
            if nxt > st["hi"]:
                continue
            v_cur = _propagate_coupled(st, st["segs"])
            v_nxt = _propagate_coupled(st, nxt)
            delta_t = sum(_cost(by_name[nm], v_nxt[nm]) - _cost(by_name[nm], v_cur[nm]) for nm in v_cur)
            if est_total + delta_t > hard_cap_tris:
                continue
            joint_util = 0.0
            for nm in v_cur:
                node = by_name[nm]
                s_c = float(v_cur[nm])
                s_n = float(v_nxt[nm])
                if s_n > s_c:
                    err_drop = (1.0 / (s_c * s_c)) - (1.0 / (s_n * s_n))
                    vis_scale = _ROLE_VISUAL_EXP.get(node["role"], 1.0)
                    joint_util += node["weight"] * vis_scale * node["curvature"] * err_drop
            # Soft diminishing-returns cost denominator prevents large primary shells from being
            # starved by tiny hardware already well above smooth circular thresholds (`>= 20` segs)
            cost_norm = (max(delta_t, 1.0) ** 0.72)
            gain = joint_util / cost_norm
            if gain > best_gain:
                best_gain = gain
                best_st = st
                best_delta = delta_t
                best_vals = v_nxt
        if best_st is None or best_gain <= 0.0 or best_vals is None:
            break
        for nm, sv in best_vals.items():
            by_name[nm]["segs"] = sv
        est_total += best_delta

    _sync_all_coupled()
    est_total = sum(_cost(st, st["segs"]) for st in state)
    est_total_int = int(round(est_total))
    comp_out: dict[str, dict[str, Any]] = {}
    role_max_segs: dict[str, int] = {}
    max_ring_found = int(spec_tier.hero_segs)

    for st in state:
        c_tris = int(round(_cost(st, st["segs"])))
        role = st["role"]
        c_spec: ComponentBudgetSpec = st["spec"]
        eff_bev = (
            int(c_spec.bevel_segs)
            if c_spec.bevel_segs is not None
            else (3 if (st["segs"] >= 24 or chamfer_boost > 1.0) else max(2, int(spec_tier.bevel_segs)))
        )
        eff_rings = (
            int(c_spec.rings)
            if c_spec.rings is not None
            else (
                max(4, min(7, 3 + int(round(3.0 * (st["segs"] / 48.0) * chamfer_boost))))
                if role in ("primary_shell", "edge_bevel_trim")
                else max(2, min(5, 2 + int(round(2.0 * (st["segs"] / 32.0)))))
            )
        )
        comp_out[st["name"]] = {
            "role": role,
            "count": st["count"],
            "segs": int(st["segs"]),
            "min_segs": int(st["lo"]),
            "max_segs": int(st["hi"]),
            "bevel_segs": int(eff_bev),
            "rings": int(eff_rings),
            "allocated_tris": c_tris,
            "tri_share_pct": round(100.0 * c_tris / max(est_total_int, 1), 1),
            "curvature": round(st["curvature"], 3),
            "silhouette_weight": round(float(c_spec.silhouette_weight), 3),
            "coupled_to": st["coupled_to"],
            "coupling_ratio": round(float(st["coupling_ratio"]), 4) if st["coupled_to"] else None,
            "coupling_mode": st["coupling_mode"] if st["coupled_to"] else None,
            "coupling_fixed_extra_segs": int(st["coupling_fixed_extra_segs"]) if st["coupled_to"] else 0,
            "coupled_children": [ch["name"] for ch in root_descendants.get(st["name"], ())],
        }
        role_max_segs[role] = max(role_max_segs.get(role, 0), int(st["segs"]))
        max_ring_found = max(max_ring_found, int(st["segs"]))

    prim_s = role_max_segs.get("primary_shell") or max_ring_found
    sec_s = role_max_segs.get("secondary_silhouette") or _round_multiple(prim_s * 0.65, mult=4, lo=20, hi=36)
    hw_s = role_max_segs.get("hero_hardware") or _round_multiple(prim_s * 0.50, mult=4, lo=16, hi=32)
    minor_s = role_max_segs.get("minor_hardware") or min(hw_s, _round_multiple(prim_s * 0.35, mult=2, lo=10, hi=20))
    int_s = role_max_segs.get("interior_cavity") or _round_multiple(prim_s * 0.50, mult=4, lo=16, hi=24)
    bev_s = max(int(spec_tier.bevel_segs), 3 if (prim_s >= 32 or chamfer_boost > 1.0) else 2)
    roll_r = max(int(spec_tier.bevel_segs) + 1, min(7, 3 + int(round(3.5 * (prim_s / 48.0) * chamfer_boost))))

    return {
        "components": comp_out,
        "est_total_tris": est_total_int,
        "max_tris": eff_max_tris,
        "target_tris": int(round(target_tris)),
        "hard_cap_tris": int(round(hard_cap_tris)),
        "est_utilization": round(est_total_int / float(eff_max_tris), 4),
        "primary_segs": int(prim_s),
        "secondary_segs": int(sec_s),
        "hero_hardware_segs": int(hw_s),
        "minor_hardware_segs": int(minor_s),
        "interior_segs": int(int_s),
        "bevel_segs": int(bev_s),
        "roll_rings": int(roll_r),
        "max_ring_segs_ceiling": int(max_ring_found),
    }


def compute_dynamic_density_plan(
    *,
    asset_dir: str | os.PathLike[str] | None = None,
    base_tier: str | Mapping[str, Any] | None = None,
    max_tris: int | None = None,
    base_tris: int | None = None,
    ref_curved_frac: float | None = None,
    profile: str = "",
    target_util_min: float = 0.75,
    target_util_max: float = 0.96,
    min_hero_segs: int | None = None,
    max_hero_segs: int = 64,
    current_hero_segs: int | None = None,
    current_min_ring_segs: int | None = None,
    components: Sequence[ComponentBudgetSpec | Mapping[str, Any]] | None = None,
    actual_component_tris: Mapping[str, int] | None = None,
    actual_component_segs: Mapping[str, int] | None = None,
    genre: str | None = None,
) -> dict[str, Any]:
    """Dynamically allocate per-component & curved-silhouette density to use available budget cleanly.

    Velum Forge v2.7 upgrades over v2.6:
      - Accepts `components` (`ComponentBudgetSpec` list) for marginal sagitta-error-per-triangle
        water-filling allocation across `primary_shell`, `secondary_silhouette`, `hero_hardware`,
        `edge_bevel_trim`, `minor_hardware`, and `interior_cavity`.
      - Fixes the v2.6 `base_tris` downgrade bug via `current_hero_segs` / `current_min_ring_segs`
        (never recommends downgrading an already-escalated mesh when budget headroom remains!).
      - Ingests Stage-0 `asset_brief.json` curvature + `edge_chamfer_px` before `verify-ref` runs.
      - Remains 100% backward-compatible with all v2.6 kwargs and return dict keys.
    """
    sig = read_reference_curvature_signal(asset_dir)
    spec = (
        load_asset_detail_tier(asset_dir, fallback_tier=str(base_tier or DEFAULT_DETAIL_TIER))
        if (asset_dir is not None and base_tier is None)
        else resolve_detail_tier(base_tier or sig.get("detail_tier") or DEFAULT_DETAIL_TIER)
    )

    eff_profile = str(profile or sig.get("profile") or "").strip().lower()
    eff_kind = str(genre or sig.get("kind") or "").strip().lower()
    if max_tris is not None and int(max_tris) > 0:
        eff_max_tris = int(max_tris)
    elif sig.get("max_tris") is not None and int(sig["max_tris"]) > 0:
        eff_max_tris = int(sig["max_tris"])
    elif eff_profile == "roblox-ugc" or eff_kind == "ugc":
        eff_max_tris = 4000
    elif eff_profile == "roblox":
        eff_max_tris = 20000
    else:
        eff_max_tris = 20000

    eff_curved = (
        float(ref_curved_frac)
        if ref_curved_frac is not None
        else (float(sig["ref_curved_frac"]) if sig.get("ref_curved_frac") is not None else 0.0)
    )
    is_ugc = (eff_profile == "roblox-ugc") or (eff_kind == "ugc") or (eff_max_tris <= 4500)
    budget_scope = "whole_asset" if (is_ugc or eff_kind in ("ugc", "prop", "organic")) else "per_part"
    base_hero = max(8, int(spec.hero_segs))
    anchor_hero = (
        max(base_hero, int(current_hero_segs))
        if (current_hero_segs is not None and int(current_hero_segs) > 0)
        else base_hero
    )
    eff_min_hero = int(min_hero_segs) if min_hero_segs is not None else base_hero
    ugc_cap = 56 if (components is not None or (current_hero_segs is not None and int(current_hero_segs) >= 48)) else 48
    eff_max_hero = min(int(max_hero_segs), ugc_cap if is_ugc else 64)

    # Smooth curvature demand factor in [0.0, 1.0]: 0.0 for flat boxy assets, 1.0 for >=0.55 curved refs
    curve_demand = max(0.0, min(1.0, (eff_curved - 0.25) / 0.35)) if eff_curved > 0.0 else (0.65 if is_ugc else 0.35)
    target_util = float(target_util_min) + (float(target_util_max) - float(target_util_min)) * (0.35 + 0.55 * curve_demand)
    target_util = max(0.65, min(0.96, target_util))
    target_tris = int(round(eff_max_tris * target_util))
    edge_chamfer_px = sig.get("edge_chamfer_px")

    # Component-aware water-filling path (v2.7 primary path)
    if components is not None:
        alloc = allocate_component_budgets(
            components,
            max_tris=eff_max_tris,
            target_util_min=max(float(target_util_min), 0.80 if is_ugc else float(target_util_min)),
            target_util_max=min(float(target_util_max), 0.95 if is_ugc else float(target_util_max)),
            hard_util_cap=min(0.96, float(target_util_max)),
            curve_demand=curve_demand,
            edge_chamfer_px=edge_chamfer_px,
            is_ugc=is_ugc,
            actual_component_tris=actual_component_tris,
            actual_component_segs=actual_component_segs,
            base_tier=spec,
        )
        hero_segs = int(alloc["primary_segs"])
        arc_segs = int(alloc["secondary_segs"])
        medallion_segs = int(alloc["hero_hardware_segs"])
        minor_segs = int(alloc["minor_hardware_segs"])
        interior_segs = int(alloc["interior_segs"])
        roll_rings = int(alloc["roll_rings"])
        bevel_segs = int(alloc["bevel_segs"])
        max_ring_ceil = int(max(spec.hero_segs, alloc["max_ring_segs_ceiling"], hero_segs))
        escalated = hero_segs > base_hero or medallion_segs > int(spec.tube_segs)
        budget_scale = round(
            (float(target_tris) / max(float(base_tris), 1.0))
            if (base_tris is not None and int(base_tris) > 0)
            else (float(alloc["est_total_tris"]) / max(float(eff_max_tris) * 0.5, 1.0)),
            3,
        )
        reason = (
            f"v2.7_component_waterfill (est={alloc['est_total_tris']:,}/{eff_max_tris:,} tris="
            f"{alloc['est_utilization']*100:.1f}%, ref_curved={eff_curved*100:.0f}% -> "
            f"primary={hero_segs}, secondary={arc_segs}, hw={medallion_segs}, minor={minor_segs})"
        )
        return {
            "version": "2.7",
            "tier": spec.name,
            "profile": eff_profile,
            "genre": eff_kind,
            "budget_scope": budget_scope,
            "max_tris": eff_max_tris,
            "base_tris": int(base_tris) if base_tris is not None else None,
            "est_total_tris": int(alloc["est_total_tris"]),
            "ref_curved_frac": round(eff_curved, 4),
            "edge_chamfer_px": edge_chamfer_px,
            "curve_demand": round(curve_demand, 3),
            "target_utilization": round(target_util, 3),
            "target_tris_range": (int(round(eff_max_tris * target_util_min)), int(round(eff_max_tris * target_util_max))),
            "budget_scale": float(budget_scale),
            "escalated": bool(escalated),
            "hero_segs": hero_segs,
            "arc_segs": arc_segs,
            "roll_rings": roll_rings,
            "bevel_segs": bevel_segs,
            "medallion_segs": medallion_segs,
            "minor_segs": minor_segs,
            "interior_segs": interior_segs,
            "role_segs": {
                "primary_shell": hero_segs,
                "secondary_silhouette": arc_segs,
                "hero_hardware": medallion_segs,
                "edge_bevel_trim": bevel_segs,
                "minor_hardware": minor_segs,
                "interior_cavity": interior_segs,
            },
            "components": alloc["components"],
            "max_ring_segs_ceiling": max_ring_ceil,
            "reason": reason,
        }

    # Legacy / scalar path (100% backward-compatible + current_hero_segs downgrade bug fixed!)
    chamfer_roll_bonus = 1 if (edge_chamfer_px is not None and float(edge_chamfer_px) >= 7.0) else 0
    reason = "base_tier"
    if base_tris is not None and int(base_tris) > 0:
        cur_util = float(base_tris) / max(float(eff_max_tris), 1.0)
        budget_scale = float(target_tris) / max(float(base_tris), 1.0)
        starved_hw = current_min_ring_segs is not None and int(current_min_ring_segs) < 16
        if budget_scale > 1.08 and curve_demand >= 0.25:
            # Scale from actual `anchor_hero` (never falsely downgrading an already-escalated mesh!)
            seg_mul = max(
                1.0,
                min(float(eff_max_hero) / float(anchor_hero), budget_scale ** (0.64 * (0.55 + 0.45 * curve_demand))),
            )
            hero_segs = _round_multiple(anchor_hero * seg_mul, mult=4, lo=max(eff_min_hero, anchor_hero), hi=eff_max_hero)
            if starved_hw and anchor_hero >= 44:
                # Primary shell is already smooth -> hold primary and direct unused budget to starved hardware!
                hero_segs = min(eff_max_hero, anchor_hero)
                reason = (
                    f"reallocate_to_starved_hardware (base={int(base_tris):,}/{eff_max_tris:,} tris={cur_util*100:.0f}%, "
                    f"primary={anchor_hero}, min_ext_ring={int(current_min_ring_segs)} -> keep primary={hero_segs}, "
                    f"upgrade hero_hardware>=20 & minor>=16)"
                )
            else:
                reason = (
                    f"unused_budget_escalation (base={int(base_tris):,}/{eff_max_tris:,} tris={cur_util*100:.0f}%, "
                    f"ref_curved={eff_curved*100:.0f}% -> hero_segs={hero_segs})"
                )
        else:
            hero_segs = _round_multiple(anchor_hero, mult=4, lo=eff_min_hero, hi=eff_max_hero)
            reason = f"budget_aligned (base={int(base_tris):,}/{eff_max_tris:,} tris={cur_util*100:.0f}%)"
    else:
        # Proactive first-build escalation when references show smooth curved forms & budget allows it
        if curve_demand >= 0.45 and eff_max_tris >= 3500:
            desired = (40 + int(round(8 * curve_demand))) if is_ugc else (48 + int(round(16 * curve_demand)))
            hero_segs = _round_multiple(max(base_hero, desired), mult=4, lo=eff_min_hero, hi=eff_max_hero)
            budget_scale = (hero_segs / float(base_hero)) ** 1.45
            reason = (
                f"reference_curvature_escalation (max_tris={eff_max_tris:,}, "
                f"ref_curved={eff_curved*100:.0f}% -> hero_segs={hero_segs})"
            )
        else:
            hero_segs = _round_multiple(base_hero, mult=4, lo=eff_min_hero, hi=eff_max_hero)
            budget_scale = 1.0

    escalated = hero_segs > base_hero
    arc_segs = _round_multiple(max(int(spec.arch_fillet_segs), hero_segs * 0.72), mult=4, lo=16, hi=max(32, eff_max_hero))
    roll_rings = max(int(spec.bevel_segs) + 1, min(7, 3 + chamfer_roll_bonus + int(round(3.5 * (hero_segs / 48.0)))))
    bevel_segs = max(int(spec.bevel_segs), 3 if hero_segs >= 32 else 2)
    medallion_segs = _round_multiple(max(24, hero_segs * 0.70), mult=4, lo=20, hi=min(40, eff_max_hero))
    minor_segs = _round_multiple(max(16, hero_segs * 0.42), mult=4, lo=16 if (curve_demand >= 0.40 and spec.hero_segs > 8) else 12, hi=24)
    interior_segs = _round_multiple(hero_segs * 0.50, mult=4, lo=16, hi=24 if is_ugc else 32)

    return {
        "version": "2.7",
        "tier": spec.name,
        "profile": eff_profile,
        "genre": eff_kind,
        "budget_scope": budget_scope,
        "max_tris": eff_max_tris,
        "base_tris": int(base_tris) if base_tris is not None else None,
        "ref_curved_frac": round(eff_curved, 4),
        "edge_chamfer_px": edge_chamfer_px,
        "curve_demand": round(curve_demand, 3),
        "target_utilization": round(target_util, 3),
        "target_tris_range": (int(round(eff_max_tris * target_util_min)), int(round(eff_max_tris * target_util_max))),
        "budget_scale": round(float(budget_scale), 3),
        "escalated": bool(escalated),
        "hero_segs": int(hero_segs),
        "arc_segs": int(arc_segs),
        "roll_rings": int(roll_rings),
        "bevel_segs": int(bevel_segs),
        "medallion_segs": int(medallion_segs),
        "minor_segs": int(minor_segs),
        "interior_segs": int(interior_segs),
        "role_segs": {
            "primary_shell": int(hero_segs),
            "secondary_silhouette": int(arc_segs),
            "hero_hardware": int(medallion_segs),
            "edge_bevel_trim": int(bevel_segs),
            "minor_hardware": int(minor_segs),
            "interior_cavity": int(interior_segs),
        },
        "components": {},
        "max_ring_segs_ceiling": int(max(spec.hero_segs, hero_segs)),
        "reason": reason,
    }


def _unpack_closed_loop_build_result(raw: Any) -> tuple[Any, int, dict[str, int]]:
    """Extract `(payload_obj, total_tris, per_part_tris)` from a `solve_density_plan_closed_loop` build callback."""
    part_tris: dict[str, int] = {}
    payload = raw
    total_tris: int | None = None

    if isinstance(raw, tuple):
        if len(raw) >= 3:
            payload = raw[0]
            total_tris = int(raw[1]) if raw[1] is not None else None
            if isinstance(raw[2], Mapping):
                part_tris = {str(k): int(v) for k, v in raw[2].items() if v is not None}
        elif len(raw) == 2:
            payload = raw[0]
            if isinstance(raw[1], Mapping):
                part_tris = {str(k): int(v) for k, v in raw[1].items() if v is not None}
            elif raw[1] is not None:
                total_tris = int(raw[1])

    if total_tris is None:
        faces = getattr(payload, "faces", None)
        if faces is not None:
            total_tris = sum(max(0, len(f.verts) - 2) for f in faces)
        elif part_tris:
            total_tris = sum(max(0, int(v)) for v in part_tris.values())
        else:
            raise ValueError("build_fn must return bm, (payload, total_tris), (payload, part_tris), or (payload, total_tris, part_tris)")

    return payload, int(total_tris), part_tris


def _maybe_free_bmesh(obj: Any) -> None:
    free_fn = getattr(obj, "free", None)
    if callable(free_fn) and hasattr(obj, "faces") and hasattr(obj, "verts"):
        try:
            free_fn()
        except Exception:
            pass


def solve_density_plan_closed_loop(
    build_fn: Callable[[dict[str, Any]], Any],
    components: Sequence[ComponentBudgetSpec | Mapping[str, Any]],
    *,
    asset_dir: str | os.PathLike[str] | None = None,
    base_tier: str | Mapping[str, Any] | None = None,
    max_tris: int | None = None,
    ref_curved_frac: float | None = None,
    profile: str = "",
    genre: str | None = None,
    target_util_band: tuple[float, float] = (0.82, 0.95),
    hard_util_cap: float = 0.97,
    max_iters: int = 3,
    free_intermediate_bmesh: bool = True,
) -> tuple[dict[str, Any], Any, dict[str, Any]]:
    """Run <= `max_iters` fast closed-loop passes calibrating per-component costs to hit target utilization.

    Guarantees deterministic convergence inside `target_util_band * max_tris` (default `82%..95%`)
    without ever exceeding `max_tris`. Pure-Python / BMesh-friendly (`<150 ms`, zero rendering).
    """
    comp_specs = [ComponentBudgetSpec.from_any(c) for c in components]
    t_lo_orig, t_hi_orig = float(target_util_band[0]), float(target_util_band[1])
    t_lo, t_hi = t_lo_orig, t_hi_orig
    eff_iters = max(1, min(6, int(max_iters)))

    actual_part_tris: dict[str, int] | None = None
    actual_part_segs: dict[str, int] | None = None
    history: list[dict[str, Any]] = []

    best_plan: dict[str, Any] | None = None
    best_payload: Any = None
    best_tris: int = 0
    best_score: float = -1e18
    converged = False

    prev_plan = get_active_density_plan()
    try:
        for it in range(1, eff_iters + 1):
            plan = compute_dynamic_density_plan(
                asset_dir=asset_dir,
                base_tier=base_tier,
                max_tris=max_tris,
                ref_curved_frac=ref_curved_frac,
                profile=profile,
                target_util_min=t_lo,
                target_util_max=t_hi,
                components=comp_specs,
                actual_component_tris=actual_part_tris,
                actual_component_segs=actual_part_segs,
                genre=genre,
            )
            eff_cap = int(plan["max_tris"])
            lo_tris = int(round(eff_cap * t_lo_orig))
            hi_tris = int(round(eff_cap * t_hi_orig))
            mid_tris = 0.5 * (lo_tris + hi_tris)

            set_active_density_plan(plan)
            raw_res = build_fn(plan)
            payload, measured_tris, part_tris = _unpack_closed_loop_build_result(raw_res)

            util = measured_tris / max(float(eff_cap), 1.0)
            in_band = (lo_tris <= measured_tris <= hi_tris) and (measured_tris <= eff_cap)
            within_cap = measured_tris <= eff_cap
            # Prefer valid within-cap builds closest to target band midpoint; heavily penalize overshoots
            if within_cap:
                score = 1000.0 - abs(measured_tris - mid_tris) / max(float(eff_cap), 1.0) * 100.0
                if in_band:
                    score += 500.0
            else:
                score = -float(measured_tris - eff_cap)

            history.append(
                {
                    "iter": it,
                    "measured_tris": measured_tris,
                    "est_tris": int(plan.get("est_total_tris") or 0),
                    "utilization_pct": round(util * 100.0, 2),
                    "within_cap": within_cap,
                    "in_band": in_band,
                    "segs": {k: int(v["segs"]) for k, v in (plan.get("components") or {}).items()},
                }
            )

            if score > best_score:
                if best_payload is not None and best_payload is not payload and free_intermediate_bmesh:
                    _maybe_free_bmesh(best_payload)
                best_score = score
                best_plan = plan
                best_payload = payload
                best_tris = measured_tris
            elif payload is not best_payload and free_intermediate_bmesh:
                _maybe_free_bmesh(payload)

            if in_band:
                converged = True
                break

            # Calibrate per-component cost model from exact measured output for next pass
            plan_comps = plan.get("components") or {}
            actual_part_segs = {k: int(v["segs"]) for k, v in plan_comps.items()}
            if part_tris:
                actual_part_tris = {str(k): max(1, int(v)) for k, v in part_tris.items()}
            else:
                est_sum = max(1.0, float(plan.get("est_total_tris") or measured_tris))
                scale_f = float(measured_tris) / est_sum
                actual_part_tris = {
                    k: max(4, int(round(float(v.get("allocated_tris") or 10) * scale_f)))
                    for k, v in plan_comps.items()
                }

            # Only tighten `t_hi` when our already-calibrated estimate STILL overshoots (iter >= 2)
            if it >= 2 and measured_tris > hi_tris:
                overshoot_frac = (measured_tris - hi_tris) / max(float(eff_cap), 1.0)
                t_hi = max(t_lo + 0.02, t_hi - max(0.02, overshoot_frac * 0.8))
            if it >= 2 and measured_tris > eff_cap:
                t_hi = max(t_lo, min(t_hi, float(hard_util_cap) - 0.03 * it))
    finally:
        if best_plan is not None:
            set_active_density_plan(best_plan)
        else:
            set_active_density_plan(prev_plan)

    assert best_plan is not None
    eff_cap_final = int(best_plan["max_tris"])
    report = {
        "converged": bool(converged),
        "iterations": len(history),
        "actual_tris": int(best_tris),
        "max_tris": eff_cap_final,
        "utilization_pct": round(100.0 * best_tris / max(float(eff_cap_final), 1.0), 2),
        "target_util_band": [round(float(target_util_band[0]), 3), round(float(target_util_band[1]), 3)],
        "history": history,
    }
    best_plan["closed_loop"] = report
    return best_plan, best_payload, report


def apply_dynamic_density_metadata(ob: Any, plan: Mapping[str, Any]) -> None:
    """Stamp resolved v2.7 dynamic density metadata onto a Blender mesh object for QA & verify-export."""
    if ob is None or not plan:
        return
    try:
        ob["vf_dynamic_hero_segs"] = int(plan.get("max_ring_segs_ceiling") or plan.get("hero_segs") or 32)
        if plan.get("max_tris") is not None:
            ob["vf_budget_max_tris"] = int(plan["max_tris"])
        if plan.get("ref_curved_frac") is not None:
            ob["vf_ref_curved_frac"] = float(plan["ref_curved_frac"])
        ob["vf_dynamic_density_version"] = str(plan.get("version") or "2.7")
        if plan.get("budget_scope"):
            ob["vf_budget_scope"] = str(plan["budget_scope"])

        comps = plan.get("components")
        hw_segs_vals = [
            int(v["segs"])
            for v in (comps.values() if isinstance(comps, Mapping) else ())
            if isinstance(v, Mapping) and v.get("role") in ("hero_hardware", "secondary_silhouette") and v.get("segs")
        ]
        min_hw_segs = min(hw_segs_vals) if hw_segs_vals else int(plan.get("minor_segs") or 16)
        ob["vf_dynamic_min_hw_segs"] = int(min_hw_segs)

        compact = {
            "version": str(plan.get("version") or "2.7"),
            "tier": str(plan.get("tier") or ""),
            "profile": str(plan.get("profile") or ""),
            "budget_scope": str(plan.get("budget_scope") or ""),
            "max_tris": int(plan["max_tris"]) if plan.get("max_tris") is not None else None,
            "hero_segs": int(plan.get("hero_segs") or 0),
            "max_ring_segs_ceiling": int(plan.get("max_ring_segs_ceiling") or plan.get("hero_segs") or 0),
            "min_hw_segs": int(min_hw_segs),
            "components": (
                {
                    str(k): {
                        "role": str(v.get("role") or ""),
                        "segs": int(v.get("segs") or 0),
                        "allocated_tris": int(v.get("allocated_tris") or 0),
                    }
                    for k, v in comps.items()
                    if isinstance(v, Mapping)
                }
                if isinstance(comps, Mapping)
                else {}
            ),
        }
        ob["vf_dynamic_plan_json"] = json.dumps(compact, separators=(",", ":"))
    except Exception:
        pass


__all__ = [
    "COMPONENT_ROLES",
    "ComponentBudgetSpec",
    "DEFAULT_DETAIL_TIER",
    "DETAIL_CLASSES",
    "DETAIL_TIERS",
    "DetailTierSpec",
    "VALID_DETAIL_TIERS",
    "allocate_component_budgets",
    "apply_dynamic_density_metadata",
    "compute_dynamic_density_plan",
    "get_active_density_plan",
    "get_active_tier",
    "load_asset_detail_tier",
    "read_reference_curvature_signal",
    "reset_active_density_plan",
    "reset_active_tier",
    "resolve_component_segs",
    "resolve_detail_tier",
    "set_active_density_plan",
    "set_active_tier",
    "solve_density_plan_closed_loop",
]
