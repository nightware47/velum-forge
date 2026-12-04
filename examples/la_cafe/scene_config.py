"""Shared real-world dimensions, multi-datum elevations, clearance registry & helpers for La Cafe.

Coordinate System (Velum Forge standard, 1.0 unit = 1.0 m):
- +Y = Forward / East (Ocean Dr front facade)
- -Y = Back / West (rear service wall)
- +X = South (8th St side facade — appears on the LEFT when viewing +Y front from Ocean Dr)
- -X = North (north patio side — appears on the RIGHT when viewing +Y front from Ocean Dr)
- +Z = Up, Z_ROAD = 0.0000 m lowest road datum.
"""
from __future__ import annotations

import math
import os
from typing import Iterable

import bmesh
import bpy

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
CAD_DIR = os.path.join(THIS_DIR, "cad")
TEX_SRC_DIR = os.path.join(THIS_DIR, "textures_src")
TEX_DIR = os.path.join(THIS_DIR, "textures")
RENDERS_DIR = os.path.join(THIS_DIR, "renders")
VAR_DIR = os.path.join(THIS_DIR, "variants")
LOD_DIR = os.path.join(THIS_DIR, "lods")
EXPORT_DIR = os.path.join(THIS_DIR, "export")

# ---------------------------------------------------------------------------
# Multi-Datum Elevations (meters, strictly anchored, zero gaps / zero negative embed)
# ---------------------------------------------------------------------------
Z_ROAD = 0.000          # Lowest asphalt road border datum (grounds asset at Z = 0.0000 m)
Z_SW = 0.150            # Concrete Ocean Dr & terracotta-pink 8th St sidewalk top surface
Z_CURB_TOP = 0.154      # Yellow painted curb lip slightly proud of asphalt
Z_PATIO_DECK = 0.210    # Covered front porch terrace deck under L2 overhang
Z_FLOOR_INT = 0.230     # Finished interior terrazzo/checkered floor
Z_L1_CEIL = 3.550       # Ground floor interior ceiling underside
Z_L2_SLAB = 3.720       # 2nd floor structural slab top / balcony floor
Z_L2_PARAPET = 4.780    # 2nd floor pierced breeze-block balcony parapet top
Z_L3_SLAB = 6.760       # 3rd floor structural slab top / balcony floor
Z_L3_PARAPET = 7.820    # 3rd floor pierced breeze-block balcony parapet top
Z_ROOF_SLAB = 9.760     # Main flat roof slab top
Z_ROOF_PARAPET = 10.960 # Crown pierced breeze-block roof parapet top

# Structural seat embed (`2.0 mm` > QA `eps=1.0 mm` prevents back-to-back warnings & guarantees BVH contact)
SEAT = 0.002

# ---------------------------------------------------------------------------
# Building & Site Horizontal Bounds (meters)
# ---------------------------------------------------------------------------
# Main building structural envelope
BLDG_X_MIN = -6.80      # North wall
BLDG_X_MAX = 6.80       # South wall (8th St facade) -> 13.60 m Ocean Dr frontage
BLDG_Y_MIN = -9.00      # West rear wall
BLDG_Y_MAX = 3.40       # Upper floor structural front slab edge (12.40 m depth)
WALL_T = 0.28           # Exterior stucco wall thickness

# Recessed ground-floor storefront & upper balcony walls
STORE_Y = 2.30          # Ground-floor storefront glass plane on Ocean Dr (+Y)
BALC_WALL_Y = 2.15      # Recessed L2 & L3 exterior front wall behind cantilevered balconies
BALC_FRONT_Y = 3.88     # Cantilevered L2/L3/Roof breeze-block outer edge
BALC_X_MIN = -7.05      # Balcony side wrap on North
BALC_X_MAX = 7.05       # Balcony side wrap on South

# Interior room bounds (ground floor La Cafe dining + bar)
INT_X_MIN = BLDG_X_MIN + WALL_T  # -6.52
INT_X_MAX = BLDG_X_MAX - WALL_T  # +6.52
INT_Y_MIN = -8.72                # Back bar / kitchen partition wall at Y = -5.60 (cafe depth 7.9 m)
CAFE_BACK_Y = -5.60              # Interior back wall of cafe dining/bar hall
CAFE_LEFT_X = -6.52              # North interior wall (bar runs along back/north-west!)
CAFE_RIGHT_X = 6.52              # South interior wall (8th St storefront windows)

# Sidewalk & corner streetscape apron bounds
SITE_X_MIN = -9.00      # North patio & tree margin
SITE_X_MAX = 10.60      # South 8th St sidewalk + yellow curb edge
SITE_Y_MIN = -9.40      # Rear alley curb
SITE_Y_MAX = 9.40       # East Ocean Dr sidewalk + yellow curb edge
ROAD_X_MAX = 11.80      # Narrow 8th St asphalt border
ROAD_Y_MAX = 10.80      # Narrow Ocean Dr asphalt border
CORNER_CURB_R = 2.40    # Curved SE corner curb radius (8th St & Ocean Dr)

