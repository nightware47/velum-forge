"""First-class Roblox UGC (Hats & Accessories) parametric toolkit, R15/Rthro fit cage & audit (`vflib.ugc`).

Pure-Python constants (`UGC_STUDS_PER_METER`, `UGC_SPECS`, scale helpers) import cleanly outside
Blender without requiring `bpy` or `bmesh`. Geometry builders, dummy/cage spawners, and BVH
compliance audits lazily import `bpy`, `bmesh`, and `mathutils` when called inside Blender.

Conventions:
  - Author UGC geometry in **1:1 m real physical meters** (`+X` right, `+Y` forward, `+Z` up).
    NEVER apply `ARCH_SCALE = 4.0x` to UGC accessories!
  - `UGC_STUDS_PER_METER = 1.0 / 0.28` (`3.5714285714285716` studs/m; `1 stud = 0.28 m`).
  - Roblox bounding boxes are listed in `(Width X, Height Y, Depth Z)` studs; Blender-axis
    equivalents map `(X_rblx, Y_rblx_up, Z_rblx_back)` <-> `(X_bl, +Z_bl_up, -Y_bl_fwd)`.
"""
from __future__ import annotations

import json
import math
from typing import Any

UGC_METERS_PER_STUD = 0.28
UGC_STUDS_PER_METER = 1.0 / UGC_METERS_PER_STUD  # 3.5714285714285716

UGC_MAX_TRIS = 4000
UGC_RECOMMENDED_TRIS = (1200, 3800)
UGC_WARN_NEAR_CEILING_TRIS = 3920  # 98% of 4,000 cap -> 82-96% (3,280-3,840 tris) gets 0 warnings!
UGC_DEFAULT_TEX_RES = 1024
UGC_MAX_TEX_RES = 2048
UGC_MIN_THICKNESS_M = 0.0025  # 2.5 mm minimum physical rim/shell thickness (zero paper planes)
UGC_MAX_PENETRATION_STUDS = 0.035  # ~9.8 mm max dummy contact tolerance before clipping error
UGC_MAX_LEVITATION_STUDS = 0.080  # ~22.4 mm max seat-line gap above avatar surface

# Velum Forge v3.0: Empirically calibrated frontal eye-band geometry in HatAttachment-relative studs
# (`+X right, +Y forward, +Z up`; calibrated from Roblox R15 Classic `block.obj` Rig1 + `Rig1_diff.png`
# and Rthro Normal head proportions so hats/visors never occlude avatar eyes on Iteration 1!).
UGC_EYE_BAND_SPECS: dict[str, dict[str, float]] = {
    "classic": {
        "x_half_studs": 0.165,
        "z_top_studs": -0.285,
        "z_bot_studs": -0.435,
        "front_y_studs": 0.600,
        "forehead_safe_z_studs": -0.250,
    },
    "normal": {
        "x_half_studs": 0.145,
        "z_top_studs": -0.375,
        "z_bot_studs": -0.475,
        "front_y_studs": 0.430,
        "forehead_safe_z_studs": -0.340,
    },
}
UGC_EYE_OCCLUSION_WARN_FRAC = 0.15
UGC_EYE_OCCLUSION_ERROR_FRAC = 0.35
UGC_HAIR_EYE_OCCLUSION_WARN_FRAC = 0.60

