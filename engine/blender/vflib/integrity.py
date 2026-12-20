"""Hard BVH Shell-Integrity, Socket-Contact & Signed-Volume Normal Gates (`vflib.integrity`).

Prevents shell poke-throughs, floating parts, and inverted normals on concave/forked closed manifolds.
"""
from __future__ import annotations

import json
import math
import os
import sys

try:
    import bmesh
    import bpy
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
except ImportError:  # Pure-Python import / test inspection outside Blender
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]
    Vector = None  # type: ignore[assignment]
    BVHTree = None  # type: ignore[assignment]

if bpy is not None:
    if not __package__:
        _vflib_dir = os.path.dirname(os.path.abspath(__file__))
        _blender_dir = os.path.dirname(_vflib_dir)
        if _blender_dir not in sys.path:
            sys.path.insert(0, _blender_dir)
        import vflib  # noqa: F401
        __package__ = "vflib"
    from . import core
else:
    core = None  # type: ignore[assignment]


def ensure_positive_signed_volume(bm: bmesh.types.BMesh) -> float:
    """Enforce 100% outward face normals on any closed `S^2` manifold using exact 3D signed volume."""
    bm.faces.ensure_lookup_table()
    vol6 = 0.0
    for f in bm.faces:
        if len(f.verts) >= 3:
            v0 = f.verts[0].co
            for k in range(1, len(f.verts) - 1):
                vol6 += v0.dot(f.verts[k].co.cross(f.verts[k + 1].co))
    if vol6 < 0.0:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
        vol6 = -vol6
    return vol6 / 6.0


def verify_socket_contact(
    primary_ob: bpy.types.Object,
    sub_objects: list[bpy.types.Object],
    *,
    forbid_medial_cross_names: set[str] | None = None,
    medial_eps: float = 0.002,
) -> list[str]:
    """Verify every sub-object contacts `primary_ob` (0 floating islands) and respects symmetry planes."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()

    bm_prim = bmesh.new()
    bm_prim.from_object(primary_ob, dg)
    bm_prim.transform(primary_ob.matrix_world)
    bvh_prim = BVHTree.FromBMesh(bm_prim)

    forbid = forbid_medial_cross_names or set()
    errors: list[str] = []

    for ob in sub_objects:
        if ob == primary_ob or ob.type != "MESH":
            continue
        bm = bmesh.new()
        bm.from_object(ob, dg)
        bm.transform(ob.matrix_world)
        bvh_sub = BVHTree.FromBMesh(bm)

        if not bvh_prim.overlap(bvh_sub):
            errors.append(f"{ob.name}: FLOATING (0 BVH contact with {primary_ob.name})")

        if ob.name in forbid:
            for v in bm.verts:
                if abs(v.co.x) < medial_eps:
                    errors.append(f"{ob.name}: crossed X=0 medial plane at {tuple(round(c, 4) for c in v.co)}")
                    break
        bm.free()

    bm_prim.free()
    return errors



# ---------------------------------------------------------------------------
# Quad-Flow Topology Verification, Wireframe Proof & Clearance Audits
# ---------------------------------------------------------------------------

_ORGANIC_SURFACE_SUBSTRS = (
    "pistolgrip", "foregrip", "buttpad", "cushion", "pillow", "sofa",
    "upholster", "fabric", "cloth", "foliage", "canopy", "frond",
    "terrain", "boulder", "creature", "animal", "pastry", "character", "human",
)
_ORGANIC_SURFACE_EXACT_TOKENS = {
    "grip", "cheek", "leaf", "leaves", "bark", "trunk", "branch", "palm",
    "bush", "hedge", "shrub", "flower", "vine", "grass", "moss", "rock",
    "fish", "fin", "fruit", "bread", "head", "hair", "hand", "hands",
}


def classify_planar_transition_tri(
    min_angle_deg: float,
    aspect: float,
    adj_dihedrals_deg,
    *,
    is_rigid_hard_surface: bool = True,
    coplanar_deg: float = 2.0,
    crease_deg: float = 60.0,
    min_clean_angle_deg: float = 15.0,
    max_clean_aspect: float = 8.0,
) -> bool:
    """Pure-Python classifier distinguishing clean flat-face hard-surface transition triangles
    (e.g. `3->2` / `2->1` local loop terminations on rigid billet/architectural faces) from
    curved/organic triangles and needle slivers.

    Returns ``True`` iff ``is_rigid_hard_surface`` is True, ``min_angle_deg >= min_clean_angle_deg``
    (default 15 deg), ``aspect <= max_clean_aspect`` (default 8.0), and every adjacent edge dihedral
    lies on a flat plane (``<= coplanar_deg``) or crisp hard crease (``>= crease_deg``).
    Organic/deforming/SubD meshes (``is_rigid_hard_surface=False``) ALWAYS return ``False``.
    """
    if not is_rigid_hard_surface:
        return False
    if float(min_angle_deg) < float(min_clean_angle_deg):
        return False
    if float(aspect) > float(max_clean_aspect):
        return False
    c_deg = float(coplanar_deg)
    h_deg = float(crease_deg)
    for d in adj_dihedrals_deg:
        df = float(d)
        if c_deg < df < h_deg:
            return False
    return True


def classify_elongated_flat_face(
    obb_aspect: float,
    min_angle_deg: float,
    n_verts: int,
    has_coplanar_long_edge: bool,
    *,
    is_bevel_strip: bool = False,
    max_flat_aspect: float = 10.0,
    min_quad_angle_deg: float = 22.0,
    min_tri_angle_deg: float = 15.0,
) -> bool:
    """Pure-Python classifier identifying elongated/skewed wrapped flat-panel faces
    (e.g. `150:1-800:1` cascade needle quads or acute skewed flat panels) while cleanly
    exempting bevel strips and standalone thin trim planks (`has_coplanar_long_edge=False`).
    """
    if not has_coplanar_long_edge or is_bevel_strip:
        return False
    asp = float(obb_aspect)
    ang = float(min_angle_deg)
    nv = int(n_verts)
    if asp > float(max_flat_aspect):
        return True
    if nv == 4 and ang < float(min_quad_angle_deg):
        return True
    if nv == 3 and ang < float(min_tri_angle_deg):
        return True
    return False


def classify_starburst_vertex(
    valence: int,
    incident_tris: int,
    is_circular_cap_center: bool = False,
    *,
    is_cutout_perimeter: bool = False,
    min_starburst_valence: int = 7,
    min_starburst_tris: int = 4,
    max_cutout_perimeter_valence: int = 7,
) -> bool:
    """Pure-Python classifier identifying radial flat-face starburst/cutout corner poles
    (e.g. KeyMod/M-LOK slot bay corner valence-8..11 fans) while exempting circular cap centers.
    """
    if is_circular_cap_center:
        return False
    val = int(valence)
    nt = int(incident_tris)
    if val >= int(min_starburst_valence) and nt >= int(min_starburst_tris):
        return True
    if is_cutout_perimeter and val > int(max_cutout_perimeter_valence):
        return True
    return False


def classify_shell_rim_alignment(
    rim_normal_tilt_deg: float,
    wall_thickness_ratio: float,
    solidify_mode: str | None = None,
    *,
    has_angled_corners: bool = True,
    max_rim_tilt_deg: float = 6.0,
    max_wall_ratio: float = 1.65,
) -> list[str]:
    """Pure-Python classifier flagging `SIMPLE` Solidify modifiers on angled/open shells,
    skewed hollow-shell end rims (`rim_normal_tilt_deg > max_rim_tilt_deg`), and uneven
    cross-section wall thickness (`wall_thickness_ratio > max_wall_ratio`).
    """
    tags: list[str] = []
    if solidify_mode is not None:
        sm = str(solidify_mode).strip().upper()
        if sm in ("SIMPLE", "EXTRUDE") and has_angled_corners:
            tags.append("simple_solidify")
    if float(rim_normal_tilt_deg) > float(max_rim_tilt_deg):
        tags.append("rim_tilt")
    if float(wall_thickness_ratio) > float(max_wall_ratio):
        tags.append("wall_thickness_ratio")
    return tags


_TIER1_MONOLITHIC_ARCH_TOKENS = (
    "portalhood", "portal_hood", "portal_frame", "storefront", "threshold",
    "vestibule", "door_frame", "doorframe", "door_l", "door_r", "window_frame",
    "skylight", "wall_vent", "louver_vent", "mullion",
)
_TIER1_MONOLITHIC_WEAPON_TOKENS = (
    "receiver", "upperreceiver", "lowerreceiver", "handguard", "stockadapter",
    "stock_adapter", "buffertube", "buffer_tube", "optic_", "buis_", "foregrip",
    "pistolgrip", "pistol_grip", "suppressor", "flashhider", "flash_hider",
)
_TIER1_MONOLITHIC_GENERIC_TOKENS = ("canopy", "chassis", "housing", "enclosure")


def _is_tier1_hard_monolithic_object(ob) -> tuple[bool, str]:
    """Return `(True, reason)` iff `ob` is hard-locked to `"monolithic"` mode (NEVER overridable
    by `vf_assembly_mode='hybrid'`, protecting all architectural frames/walls/doors/windows/vents,
    weapon receivers/handguards/housings/`vf_monolithic_shell`, and continuous-seam parts).
    """
    if ob is None:
        return True, "none"
    if ob.get("vf_arch_role"):
        return True, f"vf_arch_role={ob.get('vf_arch_role')!r}"
    if bool(ob.get("vf_monolithic_frame")):
        return True, "vf_monolithic_frame=True"
    if bool(ob.get("vf_monolithic_shell")):
        return True, "vf_monolithic_shell=True"
    if (
        bool(ob.get("vf_door_leaf"))
        or bool(ob.get("vf_door_frame"))
        or bool(ob.get("vf_door_role"))
        or bool(ob.get("vf_door_id"))
        or bool(ob.get("vf_window_role"))
        or bool(ob.get("vf_window_id"))
        or bool(ob.get("vf_bay_door"))
        or ob.get("vf_bay_door_id") is not None
        or bool(ob.get("vf_bay_role"))
    ):
        return True, "arch_opening_or_door_tag"
    if str(ob.get("vf_continuous_seam_group") or "").strip():
        return True, f"vf_continuous_seam_group={ob.get('vf_continuous_seam_group')!r}"
    if _is_wall_shell_candidate(ob):
        return True, "wall_shell_candidate"

    low = str(getattr(ob, "name", "") or "").lower()
    is_ugc_handle = bool(ob.get("vf_ugc_type")) or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"

    for tok in _TIER1_MONOLITHIC_ARCH_TOKENS:
        if tok in low:
            return True, f"arch_token:{tok}"
    for tok in _TIER1_MONOLITHIC_WEAPON_TOKENS:
        if tok in low:
            return True, f"weapon_token:{tok}"
    if not is_ugc_handle:
        for tok in _TIER1_MONOLITHIC_GENERIC_TOKENS:
            if tok in low:
                return True, f"structural_token:{tok}"
    return False, ""


def resolve_assembly_mode(ob, *, profile: str | None = None) -> str:
    """Single-source-of-truth assembly mode resolver (`"monolithic"` | `"hybrid"`).

    Un-overridable 3-tier precedence:
      1. **Tier 1 (Hard-Locked `"monolithic"`):** ALL architectural roles/frames/walls/doors/windows/
         bay-doors, weapon receivers/handguards/housings/`vf_monolithic_shell`, and
         `vf_continuous_seam_group` meshes ALWAYS resolve to `"monolithic"` even if a caller
         erroneously stamps `vf_assembly_mode="hybrid"`.
      2. **Tier 2 (`"hybrid"`):** Explicit `vf_assembly_mode="hybrid"` OR `vf_ugc_type` OR
         `vf_asset_set=="ugc_handle"` OR `profile=="roblox-ugc"` (unless explicitly set to `"monolithic"`).
      3. **Tier 3 (Safe Default):** Untagged meshes default strictly to `"monolithic"`
         (`cross_island_bvh == 0`, 100% backward-compatible).
    """
    if ob is None:
        return "monolithic"
    is_locked, _reason = _is_tier1_hard_monolithic_object(ob)
    if is_locked:
        return "monolithic"
    explicit = str(ob.get("vf_assembly_mode") or "").strip().lower()
    if explicit == "monolithic":
        return "monolithic"
    if explicit == "hybrid":
        return "hybrid"
    if (
        bool(ob.get("vf_ugc_type"))
        or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        or str(profile or "").strip().lower() == "roblox-ugc"
    ):
        return "hybrid"
    return "monolithic"


def audit_assembly_mode_conflicts(objs, *, profile: str | None = None) -> list[str]:
    """Emit QA warnings when a Tier-1 monolithic architectural/weapon object carries a contradictory
    `vf_assembly_mode='hybrid'` tag (which is strictly ignored by `resolve_assembly_mode`)."""
    warnings: list[str] = []
    for ob in (objs or ()):
        if ob is None or getattr(ob, "type", None) != "MESH":
            continue
        if str(ob.get("vf_assembly_mode") or "").strip().lower() != "hybrid":
            continue
        is_locked, reason = _is_tier1_hard_monolithic_object(ob)
        if is_locked:
            warnings.append(
                f"'{ob.name}': contradictory vf_assembly_mode='hybrid' ignored — object is Tier-1 "
                f"hard-locked 'monolithic' ({reason})"
            )
    return warnings


def classify_intra_mesh_island_seating(
    *,
    is_watertight_outward: bool,
    vol_sub: float,
    vol_host: float,
    min_dim_sub_m: float,
    f_ortho_sub: float,
    r_razor_sub: float,
    genus_sub: int,
    subpart_role_code: int,
    max_penetration_m: float,
    t_stack_local_m: float,
    t_sub_normal_m: float,
    out_components: int,
    buried_area_frac: float,
    max_wedge_gap_m: float,
    max_obj_dim_m: float = 0.35,
    max_wedge_gap_limit_m: float = 0.0008,
    max_direct_host_pen_m: float | None = None,
    max_back_cantilever_gap_m: float = 0.0,
    max_back_cantilever_limit_m: float = 0.0008,
    max_collar_gap_m: float = 0.0,
    max_collar_gap_limit_m: float = 0.0012,
) -> list[str]:
    """Pure-Python 6-gate seating classifier (S1-S6 + S6-B/C anti-floating) distinguishing CLEAN
    intentional hybrid assembly seating (`[]`) from BAD intra-mesh clipping, box-stacking,
    through-wall poke-through, buried junk, flared wedge gaps, or cantilevered floating hardware
    (non-empty list of violation reason tags).

    Gates:
      - S1: Watertight outward closed solids (`bd==0, nm==0, ngons==0, vol>0, 0 folded caps`).
      - S2: Anti-box-stacking role asymmetry (rejects equal-scale stacked planks/boxes even when beveled!).
      - S3: Shallow scale-aware penetration depth `<= min(d_cap, 0.48 * t_stack_local, 0.50 * t_sub_normal)`
            checked against BOTH combined host_stack AND direct primary host (prevents thin intermediate
            layers from masking deep wall stabbing!).
      - S4: Topological exterior-component theorem (`connected_components(V_sub^out) == 1` against
            `host_stack(sub)` — catches ANY through-wall inner-cavity poke-through while allowing
            genus-1 wrap-around keepers and 3-layer `band -> strap -> button` stacks!).
      - S5: Anti-swallowed-junk buried surface fraction (`<= 0.65`).
      - S6: Zero flared wedge air gap (`<= 0.80 mm`), zero cantilevered floating back-face gap
            (`S6-B <= 0.80 mm` across ALL exposed host-facing faces — catches buttons hovering off a
            band behind a narrow strap!), and tight wrap-around collar fit (`S6-C <= 1.20 mm`).
    """
    reasons: list[str] = []

    # S1: Both sub-part & host must be closed outward-normal manifolds
    if not is_watertight_outward:
        reasons.append("S1_not_watertight_outward")

    # S2: Anti-box-stacking & role asymmetry
    v_sub = max(0.0, float(vol_sub))
    v_host = max(1e-12, float(vol_host))
    vol_ratio = v_sub / v_host
    is_sharp_cube = (int(genus_sub) == 0 and float(f_ortho_sub) >= 0.95 and float(r_razor_sub) >= 0.85)
    d_cap = 0.0022 if float(max_obj_dim_m) <= 0.75 else 0.0030
    if is_sharp_cube:
        reasons.append("S2_sharp_box_stacking")
    else:
        small_ratio_ok = (vol_ratio <= 0.45)
        thin_wrap_ok = (
            float(min_dim_sub_m) <= 0.025
            and vol_ratio <= 0.55
            and (
                float(f_ortho_sub) < 0.80
                or int(genus_sub) >= 1
                or (int(subpart_role_code) in (1, 2, 3) and float(max_penetration_m) <= d_cap)
            )
        )
        if not (small_ratio_ok or thin_wrap_ok):
            reasons.append(f"S2_equal_scale_stacking(vol_ratio={vol_ratio:.2f}, f_ortho={float(f_ortho_sub):.2f})")

    # S3: Shallow scale-aware penetration depth against contiguous backed host stack AND direct primary host
    t_stack = max(0.0005, float(t_stack_local_m))
    t_sub_n = max(0.0005, float(t_sub_normal_m))
    eff_pen = max(float(max_penetration_m), float(max_direct_host_pen_m or 0.0))
    eff_pen_limit = min(d_cap, 0.42 * t_stack, 0.50 * t_sub_n)
    if eff_pen > eff_pen_limit + 1e-6:
        reasons.append(
            f"S3_deep_penetration({eff_pen * 1000.0:.2f}mm > {eff_pen_limit * 1000.0:.2f}mm "
            f"[stack={t_stack * 1000.0:.2f}mm, sub={t_sub_n * 1000.0:.2f}mm])"
        )

    # S4: Topological exterior-component theorem (0 cavity poke-through, not 100% swallowed)
    if int(out_components) == 0:
        reasons.append("S4_fully_buried_inside_host")
    elif int(out_components) != 1:
        reasons.append(f"S4_through_wall_poke_through(out_components={int(out_components)} != 1)")

    # S5: Anti-swallowed-junk buried area fraction
    if float(buried_area_frac) > 0.65:
        reasons.append(f"S5_excessive_buried_area({float(buried_area_frac) * 100.0:.0f}% > 65%)")

    # S6-A: Flared wedge air-gap along exposed host-facing seam faces
    if float(max_wedge_gap_m) > float(max_wedge_gap_limit_m):
        reasons.append(
            f"S6_flared_wedge_gap({float(max_wedge_gap_m) * 1000.0:.2f}mm > {float(max_wedge_gap_limit_m) * 1000.0:.2f}mm)"
        )

    # S6-B: Exposed host-facing floating/cantilever back-face gap (e.g. button hovering above band off a narrow strap!)
    if float(max_back_cantilever_gap_m) > float(max_back_cantilever_limit_m):
        reasons.append(
            f"S6_floating_cantilever_back_gap({float(max_back_cantilever_gap_m) * 1000.0:.2f}mm > "
            f"{float(max_back_cantilever_limit_m) * 1000.0:.2f}mm)"
        )

    # S6-C: Loose wrap-around collar/keeper air gap around wrapped strap/host
    if float(max_collar_gap_m) > float(max_collar_gap_limit_m):
        reasons.append(
            f"S6_loose_collar_gap({float(max_collar_gap_m) * 1000.0:.2f}mm > "
            f"{float(max_collar_gap_limit_m) * 1000.0:.2f}mm)"
        )

    return reasons


_NATURE_CLOTH_ORGANIC_SUBSTRS = (
    "foliage", "canopy", "frond", "terrain", "boulder", "creature", "animal",
    "pastry", "character", "human", "fabric", "cloth", "curtain", "awning_fabric",
    "stone_mesh",
)
_NATURE_CLOTH_ORGANIC_EXACT_TOKENS = {
    "leaf", "leaves", "bark", "trunk", "branch", "palm", "bush", "hedge",
    "shrub", "flower", "vine", "grass", "moss", "rock", "fish", "fin",
    "fruit", "bread", "head", "hair", "fur", "feather", "hand", "hands",
}


def _is_exempt_organic_nature_or_cloth(ob) -> bool:
    """Return True for organic nature/foliage/cloth/terrain/creature meshes (exempt from
    rigid intra-mesh clipping and hollow-shell rim audits) WITHOUT exempting solid polymer
    ergonomic hardware such as PistolGrip, Foregrip, or Buttpad."""
    if ob is None:
        return False
    if any(
        getattr(md, "type", "") in ("CLOTH", "SOFT_BODY")
        for md in (getattr(ob, "modifiers", None) or ())
    ):
        return True
    stype = str(ob.get("vf_surface_type") or "").strip().lower()
    if stype == "rigid_hard_surface":
        return False
    if any(
        bool(ob.get(k))
        for k in ("vf_organic", "vf_botanic", "vf_foliage", "vf_terrain", "vf_cloth")
    ):
        return True
    mat_cls = str(ob.get("vf_material_class") or "").strip().lower()
    if mat_cls in ("organic", "fabric", "cloth"):
        return True
    nm = str(getattr(ob, "name", "") or "")
    low = nm.lower()
    if any(tok in low for tok in _NATURE_CLOTH_ORGANIC_SUBSTRS):
        return True
    toks = _split_identifier_tokens(nm)
    return bool(toks & _NATURE_CLOTH_ORGANIC_EXACT_TOKENS)


def _split_identifier_tokens(name: str) -> set[str]:
    """Split CamelCase / snake_case / hyphenated names into lowercase tokens (pure-Python safe)."""
    import re
    if not name:
        return set()
    # Split CamelCase boundaries (e.g. PistolGrip -> Pistol Grip, Handguard -> Handguard)
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(name))
    return {t.lower() for t in re.split(r"[^A-Za-z0-9]+", spaced) if t}


def _is_organic_or_deforming_surface(ob) -> bool:
    """Return True if `ob` is an organic, deforming, or SubD surface requiring strict all-quad flow."""
    if ob is None:
        return False
    if any(
        getattr(md, "type", "") in ("ARMATURE", "SUBSURF", "MULTIRES", "CLOTH", "SOFT_BODY")
        for md in (getattr(ob, "modifiers", None) or ())
    ):
        return True
    stype = str(ob.get("vf_surface_type") or "").strip().lower()
    if stype == "rigid_hard_surface":
        return False
    if stype in ("organic", "deforming", "subd", "soft"):
        return True
    if any(
        bool(ob.get(k))
        for k in ("vf_organic", "vf_botanic", "vf_foliage", "vf_terrain", "vf_cloth", "vf_subd_mesh")
    ):
        return True
    mat_cls = str(ob.get("vf_material_class") or "").strip().lower()
    if mat_cls in ("rubber_pad", "organic", "fabric", "cloth"):
        return True
    nm = str(getattr(ob, "name", "") or "")
    low = nm.lower()
    if any(tok in low for tok in _ORGANIC_SURFACE_SUBSTRS):
        return True
    toks = _split_identifier_tokens(nm)
    return bool(toks & _ORGANIC_SURFACE_EXACT_TOKENS)


def _is_glass_or_neon_or_helper(ob) -> bool:
    if ob is None:
        return True
    nm = str(getattr(ob, "name", "") or "")
    if nm.startswith("VF_") or nm.startswith("Ref_"):
        return True
    sc_role = str(ob.get("sc_role") or "").strip().lower()
    return sc_role in ("glass", "neon") or bool(ob.get("vf_is_bulb"))


def _is_cad_brep_mesh(ob) -> bool:
    """True ONLY for Delaunay B-Rep CAD imports (`vf_cad_brep == True`).
    NEVER skips quad-authored parts stamped with `vf_cad_source == True`!
    """
    return bool(ob is not None and ob.get("vf_cad_brep"))


def _tri_metrics_bm(f) -> tuple[float, float, float, list[float], float]:
    """Return `(min_angle_deg, max_angle_deg, aspect, adj_dihedrals_deg, area)` for a BMesh triangle."""
    area = float(f.calc_area())
    e_lens = [float(e.calc_length()) for e in f.edges]
    max_e = max(e_lens) if e_lens else 0.0
    if max_e <= 1e-12 or area <= 1e-12:
        aspect = 1e9
    else:
        alt = 2.0 * area / max_e
        aspect = max_e / max(alt, 1e-12)
    vs = [v.co for v in f.verts]
    min_ang = 180.0
    max_ang = 0.0
    for idx in range(3):
        a = vs[(idx + 1) % 3] - vs[idx]
        b = vs[(idx + 2) % 3] - vs[idx]
        la, lb = a.length, b.length
        if la > 1e-9 and lb > 1e-9:
            cval = max(-1.0, min(1.0, float(a.dot(b)) / (la * lb)))
            ang = math.degrees(math.acos(cval))
            if ang < min_ang:
                min_ang = ang
            if ang > max_ang:
                max_ang = ang
    adj_dihs = [
        math.degrees(float(e.calc_face_angle(0.0)))
        for e in f.edges
        if len(e.link_faces) == 2
    ]
    return min_ang, max_ang, aspect, adj_dihs, area


def verify_quad_flow(ob, angle_limit_deg=45.0, min_quad_ratio=0.75):
    """Measure clean `Alt+J` quad recovery, SubD readiness, and `UNSUBDIV` safety on `ob`.

    On rigid hard-surface meshes, clean flat-face transition triangles (`min_angle >= 15 deg`,
    `aspect <= 8.0`, planar or `>= 60 deg` crease neighbors) count toward `effective_quad_ratio`;
    organic/deforming/SubD meshes require strict raw `quad_ratio >= min_quad_ratio`.
    """
    import bmesh
    import math
    if ob is None or ob.type != "MESH" or ob.data is None:
        return {"ok": False, "error": "invalid mesh object"}

    is_rigid = not _is_organic_or_deforming_surface(ob)
    tmp = ob.copy()
    tmp.data = ob.data.copy()
    bpy.context.scene.collection.objects.link(tmp)
    try:
        core.ensure_object_mode()
        for o in bpy.context.view_layer.objects:
            o.select_set(False)
        tmp.select_set(True)
        bpy.context.view_layer.objects.active = tmp
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.tris_convert_to_quads(
            face_threshold=math.radians(angle_limit_deg),
            shape_threshold=math.radians(angle_limit_deg),
        )
        bpy.ops.object.mode_set(mode="OBJECT")

        bm = bmesh.new()
        bm.from_mesh(tmp.data)
        bm.normal_update()
        total = len(bm.faces)
        quads = sum(1 for f in bm.faces if len(f.verts) == 4)
        tris = sum(1 for f in bm.faces if len(f.verts) == 3)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        clean_planar_tris = 0
        if is_rigid and tris > 0:
            for f in bm.faces:
                if len(f.verts) != 3:
                    continue
                min_ang, _max_ang, aspect, adj_dihs, _area = _tri_metrics_bm(f)
                if classify_planar_transition_tri(
                    min_ang, aspect, adj_dihs, is_rigid_hard_surface=True
                ):
                    clean_planar_tris += 1
        bm.free()

        sub = tmp.modifiers.new("VF_TestSubD", "SUBSURF")
        sub.levels = 1
        sub.render_levels = 1
        unsub = tmp.modifiers.new("VF_TestUnsub", "DECIMATE")
        unsub.decimate_type = "UNSUBDIV"
        unsub.iterations = 2

        deps = bpy.context.evaluated_depsgraph_get()
        eval_ob = tmp.evaluated_get(deps)
        me_eval = eval_ob.to_mesh()
        eval_polys = len(me_eval.polygons)
        eval_ob.to_mesh_clear()

        ratio = (quads / total) if total else 0.0
        eff_ratio = ((quads + clean_planar_tris) / total) if total else 0.0
        check_ratio = eff_ratio if is_rigid else ratio
        return {
            "ok": check_ratio >= min_quad_ratio and eval_polys > 0,
            "object": ob.name,
            "total_faces": total,
            "quads": quads,
            "tris": tris,
            "clean_planar_tris": clean_planar_tris,
            "ngons": ngons,
            "quad_ratio": round(ratio, 4),
            "effective_quad_ratio": round(eff_ratio, 4),
            "is_rigid_hard_surface": is_rigid,
            "subd_unsubdiv_faces": eval_polys,
        }
    finally:
        me = tmp.data
        bpy.data.objects.remove(tmp, do_unlink=True)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)


def render_quad_flow_proof(objs, out_path, cam_loc=(1.6, -1.8, 1.3), target=(0.0, 0.0, 0.55),
                           res=(1024, 1024)):
    """Render a true quad-topology proof using a `WIREFRAME` modifier (never `ShaderNodeWireframe`)."""
    import math
    from mathutils import Vector
    from . import bake
    overlays = []
    cam_ob = None
    light_ob = None
    try:
        mat_wire = bpy.data.materials.new("VF_QuadProofWire")
        mat_wire.use_nodes = True
        bsdf = mat_wire.node_tree.nodes.get("Principled BSDF")
        if bsdf:
            bsdf.inputs["Base Color"].default_value = (0.04, 0.05, 0.06, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.85

        for src in objs:
            if src is None or src.type != "MESH":
                continue
            ov = src.copy()
            ov.data = src.data.copy()
            bpy.context.scene.collection.objects.link(ov)
            core.ensure_object_mode()
            for o in bpy.context.view_layer.objects:
                o.select_set(False)
            ov.select_set(True)
            bpy.context.view_layer.objects.active = ov
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
            bpy.ops.mesh.tris_convert_to_quads(
                face_threshold=math.radians(45.0),
                shape_threshold=math.radians(45.0),
            )
            bpy.ops.object.mode_set(mode="OBJECT")
            wf = ov.modifiers.new("VF_ProofWire", "WIREFRAME")
            wf.thickness = 0.0022
            wf.offset = 0.0008
            wf.use_replace = False
            ov.data.materials.append(mat_wire)
            wf.material_offset = len(ov.data.materials) - 1
            overlays.append((ov, ov.data))

        cam_data = bpy.data.cameras.new("VF_QuadProofCam")
        cam_ob = bpy.data.objects.new("VF_QuadProofCam", cam_data)
        bpy.context.scene.collection.objects.link(cam_ob)
        cam_ob.location = Vector(cam_loc)
        cam_ob.rotation_euler = (Vector(target) - Vector(cam_loc)).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.camera = cam_ob

        ld = bpy.data.lights.new("VF_QuadProofKey", "SUN")
        ld.energy = 3.0
        light_ob = bpy.data.objects.new("VF_QuadProofKey", ld)
        bpy.context.scene.collection.objects.link(light_ob)
        light_ob.rotation_euler = (0.6, 0.2, 0.7)

        sc = bpy.context.scene
        sc.render.resolution_x, sc.render.resolution_y = res
        sc.cycles.samples = 32
        bake.render_still_safe(sc, out_path)
        return out_path
    finally:
        for ov, me in overlays:
            bpy.data.objects.remove(ov, do_unlink=True)
            if me and me.users == 0:
                bpy.data.meshes.remove(me)
        for o in (cam_ob, light_ob):
            if o is not None:
                bpy.data.objects.remove(o, do_unlink=True)


def audit_grounding_and_clearances(objs, floor_z=0.0, obstacles_xy_r=(), tol=0.003):
    """Audit world `min_z >= floor_z - tol`, floating plinths (`min_z > expected_ground_z + tol`),
    and `2D` clearance from obstacle `(x, y, r)` circles."""
    import bpy
    from mathutils import Vector

    bpy.context.view_layer.update()
    violations = []
    bvh_ground, ground_top_z = _build_site_ground_bvh(objs)
    for o in objs:
        if o is None or o.type != "MESH" or not o.bound_box:
            continue
        corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
        mnz = min(c.z for c in corners)
        mxz = max(c.z for c in corners)
        cx = 0.5 * (min(c.x for c in corners) + max(c.x for c in corners))
        cy = 0.5 * (min(c.y for c in corners) + max(c.y for c in corners))
        if mnz < floor_z - tol:
            violations.append(f"{o.name}: min_z={mnz:.4f} < floor_z={floor_z:.4f}")
        # Floating plinth check (`vf_arch_role == "plinth"` or `*Plinth*`)
        is_plinth = _arch_role(o) == "plinth" or "plinth" in o.name.lower()
        if is_plinth:
            if o.get("vf_ground_z") is not None:
                exp_gz = float(o.get("vf_ground_z"))
            else:
                fb = ground_top_z if ground_top_z is not None else float(floor_z)
                exp_gz = _sample_ground_z_under(bvh_ground, cx, cy, mxz + 0.20, fb)
            if mnz > exp_gz + tol:
                violations.append(
                    f"{o.name}: floating plinth base (min_z={mnz:.4f}m > expected_ground_z={exp_gz:.4f}m "
                    f"+ {tol * 1000.0:.1f}mm; gap={(mnz - exp_gz) * 1000.0:.1f}mm)"
                )
        if obstacles_xy_r:
            rx = 0.5 * (max(c.x for c in corners) - min(c.x for c in corners))
            ry = 0.5 * (max(c.y for c in corners) - min(c.y for c in corners))
            r_obj = min(rx, ry) * 0.45
            for ox, oy, orad in obstacles_xy_r:
                dist = ((cx - ox) ** 2 + (cy - oy) ** 2) ** 0.5
                if dist < (orad + r_obj - tol):
                    violations.append(f"{o.name}: overlaps obstacle ({ox:.2f},{oy:.2f}) dist={dist:.3f}")
    return violations


def audit_lighting_fixtures(objs, ceiling_z=None, tol=0.002):
    """Audit architectural lighting: zero upward ceiling clipping (`max_z <= ceiling_z + tol`) & separate `neon` bulbs."""
    import bpy
    from mathutils import Vector

    bpy.context.view_layer.update()
    violations = []
    meshes = [o for o in objs if o is not None and o.type == "MESH" and o.bound_box]
    light_kw = ("pendant", "chandelier", "downlight", "sconce", "lantern", "lamp", "picture_light")
    neon_bulbs = [
        o for o in meshes
        if str(o.get("sc_role") or "").lower() == "neon" or bool(o.get("vf_is_bulb"))
    ]
    fixtures = [
        o for o in meshes
        if o not in neon_bulbs and any(k in o.name.lower() for k in light_kw)
    ]

    if fixtures and not neon_bulbs:
        violations.append(
            f"Found {len(fixtures)} light fixture housing(s) ({fixtures[0].name}...) with 0 separate sc_role='neon' bulb objects"
        )

    if ceiling_z is not None:
        cz = float(ceiling_z)
        ceiling_kw = ("pendant", "chandelier", "downlight", "soffit")
        for o in fixtures + neon_bulbs:
            low = o.name.lower()
            if not any(k in low for k in ceiling_kw):
                continue
            corners = [o.matrix_world @ Vector(c) for c in o.bound_box]
            mxz = max(c.z for c in corners)
            if mxz > cz + tol:
                violations.append(f"{o.name}: clips upward through ceiling (max_z={mxz:.4f} > ceiling_z={cz:.4f})")
    return violations


# ---------------------------------------------------------------------------
# Universal Architectural Integrity & Detail-Consistency Audits (v1.3)
# ---------------------------------------------------------------------------

def _world_bmesh(ob: bpy.types.Object, dg=None, evaluated: bool = True) -> bmesh.types.BMesh:
    """Create a world-space BMesh for `ob` (caller must call `.free()`)."""
    bm = bmesh.new()
    if evaluated:
        try:
            if dg is None:
                dg = bpy.context.evaluated_depsgraph_get()
            bm.from_object(ob, dg)
        except (RuntimeError, ValueError):
            bm.from_mesh(ob.data)
    else:
        bm.from_mesh(ob.data)
    bm.transform(ob.matrix_world)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()
    return bm


def _connected_islands_data(bm: bmesh.types.BMesh):
    """Return `(vert_island, islands)` where each island has verts, faces, lo, hi, dims, center."""
    from mathutils import Vector

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    n_v = len(bm.verts)
    if n_v == 0:
        return [], []
    parent = list(range(n_v))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for e in bm.edges:
        a = find(e.verts[0].index)
        b = find(e.verts[1].index)
        if a != b:
            parent[a] = b

    roots = [find(i) for i in range(n_v)]
    remap = {r: idx for idx, r in enumerate(dict.fromkeys(roots))}
    vert_isl = [remap[r] for r in roots]
    n_isl = len(remap)

    isl_verts: list[list[int]] = [[] for _ in range(n_isl)]
    isl_faces: list[list[int]] = [[] for _ in range(n_isl)]
    for vi, gi in enumerate(vert_isl):
        isl_verts[gi].append(vi)
    for fi, f in enumerate(bm.faces):
        if f.verts:
            isl_faces[vert_isl[f.verts[0].index]].append(fi)

    islands = []
    for gi in range(n_isl):
        vs = isl_verts[gi]
        if not vs:
            continue
        xs = [bm.verts[i].co.x for i in vs]
        ys = [bm.verts[i].co.y for i in vs]
        zs = [bm.verts[i].co.z for i in vs]
        lo = Vector((min(xs), min(ys), min(zs)))
        hi = Vector((max(xs), max(ys), max(zs)))
        islands.append(
            {
                "id": gi,
                "verts": vs,
                "faces": isl_faces[gi],
                "lo": lo,
                "hi": hi,
                "dims": hi - lo,
                "center": (lo + hi) * 0.5,
            }
        )
    return vert_isl, islands


def _bvh_from_island(bm: bmesh.types.BMesh, face_indices: list[int]) -> BVHTree | None:
    """Build a world-space BVHTree from a subset of faces of `bm`."""
    if not face_indices:
        return None
    v_map: dict[int, int] = {}
    verts = []
    tris = []
    for fi in face_indices:
        f = bm.faces[fi]
        if len(f.verts) < 3:
            continue
        f_idx = []
        for v in f.verts:
            vi = v.index
            mapped = v_map.get(vi)
            if mapped is None:
                mapped = len(verts)
                v_map[vi] = mapped
                verts.append(v.co.copy())
            f_idx.append(mapped)
        for k in range(1, len(f_idx) - 1):
            tris.append((f_idx[0], f_idx[k], f_idx[k + 1]))
    if not tris:
        return None
    return BVHTree.FromPolygons(verts, tris, epsilon=0.0)


def _aabb_overlap(lo_a, hi_a, lo_b, hi_b, margin: float = 0.0) -> bool:
    return (
        lo_a.x - margin <= hi_b.x
        and hi_a.x + margin >= lo_b.x
        and lo_a.y - margin <= hi_b.y
        and hi_a.y + margin >= lo_b.y
        and lo_a.z - margin <= hi_b.z
        and hi_a.z + margin >= lo_b.z
    )


def _is_wall_shell_candidate(ob: bpy.types.Object) -> bool:
    """Return True if `ob` represents an exterior/structural architectural wall shell."""
    cls = str(ob.get("vf_detail_class") or "").lower()
    if cls == "arch_shell":
        return True
    if cls and cls != "arch_shell":
        return False
    low = ob.name.lower()
    excl = (
        "glaz", "window", "door", "breeze", "wheel", "brake", "display",
        "canopy", "marquee", "hvac", "lighting", "neon", "bulb", "palm",
        "botanical", "hedge", "street", "road", "sidewalk", "bollard",
        "chair", "table", "stool", "banquette", "lift", "chest", "rack",
        "workbench", "counter", "bar", "pedestal", "umbrella", "sign",
    )
    if any(k in low for k in excl):
        return False
    return any(k in low for k in ("shell", "wall", "facade", "masonry", "building", "interior_arch", "partition"))


def _is_exterior_wall_candidate(ob: bpy.types.Object) -> bool:
    low = ob.name.lower()
    if "interior" in low:
        return False
    return _is_wall_shell_candidate(ob)


def _principal_xy_axes(pts):
    """Return `(u_dir, n_dir)` horizontal orthonormal unit vectors along widest & thinnest XY spread."""
    import numpy as np
    from mathutils import Vector

    arr = np.array([(p.x, p.y) for p in pts], dtype=np.float64)
    if len(arr) < 2:
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))
    centered = arr - arr.mean(axis=0)
    cov = centered.T @ centered / max(len(arr), 1)
    eigvals, eigvecs = np.linalg.eigh(cov)
    major = eigvecs[:, int(np.argmax(eigvals))]
    u_dir = Vector((float(major[0]), float(major[1]), 0.0))
    if u_dir.length < 1e-8:
        u_dir = Vector((1.0, 0.0, 0.0))
    else:
        u_dir.normalize()
    n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
    return u_dir, n_dir


def _parse_vec3_prop(raw):
    """Parse a Blender custom property storing a 3D vector (JSON string, list/tuple, or IDPropertyArray)."""
    import json
    from mathutils import Vector

    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
        except Exception:
            return None
    else:
        try:
            val = list(raw)
        except Exception:
            return None
    if isinstance(val, (list, tuple)) and len(val) >= 3:
        try:
            return Vector((float(val[0]), float(val[1]), float(val[2])))
        except Exception:
            return None
    return None


def _parse_points_prop(raw) -> list:
    """Parse a JSON list (or sequence) of `[x, y, z]` world points."""
    import json
    from mathutils import Vector

    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
        except Exception:
            return []
    else:
        val = raw
    out = []
    if isinstance(val, (list, tuple)):
        for pt in val:
            if isinstance(pt, (list, tuple)) and len(pt) >= 3:
                try:
                    out.append(Vector((float(pt[0]), float(pt[1]), float(pt[2]))))
                except Exception:
                    continue
    return out


def _parse_points_2d_prop(raw) -> list:
    """Parse a JSON list (or sequence) of `[x, y]` or `[x, y, z]` points into 2D `(x, y)` tuples."""
    import json

    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
        except Exception:
            return []
    else:
        val = raw
    out = []
    if isinstance(val, (list, tuple)):
        for pt in val:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                try:
                    out.append((float(pt[0]), float(pt[1])))
                except Exception:
                    continue
    return out


def _is_glass_material(mat) -> bool:
    """Return True if Blender material `mat` represents architectural glass/glazing."""
    if mat is None:
        return False
    low = mat.name.lower()
    if any(ex in low for ex in ("frame", "mullion", "anodiz", "metal", "alum", "steel", "stucco", "concrete", "wood")):
        return False
    if "glass" in low or "glazing" in low:
        return True
    if mat.use_nodes and mat.node_tree is not None:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                tr = node.inputs.get("Transmission Weight") or node.inputs.get("Transmission")
                if tr is not None and not tr.is_linked and float(tr.default_value) > 0.30:
                    return True
                al = node.inputs.get("Alpha")
                if al is not None and not al.is_linked and float(al.default_value) < 0.75:
                    return True
    return False


def _is_glass_face(ob: bpy.types.Object, f) -> bool:
    if str(ob.get("sc_role") or "").strip().lower() == "glass":
        return True
    mi = f.material_index
    if 0 <= mi < len(ob.material_slots):
        return _is_glass_material(ob.material_slots[mi].material)
    return False


def _is_glass_island(ob: bpy.types.Object, bm: bmesh.types.BMesh, isl: dict) -> bool:
    if str(ob.get("sc_role") or "").strip().lower() == "glass":
        return True
    faces = isl.get("faces") or []
    if not faces:
        return False
    n_glass = sum(1 for fi in faces if _is_glass_face(ob, bm.faces[fi]))
    return (n_glass / len(faces)) >= 0.50


def _arch_role(ob: bpy.types.Object) -> str:
    return str(ob.get("vf_arch_role") or "").strip().lower()


def _dist_point_to_segment(p, a, b) -> float:
    ab = b - a
    l2 = ab.length_squared
    if l2 < 1e-12:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / l2))
    proj = a + ab * t
    return (p - proj).length


def _dist_point_to_polyline(p, pts: list) -> float:
    if not pts:
        return 0.0
    if len(pts) == 1:
        return (p - pts[0]).length
    best = math.inf
    for i in range(len(pts) - 1):
        d = _dist_point_to_segment(p, pts[i], pts[i + 1])
        if d < best:
            best = d
    return best


def _build_site_ground_bvh(all_objs, dg=None):
    """Build world BVHTree for site ground / sidewalk objects (returns `(bvh, top_z)` or `(None, None)`)."""
    from mathutils import Vector

    if dg is None:
        dg = bpy.context.evaluated_depsgraph_get()
    verts = []
    tris = []
    top_zs = []
    for ob in (all_objs or ()):
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        low = ob.name.lower()
        cls = str(ob.get("vf_detail_class") or "").lower()
        is_ground = (
            cls == "site_ground"
            or any(k in low for k in ("sidewalk", "apron", "road", "pavement", "ground_slab", "plaza"))
        )
        if not is_ground:
            continue
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            base = len(verts)
            verts.extend(v.co.copy() for v in bm.verts)
            for f in bm.faces:
                if len(f.verts) >= 3:
                    if f.normal.z > 0.85:
                        top_zs.append(f.calc_center_median().z)
                    v0 = base + f.verts[0].index
                    for k in range(1, len(f.verts) - 1):
                        tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
        finally:
            bm.free()
    if not tris:
        return None, None
    return BVHTree.FromPolygons(verts, tris, epsilon=0.0), (max(top_zs) if top_zs else None)


def _sample_ground_z_under(bvh_ground, x: float, y: float, z_from: float, fallback_z: float) -> float:
    from mathutils import Vector

    if bvh_ground is None:
        return fallback_z
    loc, hit_n, _, _ = bvh_ground.ray_cast(Vector((x, y, z_from)), Vector((0.0, 0.0, -1.0)), 4.0)
    if loc is not None and (hit_n is None or hit_n.z > 0.5):
        return float(loc.z)
    return fallback_z


def audit_door_openings(objs, wall_objs=None, tol: float = 0.006) -> list[str]:
    """Audit hinged door assemblies & wall openings (front, side, AND rear):
    1. 3D Opening-Frame-Leaf alignment:
       - Frame center vs `vf_opening_center` metadata AND actual wall shell cutout void (probed at
         exterior, mid-wall, AND interior depth slices to catch both offsets and diagonal jamb skews)
         must agree within `<= 6 mm` horizontally and vertically.
       - Frame outer width must cover `>= 100%` of the wall cutout width (0 exposed bare stucco gaps).
       - Wall shell must not protrude inside the clear door jamb opening.
       - Door leaf clear gap to inner frame jamb must be `<= 10 mm` per side (`<= 6 mm` center gap for double doors).
    2. Raycasts through every tagged/separate door leaf verifying clear interior passage through walls
       (catches 'backdoors that go nowhere' pasted onto unbroken solid walls).
    3. Verifies hinge-edge Object Origin on usable door leaves.
    4. Also catches legacy unseparated door slabs pasted onto solid walls inside `wall_objs` and
       merged double-door stiles with `> tol` see-through center gaps inside glazing meshes.
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    door_excl = (
        "baydoor", "bay_door", "garage", "frame", "jamb", "trim", "track", "opener",
        "motor", "handle", "knob", "threshold", "stoop", "hood", "canopy", "mat",
        "sign", "light", "bulb", "glazing", "glass", "curtain", "mechanics",
    )

    door_objs: list[bpy.types.Object] = []
    frame_objs: list[bpy.types.Object] = []
    for ob in meshes:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        low = ob.name.lower()
        if (
            d_role == "leaf_glass"
            or bool(ob.get("vf_door_leaf_glass"))
            or str(ob.get("sc_role") or "").strip().lower() == "glass"
        ):
            continue
        if d_role == "frame" or bool(ob.get("vf_door_frame")) or (
            "door" in low and "frame" in low and not any(k in low for k in ("baydoor", "bay_door", "garage"))
        ):
            frame_objs.append(ob)
            continue
        if d_role == "leaf" or bool(ob.get("vf_door_leaf")):
            door_objs.append(ob)
            continue
        if "door" in low and not any(k in low for k in door_excl):
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
            dx = max(c.x for c in corners) - min(c.x for c in corners)
            dy = max(c.y for c in corners) - min(c.y for c in corners)
            dz = max(c.z for c in corners) - min(c.z for c in corners)
            if 1.50 <= dz <= 3.20 and 0.45 <= max(dx, dy) <= 1.80 and min(dx, dy) <= 0.35:
                door_objs.append(ob)

    door_and_frame_set = set(door_objs) | set(frame_objs)
    if wall_objs is not None:
        wall_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in door_and_frame_set]
    else:
        wall_cands = [o for o in meshes if o not in door_and_frame_set and _is_wall_shell_candidate(o)]

    # Build combined world-space wall BVH (for door passage & 3-depth cutout raycasts)
    w_verts: list[Vector] = []
    w_tris: list[tuple[int, int, int]] = []
    w_tri_owner: list[str] = []
    wall_bms: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict]]] = {}

    for wob in wall_cands:
        bm = _world_bmesh(wob, dg=dg, evaluated=True)
        _, isls = _connected_islands_data(bm)
        wall_bms[wob] = (bm, isls)
        base = len(w_verts)
        w_verts.extend(v.co.copy() for v in bm.verts)
        for f in bm.faces:
            if len(f.verts) >= 3:
                v0 = base + f.verts[0].index
                for k in range(1, len(f.verts) - 1):
                    w_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                    w_tri_owner.append(wob.name)

    wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0) if w_tris else None

    # ---- 1. Audit tagged / separate door leaf objects ----
    leaf_records = []
    try:
        for ob in door_objs:
            bm_d = _world_bmesh(ob, dg=dg, evaluated=True)
            try:
                pts = [v.co.copy() for v in bm_d.verts]
            finally:
                bm_d.free()
            if len(pts) < 4:
                continue

            u_meta = _parse_vec3_prop(ob.get("vf_opening_u_axis"))
            n_meta = _parse_vec3_prop(ob.get("vf_opening_normal"))
            if u_meta is not None and u_meta.length > 0.5:
                u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                if n_meta is not None and n_meta.length > 0.5:
                    n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                else:
                    n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
            else:
                u_dir, n_dir = _principal_xy_axes(pts)
            us = [p.dot(u_dir) for p in pts]
            ds = [p.dot(n_dir) for p in pts]
            zs = [p.z for p in pts]
            u0, u1 = min(us), max(us)
            d0, d1 = min(ds), max(ds)
            z0, z1 = min(zs), max(zs)
            w = u1 - u0
            t = d1 - d0
            h = z1 - z0
            center = u_dir * (0.5 * (u0 + u1)) + n_dir * (0.5 * (d0 + d1)) + Vector((0.0, 0.0, 0.5 * (z0 + z1)))

            # (a) Hinge-edge origin verification
            orig = ob.matrix_world.translation
            u_orig = orig.dot(u_dir)
            d_orig = orig.dot(n_dir)
            edge_dist = min(abs(u_orig - u0), abs(u_orig - u1))
            plane_dist = abs(d_orig - 0.5 * (d0 + d1))
            z_ok = (z0 - 0.15) <= orig.z <= (z1 + 0.15)
            if edge_dist > max(0.08, 0.15 * w) or plane_dist > max(0.12, t + 0.06) or not z_ok:
                violations.append(
                    f"{ob.name}: usable door leaf origin is not at vertical hinge edge "
                    f"(edge_offset={edge_dist:.3f}m, plane_offset={plane_dist:.3f}m, "
                    f"origin={[round(c, 3) for c in orig]})"
                )

            # (b) Clear through-wall passage raycast (3x2 interior probe grid)
            if wall_bvh is not None and w > 0.2 and h > 0.5:
                blocked = 0
                blocking_wall = ""
                probe_total = 0
                for uf in (-0.25, 0.0, 0.25):
                    for zf in (0.35, 0.65):
                        probe_total += 1
                        p_mid = (
                            u_dir * (0.5 * (u0 + u1) + uf * w)
                            + n_dir * (0.5 * (d0 + d1))
                            + Vector((0.0, 0.0, z0 + zf * h))
                        )
                        ray_start = p_mid - n_dir * 0.65
                        rem = 1.30
                        hit_solid = False
                        cur = ray_start.copy()
                        for _ in range(8):
                            loc, hit_n, ti, dist = wall_bvh.ray_cast(cur, n_dir, rem)
                            if loc is None or ti is None:
                                break
                            if hit_n is not None and abs(hit_n.dot(n_dir)) > 0.65:
                                hit_solid = True
                                blocking_wall = w_tri_owner[ti]
                                break
                            step = dist + 1e-4
                            rem -= step
                            if rem <= 1e-4:
                                break
                            cur = loc + n_dir * 1e-4
                        if hit_solid:
                            blocked += 1
                if blocked >= max(3, probe_total // 2):
                    violations.append(
                        f"{ob.name}: solid wall '{blocking_wall}' blocks door passage "
                        f"('backdoor that goes nowhere' — {blocked}/{probe_total} center rays hit wall within +-0.65m)"
                    )

            leaf_records.append(
                {
                    "ob": ob,
                    "pts": pts,
                    "center": center,
                    "u_dir": u_dir,
                    "n_dir": n_dir,
                    "u0": u0,
                    "u1": u1,
                    "d0": d0,
                    "d1": d1,
                    "z0": z0,
                    "z1": z1,
                    "h": h,
                    "lo": Vector((min(p.x for p in pts), min(p.y for p in pts), z0)),
                    "hi": Vector((max(p.x for p in pts), max(p.y for p in pts), z1)),
                }
            )

        # (c) Double-door center meeting gap check (`<= tol`, default 6 mm)
        double_tol = min(float(tol), 0.006)
        for i in range(len(leaf_records)):
            ri = leaf_records[i]
            for j in range(i + 1, len(leaf_records)):
                rj = leaf_records[j]
                if abs(ri["n_dir"].dot(rj["n_dir"])) < 0.95:
                    continue
                if abs((rj["center"] - ri["center"]).dot(ri["n_dir"])) > 0.15:
                    continue
                z_ov = min(ri["z1"], rj["z1"]) - max(ri["z0"], rj["z0"])
                if z_ov < 0.70 * min(ri["h"], rj["h"]):
                    continue
                u_ref = ri["u_dir"]
                ua0 = min(p.dot(u_ref) for p in ri["pts"])
                ua1 = max(p.dot(u_ref) for p in ri["pts"])
                ub0 = min(p.dot(u_ref) for p in rj["pts"])
                ub1 = max(p.dot(u_ref) for p in rj["pts"])
                gap = max(ub0 - ua1, ua0 - ub1)
                if double_tol < gap < 0.25:
                    violations.append(
                        f"{ri['ob'].name} <-> {rj['ob'].name}: double-door center meeting gap is "
                        f"{gap * 1000.0:.1f} mm (> {double_tol * 1000.0:.1f} mm max)"
                    )

        # (d) 3D Door-Opening-Frame-Leaf Alignment Audit (ALL hinged doors: front, side, AND rear!)
        def _door_key(ob: bpy.types.Object) -> str:
            for k in ("vf_door_id", "vf_opening_id", "vf_opening_name"):
                v = str(ob.get(k) or "").strip()
                if v:
                    return v
            n = ob.name
            for suf in ("_Frame", "_Leaf_L", "_Leaf_R", "_Leaf"):
                if n.endswith(suf):
                    return n[:-len(suf)]
            return n

        frame_records: list[dict] = []
        for fob in frame_objs:
            bm_f = _world_bmesh(fob, dg=dg, evaluated=True)
            try:
                f_pts = [v.co.copy() for v in bm_f.verts]
                bvh_f = BVHTree.FromBMesh(bm_f) if len(bm_f.faces) > 0 else None
            finally:
                bm_f.free()
            if len(f_pts) < 8:
                continue

            fkey = _door_key(fob)
            f_lo = Vector((min(p.x for p in f_pts), min(p.y for p in f_pts), min(p.z for p in f_pts)))
            f_hi = Vector((max(p.x for p in f_pts), max(p.y for p in f_pts), max(p.z for p in f_pts)))

            matched_leaves = [
                lr for lr in leaf_records
                if _door_key(lr["ob"]) == fkey
                or _aabb_overlap(f_lo, f_hi, lr["lo"], lr["hi"], margin=0.25)
            ]

            u_meta = _parse_vec3_prop(fob.get("vf_opening_u_axis"))
            n_meta = _parse_vec3_prop(fob.get("vf_opening_normal"))
            if u_meta is None and matched_leaves:
                u_meta = _parse_vec3_prop(matched_leaves[0]["ob"].get("vf_opening_u_axis"))
                n_meta = _parse_vec3_prop(matched_leaves[0]["ob"].get("vf_opening_normal"))

            if u_meta is not None and u_meta.length > 0.5:
                u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                if n_meta is not None and n_meta.length > 0.5:
                    n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                else:
                    n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
            elif matched_leaves:
                u_dir = matched_leaves[0]["u_dir"]
                n_dir = matched_leaves[0]["n_dir"]
            else:
                u_dir, n_dir = _principal_xy_axes(f_pts)

            fus = [p.dot(u_dir) for p in f_pts]
            fns = [p.dot(n_dir) for p in f_pts]
            fzs = [p.z for p in f_pts]
            fu0, fu1 = min(fus), max(fus)
            fn0, fn1 = min(fns), max(fns)
            fz0, fz1 = min(fzs), max(fzs)
            fw = fu1 - fu0
            fd = fn1 - fn0
            fh = fz1 - fz0
            fu_c = 0.5 * (fu0 + fu1)
            fn_c = 0.5 * (fn0 + fn1)
            fz_c = 0.5 * (fz0 + fz1)
            frame_records.append(
                {
                    "ob": fob,
                    "u_dir": u_dir,
                    "n_dir": n_dir,
                    "fu0": fu0,
                    "fu1": fu1,
                    "fn0": fn0,
                    "fn1": fn1,
                    "fz0": fz0,
                    "fz1": fz1,
                }
            )

            # Inner clear jamb span via exact horizontal BVH raycasts on `frame_ob` at the leaf's depth plane!
            # Works on all frame meshes even when vertical jambs have no mid-height loop cuts.
            probe_d = (
                0.5 * (min(lr["d0"] for lr in matched_leaves) + max(lr["d1"] for lr in matched_leaves))
                if matched_leaves
                else fn_c
            )
            inner_u0 = None
            inner_u1 = None
            inner_z1 = None
            if bvh_f is not None:
                l_hits = []
                r_hits = []
                t_hits = []
                for zf in (0.35, 0.50, 0.65):
                    for d_try in (probe_d, fn_c):
                        org_f = u_dir * fu_c + n_dir * d_try + Vector((0.0, 0.0, fz0 + zf * fh))
                        loc_l, _, _, _ = bvh_f.ray_cast(org_f, -u_dir, fw)
                        loc_r, _, _, _ = bvh_f.ray_cast(org_f, u_dir, fw)
                        if loc_l is not None:
                            l_hits.append(loc_l.dot(u_dir))
                        if loc_r is not None:
                            r_hits.append(loc_r.dot(u_dir))
                if l_hits:
                    inner_u0 = max(l_hits)
                if r_hits:
                    inner_u1 = min(r_hits)
                for d_try in (probe_d, fn_c):
                    org_t = u_dir * fu_c + n_dir * d_try + Vector((0.0, 0.0, fz_c))
                    loc_t, _, _, _ = bvh_f.ray_cast(org_t, Vector((0.0, 0.0, 1.0)), fh)
                    if loc_t is not None:
                        t_hits.append(loc_t.z)
                if t_hits:
                    inner_z1 = min(t_hits)
            if inner_u0 is None or inner_u1 is None:
                mid_f_pts = [p for p in f_pts if (fz0 + 0.25 * fh) <= p.z <= (fz0 + 0.75 * fh)]
                left_jamb_us = [p.dot(u_dir) for p in mid_f_pts if p.dot(u_dir) < fu_c]
                right_jamb_us = [p.dot(u_dir) for p in mid_f_pts if p.dot(u_dir) > fu_c]
                inner_u0 = max(left_jamb_us) if left_jamb_us else fu0 + 0.05
                inner_u1 = min(right_jamb_us) if right_jamb_us else fu1 - 0.05

            # (d1) Check tagged OpeningRecord metadata if present
            oc_vec = _parse_vec3_prop(fob.get("vf_opening_center"))
            if oc_vec is None and matched_leaves:
                oc_vec = _parse_vec3_prop(matched_leaves[0]["ob"].get("vf_opening_center"))
            ow_raw = fob.get("vf_opening_width")
            if ow_raw is None and matched_leaves:
                ow_raw = matched_leaves[0]["ob"].get("vf_opening_width")
            oh_raw = fob.get("vf_opening_height")
            if oh_raw is None and matched_leaves:
                oh_raw = matched_leaves[0]["ob"].get("vf_opening_height")

            if oc_vec is not None:
                oc_u = oc_vec.dot(u_dir)
                du_meta = abs(fu_c - oc_u)
                if du_meta > 0.006:
                    violations.append(
                        f"{fob.name}: frame horizontal center offset from vf_opening_center by "
                        f"{du_meta * 1000.0:.1f} mm (> 6.0 mm max)"
                    )
                if oh_raw is not None:
                    # Expected opening vertical center vs frame vertical center
                    # (allow casing overhang at top only up to 45mm when checking center vs opening)
                    oh_f = float(oh_raw)
                    exp_z0 = oc_vec.z - 0.5 * oh_f
                    exp_z1 = oc_vec.z + 0.5 * oh_f
                    if fz0 > exp_z0 + 0.006:
                        violations.append(
                            f"{fob.name}: frame sill lifted {(fz0 - exp_z0) * 1000.0:.1f} mm above opening sill (> 6.0 mm max)"
                        )
                    if fz1 < exp_z1 - 0.002:
                        violations.append(
                            f"{fob.name}: frame header leaves {(exp_z1 - fz1) * 1000.0:.1f} mm exposed gap below opening top"
                        )
                else:
                    dz_meta = abs(fz_c - oc_vec.z)
                    if dz_meta > 0.060:
                        violations.append(
                            f"{fob.name}: frame vertical center offset from vf_opening_center by "
                            f"{dz_meta * 1000.0:.1f} mm"
                        )
            if ow_raw is not None:
                ow_f = float(ow_raw)
                if fw < ow_f - 0.001:
                    violations.append(
                        f"{fob.name}: frame outer width ({fw:.4f}m) < wall opening width ({ow_f:.4f}m) — "
                        f"leaves {(ow_f - fw) * 1000.0:.1f} mm exposed bare wall cutout gap"
                    )

            # (d2) Check ACTUAL wall cutout void via 3-depth-slice raycast (exterior, center, interior!)
            # Catches offset frames, undersized frames, AND diagonally skewed wall cutouts (screenshots #1,#4,#5,#6)!
            if wall_bvh is not None and fw > 0.40 and fh > 1.20:
                wt_raw = fob.get("vf_wall_thickness")
                if wt_raw is not None and float(wt_raw) > 0.05:
                    wt_half = 0.5 * float(wt_raw)
                    d_slices = [
                        ("face_neg", fn_c - max(wt_half - 0.025, 0.02)),
                        ("mid_wall", fn_c),
                        ("face_pos", fn_c + max(wt_half - 0.025, 0.02)),
                    ]
                else:
                    half_d = max(0.02, 0.5 * fd - 0.035)
                    d_slices = [
                        ("face_neg", fn_c - half_d),
                        ("mid_wall", fn_c),
                        ("face_pos", fn_c + half_d),
                    ]

                slice_cutouts: list[tuple[str, float, float]] = []
                max_center_err = 0.0
                worst_center_info = None
                max_exposed_gap = 0.0
                worst_exposed_info = None
                max_wall_intrusion = 0.0
                worst_intrusion_info = None

                probe_z = fz0 + 0.50 * fh
                max_ray = max(fw * 1.5, 2.2)

                def _cast_jamb(origin_pt, direction_vec):
                    cur = origin_pt.copy()
                    rem = max_ray
                    for _ in range(6):
                        loc, hit_n, ti, dist = wall_bvh.ray_cast(cur, direction_vec, rem)
                        if loc is None or ti is None:
                            return None
                        # Ignore horizontal floor/ceiling hits; keep vertical jamb hits
                        if hit_n is not None and abs(hit_n.z) < 0.45:
                            return loc.dot(u_dir)
                        step = dist + 1e-4
                        rem -= step
                        if rem <= 1e-4:
                            break
                        cur = loc + direction_vec * 1e-4
                    return None

                for sl_lbl, d_val in d_slices:
                    p_org = u_dir * fu_c + n_dir * d_val + Vector((0.0, 0.0, probe_z))
                    cu0 = _cast_jamb(p_org, -u_dir)
                    cu1 = _cast_jamb(p_org, u_dir)
                    if cu0 is None or cu1 is None:
                        continue
                    cw = cu1 - cu0
                    # Validate this is an actual wall cutout around this door (not a distant perpendicular room wall)
                    if not (0.55 * fw <= cw <= fw + 0.65):
                        continue
                    slice_cutouts.append((sl_lbl, cu0, cu1))
                    cut_uc = 0.5 * (cu0 + cu1)
                    c_err = abs(fu_c - cut_uc)
                    if c_err > max_center_err:
                        max_center_err = c_err
                        worst_center_info = (sl_lbl, cu0, cu1, cut_uc)
                    exp_gap = max(fu0 - cu0, cu1 - fu1)
                    if exp_gap > max_exposed_gap:
                        max_exposed_gap = exp_gap
                        worst_exposed_info = (sl_lbl, cu0, cu1)
                    intr = max(cu0 - inner_u0, inner_u1 - cu1)
                    if intr > max_wall_intrusion:
                        max_wall_intrusion = intr
                        worst_intrusion_info = (sl_lbl, cu0, cu1)

                if worst_center_info is not None and max_center_err > 0.006:
                    sl_lbl, cu0, cu1, cut_uc = worst_center_info
                    violations.append(
                        f"{fob.name}: door frame misaligned from wall cutout center by "
                        f"{max_center_err * 1000.0:.1f} mm at {sl_lbl} (> 6.0 mm max; "
                        f"frame_u=[{fu0:.3f},{fu1:.3f}] vs cutout=[{cu0:.3f},{cu1:.3f}])"
                    )
                if worst_exposed_info is not None and max_exposed_gap > 0.002:
                    sl_lbl, cu0, cu1 = worst_exposed_info
                    violations.append(
                        f"{fob.name}: exposed bare wall cutout gap beside door frame "
                        f"({max_exposed_gap * 1000.0:.1f} mm uncovered at {sl_lbl}; "
                        f"frame_u=[{fu0:.3f},{fu1:.3f}] must cover >= 100% of cutout [{cu0:.3f},{cu1:.3f}])"
                    )
                if worst_intrusion_info is not None and max_wall_intrusion > 0.008:
                    sl_lbl, cu0, cu1 = worst_intrusion_info
                    violations.append(
                        f"{fob.name}: solid wall shell intrudes {max_wall_intrusion * 1000.0:.1f} mm inside "
                        f"door jamb opening at {sl_lbl} (inner_jamb=[{inner_u0:.3f},{inner_u1:.3f}] vs cutout=[{cu0:.3f},{cu1:.3f}])"
                    )
                if len(slice_cutouts) >= 2:
                    skew_l = max(c[1] for c in slice_cutouts) - min(c[1] for c in slice_cutouts)
                    skew_r = max(c[2] for c in slice_cutouts) - min(c[2] for c in slice_cutouts)
                    skew = max(skew_l, skew_r)
                    if skew > 0.008:
                        violations.append(
                            f"{fob.name}: diagonally skewed wall cutout jambs across wall thickness "
                            f"(exterior vs interior offset={skew * 1000.0:.1f} mm > 8.0 mm max)"
                        )

            # (d3) Door Leaf clear gap to inner frame jamb (`<= 10 mm` per side!)
            if matched_leaves and inner_u1 > inner_u0 + 0.30:
                leaf_us_all = [p.dot(u_dir) for lr in matched_leaves for p in lr["pts"]]
                lu0, lu1 = min(leaf_us_all), max(leaf_us_all)
                gap_l = lu0 - inner_u0
                gap_r = inner_u1 - lu1
                max_jamb_gap = max(gap_l, gap_r)
                if max_jamb_gap > 0.010:
                    side_lbl = "left" if gap_l >= gap_r else "right"
                    violations.append(
                        f"{fob.name}: wide gap ({max_jamb_gap * 1000.0:.1f} mm > 10.0 mm max) between "
                        f"door leaf and {side_lbl} inner frame jamb "
                        f"(leaf_u=[{lu0:.3f},{lu1:.3f}] vs inner_jamb=[{inner_u0:.3f},{inner_u1:.3f}])"
                    )
                # Also verify top gap to inner header (`<= 14 mm`)
                if inner_z1 is None:
                    header_pts = [p.z for p in f_pts if p.z > fz1 - 0.14 and (inner_u0 + 0.05) <= p.dot(u_dir) <= (inner_u1 - 0.05)]
                    inner_z1 = min(header_pts) if header_pts else None
                if inner_z1 is not None:
                    leaf_z1 = max(lr["z1"] for lr in matched_leaves)
                    gap_top = inner_z1 - leaf_z1
                    if gap_top > 0.014:
                        violations.append(
                            f"{fob.name}: wide gap ({gap_top * 1000.0:.1f} mm > 14.0 mm max) between "
                            f"door leaf top and frame header"
                        )

        # ---- 2. Legacy merged door slabs pasted onto unbroken solid walls inside `wall_cands` ----
        # Collect large solid wall slab islands across wall_cands for backing checks
        big_wall_slabs = []
        for wob, (bm, isls) in wall_bms.items():
            for isl in isls:
                d = isl["dims"]
                if max(d.x, d.y) >= 2.0 and d.z >= 2.2:
                    bvh_i = _bvh_from_island(bm, isl["faces"])
                    if bvh_i is not None:
                        big_wall_slabs.append((wob, isl, bvh_i))

        reported_backdoors: list[tuple[str, float, float]] = []
        for wob, (bm, isls) in wall_bms.items():
            if len(isls) <= 1:
                continue
            wall_min_z = min(isl["lo"].z for isl in isls)
            for isl in isls:
                d = isl["dims"]
                w_span = max(d.x, d.y)
                t_span = min(d.x, d.y)
                if not (1.75 <= d.z <= 2.55 and 0.65 <= w_span <= 1.35 and 0.015 <= t_span <= 0.12):
                    continue
                if isl["lo"].z > wall_min_z + 0.65:
                    continue
                c = isl["center"]
                # Skip if already inside a separate tagged door object or already reported within 0.6m
                if any(_aabb_overlap(c, c, lr["lo"], lr["hi"], margin=0.05) for lr in leaf_records):
                    continue
                if any(rw == wob.name and math.hypot(c.x - rx, c.y - ry) < 0.60 for rw, rx, ry in reported_backdoors):
                    continue
                n_dir = Vector((1.0, 0.0, 0.0)) if d.x < d.y else Vector((0.0, 1.0, 0.0))
                u_dir = Vector((0.0, 1.0, 0.0)) if d.x < d.y else Vector((1.0, 0.0, 0.0))

                # Raycast through the door slab center along +-n_dir against large solid wall slabs
                hit_solid_wall = None
                for sw_ob, sw_isl, sw_bvh in big_wall_slabs:
                    if sw_ob == wob and sw_isl["id"] == isl["id"]:
                        continue
                    # Backing wall must span strictly past both width edges & above the door top
                    sw_u0 = min(sw_isl["lo"].dot(u_dir), sw_isl["hi"].dot(u_dir))
                    sw_u1 = max(sw_isl["lo"].dot(u_dir), sw_isl["hi"].dot(u_dir))
                    du0 = min(isl["lo"].dot(u_dir), isl["hi"].dot(u_dir))
                    du1 = max(isl["lo"].dot(u_dir), isl["hi"].dot(u_dir))
                    if sw_u0 > du0 - 0.25 or sw_u1 < du1 + 0.25 or sw_isl["hi"].z < isl["hi"].z + 0.20:
                        continue
                    hits = 0
                    for zf in (0.35, 0.50, 0.65):
                        probe = Vector((c.x, c.y, isl["lo"].z + zf * d.z))
                        for sign in (1.0, -1.0):
                            rd = n_dir * sign
                            loc, hit_n, _, dist = sw_bvh.ray_cast(probe - rd * 0.05, rd, 0.55)
                            if loc is not None and hit_n is not None and abs(hit_n.dot(n_dir)) > 0.80:
                                hits += 1
                                break
                    if hits >= 2:
                        hit_solid_wall = sw_ob.name
                        break
                if hit_solid_wall is not None:
                    reported_backdoors.append((wob.name, c.x, c.y))
                    violations.append(
                        f"{wob.name}: merged door slab at ({c.x:.2f}, {c.y:.2f}, {c.z:.2f}) "
                        f"({w_span:.2f}x{d.z:.2f}m) pasted onto unbroken solid wall '{hit_solid_wall}' "
                        f"('backdoor that goes nowhere' — cut opening via WallShellBuilder.add_opening "
                        f"and separate usable door leaf via vflib.doors)"
                    )

        # ---- 3. Legacy merged glazed double entry doors & >tol center gaps inside glazing meshes ----
        glazing_objs = [
            o for o in meshes
            if o not in door_and_frame_set
            and (
                str(o.get("vf_detail_class") or "").lower() == "glazing"
                or any(k in o.name.lower() for k in ("glaz", "storefront", "curtain"))
            )
        ]
        for gob in glazing_objs:
            bm_g = _world_bmesh(gob, dg=dg, evaluated=True)
            try:
                _, g_isls = _connected_islands_data(bm_g)
                if len(g_isls) < 2:
                    continue
                g_min_z = min(isl["lo"].z for isl in g_isls)
                stiles = [
                    isl for isl in g_isls
                    if 1.85 <= isl["dims"].z <= 2.75
                    and isl["lo"].z <= g_min_z + 0.35
                    and 0.025 <= isl["dims"].x <= 0.14
                    and 0.025 <= isl["dims"].y <= 0.14
                ]
                if len(stiles) < 2:
                    continue
                bvh_g = BVHTree.FromBMesh(bm_g)
                reported_gaps: set[tuple[int, int]] = set()
                for i in range(len(stiles)):
                    sa = stiles[i]
                    for j in range(i + 1, len(stiles)):
                        sb = stiles[j]
                        if abs(sa["lo"].z - sb["lo"].z) > 0.03 or abs(sa["hi"].z - sb["hi"].z) > 0.03:
                            continue
                        if abs(sa["dims"].x - sb["dims"].x) > 0.025 or abs(sa["dims"].y - sb["dims"].y) > 0.025:
                            continue
                        gap = None
                        gap_mid = None
                        if abs(sa["center"].y - sb["center"].y) < 0.025:
                            g_val = max(sb["lo"].x - sa["hi"].x, sa["lo"].x - sb["hi"].x)
                            if tol < g_val < 0.10:
                                gap = g_val
                                gx = 0.5 * (min(sa["hi"].x, sb["hi"].x) + max(sa["lo"].x, sb["lo"].x))
                                gap_mid = Vector((gx, 0.5 * (sa["center"].y + sb["center"].y), 0.5 * (sa["center"].z + sb["center"].z)))
                        elif abs(sa["center"].x - sb["center"].x) < 0.025:
                            g_val = max(sb["lo"].y - sa["hi"].y, sa["lo"].y - sb["hi"].y)
                            if tol < g_val < 0.10:
                                gap = g_val
                                gy = 0.5 * (min(sa["hi"].y, sb["hi"].y) + max(sa["lo"].y, sb["lo"].y))
                                gap_mid = Vector((0.5 * (sa["center"].x + sb["center"].x), gy, 0.5 * (sa["center"].z + sb["center"].z)))
                        if gap is None or gap_mid is None:
                            continue
                        if any(_aabb_overlap(gap_mid, gap_mid, lr["lo"], lr["hi"], margin=0.05) for lr in leaf_records):
                            continue
                        # Verify the center of the gap is truly open air (no glass/mullion bridging it)
                        loc, _, _, dist = bvh_g.find_nearest(gap_mid)
                        if loc is not None and dist is not None and dist < gap * 0.35:
                            continue
                        key = (int(round(gap_mid.x * 10)), int(round(gap_mid.y * 10)))
                        if key in reported_gaps:
                            continue
                        reported_gaps.add(key)
                        violations.append(
                            f"{gob.name}: merged unusable double-door stiles at "
                            f"({gap_mid.x:.2f}, {gap_mid.y:.2f}, {gap_mid.z:.2f}) leave a "
                            f"{gap * 1000.0:.1f} mm see-through center gap (> {tol * 1000.0:.1f} mm max) — "
                            f"separate usable door leaves via vflib.doors.build_hinged_door_assembly"
                        )
            finally:
                bm_g.free()
        # ---- 4. Interior wall cladding / wainscot / baseboard casing sliver gap audit ----
        if frame_records:
            violations.extend(
                _audit_cladding_casing_gaps(frame_records, meshes, dg, cached_bms=wall_bms)
            )
    finally:
        for bm, _ in wall_bms.values():
            bm.free()

    return violations


def _audit_cladding_casing_gaps(
    frame_records: list[dict],
    meshes: list[bpy.types.Object],
    dg=None,
    *,
    cached_bms: dict | None = None,
    min_gap: float = 0.0025,
    max_gap: float = 0.045,
) -> list[str]:
    """Audit interior wall cladding / wainscot / baseboard / accent-strip runs beside door & window casings.

    Flags a HARD QA ERROR if a wall-hugging cladding/wainscot/baseboard island stops `2.5 mm .. 45.0 mm`
    short of the door/window frame outer casing edge (`fu0`, `fu1`), leaving a bare vertical wall sliver!
    """
    if not frame_records or not meshes:
        return []
    if dg is None:
        dg = bpy.context.evaluated_depsgraph_get()

    frame_ob_set = {fr["ob"] for fr in frame_records}
    clad_objs: list[bpy.types.Object] = []
    plinth_objs: list[bpy.types.Object] = []
    for ob in meshes:
        if ob in frame_ob_set:
            continue
        role = _arch_role(ob)
        low = ob.name.lower()
        if str(ob.get("vf_door_role") or "") or bool(ob.get("vf_door_leaf")) or bool(ob.get("vf_door_frame")):
            continue
        if str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "") or bool(ob.get("vf_bay_door")):
            continue
        if role == "plinth" or "plinth" in low:
            plinth_objs.append(ob)
            continue
        if role in ("wall_lining", "wainscot", "baseboard", "cladding") or any(
            k in low for k in ("interior", "wainscot", "cladding", "baseboard", "lining", "wall_trim")
        ):
            clad_objs.append(ob)

    if not clad_objs and not plinth_objs:
        return []

    from mathutils import Vector

    violations: list[str] = []
    owned_bms: list[bmesh.types.BMesh] = []
    clad_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, list[dict]]] = []
    plinth_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, BVHTree | None, float, float]] = []
    try:
        for cob in clad_objs:
            if cached_bms is not None and cob in cached_bms:
                bm_c, c_isls = cached_bms[cob]
            else:
                bm_c = _world_bmesh(cob, dg=dg, evaluated=True)
                _, c_isls = _connected_islands_data(bm_c)
                owned_bms.append(bm_c)
            if c_isls:
                clad_entries.append((cob, bm_c, c_isls))

        for pob in plinth_objs:
            if cached_bms is not None and pob in cached_bms:
                bm_p, p_isls = cached_bms[pob]
            else:
                bm_p = _world_bmesh(pob, dg=dg, evaluated=True)
                _, p_isls = _connected_islands_data(bm_p)
                owned_bms.append(bm_p)
            if p_isls and len(bm_p.faces) > 0:
                pz0 = min(isl["lo"].z for isl in p_isls)
                pz1 = max(isl["hi"].z for isl in p_isls)
                plinth_entries.append((pob, bm_p, BVHTree.FromBMesh(bm_p), float(pz0), float(pz1)))

        for fr in frame_records:
            fob = fr["ob"]
            u_dir = fr["u_dir"]
            n_dir = fr["n_dir"]
            fu0, fu1 = float(fr["fu0"]), float(fr["fu1"])
            fn0, fn1 = float(fr["fn0"]), float(fr["fn1"])
            fz0, fz1 = float(fr["fz0"]), float(fr["fz1"])
            reported_side: set[tuple[str, str, int]] = set()

            for cob, bm_c, c_isls in clad_entries:
                for isl in c_isls:
                    dz = float(isl["dims"].z)
                    if not (0.025 <= dz <= 3.50):
                        continue
                    z0, z1 = float(isl["lo"].z), float(isl["hi"].z)
                    z_ov = min(z1, fz1) - max(z0, fz0)
                    if z_ov < min(0.020, 0.45 * dz):
                        continue
                    if _is_glass_island(cob, bm_c, isl):
                        continue
                    # Project island vertices along frame's wall tangent (`u_dir`) and normal (`n_dir`)
                    pts_i = [bm_c.verts[vi].co for vi in isl["verts"]]
                    if not pts_i:
                        continue
                    us = [p.dot(u_dir) for p in pts_i]
                    ns = [p.dot(n_dir) for p in pts_i]
                    du0, du1 = min(us), max(us)
                    dn0, dn1 = min(ns), max(ns)
                    t_n = dn1 - dn0
                    l_u = du1 - du0
                    # Must be a thin wall-hugging cladding/wainscot/baseboard run along THIS wall face
                    if t_n > 0.14 or l_u < 0.35:
                        continue
                    # Must lie flush on the same wall face as the door/window frame
                    if dn1 < fn0 - 0.055 or dn0 > fn1 + 0.055:
                        continue

                    gap_l = fu0 - du1
                    gap_r = du0 - fu1
                    if min_gap < gap_l <= max_gap:
                        rkey = (cob.name, "left", int(round(z0 * 5.0)))
                        if rkey not in reported_side:
                            reported_side.add(rkey)
                            violations.append(
                                f"{cob.name}: wall-to-casing cladding gap on left side of '{fob.name}' "
                                f"({gap_l * 1000.0:.1f} mm sliver in 2.5..45.0 mm at z=[{z0:.2f},{z1:.2f}]m — "
                                f"extend wainscot/baseboard/trim to embed under casing via add_interior_wainscot)"
                            )
                    if min_gap < gap_r <= max_gap:
                        rkey = (cob.name, "right", int(round(z0 * 5.0)))
                        if rkey not in reported_side:
                            reported_side.add(rkey)
                            violations.append(
                                f"{cob.name}: wall-to-casing cladding gap on right side of '{fob.name}' "
                                f"({gap_r * 1000.0:.1f} mm sliver in 2.5..45.0 mm at z=[{z0:.2f},{z1:.2f}]m — "
                                f"extend wainscot/baseboard/trim to embed under casing via add_interior_wainscot)"
                            )

            # Exterior plinth-to-casing sliver gap audit (works on BOTH single-wall & corner-wrapped monolithic plinths!)
            is_door_frame = (
                str(fob.get("vf_door_role") or "").strip().lower() == "frame"
                or bool(fob.get("vf_door_frame"))
                or ("door" in fob.name.lower() and "frame" in fob.name.lower())
            )
            if plinth_entries and is_door_frame:
                n_meta = _parse_vec3_prop(fob.get("vf_opening_normal"))
                # Determine candidate exterior normal side(s) along `n_dir`
                if n_meta is not None and n_meta.length > 0.5:
                    n_out_sign = 1.0 if n_meta.dot(n_dir) >= 0.0 else -1.0
                    ext_sides = [(n_out_sign, fn1 if n_out_sign > 0.0 else fn0)]
                else:
                    ext_sides = [(1.0, fn1), (-1.0, fn0)]

                for pob, bm_p, bvh_p, pz0, pz1 in plinth_entries:
                    if bvh_p is None:
                        continue
                    z_ov0 = max(pz0, fz0 - 0.04)
                    z_ov1 = min(pz1, fz1)
                    if z_ov1 - z_ov0 < 0.05:
                        continue
                    z_probes = [
                        z_ov0 + 0.30 * (z_ov1 - z_ov0),
                        z_ov0 + 0.50 * (z_ov1 - z_ov0),
                        z_ov0 + 0.70 * (z_ov1 - z_ov0),
                    ]
                    proj_hint = float(pob.get("vf_plinth_projection") or 0.055)
                    for side_lbl, edge_u, search_dir in (("left", fu0, -u_dir), ("right", fu1, u_dir)):
                        rkey = (pob.name, side_lbl, int(round(pz0 * 5.0)))
                        if rkey in reported_side:
                            continue
                        for n_sgn, fn_face in ext_sides:
                            # Probe depth band on the exterior wall face (from slightly behind casing face out to plinth face)
                            d_cands = [
                                fn_face + n_sgn * off
                                for off in (-0.014, -0.004, 0.006, 0.018, max(0.025, 0.55 * proj_hint))
                            ]
                            best_gap = math.inf
                            any_valid_hit = False
                            for zp in z_probes:
                                for d_val in d_cands:
                                    # Start 35 mm inside door casing so tucked plinths report gap <= 0 cleanly!
                                    p_start = u_dir * edge_u - search_dir * 0.035 + n_dir * d_val + Vector((0.0, 0.0, zp))
                                    loc, hit_n, _, dist = bvh_p.ray_cast(p_start, search_dir, 0.035 + max_gap + 0.015)
                                    if loc is None or dist is None:
                                        continue
                                    # Confirm we hit the plinth end-cap (or penetrated plinth interior), not a grazing side
                                    signed_gap = float(dist) - 0.035
                                    if signed_gap < best_gap:
                                        best_gap = signed_gap
                                        any_valid_hit = True
                            if any_valid_hit and min_gap < best_gap <= max_gap:
                                # Confirm a real plinth run exists immediately past the hit along `search_dir` (not a perpendicular wall tip)
                                p_confirm = (
                                    u_dir * edge_u
                                    + search_dir * (best_gap + 0.14)
                                    + n_dir * (fn_face + n_sgn * 0.25)
                                    + Vector((0.0, 0.0, z_probes[1]))
                                )
                                loc_c, _, _, _ = bvh_p.ray_cast(p_confirm, -n_dir * n_sgn, 0.35)
                                if loc_c is not None:
                                    reported_side.add(rkey)
                                    violations.append(
                                        f"{pob.name}: exterior plinth-to-door-casing gap on {side_lbl} side of '{fob.name}' "
                                        f"({best_gap * 1000.0:.1f} mm bare exterior wall sliver in 2.5..45.0 mm at z=[{pz0:.2f},{pz1:.2f}]m — "
                                        f"extend plinth flush into door casing edge)"
                                    )
                                    break
    finally:
        for bm in owned_bms:
            bm.free()

    return violations


def _extract_glass_end_caps(bm: bmesh.types.BMesh, isl: dict) -> list[dict]:
    """Extract vertical end-cap faces (left/right vertical perimeter edges) of any straight OR curved glass sheet."""
    from mathutils import Vector

    h = float(isl["dims"].z)
    if h < 0.20:
        return []
    raw_caps: list[dict] = []
    for fi in isl["faces"]:
        f = bm.faces[fi]
        if len(f.verts) < 3:
            continue
        fn = f.normal
        if fn.length < 0.5 or abs(fn.z) > 0.30:
            continue
        n_xy = Vector((fn.x, fn.y, 0.0))
        if n_xy.length < 0.5:
            continue
        n_xy.normalize()
        t_xy = Vector((-n_xy.y, n_xy.x, 0.0))
        fpts = [v.co for v in f.verts]
        fz0 = min(p.z for p in fpts)
        fz1 = max(p.z for p in fpts)
        fh = fz1 - fz0
        if fh < max(0.18, 0.25 * h):
            continue
        ts = [p.dot(t_xy) for p in fpts]
        fw = max(ts) - min(ts)
        # End-cap thickness of a glazing sheet is <= 60 mm
        if fw > 0.065:
            continue
        fc = f.calc_center_median()
        raw_caps.append(
            {
                "pos": fc.copy(),
                "n_cap": n_xy,
                "t_axis": t_xy,
                "z0": fz0,
                "z1": fz1,
                "thickness": fw,
            }
        )

    # Merge triangulated pairs belonging to the same physical end-cap edge
    merged: list[dict] = []
    for cap in raw_caps:
        matched = False
        for m in merged:
            if (
                m["n_cap"].dot(cap["n_cap"]) > 0.95
                and math.hypot(m["pos"].x - cap["pos"].x, m["pos"].y - cap["pos"].y) < 0.08
            ):
                m["pos"] = (m["pos"] + cap["pos"]) * 0.5
                m["z0"] = min(m["z0"], cap["z0"])
                m["z1"] = max(m["z1"], cap["z1"])
                m["thickness"] = max(m["thickness"], cap["thickness"])
                matched = True
                break
        if not matched:
            merged.append(cap)

    if merged:
        return merged

    # Fallback for 0-thickness open glass sheets (no solid end-cap faces): use extreme vertices along major XY axis
    pts = [bm.verts[vi].co for vi in isl["verts"]]
    if len(pts) < 4:
        return []
    u_dir, n_dir = _principal_xy_axes(pts)
    us = [p.dot(u_dir) for p in pts]
    u0, u1 = min(us), max(us)
    if (u1 - u0) < 0.20:
        return []
    ds = [p.dot(n_dir) for p in pts]
    d_mid = 0.5 * (min(ds) + max(ds))
    z0, z1 = float(isl["lo"].z), float(isl["hi"].z)
    z_mid = 0.5 * (z0 + z1)
    return [
        {
            "pos": u_dir * u0 + n_dir * d_mid + Vector((0.0, 0.0, z_mid)),
            "n_cap": -u_dir,
            "t_axis": n_dir,
            "z0": z0,
            "z1": z1,
            "thickness": max(ds) - min(ds),
        },
        {
            "pos": u_dir * u1 + n_dir * d_mid + Vector((0.0, 0.0, z_mid)),
            "n_cap": u_dir,
            "t_axis": n_dir,
            "z0": z0,
            "z1": z1,
            "thickness": max(ds) - min(ds),
        },
    ]


def audit_window_openings(objs, wall_objs=None, tol: float = 0.002) -> list[str]:
    """Audit ALL architectural windows, transoms, interior partition windows & curved curtain walls.

    Hard QA Error gates (both metadata-tagged `vf_window_*` AND untagged/legacy glazing meshes):
    1. Frame/mullion-to-masonry-wall jamb, sill, and head perimeter gap `<= tol` (default `2.0 mm`)
       probed across exterior/mid/interior slices against true raycasted wall-shell cutouts
       (catches straight & curved storefront curtain-wall gaps like 6.0 mm jamb reveals immediately!).
    2. Glazing glass pane perimeter containment: glass edges must sit seated inside/against a
       frame/mullion (`<= 2.0 mm`), with zero unbacked glass edges or glass poking past outer frame bounds.
    3. Interior partition viewing windows & transoms audited against partition masonry walls.
    4. Interior wall cladding / wainscot / baseboard sliver gaps beside window casings (`2.5..45.0 mm`).
    5. Exterior vertical jamb casing bottom to masonry/stone sill ledge gap (`2.0..25.0 mm`).
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    def _is_door_or_bay(ob: bpy.types.Object) -> bool:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        b_role = str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "").strip().lower()
        low = ob.name.lower()
        return (
            d_role in ("frame", "leaf", "leaf_glass")
            or bool(ob.get("vf_door_frame"))
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_door_leaf_glass"))
            or b_role in ("frame", "glass", "track")
            or ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_bay_door"))
            or any(k in low for k in ("baydoor", "bay_door", "garage_door"))
        )

    non_win_excl = (
        "table", "desk", "counter", "display", "pedestal", "cabinet", "shelf",
        "lamp", "light", "bulb", "neon", "sign", "vehicle", "car", "lift",
        "chair", "stool", "banquette", "umbrella", "wheel", "brake", "hvac",
        "palm", "botanical", "hedge", "street", "road", "sidewalk",
        "awning", "canopy", "marquee", "cooler", "fridge", "freezer",
        "deli", "merchandiser", "vending",
    )

    door_leaf_aabbs: list[tuple[Vector, Vector]] = []
    for ob in meshes:
        if str(ob.get("vf_door_role") or "").strip().lower() == "leaf" or bool(ob.get("vf_door_leaf")):
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box]
            door_leaf_aabbs.append(
                (
                    Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners))),
                    Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners))),
                )
            )

    # Identify dedicated window/glazing objects & mixed interior architectural objects
    window_objs: list[bpy.types.Object] = []
    mixed_interior_objs: list[bpy.types.Object] = []
    for ob in meshes:
        if _is_door_or_bay(ob):
            continue
        low = ob.name.lower()
        w_id = str(ob.get("vf_window_id") or "").strip()
        w_role = str(ob.get("vf_window_role") or "").strip().lower()
        a_role = _arch_role(ob)
        cls = str(ob.get("vf_detail_class") or "").strip().lower()
        if a_role == "fixture_glass":
            continue
        if w_id or w_role in ("window", "curtain_wall"):
            window_objs.append(ob)
            continue
        if w_role == "glass" and str(ob.get("vf_parent_window") or "").strip():
            parent_w = str(ob.get("vf_parent_window") or "").lower()
            if not any(ex in parent_w for ex in non_win_excl) and "skylight" not in parent_w:
                window_objs.append(ob)
            continue
        if any(ex in low for ex in non_win_excl):
            continue
        if cls == "glazing" or any(k in low for k in ("glaz", "window", "curtain", "storefront", "transom")):
            window_objs.append(ob)
            continue
        if any(k in low for k in ("interior", "partition")):
            mixed_interior_objs.append(ob)

    window_set = set(window_objs)
    if wall_objs is not None:
        wall_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in window_set and not _is_door_or_bay(o)]
    else:
        wall_cands = [
            o for o in meshes
            if o not in window_set and not _is_door_or_bay(o) and _is_wall_shell_candidate(o)
        ]

    # Build combined structural wall BVH + combined window frame BVH
    w_verts: list[Vector] = []
    w_tris: list[tuple[int, int, int]] = []
    w_tri_owner: list[str] = []

    f_verts: list[Vector] = []
    f_tris: list[tuple[int, int, int]] = []

    bm_cache: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict]]] = {}

    def _get_bm(ob: bpy.types.Object):
        hit = bm_cache.get(ob)
        if hit is not None:
            return hit
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        _, isls = _connected_islands_data(bm)
        bm_cache[ob] = (bm, isls)
        return bm_cache[ob]

    def _append_bm_faces(bm: bmesh.types.BMesh, face_indices: list[int], dst_v: list, dst_t: list, owner_list=None, owner_name=""):
        v_map: dict[int, int] = {}
        for fi in face_indices:
            f = bm.faces[fi]
            if len(f.verts) < 3:
                continue
            f_ids = []
            for v in f.verts:
                mapped = v_map.get(v.index)
                if mapped is None:
                    mapped = len(dst_v)
                    v_map[v.index] = mapped
                    dst_v.append(v.co.copy())
                f_ids.append(mapped)
            for k in range(1, len(f_ids) - 1):
                dst_t.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                if owner_list is not None:
                    owner_list.append(owner_name)

    try:
        # 1. Populate wall_bvh (structural walls only; inside mixed interior meshes, separate masonry walls from window mullions/glass!)
        for wob in wall_cands:
            bm_w, w_isls = _get_bm(wob)
            low = wob.name.lower()
            is_mixed = ("interior" in low or "partition" in low)
            for isl in w_isls:
                if _is_glass_island(wob, bm_w, isl):
                    continue
                d = isl["dims"]
                if is_mixed:
                    # Only structural partition wall masonry enters wall_bvh; mullions/frames go to frame_bvh!
                    is_wall_isl = (min(d.x, d.y) >= 0.14 and d.z >= 0.60 and max(d.x, d.y) >= 0.80)
                    if is_wall_isl:
                        _append_bm_faces(bm_w, isl["faces"], w_verts, w_tris, w_tri_owner, wob.name)
                    else:
                        # Non-glass mullions / sill / head rails inside interior partition windows
                        if max(d.x, d.y, d.z) >= 0.30 and min(d.x, d.y, d.z) <= 0.40:
                            _append_bm_faces(bm_w, isl["faces"], f_verts, f_tris)
                else:
                    _append_bm_faces(bm_w, isl["faces"], w_verts, w_tris, w_tri_owner, wob.name)

        # 2. Populate frame_bvh from dedicated window/glazing objects (all non-glass faces)
        for gob in window_objs:
            bm_g, g_isls = _get_bm(gob)
            frame_faces = [f.index for f in bm_g.faces if not _is_glass_face(gob, f)]
            if frame_faces:
                _append_bm_faces(bm_g, frame_faces, f_verts, f_tris)

        if not w_tris and not f_tris:
            return []

        wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0) if w_tris else None
        frame_bvh = BVHTree.FromPolygons(f_verts, f_tris, epsilon=0.0) if f_tris else None

        # Build exterior sill-ledge / masonry / trim support BVH (walls + exterior trim/sills/plinths)
        # for catching floating vertical exterior casing legs sitting 2..25 mm above a sill ledge.
        sill_support_bvh = None
        sill_tri_owner: list[str] = []
        if any(
            str(ob.get("vf_window_id") or "").strip()
            or str(ob.get("vf_window_role") or "").strip().lower() in ("window", "curtain_wall")
            for ob in window_objs
        ):
            s_verts: list[Vector] = list(w_verts)
            s_tris: list[tuple[int, int, int]] = list(w_tris)
            sill_tri_owner = list(w_tri_owner)
            wall_cand_set = set(wall_cands)
            non_sill_extra = (
                "roof", "ceiling", "canopy", "marquee", "awning", "skylight",
                "vent", "louver", "portal", "bollard", "hydrant", "trash",
                "bin", "bench", "rack", "chest",
            )
            for ob in meshes:
                if ob in window_set or ob in wall_cand_set or _is_door_or_bay(ob):
                    continue
                low = ob.name.lower()
                if any(ex in low for ex in non_win_excl) or any(ex in low for ex in non_sill_extra):
                    continue
                bm_s, _ = _get_bm(ob)
                s_faces = [f.index for f in bm_s.faces if not _is_glass_face(ob, f)]
                if s_faces:
                    _append_bm_faces(bm_s, s_faces, s_verts, s_tris, sill_tri_owner, ob.name)
            if s_tris:
                sill_support_bvh = BVHTree.FromPolygons(s_verts, s_tris, epsilon=0.0)

        def _ray_wall_jamb(p_inside_opening: Vector, dir_to_wall: Vector, max_d: float = 0.60):
            """Cast from inside the opening toward the masonry jamb; return `(hit_pt, hit_n, owner)` or `(None, None, '')`."""
            if wall_bvh is None:
                return None, None, ""
            cur = p_inside_opening.copy()
            rem = max_d
            for _ in range(6):
                loc, hit_n, ti, dist = wall_bvh.ray_cast(cur, dir_to_wall, rem)
                if loc is None or ti is None:
                    return None, None, ""
                # True jamb face is roughly vertical and opposes `dir_to_wall` (or is roughly perpendicular to opening run)
                if hit_n is not None and abs(hit_n.z) < 0.45 and abs(hit_n.dot(dir_to_wall)) > 0.55:
                    return loc.copy(), hit_n.copy(), w_tri_owner[ti]
                step = dist + 1e-4
                rem -= step
                if rem <= 1e-4:
                    break
                cur = loc + dir_to_wall * 1e-4
            return None, None, ""

        def _measure_frame_jamb_gap(p_wall: Vector, t_in: Vector, n_wall: Vector, probe_zs: list[float], d_offsets=(0.0,)) -> tuple[float | None, bool]:
            """Measure signed gap `(u_frame_outer - u_wall)` from masonry jamb `p_wall` inward along `+t_in` to `frame_bvh`.
            Starts ray 0.14 m inside the masonry wall so frames embedded into the wall report negative/0 gap cleanly!
            Returns `(worst_gap_m, missing_frame)`."""
            if frame_bvh is None:
                return None, True
            worst_gap = -math.inf
            any_hit = False
            any_miss = False
            u_wall = p_wall.dot(t_in)
            for zp in probe_zs:
                slice_gaps = []
                for doff in d_offsets:
                    p_base = Vector((p_wall.x, p_wall.y, zp)) + n_wall * doff
                    p_start = p_base - t_in * 0.14
                    loc_f, _, _, _ = frame_bvh.ray_cast(p_start, t_in, 0.42)
                    if loc_f is not None:
                        slice_gaps.append(loc_f.dot(t_in) - u_wall)
                if slice_gaps:
                    any_hit = True
                    # Minimum gap across depth slices at this height (sealed if ANY full-depth receptor OR flange covers the seam)
                    # Wait: check mid-plane (glass plane, d_offsets[0]) primarily so a front-only trim doesn't hide an interior gap,
                    # while tolerating subtle edge bevels by checking `d_offsets[0]` (center of jamb)!
                    g_here = slice_gaps[0]
                    if g_here > worst_gap:
                        worst_gap = g_here
                else:
                    any_miss = True
            if not any_hit:
                return None, True
            if any_miss and worst_gap <= tol:
                return None, True
            return worst_gap, False

        def _is_point_embedded_in_frame(pt: Vector, out_dir: Vector) -> tuple[bool, float]:
            """Return `(is_seated_or_embedded, dist_to_frame)` for a glass edge point `pt` with outward normal `out_dir`."""
            if frame_bvh is None:
                return False, math.inf
            loc_n, _, _, d_near = frame_bvh.find_nearest(pt)
            if loc_n is not None and d_near is not None and d_near <= tol:
                return True, float(d_near)
            # Check if `pt` is strictly INSIDE a closed frame/mullion: ray outward hits inner surface of outer wall (`hit_n.dot(out_dir) > 0.35`)
            loc_out, hit_n, _, d_out = frame_bvh.ray_cast(pt, out_dir, 0.12)
            if loc_out is not None and hit_n is not None and hit_n.dot(out_dir) > 0.35:
                return True, 0.0
            # Also check perpendicular parity inside frame along `Z` / `out_dir`
            loc_in, hit_nin, _, _ = frame_bvh.ray_cast(pt, -out_dir, 0.12)
            if (
                loc_out is not None and loc_in is not None
                and hit_n is not None and hit_nin is not None
                and hit_n.dot(out_dir) > 0.20 and hit_nin.dot(-out_dir) > 0.20
            ):
                return True, 0.0
            return False, (float(d_near) if d_near is not None else math.inf)

        reported_seams: set[tuple[str, int, int, int]] = set()
        covered_aabbs: list[tuple[Vector, Vector]] = []
        window_frame_records: list[dict] = []

        def _report_seam(tag: str, pt: Vector, msg: str):
            key = (tag, int(round(pt.x * 4.0)), int(round(pt.y * 4.0)), int(round(pt.z * 2.0)))
            if key not in reported_seams:
                reported_seams.add(key)
                violations.append(msg)

        # ---- Path A: Metadata-tagged Windows & Curtain Walls (`vf_window_id` / `vf_window_role`) ----
        tagged_groups: dict[str, list[bpy.types.Object]] = {}
        for ob in window_objs:
            wid = str(ob.get("vf_window_id") or "").strip()
            wrole = str(ob.get("vf_window_role") or "").strip().lower()
            if wid or wrole in ("window", "curtain_wall"):
                gkey = wid or ob.name
                tagged_groups.setdefault(gkey, []).append(ob)

        for wid, grp in tagged_groups.items():
            primary = grp[0]
            all_pts = []
            for ob in grp:
                bm_o, _ = _get_bm(ob)
                all_pts.extend(v.co.copy() for v in bm_o.verts)
            if len(all_pts) < 4:
                continue
            glo = Vector((min(p.x for p in all_pts), min(p.y for p in all_pts), min(p.z for p in all_pts)))
            ghi = Vector((max(p.x for p in all_pts), max(p.y for p in all_pts), max(p.z for p in all_pts)))
            covered_aabbs.append((glo, ghi))

            oc_vec = _parse_vec3_prop(primary.get("vf_opening_center"))
            u_meta = _parse_vec3_prop(primary.get("vf_opening_u_axis"))
            n_meta = _parse_vec3_prop(primary.get("vf_opening_normal"))
            ow_raw = primary.get("vf_opening_width")
            oh_raw = primary.get("vf_opening_height")
            wt_raw = primary.get("vf_wall_thickness")
            arc_pts = _parse_points_2d_prop(primary.get("vf_window_arc_pts"))

            if oc_vec is not None and oh_raw is not None:
                z_sill = oc_vec.z - 0.5 * float(oh_raw)
                z_head = oc_vec.z + 0.5 * float(oh_raw)
            else:
                z_sill, z_head = glo.z, ghi.z
            h_win = max(z_head - z_sill, 0.15)
            probe_zs = [z_sill + 0.25 * h_win, z_sill + 0.50 * h_win, z_sill + 0.75 * h_win]
            wt_val = float(wt_raw) if (wt_raw is not None and float(wt_raw) > 0.05) else 0.20

            if len(arc_pts) >= 2:
                # Curved / multi-segment curtain wall
                p0 = Vector((arc_pts[0][0], arc_pts[0][1], 0.5 * (z_sill + z_head)))
                p1 = Vector((arc_pts[1][0], arc_pts[1][1], 0.5 * (z_sill + z_head)))
                pn = Vector((arc_pts[-1][0], arc_pts[-1][1], 0.5 * (z_sill + z_head)))
                pnm1 = Vector((arc_pts[-2][0], arc_pts[-2][1], 0.5 * (z_sill + z_head)))
                t_start = Vector((p1.x - p0.x, p1.y - p0.y, 0.0))
                t_end = Vector((pnm1.x - pn.x, pnm1.y - pn.y, 0.0))
                if t_start.length > 1e-6 and t_end.length > 1e-6:
                    t_start.normalize()
                    t_end.normalize()
                    for end_lbl, p_ref, t_in in (("start", p0, t_start), ("end", pn, t_end)):
                        n_loc = Vector((-t_in.y, t_in.x, 0.0)).normalized()
                        hit_w, _, w_owner = _ray_wall_jamb(p_ref + t_in * 0.25, -t_in, max_d=0.65)
                        p_jamb = hit_w if hit_w is not None else p_ref
                        gap_m, missing = _measure_frame_jamb_gap(p_jamb, t_in, n_loc, probe_zs, d_offsets=(0.0,))
                        if missing:
                            _report_seam(
                                "jamb",
                                p_jamb,
                                f"{primary.name} [{wid}]: curtain-wall {end_lbl} jamb lacks frame/mullion backing "
                                f"against wall opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f})",
                            )
                        elif gap_m is not None and gap_m > tol:
                            _report_seam(
                                "jamb",
                                p_jamb,
                                f"{primary.name} [{wid}]: curtain-wall {end_lbl} jamb leaves {gap_m * 1000.0:.1f} mm "
                                f"unsealed gap to masonry wall opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f}) "
                                f"(> {tol * 1000.0:.1f} mm max)",
                            )
                # Sill & head checks along midpoint of arc
                mid_xy = arc_pts[len(arc_pts) // 2]
                p_mid = Vector((mid_xy[0], mid_xy[1], 0.5 * (z_sill + z_head)))
                if wall_bvh is not None and frame_bvh is not None:
                    loc_s, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, -1.0)), h_win)
                    if loc_s is not None and abs(loc_s.z - z_sill) <= 0.25:
                        lf, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, loc_s.z - 0.12)), Vector((0.0, 0.0, 1.0)), 0.35)
                        if lf is None or (lf.z - loc_s.z) > tol:
                            g_s = ((lf.z - loc_s.z) * 1000.0) if lf is not None else 999.0
                            _report_seam(
                                "sill",
                                loc_s,
                                f"{primary.name} [{wid}]: curtain-wall sill leaves {g_s:.1f} mm unsealed gap "
                                f"above masonry sill (z={loc_s.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )
                    loc_h, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, 1.0)), h_win)
                    if loc_h is not None and abs(loc_h.z - z_head) <= 0.25:
                        lf, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, loc_h.z + 0.12)), Vector((0.0, 0.0, -1.0)), 0.35)
                        if lf is None or (loc_h.z - lf.z) > tol:
                            g_h = ((loc_h.z - lf.z) * 1000.0) if lf is not None else 999.0
                            _report_seam(
                                "head",
                                loc_h,
                                f"{primary.name} [{wid}]: curtain-wall header leaves {g_h:.1f} mm unsealed gap "
                                f"below masonry lintel (z={loc_h.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )
            else:
                # Straight tagged window opening
                if u_meta is not None and u_meta.length > 0.5:
                    u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                    if n_meta is not None and n_meta.length > 0.5:
                        n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                    else:
                        n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
                else:
                    u_dir, n_dir = _principal_xy_axes(all_pts)

                fus = [p.dot(u_dir) for p in all_pts]
                fns = [p.dot(n_dir) for p in all_pts]
                fu0, fu1 = min(fus), max(fus)
                fn0, fn1 = min(fns), max(fns)
                fu_c = oc_vec.dot(u_dir) if oc_vec is not None else 0.5 * (fu0 + fu1)
                fn_c = oc_vec.dot(n_dir) if oc_vec is not None else 0.5 * (fn0 + fn1)
                w_open = float(ow_raw) if (ow_raw is not None and float(ow_raw) > 0.1) else (fu1 - fu0)

                window_frame_records.append(
                    {
                        "ob": primary,
                        "u_dir": u_dir,
                        "n_dir": n_dir,
                        "fu0": fu0,
                        "fu1": fu1,
                        "fn0": fn0,
                        "fn1": fn1,
                        "fz0": glo.z,
                        "fz1": ghi.z,
                    }
                )

                # Probe left & right jambs across exterior/mid/interior slices
                d_half = max(0.0, min(0.5 * wt_val - 0.03, 0.5 * (fn1 - fn0) - 0.02))
                d_slices = (0.0, -d_half, d_half) if d_half > 0.015 else (0.0,)
                for side_lbl, sign_u in (("left", -1.0), ("right", 1.0)):
                    t_in = -u_dir * sign_u
                    exp_u = fu_c + sign_u * 0.5 * w_open
                    p_exp = u_dir * exp_u + n_dir * fn_c + Vector((0.0, 0.0, 0.5 * (z_sill + z_head)))
                    # Find true wall cutout jamb via raycast from center of opening
                    p_center = u_dir * fu_c + n_dir * fn_c + Vector((0.0, 0.0, 0.5 * (z_sill + z_head)))
                    hit_w, _, w_owner = _ray_wall_jamb(p_center, u_dir * sign_u, max_d=max(w_open * 0.85, 1.5))
                    if hit_w is not None and abs(hit_w.dot(u_dir) - exp_u) <= 0.35:
                        p_jamb = hit_w
                    else:
                        p_jamb = p_exp
                    gap_m, missing = _measure_frame_jamb_gap(p_jamb, t_in, n_dir, probe_zs, d_offsets=d_slices)
                    if missing:
                        _report_seam(
                            "jamb",
                            p_jamb,
                            f"{primary.name} [{wid}]: window {side_lbl} jamb lacks frame/mullion against "
                            f"masonry opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f})",
                        )
                    elif gap_m is not None and gap_m > tol:
                        _report_seam(
                            "jamb",
                            p_jamb,
                            f"{primary.name} [{wid}]: window {side_lbl} jamb frame leaves {gap_m * 1000.0:.1f} mm "
                            f"unsealed gap to masonry wall opening '{w_owner}' at ({p_jamb.x:.2f}, {p_jamb.y:.2f}) "
                            f"(> {tol * 1000.0:.1f} mm max)",
                        )
                # Sill & head checks
                p_mid = u_dir * fu_c + n_dir * fn_c + Vector((0.0, 0.0, 0.5 * (z_sill + z_head)))
                if wall_bvh is not None and frame_bvh is not None:
                    loc_s, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, -1.0)), h_win)
                    z_s_ref = loc_s.z if (loc_s is not None and abs(loc_s.z - z_sill) <= 0.25) else z_sill
                    lf_s, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, z_s_ref - 0.12)), Vector((0.0, 0.0, 1.0)), 0.35)
                    if lf_s is None or (lf_s.z - z_s_ref) > tol:
                        g_s = ((lf_s.z - z_s_ref) * 1000.0) if lf_s is not None else 999.0
                        _report_seam(
                            "sill",
                            Vector((p_mid.x, p_mid.y, z_s_ref)),
                            f"{primary.name} [{wid}]: window sill leaves {g_s:.1f} mm unsealed gap "
                            f"above opening sill (z={z_s_ref:.3f}m > {tol * 1000.0:.1f} mm max)",
                        )
                    loc_h, _, _, _ = wall_bvh.ray_cast(p_mid, Vector((0.0, 0.0, 1.0)), h_win)
                    z_h_ref = loc_h.z if (loc_h is not None and abs(loc_h.z - z_head) <= 0.25) else z_head
                    lf_h, _, _, _ = frame_bvh.ray_cast(Vector((p_mid.x, p_mid.y, z_h_ref + 0.12)), Vector((0.0, 0.0, -1.0)), 0.35)
                    if lf_h is None or (z_h_ref - lf_h.z) > tol:
                        g_h = ((z_h_ref - lf_h.z) * 1000.0) if lf_h is not None else 999.0
                        _report_seam(
                            "head",
                            Vector((p_mid.x, p_mid.y, z_h_ref)),
                            f"{primary.name} [{wid}]: window header leaves {g_h:.1f} mm unsealed gap "
                            f"below opening lintel (z={z_h_ref:.3f}m > {tol * 1000.0:.1f} mm max)",
                        )

                # Exterior vertical jamb casing bottom to exterior sill ledge check (`2.0..25.0 mm`)
                if sill_support_bvh is not None and frame_bvh is not None and (fu1 - fu0) >= 0.06:
                    ext_sides: list[tuple[float, float]] = []
                    d_wall_pos = fn_c + 0.5 * wt_val
                    d_wall_neg = fn_c - 0.5 * wt_val
                    if n_meta is not None and n_meta.length > 0.5:
                        if fn1 > d_wall_pos + 0.003:
                            c_span = fn1 - d_wall_pos
                            ext_sides.append((0.5 * (d_wall_pos + fn1), fn1 - min(0.005, 0.35 * c_span)))
                    else:
                        if fn1 > d_wall_pos + 0.003:
                            c_span = fn1 - d_wall_pos
                            ext_sides.append((0.5 * (d_wall_pos + fn1), fn1 - min(0.005, 0.35 * c_span)))
                        if fn0 < d_wall_neg - 0.003:
                            c_span = d_wall_neg - fn0
                            ext_sides.append((0.5 * (d_wall_neg + fn0), fn0 + min(0.005, 0.35 * c_span)))

                    z_up_vec = Vector((0.0, 0.0, 1.0))
                    z_dn_vec = Vector((0.0, 0.0, -1.0))
                    z_up_span = (ghi.z - glo.z) + 0.25
                    for d_mid, d_front in ext_sides:
                        for side_lbl, u_outer in (("left", fu0 + 0.012), ("right", fu1 - 0.012)):
                            p_a = u_dir * u_outer + n_dir * d_mid + Vector((0.0, 0.0, glo.z - 0.10))
                            p_b = u_dir * u_outer + n_dir * d_front + Vector((0.0, 0.0, glo.z - 0.10))
                            loc_a, _, _, _ = frame_bvh.ray_cast(p_a, z_up_vec, z_up_span)
                            loc_b, _, _, _ = frame_bvh.ray_cast(p_b, z_up_vec, z_up_span)
                            va = loc_a if (loc_a is not None and abs(loc_a.z - z_sill) <= 0.15) else None
                            vb = loc_b if (loc_b is not None and abs(loc_b.z - z_sill) <= 0.15) else None
                            if va is not None and vb is not None:
                                if vb.z > va.z + 0.003:
                                    d_used, fz_casing_bot = d_front, float(vb.z)
                                else:
                                    d_used, fz_casing_bot = d_mid, float(va.z)
                            elif va is not None:
                                d_used, fz_casing_bot = d_mid, float(va.z)
                            elif vb is not None:
                                d_used, fz_casing_bot = d_front, float(vb.z)
                            else:
                                continue

                            p_probe = u_dir * u_outer + n_dir * d_used + Vector((0.0, 0.0, fz_casing_bot - 0.0005))
                            loc_sl, hit_nsl, ti_sl, _ = sill_support_bvh.ray_cast(p_probe, z_dn_vec, 0.025)
                            if loc_sl is not None and hit_nsl is not None and hit_nsl.z > 0.70:
                                gap_sill = fz_casing_bot - float(loc_sl.z)
                                if tol < gap_sill <= 0.025:
                                    s_owner = (
                                        sill_tri_owner[ti_sl]
                                        if (ti_sl is not None and 0 <= ti_sl < len(sill_tri_owner))
                                        else "sill"
                                    )
                                    _report_seam(
                                        "sill_casing",
                                        Vector((p_probe.x, p_probe.y, fz_casing_bot)),
                                        f"{primary.name} [{wid}]: exterior {side_lbl} vertical jamb casing bottom "
                                        f"(z={fz_casing_bot:.4f}m) leaves {gap_sill * 1000.0:.1f} mm exposed gap above "
                                        f"sill ledge '{s_owner}' (z={loc_sl.z:.4f}m > {tol * 1000.0:.1f} mm max)",
                                    )

        # ---- Path B: Universal Geometric Audit of ALL Glass Panes (Untagged/Legacy + Tagged Glass Containment!) ----
        scan_glass_objs = list(window_objs) + [o for o in mixed_interior_objs if o not in window_set]
        for gob in scan_glass_objs:
            bm_g, g_isls = _get_bm(gob)
            is_dedicated_win = gob in window_set
            for isl in g_isls:
                if not _is_glass_island(gob, bm_g, isl):
                    continue
                d = isl["dims"]
                # Skip horizontal tabletops or tiny glass details
                if d.z < 0.25 or max(d.x, d.y) < 0.25:
                    continue
                # Skip glass sitting inside hinged door leaves
                if any(_aabb_overlap(isl["lo"], isl["hi"], dla, dlb, margin=0.02) for dla, dlb in door_leaf_aabbs):
                    continue

                caps = _extract_glass_end_caps(bm_g, isl)
                if not caps:
                    continue

                z0_g, z1_g = float(isl["lo"].z), float(isl["hi"].z)
                h_g = max(z1_g - z0_g, 0.20)
                probe_zs = [z0_g + 0.25 * h_g, z0_g + 0.50 * h_g, z0_g + 0.75 * h_g]

                # Check every vertical end-cap of this glass sheet (handles straight, curved, L-shaped, AND partition windows!)
                has_wall_neighbor = False
                for cap in caps:
                    p_cap = cap["pos"]
                    n_cap = cap["n_cap"]  # outward along glass run toward masonry wall jamb
                    t_in = -n_cap         # inward from wall jamb into window opening
                    n_wall = cap["t_axis"]

                    # 1) Raycast from 0.22 m inside the glass pane along +n_cap to find true masonry wall jamb!
                    hit_w, _, w_owner = _ray_wall_jamb(p_cap - n_cap * 0.22, n_cap, max_d=0.58)
                    if hit_w is not None:
                        has_wall_neighbor = True
                        # Check frame/mullion gap to wall jamb at 3 heights
                        gap_m, missing = _measure_frame_jamb_gap(hit_w, t_in, n_wall, probe_zs, d_offsets=(0.0,))
                        if missing:
                            _report_seam(
                                "jamb",
                                hit_w,
                                f"{gob.name}: window/curtain-wall jamb at ({hit_w.x:.3f}, {hit_w.y:.3f}) lacks "
                                f"vertical frame/mullion against masonry wall opening '{w_owner}'",
                            )
                        elif gap_m is not None and gap_m > tol:
                            _report_seam(
                                "jamb",
                                hit_w,
                                f"{gob.name}: window/curtain-wall vertical mullion leaves {gap_m * 1000.0:.1f} mm "
                                f"unsealed gap to masonry wall jamb '{w_owner}' at ({hit_w.x:.3f}, {hit_w.y:.3f}) "
                                f"(> {tol * 1000.0:.1f} mm max)",
                            )

                    # 2) Glass edge containment check: glass end-cap MUST be seated/embedded inside a frame/mullion (<= 2.0 mm)!
                    if frame_bvh is not None and (is_dedicated_win or has_wall_neighbor):
                        p_edge_mid = Vector((p_cap.x, p_cap.y, 0.5 * (z0_g + z1_g)))
                        seated, d_edge = _is_point_embedded_in_frame(p_edge_mid, n_cap)
                        if not seated and d_edge > tol:
                            # Confirm it's near a window frame (within 0.35 m) so frameless interior railings don't false-hit
                            if is_dedicated_win or d_edge <= 0.35:
                                _report_seam(
                                    "glass_edge",
                                    p_edge_mid,
                                    f"{gob.name}: glazing glass pane edge at ({p_edge_mid.x:.3f}, {p_edge_mid.y:.3f}, "
                                    f"z=[{z0_g:.2f},{z1_g:.2f}]) is unbacked / pokes {d_edge * 1000.0:.1f} mm past "
                                    f"frame/mullion bounds (> {tol * 1000.0:.1f} mm max)",
                                )

                # 3) Sill & Head checks on untagged glazing islands bounded by masonry wall cutouts
                if wall_bvh is not None and frame_bvh is not None:
                    # Pick an interior sample point along the glass pane (offset 0.25m inward from first end-cap)
                    c0 = caps[0]
                    p_samp = c0["pos"] - c0["n_cap"] * min(0.30, 0.25 * max(d.x, d.y))
                    p_samp.z = 0.5 * (z0_g + z1_g)
                    loc_s, hit_ns, _, _ = wall_bvh.ray_cast(p_samp, Vector((0.0, 0.0, -1.0)), h_g * 0.75 + 0.35)
                    if loc_s is not None and hit_ns is not None and hit_ns.z > 0.75 and abs(loc_s.z - z0_g) <= 0.22:
                        lf_s, _, _, _ = frame_bvh.ray_cast(Vector((p_samp.x, p_samp.y, loc_s.z - 0.12)), Vector((0.0, 0.0, 1.0)), 0.35)
                        if lf_s is None or (lf_s.z - loc_s.z) > tol:
                            g_s = ((lf_s.z - loc_s.z) * 1000.0) if lf_s is not None else 999.0
                            _report_seam(
                                "sill",
                                loc_s,
                                f"{gob.name}: window sill frame leaves {g_s:.1f} mm unsealed gap above masonry sill "
                                f"at ({loc_s.x:.2f}, {loc_s.y:.2f}, z={loc_s.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )
                    loc_h, hit_nh, _, _ = wall_bvh.ray_cast(p_samp, Vector((0.0, 0.0, 1.0)), h_g * 0.75 + 0.35)
                    if loc_h is not None and hit_nh is not None and hit_nh.z < -0.75 and abs(loc_h.z - z1_g) <= 0.22:
                        lf_h, _, _, _ = frame_bvh.ray_cast(Vector((p_samp.x, p_samp.y, loc_h.z + 0.12)), Vector((0.0, 0.0, -1.0)), 0.35)
                        if lf_h is None or (loc_h.z - lf_h.z) > tol:
                            g_h = ((loc_h.z - lf_h.z) * 1000.0) if lf_h is not None else 999.0
                            _report_seam(
                                "head",
                                loc_h,
                                f"{gob.name}: window head frame leaves {g_h:.1f} mm unsealed gap below masonry lintel "
                                f"at ({loc_h.x:.2f}, {loc_h.y:.2f}, z={loc_h.z:.3f}m > {tol * 1000.0:.1f} mm max)",
                            )

        # ---- Check interior cladding / wainscot sliver gaps beside tagged straight window casings ----
        if window_frame_records:
            violations.extend(
                _audit_cladding_casing_gaps(window_frame_records, meshes, dg, cached_bms=bm_cache)
            )
    finally:
        for bm, _ in bm_cache.values():
            bm.free()

    return violations


def _is_tiny_hardware_island(ob: bpy.types.Object, bm: bmesh.types.BMesh, isl: dict) -> bool:
    """Return True for optional tiny lockstrike / hardware plates (`< 0.03 m`) tagged hardware."""
    d = isl["dims"]
    if max(float(d.x), float(d.y), float(d.z)) >= 0.030:
        return False
    if _arch_role(ob) == "hardware":
        return True
    faces = isl.get("faces") or []
    if not faces:
        return False
    hw_kw = ("hardware", "strike", "latch", "lock", "hinge_pin")
    for fi in faces:
        mi = bm.faces[fi].material_index
        if 0 <= mi < len(ob.material_slots):
            mat = ob.material_slots[mi].material
            if mat is not None and any(k in mat.name.lower() for k in hw_kw):
                return True
    return False


def audit_frame_integrity(
    objs,
    wall_objs=None,
    *,
    allow_split_glass: bool = True,
) -> list[str]:
    """Audit monolithic hard-surface integrity of EVERY window, curtain wall, hinged door frame,
    monolithic portal frame, skylight frame, and architectural louver wall vent.

    Hard QA Error gates:
    A. Stacked-Box Frame & Watertight Manifold Check:
       - Non-glass structural frame geometry on every window, curtain wall, hinged door frame,
         portal frame, skylight, and louver wall vent MUST form 1 single monolithic welded island
         (excluding enclosed glass panes when `allow_split_glass=True`, separately hinged door
         leaves, and optional `< 30 mm` lockstrike plates tagged `vf_arch_role == "hardware"`).
       - Multi-opening untagged meshes (e.g. grouped `Skylights`) cluster spatially (`margin=0.20`)
         using glass islands as bridges so each skylight/opening enforces `<= 1` frame island.
       - Every targeted monolithic `door_frame`, `window`, `wall_vent`, `portal_frame`, and
         `skylight` object MUST have `non_manifold_edges == 0` (0 boundary tears).
       - Every `portal_frame` with vertical jamb legs sitting adjacent to a floor/ground slab MUST
         ground cleanly (`min_z <= z_floor + 2.0 mm`, zero floating portal jambs).
    B. Louver Vent Tunnel & Blade-to-Jamb / Wall-Seal Check:
       - Casts BOTH straight front-to-back normal rays (`5x5`+ grid) AND angled rays along
         `±blade_pitch` (`±25°`, `±32°`, `±40°`) through every louver vent clear opening:
         flags any see-through hollow vent lacking recessed acoustic/weather plenum backing!
       - Checks louver blade-to-jamb gaps (`> 2.5 mm`) and vent-to-wall perimeter gaps (`> 2.0 mm`).
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    def _is_bay_door(ob: bpy.types.Object) -> bool:
        b_role = str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "").strip().lower()
        low = ob.name.lower()
        return (
            b_role in ("frame", "glass", "track")
            or ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_bay_door"))
            or any(k in low for k in ("baydoor", "bay_door", "garage_door"))
        )

    def _is_door_leaf(ob: bpy.types.Object) -> bool:
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        return (
            d_role in ("leaf", "leaf_glass")
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_door_leaf_glass"))
        )

    non_win_excl = (
        "table", "desk", "counter", "display", "pedestal", "cabinet", "shelf",
        "lamp", "light", "bulb", "neon", "sign", "vehicle", "car", "lift",
        "chair", "stool", "banquette", "umbrella", "wheel", "brake", "hvac",
        "palm", "botanical", "hedge", "street", "road", "sidewalk",
        "awning", "canopy", "marquee",
    )

    door_frame_obs: list[bpy.types.Object] = []
    window_obs: list[bpy.types.Object] = []
    vent_obs: list[bpy.types.Object] = []
    portal_frame_obs: list[bpy.types.Object] = []
    portal_grounding_set: set[bpy.types.Object] = set()
    skylight_obs: list[bpy.types.Object] = []

    for ob in meshes:
        low = ob.name.lower()
        role = _arch_role(ob)
        is_portal_explicit = (
            role == "portal_frame"
            or any(k in low for k in ("portal_frame", "bay_portal"))
        )
        if (_is_bay_door(ob) and not is_portal_explicit) or _is_door_leaf(ob):
            continue
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        w_role = str(ob.get("vf_window_role") or "").strip().lower()
        w_id = str(ob.get("vf_window_id") or "").strip()
        d_id = str(ob.get("vf_door_id") or "").strip()
        cls = str(ob.get("vf_detail_class") or "").strip().lower()

        if role in ("wall_vent", "louver_vent") or (
            any(k in low for k in ("louvervent", "wallvent", "louver_vent", "wall_vent", "louvre_vent"))
            and not any(ex in low for ex in ("hvac", "wheel", "brake", "trench", "grate"))
        ):
            vent_obs.append(ob)
            continue

        if (
            d_role == "frame"
            or bool(ob.get("vf_door_frame"))
            or (d_id and "frame" in low)
            or ("door" in low and "frame" in low)
        ):
            door_frame_obs.append(ob)
            continue

        if role == "skylight" or w_role == "skylight" or (
            "skylight" in low and not any(ex in low for ex in non_win_excl if ex != "light")
        ):
            skylight_obs.append(ob)
            continue

        if is_portal_explicit:
            portal_frame_obs.append(ob)
            portal_grounding_set.add(ob)
            continue

        if w_id or w_role in ("window", "curtain_wall"):
            window_obs.append(ob)
            continue

        if not any(ex in low for ex in non_win_excl):
            if cls == "glazing" or any(k in low for k in ("glaz", "window", "curtain", "storefront", "transom")):
                window_obs.append(ob)
                continue

        if bool(ob.get("vf_monolithic_frame")):
            portal_frame_obs.append(ob)

    if not door_frame_obs and not window_obs and not vent_obs and not portal_frame_obs and not skylight_obs:
        return []

    target_set = set(door_frame_obs) | set(window_obs) | set(vent_obs) | set(portal_frame_obs) | set(skylight_obs)

    # Optional wall BVH for louver vent wall-perimeter seal checks
    wall_bvh = None
    if vent_obs:
        if wall_objs is not None:
            wall_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in target_set]
        else:
            wall_cands = [o for o in meshes if o not in target_set and _is_wall_shell_candidate(o)]
        w_verts: list[Vector] = []
        w_tris: list[tuple[int, int, int]] = []
        for wob in wall_cands:
            bm_w = _world_bmesh(wob, dg=dg, evaluated=True)
            try:
                base = len(w_verts)
                w_verts.extend(v.co.copy() for v in bm_w.verts)
                for f in bm_w.faces:
                    if len(f.verts) >= 3:
                        v0 = base + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            w_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
            finally:
                bm_w.free()
        if w_tris:
            wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0)

    # Optional floor / site slab BVH for portal_frame vertical jamb grounding checks
    floor_bvh = None
    floor_tri_owner: list[str] = []
    if portal_grounding_set:
        floor_excl = (
            "roof", "ceiling", "parapet", "canopy", "marquee", "awning", "plinth",
            "pilaster", "coping", "door", "window", "glaz", "curtain", "vent", "louver",
            "hvac", "sign", "lamp", "light", "pole", "bulb", "neon", "bollard", "hydrant",
            "palm", "tree", "hedge", "botanical", "plant", "chair", "table", "stool",
            "bench", "vehicle", "car", "lift", "wheel", "brake", "umbrella", "trash",
            "bin", "cabinet", "shelf", "counter", "desk", "rack", "chest", "portal",
            "skylight", "banquette",
        )
        floor_kw = (
            "floor", "slab", "sidewalk", "apron", "road", "pavement", "ground",
            "plaza", "interior", "shell", "building", "foundation", "shop", "deck",
        )
        fl_verts: list[Vector] = []
        fl_tris: list[tuple[int, int, int]] = []
        for fob in meshes:
            if fob in target_set or _is_bay_door(fob) or _is_door_leaf(fob):
                continue
            frole = _arch_role(fob)
            fcls = str(fob.get("vf_detail_class") or "").strip().lower()
            flow = fob.name.lower()
            is_floor_cand = (
                frole in ("site_ground", "floor", "floor_slab", "slab", "wall_shell")
                or fcls == "site_ground"
                or (not any(ex in flow for ex in floor_excl) and any(k in flow for k in floor_kw))
            )
            if not is_floor_cand:
                continue
            bm_fl = _world_bmesh(fob, dg=dg, evaluated=True)
            try:
                ngons = [f for f in bm_fl.faces if len(f.verts) > 4]
                if ngons:
                    bmesh.ops.triangulate(bm_fl, faces=ngons)
                    bm_fl.verts.ensure_lookup_table()
                    bm_fl.edges.ensure_lookup_table()
                    bm_fl.faces.ensure_lookup_table()
                    bm_fl.normal_update()
                _, fl_isls = _connected_islands_data(bm_fl)
                v_map: dict[int, int] = {}
                for isl in fl_isls:
                    d_fl = isl["dims"]
                    if float(d_fl.x) < 0.80 or float(d_fl.y) < 0.80:
                        continue
                    for fi in isl["faces"]:
                        f = bm_fl.faces[fi]
                        if len(f.verts) < 3 or f.normal.z <= 0.85:
                            continue
                        f_ids = []
                        for v in f.verts:
                            mapped = v_map.get(v.index)
                            if mapped is None:
                                mapped = len(fl_verts)
                                v_map[v.index] = mapped
                                fl_verts.append(v.co.copy())
                            f_ids.append(mapped)
                        for k in range(1, len(f_ids) - 1):
                            fl_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                            floor_tri_owner.append(fob.name)
            finally:
                bm_fl.free()
        if fl_tris:
            floor_bvh = BVHTree.FromPolygons(fl_verts, fl_tris, epsilon=0.0)

    def _cluster_by_proximity(isls: list[dict], margin: float = 0.25) -> list[list[dict]]:
        n = len(isls)
        if n <= 1:
            return [isls] if isls else []
        parent = list(range(n))

        def _find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(n):
            for j in range(i + 1, n):
                if _aabb_overlap(isls[i]["lo"], isls[i]["hi"], isls[j]["lo"], isls[j]["hi"], margin=margin):
                    ri, rj = _find(i), _find(j)
                    if ri != rj:
                        parent[ri] = rj
        groups: dict[int, list[dict]] = {}
        for i in range(n):
            groups.setdefault(_find(i), []).append(isls[i])
        return list(groups.values())

    # ---- A. Monolithic Frame, Manifold & Portal Grounding Checks ----
    all_targets = (
        [(ob, "door_frame", True) for ob in door_frame_obs]
        + [
            (
                ob,
                "window",
                bool(
                    str(ob.get("vf_window_id") or "").strip()
                    or str(ob.get("vf_window_role") or "").strip()
                    or ob.get("vf_monolithic_frame")
                ),
            )
            for ob in window_obs
        ]
        + [(ob, "wall_vent", True) for ob in vent_obs]
        + [
            (
                ob,
                "portal_frame",
                bool(
                    ob.get("vf_monolithic_frame")
                    or str(ob.get("vf_opening_id") or "").strip()
                    or _arch_role(ob) == "portal_frame"
                ),
            )
            for ob in portal_frame_obs
        ]
        + [
            (
                ob,
                "skylight",
                bool(ob.get("vf_monolithic_frame") or str(ob.get("vf_opening_id") or "").strip()),
            )
            for ob in skylight_obs
        ]
    )

    for ob, kind, single_assembly in all_targets:
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            _, isls = _connected_islands_data(bm)
            if not isls:
                continue

            glass_ids = {isl["id"] for isl in isls if _is_glass_island(ob, bm, isl)}
            if kind in ("door_frame", "portal_frame"):
                frame_isls = [isl for isl in isls if not _is_tiny_hardware_island(ob, bm, isl)]
            elif allow_split_glass:
                frame_isls = [
                    isl for isl in isls
                    if isl["id"] not in glass_ids and not _is_tiny_hardware_island(ob, bm, isl)
                ]
            else:
                frame_isls = [isl for isl in isls if not _is_tiny_hardware_island(ob, bm, isl)]

            # Pure glass-only objects (`sc_role='glass'` with 0 frame islands) have nothing to flag here
            if len(frame_isls) > 1:
                if single_assembly:
                    violations.append(
                        f"{ob.name}: unwelded stacked-box {kind} ({len(frame_isls)} disconnected islands "
                        f"instead of 1 monolithic hard-surface frame)"
                    )
                else:
                    # Multi-opening untagged mesh (e.g. grouped Skylights / glazing): cluster spatially
                    # (including glass islands as bridges so jambs/curbs of one opening stay in one cluster)
                    clusters = _cluster_by_proximity(isls, margin=0.20)
                    frame_ids = {isl["id"] for isl in frame_isls}
                    require_glass_bridge = (kind == "skylight" and bool(glass_ids))
                    for cl in clusters:
                        if require_glass_bridge and not any(isl["id"] in glass_ids for isl in cl):
                            continue
                        cl_frame = [isl for isl in cl if isl["id"] in frame_ids]
                        if len(cl_frame) > 1:
                            cx = sum(isl["center"].x for isl in cl_frame) / len(cl_frame)
                            cy = sum(isl["center"].y for isl in cl_frame) / len(cl_frame)
                            violations.append(
                                f"{ob.name}: unwelded stacked-box {kind} at ({cx:.2f}, {cy:.2f}) "
                                f"({len(cl_frame)} disconnected islands instead of 1 monolithic hard-surface frame)"
                            )

            # (A2) Non-manifold / boundary tear check on every targeted monolithic frame/skylight/vent
            nm_edges = [e for e in bm.edges if len(e.link_faces) != 2]
            if nm_edges:
                sample_mids: list[str] = []
                seen_mids: set[tuple[float, float, float]] = set()
                for e in nm_edges:
                    m = (e.verts[0].co + e.verts[1].co) * 0.5
                    mk = (round(float(m.x), 2), round(float(m.y), 2), round(float(m.z), 2))
                    if mk not in seen_mids:
                        seen_mids.add(mk)
                        sample_mids.append(f"({m.x:.2f}, {m.y:.2f}, {m.z:.2f})")
                        if len(sample_mids) >= 3:
                            break
                violations.append(
                    f"{ob.name}: non-manifold boundary tear(s) on {kind} "
                    f"({len(nm_edges)} non-manifold edges, e.g. {', '.join(sample_mids)}; expected 0)"
                )

            # (A3) Portal frame vertical jamb grounding check (`min_z <= z_floor + 2.0 mm`)
            if ob in portal_grounding_set and floor_bvh is not None and len(bm.verts) >= 8:
                pts_p = [v.co.copy() for v in bm.verts]
                zs_p = [float(p.z) for p in pts_p]
                min_z_p = min(zs_p)
                max_z_p = max(zs_p)
                h_p = max_z_p - min_z_p
                if h_p >= 1.0:
                    u_meta_p = _parse_vec3_prop(ob.get("vf_opening_u_axis"))
                    n_meta_p = _parse_vec3_prop(ob.get("vf_opening_normal"))
                    oc_meta_p = _parse_vec3_prop(ob.get("vf_opening_center"))
                    if u_meta_p is not None and u_meta_p.length > 0.5:
                        u_dir_p = Vector((u_meta_p.x, u_meta_p.y, 0.0)).normalized()
                        if n_meta_p is not None and n_meta_p.length > 0.5:
                            n_dir_p = Vector((n_meta_p.x, n_meta_p.y, 0.0)).normalized()
                        else:
                            n_dir_p = Vector((-u_dir_p.y, u_dir_p.x, 0.0)).normalized()
                    else:
                        u_dir_p, n_dir_p = _principal_xy_axes(pts_p)

                    us_p = [p.dot(u_dir_p) for p in pts_p]
                    ds_p = [p.dot(n_dir_p) for p in pts_p]
                    u0_p, u1_p = min(us_p), max(us_p)
                    d0_p, d1_p = min(ds_p), max(ds_p)
                    w_p = u1_p - u0_p
                    has_left_leg = any(p.dot(u_dir_p) <= u0_p + 0.25 * w_p and p.z <= min_z_p + 0.15 for p in pts_p)
                    has_right_leg = any(p.dot(u_dir_p) >= u1_p - 0.25 * w_p and p.z <= min_z_p + 0.15 for p in pts_p)
                    if w_p >= 0.40 and has_left_leg and has_right_leg:
                        if oc_meta_p is not None:
                            oc_xy = Vector((oc_meta_p.x, oc_meta_p.y, 0.0))
                        else:
                            oc_xy = u_dir_p * (0.5 * (u0_p + u1_p)) + n_dir_p * (0.5 * (d0_p + d1_p))
                        wt_p = float(ob.get("vf_wall_thickness") or 0.25)
                        z_probe_p = min_z_p + min(0.35, 0.30 * h_p)
                        probe_off = max(0.5 * wt_p + 0.15, 0.5 * (d1_p - d0_p) + 0.12)
                        floor_hits: list[tuple[float, str]] = []
                        for p_xy in (oc_xy, oc_xy + n_dir_p * probe_off, oc_xy - n_dir_p * probe_off):
                            loc_fl, hn_fl, ti_fl, _ = floor_bvh.ray_cast(
                                Vector((p_xy.x, p_xy.y, z_probe_p)),
                                Vector((0.0, 0.0, -1.0)),
                                0.85,
                            )
                            if loc_fl is not None and hn_fl is not None and hn_fl.z > 0.70:
                                z_fl = float(loc_fl.z)
                                if z_fl <= min_z_p + 0.15:
                                    f_owner = (
                                        floor_tri_owner[ti_fl]
                                        if (ti_fl is not None and 0 <= ti_fl < len(floor_tri_owner))
                                        else "floor"
                                    )
                                    floor_hits.append((z_fl, f_owner))
                        if floor_hits:
                            z_floor_p, fl_owner = max(floor_hits, key=lambda x: x[0])
                            gap_fl = min_z_p - z_floor_p
                            if 0.002 < gap_fl <= 0.50:
                                violations.append(
                                    f"{ob.name}: portal_frame vertical jamb floats {gap_fl * 1000.0:.1f} mm "
                                    f"above floor slab '{fl_owner}' at ({oc_xy.x:.2f}, {oc_xy.y:.2f}) "
                                    f"(min_z={min_z_p:.4f}m vs z_floor={z_floor_p:.4f}m, > 2.0 mm max)"
                                )

            # ---- B. Louver Vent Tunnel, Blade-to-Jamb & Perimeter Seal Checks ----
            if kind == "wall_vent" and len(bm.verts) >= 8 and len(bm.faces) > 0:
                pts = [v.co.copy() for v in bm.verts]
                u_meta = _parse_vec3_prop(ob.get("vf_opening_u_axis"))
                n_meta = _parse_vec3_prop(ob.get("vf_opening_normal"))
                if u_meta is not None and u_meta.length > 0.5:
                    u_dir = Vector((u_meta.x, u_meta.y, 0.0)).normalized()
                    if n_meta is not None and n_meta.length > 0.5:
                        n_dir = Vector((n_meta.x, n_meta.y, 0.0)).normalized()
                    else:
                        n_dir = Vector((-u_dir.y, u_dir.x, 0.0)).normalized()
                else:
                    u_dir, n_dir = _principal_xy_axes(pts)

                us = [p.dot(u_dir) for p in pts]
                ds = [p.dot(n_dir) for p in pts]
                zs = [p.z for p in pts]
                u0, u1 = min(us), max(us)
                d0, d1 = min(ds), max(ds)
                z0, z1 = min(zs), max(zs)
                w = u1 - u0
                depth = d1 - d0
                h = z1 - z0
                if w < 0.14 or h < 0.14 or depth < 0.02:
                    continue

                bvh_v = BVHTree.FromBMesh(bm)
                u_c = 0.5 * (u0 + u1)
                d_c = 0.5 * (d0 + d1)
                z_c = 0.5 * (z0 + z1)

                # Determine actual inner clear opening inset (strictly inside outer perimeter jamb/sill/head bars)
                u_inset = min(max(0.065, 0.10 * w), 0.30 * w)
                z_inset = min(max(0.065, 0.14 * h), 0.30 * h)
                cu0, cu1 = u0 + u_inset, u1 - u_inset
                cz0, cz1 = z0 + z_inset, z1 - z_inset

                # (B1) Straight normal 5x9 grid AND angled ±blade_pitch rays through clear opening!
                # A real louver vent with solid recessed acoustic/weather plenum blocks 100% of both!
                straight_pass = 0
                straight_total = 0
                z_up = Vector((0.0, 0.0, 1.0))
                ray_len = depth + 0.24
                for ui in range(5):
                    u_p = cu0 + (ui / 4.0) * (cu1 - cu0)
                    for zi in range(9):
                        z_p = cz0 + (zi / 8.0) * (cz1 - cz0)
                        straight_total += 1
                        p_start = u_dir * u_p + n_dir * (d1 + 0.12) + z_up * z_p
                        loc, _, _, _ = bvh_v.ray_cast(p_start, -n_dir, ray_len)
                        if loc is None:
                            straight_pass += 1

                angled_pass = 0
                angled_total = 0
                pitch_hint = ob.get("vf_vent_blade_pitch_deg")
                angles_deg = (
                    (float(pitch_hint), -float(pitch_hint), 32.0, -32.0)
                    if pitch_hint is not None
                    else (25.0, -25.0, 32.0, -32.0, 40.0, -40.0)
                )
                seen_ang = sorted({round(a, 1) for a in angles_deg})
                span_n = depth + 0.12
                for ang in seen_ang:
                    rad = math.radians(ang)
                    rdir = (-n_dir * math.cos(rad) + z_up * math.sin(rad)).normalized()
                    dz_travel = (span_n / max(math.cos(rad), 0.25)) * math.sin(rad)
                    for ui in range(5):
                        u_p = cu0 + (ui / 4.0) * (cu1 - cu0)
                        for zi in range(5):
                            z_mid_p = cz0 + (zi / 4.0) * (cz1 - cz0)
                            z_entry = z_mid_p - 0.5 * dz_travel
                            z_exit = z_mid_p + 0.5 * dz_travel
                            # Only test angled rays whose entry AND exit both stay strictly inside clear opening!
                            if not (cz0 <= z_entry <= cz1 and cz0 <= z_exit <= cz1):
                                continue
                            angled_total += 1
                            p_mid_ray = u_dir * u_p + n_dir * d_c + z_up * z_mid_p
                            p_s = p_mid_ray - rdir * (0.5 * span_n / max(math.cos(rad), 0.25))
                            loc, _, _, _ = bvh_v.ray_cast(p_s, rdir, span_n / max(math.cos(rad), 0.25) + 0.04)
                            if loc is None:
                                angled_pass += 1

                if straight_pass > 0 or angled_pass > 0:
                    violations.append(
                        f"{ob.name}: see-through hollow louver vent lacking acoustic/weather plenum backing "
                        f"({straight_pass}/{straight_total} straight normal rays and "
                        f"{angled_pass}/{angled_total} angled rays passed cleanly through air)"
                    )

                # (B2) Blade-to-jamb horizontal gap check (`> 2.5 mm`)
                # Measure inner clear jamb U coordinates by probing near the exterior/interior open throat
                inner_u0_cands = []
                inner_u1_cands = []
                for f in bm.faces:
                    if len(f.verts) < 3:
                        continue
                    fn = f.normal
                    if fn.length < 0.5 or abs(fn.z) > 0.25:
                        continue
                    du_n = fn.dot(u_dir)
                    if abs(du_n) < 0.85:
                        continue
                    fc = f.calc_center_median()
                    if not (cz0 - 0.02 <= fc.z <= cz1 + 0.02):
                        continue
                    fu = fc.dot(u_dir)
                    if du_n > 0.85 and (u0 + 0.015) < fu < (u_c - 0.04):
                        inner_u0_cands.append(fu)
                    elif du_n < -0.85 and (u_c + 0.04) < fu < (u1 - 0.015):
                        inner_u1_cands.append(fu)

                if inner_u0_cands and inner_u1_cands:
                    inner_u0 = max(inner_u0_cands)
                    inner_u1 = min(inner_u1_cands)
                    if inner_u1 > inner_u0 + 0.08:
                        # Collect slanted louver blade face U bounds inside `[cz0, cz1]`
                        blade_us = []
                        for f in bm.faces:
                            if len(f.verts) < 3:
                                continue
                            fn = f.normal
                            if fn.length < 0.5:
                                continue
                            # Slanted louver blades have pitched normals (`0.18 < |n.z| < 0.94`) & minimal U component
                            if 0.18 < abs(fn.z) < 0.94 and abs(fn.dot(u_dir)) < 0.25:
                                fc = f.calc_center_median()
                                if cz0 - 0.02 <= fc.z <= cz1 + 0.02 and inner_u0 - 0.04 <= fc.dot(u_dir) <= inner_u1 + 0.04:
                                    blade_us.extend(v.co.dot(u_dir) for v in f.verts)
                        if blade_us:
                            bu0, bu1 = min(blade_us), max(blade_us)
                            gap_bl = max(bu0 - inner_u0, inner_u1 - bu1)
                            if gap_bl > 0.0025:
                                violations.append(
                                    f"{ob.name}: louver blade-to-jamb gap of {gap_bl * 1000.0:.1f} mm (> 2.5 mm max; "
                                    f"blades_u=[{bu0:.3f},{bu1:.3f}] vs inner_jamb=[{inner_u0:.3f},{inner_u1:.3f}])"
                                )

                # (B3) Vent-to-wall perimeter cutout seal check (`<= 2.0 mm`)
                if wall_bvh is not None:
                    p_mid = u_dir * u_c + n_dir * d_c + z_up * z_c
                    max_r = max(w, h) * 1.2 + 0.4
                    for side_lbl, r_vec, bound_val, is_max in (
                        ("left", -u_dir, u0, False),
                        ("right", u_dir, u1, True),
                    ):
                        loc_w, hn_w, _, _ = wall_bvh.ray_cast(p_mid, r_vec, max_r)
                        if loc_w is not None and hn_w is not None and abs(hn_w.z) < 0.45 and abs(hn_w.dot(r_vec)) > 0.65:
                            wu = loc_w.dot(u_dir)
                            if abs(wu - bound_val) <= 0.20:
                                gap_w = (bound_val - wu) if not is_max else (wu - bound_val)
                                if gap_w > 0.002:
                                    violations.append(
                                        f"{ob.name}: louver vent {side_lbl} perimeter leaves {gap_w * 1000.0:.1f} mm "
                                        f"exposed wall cutout gap (> 2.0 mm max)"
                                    )
                    for side_lbl, r_vec, bound_val, is_max in (
                        ("sill", -z_up, z0, False),
                        ("head", z_up, z1, True),
                    ):
                        loc_w, hn_w, _, _ = wall_bvh.ray_cast(p_mid, r_vec, max_r)
                        if loc_w is not None and hn_w is not None and abs(hn_w.z) > 0.70:
                            wz = loc_w.z
                            if abs(wz - bound_val) <= 0.20:
                                gap_w = (bound_val - wz) if not is_max else (wz - bound_val)
                                if gap_w > 0.002:
                                    violations.append(
                                        f"{ob.name}: louver vent {side_lbl} perimeter leaves {gap_w * 1000.0:.1f} mm "
                                        f"exposed wall cutout gap (> 2.0 mm max)"
                                    )
        finally:
            bm.free()

    return violations


def _parse_meta_prop(raw) -> dict:
    import json

    if raw is None:
        return {}
    if isinstance(raw, str):
        try:
            val = json.loads(raw)
            return val if isinstance(val, dict) else {}
        except Exception:
            return {}
    if hasattr(raw, "to_dict"):
        try:
            return dict(raw.to_dict())
        except Exception:
            pass
    if isinstance(raw, dict):
        return dict(raw)
    try:
        return {k: raw[k] for k in raw.keys()}
    except Exception:
        return {}


def _bay_door_id(ob: bpy.types.Object) -> str:
    for k in ("vf_bay_door_id", "vf_opening_name", "vf_opening_id"):
        v = str(ob.get(k) or "").strip()
        if v:
            return v
    name = ob.name
    for suf in ("_Armature", "_Frame", "_Glass", "_TrackAndOpener", "_Track", "_Opener"):
        if name.endswith(suf):
            return name[:-len(suf)]
    return name


def _bay_role(ob: bpy.types.Object) -> str:
    for k in ("vf_bay_role", "vf_bay_door_part"):
        v = str(ob.get(k) or "").strip().lower()
        if v:
            return v
    if ob.type == "ARMATURE":
        return "armature"
    low = ob.name.lower()
    if "glass" in low or str(ob.get("sc_role") or "").lower() == "glass":
        return "glass"
    if "track" in low or "opener" in low:
        return "track"
    if "frame" in low or "panel" in low:
        return "frame"
    return ""


def _point_outside_aabb_dist(p, lo, hi) -> float:
    dx = max(0.0, lo.x - p.x, p.x - hi.x)
    dy = max(0.0, lo.y - p.y, p.y - hi.y)
    dz = max(0.0, lo.z - p.z, p.z - hi.z)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _min_point_cloud_dist(pts_a: list, pts_b: list) -> float:
    """Fast exact minimum 3D Euclidean distance between two point clouds using KDTree."""
    from mathutils.kdtree import KDTree

    if not pts_a or not pts_b:
        return 0.0
    kd = KDTree(len(pts_a))
    for i, p in enumerate(pts_a):
        kd.insert(p, i)
    kd.balance()
    best = math.inf
    for p in pts_b:
        _, _, d = kd.find(p)
        if d < best:
            best = d
            if best <= 1e-5:
                return 0.0
    return best


def audit_sectional_doors(
    armatures,
    wall_objs=None,
    floor_z: float = 0.0,
    all_objs=None,
) -> list[str]:
    """Audit animated bendable sectional bay door armatures via ACTUAL Blender depsgraph evaluation
    across `t = 0.0, 0.25, 0.50, 0.75, 1.0`.

    Hard QA Error gates:
    - Glass/Frame meshes must have an active `ARMATURE` modifier pointing to the door armature,
      matching deform bone vertex groups, and zero unweighted vertices.
    - Evaluated Glass panel vertices must stay within `<= 6 mm` of their corresponding evaluated
      Frame panel bounding box at ALL 5 frames (catches frozen/detached glass immediately!).
    - Adjacent evaluated Frame panel islands must stay within `<= 12 mm` minimum 3D distance at
      ALL 5 frames (catches exploded/floating panels immediately!).
    - Every panel must track within `<= 30 mm` of the track centerline (`vf_bay_track_points`
      polyline or track mesh BVH).
    - Zero floor/header daylight gap when closed (`t=0.0`), constant rigid panel chord, unbroken
      bone hinge continuity, and zero wall/truss clipping.
    """
    from mathutils import Vector

    arms = [a for a in (armatures or []) if a is not None and a.type == "ARMATURE" and a.data is not None]
    if not arms:
        return []

    scene_meshes = [
        o for o in (all_objs if all_objs is not None else bpy.context.scene.objects)
        if o is not None and o.type == "MESH" and o.data is not None
    ]

    sc = bpy.context.scene
    orig_frame = sc.frame_current
    orig_subframe = sc.frame_subframe
    violations: list[str] = []

    # Build optional wall BVH (caller-supplied architectural shells / trusses)
    wall_bvh = None
    if wall_objs:
        dg0 = bpy.context.evaluated_depsgraph_get()
        w_verts: list[Vector] = []
        w_tris: list[tuple[int, int, int]] = []
        for wob in wall_objs:
            if wob is None or wob.type != "MESH" or wob.data is None:
                continue
            low = wob.name.lower()
            if any(k in low for k in ("baydoor", "bay_door", "track", "opener")):
                continue
            bm_w = _world_bmesh(wob, dg=dg0, evaluated=True)
            try:
                base = len(w_verts)
                w_verts.extend(v.co.copy() for v in bm_w.verts)
                for f in bm_w.faces:
                    if len(f.verts) >= 3:
                        v0 = base + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            w_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
            finally:
                bm_w.free()
        if w_tris:
            wall_bvh = BVHTree.FromPolygons(w_verts, w_tris, epsilon=0.0)

    try:
        for arm in arms:
            bid = _bay_door_id(arm)
            meta = _parse_meta_prop(arm.get("vf_bay_door_meta_json") or arm.get("vf_bay_door_meta"))
            if "z_floor" not in meta and arm.get("vf_z_floor") is not None:
                meta["z_floor"] = float(arm.get("vf_z_floor"))
            if "z_bay_top" not in meta and arm.get("vf_z_head") is not None:
                meta["z_bay_top"] = float(arm.get("vf_z_head"))
            if "panel_height" not in meta:
                ph_raw = arm.get("vf_bay_panel_height") or arm.get("vf_panel_height")
                if ph_raw is not None:
                    meta["panel_height"] = float(ph_raw)

            # Discover ALL associated bay-door meshes (both rigged via ARMATURE modifier AND
            # un-rigged/detached meshes matching `vf_bay_door_id` / name prefix so missing modifiers are caught!),
            # strictly skipping fixed masonry surrounds such as `vf_arch_role == "portal_frame"`.
            assoc_meshes: list[bpy.types.Object] = []
            seen_assoc: set[bpy.types.Object] = set()
            for o in scene_meshes:
                if _arch_role(o) in (
                    "portal_frame", "wall_shell", "plinth", "parapet_coping",
                    "parapet_step", "trim_belt", "wall_vent", "skylight", "canopy",
                ) and not str(o.get("vf_bay_role") or o.get("vf_bay_door_part") or "").strip():
                    continue
                has_arm_mod = any(md.type == "ARMATURE" and md.object == arm for md in o.modifiers)
                id_match = (bid and _bay_door_id(o) == bid)
                if has_arm_mod or id_match:
                    if o not in seen_assoc:
                        assoc_meshes.append(o)
                        seen_assoc.add(o)

            frame_obs: list[bpy.types.Object] = []
            glass_obs: list[bpy.types.Object] = []
            track_obs: list[bpy.types.Object] = []
            for o in assoc_meshes:
                r = _bay_role(o)
                if r == "glass":
                    glass_obs.append(o)
                elif r == "track":
                    track_obs.append(o)
                else:
                    frame_obs.append(o)

            skinned_targets = frame_obs + glass_obs
            if not skinned_targets:
                violations.append(f"{arm.name}: sectional door armature has 0 associated panel meshes")
                continue

            panel_bones = [
                b.name for b in arm.data.bones
                if b.use_deform and b.name.lower() != "root"
            ]
            # Sort panel bones bottom-to-top by rest head Z
            panel_bones.sort(key=lambda bn: (arm.matrix_world @ arm.data.bones[bn].head_local).z)
            if not panel_bones:
                violations.append(f"{arm.name}: sectional door armature has 0 deform panel bones")
                continue
            panel_bone_set = set(panel_bones)

            # Verify active ARMATURE modifier + matching vertex groups on BOTH Frame & Glass meshes
            for mob in skinned_targets:
                role_lbl = "glass" if mob in glass_obs else "frame"
                active_mod = next(
                    (
                        md for md in mob.modifiers
                        if md.type == "ARMATURE"
                        and md.object == arm
                        and getattr(md, "use_vertex_groups", True)
                        and (md.show_viewport or md.show_render)
                    ),
                    None,
                )
                if active_mod is None:
                    violations.append(
                        f"{mob.name}: sectional bay door {role_lbl} mesh lacks an active ARMATURE modifier "
                        f"bound to '{arm.name}' (causes frozen/detached {role_lbl})"
                    )
                vg_names = {g.name for g in mob.vertex_groups}
                matched_vgs = vg_names & panel_bone_set
                if not matched_vgs:
                    violations.append(
                        f"{mob.name}: sectional bay door {role_lbl} mesh has 0 vertex groups matching "
                        f"panel bones of '{arm.name}' (expected subset of {panel_bones})"
                    )
                else:
                    valid_gids = {mob.vertex_groups[bn].index for bn in matched_vgs}
                    unweighted = sum(
                        1 for v in mob.data.vertices
                        if not any(g.group in valid_gids and g.weight > 0.1 for g in v.groups)
                    )
                    if unweighted > 0:
                        violations.append(
                            f"{mob.name}: sectional bay door {role_lbl} mesh has {unweighted} unweighted "
                            f"vertices not bound to any panel bone of '{arm.name}'"
                        )

            # Build track centerline polyline (`vf_bay_track_points`) OR track mesh BVH fallback
            track_pts = _parse_points_prop(arm.get("vf_bay_track_points"))
            if not track_pts:
                for tob in track_obs:
                    track_pts = _parse_points_prop(tob.get("vf_bay_track_points"))
                    if track_pts:
                        break
            track_bvh = None
            if not track_pts and track_obs:
                dg_tr = bpy.context.evaluated_depsgraph_get()
                t_verts: list[Vector] = []
                t_tris: list[tuple[int, int, int]] = []
                for tob in track_obs:
                    bm_t = _world_bmesh(tob, dg=dg_tr, evaluated=True)
                    try:
                        base = len(t_verts)
                        t_verts.extend(v.co.copy() for v in bm_t.verts)
                        for f in bm_t.faces:
                            if len(f.verts) >= 3:
                                v0 = base + f.verts[0].index
                                for k in range(1, len(f.verts) - 1):
                                    t_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                    finally:
                        bm_t.free()
                if t_tris:
                    track_bvh = BVHTree.FromPolygons(t_verts, t_tris, epsilon=0.0)

            # Discover Open action (`vf_bay_open_action`, direct action, or NLA strip) — Blender 5.2/5.3 Slotted Actions safe
            ad = arm.animation_data
            open_act = None
            f_start, f_end = 1.0, 60.0
            pref_act_name = str(arm.get("vf_bay_open_action") or "").strip()
            if pref_act_name and pref_act_name in bpy.data.actions:
                open_act = bpy.data.actions[pref_act_name]
                fr = open_act.frame_range
                if fr[1] > fr[0]:
                    f_start, f_end = float(fr[0]), float(fr[1])
            if open_act is None and ad is not None:
                if ad.action is not None and "close" not in ad.action.name.lower():
                    open_act = ad.action
                    fr = open_act.frame_range
                    if fr[1] > fr[0]:
                        f_start, f_end = float(fr[0]), float(fr[1])
                if open_act is None and ad.nla_tracks:
                    for tr in ad.nla_tracks:
                        for st in tr.strips:
                            if st.action is None:
                                continue
                            if "open" in st.action.name.lower() or "open" in st.name.lower():
                                open_act = st.action
                                f_start = float(st.action_frame_start)
                                f_end = float(st.action_frame_end)
                                break
                        if open_act is not None:
                            break
                    if open_act is None:
                        for tr in ad.nla_tracks:
                            for st in tr.strips:
                                if st.action is not None:
                                    open_act = st.action
                                    f_start = float(st.action_frame_start)
                                    f_end = float(st.action_frame_end)
                                    break
                            if open_act is not None:
                                break

            saved_act = ad.action if ad else None
            saved_slot = getattr(ad, "action_slot", None) if ad else None
            saved_use_nla = ad.use_nla if ad else None
            saved_pose = {
                pb.name: (
                    pb.location.copy(),
                    pb.rotation_quaternion.copy(),
                    pb.rotation_euler.copy(),
                    pb.scale.copy(),
                )
                for pb in arm.pose.bones
            }

            try:
                if open_act is not None:
                    if ad is None:
                        ad = arm.animation_data_create()
                    ad.use_nla = False
                    ad.action = open_act
                    slots = getattr(open_act, "slots", None)
                    if slots is not None and hasattr(ad, "action_slot"):
                        for sl in slots:
                            if getattr(sl, "target_id_type", "") == "OBJECT":
                                try:
                                    ad.action_slot = sl
                                    break
                                except Exception:
                                    pass

                # Precompute rigid vertex-group membership per panel bone on each frame/glass mesh
                vg_verts: dict[tuple[str, str], list[int]] = {}
                for mob in skinned_targets:
                    for bn in panel_bones:
                        vg = mob.vertex_groups.get(bn)
                        if vg is None:
                            continue
                        gi = vg.index
                        vids = [
                            v.index for v in mob.data.vertices
                            if any(g.group == gi and g.weight > 0.5 for g in v.groups)
                        ]
                        if vids:
                            vg_verts[(mob.name, bn)] = vids

                base_panel_h: dict[str, float] = {}
                base_hinge_gaps: list[float] = []
                closed_min_z = None
                open_min_z = None
                # Track per-error dedup so we report worst violation cleanly across 5 frames
                reported_glass_drift: dict[str, tuple[float, float]] = {}
                reported_panel_sep: dict[str, tuple[float, float]] = {}
                reported_track_dev: dict[str, tuple[float, float]] = {}

                # Evaluate ALL 5 required keyframes across open travel!
                eval_fracs = (0.0, 0.25, 0.50, 0.75, 1.0) if open_act is not None else (0.0,)
                for frac in eval_fracs:
                    if open_act is not None:
                        frame_f = f_start + frac * (f_end - f_start)
                        sc.frame_set(int(math.floor(frame_f)), subframe=frame_f - math.floor(frame_f))
                    bpy.context.view_layer.update()
                    dg = bpy.context.evaluated_depsgraph_get()
                    eval_arm = arm.evaluated_get(dg)

                    # Read evaluated bone world endpoints
                    bone_heads: dict[str, Vector] = {}
                    bone_tails: dict[str, Vector] = {}
                    for bn in panel_bones:
                        pb = eval_arm.pose.bones.get(bn)
                        if pb is None:
                            continue
                        bone_heads[bn] = eval_arm.matrix_world @ pb.head
                        bone_tails[bn] = eval_arm.matrix_world @ pb.tail

                    # Measure evaluated mesh world vertices per panel for Frame & Glass separately
                    all_min_z = math.inf
                    all_max_z = -math.inf
                    panel_spans: dict[str, list[float]] = {bn: [] for bn in panel_bones}
                    frame_panel_pts: dict[str, list[Vector]] = {bn: [] for bn in panel_bones}
                    glass_panel_pts: dict[str, list[Vector]] = {bn: [] for bn in panel_bones}
                    unassigned_glass_pts: list[Vector] = []
                    clip_verts: list[Vector] = []
                    clip_tris: list[tuple[int, int, int]] = []

                    for mob in skinned_targets:
                        is_glass = mob in glass_obs
                        ev_m = mob.evaluated_get(dg)
                        me = ev_m.to_mesh()
                        try:
                            mw = mob.matrix_world
                            w_pts = [mw @ v.co for v in me.vertices]
                            if w_pts:
                                all_min_z = min(all_min_z, min(p.z for p in w_pts))
                                all_max_z = max(all_max_z, max(p.z for p in w_pts))
                            matched_any_bn = False
                            for bn in panel_bones:
                                vids = vg_verts.get((mob.name, bn))
                                if not vids:
                                    continue
                                matched_any_bn = True
                                pts_bn = [w_pts[vi] for vi in vids if vi < len(w_pts)]
                                if is_glass:
                                    glass_panel_pts[bn].extend(pts_bn)
                                else:
                                    frame_panel_pts[bn].extend(pts_bn)
                                if bn in bone_heads and pts_bn:
                                    axis = bone_tails[bn] - bone_heads[bn]
                                    if axis.length >= 1e-6:
                                        axis_n = axis.normalized()
                                        projs = [p.dot(axis_n) for p in pts_bn]
                                        panel_spans[bn].append(max(projs) - min(projs))
                            if is_glass and not matched_any_bn and w_pts:
                                unassigned_glass_pts.extend(w_pts)

                            if wall_bvh is not None and w_pts:
                                c_mob = sum(w_pts, Vector((0.0, 0.0, 0.0))) / len(w_pts)
                                base_v = len(clip_verts)
                                for p in w_pts:
                                    d_vec = p - c_mob
                                    d_len = d_vec.length
                                    if d_len > 0.025:
                                        clip_verts.append(p - d_vec * (0.020 / d_len))
                                    else:
                                        clip_verts.append(p)
                                for poly in me.polygons:
                                    vs = poly.vertices
                                    if len(vs) >= 3:
                                        for k in range(1, len(vs) - 1):
                                            clip_tris.append((base_v + vs[0], base_v + vs[k], base_v + vs[k + 1]))
                        finally:
                            ev_m.to_mesh_clear()

                    # Compute evaluated Frame panel bounding boxes
                    frame_panel_aabb: dict[str, tuple[Vector, Vector]] = {}
                    for bn in panel_bones:
                        fpts = frame_panel_pts[bn]
                        if fpts:
                            flo = Vector((min(p.x for p in fpts), min(p.y for p in fpts), min(p.z for p in fpts)))
                            fhi = Vector((max(p.x for p in fpts), max(p.y for p in fpts), max(p.z for p in fpts)))
                            frame_panel_aabb[bn] = (flo, fhi)

                    # CHECK 1: Evaluated Glass vertices vs corresponding evaluated Frame panel AABB (`<= 6 mm`)
                    for bn in panel_bones:
                        gpts = glass_panel_pts[bn]
                        if not gpts or bn not in frame_panel_aabb:
                            continue
                        flo, fhi = frame_panel_aabb[bn]
                        max_drift = max(_point_outside_aabb_dist(p, flo, fhi) for p in gpts)
                        if max_drift > 0.006:
                            prev = reported_glass_drift.get(bn)
                            if prev is None or max_drift > prev[0]:
                                reported_glass_drift[bn] = (max_drift, frac)

                    if unassigned_glass_pts and frame_panel_aabb:
                        # Glass mesh had no bone vgroups -> check against nearest frame panel AABB
                        aabbs = list(frame_panel_aabb.values())
                        max_u_drift = max(
                            min(_point_outside_aabb_dist(p, flo, fhi) for flo, fhi in aabbs)
                            for p in unassigned_glass_pts
                        )
                        if max_u_drift > 0.006:
                            prev = reported_glass_drift.get("__unweighted_glass__")
                            if prev is None or max_u_drift > prev[0]:
                                reported_glass_drift["__unweighted_glass__"] = (max_u_drift, frac)

                    # CHECK 2: Adjacent evaluated Frame panel island separation (`<= 12 mm`)
                    for idx in range(len(panel_bones) - 1):
                        b0, b1 = panel_bones[idx], panel_bones[idx + 1]
                        pts0 = frame_panel_pts.get(b0) or []
                        pts1 = frame_panel_pts.get(b1) or []
                        if pts0 and pts1:
                            min_sep = _min_point_cloud_dist(pts0, pts1)
                            if min_sep > 0.012:
                                pair_key = f"{b0}->{b1}"
                                prev = reported_panel_sep.get(pair_key)
                                if prev is None or min_sep > prev[0]:
                                    reported_panel_sep[pair_key] = (min_sep, frac)

                    # CHECK 3: Panel deviation from track centerline (`<= 30 mm`)
                    if track_pts or track_bvh is not None:
                        for bn in panel_bones:
                            fpts = frame_panel_pts.get(bn) or []
                            if not fpts:
                                continue
                            if track_pts:
                                # Compare panel centroid & head/tail against track centerline polyline
                                # Determine door horizontal span axis from panel width at rest/eval
                                flo, fhi = frame_panel_aabb[bn]
                                p_cen = (flo + fhi) * 0.5
                                # Project out lateral door-width axis if track_pts sits along door center X/Y
                                tr_c = sum(track_pts, Vector((0.0, 0.0, 0.0))) / len(track_pts)
                                # If track_pts is near panel center, use full 3D distance to polyline
                                dev = _dist_point_to_polyline(p_cen, track_pts)
                                if bn in bone_heads and bn in bone_tails:
                                    # Also check hinge endpoints (rollers sit at panel ends!)
                                    d_h = _dist_point_to_polyline(bone_heads[bn], track_pts)
                                    d_t = _dist_point_to_polyline(bone_tails[bn], track_pts)
                                    dev = min(dev, max(d_h, d_t))
                                if dev > 0.030:
                                    prev = reported_track_dev.get(bn)
                                    if prev is None or dev > prev[0]:
                                        reported_track_dev[bn] = (dev, frac)
                            elif track_bvh is not None:
                                # Check panel outermost side-edge points (where track rollers ride!) against track mesh BVH
                                flo, fhi = frame_panel_aabb[bn]
                                d_span = fhi - flo
                                if d_span.x >= d_span.y:
                                    # Door spans X; rollers are at min X and max X edges
                                    side_a = [p for p in fpts if p.x <= flo.x + 0.03]
                                    side_b = [p for p in fpts if p.x >= fhi.x - 0.03]
                                else:
                                    side_a = [p for p in fpts if p.y <= flo.y + 0.03]
                                    side_b = [p for p in fpts if p.y >= fhi.y - 0.03]
                                side_dists = []
                                for spts in (side_a, side_b):
                                    if not spts:
                                        continue
                                    # Closest vertex on this panel's roller edge to the track mesh
                                    best_s = math.inf
                                    step = max(1, len(spts) // 24)
                                    for sp in spts[::step]:
                                        _, _, _, d_tr = track_bvh.find_nearest(sp)
                                        if d_tr is not None and d_tr < best_s:
                                            best_s = d_tr
                                    if best_s < math.inf:
                                        side_dists.append(best_s)
                                # Roller stem/bracket width between panel outer stile and C-channel rail is typically 25-65mm,
                                # so flag clear derailment (`> 85mm` from raw track mesh BVH, or `> 30mm` from explicit track centerline)
                                if side_dists:
                                    dev_raw = max(side_dists)
                                    if dev_raw > 0.085:
                                        prev = reported_track_dev.get(bn)
                                        if prev is None or dev_raw > prev[0]:
                                            reported_track_dev[bn] = (dev_raw, frac)

                    if frac == 0.0:
                        closed_min_z = all_min_z
                        z_fl = float(meta.get("z_floor", floor_z))
                        if all_min_z > z_fl + 0.015:
                            violations.append(
                                f"{arm.name}: closed sectional door leaves {(all_min_z - z_fl) * 1000:.1f} mm "
                                f"floor daylight gap (min_z={all_min_z:.4f} vs floor_z={z_fl:.4f})"
                            )
                        elif all_min_z < z_fl - 0.025:
                            violations.append(
                                f"{arm.name}: closed sectional door penetrates floor by "
                                f"{(z_fl - all_min_z) * 1000:.1f} mm (min_z={all_min_z:.4f} vs floor_z={z_fl:.4f})"
                            )
                        if "z_bay_top" in meta and meta["z_bay_top"] is not None:
                            z_top = float(meta["z_bay_top"])
                            if all_max_z < z_top - 0.010:
                                violations.append(
                                    f"{arm.name}: closed sectional door leaves {(z_top - all_max_z) * 1000:.1f} mm "
                                    f"header daylight gap (max_z={all_max_z:.4f} vs z_bay_top={z_top:.4f})"
                                )
                        for bn in panel_bones:
                            if panel_spans[bn]:
                                base_panel_h[bn] = max(panel_spans[bn])
                                if meta.get("panel_height") is not None:
                                    exp_h = float(meta["panel_height"])
                                    if abs(base_panel_h[bn] - exp_h) > 0.025:
                                        violations.append(
                                            f"{arm.name} ({bn}): panel height {base_panel_h[bn]:.4f}m "
                                            f"mismatches track spec panel_height={exp_h:.4f}m"
                                        )
                        for idx in range(len(panel_bones) - 1):
                            b0, b1 = panel_bones[idx], panel_bones[idx + 1]
                            if b0 in bone_tails and b1 in bone_heads:
                                base_hinge_gaps.append((bone_tails[b0] - bone_heads[b1]).length)
                    else:
                        if frac == 1.0:
                            open_min_z = all_min_z
                        for bn in panel_bones:
                            if bn in base_panel_h and panel_spans[bn]:
                                cur_h = max(panel_spans[bn])
                                dh = abs(cur_h - base_panel_h[bn])
                                if dh > 0.008:
                                    violations.append(
                                        f"{arm.name} ({bn}): panel height deformed by {dh * 1000:.1f} mm "
                                        f"at t={frac:.2f} (base={base_panel_h[bn]:.4f}m, cur={cur_h:.4f}m)"
                                    )
                        for idx in range(len(panel_bones) - 1):
                            b0, b1 = panel_bones[idx], panel_bones[idx + 1]
                            if b0 in bone_tails and b1 in bone_heads and idx < len(base_hinge_gaps):
                                cur_gap = (bone_tails[b0] - bone_heads[b1]).length
                                if abs(cur_gap - base_hinge_gaps[idx]) > 0.010:
                                    violations.append(
                                        f"{arm.name} ({b0}->{b1}): bone hinge discontinuity of "
                                        f"{abs(cur_gap - base_hinge_gaps[idx]) * 1000:.1f} mm at t={frac:.2f}"
                                    )

                    if wall_bvh is not None and clip_tris:
                        door_bvh = BVHTree.FromPolygons(clip_verts, clip_tris, epsilon=0.0)
                        if door_bvh.overlap(wall_bvh):
                            violations.append(
                                f"{arm.name}: sectional door panels clip into masonry/truss at t={frac:.2f}"
                            )

                for bn, (drift, frac) in reported_glass_drift.items():
                    violations.append(
                        f"{arm.name} ({bn}): evaluated glass panel drifted {drift * 1000.0:.1f} mm outside "
                        f"evaluated frame panel bbox at t={frac:.2f} (> 6.0 mm max — frozen/detached glass)"
                    )
                for pair_key, (sep, frac) in reported_panel_sep.items():
                    violations.append(
                        f"{arm.name} ({pair_key}): adjacent evaluated frame panels separated by "
                        f"{sep * 1000.0:.1f} mm at t={frac:.2f} (> 12.0 mm max — exploded/floating panels)"
                    )
                for bn, (dev, frac) in reported_track_dev.items():
                    lim_mm = 30.0 if track_pts else 85.0
                    violations.append(
                        f"{arm.name} ({bn}): panel deviated {dev * 1000.0:.1f} mm from bay door track "
                        f"at t={frac:.2f} (> {lim_mm:.0f} mm max — off-track / exploded panel)"
                    )

                if open_act is not None and closed_min_z is not None and open_min_z is not None:
                    if (open_min_z - closed_min_z) < 0.20:
                        violations.append(
                            f"{arm.name}: Open action '{open_act.name}' produced only "
                            f"{(open_min_z - closed_min_z):.3f} m vertical travel (< 0.20 m)"
                        )
            finally:
                if ad is not None:
                    ad.action = saved_act
                    if hasattr(ad, "action_slot"):
                        try:
                            ad.action_slot = saved_slot
                        except Exception:
                            pass
                    if saved_use_nla is not None:
                        ad.use_nla = saved_use_nla
                for bname, (loc, q, eul, scl) in saved_pose.items():
                    pb = arm.pose.bones.get(bname)
                    if pb is not None:
                        pb.location = loc
                        pb.rotation_quaternion = q
                        pb.rotation_euler = eul
                        pb.scale = scl
    finally:
        sc.frame_set(orig_frame, subframe=orig_subframe)
        bpy.context.view_layer.update()

    return violations


def audit_pipe_and_lamp_joints(objs) -> list[str]:
    """Audit streetlight / lamp arm tubes vs vertical poles and `sc_role='neon'` LED diffusers.

    Detects:
    - Arm/pipe tubes penetrating into or protruding below `sc_role='neon'` LED diffuser lenses.
    - Cantilevered lamp/pipe arms exiting through the back face of vertical poles or stabbing
      through the pole centerline without an outer-wall socket/collar.
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []
    neon_objs = [
        o for o in meshes
        if str(o.get("sc_role") or "").lower() == "neon" or bool(o.get("vf_is_bulb"))
    ]
    neon_set = set(neon_objs)

    pipe_kw = (
        "street", "lamp", "light", "pole", "post", "luminaire", "pipe", "arm",
        "hardware", "fixture", "sconce", "lantern", "pendant",
    )
    pipe_excl = ("monument", "pylon", "marquee", "canopy", "road", "sidewalk")
    pipe_objs = [
        o for o in meshes
        if o not in neon_set
        and (
            bool(o.get("vf_pipe_arm"))
            or bool(o.get("vf_lamp_pole"))
            or (
                any(k in o.name.lower() for k in pipe_kw)
                and not any(ex in o.name.lower() for ex in pipe_excl)
            )
        )
    ]
    if not pipe_objs:
        return []

    # Cache world BMesh + islands for pipe_objs and overlapping neon_objs
    pipe_data = {}
    neon_data = {}
    try:
        for ob in pipe_objs:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            _, isls = _connected_islands_data(bm)
            lo = Vector((min(i["lo"].x for i in isls), min(i["lo"].y for i in isls), min(i["lo"].z for i in isls))) if isls else Vector()
            hi = Vector((max(i["hi"].x for i in isls), max(i["hi"].y for i in isls), max(i["hi"].z for i in isls))) if isls else Vector()
            pipe_data[ob] = (bm, isls, lo, hi)

        for nob in neon_objs:
            corners = [nob.matrix_world @ Vector(c) for c in nob.bound_box]
            nlo = Vector((min(c.x for c in corners), min(c.y for c in corners), min(c.z for c in corners)))
            nhi = Vector((max(c.x for c in corners), max(c.y for c in corners), max(c.z for c in corners)))
            if any(_aabb_overlap(nlo, nhi, p_lo, p_hi, margin=0.02) for _, _, p_lo, p_hi in pipe_data.values()):
                bm = _world_bmesh(nob, dg=dg, evaluated=True)
                _, isls = _connected_islands_data(bm)
                neon_data[nob] = (bm, isls, nlo, nhi)

        # ---- 1. Pipe / lamp arm vs LED diffuser lens penetration ----
        reported_lens = set()
        for pob, (bm_p, p_isls, p_lo, p_hi) in pipe_data.items():
            for nob, (bm_n, n_isls, n_lo, n_hi) in neon_data.items():
                if not _aabb_overlap(p_lo, p_hi, n_lo, n_hi, margin=0.002):
                    continue
                for n_isl in n_isls:
                    nl, nh, nd = n_isl["lo"], n_isl["hi"], n_isl["dims"]
                    bvh_n = None
                    for p_isl in p_isls:
                        pl, ph, pd = p_isl["lo"], p_isl["hi"], p_isl["dims"]
                        if not _aabb_overlap(pl, ph, nl, nh, margin=0.001):
                            continue
                        is_arm = (
                            bool(pob.get("vf_pipe_arm"))
                            or (
                                max(pd.x, pd.y, pd.z) > 0.50
                                and min(pd.x, pd.y, pd.z) <= 0.25
                                and (pd.x > nd.x + 0.30 or pd.y > nd.y + 0.30)
                                and (
                                    pd.z > nd.z + 0.15
                                    or (max(pd.x, pd.y) / max(min(pd.x, pd.y), 1e-4) > 3.5 and nd.z < 0.08)
                                )
                            )
                        )
                        if bvh_n is None:
                            bvh_n = _bvh_from_island(bm_n, n_isl["faces"])
                            if bvh_n is None:
                                break
                        bvh_p = _bvh_from_island(bm_p, p_isl["faces"])
                        if bvh_p is None or not bvh_p.overlap(bvh_n):
                            continue

                        key = (pob.name, nob.name, n_isl["id"])
                        if is_arm and key not in reported_lens:
                            # Confirm real lens interior/bottom penetration (> 12 mm into lens or protruding below lens),
                            # not a benign <= 5 mm flush channel mount behind a neon tube!
                            ov_x = min(ph.x, nh.x) - max(pl.x, nl.x)
                            ov_y = min(ph.y, nh.y) - max(pl.y, nl.y)
                            ov_z = min(ph.z, nh.z) - max(pl.z, nl.z)
                            deep_pierce = (
                                pl.z < nl.z - 0.0015
                                or (min(ov_x, ov_y) > 0.015 and ov_z > 0.010)
                            )
                            if deep_pierce:
                                reported_lens.add(key)
                                violations.append(
                                    f"{pob.name} -> {nob.name}: lamp/pipe arm penetrates LED diffuser/lens "
                                    f"at ({n_isl['center'].x:.2f}, {n_isl['center'].y:.2f}, {nl.z:.2f}) "
                                    f"(arm_z_min={pl.z:.4f} vs lens_z_min={nl.z:.4f})"
                                )
                                continue

                        # Even for non-arm housings, flag geometry poking BELOW bottom emitting face of flat LED lens
                        if nd.z < 0.08 and max(nd.x, nd.y) > 0.12 and key not in reported_lens:
                            below_zs = [
                                bm_p.verts[vi].co.z
                                for vi in p_isl["verts"]
                                if (nl.x + 0.005 <= bm_p.verts[vi].co.x <= nh.x - 0.005)
                                and (nl.y + 0.005 <= bm_p.verts[vi].co.y <= nh.y - 0.005)
                                and bm_p.verts[vi].co.z < nl.z - 0.0015
                            ]
                            if below_zs:
                                reported_lens.add(key)
                                violations.append(
                                    f"{pob.name} -> {nob.name}: fixture/arm protrudes below LED diffuser "
                                    f"emitting face ({min(below_zs):.4f} < {nl.z:.4f})"
                                )

        # ---- 2. Cantilevered arm exit through pole back face / uncollared centerline stab ----
        poles = []
        for pob, (bm_p, p_isls, _, _) in pipe_data.items():
            for isl in p_isls:
                d = isl["dims"]
                if d.z >= 2.50 and 0.05 <= d.x <= 0.55 and 0.05 <= d.y <= 0.55:
                    if d.z / max(d.x, d.y) >= 6.0 and 0.65 <= (d.x / max(d.y, 1e-6)) <= 1.55:
                        # Estimate shaft axis and radius profile r(z)
                        upper_vs = [bm_p.verts[vi].co for vi in isl["verts"] if bm_p.verts[vi].co.z > isl["lo"].z + 0.35 * d.z]
                        if not upper_vs:
                            continue
                        px = sum(v.x for v in upper_vs) / len(upper_vs)
                        py = sum(v.y for v in upper_vs) / len(upper_vs)
                        z_lo, z_hi = isl["lo"].z, isl["hi"].z
                        bot_r = max((math.hypot(bm_p.verts[vi].co.x - px, bm_p.verts[vi].co.y - py)
                                     for vi in isl["verts"] if bm_p.verts[vi].co.z <= z_lo + 0.20 * d.z), default=0.5 * max(d.x, d.y))
                        top_r = max((math.hypot(bm_p.verts[vi].co.x - px, bm_p.verts[vi].co.y - py)
                                     for vi in isl["verts"] if bm_p.verts[vi].co.z >= z_hi - 0.20 * d.z), default=0.5 * min(d.x, d.y))
                        poles.append((pob, bm_p, isl, px, py, z_lo, z_hi, bot_r, top_r))

        for pob, bm_p, p_isl, px, py, z_lo, z_hi, bot_r, top_r in poles:
            p_xy = Vector((px, py, 0.0))
            for aob, (bm_a, a_isls, _, _) in pipe_data.items():
                for a_isl in a_isls:
                    if aob == pob and a_isl["id"] == p_isl["id"]:
                        continue
                    if not _aabb_overlap(p_isl["lo"], p_isl["hi"], a_isl["lo"], a_isl["hi"], margin=0.06):
                        continue
                    if a_isl["hi"].z < z_lo + 1.50:
                        continue
                    # Compute horizontal reach away from pole center
                    a_pts = [bm_a.verts[vi].co for vi in a_isl["verts"]]
                    if not a_pts:
                        continue
                    far_pt = max(a_pts, key=lambda v: math.hypot(v.x - px, v.y - py))
                    reach_vec = Vector((far_pt.x - px, far_pt.y - py, 0.0))
                    reach = reach_vec.length
                    if reach < 0.65:
                        continue
                    u_arm = reach_vec.normalized()

                    # Inspect arm vertices in the pole mounting zone
                    near_pts = [
                        v for v in a_pts
                        if (Vector((v.x - px, v.y - py, 0.0)).dot(u_arm) < 0.35)
                        and abs((v.x - px) * (-u_arm.y) + (v.y - py) * u_arm.x) <= max(bot_r, top_r) + 0.15
                    ]
                    if not near_pts:
                        continue
                    min_pt = min(near_pts, key=lambda v: (v.x - px) * u_arm.x + (v.y - py) * u_arm.y)
                    min_proj = (min_pt.x - px) * u_arm.x + (min_pt.y - py) * u_arm.y
                    t_z = max(0.0, min(1.0, (min_pt.z - z_lo) / max(z_hi - z_lo, 1e-6)))
                    r_local = bot_r + t_z * (top_r - bot_r)

                    if min_proj < -r_local - 0.002:
                        violations.append(
                            f"{aob.name}: lamp/pipe arm exits through back face of pole '{pob.name}' "
                            f"(min_proj={min_proj:.4f}m < -r_pole={-r_local:.4f}m at z={min_pt.z:.2f}m)"
                        )
                    elif min_proj < 0.005:
                        # Check if a cast mounting collar wraps the pole at this junction height
                        has_collar = bool(aob.get("vf_has_collar"))
                        if not has_collar:
                            for cob, (_, c_isls, _, _) in pipe_data.items():
                                for c_isl in c_isls:
                                    if (cob == pob and c_isl["id"] == p_isl["id"]) or (cob == aob and c_isl["id"] == a_isl["id"]):
                                        continue
                                    cd = c_isl["dims"]
                                    if (
                                        c_isl["lo"].z - 0.08 <= min_pt.z <= c_isl["hi"].z + 0.08
                                        and math.hypot(c_isl["center"].x - px, c_isl["center"].y - py) < r_local + 0.08
                                        and 0.03 <= cd.z <= 0.45
                                        and 2.0 * r_local < max(cd.x, cd.y) < 0.45
                                    ):
                                        has_collar = True
                                        break
                                if has_collar:
                                    break
                        if not has_collar:
                            violations.append(
                                f"{aob.name}: lamp/pipe arm penetrates to/past pole centerline of '{pob.name}' "
                                f"without outer-wall socket collar (min_proj={min_proj:.4f}m, r_pole={r_local:.4f}m at z={min_pt.z:.2f}m)"
                            )
    finally:
        for bm, _, _, _ in pipe_data.values():
            bm.free()
        for bm, _, _, _ in neon_data.values():
            bm.free()

    return violations


def audit_trim_and_opening_clearances(objs, wall_objs=None) -> list[str]:
    """Audit horizontal trim / belt courses / plinths / canopy tie-rods against wall vents,
    louvers, and door/window openings (inter-object AND intra-mesh fallback for `*Facade_Trim*`).

    Catches:
    - Horizontal belt courses or trim slicing across wall louver vents (screenshot #2).
    - Canopy tie-rods/brackets slicing through horizontal belt courses or openings (screenshots #1/#4).
    - Horizontal trim / plinths slicing across clear door/window openings.
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []

    trim_obs: list[bpy.types.Object] = []
    vent_obs: list[bpy.types.Object] = []
    door_open_obs: list[bpy.types.Object] = []

    for ob in meshes:
        role = _arch_role(ob)
        low = ob.name.lower()
        if role == "wall_vent" or any(k in low for k in ("vent", "louver", "louvre", "grille")):
            if not any(ex in low for ex in ("hvac", "wheel", "brake", "trench", "grate")):
                vent_obs.append(ob)
                continue
        if role in ("trim_belt", "plinth", "canopy") or any(
            k in low for k in ("trim", "belt", "cornice", "molding", "plinth", "canopy", "awning")
        ):
            if not any(ex in low for ex in ("interior", "sign", "neon", "bulb")):
                trim_obs.append(ob)
        d_role = str(ob.get("vf_door_role") or "").strip().lower()
        if d_role == "leaf" or bool(ob.get("vf_door_leaf")):
            door_open_obs.append(ob)

    bm_cache: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict], BVHTree | None, Vector, Vector]] = {}

    def _get_cached(ob: bpy.types.Object):
        hit = bm_cache.get(ob)
        if hit is not None:
            return hit
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        _, isls = _connected_islands_data(bm)
        bvh = BVHTree.FromBMesh(bm) if len(bm.faces) > 0 else None
        if bm.verts:
            lo = Vector((min(v.co.x for v in bm.verts), min(v.co.y for v in bm.verts), min(v.co.z for v in bm.verts)))
            hi = Vector((max(v.co.x for v in bm.verts), max(v.co.y for v in bm.verts), max(v.co.z for v in bm.verts)))
        else:
            lo, hi = Vector(), Vector()
        bm_cache[ob] = (bm, isls, bvh, lo, hi)
        return bm_cache[ob]

    try:
        # ---- 1. Tagged / separate inter-object Trim vs Wall Vents ----
        for tob in trim_obs:
            _, _, t_bvh, t_lo, t_hi = _get_cached(tob)
            if t_bvh is None:
                continue
            for vob in vent_obs:
                if vob == tob:
                    continue
                _, _, v_bvh, v_lo, v_hi = _get_cached(vob)
                if v_bvh is None or not _aabb_overlap(t_lo, t_hi, v_lo, v_hi, margin=0.0):
                    continue
                if t_bvh.overlap(v_bvh):
                    violations.append(
                        f"{tob.name}: wall trim / belt course intersects wall vent/louver '{vob.name}' "
                        f"at ({0.5 * (v_lo.x + v_hi.x):.2f}, {0.5 * (v_lo.y + v_hi.y):.2f}, {0.5 * (v_lo.z + v_hi.z):.2f})"
                    )

        # ---- 2. Trim (`trim_belt` / `plinth`) slicing across clear door leaf openings ----
        for tob in trim_obs:
            role_t = _arch_role(tob)
            if role_t == "canopy" or "canopy" in tob.name.lower() or "marquee" in tob.name.lower():
                continue
            bm_t, t_isls, _, t_lo, t_hi = _get_cached(tob)
            if not t_isls:
                continue
            for dob in door_open_obs:
                _, _, _, d_lo, d_hi = _get_cached(dob)
                # Shrink door leaf clear zone inward by 35mm on all sides so flush thresholds/casings never false-hit
                d_in_lo = d_lo + Vector((0.035, 0.035, 0.035))
                d_in_hi = d_hi - Vector((0.035, 0.035, 0.035))
                # Expand slightly along thin door thickness axis so a belt crossing the door face is caught
                dims_d = d_hi - d_lo
                if dims_d.x < dims_d.y:
                    d_in_lo.x, d_in_hi.x = d_lo.x - 0.02, d_hi.x + 0.02
                else:
                    d_in_lo.y, d_in_hi.y = d_lo.y - 0.02, d_hi.y + 0.02
                if not _aabb_overlap(t_lo, t_hi, d_in_lo, d_in_hi, margin=0.0):
                    continue
                # Build tiny clear-zone test box BVH
                box_verts = [
                    Vector((x, y, z))
                    for x in (d_in_lo.x, d_in_hi.x)
                    for y in (d_in_lo.y, d_in_hi.y)
                    for z in (d_in_lo.z, d_in_hi.z)
                ]
                box_tris = [
                    (0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5),
                    (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6),
                    (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3),
                ]
                box_bvh = BVHTree.FromPolygons(box_verts, box_tris, epsilon=0.0)
                for isl in t_isls:
                    if not _aabb_overlap(isl["lo"], isl["hi"], d_in_lo, d_in_hi, margin=0.0):
                        continue
                    # Skip door sill/stoop mats sitting flat near floor
                    if isl["dims"].z < 0.04 and isl["hi"].z < d_lo.z + 0.06:
                        continue
                    ibvh = _bvh_from_island(bm_t, isl["faces"])
                    if ibvh is not None and ibvh.overlap(box_bvh):
                        violations.append(
                            f"{tob.name}: trim/belt element slices across door opening '{dob.name}' "
                            f"at z=[{isl['lo'].z:.2f},{isl['hi'].z:.2f}]m"
                        )
                        break

        # ---- 3. Intra-mesh Fallback for merged `*Facade_Trim*` meshes (belt course vs vents / canopy tie-rods) ----
        for tob in trim_obs:
            bm_t, t_isls, _, t_lo, t_hi = _get_cached(tob)
            if len(t_isls) < 4:
                continue
            z_span = t_hi.z - t_lo.z
            if z_span < 2.0:
                continue

            # (3a) Horizontal belt-course islands: wide horizontal bands (`>= 3.0m`, thin in Z `0.03..0.32m`, elevated)
            belt_isls = [
                isl for isl in t_isls
                if 0.03 <= isl["dims"].z <= 0.32
                and max(isl["dims"].x, isl["dims"].y) >= 3.0
                and (t_lo.z + 1.0) <= isl["lo"].z <= (t_hi.z - 0.50)
            ]
            if not belt_isls:
                continue

            # (3b) Detect louver vent assemblies: clusters of >= 3 stacked parallel horizontal slats OR vent frames around them
            slat_cands = [
                isl for isl in t_isls
                if 0.015 <= isl["dims"].z <= 0.12
                and 0.35 <= max(isl["dims"].x, isl["dims"].y) <= 2.40
                and min(isl["dims"].x, isl["dims"].y) <= 0.25
                and isl["lo"].z >= t_lo.z + 1.0
            ]
            # Group slats sharing similar XY center (within 0.15m) and similar width
            vent_clusters: list[tuple[Vector, Vector, list[dict]]] = []
            used_slats: set[int] = set()
            for s in slat_cands:
                if s["id"] in used_slats:
                    continue
                grp = [
                    o for o in slat_cands
                    if o["id"] not in used_slats
                    and math.hypot(o["center"].x - s["center"].x, o["center"].y - s["center"].y) < 0.18
                    and abs(max(o["dims"].x, o["dims"].y) - max(s["dims"].x, s["dims"].y)) < 0.15
                    and abs(o["center"].z - s["center"].z) < 1.20
                ]
                if len(grp) >= 3:
                    for g in grp:
                        used_slats.add(g["id"])
                    vlo = Vector((min(g["lo"].x for g in grp), min(g["lo"].y for g in grp), min(g["lo"].z for g in grp)))
                    vhi = Vector((max(g["hi"].x for g in grp), max(g["hi"].y for g in grp), max(g["hi"].z for g in grp)))
                    # Include surrounding vent frame bars within 0.12m of the louver slats
                    frame_isls = [
                        isl for isl in t_isls
                        if isl not in belt_isls
                        and max(isl["dims"].x, isl["dims"].y) <= max(vhi.x - vlo.x, vhi.y - vlo.y) + 0.35
                        and isl["dims"].z <= (vhi.z - vlo.z) + 0.35
                        and _aabb_overlap(isl["lo"], isl["hi"], vlo, vhi, margin=0.12)
                    ]
                    all_v = grp + [fi for fi in frame_isls if fi not in grp]
                    vlo_f = Vector((min(g["lo"].x for g in all_v), min(g["lo"].y for g in all_v), min(g["lo"].z for g in all_v)))
                    vhi_f = Vector((max(g["hi"].x for g in all_v), max(g["hi"].y for g in all_v), max(g["hi"].z for g in all_v)))
                    vent_clusters.append((vlo_f, vhi_f, all_v))

            # (3c) Detect diagonal canopy tie-rods (thin sloped rods `<= 0.08m` wide, `0.20..1.10m` tall)
            rod_isls = [
                isl for isl in t_isls
                if isl not in belt_isls
                and 0.008 <= min(isl["dims"].x, isl["dims"].y) <= 0.08
                and 0.25 <= max(isl["dims"].x, isl["dims"].y) <= 1.20
                and 0.18 <= isl["dims"].z <= 1.10
                and isl["lo"].z >= t_lo.z + 1.5
            ]

            for belt in belt_isls:
                b_bvh = None
                for vlo, vhi, v_parts in vent_clusters:
                    if not _aabb_overlap(belt["lo"], belt["hi"], vlo, vhi, margin=0.0):
                        continue
                    if b_bvh is None:
                        b_bvh = _bvh_from_island(bm_t, belt["faces"])
                    if b_bvh is None:
                        break
                    hit_vent = False
                    for vp in v_parts:
                        if not _aabb_overlap(belt["lo"], belt["hi"], vp["lo"], vp["hi"], margin=0.0):
                            continue
                        vbvh = _bvh_from_island(bm_t, vp["faces"])
                        if vbvh is not None and b_bvh.overlap(vbvh):
                            hit_vent = True
                            break
                    if hit_vent:
                        vc = (vlo + vhi) * 0.5
                        violations.append(
                            f"{tob.name}: horizontal belt course (z=[{belt['lo'].z:.2f},{belt['hi'].z:.2f}]m) "
                            f"slices through wall louver vent at ({vc.x:.2f}, {vc.y:.2f}, {vc.z:.2f}) — "
                            f"segment belt course around vents via WallShellBuilder.add_horizontal_trim"
                        )

                for rod in rod_isls:
                    if not _aabb_overlap(belt["lo"], belt["hi"], rod["lo"], rod["hi"], margin=0.0):
                        continue
                    if b_bvh is None:
                        b_bvh = _bvh_from_island(bm_t, belt["faces"])
                    if b_bvh is None:
                        break
                    rbvh = _bvh_from_island(bm_t, rod["faces"])
                    if rbvh is not None and b_bvh.overlap(rbvh):
                        rc = rod["center"]
                        violations.append(
                            f"{tob.name}: canopy tie-rod/bracket at ({rc.x:.2f}, {rc.y:.2f}, {rc.z:.2f}) "
                            f"slices through horizontal belt course (z=[{belt['lo'].z:.2f},{belt['hi'].z:.2f}]m)"
                        )
    finally:
        for bm, _, _, _, _ in bm_cache.values():
            bm.free()

    return violations


def audit_cad_sharp_creases(objs) -> list[str]:
    """Audit CAD / machined hardware meshes for broken smooth-shaded sharp-crease planar stars (#10).

    Flags a HARD QA ERROR if a CAD mesh (`vf_cad_source`, `cad_hardware`, or machined display part):
    1. Has smooth-shaded planar polygons bordering `>= 45 deg` dihedral crease edges with NO sharp edge
       or split-normal modifier (`EDGE_SPLIT` / `WEIGHTED_NORMAL` / Geometry Nodes `Smooth by Angle`), OR
    2. Has evaluated rendered `corner_normals` bending `> 20 deg` away from geometric face normals on
       coplanar planar regions (the exact mathematical cause of wheel-hub & brake-rotor star shading!).
    """
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []
    seen_proto: set[int] = set()
    cos_1deg = math.cos(math.radians(1.0))
    cos_2deg = math.cos(math.radians(2.0))
    cos_20deg = math.cos(math.radians(20.0))
    cos_35deg = math.cos(math.radians(35.0))
    cos_38deg = math.cos(math.radians(38.0))
    cos_45deg = math.cos(math.radians(45.0))

    for ob in meshes:
        cls = _infer_detail_class(ob)
        is_cad = (
            bool(ob.get("vf_cad_source"))
            or cls == "cad_hardware"
            or _arch_role(ob) == "rooftop_hvac"
            or any(k in ob.name.lower() for k in ("wheel", "rotor", "brake", "caliper", "hvac", "hydrant", "bollard"))
        )
        if not is_cad:
            continue
        me_ptr = ob.data.as_pointer() if ob.data is not None else 0
        if me_ptr and not ob.modifiers and me_ptr in seen_proto:
            continue
        if me_ptr and not ob.modifiers:
            seen_proto.add(me_ptr)

        ev_ob = ob.evaluated_get(dg)
        me = ev_ob.to_mesh()
        try:
            n_polys = len(me.polygons)
            if n_polys < 4:
                continue

            # Check if any polygon is smooth-shaded
            smooth_flags = [False] * n_polys
            me.polygons.foreach_get("use_smooth", smooth_flags)
            if not any(smooth_flags):
                continue

            bm = bmesh.new()
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.normal_update()

            # Build sharp-edge lookup (Blender 5.x `sharp_edge` attribute + `e.smooth`)
            sharp_attr = me.attributes.get("sharp_edge")
            sharp_arr = None
            if sharp_attr is not None and len(sharp_attr.data) == len(bm.edges):
                sharp_arr = [False] * len(bm.edges)
                sharp_attr.data.foreach_get("value", sharp_arr)

            # Identify true multi-triangle B-Rep planar patches matching `cad_bridge.apply_cad_shading_hygiene`:
            # flood-fill connected coplanar faces within 1.0 deg, require >= 3 faces & meaningful area (>= 1e-4 m^2),
            # and exclude smooth curved cylinder/torus meridian strips whose perimeter predominantly borders
            # smooth curved neighbors (2 deg < dihedral < 35 deg) rather than steep >= 38 deg creases!
            coplanar_faces: set[int] = set()
            unsharpened_steep_planar = 0
            n_bm_faces = len(bm.faces)
            face_patch_id = [-1] * n_bm_faces
            for f in bm.faces:
                if face_patch_id[f.index] >= 0:
                    continue
                ref_n = f.normal
                if ref_n.length < 0.5:
                    face_patch_id[f.index] = -2
                    continue
                ref_n = ref_n.copy()
                pid = f.index
                stack = [f]
                patch_faces = []
                face_patch_id[f.index] = pid
                while stack:
                    cur = stack.pop()
                    patch_faces.append(cur)
                    for e in cur.edges:
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == cur else e.link_faces[1]
                        if face_patch_id[nf.index] < 0 and nf.normal.length >= 0.5 and float(nf.normal.dot(ref_n)) >= cos_1deg:
                            face_patch_id[nf.index] = pid
                            stack.append(nf)
                if len(patch_faces) < 3:
                    continue
                total_area = sum(max(0.0, float(pf.calc_area())) for pf in patch_faces)
                if total_area < 1.0e-4:
                    continue
                # Distinguish true flat hubs/rotors/flanges from smooth cylinder/torus meridian strips:
                # on a smooth curved strip, boundary edges predominantly border smooth curved facets (2..35 deg).
                curved_bdy_len = 0.0
                steep_bdy_len = 0.0
                patch_fset = {pf.index for pf in patch_faces}
                for pf in patch_faces:
                    for e in pf.edges:
                        if len(e.link_faces) != 2:
                            continue
                        of = e.link_faces[0] if e.link_faces[1] == pf else e.link_faces[1]
                        if of.index in patch_fset:
                            continue
                        if of.normal.length < 0.5:
                            continue
                        ed = float(pf.normal.dot(of.normal))
                        elen = float(e.calc_length())
                        if ed <= cos_38deg:
                            steep_bdy_len += elen
                        elif cos_35deg <= ed < cos_2deg and of.smooth:
                            curved_bdy_len += elen
                if curved_bdy_len > steep_bdy_len and curved_bdy_len > 1e-5:
                    continue
                for pf in patch_faces:
                    coplanar_faces.add(pf.index)

            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if not (f0.smooth and f1.smooth):
                    continue
                n0, n1 = f0.normal, f1.normal
                if n0.length < 0.5 or n1.length < 0.5:
                    continue
                if float(n0.dot(n1)) <= cos_45deg:
                    is_sharp = (not e.smooth) or (sharp_arr is not None and sharp_arr[e.index])
                    if not is_sharp and (f0.index in coplanar_faces or f1.index in coplanar_faces):
                        unsharpened_steep_planar += 1

            bm.free()

            # Direct check on Blender's actual evaluated `corner_normals` for coplanar smooth planar faces!
            bad_planar_polys = 0
            max_dev_deg = 0.0
            if coplanar_faces and hasattr(me, "corner_normals"):
                cn = me.corner_normals
                for fi in coplanar_faces:
                    if not smooth_flags[fi]:
                        continue
                    poly = me.polygons[fi]
                    pn = poly.normal
                    if pn.length < 0.5:
                        continue
                    poly_bad = False
                    for li in poly.loop_indices:
                        ln = cn[li].vector
                        d = max(-1.0, min(1.0, float(pn.dot(ln))))
                        if d < cos_20deg:
                            dev = math.degrees(math.acos(d))
                            if dev > max_dev_deg:
                                max_dev_deg = dev
                            poly_bad = True
                    if poly_bad:
                        bad_planar_polys += 1

            if unsharpened_steep_planar >= 4 or (bad_planar_polys >= 4 and max_dev_deg >= 22.0):
                reasons = []
                if unsharpened_steep_planar >= 4:
                    reasons.append(f"{unsharpened_steep_planar} unsharpened >=45 deg smooth edges on planar faces")
                if bad_planar_polys >= 4 and max_dev_deg >= 22.0:
                    reasons.append(
                        f"{bad_planar_polys} planar smooth faces with star-shading normal bleed "
                        f"(max corner-normal deviation={max_dev_deg:.1f} deg > 20 deg)"
                    )
                violations.append(
                    f"{ob.name}: CAD planar sharp-crease shading artifact ({'; '.join(reasons)}) — "
                    f"set flat shading on planar faces or apply crisp split normals (`EDGE_SPLIT` / `set_sharp_from_angle` + `WEIGHTED_NORMAL`)"
                )
        finally:
            ev_ob.to_mesh_clear()

    return violations


def audit_wall_continuity(wall_objs, parapet_tol: float = 0.02, interior_objs=None, all_objs=None) -> list[str]:
    """Audit architectural wall shells, trim bases, pilasters, parapets & interior slabs:
    1. Excessive disconnected wall box islands (`> 12` islands on a monolithic `arch_shell`).
    2. Unclosed parapet step-down cavities, overhanging coping ends (`> 40 mm` past masonry support),
       and unclosed vertical parapet height steps (`> 50 mm`).
    3. Rectangular floor/ceiling slab corners poking outside curved/exterior building shells.
    4. Floating plinth bases (`min_z > expected_ground_z + 3 mm`).
    5. Cantilevered / floating pilasters (`min_z > expected_ground_z + 50 mm` overhanging plinth/wall
       support below by `> 10 mm`).
    """
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    all_in = [o for o in (wall_objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    scene_pool = [o for o in (all_objs if all_objs is not None else all_in) if o is not None and o.type == "MESH" and o.data is not None]
    if not all_in and not scene_pool:
        return []

    violations: list[str] = []

    ext_objs = []
    int_objs = list(interior_objs or [])
    int_set = set(int_objs)
    for ob in all_in:
        low = ob.name.lower()
        if "interior" in low or any(k in low for k in ("_floor", "_ceil", "floor_slab", "ceiling_slab")):
            if ob not in int_set:
                int_objs.append(ob)
                int_set.add(ob)
        else:
            ext_objs.append(ob)

    ext_bms = {}
    int_bms = {}
    main_shell_obs: set[bpy.types.Object] = set()
    try:
        # ---- Gather exterior wall shells & check island count ----
        shell_verts: list[Vector] = []
        shell_tris: list[tuple[int, int, int]] = []
        shell_tri_island: list[tuple[str, int]] = []
        ext_vert_verts: list[Vector] = []
        ext_vert_tris: list[tuple[int, int, int]] = []
        z_bldg_min = math.inf
        z_bldg_max = -math.inf

        for ob in ext_objs:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            _, isls = _connected_islands_data(bm)
            ext_bms[ob] = (bm, isls)
            if not isls:
                continue

            low = ob.name.lower()
            ob_role = _arch_role(ob)
            is_door_or_trim = (
                str(ob.get("vf_door_role") or "") != ""
                or bool(ob.get("vf_door_frame"))
                or bool(ob.get("vf_door_leaf"))
                or str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "") != ""
                or ob_role in ("plinth", "pilaster", "parapet_coping", "parapet_step", "trim_belt", "wall_vent", "canopy")
                or any(k in low for k in ("glaz", "breeze", "canopy", "marquee", "hvac", "baydoor", "bay_door", "lighting", "door_frame", "door_leaf", "plinth", "pilaster", "parapet", "coping"))
            )
            is_main_shell = (
                ob_role == "wall_shell"
                or str(ob.get("vf_detail_class") or "").lower() == "arch_shell"
                or any(k in low for k in ("shell", "exterior_wall", "building_shell", "walls"))
            ) and not is_door_or_trim

            if is_main_shell and len(isls) > 12:
                violations.append(
                    f"{ob.name}: excessive disconnected wall box islands ({len(isls)} islands > 12 max "
                    f"for monolithic arch_shell — build welded walls via vflib.arch.WallShellBuilder)"
                )

            for isl in isls:
                z_bldg_min = min(z_bldg_min, isl["lo"].z)
                z_bldg_max = max(z_bldg_max, isl["hi"].z)

            # Add exterior shell faces to parapet BVH (main shell objects) & vertical wall BVH (shells + glazing)
            if is_main_shell:
                main_shell_obs.add(ob)
                base = len(shell_verts)
                shell_verts.extend(v.co.copy() for v in bm.verts)
                for isl in isls:
                    for fi in isl["faces"]:
                        f = bm.faces[fi]
                        if len(f.verts) >= 3:
                            v0 = base + f.verts[0].index
                            for k in range(1, len(f.verts) - 1):
                                shell_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                                shell_tri_island.append((ob.name, isl["id"]))

            # Vertical exterior faces (walls + glazing) for interior slab poke-through detection
            if is_main_shell or any(k in low for k in ("glaz", "curtain", "storefront")):
                base_v = len(ext_vert_verts)
                ext_vert_verts.extend(v.co.copy() for v in bm.verts)
                for f in bm.faces:
                    if len(f.verts) >= 3 and abs(f.normal.z) < 0.30:
                        v0 = base_v + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            ext_vert_tris.append((v0, base_v + f.verts[k].index, base_v + f.verts[k + 1].index))

        bldg_h = (z_bldg_max - z_bldg_min) if z_bldg_max > z_bldg_min else 0.0
        shell_bvh = BVHTree.FromPolygons(shell_verts, shell_tris, epsilon=0.0) if shell_tris else None

        # ---- 2. Unclosed parapet step-down cavities ----
        if shell_bvh is not None and bldg_h >= 2.50:
            parapet_z_floor = z_bldg_min + 0.60 * bldg_h
            for ob, (bm, isls) in ext_bms.items():
                low = ob.name.lower()
                if any(k in low for k in ("glaz", "breeze", "canopy", "marquee", "hvac", "baydoor", "lighting")):
                    continue
                for isl in isls:
                    d = isl["dims"]
                    # Candidate parapet coping / upper cap band near roof line
                    if isl["lo"].z < parapet_z_floor:
                        continue
                    if not (0.02 <= d.z <= 0.25 and max(d.x, d.y) >= 1.50 and 0.12 <= min(d.x, d.y) <= 0.85):
                        continue
                    long_x = d.x >= d.y
                    perp = Vector((0.0, 1.0, 0.0)) if long_x else Vector((1.0, 0.0, 0.0))
                    c = isl["center"]
                    open_gaps = []
                    for s_idx in range(5):
                        frac = 0.15 + 0.70 * (s_idx / 4.0)
                        if long_x:
                            px = isl["lo"].x + frac * d.x
                            py = c.y
                        else:
                            px = c.x
                            py = isl["lo"].y + frac * d.y
                        start = Vector((px, py, isl["lo"].z - 0.002))
                        # Raycast straight down ignoring self-island
                        cur = start.copy()
                        rem = 1.25
                        down_hit_dist = None
                        for _ in range(6):
                            loc, hit_n, ti, dist = shell_bvh.ray_cast(cur, Vector((0.0, 0.0, -1.0)), rem)
                            if loc is None or ti is None:
                                break
                            if shell_tri_island[ti] == (ob.name, isl["id"]):
                                step = dist + 1e-4
                                rem -= step
                                if rem <= 1e-4:
                                    break
                                cur = loc + Vector((0.0, 0.0, -1e-4))
                                continue
                            if hit_n is not None and hit_n.z > 0.85:
                                down_hit_dist = (start - loc).length
                            break
                        if down_hit_dist is not None and parapet_tol < down_hit_dist < 1.20:
                            # Confirm mid-gap is an open horizontal cavity (air passes straight across wall thickness!)
                            z_mid = isl["lo"].z - 0.5 * down_hit_dist
                            p_air = Vector((px, py, z_mid))
                            air_blocked = False
                            for sign in (1.0, -1.0):
                                loc_h, _, ti_h, _ = shell_bvh.ray_cast(p_air - perp * sign * 0.45, perp * sign, 0.90)
                                if loc_h is not None and ti_h is not None and shell_tri_island[ti_h] != (ob.name, isl["id"]):
                                    air_blocked = True
                                    break
                            if not air_blocked:
                                open_gaps.append(down_hit_dist)
                    if len(open_gaps) >= 2:
                        violations.append(
                            f"{ob.name}: unclosed parapet step-down cavity ({max(open_gaps):.3f} m open vertical gap "
                            f"below coping at z={isl['lo'].z:.2f} m, X=[{isl['lo'].x:.2f},{isl['hi'].x:.2f}], "
                            f"Y=[{isl['lo'].y:.2f},{isl['hi'].y:.2f}])"
                        )

        # ---- 3. Rectangular interior floor/ceiling slab corner poke-throughs ----
        ext_vert_bvh = BVHTree.FromPolygons(ext_vert_verts, ext_vert_tris, epsilon=0.0) if ext_vert_tris else None
        if ext_vert_bvh is not None:
            for iob in int_objs:
                low = iob.name.lower()
                if any(k in low for k in ("sidewalk", "road", "apron", "curb", "patio", "canopy", "marquee", "eyebrow", "balcony")):
                    continue
                bm_i = _world_bmesh(iob, dg=dg, evaluated=True)
                _, i_isls = _connected_islands_data(bm_i)
                int_bms[iob] = (bm_i, i_isls)
                for isl in i_isls:
                    d = isl["dims"]
                    if not (0.01 <= d.z <= 0.45 and d.x >= 2.50 and d.y >= 2.50):
                        continue
                    cx, cy = isl["center"].x, isl["center"].y
                    z_mid = isl["center"].z
                    # Sample farthest outer vertex in 16 angular sectors around slab centroid
                    sector_best: dict[int, tuple[float, Vector]] = {}
                    for vi in isl["verts"]:
                        p = bm_i.verts[vi].co
                        rx, ry = p.x - cx, p.y - cy
                        r2 = rx * rx + ry * ry
                        if r2 < 0.25:
                            continue
                        sec = int(((math.atan2(ry, rx) + math.pi) / (2.0 * math.pi)) * 16.0) % 16
                        prev = sector_best.get(sec)
                        if prev is None or r2 > prev[0]:
                            sector_best[sec] = (r2, p.copy())

                    worst_poke = None
                    for _, vp in sector_best.values():
                        vec = Vector((vp.x - cx, vp.y - cy, 0.0))
                        dist_c = vec.length
                        if dist_c < 0.50:
                            continue
                        dir_out = vec.normalized()
                        dir_in = -dir_out
                        for z_test in (z_mid, isl["lo"].z + 0.01, isl["hi"].z - 0.01):
                            pt = Vector((vp.x, vp.y, z_test))
                            # Confirm `pt` is truly outside (no exterior wall further outward)
                            out_loc, _, _, _ = ext_vert_bvh.ray_cast(pt + dir_out * 0.02, dir_out, 50.0)
                            if out_loc is not None:
                                continue
                            loc, hit_n, _, d_hit = ext_vert_bvh.ray_cast(pt, dir_in, dist_c * 0.85)
                            if loc is not None and d_hit > 0.05 and hit_n is not None and hit_n.dot(dir_out) > 0.25:
                                if worst_poke is None or d_hit > worst_poke[0]:
                                    worst_poke = (d_hit, pt)
                                break
                    if worst_poke is not None:
                        d_poke, pt_poke = worst_poke
                        violations.append(
                            f"{iob.name}: rectangular floor/ceiling slab corner pokes {d_poke:.3f} m outside "
                            f"exterior shell at ({pt_poke.x:.2f}, {pt_poke.y:.2f}, {pt_poke.z:.2f}) — "
                            f"clip interior slabs with Footprint2D.extrude_slab()"
                        )

        # ---- 4. Floating Plinth, Cantilevered Pilaster & Stepped Parapet Overhang Audits (#3, #7, #8) ----
        bvh_ground, ground_top_z = _build_site_ground_bvh(scene_pool, dg=dg)
        fallback_ground_z = float(ground_top_z) if ground_top_z is not None else (
            float(z_bldg_min) if z_bldg_min < math.inf else 0.0
        )

        # Compute building XY centroid from main exterior shells
        if shell_verts:
            bldg_cx = 0.5 * (min(v.x for v in shell_verts) + max(v.x for v in shell_verts))
            bldg_cy = 0.5 * (min(v.y for v in shell_verts) + max(v.y for v in shell_verts))
        else:
            bldg_cx, bldg_cy = 0.0, 0.0

        # Gather facade trim / plinth / pilaster / parapet objects from scene_pool
        extra_bms: dict[bpy.types.Object, tuple[bmesh.types.BMesh, list[dict]]] = {}
        try:
            def _get_arch_bm(ob: bpy.types.Object):
                if ob in ext_bms:
                    return ext_bms[ob]
                if ob in extra_bms:
                    return extra_bms[ob]
                bm = _world_bmesh(ob, dg=dg, evaluated=True)
                _, isls = _connected_islands_data(bm)
                extra_bms[ob] = (bm, isls)
                return extra_bms[ob]

            plinth_obs: list[bpy.types.Object] = []
            pilaster_obs: list[bpy.types.Object] = []
            coping_obs: list[bpy.types.Object] = []
            facade_trim_obs: list[bpy.types.Object] = []

            for ob in scene_pool:
                role = _arch_role(ob)
                low = ob.name.lower()
                if role == "plinth" or "plinth" in low:
                    plinth_obs.append(ob)
                if role == "pilaster" or "pilaster" in low:
                    pilaster_obs.append(ob)
                if role in ("parapet_coping", "parapet_step") or any(k in low for k in ("parapet", "coping")):
                    coping_obs.append(ob)
                if any(k in low for k in ("facade_trim", "wall_trim", "exterior_trim")) or role == "trim_belt":
                    facade_trim_obs.append(ob)

            # Build combined support surface point/island list (wall shells + plinths + grounded pilaster pedestals)
            support_verts: list[Vector] = list(shell_verts)
            support_tris: list[tuple[int, int, int]] = list(shell_tris)
            for pob in plinth_obs:
                bm_p, _ = _get_arch_bm(pob)
                base = len(support_verts)
                support_verts.extend(v.co.copy() for v in bm_p.verts)
                for f in bm_p.faces:
                    if len(f.verts) >= 3:
                        v0 = base + f.verts[0].index
                        for k in range(1, len(f.verts) - 1):
                            support_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))

            # Include grounded islands of `pilaster_obs` (`lo.z <= exp_gz + 0.05`, e.g. `wrapped_pedestal`
            # concrete bases) in `support_bvh` so pilaster shafts seated on their own grounded pedestals pass cleanly,
            # while truly floating cantilevered pilasters (`lo.z > exp_gz + 0.05`) STILL fail!
            for pil_ob in pilaster_obs:
                bm_pil, pil_isls = _get_arch_bm(pil_ob)
                for isl in pil_isls:
                    if pil_ob.get("vf_ground_z") is not None:
                        exp_gz_p = float(pil_ob.get("vf_ground_z"))
                    else:
                        exp_gz_p = _sample_ground_z_under(
                            bvh_ground, isl["center"].x, isl["center"].y, isl["hi"].z + 0.20, fallback_ground_z
                        )
                    if isl["lo"].z <= exp_gz_p + 0.05:
                        v_map_p: dict[int, int] = {}
                        for fi in isl["faces"]:
                            f = bm_pil.faces[fi]
                            if len(f.verts) < 3:
                                continue
                            f_ids = []
                            for v in f.verts:
                                if v.index not in v_map_p:
                                    v_map_p[v.index] = len(support_verts)
                                    support_verts.append(v.co.copy())
                                f_ids.append(v_map_p[v.index])
                            for k in range(1, len(f_ids) - 1):
                                support_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))

            def _is_tubular_vertical_island(bm_chk: bmesh.types.BMesh, isl_chk: dict) -> bool:
                """Return True when a tall vertical island has curved/cylindrical side normals
                (downspouts, conduits, pipes) rather than flat rectangular pilaster faces."""
                side_faces = []
                tot_a = 0.0
                for fi in isl_chk["faces"]:
                    f = bm_chk.faces[fi]
                    n = f.normal
                    if abs(n.z) < 0.35 and n.length > 0.5:
                        a = max(0.0, float(f.calc_area()))
                        if a > 1e-8:
                            h_len = math.hypot(n.x, n.y)
                            if h_len > 1e-6:
                                side_faces.append((n.x / h_len, n.y / h_len, a))
                                tot_a += a
                if len(side_faces) < 6 or tot_a <= 1e-7:
                    return False
                dom_x, dom_y, _ = max(side_faces, key=lambda t: t[2])
                cos_12 = math.cos(math.radians(12.0))
                ortho_a = 0.0
                for nx, ny, a in side_faces:
                    d_par = abs(nx * dom_x + ny * dom_y)
                    d_perp = abs(-nx * dom_y + ny * dom_x)
                    if d_par >= cos_12 or d_perp >= cos_12:
                        ortho_a += a
                return (ortho_a / tot_a) < 0.65

            has_tagged_pilasters = any(_arch_role(o) == "pilaster" for o in pilaster_obs)

            # Also include base plinth islands inside merged `*Facade_Trim*` as support for pilasters
            trim_plinth_isls: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
            trim_pilaster_isls: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
            trim_coping_isls: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
            for tob in facade_trim_obs:
                bm_t, t_isls = _get_arch_bm(tob)
                for isl in t_isls:
                    d = isl["dims"]
                    # Base plinth band near ground datum
                    if (
                        0.15 <= d.z <= 0.75
                        and max(d.x, d.y) >= 0.65
                        and isl["lo"].z <= fallback_ground_z + 0.15
                    ):
                        trim_plinth_isls.append((tob, bm_t, isl))
                        v_map = {}
                        for fi in isl["faces"]:
                            f = bm_t.faces[fi]
                            if len(f.verts) < 3:
                                continue
                            f_ids = []
                            for v in f.verts:
                                if v.index not in v_map:
                                    v_map[v.index] = len(support_verts)
                                    support_verts.append(v.co.copy())
                                f_ids.append(v_map[v.index])
                            for k in range(1, len(f_ids) - 1):
                                support_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                    # Tall narrow rectangular vertical wall pilaster rib starting above plinth/ground
                    # (skip when tagged `pilaster_obs` already exist, ignore cylindrical downspouts/conduits,
                    # and ignore upper-wall vertical trim ribs starting > 0.85 m above ground!)
                    elif (
                        not has_tagged_pilasters
                        and d.z >= 1.80
                        and 0.05 <= min(d.x, d.y) <= 0.40
                        and 0.06 <= max(d.x, d.y) <= 0.60
                        and (d.z / max(d.x, d.y, 1e-4)) >= 4.0
                        and (fallback_ground_z + 0.05) < isl["lo"].z <= (fallback_ground_z + 0.85)
                        and not _is_tubular_vertical_island(bm_t, isl)
                    ):
                        # Must be near an exterior wall face (not a freestanding sign post far away)
                        if shell_bvh is not None:
                            _, _, _, d_sh = shell_bvh.find_nearest(isl["center"])
                            if d_sh is not None and d_sh <= 0.35:
                                trim_pilaster_isls.append((tob, bm_t, isl))
                    # Roofline parapet coping band
                    elif (
                        bldg_h >= 2.50
                        and isl["lo"].z >= (z_bldg_min + 0.55 * bldg_h)
                        and 0.02 <= d.z <= 0.25
                        and max(d.x, d.y) >= 1.00
                        and 0.12 <= min(d.x, d.y) <= 0.90
                    ):
                        trim_coping_isls.append((tob, bm_t, isl))

            support_bvh = BVHTree.FromPolygons(support_verts, support_tris, epsilon=0.0) if support_tris else None

            # (4a) Floating Plinth Checks (tagged `vf_arch_role=="plinth"` / `*Plinth*` AND fallback trim plinth islands)
            for pob in plinth_obs:
                bm_p, p_isls = _get_arch_bm(pob)
                if not p_isls:
                    continue
                for isl in p_isls:
                    if pob.get("vf_ground_z") is not None:
                        exp_gz = float(pob.get("vf_ground_z"))
                    else:
                        exp_gz = _sample_ground_z_under(
                            bvh_ground, isl["center"].x, isl["center"].y, isl["hi"].z + 0.20, fallback_ground_z
                        )
                    if isl["lo"].z > exp_gz + 0.003:
                        violations.append(
                            f"{pob.name}: floating plinth base at ({isl['center'].x:.2f}, {isl['center'].y:.2f}) "
                            f"(min_z={isl['lo'].z:.4f}m > expected_ground_z={exp_gz:.4f}m + 3mm; "
                            f"gap={(isl['lo'].z - exp_gz) * 1000.0:.1f}mm)"
                        )
                        break

            for tob, _, isl in trim_plinth_isls:
                if tob in plinth_obs:
                    continue
                if tob.get("vf_ground_z") is not None:
                    exp_gz = float(tob.get("vf_ground_z"))
                else:
                    # Sample several points along the plinth outer base perimeter against site_ground BVH
                    d = isl["dims"]
                    long_x = d.x >= d.y
                    sample_gzs = []
                    for f_s in (0.15, 0.50, 0.85):
                        sx = (isl["lo"].x + f_s * d.x) if long_x else isl["center"].x
                        sy = isl["center"].y if long_x else (isl["lo"].y + f_s * d.y)
                        gz_s = _sample_ground_z_under(bvh_ground, sx, sy, isl["hi"].z + 0.20, fallback_ground_z)
                        sample_gzs.append(gz_s)
                    exp_gz = min(sample_gzs) if sample_gzs else fallback_ground_z
                if isl["lo"].z > exp_gz + 0.003:
                    violations.append(
                        f"{tob.name}: floating plinth island at ({isl['center'].x:.2f}, {isl['center'].y:.2f}) "
                        f"(min_z={isl['lo'].z:.4f}m > ground_z={exp_gz:.4f}m + 3mm; "
                        f"gap={(isl['lo'].z - exp_gz) * 1000.0:.1f}mm)"
                    )

            # (4a-2) Missing Outer-Corner Miter Wedge Checks on Plinths & Horizontal Belt-Course Trims!
            if shell_bvh is not None and main_shell_obs:
                corner_trim_obs: list[bpy.types.Object] = []
                seen_ct: set[bpy.types.Object] = set()
                for ob_c in plinth_obs + facade_trim_obs:
                    if ob_c in seen_ct:
                        continue
                    role_c = _arch_role(ob_c)
                    low_c = ob_c.name.lower()
                    if (
                        role_c in ("plinth", "trim_belt")
                        or "plinth" in low_c
                        or any(k in low_c for k in ("belt_course", "beltcourse", "horizontal_trim"))
                    ):
                        seen_ct.add(ob_c)
                        corner_trim_obs.append(ob_c)
                if corner_trim_obs:
                    shell_entries_c = [(ob, ext_bms[ob][0]) for ob in main_shell_obs if ob in ext_bms]
                    trim_entries_c = [(ob, _get_arch_bm(ob)[0], _get_arch_bm(ob)[1]) for ob in corner_trim_obs]
                    violations.extend(
                        _audit_plinth_corner_miters(shell_entries_c, shell_bvh, trim_entries_c)
                    )

            # (4b) Cantilevered / Floating Pilaster Checks (tagged + fallback facade trim pilasters!)
            def _check_pilaster_island(owner_ob: bpy.types.Object, isl: dict) -> str | None:
                if owner_ob.get("vf_ground_z") is not None:
                    exp_gz = float(owner_ob.get("vf_ground_z"))
                else:
                    exp_gz = _sample_ground_z_under(
                        bvh_ground, isl["center"].x, isl["center"].y, isl["hi"].z + 0.20, fallback_ground_z
                    )
                if isl["lo"].z <= exp_gz + 0.05:
                    return None
                if support_bvh is None:
                    return None
                # Determine outward direction from building center (snapped to the pilaster's thin normal axis)
                d = isl["dims"]
                c = isl["center"]
                if d.x < d.y:
                    out_dir = Vector((1.0 if c.x >= bldg_cx else -1.0, 0.0, 0.0))
                else:
                    out_dir = Vector((0.0, 1.0 if c.y >= bldg_cy else -1.0, 0.0))
                u_dir = Vector((-out_dir.y, out_dir.x, 0.0))
                pil_out_max = max(isl["lo"].dot(out_dir), isl["hi"].dot(out_dir))
                pil_out_min = min(isl["lo"].dot(out_dir), isl["hi"].dot(out_dir))
                pil_u_c = c.dot(u_dir)

                # Probe straight DOWN starting 25mm ABOVE pilaster bottom (so both flush AND embedded
                # pilasters reliably hit the top face of any plinth/water-table below them!)
                z_probe_start = isl["lo"].z + 0.025
                # First check if outermost face (`pil_out_max - 0.003`) has support within 0.04m below pilaster base
                outer_probe = out_dir * (pil_out_max - 0.003) + u_dir * pil_u_c + Vector((0.0, 0.0, z_probe_start))
                loc_out, _, _, _ = support_bvh.ray_cast(outer_probe, Vector((0.0, 0.0, -1.0)), 0.14)
                if loc_out is not None and loc_out.z >= isl["lo"].z - 0.04:
                    return None  # Outer edge is solidly supported!

                # Scan inward from `pil_out_max` to `pil_out_min` in 2mm steps to measure exact cantilever overhang
                last_supported = pil_out_min
                n_steps = max(8, int(math.ceil((pil_out_max - pil_out_min) / 0.002)))
                for si in range(n_steps + 1):
                    t_s = si / float(n_steps)
                    p_out = pil_out_min + t_s * (pil_out_max - pil_out_min)
                    probe = out_dir * p_out + u_dir * pil_u_c + Vector((0.0, 0.0, z_probe_start))
                    loc_s, _, _, _ = support_bvh.ray_cast(probe, Vector((0.0, 0.0, -1.0)), 0.14)
                    if loc_s is not None and loc_s.z >= isl["lo"].z - 0.04:
                        last_supported = p_out
                overhang = pil_out_max - last_supported
                if overhang > 0.010:
                    return (
                        f"{owner_ob.name}: cantilevered/floating pilaster at ({c.x:.2f}, {c.y:.2f}, z={isl['lo'].z:.3f}m) "
                        f"overhangs plinth/wall support below by {overhang * 1000.0:.1f} mm (> 10.0 mm max)"
                    )
                return None

            reported_pil_zones: list[tuple[str, float, float]] = []
            for pil_ob in pilaster_obs:
                _, p_isls = _get_arch_bm(pil_ob)
                for isl in p_isls:
                    err = _check_pilaster_island(pil_ob, isl)
                    if err:
                        violations.append(err)
                        break

            for tob, _, isl in trim_pilaster_isls:
                if tob in pilaster_obs:
                    continue
                err = _check_pilaster_island(tob, isl)
                if err:
                    # Group identical facade run into at most 2 concise reports per wall face
                    c = isl["center"]
                    if sum(1 for rn, rx, ry in reported_pil_zones if rn == tob.name and (abs(rx - c.x) < 0.25 or abs(ry - c.y) < 0.25)) < 1:
                        reported_pil_zones.append((tob.name, c.x, c.y))
                        violations.append(err)

            # (4c) Stepped Parapet Coping Overhang (`> 40 mm`) & Unclosed Vertical Step Transition (`> 50 mm`)
            if shell_bvh is not None:
                coping_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, dict]] = []
                flashing_isls: list[dict] = []
                for cob in coping_obs:
                    bm_c, c_isls = _get_arch_bm(cob)
                    for isl in c_isls:
                        d_c = isl["dims"]
                        if max(d_c.x, d_c.y) >= 0.40 and 0.015 <= d_c.z <= 0.30:
                            coping_entries.append((cob, bm_c, isl))
                        elif d_c.z >= 0.10:
                            # Solid vertical return coping flashing island (e.g. from `build_parapet_coping`)
                            flashing_isls.append(isl)
                # When dedicated tagged `coping_obs` already exist, run parapet coping checks strictly on them
                # (avoid mistaking decorative marquee tower trims in `*Facade_Trim*` for parapet copings!)
                if not coping_entries:
                    for tob, bm_t, isl in trim_coping_isls:
                        if tob not in coping_obs:
                            coping_entries.append((tob, bm_t, isl))

                # Check unsupported overhanging coping ends (`> 40 mm` past masonry support below)
                def _ray_down_wall_support(px: float, py: float, z_lo: float, z_hi: float, ignore_key) -> float | None:
                    """Cast straight down from `z_hi - 0.005` ignoring self-island; return gap below `z_lo` (0 if flush/skirted)."""
                    z_start = max(z_lo + 0.015, z_hi - 0.005)
                    cur = Vector((px, py, z_start))
                    rem = (z_start - z_lo) + 0.25
                    for _ in range(6):
                        loc_d, _, ti_d, dist_d = shell_bvh.ray_cast(cur, Vector((0.0, 0.0, -1.0)), rem)
                        if loc_d is None or ti_d is None:
                            return None
                        if shell_tri_island[ti_d] == ignore_key:
                            step = dist_d + 1e-4
                            rem -= step
                            if rem <= 1e-4:
                                return None
                            cur = loc_d + Vector((0.0, 0.0, -1e-4))
                            continue
                        return max(0.0, z_lo - loc_d.z)
                    return None

                for cob, bm_c, isl in coping_entries:
                    d = isl["dims"]
                    long_x = d.x >= d.y
                    span = d.x if long_x else d.y
                    if span < 0.40:
                        continue
                    c = isl["center"]
                    self_key = (cob.name, isl["id"])
                    # Confirm this coping actually sits on masonry somewhere along its middle span
                    mid_gap = _ray_down_wall_support(c.x, c.y, isl["lo"].z, isl["hi"].z, self_key)
                    if mid_gap is None or mid_gap > 0.08:
                        continue
                    # Check both ends (near 0.0 and near 1.0 along the coping length)
                    perp_span = d.y if long_x else d.x
                    perp_offs = (0.0, -0.32 * perp_span, 0.32 * perp_span)
                    for end_sign, end_name in ((-1, "start"), (1, "end")):
                        unsupported_len = 0.0
                        max_walk = min(0.50, span * 0.45)
                        step_m = 0.010
                        n_walk = int(max_walk / step_m)
                        tip_pos = isl["lo"].x if (long_x and end_sign < 0) else (
                            isl["hi"].x if (long_x and end_sign > 0) else (
                                isl["lo"].y if end_sign < 0 else isl["hi"].y
                            )
                        )
                        inward = 1.0 if end_sign < 0 else -1.0
                        found_support = False
                        for wi in range(1, n_walk + 1):
                            off = wi * step_m
                            pos = tip_pos + inward * off
                            hit_any = False
                            for po in perp_offs:
                                px = pos if long_x else (c.x + po)
                                py = (c.y + po) if long_x else pos
                                gap_d = _ray_down_wall_support(px, py, isl["lo"].z, isl["hi"].z, self_key)
                                if gap_d is not None and gap_d <= 0.06:
                                    hit_any = True
                                    break
                            if hit_any:
                                found_support = True
                                unsupported_len = (wi - 1) * step_m
                                break
                        if not found_support:
                            unsupported_len = max_walk
                        if unsupported_len > 0.040:
                            violations.append(
                                f"{cob.name}: unsupported overhanging parapet coping {end_name} "
                                f"({unsupported_len * 1000.0:.1f} mm > 40.0 mm past masonry support at "
                                f"z={isl['lo'].z:.2f}m, ({c.x:.2f}, {c.y:.2f}))"
                            )
                            break

                # Check stepped parapet transitions (`> 50 mm` height step between adjacent coping runs)
                reported_step_zones: set[tuple[str, int, int]] = set()
                for i in range(len(coping_entries)):
                    cob_a, _, ia = coping_entries[i]
                    for j in range(i + 1, len(coping_entries)):
                        cob_b, _, ib = coping_entries[j]
                        dz_step = abs(ia["hi"].z - ib["hi"].z)
                        if not (0.05 < dz_step < 2.50):
                            continue
                        # Adjacent in XY within 0.45m
                        if not (
                            ia["lo"].x - 0.45 <= ib["hi"].x
                            and ia["hi"].x + 0.45 >= ib["lo"].x
                            and ia["lo"].y - 0.45 <= ib["hi"].y
                            and ia["hi"].y + 0.45 >= ib["lo"].y
                        ):
                            continue
                        hi_isl, lo_isl = (ia, ib) if ia["hi"].z > ib["hi"].z else (ib, ia)
                        hi_cob = cob_a if hi_isl is ia else cob_b
                        # Find XY overlap/junction midpoint between high and low coping
                        jx = 0.5 * (max(hi_isl["lo"].x, lo_isl["lo"].x) + min(hi_isl["hi"].x, lo_isl["hi"].x))
                        jy = 0.5 * (max(hi_isl["lo"].y, lo_isl["lo"].y) + min(hi_isl["hi"].y, lo_isl["hi"].y))
                        # Clamp junction to high coping bounds
                        jx = max(hi_isl["lo"].x, min(hi_isl["hi"].x, jx))
                        jy = max(hi_isl["lo"].y, min(hi_isl["hi"].y, jy))
                        z_mid_step = 0.5 * (lo_isl["hi"].z + hi_isl["lo"].z)
                        skey = (hi_cob.name, int(round(jx)), int(round(jy)))
                        if skey in reported_step_zones:
                            continue
                        # Accept verified physical vertical return coping flashing inside `coping_obs` covering `(jx, jy)` & step Z!
                        has_flashing = any(
                            fl["dims"].z >= max(0.10, dz_step * 0.65)
                            and (fl["lo"].x - 0.15) <= jx <= (fl["hi"].x + 0.15)
                            and (fl["lo"].y - 0.15) <= jy <= (fl["hi"].y + 0.15)
                            and fl["lo"].z <= (lo_isl["hi"].z + 0.03)
                            and fl["hi"].z >= (hi_isl["lo"].z - 0.03)
                            for fl in flashing_isls
                        )
                        if has_flashing:
                            continue
                        # Otherwise check if solid vertical riser exists directly below the high coping edge at the step
                        gap_v = _ray_down_wall_support(jx, jy, hi_isl["lo"].z, hi_isl["hi"].z, (hi_cob.name, hi_isl["id"]))
                        if gap_v is None or gap_v > 0.06:
                            reported_step_zones.add(skey)
                            violations.append(
                                f"{hi_cob.name}: unclosed stepped parapet vertical transition "
                                f"(step={dz_step:.3f}m at ({jx:.2f}, {jy:.2f}, z={z_mid_step:.2f}m) — "
                                f"missing vertical riser support / return coping flashing)"
                            )

            # ---- 5. Unwelded Overlapping Structural Walls / T-Junctions & Stepped Parapet Bulkhead Straddling ----
            # Collect structural masonry wall / bulkhead / partition islands ONLY
            # (`thickness >= 0.14 m`, `height >= 0.85 m`, `length >= 1.20 m`, non-glass)
            # -> excludes roof/floor slabs (`d.z < 0.85`), thin wainscot/trim (`t < 0.14`), columns, furniture, & truss pins!
            for iob in int_objs:
                if iob not in int_bms:
                    bm_i = _world_bmesh(iob, dg=dg, evaluated=True)
                    _, i_isls = _connected_islands_data(bm_i)
                    int_bms[iob] = (bm_i, i_isls)

            struct_wall_isls: list[dict] = []
            seen_struct_obs: set[bpy.types.Object] = set()
            for ob_src, (bm_src, isls_src), is_ext_shell in (
                [(ob, ext_bms[ob], True) for ob in ext_bms if ob in main_shell_obs]
                + [(ob, int_bms[ob], False) for ob in int_bms]
            ):
                if ob_src in seen_struct_obs:
                    continue
                seen_struct_obs.add(ob_src)
                low_s = ob_src.name.lower()
                if any(ex in low_s for ex in ("sidewalk", "road", "apron", "curb", "canopy", "marquee", "glaz", "window", "door")):
                    continue
                for isl in isls_src:
                    d = isl["dims"]
                    if min(d.x, d.y) < 0.14 or d.z < 0.85 or max(d.x, d.y) < 1.20:
                        continue
                    if _is_glass_island(ob_src, bm_src, isl):
                        continue
                    bvh_w = _bvh_from_island(bm_src, isl["faces"])
                    if bvh_w is None:
                        continue
                    struct_wall_isls.append(
                        {
                            "ob": ob_src,
                            "bm": bm_src,
                            "isl": isl,
                            "bvh": bvh_w,
                            "is_ext_shell": is_ext_shell,
                            "vol": float(d.x * d.y * d.z),
                        }
                    )

            def _shrunk_island_bvh(bm_s: bmesh.types.BMesh, isl_s: dict, shrink: float) -> BVHTree | None:
                lo_s, hi_s, d_s = isl_s["lo"], isl_s["hi"], isl_s["dims"]
                sx = min(shrink, 0.35 * d_s.x)
                sy = min(shrink, 0.35 * d_s.y)
                sz = min(shrink, 0.35 * d_s.z)
                v_map: dict[int, int] = {}
                s_verts: list[Vector] = []
                s_tris: list[tuple[int, int, int]] = []
                is_slab_like = min(d_s.x, d_s.y) <= 0.90
                for fi in isl_s["faces"]:
                    f = bm_s.faces[fi]
                    if len(f.verts) < 3:
                        continue
                    f_ids = []
                    for v in f.verts:
                        mapped = v_map.get(v.index)
                        if mapped is None:
                            mapped = len(s_verts)
                            v_map[v.index] = mapped
                            p = v.co
                            if is_slab_like:
                                nx = max(lo_s.x + sx, min(hi_s.x - sx, p.x))
                                ny = max(lo_s.y + sy, min(hi_s.y - sy, p.y))
                                nz = max(lo_s.z + sz, min(hi_s.z - sz, p.z))
                                s_verts.append(Vector((nx, ny, nz)))
                            else:
                                vn = v.normal
                                s_verts.append(p - vn * shrink if vn.length > 0.5 else p.copy())
                        f_ids.append(mapped)
                    for k in range(1, len(f_ids) - 1):
                        s_tris.append((f_ids[0], f_ids[k], f_ids[k + 1]))
                if not s_tris:
                    return None
                return BVHTree.FromPolygons(s_verts, s_tris, epsilon=0.0)

            # (5a) Cross-island & inter-object unwelded structural wall BVH overlaps
            for i in range(len(struct_wall_isls)):
                ea = struct_wall_isls[i]
                ia = ea["isl"]
                for j in range(i + 1, len(struct_wall_isls)):
                    eb = struct_wall_isls[j]
                    ib = eb["isl"]
                    same_ob = ea["ob"] == eb["ob"]
                    min_pen = 0.015 if same_ob else 0.012
                    ov_x = min(ia["hi"].x, ib["hi"].x) - max(ia["lo"].x, ib["lo"].x)
                    ov_y = min(ia["hi"].y, ib["hi"].y) - max(ia["lo"].y, ib["lo"].y)
                    ov_z = min(ia["hi"].z, ib["hi"].z) - max(ia["lo"].z, ib["lo"].z)
                    if ov_x <= min_pen or ov_y <= min_pen or ov_z <= max(min_pen, 0.05):
                        continue
                    raw_pairs = ea["bvh"].overlap(eb["bvh"])
                    if len(raw_pairs) < 4:
                        continue
                    # Shrink the smaller-volume wall island by `min_pen` to verify true 3D penetration depth > min_pen!
                    small, large = (ea, eb) if ea["vol"] <= eb["vol"] else (eb, ea)
                    bvh_shr = _shrunk_island_bvh(small["bm"], small["isl"], min_pen)
                    if bvh_shr is None or not bvh_shr.overlap(large["bvh"]):
                        continue
                    # Estimate penetration depth in mm for crisp diagnostic output
                    est_pen_mm = min_pen * 1000.0
                    for probe_d in (0.020, 0.025, 0.030, 0.035, 0.045, 0.060):
                        if probe_d <= min_pen:
                            continue
                        bvh_p = _shrunk_island_bvh(small["bm"], small["isl"], probe_d)
                        if bvh_p is not None and bvh_p.overlap(large["bvh"]):
                            est_pen_mm = probe_d * 1000.0
                        else:
                            break
                    if same_ob:
                        violations.append(
                            f"{ea['ob'].name}: unwelded overlapping structural wall/bulkhead islands "
                            f"(island {ia['id']} <-> island {ib['id']}, >= {est_pen_mm:.0f} mm penetration "
                            f"across {len(raw_pairs)} tri pairs — weld via WallShellBuilder.add_cross_wall / weld_wall_solids)"
                        )
                    else:
                        violations.append(
                            f"{ea['ob'].name} <-> {eb['ob'].name}: unwelded structural wall/partition T-junction "
                            f"overlap (island {ia['id']} <-> island {ib['id']}, >= {est_pen_mm:.0f} mm penetration "
                            f"across {len(raw_pairs)} tri pairs — weld or terminate flush at interior wall face)"
                        )

            # (5b) Stepped Parapet Bulkhead / Cross-Wall Step-Straddling Audit
            if shell_bvh is not None and bldg_h >= 2.50:
                parapet_steps = _detect_parapet_steps_geom(
                    [(ob, ext_bms[ob][0], ext_bms[ob][1]) for ob in ext_bms if ob in main_shell_obs],
                    shell_bvh,
                    z_bldg_min,
                    bldg_h,
                    bldg_cx,
                    bldg_cy,
                )
                reported_straddle: set[tuple[int, int]] = set()
                for st in parapet_steps:
                    p_st = st["pos"]
                    n_low = st["n_low"]
                    t_wall = st["t_wall"]
                    inward_t = st["inward_t"]
                    z_lo_s = st["z_low"]
                    z_hi_s = st["z_high"]
                    st_t0, st_t1 = st["t_min"], st["t_max"]
                    step_u = p_st.dot(n_low)
                    st_key = (int(round(p_st.x * 2.0)), int(round(p_st.y * 2.0)))

                    # (5b-1) Check separate orthogonal structural wall / bulkhead islands straddling this parapet step
                    for ew in struct_wall_isls:
                        w_isl = ew["isl"]
                        if ew["ob"].name == st["ob_name"] and w_isl["id"] == st["island_id"]:
                            continue
                        if w_isl["hi"].z <= z_lo_s + 0.04:
                            continue
                        w_pts = [ew["bm"].verts[vi].co for vi in w_isl["verts"]]
                        if not w_pts:
                            continue
                        w_ts = [p.dot(t_wall) for p in w_pts]
                        wt0, wt1 = min(w_ts), max(w_ts)
                        # Must meet or overlap the stepped parapet wall along `t_wall` (within 0.65 m)
                        if wt1 < st_t0 - 0.65 or wt0 > st_t1 + 0.65:
                            continue
                        hi_pts = [p for p in w_pts if p.z > z_lo_s + 0.04] or w_pts
                        us_hi = [p.dot(n_low) for p in hi_pts]
                        low_prot = max(us_hi) - step_u
                        high_ext = step_u - min(us_hi)
                        if low_prot > 0.012 and high_ext > 0.012:
                            reported_straddle.add(st_key)
                            violations.append(
                                f"{ew['ob'].name}: roof bulkhead / cross-wall (island {w_isl['id']}) straddles "
                                f"stepped parapet transition at ({p_st.x:.2f}, {p_st.y:.2f}, z={z_lo_s:.2f}->{z_hi_s:.2f}m), "
                                f"protruding {low_prot * 1000.0:.1f} mm past step plane onto low side (> 12.0 mm max — "
                                f"align bulkhead outer face flush with parapet step plane)"
                            )

                    # (5b-2) Also detect WELDED bulkhead corner stubs straddling the step plane right behind the parapet!
                    if st_key not in reported_straddle:
                        z_mid_s = 0.5 * (z_lo_s + z_hi_s)
                        t_inner = st["t_inner"]
                        for d_in in (0.10, 0.24):
                            p_probe_t = inward_t * (t_inner + d_in)
                            # Cast from 0.45 m into the low-side open roof air toward `-n_low` (high side)
                            p_low_air = n_low * (step_u + 0.45) + p_probe_t + Vector((0.0, 0.0, z_mid_s))
                            loc_l, hit_nl, _, _ = shell_bvh.ray_cast(p_low_air, -n_low, 0.44)
                            if loc_l is not None:
                                prot = loc_l.dot(n_low) - step_u
                                if 0.012 < prot < 0.40:
                                    # Confirm solid bulkhead also extends onto the high side (`u < step_u - 0.012`)
                                    p_hi_air = n_low * (step_u - 0.45) + p_probe_t + Vector((0.0, 0.0, z_mid_s))
                                    loc_h, _, _, _ = shell_bvh.ray_cast(p_hi_air, n_low, 0.44)
                                    if loc_h is not None and (step_u - loc_h.dot(n_low)) > 0.012:
                                        reported_straddle.add(st_key)
                                        violations.append(
                                            f"{st['ob_name']}: bulkhead / cross-wall straddles stepped parapet "
                                            f"transition at ({p_st.x:.2f}, {p_st.y:.2f}, z={z_lo_s:.2f}->{z_hi_s:.2f}m), "
                                            f"leaving a {prot * 1000.0:.1f} mm protruding corner stub on low side "
                                            f"(> 12.0 mm max — align bulkhead side face flush with step plane)"
                                        )
                                        break
        finally:
            for bm, _ in extra_bms.values():
                bm.free()
    finally:
        for bm, _ in ext_bms.values():
            bm.free()
        for bm, _ in int_bms.values():
            bm.free()

    return violations


def _detect_parapet_steps_geom(
    shell_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, list[dict]]],
    shell_bvh: BVHTree,
    z_bldg_min: float,
    bldg_h: float,
    bldg_cx: float,
    bldg_cy: float,
) -> list[dict]:
    """Detect physical stepped parapet height transitions (`dz > 0.05 m`) directly from exterior wall shell riser faces."""
    from mathutils import Vector

    if shell_bvh is None or bldg_h < 2.0:
        return []
    z_thresh = z_bldg_min + 0.65 * bldg_h
    steps: list[dict] = []

    for ob, bm, isls in shell_entries:
        for isl in isls:
            if isl["hi"].z < z_thresh:
                continue
            for fi in isl["faces"]:
                f = bm.faces[fi]
                if len(f.verts) < 3:
                    continue
                fn = f.normal
                if fn.length < 0.5 or abs(fn.z) > 0.20:
                    continue
                fpts = [v.co for v in f.verts]
                fz0 = min(p.z for p in fpts)
                fz1 = max(p.z for p in fpts)
                dz_f = fz1 - fz0
                if not (0.05 < dz_f < 2.50) or fz1 < z_thresh:
                    continue
                n_low = Vector((fn.x, fn.y, 0.0)).normalized()
                t_wall = Vector((-n_low.y, n_low.x, 0.0)).normalized()
                ts = [p.dot(t_wall) for p in fpts]
                t_min, t_max = min(ts), max(ts)
                w_f = t_max - t_min
                if not (0.12 <= w_f <= 0.85):
                    continue
                fc = f.calc_center_median()
                # Verify real stepped parapet: lower parapet top face on `+n_low` side AND higher top face on `-n_low` side
                p_low_top = Vector((fc.x, fc.y, fz1 + 0.25)) + n_low * 0.14
                p_hi_top = Vector((fc.x, fc.y, fz1 + 0.25)) - n_low * 0.14
                loc_lo, hn_lo, _, _ = shell_bvh.ray_cast(p_low_top, Vector((0.0, 0.0, -1.0)), dz_f + 0.45)
                loc_hi, hn_hi, _, _ = shell_bvh.ray_cast(p_hi_top, Vector((0.0, 0.0, -1.0)), 0.45)
                if (
                    loc_lo is None or hn_lo is None or hn_lo.z < 0.85 or abs(loc_lo.z - fz0) > 0.08
                    or loc_hi is None or hn_hi is None or hn_hi.z < 0.85 or abs(loc_hi.z - fz1) > 0.08
                ):
                    continue
                # Deduplicate triangulated pairs belonging to the same riser face
                dup = False
                for ex in steps:
                    if (
                        ex["n_low"].dot(n_low) > 0.95
                        and math.hypot(ex["pos"].x - fc.x, ex["pos"].y - fc.y) < 0.45
                    ):
                        ex["z_low"] = min(ex["z_low"], fz0)
                        ex["z_high"] = max(ex["z_high"], fz1)
                        ex["t_min"] = min(ex["t_min"], t_min)
                        ex["t_max"] = max(ex["t_max"], t_max)
                        dup = True
                        break
                if dup:
                    continue
                to_center = Vector((bldg_cx - fc.x, bldg_cy - fc.y, 0.0))
                inward_t = t_wall if to_center.dot(t_wall) >= 0.0 else -t_wall
                in_projs = [p.dot(inward_t) for p in fpts]
                steps.append(
                    {
                        "ob_name": ob.name,
                        "island_id": isl["id"],
                        "pos": Vector((fc.x, fc.y, 0.5 * (fz0 + fz1))),
                        "n_low": n_low,
                        "t_wall": t_wall,
                        "inward_t": inward_t,
                        "t_min": t_min,
                        "t_max": t_max,
                        "t_inner": max(in_projs),
                        "z_low": fz0,
                        "z_high": fz1,
                    }
                )
    return steps


def _audit_plinth_corner_miters(
    shell_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh]],
    shell_bvh: BVHTree,
    trim_entries: list[tuple[bpy.types.Object, bmesh.types.BMesh, list[dict]]],
) -> list[str]:
    """Detect missing outer-corner miter wedges on plinths & horizontal belt-course trims at sharp
    exterior wall corners (where two adjacent wall runs stop flat within `1..15 mm` of the corner
    edge leaving an exposed triangular/square `proj x proj` corner notch).
    """
    from mathutils import Vector

    if not shell_entries or shell_bvh is None or not trim_entries:
        return []

    def _extract_sharp_outer_corners(z_lo: float, z_hi: float) -> list[dict]:
        """Extract sharp convex outer wall corners (45..135 deg) from exterior wall shells at `[z_lo, z_hi]`."""
        z_mid = 0.5 * (z_lo + z_hi)
        wall_segs: list[dict] = []
        plane_runs: dict[tuple[int, int, int], list[tuple[float, float, float, Vector]]] = {}
        for _, bm_w in shell_entries:
            for f in bm_w.faces:
                if len(f.verts) < 3:
                    continue
                fn = f.normal
                if fn.length < 0.5 or abs(fn.z) > 0.20:
                    continue
                fpts = [v.co for v in f.verts]
                if min(p.z for p in fpts) > z_mid + 0.04 or max(p.z for p in fpts) < z_mid - 0.04:
                    continue
                n_xy = Vector((fn.x, fn.y, 0.0))
                if n_xy.length < 0.5:
                    continue
                n_xy.normalize()
                t_xy = Vector((-n_xy.y, n_xy.x, 0.0))
                d_pl = sum(p.dot(n_xy) for p in fpts) / len(fpts)
                ts = [p.dot(t_xy) for p in fpts]
                t0, t1 = min(ts), max(ts)
                if (t1 - t0) < 0.04:
                    continue
                key = (int(round(n_xy.x * 40.0)), int(round(n_xy.y * 40.0)), int(round(d_pl * 40.0)))
                plane_runs.setdefault(key, []).append((t0, t1, d_pl, n_xy))

        for items in plane_runs.values():
            n_xy = sum((it[3] for it in items), Vector((0.0, 0.0, 0.0))).normalized()
            t_xy = Vector((-n_xy.y, n_xy.x, 0.0))
            d_pl = sum(it[2] for it in items) / len(items)
            ivs = sorted((it[0], it[1]) for it in items)
            merged: list[list[float]] = []
            for a, b in ivs:
                if not merged or a > merged[-1][1] + 0.04:
                    merged.append([a, b])
                else:
                    merged[-1][1] = max(merged[-1][1], b)
            for a, b in merged:
                if (b - a) < 0.45:
                    continue
                pa = n_xy * d_pl + t_xy * a
                pb = n_xy * d_pl + t_xy * b
                wall_segs.append({"pa": pa, "pb": pb, "n": n_xy, "d": d_pl, "len": b - a})

        corners: list[dict] = []
        seen_c: set[tuple[int, int]] = set()
        for i in range(len(wall_segs)):
            sa = wall_segs[i]
            na = sa["n"]
            for j in range(i + 1, len(wall_segs)):
                sb = wall_segs[j]
                nb = sb["n"]
                dot_n = float(na.dot(nb))
                # Sharp corner between 45 and 135 degrees (excludes collinear walls & smooth filleted arcs!)
                if not (-0.72 <= dot_n <= 0.72):
                    continue
                det = na.x * nb.y - na.y * nb.x
                if abs(det) < 0.25:
                    continue
                cx = (sa["d"] * nb.y - na.y * sb["d"]) / det
                cy = (na.x * sb["d"] - sa["d"] * nb.x) / det
                pc = Vector((cx, cy, 0.0))

                da_a = (sa["pa"] - pc).length
                da_b = (sa["pb"] - pc).length
                db_a = (sb["pa"] - pc).length
                db_b = (sb["pb"] - pc).length
                if min(da_a, da_b) > 0.045 or min(db_a, db_b) > 0.045:
                    continue

                ta = (sa["pb"] - sa["pa"]).normalized() if da_a <= da_b else (sa["pa"] - sa["pb"]).normalized()
                tb = (sb["pb"] - sb["pa"]).normalized() if db_a <= db_b else (sb["pa"] - sb["pb"]).normalized()
                # Convex outer corner test: each wall runs BEHIND the other wall's outward normal plane!
                if ta.dot(nb) > -0.25 or tb.dot(na) > -0.25:
                    continue

                # Confirm outward corner bisector points into open exterior air (not interior room)
                n_bis = (na + nb)
                if n_bis.length < 1e-6:
                    continue
                n_bis.normalize()
                p_air_start = Vector((cx, cy, z_mid)) + n_bis * 0.04
                loc_air, _, _, d_air = shell_bvh.ray_cast(p_air_start, n_bis, 0.30)
                if loc_air is not None and d_air is not None and d_air < 0.25:
                    continue

                ckey = (int(round(cx * 5.0)), int(round(cy * 5.0)))
                if ckey in seen_c:
                    continue
                seen_c.add(ckey)
                corners.append(
                    {
                        "pos": Vector((cx, cy, 0.0)),
                        "na": na,
                        "ta": ta,
                        "nb": nb,
                        "tb": tb,
                        "det": det,
                    }
                )
        return corners

    violations: list[str] = []
    for tob, bm_t, t_isls in trim_entries:
        if not t_isls or len(bm_t.faces) == 0:
            continue
        bvh_t = BVHTree.FromBMesh(bm_t)
        # Cluster trim islands into horizontal Z bands (handles both single plinth & multi-belt trim objects)
        z_bands: list[list[float]] = []
        for isl in t_isls:
            dz = float(isl["dims"].z)
            if not (0.025 <= dz <= 1.20):
                continue
            if max(float(isl["dims"].x), float(isl["dims"].y)) < 0.40:
                continue
            zl, zh = float(isl["lo"].z), float(isl["hi"].z)
            merged = False
            for zb in z_bands:
                if zl <= zb[1] + 0.04 and zh >= zb[0] - 0.04:
                    zb[0] = min(zb[0], zl)
                    zb[1] = max(zb[1], zh)
                    merged = True
                    break
            if not merged:
                z_bands.append([zl, zh])

        reported_corners: set[tuple[int, int, int]] = set()
        for z_lo, z_hi in z_bands:
            z_mid = 0.5 * (z_lo + z_hi)
            corners = _extract_sharp_outer_corners(z_lo, z_hi)
            for cinfo in corners:
                pc = cinfo["pos"]
                na, ta = cinfo["na"], cinfo["ta"]
                nb, tb = cinfo["nb"], cinfo["tb"]
                det = cinfo["det"]

                # Measure projection of plinth/belt on BOTH adjacent walls away from corner (0.10m & 0.24m)
                def _measure_proj(n_w: Vector, t_w: Vector) -> float | None:
                    projs = []
                    for d_along in (0.10, 0.24):
                        p_s = Vector((pc.x, pc.y, z_mid)) + t_w * d_along + n_w * 0.35
                        loc, _, _, _ = bvh_t.ray_cast(p_s, -n_w, 0.37)
                        if loc is not None:
                            pr = (loc - Vector((pc.x, pc.y, z_mid))).dot(n_w)
                            if 0.012 <= pr <= 0.35:
                                projs.append(float(pr))
                    return min(projs) if len(projs) == 2 else None

                proj_a = _measure_proj(na, ta)
                proj_b = _measure_proj(nb, tb)
                if proj_a is None or proj_b is None:
                    continue

                proj = min(proj_a, proj_b)
                # Confirm BOTH runs actually reach near the corner (`<= 18 mm` from corner line — skips doors/openings!)
                near_a_pt = Vector((pc.x, pc.y, z_mid)) + ta * 0.018 + na * 0.35
                near_b_pt = Vector((pc.x, pc.y, z_mid)) + tb * 0.018 + nb * 0.35
                loc_na, _, _, _ = bvh_t.ray_cast(near_a_pt, -na, 0.37)
                loc_nb, _, _, _ = bvh_t.ray_cast(near_b_pt, -nb, 0.37)
                if loc_na is None or loc_nb is None:
                    continue
                if (loc_na - Vector((pc.x, pc.y, z_mid))).dot(na) < 0.010:
                    continue
                if (loc_nb - Vector((pc.x, pc.y, z_mid))).dot(nb) < 0.010:
                    continue

                # Compute exact miter corner offset solving `v_m · na = proj` and `v_m · nb = proj`
                vx = (proj * nb.y - na.y * proj) / det
                vy = (na.x * proj - proj * nb.x) / det
                v_miter = Vector((vx, vy, 0.0))

                # Probe outer corner wedge interior at 0.35 and 0.60 of miter offset
                # (a mitered OR 45-deg chamfered corner hits solid trim at 0.35; a flat-stopped notch hits AIR at both!)
                hit_corner = False
                for frac in (0.35, 0.60):
                    pt_c = pc + v_miter * frac
                    loc_dn, _, _, _ = bvh_t.ray_cast(
                        Vector((pt_c.x, pt_c.y, z_hi + 0.08)),
                        Vector((0.0, 0.0, -1.0)),
                        (z_hi - z_lo) + 0.12,
                    )
                    if loc_dn is not None and loc_dn.z >= z_lo + 0.15 * (z_hi - z_lo):
                        hit_corner = True
                        break

                if not hit_corner:
                    rkey = (int(round(pc.x * 5.0)), int(round(pc.y * 5.0)), int(round(z_mid * 5.0)))
                    if rkey not in reported_corners:
                        reported_corners.add(rkey)
                        violations.append(
                            f"{tob.name}: missing outer-corner miter wedge at sharp wall corner "
                            f"({pc.x:.2f}, {pc.y:.2f}, z=[{z_lo:.2f},{z_hi:.2f}]m, proj={proj * 1000.0:.0f}mm — "
                            f"both adjacent plinth/trim runs stop flat leaving an exposed corner notch; "
                            f"wrap closed sweep cleanly across s=0)"
                        )

    return violations


def audit_site_ground_continuity(objs, wall_objs=None) -> list[str]:
    """Audit site pavement, road, curb, sidewalk & apron continuity (when site meshes exist).

    No-op on building-only scenes (`include_roads=False` with ZERO site meshes).
    Hard QA Error gates:
    1. Narrow linear seam cracks / trenches (`1.5 .. 35.0 mm`): detects axis-aligned slab edges
       separated by `1.5 .. 35 mm` where midpoint probes fall into a sudden vertical drop (`>= 8 mm`
       below BOTH adjacent sides) OR hit void air while both adjacent sides hit `site_ground`.
    2. Enclosed site pavement pits / holes (`0.06 m` XY grid): detects interior void holes OR
       abrupt sunken pits (`>= 45 mm` below ALL 4 cardinal rims within `<= 1.2 m` with abrupt rim
       step-downs), cleanly ignoring smooth sloped ramps, continuous road-to-curb edges, L-shaped
       outer road boundaries, and building interiors.
    3. Non-Manifold Site Pavement Tear Check: on every thick closed `site_ground` pavement/road/
       curb/sidewalk/apron slab island (`dims.z >= 0.030 m`, skipping thin paint stripe decals
       `< 3 cm` thick), verifies `0` non-manifold / open boundary edges (`len(e.link_faces) != 2`)
       to catch T-junction slab tears immediately.
    """
    import numpy as np
    from mathutils import Vector

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    site_excl = (
        "wall", "shell", "roof", "parapet", "plinth", "pilaster", "canopy", "marquee",
        "awning", "door", "window", "glaz", "curtain", "vent", "louver", "hvac", "sign",
        "lamp", "light", "pole", "bulb", "neon", "bollard", "hydrant", "palm", "tree",
        "hedge", "botanical", "plant", "chair", "table", "stool", "bench", "vehicle",
        "car", "lift", "wheel", "brake", "umbrella", "trash", "bin",
    )
    site_kw = ("roadandcurbs", "sidewalksandapron", "sidewalk", "apron", "pavement", "road", "ground_slab", "plaza")

    site_objs: list[bpy.types.Object] = []
    for ob in meshes:
        role = _arch_role(ob)
        cls = str(ob.get("vf_detail_class") or "").strip().lower()
        low = ob.name.lower()
        if role == "site_ground" or cls == "site_ground":
            site_objs.append(ob)
            continue
        if any(k in low for k in site_kw) and not any(ex in low for ex in site_excl):
            site_objs.append(ob)

    if not site_objs:
        return []

    site_set = set(site_objs)
    if wall_objs is not None:
        bldg_cands = [o for o in wall_objs if o is not None and o.type == "MESH" and o not in site_set]
    else:
        bldg_cands = []
    bldg_cand_set = set(bldg_cands)
    # Also include interior floor slabs & architectural wall shells as valid building-interior solid mask
    for ob in meshes:
        if ob in site_set or ob in bldg_cand_set:
            continue
        low = ob.name.lower()
        if any(ex in low for ex in ("canopy", "marquee", "awning", "patio", "balcony", "eyebrow", "breeze", "sign")):
            continue
        if _is_wall_shell_candidate(ob) or any(k in low for k in ("interior", "floor_slab", "_floor")):
            bldg_cands.append(ob)
            bldg_cand_set.add(ob)

    # 1. Build unified world-space BVH of all `site_ground` meshes (+ building floor/wall-base solid mask)
    u_verts: list[Vector] = []
    u_tris: list[tuple[int, int, int]] = []
    u_is_bldg: list[bool] = []
    site_x_edges: list[float] = []
    site_y_edges: list[float] = []
    site_xs: list[float] = []
    site_ys: list[float] = []
    site_zs: list[float] = []
    pavement_nm_viols: list[str] = []

    for sob in site_objs:
        bm = _world_bmesh(sob, dg=dg, evaluated=True)
        try:
            # Pass 3 pre-triangulation inspection: detect non-manifold / open boundary edges on thick closed
            # site pavement slab islands (`dims.z >= 0.030 m`, skipping thin paint stripe decals < 3 cm thick).
            vert_isl_s, isls_s = _connected_islands_data(bm)
            if isls_s:
                nm_by_isl: dict[int, list] = {}
                for e in bm.edges:
                    if len(e.link_faces) != 2:
                        gi = vert_isl_s[e.verts[0].index]
                        nm_by_isl.setdefault(gi, []).append(e)
                for isl in isls_s:
                    if float(isl["dims"].z) < 0.030 or not isl["faces"]:
                        continue
                    nm_edges = nm_by_isl.get(isl["id"])
                    if nm_edges:
                        samples: list[str] = []
                        seen_pts: set[tuple[float, float]] = set()
                        for e in nm_edges:
                            mid = (e.verts[0].co + e.verts[1].co) * 0.5
                            pk = (round(float(mid.x), 2), round(float(mid.y), 2))
                            if pk not in seen_pts:
                                seen_pts.add(pk)
                                samples.append(f"({mid.x:.2f}, {mid.y:.2f}, {mid.z:.2f})")
                                if len(samples) >= 4:
                                    break
                        if not samples:
                            mid = (nm_edges[0].verts[0].co + nm_edges[0].verts[1].co) * 0.5
                            samples.append(f"({mid.x:.2f}, {mid.y:.2f}, {mid.z:.2f})")
                        pavement_nm_viols.append(
                            f"{sob.name}: non-manifold site pavement tear on slab island {isl['id']} "
                            f"(dims.z={float(isl['dims'].z) * 1000.0:.0f}mm, {len(nm_edges)} non-manifold/open "
                            f"boundary edges, e.g. {', '.join(samples)})"
                        )

            # Triangulate concave n-gons properly before building BVH so pierced holes never get bridged by fan-triangulation!
            ngons = [f for f in bm.faces if len(f.verts) > 4]
            if ngons:
                bmesh.ops.triangulate(bm, faces=ngons)
                bm.verts.ensure_lookup_table()
                bm.edges.ensure_lookup_table()
                bm.faces.ensure_lookup_table()
                bm.normal_update()
            base = len(u_verts)
            for v in bm.verts:
                u_verts.append(v.co.copy())
                site_xs.append(float(v.co.x))
                site_ys.append(float(v.co.y))
                site_zs.append(float(v.co.z))
            for f in bm.faces:
                if len(f.verts) < 3:
                    continue
                fn = f.normal
                if fn.length > 0.5 and abs(fn.z) < 0.35:
                    if abs(fn.x) > 0.90:
                        site_x_edges.append(float(f.calc_center_median().x))
                    elif abs(fn.y) > 0.90:
                        site_y_edges.append(float(f.calc_center_median().y))
                v0 = base + f.verts[0].index
                for k in range(1, len(f.verts) - 1):
                    u_tris.append((v0, base + f.verts[k].index, base + f.verts[k + 1].index))
                    u_is_bldg.append(False)
            for e in bm.edges:
                if len(e.link_faces) == 1:
                    p0, p1 = e.verts[0].co, e.verts[1].co
                    dx, dy = abs(p1.x - p0.x), abs(p1.y - p0.y)
                    if dx < 1e-3 and dy > 0.05:
                        site_x_edges.append(0.5 * (float(p0.x) + float(p1.x)))
                    elif dy < 1e-3 and dx > 0.05:
                        site_y_edges.append(0.5 * (float(p0.y) + float(p1.y)))
        finally:
            bm.free()

    if not u_tris or not site_xs:
        return pavement_nm_viols

    sx0, sx1 = min(site_xs), max(site_xs)
    sy0, sy1 = min(site_ys), max(site_ys)
    sz0, sz1 = min(site_zs), max(site_zs)
    span_x = sx1 - sx0
    span_y = sy1 - sy0
    if span_x < 0.5 or span_y < 0.5:
        return pavement_nm_viols

    # Add building floor slabs & ground-level wall footprints (`z <= sz1 + 0.65`) to unified BVH as valid solid mask!
    bldg_z_cap = sz1 + 0.65
    bldg_mask_verts: list[Vector] = []
    bldg_mask_tris: list[tuple[int, int, int]] = []
    for bob in bldg_cands:
        bm = _world_bmesh(bob, dg=dg, evaluated=True)
        try:
            ngons = [f for f in bm.faces if len(f.verts) > 4]
            if ngons:
                bmesh.ops.triangulate(bm, faces=ngons)
                bm.verts.ensure_lookup_table()
                bm.faces.ensure_lookup_table()
                bm.normal_update()
            v_map_u: dict[int, int] = {}
            v_map_b: dict[int, int] = {}
            for f in bm.faces:
                if len(f.verts) < 3:
                    continue
                fzs = [v.co.z for v in f.verts]
                if min(fzs) > bldg_z_cap or max(fzs) < sz0 - 0.50:
                    continue
                # Include horizontal floor/slab faces & low wall footprints (avoid roof/canopy overhangs!)
                if max(fzs) > bldg_z_cap + 0.15 and abs(f.normal.z) < 0.50:
                    continue
                u_ids = []
                b_ids = []
                for v in f.verts:
                    vi = v.index
                    mu = v_map_u.get(vi)
                    if mu is None:
                        mu = len(u_verts)
                        v_map_u[vi] = mu
                        u_verts.append(v.co.copy())
                    u_ids.append(mu)
                    mb = v_map_b.get(vi)
                    if mb is None:
                        mb = len(bldg_mask_verts)
                        v_map_b[vi] = mb
                        bldg_mask_verts.append(v.co.copy())
                    b_ids.append(mb)
                for k in range(1, len(u_ids) - 1):
                    u_tris.append((u_ids[0], u_ids[k], u_ids[k + 1]))
                    u_is_bldg.append(True)
                    bldg_mask_tris.append((b_ids[0], b_ids[k], b_ids[k + 1]))
        finally:
            bm.free()

    unified_bvh = BVHTree.FromPolygons(u_verts, u_tris, epsilon=0.0)
    bldg_bvh = BVHTree.FromPolygons(bldg_mask_verts, bldg_mask_tris, epsilon=0.0) if bldg_mask_tris else None

    z_cast_top = sz1 + 0.80
    z_cast_dist = (z_cast_top - sz0) + 1.00
    down_vec = Vector((0.0, 0.0, -1.0))

    def _sample_surface(x: float, y: float) -> tuple[float | None, bool, float]:
        """Return `(z_hit, is_bldg_hit, normal_z)` at `(x, y)` on `unified_bvh`."""
        loc, hit_n, ti, _ = unified_bvh.ray_cast(Vector((x, y, z_cast_top)), down_vec, z_cast_dist)
        if loc is None or ti is None:
            return None, False, 0.0
        nz = float(hit_n.z) if hit_n is not None else 1.0
        return float(loc.z), bool(u_is_bldg[ti]), nz

    def _cluster_coords(vals: list[float], eps: float = 0.0008) -> list[float]:
        if not vals:
            return []
        sv = sorted(vals)
        out: list[float] = []
        acc = sv[0]
        cnt = 1
        prev = sv[0]
        for v in sv[1:]:
            if v - prev <= eps:
                acc += v
                cnt += 1
            else:
                out.append(acc / cnt)
                acc = v
                cnt = 1
            prev = v
        out.append(acc / cnt)
        return out

    violations: list[str] = []

    # ---- Pass 1: Narrow Linear Seam Cracks / Trenches (1.5 .. 35.0 mm) ----
    cx_list = _cluster_coords(site_x_edges if site_x_edges else site_xs)
    cy_list = _cluster_coords(site_y_edges if site_y_edges else site_ys)
    reported_x_seams: list[tuple[float, float]] = []
    reported_y_seams: list[tuple[float, float]] = []

    for axis_name, coords, t_min, t_max, rep_list in (
        ("X", cx_list, sy0, sy1, reported_x_seams),
        ("Y", cy_list, sx0, sx1, reported_y_seams),
    ):
        # Collect raw failing narrow seam intervals first so adjacent slivers of one gap merge cleanly
        raw_hits: list[dict] = []
        n_probes = max(24, min(160, int(round((t_max - t_min) / 0.35))))
        for a, b in zip(coords, coords[1:]):
            w = b - a
            if not (0.0015 <= w <= 0.035):
                continue
            mid = 0.5 * (a + b)
            off_near = max(0.05, 0.5 * w + 0.025)
            off_wide = max(0.15, 0.5 * w + 0.06)
            fail_ts: list[float] = []
            max_drop = 0.0
            has_void = False
            for pi in range(n_probes):
                t = t_min + ((pi + 0.5) / n_probes) * (t_max - t_min)
                if axis_name == "X":
                    px, py = mid, t
                    lx, ly, rx, ry = mid - off_near, t, mid + off_near, t
                    wlx, wly, wrx, wry = mid - off_wide, t, mid + off_wide, t
                else:
                    px, py = t, mid
                    lx, ly, rx, ry = t, mid - off_near, t, mid + off_near
                    wlx, wly, wrx, wry = t, mid - off_wide, t, mid + off_wide

                zm, b_m, _ = _sample_surface(px, py)
                if b_m:
                    continue  # Covered cleanly by interior building floor/wall mask
                zl, _, nzl = _sample_surface(lx, ly)
                zr, _, nzr = _sample_surface(rx, ry)

                is_crack = False
                if zm is None:
                    # Void crack if BOTH sides at +-off_wide hit solid ground
                    zwl, _, _ = _sample_surface(wlx, wly)
                    zwr, _, _ = _sample_surface(wrx, wry)
                    if zwl is not None and zwr is not None:
                        is_crack = True
                        has_void = True
                elif zl is not None and zr is not None and nzl > 0.70 and nzr > 0.70:
                    drop = min(zl, zr) - zm
                    if drop >= 0.008:
                        is_crack = True
                        if drop > max_drop:
                            max_drop = drop

                if is_crack:
                    fail_ts.append(t)

            if len(fail_ts) >= 2:
                raw_hits.append(
                    {
                        "a": a,
                        "b": b,
                        "t0": min(fail_ts),
                        "t1": max(fail_ts),
                        "count": len(fail_ts),
                        "max_drop": max_drop,
                        "has_void": has_void,
                    }
                )

        # Merge adjacent/overlapping seam intervals within 25 mm on the same axis & overlapping transverse span
        merged_hits: list[dict] = []
        for h in raw_hits:
            merged = False
            for m in merged_hits:
                if h["a"] <= m["b"] + 0.025 and h["t0"] <= m["t1"] + 0.50 and h["t1"] >= m["t0"] - 0.50:
                    m["b"] = max(m["b"], h["b"])
                    m["t0"] = min(m["t0"], h["t0"])
                    m["t1"] = max(m["t1"], h["t1"])
                    m["count"] = max(m["count"], h["count"])
                    m["max_drop"] = max(m["max_drop"], h["max_drop"])
                    m["has_void"] = m["has_void"] or h["has_void"]
                    merged = True
                    break
            if not merged:
                merged_hits.append(dict(h))

        for m in merged_hits:
            w_mm = (m["b"] - m["a"]) * 1000.0
            mid_v = 0.5 * (m["a"] + m["b"])
            rep_list.append((m["a"], m["b"]))
            other_axis = "Y" if axis_name == "X" else "X"
            desc = "open void" if m["has_void"] else f"{m['max_drop'] * 1000.0:.0f} mm vertical drop"
            violations.append(
                f"site pavement seam crack/trench of {w_mm:.1f} mm at {axis_name}={mid_v:.3f}m "
                f"({axis_name}=[{m['a']:.3f}..{m['b']:.3f}], {other_axis}=[{m['t0']:.2f}..{m['t1']:.2f}], {desc})"
            )

    # ---- Pass 2: Enclosed Site Pavement Pit / Hole Grid Scan (`0.06 m` XY grid) ----
    step = max(0.06, max(span_x, span_y) / 650.0)
    nx = max(3, int(math.floor(span_x / step)))
    ny = max(3, int(math.floor(span_y / step)))
    xs_g = sx0 + (np.arange(nx, dtype=np.float64) + 0.5) * (span_x / nx)
    ys_g = sy0 + (np.arange(ny, dtype=np.float64) + 0.5) * (span_y / ny)
    dx_g = span_x / nx
    dy_g = span_y / ny

    z_grid = np.full((nx, ny), np.nan, dtype=np.float64)
    bldg_grid = np.zeros((nx, ny), dtype=bool)
    for ix in range(nx):
        px = float(xs_g[ix])
        for iy in range(ny):
            py = float(ys_g[iy])
            zh, is_b, _ = _sample_surface(px, py)
            if zh is not None:
                z_grid[ix, iy] = zh
                bldg_grid[ix, iy] = is_b

    r_far_x = max(2, int(math.ceil(1.20 / dx_g)))
    r_far_y = max(2, int(math.ceil(1.20 / dy_g)))
    r_near_x = max(1, int(math.ceil(0.35 / dx_g)))
    r_near_y = max(1, int(math.ceil(0.35 / dy_g)))

    def _dir_max_finite(arr: np.ndarray, radius: int, axis: int, direction: int) -> tuple[np.ndarray, np.ndarray]:
        """Compute `(max_val, any_valid)` strictly within `1..radius` cells along `axis` in `direction` (+1 or -1)."""
        out_max = np.full_like(arr, -np.inf)
        out_any = np.zeros(arr.shape, dtype=bool)
        fin = np.isfinite(arr)
        n_dim = arr.shape[axis]
        lim = min(radius, n_dim - 1)
        for k in range(1, lim + 1):
            if axis == 0:
                if direction > 0:
                    sl_dst = (slice(0, n_dim - k), slice(None))
                    sl_src = (slice(k, n_dim), slice(None))
                else:
                    sl_dst = (slice(k, n_dim), slice(None))
                    sl_src = (slice(0, n_dim - k), slice(None))
            else:
                if direction > 0:
                    sl_dst = (slice(None), slice(0, n_dim - k))
                    sl_src = (slice(None), slice(k, n_dim))
                else:
                    sl_dst = (slice(None), slice(k, n_dim))
                    sl_src = (slice(None), slice(0, n_dim - k))
            src_f = fin[sl_src]
            out_any[sl_dst] |= src_f
            src_v = np.where(src_f, arr[sl_src], -np.inf)
            out_max[sl_dst] = np.maximum(out_max[sl_dst], src_v)
        return out_max, out_any

    max_px_far, any_px_far = _dir_max_finite(z_grid, r_far_x, 0, +1)
    max_nx_far, any_nx_far = _dir_max_finite(z_grid, r_far_x, 0, -1)
    max_py_far, any_py_far = _dir_max_finite(z_grid, r_far_y, 1, +1)
    max_ny_far, any_ny_far = _dir_max_finite(z_grid, r_far_y, 1, -1)

    max_px_near, _ = _dir_max_finite(z_grid, r_near_x, 0, +1)
    max_nx_near, _ = _dir_max_finite(z_grid, r_near_x, 0, -1)
    max_py_near, _ = _dir_max_finite(z_grid, r_near_y, 1, +1)
    max_ny_near, _ = _dir_max_finite(z_grid, r_near_y, 1, -1)

    # Condition A: Enclosed void pit (NaN cell surrounded in all 4 cardinal directions within <= 1.2 m)
    void_mask = (~np.isfinite(z_grid)) & any_px_far & any_nx_far & any_py_far & any_ny_far

    # Condition B: Enclosed sunken pit (>= 45 mm below all 4 cardinal rims within <= 1.2 m,
    # and on narrow sides within <= 0.35 m; verify abrupt rim step so smooth ramps/curbs never false-hit!)
    valid_ext = np.isfinite(z_grid) & (~bldg_grid)
    thresh = z_grid + 0.045
    enclosed_4_far = (
        valid_ext
        & (max_px_far >= thresh)
        & (max_nx_far >= thresh)
        & (max_py_far >= thresh)
        & (max_ny_far >= thresh)
    )
    narrow_pair = (
        ((max_px_near >= thresh) & (max_nx_near >= thresh))
        | ((max_py_near >= thresh) & (max_ny_near >= thresh))
    )
    cand_sunken = enclosed_4_far & narrow_pair

    # Confirm abrupt rim transitions on candidate sunken cells (reject smooth bowls/ramps!)
    sunken_mask = np.zeros((nx, ny), dtype=bool)
    cand_coords = np.argwhere(cand_sunken)
    abrupt_span_x = max(2, int(math.ceil(0.18 / dx_g)))
    abrupt_span_y = max(2, int(math.ceil(0.18 / dy_g)))
    for ix_i, iy_i in cand_coords:
        ix, iy = int(ix_i), int(iy_i)
        z0 = float(z_grid[ix, iy])
        abrupt_dirs = 0
        for d_ax, d_sgn, r_lim, ab_span in (
            (0, +1, r_far_x, abrupt_span_x),
            (0, -1, r_far_x, abrupt_span_x),
            (1, +1, r_far_y, abrupt_span_y),
            (1, -1, r_far_y, abrupt_span_y),
        ):
            for k in range(1, r_lim + 1):
                jx = ix + (d_sgn * k if d_ax == 0 else 0)
                jy = iy + (d_sgn * k if d_ax == 1 else 0)
                if not (0 <= jx < nx and 0 <= jy < ny):
                    break
                zv = z_grid[jx, jy]
                if np.isfinite(zv) and zv >= z0 + 0.045:
                    # Check local jump across <= 0.18 m right before this rim
                    k_prev = max(0, k - ab_span)
                    px_i = ix + (d_sgn * k_prev if d_ax == 0 else 0)
                    py_i = iy + (d_sgn * k_prev if d_ax == 1 else 0)
                    zp = z_grid[px_i, py_i]
                    if np.isfinite(zp) and (zv - zp) >= 0.035:
                        abrupt_dirs += 1
                    break
        if abrupt_dirs >= 3:
            sunken_mask[ix, iy] = True

    # Mask out cells that sit directly on an already-reported Pass 1 narrow linear seam crack
    seam_mask = np.zeros((nx, ny), dtype=bool)
    for a, b in reported_x_seams:
        seam_mask[(xs_g >= a - dx_g) & (xs_g <= b + dx_g), :] = True
    for a, b in reported_y_seams:
        seam_mask[:, (ys_g >= a - dy_g) & (ys_g <= b + dy_g)] = True

    pit_mask = (void_mask | sunken_mask) & (~seam_mask)
    if np.any(pit_mask):
        visited = np.zeros((nx, ny), dtype=bool)
        pit_indices = np.argwhere(pit_mask)
        for ix_i, iy_i in pit_indices:
            ix0, iy0 = int(ix_i), int(iy_i)
            if visited[ix0, iy0]:
                continue
            stack = [(ix0, iy0)]
            visited[ix0, iy0] = True
            comp: list[tuple[int, int]] = []
            while stack:
                cx_i, cy_i = stack.pop()
                comp.append((cx_i, cy_i))
                for ox, oy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx_i, ny_i = cx_i + ox, cy_i + oy
                    if 0 <= nx_i < nx and 0 <= ny_i < ny and pit_mask[nx_i, ny_i] and not visited[nx_i, ny_i]:
                        visited[nx_i, ny_i] = True
                        stack.append((nx_i, ny_i))
            # Filter single-cell numerical grazing noise (`>= 4` cells ~ >= 0.014 m^2, or >= 2 void cells)
            has_void_comp = any(void_mask[ci, cj] for ci, cj in comp)
            if len(comp) < (2 if has_void_comp else 4):
                continue
            cxs = [float(xs_g[ci]) for ci, _ in comp]
            cys = [float(ys_g[cj]) for _, cj in comp]
            px0, px1 = min(cxs) - 0.5 * dx_g, max(cxs) + 0.5 * dx_g
            py0, py1 = min(cys) - 0.5 * dy_g, max(cys) + 0.5 * dy_g
            pcx, pcy = 0.5 * (px0 + px1), 0.5 * (py0 + py1)
            if has_void_comp:
                detail_str = "open void pit"
            else:
                z_pit_min = min(float(z_grid[ci, cj]) for ci, cj in comp if np.isfinite(z_grid[ci, cj]))
                rim_max = max(
                    float(min(max_px_far[ci, cj], max_nx_far[ci, cj], max_py_far[ci, cj], max_ny_far[ci, cj]))
                    for ci, cj in comp
                )
                detail_str = f"drop={(rim_max - z_pit_min) * 1000.0:.0f} mm"
            violations.append(
                f"enclosed site pavement pit/hole near ({pcx:.2f}, {pcy:.2f}) "
                f"(X=[{px0:.2f}..{px1:.2f}], Y=[{py0:.2f}..{py1:.2f}], {detail_str})"
            )

    # ---- Pass 3: Non-Manifold Site Pavement Tear Check ----
    if pavement_nm_viols:
        violations.extend(pavement_nm_viols)

    return violations


def _name_tokens(name: str) -> set[str]:
    """Split CamelCase / snake_case / hyphenated Blender names into lowercase tokens (prevents 'tree' matching 'street')."""
    import re

    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    parts = [p.lower() for p in re.split(r"[^A-Za-z0-9]+", spaced) if p]
    return set(parts)


def _infer_detail_class(ob: bpy.types.Object) -> str:
    """Classify `ob` into one of `vflib.detail.DETAIL_CLASSES` (explicit `vf_detail_class` wins,
    except architectural door/track assemblies from `vflib.doors` are bucketed with architectural
    openings/hardware rather than sculpted `hero_prop` density floors)."""
    from . import detail as vf_detail

    role = str(ob.get("sc_role") or "").strip().lower()
    aset = str(ob.get("vf_asset_set") or "").strip().lower()
    low = ob.name.lower()

    # Architectural door leaves, sectional bay door frames, and door track/opener assemblies
    # are governed by architectural door/sectional audits rather than sculpted `hero_prop` rho floors.
    bay_role = str(ob.get("vf_bay_role") or ob.get("vf_bay_door_part") or "").strip().lower()
    door_role = str(ob.get("vf_door_role") or "").strip().lower()
    arch_role = _arch_role(ob)
    if role == "glass" or bay_role == "glass":
        return "glazing"
    if bool(ob.get("vf_door_leaf")) or door_role in ("leaf", "frame") or bay_role == "frame":
        return "arch_shell"
    if arch_role in ("wall_shell", "parapet_coping", "parapet_step", "plinth", "pilaster"):
        return "arch_shell"
    if arch_role == "rooftop_hvac":
        return "cad_hardware"
    if arch_role in ("trim_belt", "wall_vent", "canopy"):
        return "secondary_prop"
    if aset == "architecture_doors" and any(k in low for k in ("track", "opener", "hardware", "frame")):
        return "secondary_prop"

    explicit = str(ob.get("vf_detail_class") or "").strip().lower()
    if explicit in vf_detail.DETAIL_CLASSES:
        return explicit

    toks = _name_tokens(ob.name)

    # 1. Emissive bulbs / neon tubes
    if role == "neon" or bool(ob.get("vf_is_bulb")) or aset == "neon_bulbs" or bool(
        toks & {"bulb", "bulbs", "neon", "lampled"}
    ) or any(k in low for k in ("_bulb", "lamp_led", "led_strip")):
        return "neon_bulbs"

    # 2. Botanicals / foliage (token-safe so 'street' NEVER matches 'tree'!)
    if aset in ("nature", "botanicals", "foliage", "plants") or bool(
        toks & {
            "botanical", "botanicals", "palm", "palms", "palmfronds", "frond", "fronds",
            "hedge", "hedges", "bougainvillea", "tree", "trees", "shrub", "shrubs",
            "bush", "bushes", "foliage", "plant", "plants", "planter", "planters",
            "palmstrunks", "trunk", "trunks",
        }
    ):
        return "botanicals"

    # 3. Site ground / roads / sidewalks / aprons
    if aset in ("street", "road", "ground", "site", "terrain") or bool(
        toks & {"road", "roads", "curb", "curbs", "sidewalk", "sidewalks", "apron", "asphalt", "pavement", "terrain"}
    ) or any(k in low for k in ("roadandcurbs", "sidewalksandapron", "ground_plane")):
        return "site_ground"

    # 4. Architectural glazing
    if role == "glass" or (bool(toks & {"glazing", "windowglass"}) or any(k in low for k in ("_glass", "storefront_glass"))) and "table" not in toks:
        return "glazing"

    # 5. Machined / CAD hardware (check before generic `wall` so Wall_DrilledBrake / Wall_ForgedWheel match CAD!)
    if bool(ob.get("vf_cad_source")) or aset in (
        "street_hardware", "brake_rotors", "forged_wheels", "cad_hardware", "hardware",
    ) or bool(
        toks & {
            "bollard", "bollards", "hydrant", "hydrants", "brake", "brakes", "rotor", "rotors",
            "caliper", "calipers", "wheel", "wheels", "hvac", "valve", "flange", "hardware",
        }
    ) or any(
        k in low for k in (
            "forgedwheel", "displaywheel", "alloy_wheel", "trash_bin", "trashbin",
            "hose_reel", "trench_grate", "safetybollard", "drilledbrake",
        )
    ):
        return "cad_hardware"

    # 6. Hero props & shop equipment (check BEFORE furniture so 'workbench' never matches 'bench'!)
    if aset in (
        "shop_scissor", "shop_lift", "tool_chest", "wrap_rack", "shop_props",
        "showroom_pedestals", "hero_prop",
    ) or bool(
        toks & {
            "lift", "lifts", "scissorlift", "twopostlift", "toolchest", "workbench",
            "compressor", "pedestal", "pedestals", "wraprack", "displaywall",
            "kiosk", "espresso", "equipment", "machine",
        }
    ) or any(
        k in low for k in (
            "scissor_lift", "two_post", "tool_chest", "wrap_rack", "display_wall",
            "ecu_cart", "floor_jack",
        )
    ):
        return "hero_prop"

    # 7. Furniture / seating / hospitality counters
    if aset in (
        "patio_chair", "patio_table", "barstool", "vip_banquette", "furniture",
        "seating", "showroom_counter", "patio_umbrellas",
    ) or bool(
        toks & {
            "chair", "chairs", "stool", "stools", "barstool", "barstools",
            "table", "tables", "banquette", "banquettes", "sofa", "couch",
            "armchair", "loungechair", "bench", "desk", "counter", "reception",
            "receptioncounter", "viewingbar", "coffeetable", "bistrochair", "bistrotable",
            "umbrella", "umbrellas", "cabinet",
        }
    ):
        return "furniture"

    # 8. Architectural shell & structural assemblies
    if aset in ("hero", "int_arch", "breeze_wall", "bay_doors", "architecture", "arch_shell") or bool(
        toks & {
            "shell", "wall", "walls", "facade", "roof", "ceiling", "breezewall",
            "canopy", "marquee", "awning", "balcony", "baydoors", "baydoor",
            "doorframe", "parapet", "cornice", "truss", "stair", "stairs",
        }
    ) or any(k in low for k in ("interior_arch", "floor_slab", "bay_door", "door_frame", "door_leaf", "breeze_wall")):
        return "arch_shell"

    # 9. Secondary props (signage, lighting housings, wall art, small decor)
    return "secondary_prop"


def _weighted_median(values, weights) -> float:
    import numpy as np

    vals = np.asarray(values, dtype=np.float64)
    wts = np.asarray(weights, dtype=np.float64)
    if len(vals) == 0:
        return 0.0
    order = np.argsort(vals)
    vals = vals[order]
    wts = wts[order]
    cum = np.cumsum(wts)
    cutoff = 0.5 * cum[-1]
    idx = int(np.searchsorted(cum, cutoff))
    return float(vals[min(idx, len(vals) - 1)])


def _is_hybrid_assembly_hint(ob, *, profile: str = "") -> bool:
    """Resolve whether `ob` is allowed hybrid seated sub-parts (delegates to `resolve_assembly_mode` if present)."""
    resolver = globals().get("resolve_assembly_mode")
    if callable(resolver):
        try:
            return str(resolver(ob, profile=profile)).strip().lower() == "hybrid"
        except TypeError:
            return str(resolver(ob)).strip().lower() == "hybrid"
    if ob is None:
        return False
    # Tier-1 monolithic lock fallback (matches resolve_assembly_mode precedence)
    if (
        ob.get("vf_arch_role")
        or ob.get("vf_monolithic_frame")
        or ob.get("vf_monolithic_shell")
        or ob.get("vf_door_leaf")
        or ob.get("vf_door_role")
        or ob.get("vf_bay_door")
        or ob.get("vf_bay_role")
        or ob.get("vf_continuous_seam_group")
        or _is_wall_shell_candidate(ob)
    ):
        return False
    mode = str(ob.get("vf_assembly_mode") or "").strip().lower()
    if mode == "hybrid":
        return True
    if mode == "monolithic":
        return False
    return bool(
        ob.get("vf_ugc_type")
        or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        or str(profile or "").strip().lower() == "roblox-ugc"
    )


def _compute_mesh_detail_metrics(
    bm: bmesh.types.BMesh,
    *,
    is_hybrid_assembly: bool = False,
    is_cnc_billet: bool = False,
    is_faceted_prism: bool = False,
    max_allowed_ring_segs: int | None = None,
) -> dict:
    """Compute triangulation-invariant & rotation-invariant detail metrics for a world-space BMesh."""
    import numpy as np

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()

    n_faces = len(bm.faces)
    if n_faces == 0:
        return {
            "tris": 0,
            "area_m2": 0.0,
            "tris_per_m2": 0.0,
            "rho_norm": 0.0,
            "r_razor": 0.0,
            "n_eff": None,
            "max_ring_segs": None,
            "min_exterior_ring_segs": None,
            "exterior_rings_summary": [],
            "starved_boxy_subparts": 0,
            "f_ortho_obb": 0.0,
            "islands": 0,
            "intra_mesh_spread": 1.0,
        }

    # Mesh world diagonal for scale-aware minimum exterior ring diameter
    if bm.verts:
        xs_m = [v.co.x for v in bm.verts]
        ys_m = [v.co.y for v in bm.verts]
        zs_m = [v.co.z for v in bm.verts]
        mesh_diag = math.sqrt((max(xs_m) - min(xs_m)) ** 2 + (max(ys_m) - min(ys_m)) ** 2 + (max(zs_m) - min(zs_m)) ** 2)
    else:
        mesh_diag = 0.0

    # Per-face area, tri count & normals
    tris = 0
    normals = np.empty((n_faces, 3), dtype=np.float64)
    areas = np.empty(n_faces, dtype=np.float64)
    for i, f in enumerate(bm.faces):
        nv = len(f.verts)
        tris += max(0, nv - 2)
        n = f.normal
        normals[i, 0] = n.x
        normals[i, 1] = n.y
        normals[i, 2] = n.z
        areas[i] = max(0.0, float(f.calc_area()))

    area_m2 = float(areas.sum())
    safe_area = max(area_m2, 1e-6)
    tris_per_m2 = float(tris) / safe_area
    rho_norm = float(tris) / (safe_area ** 0.75)

    # Length-weighted razor-edge ratio R_razor & smooth curved-chain effective segment count N_eff
    len_gt1 = 0.0
    len_gt65 = 0.0
    # Pre-scan equal-area curved candidate edges & coplanar quad-diagonal partners so 1-seg 45-deg
    # box chamfers and isolated 2-seg edge bevels NEVER contaminate true curved-loop N_eff!
    cand_edges: dict[int, tuple[float, float, int, int]] = {}  # e.index -> (theta, area_wt, f0, f1)
    face_cand_edges: dict[int, list[int]] = {}
    face_coplanar_partner: dict[int, list[int]] = {}

    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        f0, f1 = e.link_faces[0], e.link_faces[1]
        n0, n1 = f0.normal, f1.normal
        if n0.length < 1e-8 or n1.length < 1e-8:
            continue
        dot = max(-1.0, min(1.0, float(n0.dot(n1))))
        theta = math.degrees(math.acos(dot))
        elen = float(e.calc_length())
        if elen < 1e-7:
            continue
        if theta > 1.0:
            len_gt1 += elen
        else:
            # Coplanar triangulation diagonal connecting two triangles of the same logical quad
            face_coplanar_partner.setdefault(f0.index, []).append(f1.index)
            face_coplanar_partner.setdefault(f1.index, []).append(f0.index)
        if theta > 65.0:
            len_gt65 += elen
        if 5.0 < theta < 55.0:
            a0 = areas[f0.index]
            a1 = areas[f1.index]
            mn_a = min(a0, a1)
            mx_a = max(a0, a1)
            if mn_a > 1e-9 and (mx_a / mn_a) < 1.85:
                cand_edges[e.index] = (theta, float(a0 + a1), f0.index, f1.index)
                face_cand_edges.setdefault(f0.index, []).append(e.index)
                face_cand_edges.setdefault(f1.index, []).append(e.index)

    r_razor = (len_gt65 / len_gt1) if len_gt1 > 1e-9 else 0.0

    # Keep only curved edges that belong to a true multi-step curved chain (>= 2 consecutive
    # equal-area smooth steps across a face or its coplanar quad partner -> eliminates 1-seg & 2-seg bevels!)
    curved_thetas: list[float] = []
    curved_wts: list[float] = []
    curved_faces: set[int] = set()
    for ei, (theta, awt, f0_i, f1_i) in cand_edges.items():
        # Gather candidate curved edges on f0 (and its coplanar quad partner) and f1 (and its partner)
        def _has_chain_neighbor(fi: int) -> bool:
            nbr_faces = [fi] + face_coplanar_partner.get(fi, [])
            for nf in nbr_faces:
                for oe in face_cand_edges.get(nf, ()):
                    if oe != ei and abs(cand_edges[oe][0] - theta) < 18.0:
                        return True
            return False

        if _has_chain_neighbor(f0_i) or _has_chain_neighbor(f1_i):
            curved_thetas.append(theta)
            curved_wts.append(awt)
            curved_faces.add(f0_i)
            curved_faces.add(f1_i)

    # Effective curved-loop segment count N_eff (area-weighted median so visually dominant curved
    # silhouettes govern rather than tiny secondary struts/bolts!)
    curved_area_sum = float(sum(areas[fi] for fi in curved_faces)) if curved_faces else 0.0
    n_eff = None
    if len(curved_thetas) >= 8 and area_m2 > 1e-6 and (curved_area_sum / area_m2) >= 0.08:
        med_theta = _weighted_median(curved_thetas, curved_wts)
        if med_theta > 1e-3:
            n_eff = round(360.0 / med_theta, 2)

    # Exact closed 360-deg circular/revolved radial ring segment counts (`max_ring_segs` + v2.7 `min_exterior_ring_segs`).
    # Walks logical quad strips across smooth dihedral creases (3.5..65 deg -> detects up to 96-seg rings!)
    # and classifies each closed ring as exterior convex vs interior concave + smooth-circular vs flat hex/octagon prism.
    max_ring_segs = None
    min_exterior_ring_segs = None
    exterior_rings_summary: list[dict] = []
    isl_max_ring: dict[int, int] = {}
    vert_isl_pre, isls = _connected_islands_data(bm)
    face_isl = [vert_isl_pre[f.verts[0].index] if f.verts else 0 for f in bm.faces]
    ring_cand: dict[int, tuple[float, float, int, int, tuple[int, int]]] = {}
    for e in bm.edges:
        if len(e.link_faces) != 2:
            continue
        f0, f1 = e.link_faces[0], e.link_faces[1]
        n0, n1 = f0.normal, f1.normal
        if n0.length < 1e-8 or n1.length < 1e-8:
            continue
        dot = max(-1.0, min(1.0, float(n0.dot(n1))))
        th = math.degrees(math.acos(dot))
        elen = float(e.calc_length())
        if elen < 1e-7 or not (3.5 < th < 65.0):
            continue
        a0, a1 = areas[f0.index], areas[f1.index]
        mn_a, mx_a = min(a0, a1), max(a0, a1)
        if mn_a > 1e-9 and (mx_a / mn_a) < 2.0:
            ring_cand[e.index] = (th, elen, f0.index, f1.index, (e.verts[0].index, e.verts[1].index))

    if ring_cand:
        lf_of: dict[int, int] = {}
        lf_norm: dict[int, Vector] = {}
        lf_faces: dict[int, list[int]] = {}
        for fi in range(n_faces):
            if fi in lf_of:
                continue
            grp = [fi]
            partners = face_coplanar_partner.get(fi)
            if partners and len(partners) == 1:
                p_idx = partners[0]
                if len(face_coplanar_partner.get(p_idx, ())) == 1:
                    grp.append(p_idx)
            lid = min(grp)
            nsum = Vector((float(normals[grp[0], 0]), float(normals[grp[0], 1]), float(normals[grp[0], 2])))
            for g in grp[1:]:
                nsum += Vector((float(normals[g, 0]), float(normals[g, 1]), float(normals[g, 2])))
            if nsum.length > 1e-8:
                nsum.normalize()
            for g in grp:
                lf_of[g] = lid
            lf_norm[lid] = nsum
            lf_faces[lid] = grp

        lf_edges: dict[int, list[tuple[int, int, float, float, tuple[int, int]]]] = {}
        edge_info: dict[int, tuple[int, int, float, float, tuple[int, int]]] = {}
        for ei, (th, elen, f0_i, f1_i, vpair) in ring_cand.items():
            l0, l1 = lf_of[f0_i], lf_of[f1_i]
            if l0 == l1:
                continue
            edge_info[ei] = (l0, l1, th, elen, vpair)
            lf_edges.setdefault(l0, []).append((ei, l1, th, elen, vpair))
            lf_edges.setdefault(l1, []).append((ei, l0, th, elen, vpair))

        min_ext_diam = max(0.006, 0.02 * mesh_diag)
        used_ring_edges: set[int] = set()
        found_rings: list[int] = []
        ext_ring_segs: list[int] = []
        for ei, (l0, l1, th0, elen0, vp0) in edge_info.items():
            if ei in used_ring_edges:
                continue
            ax_prev = lf_norm[l0].cross(lf_norm[l1])
            if ax_prev.length < 1e-6:
                continue
            ax_prev.normalize()
            path_edges = [ei]
            path_lfs = [l0, l1]
            visited_lf = {l0, l1}
            cur_lf = l1
            prev_vp = vp0
            prev_th = th0
            prev_len = elen0
            tot_th = th0
            closed_ring = False
            for _step in range(96):
                best = None
                best_score = 1e9
                for nei, nlf, nth, nlen, nvp in lf_edges.get(cur_lf, ()):
                    if nei == path_edges[-1]:
                        continue
                    if nvp[0] in prev_vp or nvp[1] in prev_vp:
                        continue
                    if abs(nth - prev_th) > 8.0 or abs(nth - th0) > 14.0:
                        continue
                    if max(nlen, prev_len) / max(min(nlen, prev_len), 1e-9) > 1.35:
                        continue
                    ax_nxt = lf_norm[cur_lf].cross(lf_norm[nlf])
                    if ax_nxt.length < 1e-6:
                        continue
                    ax_nxt.normalize()
                    align = float(ax_nxt.dot(ax_prev))
                    if align < 0.70:
                        continue
                    score = abs(nth - prev_th) + (1.0 - align) * 10.0
                    if score < best_score:
                        best_score = score
                        best = (nei, nlf, nth, nlen, nvp, ax_nxt)
                if best is None:
                    break
                nei, nlf, nth, nlen, nvp, ax_nxt = best
                path_edges.append(nei)
                tot_th += nth
                if nlf == l0:
                    closed_ring = True
                    break
                if nlf in visited_lf:
                    break
                visited_lf.add(nlf)
                path_lfs.append(nlf)
                cur_lf = nlf
                prev_vp = nvp
                prev_th = nth
                prev_len = nlen
                ax_prev = ax_nxt
            if closed_ring and 6 <= len(path_edges) <= 96 and 335.0 <= tot_th <= 385.0:
                r_segs = len(path_edges)
                found_rings.append(r_segs)
                used_ring_edges.update(path_edges)

                # Track max ring segs per island & classify smooth circular exterior vs concave/prism rings
                ring_f_idxs = [fi for lid in path_lfs for fi in lf_faces.get(lid, ())]
                if ring_f_idxs:
                    r_isl = face_isl[ring_f_idxs[0]]
                    isl_max_ring[r_isl] = max(isl_max_ring.get(r_isl, 0), r_segs)
                    path_edge_set = set(path_edges)
                    r_fset = set(ring_f_idxs)
                    bm_ring_fs = [bm.faces[fi] for fi in ring_f_idxs]
                    f_ctrs = [f.calc_center_median() for f in bm_ring_fs]
                    ring_ctr = sum(f_ctrs, Vector((0.0, 0.0, 0.0))) / float(len(f_ctrs))

                    # Convex exterior check: outward normals point away from ring axis center
                    out_dots = [float((fc - ring_ctr).dot(f.normal)) for fc, f in zip(f_ctrs, bm_ring_fs)]
                    mean_out = sum(out_dots) / max(len(out_dots), 1)
                    is_convex_ext = mean_out > 0.0

                    # Circularity & diameter in plane perpendicular to ring axis
                    # Estimate ring axis from mean cross product of adjacent ring normals
                    ax_acc = Vector((0.0, 0.0, 0.0))
                    for ii in range(len(path_lfs)):
                        na = lf_norm[path_lfs[ii]]
                        nb = lf_norm[path_lfs[(ii + 1) % len(path_lfs)]]
                        cr = na.cross(nb)
                        if cr.length > 1e-6:
                            if ax_acc.length > 1e-6 and float(cr.dot(ax_acc)) < 0.0:
                                cr = -cr
                            ax_acc += cr
                    r_axis = ax_acc.normalized() if ax_acc.length > 1e-6 else Vector((0.0, 0.0, 1.0))

                    # Measure radial distances of ring edge midpoints and face centers perpendicular to r_axis
                    edge_mids = []
                    for re_idx in path_edges:
                        re = bm.edges[re_idx]
                        em = 0.5 * (re.verts[0].co + re.verts[1].co)
                        d_v = em - ring_ctr
                        d_p = d_v - r_axis * float(d_v.dot(r_axis))
                        edge_mids.append(d_p.length)
                    face_rads = []
                    for fc in f_ctrs:
                        d_v = fc - ring_ctr
                        d_p = d_v - r_axis * float(d_v.dot(r_axis))
                        face_rads.append(d_p.length)
                    r_max = max(edge_mids) if edge_mids else 0.0
                    r_min = min(edge_mids) if edge_mids else 0.0
                    mid_r = (sum(face_rads) / len(face_rads)) if face_rads else 0.0
                    diam = 2.0 * r_max
                    is_circular = (
                        r_min > 1e-6
                        and (r_max / r_min) <= 1.15
                        and (mid_r / max(r_max, 1e-6)) >= 0.84
                    )

                    # Smooth-shading + hex-nut / octagonal cnc_billet prism exemption (v2.7 #103 A.1 + #106)
                    smooth_face_frac = sum(1 for f in bm_ring_fs if f.smooth) / float(len(bm_ring_fs))
                    radial_smooth_frac = sum(1 for re_idx in path_edges if bm.edges[re_idx].smooth) / float(len(path_edges))
                    axial_total = 0
                    axial_smooth = 0
                    for f in bm_ring_fs:
                        for fe in f.edges:
                            if fe.index in path_edge_set:
                                continue
                            if len(fe.link_faces) == 2:
                                of = fe.link_faces[0] if fe.link_faces[1].index in r_fset else fe.link_faces[1]
                                if of.index not in r_fset:
                                    axial_total += 1
                                    a_dot = max(-1.0, min(1.0, float(fe.link_faces[0].normal.dot(fe.link_faces[1].normal))))
                                    a_deg = math.degrees(math.acos(a_dot))
                                    if fe.smooth or a_deg < 35.0:
                                        axial_smooth += 1
                    axial_smooth_frac = (axial_smooth / float(axial_total)) if axial_total > 0 else 0.0

                    # Exempt flat-capped 6/8-gon hex nuts & cnc_billet octagonal handguards while catching
                    # smooth-shaded domed 8-seg brass buttons (even after set_sharp_from_angle(35 deg)!)
                    is_faceted_hex_or_oct = (
                        is_faceted_prism
                        or (
                            r_segs in (6, 8)
                            and radial_smooth_frac < 0.50
                            and (is_cnc_billet or axial_smooth_frac < 0.50)
                        )
                    )

                    if is_convex_ext and is_circular and diam >= min_ext_diam and smooth_face_frac >= 0.75 and not is_faceted_hex_or_oct:
                        ext_ring_segs.append(r_segs)
                        if len(exterior_rings_summary) < 16:
                            exterior_rings_summary.append(
                                {
                                    "segs": int(r_segs),
                                    "diam_mm": round(diam * 1000.0, 2),
                                    "island_id": int(r_isl),
                                }
                            )
        if found_rings:
            max_ring_segs = int(max(found_rings))
        if ext_ring_segs:
            min_exterior_ring_segs = int(min(ext_ring_segs))

    # Rotation-invariant PCA / Dominant-Normal OBB boxiness f_ortho_obb
    cos_3deg = math.cos(math.radians(3.0))
    valid_mask = areas > 1e-10
    if area_m2 > 1e-9 and np.any(valid_mask):
        N_v = normals[valid_mask]
        A_v = areas[valid_mask]
        total_a = float(A_v.sum())

        def _ortho_frac(basis_3x3: np.ndarray) -> float:
            dots = np.abs(N_v @ basis_3x3)
            aligned = np.any(dots >= cos_3deg, axis=1)
            return float(A_v[aligned].sum()) / total_a

        best_ortho = 0.0
        # 1) Dominant-normal orthogonal frame (exact even for rotated symmetric cubes!)
        # Sample top-area unique normal directions (up to 16 candidates by face area)
        top_idx = np.argsort(A_v)[::-1][: min(24, len(A_v))]
        cand_e1 = []
        for ti in top_idx:
            nv = N_v[ti]
            nl = float(np.linalg.norm(nv))
            if nl < 0.5:
                continue
            nv = nv / nl
            if not any(abs(float(np.dot(nv, prev))) > 0.99 for prev in cand_e1):
                cand_e1.append(nv)
                if len(cand_e1) >= 4:
                    break
        best_e1 = None
        best_e1_area = -1.0
        for c1 in cand_e1:
            a_sum = float(A_v[np.abs(N_v @ c1) >= cos_3deg].sum())
            if a_sum > best_e1_area:
                best_e1_area = a_sum
                best_e1 = c1
        if best_e1 is not None:
            # Refine e1 as area-weighted signed mean of aligned normals
            m1 = np.abs(N_v @ best_e1) >= cos_3deg
            signs1 = np.where((N_v[m1] @ best_e1) >= 0.0, 1.0, -1.0)[:, None]
            e1 = (N_v[m1] * signs1 * A_v[m1, None]).sum(axis=0)
            e1_len = float(np.linalg.norm(e1))
            e1 = (e1 / e1_len) if e1_len > 1e-8 else best_e1

            # Pick e2 orthogonal to e1 maximizing area
            perp_mask = np.abs(N_v @ e1) < 0.26  # within ~15 deg of perpendicular
            if np.any(perp_mask):
                N_p = N_v[perp_mask]
                A_p = A_v[perp_mask]
                p_top = np.argsort(A_p)[::-1][: min(16, len(A_p))]
                cand_e2 = []
                for pi in p_top:
                    v2 = N_p[pi] - float(np.dot(N_p[pi], e1)) * e1
                    l2 = float(np.linalg.norm(v2))
                    if l2 < 0.5:
                        continue
                    v2 = v2 / l2
                    if not any(abs(float(np.dot(v2, prev))) > 0.99 for prev in cand_e2):
                        cand_e2.append(v2)
                        if len(cand_e2) >= 4:
                            break
                best_e2 = None
                best_e2_area = -1.0
                for c2 in cand_e2:
                    a2 = float(A_p[np.abs(N_p @ c2) >= cos_3deg].sum())
                    if a2 > best_e2_area:
                        best_e2_area = a2
                        best_e2 = c2
                if best_e2 is not None:
                    e2 = best_e2
                    e3 = np.cross(e1, e2)
                    e3 /= max(float(np.linalg.norm(e3)), 1e-12)
                    best_ortho = max(best_ortho, _ortho_frac(np.column_stack((e1, e2, e3))))
            else:
                # Planar mesh: e1 alone accounts for orthogonal faces
                best_ortho = max(best_ortho, float(A_v[m1].sum()) / total_a)

        # 2) Vertex PCA basis (handles elongated boxes with bevels where flat faces are smaller)
        if len(bm.verts) >= 4:
            v_arr = np.array([(v.co.x, v.co.y, v.co.z) for v in bm.verts], dtype=np.float64)
            vc = v_arr - v_arr.mean(axis=0)
            _, eigvecs = np.linalg.eigh((vc.T @ vc) / len(v_arr))
            best_ortho = max(best_ortho, _ortho_frac(eigvecs))

        f_ortho_obb = best_ortho
    else:
        f_ortho_obb = 0.0

    # Intra-mesh island density spread (catches CAD props merged with crude primitive props!)
    # v2.7: In explicit hybrid assemblies (`resolve_assembly_mode(ob) == "hybrid"`), exempt small smooth
    # seated sub-parts (e.g. 20-seg buttons, wrapped keepers, tucked medallions) from inflating spread,
    # while detecting starved unbeveled boxy hardware islands (`i_tris <= 48`, `f_ortho > 0.90`, `r_razor > 0.50`).
    n_isl = len(isls)
    intra_spread = 1.0
    starved_boxy_subparts = 0
    subpart_role_lay = bm.faces.layers.int.get("vf_subpart_role")
    if n_isl >= 2:
        subst_rhos = []
        max_isl_tris = 0
        for isl in isls:
            if not isl["faces"]:
                continue
            i_faces = isl["faces"]
            i_tris = sum(max(0, len(bm.faces[fi].verts) - 2) for fi in i_faces)
            i_area = float(sum(areas[fi] for fi in i_faces))
            i_id = int(isl["id"])
            i_role = 0
            if subpart_role_lay is not None:
                i_role = max((int(bm.faces[fi][subpart_role_lay]) for fi in i_faces), default=0)

            # Starved boxy sub-part detector (small crisp unbeveled brick hardware inside hybrid assemblies)
            if is_hybrid_assembly and not is_cnc_billet and 6 <= i_tris <= 48 and i_area > 1e-6 and i_area < 0.05 * safe_area:
                i_fset = set(i_faces)
                i_len_gt1 = 0.0
                i_len_gt65 = 0.0
                seen_ie: set[int] = set()
                for fi in i_faces:
                    for fe in bm.faces[fi].edges:
                        if fe.index in seen_ie or len(fe.link_faces) != 2:
                            continue
                        seen_ie.add(fe.index)
                        if fe.link_faces[0].index in i_fset and fe.link_faces[1].index in i_fset:
                            n0, n1 = fe.link_faces[0].normal, fe.link_faces[1].normal
                            if n0.length > 1e-8 and n1.length > 1e-8:
                                th_i = math.degrees(math.acos(max(-1.0, min(1.0, float(n0.dot(n1))))))
                                el_i = float(fe.calc_length())
                                if th_i > 1.0:
                                    i_len_gt1 += el_i
                                if th_i > 65.0:
                                    i_len_gt65 += el_i
                i_razor = (i_len_gt65 / i_len_gt1) if i_len_gt1 > 1e-9 else 0.0
                if i_razor > 0.50:
                    # Quick local dominant-normal OBB boxiness on island faces
                    i_n = normals[i_faces]
                    i_a = areas[i_faces]
                    i_tot = float(i_a.sum())
                    if i_tot > 1e-9:
                        top_i = int(np.argmax(i_a))
                        e1_i = i_n[top_i]
                        l1_i = float(np.linalg.norm(e1_i))
                        if l1_i > 0.5:
                            e1_i = e1_i / l1_i
                            perp_i = np.abs(i_n @ e1_i) < 0.26
                            if np.any(perp_i):
                                np_i = i_n[perp_i]
                                ap_i = i_a[perp_i]
                                e2_raw = np_i[int(np.argmax(ap_i))]
                                e2_raw = e2_raw - float(np.dot(e2_raw, e1_i)) * e1_i
                                l2_i = float(np.linalg.norm(e2_raw))
                                if l2_i > 0.5:
                                    e2_i = e2_raw / l2_i
                                    e3_i = np.cross(e1_i, e2_i)
                                    e3_i /= max(float(np.linalg.norm(e3_i)), 1e-12)
                                    b3 = np.column_stack((e1_i, e2_i, e3_i))
                                    i_ortho = float(i_a[np.any(np.abs(i_n @ b3) >= cos_3deg, axis=1)].sum()) / i_tot
                                    if i_ortho > 0.90:
                                        starved_boxy_subparts += 1

            is_exempt_seated_subpart = False
            if is_hybrid_assembly:
                i_ring_ok = (max_allowed_ring_segs is None) or (isl_max_ring.get(i_id, 0) <= int(max_allowed_ring_segs))
                if (i_role in (1, 2, 3) and i_tris <= 800) or (i_area < 0.04 * safe_area and i_tris <= 800 and i_ring_ok):
                    is_exempt_seated_subpart = True

            if i_area >= 0.08 and not is_exempt_seated_subpart:
                subst_rhos.append(float(i_tris) / (i_area ** 0.75))
                max_isl_tris = max(max_isl_tris, i_tris)
        if len(subst_rhos) >= 2 and max_isl_tris >= 500:
            p10_i = float(np.percentile(subst_rhos, 10))
            p90_i = float(np.percentile(subst_rhos, 90))
            intra_spread = p90_i / max(p10_i, 1e-6)

    return {
        "tris": int(tris),
        "area_m2": round(area_m2, 4),
        "tris_per_m2": round(tris_per_m2, 2),
        "rho_norm": round(rho_norm, 2),
        "r_razor": round(r_razor, 4),
        "n_eff": n_eff,
        "max_ring_segs": max_ring_segs,
        "min_exterior_ring_segs": min_exterior_ring_segs,
        "exterior_rings_summary": exterior_rings_summary,
        "starved_boxy_subparts": int(starved_boxy_subparts),
        "f_ortho_obb": round(f_ortho_obb, 4),
        "islands": int(n_isl),
        "intra_mesh_spread": round(intra_spread, 2),
    }


def audit_detail_consistency(
    objs,
    detail_tier: str = "standard",
    detail_overrides: dict | None = None,
    *,
    high_poly: bool = False,
    max_tris: int | None = None,
    profile: str = "game",
    ref_curved_frac: float | None = None,
    asset_dir: str | None = None,
) -> dict:
    """Audit asset/scene detail consistency against `vflib.detail` tier thresholds.

    Computes per-object `area_m2`, scale-normalized density `rho_norm = tris / (area_m2 ** 0.75)`,
    length-weighted razor-edge ratio `R_razor` (`theta > 65 deg`), effective curved-loop segment
    count `N_eff`, rotation-invariant PCA/OBB boxiness `f_ortho_obb`, cross-asset cohesion spread
    (`P90 / P10`), intra-mesh island density mixing (`> 15x`), and v2.7 `min_exterior_ring_segs`.

    Velum Forge v2.7 Dynamic Budget-Aware Density (Strict Arch/Weapon Non-Regression):
      - Architectural scenes (`has_arch == True`) keep 100% strict `--detail-tier` `max_ring_segs`,
        `P90/P10`, `intra_mesh_spread`, and CAD caps untouched.
      - Non-arch assets (`not has_arch`) dynamically lift `max_ring_segs` ONLY when within budget
        and carrying explicit `vf_dynamic_hero_segs > 0` (up to `56` UGC / `64` hero) or untagged
        within-budget `roblox-ugc` single handles (fallback `48`).
      - Small smooth seated sub-parts inside `hybrid` assemblies (`vf_subpart_role in (1,2,3)` or
        `i_area < 4%` & `i_tris <= 800`) and explicitly tagged small fasteners/controls (`<= 800` tris)
        are exempt from `intra_mesh_spread` and `P90/P10` ratio distortion.
    """
    import numpy as np
    from . import detail as vf_detail

    spec = vf_detail.resolve_detail_tier(detail_tier, overrides=detail_overrides, high_poly=high_poly)
    ref_sig = vf_detail.read_reference_curvature_signal(asset_dir) if asset_dir else {}
    eff_ref_curved = (
        float(ref_curved_frac)
        if ref_curved_frac is not None
        else (float(ref_sig["ref_curved_frac"]) if ref_sig.get("ref_curved_frac") is not None else 0.0)
    )
    eff_profile = str(profile or ref_sig.get("profile") or "game").strip().lower()
    eff_max_tris = (
        int(max_tris)
        if (max_tris is not None and int(max_tris) > 0)
        else (int(ref_sig["max_tris"]) if ref_sig.get("max_tris") else (4000 if eff_profile == "roblox-ugc" else 0))
    )
    if not spec.enabled:
        return {
            "enabled": False,
            "tier": spec.name,
            "label": spec.label,
            "errors": [],
            "warnings": [],
            "spread_p90_p10": None,
            "max_spread_ratio": spec.max_spread_ratio,
            "p10_rho_norm": None,
            "p90_rho_norm": None,
            "pool_count": 0,
            "class_counts": {},
            "objects": {},
        }

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return {
            "enabled": True,
            "tier": spec.name,
            "label": spec.label,
            "errors": [],
            "warnings": [],
            "spread_p90_p10": None,
            "max_spread_ratio": spec.max_spread_ratio,
            "p10_rho_norm": None,
            "p90_rho_norm": None,
            "pool_count": 0,
            "class_counts": {},
            "objects": {},
        }

    # Classify every mesh object (explicit `vf_detail_class` or smart inference)
    obj_class: dict[str, str] = {}
    has_explicit_class = False
    class_counts: dict[str, int] = {}
    for ob in meshes:
        if ob.get("vf_detail_class"):
            has_explicit_class = True
        cls = _infer_detail_class(ob)
        obj_class[ob.name] = cls
        class_counts[cls] = class_counts.get(cls, 0) + 1

    # Determine whether this is an architectural / multi-prop scene vs a small standalone single asset
    has_arch = any(c in ("arch_shell", "site_ground", "glazing") for c in obj_class.values())
    cohesion_classes = ("hero_prop", "furniture", "cad_hardware")
    prop_obj_count = sum(1 for c in obj_class.values() if c in cohesion_classes)
    enforce_per_object = bool(has_arch or prop_obj_count >= 3 or has_explicit_class)

    # Cache metrics by `(mesh_ptr, rounded_scale, hybrid_flag, billet_flag, prism_flag)` so linked instances stay fast!
    proto_cache: dict[tuple, dict] = {}
    per_obj: dict[str, dict] = {}
    errors: list[str] = []
    warnings: list[str] = []

    # Track unique prototypes for cross-asset cohesion P90/P10 spread so 20 linked chairs
    # don't drown out an outlier CAD bollard!
    cohesion_pool: list[tuple[str, float]] = []
    seen_cohesion_proto: set[tuple] = set()
    reported_proto_errs: set[tuple] = set()

    _EXEMPT_P90_ROLES = {"fastened_hardware", "wrapped_collar", "tucked_trim", "control", "fastener", "hardware", "keeper", "emblem", "trim"}

    for ob in meshes:
        cls = obj_class[ob.name]
        is_hybrid_ob = (not has_arch) and _is_hybrid_assembly_hint(ob, profile=eff_profile)
        is_billet_ob = str(ob.get("vf_material_class") or "").strip().lower() == "cnc_billet"
        is_prism_ob = bool(ob.get("vf_faceted_prism"))
        ob_dyn_segs_pre = int(ob.get("vf_dynamic_hero_segs") or 0)
        hard_cap_pre = 56 if eff_profile == "roblox-ugc" else 64
        max_ring_hint = min(hard_cap_pre, max(int(spec.hero_segs), ob_dyn_segs_pre)) if (not has_arch and ob_dyn_segs_pre > 0) else (48 if (not has_arch and eff_profile == "roblox-ugc") else int(spec.hero_segs))

        me_ptr = ob.data.as_pointer() if ob.data is not None else 0
        s = ob.scale
        pkey = (
            (me_ptr, round(float(s.x), 4), round(float(s.y), 4), round(float(s.z), 4), is_hybrid_ob, is_billet_ob, is_prism_ob)
            if (me_ptr and not ob.modifiers)
            else None
        )

        cached = proto_cache.get(pkey) if pkey is not None else None
        if cached is not None:
            metrics = dict(cached)
        else:
            bm = _world_bmesh(ob, dg=dg, evaluated=True)
            try:
                metrics = _compute_mesh_detail_metrics(
                    bm,
                    is_hybrid_assembly=is_hybrid_ob,
                    is_cnc_billet=is_billet_ob,
                    is_faceted_prism=is_prism_ob,
                    max_allowed_ring_segs=max_ring_hint,
                )
            finally:
                bm.free()
            if pkey is not None:
                proto_cache[pkey] = dict(metrics)

        metrics["detail_class"] = cls
        per_obj[ob.name] = metrics

        if metrics["tris"] == 0 or metrics["area_m2"] < 1e-5:
            continue

        # Effective per-class threshold overrides
        ov = spec.category_override(cls)
        eff_hero_rho_min = float(spec.hero_rho_min)
        eff_cad_rho_max = float(spec.cad_rho_max)
        eff_cad_max_tris = int(spec.cad_max_tris_per_prop)
        eff_min_n_eff = int(spec.min_n_eff)
        eff_max_ring_segs = int(spec.hero_segs)
        eff_max_razor = float(spec.max_razor_ratio)
        eff_max_box = float(spec.max_boxiness_ortho)

        if isinstance(ov, (int, float)) and ov > 0:
            # Category override supplied as segment count (e.g. `{"hero_prop": 24}`)
            ratio = float(ov) / max(float(spec.hero_segs), 1.0)
            eff_min_n_eff = max(6, int(round(spec.min_n_eff * ratio)))
            eff_max_ring_segs = max(6, int(round(ov)))
            eff_hero_rho_min = float(spec.hero_rho_min) * (ratio ** 1.15)
        elif isinstance(ov, dict):
            eff_hero_rho_min = float(ov.get("hero_rho_min", eff_hero_rho_min))
            eff_cad_rho_max = float(ov.get("cad_rho_max", eff_cad_rho_max))
            eff_cad_max_tris = int(ov.get("cad_max_tris_per_prop", eff_cad_max_tris))
            eff_min_n_eff = int(ov.get("min_n_eff", eff_min_n_eff))
            eff_max_ring_segs = int(ov.get("max_ring_segs", ov.get("hero_segs", eff_max_ring_segs)))
            eff_max_razor = float(ov.get("max_razor_ratio", eff_max_razor))
            eff_max_box = float(ov.get("max_boxiness_ortho", eff_max_box))

        # Deduplicate error spam across identical linked instances (report once per mesh prototype)
        err_key_base = pkey if pkey is not None else ob.name

        # Collect into cross-asset cohesion pool (unique prototypes in hero_prop/furniture/cad_hardware).
        # v2.7 (#103 A.2): On non-arch assemblies, exempt explicitly tagged small fasteners/controls (`<= 800` tris)
        # so high-rho small hardware (triggers, pins, buttons, keepers) does not distort P90/P10.
        ob_asm_role = str(ob.get("vf_assembly_role") or "").strip().lower()
        is_exempt_small_hw_obj = (
            (not has_arch)
            and int(metrics["tris"]) <= 800
            and (
                ob_asm_role in _EXEMPT_P90_ROLES
                or bool(ob.get("vf_weapon_control"))
                or bool(ob.get("vf_through_axle"))
                or bool(ob.get("vf_fastener"))
            )
        )
        if cls in cohesion_classes and not is_exempt_small_hw_obj:
            cp_key = (cls, err_key_base)
            if cp_key not in seen_cohesion_proto:
                seen_cohesion_proto.add(cp_key)
                cohesion_pool.append((ob.name, float(metrics["rho_norm"])))

        # Per-object enforcement (always enforced on multi-prop/arch scenes or explicitly tagged objects)
        obj_enforced = enforce_per_object or bool(ob.get("vf_detail_class"))
        if obj_enforced:
            # (a) hero_prop / furniture floor, boxiness+razor, and curved N_eff
            if cls in ("hero_prop", "furniture"):
                if metrics["rho_norm"] < eff_hero_rho_min:
                    ek = ("rho_min", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [{cls}]: scale-normalized detail density rho_norm={metrics['rho_norm']:.0f} "
                            f"< tier '{spec.name}' floor {eff_hero_rho_min:.0f} "
                            f"(tris={metrics['tris']:,}, area={metrics['area_m2']:.2f} m2)"
                        )
                if metrics["f_ortho_obb"] > eff_max_box and metrics["r_razor"] > eff_max_razor:
                    ek = ("boxy_razor", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [{cls}]: blocky unbeveled primitive geometry "
                            f"(f_ortho_obb={metrics['f_ortho_obb']:.2f} > {eff_max_box:.2f} AND "
                            f"R_razor={metrics['r_razor'] * 100.0:.1f}% > {eff_max_razor * 100.0:.0f}%)"
                        )
                if metrics["n_eff"] is not None and metrics["n_eff"] < eff_min_n_eff:
                    ek = ("n_eff", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [{cls}]: faceted curved silhouette "
                            f"(N_eff={metrics['n_eff']:.1f} < tier '{spec.name}' min {eff_min_n_eff})"
                        )

            # (b) cad_hardware upper density & tri-count ceilings
            elif cls == "cad_hardware":
                if metrics["rho_norm"] > eff_cad_rho_max:
                    ek = ("cad_rho", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [cad_hardware]: hyper-dense CAD tessellation "
                            f"rho_norm={metrics['rho_norm']:.0f} > tier '{spec.name}' ceiling {eff_cad_rho_max:.0f} "
                            f"(re-export via cad_bridge with detail_tier='{spec.name}')"
                        )
                if metrics["tris"] > eff_cad_max_tris:
                    ek = ("cad_tris", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [cad_hardware]: {metrics['tris']:,} tris > tier '{spec.name}' CAD cap "
                            f"{eff_cad_max_tris:,} tris/prop (re-export via cad_bridge with detail_tier='{spec.name}')"
                        )

            # Curved architectural shell corners must also respect tier smoothness floor
            elif cls == "arch_shell":
                if metrics["n_eff"] is not None and metrics["n_eff"] < eff_min_n_eff:
                    ek = ("arch_neff", err_key_base)
                    if ek not in reported_proto_errs:
                        reported_proto_errs.add(ek)
                        errors.append(
                            f"{ob.name} [arch_shell]: faceted curved wall/corner "
                            f"(N_eff={metrics['n_eff']:.1f} < tier '{spec.name}' min {eff_min_n_eff})"
                        )

            # (c0) Universal closed-360-deg circular loop upper bound (v2.7 calibrated):
            #      - `has_arch == True`: 100% strict tier bound (`eff_max_ring_segs`).
            #      - `not has_arch` with explicit `vf_dynamic_hero_segs > 0` & within budget:
            #        unlocks `min(hard_cap, max(eff_max_ring_segs, ob_dyn_segs))` (56 UGC / 64 hero;
            #        no `len(meshes) <= 4` cliff so multi-part weapons/props can opt in cleanly!).
            #      - Untagged `profile == "roblox-ugc"` within-budget single handle: fallback ceiling 48.
            #      - Untagged `roblox`/`game` meshes (`ob_dyn_segs == 0`): strictly tier-bound (`weapons.tier_segs()` safe!).
            max_ring = metrics.get("max_ring_segs")
            dyn_ring_ceiling = eff_max_ring_segs
            ob_dyn_segs = int(ob.get("vf_dynamic_hero_segs") or 0)
            ob_budget_cap = int(ob.get("vf_budget_max_tris") or 0)
            part_budget = (
                4000
                if eff_profile == "roblox-ugc"
                else (20000 if eff_profile == "roblox" else (ob_budget_cap or eff_max_tris))
            )
            within_budget = (part_budget <= 0) or (int(metrics["tris"]) <= part_budget)
            if (not has_arch) and within_budget:
                hard_cap = 56 if eff_profile == "roblox-ugc" else 64
                if ob_dyn_segs > 0:
                    dyn_ring_ceiling = min(hard_cap, max(eff_max_ring_segs, ob_dyn_segs))
                elif eff_profile == "roblox-ugc" and len(meshes) <= 2:
                    dyn_ring_ceiling = min(48, max(eff_max_ring_segs, 48))
            if cls != "cad_hardware" and max_ring is not None and int(max_ring) > dyn_ring_ceiling:
                ek = ("max_ring_segs", err_key_base)
                if ek not in reported_proto_errs:
                    reported_proto_errs.add(ek)
                    errors.append(
                        f"{ob.name} [{cls}]: over-segmented closed circular loop "
                        f"(max_ring_segs={int(max_ring)} > tier '{spec.name}' ceiling {dyn_ring_ceiling} — "
                        f"remove hardcoded radial segment counts and bind to active Detail Tier or detail.compute_dynamic_density_plan)"
                    )

        # (d) Intra-mesh island density mixing (> 15x on prop/furniture/hardware/secondary meshes)
        if cls in ("hero_prop", "furniture", "cad_hardware", "secondary_prop"):
            if metrics["intra_mesh_spread"] > float(spec.max_intra_mesh_spread):
                ek = ("intra_mix", err_key_base)
                if ek not in reported_proto_errs:
                    reported_proto_errs.add(ek)
                    errors.append(
                        f"{ob.name} [{cls}]: single mesh mixes hyper-dense CAD & crude islands "
                        f"(intra-mesh density spread={metrics['intra_mesh_spread']:.1f}x > "
                        f"{spec.max_intra_mesh_spread:.1f}x max — split & match detail tier '{spec.name}')"
                    )

    # (c) Cross-asset cohesion spread (`P90 / P10` across >= 3 prop/furniture/hardware objects)
    spread_p90_p10 = None
    p10_val = None
    p90_val = None
    if len(cohesion_pool) >= 3:
        rhos = [r for _, r in cohesion_pool]
        p10_val = round(float(np.percentile(rhos, 10)), 2)
        p90_val = round(float(np.percentile(rhos, 90)), 2)
        spread_p90_p10 = round(p90_val / max(p10_val, 1e-6), 2)
        if spread_p90_p10 > float(spec.max_spread_ratio):
            lo_ob, lo_r = min(cohesion_pool, key=lambda kv: kv[1])
            hi_ob, hi_r = max(cohesion_pool, key=lambda kv: kv[1])
            errors.append(
                f"detail cohesion spread P90/P10 = {spread_p90_p10:.1f}x > tier '{spec.name}' max "
                f"{spec.max_spread_ratio:.1f}x (P10={p10_val:.0f}, P90={p90_val:.0f}; "
                f"sparsest={lo_ob}:{lo_r:.0f}, densest={hi_ob}:{hi_r:.0f})"
            )

    return {
        "enabled": True,
        "tier": spec.name,
        "label": spec.label,
        "errors": errors,
        "warnings": warnings,
        "spread_p90_p10": spread_p90_p10,
        "max_spread_ratio": float(spec.max_spread_ratio),
        "p10_rho_norm": p10_val,
        "p90_rho_norm": p90_val,
        "pool_count": len(cohesion_pool),
        "class_counts": class_counts,
        "objects": per_obj,
    }


def audit_budget_density_vs_reference(
    objs,
    *,
    detail_result: dict | None = None,
    max_tris: int | None = None,
    profile: str = "game",
    ref_curved_frac: float | None = None,
    asset_dir: str | None = None,
) -> dict:
    """Velum Forge v2.7 HARD QA gate catching visibly faceted curved silhouettes AND starved sub-parts
    (e.g., 8-seg octagonal buttons or 1-quad boxy keepers) that leave polygon budget unused while
    references show smooth curved 3D surfaces.

    Strict Non-Regression Scope:
      - Disabled on architectural scenes (`arch_shell` / `site_ground` / `glazing`).
      - On `len(meshes) <= 6`: runs on finite budgets `<= 25,000` tris (e.g. `roblox-ugc` `4,000`).
      - On `len(meshes) > 6`: runs ONLY when an explicit whole-asset budget (`vf_budget_max_tris <= 60,000`
        with `vf_budget_scope == "whole_asset"`) is stamped — NEVER compares a multi-part Roblox weapon
        against the `20,000` per-MeshPart limit!
    """
    from . import detail as vf_detail

    disabled_res = {
        "enabled": False,
        "errors": [],
        "warnings": [],
        "underbudget_faceted": False,
        "starved_subpart_faceted": False,
    }
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return disabled_res

    det_objs = (detail_result or {}).get("objects") or {}
    class_counts = (detail_result or {}).get("class_counts") or {}
    if any(class_counts.get(k, 0) > 0 for k in ("arch_shell", "site_ground", "glazing")):
        return disabled_res

    ref_sig = vf_detail.read_reference_curvature_signal(asset_dir) if asset_dir else {}
    eff_profile = str(profile or ref_sig.get("profile") or "game").strip().lower()

    explicit_whole_budgets = [
        int(o.get("vf_budget_max_tris") or 0)
        for o in meshes
        if int(o.get("vf_budget_max_tris") or 0) > 0
        and str(o.get("vf_budget_scope") or "").strip().lower() == "whole_asset"
    ]

    if len(meshes) > 6:
        if not explicit_whole_budgets:
            return disabled_res
        eff_max_tris = max(explicit_whole_budgets)
        if eff_max_tris > 60000:
            return disabled_res
    else:
        if explicit_whole_budgets and eff_profile != "roblox-ugc":
            eff_max_tris = max(explicit_whole_budgets)
        elif max_tris is not None and int(max_tris) > 0:
            eff_max_tris = int(max_tris)
        elif ref_sig.get("max_tris") is not None and int(ref_sig["max_tris"]) > 0:
            eff_max_tris = int(ref_sig["max_tris"])
        elif eff_profile == "roblox-ugc":
            eff_max_tris = 4000
        else:
            return disabled_res
        # Skip 300k full-scene caps unless explicit whole-asset cap <= 60k
        if eff_max_tris > (60000 if explicit_whole_budgets else 25000):
            return disabled_res

    ob_curved = max((float(o.get("vf_ref_curved_frac") or 0.0) for o in meshes), default=0.0)
    eff_curved = (
        float(ref_curved_frac)
        if ref_curved_frac is not None
        else max(float(ref_sig.get("ref_curved_frac") or 0.0), ob_curved)
    )
    total_tris = sum(int((det_objs.get(o.name) or {}).get("tris") or 0) for o in meshes)
    if total_tris <= 0:
        total_tris = sum(sum(max(0, len(p.vertices) - 2) for p in o.data.polygons) for o in meshes)

    ring_vals = [
        int(m["max_ring_segs"])
        for m in det_objs.values()
        if isinstance(m, dict) and m.get("max_ring_segs") is not None
    ]
    ext_ring_vals = [
        int(m["min_exterior_ring_segs"])
        for m in det_objs.values()
        if isinstance(m, dict) and m.get("min_exterior_ring_segs") is not None
    ]
    neff_vals = [
        float(m["n_eff"])
        for m in det_objs.values()
        if isinstance(m, dict) and m.get("n_eff") is not None
    ]
    starved_boxy_count = sum(
        int(m.get("starved_boxy_subparts") or 0)
        for m in det_objs.values()
        if isinstance(m, dict)
    )
    max_ring = max(ring_vals) if ring_vals else None
    min_ext_ring = min(ext_ring_vals) if ext_ring_vals else None
    min_neff = min(neff_vals) if neff_vals else None

    tier_name = str((detail_result or {}).get("tier") or ref_sig.get("detail_tier") or "standard").strip().lower()
    is_low_tier = tier_name == "low"
    utilization = float(total_tris) / max(float(eff_max_tris), 1.0)
    unused_tris = max(0, int(eff_max_tris) - int(total_tris))
    plan = vf_detail.compute_dynamic_density_plan(
        asset_dir=asset_dir,
        base_tier=(detail_result or {}).get("tier"),
        max_tris=eff_max_tris,
        base_tris=total_tris,
        ref_curved_frac=eff_curved if eff_curved > 0.0 else None,
        profile=eff_profile,
        current_hero_segs=max_ring,
        current_min_ring_segs=min_ext_ring,
    )

    errors: list[str] = []
    warnings: list[str] = []
    underbudget_faceted = False
    starved_subpart_faceted = False
    is_coarse = ((max_ring is not None and max_ring <= 28) or (min_neff is not None and min_neff < 28.0))
    is_ugc_budget = (eff_profile == "roblox-ugc") or (eff_max_tris <= 4500)

    # Gate 1 (existing v2.6): Global coarse silhouette leaving large unused polygon budget
    if eff_curved >= 0.45 and is_coarse and not is_low_tier:
        if utilization < 0.58:
            underbudget_faceted = True
            errors.append(
                f"UNDER-BUDGET FACETED SILHOUETTE: asset uses only {total_tris:,}/{eff_max_tris:,} tris "
                f"({utilization * 100.0:.1f}% of budget, {unused_tris:,} tris unused) while reference normal "
                f"analysis shows {eff_curved * 100.0:.0f}% curved surfaces and mesh silhouette is coarse "
                f"(max_ring_segs={max_ring}, N_eff={round(min_neff, 1) if min_neff else 'n/a'}) — "
                f"call vflib.detail.compute_dynamic_density_plan(...) to escalate to hero_segs={plan['hero_segs']}, "
                f"roll_rings={plan['roll_rings']}, arc_segs={plan['arc_segs']} (~{plan['target_tris_range'][0]:,}-{plan['target_tris_range'][1]:,} tris)!"
            )
        elif utilization < 0.72:
            warnings.append(
                f"UNDER-UTILIZED CURVED BUDGET: asset uses {total_tris:,}/{eff_max_tris:,} tris "
                f"({utilization * 100.0:.1f}%, {unused_tris:,} tris unused) with ref_curved={eff_curved * 100.0:.0f}% "
                f"and max_ring_segs={max_ring} — consider escalating via vflib.detail.compute_dynamic_density_plan(...) "
                f"to hero_segs={plan['hero_segs']} for smoother silhouette curves."
            )

    # Gate 2 (v2.7): Starved small curved sub-part / blocky hardware while significant budget sits unused
    unused_gate_min = max(300, int(round(0.10 * eff_max_tris)))
    if eff_curved >= 0.40 and unused_tris >= unused_gate_min and not is_low_tier:
        if min_ext_ring is not None and min_ext_ring < 12:
            starved_subpart_faceted = True
            errors.append(
                f"STARVED SUB-PART FACETED SILHOUETTE: smallest smooth exterior circular hardware has only "
                f"min_exterior_ring_segs={min_ext_ring} (< 12 min) while {unused_tris:,}/{eff_max_tris:,} tris "
                f"({100.0 - utilization * 100.0:.1f}%) remain unused (ref_curved={eff_curved * 100.0:.0f}%) — "
                f"reallocate via vflib.detail.allocate_component_budgets / solve_density_plan_closed_loop "
                f"(and clean seated sub-part fallback if host grid caps boss segs) so hero hardware reaches >= 16-20 segs!"
            )
        elif min_ext_ring is not None and min_ext_ring < 16 and utilization < 0.80:
            warnings.append(
                f"UNDER-SEGMENTED HARDWARE SUB-PART: min_exterior_ring_segs={min_ext_ring} (< 16) with "
                f"{unused_tris:,}/{eff_max_tris:,} tris unused ({utilization * 100.0:.1f}% used) — "
                f"upgrade circular hardware via vflib.detail.allocate_component_budgets to >= 16-20 segs."
            )

        if starved_boxy_count > 0 and unused_tris >= int(round(0.15 * eff_max_tris)):
            if utilization < 0.75 and eff_curved >= 0.50:
                starved_subpart_faceted = True
                errors.append(
                    f"STARVED BOXY HARDWARE SUB-PART: found {starved_boxy_count} crisp unbeveled boxy hardware "
                    f"sub-part(s) (<=48 tris, ortho>90%, razor>50%) while {unused_tris:,}/{eff_max_tris:,} tris remain "
                    f"unused on a curved asset (ref_curved={eff_curved * 100.0:.0f}%) — bevel/round strap keepers, "
                    f"buckles, and hardware using unused polygon budget!"
                )
            else:
                warnings.append(
                    f"BOXY HARDWARE SUB-PART HEADROOM: found {starved_boxy_count} unbeveled boxy hardware sub-part(s) "
                    f"with {unused_tris:,} unused tris — consider adding smooth bevels/rounded profiles."
                )

    # Gate 3 (v2.7): Smart under-utilized budget warning ONLY when tangible quality headroom exists
    util_warn_thr = 0.78 if is_ugc_budget else 0.72
    norm_p90_err = ref_sig.get("normal_p90_angular_err_deg")
    has_quality_headroom = (
        (max_ring is not None and max_ring < 44)
        or (min_ext_ring is not None and min_ext_ring < 20)
        or (min_neff is not None and min_neff < 36.0)
        or (starved_boxy_count > 0)
        or (norm_p90_err is not None and float(norm_p90_err) > 35.0)
    )
    if (
        not errors
        and not warnings
        and not is_low_tier
        and eff_curved >= 0.45
        and utilization < util_warn_thr
        and unused_tris >= unused_gate_min
        and has_quality_headroom
    ):
        warnings.append(
            f"UNDER-UTILIZED CURVED BUDGET WITH QUALITY HEADROOM: asset uses {total_tris:,}/{eff_max_tris:,} tris "
            f"({utilization * 100.0:.1f}%, {unused_tris:,} tris unused; max_ring={max_ring}, "
            f"min_ext_ring={min_ext_ring}, N_eff={round(min_neff, 1) if min_neff else 'n/a'}) — "
            f"use vflib.detail.solve_density_plan_closed_loop to invest remaining budget in smoother hardware/curves."
        )

    return {
        "enabled": True,
        "profile": eff_profile,
        "total_tris": int(total_tris),
        "max_tris": int(eff_max_tris),
        "utilization_pct": round(utilization * 100.0, 1),
        "unused_tris": int(unused_tris),
        "ref_curved_frac": round(eff_curved, 4),
        "max_ring_segs": max_ring,
        "min_exterior_ring_segs": min_ext_ring,
        "starved_boxy_subparts": int(starved_boxy_count),
        "min_n_eff": round(min_neff, 2) if min_neff is not None else None,
        "underbudget_faceted": underbudget_faceted,
        "starved_subpart_faceted": starved_subpart_faceted,
        "recommended_plan": plan,
        "errors": errors,
        "warnings": warnings,
    }


def _mat_has_image_base_color(mat: bpy.types.Material | None) -> bool:
    """Return True if `mat` drives Base Color with a loaded `ShaderNodeTexImage` or is tagged as a label material."""
    if mat is None:
        return False
    if bool(mat.get("vf_product_label_mat")):
        return True
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return False
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return False
    bc = bsdf.inputs.get("Base Color")
    if bc is None or not bc.is_linked:
        return False
    visited = set()
    stack = [lk.from_node for lk in bc.links]
    while stack:
        node = stack.pop()
        if node in visited:
            continue
        visited.add(node)
        if node.type == "TEX_IMAGE" and getattr(node, "image", None) is not None:
            return True
        for inp in node.inputs:
            if inp.is_linked:
                for lk in inp.links:
                    stack.append(lk.from_node)
    return False


def audit_shader_mappings(objs) -> list[str]:
    """Universal Hard-Surface Shader Mapping Audit (HARD QA ERROR).

    Catches 2D procedural masonry/tile nodes (`ShaderNodeTexBrick`, `ShaderNodeTexChecker`)
    fed raw XY `Object`/`Generated` coordinates on vertical wall faces (`±X` / `±Y`), which
    causes vertical stripes on `±X` walls and flat solid smears on `±Y` walls.
    Require `vflib.mats.make_wall_aligned_coords()` (`U=X+Y, V=Z`), rotated mapping, or UV coords!
    """
    violations: list[str] = []
    seen_mats: set[tuple[int, str]] = set()
    dg = bpy.context.evaluated_depsgraph_get()

    def _trace_vector_alignment(vec_sock, depth: int = 8) -> tuple[bool, str]:
        """Return `(is_wall_safe, source_desc)`. True if UV, Z-swapped CombineXYZ, or X/Y-rotated Mapping."""
        if not vec_sock.is_linked:
            return False, "unlinked Generated XY"
        if depth <= 0:
            return True, "complex"
        lk = vec_sock.links[0]
        node = lk.from_node
        out_name = lk.from_socket.name
        if node.type == "UVMAP":
            return True, "UVMap"
        if node.type == "TEX_COORD":
            if out_name == "UV":
                return True, "TexCoord.UV"
            return False, f"TexCoord.{out_name}"
        if node.type == "NEW_GEOMETRY":
            return False, f"Geometry.{out_name}"
        if node.type == "COMBXYZ":
            # Wall-aligned if Y (or X) receives Z from a SeparateXYZ node!
            for ch in ("X", "Y"):
                ch_inp = node.inputs.get(ch)
                if ch_inp and ch_inp.is_linked:
                    src_n = ch_inp.links[0].from_node
                    src_s = ch_inp.links[0].from_socket.name
                    if src_n.type == "SEPXYZ" and src_s == "Z":
                        return True, "WallAligned(Z)"
                    # Also accept Math chain fed by SepXYZ.Z
                    sub_stack = [src_n]
                    sub_seen = set()
                    while sub_stack:
                        sn = sub_stack.pop()
                        if sn in sub_seen:
                            continue
                        sub_seen.add(sn)
                        for sinp in sn.inputs:
                            if sinp.is_linked:
                                flk = sinp.links[0]
                                if flk.from_node.type == "SEPXYZ" and flk.from_socket.name == "Z":
                                    return True, "WallAligned(Z)"
                                sub_stack.append(flk.from_node)
            return False, "CombineXYZ(no Z)"
        if node.type == "MAPPING":
            rot = node.inputs.get("Rotation")
            if rot is not None and not rot.is_linked:
                rx, ry, _rz = rot.default_value
                if abs(float(rx)) >= math.radians(15.0) or abs(float(ry)) >= math.radians(15.0):
                    return True, "RotatedMapping"
            v_in = node.inputs.get("Vector")
            if v_in is not None:
                return _trace_vector_alignment(v_in, depth - 1)
            return False, "Mapping(unlinked)"
        # Any other vector transform: trace upstream Vector input if present
        v_in = node.inputs.get("Vector")
        if v_in is not None:
            return _trace_vector_alignment(v_in, depth - 1)
        return True, node.type

    seen_data: set[int] = set()
    for ob in objs:
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        # Quick pre-check: does object even use any TexBrick or TexChecker material?
        cand_slots: dict[int, bpy.types.Material] = {}
        for si, slot in enumerate(ob.material_slots):
            mat = slot.material
            if mat is None or getattr(mat, "node_tree", None) is None:
                continue
            if any(n.type in ("TEX_BRICK", "TEX_CHECKER") for n in mat.node_tree.nodes):
                cand_slots[si] = mat
        if not cand_slots:
            continue

        # Measure vertical (±X / ±Y) vs total face area per candidate material in world space
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            vert_area_by_slot: dict[int, float] = {}
            tot_area_by_slot: dict[int, float] = {}
            for f in bm.faces:
                if f.material_index not in cand_slots:
                    continue
                fa = float(f.calc_area())
                tot_area_by_slot[f.material_index] = tot_area_by_slot.get(f.material_index, 0.0) + fa
                fn = f.normal
                if fn.length < 0.5:
                    continue
                if abs(fn.z) < 0.35 and (abs(fn.x) > 0.70 or abs(fn.y) > 0.70):
                    vert_area_by_slot[f.material_index] = vert_area_by_slot.get(f.material_index, 0.0) + fa
        finally:
            bm.free()

        for si, mat in cand_slots.items():
            v_a = vert_area_by_slot.get(si, 0.0)
            t_a = max(tot_area_by_slot.get(si, 0.0), 1e-6)
            # Only flag vertical-wall materials (ignore horizontal floor/ceiling slabs whose thin perimeter edges happen to be vertical!)
            if v_a < 0.50 or (v_a / t_a) < 0.35:
                continue
            key = (ptr, mat.name)
            if key in seen_mats:
                continue
            seen_mats.add(key)
            for node in mat.node_tree.nodes:
                if node.type not in ("TEX_BRICK", "TEX_CHECKER"):
                    continue
                if not any(out.is_linked for out in node.outputs):
                    continue
                vec_inp = node.inputs.get("Vector")
                if vec_inp is None:
                    continue
                is_safe, src_desc = _trace_vector_alignment(vec_inp)
                if not is_safe:
                    violations.append(
                        f"{mat.name} on {ob.name}: {node.type} uses raw XY ({src_desc}) on vertical wall faces "
                        f"({vert_area_by_slot[si]:.1f}m² — causes vertical stripes on ±X walls & flat smears on ±Y walls; "
                        f"use vflib.mats.make_wall_aligned_coords() or UV coordinates!)"
                    )
    return violations


def audit_interior_window_obstructions(objs) -> list[str]:
    """Universal Interior Fixture vs. Architectural Window Clearance Audit (HARD QA ERROR).

    Detects solid interior wall-mounted appliances, range hoods, cabinets, racks, or counters
    that overlap the glazed interior daylight aperture of an architectural window or clerestory
    within `0.38 m` of the interior window face (blocking `>= 12 cm` in both tangent & Z and
    `>= 10%` of the window aperture area). Cleanly ignores intentional storefront window posters/neon!
    """
    violations: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    def _obj_world_aabb(o: bpy.types.Object) -> tuple[Vector, Vector]:
        pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
        return (
            Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))),
        )

    # Locate architectural windows (excluding skylights, doors, coolers & glass furniture)
    windows: list[dict] = []
    wall_centers: list[Vector] = []
    for ob in meshes:
        if _is_wall_shell_candidate(ob):
            lo, hi = _obj_world_aabb(ob)
            wall_centers.append(0.5 * (lo + hi))
        wrole = str(ob.get("vf_window_role") or "").strip().lower()
        arole = _arch_role(ob)
        low = ob.name.lower()
        if wrole in ("window", "curtain_wall") or arole == "window":
            if "skylight" in low or arole == "skylight" or "transom" in low:
                continue
            lo, hi = _obj_world_aabb(ob)
            dims = hi - lo
            if dims.z < 0.35 or max(dims.x, dims.y) < 0.45:
                continue
            # Identify thin wall normal axis (X if dx < dy else Y)
            if dims.x < dims.y:
                axis = "X"
                u0, u1 = float(lo.y) + 0.06, float(hi.y) - 0.06
                n_lo, n_hi = float(lo.x), float(hi.x)
            else:
                axis = "Y"
                u0, u1 = float(lo.x) + 0.06, float(hi.x) - 0.06
                n_lo, n_hi = float(lo.y), float(hi.y)
            z0, z1 = float(lo.z) + 0.06, float(hi.z) - 0.06
            if u1 <= u0 + 0.15 or z1 <= z0 + 0.15:
                continue
            windows.append(
                {
                    "ob": ob,
                    "axis": axis,
                    "u0": u0,
                    "u1": u1,
                    "z0": z0,
                    "z1": z1,
                    "n_lo": n_lo,
                    "n_hi": n_hi,
                    "center": 0.5 * (lo + hi),
                }
            )

    if not windows:
        return []

    bldg_center = (
        sum(wall_centers, Vector((0.0, 0.0, 0.0))) / len(wall_centers)
        if wall_centers
        else sum((w["center"] for w in windows), Vector((0.0, 0.0, 0.0))) / len(windows)
    )

    # Determine interior-facing half-space for each window
    for w in windows:
        if w["axis"] == "X":
            w["in_sign"] = -1.0 if w["center"].x >= bldg_center.x else 1.0
            w["in_face"] = w["n_lo"] if w["in_sign"] < 0 else w["n_hi"]
        else:
            w["in_sign"] = -1.0 if w["center"].y >= bldg_center.y else 1.0
            w["in_face"] = w["n_lo"] if w["in_sign"] < 0 else w["n_hi"]

    skip_kw = (
        "shell", "wall", "plinth", "pilaster", "parapet", "coping", "canopy", "sign", "marquee",
        "awning", "poster", "neon", "bulb", "light", "lamp", "window", "glaz", "glass", "curtain", "storefront",
        "door", "transom", "skylight", "vent", "louver", "hvac", "roof", "site", "road", "sidewalk",
        "palm", "tree", "hedge", "botanical", "blind", "shade", "interior_arch", "floor", "ceiling",
        "trim", "conduit", "utilities",
    )
    fixture_objs: list[bpy.types.Object] = []
    for ob in meshes:
        if bool(ob.get("vf_window_decor")) or bool(ob.get("vf_is_bulb")):
            continue
        if _is_wall_shell_candidate(ob) or str(ob.get("vf_window_role") or ""):
            continue
        if str(ob.get("sc_role") or "").lower() in ("neon", "glass"):
            continue
        if str(ob.get("vf_asset_set") or "").lower() in ("signage", "lighting", "neon_bulbs", "hero", "bay_doors", "rooftop_hvac"):
            continue
        low = ob.name.lower()
        if any(k in low for k in skip_kw):
            continue
        fixture_objs.append(ob)

    for fob in fixture_objs:
        flo, fhi = _obj_world_aabb(fob)
        # Fast AABB pre-filter against each window
        cand_wins = []
        for w in windows:
            if fhi.z < w["z0"] + 0.10 or flo.z > w["z1"] - 0.10:
                continue
            if w["axis"] == "X":
                if fhi.y < w["u0"] + 0.10 or flo.y > w["u1"] - 0.10:
                    continue
                if w["in_sign"] < 0:
                    if flo.x > w["in_face"] + 0.06 or fhi.x < w["in_face"] - 0.38:
                        continue
                else:
                    if fhi.x < w["in_face"] - 0.06 or flo.x > w["in_face"] + 0.38:
                        continue
            else:
                if fhi.x < w["u0"] + 0.10 or flo.x > w["u1"] - 0.10:
                    continue
                if w["in_sign"] < 0:
                    if flo.y > w["in_face"] + 0.06 or fhi.y < w["in_face"] - 0.38:
                        continue
                else:
                    if fhi.y < w["in_face"] - 0.06 or flo.y > w["in_face"] + 0.38:
                        continue
            cand_wins.append(w)

        if not cand_wins:
            continue

        # Check individual solid islands of `fob` so unrelated islands (e.g. hanging ceiling rods) don't false-hit!
        bm = _world_bmesh(fob, dg=dg, evaluated=True)
        try:
            _, isls = _connected_islands_data(bm)
        finally:
            bm.free()

        for w in cand_wins:
            win_u_span = w["u1"] - w["u0"]
            win_z_span = w["z1"] - w["z0"]
            win_area = max(1e-6, win_u_span * win_z_span)
            for isl in isls:
                ilo, ihi = isl["lo"], isl["hi"]
                idims = isl["dims"]
                # Skip thin rods/wires/slender hangers (< 5 cm in two axes)
                if sorted((float(idims.x), float(idims.y), float(idims.z)))[1] < 0.055:
                    continue
                if w["axis"] == "X":
                    # Must sit on the INTERIOR side within 0.38 m of the window plane
                    if w["in_sign"] < 0:
                        if float(ilo.x) > w["in_face"] + 0.04 or float(ihi.x) < w["in_face"] - 0.38:
                            continue
                    else:
                        if float(ihi.x) < w["in_face"] - 0.04 or float(ilo.x) > w["in_face"] + 0.38:
                            continue
                    ov_u = min(float(ihi.y), w["u1"]) - max(float(ilo.y), w["u0"])
                else:
                    if w["in_sign"] < 0:
                        if float(ilo.y) > w["in_face"] + 0.04 or float(ihi.y) < w["in_face"] - 0.38:
                            continue
                    else:
                        if float(ihi.y) < w["in_face"] - 0.04 or float(ilo.y) > w["in_face"] + 0.38:
                            continue
                    ov_u = min(float(ihi.x), w["u1"]) - max(float(ilo.x), w["u0"])
                ov_z = min(float(ihi.z), w["z1"]) - max(float(ilo.z), w["z0"])
                if ov_u >= 0.14 and ov_z >= 0.14 and (ov_u * ov_z) / win_area >= 0.08:
                    violations.append(
                        f"{fob.name}: interior fixture overlaps glazed aperture of window {w['ob'].name} "
                        f"by {ov_u:.2f}m x {ov_z:.2f}m ({100.0 * (ov_u * ov_z) / win_area:.0f}% of window area — "
                        f"relocate window opening or shift fixture cleanly clear of glazing!)"
                    )
                    break

    return violations


def audit_prop_and_texture_quality(objs) -> dict[str, list[str]]:
    """Universal 3D Prop Silhouette & Texture/Texel-Density Quality Audit.

    Enforces two universal quality gates across ALL buildings & prop assets:
    1. **Basic-Shape / Untextured Merchandise Detector (HARD QA ERROR):**
       Audits retail, shelf, cooler, display, grocery, produce, bakery, bar, and merchandise
       fixtures. Flags meshes whose compact product-sized islands (`0.045..0.44 m`) are built
       from untextured basic primitives (blank plain boxes, constant-radius flat cylinders, or
       smooth spheres with zero sculpted silhouette detail and zero printed `ShaderNodeTexImage`
       packaging/label artwork).
    2. **Architectural Tile / Pattern Baked Texel-Density Guard (QA WARNING):**
       Flags large architectural/interior meshes (`>= 40 m²`) where a detailed procedural tile/brick
       material covers `< 8%` of total mesh area (which causes subway tile/brick detail to blur out
       when baked onto a shared 2K atlas; split into its own dedicated mesh & `vf_asset_set`!).
    """
    errors: list[str] = []
    warnings: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return {"errors": errors, "warnings": warnings}

    merch_kw = (
        "gondola", "cooler", "merchandise", "product", "products", "grocery", "produce",
        "bakery", "deli_display", "displaycase", "display_case", "pantry", "liquor",
        "bar_bottles", "shelfstock", "shelf_stock", "retail_display", "store_display",
        "snack_rack", "beverage_rack", "checkout", "stockroom", "pallet",
    )
    merch_excl = (
        "cartcorral", "shoppingcart", "hood",
        "menu", "slicer", "scale", "bollard", "bumper", "backprep", "vending", "ice_merch",
        "shell", "wall", "door", "window", "lighting", "hvac", "skylight",
    )
    packaged_kw = (
        "gondola", "cooler", "merchandise", "product", "grocery", "pantry",
        "shelfstock", "shelf_stock", "liquor", "bar_bottles", "stockroom", "pallet",
    )

    seen_data: set[int] = set()
    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        low = ob.name.lower()
        aset = str(ob.get("vf_asset_set") or "").lower()
        cls = _infer_detail_class(ob)

        # ---- Check 2: Architectural / interior tile texel-density starvation warning ----
        if cls in ("arch_shell", "secondary_prop"):
            tile_slots = {}
            for si, slot in enumerate(ob.material_slots):
                mat = slot.material
                if mat is None or getattr(mat, "node_tree", None) is None:
                    continue
                if bool(mat.get("vf_wall_aligned_tile")) or any(
                    n.type == "TEX_BRICK" and "tile" in mat.name.lower() and "floor" not in mat.name.lower() and "ceil" not in mat.name.lower()
                    for n in mat.node_tree.nodes
                ):
                    tile_slots[si] = mat
            if tile_slots:
                bm_a = _world_bmesh(ob, dg=dg, evaluated=True)
                try:
                    tot_area = sum(float(f.calc_area()) for f in bm_a.faces)
                    if tot_area >= 40.0:
                        for si, mat in tile_slots.items():
                            m_area = sum(float(f.calc_area()) for f in bm_a.faces if f.material_index == si)
                            if m_area >= 0.50:
                                pct = 100.0 * m_area / tot_area
                                if pct < 8.0:
                                    warnings.append(
                                        f"texel-density: {ob.name} material {mat.name} covers only {pct:.1f}% "
                                        f"({m_area:.1f}m² of {tot_area:.1f}m²) — split detailed tile wall into its own "
                                        f"dedicated mesh & vf_asset_set so 2K baking preserves crisp grout joints!"
                                    )
                finally:
                    bm_a.free()

        # ---- Check 1: Merchandise / Product Basic-Shape & Untextured Prop Detector ----
        explicit_prod = bool(ob.get("vf_has_products"))
        is_merch = explicit_prod or (
            any(k in low or k in aset for k in merch_kw) and not any(ex in low for ex in merch_excl)
        )
        if not is_merch:
            continue
        is_shipping_carton_obj = ("shipping_carton" in low) or ("shipping_carton" in aset)
        is_packaged = (explicit_prod or any(k in low or k in aset for k in packaged_kw)) and not is_shipping_carton_obj

        slot_has_img = [_mat_has_image_base_color(s.material) for s in ob.material_slots]
        has_img_sibling = any(
            o is not ob
            and (o.get("vf_split_from") == ob.name or o.name.startswith(ob.name + "_"))
            and any(_mat_has_image_base_color(s.material) for s in o.material_slots)
            for o in meshes
        )
        slot_is_glass = [
            (s.material is not None and ("glass" in s.material.name.lower() or str(s.material.get("sc_role") or "").lower() == "glass"))
            for s in ob.material_slots
        ]

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)
            prod_count = 0
            textured_count = 0
            basic_untextured = 0
            basic_shapes = 0

            for isl in isls:
                dims = isl["dims"]
                max_d = max(float(dims.x), float(dims.y), float(dims.z))
                min_d = min(float(dims.x), float(dims.y), float(dims.z))
                if not (0.045 <= max_d <= 0.44 and min_d >= 0.022):
                    continue
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                iverts = [bm.verts[vi] for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                if len(ifaces) < 4 or not iverts:
                    continue
                # Ignore glass panes
                if all(0 <= f.material_index < len(slot_is_glass) and slot_is_glass[f.material_index] for f in ifaces):
                    continue

                prod_count += 1
                has_img = any(0 <= f.material_index < len(slot_has_img) and slot_has_img[f.material_index] for f in ifaces)
                if has_img:
                    textured_count += 1

                # Classify whether this island is a basic primitive shape (plain box, constant-radius cylinder, or smooth ellipsoid)
                tot_f_area = sum(float(f.calc_area()) for f in ifaces)
                if tot_f_area < 1e-7:
                    continue

                # (a) Basic plain cuboid/box: >= 82% area strictly axis-aligned & single-tier silhouette (<= 32 verts & <= 30 faces)
                ortho_area = sum(
                    float(f.calc_area()) for f in ifaces
                    if f.normal.length > 0.5 and max(abs(f.normal.x), abs(f.normal.y), abs(f.normal.z)) > 0.96
                )
                is_basic_box = (ortho_area / tot_f_area >= 0.82) and (len(iverts) <= 32) and (len(ifaces) <= 30)

                # (b) Basic constant-radius flat cylinder: vertical sides have uniform radial distance from centerline
                is_basic_cyl = False
                if not is_basic_box and float(dims.z) >= 0.05:
                    lo_z, hi_z = float(isl["lo"].z), float(isl["hi"].z)
                    cx_i, cy_i = 0.5 * (float(isl["lo"].x) + float(isl["hi"].x)), 0.5 * (float(isl["lo"].y) + float(isl["hi"].y))
                    side_rads = []
                    mid_verts = 0
                    for v in iverts:
                        fz = (float(v.co.z) - lo_z) / max(1e-6, hi_z - lo_z)
                        rr = math.hypot(float(v.co.x) - cx_i, float(v.co.y) - cy_i)
                        if rr > 0.004:
                            side_rads.append((fz, rr))
                        if 0.12 < fz < 0.88:
                            mid_verts += 1
                    # A plain cylinder has 0 intermediate silhouette rings between z=0 and z=1, OR constant radius across all rings
                    if side_rads:
                        r_max = max(r for _, r in side_rads)
                        r_min = min(r for _, r in side_rads)
                        if (mid_verts == 0 and (r_max - r_min) / max(r_max, 1e-6) < 0.05) or (
                            len(iverts) <= 38 and (r_max - r_min) / max(r_max, 1e-6) < 0.04
                        ):
                            # Confirm it actually has top/bottom horizontal caps (flat cylinder)
                            cap_area = sum(float(f.calc_area()) for f in ifaces if abs(f.normal.z) > 0.95)
                            if cap_area / tot_f_area >= 0.12:
                                is_basic_cyl = True

                # (c) Basic smooth UV-sphere/ellipsoid on produce/food (every vertex satisfies (dx/rx)^2+(dy/ry)^2+(dz/rz)^2 ~= 1)
                is_basic_sphere = False
                if not is_basic_box and not is_basic_cyl and any(k in low for k in ("produce", "fruit", "deli", "bakery")):
                    rx = max(0.01, 0.5 * float(dims.x))
                    ry = max(0.01, 0.5 * float(dims.y))
                    rz = max(0.01, 0.5 * float(dims.z))
                    cen = 0.5 * (isl["lo"] + isl["hi"])
                    errs_q = []
                    for v in iverts:
                        q = ((float(v.co.x) - cen.x) / rx) ** 2 + ((float(v.co.y) - cen.y) / ry) ** 2 + ((float(v.co.z) - cen.z) / rz) ** 2
                        errs_q.append(abs(math.sqrt(max(q, 0.0)) - 1.0))
                    if errs_q and (sum(errs_q) / len(errs_q)) < 0.025 and max(errs_q) < 0.06:
                        is_basic_sphere = True

                if is_basic_box or is_basic_cyl or is_basic_sphere:
                    basic_shapes += 1
                    if not has_img:
                        basic_untextured += 1

            if prod_count >= 6:
                if basic_untextured >= 6 and (basic_untextured / prod_count) >= 0.30:
                    errors.append(
                        f"{ob.name}: {basic_untextured}/{prod_count} product/prop islands are untextured basic primitives "
                        f"(plain boxes/flat cylinders/smooth spheres) — replace with sculpted vflib.props silhouettes "
                        f"(bottles w/ necks & caps, beaded cans, gabled cartons, handled jugs, sculpted produce/bakery) "
                        f"and printed label textures!"
                    )
                elif is_packaged and textured_count == 0 and not has_img_sibling:
                    errors.append(
                        f"{ob.name}: 0/{prod_count} retail merchandise items use printed label/packaging textures — "
                        f"map products onto a crisp vflib.props label atlas (ShaderNodeTexImage) instead of blank flat plastic!"
                    )
                elif is_packaged and basic_shapes >= 6 and (basic_shapes / prod_count) >= 0.55:
                    errors.append(
                        f"{ob.name}: {basic_shapes}/{prod_count} merchandise items are plain basic boxes/flat cylinders "
                        f"without sculpted packaging silhouettes (necks, caps, chime rims, gables, handles, or tucked seams)!"
                    )

            # (d) Buried / sunken product & produce embed audit (catches fruit/items buried > 30% inside solid wood/cabinet blocks!)
            support_boxes = [
                isl for isl in isls
                if float(isl["dims"].x) >= 0.25 and float(isl["dims"].y) >= 0.25 and float(isl["dims"].z) >= 0.045
                and len(isl["faces"]) <= 180
            ]
            if support_boxes and prod_count >= 4:
                buried_cnt = 0
                for isl in isls:
                    d = isl["dims"]
                    max_d = max(float(d.x), float(d.y), float(d.z))
                    min_d = min(float(d.x), float(d.y), float(d.z))
                    if not (0.045 <= max_d <= 0.28 and min_d >= 0.025 and float(d.z) >= 0.035):
                        continue
                    cx_p = 0.5 * (float(isl["lo"].x) + float(isl["hi"].x))
                    cy_p = 0.5 * (float(isl["lo"].y) + float(isl["hi"].y))
                    z0_p, z1_p = float(isl["lo"].z), float(isl["hi"].z)
                    h_p = max(1e-4, z1_p - z0_p)
                    for sb in support_boxes:
                        if sb is isl:
                            continue
                        if (
                            float(sb["lo"].x) + 0.015 <= cx_p <= float(sb["hi"].x) - 0.015
                            and float(sb["lo"].y) + 0.015 <= cy_p <= float(sb["hi"].y) - 0.015
                        ):
                            z_top_s = float(sb["hi"].z)
                            z_bot_s = float(sb["lo"].z)
                            if z0_p < z_top_s and z1_p > z_top_s and z0_p >= z_bot_s - 0.01:
                                embed = z_top_s - z0_p
                                if embed > 0.016 and (embed / h_p) > 0.30:
                                    buried_cnt += 1
                                    break
                if buried_cnt >= 4:
                    errors.append(
                        f"{ob.name}: {buried_cnt} produce/product items are buried > 30% deep inside solid support block(s) — "
                        f"use open hollow crates (vflib.props.add_slatted_produce_crate) and seat items cleanly ON TOP (`resting_on_z=True`)!"
                    )

            # (e) Clipped / wall-embedded product handle guard (catches jug/mug handles trapped inside container body with < 8 mm finger gap!)
            container_isls = [
                isl for isl in isls
                if 0.14 <= float(isl["dims"].z) <= 0.36
                and 0.08 <= float(isl["dims"].x) <= 0.24
                and 0.08 <= float(isl["dims"].y) <= 0.24
                and len(isl["faces"]) >= 32
            ]
            if container_isls:
                clipped_handles = 0
                for hisl in isls:
                    hd = hisl["dims"]
                    h_min = min(float(hd.x), float(hd.y), float(hd.z))
                    h_max = max(float(hd.x), float(hd.y), float(hd.z))
                    if not (0.010 <= h_min <= 0.038 and 0.06 <= h_max <= 0.18 and 0.05 <= float(hd.z) <= 0.18 and len(hisl["faces"]) >= 20):
                        continue
                    h_lo, h_hi = hisl["lo"], hisl["hi"]
                    for cisl in container_isls:
                        if cisl is hisl:
                            continue
                        c_lo, c_hi = cisl["lo"], cisl["hi"]
                        # Handle overlaps container vertically and horizontally on one side
                        if h_hi.z < c_lo.z + 0.03 or h_lo.z > c_hi.z - 0.01:
                            continue
                        if h_hi.x < c_lo.x - 0.04 or h_lo.x > c_hi.x + 0.04 or h_hi.y < c_lo.y - 0.04 or h_lo.y > c_hi.y + 0.04:
                            continue
                        # Measure maximum outward protrusion beyond the container AABB in XY
                        protr_x = max(float(h_hi.x - c_hi.x), float(c_lo.x - h_lo.x))
                        protr_y = max(float(h_hi.y - c_hi.y), float(c_lo.y - h_lo.y))
                        max_protr = max(protr_x, protr_y)
                        # A wall-stabbed jug handle barely pokes out 2..12 mm past the wall instead of clearing >= 16 mm!
                        if -0.005 <= max_protr < 0.014:
                            clipped_handles += 1
                            break
                if clipped_handles >= 2:
                    errors.append(
                        f"{ob.name}: {clipped_handles} container handle(s) clip into / skim their own body wall "
                        f"(protrusion < 14 mm — sweep exterior arched handles cleanly outside the container via vflib.props.add_sculpted_handled_jug)!"
                    )
        finally:
            bm.free()

    return {"errors": errors, "warnings": warnings}


def audit_per_island_normals_and_uvs(objs) -> list[str]:
    """Universal Per-Island Signed-Volume Normal, Twisted-Quad & Zero-UV Collapse Audit (HARD QA ERROR).

    Catches three silent asset bugs across EVERY mesh in any building or prop scene:
      1. Any closed manifold island with negative signed volume (`vol < -1e-6`, inverted inside-out normals).
      2. Severely twisted/bowtie non-planar quads (`dot(n1, n2) < 0.35`, collapsed handles/swept tubes).
      3. UV-mapped / image-textured meshes where `> 8%` (`>= 25` faces) have collapsed zero UV area (`< 1e-9`).
    """
    violations: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    seen_data: set[int] = set()

    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        has_img_mat = any(_mat_has_image_base_color(s.material) for s in ob.material_slots)
        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)

            neg_islands = 0
            for isl in isls:
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                if len(ifaces) < 4:
                    continue
                is_closed = all(len(e.link_faces) == 2 for f in ifaces for e in f.edges)
                if not is_closed:
                    continue
                ref_p = ifaces[0].verts[0].co
                vol = 0.0
                for cf in ifaces:
                    vs = [v.co - ref_p for v in cf.verts]
                    v0 = vs[0]
                    for i in range(1, len(vs) - 1):
                        vol += float(v0.dot(vs[i].cross(vs[i + 1]))) / 6.0
                if vol < -1e-8:
                    neg_islands += 1
            if neg_islands > 0:
                violations.append(
                    f"{ob.name}: {neg_islands} closed island(s) have inverted inside-out normals (negative signed volume) — "
                    f"fix outward face winding / run ensure_all_islands_outward()!"
                )

            twisted_q = 0
            for f in bm.faces:
                if len(f.verts) == 4:
                    v0, v1, v2, v3 = [v.co for v in f.verts]
                    n1 = (v1 - v0).cross(v2 - v0)
                    n2 = (v2 - v0).cross(v3 - v0)
                    if n1.length > 1e-8 and n2.length > 1e-8 and float(n1.normalized().dot(n2.normalized())) < 0.35:
                        twisted_q += 1
            if twisted_q >= 4:
                violations.append(
                    f"{ob.name}: {twisted_q} severely twisted/bowtie non-planar quads (broken swept tube/handle geometry)!"
                )

            if has_img_mat and len(bm.faces) >= 40:
                uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
                # Only check UVMap zero-area when UVMap is actually consumed by a baked/image shader (not procedural GraphicUV-only)
                uses_uvmap = False
                for s in ob.material_slots:
                    m = s.material
                    if m is None or getattr(m, "node_tree", None) is None:
                        continue
                    has_tex = any(n.type == "TEX_IMAGE" and getattr(n, "image", None) is not None for n in m.node_tree.nodes)
                    uses_graphic_only = any(
                        n.type == "UVMAP" and str(getattr(n, "uv_map", "") or "") == "GraphicUV"
                        for n in m.node_tree.nodes
                    )
                    if has_tex and not uses_graphic_only:
                        uses_uvmap = True
                        break
                if uses_uvmap and uv_lay is not None:
                    zero_uv = 0
                    for f in bm.faces:
                        uvs = [l[uv_lay].uv for l in f.loops]
                        if len(uvs) < 3:
                            continue
                        ua = 0.0
                        for i in range(1, len(uvs) - 1):
                            ua += abs(
                                (uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y)
                                - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y)
                            ) * 0.5
                        if ua < 1e-9:
                            zero_uv += 1
                    pct_z = 100.0 * zero_uv / len(bm.faces)
                    if zero_uv >= 25 and pct_z > 8.0:
                        violations.append(
                            f"{ob.name}: {zero_uv}/{len(bm.faces)} faces ({pct_z:.1f}%) have collapsed ZERO UV area on UVMap — "
                            f"fix UV packing scale ratio so small hardware/bevel islands are not crushed!"
                        )
        finally:
            bm.free()

    return violations


def audit_plumbing_and_fixtures(objs) -> list[str]:
    """Universal Gooseneck Faucet vs. Recessed Sink Basin Audit (HARD QA ERROR).

    Detects counter-mounted gooseneck faucets (curved U-bend spouts rising from counter height `0.80..1.10 m`
    with height `0.22..0.46 m` and an overhanging spout tip) and verifies that an actual recessed sink basin
    cavity (`>= 7 cm` recessed below the counter deck) sits directly beneath the spout — preventing faucets
    mounted over flat solid countertops or behind countertop appliances with no sink!
    """
    violations: list[str] = []
    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    seen_data: set[int] = set()

    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)
        low = ob.name.lower()
        if not any(k in low for k in ("prep", "sink", "kitchen", "deli", "bar", "bath", "vanity", "counter", "plumb")):
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            _, isls = _connected_islands_data(bm)
            if len(isls) < 2:
                continue

            # Build full-object BVH to raycast downward beneath candidate gooseneck faucet spouts
            bvh = BVHTree.FromBMesh(bm, epsilon=0.0)
            for isl in isls:
                d = isl["dims"]
                z0, z1 = float(isl["lo"].z), float(isl["hi"].z)
                h = float(d.z)
                horiz_max = max(float(d.x), float(d.y))
                horiz_min = min(float(d.x), float(d.y))
                # Characteristic gooseneck faucet island: sits at counter height (0.82..1.06m), tall arched U-tube
                # (h=0.22..0.48m, reach 0.14..0.34m, slender thickness <= 0.055m!)
                if not (0.80 <= z0 <= 1.08 and 0.22 <= h <= 0.48 and 0.13 <= horiz_max <= 0.36 and horiz_min <= 0.055):
                    continue
                iverts = [bm.verts[vi].co for vi in isl["verts"] if 0 <= vi < len(bm.verts)]
                if len(iverts) < 32:
                    continue
                # Find base cluster (lowest 15% verts) vs overhang spout end (furthest XY from base in mid-upper band)
                base_vs = [p for p in iverts if p.z <= z0 + 0.04]
                if not base_vs:
                    continue
                bx = sum(p.x for p in base_vs) / len(base_vs)
                by = sum(p.y for p in base_vs) / len(base_vs)
                mid_vs = [p for p in iverts if z0 + 0.12 <= p.z <= z1 - 0.05]
                if not mid_vs:
                    continue
                spout_pt = max(mid_vs, key=lambda p: math.hypot(p.x - bx, p.y - by))
                reach = math.hypot(spout_pt.x - bx, spout_pt.y - by)
                if reach < 0.11:
                    continue
                # Must actually turn downward at spout tip (verts exist below peak `z1 - 0.04` at overhang reach >= 0.11m!)
                peak_z = z1
                if spout_pt.z > peak_z - 0.045:
                    continue

                # Raycast strictly downward from just below the spout tip (`spout_pt.z - 0.025`) to check for a recessed basin!
                probe = Vector((spout_pt.x, spout_pt.y, spout_pt.z - 0.025))
                hit_loc, _hn, _ti, _dist = bvh.ray_cast(probe, Vector((0.0, 0.0, -1.0)), 0.65)
                if hit_loc is not None:
                    # A real sink basin floor sits at least 7 cm BELOW counter deck `z0` (`hit_loc.z <= z0 - 0.070`)!
                    if float(hit_loc.z) > z0 - 0.065:
                        violations.append(
                            f"{ob.name}: gooseneck faucet spout at ({spout_pt.x:.2f},{spout_pt.y:.2f}) has NO recessed sink basin "
                            f"beneath it (solid surface/appliance hit at Z={hit_loc.z:.3f}m vs counter Z={z0:.3f}m) — "
                            f"carve a real recessed sink basin (>= 14cm deep) beneath the spout and keep appliances clear!"
                        )
                        break
        finally:
            bm.free()

    return violations


# ---------------------------------------------------------------------------
# Phase 4 v2.0 Universal Audits: Glass Separation, UV Budget/Orientation,
# Sibling Class Parity & Post-Export Round-Trip Verification
# ---------------------------------------------------------------------------

def _is_transparent_glass_material(mat) -> bool:
    """Return True if `mat` is a transparent glass material (`SM_Glass_*` / `Alpha < 0.9` / `Transmission > 0.3`)."""
    if mat is None:
        return False
    if str(mat.get("sc_role") or "").strip().lower() == "glass":
        return True
    low = mat.name.lower()
    if any(ex in low for ex in ("frame", "mullion", "anodiz", "metal", "alum", "steel", "stucco", "concrete", "wood", "trim", "gasket", "seal")):
        return False
    if low.startswith("sm_glass") or "glass" in low or "glazing" in low or "windshield" in low:
        return True
    nt = getattr(mat, "node_tree", None)
    if getattr(mat, "use_nodes", False) and nt is not None:
        for node in nt.nodes:
            if node.type == "BSDF_PRINCIPLED":
                tr = node.inputs.get("Transmission Weight") or node.inputs.get("Transmission")
                if tr is not None and not tr.is_linked and float(tr.default_value) > 0.30:
                    return True
                al = node.inputs.get("Alpha")
                if al is not None and not al.is_linked and float(al.default_value) < 0.90:
                    return True
    return False


def audit_glass_material_separation(objs) -> list[str]:
    """Reject any mesh mixing transparent glass materials with opaque structural/frame materials on the SAME object.

    Guarantees architectural windows, door leaves, skylights, coolers, display cases, and vehicle
    windshields keep glass on separate pure-glass `*_Glass` meshes (respecting neon bulbs & botanicals).
    """
    violations: list[str] = []
    if bpy is None:
        return violations
    seen_data: set[int] = set()
    for ob in (objs or []):
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            continue
        if str(ob.get("sc_role") or "").strip().lower() == "neon" or bool(ob.get("vf_is_bulb")):
            continue
        if _infer_detail_class(ob) == "botanical":
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        slots = ob.material_slots
        if len(slots) < 2:
            continue
        n_polys = len(ob.data.polygons)
        mat_idx = [0] * n_polys
        ob.data.polygons.foreach_get("material_index", mat_idx)
        used = sorted(set(mat_idx))
        if len(used) < 2:
            continue

        glass_names: list[str] = []
        opaque_names: list[str] = []
        for si in used:
            mat = slots[si].material if 0 <= si < len(slots) else None
            if mat is None:
                opaque_names.append(f"<empty:{si}>")
            elif _is_transparent_glass_material(mat):
                glass_names.append(mat.name)
            else:
                opaque_names.append(mat.name)

        if glass_names and opaque_names:
            violations.append(
                f"{ob.name}: mixes transparent glass material(s) {glass_names} with opaque material(s) "
                f"{opaque_names} on the SAME mesh object — separate glazing into a pure-glass *_Glass object (sc_role='glass')!"
            )
    return violations


def _is_preserved_label_mat(mat) -> bool:
    if mat is None:
        return False
    if bool(mat.get("vf_product_label_mat")) or bool(mat.get("vf_preserved_label")):
        return True
    low = mat.name.lower()
    return any(
        k in low
        for k in ("product_label", "deli_packaging", "shipping_carton", "scale_dial", "label_atlas")
    )


def _is_baked_pbr_mat(mat) -> bool:
    if mat is None:
        return False
    low = mat.name.lower()
    if low.endswith("_baked"):
        return True
    nt = getattr(mat, "node_tree", None)
    if nt is None:
        return False
    tex_imgs = [n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image is not None]
    if len(tex_imgs) >= 3 and any(n.type == "NORMAL_MAP" for n in nt.nodes):
        return True
    return False


def audit_single_material_per_object(objs, *, baked_only: bool = False) -> list[str]:
    """Ensure mesh objects do not mix incompatible or uncollapsed multiple materials on one object.

    - Post-bake / Export (`baked_only=True`, or any object already using baked PBR maps):
      EVERY mesh object must use strictly `<= 1` material (`len(used_slots) <= 1`).
    - Pre-bake (`baked_only=False`):
      Procedural fixture materials that bake into one shared atlas are allowed together,
      while mixing a dedicated preserved label/packaging/carton/dial atlas with other materials
      on the same mesh is flagged immediately so Stage 2/4 keeps them as separate objects.
    (Glass+opaque mixing is checked by `audit_glass_material_separation`.)
    """
    violations: list[str] = []
    if bpy is None:
        return violations
    seen_data: set[int] = set()
    seen_em_mats: set[int] = set()
    for ob in (objs or []):
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            continue
        if bool(getattr(ob, "hide_render", False)):
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        slots = ob.material_slots
        if len(slots) == 0:
            continue
        n_polys = len(ob.data.polygons)
        mat_idx = [0] * n_polys
        ob.data.polygons.foreach_get("material_index", mat_idx)
        used = sorted(set(mat_idx))
        for si in used:
            m = slots[si].material if 0 <= si < len(slots) else None
            if m is not None and m.as_pointer() not in seen_em_mats and _is_baked_pbr_mat(m):
                seen_em_mats.add(m.as_pointer())
                bsdf = (
                    next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
                    if getattr(m, "node_tree", None) is not None
                    else None
                )
                em_inp = bsdf.inputs.get("Emission Color") if bsdf is not None else None
                if em_inp is not None and em_inp.is_linked:
                    violations.append(
                        f"{m.name}: baked PBR material links Principled BSDF.Emission Color to a texture — "
                        f"disconnect Emission Color so Roblox FBX SurfaceAppearance imports ColorMap cleanly!"
                    )
        if len(used) < 2:
            if baked_only and len(slots) > 1:
                slot_names = [s.material.name if s.material is not None else "<empty>" for s in slots]
                violations.append(
                    f"{ob.name}: carries {len(slots)} material slots {slot_names} (unused extra slots) — "
                    f"prune/split via vflib.bake.split_objects_by_material so every object has strictly 1 material slot!"
                )
            continue

        used_mats = [slots[si].material if 0 <= si < len(slots) else None for si in used]
        names = [m.name if m is not None else f"<empty:{si}>" for si, m in zip(used, used_mats)]
        # Skip pure glass+opaque already reported by audit_glass_material_separation when pre-bake
        has_glass = any(m is not None and _is_transparent_glass_material(m) for m in used_mats)
        has_opaque = any(m is None or not _is_transparent_glass_material(m) for m in used_mats)
        if has_glass and has_opaque and not baked_only:
            continue

        obj_is_baked = any(_is_baked_pbr_mat(m) for m in used_mats)
        if baked_only or obj_is_baked:
            violations.append(
                f"{ob.name}: uses {len(used)} materials {names} on ONE mesh object — "
                f"separate via vflib.bake.split_objects_by_material (or bake into 1 atlas) so every object has 1 material!"
            )
            continue

        preserved = [m.name for m in used_mats if m is not None and _is_preserved_label_mat(m)]
        others = [m.name for m in used_mats if m is not None and not _is_preserved_label_mat(m)]
        if preserved and others:
            violations.append(
                f"{ob.name}: mixes dedicated texture/label atlas {preserved} with material(s) {others} on ONE mesh — "
                f"split into separate single-material objects via vflib.bake.split_objects_by_material so Roblox/engines keep both textures!"
            )
    return violations


def audit_atlas_texel_density(
    objs,
    *,
    default_res: int = 2048,
    min_multi_px_per_m: float = 55.0,
    warn_multi_px_per_m: float = 80.0,
    pack_eff: float = 0.70,
) -> dict:
    """Detect overcrowded 2K bake atlases where multiple objects dilute UV texel density below crisp thresholds."""
    errors: list[str] = []
    warnings: list[str] = []
    by_set: dict[str, dict] = {}
    if bpy is None:
        return {"errors": errors, "warnings": warnings, "sets": by_set}

    seen_data: set[int] = set()
    for ob in (objs or ()):
        if ob is None or ob.type != "MESH" or ob.data is None or len(ob.data.polygons) == 0:
            continue
        if bool(getattr(ob, "hide_render", False)):
            continue
        role = str(ob.get("sc_role") or "").strip().lower()
        if role in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue
        slots = [s.material for s in ob.material_slots if s.material is not None]
        if slots and all(_is_transparent_glass_material(m) or _is_preserved_label_mat(m) for m in slots):
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        # Skip architectural meshes scaled by 4x ARCH_SCALE for texel density if caller passed unnormalized scene
        sc_scale = 1.0
        try:
            sc_scale = max(1e-4, float(bpy.context.scene.get("vf_scene_scale") or 1.0))
        except Exception:
            sc_scale = 1.0
        area = sum(float(p.area) for p in ob.data.polygons) / (sc_scale * sc_scale)
        aset = str(ob.get("vf_asset_set") or "").strip()
        if not aset:
            continue
        rec = by_set.setdefault(aset, {"area": 0.0, "objects": [], "res": int(default_res)})
        rec["area"] += area
        rec["objects"].append((ob.name, area))
        for m in slots:
            if _is_baked_pbr_mat(m) and getattr(m, "node_tree", None) is not None:
                for n in m.node_tree.nodes:
                    if n.type == "TEX_IMAGE" and n.image is not None and n.image.size[0] > 0:
                        rec["res"] = max(int(rec["res"]), int(n.image.size[0]))
                        break

    for aset, rec in sorted(by_set.items()):
        n_obs = len(rec["objects"])
        area = max(1e-6, float(rec["area"]))
        res = max(256, int(rec["res"]))
        px_per_m = math.sqrt((float(res) * float(res) * float(pack_eff)) / area)
        rec["px_per_m"] = round(px_per_m, 1)
        rec["object_count"] = n_obs
        if n_obs >= 2:
            if px_per_m < float(min_multi_px_per_m):
                errors.append(
                    f"atlas '{aset}' packs {n_obs} meshes ({area:.1f} m^2) into one {res}x{res} texture "
                    f"(~{px_per_m:.1f} px/m < {min_multi_px_per_m:.0f} px/m) — split large shells from openings/trim "
                    f"or rebalance with vflib.bake.rebalance_atlas_groups_by_texel_density!"
                )
            elif px_per_m < float(warn_multi_px_per_m):
                warnings.append(
                    f"atlas '{aset}' packs {n_obs} meshes ({area:.1f} m^2) into {res}x{res} "
                    f"(~{px_per_m:.1f} px/m < {warn_multi_px_per_m:.0f} px/m)"
                )
    return {"errors": errors, "warnings": warnings, "sets": by_set}


def _uv_layer_for_image_node(img_node) -> tuple[str | None, bool]:
    """Return `(uv_layer_name, uses_uv_coords)` for a `ShaderNodeTexImage` node."""
    vec_inp = img_node.inputs.get("Vector") if img_node.inputs else None
    if vec_inp is None or not vec_inp.is_linked:
        return ("", True)  # Default Blender UVMap
    visited = set()
    stack = [lk.from_socket for lk in vec_inp.links]
    while stack:
        sock = stack.pop()
        node = sock.node
        if node in visited:
            continue
        visited.add(node)
        if node.type == "UVMAP":
            return (str(getattr(node, "uv_map", "") or ""), True)
        if node.type == "TEX_COORD":
            if sock.name == "UV":
                return ("", True)
            return (None, False)  # Object / Generated / Camera / Normal
        for inp in getattr(node, "inputs", ()):
            if inp.is_linked:
                for lk in inp.links:
                    stack.append(lk.from_socket)
    return ("", True)


def _material_uvmap_images(mat) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]]]:
    """Inspect `mat` node tree -> `(uvmap_base_images, all_uv_images)` as `(img_ptr, img_name, uv_layer_name)`."""
    if mat is None or getattr(mat, "node_tree", None) is None:
        return [], []
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    base_nodes = set()
    if bsdf is not None:
        bc = bsdf.inputs.get("Base Color")
        if bc is not None and bc.is_linked:
            vis = set()
            st = [lk.from_node for lk in bc.links]
            while st:
                nd = st.pop()
                if nd in vis:
                    continue
                vis.add(nd)
                if nd.type == "TEX_IMAGE":
                    base_nodes.add(nd)
                for inp in nd.inputs:
                    if inp.is_linked:
                        for lk in inp.links:
                            st.append(lk.from_node)

    uvmap_imgs: list[tuple[int, str, str]] = []
    all_uv_imgs: list[tuple[int, str, str]] = []
    for n in nt.nodes:
        if n.type != "TEX_IMAGE" or getattr(n, "image", None) is None:
            continue
        uv_name, uses_uv = _uv_layer_for_image_node(n)
        if not uses_uv:
            continue
        img = n.image
        rec = (img.as_pointer(), img.name, uv_name or "")
        all_uv_imgs.append(rec)
        if n in base_nodes and (uv_name or "") in ("", "UVMap"):
            uvmap_imgs.append(rec)
    return uvmap_imgs, all_uv_imgs


def _raster_uv_coverage_pct(uv_tris: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float]]], res: int = 128) -> tuple[float, float]:
    """Return `(bbox_coverage_pct, raster_coverage_pct)` in `[0, 1]^2`."""
    import numpy as np

    if not uv_tris:
        return 0.0, 0.0
    occ = np.zeros((res, res), dtype=bool)
    u_min = 1.0
    v_min = 1.0
    u_max = 0.0
    v_max = 0.0
    for p0, p1, p2 in uv_tris:
        xs = (p0[0], p1[0], p2[0])
        ys = (p0[1], p1[1], p2[1])
        u0 = max(0.0, min(xs))
        u1 = min(1.0, max(xs))
        v0 = max(0.0, min(ys))
        v1 = min(1.0, max(ys))
        if u1 <= u0 or v1 <= v0:
            continue
        u_min = min(u_min, u0)
        u_max = max(u_max, u1)
        v_min = min(v_min, v0)
        v_max = max(v_max, v1)
        ix0 = max(0, int(u0 * res))
        ix1 = min(res, int(u1 * res) + 1)
        iy0 = max(0, int(v0 * res))
        iy1 = min(res, int(v1 * res) + 1)
        if ix0 >= ix1 or iy0 >= iy1:
            continue
        cx, cy = np.meshgrid((np.arange(ix0, ix1) + 0.5) / res, (np.arange(iy0, iy1) + 0.5) / res, indexing="ij")
        d0 = (p1[0] - p0[0]) * (cy - p0[1]) - (p1[1] - p0[1]) * (cx - p0[0])
        d1 = (p2[0] - p1[0]) * (cy - p1[1]) - (p2[1] - p1[1]) * (cx - p1[0])
        d2 = (p0[0] - p2[0]) * (cy - p2[1]) - (p0[1] - p2[1]) * (cx - p2[0])
        inside = ((d0 >= -1e-6) & (d1 >= -1e-6) & (d2 >= -1e-6)) | ((d0 <= 1e-6) & (d1 <= 1e-6) & (d2 <= 1e-6))
        occ[ix0:ix1, iy0:iy1] |= inside

    bbox_pct = 100.0 * max(0.0, u_max - u_min) * max(0.0, v_max - v_min) if u_max > u_min and v_max > v_min else 0.0
    raster_pct = 100.0 * float(occ.sum()) / float(res * res)
    return round(bbox_pct, 2), round(raster_pct, 2)


def audit_uv_atlas_budget_and_orientation(
    objs,
    *,
    min_coverage_pct: float = 45.0,
    max_hidden_pct: float = 2.0,
) -> dict:
    """Universal Pre-Bake & Baked UV Atlas Budget, Polar-Cap & Signage Handedness Audit (`uv-budget-audit`).

    1. Detects `uv.pack_islands` thin-strip collapse where visible UV bounding coverage `< 45%`
       on baked/`UVMap` image-textured meshes (skips procedural untextured meshes and tiling UVs).
    2. Detects buried/internal hidden faces wasting `> 2%` of atlas UV area.
    3. Detects polar-fan UV singularities on flat horizontal caps (`> 8` radial tris sharing a
       center vertex with `> 0.5` U-jump seam).
    4. Detects inverted `+U/+V` UV handedness (`det(J) < 0`) on signage/plaque/label faces.
    """
    errors: list[str] = []
    warnings: list[str] = []
    per_obj: dict[str, dict] = {}
    if bpy is None:
        return {"errors": errors, "warnings": warnings, "objects": per_obj}

    dg = bpy.context.evaluated_depsgraph_get()
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    seen_data: set[int] = set()

    # Shared atlas groups keyed by Base Color UVMap image pointer (so multi-object vf_asset_set bakes aggregate cleanly!)
    atlas_groups: dict[tuple[int, str], dict] = {}

    signage_kws = (
        "sign", "signage", "fascia", "plaque", "label", "poster", "menu", "dial",
        "decal", "emblem", "logo", "banner", "graphic", "carton", "packaging",
    )
    shared_catalog_kws = (
        "product_label", "deli_pack", "shipping_carton", "scale_dial", "label_atlas",
    )

    for ob in meshes:
        me = ob.data
        ptr = me.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        if str(ob.get("sc_role") or "").strip().lower() in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            uv_default = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active

            # --- Check 3: Polar-fan UV singularities on flat horizontal caps ---
            polar_caps = 0
            if uv_default is not None:
                for v in bm.verts:
                    if len(v.link_faces) <= 8:
                        continue
                    tri_faces = [f for f in v.link_faces if len(f.verts) == 3 and f.normal.length > 0.5]
                    if len(tri_faces) <= 8:
                        continue
                    if not all(abs(f.normal.z) > 0.85 for f in tri_faces):
                        continue
                    u_vals = [float(lp[uv_default].uv.x) for f in tri_faces for lp in f.loops if lp.vert == v]
                    if u_vals and (max(u_vals) - min(u_vals)) > 0.50:
                        polar_caps += 1
            if polar_caps > 0:
                errors.append(
                    f"{ob.name}: {polar_caps} polar-fan UV singularity on flat horizontal cap "
                    f"(>8 radial tris share a center vertex with >0.5 U-jump seam — use planar (X,Y) UVs for flat caps!)"
                )

            # Inspect per-slot materials for UVMap image textures & signage handedness
            slot_uvmap_img: dict[int, tuple[int, str, str]] = {}
            slot_all_uv_imgs: dict[int, list[tuple[int, str, str]]] = {}
            for si, slot in enumerate(ob.material_slots):
                mat = slot.material
                if mat is None or _is_transparent_glass_material(mat):
                    continue
                base_imgs, all_imgs = _material_uvmap_images(mat)
                if base_imgs:
                    slot_uvmap_img[si] = base_imgs[0]
                if all_imgs:
                    slot_all_uv_imgs[si] = all_imgs

            # --- Check 4: Inverted +U/+V UV handedness on signage/plaque/label faces ---
            ob_low = ob.name.lower()
            aset_low = str(ob.get("vf_asset_set") or "").lower()
            is_sign_obj = any(k in ob_low or k in aset_low for k in signage_kws)
            mirrored_faces = 0
            checked_sign_area = 0.0
            mirrored_sign_area = 0.0
            for f in bm.faces:
                if len(f.verts) < 3 or f.normal.length < 0.5:
                    continue
                si = f.material_index
                mat = ob.material_slots[si].material if 0 <= si < len(ob.material_slots) else None
                mat_low = mat.name.lower() if mat is not None else ""
                imgs_here = slot_all_uv_imgs.get(si, [])
                uses_graphic = any(uvn == "GraphicUV" for _, _, uvn in imgs_here)
                is_sign_face = uses_graphic or (imgs_here and (is_sign_obj or any(k in mat_low for k in signage_kws)))
                if not is_sign_face:
                    continue
                f_area = float(f.calc_area())
                if f_area < 0.0005:
                    continue
                uv_name = next((uvn for _, _, uvn in imgs_here if uvn), "")
                f_uv = (bm.loops.layers.uv.get(uv_name) if uv_name else None) or uv_default
                if f_uv is None:
                    continue

                nw = f.normal.normalized()
                if abs(nw.z) < 0.70:
                    up_v = Vector((0.0, 0.0, 1.0)) - nw.z * nw
                    if up_v.length < 1e-6:
                        continue
                    up_v.normalize()
                    right_v = up_v.cross(nw).normalized()
                else:
                    right_v = Vector((1.0, 0.0, 0.0)) - nw.x * nw
                    if right_v.length < 1e-6:
                        right_v = Vector((0.0, 1.0, 0.0)) - nw.y * nw
                    right_v.normalize()
                    up_v = nw.cross(right_v).normalized()

                l0, l1, l2 = f.loops[0], f.loops[1], f.loops[2]
                p0, p1, p2 = l0.vert.co, l1.vert.co, l2.vert.co
                uv0, uv1, uv2 = l0[f_uv].uv, l1[f_uv].uv, l2[f_uv].uv
                r1, u1 = float((p1 - p0).dot(right_v)), float((p1 - p0).dot(up_v))
                r2, u2 = float((p2 - p0).dot(right_v)), float((p2 - p0).dot(up_v))
                du1, dv1 = float(uv1.x - uv0.x), float(uv1.y - uv0.y)
                du2, dv2 = float(uv2.x - uv0.x), float(uv2.y - uv0.y)
                det_w = r1 * u2 - r2 * u1
                det_uv = du1 * dv2 - du2 * dv1
                if abs(det_w) < 1e-8 or abs(det_uv) < 1e-9:
                    continue
                checked_sign_area += f_area
                if (det_w * det_uv) < 0.0:
                    mirrored_faces += 1
                    mirrored_sign_area += f_area

            if mirrored_faces > 0 and checked_sign_area > 0.0 and (mirrored_sign_area / checked_sign_area) > 0.05:
                errors.append(
                    f"{ob.name}: inverted/mirrored +U/+V UV handedness on {mirrored_faces} signage/plaque/label face(s) "
                    f"(det(J) < 0 — text renders backwards!)"
                )

            # --- Check 1 & 2: Collect UV triangles for UVMap image-textured atlas groups ---
            if slot_uvmap_img and uv_default is not None and len(bm.faces) >= 4:
                # Sample enclosed/hidden faces quickly via raycast when mesh is multi-island or >= 12 faces
                bvh_self = BVHTree.FromBMesh(bm, epsilon=0.0) if len(bm.faces) >= 12 else None
                for f in bm.faces:
                    si = f.material_index
                    img_rec = slot_uvmap_img.get(si)
                    if img_rec is None:
                        continue
                    img_ptr, img_name, _ = img_rec
                    if any(k in img_name.lower() for k in shared_catalog_kws) or bool(ob.get("vf_has_products")):
                        continue
                    pts = [(float(lp[uv_default].uv.x), float(lp[uv_default].uv.y)) for lp in f.loops]
                    if len(pts) < 3:
                        continue
                    grp_key = (img_ptr, img_name)
                    grp = atlas_groups.setdefault(
                        grp_key,
                        {
                            "img_name": img_name,
                            "objects": set(),
                            "tris": [],
                            "total_loops": 0,
                            "oob_loops": 0,
                            "total_uv_area": 0.0,
                            "hidden_uv_area": 0.0,
                            "sample_step": 1,
                        },
                    )
                    grp["objects"].add(ob.name)
                    for px, py in pts:
                        grp["total_loops"] += 1
                        if px < -0.05 or py < -0.05 or px > 1.05 or py > 1.05:
                            grp["oob_loops"] += 1
                    face_uv_area = 0.0
                    for k in range(1, len(pts) - 1):
                        p0, p1, p2 = pts[0], pts[k], pts[k + 1]
                        tri_a = 0.5 * abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1]))
                        face_uv_area += tri_a
                        grp["tris"].append((p0, p1, p2))
                    grp["total_uv_area"] += face_uv_area

                    # Hidden internal face check (outward normal immediately hits back of enclosing shell within 1.5 mm)
                    if bvh_self is not None and face_uv_area > 1e-8 and f.normal.length > 0.5:
                        # Stride large meshes so hidden-face raycast remains < 0.5s
                        if len(bm.faces) <= 400 or (f.index % max(1, len(bm.faces) // 400)) == 0:
                            nrm = f.normal.normalized()
                            cen = f.calc_center_median()
                            hit_loc, hit_n, _hi, _dist = bvh_self.ray_cast(cen + nrm * 0.0003, nrm, 0.0018)
                            if hit_loc is not None and hit_n is not None and float(hit_n.dot(nrm)) < -0.85:
                                grp["hidden_uv_area"] += face_uv_area * (max(1, len(bm.faces) // 400) if len(bm.faces) > 400 else 1)

            per_obj[ob.name] = {
                "polar_caps": polar_caps,
                "mirrored_sign_faces": mirrored_faces,
            }
        finally:
            bm.free()

    for (_img_ptr, img_name), grp in atlas_groups.items():
        if not grp["tris"] or grp["total_loops"] == 0:
            continue
        oob_ratio = grp["oob_loops"] / max(1, grp["total_loops"])
        if oob_ratio > 0.15:
            # Tiling texture (UVs intentionally span outside [0, 1]) -> skip atlas packing coverage check
            continue
        bbox_pct, raster_pct = _raster_uv_coverage_pct(grp["tris"], res=128)
        hidden_pct = min(100.0, 100.0 * grp["hidden_uv_area"] / max(1e-9, grp["total_uv_area"]))
        obj_names = sorted(grp["objects"])
        lbl = obj_names[0] if len(obj_names) == 1 else f"{obj_names[0]}(+{len(obj_names)-1} on {img_name})"
        for oname in obj_names:
            per_obj.setdefault(oname, {}).update(
                {
                    "uv_atlas": img_name,
                    "uv_bbox_coverage_pct": bbox_pct,
                    "uv_raster_coverage_pct": raster_pct,
                    "uv_hidden_pct": round(hidden_pct, 2),
                }
            )
        if bbox_pct < float(min_coverage_pct) or raster_pct < float(min_coverage_pct) * 0.40:
            errors.append(
                f"{lbl}: visible UV atlas coverage on '{img_name}' is only {bbox_pct:.1f}% bbox "
                f"({raster_pct:.1f}% raster) < {min_coverage_pct:.0f}% — fix uv.pack_islands thin-strip collapse / repack islands cleanly!"
            )
        if hidden_pct > float(max_hidden_pct):
            warnings.append(
                f"{lbl}: {hidden_pct:.1f}% UV atlas area on '{img_name}' is wasted on buried internal faces (>{max_hidden_pct:.1f}%)"
            )

    return {"errors": errors, "warnings": warnings, "objects": per_obj}


def audit_sibling_class_parity(objs) -> list[dict]:
    """Fast (< 5 s) structured per-object forensic table for sibling sweeps.

    Returns a list of dicts with keys:
      `name, tris, islands, nm_edges, ngons, max_ring_segs, min_z, neg_vol_islands, zero_uv_faces, mixed_glass`.
    """
    rows: list[dict] = []
    if bpy is None:
        return rows
    dg = bpy.context.evaluated_depsgraph_get()
    proto_cache: dict[int, dict] = {}
    mixed_glass_names = {msg.split(":", 1)[0].strip() for msg in audit_glass_material_separation(objs)}

    for ob in (objs or []):
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        me = ob.data
        ptr = me.as_pointer()
        s = ob.scale
        unmod = (len(ob.modifiers) == 0) and (s.x > 0 and s.y > 0 and s.z > 0) and (
            abs(s.x - 1.0) < 1e-4 and abs(s.y - 1.0) < 1e-4 and abs(s.z - 1.0) < 1e-4
        )
        if unmod and ptr in proto_cache:
            base = dict(proto_cache[ptr])
            corners = [ob.matrix_world @ Vector(c) for c in ob.bound_box] if ob.bound_box else []
            base["name"] = ob.name
            base["min_z"] = round(min((float(c.z) for c in corners), default=0.0), 4)
            base["mixed_glass"] = ob.name in mixed_glass_names
            rows.append(base)
            continue

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            tris = sum(max(0, len(f.verts) - 2) for f in bm.faces)
            ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
            nm_edges = sum(1 for e in bm.edges if len(e.link_faces) > 2)
            min_z = round(min((float(v.co.z) for v in bm.verts), default=0.0), 4)

            _, isls = _connected_islands_data(bm)
            neg_vol = 0
            for isl in isls:
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                if len(ifaces) < 4:
                    continue
                if not all(len(e.link_faces) == 2 for f in ifaces for e in f.edges):
                    continue
                ref_p = ifaces[0].verts[0].co
                vol = 0.0
                for cf in ifaces:
                    vs = [v.co - ref_p for v in cf.verts]
                    v0 = vs[0]
                    for i in range(1, len(vs) - 1):
                        vol += float(v0.dot(vs[i].cross(vs[i + 1]))) / 6.0
                if vol < -1e-8:
                    neg_vol += 1

            uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
            zero_uv = 0
            if uv_lay is not None:
                for f in bm.faces:
                    uvs = [lp[uv_lay].uv for lp in f.loops]
                    if len(uvs) < 3:
                        continue
                    ua = 0.0
                    for i in range(1, len(uvs) - 1):
                        ua += 0.5 * abs(
                            (uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y)
                            - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y)
                        )
                    if ua < 1e-9:
                        zero_uv += 1

            dm = _compute_mesh_detail_metrics(bm)
            row = {
                "name": ob.name,
                "tris": int(tris),
                "islands": int(len(isls)),
                "nm_edges": int(nm_edges),
                "ngons": int(ngons),
                "max_ring_segs": int(dm.get("max_ring_segs") or 0),
                "min_z": float(min_z),
                "neg_vol_islands": int(neg_vol),
                "zero_uv_faces": int(zero_uv),
                "mixed_glass": ob.name in mixed_glass_names,
            }
            if unmod:
                proto_cache[ptr] = dict(row)
            rows.append(row)
        finally:
            bm.free()

    return rows


def _discover_export_artifacts(target_path: str, fbx_path: str | None, glb_path: str | None) -> dict:
    """Resolve `.blend`, `.fbx`, `.glb`, and `asset_spec.json` paths from a directory or `.blend` file."""
    abs_t = os.path.abspath(target_path)
    spec: dict = {}
    if os.path.isdir(abs_t):
        asset_dir = abs_t
        spec_p = os.path.join(asset_dir, "asset_spec.json")
        if os.path.isfile(spec_p):
            try:
                with open(spec_p, encoding="utf-8-sig") as fh:
                    spec = json.load(fh)
            except Exception:
                spec = {}
        slug = str(spec.get("slug") or os.path.basename(asset_dir))
        blend_cand = os.path.join(asset_dir, f"{slug}.blend")
        if not os.path.isfile(blend_cand):
            blends = sorted(
                f for f in os.listdir(asset_dir)
                if f.lower().endswith(".blend") and not f.startswith(".")
            )
            blend_cand = os.path.join(asset_dir, blends[0]) if blends else ""
        blend_path = blend_cand if blend_cand and os.path.isfile(blend_cand) else None
    else:
        blend_path = abs_t if abs_t.lower().endswith(".blend") and os.path.isfile(abs_t) else None
        asset_dir = os.path.dirname(abs_t)
        spec_p = os.path.join(asset_dir, "asset_spec.json")
        if os.path.isfile(spec_p):
            try:
                with open(spec_p, encoding="utf-8-sig") as fh:
                    spec = json.load(fh)
            except Exception:
                spec = {}

    if fbx_path is None:
        fbx_cands: list[str] = []
        for sub in ("roblox", "export", ""):
            d = os.path.join(asset_dir, sub) if sub else asset_dir
            if os.path.isdir(d):
                for fn in sorted(os.listdir(d)):
                    if fn.lower().endswith(".fbx") and not fn.lower().endswith("_lod1.fbx"):
                        fbx_cands.append(os.path.join(d, fn))
        fbx_path = fbx_cands[0] if fbx_cands else None

    if glb_path is None:
        slug = str(spec.get("slug") or os.path.basename(asset_dir))
        root_glb = os.path.join(asset_dir, f"{slug}.glb")
        if os.path.isfile(root_glb):
            glb_path = root_glb
        else:
            glb_cands: list[str] = []
            for sub in ("", "roblox", "export"):
                d = os.path.join(asset_dir, sub) if sub else asset_dir
                if os.path.isdir(d):
                    for fn in sorted(os.listdir(d)):
                        if fn.lower().endswith(".glb"):
                            glb_cands.append(os.path.join(d, fn))
            glb_path = glb_cands[0] if glb_cands else None

    return {
        "asset_dir": asset_dir,
        "spec": spec,
        "blend_path": os.path.abspath(blend_path) if blend_path and os.path.isfile(blend_path) else None,
        "fbx_path": os.path.abspath(fbx_path) if fbx_path and os.path.isfile(fbx_path) else None,
        "glb_path": os.path.abspath(glb_path) if glb_path and os.path.isfile(glb_path) else None,
    }


_EXPORT_TEXTURE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".tga", ".exr", ".tif", ".tiff")
_EXPORT_MESH_EXTS = (".blend", ".fbx", ".glb")


def audit_export_file_sizes(
    asset_dir_or_blend: str | os.PathLike[str],
    *,
    fbx_path: str | os.PathLike[str] | None = None,
    glb_path: str | os.PathLike[str] | None = None,
    extra_files: list[str] | tuple[str, ...] | None = None,
) -> dict:
    """Universal zero-byte (`st_size == 0`) export & baked texture corruption guard.

    Verifies every discovered `.blend`, `.fbx`, `.glb`, and baked texture file under the asset's
    export/texture directories (plus any explicit `extra_files`) has `st_size > 0`, emitting hard
    errors for any 0-byte corrupted file caused by an interrupted bake/export or PSU crash.
    """
    target_str = os.fspath(asset_dir_or_blend)
    fbx_str = os.fspath(fbx_path) if fbx_path is not None else None
    glb_str = os.fspath(glb_path) if glb_path is not None else None
    disc = _discover_export_artifacts(target_str, fbx_str, glb_str)
    asset_dir = disc["asset_dir"]

    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add(path_val: str | None, kind_label: str) -> None:
        if not path_val:
            return
        abs_p = os.path.abspath(path_val)
        if not os.path.isfile(abs_p):
            return
        key = os.path.normcase(abs_p)
        if key in seen:
            return
        seen.add(key)
        candidates.append((abs_p, kind_label))

    _add(disc["blend_path"], "blend")
    _add(disc["fbx_path"], "fbx")
    _add(disc["glb_path"], "glb")

    if asset_dir and os.path.isdir(asset_dir):
        tex_dirs: list[str] = []
        for sub in (
            "textures",
            "baked_textures",
            os.path.join("roblox", "textures"),
            os.path.join("export", "textures"),
            os.path.join("variants", "textures"),
        ):
            d = os.path.join(asset_dir, sub)
            if os.path.isdir(d):
                tex_dirs.append(d)
        try:
            for entry in sorted(os.listdir(asset_dir)):
                if entry.lower().startswith("textures_"):
                    d = os.path.join(asset_dir, entry)
                    if os.path.isdir(d):
                        tex_dirs.append(d)
        except OSError:
            pass
        for td in tex_dirs:
            for root, _dirs, files in os.walk(td):
                for fn in sorted(files):
                    if fn.lower().endswith(_EXPORT_TEXTURE_EXTS):
                        _add(os.path.join(root, fn), "baked texture")

        for sub in ("roblox", "export", "lods", "variants"):
            d = os.path.join(asset_dir, sub)
            if not os.path.isdir(d):
                continue
            try:
                for fn in sorted(os.listdir(d)):
                    fp = os.path.join(d, fn)
                    if not os.path.isfile(fp):
                        continue
                    low = fn.lower()
                    if low.endswith(_EXPORT_MESH_EXTS):
                        _add(fp, os.path.splitext(low)[1].lstrip("."))
                    elif low.endswith(_EXPORT_TEXTURE_EXTS):
                        _add(fp, "baked texture")
            except OSError:
                pass

    for ef in extra_files or ():
        if ef:
            low = str(ef).lower()
            lbl = "baked texture" if low.endswith(_EXPORT_TEXTURE_EXTS) else "export"
            _add(str(ef), lbl)

    checked: list[dict] = []
    zero_files: list[str] = []
    errors: list[str] = []
    for abs_p, kind_label in candidates:
        try:
            sz = int(os.stat(abs_p).st_size)
        except OSError as exc:
            errors.append(f"file-size-audit: unable to stat {kind_label} file '{abs_p}': {exc}")
            zero_files.append(abs_p)
            continue
        checked.append({"path": abs_p, "kind": kind_label, "size_bytes": sz})
        if sz <= 0:
            zero_files.append(abs_p)
            rel_label = os.path.relpath(abs_p, asset_dir) if asset_dir else abs_p
            errors.append(
                f"zero-byte (0 B) corrupted {kind_label} file detected (st_size == 0; possible interrupted bake/export or PSU crash): {rel_label}"
            )

    return {
        "pass": len(errors) == 0,
        "checked_count": len(checked),
        "checked_files": checked,
        "zero_byte_files": zero_files,
        "errors": errors,
    }


def _collect_scene_audit_stats(objs, *, require_uv: bool = True, area_scale: float = 1.0) -> dict:
    """Measure `zero_uv_faces`, `neg_vol_islands`, `non_manifold_edges`, `mixed_glass`, and `_src` names."""
    dg = bpy.context.evaluated_depsgraph_get()
    zero_uv = 0
    tiny_zero_uv = 0
    neg_vol = 0
    nm_edges = 0
    uv_missing_objs: list[str] = []
    zero_uv_objs: list[str] = []
    seen_data: set[int] = set()
    sig_3d_area = 1e-4 * max(1.0, float(area_scale))

    for ob in objs:
        if ob is None or ob.type != "MESH" or ob.data is None:
            continue
        ptr = ob.data.as_pointer()
        if ptr in seen_data:
            continue
        seen_data.add(ptr)

        bm = _world_bmesh(ob, dg=dg, evaluated=True)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            nm_edges += sum(1 for e in bm.edges if len(e.link_faces) > 2)

            _, isls = _connected_islands_data(bm)
            for isl in isls:
                ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
                if len(ifaces) < 4:
                    continue
                if not all(len(e.link_faces) == 2 for f in ifaces for e in f.edges):
                    continue
                ref_p = ifaces[0].verts[0].co
                vol = 0.0
                for cf in ifaces:
                    vs = [v.co - ref_p for v in cf.verts]
                    v0 = vs[0]
                    for i in range(1, len(vs) - 1):
                        vol += float(v0.dot(vs[i].cross(vs[i + 1]))) / 6.0
                if vol < -1e-8:
                    neg_vol += 1

            if require_uv and len(bm.faces) >= 4:
                uv_lay = bm.loops.layers.uv.get("UVMap") or bm.loops.layers.uv.active
                if uv_lay is None:
                    uv_missing_objs.append(ob.name)
                else:
                    obj_sig_zero = 0
                    obj_all_zero = 0
                    for f in bm.faces:
                        uvs = [lp[uv_lay].uv for lp in f.loops]
                        if len(uvs) < 3:
                            continue
                        ua = 0.0
                        for i in range(1, len(uvs) - 1):
                            ua += 0.5 * abs(
                                (uvs[i].x - uvs[0].x) * (uvs[i + 1].y - uvs[0].y)
                                - (uvs[i + 1].x - uvs[0].x) * (uvs[i].y - uvs[0].y)
                            )
                        if ua < 1e-12:
                            obj_all_zero += 1
                        # Significant non-sliver 3D face (>= 1 cm^2 in 1:1m space) with collapsed UV area (< 1e-10)
                        if float(f.calc_area()) >= sig_3d_area and ua < 1e-10:
                            obj_sig_zero += 1
                    tiny_zero_uv += obj_all_zero
                    pct_z = 100.0 * obj_all_zero / max(1, len(bm.faces))
                    if obj_sig_zero > 0:
                        zero_uv += obj_sig_zero
                        zero_uv_objs.append(f"{ob.name}({obj_sig_zero})")
                    elif obj_all_zero >= 25 and pct_z > 8.0:
                        zero_uv += obj_all_zero
                        zero_uv_objs.append(f"{ob.name}({obj_all_zero}/{len(bm.faces)})")
        finally:
            bm.free()

    mixed_glass = audit_glass_material_separation(objs)
    multi_materials = audit_single_material_per_object(objs, baked_only=True)
    src_suffixes = sorted(o.name for o in bpy.data.objects if o.name.endswith("_src"))
    return {
        "mesh_count": len(objs),
        "zero_uv_faces": int(zero_uv),
        "tiny_sliver_zero_uv": int(tiny_zero_uv),
        "zero_uv_objs": zero_uv_objs,
        "neg_vol_islands": int(neg_vol),
        "non_manifold_edges": int(nm_edges),
        "uv_missing_objs": uv_missing_objs,
        "mixed_glass": mixed_glass,
        "multi_materials": multi_materials,
        "src_suffixes": src_suffixes,
    }


def _verify_rigged_armatures_roundtrip(label: str, *, require_bay_rig: bool = False) -> tuple[dict, list[str]]:
    """Verify Armature scale=(1,1,1), deform bones, non-empty vertex groups, and t=0->t=1 keyframe delta."""
    errs: list[str] = []
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    info = {"armatures": len(arms), "details": []}
    if require_bay_rig and not arms:
        errs.append(f"{label}: missing Armature for rigged bay door!")
        return info, errs

    sc = bpy.context.scene
    all_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    for arm in arms:
        sc_ok = all(abs(float(x) - 1.0) <= 1e-3 for x in arm.scale)
        if not sc_ok:
            errs.append(f"{label}: Armature {arm.name} has unapplied scale {tuple(round(x, 4) for x in arm.scale)} != (1,1,1)")
        deform_bones = [b.name for b in arm.data.bones if b.use_deform] if arm.data else []
        if not deform_bones:
            errs.append(f"{label}: Armature {arm.name} has 0 deform bones")

        bound_meshes = [
            m for m in all_meshes
            if m.parent == arm or any(md.type == "ARMATURE" and md.object == arm for md in m.modifiers)
        ]
        if not bound_meshes:
            errs.append(f"{label}: Armature {arm.name} has 0 skinned child meshes")
        for bm_ob in bound_meshes:
            non_empty_vgs = 0
            for vg in bm_ob.vertex_groups:
                gi = vg.index
                if any(any(g.group == gi and g.weight > 1e-4 for g in v.groups) for v in bm_ob.data.vertices):
                    non_empty_vgs += 1
            if non_empty_vgs == 0:
                errs.append(f"{label}: skinned mesh {bm_ob.name} has 0 non-empty vertex groups")

        # Measure real pose delta between start & end frames across active action or NLA strips
        ad = getattr(arm, "animation_data", None)
        actions_to_test = []
        seen_acts: set[int] = set()
        if ad is not None:
            if ad.action is not None:
                seen_acts.add(ad.action.as_pointer())
                actions_to_test.append((ad.action, float(ad.action.frame_range[0]), float(ad.action.frame_range[1])))
            for tr in getattr(ad, "nla_tracks", ()):
                for st in getattr(tr, "strips", ()):
                    if st.action is not None and st.action.as_pointer() not in seen_acts:
                        seen_acts.add(st.action.as_pointer())
                        actions_to_test.append((st.action, float(st.frame_start), float(st.frame_end)))
        # Multi-armature FBX imports name each Armature's own takes `<ArmatureName>|<ActionName>`
        # while attaching the alphabetically first take to every Armature's `ad.action`.
        arm_prefix = f"{arm.name}|"
        for act in bpy.data.actions:
            if act.name.startswith(arm_prefix) and act.as_pointer() not in seen_acts:
                seen_acts.add(act.as_pointer())
                actions_to_test.append((act, float(act.frame_range[0]), float(act.frame_range[1])))

        max_delta = 0.0
        if actions_to_test and arm.pose:
            saved_act = ad.action if ad else None
            saved_use_nla = bool(ad.use_nla) if ad else False
            saved_frame = sc.frame_current
            try:
                for act, f0, f1 in actions_to_test:
                    if abs(f1 - f0) < 1e-4:
                        continue
                    ad.use_nla = False
                    ad.action = act
                    if hasattr(act, "slots") and len(act.slots) > 0 and hasattr(ad, "action_slot"):
                        try:
                            ad.action_slot = act.slots[0]
                        except Exception:
                            pass
                    sc.frame_set(int(round(f0)))
                    bpy.context.view_layer.update()
                    mats_0 = {pb.name: pb.matrix.copy() for pb in arm.pose.bones}
                    sc.frame_set(int(round(f1)))
                    bpy.context.view_layer.update()
                    for pb in arm.pose.bones:
                        m0 = mats_0.get(pb.name)
                        if m0 is None:
                            continue
                        d_pos = (pb.matrix.translation - m0.translation).length
                        d_rot = sum(abs(pb.matrix[r][c] - m0[r][c]) for r in range(3) for c in range(3))
                        max_delta = max(max_delta, float(d_pos), float(d_rot) * 0.1)
            finally:
                if ad is not None:
                    ad.action = saved_act
                    ad.use_nla = saved_use_nla
                sc.frame_set(saved_frame)
                bpy.context.view_layer.update()

        if max_delta <= 1e-3:
            errs.append(
                f"{label}: Armature {arm.name} has zero keyframe/pose delta across t=0->t=1 "
                f"(actions={len(actions_to_test)}, max_delta={max_delta:.5f})"
            )

        info["details"].append(
            {
                "name": arm.name,
                "deform_bones": len(deform_bones),
                "bound_meshes": [m.name for m in bound_meshes],
                "actions_checked": len(actions_to_test),
                "max_pose_delta": round(max_delta, 4),
            }
        )
    return info, errs


def _run_post_export_roundtrip_in_blender(
    asset_dir_or_blend: str,
    *,
    fbx_path: str | None = None,
    glb_path: str | None = None,
    ugc_type: str | None = None,
) -> dict:
    """In-Blender execution backend for `audit_post_export_roundtrip`."""
    disc = _discover_export_artifacts(asset_dir_or_blend, fbx_path, glb_path)
    spec = disc["spec"]
    kind = str(spec.get("kind") or "").strip().lower()
    eff_ugc_type = ugc_type or spec.get("ugc_type") or (spec.get("subcategory") if kind == "ugc" else None)
    is_building = (kind in ("building", "arch")) and not eff_ugc_type
    target_len = spec.get("target_length_m")

    errors: list[str] = []
    warnings: list[str] = []
    blend_stats: dict = {}
    fbx_stats: dict = {}
    glb_stats: dict = {}
    has_bay_rig = False

    # 0. Universal zero-byte (`st_size == 0`) export & baked texture corruption guard
    size_audit = audit_export_file_sizes(asset_dir_or_blend, fbx_path=fbx_path, glb_path=glb_path)
    errors.extend(size_audit["errors"])
    zero_set = {os.path.normcase(os.path.abspath(p)) for p in size_audit["zero_byte_files"]}
    checked_set = {os.path.normcase(os.path.abspath(c["path"])) for c in size_audit["checked_files"]}

    # 1. Inspect saved .blend
    if disc["blend_path"]:
        if os.path.normcase(os.path.abspath(disc["blend_path"])) in zero_set:
            blend_stats = {"zero_byte_corrupt": True, "size_bytes": 0}
        else:
            bpy.ops.wm.open_mainfile(filepath=disc["blend_path"])
            sc = bpy.context.scene
            sc_scale = core.get_scene_scale(sc)
            ws_count = len(bpy.data.workspaces)
            is_bldg_effective = is_building or (abs(sc_scale - core.ARCH_SCALE) < 0.05 and not eff_ugc_type)
            if is_bldg_effective:
                if abs(sc_scale - core.ARCH_SCALE) > 0.05:
                    errors.append(f"blend: vf_scene_scale={sc_scale} != {core.ARCH_SCALE} on building/arch .blend")
                if ws_count < 11:
                    errors.append(f"blend: workspace count={ws_count} < 11 Project Americas workspaces")
            elif eff_ugc_type or kind == "ugc":
                if abs(sc_scale - 1.0) > 0.05:
                    errors.append(f"blend: vf_scene_scale={sc_scale} != 1.0 (UGC must never receive 4x ARCH_SCALE!)")

            # Also verify every external texture image referenced by bpy.data.images on disk has st_size > 0
            for im in bpy.data.images:
                if getattr(im, "packed_file", None) is not None or not getattr(im, "filepath", ""):
                    continue
                try:
                    absp = os.path.abspath(bpy.path.abspath(im.filepath))
                except Exception:
                    continue
                norm_p = os.path.normcase(absp)
                if os.path.isfile(absp) and norm_p not in checked_set:
                    checked_set.add(norm_p)
                    try:
                        im_sz = int(os.stat(absp).st_size)
                    except OSError:
                        im_sz = 0
                    size_audit["checked_files"].append({"path": absp, "kind": "blend texture", "size_bytes": im_sz})
                    size_audit["checked_count"] = len(size_audit["checked_files"])
                    if im_sz <= 0:
                        zero_set.add(norm_p)
                        size_audit["zero_byte_files"].append(absp)
                        size_audit["pass"] = False
                        rel_lbl = os.path.relpath(absp, disc["asset_dir"]) if disc["asset_dir"] else absp
                        msg = (
                            f"zero-byte (0 B) corrupted blend texture file detected "
                            f"(st_size == 0; possible interrupted bake/export or PSU crash): {rel_lbl}"
                        )
                        size_audit["errors"].append(msg)
                        errors.append(msg)

            excluded = set()
            for col in bpy.data.collections:
                if col.name.endswith("_ref") or col.name in ("SC_Studio", "PreviewStudio", "QA_Studio") or col.name.startswith("EXPORT_") or col.name.endswith(("_LOD1", "_LOD2", "_LOD3")):
                    excluded.update(col.all_objects)
            blend_meshes = [o for o in sc.objects if o.type == "MESH" and o not in excluded and not o.hide_render]
            blend_stats = _collect_scene_audit_stats(blend_meshes, require_uv=False)
            blend_stats["vf_scene_scale"] = sc_scale
            blend_stats["workspaces"] = ws_count
            if blend_stats["src_suffixes"]:
                errors.append(f"blend: leftover _src object suffix(es): {blend_stats['src_suffixes'][:5]}")
            if blend_stats["neg_vol_islands"] > 0:
                errors.append(f"blend: {blend_stats['neg_vol_islands']} negative-volume inverted island(s)")
            if blend_stats["non_manifold_edges"] > 0:
                errors.append(f"blend: {blend_stats['non_manifold_edges']} non-manifold edge(s)")
            if blend_stats["zero_uv_faces"] > 0:
                errors.append(f"blend: {blend_stats['zero_uv_faces']} collapsed ZERO_UV face(s)")
            for mg in blend_stats["mixed_glass"]:
                errors.append(f"blend glass-separation-audit: {mg}")
            for mm in blend_stats.get("multi_materials") or ():
                errors.append(f"blend single-material-audit: {mm}")
            topo_res = audit_mesh_topology_hygiene(blend_meshes)
            blend_stats["topology_hygiene"] = topo_res.get("per_object", {})
            for te in topo_res.get("errors") or ():
                if is_building:
                    warnings.append(f"blend topology-hygiene-audit: {te}")
                else:
                    errors.append(f"blend topology-hygiene-audit: {te}")
            for tw in topo_res.get("warnings") or ():
                warnings.append(f"blend topology-hygiene-audit: {tw}")

            eff_blend_profile = "roblox-ugc" if (eff_ugc_type or kind == "ugc") else None
            intra_clip_viols = audit_intra_mesh_clipping(blend_meshes, profile=eff_blend_profile)
            blend_stats["intra_mesh_clipping"] = intra_clip_viols
            for ic in intra_clip_viols:
                errors.append(f"blend intra-mesh-clipping-audit: {ic}")

            elong_viols = audit_elongated_wrapped_faces(blend_meshes)
            blend_stats["elongated_faces"] = elong_viols
            for ef in elong_viols:
                errors.append(f"blend elongated-face-audit: {ef}")

            starburst_viols = audit_flat_starburst_fans(blend_meshes)
            blend_stats["starburst_fans"] = starburst_viols
            for sf in starburst_viols:
                errors.append(f"blend starburst-fan-audit: {sf}")

            rim_viols = audit_shell_rim_alignment_and_solidify(blend_meshes)
            blend_stats["shell_rim_alignment"] = rim_viols
            for rv in rim_viols:
                errors.append(f"blend shell-rim-alignment-audit: {rv}")
            cyl_viols = audit_cylinder_twist_and_circularity(blend_meshes)
            blend_stats["cylinder_twist"] = cyl_viols
            for cv in cyl_viols:
                errors.append(f"blend cylinder-twist-audit: {cv}")

            has_bay_rig = any(
                o.type == "ARMATURE"
                and (o.get("vf_bay_door_id") is not None or bool(o.get("vf_bay_door")) or "bay" in o.name.lower())
                for o in sc.objects
            )
    else:
        warnings.append("no .blend file found to audit")

    # Check manifest for expected animated bay doors & studsPerMeter scale
    fbx_spm = 4.0 if is_building else (1.0 / 0.28 if eff_ugc_type else 3.0)
    roblox_dir = os.path.join(disc["asset_dir"], "roblox")
    if os.path.isdir(roblox_dir):
        for fn in os.listdir(roblox_dir):
            if fn.endswith(".manifest.json"):
                try:
                    with open(os.path.join(roblox_dir, fn), encoding="utf-8-sig") as fh:
                        man = json.load(fh)
                    if man.get("bay_doors") or man.get("animated"):
                        has_bay_rig = True
                    if man.get("studsPerMeter"):
                        fbx_spm = float(man["studsPerMeter"])
                except Exception:
                    pass

    # 2. Re-import & audit .fbx
    if disc["fbx_path"]:
        if os.path.normcase(os.path.abspath(disc["fbx_path"])) in zero_set:
            fbx_stats = {"zero_byte_corrupt": True, "size_bytes": 0}
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.context.scene.unit_settings.scale_length = 1.0
            bpy.ops.import_scene.fbx(filepath=disc["fbx_path"])
            fbx_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
            fbx_stats = _collect_scene_audit_stats(fbx_meshes, require_uv=True, area_scale=fbx_spm * fbx_spm)
            if fbx_stats["src_suffixes"]:
                errors.append(f"fbx: leftover _src suffix(es): {fbx_stats['src_suffixes'][:5]}")
            if fbx_stats["uv_missing_objs"]:
                errors.append(f"fbx: missing UVMap on {fbx_stats['uv_missing_objs'][:5]}")
            if fbx_stats["zero_uv_faces"] > 0:
                errors.append(f"fbx: {fbx_stats['zero_uv_faces']} collapsed ZERO_UV face(s)")
            if fbx_stats["neg_vol_islands"] > 0:
                errors.append(f"fbx: {fbx_stats['neg_vol_islands']} negative-volume inverted island(s)")
            if fbx_stats["non_manifold_edges"] > 0:
                errors.append(f"fbx: {fbx_stats['non_manifold_edges']} non-manifold edge(s)")
            for mg in fbx_stats["mixed_glass"]:
                errors.append(f"fbx glass-separation-audit: {mg}")
            for mm in fbx_stats.get("multi_materials") or ():
                errors.append(f"fbx single-material-audit: {mm}")
            rig_info, rig_errs = _verify_rigged_armatures_roundtrip("fbx", require_bay_rig=has_bay_rig)
            fbx_stats["rig"] = rig_info
            errors.extend(rig_errs)
    else:
        warnings.append("no .fbx file found to audit")

    # 3. Re-import & audit .glb (1:1 m scale sanity check + topology + rig round-trip)
    if disc["glb_path"]:
        if os.path.normcase(os.path.abspath(disc["glb_path"])) in zero_set:
            glb_stats = {"zero_byte_corrupt": True, "size_bytes": 0}
        else:
            bpy.ops.wm.read_factory_settings(use_empty=True)
            core.import_glb_meters(disc["glb_path"])
            glb_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
            glb_stats = _collect_scene_audit_stats(glb_meshes, require_uv=True)
            lo, hi = core.world_bbox(glb_meshes)
            dims = hi - lo
            glb_stats["bbox_size_m"] = [round(float(dims.x), 4), round(float(dims.y), 4), round(float(dims.z), 4)]
            max_dim = max(float(dims.x), float(dims.y), float(dims.z))
            if target_len is not None:
                tl = float(target_len)
                if tl > 0.05 and (max_dim < tl * 0.25 or max_dim > tl * 4.0):
                    errors.append(
                        f"glb: 1:1m bbox max_dim={max_dim:.3f}m mismatches target_length_m={tl:.3f}m "
                        f"(possible 10x scale_length=0.1 export regression!)"
                    )
            elif eff_ugc_type and max_dim > 2.5:
                errors.append(f"glb: UGC 1:1m bbox max_dim={max_dim:.3f}m > 2.5m (not in meters!)")

            if glb_stats["src_suffixes"]:
                errors.append(f"glb: leftover _src suffix(es): {glb_stats['src_suffixes'][:5]}")
            if glb_stats["uv_missing_objs"]:
                errors.append(f"glb: missing UVMap on {glb_stats['uv_missing_objs'][:5]}")
            if glb_stats["zero_uv_faces"] > 0:
                errors.append(f"glb: {glb_stats['zero_uv_faces']} collapsed ZERO_UV face(s)")
            if glb_stats["neg_vol_islands"] > 0:
                errors.append(f"glb: {glb_stats['neg_vol_islands']} negative-volume inverted island(s)")
            if glb_stats["non_manifold_edges"] > 0:
                errors.append(f"glb: {glb_stats['non_manifold_edges']} non-manifold edge(s)")
            for mg in glb_stats["mixed_glass"]:
                errors.append(f"glb glass-separation-audit: {mg}")
            for mm in glb_stats.get("multi_materials") or ():
                errors.append(f"glb single-material-audit: {mm}")
            rig_info, rig_errs = _verify_rigged_armatures_roundtrip("glb", require_bay_rig=has_bay_rig)
            glb_stats["rig"] = rig_info
            errors.extend(rig_errs)
    else:
        warnings.append("no .glb file found to audit")

    if not disc["blend_path"] and not disc["fbx_path"] and not disc["glb_path"]:
        errors.append(f"no .blend, .fbx, or .glb artifacts found under {asset_dir_or_blend}")

    return {
        "ok": True,
        "pass": len(errors) == 0,
        "asset_dir": disc["asset_dir"],
        "blend_path": disc["blend_path"],
        "fbx_path": disc["fbx_path"],
        "glb_path": disc["glb_path"],
        "file_size_audit": size_audit,
        "blend": blend_stats,
        "fbx": fbx_stats,
        "glb": glb_stats,
        "errors": errors,
        "warnings": warnings,
    }


def audit_post_export_roundtrip(
    asset_dir_or_blend: str | os.PathLike[str],
    *,
    fbx_path: str | os.PathLike[str] | None = None,
    glb_path: str | os.PathLike[str] | None = None,
    ugc_type: str | None = None,
) -> dict:
    """Post-Export Round-Trip Verification (`vforge verify-export` backend).

    Audits saved `.blend` + re-imported `.fbx` & `.glb` (plus every baked texture file) for
    `st_size > 0` zero-byte corruption, ZERO_UV==0, NEG_VOL==0, non_manifold==0, 0 mixed
    glass+opaque meshes, 0 `_src` suffixes, `vf_scene_scale` + 11 workspaces for buildings,
    rigged bay door Armature/Bone/VertexGroup/Keyframe round-trip, and 1:1m GLB bbox sanity check.
    Runnable both inside Blender and from standalone Python.
    """
    target_str = os.fspath(asset_dir_or_blend)
    fbx_str = os.fspath(fbx_path) if fbx_path is not None else None
    glb_str = os.fspath(glb_path) if glb_path is not None else None

    if bpy is not None:
        return _run_post_export_roundtrip_in_blender(
            target_str, fbx_path=fbx_str, glb_path=glb_str, ugc_type=ugc_type
        )

    # Pure-Python pre-check: catch 0-byte export & texture corruption immediately without crashing Blender
    disc = _discover_export_artifacts(target_str, fbx_str, glb_str)
    size_audit = audit_export_file_sizes(target_str, fbx_path=fbx_str, glb_path=glb_str)
    zero_set = {os.path.normcase(os.path.abspath(p)) for p in size_audit["zero_byte_files"]}
    has_readable_3d = any(
        p and os.path.normcase(os.path.abspath(p)) not in zero_set
        for p in (disc["blend_path"], disc["fbx_path"], disc["glb_path"])
    )
    if not has_readable_3d:
        errs = list(size_audit["errors"])
        if not disc["blend_path"] and not disc["fbx_path"] and not disc["glb_path"]:
            errs.append(f"no .blend, .fbx, or .glb artifacts found under {asset_dir_or_blend}")
        return {
            "ok": True,
            "pass": False,
            "asset_dir": disc["asset_dir"],
            "blend_path": disc["blend_path"],
            "fbx_path": disc["fbx_path"],
            "glb_path": disc["glb_path"],
            "file_size_audit": size_audit,
            "blend": {"zero_byte_corrupt": True, "size_bytes": 0} if disc["blend_path"] and os.path.normcase(os.path.abspath(disc["blend_path"])) in zero_set else {},
            "fbx": {"zero_byte_corrupt": True, "size_bytes": 0} if disc["fbx_path"] and os.path.normcase(os.path.abspath(disc["fbx_path"])) in zero_set else {},
            "glb": {"zero_byte_corrupt": True, "size_bytes": 0} if disc["glb_path"] and os.path.normcase(os.path.abspath(disc["glb_path"])) in zero_set else {},
            "errors": errs,
            "warnings": [],
        }

    # Standalone Python execution: delegate safely into Blender via `safe_bake_runner.py`
    import subprocess
    import tempfile

    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from velum_forge import bake_guard, doctor

    blender_exe = doctor.find_blender_exe()
    if not blender_exe:
        return {
            "ok": False,
            "pass": False,
            "file_size_audit": size_audit,
            "errors": list(size_audit["errors"]) + ["Blender executable not found for post-export roundtrip verification"],
            "warnings": [],
        }

    fd, tmp_json = tempfile.mkstemp(prefix="vf_verify_export_", suffix=".json")
    os.close(fd)
    try:
        extra = ["--verify-export", target_str, "--out-json", tmp_json]
        if fbx_str:
            extra.extend(["--fbx", fbx_str])
        if glb_str:
            extra.extend(["--glb", glb_str])
        if ugc_type:
            extra.extend(["--ugc-type", str(ugc_type)])
        cmd = bake_guard.build_safe_blender_bake_cmd(blender_exe, os.path.abspath(__file__), extra_script_args=extra)
        env = bake_guard.build_safe_cycles_env(cooldown=0.0)
        cp = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            creationflags=bake_guard.windows_creationflags(),
        )
        if os.path.isfile(tmp_json) and os.path.getsize(tmp_json) > 0:
            with open(tmp_json, encoding="utf-8") as fh:
                return json.load(fh)
        return {
            "ok": False,
            "pass": False,
            "errors": [f"Blender verify-export exited {cp.returncode} without JSON output: {(cp.stderr or cp.stdout)[-400:]}"],
            "warnings": [],
        }
    finally:
        if os.path.isfile(tmp_json):
            try:
                os.remove(tmp_json)
            except OSError:
                pass


def audit_monolithic_welding(
    objs,
    *,
    max_bvh_overlaps: int = 0,
    allow_multi_island_glass: bool = True,
    max_sliver_tris: int = 0,
    min_tri_angle_deg: float = 5.0,
    min_edge_len_m: float = 0.00035,
    max_frame_tri_ratio: float = 0.35,
) -> list[str]:
    """HARD QA ERROR gate rejecting unwelded stacked boxes, overlapping internal faces,
    open boundary tears, ngons, AND sloppy Boolean-triangulated corner artifacts (sliver
    triangles `< 5 deg`, clustered micro-edges `< 1.5 mm`, or `> 35%` Boolean-shredded tris
    on orthogonal/mitered frames, portal hoods, storefronts, thresholds, canopies, and doors).
    """
    from mathutils.bvhtree import BVHTree

    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    violations: list[str] = []
    target_tokens = (
        "portalhood", "portal_hood", "portal_frame", "storefront", "threshold",
        "vestibule", "door_frame", "doorframe", "door_l", "door_r", "window_frame",
        "skylight", "wall_vent", "louver_vent", "canopy", "mullion",
        # Universal hard-surface structural housings/shells across ALL genres (weapons, vehicles, CAD, props, UGC)
        "receiver", "upperreceiver", "lowerreceiver", "handguard", "stockadapter",
        "stock_adapter", "buffertube", "buffer_tube", "optic_", "buis_", "foregrip",
        "pistolgrip", "pistol_grip", "suppressor", "flashhider", "flash_hider",
        "chassis", "housing", "enclosure",
    )
    target_roles = {
        "portal_frame", "portal_hood", "storefront", "threshold", "canopy",
        "door_frame", "window", "curtain_wall", "skylight", "wall_vent", "louver_vent",
        "weapon_core", "weapon_attachment",
    }
    multi_island_exempt_tokens = (
        "bolts", "pins", "takedownpins", "fastener", "screws", "rivets",
        "handguard",  # Handguards with flush-mounted collar bolts may declare vf_max_islands or vf_allow_multi_island
    )

    for ob in meshes:
        low = ob.name.lower()
        sc_role = str(ob.get("sc_role") or "").strip().lower()
        if sc_role in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue
        if allow_multi_island_glass and ("_glass" in low or low.endswith("glass")):
            continue
        # Skip animated sectional bay door multi-panel skinned meshes & explicit multi-island fastener/axle sets
        if (
            ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_bay_door"))
            or bool(ob.get("vf_allow_multi_island"))
            or bool(ob.get("vf_through_axle"))
        ):
            continue

        role = _arch_role(ob)
        is_explicit_monolithic = bool(ob.get("vf_monolithic_frame")) or bool(ob.get("vf_monolithic_shell"))
        is_ugc_handle = bool(ob.get("vf_ugc_type")) or str(ob.get("vf_asset_set") or "").strip().lower() == "ugc_handle"
        eff_target_tokens = (
            tuple(t for t in target_tokens if t not in ("housing", "canopy", "chassis", "enclosure"))
            if (is_ugc_handle and not is_explicit_monolithic and not role)
            else target_tokens
        )
        is_target = (
            is_explicit_monolithic
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_door_frame"))
            or str(ob.get("vf_door_role") or "").strip().lower() in ("frame", "leaf")
            or role in target_roles
            or any(tok in low for tok in eff_target_tokens)
        )
        if not is_target:
            continue
        if not is_explicit_monolithic and any(ex in low for ex in multi_island_exempt_tokens):
            continue
        max_allowed_islands = max(1, int(ob.get("vf_max_islands", 1)))

        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        if len(bm.faces) == 0:
            bm.free()
            continue

        # 1. Connected loose island count
        visited: set[int] = set()
        islands = 0
        for v in bm.verts:
            if v.index in visited:
                continue
            islands += 1
            stack = [v]
            visited.add(v.index)
            while stack:
                cur = stack.pop()
                for e in cur.link_edges:
                    ov = e.other_vert(cur)
                    if ov.index not in visited:
                        visited.add(ov.index)
                        stack.append(ov)

        # 2. Manifold / boundary / ngon / signed volume checks
        nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
        bd = sum(1 for e in bm.edges if e.is_boundary)
        ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        vol = float(bm.calc_volume(signed=True))

        # 3. Intra-object non-adjacent BVH overlap check (catches intersecting stacked boxes & internal faces!)
        bvh = BVHTree.FromBMesh(bm)
        bvh_seen: set[tuple[int, int]] = set()
        for i, j in bvh.overlap(bvh):
            if i >= j:
                continue
            pair = (i, j)
            if pair in bvh_seen:
                continue
            fa, fb = bm.faces[i], bm.faces[j]
            va = {v.index for v in fa.verts}
            if any(v.index in va for v in fb.verts):
                continue
            bvh_seen.add(pair)
        bvh_hits = len(bvh_seen)

        # 4. Clean-Topology Gate: catches sloppy Boolean-mashed corners (non-coplanar 3D sliver shards,
        #    clustered micro-edges < 0.35 mm, and >35% Boolean-shredded triangulation) while allowing
        #    clean native `BEVEL(MITER_ARC)` coplanar flat-face fan triangulation AND rigid hard-surface
        #    clean flat-face transition triangles (`min_angle >= 15 deg`, `aspect <= 8.0`)!
        is_rigid = not _is_organic_or_deforming_surface(ob)
        n_faces = len(bm.faces)
        n_tris = 0
        non_bevel_tris = 0
        sliver_tris = 0
        worst_ang = 180.0
        for f in bm.faces:
            if len(f.verts) == 3:
                n_tris += 1
                f_min_ang, _f_max_ang, f_aspect, f_adj_dihs, _f_area = _tri_metrics_bm(f)
                is_clean_planar = classify_planar_transition_tri(
                    f_min_ang, f_aspect, f_adj_dihs, is_rigid_hard_surface=is_rigid
                )
                # Check whether this triangle is a flat/smooth bevel-corner fan (shares a >= 2mm edge with
                # a near-coplanar neighbor quad/tri < 8 deg) vs an arbitrary Boolean-shredded triangle!
                coplanar_fan = is_clean_planar
                has_bevel_quad_nbr = is_clean_planar
                if not is_clean_planar and f.normal.length > 1e-6:
                    for fe in f.edges:
                        if fe.calc_length() < 0.002:
                            continue
                        for nf in fe.link_faces:
                            if nf is not f and nf.normal.length > 1e-6:
                                dih = math.degrees(f.normal.angle(nf.normal))
                                if dih < 8.0:
                                    coplanar_fan = True
                                    if len(nf.verts) == 4:
                                        has_bevel_quad_nbr = True
                if not has_bevel_quad_nbr:
                    non_bevel_tris += 1
                if f_min_ang < float(min_tri_angle_deg) and not coplanar_fan:
                    sliver_tris += 1
                    if f_min_ang < worst_ang:
                        worst_ang = f_min_ang

        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        max_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
        eff_min_edge_len = (
            float(min_edge_len_m)
            if max_dim >= 0.50
            else max(0.00005, float(min_edge_len_m) * (max_dim / 0.50))
        )
        tiny_edges = sum(1 for e in bm.edges if e.calc_length() < eff_min_edge_len)
        bm.free()

        tri_ratio = non_bevel_tris / max(n_faces, 1)

        issues = []
        if islands > max_allowed_islands:
            issues.append(
                f"{islands} loose unwelded islands (expected <= {max_allowed_islands} monolithic solid)"
            )
        if bvh_hits > int(max_bvh_overlaps):
            issues.append(f"{bvh_hits} non-adjacent BVH self-intersections (stacked/overlapping boxes or internal faces)")
        if nm > 0 or bd > 0:
            issues.append(f"non_manifold_edges={nm}, boundary_edges={bd} (expected watertight 0/0)")
        if ngons > 0:
            issues.append(f"{ngons} ngons (>4 verts)")
        if vol <= 0.0:
            issues.append(f"non-positive signed_volume={vol:.5f} (inverted normals)")
        if sliver_tris > int(max_sliver_tris):
            issues.append(
                f"{sliver_tris} Boolean sliver triangles (min_angle={worst_ang:.1f} deg < {min_tri_angle_deg:.1f} deg — misaligned miter/Boolean corner artifact!)"
            )
        if tiny_edges > 0:
            issues.append(
                f"{tiny_edges} clustered micro-edges (< {eff_min_edge_len * 1000.0:.2f} mm on {max_dim:.2f} m shell — Boolean corner vertex cluster!)"
            )
        if n_tris >= 12 and tri_ratio > float(max_frame_tri_ratio):
            issues.append(
                f"Boolean-shredded frame ({n_tris}/{n_faces} = {tri_ratio * 100:.0f}% tris > {max_frame_tri_ratio * 100:.0f}% — use pure-quad mitered sweeps / _emit_cell_grid_bmesh instead of Boolean-mashing boxes!)"
            )
        if issues:
            violations.append(
                f"MONOLITHIC WELD FAILURE on '{ob.name}': " + "; ".join(issues)
                + " — build with pure-quad shared-vertex shells / vflib.quadflow.weld_mesh_islands_manifold / vflib.arch._emit_cell_grid_bmesh."
            )

    return violations


def audit_assembly_seam_gaps(
    objs,
    *,
    min_gap_m: float = 0.00008,
    max_gap_m: float = 0.015,
    ignore_pairs: set[tuple[str, str]] | None = None,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate rejecting unintended hairline / air gaps (`0.08 mm .. 15 mm`)
    between adjacent static parts across ALL Velum Forge categories (buildings, vehicles, boats,
    props, UGC, and in-place retextures).

    Exact `0.0000 mm` snapped vertex/edge/face contact (`d_min <= 0.08 mm`) AND slight flush pocket
    tuck (`d_min == 0.0`) PASS cleanly. Articulated/moving parts (`vf_movable`, `vf_door_leaf`,
    `vf_bay_door`, `vf_wheel`) are automatically exempted so functional clearances stay intact.
    """
    from mathutils.bvhtree import BVHTree

    def _is_articulated(ob) -> bool:
        low = ob.name.lower()
        return (
            bool(ob.get("vf_movable"))
            or bool(ob.get("vf_door_leaf"))
            or bool(ob.get("vf_bay_door"))
            or ob.get("vf_bay_door_id") is not None
            or bool(ob.get("vf_wheel"))
            or str(ob.get("vf_door_role") or "").strip().lower() == "leaf"
            or "door_l" in low
            or "door_r" in low
        )

    meshes = sorted(
        [
            o for o in (objs or [])
            if o is not None and o.type == "MESH" and o.data is not None
            and len(o.data.polygons) > 0 and not _is_articulated(o)
        ],
        key=lambda o: o.name,
    )
    if len(meshes) < 2:
        # Also audit multi-island single-mesh assemblies (e.g. unified Roblox UGC Handles) for
        # floating disconnected sub-part islands sitting 0.25 mm .. max_gap_m away from the main body!
        if len(meshes) == 1 and not _is_exempt_organic_nature_or_cloth(meshes[0]) and not bool(meshes[0].get("vf_allow_floating_islands")):
            o0 = meshes[0]
            bm0 = _world_bmesh(o0, evaluated=False)
            try:
                _vi0, isls0 = _connected_islands_data(bm0)
                if len(isls0) >= 2:
                    bvhs0 = [_bvh_from_island(bm0, it["faces"]) for it in isls0]
                    vols0 = [_island_seating_metrics(bm0, it)["vol"] for it in isls0]
                    prim0 = max(range(len(isls0)), key=lambda idx: vols0[idx])
                    float_viols: list[str] = []
                    for s_idx, s_isl in enumerate(isls0):
                        if s_idx == prim0 or bvhs0[s_idx] is None:
                            continue
                        # Check if s_idx overlaps ANY other island
                        overlaps_any = any(
                            j != s_idx and bvhs0[j] is not None and bool(bvhs0[s_idx].overlap(bvhs0[j]))
                            for j in range(len(isls0))
                        )
                        if overlaps_any:
                            continue
                        d_min_isl = float("inf")
                        for j, obvh in enumerate(bvhs0):
                            if j == s_idx or obvh is None:
                                continue
                            for vi in s_isl["verts"]:
                                _l, _n, _fi, d = obvh.find_nearest(bm0.verts[vi].co, float(max_gap_m) + 0.002)
                                if d is not None and d < d_min_isl:
                                    d_min_isl = float(d)
                        if max(float(min_gap_m), 0.00025) < d_min_isl <= float(max_gap_m):
                            float_viols.append(
                                f"SEAM GAP / FLOATING SUB-PART on '{o0.name}' (island {s_idx}): "
                                f"disconnected sub-part hovers {d_min_isl * 1000.0:.2f} mm off assembly "
                                f"(limit <= 0.25 mm) — seat flush via vflib.quadflow.seat_subpart_on_host_bmesh or weld!"
                            )
                    return float_viols
            finally:
                bm0.free()
        return []

    bpy.context.view_layer.update()
    data_map: dict[str, tuple[BVHTree, list[Vector], list[tuple[list[Vector], Vector]], Vector, Vector]] = {}
    for o in meshes:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
        bm.normal_update()
        bvh = BVHTree.FromBMesh(bm)
        pts = [v.co.copy() for v in bm.verts] + [f.calc_center_median().copy() for f in bm.faces]
        # Store planar faces for wedge-gap sampling on corner-touching pairs
        face_samples = [
            ([v.co.copy() for v in f.verts], f.normal.copy())
            for f in bm.faces
            if f.normal.length > 0.5 and f.calc_area() >= 1e-7
        ]
        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        mn = Vector((min(xs), min(ys), min(zs)))
        mx = Vector((max(xs), max(ys), max(zs)))
        data_map[o.name] = (bvh, pts, face_samples, mn, mx)
        bm.free()

    def _detect_wedge_gap(
        faces_src: list[tuple[list[Vector], Vector]],
        bvh_dst: BVHTree,
        mn_dst: Vector,
        mx_dst: Vector,
        mgap: float,
    ) -> float:
        """Detect flared/wedge air gaps on corner-touching pairs: a single facing seam face
        that touches `dst` at one end (`d <= 0.15 mm`) while gaping `0.5 mm .. max_gap_m`
        directly opposite a facing surface of `dst` (`n_hit . f_normal < -0.75`) at another end."""
        wedge_floor = max(float(min_gap_m), 0.0005)
        touch_eps = 0.00015
        worst_wedge = 0.0
        stride_f = max(1, len(faces_src) // 4000)
        for fverts, fnrm in faces_src[::stride_f]:
            # Quick AABB proximity filter for this face
            if (
                max(p.x for p in fverts) < mn_dst.x - mgap or min(p.x for p in fverts) > mx_dst.x + mgap
                or max(p.y for p in fverts) < mn_dst.y - mgap or min(p.y for p in fverts) > mx_dst.y + mgap
                or max(p.z for p in fverts) < mn_dst.z - mgap or min(p.z for p in fverts) > mx_dst.z + mgap
            ):
                continue
            touch_locs: list[Vector] = []
            gap_candidates: list[Vector] = []
            for p in fverts:
                loc_n, _n_n, _i_n, d = bvh_dst.find_nearest(p, mgap + 0.002)
                if d is None or loc_n is None:
                    continue
                if d <= touch_eps:
                    touch_locs.append(loc_n)
                elif wedge_floor < d <= mgap:
                    gap_candidates.append(p)
            if not (touch_locs and gap_candidates):
                continue
            for p in gap_candidates:
                loc, n_hit, _, d_ray = bvh_dst.ray_cast(p + fnrm * 1e-4, fnrm, mgap)
                if loc is not None and n_hit is not None and d_ray is not None:
                    # True flared wedge gap: facing surface nearly anti-parallel (<= ~20 deg wedge)
                    # AND touch contact lies on the SAME continuous target plane (excludes stepped pockets/recesses!)
                    if wedge_floor < d_ray <= mgap and float(n_hit.dot(fnrm)) < -0.94:
                        if any(abs(float((loc - tl).dot(n_hit))) <= 0.0005 for tl in touch_locs):
                            if d_ray > worst_wedge:
                                worst_wedge = float(d_ray)
        return worst_wedge

    ign = ignore_pairs or set()
    violations: list[str] = []
    for i in range(len(meshes)):
        for j in range(i + 1, len(meshes)):
            na, nb = meshes[i].name, meshes[j].name
            if (na, nb) in ign or (nb, na) in ign:
                continue
            # Skip parent/child glass-on-door pairs already handled above
            bvh_a, pts_a, faces_a, mn_a, mx_a = data_map[na]
            bvh_b, pts_b, faces_b, mn_b, mx_b = data_map[nb]

            # Quick AABB proximity reject (> max_gap_m apart on any axis)
            axis_gaps = [
                max(0.0, mn_a[k] - mx_b[k], mn_b[k] - mx_a[k])
                for k in range(3)
            ]
            if max(axis_gaps) > float(max_gap_m):
                continue

            # Scale-aware lateral overlap (`min(10 mm, 35% of min_span)`) on at least 2 axes
            # so thin rails/struts/guards/UGC clasps (<10 mm) are checked while unrelated corner-near objects stay clean
            qualifying_ov = 0
            for k in range(3):
                ov_k = min(mx_a[k], mx_b[k]) - max(mn_a[k], mn_b[k])
                min_span_k = min(mx_a[k] - mn_a[k], mx_b[k] - mn_b[k])
                req_ov_k = max(0.0005, min(0.010, 0.35 * min_span_k))
                if ov_k >= req_ov_k:
                    qualifying_ov += 1
            if qualifying_ov < 2:
                continue

            # If meshes already touch / overlap: still sample corner-touching pairs for flared wedge gaps!
            if bvh_a.overlap(bvh_b):
                w_gap = max(
                    _detect_wedge_gap(faces_a, bvh_b, mn_b, mx_b, float(max_gap_m)),
                    _detect_wedge_gap(faces_b, bvh_a, mn_a, mx_a, float(max_gap_m)),
                )
                if w_gap > max(float(min_gap_m), 0.0005):
                    violations.append(
                        f"WEDGE SEAM GAP FAILURE: '{na}' <-> '{nb}' touch at one corner/edge but flare open into an "
                        f"unintended {w_gap * 1000.0:.2f} mm wedge air gap along the mating seam — snap ALL mating "
                        f"vertices/edges flush to 0.000 mm via vflib.quadflow.snap_boundary_vertices_to_mesh_surface!"
                    )
                continue

            # Measure exact minimum surface-to-surface gap distance between A and B
            d_min = float("inf")
            for p in pts_a:
                if (
                    mn_b.x - max_gap_m <= p.x <= mx_b.x + max_gap_m
                    and mn_b.y - max_gap_m <= p.y <= mx_b.y + max_gap_m
                    and mn_b.z - max_gap_m <= p.z <= mx_b.z + max_gap_m
                ):
                    _, _, _, d = bvh_b.find_nearest(p, float(max_gap_m) + 0.002)
                    if d is not None and d < d_min:
                        d_min = d
            for p in pts_b:
                if (
                    mn_a.x - max_gap_m <= p.x <= mx_a.x + max_gap_m
                    and mn_a.y - max_gap_m <= p.y <= mx_a.y + max_gap_m
                    and mn_a.z - max_gap_m <= p.z <= mx_a.z + max_gap_m
                ):
                    _, _, _, d = bvh_a.find_nearest(p, float(max_gap_m) + 0.002)
                    if d is not None and d < d_min:
                        d_min = d

            if float(min_gap_m) < d_min <= float(max_gap_m):
                violations.append(
                    f"SEAM GAP FAILURE: '{na}' <-> '{nb}' separated by unintended {d_min * 1000.0:.2f} mm air gap "
                    f"(snap mating vertices/edges to EXACT 0.000 mm contact via vflib.arch.snap_boundary_vertices_to_mesh_surface "
                    f"or tuck <= 4 mm cleanly into the mating surface — ZERO hairline/sky gaps!)."
                )
    return violations


def audit_pairwise_inter_object_clipping(
    objs,
    *,
    max_penetration_m: float = 0.008,
    ignore_pairs: set[tuple[str, str]] | None = None,
) -> list[str]:
    """HARD QA ERROR gate catching GROSS volumetric inter-object clipping (`penetration > max_penetration_m`,
    default `8 mm`) using true 3D point-in-solid ray-parity + surface-distance measurement.

    REWARDS exact `0.000 mm` snapped coplanar contact (`penetration == 0.0`) AND permits minor `<= 8 mm`
    flush structural tuck when curved/non-coplanar parts cannot snap vertex-for-vertex, while hard-failing
    gross structural clipping (e.g., a frame poking `100 mm` through a hood or a seat poking through a floor).
    """
    from mathutils.bvhtree import BVHTree

    meshes = sorted(
        [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0],
        key=lambda o: o.name,
    )
    if len(meshes) < 2:
        return []

    bpy.context.view_layer.update()
    ray_dirs = (
        Vector((0.9132, 0.3114, 0.2627)).normalized(),
        Vector((-0.4271, 0.8593, 0.2814)).normalized(),
        Vector((0.2319, -0.3712, 0.8991)).normalized(),
    )

    def _is_strictly_inside(pt: Vector, bvh_target: BVHTree) -> bool:
        inside_votes = 0
        for rd in ray_dirs:
            hits = 0
            cur = pt.copy()
            for _ in range(32):
                loc, nrm, idx, dist = bvh_target.ray_cast(cur, rd)
                if loc is None:
                    break
                hits += 1
                cur = loc + rd * 1e-4
            if (hits % 2) == 1:
                inside_votes += 1
        return inside_votes >= 2

    data_map: dict[str, tuple[BVHTree, list[Vector], Vector, Vector]] = {}
    for o in meshes:
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bmesh.ops.transform(bm, matrix=o.matrix_world, verts=bm.verts)
        bvh = BVHTree.FromBMesh(bm)
        # Sample vertices, edge midpoints, and face centers for accurate volumetric penetration detection
        pts = [v.co.copy() for v in bm.verts]
        pts.extend(0.5 * (e.verts[0].co + e.verts[1].co) for e in bm.edges)
        pts.extend(f.calc_center_median().copy() for f in bm.faces)
        xs = [v.co.x for v in bm.verts]
        ys = [v.co.y for v in bm.verts]
        zs = [v.co.z for v in bm.verts]
        data_map[o.name] = (bvh, pts, Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))
        bm.free()

    ign = ignore_pairs or set()
    violations: list[str] = []
    eps_surf = 0.0004  # 0.4 mm surface tolerance so exact 0.0000 mm snapped contact has 0 penetration!

    for i in range(len(meshes)):
        for j in range(i + 1, len(meshes)):
            na, nb = meshes[i].name, meshes[j].name
            if (na, nb) in ign or (nb, na) in ign:
                continue
            bvh_a, pts_a, mn_a, mx_a = data_map[na]
            bvh_b, pts_b, mn_b, mx_b = data_map[nb]
            if (
                mx_a.x <= mn_b.x or mx_b.x <= mn_a.x
                or mx_a.y <= mn_b.y or mx_b.y <= mn_a.y
                or mx_a.z <= mn_b.z or mx_b.z <= mn_a.z
            ):
                continue
            if not bvh_a.overlap(bvh_b):
                continue

            thick_a = min(mx_a.x - mn_a.x, mx_a.y - mn_a.y, mx_a.z - mn_a.z)
            thick_b = min(mx_b.x - mn_b.x, mx_b.y - mn_b.y, mx_b.z - mn_b.z)
            min_obj_thickness = max(0.0, min(thick_a, thick_b))
            eff_max_pen = min(float(max_penetration_m), max(0.0018, 0.15 * min_obj_thickness))

            max_pen = 0.0
            deep_pts = 0
            for src_pts, dst_bvh, dst_mn, dst_mx in ((pts_a, bvh_b, mn_b, mx_b), (pts_b, bvh_a, mn_a, mx_a)):
                stride = max(1, len(src_pts) // 8000)
                for p in src_pts[::stride]:
                    if not (
                        dst_mn.x + eps_surf < p.x < dst_mx.x - eps_surf
                        and dst_mn.y + eps_surf < p.y < dst_mx.y - eps_surf
                        and dst_mn.z + eps_surf < p.z < dst_mx.z - eps_surf
                    ):
                        continue
                    _, _, _, d_surf = dst_bvh.find_nearest(p)
                    if d_surf is None or d_surf <= eff_max_pen:
                        continue
                    if _is_strictly_inside(p, dst_bvh):
                        deep_pts += 1
                        if d_surf > max_pen:
                            max_pen = d_surf
                        if deep_pts >= 32 and max_pen > eff_max_pen * 1.5:
                            break

            if deep_pts > 0 and max_pen > eff_max_pen:
                violations.append(
                    f"INTER-OBJECT CLIPPING: '{na}' <-> '{nb}' deep volumetric clipping "
                    f"(max_penetration={max_pen * 1000.0:.1f} mm > {eff_max_pen * 1000.0:.1f} mm at {deep_pts} interior sample(s) — "
                    f"snap mating vertices/edges cleanly at 0.000 mm or limit structural tuck <= {eff_max_pen * 1000.0:.1f} mm!)."
                )
    return violations


def audit_datum_planarity_and_coplanar_seams(
    objs,
    *,
    max_datum_drift_m: float = 0.00015,
    max_checked_warp_m: float = 0.015,
    min_face_area_m2: float = 1e-4,
    max_quad_twist_m: float = 0.00008,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching unintentionally sloped / warped flat resting planes
    and twisted bottom datum quads (e.g., when unconstrained 3D vertex snapping grabs a bottom cap
    face and lifts a flat floor/threshold underside by `0.5 mm` into a sloped ramp!).

    Checks every non-organic static mesh:
      1. Bottom resting faces (`n.z < -0.9985`, touching `z_min + 2 mm`, `area >= 1 cm^2`) MUST be
         dead-flat horizontal (`z_span <= 0.15 mm`) and planar (`quad_twist <= 0.08 mm`) — NEVER sloped!
      2. On architectural/monolithic parts (`vf_arch_role` or `vf_monolithic_frame`), ALL nearly
         horizontal datum faces (`|n.z| > 0.9985`, `< 3.1 deg` off horizontal, `area >= 1 cm^2`)
         MUST NOT carry unintended `0.15–15 mm` warp/drift.
    Intentional ramps/roofs (`tilt > 3.1 deg`), curved cylinders/handles (`<= 32 segs`), bevels,
    and organic/terrain/botanical geometry are cleanly exempted (zero false positives).
    """
    _ORGANIC_HINTS = (
        "leaf", "leaves", "foliage", "canopy", "bark", "trunk", "branch", "palm", "frond",
        "bush", "hedge", "shrub", "flower", "vine", "grass", "moss", "terrain", "rock",
        "boulder", "stone_mesh", "fish", "fin", "creature", "cloth", "fabric", "awning_fabric",
    )

    meshes = sorted(
        [
            o for o in (objs or [])
            if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        ],
        key=lambda o: o.name,
    )
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    min_drift = float(max_datum_drift_m)
    max_warp = float(max_checked_warp_m)
    min_area = float(min_face_area_m2)
    max_twist = float(max_quad_twist_m)

    for ob in meshes:
        low = ob.name.lower()
        if (
            bool(ob.get("vf_organic"))
            or bool(ob.get("vf_botanic"))
            or bool(ob.get("vf_foliage"))
            or bool(ob.get("vf_terrain"))
            or bool(ob.get("vf_cloth"))
            or any(h in low for h in _ORGANIC_HINTS)
        ):
            continue

        is_arch_solid = bool(ob.get("vf_arch_role")) or bool(ob.get("vf_monolithic_frame"))
        if _is_organic_or_deforming_surface(ob) and not is_arch_solid:
            continue
        mw = ob.matrix_world
        rot3 = mw.to_3x3()
        wverts = [mw @ v.co for v in ob.data.vertices]
        if not wverts:
            continue
        xs = [v.x for v in wverts]
        ys = [v.y for v in wverts]
        zs = [v.z for v in wverts]
        z_min = min(zs)
        obj_max_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - z_min, 1e-4)
        eff_min_area = min(min_area, max(1e-6, (obj_max_dim * obj_max_dim) * 0.0002))

        # Build fast edge-neighbor normal lookup for smooth curved cylinder/cone exemption
        # so tapered horizontal barrels/tubes/hoods never false-fail universal non-bottom datum checks!
        bm_d = _world_bmesh(ob, evaluated=False)
        sloped_bot = 0
        max_bot_dz = 0.0
        twisted_bot = 0
        max_bot_twist = 0.0
        sloped_horiz = 0
        max_horiz_dz = 0.0
        twisted_horiz = 0
        max_horiz_twist = 0.0

        try:
            for f in bm_d.faces:
                if f.calc_area() < eff_min_area:
                    continue
                n_w = f.normal
                if n_w.length < 1e-8:
                    continue
                n_w = n_w.normalized()
                abs_nz = abs(float(n_w.z))
                if abs_nz <= 0.9985:
                    continue

                pverts = [v.co for v in f.verts]
                z_lo = min(v.z for v in pverts)
                z_hi = max(v.z for v in pverts)
                z_span = z_hi - z_lo
                is_resting_bot = (n_w.z < -0.9985) and (z_lo <= z_min + 0.002)
                twist = 0.0
                if len(pverts) >= 4:
                    ctr = f.calc_center_median()
                    twist = max(abs(float((v - ctr).dot(n_w))) for v in pverts)

                is_smooth_curved_strip = False
                if not is_arch_solid and f.smooth and twist <= max_twist:
                    for e in f.edges:
                        if len(e.link_faces) == 2 and e.smooth:
                            nf = e.link_faces[0] if e.link_faces[1] is f else e.link_faces[1]
                            if nf.smooth and (0.08 < _edge_dihedral_deg(e) < 28.0):
                                is_smooth_curved_strip = True
                                break

                if is_resting_bot:
                    if min_drift < z_span <= max_warp and not is_smooth_curved_strip:
                        sloped_bot += 1
                        if z_span > max_bot_dz:
                            max_bot_dz = z_span
                    if twist > max_twist:
                        twisted_bot += 1
                        if twist > max_bot_twist:
                            max_bot_twist = twist
                else:
                    # Universal non-bottom horizontal datum check (NO genre lock!):
                    # Always catch twisted horizontal datum quads on EVERY object; on architectural
                    # / monolithic solids enforce strict horizontal drift up to 3.1 deg, and on small
                    # mechanical parts enforce unintended micro-drift (< 0.5 deg off horizontal) so
                    # intentionally tapered flat mechanical struts/hoods (0.5..3.1 deg, twist=0) pass!
                    if twist > max_twist:
                        twisted_horiz += 1
                        if twist > max_horiz_twist:
                            max_horiz_twist = twist
                    check_nonbot_slope = is_arch_solid or bool(ob.get("vf_monolithic_shell")) or (abs_nz > 0.99996)
                    if check_nonbot_slope and min_drift < z_span <= max_warp and not is_smooth_curved_strip:
                        sloped_horiz += 1
                        if z_span > max_horiz_dz:
                            max_horiz_dz = z_span
        finally:
            bm_d.free()

        if sloped_bot > 0 or twisted_bot > 0:
            violations.append(
                f"DATUM PLANARITY FAILURE: '{ob.name}' has warped/sloped resting bottom plane "
                f"(sloped_faces={sloped_bot}, max_z_drift={max_bot_dz * 1000.0:.2f} mm, "
                f"twisted_quads={twisted_bot}, max_twist={max_bot_twist * 1000.0:.2f} mm off flat Z={z_min:.4f} m) — "
                f"ALWAYS pass snap_axis / lock_axes=('Z',) to snap_boundary_vertices_to_mesh_surface "
                f"so resting bottoms stay 100% flat!"
            )
        elif sloped_horiz > 0 or twisted_horiz > 0:
            violations.append(
                f"DATUM PLANARITY FAILURE: '{ob.name}' has warped/micro-sloped horizontal datum face(s) "
                f"(sloped={sloped_horiz}, max_z_drift={max_horiz_dz * 1000.0:.2f} mm, "
                f"twisted={twisted_horiz}, max_twist={max_horiz_twist * 1000.0:.2f} mm) — lock orthogonal datum axes "
                f"when snapping or beveling!"
            )

    return violations


def audit_mesh_topology_hygiene(
    objs,
    *,
    starburst_valence: int = 9,
    max_starburst_curved: int = 2,
    max_starburst_hard: int = 6,
    min_sliver_angle_deg: float = 4.5,
    max_sliver_aspect: float = 15.0,
    max_sliver_tris: int = 22,
    max_sliver_pct: float = 3.0,
    smooth_kink_deg: float = 38.0,
    max_smooth_kinks: int = 6,
) -> dict:
    """Universal hard mesh topology & shading-warp audit (catches Delaunay Steiner poles,
    sliver fan clusters, diagonal smooth-shading kinks, and broken quad-flow).

    Runs in both `qa_check.py` and `vforge verify-export` (`.blend` audit) so warped
    OpenCascade Delaunay meshes can NEVER pass QA unnoticed.
    """
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    errors: list[str] = []
    warnings: list[str] = []
    per_object: dict[str, dict] = {}
    if not meshes:
        return {"errors": errors, "warnings": warnings, "per_object": per_object}

    kink_rad = math.radians(float(smooth_kink_deg))
    cos_flat = math.cos(math.radians(5.0))

    for ob in meshes:
        low = ob.name.lower()
        sc_role = str(ob.get("sc_role") or "").strip().lower()
        if sc_role in ("glass", "neon") or bool(ob.get("vf_is_bulb")):
            continue

        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        n_faces = len(bm.faces)
        if n_faces == 0:
            bm.free()
            continue

        n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
        n_tris = sum(1 for f in bm.faces if len(f.verts) == 3)
        quad_pct = 100.0 * n_quads / max(1, n_faces)
        is_organic_surf = _is_organic_or_deforming_surface(ob)
        is_rigid_surf = not is_organic_surf

        # 1. Non-planar high-valence starburst / Steiner poles (ignores flat cylinder cap centers!)
        starburst_poles = 0
        max_valence = 0
        for v in bm.verts:
            val = len(v.link_edges)
            if val > max_valence:
                max_valence = val
            if val < starburst_valence:
                continue
            lfaces = [f for f in v.link_faces if f.normal.length > 0.5]
            if len(lfaces) < starburst_valence - 1:
                continue
            ref_n = lfaces[0].normal
            min_dot = min(float(ref_n.dot(f.normal)) for f in lfaces[1:])
            if min_dot >= cos_flat:
                continue
            starburst_poles += 1

        # 2. Needle / sliver fan triangles on curved/Delaunay regions + rigid flat-face transition
        #    triangle classification (`clean_planar_transition_tri` vs bad flat slivers `< 15 deg / aspect > 8`)!
        sliver_tris = 0
        n_clean_planar_tris = 0
        bad_flat_slivers = 0
        for f in bm.faces:
            if len(f.verts) != 3:
                continue
            min_ang, max_ang, aspect, adj_dihs, area = _tri_metrics_bm(f)
            if classify_planar_transition_tri(
                min_ang, aspect, adj_dihs, is_rigid_hard_surface=is_rigid_surf
            ):
                n_clean_planar_tris += 1
                continue
            if area < 1e-8:
                continue
            # Check bad flat-face slivers on quad-authored rigid meshes (never flagging 90 deg right-tri
            # diagonals on already-triangulated flat planks!)
            is_flat_tri = all((d <= 2.0 or d >= 60.0) for d in adj_dihs)
            if is_rigid_surf and is_flat_tri and quad_pct >= 20.0:
                if (min_ang < 15.0 or aspect > 8.0) and not (87.0 <= max_ang <= 93.0 and min_ang >= 10.0):
                    bad_flat_slivers += 1
            if aspect <= max_sliver_aspect:
                continue
            # Exclude clean flat rectangular quads/strips (all edges coplanar <1.5deg or crisp >=60deg AND normal valence<=6)
            has_high_val = any(len(v.link_edges) >= 7 for v in f.verts)
            has_curved_adj = any(
                len(e.link_faces) == 2 and (0.026 < float(e.calc_face_angle(0.0)) < 1.05)
                for e in f.edges
            )
            if not (has_high_val or has_curved_adj):
                continue
            if min_ang < min_sliver_angle_deg:
                sliver_tris += 1

        # 3. Smooth-shading diagonal kinks (smooth edge bridging faces with dihedral > 38 deg)
        smooth_kinks = 0
        for e in bm.edges:
            if len(e.link_faces) != 2 or not e.smooth:
                continue
            f0, f1 = e.link_faces[0], e.link_faces[1]
            if not (f0.smooth and f1.smooth):
                continue
            if float(e.calc_face_angle(0.0)) > kink_rad:
                smooth_kinks += 1

        bm.free()

        effective_clean_quad_pct = 100.0 * (n_quads + n_clean_planar_tris) / max(1, n_faces)
        sliver_pct = 100.0 * sliver_tris / max(1, n_tris if n_tris > 0 else n_faces)
        is_organic_or_quad = bool(ob.get("vf_quad_flow_required")) or is_organic_surf or any(
            tok in low for tok in ("grip", "foregrip", "stock", "buttpad", "charginghandle", "trigger", "cheek", "shroud", "handle")
        )
        pole_limit = max_starburst_curved if is_organic_or_quad else max_starburst_hard

        per_object[ob.name] = {
            "faces": n_faces,
            "quad_pct": round(quad_pct, 1),
            "clean_planar_tris": n_clean_planar_tris,
            "effective_clean_quad_pct": round(effective_clean_quad_pct, 1),
            "is_rigid_hard_surface": is_rigid_surf,
            "starburst_poles": starburst_poles,
            "max_valence": max_valence,
            "sliver_tris": sliver_tris,
            "bad_flat_slivers": bad_flat_slivers,
            "sliver_pct": round(sliver_pct, 2),
            "smooth_kink_edges": smooth_kinks,
        }

        if starburst_poles > pole_limit:
            errors.append(
                f"{ob.name}: {starburst_poles} curved starburst Steiner pole(s) (valence>={starburst_valence}, limit {pole_limit}) "
                f"— replace Delaunay CAD loft/boolean soup with aligned quad-flow topology!"
            )
        if sliver_tris >= max_sliver_tris and sliver_pct > max_sliver_pct:
            errors.append(
                f"{ob.name}: {sliver_tris} needle sliver fan triangles ({sliver_pct:.1f}%, min_angle<{min_sliver_angle_deg}deg, aspect>{max_sliver_aspect}) "
                f"— eliminate Delaunay micro-sliver fans with clean quad bevels/rings!"
            )
        if bad_flat_slivers >= 6:
            errors.append(
                f"{ob.name}: {bad_flat_slivers} bad flat-face transition sliver triangle(s) (min_angle<15deg or aspect>8.0) "
                f"— replace sloppy planar fan tris with clean 3->1/4->2/3->2/2->1 local transitions!"
            )
        if smooth_kinks >= max_smooth_kinks:
            errors.append(
                f"{ob.name}: {smooth_kinks} smooth-shading diagonal kink edge(s) (dihedral>{smooth_kink_deg:.0f}deg across smooth tris) "
                f"— causes warped clay shading; rebuild with clean aligned quad loops or mark hard creases!"
            )
        if bool(ob.get("vf_quad_flow_required")):
            if is_rigid_surf:
                if effective_clean_quad_pct < 70.0:
                    errors.append(
                        f"{ob.name}: vf_quad_flow_required=True (rigid hard-surface) but effective_clean_quad_pct="
                        f"{effective_clean_quad_pct:.1f}% (quads={quad_pct:.1f}%, clean_planar_tris={n_clean_planar_tris}) < 70.0% "
                        f"— author clean quad loops & >=15deg/aspect<=8 flat-face transitions!"
                    )
            else:
                if quad_pct < 70.0:
                    errors.append(
                        f"{ob.name}: vf_quad_flow_required=True (organic/deforming/SubD) but quad_pct={quad_pct:.1f}% < 70.0% "
                        f"— author as clean aligned all-quad bmesh!"
                    )

    return {"errors": errors, "warnings": warnings, "per_object": per_object}


def audit_mating_profile_continuity(
    objs,
    *,
    max_outer_step_m: float = 0.0006,
    max_contour_step_m: float = 0.0008,
    contour_slices: int = 32,
    max_spine_gap_m: float = 0.00015,
    max_outer_seam_gap_m: float = 0.00015,
    seam_band_m: float = 0.012,
    spine_band_m: tuple[float, float] = (0.0062, 0.0018),
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate verifying ZERO-GAP flush cross-section continuity & unbroken linear spines
    across split modular assemblies (e.g. Upper Receiver -> Handguard continuous rail, vehicle body
    panels/beltlines, architectural parapet/cornice runs, split CAD housings).

    Checks objects tagged with a shared `vf_continuous_seam_group`:
      1. Outer hull seam gap (`seam_pos_start - seam_neg_end`) MUST be `<= max_outer_seam_gap_m`
         (default `0.15 mm` — strictly rejects `0.6 mm` daylight air slits! Use `0.0000 mm` outer
         contact + `2.0 mm` recessed conical inner end-caps via `compute_flush_split_seam_bounds`!).
      2. Outer lateral flank & top-deck height step across the mating seam MUST be `<= max_outer_step_m`
         (default `0.6 mm` — rejects unintended `1.2 mm+` width jumps or jagged overhangs!).
      3. Multi-height Z cross-section contour envelope (exact triangle-plane slicing across `contour_slices`
         height bands right beside the seam) MUST match within `<= max_contour_step_m` (default `1.2 mm` —
         catches lower-bevel / upper-chamfer / underside-skirt contour mismatches even when peak mid-width matches!).
      4. Continuous top-spine/rail/cornice base across the mating seam MUST NOT have a missing notch/gap
         `> max_spine_gap_m` (default `0.15 mm` — rejects BOTH `0.6 mm` slits AND `5–6 mm` broken rail gaps!).
      5. Objects tagged `vf_monolithic_shell=True` MUST NOT split their primary hull into `>= 2`
         large disconnected stacked slab islands occupying >35% of the same longitudinal span.
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.vertices) > 0
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    # 1. Check explicit `vf_monolithic_shell` single-shell continuity (anti-stacked-slab check)
    for ob in meshes:
        if not bool(ob.get("vf_monolithic_shell")):
            continue
        bm = _world_bmesh(ob)
        try:
            _vi, isl_list = _connected_islands_data(bm)
            if len(isl_list) > 1:
                total_f = max(1, sum(len(it["faces"]) for it in isl_list))
                all_mn = Vector((min(it["lo"].x for it in isl_list), min(it["lo"].y for it in isl_list), min(it["lo"].z for it in isl_list)))
                all_mx = Vector((max(it["hi"].x for it in isl_list), max(it["hi"].y for it in isl_list), max(it["hi"].z for it in isl_list)))
                main_span = max(all_mx.x - all_mn.x, all_mx.y - all_mn.y, all_mx.z - all_mn.z, 1e-4)
                major_slabs = 0
                for it in isl_list:
                    span = max(it["hi"].x - it["lo"].x, it["hi"].y - it["lo"].y, it["hi"].z - it["lo"].z)
                    if span >= 0.45 * main_span and len(it["faces"]) >= 0.10 * total_f:
                        major_slabs += 1
            else:
                major_slabs = len(isl_list)
        finally:
            bm.free()
        if major_slabs >= 2:
            violations.append(
                f"STACKED SLAB VIOLATION: '{ob.name}' has vf_monolithic_shell=True but contains {major_slabs} "
                f"large disconnected stacked hull islands — author as ONE shared-vertex continuous lofted shell "
                f"(e.g. vflib.weapons.add_quad_sculpted_milled_shell_y) so specular shading & bevels flow unbroken!"
            )

    # 2. Check cross-seam profile & continuous spine continuity across `vf_continuous_seam_group` pairs
    groups: dict[str, list[Any]] = {}
    for ob in meshes:
        grp = str(ob.get("vf_continuous_seam_group") or "").strip()
        if grp:
            groups.setdefault(grp, []).append(ob)

    for grp_name, members in sorted(groups.items()):
        if len(members) < 2:
            continue
        wverts_map: dict[str, list[Vector]] = {}
        bounds_map: dict[str, tuple[Vector, Vector]] = {}
        for ob in members:
            mw = ob.matrix_world
            vs = [mw @ v.co for v in ob.data.vertices]
            wverts_map[ob.name] = vs
            bounds_map[ob.name] = (
                Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs))),
                Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs))),
            )

        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                oa, ob_ = members[i], members[j]
                mn_a, mx_a = bounds_map[oa.name]
                mn_b, mx_b = bounds_map[ob_.name]

                # Determine mating axis: the axis where one object sits immediately adjacent to the other
                # (signed gap or minor internal spigot overlap <= 18 mm, while other 2 axes strongly overlap)
                best_ax = None
                best_order = None
                best_sep = float("inf")
                for ax in (1, 0):  # Prioritize +Y longitudinal split, then +X lateral split
                    sep_ab = mn_b[ax] - mx_a[ax]  # A on -ax side, B on +ax side
                    sep_ba = mn_a[ax] - mx_b[ax]  # B on -ax side, A on +ax side
                    other_ax = 0 if ax == 1 else 1
                    ov_lat = min(mx_a[other_ax], mx_b[other_ax]) - max(mn_a[other_ax], mn_b[other_ax])
                    ov_z = min(mx_a.z, mx_b.z) - max(mn_a.z, mn_b.z)
                    if ov_lat < 0.010 or ov_z < 0.010:
                        continue
                    if -0.018 <= sep_ab <= 0.018 and abs(sep_ab) < best_sep:
                        best_sep = abs(sep_ab)
                        best_ax = ax
                        best_order = (oa, ob_)
                    if -0.018 <= sep_ba <= 0.018 and abs(sep_ba) < best_sep:
                        best_sep = abs(sep_ba)
                        best_ax = ax
                        best_order = (ob_, oa)

                if best_ax is None or best_order is None:
                    continue

                o_neg, o_pos = best_order
                vs_neg = wverts_map[o_neg.name]
                vs_pos = wverts_map[o_pos.name]
                mn_n, mx_n = bounds_map[o_neg.name]
                mn_p, mx_p = bounds_map[o_pos.name]
                lat_ax = 0 if best_ax == 1 else 1

                # Find true outer-hull split coordinate using outer lateral flank vertices (>= 76% of outer half-width),
                # strictly ignoring recessed internal alignment sleeves & rail spline keys!
                lat_span_n = mx_n[lat_ax] - mn_n[lat_ax]
                lat_span_p = mx_p[lat_ax] - mn_p[lat_ax]
                lat_ctr_n = 0.5 * (mn_n[lat_ax] + mx_n[lat_ax])
                lat_ctr_p = 0.5 * (mn_p[lat_ax] + mx_p[lat_ax])

                outer_neg_ax = [v[best_ax] for v in vs_neg if abs(v[lat_ax] - lat_ctr_n) >= 0.38 * lat_span_n]
                outer_pos_ax = [v[best_ax] for v in vs_pos if abs(v[lat_ax] - lat_ctr_p) >= 0.38 * lat_span_p]
                if not outer_neg_ax or not outer_pos_ax:
                    continue
                seam_neg_end = max(outer_neg_ax)
                seam_pos_start = min(outer_pos_ax)
                c_seam = 0.5 * (seam_neg_end + seam_pos_start)

                band_n = [v for v in vs_neg if (c_seam - seam_band_m) <= v[best_ax] <= (c_seam + 0.003)]
                band_p = [v for v in vs_pos if (c_seam - 0.003) <= v[best_ax] <= (c_seam + seam_band_m)]
                if len(band_n) < 6 or len(band_p) < 6:
                    continue

                # 2a. Check outer lateral flank flushness & top-deck height flushness right AT the seam band
                #     (Uses seam-local [lo, hi] extents rather than whole-part global bbox center so an asymmetric
                #      boss far from the seam — e.g. brass deflector, door handle, side mirror — never causes a false step!)
                band_lo_n = min(v[lat_ax] for v in band_n)
                band_hi_n = max(v[lat_ax] for v in band_n)
                band_lo_p = min(v[lat_ax] for v in band_p)
                band_hi_p = max(v[lat_ax] for v in band_p)
                hw_n = 0.5 * (band_hi_n - band_lo_n)
                hw_p = 0.5 * (band_hi_p - band_lo_p)
                lat_step = max(abs(band_lo_n - band_lo_p), abs(band_hi_n - band_hi_p))

                top_z_n = max(v.z for v in band_n)
                top_z_p = max(v.z for v in band_p)
                top_step = abs(top_z_n - top_z_p)

                if lat_step > float(max_outer_step_m):
                    violations.append(
                        f"MATING PROFILE STEP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' outer cross-section "
                        f"flank jumps by {lat_step * 1000.0:.2f} mm (half-widths {hw_n * 1000.0:.2f} mm vs {hw_p * 1000.0:.2f} mm, "
                        f"limit {max_outer_step_m * 1000.0:.2f} mm) across seam — match outer flush profile at split plane!"
                    )
                if top_step > float(max_outer_step_m):
                    violations.append(
                        f"MATING TOP-DECK STEP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' top deck/rail height "
                        f"jumps by {top_step * 1000.0:.2f} mm (limit {max_outer_step_m * 1000.0:.2f} mm) across seam!"
                    )

                # 2a. Check outer hull daylight slit (MUST meet flush at 0.000 mm, NEVER leave a 0.6 mm air gap!)
                outer_seam_gap = seam_pos_start - seam_neg_end
                if outer_seam_gap > float(max_outer_seam_gap_m):
                    violations.append(
                        f"SEAM AIR-SLIT GAP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' outer mating shells "
                        f"have a {outer_seam_gap * 1000.0:.2f} mm daylight slit (limit {max_outer_seam_gap_m * 1000.0:.2f} mm) — "
                        f"meet outer perimeters at EXACT 0.000 mm with 2.0 mm recessed conical inner end-caps & interlocking backing!"
                    )

                # 2b. Check continuous top-spine/rail base continuity right across seam (catches 0.6 mm slits & 5.9 mm broken rail notches!)
                ref_top_z = min(top_z_n, top_z_p)
                sp_lo = ref_top_z - float(spine_band_m[0])
                sp_hi = ref_top_z - float(spine_band_m[1])
                spine_n = [v[best_ax] for v in band_n if sp_lo <= v.z <= sp_hi]
                spine_p = [v[best_ax] for v in band_p if sp_lo <= v.z <= sp_hi]
                if spine_n and spine_p:
                    spine_gap = min(spine_p) - max(spine_n)
                    if spine_gap > float(max_spine_gap_m):
                        violations.append(
                            f"BROKEN CONTINUOUS SPINE/RAIL [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' top rail/spine "
                            f"has a {spine_gap * 1000.0:.2f} mm discontinuity gap across seam (limit {max_spine_gap_m * 1000.0:.2f} mm) — "
                            f"meet both spines at EXACT 0.000 mm with recessed conical end-caps, internal spline key & compute_split_rail_phase_origin!"
                        )

                # 2c. Exact multi-height cross-section contour matching right beside the mating seam!
                #     Slices actual mesh triangles against `c_seam ± 1.2 mm` across 32 slices reaching within
                #     0.4 mm of top/bottom bounds so even 3 mm bottom/top corner chamfers & shoulder curves match!
                z_ov_lo = max(min(v.z for v in band_n), min(v.z for v in band_p)) + 0.0004
                z_ov_hi = min(top_z_n, top_z_p) - 0.0004
                if (z_ov_hi - z_ov_lo) >= 0.012 and int(contour_slices) >= 4:
                    def _slice_contour_at_plane(ob_s, plane_c: float, z_samples: list[float]) -> dict[int, tuple[float, float]]:
                        bm_s = _world_bmesh(ob_s)
                        segs: list[tuple[float, float, float, float]] = []
                        try:
                            bmesh.ops.triangulate(bm_s, faces=bm_s.faces)
                            for f in bm_s.faces:
                                if len(f.verts) != 3:
                                    continue
                                pts = [v.co for v in f.verts]
                                ds = [p[best_ax] - plane_c for p in pts]
                                if (ds[0] > 0.0 and ds[1] > 0.0 and ds[2] > 0.0) or (ds[0] < 0.0 and ds[1] < 0.0 and ds[2] < 0.0):
                                    continue
                                cross_pts: list[tuple[float, float]] = []
                                for e0, e1 in ((0, 1), (1, 2), (2, 0)):
                                    d0, d1 = ds[e0], ds[e1]
                                    if abs(d0) <= 1e-8:
                                        cross_pts.append((float(pts[e0][lat_ax]), float(pts[e0].z)))
                                    elif (d0 > 0.0) != (d1 > 0.0):
                                        t = d0 / (d0 - d1)
                                        p0, p1 = pts[e0], pts[e1]
                                        cross_pts.append((
                                            float(p0[lat_ax] + t * (p1[lat_ax] - p0[lat_ax])),
                                            float(p0.z + t * (p1.z - p0.z)),
                                        ))
                                if len(cross_pts) >= 2:
                                    segs.append((cross_pts[0][0], cross_pts[0][1], cross_pts[1][0], cross_pts[1][1]))
                        finally:
                            bm_s.free()
                        env: dict[int, tuple[float, float]] = {}
                        for zi, zk in enumerate(z_samples):
                            xs: list[float] = []
                            for x0, z0, x1, z1 in segs:
                                if (z0 <= zk <= z1) or (z1 <= zk <= z0):
                                    dz = z1 - z0
                                    if abs(dz) < 1e-9:
                                        xs.extend([x0, x1])
                                    else:
                                        xs.append(x0 + ((zk - z0) / dz) * (x1 - x0))
                            if len(xs) >= 2:
                                env[zi] = (min(xs), max(xs))
                        return env

                    n_sl = int(contour_slices)
                    z_samples = [z_ov_lo + (z_ov_hi - z_ov_lo) * (k / max(1, n_sl - 1)) for k in range(n_sl)]
                    env_n = _slice_contour_at_plane(o_neg, c_seam - 0.0012, z_samples)
                    env_p = _slice_contour_at_plane(o_pos, c_seam + 0.0012, z_samples)
                    worst_step = 0.0
                    worst_info = None
                    for zi, zk in enumerate(z_samples):
                        if zi not in env_n or zi not in env_p:
                            continue
                        lo_n_z, hi_n_z = env_n[zi]
                        lo_p_z, hi_p_z = env_p[zi]
                        st_z = max(abs(lo_n_z - lo_p_z), abs(hi_n_z - hi_p_z))
                        if st_z > worst_step:
                            worst_step = st_z
                            worst_info = (zk, 0.5 * (hi_n_z - lo_n_z), 0.5 * (hi_p_z - lo_p_z))
                    if worst_info is not None and worst_step > float(max_contour_step_m):
                        w_z, w_hn, w_hp = worst_info
                        violations.append(
                            f"MATING CROSS-SECTION CONTOUR STEP [{grp_name}]: '{o_neg.name}' <-> '{o_pos.name}' "
                            f"outer cross-section mismatches by {worst_step * 1000.0:.2f} mm at Z={w_z:.4f} m "
                            f"(half-widths {w_hn * 1000.0:.2f} mm vs {w_hp * 1000.0:.2f} mm, limit {max_contour_step_m * 1000.0:.2f} mm) — "
                            f"match upper/lower bevel slopes & rear collar contour flush across the mating plane!"
                        )

    return violations


def audit_through_seam_light_leaks(
    objs,
    *,
    ray_step_m: float = 0.00025,
    span_step_m: float = 0.0015,
    max_seam_slit_m: float = 0.0028,
    min_leak_rays: int = 2,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate that casts 3D BVH through-rays perpendicular to EVERY mating seam
    across the assembled opaque scene to catch see-through daylight slits, T-holes under rails/trims,
    and levitating horizontal/vertical splits that `min_dist` seam-gap checks miss when an internal pin touches!

    Works across ALL 3D categories (firearms, vehicles, architecture, props, CAD housings):
      - Builds ONE combined BVH across all visible opaque meshes (glass/neon/helpers excluded).
      - Finds every adjacent mating pair `(A, B)` whose bounding boxes meet or slightly overlap (`-15 mm .. +2.0 mm`)
        with `>= 10 mm` shared silhouette overlap.
      - Casts dense `ray_step_m` (`0.25 mm`) rays across the narrow seam window `[c_seam - 2.0 mm, c_seam + 2.0 mm]`
        ONLY at cross-section rows where BOTH flanks (`c_seam - 6.0 mm` AND `c_seam + 6.0 mm`) hit solid opaque
        geometry — guaranteeing genuine cutouts/windows/slots (`>= 8 mm` wide) NEVER trigger false positives while
        EVERY unintended `0.20..2.80 mm` through-seam daylight crack or rail T-hole is caught immediately!
    """
    from mathutils.bvhtree import BVHTree

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.vertices) > 0
        and not o.name.startswith("VF_") and not o.name.startswith("Ref_")
        and str(o.get("sc_role") or "").strip().lower() not in ("glass", "neon")
        and not bool(o.get("vf_is_bulb"))
        and not bool(o.get("vf_door_leaf"))
        and not bool(o.get("vf_bay_door"))
        and o.get("vf_bay_door_id") is None
        and not bool(o.get("vf_movable"))
        and not bool(o.get("vf_wheel"))
    ]
    if len(meshes) < 2:
        return []

    bpy.context.view_layer.update()
    sc_scale = max(float(bpy.context.scene.get("vf_scene_scale") or 1.0), 1e-3)
    verts_all: list[Vector] = []
    tris_all: list[tuple[int, int, int]] = []
    bboxes: dict[str, tuple[Vector, Vector]] = {}

    for ob in meshes:
        bm = _world_bmesh(ob)
        try:
            bmesh.ops.triangulate(bm, faces=bm.faces)
            base = len(verts_all)
            xs, ys, zs = [], [], []
            for v in bm.verts:
                p = v.co.copy()
                verts_all.append(p)
                xs.append(p.x)
                ys.append(p.y)
                zs.append(p.z)
            if not xs:
                continue
            bboxes[ob.name] = (Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))
            for f in bm.faces:
                if len(f.verts) == 3:
                    tris_all.append((f.verts[0].index + base, f.verts[1].index + base, f.verts[2].index + base))
        finally:
            bm.free()

    if not tris_all or len(bboxes) < 2:
        return []

    g_lo = Vector((min(b[0].x for b in bboxes.values()), min(b[0].y for b in bboxes.values()), min(b[0].z for b in bboxes.values())))
    g_hi = Vector((max(b[1].x for b in bboxes.values()), max(b[1].y for b in bboxes.values()), max(b[1].z for b in bboxes.values())))
    max_dim = max(g_hi.x - g_lo.x, g_hi.y - g_lo.y, g_hi.z - g_lo.z) / max(sc_scale, 1e-3)

    # Adaptive scale-aware grid & ray spacing (NO 4.0 m ceiling — works across weapons, props, vehicles & buildings!)
    size_factor = max(1.0, min(12.0, max_dim / 2.5)) if max_dim > 2.5 else 1.0
    sqrt_sf = math.sqrt(size_factor)
    bvh = BVHTree.FromPolygons(verts_all, tris_all, epsilon=0.0)
    ray_step = float(ray_step_m) * sc_scale * min(4.0, sqrt_sf)
    span_step = float(span_step_m) * sc_scale * size_factor
    flank_off = 0.0060 * sc_scale * min(4.0, size_factor)
    half_win = 0.0022 * sc_scale * min(3.0, sqrt_sf)
    max_slit = float(max_seam_slit_m) * sc_scale * min(3.0, sqrt_sf)
    max_span_samples = 180
    ray_span = max(2.0, (g_hi - g_lo).length * 2.5)
    x_orig = g_lo.x - 0.5 * ray_span
    z_orig = g_hi.z + 0.5 * ray_span
    y_orig = g_lo.y - 0.5 * ray_span

    def _hit_x(y_q: float, z_q: float) -> bool:
        return bvh.ray_cast(Vector((x_orig, y_q, z_q)), Vector((1.0, 0.0, 0.0)), ray_span * 2.0)[0] is not None

    def _hit_y(x_q: float, z_q: float) -> bool:
        return bvh.ray_cast(Vector((x_q, y_orig, z_q)), Vector((0.0, 1.0, 0.0)), ray_span * 2.0)[0] is not None

    def _hit_z(x_q: float, y_q: float) -> bool:
        return bvh.ray_cast(Vector((x_q, y_q, z_orig)), Vector((0.0, 0.0, -1.0)), ray_span * 2.0)[0] is not None

    violations: list[str] = []
    seen_seams: set[tuple[str, int, int]] = set()
    valid_meshes = [o for o in meshes if o.name in bboxes]

    for i in range(len(valid_meshes)):
        oa = valid_meshes[i]
        mna, mxa = bboxes[oa.name]
        for j in range(i + 1, len(valid_meshes)):
            ob = valid_meshes[j]
            mnb, mxb = bboxes[ob.name]
            ov_x = min(mxa.x, mxb.x) - max(mna.x, mnb.x)
            ov_y = min(mxa.y, mxb.y) - max(mna.y, mnb.y)
            ov_z = min(mxa.z, mxb.z) - max(mna.z, mnb.z)

            # 1) Y-axis vertical seam (viewed along +X AND top-down -Z)
            if ov_x >= 0.006 * sc_scale and ov_z >= 0.010 * sc_scale:
                for (o1, mn1, mx1, o2, mn2, mx2) in ((oa, mna, mxa, ob, mnb, mxb), (ob, mnb, mxb, oa, mna, mxa)):
                    sep = mn2.y - mx1.y
                    if not (-0.015 * sc_scale <= sep <= 0.0020 * sc_scale):
                        continue
                    same_grp = bool(
                        str(o1.get("vf_continuous_seam_group") or "").strip()
                        and str(o1.get("vf_continuous_seam_group") or "").strip() == str(o2.get("vf_continuous_seam_group") or "").strip()
                    )
                    c_y = 0.5 * (mx1.y + mn2.y) if sep >= -0.0015 * sc_scale else mn2.y
                    if same_grp:
                        mw1, mw2 = o1.matrix_world, o2.matrix_world
                        z_mid1 = 0.5 * (mn1.z + mx1.z)
                        z_mid2 = 0.5 * (mn2.z + mx2.z)
                        oy1 = [((mw1 @ v.co).y) for v in o1.data.vertices if (mw1 @ v.co).z >= z_mid1]
                        oy2 = [((mw2 @ v.co).y) for v in o2.data.vertices if (mw2 @ v.co).z >= z_mid2]
                        if oy1 and oy2:
                            c_y = 0.5 * (max(oy1) + min(oy2))
                    seam_key = ("Y", int(round(c_y / (0.003 * sc_scale))), 0)
                    if seam_key in seen_seams:
                        continue
                    y_lo, y_hi = c_y - half_win, c_y + half_win
                    z0 = max(mn1.z, mn2.z) + 0.0020 * sc_scale
                    z1 = min(mx1.z, mx2.z) - 0.0020 * sc_scale
                    if z1 <= z0:
                        continue
                    ny = min(32, max(5, int((y_hi - y_lo) / ray_step) + 1))
                    nz = min(max_span_samples, max(5, int((z1 - z0) / span_step) + 1))
                    leaks_side: list[tuple[float, float]] = []
                    for iz in range(nz):
                        zv = z0 + (z1 - z0) * iz / max(1, nz - 1)
                        if not (_hit_x(c_y - flank_off, zv) and _hit_x(c_y + flank_off, zv)):
                            continue
                        row_miss: list[float] = []
                        for iy in range(ny):
                            yv = y_lo + (y_hi - y_lo) * iy / max(1, ny - 1)
                            if not _hit_x(yv, zv):
                                row_miss.append(yv)
                        if row_miss and (max(row_miss) - min(row_miss)) <= max_slit:
                            for yv in row_miss:
                                leaks_side.append((yv, zv))
                    x0 = max(mn1.x, mn2.x) + 0.0020 * sc_scale
                    x1 = min(mx1.x, mx2.x) - 0.0020 * sc_scale
                    leaks_top: list[tuple[float, float]] = []
                    if x1 > x0:
                        nx = min(max_span_samples, max(5, int((x1 - x0) / span_step) + 1))
                        for ix in range(nx):
                            xv = x0 + (x1 - x0) * ix / max(1, nx - 1)
                            if not (_hit_z(xv, c_y - flank_off) and _hit_z(xv, c_y + flank_off)):
                                continue
                            row_miss_t: list[float] = []
                            for iy in range(ny):
                                yv = y_lo + (y_hi - y_lo) * iy / max(1, ny - 1)
                                if not _hit_z(xv, yv):
                                    row_miss_t.append(yv)
                            if row_miss_t and (max(row_miss_t) - min(row_miss_t)) <= max_slit:
                                for yv in row_miss_t:
                                    leaks_top.append((xv, yv))
                    if len(leaks_side) >= min_leak_rays or len(leaks_top) >= min_leak_rays:
                        seen_seams.add(seam_key)
                        parts_msg = []
                        if len(leaks_side) >= min_leak_rays:
                            ys = [p[0] for p in leaks_side]
                            zs = [p[1] for p in leaks_side]
                            parts_msg.append(
                                f"side={len(leaks_side)} rays (Y=[{min(ys):.4f}..{max(ys):.4f}], Z=[{min(zs):.4f}..{max(zs):.4f}])"
                            )
                        if len(leaks_top) >= min_leak_rays:
                            ys = [p[1] for p in leaks_top]
                            parts_msg.append(f"top={len(leaks_top)} rays (Y=[{min(ys):.4f}..{max(ys):.4f}])")
                        violations.append(
                            f"SEAM LIGHT-LEAK / THROUGH-HOLE (Y-seam): '{o1.name}' <-> '{o2.name}' has daylight passing "
                            f"straight through seam ({', '.join(parts_msg)}) — close outer shells to EXACT 0.000 mm with "
                            f"recessed conical inner end-caps + internal interlocking backing flange (ZERO 0.6 mm air slits)!"
                        )

            # 2) Z-axis horizontal seam (e.g. Upper <-> Lower receiver split, stepped chassis/deck seam, viewed along +X)
            if ov_x >= 0.008 * sc_scale and ov_y >= 0.015 * sc_scale:
                for (o1, mn1, mx1, o2, mn2, mx2) in ((oa, mna, mxa, ob, mnb, mxb), (ob, mnb, mxb, oa, mna, mxa)):
                    sep = mn2.z - mx1.z
                    is_stepped_seat = (mn1.z + 0.008 * sc_scale < mn2.z < mx1.z - 0.002 * sc_scale) and (mx2.z > mx1.z - 0.002 * sc_scale)
                    if not ((-0.006 * sc_scale <= sep <= 0.0020 * sc_scale) or is_stepped_seat):
                        continue
                    c_z = 0.5 * (mx1.z + mn2.z) if (-0.0015 * sc_scale <= sep <= 0.0020 * sc_scale) else mn2.z
                    seam_key = ("Z", int(round(c_z / (0.003 * sc_scale))), 0)
                    if seam_key in seen_seams:
                        continue
                    z_lo, z_hi = c_z - half_win, c_z + half_win
                    y0 = max(mn1.y, mn2.y) + 0.0030 * sc_scale
                    y1 = min(mx1.y, mx2.y) - 0.0030 * sc_scale
                    if y1 <= y0:
                        continue
                    nz = min(32, max(5, int((z_hi - z_lo) / ray_step) + 1))
                    ny = min(max_span_samples, max(5, int((y1 - y0) / (span_step * 1.5)) + 1))
                    leaks_z: list[tuple[float, float]] = []
                    for iy in range(ny):
                        yv = y0 + (y1 - y0) * iy / max(1, ny - 1)
                        if not (_hit_x(yv, c_z - flank_off) and _hit_x(yv, c_z + flank_off)):
                            continue
                        row_miss_z: list[float] = []
                        for iz in range(nz):
                            zv = z_lo + (z_hi - z_lo) * iz / max(1, nz - 1)
                            if not _hit_x(yv, zv):
                                row_miss_z.append(zv)
                        if row_miss_z and (max(row_miss_z) - min(row_miss_z)) <= max_slit:
                            for zv in row_miss_z:
                                leaks_z.append((yv, zv))
                    if len(leaks_z) >= min_leak_rays:
                        seen_seams.add(seam_key)
                        ys = [p[0] for p in leaks_z]
                        zs = [p[1] for p in leaks_z]
                        violations.append(
                            f"SEAM LIGHT-LEAK / THROUGH-HOLE (Z-seam): '{o1.name}' <-> '{o2.name}' has {len(leaks_z)} "
                            f"daylight rays passing through horizontal split (Y=[{min(ys):.4f}..{max(ys):.4f}], "
                            f"Z=[{min(zs):.4f}..{max(zs):.4f}]) — seat outer skirt at EXACT 0.000 mm with angled inner bevel & internal dust-seal lip!"
                        )

            # 3) X-axis lateral seam (e.g. left/right split housings or vehicle door/fender, viewed along +Y)
            if ov_y >= 0.010 * sc_scale and ov_z >= 0.010 * sc_scale:
                for (o1, mn1, mx1, o2, mn2, mx2) in ((oa, mna, mxa, ob, mnb, mxb), (ob, mnb, mxb, oa, mna, mxa)):
                    sep = mn2.x - mx1.x
                    if not (-0.008 * sc_scale <= sep <= 0.0020 * sc_scale):
                        continue
                    c_x = 0.5 * (mx1.x + mn2.x) if sep >= -0.0015 * sc_scale else mn2.x
                    seam_key = ("X", int(round(c_x / (0.003 * sc_scale))), 0)
                    if seam_key in seen_seams:
                        continue
                    x_lo, x_hi = c_x - half_win, c_x + half_win
                    z0 = max(mn1.z, mn2.z) + 0.0020 * sc_scale
                    z1 = min(mx1.z, mx2.z) - 0.0020 * sc_scale
                    if z1 <= z0:
                        continue
                    nx = min(32, max(5, int((x_hi - x_lo) / ray_step) + 1))
                    nz = min(max_span_samples, max(5, int((z1 - z0) / span_step) + 1))
                    leaks_x: list[tuple[float, float]] = []
                    for iz in range(nz):
                        zv = z0 + (z1 - z0) * iz / max(1, nz - 1)
                        if not (_hit_y(c_x - flank_off, zv) and _hit_y(c_x + flank_off, zv)):
                            continue
                        row_miss_x: list[float] = []
                        for ix in range(nx):
                            xv = x_lo + (x_hi - x_lo) * ix / max(1, nx - 1)
                            if not _hit_y(xv, zv):
                                row_miss_x.append(xv)
                        if row_miss_x and (max(row_miss_x) - min(row_miss_x)) <= max_slit:
                            for xv in row_miss_x:
                                leaks_x.append((xv, zv))
                    if len(leaks_x) >= min_leak_rays:
                        seen_seams.add(seam_key)
                        xs = [p[0] for p in leaks_x]
                        zs = [p[1] for p in leaks_x]
                        violations.append(
                            f"SEAM LIGHT-LEAK / THROUGH-HOLE (X-seam): '{o1.name}' <-> '{o2.name}' has {len(leaks_x)} "
                            f"daylight rays passing through lateral split (X=[{min(xs):.4f}..{max(xs):.4f}], "
                            f"Z=[{min(zs):.4f}..{max(zs):.4f}]) — close split to 0.000 mm with recessed conical caps & interlocking overlap!"
                        )

    return violations


# ---------------------------------------------------------------------------
# Universal Hard-Surface Topology, Fillet, Boss, Clipping & Rig QA Audits (v2.5)
# ---------------------------------------------------------------------------

def _is_point_strictly_inside_bvh(pt, bvh_target) -> bool:
    """Exact 3-ray parity test returning True iff `pt` lies strictly inside a closed solid BVH."""
    ray_dirs = (
        Vector((0.9132, 0.3114, 0.2627)).normalized(),
        Vector((-0.4271, 0.8593, 0.2814)).normalized(),
        Vector((0.2319, -0.3712, 0.8991)).normalized(),
    )
    inside_votes = 0
    for rd in ray_dirs:
        hits = 0
        cur = pt.copy()
        for _ in range(32):
            loc, _nrm, _idx, _dist = bvh_target.ray_cast(cur, rd)
            if loc is None:
                break
            hits += 1
            cur = loc + rd * 1e-4
        if (hits % 2) == 1:
            inside_votes += 1
    return inside_votes >= 2


def _edge_dihedral_deg(e) -> float:
    if len(e.link_faces) != 2:
        return 180.0
    n0 = e.link_faces[0].normal
    n1 = e.link_faces[1].normal
    if n0.length < 1e-8 or n1.length < 1e-8:
        return 0.0
    dot = max(-1.0, min(1.0, float(n0.dot(n1))))
    return math.degrees(math.acos(dot))


def _edge_uv_continuous(e, uv_layer, tol: float = 1e-3) -> bool:
    if uv_layer is None or len(e.link_faces) != 2:
        return True
    f0, f1 = e.link_faces[0], e.link_faces[1]
    for v in e.verts:
        l0 = next((lp for lp in f0.loops if lp.vert == v), None)
        l1 = next((lp for lp in f1.loops if lp.vert == v), None)
        if l0 is None or l1 is None:
            continue
        if (l0[uv_layer].uv - l1[uv_layer].uv).length > tol:
            return False
    return True


def _ortho_basis_for_plane(n_h):
    """Return an orthonormal 2D basis `(u_h, v_h)` in the plane perpendicular to unit normal `n_h`."""
    if abs(n_h.x) >= 0.99:
        u_h = Vector((0.0, 1.0, 0.0))
        v_h = Vector((0.0, 0.0, 1.0))
    elif abs(n_h.y) >= 0.99:
        u_h = Vector((1.0, 0.0, 0.0))
        v_h = Vector((0.0, 0.0, 1.0))
    elif abs(n_h.z) >= 0.99:
        u_h = Vector((1.0, 0.0, 0.0))
        v_h = Vector((0.0, 1.0, 0.0))
    else:
        ref = Vector((0.0, 0.0, 1.0)) if abs(n_h.z) < 0.9 else Vector((1.0, 0.0, 0.0))
        u_h = ref.cross(n_h).normalized()
        v_h = n_h.cross(u_h).normalized()
    return u_h, v_h


def audit_redundant_coplanar_loops(
    objs,
    *,
    coplanar_deg: float = 1.0,
    max_redundant_edge_ratio: float = 0.28,
    min_redundant_edges: int = 24,
    min_faces_to_check: int = 40,
    max_full_span_coplanar_loops: int = 4,
    warn_redundant_edge_ratio: float = 0.18,
    warn_min_redundant_edges: int = 16,
) -> dict:
    """UNIVERSAL HARD QA ERROR gate rejecting redundant flat-face coplanar loop spam across
    rigid hard-surface meshes (e.g. tensor-product grid loops shooting across flat roofs,
    walls, chamfers, or opposite flanks from local pockets/chevrons/slots).

    Counts interior coplanar quad edges (`dihedral <= 1.0 deg`, same mat, continuous UV, non-seam)
    whose endpoints are strictly interior-coplanar or collinear along straight ridges, plus
    `full_span_coplanar_loops` (`>= 4` consecutive redundant quad-strip edges wrapping across
    `>= 2` distinct planar normals).

    HARD ERROR if `(redundant_edges >= 24 and ratio > 0.28)` or `full_span_coplanar_loops > 4`;
    WARN if `ratio > 0.18 and redundant_edges >= 16`.
    Skips ONLY `vf_cad_brep == True` (NEVER `vf_cad_source`!), organic/deforming/SubD,
    glass/neon/helpers, and `quad_pct < 20%`.
    """
    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    errors: list[str] = []
    warnings: list[str] = []
    per_object: dict[str, dict] = {}
    if not meshes:
        return {"errors": errors, "warnings": warnings, "per_object": per_object}

    bpy.context.view_layer.update()
    cos_coplanar = math.cos(math.radians(float(coplanar_deg)))
    cos_collinear = math.cos(math.radians(2.0))
    cos_distinct_norm = math.cos(math.radians(10.0))

    for ob in meshes:
        if (
            _is_glass_or_neon_or_helper(ob)
            or _is_cad_brep_mesh(ob)
            or _is_organic_or_deforming_surface(ob)
            or bool(ob.get("vf_allow_coplanar_loops"))
        ):
            continue

        bm = _world_bmesh(ob, evaluated=False)
        try:
            n_faces = len(bm.faces)
            if n_faces < int(min_faces_to_check):
                continue
            n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
            quad_pct = 100.0 * n_quads / max(1, n_faces)
            if quad_pct < 20.0:
                continue

            uv_layer = bm.loops.layers.uv.active
            edge_dih = {e.index: _edge_dihedral_deg(e) for e in bm.edges}
            edge_uv_ok = {e.index: _edge_uv_continuous(e, uv_layer) for e in bm.edges}

            def _is_structural_edge(e) -> bool:
                if len(e.link_faces) != 2 or e.seam:
                    return True
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if f0.material_index != f1.material_index:
                    return True
                if edge_dih[e.index] > float(coplanar_deg):
                    return True
                if not edge_uv_ok[e.index]:
                    return True
                return False

            vert_ok: dict[int, bool] = {}
            for v in bm.verts:
                lfaces = [f for f in v.link_faces if f.normal.length > 1e-6]
                if not lfaces:
                    vert_ok[v.index] = False
                    continue
                if not any(e.is_boundary for e in v.link_edges):
                    n0 = lfaces[0].normal
                    if all(float(n0.dot(f.normal)) >= cos_coplanar for f in lfaces[1:]):
                        # Interior coplanar vertex (still check UV/seam/mat split)
                        if not any(_is_structural_edge(e) for e in v.link_edges):
                            vert_ok[v.index] = True
                            continue
                # Straight ridge / collinear crease vertex: exactly 2 structural edges aligned opposite
                s_edges = [e for e in v.link_edges if _is_structural_edge(e)]
                if len(s_edges) == 2:
                    d0 = s_edges[0].other_vert(v).co - v.co
                    d1 = s_edges[1].other_vert(v).co - v.co
                    if d0.length > 1e-9 and d1.length > 1e-9:
                        d0.normalize()
                        d1.normalize()
                        if float(d0.dot(d1)) <= -cos_collinear:
                            vert_ok[v.index] = True
                            continue
                vert_ok[v.index] = False

            # Identify essential cutout/recess reflex-perimeter vertices (flat-plane sector > 185 deg
            # around a >15 deg cutout/recess crease — e.g. mk116 KeyMod/M-LOK slot rims & milled pockets;
            # strictly 0 on plain subdivided cubes where outer corners have sector 90 deg!) plus their
            # 1-ring concentric holding loop vertices/faces so essential holding topology is never penalized!
            cutout_rim_verts: set[int] = set()
            for v in bm.verts:
                s_crease = [e for e in v.link_edges if len(e.link_faces) == 2 and edge_dih[e.index] > 15.0]
                if len(s_crease) < 2:
                    continue
                lfaces = [f for f in v.link_faces if f.normal.length > 1e-6]
                if len(lfaces) < 2:
                    continue
                # Group incident faces by coplanar normal cluster; a cutout rim vertex sits on a
                # flat panel whose incident coplanar sector wraps > 185 deg around the opening!
                best_ang_sum = 0.0
                for fi_ref in lfaces:
                    n_ref = fi_ref.normal
                    ang_sum = 0.0
                    for fg in lfaces:
                        if float(n_ref.dot(fg.normal)) >= cos_coplanar:
                            for lp in fg.loops:
                                if lp.vert is v:
                                    va = lp.link_loop_prev.vert.co - v.co
                                    vb = lp.link_loop_next.vert.co - v.co
                                    la, lb = va.length, vb.length
                                    if la > 1e-9 and lb > 1e-9:
                                        ang_sum += math.degrees(math.acos(max(-1.0, min(1.0, float(va.dot(vb)) / (la * lb)))))
                                    break
                    if ang_sum > best_ang_sum:
                        best_ang_sum = ang_sum
                if best_ang_sum > 185.0:
                    cutout_rim_verts.add(v.index)

            # 1-ring concentric holding faces directly touching cutout rim vertices + their outer ring verts
            holding_verts: set[int] = set(cutout_rim_verts)
            holding_faces: set[int] = set()
            for vi in cutout_rim_verts:
                v_cr = bm.verts[vi]
                for f in v_cr.link_faces:
                    holding_faces.add(f.index)
                    for fv in f.verts:
                        holding_verts.add(fv.index)
            # 2nd-hop bay-bridge verts touching v5 holding-ring corners (mk116 orthogonal bridges)
            bay_anchor_verts: set[int] = set(holding_verts)
            for vi in holding_verts:
                v_h = bm.verts[vi]
                if len(v_h.link_edges) >= 5:
                    for e_h in v_h.link_edges:
                        bay_anchor_verts.add(e_h.other_vert(v_h).index)

            def _merge_would_violate_quad_quality(e, f0, f1) -> bool:
                """Return True iff dissolving `e` between coplanar quads `f0, f1` would create a
                non-quad, concave, acute (<22 deg), or elongated (OBB aspect > 8.0) merged face!"""
                e_vs = set(e.verts)
                # Walk ordered perimeter of f0 U f1 excluding shared edge e
                l0 = list(f0.verts)
                l1 = list(f1.verts)
                # Find shared edge in l0
                i0 = next((k for k in range(len(l0)) if l0[k] in e_vs and l0[(k + 1) % len(l0)] in e_vs), -1)
                i1 = next((k for k in range(len(l1)) if l1[k] in e_vs and l1[(k + 1) % len(l1)] in e_vs), -1)
                if i0 < 0 or i1 < 0:
                    return True
                # Build merged cycle
                u_a, u_b = l0[i0], l0[(i0 + 1) % len(l0)]
                seq0 = [l0[(i0 + 1 + k) % len(l0)] for k in range(len(l0) - 1)]  # starts u_b .. ends u_a
                if l1[i1] == u_a and l1[(i1 + 1) % len(l1)] == u_b:
                    seq1 = [l1[(i1 + 1 + k) % len(l1)] for k in range(1, len(l1) - 1)]
                else:
                    seq1 = [l1[(i1 + 1 + k) % len(l1)] for k in range(1, len(l1) - 1)]
                    seq1.reverse()
                raw_ring = seq0 + seq1
                # Drop collinear mid-vertices along straight merged sides
                pts3 = [v.co for v in raw_ring]
                clean_pts: list[Vector] = []
                nr = len(pts3)
                for k in range(nr):
                    pa = pts3[(k - 1) % nr]
                    pb = pts3[k]
                    pc = pts3[(k + 1) % nr]
                    d1 = pa - pb
                    d2 = pc - pb
                    if d1.length > 1e-9 and d2.length > 1e-9:
                        if float(d1.normalized().dot(d2.normalized())) <= -cos_collinear:
                            continue
                    clean_pts.append(pb)
                if len(clean_pts) != 4:
                    return True
                nrm = f0.normal
                if nrm.length < 1e-8:
                    return True
                u_h, v_h = _ortho_basis_for_plane(nrm.normalized())
                pts2 = [(float(p.dot(u_h)), float(p.dot(v_h))) for p in clean_pts]
                # Check corner angles (22..158 deg) & strict convexity
                signs = []
                for k in range(4):
                    a = clean_pts[(k - 1) % 4] - clean_pts[k]
                    b = clean_pts[(k + 1) % 4] - clean_pts[k]
                    la, lb = a.length, b.length
                    if la <= 1e-9 or lb <= 1e-9:
                        return True
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, float(a.dot(b)) / (la * lb)))))
                    if ang < 22.0 or ang > 158.0:
                        return True
                    x0, y0 = pts2[(k - 1) % 4]
                    x1, y1 = pts2[k]
                    x2, y2 = pts2[(k + 1) % 4]
                    cr = (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)
                    signs.append(cr)
                if not (all(s > 0 for s in signs) or all(s < 0 for s in signs)):
                    return True
                # 2D OBB aspect ratio check (must stay <= 8.0!)
                best_area = float("inf")
                best_l = 0.0
                best_s = 0.0
                for k in range(4):
                    dx = pts2[(k + 1) % 4][0] - pts2[k][0]
                    dy = pts2[(k + 1) % 4][1] - pts2[k][1]
                    el = math.hypot(dx, dy)
                    if el < 1e-12:
                        continue
                    ex, ey = dx / el, dy / el
                    us_p = [px * ex + py * ey for px, py in pts2]
                    vs_p = [-px * ey + py * ex for px, py in pts2]
                    su = max(us_p) - min(us_p)
                    sv = max(vs_p) - min(vs_p)
                    if su * sv < best_area:
                        best_area = su * sv
                        best_l = max(su, sv)
                        best_s = min(su, sv)
                if best_s <= 1e-12 or (best_l / best_s) > 8.0:
                    return True
                return False

            redundant_edges: set[int] = set()
            for e in bm.edges:
                if len(e.link_faces) != 2 or e.seam:
                    continue
                f0, f1 = e.link_faces[0], e.link_faces[1]
                if len(f0.verts) != 4 or len(f1.verts) != 4:
                    continue
                if f0.material_index != f1.material_index:
                    continue
                if edge_dih[e.index] > float(coplanar_deg):
                    continue
                if not edge_uv_ok[e.index]:
                    continue
                if not (vert_ok.get(e.verts[0].index) and vert_ok.get(e.verts[1].index)):
                    continue
                # Protect mk116 cutout concentric holding loops & orthogonal bay-bridge anchors
                if f0.index in holding_faces or f1.index in holding_faces:
                    continue
                if e.verts[0].index in bay_anchor_verts or e.verts[1].index in bay_anchor_verts:
                    continue
                # Protect structural bay-boundary supporting edges whose removal would violate AR <= 8.0!
                if _merge_would_violate_quad_quality(e, f0, f1):
                    continue
                redundant_edges.add(e.index)

            # Walk topological quad-strip loops formed by `redundant_edges`
            visited_e: set[int] = set()
            full_span_loops = 0
            for ei in sorted(redundant_edges):
                if ei in visited_e:
                    continue
                e_start = bm.edges[ei]
                loop_e = [ei]
                visited_e.add(ei)

                def _walk_dir(cur_e, cur_v):
                    while True:
                        cur_fset = set(cur_e.link_faces)
                        cands = [
                            ne for ne in cur_v.link_edges
                            if ne.index in redundant_edges
                            and ne.index not in visited_e
                            and cur_fset.isdisjoint(ne.link_faces)
                        ]
                        if not cands:
                            break
                        if len(cands) == 1:
                            nxt = cands[0]
                        else:
                            # Prefer edge continuing opposite in 3D or crossing onto a distinct face normal
                            prev_dir = (cur_v.co - cur_e.other_vert(cur_v).co)
                            if prev_dir.length > 1e-9:
                                prev_dir.normalize()
                            nxt = max(
                                cands,
                                key=lambda ce: (
                                    float(((ce.other_vert(cur_v).co - cur_v.co).normalized()).dot(prev_dir))
                                    if (ce.other_vert(cur_v).co - cur_v.co).length > 1e-9
                                    else -1.0
                                ),
                            )
                        visited_e.add(nxt.index)
                        loop_e.append(nxt.index)
                        cur_v = nxt.other_vert(cur_v)
                        cur_e = nxt

                _walk_dir(e_start, e_start.verts[0])
                _walk_dir(e_start, e_start.verts[1])

                if len(loop_e) >= 4:
                    distinct_norms: list[Vector] = []
                    for lei in loop_e:
                        le = bm.edges[lei]
                        if not le.link_faces:
                            continue
                        fn = le.link_faces[0].normal
                        if fn.length < 1e-6:
                            continue
                        if not any(float(fn.dot(dn)) >= cos_distinct_norm for dn in distinct_norms):
                            distinct_norms.append(fn.copy())
                    if len(distinct_norms) >= 2:
                        full_span_loops += 1

            total_edges = max(1, len(bm.edges))
            n_red = len(redundant_edges)
            ratio = n_red / float(total_edges)
        finally:
            bm.free()

        per_object[ob.name] = {
            "faces": n_faces,
            "quad_pct": round(quad_pct, 1),
            "redundant_edges": n_red,
            "total_edges": total_edges,
            "redundant_ratio": round(ratio, 4),
            "full_span_coplanar_loops": full_span_loops,
        }

        if (n_red >= int(min_redundant_edges) and ratio > float(max_redundant_edge_ratio)) or (
            full_span_loops > int(max_full_span_coplanar_loops)
        ):
            errors.append(
                f"REDUNDANT COPLANAR LOOPS on '{ob.name}': {n_red}/{total_edges} ({ratio * 100.0:.1f}%) "
                f"redundant coplanar interior edges (limit {max_redundant_edge_ratio * 100.0:.0f}%), "
                f"{full_span_loops} full-span coplanar loops (limit {max_full_span_coplanar_loops}) — "
                f"terminate feature loops locally via vflib.quadflow.emit_local_density_transition & "
                f"dissolve_redundant_coplanar_loops!"
            )
        elif n_red >= int(warn_min_redundant_edges) and ratio > float(warn_redundant_edge_ratio):
            warnings.append(
                f"redundant coplanar edges on '{ob.name}': {n_red}/{total_edges} ({ratio * 100.0:.1f}%) "
                f"— consider running vflib.quadflow.dissolve_redundant_coplanar_loops"
            )

    return {"errors": errors, "warnings": warnings, "per_object": per_object}


def audit_corner_fillet_consistency(
    objs,
    *,
    max_corner_step_deg: float = 34.0,
    max_step_angle_ratio: float = 2.4,
    max_arc_radius_cv: float = 0.35,
    min_fillet_arc_segs: int = 3,
    min_faces_to_check: int = 24,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching chopped, uneven, asymmetric, or crease-split
    cutout/pocket corner fillets across hard-surface meshes (e.g. ejection ports, M-LOK/KeyMod
    slots, milled pockets, rounded architectural portals).

    Extracts closed planar cutout rim loops (`40 deg <= dihedral <= 135 deg`), segments straight
    runs vs ~90 deg corner turns, and rejects rounded corners with `segs < 3`, `max_step > 34 deg`,
    `max_step/min_step > 2.4`, 4-corner radius `CV > 0.35` (respecting bilateral/keyhole symmetry),
    or smooth interior fillet edges (`turn <= 32 deg`) marked sharp (`not e.smooth`).

    Exempts crisp 90 deg corners, equal 45 deg chamfers, organic/deforming/SubD,
    `vf_cad_brep == True` (NEVER `vf_cad_source`!), glass/neon, `quad_pct < 20%`, and `< 24` faces.
    """
    from collections import deque

    meshes = [o for o in (objs or []) if o is not None and o.type == "MESH" and o.data is not None]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    for ob in meshes:
        if (
            _is_glass_or_neon_or_helper(ob)
            or _is_cad_brep_mesh(ob)
            or _is_organic_or_deforming_surface(ob)
            or bool(ob.get("vf_allow_uneven_fillets"))
        ):
            continue

        bm = _world_bmesh(ob, evaluated=False)
        obj_issues: list[str] = []
        try:
            n_faces = len(bm.faces)
            if n_faces < int(min_faces_to_check):
                continue
            n_quads = sum(1 for f in bm.faces if len(f.verts) == 4)
            quad_pct = 100.0 * n_quads / max(1, n_faces)
            if quad_pct < 20.0:
                continue

            # 1. Partition faces into coplanar planar patches (dihedral <= 2.0 deg)
            face_patch = [-1] * n_faces
            patches: list[list[int]] = []
            for f in bm.faces:
                if face_patch[f.index] != -1 or f.normal.length < 0.5:
                    continue
                pid = len(patches)
                q = deque([f])
                face_patch[f.index] = pid
                pfaces = [f.index]
                while q:
                    cf = q.popleft()
                    for e in cf.edges:
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == cf else e.link_faces[1]
                        if face_patch[nf.index] != -1 or nf.normal.length < 0.5:
                            continue
                        if _edge_dihedral_deg(e) <= 2.0:
                            face_patch[nf.index] = pid
                            pfaces.append(nf.index)
                            q.append(nf)
                patches.append(pfaces)

            # 2. Extract closed planar feature boundary loops (40 <= dihedral <= 135 deg) per patch
            for pid, pfaces in enumerate(patches):
                n_sum = Vector((0.0, 0.0, 0.0))
                c_ref = None
                for fi in pfaces:
                    ff = bm.faces[fi]
                    a = max(float(ff.calc_area()), 1e-9)
                    n_sum += ff.normal * a
                    if c_ref is None and ff.verts:
                        c_ref = ff.verts[0].co.copy()
                if n_sum.length < 1e-9 or c_ref is None:
                    continue
                n_p = n_sum.normalized()
                u_ax, v_ax = _ortho_basis_for_plane(n_p)

                # Directed half-edges bordering this patch at 40..135 deg
                out_edges: dict[int, list[tuple[int, int]]] = {}
                for fi in pfaces:
                    ff = bm.faces[fi]
                    for lp in ff.loops:
                        e = lp.edge
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == ff else e.link_faces[1]
                        if face_patch[nf.index] == pid:
                            continue
                        dih = _edge_dihedral_deg(e)
                        if 40.0 <= dih <= 135.0:
                            v0i = lp.vert.index
                            v1i = lp.link_loop_next.vert.index
                            out_edges.setdefault(v0i, []).append((v1i, e.index))

                if len(out_edges) < 5:
                    continue

                used_he: set[tuple[int, int]] = set()
                loops_found: list[tuple[list[int], set[int]]] = []
                for start_v, nbrs in out_edges.items():
                    for nxt_v, ei in nbrs:
                        if (start_v, nxt_v) in used_he:
                            continue
                        chain_v = [start_v]
                        chain_e = {ei}
                        used_he.add((start_v, nxt_v))
                        prev_v, cur_v = start_v, nxt_v
                        closed = False
                        for _ in range(len(out_edges) + 2):
                            if cur_v == start_v:
                                closed = True
                                break
                            chain_v.append(cur_v)
                            cands = [
                                (nv, nei) for nv, nei in out_edges.get(cur_v, ())
                                if (cur_v, nv) not in used_he
                            ]
                            if not cands:
                                break
                            if len(cands) == 1:
                                chosen = cands[0]
                            else:
                                # Pick minimum-turn continuation in 2D patch plane
                                p_prev = bm.verts[prev_v].co
                                p_cur = bm.verts[cur_v].co
                                d_in = Vector(((p_cur - p_prev).dot(u_ax), (p_cur - p_prev).dot(v_ax)))
                                if d_in.length > 1e-9:
                                    d_in.normalize()
                                chosen = max(
                                    cands,
                                    key=lambda item: float(
                                        d_in.dot(
                                            Vector((
                                                (bm.verts[item[0]].co - p_cur).dot(u_ax),
                                                (bm.verts[item[0]].co - p_cur).dot(v_ax),
                                            )).normalized()
                                        )
                                    )
                                    if (bm.verts[item[0]].co - p_cur).length > 1e-9
                                    else -2.0,
                                )
                            used_he.add((cur_v, chosen[0]))
                            chain_e.add(chosen[1])
                            prev_v, cur_v = cur_v, chosen[0]
                        if closed and len(chain_v) >= 5:
                            loops_found.append((chain_v, chain_e))

                # 3. Classify loops on this planar patch: inspect ONLY true inner cutout/hole rim loops
                #    AND concave recessed pocket-floor loops (skipping convex outer silhouettes of curved
                #    solid bodies like banana magazines, tapered BCGs, or ergonomic stock flanks!).
                def _shoelace_area_2d(pts_l) -> float:
                    acc = 0.0
                    nl = len(pts_l)
                    for k in range(nl):
                        x0, y0 = pts_l[k]
                        x1, y1 = pts_l[(k + 1) % nl]
                        acc += x0 * y1 - x1 * y0
                    return 0.5 * acc

                loop_meta: list[tuple[list[int], set[int], list[tuple[float, float]], float]] = []
                for chain_v, chain_e_set in loops_found:
                    max_plane_dev = max(abs(float((bm.verts[vi].co - c_ref).dot(n_p))) for vi in chain_v)
                    if max_plane_dev > 0.0004:
                        continue
                    pts2d = [
                        (float((bm.verts[vi].co - c_ref).dot(u_ax)), float((bm.verts[vi].co - c_ref).dot(v_ax)))
                        for vi in chain_v
                    ]
                    loop_meta.append((chain_v, chain_e_set, pts2d, _shoelace_area_2d(pts2d)))

                if not loop_meta:
                    continue
                outer_idx = max(range(len(loop_meta)), key=lambda k: abs(loop_meta[k][3]))
                outer_sign = 1.0 if loop_meta[outer_idx][3] >= 0.0 else -1.0

                for l_idx, (chain_v, chain_e_set, pts2d, l_area) in enumerate(loop_meta):
                    is_inner_cutout = (len(loop_meta) >= 2 and l_idx != outer_idx and (l_area * outer_sign) < 0.0)
                    if not is_inner_cutout:
                        # Check whether this outer loop borders a concave recessed pocket floor
                        # (adjacent wall faces rise UP toward +n_p instead of dropping away toward -n_p)
                        concave_votes = 0
                        convex_votes = 0
                        for ei in chain_e_set:
                            ed = bm.edges[ei]
                            if len(ed.link_faces) != 2:
                                continue
                            f_in = ed.link_faces[0] if face_patch[ed.link_faces[0].index] == pid else ed.link_faces[1]
                            f_out = ed.link_faces[1] if f_in == ed.link_faces[0] else ed.link_faces[0]
                            dz_out = float((f_out.calc_center_median() - f_in.calc_center_median()).dot(n_p))
                            if dz_out > 0.0001:
                                concave_votes += 1
                            elif dz_out < -0.0001:
                                convex_votes += 1
                        if concave_votes <= convex_votes:
                            continue

                    # Remove zero-length consecutive duplicates
                    clean_v: list[int] = []
                    clean_p: list[tuple[float, float]] = []
                    for vi, pt in zip(chain_v, pts2d):
                        if not clean_p or math.hypot(pt[0] - clean_p[-1][0], pt[1] - clean_p[-1][1]) > 1e-6:
                            clean_v.append(vi)
                            clean_p.append(pt)
                    if len(clean_p) >= 2 and math.hypot(clean_p[0][0] - clean_p[-1][0], clean_p[0][1] - clean_p[-1][1]) <= 1e-6:
                        clean_v.pop()
                        clean_p.pop()
                    if len(clean_p) < 5:
                        continue

                    # Collapse strictly collinear intermediate vertices (|turn| <= 1.5 deg)
                    def _turn_deg(p_a, p_b, p_c) -> float:
                        dx1, dy1 = p_b[0] - p_a[0], p_b[1] - p_a[1]
                        dx2, dy2 = p_c[0] - p_b[0], p_c[1] - p_b[1]
                        l1 = math.hypot(dx1, dy1)
                        l2 = math.hypot(dx2, dy2)
                        if l1 < 1e-9 or l2 < 1e-9:
                            return 0.0
                        ux1, uy1 = dx1 / l1, dy1 / l1
                        ux2, uy2 = dx2 / l2, dy2 / l2
                        cross = ux1 * uy2 - uy1 * ux2
                        dot = max(-1.0, min(1.0, ux1 * ux2 + uy1 * uy2))
                        return math.degrees(math.atan2(cross, dot))

                    simp_v: list[int] = []
                    simp_p: list[tuple[float, float]] = []
                    m_raw = len(clean_p)
                    for i in range(m_raw):
                        t = _turn_deg(clean_p[(i - 1) % m_raw], clean_p[i], clean_p[(i + 1) % m_raw])
                        if abs(t) > 1.5:
                            simp_v.append(clean_v[i])
                            simp_p.append(clean_p[i])
                    m = len(simp_p)
                    if m < 4:
                        continue

                    us = [p[0] for p in simp_p]
                    vs = [p[1] for p in simp_p]
                    loop_w = max(us) - min(us)
                    loop_h = max(vs) - min(vs)
                    seg_lens = [
                        math.hypot(simp_p[(i + 1) % m][0] - simp_p[i][0], simp_p[(i + 1) % m][1] - simp_p[i][1])
                        for i in range(m)
                    ]
                    perim = sum(seg_lens)
                    if perim < 0.008 or max(loop_w, loop_h) < 0.003:
                        continue

                    turns = [
                        _turn_deg(simp_p[(i - 1) % m], simp_p[i], simp_p[(i + 1) % m])
                        for i in range(m)
                    ]
                    # Skip pure uniform circles/ovals (no straight runs)
                    min_seg = max(min(seg_lens), 1e-7)
                    max_seg = max(seg_lens)
                    all_same_sign = all(t > 0 for t in turns) or all(t < 0 for t in turns)
                    if m >= 8 and all_same_sign and (max_seg / min_seg) < 1.65 and max(abs(t) for t in turns) < 38.0:
                        continue

                    # Identify straight-run separator edges
                    max_span = max(loop_w, loop_h)
                    min_span = min(loop_w, loop_h)
                    is_straight = []
                    for i in range(m):
                        sl = seg_lens[i]
                        adj_min = min(seg_lens[(i - 1) % m], seg_lens[(i + 1) % m])
                        cond_long = sl >= max(0.0020, 0.12 * max_span)
                        cond_rel = (sl >= 0.0014) and (sl >= 2.1 * max(adj_min, 1e-7)) and (sl >= 0.05 * max(min_span, 1e-6))
                        is_straight.append(cond_long or cond_rel)

                    straight_idxs = [i for i, flag in enumerate(is_straight) if flag]
                    if not straight_idxs:
                        continue

                    # Segment vertices between consecutive straight runs into corner turn groups
                    first_s = straight_idxs[0]
                    order = [(first_s + 1 + k) % m for k in range(m)]
                    raw_groups: list[list[int]] = []
                    cur_g: list[int] = []
                    for idx_v in order:
                        cur_g.append(idx_v)
                        if is_straight[idx_v]:
                            raw_groups.append(cur_g)
                            cur_g = []
                    if cur_g:
                        raw_groups.append(cur_g)

                    # Split any group on turn-sign reversal
                    corner_groups: list[dict] = []
                    for rg in raw_groups:
                        sub: list[int] = []
                        for idx_v in rg:
                            if sub and (turns[idx_v] * turns[sub[-1]] < 0.0):
                                corner_groups.append({"idxs": sub})
                                sub = [idx_v]
                            else:
                                sub.append(idx_v)
                        if sub:
                            corner_groups.append({"idxs": sub})

                    corners_90: list[dict] = []
                    for cg in corner_groups:
                        idxs = cg["idxs"]
                        g_turns = [abs(turns[k]) for k in idxs]
                        sum_t = sum(g_turns)
                        arc_len = sum(seg_lens[idxs[k]] for k in range(len(idxs) - 1)) if len(idxs) >= 2 else 0.0
                        cg["turns"] = g_turns
                        cg["sum_turn"] = sum_t
                        cg["verts"] = [simp_v[k] for k in idxs]
                        cg["segs"] = max(0, len(idxs) - 1)
                        cg["est_radius"] = (arc_len / math.radians(max(sum_t, 1.0))) if arc_len > 1e-7 else 0.0
                        if 60.0 <= sum_t <= 120.0:
                            corners_90.append(cg)
                        elif 150.0 <= sum_t <= 210.0 and len(idxs) >= 3:
                            # Also validate semicircular stadium/KeyMod end smoothness
                            mx_t = max(g_turns)
                            int_t = g_turns[1:-1] if len(g_turns) >= 4 else g_turns
                            ratio_t = max(
                                mx_t / max(min(g_turns), 1e-3),
                                max(int_t) / max(min(int_t), 1e-3),
                            )
                            if mx_t > float(max_corner_step_deg) or ratio_t > float(max_step_angle_ratio):
                                obj_issues.append(
                                    f"chopped 180-deg slot arc (segs={cg['segs']}, max_step={mx_t:.1f}deg, ratio={ratio_t:.2f}x)"
                                )

                    if not corners_90:
                        continue

                    def _is_crisp_90(cg) -> bool:
                        return len(cg["verts"]) == 1 and 75.0 <= cg["turns"][0] <= 105.0

                    def _is_equal_45_chamfer(cg) -> bool:
                        return (
                            len(cg["verts"]) == 2
                            and 41.0 <= cg["turns"][0] <= 49.0
                            and 41.0 <= cg["turns"][1] <= 49.0
                        )

                    def _is_self_rounded(cg, *, has_multi_vert_sibling: bool = False) -> bool:
                        if len(cg["verts"]) >= 3:
                            return True
                        if len(cg["verts"]) == 2:
                            mx_t = max(cg["turns"])
                            mn_t = max(min(cg["turns"]), 1e-3)
                            skew_lim = 1.35 if has_multi_vert_sibling else 1.85
                            return (mx_t / mn_t) > skew_lim
                        return False

                    has_multi_vert = any(len(cg["verts"]) >= 3 for cg in corners_90)
                    any_rounded = any(_is_self_rounded(cg, has_multi_vert_sibling=has_multi_vert) for cg in corners_90)
                    if not any_rounded:
                        continue

                    # Symmetric D-shape / arched sill exemption (2 crisp 90-deg + 2 rounded corners)
                    n_crisp = sum(1 for cg in corners_90 if _is_crisp_90(cg))
                    n_self_rnd = sum(1 for cg in corners_90 if _is_self_rounded(cg, has_multi_vert_sibling=has_multi_vert))
                    is_symmetric_d_arch = (len(corners_90) == 4 and n_crisp == 2 and n_self_rnd == 2)

                    checked_rounded: list[dict] = []
                    for cg in corners_90:
                        if is_symmetric_d_arch and _is_crisp_90(cg):
                            continue
                        if _is_equal_45_chamfer(cg) and n_self_rnd == 0:
                            continue
                        checked_rounded.append(cg)
                        g_turns = cg["turns"]
                        segs = cg["segs"]
                        mx_t = max(g_turns)
                        mn_t = max(min(g_turns), 1e-3)
                        raw_ratio = mx_t / mn_t
                        int_t = g_turns[1:-1] if len(g_turns) >= 4 else g_turns
                        int_ratio = max(int_t) / max(min(int_t), 1e-3)
                        eff_ratio = max(raw_ratio, int_ratio)

                        if segs < int(min_fillet_arc_segs):
                            obj_issues.append(
                                f"chopped rounded cutout corner (segs={segs} < {min_fillet_arc_segs}, turns={[round(x, 1) for x in g_turns]})"
                            )
                        elif mx_t > float(max_corner_step_deg):
                            obj_issues.append(
                                f"coarse rounded cutout corner (max_step={mx_t:.1f}deg > {max_corner_step_deg:.0f}deg, segs={segs})"
                            )
                        elif eff_ratio > float(max_step_angle_ratio):
                            obj_issues.append(
                                f"uneven rounded cutout corner steps (max/min={eff_ratio:.2f}x > {max_step_angle_ratio:.1f}x, turns={[round(x, 1) for x in g_turns]})"
                            )

                        # Check smooth interior fillet wall edges marked sharp (`not e.smooth`)
                        if len(cg["verts"]) >= 3:
                            for k_in in range(1, len(cg["verts"]) - 1):
                                if g_turns[k_in] > 32.0:
                                    continue
                                bm_v = bm.verts[cg["verts"][k_in]]
                                for we in bm_v.link_edges:
                                    if we.index in chain_e_set or len(we.link_faces) != 2:
                                        continue
                                    f0, f1 = we.link_faces[0], we.link_faces[1]
                                    if face_patch[f0.index] == pid or face_patch[f1.index] == pid:
                                        continue
                                    wdih = _edge_dihedral_deg(we)
                                    if 4.0 <= wdih <= 32.0 and not we.smooth:
                                        obj_issues.append(
                                            f"hard sharp crease inside smooth interior corner fillet (dihedral={wdih:.1f}deg <= 32deg, e.smooth=False)"
                                        )
                                        break

                    # 4-corner radius CV check (respecting bilateral / keyhole pair symmetry)
                    if len(checked_rounded) == 4 and all(c["est_radius"] > 1e-5 for c in checked_rounded):
                        radii = [c["est_radius"] for c in checked_rounded]
                        mean_r = sum(radii) / 4.0
                        std_r = math.sqrt(sum((r - mean_r) ** 2 for r in radii) / 4.0)
                        cv = std_r / max(mean_r, 1e-9)
                        if cv > float(max_arc_radius_cv):
                            is_bilateral_sym = any(
                                (abs(radii[a] - radii[b]) / max(0.5 * (radii[a] + radii[b]), 1e-7) <= 0.25)
                                and (abs(radii[c] - radii[d]) / max(0.5 * (radii[c] + radii[d]), 1e-7) <= 0.25)
                                for (a, b), (c, d) in (((0, 1), (2, 3)), ((1, 2), (3, 0)), ((0, 2), (1, 3)))
                            )
                            if not is_bilateral_sym:
                                obj_issues.append(
                                    f"inconsistent 4-corner fillet radii CV={cv:.2f} > {max_arc_radius_cv:.2f} "
                                    f"(R_mm={[round(r * 1000.0, 2) for r in radii]})"
                                )
        finally:
            bm.free()

        if obj_issues:
            # Deduplicate summary while reporting total count cleanly
            uniq = list(dict.fromkeys(obj_issues))
            sample = "; ".join(uniq[:3])
            more = f" (+{len(obj_issues) - min(3, len(uniq))} more)" if len(obj_issues) > 3 else ""
            violations.append(
                f"CORNER FILLET CONSISTENCY FAILURE on '{ob.name}': {sample}{more} — "
                f"author uniform rounded cutouts via vflib.quadflow.consistent_rounded_cutout_2d + offset_closed_poly_2d!"
            )

    return violations


def audit_boss_host_containment(
    objs,
    *,
    max_overhang_m: float = 0.0005,
    min_boss_segs: int = 10,
    max_boss_to_host_ratio: float = 1.55,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching cylindrical/revolved bosses AND mounted gusset ribs
    that overhang their planar mounting host block face by `> max_overhang_m` (default `0.5 mm`).

    Detects:
      1. Circular cylindrical/revolved bosses (`>= 10`-vert ring, `R >= 2 mm`, radial dev `< 1.5%`)
         intra-object and inter-object against planar host faces (`|n_host . A| >= 0.96`,
         boss center inside host 2D bounds, `boss_diam <= 1.55 * host_min_span`).
      2. Overhanging flat gusset ribs/blocks mounted on narrower host web faces into open air.

    Exempts intentional wide heads on narrow stems (`> 1.55x`, e.g. tables, lamps, suppressors),
    circular/cylindrical hosts, organic/glass/neon, and `vf_allow_boss_overhang=True`.
    """
    from collections import deque

    eligible = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not bool(o.get("vf_allow_boss_overhang"))
    ]
    if not eligible:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []
    bms: dict[str, bmesh.types.BMesh] = {}
    islands_map: dict[str, list[dict]] = {}
    host_patches: list[dict] = []
    boss_rings: list[dict] = []

    try:
        for ob in eligible:
            bm = _world_bmesh(ob, evaluated=False)
            bms[ob.name] = bm
            vert_isl, isls = _connected_islands_data(bm)
            islands_map[ob.name] = isls

            # 1) Extract planar host patches per island
            n_faces = len(bm.faces)
            face_patch = [-1] * n_faces
            for f in bm.faces:
                if face_patch[f.index] != -1 or f.normal.length < 0.5:
                    continue
                gi = vert_isl[f.verts[0].index]
                pid = f.index
                q = deque([f])
                face_patch[f.index] = pid
                pfaces = [f]
                while q:
                    cf = q.popleft()
                    for e in cf.edges:
                        if len(e.link_faces) != 2:
                            continue
                        nf = e.link_faces[0] if e.link_faces[1] == cf else e.link_faces[1]
                        if face_patch[nf.index] != -1 or nf.normal.length < 0.5:
                            continue
                        if vert_isl[nf.verts[0].index] != gi:
                            continue
                        if _edge_dihedral_deg(e) <= 2.0:
                            face_patch[nf.index] = pid
                            pfaces.append(nf)
                            q.append(nf)

                area_sum = sum(max(float(pf.calc_area()), 0.0) for pf in pfaces)
                if area_sum < 2e-5:
                    continue
                n_sum = Vector((0.0, 0.0, 0.0))
                pvert_ids: set[int] = set()
                for pf in pfaces:
                    n_sum += pf.normal * max(float(pf.calc_area()), 1e-9)
                    for v in pf.verts:
                        pvert_ids.add(v.index)
                if n_sum.length < 1e-9 or len(pvert_ids) < 3:
                    continue
                n_h = n_sum.normalized()
                u_h, v_h = _ortho_basis_for_plane(n_h)
                pts3 = [bm.verts[vi].co for vi in pvert_ids]
                c_h = sum(pts3, Vector((0.0, 0.0, 0.0))) / float(len(pts3))
                us = [float((p - c_h).dot(u_h)) for p in pts3]
                vs = [float((p - c_h).dot(v_h)) for p in pts3]
                u_min, u_max = min(us), max(us)
                v_min, v_max = min(vs), max(vs)
                host_w = u_max - u_min
                host_h = v_max - v_min
                if min(host_w, host_h) < 0.004:
                    continue

                # Check if host patch itself is circular (e.g. round barrel end or cylinder cap)
                is_circular_host = False
                if len(pvert_ids) >= int(min_boss_segs):
                    # Check outer boundary vertices of patch
                    p_set = {pf.index for pf in pfaces}
                    b_verts: set[int] = set()
                    for pf in pfaces:
                        for e in pf.edges:
                            if len(e.link_faces) != 2 or any(lf.index not in p_set for lf in e.link_faces):
                                b_verts.add(e.verts[0].index)
                                b_verts.add(e.verts[1].index)
                    if len(b_verts) >= int(min_boss_segs):
                        b_u = [float((bm.verts[vi].co - c_h).dot(u_h)) for vi in b_verts]
                        b_v = [float((bm.verts[vi].co - c_h).dot(v_h)) for vi in b_verts]
                        cu0 = 0.5 * (min(b_u) + max(b_u))
                        cv0 = 0.5 * (min(b_v) + max(b_v))
                        rs = [math.hypot(bu - cu0, bv - cv0) for bu, bv in zip(b_u, b_v)]
                        rmean = sum(rs) / len(rs)
                        if rmean >= 0.002 and (max(abs(r - rmean) for r in rs) / rmean) < 0.03:
                            is_circular_host = True

                host_patches.append({
                    "ob": ob.name,
                    "isl_id": gi,
                    "c_h": c_h,
                    "n_h": n_h,
                    "u_h": u_h,
                    "v_h": v_h,
                    "u_min": u_min,
                    "u_max": u_max,
                    "v_min": v_min,
                    "v_max": v_max,
                    "host_w": host_w,
                    "host_h": host_h,
                    "host_min_span": min(host_w, host_h),
                    "is_circular": is_circular_host,
                    "area": area_sum,
                    "pts3": pts3,
                })

            # 2) Extract circular cylindrical/revolved boss rings (`>= 10` verts, `R >= 2 mm`, radial dev < 1.5%)
            # Candidate ring edges: crease/cap rim edges (dihedral >= 20 deg) OR smooth cylinder-cross edges
            # perpendicular to smooth curved cylinder sides (4..40 deg).
            cyl_side_verts: set[int] = set()
            for e in bm.edges:
                if len(e.link_faces) == 2:
                    d = _edge_dihedral_deg(e)
                    if 4.0 <= d <= 40.0:
                        cyl_side_verts.add(e.verts[0].index)
                        cyl_side_verts.add(e.verts[1].index)

            ring_adj: dict[int, list[int]] = {}
            for e in bm.edges:
                if len(e.link_faces) != 2:
                    continue
                d = _edge_dihedral_deg(e)
                v0i, v1i = e.verts[0].index, e.verts[1].index
                if d >= 20.0 or (v0i in cyl_side_verts and v1i in cyl_side_verts and d < 4.0):
                    ring_adj.setdefault(v0i, []).append(v1i)
                    ring_adj.setdefault(v1i, []).append(v0i)

            # Extract closed simple cycles from ring chains (forbidding >=60-deg turns so longitudinal
            # cylinder edges never hijack circumferential rings!)
            visited_ring_edges: set[tuple[int, int]] = set()
            tried_starts: set[tuple[int, int]] = set()
            seen_ring_sigs: set[tuple] = set()
            for start_v, nbrs in ring_adj.items():
                for nxt_v in nbrs:
                    ek = (min(start_v, nxt_v), max(start_v, nxt_v))
                    if ek in visited_ring_edges or ek in tried_starts:
                        continue
                    tried_starts.add(ek)
                    path = [start_v, nxt_v]
                    path_edges = {ek}
                    closed = False
                    for _ in range(96):
                        cur = path[-1]
                        prev = path[-2]
                        d_in = bm.verts[cur].co - bm.verts[prev].co
                        if d_in.length < 1e-9:
                            break
                        d_in.normalize()
                        if len(path) >= 3:
                            p0, p1, p2 = bm.verts[path[0]].co, bm.verts[path[1]].co, bm.verts[path[2]].co
                            pl_n = (p1 - p0).cross(p2 - p1)
                            pl_n = pl_n.normalized() if pl_n.length > 1e-9 else None
                        else:
                            pl_n = None

                        cands = []
                        can_close = False
                        for nv in ring_adj.get(cur, ()):
                            if nv == prev:
                                continue
                            d_out = bm.verts[nv].co - bm.verts[cur].co
                            if d_out.length < 1e-9:
                                continue
                            d_out_n = d_out.normalized()
                            dot_turn = float(d_in.dot(d_out_n))
                            if dot_turn < 0.50:  # Reject >60 deg turns (prevents axial->ring jumps)
                                continue
                            if nv == start_v:
                                if len(path) >= int(min_boss_segs):
                                    can_close = True
                                continue
                            nek = (min(cur, nv), max(cur, nv))
                            if nek in visited_ring_edges or nek in path_edges:
                                continue
                            sc = dot_turn
                            if pl_n is not None:
                                sc -= 5.0 * abs(float(d_out_n.dot(pl_n)))
                            cands.append((sc, nv, nek))

                        if can_close:
                            closed = True
                            break
                        if not cands:
                            break
                        cands.sort(key=lambda it: it[0], reverse=True)
                        _best_sc, pick, pick_ek = cands[0]
                        path_edges.add(pick_ek)
                        path.append(pick)

                    if not closed or len(path) < int(min_boss_segs):
                        continue
                    visited_ring_edges.update(path_edges)
                    pts = [bm.verts[vi].co for vi in path]
                    c_r = sum(pts, Vector((0.0, 0.0, 0.0))) / float(len(pts))
                    # Fit plane normal via Newell's method
                    ax = Vector((0.0, 0.0, 0.0))
                    np_r = len(pts)
                    for k in range(np_r):
                        a_v = pts[k] - c_r
                        b_v = pts[(k + 1) % np_r] - c_r
                        ax += a_v.cross(b_v)
                    if ax.length < 1e-10:
                        continue
                    ax.normalize()
                    # Check planarity <= 0.4 mm
                    if max(abs(float((p - c_r).dot(ax))) for p in pts) > 0.0004:
                        continue
                    # Radial uniformity < 1.5% and R >= 2 mm
                    rs = [((p - c_r) - ax * float((p - c_r).dot(ax))).length for p in pts]
                    r_mean = sum(rs) / len(rs)
                    if r_mean < 0.002:
                        continue
                    if (max(abs(r - r_mean) for r in rs) / r_mean) >= 0.015:
                        continue
                    # Verify full 360-deg coverage (>= 300 deg)
                    u_r, v_r = _ortho_basis_for_plane(ax)
                    angs = sorted(math.atan2(float((p - c_r).dot(v_r)), float((p - c_r).dot(u_r))) for p in pts)
                    max_gap = max(
                        [(angs[(k + 1) % len(angs)] - angs[k]) % (2.0 * math.pi) for k in range(len(angs))]
                    )
                    if (2.0 * math.pi - max_gap) < math.radians(300.0):
                        continue

                    gi = vert_isl[path[0]]
                    sig = (
                        ob.name, gi,
                        round(c_r.x, 4), round(c_r.y, 4), round(c_r.z, 4),
                        round(r_mean, 4),
                    )
                    if sig in seen_ring_sigs:
                        continue
                    seen_ring_sigs.add(sig)
                    boss_rings.append({
                        "ob": ob.name,
                        "isl_id": gi,
                        "c": c_r,
                        "axis": ax,
                        "r": r_mean,
                        "n_verts": len(path),
                        "vert_ids": list(path),
                    })

        # 3) Match each detected circular boss ring against all planar mounting host patches
        reported_boss_keys: set[tuple[str, str, int]] = set()
        for ring in boss_rings:
            b_ob = ring["ob"]
            b_isl = ring["isl_id"]
            c_r = ring["c"]
            ax = ring["axis"]
            r_b = ring["r"]
            diam_b = 2.0 * r_b
            isl_data = islands_map[b_ob][b_isl]
            bm_b = bms[b_ob]
            isl_v_pts = [bm_b.verts[vi].co for vi in isl_data["verts"]]

            for hp in host_patches:
                if hp["is_circular"]:
                    continue
                h_ob = hp["ob"]
                h_isl = hp["isl_id"]
                n_h = hp["n_h"]
                if abs(float(n_h.dot(ax))) < 0.96:
                    continue
                c_h = hp["c_h"]
                u_h, v_h = hp["u_h"], hp["v_h"]

                # Same-island guard: skip if host patch IS the boss's own cap or lies entirely inside boss cylinder
                if h_ob == b_ob and h_isl == b_isl:
                    if all(
                        ((p - c_r) - n_h * float((p - c_r).dot(n_h))).length <= r_b * 1.06
                        for p in hp["pts3"]
                    ):
                        continue

                # Check axial proximity: boss ring or boss island base sits within [-4 mm, +2 mm] of host plane
                # and protrudes outward along +n_h
                ring_t = float((c_r - c_h).dot(n_h))
                if not (-0.004 <= ring_t <= 0.012):
                    continue
                if h_ob == b_ob and h_isl == b_isl:
                    # Welded boss on same island: ring itself must sit right at base plane [-4, +2] mm
                    if not (-0.004 <= ring_t <= 0.002):
                        continue
                    # Concave cutout/bore guard: a real protruding boss has cylindrical wall faces pointing
                    # OUTWARD radially away from `c_r` AND extending outward along `+n_h` (>= 0.8 mm), whereas
                    # a circular hole/barrel bore has wall normals pointing INWARD toward `c_r`!
                    r_vids = set(ring.get("vert_ids") or ())
                    rad_dots: list[float] = []
                    max_out_n = -1e9
                    for vi in r_vids:
                        bv = bm_b.verts[vi]
                        for le in bv.link_edges:
                            ov = le.other_vert(bv)
                            if ov.index in r_vids:
                                continue
                            dn = float((ov.co - bv.co).dot(n_h))
                            if dn > max_out_n:
                                max_out_n = dn
                        for lf in bv.link_faces:
                            if lf.normal.length < 1e-8 or abs(float(lf.normal.dot(ax))) > 0.45:
                                continue
                            fc = lf.calc_center_median()
                            rad = (fc - c_r) - ax * float((fc - c_r).dot(ax))
                            if rad.length > 1e-6:
                                rad_dots.append(float(lf.normal.dot(rad.normalized())))
                    if max_out_n < 0.0008:
                        continue
                    if rad_dots and (sum(rad_dots) / len(rad_dots)) < -0.25:
                        continue
                else:
                    t_vals = [float((p - c_h).dot(n_h)) for p in isl_v_pts]
                    t_min, t_max = min(t_vals), max(t_vals)
                    # Boss must protrude in +n_h by >= 1 mm and base must seat within [-4, +2] mm of host plane
                    if t_max < 0.001 or not (-0.004 <= t_min <= 0.002):
                        continue

                # Boss center must lie inside host 2D bounds
                cu = float((c_r - c_h).dot(u_h))
                cv = float((c_r - c_h).dot(v_h))
                if not (hp["u_min"] <= cu <= hp["u_max"] and hp["v_min"] <= cv <= hp["v_max"]):
                    continue

                # Occluded internal-bulkhead guard: if another outward-facing host patch on the SAME object
                # lies STRICTLY IN FRONT of `hp` along +n_h (between `hp` and the boss tip) and covers `c_r`,
                # then `hp` is a buried internal wall (e.g. receiver rear seal block behind outer cheek) — skip!
                if h_ob == b_ob and h_isl != b_isl:
                    occluded_by_outer = False
                    for hp2 in host_patches:
                        if hp2 is hp or hp2["ob"] != h_ob or hp2["isl_id"] == b_isl or hp2["is_circular"]:
                            continue
                        if float(hp2["n_h"].dot(n_h)) < 0.96:
                            continue
                        dn_front = float((hp2["c_h"] - c_h).dot(n_h))
                        if not (0.0004 <= dn_front <= 0.0045):
                            continue
                        cu2 = float((c_r - hp2["c_h"]).dot(hp2["u_h"]))
                        cv2 = float((c_r - hp2["c_h"]).dot(hp2["v_h"]))
                        if hp2["u_min"] <= cu2 <= hp2["u_max"] and hp2["v_min"] <= cv2 <= hp2["v_max"]:
                            occluded_by_outer = True
                            break
                    if occluded_by_outer:
                        continue

                # Wide-head-on-narrow-stem exemption (> 1.55x)
                host_min = hp["host_min_span"]
                if host_min <= 1e-6 or diam_b > float(max_boss_to_host_ratio) * host_min:
                    continue

                ov_u = max(0.0, hp["u_min"] - (cu - r_b), (cu + r_b) - hp["u_max"])
                ov_v = max(0.0, hp["v_min"] - (cv - r_b), (cv + r_b) - hp["v_max"])
                overhang = max(ov_u, ov_v)
                if overhang > float(max_overhang_m):
                    # Backed-by-solid check: if every overhanging rim point of this circular boss/button
                    # is backed within <= 2.0 mm along -n_h by another solid island of the assembly
                    # (e.g. a 11.8 mm brass button on a 10 mm tapered strap backed directly by the hatband!),
                    # it is NOT overhanging into open air — exempt without needing blanket vf_allow_boss_overhang!
                    overhang_pts = []
                    for vi_r in (ring.get("vert_ids") or ()):
                        pr = bm_b.verts[vi_r].co
                        pu = float((pr - c_h).dot(u_h))
                        pv = float((pr - c_h).dot(v_h))
                        if (
                            pu < hp["u_min"] - float(max_overhang_m)
                            or pu > hp["u_max"] + float(max_overhang_m)
                            or pv < hp["v_min"] - float(max_overhang_m)
                            or pv > hp["v_max"] + float(max_overhang_m)
                        ):
                            overhang_pts.append(pr)
                    if overhang_pts:
                        backed_all = True
                        # Check whether overhanging rim points are backed by:
                        # (a) another solid island within <= 3.5 mm along -n_h (e.g. hatband behind strap), OR
                        # (b) neighboring smooth curved faces of the SAME host island `h_isl` (e.g. a curved
                        #     cylindrical strap whose single flat 5-deg segment is narrower than the button,
                        #     while adjacent strap segments seamlessly back the button rim!)
                        cand_bvhs = []
                        host_self_bvh = _bvh_from_island(bms[h_ob], islands_map[h_ob][h_isl]["faces"])
                        if host_self_bvh is not None:
                            cand_bvhs.append((True, host_self_bvh))
                        for _o_nm, _o_bm in bms.items():
                            for _k_isl, _k_dat in enumerate(islands_map[_o_nm]):
                                if (_o_nm == b_ob and _k_isl == b_isl) or (_o_nm == h_ob and _k_isl == h_isl):
                                    continue
                                if (
                                    c_r.x + r_b + 0.006 < _k_dat["lo"].x or _k_dat["hi"].x + 0.006 < c_r.x - r_b
                                    or c_r.y + r_b + 0.006 < _k_dat["lo"].y or _k_dat["hi"].y + 0.006 < c_r.y - r_b
                                    or c_r.z + r_b + 0.006 < _k_dat["lo"].z or _k_dat["hi"].z + 0.006 < c_r.z - r_b
                                ):
                                    continue
                                _kb = _bvh_from_island(_o_bm, _k_dat["faces"])
                                if _kb is not None:
                                    cand_bvhs.append((False, _kb))
                        if cand_bvhs:
                            for op in overhang_pts:
                                # Project point onto host plane, then cast <= 3.5 mm inward along -n_h
                                op_plane = op - n_h * float((op - c_h).dot(n_h))
                                pt_backed = False
                                for is_self_host, cb in cand_bvhs:
                                    # Real "backed by solid" requires the overhanging rim to sit flush
                                    # (<= 1.8 mm self-host chord / <= 1.5 mm adjacent solid) — NEVER hovering
                                    # 2.5-7.0 mm in mid-air above a band behind a narrower strap!
                                    max_back_d = 0.0018 if is_self_host else 0.0015
                                    loc_bk, _nbk, _ibk, d_bk = cb.ray_cast(op_plane + n_h * 0.0005, -n_h, max_back_d)
                                    if loc_bk is not None and d_bk is not None and d_bk <= max_back_d:
                                        pt_backed = True
                                        break
                                    if _is_point_strictly_inside_bvh(op_plane - n_h * 0.0005, cb):
                                        pt_backed = True
                                        break
                                if not pt_backed:
                                    backed_all = False
                                    break
                        else:
                            backed_all = False
                        if backed_all:
                            continue

                    rkey = (b_ob, h_ob, b_isl)
                    if rkey in reported_boss_keys:
                        continue
                    reported_boss_keys.add(rkey)
                    pair_label = f"'{b_ob}' (isl {b_isl}) on '{h_ob}'" if b_ob != h_ob else f"'{b_ob}' (boss isl {b_isl} on host isl {h_isl})"
                    violations.append(
                        f"BOSS OVERHANG FAILURE: circular boss on {pair_label} "
                        f"(R={r_b * 1000.0:.2f} mm / OD={diam_b * 1000.0:.2f} mm) overhangs planar host face "
                        f"({hp['host_w'] * 1000.0:.1f}x{hp['host_h'] * 1000.0:.1f} mm) by +{overhang * 1000.0:.2f} mm "
                        f"(limit {max_overhang_m * 1000.0:.2f} mm) — clamp via vflib.quadflow.clamp_boss_radius_to_host_face!"
                    )

        # 4) Overhanging flat gusset ribs / mounted blocks on narrower web faces (intra-object)
        boss_isl_keys = {(r["ob"], r["isl_id"]) for r in boss_rings}
        for ob in eligible:
            if bool(ob.get("vf_arch_role")):
                continue
            isls = islands_map[ob.name]
            if len(isls) < 2:
                continue
            bm = bms[ob.name]
            isl_bvhs = [_bvh_from_island(bm, it["faces"]) for it in isls]
            for i_idx, rib in enumerate(isls):
                if (ob.name, i_idx) in boss_isl_keys:
                    continue
                if len(rib["verts"]) > 128 or len(rib["verts"]) < 8:
                    continue
                # Euler characteristic genus guard: skip closed wrap-around hollow collars/keepers
                # (genus g >= 1 -> V - E + F <= 0), keeping solid gusset ribs (g == 0 -> V-E+F == 2) 100% strict!
                r_faces = [bm.faces[fi] for fi in rib["faces"] if 0 <= fi < len(bm.faces)]
                r_edge_ids = {e.index for f in r_faces for e in f.edges}
                euler_chi = len(rib["verts"]) - len(r_edge_ids) + len(r_faces)
                if euler_chi <= 0:
                    continue
                rd = rib["dims"]
                if min(rd.x, rd.y, rd.z) > 0.015 or max(rd.x, rd.y, rd.z) > 0.12:
                    continue
                bvh_r = isl_bvhs[i_idx]
                if bvh_r is None:
                    continue
                # Find which sibling islands this rib physically contacts
                touching = []
                for j_idx, host in enumerate(isls):
                    if j_idx == i_idx or isl_bvhs[j_idx] is None:
                        continue
                    if (
                        rib["hi"].x + 0.002 < host["lo"].x or host["hi"].x + 0.002 < rib["lo"].x
                        or rib["hi"].y + 0.002 < host["lo"].y or host["hi"].y + 0.002 < rib["lo"].y
                        or rib["hi"].z + 0.002 < host["lo"].z or host["hi"].z + 0.002 < rib["lo"].z
                    ):
                        continue
                    if bvh_r.overlap(isl_bvhs[j_idx]):
                        touching.append(j_idx)
                # Evaluate ribs/gusset blocks against the combined envelope of ALL sibling islands they contact
                # (catches ribs overhanging a narrower web even when their overhanging tips brush cheek rails!)
                if not touching:
                    continue
                if all((ob.name, hi_idx) in boss_isl_keys for hi_idx in touching):
                    continue
                rib_vol = max(rd.x * rd.y * rd.z, 1e-12)
                host_vols = sum(
                    max(isls[hi_idx]["dims"].x * isls[hi_idx]["dims"].y * isls[hi_idx]["dims"].z, 1e-12)
                    for hi_idx in touching
                )
                if rib_vol >= 0.65 * host_vols:
                    continue
                u_lo = Vector((
                    min(isls[hi_idx]["lo"].x for hi_idx in touching),
                    min(isls[hi_idx]["lo"].y for hi_idx in touching),
                    min(isls[hi_idx]["lo"].z for hi_idx in touching),
                ))
                u_hi = Vector((
                    max(isls[hi_idx]["hi"].x for hi_idx in touching),
                    max(isls[hi_idx]["hi"].y for hi_idx in touching),
                    max(isls[hi_idx]["hi"].z for hi_idx in touching),
                ))
                u_dims = u_hi - u_lo
                # Check if rib is strictly narrower/shorter than touching host union on BOTH other axes
                # and overhangs along the 3rd width axis `ax` into open air past ALL touching structure
                for ax in (0, 1, 2):
                    o1, o2 = (k for k in (0, 1, 2) if k != ax)
                    r_span = rib["hi"][ax] - rib["lo"][ax]
                    h_span = u_hi[ax] - u_lo[ax]
                    if h_span < 0.006 or r_span <= h_span + float(max_overhang_m):
                        continue
                    if r_span > float(max_boss_to_host_ratio) * h_span:
                        continue
                    if rib["dims"][o1] > u_dims[o1] + 0.001 or rib["dims"][o2] > u_dims[o2] + 0.001:
                        continue
                    # Exempt small through-pins / roll pins (<= 5 mm square/circular cross-section protruding axially!)
                    d_o1, d_o2 = rib["dims"][o1], rib["dims"][o2]
                    if max(d_o1, d_o2) <= 0.0055 and (min(d_o1, d_o2) / max(d_o1, d_o2, 1e-6)) >= 0.75:
                        continue
                    # Rib must sit WITHIN host bounds on BOTH mounting axes (exempts end-mounted T-handles / latches / end-caps!)
                    if (
                        rib["lo"][o1] < u_lo[o1] - 0.0015 or rib["hi"][o1] > u_hi[o1] + 0.0015
                        or rib["lo"][o2] < u_lo[o2] - 0.0015 or rib["hi"][o2] > u_hi[o2] + 0.0015
                    ):
                        continue
                    ov1 = min(rib["hi"][o1], u_hi[o1]) - max(rib["lo"][o1], u_lo[o1])
                    ov2 = min(rib["hi"][o2], u_hi[o2]) - max(rib["lo"][o2], u_lo[o2])
                    if ov1 < 0.35 * max(rib["dims"][o1], 1e-6) or ov2 < 0.35 * max(rib["dims"][o2], 1e-6):
                        continue
                    rc_ax = rib["center"][ax]
                    if not (u_lo[ax] <= rc_ax <= u_hi[ax]):
                        continue
                    ov_lo = max(0.0, u_lo[ax] - rib["lo"][ax])
                    ov_hi = max(0.0, rib["hi"][ax] - u_hi[ax])
                    ov_max = max(ov_lo, ov_hi)
                    if ov_max > max(float(max_overhang_m), 0.0010):
                        rkey = (ob.name, ob.name, i_idx)
                        if rkey in reported_boss_keys:
                            break
                        reported_boss_keys.add(rkey)
                        ax_nm = ("X", "Y", "Z")[ax]
                        violations.append(
                            f"RIB/BLOCK OVERHANG FAILURE on '{ob.name}': mounted rib/gusset island {i_idx} "
                            f"({ax_nm}-span={r_span * 1000.0:.2f} mm) overhangs host envelope "
                            f"({ax_nm}-span={h_span * 1000.0:.2f} mm) by +{ov_max * 1000.0:.2f} mm into open air "
                            f"(limit {max_overhang_m * 1000.0:.2f} mm) — clamp rib width strictly inside host face!"
                        )
                        break
    finally:
        for bm in bms.values():
            bm.free()

    return violations


def audit_control_housing_clipping_and_stray_islands(
    objs,
    *,
    max_control_wall_penetration_m: float = 0.0045,
    max_inner_cavity_protrusion_m: float = 0.0015,
    max_stray_cube_verts: int = 32,
    max_floating_island_gap_m: float = 0.00025,
    check_open_receiver_ends: bool = True,
) -> list[str]:
    """UNIVERSAL 3-in-1 HARD QA ERROR gate catching:
      - (D1) Control/hardware objects piercing through hollow housing walls into internal cavities
             (`> 1.5 mm` past inner wall or `> 4.5 mm` solid penetration) or Trigger intersecting
             trigger guard / outer flank (exempts cylindrical axles `r <= 4.5 mm` or `vf_through_axle=True`).
      - (D2) Untagged sharp stray cubes (`<= 32v`, `f_ortho_obb >= 0.98`, `r_razor >= 0.90`) poking/embedded
             `> 25%` in a housing wall, OR untagged loose islands floating `> 0.25 mm` inside same mesh
             (`vf_allow_floating_island=True` opt-out).
      - (D3) Open receiver ends (`boundary_edges > 0` OR `>= 3` unobstructed `+Y` core rays on a `9x9`
             grid passing front-to-back, exempting `r <= 6.5 mm` bore/buffer axis & FCG trigger slot).
    """
    _CONTROL_TOKENS = (
        "trigger", "safety", "selector", "boltcatch", "bolt_catch", "magrelease", "mag_release",
        "controls", "control", "latch", "lever", "button", "paddle", "charginghandle", "charging_handle",
    )
    _HOUSING_TOKENS = (
        "receiver", "upper", "lower", "housing", "chassis", "handguard", "shroud",
    )
    _RECEIVER_TOKENS = ("receiver", "upperreceiver", "upper_receiver", "lowerreceiver", "lower_receiver")
    _MULTI_PIECE_EXEMPT_TOKENS = {
        "bolt", "bolts", "screw", "screws", "pin", "pins", "rivet", "rivets",
        "fastener", "fasteners", "ammo", "cartridge", "round", "rounds",
        "buis", "sight", "sights", "letter", "letters", "text", "sign", "plaque",
        "decal", "button", "buttons", "knob", "knobs", "hinge", "hinges",
        "window", "door", "louver", "vent", "breeze", "slat", "railing", "fence",
        "baluster", "shelf", "crate", "tile", "brick", "chair", "table", "stool",
        "lamp", "light", "fixture", "cabinet", "controls", "adapterbolts", "takedownpins",
    }

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    def _is_arch_obj(o) -> bool:
        low = o.name.lower()
        return bool(o.get("vf_arch_role")) or bool(o.get("vf_bay_door")) or bool(o.get("vf_door_leaf")) or any(
            k in low for k in ("wall_shell", "window", "door", "portal", "skylight", "storefront", "curtain", "plinth")
        )

    def _is_housing(o) -> bool:
        if _is_arch_obj(o) or _is_organic_or_deforming_surface(o):
            return False
        low = o.name.lower()
        if any(k in low for k in ("optic", "sight", "buis", "rail_", "underrail", "glass")):
            return False
        return any(k in low for k in _HOUSING_TOKENS)

    def _is_control(o) -> bool:
        if _is_arch_obj(o):
            return False
        if bool(o.get("vf_weapon_control")):
            return True
        low = o.name.lower()
        if "guard" in low or "receiver" in low or "handguard" in low:
            return False
        return any(k in low for k in _CONTROL_TOKENS)

    def _is_receiver(o) -> bool:
        if _is_arch_obj(o) or _is_organic_or_deforming_surface(o) or bool(o.get("vf_allow_open_receiver")):
            return False
        low = o.name.lower()
        if any(k in low for k in ("optic", "sight", "glass", "rail", "adapter")):
            return False
        return any(k in low for k in _RECEIVER_TOKENS)

    bms: dict[str, bmesh.types.BMesh] = {}
    isls_map: dict[str, list[dict]] = {}
    bvhs_map: dict[str, BVHTree] = {}
    aabb_map: dict[str, tuple[Vector, Vector]] = {}

    try:
        for ob in meshes:
            bm = _world_bmesh(ob, evaluated=False)
            bms[ob.name] = bm
            _vi, isls = _connected_islands_data(bm)
            isls_map[ob.name] = isls
            bvhs_map[ob.name] = BVHTree.FromBMesh(bm)
            if bm.verts:
                xs = [v.co.x for v in bm.verts]
                ys = [v.co.y for v in bm.verts]
                zs = [v.co.z for v in bm.verts]
                aabb_map[ob.name] = (Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))
            else:
                aabb_map[ob.name] = (Vector((0, 0, 0)), Vector((0, 0, 0)))

        housing_obs = [o for o in meshes if _is_housing(o)]
        control_obs = [o for o in meshes if _is_control(o)]

        # ---- (D1) Control/hardware vs hollow housing wall pierce-through & Trigger clipping ----
        def _is_cylindrical_axle(bm_c, isl_c) -> bool:
            if len(isl_c["verts"]) < 16:
                return False
            dims = isl_c["dims"]
            spans = [(dims.x, 0), (dims.y, 1), (dims.z, 2)]
            spans.sort(reverse=True)
            long_len, long_ax = spans[0]
            r1 = 0.5 * spans[1][0]
            r2 = 0.5 * spans[2][0]
            if max(r1, r2) > 0.0045 or max(r1, r2) < 1e-4:
                return False
            if long_len < 1.3 * max(r1, r2) * 2.0:
                return False
            if min(r1, r2) / max(r1, r2) < 0.85:
                return False
            o1, o2 = spans[1][1], spans[2][1]
            c1, c2 = isl_c["center"][o1], isl_c["center"][o2]
            rs = [math.hypot(bm_c.verts[vi].co[o1] - c1, bm_c.verts[vi].co[o2] - c2) for vi in isl_c["verts"]]
            rm = sum(rs) / len(rs)
            return rm > 1e-4 and (max(abs(r - rm) for r in rs) / rm) < 0.12

        for ctrl_ob in control_obs:
            if bool(ctrl_ob.get("vf_through_axle")) or bool(ctrl_ob.get("vf_nested_fit")):
                continue
            c_low = ctrl_ob.name.lower()
            is_trigger = (
                str(ctrl_ob.get("vf_weapon_control") or "").strip().lower() == "trigger"
                or ("trigger" in c_low and "guard" not in c_low and "controls" not in c_low)
            )
            bm_c = bms[ctrl_ob.name]
            c_isls = isls_map[ctrl_ob.name]
            c_lo, c_hi = aabb_map[ctrl_ob.name]

            for h_ob in housing_obs:
                if h_ob == ctrl_ob:
                    continue
                h_lo, h_hi = aabb_map[h_ob.name]
                if (
                    c_hi.x < h_lo.x or h_hi.x < c_lo.x
                    or c_hi.y < h_lo.y or h_hi.y < c_lo.y
                    or c_hi.z < h_lo.z or h_hi.z < c_lo.z
                ):
                    continue
                bvh_h = bvhs_map[h_ob.name]
                if not bvhs_map[ctrl_ob.name].overlap(bvh_h):
                    continue

                worst_msg = None
                for ci_idx, c_isl in enumerate(c_isls):
                    if _is_cylindrical_axle(bm_c, c_isl):
                        continue
                    ilo, ihi = c_isl["lo"], c_isl["hi"]
                    if (
                        ihi.x < h_lo.x or h_hi.x < ilo.x
                        or ihi.y < h_lo.y or h_hi.y < ilo.y
                        or ihi.z < h_lo.z or h_hi.z < ilo.z
                    ):
                        continue

                    # Trigger clipping test: reject solid penetration > 1.2 mm into trigger guard / outer flank
                    if is_trigger:
                        max_pen = 0.0
                        pts = [bm_c.verts[vi].co for vi in c_isl["verts"]]
                        pts.extend(bm_c.faces[fi].calc_center_median() for fi in c_isl["faces"])
                        for p in pts:
                            if not (h_lo.x <= p.x <= h_hi.x and h_lo.y <= p.y <= h_hi.y and h_lo.z <= p.z <= h_hi.z):
                                continue
                            _, _, _, d_s = bvh_h.find_nearest(p)
                            if d_s is not None and d_s > 0.0012 and _is_point_strictly_inside_bvh(p, bvh_h):
                                if d_s > max_pen:
                                    max_pen = d_s
                        if max_pen > 0.0012:
                            worst_msg = (
                                f"CONTROL CLIPPING (D1): Trigger '{ctrl_ob.name}' intersects solid housing/guard "
                                f"'{h_ob.name}' by {max_pen * 1000.0:.2f} mm (> 1.20 mm) — clear trigger slot & guard!"
                            )
                            break
                        continue

                    # Non-trigger control: (a) pierces BOTH outer & inner wall into hollow cavity (> 1.5 mm past inner wall)
                    h_cx = 0.5 * (h_lo.x + h_hi.x)
                    ov_y0, ov_y1 = max(ilo.y, h_lo.y), min(ihi.y, h_hi.y)
                    ov_z0, ov_z1 = max(ilo.z, h_lo.z), min(ihi.z, h_hi.z)
                    pierced_mm = 0.0
                    if ov_y1 > ov_y0 and ov_z1 > ov_z0:
                        y_samps = [ov_y0 + (ov_y1 - ov_y0) * t for t in (0.25, 0.5, 0.75)]
                        z_samps = [ov_z0 + (ov_z1 - ov_z0) * t for t in (0.25, 0.5, 0.75)]
                        for side_sign in (-1.0, 1.0):
                            # Does island extend outside this flank?
                            if side_sign < 0 and ilo.x >= h_cx:
                                continue
                            if side_sign > 0 and ihi.x <= h_cx:
                                continue
                            rd = Vector((-side_sign, 0.0, 0.0))  # cast inward from outside flank
                            x_start = (h_lo.x - 0.05) if side_sign < 0 else (h_hi.x + 0.05)
                            for yq in y_samps:
                                for zq in z_samps:
                                    # Collect up to 2 inward wall hits (outer skin, inner skin)
                                    hits_x = []
                                    cur = Vector((x_start, yq, zq))
                                    for _ in range(4):
                                        loc, _nrm, _ti, _d = bvh_h.ray_cast(cur, rd, 0.25)
                                        if loc is None:
                                            break
                                        hits_x.append(float(loc.x))
                                        cur = loc + rd * 1e-4
                                    if len(hits_x) >= 2:
                                        x_out, x_in = hits_x[0], hits_x[1]
                                        wall_t = abs(x_in - x_out)
                                        if 0.0005 <= wall_t <= 0.012:
                                            if side_sign < 0:
                                                if ilo.x < x_out - 0.0004 and ihi.x > x_in + float(max_inner_cavity_protrusion_m):
                                                    pierced_mm = max(pierced_mm, (ihi.x - x_in) * 1000.0)
                                            else:
                                                if ihi.x > x_out + 0.0004 and ilo.x < x_in - float(max_inner_cavity_protrusion_m):
                                                    pierced_mm = max(pierced_mm, (x_in - ilo.x) * 1000.0)
                    if pierced_mm > float(max_inner_cavity_protrusion_m) * 1000.0:
                        worst_msg = (
                            f"CONTROL WALL PIERCE-THROUGH (D1): '{ctrl_ob.name}' (isl {ci_idx}) pierces BOTH outer & inner "
                            f"walls of hollow housing '{h_ob.name}' by {pierced_mm:.2f} mm past inner wall "
                            f"(limit {max_inner_cavity_protrusion_m * 1000.0:.2f} mm) — seat controls flush on outer wall or use cylindrical axles!"
                        )
                        break

                    # (b) Solid penetration > max_control_wall_penetration_m (4.5 mm)
                    max_pen = 0.0
                    pts = [bm_c.verts[vi].co for vi in c_isl["verts"]]
                    stride = max(1, len(pts) // 250)
                    for p in pts[::stride]:
                        if not (h_lo.x <= p.x <= h_hi.x and h_lo.y <= p.y <= h_hi.y and h_lo.z <= p.z <= h_hi.z):
                            continue
                        _, _, _, d_s = bvh_h.find_nearest(p)
                        if d_s is not None and d_s > float(max_control_wall_penetration_m) and _is_point_strictly_inside_bvh(p, bvh_h):
                            if d_s > max_pen:
                                max_pen = d_s
                    if max_pen > float(max_control_wall_penetration_m):
                        worst_msg = (
                            f"CONTROL SOLID PENETRATION (D1): '{ctrl_ob.name}' (isl {ci_idx}) penetrates solid wall of "
                            f"'{h_ob.name}' by {max_pen * 1000.0:.2f} mm (limit {max_control_wall_penetration_m * 1000.0:.2f} mm)!"
                        )
                        break

                if worst_msg:
                    violations.append(worst_msg)

        # ---- (D2) Stray untagged sharp cubes & detached internal floating islands (> 0.25 mm) ----
        def _island_ortho_and_razor(bm_o, isl_o) -> tuple[float, float]:
            fs = [bm_o.faces[fi] for fi in isl_o["faces"] if bm_o.faces[fi].normal.length > 0.5]
            if not fs:
                return 0.0, 0.0
            areas = [max(float(f.calc_area()), 0.0) for f in fs]
            tot_a = sum(areas)
            if tot_a <= 1e-10:
                return 0.0, 0.0
            # Dominant face normal -> orthogonal triple
            best_f = max(range(len(fs)), key=lambda k: areas[k])
            e1 = fs[best_f].normal.normalized()
            cos3 = math.cos(math.radians(3.0))
            perp = [fs[k].normal.normalized() for k in range(len(fs)) if abs(float(fs[k].normal.dot(e1))) < 0.25]
            if perp:
                e2 = (perp[0] - e1 * float(perp[0].dot(e1))).normalized()
                e3 = e1.cross(e2).normalized()
                ortho_a = sum(
                    areas[k] for k in range(len(fs))
                    if max(abs(float(fs[k].normal.dot(e1))), abs(float(fs[k].normal.dot(e2))), abs(float(fs[k].normal.dot(e3)))) >= cos3
                )
            else:
                ortho_a = sum(areas[k] for k in range(len(fs)) if abs(float(fs[k].normal.dot(e1))) >= cos3)
            f_ortho = ortho_a / tot_a
            f_set = {f.index for f in fs}
            len_gt1 = 0.0
            len_gt65 = 0.0
            seen_e: set[int] = set()
            for f in fs:
                for e in f.edges:
                    if e.index in seen_e or len(e.link_faces) != 2:
                        continue
                    seen_e.add(e.index)
                    if e.link_faces[0].index not in f_set or e.link_faces[1].index not in f_set:
                        continue
                    th = _edge_dihedral_deg(e)
                    el = float(e.calc_length())
                    if th > 1.0:
                        len_gt1 += el
                    if th > 65.0:
                        len_gt65 += el
            r_raz = (len_gt65 / len_gt1) if len_gt1 > 1e-9 else 0.0
            return f_ortho, r_raz

        for ob in meshes:
            if _is_arch_obj(ob) or _is_organic_or_deforming_surface(ob):
                continue
            isls = isls_map[ob.name]
            if len(isls) < 2:
                continue
            bm = bms[ob.name]
            low = ob.name.lower()
            isl_bvhs = [_bvh_from_island(bm, it["faces"]) for it in isls]
            main_idx = max(range(len(isls)), key=lambda k: len(isls[k]["faces"]))
            main_isl = isls[main_idx]
            main_bvh = isl_bvhs[main_idx]

            # D2a: Sharp untagged stray cube poking/embedded > 25% in a housing wall
            if (
                (_is_housing(ob) or bool(ob.get("vf_monolithic_shell")))
                and main_bvh is not None
                and not any(bool(ob.get(k)) for k in ("vf_internal_interlock", "vf_recoil_lug", "vf_fastener", "vf_allow_floating_island"))
            ):
                # Detect periodic Picatinny lug clusters by matching rounded dimensions
                dim_counts: dict[tuple[int, int, int], int] = {}
                for it in isls:
                    dk = (int(round(it["dims"].x * 500)), int(round(it["dims"].y * 500)), int(round(it["dims"].z * 500)))
                    dim_counts[dk] = dim_counts.get(dk, 0) + 1

                stray_hits = []
                for idx_i, isl in enumerate(isls):
                    if idx_i == main_idx or len(isl["verts"]) > int(max_stray_cube_verts):
                        continue
                    dk = (int(round(isl["dims"].x * 500)), int(round(isl["dims"].y * 500)), int(round(isl["dims"].z * 500)))
                    if dim_counts.get(dk, 0) >= 4:
                        continue  # Periodic rail lugs
                    f_ortho, r_raz = _island_ortho_and_razor(bm, isl)
                    is_sharp_cube = (f_ortho >= 0.98 and r_raz >= 0.90)
                    # Also detect untagged beveled bar/key cubes (<= 24v, f_ortho >= 0.80) poking past receiver/housing front/rear end!
                    b_i = isl_bvhs[idx_i]
                    overlaps_any_housing = bool(
                        b_i is not None and any(
                            j != idx_i and isl_bvhs[j] is not None and b_i.overlap(isl_bvhs[j])
                            for j in range(len(isls))
                        )
                    )
                    pokes_end = (
                        overlaps_any_housing
                        and len(isl["verts"]) <= 24
                        and f_ortho >= 0.80
                        and (isl["hi"].y > main_isl["hi"].y + 0.002 or isl["lo"].y < main_isl["lo"].y - 0.002)
                    )
                    if not (is_sharp_cube or pokes_end):
                        continue
                    # Mirror twin exemption across X=0 (only if clearly off-center)
                    c_i = isl["center"]
                    if abs(c_i.x) > 0.002 and any(
                        j != idx_i
                        and abs(isls[j]["center"].x + c_i.x) < 0.001
                        and abs(isls[j]["center"].y - c_i.y) < 0.001
                        and abs(isls[j]["center"].z - c_i.z) < 0.001
                        for j in range(len(isls))
                    ):
                        continue
                    # Sample 27 AABB interior grid points + vertices to measure embedding / poking
                    s_pts = [bm.verts[vi].co for vi in isl["verts"]]
                    for fx in (0.2, 0.5, 0.8):
                        for fy in (0.2, 0.5, 0.8):
                            for fz in (0.2, 0.5, 0.8):
                                s_pts.append(Vector((
                                    isl["lo"].x + fx * isl["dims"].x,
                                    isl["lo"].y + fy * isl["dims"].y,
                                    isl["lo"].z + fz * isl["dims"].z,
                                )))
                    n_in = sum(1 for p in s_pts if _is_point_strictly_inside_bvh(p, main_bvh))
                    emb_frac = n_in / float(max(1, len(s_pts)))
                    if (is_sharp_cube and emb_frac > 0.25) or pokes_end:
                        stray_hits.append((idx_i, len(isl["verts"]), emb_frac, pokes_end))

                if stray_hits:
                    sample_s = ", ".join(
                        f"isl {i} ({nv}v, embedded={ef * 100:.0f}%{', pokes-end' if pk else ''})"
                        for i, nv, ef, pk in stray_hits[:3]
                    )
                    violations.append(
                        f"STRAY CUBE / INTERNAL ARTIFACT (D2) on '{ob.name}': {len(stray_hits)} sharp untagged cube(s) "
                        f"embedded/poking in housing wall ({sample_s}) — delete stray bars/keys or weld cleanly!"
                    )

            # D2b: Detached floating internal island (> 0.25 mm air gap inside same mesh)
            ob_toks = _split_identifier_tokens(ob.name)
            is_exempt_multipiece = (
                bool(ob.get("vf_allow_floating_island"))
                or bool(ob.get("vf_fastener"))
                or bool(ob.get("vf_through_axle"))
                or bool(ob_toks & _MULTI_PIECE_EXEMPT_TOKENS)
            )
            if not is_exempt_multipiece:
                float_hits = []
                for idx_i, isl in enumerate(isls):
                    if idx_i == main_idx or isl_bvhs[idx_i] is None:
                        continue
                    b_i = isl_bvhs[idx_i]
                    # Check overlap against ANY other island in the same mesh
                    touches_sibling = False
                    for idx_j, other in enumerate(isls):
                        if idx_j == idx_i or isl_bvhs[idx_j] is None:
                            continue
                        if (
                            isl["hi"].x + 0.001 < other["lo"].x or other["hi"].x + 0.001 < isl["lo"].x
                            or isl["hi"].y + 0.001 < other["lo"].y or other["hi"].y + 0.001 < isl["lo"].y
                            or isl["hi"].z + 0.001 < other["lo"].z or other["hi"].z + 0.001 < isl["lo"].z
                        ):
                            continue
                        if b_i.overlap(isl_bvhs[idx_j]):
                            touches_sibling = True
                            break
                    if touches_sibling:
                        continue

                    # Measure exact minimum surface distance to all other islands of the same mesh
                    d_min = float("inf")
                    v_pts = [bm.verts[vi].co for vi in isl["verts"]]
                    stride = max(1, len(v_pts) // 200)
                    for idx_j, other in enumerate(isls):
                        if idx_j == idx_i or isl_bvhs[idx_j] is None:
                            continue
                        b_j = isl_bvhs[idx_j]
                        for p in v_pts[::stride]:
                            _, _, _, d = b_j.find_nearest(p)
                            if d is not None and d < d_min:
                                d_min = d
                    if d_min > float(max_floating_island_gap_m) and d_min < float("inf"):
                        float_hits.append((idx_i, len(isl["verts"]), d_min))

                if float_hits:
                    sample_f = ", ".join(
                        f"isl {i} ({nv}v, gap={dm * 1000.0:.2f} mm)"
                        for i, nv, dm in float_hits[:3]
                    )
                    violations.append(
                        f"FLOATING INTERNAL ISLAND (D2) in '{ob.name}': {len(float_hits)} detached loose island(s) "
                        f"floating > {max_floating_island_gap_m * 1000.0:.2f} mm ({sample_f}) — "
                        f"weld flush (0.000 mm) to primary body or remove!"
                    )

        # ---- (D3) Open receiver ends (boundary edges OR >= 3 unobstructed +Y core rays on 9x9 grid) ----
        if check_open_receiver_ends:
            for ob in meshes:
                if not _is_receiver(ob):
                    continue
                bm = bms[ob.name]
                b_edges = sum(1 for e in bm.edges if len(e.link_faces) == 1)
                if b_edges > 0:
                    violations.append(
                        f"OPEN RECEIVER SHELL (D3) on '{ob.name}': {b_edges} open boundary edge(s) — "
                        f"seal front & rear receiver bulkheads watertight!"
                    )
                    continue

                lo, hi = aabb_map[ob.name]
                dx, dy, dz = hi.x - lo.x, hi.y - lo.y, hi.z - lo.z
                if dx < 0.010 or dy < 0.030 or dz < 0.010:
                    continue
                bvh_ob = bvhs_map[ob.name]
                x_mid = 0.5 * (lo.x + hi.x)
                y_mid = 0.5 * (lo.y + hi.y)
                z_mid = 0.5 * (lo.z + hi.z)
                is_lower = "lower" in ob.name.lower()
                unobstructed = 0
                tested_core = 0
                for ix in range(9):
                    xq = (lo.x + 0.18 * dx) + (0.64 * dx) * (ix / 8.0)
                    for iz in range(9):
                        zq = (lo.z + 0.18 * dz) + (0.64 * dz) * (iz / 8.0)
                        # Exempt r <= 6.5 mm central barrel bore / buffer axis
                        if math.hypot(xq - x_mid, zq - z_mid) <= 0.0065:
                            continue
                        # Exempt lower-receiver bottom FCG trigger slot strip
                        if is_lower and abs(xq - x_mid) <= 0.0050 and zq < lo.z + 0.35 * dz:
                            continue
                        # Confirm (xq, y_mid, zq) is inside the enclosed receiver core (walls on -X AND +X, plus +Z or -Z)
                        p_mid = Vector((xq, y_mid, zq))
                        hit_nx = bvh_ob.ray_cast(p_mid, Vector((-1.0, 0.0, 0.0)), dx)[0] is not None
                        hit_px = bvh_ob.ray_cast(p_mid, Vector((1.0, 0.0, 0.0)), dx)[0] is not None
                        if not (hit_nx and hit_px):
                            continue
                        hit_pz = bvh_ob.ray_cast(p_mid, Vector((0.0, 0.0, 1.0)), dz)[0] is not None
                        hit_nz = bvh_ob.ray_cast(p_mid, Vector((0.0, 0.0, -1.0)), dz)[0] is not None
                        if not (hit_pz or hit_nz):
                            continue
                        tested_core += 1
                        loc_y, _ny, _iy, _dy = bvh_ob.ray_cast(
                            Vector((xq, lo.y - 0.05, zq)), Vector((0.0, 1.0, 0.0)), dy + 0.10
                        )
                        if loc_y is None:
                            unobstructed += 1

                if unobstructed >= 3:
                    violations.append(
                        f"OPEN RECEIVER ENDS (D3) on '{ob.name}': {unobstructed}/{tested_core} core +Y rays pass "
                        f"straight front-to-back unobstructed (limit < 3) — seal front & rear bulkheads completely!"
                    )
    finally:
        for bm in bms.values():
            bm.free()

    return violations


def audit_weapon_riggable_control_separation(
    objs,
    *,
    asset_kind: str | None = None,
    subcategory: str | None = None,
    max_pivot_offset_m: float = 0.015,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate for firearm rigging readiness.

    Activates ONLY when `asset_kind == "weapon"` (excluding `melee_blade`) OR `>= 2` firearm
    part categories are detected among `objs`. Pure no-op (`[]`) on buildings, architecture,
    props, vehicles, organic, UGC, CAD single parts, and `melee_blade`.

    HARD ERROR if:
      1. A merged `*Controls*` blob with `>= 3` loose islands exists.
      2. No separate `Trigger` mesh exists (`vf_weapon_control == "trigger"` or `"trigger"` excl. `"guard"`).
      3. No separate `Safety`/`Selector` mesh exists (`vf_weapon_control == "selector"` or `"safety"`/`"selector"`).
      4. Any separate `Trigger`, `SafetySelector`, `BoltCatch`, or `MagRelease` has world pivot `ob.location`
         `> max_pivot_offset_m` (default `15 mm`) outside its own world AABB (catches forgotten `(0,0,0)` origin!).
      5. Any separate `Trigger` pivot lies below the upper 55% of the trigger's world Z span (`piv.z < z_min + 0.45 * z_span`).
    """
    kind_low = str(asset_kind or "").strip().lower()
    sub_low = str(subcategory or "").strip().lower()
    if sub_low in ("melee_blade", "melee", "sword", "knife", "blade"):
        return []
    if kind_low and kind_low != "weapon":
        return []

    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
    ]
    if not meshes:
        return []

    # Auto-detect firearm scenes when `asset_kind` was not explicitly provided
    if kind_low != "weapon":
        _FIREARM_CATS = (
            ("receiver", ("receiver", "upperreceiver", "upper_receiver", "lowerreceiver", "lower_receiver")),
            ("handguard", ("handguard",)),
            ("barrel", ("barrel",)),
            ("muzzle", ("muzzle", "suppressor", "flashhider", "flash_hider")),
            ("mag", ("magazine", "_mag_", "mag_")),
            ("grip", ("pistolgrip", "pistol_grip")),
            ("charging", ("charginghandle", "charging_handle")),
            ("bcg", ("_bcg", "boltcarrier", "bolt_carrier")),
            ("buffer", ("buffertube", "buffer_tube", "stockadapter", "stock_adapter")),
        )
        matched_cats: set[str] = set()
        for o in meshes:
            if bool(o.get("vf_arch_role")):
                continue
            low = o.name.lower()
            for cat, toks in _FIREARM_CATS:
                if any(t in low for t in toks):
                    matched_cats.add(cat)
        if len(matched_cats) < 2:
            return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    def _world_aabb_of(o) -> tuple[Vector, Vector] | None:
        mw = o.matrix_world
        if not o.data.vertices:
            return None
        pts = [mw @ v.co for v in o.data.vertices]
        return (
            Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts))),
        )

    # 1. Reject merged `*Controls*` blobs (>= 3 loose islands)
    for o in meshes:
        low = o.name.lower()
        if "controls" in low or "control_group" in low or "controlset" in low:
            bm = _world_bmesh(o, evaluated=False)
            try:
                _vi, isls = _connected_islands_data(bm)
                n_isl = len(isls)
            finally:
                bm.free()
            if n_isl >= 3:
                violations.append(
                    f"MERGED CONTROLS BLOB: '{o.name}' merges {n_isl} loose control islands into one static mesh "
                    f"— split into separate riggable Trigger, SafetySelector, BoltCatch, MagRelease & TakedownPins!"
                )

    # 2 & 3. Require separate Trigger and separate Safety/Selector meshes
    triggers = []
    selectors = []
    pivoted_controls = []
    for o in meshes:
        low = o.name.lower()
        ctrl_tag = str(o.get("vf_weapon_control") or "").strip().lower()
        is_trig = (
            ctrl_tag == "trigger"
            or ("trigger" in low and "guard" not in low and "receiver" not in low and "controls" not in low)
        )
        is_sel = (
            ctrl_tag in ("selector", "safety", "safety_selector")
            or (("safety" in low or "selector" in low) and "receiver" not in low and "controls" not in low)
        )
        is_bc = (
            ctrl_tag in ("bolt_catch", "boltcatch")
            or (("boltcatch" in low or "bolt_catch" in low) and "receiver" not in low and "controls" not in low)
        )
        is_mr = (
            ctrl_tag in ("mag_release", "magrelease")
            or (("magrelease" in low or "mag_release" in low) and "receiver" not in low and "controls" not in low)
        )
        if is_trig:
            triggers.append(o)
        if is_sel:
            selectors.append(o)
        if is_trig or is_sel or is_bc or is_mr:
            pivoted_controls.append((o, is_trig))

    if not triggers:
        violations.append(
            "MISSING SEPARATE RIGGABLE TRIGGER: no dedicated Trigger mesh found "
            "(name containing 'Trigger' excl. 'Guard' or vf_weapon_control='trigger') — "
            "build via vflib.weapons.add_quad_curved_trigger with pivot at trigger pin!"
        )
    if not selectors:
        violations.append(
            "MISSING SEPARATE RIGGABLE SAFETY/SELECTOR: no dedicated Safety/Selector mesh found "
            "(name containing 'Safety'/'Selector' or vf_weapon_control='selector') — "
            "build via vflib.weapons.add_quad_safety_selector with pivot at selector bore!"
        )

    # 4 & 5. Verify real mechanical pivot origins on Trigger, SafetySelector, BoltCatch, MagRelease
    for o, is_trig in pivoted_controls:
        aabb = _world_aabb_of(o)
        if aabb is None:
            continue
        lo, hi = aabb
        piv = o.matrix_world.translation
        out_dist = _point_outside_aabb_dist(piv, lo, hi)
        if out_dist > float(max_pivot_offset_m):
            violations.append(
                f"INVALID CONTROL PIVOT ORIGIN on '{o.name}': world pivot ({piv.x:.4f}, {piv.y:.4f}, {piv.z:.4f}) "
                f"lies {out_dist * 1000.0:.1f} mm outside its AABB (limit {max_pivot_offset_m * 1000.0:.1f} mm — "
                f"forgotten (0,0,0) origin!) — set ob.location to exact mechanical pivot axis!"
            )
        if is_trig:
            z_span = hi.z - lo.z
            upper_55_floor = lo.z + 0.45 * z_span
            if z_span > 1e-4 and piv.z < upper_55_floor:
                frac_pct = 100.0 * (piv.z - lo.z) / z_span
                violations.append(
                    f"INVALID TRIGGER PIVOT HEIGHT on '{o.name}': pivot Z={piv.z:.4f} m sits at {frac_pct:.1f}% "
                    f"of trigger Z span [{lo.z:.4f}..{hi.z:.4f}] (must lie in upper 55%, >= {upper_55_floor:.4f} m, "
                    f"at the upper trigger pin axis)!"
                )

    return violations


# ---------------------------------------------------------------------------
# Universal Intra-Mesh Clipping, Elongated-Face, Starburst-Fan & Shell-Rim QA Audits (v2.5)
# ---------------------------------------------------------------------------

def _poly_area_2d(poly: list[tuple[float, float]]) -> float:
    n = len(poly)
    if n < 3:
        return 0.0
    a2 = 0.0
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a2 += x0 * y1 - x1 * y0
    return 0.5 * abs(a2)


def _clip_poly_2d(
    subject: list[tuple[float, float]],
    clip: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Sutherland-Hodgman 2D convex polygon clipping (`clip` must be CCW)."""
    out = list(subject)
    nc = len(clip)
    for i in range(nc):
        if not out:
            return []
        ax, ay = clip[i]
        bx, by = clip[(i + 1) % nc]
        ex, ey = bx - ax, by - ay
        inp = out
        out = []
        sx, sy = inp[-1]
        s_in = (ex * (sy - ay) - ey * (sx - ax)) >= -1e-12
        for px, py in inp:
            p_in = (ex * (py - ay) - ey * (px - ax)) >= -1e-12
            if p_in:
                if not s_in:
                    dx, dy = px - sx, py - sy
                    denom = ex * dy - ey * dx
                    if abs(denom) > 1e-15:
                        t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                        out.append((sx + t * dx, sy + t * dy))
                out.append((px, py))
            elif s_in:
                dx, dy = px - sx, py - sy
                denom = ex * dy - ey * dx
                if abs(denom) > 1e-15:
                    t = ((ax - sx) * ey - (ay - sy) * ex) / (-denom)
                    out.append((sx + t * dx, sy + t * dy))
            sx, sy, s_in = px, py, p_in
    return out


def _faces_2d_overlap_ratio(f0, f1) -> float:
    """Return `overlap_area / min(area0, area1)` of two BMesh faces projected onto `f0.normal`'s plane."""
    n0 = f0.normal
    if n0.length < 1e-8:
        return 0.0
    u_h, v_h = _ortho_basis_for_plane(n0.normalized())
    p0 = [(float(v.co.dot(u_h)), float(v.co.dot(v_h))) for v in f0.verts]
    p1 = [(float(v.co.dot(u_h)), float(v.co.dot(v_h))) for v in f1.verts]
    if len(p0) < 3 or len(p1) < 3:
        return 0.0

    # Fast 2D AABB reject
    if (
        max(x for x, _ in p0) < min(x for x, _ in p1) - 1e-9
        or max(x for x, _ in p1) < min(x for x, _ in p0) - 1e-9
        or max(y for _, y in p0) < min(y for _, y in p1) - 1e-9
        or max(y for _, y in p1) < min(y for _, y in p0) - 1e-9
    ):
        return 0.0

    a0 = _poly_area_2d(p0)
    a1 = _poly_area_2d(p1)
    min_a = min(a0, a1)
    if min_a < 1e-11:
        return 0.0

    def _fan_tris(poly: list[tuple[float, float]]) -> list[list[tuple[float, float]]]:
        tris = []
        for k in range(1, len(poly) - 1):
            t = [poly[0], poly[k], poly[k + 1]]
            s = (t[1][0] - t[0][0]) * (t[2][1] - t[0][1]) - (t[1][1] - t[0][1]) * (t[2][0] - t[0][0])
            if abs(s) < 1e-13:
                continue
            if s < 0.0:
                t = [t[0], t[2], t[1]]
            tris.append(t)
        return tris

    ov_area = 0.0
    for t0 in _fan_tris(p0):
        for t1 in _fan_tris(p1):
            clipped = _clip_poly_2d(t0, t1)
            if len(clipped) >= 3:
                ov_area += _poly_area_2d(clipped)
    return min(1.0, ov_area / min_a)


def _island_seating_metrics(bm, isl: dict, role_lay=None) -> dict:
    """Compute closedness, signed volume, Euler genus, OBB boxiness, razor ratio, and face subpart role."""
    ifaces = [bm.faces[fi] for fi in isl["faces"] if 0 <= fi < len(bm.faces)]
    if not ifaces:
        return {
            "closed": False, "vol": 0.0, "genus": 0, "f_ortho": 0.0,
            "r_razor": 0.0, "role_code": 0, "area": 0.0,
        }
    edge_set = {}
    is_closed = True
    has_ngon = False
    area_tot = 0.0
    for f in ifaces:
        if len(f.verts) > 4:
            has_ngon = True
        area_tot += max(0.0, float(f.calc_area()))
        for e in f.edges:
            edge_set[e.index] = e
            if len(e.link_faces) != 2:
                is_closed = False

    ref_p = ifaces[0].verts[0].co
    vol = 0.0
    for f in ifaces:
        vs = [v.co - ref_p for v in f.verts]
        v0 = vs[0]
        for k in range(1, len(vs) - 1):
            vol += float(v0.dot(vs[k].cross(vs[k + 1]))) / 6.0

    n_v = len(isl["verts"])
    n_e = len(edge_set)
    n_f = len(ifaces)
    euler_chi = n_v - n_e + n_f
    genus = max(0, (2 - euler_chi) // 2) if is_closed else 0

    # Orthogonal area fraction (f_ortho) & razor-edge ratio (r_razor)
    valid_fs = [f for f in ifaces if f.normal.length > 0.5]
    f_ortho = 0.0
    if valid_fs and area_tot > 1e-10:
        areas = [max(0.0, float(f.calc_area())) for f in valid_fs]
        best_f = max(range(len(valid_fs)), key=lambda k: areas[k])
        e1 = valid_fs[best_f].normal.normalized()
        cos3 = math.cos(math.radians(3.0))
        perp = [valid_fs[k].normal.normalized() for k in range(len(valid_fs)) if abs(float(valid_fs[k].normal.dot(e1))) < 0.25]
        if perp:
            e2 = (perp[0] - e1 * float(perp[0].dot(e1))).normalized()
            e3 = e1.cross(e2).normalized()
            ortho_a = sum(
                areas[k] for k in range(len(valid_fs))
                if max(abs(float(valid_fs[k].normal.dot(e1))), abs(float(valid_fs[k].normal.dot(e2))), abs(float(valid_fs[k].normal.dot(e3)))) >= cos3
            )
        else:
            ortho_a = sum(areas[k] for k in range(len(valid_fs)) if abs(float(valid_fs[k].normal.dot(e1))) >= cos3)
        f_ortho = ortho_a / area_tot

    len_gt1 = 0.0
    len_gt65 = 0.0
    for e in edge_set.values():
        if len(e.link_faces) != 2:
            continue
        th = _edge_dihedral_deg(e)
        el = float(e.calc_length())
        if th > 1.0:
            len_gt1 += el
        if th > 65.0:
            len_gt65 += el
    r_razor = (len_gt65 / len_gt1) if len_gt1 > 1e-9 else 0.0

    role_code = 0
    if role_lay is not None:
        role_counts: dict[int, int] = {}
        for f in ifaces:
            rc = int(f[role_lay])
            if rc > 0:
                role_counts[rc] = role_counts.get(rc, 0) + 1
        if role_counts:
            role_code = max(role_counts.items(), key=lambda kv: kv[1])[0]

    return {
        "closed": bool(is_closed and not has_ngon and vol > 1e-12),
        "vol": float(vol),
        "genus": int(genus),
        "f_ortho": float(f_ortho),
        "r_razor": float(r_razor),
        "role_code": int(role_code),
        "area": float(area_tot),
    }


def _evaluate_hybrid_island_seating(
    bm,
    isls: list[dict],
    cross_pairs: set[tuple[int, int]],
    max_obj_dim: float,
) -> list[str]:
    """Evaluate all overlapping cross-island pairs in a `'hybrid'` assembly object against Gates S1-S6.

    Supports 3-layer stacked assemblies (`band -> strap -> button` / `keeper`):
    - Groups overlapping islands into directed `sub -> host_stack(sub)` relationships (smaller volume
      seated onto union of overlapping larger islands + contiguous backed host layers within `<= 0.5 mm`).
    - Runs S1..S6 via `classify_intra_mesh_island_seating`, returning violation strings for any failing sub-part.
    """
    role_lay = bm.faces.layers.int.get("vf_subpart_role")
    n_isl = len(isls)
    meta = [_island_seating_metrics(bm, isl, role_lay=role_lay) for isl in isls]
    isl_bvhs = [_bvh_from_island(bm, isl["faces"]) for isl in isls]

    # Build adjacency of overlapping island pairs
    ov_adj: dict[int, set[int]] = {i: set() for i in range(n_isl)}
    for ia, ib in cross_pairs:
        ov_adj[ia].add(ib)
        ov_adj[ib].add(ia)

    # Identify each sub-part island: smaller volume than at least one overlapping sibling
    # (For equal-volume pairs `vol_a == vol_b`, treat higher index as sub so S2 catches equal-scale box-stacking!)
    sub_to_hosts: dict[int, set[int]] = {}
    for ia, ib in sorted(cross_pairs):
        va, vb = meta[ia]["vol"], meta[ib]["vol"]
        if va < vb or (abs(va - vb) <= 1e-12 and ia > ib):
            sub_i, host_i = ia, ib
        else:
            sub_i, host_i = ib, ia
        sub_to_hosts.setdefault(sub_i, set()).add(host_i)

    def _expand_host_stack(sub_i: int, direct_hosts: set[int]) -> set[int]:
        """Include direct larger hosts PLUS any larger contiguous backing islands within <= 0.5 mm
        (handles 3-layer `band -> strap -> button` stacks!)."""
        stack_ids = set(direct_hosts)
        queue = list(direct_hosts)
        while queue:
            hi = queue.pop()
            h_isl = isls[hi]
            h_bvh = isl_bvhs[hi]
            if h_bvh is None:
                continue
            for cand in range(n_isl):
                if cand == sub_i or cand in stack_ids:
                    continue
                if meta[cand]["vol"] <= meta[sub_i]["vol"]:
                    continue
                c_isl = isls[cand]
                if not _aabb_overlap(h_isl["lo"], h_isl["hi"], c_isl["lo"], c_isl["hi"], margin=0.0006):
                    continue
                c_bvh = isl_bvhs[cand]
                if c_bvh is None:
                    continue
                if h_bvh.overlap(c_bvh):
                    stack_ids.add(cand)
                    queue.append(cand)
                else:
                    # Check <= 0.5 mm surface backing
                    h_pts = [bm.verts[vi].co for vi in h_isl["verts"]]
                    step_h = max(1, len(h_pts) // 40)
                    for hp in h_pts[::step_h]:
                        _loc, _nrm, _idx, d_c = c_bvh.find_nearest(hp, 0.00055)
                        if d_c is not None and d_c <= 0.0005:
                            stack_ids.add(cand)
                            queue.append(cand)
                            break
        return stack_ids

    seating_issues: list[str] = []
    for sub_i, direct_hosts in sorted(sub_to_hosts.items()):
        host_ids = _expand_host_stack(sub_i, direct_hosts)
        sub_isl = isls[sub_i]
        sub_m = meta[sub_i]
        # Primary host volume = sum of host_stack volumes; max single direct host volume for ratio
        host_vol_sum = sum(meta[hi]["vol"] for hi in host_ids)
        all_watertight = sub_m["closed"] and all(meta[hi]["closed"] for hi in host_ids)

        host_bvhs = [(hi, isl_bvhs[hi]) for hi in host_ids if isl_bvhs[hi] is not None]
        if not host_bvhs:
            continue

        def _inside_host_stack(pt: Vector) -> bool:
            for hi, hb in host_bvhs:
                h_lo, h_hi = isls[hi]["lo"], isls[hi]["hi"]
                if (
                    h_lo.x - 1e-4 <= pt.x <= h_hi.x + 1e-4
                    and h_lo.y - 1e-4 <= pt.y <= h_hi.y + 1e-4
                    and h_lo.z - 1e-4 <= pt.z <= h_hi.z + 1e-4
                ):
                    if _is_point_strictly_inside_bvh(pt, hb):
                        return True
            return False

        def _min_dist_host_stack(pt: Vector) -> tuple[float | None, Vector | None]:
            best_d = None
            best_n = None
            for _hi, hb in host_bvhs:
                loc, nrm, _idx, d = hb.find_nearest(pt)
                if d is not None and (best_d is None or d < best_d):
                    best_d = float(d)
                    best_n = nrm.copy() if nrm is not None else None
            return best_d, best_n

        # Build union BVH of host_stack for ray-casting local contiguous thickness & wedge gaps
        stack_faces = [fi for hi in host_ids for fi in isls[hi]["faces"]]
        bvh_stack = _bvh_from_island(bm, stack_faces)
        if bvh_stack is None:
            continue

        # Sample verts, edge midpoints, and face centers of sub_i for S3 (penetration) & S4 (exterior components)
        sub_vset = set(sub_isl["verts"])
        sub_faces = [bm.faces[fi] for fi in sub_isl["faces"] if 0 <= fi < len(bm.faces)]

        v_out_ids: set[int] = set()
        inside_pts: list[tuple[Vector, float, Vector | None]] = []
        for vi in sub_isl["verts"]:
            co = bm.verts[vi].co
            if _inside_host_stack(co):
                d_s, n_s = _min_dist_host_stack(co)
                if d_s is not None:
                    inside_pts.append((co, d_s, n_s))
            else:
                d_s, _ = _min_dist_host_stack(co)
                if d_s is None or d_s > 0.00015:
                    v_out_ids.add(vi)

        # Also sample face centers and edge midpoints for penetration accuracy
        seen_e_s: set[int] = set()
        for f in sub_faces:
            fc = f.calc_center_median()
            if _inside_host_stack(fc):
                d_s, n_s = _min_dist_host_stack(fc)
                if d_s is not None:
                    inside_pts.append((fc, d_s, n_s))
            for e in f.edges:
                if e.index in seen_e_s:
                    continue
                seen_e_s.add(e.index)
                em = 0.5 * (e.verts[0].co + e.verts[1].co)
                if _inside_host_stack(em):
                    d_s, n_s = _min_dist_host_stack(em)
                    if d_s is not None:
                        inside_pts.append((em, d_s, n_s))

        # S4: Connected components of induced subgraph V_sub^out, severing any edge that pierces through host_stack
        #     (guarantees 100% poke-through detection even for coarse 1-segment pins with zero interior vertices!)
        def _edge_pierces_host_stack(p0: Vector, p1: Vector) -> bool:
            dv = p1 - p0
            elen = float(dv.length)
            if elen <= 2e-4:
                return False
            if _inside_host_stack(0.5 * (p0 + p1)):
                return True
            ed = dv / elen
            for _hi, hbvh in host_bvhs:
                loc_h, _nh, _ih, dh = hbvh.ray_cast(p0 + ed * 1e-4, ed, elen - 2e-4)
                if loc_h is not None and dh is not None and dh < elen - 2e-4:
                    probe = loc_h + ed * min(2e-4, 0.5 * max(0.0, elen - dh))
                    if _inside_host_stack(probe):
                        return True
            return False

        if not v_out_ids:
            out_components = 0
        else:
            seen_out: set[int] = set()
            out_components = 0
            for sv_i in v_out_ids:
                if sv_i in seen_out:
                    continue
                out_components += 1
                st = [sv_i]
                seen_out.add(sv_i)
                while st:
                    cur_i = st.pop()
                    cur_v = bm.verts[cur_i]
                    for e in cur_v.link_edges:
                        ov_v = e.other_vert(cur_v)
                        ov_i = ov_v.index
                        if ov_i in v_out_ids and ov_i not in seen_out:
                            if not _edge_pierces_host_stack(cur_v.co, ov_v.co):
                                seen_out.add(ov_i)
                                st.append(ov_i)

        # S3: Max penetration depth, local contiguous stack thickness t_stack_local, and t_sub_normal.
        #     Compute PER-POINT local outward surface normal `_ray_dir` (handles curved 150-deg straps &
        #     genus-1 wrap-around keepers!) while checking BOTH entry and exit along `_ray_dir` so ANY
        #     penetration past 50% of a thin hollow wall (51%..99.9% where undirected `find_nearest` flips
        #     to the inner cavity wall!) is accurately measured from the true outer entry face!
        out_centroid = (
            sum((bm.verts[vi].co for vi in v_out_ids), Vector((0.0, 0.0, 0.0))) / float(len(v_out_ids))
            if v_out_ids
            else sub_isl["center"]
        )
        in_centroid = (
            sum((p[0] for p in inside_pts), Vector((0.0, 0.0, 0.0))) / float(len(inside_pts))
            if inside_pts
            else sub_isl["center"]
        )
        dv_out = out_centroid - in_centroid
        n_seat = dv_out.normalized() if dv_out.length > 1e-6 else None
        if n_seat is None:
            h_ctr = sum((isls[hi]["center"] for hi in direct_hosts), Vector((0.0, 0.0, 0.0))) / max(1, len(direct_hosts))
            dv_c = sub_isl["center"] - h_ctr
            n_seat = dv_c.normalized() if dv_c.length > 1e-6 else Vector((0.0, 1.0, 0.0))

        # Per-point local outward direction `out_dir(qp)` from `qp` toward the NEAREST exterior vertex of sub_i!
        # Works identically for planar medallions, 150-deg curved straps, and genus-1 wrap-around keepers.
        out_v_cos = [bm.verts[vi].co for vi in v_out_ids]
        sub_projs = [float(bm.verts[vi].co.dot(n_seat)) for vi in sub_isl["verts"]]
        t_sub_normal = max(0.0005, max(sub_projs) - min(sub_projs)) if sub_projs else 0.005

        max_pen = max((d_in for _pt, d_in, _n in inside_pts), default=0.0)
        t_stack_samples: list[float] = []
        t_sub_local_samples: list[float] = []
        probe_items: list[tuple[Vector, float, Vector | None]] = []
        if inside_pts:
            deepest_along_n = min(inside_pts, key=lambda item: float(item[0].dot(n_seat)))
            deepest_undir = max(inside_pts, key=lambda item: item[1])
            probe_items.append(deepest_along_n)
            if (deepest_undir[0] - deepest_along_n[0]).length > 1e-5:
                probe_items.append(deepest_undir)
            if len(inside_pts) > 2:
                stride_p = max(1, len(inside_pts) // 24)
                probe_items.extend(inside_pts[::stride_p][:24])

        for qp, d_undir, n_nearest in probe_items:
            if qp is None:
                continue
            # Local direction pointing strictly OUTWARD toward the nearest exposed part of sub_i
            local_out_dir = n_seat
            if out_v_cos:
                near_out = min(out_v_cos, key=lambda oc: (oc - qp).length_squared)
                dv_loc = near_out - qp
                if dv_loc.length > 1e-6:
                    local_out_dir = dv_loc.normalized()
            # Choose the local wall normal `_ray_dir` (parallel to `n_nearest`, oriented toward `local_out_dir`!):
            # - Shallow (<50% wall): `n_nearest` is already the OUTER entry wall (`n_nearest . local_out_dir > 0`)
            #   -> true entry depth IS `d_undir` (NEVER ray-cast sideways along a top/bottom cap face into a 65mm wall!).
            # - Deep (>50% wall): `n_nearest` is the INNER cavity wall (`n_nearest . local_out_dir < 0`),
            #   so flipping `-n_nearest` shoots straight across the thin wall back to the OUTER entry face!
            if n_nearest is not None and n_nearest.length > 0.5:
                n_near_u = n_nearest.normalized()
                if float(n_near_u.dot(local_out_dir)) < -0.25:
                    _ray_dir = -n_near_u
                    is_flipped_deep = True
                else:
                    _ray_dir = n_near_u
                    is_flipped_deep = False
            else:
                _ray_dir = local_out_dir
                is_flipped_deep = False

            # Find the host wall boundary IMMEDIATELY ahead of `qp` along `+_ray_dir` and behind along `-_ray_dir`
            loc_up, n_up, _iu, d_up = bvh_stack.ray_cast(qp + _ray_dir * 1e-5, _ray_dir, 0.25)
            loc_dn, n_dn, _id, d_dn = bvh_stack.ray_cast(qp - _ray_dir * 1e-5, -_ray_dir, 0.25)

            if loc_up is not None and d_up is not None:
                wall_entry_d = float(d_up)
                wall_exit_d = float(d_dn) if (loc_dn is not None and d_dn is not None) else 0.0
                if loc_dn is not None and d_dn is not None:
                    # Bridge contiguous backed solid layers behind `qp` (<= 0.5 mm gap, e.g. strap backed by band)
                    cur_dn = loc_dn - _ray_dir * 1e-4
                    for _ in range(6):
                        loc_g, _, _, d_g = bvh_stack.ray_cast(cur_dn, -_ray_dir, 0.00055)
                        if loc_g is None or d_g is None or d_g > 0.0005:
                            break
                        loc_x2, _, _, d_x2 = bvh_stack.ray_cast(loc_g - _ray_dir * 1e-4, -_ray_dir, 0.25)
                        if loc_x2 is None:
                            break
                        wall_exit_d = float((qp - loc_x2).dot(_ray_dir))
                        cur_dn = loc_x2 - _ray_dir * 1e-4
                t_s = wall_entry_d + wall_exit_d
                # Only accept `t_s` and directional penetration when the entry face genuinely matches `+_ray_dir`
                # (prevents sideways cap normals from shooting 65mm down a cylinder height!)
                if t_s > 0.0004 and n_up is not None and float(n_up.dot(_ray_dir)) > 0.35:
                    # If `qp` is shallow (`not is_flipped_deep`), `wall_entry_d` must stay close to `d_undir`
                    # (if `wall_entry_d` is wildly larger than `d_undir`, `qp` was actually near a side cap!)
                    if is_flipped_deep:
                        t_stack_samples.append(t_s)
                        if wall_entry_d > max_pen:
                            max_pen = wall_entry_d
                    elif wall_entry_d <= d_undir * 1.35 + 0.0005:
                        t_stack_samples.append(t_s)
                        if wall_entry_d > max_pen:
                            max_pen = wall_entry_d
                    # Local sub-part thickness along `_ray_dir`
                    sp_loc = [float(bm.verts[vi].co.dot(_ray_dir)) for vi in sub_isl["verts"]]
                    if sp_loc:
                        t_sub_local_samples.append(max(0.0005, max(sp_loc) - min(sp_loc)))

        if t_sub_local_samples:
            t_sub_normal = min(t_sub_normal, min(t_sub_local_samples))

        if t_stack_samples:
            t_stack_local = max(t_stack_samples)
        else:
            # Conservative fallback: smallest host dimension along n_seat
            h_dims = [isls[hi]["dims"] for hi in host_ids]
            t_stack_local = max(0.001, max(min(d.x, d.y, d.z) for d in h_dims))

        # Fix S3 multi-layer depth masking: ALSO measure direct penetration into each direct host
        # individually (so an intermediate strap's back wall NEVER masks a 4 mm keeper stabbing into the band!).
        max_direct_host_pen = 0.0
        for hi in direct_hosts:
            hb_dir = isl_bvhs[hi]
            if hb_dir is None:
                continue
            for pt_in, _d_in_s, _n_in_s in inside_pts:
                if _is_point_strictly_inside_bvh(pt_in, hb_dir):
                    _lh_d, _nh_d, _ih_d, d_dir = hb_dir.find_nearest(pt_in)
                    if d_dir is not None and float(d_dir) > max_direct_host_pen:
                        max_direct_host_pen = float(d_dir)

        # S5: Buried surface area fraction of sub_i inside host_stack
        buried_area = 0.0
        total_sub_area = max(1e-12, sub_m["area"])
        for f in sub_faces:
            fa = max(0.0, float(f.calc_area()))
            if fa <= 1e-12:
                continue
            if _inside_host_stack(f.calc_center_median()):
                buried_area += fa
        buried_area_frac = buried_area / total_sub_area

        # S6-A: Flared wedge air-gap along exposed host-facing seam faces of sub_i
        # S6-B: Island-wide cantilevered/floating back-face gap (catches buttons hovering 2-7 mm off a band
        #       behind a narrower strap even when 0 single faces touch both surfaces!)
        # S6-C: Wrap-around collar/keeper inner fit check (catches loose 2-5 mm floating keeper loops!)
        max_wedge_gap = 0.0
        max_back_cantilever_gap = 0.0
        max_collar_gap = 0.0
        wedge_floor = 0.0008
        wedge_ceil = 0.015
        touch_eps = 0.00025
        if sub_m["genus"] == 0 and sub_m["role_code"] != 2:
            cantilever_hits: list[tuple[float, float]] = []
            for f in sub_faces:
                fa_f = float(f.calc_area())
                if f.normal.length < 0.5 or fa_f < 1e-8:
                    continue
                fc = f.calc_center_median()
                if _inside_host_stack(fc):
                    continue
                fn = f.normal.normalized()
                # S6-B: Check if this exposed host-facing back face hovers > 0.80 mm directly opposite host_stack
                if fa_f >= 1e-7:
                    loc_near, _nn_near, _in_near, d_near = bvh_stack.find_nearest(fc, wedge_ceil + 0.002)
                    if loc_near is not None and d_near is not None and d_near > wedge_floor:
                        to_host = loc_near - fc
                        if to_host.length > 1e-6:
                            to_host_u = to_host.normalized()
                            if float(fn.dot(-n_seat)) > 0.30 or float(fn.dot(to_host_u)) > 0.55:
                                loc_c, n_c, _ic, d_c = bvh_stack.ray_cast(fc + fn * 1e-4, fn, wedge_ceil)
                                if (
                                    loc_c is not None
                                    and n_c is not None
                                    and d_c is not None
                                    and wedge_floor < float(d_c) <= wedge_ceil
                                    and float(n_c.dot(fn)) < -0.55
                                ):
                                    cantilever_hits.append((float(d_c), fa_f))

                f_pts = [v.co for v in f.verts]
                touch_locs: list[Vector] = []
                gap_cands: list[Vector] = []
                for p in f_pts:
                    if _inside_host_stack(p):
                        loc_t, _, _, _ = bvh_stack.find_nearest(p)
                        if loc_t is not None:
                            touch_locs.append(loc_t)
                        continue
                    loc_n, _nn, _in, d_n = bvh_stack.find_nearest(p, wedge_ceil + 0.002)
                    if loc_n is None or d_n is None:
                        continue
                    if d_n <= touch_eps:
                        touch_locs.append(loc_n)
                    elif wedge_floor < d_n <= wedge_ceil:
                        gap_cands.append(p)
                if not (touch_locs and gap_cands):
                    continue
                for p in gap_cands:
                    loc_r, n_hit, _ir, d_ray = bvh_stack.ray_cast(p + fn * 1e-4, fn, wedge_ceil)
                    if loc_r is not None and n_hit is not None and d_ray is not None:
                        if wedge_floor < d_ray <= wedge_ceil and float(n_hit.dot(fn)) < -0.90:
                            if any(abs(float((loc_r - tl).dot(n_hit))) <= 0.0008 for tl in touch_locs):
                                if d_ray > max_wedge_gap:
                                    max_wedge_gap = float(d_ray)
            if cantilever_hits:
                cant_area = sum(a for _d, a in cantilever_hits)
                if len(cantilever_hits) >= 2 or cant_area >= 0.015 * total_sub_area:
                    max_back_cantilever_gap = max(d for d, _a in cantilever_hits)
        else:
            # S6-C: Genus >= 1 / wrapped_collar inner-ring tightness check against wrapped host_stack
            collar_hits: list[tuple[float, float]] = []
            for f in sub_faces:
                fa_f = float(f.calc_area())
                if f.normal.length < 0.5 or fa_f < 1e-7:
                    continue
                fc = f.calc_center_median()
                if _inside_host_stack(fc):
                    continue
                fn = f.normal.normalized()
                loc_near, _nn_near, _in_near, d_near = bvh_stack.find_nearest(fc, wedge_ceil + 0.002)
                if loc_near is not None and d_near is not None and d_near > 0.0012:
                    to_host = loc_near - fc
                    if to_host.length > 1e-6 and float(fn.dot(to_host.normalized())) > 0.65:
                        loc_c, n_c, _ic, d_c = bvh_stack.ray_cast(fc + fn * 1e-4, fn, wedge_ceil)
                        if (
                            loc_c is not None
                            and n_c is not None
                            and d_c is not None
                            and 0.0012 < float(d_c) <= wedge_ceil
                            and float(n_c.dot(fn)) < -0.65
                        ):
                            collar_hits.append((float(d_c), fa_f))
            if collar_hits and (len(collar_hits) >= 3 or sum(a for _d, a in collar_hits) >= 0.03 * total_sub_area):
                max_collar_gap = max(d for d, _a in collar_hits)

        sd = sub_isl["dims"]
        min_dim_sub = min(float(sd.x), float(sd.y), float(sd.z))
        fail_reasons = classify_intra_mesh_island_seating(
            is_watertight_outward=all_watertight,
            vol_sub=sub_m["vol"],
            vol_host=host_vol_sum,
            min_dim_sub_m=min_dim_sub,
            f_ortho_sub=sub_m["f_ortho"],
            r_razor_sub=sub_m["r_razor"],
            genus_sub=sub_m["genus"],
            subpart_role_code=sub_m["role_code"],
            max_penetration_m=max_pen,
            t_stack_local_m=t_stack_local,
            t_sub_normal_m=t_sub_normal,
            out_components=out_components,
            buried_area_frac=buried_area_frac,
            max_wedge_gap_m=max_wedge_gap,
            max_obj_dim_m=max_obj_dim,
            max_direct_host_pen_m=max_direct_host_pen,
            max_back_cantilever_gap_m=max_back_cantilever_gap,
            max_collar_gap_m=max_collar_gap,
        )
        if fail_reasons:
            seating_issues.append(
                f"hybrid seated sub-part isl {sub_i} -> host {sorted(host_ids)} failed "
                + ", ".join(fail_reasons)
            )

    # S0: Also catch completely disconnected / floating secondary islands (`0` overlaps!) inside a hybrid mesh!
    prim_i = max(range(n_isl), key=lambda k: meta[k]["vol"])
    for sub_i in range(n_isl):
        if sub_i == prim_i or sub_i in sub_to_hosts:
            continue
        sub_isl = isls[sub_i]
        sub_m = meta[sub_i]
        larger_ids = [k for k in range(n_isl) if k != sub_i and meta[k]["vol"] > sub_m["vol"] and isl_bvhs[k] is not None]
        if not larger_ids:
            continue
        d_min_sep = float("inf")
        for vi in sub_isl["verts"]:
            p = bm.verts[vi].co
            for li in larger_ids:
                _loc, _nrm, _idx, d_l = isl_bvhs[li].find_nearest(p)
                if d_l is not None and float(d_l) < d_min_sep:
                    d_min_sep = float(d_l)
        if d_min_sep > 0.00025:
            seating_issues.append(
                f"hybrid disconnected sub-part isl {sub_i} failed S0_floating_disconnected_island({d_min_sep * 1000.0:.2f}mm > 0.25mm)"
            )
    return seating_issues


def audit_intra_mesh_clipping(
    objs,
    *,
    max_bvh_overlaps: int = 0,
    check_open_boundaries: bool = True,
    check_folded_caps: bool = True,
    profile: str | None = None,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL non-glass/non-organic meshes, ALL genres, ALL scales)
    rejecting:
      (a) SAME-ISLAND non-adjacent BVH self-intersections (`0` tolerance across ALL genres & modes!),
      (b) CROSS-ISLAND overlaps:
          - On `'monolithic'` objects (ALL arch/buildings/frames/doors/windows/vents, weapon receivers/
            handguards/housings/`vf_monolithic_shell`, and untagged meshes): `0` tolerance (HARD ERROR!).
          - On `'hybrid'` assembly objects (`vf_assembly_mode='hybrid'` or `vf_ugc_type` / `roblox-ugc`
            without Tier-1 monolithic locks): clean watertight seated sub-parts MUST pass ALL 6
            mathematical seating gates S1-S6 (`classify_intra_mesh_island_seating`, including S4
            zero inner-cavity poke-through & S6 zero flared wedge gap!).
      (c) adjacent folded inverted-normal cap faces (dihedral >= 175 deg + 2D overlap),
      (d) open boundary holes (`boundary_edges > 0` unless `vf_open_shell=True`), non-manifold
          edges (`>2` faces or wire edges), and n-gons (`>4` verts).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_exempt_organic_nature_or_cloth(o)
        and not bool(o.get("vf_allow_intra_clip"))
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    cos_175 = math.cos(math.radians(175.0))
    violations: list[str] = []

    for ob in meshes:
        assembly_mode = resolve_assembly_mode(ob, profile=profile)
        bm = _world_bmesh(ob, evaluated=False)
        try:
            if len(bm.faces) == 0:
                continue

            vert_isl, isls = _connected_islands_data(bm)
            face_isl = [vert_isl[f.verts[0].index] if f.verts else 0 for f in bm.faces]
            xs = [v.co.x for v in bm.verts]
            ys = [v.co.y for v in bm.verts]
            zs = [v.co.z for v in bm.verts]
            max_obj_dim = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) if xs else 0.35

            # (a) Non-adjacent intra-mesh BVH intersections, split into same-island vs cross-island
            bvh = BVHTree.FromBMesh(bm)
            same_isl_bvh: set[tuple[int, int]] = set()
            cross_isl_bvh: set[tuple[int, int]] = set()
            cross_isl_pairs: set[tuple[int, int]] = set()
            for i, j in bvh.overlap(bvh):
                if i >= j:
                    continue
                pair = (i, j)
                if pair in same_isl_bvh or pair in cross_isl_bvh:
                    continue
                fa, fb = bm.faces[i], bm.faces[j]
                va = {v.index for v in fa.verts}
                if any(v.index in va for v in fb.verts):
                    continue
                gi, gj = face_isl[i], face_isl[j]
                if gi == gj:
                    same_isl_bvh.add(pair)
                else:
                    cross_isl_bvh.add(pair)
                    cross_isl_pairs.add((gi, gj) if gi < gj else (gj, gi))

            same_hits = len(same_isl_bvh)
            cross_hits = len(cross_isl_bvh)
            seating_issues: list[str] = []
            if assembly_mode == "hybrid" and len(isls) >= 2:
                seating_issues = _evaluate_hybrid_island_seating(bm, isls, cross_isl_pairs, max_obj_dim)

            # (b) Adjacent folded inverted-normal cap faces (dihedral >= 175 deg + 2D overlap)
            folded_pairs: set[tuple[int, int]] = set()
            if check_folded_caps:
                for e in bm.edges:
                    if len(e.link_faces) != 2:
                        continue
                    f0, f1 = e.link_faces[0], e.link_faces[1]
                    if f0.normal.length < 0.5 or f1.normal.length < 0.5:
                        continue
                    if float(f0.normal.dot(f1.normal)) > cos_175:
                        continue
                    key = (f0.index, f1.index) if f0.index < f1.index else (f1.index, f0.index)
                    if key in folded_pairs:
                        continue
                    if _faces_2d_overlap_ratio(f0, f1) >= 0.02:
                        folded_pairs.add(key)

            # (c) Open boundary holes, non-manifold edges, and n-gons
            nm = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
            bd = sum(1 for e in bm.edges if e.is_boundary)
            ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
        finally:
            bm.free()

        issues: list[str] = []
        if same_hits > int(max_bvh_overlaps):
            issues.append(
                f"{same_hits} same-island non-adjacent BVH self-intersection(s)"
            )
        if cross_hits > int(max_bvh_overlaps):
            if assembly_mode != "hybrid":
                issues.append(
                    f"{cross_hits} non-adjacent intra-mesh BVH self-intersection(s) (clipping loose islands/rails/lugs/stacked boxes)"
                )
            elif seating_issues:
                issues.extend(seating_issues)
        elif assembly_mode == "hybrid" and seating_issues:
            issues.extend(seating_issues)
        if folded_pairs:
            issues.append(
                f"{len(folded_pairs)} folded inverted-normal cap face pair(s) (dihedral >= 175 deg with 2D overlap — concave cap triangulation bug!)"
            )
        if check_open_boundaries and bd > 0 and not bool(ob.get("vf_open_shell")):
            issues.append(f"{bd} open boundary edge(s) (watertight hole; tag vf_open_shell=True only if intentionally open)")
        if nm > 0:
            issues.append(f"{nm} non-manifold/wire edge(s)")
        if ngons > 0:
            issues.append(f"{ngons} n-gon face(s) (>4 verts)")

        if issues:
            hint = (
                " — seat closed watertight sub-parts cleanly via vflib.quadflow.seat_subpart_on_host_bmesh "
                "(0.4-1.5 mm shallow tuck, 0 cavity poke-through, 0 wedge gaps) or weld monolithic shells!"
                if assembly_mode == "hybrid"
                else " — weld into clean shared-vertex manifolds (vflib.quadflow.weld_mesh_islands_manifold / "
                "cap_concave_rail_profile_2quads / add_welded_picatinny_rail_on_shell_y)!"
            )
            violations.append(
                f"INTRA-MESH CLIPPING / MANIFOLD FAILURE on '{ob.name}': " + "; ".join(issues) + hint
            )

    return violations


def _face_2d_obb_and_min_angle(f) -> tuple[float, float, float, float]:
    """Return `(obb_aspect, min_angle_deg, obb_long, obb_short)` for a 3- or 4-vert BMesh face."""
    n = f.normal
    nv = len(f.verts)
    if n.length < 1e-8 or nv < 3:
        return 1.0, 90.0, 0.0, 0.0
    u_h, v_h = _ortho_basis_for_plane(n.normalized())
    pts3 = [v.co for v in f.verts]
    pts2 = [(float(p.dot(u_h)), float(p.dot(v_h))) for p in pts3]

    min_ang = 180.0
    for i in range(nv):
        a = pts3[(i - 1) % nv] - pts3[i]
        b = pts3[(i + 1) % nv] - pts3[i]
        la, lb = a.length, b.length
        if la > 1e-9 and lb > 1e-9:
            cval = max(-1.0, min(1.0, float(a.dot(b)) / (la * lb)))
            ang = math.degrees(math.acos(cval))
            if ang < min_ang:
                min_ang = ang
        else:
            min_ang = 0.0

    best_area = float("inf")
    best_long = 0.0
    best_short = 0.0
    for i in range(nv):
        x0, y0 = pts2[i]
        x1, y1 = pts2[(i + 1) % nv]
        dx, dy = x1 - x0, y1 - y0
        el = math.hypot(dx, dy)
        if el < 1e-12:
            continue
        ex, ey = dx / el, dy / el
        us = [px * ex + py * ey for px, py in pts2]
        vs = [-px * ey + py * ex for px, py in pts2]
        su = max(us) - min(us)
        sv = max(vs) - min(vs)
        ar = su * sv
        if ar < best_area:
            best_area = ar
            best_long = max(su, sv)
            best_short = min(su, sv)

    if best_long <= 1e-12:
        return 1.0, min_ang, 0.0, 0.0
    if best_short <= 1e-12:
        return 1e9, min_ang, best_long, 0.0
    return best_long / best_short, min_ang, best_long, best_short


def audit_elongated_wrapped_faces(
    objs,
    *,
    max_flat_aspect: float = 10.0,
    min_quad_angle_deg: float = 22.0,
    min_tri_angle_deg: float = 15.0,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL rigid hard-surface meshes, ALL genres) rejecting
    long wrapped needle quads/tris (`obb_aspect > 10.0`) and acute skewed flat panels
    (`< 22 deg` quads / `< 15 deg` tris) sharing a coplanar long edge (`dihedral <= 2.5 deg`),
    while exempting bevel strips, standalone thin trim planks, CAD B-Rep, and organic meshes.
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not _is_cad_brep_mesh(o)
        and not bool(o.get("vf_allow_elongated_faces"))
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    for ob in meshes:
        bm = _world_bmesh(ob, evaluated=False)
        bad_count = 0
        worst_asp = 0.0
        worst_ang = 180.0
        try:
            n_faces_total = len(bm.faces)
            n_quads_total = sum(1 for f in bm.faces if len(f.verts) == 4)
            quad_pct = 100.0 * n_quads_total / max(1, n_faces_total)
            is_pre_triangulated = quad_pct < 20.0

            for f in bm.faces:
                nv = len(f.verts)
                if nv not in (3, 4) or f.normal.length < 0.5 or f.calc_area() < 1e-10:
                    continue
                obb_asp, min_ang, _l_long, _w_short = _face_2d_obb_and_min_angle(f)
                # Fast pre-reject for healthy faces
                if obb_asp <= float(max_flat_aspect) and (
                    (nv == 4 and min_ang >= float(min_quad_angle_deg))
                    or (nv == 3 and min_ang >= float(min_tri_angle_deg))
                ):
                    continue

                e_lens = [float(e.calc_length()) for e in f.edges]
                max_el = max(e_lens) if e_lens else 0.0
                if max_el < 1e-9:
                    continue

                has_coplanar_long = False
                smooth_curved_long = False
                smooth_coplanar_long = False
                coplanar_edges = []
                coplanar_long_edges = []
                crease_edges = []
                for e, el in zip(f.edges, e_lens):
                    if len(e.link_faces) != 2:
                        continue
                    dih = _edge_dihedral_deg(e)
                    if dih <= 2.5:
                        coplanar_edges.append((e, el))
                        if el >= 0.35 * max_el:
                            coplanar_long_edges.append((e, el))
                            has_coplanar_long = True
                            if e.smooth and f.smooth:
                                smooth_coplanar_long = True
                    else:
                        crease_edges.append((e, el, dih))
                        if el >= 0.35 * max_el and 2.5 < dih < 55.0 and e.smooth and f.smooth:
                            smooth_curved_long = True

                # Exempt triangulated standalone thin rim/plank strips (e.g. a narrow 4x58 mm rim
                # rectangle split diagonally into 2 twin triangles whose combined outer long edges
                # are ALL creases > 2.5 deg, never coplanar with any surrounding flat panel!)
                if has_coplanar_long and nv == 3 and len(coplanar_long_edges) == 1:
                    e_diag = coplanar_long_edges[0][0]
                    f_twin = e_diag.link_faces[0] if e_diag.link_faces[1] is f else e_diag.link_faces[1]
                    if len(f_twin.verts) == 3:
                        outer_edges = [oe for oe in f.edges if oe is not e_diag] + [
                            oe for oe in f_twin.edges if oe is not e_diag
                        ]
                        outer_max = max((float(oe.calc_length()) for oe in outer_edges), default=0.0)
                        if outer_max > 1e-9 and not any(
                            float(oe.calc_length()) >= 0.35 * outer_max
                            and len(oe.link_faces) == 2
                            and _edge_dihedral_deg(oe) <= 2.5
                            for oe in outer_edges
                        ):
                            has_coplanar_long = False

                # On already-triangulated meshes (`quad_pct < 20%`, e.g. `finalize_part` UGC domes
                # or exported GLB/FBX), single-diagonal splits of clean circular cap/dome quads create
                # moderate-aspect triangles (~4-15x); only flag true multi-edge wrapped needle strips!
                if is_pre_triangulated and nv == 3 and obb_asp <= max(float(max_flat_aspect) * 2.0, 20.0):
                    continue

                # Exempt clean circular-cap outer chord quads (`_cap_ring_quads`: 1 straight chord
                # + 3 equal-length arc edges on a >= 20 deg cylindrical rim crease) and circular cap fans
                is_circ_cap_face = False
                if nv == 3 and any(_is_circular_cap_center(v) for v in f.verts):
                    is_circ_cap_face = True
                elif nv == 4 and len(coplanar_edges) == 1 and len(crease_edges) == 3:
                    arc_lens = [el for _e, el, dih in crease_edges if dih >= 20.0]
                    if len(arc_lens) == 3 and max(arc_lens) > 1e-9 and (min(arc_lens) / max(arc_lens)) >= 0.75:
                        is_circ_cap_face = True

                # High-segment tangent fillet arc strip transitioning smoothly into a flat wall
                is_bevel_strip = bool(
                    is_circ_cap_face
                    or (
                        nv == 4
                        and min_ang >= 72.0
                        and smooth_curved_long
                        and smooth_coplanar_long
                    )
                )

                if classify_elongated_flat_face(
                    obb_asp,
                    min_ang,
                    nv,
                    has_coplanar_long,
                    is_bevel_strip=is_bevel_strip,
                    max_flat_aspect=max_flat_aspect,
                    min_quad_angle_deg=min_quad_angle_deg,
                    min_tri_angle_deg=min_tri_angle_deg,
                ):
                    bad_count += 1
                    if obb_asp > worst_asp:
                        worst_asp = obb_asp
                    if min_ang < worst_ang:
                        worst_ang = min_ang
        finally:
            bm.free()

        if bad_count > 0:
            violations.append(
                f"ELONGATED / SKEWED FLAT FACE FAILURE on '{ob.name}': {bad_count} wrapped/skewed coplanar "
                f"flat face(s) (worst_obb_aspect={worst_asp:.1f}x > {max_flat_aspect:.1f}x, "
                f"min_angle={worst_ang:.1f} deg) — preserve structural bay-boundary supporting loops "
                f"(`preserve_bay_boundaries=True`, `max_quad_aspect=8.0`) instead of crushing margins into needle strips!"
            )

    return violations


def _is_circular_cap_center(v) -> bool:
    """True iff `v` is the radial center pole of a uniform circular/polygonal triangle fan cap."""
    val = len(v.link_edges)
    lfaces = list(v.link_faces)
    if val < 6 or len(lfaces) != val:
        return False
    if any(len(f.verts) != 3 or f.normal.length < 0.5 for f in lfaces):
        return False
    nbrs = [e.other_vert(v).co for e in v.link_edges]
    radii = [(p - v.co).length for p in nbrs]
    r_min, r_max = min(radii), max(radii)
    if r_max < 1e-8 or (r_min / r_max) < 0.80:
        return False
    ref_n = Vector((0.0, 0.0, 0.0))
    for f in lfaces:
        ref_n += f.normal
    if ref_n.length < 0.5 * len(lfaces):
        return False
    ref_n.normalize()
    u_h, v_h = _ortho_basis_for_plane(ref_n)
    angles: list[float] = []
    cx = cy = 0.0
    r_mean = sum(radii) / len(radii)
    for p in nbrs:
        d = p - v.co
        du = float(d.dot(u_h))
        dv = float(d.dot(v_h))
        cx += du
        cy += dv
        angles.append(math.atan2(dv, du))
    cx /= len(nbrs)
    cy /= len(nbrs)
    if math.hypot(cx, cy) > 0.20 * r_mean:
        return False
    angles.sort()
    max_gap = 0.0
    for k in range(len(angles)):
        a0 = angles[k]
        a1 = angles[(k + 1) % len(angles)]
        gap = (a1 - a0) if k + 1 < len(angles) else (a1 + 2.0 * math.pi - a0)
        if gap > max_gap:
            max_gap = gap
    return max_gap <= math.radians(75.0)


def _is_flat_cutout_perimeter_pole(v, cos_flat: float) -> bool:
    """True iff `v` sits on a flat panel cutout/bay perimeter with >= 5 coplanar faces
    fanning from `v` on the same plane and touching (or 1-hop adjacent to) a crease/cutout edge."""
    lfaces = [f for f in v.link_faces if f.normal.length > 0.5]
    if len(lfaces) < 5:
        return False
    best_cluster = 0
    for f in lfaces:
        ni = f.normal
        cnt = sum(1 for g in lfaces if float(ni.dot(g.normal)) >= cos_flat)
        if cnt > best_cluster:
            best_cluster = cnt
    if best_cluster < 5:
        return False
    for e in v.link_edges:
        if e.is_boundary or _edge_dihedral_deg(e) >= 20.0:
            return True
    for e in v.link_edges:
        ov = e.other_vert(v)
        for oe in ov.link_edges:
            if oe.is_boundary or _edge_dihedral_deg(oe) >= 20.0:
                return True
    return False


def audit_flat_starburst_fans(
    objs,
    *,
    min_starburst_valence: int = 7,
    min_starburst_tris: int = 4,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL rigid hard-surface meshes, ALL genres) rejecting
    flat-face cutout starburst poles (`valence >= 7` with `>= 4` incident tris, OR flat cutout/bay
    perimeter vertices with `valence >= 8`), while exempting uniform circular cap centers!
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_organic_or_deforming_surface(o)
        and not _is_cad_brep_mesh(o)
        and not bool(o.get("vf_allow_starburst_fans"))
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    cos_flat = math.cos(math.radians(5.0))
    violations: list[str] = []

    for ob in meshes:
        bm = _world_bmesh(ob, evaluated=False)
        hits: list[tuple[int, int, int, bool]] = []
        try:
            for v in bm.verts:
                val = len(v.link_edges)
                if val < int(min_starburst_valence):
                    continue
                n_inc_tris = sum(1 for f in v.link_faces if len(f.verts) == 3)
                is_circ = _is_circular_cap_center(v)
                is_cut_perim = (not is_circ) and (val > 7) and _is_flat_cutout_perimeter_pole(v, cos_flat)
                if classify_starburst_vertex(
                    val,
                    n_inc_tris,
                    is_circ,
                    is_cutout_perimeter=is_cut_perim,
                    min_starburst_valence=min_starburst_valence,
                    min_starburst_tris=min_starburst_tris,
                    max_cutout_perimeter_valence=7,
                ):
                    hits.append((v.index, val, n_inc_tris, is_cut_perim))
        finally:
            bm.free()

        if hits:
            max_v = max(h[1] for h in hits)
            max_t = max(h[2] for h in hits)
            violations.append(
                f"FLAT STARBURST FAN FAILURE on '{ob.name}': {len(hits)} radial starburst pole(s) "
                f"(max_valence={max_v}, max_incident_tris={max_t}) — replace radial bay-corner fan dumps "
                f"with vflib.quadflow.emit_cutout_concentric_bay_grid (1 concentric quad holding loop + "
                f"orthogonal quad bridges + full-height vertical bay dividers, max valence <= 5)!"
            )

    return violations


def _fit_plane_newell(pts: list[Vector], ref_normal: Vector) -> tuple[Vector, Vector]:
    """Compute `(centroid, unit_normal)` via Newell's method on an ordered loop of 3D points,
    falling back to largest cross-product triad; oriented to agree with `ref_normal`."""
    n = len(pts)
    ctr = sum(pts, Vector((0.0, 0.0, 0.0))) / max(1, n)
    nx = ny = nz = 0.0
    for i in range(n):
        p0 = pts[i] - ctr
        p1 = pts[(i + 1) % n] - ctr
        nx += (p0.y - p1.y) * (p0.z + p1.z)
        ny += (p0.z - p1.z) * (p0.x + p1.x)
        nz += (p0.x - p1.x) * (p0.y + p1.y)
    nrm = Vector((nx, ny, nz))
    if nrm.length < 1e-10 and n >= 3:
        best_c = Vector((0.0, 0.0, 0.0))
        for i in range(1, n - 1):
            c = (pts[i] - pts[0]).cross(pts[i + 1] - pts[0])
            if c.length > best_c.length:
                best_c = c
        nrm = best_c
    if nrm.length < 1e-10:
        nrm = ref_normal.normalized()
    else:
        nrm.normalize()
    if float(nrm.dot(ref_normal)) < 0.0:
        nrm = -nrm
    return ctr, nrm


def audit_shell_rim_alignment_and_solidify(
    objs,
    *,
    max_rim_tilt_deg: float = 6.0,
    max_wall_ratio: float = 1.65,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate (ALL non-organic meshes, ALL genres) rejecting:
      1. Active `SIMPLE` `SOLIDIFY` modifiers on angled/chamfered/open shells (must use Complex
         Solidify `NON_MANIFOLD` + `CONSTRAINTS` + `FLAT` via `vflib.quadflow.add_complex_solidify`!).
      2. Hollow shell end-rim rings tilted `> max_rim_tilt_deg` (default `6 deg`) off their
         outer rim cut plane (supports both single-plane and multi-plane stepped/cutback rims!)
         OR exhibiting uneven cross-section wall thickness (`wall_thickness_ratio > max_wall_ratio`,
         default `1.65`).

    Exempts `vf_beveled_rim=True` (for rim tilt) and `vf_variable_wall_shell=True` (for wall ratio).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
        and not _is_glass_or_neon_or_helper(o)
        and not _is_exempt_organic_nature_or_cloth(o)
        and not _is_cad_brep_mesh(o)
    ]
    if not meshes:
        return []

    bpy.context.view_layer.update()
    violations: list[str] = []

    for ob in meshes:
        obj_issues: list[str] = []

        # 1. Active SOLIDIFY modifier mode check
        solid_mods = [
            md for md in (ob.modifiers or ())
            if md.type == "SOLIDIFY" and (md.show_viewport or md.show_render)
        ]
        if solid_mods:
            bm_base = _world_bmesh(ob, evaluated=False)
            try:
                has_angled = any(e.is_boundary for e in bm_base.edges) or any(
                    len(e.link_faces) == 2 and (10.0 < _edge_dihedral_deg(e) < 170.0)
                    for e in bm_base.edges
                )
            finally:
                bm_base.free()
            for md in solid_mods:
                s_mode = str(getattr(md, "solidify_mode", "EXTRUDE") or "EXTRUDE").upper()
                tags = classify_shell_rim_alignment(
                    0.0,
                    1.0,
                    solidify_mode=s_mode,
                    has_angled_corners=has_angled,
                    max_rim_tilt_deg=max_rim_tilt_deg,
                    max_wall_ratio=max_wall_ratio,
                )
                if "simple_solidify" in tags:
                    obj_issues.append(
                        f"SOLIDIFY modifier '{md.name}' uses SIMPLE/EXTRUDE mode on angled/open shell "
                        f"(use Complex Solidify NON_MANIFOLD + CONSTRAINTS + FLAT via vflib.quadflow.add_complex_solidify)"
                    )

        # 2. Hollow shell end-rim alignment & cross-section wall-thickness uniformity check
        exempt_tilt = bool(ob.get("vf_beveled_rim"))
        exempt_ratio = bool(ob.get("vf_variable_wall_shell"))
        if exempt_tilt and exempt_ratio:
            if obj_issues:
                violations.append(f"SHELL RIM / SOLIDIFY FAILURE on '{ob.name}': " + "; ".join(obj_issues))
            continue

        bm = _world_bmesh(ob, evaluated=True)
        try:
            # Find candidate rim-bridge quads connecting anti-parallel outer & inner shell walls
            # Map face_index -> (ea, eb, fa, fb, spoke_e1, spoke_e2)
            bridge_info: dict[int, tuple] = {}
            spoke_to_faces: dict[int, list[int]] = {}
            for f in bm.faces:
                if len(f.verts) != 4 or f.normal.length < 0.5 or f.calc_area() < 1e-10:
                    continue
                edges_cyc = [lp.edge for lp in f.loops]
                for idx_a, idx_b, s1_i, s2_i in ((0, 2, 1, 3), (1, 3, 0, 2)):
                    ea, eb = edges_cyc[idx_a], edges_cyc[idx_b]
                    if len(ea.link_faces) != 2 or len(eb.link_faces) != 2:
                        continue
                    fa = ea.link_faces[0] if ea.link_faces[1] is f else ea.link_faces[1]
                    fb = eb.link_faces[0] if eb.link_faces[1] is f else eb.link_faces[1]
                    if fa.normal.length < 0.5 or fb.normal.length < 0.5:
                        continue
                    if float(fa.normal.dot(fb.normal)) > -0.55:
                        continue
                    if abs(float(fa.normal.dot(f.normal))) >= 0.90 or abs(float(fb.normal.dot(f.normal))) >= 0.90:
                        continue
                    ma = 0.5 * (ea.verts[0].co + ea.verts[1].co)
                    mb = 0.5 * (eb.verts[0].co + eb.verts[1].co)
                    d_ab = ma - mb
                    if float(d_ab.dot(fa.normal)) <= 0.0 or float((-d_ab).dot(fb.normal)) <= 0.0:
                        continue
                    sp1, sp2 = edges_cyc[s1_i], edges_cyc[s2_i]
                    bridge_info[f.index] = (ea, eb, fa, fb, sp1, sp2)
                    spoke_to_faces.setdefault(sp1.index, []).append(f.index)
                    spoke_to_faces.setdefault(sp2.index, []).append(f.index)
                    break

            # Connected rim-bridge rings via shared radial spoke edges
            visited_f: set[int] = set()
            worst_tilt_overall = 0.0
            worst_ratio_overall = 1.0
            worst_wall_mm = (0.0, 0.0)

            for start_fi in bridge_info:
                if start_fi in visited_f:
                    continue
                ring_fis: list[int] = []
                stack = [start_fi]
                visited_f.add(start_fi)
                while stack:
                    cur = stack.pop()
                    ring_fis.append(cur)
                    cur_f = bm.faces[cur]
                    sp1, sp2 = bridge_info[cur][4], bridge_info[cur][5]
                    for sp in (sp1, sp2):
                        for nbr in spoke_to_faces.get(sp.index, ()):
                            if nbr in visited_f:
                                continue
                            if float(cur_f.normal.dot(bm.faces[nbr].normal)) > 0.15:
                                visited_f.add(nbr)
                                stack.append(nbr)

                if len(ring_fis) < 5:
                    continue

                # Distinguish true hollow-shell end rims (`||mean(n_rim)|| >= 0.50`) from through-hole window/slot tunnels (~0)
                mean_n = Vector((0.0, 0.0, 0.0))
                for fi in ring_fis:
                    mean_n += bm.faces[fi].normal
                mean_n /= float(len(ring_fis))
                if mean_n.length < 0.50:
                    continue
                n_axis = mean_n.normalized()

                # Classify each bridge face's outer edge vs inner cavity edge around ring centroid
                ring_mids = []
                for fi in ring_fis:
                    ea, eb, _, _, _, _ = bridge_info[fi]
                    ring_mids.append(0.5 * (ea.verts[0].co + ea.verts[1].co))
                    ring_mids.append(0.5 * (eb.verts[0].co + eb.verts[1].co))
                ring_ctr = sum(ring_mids, Vector((0.0, 0.0, 0.0))) / max(1, len(ring_mids))

                classified: list[tuple[int, object, object, object, object]] = []
                for fi in ring_fis:
                    ea, eb, fa, fb, _, _ = bridge_info[fi]
                    ma = 0.5 * (ea.verts[0].co + ea.verts[1].co)
                    mb = 0.5 * (eb.verts[0].co + eb.verts[1].co)
                    sa = float((ma - ring_ctr).dot(fa.normal))
                    sb = float((mb - ring_ctr).dot(fb.normal))
                    if sa > 0.0 and sb < 0.0:
                        classified.append((fi, ea, eb, fa, fb))
                    elif sb > 0.0 and sa < 0.0:
                        classified.append((fi, eb, ea, fb, fa))

                if len(classified) < max(5, int(0.75 * len(ring_fis))):
                    continue

                # Require >= 170 deg angular wrap around ring centroid perpendicular to n_axis
                # (covers both 360 deg closed hollow tubes/handguards AND ~210-270 deg open U-hoods!)
                u_ax, v_ax = _ortho_basis_for_plane(n_axis)
                ang_list = []
                for _fi, e_out, _e_in, _f_out, _f_in in classified:
                    m_out = 0.5 * (e_out.verts[0].co + e_out.verts[1].co) - ring_ctr
                    ang_list.append(math.atan2(float(m_out.dot(v_ax)), float(m_out.dot(u_ax))))
                ang_list.sort()
                max_ang_gap = 0.0
                for k in range(len(ang_list)):
                    a0 = ang_list[k]
                    a1 = ang_list[(k + 1) % len(ang_list)]
                    gap = (a1 - a0) if k + 1 < len(ang_list) else (a1 + 2.0 * math.pi - a0)
                    if gap > max_ang_gap:
                        max_ang_gap = gap
                if (2.0 * math.pi - max_ang_gap) < math.radians(170.0):
                    continue

                # Measure cross-section perpendicular wall thickness around this hollow rim ring
                t_vals: list[float] = []
                for _fi, e_out, e_in, f_out, _f_in in classified:
                    if e_out.calc_length() < 0.0005:
                        continue
                    m_out = 0.5 * (e_out.verts[0].co + e_out.verts[1].co)
                    m_in = 0.5 * (e_in.verts[0].co + e_in.verts[1].co)
                    t_perp = abs(float((m_out - m_in).dot(f_out.normal)))
                    if t_perp > 1e-5:
                        t_vals.append(t_perp)
                ring_ratio = 1.0
                if not exempt_ratio and len(t_vals) >= 4:
                    t_min, t_max = min(t_vals), max(t_vals)
                    if t_min > 1e-5:
                        ring_ratio = t_max / t_min
                        if ring_ratio > worst_ratio_overall:
                            worst_ratio_overall = ring_ratio
                            worst_wall_mm = (t_min * 1000.0, t_max * 1000.0)

                # Measure rim normal tilt off outer-rim plane (supports both 1-plane and multi-plane cutback rims!)
                ring_tilt = 0.0
                if not exempt_tilt:
                    # Collect unique outer rim vertices
                    out_v_seen: set[int] = set()
                    out_pts: list[Vector] = []
                    for _fi, e_out, _e_in, _f_out, _f_in in classified:
                        for v in e_out.verts:
                            if v.index not in out_v_seen:
                                out_v_seen.add(v.index)
                                out_pts.append(v.co.copy())

                    # Order outer points angularly around n_axis for Newell plane fit
                    out_pts_ord = sorted(
                        out_pts,
                        key=lambda p: math.atan2(float((p - ring_ctr).dot(v_ax)), float((p - ring_ctr).dot(u_ax))),
                    )
                    p_ctr, n_p_all = _fit_plane_newell(out_pts_ord, n_axis)
                    max_out_dev = max(abs(float((p - p_ctr).dot(n_p_all))) for p in out_pts_ord)

                    if max_out_dev <= 0.00025:
                        # Single-plane rim: every rim bridge face normal must match outer rim plane normal
                        for fi, _eo, _ei, _fo, _fi_ in classified:
                            fn = bm.faces[fi].normal
                            dot_p = max(-1.0, min(1.0, float(fn.dot(n_p_all))))
                            ang_d = math.degrees(math.acos(dot_p))
                            if ang_d > ring_tilt:
                                ring_tilt = ang_d
                    else:
                        # Multi-plane rim (e.g. upper vertical plane + lower 45-deg chin cutback):
                        # Fit local plane ONLY when BOTH endpoints of `e_out` and `nbr_eo` lie on the
                        # same supported outer plane (>= 4 outer vertices within 0.25 mm); for fold-crossing
                        # transition faces, measure radial inward/outward funnel tilt against `f_out.normal`!
                        cls_map = {fi: (e_out, f_out) for fi, e_out, _ei, f_out, _fi_ in classified}
                        for fi, e_out, _ei, f_out, _fi_ in classified:
                            sp1, sp2 = bridge_info[fi][4], bridge_info[fi][5]
                            o0, o1 = e_out.verts[0], e_out.verts[1]
                            local_planes: list[Vector] = []
                            for sp in (sp1, sp2):
                                for nbr_fi in spoke_to_faces.get(sp.index, ()):
                                    if nbr_fi == fi or nbr_fi not in cls_map:
                                        continue
                                    nbr_eo = cls_map[nbr_fi][0]
                                    shared = set(e_out.verts) & set(nbr_eo.verts)
                                    if len(shared) != 1:
                                        continue
                                    vs = next(iter(shared))
                                    va = o1 if o0 is vs else o0
                                    vb = nbr_eo.verts[1] if nbr_eo.verts[0] is vs else nbr_eo.verts[0]
                                    d1 = va.co - vs.co
                                    d2 = vb.co - vs.co
                                    cr = d1.cross(d2)
                                    if cr.length <= 1e-8 * max(d1.length * d2.length, 1e-8):
                                        continue
                                    if cr.length / max(d1.length * d2.length, 1e-12) < 0.15:
                                        continue  # nearly collinear outer edges -> plane underdetermined
                                    n_loc = cr.normalized()
                                    if float(n_loc.dot(n_axis)) < 0.0:
                                        n_loc = -n_loc
                                    # Verify plane is supported by >= 4 outer vertices AND contains both edges cleanly
                                    n_sup = sum(
                                        1 for p in out_pts if abs(float((p - vs.co).dot(n_loc))) <= 0.00025
                                    )
                                    if n_sup >= 4:
                                        local_planes.append(n_loc)
                            fn = bm.faces[fi].normal
                            if local_planes:
                                # Pick best-matching supported outer rim plane for this face
                                best_ang = min(
                                    math.degrees(math.acos(max(-1.0, min(1.0, float(fn.dot(nl))))))
                                    for nl in local_planes
                                )
                                if best_ang > ring_tilt:
                                    ring_tilt = best_ang
                            elif abs(float(f_out.normal.dot(n_axis))) < 0.25:
                                # Fold-crossing transition rim face: verify zero radial funnel tilt (`fn . f_out == 0`)
                                rad_tilt = math.degrees(math.asin(min(1.0, abs(float(fn.dot(f_out.normal))))))
                                if rad_tilt > ring_tilt:
                                    ring_tilt = rad_tilt

                    if ring_tilt > worst_tilt_overall:
                        worst_tilt_overall = ring_tilt

            tags = classify_shell_rim_alignment(
                0.0 if exempt_tilt else worst_tilt_overall,
                1.0 if exempt_ratio else worst_ratio_overall,
                solidify_mode=None,
                max_rim_tilt_deg=max_rim_tilt_deg,
                max_wall_ratio=max_wall_ratio,
            )
            if "rim_tilt" in tags:
                obj_issues.append(
                    f"skewed hollow shell end rim (max_rim_tilt={worst_tilt_overall:.1f} deg > {max_rim_tilt_deg:.1f} deg — "
                    f"project outer & inner rims coplanar via vflib.quadflow.project_rim_ring_coplanar or Complex Solidify boundary='FLAT'!)"
                )
            if "wall_thickness_ratio" in tags:
                obj_issues.append(
                    f"uneven hollow shell wall thickness ({worst_wall_mm[0]:.2f}..{worst_wall_mm[1]:.2f} mm, "
                    f"ratio={worst_ratio_overall:.2f}x > {max_wall_ratio:.2f}x — compute exact perpendicular inner profile "
                    f"via vflib.quadflow.build_even_thickness_hollow_shell_profile!)"
                )
        finally:
            bm.free()

        if obj_issues:
            violations.append(
                f"SHELL RIM / SOLIDIFY FAILURE on '{ob.name}': " + "; ".join(obj_issues)
            )

    return violations


def classify_cylinder_twist_and_warp(
    max_quad_warp_deg: float,
    max_axial_twist_deg: float,
    max_ring_angle_ratio: float,
    *,
    max_allowed_quad_warp_deg: float = 28.0,
    max_allowed_axial_twist_deg: float = 22.0,
    max_allowed_angle_ratio: float = 2.4,
) -> list[str]:
    """Pure-Python classifier for `audit_cylinder_twist_and_circularity` (testable without Blender)."""
    tags: list[str] = []
    if float(max_quad_warp_deg) > float(max_allowed_quad_warp_deg):
        tags.append("warped_quad")
    if float(max_axial_twist_deg) > float(max_allowed_axial_twist_deg):
        tags.append("cylinder_axial_twist")
    if float(max_ring_angle_ratio) > float(max_allowed_angle_ratio):
        tags.append("clustered_ring_angles")
    return tags


def audit_cylinder_twist_and_circularity(
    objs,
    *,
    max_quad_warp_deg: float = 28.0,
    max_axial_twist_deg: float = 22.0,
    max_ring_angle_ratio: float = 2.4,
) -> list[str]:
    """UNIVERSAL HARD QA ERROR gate catching warped/sheared hard-surface quads and corkscrew-twisted or
    lopsided cylindrical bosses/tubes across ALL Velum Forge categories (weapons, vehicles, CAD, arch, props, UGC).

    Flags:
      1. Non-planar warped quads (`dihedral warp > max_quad_warp_deg`) on rigid hard-surface meshes (catches
         twisted transitions, sheared boss bases, and mismatched ring alignments!).
      2. Corkscrew-twisted cylindrical/boss side quads (`axial circumferential shear > max_axial_twist_deg`
         between consecutive rings of a smooth-shaded cylindrical loft!).
      3. Severely clustered angular spacing (`max_dtheta / min_dtheta > max_ring_angle_ratio`) on closed
         smooth-shaded circular rings (`>= 8` verts, radial uniformity `< 15%` — catches mapping non-uniform
         rectangular boundary corners directly onto a 3D circular cylinder!).
    """
    meshes = [
        o for o in (objs or [])
        if o is not None and o.type == "MESH" and o.data is not None and len(o.data.polygons) > 0
    ]
    if not meshes:
        return []

    violations: list[str] = []
    for ob in meshes:
        if bool(ob.get("vf_exempt_cylinder_twist")):
            continue
        is_organic = _is_organic_or_deforming_surface(ob)
        bm = _world_bmesh(ob)
        try:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.faces.ensure_lookup_table()
            bm.normal_update()

            worst_warp = 0.0
            warped_count = 0
            # 1. Non-planar warped quad check on rigid hard-surface meshes
            if not is_organic:
                for f in bm.faces:
                    if len(f.verts) != 4 or f.calc_area() < 1e-7:
                        continue
                    p0, p1, p2, p3 = (v.co for v in f.verts)
                    e_min = min((p1 - p0).length, (p2 - p1).length, (p3 - p2).length, (p0 - p3).length)
                    if e_min < 0.0005:
                        continue
                    n1 = (p1 - p0).cross(p2 - p0)
                    n2 = (p2 - p0).cross(p3 - p0)
                    if n1.length < 1e-10 or n2.length < 1e-10:
                        continue
                    dot_a = max(-1.0, min(1.0, float(n1.normalized().dot(n2.normalized()))))
                    warp_a = math.degrees(math.acos(dot_a))
                    # Check alternate diagonal as well (take min dihedral of the two triangulations)
                    n3 = (p2 - p1).cross(p3 - p1)
                    n4 = (p3 - p1).cross(p0 - p1)
                    if n3.length > 1e-10 and n4.length > 1e-10:
                        dot_b = max(-1.0, min(1.0, float(n3.normalized().dot(n4.normalized()))))
                        warp_b = math.degrees(math.acos(dot_b))
                        warp = min(warp_a, warp_b)
                    else:
                        warp = warp_a
                    if warp > float(max_quad_warp_deg):
                        warped_count += 1
                        if warp > worst_warp:
                            worst_warp = warp

            # 2. Smooth-shaded cylindrical ring uniformity & axial corkscrew twist check
            #    Identify smooth-shaded ring edges (both adjacent faces smooth & dihedral < 48 deg)
            #    and closed planar loops of >= 8 vertices with near-constant radius!
            worst_twist = 0.0
            worst_ang_ratio = 1.0
            # Group smooth-shaded edges into planar rings sharing an axial coordinate (X, Y, or Z)
            # or general plane normal across smooth quad strips
            cand_rings: list[tuple[list[Any], Vector, Vector]] = []
            visited_ring_edges: set[int] = set()
            for e0 in bm.edges:
                if e0.index in visited_ring_edges or len(e0.link_faces) != 2:
                    continue
                f0, f1 = e0.link_faces[0], e0.link_faces[1]
                if not (f0.smooth or f1.smooth):
                    continue
                # Skip flat cap interior chords (both adjacent faces coplanar & flat-shaded)
                if not f0.smooth and not f1.smooth:
                    continue
                if f0.normal.length > 0.5 and f1.normal.length > 0.5:
                    if float(f0.normal.dot(f1.normal)) > 0.9995 and not (f0.smooth and f1.smooth):
                        continue
                # Must be a quad-strip ring edge (not a flat cap chord inside a non-smooth cap)
                if len(f0.verts) != 4 and len(f1.verts) != 4:
                    continue
                # Walk TRUE topological quad-strip ring: at each vertex, step ONLY to an edge
                # that shares NO face with `prev_e` (topologically impossible to turn onto an axial spoke,
                # bevel diagonal, or flat cap chord!).
                v_a, v_b = e0.verts[0], e0.verts[1]
                loop_vs = [v_a, v_b]
                loop_es = [e0]
                cur_v = v_b
                prev_v = v_a
                ok_loop = False
                for _ in range(96):
                    d_prev = cur_v.co - prev_v.co
                    if d_prev.length < 1e-7:
                        break
                    d_prev_u = d_prev.normalized()
                    prev_e = loop_es[-1]
                    prev_faces = set(prev_e.link_faces)
                    best_e = None
                    best_dot = math.cos(math.radians(60.0))
                    for ne in cur_v.link_edges:
                        if ne is prev_e or len(ne.link_faces) != 2:
                            continue
                        nf0, nf1 = ne.link_faces[0], ne.link_faces[1]
                        if not (nf0.smooth or nf1.smooth):
                            continue
                        # Topological quad-loop rule: next ring edge MUST NOT share a face with `prev_e`!
                        if (nf0 in prev_faces) or (nf1 in prev_faces):
                            continue
                        nv = ne.other_vert(cur_v)
                        dv = nv.co - cur_v.co
                        if dv.length < 1e-7:
                            continue
                        dp = float(dv.normalized().dot(d_prev_u))
                        if dp > best_dot:
                            best_dot = dp
                            best_e = ne
                    if best_e is None:
                        break
                    nxt_v = best_e.other_vert(cur_v)
                    loop_es.append(best_e)
                    if nxt_v is v_a:
                        ok_loop = True
                        break
                    if nxt_v in loop_vs:
                        break
                    loop_vs.append(nxt_v)
                    prev_v, cur_v = cur_v, nxt_v

                for le in loop_es:
                    visited_ring_edges.add(le.index)
                if not ok_loop or len(loop_vs) < 8:
                    continue

                # Compute best-fit ring plane via Newell normal & check strict ring planarity
                pts = [v.co for v in loop_vs]
                n_ring = Vector((0.0, 0.0, 0.0))
                nl = len(pts)
                for k in range(nl):
                    pa, pb = pts[k], pts[(k + 1) % nl]
                    n_ring.x += (pa.y - pb.y) * (pa.z + pb.z)
                    n_ring.y += (pa.z - pb.z) * (pa.x + pb.x)
                    n_ring.z += (pa.x - pb.x) * (pa.y + pb.y)
                if n_ring.length < 1e-9:
                    continue
                n_ring.normalize()
                ctr = sum(pts, Vector((0.0, 0.0, 0.0))) / float(nl)
                max_oop = max(abs(float((p - ctr).dot(n_ring))) for p in pts)
                if max_oop > 0.00035:
                    continue
                # Verify every ring edge actually lies on a lateral cylinder/boss ring (at least one adjacent
                # face is smooth AND roughly perpendicular to `n_ring`, i.e., |f.normal . n_ring| < 0.75!)
                if not all(
                    any(lf.smooth and abs(float(lf.normal.dot(n_ring))) < 0.78 for lf in le.link_faces)
                    for le in loop_es
                ):
                    continue
                # Check if ring is truly circular (both vertices AND edge midpoints lie on the circle!
                # A rectangle's 4 corners share one circumradius, but its edge midpoints dip to `W/L << 0.80`!)
                radii = [((p - ctr) - n_ring * float((p - ctr).dot(n_ring))).length for p in pts]
                r_min, r_max = min(radii), max(radii)
                if r_min < 0.0010 or (r_max / max(r_min, 1e-9)) > 1.12:
                    continue
                mid_radii = [
                    (((0.5 * (pts[k] + pts[(k + 1) % nl])) - ctr) - n_ring * float(((0.5 * (pts[k] + pts[(k + 1) % nl])) - ctr).dot(n_ring))).length
                    for k in range(nl)
                ]
                if min(mid_radii) / max(r_max, 1e-9) < 0.84:
                    continue
                # Verify angular spacing uniformity around the circular ring (skip if non-monotonic cap chord!)
                ref_u = Vector((1.0, 0.0, 0.0)) if abs(n_ring.x) < 0.9 else Vector((0.0, 1.0, 0.0))
                eu = n_ring.cross(ref_u).normalized()
                ev = n_ring.cross(eu).normalized()
                angs = [math.atan2(float((p - ctr).dot(ev)), float((p - ctr).dot(eu))) for p in pts]
                signed_dths = [(angs[(k + 1) % nl] - angs[k] + math.pi) % (2.0 * math.pi) - math.pi for k in range(nl)]
                # Only evaluate strictly monotone closed rings (total winding == ±2*pi)
                if abs(abs(sum(signed_dths)) - 2.0 * math.pi) > 0.25:
                    continue
                dths = [abs(da) for da in signed_dths]
                # Skip flat-sided chamfered rectangular/square bars (e.g. a hammer arm with collinear flat sides
                # `turn < 2.5 deg` meeting at tiny 45-deg corner chamfers), NOT warped circular bosses!
                pts2 = [(float((p - ctr).dot(eu)), float((p - ctr).dot(ev))) for p in pts]
                flat_collinear_verts = 0
                for k in range(nl):
                    p_prev, p_cur, p_next = pts2[(k - 1) % nl], pts2[k], pts2[(k + 1) % nl]
                    v1x, v1y = p_cur[0] - p_prev[0], p_cur[1] - p_prev[1]
                    v2x, v2y = p_next[0] - p_cur[0], p_next[1] - p_cur[1]
                    l1, l2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
                    if l1 > 1e-8 and l2 > 1e-8:
                        cd = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (l1 * l2)))
                        if math.degrees(math.acos(cd)) < 2.5:
                            flat_collinear_verts += 1
                if flat_collinear_verts >= 2 and min(dths) < math.radians(12.0) and max(dths) > math.radians(34.0):
                    continue
                min_dt, max_dt = min(dths), max(dths)
                if min_dt > 1e-5:
                    ratio_dt = max_dt / min_dt
                    if ratio_dt > worst_ang_ratio:
                        worst_ang_ratio = ratio_dt

                # Check axial corkscrew twist on adjacent smooth quads stepping smoothly off this circular ring
                # (skip faces separated across a sharp >= 38 deg machined base-collar crease where `not le.smooth`,
                # e.g., a square-to-circle mounting pad beneath a cylindrical boss or column plinth!).
                # Measure each adjacent ring's azimuth relative to its OWN centerline `ctr_out` per side (`+n_ring` / `-n_ring`)
                # so smooth curved pipe/duct elbows (where the centerline translates sideways) have ~0 deg twist while
                # genuine corkscrew-twisted cylinders or curved pipes are caught accurately!
                ring_vset = set(loop_vs)
                side_quads: dict[int, list[Any]] = {1: [], -1: []}
                for f_adj in {f for le in loop_es if le.smooth for f in le.link_faces}:
                    if not f_adj.smooth or len(f_adj.verts) != 4:
                        continue
                    in_r = [v for v in f_adj.verts if v in ring_vset]
                    out_r = [v for v in f_adj.verts if v not in ring_vset]
                    if len(in_r) != 2 or len(out_r) != 2:
                        continue
                    s_dot = float((f_adj.calc_center_median() - ctr).dot(n_ring))
                    side_quads[1 if s_dot >= 0.0 else -1].append((f_adj, in_r, out_r))

                for _side_sgn, q_list in side_quads.items():
                    if not q_list:
                        continue
                    side_out_vs = list({v for _, _, _or in q_list for v in _or})
                    # Only shift to adjacent ring centerline `ctr_out` when the smooth quad strip wraps the FULL 360-deg ring
                    # (e.g. a smooth bent pipe/duct elbow); partial/interrupted side strips are asymmetric so keep `ctr`!
                    ctr_out = (
                        sum((v.co for v in side_out_vs), Vector((0.0, 0.0, 0.0))) / float(len(side_out_vs))
                        if len(side_out_vs) == nl
                        else ctr
                    )
                    for f_adj, in_r, out_r in q_list:
                        # For each axial spoke connecting `v_in -> v_out`, measure circumferential angular twist
                        for v_in in in_r:
                            for fe in f_adj.edges:
                                if v_in in fe.verts:
                                    ov = fe.other_vert(v_in)
                                    if ov in out_r:
                                        d_ax = ov.co - v_in.co
                                        d_len = d_ax.length
                                        ax_h = abs(float(d_ax.dot(n_ring)))
                                        # Require genuine axial cylinder wall spoke (skip flat radial steps AND >=63 deg
                                        # perpendicular side-branch T-junctions such as pipe branches or flip-cap stems!)
                                        if ax_h < 0.0004 or d_len < 1e-6 or (ax_h / d_len) < 0.45:
                                            continue
                                        p_in_2 = (v_in.co - ctr) - n_ring * float((v_in.co - ctr).dot(n_ring))
                                        p_ou_2 = (ov.co - ctr_out) - n_ring * float((ov.co - ctr_out).dot(n_ring))
                                        if p_in_2.length > 0.0008 and p_ou_2.length > 0.0008:
                                            c_dot = max(-1.0, min(1.0, float(p_in_2.normalized().dot(p_ou_2.normalized()))))
                                            tw_deg = math.degrees(math.acos(c_dot))
                                            # Only flag genuine circumferential skew (not a tiny 1-seg transition)
                                            if tw_deg > worst_twist:
                                                worst_twist = tw_deg

            tags = classify_cylinder_twist_and_warp(
                worst_warp,
                worst_twist,
                worst_ang_ratio,
                max_allowed_quad_warp_deg=max_quad_warp_deg,
                max_allowed_axial_twist_deg=max_axial_twist_deg,
                max_allowed_angle_ratio=max_ring_angle_ratio,
            )
            if tags:
                parts_msg = []
                if "warped_quad" in tags:
                    parts_msg.append(
                        f"{warped_count} non-planar warped quad(s) (max_warp={worst_warp:.1f} deg > {max_quad_warp_deg:.1f} deg)"
                    )
                if "cylinder_axial_twist" in tags:
                    parts_msg.append(
                        f"corkscrew-twisted circular boss/tube wall (axial_twist={worst_twist:.1f} deg > {max_axial_twist_deg:.1f} deg)"
                    )
                if "clustered_ring_angles" in tags:
                    parts_msg.append(
                        f"non-uniform clustered circular ring (max/min dtheta={worst_ang_ratio:.2f}x > {max_ring_angle_ratio:.2f}x)"
                    )
                violations.append(
                    f"CYLINDER TWIST / WARPED BOSS FAILURE on '{ob.name}': "
                    + "; ".join(parts_msg)
                    + " — extrude circular bosses with vflib.quadflow.extrude_circular_boss_from_planar_loop / extrude_circular_boss_from_curved_grid!"
                )
        finally:
            bm.free()

    return violations


def _cli_main() -> int:
    import argparse

    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    p = argparse.ArgumentParser(description="Velum Forge Post-Export Round-Trip Verification (vflib.integrity)")
    p.add_argument("target", nargs="?", default=None, help="Asset directory or .blend file")
    p.add_argument("--verify-export", dest="verify_export", default=None, help="Asset directory or .blend file")
    p.add_argument("--fbx", default=None, help="Optional explicit .fbx path")
    p.add_argument("--glb", default=None, help="Optional explicit .glb path")
    p.add_argument("--ugc-type", default=None, help="Optional UGC subcategory")
    p.add_argument("--out-json", default=None, help="Optional file path to write JSON report")
    p.add_argument("--json", action="store_true", help="Print JSON report cleanly")
    args = p.parse_args(argv)

    target = args.verify_export or args.target
    if not target:
        p.error("target asset_dir_or_blend (or --verify-export) is required")

    res = audit_post_export_roundtrip(
        target, fbx_path=args.fbx, glb_path=args.glb, ugc_type=args.ugc_type
    )
    if args.out_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
        with open(args.out_json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, indent=2)

    if args.json:
        print(json.dumps(res, indent=2), flush=True)
    else:
        status = "PASS" if res.get("pass") else "FAIL"
        print(
            f"[verify-export] {status} | errors={len(res.get('errors') or [])} "
            f"warnings={len(res.get('warnings') or [])} | glb={res.get('glb_path')} | fbx={res.get('fbx_path')}",
            flush=True,
        )
        for err in res.get("errors") or []:
            print(f"  [ERROR] {err}", flush=True)
        for warn in res.get("warnings") or []:
            print(f"  [WARN]  {warn}", flush=True)
    return 0 if res.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(_cli_main())