# ---------------------------------------------------------------------------
# Color Palette (Classic Ocean Dr default; overridable by variants)
# ---------------------------------------------------------------------------
DEFAULT_PALETTE = {
    "stucco_cream_a": "#E7DEC8",
    "stucco_cream_b": "#DACFB6",
    "stucco_white_a": "#FCFBF7",
    "stucco_white_b": "#F2EFE6",
    "breeze_a": "#FAF8F2",
    "breeze_b": "#ECE8DE",
    "plinth_warm": "#D5CCB8",
    "awning_green_a": "#0E563B",
    "awning_green_b": "#093E2A",
    "awning_tan_a": "#936E4C",
    "awning_tan_b": "#7C5B3D",
    "umbrella_green_a": "#0E6245",
    "umbrella_green_b": "#094732",
    "balc_divider_green": "#184735",
    "bronze_frame": "#222422",
    "sidewalk_concrete": "#C9C3B8",
    "sidewalk_pink": "#C68B7E",
    "curb_yellow": "#D7A732",
    "tactile_yellow": "#E4B82E",
    "asphalt": "#36383B",
    "terracotta": "#A95B3D",
    "stone_planter": "#CFC9BC",
    "rattan_honey": "#BA8349",
    "velvet_emerald": "#114B3A",
    "walnut_wood": "#4A2E1E",
    "marble_white": "#F1EFEA",
    "brass": "#C9A14A",
    "chrome": "#D8DCDE",
    "host_charcoal": "#323539",
    "bougainvillea_a": "#C81C6B",
    "bougainvillea_b": "#E43888",
    "foliage_dark": "#23491F",
    "foliage_mid": "#35682B",
    "foliage_bright": "#4F8436",
    "palm_trunk": "#6A5C4D",
}


# ---------------------------------------------------------------------------
# Deterministic 2D Obstacle Clearance Registry
# ---------------------------------------------------------------------------
class ClearanceRegistry:
    """Tracks 2D `(x, y, radius, label)` obstacles so patio tables/chairs/umbrellas never collide."""

    def __init__(self) -> None:
        self.items: list[tuple[float, float, float, str]] = []

    def add(self, x: float, y: float, radius: float, label: str = "") -> None:
        self.items.append((float(x), float(y), float(radius), label))

    def check(self, x: float, y: float, radius: float, margin: float = 0.04,
              ignore_prefix: str | None = None) -> tuple[bool, str]:
        for ox, oy, orad, lbl in self.items:
            if ignore_prefix and lbl.startswith(ignore_prefix):
                continue
            d = math.hypot(x - ox, y - oy)
            req = radius + orad + margin
            if d < req:
                return False, f"collision with '{lbl}' at ({ox:.2f},{oy:.2f}): dist={d:.3f} < {req:.3f}"
        return True, ""

    def as_tuples(self) -> list[tuple[float, float, float]]:
        return [(x, y, r) for x, y, r, _ in self.items]


# ---------------------------------------------------------------------------
# Compact Material Helper (guarantees ZERO unused material slots in QA!)
# ---------------------------------------------------------------------------
def compact_bmesh_materials(bm: bmesh.types.BMesh, mats_list: list[bpy.types.Material]) -> list[bpy.types.Material]:
    """Remap `f.material_index` in `bm` to ONLY the materials actually used by faces."""
    used_indices = sorted({f.material_index for f in bm.faces if 0 <= f.material_index < len(mats_list)})
    if not used_indices:
        return [mats_list[0]] if mats_list else []
    remap = {old_i: new_i for new_i, old_i in enumerate(used_indices)}
    for f in bm.faces:
        f.material_index = remap.get(f.material_index, 0)
    return [mats_list[i] for i in used_indices]


def ensure_all_islands_outward_local(bm: bmesh.types.BMesh) -> None:
    """Orient every closed island outward using signed volume about an island-local anchor vertex.

    Avoids float32 cancellation on small islands (e.g. 5 mm botanical stamens) located meters from origin.
    """
    bm.faces.ensure_lookup_table()
    if not bm.faces:
        return
    visited = set()
    for f in bm.faces:
        if f.index in visited:
            continue
        stack = [f]
        comp = []
        visited.add(f.index)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in visited:
                        visited.add(nf.index)
                        stack.append(nf)
        if any(len(e.link_faces) != 2 for cf in comp for e in cf.edges):
            continue
        ref = comp[0].verts[0].co
        vol6 = 0.0
        for cf in comp:
            vs = cf.verts
            if len(vs) < 3:
                continue
            a = vs[0].co - ref
            for k in range(1, len(vs) - 1):
                b = vs[k].co - ref
                c = vs[k + 1].co - ref
                vol6 += a.dot(b.cross(c))
        if vol6 < -1e-13:
            bmesh.ops.reverse_faces(bm, faces=comp)
    bm.normal_update()


def register_object_meta(ob: bpy.types.Object, *, asset_set: str, sc_part: str | None = None,
                         sc_role: str = "solid", instanced: bool = False) -> bpy.types.Object:
    """Attach standard Velum Forge metadata to `ob`."""
    ob["vf_asset_set"] = str(asset_set)
    ob["sc_part"] = str(sc_part or ob.name)
    ob["sc_role"] = str(sc_role)
    if instanced:
        ob["vf_instanced"] = True
    return ob
