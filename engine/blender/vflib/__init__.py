"""Velum Forge Blender Engine (`vflib`) — Core, Geometry, Arch, Doors, Weapons, UGC, Props, Detail Tiers, Retexture, Ref Audit, PBR Patterns, Hero UV Packing, PBR Baking, BVH Integrity, Refs, LODs & Export."""
from . import arch, bake, core, detail, doors, export, gameready, geo, integrity, lod, mats, palette, pbr_patterns, props, quadflow, ref_audit, refs, render, retexture, ugc, uv, weapons

__version__ = "3.0.0"


def get_velum_forge_version() -> str:
    """Return the canonical Velum Forge semantic version string."""
    return __version__


__all__ = [
    "arch",
    "bake",
    "core",
    "detail",
    "doors",
    "export",
    "gameready",
    "geo",
    "get_velum_forge_version",
    "integrity",
    "lod",
    "mats",
    "palette",
    "pbr_patterns",
    "props",
    "quadflow",
    "ref_audit",
    "refs",
    "render",
    "retexture",
    "ugc",
    "uv",
    "weapons",
]
