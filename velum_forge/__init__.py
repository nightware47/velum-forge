"""Velum Forge — AI-Driven B-Rep CAD, Blender 5.2+ PBR Baking, LOD & Game Asset Studio."""
from __future__ import annotations

from pathlib import Path

__version__ = "3.0.0"


def get_velum_forge_version() -> str:
    """Return the canonical Velum Forge semantic version string."""
    return __version__

PKG_DIR = Path(__file__).resolve().parent
REPO_ROOT = PKG_DIR.parent
ENGINE_DIR = REPO_ROOT / "engine"
BLENDER_ENGINE_DIR = ENGINE_DIR / "blender"
CAD_ENGINE_DIR = ENGINE_DIR / "cad"
PLUGIN_SRC_DIR = REPO_ROOT / "plugins" / "velum-forge"
ASSETS_DIR = REPO_ROOT / "assets"
EXAMPLES_DIR = ASSETS_DIR  # Backwards-compatible alias
UI_DIR = PKG_DIR / "ui"