# Official Roblox Marketplace rigid-accessory specifications across all 8 subcategories.
# Bounds are in Roblox studs: (Width X, Height Y, Depth Z).
UGC_SPECS: dict[str, dict[str, Any]] = {
    "hat": {
        "subcategory": "hat",
        "accessory_type": "Hat",
        "attachments": ["HatAttachment"],
        "default_attachment": "HatAttachment",
        "classic_max_studs": (3.0, 4.0, 3.0),
        "normal_max_studs": (1.87, 2.50, 1.87),
        "slender_max_studs": (1.78, 2.50, 1.78),
        "asymmetric": None,
        "target_dummy_part": "head",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "hair": {
        "subcategory": "hair",
        "accessory_type": "Hair",
        "attachments": ["HairAttachment"],
        "default_attachment": "HairAttachment",
        "classic_max_studs": (3.0, 5.0, 3.5),
        "normal_max_studs": (1.87, 3.12, 2.18),
        "slender_max_studs": (1.78, 3.12, 2.08),
        "asymmetric": {
            "classic": {"up": 2.0, "down": 3.0, "front": 1.5, "back": 2.0},
            "normal": {"up": 1.25, "down": 1.875, "front": 0.9375, "back": 1.25},
            "slender": {"up": 1.25, "down": 1.875, "front": 0.89, "back": 1.19},
        },
        "target_dummy_part": "head",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "face": {
        "subcategory": "face",
        "accessory_type": "Face",
        "attachments": ["FaceCenterAttachment", "FaceFrontAttachment"],
        "default_attachment": "FaceFrontAttachment",
        "classic_max_studs": (3.0, 2.0, 2.0),
        "normal_max_studs": (1.87, 1.25, 1.25),
        "slender_max_studs": (1.78, 1.25, 1.18),
        "asymmetric": None,
        "subtypes": {
            "eyebrow_eyelash": {
                "attachments": ["FaceFrontAttachment"],
                "classic_max_studs": (1.5, 0.5, 0.5),
                "normal_max_studs": (1.50, 0.50, 0.50),
                "slender_max_studs": (1.50, 0.50, 0.50),
            }
        },
        "target_dummy_part": "head",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "neck": {
        "subcategory": "neck",
        "accessory_type": "Neck",
        "attachments": ["NeckAttachment"],
        "default_attachment": "NeckAttachment",
        "classic_max_studs": (3.0, 3.0, 2.0),
        "normal_max_studs": (2.95, 3.68, 2.16),
        "slender_max_studs": (2.59, 3.39, 1.92),
        "asymmetric": None,
        "target_dummy_part": "torso",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "shoulder": {
        "subcategory": "shoulder",
        "accessory_type": "Shoulder",
        "attachments": [
            "LeftCollarAttachment",
            "RightCollarAttachment",
            "LeftShoulderAttachment",
            "RightShoulderAttachment",
            "NeckAttachment",
        ],
        "default_attachment": "LeftCollarAttachment",
        "classic_max_studs": (3.0, 3.0, 3.0),
        "normal_max_studs": (2.95, 3.68, 3.24),
        "slender_max_studs": (2.59, 3.39, 2.88),
        "attachment_bounds": {
            "LeftCollarAttachment": {
                "classic_max_studs": (3.0, 3.0, 3.0),
                "normal_max_studs": (2.95, 3.68, 3.24),
                "slender_max_studs": (2.59, 3.39, 2.88),
            },
            "RightCollarAttachment": {
                "classic_max_studs": (3.0, 3.0, 3.0),
                "normal_max_studs": (2.95, 3.68, 3.24),
                "slender_max_studs": (2.59, 3.39, 2.88),
            },
            "LeftShoulderAttachment": {
                "classic_max_studs": (3.0, 3.0, 3.0),
                "normal_max_studs": (2.67, 4.40, 3.09),
                "slender_max_studs": (2.37, 3.96, 2.75),
            },
            "RightShoulderAttachment": {
                "classic_max_studs": (3.0, 3.0, 3.0),
                "normal_max_studs": (2.67, 4.40, 3.09),
                "slender_max_studs": (2.37, 3.96, 2.75),
            },
            "NeckAttachment": {
                "classic_max_studs": (7.0, 3.0, 3.0),
                "normal_max_studs": (6.90, 3.68, 3.24),
                "slender_max_studs": (6.05, 3.39, 2.88),
            },
        },
        "asymmetric": None,
        "target_dummy_part": "torso",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "front": {
        "subcategory": "front",
        "accessory_type": "Front",
        "attachments": ["BodyFrontAttachment"],
        "default_attachment": "BodyFrontAttachment",
        "classic_max_studs": (3.0, 3.0, 3.0),
        "normal_max_studs": (2.95, 3.68, 3.24),
        "slender_max_studs": (2.59, 3.39, 2.88),
        "asymmetric": None,
        "target_dummy_part": "torso",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "back": {
        "subcategory": "back",
        "accessory_type": "Back",
        "attachments": ["BodyBackAttachment"],
        "default_attachment": "BodyBackAttachment",
        "classic_max_studs": (10.0, 7.0, 4.5),
        "normal_max_studs": (9.86, 8.59, 4.87),
        "slender_max_studs": (8.64, 7.91, 4.32),
        "asymmetric": {
            "classic": {"front": 1.5, "back": 3.0},
            "normal": {"front": 1.623, "back": 3.246},
            "slender": {"front": 1.44, "back": 2.88},
        },
        "target_dummy_part": "torso",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
    "waist": {
        "subcategory": "waist",
        "accessory_type": "Waist",
        "attachments": ["WaistCenterAttachment", "WaistFrontAttachment", "WaistBackAttachment"],
        "default_attachment": "WaistCenterAttachment",
        "classic_max_studs": (4.0, 3.5, 7.0),
        "normal_max_studs": (3.94, 4.29, 7.57),
        "slender_max_studs": (3.76, 3.29, 6.73),
        "asymmetric": {
            "classic": {"up": 1.5, "down": 2.0},
            "normal": {"up": 1.842, "down": 2.457},
            "slender": {"up": 1.41, "down": 1.88},
        },
        "target_dummy_part": "torso",
        "max_tris": UGC_MAX_TRIS,
        "recommended_tris": UGC_RECOMMENDED_TRIS,
        "default_tex_res": UGC_DEFAULT_TEX_RES,
        "max_tex_res": UGC_MAX_TEX_RES,
    },
}

ALL_UGC_ATTACHMENT_NAMES = tuple(
    dict.fromkeys(att for spec in UGC_SPECS.values() for att in spec["attachments"])
)


# ---------------------------------------------------------------------------
# Pure-Python scale, spec, and bounds helpers (safe outside Blender)
# ---------------------------------------------------------------------------

def studs_to_meters(studs: float) -> float:
    return float(studs) * UGC_METERS_PER_STUD


def meters_to_studs(meters: float) -> float:
    return float(meters) * UGC_STUDS_PER_METER


def get_ugc_spec(ugc_type: str) -> dict[str, Any]:
    key = str(ugc_type or "hat").strip().lower()
    if key not in UGC_SPECS:
        raise ValueError(f"Unknown UGC subcategory {ugc_type!r}; expected one of {sorted(UGC_SPECS)}")
    return UGC_SPECS[key]


def resolve_ugc_bounds_blender_studs(
    ugc_type: str,
    *,
    scale_mode: str = "normal",
    attachment_name: str | None = None,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return `(lo_xyz_studs, hi_xyz_studs)` in Blender local attachment axes (`+X right, +Y fwd, +Z up`)."""
    spec = get_ugc_spec(ugc_type)
    sm = str(scale_mode or "normal").strip().lower()
    if sm not in ("classic", "normal", "slender"):
        raise ValueError(f"Unknown UGC scale_mode {scale_mode!r}; expected 'classic', 'normal', or 'slender'")
    size_key = f"{sm}_max_studs"

    size_rblx = spec[size_key]
    att_bounds = spec.get("attachment_bounds") or {}
    if attachment_name and attachment_name in att_bounds:
        size_rblx = att_bounds[attachment_name].get(size_key, size_rblx)

    wx, hy, dz = float(size_rblx[0]), float(size_rblx[1]), float(size_rblx[2])
    min_x, max_x = -0.5 * wx, 0.5 * wx
    min_y, max_y = -0.5 * dz, 0.5 * dz
    min_z, max_z = -0.5 * hy, 0.5 * hy

    asym = (spec.get("asymmetric") or {}).get(sm)
    if asym:
        if "up" in asym and "down" in asym:
            max_z = float(asym["up"])
            min_z = -float(asym["down"])
        if "front" in asym and "back" in asym:
            max_y = float(asym["front"])
            min_y = -float(asym["back"])

    return (min_x, min_y, min_z), (max_x, max_y, max_z)


def check_bounds_in_studs(
    lo_studs: tuple[float, float, float],
    hi_studs: tuple[float, float, float],
    ugc_type: str,
    *,
    scale_mode: str = "normal",
    attachment_name: str | None = None,
    tol: float = 1e-3,
) -> dict[str, Any]:
    """Validate `(lo_studs, hi_studs)` in Blender attachment space against Roblox UGC bounds."""
    lim_lo, lim_hi = resolve_ugc_bounds_blender_studs(
        ugc_type, scale_mode=scale_mode, attachment_name=attachment_name
    )
    axes = ("X (width)", "Y (depth)", "Z (height)")
    violations = []
    for i, ax in enumerate(axes):
        if lo_studs[i] < lim_lo[i] - tol:
            violations.append(
                f"{ax} min {lo_studs[i]:.3f} < limit {lim_lo[i]:.3f} studs "
                f"(exceeds by {lim_lo[i] - lo_studs[i]:.3f} studs)"
            )
        if hi_studs[i] > lim_hi[i] + tol:
            violations.append(
                f"{ax} max {hi_studs[i]:.3f} > limit {lim_hi[i]:.3f} studs "
                f"(exceeds by {hi_studs[i] - lim_hi[i]:.3f} studs)"
            )
    size_studs = tuple(round(hi_studs[i] - lo_studs[i], 4) for i in range(3))
    limit_size_studs = tuple(round(lim_hi[i] - lim_lo[i], 4) for i in range(3))
    return {
        "within_bounds": len(violations) == 0,
        "scale_mode": scale_mode,
        "bounds_studs_blender": {"min": list(lo_studs), "max": list(hi_studs), "size": list(size_studs)},
        "limit_studs_blender": {"min": list(lim_lo), "max": list(lim_hi), "size": list(limit_size_studs)},
        "violations": violations,
    }


def _dummy_dimensions_studs(scale: str = "classic") -> dict[str, Any]:
    """Canonical R15 Classic (`1.2x1.2x1.2` head + `2x2x1` torso) or Rthro Normal mannequin dims in studs."""
    sm = str(scale or "classic").strip().lower()
    if sm == "normal":
        # Rthro Normal proportions (~0.625-0.78x width, slender torso, natural head)
        head_w, head_d, head_h = 0.80, 0.86, 0.92
        head_r = 0.24
        torso_w, torso_d, torso_h = 1.56, 0.84, 2.20
        arm_w, arm_d, arm_h = 0.68, 0.68, 1.95
    else:
        # Classic Blocky R15 (`1.20 x 1.20 x 1.20` Head + `2.0 x 2.0 x 1.0` UpperTorso)
        head_w, head_d, head_h = 1.20, 1.20, 1.20
        head_r = 0.26
        torso_w, torso_d, torso_h = 2.00, 1.00, 2.00
        arm_w, arm_d, arm_h = 1.00, 1.00, 2.00

    head_cz = torso_h + 0.5 * head_h
    head_top_z = torso_h + head_h
    attachments = {
        "HatAttachment": (0.0, 0.0, head_top_z),
        "HairAttachment": (0.0, 0.0, head_top_z),
        "FaceCenterAttachment": (0.0, 0.0, head_cz),
        "FaceFrontAttachment": (0.0, 0.5 * head_d, head_cz),
        "NeckAttachment": (0.0, 0.0, torso_h),
        "LeftCollarAttachment": (-0.5 * torso_w, 0.0, torso_h),
        "RightCollarAttachment": (0.5 * torso_w, 0.0, torso_h),
        "LeftShoulderAttachment": (-(0.5 * torso_w + 0.5 * arm_w), 0.0, torso_h - 0.25),
        "RightShoulderAttachment": (0.5 * torso_w + 0.5 * arm_w, 0.0, torso_h - 0.25),
        "BodyFrontAttachment": (0.0, 0.5 * torso_d, 0.5 * torso_h),
        "BodyBackAttachment": (0.0, -0.5 * torso_d, 0.5 * torso_h),
        "WaistCenterAttachment": (0.0, 0.0, 0.0),
        "WaistFrontAttachment": (0.0, 0.5 * torso_d, 0.0),
        "WaistBackAttachment": (0.0, -0.5 * torso_d, 0.0),
    }
    return {
        "scale": sm,
        "head": (head_w, head_d, head_h, head_r),
        "torso": (torso_w, torso_d, torso_h),
        "arm": (arm_w, arm_d, arm_h),
        "head_center_z": head_cz,
        "attachments_studs": attachments,
    }


def interpolate_head_radius_m(envelope: dict[str, Any], z_m: float) -> float:
    """Linearly interpolate the head's `max_r_m` at any HatAttachment-relative `z_m` (in meters)."""
    rings = list(envelope.get("head_rings_m") or [])
    if not rings:
        return 0.145
    rings_sorted = sorted(rings, key=lambda r: float(r["z_m"]), reverse=True)
    zf = float(z_m)
    if zf >= float(rings_sorted[0]["z_m"]):
        return float(rings_sorted[0]["max_r_m"])
    if zf <= float(rings_sorted[-1]["z_m"]):
        return float(rings_sorted[-1]["max_r_m"])
    for a, b in zip(rings_sorted, rings_sorted[1:]):
        za, zb = float(a["z_m"]), float(b["z_m"])
        if zb <= zf <= za and abs(za - zb) > 1e-8:
            t = (za - zf) / (za - zb)
            return float(a["max_r_m"]) * (1.0 - t) + float(b["max_r_m"]) * t
    return float(rings_sorted[-1]["max_r_m"])


def get_roblox_head_envelope(
    scale_mode: str = "classic",
    *,
    rig_path: str | None = None,
) -> dict[str, Any]:
    """Return exact HatAttachment-relative (`(0,0,0)`) head contour & eye-band limits in 1:1 meters.

    Pure-Python safe (zero `bpy` dependency). Gives UGC hat/hair/helmet builders exact first-try
    inner sweatband radii and frontal visor/brim Z clearance so hats pass BOTH Classic `block.obj`
    AND Rthro Normal fit + `audit_ugc_eye_sightlines` (`0%` eye occlusion) on Iteration 1!
    """
    sm = str(scale_mode or "classic").strip().lower()
    if sm not in ("classic", "normal", "slender"):
        sm = "classic"

    if sm == "classic":
        rings = [
            {"z_m": 0.0000, "rx_m": 0.0894, "ry_m": 0.0894, "max_r_m": 0.0894},
            {"z_m": -0.0067, "rx_m": 0.1194, "ry_m": 0.1194, "max_r_m": 0.1194},
            {"z_m": -0.0244, "rx_m": 0.1458, "ry_m": 0.1458, "max_r_m": 0.1458},
            {"z_m": -0.0518, "rx_m": 0.1636, "ry_m": 0.1636, "max_r_m": 0.1636},
            {"z_m": -0.0850, "rx_m": 0.1680, "ry_m": 0.1680, "max_r_m": 0.1680},
            {"z_m": -0.3360, "rx_m": 0.1680, "ry_m": 0.1680, "max_r_m": 0.1680},
        ]
        import os as _os

        cand_path = rig_path or (
            find_roblox_block_rig_path() if "find_roblox_block_rig_path" in globals() else None
        )
        if cand_path and _os.path.isfile(cand_path):
            try:
                raw_vs: list[tuple[float, float, float]] = []
                head_vis: set[int] = set()
                cur_g = ""
                with open(cand_path, "r", encoding="utf-8", errors="ignore") as fh:
                    for ln in fh:
                        if ln.startswith("v "):
                            p = ln.split()
                            if len(p) >= 4:
                                raw_vs.append((float(p[1]), float(p[2]), float(p[3])))
                        elif ln.startswith(("g ", "o ")):
                            cur_g = ln.split()[1].strip() if len(ln.split()) > 1 else ""
                        elif ln.startswith("f ") and cur_g == "Rig1":
                            for tok in ln.split()[1:]:
                                vi = int(tok.split("/")[0]) - 1
                                if 0 <= vi < len(raw_vs):
                                    head_vis.add(vi)
                if head_vis:
                    h_pts = [raw_vs[i] for i in head_vis]
                    cx = 0.5 * (min(p[0] for p in h_pts) + max(p[0] for p in h_pts))
                    cz = 0.5 * (min(p[2] for p in h_pts) + max(p[2] for p in h_pts))
                    top_y = max(p[1] for p in h_pts)
                    rel_m = [
                        (
                            (p[0] - cx) * UGC_METERS_PER_STUD,
                            -(p[2] - cz) * UGC_METERS_PER_STUD,
                            (p[1] - top_y) * UGC_METERS_PER_STUD,
                        )
                        for p in h_pts
                    ]
                    z_buckets: dict[int, list[tuple[float, float, float]]] = {}
                    for bx, by, bz in rel_m:
                        if bz >= -0.35:
                            z_buckets.setdefault(int(round(bz * 1000.0)), []).append((bx, by, bz))
                    parsed_rings = []
                    for _zk, pts_b in sorted(z_buckets.items(), key=lambda kv: -kv[0]):
                        if len(pts_b) < 4:
                            continue
                        z_avg = sum(p[2] for p in pts_b) / float(len(pts_b))
                        rx = max(abs(p[0]) for p in pts_b)
                        ry = max(abs(p[1]) for p in pts_b)
                        mr = max(math.hypot(p[0], p[1]) for p in pts_b)
                        parsed_rings.append({
                            "z_m": round(z_avg, 4),
                            "rx_m": round(rx, 4),
                            "ry_m": round(ry, 4),
                            "max_r_m": round(mr, 4),
                        })
                    if len(parsed_rings) >= 3:
                        rings = parsed_rings
            except Exception:
                pass
    else:
        rx_max = 0.1120 if sm == "normal" else 0.1060
        ry_max = 0.1204 if sm == "normal" else 0.1140
        rings = [
            {"z_m": 0.0000, "rx_m": round(rx_max * 0.55, 4), "ry_m": round(ry_max * 0.55, 4), "max_r_m": round(ry_max * 0.55, 4)},
            {"z_m": -0.0150, "rx_m": round(rx_max * 0.80, 4), "ry_m": round(ry_max * 0.80, 4), "max_r_m": round(ry_max * 0.80, 4)},
            {"z_m": -0.0450, "rx_m": round(rx_max * 0.96, 4), "ry_m": round(ry_max * 0.96, 4), "max_r_m": round(ry_max * 0.96, 4)},
            {"z_m": -0.1000, "rx_m": rx_max, "ry_m": ry_max, "max_r_m": ry_max},
            {"z_m": -0.2576, "rx_m": round(rx_max * 0.72, 4), "ry_m": round(ry_max * 0.72, 4), "max_r_m": round(ry_max * 0.72, 4)},
        ]

    eye_bands_m: dict[str, dict[str, float]] = {}
    for k_eye, eb in UGC_EYE_BAND_SPECS.items():
        eye_bands_m[k_eye] = {
            "x_half_m": round(float(eb["x_half_studs"]) * UGC_METERS_PER_STUD, 4),
            "z_top_m": round(float(eb["z_top_studs"]) * UGC_METERS_PER_STUD, 4),
            "z_bot_m": round(float(eb["z_bot_studs"]) * UGC_METERS_PER_STUD, 4),
            "front_y_m": round(float(eb["front_y_studs"]) * UGC_METERS_PER_STUD, 4),
            "forehead_safe_z_m": round(float(eb["forehead_safe_z_studs"]) * UGC_METERS_PER_STUD, 4),
        }

    strictest_eye_top_z = max(eb["z_top_m"] for eb in eye_bands_m.values())
    active_eye_key = "classic" if sm == "classic" else "normal"
    z_rim_rec = -0.0030 if sm == "classic" else -0.0150
    r_at_rim = interpolate_head_radius_m({"head_rings_m": rings}, z_rim_rec)
    lim_lo, lim_hi = resolve_ugc_bounds_blender_studs("hat", scale_mode=sm)
    return {
        "scale_mode": sm,
        "studs_per_meter": UGC_STUDS_PER_METER,
        "head_rings_m": rings,
        "eye_band_m": eye_bands_m[active_eye_key],
        "eye_bands_all_m": eye_bands_m,
        "recommended_hat_fit_m": {
            "z_rim_recommended_m": z_rim_rec,
            "min_inner_rx_m": round(r_at_rim + 0.012, 4),
            "min_inner_ry_m": round(r_at_rim + 0.014, 4),
            "visor_tip_min_z_m": round(strictest_eye_top_z + 0.0020, 4),
            "max_bounds_studs": [round(lim_hi[i] - lim_lo[i], 3) for i in range(3)],
        },
    }


# ---------------------------------------------------------------------------
# Lazy Blender helpers & reference dummy / fit cage spawners
# ---------------------------------------------------------------------------

def _blender_mods():
    import bmesh
    import bpy
    from mathutils import Euler, Matrix, Vector
    return bpy, bmesh, Vector, Matrix, Euler


def _uv_layer(bm, name="UVMap"):
    return bm.loops.layers.uv.get(name) or bm.loops.layers.uv.new(name)


def _apply_planar_xy_uv_faces(bm, faces, *, u_range=(0.02, 0.98), v_range=(0.02, 0.98)):
    """Map horizontal/cap faces via planar (X, Y) coordinates — zero polar starbursts."""
    if not faces:
        return
    uv_lay = _uv_layer(bm)
    xs = [v.co.x for f in faces for v in f.verts]
    ys = [v.co.y for f in faces for v in f.verts]
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    dx = max(xmax - xmin, 1e-6)
    dy = max(ymax - ymin, 1e-6)
    span = max(dx, dy)
    cx = 0.5 * (xmin + xmax)
    cy = 0.5 * (ymin + ymax)
    u0, u1 = float(u_range[0]), float(u_range[1])
    v0, v1 = float(v_range[0]), float(v_range[1])
    uc = 0.5 * (u0 + u1)
    vc = 0.5 * (v0 + v1)
    us = u1 - u0
    vs = v1 - v0
    for f in faces:
        for lp in f.loops:
            u = uc + ((lp.vert.co.x - cx) / span) * us
            v = vc + ((lp.vert.co.y - cy) / span) * vs
            lp[uv_lay].uv = (min(0.998, max(0.002, u)), min(0.998, max(0.002, v)))


def _build_rounded_box_bmesh(bm, center, size_xyz, corner_r=0.04, segs=4):
    """Build a watertight quad-grid rounded box (for R15/Rthro reference head & torso)."""
    _, bmesh_mod, Vector, _, _ = _blender_mods()
    from . import quadflow

    cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    sx, sy, sz = float(size_xyz[0]), float(size_xyz[1]), float(size_xyz[2])
    r = min(float(corner_r), 0.45 * min(sx, sy, sz))

    # Build 2D rounded rectangle cross-section and loft with beveled top/bottom rings
    hw = max(1e-4, 0.5 * sx - r)
    hd = max(1e-4, 0.5 * sy - r)
    ring_2d = []
    for qx, qy, a0 in ((hw, hd, 0.0), (-hw, hd, 90.0), (-hw, -hd, 180.0), (hw, -hd, 270.0)):
        for k in range(segs + 1):
            a = math.radians(a0 + 90.0 * k / segs)
            ring_2d.append((qx + r * math.cos(a), qy + r * math.sin(a)))

    # Vertical profile layers for smooth rounded top/bottom edges
    z_layers = []
    for k in range(segs + 1):
        ang = -0.5 * math.pi + (0.5 * math.pi) * (k / segs)
        z = cz - 0.5 * sz + r * (1.0 + math.sin(ang))
        scale_xy = (1.0 - (r * (1.0 - math.cos(ang))) / max(0.5 * min(sx, sy), 1e-4))
        z_layers.append((z, max(0.2, scale_xy)))
    for k in range(segs + 1):
        ang = (0.5 * math.pi) * (k / segs)
        z = cz + 0.5 * sz - r * (1.0 - math.sin(ang))
        scale_xy = (1.0 - (r * (1.0 - math.cos(ang))) / max(0.5 * min(sx, sy), 1e-4))
        z_layers.append((z, max(0.2, scale_xy)))

    rings = []
    for z, sc_xy in z_layers:
        ring = [bm.verts.new((cx + px * sc_xy, cy + py * sc_xy, z)) for px, py in ring_2d]
        rings.append(ring)

    n_ring = len(ring_2d)
    for j in range(len(rings) - 1):
        r0, r1 = rings[j], rings[j + 1]
        for i in range(n_ring):
            inext = (i + 1) % n_ring
            bm.faces.new([r0[i], r0[inext], r1[inext], r1[i]])

    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    quadflow.ensure_all_islands_outward(bm)


def _dummy_material(name: str, rgba=(0.76, 0.78, 0.82, 1.0), wireframe=False):
    bpy, _, _, _, _ = _blender_mods()
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = rgba
            bsdf.inputs["Roughness"].default_value = 0.65
            if "Alpha" in bsdf.inputs and rgba[3] < 0.99:
                bsdf.inputs["Alpha"].default_value = rgba[3]
        if wireframe and rgba[3] < 0.99:
            mat.blend_method = "BLEND" if hasattr(mat, "blend_method") else "BLEND"
    return mat


def add_ugc_attachment(
    name: str,
    col,
    loc=(0.0, 0.0, 0.0),
    rot=(0.0, 0.0, 0.0),
    *,
    parent_ob=None,
):
    """Create canonical Roblox UGC Attachment Empty tagged `vf_ugc_attachment=True`."""
    bpy, _, _, _, _ = _blender_mods()
    from . import core

    if name not in ALL_UGC_ATTACHMENT_NAMES:
        core.log(f"UGC warning: non-standard attachment name {name!r}")
    ob = core.empty(name, col, location=loc, rotation=rot, size=0.05, display="ARROWS", parent=parent_ob)
    ob["vf_ugc_attachment"] = True
    ob["vf_ugc_attachment_name"] = str(name)
    ob["sc_socket"] = str(name)
    return ob


def spawn_r15_reference_dummy(
    scale: str = "classic",
    collection_name: str = "VF_UGC_Dummy_ref",
    *,
    mount_attachment_name: str | None = None,
    mount_attachment_loc=(0.0, 0.0, 0.0),
    include_arms: bool = True,
) -> dict[str, Any]:
    """Spawn a non-exporting canonical R15 Classic or Rthro Normal mannequin in `collection_name`.

    Coordinates are in `1:1 m` meters (`0.28 m / stud`), tagged `vf_no_export=True` and
    `vf_ignore_qa=True` so regular export/QA pipelines skip it while UGC fit checks & sheets use it.
    """
    bpy, bmesh, Vector, _, _ = _blender_mods()
    from . import core, quadflow

    dims = _dummy_dimensions_studs(scale)
    sm = dims["scale"]
    atts_studs = dims["attachments_studs"]

    offset_m = Vector((0.0, 0.0, 0.0))
    if mount_attachment_name and mount_attachment_name in atts_studs:
        att_m = Vector(atts_studs[mount_attachment_name]) * UGC_METERS_PER_STUD
        offset_m = Vector(mount_attachment_loc) - att_m

    col = core.fresh_collection(collection_name)
    col["vf_no_export"] = True
    col["vf_ugc_dummy"] = True
    col["vf_ugc_dummy_scale"] = sm

    mat = _dummy_material(f"VF_UGC_Dummy_{sm}", (0.72, 0.74, 0.78, 1.0))

    hw, hd, hh, hr = [v * UGC_METERS_PER_STUD for v in dims["head"]]
    tw, td, th = [v * UGC_METERS_PER_STUD for v in dims["torso"]]
    aw, ad, ah = [v * UGC_METERS_PER_STUD for v in dims["arm"]]
    head_cz = dims["head_center_z"] * UGC_METERS_PER_STUD

    created = []
    # Head
    bm_head = bmesh.new()
    _build_rounded_box_bmesh(bm_head, Vector((0.0, 0.0, head_cz)) + offset_m, (hw, hd, hh), corner_r=hr, segs=4)
    head_ob = quadflow.finalize_part(
        bm_head, f"UGC_Dummy_{sm}_Head", col, [mat], smooth=True, sharp_angle=None, auto_uv=True
    )
    head_ob["vf_ugc_dummy_part"] = "head"
    created.append(head_ob)

    # UpperTorso
    bm_torso = bmesh.new()
    _build_rounded_box_bmesh(
        bm_torso, Vector((0.0, 0.0, 0.5 * th)) + offset_m, (tw, td, th), corner_r=0.025, segs=3
    )
    torso_ob = quadflow.finalize_part(
        bm_torso, f"UGC_Dummy_{sm}_UpperTorso", col, [mat], smooth=True, sharp_angle=45.0, auto_uv=True
    )
    torso_ob["vf_ugc_dummy_part"] = "torso"
    created.append(torso_ob)

    if include_arms:
        for side, sx in (("LeftArm", -1.0), ("RightArm", 1.0)):
            bm_arm = bmesh.new()
            arm_x = sx * (0.5 * tw + 0.5 * aw + 0.005)
            arm_cz = th - 0.5 * ah
            _build_rounded_box_bmesh(
                bm_arm, Vector((arm_x, 0.0, arm_cz)) + offset_m, (aw, ad, ah), corner_r=0.02, segs=3
            )
            arm_ob = quadflow.finalize_part(
                bm_arm, f"UGC_Dummy_{sm}_{side}", col, [mat], smooth=True, sharp_angle=45.0, auto_uv=True
            )
            arm_ob["vf_ugc_dummy_part"] = side.lower()
            created.append(arm_ob)

    att_obs = {}
    atts_world_m = {}
    for aname, apos_studs in atts_studs.items():
        apos_m = Vector(apos_studs) * UGC_METERS_PER_STUD + offset_m
        atts_world_m[aname] = [round(apos_m.x, 6), round(apos_m.y, 6), round(apos_m.z, 6)]
        a_ob = core.empty(f"Dummy_{sm}_{aname}", col, location=apos_m, size=0.035, display="PLAIN_AXES")
        a_ob["vf_no_export"] = True
        a_ob["vf_ignore_qa"] = True
        a_ob["vf_ugc_dummy_attachment"] = aname
        att_obs[aname] = a_ob

    for ob in created:
        ob["vf_no_export"] = True
        ob["vf_ignore_qa"] = True
        ob["vf_ugc_dummy_scale"] = sm
        ob["vf_ugc_dummy_attachments_json"] = json.dumps(atts_world_m)
        ob.hide_render = True

    return {
        "collection": col,
        "scale": sm,
        "objects": created,
        "head": head_ob,
        "torso": torso_ob,
        "attachments": att_obs,
        "attachments_m": atts_world_m,
    }


DEFAULT_ROBLOX_BLOCK_RIG_PATH = r"D:\Blender\Resources\Roblox Files\block\block.obj"


def spawn_roblox_block_rig(
    rig_path: str | None = None,
    collection_name: str = "VF_UGC_Dummy_ref",
    *,
    mount_attachment_name: str = "HatAttachment",
    mount_attachment_loc=(0.0, 0.0, 0.0),
) -> dict[str, Any]:
    """Load the user's real Roblox R15 Block Rig (`block.obj`) in `1:1 m` meters (`+X right, +Y fwd, +Z up`).

    Falls back gracefully to procedural `spawn_r15_reference_dummy(scale='classic', ...)` if `rig_path`
    is absent. All rig meshes are tagged `vf_no_export=True` and `vf_ignore_qa=True`, with `Rig1` tagged
    `vf_ugc_dummy_part='head'` so UGC fit/clip audits measure exact BVH clearance against the real head!
    """
    import os as _os

    bpy, bmesh, Vector, _, _ = _blender_mods()
    from . import core

    path = rig_path or DEFAULT_ROBLOX_BLOCK_RIG_PATH
    if not path or not _os.path.isfile(path):
        core.log(f"Roblox Block rig not found at {path!r}; falling back to procedural classic dummy")
        return spawn_r15_reference_dummy(
            scale="classic",
            collection_name=collection_name,
            mount_attachment_name=mount_attachment_name,
            mount_attachment_loc=mount_attachment_loc,
        )

    # Parse OBJ groups (`g Rig1..Rig15`) directly so every limb stays cleanly separated even without `o` tags.
    raw_vs: list[tuple[float, float, float]] = []
    raw_vts: list[tuple[float, float]] = []
    groups: dict[str, list[list[tuple[int, int | None]]]] = {}
    cur_g = "Rig1"
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("g "):
                cur_g = line[2:].strip() or "RigPart"
                groups.setdefault(cur_g, [])
            elif line.startswith("v "):
                parts = line.split()
                if len(parts) >= 4:
                    raw_vs.append((float(parts[1]), float(parts[2]), float(parts[3])))
            elif line.startswith("vt "):
                parts = line.split()
                if len(parts) >= 3:
                    raw_vts.append((float(parts[1]), float(parts[2])))
            elif line.startswith("f "):
                fc: list[tuple[int, int | None]] = []
                for tok in line.split()[1:]:
                    sub = tok.split("/")
                    vi = int(sub[0]) - 1
                    ti = (int(sub[1]) - 1) if len(sub) > 1 and sub[1] else None
                    fc.append((vi, ti))
                if len(fc) >= 3:
                    groups.setdefault(cur_g, []).append(fc)

    # Locate head (`Rig1`, or highest-X group) to anchor exact HatAttachment at top-of-head.
    head_name = "Rig1" if "Rig1" in groups and groups["Rig1"] else max(
        groups.keys(),
        key=lambda g: max((raw_vs[vi][0] for fc in groups[g] for vi, _ in fc), default=-1e9),
    )
    h_pts = [raw_vs[vi] for fc in groups[head_name] for vi, _ in fc]
    h_x_max = max(p[0] for p in h_pts)
    h_y_ctr = 0.5 * (min(p[1] for p in h_pts) + max(p[1] for p in h_pts))
    h_z_ctr = 0.5 * (min(p[2] for p in h_pts) + max(p[2] for p in h_pts))

    # Exact right-handed transform (det = +1): raw (+X up, +Y fwd, +Z side) -> Blender (+X=-Z, +Y=Y, +Z=X) * 0.28 m/stud
    mount_v = Vector(mount_attachment_loc)

    def _to_bl(p: tuple[float, float, float]) -> Vector:
        return Vector((
            -(p[2] - h_z_ctr) * UGC_METERS_PER_STUD,
            (p[1] - h_y_ctr) * UGC_METERS_PER_STUD,
            (p[0] - h_x_max) * UGC_METERS_PER_STUD,
        )) + mount_v

    col = core.fresh_collection(collection_name)
    col["vf_no_export"] = True
    col["vf_ugc_dummy"] = True
    col["vf_ugc_dummy_scale"] = "classic"
    col["vf_ugc_dummy_source"] = path

    # Load Rig1_diff.png if present alongside block.obj, otherwise clean light-grey mannequin material.
    diff_png = _os.path.join(_os.path.dirname(path), "Rig1_diff.png")
    mat = bpy.data.materials.get("VF_Roblox_Block_Rig")
    if mat is None:
        mat = bpy.data.materials.new("VF_Roblox_Block_Rig")
        mat.use_nodes = True
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = (0.72, 0.74, 0.78, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.62
            if _os.path.isfile(diff_png):
                try:
                    img = bpy.data.images.load(diff_png, check_existing=True)
                    tn = nt.nodes.new("ShaderNodeTexImage")
                    tn.image = img
                    nt.links.new(tn.outputs["Color"], bsdf.inputs["Base Color"])
                except Exception:
                    pass

    created = []
    head_ob = None
    torso_ob = None
    for gname, fcs in groups.items():
        if not fcs:
            continue
        bm = bmesh.new()
        uv_l = bm.loops.layers.uv.new("UVMap")
        v_map: dict[int, Any] = {}
        for fc in fcs:
            bvs = []
            for vi, _ in fc:
                bv = v_map.get(vi)
                if bv is None:
                    bv = bm.verts.new(_to_bl(raw_vs[vi]))
                    v_map[vi] = bv
                bvs.append(bv)
            try:
                f = bm.faces.new(bvs)
                f.smooth = (gname == head_name)
                for lp, (_, ti) in zip(f.loops, fc):
                    if ti is not None and 0 <= ti < len(raw_vts):
                        lp[uv_l].uv = raw_vts[ti]
            except ValueError:
                pass
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
        # Guarantee strictly outward normals on every Roblox rig part (incl. open UV-split sub-islands inside Rig1!)
        # so BVH signed-dot clearance checks NEVER report false penetration from an inverted face normal.
        from . import quadflow as _qf
        _qf.ensure_all_islands_outward(bm)
        if bm.verts:
            pts_c = [v.co for v in bm.verts]
            part_ctr = Vector((
                0.5 * (min(p.x for p in pts_c) + max(p.x for p in pts_c)),
                0.5 * (min(p.y for p in pts_c) + max(p.y for p in pts_c)),
                0.5 * (min(p.z for p in pts_c) + max(p.z for p in pts_c)),
            ))
            bm.normal_update()
            for f in bm.faces:
                if any(e.is_boundary for e in f.edges) or float((f.calc_center_median() - part_ctr).dot(f.normal)) < -1e-4:
                    if float((f.calc_center_median() - part_ctr).dot(f.normal)) < 0.0:
                        f.normal_flip()
        me = bpy.data.meshes.new(f"UGC_Dummy_classic_{gname}")
        bm.to_mesh(me)
        bm.free()
        me.materials.append(mat)
        me.update()
        ob = bpy.data.objects.new(f"UGC_Dummy_classic_{gname}", me)
        col.objects.link(ob)
        ob["vf_no_export"] = True
        ob["vf_ignore_qa"] = True
        ob["vf_ugc_dummy_scale"] = "classic"
        if gname == head_name:
            ob["vf_ugc_dummy_part"] = "head"
            head_ob = ob
        elif gname == "Rig7":
            ob["vf_ugc_dummy_part"] = "torso"
            torso_ob = ob
        else:
            ob["vf_ugc_dummy_part"] = "body"
        ob.hide_render = True
        created.append(ob)

    atts_world_m = {
        mount_attachment_name: [round(mount_v.x, 6), round(mount_v.y, 6), round(mount_v.z, 6)],
    }
    a_ob = core.empty(f"Dummy_classic_{mount_attachment_name}", col, location=mount_v, size=0.04, display="PLAIN_AXES")
    a_ob["vf_no_export"] = True
    a_ob["vf_ignore_qa"] = True
    a_ob["vf_ugc_dummy_attachment"] = mount_attachment_name
    for ob in created:
        ob["vf_ugc_dummy_attachments_json"] = json.dumps(atts_world_m)

    return {
        "collection": col,
        "scale": "classic",
        "objects": created,
        "head": head_ob,
        "torso": torso_ob,
        "attachments": {mount_attachment_name: a_ob},
        "attachments_m": atts_world_m,
    }


def spawn_ugc_bounds_cage(
    ugc_type: str,
    scale: str = "normal",
    collection_name: str = "VF_UGC_Dummy_ref",
    *,
    attachment_loc=(0.0, 0.0, 0.0),
    attachment_name: str | None = None,
):
    """Spawn a translucent wireframe legal Roblox bounding-box cage centered on the active attachment."""
    bpy, bmesh, Vector, _, _ = _blender_mods()
    from . import core

    spec = get_ugc_spec(ugc_type)
    att = attachment_name or spec["default_attachment"]
    lo_s, hi_s = resolve_ugc_bounds_blender_studs(ugc_type, scale_mode=scale, attachment_name=att)
    lo_m = Vector(lo_s) * UGC_METERS_PER_STUD + Vector(attachment_loc)
    hi_m = Vector(hi_s) * UGC_METERS_PER_STUD + Vector(attachment_loc)

    col = bpy.data.collections.get(collection_name) or core.fresh_collection(collection_name)
    col["vf_no_export"] = True

    cage_name = (
        f"UGC_BoundsCage_{spec['subcategory']}_{scale}"
        if collection_name == "VF_UGC_Dummy_ref"
        else f"{collection_name}_Cage_{spec['subcategory']}_{scale}"
    )
    old = col.objects.get(cage_name)
    if old is not None:
        bpy.data.objects.remove(old, do_unlink=True)

    bm = bmesh.new()
    vs = [
        bm.verts.new((lo_m.x, lo_m.y, lo_m.z)),
        bm.verts.new((hi_m.x, lo_m.y, lo_m.z)),
        bm.verts.new((hi_m.x, hi_m.y, lo_m.z)),
        bm.verts.new((lo_m.x, hi_m.y, lo_m.z)),
        bm.verts.new((lo_m.x, lo_m.y, hi_m.z)),
        bm.verts.new((hi_m.x, lo_m.y, hi_m.z)),
        bm.verts.new((hi_m.x, hi_m.y, hi_m.z)),
        bm.verts.new((lo_m.x, hi_m.y, hi_m.z)),
    ]
    for fverts in (
        (vs[0], vs[3], vs[2], vs[1]),
        (vs[4], vs[5], vs[6], vs[7]),
        (vs[0], vs[1], vs[5], vs[4]),
        (vs[1], vs[2], vs[6], vs[5]),
        (vs[2], vs[3], vs[7], vs[6]),
        (vs[3], vs[0], vs[4], vs[7]),
    ):
        bm.faces.new(fverts)

    me = bpy.data.meshes.new(cage_name)
    bm.to_mesh(me)
    bm.free()

    mat = _dummy_material(f"VF_UGC_Cage_{scale}", (0.12, 0.85, 0.45, 0.16), wireframe=True)
    me.materials.append(mat)
    ob = bpy.data.objects.new(cage_name, me)
    ob.display_type = "WIRE"
    ob["vf_no_export"] = True
    ob["vf_ignore_qa"] = True
    ob["vf_ugc_bounds_cage"] = True
    ob["vf_ugc_type"] = spec["subcategory"]
    ob["vf_ugc_scale"] = scale
    ob.hide_render = True
    col.objects.link(ob)
    return ob


# ---------------------------------------------------------------------------
# Parametric UGC Sculpting Primitives (watertight, thick, planar caps, clean UVs)
# ---------------------------------------------------------------------------

def add_curved_shell_with_thickness(
    bm,
    profile_rz,
    *,
    segs: int = 24,
    start_angle: float = 0.0,
    sweep_angle: float = 2.0 * math.pi,
    thickness: float = 0.004,
    rx_scale: float = 1.0,
    ry_scale: float = 1.0,
    center=(0.0, 0.0, 0.0),
    mat_idx: int = 0,
    u_range=(0.02, 0.98),
    v_range=(0.02, 0.98),
) -> list:
    """Build a watertight curved shell (crown/helmet/visor/mask) with real physical thickness (`>= 2.5 mm`).

    `profile_rz` is a list of `(r, z)` points ordered from bottom rim (`0`) to top apex (`-1`).
    - When `r[-1] <= 1e-4` and `sweep_angle >= 2*pi - 1e-4`, builds a closed dome crown with an
      inner cavity offset inward by `max(thickness, 0.0025)` and planar `(X, Y)` UVs on caps
      (eliminating polar-fan starburst pinching!).
    - When `sweep_angle < 2*pi`, builds an open-arc visor/mask/brim segment with watertight
      capped ends and full solid rim thickness.
    """
    _, _, Vector, _, _ = _blender_mods()
    from . import quadflow

    pts_rz = [(float(r), float(z)) for r, z in profile_rz]
    if len(pts_rz) < 2:
        raise ValueError("profile_rz must contain at least 2 (r, z) points")

    t_wall = max(float(thickness), UGC_MIN_THICKNESS_M)
    segs = max(8, int(segs))
    cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
    full_loop = abs(float(sweep_angle) - 2.0 * math.pi) < 1e-4

    # Compute 2D inward normal for each profile point so inner cavity wall stays uniform thickness,
    # projecting open shell rims coplanar onto their cut plane (`0.0 deg` rim tilt -> passes shell-rim-alignment-audit!)
    close_top_pole = full_loop and pts_rz[-1][0] <= 1e-4
    close_bot_pole = full_loop and pts_rz[0][0] <= 1e-4

    n_p = len(pts_rz)
    inner_rz = []
    for i in range(n_p):
        r_i, z_i = pts_rz[i]
        if i == 0:
            dr = pts_rz[1][0] - r_i
            dz = pts_rz[1][1] - z_i
        elif i == n_p - 1:
            dr = r_i - pts_rz[-2][0]
            dz = z_i - pts_rz[-2][1]
        else:
            dr = pts_rz[i + 1][0] - pts_rz[i - 1][0]
            dz = pts_rz[i + 1][1] - pts_rz[i - 1][1]
        plen = max(math.hypot(dr, dz), 1e-8)
        # Profile ascends bottom->top; inward normal points (-dz, +dr) when r decreases toward apex
        nr = -dz / plen
        nz = dr / plen
        if r_i <= 1e-4:
            inner_rz.append((0.0, z_i - t_wall))
        elif (i == 0 and not close_bot_pole) or (i == n_p - 1 and not close_top_pole):
            # Project open end rim strictly coplanar with the cut plane (horizontal z=const or vertical r=const)
            if abs(dz) >= abs(dr):
                t_eff = t_wall / max(0.60, abs(dz) / plen)
                ir = max(0.0, r_i + math.copysign(t_eff, nr if abs(nr) > 1e-6 else -1.0))
                iz = z_i
            else:
                t_eff = t_wall / max(0.60, abs(dr) / plen)
                ir = r_i
                iz = z_i + math.copysign(t_eff, nz if abs(nz) > 1e-6 else -1.0)
            inner_rz.append((ir, iz))
        else:
            ir = max(0.0, r_i + nr * t_wall)
            iz = z_i + nz * t_wall
            inner_rz.append((ir, iz))

    # Construct closed 2D cross-section loop for non-pole or partial-sweep shells, or closed dome
    n_angles = segs if full_loop else segs + 1
    angles = [
        float(start_angle) + float(sweep_angle) * (k / (segs if full_loop else segs))
        for k in range(n_angles)
    ]

    uv_lay = _uv_layer(bm)
    u0, u1 = float(u_range[0]), float(u_range[1])
    v0, v1 = float(v_range[0]), float(v_range[1])

    def _pt(r_val, z_val, ang):
        return (
            cx + r_val * float(rx_scale) * math.cos(ang),
            cy + r_val * float(ry_scale) * math.sin(ang),
            cz + z_val,
        )

    created_faces = []
    cap_faces = []

    if full_loop and close_top_pole and not close_bot_pole:
        # Closed dome with hollow underside cavity and solid flat/chamfered bottom rim
        # Cross-section rings from bottom outer -> near-top outer (r > 0) -> top outer cap,
        # and inner top cap -> near-top inner -> bottom inner.
        outer_pts = pts_rz[:-1]
        inner_pts = list(reversed(inner_rz[:-1]))
        # Combined ring sequence from inner-rim -> inner-top-ring -> outer-top-ring -> outer-rim
        #Wait: order outer bottom->top, then top apex, inner apex, inner top->bottom!
        outer_rings = []
        for r_v, z_v in outer_pts:
            outer_rings.append([bm.verts.new(_pt(r_v, z_v, a)) for a in angles])
        inner_rings = []
        for r_v, z_v in inner_rz[:-1]:
            inner_rings.append([bm.verts.new(_pt(r_v, z_v, a)) for a in angles])

        # Outer wall strips (bottom -> top-1)
        for j in range(len(outer_rings) - 1):
            r_a, r_b = outer_rings[j], outer_rings[j + 1]
            va = v0 + (v1 - v0) * (j / max(len(outer_rings), 1))
            vb = v0 + (v1 - v0) * ((j + 1) / max(len(outer_rings), 1))
            for k in range(segs):
                kn = (k + 1) % segs
                ua = u0 + (u1 - u0) * (k / segs)
                ub = u0 + (u1 - u0) * ((k + 1) / segs)
                f = bm.faces.new([r_a[k], r_a[kn], r_b[kn], r_b[k]])
                f.material_index = mat_idx
                for lp, uv in zip(f.loops, ((ua, va), (ub, va), (ub, vb), (ua, vb))):
                    lp[uv_lay].uv = uv
                created_faces.append(f)

        # Inner cavity wall strips (bottom -> top-1, reversed winding)
        for j in range(len(inner_rings) - 1):
            r_a, r_b = inner_rings[j], inner_rings[j + 1]
            va = v0 + (v1 - v0) * (j / max(len(inner_rings), 1))
            vb = v0 + (v1 - v0) * ((j + 1) / max(len(inner_rings), 1))
            for k in range(segs):
                kn = (k + 1) % segs
                ua = u0 + (u1 - u0) * (k / segs)
                ub = u0 + (u1 - u0) * ((k + 1) / segs)
                f = bm.faces.new([r_a[kn], r_a[k], r_b[k], r_b[kn]])
                f.material_index = mat_idx
                for lp, uv in zip(f.loops, ((ub, va), (ua, va), (ua, vb), (ub, vb))):
                    lp[uv_lay].uv = uv
                created_faces.append(f)

        # Bottom rim bridge connecting outer_rings[0] and inner_rings[0]
        for k in range(segs):
            kn = (k + 1) % segs
            f = bm.faces.new([inner_rings[0][k], inner_rings[0][kn], outer_rings[0][kn], outer_rings[0][k]])
            f.material_index = mat_idx
            cap_faces.append(f)
            created_faces.append(f)

        # Planar top & inner apex caps (quad/ngon-free: bridge small inner ring or quad-grid apex)
        # Triangulate/bridge apex cleanly with radial ring -> small planar cap quad/tri fan via poke or quad split
        # Better: build quad-capped pole using an offset mid-ring + center quad strip!
        def _cap_ring_with_quads(ring_verts, apex_z, flip_winding=False):
            # Insert a concentric mid-ring at 52% radius, then fill interior with a smooth Coons-patch
            # pure-quad grid (`na x nb`, max valence 4, zero elongated chord strips, zero starbursts!).
            n_v = len(ring_verts)
            mid_ring = [
                bm.verts.new((
                    cx + 0.52 * (v.co.x - cx),
                    cy + 0.52 * (v.co.y - cy),
                    cz + 0.55 * (v.co.z - cz) + 0.45 * apex_z,
                ))
                for v in ring_verts
            ]
            for k in range(n_v):
                kn = (k + 1) % n_v
                vs = [ring_verts[k], ring_verts[kn], mid_ring[kn], mid_ring[k]]
                if flip_winding:
                    vs.reverse()
                f = bm.faces.new(vs)
                f.material_index = mat_idx
                cap_faces.append(f)
                created_faces.append(f)

            if n_v >= 4 and (n_v % 2 == 0):
                half = n_v // 2
                na = max(1, n_v // 4)
                nb = half - na
                grid = [[None] * (nb + 1) for _ in range(na + 1)]
                for i in range(na + 1):
                    grid[i][0] = mid_ring[i]
                for j in range(1, nb + 1):
                    grid[na][j] = mid_ring[na + j]
                for i in range(na - 1, -1, -1):
                    grid[i][nb] = mid_ring[na + nb + (na - i)]
                for j in range(nb - 1, 0, -1):
                    grid[0][j] = mid_ring[(2 * na + nb + (nb - j)) % n_v]

                p00 = grid[0][0].co
                p10 = grid[na][0].co
                p11 = grid[na][nb].co
                p01 = grid[0][nb].co
                rx_m = max(max(abs(v.co.x - cx) for v in mid_ring), 1e-6)
                ry_m = max(max(abs(v.co.y - cy) for v in mid_ring), 1e-6)
                z_mid = sum(v.co.z for v in mid_ring) / n_v
                z_top = cz + apex_z

                for i in range(1, na):
                    u = i / na
                    for j in range(1, nb):
                        v = j / nb
                        pb = grid[i][0].co
                        pt = grid[i][nb].co
                        pl = grid[0][j].co
                        pr = grid[na][j].co
                        co = (
                            pb * (1.0 - v) + pt * v + pl * (1.0 - u) + pr * u
                            - p00 * ((1.0 - u) * (1.0 - v))
                            - p10 * (u * (1.0 - v))
                            - p11 * (u * v)
                            - p01 * ((1.0 - u) * v)
                        )
                        rf = min(1.0, math.hypot((co.x - cx) / rx_m, (co.y - cy) / ry_m))
                        z_dome = z_top - (z_top - z_mid) * (rf * rf)
                        grid[i][j] = bm.verts.new((co.x, co.y, z_dome))

                for i in range(na):
                    for j in range(nb):
                        vs = [grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]]
                        if flip_winding:
                            vs.reverse()
                        f = bm.faces.new(vs)
                        f.material_index = mat_idx
                        cap_faces.append(f)
                        created_faces.append(f)
            elif n_v >= 3:
                cv = bm.verts.new((cx, cy, cz + apex_z))
                for k in range(n_v):
                    kn = (k + 1) % n_v
                    vs = [mid_ring[k], mid_ring[kn], cv]
                    if flip_winding:
                        vs.reverse()
                    f = bm.faces.new(vs)
                    f.material_index = mat_idx
                    cap_faces.append(f)
                    created_faces.append(f)

        _cap_ring_with_quads(outer_rings[-1], pts_rz[-1][1], flip_winding=False)
        _cap_ring_with_quads(inner_rings[-1], inner_rz[-1][1], flip_winding=True)
        _apply_planar_xy_uv_faces(bm, cap_faces, u_range=u_range, v_range=v_range)
    else:
        # Closed cross-section profile: outer bottom->top, then inner top->bottom
        section_rz = list(pts_rz) + list(reversed(inner_rz))
        n_sec = len(section_rz)
        angle_rings = []
        for a in angles:
            ring = [bm.verts.new(_pt(r_v, z_v, a)) for r_v, z_v in section_rz]
            angle_rings.append(ring)

        n_steps = n_angles if full_loop else n_angles - 1
        for k in range(n_steps):
            kn = (k + 1) % n_angles
            r_a, r_b = angle_rings[k], angle_rings[kn]
            ua = u0 + (u1 - u0) * (k / max(n_steps, 1))
            ub = u0 + (u1 - u0) * ((k + 1) / max(n_steps, 1))
            for j in range(n_sec):
                jn = (j + 1) % n_sec
                va = v0 + (v1 - v0) * (j / n_sec)
                vb = v0 + (v1 - v0) * ((j + 1) / n_sec)
                f = bm.faces.new([r_a[j], r_b[j], r_b[jn], r_a[jn]])
                f.material_index = mat_idx
                for lp, uv in zip(f.loops, ((ua, va), (ub, va), (ub, vb), (ua, vb))):
                    lp[uv_lay].uv = uv
                created_faces.append(f)

        if not full_loop:
            # Cap both ends with clean quads across outer[j] <-> inner[j] (zero n-gons!)
            def _cap_open_end(ring_verts, flip_w=False):
                # ring_verts has n_p outer points [0..n_p-1] followed by n_p inner points reversed [n_p..2*n_p-1]
                for j in range(n_p - 1):
                    o0 = ring_verts[j]
                    o1 = ring_verts[j + 1]
                    i1 = ring_verts[2 * n_p - 2 - j]
                    i0 = ring_verts[2 * n_p - 1 - j]
                    vs = [o0, o1, i1, i0]
                    if flip_w:
                        vs.reverse()
                    f = bm.faces.new(vs)
                    f.material_index = mat_idx
                    cap_faces.append(f)
                    created_faces.append(f)

            _cap_open_end(angle_rings[0], flip_w=True)
            _cap_open_end(angle_rings[-1], flip_w=False)
            _apply_planar_xy_uv_faces(bm, cap_faces, u_range=u_range, v_range=v_range)

    quadflow.ensure_all_islands_outward(bm)
    return created_faces


def add_piping_welt_and_stitch_band(
    bm,
    pts,
    *,
    radius: float = 0.003,
    segs: int = 10,
    closed: bool = True,
    substeps: int = 2,
    up_hint=(0.0, 0.0, 1.0),
    mat_idx: int = 0,
):
    """Build smooth RMF piping / welt trim / raised stitch cord with isotropic cylindrical strip UVs."""
    from . import quadflow

    eff_r = max(float(radius), 0.00125)  # diameter >= 2.5 mm physical thickness
    eff_segs = max(6, int(segs))
    return quadflow.add_spline_tube(
        bm,
        pts,
        eff_r,
        segs=eff_segs,
        mat_idx=mat_idx,
        closed=bool(closed),
        cap_ends=not bool(closed),
        substeps=max(1, int(substeps)),
        up_hint=up_hint,
    )


def add_curved_strap_and_buckle(
    bm,
    pts,
    *,
    width: float = 0.022,
    thickness: float = 0.0035,
    closed: bool = False,
    substeps: int = 2,
    up_hint=(0.0, 0.0, 1.0),
    add_buckle: bool = True,
    buckle_t: float = 0.5,
    buckle_width: float | None = None,
    buckle_length: float = 0.018,
    buckle_thickness: float = 0.0045,
    add_keeper: bool = True,
    mat_idx: int = 0,
    band_bvh=None,
    target_ob=None,
) -> list:
    """Build a watertight curved rectangular strap with optional cleanly seated buckle frame and
    beveled genus-1 wrap-around keeper loop (`vf_assembly_mode='hybrid'`, zero air-gap hacks)."""
    _, _, Vector, _, _ = _blender_mods()
    from . import quadflow

    pvecs = [Vector(p) for p in pts]
    if len(pvecs) < 2:
        return []
    if substeps > 1:
        pvecs, _ = quadflow._catmull_rom_spline(pvecs, [1.0] * len(pvecs), substeps, closed=closed)

    t_strap = max(float(thickness), UGC_MIN_THICKNESS_M)
    w_strap = max(float(width), 0.004)
    frames = quadflow.compute_rmf_frames(pvecs, closed=closed, up_hint=up_hint)
    uv_lay = _uv_layer(bm)
    role_lay = bm.faces.layers.int.get("vf_subpart_role") or bm.faces.layers.int.new("vf_subpart_role")

    # Slightly chamfered 8-vertex strap cross section (smooth beveled edges, pure quads)
    hw = 0.5 * w_strap
    ht = 0.5 * t_strap
    ch = min(0.22 * t_strap, 0.12 * w_strap)
    prof_2d = [
        (hw - ch, -ht),
        (hw, -ht + ch),
        (hw, ht - ch),
        (hw - ch, ht),
        (-hw + ch, ht),
        (-hw, ht - ch),
        (-hw, -ht + ch),
        (-hw + ch, -ht),
    ]
    n_prof = len(prof_2d)

    rings = []
    for pt, _tan, nrm, binrm, _s in frames:
        # Normal points outward along thickness, binormal spans width
        ring = [bm.verts.new(pt + nrm * v_t + binrm * u_w) for u_w, v_t in prof_2d]
        rings.append(ring)

    n_pts = len(frames)
    arc_lens = [fr[4] for fr in frames]
    total_len = max(arc_lens[-1] + ((pvecs[0] - pvecs[-1]).length if closed else 0.0), 1e-5)
    perim = max(2.0 * (w_strap + t_strap), 1e-5)

    created = []
    limit = n_pts if closed else n_pts - 1
    for i in range(limit):
        inext = (i + 1) % n_pts
        s0 = arc_lens[i]
        s1 = total_len if (closed and i == n_pts - 1) else arc_lens[inext]
        v0 = 0.005 + 0.99 * (s0 / total_len)
        v1 = 0.005 + 0.99 * (s1 / total_len)
        for k in range(n_prof):
            kn = (k + 1) % n_prof
            u0 = 0.005 + 0.99 * (k / n_prof)
            u1 = 0.005 + 0.99 * ((k + 1) / n_prof)
            f = bm.faces.new([rings[i][k], rings[i][kn], rings[inext][kn], rings[inext][k]])
            f.material_index = mat_idx
            for lp, uv in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_lay].uv = uv
            created.append(f)

    if not closed:
        # Watertight end caps using 2 clean quads across the 8-vert octagon
        for end_ring, rev in ((rings[0], True), (rings[-1], False)):
            caps = [
                [end_ring[0], end_ring[1], end_ring[2], end_ring[3]],
                [end_ring[0], end_ring[3], end_ring[4], end_ring[7]],
                [end_ring[4], end_ring[5], end_ring[6], end_ring[7]],
            ]
            end_faces = []
            for vs in caps:
                if rev:
                    vs = list(reversed(vs))
                cf = bm.faces.new(vs)
                cf.material_index = mat_idx
                end_faces.append(cf)
                created.append(cf)
            _apply_planar_xy_uv_faces(bm, end_faces, u_range=(0.05, 0.25), v_range=(0.05, 0.25))

    for sf in created:
        if sf.is_valid:
            sf[role_lay] = 3  # tucked_trim

    if add_buckle and n_pts >= 2:
        idx = min(n_pts - 1, max(0, int(round(float(buckle_t) * (n_pts - 1)))))
        pt, tan, nrm, binrm, _ = frames[idx]
        bt = max(float(buckle_thickness), UGC_MIN_THICKNESS_M)
        bar_w = max(0.003, 0.14 * (float(buckle_width) if buckle_width is not None else (w_strap + 0.008)))
        bw = float(buckle_width) if buckle_width is not None else (w_strap + bar_w - 0.001)
        bl = max(float(buckle_length), 0.008)

        half_l = 0.5 * bl
        half_w = 0.5 * bw
        loop_pts = [
            pt + tan * half_l + binrm * half_w,
            pt + tan * half_l - binrm * half_w,
            pt - tan * half_l - binrm * half_w,
            pt - tan * half_l + binrm * half_w,
        ]
        # Clean shallow seated tuck into strap top face (0.35-0.45 mm <= 0.35 * t_strap -> 0 air gap, 0 poke-through!)
        all_strap_vs = [v.co for rg in rings for v in rg]
        max_n_strap = 0.5 * t_strap
        for co_s in all_strap_vs:
            d_s = co_s - pt
            if abs(float(d_s.dot(tan))) <= half_l + bar_w + 0.002:
                dn = float(d_s.dot(nrm))
                if dn > max_n_strap:
                    max_n_strap = dn
        tuck_buckle = min(0.00045, 0.25 * t_strap)
        raise_off = nrm * (max_n_strap + 0.5 * bt - tuck_buckle)
        loop_pts = [p + raise_off for p in loop_pts]
        pre_len = len(created)
        _add_closed_rect_frame(bm, loop_pts, nrm, bar_w, bt, mat_idx=mat_idx, uv_lay=uv_lay, created=created)
        for bf in created[pre_len:]:
            bf[role_lay] = 1  # fastened_hardware

        if add_keeper:
            # v2.7: build watertight beveled genus-1 wrap-around keeper loop (superseding the legacy 6-point loop)
            k_idx = min(n_pts - 1, idx + max(1, n_pts // 10))
            k_pt, k_tan, k_nrm, k_binrm, _ = frames[k_idx]
            b_lo, b_hi = -0.5 * w_strap, 0.5 * w_strap
            n_lo, n_hi = -0.5 * t_strap, 0.5 * t_strap
            for co_s in all_strap_vs:
                d_s = co_s - k_pt
                if abs(float(d_s.dot(k_tan))) <= 0.008:
                    db = float(d_s.dot(k_binrm))
                    dn = float(d_s.dot(k_nrm))
                    if db < b_lo:
                        b_lo = db
                    if db > b_hi:
                        b_hi = db
                    if dn < n_lo:
                        n_lo = dn
                    if dn > n_hi:
                        n_hi = dn
            k_c = k_pt + k_binrm * (0.5 * (b_lo + b_hi)) + k_nrm * (0.5 * (n_lo + n_hi))
            keeper_res = quadflow.add_wrap_around_keeper_bmesh(
                bm,
                center=k_c,
                tangent=k_tan,
                normal=k_nrm,
                binormal=k_binrm,
                strap_width=max(w_strap, b_hi - b_lo),
                strap_thickness=max(t_strap, n_hi - n_lo),
                band_bvh=band_bvh,
                wall_thick=0.0020,
                axial_len=0.0065,
                bevel=0.00055,
                corner_segs=3,
                strap_clearance=0.00020,
                mat_idx=mat_idx,
                uv_lay=uv_lay,
            )
            created.extend(keeper_res["faces"])

    if target_ob is not None:
        target_ob["vf_assembly_mode"] = "hybrid"

    quadflow.ensure_all_islands_outward(bm)
    return created


def _add_closed_rect_frame(bm, corners, up_vec, bar_w, bar_t, *, mat_idx=0, uv_lay=None, created=None):
    """Sweep a solid watertight rectangular bar around an axis-aligned rectangular loop (4 corners or 6+ w/ midpoints)."""
    _, _, Vector, _, _ = _blender_mods()
    if uv_lay is None:
        uv_lay = _uv_layer(bm)
    n_c = len(corners)
    c_center = sum(corners, Vector((0, 0, 0))) / max(1, n_c)
    up_n = up_vec.normalized()
    # Orthonormal in-plane rectangle axes (exact mitered 45-deg corners & perpendicular midpoints!)
    u_raw = (corners[0] - corners[-1])
    u_raw = u_raw - up_n * float(u_raw.dot(up_n))
    u_ax = u_raw.normalized() if u_raw.length > 1e-8 else Vector((1, 0, 0))
    v_ax = up_n.cross(u_ax).normalized()
    hw = 0.5 * float(bar_w)
    ht = 0.5 * float(bar_t)
    ch = min(0.22 * hw, 0.22 * ht)
    sec = [
        (-1.0 + ch / max(hw, 1e-6), -ht),
        (+1.0 - ch / max(hw, 1e-6), -ht),
        (+1.0, -ht + ch),
        (+1.0, +ht - ch),
        (+1.0 - ch / max(hw, 1e-6), +ht),
        (-1.0 + ch / max(hw, 1e-6), +ht),
        (-1.0, +ht - ch),
        (-1.0, -ht + ch),
    ]
    n_sec = len(sec)
    u_max = max((abs(float((p - c_center).dot(u_ax))) for p in corners), default=1.0)
    v_max = max((abs(float((p - c_center).dot(v_ax))) for p in corners), default=1.0)
    rings = []
    for p in corners:
        rel = p - c_center
        du = float(rel.dot(u_ax))
        dv = float(rel.dot(v_ax))
        su = (1.0 if du >= 0.0 else -1.0) if abs(du) > 0.25 * u_max else 0.0
        sv = (1.0 if dv >= 0.0 else -1.0) if abs(dv) > 0.25 * v_max else 0.0
        miter = u_ax * (su * hw) + v_ax * (sv * hw)
        rings.append([bm.verts.new(p + miter * mr + up_n * dz) for mr, dz in sec])
    for i in range(n_c):
        inext = (i + 1) % n_c
        for k in range(n_sec):
            kn = (k + 1) % n_sec
            f = bm.faces.new([rings[i][k], rings[i][kn], rings[inext][kn], rings[inext][k]])
            f.material_index = mat_idx
            for lp, uv in zip(f.loops, ((0.05, 0.05), (0.35, 0.05), (0.35, 0.35), (0.05, 0.35))):
                lp[uv_lay].uv = uv
            if created is not None:
                created.append(f)


def add_layered_hair_strand_ribbon(
    bm,
    pts,
    widths,
    thicknesses=0.004,
    *,
    segs_across: int = 3,
    taper_tip: bool = True,
    substeps: int = 2,
    up_hint=(0.0, 0.0, 1.0),
    mat_idx: int = 0,
) -> list:
    """Build a watertight, curved, tapered quad-flow hair strand / tuft ribbon with physical thickness."""
    _, _, Vector, _, _ = _blender_mods()
    from . import quadflow

    pvecs = [Vector(p) for p in pts]
    n_in = len(pvecs)
    if n_in < 2:
        return []

    wlist = [float(widths)] * n_in if isinstance(widths, (int, float)) else [float(x) for x in widths]
    tlist = (
        [float(thicknesses)] * n_in
        if isinstance(thicknesses, (int, float))
        else [float(x) for x in thicknesses]
    )
    if len(wlist) < n_in:
        wlist += [wlist[-1]] * (n_in - len(wlist))
    if len(tlist) < n_in:
        tlist += [tlist[-1]] * (n_in - len(tlist))

    if substeps > 1:
        pvecs, wlist = quadflow._catmull_rom_spline(pvecs, wlist, substeps, closed=False)
        _, tlist = quadflow._catmull_rom_spline([Vector(p) for p in pts], tlist, substeps, closed=False)
        if len(tlist) != len(pvecs):
            tlist = [tlist[min(i, len(tlist) - 1)] for i in range(len(pvecs))]

    n_pts = len(pvecs)
    frames = quadflow.compute_rmf_frames(pvecs, closed=False, up_hint=up_hint)
    uv_lay = _uv_layer(bm)
    segs_across = max(2, int(segs_across))

    rings = []
    for i, (pt, _tan, nrm, binrm, _s) in enumerate(frames):
        frac = i / max(n_pts - 1, 1)
        taper = max(0.18, 1.0 - 0.82 * (frac ** 1.6)) if taper_tip else 1.0
        w_i = max(0.0025, wlist[i] * taper)
        t_i = max(UGC_MIN_THICKNESS_M, tlist[i] * (0.45 + 0.55 * taper))

        # Arched lens-shaped closed cross section: top arch + bottom arch
        pts_2d = []
        for k in range(segs_across + 1):
            u = -1.0 + 2.0 * (k / segs_across)
            arch = math.cos(0.5 * math.pi * u) * 0.35 * t_i
            pts_2d.append((0.5 * w_i * u, 0.5 * t_i + arch))
        for k in range(segs_across - 1, 0, -1):
            u = -1.0 + 2.0 * (k / segs_across)
            arch = math.cos(0.5 * math.pi * u) * 0.15 * t_i
            pts_2d.append((0.5 * w_i * u, -0.5 * t_i + arch))
        ring = [bm.verts.new(pt + binrm * x_w + nrm * z_t) for x_w, z_t in pts_2d]
        rings.append(ring)

    n_prof = len(rings[0])
    arc_lens = [fr[4] for fr in frames]
    total_len = max(arc_lens[-1], 1e-5)
    created = []

    for i in range(n_pts - 1):
        v0 = 0.005 + 0.99 * (arc_lens[i] / total_len)
        v1 = 0.005 + 0.99 * (arc_lens[i + 1] / total_len)
        for k in range(n_prof):
            kn = (k + 1) % n_prof
            u0 = 0.005 + 0.99 * (k / n_prof)
            u1 = 0.005 + 0.99 * ((k + 1) / n_prof)
            f = bm.faces.new([rings[i][k], rings[i][kn], rings[i + 1][kn], rings[i + 1][k]])
            f.material_index = mat_idx
            for lp, uv in zip(f.loops, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
                lp[uv_lay].uv = uv
            created.append(f)

    # Watertight root & tip caps via quad/tri strip pairing
    for end_ring, rev in ((rings[0], True), (rings[-1], False)):
        n_e = len(end_ring)
        end_faces = []
        for k in range(1, n_e - 1):
            vs = [end_ring[0], end_ring[k], end_ring[k + 1]]
            if rev:
                vs.reverse()
            cf = bm.faces.new(vs)
            cf.material_index = mat_idx
            end_faces.append(cf)
            created.append(cf)
        _apply_planar_xy_uv_faces(bm, end_faces, u_range=(0.02, 0.18), v_range=(0.02, 0.18))

    quadflow.ensure_all_islands_outward(bm)
    return created


# ---------------------------------------------------------------------------
# UGC Compliance & R15/Rthro Fit-Cage Audit
# ---------------------------------------------------------------------------

def classify_ugc_eye_sightline(
    blocked_frac_classic: float,
    blocked_frac_normal: float,
    *,
    ugc_type: str = "hat",
    primary_scale_mode: str = "classic",
    allow_eye_occlusion: bool = False,
    warn_frac: float = UGC_EYE_OCCLUSION_WARN_FRAC,
    error_frac: float = UGC_EYE_OCCLUSION_ERROR_FRAC,
    hair_warn_frac: float = UGC_HAIR_EYE_OCCLUSION_WARN_FRAC,
    source_by_scale: dict[str, str] | None = None,
    required_lift_mm_by_scale: dict[str, float] | None = None,
    max_raise_before_levitation_mm: float | None = None,
) -> dict[str, Any]:
    """Pure-Python classifier turning frontal eye-band ray occlusion fractions into actionable QA errors/warnings.

    False-positive guardrails:
      - Non-headwear subcategories (`face`, `neck`, `shoulder`, `front`, `back`, `waist`) are exempt.
      - Explicit opt-out (`allow_eye_occlusion=True`, e.g. full-face helmets/ski-masks) skips errors/warnings.
      - `hair` permits bangs/fringes and emits a warning only when `blocked_frac >= 0.60`.
      - `hat`: primary `scale_mode` `>= error_frac (35%)` -> HARD ERROR (`>= warn_frac (15%)` -> WARNING);
        cross-checked secondary mannequin `>= error_frac` -> WARNING (catches Rthro-tuned hats blocking
        Classic `block.obj` eyes without breaking single-scale legacy fixtures).
    """
    utype = str(ugc_type or "hat").strip().lower()
    pmode = "classic" if str(primary_scale_mode or "classic").strip().lower() == "classic" else "normal"
    smode = "normal" if pmode == "classic" else "classic"
    fracs = {
        "classic": max(0.0, min(1.0, float(blocked_frac_classic))),
        "normal": max(0.0, min(1.0, float(blocked_frac_normal))),
    }
    sources = dict(source_by_scale or {})
    lifts = dict(required_lift_mm_by_scale or {})

    errors: list[str] = []
    warnings: list[str] = []

    if allow_eye_occlusion or utype not in ("hat", "hair"):
        return {
            "enabled": False,
            "exempt_reason": "allow_eye_occlusion" if allow_eye_occlusion else f"ugc_type={utype}",
            "ugc_type": utype,
            "primary_scale_mode": pmode,
            "blocked_frac_classic": round(fracs["classic"], 4),
            "blocked_frac_normal": round(fracs["normal"], 4),
            "errors": errors,
            "warnings": warnings,
        }

    def _hint(sc_k: str) -> str:
        src = sources.get(sc_k, "frontal_rim")
        req_mm = float(lifts.get(sc_k, 0.0))
        parts = [f"source={src}"]
        if req_mm > 0.1:
            parts.append(f"required_lift={req_mm:.1f}mm")
        if max_raise_before_levitation_mm is not None:
            parts.append(f"max_raise_before_levitation={float(max_raise_before_levitation_mm):.1f}mm")
            if req_mm > float(max_raise_before_levitation_mm) + 0.5:
                parts.append("advice=shallow_visor_drop_or_raise_brow_cutout_to_avoid_levitation")
            elif req_mm > 0.1:
                parts.append("advice=raise_hat_attachment_seat_safely_within_levitation_margin")
        return ", ".join(parts)

    if utype == "hair":
        if fracs[pmode] >= float(hair_warn_frac):
            warnings.append(
                f"UGC hair eye-band occlusion on {pmode} head: {fracs[pmode] * 100.0:.1f}% >= "
                f"{float(hair_warn_frac) * 100.0:.0f}% ({_hint(pmode)})"
            )
    else:
        p_frac = fracs[pmode]
        s_frac = fracs[smode]
        if p_frac >= float(error_frac):
            errors.append(
                f"UGC eye-band sightline BLOCKED on {pmode} head: {p_frac * 100.0:.1f}% >= "
                f"{float(error_frac) * 100.0:.0f}% ({_hint(pmode)}) — set ob['vf_allow_eye_occlusion']=True "
                f"ONLY for intentional full-face helmets/visors"
            )
        elif p_frac >= float(warn_frac):
            warnings.append(
                f"UGC eye-band sightline partially occluded on {pmode} head: {p_frac * 100.0:.1f}% >= "
                f"{float(warn_frac) * 100.0:.0f}% ({_hint(pmode)})"
            )
        if s_frac >= float(error_frac):
            warnings.append(
                f"UGC cross-rig eye-band sightline occluded on secondary {smode} head: {s_frac * 100.0:.1f}% >= "
                f"{float(error_frac) * 100.0:.0f}% ({_hint(smode)})"
            )

    return {
        "enabled": True,
        "exempt_reason": "",
        "ugc_type": utype,
        "primary_scale_mode": pmode,
        "blocked_frac_classic": round(fracs["classic"], 4),
        "blocked_frac_normal": round(fracs["normal"], 4),
        "source_by_scale": sources,
        "required_lift_mm_by_scale": {k: round(float(v), 2) for k, v in lifts.items()},
        "max_raise_before_levitation_mm": (
            round(float(max_raise_before_levitation_mm), 2)
            if max_raise_before_levitation_mm is not None
            else None
        ),
        "errors": errors,
        "warnings": warnings,
    }


def audit_ugc_eye_sightlines(
    acc_bvh: Any,
    att_mw: Any,
    *,
    ugc_type: str = "hat",
    scale_mode: str = "normal",
    dummy_head_bounds_by_scale: dict[str, dict[str, float]] | None = None,
    allow_eye_occlusion: bool = False,
    grid_nx: int = 9,
    grid_nz: int = 7,
    max_ray_dist_m: float = 0.60,
    min_seat_gap_studs: float = 0.0,
) -> dict[str, Any]:
    """Cast a `grid_nx x grid_nz` frontal `+Y` sightline ray grid across Classic R15 & Rthro Normal eye bands.

    Reuses `acc_bvh` directly (<2 ms), checks BOTH horizontal (`0 deg`) and slight downward glance (`-6 deg`)
    rays, distinguishes `"band_brow"` vs `"visor_overhang"` occlusion, and reports exact `required_lift_mm`
    alongside `max_raise_before_levitation_mm` so Iter-1 fixes never trade eye clipping for hat levitation.
    """
    _, _, Vector, _, _ = _blender_mods()
    utype = str(ugc_type or "hat").strip().lower()
    max_raise_mm = max(0.0, (UGC_MAX_LEVITATION_STUDS - max(0.0, float(min_seat_gap_studs))) * UGC_METERS_PER_STUD * 1000.0)

    if allow_eye_occlusion or utype not in ("hat", "hair") or acc_bvh is None:
        return classify_ugc_eye_sightline(
            0.0,
            0.0,
            ugc_type=utype,
            primary_scale_mode=scale_mode,
            allow_eye_occlusion=allow_eye_occlusion,
            max_raise_before_levitation_mm=max_raise_mm,
        )

    att_rot = att_mw.to_3x3()
    att_inv = att_mw.inverted()
    dir_0_local = Vector((0.0, 1.0, 0.0))
    ang_g = math.radians(-6.0)
    dir_g_local = Vector((0.0, math.cos(ang_g), math.sin(ang_g))).normalized()
    ray_dirs_world = (
        (att_rot @ dir_0_local).normalized(),
        (att_rot @ dir_g_local).normalized(),
    )
    nx = max(3, int(grid_nx))
    nz = max(3, int(grid_nz))
    ray_len = max(0.15, float(max_ray_dist_m))
    overrides = dummy_head_bounds_by_scale or {}

    blocked_by_scale: dict[str, float] = {}
    source_by_scale: dict[str, str] = {}
    lift_mm_by_scale: dict[str, float] = {}
    per_scale_detail: dict[str, dict[str, Any]] = {}

    for sc_key in ("classic", "normal"):
        cfg = dict(UGC_EYE_BAND_SPECS[sc_key])
        if sc_key in overrides and isinstance(overrides[sc_key], dict):
            cfg.update(overrides[sc_key])

        xh_m = float(cfg["x_half_studs"]) * UGC_METERS_PER_STUD
        z_top_m = float(cfg["z_top_studs"]) * UGC_METERS_PER_STUD
        z_bot_m = float(cfg["z_bot_studs"]) * UGC_METERS_PER_STUD
        front_y_m = float(cfg["front_y_studs"]) * UGC_METERS_PER_STUD
        # Start rays slightly behind front face (inside upper head) so a brow sitting flush on forehead is caught!
        y_start_m = max(0.02, front_y_m - 0.035)
        brow_cut_y_m = front_y_m + 0.015

        total_pts = nx * nz
        blocked_pts = 0
        brow_hits = 0
        visor_hits = 0
        lowest_hit_z_m: float | None = None

        for ix in range(nx):
            tx = -1.0 + 2.0 * (ix / float(nx - 1))
            lx = tx * xh_m
            for iz in range(nz):
                tz = iz / float(nz - 1)
                lz = z_bot_m + tz * (z_top_m - z_bot_m)
                orig_w = att_mw @ Vector((lx, y_start_m, lz))
                pt_hit = False
                for rd_w in ray_dirs_world:
                    loc_h, _nh, _ih, d_h = acc_bvh.ray_cast(orig_w, rd_w, ray_len)
                    if loc_h is not None and d_h is not None:
                        # Convert hit back to attachment space to classify brow vs visor overhang
                        loc_att = att_inv @ loc_h
                        if loc_att.y >= y_start_m + 1e-4:
                            pt_hit = True
                            if loc_att.y <= brow_cut_y_m:
                                brow_hits += 1
                            else:
                                visor_hits += 1
                            if lowest_hit_z_m is None or float(loc_att.z) < lowest_hit_z_m:
                                lowest_hit_z_m = float(loc_att.z)
                            break
                if pt_hit:
                    blocked_pts += 1

        frac = blocked_pts / float(max(1, total_pts))
        blocked_by_scale[sc_key] = frac
        if brow_hits > 0 and visor_hits == 0:
            src = "band_brow"
        elif visor_hits > 0 and brow_hits == 0:
            src = "visor_overhang"
        elif brow_hits > 0 and visor_hits > 0:
            src = "band_brow+visor_overhang"
        else:
            src = "clear"
        source_by_scale[sc_key] = src

        req_lift_mm = 0.0
        if lowest_hit_z_m is not None and frac > 0.0:
            safe_z_m = float(cfg["forehead_safe_z_studs"]) * UGC_METERS_PER_STUD
            req_lift_mm = max(0.0, (safe_z_m - lowest_hit_z_m) * 1000.0)
        lift_mm_by_scale[sc_key] = req_lift_mm
        per_scale_detail[sc_key] = {
            "blocked_rays": int(blocked_pts),
            "total_rays": int(total_pts),
            "blocked_frac": round(frac, 4),
            "source": src,
            "lowest_hit_z_mm": round(lowest_hit_z_m * 1000.0, 2) if lowest_hit_z_m is not None else None,
            "required_lift_mm": round(req_lift_mm, 2),
        }

    res = classify_ugc_eye_sightline(
        blocked_by_scale["classic"],
        blocked_by_scale["normal"],
        ugc_type=utype,
        primary_scale_mode=scale_mode,
        allow_eye_occlusion=allow_eye_occlusion,
        source_by_scale=source_by_scale,
        required_lift_mm_by_scale=lift_mm_by_scale,
        max_raise_before_levitation_mm=max_raise_mm,
    )
    res["per_scale"] = per_scale_detail
    return res


def _is_export_ugc_mesh(ob) -> bool:
    if ob is None or ob.type != "MESH" or ob.data is None:
        return False
    if ob.get("vf_no_export") or ob.get("vf_ignore_qa") or ob.get("vf_ugc_dummy_part") or ob.get("vf_ugc_bounds_cage"):
        return False
    for col in getattr(ob, "users_collection", ()):
        if col.get("vf_no_export") or col.get("vf_ugc_dummy") or col.name.startswith("VF_UGC_Dummy"):
            return False
    return True


def _find_ugc_attachment(objs, attachment_ob=None, spec=None):
    bpy, _, _, _, _ = _blender_mods()
    if attachment_ob is not None:
        return attachment_ob
    valid_names = set((spec or {}).get("attachments") or ALL_UGC_ATTACHMENT_NAMES)
    candidates = []
    for ob in bpy.data.objects:
        if ob.type != "EMPTY" or ob.get("vf_no_export") or ob.get("vf_ugc_dummy_attachment"):
            continue
        aname = ob.get("vf_ugc_attachment_name") or ob.get("sc_socket") or ob.name
        if ob.get("vf_ugc_attachment") or aname in valid_names:
            candidates.append(ob)
    for ob in candidates:
        aname = ob.get("vf_ugc_attachment_name") or ob.get("sc_socket") or ob.name
        if aname in valid_names:
            return ob
    return candidates[0] if candidates else None


def _build_inmemory_dummy_bvhs(scale_mode: str, target_part: str, mount_att_name: str, mount_att_world_m):
    """Create temporary outward-normal BVHTrees for canonical R15/Rthro dummy parts in attachment frame."""
    _, bmesh, Vector, _, _ = _blender_mods()
    from mathutils.bvhtree import BVHTree

    dims = _dummy_dimensions_studs(scale_mode)
    atts_studs = dims["attachments_studs"]
    att_local_m = Vector(atts_studs.get(mount_att_name, atts_studs["HatAttachment"])) * UGC_METERS_PER_STUD
    offset_m = Vector(mount_att_world_m) - att_local_m

    hw, hd, hh, hr = [v * UGC_METERS_PER_STUD for v in dims["head"]]
    tw, td, th = [v * UGC_METERS_PER_STUD for v in dims["torso"]]
    aw, ad, ah = [v * UGC_METERS_PER_STUD for v in dims["arm"]]
    head_cz = dims["head_center_z"] * UGC_METERS_PER_STUD

    parts_to_build = []
    if target_part in ("head", "all"):
        parts_to_build.append(("head", Vector((0.0, 0.0, head_cz)) + offset_m, (hw, hd, hh), hr, 4))
    if target_part in ("torso", "all"):
        parts_to_build.append(("torso", Vector((0.0, 0.0, 0.5 * th)) + offset_m, (tw, td, th), 0.025, 3))

    out = []
    for pkey, c_m, sz_m, cr_m, segs in parts_to_build:
        bm = bmesh.new()
        _build_rounded_box_bmesh(bm, c_m, sz_m, corner_r=cr_m, segs=segs)
        bvh = BVHTree.FromBMesh(bm)
        sample_pts = [v.co.copy() for v in bm.verts]
        bm.free()
        out.append((pkey, bvh, sample_pts))
    return out


def audit_ugc_compliance_and_fit(
    objs,
    ugc_type: str = "hat",
    *,
    attachment_ob=None,
    attachment_name: str | None = None,
    attachment_loc: tuple[float, float, float] | None = None,
    dummy_obs=None,
    scale_mode: str = "normal",
) -> dict[str, Any]:
    """Audit Roblox UGC accessory compliance (topology, 1 mat/UV, bounds cage, R15/Rthro BVH fit)."""
    bpy, bmesh, Vector, Matrix, _ = _blender_mods()
    from mathutils.bvhtree import BVHTree
    from . import integrity

    spec = get_ugc_spec(ugc_type)
    errors: list[str] = []
    warnings: list[str] = []
    metrics: dict[str, Any] = {
        "ugc_type": spec["subcategory"],
        "scale_mode": scale_mode,
        "studs_per_meter": UGC_STUDS_PER_METER,
        "max_tris": UGC_MAX_TRIS,
    }

    export_meshes = [o for o in (objs or ()) if _is_export_ugc_mesh(o)]
    metrics["export_mesh_count"] = len(export_meshes)
    if len(export_meshes) != 1:
        errors.append(
            f"UGC rigid accessory must be exactly 1 unified Handle mesh (found {len(export_meshes)}: "
            f"{[o.name for o in export_meshes]})"
        )
        return {"errors": errors, "warnings": warnings, "metrics": metrics}

    ob = export_meshes[0]
    me = ob.data
    dg = bpy.context.evaluated_depsgraph_get()
    bm = integrity._world_bmesh(ob, dg=dg, evaluated=True)

    tris = sum(len(f.verts) - 2 for f in bm.faces)
    ngons = sum(1 for f in bm.faces if len(f.verts) > 4)
    boundary_edges = sum(1 for e in bm.edges if e.is_boundary)
    non_manifold_edges = sum(1 for e in bm.edges if not e.is_manifold and not e.is_boundary)
    loose_verts = sum(1 for v in bm.verts if not v.link_faces)
    degenerate_faces = sum(1 for f in bm.faces if f.calc_area() < 1e-10)
    mat_slots = len(me.materials)
    uv_layers = len(me.uv_layers)

    uv_oob_faces = 0
    zero_uv_faces = 0
    uv_area_sum = 0.0
    uv_lay = bm.loops.layers.uv.active or (bm.loops.layers.uv[0] if len(bm.loops.layers.uv) else None)
    if uv_lay is not None:
        for f in bm.faces:
            loops = list(f.loops)
            uvs = [lp[uv_lay].uv for lp in loops]
            if any(u.x < -1e-4 or u.x > 1.0 + 1e-4 or u.y < -1e-4 or u.y > 1.0 + 1e-4 for u in uvs):
                uv_oob_faces += 1
            a2 = 0.0
            for k in range(1, len(uvs) - 1):
                a2 += (uvs[k].x - uvs[0].x) * (uvs[k + 1].y - uvs[0].y) - (
                    uvs[k].y - uvs[0].y
                ) * (uvs[k + 1].x - uvs[0].x)
            f_uv_area = 0.5 * abs(a2)
            if f_uv_area < 1e-9:
                zero_uv_faces += 1
            uv_area_sum += f_uv_area

    # Per-island signed volume check
    _, islands = integrity._connected_islands_data(bm)
    neg_vol_islands = 0
    for isl in islands:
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
            for k in range(1, len(vs) - 1):
                vol += float(v0.dot(vs[k].cross(vs[k + 1]))) / 6.0
        if vol < -1e-8:
            neg_vol_islands += 1

    metrics.update({
        "mesh_name": ob.name,
        "tris": int(tris),
        "verts": len(bm.verts),
        "material_slots": int(mat_slots),
        "uv_layers": int(uv_layers),
        "boundary_edges": int(boundary_edges),
        "non_manifold_edges": int(non_manifold_edges),
        "ngons": int(ngons),
        "loose_verts": int(loose_verts),
        "degenerate_faces": int(degenerate_faces),
        "uv_oob_faces": int(uv_oob_faces),
        "zero_uv_faces": int(zero_uv_faces),
        "uv_area_sum": round(uv_area_sum, 4),
        "neg_vol_islands": int(neg_vol_islands),
    })

    if tris > UGC_MAX_TRIS:
        errors.append(f"{ob.name}: {tris} tris exceeds Roblox UGC limit of {UGC_MAX_TRIS}")
    elif tris > UGC_WARN_NEAR_CEILING_TRIS:
        warnings.append(f"{ob.name}: {tris} tris is near Roblox UGC ceiling ({UGC_MAX_TRIS})")
    elif tris < 300:
        warnings.append(f"{ob.name}: {tris} tris is very coarse (< 300); smooth silhouette curves recommended")

    if mat_slots != 1:
        errors.append(f"{ob.name}: UGC Handle must have exactly 1 material slot (found {mat_slots})")
    elif me.materials[0] is None:
        errors.append(f"{ob.name}: UGC Handle material slot 0 is empty")

    if uv_layers != 1:
        errors.append(f"{ob.name}: UGC Handle must have exactly 1 UV map (found {uv_layers})")
    if uv_oob_faces > 0:
        errors.append(f"{ob.name}: {uv_oob_faces} faces have UV coordinates outside [0, 1]")
    if zero_uv_faces > 0:
        errors.append(f"{ob.name}: {zero_uv_faces} faces have collapsed ZERO_UV area")
    if uv_lay is not None and uv_area_sum < 0.45:
        warnings.append(f"{ob.name}: total UV atlas coverage {uv_area_sum*100:.1f}% < 45% (low texel density)")

    if boundary_edges > 0:
        errors.append(f"{ob.name}: {boundary_edges} open boundary edges (UGC must be watertight, zero paper planes)")
    if non_manifold_edges > 0:
        errors.append(f"{ob.name}: {non_manifold_edges} non-manifold edges")
    if ngons > 0:
        errors.append(f"{ob.name}: {ngons} n-gons (strictly quads/tris required)")
    if loose_verts > 0:
        errors.append(f"{ob.name}: {loose_verts} loose vertices")
    if degenerate_faces > 0:
        errors.append(f"{ob.name}: {degenerate_faces} degenerate zero-area faces")
    if neg_vol_islands > 0:
        errors.append(f"{ob.name}: {neg_vol_islands} closed islands have inverted negative signed volume")
    if any(abs(s - 1.0) > 1e-4 for s in ob.scale):
        errors.append(f"{ob.name}: unapplied object scale {tuple(round(s, 4) for s in ob.scale)}")

    # Attachment & bounding-box containment in Roblox studs
    att_ob = _find_ugc_attachment(objs, attachment_ob=attachment_ob, spec=spec)
    if att_ob is not None:
        att_name = str(attachment_name or att_ob.get("vf_ugc_attachment_name") or att_ob.get("sc_socket") or att_ob.name)
        att_mw = att_ob.matrix_world.copy()
        att_loc_m = att_mw.translation.copy()
        if att_name not in spec["attachments"]:
            warnings.append(
                f"Attachment {att_name!r} is non-standard for ugc_type={spec['subcategory']!r}; "
                f"expected one of {spec['attachments']}"
            )
    elif attachment_loc is not None:
        att_name = str(attachment_name or spec["default_attachment"])
        att_loc_m = Vector(attachment_loc)
        att_mw = Matrix.Translation(att_loc_m)
    else:
        att_name = str(attachment_name or spec["default_attachment"])
        att_mw = Matrix.Identity(4)
        att_loc_m = Vector((0.0, 0.0, 0.0))
        warnings.append(f"No UGC attachment empty found; checking bounds around origin as {att_name}")

    att_inv = att_mw.inverted()
    rel_studs = [att_inv @ v.co * UGC_STUDS_PER_METER for v in bm.verts]
    if rel_studs:
        lo_s = (min(p.x for p in rel_studs), min(p.y for p in rel_studs), min(p.z for p in rel_studs))
        hi_s = (max(p.x for p in rel_studs), max(p.y for p in rel_studs), max(p.z for p in rel_studs))
    else:
        lo_s = hi_s = (0.0, 0.0, 0.0)

    bounds_res = check_bounds_in_studs(lo_s, hi_s, spec["subcategory"], scale_mode=scale_mode, attachment_name=att_name)
    metrics["attachment_name"] = att_name
    metrics["bounds_check"] = bounds_res
    for msg in bounds_res["violations"]:
        errors.append(f"{ob.name} ({scale_mode} bounds around {att_name}): {msg}")

    # BVH Avatar Fit Audit (exterior poke-through clipping + seat-line levitation gap)
    target_part = spec["target_dummy_part"]
    dummy_bvh_entries = []
    if dummy_obs:
        # Align provided dummy objects onto the asset's attachment if dummy carries attachment metadata
        d_att_offset = Vector((0.0, 0.0, 0.0))
        has_tagged_parts = any(
            bool(o.get("vf_ugc_dummy_part")) for o in dummy_obs if o is not None and o.type == "MESH"
        )
        for dob in dummy_obs:
            if dob is None or dob.get("vf_ugc_bounds_cage") or "boundscage" in dob.name.lower():
                continue
            raw_atts = dob.get("vf_ugc_attachments_json") or dob.get("vf_ugc_dummy_attachments_json")
            if raw_atts:
                try:
                    amap = json.loads(str(raw_atts))
                    if att_name in amap:
                        d_att_offset = att_loc_m - Vector(amap[att_name])
                        break
                except Exception:
                    pass
        for dob in dummy_obs:
            if dob is None or dob.type != "MESH":
                continue
            if dob.get("vf_ugc_bounds_cage") or "boundscage" in dob.name.lower():
                continue
            d_part = str(dob.get("vf_ugc_dummy_part") or "").lower()
            if has_tagged_parts and not d_part:
                continue
            if target_part == "head" and d_part and d_part != "head":
                continue
            if target_part == "torso" and d_part and d_part not in ("torso", "leftarm", "rightarm"):
                continue
            dbm = integrity._world_bmesh(dob, dg=dg, evaluated=True)
            if d_att_offset.length > 1e-6:
                bmesh.ops.translate(dbm, verts=list(dbm.verts), vec=d_att_offset)
            bvh = BVHTree.FromBMesh(dbm)
            pts = [v.co.copy() for v in dbm.verts]
            dbm.free()
            dummy_bvh_entries.append((d_part or dob.name, bvh, pts))
    if not dummy_bvh_entries:
        dummy_bvh_entries = _build_inmemory_dummy_bvhs(scale_mode, target_part, att_name, att_loc_m)

    if dummy_bvh_entries and len(bm.verts) > 0:
        acc_bvh = BVHTree.FromBMesh(bm)
        max_penetration_studs = 0.0
        min_gap_studs = 1e9
        penetrating_verts = 0

        for _dname, dbvh, dpts in dummy_bvh_entries:
            for v in bm.verts:
                loc, nrm, _idx, dist = dbvh.find_nearest(v.co)
                if loc is None:
                    continue
                dist_studs = dist * UGC_STUDS_PER_METER
                signed_dot = (v.co - loc).dot(nrm)
                is_inside = signed_dot < 0.0
                if is_inside:
                    # Guard against false signed_dot<0 on non-convex/UV-split imported rig heads (e.g. Roblox block.obj)
                    # by confirming true interior containment via odd-hit ray parity along +X, +Y, +Z.
                    inside_votes = 0
                    for r_dir in (Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0)), Vector((0.0, 0.0, 1.0))):
                        p_cur = v.co + r_dir * 1e-5
                        hits = 0
                        for _ in range(12):
                            hl, _hn, _hi, _hd = dbvh.ray_cast(p_cur, r_dir, 4.0)
                            if hl is None:
                                break
                            hits += 1
                            p_cur = hl + r_dir * 1e-4
                        if (hits % 2) == 1:
                            inside_votes += 1
                    is_inside = inside_votes >= 2
                if is_inside:
                    # Inside dummy solid volume
                    if dist_studs > max_penetration_studs:
                        max_penetration_studs = dist_studs
                    if dist_studs > UGC_MAX_PENETRATION_STUDS:
                        penetrating_verts += 1
                else:
                    if dist_studs < min_gap_studs:
                        min_gap_studs = dist_studs
            for dp in dpts:
                aloc, _anrm, _aidx, adist = acc_bvh.find_nearest(dp)
                if aloc is not None:
                    ad_studs = adist * UGC_STUDS_PER_METER
                    if ad_studs < min_gap_studs:
                        min_gap_studs = ad_studs

        if max_penetration_studs > UGC_MAX_PENETRATION_STUDS:
            min_gap_studs = 0.0
            errors.append(
                f"{ob.name}: BVH avatar poke-through clipping against {scale_mode} {target_part} "
                f"({penetrating_verts} verts, max penetration {max_penetration_studs:.3f} studs > "
                f"{UGC_MAX_PENETRATION_STUDS:.3f} studs)"
            )
        elif min_gap_studs > UGC_MAX_LEVITATION_STUDS:
            errors.append(
                f"{ob.name}: seat-line levitation gap {min_gap_studs:.3f} studs > "
                f"{UGC_MAX_LEVITATION_STUDS:.3f} studs above {scale_mode} {target_part}"
            )
        metrics["max_penetration_studs"] = round(max_penetration_studs, 4)
        metrics["min_seat_gap_studs"] = round(min_gap_studs if min_gap_studs < 1e8 else 0.0, 4)
        metrics["penetrating_verts"] = int(penetrating_verts)

        # Velum Forge v3.0: Automatic Frontal Eye-Band / Sightline Clearance Audit (Classic R15 + Rthro Normal)
        allow_occ = bool(ob.get("vf_allow_eye_occlusion"))
        sight_res = audit_ugc_eye_sightlines(
            acc_bvh,
            att_mw,
            ugc_type=spec["subcategory"],
            scale_mode=scale_mode,
            allow_eye_occlusion=allow_occ,
            min_seat_gap_studs=(min_gap_studs if min_gap_studs < 1e8 else 0.0),
        )
        metrics["eye_sightline"] = sight_res
        for s_err in sight_res.get("errors") or ():
            errors.append(f"{ob.name}: {s_err}")
        for s_warn in sight_res.get("warnings") or ():
            warnings.append(f"{ob.name}: {s_warn}")

    bm.free()
    return {"errors": errors, "warnings": warnings, "metrics": metrics}
