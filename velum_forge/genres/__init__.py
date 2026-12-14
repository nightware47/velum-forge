"""Declarative Category -> Subcategory Engineering Methodology Registry for Velum Forge v2.0."""
from __future__ import annotations

from .registry import (
    GENRE_REGISTRY,
    KIND_ALIASES,
    GenreMethodology,
    canonical_kind,
    list_subcategories,
    resolve_methodology,
)
from .weapon_part_presets import (
    DETAIL_TIER_RADIAL_GUIDE,
    NON_COPY_PASTE_DIRECTIVE,
    SUBCATEGORY_RECOMMENDED_PARTS,
    WEAPON_CLEARANCE_CONTRACT_MM,
    WEAPON_PART_PRESETS,
    WeaponPartPreset,
    build_weapon_brief_presets_payload,
    get_weapon_part_presets,
    render_weapon_part_guides_markdown,
)

__all__ = [
    "DETAIL_TIER_RADIAL_GUIDE",
    "GENRE_REGISTRY",
    "KIND_ALIASES",
    "NON_COPY_PASTE_DIRECTIVE",
    "SUBCATEGORY_RECOMMENDED_PARTS",
    "WEAPON_CLEARANCE_CONTRACT_MM",
    "WEAPON_PART_PRESETS",
    "GenreMethodology",
    "WeaponPartPreset",
    "build_weapon_brief_presets_payload",
    "canonical_kind",
    "get_weapon_part_presets",
    "list_subcategories",
    "render_weapon_part_guides_markdown",
    "resolve_methodology",
]
