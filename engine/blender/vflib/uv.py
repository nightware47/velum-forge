"""Declarative Hero-Weighted UV Auto-Packer & Mesh UV Applicator (`vflib.uv`).

Pure-Python MaxRects-BSSF ensemble packer (zero Blender dependency) + lazy-`bpy` mesh applicator:
  - Allocates optimal non-overlapping `(u0, v0, u1, v1)` boxes strictly inside `[0.002, 0.998]`.
  - Guarantees `>= max(4 px, gutter_px)` inter-box gutter (`>= 0.008` UV gap when `isolation_strict=True`,
    satisfying Gotcha #22 curved-edge material isolation).
  - Guarantees `ZERO_UV == 0` via strict minimum box floor (`>= max(4x4 px, 0.0004 UV area)`) and
    `vflib.bake.reweld_and_clamp_uvs(..., margin=0.001)` clamp-before-nudge (Gotcha #9).
  - Enforces `upright=True` 0-degree orientation lock on signage, typography, crests, braids, and welts.
  - Bounds aspect distortion strictly `< 2.0x` (well below Gotcha #21's `2.2x` anisotropic stretch cap).
  - Defaults `preserve_existing_uv_layout=True` in `apply_packed_atlas_to_meshes` so conformal
    `ANGLE_BASED` retexture islands and `GraphicUV` signage are affinely rescaled/translated into their
    packed boxes (never clobbered by Smart UV Project), and skips topology edits on `ARMATURE` meshes!
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
from typing import Any, Callable, Mapping, Sequence

try:  # Optional Blender imports so pure-Python packing & unit tests work outside Blender
    import bmesh  # type: ignore
    import bpy  # type: ignore
except ImportError:  # pragma: no cover
    bmesh = None  # type: ignore[assignment]
    bpy = None  # type: ignore[assignment]


@dataclass(frozen=True)
class UVZoneSpec:
    """Declarative specification for one semantic UV zone inside an atlas."""

    name: str
    physical_area_m2: float
    importance: float = 1.0
    min_px_per_mm: float = 0.0
    upright: bool = True
    aspect_lock: float | None = None
    max_aspect_distortion: float = 1.15
    group: str = "baked"  # "baked" | "graphic" | "reserved"


@dataclass(frozen=True)
class PackedUVAtlas:
    """Deterministic verified UV atlas layout returned by `pack_hero_weighted_atlas`."""

    boxes: dict[str, tuple[float, float, float, float]]
    rotated: dict[str, bool]
    achieved_px_per_mm: dict[str, float]
    utilization: float
    min_gutter_uv: float
    res: int
    gutter_px: int
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Pure-Python Deterministic MaxRects-BSSF Bin Packer
# ---------------------------------------------------------------------------

def _rects_intersect(a: tuple[float, float, float, float], b: tuple[float, float, float, float], eps: float = 1e-9) -> bool:
    return not (a[2] <= b[0] + eps or b[2] <= a[0] + eps or a[3] <= b[1] + eps or b[3] <= a[1] + eps)


def _rect_contains(outer: tuple[float, float, float, float], inner: tuple[float, float, float, float], eps: float = 1e-9) -> bool:
    return (
        inner[0] >= outer[0] - eps
        and inner[1] >= outer[1] - eps
        and inner[2] <= outer[2] + eps
        and inner[3] <= outer[3] + eps
    )


class _MaxRectsBin:
    """2D Maximal Rectangles packer (Best Short Side Fit with bottom-left tie-breaker)."""

    def __init__(self, width: float, height: float) -> None:
        self.width = float(width)
        self.height = float(height)
        self.free: list[tuple[float, float, float, float]] = [(0.0, 0.0, self.width, self.height)]

    def insert(
        self,
        rw: float,
        rh: float,
        *,
        allow_rotate: bool = False,
    ) -> tuple[float, float, float, float, bool] | None:
        eps = 1e-9
        best_score: tuple[float, float, float, float] | None = None
        best_rect: tuple[float, float, float, float, bool] | None = None

        cands: list[tuple[float, float, bool]] = [(rw, rh, False)]
        if allow_rotate and abs(rw - rh) > 1e-6:
            cands.append((rh, rw, True))

        for fx0, fy0, fx1, fy1 in self.free:
            fw = fx1 - fx0
            fh = fy1 - fy0
            for cw, ch, rot in cands:
                if cw <= fw + eps and ch <= fh + eps:
                    rem_x = max(0.0, fw - cw)
                    rem_y = max(0.0, fh - ch)
                    short_side = min(rem_x, rem_y)
                    long_side = max(rem_x, rem_y)
                    score = (short_side, long_side, fy0, fx0)
                    if best_score is None or score < best_score:
                        best_score = score
                        best_rect = (fx0, fy0, fx0 + cw, fy0 + ch, rot)

        if best_rect is None:
            return None

        px0, py0, px1, py1, _rot = best_rect
        placed = (px0, py0, px1, py1)
        self._split_free(placed)
        return best_rect

    def _split_free(self, placed: tuple[float, float, float, float]) -> None:
        px0, py0, px1, py1 = placed
        eps = 1e-9
        new_free: list[tuple[float, float, float, float]] = []
        for fr in self.free:
            if not _rects_intersect(fr, placed, eps=eps):
                new_free.append(fr)
                continue
            fx0, fy0, fx1, fy1 = fr
            if px0 > fx0 + eps:
                new_free.append((fx0, fy0, min(fx1, px0), fy1))
            if px1 < fx1 - eps:
                new_free.append((max(fx0, px1), fy0, fx1, fy1))
            if py0 > fy0 + eps:
                new_free.append((fx0, fy0, fx1, min(fy1, py0)))
            if py1 < fy1 - eps:
                new_free.append((fx0, max(fy0, py1), fx1, fy1))

        # Prune dominated rectangles so free list stays compact and deterministic
        pruned: list[tuple[float, float, float, float]] = []
        n = len(new_free)
        for i in range(n):
            ri = new_free[i]
            if (ri[2] - ri[0]) <= 1e-7 or (ri[3] - ri[1]) <= 1e-7:
                continue
            dominated = False
            for j in range(n):
                if i == j:
                    continue
                rj = new_free[j]
                if _rect_contains(rj, ri, eps=eps):
                    if _rect_contains(ri, rj, eps=eps) and j < i:
                        dominated = True
                        break
                    if not _rect_contains(ri, rj, eps=eps):
                        dominated = True
                        break
            if not dominated:
                pruned.append(ri)
        self.free = pruned


def _pairwise_min_gap(boxes: Mapping[str, tuple[float, float, float, float]]) -> float:
    names = list(boxes.keys())
    if len(names) < 2:
        return 1.0
    min_g = 1.0
    for i in range(len(names)):
        au0, av0, au1, av1 = boxes[names[i]]
        for j in range(i + 1, len(names)):
            bu0, bv0, bu1, bv1 = boxes[names[j]]
            g = max(bu0 - au1, au0 - bu1, bv0 - av1, av0 - bv1)
            if g < min_g:
                min_g = g
    return float(min_g)


def _expand_boxes_for_utilization(
    boxes: dict[str, tuple[float, float, float, float]],
    specs_by_name: Mapping[str, UVZoneSpec],
    rotated: Mapping[str, bool],
    *,
    lo_u: float,
    hi_u: float,
    pad_uv: float,
    target_utilization: float,
) -> dict[str, tuple[float, float, float, float]]:
    """Expand unlocked zones cleanly into adjacent free space while respecting gutters and `< 2.0x` aspect distortion."""
    out = dict(boxes)
    usable_area = max((hi_u - lo_u) ** 2, 1e-6)

    def _util() -> float:
        return sum((b[2] - b[0]) * (b[3] - b[1]) for b in out.values()) / usable_area

    if _util() >= float(target_utilization):
        return out

    # Record initial aspect ratio of each box so we never distort any zone beyond min(max_aspect_distortion, 1.95)
    init_aspect: dict[str, float] = {}
    for k, (u0, v0, u1, v1) in out.items():
        init_aspect[k] = (u1 - u0) / max(v1 - v0, 1e-6)

    # Sort highest importance first, then largest area
    order = sorted(
        out.keys(),
        key=lambda k: (-float(specs_by_name[k].importance), -(out[k][2] - out[k][0]) * (out[k][3] - out[k][1]), k),
    )

    for _pass in range(2):
        if _util() >= float(target_utilization):
            break
        for name in order:
            sp = specs_by_name[name]
            if sp.group == "reserved":
                continue
            max_dist = min(1.95, max(1.0, float(sp.max_aspect_distortion)))
            if sp.aspect_lock is not None and max_dist <= 1.02:
                continue
            u0, v0, u1, v1 = out[name]
            if sp.aspect_lock is not None and float(sp.aspect_lock) > 1e-4:
                ar_clamped = max(0.10, min(10.0, float(sp.aspect_lock)))
                ref_ar = (1.0 / ar_clamped) if rotated.get(name, False) else ar_clamped
            else:
                ref_ar = init_aspect[name]
            other_boxes = [b for k, b in out.items() if k != name]

            # 1. Try expanding +U (right) and -U (left)
            lim_r = hi_u
            lim_l = lo_u
            for bu0, bv0, bu1, bv1 in other_boxes:
                if not (bv1 <= v0 - pad_uv + 1e-9 or bv0 >= v1 + pad_uv - 1e-9):
                    if bu0 >= u1 - 1e-9:
                        lim_r = min(lim_r, bu0 - pad_uv)
                    if bu1 <= u0 + 1e-9:
                        lim_l = max(lim_l, bu1 + pad_uv)

            cur_h = max(v1 - v0, 1e-6)
            max_w_allowed = ref_ar * max_dist * cur_h
            new_u1 = min(lim_r, u0 + max_w_allowed)
            if new_u1 > u1 + 1e-5:
                u1 = new_u1
            new_u0 = max(lim_l, u1 - max_w_allowed)
            if new_u0 < u0 - 1e-5:
                u0 = new_u0

            # 2. Try expanding +V (top) and -V (bottom)
            lim_t = hi_u
            lim_b = lo_u
            for bu0, bv0, bu1, bv1 in other_boxes:
                if not (bu1 <= u0 - pad_uv + 1e-9 or bu0 >= u1 + pad_uv - 1e-9):
                    if bv0 >= v1 - 1e-9:
                        lim_t = min(lim_t, bv0 - pad_uv)
                    if bv1 <= v0 + 1e-9:
                        lim_b = max(lim_b, bv1 + pad_uv)

            cur_w = max(u1 - u0, 1e-6)
            max_h_allowed = (cur_w / max(ref_ar, 1e-6)) * max_dist
            new_v1 = min(lim_t, v0 + max_h_allowed)
            if new_v1 > v1 + 1e-5:
                v1 = new_v1
            new_v0 = max(lim_b, v1 - max_h_allowed)
            if new_v0 < v0 - 1e-5:
                v0 = new_v0

            # Always enforce strict distortion ceiling against ref_ar (both locked and unlocked zones)
            actual_ar = (u1 - u0) / max(v1 - v0, 1e-6)
            ratio = max(actual_ar / max(ref_ar, 1e-6), ref_ar / max(actual_ar, 1e-6))
            if ratio > max_dist + 1e-4:
                continue

            out[name] = (u0, v0, u1, v1)
    return out


def pack_hero_weighted_atlas(
    zones: Sequence[UVZoneSpec],
    *,
    res: int = 1024,
    gutter_px: int = 6,
    outer_margin_uv: float = 0.002,
    target_utilization: float = 0.65,
    isolation_strict: bool = False,
) -> PackedUVAtlas:
    """Deterministically pack semantic `UVZoneSpec`s into optimal non-overlapping boxes inside `[0.002, 0.998]`.

    Guarantees:
      - All coordinates strictly in `[outer, 1 - outer]` with `outer >= 0.002` (inside Gotcha #9 clamp).
      - Pairwise inter-box gap `>= max(4/res, gutter_px/res)` (`>= 0.008` when `isolation_strict=True`,
        matching Gotcha #22 `retexture.check_uv_box_isolation`).
      - Zero overlaps, zero `ZERO_UV` collapse (every box `>= 4x4 px` & area `>= 0.0004`).
      - `upright=True` zones NEVER rotate 90 degrees (rotated[name] is strictly False).
      - Aspect distortion stays strictly `< 2.0x` (well inside Gotcha #21's `2.2x` stretch limit).
    """
    if not zones:
        raise ValueError("pack_hero_weighted_atlas requires at least one UVZoneSpec")

    eff_res = max(64, int(res))
    eff_gutter_px = max(4, int(gutter_px))
    outer = max(0.002, float(outer_margin_uv))
    pad_uv = max(4.0 / float(eff_res), float(eff_gutter_px) / float(eff_res))
    if isolation_strict:
        pad_uv = max(pad_uv, 0.008)

    # Deduplicate/validate zone names
    seen_names: set[str] = set()
    clean_zones: list[UVZoneSpec] = []
    for z in zones:
        if not z.name or not str(z.name).strip():
            raise ValueError("UVZoneSpec.name must be a non-empty string")
        if z.name in seen_names:
            raise ValueError(f"Duplicate UVZoneSpec name: {z.name!r}")
        seen_names.add(z.name)
        clean_zones.append(z)

    lo_u = outer
    hi_u = 1.0 - outer
    usable_span = hi_u - lo_u
    usable_area = usable_span * usable_span
    warnings: list[str] = []

    # 1. Compute minimum floor areas (from min_px_per_mm & ZERO_UV 4x4 px guard) and weighted target areas
    min_box_side_uv = max(4.0 / float(eff_res), 0.020)
    min_box_area_uv = max(16.0 / float(eff_res * eff_res), 0.0004)

    floor_areas: dict[str, float] = {}
    raw_weights: dict[str, float] = {}
    aspects: dict[str, float] = {}

    for z in clean_zones:
        area_m2 = max(float(z.physical_area_m2), 1e-8)
        area_mm2 = area_m2 * 1_000_000.0
        imp = max(0.05, float(z.importance))

        if z.aspect_lock is not None and float(z.aspect_lock) > 1e-4:
            ar = max(0.10, min(10.0, float(z.aspect_lock)))
        else:
            ar = 1.0
        aspects[z.name] = ar

        if z.group == "reserved":
            floor_a = min_box_area_uv
            raw_w = min_box_area_uv
        else:
            req_a = area_mm2 * ((max(0.0, float(z.min_px_per_mm)) / float(eff_res)) ** 2)
            floor_a = max(min_box_area_uv, req_a)
            raw_w = area_mm2 * (imp ** 1.35)
        floor_areas[z.name] = floor_a
        raw_weights[z.name] = max(raw_w, 1e-6)

    # 2. Feasibility check on hard `min_px_per_mm` floors
    total_floor = sum(floor_areas.values())
    max_floor_budget = 0.80 * usable_area
    if total_floor > max_floor_budget:
        scale_down = (0.76 * usable_area) / max(total_floor, 1e-9)
        warnings.append(
            f"Requested min_px_per_mm floors sum to {total_floor / usable_area * 100.0:.1f}% of {eff_res}px atlas "
            f"(exceeding 80% feasibility ceiling); scaled floors by {scale_down:.3f}x — consider 2048px or splitting vf_asset_set."
        )
        for name in floor_areas:
            floor_areas[name] = max(min_box_area_uv, floor_areas[name] * scale_down)

    # Distribute target relative areas combining hard floors + proportional hero-weighted remainder
    rem_budget = max(0.05 * usable_area, 0.90 * usable_area - sum(floor_areas.values()))
    non_res_w_sum = sum(raw_weights[z.name] for z in clean_zones if z.group != "reserved")
    target_areas: dict[str, float] = {}
    for z in clean_zones:
        if z.group == "reserved":
            target_areas[z.name] = floor_areas[z.name]
        else:
            share = rem_budget * (raw_weights[z.name] / max(non_res_w_sum, 1e-9))
            target_areas[z.name] = max(floor_areas[z.name], share)

    # Convert each zone's target area + aspect into normalized base `(bw, bh)` dimensions
    base_dims: dict[str, tuple[float, float]] = {}
    for z in clean_zones:
        ar = aspects[z.name]
        ta = target_areas[z.name]
        bw = math.sqrt(ta * ar)
        bh = math.sqrt(ta / ar)
        base_dims[z.name] = (bw, bh)

    specs_by_name = {z.name: z for z in clean_zones}

    # 3. Deterministic 3-Heuristic MaxRects-BSSF Ensemble under 24-iter binary search
    # Pad each bin item by `pad_uv` on +X/+Y inside an expanded `(usable_span + pad_uv)` bin so
    # adjacent items always maintain >= `pad_uv` separation and final boxes fit strictly in `[lo_u, hi_u]`!
    bin_span = usable_span + pad_uv

    heuristics = (
        ("AREA_DESC", lambda z: (-(base_dims[z.name][0] * base_dims[z.name][1]), -max(base_dims[z.name]), z.name)),
        ("LONG_SIDE_DESC", lambda z: (-max(base_dims[z.name]), -(base_dims[z.name][0] * base_dims[z.name][1]), z.name)),
        ("SHORT_SIDE_DESC", lambda z: (-min(base_dims[z.name]), -max(base_dims[z.name]), z.name)),
    )

    def _try_pack(order: list[UVZoneSpec], scale: float) -> tuple[dict[str, tuple[float, float, float, float]], dict[str, bool]] | None:
        packer = _MaxRectsBin(bin_span, bin_span)
        placed_boxes: dict[str, tuple[float, float, float, float]] = {}
        placed_rot: dict[str, bool] = {}

        for z in order:
            bw, bh = base_dims[z.name]
            rw = bw * scale
            rh = bh * scale
            if z.aspect_lock is not None:
                if rw < min_box_side_uv or rh < min_box_side_uv:
                    boost = max(min_box_side_uv / max(rw, 1e-9), min_box_side_uv / max(rh, 1e-9))
                    rw *= boost
                    rh *= boost
            else:
                rw = max(min_box_side_uv, rw)
                rh = max(min_box_side_uv, rh)
            if rw > usable_span + 1e-9 or rh > usable_span + 1e-9:
                return None
            hit = packer.insert(rw + pad_uv, rh + pad_uv, allow_rotate=(not z.upright))
            if hit is None:
                return None
            x0, y0, x1, y1, is_rot = hit
            u0 = lo_u + x0
            v0 = lo_u + y0
            u1 = lo_u + x1 - pad_uv
            v1 = lo_u + y1 - pad_uv
            if u1 > hi_u + 1e-7 or v1 > hi_u + 1e-7:
                return None
            placed_boxes[z.name] = (u0, v0, min(hi_u, u1), min(hi_u, v1))
            placed_rot[z.name] = bool(is_rot)
        return placed_boxes, placed_rot

    best_boxes: dict[str, tuple[float, float, float, float]] | None = None
    best_rot: dict[str, bool] | None = None
    best_util = -1.0

    # Upper bound on scale: total packed area cannot exceed usable_area
    sum_base_area = sum(bw * bh for bw, bh in base_dims.values())
    hi_s_init = min(2.5, math.sqrt(usable_area / max(sum_base_area, 1e-9)) * 1.35)

    for _hname, key_fn in heuristics:
        ordered = sorted(clean_zones, key=key_fn)
        lo_s = 0.01
        hi_s = hi_s_init
        cand_boxes = None
        cand_rot = None
        for _ in range(24):
            mid = 0.5 * (lo_s + hi_s)
            res_try = _try_pack(ordered, mid)
            if res_try is not None:
                cand_boxes, cand_rot = res_try
                lo_s = mid
            else:
                hi_s = mid
        if cand_boxes is not None and cand_rot is not None:
            u_val = sum((b[2] - b[0]) * (b[3] - b[1]) for b in cand_boxes.values()) / usable_area
            if u_val > best_util:
                best_util = u_val
                best_boxes = cand_boxes
                best_rot = cand_rot

    if best_boxes is None or best_rot is None:
        # Guaranteed non-overlapping uniform-grid fallback (only for extreme pathological inputs)
        n = len(clean_zones)
        cols = max(1, int(math.ceil(math.sqrt(n))))
        rows = max(1, int(math.ceil(n / cols)))
        cw = (usable_span - (cols - 1) * pad_uv) / cols
        ch = (usable_span - (rows - 1) * pad_uv) / rows
        if cw < 4.0 / float(eff_res) or ch < 4.0 / float(eff_res):
            raise ValueError(f"Cannot pack {n} zones with gutter_px={eff_gutter_px} into {eff_res}px atlas")
        best_boxes = {}
        best_rot = {}
        for idx, z in enumerate(clean_zones):
            r, c = divmod(idx, cols)
            u0 = lo_u + c * (cw + pad_uv)
            v0 = lo_u + r * (ch + pad_uv)
            best_boxes[z.name] = (u0, v0, u0 + cw, v0 + ch)
            best_rot[z.name] = False
        warnings.append("Used uniform-grid fallback due to extreme aspect/count constraints.")

    # 4. Utilization boost pass (grows non-locked zones into adjacent dead strips, capped < 2.0x distortion)
    best_boxes = _expand_boxes_for_utilization(
        best_boxes,
        specs_by_name,
        best_rot,
        lo_u=lo_u,
        hi_u=hi_u,
        pad_uv=pad_uv,
        target_utilization=target_utilization,
    )

    # 5. Post-pack invariant verification (bounds, overlap, gutter, upright, min 4x4 px)
    min_px_uv = 4.0 / float(eff_res)
    for z in clean_zones:
        u0, v0, u1, v1 = best_boxes[z.name]
        if u0 < lo_u - 1e-6 or v0 < lo_u - 1e-6 or u1 > hi_u + 1e-6 or v1 > hi_u + 1e-6:
            raise AssertionError(f"Packed box '{z.name}' breached [{lo_u:.4f}, {hi_u:.4f}]: {(u0, v0, u1, v1)}")
        if (u1 - u0) < min_px_uv - 1e-7 or (v1 - v0) < min_px_uv - 1e-7:
            raise AssertionError(f"Packed box '{z.name}' collapsed below 4x4 px: {(u1 - u0) * eff_res:.2f}x{(v1 - v0) * eff_res:.2f}")
        if z.upright and best_rot.get(z.name, False):
            raise AssertionError(f"Upright zone '{z.name}' was unexpectedly rotated 90 degrees")

    min_gap = _pairwise_min_gap(best_boxes)
    if len(clean_zones) >= 2 and min_gap < pad_uv - 1e-5:
        raise AssertionError(f"Packed UV atlas violated gutter constraint: min_gap={min_gap:.5f} < pad_uv={pad_uv:.5f}")

    # Compute achieved px/mm and final utilization
    achieved_px_mm: dict[str, float] = {}
    total_box_area = 0.0
    for z in clean_zones:
        u0, v0, u1, v1 = best_boxes[z.name]
        box_a = max(0.0, (u1 - u0) * (v1 - v0))
        total_box_area += box_a
        area_mm2 = max(float(z.physical_area_m2) * 1_000_000.0, 1e-4)
        px_mm = math.sqrt((box_a * float(eff_res * eff_res)) / area_mm2)
        achieved_px_mm[z.name] = round(px_mm, 3)
        if z.min_px_per_mm > 0.0 and px_mm + 0.05 < z.min_px_per_mm:
            warnings.append(
                f"Zone '{z.name}' achieved {px_mm:.2f} px/mm < requested min_px_per_mm={z.min_px_per_mm:.2f} at {eff_res}px."
            )

    util = total_box_area / max(usable_area, 1e-9)
    rounded_boxes = {
        k: (round(v[0], 6), round(v[1], 6), round(v[2], 6), round(v[3], 6))
        for k, v in best_boxes.items()
    }
    return PackedUVAtlas(
        boxes=rounded_boxes,
        rotated=dict(best_rot),
        achieved_px_per_mm=achieved_px_mm,
        utilization=round(float(util), 4),
        min_gutter_uv=round(float(min_gap if len(clean_zones) >= 2 else pad_uv), 6),
        res=eff_res,
        gutter_px=eff_gutter_px,
        warnings=warnings,
    )


# ---------------------------------------------------------------------------
# Blender Mesh Helpers (Lazy bpy — 100% Pure-Python Importable Outside Blender)
# ---------------------------------------------------------------------------

def _require_bpy() -> None:
    if bpy is None or bmesh is None:
        raise RuntimeError("This vflib.uv mesh function requires running inside Blender (use `vforge run`).")


def _parse_obj_zone_names(ob: Any) -> dict[int, str]:
    """Read canonical `ob['vf_zone_names']` (or legacy fallback `vf_zone_table`) -> `{int_id: name}`."""
    raw = ob.get("vf_zone_names") or ob.get("vf_zone_table")
    if not raw:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return {}
    if not isinstance(raw, Mapping):
        return {}
    out: dict[int, str] = {}
    for k, v in raw.items():
        try:
            out[int(k)] = str(v)
        except (TypeError, ValueError):
            continue
    return out


def _default_face_zone_name(ob: Any, face: Any, zlay: Any, zmap: dict[int, str]) -> str:
    if zlay is not None:
        zid = int(face[zlay])
        if zid in zmap:
            return zmap[zid]
    mats = getattr(ob.data, "materials", ())
    mi = int(getattr(face, "material_index", 0))
    if 0 <= mi < len(mats) and mats[mi] is not None and len(mats) > 1:
        return str(mats[mi].name)
    return str(ob.get("sc_part") or ob.name)


def build_zone_specs_from_meshes(
    objs: Sequence[Any],
    *,
    zone_resolver: Callable[[Any, Any], str] | None = None,
    importance_map: Mapping[str, float] | None = None,
    min_px_per_mm_map: Mapping[str, float] | None = None,
    upright_zones: set[str] | Sequence[str] | None = None,
    aspect_lock_map: Mapping[str, float] | None = None,
    graphic_zones: set[str] | Sequence[str] | None = None,
    reserved_zones: set[str] | Sequence[str] | None = None,
    uv_name: str = "UVMap",
) -> list[UVZoneSpec]:
    """Measure real 3D physical surface area per semantic zone across `objs` and construct `UVZoneSpec`s.

    Notes:
      - Transforms each mesh copy by `ob.matrix_world` and divides face area by
        `scene["vf_scene_scale"] ** 2` (default `1.0`, or `4.0` for `ARCH_SCALE` buildings) so
        `physical_area_m2` always reflects true real-world surface area.
      - When `upright_zones is None`, all zones default to `upright=True` (safe default for signage/weave).
        Pass an explicit `upright_zones=set()` (or subset) to allow 90-degree rotation on non-graphic zones.
    """
    _require_bpy()
    from . import bake as vf_bake

    imp_m = dict(importance_map or {})
    px_m = dict(min_px_per_mm_map or {})
    up_set = set(upright_zones) if upright_zones is not None else set()
    ar_m = dict(aspect_lock_map or {})
    gfx_set = set(graphic_zones or ())
    res_set = set(reserved_zones or ())

    sc = getattr(bpy.context, "scene", None)
    raw_scale = float(sc.get("vf_scene_scale", 1.0)) if (sc is not None and hasattr(sc, "get")) else 1.0
    scene_scale = raw_scale if raw_scale > 1e-6 else 1.0
    inv_area_scale = 1.0 / (scene_scale * scene_scale)

    area_by_zone: dict[str, float] = {}
    uv_span_by_zone: dict[str, list[float]] = {}

    for ob in vf_bake.unique_mesh_reps(objs):
        zmap = _parse_obj_zone_names(ob)
        bm = bmesh.new()
        bm.from_mesh(ob.data)
        bm.transform(ob.matrix_world)
        zlay = bm.faces.layers.int.get("vf_zone_id")
        uv_lay = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.active
        for f in bm.faces:
            zname = str(zone_resolver(ob, f)) if zone_resolver is not None else _default_face_zone_name(ob, f, zlay, zmap)
            area_by_zone[zname] = area_by_zone.get(zname, 0.0) + max(float(f.calc_area()), 0.0) * inv_area_scale
            if uv_lay is not None:
                b = uv_span_by_zone.get(zname)
                for lp in f.loops:
                    u, v = float(lp[uv_lay].uv.x), float(lp[uv_lay].uv.y)
                    if b is None:
                        b = [u, v, u, v]
                        uv_span_by_zone[zname] = b
                    else:
                        b[0] = min(b[0], u)
                        b[1] = min(b[1], v)
                        b[2] = max(b[2], u)
                        b[3] = max(b[3], v)
        bm.free()

    specs: list[UVZoneSpec] = []
    for zname in sorted(area_by_zone.keys()):
        ar_val = ar_m.get(zname)
        if ar_val is None and zname in uv_span_by_zone:
            u0, v0, u1, v1 = uv_span_by_zone[zname]
            du, dv = u1 - u0, v1 - v0
            if du > 1e-4 and dv > 1e-4:
                ar_val = max(0.15, min(6.5, du / dv))
        grp = "reserved" if zname in res_set else ("graphic" if zname in gfx_set else "baked")
        is_up = True if upright_zones is None else ((zname in up_set) or (grp == "graphic"))
        specs.append(
            UVZoneSpec(
                name=zname,
                physical_area_m2=max(area_by_zone[zname], 1e-6),
                importance=float(imp_m.get(zname, 1.0)),
                min_px_per_mm=float(px_m.get(zname, 0.0)),
                upright=bool(is_up),
                aspect_lock=ar_val,
                group=grp,
            )
        )
    return specs


def apply_packed_atlas_to_meshes(
    objs: Sequence[Any],
    packed: PackedUVAtlas,
    *,
    zone_resolver: Callable[[Any, Any], str] | None = None,
    preserve_existing_uv_layout: bool = True,
    uv_name: str = "UVMap",
    graphic_uv_name: str = "GraphicUV",
    clamp_margin: float = 0.001,
) -> dict[str, Any]:
    """Apply `PackedUVAtlas` boxes onto `objs` while preserving conformal UVs, `GraphicUV` signage, and skinned rigs.

    Rules:
      - When `preserve_existing_uv_layout=True` (default): affinely rescales and translates each zone's
        existing conformal `ANGLE_BASED` (or `GraphicUV`) island into its packed box, preserving exact
        aspect ratio (rotating 90 deg ONLY when `packed.rotated[zone]` is True). NEVER overwrites valid
        conformal retexture islands with `smart_project`!
      - If a zone has no valid UV span (`< 1e-5`) or `preserve_existing_uv_layout=False`: projects the zone
        via local planar tangent basis (`+X/+Z`) before placing into its box and logs the zone name in
        `planar_fallback_zones`. Note: planar fallback is intended for flat un-UV'd panels/decals; curved
        or closed 3D meshes without existing UVs will project opposing faces onto each other, so unwrap
        closed 3D shells with conformal `ANGLE_BASED` UVs first before calling this helper.
      - Strictly skips topology edits (`split_edges`/`remove_doubles`) on `bake.is_skinned_mesh(ob)` so
        rigged bay doors, weapons, and organics retain 100% of bone vertex-group weights.
      - Terminates with `bake.reweld_and_clamp_uvs(reps, margin=clamp_margin)` (Gotcha #9 clamp-before-nudge).
    """
    _require_bpy()
    from mathutils import Vector  # type: ignore
    from . import bake as vf_bake

    reps = vf_bake.unique_mesh_reps(objs)
    if not reps:
        return {
            "zones_applied": [],
            "skipped_zones": [],
            "planar_fallback_zones": [],
            "skinned_preserved": 0,
        }

    zones_applied: set[str] = set()
    skipped_zones: set[str] = set()
    planar_fallback_zones: set[str] = set()
    skinned_count = 0

    for ob in reps:
        me = ob.data
        is_skinned = vf_bake.is_skinned_mesh(ob)
        if is_skinned:
            skinned_count += 1
        if uv_name not in me.uv_layers:
            me.uv_layers.new(name=uv_name)
        me.uv_layers.active = me.uv_layers[uv_name]
        me.uv_layers[uv_name].active_render = True

        zmap = _parse_obj_zone_names(ob)
        bm = bmesh.new()
        bm.from_mesh(me)
        zlay = bm.faces.layers.int.get("vf_zone_id")
        uv_lay = bm.loops.layers.uv.get(uv_name) or bm.loops.layers.uv.new(uv_name)
        gfx_lay = bm.loops.layers.uv.get(graphic_uv_name)

        faces_by_zone: dict[str, list[Any]] = {}
        for f in bm.faces:
            zname = str(zone_resolver(ob, f)) if zone_resolver is not None else _default_face_zone_name(ob, f, zlay, zmap)
            faces_by_zone.setdefault(zname, []).append(f)

        for zname, zfaces in faces_by_zone.items():
            box = packed.boxes.get(zname)
            if box is None:
                skipped_zones.add(zname)
                continue
            bu0, bv0, bu1, bv1 = box
            bw = max(bu1 - bu0, 1e-6)
            bh = max(bv1 - bv0, 1e-6)
            rot90 = bool(packed.rotated.get(zname, False))

            # Prefer non-degenerate GraphicUV when present (preserves upright signage/artwork 1:1!)
            src_lay = None
            if gfx_lay is not None:
                gus = [float(lp[gfx_lay].uv.x) for f in zfaces for lp in f.loops]
                gvs = [float(lp[gfx_lay].uv.y) for f in zfaces for lp in f.loops]
                if gus and ((max(gus) - min(gus)) > 0.002 and (max(gvs) - min(gvs)) > 0.002):
                    src_lay = gfx_lay

            if src_lay is None and preserve_existing_uv_layout:
                eus = [float(lp[uv_lay].uv.x) for f in zfaces for lp in f.loops]
                evs = [float(lp[uv_lay].uv.y) for f in zfaces for lp in f.loops]
                if eus and ((max(eus) - min(eus)) > 1e-5 and (max(evs) - min(evs)) > 1e-5):
                    src_lay = uv_lay

            if src_lay is not None:
                raw_pts = [
                    ((-float(lp[src_lay].uv.y), float(lp[src_lay].uv.x)) if rot90 else (float(lp[src_lay].uv.x), float(lp[src_lay].uv.y)))
                    for f in zfaces
                    for lp in f.loops
                ]
                umin = min(p[0] for p in raw_pts)
                umax = max(p[0] for p in raw_pts)
                vmin = min(p[1] for p in raw_pts)
                vmax = max(p[1] for p in raw_pts)
                du = max(umax - umin, 1e-6)
                dv = max(vmax - vmin, 1e-6)
                # Preserve conformal aspect ratio inside box when aspect fits cleanly; center with exact scale
                s = min(bw / du, bh / dv)
                off_u = bu0 + 0.5 * (bw - du * s)
                off_v = bv0 + 0.5 * (bh - dv * s)
                idx_p = 0
                for f in zfaces:
                    for lp in f.loops:
                        px, py = raw_pts[idx_p]
                        idx_p += 1
                        lp[uv_lay].uv = (off_u + (px - umin) * s, off_v + (py - vmin) * s)
            else:
                # Local planar projection fallback along average zone normal
                planar_fallback_zones.add(zname)
                avg_n = sum((f.normal for f in zfaces), Vector((0.0, 0.0, 0.0)))
                if avg_n.length < 1e-6:
                    avg_n = Vector((0.0, 0.0, 1.0))
                else:
                    avg_n.normalize()
                up = Vector((0.0, 0.0, 1.0)) if abs(avg_n.z) < 0.96 else Vector((0.0, 1.0, 0.0))
                tu = up.cross(avg_n).normalized()
                tv = avg_n.cross(tu).normalized()
                pts_2d = []
                for f in zfaces:
                    for lp in f.loops:
                        pu = float(lp.vert.co.dot(tu))
                        pv = float(lp.vert.co.dot(tv))
                        pts_2d.append((-pv, pu) if rot90 else (pu, pv))
                umin = min(p[0] for p in pts_2d)
                umax = max(p[0] for p in pts_2d)
                vmin = min(p[1] for p in pts_2d)
                vmax = max(p[1] for p in pts_2d)
                du = max(umax - umin, 1e-6)
                dv = max(vmax - vmin, 1e-6)
                s = min(bw / du, bh / dv)
                off_u = bu0 + 0.5 * (bw - du * s)
                off_v = bv0 + 0.5 * (bh - dv * s)
                idx_p = 0
                for f in zfaces:
                    for lp in f.loops:
                        px, py = pts_2d[idx_p]
                        idx_p += 1
                        lp[uv_lay].uv = (off_u + (px - umin) * s, off_v + (py - vmin) * s)
            zones_applied.add(zname)

        if is_skinned:
            # Write UVs directly onto Mesh.uv_layers without bm.to_mesh topology rewrite!
            bm.faces.ensure_lookup_table()
            uv_data = me.uv_layers[uv_name].data
            n_polys = len(me.polygons)
            for f_idx, f in enumerate(bm.faces):
                if f_idx >= n_polys:
                    break
                poly = me.polygons[f_idx]
                for li, lp in zip(poly.loop_indices, f.loops):
                    uv_data[li].uv = lp[uv_lay].uv.copy()
            me.update()
        else:
            bm.to_mesh(me)
            me.update()
        bm.free()

    # Clamp UVs inside [margin, 1-margin] first, then nudge any degenerate UV triangles (Gotcha #9)
    vf_bake.reweld_and_clamp_uvs(reps, margin=float(clamp_margin), weld_dist=0.0)
    return {
        "zones_applied": sorted(zones_applied),
        "skipped_zones": sorted(skipped_zones),
        "planar_fallback_zones": sorted(planar_fallback_zones),
        "skinned_preserved": skinned_count,
    }


__all__ = [
    "PackedUVAtlas",
    "UVZoneSpec",
    "apply_packed_atlas_to_meshes",
    "build_zone_specs_from_meshes",
    "pack_hero_weighted_atlas",
]
